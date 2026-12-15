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

DEFAULT_RESULT_SIZE_PRESET = "medium"
DEFAULT_RESULT_WINDOW_WIDTH = 1020
DEFAULT_RESULT_WINDOW_HEIGHT = 780
DEFAULT_RESULT_FONT_SIZE = 14
MIN_RESULT_WINDOW_WIDTH = 540
MAX_RESULT_WINDOW_WIDTH = 2560
MIN_RESULT_WINDOW_HEIGHT = 360
MAX_RESULT_WINDOW_HEIGHT = 1600
MIN_RESULT_FONT_SIZE = 10
MAX_RESULT_FONT_SIZE = 28

DEFAULT_MAGNIFIER_MODE = "fullscreen"
DEFAULT_MAGNIFIER_SMOOTHNESS = "smooth"
DEFAULT_MAGNIFIER_ZOOM = 2.5
MIN_MAGNIFIER_ZOOM = 1.25
MAX_MAGNIFIER_ZOOM = 10.0

MAGNIFIER_MODES: dict[str, str] = {
    "fullscreen": "Toàn màn hình mượt mà (như macOS — GPU)",
    "lens": "Kính lúp nổi theo chuột (Glass Loupe)",
}

MAGNIFIER_SMOOTHNESS_PRESETS: dict[str, tuple[str, float]] = {
    "snappy": ("Nhanh & nhạy", 24.0),
    "smooth": ("Mượt cân bằng (Khuyên dùng)", 14.0),
    "ultra": ("Siêu mượt (Trượt êm)", 8.5),
}

SELECTION_TOOLBAR_ORIENTATIONS: dict[str, str] = {
    "vertical": "Theo chiều dọc",
    "horizontal": "Theo chiều ngang",
}

RESULT_SIZE_PRESETS: dict[str, tuple[str, int, int]] = {
    "small": ("Nhỏ (800 × 600)", 800, 600),
    "medium": ("Vừa — Mặc định (1020 × 780)", 1020, 780),
    "large": ("Lớn (1280 × 900)", 1280, 900),
    "custom": ("Tùy chỉnh (Rộng × Cao)", DEFAULT_RESULT_WINDOW_WIDTH, DEFAULT_RESULT_WINDOW_HEIGHT),
}


def _clamp_int(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def _clamp_float(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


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
    result_size_preset: str = DEFAULT_RESULT_SIZE_PRESET
    result_window_width: int = DEFAULT_RESULT_WINDOW_WIDTH
    result_window_height: int = DEFAULT_RESULT_WINDOW_HEIGHT
    result_auto_expand: bool = True
    result_font_size: int = DEFAULT_RESULT_FONT_SIZE
    selection_toolbar_orientation: str = "vertical"
    magnifier_enabled: bool = True
    magnifier_scroll_hotkey: str = "Ctrl+Alt+Scroll"
    magnifier_toggle_hotkey: str = ""
    magnifier_mode: str = DEFAULT_MAGNIFIER_MODE
    magnifier_smoothness: str = DEFAULT_MAGNIFIER_SMOOTHNESS
    magnifier_default_zoom: float = DEFAULT_MAGNIFIER_ZOOM
    magnifier_bitmap_smoothing: bool = True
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

    def effective_result_window_size(self) -> tuple[int, int]:
        """Return the configured result window (width, height) clamped to valid bounds."""
        if self.result_size_preset in ("small", "medium", "large"):
            _, w, h = RESULT_SIZE_PRESETS[self.result_size_preset]
            return w, h
        return (
            _clamp_int(self.result_window_width, MIN_RESULT_WINDOW_WIDTH, MAX_RESULT_WINDOW_WIDTH),
            _clamp_int(self.result_window_height, MIN_RESULT_WINDOW_HEIGHT, MAX_RESULT_WINDOW_HEIGHT),
        )

    def effective_quick_popup_size(self) -> tuple[int, int]:
        """Return quick-translate popup (width, height) scaled proportionally to the result window."""
        base_w, base_h = self.effective_result_window_size()
        popup_w = round(base_w * 780 / DEFAULT_RESULT_WINDOW_WIDTH)
        popup_h = round(base_h * 440 / DEFAULT_RESULT_WINDOW_HEIGHT)
        return (
            _clamp_int(popup_w, 540, MAX_RESULT_WINDOW_WIDTH),
            _clamp_int(popup_h, 340, MAX_RESULT_WINDOW_HEIGHT),
        )

    def effective_result_font_size(self) -> int:
        """Return result text font size in pixels clamped to supported range."""
        return _clamp_int(self.result_font_size, MIN_RESULT_FONT_SIZE, MAX_RESULT_FONT_SIZE)

    def effective_magnifier_zoom(self) -> float:
        """Return default toggle zoom level clamped to supported range."""
        return _clamp_float(self.magnifier_default_zoom, MIN_MAGNIFIER_ZOOM, MAX_MAGNIFIER_ZOOM)


def load_config(path: Path = CONFIG_FILE) -> AppConfig:
    """Load configuration from disk, returning defaults if missing or invalid."""
    if not path.exists():
        return AppConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return AppConfig()

    defaults = asdict(AppConfig())
    filtered: dict[str, object] = {}
    for k, default_val in defaults.items():
        if k not in raw:
            continue
        val = raw[k]
        if type(default_val) is float:
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                filtered[k] = float(val)
        elif isinstance(val, type(default_val)) and not (isinstance(val, bool) and type(default_val) is int):
            filtered[k] = val
    if filtered.get("ai_mode") not in AI_MODES:
        filtered["ai_mode"] = AppConfig.ai_mode
    if filtered.get("ui_theme") not in UI_THEME_KEYS:
        filtered["ui_theme"] = DEFAULT_UI_THEME
    if filtered.get("result_size_preset") not in RESULT_SIZE_PRESETS:
        filtered["result_size_preset"] = DEFAULT_RESULT_SIZE_PRESET
    if filtered.get("magnifier_mode") not in MAGNIFIER_MODES:
        filtered["magnifier_mode"] = DEFAULT_MAGNIFIER_MODE
    if filtered.get("magnifier_smoothness") not in MAGNIFIER_SMOOTHNESS_PRESETS:
        filtered["magnifier_smoothness"] = DEFAULT_MAGNIFIER_SMOOTHNESS
    if filtered.get("selection_toolbar_orientation") not in SELECTION_TOOLBAR_ORIENTATIONS:
        filtered["selection_toolbar_orientation"] = "vertical"
    if "magnifier_default_zoom" in filtered:
        filtered["magnifier_default_zoom"] = _clamp_float(
            float(filtered["magnifier_default_zoom"]), MIN_MAGNIFIER_ZOOM, MAX_MAGNIFIER_ZOOM
        )
    if "result_window_width" in filtered:
        filtered["result_window_width"] = _clamp_int(
            filtered["result_window_width"], MIN_RESULT_WINDOW_WIDTH, MAX_RESULT_WINDOW_WIDTH
        )
    if "result_window_height" in filtered:
        filtered["result_window_height"] = _clamp_int(
            filtered["result_window_height"], MIN_RESULT_WINDOW_HEIGHT, MAX_RESULT_WINDOW_HEIGHT
        )
    if "result_font_size" in filtered:
        filtered["result_font_size"] = _clamp_int(
            filtered["result_font_size"], MIN_RESULT_FONT_SIZE, MAX_RESULT_FONT_SIZE
        )
    return AppConfig(**filtered)


def save_config(config: AppConfig, path: Path = CONFIG_FILE) -> None:
    """Persist configuration to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(config), indent=2, ensure_ascii=False), encoding="utf-8")
