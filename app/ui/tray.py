"""System tray icon and menu for Screenshot AI."""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from app.version import APP_VERSION


def create_app_icon() -> QIcon:
    """Render a crisp vector icon for the system tray and app windows."""
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Rounded dark background badge
    painter.setPen(QPen(QColor("#38BDF8"), 3))
    painter.setBrush(QColor("#0F172A"))
    painter.drawRoundedRect(QRect(4, 4, 56, 56), 14, 14)

    # Viewfinder corners
    pen = QPen(QColor("#38BDF8"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    # Top-left
    painter.drawLine(16, 24, 16, 16)
    painter.drawLine(16, 16, 24, 16)
    # Top-right
    painter.drawLine(40, 16, 48, 16)
    painter.drawLine(48, 16, 48, 24)
    # Bottom-left
    painter.drawLine(16, 40, 16, 48)
    painter.drawLine(16, 48, 24, 48)
    # Bottom-right
    painter.drawLine(40, 48, 48, 48)
    painter.drawLine(48, 48, 48, 40)

    # AI sparkle center dot
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#A78BFA"))
    painter.drawEllipse(26, 26, 12, 12)

    painter.end()
    return QIcon(pixmap)


class TrayController(QSystemTrayIcon):
    """System tray icon with quick actions for capture, translator, settings, and exit."""

    capture_requested = Signal()
    translate_requested = Signal()
    settings_requested = Signal()
    check_update_requested = Signal()
    quit_requested = Signal()

    def __init__(
        self,
        hotkey_label: str,
        secondary_hotkey_label: str = "Alt+Q",
        translate_hotkey_label: str = "",
        parent=None,
    ) -> None:
        super().__init__(create_app_icon(), parent)
        self._menu = QMenu()
        self._capture_hotkey = hotkey_label
        self._secondary_hotkey = secondary_hotkey_label
        self._translate_hotkey = translate_hotkey_label

        self._capture_action = QAction("", self._menu)
        self._capture_action.triggered.connect(self.capture_requested.emit)

        self._translate_action = QAction("", self._menu)
        self._translate_action.triggered.connect(self.translate_requested.emit)

        self._settings_action = QAction("⚙️ Cài đặt (API Key, Phím tắt...)", self._menu)
        self._settings_action.triggered.connect(self.settings_requested.emit)

        self._update_action = QAction(f"🔄 Kiểm tra cập nhật (v{APP_VERSION})", self._menu)
        self._update_action.triggered.connect(self.check_update_requested.emit)

        self._quit_action = QAction("✕ Thoát", self._menu)
        self._quit_action.triggered.connect(self.quit_requested.emit)

        self._menu.addAction(self._capture_action)
        self._menu.addAction(self._translate_action)
        self._menu.addAction(self._settings_action)
        self._menu.addAction(self._update_action)
        self._menu.addSeparator()
        self._menu.addAction(self._quit_action)

        self.setContextMenu(self._menu)
        self.update_hotkey_labels(hotkey_label, secondary_hotkey_label, translate_hotkey_label)
        self.activated.connect(self._on_activated)

    def update_hotkey_label(self, hotkey_label: str) -> None:
        """Update capture menu item and tooltip when the primary capture hotkey changes."""
        self.update_hotkey_labels(hotkey_label, self._secondary_hotkey, self._translate_hotkey)

    def update_hotkey_labels(
        self,
        capture_hotkey: str,
        secondary_hotkey: str = "",
        translate_hotkey: str = "",
    ) -> None:
        """Update menu items and tooltip when capture/translate hotkeys change."""
        self._capture_hotkey = capture_hotkey
        self._secondary_hotkey = secondary_hotkey
        self._translate_hotkey = translate_hotkey
        capture_combo = f"{capture_hotkey} / {secondary_hotkey}" if secondary_hotkey else capture_hotkey
        self._capture_action.setText(f"📷 Chụp màn hình ({capture_combo})")
        if translate_hotkey:
            self._translate_action.setText(f"🌐 Dịch văn bản ({translate_hotkey})")
        else:
            self._translate_action.setText("🌐 Dịch văn bản (Anh ↔ Việt / Tự động)")
        self.setToolTip(f"Screenshot AI — Nhấn {capture_combo} để chụp màn hình")

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.capture_requested.emit()
