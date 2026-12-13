"""Build portable ZIP, lightweight core update ZIP, and SHA-256 manifest from dist/ScreenshotAI."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.version import APP_VERSION  # noqa: E402

CORE_RELATIVE_PATHS = (
    "ScreenshotAI.exe",
    "_internal/base_library.zip",
)
PORTABLE_ZIP_NAME = "ScreenshotAI-Portable.zip"
CORE_ZIP_NAME = "app-core.zip"
MANIFEST_NAME = "update-manifest.json"


def compute_sha256(path: Path) -> str:
    """Compute lowercase SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest(dist_dir: Path, version: str, tag_name: str) -> dict:
    """Scan dist_dir and return the release manifest mapping every file to its SHA-256 and size."""
    files: dict[str, dict[str, object]] = {}
    for file_path in sorted(dist_dir.rglob("*")):
        if not file_path.is_file():
            continue
        rel_path = file_path.relative_to(dist_dir).as_posix()
        files[rel_path] = {
            "sha256": compute_sha256(file_path),
            "size": file_path.stat().st_size,
        }

    core_paths = [p for p in CORE_RELATIVE_PATHS if p in files]
    if "ScreenshotAI.exe" not in files:
        raise FileNotFoundError(f"Không tìm thấy ScreenshotAI.exe trong '{dist_dir}'.")

    return {
        "format_version": 1,
        "version": version.lstrip("vV"),
        "tag_name": tag_name,
        "core_asset": CORE_ZIP_NAME,
        "full_asset": PORTABLE_ZIP_NAME,
        "core_paths": core_paths,
        "files": files,
    }


def _write_zip_from_paths(dist_dir: Path, rel_paths: list[str], dest_zip: Path) -> Path:
    """Create a DEFLATE ZIP archive containing the specified relative paths from dist_dir."""
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel_path in rel_paths:
            src = dist_dir / rel_path
            if src.is_file():
                zf.write(src, arcname=rel_path)
    return dest_zip


def package_release_assets(
    dist_dir: Path,
    output_dir: Path | None = None,
    version: str = APP_VERSION,
    tag_name: str | None = None,
) -> tuple[Path, Path, Path]:
    """Build portable ZIP, core-only patch ZIP, and SHA-256 manifest in output_dir."""
    resolved_dist = dist_dir.resolve()
    out_dir = (output_dir or resolved_dist.parent).resolve()
    resolved_version = version.strip().lstrip("vV") or APP_VERSION
    resolved_tag = (tag_name or f"v{resolved_version}").strip()

    manifest = build_manifest(resolved_dist, version=resolved_version, tag_name=resolved_tag)
    all_paths = list(manifest["files"].keys())
    core_paths = list(manifest["core_paths"])

    portable_zip = _write_zip_from_paths(resolved_dist, all_paths, out_dir / PORTABLE_ZIP_NAME)
    core_zip = _write_zip_from_paths(resolved_dist, core_paths, out_dir / CORE_ZIP_NAME)

    manifest_path = out_dir / MANIFEST_NAME
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return portable_zip, core_zip, manifest_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Package Screenshot AI portable & delta release assets.")
    parser.add_argument("--dist-dir", type=Path, default=PROJECT_ROOT / "dist" / "ScreenshotAI")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "dist")
    parser.add_argument("--tag", type=str, default=f"v{APP_VERSION}")
    args = parser.parse_args()

    portable_zip, core_zip, manifest_path = package_release_assets(
        dist_dir=args.dist_dir,
        output_dir=args.output_dir,
        version=args.tag.lstrip("vV"),
        tag_name=args.tag,
    )
    print(f"Created {portable_zip} ({portable_zip.stat().st_size / (1024 * 1024):.2f} MB)")
    print(f"Created {core_zip} ({core_zip.stat().st_size / (1024 * 1024):.2f} MB)")
    print(f"Created {manifest_path} ({manifest_path.stat().st_size / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
