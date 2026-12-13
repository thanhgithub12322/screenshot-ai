"""Settings dialog for custom hotkeys, Gemini API key, model, and OCR engine."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.config import AVAILABLE_MODELS, OCR_MODES, AppConfig
from app.hotkey import format_qt_modifiers, parse_hotkey, qt_key_to_hotkey_string
from app.startup import is_startup_enabled
from app.ui.styles import APP_STYLESHEET
from app.updater import normalize_github_repo


class HotkeyRecorderEdit(QLineEdit):
    """Line edit that captures any keyboard combination directly on press."""

    recording_error = Signal(str)
    recording_state_changed = Signal(bool)

    def __init__(self, initial_text: str = "", placeholder: str = "", parent: QWidget | None = None) -> None:
        super().__init__(initial_text, parent)
        self._default_placeholder = placeholder
        self._saved_text = initial_text
        self._recording = False
        self._manual_mode = False
        self.setReadOnly(True)
        self.setPlaceholderText(placeholder)
        self.setToolTip("Nhấn vào đây rồi bấm tổ hợp phím bất kỳ trên bàn phím (ESC để hủy)")

    def is_recording(self) -> bool:
        return self._recording

    def is_manual_mode(self) -> bool:
        return self._manual_mode

    def start_recording(self) -> None:
        """Enter live key-capture mode."""
        if self._recording:
            self.setFocus()
            return
        self._manual_mode = False
        self.setReadOnly(True)
        self._saved_text = super().text()
        self._recording = True
        super().setText("")
        self.setPlaceholderText("Đang chờ nhấn phím bất kỳ... (ESC để hủy)")
        self.setStyleSheet("border: 1.5px solid #38BDF8; background-color: #172554;")
        self.recording_error.emit("")
        self.recording_state_changed.emit(True)
        self.setFocus()

    def stop_recording(self, *, restore: bool = False) -> None:
        """Exit live key-capture mode."""
        if not self._recording:
            return
        self._recording = False
        self.setPlaceholderText(self._default_placeholder)
        self.setStyleSheet("")
        if restore:
            super().setText(self._saved_text)
        self.recording_state_changed.emit(False)

    def set_manual_mode(self, enabled: bool) -> None:
        """Toggle manual text entry (useful for combos intercepted by OS like Win+...)."""
        if enabled:
            self.stop_recording(restore=True)
            self._manual_mode = True
            self.setReadOnly(False)
            self.setStyleSheet("border: 1.5px solid #A78BFA;")
            self.setFocus()
            self.selectAll()
        else:
            self._manual_mode = False
            self.setReadOnly(True)
            self.setStyleSheet("")

    def text(self) -> str:  # noqa: D401
        if self._recording:
            return self._saved_text
        return super().text()

    def setText(self, text: str) -> None:  # noqa: N802
        self._saved_text = text
        if self._recording:
            self.stop_recording(restore=False)
        super().setText(text)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        super().mousePressEvent(event)
        if not self._manual_mode and event.button() == Qt.MouseButton.LeftButton:
            self.start_recording()

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        if self._recording:
            self.stop_recording(restore=True)
            self.recording_error.emit("")
        super().focusOutEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if self._manual_mode or not self._recording:
            super().keyPressEvent(event)
            return

        if event.isAutoRepeat():
            return

        # Allow ESC without modifiers to cancel recording and restore previous hotkey
        if event.key() == Qt.Key.Key_Escape and not event.modifiers():
            self.stop_recording(restore=True)
            self.recording_error.emit("")
            self.clearFocus()
            return

        combo = qt_key_to_hotkey_string(
            event.key(),
            event.modifiers(),
            native_vk=event.nativeVirtualKey(),
        )
        if combo is None:
            mod_tokens = format_qt_modifiers(event.modifiers())
            if mod_tokens:
                super().setText("+".join(mod_tokens) + "+...")
            return

        self._commit_captured_combo(combo)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if not self._recording or self._manual_mode:
            super().keyReleaseEvent(event)
            return

        # Windows often delivers PrintScreen only on keyRelease
        if event.key() in (Qt.Key.Key_Print, Qt.Key.Key_SysReq) or event.nativeVirtualKey() == 0x2C:
            combo = qt_key_to_hotkey_string(
                event.key(),
                event.modifiers(),
                native_vk=event.nativeVirtualKey(),
            )
            if combo is not None:
                self._commit_captured_combo(combo)
                return

        if self._recording:
            mod_tokens = format_qt_modifiers(event.modifiers())
            super().setText("+".join(mod_tokens) + "+..." if mod_tokens else "")

    def _commit_captured_combo(self, combo: str) -> None:
        try:
            parse_hotkey(combo)
        except ValueError as exc:
            super().setText("")
            self.recording_error.emit(str(exc))
            return

        self.recording_error.emit("")
        self._saved_text = combo
        self.stop_recording(restore=False)
        super().setText(combo)
        self.clearFocus()


class SettingsDialog(QDialog):
    """Modal dialog for editing Screenshot AI settings."""

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self._config = config
        self.setWindowTitle("Cài đặt — Screenshot AI")
        self.setStyleSheet(APP_STYLESHEET)
        self.setMinimumWidth(540)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

        self._build_ui()

    def _build_hotkey_row(
        self,
        initial_text: str,
        placeholder: str,
        *,
        allow_clear: bool,
    ) -> tuple[QHBoxLayout, HotkeyRecorderEdit]:
        row = QHBoxLayout()
        row.setSpacing(6)

        recorder = HotkeyRecorderEdit(initial_text, placeholder=placeholder)
        recorder.recording_error.connect(self._on_hotkey_record_error)

        record_btn = QPushButton("⌨ Ghi phím")
        record_btn.setToolTip("Nhấn vào đây rồi bấm tổ hợp phím bất kỳ trên bàn phím")
        record_btn.clicked.connect(recorder.start_recording)

        manual_btn = QPushButton("✏️")
        manual_btn.setFixedWidth(36)
        manual_btn.setCheckable(True)
        manual_btn.setToolTip("Bật/tắt chế độ gõ tên phím thủ công (vd: Win+Shift+A)")
        manual_btn.toggled.connect(recorder.set_manual_mode)
        recorder.recording_state_changed.connect(
            lambda active, btn=manual_btn: btn.setChecked(False) if active and btn.isChecked() else None
        )

        row.addWidget(recorder, 1)
        row.addWidget(record_btn)
        row.addWidget(manual_btn)

        if allow_clear:
            clear_btn = QPushButton("✕")
            clear_btn.setFixedWidth(34)
            clear_btn.setToolTip("Xóa phím tắt này")
            clear_btn.clicked.connect(lambda: recorder.setText(""))
            row.addWidget(clear_btn)

        return row, recorder

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self._hotkey_feedback_label = QLabel(
            "Nhấn vào ô phím tắt (hoặc '⌨ Ghi phím') rồi bấm tổ hợp phím bất kỳ bạn muốn "
            "(vd: Ctrl+Alt+D, Shift+F8, PrintScreen, Ctrl+`)."
        )
        self._hotkey_feedback_label.setObjectName("MutedLabel")
        self._hotkey_feedback_label.setWordWrap(True)

        # Hotkey 1
        hotkey_row, self.hotkey_input = self._build_hotkey_row(
            self._config.hotkey,
            "Nhấn để chọn phím tắt chụp ảnh 1...",
            allow_clear=False,
        )
        form.addRow("Phím tắt chụp ảnh 1:", hotkey_row)

        # Hotkey 2
        sec_hotkey_row, self.secondary_hotkey_input = self._build_hotkey_row(
            self._config.secondary_hotkey,
            "Nhấn để chọn phím tắt chụp ảnh 2 (tùy chọn)...",
            allow_clear=True,
        )
        form.addRow("Phím tắt chụp ảnh 2:", sec_hotkey_row)

        # Hotkey for Text Translator
        trans_hotkey_row, self.translate_hotkey_input = self._build_hotkey_row(
            self._config.translate_hotkey,
            "Nhấn để chọn phím tắt mở Dịch văn bản (tùy chọn)...",
            allow_clear=True,
        )
        form.addRow("Phím tắt Dịch văn bản:", trans_hotkey_row)
        form.addRow("", self._hotkey_feedback_label)

        # Gemini API Key
        key_row = QHBoxLayout()
        self.api_key_input = QLineEdit(self._config.gemini_api_key)
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_input.setPlaceholderText("AIza... (hoặc đặt biến môi trường GEMINI_API_KEY)")

        self.toggle_key_btn = QPushButton("👁")
        self.toggle_key_btn.setFixedWidth(40)
        self.toggle_key_btn.setCheckable(True)
        self.toggle_key_btn.clicked.connect(self._toggle_api_key_visibility)

        key_row.addWidget(self.api_key_input, 1)
        key_row.addWidget(self.toggle_key_btn)
        form.addRow("Gemini API Key:", key_row)

        hint = QLabel(
            '<a href="https://aistudio.google.com/apikey" style="color:#38BDF8;">'
            "Lấy Gemini API Key tại Google AI Studio</a>"
        )
        hint.setOpenExternalLinks(True)
        hint.setObjectName("MutedLabel")
        form.addRow("", hint)

        # Model
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.addItems(AVAILABLE_MODELS)
        self.model_combo.setCurrentText(self._config.gemini_model)
        form.addRow("Gemini Model:", self.model_combo)

        # OCR Mode
        self.ocr_combo = QComboBox()
        for key, desc in OCR_MODES.items():
            self.ocr_combo.addItem(desc, key)
        idx = self.ocr_combo.findData(self._config.ocr_mode)
        if idx >= 0:
            self.ocr_combo.setCurrentIndex(idx)
        form.addRow("Chế độ Image to Text:", self.ocr_combo)

        # Response Language
        self.lang_combo = QComboBox()
        self.lang_combo.setEditable(True)
        self.lang_combo.addItems(["Tiếng Việt", "English", "Ngôn ngữ giống câu hỏi"])
        self.lang_combo.setCurrentText(self._config.response_language)
        form.addRow("Ngôn ngữ Gemini:", self.lang_combo)

        # Windows Startup
        self.startup_checkbox = QCheckBox("Tự động mở cùng Windows (chạy ngầm ở khay hệ thống)")
        self.startup_checkbox.setChecked(is_startup_enabled())
        form.addRow("Khởi động:", self.startup_checkbox)

        # GitHub Auto-Update
        self.github_repo_input = QLineEdit(self._config.effective_github_repo())
        self.github_repo_input.setPlaceholderText("vd: ten-tai-khoan/screenshot-ai (hoặc link GitHub)")
        form.addRow("GitHub Repo cập nhật:", self.github_repo_input)

        self.auto_update_checkbox = QCheckBox("Tự động kiểm tra bản mới trên GitHub khi mở app")
        self.auto_update_checkbox.setChecked(self._config.auto_check_updates)
        form.addRow("Cập nhật:", self.auto_update_checkbox)

        root.addLayout(form)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = QPushButton("Hủy")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("💾 Lưu cài đặt")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        root.addLayout(btn_row)

    def _on_hotkey_record_error(self, message: str) -> None:
        if message:
            self._hotkey_feedback_label.setText(f"⚠️ {message}")
            self._hotkey_feedback_label.setStyleSheet("color: #FCA5A5;")
        else:
            self._hotkey_feedback_label.setText(
                "Nhấn vào ô phím tắt (hoặc '⌨ Ghi phím') rồi bấm tổ hợp phím bất kỳ bạn muốn "
                "(vd: Ctrl+Alt+D, Shift+F8, PrintScreen, Ctrl+`)."
            )
            self._hotkey_feedback_label.setStyleSheet("")

    def _toggle_api_key_visibility(self) -> None:
        if self.toggle_key_btn.isChecked():
            self.api_key_input.setEchoMode(QLineEdit.EchoMode.Normal)
        else:
            self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)

    def _on_save(self) -> None:
        hotkey = self.hotkey_input.text().strip()
        secondary_hotkey = self.secondary_hotkey_input.text().strip()
        translate_hotkey = self.translate_hotkey_input.text().strip()

        try:
            parsed_capture = parse_hotkey(hotkey)
        except ValueError as exc:
            QMessageBox.warning(self, "Phím tắt chụp ảnh 1 không hợp lệ", str(exc))
            return

        parsed_sec: tuple[int, int] | None = None
        if secondary_hotkey:
            try:
                parsed_sec = parse_hotkey(secondary_hotkey)
            except ValueError as exc:
                QMessageBox.warning(self, "Phím tắt chụp ảnh 2 không hợp lệ", str(exc))
                return
            if parsed_sec == parsed_capture:
                QMessageBox.warning(
                    self,
                    "Trùng phím tắt",
                    "Phím tắt chụp ảnh 2 không được trùng với Phím tắt chụp ảnh 1.",
                )
                return

        if translate_hotkey:
            try:
                parsed_trans = parse_hotkey(translate_hotkey)
            except ValueError as exc:
                QMessageBox.warning(self, "Phím tắt Dịch văn bản không hợp lệ", str(exc))
                return
            if parsed_trans == parsed_capture or (parsed_sec is not None and parsed_trans == parsed_sec):
                QMessageBox.warning(
                    self,
                    "Trùng phím tắt",
                    "Phím tắt Dịch văn bản không được trùng với phím tắt chụp ảnh.",
                )
                return

        model = self.model_combo.currentText().strip()
        if not model:
            QMessageBox.warning(self, "Model không hợp lệ", "Vui lòng chọn hoặc nhập tên model Gemini.")
            return

        repo_raw = self.github_repo_input.text().strip()
        if repo_raw and not normalize_github_repo(repo_raw):
            QMessageBox.warning(
                self,
                "GitHub Repo không hợp lệ",
                "Vui lòng nhập đúng định dạng 'ten-tai-khoan/ten-repo' hoặc URL GitHub hợp lệ.",
            )
            return

        self.accept()

    def start_with_windows_enabled(self) -> bool:
        """Return whether auto-start with Windows is checked."""
        return self.startup_checkbox.isChecked()

    def build_config(self) -> AppConfig:
        """Return an AppConfig reflecting the dialog values."""
        repo_raw = self.github_repo_input.text().strip()
        normalized_repo = normalize_github_repo(repo_raw) if repo_raw else ""
        return AppConfig(
            hotkey=self.hotkey_input.text().strip(),
            secondary_hotkey=self.secondary_hotkey_input.text().strip(),
            translate_hotkey=self.translate_hotkey_input.text().strip(),
            gemini_api_key=self.api_key_input.text().strip(),
            gemini_model=self.model_combo.currentText().strip(),
            ocr_mode=self.ocr_combo.currentData(),
            ai_mode=self._config.ai_mode,
            response_language=self.lang_combo.currentText().strip() or "Tiếng Việt",
            github_repo=normalized_repo,
            auto_check_updates=self.auto_update_checkbox.isChecked(),
        )
