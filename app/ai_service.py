"""Gemini multimodal Q&A service for captured screenshots."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image
from google import genai
from google.genai import types

from app.capture import pil_to_png_bytes
from app.config import DEFAULT_GEMINI_MODEL
from app.gemini_client import generate_with_fallback

GOOGLE_AI_MODE_URL = "https://www.google.com/search?udm=50"

CANONICAL_TEST_NAMES = (
    "ccrp, fsaa, cprog, cortisol, t4, feline t4, tsh, tgaa, c-rln, chba1c, fhba1c, "
    "cpl, fpl, ccys-c, fcys-c, sdma, cnt probnp, fnt probnp, cctni, fctni, d-dimer, hp, "
    "cpse, cafp, cg, 25(oh)d3, cpv, cdv, ccv, fpv, fcov, fhv, fcav, giardia, rv, chw, "
    "felv, mp, cp ag, cdv/cpv/ich ab, fhv/fcav/fpv ab, toxo ab, rv ab, fiv ab, cpiv ab, "
    "leptospira ab, fcov ab, ehrlichia ab, lyme ab, anaplasma ab, babesia ab, "
    "que test nhanh nhóm máu mèo healvet, que test nhanh nhóm máu mèo vechek, "
    "que test nhanh nhóm máu chó vechek, que test nhanh combo kstm ehr ab-ana ab-babe ab-chw ag"
)

TRANSLATE_EN_VI_PROMPT = (
    "Hãy đọc toàn bộ nội dung tiếng Anh trong ảnh và dịch nhanh, chính xác sang tiếng Việt tự nhiên, dễ hiểu.\n"
    "Quy tắc:\n"
    "1. Giữ nguyên bố cục, tiêu đề, danh sách hoặc bảng (nếu có) bằng Markdown rõ ràng.\n"
    "2. Với thuật ngữ kỹ thuật, tên riêng, nút bấm giao diện hoặc đoạn code, có thể giữ nguyên từ gốc trong ngoặc nếu cần để dễ đối chiếu.\n"
    "3. Không thêm lời dẫn hay giải thích thừa, chỉ trả về bản dịch tiếng Việt."
)

REWRITE_TESTS_PROMPT = (
    "Viết lại toàn bộ danh sách các test/mặt hàng trong ảnh thành DUY NHẤT 1 dòng theo định dạng: "
    "tên_test_chuẩn số_lượng, tên_test_chuẩn số_lượng, ...\n"
    f"Danh mục tên test chuẩn (phải map chính xác về đúng tên trong danh mục này):\n{CANONICAL_TEST_NAMES}\n"
    "Quy tắc bắt buộc:\n"
    "1. Viết thường toàn bộ, phân tách bằng ', ', KHÔNG lời dẫn, KHÔNG tiêu đề kho/nháp, KHÔNG giải thích, KHÔNG xuống dòng.\n"
    "2. Bỏ các đơn vị que, test, cái, cây (chỉ giữ số). Riêng đơn vị hộp thì GIỮ chữ hộp sau số (VD: fpv 5 hộp, cpl 2 hộp).\n"
    "3. Bỏ tiền tố/từ thừa: hv, mdhq, healvet 2/, rapid, dog/chó/mèo không cần thiết, chữ ag ở các test thường (vd CPV Ag -> cpv, FeLV Ag -> felv), NHƯNG giữ đúng 'cp ag' và '... chw ag'. Cộng dồn số lượng nếu cùng mã xuất hiện nhiều lần.\n"
    "4. Quy tắc map tên viết tắt / tiếng Việt về đúng danh mục chuẩn:\n"
    "- crp -> ccrp; saa -> fsaa; canine t4 -> t4; t4 mèo -> feline t4; fcv (nhóm mèo fhv/fpv) -> fcav\n"
    "- tụy chó -> cpl; tụy mèo -> fpl; tụy chó mèo mỗi loại X -> cpl X, fpl X\n"
    "- tim chó / probnp / cbnp / cntprobnp -> cnt probnp; fbnp / f probnp / fnt-probnp -> fnt probnp; probnp chó mèo mỗi loại X -> cnt probnp X, fnt probnp X\n"
    "- cctnli -> cctni; ftnl / f tnli -> fctni; dimmer / ddimer -> d-dimer; fcovab -> fcov ab\n"
    "- ehr ab -> ehrlichia ab; ana ab -> anaplasma ab; babe ab -> babesia ab; lepto ab -> leptospira ab\n"
    "- tiểu đường hba1c chó/mèo -> chba1c / fhba1c\n"
    "- nhóm máu mèo healvet -> que test nhanh nhóm máu mèo healvet\n"
    "- nhóm máu mèo vecheck/vechek -> que test nhanh nhóm máu mèo vechek\n"
    "- nhóm máu chó vecheck/vechek -> que test nhanh nhóm máu chó vechek\n"
    "- combo kstm / 4dx -> que test nhanh combo kstm ehr ab-ana ab-babe ab-chw ag"
)


def build_google_ai_mode_url(question: str = "") -> str:
    """Build the Google Search AI Mode URL, optionally prefilled with a question."""
    clean_question = question.strip()
    if not clean_question:
        return GOOGLE_AI_MODE_URL
    return f"{GOOGLE_AI_MODE_URL}&{urlencode({'q': clean_question})}"


def find_chrome_executable() -> str | None:
    """Locate Google Chrome executable on the system, if installed."""
    for candidate in ("chrome", "chrome.exe"):
        found = shutil.which(candidate)
        if found:
            return found

    if sys.platform == "win32":
        try:
            import winreg

            reg_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(root, reg_path) as key:
                        val, _ = winreg.QueryValueEx(key, "")
                        if val and Path(val).is_file():
                            return str(val)
                except OSError:
                    continue
        except ImportError:
            pass

        env_dirs = (
            os.environ.get("PROGRAMFILES", ""),
            os.environ.get("PROGRAMFILES(X86)", ""),
            os.environ.get("LOCALAPPDATA", ""),
        )
        for base in env_dirs:
            if not base:
                continue
            chrome_path = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if chrome_path.is_file():
                return str(chrome_path)

    return None


def open_url_in_chrome(url: str) -> bool:
    """Open ``url`` in Google Chrome, falling back to the default browser."""
    chrome_path = find_chrome_executable()
    if chrome_path:
        try:
            subprocess.Popen([chrome_path, url])
            return True
        except OSError:
            pass
    return webbrowser.open(url)


def open_google_ai_mode(
    question: str = "",
    opener: Callable[[str], bool] = open_url_in_chrome,
) -> str:
    """Open Google AI Mode in Google Chrome (or fallback browser) and return the opened URL."""
    url = build_google_ai_mode_url(question)
    opener(url)
    return url


def ask_gemini_about_image(
    image: Image.Image,
    question: str,
    history: list[tuple[str, str]] | None = None,
    api_key: str = "",
    model: str = DEFAULT_GEMINI_MODEL,
    response_language: str = "Tiếng Việt",
) -> str:
    """Ask Gemini a question about a screenshot image, preserving conversation history."""
    clean_key = api_key.strip()
    if not clean_key:
        raise ValueError("Chưa cấu hình Gemini API Key. Hãy nhấn Cài đặt (⚙️) để nhập GEMINI_API_KEY.")

    clean_question = question.strip()
    if not clean_question:
        raise ValueError("Vui lòng nhập câu hỏi về hình ảnh.")

    client = genai.Client(api_key=clean_key)
    image_part = types.Part.from_bytes(data=pil_to_png_bytes(image), mime_type="image/png")

    contents: list[types.Content] = []
    turns = history or []

    if not turns:
        contents.append(
            types.Content(
                role="user",
                parts=[image_part, types.Part.from_text(text=clean_question)],
            )
        )
    else:
        for idx, (prev_q, prev_a) in enumerate(turns):
            user_parts = [image_part, types.Part.from_text(text=prev_q)] if idx == 0 else [types.Part.from_text(text=prev_q)]
            contents.append(types.Content(role="user", parts=user_parts))
            contents.append(types.Content(role="model", parts=[types.Part.from_text(text=prev_a)]))
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=clean_question)]))

    system_instruction = (
        f"Bạn là trợ lý AI phân tích ảnh chụp màn hình thông minh, chính xác và ngắn gọn. "
        f"Hãy trả lời bằng {response_language} trừ khi người dùng yêu cầu ngôn ngữ khác. "
        "Nếu ảnh chứa code, công thức, hoặc bảng dữ liệu, hãy định dạng rõ ràng bằng Markdown."
    )

    response, _used_model = generate_with_fallback(
        client=client,
        model=model,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.3,
        ),
    )
    return (response.text or "").strip() or "(Gemini không trả về nội dung nào.)"
