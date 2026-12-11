"""GitHub Releases update checker, downloader, and self-updater for Windows."""

from __future__ import annotations

import json
import re
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from app.version import APP_VERSION

GITHUB_API_TIMEOUT_SEC = 15
DOWNLOAD_TIMEOUT_SEC = 120


@dataclass(frozen=True)
class UpdateInfo:
    """Metadata for an available GitHub release."""

    version: str
    tag_name: str
    release_notes: str
    asset_name: str
    download_url: str
    asset_size: int
    html_url: str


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


def check_for_update(repo: str, current_version: str = APP_VERSION) -> UpdateInfo | None:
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

    asset = _select_portable_zip_asset(payload.get("assets") or [])
    if not asset:
        raise RuntimeError(
            f"Phiên bản mới {tag_name} đã có trên GitHub nhưng chưa đính kèm file .zip portable."
        )

    return UpdateInfo(
        version=tag_name.lstrip("vV"),
        tag_name=tag_name,
        release_notes=str(payload.get("body") or "").strip(),
        asset_name=str(asset.get("name") or "ScreenshotAI-Portable.zip"),
        download_url=str(asset["browser_download_url"]),
        asset_size=int(asset.get("size") or 0),
        html_url=str(payload.get("html_url") or f"https://github.com/{normalized}/releases/latest"),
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


_APPLY_UPDATE_PS1 = r"""param(
    [Parameter(Mandatory = $true)][int]$TargetPid,
    [Parameter(Mandatory = $true)][string]$ZipPath,
    [Parameter(Mandatory = $true)][string]$InstallDir,
    [Parameter(Mandatory = $true)][string]$ExeName,
    [Parameter(Mandatory = $true)][string]$LogPath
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
        Start-Sleep -Milliseconds 350
    }
    $stillRunning = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue
    if ($stillRunning) {
        Write-UpdateLog "Force stopping PID=$TargetPid"
        Stop-Process -Id $TargetPid -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 600
    }

    $staging = Join-Path (Split-Path -Parent $ZipPath) ("staging_" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $staging -Force | Out-Null
    Expand-Archive -Path $ZipPath -DestinationPath $staging -Force

    $sourceDir = $staging
    if (-not (Test-Path (Join-Path $sourceDir $ExeName))) {
        $subExe = Get-ChildItem -Path $staging -Filter $ExeName -Recurse -File | Select-Object -First 1
        if (-not $subExe) {
            throw "Could not find $ExeName in extracted update package."
        }
        $sourceDir = $subExe.DirectoryName
    }

    Write-UpdateLog "Copying updated files from '$sourceDir' to '$InstallDir'"
    Copy-Item -Path (Join-Path $sourceDir '*') -Destination $InstallDir -Recurse -Force

    $exePath = Join-Path $InstallDir $ExeName
    Write-UpdateLog "Relaunching '$exePath'"
    Start-Process -FilePath $exePath -WorkingDirectory $InstallDir

    Remove-Item -Path $staging -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -Path $ZipPath -Force -ErrorAction SilentlyContinue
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


def launch_windows_updater(
    zip_path: Path,
    install_dir: Path,
    exe_name: str,
    current_pid: int,
    log_dir: Path,
) -> None:
    """Spawn a detached PowerShell updater that replaces files after exit and restarts."""
    if sys.platform != "win32":
        raise RuntimeError("Tự động cập nhật file .exe chỉ hỗ trợ trên Windows.")

    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "update.log"
    script_path = write_updater_script(zip_path.parent)

    creationflags = (
        getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    )
    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(script_path),
            "-TargetPid",
            str(current_pid),
            "-ZipPath",
            str(zip_path),
            "-InstallDir",
            str(install_dir),
            "-ExeName",
            exe_name,
            "-LogPath",
            str(log_path),
        ],
        creationflags=creationflags,
        close_fds=True,
    )
