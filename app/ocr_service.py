"""OCR services: Tesseract (Vietnamese+English offline), Windows WinRT OCR, and Gemini Vision OCR."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from PIL import Image, ImageOps, ImageStat
from google import genai
from google.genai import types

from app.capture import pil_to_png_bytes
from app.config import DEFAULT_GEMINI_MODEL
from app.gemini_client import generate_with_fallback
from app.startup import get_tessdata_dir

TESSDATA_DIR = get_tessdata_dir()

_OCR_PROMPT = (
    "Extract all visible text from this image accurately. "
    "Pay special attention to preserving exact Vietnamese diacritics and tone marks "
    "(e.g., ă, â, đ, ê, ô, ơ, ư, sắc, huyền, hỏi, ngã, nặng), line breaks, spacing, and structure. "
    "Return ONLY the extracted text with no preamble, no explanation, and no surrounding quotes or markdown code fences."
)


def _prepare_winrt_image(image: Image.Image) -> Image.Image:
    """Ensure the image is large enough for Windows OCR and in RGBA format."""
    rgba = image.convert("RGBA")
    if rgba.width < 120 or rgba.height < 60:
        rgba = rgba.resize((rgba.width * 2, rgba.height * 2), Image.Resampling.LANCZOS)
    return rgba


def _prepare_tesseract_image(image: Image.Image) -> Image.Image:
    """Preprocess screenshot crop for accurate Vietnamese Tesseract recognition."""
    gray = ImageOps.grayscale(image)

    # Dark-mode screenshots (light text on dark background) hurt Tesseract accuracy unless inverted.
    mean_luminance = ImageStat.Stat(gray).mean[0]
    if mean_luminance < 128:
        gray = ImageOps.invert(gray)

    # Boost contrast on muted/gray UI text before upscaling.
    gray = ImageOps.autocontrast(gray, cutoff=1)

    # Upscale UI-sized screenshots so stacked Vietnamese diacritics have sufficient pixel detail.
    if gray.height < 220 or gray.width < 400:
        scale = 3
    elif max(gray.width, gray.height) < 1800:
        scale = 2
    else:
        scale = 1

    if scale > 1:
        gray = gray.resize((gray.width * scale, gray.height * scale), Image.Resampling.LANCZOS)

    # Add quiet white margin around the cropped text block.
    return ImageOps.expand(gray, border=32, fill=255)


def _resolve_tesseract_langs(tessdata_dir: Path) -> str:
    """Choose best Tesseract language in tessdata_dir.

    Prefer 'vie' alone when present because vie.traineddata already covers ASCII
    English while preventing eng from stripping Vietnamese diacritics.
    """
    if (tessdata_dir / "vie.traineddata").exists():
        return "vie"
    if (tessdata_dir / "eng.traineddata").exists():
        return "eng"
    raise RuntimeError(
        f"Không tìm thấy dữ liệu ngôn ngữ Tesseract trong '{tessdata_dir}'. "
        "Cần ít nhất file vie.traineddata hoặc eng.traineddata."
    )


def ocr_with_tesseract(image: Image.Image, tessdata_dir: Path = TESSDATA_DIR) -> str:
    """Extract Vietnamese and English text offline using Tesseract (tesserocr)."""
    import tesserocr

    langs = _resolve_tesseract_langs(tessdata_dir)
    processed = _prepare_tesseract_image(image)

    with tesserocr.PyTessBaseAPI(
        path=str(tessdata_dir),
        lang=langs,
        psm=tesserocr.PSM.SINGLE_BLOCK,
    ) as api:
        api.SetVariable("user_defined_dpi", "300")
        api.SetVariable("preserve_interword_spaces", "1")
        api.SetImage(processed)
        raw_text = api.GetUTF8Text() or ""

    normalized = re.sub(r"\n{3,}", "\n\n", raw_text)
    return normalized.strip()


async def _run_winrt_ocr(image: Image.Image) -> str:
    """Run Windows WinRT OCR asynchronously on a PIL image."""
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter

    prepared = _prepare_winrt_image(image)
    writer = DataWriter()
    writer.write_bytes(prepared.tobytes("raw", "RGBA"))
    buffer = writer.detach_buffer()

    bitmap = SoftwareBitmap.create_copy_from_buffer(
        buffer,
        BitmapPixelFormat.RGBA8,
        prepared.width,
        prepared.height,
        BitmapAlphaMode.PREMULTIPLIED,
    )

    available_langs = list(OcrEngine.available_recognizer_languages)
    vi_lang = next((lang for lang in available_langs if lang.language_tag.lower().startswith("vi")), None)

    if vi_lang is not None:
        engine = OcrEngine.try_create_from_language(vi_lang)
    else:
        engine = OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            if not available_langs:
                raise RuntimeError("Không tìm thấy gói ngôn ngữ Windows OCR nào trên máy.")
            engine = OcrEngine.try_create_from_language(available_langs[0])

    result = await engine.recognize_async(bitmap)
    lines = [line.text for line in result.lines if line.text.strip()]
    if lines:
        return "\n".join(lines).strip()
    return (result.text or "").strip()


def ocr_with_windows(image: Image.Image) -> str:
    """Extract text using built-in Windows OCR (offline)."""
    return asyncio.run(_run_winrt_ocr(image))


def _ocr_with_gemini_and_model(
    image: Image.Image,
    api_key: str,
    model: str = DEFAULT_GEMINI_MODEL,
) -> tuple[str, str]:
    """Extract text using Gemini Vision API and return ``(text, actual_model_used)``."""
    if not api_key.strip():
        raise ValueError("Chưa cấu hình Gemini API Key. Hãy mở Cài đặt để nhập API Key.")

    client = genai.Client(api_key=api_key.strip())
    image_part = types.Part.from_bytes(data=pil_to_png_bytes(image), mime_type="image/png")
    response, used_model = generate_with_fallback(
        client=client,
        model=model,
        contents=[image_part, _OCR_PROMPT],
        config=types.GenerateContentConfig(temperature=0.0),
    )
    return (response.text or "").strip(), used_model


def ocr_with_gemini(image: Image.Image, api_key: str, model: str = DEFAULT_GEMINI_MODEL) -> str:
    """Extract text using Gemini Vision API."""
    text, _used_model = _ocr_with_gemini_and_model(image, api_key=api_key, model=model)
    return text


def extract_text(
    image: Image.Image,
    mode: str,
    api_key: str = "",
    model: str = DEFAULT_GEMINI_MODEL,
) -> tuple[str, str]:
    """Extract text using the selected mode ('tesseract', 'windows', or 'gemini').

    Returns (extracted_text, engine_label).
    """
    if mode == "gemini":
        text, used_model = _ocr_with_gemini_and_model(image, api_key=api_key, model=model)
        return text, f"Gemini ({used_model})"
    if mode == "tesseract":
        text = ocr_with_tesseract(image)
        return text, "Tesseract (Tiếng Việt Offline)"
    if mode == "windows":
        text = ocr_with_windows(image)
        return text, "Windows OCR (Offline)"
    raise ValueError(f"Unsupported OCR mode: {mode}")
