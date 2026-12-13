"""Application configuration management."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from app.version import DEFAULT_GITHUB_REPO

CONFIG_DIR = Path.home() / ".screenshot_ai"
CONFIG_FILE = CONFIG_DIR / "config.json"

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

AVAILABLE_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.6-flash",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
]

FALLBACK_GEMINI_MODELS = (
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.6-flash",
    "gemini-3.7-flash",
)

OCR_MODES = {
    "auto": "Tự động (Gemini nếu có API Key, không thì Tesseract Tiếng Việt)",
    "tesseract": "Tesseract Offline (Tiếng Việt + Tiếng Anh, miễn phí)",
    "gemini": "Gemini Vision OCR (Chính xác cao với chữ viết tay, bảng, code)",
    "windows": "Windows OCR (Offline theo gói ngôn ngữ Windows)",
}

AI_MODES = {
    "google_ai_mode": "Mở Google AI Mode trên trình duyệt (tự dán ảnh + câu hỏi)",
    "gemini_api": "Hỏi trực tiếp trong app bằng Gemini API",
}

DEFAULT_UI_THEME = "lavender_blue"
UI_THEME_KEYS: tuple[str, ...] = (
    "lavender_blue",
    "peach_coral",
    "sage_beige",
    "pink_lilac",
    "sky_mint",
    "dark_neon",
)


@dataclass
class AppConfig:
    """Persisted user configuration for Screenshot AI."""

    hotkey: str = "Ctrl+Shift+Q"
    secondary_hotkey: str = "Alt+Q"
    translate_hotkey: str = ""
    selection_translate_hotkey: str = "Alt+W"
    gemini_api_key: str = ""
    gemini_model: str = DEFAULT_GEMINI_MODEL
    ocr_mode: str = "auto"
    ai_mode: str = "google_ai_mode"
    response_language: str = "Tiếng Việt"
    ui_theme: str = DEFAULT_UI_THEME
    github_repo: str = DEFAULT_GITHUB_REPO
    auto_check_updates: bool = True

    def effective_api_key(self) -> str:
        """Return configured API key or fall back to GEMINI_API_KEY env var."""
        return (self.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")).strip()

    def effective_github_repo(self) -> str:
        """Return configured GitHub repo or fall back to build default."""
        return (self.github_repo or DEFAULT_GITHUB_REPO).strip()

    def effective_ocr_mode(self) -> str:
        """Resolve 'auto' OCR mode to 'gemini' or offline 'tesseract'."""
        if self.ocr_mode == "auto":
            return "gemini" if self.effective_api_key() else "tesseract"
        return self.ocr_mode


def load_config(path: Path = CONFIG_FILE) -> AppConfig:
    """Load configuration from disk, returning defaults if missing or invalid."""
    if not path.exists():
        return AppConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return AppConfig()

    defaults = asdict(AppConfig())
    filtered = {k: raw[k] for k in defaults if k in raw and isinstance(raw[k], type(defaults[k]))}
    if filtered.get("ai_mode") not in AI_MODES:
        filtered["ai_mode"] = AppConfig.ai_mode
    if filtered.get("ui_theme") not in UI_THEME_KEYS:
        filtered["ui_theme"] = DEFAULT_UI_THEME
    return AppConfig(**filtered)


def save_config(config: AppConfig, path: Path = CONFIG_FILE) -> None:
    """Persist configuration to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(config), indent=2, ensure_ascii=False), encoding="utf-8")
