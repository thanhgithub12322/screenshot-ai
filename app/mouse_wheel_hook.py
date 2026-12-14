"""Global Windows low-level mouse wheel hook for modifier+scroll shortcuts."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
import threading

from PySide6.QtCore import QObject, Signal

from app.hotkey import MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, parse_scroll_hotkey

WH_MOUSE_LL = 14
HC_ACTION = 0
WM_MOUSEWHEEL = 0x020A
WM_QUIT = 0x0012

_VK_SHIFT = 0x10
_VK_CONTROL = 0x11
_VK_MENU = 0x12
_VK_LWIN = 0x5B
_VK_RWIN = 0x5C


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


def _query_win32_modifiers(user32) -> int:
    mods = 0
    if user32.GetAsyncKeyState(_VK_CONTROL) & 0x8000:
        mods |= MOD_CONTROL
    if user32.GetAsyncKeyState(_VK_MENU) & 0x8000:
        mods |= MOD_ALT
    if user32.GetAsyncKeyState(_VK_SHIFT) & 0x8000:
        mods |= MOD_SHIFT
    if (user32.GetAsyncKeyState(_VK_LWIN) & 0x8000) or (user32.GetAsyncKeyState(_VK_RWIN) & 0x8000):
        mods |= MOD_WIN
    return mods


class GlobalMouseWheelHook(QObject):
    """Captures global modifier+scroll wheel events without lagging the mouse."""

    wheel_triggered = Signal(int, int, int)  # wheel_delta, screen_x, screen_y

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._target_modifiers = 0
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._hook_handle = None
        self._hook_proc = None
        self._ready_event = threading.Event()
        self._hook_error = ""

    def is_active(self) -> bool:
        return self._target_modifiers != 0 and self._thread is not None and self._thread.is_alive()

    def register(self, shortcut: str) -> tuple[bool, str]:
        """Enable global hook for a modifier+scroll shortcut (empty disables it)."""
        clean = shortcut.strip()
        if not clean:
            self.unregister()
            return True, ""

        if sys.platform != "win32":
            return False, "Mouse wheel hook is only supported on Windows."

        try:
            mods = parse_scroll_hotkey(clean)
        except ValueError as exc:
            return False, str(exc)

        self._target_modifiers = mods
        if self._thread is not None and self._thread.is_alive():
            return True, ""

        return self._start_hook_thread()

    def unregister(self) -> None:
        """Disable and cleanly unhook the background mouse hook thread."""
        self._target_modifiers = 0
        tid = self._thread_id
        thread = self._thread
        self._thread = None
        self._thread_id = 0
        if tid and sys.platform == "win32":
            user32 = ctypes.windll.user32
            user32.PostThreadMessageW.argtypes = [
                wintypes.DWORD,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPARAM,
            ]
            user32.PostThreadMessageW.restype = wintypes.BOOL
            user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.2)
        self._hook_proc = None
        self._hook_handle = None

    def dispose(self) -> None:
        """Clean up hook resources on application shutdown."""
        self.unregister()

    def _start_hook_thread(self) -> tuple[bool, str]:
        self._ready_event.clear()
        self._hook_error = ""
        thread = threading.Thread(target=self._hook_loop, name="MouseWheelHook", daemon=True)
        self._thread = thread
        thread.start()
        self._ready_event.wait(timeout=2.0)
        if self._hook_error:
            err = self._hook_error
            self.unregister()
            return False, err
        return True, ""

    def _hook_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        lresult_type = ctypes.c_ssize_t
        hook_proc_type = ctypes.WINFUNCTYPE(lresult_type, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        user32.SetWindowsHookExW.argtypes = [
            ctypes.c_int,
            hook_proc_type,
            wintypes.HINSTANCE,
            wintypes.DWORD,
        ]
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = [
            wintypes.HHOOK,
            ctypes.c_int,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.CallNextHookEx.restype = lresult_type
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.GetMessageW.restype = wintypes.BOOL
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD

        self._thread_id = int(kernel32.GetCurrentThreadId())

        def low_level_mouse_proc(n_code: int, w_param: int, l_param: int) -> int:
            target_mods = self._target_modifiers
            if n_code == HC_ACTION and w_param == WM_MOUSEWHEEL and target_mods != 0:
                if _query_win32_modifiers(user32) == target_mods:
                    info = _MSLLHOOKSTRUCT.from_address(l_param)
                    delta = ctypes.c_short(info.mouseData >> 16).value
                    if delta != 0:
                        self.wheel_triggered.emit(int(delta), int(info.pt.x), int(info.pt.y))
                        return 1
            return int(user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param))

        cb = hook_proc_type(low_level_mouse_proc)
        self._hook_proc = cb
        hmod = kernel32.GetModuleHandleW(None)
        hhook = user32.SetWindowsHookExW(WH_MOUSE_LL, cb, hmod, 0)
        self._hook_handle = hhook
        if not hhook:
            err_code = ctypes.GetLastError()
            self._hook_error = f"Không thể cài đặt hook cuộn chuột toàn cục (mã lỗi {err_code})."
            self._ready_event.set()
            return

        self._ready_event.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._hook_handle:
            user32.UnhookWindowsHookEx(self._hook_handle)
            self._hook_handle = None
