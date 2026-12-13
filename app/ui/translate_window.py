"""Text translation widget and standalone floating window (EN->VI, VI->EN, Auto->VI)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.gemini_client import friendly_ai_error
from app.translate_service import TRANSLATION_MODES, TranslationResult, translate_text
from app.ui.styles import APP_STYLESHEET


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
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Mode selector row
        mode_row = QHBoxLayout()
        mode_row.setSpacing(6)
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
        layout.addLayout(mode_row)

        # Source controls row
        src_header = QHBoxLayout()
        src_header.setSpacing(6)
        self.source_title_label = QLabel("Văn bản gốc:")
        self.source_title_label.setObjectName("MutedLabel")
        src_header.addWidget(self.source_title_label)

        self.char_count_label = QLabel("0 ký tự")
        self.char_count_label.setObjectName("MutedLabel")
        src_header.addWidget(self.char_count_label)
        src_header.addStretch(1)

        if self._ocr_text_provider is not None:
            self.import_ocr_btn = QPushButton("📥 Lấy từ OCR")
            self.import_ocr_btn.setObjectName("ChipBtn")
            self.import_ocr_btn.setToolTip("Đưa văn bản từ tab OCR vào ô nhập để dịch")
            self.import_ocr_btn.clicked.connect(self._import_from_ocr)
            src_header.addWidget(self.import_ocr_btn)
        else:
            self.import_ocr_btn = None

        self.paste_btn = QPushButton("📋 Dán")
        self.paste_btn.setObjectName("ChipBtn")
        self.paste_btn.clicked.connect(self._paste_source)

        self.swap_btn = QPushButton("⇄ Đảo Anh ↔ Việt")
        self.swap_btn.setObjectName("ChipBtn")
        self.swap_btn.setToolTip("Đổi chiều Anh → Việt / Việt → Anh và đưa bản dịch lên ô nhập")
        self.swap_btn.clicked.connect(self._swap_en_vi)

        self.clear_btn = QPushButton("🗑 Xóa")
        self.clear_btn.setObjectName("ChipBtn")
        self.clear_btn.clicked.connect(self._clear_all)

        src_header.addWidget(self.paste_btn)
        src_header.addWidget(self.swap_btn)
        src_header.addWidget(self.clear_btn)
        layout.addLayout(src_header)

        self.source_edit = QPlainTextEdit()
        self.source_edit.setMinimumHeight(110)
        self.source_edit.textChanged.connect(self._update_char_count)
        self.source_edit.installEventFilter(self)
        layout.addWidget(self.source_edit, 1)

        # Action / Status row
        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.status_label = QLabel("Chọn chế độ dịch, nhập văn bản rồi nhấn Dịch ngay (hoặc Ctrl+Enter)")
        self.status_label.setObjectName("MutedLabel")

        self.detected_lang_badge = QLabel("")
        self.detected_lang_badge.setObjectName("InfoBadge")
        self.detected_lang_badge.hide()

        self.engine_badge = QLabel("—")
        self.engine_badge.setObjectName("BadgeLabel")

        self.translate_now_btn = QPushButton("🌐 Dịch ngay (Ctrl+Enter)")
        self.translate_now_btn.setObjectName("TranslateBtn")
        self.translate_now_btn.setMinimumHeight(36)
        self.translate_now_btn.clicked.connect(self.translate_now)

        action_row.addWidget(self.status_label, 1)
        action_row.addWidget(self.detected_lang_badge)
        action_row.addWidget(self.engine_badge)
        action_row.addWidget(self.translate_now_btn)
        layout.addLayout(action_row)

        # Output box
        self.target_edit = QPlainTextEdit()
        self.target_edit.setReadOnly(True)
        self.target_edit.setMinimumHeight(110)
        self.target_edit.setPlaceholderText("Kết quả dịch sẽ hiển thị tại đây...")
        layout.addWidget(self.target_edit, 1)

        # Bottom copy row
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)
        bottom_row.addStretch(1)
        self.copy_result_btn = QPushButton("📋 Copy bản dịch")
        self.copy_result_btn.setObjectName("PrimaryBtn")
        self.copy_result_btn.setMinimumHeight(36)
        self.copy_result_btn.setEnabled(False)
        self.copy_result_btn.clicked.connect(self._copy_result)
        bottom_row.addWidget(self.copy_result_btn)
        layout.addLayout(bottom_row)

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
        self.copy_result_btn.setEnabled(bool(result.translated_text))
        self.engine_badge.setText(result.engine_label)
        if result.detected_language:
            self.detected_lang_badge.setText(f"Phát hiện: {result.detected_language}")
            self.detected_lang_badge.show()
        else:
            self.detected_lang_badge.hide()
        self.status_label.setText(f"✓ Hoàn tất ({TRANSLATION_MODES[result.mode]['label']})")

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
        translated = self.target_edit.toPlainText().strip()
        if translated:
            self.source_edit.setPlainText(translated)
            self.target_edit.clear()
            self.copy_result_btn.setEnabled(False)
            self.source_edit.setFocus()

    def _clear_all(self) -> None:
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
        self._config = config
        self._pinned = True

        self.setWindowTitle("Dịch văn bản — Screenshot AI")
        self.setStyleSheet(APP_STYLESHEET)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.resize(620, 520)

        self._build_ui()
        self._center_on_screen()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("🌐 Dịch văn bản")
        title.setObjectName("TitleLabel")

        self.capture_btn = QPushButton("📷 Chụp màn hình")
        self.capture_btn.clicked.connect(self.capture_requested.emit)

        self.pin_btn = QPushButton("📌 Ghim trên cùng")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(True)
        self.pin_btn.clicked.connect(self._toggle_pin)

        self.settings_btn = QPushButton("⚙️ Cài đặt")
        self.settings_btn.clicked.connect(self.open_settings_requested.emit)

        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.capture_btn)
        header.addWidget(self.pin_btn)
        header.addWidget(self.settings_btn)
        root.addLayout(header)

        self.translator = TranslatorWidget(self._config, parent=self)
        root.addWidget(self.translator, 1)

    def update_config(self, config: AppConfig) -> None:
        """Apply updated configuration to the translator."""
        self._config = config
        self.translator.update_config(config)

    def _toggle_pin(self) -> None:
        self._pinned = self.pin_btn.isChecked()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self._pinned)
        self.show()

    def _center_on_screen(self) -> None:
        screen = QGuiApplication.primaryScreen().availableGeometry()
        x = screen.x() + (screen.width() - self.width()) // 2
        y = screen.y() + (screen.height() - self.height()) // 2
        self.move(x, y)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.translator.cleanup()
        super().closeEvent(event)
