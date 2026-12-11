"""Settings dialog for hotkey, Gemini API key, model, and OCR engine."""

from __future__ import annotations

from PySide6.QtCore import Qt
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
)

from app.config import AVAILABLE_MODELS, OCR_MODES, AppConfig
from app.hotkey import parse_hotkey
from app.startup import is_startup_enabled
from app.ui.styles import APP_STYLESHEET
from app.updater import normalize_github_repo


class SettingsDialog(QDialog):
    """Modal dialog for editing Screenshot AI settings."""

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self._config = config
        self.setWindowTitle("Cài đặt — Screenshot AI")
        self.setStyleSheet(APP_STYLESHEET)
        self.setMinimumWidth(480)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        # Hotkey 1
        hotkey_row = QHBoxLayout()
        self.hotkey_input = QLineEdit(self._config.hotkey)
        self.hotkey_input.setPlaceholderText("Ví dụ: Ctrl+Shift+Q")
        preset_btn = QComboBox()
        preset_btn.addItems(["Chọn nhanh...", "Ctrl+Shift+Q", "Ctrl+Shift+S", "Alt+Shift+Q", "Ctrl+Alt+S"])
        preset_btn.currentTextChanged.connect(
            lambda text: self.hotkey_input.setText(text) if text != "Chọn nhanh..." else None
        )
        hotkey_row.addWidget(self.hotkey_input, 1)
        hotkey_row.addWidget(preset_btn)
        form.addRow("Phím tắt chụp ảnh 1:", hotkey_row)

        # Hotkey 2
        sec_hotkey_row = QHBoxLayout()
        self.secondary_hotkey_input = QLineEdit(self._config.secondary_hotkey)
        self.secondary_hotkey_input.setPlaceholderText("Ví dụ: Alt+Q (có thể để trống)")
        sec_preset_btn = QComboBox()
        sec_preset_btn.addItems(["Chọn nhanh...", "Alt+Q", "Alt+S", "Ctrl+Shift+X", ""])
        sec_preset_btn.currentTextChanged.connect(
            lambda text: self.secondary_hotkey_input.setText(text) if text != "Chọn nhanh..." else None
        )
        sec_hotkey_row.addWidget(self.secondary_hotkey_input, 1)
        sec_hotkey_row.addWidget(sec_preset_btn)
        form.addRow("Phím tắt chụp ảnh 2:", sec_hotkey_row)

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

    def _toggle_api_key_visibility(self) -> None:
        if self.toggle_key_btn.isChecked():
            self.api_key_input.setEchoMode(QLineEdit.EchoMode.Normal)
        else:
            self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)

    def _on_save(self) -> None:
        hotkey = self.hotkey_input.text().strip()
        secondary_hotkey = self.secondary_hotkey_input.text().strip()
        try:
            parsed_capture = parse_hotkey(hotkey)
        except ValueError as exc:
            QMessageBox.warning(self, "Phím tắt chụp ảnh 1 không hợp lệ", str(exc))
            return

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
            gemini_api_key=self.api_key_input.text().strip(),
            gemini_model=self.model_combo.currentText().strip(),
            ocr_mode=self.ocr_combo.currentData(),
            ai_mode=self._config.ai_mode,
            response_language=self.lang_combo.currentText().strip() or "Tiếng Việt",
            github_repo=normalized_repo,
            auto_check_updates=self.auto_update_checkbox.isChecked(),
        )
