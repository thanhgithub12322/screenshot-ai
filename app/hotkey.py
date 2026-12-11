"""Global Windows hotkey registration integrated with the Qt event loop."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, QTimer, Signal

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

SPECIAL_KEYS: dict[str, int] = {
    "SPACE": 0x20,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "PRINTSCREEN": 0x2C,
    "PRTSC": 0x2C,
    "INSERT": 0x2D,
    "DELETE": 0x2E,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    **{f"F{i}": 0x6F + i for i in range(1, 13)},
}


def parse_hotkey(shortcut: str) -> tuple[int, int]:
    """Parse a shortcut string like 'Ctrl+Shift+Q' into (modifiers, vk_code)."""
    parts = [p.strip().upper() for p in shortcut.split("+") if p.strip()]
    if not parts:
        raise ValueError("Hotkey cannot be empty.")

    modifiers = 0
    key_token: str | None = None

    for part in parts:
        if part in ("CTRL", "CONTROL"):
            modifiers |= MOD_CONTROL
        elif part == "SHIFT":
            modifiers |= MOD_SHIFT
        elif part == "ALT":
            modifiers |= MOD_ALT
        elif part in ("WIN", "META", "SUPER"):
            modifiers |= MOD_WIN
        else:
            if key_token is not None:
                raise ValueError(f"Multiple main keys in hotkey: '{shortcut}'")
            key_token = part

    if key_token is None:
        raise ValueError(f"Missing main key in hotkey: '{shortcut}'")
    if modifiers == 0:
        raise ValueError("Global hotkey should include at least one modifier (Ctrl, Alt, Shift, or Win).")

    if len(key_token) == 1 and ("A" <= key_token <= "Z" or "0" <= key_token <= "9"):
        vk_code = ord(key_token)
    elif key_token in SPECIAL_KEYS:
        vk_code = SPECIAL_KEYS[key_token]
    else:
        raise ValueError(f"Unsupported key '{key_token}' in hotkey '{shortcut}'.")

    return modifiers | MOD_NOREPEAT, vk_code


class _HotkeyNativeFilter(QAbstractNativeEventFilter):
    """Qt native event filter that listens for Windows WM_HOTKEY messages."""

    def __init__(self, hotkey_id: int, on_trigger) -> None:
        super().__init__()
        self._hotkey_id = hotkey_id
        self._on_trigger = on_trigger

    def nativeEventFilter(self, event_type, message):  # noqa: N802 (Qt override)
        if event_type == b"windows_generic_MSG" or event_type == "windows_generic_MSG":
            msg = ctypes.wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self._hotkey_id:
                self._on_trigger()
                return True, 0
        return False, 0


class GlobalHotkeyManager(QObject):
    """Registers and manages a Windows global hotkey."""

    triggered = Signal()

    def __init__(self, app, hotkey_id: int = 1) -> None:
        super().__init__(app)
        self._app = app
        self._hotkey_id = hotkey_id
        self._registered = False
        self._filter = _HotkeyNativeFilter(hotkey_id, lambda: QTimer.singleShot(0, self.triggered.emit))
        self._app.installNativeEventFilter(self._filter)

    def register(self, shortcut: str) -> tuple[bool, str]:
        """Register (or re-register) the given shortcut. Returns (success, error_message)."""
        self.unregister()
        if sys.platform != "win32":
            return False, "Global hotkey is only supported on Windows."

        try:
            modifiers, vk_code = parse_hotkey(shortcut)
        except ValueError as exc:
            return False, str(exc)

        ok = ctypes.windll.user32.RegisterHotKey(None, self._hotkey_id, modifiers, vk_code)
        if not ok:
            err = ctypes.GetLastError()
            return False, f"Không thể đăng ký phím tắt '{shortcut}' (mã lỗi {err}). Có thể phím này đang được ứng dụng khác sử dụng."

        self._registered = True
        return True, ""

    def unregister(self) -> None:
        """Unregister the active global hotkey if registered."""
        if self._registered and sys.platform == "win32":
            ctypes.windll.user32.UnregisterHotKey(None, self._hotkey_id)
            self._registered = False

    def dispose(self) -> None:
        """Clean up hotkey registration and native event filter."""
        self.unregister()
        self._app.removeNativeEventFilter(self._filter)
