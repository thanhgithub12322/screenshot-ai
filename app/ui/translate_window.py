"""Text translation widget and standalone floating window (EN->VI, VI->EN, Auto->VI)."""

from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.gemini_client import friendly_ai_error
from app.translate_service import TRANSLATION_MODES, TranslationResult, translate_text
from app.ui.styles import apply_surface_depth, build_stylesheet
from app.ui.window_utils import resize_window_clamped, set_window_pinned


def expand_window_to_fit_text(
    window: QWidget | None,
    text_widget: QWidget,
    *,
    extra_padding: int = 16,
    min_height: int = 480,
    max_width_cap: int = 1360,
) -> None:
    """Grow host window width/height within screen bounds so result text fits with minimal scrolling."""
    if window is None:
        return
    viewport = text_widget.viewport()
    viewport_w = viewport.width()
    viewport_h = viewport.height()
    if viewport_w <= 0 or viewport_h <= 0:
        return

    screen_obj = window.screen() or QGuiApplication.primaryScreen()
    if screen_obj is None:
        return
    screen = screen_obj.availableGeometry()

    doc = text_widget.document()
    doc.setTextWidth(float(viewport_w))
    needed_h = math.ceil(doc.size().height()) + extra_padding
    extra_h = needed_h - viewport_h

    max_h = max(min_height, screen.height() - 24)
    max_w = max(window.width(), min(max_width_cap, screen.width() - 32))

    target_w = window.width()
    target_h = window.height()

    if target_h + extra_h > max_h and target_w < max_w:
        width_gain = min(max_w - target_w, 360)
        target_w += width_gain
        doc.setTextWidth(float(viewport_w + width_gain))
        needed_h = math.ceil(doc.size().height()) + extra_padding
        extra_h = needed_h - viewport_h

    if extra_h > 4:
        target_h = min(max_h, target_h + extra_h)

    if target_w > window.width() or target_h > window.height():
        window.resize(target_w, target_h)
        new_x = window.x()
        new_y = window.y()
        if new_x + target_w > screen.right() - 8:
            new_x = max(screen.left() + 8, screen.right() - target_w - 8)
        if new_y + target_h > screen.bottom() - 8:
            new_y = max(screen.top() + 8, screen.bottom() - target_h - 8)
        if new_x != window.x() or new_y != window.y():
            window.move(new_x, new_y)


class _TranslateWorker(QThread):
    """Background worker thread for text translation."""

    finished_ok = Signal(object)  # TranslationResult
    failed = Signal(str)

    def __init__(
        self,
        text: str,
        mode: str,
        api_key: str,
        model: str,
        engine: str,
    ) -> None:
        super().__init__()
        self._text = text
        self._mode = mode
        self._api_key = api_key
        self._model = model
        self._engine = engine

    def run(self) -> None:
        try:
            result = translate_text(
                self._text,
                mode=self._mode,
                api_key=self._api_key,
                model=self._model,
                engine=self._engine,
            )
            self.finished_ok.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(friendly_ai_error(exc))


class TranslatorWidget(QWidget):
    """Reusable widget for EN->VI, VI->EN, and Auto->VI text translation."""

    def __init__(
        self,
        config: AppConfig,
        *,
        ocr_text_provider: Callable[[], str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._ocr_text_provider = ocr_text_provider
        self._worker: _TranslateWorker | None = None
        self._mode = "en_vi"
        self._mode_buttons: dict[str, QPushButton] = {}
        self._build_ui()
        self.set_mode("en_vi")

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # Mode & engine selector card
        mode_card = QFrame()
        mode_card.setObjectName("SectionCard")
        mode_row = QHBoxLayout(mode_card)
        mode_row.setContentsMargins(8, 4, 8, 4)
        mode_row.setSpacing(5)
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)

        for mode_key, spec in TRANSLATION_MODES.items():
            btn = QPushButton(spec["short_label"])
            btn.setObjectName("ModeBtn")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _checked=False, k=mode_key: self.set_mode(k))
            self._mode_group.addButton(btn)
            self._mode_buttons[mode_key] = btn
            mode_row.addWidget(btn)

        self.mode_en_vi_btn = self._mode_buttons["en_vi"]
        self.mode_vi_en_btn = self._mode_buttons["vi_en"]
        self.mode_auto_vi_btn = self._mode_buttons["auto_vi"]

        mode_row.addStretch(1)

        self.engine_combo = QComboBox()
        self.engine_combo.addItem("⚙️ Tự động", "auto")
        self.engine_combo.addItem("✨ Gemini AI", "gemini")
        self.engine_combo.addItem("🌐 Google Dịch", "google_free")
        self.engine_combo.setToolTip("Tự động dùng Gemini nếu có API Key, không thì dùng Google Dịch miễn phí")
        mode_row.addWidget(self.engine_combo)
        layout.addWidget(mode_card)

        # Resizable split between source input and translated output (50:50 by default)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(5)

        self.source_panel = QWidget()
        self.source_panel.setMinimumWidth(220)
        source_layout = QVBoxLayout(self.source_panel)
        source_layout.setContentsMargins(0, 0, 3, 0)
        source_layout.setSpacing(4)

        # Source title + char count row
        src_title_row = QHBoxLayout()
        src_title_row.setSpacing(4)
        self.source_title_label = QLabel("Văn bản gốc:")
        self.source_title_label.setObjectName("SectionTitle")
        src_title_row.addWidget(self.source_title_label)
        src_title_row.addStretch(1)

        self.char_count_label = QLabel("0 ký tự")
        self.char_count_label.setObjectName("BadgeLabel")
        src_title_row.addWidget(self.char_count_label)
        source_layout.addLayout(src_title_row)

        # Source quick action row
        src_header = QHBoxLayout()
        src_header.setSpacing(4)

        if self._ocr_text_provider is not None:
            self.import_ocr_btn = QPushButton("📥 OCR")
            self.import_ocr_btn.setObjectName("ChipBtn")
            self.import_ocr_btn.setToolTip("Đưa văn bản từ tab OCR vào ô nhập để dịch")
            self.import_ocr_btn.clicked.connect(self._import_from_ocr)
            src_header.addWidget(self.import_ocr_btn)
        else:
            self.import_ocr_btn = None

        self.paste_btn = QPushButton("📋 Dán")
        self.paste_btn.setObjectName("ChipBtn")
        self.paste_btn.clicked.connect(self._paste_source)

        self.swap_btn = QPushButton("⇄ Đảo")
        self.swap_btn.setObjectName("ChipBtn")
        self.swap_btn.setToolTip("Đổi chiều Anh → Việt / Việt → Anh và đưa bản dịch lên ô nhập")
        self.swap_btn.clicked.connect(self._swap_en_vi)

        self.clear_btn = QPushButton("🗑 Xóa")
        self.clear_btn.setObjectName("ChipBtn")
        self.clear_btn.clicked.connect(self._clear_all)

        src_header.addWidget(self.paste_btn)
        src_header.addWidget(self.swap_btn)
        src_header.addWidget(self.clear_btn)
        src_header.addStretch(1)
        source_layout.addLayout(src_header)

        self.source_edit = QPlainTextEdit()
        self.source_edit.setMinimumHeight(140)
        self.source_edit.textChanged.connect(self._update_char_count)
        self.source_edit.installEventFilter(self)
        source_layout.addWidget(self.source_edit, 1)

        self.splitter.addWidget(self.source_panel)

        self.target_panel = QWidget()
        self.target_panel.setMinimumWidth(220)
        target_layout = QVBoxLayout(self.target_panel)
        target_layout.setContentsMargins(3, 0, 0, 0)
        target_layout.setSpacing(4)

        # Result header row
        target_header = QHBoxLayout()
        target_header.setSpacing(6)
        target_title = QLabel("Bản dịch:")
        target_title.setObjectName("SectionTitle")
        target_header.addWidget(target_title)

        self.detected_lang_badge = QLabel("")
        self.detected_lang_badge.setObjectName("InfoBadge")
        self.detected_lang_badge.hide()

        self.engine_badge = QLabel("—")
        self.engine_badge.setObjectName("BadgeLabel")

        self.focus_result_btn = QPushButton("⤢ Chỉ xem bản dịch")
        self.focus_result_btn.setObjectName("ChipBtn")
        self.focus_result_btn.setCheckable(True)
        self.focus_result_btn.setToolTip("Ẩn văn bản gốc để mở rộng toàn bộ khung đọc kết quả dịch")
        self.focus_result_btn.toggled.connect(self._toggle_focus_result)

        target_header.addWidget(self.detected_lang_badge)
        target_header.addWidget(self.engine_badge)
        target_header.addStretch(1)
        target_header.addWidget(self.focus_result_btn)
        target_layout.addLayout(target_header)

        # Output box
        self.target_edit = QPlainTextEdit()
        self.target_edit.setReadOnly(True)
        self.target_edit.setMinimumHeight(140)
        self.target_edit.setPlaceholderText("Kết quả dịch sẽ hiển thị đầy đủ tại đây...")
        target_layout.addWidget(self.target_edit, 1)

        self.splitter.addWidget(self.target_panel)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([480, 480])
        layout.addWidget(self.splitter, 1)

        # Footer action bar
        footer_row = QHBoxLayout()
        footer_row.setSpacing(6)
        self.status_label = QLabel("Nhập văn bản rồi nhấn Dịch ngay (Ctrl+Enter)")
        self.status_label.setObjectName("MutedLabel")
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        self.layout_toggle_btn = QPushButton("⬍ Trên / Dưới")
        self.layout_toggle_btn.setObjectName("ChipBtn")
        self.layout_toggle_btn.setToolTip("Chuyển bố cục Song song (Trái/Phải) hoặc Xếp dọc (Trên/Dưới)")
        self.layout_toggle_btn.clicked.connect(self._toggle_layout_orientation)

        self.translate_now_btn = QPushButton("🌐 Dịch ngay (Ctrl+Enter)")
        self.translate_now_btn.setObjectName("TranslateBtn")
        self.translate_now_btn.setMinimumHeight(32)
        self.translate_now_btn.clicked.connect(self.translate_now)

        self.copy_result_btn = QPushButton("📋 Copy bản dịch")
        self.copy_result_btn.setObjectName("PrimaryBtn")
        self.copy_result_btn.setMinimumHeight(32)
        self.copy_result_btn.setEnabled(False)
        self.copy_result_btn.clicked.connect(self._copy_result)

        footer_row.addWidget(self.status_label, 1)
        footer_row.addWidget(self.layout_toggle_btn)
        footer_row.addWidget(self.translate_now_btn)
        footer_row.addWidget(self.copy_result_btn)
        layout.addLayout(footer_row)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if (
            obj is self.source_edit
            and event.type() == QEvent.Type.KeyPress
            and (event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        ):
            self.translate_now()
            return True
        return super().eventFilter(obj, event)

    def current_mode(self) -> str:
        """Return currently selected translation mode ('en_vi', 'vi_en', or 'auto_vi')."""
        return self._mode

    def set_mode(self, mode: str) -> None:
        """Select a translation mode and update placeholder/UI state."""
        if mode not in TRANSLATION_MODES:
            raise ValueError(f"Unsupported translation mode: {mode}")
        self._mode = mode
        btn = self._mode_buttons[mode]
        btn.setChecked(True)
        spec = TRANSLATION_MODES[mode]
        self.source_edit.setPlaceholderText(spec["placeholder"])
        self.source_title_label.setText(f"Chế độ {spec['label']}:")
        if mode != "auto_vi":
            self.detected_lang_badge.hide()

    def set_source_text(self, text: str) -> None:
        """Populate source input text and focus it."""
        self.source_edit.setPlainText(text)
        self.source_edit.setFocus()

    def clear_output(self) -> None:
        """Clear previous translation output and status badges."""
        self.target_edit.clear()
        self.detected_lang_badge.hide()
        self.engine_badge.setText("—")
        self.copy_result_btn.setEnabled(False)

    def update_config(self, config: AppConfig) -> None:
        """Apply updated app configuration."""
        self._config = config

    def translate_now(self) -> None:
        """Start asynchronous translation of the source input text."""
        if self._worker is not None and self._worker.isRunning():
            return
        text = self.source_edit.toPlainText().strip()
        if not text:
            self.status_label.setText("⚠️ Vui lòng nhập văn bản cần dịch.")
            self.source_edit.setFocus()
            return

        engine = self.engine_combo.currentData() or "auto"
        self.status_label.setText("⏳ Đang dịch văn bản...")
        self.detected_lang_badge.hide()
        self._set_busy(True)

        worker = _TranslateWorker(
            text=text,
            mode=self._mode,
            api_key=self._config.effective_api_key(),
            model=self._config.gemini_model,
            engine=engine,
        )
        worker.finished_ok.connect(self._on_translate_done)
        worker.failed.connect(self._on_translate_error)
        worker.finished.connect(lambda: self._set_busy(False))
        self._worker = worker
        worker.start()

    def cleanup(self) -> None:
        """Wait briefly for any running translation worker before closing."""
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(1500)

    def _on_translate_done(self, result: TranslationResult) -> None:
        self.target_edit.setPlainText(result.translated_text)
        self.target_edit.verticalScrollBar().setValue(0)
        self.copy_result_btn.setEnabled(bool(result.translated_text))
        self.engine_badge.setText(result.engine_label)
        if result.detected_language:
            self.detected_lang_badge.setText(f"Phát hiện: {result.detected_language}")
            self.detected_lang_badge.show()
        else:
            self.detected_lang_badge.hide()
        self.status_label.setText(f"✓ Hoàn tất ({TRANSLATION_MODES[result.mode]['label']})")
        QTimer.singleShot(0, self, self.fit_result_without_scroll)

    def fit_result_without_scroll(self) -> None:
        """Auto-expand the host window (within screen bounds) so translation text fits without scrolling."""
        if not self._config.result_auto_expand or not self.target_edit.toPlainText().strip():
            return
        host = self.window()
        host_w = host.width() if host is not None else 1360
        expand_window_to_fit_text(
            host,
            self.target_edit,
            extra_padding=16,
            min_height=360,
            max_width_cap=max(1360, host_w),
        )
        self.target_edit.verticalScrollBar().setValue(0)

    def _toggle_focus_result(self, checked: bool) -> None:
        self.source_panel.setVisible(not checked)
        self.layout_toggle_btn.setEnabled(not checked)
        self.focus_result_btn.setText("📖 Hiện văn bản gốc" if checked else "⤢ Chỉ xem bản dịch")
        QTimer.singleShot(0, self, self.fit_result_without_scroll)

    def _toggle_layout_orientation(self) -> None:
        if self.splitter.orientation() == Qt.Orientation.Horizontal:
            self.splitter.setOrientation(Qt.Orientation.Vertical)
            self.source_panel.layout().setContentsMargins(0, 0, 0, 3)
            self.target_panel.layout().setContentsMargins(0, 3, 0, 0)
            self.splitter.setStretchFactor(0, 1)
            self.splitter.setStretchFactor(1, 1)
            half_h = max(160, self.splitter.height() // 2)
            self.splitter.setSizes([half_h, half_h])
            self.layout_toggle_btn.setText("⬌ Song song")
        else:
            self.splitter.setOrientation(Qt.Orientation.Horizontal)
            self.source_panel.layout().setContentsMargins(0, 0, 3, 0)
            self.target_panel.layout().setContentsMargins(3, 0, 0, 0)
            self.splitter.setStretchFactor(0, 1)
            self.splitter.setStretchFactor(1, 1)
            half_w = max(240, self.splitter.width() // 2)
            self.splitter.setSizes([half_w, half_w])
            self.layout_toggle_btn.setText("⬍ Trên / Dưới")
        QTimer.singleShot(0, self, self.fit_result_without_scroll)

    def _on_translate_error(self, error_msg: str) -> None:
        self.detected_lang_badge.hide()
        self.engine_badge.setText("Lỗi")
        self.status_label.setText("⚠️ Không thể dịch văn bản")
        self.target_edit.setPlainText(error_msg)
        self.copy_result_btn.setEnabled(bool(error_msg))

    def _set_busy(self, busy: bool) -> None:
        self.translate_now_btn.setEnabled(not busy)
        self.engine_combo.setEnabled(not busy)

    def _update_char_count(self) -> None:
        count = len(self.source_edit.toPlainText())
        self.char_count_label.setText(f"{count} ký tự")

    def _paste_source(self) -> None:
        clip = QGuiApplication.clipboard().text()
        if clip:
            self.source_edit.setPlainText(clip)
            self.source_edit.setFocus()

    def _import_from_ocr(self) -> None:
        if self._ocr_text_provider is None:
            return
        text = self._ocr_text_provider().strip()
        if not text:
            self.status_label.setText("Tab OCR chưa có nội dung để lấy.")
            return
        self.source_edit.setPlainText(text)
        self.source_edit.setFocus()
        self.status_label.setText("✓ Đã lấy văn bản từ tab OCR")

    def _swap_en_vi(self) -> None:
        next_mode = "vi_en" if self._mode == "en_vi" else "en_vi"
        self.set_mode(next_mode)
        if self.focus_result_btn.isChecked():
            self.focus_result_btn.setChecked(False)
        translated = self.target_edit.toPlainText().strip()
        if translated:
            self.source_edit.setPlainText(translated)
            self.target_edit.clear()
            self.copy_result_btn.setEnabled(False)
            self.source_edit.setFocus()

    def _clear_all(self) -> None:
        if self.focus_result_btn.isChecked():
            self.focus_result_btn.setChecked(False)
        self.source_edit.clear()
        self.target_edit.clear()
        self.detected_lang_badge.hide()
        self.copy_result_btn.setEnabled(False)
        self.status_label.setText("Đã xóa nội dung.")
        self.source_edit.setFocus()

    def _copy_result(self) -> None:
        text = self.target_edit.toPlainText()
        if not text:
            return
        QGuiApplication.clipboard().setText(text)
        self.copy_result_btn.setText("✓ Đã Copy!")
        self.copy_result_btn.setObjectName("SuccessBtn")
        self.copy_result_btn.style().unpolish(self.copy_result_btn)
        self.copy_result_btn.style().polish(self.copy_result_btn)

        def _restore() -> None:
            self.copy_result_btn.setText("📋 Copy bản dịch")
            self.copy_result_btn.setObjectName("PrimaryBtn")
            self.copy_result_btn.style().unpolish(self.copy_result_btn)
            self.copy_result_btn.style().polish(self.copy_result_btn)

        QTimer.singleShot(1600, _restore)


class TranslateWindow(QWidget):
    """Standalone floating window for text translation."""

    open_settings_requested = Signal()
    capture_requested = Signal()

    def __init__(self, config: AppConfig) -> None:
        super().__init__(None)
        self.setObjectName("AppWindow")
        self._config = config
        self._pinned = False

        self.setWindowTitle("Dịch văn bản — Screenshot AI")
        self.apply_theme(self._config.ui_theme, result_font_size=self._config.effective_result_font_size())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowFlags(Qt.WindowType.Window)
        self.setMinimumSize(540, 360)
        init_w, init_h = self._config.effective_result_window_size()
        self.resize(init_w, init_h)

        self._build_ui()
        self._center_on_screen()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(9)

        header = QHBoxLayout()
        header.setSpacing(6)

        self.capture_btn = QPushButton("📷 Chụp màn hình")
        self.capture_btn.setObjectName("CompactBtn")
        self.capture_btn.clicked.connect(self.capture_requested.emit)

        self.maximize_btn = QPushButton("⤢ Phóng to")
        self.maximize_btn.setObjectName("CompactBtn")
        self.maximize_btn.setCheckable(True)
        self.maximize_btn.setToolTip("Phóng to / Thu nhỏ cửa sổ để xem nhiều nội dung nhất")
        self.maximize_btn.toggled.connect(self._toggle_maximize)

        self.pin_btn = QPushButton("📌 Ghim")
        self.pin_btn.setObjectName("CompactBtn")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(False)
        self.pin_btn.setToolTip("Ghim cửa sổ luôn nổi trên các ứng dụng khác")
        self.pin_btn.clicked.connect(self._toggle_pin)

        self.settings_btn = QPushButton("⚙️ Cài đặt")
        self.settings_btn.setObjectName("CompactBtn")
        self.settings_btn.clicked.connect(self.open_settings_requested.emit)

        header.addWidget(self.capture_btn)
        header.addStretch(1)
        header.addWidget(self.maximize_btn)
        header.addWidget(self.pin_btn)
        header.addWidget(self.settings_btn)
        root.addLayout(header)

        self.translator = TranslatorWidget(self._config, parent=self)
        root.addWidget(self.translator, 1)

    def apply_theme(self, theme_key: str, *, result_font_size: int | None = None) -> None:
        """Apply ``theme_key`` and result font size to the translator window."""
        font_px = result_font_size if result_font_size is not None else self._config.effective_result_font_size()
        self.setStyleSheet(build_stylesheet(theme_key, result_font_size=font_px))
        apply_surface_depth(self, theme_key)

    def update_config(self, config: AppConfig) -> None:
        """Apply updated configuration to the translator."""
        prev_size = self._config.effective_result_window_size()
        self._config = config
        self.translator.update_config(config)
        self.apply_theme(config.ui_theme, result_font_size=config.effective_result_font_size())
        new_size = config.effective_result_window_size()
        if new_size != prev_size and not self.isMaximized():
            resize_window_clamped(self, new_size[0], new_size[1], min_width=480, min_height=360, center=False)

    def _toggle_maximize(self, checked: bool) -> None:
        if checked:
            self.maximize_btn.setText("🗗 Thu nhỏ")
            self.showMaximized()
        else:
            self.maximize_btn.setText("⤢ Phóng to")
            self.showNormal()

    def _toggle_pin(self) -> None:
        self._pinned = self.pin_btn.isChecked()
        set_window_pinned(self, self._pinned)

    def _center_on_screen(self) -> None:
        resize_window_clamped(
            self,
            self.width(),
            self.height(),
            min_width=480,
            min_height=360,
            center=True,
        )

    def closeEvent(self, event) -> None:  # noqa: N802
        self.translator.cleanup()
        super().closeEvent(event)
