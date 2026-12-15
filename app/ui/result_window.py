"""Floating result window for OCR extraction and Gemini AI image Q&A."""

from __future__ import annotations

from PIL import Image
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.ai_service import REWRITE_TESTS_PROMPT, TRANSLATE_EN_VI_PROMPT, ask_gemini_about_image
from app.browser_paste import GoogleAiModePaster
from app.capture import pil_to_qpixmap
from app.config import AppConfig
from app.gemini_client import friendly_ai_error
from app.ocr_service import extract_text
from app.translate_service import TRANSLATION_MODES
from app.ui.annotations import ImageAnnotatorDialog, save_pil_image_dialog
from app.ui.styles import apply_surface_depth, build_stylesheet, get_theme
from app.ui.translate_window import TranslatorWidget, expand_window_to_fit_text
from app.ui.window_utils import resize_window_clamped, set_window_pinned


class _OcrWorker(QThread):
    """Background thread for OCR extraction."""

    finished_ok = Signal(str, str)
    failed = Signal(str)

    def __init__(self, image: Image.Image, mode: str, api_key: str, model: str) -> None:
        super().__init__()
        self._image = image
        self._mode = mode
        self._api_key = api_key
        self._model = model

    def run(self) -> None:
        try:
            text, engine = extract_text(
                self._image,
                mode=self._mode,
                api_key=self._api_key,
                model=self._model,
            )
            self.finished_ok.emit(text, engine)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(friendly_ai_error(exc))


class _AiWorker(QThread):
    """Background thread for Gemini Vision Q&A."""

    finished_ok = Signal(str, str)  # question, answer
    failed = Signal(str)

    def __init__(
        self,
        image: Image.Image,
        question: str,
        history: list[tuple[str, str]],
        api_key: str,
        model: str,
        response_language: str,
        display_question: str | None = None,
    ) -> None:
        super().__init__()
        self._image = image
        self._question = question
        self._display_question = display_question or question
        self._history = list(history)
        self._api_key = api_key
        self._model = model
        self._response_language = response_language

    def run(self) -> None:
        try:
            answer = ask_gemini_about_image(
                self._image,
                question=self._question,
                history=self._history,
                api_key=self._api_key,
                model=self._model,
                response_language=self._response_language,
            )
            self.finished_ok.emit(self._display_question, answer)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(friendly_ai_error(exc))


class ResultWindow(QWidget):
    """Displays captured region thumbnail alongside OCR and Gemini AI tabs."""

    open_settings_requested = Signal()
    recapture_requested = Signal()

    def __init__(self, image: Image.Image, config: AppConfig) -> None:
        super().__init__(None)
        self.setObjectName("AppWindow")
        self._image = image
        self._config = config
        self._history: list[tuple[str, str]] = []
        self._last_ai_answer: str = ""
        self._auto_copy_next_ai: bool = False
        self._next_ai_done_status: str | None = None
        self._pending_translate_mode: str | None = None
        self._ocr_dirty: bool = True
        self._ocr_worker: _OcrWorker | None = None
        self._ai_worker: _AiWorker | None = None
        self._ai_paster = GoogleAiModePaster(self)
        self._ai_paster.completed.connect(self._on_browser_paste_status)
        self._ai_paster.timed_out.connect(self._on_browser_paste_status)
        self._pinned = False

        self.setWindowTitle("Screenshot AI")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowFlags(Qt.WindowType.Window)
        self.setMinimumSize(540, 360)
        init_w, init_h = self._config.effective_result_window_size()
        self.resize(init_w, init_h)

        self._build_ui()
        self.apply_theme(self._config.ui_theme, result_font_size=self._config.effective_result_font_size())
        self._center_on_screen()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(9)

        # Single slim header bar to maximize result content area
        header = QHBoxLayout()
        header.setSpacing(5)

        self.preview_toggle_btn = QPushButton("🖼 Ảnh")
        self.preview_toggle_btn.setObjectName("CompactBtn")
        self.preview_toggle_btn.setCheckable(True)
        self.preview_toggle_btn.setChecked(False)
        self.preview_toggle_btn.setToolTip("Hiện / Ẩn ảnh chụp xem trước để mở rộng khung kết quả")

        self.annotate_btn = QPushButton("✏️ Vẽ / Ghi chú")
        self.annotate_btn.setObjectName("CompactBtn")
        self.annotate_btn.setToolTip("Mở trình vẽ để khoanh vùng, vẽ mũi tên, làm mờ, thêm chữ lên ảnh")
        self.annotate_btn.clicked.connect(self.open_annotator)

        self.copy_img_btn = QPushButton("📋 Copy Ảnh")
        self.copy_img_btn.setObjectName("CompactBtn")
        self.copy_img_btn.clicked.connect(self._copy_image)

        self.save_img_btn = QPushButton("💾 Lưu Ảnh")
        self.save_img_btn.setObjectName("CompactBtn")
        self.save_img_btn.setToolTip("Lưu ảnh hiện tại ra file PNG/JPG")
        self.save_img_btn.clicked.connect(self._save_image)

        self.recapture_btn = QPushButton("📷 Chụp lại")
        self.recapture_btn.setObjectName("CompactBtn")
        self.recapture_btn.clicked.connect(self._on_recapture)

        self.maximize_btn = QPushButton("⤢ Phóng to")
        self.maximize_btn.setObjectName("CompactBtn")
        self.maximize_btn.setCheckable(True)
        self.maximize_btn.setToolTip("Phóng to / Thu nhỏ cửa sổ để xem nhiều nội dung kết quả nhất")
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

        header.addWidget(self.preview_toggle_btn)
        header.addWidget(self.annotate_btn)
        header.addWidget(self.copy_img_btn)
        header.addWidget(self.save_img_btn)
        header.addStretch(1)
        header.addWidget(self.recapture_btn)
        header.addWidget(self.maximize_btn)
        header.addWidget(self.pin_btn)
        header.addWidget(self.settings_btn)
        root.addLayout(header)

        # Collapsible thumbnail preview card (hidden by default so results get full vertical space)
        self.preview_card = QFrame()
        self.preview_card.setObjectName("Card")
        preview_layout = QHBoxLayout(self.preview_card)
        preview_layout.setContentsMargins(8, 6, 8, 6)
        preview_layout.setSpacing(10)

        self.thumb_label = QLabel()
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setFixedSize(164, 88)
        self.thumb_label.setStyleSheet(
            "background-color: #FFFFFF; border: 1.5px solid #D7DDFB; border-radius: 10px; padding: 2px;"
        )

        info_col = QVBoxLayout()
        info_col.setSpacing(6)
        self._dim_label = QLabel()
        self._dim_label.setObjectName("MutedLabel")
        self._refresh_thumbnail()

        preview_google_ai_btn = QPushButton("🌐 Google AI (Chrome)")
        preview_google_ai_btn.setObjectName("GoogleAiBtn")
        preview_google_ai_btn.setToolTip("Mở Google AI Mode trên Chrome và tự dán ảnh đã chọn")
        preview_google_ai_btn.clicked.connect(lambda: self.open_in_google_ai_mode())

        preview_btn_row = QHBoxLayout()
        preview_btn_row.setSpacing(6)
        preview_btn_row.addWidget(preview_google_ai_btn)
        preview_btn_row.addStretch(1)

        info_col.addWidget(self._dim_label)
        info_col.addLayout(preview_btn_row)
        info_col.addStretch(1)

        preview_layout.addWidget(self.thumb_label)
        preview_layout.addLayout(info_col, 1)
        self.preview_card.setVisible(False)
        self.preview_toggle_btn.toggled.connect(self.preview_card.setVisible)
        root.addWidget(self.preview_card)

        # Tabs: OCR, Gemini AI, and Text Translator
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_ocr_tab(), "📝 Image to Text (OCR)")
        self.tabs.addTab(self._build_ai_tab(), "✨ Hỏi Gemini AI")
        self.translator_widget = TranslatorWidget(
            self._config,
            ocr_text_provider=lambda: self.ocr_text_edit.toPlainText(),
            parent=self,
        )
        self.tabs.addTab(self.translator_widget, "🌐 Dịch văn bản")
        root.addWidget(self.tabs, 1)

    def _build_ocr_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        self.ocr_status_label = QLabel("Sẵn sàng trích xuất văn bản")
        self.ocr_status_label.setObjectName("MutedLabel")
        self.ocr_status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.ocr_engine_badge = QLabel("—")
        self.ocr_engine_badge.setObjectName("BadgeLabel")

        self.rerun_win_btn = QPushButton("🔄 OCR Tiếng Việt")
        self.rerun_win_btn.setObjectName("CompactBtn")
        self.rerun_win_btn.setToolTip("Trích xuất tiếng Việt + tiếng Anh offline bằng Tesseract (miễn phí)")
        self.rerun_win_btn.clicked.connect(lambda: self.start_ocr("tesseract"))

        self.rerun_gemini_btn = QPushButton("✨ OCR Gemini")
        self.rerun_gemini_btn.setObjectName("CompactBtn")
        self.rerun_gemini_btn.setToolTip("Trích xuất bằng Gemini Vision (chính xác cao với tiếng Việt, code, bảng)")
        self.rerun_gemini_btn.clicked.connect(lambda: self.start_ocr("gemini"))

        top_row.addWidget(self.ocr_status_label, 1)
        top_row.addWidget(self.ocr_engine_badge)
        top_row.addWidget(self.rerun_win_btn)
        top_row.addWidget(self.rerun_gemini_btn)
        layout.addLayout(top_row)

        self.ocr_text_edit = QPlainTextEdit()
        self.ocr_text_edit.setPlaceholderText("Kết quả văn bản trích xuất sẽ hiển thị tại đây...")
        layout.addWidget(self.ocr_text_edit, 1)

        ocr_translate_card = QFrame()
        ocr_translate_card.setObjectName("SectionCard")
        ocr_translate_row = QHBoxLayout(ocr_translate_card)
        ocr_translate_row.setContentsMargins(8, 4, 8, 4)
        ocr_translate_row.setSpacing(6)
        ocr_translate_label = QLabel("Chữ → Dịch nhanh:")
        ocr_translate_label.setObjectName("SectionTitle")
        ocr_translate_row.addWidget(ocr_translate_label)

        self.ocr_translate_vi_en_btn = QPushButton("🇻🇳 → 🇬🇧 Việt → Anh")
        self.ocr_translate_vi_en_btn.setObjectName("QuickTranslateBtn")
        self.ocr_translate_vi_en_btn.setToolTip(
            "Lấy chữ từ ảnh (OCR) rồi dịch tiếng Việt sang tiếng Anh"
        )
        self.ocr_translate_vi_en_btn.clicked.connect(lambda: self.start_ocr_and_translate("vi_en"))

        self.ocr_translate_auto_vi_btn = QPushButton("✨ → 🇻🇳 Tự động → Việt")
        self.ocr_translate_auto_vi_btn.setObjectName("QuickTranslateBtn")
        self.ocr_translate_auto_vi_btn.setToolTip(
            "Lấy chữ từ ảnh (OCR), tự nhận diện ngôn ngữ rồi dịch sang tiếng Việt"
        )
        self.ocr_translate_auto_vi_btn.clicked.connect(lambda: self.start_ocr_and_translate("auto_vi"))

        self.ocr_translate_en_vi_btn = QPushButton("🇬🇧 → 🇻🇳 Anh → Việt")
        self.ocr_translate_en_vi_btn.setObjectName("QuickTranslateBtn")
        self.ocr_translate_en_vi_btn.setToolTip(
            "Lấy chữ từ ảnh (OCR) rồi dịch tiếng Anh sang tiếng Việt (hỗ trợ cả offline)"
        )
        self.ocr_translate_en_vi_btn.clicked.connect(lambda: self.start_ocr_and_translate("en_vi"))

        ocr_translate_row.addWidget(self.ocr_translate_vi_en_btn)
        ocr_translate_row.addWidget(self.ocr_translate_auto_vi_btn)
        ocr_translate_row.addWidget(self.ocr_translate_en_vi_btn)
        ocr_translate_row.addStretch(1)
        layout.addWidget(ocr_translate_card)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(6)
        self.copy_text_btn = QPushButton("📋 Copy Text")
        self.copy_text_btn.setObjectName("PrimaryBtn")
        self.copy_text_btn.setMinimumHeight(32)
        self.copy_text_btn.clicked.connect(self._copy_ocr_text)

        self.translate_btn = QPushButton("🔤 Dịch Anh → Việt")
        self.translate_btn.setObjectName("TranslateBtn")
        self.translate_btn.setMinimumHeight(32)
        self.translate_btn.setToolTip(
            "Dịch nhanh nội dung tiếng Anh trong ảnh sang tiếng Việt (Gemini)"
        )
        self.translate_btn.clicked.connect(self.start_translate_en_vi)

        self.rewrite_tests_btn = QPushButton("⚡ Viết lại Test")
        self.rewrite_tests_btn.setObjectName("RewriteBtn")
        self.rewrite_tests_btn.setMinimumHeight(32)
        self.rewrite_tests_btn.setToolTip(
            "Dùng Gemini API viết lại danh sách test nhanh (cpl 5, fpl 5, ...) và tự copy"
        )
        self.rewrite_tests_btn.clicked.connect(self.start_rewrite_tests)

        self.switch_to_ai_btn = QPushButton("✨ Hỏi Gemini")
        self.switch_to_ai_btn.setObjectName("AiBtn")
        self.switch_to_ai_btn.setMinimumHeight(32)
        self.switch_to_ai_btn.setToolTip("Chuyển sang tab Hỏi Gemini AI")
        self.switch_to_ai_btn.clicked.connect(self._switch_to_ai_tab)

        bottom_row.addWidget(self.copy_text_btn, 1)
        bottom_row.addWidget(self.translate_btn, 1)
        bottom_row.addWidget(self.rewrite_tests_btn, 1)
        bottom_row.addWidget(self.switch_to_ai_btn, 1)
        layout.addLayout(bottom_row)
        return tab

    def _build_ai_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        self.ai_status_label = QLabel("Đặt câu hỏi để Gemini phân tích vùng ảnh đã chọn")
        self.ai_status_label.setObjectName("MutedLabel")
        self.ai_status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.ai_model_badge = QLabel(self._config.gemini_model)
        self.ai_model_badge.setObjectName("BadgeLabel")
        self.open_browser_ai_btn = QPushButton("🌐 Google AI (Chrome)")
        self.open_browser_ai_btn.setObjectName("GoogleAiBtn")
        self.open_browser_ai_btn.setToolTip("Copy ảnh vào Clipboard và mở Google AI Mode trên Chrome")
        self.open_browser_ai_btn.clicked.connect(lambda: self.open_in_google_ai_mode(self.ai_input.text()))
        self.copy_ai_btn = QPushButton("📋 Copy Câu Trả Lời")
        self.copy_ai_btn.setObjectName("CompactBtn")
        self.copy_ai_btn.setEnabled(False)
        self.copy_ai_btn.clicked.connect(self._copy_ai_answer)

        top_row.addWidget(self.ai_status_label, 1)
        top_row.addWidget(self.ai_model_badge)
        top_row.addWidget(self.open_browser_ai_btn)
        top_row.addWidget(self.copy_ai_btn)
        layout.addLayout(top_row)

        self.ai_chat_view = QTextBrowser()
        self.ai_chat_view.setOpenExternalLinks(True)
        self.ai_chat_view.setPlaceholderText("Câu trả lời từ Gemini sẽ hiển thị tại đây...")
        layout.addWidget(self.ai_chat_view, 1)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(5)
        for label, prompt in (
            ("🔤 Dịch Anh → Việt", TRANSLATE_EN_VI_PROMPT),
            ("⚡ Viết lại Test", REWRITE_TESTS_PROMPT),
            ("Giải thích", "Hãy giải thích chi tiết nội dung trong ảnh này."),
            ("Tóm tắt", "Hãy tóm tắt các ý chính trong ảnh này."),
            ("Tìm & sửa lỗi", "Hãy kiểm tra lỗi trong ảnh (nếu có) và đề xuất cách khắc phục."),
        ):
            chip = QPushButton(label)
            chip.setObjectName("ChipBtn")
            if prompt == TRANSLATE_EN_VI_PROMPT:
                chip.clicked.connect(self.start_translate_en_vi)
            elif prompt == REWRITE_TESTS_PROMPT:
                chip.clicked.connect(self.start_rewrite_tests)
            else:
                chip.clicked.connect(lambda _checked=False, p=prompt: self.start_ai_question(p))
            chips_row.addWidget(chip)
        chips_row.addStretch(1)
        layout.addLayout(chips_row)

        input_row = QHBoxLayout()
        input_row.setSpacing(6)
        self.ai_input = QLineEdit()
        self.ai_input.setPlaceholderText("Nhập câu hỏi về hình ảnh này rồi nhấn Enter...")
        self.ai_input.returnPressed.connect(self._submit_ai_input)

        self.ai_send_btn = QPushButton("Gửi Gemini ↵")
        self.ai_send_btn.setObjectName("AiBtn")
        self.ai_send_btn.clicked.connect(self._submit_ai_input)

        input_row.addWidget(self.ai_input, 1)
        input_row.addWidget(self.ai_send_btn)
        layout.addLayout(input_row)
        return tab

    # ------------------------------------------------------------------
    # Public actions
    # ------------------------------------------------------------------
    def apply_theme(self, theme_key: str, *, result_font_size: int | None = None) -> None:
        """Apply ``theme_key`` and result font size to this result window."""
        theme = get_theme(theme_key)
        font_px = result_font_size if result_font_size is not None else self._config.effective_result_font_size()
        self.setStyleSheet(build_stylesheet(theme.key, result_font_size=font_px))
        apply_surface_depth(self, theme.key)
        self.thumb_label.setStyleSheet(
            f"background-color: {theme.input_bg}; border: 1.5px solid {theme.border}; "
            "border-radius: 10px; padding: 2px;"
        )

    def update_config(self, config: AppConfig) -> None:
        """Apply updated configuration to the active window."""
        prev_size = self._config.effective_result_window_size()
        self._config = config
        self.ai_model_badge.setText(config.gemini_model)
        self.translator_widget.update_config(config)
        self.apply_theme(config.ui_theme, result_font_size=config.effective_result_font_size())
        new_size = config.effective_result_window_size()
        if new_size != prev_size and not self.isMaximized():
            resize_window_clamped(self, new_size[0], new_size[1], min_width=520, min_height=360, center=False)

    def start_ocr(self, explicit_mode: str | None = None, *, _keep_pending_translate: bool = False) -> None:
        """Switch to OCR tab and extract text asynchronously."""
        self.tabs.setCurrentIndex(0)
        if self._ocr_worker is not None and self._ocr_worker.isRunning():
            return

        if not _keep_pending_translate:
            self._pending_translate_mode = None

        mode = explicit_mode or self._config.effective_ocr_mode()
        if self._pending_translate_mode is not None:
            mode_label = TRANSLATION_MODES[self._pending_translate_mode]["label"]
            self.ocr_status_label.setText(f"⏳ Đang nhận diện chữ để dịch ({mode_label})...")
        else:
            self.ocr_status_label.setText("⏳ Đang nhận diện văn bản...")
        self.ocr_engine_badge.setText("Đang chạy...")
        self._set_ocr_busy(True)

        worker = _OcrWorker(
            image=self._image,
            mode=mode,
            api_key=self._config.effective_api_key(),
            model=self._config.gemini_model,
        )
        worker.finished_ok.connect(self._on_ocr_done)
        worker.failed.connect(self._on_ocr_error)
        worker.finished.connect(lambda: self._set_ocr_busy(False))
        self._ocr_worker = worker
        worker.start()

    def start_ocr_and_translate(
        self,
        mode: str,
        *,
        explicit_ocr_mode: str | None = None,
        force_ocr: bool = False,
    ) -> None:
        """Extract text from the captured image (if needed) and translate it via TranslatorWidget."""
        if mode not in TRANSLATION_MODES:
            raise ValueError(f"Unsupported translation mode: {mode}")

        existing_text = self.ocr_text_edit.toPlainText().strip()
        if not force_ocr and not self._ocr_dirty and existing_text:
            self._run_translation_from_ocr(existing_text, mode)
            return

        if self._ocr_worker is not None and self._ocr_worker.isRunning():
            self._pending_translate_mode = mode
            self.ocr_status_label.setText(
                f"⏳ Đang nhận diện chữ để dịch ({TRANSLATION_MODES[mode]['label']})..."
            )
            return

        self._pending_translate_mode = mode
        self.start_ocr(explicit_mode=explicit_ocr_mode, _keep_pending_translate=True)

    def _run_translation_from_ocr(self, text: str, mode: str) -> None:
        """Populate the Translator tab with extracted OCR text and start translation."""
        self.tabs.setCurrentWidget(self.translator_widget)
        self.translator_widget.set_mode(mode)
        self.translator_widget.clear_output()
        if self.translator_widget.focus_result_btn.isChecked():
            self.translator_widget.focus_result_btn.setChecked(False)
        self.translator_widget.set_source_text(text)
        self.translator_widget.translate_now()

    def open_in_google_ai_mode(self, question: str = "") -> None:
        """Copy captured image, open Google AI Mode, and auto-paste image + question."""
        self.ai_status_label.setText("⏳ Đang mở Google AI Mode và tự dán ảnh + câu hỏi...")
        self.ocr_status_label.setText("⏳ Đang mở Google AI Mode...")
        self._ai_paster.start(self._image, question)

    def _on_browser_paste_status(self, message: str) -> None:
        self.ai_status_label.setText(message)
        self.ocr_status_label.setText(message)

    def start_translate_en_vi(self) -> None:
        """Translate English text in the captured image to Vietnamese via Gemini API."""
        self.start_ai_question(
            TRANSLATE_EN_VI_PROMPT,
            auto_copy=False,
            display_question="🔤 Dịch ảnh tiếng Anh sang tiếng Việt",
            done_status="✓ Đã dịch sang tiếng Việt",
        )

    def start_rewrite_tests(self) -> None:
        """Run the test-list rewrite prompt directly via Gemini API and auto-copy the result."""
        self.start_ai_question(
            REWRITE_TESTS_PROMPT,
            auto_copy=True,
            display_question="⚡ Viết lại danh sách test",
            done_status="✓ Đã viết lại & tự động Copy vào Clipboard!",
        )

    def start_ai_question(
        self,
        question: str,
        *,
        auto_copy: bool = False,
        display_question: str | None = None,
        done_status: str | None = None,
    ) -> None:
        """Switch to AI tab and send a question about the captured image directly via Gemini API."""
        clean_q = question.strip()

        self.tabs.setCurrentIndex(1)
        if not clean_q:
            self.ai_input.setFocus()
            return
        if self._ai_worker is not None and self._ai_worker.isRunning():
            return

        shown_q = display_question or clean_q
        self._auto_copy_next_ai = auto_copy
        self._next_ai_done_status = done_status
        self.ai_status_label.setText("⏳ Gemini đang xử lý nhanh...")
        self.ai_model_badge.setText(self._config.gemini_model)
        self._set_ai_busy(True)
        self._render_chat(pending_question=shown_q)

        worker = _AiWorker(
            image=self._image,
            question=clean_q,
            history=self._history,
            api_key=self._config.effective_api_key(),
            model=self._config.gemini_model,
            response_language=self._config.response_language,
            display_question=shown_q,
        )
        worker.finished_ok.connect(self._on_ai_done)
        worker.failed.connect(self._on_ai_error)
        worker.finished.connect(lambda: self._set_ai_busy(False))
        self._ai_worker = worker
        worker.start()

    # ------------------------------------------------------------------
    # Slots & helpers
    # ------------------------------------------------------------------
    def _on_ocr_done(self, text: str, engine_label: str) -> None:
        self._ocr_dirty = False
        pending_mode = self._pending_translate_mode
        self._pending_translate_mode = None
        self._set_ocr_busy(False)

        self.ocr_engine_badge.setText(engine_label)
        if text:
            self.ocr_text_edit.setPlainText(text)
            self.ocr_status_label.setText(f"✓ Hoàn tất — {len(text)} ký tự")
            if pending_mode is not None:
                self._run_translation_from_ocr(text, pending_mode)
            else:
                QTimer.singleShot(0, self, self._fit_ocr_view_without_scroll)
        else:
            self.ocr_text_edit.setPlainText("")
            if pending_mode is not None:
                self.ocr_status_label.setText("Không phát hiện văn bản nào trong vùng đã chọn để dịch.")
            else:
                self.ocr_status_label.setText("Không phát hiện văn bản nào trong vùng đã chọn.")

    def _on_ocr_error(self, error_msg: str) -> None:
        self._pending_translate_mode = None
        self._set_ocr_busy(False)
        self.ocr_engine_badge.setText("Lỗi")
        self.ocr_status_label.setText("⚠️ Không thể trích xuất văn bản")
        self.ocr_text_edit.setPlainText(error_msg)

    def _on_ai_done(self, question: str, answer: str) -> None:
        self._history.append((question, answer))
        self._last_ai_answer = answer
        self.copy_ai_btn.setEnabled(True)
        done_status = self._next_ai_done_status
        self._next_ai_done_status = None
        if self._auto_copy_next_ai:
            self._auto_copy_next_ai = False
            QGuiApplication.clipboard().setText(answer)
            self.ai_status_label.setText(done_status or "✓ Đã hoàn tất & tự động Copy vào Clipboard!")
        else:
            self.ai_status_label.setText(done_status or "✓ Gemini đã trả lời")
        self._render_chat()
        self.ai_input.clear()
        self.ai_input.setFocus()
        QTimer.singleShot(0, self, self._fit_ai_view_without_scroll)

    def _fit_ocr_view_without_scroll(self) -> None:
        """Auto-expand ResultWindow (within screen bounds) so extracted OCR text fits cleanly."""
        if not self._config.result_auto_expand or not self.ocr_text_edit.toPlainText().strip():
            return
        expand_window_to_fit_text(
            self,
            self.ocr_text_edit,
            extra_padding=16,
            min_height=360,
            max_width_cap=max(1360, self.width()),
        )
        self.ocr_text_edit.verticalScrollBar().setValue(0)

    def _fit_ai_view_without_scroll(self) -> None:
        """Auto-expand ResultWindow (within screen bounds) so AI answers/translations fit cleanly."""
        if not self._config.result_auto_expand:
            return
        expand_window_to_fit_text(
            self,
            self.ai_chat_view,
            extra_padding=18,
            min_height=360,
            max_width_cap=max(1360, self.width()),
        )
        if len(self._history) <= 1:
            self.ai_chat_view.verticalScrollBar().setValue(0)

    def _on_ai_error(self, error_msg: str) -> None:
        self._auto_copy_next_ai = False
        self._next_ai_done_status = None
        self.ai_status_label.setText("⚠️ Lỗi khi gọi Gemini")
        self._render_chat(error_text=error_msg)

    def _render_chat(self, pending_question: str | None = None, error_text: str | None = None) -> None:
        blocks: list[str] = []
        for idx, (q, a) in enumerate(self._history, start=1):
            blocks.append(f"### 🙋 Câu hỏi {idx}\n{q}\n\n### ✨ Gemini\n{a}")
        if pending_question:
            blocks.append(f"### 🙋 Câu hỏi\n{pending_question}\n\n*⏳ Đang chờ Gemini trả lời...*")
        if error_text:
            blocks.append(f"### ⚠️ Lỗi\n{error_text}")
        self.ai_chat_view.setMarkdown("\n\n---\n\n".join(blocks))
        scrollbar = self.ai_chat_view.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _set_ocr_busy(self, busy: bool) -> None:
        self.rerun_win_btn.setEnabled(not busy)
        self.rerun_gemini_btn.setEnabled(not busy)
        self.ocr_translate_vi_en_btn.setEnabled(not busy)
        self.ocr_translate_auto_vi_btn.setEnabled(not busy)
        self.ocr_translate_en_vi_btn.setEnabled(not busy)

    def _set_ai_busy(self, busy: bool) -> None:
        self.ai_send_btn.setEnabled(not busy)
        self.ai_input.setEnabled(not busy)

    def _submit_ai_input(self) -> None:
        text = self.ai_input.text().strip()
        if text:
            self.start_ai_question(text)

    def _copy_ocr_text(self) -> None:
        text = self.ocr_text_edit.toPlainText()
        if not text:
            self.ocr_status_label.setText("Chưa có nội dung để copy.")
            return
        QGuiApplication.clipboard().setText(text)
        self._flash_button(self.copy_text_btn, "📋 Copy Text", "✓ Đã Copy!", "PrimaryBtn")

    def _copy_ai_answer(self) -> None:
        if not self._last_ai_answer:
            return
        QGuiApplication.clipboard().setText(self._last_ai_answer)
        self._flash_button(self.copy_ai_btn, "📋 Copy Câu Trả Lời", "✓ Đã Copy!", "CompactBtn")

    def _copy_image(self) -> None:
        QGuiApplication.clipboard().setPixmap(pil_to_qpixmap(self._image))
        self._flash_button(self.copy_img_btn, "📋 Copy Ảnh", "✓ Đã Copy!", "CompactBtn")

    def _save_image(self) -> None:
        saved = save_pil_image_dialog(self, self._image)
        if saved is not None:
            self._flash_button(self.save_img_btn, "💾 Lưu Ảnh", "✓ Đã lưu!", "CompactBtn")

    def _refresh_thumbnail(self) -> None:
        pix = pil_to_qpixmap(self._image)
        scaled = pix.scaled(160, 84, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.thumb_label.setPixmap(scaled)
        self._dim_label.setText(f"Vùng ảnh đã chọn: {self._image.width} × {self._image.height} px")
        self.preview_toggle_btn.setText(f"🖼 Ảnh ({self._image.width}×{self._image.height})")

    def open_annotator(self) -> None:
        """Open the modal drawing editor on the captured image."""
        dlg = ImageAnnotatorDialog(self._image, theme_key=self._config.ui_theme, parent=self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            self._image = dlg.result_image()
            self._ocr_dirty = True
            self._refresh_thumbnail()
            self.ocr_status_label.setText("✓ Đã cập nhật hình ảnh với các nét vẽ mới")
            self.ai_status_label.setText("✓ Đã cập nhật hình ảnh với các nét vẽ mới")

    def _flash_button(self, button: QPushButton, default_text: str, done_text: str, default_obj: str | None) -> None:
        button.setText(done_text)
        button.setObjectName("SuccessBtn")
        button.style().unpolish(button)
        button.style().polish(button)

        def restore() -> None:
            button.setText(default_text)
            button.setObjectName(default_obj or "")
            button.style().unpolish(button)
            button.style().polish(button)

        QTimer.singleShot(1800, restore)

    def _switch_to_ai_tab(self) -> None:
        self.tabs.setCurrentIndex(1)
        self.ai_input.setFocus()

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

    def _on_recapture(self) -> None:
        self.hide()
        self.recapture_requested.emit()
        self.deleteLater()

    def _center_on_screen(self) -> None:
        resize_window_clamped(
            self,
            self.width(),
            self.height(),
            min_width=520,
            min_height=360,
            center=True,
        )

    def closeEvent(self, event) -> None:  # noqa: N802
        self.translator_widget.cleanup()
        for worker in (self._ocr_worker, self._ai_worker):
            if worker is not None and worker.isRunning():
                worker.wait(1500)
        super().closeEvent(event)
