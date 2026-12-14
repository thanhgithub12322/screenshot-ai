"""Silky-smooth screen magnifier supporting GPU fullscreen zoom and floating glass lens."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import sys
import time

import mss
from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QGuiApplication,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShowEvent,
)
from PySide6.QtWidgets import QWidget

from app.config import (
    DEFAULT_MAGNIFIER_MODE,
    DEFAULT_MAGNIFIER_SMOOTHNESS,
    DEFAULT_MAGNIFIER_ZOOM,
    DEFAULT_UI_THEME,
    MAGNIFIER_SMOOTHNESS_PRESETS,
    MAX_MAGNIFIER_ZOOM,
    AppConfig,
)
from app.ui.styles import get_theme

_WDA_EXCLUDEFROMCAPTURE = 0x00000011
_MONITOR_DEFAULTTONEAREST = 0x00000002
_LENS_WIDTH = 380
_LENS_HEIGHT = 250


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def compute_next_zoom(
    current_target: float,
    wheel_delta: int,
    *,
    min_zoom: float = 1.0,
    max_zoom: float = MAX_MAGNIFIER_ZOOM,
    step_factor: float = 1.18,
) -> float:
    """Compute the next multiplicative target zoom from a mouse wheel delta."""
    if wheel_delta == 0:
        return max(min_zoom, min(max_zoom, current_target))
    notches = wheel_delta / 120.0
    next_val = max(min_zoom, current_target) * (step_factor ** notches)
    if next_val <= 1.04:
        return min_zoom
    return max(min_zoom, min(max_zoom, next_val))


def compute_cursor_anchored_offset(
    cursor_x: float,
    cursor_y: float,
    zoom: float,
    mon_left: int,
    mon_top: int,
    mon_width: int,
    mon_height: int,
) -> tuple[float, float]:
    """Return ``(x_offset, y_offset)`` keeping the pixel under the cursor anchored."""
    z = max(1.0, float(zoom))
    w = max(1, int(mon_width))
    h = max(1, int(mon_height))
    u = max(0.0, min(1.0, (cursor_x - mon_left) / w))
    v = max(0.0, min(1.0, (cursor_y - mon_top) / h))
    view_w = w / z
    view_h = h / z
    return (
        mon_left + u * (w - view_w),
        mon_top + v * (h - view_h),
    )


def exp_lerp(current: float, target: float, speed: float, dt: float) -> float:
    """Frame-rate independent exponential smoothing toward ``target``."""
    clamped_dt = max(0.0, min(0.1, dt))
    alpha = 1.0 - math.exp(-max(0.1, speed) * clamped_dt)
    return current + (target - current) * alpha


def get_physical_cursor_pos() -> tuple[int, int]:
    """Return physical desktop cursor coordinates ``(x, y)``."""
    if sys.platform == "win32":
        pt = _POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return int(pt.x), int(pt.y)
    pos = QCursor.pos()
    return int(pos.x()), int(pos.y())


def get_monitor_rect_at(x: int, y: int) -> tuple[int, int, int, int]:
    """Return physical ``(left, top, width, height)`` of the monitor containing ``(x, y)``."""
    if sys.platform == "win32":
        user32 = ctypes.windll.user32
        pt = _POINT(x, y)
        hmon = user32.MonitorFromPoint(pt, _MONITOR_DEFAULTTONEAREST)
        if hmon:
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                r = info.rcMonitor
                return int(r.left), int(r.top), max(1, int(r.right - r.left)), max(1, int(r.bottom - r.top))
        w = max(1, int(user32.GetSystemMetrics(0)))
        h = max(1, int(user32.GetSystemMetrics(1)))
        return 0, 0, w, h

    screen = QGuiApplication.primaryScreen()
    if screen is not None:
        geo = screen.geometry()
        return geo.left(), geo.top(), max(1, geo.width()), max(1, geo.height())
    return 0, 0, 1920, 1080


class _Win32FullscreenMagnifier:
    """Thin wrapper over Windows Magnification.dll DWM fullscreen zoom."""

    def __init__(self) -> None:
        self._mag = None
        self._initialized = False
        self._last_smoothing: bool | None = None

    def _ensure_loaded(self) -> bool:
        if sys.platform != "win32":
            return False
        if self._mag is None:
            try:
                mag = ctypes.windll.LoadLibrary("Magnification.dll")
                mag.MagInitialize.restype = wintypes.BOOL
                mag.MagUninitialize.restype = wintypes.BOOL
                mag.MagSetFullscreenTransform.argtypes = [ctypes.c_float, ctypes.c_int, ctypes.c_int]
                mag.MagSetFullscreenTransform.restype = wintypes.BOOL
                mag.MagSetFullscreenUseBitmapSmoothing.argtypes = [wintypes.BOOL]
                mag.MagSetFullscreenUseBitmapSmoothing.restype = wintypes.BOOL
                self._mag = mag
            except OSError:
                return False
        if not self._initialized:
            self._initialized = bool(self._mag.MagInitialize())
            self._last_smoothing = None
        return self._initialized

    def apply(self, zoom: float, x_offset: int, y_offset: int, *, bitmap_smoothing: bool) -> bool:
        if not self._ensure_loaded() or self._mag is None:
            return False
        if self._last_smoothing is not bitmap_smoothing:
            self._mag.MagSetFullscreenUseBitmapSmoothing(bool(bitmap_smoothing))
            self._last_smoothing = bitmap_smoothing
        return bool(self._mag.MagSetFullscreenTransform(float(max(1.0, zoom)), int(x_offset), int(y_offset)))

    def reset(self) -> None:
        if not self._initialized or self._mag is None:
            return
        try:
            self._mag.MagSetFullscreenTransform(1.0, 0, 0)
        finally:
            self._mag.MagUninitialize()
            self._initialized = False
            self._last_smoothing = None


class _GlassLensWidget(QWidget):
    """Click-through, capture-excluded floating glass loupe following the cursor."""

    def __init__(self, theme_key: str = DEFAULT_UI_THEME) -> None:
        super().__init__(None)
        self._theme = get_theme(theme_key)
        self._zoom = 1.0
        self._bitmap_smoothing = True
        self._pixmap = QPixmap()
        self._sct: mss.MSS | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.resize(_LENS_WIDTH, _LENS_HEIGHT)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        if sys.platform == "win32":
            hwnd = int(self.winId())
            ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, _WDA_EXCLUDEFROMCAPTURE)

    def set_theme(self, theme_key: str) -> None:
        self._theme = get_theme(theme_key)
        if self.isVisible():
            self.update()

    def update_view(
        self,
        *,
        cursor_x: int,
        cursor_y: int,
        zoom: float,
        bitmap_smoothing: bool,
    ) -> None:
        """Capture around physical ``(cursor_x, cursor_y)`` and move the lens smoothly."""
        self._zoom = max(1.0, zoom)
        self._bitmap_smoothing = bitmap_smoothing

        screen = QGuiApplication.screenAt(QPoint(round(cursor_x), round(cursor_y)))
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        dpr = screen.devicePixelRatio() if screen is not None else 1.0

        phys_lens_w = max(16, round(_LENS_WIDTH * dpr))
        phys_lens_h = max(16, round(_LENS_HEIGHT * dpr))
        src_w = max(8, round(phys_lens_w / self._zoom))
        src_h = max(8, round(phys_lens_h / self._zoom))

        mon_l, mon_t, mon_w, mon_h = get_monitor_rect_at(cursor_x, cursor_y)
        src_x = max(mon_l, min(mon_l + mon_w - src_w, cursor_x - src_w // 2))
        src_y = max(mon_t, min(mon_t + mon_h - src_h, cursor_y - src_h // 2))

        if self._sct is None:
            self._sct = mss.MSS()
        raw = self._sct.grab({"left": int(src_x), "top": int(src_y), "width": int(src_w), "height": int(src_h)})
        qimg = QImage(raw.bgra, raw.width, raw.height, raw.width * 4, QImage.Format.Format_RGB32).copy()
        self._pixmap = QPixmap.fromImage(qimg)

        logical_cx = round(cursor_x / max(0.5, dpr))
        logical_cy = round(cursor_y / max(0.5, dpr))
        geo = screen.geometry() if screen is not None else QRect(0, 0, 1920, 1080)
        lx = max(geo.left(), min(geo.right() - _LENS_WIDTH, logical_cx - _LENS_WIDTH // 2))
        ly = max(geo.top(), min(geo.bottom() - _LENS_HEIGHT, logical_cy - _LENS_HEIGHT // 2))

        if not self.isVisible():
            self.move(lx, ly)
            self.show()
        else:
            self.move(lx, ly)
        self.update()

    def hide_lens(self) -> None:
        if self.isVisible():
            self.hide()
        if self._sct is not None:
            self._sct.close()
            self._sct = None

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self._bitmap_smoothing)

        outer = QRectF(3.0, 3.0, self.width() - 6.0, self.height() - 6.0)
        clip = QPainterPath()
        clip.addRoundedRect(outer, 18.0, 18.0)

        painter.save()
        painter.setClipPath(clip)
        if not self._pixmap.isNull():
            painter.drawPixmap(outer.toRect(), self._pixmap)
        else:
            painter.fillRect(outer, QColor(15, 23, 42, 220))

        # Subtle center reticle
        cx = outer.center().x()
        cy = outer.center().y()
        reticle_pen = QPen(QColor(255, 255, 255, 160), 1.2)
        painter.setPen(reticle_pen)
        painter.drawLine(QPointF(cx - 8, cy), QPointF(cx + 8, cy))
        painter.drawLine(QPointF(cx, cy - 8), QPointF(cx, cy + 8))

        # Zoom badge pill in top-right corner
        badge_text = f"🔍 {self._zoom:.2f}×"
        metrics = painter.fontMetrics()
        bw = metrics.horizontalAdvance(badge_text) + 16
        bh = 24
        badge_rect = QRectF(outer.right() - bw - 10, outer.top() + 10, bw, bh)
        r_bg, g_bg, b_bg, a_bg = self._theme.overlay_pill_rgba
        painter.setPen(QPen(QColor(self._theme.overlay_pill_border), 1.0))
        painter.setBrush(QColor(r_bg, g_bg, b_bg, a_bg))
        painter.drawRoundedRect(badge_rect, 10.0, 10.0)
        painter.setPen(QColor(self._theme.overlay_pill_text))
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_text)
        painter.restore()

        # Crisp themed glass border
        painter.setPen(QPen(QColor(self._theme.overlay_border), 2.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(outer, 18.0, 18.0)


class SmoothMagnifierController(QObject):
    """Coordinates smooth cursor-anchored zooming in fullscreen or lens mode."""

    state_changed = Signal(bool, float)  # is_active, current_zoom

    def __init__(self, config: AppConfig, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self._enabled = config.magnifier_enabled
        self._mode = config.magnifier_mode if config.magnifier_mode in ("fullscreen", "lens") else DEFAULT_MAGNIFIER_MODE
        self._smoothness = (
            config.magnifier_smoothness
            if config.magnifier_smoothness in MAGNIFIER_SMOOTHNESS_PRESETS
            else DEFAULT_MAGNIFIER_SMOOTHNESS
        )
        self._default_zoom = config.effective_magnifier_zoom() if hasattr(config, "effective_magnifier_zoom") else DEFAULT_MAGNIFIER_ZOOM
        self._bitmap_smoothing = config.magnifier_bitmap_smoothing

        self._target_zoom = 1.0
        self._current_zoom = 1.0
        self._offset_x = 0.0
        self._offset_y = 0.0
        self._offset_initialized = False
        self._last_tick = 0.0
        self._last_emitted_active = False

        self._win32_mag = _Win32FullscreenMagnifier()
        self._lens: _GlassLensWidget | None = None

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(8)
        self._timer.timeout.connect(self._on_tick)

    def is_active(self) -> bool:
        return self._target_zoom > 1.001 or self._current_zoom > 1.004

    def current_zoom(self) -> float:
        return self._current_zoom

    def target_zoom(self) -> float:
        return self._target_zoom

    def update_config(self, config: AppConfig) -> None:
        """Apply updated magnifier configuration dynamically."""
        prev_mode = self._mode
        self._config = config
        self._enabled = config.magnifier_enabled
        self._mode = config.magnifier_mode if config.magnifier_mode in ("fullscreen", "lens") else DEFAULT_MAGNIFIER_MODE
        self._smoothness = (
            config.magnifier_smoothness
            if config.magnifier_smoothness in MAGNIFIER_SMOOTHNESS_PRESETS
            else DEFAULT_MAGNIFIER_SMOOTHNESS
        )
        self._default_zoom = config.effective_magnifier_zoom()
        self._bitmap_smoothing = config.magnifier_bitmap_smoothing

        if self._lens is not None:
            self._lens.set_theme(config.ui_theme)

        if not self._enabled:
            self.reset(immediate=True)
            return

        if prev_mode != self._mode and self.is_active():
            if prev_mode == "fullscreen":
                self._win32_mag.reset()
            elif self._lens is not None:
                self._lens.hide_lens()
            self._sync_timer_interval()

    def on_wheel(self, delta: int, _screen_x: int = 0, _screen_y: int = 0) -> None:
        """Adjust target zoom smoothly in response to a mouse wheel notch."""
        if not self._enabled or delta == 0:
            return
        new_target = compute_next_zoom(
            self._target_zoom,
            delta,
            min_zoom=1.0,
            max_zoom=MAX_MAGNIFIER_ZOOM,
        )
        self._set_target_zoom(new_target)

    def toggle(self) -> None:
        """Toggle between 1.0x and the configured default zoom level."""
        if not self._enabled:
            return
        if self._target_zoom > 1.04:
            self._set_target_zoom(1.0)
        else:
            self._set_target_zoom(self._default_zoom)

    def reset(self, *, immediate: bool = False) -> None:
        """Zoom back to 1.0x (smoothly unless ``immediate=True``)."""
        if immediate:
            self._timer.stop()
            self._target_zoom = 1.0
            self._current_zoom = 1.0
            self._offset_initialized = False
            self._win32_mag.reset()
            if self._lens is not None:
                self._lens.hide_lens()
            self._emit_state_if_needed(False, 1.0)
            return
        self._set_target_zoom(1.0)

    def dispose(self) -> None:
        """Clean up Win32 magnification and lens resources on exit."""
        self.reset(immediate=True)
        if self._lens is not None:
            self._lens.close()
            self._lens.deleteLater()
            self._lens = None

    def _set_target_zoom(self, new_target: float) -> None:
        self._target_zoom = max(1.0, min(MAX_MAGNIFIER_ZOOM, float(new_target)))
        if self._target_zoom > 1.001 or self._current_zoom > 1.004:
            if not self._timer.isActive():
                self._last_tick = time.monotonic()
                self._sync_timer_interval()
                self._timer.start()
            self._emit_state_if_needed(True, self._target_zoom)

    def _sync_timer_interval(self) -> None:
        self._timer.setInterval(8 if self._mode == "fullscreen" else 16)

    def _emit_state_if_needed(self, active: bool, zoom: float) -> None:
        if active != self._last_emitted_active:
            self._last_emitted_active = active
            self.state_changed.emit(active, zoom)

    def _ensure_lens(self) -> _GlassLensWidget:
        if self._lens is None:
            self._lens = _GlassLensWidget(theme_key=self._config.ui_theme)
        return self._lens

    def _on_tick(self) -> None:
        now = time.monotonic()
        dt = max(0.001, now - self._last_tick)
        self._last_tick = now

        _, speed = MAGNIFIER_SMOOTHNESS_PRESETS.get(
            self._smoothness,
            MAGNIFIER_SMOOTHNESS_PRESETS[DEFAULT_MAGNIFIER_SMOOTHNESS],
        )

        self._current_zoom = exp_lerp(self._current_zoom, self._target_zoom, speed, dt)
        if self._target_zoom <= 1.0 and self._current_zoom <= 1.004:
            self.reset(immediate=True)
            return

        cx, cy = get_physical_cursor_pos()

        if self._mode == "lens":
            self._win32_mag.reset()
            lens = self._ensure_lens()
            lens.update_view(
                cursor_x=cx,
                cursor_y=cy,
                zoom=self._current_zoom,
                bitmap_smoothing=self._bitmap_smoothing,
            )
            return

        if self._lens is not None:
            self._lens.hide_lens()

        mon_l, mon_t, mon_w, mon_h = get_monitor_rect_at(cx, cy)
        target_ox, target_oy = compute_cursor_anchored_offset(
            cx,
            cy,
            self._current_zoom,
            mon_l,
            mon_t,
            mon_w,
            mon_h,
        )
        if not self._offset_initialized:
            self._offset_x = target_ox
            self._offset_y = target_oy
            self._offset_initialized = True
        else:
            pan_speed = speed * 1.25
            self._offset_x = exp_lerp(self._offset_x, target_ox, pan_speed, dt)
            self._offset_y = exp_lerp(self._offset_y, target_oy, pan_speed, dt)

        self._win32_mag.apply(
            self._current_zoom,
            round(self._offset_x),
            round(self._offset_y),
            bitmap_smoothing=self._bitmap_smoothing,
        )
