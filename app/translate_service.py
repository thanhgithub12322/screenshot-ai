"""Text translation services: English->Vietnamese, Vietnamese->English, and Auto-detect->Vietnamese."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from google import genai
from google.genai import types

from app.config import DEFAULT_GEMINI_MODEL
from app.gemini_client import generate_with_fallback

TRANSLATION_MODES: dict[str, dict[str, str]] = {
    "en_vi": {
        "label": "Anh → Việt",
        "short_label": "🇬🇧 → 🇻🇳 Anh → Việt",
        "placeholder": "Nhập hoặc dán văn bản tiếng Anh cần dịch sang tiếng Việt...",
        "source_lang": "en",
        "target_lang": "vi",
    },
    "vi_en": {
        "label": "Việt → Anh",
        "short_label": "🇻🇳 → 🇬🇧 Việt → Anh",
        "placeholder": "Nhập hoặc dán văn bản tiếng Việt cần dịch sang tiếng Anh...",
        "source_lang": "vi",
        "target_lang": "en",
    },
    "auto_vi": {
        "label": "Tự động → Việt",
        "short_label": "✨ → 🇻🇳 Tự động → Việt",
        "placeholder": "Nhập hoặc dán văn bản bằng ngôn ngữ bất kỳ (Nhật, Hàn, Trung, Pháp, Anh...) để dịch sang tiếng Việt...",
        "source_lang": "auto",
        "target_lang": "vi",
    },
}

TRANSLATE_ENGINES: dict[str, str] = {
    "auto": "Tự động (Gemini nếu có API Key, không thì Google Dịch miễn phí)",
    "gemini": "Gemini AI (Dịch tự nhiên, ngữ cảnh tốt)",
    "google_free": "Google Dịch (Miễn phí, không cần API Key)",
}

_LANG_CODE_NAMES: dict[str, str] = {
    "af": "Tiếng Afrikaans",
    "ar": "Tiếng Ả Rập",
    "bg": "Tiếng Bulgaria",
    "bn": "Tiếng Bengal",
    "ca": "Tiếng Catalonia",
    "cs": "Tiếng Séc",
    "da": "Tiếng Đan Mạch",
    "de": "Tiếng Đức",
    "el": "Tiếng Hy Lạp",
    "en": "Tiếng Anh",
    "es": "Tiếng Tây Ban Nha",
    "et": "Tiếng Estonia",
    "fa": "Tiếng Ba Tư",
    "fi": "Tiếng Phần Lan",
    "fr": "Tiếng Pháp",
    "he": "Tiếng Do Thái",
    "hi": "Tiếng Hindi",
    "hr": "Tiếng Croatia",
    "hu": "Tiếng Hungary",
    "id": "Tiếng Indonesia",
    "it": "Tiếng Ý",
    "ja": "Tiếng Nhật",
    "km": "Tiếng Khmer",
    "ko": "Tiếng Hàn",
    "lo": "Tiếng Lào",
    "lt": "Tiếng Litva",
    "lv": "Tiếng Latvia",
    "ms": "Tiếng Mã Lai",
    "my": "Tiếng Myanmar",
    "nl": "Tiếng Hà Lan",
    "no": "Tiếng Na Uy",
    "pl": "Tiếng Ba Lan",
    "pt": "Tiếng Bồ Đào Nha",
    "ro": "Tiếng Romania",
    "ru": "Tiếng Nga",
    "sk": "Tiếng Slovakia",
    "sl": "Tiếng Slovenia",
    "sv": "Tiếng Thụy Điển",
    "th": "Tiếng Thái",
    "tl": "Tiếng Tagalog",
    "tr": "Tiếng Thổ Nhĩ Kỳ",
    "uk": "Tiếng Ukraina",
    "vi": "Tiếng Việt",
    "zh": "Tiếng Trung",
    "zh-cn": "Tiếng Trung (Giản thể)",
    "zh-tw": "Tiếng Trung (Phồn thể)",
}

_GOOGLE_TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
_MAX_CHUNK_CHARS = 3500
_LANG_HEADER_RE = re.compile(r"^\s*\[LANG:\s*([^\]]+)\]\s*\n?", re.IGNORECASE)
_SMART_HEADER_RE = re.compile(
    r"^\s*(?:\[DIR:\s*(vi_en|en_vi|auto_vi)\]\s*)?(?:\[LANG:\s*([^\]]+)\]\s*)?\n?",
    re.IGNORECASE,
)
_VIETNAMESE_UNIQUE_CHARS = frozenset(
    "đĐăĂơƠưƯ"
    "ảẢằẰắẮẳẲẵẴặẶ"
    "ầẦấẤẩẨẫẪậẬ"
    "ẻẺẽẼẹẸềỀếẾểỂễỄệỆ"
    "ỉỈĩĨịỊ"
    "ỏỎồỒốỐổỔỗỖộỘờỜớỚởỞỡỠợỢ"
    "ủỦũŨụỤừỪứỨửỬữỮựỰ"
    "ỳỲỷỶỹỸỵỴ"
)


@dataclass(frozen=True)
class TranslationResult:
    """Result returned by text translation backends."""

    translated_text: str
    mode: str
    engine_label: str
    detected_language: str = ""


def looks_like_vietnamese(text: str) -> bool:
    """Return True when ``text`` contains uniquely Vietnamese diacritics/letters."""
    return any(ch in _VIETNAMESE_UNIQUE_CHARS for ch in text)


def format_language_name(code: str) -> str:
    """Convert an ISO language code from Google Translate into a friendly Vietnamese label."""
    clean = (code or "").strip()
    if not clean:
        return ""
    lower = clean.lower()
    if lower in _LANG_CODE_NAMES:
        return _LANG_CODE_NAMES[lower]
    base = lower.split("-")[0]
    if base in _LANG_CODE_NAMES:
        return _LANG_CODE_NAMES[base]
    return clean.upper()


def _split_text_chunks(text: str, max_chars: int = _MAX_CHUNK_CHARS) -> list[str]:
    """Split long text on line boundaries so each request stays under URL limits."""
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for line in text.splitlines(keepends=True):
        if len(line) > max_chars:
            if current:
                chunks.append("".join(current))
                current = []
                current_len = 0
            for idx in range(0, len(line), max_chars):
                chunks.append(line[idx : idx + max_chars])
            continue

        if current_len + len(line) > max_chars and current:
            chunks.append("".join(current))
            current = []
            current_len = 0

        current.append(line)
        current_len += len(line)

    if current:
        chunks.append("".join(current))
    return chunks


def translate_with_google_free(
    text: str,
    mode: str,
    timeout: float = 12.0,
) -> TranslationResult:
    """Translate text via Google Translate's public GTX endpoint without requiring an API key."""
    if mode not in TRANSLATION_MODES:
        raise ValueError(f"Chế độ dịch không hợp lệ: {mode}")

    spec = TRANSLATION_MODES[mode]
    sl = spec["source_lang"]
    tl = spec["target_lang"]

    translated_parts: list[str] = []
    detected_code = ""

    for chunk in _split_text_chunks(text):
        params = urllib.parse.urlencode(
            {
                "client": "gtx",
                "sl": sl,
                "tl": tl,
                "dt": "t",
                "q": chunk,
            }
        )
        req = urllib.request.Request(
            f"{_GOOGLE_TRANSLATE_URL}?{params}",
            headers={"User-Agent": "Mozilla/5.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(f"Không thể kết nối Google Dịch: {exc}") from exc

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Dữ liệu phản hồi từ Google Dịch không hợp lệ.") from exc

        segments = payload[0] if isinstance(payload, list) and payload else []
        part_text = "".join(seg[0] for seg in segments if isinstance(seg, list) and seg and seg[0])
        translated_parts.append(part_text)

        if not detected_code and isinstance(payload, list) and len(payload) > 2 and isinstance(payload[2], str):
            detected_code = payload[2]

    final_text = "".join(translated_parts).strip()
    detected_label = format_language_name(detected_code) if mode == "auto_vi" else ""
    return TranslationResult(
        translated_text=final_text,
        mode=mode,
        engine_label="Google Dịch (Miễn phí)",
        detected_language=detected_label,
    )


def _gemini_instructions_for_mode(mode: str) -> tuple[str, str]:
    """Return (system_instruction, user_prompt_prefix) for the translation mode."""
    if mode == "en_vi":
        return (
            "Bạn là chuyên gia dịch thuật Anh - Việt. Hãy dịch chính xác, tự nhiên và mạch lạc văn bản tiếng Anh "
            "sang tiếng Việt. Giữ nguyên định dạng, xuống dòng, danh sách, code hoặc thuật ngữ cần thiết. "
            "Chỉ trả về bản dịch tiếng Việt, không thêm lời dẫn hay giải thích.",
            "Dịch đoạn văn bản tiếng Anh sau sang tiếng Việt:\n\n",
        )
    if mode == "vi_en":
        return (
            "You are an expert Vietnamese-to-English translator. Translate the Vietnamese input accurately into "
            "natural, idiomatic English. Preserve line breaks, lists, formatting, and technical terms. "
            "Return ONLY the English translation with no preamble or extra explanation.",
            "Translate the following Vietnamese text into English:\n\n",
        )
    if mode == "auto_vi":
        return (
            "Bạn là chuyên gia dịch thuật đa ngôn ngữ. Hãy tự động nhận diện ngôn ngữ của văn bản đầu vào "
            "và dịch chính xác, tự nhiên sang tiếng Việt (giữ nguyên định dạng, xuống dòng, code). "
            "Dòng đầu tiên hãy ghi đúng định dạng `[LANG: <tên ngôn ngữ gốc bằng tiếng Việt>]`, "
            "sau đó xuống dòng và chỉ ghi bản dịch tiếng Việt, không thêm lời giải thích.",
            "Nhận diện ngôn ngữ và dịch văn bản sau sang tiếng Việt:\n\n",
        )
    raise ValueError(f"Chế độ dịch không hợp lệ: {mode}")


def translate_with_gemini(
    text: str,
    mode: str,
    api_key: str,
    model: str = DEFAULT_GEMINI_MODEL,
) -> TranslationResult:
    """Translate text using Gemini API with automatic model fallback."""
    clean_key = api_key.strip()
    if not clean_key:
        raise ValueError("Chưa cấu hình Gemini API Key. Hãy mở Cài đặt (⚙️) hoặc chọn Google Dịch miễn phí.")

    system_instruction, prefix = _gemini_instructions_for_mode(mode)
    client = genai.Client(api_key=clean_key)

    response, used_model = generate_with_fallback(
        client=client,
        model=model,
        contents=[types.Part.from_text(text=f"{prefix}{text}")],
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.2,
        ),
    )
    raw_output = (response.text or "").strip()
    detected_language = ""

    if mode == "auto_vi" and raw_output:
        match = _LANG_HEADER_RE.match(raw_output)
        if match:
            detected_language = match.group(1).strip()
            raw_output = raw_output[match.end() :].strip()

    return TranslationResult(
        translated_text=raw_output or "(Gemini không trả về bản dịch nào.)",
        mode=mode,
        engine_label=f"Gemini ({used_model})",
        detected_language=detected_language,
    )


def translate_text(
    text: str,
    mode: str = "en_vi",
    *,
    api_key: str = "",
    model: str = DEFAULT_GEMINI_MODEL,
    engine: str = "auto",
) -> TranslationResult:
    """Translate ``text`` according to ``mode`` ('en_vi', 'vi_en', or 'auto_vi')."""
    if mode not in TRANSLATION_MODES:
        raise ValueError(f"Chế độ dịch không hợp lệ: {mode}")

    clean_text = text.strip()
    if not clean_text:
        raise ValueError("Vui lòng nhập văn bản cần dịch.")

    if engine not in TRANSLATE_ENGINES:
        raise ValueError(f"Engine dịch không hợp lệ: {engine}")

    resolved_engine = engine
    if resolved_engine == "auto":
        resolved_engine = "gemini" if api_key.strip() else "google_free"

    if resolved_engine == "gemini":
        return translate_with_gemini(clean_text, mode=mode, api_key=api_key, model=model)
    return translate_with_google_free(clean_text, mode=mode)


def translate_smart_with_gemini(
    text: str,
    api_key: str,
    model: str = DEFAULT_GEMINI_MODEL,
) -> TranslationResult:
    """Detect language and translate VI->EN, EN->VI, or Other->VI in a single Gemini call."""
    clean_key = api_key.strip()
    if not clean_key:
        raise ValueError("Chưa cấu hình Gemini API Key. Hãy mở Cài đặt (⚙️) hoặc chọn Google Dịch miễn phí.")

    system_instruction = (
        "You are an expert multilingual translator. Detect the primary language of the input text and translate "
        "strictly according to these rules:\n"
        "1. If the input is Vietnamese (even if it contains English technical terms/loanwords), translate it into "
        "natural, idiomatic English. Use dir `vi_en` and lang `Tiếng Việt`.\n"
        "2. If the input is English, translate it into natural, fluent Vietnamese. Use dir `en_vi` and lang `Tiếng Anh`.\n"
        "3. If the input is any other language (neither Vietnamese nor English), translate it into natural, fluent "
        "Vietnamese. Use dir `auto_vi` and lang `<source language name in Vietnamese>`.\n\n"
        "Format your response STRICTLY as:\n"
        "[DIR: <vi_en|en_vi|auto_vi>] [LANG: <language name in Vietnamese>]\n"
        "<translated text only, preserving line breaks, lists, formatting, and technical terms, with no preamble>"
    )
    client = genai.Client(api_key=clean_key)
    response, used_model = generate_with_fallback(
        client=client,
        model=model,
        contents=[types.Part.from_text(text=f"Detect language and translate:\n\n{text}")],
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.2,
        ),
    )
    raw_output = (response.text or "").strip()
    resolved_mode = "vi_en" if looks_like_vietnamese(text) else "auto_vi"
    detected_language = ""

    if raw_output:
        match = _SMART_HEADER_RE.match(raw_output)
        if match and (match.group(1) or match.group(2)):
            if match.group(1):
                resolved_mode = match.group(1).lower()
            if match.group(2):
                detected_language = match.group(2).strip()
            raw_output = raw_output[match.end() :].strip()

    if not detected_language:
        if resolved_mode == "vi_en":
            detected_language = "Tiếng Việt"
        elif resolved_mode == "en_vi":
            detected_language = "Tiếng Anh"
    elif resolved_mode not in ("vi_en", "en_vi", "auto_vi"):
        resolved_mode = "vi_en" if detected_language.lower() == "tiếng việt" else "auto_vi"

    return TranslationResult(
        translated_text=raw_output or "(Gemini không trả về bản dịch nào.)",
        mode=resolved_mode,
        engine_label=f"Gemini ({used_model})",
        detected_language=detected_language,
    )


def translate_text_smart(
    text: str,
    *,
    api_key: str = "",
    model: str = DEFAULT_GEMINI_MODEL,
    engine: str = "auto",
) -> TranslationResult:
    """Smart translation: Vietnamese->English, English->Vietnamese, Other->Vietnamese."""
    clean_text = text.strip()
    if not clean_text:
        raise ValueError("Vui lòng nhập hoặc bôi đen văn bản cần dịch.")

    if engine not in TRANSLATE_ENGINES:
        raise ValueError(f"Engine dịch không hợp lệ: {engine}")

    resolved_engine = engine
    if resolved_engine == "auto":
        resolved_engine = "gemini" if api_key.strip() else "google_free"

    if resolved_engine == "gemini":
        return translate_smart_with_gemini(clean_text, api_key=api_key, model=model)

    if looks_like_vietnamese(clean_text):
        res_vi = translate_with_google_free(clean_text, mode="vi_en")
        return TranslationResult(
            translated_text=res_vi.translated_text,
            mode="vi_en",
            engine_label=res_vi.engine_label,
            detected_language="Tiếng Việt",
        )

    res_auto = translate_with_google_free(clean_text, mode="auto_vi")
    if res_auto.detected_language == "Tiếng Việt":
        res_vi = translate_with_google_free(clean_text, mode="vi_en")
        return TranslationResult(
            translated_text=res_vi.translated_text,
            mode="vi_en",
            engine_label=res_vi.engine_label,
            detected_language="Tiếng Việt",
        )
    if res_auto.detected_language == "Tiếng Anh":
        return TranslationResult(
            translated_text=res_auto.translated_text,
            mode="en_vi",
            engine_label=res_auto.engine_label,
            detected_language="Tiếng Anh",
        )
    return res_auto
