"""OCR services: Tesseract (Vietnamese+English offline), Windows WinRT OCR, and Gemini Vision OCR."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import re
from pathlib import Path

from PIL import Image, ImageOps, ImageStat
from PySide6.QtCore import QPointF, QRect, QRectF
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


@dataclass(frozen=True)
class InlineCharBox:
    """Single recognized character with bounding box in source pixel coordinates."""

    char: str
    x1: float
    y1: float
    x2: float
    y2: float


@dataclass(frozen=True)
class InlineWordBox:
    """Recognized word with bounding box and per-character boxes."""

    text: str
    x1: float
    y1: float
    x2: float
    y2: float
    chars: tuple[InlineCharBox, ...] = ()
    end_of_line: bool = False


@dataclass(frozen=True)
class InlineLineBox:
    """Recognized text line composed of ordered words."""

    words: tuple[InlineWordBox, ...]
    x1: float
    y1: float
    x2: float
    y2: float


@dataclass(frozen=True)
class InlineCharCell:
    """Flattened selectable character entry mapped to overlay logical coordinates."""

    char: str
    rect: QRectF
    word_idx: int
    line_idx: int
    is_space: bool = False
    is_newline: bool = False


@dataclass
class InlineTextDocument:
    """Selectable inline text layout mapped to logical overlay coordinates."""

    word_rects: list[QRectF] = field(default_factory=list)
    line_rects: list[QRectF] = field(default_factory=list)
    cells: list[InlineCharCell] = field(default_factory=list)
    _line_cell_ranges: list[tuple[int, int, QRectF]] = field(default_factory=list)
    _word_cell_ranges: list[tuple[int, int]] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not self.word_rects

    def word_count(self) -> int:
        return len(self.word_rects)

    def char_count(self) -> int:
        return len(self.cells)

    def full_text(self) -> str:
        if not self.cells:
            return ""
        return self.extract_range(0, len(self.cells) - 1)

    @classmethod
    def from_pixel_lines(
        cls,
        lines: list[InlineLineBox],
        image_size: tuple[int, int],
        target_rect: QRect,
    ) -> "InlineTextDocument":
        """Map pixel-space OCR lines into logical overlay coordinates inside ``target_rect``."""
        doc = cls()
        img_w = max(1, image_size[0])
        img_h = max(1, image_size[1])
        sx = target_rect.width() / img_w
        sy = target_rect.height() / img_h
        ox = float(target_rect.left())
        oy = float(target_rect.top())

        def map_rect(x1: float, y1: float, x2: float, y2: float) -> QRectF:
            rx1 = ox + max(0.0, min(float(img_w), x1)) * sx
            ry1 = oy + max(0.0, min(float(img_h), y1)) * sy
            rx2 = ox + max(0.0, min(float(img_w), x2)) * sx
            ry2 = oy + max(0.0, min(float(img_h), y2)) * sy
            return QRectF(rx1, ry1, max(1.0, rx2 - rx1), max(1.0, ry2 - ry1))

        for line_idx, line in enumerate(lines):
            if not line.words:
                continue
            lrect = map_rect(line.x1, line.y1, line.x2, line.y2)
            doc.line_rects.append(lrect)
            line_start_cell = len(doc.cells)

            for w_pos, word in enumerate(line.words):
                wrect = map_rect(word.x1, word.y1, word.x2, word.y2)
                word_idx = len(doc.word_rects)
                doc.word_rects.append(wrect)
                word_start_cell = len(doc.cells)

                if word.chars and len(word.chars) == len(word.text):
                    for ch_box in word.chars:
                        crect = map_rect(ch_box.x1, word.y1, ch_box.x2, word.y2)
                        doc.cells.append(
                            InlineCharCell(
                                char=ch_box.char,
                                rect=crect,
                                word_idx=word_idx,
                                line_idx=line_idx,
                            )
                        )
                else:
                    n = max(1, len(word.text))
                    step_w = wrect.width() / n
                    for ci, ch in enumerate(word.text):
                        crect = QRectF(
                            wrect.left() + ci * step_w,
                            wrect.top(),
                            max(1.0, step_w),
                            wrect.height(),
                        )
                        doc.cells.append(
                            InlineCharCell(
                                char=ch,
                                rect=crect,
                                word_idx=word_idx,
                                line_idx=line_idx,
                            )
                        )

                doc._word_cell_ranges.append((word_start_cell, len(doc.cells) - 1))

                if w_pos < len(line.words) - 1:
                    next_word = line.words[w_pos + 1]
                    next_left = ox + max(0.0, min(float(img_w), next_word.x1)) * sx
                    gap_left = wrect.right()
                    gap_w = max(1.0, next_left - gap_left)
                    gap_rect = QRectF(gap_left, lrect.top(), gap_w, lrect.height())
                    doc.cells.append(
                        InlineCharCell(
                            char=" ",
                            rect=gap_rect,
                            word_idx=word_idx,
                            line_idx=line_idx,
                            is_space=True,
                        )
                    )

            line_end_cell = len(doc.cells) - 1
            doc._line_cell_ranges.append((line_start_cell, line_end_cell, lrect))

            if line_idx < len(lines) - 1:
                doc.cells.append(
                    InlineCharCell(
                        char="\n",
                        rect=QRectF(lrect.right(), lrect.top(), 1.0, lrect.height()),
                        word_idx=len(doc.word_rects) - 1,
                        line_idx=line_idx,
                        is_newline=True,
                    )
                )

        return doc

    def hit_test_word(self, pos: QPointF, padding: float = 5.0) -> int | None:
        """Return the word index if ``pos`` falls inside a word rect (expanded by ``padding``)."""
        for idx, rect in enumerate(self.word_rects):
            if rect.adjusted(-padding, -padding, padding, padding).contains(pos):
                return idx
        return None

    def hit_test_char(self, pos: QPointF, padding: float = 6.0) -> int | None:
        """Return the character index under/near ``pos``, or None if outside text words."""
        word_idx = self.hit_test_word(pos, padding=padding)
        if word_idx is None:
            return None
        start_c, end_c = self._word_cell_ranges[word_idx]
        best_idx = start_c
        best_dist = float("inf")
        for idx in range(start_c, end_c + 1):
            cell = self.cells[idx]
            cx = cell.rect.center().x()
            dist = abs(pos.x() - cx)
            if dist < best_dist:
                best_dist = dist
                best_idx = idx
        return best_idx

    def nearest_char_index(self, pos: QPointF) -> int | None:
        """Resolve ``pos`` to the nearest character cell in reading order (used while dragging)."""
        if not self._line_cell_ranges:
            return None

        best_line = 0
        best_dy = float("inf")
        for line_idx, (_s, _e, lrect) in enumerate(self._line_cell_ranges):
            if lrect.top() <= pos.y() <= lrect.bottom():
                dy = 0.0
            else:
                dy = min(abs(pos.y() - lrect.top()), abs(pos.y() - lrect.bottom()))
            if dy < best_dy:
                best_dy = dy
                best_line = line_idx

        start_c, end_c, _lrect = self._line_cell_ranges[best_line]
        if pos.x() <= self.cells[start_c].rect.left():
            return start_c
        if pos.x() >= self.cells[end_c].rect.right():
            return end_c

        best_idx = start_c
        best_dx = float("inf")
        for idx in range(start_c, end_c + 1):
            cell = self.cells[idx]
            if cell.is_newline:
                continue
            dx = abs(pos.x() - cell.rect.center().x())
            if dx < best_dx:
                best_dx = dx
                best_idx = idx
        return best_idx

    def word_bounds_at(self, char_idx: int) -> tuple[int, int]:
        """Return ``(start_char_idx, end_char_idx)`` for the word containing ``char_idx``."""
        if not self.cells:
            return 0, 0
        clamped = max(0, min(len(self.cells) - 1, char_idx))
        word_idx = self.cells[clamped].word_idx
        return self._word_cell_ranges[word_idx]

    def extract_range(self, start_idx: int, end_idx: int) -> str:
        """Extract selected text between ``start_idx`` and ``end_idx`` (inclusive, either order)."""
        if not self.cells:
            return ""
        lo = max(0, min(start_idx, end_idx))
        hi = min(len(self.cells) - 1, max(start_idx, end_idx))
        if hi < lo:
            return ""
        raw = "".join(self.cells[i].char for i in range(lo, hi + 1))
        lines = [ln.strip() for ln in raw.split("\n")]
        return "\n".join(ln for ln in lines if ln or len(lines) > 1).strip("\n")

    def selection_rects(self, start_idx: int, end_idx: int) -> list[QRectF]:
        """Return merged per-line selection highlight rectangles for ``[start_idx..end_idx]``."""
        if not self.cells:
            return []
        lo = max(0, min(start_idx, end_idx))
        hi = min(len(self.cells) - 1, max(start_idx, end_idx))
        if hi < lo:
            return []

        per_line: dict[int, QRectF] = {}
        for i in range(lo, hi + 1):
            cell = self.cells[i]
            if cell.is_newline:
                continue
            r = cell.rect
            if cell.line_idx not in per_line:
                per_line[cell.line_idx] = QRectF(r)
            else:
                per_line[cell.line_idx] = per_line[cell.line_idx].united(r)
        return [rect.adjusted(-1.5, -1.5, 1.5, 1.5) for rect in per_line.values()]


def _prepare_inline_tesseract_image(image: Image.Image) -> tuple[Image.Image, int, int]:
    """Preprocess cropped screenshot for fast word/symbol box extraction.

    Returns ``(prepared_gray_image, scale, border)``.
    """
    gray = ImageOps.grayscale(image)
    if ImageStat.Stat(gray).mean[0] < 128:
        gray = ImageOps.invert(gray)
    gray = ImageOps.autocontrast(gray, cutoff=1)

    scale = 2 if (gray.height < 180 or gray.width < 320) else 1
    if scale > 1:
        gray = gray.resize((gray.width * scale, gray.height * scale), Image.Resampling.LANCZOS)

    border = 16
    return ImageOps.expand(gray, border=border, fill=255), scale, border


def _extract_inline_boxes_tesseract(image: Image.Image, tessdata_dir: Path) -> list[InlineLineBox]:
    import tesserocr

    langs = _resolve_tesseract_langs(tessdata_dir)
    processed, scale, border = _prepare_inline_tesseract_image(image)
    img_w, img_h = float(image.width), float(image.height)

    def to_src_x(vx: float) -> float:
        return max(0.0, min(img_w, (vx - border) / scale))

    def to_src_y(vy: float) -> float:
        return max(0.0, min(img_h, (vy - border) / scale))

    lines: list[InlineLineBox] = []
    cur_words: list[InlineWordBox] = []
    cur_word_chars: list[InlineCharBox] = []

    def flush_line() -> None:
        if not cur_words:
            return
        lx1 = min(w.x1 for w in cur_words)
        ly1 = min(w.y1 for w in cur_words)
        lx2 = max(w.x2 for w in cur_words)
        ly2 = max(w.y2 for w in cur_words)
        lines.append(InlineLineBox(words=tuple(cur_words), x1=lx1, y1=ly1, x2=lx2, y2=ly2))
        cur_words.clear()

    with tesserocr.PyTessBaseAPI(
        path=str(tessdata_dir),
        lang=langs,
        psm=tesserocr.PSM.AUTO,
    ) as api:
        api.SetVariable("user_defined_dpi", "300")
        api.SetVariable("preserve_interword_spaces", "1")
        api.SetImage(processed)
        api.Recognize()
        ri = api.GetIterator()
        if ri is not None:
            while True:
                sym = ri.GetUTF8Text(tesserocr.RIL.SYMBOL)
                sbox = ri.BoundingBox(tesserocr.RIL.SYMBOL)
                eow = ri.IsAtFinalElement(tesserocr.RIL.WORD, tesserocr.RIL.SYMBOL)
                eol = ri.IsAtFinalElement(tesserocr.RIL.TEXTLINE, tesserocr.RIL.SYMBOL)

                if sym and sbox is not None and sym.strip():
                    sx1 = to_src_x(sbox[0])
                    sy1 = to_src_y(sbox[1])
                    sx2 = to_src_x(sbox[2])
                    sy2 = to_src_y(sbox[3])
                    if sx2 > sx1 and sy2 > sy1:
                        cur_word_chars.append(InlineCharBox(char=sym, x1=sx1, y1=sy1, x2=sx2, y2=sy2))

                if eow:
                    wtext = (ri.GetUTF8Text(tesserocr.RIL.WORD) or "").strip()
                    wbox = ri.BoundingBox(tesserocr.RIL.WORD)
                    if wtext and wbox is not None:
                        wx1 = to_src_x(wbox[0])
                        wy1 = to_src_y(wbox[1])
                        wx2 = to_src_x(wbox[2])
                        wy2 = to_src_y(wbox[3])
                        if wx2 - wx1 >= 2.0 and wy2 - wy1 >= 2.0:
                            chars_tuple = tuple(cur_word_chars) if len(cur_word_chars) == len(wtext) else ()
                            cur_words.append(
                                InlineWordBox(
                                    text=wtext,
                                    x1=wx1,
                                    y1=wy1,
                                    x2=wx2,
                                    y2=wy2,
                                    chars=chars_tuple,
                                    end_of_line=eol,
                                )
                            )
                    cur_word_chars.clear()

                if eol:
                    flush_line()

                if not ri.Next(tesserocr.RIL.SYMBOL):
                    break

    flush_line()
    return lines


async def _extract_inline_boxes_winrt(image: Image.Image) -> list[InlineLineBox]:
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter

    scale = 2 if (image.width < 120 or image.height < 60) else 1
    rgba = image.convert("RGBA")
    if scale > 1:
        rgba = rgba.resize((rgba.width * scale, rgba.height * scale), Image.Resampling.LANCZOS)

    writer = DataWriter()
    writer.write_bytes(rgba.tobytes("raw", "RGBA"))
    buffer = writer.detach_buffer()
    bitmap = SoftwareBitmap.create_copy_from_buffer(
        buffer,
        BitmapPixelFormat.RGBA8,
        rgba.width,
        rgba.height,
        BitmapAlphaMode.PREMULTIPLIED,
    )
    available_langs = list(OcrEngine.available_recognizer_languages)
    vi_lang = next((lang for lang in available_langs if lang.language_tag.lower().startswith("vi")), None)
    engine = (
        OcrEngine.try_create_from_language(vi_lang)
        if vi_lang is not None
        else OcrEngine.try_create_from_user_profile_languages()
    )
    if engine is None and available_langs:
        engine = OcrEngine.try_create_from_language(available_langs[0])
    if engine is None:
        return []

    result = await engine.recognize_async(bitmap)
    lines: list[InlineLineBox] = []
    for line in result.lines:
        words: list[InlineWordBox] = []
        raw_words = list(line.words)
        for idx, w in enumerate(raw_words):
            text = (w.text or "").strip()
            if not text:
                continue
            r = w.bounding_rect
            wx1 = r.x / scale
            wy1 = r.y / scale
            wx2 = (r.x + r.width) / scale
            wy2 = (r.y + r.height) / scale
            words.append(
                InlineWordBox(
                    text=text,
                    x1=wx1,
                    y1=wy1,
                    x2=wx2,
                    y2=wy2,
                    end_of_line=(idx == len(raw_words) - 1),
                )
            )
        if words:
            lines.append(
                InlineLineBox(
                    words=tuple(words),
                    x1=min(w.x1 for w in words),
                    y1=min(w.y1 for w in words),
                    x2=max(w.x2 for w in words),
                    y2=max(w.y2 for w in words),
                )
            )
    return lines


def extract_inline_text_boxes(
    image: Image.Image,
    tessdata_dir: Path = TESSDATA_DIR,
) -> list[InlineLineBox]:
    """Extract word and character bounding boxes from ``image`` for inline overlay selection."""
    if image.width < 8 or image.height < 8:
        return []
    try:
        return _extract_inline_boxes_tesseract(image, tessdata_dir=tessdata_dir)
    except Exception:
        try:
            return asyncio.run(_extract_inline_boxes_winrt(image))
        except Exception:
            return []
