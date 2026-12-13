"""Shared dark-mode stylesheet for Screenshot AI windows."""

APP_STYLESHEET = """
QWidget {
    background-color: #0F172A;
    color: #F1F5F9;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}

QFrame#Card, QFrame#ToolbarCard {
    background-color: #1E293B;
    border: 1px solid #334155;
    border-radius: 10px;
}

QLabel#MutedLabel {
    color: #94A3B8;
    font-size: 12px;
}

QLabel#TitleLabel {
    color: #F8FAFC;
    font-size: 15px;
    font-weight: 600;
}

QLabel#BadgeLabel {
    background-color: #1E293B;
    border: 1px solid #334155;
    border-radius: 6px;
    color: #38BDF8;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}

QLabel#InfoBadge {
    background-color: #1E1B4B;
    border: 1px solid #4F46E5;
    border-radius: 6px;
    color: #C7D2FE;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#ModeBtn {
    background-color: #172033;
    border: 1px solid #334155;
    border-radius: 7px;
    color: #CBD5E1;
    padding: 6px 12px;
    font-weight: 600;
}

QPushButton#ModeBtn:hover {
    background-color: #334155;
    color: #FFFFFF;
}

QPushButton#ModeBtn:checked {
    background-color: #4F46E5;
    border-color: #818CF8;
    color: #FFFFFF;
}

QPushButton {
    background-color: #1E293B;
    color: #F1F5F9;
    border: 1px solid #334155;
    border-radius: 7px;
    padding: 7px 13px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #334155;
    border-color: #475569;
}

QPushButton:pressed {
    background-color: #0F172A;
}

QPushButton:disabled {
    color: #64748B;
    background-color: #172033;
    border-color: #1E293B;
}

QPushButton#PrimaryBtn {
    background-color: #0284C7;
    border-color: #0EA5E9;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#PrimaryBtn:hover {
    background-color: #0EA5E9;
}

QPushButton#SuccessBtn {
    background-color: #059669;
    border-color: #10B981;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#AiBtn {
    background-color: #7C3AED;
    border-color: #8B5CF6;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#AiBtn:hover {
    background-color: #8B5CF6;
}

QPushButton#GoogleAiBtn {
    background-color: #2563EB;
    border-color: #3B82F6;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#GoogleAiBtn:hover {
    background-color: #3B82F6;
}

QPushButton#RewriteBtn {
    background-color: #0F766E;
    border-color: #14B8A6;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#RewriteBtn:hover {
    background-color: #0D9488;
}

QPushButton#TranslateBtn {
    background-color: #4F46E5;
    border-color: #6366F1;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#TranslateBtn:hover {
    background-color: #6366F1;
}

QFrame#ToolbarCard QPushButton {
    padding: 6px 11px;
}

QFrame#ToolbarCard QPushButton#DrawToolBtn,
QPushButton#DrawToolBtn {
    background-color: #172033;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 2px;
    font-size: 13px;
    font-weight: 600;
}

QFrame#ToolbarCard QPushButton#DrawToolBtn:hover,
QPushButton#DrawToolBtn:hover {
    background-color: #334155;
    border-color: #475569;
}

QFrame#ToolbarCard QPushButton#DrawToolBtn:checked,
QPushButton#DrawToolBtn:checked {
    background-color: #0284C7;
    border-color: #38BDF8;
    color: #FFFFFF;
}

QFrame#ToolbarCard QPushButton#DrawSizeBtn,
QPushButton#DrawSizeBtn {
    background-color: #172033;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 2px 4px;
    font-size: 11px;
    font-weight: 600;
    color: #CBD5E1;
}

QFrame#ToolbarCard QPushButton#DrawSizeBtn:hover,
QPushButton#DrawSizeBtn:hover {
    background-color: #334155;
}

QFrame#ToolbarCard QPushButton#DrawSizeBtn:checked,
QPushButton#DrawSizeBtn:checked {
    background-color: #0284C7;
    border-color: #38BDF8;
    color: #FFFFFF;
}

QFrame#ToolbarCard QPushButton#ChipBtn {
    padding: 4px 10px;
}

QPushButton#ChipBtn {
    background-color: #172033;
    border: 1px solid #334155;
    border-radius: 13px;
    padding: 4px 10px;
    font-size: 11px;
    color: #CBD5E1;
}

QPushButton#ChipBtn:hover {
    background-color: #334155;
    color: #FFFFFF;
}

QPushButton#DangerBtn {
    background-color: #1E293B;
    border-color: #475569;
    color: #FCA5A5;
}

QPushButton#DangerBtn:hover {
    background-color: #7F1D1D;
    border-color: #EF4444;
    color: #FFFFFF;
}

QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox {
    background-color: #0B1120;
    color: #F8FAFC;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 8px 10px;
    selection-background-color: #0284C7;
}

QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {
    border-color: #38BDF8;
}

QComboBox::drop-down {
    border: none;
    width: 24px;
}

QTabWidget::pane {
    border: 1px solid #334155;
    border-radius: 8px;
    background-color: #0F172A;
    top: -1px;
}

QTabBar::tab {
    background-color: #1E293B;
    color: #94A3B8;
    border: 1px solid #334155;
    border-bottom: none;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    padding: 7px 14px;
    margin-right: 4px;
    font-weight: 500;
}

QTabBar::tab:selected {
    background-color: #0F172A;
    color: #F8FAFC;
    font-weight: 600;
}
"""
