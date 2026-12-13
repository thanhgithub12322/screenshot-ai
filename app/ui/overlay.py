"""Fullscreen frozen-screenshot selection overlay with floating action toolbar."""

from __future__ import annotations

from enum import Enum, auto
import math

from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.capture import ScreenSnapshot
from app.config import DEFAULT_UI_THEME
from app.ui.annotations import (
    Annotation,
    AnnotationStore,
    DrawingToolbar,
    DrawTool,
    paint_annotations,
    paint_color_probe_badge,
    pil_to_qimage,
    render_annotations_onto_pil,
    snap_angle_45,
    snap_square,
    text_font_for_width,
)
from app.ui.color_picker import format_color_for_modifiers, sample_snapshot_pixel
from app.ui.styles import build_stylesheet, get_theme

_HANDLE_RADIUS = 5
_HANDLE_HIT_SIZE = 12
_MIN_SELECTION = 10


class _DragMode(Enum):
    NONE = auto()
    CREATE = auto()
    MOVE = auto()
    DRAW = auto()
    RESIZE_TL = auto()
    RESIZE_T = auto()
    RESIZE_TR = auto()
    RESIZE_R = auto()
    RESIZE_BR = auto()
    RESIZE_B = auto()
    RESIZE_BL = auto()
    RESIZE_L = auto()


class _ActionToolbar(QFrame):
    """Floating action bar anchored near the selected screenshot region."""

    ocr_clicked = Signal()
    translate_clicked = Signal()
    ocr_translate_clicked = Signal(str)
    rewrite_tests_clicked = Signal()
    google_ai_clicked = Signal(str)
    ai_submitted = Signal(str)
    copy_image_clicked = Signal()
    save_image_clicked = Signal()
    cancel_clicked = Signal()

    def __init__(self, parent: QWidget, *, theme_key: str = DEFAULT_UI_THEME) -> None:
        super().__init__(parent)
        self.setObjectName("ToolbarCard")
        self.setStyleSheet(build_stylesheet(theme_key))
        self.setCursor(Qt.CursorShape.ArrowCursor)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        btn_grid = QGridLayout()
        btn_grid.setContentsMargins(0, 0, 0, 0)
        btn_grid.setSpacing(6)

        self.ocr_btn = QPushButton("📝 Image to Text")
        self.ocr_btn.setObjectName("PrimaryBtn")
        self.ocr_btn.setToolTip("Trích xuất văn bản từ vùng ảnh đã chọn (OCR)")
        self.ocr_btn.clicked.connect(self.ocr_clicked.emit)

        self.translate_btn = QPushButton("🔤 Dịch Anh → Việt")
        self.translate_btn.setObjectName("TranslateBtn")
        self.translate_btn.setToolTip("Dịch nhanh nội dung tiếng Anh trong ảnh sang tiếng Việt (Gemini)")
        self.translate_btn.clicked.connect(self.translate_clicked.emit)

        self.rewrite_tests_btn = QPushButton("⚡ Viết lại Test")
        self.rewrite_tests_btn.setObjectName("RewriteBtn")
        self.rewrite_tests_btn.setToolTip(
            "Dùng Gemini API viết lại danh sách test nhanh (cpl 5, fpl 5, ...) và tự copy"
        )
        self.rewrite_tests_btn.clicked.connect(self.rewrite_tests_clicked.emit)

        self.ai_toggle_btn = QPushButton("✨ Hỏi Gemini")
        self.ai_toggle_btn.setObjectName("AiBtn")
        self.ai_toggle_btn.setToolTip("Hỏi trực tiếp Gemini ngay trên app về vùng ảnh đã chọn")
        self.ai_toggle_btn.clicked.connect(self._toggle_ai_bar)

        self.google_ai_btn = QPushButton("🌐 Google AI")
        self.google_ai_btn.setObjectName("GoogleAiBtn")
        self.google_ai_btn.setToolTip("Mở Google AI Mode trên Chrome và tự dán ảnh đã chọn")
        self.google_ai_btn.clicked.connect(
            lambda: self.google_ai_clicked.emit(self.prompt_input.text().strip())
        )

        self.copy_img_btn = QPushButton("📋 Copy Ảnh")
        self.copy_img_btn.setToolTip("Sao chép vùng ảnh đã chọn (kèm nét vẽ) vào Clipboard (Ctrl+C)")
        self.copy_img_btn.clicked.connect(self.copy_image_clicked.emit)

        self.save_img_btn = QPushButton("💾 Lưu Ảnh")
        self.save_img_btn.setToolTip("Lưu vùng ảnh đã chọn (kèm nét vẽ) ra file ảnh (Ctrl+S)")
        self.save_img_btn.clicked.connect(self.save_image_clicked.emit)

        self.cancel_btn = QPushButton("✕ Hủy")
        self.cancel_btn.setObjectName("DangerBtn")
        self.cancel_btn.setToolTip("Hủy (ESC)")
        self.cancel_btn.clicked.connect(self.cancel_clicked.emit)

        # Row 0: Content extraction & AI actions
        btn_grid.addWidget(self.ocr_btn, 0, 0)
        btn_grid.addWidget(self.translate_btn, 0, 1)
        btn_grid.addWidget(self.rewrite_tests_btn, 0, 2)
        btn_grid.addWidget(self.ai_toggle_btn, 0, 3)

        # Row 1: Browser AI & clipboard/save/cancel utilities
        btn_grid.addWidget(self.google_ai_btn, 1, 0)
        btn_grid.addWidget(self.copy_img_btn, 1, 1)
        btn_grid.addWidget(self.save_img_btn, 1, 2)
        btn_grid.addWidget(self.cancel_btn, 1, 3)

        root.addLayout(btn_grid)

        top_divider = QFrame()
        top_divider.setObjectName("Divider")
        root.addWidget(top_divider)

        # Compact Image -> Text -> Translate strip
        ocr_translate_row = QHBoxLayout()
        ocr_translate_row.setContentsMargins(0, 0, 0, 0)
        ocr_translate_row.setSpacing(6)
        ocr_translate_label = QLabel("Ảnh → Chữ → Dịch:")
        ocr_translate_label.setObjectName("SectionTitle")
        ocr_translate_row.addWidget(ocr_translate_label)

        self.ocr_translate_vi_en_btn = QPushButton("🇻🇳 → 🇬🇧 Việt → Anh")
        self.ocr_translate_vi_en_btn.setObjectName("QuickTranslateBtn")
        self.ocr_translate_vi_en_btn.setToolTip(
            "Trích xuất chữ trong ảnh (OCR) rồi dịch tiếng Việt sang tiếng Anh"
        )
        self.ocr_translate_vi_en_btn.clicked.connect(
            lambda: self.ocr_translate_clicked.emit("vi_en")
        )

        self.ocr_translate_auto_vi_btn = QPushButton("✨ → 🇻🇳 Tự động → Việt")
        self.ocr_translate_auto_vi_btn.setObjectName("QuickTranslateBtn")
        self.ocr_translate_auto_vi_btn.setToolTip(
            "Trích xuất chữ trong ảnh (OCR), tự nhận diện ngôn ngữ rồi dịch sang tiếng Việt"
        )
        self.ocr_translate_auto_vi_btn.clicked.connect(
            lambda: self.ocr_translate_clicked.emit("auto_vi")
        )

        self.ocr_translate_en_vi_btn = QPushButton("🇬🇧 → 🇻🇳 Anh → Việt")
        self.ocr_translate_en_vi_btn.setObjectName("QuickTranslateBtn")
        self.ocr_translate_en_vi_btn.setToolTip(
            "Trích xuất chữ trong ảnh (OCR) rồi dịch tiếng Anh sang tiếng Việt (hỗ trợ cả offline)"
        )
        self.ocr_translate_en_vi_btn.clicked.connect(
            lambda: self.ocr_translate_clicked.emit("en_vi")
        )

        ocr_translate_row.addWidget(self.ocr_translate_vi_en_btn)
        ocr_translate_row.addWidget(self.ocr_translate_auto_vi_btn)
        ocr_translate_row.addWidget(self.ocr_translate_en_vi_btn)
        ocr_translate_row.addStretch(1)
        root.addLayout(ocr_translate_row)

        draw_divider = QFrame()
        draw_divider.setObjectName("Divider")
        root.addWidget(draw_divider)

        # Compact drawing & annotation toolbar
        self.draw_toolbar = DrawingToolbar(self, include_select=True, theme_key=theme_key)
        root.addWidget(self.draw_toolbar)

        # Collapsible inline AI prompt panel
        self.ai_panel = QWidget()
        ai_layout = QVBoxLayout(self.ai_panel)
        ai_layout.setContentsMargins(0, 2, 0, 0)
        ai_layout.setSpacing(6)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(5)
        for label, prompt in (
            ("Giải thích", "Hãy giải thích chi tiết nội dung trong ảnh này."),
            ("Dịch tiếng Việt", "Hãy dịch toàn bộ nội dung trong ảnh sang tiếng Việt tự nhiên."),
            ("Tóm tắt", "Hãy tóm tắt ngắn gọn các ý chính trong ảnh này."),
            ("Sửa lỗi / Code", "Hãy phân tích đoạn code/lỗi trong ảnh và đề xuất cách sửa."),
        ):
            chip = QPushButton(label)
            chip.setObjectName("ChipBtn")
            chip.clicked.connect(lambda _checked=False, p=prompt: self.ai_submitted.emit(p))
            chips_row.addWidget(chip)
        chips_row.addStretch(1)
        ai_layout.addLayout(chips_row)

        input_row = QHBoxLayout()
        input_row.setSpacing(6)
        self.prompt_input = QLineEdit()
        self.prompt_input.setPlaceholderText("Nhập câu hỏi để hỏi trực tiếp Gemini trên app rồi nhấn Enter...")
        self.prompt_input.setMinimumWidth(300)
        self.prompt_input.returnPressed.connect(self._submit_prompt)

        self.send_ai_btn = QPushButton("Gửi Gemini ↵")
        self.send_ai_btn.setObjectName("AiBtn")
        self.send_ai_btn.clicked.connect(self._submit_prompt)

        input_row.addWidget(self.prompt_input, 1)
        input_row.addWidget(self.send_ai_btn)
        ai_layout.addLayout(input_row)

        self.ai_panel.hide()
        root.addWidget(self.ai_panel)
        self.adjustSize()

    def reset(self) -> None:
        """Collapse the inline AI bar, clear prompt text, and reset drawing tools."""
        self.prompt_input.clear()
        self.ai_panel.hide()
        self.draw_toolbar.reset()
        self.adjustSize()

    def _toggle_ai_bar(self) -> None:
        visible = not self.ai_panel.isVisible()
        self.ai_panel.setVisible(visible)
        self.adjustSize()
        if isinstance(self.parentWidget(), SelectionOverlay):
            self.parentWidget().reposition_toolbar()
        if visible:
            self.prompt_input.setFocus()

    def _submit_prompt(self) -> None:
        text = self.prompt_input.text().strip()
        if not text:
            text = "Hãy mô tả và giải thích nội dung trong hình ảnh này."
        self.ai_submitted.emit(text)


class SelectionOverlay(QWidget):
    """Fullscreen overlay that freezes the desktop and lets the user select and annotate a region."""

    ocr_requested = Signal(object)            # PIL.Image
    translate_requested = Signal(object)      # PIL.Image
    ocr_translate_requested = Signal(object, str)  # PIL.Image, translation mode
    rewrite_tests_requested = Signal(object)  # PIL.Image
    google_ai_requested = Signal(object, str) # PIL.Image, optional prompt
    ai_requested = Signal(object, str)        # PIL.Image, prompt
    copy_image_requested = Signal(object)     # PIL.Image
    save_image_requested = Signal(object)     # PIL.Image
    cancelled = Signal()

    def __init__(self, snapshot: ScreenSnapshot, *, theme_key: str = DEFAULT_UI_THEME) -> None:
        super().__init__(None)
        self._snapshot = snapshot
        self._theme = get_theme(theme_key)

        virtual_geo = QGuiApplication.primaryScreen().virtualGeometry()
        for screen in QGuiApplication.screens():
            virtual_geo = virtual_geo.united(screen.geometry())
        self._virtual_geo = virtual_geo

        dpr = snapshot.image.width / max(1, virtual_geo.width())
        self._pixmap = snapshot.to_pixmap(device_pixel_ratio=dpr)
        self._source_qimage = pil_to_qimage(snapshot.image)
        self._raw_pixmap = QPixmap.fromImage(self._source_qimage)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(virtual_geo)

        self._selection = QRect()
        self._drag_mode = _DragMode.NONE
        self._drag_origin = QPoint()
        self._drag_origin_f = QPointF()
        self._initial_selection = QRect()

        self._annotations = AnnotationStore()
        self._active_annotation: Annotation | None = None
        self._text_input: QLineEdit | None = None
        self._text_pos = QPointF()
        self._hover_pos: QPoint | None = None
        self._copied_color_note = ""

        self._toolbar = _ActionToolbar(self, theme_key=self._theme.key)
        self._toolbar.hide()
        self._toolbar.ocr_clicked.connect(self._on_ocr)
        self._toolbar.translate_clicked.connect(self._on_translate)
        self._toolbar.ocr_translate_clicked.connect(self._on_ocr_translate)
        self._toolbar.rewrite_tests_clicked.connect(self._on_rewrite_tests)
        self._toolbar.google_ai_clicked.connect(self._on_google_ai)
        self._toolbar.ai_submitted.connect(self._on_ai)
        self._toolbar.copy_image_clicked.connect(self._on_copy_image)
        self._toolbar.save_image_clicked.connect(self._on_save_image)
        self._toolbar.cancel_clicked.connect(self._cancel)

        self._toolbar.draw_toolbar.tool_changed.connect(self._on_draw_tool_changed)
        self._toolbar.draw_toolbar.undo_clicked.connect(self._undo_annotation)
        self._toolbar.draw_toolbar.redo_clicked.connect(self._redo_annotation)
        self._toolbar.draw_toolbar.clear_clicked.connect(self._clear_annotations)

    def show_overlay(self) -> None:
        """Display the overlay across the virtual screen and grab keyboard focus."""
        self.setGeometry(self._virtual_geo)
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------
    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Draw frozen desktop screenshot across full overlay
        painter.drawPixmap(self.rect(), self._pixmap)

        # Dimmed mask around selection
        overlay_color = QColor(0, 0, 0, 125)
        if self._has_valid_selection():
            path = QPainterPath()
            path.addRect(self.rect())
            inner = QPainterPath()
            inner.addRect(self._selection)
            painter.fillPath(path.subtracted(inner), overlay_color)

            # Render annotations clipped inside the selected region
            if self._annotations.has_items() or self._active_annotation is not None:
                painter.save()
                painter.setClipRect(self._selection)
                paint_annotations(
                    painter,
                    self._annotations.items,
                    active_preview=self._active_annotation,
                    source_image=self._source_qimage,
                    source_offset=QPointF(0.0, 0.0),
                    source_scale_x=self._source_qimage.width() / max(1, self.width()),
                    source_scale_y=self._source_qimage.height() / max(1, self.height()),
                )
                painter.restore()

            self._paint_selection_chrome(painter, self._selection)

            if (
                self._toolbar.draw_toolbar.current_tool() == DrawTool.EYEDROPPER
                and self._hover_pos is not None
                and self._selection.contains(self._hover_pos)
            ):
                rgb, coords = sample_snapshot_pixel(
                    self._snapshot,
                    self._hover_pos,
                    max(1, self.width()),
                    max(1, self.height()),
                )
                paint_color_probe_badge(
                    painter,
                    self._hover_pos,
                    self.rect(),
                    rgb,
                    copied_note=self._copied_color_note,
                    source_pixmap=self._raw_pixmap,
                    sample_point=coords,
                    theme_key=self._theme.key,
                )
        else:
            painter.fillRect(self.rect(), overlay_color)
            self._paint_top_hint(painter, "Kéo chuột để chọn vùng cần xử lý  •  Nhấn ESC để hủy")

    def _paint_top_hint(self, painter: QPainter, text: str) -> None:
        metrics = painter.fontMetrics()
        text_w = metrics.horizontalAdvance(text)
        pill_w = text_w + 28
        pill_h = 34
        x = (self.width() - pill_w) // 2
        y = 24
        pill_rect = QRect(x, y, pill_w, pill_h)

        r_bg, g_bg, b_bg, a_bg = self._theme.overlay_pill_rgba
        painter.setPen(QPen(QColor(self._theme.overlay_pill_border), 1.5))
        painter.setBrush(QColor(r_bg, g_bg, b_bg, a_bg))
        painter.drawRoundedRect(pill_rect, 17, 17)
        painter.setPen(QColor(self._theme.overlay_pill_text))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_selection_chrome(self, painter: QPainter, sel: QRect) -> None:
        # Crisp themed border
        painter.setPen(QPen(QColor(self._theme.overlay_border), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(sel)

        # 8 themed resize handles
        painter.setPen(QPen(QColor(self._theme.overlay_handle_border), 1.5))
        painter.setBrush(QColor(self._theme.overlay_handle))
        for pt in self._handle_points(sel).values():
            painter.drawEllipse(pt, _HANDLE_RADIUS, _HANDLE_RADIUS)

        # Dimension badge
        scale_x = self._snapshot.image.width / max(1, self.width())
        scale_y = self._snapshot.image.height / max(1, self.height())
        px_w = round(sel.width() * scale_x)
        px_h = round(sel.height() * scale_y)
        dim_text = f"{px_w} × {px_h} px"
        metrics = painter.fontMetrics()
        badge_w = metrics.horizontalAdvance(dim_text) + 16
        badge_h = 24
        badge_y = sel.top() - badge_h - 6
        if badge_y < 6:
            badge_y = sel.top() + 6
        badge_x = max(6, min(sel.left(), self.width() - badge_w - 6))
        badge_rect = QRect(badge_x, badge_y, badge_w, badge_h)

        r_bg, g_bg, b_bg, a_bg = self._theme.overlay_pill_rgba
        painter.setPen(QPen(QColor(self._theme.overlay_pill_border), 1))
        painter.setBrush(QColor(r_bg, g_bg, b_bg, a_bg))
        painter.drawRoundedRect(badge_rect, 8, 8)
        painter.setPen(QColor(self._theme.overlay_pill_text))
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, dim_text)

    # ------------------------------------------------------------------
    # Mouse & keyboard interaction
    # ------------------------------------------------------------------
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton:
            if self._text_input is not None:
                self._commit_text_input(cancel=True)
                self.setFocus()
                return
            self._cancel()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return

        self._commit_text_input()
        pos = event.position().toPoint()
        pos_f = event.position()
        tool = self._toolbar.draw_toolbar.current_tool()

        if self._has_valid_selection():
            handle_hit = self._hit_test_handles(pos)
            if handle_hit != _DragMode.NONE:
                self._drag_mode = handle_hit
                self._drag_origin = pos
                self._initial_selection = QRect(self._selection)
                self._toolbar.hide()
                return

            if tool == DrawTool.SELECT:
                if self._selection.contains(pos):
                    self._drag_mode = _DragMode.MOVE
                    self._drag_origin = pos
                    self._initial_selection = QRect(self._selection)
                    self._toolbar.hide()
                    return
            else:
                if self._selection.contains(pos):
                    clamped = self._clamp_point_in_selection(pos_f)
                    if tool == DrawTool.EYEDROPPER:
                        self._hover_pos = pos
                        rgb, _coords = sample_snapshot_pixel(
                            self._snapshot,
                            pos,
                            max(1, self.width()),
                            max(1, self.height()),
                        )
                        r, g, b = rgb
                        code = format_color_for_modifiers(rgb, event.modifiers())
                        QGuiApplication.clipboard().setText(code)
                        self._toolbar.draw_toolbar.set_color(QColor(r, g, b))
                        self._copied_color_note = f"✓ Copy {code}"
                        self.update()
                        return
                    if tool == DrawTool.TEXT:
                        self._open_text_input(clamped)
                        return
                    if tool == DrawTool.STEP:
                        ann = Annotation(
                            tool=DrawTool.STEP,
                            color=self._toolbar.draw_toolbar.current_color(),
                            width=self._toolbar.draw_toolbar.current_width(),
                            points=[clamped],
                            step_number=self._annotations.next_step_number(),
                        )
                        self._annotations.add(ann)
                        self._sync_draw_history()
                        self.update()
                        return
                    self._drag_mode = _DragMode.DRAW
                    self._drag_origin_f = clamped
                    self._active_annotation = Annotation(
                        tool=tool,
                        color=self._toolbar.draw_toolbar.current_color(),
                        width=self._toolbar.draw_toolbar.current_width(),
                        points=[clamped, clamped],
                    )
                    self._toolbar.hide()
                    self.update()
                return

        # Start a fresh selection
        self._annotations.reset()
        self._sync_draw_history()
        self._toolbar.reset()
        self._toolbar.hide()
        self._drag_mode = _DragMode.CREATE
        self._drag_origin = pos
        self._selection = QRect(pos, QSize(0, 0))
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position().toPoint()

        if self._drag_mode == _DragMode.NONE:
            self._update_hover_cursor(pos)
            if self._has_valid_selection() and self._toolbar.draw_toolbar.current_tool() == DrawTool.EYEDROPPER:
                self._hover_pos = pos
                self._copied_color_note = ""
                self.update()
            return

        if self._drag_mode == _DragMode.DRAW and self._active_annotation is not None:
            pos_f = self._clamp_point_in_selection(event.position())
            shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            tool = self._active_annotation.tool
            if tool == DrawTool.PEN:
                self._active_annotation.points.append(pos_f)
            elif tool == DrawTool.HIGHLIGHTER:
                if shift_held:
                    end = self._clamp_point_in_selection(snap_angle_45(self._drag_origin_f, pos_f))
                    self._active_annotation.points = [self._drag_origin_f, end]
                else:
                    self._active_annotation.points.append(pos_f)
            elif tool in (DrawTool.LINE, DrawTool.ARROW):
                end = self._clamp_point_in_selection(snap_angle_45(self._drag_origin_f, pos_f)) if shift_held else pos_f
                self._active_annotation.points = [self._drag_origin_f, end]
            elif tool in (DrawTool.RECT, DrawTool.ELLIPSE, DrawTool.BLUR):
                end = self._clamp_point_in_selection(snap_square(self._drag_origin_f, pos_f)) if shift_held else pos_f
                self._active_annotation.points = [self._drag_origin_f, end]
            self.update()
            return

        if self._drag_mode == _DragMode.CREATE:
            self._selection = QRect(self._drag_origin, pos).normalized().intersected(self.rect())
        elif self._drag_mode == _DragMode.MOVE:
            delta = pos - self._drag_origin
            moved = self._initial_selection.translated(delta)
            moved = self._clamp_rect_inside_bounds(moved)
            self._selection = moved
        else:
            self._selection = self._resize_selection(pos)

        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or self._drag_mode == _DragMode.NONE:
            return

        if self._drag_mode == _DragMode.DRAW:
            self._drag_mode = _DragMode.NONE
            ann = self._active_annotation
            self._active_annotation = None
            if ann is not None and self._is_valid_annotation(ann):
                self._annotations.add(ann)
                self._sync_draw_history()
            self.reposition_toolbar()
            self._toolbar.show()
            self._toolbar.raise_()
            self.update()
            return

        self._drag_mode = _DragMode.NONE
        if self._has_valid_selection():
            self.reposition_toolbar()
            self._toolbar.show()
            self._toolbar.raise_()
        else:
            self._selection = QRect()
            self._toolbar.hide()
        self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            if self._text_input is not None:
                self._commit_text_input(cancel=True)
                self.setFocus()
                return
            self._cancel()
            return

        if self._toolbar.prompt_input.hasFocus() or (self._text_input is not None and self._text_input.hasFocus()):
            super().keyPressEvent(event)
            return

        mods = event.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            if event.key() == Qt.Key.Key_Z:
                if mods & Qt.KeyboardModifier.ShiftModifier:
                    self._redo_annotation()
                else:
                    self._undo_annotation()
                return
            if event.key() == Qt.Key.Key_Y:
                self._redo_annotation()
                return
            if event.key() == Qt.Key.Key_C and self._has_valid_selection():
                self._on_copy_image()
                return
            if event.key() == Qt.Key.Key_S and self._has_valid_selection():
                self._on_save_image()
                return

        if self._has_valid_selection() and not mods:
            key_map = {
                Qt.Key.Key_V: DrawTool.SELECT,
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
            if event.key() in key_map:
                self._toolbar.draw_toolbar.set_tool(key_map[event.key()])
                return

        super().keyPressEvent(event)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        from PySide6.QtCore import QEvent

        if obj is self._text_input and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self._commit_text_input(cancel=True)
                self.setFocus()
                return True
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------
    # Annotation helpers
    # ------------------------------------------------------------------
    def _on_draw_tool_changed(self, _tool: DrawTool) -> None:
        self._commit_text_input()
        self._copied_color_note = ""
        self._update_hover_cursor(self.mapFromGlobal(self.cursor().pos()))
        self.update()

    def _undo_annotation(self) -> None:
        self._commit_text_input(cancel=True)
        if self._annotations.undo():
            self._sync_draw_history()
            self.update()

    def _redo_annotation(self) -> None:
        self._commit_text_input(cancel=True)
        if self._annotations.redo():
            self._sync_draw_history()
            self.update()

    def _clear_annotations(self) -> None:
        self._commit_text_input(cancel=True)
        self._annotations.clear()
        self._sync_draw_history()
        self.update()

    def _sync_draw_history(self) -> None:
        self._toolbar.draw_toolbar.update_history_state(
            can_undo=self._annotations.can_undo(),
            can_redo=self._annotations.can_redo(),
            has_items=self._annotations.has_items(),
        )

    def _open_text_input(self, pos: QPointF) -> None:
        self._commit_text_input(cancel=True)
        editor = QLineEdit(self)
        editor.setPlaceholderText("Nhập chữ rồi nhấn Enter...")
        color = self._toolbar.draw_toolbar.current_color()
        width = self._toolbar.draw_toolbar.current_width()
        editor.setFont(text_font_for_width(width))
        editor.setStyleSheet(
            f"QLineEdit {{ background-color: rgba(15, 23, 42, 220); color: {color.name()}; "
            f"border: 1.5px solid {color.name()}; border-radius: 6px; padding: 3px 8px; }}"
        )
        editor.setMinimumWidth(190)
        editor.adjustSize()
        x = max(self._selection.left() + 2, min(round(pos.x()), max(self._selection.left() + 2, self._selection.right() - 194)))
        y = max(self._selection.top() + 2, min(round(pos.y()), max(self._selection.top() + 2, self._selection.bottom() - 34)))
        editor.move(x, y)
        editor.installEventFilter(self)
        editor.returnPressed.connect(self._commit_text_input)
        editor.show()
        editor.raise_()
        editor.setFocus()
        self._text_input = editor
        self._text_pos = pos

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
                color=self._toolbar.draw_toolbar.current_color(),
                width=self._toolbar.draw_toolbar.current_width(),
                points=[self._text_pos],
                text=text,
            )
            self._annotations.add(ann)
            self._sync_draw_history()
            self.update()

    def _clamp_point_in_selection(self, pos: QPointF) -> QPointF:
        x = max(float(self._selection.left()), min(pos.x(), float(self._selection.right())))
        y = max(float(self._selection.top()), min(pos.y(), float(self._selection.bottom())))
        return QPointF(x, y)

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

    # ------------------------------------------------------------------
    # Geometry helpers
    # ------------------------------------------------------------------
    def _has_valid_selection(self) -> bool:
        return self._selection.width() >= _MIN_SELECTION and self._selection.height() >= _MIN_SELECTION

    def _handle_points(self, sel: QRect) -> dict[_DragMode, QPoint]:
        cx = (sel.left() + sel.right()) // 2
        cy = (sel.top() + sel.bottom()) // 2
        return {
            _DragMode.RESIZE_TL: sel.topLeft(),
            _DragMode.RESIZE_T: QPoint(cx, sel.top()),
            _DragMode.RESIZE_TR: sel.topRight(),
            _DragMode.RESIZE_R: QPoint(sel.right(), cy),
            _DragMode.RESIZE_BR: sel.bottomRight(),
            _DragMode.RESIZE_B: QPoint(cx, sel.bottom()),
            _DragMode.RESIZE_BL: sel.bottomLeft(),
            _DragMode.RESIZE_L: QPoint(sel.left(), cy),
        }

    def _hit_test_handles(self, pos: QPoint) -> _DragMode:
        for mode, pt in self._handle_points(self._selection).items():
            hit_rect = QRect(
                pt.x() - _HANDLE_HIT_SIZE // 2,
                pt.y() - _HANDLE_HIT_SIZE // 2,
                _HANDLE_HIT_SIZE,
                _HANDLE_HIT_SIZE,
            )
            if hit_rect.contains(pos):
                return mode
        return _DragMode.NONE

    def _hit_test(self, pos: QPoint) -> _DragMode:
        handle = self._hit_test_handles(pos)
        if handle != _DragMode.NONE:
            return handle
        if self._selection.contains(pos):
            return _DragMode.MOVE
        return _DragMode.NONE

    def _update_hover_cursor(self, pos: QPoint) -> None:
        if not self._has_valid_selection():
            self.setCursor(Qt.CursorShape.CrossCursor)
            return
        handle_mode = self._hit_test_handles(pos)
        cursor_map = {
            _DragMode.RESIZE_TL: Qt.CursorShape.SizeFDiagCursor,
            _DragMode.RESIZE_BR: Qt.CursorShape.SizeFDiagCursor,
            _DragMode.RESIZE_TR: Qt.CursorShape.SizeBDiagCursor,
            _DragMode.RESIZE_BL: Qt.CursorShape.SizeBDiagCursor,
            _DragMode.RESIZE_T: Qt.CursorShape.SizeVerCursor,
            _DragMode.RESIZE_B: Qt.CursorShape.SizeVerCursor,
            _DragMode.RESIZE_L: Qt.CursorShape.SizeHorCursor,
            _DragMode.RESIZE_R: Qt.CursorShape.SizeHorCursor,
        }
        if handle_mode in cursor_map:
            self.setCursor(cursor_map[handle_mode])
            return

        tool = self._toolbar.draw_toolbar.current_tool()
        if self._selection.contains(pos):
            if tool == DrawTool.SELECT:
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            elif tool == DrawTool.TEXT:
                self.setCursor(Qt.CursorShape.IBeamCursor)
            else:
                self.setCursor(Qt.CursorShape.CrossCursor)
            return

        self.setCursor(Qt.CursorShape.CrossCursor if tool == DrawTool.SELECT else Qt.CursorShape.ArrowCursor)

    def _clamp_rect_inside_bounds(self, rect: QRect) -> QRect:
        x = max(0, min(rect.left(), self.width() - rect.width()))
        y = max(0, min(rect.top(), self.height() - rect.height()))
        return QRect(x, y, rect.width(), rect.height())

    def _resize_selection(self, pos: QPoint) -> QRect:
        r = QRect(self._initial_selection)
        clamped_x = max(0, min(pos.x(), self.width() - 1))
        clamped_y = max(0, min(pos.y(), self.height() - 1))

        if self._drag_mode in (_DragMode.RESIZE_TL, _DragMode.RESIZE_L, _DragMode.RESIZE_BL):
            r.setLeft(min(clamped_x, r.right() - _MIN_SELECTION))
        if self._drag_mode in (_DragMode.RESIZE_TR, _DragMode.RESIZE_R, _DragMode.RESIZE_BR):
            r.setRight(max(clamped_x, r.left() + _MIN_SELECTION))
        if self._drag_mode in (_DragMode.RESIZE_TL, _DragMode.RESIZE_T, _DragMode.RESIZE_TR):
            r.setTop(min(clamped_y, r.bottom() - _MIN_SELECTION))
        if self._drag_mode in (_DragMode.RESIZE_BL, _DragMode.RESIZE_B, _DragMode.RESIZE_BR):
            r.setBottom(max(clamped_y, r.top() + _MIN_SELECTION))
        return r.normalized()

    def reposition_toolbar(self) -> None:
        """Position the floating toolbar cleanly below or above the selection."""
        if not self._has_valid_selection():
            return
        self._toolbar.adjustSize()
        tb_w = self._toolbar.width()
        tb_h = self._toolbar.height()
        margin = 10

        x = max(margin, min(self._selection.right() - tb_w, self.width() - tb_w - margin))
        y_below = self._selection.bottom() + margin
        y_above = self._selection.top() - tb_h - margin

        if y_below + tb_h <= self.height() - margin:
            y = y_below
        elif y_above >= margin:
            y = y_above
        else:
            y = max(margin, self.height() - tb_h - margin)

        self._toolbar.move(x, y)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _cropped_image(self) -> Image.Image:
        self._commit_text_input()
        base = self._snapshot.crop_logical_rect(self._selection, self.width(), self.height())
        if not self._annotations.has_items():
            return base
        scale_x = base.width / max(1, self._selection.width())
        scale_y = base.height / max(1, self._selection.height())
        return render_annotations_onto_pil(
            base,
            self._annotations.items,
            offset=QPointF(float(self._selection.left()), float(self._selection.top())),
            scale_x=scale_x,
            scale_y=scale_y,
        )

    def _on_ocr(self) -> None:
        cropped = self._cropped_image()
        self.hide()
        self.ocr_requested.emit(cropped)
        self.deleteLater()

    def _on_translate(self) -> None:
        cropped = self._cropped_image()
        self.hide()
        self.translate_requested.emit(cropped)
        self.deleteLater()

    def _on_ocr_translate(self, mode: str) -> None:
        cropped = self._cropped_image()
        self.hide()
        self.ocr_translate_requested.emit(cropped, mode)
        self.deleteLater()

    def _on_rewrite_tests(self) -> None:
        cropped = self._cropped_image()
        self.hide()
        self.rewrite_tests_requested.emit(cropped)
        self.deleteLater()

    def _on_google_ai(self, prompt: str = "") -> None:
        cropped = self._cropped_image()
        self.hide()
        self.google_ai_requested.emit(cropped, prompt)
        self.deleteLater()

    def _on_ai(self, prompt: str) -> None:
        cropped = self._cropped_image()
        self.hide()
        self.ai_requested.emit(cropped, prompt)
        self.deleteLater()

    def _on_copy_image(self) -> None:
        cropped = self._cropped_image()
        self.hide()
        self.copy_image_requested.emit(cropped)
        self.deleteLater()

    def _on_save_image(self) -> None:
        cropped = self._cropped_image()
        self.hide()
        self.save_image_requested.emit(cropped)
        self.deleteLater()

    def _cancel(self) -> None:
        self._commit_text_input(cancel=True)
        self.hide()
        self.cancelled.emit()
        self.deleteLater()
