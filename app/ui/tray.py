"""System tray icon and menu for Screenshot AI."""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from app.config import DEFAULT_UI_THEME
from app.ui.styles import build_stylesheet, get_theme
from app.version import APP_VERSION


def create_app_icon(theme_key: str = DEFAULT_UI_THEME) -> QIcon:
    """Render a themed gradient icon for the system tray and app windows."""
    theme = get_theme(theme_key)
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Themed gradient rounded badge
    grad = QLinearGradient(4, 4, 60, 60)
    grad.setColorAt(0.0, QColor(theme.icon_grad[0]))
    grad.setColorAt(0.55, QColor(theme.icon_grad[1]))
    grad.setColorAt(1.0, QColor(theme.icon_grad[2]))
    painter.setPen(QPen(QColor(theme.icon_dot), 2.5))
    painter.setBrush(grad)
    painter.drawRoundedRect(QRect(4, 4, 56, 56), 16, 16)

    # Cute rounded viewfinder corners
    pen = QPen(QColor(theme.icon_dot), 4.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    # Top-left
    painter.drawLine(17, 25, 17, 17)
    painter.drawLine(17, 17, 25, 17)
    # Top-right
    painter.drawLine(39, 17, 47, 17)
    painter.drawLine(47, 17, 47, 25)
    # Bottom-left
    painter.drawLine(17, 39, 17, 47)
    painter.drawLine(17, 47, 25, 47)
    # Bottom-right
    painter.drawLine(39, 47, 47, 47)
    painter.drawLine(47, 47, 47, 39)

    # Center sparkle dot
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.icon_dot))
    painter.drawEllipse(26, 26, 12, 12)

    painter.end()
    return QIcon(pixmap)


class TrayController(QSystemTrayIcon):
    """System tray icon with quick actions for capture, translator, settings, and exit."""

    capture_requested = Signal()
    translate_requested = Signal()
    magnifier_toggle_requested = Signal()
    settings_requested = Signal()
    check_update_requested = Signal()
    quit_requested = Signal()

    def __init__(
        self,
        hotkey_label: str,
        secondary_hotkey_label: str = "Alt+Q",
        translate_hotkey_label: str = "",
        selection_translate_hotkey_label: str = "Alt+W",
        magnifier_hotkey_label: str = "Ctrl+Alt+Scroll",
        theme_key: str = DEFAULT_UI_THEME,
        parent=None,
    ) -> None:
        super().__init__(create_app_icon(theme_key), parent)
        self._menu = QMenu()
        self._menu.setStyleSheet(build_stylesheet(theme_key))
        self._capture_hotkey = hotkey_label
        self._secondary_hotkey = secondary_hotkey_label
        self._translate_hotkey = translate_hotkey_label
        self._selection_translate_hotkey = selection_translate_hotkey_label
        self._magnifier_hotkey = magnifier_hotkey_label
        self._magnifier_active = False

        self._capture_action = QAction("", self._menu)
        self._capture_action.triggered.connect(self.capture_requested.emit)

        self._translate_action = QAction("", self._menu)
        self._translate_action.triggered.connect(self.translate_requested.emit)

        self._magnifier_action = QAction("", self._menu)
        self._magnifier_action.triggered.connect(self.magnifier_toggle_requested.emit)

        self._settings_action = QAction("⚙️ Cài đặt (API Key, Phím tắt...)", self._menu)
        self._settings_action.triggered.connect(self.settings_requested.emit)

        self._update_action = QAction(f"🔄 Kiểm tra cập nhật (v{APP_VERSION})", self._menu)
        self._update_action.triggered.connect(self.check_update_requested.emit)

        self._quit_action = QAction("✕ Thoát", self._menu)
        self._quit_action.triggered.connect(self.quit_requested.emit)

        self._menu.addAction(self._capture_action)
        self._menu.addAction(self._translate_action)
        self._menu.addAction(self._magnifier_action)
        self._menu.addAction(self._settings_action)
        self._menu.addAction(self._update_action)
        self._menu.addSeparator()
        self._menu.addAction(self._quit_action)

        self.setContextMenu(self._menu)
        self.update_hotkey_labels(
            hotkey_label,
            secondary_hotkey_label,
            translate_hotkey_label,
            selection_translate_hotkey_label,
            magnifier_hotkey_label,
        )
        self.activated.connect(self._on_activated)

    def update_hotkey_label(self, hotkey_label: str) -> None:
        """Update capture menu item and tooltip when the primary capture hotkey changes."""
        self.update_hotkey_labels(
            hotkey_label,
            self._secondary_hotkey,
            self._translate_hotkey,
            self._selection_translate_hotkey,
            self._magnifier_hotkey,
        )

    def update_hotkey_labels(
        self,
        capture_hotkey: str,
        secondary_hotkey: str = "",
        translate_hotkey: str = "",
        selection_translate_hotkey: str = "",
        magnifier_hotkey: str = "",
    ) -> None:
        """Update menu items and tooltip when capture/translate/magnifier hotkeys change."""
        self._capture_hotkey = capture_hotkey
        self._secondary_hotkey = secondary_hotkey
        self._translate_hotkey = translate_hotkey
        self._selection_translate_hotkey = selection_translate_hotkey
        self._magnifier_hotkey = magnifier_hotkey
        capture_combo = f"{capture_hotkey} / {secondary_hotkey}" if secondary_hotkey else capture_hotkey
        self._capture_action.setText(f"📷 Chụp màn hình ({capture_combo})")
        if translate_hotkey:
            self._translate_action.setText(f"🌐 Dịch văn bản ({translate_hotkey})")
        else:
            self._translate_action.setText("🌐 Dịch văn bản (Anh ↔ Việt / Tự động)")
        self._refresh_magnifier_action()
        parts = [f"{capture_combo} để chụp"]
        if selection_translate_hotkey:
            parts.append(f"{selection_translate_hotkey} dịch chữ bôi đen")
        if magnifier_hotkey:
            parts.append(f"{magnifier_hotkey} phóng to")
        self.setToolTip("Screenshot AI — " + " | ".join(parts))

    def set_magnifier_active(self, active: bool) -> None:
        """Update the magnifier menu label when zoom state toggles."""
        self._magnifier_active = active
        self._refresh_magnifier_action()

    def _refresh_magnifier_action(self) -> None:
        suffix = f" ({self._magnifier_hotkey})" if self._magnifier_hotkey else ""
        if self._magnifier_active:
            self._magnifier_action.setText(f"🔍 Thu nhỏ về 1×{suffix}")
        else:
            self._magnifier_action.setText(f"🔍 Phóng to màn hình{suffix}")

    def update_theme(self, theme_key: str) -> None:
        """Apply ``theme_key`` to the tray icon and context menu."""
        self.setIcon(create_app_icon(theme_key))
        self._menu.setStyleSheet(build_stylesheet(theme_key))

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.capture_requested.emit()
