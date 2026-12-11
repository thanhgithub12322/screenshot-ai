"""Color conversion and DPI-aware pixel sampling helpers."""

from __future__ import annotations

import colorsys
from enum import Enum

from PySide6.QtCore import QPoint, Qt

from app.capture import ScreenSnapshot


class ColorFormat(Enum):
    """Supported clipboard color code formats."""

    HEX = "HEX"
    RGB = "RGB"
    HSL = "HSL"


def rgb_to_hex(r: int, g: int, b: int) -> str:
    """Format RGB channels (0-255) as uppercase #RRGGBB."""
    return f"#{r:02X}{g:02X}{b:02X}"


def rgb_to_css_rgb(r: int, g: int, b: int) -> str:
    """Format RGB channels as CSS rgb(r, g, b)."""
    return f"rgb({r}, {g}, {b})"


def rgb_to_hsl(r: int, g: int, b: int) -> tuple[int, int, int]:
    """Convert RGB (0-255) to rounded (H in 0..360, S in 0..100, L in 0..100)."""
    h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    return round(h * 360) % 360, round(s * 100), round(l * 100)


def rgb_to_css_hsl(r: int, g: int, b: int) -> str:
    """Format RGB channels as CSS hsl(h, s%, l%)."""
    h, s, l = rgb_to_hsl(r, g, b)
    return f"hsl({h}, {s}%, {l}%)"


def format_color_value(rgb: tuple[int, int, int], fmt: ColorFormat) -> str:
    """Format an RGB tuple according to the requested ColorFormat."""
    r, g, b = rgb
    if fmt == ColorFormat.RGB:
        return rgb_to_css_rgb(r, g, b)
    if fmt == ColorFormat.HSL:
        return rgb_to_css_hsl(r, g, b)
    return rgb_to_hex(r, g, b)


def format_color_for_modifiers(
    rgb: tuple[int, int, int],
    modifiers: Qt.KeyboardModifier,
    default_format: ColorFormat = ColorFormat.HEX,
) -> str:
    """Resolve color output format based on Shift (RGB) or Ctrl (HSL) modifiers."""
    if modifiers & Qt.KeyboardModifier.ShiftModifier:
        fmt = ColorFormat.RGB
    elif modifiers & Qt.KeyboardModifier.ControlModifier:
        fmt = ColorFormat.HSL
    else:
        fmt = default_format
    return format_color_value(rgb, fmt)


def sample_snapshot_pixel(
    snapshot: ScreenSnapshot,
    logical_pos: QPoint,
    overlay_width: int,
    overlay_height: int,
) -> tuple[tuple[int, int, int], tuple[int, int]]:
    """Map overlay-logical coordinates to physical image coordinates and sample RGB."""
    if overlay_width <= 0 or overlay_height <= 0:
        raise ValueError("Overlay dimensions must be positive.")

    img = snapshot.image
    px_x = max(0, min(img.width - 1, int(logical_pos.x() * img.width / overlay_width)))
    px_y = max(0, min(img.height - 1, int(logical_pos.y() * img.height / overlay_height)))
    pixel = img.getpixel((px_x, px_y))
    r, g, b = int(pixel[0]), int(pixel[1]), int(pixel[2])
    return (r, g, b), (px_x, px_y)
