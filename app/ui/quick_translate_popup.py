"""Instant floating popup window for smart selection translation (VI->EN, EN->VI, Other->VI)."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import (
    QComboBox,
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
from app.translate_service import TRANSLATION_MODES, TranslationResult, translate_text_smart
from app.ui.styles import apply_surface_depth, build_stylesheet
from app.ui.translate_window import expand_window_to_fit_text
from app.ui.window_utils import bring_window_to_front, resize_window_clamped, set_window_pinned


class _SmartTranslateWorker(QThread):
    """Background worker for smart language-aware translation."""

    finished_ok = Signal(int, object)  # request_id, TranslationResult
    failed = Signal(int, str)  # request_id, error_msg

    def __init__(
        self,
        request_id: int,
        text: str,
        api_key: str,
        model: str,
        engine: str,
    ) -> None:
        super().__init__()
        self._request_id = request_id
        self._text = text
        self._api_key = api_key
        self._model = model
        self._engine = engine

    def run(self) -> None:
        try:
            result = translate_text_smart(
                self._text,
                api_key=self._api_key,
                model=self._model,
                engine=self._engine,
            )
            self.finished_ok.emit(self._request_id, result)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(self._request_id, friendly_ai_error(exc))


def format_smart_direction_label(result: TranslationResult) -> str:
    """Build a concise Vietnamese direction badge from a smart translation result."""
    if result.mode == "vi_en":
        return "🇻🇳 Tiếng Việt → 🇬🇧 Tiếng Anh"
    if result.mode == "en_vi":
        return "🇬🇧 Tiếng Anh → 🇻🇳 Tiếng Việt"
    if result.detected_language:
        return f"🌐 {result.detected_language} → 🇻🇳 Tiếng Việt"
    return "✨ Tự động → 🇻🇳 Tiếng Việt"


class QuickTranslatePopup(QWidget):
    """Floating popup that displays smart translation immediately after pressing the hotkey."""

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("AppWindow")
        self._config = config
        self._pinned = False
        self._request_id = 0
        self._worker: _SmartTranslateWorker | None = None
        self._retired_workers: list[_SmartTranslateWorker] = []

        self.setWindowTitle("Dịch nhanh — Screenshot AI")
        self.apply_theme(self._config.ui_theme, result_font_size=self._config.effective_result_font_size())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowFlags(Qt.WindowType.Window)
        self.setMinimumSize(540, 340)
        init_w, init_h = self._config.effective_quick_popup_size()
        self.resize(init_w, init_h)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(9)

        # Top header bar
        header = QHBoxLayout()
        header.setSpacing(6)

        self.direction_badge = QLabel("✨ Sẵn sàng")
        self.direction_badge.setObjectName("InfoBadge")

        self.engine_badge = QLabel("—")
        self.engine_badge.setObjectName("BadgeLabel")

        self.engine_combo = QComboBox()
        self.engine_combo.addItem("⚙️ Tự động", "auto")
        self.engine_combo.addItem("✨ Gemini AI", "gemini")
        self.engine_combo.addItem("🌐 Google Dịch", "google_free")
        self.engine_combo.setToolTip("Chọn engine dịch (Tự động dùng Gemini nếu có API Key)")
        self.engine_combo.currentIndexChanged.connect(self._on_engine_changed)

        self.pin_btn = QPushButton("📌 Ghim")
        self.pin_btn.setObjectName("CompactBtn")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(False)
        self.pin_btn.setToolTip("Ghim popup luôn nổi trên các ứng dụng khác")
        self.pin_btn.clicked.connect(self._toggle_pin)

        self.close_btn = QPushButton("✕ Đóng")
        self.close_btn.setObjectName("CompactBtn")
        self.close_btn.setToolTip("Đóng popup (Esc)")
        self.close_btn.clicked.connect(self.close)

        header.addWidget(self.direction_badge)
        header.addWidget(self.engine_badge)
        header.addStretch(1)
        header.addWidget(self.engine_combo)
        header.addWidget(self.pin_btn)
        header.addWidget(self.close_btn)
        root.addLayout(header)

        # 50:50 split between original highlighted text and translated result
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(5)

        self.source_panel = QWidget()
        self.source_panel.setMinimumWidth(200)
        src_layout = QVBoxLayout(self.source_panel)
        src_layout.setContentsMargins(0, 0, 3, 0)
        src_layout.setSpacing(4)

        src_title = QLabel("Văn bản gốc:")
        src_title.setObjectName("SectionTitle")
        src_layout.addWidget(src_title)

        self.source_edit = QPlainTextEdit()
        self.source_edit.setPlaceholderText("Văn bản bôi đen sẽ hiển thị tại đây...")
        src_layout.addWidget(self.source_edit, 1)
        self.splitter.addWidget(self.source_panel)

        self.target_panel = QWidget()
        self.target_panel.setMinimumWidth(200)
        tgt_layout = QVBoxLayout(self.target_panel)
        tgt_layout.setContentsMargins(3, 0, 0, 0)
        tgt_layout.setSpacing(4)

        tgt_header = QHBoxLayout()
        tgt_header.setSpacing(6)
        tgt_title = QLabel("Bản dịch:")
        tgt_title.setObjectName("SectionTitle")
        self.focus_result_btn = QPushButton("⤢ Chỉ xem bản dịch")
        self.focus_result_btn.setObjectName("ChipBtn")
        self.focus_result_btn.setCheckable(True)
        self.focus_result_btn.toggled.connect(self._toggle_focus_result)
        tgt_header.addWidget(tgt_title)
        tgt_header.addStretch(1)
        tgt_header.addWidget(self.focus_result_btn)
        tgt_layout.addLayout(tgt_header)

        self.target_edit = QPlainTextEdit()
        self.target_edit.setReadOnly(True)
        self.target_edit.setPlaceholderText("Kết quả dịch sẽ hiển thị tại đây...")
        tgt_layout.addWidget(self.target_edit, 1)
        self.splitter.addWidget(self.target_panel)

        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([380, 380])
        root.addWidget(self.splitter, 1)

        # Footer action bar
        footer = QHBoxLayout()
        footer.setSpacing(6)
        self.status_label = QLabel("Sẵn sàng")
        self.status_label.setObjectName("MutedLabel")
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        self.retranslate_btn = QPushButton("🔄 Dịch lại")
        self.retranslate_btn.setObjectName("TranslateBtn")
        self.retranslate_btn.setMinimumHeight(32)
        self.retranslate_btn.clicked.connect(self.retranslate_current)

        self.copy_btn = QPushButton("📋 Copy bản dịch")
        self.copy_btn.setObjectName("PrimaryBtn")
        self.copy_btn.setMinimumHeight(32)
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self._copy_result)

        footer.addWidget(self.status_label, 1)
        footer.addWidget(self.retranslate_btn)
        footer.addWidget(self.copy_btn)
        root.addLayout(footer)

    def apply_theme(self, theme_key: str, *, result_font_size: int | None = None) -> None:
        """Apply ``theme_key`` and result font size to the popup window."""
        font_px = result_font_size if result_font_size is not None else self._config.effective_result_font_size()
        self.setStyleSheet(build_stylesheet(theme_key, result_font_size=font_px))
        apply_surface_depth(self, theme_key)

    def update_config(self, config: AppConfig) -> None:
        """Apply updated configuration to the popup."""
        prev_size = self._config.effective_quick_popup_size()
        self._config = config
        self.apply_theme(config.ui_theme, result_font_size=config.effective_result_font_size())
        new_size = config.effective_quick_popup_size()
        if new_size != prev_size:
            resize_window_clamped(self, new_size[0], new_size[1], min_width=480, min_height=320, center=False)

    def position_near(self, anchor_pos: QPoint | None) -> None:
        """Position the popup near ``anchor_pos`` while staying inside screen bounds."""
        screen_obj = (
            QGuiApplication.screenAt(anchor_pos) if anchor_pos is not None else None
        ) or QGuiApplication.primaryScreen()
        if screen_obj is None:
            return
        screen = screen_obj.availableGeometry()
        w = min(self.width(), max(480, screen.width() - 32))
        h = min(self.height(), max(320, screen.height() - 32))
        if w != self.width() or h != self.height():
            self.resize(w, h)

        if anchor_pos is None:
            x = screen.x() + (screen.width() - w) // 2
            y = screen.y() + (screen.height() - h) // 2
        else:
            x = anchor_pos.x() + 14
            y = anchor_pos.y() + 18
            if x + w > screen.right() - 12:
                x = max(screen.left() + 12, anchor_pos.x() - w - 12)
            if y + h > screen.bottom() - 12:
                y = max(screen.top() + 12, anchor_pos.y() - h - 12)
            x = max(screen.left() + 12, min(x, screen.right() - w - 12))
            y = max(screen.top() + 12, min(y, screen.bottom() - h - 12))

        self.move(x, y)

    def show_for_text(self, text: str, anchor_pos: QPoint | None = None) -> None:
        """Show popup immediately and translate ``text`` asynchronously."""
        clean = text.strip()
        self.position_near(anchor_pos)
        bring_window_to_front(self, keep_on_top=self._pinned)

        if not clean:
            self._request_id += 1
            self.source_edit.clear()
            self.target_edit.clear()
            self.copy_btn.setEnabled(False)
            self.direction_badge.setText("⚠️ Chưa có văn bản")
            self.engine_badge.setText("—")
            self.status_label.setText("Hãy bôi đen văn bản rồi nhấn phím tắt (hoặc dán vào ô bên trái).")
            self.source_edit.setFocus()
            return

        self.source_edit.setPlainText(clean)
        self.retranslate_current()

    def retranslate_current(self) -> None:
        """Run smart translation on the text currently in ``source_edit``."""
        text = self.source_edit.toPlainText().strip()
        if not text:
            self.status_label.setText("⚠️ Vui lòng nhập hoặc bôi đen văn bản cần dịch.")
            self.source_edit.setFocus()
            return

        self._request_id += 1
        req_id = self._request_id

        if self._worker is not None and self._worker.isRunning():
            old = self._worker
            self._retired_workers.append(old)
            old.finished.connect(lambda w=old: self._drop_retired_worker(w))

        engine = self.engine_combo.currentData() or "auto"
        self.direction_badge.setText("⏳ Đang nhận diện...")
        self.engine_badge.setText("Đang dịch...")
        self.target_edit.clear()
        self.target_edit.setPlaceholderText("⏳ Đang dịch nhanh...")
        self.copy_btn.setEnabled(False)
        self.status_label.setText("⏳ Đang nhận diện ngôn ngữ và dịch...")

        worker = _SmartTranslateWorker(
            request_id=req_id,
            text=text,
            api_key=self._config.effective_api_key(),
            model=self._config.gemini_model,
            engine=engine,
        )
        worker.finished_ok.connect(self._on_translate_done)
        worker.failed.connect(self._on_translate_error)
        self._worker = worker
        worker.start()

    def _drop_retired_worker(self, worker: _SmartTranslateWorker) -> None:
        if worker in self._retired_workers:
            self._retired_workers.remove(worker)

    def _on_engine_changed(self) -> None:
        if self.source_edit.toPlainText().strip():
            self.retranslate_current()

    def _on_translate_done(self, request_id: int, result: TranslationResult) -> None:
        if request_id != self._request_id:
            return
        self.target_edit.setPlaceholderText("Kết quả dịch sẽ hiển thị tại đây...")
        self.target_edit.setPlainText(result.translated_text)
        self.target_edit.verticalScrollBar().setValue(0)
        self.copy_btn.setEnabled(bool(result.translated_text))
        self.direction_badge.setText(format_smart_direction_label(result))
        self.engine_badge.setText(result.engine_label)
        mode_label = TRANSLATION_MODES.get(result.mode, {}).get("label", result.mode)
        self.status_label.setText(f"✓ Hoàn tất ({mode_label})")
        QTimer.singleShot(0, self, self.fit_result_without_scroll)

    def _on_translate_error(self, request_id: int, error_msg: str) -> None:
        if request_id != self._request_id:
            return
        self.direction_badge.setText("⚠️ Lỗi dịch")
        self.engine_badge.setText("Lỗi")
        self.status_label.setText("⚠️ Không thể dịch văn bản")
        self.target_edit.setPlainText(error_msg)
        self.copy_btn.setEnabled(bool(error_msg))

    def fit_result_without_scroll(self) -> None:
        """Auto-expand popup within screen bounds if translated text overflows."""
        if not self._config.result_auto_expand or not self.target_edit.toPlainText().strip():
            return
        expand_window_to_fit_text(
            self,
            self.target_edit,
            extra_padding=16,
            min_height=340,
            max_width_cap=max(1240, self.width()),
        )
        self.target_edit.verticalScrollBar().setValue(0)

    def _toggle_focus_result(self, checked: bool) -> None:
        self.source_panel.setVisible(not checked)
        self.focus_result_btn.setText("📖 Hiện văn bản gốc" if checked else "⤢ Chỉ xem bản dịch")
        QTimer.singleShot(0, self, self.fit_result_without_scroll)

    def _toggle_pin(self) -> None:
        self._pinned = self.pin_btn.isChecked()
        set_window_pinned(self, self._pinned)

    def _copy_result(self) -> None:
        text = self.target_edit.toPlainText()
        if not text:
            return
        QGuiApplication.clipboard().setText(text)
        self.copy_btn.setText("✓ Đã Copy!")
        self.copy_btn.setObjectName("SuccessBtn")
        self.copy_btn.style().unpolish(self.copy_btn)
        self.copy_btn.style().polish(self.copy_btn)

        def _restore() -> None:
            self.copy_btn.setText("📋 Copy bản dịch")
            self.copy_btn.setObjectName("PrimaryBtn")
            self.copy_btn.style().unpolish(self.copy_btn)
            self.copy_btn.style().polish(self.copy_btn)

        QTimer.singleShot(1500, self, _restore)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        for worker in [self._worker, *self._retired_workers]:
            if worker is not None and worker.isRunning():
                worker.wait(1500)
        super().closeEvent(event)
