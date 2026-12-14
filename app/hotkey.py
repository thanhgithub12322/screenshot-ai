"""Global Windows hotkey registration integrated with the Qt event loop."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, QTimer, Qt, Signal

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

SPECIAL_KEYS: dict[str, int] = {
    "BACKSPACE": 0x08,
    "BACK": 0x08,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "PAUSE": 0x13,
    "BREAK": 0x13,
    "CAPSLOCK": 0x14,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "SPACE": 0x20,
    "PAGEUP": 0x21,
    "PGUP": 0x21,
    "PAGEDOWN": 0x22,
    "PGDN": 0x22,
    "END": 0x23,
    "HOME": 0x24,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
    "PRINTSCREEN": 0x2C,
    "PRTSC": 0x2C,
    "PRINT": 0x2C,
    "INSERT": 0x2D,
    "INS": 0x2D,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "APPS": 0x5D,
    "MENU": 0x5D,
    "NUMLOCK": 0x90,
    "SCROLLLOCK": 0x91,
    # Numpad
    **{f"NUMPAD{i}": 0x60 + i for i in range(10)},
    **{f"NUM{i}": 0x60 + i for i in range(10)},
    "NUMPADMUL": 0x6A,
    "MULTIPLY": 0x6A,
    "NUMPADADD": 0x6B,
    "ADD": 0x6B,
    "NUMPADSUB": 0x6D,
    "SUBTRACT": 0x6D,
    "NUMPADDEC": 0x6E,
    "DECIMAL": 0x6E,
    "NUMPADDIV": 0x6F,
    "DIVIDE": 0x6F,
    # Function keys F1..F24
    **{f"F{i}": 0x6F + i for i in range(1, 25)},
    # Punctuation / OEM keys (US layout VK codes)
    ";": 0xBA,
    "SEMICOLON": 0xBA,
    "=": 0xBB,
    "EQUAL": 0xBB,
    "PLUS": 0xBB,
    ",": 0xBC,
    "COMMA": 0xBC,
    "-": 0xBD,
    "MINUS": 0xBD,
    ".": 0xBE,
    "PERIOD": 0xBE,
    "/": 0xBF,
    "SLASH": 0xBF,
    "`": 0xC0,
    "BACKQUOTE": 0xC0,
    "GRAVE": 0xC0,
    "TILDE": 0xC0,
    "[": 0xDB,
    "BRACKETLEFT": 0xDB,
    "\\": 0xDC,
    "BACKSLASH": 0xDC,
    "]": 0xDD,
    "BRACKETRIGHT": 0xDD,
    "'": 0xDE,
    "QUOTE": 0xDE,
    "APOSTROPHE": 0xDE,
}

# Keys that Windows allows as single-key global hotkeys without requiring Ctrl/Alt/Shift/Win.
STANDALONE_ALLOWED_VKS: frozenset[int] = frozenset(
    {
        0x13,  # Pause/Break
        0x2C,  # PrintScreen
        0x2D,  # Insert
        0x91,  # ScrollLock
        *range(0x70, 0x88),  # F1..F24
    }
)

_MODIFIER_QT_KEYS = frozenset(
    {
        Qt.Key.Key_Control,
        Qt.Key.Key_Shift,
        Qt.Key.Key_Alt,
        Qt.Key.Key_AltGr,
        Qt.Key.Key_Meta,
        Qt.Key.Key_Super_L,
        Qt.Key.Key_Super_R,
    }
)

_MODIFIER_VK_CODES = frozenset({0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5})

_VK_CANONICAL_NAMES: dict[int, str] = {
    0x08: "Backspace",
    0x09: "Tab",
    0x0D: "Enter",
    0x13: "Pause",
    0x14: "CapsLock",
    0x1B: "Esc",
    0x20: "Space",
    0x21: "PageUp",
    0x22: "PageDown",
    0x23: "End",
    0x24: "Home",
    0x25: "Left",
    0x26: "Up",
    0x27: "Right",
    0x28: "Down",
    0x2C: "PrintScreen",
    0x2D: "Insert",
    0x2E: "Delete",
    0x5D: "Menu",
    0x90: "NumLock",
    0x91: "ScrollLock",
    **{0x60 + i: f"Numpad{i}" for i in range(10)},
    0x6A: "NumpadMul",
    0x6B: "NumpadAdd",
    0x6D: "NumpadSub",
    0x6E: "NumpadDec",
    0x6F: "NumpadDiv",
    **{0x6F + i: f"F{i}" for i in range(1, 25)},
    0xBA: ";",
    0xBB: "=",
    0xBC: ",",
    0xBD: "-",
    0xBE: ".",
    0xBF: "/",
    0xC0: "`",
    0xDB: "[",
    0xDC: "\\",
    0xDD: "]",
    0xDE: "'",
}

_QT_KEY_TO_NAME: dict[int, str] = {
    Qt.Key.Key_Backspace: "Backspace",
    Qt.Key.Key_Tab: "Tab",
    Qt.Key.Key_Backtab: "Tab",
    Qt.Key.Key_Return: "Enter",
    Qt.Key.Key_Enter: "Enter",
    Qt.Key.Key_Pause: "Pause",
    Qt.Key.Key_CapsLock: "CapsLock",
    Qt.Key.Key_Escape: "Esc",
    Qt.Key.Key_Space: "Space",
    Qt.Key.Key_PageUp: "PageUp",
    Qt.Key.Key_PageDown: "PageDown",
    Qt.Key.Key_End: "End",
    Qt.Key.Key_Home: "Home",
    Qt.Key.Key_Left: "Left",
    Qt.Key.Key_Up: "Up",
    Qt.Key.Key_Right: "Right",
    Qt.Key.Key_Down: "Down",
    Qt.Key.Key_Print: "PrintScreen",
    Qt.Key.Key_SysReq: "PrintScreen",
    Qt.Key.Key_Insert: "Insert",
    Qt.Key.Key_Delete: "Delete",
    Qt.Key.Key_Menu: "Menu",
    Qt.Key.Key_NumLock: "NumLock",
    Qt.Key.Key_ScrollLock: "ScrollLock",
    Qt.Key.Key_Semicolon: ";",
    Qt.Key.Key_Equal: "=",
    Qt.Key.Key_Plus: "=",
    Qt.Key.Key_Comma: ",",
    Qt.Key.Key_Minus: "-",
    Qt.Key.Key_Period: ".",
    Qt.Key.Key_Slash: "/",
    Qt.Key.Key_QuoteLeft: "`",
    Qt.Key.Key_AsciiTilde: "`",
    Qt.Key.Key_BracketLeft: "[",
    Qt.Key.Key_Backslash: "\\",
    Qt.Key.Key_BracketRight: "]",
    Qt.Key.Key_Apostrophe: "'",
    Qt.Key.Key_QuoteDbl: "'",
    **{getattr(Qt.Key, f"Key_F{i}"): f"F{i}" for i in range(1, 25)},
    **{ord(c): c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
}


def format_qt_modifiers(modifiers: Qt.KeyboardModifier | int) -> list[str]:
    """Return ordered modifier token list for Qt keyboard modifiers."""
    mods_int = int(modifiers.value) if hasattr(modifiers, "value") else int(modifiers)
    tokens: list[str] = []
    if mods_int & int(Qt.KeyboardModifier.ControlModifier.value):
        tokens.append("Ctrl")
    if mods_int & int(Qt.KeyboardModifier.AltModifier.value):
        tokens.append("Alt")
    if mods_int & int(Qt.KeyboardModifier.ShiftModifier.value):
        tokens.append("Shift")
    if mods_int & int(Qt.KeyboardModifier.MetaModifier.value):
        tokens.append("Win")
    return tokens


def qt_key_to_hotkey_string(
    key: int,
    modifiers: Qt.KeyboardModifier | int,
    native_vk: int = 0,
) -> str | None:
    """Convert a Qt key event's components into a canonical hotkey string, or None for modifiers-only."""
    if key in _MODIFIER_QT_KEYS or native_vk in _MODIFIER_VK_CODES:
        return None

    key_name: str | None = None
    if native_vk > 0:
        if 0x41 <= native_vk <= 0x5A or 0x30 <= native_vk <= 0x39:
            key_name = chr(native_vk)
        elif native_vk in _VK_CANONICAL_NAMES:
            key_name = _VK_CANONICAL_NAMES[native_vk]

    if key_name is None:
        mods_int = int(modifiers.value) if hasattr(modifiers, "value") else int(modifiers)
        is_keypad = bool(mods_int & int(Qt.KeyboardModifier.KeypadModifier.value))
        if is_keypad and Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            key_name = f"Numpad{key - Qt.Key.Key_0}"
        elif is_keypad and key == Qt.Key.Key_Asterisk:
            key_name = "NumpadMul"
        elif is_keypad and key == Qt.Key.Key_Plus:
            key_name = "NumpadAdd"
        elif is_keypad and key == Qt.Key.Key_Minus:
            key_name = "NumpadSub"
        elif is_keypad and key == Qt.Key.Key_Period:
            key_name = "NumpadDec"
        elif is_keypad and key == Qt.Key.Key_Slash:
            key_name = "NumpadDiv"
        else:
            key_name = _QT_KEY_TO_NAME.get(key)

    if not key_name:
        return None

    tokens = format_qt_modifiers(modifiers)
    tokens.append(key_name)
    return "+".join(tokens)


def parse_hotkey(shortcut: str) -> tuple[int, int]:
    """Parse a shortcut string like 'Ctrl+Shift+Q' into (modifiers, vk_code)."""
    parts = [p.strip().upper() for p in shortcut.split("+") if p.strip()]
    if not parts:
        raise ValueError("Phím tắt không được để trống.")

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
                raise ValueError(f"Có nhiều phím chính trong phím tắt: '{shortcut}'")
            key_token = part

    if key_token is None:
        raise ValueError(f"Thiếu phím chính trong phím tắt: '{shortcut}'")

    if len(key_token) == 1 and ("A" <= key_token <= "Z" or "0" <= key_token <= "9"):
        vk_code = ord(key_token)
    elif key_token in SPECIAL_KEYS:
        vk_code = SPECIAL_KEYS[key_token]
    else:
        raise ValueError(f"Phím '{key_token}' chưa được hỗ trợ trong '{shortcut}'.")

    if modifiers == 0 and vk_code not in STANDALONE_ALLOWED_VKS:
        raise ValueError(
            "Phím tắt toàn cục cần ít nhất 1 phím bổ trợ (Ctrl, Alt, Shift hoặc Win), "
            "trừ các phím đặc biệt như F1–F24, PrintScreen, Insert, Pause."
        )

    return modifiers | MOD_NOREPEAT, vk_code


_SCROLL_TOKENS = frozenset({"SCROLL", "WHEEL", "MOUSEWHEEL"})


def parse_scroll_hotkey(shortcut: str) -> int:
    """Parse a modifier+scroll combo like 'Ctrl+Alt+Scroll' into a Win32 modifier bitmask."""
    parts = [p.strip().upper() for p in shortcut.split("+") if p.strip()]
    if not parts:
        raise ValueError("Phím cuộn phóng to không được để trống.")

    modifiers = 0
    has_scroll = False
    for part in parts:
        if part in ("CTRL", "CONTROL"):
            modifiers |= MOD_CONTROL
        elif part == "SHIFT":
            modifiers |= MOD_SHIFT
        elif part == "ALT":
            modifiers |= MOD_ALT
        elif part in ("WIN", "META", "SUPER"):
            modifiers |= MOD_WIN
        elif part in _SCROLL_TOKENS:
            if has_scroll:
                raise ValueError(f"Lặp từ khóa 'Scroll' trong '{shortcut}'.")
            has_scroll = True
        else:
            raise ValueError(
                f"Phím '{part}' không hợp lệ cho tổ hợp cuộn chuột. "
                "Hãy dùng phím bổ trợ + Scroll (vd: Ctrl+Alt+Scroll)."
            )

    if not has_scroll:
        raise ValueError(f"Thiếu '+Scroll' trong tổ hợp '{shortcut}' (vd: Ctrl+Alt+Scroll).")
    if modifiers == 0:
        raise ValueError("Cần giữ ít nhất 1 phím bổ trợ (Ctrl, Alt, Shift hoặc Win) kèm cuộn chuột.")
    return modifiers


def normalize_scroll_hotkey(shortcut: str) -> str:
    """Validate and return canonical string like 'Ctrl+Alt+Scroll'."""
    mods = parse_scroll_hotkey(shortcut)
    tokens: list[str] = []
    if mods & MOD_CONTROL:
        tokens.append("Ctrl")
    if mods & MOD_ALT:
        tokens.append("Alt")
    if mods & MOD_SHIFT:
        tokens.append("Shift")
    if mods & MOD_WIN:
        tokens.append("Win")
    tokens.append("Scroll")
    return "+".join(tokens)


def format_scroll_hotkey_from_qt(modifiers: Qt.KeyboardModifier | int) -> str | None:
    """Convert Qt keyboard modifiers into '<Mods>+Scroll', or None if no modifiers held."""
    tokens = format_qt_modifiers(modifiers)
    if not tokens:
        return None
    tokens.append("Scroll")
    return "+".join(tokens)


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
