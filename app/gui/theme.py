"""Dark / light themes (Qt style sheets) and the urgency colours."""

from __future__ import annotations

from PySide6.QtGui import QColor

from app.models import Urgency

_PALETTES = {
    "dark": dict(bg="#14161c", panel="#1c1f27", panel2="#242833", border="#2f3442", text="#e7e9ee",
                 muted="#9aa1b2", accent="#6c8cff", accent_text="#0b1020", danger="#ff6b6b", ok="#4cc38a",
                 warn="#f5a524", input="#12141a"),
    "light": dict(bg="#f4f5f8", panel="#ffffff", panel2="#eceef4", border="#d5d9e4", text="#1b1e27",
                  muted="#5b6275", accent="#3b5bdb", accent_text="#ffffff", danger="#d6336c", ok="#2b8a3e",
                  warn="#e67700", input="#ffffff"),
}

# (background tint, text) per urgency, per theme.
_URGENCY = {
    "dark": {
        Urgency.OVERDUE: ("#4a1f26", "#ff9aa5"),
        Urgency.DUE_24H: ("#4a3a14", "#ffd27a"),
        Urgency.DUE_WEEK: ("#3d3a1a", "#e8e08a"),
        Urgency.DONE: ("#183a2b", "#7fdcae"),
        Urgency.LATER: (None, None),
        Urgency.NO_DATE: (None, None),
    },
    "light": {
        Urgency.OVERDUE: ("#ffe3e8", "#a61e4d"),
        Urgency.DUE_24H: ("#fff0d1", "#9c5a00"),
        Urgency.DUE_WEEK: ("#fdf6c6", "#6b5d00"),
        Urgency.DONE: ("#dcf5e6", "#1f6b3a"),
        Urgency.LATER: (None, None),
        Urgency.NO_DATE: (None, None),
    },
}


def urgency_colors(theme: str, urg: Urgency) -> tuple[QColor | None, QColor | None]:
    bg, fg = _URGENCY.get(theme, _URGENCY["dark"])[urg]
    return (QColor(bg) if bg else None, QColor(fg) if fg else None)


def palette(theme: str) -> dict[str, str]:
    return _PALETTES.get(theme, _PALETTES["dark"])


def stylesheet(theme: str) -> str:
    p = palette(theme)
    return f"""
* {{ font-family: "Segoe UI", sans-serif; font-size: 13px; }}
QWidget {{ background: {p['bg']}; color: {p['text']}; }}
QDialog, QMainWindow {{ background: {p['bg']}; }}
QLabel {{ background: transparent; }}
QLabel#title {{ font-size: 22px; font-weight: 600; }}
QLabel#muted {{ color: {p['muted']}; }}
QLabel#error {{ color: {p['danger']}; }}
QLabel#banner {{ background: {p['panel2']}; border: 1px solid {p['danger']}; border-radius: 8px; padding: 8px 12px; }}
QFrame#sidebar {{ background: {p['panel']}; border-right: 1px solid {p['border']}; }}
QFrame#card, QFrame#detail {{ background: {p['panel']}; border: 1px solid {p['border']}; border-radius: 10px; }}
QPushButton {{ background: {p['panel2']}; border: 1px solid {p['border']}; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: {p['accent']}; }}
QPushButton:disabled {{ color: {p['muted']}; }}
QPushButton#primary {{ background: {p['accent']}; color: {p['accent_text']}; border: none; font-weight: 600; }}
QPushButton#primary:disabled {{ background: {p['border']}; color: {p['muted']}; }}
QPushButton#danger {{ border-color: {p['danger']}; color: {p['danger']}; }}
QPushButton#nav {{ text-align: left; border: none; background: transparent; padding: 10px 14px; border-radius: 8px; }}
QPushButton#nav:hover {{ background: {p['panel2']}; }}
QPushButton#nav:checked {{ background: {p['panel2']}; color: {p['accent']}; font-weight: 600; }}
QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox, QSpinBox {{
    background: {p['input']}; border: 1px solid {p['border']}; border-radius: 8px; padding: 6px 8px;
    selection-background-color: {p['accent']}; selection-color: {p['accent_text']}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {p['accent']}; }}
QComboBox QAbstractItemView {{ background: {p['panel']}; selection-background-color: {p['accent']};
    selection-color: {p['accent_text']}; }}
QTableView, QListWidget {{ background: {p['panel']}; alternate-background-color: {p['panel']};
    border: 1px solid {p['border']}; border-radius: 10px; gridline-color: transparent; outline: 0; }}
QTableView::item {{ padding: 6px; }}
QTableView::item:selected, QListWidget::item:selected {{ background: {p['accent']}; color: {p['accent_text']}; }}
QListWidget::item {{ padding: 8px; border-radius: 6px; }}
QHeaderView::section {{ background: {p['panel2']}; color: {p['muted']}; border: none; padding: 8px;
    border-bottom: 1px solid {p['border']}; }}
QCheckBox {{ spacing: 8px; background: transparent; }}
QGroupBox {{ border: 1px solid {p['border']}; border-radius: 10px; margin-top: 14px; padding: 14px 10px 10px 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {p['muted']}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {p['border']}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QProgressBar {{ background: {p['panel2']}; border: none; border-radius: 4px; height: 6px; }}
QProgressBar::chunk {{ background: {p['accent']}; border-radius: 4px; }}
QToolTip {{ background: {p['panel2']}; color: {p['text']}; border: 1px solid {p['border']}; }}
"""
