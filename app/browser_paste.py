"""Windows browser auto-paste helper for Google AI Mode."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from app.ai_service import open_google_ai_mode
from app.capture import pil_to_qpixmap

_BROWSER_EXECUTABLES = frozenset(
    {
        "chrome.exe",
        "msedge.exe",
        "firefox.exe",
        "brave.exe",
        "opera.exe",
        "vivaldi.exe",
        "browser.exe",  # Cốc Cốc
        "arc.exe",
        "zen.exe",
    }
)

_BROWSER_SUFFIXES = (
    " - google chrome",
    " - microsoft edge",
    " — mozilla firefox",
    " - mozilla firefox",
    " - brave",
    " - opera",
    " - vivaldi",
    " - cốc cốc",
    " - arc",
    " - zen",
)

_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_VK_CONTROL = 0x11
_VK_V = 0x56


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


def get_foreground_window_info() -> tuple[int, str, str]:
    """Return ``(hwnd, executable_name_lower, window_title)`` for the active window."""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    hwnd = int(user32.GetForegroundWindow() or 0)
    if not hwnd:
        return 0, "", ""

    title_buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, title_buf, 512)
    title = title_buf.value or ""

    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe_name = ""
    if pid.value:
        # PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        hproc = kernel32.OpenProcess(0x1000, False, pid.value)
        if hproc:
            try:
                path_buf = ctypes.create_unicode_buffer(512)
                size = wintypes.DWORD(512)
                if kernel32.QueryFullProcessImageNameW(hproc, 0, path_buf, ctypes.byref(size)):
                    exe_name = Path(path_buf.value).name.lower()
            finally:
                kernel32.CloseHandle(hproc)

    return hwnd, exe_name, title


def is_browser_executable(exe_name: str) -> bool:
    """Return True if ``exe_name`` matches a known desktop web browser."""
    return exe_name.lower() in _BROWSER_EXECUTABLES


def extract_page_title(window_title: str) -> str:
    """Strip common browser suffixes from a window title."""
    clean = window_title.strip()
    lower = clean.lower()
    for suffix in _BROWSER_SUFFIXES:
        if lower.endswith(suffix):
            return clean[: len(clean) - len(suffix)].strip()
    return clean


def is_google_ai_mode_title(window_title: str) -> bool:
    """Return True when the active browser tab title looks like Google Search / AI Mode."""
    page = extract_page_title(window_title).lower()
    if not page:
        return False
    if page == "google" or page.startswith("google ") or "google search" in page:
        return True
    return any(
        token in page
        for token in (
            "ai mode",
            "chế độ ai",
            "tìm trên google",
            "tìm kiếm trên google",
            "udm=50",
        )
    )


def send_ctrl_v() -> bool:
    """Synthesize a Ctrl+V keystroke via Win32 SendInput."""
    user32 = ctypes.windll.user32

    def _key_input(vk: int, flags: int = 0) -> _INPUT:
        return _INPUT(
            type=_INPUT_KEYBOARD,
            union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)),
        )

    events = (
        _key_input(_VK_CONTROL),
        _key_input(_VK_V),
        _key_input(_VK_V, _KEYEVENTF_KEYUP),
        _key_input(_VK_CONTROL, _KEYEVENTF_KEYUP),
    )
    arr = (_INPUT * len(events))(*events)
    sent = user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
    return sent == len(events)


class GoogleAiModePaster(QObject):
    """Opens Google AI Mode and auto-pastes the screenshot image and question."""

    completed = Signal(str)
    timed_out = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(150)
        self._poll_timer.timeout.connect(self._on_poll)

        self._question = ""
        self._started_at = 0.0
        self._browser_seen_at: float | None = None
        self._ready_at: float | None = None
        self._active = False

    def start(self, image: Image.Image, question: str = "") -> None:
        """Copy ``image``, open Google AI Mode, and schedule auto-paste."""
        self.cancel()
        self._question = question.strip()
        self._started_at = time.monotonic()
        self._browser_seen_at = None
        self._ready_at = None
        self._active = True

        QGuiApplication.clipboard().setPixmap(pil_to_qpixmap(image))
        open_google_ai_mode("")
        self._poll_timer.start()

    def cancel(self) -> None:
        """Abort any pending auto-paste sequence."""
        self._active = False
        self._poll_timer.stop()

    def _on_poll(self) -> None:
        if not self._active:
            self._poll_timer.stop()
            return

        now = time.monotonic()
        if now - self._started_at > 9.0:
            self.cancel()
            self.timed_out.emit("Không phát hiện trình duyệt đang mở — ảnh vẫn ở Clipboard, hãy nhấn Ctrl+V để dán.")
            return

        _hwnd, exe_name, title = get_foreground_window_info()
        if not is_browser_executable(exe_name):
            return

        if self._browser_seen_at is None:
            self._browser_seen_at = now

        if self._ready_at is None:
            if is_google_ai_mode_title(title) and now - self._started_at >= 0.4:
                self._ready_at = now
            elif now - self._browser_seen_at >= 3.0:
                self._ready_at = now
            return

        # Wait ~0.9s after Google AI Mode tab appears so autofocus settles in the input box.
        if now - self._ready_at >= 0.9:
            self._poll_timer.stop()
            self._paste_image_then_question()

    def _paste_image_then_question(self) -> None:
        if not self._active:
            return
        send_ctrl_v()
        if not self._question:
            self._active = False
            self.completed.emit("Đã dán ảnh vào Google AI Mode.")
            return
        QTimer.singleShot(1000, self._copy_question_to_clipboard)

    def _copy_question_to_clipboard(self) -> None:
        if not self._active:
            return
        QGuiApplication.clipboard().setText(self._question)
        QTimer.singleShot(150, self._paste_question_text)

    def _paste_question_text(self) -> None:
        if not self._active:
            return
        send_ctrl_v()
        self._active = False
        self.completed.emit("Đã dán ảnh và câu hỏi vào Google AI Mode — nhấn Enter để gửi.")
