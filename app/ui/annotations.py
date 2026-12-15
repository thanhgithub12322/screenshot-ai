"""Drawing and annotation tools, renderer, toolbar, and standalone editor dialog."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Sequence

from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QColorDialog,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.config import DEFAULT_UI_THEME
from app.ui.color_picker import format_color_for_modifiers, rgb_to_css_hsl, rgb_to_css_rgb, rgb_to_hex
from app.ui.styles import apply_surface_depth, build_stylesheet, get_theme


class DrawTool(Enum):
    """Supported screenshot annotation tools."""

    SELECT = "select"
    PEN = "pen"
    HIGHLIGHTER = "highlighter"
    LINE = "line"
    ARROW = "arrow"
    RECT = "rect"
    ELLIPSE = "ellipse"
    TEXT = "text"
    BLUR = "blur"
    STEP = "step"
    EYEDROPPER = "eyedropper"


PRESET_COLORS: tuple[tuple[str, str], ...] = (
    ("#EF4444", "Đỏ"),
    ("#F59E0B", "Vàng cam"),
    ("#22C55E", "Xanh lá"),
    ("#38BDF8", "Xanh dương"),
    ("#A855F7", "Tím"),
    ("#F8FAFC", "Trắng"),
    ("#0F172A", "Đen"),
)

STROKE_WIDTHS: tuple[tuple[int, str, str], ...] = (
    (2, "S", "Nét mảnh (2px)"),
    (4, "M", "Nét vừa (4px)"),
    (7, "L", "Nét dày (7px)"),
    (11, "XL", "Nét rất dày (11px)"),
)


@dataclass
class Annotation:
    """Single drawn annotation item stored in logical canvas coordinates."""

    tool: DrawTool
    color: QColor
    width: int
    points: list[QPointF] = field(default_factory=list)
    text: str = ""
    step_number: int = 0


class AnnotationStore:
    """Manages committed annotations with full multi-step undo/redo history."""

    def __init__(self) -> None:
        self._items: list[Annotation] = []
        self._undo_history: list[list[Annotation]] = []
        self._redo_history: list[list[Annotation]] = []

    @property
    def items(self) -> list[Annotation]:
        return self._items

    def has_items(self) -> bool:
        return bool(self._items)

    def can_undo(self) -> bool:
        return bool(self._undo_history)

    def can_redo(self) -> bool:
        return bool(self._redo_history)

    def next_step_number(self) -> int:
        return max((item.step_number for item in self._items if item.tool == DrawTool.STEP), default=0) + 1

    def add(self, annotation: Annotation) -> None:
        self._undo_history.append(list(self._items))
        self._items.append(annotation)
        self._redo_history.clear()

    def clear(self) -> None:
        if not self._items:
            return
        self._undo_history.append(list(self._items))
        self._items.clear()
        self._redo_history.clear()

    def reset(self) -> None:
        """Hard-reset all items and history (used when starting a brand new selection)."""
        self._items.clear()
        self._undo_history.clear()
        self._redo_history.clear()

    def undo(self) -> bool:
        if not self._undo_history:
            return False
        self._redo_history.append(list(self._items))
        self._items = self._undo_history.pop()
        return True

    def redo(self) -> bool:
        if not self._redo_history:
            return False
        self._undo_history.append(list(self._items))
        self._items = self._redo_history.pop()
        return True


def pil_to_qimage(image: Image.Image) -> QImage:
    """Convert a PIL Image into a detached RGBA8888 QImage."""
    rgba = image.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    return QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888).copy()


def qimage_to_pil(qimage: QImage) -> Image.Image:
    """Convert a QImage into an RGB PIL Image."""
    rgba = qimage.convertToFormat(QImage.Format.Format_RGBA8888)
    bpl = rgba.bytesPerLine()
    raw = bytes(rgba.constBits())
    return Image.frombytes("RGBA", (rgba.width(), rgba.height()), raw, "raw", "RGBA", bpl, 1).convert("RGB")


def default_save_path() -> str:
    """Build a friendly default filename in the user's Pictures folder."""
    pictures = Path.home() / "Pictures"
    base_dir = pictures if pictures.is_dir() else Path.home()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return str(base_dir / f"Screenshot_{stamp}.png")


def save_pil_image_dialog(parent: QWidget | None, image: Image.Image) -> Path | None:
    """Prompt the user to save a PIL Image to disk and return the chosen path."""
    path_str, _ = QFileDialog.getSaveFileName(
        parent,
        "Lưu ảnh chụp màn hình",
        default_save_path(),
        "PNG (*.png);;JPEG (*.jpg *.jpeg);;WebP (*.webp)",
    )
    if not path_str:
        return None
    dest = Path(path_str)
    suffix = dest.suffix.lower()
    if suffix in (".jpg", ".jpeg"):
        image.convert("RGB").save(dest, format="JPEG", quality=95)
    elif suffix == ".webp":
        image.save(dest, format="WEBP", quality=95)
    else:
        if not suffix:
            dest = dest.with_suffix(".png")
        image.save(dest, format="PNG")
    return dest


def snap_angle_45(start: QPointF, end: QPointF) -> QPointF:
    """Snap segment endpoint to the nearest 45-degree ray from start."""
    dx = end.x() - start.x()
    dy = end.y() - start.y()
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return end
    angle = round(math.atan2(dy, dx) / (math.pi / 4.0)) * (math.pi / 4.0)
    return QPointF(start.x() + length * math.cos(angle), start.y() + length * math.sin(angle))


def snap_square(start: QPointF, end: QPointF) -> QPointF:
    """Snap drag endpoint so bounding box has equal width and height."""
    dx = end.x() - start.x()
    dy = end.y() - start.y()
    side = max(abs(dx), abs(dy))
    sx = 1.0 if dx >= 0 else -1.0
    sy = 1.0 if dy >= 0 else -1.0
    return QPointF(start.x() + sx * side, start.y() + sy * side)


def _contrast_color(color: QColor) -> QColor:
    luminance = 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()
    return QColor("#0F172A") if luminance > 165 else QColor("#FFFFFF")


def _draw_smooth_stroke(painter: QPainter, points: Sequence[QPointF], pen: QPen) -> None:
    if not points:
        return
    if len(points) == 1:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(pen.color())
        r = max(1.5, pen.widthF() / 2.0)
        painter.drawEllipse(points[0], r, r)
        return

    path = QPainterPath(points[0])
    if len(points) == 2:
        path.lineTo(points[1])
    else:
        for idx in range(1, len(points) - 1):
            mid = QPointF(
                (points[idx].x() + points[idx + 1].x()) * 0.5,
                (points[idx].y() + points[idx + 1].y()) * 0.5,
            )
            path.quadTo(points[idx], mid)
        path.lineTo(points[-1])

    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)


def _draw_arrow(painter: QPainter, start: QPointF, end: QPointF, color: QColor, width: int) -> None:
    dx = end.x() - start.x()
    dy = end.y() - start.y()
    length = math.hypot(dx, dy)
    if length < 1e-3:
        return

    ux = dx / length
    uy = dy / length
    head_len = min(max(12.0, width * 3.8), max(8.0, length * 0.65))
    half_w = head_len * 0.48
    notch_depth = head_len * 0.72

    shaft_end = QPointF(end.x() - ux * notch_depth, end.y() - uy * notch_depth)
    pen = QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawLine(start, shaft_end)

    px, py = -uy, ux
    base_center = QPointF(end.x() - ux * head_len, end.y() - uy * head_len)
    left_wing = QPointF(base_center.x() + px * half_w, base_center.y() + py * half_w)
    right_wing = QPointF(base_center.x() - px * half_w, base_center.y() - py * half_w)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPolygon(QPolygonF([end, left_wing, shaft_end, right_wing]))


def _draw_mosaic(
    painter: QPainter,
    target_rect: QRectF,
    source_image: QImage | None,
    source_offset: QPointF,
    source_scale_x: float,
    source_scale_y: float,
    width: int,
    *,
    show_guide: bool = False,
) -> None:
    rect = target_rect.normalized()
    if rect.width() < 2 or rect.height() < 2:
        return

    if source_image is not None and not source_image.isNull() and source_scale_x > 0 and source_scale_y > 0:
        sx1 = round((rect.left() - source_offset.x()) * source_scale_x)
        sy1 = round((rect.top() - source_offset.y()) * source_scale_y)
        sw = round(rect.width() * source_scale_x)
        sh = round(rect.height() * source_scale_y)
        src_rect = QRect(sx1, sy1, sw, sh).intersected(source_image.rect())
        if src_rect.width() >= 2 and src_rect.height() >= 2:
            block_size = max(7, 5 + width * 2)
            cols = max(1, round(rect.width() / block_size))
            rows = max(1, round(rect.height() / block_size))
            cropped = source_image.copy(src_rect)
            small = cropped.scaled(
                cols,
                rows,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
            mosaic = small.scaled(
                src_rect.size(),
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
            draw_rect = QRectF(
                source_offset.x() + src_rect.left() / source_scale_x,
                source_offset.y() + src_rect.top() / source_scale_y,
                src_rect.width() / source_scale_x,
                src_rect.height() / source_scale_y,
            )
            painter.drawImage(draw_rect, mosaic)
    else:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(15, 23, 42, 200))
        painter.drawRect(rect)

    if show_guide:
        guide_pen = QPen(QColor("#38BDF8"), 1.5, Qt.PenStyle.DashLine)
        painter.setPen(guide_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)


def text_font_for_width(width: int) -> QFont:
    """Compute a readable sans-serif font scaled to the current stroke width."""
    font = QFont("Segoe UI")
    font.setPixelSize(max(15, 13 + width * 3))
    font.setWeight(QFont.Weight.DemiBold)
    return font


def paint_annotation(
    painter: QPainter,
    ann: Annotation,
    *,
    source_image: QImage | None = None,
    source_offset: QPointF = QPointF(0.0, 0.0),
    source_scale_x: float = 1.0,
    source_scale_y: float = 1.0,
    is_preview: bool = False,
) -> None:
    """Render a single Annotation onto an active QPainter in logical coordinates."""
    painter.save()
    tool = ann.tool

    if tool == DrawTool.PEN:
        pen = QPen(ann.color, ann.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        _draw_smooth_stroke(painter, ann.points, pen)

    elif tool == DrawTool.HIGHLIGHTER:
        hi_color = QColor(ann.color)
        hi_color.setAlpha(98)
        hi_width = max(12, ann.width * 4)
        pen = QPen(hi_color, hi_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        _draw_smooth_stroke(painter, ann.points, pen)

    elif tool == DrawTool.LINE and len(ann.points) >= 2:
        pen = QPen(ann.color, ann.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawLine(ann.points[0], ann.points[-1])

    elif tool == DrawTool.ARROW and len(ann.points) >= 2:
        _draw_arrow(painter, ann.points[0], ann.points[-1], ann.color, ann.width)

    elif tool == DrawTool.RECT and len(ann.points) >= 2:
        rect = QRectF(ann.points[0], ann.points[-1]).normalized()
        pen = QPen(ann.color, ann.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)

    elif tool == DrawTool.ELLIPSE and len(ann.points) >= 2:
        rect = QRectF(ann.points[0], ann.points[-1]).normalized()
        pen = QPen(ann.color, ann.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(rect)

    elif tool == DrawTool.BLUR and len(ann.points) >= 2:
        rect = QRectF(ann.points[0], ann.points[-1]).normalized()
        _draw_mosaic(
            painter,
            rect,
            source_image,
            source_offset,
            source_scale_x,
            source_scale_y,
            ann.width,
            show_guide=is_preview,
        )

    elif tool == DrawTool.TEXT and ann.points and ann.text:
        font = text_font_for_width(ann.width)
        painter.setFont(font)
        pos = ann.points[0]
        luminance = 0.299 * ann.color.red() + 0.587 * ann.color.green() + 0.114 * ann.color.blue()
        shadow_color = QColor(15, 23, 42, 200) if luminance > 90 else QColor(248, 250, 252, 210)
        text_rect = QRectF(pos.x(), pos.y(), 2000.0, 2000.0)
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        painter.setPen(shadow_color)
        painter.drawText(text_rect.translated(1.5, 1.5), flags, ann.text)
        painter.setPen(ann.color)
        painter.drawText(text_rect, flags, ann.text)

    elif tool == DrawTool.STEP and ann.points:
        center = ann.points[0]
        radius = max(12.0, 9.0 + ann.width * 1.5)
        border_color = _contrast_color(ann.color)
        painter.setPen(QPen(border_color, 2.0))
        painter.setBrush(ann.color)
        painter.drawEllipse(center, radius, radius)

        font = QFont("Segoe UI")
        font.setPixelSize(max(12, round(radius * 1.15)))
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(border_color)
        label_rect = QRectF(center.x() - radius, center.y() - radius, radius * 2.0, radius * 2.0)
        painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, str(ann.step_number))

    painter.restore()


def paint_annotations(
    painter: QPainter,
    annotations: Sequence[Annotation],
    *,
    active_preview: Annotation | None = None,
    source_image: QImage | None = None,
    source_offset: QPointF = QPointF(0.0, 0.0),
    source_scale_x: float = 1.0,
    source_scale_y: float = 1.0,
) -> None:
    """Paint all committed annotations and an optional active preview stroke."""
    for ann in annotations:
        paint_annotation(
            painter,
            ann,
            source_image=source_image,
            source_offset=source_offset,
            source_scale_x=source_scale_x,
            source_scale_y=source_scale_y,
            is_preview=False,
        )
    if active_preview is not None:
        paint_annotation(
            painter,
            active_preview,
            source_image=source_image,
            source_offset=source_offset,
            source_scale_x=source_scale_x,
            source_scale_y=source_scale_y,
            is_preview=True,
        )


def render_annotations_onto_pil(
    base_image: Image.Image,
    annotations: Sequence[Annotation],
    *,
    offset: QPointF = QPointF(0.0, 0.0),
    scale_x: float = 1.0,
    scale_y: float = 1.0,
) -> Image.Image:
    """Composite annotations onto a PIL Image using the specified coordinate transform."""
    if not annotations:
        return base_image

    target_qimage = pil_to_qimage(base_image)
    source_snapshot = target_qimage.copy()

    painter = QPainter(target_qimage)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    painter.scale(scale_x, scale_y)
    painter.translate(-offset.x(), -offset.y())

    paint_annotations(
        painter,
        annotations,
        source_image=source_snapshot,
        source_offset=offset,
        source_scale_x=scale_x,
        source_scale_y=scale_y,
    )
    painter.end()
    return qimage_to_pil(target_qimage)


def paint_color_probe_badge(
    painter: QPainter,
    cursor_pos: QPoint,
    bounds: QRect,
    rgb: tuple[int, int, int],
    *,
    copied_note: str = "",
    source_pixmap: QPixmap | None = None,
    sample_point: tuple[int, int] | None = None,
    theme_key: str = DEFAULT_UI_THEME,
) -> None:
    """Draw a floating color-checker card with optional mini pixel loupe and HEX/RGB/HSL readout."""
    r, g, b = rgb
    hex_code = rgb_to_hex(r, g, b)
    rgb_code = rgb_to_css_rgb(r, g, b)
    hsl_code = rgb_to_css_hsl(r, g, b)
    line1 = copied_note or hex_code

    has_loupe = source_pixmap is not None and not source_pixmap.isNull() and sample_point is not None
    loupe_cells = 9
    cell_px = 6
    loupe_size = loupe_cells * cell_px  # 54px

    text_w = max(len(line1), len(rgb_code), len(hsl_code)) * 7 + 16
    left_pad = (8 + loupe_size + 10) if has_loupe else 48
    card_w = max(210 if has_loupe else 185, left_pad + text_w + 10)
    card_h = 70
    offset = 18

    x = cursor_pos.x() + offset
    if x + card_w > bounds.right() - 8:
        x = cursor_pos.x() - offset - card_w
    x = max(bounds.left() + 8, min(x, bounds.right() - card_w - 8))

    y = cursor_pos.y() + offset
    if y + card_h > bounds.bottom() - 8:
        y = cursor_pos.y() - offset - card_h
    y = max(bounds.top() + 8, min(y, bounds.bottom() - card_h - 8))

    theme = get_theme(theme_key)
    card_rect = QRect(x, y, card_w, card_h)
    painter.save()
    painter.setPen(QPen(QColor(theme.overlay_pill_border), 1.5))
    r_bg, g_bg, b_bg, a_bg = theme.overlay_pill_rgba
    painter.setBrush(QColor(r_bg, g_bg, b_bg, max(a_bg, 236)))
    painter.drawRoundedRect(card_rect, 12, 12)

    if has_loupe and source_pixmap is not None and sample_point is not None:
        px_x, px_y = sample_point
        half = loupe_cells // 2
        loupe_rect = QRect(card_rect.left() + 8, card_rect.top() + 8, loupe_size, loupe_size)
        src_rect = QRect(px_x - half, px_y - half, loupe_cells, loupe_cells)

        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(loupe_rect, 7, 7)
        painter.setClipPath(clip)
        painter.fillRect(loupe_rect, QColor("#0F172A"))
        valid_src = src_rect.intersected(source_pixmap.rect())
        if not valid_src.isEmpty():
            dst_rect = QRect(
                loupe_rect.left() + (valid_src.left() - src_rect.left()) * cell_px,
                loupe_rect.top() + (valid_src.top() - src_rect.top()) * cell_px,
                valid_src.width() * cell_px,
                valid_src.height() * cell_px,
            )
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            painter.drawPixmap(dst_rect, source_pixmap, valid_src)

        center_box = QRect(
            loupe_rect.left() + half * cell_px,
            loupe_rect.top() + half * cell_px,
            cell_px,
            cell_px,
        )
        painter.setPen(QPen(_contrast_color(QColor(r, g, b)), 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(center_box)
        painter.restore()

        painter.setPen(QPen(QColor("#475569"), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(loupe_rect, 7, 7)

        swatch = QRect(loupe_rect.right() + 8, card_rect.top() + 9, 16, 16)
        text_x = swatch.right() + 6
    else:
        swatch = QRect(card_rect.left() + 8, card_rect.top() + 8, 30, 30)
        text_x = swatch.right() + 8

    painter.setPen(QPen(QColor("#94A3B8"), 1))
    painter.setBrush(QColor(r, g, b))
    painter.drawRoundedRect(swatch, 4, 4)

    font_bold = QFont("Consolas", 10)
    font_bold.setWeight(QFont.Weight.Bold)
    painter.setFont(font_bold)
    painter.setPen(QColor("#4ADE80") if copied_note else QColor("#F8FAFC"))
    painter.drawText(
        QRect(text_x, card_rect.top() + 7, card_rect.right() - text_x - 6, 19),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        line1,
    )

    text_left = (loupe_rect.right() + 8) if has_loupe else text_x
    font_sub = QFont("Consolas", 9)
    painter.setFont(font_sub)
    painter.setPen(QColor("#CBD5E1"))
    painter.drawText(
        QRect(text_left, card_rect.top() + 28, card_rect.right() - text_left - 6, 17),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        rgb_code,
    )
    painter.setPen(QColor("#94A3B8"))
    painter.drawText(
        QRect(text_left, card_rect.top() + 45, card_rect.right() - text_left - 6, 17),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        hsl_code,
    )
    painter.restore()


class DrawingToolbar(QWidget):
    """Compact two-row drawing tools, color palette, stroke width, and history bar."""

    tool_changed = Signal(object)   # DrawTool
    color_changed = Signal(object)  # QColor
    width_changed = Signal(int)
    undo_clicked = Signal()
    redo_clicked = Signal()
    clear_clicked = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        include_select: bool = True,
        theme_key: str = DEFAULT_UI_THEME,
        orientation: str = "horizontal",
    ) -> None:
        super().__init__(parent)
        self._include_select = include_select
        self._orientation = orientation if orientation in ("vertical", "horizontal") else "horizontal"
        self._theme = get_theme(theme_key)
        self._current_tool = DrawTool.SELECT if include_select else DrawTool.PEN
        self._current_color = QColor("#EF4444")
        self._current_width = 4
        self._tool_buttons: dict[DrawTool, QPushButton] = {}
        self._color_buttons: list[tuple[QColor, QPushButton]] = []
        self._width_buttons: dict[int, QPushButton] = {}

        is_vertical = self._orientation == "vertical"
        root = QHBoxLayout(self) if is_vertical else QVBoxLayout(self)
        root.setContentsMargins(0, 2, 0, 0)
        root.setSpacing(5)

        # In vertical mode, tools use a two-column grid, while colors and
        # stroke widths stay in their own compact columns.
        tools_column = QVBoxLayout() if is_vertical else None
        color_column = QVBoxLayout() if is_vertical else None
        width_column = QVBoxLayout() if is_vertical else None
        if tools_column is not None:
            tools_column.setSpacing(3)
            color_column.setSpacing(3)
            width_column.setSpacing(3)
            tools_label = QLabel("CÔNG CỤ")
            tools_label.setObjectName("MutedLabel")
            color_label = QLabel("MÀU")
            color_label.setObjectName("MutedLabel")
            width_label = QLabel("NÉT")
            width_label.setObjectName("MutedLabel")
            tools_column.addWidget(tools_label)
            color_column.addWidget(color_label)
            width_column.addWidget(width_label)
            root.addLayout(tools_column)
            root.addLayout(color_column)
            root.addLayout(width_column)

        tools_row = QHBoxLayout() if not is_vertical else None
        tools_grid = QGridLayout() if is_vertical else None
        if tools_row is not None:
            tools_row.setSpacing(4)
        if tools_grid is not None:
            tools_grid.setContentsMargins(0, 0, 0, 0)
            tools_grid.setHorizontalSpacing(4)
            tools_grid.setVerticalSpacing(4)

        color_grid = QGridLayout() if is_vertical else None
        if color_grid is not None:
            color_grid.setContentsMargins(0, 0, 0, 0)
            color_grid.setHorizontalSpacing(3)
            color_grid.setVerticalSpacing(3)
            color_column.addLayout(color_grid)

        tool_specs: list[tuple[DrawTool, str, str]] = []
        if include_select:
            tool_specs.append((DrawTool.SELECT, "🖱️", "Chọn / Di chuyển vùng (V)"))
        tool_specs.extend(
            [
                (DrawTool.PEN, "✏️", "Bút vẽ tự do (P)"),
                (DrawTool.HIGHLIGHTER, "🖍️", "Bút dạ quang làm nổi (H) • Giữ Shift để tô thẳng"),
                (DrawTool.LINE, "📏", "Đường thẳng (L) • Giữ Shift để căn 45°"),
                (DrawTool.ARROW, "➡️", "Mũi tên chỉ dẫn (A) • Giữ Shift để căn 45°"),
                (DrawTool.RECT, "🟦", "Khung chữ nhật (R) • Giữ Shift để vẽ vuông"),
                (DrawTool.ELLIPSE, "⭕", "Hình tròn / Elip (O) • Giữ Shift để vẽ tròn"),
                (DrawTool.TEXT, "🔤", "Chèn chữ ghi chú (T)"),
                (DrawTool.BLUR, "🌫️", "Che mờ thông tin nhạy cảm (B)"),
                (DrawTool.STEP, "🔢", "Đánh số thứ tự 1, 2, 3... (N)"),
                (
                    DrawTool.EYEDROPPER,
                    "💧",
                    "Check & copy mã màu (I) • Click: Copy HEX • Shift+Click: Copy RGB • Ctrl+Click: Copy HSL",
                ),
            ]
        )

        for tool, label, tip in tool_specs:
            btn = QPushButton(label)
            btn.setObjectName("DrawToolBtn")
            btn.setCheckable(True)
            btn.setFixedSize(28 if is_vertical else 30, 28)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _checked=False, t=tool: self.set_tool(t))
            self._tool_buttons[tool] = btn
            if tools_grid is not None:
                tool_index = len(self._tool_buttons) - 1
                tools_grid.addWidget(btn, tool_index // 3, tool_index % 3, Qt.AlignmentFlag.AlignLeft)
            elif tools_row is not None:
                tools_row.addWidget(btn)

        self.undo_btn = QPushButton("↩")
        self.undo_btn.setObjectName("DrawToolBtn")
        self.undo_btn.setFixedSize(30, 28)
        self.undo_btn.setToolTip("Hoàn tác (Ctrl+Z)")
        self.undo_btn.setEnabled(False)
        self.undo_btn.clicked.connect(self.undo_clicked.emit)

        self.redo_btn = QPushButton("↪")
        self.redo_btn.setObjectName("DrawToolBtn")
        self.redo_btn.setFixedSize(30, 28)
        self.redo_btn.setToolTip("Làm lại (Ctrl+Y)")
        self.redo_btn.setEnabled(False)
        self.redo_btn.clicked.connect(self.redo_clicked.emit)

        self.clear_btn = QPushButton("🗑️")
        self.clear_btn.setObjectName("DrawToolBtn")
        self.clear_btn.setFixedSize(24 if is_vertical else 30, 24 if is_vertical else 28)
        self.clear_btn.setToolTip("Xóa toàn bộ nét vẽ")
        self.clear_btn.setEnabled(False)
        self.clear_btn.clicked.connect(self.clear_clicked.emit)

        if tools_grid is not None:
            tools_column.addLayout(tools_grid)
            self.undo_btn.setFixedSize(24, 24)
            self.redo_btn.setFixedSize(24, 24)
            history_row = QHBoxLayout()
            history_row.setSpacing(3)
            history_row.addWidget(self.undo_btn)
            history_row.addWidget(self.redo_btn)
            history_row.addWidget(self.clear_btn)
            tools_column.addSpacing(4)
            tools_column.addLayout(history_row)
        elif tools_row is not None:
            tools_row.addWidget(self._make_separator())
            tools_row.addWidget(self.undo_btn)
            tools_row.addWidget(self.redo_btn)
            tools_row.addWidget(self.clear_btn)
            tools_row.addStretch(1)
            root.addLayout(tools_row)

        # Keep the palette and stroke widths in their own vertical columns.
        style_row = QHBoxLayout()
        style_row.setSpacing(6)

        for index, (hex_code, color_name) in enumerate(PRESET_COLORS):
            qcolor = QColor(hex_code)
            swatch = QPushButton("")
            swatch.setObjectName("ColorSwatch")
            swatch.setFixedSize(16 if is_vertical else 20, 16 if is_vertical else 20)
            swatch.setCheckable(True)
            swatch.setToolTip(f"Màu {color_name}")
            swatch.clicked.connect(lambda _checked=False, c=qcolor: self.set_color(c))
            self._color_buttons.append((qcolor, swatch))
            if color_grid is not None:
                color_grid.addWidget(swatch, index // 2, index % 2, Qt.AlignmentFlag.AlignLeft)
            else:
                style_row.addWidget(swatch)

        self.custom_color_btn = QPushButton("🎨")
        self.custom_color_btn.setObjectName("DrawToolBtn")
        self.custom_color_btn.setFixedSize(22 if is_vertical else 28, 22 if is_vertical else 24)
        self.custom_color_btn.setToolTip("Chọn màu tùy chỉnh...")
        self.custom_color_btn.clicked.connect(self._pick_custom_color)
        if color_column is not None:
            color_column.addWidget(self.custom_color_btn, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            style_row.addWidget(self.custom_color_btn)

        if not is_vertical:
            style_row.addWidget(self._make_separator())

        for index, (px, short_label, tip) in enumerate(STROKE_WIDTHS):
            wbtn = QPushButton(short_label)
            wbtn.setObjectName("DrawSizeBtn")
            wbtn.setCheckable(True)
            wbtn.setFixedSize(24 if is_vertical else 28, 22 if is_vertical else 24)
            wbtn.setToolTip(tip)
            wbtn.clicked.connect(lambda _checked=False, w=px: self.set_stroke_width(w))
            self._width_buttons[px] = wbtn
            if width_column is not None:
                width_column.addWidget(wbtn, 0, Qt.AlignmentFlag.AlignLeft)
            else:
                style_row.addWidget(wbtn)

        if not is_vertical:
            style_row.addStretch(1)
            root.addLayout(style_row)

        self._sync_tool_ui()
        self._sync_color_ui()
        self._sync_width_ui()

    @staticmethod
    def _make_separator() -> QFrame:
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setFixedWidth(1)
        sep.setFixedHeight(20)
        sep.setStyleSheet("background-color: #CBD5E1; border: none;")
        return sep

    def current_tool(self) -> DrawTool:
        return self._current_tool

    def current_color(self) -> QColor:
        return QColor(self._current_color)

    def current_width(self) -> int:
        return self._current_width

    def set_tool(self, tool: DrawTool) -> None:
        if tool not in self._tool_buttons:
            return
        self._current_tool = tool
        self._sync_tool_ui()
        self.tool_changed.emit(tool)

    def set_color(self, color: QColor) -> None:
        self._current_color = QColor(color)
        self._sync_color_ui()
        self.color_changed.emit(QColor(color))

    def set_stroke_width(self, width: int) -> None:
        self._current_width = width
        self._sync_width_ui()
        self.width_changed.emit(width)

    def update_history_state(self, *, can_undo: bool, can_redo: bool, has_items: bool) -> None:
        self.undo_btn.setEnabled(can_undo)
        self.redo_btn.setEnabled(can_redo)
        self.clear_btn.setEnabled(has_items)

    def reset(self) -> None:
        default_tool = DrawTool.SELECT if self._include_select else DrawTool.PEN
        self._current_tool = default_tool
        self._sync_tool_ui()
        self.update_history_state(can_undo=False, can_redo=False, has_items=False)

    def _pick_custom_color(self) -> None:
        chosen = QColorDialog.getColor(self._current_color, self, "Chọn màu vẽ")
        if chosen.isValid():
            self.set_color(chosen)

    def _sync_tool_ui(self) -> None:
        for tool, btn in self._tool_buttons.items():
            btn.setChecked(tool == self._current_tool)

    def _sync_color_ui(self) -> None:
        matched_preset = False
        cur_rgb = self._current_color.rgb()
        for qcolor, btn in self._color_buttons:
            is_selected = qcolor.rgb() == cur_rgb
            matched_preset = matched_preset or is_selected
            btn.setChecked(is_selected)
            border = self._theme.focus_border if is_selected else self._theme.border
            border_w = "2px" if is_selected else "1.5px"
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {qcolor.name()}; border: {border_w} solid {border}; "
                "border-radius: 10px; padding: 0px; }}"
                f"QPushButton:hover {{ border: 2px solid {self._theme.overlay_border}; }}"
            )
        if matched_preset:
            self.custom_color_btn.setStyleSheet("")
        else:
            self.custom_color_btn.setStyleSheet(
                f"QPushButton {{ border: 2px solid {self._current_color.name()}; }}"
            )

    def _sync_width_ui(self) -> None:
        for width, btn in self._width_buttons.items():
            btn.setChecked(width == self._current_width)


class _AnnotatorCanvas(QWidget):
    """Interactive zoomable drawing surface for ImageAnnotatorDialog."""

    history_changed = Signal()

    def __init__(self, image: Image.Image, toolbar: DrawingToolbar, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._base_image = image
        self._qimage = pil_to_qimage(image)
        self._pixmap = QPixmap.fromImage(self._qimage)
        self._toolbar = toolbar
        self._store = AnnotationStore()
        self._active_ann: Annotation | None = None
        self._drag_origin = QPointF()
        self._zoom = 1.0
        self._text_input: QLineEdit | None = None
        self._text_pos = QPointF()
        self._hover_widget_pos: QPoint | None = None
        self._copied_color_note = ""

        self.setMouseTracking(True)
        self._update_canvas_size()

    @property
    def store(self) -> AnnotationStore:
        return self._store

    @property
    def zoom(self) -> float:
        return self._zoom

    def set_zoom(self, zoom: float) -> None:
        self._commit_text_input()
        self._zoom = max(0.25, min(4.0, zoom))
        self._update_canvas_size()
        self.update()

    def _update_canvas_size(self) -> None:
        w = max(1, round(self._base_image.width * self._zoom))
        h = max(1, round(self._base_image.height * self._zoom))
        self.setFixedSize(QSize(w, h))

    def _to_image_pos(self, widget_pos: QPointF) -> QPointF:
        x = max(0.0, min(float(self._base_image.width), widget_pos.x() / self._zoom))
        y = max(0.0, min(float(self._base_image.height), widget_pos.y() / self._zoom))
        return QPointF(x, y)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.scale(self._zoom, self._zoom)
        painter.drawPixmap(0, 0, self._pixmap)
        paint_annotations(
            painter,
            self._store.items,
            active_preview=self._active_ann,
            source_image=self._qimage,
            source_offset=QPointF(0.0, 0.0),
            source_scale_x=1.0,
            source_scale_y=1.0,
        )
        painter.resetTransform()
        if self._toolbar.current_tool() == DrawTool.EYEDROPPER and self._hover_widget_pos is not None:
            img_pos = self._to_image_pos(QPointF(self._hover_widget_pos))
            px = max(0, min(self._base_image.width - 1, int(img_pos.x())))
            py = max(0, min(self._base_image.height - 1, int(img_pos.y())))
            pixel = self._base_image.getpixel((px, py))
            rgb = (int(pixel[0]), int(pixel[1]), int(pixel[2]))
            paint_color_probe_badge(
                painter,
                self._hover_widget_pos,
                self.rect(),
                rgb,
                copied_note=self._copied_color_note,
                source_pixmap=self._pixmap,
                sample_point=(px, py),
            )

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._commit_text_input()
        pos = self._to_image_pos(event.position())
        tool = self._toolbar.current_tool()
        color = self._toolbar.current_color()
        width = self._toolbar.current_width()

        if tool == DrawTool.EYEDROPPER:
            self._hover_widget_pos = event.position().toPoint()
            px = max(0, min(self._base_image.width - 1, int(pos.x())))
            py = max(0, min(self._base_image.height - 1, int(pos.y())))
            pixel = self._base_image.getpixel((px, py))
            r, g, b = int(pixel[0]), int(pixel[1]), int(pixel[2])
            code = format_color_for_modifiers((r, g, b), event.modifiers())
            QGuiApplication.clipboard().setText(code)
            self._toolbar.set_color(QColor(r, g, b))
            self._copied_color_note = f"✓ Copy {code}"
            self.update()
            return

        if tool == DrawTool.TEXT:
            self._open_text_input(pos)
            return

        if tool == DrawTool.STEP:
            ann = Annotation(
                tool=DrawTool.STEP,
                color=color,
                width=width,
                points=[pos],
                step_number=self._store.next_step_number(),
            )
            self._store.add(ann)
            self.history_changed.emit()
            self.update()
            return

        self._drag_origin = pos
        self._active_ann = Annotation(tool=tool, color=color, width=width, points=[pos, pos])
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._active_ann is None:
            if self._toolbar.current_tool() == DrawTool.EYEDROPPER:
                self._hover_widget_pos = event.position().toPoint()
                self._copied_color_note = ""
                self.update()
            return
        pos = self._to_image_pos(event.position())
        shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        tool = self._active_ann.tool

        if tool == DrawTool.PEN:
            self._active_ann.points.append(pos)
        elif tool == DrawTool.HIGHLIGHTER:
            if shift_held:
                self._active_ann.points = [self._drag_origin, snap_angle_45(self._drag_origin, pos)]
            else:
                self._active_ann.points.append(pos)
        elif tool in (DrawTool.LINE, DrawTool.ARROW):
            end = snap_angle_45(self._drag_origin, pos) if shift_held else pos
            self._active_ann.points = [self._drag_origin, end]
        elif tool in (DrawTool.RECT, DrawTool.ELLIPSE, DrawTool.BLUR):
            end = snap_square(self._drag_origin, pos) if shift_held else pos
            self._active_ann.points = [self._drag_origin, end]

        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or self._active_ann is None:
            return
        ann = self._active_ann
        self._active_ann = None
        if self._is_valid_annotation(ann):
            self._store.add(ann)
            self.history_changed.emit()
        self.update()

    @staticmethod
    def _is_valid_annotation(ann: Annotation) -> bool:
        if ann.tool in (DrawTool.PEN, DrawTool.HIGHLIGHTER):
            return len(ann.points) >= 1
        if ann.tool in (DrawTool.LINE, DrawTool.ARROW):
            return len(ann.points) >= 2 and math.hypot(
                ann.points[-1].x() - ann.points[0].x(),
                ann.points[-1].y() - ann.points[0].y(),
            ) >= 3.0
        if ann.tool in (DrawTool.RECT, DrawTool.ELLIPSE, DrawTool.BLUR):
            if len(ann.points) < 2:
                return False
            rect = QRectF(ann.points[0], ann.points[-1]).normalized()
            return rect.width() >= 3.0 and rect.height() >= 3.0
        return True

    def _open_text_input(self, image_pos: QPointF) -> None:
        self._commit_text_input(cancel=True)
        editor = QLineEdit(self)
        editor.setPlaceholderText("Nhập chữ rồi nhấn Enter...")
        color = self._toolbar.current_color()
        width = self._toolbar.current_width()
        font = text_font_for_width(width)
        font.setPixelSize(max(13, round(font.pixelSize() * self._zoom)))
        editor.setFont(font)
        editor.setStyleSheet(
            f"QLineEdit {{ background-color: rgba(15, 23, 42, 215); color: {color.name()}; "
            f"border: 1.5px solid {color.name()}; border-radius: 6px; padding: 3px 8px; }}"
        )
        wx = max(4, min(self.width() - 210, round(image_pos.x() * self._zoom)))
        wy = max(4, min(self.height() - 38, round(image_pos.y() * self._zoom)))
        editor.setMinimumWidth(200)
        editor.adjustSize()
        editor.move(wx, wy)
        editor.returnPressed.connect(self._commit_text_input)
        editor.show()
        editor.setFocus()
        self._text_input = editor
        self._text_pos = image_pos

    def _commit_text_input(self, *, cancel: bool = False) -> None:
        editor = self._text_input
        if editor is None:
            return
        self._text_input = None
        text = "" if cancel else editor.text().strip()
        editor.deleteLater()
        if text:
            ann = Annotation(
                tool=DrawTool.TEXT,
                color=self._toolbar.current_color(),
                width=self._toolbar.current_width(),
                points=[self._text_pos],
                text=text,
            )
            self._store.add(ann)
            self.history_changed.emit()
            self.update()

    def has_active_text_editor(self) -> bool:
        return self._text_input is not None

    def cancel_text_editor(self) -> None:
        self._commit_text_input(cancel=True)

    def render_result(self) -> Image.Image:
        self._commit_text_input()
        return render_annotations_onto_pil(self._base_image, self._store.items)


class ImageAnnotatorDialog(QDialog):
    """Modal annotation editor launched from ResultWindow to draw on captured screenshots."""

    def __init__(
        self,
        image: Image.Image,
        parent: QWidget | None = None,
        *,
        theme_key: str = DEFAULT_UI_THEME,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("AppWindow")
        self._base_image = image
        self._result_image = image
        theme = get_theme(theme_key)
        self.setWindowTitle("Vẽ & Ghi chú ảnh — Screenshot AI")
        self.setStyleSheet(build_stylesheet(theme.key))
        self.resize(860, 660)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # Top toolbar card
        top_card = QFrame()
        top_card.setObjectName("Card")
        top_layout = QHBoxLayout(top_card)
        top_layout.setContentsMargins(10, 8, 10, 8)
        top_layout.setSpacing(10)

        self.toolbar = DrawingToolbar(self, include_select=False, theme_key=theme.key)
        top_layout.addWidget(self.toolbar, 1)

        zoom_col = QVBoxLayout()
        zoom_col.setSpacing(4)
        zoom_row = QHBoxLayout()
        zoom_row.setSpacing(4)
        self.zoom_out_btn = QPushButton("−")
        self.zoom_out_btn.setFixedSize(28, 28)
        self.zoom_label = QLabel("100%")
        self.zoom_label.setObjectName("BadgeLabel")
        self.zoom_in_btn = QPushButton("+")
        self.zoom_in_btn.setFixedSize(28, 28)
        self.zoom_fit_btn = QPushButton("Vừa khung")
        self.zoom_fit_btn.setFixedHeight(28)

        zoom_row.addWidget(self.zoom_out_btn)
        zoom_row.addWidget(self.zoom_label)
        zoom_row.addWidget(self.zoom_in_btn)
        zoom_row.addWidget(self.zoom_fit_btn)
        zoom_col.addLayout(zoom_row)

        hint = QLabel("Giữ Shift để vẽ thẳng/vuông")
        hint.setObjectName("MutedLabel")
        zoom_col.addWidget(hint)
        top_layout.addLayout(zoom_col)
        root.addWidget(top_card)

        # Scrollable canvas
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(False)
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll_area.setStyleSheet(
            f"QScrollArea {{ background-color: {theme.window_bg}; border: 1.5px solid {theme.border}; border-radius: 12px; }}"
        )
        self.canvas = _AnnotatorCanvas(image, self.toolbar, self)
        self.scroll_area.setWidget(self.canvas)
        root.addWidget(self.scroll_area, 1)

        # Bottom action buttons
        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.copy_btn = QPushButton("📋 Copy ảnh")
        self.save_btn = QPushButton("💾 Lưu ảnh…")
        self.cancel_btn = QPushButton("Hủy")
        self.apply_btn = QPushButton("✅ Áp dụng vào kết quả")
        self.apply_btn.setObjectName("PrimaryBtn")

        bottom.addWidget(self.copy_btn)
        bottom.addWidget(self.save_btn)
        bottom.addStretch(1)
        bottom.addWidget(self.cancel_btn)
        bottom.addWidget(self.apply_btn)
        root.addLayout(bottom)

        # Connections
        self.toolbar.undo_clicked.connect(self._undo)
        self.toolbar.redo_clicked.connect(self._redo)
        self.toolbar.clear_clicked.connect(self._clear)
        self.canvas.history_changed.connect(self._sync_history)

        self.zoom_out_btn.clicked.connect(lambda: self._set_zoom(self.canvas.zoom - 0.25))
        self.zoom_in_btn.clicked.connect(lambda: self._set_zoom(self.canvas.zoom + 0.25))
        self.zoom_fit_btn.clicked.connect(self._fit_zoom)

        self.copy_btn.clicked.connect(self._copy_image)
        self.save_btn.clicked.connect(self._save_image)
        self.cancel_btn.clicked.connect(self.reject)
        self.apply_btn.clicked.connect(self._apply_and_accept)

        self._fit_zoom()
        apply_surface_depth(self, theme.key)

    def result_image(self) -> Image.Image:
        return self._result_image

    def _set_zoom(self, zoom: float) -> None:
        self.canvas.set_zoom(zoom)
        self.zoom_label.setText(f"{round(self.canvas.zoom * 100)}%")

    def _fit_zoom(self) -> None:
        vw = max(320, self.scroll_area.viewport().width() - 24)
        vh = max(240, self.scroll_area.viewport().height() - 24)
        ratio = min(vw / max(1, self._base_image.width), vh / max(1, self._base_image.height), 1.0)
        self._set_zoom(max(0.25, ratio))

    def _sync_history(self) -> None:
        self.toolbar.update_history_state(
            can_undo=self.canvas.store.can_undo(),
            can_redo=self.canvas.store.can_redo(),
            has_items=self.canvas.store.has_items(),
        )

    def _undo(self) -> None:
        if self.canvas.store.undo():
            self._sync_history()
            self.canvas.update()

    def _redo(self) -> None:
        if self.canvas.store.redo():
            self._sync_history()
            self.canvas.update()

    def _clear(self) -> None:
        self.canvas.store.clear()
        self._sync_history()
        self.canvas.update()

    def _copy_image(self) -> None:
        from PySide6.QtGui import QGuiApplication

        from app.capture import pil_to_qpixmap

        rendered = self.canvas.render_result()
        QGuiApplication.clipboard().setPixmap(pil_to_qpixmap(rendered))
        self.copy_btn.setText("✓ Đã Copy!")

    def _save_image(self) -> None:
        rendered = self.canvas.render_result()
        save_pil_image_dialog(self, rendered)

    def _apply_and_accept(self) -> None:
        self._result_image = self.canvas.render_result()
        self.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if self.canvas.has_active_text_editor():
            if event.key() == Qt.Key.Key_Escape:
                self.canvas.cancel_text_editor()
                return
            super().keyPressEvent(event)
            return

        mods = event.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            if event.key() == Qt.Key.Key_Z:
                if mods & Qt.KeyboardModifier.ShiftModifier:
                    self._redo()
                else:
                    self._undo()
                return
            if event.key() == Qt.Key.Key_Y:
                self._redo()
                return
            if event.key() == Qt.Key.Key_S:
                self._save_image()
                return
            if event.key() == Qt.Key.Key_C:
                self._copy_image()
                return

        key_map = {
            Qt.Key.Key_P: DrawTool.PEN,
            Qt.Key.Key_H: DrawTool.HIGHLIGHTER,
            Qt.Key.Key_L: DrawTool.LINE,
            Qt.Key.Key_A: DrawTool.ARROW,
            Qt.Key.Key_R: DrawTool.RECT,
            Qt.Key.Key_O: DrawTool.ELLIPSE,
            Qt.Key.Key_T: DrawTool.TEXT,
            Qt.Key.Key_B: DrawTool.BLUR,
            Qt.Key.Key_N: DrawTool.STEP,
            Qt.Key.Key_I: DrawTool.EYEDROPPER,
        }
        if event.key() in key_map and not mods:
            self.toolbar.set_tool(key_map[event.key()])
            return
        super().keyPressEvent(event)
