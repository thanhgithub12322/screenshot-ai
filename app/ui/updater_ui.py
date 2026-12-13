"""Qt UI coordinator and background workers for GitHub Releases updates."""

from __future__ import annotations

import logging
import os
import sys
import webbrowser
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import QMessageBox, QProgressDialog

from app.config import CONFIG_DIR
from app.startup import get_app_root, is_frozen
from app.updater import (
    UpdateInfo,
    check_for_update,
    download_update_zip,
    launch_windows_updater,
    prepare_staged_update,
)
from app.version import APP_VERSION


class _UpdateCheckWorker(QThread):
    """Run GitHub release check in a background thread."""

    completed = Signal(object)  # UpdateInfo | None
    failed = Signal(str)

    def __init__(self, repo: str, parent=None) -> None:
        super().__init__(parent)
        self._repo = repo

    def run(self) -> None:
        try:
            install_dir = get_app_root() if is_frozen() else None
            info = check_for_update(self._repo, current_version=APP_VERSION, install_dir=install_dir)
            self.completed.emit(info)
        except Exception as exc:
            self.failed.emit(str(exc))


class _UpdateDownloadWorker(QThread):
    """Download, verify SHA-256, and stage the release archive in a background thread."""

    progress = Signal(int, int)
    stage_changed = Signal(str)
    completed = Signal(str, str)
    failed = Signal(str)

    def __init__(self, update: UpdateInfo, parent=None) -> None:
        super().__init__(parent)
        self._update = update

    def run(self) -> None:
        try:
            zip_path = download_update_zip(
                self._update,
                progress_cb=lambda done, total: self.progress.emit(done, total),
            )
            self.stage_changed.emit(f"Đang giải nén & kiểm tra SHA-256 {self._update.tag_name}...")
            staging_dir = prepare_staged_update(zip_path, self._update)
            self.completed.emit(str(zip_path), str(staging_dir))
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateCoordinator(QObject):
    """Coordinates update checks, prompts, downloads, and app restart."""

    restart_requested = Signal()
    open_settings_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._check_worker: _UpdateCheckWorker | None = None
        self._download_worker: _UpdateDownloadWorker | None = None
        self._progress_dialog: QProgressDialog | None = None
        self._silent = False

    def is_busy(self) -> bool:
        """Return True if an update check or download is currently active."""
        checking = self._check_worker is not None and self._check_worker.isRunning()
        downloading = self._download_worker is not None and self._download_worker.isRunning()
        return checking or downloading

    def check_now(self, repo: str, silent: bool = False) -> None:
        """Start checking GitHub Releases for a newer version."""
        clean_repo = repo.strip()
        if not clean_repo:
            if not silent:
                reply = QMessageBox.question(
                    None,
                    "Chưa cấu hình GitHub Repo",
                    "Bạn chưa nhập GitHub Repo để kiểm tra cập nhật (vd: ten-tai-khoan/screenshot-ai).\n\n"
                    "Bạn có muốn mở Cài đặt để nhập ngay không?",
                )
                if reply == QMessageBox.StandardButton.Yes:
                    self.open_settings_requested.emit()
            return

        if self.is_busy():
            if not silent:
                QMessageBox.information(
                    None,
                    "Đang kiểm tra cập nhật",
                    "Quá trình kiểm tra hoặc tải bản cập nhật đang chạy, vui lòng đợi.",
                )
            return

        self._silent = silent
        worker = _UpdateCheckWorker(clean_repo, self)
        worker.completed.connect(self._on_check_completed)
        worker.failed.connect(self._on_check_failed)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(self._clear_check_worker)
        self._check_worker = worker
        worker.start()

    def _clear_check_worker(self) -> None:
        self._check_worker = None

    def _clear_download_worker(self) -> None:
        self._download_worker = None

    def _on_check_failed(self, error_msg: str) -> None:
        logging.warning("Update check failed: %s", error_msg)
        if not self._silent:
            QMessageBox.warning(None, "Không thể kiểm tra cập nhật", error_msg)

    def _on_check_completed(self, info: object) -> None:
        if info is None:
            if not self._silent:
                QMessageBox.information(
                    None,
                    "Đã là phiên bản mới nhất",
                    f"Bạn đang dùng phiên bản mới nhất (v{APP_VERSION}).",
                )
            return

        update: UpdateInfo = info
        notes_preview = update.release_notes.strip()
        if len(notes_preview) > 500:
            notes_preview = notes_preview[:500].rstrip() + "..."

        notes_block = f"\n\nGhi chú phiên bản:\n{notes_preview}" if notes_preview else ""

        if not is_frozen():
            reply = QMessageBox.question(
                None,
                "Có phiên bản mới",
                f"Đã có phiên bản {update.tag_name} (hiện tại v{APP_VERSION}).{notes_block}\n\n"
                "Bạn đang chạy từ mã nguồn (không phải bản .exe).\n"
                "Bạn có muốn mở trang GitHub Release trên trình duyệt không?",
            )
            if reply == QMessageBox.StandardButton.Yes:
                webbrowser.open(update.html_url)
            return

        size_mb = f" ({update.asset_size / (1024 * 1024):.1f} MB)" if update.asset_size > 0 else ""
        mode_note = " — cập nhật nhanh phần thay đổi" if update.is_incremental else ""
        reply = QMessageBox.question(
            None,
            "Có phiên bản mới",
            f"Đã có phiên bản {update.tag_name} (hiện tại v{APP_VERSION}).\n"
            f"Gói tải về: {update.asset_name}{size_mb}{mode_note}{notes_block}\n\n"
            "Bạn có muốn tải và tự động cập nhật ngay bây giờ không?\n"
            "(Ứng dụng sẽ tự đóng và mở lại phiên bản mới.)",
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._start_download(update)

    def _start_download(self, update: UpdateInfo) -> None:
        dialog = QProgressDialog(f"Đang tải {update.tag_name}...", None, 0, 100)
        dialog.setWindowTitle("Cập nhật Screenshot AI")
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setMinimumDuration(0)
        dialog.setValue(0)
        dialog.show()
        self._progress_dialog = dialog

        worker = _UpdateDownloadWorker(update, self)
        worker.progress.connect(self._on_download_progress)
        worker.stage_changed.connect(self._on_download_stage_changed)
        worker.completed.connect(self._on_download_completed)
        worker.failed.connect(self._on_download_failed)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(self._clear_download_worker)
        self._download_worker = worker
        worker.start()

    def _on_download_stage_changed(self, text: str) -> None:
        if self._progress_dialog is not None:
            self._progress_dialog.setLabelText(text)
            self._progress_dialog.setMaximum(0)

    def _on_download_progress(self, downloaded: int, total: int) -> None:
        if self._progress_dialog is None:
            return
        if total > 0:
            pct = max(0, min(100, int(downloaded * 100 / total)))
            self._progress_dialog.setMaximum(100)
            self._progress_dialog.setValue(pct)
        else:
            self._progress_dialog.setMaximum(0)

    def _close_progress_dialog(self) -> None:
        if self._progress_dialog is not None:
            self._progress_dialog.close()
            self._progress_dialog.deleteLater()
            self._progress_dialog = None

    def _on_download_failed(self, error_msg: str) -> None:
        self._close_progress_dialog()
        logging.warning("Update download failed: %s", error_msg)
        QMessageBox.warning(None, "Lỗi tải bản cập nhật", error_msg)

    def _on_download_completed(self, zip_path_str: str, staging_dir_str: str) -> None:
        self._close_progress_dialog()
        try:
            launch_windows_updater(
                zip_path=Path(zip_path_str),
                install_dir=get_app_root(),
                exe_name=Path(sys.executable).name,
                current_pid=os.getpid(),
                log_dir=CONFIG_DIR,
                staging_dir=Path(staging_dir_str),
            )
        except Exception as exc:
            logging.exception("Failed to launch updater")
            QMessageBox.warning(None, "Lỗi khởi chạy bộ cập nhật", str(exc))
            return

        self.restart_requested.emit()
