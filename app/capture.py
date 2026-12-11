"""Screen capture and cropping utilities."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

import mss
from PIL import Image
from PySide6.QtCore import QRect
from PySide6.QtGui import QImage, QPixmap


@dataclass
class ScreenSnapshot:
    """Captured virtual desktop image along with its physical bounding box."""

    image: Image.Image
    left: int
    top: int
    width: int
    height: int

    def to_pixmap(self, device_pixel_ratio: float = 1.0) -> QPixmap:
        """Convert the captured PIL image into a DPR-aware QPixmap."""
        rgba = self.image.convert("RGBA")
        data = rgba.tobytes("raw", "RGBA")
        qimage = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888).copy()
        pixmap = QPixmap.fromImage(qimage)
        if device_pixel_ratio > 0:
            pixmap.setDevicePixelRatio(device_pixel_ratio)
        return pixmap

    def crop_logical_rect(self, rect: QRect, overlay_width: int, overlay_height: int) -> Image.Image:
        """Crop the captured image using overlay-logical coordinates."""
        if overlay_width <= 0 or overlay_height <= 0:
            raise ValueError("Overlay dimensions must be positive.")

        scale_x = self.image.width / overlay_width
        scale_y = self.image.height / overlay_height

        x1 = max(0, min(self.image.width, round(rect.left() * scale_x)))
        y1 = max(0, min(self.image.height, round(rect.top() * scale_y)))
        x2 = max(0, min(self.image.width, round((rect.left() + rect.width()) * scale_x)))
        y2 = max(0, min(self.image.height, round((rect.top() + rect.height()) * scale_y)))

        if x2 <= x1 or y2 <= y1:
            raise ValueError("Selected region has zero area.")
        return self.image.crop((x1, y1, x2, y2))


def capture_virtual_screen() -> ScreenSnapshot:
    """Capture the entire virtual desktop across all monitors."""
    with mss.MSS() as sct:
        monitor = sct.monitors[0]
        raw = sct.grab(monitor)
        image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        return ScreenSnapshot(
            image=image,
            left=monitor["left"],
            top=monitor["top"],
            width=monitor["width"],
            height=monitor["height"],
        )


def pil_to_png_bytes(image: Image.Image) -> bytes:
    """Encode a PIL Image as PNG bytes."""
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def pil_to_qpixmap(image: Image.Image) -> QPixmap:
    """Convert a PIL Image to QPixmap."""
    rgba = image.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    qimage = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qimage)
