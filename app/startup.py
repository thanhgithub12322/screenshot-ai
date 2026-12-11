"""Windows startup registry and portable resource path helpers."""

from __future__ import annotations

import sys
from pathlib import Path

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_VALUE_NAME = "ScreenshotAI"


def is_frozen() -> bool:
    """Return True when running from a PyInstaller-frozen executable."""
    return bool(getattr(sys, "frozen", False))


def get_app_root() -> Path:
    """Return the directory containing the executable or main.py."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_tessdata_dir() -> Path:
    """Locate the tessdata directory in both source and PyInstaller builds."""
    candidates: list[Path] = []
    if is_frozen():
        candidates.append(Path(sys.executable).resolve().parent / "tessdata")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "tessdata")
    candidates.append(Path(__file__).resolve().parent.parent / "tessdata")

    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def get_startup_command() -> str:
    """Build the command line stored in Windows Run registry for auto-start."""
    if is_frozen():
        return f'"{Path(sys.executable).resolve()}"'

    exe_path = Path(sys.executable).resolve()
    pythonw = exe_path.with_name("pythonw.exe")
    launcher = pythonw if pythonw.is_file() else exe_path
    main_py = get_app_root() / "main.py"
    return f'"{launcher}" "{main_py}"'


def is_startup_enabled() -> bool:
    """Return True if Screenshot AI is registered in the current user's Windows Run key."""
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, STARTUP_VALUE_NAME)
            return bool(str(value).strip())
    except OSError:
        return False


def set_startup_enabled(enabled: bool, command: str | None = None) -> tuple[bool, str]:
    """Enable or disable auto-start at Windows login for the current user."""
    if sys.platform != "win32":
        return False, "Tính năng khởi động cùng Windows chỉ hỗ trợ trên Windows."
    import winreg

    try:
        if enabled:
            cmd = command or get_startup_command()
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH) as key:
                winreg.SetValueEx(key, STARTUP_VALUE_NAME, 0, winreg.REG_SZ, cmd)
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, STARTUP_VALUE_NAME)
            except FileNotFoundError:
                pass
        return True, ""
    except OSError as exc:
        return False, f"Không thể cập nhật cài đặt khởi động cùng Windows: {exc}"
