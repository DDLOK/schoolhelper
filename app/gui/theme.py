"""Visual system. Two palettes (Midnight for dark, Paper for light), one accent, and urgency colours that carry meaning:
the coloured bar at the left of every homework row is the thing to read first."""

from __future__ import annotations

PALETTES = {
    "dark": dict(
        bg="#0d1320", surface="#141c2e", raised="#1b2540", line="#263250", text="#e8ecf5", muted="#8d98b3",
        accent="#4c7dff", accent_text="#ffffff", danger="#ff5470", ok="#3ddc97", input="#101828",
        overdue="#ff5470", soon="#ffb020", week="#5cc8ff", later="#3a4766", done="#3ddc97",
    ),
    "light": dict(
        bg="#f1f4f9", surface="#ffffff", raised="#e9eef7", line="#d9dfeb", text="#16203a", muted="#5d6a88",
        accent="#2f5fe8", accent_text="#ffffff", danger="#d6284a", ok="#1e9e68", input="#ffffff",
        overdue="#d6284a", soon="#d98200", week="#1b8fc7", later="#b8c2d8", done="#1e9e68",
    ),
}

HEAD_FONT = '"Bahnschrift", "Segoe UI Variable Display", "Segoe UI"'


def palette(theme: str) -> dict[str, str]:
    return PALETTES.get(theme, PALETTES["dark"])


def stylesheet(theme: str) -> str:
    p = palette(theme)
    return f"""
* {{ font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif; font-size: 13px; }}
QWidget {{ background: {p['bg']}; color: {p['text']}; }}
QDialog, QMainWindow {{ background: {p['bg']}; }}
QLabel {{ background: transparent; }}
QLabel#headline {{ font-family: {HEAD_FONT}; font-size: 30px; font-weight: 600; }}
QLabel#title {{ font-family: {HEAD_FONT}; font-size: 22px; font-weight: 600; }}
QLabel#brand {{ font-family: {HEAD_FONT}; font-size: 17px; font-weight: 700; letter-spacing: 1px; }}
QLabel#groupTitle {{ font-family: {HEAD_FONT}; font-size: 15px; font-weight: 600; padding-top: 14px; }}
QLabel#groupTitle[overdue="true"] {{ color: {p['overdue']}; }}
QLabel#muted {{ color: {p['muted']}; }}
QLabel#error {{ color: {p['danger']}; }}
QLabel#banner {{ background: {p['surface']}; border: 1px solid {p['danger']}; border-radius: 6px; padding: 8px 12px; }}
QLabel#empty {{ color: {p['muted']}; font-size: 14px; }}

QFrame#rail {{ background: {p['surface']}; border-right: 1px solid {p['line']}; }}
QFrame#account {{ background: {p['bg']}; border: 1px solid {p['line']}; border-radius: 8px; }}
QFrame#account QLabel {{ background: transparent; }}
QLabel#accountName {{ font-weight: 600; font-size: 14px; }}
QLabel#dot {{ font-size: 16px; }}
QLabel#dot[state="ok"] {{ color: {p['ok']}; }}
QLabel#dot[state="warn"] {{ color: {p['soon']}; }}
QLabel#dot[state="bad"] {{ color: {p['danger']}; }}
QLabel#dot[state="off"] {{ color: {p['later']}; }}

QFrame#row {{ background: {p['surface']}; border: 1px solid {p['line']}; border-left: 5px solid {p['later']};
    border-radius: 6px; }}
QFrame#row:hover {{ border-color: {p['accent']}; }}
QFrame#row[urgency="overdue"] {{ border-left-color: {p['overdue']}; }}
QFrame#row[urgency="due_24h"] {{ border-left-color: {p['soon']}; }}
QFrame#row[urgency="due_week"] {{ border-left-color: {p['week']}; }}
QFrame#row[urgency="done"] {{ border-left-color: {p['done']}; }}
QFrame#row QLabel, QFrame#row QWidget {{ background: transparent; }}
QLabel#rowTime {{ font-family: {HEAD_FONT}; font-size: 20px; font-weight: 600; }}
QLabel#rowTitle {{ font-size: 14px; font-weight: 600; }}
QLabel#rowRel {{ font-weight: 600; }}
QLabel#rowRel[urgency="overdue"] {{ color: {p['overdue']}; }}
QLabel#rowRel[urgency="due_24h"] {{ color: {p['soon']}; }}
QLabel#rowRel[urgency="due_week"] {{ color: {p['week']}; }}
QLabel#rowRel[urgency="done"] {{ color: {p['done']}; }}
QLabel#rowBody {{ color: {p['text']}; padding: 6px 0 2px 0; }}

QPushButton {{ background: {p['raised']}; border: 1px solid {p['line']}; border-radius: 6px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: {p['accent']}; }}
QPushButton:disabled {{ color: {p['muted']}; }}
QPushButton#primary {{ background: {p['accent']}; color: {p['accent_text']}; border: none; font-weight: 600; padding: 9px 20px; }}
QPushButton#primary:hover {{ background: {p['accent']}; border: none; }}
QPushButton#primary:disabled {{ background: {p['line']}; color: {p['muted']}; }}
QPushButton#danger {{ border-color: {p['danger']}; color: {p['danger']}; }}
QPushButton#link {{ background: transparent; border: none; color: {p['accent']}; padding: 2px 0; text-align: left; }}
QPushButton#link:hover {{ text-decoration: underline; }}
QPushButton#nav {{ text-align: left; border: none; background: transparent; padding: 9px 12px; border-radius: 6px; }}
QPushButton#nav:hover {{ background: {p['raised']}; }}
QPushButton#nav:checked {{ background: {p['raised']}; font-weight: 600; }}
QPushButton#seg {{ border-radius: 0; margin-left: -1px; padding: 6px 14px; }}
QPushButton#seg[pos="first"] {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; margin-left: 0; }}
QPushButton#seg[pos="last"] {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px; }}
QPushButton#seg:checked {{ background: {p['accent']}; color: {p['accent_text']}; border-color: {p['accent']}; font-weight: 600; }}

QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox, QSpinBox {{
    background: {p['input']}; border: 1px solid {p['line']}; border-radius: 6px; padding: 6px 9px;
    selection-background-color: {p['accent']}; selection-color: {p['accent_text']}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {p['accent']}; }}
QComboBox QAbstractItemView {{ background: {p['surface']}; selection-background-color: {p['accent']};
    selection-color: {p['accent_text']}; border: 1px solid {p['line']}; }}
QCheckBox {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {p['muted']}; border-radius: 4px; background: {p['input']}; }}
QCheckBox::indicator:checked {{ background: {p['accent']}; border-color: {p['accent']}; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; border: none; }}
QGroupBox {{ background: {p['surface']}; border: 1px solid {p['line']}; border-radius: 8px; margin-top: 16px; padding: 18px 12px 12px 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; background: {p['bg']}; font-family: {HEAD_FONT}; font-size: 14px; font-weight: 600; }}
QGroupBox QLabel, QGroupBox QCheckBox {{ background: transparent; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p['line']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QProgressBar {{ background: {p['raised']}; border: none; border-radius: 2px; max-height: 4px; }}
QProgressBar::chunk {{ background: {p['accent']}; border-radius: 2px; }}
QToolTip {{ background: {p['raised']}; color: {p['text']}; border: 1px solid {p['line']}; padding: 4px 6px; }}
"""
