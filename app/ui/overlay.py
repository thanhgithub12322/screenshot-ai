"""Fullscreen frozen-screenshot selection overlay with floating action toolbar."""

from __future__ import annotations

from enum import Enum, auto
import math

from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QBoxLayout,
    QGridLayout,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.capture import ScreenSnapshot
from app.config import DEFAULT_UI_THEME
from app.ocr_service import InlineTextDocument, extract_inline_text_boxes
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


def _rgba(hex_color: str, alpha: int) -> str:
    color = QColor(hex_color)
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {alpha})"


class _DragMode(Enum):
    NONE = auto()
    CREATE = auto()
    MOVE = auto()
    DRAW = auto()
    TEXT_SELECT = auto()
    RESIZE_TL = auto()
    RESIZE_T = auto()
    RESIZE_TR = auto()
    RESIZE_R = auto()
    RESIZE_BR = auto()
    RESIZE_B = auto()
    RESIZE_BL = auto()
    RESIZE_L = auto()


_LIVE_OCR_WORKERS: set[QThread] = set()


class _InlineTextWorker(QThread):
    """Background worker extracting word/char bounding boxes for inline overlay selection."""

    finished_ok = Signal(int, object)  # job_id, list[InlineLineBox]

    def __init__(self, job_id: int, image: Image.Image) -> None:
        super().__init__(None)
        self._job_id = job_id
        self._image = image

    def run(self) -> None:
        try:
            lines = extract_inline_text_boxes(self._image)
        except Exception:
            lines = []
        self.finished_ok.emit(self._job_id, lines)


class _TextSelectionPill(QFrame):
    """Floating mini action pill shown near inline selected text on the overlay."""

    copy_clicked = Signal()
    copy_close_clicked = Signal()
    clear_clicked = Signal()

    def __init__(self, parent: QWidget, *, theme_key: str = DEFAULT_UI_THEME) -> None:
        super().__init__(parent)
        self.setObjectName("ToolbarCard")
        self.setStyleSheet(build_stylesheet(theme_key))
        self.setCursor(Qt.CursorShape.ArrowCursor)

        row = QHBoxLayout(self)
        row.setContentsMargins(6, 5, 6, 5)
        row.setSpacing(5)

        self.copy_btn = QPushButton("📋 Copy chữ (Ctrl+C)")
        self.copy_btn.setObjectName("PrimaryBtn")
        self.copy_btn.setToolTip("Sao chép đoạn chữ đang chọn vào Clipboard (giữ nguyên ảnh chụp)")
        self.copy_btn.clicked.connect(self.copy_clicked.emit)

        self.copy_close_btn = QPushButton("✅ Copy & Đóng")
        self.copy_close_btn.setObjectName("CompactBtn")
        self.copy_close_btn.setToolTip("Sao chép đoạn chữ đang chọn và đóng màn hình chụp")
        self.copy_close_btn.clicked.connect(self.copy_close_clicked.emit)

        self.clear_btn = QPushButton("✕")
        self.clear_btn.setObjectName("DangerBtn")
        self.clear_btn.setFixedWidth(28)
        self.clear_btn.setToolTip("Bỏ chọn văn bản")
        self.clear_btn.clicked.connect(self.clear_clicked.emit)

        row.addWidget(self.copy_btn)
        row.addWidget(self.copy_close_btn)
        row.addWidget(self.clear_btn)
        self.adjustSize()


class _ActionToolbar(QFrame):
    """Floating action bar anchored near the selected screenshot region."""

    ocr_clicked = Signal()
    ocr_translate_clicked = Signal(str)
    rewrite_tests_clicked = Signal()
    google_ai_clicked = Signal(str)
    ai_submitted = Signal(str)
    copy_image_clicked = Signal()
    save_image_clicked = Signal()
    inline_text_toggled = Signal(bool)
    copy_all_inline_clicked = Signal()
    cancel_clicked = Signal()

    def __init__(
        self,
        parent: QWidget,
        *,
        theme_key: str = DEFAULT_UI_THEME,
        orientation: str = "vertical",
    ) -> None:
        super().__init__(parent)
        self._orientation = orientation if orientation in ("vertical", "horizontal") else "vertical"
        self.setObjectName("ToolbarCard")
        self.setProperty("toolbarOrientation", self._orientation)
        toolbar_styles = build_stylesheet(theme_key) + """
QFrame#ToolbarCard QPushButton { padding: 4px 8px; font-size: 11px; border-radius: 8px; }
QFrame#ToolbarCard QPushButton#DrawToolBtn { padding: 2px; font-size: 12px; }
QFrame#ToolbarCard QPushButton#DrawSizeBtn { padding: 2px 4px; font-size: 10px; }
QFrame#ToolbarCard QLabel#MutedLabel { font-size: 10px; }
"""
        if self._orientation == "vertical":
            palette = get_theme(theme_key)
            edge_alpha = 142 if palette.is_dark else 76
            surface_alpha = 236 if palette.is_dark else 220
            surface_start = _rgba(palette.primary_grad[0], edge_alpha)
            surface_mid = _rgba(palette.card_bg, surface_alpha)
            surface_end = _rgba(palette.translate_grad[0], edge_alpha)
            border = _rgba(palette.focus_border, 190 if palette.is_dark else 160)
            muted = palette.text_muted
            button_top = _rgba(palette.btn_bg, 235)
            button_bottom = _rgba(palette.window_bg, 212)
            hover_top = _rgba(palette.btn_hover_bg, 246)
            accent, accent_hover = palette.primary_grad, palette.primary_hover_grad
            accent_text = palette.primary_text
            selected_border = palette.btn_checked_border
            danger_bg, danger_border, danger_text = palette.danger_bg, palette.danger_border, palette.danger_text
            divider = _rgba(palette.border, 116 if palette.is_dark else 142)
            shadow_alpha = 110 if palette.is_dark else 48
            header_tint = _rgba(palette.primary_grad[0], 185 if palette.is_dark else 98)
            toolbar_styles += f"""
QFrame#ToolbarCard {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {surface_start}, stop:0.22 {surface_mid}, stop:0.78 {surface_mid}, stop:1 {surface_end});
    border: 1.5px solid {border};
    border-radius: 18px;
}}
QFrame#ToolbarCard QFrame#Divider {{ background: {divider}; }}
QFrame#ToolbarCard QLabel#SectionTitle {{
    color: {palette.section_title_color};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.55px;
}}
QFrame#ToolbarCard QLabel#ToolbarHeading {{
    color: {palette.title_color};
    background: {header_tint};
    border: 1px solid {border};
    border-radius: 9px;
    padding: 5px 10px;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.7px;
}}
QFrame#ToolbarCard QLabel#MutedLabel {{ color: {muted}; font-size: 10px; }}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton {{
    text-align: left;
    padding: 3px 11px;
    min-height: 23px;
    font-size: 12px;
    border-radius: 10px;
    border: 1px solid {border};
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {button_top}, stop:1 {button_bottom});
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {hover_top}, stop:1 {button_top});
    border-color: {palette.focus_border};
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#PrimaryBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {accent[0]}, stop:1 {palette.translate_grad[0]});
    color: {accent_text};
    border-color: {palette.primary_border};
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#PrimaryBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {accent_hover[0]}, stop:1 {palette.translate_hover_grad[0]});
    border-color: {palette.focus_border};
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#AiBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {palette.ai_grad[0]}, stop:1 {palette.ai_grad[1]});
    border-color: {palette.ai_border};
    color: {palette.ai_text};
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#AiBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {palette.ai_hover_grad[0]}, stop:1 {palette.ai_hover_grad[1]});
    border-color: {palette.focus_border};
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#GoogleAiBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {palette.google_grad[0]}, stop:1 {palette.google_grad[1]});
    border-color: {palette.google_border};
    color: {palette.google_text};
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#GoogleAiBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {palette.google_hover_grad[0]}, stop:1 {palette.google_hover_grad[1]});
    border-color: {palette.focus_border};
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#RewriteBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {palette.rewrite_grad[0]}, stop:1 {palette.rewrite_grad[1]});
    border-color: {palette.rewrite_border};
    color: {palette.rewrite_text};
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#RewriteBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {palette.rewrite_hover_grad[0]}, stop:1 {palette.rewrite_hover_grad[1]});
    border-color: {palette.focus_border};
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#QuickTranslateBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {palette.quick_bg}, stop:1 {palette.card_bg});
    color: {palette.quick_text};
    border-color: {palette.quick_border};
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#QuickTranslateBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {palette.btn_hover_bg}, stop:1 {palette.quick_bg});
    border-color: {palette.focus_border};
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#DrawToolBtn,
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#DrawSizeBtn {{
    min-height: 0;
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#ColorSwatch {{
    min-height: 0;
    padding: 0;
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#DrawToolBtn:checked,
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#DrawSizeBtn:checked {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {palette.primary_grad[0]}, stop:1 {palette.primary_grad[1]});
    color: {palette.primary_text};
    border-color: {selected_border};
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#DangerBtn {{
    background: transparent;
    border-color: transparent;
    color: {muted};
}}
QFrame#ToolbarCard[toolbarOrientation="vertical"] QPushButton#DangerBtn:hover {{
    background: {danger_bg};
    border-color: {danger_border};
    color: {danger_text};
}}
"""
        self.setStyleSheet(
            toolbar_styles
        )
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 7)
        shadow.setColor(QColor(15, 23, 42, shadow_alpha if self._orientation == "vertical" else 38))
        self.setGraphicsEffect(shadow)
        self.setCursor(Qt.CursorShape.ArrowCursor)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(6)

        self._drag_offset: QPoint | None = None
        self._drag_handle = QLabel("⠿")
        self._drag_handle.setObjectName("MutedLabel")
        self._drag_handle.setCursor(Qt.CursorShape.SizeAllCursor)
        self._drag_handle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drag_handle.setFixedSize(24, 24)
        self._drag_handle.setToolTip("Giữ chuột trái và kéo để chuyển thanh công cụ đến vị trí khác")
        self._drag_handle.installEventFilter(self)
        header_row = QHBoxLayout()
        header_title = QLabel("✨ THAO TÁC")
        header_title.setObjectName("ToolbarHeading")
        header_row.addWidget(header_title)
        header_row.addStretch(1)
        header_row.addWidget(self._drag_handle)
        root.addLayout(header_row)

        btn_grid = QGridLayout()
        btn_grid.setContentsMargins(0, 0, 0, 0)
        btn_grid.setSpacing(4)

        self.ocr_btn = QPushButton("📝 Nhận diện chữ")
        self.ocr_btn.setObjectName("PrimaryBtn")
        self.ocr_btn.setToolTip("Trích xuất văn bản từ vùng ảnh đã chọn (OCR)")
        self.ocr_btn.clicked.connect(self.ocr_clicked.emit)

        self.rewrite_tests_btn = QPushButton("⚡ Viết test")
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

        self.copy_img_btn = QPushButton("📋 Sao chép ảnh")
        self.copy_img_btn.setToolTip("Sao chép vùng ảnh đã chọn (kèm nét vẽ) vào Clipboard (Ctrl+C)")
        self.copy_img_btn.clicked.connect(self.copy_image_clicked.emit)

        self.save_img_btn = QPushButton("💾 Lưu ảnh")
        self.save_img_btn.setToolTip("Lưu vùng ảnh đã chọn (kèm nét vẽ) ra file ảnh (Ctrl+S)")
        self.save_img_btn.clicked.connect(self.save_image_clicked.emit)

        self.cancel_btn = QPushButton("✕ Hủy chụp")
        self.cancel_btn.setObjectName("DangerBtn")
        self.cancel_btn.setToolTip("Hủy (ESC)")
        self.cancel_btn.clicked.connect(self.cancel_clicked.emit)

        action_buttons = (
            self.ocr_btn,
            self.ai_toggle_btn,
            self.google_ai_btn,
            self.rewrite_tests_btn,
            self.copy_img_btn,
            self.save_img_btn,
        )
        if self._orientation == "vertical":
            for row, button in enumerate(action_buttons[:4]):
                btn_grid.addWidget(button, row, 0)
            utility_divider = QFrame()
            utility_divider.setObjectName("Divider")
            btn_grid.addWidget(utility_divider, 4, 0)
            for row, button in enumerate(action_buttons[4:], start=5):
                btn_grid.addWidget(button, row, 0)
        else:
            for index, button in enumerate((*action_buttons, self.cancel_btn)):
                btn_grid.addWidget(button, index // 4, index % 4)

        root.addLayout(btn_grid)

        more_layout = root

        top_divider = QFrame()
        top_divider.setObjectName("Divider")
        more_layout.addWidget(top_divider)

        # Compact Image -> Text -> Translate strip
        row_direction = (
            QBoxLayout.Direction.TopToBottom
            if self._orientation == "vertical"
            else QBoxLayout.Direction.LeftToRight
        )
        ocr_translate_row = QBoxLayout(row_direction)
        ocr_translate_row.setContentsMargins(0, 0, 0, 0)
        ocr_translate_row.setSpacing(6)
        ocr_translate_label = QLabel("🌐 OCR + DỊCH")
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
        if self._orientation == "horizontal":
            ocr_translate_row.addStretch(1)
        more_layout.addLayout(ocr_translate_row)

        inline_divider = QFrame()
        inline_divider.setObjectName("Divider")
        more_layout.addWidget(inline_divider)
        inline_header = QHBoxLayout()
        inline_title = QLabel("🔤 CHỌN CHỮ TRONG ẢNH")
        inline_title.setObjectName("SectionTitle")
        inline_header.addWidget(inline_title)
        inline_header.addStretch(1)
        more_layout.addLayout(inline_header)

        inline_direction = (
            QBoxLayout.Direction.TopToBottom
            if self._orientation == "vertical"
            else QBoxLayout.Direction.LeftToRight
        )
        inline_row = QBoxLayout(inline_direction)
        inline_row.setContentsMargins(0, 0, 0, 0)
        inline_row.setSpacing(5)

        self.inline_text_toggle_btn = QPushButton("🔤 Chọn chữ")
        self.inline_text_toggle_btn.setObjectName("ChipBtn")
        self.inline_text_toggle_btn.setCheckable(True)
        self.inline_text_toggle_btn.setChecked(False)
        self.inline_text_toggle_btn.setToolTip(
            "Nhấn để nhận diện và bôi đen văn bản ngay trên ảnh chụp (không mở cửa sổ mới)"
        )
        self.inline_text_toggle_btn.toggled.connect(self.inline_text_toggled.emit)

        self.copy_all_inline_btn = QPushButton("📋 Copy hết chữ")
        self.copy_all_inline_btn.setObjectName("CompactBtn")
        self.copy_all_inline_btn.setEnabled(False)
        self.copy_all_inline_btn.setToolTip("Sao chép toàn bộ chữ nhận diện được trong vùng ảnh (Ctrl+A chọn tất cả)")
        self.copy_all_inline_btn.clicked.connect(self.copy_all_inline_clicked.emit)

        self.inline_status_label = QLabel("Nhấn 'Chọn chữ' để bôi đen chữ ngay trên ảnh")
        self.inline_status_label.setObjectName("MutedLabel")
        if self._orientation == "vertical":
            self.inline_status_label.setText("Chọn chữ để sao chép")
            self.inline_status_label.setWordWrap(True)
            self.inline_status_label.setMaximumWidth(112)

        inline_row.addWidget(self.inline_text_toggle_btn)
        inline_row.addWidget(self.copy_all_inline_btn)
        inline_row.addWidget(self.inline_status_label, 0 if self._orientation == "vertical" else 1)
        more_layout.addLayout(inline_row)

        draw_divider = QFrame()
        draw_divider.setObjectName("Divider")
        more_layout.addWidget(draw_divider)

        # Compact drawing & annotation toolbar
        draw_header = QHBoxLayout()
        draw_title = QLabel("🎨 CHÚ THÍCH ẢNH")
        draw_title.setObjectName("SectionTitle")
        draw_header.addWidget(draw_title)
        draw_header.addStretch(1)
        more_layout.addLayout(draw_header)

        self.draw_toolbar = DrawingToolbar(
            self,
            include_select=True,
            theme_key=theme_key,
            orientation=self._orientation,
        )
        more_layout.addWidget(self.draw_toolbar)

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
        if self._orientation == "vertical":
            cancel_divider = QFrame()
            cancel_divider.setObjectName("Divider")
            root.addWidget(cancel_divider)
            root.addWidget(self.cancel_btn)
        self.adjustSize()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        """Allow users to drag the toolbar from its dedicated handle."""
        if watched is self._drag_handle:
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._drag_offset = event.globalPosition().toPoint() - self.mapToGlobal(QPoint(0, 0))
                return True
            if event.type() == QEvent.Type.MouseMove and self._drag_offset is not None:
                parent = self.parentWidget()
                if parent is not None:
                    desired = parent.mapFromGlobal(event.globalPosition().toPoint() - self._drag_offset)
                    x = max(0, min(desired.x(), parent.width() - self.width()))
                    y = max(0, min(desired.y(), parent.height() - self.height()))
                    self.move(x, y)
                return True
            if event.type() == QEvent.Type.MouseButtonRelease and self._drag_offset is not None:
                self._drag_offset = None
                return True
        return super().eventFilter(watched, event)

    def reset(self) -> None:
        """Collapse the inline AI bar, clear prompt text, and reset drawing tools."""
        self.prompt_input.clear()
        self.ai_panel.hide()
        self.draw_toolbar.reset()
        self.inline_text_toggle_btn.blockSignals(True)
        self.inline_text_toggle_btn.setChecked(False)
        self.inline_text_toggle_btn.blockSignals(False)
        self.update_inline_text_state(active=False, scanning=False, word_count=0)
        self.adjustSize()

    def update_inline_text_state(self, *, active: bool = True, scanning: bool, word_count: int) -> None:
        """Update inline text status badge and Copy All button."""
        if scanning:
            self.inline_text_toggle_btn.setText("⏳ Đang quét chữ…")
            self.copy_all_inline_btn.setEnabled(False)
            self.inline_status_label.setText(
                "Đang nhận diện…" if self._orientation == "vertical" else "Đang nhận diện văn bản trên ảnh..."
            )
        elif not active:
            self.inline_text_toggle_btn.setText("🔤 Chọn chữ")
            self.copy_all_inline_btn.setEnabled(False)
            self.inline_status_label.setText(
                "Chọn chữ để sao chép"
                if self._orientation == "vertical"
                else "Nhấn 'Chọn chữ' để bôi đen chữ ngay trên ảnh"
            )
        elif word_count > 0:
            self.inline_text_toggle_btn.setText(f"🔤 Chọn chữ ({word_count})")
            self.copy_all_inline_btn.setEnabled(True)
            self.inline_status_label.setText(
                "Kéo chọn • Ctrl+C" if self._orientation == "vertical" else "Kéo bôi đen trực tiếp trên chữ để Copy (Ctrl+C)"
            )
        else:
            self.inline_text_toggle_btn.setText("🔤 Chọn chữ (0)")
            self.copy_all_inline_btn.setEnabled(False)
            self.inline_status_label.setText(
                "Không thấy chữ" if self._orientation == "vertical" else "Không phát hiện chữ trong vùng này"
            )

    def _toggle_ai_bar(self) -> None:
        visible = not self.ai_panel.isVisible()
        self.ai_panel.setVisible(visible)
        self.adjustSize()
        overlay = self.parentWidget()
        if overlay is not None:
            overlay.reposition_toolbar()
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
    ocr_translate_requested = Signal(object, str)  # PIL.Image, translation mode
    rewrite_tests_requested = Signal(object)  # PIL.Image
    google_ai_requested = Signal(object, str) # PIL.Image, optional prompt
    ai_requested = Signal(object, str)        # PIL.Image, prompt
    copy_image_requested = Signal(object)     # PIL.Image
    save_image_requested = Signal(object)     # PIL.Image
    cancelled = Signal()

    def __init__(
        self,
        snapshot: ScreenSnapshot,
        *,
        theme_key: str = DEFAULT_UI_THEME,
        toolbar_orientation: str = "vertical",
    ) -> None:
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

        self._inline_text_enabled = False
        self._inline_doc = InlineTextDocument()
        self._inline_scanned_selection = QRect()
        self._ocr_job_id = 0
        self._ocr_scanning = False
        self._text_sel_anchor: int | None = None
        self._text_sel_focus: int | None = None
        self._hovered_word_idx: int | None = None
        self._inline_toast_text = ""
        self._inline_toast_timer = QTimer(self)
        self._inline_toast_timer.setSingleShot(True)
        self._inline_toast_timer.timeout.connect(self._clear_inline_toast)

        self._text_pill = _TextSelectionPill(self, theme_key=self._theme.key)
        self._text_pill.hide()
        self._text_pill.copy_clicked.connect(self._copy_selected_inline_text)
        self._text_pill.copy_close_clicked.connect(self._copy_selected_inline_text_and_close)
        self._text_pill.clear_clicked.connect(self._clear_inline_text_selection)

        self._toolbar = _ActionToolbar(
            self,
            theme_key=self._theme.key,
            orientation=toolbar_orientation,
        )
        self._toolbar.hide()
        self._toolbar.ocr_clicked.connect(self._on_ocr)
        self._toolbar.ocr_translate_clicked.connect(self._on_ocr_translate)
        self._toolbar.rewrite_tests_clicked.connect(self._on_rewrite_tests)
        self._toolbar.google_ai_clicked.connect(self._on_google_ai)
        self._toolbar.ai_submitted.connect(self._on_ai)
        self._toolbar.copy_image_clicked.connect(self._on_copy_image)
        self._toolbar.save_image_clicked.connect(self._on_save_image)
        self._toolbar.inline_text_toggled.connect(self._on_inline_text_toggled)
        self._toolbar.copy_all_inline_clicked.connect(self._copy_all_inline_text)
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

            # Render inline recognized text overlays & active text selection
            if (
                self._inline_text_enabled
                and self._toolbar.draw_toolbar.current_tool() == DrawTool.SELECT
                and not self._inline_doc.is_empty()
            ):
                self._paint_inline_text_overlay(painter)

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

        if self._inline_toast_text:
            self._paint_top_hint(painter, self._inline_toast_text)

    def _paint_inline_text_overlay(self, painter: QPainter) -> None:
        """Paint subtle word indicators, hover highlight, and active text selection rects."""
        painter.save()
        painter.setClipRect(self._selection)

        accent = QColor(self._theme.overlay_border)
        base_fill = QColor(accent.red(), accent.green(), accent.blue(), 22)
        hover_fill = QColor(accent.red(), accent.green(), accent.blue(), 56)
        underline_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 135), 1.3)
        hover_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 210), 1.5)

        for idx, wrect in enumerate(self._inline_doc.word_rects):
            padded = wrect.adjusted(-1.5, -1.0, 1.5, 1.0)
            if idx == self._hovered_word_idx:
                painter.setPen(hover_pen)
                painter.setBrush(hover_fill)
                painter.drawRoundedRect(padded, 3.0, 3.0)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(base_fill)
                painter.drawRoundedRect(padded, 3.0, 3.0)
                painter.setPen(underline_pen)
                y_line = padded.bottom()
                painter.drawLine(QPointF(padded.left(), y_line), QPointF(padded.right(), y_line))

        if self._has_selected_text():
            assert self._text_sel_anchor is not None and self._text_sel_focus is not None
            sel_rects = self._inline_doc.selection_rects(self._text_sel_anchor, self._text_sel_focus)
            sel_fill = QColor(59, 130, 246, 110)
            sel_border = QPen(QColor(37, 99, 235, 220), 1.2)
            painter.setPen(sel_border)
            painter.setBrush(sel_fill)
            for rect in sel_rects:
                painter.drawRoundedRect(rect, 3.0, 3.0)

        painter.restore()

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
                self._text_pill.hide()
                return

            if tool == DrawTool.SELECT:
                if (
                    self._inline_text_enabled
                    and not self._inline_doc.is_empty()
                    and not (event.modifiers() & Qt.KeyboardModifier.AltModifier)
                ):
                    hit_char = self._inline_doc.hit_test_char(pos_f, padding=6.0)
                    if hit_char is not None:
                        self._drag_mode = _DragMode.TEXT_SELECT
                        self._text_sel_anchor = hit_char
                        self._text_sel_focus = hit_char
                        self._text_pill.hide()
                        self.update()
                        return

                if self._selection.contains(pos):
                    self._clear_inline_text_selection()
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
        self._clear_inline_text_doc()
        self._annotations.reset()
        self._sync_draw_history()
        self._toolbar.reset()
        self._toolbar.hide()
        self._drag_mode = _DragMode.CREATE
        self._drag_origin = pos
        self._selection = QRect(pos, QSize(0, 0))
        self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if (
            self._has_valid_selection()
            and self._toolbar.draw_toolbar.current_tool() == DrawTool.SELECT
            and self._inline_text_enabled
            and not self._inline_doc.is_empty()
        ):
            hit_char = self._inline_doc.hit_test_char(event.position(), padding=6.0)
            if hit_char is not None:
                start_c, end_c = self._inline_doc.word_bounds_at(hit_char)
                self._drag_mode = _DragMode.NONE
                self._text_sel_anchor = start_c
                self._text_sel_focus = end_c
                self._reposition_text_pill()
                self._text_pill.show()
                self._text_pill.raise_()
                self.update()
                return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position().toPoint()
        pos_f = event.position()

        if self._drag_mode == _DragMode.NONE:
            if (
                self._has_valid_selection()
                and self._toolbar.draw_toolbar.current_tool() == DrawTool.SELECT
                and self._inline_text_enabled
                and not self._inline_doc.is_empty()
                and self._hit_test_handles(pos) == _DragMode.NONE
            ):
                new_hover = self._inline_doc.hit_test_word(pos_f, padding=5.0)
            else:
                new_hover = None
            if new_hover != self._hovered_word_idx:
                self._hovered_word_idx = new_hover
                self.update()

            self._update_hover_cursor(pos)
            if self._has_valid_selection() and self._toolbar.draw_toolbar.current_tool() == DrawTool.EYEDROPPER:
                self._hover_pos = pos
                self._copied_color_note = ""
                self.update()
            return

        if self._drag_mode == _DragMode.TEXT_SELECT:
            focus_idx = self._inline_doc.nearest_char_index(pos_f)
            if focus_idx is not None and focus_idx != self._text_sel_focus:
                self._text_sel_focus = focus_idx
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

        if self._drag_mode == _DragMode.TEXT_SELECT:
            self._drag_mode = _DragMode.NONE
            if self._has_selected_text():
                self._reposition_text_pill()
                self._text_pill.show()
                self._text_pill.raise_()
            else:
                self._clear_inline_text_selection()
            self.update()
            return

        self._drag_mode = _DragMode.NONE
        if self._has_valid_selection():
            self.reposition_toolbar()
            self._toolbar.show()
            self._toolbar.raise_()
            if self._inline_text_enabled:
                self._start_inline_text_scan()
        else:
            self._clear_inline_text_doc()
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
            if event.key() == Qt.Key.Key_A and self._has_valid_selection():
                if self._inline_text_enabled and not self._inline_doc.is_empty():
                    self._select_all_inline_text()
                    return
            if event.key() == Qt.Key.Key_C and self._has_valid_selection():
                if self._has_selected_text():
                    self._copy_selected_inline_text()
                    return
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
        if _tool != DrawTool.SELECT:
            self._hovered_word_idx = None
            self._text_pill.hide()
        elif self._inline_text_enabled and self._has_selected_text():
            self._reposition_text_pill()
            self._text_pill.show()
            self._text_pill.raise_()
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
                if (
                    self._inline_text_enabled
                    and not self._inline_doc.is_empty()
                    and self._inline_doc.hit_test_word(QPointF(pos), padding=5.0) is not None
                ):
                    self.setCursor(Qt.CursorShape.IBeamCursor)
                else:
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
        """Place the toolbar beside the selection while avoiding its image area."""
        if not self._has_valid_selection():
            return
        self._toolbar.adjustSize()
        tb_w = self._toolbar.width()
        tb_h = self._toolbar.height()
        margin = 10
        sel = self._selection
        centered_x = sel.center().x() - tb_w // 2
        centered_y = sel.center().y() - tb_h // 2
        candidates = (
            QRect(centered_x, sel.bottom() + margin, tb_w, tb_h),  # below
            QRect(centered_x, sel.top() - tb_h - margin, tb_w, tb_h),  # above
            QRect(sel.right() + margin, centered_y, tb_w, tb_h),  # right
            QRect(sel.left() - tb_w - margin, centered_y, tb_w, tb_h),  # left
        )
        bounds = QRect(margin, margin, max(0, self.width() - 2 * margin), max(0, self.height() - 2 * margin))

        for candidate in candidates:
            if bounds.contains(candidate) and not candidate.adjusted(-margin, -margin, margin, margin).intersects(sel):
                self._toolbar.move(candidate.topLeft())
                return

        # If the selection and toolbar nearly fill the screen, use the in-bounds
        # position with the least overlap instead of always covering its bottom.
        clamped = []
        for candidate in candidates:
            x = max(margin, min(candidate.x(), self.width() - tb_w - margin))
            y = max(margin, min(candidate.y(), self.height() - tb_h - margin))
            rect = QRect(x, y, tb_w, tb_h)
            overlap = rect.adjusted(-margin, -margin, margin, margin).intersected(sel)
            clamped.append((max(0, overlap.width()) * max(0, overlap.height()), rect))
        _area, best = min(clamped, key=lambda item: item[0])
        self._toolbar.move(best.topLeft())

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

    # ------------------------------------------------------------------
    # Inline text selection helpers
    # ------------------------------------------------------------------
    def _has_selected_text(self) -> bool:
        return (
            self._inline_text_enabled
            and not self._inline_doc.is_empty()
            and self._text_sel_anchor is not None
            and self._text_sel_focus is not None
        )

    def selected_inline_text(self) -> str:
        """Return the currently highlighted inline text string (or empty string)."""
        if not self._has_selected_text():
            return ""
        assert self._text_sel_anchor is not None and self._text_sel_focus is not None
        return self._inline_doc.extract_range(self._text_sel_anchor, self._text_sel_focus)

    def set_inline_text_lines(self, lines: list, image_size: tuple[int, int]) -> None:
        """Apply recognized pixel-space OCR lines onto the current selection."""
        if not self._has_valid_selection():
            return
        self._ocr_scanning = False
        self._inline_doc = InlineTextDocument.from_pixel_lines(lines, image_size, self._selection)
        self._inline_scanned_selection = QRect(self._selection)
        self._text_sel_anchor = None
        self._text_sel_focus = None
        self._hovered_word_idx = None
        self._text_pill.hide()
        self._toolbar.update_inline_text_state(
            active=self._inline_text_enabled,
            scanning=False,
            word_count=self._inline_doc.word_count(),
        )
        self.reposition_toolbar()
        self._update_hover_cursor(self.mapFromGlobal(self.cursor().pos()))
        self.update()

    def _clear_inline_text_selection(self) -> None:
        self._text_sel_anchor = None
        self._text_sel_focus = None
        self._text_pill.hide()
        self.update()

    def _clear_inline_text_doc(self) -> None:
        self._ocr_job_id += 1
        self._ocr_scanning = False
        self._inline_doc = InlineTextDocument()
        self._inline_scanned_selection = QRect()
        self._text_sel_anchor = None
        self._text_sel_focus = None
        self._hovered_word_idx = None
        self._text_pill.hide()

    def _start_inline_text_scan(self) -> None:
        if not self._has_valid_selection():
            return
        self._ocr_job_id += 1
        job_id = self._ocr_job_id
        self._ocr_scanning = True
        self._inline_doc = InlineTextDocument()
        self._inline_scanned_selection = QRect()
        self._text_sel_anchor = None
        self._text_sel_focus = None
        self._hovered_word_idx = None
        self._text_pill.hide()
        self._toolbar.update_inline_text_state(active=True, scanning=True, word_count=0)

        try:
            cropped = self._snapshot.crop_logical_rect(self._selection, self.width(), self.height())
        except ValueError:
            self._ocr_scanning = False
            self._toolbar.update_inline_text_state(active=True, scanning=False, word_count=0)
            return

        worker = _InlineTextWorker(job_id, cropped)
        _LIVE_OCR_WORKERS.add(worker)
        worker.finished_ok.connect(
            lambda jid, lines, sz=cropped.size: self._on_inline_ocr_finished(jid, lines, sz)
        )
        worker.finished.connect(lambda w=worker: self._cleanup_inline_worker(w))
        worker.start()

    @staticmethod
    def _cleanup_inline_worker(worker: QThread) -> None:
        _LIVE_OCR_WORKERS.discard(worker)
        worker.deleteLater()

    def _on_inline_ocr_finished(self, job_id: int, lines: list, image_size: tuple[int, int]) -> None:
        if job_id != self._ocr_job_id:
            return
        self.set_inline_text_lines(lines, image_size)

    def _on_inline_text_toggled(self, enabled: bool) -> None:
        self._inline_text_enabled = enabled
        if not enabled:
            self._ocr_job_id += 1
            self._ocr_scanning = False
            self._hovered_word_idx = None
            self._text_pill.hide()
            self._toolbar.update_inline_text_state(active=False, scanning=False, word_count=0)
            self.reposition_toolbar()
        else:
            if self._toolbar.draw_toolbar.current_tool() != DrawTool.SELECT:
                self._toolbar.draw_toolbar.set_tool(DrawTool.SELECT)
            if self._has_valid_selection() and self._inline_scanned_selection != self._selection:
                self._start_inline_text_scan()
            else:
                self._toolbar.update_inline_text_state(
                    active=True,
                    scanning=self._ocr_scanning,
                    word_count=self._inline_doc.word_count(),
                )
                self.reposition_toolbar()
                if self._has_selected_text():
                    self._reposition_text_pill()
                    self._text_pill.show()
                    self._text_pill.raise_()
        self._update_hover_cursor(self.mapFromGlobal(self.cursor().pos()))
        self.update()

    def _select_all_inline_text(self) -> None:
        if self._inline_doc.is_empty():
            return
        self._toolbar.draw_toolbar.set_tool(DrawTool.SELECT)
        self._inline_text_enabled = True
        self._toolbar.inline_text_toggle_btn.setChecked(True)
        self._text_sel_anchor = 0
        self._text_sel_focus = self._inline_doc.char_count() - 1
        self._reposition_text_pill()
        self._text_pill.show()
        self._text_pill.raise_()
        self.update()

    def _copy_selected_inline_text(self) -> None:
        text = self.selected_inline_text()
        if not text:
            return
        QGuiApplication.clipboard().setText(text)
        self._show_inline_toast(f"✓ Đã copy {len(text)} ký tự vào Clipboard")

    def _copy_selected_inline_text_and_close(self) -> None:
        text = self.selected_inline_text()
        if not text:
            return
        QGuiApplication.clipboard().setText(text)
        self._cancel()

    def _copy_all_inline_text(self) -> None:
        text = self._inline_doc.full_text()
        if not text:
            return
        QGuiApplication.clipboard().setText(text)
        self._select_all_inline_text()
        self._show_inline_toast(f"✓ Đã copy toàn bộ {len(text)} ký tự vào Clipboard")

    def _show_inline_toast(self, message: str) -> None:
        self._inline_toast_text = message
        self._inline_toast_timer.start(2200)
        self.update()

    def _clear_inline_toast(self) -> None:
        self._inline_toast_text = ""
        self.update()

    def _reposition_text_pill(self) -> None:
        if not self._has_selected_text():
            return
        assert self._text_sel_anchor is not None and self._text_sel_focus is not None
        rects = self._inline_doc.selection_rects(self._text_sel_anchor, self._text_sel_focus)
        if not rects:
            return
        union = QRectF(rects[0])
        for r in rects[1:]:
            union = union.united(r)

        self._text_pill.adjustSize()
        pw = self._text_pill.width()
        ph = self._text_pill.height()
        margin = 8

        px = round(max(margin, min(union.left(), self.width() - pw - margin)))
        py_above = round(union.top() - ph - margin)
        py_below = round(union.bottom() + margin)

        tb_rect = self._toolbar.geometry() if self._toolbar.isVisible() else QRect()
        if py_above >= margin and not QRect(px, py_above, pw, ph).intersects(tb_rect):
            py = py_above
        elif py_below + ph <= self.height() - margin and not QRect(px, py_below, pw, ph).intersects(tb_rect):
            py = py_below
        else:
            py = max(margin, min(self._selection.top() - ph - margin, self.height() - ph - margin))
            if QRect(px, py, pw, ph).intersects(tb_rect):
                py = max(margin, tb_rect.top() - ph - 6)

        self._text_pill.move(px, py)

    def _cancel(self) -> None:
        self._ocr_job_id += 1
        self._commit_text_input(cancel=True)
        self.hide()
        self.cancelled.emit()
        self.deleteLater()
