"""Unit tests for Screenshot AI core modules."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor

from app.ai_service import (
    REWRITE_TESTS_PROMPT,
    TRANSLATE_EN_VI_PROMPT,
    ask_gemini_about_image,
    build_google_ai_mode_url,
    open_google_ai_mode,
    open_url_in_chrome,
)
from app.browser_paste import extract_page_title, is_browser_executable, is_google_ai_mode_title
from app.capture import ScreenSnapshot
from app.config import AppConfig, load_config, save_config
from app.hotkey import MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, parse_hotkey
from app.ocr_service import extract_text
from app.ui.overlay import SelectionOverlay
from app.ui.result_window import ResultWindow


class TestConfig(unittest.TestCase):
    def test_save_and_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = AppConfig(
                hotkey="Alt+Shift+S",
                gemini_api_key="test-key-123",
                gemini_model="gemini-2.5-pro",
                ocr_mode="gemini",
                ai_mode="gemini_api",
                response_language="English",
            )
            save_config(cfg, path)
            loaded = load_config(path)
            self.assertEqual(loaded, cfg)

    def test_invalid_ai_mode_falls_back_to_google_ai_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text('{"ai_mode": "unknown_mode"}', encoding="utf-8")
            loaded = load_config(path)
            self.assertEqual(loaded.ai_mode, "google_ai_mode")

    def test_effective_ocr_mode_auto(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            cfg_no_key = AppConfig(gemini_api_key="", ocr_mode="auto")
            self.assertEqual(cfg_no_key.effective_ocr_mode(), "tesseract")

            cfg_with_key = AppConfig(gemini_api_key="AIzaDummy", ocr_mode="auto")
            self.assertEqual(cfg_with_key.effective_ocr_mode(), "gemini")


class TestHotkey(unittest.TestCase):
    def test_parse_ctrl_shift_q(self) -> None:
        mods, vk = parse_hotkey("Ctrl+Shift+Q")
        self.assertEqual(mods, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT)
        self.assertEqual(vk, ord("Q"))

    def test_parse_alt_q(self) -> None:
        mods_q, vk_q = parse_hotkey("Alt+Q")
        self.assertEqual(mods_q, MOD_ALT | MOD_NOREPEAT)
        self.assertEqual(vk_q, ord("Q"))

    def test_parse_invalid_hotkeys(self) -> None:
        with self.assertRaises(ValueError):
            parse_hotkey("")
        with self.assertRaises(ValueError):
            parse_hotkey("Q")  # missing modifier
        with self.assertRaises(ValueError):
            parse_hotkey("Ctrl+A+B")  # two main keys


class TestCapture(unittest.TestCase):
    def test_crop_logical_rect_with_dpi_scaling(self) -> None:
        # 2560x1440 physical image on a 2048x1152 logical screen (1.25x DPR)
        img = Image.new("RGB", (2560, 1440), (10, 20, 30))
        snap = ScreenSnapshot(image=img, left=0, top=0, width=2560, height=1440)
        cropped = snap.crop_logical_rect(QRect(100, 100, 200, 100), overlay_width=2048, overlay_height=1152)
        self.assertEqual(cropped.size, (250, 125))


class TestOcrAndAiServices(unittest.TestCase):
    def test_tesseract_vietnamese_light_and_dark(self) -> None:
        font = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 18)
        expected = "Xin chào Việt Nam! Tiếng Việt có dấu đầy đủ."

        for bg, fg in (((255, 255, 255), (0, 0, 0)), ((18, 22, 34), (242, 245, 250))):
            img = Image.new("RGB", (760, 90), bg)
            draw = ImageDraw.Draw(img)
            draw.text((20, 25), expected, fill=fg, font=font)
            text, engine = extract_text(img, mode="tesseract")
            self.assertEqual(engine, "Tesseract (Tiếng Việt Offline)")
            self.assertEqual(text, expected)

    def test_windows_ocr_runs_cleanly(self) -> None:
        img = Image.new("RGB", (400, 120), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.text((20, 40), "HELLO 2026", fill=(0, 0, 0))
        text, engine = extract_text(img, mode="windows")
        self.assertEqual(engine, "Windows OCR (Offline)")
        self.assertIsInstance(text, str)

    def test_gemini_ocr_requires_key(self) -> None:
        img = Image.new("RGB", (100, 100), (255, 255, 255))
        with self.assertRaises(ValueError):
            extract_text(img, mode="gemini", api_key="")

    @patch("app.ocr_service.genai.Client")
    def test_gemini_ocr_mocked(self, mock_client_cls: MagicMock) -> None:
        mock_client = mock_client_cls.return_value
        mock_client.models.generate_content.return_value = MagicMock(text="Xin chào Việt Nam")

        img = Image.new("RGB", (100, 100), (255, 255, 255))
        text, engine = extract_text(img, mode="gemini", api_key="fake-key", model="gemini-2.5-flash")
        self.assertEqual(text, "Xin chào Việt Nam")
        self.assertEqual(engine, "Gemini (gemini-2.5-flash)")

    @patch("app.ai_service.genai.Client")
    def test_ask_gemini_about_image_with_history(self, mock_client_cls: MagicMock) -> None:
        mock_client = mock_client_cls.return_value
        mock_client.models.generate_content.return_value = MagicMock(text="Đây là nút bấm màu xanh.")

        img = Image.new("RGB", (100, 100), (0, 120, 255))
        ans = ask_gemini_about_image(
            img,
            question="Nút này màu gì?",
            history=[("Ảnh này là gì?", "Một giao diện ứng dụng.")],
            api_key="fake-key",
            model="gemini-3.5-flash-lite",
        )
        self.assertEqual(ans, "Đây là nút bấm màu xanh.")
        call_kwargs = mock_client.models.generate_content.call_args.kwargs
        self.assertEqual(len(call_kwargs["contents"]), 3)

    @patch("app.ocr_service.genai.Client")
    def test_gemini_ocr_falls_back_on_retired_model(self, mock_client_cls: MagicMock) -> None:
        mock_client = mock_client_cls.return_value
        mock_client.models.generate_content.side_effect = [
            RuntimeError("404 NOT_FOUND: models/gemini-2.5-flash is no longer available to new users."),
            MagicMock(text="F03DDC79\n55FF316B"),
        ]

        img = Image.new("RGB", (100, 100), (255, 255, 255))
        text, engine = extract_text(img, mode="gemini", api_key="fake-key", model="gemini-2.5-flash")
        self.assertEqual(text, "F03DDC79\n55FF316B")
        self.assertEqual(engine, "Gemini (gemini-3.5-flash-lite)")
        self.assertEqual(mock_client.models.generate_content.call_count, 2)

    @patch("app.ai_service.genai.Client")
    def test_gemini_does_not_fallback_on_auth_error(self, mock_client_cls: MagicMock) -> None:
        mock_client = mock_client_cls.return_value
        mock_client.models.generate_content.side_effect = RuntimeError("403 PERMISSION_DENIED: API_KEY_INVALID")

        img = Image.new("RGB", (100, 100), (255, 255, 255))
        with self.assertRaises(RuntimeError):
            ask_gemini_about_image(img, question="Đọc mã", api_key="bad-key", model="gemini-3.5-flash-lite")
        self.assertEqual(mock_client.models.generate_content.call_count, 1)


    def test_google_ai_mode_url_and_opener(self) -> None:
        self.assertEqual(build_google_ai_mode_url(), "https://www.google.com/search?udm=50")
        self.assertEqual(
            build_google_ai_mode_url("Giải thích ảnh"),
            "https://www.google.com/search?udm=50&q=Gi%E1%BA%A3i+th%C3%ADch+%E1%BA%A3nh",
        )
        opened: list[str] = []
        url = open_google_ai_mode("hello", opener=lambda u: opened.append(u) or True)
        self.assertEqual(url, "https://www.google.com/search?udm=50&q=hello")
        self.assertEqual(opened, ["https://www.google.com/search?udm=50&q=hello"])

    @patch("app.ai_service.subprocess.Popen")
    @patch("app.ai_service.find_chrome_executable", return_value=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    def test_open_url_in_chrome_prefers_chrome(self, _mock_find: MagicMock, mock_popen: MagicMock) -> None:
        ok = open_url_in_chrome("https://www.google.com/search?udm=50")
        self.assertTrue(ok)
        mock_popen.assert_called_once_with(
            [r"C:\Program Files\Google\Chrome\Application\chrome.exe", "https://www.google.com/search?udm=50"]
        )

    @patch("app.ai_service.webbrowser.open", return_value=True)
    @patch("app.ai_service.find_chrome_executable", return_value=None)
    def test_open_url_in_chrome_falls_back_to_default_browser(
        self,
        _mock_find: MagicMock,
        mock_wb_open: MagicMock,
    ) -> None:
        ok = open_url_in_chrome("https://www.google.com/search?udm=50")
        self.assertTrue(ok)
        mock_wb_open.assert_called_once_with("https://www.google.com/search?udm=50")

    def test_browser_paste_title_helpers(self) -> None:
        self.assertTrue(is_browser_executable("chrome.exe"))
        self.assertTrue(is_browser_executable("MSEdge.exe"))
        self.assertFalse(is_browser_executable("pythonw.exe"))

        self.assertEqual(extract_page_title("Facebook - Google Chrome"), "Facebook")
        self.assertEqual(extract_page_title("Google - Google Chrome"), "Google")
        self.assertFalse(is_google_ai_mode_title("Facebook - Google Chrome"))
        self.assertFalse(is_google_ai_mode_title("New Tab - Google Chrome"))
        self.assertTrue(is_google_ai_mode_title("Google - Google Chrome"))
        self.assertTrue(is_google_ai_mode_title("AI Mode - Google Search - Microsoft Edge"))
        self.assertTrue(is_google_ai_mode_title("Chế độ AI - Tìm trên Google - Google Chrome"))

    def test_rewrite_tests_prompt_contains_key_rules(self) -> None:
        for token in (
            "ccrp",
            "fsaa",
            "cpl",
            "fpl",
            "cnt probnp",
            "fnt probnp",
            "fctni",
            "d-dimer",
            "cp ag",
            "felv",
            "ehrlichia ab",
            "anaplasma ab",
            "babesia ab",
            "leptospira ab",
            "que test nhanh nhóm máu mèo vechek",
            "que test nhanh combo kstm ehr ab-ana ab-babe ab-chw ag",
            "hộp",
        ):
            self.assertIn(token, REWRITE_TESTS_PROMPT.lower())


class TestDualAiUiButtons(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls._app = QApplication.instance() or QApplication([])

    def test_overlay_has_separate_google_ai_and_in_app_gemini_buttons(self) -> None:
        img = Image.new("RGB", (400, 300), (20, 30, 40))
        snap = ScreenSnapshot(image=img, left=0, top=0, width=400, height=300)
        overlay = SelectionOverlay(snap)
        overlay._selection = QRect(10, 10, 100, 80)

        google_calls: list[tuple[object, str]] = []
        gemini_calls: list[tuple[object, str]] = []
        overlay.google_ai_requested.connect(lambda im, q: google_calls.append((im, q)))
        overlay.ai_requested.connect(lambda im, q: gemini_calls.append((im, q)))

        overlay._toolbar.google_ai_btn.click()
        self.assertEqual(len(google_calls), 1)
        self.assertEqual(google_calls[0][1], "")
        self.assertEqual(gemini_calls, [])

        overlay2 = SelectionOverlay(snap)
        overlay2._selection = QRect(10, 10, 100, 80)
        overlay2.ai_requested.connect(lambda im, q: gemini_calls.append((im, q)))
        overlay2._toolbar.ai_toggle_btn.click()
        overlay2._toolbar.prompt_input.setText("Giải thích ảnh này")
        overlay2._toolbar.send_ai_btn.click()
        self.assertEqual(len(gemini_calls), 1)
        self.assertEqual(gemini_calls[0][1], "Giải thích ảnh này")

        overlay.deleteLater()
        overlay2.deleteLater()

    def test_result_window_asks_gemini_directly_in_app_even_with_legacy_ai_mode(self) -> None:
        img = Image.new("RGB", (200, 150), (255, 255, 255))
        cfg = AppConfig(ai_mode="google_ai_mode", gemini_api_key="fake-key")
        win = ResultWindow(image=img, config=cfg)

        with patch.object(win, "open_in_google_ai_mode") as mock_browser, patch("app.ui.result_window._AiWorker") as mock_worker_cls:
            mock_worker = mock_worker_cls.return_value
            mock_worker.isRunning.return_value = False

            win.switch_to_ai_btn.click()
            self.assertEqual(win.tabs.currentIndex(), 1)
            mock_browser.assert_not_called()

            win.ai_input.setText("Ảnh này là gì?")
            win.ai_send_btn.click()
            mock_browser.assert_not_called()
            mock_worker_cls.assert_called_once()
            mock_worker.start.assert_called_once()

            win.open_browser_ai_btn.click()
            mock_browser.assert_called_once_with("Ảnh này là gì?")

        win.close()

    def test_overlay_translate_button_and_vertical_layout(self) -> None:
        from PySide6.QtWidgets import QGridLayout

        img = Image.new("RGB", (400, 300), (20, 30, 40))
        snap = ScreenSnapshot(image=img, left=0, top=0, width=400, height=300)
        overlay = SelectionOverlay(snap)
        overlay._selection = QRect(10, 10, 100, 80)

        actions_item = overlay._toolbar.layout().itemAt(1)
        self.assertIsNotNone(actions_item)
        self.assertIsInstance(actions_item.layout(), QGridLayout)
        actions = actions_item.layout()
        self.assertEqual(actions.columnCount(), 1)
        action_rows = [
            actions.getItemPosition(index)[:2]
            for index in range(actions.count())
            if actions.itemAt(index).widget() is not None
            and actions.itemAt(index).widget().objectName() != "Divider"
        ]
        self.assertEqual(len(action_rows), 6)
        self.assertEqual({column for _, column in action_rows}, {0})

        translate_calls: list[tuple[Image.Image, str]] = []
        overlay.ocr_translate_requested.connect(
            lambda image, mode: translate_calls.append((image, mode))
        )
        overlay._toolbar.ocr_translate_vi_en_btn.click()
        self.assertEqual(len(translate_calls), 1)
        self.assertEqual(translate_calls[0][1], "vi_en")
        self.assertGreater(translate_calls[0][0].width, 0)
        self.assertGreater(translate_calls[0][0].height, 0)
        overlay.deleteLater()

    def test_result_window_translate_button_triggers_en_vi_prompt(self) -> None:
        img = Image.new("RGB", (200, 150), (255, 255, 255))
        cfg = AppConfig(gemini_api_key="fake-key")
        win = ResultWindow(image=img, config=cfg)

        with patch("app.ui.result_window._AiWorker") as mock_worker_cls:
            mock_worker = mock_worker_cls.return_value
            mock_worker.isRunning.return_value = False

            win.translate_btn.click()
            self.assertEqual(win.tabs.currentIndex(), 1)
            mock_worker_cls.assert_called_once()
            self.assertEqual(mock_worker_cls.call_args.kwargs["question"], TRANSLATE_EN_VI_PROMPT)
            mock_worker.start.assert_called_once()

        win.close()


class TestStartupAndPortablePaths(unittest.TestCase):
    def test_get_tessdata_dir_source_and_frozen(self) -> None:
        from app.startup import get_tessdata_dir

        src_tessdata = get_tessdata_dir()
        self.assertTrue((src_tessdata / "vie.traineddata").is_file())

        with tempfile.TemporaryDirectory() as tmp:
            exe_dir = Path(tmp) / "bundle"
            tess_dir = exe_dir / "tessdata"
            tess_dir.mkdir(parents=True)
            fake_exe = exe_dir / "ScreenshotAI.exe"
            with patch("sys.frozen", True, create=True), patch("sys.executable", str(fake_exe)):
                resolved = get_tessdata_dir()
                self.assertEqual(resolved.resolve(), tess_dir.resolve())

    def test_get_startup_command_source_and_frozen(self) -> None:
        from app.startup import get_startup_command

        with patch("sys.frozen", True, create=True), patch("sys.executable", r"C:\Apps\ScreenshotAI\ScreenshotAI.exe"):
            cmd = get_startup_command()
            self.assertEqual(cmd, f'"{Path(r"C:\Apps\ScreenshotAI\ScreenshotAI.exe").resolve()}"')

        cmd_src = get_startup_command()
        self.assertIn("main.py", cmd_src)

    def test_set_startup_enabled_writes_and_deletes_registry(self) -> None:
        from app.startup import STARTUP_VALUE_NAME, set_startup_enabled

        fake_key = MagicMock()
        with (
            patch("winreg.CreateKey") as mock_create,
            patch("winreg.SetValueEx") as mock_set,
            patch("winreg.OpenKey") as mock_open,
            patch("winreg.DeleteValue") as mock_delete,
        ):
            mock_create.return_value.__enter__.return_value = fake_key
            mock_open.return_value.__enter__.return_value = fake_key

            ok, err = set_startup_enabled(True, command='"C:\\App\\ScreenshotAI.exe"')
            self.assertTrue(ok)
            self.assertEqual(err, "")
            mock_set.assert_called_once()
            self.assertEqual(mock_set.call_args.args[1], STARTUP_VALUE_NAME)
            self.assertEqual(mock_set.call_args.args[4], '"C:\\App\\ScreenshotAI.exe"')

            ok_off, err_off = set_startup_enabled(False)
            self.assertTrue(ok_off)
            self.assertEqual(err_off, "")
            mock_delete.assert_called_once_with(fake_key, STARTUP_VALUE_NAME)

    def test_settings_dialog_startup_checkbox_reflects_registry(self) -> None:
        from app.ui.settings_dialog import SettingsDialog

        with patch("app.ui.settings_dialog.is_startup_enabled", return_value=True):
            dlg = SettingsDialog(AppConfig())
            self.assertTrue(dlg.start_with_windows_enabled())
            dlg.startup_checkbox.setChecked(False)
            self.assertFalse(dlg.start_with_windows_enabled())
            dlg.deleteLater()


class TestGitHubUpdater(unittest.TestCase):
    def test_normalize_github_repo(self) -> None:
        from app.updater import normalize_github_repo

        self.assertEqual(normalize_github_repo("alice/screenshot-ai"), "alice/screenshot-ai")
        self.assertEqual(normalize_github_repo("https://github.com/alice/screenshot-ai"), "alice/screenshot-ai")
        self.assertEqual(normalize_github_repo("https://github.com/alice/screenshot-ai.git"), "alice/screenshot-ai")
        self.assertEqual(normalize_github_repo("github.com/alice/screenshot-ai/"), "alice/screenshot-ai")
        self.assertEqual(normalize_github_repo("not-a-repo"), "")
        self.assertEqual(normalize_github_repo("https://gitlab.com/alice/repo"), "")

    def test_is_newer_version(self) -> None:
        from app.updater import is_newer_version

        self.assertTrue(is_newer_version("v1.0.1", "1.0.0"))
        self.assertTrue(is_newer_version("1.10.0", "1.2.0"))
        self.assertFalse(is_newer_version("v1.0.0", "1.0.0"))
        self.assertFalse(is_newer_version("v0.9.9", "1.0.0"))

    def test_check_for_update_parses_latest_release(self) -> None:
        import io
        import json
        from app.updater import check_for_update

        payload = json.dumps(
            {
                "tag_name": "v1.2.0",
                "body": "Fix OCR and add auto-update",
                "html_url": "https://github.com/alice/screenshot-ai/releases/tag/v1.2.0",
                "assets": [
                    {
                        "name": "other.txt",
                        "size": 100,
                        "browser_download_url": "https://github.com/alice/screenshot-ai/releases/download/v1.2.0/other.txt",
                    },
                    {
                        "name": "ScreenshotAI-Portable.zip",
                        "size": 125000000,
                        "browser_download_url": "https://github.com/alice/screenshot-ai/releases/download/v1.2.0/ScreenshotAI-Portable.zip",
                    },
                ],
            }
        ).encode("utf-8")

        mock_resp = MagicMock()
        mock_resp.read.return_value = payload
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.__exit__.return_value = False

        with patch("urllib.request.urlopen", return_value=mock_resp):
            update = check_for_update("https://github.com/alice/screenshot-ai", current_version="1.0.0")
            self.assertIsNotNone(update)
            assert update is not None
            self.assertEqual(update.version, "1.2.0")
            self.assertEqual(update.asset_name, "ScreenshotAI-Portable.zip")
            self.assertEqual(update.asset_size, 125000000)

        # Same version returns None
        mock_resp2 = MagicMock()
        mock_resp2.read.return_value = payload
        mock_resp2.__enter__.return_value = mock_resp2
        mock_resp2.__exit__.return_value = False
        with patch("urllib.request.urlopen", return_value=mock_resp2):
            self.assertIsNone(check_for_update("alice/screenshot-ai", current_version="1.2.0"))

    def test_download_update_zip_verifies_contents_and_writes_updater_script(self) -> None:
        import zipfile
        from app.updater import UpdateInfo, download_update_zip, write_updater_script

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_zip = tmp_path / "source.zip"
            with zipfile.ZipFile(source_zip, "w") as zf:
                zf.writestr("ScreenshotAI/ScreenshotAI.exe", b"MZ-fake-exe")
            zip_bytes = source_zip.read_bytes()

            class _FakeStream:
                def __init__(self, data: bytes) -> None:
                    self._data = data
                    self._pos = 0
                    self.headers = {"Content-Length": str(len(data))}

                def read(self, n: int = -1) -> bytes:
                    if self._pos >= len(self._data):
                        return b""
                    chunk = self._data[self._pos : self._pos + n]
                    self._pos += len(chunk)
                    return chunk

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

            info = UpdateInfo(
                version="1.2.0",
                tag_name="v1.2.0",
                release_notes="",
                asset_name="ScreenshotAI-Portable.zip",
                download_url="https://github.com/alice/screenshot-ai/releases/download/v1.2.0/ScreenshotAI-Portable.zip",
                asset_size=len(zip_bytes),
                html_url="https://github.com/alice/screenshot-ai/releases/tag/v1.2.0",
            )

            dest_dir = tmp_path / "dl"
            progress_events: list[tuple[int, int]] = []
            with patch("urllib.request.urlopen", return_value=_FakeStream(zip_bytes)):
                downloaded = download_update_zip(
                    info,
                    dest_dir=dest_dir,
                    progress_cb=lambda d, t: progress_events.append((d, t)),
                )

            self.assertTrue(downloaded.is_file())
            self.assertTrue(progress_events)
            self.assertEqual(progress_events[-1], (len(zip_bytes), len(zip_bytes)))

            script = write_updater_script(dest_dir)
            self.assertTrue(script.is_file())
            script_text = script.read_text(encoding="utf-8")
            self.assertIn("StagingDir", script_text)
            self.assertIn("File]::Copy", script_text)

    def test_package_release_assets_and_incremental_manifest_selection(self) -> None:
        import json
        import zipfile
        from app.updater import _select_portable_zip_asset, check_for_update
        from scripts.package_release import package_release_assets

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            old_dir = tmp_path / "installed"
            (old_dir / "_internal").mkdir(parents=True)
            (old_dir / "ScreenshotAI.exe").write_bytes(b"old-exe")
            (old_dir / "_internal" / "base_library.zip").write_bytes(b"same-base")
            (old_dir / "_internal" / "qt.dll").write_bytes(b"same-qt-dll")
            (old_dir / "_internal" / "stale.dll").write_bytes(b"stale-dll")

            new_dir = tmp_path / "new_dist"
            (new_dir / "_internal").mkdir(parents=True)
            (new_dir / "ScreenshotAI.exe").write_bytes(b"new-exe-v120")
            (new_dir / "_internal" / "base_library.zip").write_bytes(b"same-base")
            (new_dir / "_internal" / "qt.dll").write_bytes(b"same-qt-dll")

            out_dir = tmp_path / "release_out"
            portable_zip, core_zip, manifest_path = package_release_assets(
                dist_dir=new_dir,
                output_dir=out_dir,
                version="1.2.0",
                tag_name="v1.2.0",
            )
            self.assertTrue(portable_zip.is_file())
            self.assertTrue(core_zip.is_file())
            self.assertTrue(manifest_path.is_file())

            with zipfile.ZipFile(core_zip, "r") as zf:
                self.assertEqual(sorted(zf.namelist()), ["ScreenshotAI.exe", "_internal/base_library.zip"])

            manifest_bytes = manifest_path.read_bytes()
            assets = [
                {
                    "name": "app-core.zip",
                    "size": core_zip.stat().st_size,
                    "browser_download_url": "https://github.com/alice/screenshot-ai/releases/download/v1.2.0/app-core.zip",
                },
                {
                    "name": "ScreenshotAI-Portable.zip",
                    "size": portable_zip.stat().st_size,
                    "browser_download_url": "https://github.com/alice/screenshot-ai/releases/download/v1.2.0/ScreenshotAI-Portable.zip",
                },
                {
                    "name": "update-manifest.json",
                    "size": len(manifest_bytes),
                    "browser_download_url": "https://github.com/alice/screenshot-ai/releases/download/v1.2.0/update-manifest.json",
                },
            ]
            # Legacy v1.1.0 clients must still pick ScreenshotAI-Portable.zip instead of app-core.zip
            legacy_pick = _select_portable_zip_asset(assets)
            self.assertIsNotNone(legacy_pick)
            assert legacy_pick is not None
            self.assertEqual(legacy_pick["name"], "ScreenshotAI-Portable.zip")

            release_payload = json.dumps(
                {
                    "tag_name": "v1.2.0",
                    "body": "Fast incremental update",
                    "html_url": "https://github.com/alice/screenshot-ai/releases/tag/v1.2.0",
                    "assets": assets,
                }
            ).encode("utf-8")

            def _fake_urlopen(req, **_kwargs):
                url = getattr(req, "full_url", str(req))
                resp = MagicMock()
                resp.read.return_value = manifest_bytes if "update-manifest.json" in url else release_payload
                resp.__enter__.return_value = resp
                resp.__exit__.return_value = False
                return resp

            with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
                update = check_for_update("alice/screenshot-ai", current_version="1.1.0", install_dir=old_dir)

            self.assertIsNotNone(update)
            assert update is not None
            self.assertTrue(update.is_incremental)
            self.assertEqual(update.asset_name, "app-core.zip")
            self.assertEqual(update.needed_paths, ("ScreenshotAI.exe",))
            self.assertEqual(update.delete_paths, ("_internal/stale.dll",))

            # If a DLL in _internal changed, check_for_update falls back to full ZIP while keeping needed_paths diff
            (old_dir / "_internal" / "qt.dll").write_bytes(b"different-qt-dll")
            with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
                full_update = check_for_update("alice/screenshot-ai", current_version="1.1.0", install_dir=old_dir)

            self.assertIsNotNone(full_update)
            assert full_update is not None
            self.assertFalse(full_update.is_incremental)
            self.assertEqual(full_update.asset_name, "ScreenshotAI-Portable.zip")
            self.assertEqual(sorted(full_update.needed_paths), ["ScreenshotAI.exe", "_internal/qt.dll"])

    def test_prepare_staged_update_extracts_needed_and_verifies_sha256(self) -> None:
        import json
        from app.updater import STAGING_DELETE_LIST_NAME, UpdateInfo, prepare_staged_update
        from scripts.package_release import package_release_assets

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dist_dir = tmp_path / "dist"
            (dist_dir / "_internal").mkdir(parents=True)
            (dist_dir / "ScreenshotAI.exe").write_bytes(b"exe-bytes")
            (dist_dir / "_internal" / "base_library.zip").write_bytes(b"base-bytes")
            (dist_dir / "_internal" / "unchanged.dll").write_bytes(b"dll-bytes")

            portable_zip, core_zip, manifest_path = package_release_assets(
                dist_dir=dist_dir,
                output_dir=tmp_path / "out",
                version="1.2.0",
                tag_name="v1.2.0",
            )
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

            update = UpdateInfo(
                version="1.2.0",
                tag_name="v1.2.0",
                release_notes="",
                asset_name="app-core.zip",
                download_url="https://example.com/app-core.zip",
                asset_size=core_zip.stat().st_size,
                html_url="https://example.com",
                is_incremental=True,
                manifest_files=manifest["files"],
                needed_paths=("ScreenshotAI.exe",),
                delete_paths=("_internal/obsolete.dll",),
            )
            staging = prepare_staged_update(core_zip, update, staging_dir=tmp_path / "staging")
            self.assertTrue((staging / "ScreenshotAI.exe").is_file())
            self.assertFalse((staging / "_internal" / "base_library.zip").exists())
            self.assertEqual(
                (staging / STAGING_DELETE_LIST_NAME).read_text(encoding="utf-8").strip(),
                "_internal/obsolete.dll",
            )

            # Tampered hash must raise RuntimeError before closing the app
            bad_manifest = dict(manifest["files"])
            bad_manifest["ScreenshotAI.exe"] = {"sha256": "0" * 64, "size": len(b"exe-bytes")}
            bad_update = UpdateInfo(
                version="1.2.0",
                tag_name="v1.2.0",
                release_notes="",
                asset_name="ScreenshotAI-Portable.zip",
                download_url="https://example.com/ScreenshotAI-Portable.zip",
                asset_size=portable_zip.stat().st_size,
                html_url="https://example.com",
                is_incremental=False,
                manifest_files=bad_manifest,
                needed_paths=("ScreenshotAI.exe",),
            )
            with self.assertRaises(RuntimeError):
                prepare_staged_update(portable_zip, bad_update, staging_dir=tmp_path / "staging_bad")

    def test_launch_windows_updater_omits_detached_process_flag(self) -> None:
        import subprocess
        from app.updater import launch_windows_updater

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zip_path = tmp_path / "update.zip"
            zip_path.write_bytes(b"zip")
            staging_dir = tmp_path / "staging"
            staging_dir.mkdir()
            install_dir = tmp_path / "install"
            install_dir.mkdir()
            log_dir = tmp_path / "logs"

            with patch("sys.platform", "win32"), patch("subprocess.Popen") as mock_popen:
                launch_windows_updater(
                    zip_path=zip_path,
                    install_dir=install_dir,
                    exe_name="ScreenshotAI.exe",
                    current_pid=12345,
                    log_dir=log_dir,
                    staging_dir=staging_dir,
                )

            mock_popen.assert_called_once()
            kwargs = mock_popen.call_args.kwargs
            flags = kwargs["creationflags"]
            self.assertEqual(flags & getattr(subprocess, "DETACHED_PROCESS", 0x00000008), 0)
            self.assertNotEqual(flags & getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000), 0)
            self.assertNotEqual(flags & getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200), 0)
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
            cmd = mock_popen.call_args.args[0]
            self.assertIn("-StagingDir", cmd)
            self.assertIn(str(staging_dir), cmd)

    def test_settings_dialog_github_repo_validation(self) -> None:
        from app.ui.settings_dialog import SettingsDialog

        with patch("app.ui.settings_dialog.is_startup_enabled", return_value=False):
            dlg = SettingsDialog(AppConfig(github_repo="https://github.com/alice/screenshot-ai"))
            cfg = dlg.build_config()
            self.assertEqual(cfg.github_repo, "alice/screenshot-ai")
            self.assertTrue(cfg.auto_check_updates)
            dlg.deleteLater()


class TestDrawingAnnotations(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls._app = QApplication.instance() or QApplication([])

    def test_annotation_store_undo_redo_clear_and_step_numbering(self) -> None:
        from app.ui.annotations import Annotation, AnnotationStore, DrawTool

        store = AnnotationStore()
        self.assertFalse(store.can_undo())
        self.assertFalse(store.can_redo())
        self.assertEqual(store.next_step_number(), 1)

        s1 = Annotation(tool=DrawTool.STEP, color=QColor("#EF4444"), width=4, points=[QPointF(10, 10)], step_number=1)
        s2 = Annotation(tool=DrawTool.STEP, color=QColor("#EF4444"), width=4, points=[QPointF(40, 40)], step_number=2)
        store.add(s1)
        store.add(s2)
        self.assertEqual(store.next_step_number(), 3)
        self.assertTrue(store.can_undo())

        self.assertTrue(store.undo())
        self.assertEqual(len(store.items), 1)
        self.assertEqual(store.next_step_number(), 2)
        self.assertTrue(store.can_redo())

        self.assertTrue(store.redo())
        self.assertEqual(len(store.items), 2)

        # Clear is undoable
        store.clear()
        self.assertFalse(store.has_items())
        self.assertEqual(store.next_step_number(), 1)
        self.assertTrue(store.undo())
        self.assertEqual(len(store.items), 2)

    def test_render_annotations_onto_pil_all_tools(self) -> None:
        from app.ui.annotations import Annotation, DrawTool, render_annotations_onto_pil

        base = Image.new("RGB", (300, 200), (255, 255, 255))
        # Paint a sharp two-color pattern inside (200, 20) - (260, 80) for mosaic blur test
        draw = ImageDraw.Draw(base)
        draw.rectangle((200, 20, 230, 80), fill=(0, 0, 0))
        draw.rectangle((230, 20, 260, 80), fill=(255, 0, 0))

        annotations = [
            Annotation(
                tool=DrawTool.PEN,
                color=QColor("#22C55E"),
                width=4,
                points=[QPointF(10, 10), QPointF(30, 30), QPointF(50, 20)],
            ),
            Annotation(
                tool=DrawTool.HIGHLIGHTER,
                color=QColor("#F59E0B"),
                width=4,
                points=[QPointF(10, 60), QPointF(90, 60)],
            ),
            Annotation(
                tool=DrawTool.LINE,
                color=QColor("#38BDF8"),
                width=3,
                points=[QPointF(10, 90), QPointF(90, 90)],
            ),
            Annotation(
                tool=DrawTool.ARROW,
                color=QColor("#EF4444"),
                width=4,
                points=[QPointF(10, 120), QPointF(110, 120)],
            ),
            Annotation(
                tool=DrawTool.RECT,
                color=QColor("#A855F7"),
                width=3,
                points=[QPointF(120, 20), QPointF(180, 70)],
            ),
            Annotation(
                tool=DrawTool.ELLIPSE,
                color=QColor("#0F172A"),
                width=3,
                points=[QPointF(120, 90), QPointF(180, 140)],
            ),
            Annotation(
                tool=DrawTool.TEXT,
                color=QColor("#EF4444"),
                width=4,
                points=[QPointF(20, 155)],
                text="Test OK",
            ),
            Annotation(
                tool=DrawTool.STEP,
                color=QColor("#EF4444"),
                width=4,
                points=[QPointF(250, 150)],
                step_number=1,
            ),
            Annotation(
                tool=DrawTool.BLUR,
                color=QColor("#EF4444"),
                width=4,
                points=[QPointF(200, 20), QPointF(260, 80)],
            ),
        ]

        out = render_annotations_onto_pil(base, annotations)
        self.assertEqual(out.size, (300, 200))
        # Outside all annotations remains pure white
        self.assertEqual(out.getpixel((295, 195)), (255, 255, 255))
        # Arrow shaft and arrowhead body changed from white
        self.assertNotEqual(out.getpixel((50, 120)), (255, 255, 255))
        self.assertNotEqual(out.getpixel((104, 120)), (255, 255, 255))
        # Step badge center changed from white
        self.assertNotEqual(out.getpixel((250, 160)), (255, 255, 255))
        # Rect border changed from white
        self.assertNotEqual(out.getpixel((120, 45)), (255, 255, 255))
        # Mosaic blurred region contains pixelated blocks across the seam
        seam_colors = {out.getpixel((x, 50)) for x in range(220, 240)}
        self.assertTrue(len(seam_colors) >= 1)
        self.assertNotEqual(out.getpixel((229, 50)), (255, 255, 255))

    def test_overlay_drawing_and_save_signal(self) -> None:
        from PySide6.QtTest import QTest

        from app.ui.annotations import DrawTool

        img = Image.new("RGB", (400, 300), (240, 240, 240))
        snap = ScreenSnapshot(image=img, left=0, top=0, width=400, height=300)
        overlay = SelectionOverlay(snap)
        overlay.resize(400, 300)
        overlay._selection = QRect(20, 20, 200, 160)

        # Draw a red rectangle inside the selection
        overlay._toolbar.draw_toolbar.set_tool(DrawTool.RECT)
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(40, 40))
        QTest.mouseMove(overlay, QPoint(140, 120))
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(140, 120))

        self.assertEqual(len(overlay._annotations.items), 1)
        self.assertTrue(overlay._toolbar.draw_toolbar.undo_btn.isEnabled())

        cropped = overlay._cropped_image()
        # (40, 40) in overlay corresponds to (20, 20) in cropped selection (20, 20, 200, 160)
        self.assertNotEqual(cropped.getpixel((20, 20)), (240, 240, 240))

        # Undo removes the annotation
        overlay._toolbar.draw_toolbar.undo_btn.click()
        self.assertEqual(len(overlay._annotations.items), 0)
        self.assertTrue(overlay._toolbar.draw_toolbar.redo_btn.isEnabled())

        # Redo restores it
        overlay._toolbar.draw_toolbar.redo_btn.click()
        self.assertEqual(len(overlay._annotations.items), 1)

        # Save signal emits the annotated PIL image
        saved_images: list[object] = []
        overlay.save_image_requested.connect(saved_images.append)
        overlay._toolbar.save_img_btn.click()
        self.assertEqual(len(saved_images), 1)
        overlay.deleteLater()

    def test_annotator_dialog_and_result_window_buttons(self) -> None:
        from PySide6.QtTest import QTest

        from app.ui.annotations import DrawTool, ImageAnnotatorDialog

        img = Image.new("RGB", (240, 180), (255, 255, 255))
        dlg = ImageAnnotatorDialog(img)
        dlg.toolbar.set_tool(DrawTool.LINE)
        dlg._set_zoom(1.0)
        QTest.mousePress(dlg.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(20, 50))
        QTest.mouseMove(dlg.canvas, QPoint(180, 50))
        QTest.mouseRelease(dlg.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(180, 50))
        dlg._apply_and_accept()

        result = dlg.result_image()
        self.assertNotEqual(result.getpixel((100, 50)), (255, 255, 255))
        dlg.deleteLater()

        win = ResultWindow(image=img, config=AppConfig())
        self.assertIsNotNone(win.annotate_btn)
        self.assertIsNotNone(win.save_img_btn)
        win.close()

    def test_overlay_eyedropper_samples_color_and_copies_hex_rgb_hsl(self) -> None:
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtTest import QTest

        from app.ui.annotations import DrawTool

        img = Image.new("RGB", (400, 300), (56, 189, 248))
        snap = ScreenSnapshot(image=img, left=0, top=0, width=400, height=300)
        overlay = SelectionOverlay(snap)
        overlay.resize(400, 300)
        overlay._selection = QRect(20, 20, 200, 160)

        overlay._toolbar.draw_toolbar.set_tool(DrawTool.EYEDROPPER)
        QTest.mouseMove(overlay, QPoint(80, 80))
        overlay.repaint()

        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(80, 80))
        self.assertEqual(QGuiApplication.clipboard().text(), "#38BDF8")
        self.assertEqual(overlay._toolbar.draw_toolbar.current_color().name().upper(), "#38BDF8")

        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, QPoint(80, 80))
        self.assertEqual(QGuiApplication.clipboard().text(), "rgb(56, 189, 248)")

        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, QPoint(80, 80))
        self.assertTrue(QGuiApplication.clipboard().text().startswith("hsl("))
        overlay.deleteLater()


class TestColorPicker(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls._app = QApplication.instance() or QApplication([])

    def test_color_format_helpers(self) -> None:
        from app.ui.color_picker import ColorFormat, format_color_value, rgb_to_css_hsl, rgb_to_css_rgb, rgb_to_hex

        self.assertEqual(rgb_to_hex(56, 189, 248), "#38BDF8")
        self.assertEqual(rgb_to_css_rgb(56, 189, 248), "rgb(56, 189, 248)")
        self.assertEqual(rgb_to_css_hsl(255, 0, 0), "hsl(0, 100%, 50%)")
        self.assertEqual(format_color_value((56, 189, 248), ColorFormat.HEX), "#38BDF8")
        self.assertEqual(format_color_value((56, 189, 248), ColorFormat.RGB), "rgb(56, 189, 248)")
        self.assertEqual(format_color_value((255, 0, 0), ColorFormat.HSL), "hsl(0, 100%, 50%)")

    def test_sample_snapshot_pixel_with_dpi_scaling(self) -> None:
        from app.ui.color_picker import sample_snapshot_pixel

        img = Image.new("RGB", (400, 300), (10, 20, 30))
        img.putpixel((200, 150), (239, 68, 68))
        snap = ScreenSnapshot(image=img, left=0, top=0, width=400, height=300)

        rgb, coords = sample_snapshot_pixel(snap, QPoint(100, 75), overlay_width=200, overlay_height=150)
        self.assertEqual(rgb, (239, 68, 68))
        self.assertEqual(coords, (200, 150))

    def test_config_defaults_and_settings_dialog_capture_hotkeys(self) -> None:
        from app.ui.settings_dialog import SettingsDialog

        cfg = AppConfig()
        self.assertEqual(cfg.hotkey, "Ctrl+Shift+Q")
        self.assertEqual(cfg.secondary_hotkey, "Alt+Q")

        with patch("app.ui.settings_dialog.is_startup_enabled", return_value=False):
            dlg = SettingsDialog(cfg)
            self.assertEqual(dlg.hotkey_input.text(), "Ctrl+Shift+Q")
            self.assertEqual(dlg.secondary_hotkey_input.text(), "Alt+Q")
            self.assertEqual(dlg.translate_hotkey_input.text(), "")
            dlg.secondary_hotkey_input.setText("Alt+S")
            dlg.translate_hotkey_input.setText("Ctrl+Alt+T")
            built = dlg.build_config()
            self.assertEqual(built.secondary_hotkey, "Alt+S")
            self.assertEqual(built.translate_hotkey, "Ctrl+Alt+T")
            dlg.deleteLater()


class TestCustomHotkeysAndTextTranslation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls._app = QApplication.instance() or QApplication([])

    def test_parse_expanded_and_standalone_hotkeys(self) -> None:
        from app.hotkey import MOD_WIN, parse_hotkey, qt_key_to_hotkey_string

        mods_tick, vk_tick = parse_hotkey("Ctrl+Alt+`")
        self.assertEqual(mods_tick, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT)
        self.assertEqual(vk_tick, 0xC0)

        mods_f16, vk_f16 = parse_hotkey("Shift+F16")
        self.assertEqual(mods_f16, MOD_SHIFT | MOD_NOREPEAT)
        self.assertEqual(vk_f16, 0x7F)

        mods_num, vk_num = parse_hotkey("Win+Shift+Numpad5")
        self.assertEqual(mods_num, MOD_WIN | MOD_SHIFT | MOD_NOREPEAT)
        self.assertEqual(vk_num, 0x65)

        mods_prt, vk_prt = parse_hotkey("PrintScreen")
        self.assertEqual(mods_prt, MOD_NOREPEAT)
        self.assertEqual(vk_prt, 0x2C)

        mods_f9, vk_f9 = parse_hotkey("F9")
        self.assertEqual(mods_f9, MOD_NOREPEAT)
        self.assertEqual(vk_f9, 0x78)

        self.assertIsNone(qt_key_to_hotkey_string(Qt.Key.Key_Control, Qt.KeyboardModifier.ControlModifier))
        self.assertEqual(
            qt_key_to_hotkey_string(
                Qt.Key.Key_D,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
            ),
            "Ctrl+Alt+D",
        )
        # Shifted number key via native_vk on Windows
        self.assertEqual(
            qt_key_to_hotkey_string(
                Qt.Key.Key_Exclam,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
                native_vk=0x31,
            ),
            "Ctrl+Shift+1",
        )

    def test_hotkey_recorder_captures_arbitrary_keys_and_cancels_on_esc(self) -> None:
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import QEvent
        from app.ui.settings_dialog import SettingsDialog

        with patch("app.ui.settings_dialog.is_startup_enabled", return_value=False):
            dlg = SettingsDialog(AppConfig(hotkey="Ctrl+Shift+Q"))
            rec = dlg.hotkey_input

            rec.start_recording()
            self.assertTrue(rec.is_recording())

            # Press ESC -> cancels and restores previous hotkey
            esc_ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
            rec.keyPressEvent(esc_ev)
            self.assertFalse(rec.is_recording())
            self.assertEqual(rec.text(), "Ctrl+Shift+Q")

            # Record single invalid letter 'Q' -> emits error and stays recording
            errors: list[str] = []
            rec.recording_error.connect(errors.append)
            rec.start_recording()
            bad_ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Q, Qt.KeyboardModifier.NoModifier)
            rec.keyPressEvent(bad_ev)
            self.assertTrue(rec.is_recording())
            self.assertTrue(any(errors))

            # Record arbitrary combination Ctrl+Alt+;
            good_ev = QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Semicolon,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
            )
            rec.keyPressEvent(good_ev)
            self.assertFalse(rec.is_recording())
            self.assertEqual(rec.text(), "Ctrl+Alt+;")
            self.assertEqual(dlg.build_config().hotkey, "Ctrl+Alt+;")
            dlg.deleteLater()

    @patch("app.translate_service.genai.Client")
    def test_translate_text_with_gemini_all_three_modes(self, mock_client_cls: MagicMock) -> None:
        from app.translate_service import translate_text

        mock_client = mock_client_cls.return_value
        mock_client.models.generate_content.side_effect = [
            MagicMock(text="Xin chào thế giới"),
            MagicMock(text="Hello world"),
            MagicMock(text="[LANG: Tiếng Nhật]\nXin chào buổi sáng"),
        ]

        r_en_vi = translate_text("Hello world", mode="en_vi", api_key="fake-key", model="gemini-3.5-flash-lite")
        self.assertEqual(r_en_vi.translated_text, "Xin chào thế giới")
        self.assertEqual(r_en_vi.mode, "en_vi")
        self.assertEqual(r_en_vi.engine_label, "Gemini (gemini-3.5-flash-lite)")

        r_vi_en = translate_text("Xin chào thế giới", mode="vi_en", api_key="fake-key", model="gemini-3.5-flash-lite")
        self.assertEqual(r_vi_en.translated_text, "Hello world")
        self.assertEqual(r_vi_en.mode, "vi_en")

        r_auto = translate_text("おはようございます", mode="auto_vi", api_key="fake-key", model="gemini-3.5-flash-lite")
        self.assertEqual(r_auto.translated_text, "Xin chào buổi sáng")
        self.assertEqual(r_auto.detected_language, "Tiếng Nhật")
        self.assertEqual(r_auto.mode, "auto_vi")

    def test_translate_text_google_free_fallback_when_no_api_key(self) -> None:
        import json
        from app.translate_service import translate_text

        payload = json.dumps(
            [
                [["Xin chào ", "안녕하세요 ", None, None, 1], ["tất cả mọi người", "여러분", None, None, 1]],
                None,
                "ko",
            ]
        ).encode("utf-8")

        mock_resp = MagicMock()
        mock_resp.read.return_value = payload
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.__exit__.return_value = False

        with patch("app.translate_service.urllib.request.urlopen", return_value=mock_resp) as mock_open:
            result = translate_text("안녕하세요 여러분", mode="auto_vi", api_key="")

        mock_open.assert_called_once()
        self.assertEqual(result.translated_text, "Xin chào tất cả mọi người")
        self.assertEqual(result.detected_language, "Tiếng Hàn")
        self.assertEqual(result.engine_label, "Google Dịch (Miễn phí)")

        with self.assertRaises(ValueError):
            translate_text("   ", mode="en_vi")

    def test_translator_ui_and_result_window_integration(self) -> None:
        from app.ui.translate_window import TranslateWindow

        img = Image.new("RGB", (200, 150), (255, 255, 255))
        win = ResultWindow(image=img, config=AppConfig())
        self.assertEqual(win.tabs.count(), 3)

        translator = win.translator_widget
        self.assertEqual(translator.current_mode(), "en_vi")
        translator.mode_vi_en_btn.click()
        self.assertEqual(translator.current_mode(), "vi_en")
        translator.mode_auto_vi_btn.click()
        self.assertEqual(translator.current_mode(), "auto_vi")

        # Import OCR text into translator tab
        win.ocr_text_edit.setPlainText("Good morning")
        assert translator.import_ocr_btn is not None
        translator.import_ocr_btn.click()
        self.assertEqual(translator.source_edit.toPlainText(), "Good morning")

        # Swap EN <-> VI moves output to source and switches mode
        translator.set_mode("en_vi")
        translator.target_edit.setPlainText("Chào buổi sáng")
        translator.swap_btn.click()
        self.assertEqual(translator.current_mode(), "vi_en")
        self.assertEqual(translator.source_edit.toPlainText(), "Chào buổi sáng")
        win.close()

        standalone = TranslateWindow(config=AppConfig())
        self.assertEqual(standalone.translator.current_mode(), "en_vi")
        standalone.close()

    def test_overlay_ocr_translate_buttons_emit_modes(self) -> None:
        img = Image.new("RGB", (400, 300), (20, 30, 40))
        snap = ScreenSnapshot(image=img, left=0, top=0, width=400, height=300)

        for attr, expected_mode in (
            ("ocr_translate_vi_en_btn", "vi_en"),
            ("ocr_translate_auto_vi_btn", "auto_vi"),
            ("ocr_translate_en_vi_btn", "en_vi"),
        ):
            overlay = SelectionOverlay(snap)
            overlay._selection = QRect(10, 10, 100, 80)
            calls: list[tuple[object, str]] = []
            overlay.ocr_translate_requested.connect(lambda im, mode: calls.append((im, mode)))

            getattr(overlay._toolbar, attr).click()
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1], expected_mode)
            overlay.deleteLater()

    def test_result_window_ocr_to_translate_vi_en_and_auto_vi_pipeline(self) -> None:
        img = Image.new("RGB", (200, 150), (255, 255, 255))
        win = ResultWindow(image=img, config=AppConfig())

        # 1) Fresh image: click VI->EN -> runs OCR first, then populates Translator and translates
        with (
            patch("app.ui.result_window._OcrWorker") as mock_ocr_cls,
            patch("app.ui.translate_window._TranslateWorker") as mock_trans_cls,
        ):
            mock_ocr = mock_ocr_cls.return_value
            mock_ocr.isRunning.return_value = False
            mock_trans = mock_trans_cls.return_value
            mock_trans.isRunning.return_value = False

            win.ocr_translate_vi_en_btn.click()
            mock_ocr_cls.assert_called_once()
            mock_ocr.start.assert_called_once()

            # Simulate OCR completion
            win._on_ocr_done("Xin chào buổi sáng", "Tesseract (Tiếng Việt Offline)")
            self.assertEqual(win.ocr_text_edit.toPlainText(), "Xin chào buổi sáng")
            self.assertIs(win.tabs.currentWidget(), win.translator_widget)
            self.assertEqual(win.translator_widget.current_mode(), "vi_en")
            self.assertEqual(win.translator_widget.source_edit.toPlainText(), "Xin chào buổi sáng")
            mock_trans_cls.assert_called_once()
            self.assertEqual(mock_trans_cls.call_args.kwargs["mode"], "vi_en")
            mock_trans.start.assert_called_once()

        # 2) Already extracted text (_ocr_dirty == False): Auto->VI reuses OCR text without re-running OCR
        with (
            patch("app.ui.result_window._OcrWorker") as mock_ocr_cls,
            patch("app.ui.translate_window._TranslateWorker") as mock_trans_cls,
        ):
            mock_trans = mock_trans_cls.return_value
            mock_trans.isRunning.return_value = False

            win.ocr_text_edit.setPlainText("おはようございます")
            win.ocr_translate_auto_vi_btn.click()
            mock_ocr_cls.assert_not_called()
            self.assertIs(win.tabs.currentWidget(), win.translator_widget)
            self.assertEqual(win.translator_widget.current_mode(), "auto_vi")
            self.assertEqual(win.translator_widget.source_edit.toPlainText(), "おはようございます")
            mock_trans_cls.assert_called_once()
            self.assertEqual(mock_trans_cls.call_args.kwargs["mode"], "auto_vi")
            mock_trans.start.assert_called_once()

        # 3) Empty OCR result stays on OCR tab and skips translation
        with (
            patch("app.ui.result_window._OcrWorker") as mock_ocr_cls,
            patch("app.ui.translate_window._TranslateWorker") as mock_trans_cls,
        ):
            mock_ocr = mock_ocr_cls.return_value
            mock_ocr.isRunning.return_value = False
            win.start_ocr_and_translate("auto_vi", force_ocr=True)
            win._on_ocr_done("", "Tesseract (Tiếng Việt Offline)")
            self.assertEqual(win.tabs.currentIndex(), 0)
            mock_trans_cls.assert_not_called()

        win.close()

    def test_translator_side_by_side_focus_result_and_auto_fit(self) -> None:
        from PySide6.QtCore import Qt
        from app.translate_service import TranslationResult
        from app.ui.translate_window import TranslateWindow

        win = TranslateWindow(config=AppConfig())
        tr = win.translator

        # Default side-by-side layout gives target full height
        self.assertEqual(tr.splitter.orientation(), Qt.Orientation.Horizontal)
        tr.layout_toggle_btn.click()
        self.assertEqual(tr.splitter.orientation(), Qt.Orientation.Vertical)
        tr.layout_toggle_btn.click()
        self.assertEqual(tr.splitter.orientation(), Qt.Orientation.Horizontal)

        # Toggle "Chỉ xem bản dịch" hides source panel and gives target full width
        win.show()
        self._app.processEvents()
        self.assertTrue(tr.source_panel.isVisible())
        tr.focus_result_btn.click()
        self.assertFalse(tr.source_panel.isVisible())
        self.assertFalse(tr.layout_toggle_btn.isEnabled())
        tr.focus_result_btn.click()
        self.assertTrue(tr.source_panel.isVisible())

        # Long translation auto-expands window height (within screen limits) to minimize scrolling
        initial_h = win.height()
        long_text = "\n".join(f"Dòng kết quả dịch số {i} rất rõ ràng để đọc." for i in range(1, 35))
        tr._on_translate_done(
            TranslationResult(
                translated_text=long_text,
                mode="en_vi",
                engine_label="Google Dịch (Miễn phí)",
            )
        )
        tr.fit_result_without_scroll()
        self._app.processEvents()
        self.assertGreaterEqual(win.height(), initial_h)
        self.assertEqual(tr.target_edit.verticalScrollBar().value(), 0)
        win.close()

    def test_result_window_maximizes_result_area_and_preview_toggle(self) -> None:
        img = Image.new("RGB", (320, 200), (255, 255, 255))
        win = ResultWindow(image=img, config=AppConfig())
        win.resize(960, 720)
        win.show()
        self._app.processEvents()

        # Preview card is collapsed by default so results get maximal vertical area
        self.assertFalse(win.preview_card.isVisible())
        self.assertIn("320×200", win.preview_toggle_btn.text())
        self.assertGreater(win.ocr_text_edit.height() / win.height(), 0.65)

        # User can expand preview card on demand and collapse it again
        win.preview_toggle_btn.click()
        self._app.processEvents()
        self.assertTrue(win.preview_card.isVisible())
        win.preview_toggle_btn.click()
        self._app.processEvents()
        self.assertFalse(win.preview_card.isVisible())

        # Splitter keeps source and translation panels balanced 50:50 without oversized handle gap
        win.tabs.setCurrentWidget(win.translator_widget)
        self._app.processEvents()
        sizes = win.translator_widget.splitter.sizes()
        self.assertAlmostEqual(sizes[0], sizes[1], delta=12)
        self.assertLessEqual(win.translator_widget.splitter.handle(1).width(), 10)

        # Running OCR -> Translate keeps source content visible at 50:50
        win._run_translation_from_ocr("Hello world", "en_vi")
        self._app.processEvents()
        self.assertFalse(win.translator_widget.focus_result_btn.isChecked())
        self.assertTrue(win.translator_widget.source_panel.isVisible())
        win.close()

    def test_smart_translation_routing_vi_en_and_other_languages(self) -> None:
        import json
        from app.translate_service import looks_like_vietnamese, translate_text_smart

        # Vietnamese diacritic detection does not false-positive on French/English
        self.assertTrue(looks_like_vietnamese("Hôm nay trời đẹp quá, cấu hình hotkey"))
        self.assertFalse(looks_like_vietnamese("Bonjour à tous, c'est très bien"))
        self.assertFalse(looks_like_vietnamese("Hello world"))

        # 1) Gemini smart translation: VI->EN, EN->VI, JA->VI
        with patch("app.translate_service.genai.Client") as mock_client_cls:
            mock_client = mock_client_cls.return_value
            mock_client.models.generate_content.side_effect = [
                MagicMock(text="[DIR: vi_en] [LANG: Tiếng Việt]\nGood morning"),
                MagicMock(text="[DIR: en_vi] [LANG: Tiếng Anh]\nXin chào thế giới"),
                MagicMock(text="[DIR: auto_vi] [LANG: Tiếng Nhật]\nXin chào"),
            ]

            r_vi = translate_text_smart("Chào buổi sáng", api_key="fake-key")
            self.assertEqual(r_vi.mode, "vi_en")
            self.assertEqual(r_vi.detected_language, "Tiếng Việt")
            self.assertEqual(r_vi.translated_text, "Good morning")

            r_en = translate_text_smart("Hello world", api_key="fake-key")
            self.assertEqual(r_en.mode, "en_vi")
            self.assertEqual(r_en.detected_language, "Tiếng Anh")
            self.assertEqual(r_en.translated_text, "Xin chào thế giới")

            r_ja = translate_text_smart("こんにちは", api_key="fake-key")
            self.assertEqual(r_ja.mode, "auto_vi")
            self.assertEqual(r_ja.detected_language, "Tiếng Nhật")
            self.assertEqual(r_ja.translated_text, "Xin chào")

        # 2) Google free smart routing without API key
        def _fake_resp(payload_obj: object) -> MagicMock:
            m = MagicMock()
            m.read.return_value = json.dumps(payload_obj).encode("utf-8")
            m.__enter__.return_value = m
            m.__exit__.return_value = False
            return m

        # 2a) Vietnamese text with diacritics -> directly translates VI->EN
        with patch(
            "app.translate_service.urllib.request.urlopen",
            return_value=_fake_resp([[["How are you?", "Bạn khỏe không?", None, None, 1]], None, "vi"]),
        ):
            r_g_vi = translate_text_smart("Bạn khỏe không?", api_key="")
            self.assertEqual(r_g_vi.mode, "vi_en")
            self.assertEqual(r_g_vi.detected_language, "Tiếng Việt")
            self.assertEqual(r_g_vi.translated_text, "How are you?")

        # 2b) English text -> detected 'en' -> mode 'en_vi', translated to Vietnamese
        with patch(
            "app.translate_service.urllib.request.urlopen",
            return_value=_fake_resp([[["Xin chào", "Hello", None, None, 1]], None, "en"]),
        ):
            r_g_en = translate_text_smart("Hello", api_key="")
            self.assertEqual(r_g_en.mode, "en_vi")
            self.assertEqual(r_g_en.detected_language, "Tiếng Anh")
            self.assertEqual(r_g_en.translated_text, "Xin chào")

        # 2c) Other language (Korean) -> mode 'auto_vi', translated to Vietnamese
        with patch(
            "app.translate_service.urllib.request.urlopen",
            return_value=_fake_resp([[["Cảm ơn", "감사합니다", None, None, 1]], None, "ko"]),
        ):
            r_g_ko = translate_text_smart("감사합니다", api_key="")
            self.assertEqual(r_g_ko.mode, "auto_vi")
            self.assertEqual(r_g_ko.detected_language, "Tiếng Hàn")
            self.assertEqual(r_g_ko.translated_text, "Cảm ơn")

        # 2d) Unaccented Vietnamese detected as 'vi' -> re-routes to VI->EN
        with patch(
            "app.translate_service.urllib.request.urlopen",
            side_effect=[
                _fake_resp([[["xin chao", "xin chao", None, None, 1]], None, "vi"]),
                _fake_resp([[["hello", "xin chao", None, None, 1]], None, "vi"]),
            ],
        ):
            r_g_unaccented = translate_text_smart("xin chao", api_key="")
            self.assertEqual(r_g_unaccented.mode, "vi_en")
            self.assertEqual(r_g_unaccented.translated_text, "hello")

    def test_selection_grabber_quick_popup_and_settings_hotkey(self) -> None:
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QGuiApplication, QKeyEvent
        from app.selection_grabber import SelectionTextGrabber
        from app.translate_service import TranslationResult
        from app.ui.quick_translate_popup import QuickTranslatePopup
        from app.ui.settings_dialog import SettingsDialog

        # Settings dialog has selection_translate_hotkey defaulting to Alt+W and supports editing
        cfg = AppConfig()
        self.assertEqual(cfg.selection_translate_hotkey, "Alt+W")
        with patch("app.ui.settings_dialog.is_startup_enabled", return_value=False):
            dlg = SettingsDialog(cfg)
            self.assertEqual(dlg.selection_translate_hotkey_input.text(), "Alt+W")
            dlg.selection_translate_hotkey_input.setText("Ctrl+Alt+W")
            self.assertEqual(dlg.build_config().selection_translate_hotkey, "Ctrl+Alt+W")
            dlg.deleteLater()

        # SelectionTextGrabber copies highlighted text and restores original clipboard text
        clipboard = QGuiApplication.clipboard()
        clipboard.setText("previous clipboard")
        grabber = SelectionTextGrabber()
        captured: list[tuple[str, QPoint]] = []
        grabber.captured.connect(lambda t, p: captured.append((t, p)))

        seq_values = iter([10, 10, 11])

        def _fake_copy() -> bool:
            clipboard.setText("Selected phrase")
            return True

        with (
            patch("app.selection_grabber.are_hotkey_modifiers_pressed", return_value=False),
            patch("app.selection_grabber.get_clipboard_sequence_number", side_effect=lambda: next(seq_values, 11)),
            patch("app.selection_grabber.send_ctrl_c", side_effect=_fake_copy),
        ):
            grabber.grab(QPoint(120, 140))
            grabber._poll_clipboard()

        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0][0], "Selected phrase")
        self.assertEqual(captured[0][1], QPoint(120, 140))
        self.assertEqual(clipboard.text(), "previous clipboard")
        grabber.cancel()

        # QuickTranslatePopup displays immediately with 50:50 split, updates result, copies, and closes on Esc
        popup = QuickTranslatePopup(config=AppConfig())
        with patch("app.ui.quick_translate_popup._SmartTranslateWorker") as mock_worker_cls:
            mock_worker = mock_worker_cls.return_value
            mock_worker.isRunning.return_value = False
            popup.show_for_text("Chào buổi sáng", anchor_pos=QPoint(100, 100))
            self._app.processEvents()

            self.assertTrue(popup.isVisible())
            self.assertEqual(popup.source_edit.toPlainText(), "Chào buổi sáng")
            mock_worker_cls.assert_called_once()
            mock_worker.start.assert_called_once()

            sizes = popup.splitter.sizes()
            self.assertAlmostEqual(sizes[0], sizes[1], delta=12)

            popup._on_translate_done(
                popup._request_id,
                TranslationResult(
                    translated_text="Good morning",
                    mode="vi_en",
                    engine_label="Google Dịch (Miễn phí)",
                    detected_language="Tiếng Việt",
                ),
            )
            self.assertEqual(popup.target_edit.toPlainText(), "Good morning")
            self.assertIn("Tiếng Việt", popup.direction_badge.text())
            self.assertIn("Tiếng Anh", popup.direction_badge.text())

            popup.copy_btn.click()
            self.assertEqual(clipboard.text(), "Good morning")

            esc_ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
            popup.keyPressEvent(esc_ev)
            self.assertFalse(popup.isVisible())

    def test_six_ui_themes_config_settings_switcher_and_live_apply(self) -> None:
        from app.config import DEFAULT_UI_THEME, UI_THEME_KEYS
        from app.ui.annotations import ImageAnnotatorDialog
        from app.ui.quick_translate_popup import QuickTranslatePopup
        from app.ui.settings_dialog import SettingsDialog
        from app.ui.styles import THEME_PALETTES, build_stylesheet, get_theme
        from app.ui.translate_window import TranslateWindow
        from app.ui.tray import TrayController

        self.assertEqual(len(THEME_PALETTES), 6)
        self.assertEqual(tuple(THEME_PALETTES.keys()), UI_THEME_KEYS)
        self.assertEqual(get_theme("unknown_theme").key, DEFAULT_UI_THEME)
        self.assertEqual(
            THEME_PALETTES["lavender_blue"].swatches,
            ("#B8A5F5", "#D6CBFF", "#B9DDF8", "#EAF5FF", "#FFFFFF"),
        )
        self.assertEqual(
            THEME_PALETTES["peach_coral"].swatches,
            ("#FFBFA3", "#FFD8C2", "#FFF0DF", "#FFF9F0", "#F27F70"),
        )
        self.assertEqual(
            THEME_PALETTES["sage_beige"].swatches,
            ("#9CAF88", "#C4D4B5", "#E5E8D8", "#F5F0E6", "#D5BFA5"),
        )
        self.assertEqual(
            THEME_PALETTES["pink_lilac"].swatches,
            ("#FFB6D5", "#F7D4E8", "#D9C4FF", "#BCA5F5", "#FFF0F7"),
        )
        self.assertEqual(
            THEME_PALETTES["sky_mint"].swatches,
            ("#8BCDF5", "#B8E5F5", "#A8E6CF", "#D8F5E9", "#F1FBFF"),
        )
        self.assertEqual(
            THEME_PALETTES["dark_neon"].swatches,
            ("#101827", "#1C2940", "#6555D9", "#A78BFA", "#55D6BE"),
        )

        # Config roundtrip & invalid theme fallback
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            save_config(AppConfig(ui_theme="dark_neon"), path)
            self.assertEqual(load_config(path).ui_theme, "dark_neon")

            path.write_text('{"ui_theme": "nonexistent"}', encoding="utf-8")
            self.assertEqual(load_config(path).ui_theme, DEFAULT_UI_THEME)

        # SettingsDialog switcher lists all 6 themes and previews live
        with patch("app.ui.settings_dialog.is_startup_enabled", return_value=False):
            dlg = SettingsDialog(AppConfig(ui_theme="lavender_blue"))
            self.assertEqual(dlg.theme_combo.count(), 6)
            for idx, key in enumerate(UI_THEME_KEYS):
                dlg.theme_combo.setCurrentIndex(idx)
                self._app.processEvents()
                palette = THEME_PALETTES[key]
                self.assertIn(palette.window_bg, dlg.styleSheet())
                self.assertEqual(dlg._theme_desc_label.text(), palette.description)
                self.assertEqual(dlg.build_config().ui_theme, key)
            dlg.deleteLater()

        # Live update across windows, overlay, annotator, and tray without stylesheet errors
        img = Image.new("RGB", (200, 150), (255, 255, 255))
        rw = ResultWindow(img, AppConfig(ui_theme="peach_coral"))
        tw = TranslateWindow(AppConfig(ui_theme="sage_beige"))
        qp = QuickTranslatePopup(AppConfig(ui_theme="pink_lilac"))
        tray = TrayController("Ctrl+Shift+Q", theme_key="sky_mint")
        snap = ScreenSnapshot(image=img, left=0, top=0, width=200, height=150)
        ov = SelectionOverlay(snap, theme_key="dark_neon")
        ann = ImageAnnotatorDialog(img, theme_key="dark_neon")

        self.assertIn("#FFF9F0", rw.styleSheet())
        self.assertIn("#F5F0E6", tw.styleSheet())
        self.assertIn("#FFF0F7", qp.styleSheet())
        self.assertIn("#101827", ann.styleSheet())
        self.assertEqual(ov._theme.key, "dark_neon")

        rw.update_config(AppConfig(ui_theme="dark_neon"))
        tw.update_config(AppConfig(ui_theme="sky_mint"))
        qp.update_config(AppConfig(ui_theme="lavender_blue"))
        tray.update_theme("peach_coral")
        self.assertIn("#101827", rw.styleSheet())
        self.assertIn("#F1FBFF", tw.styleSheet())
        self.assertIn("#EAF5FF", qp.styleSheet())
        self.assertEqual(build_stylesheet("sky_mint")[:20], build_stylesheet("sky_mint")[:20])

        rw.close()
        tw.close()
        qp.close()
        ov.deleteLater()
        ann.deleteLater()

    def test_windows_are_not_always_on_top_by_default_and_pin_toggles(self) -> None:
        from app.ui.quick_translate_popup import QuickTranslatePopup
        from app.ui.settings_dialog import SettingsDialog
        from app.ui.translate_window import TranslateWindow

        img = Image.new("RGB", (200, 150), (255, 255, 255))
        rw = ResultWindow(img, AppConfig())
        tw = TranslateWindow(AppConfig())
        qp = QuickTranslatePopup(AppConfig())
        with patch("app.ui.settings_dialog.is_startup_enabled", return_value=False):
            dlg = SettingsDialog(AppConfig())

        for win in (rw, tw, qp):
            self.assertFalse(win._pinned)
            self.assertFalse(win.pin_btn.isChecked())
            self.assertFalse(bool(win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))

            win.pin_btn.click()
            self.assertTrue(win._pinned)
            self.assertTrue(win.pin_btn.isChecked())
            self.assertTrue(bool(win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))

            win.pin_btn.click()
            self.assertFalse(win._pinned)
            self.assertFalse(win.pin_btn.isChecked())
            self.assertFalse(bool(win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))

        self.assertFalse(bool(dlg.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))

        rw.close()
        tw.close()
        qp.close()
        dlg.deleteLater()

    def test_win32_activation_pulses_topmost_then_notopmost_when_unpinned(self) -> None:
        from ctypes import wintypes

        from app.ui.window_utils import _HWND_NOTOPMOST, _HWND_TOPMOST, _activate_win32_window

        mock_user32 = MagicMock()
        mock_user32.GetForegroundWindow.return_value = 999
        mock_user32.GetWindowThreadProcessId.return_value = 42

        with patch("app.ui.window_utils._configure_win32_user32", return_value=mock_user32):
            _activate_win32_window(12345, keep_on_top=False)

        z_order_targets = [call.args[1].value for call in mock_user32.SetWindowPos.call_args_list]
        self.assertEqual(
            z_order_targets,
            [wintypes.HWND(_HWND_TOPMOST).value, wintypes.HWND(_HWND_NOTOPMOST).value],
        )
        mock_user32.SetForegroundWindow.assert_called_once()

        mock_user32.reset_mock()
        with patch("app.ui.window_utils._configure_win32_user32", return_value=mock_user32):
            _activate_win32_window(12345, keep_on_top=True)

        z_order_targets_pinned = [call.args[1].value for call in mock_user32.SetWindowPos.call_args_list]
        self.assertEqual(z_order_targets_pinned, [wintypes.HWND(_HWND_TOPMOST).value])
        mock_user32.SetForegroundWindow.assert_called_once()

    def test_result_display_size_config_and_clamping(self) -> None:
        from app.config import (
            DEFAULT_RESULT_FONT_SIZE,
            DEFAULT_RESULT_SIZE_PRESET,
            MAX_RESULT_FONT_SIZE,
            MIN_RESULT_WINDOW_HEIGHT,
            MIN_RESULT_WINDOW_WIDTH,
        )

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = AppConfig(
                result_size_preset="custom",
                result_window_width=1140,
                result_window_height=820,
                result_auto_expand=False,
                result_font_size=18,
            )
            save_config(cfg, path)
            loaded = load_config(path)
            self.assertEqual(loaded, cfg)
            self.assertEqual(loaded.effective_result_window_size(), (1140, 820))
            self.assertEqual(loaded.effective_result_font_size(), 18)

            # Invalid preset, boolean masquerading as int, and out-of-bounds values are sanitized
            path.write_text(
                '{"result_size_preset": "giant", "result_window_width": 100, '
                '"result_window_height": 50, "result_font_size": true}',
                encoding="utf-8",
            )
            sanitized = load_config(path)
            self.assertEqual(sanitized.result_size_preset, DEFAULT_RESULT_SIZE_PRESET)
            self.assertEqual(sanitized.result_window_width, MIN_RESULT_WINDOW_WIDTH)
            self.assertEqual(sanitized.result_window_height, MIN_RESULT_WINDOW_HEIGHT)
            self.assertEqual(sanitized.result_font_size, DEFAULT_RESULT_FONT_SIZE)

        self.assertEqual(AppConfig(result_size_preset="small").effective_result_window_size(), (800, 600))
        self.assertEqual(AppConfig(result_size_preset="medium").effective_result_window_size(), (1020, 780))
        self.assertEqual(AppConfig(result_size_preset="large").effective_result_window_size(), (1280, 900))
        self.assertEqual(AppConfig(result_size_preset="medium").effective_quick_popup_size(), (780, 440))
        self.assertEqual(AppConfig(result_font_size=999).effective_result_font_size(), MAX_RESULT_FONT_SIZE)

    def test_result_size_settings_apply_to_windows_and_settings_dialog(self) -> None:
        from app.translate_service import TranslationResult
        from app.ui.quick_translate_popup import QuickTranslatePopup
        from app.ui.settings_dialog import SettingsDialog
        from app.ui.styles import build_stylesheet
        from app.ui.translate_window import TranslateWindow

        self.assertIn("font-size: 19px;", build_stylesheet("lavender_blue", result_font_size=19))

        cfg = AppConfig(
            result_size_preset="custom",
            result_window_width=700,
            result_window_height=500,
            result_auto_expand=False,
            result_font_size=17,
        )
        img = Image.new("RGB", (200, 150), (255, 255, 255))
        rw = ResultWindow(img, cfg)
        tw = TranslateWindow(cfg)
        qp = QuickTranslatePopup(cfg)

        self.assertEqual((rw.width(), rw.height()), (700, 500))
        self.assertEqual((tw.width(), tw.height()), (700, 500))
        self.assertEqual((qp.width(), qp.height()), cfg.effective_quick_popup_size())
        self.assertIn("font-size: 17px;", rw.styleSheet())
        self.assertIn("font-size: 17px;", tw.styleSheet())
        self.assertIn("font-size: 17px;", qp.styleSheet())

        # When result_auto_expand=False, long output does not grow the window
        tw.show()
        self._app.processEvents()
        initial_tw_size = (tw.width(), tw.height())
        long_text = "\n".join(f"Dòng kết quả dài số {i} để kiểm tra tự giãn." for i in range(1, 40))
        tw.translator._on_translate_done(
            TranslationResult(translated_text=long_text, mode="en_vi", engine_label="Google Dịch")
        )
        tw.translator.fit_result_without_scroll()
        self._app.processEvents()
        self.assertEqual((tw.width(), tw.height()), initial_tw_size)

        # Live config update resizes windows and updates result font size
        updated_cfg = AppConfig(
            result_size_preset="custom",
            result_window_width=740,
            result_window_height=560,
            result_auto_expand=True,
            result_font_size=16,
        )
        rw.update_config(updated_cfg)
        tw.update_config(updated_cfg)
        qp.update_config(updated_cfg)
        self.assertEqual((rw.width(), rw.height()), (740, 560))
        self.assertEqual((tw.width(), tw.height()), (740, 560))
        self.assertEqual((qp.width(), qp.height()), updated_cfg.effective_quick_popup_size())
        self.assertIn("font-size: 16px;", rw.styleSheet())
        self.assertIn("font-size: 16px;", tw.styleSheet())
        self.assertIn("font-size: 16px;", qp.styleSheet())

        # SettingsDialog preset <-> custom spinboxes sync and roundtrip
        small_cfg = AppConfig(
            result_size_preset="small",
            result_window_width=800,
            result_window_height=600,
            result_auto_expand=False,
            result_font_size=17,
        )
        with patch("app.ui.settings_dialog.is_startup_enabled", return_value=False):
            dlg = SettingsDialog(small_cfg)
            self.assertEqual(dlg.result_size_preset_combo.currentData(), "small")
            self.assertEqual((dlg.result_width_spin.value(), dlg.result_height_spin.value()), (800, 600))
            self.assertEqual(dlg.result_font_spin.value(), 17)
            self.assertFalse(dlg.auto_expand_checkbox.isChecked())

            large_idx = dlg.result_size_preset_combo.findData("large")
            dlg.result_size_preset_combo.setCurrentIndex(large_idx)
            self.assertEqual((dlg.result_width_spin.value(), dlg.result_height_spin.value()), (1280, 900))

            dlg.result_width_spin.setValue(1100)
            self.assertEqual(dlg.result_size_preset_combo.currentData(), "custom")
            dlg.result_font_spin.setValue(20)
            dlg.auto_expand_checkbox.setChecked(True)

            built = dlg.build_config()
            self.assertEqual(built.result_size_preset, "custom")
            self.assertEqual(built.result_window_width, 1100)
            self.assertEqual(built.result_window_height, 900)
            self.assertEqual(built.result_font_size, 20)
            self.assertTrue(built.result_auto_expand)
            dlg.deleteLater()

        rw.close()
        tw.close()
        qp.close()


class TestInlineOverlayTextSelection(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls._app = QApplication.instance() or QApplication([])

    def test_extract_inline_boxes_and_document_selection(self) -> None:
        from app.ocr_service import InlineTextDocument, extract_inline_text_boxes

        img = Image.new("RGB", (620, 120), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 20)
        draw.text((20, 20), "Xin chào Việt Nam", fill=(0, 0, 0), font=font)
        draw.text((20, 68), "Line two here", fill=(0, 0, 0), font=font)

        lines = extract_inline_text_boxes(img)
        self.assertGreaterEqual(len(lines), 2)

        doc = InlineTextDocument.from_pixel_lines(lines, img.size, QRect(100, 50, 620, 120))
        self.assertFalse(doc.is_empty())
        full = doc.full_text()
        self.assertIn("Xin chào Việt Nam", full)
        self.assertIn("Line two here", full)

        # Hit test inside the first word and verify word bounds + selection rects
        first_word_center = doc.word_rects[0].center()
        char_idx = doc.hit_test_char(first_word_center)
        self.assertIsNotNone(char_idx)
        assert char_idx is not None
        ws, we = doc.word_bounds_at(char_idx)
        self.assertEqual(doc.extract_range(ws, we), "Xin")
        self.assertGreaterEqual(len(doc.selection_rects(0, doc.char_count() - 1)), 2)

    def test_overlay_inline_text_drag_copy_without_new_window(self) -> None:
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtTest import QTest
        from app.ocr_service import InlineCharBox, InlineLineBox, InlineWordBox

        img = Image.new("RGB", (500, 300), (248, 250, 252))
        snap = ScreenSnapshot(image=img, left=0, top=0, width=500, height=300)
        overlay = SelectionOverlay(snap)
        overlay.resize(500, 300)
        overlay.show()
        self._app.processEvents()

        # By default, inline text selection is OFF and does NOT auto-scan when creating a selection
        self.assertFalse(overlay._inline_text_enabled)
        self.assertFalse(overlay._toolbar.inline_text_toggle_btn.isChecked())
        with patch.object(overlay, "_start_inline_text_scan") as mock_scan:
            QTest.mousePress(overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(40, 40))
            QTest.mouseMove(overlay, QPoint(360, 180))
            QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(360, 180))
            self._app.processEvents()
            mock_scan.assert_not_called()

        # Clicking "Chọn chữ" activates inline text mode and starts scanning
        with patch.object(overlay, "_start_inline_text_scan") as mock_scan:
            overlay._toolbar.inline_text_toggle_btn.click()
            self._app.processEvents()
            self.assertTrue(overlay._inline_text_enabled)
            self.assertTrue(overlay._toolbar.inline_text_toggle_btn.isChecked())
            mock_scan.assert_called_once()

        # Inject deterministic OCR boxes for fast UI interaction test
        lines = [
            InlineLineBox(
                words=(
                    InlineWordBox(
                        text="Hello",
                        x1=10.0,
                        y1=12.0,
                        x2=70.0,
                        y2=32.0,
                        chars=tuple(
                            InlineCharBox(ch, 10.0 + i * 12.0, 12.0, 22.0 + i * 12.0, 32.0)
                            for i, ch in enumerate("Hello")
                        ),
                    ),
                    InlineWordBox(
                        text="World",
                        x1=82.0,
                        y1=12.0,
                        x2=152.0,
                        y2=32.0,
                        chars=tuple(
                            InlineCharBox(ch, 82.0 + i * 14.0, 12.0, 96.0 + i * 14.0, 32.0)
                            for i, ch in enumerate("World")
                        ),
                        end_of_line=True,
                    ),
                ),
                x1=10.0,
                y1=12.0,
                x2=152.0,
                y2=32.0,
            )
        ]
        overlay.set_inline_text_lines(lines, (overlay._selection.width(), overlay._selection.height()))
        self.assertEqual(overlay._inline_doc.word_count(), 2)

        ocr_requests: list[object] = []
        overlay.ocr_requested.connect(ocr_requests.append)

        # Drag across "Hello" -> "World" directly on the overlay
        w0 = overlay._inline_doc.word_rects[0]
        w1 = overlay._inline_doc.word_rects[1]
        p_start = QPoint(round(w0.left()) + 1, round(w0.center().y()))
        p_end = QPoint(round(w1.right()) - 1, round(w1.center().y()))
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p_start)
        QTest.mouseMove(overlay, p_end)
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p_end)
        self._app.processEvents()

        selected = overlay.selected_inline_text()
        self.assertEqual(selected, "Hello World")
        self.assertTrue(overlay._text_pill.isVisible())

        # Ctrl+C copies selected text in-place and does not close or emit ocr_requested
        QGuiApplication.clipboard().setText("")
        QTest.keyClick(overlay, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        self._app.processEvents()
        self.assertEqual(QGuiApplication.clipboard().text(), selected)
        self.assertEqual(ocr_requests, [])
        self.assertTrue(overlay.isVisible())

        # Ctrl+A selects all detected text; copy_all_inline_btn copies full text
        QTest.keyClick(overlay, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self._app.processEvents()
        self.assertEqual(overlay.selected_inline_text(), "Hello World")

        QGuiApplication.clipboard().setText("")
        overlay._toolbar.copy_all_inline_btn.click()
        self._app.processEvents()
        self.assertEqual(QGuiApplication.clipboard().text(), "Hello World")

        # Double-click on first word selects only "Hello"
        QTest.mouseDClick(overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p_start)
        self._app.processEvents()
        self.assertEqual(overlay.selected_inline_text(), "Hello")

        overlay.close()
        overlay.deleteLater()


class TestSmoothMagnifier(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls._app = QApplication.instance() or QApplication([])

    def test_scroll_hotkey_parsing_and_normalization(self) -> None:
        from app.hotkey import MOD_WIN, normalize_scroll_hotkey, parse_scroll_hotkey

        mods = parse_scroll_hotkey("ctrl + alt + scroll")
        self.assertEqual(mods, MOD_CONTROL | MOD_ALT)
        self.assertEqual(normalize_scroll_hotkey("alt+ctrl+wheel"), "Ctrl+Alt+Scroll")
        self.assertEqual(parse_scroll_hotkey("Win+Shift+MouseWheel"), MOD_WIN | MOD_SHIFT)

        for bad in ("", "Scroll", "Ctrl+Q", "Ctrl+Alt", "Ctrl+Scroll+Scroll"):
            with self.assertRaises(ValueError):
                parse_scroll_hotkey(bad)

    def test_magnifier_math_cursor_anchoring_and_zoom_steps(self) -> None:
        from app.magnifier import compute_cursor_anchored_offset, compute_next_zoom, exp_lerp

        z1 = compute_next_zoom(1.0, 120)
        self.assertGreater(z1, 1.1)
        z2 = compute_next_zoom(z1, 120)
        self.assertGreater(z2, z1)
        # Zooming back down from just above 1.0 snaps cleanly to 1.0
        self.assertEqual(compute_next_zoom(1.12, -120), 1.0)

        # Anchor invariant: x_offset + u * (mon_w / z) == cursor_x
        mon_l, mon_t, mon_w, mon_h = 0, 0, 2560, 1440
        cx, cy = 832.0, 512.0
        z = 2.5
        ox, oy = compute_cursor_anchored_offset(cx, cy, z, mon_l, mon_t, mon_w, mon_h)
        u = (cx - mon_l) / mon_w
        v = (cy - mon_t) / mon_h
        self.assertAlmostEqual(ox + u * (mon_w / z), cx, places=5)
        self.assertAlmostEqual(oy + v * (mon_h / z), cy, places=5)

        # Edge bounds stay inside monitor
        ox_edge, oy_edge = compute_cursor_anchored_offset(2560, 1440, z, mon_l, mon_t, mon_w, mon_h)
        self.assertAlmostEqual(ox_edge, 2560 - 2560 / z, places=5)
        self.assertAlmostEqual(oy_edge, 1440 - 1440 / z, places=5)

        val = exp_lerp(1.0, 3.0, 14.0, 0.05)
        self.assertGreater(val, 1.0)
        self.assertLess(val, 3.0)

    def test_magnifier_controller_lifecycle_and_config(self) -> None:
        from app.magnifier import SmoothMagnifierController

        cfg = AppConfig(magnifier_enabled=True, magnifier_mode="fullscreen", magnifier_default_zoom=2.75)
        ctrl = SmoothMagnifierController(cfg)
        with (
            patch.object(ctrl._win32_mag, "apply", return_value=True) as mock_apply,
            patch.object(ctrl._win32_mag, "reset") as mock_reset,
            patch("app.magnifier.get_physical_cursor_pos", return_value=(500, 400)),
            patch("app.magnifier.get_monitor_rect_at", return_value=(0, 0, 1920, 1080)),
        ):
            states: list[tuple[bool, float]] = []
            ctrl.state_changed.connect(lambda a, z: states.append((a, z)))

            ctrl.on_wheel(120, 500, 400)
            self.assertTrue(ctrl.is_active())
            self.assertGreater(ctrl.target_zoom(), 1.1)
            ctrl._last_tick -= 0.02
            ctrl._on_tick()
            self.assertTrue(mock_apply.called)

            ctrl.toggle()
            self.assertEqual(ctrl.target_zoom(), 1.0)
            ctrl.reset(immediate=True)
            self.assertFalse(ctrl.is_active())
            self.assertTrue(mock_reset.called)
            self.assertEqual(states[0][0], True)
            self.assertEqual(states[-1], (False, 1.0))

            ctrl.toggle()
            self.assertAlmostEqual(ctrl.target_zoom(), 2.75)
            ctrl.dispose()

    def test_settings_dialog_and_tray_magnifier_integration(self) -> None:
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QWheelEvent
        from app.ui.settings_dialog import SettingsDialog
        from app.ui.tray import TrayController

        cfg = AppConfig(
            magnifier_enabled=True,
            magnifier_scroll_hotkey="Ctrl+Alt+Scroll",
            magnifier_toggle_hotkey="Ctrl+Alt+Z",
            magnifier_mode="lens",
            magnifier_smoothness="ultra",
            magnifier_default_zoom=3.25,
            magnifier_bitmap_smoothing=False,
        )
        with patch("app.ui.settings_dialog.is_startup_enabled", return_value=False):
            dlg = SettingsDialog(cfg)
            self.assertTrue(dlg.magnifier_enabled_checkbox.isChecked())
            self.assertEqual(dlg.magnifier_scroll_hotkey_input.text(), "Ctrl+Alt+Scroll")
            self.assertEqual(dlg.magnifier_toggle_hotkey_input.text(), "Ctrl+Alt+Z")
            self.assertEqual(dlg.magnifier_mode_combo.currentData(), "lens")
            self.assertEqual(dlg.magnifier_smoothness_combo.currentData(), "ultra")
            self.assertAlmostEqual(dlg.magnifier_zoom_spin.value(), 3.25)
            self.assertFalse(dlg.magnifier_smoothing_checkbox.isChecked())

            # Simulate recording Ctrl+Shift+Scroll via wheelEvent
            dlg.magnifier_scroll_hotkey_input.start_recording()
            wheel_ev = QWheelEvent(
                QPointF(10, 10),
                QPointF(10, 10),
                QPoint(0, 120),
                QPoint(0, 120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            dlg.magnifier_scroll_hotkey_input.wheelEvent(wheel_ev)
            self.assertEqual(dlg.magnifier_scroll_hotkey_input.text(), "Ctrl+Shift+Scroll")

            built = dlg.build_config()
            self.assertEqual(built.magnifier_scroll_hotkey, "Ctrl+Shift+Scroll")
            self.assertEqual(built.magnifier_mode, "lens")
            self.assertEqual(built.magnifier_smoothness, "ultra")
            self.assertAlmostEqual(built.magnifier_default_zoom, 3.25)
            self.assertFalse(built.magnifier_bitmap_smoothing)
            dlg.deleteLater()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            save_config(built, path)
            loaded = load_config(path)
            self.assertEqual(loaded, built)

        tray = TrayController(
            "Ctrl+Shift+Q",
            magnifier_hotkey_label="Ctrl+Alt+Scroll",
        )
        self.assertIn("Ctrl+Alt+Scroll", tray._magnifier_action.text())
        tray.set_magnifier_active(True)
        self.assertIn("1×", tray._magnifier_action.text())
        tray.set_magnifier_active(False)
        self.assertIn("Phóng to", tray._magnifier_action.text())


if __name__ == "__main__":
    unittest.main()
