"""Screenshot AI application entry point."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QObject, QPoint, QTimer
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon, QWidget

from app.browser_paste import GoogleAiModePaster
from app.capture import capture_virtual_screen, pil_to_qpixmap
from app.config import CONFIG_DIR, AppConfig, load_config, save_config
from app.hotkey import GlobalHotkeyManager
from app.magnifier import SmoothMagnifierController
from app.mouse_wheel_hook import GlobalMouseWheelHook
from app.selection_grabber import SelectionTextGrabber
from app.startup import set_startup_enabled
from app.ui.annotations import save_pil_image_dialog
from app.ui.overlay import SelectionOverlay
from app.ui.quick_translate_popup import QuickTranslatePopup
from app.ui.result_window import ResultWindow
from app.ui.settings_dialog import SettingsDialog
from app.ui.translate_window import TranslateWindow
from app.ui.tray import TrayController, create_app_icon
from app.ui.updater_ui import UpdateCoordinator
from app.ui.window_utils import bring_window_to_front

_INSTANCE_SERVER_NAME = "screenshot_ai_instance_v1"


def _stop_existing_instance() -> None:
    """If an older instance is running, ask it to quit cleanly before taking over the hotkey."""
    socket = QLocalSocket()
    socket.connectToServer(_INSTANCE_SERVER_NAME)
    if not socket.waitForConnected(250):
        return
    socket.write(b"QUIT")
    socket.flush()
    socket.waitForBytesWritten(300)
    socket.waitForDisconnected(1200)
    socket.close()
    time.sleep(0.15)


class ScreenshotAIApp(QObject):
    """Coordinates global hotkey, tray icon, screenshot overlay, and result windows."""

    def __init__(self, qt_app: QApplication) -> None:
        super().__init__(qt_app)
        self._qt_app = qt_app
        self._config: AppConfig = load_config()
        self._overlay: SelectionOverlay | None = None
        self._retired_overlays: list[SelectionOverlay] = []
        self._result_windows: list[ResultWindow] = []
        self._translate_window: TranslateWindow | None = None
        self._quick_popup: QuickTranslatePopup | None = None
        self._selection_grabber = SelectionTextGrabber(self)
        self._selection_grabber.captured.connect(self._on_selection_captured)
        self._ai_paster = GoogleAiModePaster(self)
        self._ai_paster.completed.connect(self._on_ai_paste_status)
        self._ai_paster.timed_out.connect(self._on_ai_paste_timeout)

        self._instance_server = QLocalServer(self)
        self._instance_server.newConnection.connect(self._on_instance_message)
        QLocalServer.removeServer(_INSTANCE_SERVER_NAME)
        self._instance_server.listen(_INSTANCE_SERVER_NAME)

        self._hotkey_mgr = GlobalHotkeyManager(qt_app, hotkey_id=1)
        self._hotkey_mgr.triggered.connect(self.start_capture)

        self._secondary_hotkey_mgr = GlobalHotkeyManager(qt_app, hotkey_id=2)
        self._secondary_hotkey_mgr.triggered.connect(self.start_capture)

        self._translate_hotkey_mgr = GlobalHotkeyManager(qt_app, hotkey_id=3)
        self._translate_hotkey_mgr.triggered.connect(self.open_translator)

        self._selection_translate_hotkey_mgr = GlobalHotkeyManager(qt_app, hotkey_id=4)
        self._selection_translate_hotkey_mgr.triggered.connect(self.translate_selected_text)

        self._magnifier = SmoothMagnifierController(self._config, parent=self)
        self._magnifier_wheel_hook = GlobalMouseWheelHook(self)
        self._magnifier_wheel_hook.wheel_triggered.connect(self._magnifier.on_wheel)

        self._magnifier_toggle_hotkey_mgr = GlobalHotkeyManager(qt_app, hotkey_id=5)
        self._magnifier_toggle_hotkey_mgr.triggered.connect(self._magnifier.toggle)

        self._tray = TrayController(
            self._config.hotkey,
            secondary_hotkey_label=self._config.secondary_hotkey,
            translate_hotkey_label=self._config.translate_hotkey,
            selection_translate_hotkey_label=self._config.selection_translate_hotkey,
            magnifier_hotkey_label=self._effective_magnifier_hotkey_label(self._config),
            theme_key=self._config.ui_theme,
            parent=self,
        )
        self._qt_app.setWindowIcon(create_app_icon(self._config.ui_theme))
        self._tray.capture_requested.connect(self._start_capture_after_menu_close)
        self._tray.translate_requested.connect(self.open_translator)
        self._tray.magnifier_toggle_requested.connect(self._magnifier.toggle)
        self._tray.settings_requested.connect(self.open_settings)
        self._tray.check_update_requested.connect(self.check_for_updates)
        self._tray.quit_requested.connect(self.quit_app)
        self._magnifier.state_changed.connect(lambda active, _z: self._tray.set_magnifier_active(active))
        self._tray.show()

        self._updater = UpdateCoordinator(self)
        self._updater.open_settings_requested.connect(self.open_settings)
        self._updater.restart_requested.connect(self.quit_app)

        if self._config.auto_check_updates and self._config.effective_github_repo():
            QTimer.singleShot(
                4500,
                lambda: self._updater.check_now(self._config.effective_github_repo(), silent=True),
            )

        warnings: list[str] = []
        ok_primary, err_primary = self._hotkey_mgr.register(self._config.hotkey)
        if not ok_primary:
            warnings.append(err_primary)

        if self._config.secondary_hotkey.strip():
            ok_sec, err_sec = self._secondary_hotkey_mgr.register(self._config.secondary_hotkey)
            if not ok_sec:
                warnings.append(err_sec)

        if self._config.translate_hotkey.strip():
            ok_trans, err_trans = self._translate_hotkey_mgr.register(self._config.translate_hotkey)
            if not ok_trans:
                warnings.append(err_trans)

        if self._config.selection_translate_hotkey.strip():
            ok_sel, err_sel = self._selection_translate_hotkey_mgr.register(
                self._config.selection_translate_hotkey
            )
            if not ok_sel:
                warnings.append(err_sel)

        if self._config.magnifier_enabled and self._config.magnifier_scroll_hotkey.strip():
            ok_mag_scroll, err_mag_scroll = self._magnifier_wheel_hook.register(
                self._config.magnifier_scroll_hotkey
            )
            if not ok_mag_scroll:
                warnings.append(err_mag_scroll)

        if self._config.magnifier_enabled and self._config.magnifier_toggle_hotkey.strip():
            ok_mag_key, err_mag_key = self._magnifier_toggle_hotkey_mgr.register(
                self._config.magnifier_toggle_hotkey
            )
            if not ok_mag_key:
                warnings.append(err_mag_key)

        if not warnings:
            capture_combo = (
                f"{self._config.hotkey} / {self._config.secondary_hotkey}"
                if self._config.secondary_hotkey.strip()
                else self._config.hotkey
            )
            self._tray.showMessage(
                "Screenshot AI đã sẵn sàng",
                f"Nhấn {capture_combo} để chụp vùng màn hình (OCR, vẽ, check mã màu hoặc hỏi Gemini AI).",
                QSystemTrayIcon.MessageIcon.Information,
                3500,
            )
        else:
            self._tray.showMessage(
                "Cảnh báo phím tắt",
                "\n".join(warnings),
                QSystemTrayIcon.MessageIcon.Warning,
                5000,
            )

    def _start_capture_after_menu_close(self) -> None:
        """Wait briefly so the tray context menu disappears before grabbing the screen."""
        QTimer.singleShot(140, self.start_capture)

    def start_capture(self) -> None:
        """Freeze the desktop and display the selection overlay."""
        if self._overlay is not None:
            self._overlay.activateWindow()
            return

        # Capture while the fullscreen magnifier transform is still applied so
        # the selection overlay shows the same zoomed view the user is looking at.
        snapshot = capture_virtual_screen()
        if self._magnifier.is_active():
            self._magnifier.reset(immediate=True)
            self._qt_app.processEvents()

        overlay = SelectionOverlay(snapshot, theme_key=self._config.ui_theme)
        overlay.ocr_requested.connect(self._handle_ocr)
        overlay.translate_requested.connect(self._handle_translate)
        overlay.ocr_translate_requested.connect(self._handle_ocr_translate)
        overlay.rewrite_tests_requested.connect(self._handle_rewrite_tests)
        overlay.google_ai_requested.connect(self._handle_google_ai)
        overlay.ai_requested.connect(self._handle_ai)
        overlay.copy_image_requested.connect(self._handle_copy_image)
        overlay.save_image_requested.connect(self._handle_save_image)
        overlay.cancelled.connect(self._retire_overlay)

        self._overlay = overlay
        overlay.show_overlay()

    def _retire_overlay(self) -> None:
        """Keep the overlay Python reference alive until Qt finishes deleteLater()."""
        overlay = self._overlay
        if overlay is None:
            return
        self._overlay = None
        self._retired_overlays.append(overlay)
        overlay.destroyed.connect(lambda _obj=None, o=overlay: self._drop_retired_overlay(o))

    def _drop_retired_overlay(self, overlay: SelectionOverlay) -> None:
        if overlay in self._retired_overlays:
            self._retired_overlays.remove(overlay)

    def _create_result_window(self, image: Image.Image) -> ResultWindow:
        win = ResultWindow(image=image, config=self._config)
        win.open_settings_requested.connect(self.open_settings)
        win.recapture_requested.connect(self._start_capture_after_menu_close)
        win.destroyed.connect(lambda _obj=None, w=win: self._remove_window(w))
        self._result_windows.append(win)
        bring_window_to_front(win, keep_on_top=win._pinned)
        return win

    def _remove_window(self, win: ResultWindow) -> None:
        if win in self._result_windows:
            self._result_windows.remove(win)

    def _handle_ocr(self, image: Image.Image) -> None:
        self._retire_overlay()
        win = self._create_result_window(image)
        win.start_ocr()

    def _handle_translate(self, image: Image.Image) -> None:
        self._retire_overlay()
        win = self._create_result_window(image)
        win.start_translate_en_vi()

    def _handle_ocr_translate(self, image: Image.Image, mode: str) -> None:
        self._retire_overlay()
        win = self._create_result_window(image)
        win.start_ocr_and_translate(mode, force_ocr=True)

    def _handle_rewrite_tests(self, image: Image.Image) -> None:
        self._retire_overlay()
        win = self._create_result_window(image)
        win.start_rewrite_tests()

    def _handle_google_ai(self, image: Image.Image, prompt: str = "") -> None:
        self._retire_overlay()
        QTimer.singleShot(60, lambda img=image, q=prompt: self._ai_paster.start(img, q))

    def _handle_ai(self, image: Image.Image, prompt: str) -> None:
        self._retire_overlay()
        win = self._create_result_window(image)
        win.start_ai_question(prompt)

    def _on_ai_paste_status(self, message: str) -> None:
        self._tray.showMessage(
            "Google AI Mode",
            message,
            QSystemTrayIcon.MessageIcon.Information,
            3000,
        )

    def _on_ai_paste_timeout(self, message: str) -> None:
        self._tray.showMessage(
            "Google AI Mode",
            message,
            QSystemTrayIcon.MessageIcon.Warning,
            4000,
        )

    def _handle_copy_image(self, image: Image.Image) -> None:
        self._retire_overlay()
        QGuiApplication.clipboard().setPixmap(pil_to_qpixmap(image))
        self._tray.showMessage(
            "Đã sao chép ảnh",
            "Vùng ảnh đã được lưu vào Clipboard.",
            QSystemTrayIcon.MessageIcon.Information,
            2000,
        )

    def _handle_save_image(self, image: Image.Image) -> None:
        self._retire_overlay()
        QTimer.singleShot(60, lambda img=image: self._prompt_save_image(img))

    def _prompt_save_image(self, image: Image.Image) -> None:
        saved = save_pil_image_dialog(None, image)
        if saved is not None:
            self._tray.showMessage(
                "Đã lưu ảnh",
                f"Ảnh đã được lưu tại: {saved}",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )

    def translate_selected_text(self) -> None:
        """Grab the currently highlighted text in the active app and popup smart translation."""
        if self._overlay is not None:
            return
        self._selection_grabber.grab(QCursor.pos())

    def _on_selection_captured(self, text: str, cursor_pos: QPoint) -> None:
        popup = self._quick_popup
        if popup is None:
            popup = QuickTranslatePopup(config=self._config)
            popup.destroyed.connect(lambda _obj=None: setattr(self, "_quick_popup", None))
            self._quick_popup = popup
        else:
            popup.update_config(self._config)
        popup.show_for_text(text, anchor_pos=cursor_pos)

    def open_translator(self) -> None:
        """Open or raise the standalone text translator window."""
        if self._translate_window is not None:
            bring_window_to_front(self._translate_window, keep_on_top=self._translate_window._pinned)
            self._translate_window.translator.source_edit.setFocus()
            return

        win = TranslateWindow(config=self._config)
        win.open_settings_requested.connect(self.open_settings)
        win.capture_requested.connect(self._start_capture_after_menu_close)
        win.destroyed.connect(lambda _obj=None: setattr(self, "_translate_window", None))
        self._translate_window = win
        bring_window_to_front(win, keep_on_top=win._pinned)
        win.translator.source_edit.setFocus()

    @staticmethod
    def _effective_magnifier_hotkey_label(cfg: AppConfig) -> str:
        if not cfg.magnifier_enabled:
            return ""
        parts = [p for p in (cfg.magnifier_scroll_hotkey.strip(), cfg.magnifier_toggle_hotkey.strip()) if p]
        return " / ".join(parts)

    def _apply_optional_hotkey_change(
        self,
        mgr: GlobalHotkeyManager,
        old_value: str,
        new_value: str,
        label: str,
    ) -> str:
        """Update an optional global hotkey, rolling back on registration failure."""
        if new_value == old_value:
            return new_value
        if new_value:
            ok, err = mgr.register(new_value)
            if not ok:
                QMessageBox.warning(None, f"Lỗi đăng ký {label}", err)
                if old_value:
                    mgr.register(old_value)
                else:
                    mgr.unregister()
                return old_value
        else:
            mgr.unregister()
        return new_value

    def open_settings(self) -> None:
        """Open the settings dialog and apply any changes."""
        sender = self.sender()
        parent_window = sender if isinstance(sender, QWidget) and sender.isWindow() else None
        dialog = SettingsDialog(self._config, parent=parent_window)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return

        new_config = dialog.build_config()
        if new_config.hotkey != self._config.hotkey:
            ok, err = self._hotkey_mgr.register(new_config.hotkey)
            if not ok:
                QMessageBox.warning(None, "Lỗi đăng ký phím tắt chụp ảnh 1", err)
                # Restore previous hotkey
                self._hotkey_mgr.register(self._config.hotkey)
                new_config.hotkey = self._config.hotkey

        new_config.secondary_hotkey = self._apply_optional_hotkey_change(
            self._secondary_hotkey_mgr,
            self._config.secondary_hotkey,
            new_config.secondary_hotkey,
            "phím tắt chụp ảnh 2",
        )
        new_config.translate_hotkey = self._apply_optional_hotkey_change(
            self._translate_hotkey_mgr,
            self._config.translate_hotkey,
            new_config.translate_hotkey,
            "phím tắt Dịch văn bản",
        )
        new_config.selection_translate_hotkey = self._apply_optional_hotkey_change(
            self._selection_translate_hotkey_mgr,
            self._config.selection_translate_hotkey,
            new_config.selection_translate_hotkey,
            "phím tắt Dịch chữ bôi đen",
        )

        if new_config.magnifier_enabled:
            target_scroll = new_config.magnifier_scroll_hotkey.strip()
            if target_scroll != self._config.magnifier_scroll_hotkey.strip() or not self._config.magnifier_enabled:
                if target_scroll:
                    ok_ms, err_ms = self._magnifier_wheel_hook.register(target_scroll)
                    if not ok_ms:
                        QMessageBox.warning(None, "Lỗi đăng ký phím cuộn phóng to", err_ms)
                        if self._config.magnifier_enabled and self._config.magnifier_scroll_hotkey.strip():
                            self._magnifier_wheel_hook.register(self._config.magnifier_scroll_hotkey)
                        else:
                            self._magnifier_wheel_hook.unregister()
                        new_config.magnifier_scroll_hotkey = self._config.magnifier_scroll_hotkey
                else:
                    self._magnifier_wheel_hook.unregister()

            target_mag_toggle = new_config.magnifier_toggle_hotkey.strip()
            old_mag_toggle = self._config.magnifier_toggle_hotkey.strip() if self._config.magnifier_enabled else ""
            new_config.magnifier_toggle_hotkey = self._apply_optional_hotkey_change(
                self._magnifier_toggle_hotkey_mgr,
                old_mag_toggle,
                target_mag_toggle,
                "phím Bật/tắt phóng to",
            )
        else:
            self._magnifier_wheel_hook.unregister()
            self._magnifier_toggle_hotkey_mgr.unregister()

        self._config = new_config
        save_config(self._config)
        startup_ok, startup_err = set_startup_enabled(dialog.start_with_windows_enabled())
        if not startup_ok and startup_err:
            QMessageBox.warning(None, "Lỗi khởi động cùng Windows", startup_err)
        self._magnifier.update_config(self._config)
        self._tray.update_hotkey_labels(
            self._config.hotkey,
            self._config.secondary_hotkey,
            self._config.translate_hotkey,
            self._config.selection_translate_hotkey,
            self._effective_magnifier_hotkey_label(self._config),
        )
        self._tray.update_theme(self._config.ui_theme)
        self._qt_app.setWindowIcon(create_app_icon(self._config.ui_theme))
        for win in self._result_windows:
            win.update_config(self._config)
        if self._translate_window is not None:
            self._translate_window.update_config(self._config)
        if self._quick_popup is not None:
            self._quick_popup.update_config(self._config)

    def check_for_updates(self) -> None:
        """Manually check GitHub Releases for a newer version."""
        self._updater.check_now(self._config.effective_github_repo(), silent=False)

    def _on_instance_message(self) -> None:
        conn = self._instance_server.nextPendingConnection()
        if conn is None:
            return
        if conn.waitForReadyRead(200):
            cmd = bytes(conn.readAll()).decode("utf-8", errors="ignore").strip().upper()
            if cmd == "QUIT":
                conn.disconnectFromServer()
                self.quit_app()
                return
        conn.close()

    def quit_app(self) -> None:
        """Clean up hotkeys and exit the application."""
        self._instance_server.close()
        self._selection_grabber.cancel()
        self._hotkey_mgr.dispose()
        self._secondary_hotkey_mgr.dispose()
        self._translate_hotkey_mgr.dispose()
        self._selection_translate_hotkey_mgr.dispose()
        self._magnifier_toggle_hotkey_mgr.dispose()
        self._magnifier_wheel_hook.dispose()
        self._magnifier.dispose()
        self._tray.hide()
        self._qt_app.quit()


def _configure_logging() -> None:
    """Write unhandled exceptions and diagnostics to ~/.screenshot_ai/app.log."""
    log_dir: Path = CONFIG_DIR
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=str(log_dir / "app.log"),
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        encoding="utf-8",
    )

    def _handle_exception(exc_type, exc_value, exc_tb) -> None:
        logging.exception("Unhandled exception", exc_info=(exc_type, exc_value, exc_tb))

    sys.excepthook = _handle_exception


def main(argv: list[str] | None = None) -> int:
    _configure_logging()
    parser = argparse.ArgumentParser(description="Screenshot AI desktop utility")
    parser.add_argument("--capture", action="store_true", help="Open screenshot selection immediately on launch")
    parser.add_argument("--translate", action="store_true", help="Open text translator window on launch")
    parser.add_argument("--settings", action="store_true", help="Open settings dialog on launch")
    args = parser.parse_args(argv)

    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName("Screenshot AI")
    qt_app.setWindowIcon(create_app_icon())
    qt_app.setQuitOnLastWindowClosed(False)

    _stop_existing_instance()
    controller = ScreenshotAIApp(qt_app)
    if args.settings:
        QTimer.singleShot(100, controller.open_settings)
    elif args.translate:
        QTimer.singleShot(100, controller.open_translator)
    elif args.capture:
        QTimer.singleShot(100, controller.start_capture)

    return qt_app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
