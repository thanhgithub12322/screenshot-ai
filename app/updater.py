"""GitHub Releases update checker, incremental SHA-256 downloader, and self-updater for Windows."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from app.version import APP_VERSION

GITHUB_API_TIMEOUT_SEC = 15
DOWNLOAD_TIMEOUT_SEC = 120
MANIFEST_ASSET_NAME = "update-manifest.json"
CORE_PATCH_ASSET_NAME = "app-core.zip"
STAGING_DELETE_LIST_NAME = "_delete_paths.txt"


@dataclass(frozen=True)
class UpdateInfo:
    """Metadata and incremental diff plan for an available GitHub release."""

    version: str
    tag_name: str
    release_notes: str
    asset_name: str
    download_url: str
    asset_size: int
    html_url: str
    is_incremental: bool = False
    manifest_files: dict[str, dict[str, object]] | None = None
    needed_paths: tuple[str, ...] = ()
    delete_paths: tuple[str, ...] = ()


def normalize_github_repo(value: str) -> str:
    """Normalize 'owner/repo' or a GitHub URL into 'owner/repo', or '' if invalid."""
    raw = value.strip()
    if not raw:
        return ""

    if "://" in raw or raw.lower().startswith("github.com/"):
        candidate = raw if "://" in raw else f"https://{raw}"
        parsed = urlparse(candidate)
        if parsed.netloc.lower() not in ("github.com", "www.github.com"):
            return ""
        parts = [p for p in parsed.path.strip("/").split("/") if p]
        if len(parts) < 2:
            return ""
        owner, repo = parts[0], parts[1]
    else:
        parts = [p for p in raw.strip("/").split("/") if p]
        if len(parts) != 2:
            return ""
        owner, repo = parts[0], parts[1]

    if repo.endswith(".git"):
        repo = repo[:-4]

    valid = re.compile(r"^[A-Za-z0-9_.-]+$")
    if not (valid.match(owner) and valid.match(repo)):
        return ""
    return f"{owner}/{repo}"


def parse_version(version_str: str) -> tuple[int, ...]:
    """Parse a version tag like 'v1.2.3' into a comparable tuple of ints."""
    cleaned = version_str.strip().lstrip("vV")
    if not cleaned:
        return (0,)
    # Keep numeric core before any pre-release suffix like '-beta'
    core = cleaned.split("-", 1)[0].split("+", 1)[0]
    nums: list[int] = []
    for part in core.split("."):
        match = re.match(r"^(\d+)", part.strip())
        if not match:
            break
        nums.append(int(match.group(1)))
    return tuple(nums) if nums else (0,)


def is_newer_version(remote_version: str, local_version: str = APP_VERSION) -> bool:
    """Return True if remote_version is strictly newer than local_version."""
    remote_parts = list(parse_version(remote_version))
    local_parts = list(parse_version(local_version))
    max_len = max(len(remote_parts), len(local_parts))
    remote_parts.extend([0] * (max_len - len(remote_parts)))
    local_parts.extend([0] * (max_len - len(local_parts)))
    return tuple(remote_parts) > tuple(local_parts)


def _create_ssl_context() -> ssl.SSLContext:
    """Build an SSL context compatible with frozen Windows executables."""
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def sha256_file(path: Path) -> str:
    """Compute lowercase SHA-256 hex digest for a local file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _is_safe_rel_path(rel_path: str) -> bool:
    """Return True if rel_path is a clean relative POSIX path with no traversal."""
    if not rel_path or rel_path.startswith("/") or "\\" in rel_path:
        return False
    parts = rel_path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    return ":" not in parts[0]


def _select_portable_zip_asset(assets: list[dict]) -> dict | None:
    """Pick the best portable .zip asset from a GitHub release asset list."""
    zip_assets = [
        asset
        for asset in assets
        if isinstance(asset, dict)
        and str(asset.get("name", "")).lower().endswith(".zip")
        and str(asset.get("browser_download_url", "")).startswith("https://")
    ]
    if not zip_assets:
        return None

    for asset in zip_assets:
        name_lower = str(asset.get("name", "")).lower()
        if "screenshotai" in name_lower or "portable" in name_lower:
            return asset
    return zip_assets[0]


def _find_named_asset(assets: list[dict], target_name: str) -> dict | None:
    """Return the matching HTTPS asset by case-insensitive filename."""
    target_lower = target_name.lower()
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name", "")).strip().lower()
        url = str(asset.get("browser_download_url", ""))
        if name == target_lower and url.startswith("https://"):
            return asset
    return None


def _fetch_update_manifest(manifest_url: str) -> dict | None:
    """Download and validate update-manifest.json; return None on non-fatal error."""
    req = urllib.request.Request(
        manifest_url,
        headers={"User-Agent": f"ScreenshotAI/{APP_VERSION}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=GITHUB_API_TIMEOUT_SEC, context=_create_ssl_context()) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        logging.warning("Could not fetch update manifest (%s): %s", manifest_url, exc)
        return None

    if not isinstance(data, dict) or data.get("format_version") != 1:
        return None
    files = data.get("files")
    if not isinstance(files, dict) or not files:
        return None

    cleaned_files: dict[str, dict[str, object]] = {}
    for rel_path, meta in files.items():
        if not isinstance(rel_path, str) or not _is_safe_rel_path(rel_path):
            return None
        if not isinstance(meta, dict):
            return None
        sha = str(meta.get("sha256") or "").strip().lower()
        size = meta.get("size")
        if len(sha) != 64 or not isinstance(size, int) or size < 0:
            return None
        cleaned_files[rel_path] = {"sha256": sha, "size": size}

    core_paths = [str(p) for p in (data.get("core_paths") or []) if isinstance(p, str) and _is_safe_rel_path(p)]
    return {
        "format_version": 1,
        "core_paths": core_paths,
        "files": cleaned_files,
    }


def _diff_manifest_against_install_dir(
    manifest_files: dict[str, dict[str, object]],
    install_dir: Path,
) -> tuple[list[str], list[str]]:
    """Return (needed_rel_paths, obsolete_internal_rel_paths) compared to install_dir."""
    needed: list[str] = []
    for rel_path, meta in manifest_files.items():
        local_path = install_dir / rel_path
        expected_size = int(meta["size"])
        expected_sha = str(meta["sha256"]).lower()
        try:
            if not local_path.is_file():
                needed.append(rel_path)
                continue
            if local_path.stat().st_size != expected_size:
                needed.append(rel_path)
                continue
            if sha256_file(local_path) != expected_sha:
                needed.append(rel_path)
        except OSError:
            needed.append(rel_path)

    delete_paths: list[str] = []
    internal_dir = install_dir / "_internal"
    if internal_dir.is_dir():
        for item in internal_dir.rglob("*"):
            if not item.is_file():
                continue
            rel = item.relative_to(install_dir).as_posix()
            if rel not in manifest_files:
                delete_paths.append(rel)

    return needed, delete_paths


def check_for_update(
    repo: str,
    current_version: str = APP_VERSION,
    install_dir: Path | None = None,
) -> UpdateInfo | None:
    """Check GitHub Releases latest tag for repo; return UpdateInfo if newer, else None."""
    normalized = normalize_github_repo(repo)
    if not normalized:
        raise ValueError("Repo GitHub không hợp lệ. Vui lòng nhập dạng 'ten-tai-khoan/ten-repo'.")

    api_url = f"https://api.github.com/repos/{normalized}/releases/latest"
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"ScreenshotAI/{current_version}",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=GITHUB_API_TIMEOUT_SEC, context=_create_ssl_context()) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise RuntimeError(f"Không tìm thấy Release nào trên GitHub repo '{normalized}'.") from exc
        if exc.code == 403:
            raise RuntimeError("GitHub API đang giới hạn lượt truy cập. Vui lòng thử lại sau ít phút.") from exc
        raise RuntimeError(f"Lỗi khi kiểm tra cập nhật từ GitHub (HTTP {exc.code}).") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Không thể kết nối tới GitHub: {exc.reason}") from exc

    tag_name = str(payload.get("tag_name") or "").strip()
    if not tag_name or not is_newer_version(tag_name, current_version):
        return None

    assets = payload.get("assets") or []
    portable_asset = _select_portable_zip_asset(assets)
    if not portable_asset:
        raise RuntimeError(
            f"Phiên bản mới {tag_name} đã có trên GitHub nhưng chưa đính kèm file .zip portable."
        )

    selected_asset = portable_asset
    is_incremental = False
    manifest_files: dict[str, dict[str, object]] | None = None
    needed_paths: tuple[str, ...] = ()
    delete_paths: tuple[str, ...] = ()

    manifest_asset = _find_named_asset(assets, MANIFEST_ASSET_NAME)
    core_asset = _find_named_asset(assets, CORE_PATCH_ASSET_NAME)
    if install_dir is not None and manifest_asset is not None:
        manifest = _fetch_update_manifest(str(manifest_asset["browser_download_url"]))
        if manifest is not None:
            manifest_files = manifest["files"]
            needed, obsolete = _diff_manifest_against_install_dir(manifest_files, install_dir)
            needed_paths = tuple(needed)
            delete_paths = tuple(obsolete)

            core_set = set(manifest["core_paths"])
            if (
                core_asset is not None
                and needed_paths
                and core_set
                and all(path in core_set for path in needed_paths)
            ):
                selected_asset = core_asset
                is_incremental = True

    return UpdateInfo(
        version=tag_name.lstrip("vV"),
        tag_name=tag_name,
        release_notes=str(payload.get("body") or "").strip(),
        asset_name=str(selected_asset.get("name") or "ScreenshotAI-Portable.zip"),
        download_url=str(selected_asset["browser_download_url"]),
        asset_size=int(selected_asset.get("size") or 0),
        html_url=str(payload.get("html_url") or f"https://github.com/{normalized}/releases/latest"),
        is_incremental=is_incremental,
        manifest_files=manifest_files,
        needed_paths=needed_paths,
        delete_paths=delete_paths,
    )


def download_update_zip(
    update: UpdateInfo,
    dest_dir: Path | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """Download and verify the update ZIP archive."""
    target_dir = dest_dir or (Path(tempfile.gettempdir()) / "screenshot_ai_update")
    target_dir.mkdir(parents=True, exist_ok=True)
    zip_path = target_dir / "update.zip"

    req = urllib.request.Request(
        update.download_url,
        headers={"User-Agent": f"ScreenshotAI/{APP_VERSION}"},
    )
    with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT_SEC, context=_create_ssl_context()) as resp:
        total = int(resp.headers.get("Content-Length") or update.asset_size or 0)
        downloaded = 0
        with zip_path.open("wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if progress_cb is not None:
                    progress_cb(downloaded, total)

    with zipfile.ZipFile(zip_path, "r") as zf:
        bad_file = zf.testzip()
        if bad_file is not None:
            raise RuntimeError(f"File cập nhật tải về bị lỗi ({bad_file}).")
        names = [n.lower() for n in zf.namelist()]
        if not any(n.endswith("screenshotai.exe") for n in names):
            raise RuntimeError("File ZIP tải về không chứa ScreenshotAI.exe.")

    return zip_path


def _detect_zip_root_prefix(names: list[str]) -> str:
    """Return any common parent folder prefix before ScreenshotAI.exe inside a ZIP."""
    for raw_name in names:
        normalized = raw_name.replace("\\", "/").strip("/")
        if normalized.lower() == "screenshotai.exe":
            return ""
        if normalized.lower().endswith("/screenshotai.exe"):
            return normalized.rsplit("/", 1)[0] + "/"
    return ""


def prepare_staged_update(
    zip_path: Path,
    update: UpdateInfo,
    staging_dir: Path | None = None,
) -> Path:
    """Extract only needed files in Python and verify SHA-256 hashes before exit."""
    target_staging = staging_dir or (zip_path.parent / f"staging_{uuid.uuid4().hex}")
    if target_staging.exists():
        shutil.rmtree(target_staging, ignore_errors=True)
    target_staging.mkdir(parents=True, exist_ok=True)

    needed_set = set(update.needed_paths) if update.needed_paths else None
    manifest_files = update.manifest_files
    extracted_paths: set[str] = set()

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            prefix = _detect_zip_root_prefix(zf.namelist())
            staging_resolved = target_staging.resolve()

            for info in zf.infolist():
                if info.is_dir():
                    continue
                member_norm = info.filename.replace("\\", "/").lstrip("/")
                if prefix and member_norm.startswith(prefix):
                    rel_path = member_norm[len(prefix) :]
                elif prefix:
                    continue
                else:
                    rel_path = member_norm

                if not _is_safe_rel_path(rel_path):
                    raise RuntimeError(f"Đường dẫn không hợp lệ trong gói cập nhật: {info.filename}")

                if needed_set is not None and rel_path not in needed_set:
                    continue

                dest_path = (target_staging / rel_path).resolve()
                if not dest_path.is_relative_to(staging_resolved):
                    raise RuntimeError(f"Đường dẫn giải nén vượt khỏi thư mục tạm: {rel_path}")

                dest_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, dest_path.open("wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)

                if manifest_files is not None and rel_path in manifest_files:
                    expected_meta = manifest_files[rel_path]
                    expected_size = int(expected_meta["size"])
                    expected_sha = str(expected_meta["sha256"]).lower()
                    actual_size = dest_path.stat().st_size
                    actual_sha = sha256_file(dest_path)
                    if actual_size != expected_size or actual_sha != expected_sha:
                        raise RuntimeError(f"Kiểm tra SHA-256 thất bại cho file '{rel_path}'.")

                extracted_paths.add(rel_path)

        if needed_set is not None:
            missing = sorted(needed_set - extracted_paths)
            if missing:
                raise RuntimeError(
                    f"Gói cập nhật thiếu {len(missing)} file cần thiết (vd: {missing[0]})."
                )

        if update.delete_paths:
            safe_deletes = [
                p for p in update.delete_paths if _is_safe_rel_path(p) and p.startswith("_internal/")
            ]
            if safe_deletes:
                (target_staging / STAGING_DELETE_LIST_NAME).write_text(
                    "\n".join(safe_deletes),
                    encoding="utf-8",
                )
    except Exception:
        shutil.rmtree(target_staging, ignore_errors=True)
        raise

    return target_staging


_APPLY_UPDATE_PS1 = r"""param(
    [Parameter(Mandatory = $true)][int]$TargetPid,
    [Parameter(Mandatory = $true)][string]$InstallDir,
    [Parameter(Mandatory = $true)][string]$ExeName,
    [Parameter(Mandatory = $true)][string]$LogPath,
    [string]$StagingDir = "",
    [string]$ZipPath = ""
)

$ErrorActionPreference = 'Stop'

function Write-UpdateLog([string]$Message) {
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Message"
    Add-Content -Path $LogPath -Value $line -Encoding UTF8
}

try {
    Write-UpdateLog "Starting update for PID=$TargetPid into '$InstallDir'"

    for ($i = 0; $i -lt 30; $i++) {
        $proc = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue
        if (-not $proc) { break }
        Start-Sleep -Milliseconds 300
    }
    $stillRunning = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue
    if ($stillRunning) {
        Write-UpdateLog "Force stopping PID=$TargetPid"
        Stop-Process -Id $TargetPid -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 500
    }

    $installRoot = [System.IO.Path]::GetFullPath($InstallDir).TrimEnd('\', '/')
    $cleanupStaging = $false

    if ($StagingDir -and (Test-Path $StagingDir)) {
        $sourceDir = $StagingDir
        $cleanupStaging = $true
        Write-UpdateLog "Applying pre-verified staged files from '$sourceDir'"
    } elseif ($ZipPath -and (Test-Path $ZipPath)) {
        $StagingDir = Join-Path (Split-Path -Parent $ZipPath) ("staging_" + [Guid]::NewGuid().ToString("N"))
        New-Item -ItemType Directory -Path $StagingDir -Force | Out-Null
        $cleanupStaging = $true
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [System.IO.Compression.ZipFile]::ExtractToDirectory($ZipPath, $StagingDir)

        $sourceDir = $StagingDir
        if (-not (Test-Path (Join-Path $sourceDir $ExeName))) {
            $subExe = Get-ChildItem -Path $StagingDir -Filter $ExeName -Recurse -File | Select-Object -First 1
            if (-not $subExe) {
                throw "Could not find $ExeName in extracted update package."
            }
            $sourceDir = $subExe.DirectoryName
        }
    } else {
        throw "No valid staging directory or update ZIP provided."
    }

    $deleteListPath = Join-Path $sourceDir "_delete_paths.txt"
    $deleteEntries = @()
    if (Test-Path $deleteListPath) {
        $deleteEntries = Get-Content -Path $deleteListPath -Encoding UTF8 | Where-Object { $_.Trim() -ne "" }
        Remove-Item -Path $deleteListPath -Force -ErrorAction SilentlyContinue
    }

    $sourceRoot = [System.IO.Path]::GetFullPath($sourceDir).TrimEnd('\', '/')
    $stagedFiles = Get-ChildItem -Path $sourceDir -Recurse -File
    foreach ($file in $stagedFiles) {
        $relPath = $file.FullName.Substring($sourceRoot.Length).TrimStart('\', '/')
        $destPath = Join-Path $installRoot $relPath
        $destParent = [System.IO.Path]::GetDirectoryName($destPath)
        if ($destParent) {
            [System.IO.Directory]::CreateDirectory($destParent) | Out-Null
        }
        $copied = $false
        for ($attempt = 1; $attempt -le 6; $attempt++) {
            try {
                [System.IO.File]::Copy($file.FullName, $destPath, $true)
                $copied = $true
                break
            } catch {
                if ($attempt -eq 6) { throw }
                Start-Sleep -Milliseconds 250
            }
        }
    }
    Write-UpdateLog "Copied $($stagedFiles.Count) updated file(s) into '$installRoot'"

    foreach ($relDelete in $deleteEntries) {
        $candidate = [System.IO.Path]::GetFullPath((Join-Path $installRoot ($relDelete -replace '/', '\')))
        if ($candidate.StartsWith($installRoot + "\", [System.StringComparison]::OrdinalIgnoreCase) -and (Test-Path $candidate)) {
            Remove-Item -Path $candidate -Force -ErrorAction SilentlyContinue
        }
    }

    $exePath = Join-Path $installRoot $ExeName
    Write-UpdateLog "Relaunching '$exePath'"
    Start-Process -FilePath $exePath -WorkingDirectory $installRoot

    if ($cleanupStaging -and $StagingDir) {
        Remove-Item -Path $StagingDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    if ($ZipPath) {
        Remove-Item -Path $ZipPath -Force -ErrorAction SilentlyContinue
    }
    Write-UpdateLog "Update completed successfully."
} catch {
    Write-UpdateLog "Update failed: $_"
    exit 1
}
"""


def write_updater_script(script_dir: Path) -> Path:
    """Write the detached PowerShell self-updater script and return its path."""
    script_dir.mkdir(parents=True, exist_ok=True)
    script_path = script_dir / "apply_update.ps1"
    script_path.write_text(_APPLY_UPDATE_PS1, encoding="utf-8")
    return script_path


def _resolve_powershell_exe() -> str:
    """Resolve full path to Windows PowerShell 5.1 when available."""
    import os

    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    candidate = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if candidate.is_file():
        return str(candidate)
    return shutil.which("powershell.exe") or "powershell.exe"


def launch_windows_updater(
    zip_path: Path,
    install_dir: Path,
    exe_name: str,
    current_pid: int,
    log_dir: Path,
    staging_dir: Path | None = None,
) -> None:
    """Spawn a detached PowerShell updater that replaces staged files after exit and restarts."""
    if sys.platform != "win32":
        raise RuntimeError("Tự động cập nhật file .exe chỉ hỗ trợ trên Windows.")

    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "update.log"
    script_path = write_updater_script(zip_path.parent)

    cmd = [
        _resolve_powershell_exe(),
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-WindowStyle",
        "Hidden",
        "-File",
        str(script_path),
        "-TargetPid",
        str(current_pid),
        "-InstallDir",
        str(install_dir),
        "-ExeName",
        exe_name,
        "-LogPath",
        str(log_path),
        "-ZipPath",
        str(zip_path),
    ]
    if staging_dir is not None:
        cmd.extend(["-StagingDir", str(staging_dir)])

    # Do NOT combine DETACHED_PROCESS with CREATE_NO_WINDOW: on Windows, powershell.exe
    # exits immediately without running -File when launched with DETACHED_PROCESS.
    creationflags = (
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    )
    subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
        close_fds=True,
    )
