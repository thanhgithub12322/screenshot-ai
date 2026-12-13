"""Shared Gemini API call helper with automatic fallback for retired/overloaded models."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.config import FALLBACK_GEMINI_MODELS


def is_model_fallback_error(exc: Exception) -> bool:
    """Return True if an exception indicates the requested model is retired or unavailable."""
    msg = str(exc).lower()
    retired = (
        "404" in msg
        or "not_found" in msg
        or "no longer available" in msg
        or "not found" in msg
    )
    unavailable = (
        "503" in msg
        or "unavailable" in msg
        or "high demand" in msg
        or "overloaded" in msg
    )
    return retired or unavailable


def generate_with_fallback(
    client: Any,
    model: str,
    contents: Any,
    config: Any,
    fallback_models: Sequence[str] = FALLBACK_GEMINI_MODELS,
) -> tuple[Any, str]:
    """Call ``client.models.generate_content``, falling back on retired/unavailable models.

    Returns ``(response, actual_model_used)``.
    """
    candidates: list[str] = []
    for candidate in [model, *fallback_models]:
        clean = (candidate or "").strip()
        if clean and clean not in candidates:
            candidates.append(clean)

    last_exc: Exception | None = None
    for idx, candidate in enumerate(candidates):
        try:
            response = client.models.generate_content(
                model=candidate,
                contents=contents,
                config=config,
            )
            return response, candidate
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            has_next = idx < len(candidates) - 1
            if not (has_next and is_model_fallback_error(exc)):
                raise

    assert last_exc is not None
    raise last_exc


def friendly_ai_error(exc: Exception) -> str:
    """Convert raw SDK/network exceptions into clear user-facing messages."""
    msg = str(exc).strip()
    lower = msg.lower()
    if "api_key" in lower or "api key" in lower or "permission_denied" in lower or "403" in lower:
        return f"Lỗi xác thực Gemini API Key. Hãy kiểm tra lại Key trong Cài đặt (⚙️).\nChi tiết: {msg}"
    if "429" in lower or "resource_exhausted" in lower or "quota" in lower:
        return f"Gemini API đã vượt giới hạn lượt gọi (Quota/Rate limit). Hãy thử lại sau ít phút.\nChi tiết: {msg}"
    if "404" in lower or "not_found" in lower or "no longer available" in lower:
        return (
            "Model Gemini hiện tại không còn được hỗ trợ hoặc không tồn tại. "
            "Hãy đổi sang model mới (ví dụ: gemini-3.5-flash-lite) trong Cài đặt (⚙️).\n"
            f"Chi tiết: {msg}"
        )
    if "503" in lower or "unavailable" in lower or "high demand" in lower:
        return (
            "Máy chủ Gemini đang quá tải tạm thời (503). Hãy thử lại sau vài giây hoặc đổi model khác trong Cài đặt (⚙️).\n"
            f"Chi tiết: {msg}"
        )
    return msg or exc.__class__.__name__
