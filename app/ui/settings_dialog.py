"""Settings dialog for custom hotkeys, Gemini API key, model, and OCR engine."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFocusEvent, QGuiApplication, QKeyEvent, QMouseEvent, QShowEvent, QWheelEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.config import (
    AVAILABLE_MODELS,
    DEFAULT_MAGNIFIER_MODE,
    DEFAULT_MAGNIFIER_SMOOTHNESS,
    DEFAULT_RESULT_SIZE_PRESET,
    DEFAULT_UI_THEME,
    MAGNIFIER_MODES,
    MAGNIFIER_SMOOTHNESS_PRESETS,
    MAX_MAGNIFIER_ZOOM,
    MAX_RESULT_FONT_SIZE,
    MAX_RESULT_WINDOW_HEIGHT,
    MAX_RESULT_WINDOW_WIDTH,
    MIN_MAGNIFIER_ZOOM,
    MIN_RESULT_FONT_SIZE,
    MIN_RESULT_WINDOW_HEIGHT,
    MIN_RESULT_WINDOW_WIDTH,
    OCR_MODES,
    RESULT_SIZE_PRESETS,
    SELECTION_TOOLBAR_ORIENTATIONS,
    AppConfig,
)
from app.hotkey import (
    format_qt_modifiers,
    format_scroll_hotkey_from_qt,
    normalize_scroll_hotkey,
    parse_hotkey,
    parse_scroll_hotkey,
    qt_key_to_hotkey_string,
)
from app.startup import is_startup_enabled
from app.ui.styles import THEME_PALETTES, apply_surface_depth, build_stylesheet, get_theme
from app.ui.window_utils import bring_window_to_front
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
        self.setStyleSheet("border: 2px solid #60A5FA; background-color: #EFF6FF;")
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
            self.setStyleSheet("border: 2px solid #8B5CF6; background-color: #F5F3FF;")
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


class ScrollHotkeyRecorderEdit(HotkeyRecorderEdit):
    """Line edit that captures modifier+mouse wheel combinations (e.g. Ctrl+Alt+Scroll)."""

    def __init__(self, initial_text: str = "", placeholder: str = "", parent: QWidget | None = None) -> None:
        super().__init__(initial_text, placeholder, parent)
        self.setToolTip(
            "Nhấn vào đây, giữ phím bổ trợ (vd Ctrl+Alt) rồi lăn con lăn chuột (ESC để hủy)"
        )

    def start_recording(self) -> None:
        super().start_recording()
        self.setPlaceholderText("Giữ Ctrl/Alt/Shift/Win rồi lăn chuột... (ESC để hủy)")

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if self._manual_mode or not self._recording:
            QLineEdit.keyPressEvent(self, event)
            return
        if event.key() == Qt.Key.Key_Escape and not event.modifiers():
            self.stop_recording(restore=True)
            self.recording_error.emit("")
            self.clearFocus()
            return
        mod_tokens = format_qt_modifiers(event.modifiers())
        super(HotkeyRecorderEdit, self).setText("+".join(mod_tokens) + "+Scroll..." if mod_tokens else "")

    def keyReleaseEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if not self._recording or self._manual_mode:
            QLineEdit.keyReleaseEvent(self, event)
            return
        mod_tokens = format_qt_modifiers(event.modifiers())
        super(HotkeyRecorderEdit, self).setText("+".join(mod_tokens) + "+Scroll..." if mod_tokens else "")

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        if not self._recording or self._manual_mode:
            super().wheelEvent(event)
            return
        event.accept()
        combo = format_scroll_hotkey_from_qt(event.modifiers())
        if combo is None:
            self.recording_error.emit(
                "Cần giữ ít nhất 1 phím bổ trợ (Ctrl, Alt, Shift hoặc Win) rồi lăn chuột."
            )
            return
        try:
            parse_scroll_hotkey(combo)
        except ValueError as exc:
            self.recording_error.emit(str(exc))
            return
        self.recording_error.emit("")
        self._saved_text = combo
        self.stop_recording(restore=False)
        super(HotkeyRecorderEdit, self).setText(combo)
        self.clearFocus()


class SettingsDialog(QDialog):
    """Modal dialog for editing Screenshot AI settings."""

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("AppWindow")
        self._config = config
        self._active_theme_key = config.ui_theme
        self._first_show = True
        self.setWindowTitle("Cài đặt — Screenshot AI")
        self.setMinimumWidth(640)

        self._build_ui()
        self.apply_theme(self._config.ui_theme)
        self._fit_dialog_to_screen()

    def _fit_dialog_to_screen(self) -> None:
        self.adjustSize()
        screen_obj = QGuiApplication.primaryScreen()
        if screen_obj is None:
            return
        avail = screen_obj.availableGeometry()
        content_hint = self._scroll_content.sizeHint()
        ideal_w = max(720, content_hint.width() + 60, self.sizeHint().width())
        ideal_h = max(self.sizeHint().height(), content_hint.height() + 84)
        target_w = min(ideal_w, max(640, avail.width() - 40))
        target_h = min(ideal_h, max(480, avail.height() - 48))
        self.resize(target_w, target_h)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        if self._first_show:
            self._first_show = False
            parent_pinned = bool(
                self.parentWidget() is not None
                and (self.parentWidget().windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
            )
            QTimer.singleShot(0, self, lambda: bring_window_to_front(self, keep_on_top=parent_pinned))

    def _build_hotkey_row(
        self,
        initial_text: str,
        placeholder: str,
        *,
        allow_clear: bool,
        scroll_mode: bool = False,
    ) -> tuple[QHBoxLayout, HotkeyRecorderEdit]:
        row = QHBoxLayout()
        row.setSpacing(6)

        if scroll_mode:
            recorder: HotkeyRecorderEdit = ScrollHotkeyRecorderEdit(initial_text, placeholder=placeholder)
            record_btn = QPushButton("🖱 Ghi cuộn")
            record_btn.setToolTip("Nhấn vào đây, giữ phím bổ trợ rồi lăn chuột")
            manual_tip = "Bật/tắt chế độ gõ thủ công (vd: Ctrl+Alt+Scroll)"
        else:
            recorder = HotkeyRecorderEdit(initial_text, placeholder=placeholder)
            record_btn = QPushButton("⌨ Ghi phím")
            record_btn.setToolTip("Nhấn vào đây rồi bấm tổ hợp phím bất kỳ trên bàn phím")
            manual_tip = "Bật/tắt chế độ gõ tên phím thủ công (vd: Win+Shift+A)"

        recorder.recording_error.connect(self._on_hotkey_record_error)
        record_btn.clicked.connect(recorder.start_recording)

        manual_btn = QPushButton("✏️")
        manual_btn.setFixedWidth(36)
        manual_btn.setCheckable(True)
        manual_btn.setToolTip(manual_tip)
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

    @staticmethod
    def _create_section_card(title_text: str) -> tuple[QFrame, QFormLayout]:
        card = QFrame()
        card.setObjectName("SectionCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(10)

        title = QLabel(title_text)
        title.setObjectName("SectionTitle")
        card_layout.addWidget(title)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        card_layout.addLayout(form)
        return card, form

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        content = QWidget()
        self._scroll_content = content
        cards_layout = QVBoxLayout(content)
        cards_layout.setContentsMargins(0, 0, 4, 0)
        cards_layout.setSpacing(12)

        # Card 1: Global Hotkeys
        hotkey_card, hotkey_form = self._create_section_card("⌨️ Phím tắt toàn cục")

        self._hotkey_feedback_label = QLabel(
            "Nhấn vào ô phím tắt (hoặc '⌨ Ghi phím') rồi bấm tổ hợp phím bất kỳ bạn muốn "
            "(vd: Ctrl+Alt+D, Shift+F8, PrintScreen, Ctrl+`)."
        )
        self._hotkey_feedback_label.setObjectName("MutedLabel")
        self._hotkey_feedback_label.setWordWrap(True)

        hotkey_row, self.hotkey_input = self._build_hotkey_row(
            self._config.hotkey,
            "Nhấn để chọn phím tắt chụp ảnh 1...",
            allow_clear=False,
        )
        hotkey_form.addRow("Chụp ảnh 1:", hotkey_row)

        sec_hotkey_row, self.secondary_hotkey_input = self._build_hotkey_row(
            self._config.secondary_hotkey,
            "Nhấn để chọn phím tắt chụp ảnh 2 (tùy chọn)...",
            allow_clear=True,
        )
        hotkey_form.addRow("Chụp ảnh 2:", sec_hotkey_row)

        trans_hotkey_row, self.translate_hotkey_input = self._build_hotkey_row(
            self._config.translate_hotkey,
            "Nhấn để chọn phím tắt mở Dịch văn bản (tùy chọn)...",
            allow_clear=True,
        )
        hotkey_form.addRow("Dịch văn bản:", trans_hotkey_row)

        sel_trans_hotkey_row, self.selection_translate_hotkey_input = self._build_hotkey_row(
            self._config.selection_translate_hotkey,
            "Nhấn để chọn phím tắt dịch chữ bôi đen (vd: Alt+W)...",
            allow_clear=True,
        )
        hotkey_form.addRow("Dịch chữ bôi đen:", sel_trans_hotkey_row)

        mag_scroll_row, self.magnifier_scroll_hotkey_input = self._build_hotkey_row(
            self._config.magnifier_scroll_hotkey,
            "Nhấn rồi giữ phím (vd Ctrl+Alt) + lăn chuột...",
            allow_clear=True,
            scroll_mode=True,
        )
        hotkey_form.addRow("Cuộn phóng to:", mag_scroll_row)

        mag_toggle_row, self.magnifier_toggle_hotkey_input = self._build_hotkey_row(
            self._config.magnifier_toggle_hotkey,
            "Phím bật/tắt nhanh kính lúp (tùy chọn, vd: Ctrl+Alt+Z)...",
            allow_clear=True,
        )
        hotkey_form.addRow("Bật/tắt phóng to:", mag_toggle_row)

        hotkey_form.addRow("", self._hotkey_feedback_label)
        cards_layout.addWidget(hotkey_card)

        # Card 2: AI & OCR
        ai_card, ai_form = self._create_section_card("🤖 Gemini AI & Nhận diện chữ (OCR)")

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
        ai_form.addRow("Gemini API Key:", key_row)

        hint = QLabel(
            f'<a href="https://aistudio.google.com/apikey" style="color:{get_theme(self._config.ui_theme).link_color};">'
            "Lấy Gemini API Key tại Google AI Studio</a>"
        )
        self._api_hint_label = hint
        hint.setOpenExternalLinks(True)
        hint.setObjectName("MutedLabel")
        ai_form.addRow("", hint)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.addItems(AVAILABLE_MODELS)
        self.model_combo.setCurrentText(self._config.gemini_model)
        ai_form.addRow("Gemini Model:", self.model_combo)

        self.ocr_combo = QComboBox()
        for key, desc in OCR_MODES.items():
            self.ocr_combo.addItem(desc, key)
        idx = self.ocr_combo.findData(self._config.ocr_mode)
        if idx >= 0:
            self.ocr_combo.setCurrentIndex(idx)
        ai_form.addRow("Chế độ Image to Text:", self.ocr_combo)

        self.lang_combo = QComboBox()
        self.lang_combo.setEditable(True)
        self.lang_combo.addItems(["Tiếng Việt", "English", "Ngôn ngữ giống câu hỏi"])
        self.lang_combo.setCurrentText(self._config.response_language)
        ai_form.addRow("Ngôn ngữ Gemini:", self.lang_combo)
        cards_layout.addWidget(ai_card)

        # Card 3: Theme & Result Display Size
        theme_card, theme_form = self._create_section_card("🎨 Giao diện & Kích thước hiển thị kết quả")

        theme_row = QHBoxLayout()
        theme_row.setSpacing(10)
        self.theme_combo = QComboBox()
        for key, palette in THEME_PALETTES.items():
            self.theme_combo.addItem(palette.name, key)
        t_idx = self.theme_combo.findData(self._config.ui_theme)
        if t_idx >= 0:
            self.theme_combo.setCurrentIndex(t_idx)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        theme_row.addWidget(self.theme_combo, 1)

        swatch_row = QHBoxLayout()
        swatch_row.setSpacing(5)
        self._theme_swatches: list[QLabel] = []
        for _ in range(5):
            dot = QLabel()
            dot.setFixedSize(20, 20)
            self._theme_swatches.append(dot)
            swatch_row.addWidget(dot)
        theme_row.addLayout(swatch_row)
        theme_form.addRow("Bảng màu:", theme_row)

        self.selection_toolbar_orientation_combo = QComboBox()
        for key, label in SELECTION_TOOLBAR_ORIENTATIONS.items():
            self.selection_toolbar_orientation_combo.addItem(label, key)
        orientation_idx = self.selection_toolbar_orientation_combo.findData(
            self._config.selection_toolbar_orientation
        )
        if orientation_idx >= 0:
            self.selection_toolbar_orientation_combo.setCurrentIndex(orientation_idx)
        theme_form.addRow("Bố cục nút chụp:", self.selection_toolbar_orientation_combo)

        self._theme_desc_label = QLabel()
        self._theme_desc_label.setObjectName("MutedLabel")
        self._theme_desc_label.setWordWrap(True)
        theme_form.addRow("", self._theme_desc_label)

        self.result_size_preset_combo = QComboBox()
        for key, (label, _w, _h) in RESULT_SIZE_PRESETS.items():
            self.result_size_preset_combo.addItem(label, key)
        p_idx = self.result_size_preset_combo.findData(self._config.result_size_preset)
        if p_idx >= 0:
            self.result_size_preset_combo.setCurrentIndex(p_idx)
        self.result_size_preset_combo.currentIndexChanged.connect(self._on_result_size_preset_changed)
        theme_form.addRow("Kích thước cửa sổ:", self.result_size_preset_combo)

        dim_row = QHBoxLayout()
        dim_row.setSpacing(8)
        init_w, init_h = self._config.effective_result_window_size()

        self.result_width_spin = QSpinBox()
        self.result_width_spin.setRange(MIN_RESULT_WINDOW_WIDTH, MAX_RESULT_WINDOW_WIDTH)
        self.result_width_spin.setSingleStep(20)
        self.result_width_spin.setSuffix(" px")
        self.result_width_spin.setValue(init_w)
        self.result_width_spin.setToolTip("Chiều rộng mặc định của cửa sổ kết quả / dịch")
        self.result_width_spin.valueChanged.connect(self._on_result_dimensions_changed)

        dim_x = QLabel("×")
        dim_x.setObjectName("MutedLabel")

        self.result_height_spin = QSpinBox()
        self.result_height_spin.setRange(MIN_RESULT_WINDOW_HEIGHT, MAX_RESULT_WINDOW_HEIGHT)
        self.result_height_spin.setSingleStep(20)
        self.result_height_spin.setSuffix(" px")
        self.result_height_spin.setValue(init_h)
        self.result_height_spin.setToolTip("Chiều cao mặc định của cửa sổ kết quả / dịch")
        self.result_height_spin.valueChanged.connect(self._on_result_dimensions_changed)

        dim_hint = QLabel("(Popup dịch nhanh tự tỉ lệ theo kích thước này)")
        dim_hint.setObjectName("MutedLabel")

        dim_row.addWidget(self.result_width_spin)
        dim_row.addWidget(dim_x)
        dim_row.addWidget(self.result_height_spin)
        dim_row.addWidget(dim_hint, 1)
        theme_form.addRow("Rộng × Cao (px):", dim_row)

        font_row = QHBoxLayout()
        font_row.setSpacing(10)
        self.result_font_spin = QSpinBox()
        self.result_font_spin.setRange(MIN_RESULT_FONT_SIZE, MAX_RESULT_FONT_SIZE)
        self.result_font_spin.setSingleStep(1)
        self.result_font_spin.setSuffix(" px")
        self.result_font_spin.setValue(self._config.effective_result_font_size())
        self.result_font_spin.setToolTip("Cỡ chữ hiển thị trong khung kết quả OCR, Gemini AI và Dịch")
        self.result_font_spin.valueChanged.connect(self._on_result_font_changed)

        self._font_preview_label = QLabel("Ví dụ chữ kết quả hiển thị (Sample Text 123)")
        self._update_font_preview(self.result_font_spin.value())

        font_row.addWidget(self.result_font_spin)
        font_row.addWidget(self._font_preview_label, 1)
        theme_form.addRow("Cỡ chữ kết quả:", font_row)

        self.auto_expand_checkbox = QCheckBox(
            "Tự động mở rộng cửa sổ nếu nội dung kết quả dài (trong giới hạn màn hình)"
        )
        self.auto_expand_checkbox.setChecked(self._config.result_auto_expand)
        theme_form.addRow("Tự giãn cửa sổ:", self.auto_expand_checkbox)
        cards_layout.addWidget(theme_card)

        # Card 3b: Smooth Magnifier
        mag_card, mag_form = self._create_section_card("🔍 Phóng to màn hình mượt mà (Smooth Magnifier)")

        self.magnifier_enabled_checkbox = QCheckBox(
            "Bật tính năng phóng to màn hình theo con trỏ chuột (Zoom siêu mượt)"
        )
        self.magnifier_enabled_checkbox.setChecked(self._config.magnifier_enabled)
        mag_form.addRow("Kích hoạt:", self.magnifier_enabled_checkbox)

        self.magnifier_mode_combo = QComboBox()
        for key, label in MAGNIFIER_MODES.items():
            self.magnifier_mode_combo.addItem(label, key)
        m_idx = self.magnifier_mode_combo.findData(self._config.magnifier_mode)
        if m_idx >= 0:
            self.magnifier_mode_combo.setCurrentIndex(m_idx)
        mag_form.addRow("Chế độ hiển thị:", self.magnifier_mode_combo)

        self.magnifier_smoothness_combo = QComboBox()
        for key, (label, _speed) in MAGNIFIER_SMOOTHNESS_PRESETS.items():
            self.magnifier_smoothness_combo.addItem(label, key)
        s_idx = self.magnifier_smoothness_combo.findData(self._config.magnifier_smoothness)
        if s_idx >= 0:
            self.magnifier_smoothness_combo.setCurrentIndex(s_idx)
        mag_form.addRow("Độ mượt chuyển động:", self.magnifier_smoothness_combo)

        self.magnifier_zoom_spin = QDoubleSpinBox()
        self.magnifier_zoom_spin.setRange(MIN_MAGNIFIER_ZOOM, MAX_MAGNIFIER_ZOOM)
        self.magnifier_zoom_spin.setSingleStep(0.25)
        self.magnifier_zoom_spin.setDecimals(2)
        self.magnifier_zoom_spin.setSuffix(" ×")
        self.magnifier_zoom_spin.setValue(self._config.effective_magnifier_zoom())
        self.magnifier_zoom_spin.setToolTip("Mức phóng to mặc định khi bấm phím tắt Bật/tắt nhanh hoặc chọn từ khay hệ thống")
        mag_form.addRow("Mức zoom mặc định:", self.magnifier_zoom_spin)

        self.magnifier_smoothing_checkbox = QCheckBox(
            "Làm mịn ảnh khi phóng to (Bật = mượt cho chữ & ảnh, Tắt = sắc nét từng pixel)"
        )
        self.magnifier_smoothing_checkbox.setChecked(self._config.magnifier_bitmap_smoothing)
        mag_form.addRow("Lọc ảnh:", self.magnifier_smoothing_checkbox)
        cards_layout.addWidget(mag_card)

        # Card 4: System & Updates
        sys_card, sys_form = self._create_section_card("⚙️ Hệ thống & Cập nhật")

        self.startup_checkbox = QCheckBox("Tự động mở cùng Windows (chạy ngầm ở khay hệ thống)")
        self.startup_checkbox.setChecked(is_startup_enabled())
        sys_form.addRow("Khởi động:", self.startup_checkbox)

        self.github_repo_input = QLineEdit(self._config.effective_github_repo())
        self.github_repo_input.setPlaceholderText("vd: ten-tai-khoan/screenshot-ai (hoặc link GitHub)")
        sys_form.addRow("GitHub Repo cập nhật:", self.github_repo_input)

        self.auto_update_checkbox = QCheckBox("Tự động kiểm tra bản mới trên GitHub khi mở app")
        self.auto_update_checkbox.setChecked(self._config.auto_check_updates)
        sys_form.addRow("Cập nhật:", self.auto_update_checkbox)
        cards_layout.addWidget(sys_card)
        cards_layout.addStretch(1)

        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)
        cancel_btn = QPushButton("Hủy")
        cancel_btn.setMinimumHeight(36)
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("💾 Lưu cài đặt")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.setMinimumHeight(36)
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        root.addLayout(btn_row)

    def apply_theme(self, theme_key: str) -> None:
        """Apply ``theme_key`` live to the settings dialog and update swatch previews."""
        theme = get_theme(theme_key)
        self._active_theme_key = theme.key
        self.setStyleSheet(build_stylesheet(theme.key))
        apply_surface_depth(self, theme.key)
        dot_border = "#475569" if theme.is_dark else "#CBD5E1"
        for dot, hex_code in zip(self._theme_swatches, theme.swatches):
            dot.setStyleSheet(
                f"background-color: {hex_code}; border: 1.5px solid {dot_border}; border-radius: 10px;"
            )
            dot.setToolTip(hex_code)
        self._theme_desc_label.setText(theme.description)
        self._api_hint_label.setText(
            f'<a href="https://aistudio.google.com/apikey" style="color:{theme.link_color};">'
            "Lấy Gemini API Key tại Google AI Studio</a>"
        )

    def _on_theme_changed(self) -> None:
        key = self.theme_combo.currentData() or DEFAULT_UI_THEME
        self.apply_theme(str(key))

    def _on_result_size_preset_changed(self) -> None:
        preset = str(self.result_size_preset_combo.currentData() or DEFAULT_RESULT_SIZE_PRESET)
        if preset in ("small", "medium", "large"):
            _, w, h = RESULT_SIZE_PRESETS[preset]
            self.result_width_spin.blockSignals(True)
            self.result_height_spin.blockSignals(True)
            self.result_width_spin.setValue(w)
            self.result_height_spin.setValue(h)
            self.result_width_spin.blockSignals(False)
            self.result_height_spin.blockSignals(False)

    def _on_result_dimensions_changed(self) -> None:
        preset = str(self.result_size_preset_combo.currentData() or DEFAULT_RESULT_SIZE_PRESET)
        cur_w = self.result_width_spin.value()
        cur_h = self.result_height_spin.value()
        if preset in ("small", "medium", "large"):
            _, pw, ph = RESULT_SIZE_PRESETS[preset]
            if (cur_w, cur_h) != (pw, ph):
                custom_idx = self.result_size_preset_combo.findData("custom")
                if custom_idx >= 0:
                    self.result_size_preset_combo.blockSignals(True)
                    self.result_size_preset_combo.setCurrentIndex(custom_idx)
                    self.result_size_preset_combo.blockSignals(False)

    def _update_font_preview(self, font_px: int) -> None:
        self._font_preview_label.setStyleSheet(f"font-size: {font_px}px; font-weight: 500;")

    def _on_result_font_changed(self, value: int) -> None:
        self._update_font_preview(value)

    def _on_hotkey_record_error(self, message: str) -> None:
        theme = get_theme(self._active_theme_key)
        if message:
            self._hotkey_feedback_label.setText(f"⚠️ {message}")
            self._hotkey_feedback_label.setStyleSheet(f"color: {theme.error_text};")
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
        selection_translate_hotkey = self.selection_translate_hotkey_input.text().strip()
        magnifier_scroll_hotkey = self.magnifier_scroll_hotkey_input.text().strip()
        magnifier_toggle_hotkey = self.magnifier_toggle_hotkey_input.text().strip()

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

        parsed_trans: tuple[int, int] | None = None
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

        parsed_sel: tuple[int, int] | None = None
        if selection_translate_hotkey:
            try:
                parsed_sel = parse_hotkey(selection_translate_hotkey)
            except ValueError as exc:
                QMessageBox.warning(self, "Phím tắt Dịch chữ bôi đen không hợp lệ", str(exc))
                return
            if (
                parsed_sel == parsed_capture
                or (parsed_sec is not None and parsed_sel == parsed_sec)
                or (parsed_trans is not None and parsed_sel == parsed_trans)
            ):
                QMessageBox.warning(
                    self,
                    "Trùng phím tắt",
                    "Phím tắt Dịch chữ bôi đen không được trùng với các phím tắt khác.",
                )
                return

        if magnifier_scroll_hotkey:
            try:
                parse_scroll_hotkey(magnifier_scroll_hotkey)
            except ValueError as exc:
                QMessageBox.warning(self, "Phím cuộn phóng to không hợp lệ", str(exc))
                return

        if magnifier_toggle_hotkey:
            try:
                parsed_mag = parse_hotkey(magnifier_toggle_hotkey)
            except ValueError as exc:
                QMessageBox.warning(self, "Phím bật/tắt phóng to không hợp lệ", str(exc))
                return
            if (
                parsed_mag == parsed_capture
                or (parsed_sec is not None and parsed_mag == parsed_sec)
                or (parsed_trans is not None and parsed_mag == parsed_trans)
                or (parsed_sel is not None and parsed_mag == parsed_sel)
            ):
                QMessageBox.warning(
                    self,
                    "Trùng phím tắt",
                    "Phím bật/tắt phóng to không được trùng với các phím tắt khác.",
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
        mag_scroll_raw = self.magnifier_scroll_hotkey_input.text().strip()
        mag_scroll_clean = normalize_scroll_hotkey(mag_scroll_raw) if mag_scroll_raw else ""
        return AppConfig(
            hotkey=self.hotkey_input.text().strip(),
            secondary_hotkey=self.secondary_hotkey_input.text().strip(),
            translate_hotkey=self.translate_hotkey_input.text().strip(),
            selection_translate_hotkey=self.selection_translate_hotkey_input.text().strip(),
            gemini_api_key=self.api_key_input.text().strip(),
            gemini_model=self.model_combo.currentText().strip(),
            ocr_mode=self.ocr_combo.currentData(),
            ai_mode=self._config.ai_mode,
            response_language=self.lang_combo.currentText().strip() or "Tiếng Việt",
            ui_theme=str(self.theme_combo.currentData() or DEFAULT_UI_THEME),
            result_size_preset=str(self.result_size_preset_combo.currentData() or DEFAULT_RESULT_SIZE_PRESET),
            result_window_width=self.result_width_spin.value(),
            result_window_height=self.result_height_spin.value(),
            result_auto_expand=self.auto_expand_checkbox.isChecked(),
            result_font_size=self.result_font_spin.value(),
            selection_toolbar_orientation=str(
                self.selection_toolbar_orientation_combo.currentData() or "vertical"
            ),
            magnifier_enabled=self.magnifier_enabled_checkbox.isChecked(),
            magnifier_scroll_hotkey=mag_scroll_clean,
            magnifier_toggle_hotkey=self.magnifier_toggle_hotkey_input.text().strip(),
            magnifier_mode=str(self.magnifier_mode_combo.currentData() or DEFAULT_MAGNIFIER_MODE),
            magnifier_smoothness=str(self.magnifier_smoothness_combo.currentData() or DEFAULT_MAGNIFIER_SMOOTHNESS),
            magnifier_default_zoom=round(self.magnifier_zoom_spin.value(), 2),
            magnifier_bitmap_smoothing=self.magnifier_smoothing_checkbox.isChecked(),
            github_repo=normalized_repo,
            auto_check_updates=self.auto_update_checkbox.isChecked(),
        )
