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
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.ai_service import REWRITE_TESTS_PROMPT, TRANSLATE_EN_VI_PROMPT, ask_gemini_about_image
from app.browser_paste import GoogleAiModePaster
from app.capture import pil_to_qpixmap
from app.config import AppConfig
from app.ocr_service import extract_text
from app.ui.annotations import ImageAnnotatorDialog, save_pil_image_dialog
from app.ui.styles import APP_STYLESHEET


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
            self.failed.emit(_friendly_error(exc))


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
            self.failed.emit(_friendly_error(exc))


def _friendly_error(exc: Exception) -> str:
    """Convert raw SDK/network exceptions into clear user-facing messages."""
    msg = str(exc).strip()
    lower = msg.lower()
    if "api_key" in lower or "api key" in lower or "permission_denied" in lower or "403" in lower:
        return f"Lỗi xác thực Gemini API Key. Hãy kiểm tra lại Key trong Cài đặt (⚙️).\nChi tiết: {msg}"
    if "429" in lower or "resource_exhausted" in lower or "quota" in lower:
        return f"Gemini API đã vượt giới hạn lượt gọi (Quota/Rate limit). Hãy thử lại sau ít phút.\nChi tiết: {msg}"
    if "404" in lower or "not_found" in lower or "no longer available" in lower:
        return (
            "Model Gemini hiện tại không còn được hỗ trợ hoặc không tồn tại. "
            "Hãy đổi sang model mới (ví dụ: gemini-3.5-flash-lite) trong Cài đặt (⚙️).\n"
            f"Chi tiết: {msg}"
        )
    if "503" in lower or "unavailable" in lower or "high demand" in lower:
        return (
            "Máy chủ Gemini đang quá tải tạm thời (503). Hãy thử lại sau vài giây hoặc đổi model khác trong Cài đặt (⚙️).\n"
            f"Chi tiết: {msg}"
        )
    return msg or exc.__class__.__name__


class ResultWindow(QWidget):
    """Displays captured region thumbnail alongside OCR and Gemini AI tabs."""

    open_settings_requested = Signal()
    recapture_requested = Signal()

    def __init__(self, image: Image.Image, config: AppConfig) -> None:
        super().__init__(None)
        self._image = image
        self._config = config
        self._history: list[tuple[str, str]] = []
        self._last_ai_answer: str = ""
        self._auto_copy_next_ai: bool = False
        self._next_ai_done_status: str | None = None
        self._ocr_worker: _OcrWorker | None = None
        self._ai_worker: _AiWorker | None = None
        self._ai_paster = GoogleAiModePaster(self)
        self._ai_paster.completed.connect(self._on_browser_paste_status)
        self._ai_paster.timed_out.connect(self._on_browser_paste_status)
        self._pinned = True

        self.setWindowTitle("Screenshot AI")
        self.setStyleSheet(APP_STYLESHEET)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.resize(620, 600)

        self._build_ui()
        self._center_on_screen()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # Header bar
        header = QHBoxLayout()
        title = QLabel("Screenshot AI")
        title.setObjectName("TitleLabel")

        self.recapture_btn = QPushButton("📷 Chụp vùng khác")
        self.recapture_btn.clicked.connect(self._on_recapture)

        self.pin_btn = QPushButton("📌 Ghim trên cùng")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(True)
        self.pin_btn.clicked.connect(self._toggle_pin)

        self.settings_btn = QPushButton("⚙️ Cài đặt")
        self.settings_btn.clicked.connect(self.open_settings_requested.emit)

        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.recapture_btn)
        header.addWidget(self.pin_btn)
        header.addWidget(self.settings_btn)
        root.addLayout(header)

        # Captured thumbnail preview card
        preview_card = QFrame()
        preview_card.setObjectName("Card")
        preview_layout = QHBoxLayout(preview_card)
        preview_layout.setContentsMargins(10, 8, 10, 8)
        preview_layout.setSpacing(12)

        self.thumb_label = QLabel()
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        info_col = QVBoxLayout()
        info_col.setSpacing(4)
        self._dim_label = QLabel()
        self._dim_label.setObjectName("MutedLabel")
        self._refresh_thumbnail()

        self.annotate_btn = QPushButton("✏️ Vẽ / Ghi chú")
        self.annotate_btn.setToolTip("Mở trình vẽ để khoanh vùng, vẽ mũi tên, làm mờ, thêm chữ lên ảnh")
        self.annotate_btn.clicked.connect(self.open_annotator)

        self.copy_img_btn = QPushButton("📋 Copy Ảnh")
        self.copy_img_btn.clicked.connect(self._copy_image)

        self.save_img_btn = QPushButton("💾 Lưu Ảnh")
        self.save_img_btn.setToolTip("Lưu ảnh hiện tại ra file PNG/JPG")
        self.save_img_btn.clicked.connect(self._save_image)

        preview_google_ai_btn = QPushButton("🌐 Google AI (Chrome)")
        preview_google_ai_btn.setObjectName("GoogleAiBtn")
        preview_google_ai_btn.setToolTip("Mở Google AI Mode trên Chrome và tự dán ảnh đã chọn")
        preview_google_ai_btn.clicked.connect(lambda: self.open_in_google_ai_mode())

        preview_btn_row = QHBoxLayout()
        preview_btn_row.setSpacing(6)
        preview_btn_row.addWidget(self.annotate_btn)
        preview_btn_row.addWidget(self.copy_img_btn)
        preview_btn_row.addWidget(self.save_img_btn)
        preview_btn_row.addWidget(preview_google_ai_btn)
        preview_btn_row.addStretch(1)

        info_col.addWidget(self._dim_label)
        info_col.addLayout(preview_btn_row)
        info_col.addStretch(1)

        preview_layout.addWidget(self.thumb_label)
        preview_layout.addLayout(info_col, 1)
        root.addWidget(preview_card)

        # Tabs: OCR and Gemini AI
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_ocr_tab(), "📝 Image to Text (OCR)")
        self.tabs.addTab(self._build_ai_tab(), "✨ Hỏi Gemini AI")
        root.addWidget(self.tabs, 1)

    def _build_ocr_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        top_row = QHBoxLayout()
        self.ocr_status_label = QLabel("Sẵn sàng trích xuất văn bản")
        self.ocr_status_label.setObjectName("MutedLabel")
        self.ocr_engine_badge = QLabel("—")
        self.ocr_engine_badge.setObjectName("BadgeLabel")

        self.rerun_win_btn = QPushButton("🔄 OCR Tiếng Việt")
        self.rerun_win_btn.setToolTip("Trích xuất tiếng Việt + tiếng Anh offline bằng Tesseract (miễn phí)")
        self.rerun_win_btn.clicked.connect(lambda: self.start_ocr("tesseract"))

        self.rerun_gemini_btn = QPushButton("✨ OCR Gemini")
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

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(6)
        self.copy_text_btn = QPushButton("📋 Copy Text")
        self.copy_text_btn.setObjectName("PrimaryBtn")
        self.copy_text_btn.setMinimumHeight(38)
        self.copy_text_btn.clicked.connect(self._copy_ocr_text)

        self.translate_btn = QPushButton("🔤 Dịch Anh → Việt")
        self.translate_btn.setObjectName("TranslateBtn")
        self.translate_btn.setMinimumHeight(38)
        self.translate_btn.setToolTip(
            "Dịch nhanh nội dung tiếng Anh trong ảnh sang tiếng Việt (Gemini)"
        )
        self.translate_btn.clicked.connect(self.start_translate_en_vi)

        self.rewrite_tests_btn = QPushButton("⚡ Viết lại Test")
        self.rewrite_tests_btn.setObjectName("RewriteBtn")
        self.rewrite_tests_btn.setMinimumHeight(38)
        self.rewrite_tests_btn.setToolTip(
            "Dùng Gemini API viết lại danh sách test nhanh (cpl 5, fpl 5, ...) và tự copy"
        )
        self.rewrite_tests_btn.clicked.connect(self.start_rewrite_tests)

        self.switch_to_ai_btn = QPushButton("✨ Hỏi Gemini")
        self.switch_to_ai_btn.setObjectName("AiBtn")
        self.switch_to_ai_btn.setMinimumHeight(38)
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
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        top_row = QHBoxLayout()
        self.ai_status_label = QLabel("Đặt câu hỏi để Gemini phân tích vùng ảnh đã chọn")
        self.ai_status_label.setObjectName("MutedLabel")
        self.ai_model_badge = QLabel(self._config.gemini_model)
        self.ai_model_badge.setObjectName("BadgeLabel")
        self.open_browser_ai_btn = QPushButton("🌐 Google AI (Chrome)")
        self.open_browser_ai_btn.setObjectName("GoogleAiBtn")
        self.open_browser_ai_btn.setToolTip("Copy ảnh vào Clipboard và mở Google AI Mode trên Chrome")
        self.open_browser_ai_btn.clicked.connect(lambda: self.open_in_google_ai_mode(self.ai_input.text()))
        self.copy_ai_btn = QPushButton("📋 Copy Câu Trả Lời")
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
        chips_row.setSpacing(6)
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
    def update_config(self, config: AppConfig) -> None:
        """Apply updated configuration to the active window."""
        self._config = config
        self.ai_model_badge.setText(config.gemini_model)

    def start_ocr(self, explicit_mode: str | None = None) -> None:
        """Switch to OCR tab and extract text asynchronously."""
        self.tabs.setCurrentIndex(0)
        if self._ocr_worker is not None and self._ocr_worker.isRunning():
            return

        mode = explicit_mode or self._config.effective_ocr_mode()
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
        self.ocr_engine_badge.setText(engine_label)
        if text:
            self.ocr_text_edit.setPlainText(text)
            self.ocr_status_label.setText(f"✓ Hoàn tất — {len(text)} ký tự")
        else:
            self.ocr_text_edit.setPlainText("")
            self.ocr_status_label.setText("Không phát hiện văn bản nào trong vùng đã chọn.")

    def _on_ocr_error(self, error_msg: str) -> None:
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
        self._flash_button(self.copy_ai_btn, "📋 Copy Câu Trả Lời", "✓ Đã Copy!", None)

    def _copy_image(self) -> None:
        QGuiApplication.clipboard().setPixmap(pil_to_qpixmap(self._image))
        self._flash_button(self.copy_img_btn, "📋 Copy Ảnh", "✓ Đã Copy!", None)

    def _save_image(self) -> None:
        saved = save_pil_image_dialog(self, self._image)
        if saved is not None:
            self._flash_button(self.save_img_btn, "💾 Lưu Ảnh", "✓ Đã lưu!", None)

    def _refresh_thumbnail(self) -> None:
        pix = pil_to_qpixmap(self._image)
        scaled = pix.scaled(160, 84, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.thumb_label.setPixmap(scaled)
        self._dim_label.setText(f"Vùng ảnh đã chọn: {self._image.width} × {self._image.height} px")

    def open_annotator(self) -> None:
        """Open the modal drawing editor on the captured image."""
        dlg = ImageAnnotatorDialog(self._image, parent=self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            self._image = dlg.result_image()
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

    def _toggle_pin(self) -> None:
        self._pinned = self.pin_btn.isChecked()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self._pinned)
        self.show()

    def _on_recapture(self) -> None:
        self.hide()
        self.recapture_requested.emit()
        self.deleteLater()

    def _center_on_screen(self) -> None:
        screen = QGuiApplication.primaryScreen().availableGeometry()
        x = screen.x() + (screen.width() - self.width()) // 2
        y = screen.y() + (screen.height() - self.height()) // 2
        self.move(x, y)

    def closeEvent(self, event) -> None:  # noqa: N802
        for worker in (self._ocr_worker, self._ai_worker):
            if worker is not None and worker.isRunning():
                worker.wait(1500)
        super().closeEvent(event)
