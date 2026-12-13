"""Capture currently highlighted text from the active Windows application via Ctrl+C."""

from __future__ import annotations

import ctypes
import time

from PySide6.QtCore import QObject, QPoint, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication

from app.browser_paste import _INPUT, _INPUT_KEYBOARD, _INPUT_UNION, _KEYBDINPUT, _KEYEVENTF_KEYUP

_VK_CONTROL = 0x11
_VK_C = 0x43
_MODIFIER_VKS: tuple[int, ...] = (
    0x12,  # VK_MENU (Alt)
    0xA4,  # VK_LMENU
    0xA5,  # VK_RMENU
    0x10,  # VK_SHIFT
    0xA0,  # VK_LSHIFT
    0xA1,  # VK_RSHIFT
    0x11,  # VK_CONTROL
    0xA2,  # VK_LCONTROL
    0xA3,  # VK_RCONTROL
    0x5B,  # VK_LWIN
    0x5C,  # VK_RWIN
)


def _key_input(vk: int, flags: int = 0) -> _INPUT:
    return _INPUT(
        type=_INPUT_KEYBOARD,
        union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)),
    )


def get_clipboard_sequence_number() -> int:
    """Return the Windows clipboard sequence counter."""
    return int(ctypes.windll.user32.GetClipboardSequenceNumber())


def are_hotkey_modifiers_pressed() -> bool:
    """Return True if any Ctrl, Alt, Shift, or Win key is currently held down."""
    user32 = ctypes.windll.user32
    return any(bool(user32.GetAsyncKeyState(vk) & 0x8000) for vk in _MODIFIER_VKS)


def release_hotkey_modifiers() -> None:
    """Emit synthetic key-up events for any modifier keys currently held down."""
    user32 = ctypes.windll.user32
    events = [_key_input(vk, _KEYEVENTF_KEYUP) for vk in _MODIFIER_VKS if user32.GetAsyncKeyState(vk) & 0x8000]
    if not events:
        return
    arr = (_INPUT * len(events))(*events)
    user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))


def send_ctrl_c() -> bool:
    """Synthesize a Ctrl+C keystroke via Win32 SendInput."""
    user32 = ctypes.windll.user32
    events = (
        _key_input(_VK_CONTROL),
        _key_input(_VK_C),
        _key_input(_VK_C, _KEYEVENTF_KEYUP),
        _key_input(_VK_CONTROL, _KEYEVENTF_KEYUP),
    )
    arr = (_INPUT * len(events))(*events)
    sent = user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
    return sent == len(events)


class SelectionTextGrabber(QObject):
    """Non-blocking helper that copies highlighted text in the active app and restores clipboard."""

    captured = Signal(str, QPoint)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._mod_timer = QTimer(self)
        self._mod_timer.setInterval(15)
        self._mod_timer.timeout.connect(self._poll_modifiers)

        self._clip_timer = QTimer(self)
        self._clip_timer.setInterval(15)
        self._clip_timer.timeout.connect(self._poll_clipboard)

        self._cursor_pos = QPoint()
        self._started_at = 0.0
        self._copy_sent_at = 0.0
        self._seq_before = 0
        self._saved_text: str | None = None
        self._active = False

    def cancel(self) -> None:
        """Abort any pending capture sequence."""
        self._active = False
        self._mod_timer.stop()
        self._clip_timer.stop()

    def grab(self, cursor_pos: QPoint | None = None) -> None:
        """Copy the current selection in the foreground window and emit ``captured``."""
        self.cancel()
        self._cursor_pos = QPoint(cursor_pos) if cursor_pos is not None else QCursor.pos()
        self._started_at = time.monotonic()
        self._seq_before = get_clipboard_sequence_number()

        clipboard = QGuiApplication.clipboard()
        mime = clipboard.mimeData()
        if mime is not None and mime.hasText() and not mime.hasImage():
            self._saved_text = clipboard.text()
        else:
            self._saved_text = None

        self._active = True
        if are_hotkey_modifiers_pressed():
            self._mod_timer.start()
        else:
            self._trigger_copy()

    def _poll_modifiers(self) -> None:
        if not self._active:
            self._mod_timer.stop()
            return
        if not are_hotkey_modifiers_pressed():
            self._mod_timer.stop()
            self._trigger_copy()
            return
        if time.monotonic() - self._started_at >= 0.24:
            self._mod_timer.stop()
            release_hotkey_modifiers()
            self._trigger_copy()

    def _trigger_copy(self) -> None:
        if not self._active:
            return
        self._seq_before = get_clipboard_sequence_number()
        self._copy_sent_at = time.monotonic()
        send_ctrl_c()
        self._clip_timer.start()

    def _poll_clipboard(self) -> None:
        if not self._active:
            self._clip_timer.stop()
            return

        seq_now = get_clipboard_sequence_number()
        if seq_now != self._seq_before:
            self._clip_timer.stop()
            self._active = False
            clipboard = QGuiApplication.clipboard()
            text = clipboard.text().strip()
            if self._saved_text is not None:
                clipboard.setText(self._saved_text)
            self.captured.emit(text, self._cursor_pos)
            return

        if time.monotonic() - self._copy_sent_at >= 0.30:
            self._clip_timer.stop()
            self._active = False
            self.captured.emit("", self._cursor_pos)
