"""SPARTA Studio design system: colour tokens, one QSS template for both themes, themed inline styles.

Everything visual goes through here:
  * ``TOKENS``          - the two palettes (dark / light) with identical keys;
  * ``get_stylesheet``  - application QSS rendered from the template;
  * ``set_qss``         - replacement for ``widget.setStyleSheet``: legacy hard-coded colours are mapped to the
                          tokens of the active theme and re-applied when the user switches the theme;
  * ``apply_theme``     - Fusion style + QPalette + QSS + re-tinting of live widgets.
"""

from __future__ import annotations

import colorsys
import re
import sys
from functools import lru_cache

TOKENS: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#0F1217",            # window
        "panel": "#151920",         # docks, bars
        "card": "#1B2028",          # grouped content
        "control": "#232933",       # buttons
        "control_hover": "#2D3541",
        "control_press": "#1D222B",
        "field": "#10141A",         # inputs, lists
        "border": "#2A313C",
        "border_strong": "#3B4553",
        "text": "#E9EDF3",
        "text2": "#B4BECC",
        "text3": "#8A95A5",
        "disabled": "#5C6675",
        "primary": "#E5AE3B",
        "primary_hover": "#F2C059",
        "primary_press": "#CB9628",
        "on_primary": "#1C1503",
        "accent_text": "#F0C060",
        "soft": "#2B2618",
        "soft_hover": "#373020",
        "soft_border": "#6E5822",
        "select": "#2C3544",
        "gold": "#F0C060",
        "green": "#5CCB8B",
        "red": "#F07A7A",
        "orange": "#F0A35E",
        "cyan": "#5CC8E4",
        "blue": "#74A9F7",
        "violet": "#B196F2",
        "green_bg": "#16291F",
        "red_bg": "#321B1E",
        "orange_bg": "#30231A",
        "cyan_bg": "#152A32",
        "blue_bg": "#1A2740",
        "violet_bg": "#262040",
        "scroll": "#3A4452",
        "tooltip": "#2A313C",
    },
    "light": {
        "bg": "#EEF0F4",
        "panel": "#F8F9FB",
        "card": "#FFFFFF",
        "control": "#FFFFFF",
        "control_hover": "#F0F3F7",
        "control_press": "#E3E8EF",
        "field": "#FFFFFF",
        "border": "#D8DDE5",
        "border_strong": "#B4BDCA",
        "text": "#1A2029",
        "text2": "#465160",
        "text3": "#626E7E",
        "disabled": "#A0A9B6",
        "primary": "#E5AE3B",
        "primary_hover": "#EFBB4C",
        "primary_press": "#D09A29",
        "on_primary": "#1C1503",
        "accent_text": "#7E5700",
        "soft": "#FBF1D9",
        "soft_hover": "#F6E7C0",
        "soft_border": "#DDBB6C",
        "select": "#E4EAF3",
        "gold": "#7E5700",
        "green": "#17693D",
        "red": "#B3261E",
        "orange": "#94490B",
        "cyan": "#0B6580",
        "blue": "#1F57B5",
        "violet": "#6341B4",
        "green_bg": "#E3F4EA",
        "red_bg": "#FBE7E6",
        "orange_bg": "#FBECDF",
        "cyan_bg": "#E0F2F7",
        "blue_bg": "#E5EEFC",
        "violet_bg": "#EEE8FB",
        "scroll": "#C0C8D3",
        "tooltip": "#1F2630",
    },
}

_ACTIVE = "dark"

_QSS = """
/* ---------- base ---------- */
QWidget { color: @text; font-family: "Segoe UI", "Noto Sans", sans-serif; font-size: 9.25pt; }
QMainWindow, QDialog, QMessageBox, QProgressDialog, QInputDialog { background-color: @bg; }
QLabel, QCheckBox, QRadioButton { background: transparent; }
QLabel:disabled { color: @disabled; }
QMainWindow::separator { background-color: @border; width: 1px; height: 1px; }
QMainWindow::separator:hover { background-color: @primary; }
QToolTip { background-color: @tooltip; color: #F4F6F9; border: 1px solid @border_strong; padding: 5px 8px; }
QSplitter::handle { background: transparent; }
QSplitter::handle:hover { background: @border_strong; }

QLabel[role="h1"] { font-size: 17pt; font-weight: 600; }
QLabel[role="h2"] { font-size: 11.5pt; font-weight: 600; }
QLabel[role="muted"] { color: @text3; }
QLabel[role="caption"] { color: @text3; font-size: 8.5pt; }
QLabel[role="hint"] { color: @text2; background-color: @card; border: 1px solid @border; border-radius: 8px; padding: 8px 12px; }
QLabel[role="section"] { color: @text2; font-weight: 600; }
QLabel[role="metric"] { font-size: 10.5pt; font-weight: 600; }
QLabel[role="badge"] { color: @accent_text; background: @soft; border-radius: 4px; padding: 2px 7px; font-size: 8.5pt; }
QLabel[role="key"] { color: @text3; border: 1px solid @border; border-radius: 4px; padding: 1px 5px; font-size: 8pt; }

/* ---------- menus ---------- */
QMenuBar { background-color: @panel; border: none; padding: 3px 6px; color: @text2; }
QMenuBar::item { padding: 5px 10px; border-radius: 5px; background: transparent; }
QMenuBar::item:selected, QMenuBar::item:pressed { background-color: @control_hover; color: @text; }
QMenu { background-color: @card; border: 1px solid @border_strong; padding: 5px; }
QMenu::item { padding: 6px 26px 6px 10px; border-radius: 4px; color: @text; }
QMenu::item:selected { background-color: @select; }
QMenu::item:disabled { color: @disabled; }
QMenu::icon { padding-left: 8px; }
QMenu::separator { height: 1px; background: @border; margin: 5px 8px; }
QMenu::indicator { width: 16px; height: 16px; margin-left: 8px; }
QMenu::indicator:checked { image: url("@img/check_text.png"); }
QMenu::right-arrow { image: url("@img/right.png"); width: 12px; height: 12px; margin-right: 6px; }

/* ---------- toolbars and tool buttons ---------- */
QToolBar { background-color: @panel; border: none; border-bottom: 1px solid @border; spacing: 3px; padding: 5px 8px; }
QToolBar::separator { background-color: @border; width: 1px; margin: 5px 6px; }
QToolButton { background-color: transparent; border: 1px solid transparent; border-radius: 6px; padding: 5px 8px; color: @text2; }
QToolButton:hover { background-color: @control_hover; color: @text; }
QToolButton:pressed { background-color: @control_press; }
QToolButton:checked { background-color: @soft; border-color: @soft_border; color: @accent_text; }
QToolButton:disabled { color: @disabled; }
QToolButton:focus { border-color: @primary; }
QToolButton::menu-indicator { image: none; width: 0px; }
QToolButton[popupMode="1"] { padding-right: 22px; }
QToolButton::menu-button { border: none; width: 20px; border-top-right-radius: 6px; border-bottom-right-radius: 6px; }
QToolButton::menu-arrow { image: url("@img/down.png"); width: 11px; height: 11px; }
QToolButton[pill="primary"] { background-color: @primary; color: @on_primary; font-weight: 600; }
QToolButton[pill="primary"]:hover { background-color: @primary_hover; }
QToolButton[pill="primary"]:pressed { background-color: @primary_press; }
QToolButton[pill="primary"]::menu-arrow { image: url("@img/down_dark.png"); }
QToolButton[pill="search"] { background-color: @field; border-color: @border; color: @text3; text-align: left; padding: 5px 10px; }
QToolButton[pill="search"]:hover { border-color: @border_strong; color: @text2; }
QToolButton[pill="segment"] { background-color: @field; border: 1px solid @border; border-radius: 0px; padding: 5px 12px; }
QToolButton[pill="segment"]:hover { background-color: @control_hover; }
QToolButton[pill="segment"]:checked { background-color: @soft; border-color: @soft_border; color: @accent_text; font-weight: 600; }
QToolButton[seg="first"] { border-top-left-radius: 6px; border-bottom-left-radius: 6px; }
QToolButton[seg="last"] { border-top-right-radius: 6px; border-bottom-right-radius: 6px; }
QToolButton[pill="chip"] { background-color: transparent; border: 1px solid @border; border-radius: 13px; padding: 4px 12px; }
QToolButton[pill="chip"]:hover { border-color: @border_strong; background-color: @control_hover; }
QToolButton[pill="chip"]:checked { background-color: @soft; border-color: @soft_border; color: @accent_text; }
QToolButton[pill="nav"] { border: none; border-left: 2px solid transparent; border-radius: 0px; padding: 6px 0px 5px 0px; color: @text3; font-size: 8pt; }
QToolButton[pill="nav"]:hover { background-color: @control_hover; color: @text; }
QToolButton[pill="nav"]:checked { background-color: @card; border-left: 2px solid @primary; color: @text; }

/* ---------- docks and surfaces ---------- */
QDockWidget { color: @text2; font-weight: 600; titlebar-close-icon: url("@img/close.png"); titlebar-normal-icon: url("@img/float.png"); }
QDockWidget::title { background-color: @panel; border-bottom: 1px solid @border; padding: 7px 10px; text-align: left; }
QWidget#Surface { background-color: @panel; }
QWidget#Rail { background-color: @bg; border-right: 1px solid @border; }
QWidget#Home, QWidget#HomeBody { background-color: @bg; }
QFrame[panel="header"] { background-color: @panel; border: none; border-bottom: 1px solid @border; }
QFrame[panel="card"] { background-color: @card; border: 1px solid @border; border-radius: 8px; }
QFrame[panel="metric"] { background: transparent; border: none; }
QFrame[panel="strip"] { background-color: @panel; border: none; border-bottom: 1px solid @border; }
QFrame[panel="camstrip"] { background-color: @panel; border: none; border-top: 1px solid @border; }
QFrame[panel="dropzone"] { background-color: @panel; border: 1px dashed @border_strong; border-radius: 10px; }
QFrame[panel="dropzone"][hot="true"] { background-color: @soft; border-color: @primary; }

/* ---------- tabs ---------- */
QTabWidget::pane { border: none; border-top: 1px solid @border; background: transparent; }
QTabBar { background: transparent; }
QTabBar::tab { background: transparent; color: @text3; border: none; border-bottom: 2px solid transparent; padding: 8px 12px; margin-right: 2px; }
QTabBar::tab:selected { color: @text; border-bottom: 2px solid @primary; }
QTabBar::tab:hover:!selected { color: @text; background-color: @control_hover; }
QTabBar::tab:disabled { color: @disabled; }

/* ---------- buttons ---------- */
QPushButton { background-color: @control; color: @text; border: 1px solid @border; border-radius: 6px; padding: 6px 10px; }
QPushButton:hover { background-color: @control_hover; border-color: @border_strong; }
QPushButton:pressed { background-color: @control_press; }
QPushButton:focus { border-color: @primary; }
QPushButton:checked { background-color: @soft; border-color: @soft_border; color: @accent_text; }
QPushButton:disabled { color: @disabled; background-color: transparent; border-color: @border; }
QPushButton::menu-indicator { image: url("@img/down.png"); width: 11px; height: 11px; right: 8px; subcontrol-position: right center; }
QPushButton[menu="true"] { padding-right: 28px; }
QPushButton[pill="segment"] { background-color: @field; border-radius: 0px; border-right-width: 0px; padding: 6px 8px; }
QPushButton[pill="segment"]:hover { background-color: @control_hover; }
QPushButton[pill="segment"]:checked { background-color: @soft; border-color: @soft_border; color: @accent_text; font-weight: 600; }
QPushButton[seg="first"] { border-top-left-radius: 6px; border-bottom-left-radius: 6px; }
QPushButton[seg="last"] { border-top-right-radius: 6px; border-bottom-right-radius: 6px; border-right-width: 1px; }
QPushButton[accent="sparta"], QPushButton[accent="ok"], QPushButton:default { background-color: @primary; border-color: @primary; color: @on_primary; font-weight: 600; }
QPushButton[accent="sparta"]:hover, QPushButton[accent="ok"]:hover, QPushButton:default:hover { background-color: @primary_hover; border-color: @primary_hover; }
QPushButton[accent="sparta"]:pressed, QPushButton[accent="ok"]:pressed { background-color: @primary_press; border-color: @primary_press; }
QPushButton[accent="sparta"]:focus, QPushButton[accent="ok"]:focus { border: 2px solid @text; padding: 5px 9px; }
QPushButton[accent="sparta"]:disabled, QPushButton[accent="ok"]:disabled { background-color: transparent; border-color: @border; color: @disabled; }
QPushButton[accent="soft"], QPushButton[accent="cyan"] { background-color: @soft; border-color: @soft_border; color: @accent_text; font-weight: 600; }
QPushButton[accent="soft"]:hover, QPushButton[accent="cyan"]:hover { background-color: @soft_hover; }
QPushButton[accent="soft"]:disabled, QPushButton[accent="cyan"]:disabled { background-color: transparent; border-color: @border; color: @disabled; }
QPushButton[accent="cyan"]:checked { background-color: @primary; border-color: @primary; color: @on_primary; }
QPushButton[accent="team_t"] { background-color: @red_bg; border-color: @red; color: @red; }
QPushButton[accent="team_ct"] { background-color: @blue_bg; border-color: @blue; color: @blue; }
QPushButton[accent="team_t"]:hover, QPushButton[accent="team_ct"]:hover { border-color: @text; }
QPushButton[accent="ghost"] { background: transparent; border-color: transparent; color: @text2; padding: 5px 8px; }
QPushButton[accent="ghost"]:hover { background-color: @control_hover; color: @text; }
QPushButton[accent="ghost"]:checked { background-color: @soft; border-color: @soft_border; color: @accent_text; }
QPushButton[accent="ghost"]:focus { border-color: @primary; }

/* ---------- groups ---------- */
QGroupBox { background-color: @card; border: 1px solid @border; border-radius: 8px; margin: 0px; padding: 27px 3px 3px 3px; font-weight: 600; color: @text; }
QGroupBox::title { subcontrol-origin: border; subcontrol-position: top left; left: 12px; top: 9px; padding: 0px; background: transparent; color: @text; }
QGroupBox::indicator { width: 16px; height: 16px; }

/* ---------- fields ---------- */
QLineEdit, QAbstractSpinBox, QComboBox, QTextEdit, QPlainTextEdit { background-color: @field; color: @text; border: 1px solid @border; border-radius: 6px; padding: 5px 8px; selection-background-color: @primary; selection-color: @on_primary; }
QLineEdit:hover, QAbstractSpinBox:hover, QComboBox:hover { border-color: @border_strong; }
QLineEdit:focus, QAbstractSpinBox:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus { border-color: @primary; }
QLineEdit:disabled, QAbstractSpinBox:disabled, QComboBox:disabled, QTextEdit:disabled, QPlainTextEdit:disabled { color: @disabled; background: transparent; }
QAbstractSpinBox { padding: 3px 20px 3px 0px; }
QAbstractSpinBox QLineEdit, QAbstractSpinBox QLineEdit:hover, QAbstractSpinBox QLineEdit:focus, QAbstractSpinBox QLineEdit:disabled { background: transparent; border: none; border-radius: 0px; padding: 2px 0px 2px 7px; }
#ToolPanels QAbstractSpinBox, #BottomTimelineDock QAbstractSpinBox { min-width: 34px; }
QAbstractSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 19px; border: none; background: transparent; margin: 1px 1px 0px 0px; }
QAbstractSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; width: 19px; border: none; background: transparent; margin: 0px 1px 1px 0px; }
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover { background-color: @control_hover; }
QAbstractSpinBox::up-arrow { image: url("@img/up.png"); width: 9px; height: 9px; }
QAbstractSpinBox::down-arrow { image: url("@img/down.png"); width: 9px; height: 9px; }
QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::up-arrow:off { image: url("@img/up_off.png"); }
QAbstractSpinBox::down-arrow:disabled, QAbstractSpinBox::down-arrow:off { image: url("@img/down_off.png"); }
QComboBox { padding-right: 22px; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox::down-arrow { image: url("@img/down.png"); width: 11px; height: 11px; }
QComboBox::down-arrow:disabled { image: url("@img/down_off.png"); }
QComboBox QAbstractItemView { background-color: @card; color: @text; border: 1px solid @border_strong; selection-background-color: @select; selection-color: @text; outline: none; padding: 3px; }

QCheckBox, QRadioButton { spacing: 7px; color: @text2; padding: 2px 0px; }
QCheckBox:hover, QRadioButton:hover { color: @text; }
QCheckBox:disabled, QRadioButton:disabled { color: @disabled; }
QCheckBox::indicator, QGroupBox::indicator, QAbstractItemView::indicator { width: 15px; height: 15px; border-radius: 4px; border: 1px solid @border_strong; background-color: @field; }
QCheckBox::indicator:hover, QAbstractItemView::indicator:hover { border-color: @primary; }
QCheckBox::indicator:checked, QGroupBox::indicator:checked, QAbstractItemView::indicator:checked { background-color: @primary; border-color: @primary; image: url("@img/check.png"); }
QCheckBox::indicator:disabled { border-color: @border; background-color: transparent; }
QCheckBox::indicator:checked:disabled { background-color: @border_strong; border-color: @border_strong; }
QCheckBox:focus { color: @accent_text; }
QRadioButton::indicator { width: 15px; height: 15px; border-radius: 8px; border: 1px solid @border_strong; background-color: @field; }
QRadioButton::indicator:checked { border: 5px solid @primary; width: 7px; height: 7px; background-color: @on_primary; }

/* ---------- item views ---------- */
QAbstractItemView { background-color: @field; alternate-background-color: @panel; border: 1px solid @border; border-radius: 6px; gridline-color: @border; outline: none; selection-background-color: @select; selection-color: @text; }
QListWidget, QTreeWidget { padding: 3px; }
QListWidget::item, QTreeWidget::item { padding: 4px 6px; border-radius: 4px; color: @text; }
QListWidget::item:hover, QTreeWidget::item:hover { background-color: @control; }
QListWidget::item:selected, QTreeWidget::item:selected, QTableWidget::item:selected { background-color: @select; color: @text; }
QTreeView::branch { background: transparent; }
QTreeView::branch:has-children:closed { image: url("@img/right.png"); }
QTreeView::branch:has-children:open { image: url("@img/down.png"); }
QHeaderView { background-color: @panel; border: none; }
QHeaderView::section { background-color: @panel; color: @text2; border: none; border-right: 1px solid @border; border-bottom: 1px solid @border; padding: 6px 8px; }
QTableCornerButton::section { background-color: @panel; border: none; }

/* ---------- sliders, progress, status ---------- */
QSlider { min-height: 20px; }
QSlider::groove:horizontal { height: 4px; background: @border_strong; border-radius: 2px; }
QSlider::sub-page:horizontal { background: @primary; border-radius: 2px; }
QSlider::handle:horizontal { background: #FFFFFF; border: 3px solid @primary; width: 8px; height: 8px; margin: -5px 0px; border-radius: 7px; }
QSlider::handle:horizontal:hover { background: @primary; }
QSlider::sub-page:horizontal:disabled { background: @border_strong; }
QSlider::handle:horizontal:disabled { background: @disabled; border-color: @disabled; }
QProgressBar { border: none; border-radius: 4px; background-color: @border; text-align: center; color: @text; min-height: 16px; }
QProgressBar::chunk { background-color: @primary; border-radius: 4px; }
QStatusBar { background-color: @panel; border-top: 1px solid @border; color: @text2; }
QStatusBar::item { border: none; }
QStatusBar QLabel { color: @text3; padding: 0px 6px; }

/* ---------- scrolling ---------- */
QScrollArea { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 0px; border: none; }
QScrollBar::handle:vertical { background: @scroll; border-radius: 3px; min-height: 32px; margin: 2px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0px; border: none; }
QScrollBar::handle:horizontal { background: @scroll; border-radius: 3px; min-width: 32px; margin: 2px; }
QScrollBar::handle:hover { background: @text3; }
QScrollBar::add-line, QScrollBar::sub-line { background: none; border: none; width: 0px; height: 0px; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
"""


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------

def current_theme() -> str:
    return _ACTIVE


def token(name: str, theme: str | None = None) -> str:
    return TOKENS[theme or _ACTIVE][name]


def _hue_token(r: int, g: int, b: int) -> str | None:
    """Accent token for a saturated colour, None for neutrals (greys and the blue-greys of the old theme)."""
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    if s < 0.30:
        return None
    deg = h * 360.0
    if 195 <= deg <= 235 and s < 0.52:
        return None
    if deg < 14 or deg >= 330:
        return "red"
    if deg < 33:
        return "orange"
    if deg < 70:
        return "gold"
    if deg < 168:
        return "green"
    if deg < 200:
        return "cyan"
    if deg < 245:
        return "blue"
    return "violet"


@lru_cache(maxsize=2048)
def map_color(hex_color: str, role: str = "fg", theme: str | None = None) -> str:
    """Map a literal colour to the palette. ``role``: fg (text, icons), bg or border."""
    pal = TOKENS[theme or _ACTIVE]
    if hex_color in pal:
        return pal[hex_color]
    m = re.fullmatch(r"#([0-9A-Fa-f]{6})", hex_color)
    if not m:
        return hex_color
    n = int(m.group(1), 16)
    r, g, b = n >> 16, (n >> 8) & 255, n & 255
    lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    hue = _hue_token(r, g, b)
    if role == "bg":
        if hue is None or lum < 0.075:
            return pal["card"] if lum < 0.5 else pal["control"]
        return pal["soft"] if hue == "gold" else pal[f"{hue}_bg"]
    if role == "border":
        return pal["border"] if hue is None or lum < 0.22 else (pal["primary"] if hue == "gold" else pal[hue])
    if hue is not None and lum > 0.2:
        return pal[hue]
    if lum >= 0.82:
        return pal["text"]
    if lum >= 0.66:
        return pal["text2"]
    return pal["text3"] if lum >= 0.2 else pal["text"]


_DECL = re.compile(r"(?P<prop>[a-z-]+)\s*:\s*(?P<val>[^;{}]+)")
_HEX = re.compile(r"#[0-9A-Fa-f]{6}\b")


def themed_css(css: str, theme: str | None = None) -> str:
    """Translate legacy inline CSS to the palette. Pure black areas are image previews and stay black."""
    th = theme or _ACTIVE
    stage = re.search(r"background(?:-color)?\s*:\s*#0[0-8]0[0-8]0[0-9A-Ca-c]\b", css) is not None

    def decl(m: re.Match) -> str:
        prop, val = m.group("prop"), m.group("val")
        if prop == "font-size":
            px = re.fullmatch(r"\s*([\d.]+)px\s*", val)
            return "font-size: 11px" if px and float(px.group(1)) < 11.0 else m.group(0)
        if "#" not in val:
            return m.group(0)
        if stage and not prop.startswith("border"):
            return m.group(0)
        role = "bg" if prop.startswith("background") else ("border" if prop.startswith("border") else "fg")
        return f"{prop}: " + _HEX.sub(lambda h: map_color(h.group(0), role, th), val)

    out = _DECL.sub(decl, css)
    if stage and "{" not in css and not re.search(r"(?<![\w-])color\s*:", css):
        out = out.rstrip("; ") + "; color: #98A3B3;"          # captions on a black preview stay readable in both themes
    return re.sub(r"@([a-z_0-9]+)", lambda t: TOKENS[th].get(t.group(1), t.group(0)), out)


def set_qss(widget, css: str) -> None:
    """Themed ``setStyleSheet``: understands ``@token`` names and legacy hex colours."""
    widget.setProperty("_srcQss", css)
    widget.setStyleSheet(themed_css(css))


# ---------------------------------------------------------------------------
# Indicator images (QSS cannot draw arrows and check marks; no QtSvg in the Win7 build)
# ---------------------------------------------------------------------------

_GLYPHS: dict[str, list[list[tuple[float, float]]]] = {
    "check": [[(3.2, 8.4), (6.6, 11.6), (12.8, 4.6)]],
    "down": [[(3.5, 6.0), (8.0, 10.5), (12.5, 6.0)]],
    "up": [[(3.5, 10.0), (8.0, 5.5), (12.5, 10.0)]],
    "right": [[(6.0, 3.5), (10.5, 8.0), (6.0, 12.5)]],
    "close": [[(4.0, 4.0), (12.0, 12.0)], [(12.0, 4.0), (4.0, 12.0)]],
    "float": [[(6.0, 3.0), (13.0, 3.0), (13.0, 10.0), (6.0, 10.0), (6.0, 3.0)], [(6.0, 6.0), (3.0, 6.0), (3.0, 13.0), (10.0, 13.0), (10.0, 10.0)]],
}


@lru_cache(maxsize=4)
def _indicator_dir(theme: str) -> str:
    """Render indicator PNGs (1x and @2x) next to user data; empty string if the disk is read-only."""
    from sparta_studio.app_info import user_data_dir
    from sparta_studio.qt_compat import QtCore, QtGui

    pal = TOKENS[theme]
    jobs = {
        "check": ("check", pal["on_primary"], 2.2), "check_text": ("check", pal["accent_text"], 2.0),
        "down": ("down", pal["text3"], 1.8), "down_dark": ("down", pal["on_primary"], 1.8), "down_off": ("down", pal["border_strong"], 1.8),
        "up": ("up", pal["text3"], 1.8), "up_off": ("up", pal["border_strong"], 1.8),
        "right": ("right", pal["text3"], 1.8), "close": ("close", pal["text3"], 1.5), "float": ("float", pal["text3"], 1.3),
    }
    try:
        out = user_data_dir() / "ui_cache" / theme
        out.mkdir(parents=True, exist_ok=True)
        for name, (glyph, color, width) in jobs.items():
            for scale, suffix in ((1, ""), (2, "@2x")):
                img = QtGui.QImage(16 * scale, 16 * scale, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
                img.fill(QtCore.Qt.GlobalColor.transparent)
                p = QtGui.QPainter(img)
                p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
                p.scale(scale, scale)
                pen = QtGui.QPen(QtGui.QColor(color))
                pen.setWidthF(width)
                pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
                p.setPen(pen)
                for line in _GLYPHS[glyph]:
                    p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in line]))
                p.end()
                img.save(str(out / f"{name}{suffix}.png"), "PNG")
        return out.as_posix()
    except OSError:
        return ""


def get_stylesheet(theme: str = "dark") -> str:
    th = theme if theme in TOKENS else "dark"
    qss = _QSS.replace("@img", _indicator_dir(th))
    return re.sub(r"@([a-z_0-9]+)", lambda t: TOKENS[th].get(t.group(1), t.group(0)), qss)


def _palette(theme: str):
    from sparta_studio.qt_compat import QtGui

    pal, t = QtGui.QPalette(), TOKENS[theme]
    role, group = QtGui.QPalette.ColorRole, QtGui.QPalette.ColorGroup
    for r, name in (
        (role.Window, "bg"), (role.WindowText, "text"), (role.Base, "field"), (role.AlternateBase, "panel"),
        (role.Text, "text"), (role.Button, "control"), (role.ButtonText, "text"), (role.ToolTipBase, "tooltip"),
        (role.ToolTipText, "text"), (role.Highlight, "primary"), (role.HighlightedText, "on_primary"),
        (role.Link, "accent_text"), (role.PlaceholderText, "text3"),
        (role.Light, "control_hover"), (role.Mid, "border"), (role.Dark, "border"), (role.Shadow, "bg"),
    ):
        pal.setColor(r, QtGui.QColor(t[name]))
    for r in (role.WindowText, role.Text, role.ButtonText):
        pal.setColor(group.Disabled, r, QtGui.QColor(t["disabled"]))
    return pal


def sync_title_bar(win, repaint: bool = False) -> None:
    """Windows draws the title bar itself: ask it for the colour of the current theme (Windows 10 1809+)."""
    if sys.platform != "win32" or win is None:
        return
    try:
        import ctypes

        hwnd = ctypes.c_void_p(int(win.winId()))
        dwm, user32 = ctypes.windll.dwmapi, ctypes.windll.user32
        dark, now = ctypes.c_int(0 if _ACTIVE == "light" else 1), ctypes.c_int(0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE is 20, builds before 2004 use 19. Older Windows refuses both, nothing changes
        for attr in (20, 19):
            known = dwm.DwmGetWindowAttribute(hwnd, attr, ctypes.byref(now), 4) == 0
            if known and now.value == dark.value:
                if repaint:
                    break
                return
            if dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark), 4) == 0:
                break
        else:
            return
        if user32.IsWindowVisible(hwnd):
            # An open window shows the new colour only after its activation state changes
            active = int(user32.GetActiveWindow() or 0) == int(win.winId())
            for state in (not active, active):
                user32.SendMessageW(hwnd, 0x0086, ctypes.c_size_t(int(state)), ctypes.c_ssize_t(0))  # WM_NCACTIVATE
    except Exception:
        pass


def _sync_title_bars(app) -> None:
    if sys.platform != "win32":
        return
    if not app.property("titleBarHook"):
        app.setProperty("titleBarHook", True)
        app.focusWindowChanged.connect(lambda win: sync_title_bar(win))  # message boxes and other windows without our base class
    for w in app.topLevelWidgets():
        if w.isVisible() and w.isWindow():
            sync_title_bar(w, repaint=True)


def apply_theme(app, theme: str) -> None:
    """Switch the whole application, including already created widgets, to ``theme``."""
    global _ACTIVE
    _ACTIVE = theme if theme in TOKENS else "dark"
    map_color.cache_clear()          # cached answers belong to the previous theme
    if app.style().objectName().lower() != "fusion":
        app.setStyle("Fusion")
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):      # Qt 6.8+ colours native frames by itself and would undo our choice
        from sparta_studio.qt_compat import QtCore

        scheme = QtCore.Qt.ColorScheme
        hints.setColorScheme(scheme.Light if _ACTIVE == "light" else scheme.Dark)
    app.setPalette(_palette(_ACTIVE))
    app.setStyleSheet("")           # replacing one sheet with another is five times slower than setting it afresh
    app.setStyleSheet(get_stylesheet(_ACTIVE))

    from sparta_studio.ui.icons import retint_icon

    for w in app.allWidgets():
        src = w.property("_srcQss")
        if src:
            w.setStyleSheet(themed_css(str(src)))
        if hasattr(w, "icon") and hasattr(w, "setIcon"):
            fresh = retint_icon(w.icon())
            if fresh is not None:
                w.setIcon(fresh)
        for a in w.actions():
            fresh = retint_icon(a.icon())
            if fresh is not None:
                a.setIcon(fresh)
        hook = getattr(w, "on_theme_changed", None)
        if callable(hook):
            hook()
    _sync_title_bars(app)
