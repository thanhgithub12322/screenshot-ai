"""Multi-theme QSS stylesheet generator with 6 curated palettes for Screenshot AI."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QWidget

from app.config import (
    DEFAULT_RESULT_FONT_SIZE,
    DEFAULT_UI_THEME,
    MAX_RESULT_FONT_SIZE,
    MIN_RESULT_FONT_SIZE,
)


def _rgba(hex_color: str, alpha: int) -> str:
    """Convert a palette hex color to Qt's translucent color syntax."""
    value = hex_color.lstrip("#")
    if len(value) != 6:
        return hex_color
    red, green, blue = (int(value[index:index + 2], 16) for index in (0, 2, 4))
    return f"rgba({red}, {green}, {blue}, {alpha})"


def apply_surface_depth(root: QWidget, theme_key: str) -> None:
    """Add restrained, theme-tinted lift to glass cards in a finished view."""
    theme = get_theme(theme_key)
    alpha = 42 if not theme.is_dark else 76
    for card in root.findChildren(QFrame):
        if card.objectName() not in {"Card", "SectionCard"}:
            continue
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(22 if card.objectName() == "Card" else 16)
        shadow.setOffset(0, 5 if card.objectName() == "Card" else 3)
        shadow.setColor(QColor(*_rgb(theme.primary_grad[1]), alpha))
        card.setGraphicsEffect(shadow)


def _rgb(hex_color: str) -> tuple[int, int, int]:
    value = hex_color.lstrip("#")
    if len(value) != 6:
        return (100, 116, 139)
    return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4))


@dataclass(frozen=True)
class ThemePalette:
    """Complete color specification for one UI theme."""

    key: str
    name: str
    description: str
    swatches: tuple[str, str, str, str, str]
    is_dark: bool
    window_bg: str
    card_bg: str
    section_bg: str
    input_bg: str
    border: str
    section_border: str
    focus_border: str
    text_primary: str
    text_muted: str
    title_color: str
    section_title_color: str
    tab_bg: str
    tab_hover_bg: str
    tab_text: str
    tab_selected_text: str
    tab_accent: str
    btn_bg: str
    btn_hover_bg: str
    btn_pressed_bg: str
    btn_text: str
    btn_hover_text: str
    btn_checked_bg: str
    btn_checked_border: str
    btn_checked_text: str
    btn_disabled_bg: str
    btn_disabled_border: str
    btn_disabled_text: str
    primary_grad: tuple[str, str]
    primary_hover_grad: tuple[str, str]
    primary_border: str
    primary_text: str
    ai_grad: tuple[str, str]
    ai_hover_grad: tuple[str, str]
    ai_border: str
    ai_text: str
    translate_grad: tuple[str, str]
    translate_hover_grad: tuple[str, str]
    translate_border: str
    translate_text: str
    rewrite_grad: tuple[str, str]
    rewrite_hover_grad: tuple[str, str]
    rewrite_border: str
    rewrite_text: str
    google_grad: tuple[str, str]
    google_hover_grad: tuple[str, str]
    google_border: str
    google_text: str
    success_grad: tuple[str, str]
    success_border: str
    success_text: str
    chip_bg: str
    chip_border: str
    chip_text: str
    chip_hover_bg: str
    chip_hover_border: str
    chip_hover_text: str
    quick_bg: str
    quick_border: str
    quick_text: str
    danger_bg: str
    danger_border: str
    danger_text: str
    badge_bg: str
    badge_border: str
    badge_text: str
    info_badge_bg: str
    info_badge_border: str
    info_badge_text: str
    splitter_bg: str
    splitter_hover: str
    scroll_track: str
    scroll_handle: str
    scroll_hover: str
    selection_bg: str
    selection_text: str
    menu_hover_bg: str
    menu_hover_text: str
    link_color: str
    error_text: str
    overlay_border: str
    overlay_handle: str
    overlay_handle_border: str
    overlay_pill_rgba: tuple[int, int, int, int]
    overlay_pill_border: str
    overlay_pill_text: str
    icon_grad: tuple[str, str, str]
    icon_dot: str


THEME_PALETTES: dict[str, ThemePalette] = {
    "lavender_blue": ThemePalette(
        key="lavender_blue",
        name="1. Lavender + Baby Blue + White",
        description="Nhẹ nhàng, hiện đại, cute và cực kỳ dễ chịu khi nhìn lâu.",
        swatches=("#B8A5F5", "#D6CBFF", "#B9DDF8", "#EAF5FF", "#FFFFFF"),
        is_dark=False,
        window_bg="#EAF5FF",
        card_bg="#FFFFFF",
        section_bg="#F3EEFF",
        input_bg="#FFFFFF",
        border="#D6CBFF",
        section_border="#B9DDF8",
        focus_border="#B8A5F5",
        text_primary="#25234A",
        text_muted="#666896",
        title_color="#5B46C6",
        section_title_color="#6750D6",
        tab_bg="#E2DCFF",
        tab_hover_bg="#D6ECFC",
        tab_text="#4E4A80",
        tab_selected_text="#4B33B5",
        tab_accent="#B8A5F5",
        btn_bg="#FFFFFF",
        btn_hover_bg="#EAF5FF",
        btn_pressed_bg="#D6CBFF",
        btn_text="#2D2A59",
        btn_hover_text="#4B33B5",
        btn_checked_bg="#D6CBFF",
        btn_checked_border="#B8A5F5",
        btn_checked_text="#251C52",
        btn_disabled_bg="#F5F8FF",
        btn_disabled_border="#E2E9FA",
        btn_disabled_text="#9FA4C7",
        primary_grad=("#B8A5F5", "#B9DDF8"),
        primary_hover_grad=("#A58FF0", "#9FD0F5"),
        primary_border="#B8A5F5",
        primary_text="#1F1B44",
        ai_grad=("#D6CBFF", "#B8A5F5"),
        ai_hover_grad=("#C5B6FC", "#A58FF0"),
        ai_border="#B8A5F5",
        ai_text="#1F1B44",
        translate_grad=("#B9DDF8", "#B8A5F5"),
        translate_hover_grad=("#9FD0F5", "#A58FF0"),
        translate_border="#9CCDF4",
        translate_text="#1F1B44",
        rewrite_grad=("#B9DDF8", "#D6CBFF"),
        rewrite_hover_grad=("#9FD0F5", "#C5B6FC"),
        rewrite_border="#9CCDF4",
        rewrite_text="#1F1B44",
        google_grad=("#B9DDF8", "#9BCFF6"),
        google_hover_grad=("#9FD0F5", "#7FC0F2"),
        google_border="#8BC5F3",
        google_text="#16324F",
        success_grad=("#A8E6CF", "#B9DDF8"),
        success_border="#86D4B8",
        success_text="#133A2E",
        chip_bg="#F4F0FF",
        chip_border="#D6CBFF",
        chip_text="#45328F",
        chip_hover_bg="#EAF5FF",
        chip_hover_border="#B9DDF8",
        chip_hover_text="#1F4E78",
        quick_bg="#EAF5FF",
        quick_border="#B9DDF8",
        quick_text="#1E4B7A",
        danger_bg="#FFF3F5",
        danger_border="#FECDD3",
        danger_text="#D63250",
        badge_bg="#EAF5FF",
        badge_border="#B9DDF8",
        badge_text="#1C4E78",
        info_badge_bg="#F3EEFF",
        info_badge_border="#D6CBFF",
        info_badge_text="#4A329E",
        splitter_bg="#D6CBFF",
        splitter_hover="#B8A5F5",
        scroll_track="#EAF5FF",
        scroll_handle="#D6CBFF",
        scroll_hover="#B8A5F5",
        selection_bg="#B8A5F5",
        selection_text="#FFFFFF",
        menu_hover_bg="#EAF5FF",
        menu_hover_text="#4B33B5",
        link_color="#5B46C6",
        error_text="#D63250",
        overlay_border="#B9DDF8",
        overlay_handle="#B8A5F5",
        overlay_handle_border="#FFFFFF",
        overlay_pill_rgba=(37, 35, 74, 230),
        overlay_pill_border="#B9DDF8",
        overlay_pill_text="#FFFFFF",
        icon_grad=("#B8A5F5", "#B9DDF8", "#D6CBFF"),
        icon_dot="#FFFFFF",
    ),
    "peach_coral": ThemePalette(
        key="peach_coral",
        name="2. Peach + Cream + Coral",
        description="Ấm áp, tích cực, thân thiện và tràn đầy năng lượng.",
        swatches=("#FFBFA3", "#FFD8C2", "#FFF0DF", "#FFF9F0", "#F27F70"),
        is_dark=False,
        window_bg="#FFF9F0",
        card_bg="#FFFFFF",
        section_bg="#FFF0DF",
        input_bg="#FFFFFF",
        border="#FFD8C2",
        section_border="#FFBFA3",
        focus_border="#F27F70",
        text_primary="#48251C",
        text_muted="#8F6255",
        title_color="#D44D3D",
        section_title_color="#DF5B4B",
        tab_bg="#FFE8D6",
        tab_hover_bg="#FFD8C2",
        tab_text="#7A493C",
        tab_selected_text="#B93B2C",
        tab_accent="#F27F70",
        btn_bg="#FFFFFF",
        btn_hover_bg="#FFF0DF",
        btn_pressed_bg="#FFD8C2",
        btn_text="#48251C",
        btn_hover_text="#B93B2C",
        btn_checked_bg="#FFD8C2",
        btn_checked_border="#F27F70",
        btn_checked_text="#3D1A12",
        btn_disabled_bg="#FFF8F0",
        btn_disabled_border="#F5E3D3",
        btn_disabled_text="#BFA093",
        primary_grad=("#FFBFA3", "#F27F70"),
        primary_hover_grad=("#FFAE8C", "#EB6A59"),
        primary_border="#F27F70",
        primary_text="#3A160E",
        ai_grad=("#FFD8C2", "#FFBFA3"),
        ai_hover_grad=("#FFC9AB", "#FFAE8C"),
        ai_border="#FFBFA3",
        ai_text="#3A160E",
        translate_grad=("#FFBFA3", "#FFD8C2"),
        translate_hover_grad=("#F27F70", "#FFBFA3"),
        translate_border="#F27F70",
        translate_text="#3A160E",
        rewrite_grad=("#FFF0DF", "#FFD8C2"),
        rewrite_hover_grad=("#FFD8C2", "#FFBFA3"),
        rewrite_border="#FFBFA3",
        rewrite_text="#3A160E",
        google_grad=("#F27F70", "#FFBFA3"),
        google_hover_grad=("#E86858", "#FFAE8C"),
        google_border="#E86858",
        google_text="#3A160E",
        success_grad=("#B5E8C3", "#FFD8C2"),
        success_border="#8AD19F",
        success_text="#1D4028",
        chip_bg="#FFF0DF",
        chip_border="#FFD8C2",
        chip_text="#7A3125",
        chip_hover_bg="#FFD8C2",
        chip_hover_border="#F27F70",
        chip_hover_text="#4A1A12",
        quick_bg="#FFE6D9",
        quick_border="#FFBFA3",
        quick_text="#8A2E22",
        danger_bg="#FFE8E6",
        danger_border="#F27F70",
        danger_text="#C43022",
        badge_bg="#FFF0DF",
        badge_border="#FFBFA3",
        badge_text="#7D3225",
        info_badge_bg="#FFE4DE",
        info_badge_border="#F27F70",
        info_badge_text="#9E2D20",
        splitter_bg="#FFD8C2",
        splitter_hover="#F27F70",
        scroll_track="#FFF9F0",
        scroll_handle="#FFD8C2",
        scroll_hover="#F27F70",
        selection_bg="#F27F70",
        selection_text="#FFFFFF",
        menu_hover_bg="#FFF0DF",
        menu_hover_text="#B93B2C",
        link_color="#D44D3D",
        error_text="#C43022",
        overlay_border="#FFBFA3",
        overlay_handle="#F27F70",
        overlay_handle_border="#FFF9F0",
        overlay_pill_rgba=(72, 37, 28, 230),
        overlay_pill_border="#FFBFA3",
        overlay_pill_text="#FFF9F0",
        icon_grad=("#F27F70", "#FFBFA3", "#FFF0DF"),
        icon_dot="#FFF9F0",
    ),
    "sage_beige": ThemePalette(
        key="sage_beige",
        name="3. Sage Green + Beige",
        description="Thanh lịch, thư thái, tự nhiên, phù hợp làm việc dài giờ.",
        swatches=("#9CAF88", "#C4D4B5", "#E5E8D8", "#F5F0E6", "#D5BFA5"),
        is_dark=False,
        window_bg="#F5F0E6",
        card_bg="#FCFBF7",
        section_bg="#E5E8D8",
        input_bg="#FFFFFF",
        border="#C4D4B5",
        section_border="#9CAF88",
        focus_border="#9CAF88",
        text_primary="#2B3626",
        text_muted="#66705E",
        title_color="#4E6642",
        section_title_color="#536C46",
        tab_bg="#E5E8D8",
        tab_hover_bg="#D5E0CA",
        tab_text="#505C49",
        tab_selected_text="#314427",
        tab_accent="#9CAF88",
        btn_bg="#FCFBF7",
        btn_hover_bg="#E5E8D8",
        btn_pressed_bg="#C4D4B5",
        btn_text="#2B3626",
        btn_hover_text="#22301C",
        btn_checked_bg="#C4D4B5",
        btn_checked_border="#9CAF88",
        btn_checked_text="#1D2618",
        btn_disabled_bg="#F2EFE7",
        btn_disabled_border="#DFDBD0",
        btn_disabled_text="#9BA194",
        primary_grad=("#9CAF88", "#C4D4B5"),
        primary_hover_grad=("#8BA075", "#B3C7A1"),
        primary_border="#9CAF88",
        primary_text="#1B2417",
        ai_grad=("#C4D4B5", "#D5BFA5"),
        ai_hover_grad=("#B3C7A1", "#C6AE91"),
        ai_border="#9CAF88",
        ai_text="#24291E",
        translate_grad=("#9CAF88", "#D5BFA5"),
        translate_hover_grad=("#8BA075", "#C6AE91"),
        translate_border="#9CAF88",
        translate_text="#1B2417",
        rewrite_grad=("#E5E8D8", "#C4D4B5"),
        rewrite_hover_grad=("#C4D4B5", "#9CAF88"),
        rewrite_border="#9CAF88",
        rewrite_text="#222C1D",
        google_grad=("#C4D4B5", "#9CAF88"),
        google_hover_grad=("#B3C7A1", "#8BA075"),
        google_border="#8BA075",
        google_text="#1B2417",
        success_grad=("#9CAF88", "#E5E8D8"),
        success_border="#8BA075",
        success_text="#1B2417",
        chip_bg="#EDF0E3",
        chip_border="#C4D4B5",
        chip_text="#3A4932",
        chip_hover_bg="#E5E8D8",
        chip_hover_border="#9CAF88",
        chip_hover_text="#22301C",
        quick_bg="#E5E8D8",
        quick_border="#9CAF88",
        quick_text="#2E3D27",
        danger_bg="#F7EAE6",
        danger_border="#D5BFA5",
        danger_text="#8F3B2E",
        badge_bg="#E5E8D8",
        badge_border="#9CAF88",
        badge_text="#34452B",
        info_badge_bg="#EFE6DA",
        info_badge_border="#D5BFA5",
        info_badge_text="#5B452E",
        splitter_bg="#D5BFA5",
        splitter_hover="#9CAF88",
        scroll_track="#F5F0E6",
        scroll_handle="#C4D4B5",
        scroll_hover="#9CAF88",
        selection_bg="#9CAF88",
        selection_text="#FFFFFF",
        menu_hover_bg="#E5E8D8",
        menu_hover_text="#314427",
        link_color="#4E6642",
        error_text="#A33B2E",
        overlay_border="#C4D4B5",
        overlay_handle="#9CAF88",
        overlay_handle_border="#F5F0E6",
        overlay_pill_rgba=(43, 54, 38, 230),
        overlay_pill_border="#C4D4B5",
        overlay_pill_text="#F5F0E6",
        icon_grad=("#9CAF88", "#C4D4B5", "#D5BFA5"),
        icon_dot="#F5F0E6",
    ),
    "pink_lilac": ThemePalette(
        key="pink_lilac",
        name="4. Pink + Lavender + Lilac",
        description="Rất cute, ngọt ngào, phong cách Kawaii.",
        swatches=("#FFB6D5", "#F7D4E8", "#D9C4FF", "#BCA5F5", "#FFF0F7"),
        is_dark=False,
        window_bg="#FFF0F7",
        card_bg="#FFFFFF",
        section_bg="#F7D4E8",
        input_bg="#FFFFFF",
        border="#F7D4E8",
        section_border="#FFB6D5",
        focus_border="#BCA5F5",
        text_primary="#3E1F47",
        text_muted="#866494",
        title_color="#AD2E78",
        section_title_color="#8944BA",
        tab_bg="#F7D4E8",
        tab_hover_bg="#EADFFF",
        tab_text="#6F4485",
        tab_selected_text="#8D2260",
        tab_accent="#FFB6D5",
        btn_bg="#FFFFFF",
        btn_hover_bg="#FFF0F7",
        btn_pressed_bg="#F7D4E8",
        btn_text="#3E1F47",
        btn_hover_text="#8D2260",
        btn_checked_bg="#D9C4FF",
        btn_checked_border="#BCA5F5",
        btn_checked_text="#311952",
        btn_disabled_bg="#FDF5FA",
        btn_disabled_border="#F0DCE9",
        btn_disabled_text="#BA9FC4",
        primary_grad=("#FFB6D5", "#D9C4FF"),
        primary_hover_grad=("#FF9EC7", "#CBB0FC"),
        primary_border="#FFB6D5",
        primary_text="#36163E",
        ai_grad=("#D9C4FF", "#BCA5F5"),
        ai_hover_grad=("#CBB0FC", "#AB8FF2"),
        ai_border="#BCA5F5",
        ai_text="#2A1747",
        translate_grad=("#FFB6D5", "#BCA5F5"),
        translate_hover_grad=("#FF9EC7", "#AB8FF2"),
        translate_border="#BCA5F5",
        translate_text="#36163E",
        rewrite_grad=("#F7D4E8", "#D9C4FF"),
        rewrite_hover_grad=("#FFB6D5", "#BCA5F5"),
        rewrite_border="#D9C4FF",
        rewrite_text="#36163E",
        google_grad=("#D9C4FF", "#FFB6D5"),
        google_hover_grad=("#BCA5F5", "#FF9EC7"),
        google_border="#BCA5F5",
        google_text="#36163E",
        success_grad=("#C6F6D5", "#D9C4FF"),
        success_border="#9AE6B4",
        success_text="#1D4530",
        chip_bg="#F7ECFF",
        chip_border="#D9C4FF",
        chip_text="#5B2C8A",
        chip_hover_bg="#FFE0EE",
        chip_hover_border="#FFB6D5",
        chip_hover_text="#911E5B",
        quick_bg="#F4ECFF",
        quick_border="#BCA5F5",
        quick_text="#4E2A8A",
        danger_bg="#FFE6EE",
        danger_border="#FFB6D5",
        danger_text="#C4255A",
        badge_bg="#F3EBFF",
        badge_border="#D9C4FF",
        badge_text="#552D8A",
        info_badge_bg="#FFE5F1",
        info_badge_border="#FFB6D5",
        info_badge_text="#961D5D",
        splitter_bg="#F7D4E8",
        splitter_hover="#BCA5F5",
        scroll_track="#FFF0F7",
        scroll_handle="#F7D4E8",
        scroll_hover="#FFB6D5",
        selection_bg="#BCA5F5",
        selection_text="#FFFFFF",
        menu_hover_bg="#FFF0F7",
        menu_hover_text="#8D2260",
        link_color="#AD2E78",
        error_text="#C4255A",
        overlay_border="#FFB6D5",
        overlay_handle="#BCA5F5",
        overlay_handle_border="#FFF0F7",
        overlay_pill_rgba=(62, 31, 71, 230),
        overlay_pill_border="#FFB6D5",
        overlay_pill_text="#FFF0F7",
        icon_grad=("#FFB6D5", "#D9C4FF", "#BCA5F5"),
        icon_dot="#FFF0F7",
    ),
    "sky_mint": ThemePalette(
        key="sky_mint",
        name="5. Sky Blue + Mint",
        description="Tươi mới, sạch sẽ, trẻ trung, cảm giác công nghệ.",
        swatches=("#8BCDF5", "#B8E5F5", "#A8E6CF", "#D8F5E9", "#F1FBFF"),
        is_dark=False,
        window_bg="#F1FBFF",
        card_bg="#FFFFFF",
        section_bg="#D8F5E9",
        input_bg="#FFFFFF",
        border="#B8E5F5",
        section_border="#A8E6CF",
        focus_border="#8BCDF5",
        text_primary="#13384A",
        text_muted="#4F798B",
        title_color="#0A6FA3",
        section_title_color="#0F7B6C",
        tab_bg="#DDF3FC",
        tab_hover_bg="#D8F5E9",
        tab_text="#396678",
        tab_selected_text="#0B5E8C",
        tab_accent="#8BCDF5",
        btn_bg="#FFFFFF",
        btn_hover_bg="#E4F7FD",
        btn_pressed_bg="#B8E5F5",
        btn_text="#13384A",
        btn_hover_text="#0B5E8C",
        btn_checked_bg="#B8E5F5",
        btn_checked_border="#8BCDF5",
        btn_checked_text="#0D3447",
        btn_disabled_bg="#F3FAFC",
        btn_disabled_border="#DCEFF6",
        btn_disabled_text="#94B5C4",
        primary_grad=("#8BCDF5", "#A8E6CF"),
        primary_hover_grad=("#73C0F0", "#91DFC2"),
        primary_border="#8BCDF5",
        primary_text="#0D2D3B",
        ai_grad=("#B8E5F5", "#8BCDF5"),
        ai_hover_grad=("#9CD9F0", "#73C0F0"),
        ai_border="#8BCDF5",
        ai_text="#0D2D3B",
        translate_grad=("#A8E6CF", "#8BCDF5"),
        translate_hover_grad=("#91DFC2", "#73C0F0"),
        translate_border="#8BCDF5",
        translate_text="#0D2D3B",
        rewrite_grad=("#D8F5E9", "#A8E6CF"),
        rewrite_hover_grad=("#A8E6CF", "#8BCDF5"),
        rewrite_border="#A8E6CF",
        rewrite_text="#0F3B2E",
        google_grad=("#8BCDF5", "#B8E5F5"),
        google_hover_grad=("#73C0F0", "#9CD9F0"),
        google_border="#73C0F0",
        google_text="#0D2D3B",
        success_grad=("#A8E6CF", "#D8F5E9"),
        success_border="#7AD8B5",
        success_text="#0E3B2D",
        chip_bg="#E6F7FE",
        chip_border="#B8E5F5",
        chip_text="#105375",
        chip_hover_bg="#D8F5E9",
        chip_hover_border="#A8E6CF",
        chip_hover_text="#0F5441",
        quick_bg="#E4F6FD",
        quick_border="#8BCDF5",
        quick_text="#0C547A",
        danger_bg="#FFF1F2",
        danger_border="#FECDD3",
        danger_text="#D63250",
        badge_bg="#E3F5FC",
        badge_border="#8BCDF5",
        badge_text="#0B5378",
        info_badge_bg="#D8F5E9",
        info_badge_border="#A8E6CF",
        info_badge_text="#115C45",
        splitter_bg="#B8E5F5",
        splitter_hover="#8BCDF5",
        scroll_track="#F1FBFF",
        scroll_handle="#B8E5F5",
        scroll_hover="#8BCDF5",
        selection_bg="#8BCDF5",
        selection_text="#0D2D3B",
        menu_hover_bg="#E4F7FD",
        menu_hover_text="#0B5E8C",
        link_color="#0A6FA3",
        error_text="#D63250",
        overlay_border="#8BCDF5",
        overlay_handle="#A8E6CF",
        overlay_handle_border="#F1FBFF",
        overlay_pill_rgba=(19, 56, 74, 230),
        overlay_pill_border="#8BCDF5",
        overlay_pill_text="#F1FBFF",
        icon_grad=("#8BCDF5", "#B8E5F5", "#A8E6CF"),
        icon_dot="#F1FBFF",
    ),
    "dark_neon": ThemePalette(
        key="dark_neon",
        name="6. Dark Navy + Neon Purple",
        description="Hiện đại, cá tính với sắc tím neon và xanh mint nổi bật trên nền tối.",
        swatches=("#101827", "#1C2940", "#6555D9", "#A78BFA", "#55D6BE"),
        is_dark=True,
        window_bg="#101827",
        card_bg="#1C2940",
        section_bg="#162135",
        input_bg="#0B111E",
        border="#2B3B59",
        section_border="#34466B",
        focus_border="#A78BFA",
        text_primary="#F1F5F9",
        text_muted="#94A3B8",
        title_color="#A78BFA",
        section_title_color="#55D6BE",
        tab_bg="#1C2940",
        tab_hover_bg="#263654",
        tab_text="#94A3B8",
        tab_selected_text="#F8FAFC",
        tab_accent="#A78BFA",
        btn_bg="#1C2940",
        btn_hover_bg="#273857",
        btn_pressed_bg="#101827",
        btn_text="#F1F5F9",
        btn_hover_text="#FFFFFF",
        btn_checked_bg="#6555D9",
        btn_checked_border="#A78BFA",
        btn_checked_text="#FFFFFF",
        btn_disabled_bg="#151F31",
        btn_disabled_border="#1F2C45",
        btn_disabled_text="#5B6B86",
        primary_grad=("#6555D9", "#A78BFA"),
        primary_hover_grad=("#7464E8", "#B59DFC"),
        primary_border="#A78BFA",
        primary_text="#FFFFFF",
        ai_grad=("#6555D9", "#8B5CF6"),
        ai_hover_grad=("#7464E8", "#A78BFA"),
        ai_border="#A78BFA",
        ai_text="#FFFFFF",
        translate_grad=("#6555D9", "#55D6BE"),
        translate_hover_grad=("#7464E8", "#6BE3CC"),
        translate_border="#A78BFA",
        translate_text="#FFFFFF",
        rewrite_grad=("#55D6BE", "#38BDF8"),
        rewrite_hover_grad=("#6BE3CC", "#60A5FA"),
        rewrite_border="#55D6BE",
        rewrite_text="#0B1320",
        google_grad=("#6555D9", "#3B82F6"),
        google_hover_grad=("#7464E8", "#60A5FA"),
        google_border="#A78BFA",
        google_text="#FFFFFF",
        success_grad=("#55D6BE", "#10B981"),
        success_border="#55D6BE",
        success_text="#0B1320",
        chip_bg="#162135",
        chip_border="#34466B",
        chip_text="#E2E8F0",
        chip_hover_bg="#243352",
        chip_hover_border="#A78BFA",
        chip_hover_text="#FFFFFF",
        quick_bg="#1F1B4B",
        quick_border="#6555D9",
        quick_text="#E0E7FF",
        danger_bg="#1C2940",
        danger_border="#4B5563",
        danger_text="#FCA5A5",
        badge_bg="#132638",
        badge_border="#55D6BE",
        badge_text="#55D6BE",
        info_badge_bg="#231D4F",
        info_badge_border="#A78BFA",
        info_badge_text="#DDD6FE",
        splitter_bg="#263654",
        splitter_hover="#A78BFA",
        scroll_track="#101827",
        scroll_handle="#2B3B59",
        scroll_hover="#6555D9",
        selection_bg="#6555D9",
        selection_text="#FFFFFF",
        menu_hover_bg="#263654",
        menu_hover_text="#A78BFA",
        link_color="#55D6BE",
        error_text="#FCA5A5",
        overlay_border="#55D6BE",
        overlay_handle="#A78BFA",
        overlay_handle_border="#101827",
        overlay_pill_rgba=(16, 24, 39, 232),
        overlay_pill_border="#A78BFA",
        overlay_pill_text="#F8FAFC",
        icon_grad=("#1C2940", "#6555D9", "#A78BFA"),
        icon_dot="#55D6BE",
    ),
}


def get_theme(theme_key: str) -> ThemePalette:
    """Return the ThemePalette matching ``theme_key``, falling back to default."""
    return THEME_PALETTES.get(theme_key, THEME_PALETTES[DEFAULT_UI_THEME])


def build_stylesheet(
    theme_key: str = DEFAULT_UI_THEME,
    *,
    result_font_size: int = DEFAULT_RESULT_FONT_SIZE,
) -> str:
    """Build the complete Qt stylesheet for ``theme_key``."""
    t = get_theme(theme_key)
    font_px = max(MIN_RESULT_FONT_SIZE, min(MAX_RESULT_FONT_SIZE, int(result_font_size)))
    return f"""
QWidget {{
    background-color: {t.window_bg};
    color: {t.text_primary};
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}}

QWidget#AppWindow, QDialog#AppWindow {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {t.window_bg}, stop:0.72 {t.window_bg},
        stop:1 {_rgba(t.primary_grad[0], 112)});
}}

QLabel {{
    background-color: transparent;
}}

QFrame#Card, QFrame#ToolbarCard {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {_rgba(t.card_bg, 248)}, stop:0.56 {_rgba(t.card_bg, 236)},
        stop:1 {_rgba(t.primary_grad[1], 22)});
    border: 1px solid {_rgba(t.border, 190)};
    border-top: 1px solid {_rgba(t.primary_grad[1], 92)};
    border-radius: 18px;
}}

QFrame#SectionCard {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {_rgba(t.section_bg, 250)}, stop:1 {_rgba(t.primary_grad[0], 30)});
    border: 1px solid {_rgba(t.section_border, 205)};
    border-radius: 16px;
}}

QFrame#Divider {{
    background-color: {t.border};
    border: none;
    max-height: 1px;
    min-height: 1px;
}}

QLabel#MutedLabel {{
    color: {t.text_muted};
    font-size: 12px;
}}

QLabel#SectionTitle {{
    color: {t.section_title_color};
    font-size: 12px;
    font-weight: 700;
}}

QLabel#TitleLabel {{
    color: {t.title_color};
    font-size: 16px;
    font-weight: 700;
}}

QLabel#BadgeLabel {{
    background-color: {t.badge_bg};
    border: 1px solid {t.badge_border};
    border-radius: 9px;
    color: {t.badge_text};
    padding: 3px 9px;
    font-size: 11px;
    font-weight: 700;
}}

QLabel#InfoBadge {{
    background-color: {t.info_badge_bg};
    border: 1px solid {t.info_badge_border};
    border-radius: 9px;
    color: {t.info_badge_text};
    padding: 3px 9px;
    font-size: 11px;
    font-weight: 700;
}}

QPushButton#ModeBtn {{
    background-color: {t.btn_bg};
    border: 1.5px solid {t.border};
    border-radius: 10px;
    color: {t.text_muted};
    padding: 4px 11px;
    font-size: 12px;
    font-weight: 600;
}}

QPushButton#ModeBtn:hover {{
    background-color: {t.btn_hover_bg};
    border-color: {t.focus_border};
    color: {t.btn_hover_text};
}}

QPushButton#ModeBtn:checked {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.primary_grad[0]}, stop:1 {t.primary_grad[1]});
    border-color: {t.primary_border};
    color: {t.primary_text};
}}

QPushButton {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {_rgba(t.btn_bg, 250)}, stop:1 {_rgba(t.btn_hover_bg, 240)});
    color: {t.btn_text};
    border: 1px solid {_rgba(t.border, 210)};
    border-radius: 12px;
    min-height: 20px;
    padding: 7px 14px;
    font-weight: 600;
}}

QPushButton:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {_rgba(t.btn_hover_bg, 255)}, stop:1 {_rgba(t.primary_grad[0], 42)});
    border-color: {t.focus_border};
    color: {t.btn_hover_text};
}}

QPushButton:pressed {{
    background: {_rgba(t.btn_pressed_bg, 255)};
    padding-top: 8px;
}}

QPushButton:disabled {{
    color: {t.btn_disabled_text};
    background-color: {t.btn_disabled_bg};
    border-color: {t.btn_disabled_border};
}}

QPushButton#CompactBtn {{
    background-color: {t.btn_bg};
    color: {t.btn_text};
    border: 1.5px solid {t.border};
    border-radius: 10px;
    padding: 4px 9px;
    font-size: 12px;
    font-weight: 600;
}}

QPushButton#CompactBtn:hover {{
    background-color: {t.btn_hover_bg};
    border-color: {t.focus_border};
    color: {t.btn_hover_text};
}}

QPushButton#CompactBtn:checked {{
    background-color: {t.btn_checked_bg};
    border-color: {t.btn_checked_border};
    color: {t.btn_checked_text};
}}

QPushButton#CompactBtn:disabled {{
    color: {t.btn_disabled_text};
    background-color: {t.btn_disabled_bg};
    border-color: {t.btn_disabled_border};
}}

QPushButton#PrimaryBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.primary_grad[0]}, stop:1 {t.primary_grad[1]});
    border-color: {t.primary_border};
    color: {t.primary_text};
    font-weight: 700;
}}

QPushButton#PrimaryBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.primary_hover_grad[0]}, stop:1 {t.primary_hover_grad[1]});
    border-color: {t.focus_border};
    color: {t.primary_text};
}}

QPushButton#SuccessBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.success_grad[0]}, stop:1 {t.success_grad[1]});
    border-color: {t.success_border};
    color: {t.success_text};
    font-weight: 700;
}}

QPushButton#AiBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.ai_grad[0]}, stop:1 {t.ai_grad[1]});
    border-color: {t.ai_border};
    color: {t.ai_text};
    font-weight: 700;
}}

QPushButton#AiBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.ai_hover_grad[0]}, stop:1 {t.ai_hover_grad[1]});
    border-color: {t.focus_border};
    color: {t.ai_text};
}}

QPushButton#GoogleAiBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.google_grad[0]}, stop:1 {t.google_grad[1]});
    border-color: {t.google_border};
    color: {t.google_text};
    font-weight: 700;
}}

QPushButton#GoogleAiBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.google_hover_grad[0]}, stop:1 {t.google_hover_grad[1]});
    border-color: {t.focus_border};
    color: {t.google_text};
}}

QPushButton#RewriteBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.rewrite_grad[0]}, stop:1 {t.rewrite_grad[1]});
    border-color: {t.rewrite_border};
    color: {t.rewrite_text};
    font-weight: 700;
}}

QPushButton#RewriteBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.rewrite_hover_grad[0]}, stop:1 {t.rewrite_hover_grad[1]});
    border-color: {t.focus_border};
    color: {t.rewrite_text};
}}

QPushButton#TranslateBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.translate_grad[0]}, stop:1 {t.translate_grad[1]});
    border-color: {t.translate_border};
    color: {t.translate_text};
    font-weight: 700;
}}

QPushButton#TranslateBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.translate_hover_grad[0]}, stop:1 {t.translate_hover_grad[1]});
    border-color: {t.focus_border};
    color: {t.translate_text};
}}

QFrame#ToolbarCard QPushButton {{
    padding: 6px 11px;
}}

QFrame#ToolbarCard QPushButton#DrawToolBtn,
QPushButton#DrawToolBtn {{
    background-color: {t.window_bg};
    border: 1.5px solid {t.border};
    border-radius: 8px;
    padding: 2px;
    font-size: 13px;
    font-weight: 600;
    color: {t.btn_text};
}}

QFrame#ToolbarCard QPushButton#DrawToolBtn:hover,
QPushButton#DrawToolBtn:hover {{
    background-color: {t.btn_hover_bg};
    border-color: {t.focus_border};
    color: {t.btn_hover_text};
}}

QFrame#ToolbarCard QPushButton#DrawToolBtn:checked,
QPushButton#DrawToolBtn:checked {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.primary_grad[0]}, stop:1 {t.primary_grad[1]});
    border-color: {t.primary_border};
    color: {t.primary_text};
}}

QFrame#ToolbarCard QPushButton#DrawSizeBtn,
QPushButton#DrawSizeBtn {{
    background-color: {t.window_bg};
    border: 1.5px solid {t.border};
    border-radius: 8px;
    padding: 2px 4px;
    font-size: 11px;
    font-weight: 700;
    color: {t.text_muted};
}}

QFrame#ToolbarCard QPushButton#DrawSizeBtn:hover,
QPushButton#DrawSizeBtn:hover {{
    background-color: {t.btn_hover_bg};
    border-color: {t.focus_border};
}}

QFrame#ToolbarCard QPushButton#DrawSizeBtn:checked,
QPushButton#DrawSizeBtn:checked {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.primary_grad[0]}, stop:1 {t.primary_grad[1]});
    border-color: {t.primary_border};
    color: {t.primary_text};
}}

QFrame#ToolbarCard QPushButton#ChipBtn {{
    padding: 5px 11px;
}}

QPushButton#ChipBtn {{
    background-color: {t.chip_bg};
    border: 1.5px solid {t.chip_border};
    border-radius: 13px;
    padding: 3px 9px;
    font-size: 11.5px;
    font-weight: 600;
    color: {t.chip_text};
}}

QPushButton#ChipBtn:hover {{
    background-color: {t.chip_hover_bg};
    border-color: {t.chip_hover_border};
    color: {t.chip_hover_text};
}}

QPushButton#ChipBtn:checked {{
    background-color: {t.chip_hover_bg};
    border-color: {t.focus_border};
    color: {t.chip_hover_text};
}}

QFrame#ToolbarCard QPushButton#QuickTranslateBtn,
QPushButton#QuickTranslateBtn {{
    background-color: {t.quick_bg};
    border: 1.5px solid {t.quick_border};
    border-radius: 10px;
    padding: 4px 9px;
    font-size: 12px;
    font-weight: 700;
    color: {t.quick_text};
}}

QFrame#ToolbarCard QPushButton#QuickTranslateBtn:hover,
QPushButton#QuickTranslateBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.translate_grad[0]}, stop:1 {t.translate_grad[1]});
    border-color: {t.translate_border};
    color: {t.translate_text};
}}

QFrame#ToolbarCard QPushButton#QuickTranslateBtn:disabled,
QPushButton#QuickTranslateBtn:disabled {{
    color: {t.btn_disabled_text};
    background-color: {t.btn_disabled_bg};
    border-color: {t.btn_disabled_border};
}}

QPushButton#DangerBtn {{
    background-color: {t.danger_bg};
    border-color: {t.danger_border};
    color: {t.danger_text};
}}

QPushButton#DangerBtn:hover {{
    background-color: #FB7185;
    border-color: #F43F5E;
    color: #FFFFFF;
}}

QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {_rgba(t.input_bg, 252)}, stop:1 {_rgba(t.section_bg, 246)});
    color: {t.text_primary};
    border: 1px solid {_rgba(t.border, 220)};
    border-radius: 13px;
    padding: 8px 11px;
    selection-background-color: {t.selection_bg};
    selection-color: {t.selection_text};
}}

QSpinBox, QDoubleSpinBox {{
    padding: 6px 10px;
}}

QPlainTextEdit, QTextBrowser {{
    font-size: {font_px}px;
}}

QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 2px solid {t.focus_border};
    background: {_rgba(t.input_bg, 255)};
}}

QToolTip {{
    background: {_rgba(t.card_bg, 250)};
    color: {t.text_primary};
    border: 1px solid {_rgba(t.focus_border, 190)};
    border-radius: 9px;
    padding: 6px 9px;
}}

QScrollArea {{
    background: transparent;
    border: none;
}}

QComboBox::drop-down {{
    border: none;
    width: 24px;
}}

QComboBox QAbstractItemView {{
    background-color: {t.card_bg};
    color: {t.text_primary};
    border: 1.5px solid {t.border};
    border-radius: 8px;
    selection-background-color: {t.menu_hover_bg};
    selection-color: {t.menu_hover_text};
    padding: 4px;
}}

QCheckBox {{
    spacing: 8px;
    color: {t.text_primary};
    font-weight: 500;
}}

QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 6px;
    border: 1.5px solid {t.focus_border};
    background-color: {t.input_bg};
}}

QCheckBox::indicator:checked {{
    background-color: {t.focus_border};
    border-color: {t.primary_border};
}}

QSplitter::handle {{
    background-color: {t.splitter_bg};
    border-radius: 2px;
    margin: 1px;
}}

QSplitter::handle:hover {{
    background-color: {t.splitter_hover};
}}

QTabWidget::pane {{
    border: 1.5px solid {t.border};
    border-radius: 14px;
    background-color: {t.card_bg};
    top: -1px;
}}

QTabBar::tab {{
    background-color: {t.tab_bg};
    color: {t.tab_text};
    border: 1.5px solid {t.border};
    border-bottom: none;
    border-top-left-radius: 11px;
    border-top-right-radius: 11px;
    padding: 6px 14px;
    margin-right: 4px;
    font-weight: 600;
}}

QTabBar::tab:hover {{
    background-color: {t.tab_hover_bg};
    color: {t.tab_selected_text};
}}

QTabBar::tab:selected {{
    background-color: {t.card_bg};
    color: {t.tab_selected_text};
    border-top: 3px solid {t.tab_accent};
    font-weight: 700;
}}

QMenu {{
    background-color: {t.card_bg};
    color: {t.text_primary};
    border: 1.5px solid {t.border};
    border-radius: 12px;
    padding: 6px;
}}

QMenu::item {{
    padding: 7px 16px;
    border-radius: 8px;
}}

QMenu::item:selected {{
    background-color: {t.menu_hover_bg};
    color: {t.menu_hover_text};
}}

QMenu::separator {{
    height: 1px;
    background-color: {t.border};
    margin: 4px 8px;
}}

QScrollBar:vertical {{
    background: {t.scroll_track};
    width: 9px;
    margin: 2px;
    border-radius: 4px;
}}

QScrollBar::handle:vertical {{
    background: {t.scroll_handle};
    min-height: 28px;
    border-radius: 4px;
}}

QScrollBar::handle:vertical:hover {{
    background: {t.scroll_hover};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    height: 0px;
    background: none;
}}

QScrollBar:horizontal {{
    background: {t.scroll_track};
    height: 9px;
    margin: 2px;
    border-radius: 4px;
}}

QScrollBar::handle:horizontal {{
    background: {t.scroll_handle};
    min-width: 28px;
    border-radius: 4px;
}}

QScrollBar::handle:horizontal:hover {{
    background: {t.scroll_hover};
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    width: 0px;
    background: none;
}}
"""


APP_STYLESHEET = build_stylesheet(DEFAULT_UI_THEME)
