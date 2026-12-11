"""Fullscreen frozen-screenshot selection overlay with floating action toolbar."""

from __future__ import annotations

from enum import Enum, auto

from PIL import Image
from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.capture import ScreenSnapshot
from app.ui.styles import APP_STYLESHEET

_HANDLE_RADIUS = 5
_HANDLE_HIT_SIZE = 12
_MIN_SELECTION = 10


class _DragMode(Enum):
    NONE = auto()
    CREATE = auto()
    MOVE = auto()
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
    rewrite_tests_clicked = Signal()
    google_ai_clicked = Signal(str)
    ai_submitted = Signal(str)
    copy_image_clicked = Signal()
    cancel_clicked = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("ToolbarCard")
        self.setStyleSheet(APP_STYLESHEET)
        self.setCursor(Qt.CursorShape.ArrowCursor)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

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
        self.copy_img_btn.setToolTip("Sao chép vùng ảnh đã chọn vào Clipboard")
        self.copy_img_btn.clicked.connect(self.copy_image_clicked.emit)

        self.cancel_btn = QPushButton("✕ Hủy")
        self.cancel_btn.setObjectName("DangerBtn")
        self.cancel_btn.setToolTip("Hủy (ESC)")
        self.cancel_btn.clicked.connect(self.cancel_clicked.emit)

        # Row 0: Content extraction & AI actions
        btn_grid.addWidget(self.ocr_btn, 0, 0)
        btn_grid.addWidget(self.translate_btn, 0, 1)
        btn_grid.addWidget(self.rewrite_tests_btn, 0, 2)
        btn_grid.addWidget(self.ai_toggle_btn, 0, 3)

        # Row 1: Browser AI & clipboard/cancel utilities
        btn_grid.addWidget(self.google_ai_btn, 1, 0)
        btn_grid.addWidget(self.copy_img_btn, 1, 1)
        btn_grid.addWidget(self.cancel_btn, 1, 3)

        root.addLayout(btn_grid)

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
        """Collapse the inline AI bar and clear previous prompt text."""
        self.prompt_input.clear()
        self.ai_panel.hide()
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
    """Fullscreen overlay that freezes the desktop and lets the user select a region."""

    ocr_requested = Signal(object)            # PIL.Image
    translate_requested = Signal(object)      # PIL.Image
    rewrite_tests_requested = Signal(object)  # PIL.Image
    google_ai_requested = Signal(object, str) # PIL.Image, optional prompt
    ai_requested = Signal(object, str)        # PIL.Image, prompt
    copy_image_requested = Signal(object)     # PIL.Image
    cancelled = Signal()

    def __init__(self, snapshot: ScreenSnapshot) -> None:
        super().__init__(None)
        self._snapshot = snapshot

        virtual_geo = QGuiApplication.primaryScreen().virtualGeometry()
        for screen in QGuiApplication.screens():
            virtual_geo = virtual_geo.united(screen.geometry())
        self._virtual_geo = virtual_geo

        dpr = snapshot.image.width / max(1, virtual_geo.width())
        self._pixmap = snapshot.to_pixmap(device_pixel_ratio=dpr)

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
        self._initial_selection = QRect()

        self._toolbar = _ActionToolbar(self)
        self._toolbar.hide()
        self._toolbar.ocr_clicked.connect(self._on_ocr)
        self._toolbar.translate_clicked.connect(self._on_translate)
        self._toolbar.rewrite_tests_clicked.connect(self._on_rewrite_tests)
        self._toolbar.google_ai_clicked.connect(self._on_google_ai)
        self._toolbar.ai_submitted.connect(self._on_ai)
        self._toolbar.copy_image_clicked.connect(self._on_copy_image)
        self._toolbar.cancel_clicked.connect(self._cancel)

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
            self._paint_selection_chrome(painter, self._selection)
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

        painter.setPen(QPen(QColor("#334155"), 1))
        painter.setBrush(QColor(15, 23, 42, 225))
        painter.drawRoundedRect(pill_rect, 17, 17)
        painter.setPen(QColor("#F8FAFC"))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_selection_chrome(self, painter: QPainter, sel: QRect) -> None:
        # Crisp border
        painter.setPen(QPen(QColor("#38BDF8"), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(sel)

        # 8 resize handles
        painter.setPen(QPen(QColor("#0F172A"), 1.5))
        painter.setBrush(QColor("#38BDF8"))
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

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(15, 23, 42, 220))
        painter.drawRoundedRect(badge_rect, 6, 6)
        painter.setPen(QColor("#E2E8F0"))
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, dim_text)

    # ------------------------------------------------------------------
    # Mouse & keyboard interaction
    # ------------------------------------------------------------------
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton:
            self._cancel()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return

        pos = event.position().toPoint()
        if self._has_valid_selection():
            hit = self._hit_test(pos)
            if hit != _DragMode.NONE:
                self._drag_mode = hit
                self._drag_origin = pos
                self._initial_selection = QRect(self._selection)
                self._toolbar.hide()
                return

        # Start a fresh selection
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
            self._cancel()
            return
        super().keyPressEvent(event)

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

    def _hit_test(self, pos: QPoint) -> _DragMode:
        for mode, pt in self._handle_points(self._selection).items():
            hit_rect = QRect(
                pt.x() - _HANDLE_HIT_SIZE // 2,
                pt.y() - _HANDLE_HIT_SIZE // 2,
                _HANDLE_HIT_SIZE,
                _HANDLE_HIT_SIZE,
            )
            if hit_rect.contains(pos):
                return mode
        if self._selection.contains(pos):
            return _DragMode.MOVE
        return _DragMode.NONE

    def _update_hover_cursor(self, pos: QPoint) -> None:
        if not self._has_valid_selection():
            self.setCursor(Qt.CursorShape.CrossCursor)
            return
        mode = self._hit_test(pos)
        cursor_map = {
            _DragMode.RESIZE_TL: Qt.CursorShape.SizeFDiagCursor,
            _DragMode.RESIZE_BR: Qt.CursorShape.SizeFDiagCursor,
            _DragMode.RESIZE_TR: Qt.CursorShape.SizeBDiagCursor,
            _DragMode.RESIZE_BL: Qt.CursorShape.SizeBDiagCursor,
            _DragMode.RESIZE_T: Qt.CursorShape.SizeVerCursor,
            _DragMode.RESIZE_B: Qt.CursorShape.SizeVerCursor,
            _DragMode.RESIZE_L: Qt.CursorShape.SizeHorCursor,
            _DragMode.RESIZE_R: Qt.CursorShape.SizeHorCursor,
            _DragMode.MOVE: Qt.CursorShape.SizeAllCursor,
        }
        self.setCursor(cursor_map.get(mode, Qt.CursorShape.CrossCursor))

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
        return self._snapshot.crop_logical_rect(self._selection, self.width(), self.height())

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

    def _cancel(self) -> None:
        self.hide()
        self.cancelled.emit()
        self.deleteLater()
