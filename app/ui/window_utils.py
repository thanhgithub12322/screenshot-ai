"""Window Z-order and activation helpers for Windows and Qt."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget

_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010
_SWP_SHOWWINDOW = 0x0040


def _configure_win32_user32():
    """Return ctypes user32 handle with explicit 64-bit-safe signatures."""
    user32 = ctypes.windll.user32
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.AttachThreadInput.restype = wintypes.BOOL
    return user32


def _activate_win32_window(hwnd_val: int, *, keep_on_top: bool) -> None:
    """Bring ``hwnd_val`` to the front on Windows without leaving it permanently topmost."""
    user32 = _configure_win32_user32()
    hwnd = wintypes.HWND(hwnd_val)

    if keep_on_top:
        user32.SetWindowPos(
            hwnd,
            wintypes.HWND(_HWND_TOPMOST),
            0,
            0,
            0,
            0,
            _SWP_NOMOVE | _SWP_NOSIZE | _SWP_SHOWWINDOW,
        )
    else:
        # Pulse TOPMOST -> NOTOPMOST so the window surfaces above other apps when opened,
        # while clearing WS_EX_TOPMOST so Alt+Tab immediately switches away from it.
        user32.SetWindowPos(
            hwnd,
            wintypes.HWND(_HWND_TOPMOST),
            0,
            0,
            0,
            0,
            _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
        )
        user32.SetWindowPos(
            hwnd,
            wintypes.HWND(_HWND_NOTOPMOST),
            0,
            0,
            0,
            0,
            _SWP_NOMOVE | _SWP_NOSIZE | _SWP_SHOWWINDOW,
        )

    fg_hwnd = user32.GetForegroundWindow()
    if fg_hwnd and int(fg_hwnd) != hwnd_val:
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None)
        cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
            try:
                user32.SetForegroundWindow(hwnd)
            finally:
                if attached:
                    user32.AttachThreadInput(cur_tid, fg_tid, False)
            return

    user32.SetForegroundWindow(hwnd)


def bring_window_to_front(window: QWidget, *, keep_on_top: bool = False) -> None:
    """Show, raise, and focus ``window`` without forcing permanent Always-on-Top."""
    if window.isMinimized():
        window.showNormal()
    else:
        window.show()
    window.raise_()
    window.activateWindow()

    if sys.platform == "win32" and QGuiApplication.platformName() == "windows":
        hwnd_val = int(window.winId())
        if hwnd_val:
            _activate_win32_window(hwnd_val, keep_on_top=keep_on_top)


def set_window_pinned(window: QWidget, pinned: bool) -> None:
    """Apply or clear ``WindowStaysOnTopHint`` while keeping ``window`` visible and focused."""
    currently_pinned = bool(window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
    if currently_pinned != pinned:
        window.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, pinned)
    bring_window_to_front(window, keep_on_top=pinned)


def resize_window_clamped(
    window: QWidget,
    width: int,
    height: int,
    *,
    min_width: int = 480,
    min_height: int = 340,
    center: bool = False,
) -> None:
    """Resize ``window`` within available screen bounds and optionally center it."""
    screen_obj = window.screen() or QGuiApplication.primaryScreen()
    if screen_obj is None:
        window.resize(width, height)
        return
    screen = screen_obj.availableGeometry()
    w = min(width, max(min_width, screen.width() - 32))
    h = min(height, max(min_height, screen.height() - 32))
    window.resize(w, h)
    if center:
        x = screen.x() + (screen.width() - w) // 2
        y = screen.y() + (screen.height() - h) // 2
        window.move(x, y)
    else:
        new_x = max(screen.left() + 8, min(window.x(), screen.right() - w - 8))
        new_y = max(screen.top() + 8, min(window.y(), screen.bottom() - h - 8))
        if new_x != window.x() or new_y != window.y():
            window.move(new_x, new_y)
