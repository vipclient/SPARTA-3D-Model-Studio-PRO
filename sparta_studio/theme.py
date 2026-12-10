"""SPARTA Obsidian + Warm Gold Professional Studio Theme (Dark & Clean Light QSS)."""

from __future__ import annotations

SPARTA_DARK_QSS = """
/* ==================== BASE & TYPOGRAPHY ==================== */
QMainWindow, QDialog, QWidget {
    background-color: #0B0E14;
    color: #E7EDF7;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 9.2pt;
}
QMainWindow::separator {
    background-color: #182030;
    width: 2px;
    height: 2px;
}
QMainWindow::separator:hover {
    background-color: #D89E30;
}
QToolTip {
    background-color: #161E2D;
    color: #F2F6FC;
    border: 1px solid #354764;
    border-radius: 6px;
    padding: 5px 8px;
    font-size: 8.8pt;
}

/* ==================== MENU BAR & POPUP MENUS ==================== */
QMenuBar {
    background-color: #0F131C;
    border-bottom: 1px solid #1C2434;
    padding: 2px 8px;
    spacing: 2px;
    color: #B4C2D8;
}
QMenuBar::item {
    padding: 4px 10px;
    border-radius: 5px;
    background: transparent;
}
QMenuBar::item:selected {
    background-color: #1B2435;
    color: #F4C451;
}
QMenu {
    background-color: #131926;
    border: 1px solid #2A374E;
    border-radius: 8px;
    padding: 5px;
}
QMenu::item {
    padding: 6px 24px 6px 12px;
    border-radius: 5px;
    color: #E0E8F5;
}
QMenu::item:selected {
    background-color: #26334A;
    color: #F6CA5E;
}
QMenu::separator {
    height: 1px;
    background: #222D40;
    margin: 4px 8px;
}

/* ==================== STUDIO HEADER TOOLBAR ==================== */
QToolBar {
    background-color: #101520;
    border: none;
    border-bottom: 1px solid #1E2738;
    spacing: 2px;
    padding: 3px 7px;
}
QToolBar::separator {
    background-color: #222E42;
    width: 1px;
    margin: 5px 4px;
}
QToolButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px 6px;
    color: #D2DDEE;
    font-size: 8.5pt;
    font-weight: 600;
}
QToolBar#MainToolBar QToolButton {
    padding: 3px 5px;
    font-size: 8.2pt;
}
QToolButton:hover {
    background-color: #1A2334;
    border-color: #2E3D57;
    color: #FFFFFF;
}
QToolButton:pressed, QToolButton:checked {
    background-color: #232D42;
    border-color: #E0A632;
    color: #F8CD62;
}
QToolButton[pill="primary"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #A82026, stop:1 #D69628);
    border: 1px solid #EAB84A;
    color: #FFFFFF;
    padding: 4px 9px;
}
QToolButton[pill="primary"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #C0272E, stop:1 #E6A939);
}
QToolButton[pill="cyan"] {
    background-color: #122D3D;
    border: 1px solid #2A7A99;
    color: #AEEFFF;
}
QToolButton[pill="cyan"]:hover {
    background-color: #173D52;
    border-color: #3ECDF2;
    color: #FFFFFF;
}
QToolButton[pill="ghost"] {
    background-color: #151C2A;
    border: 1px solid #263348;
    color: #B9C8DF;
}
QToolButton[pill="ghost"]:hover {
    background-color: #1E283C;
    border-color: #D8A035;
    color: #F7CA5E;
}

/* ==================== DOCKS & STUDIO CARDS ==================== */
QDockWidget {
    titlebar-close-icon: none;
    color: #93A5C0;
    font-weight: 700;
    font-size: 8.6pt;
}
QDockWidget::title {
    background-color: #101520;
    border-bottom: 1px solid #1C2536;
    padding: 6px 10px;
    text-align: left;
}
QFrame[panel="card"] {
    background-color: #121824;
    border: 1px solid #1E293B;
    border-radius: 10px;
}
QFrame[panel="metric"] {
    background-color: #0E131D;
    border: 1px solid #1B2536;
    border-radius: 7px;
}
QFrame[panel="strip"] {
    background-color: #0F141F;
    border-bottom: 1px solid #1B2435;
}
QFrame[panel="camstrip"] {
    background-color: #0F141F;
    border-top: 1px solid #1B2435;
}
QFrame[panel="hero"] {
    background: qradialgradient(cx:0.5, cy:0.35, radius:0.85, fx:0.5, fy:0.25, stop:0 #161F30, stop:0.6 #0F141F, stop:1 #0A0D13);
    border: none;
}
QFrame[panel="dropzone"] {
    background-color: #121926;
    border: 1.5px dashed #324666;
    border-radius: 14px;
}

/* ==================== CLEAN FLAT STUDIO TABS ==================== */
QTabWidget::pane {
    border: none;
    border-top: 1px solid #1E2738;
    background-color: #0F141E;
}
QTabBar {
    background-color: #0D121B;
}
QTabBar::tab {
    background-color: transparent;
    color: #8898B3;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 7px 9px;
    margin: 0px 1px;
    font-size: 8.8pt;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #151D2C;
    color: #F5C654;
    border-bottom: 2px solid #E8AE38;
}
QTabBar::tab:hover:!selected {
    color: #E2EAF7;
    background-color: #131A26;
}
QTabBar::scroller {
    width: 18px;
}

/* ==================== BUTTONS ==================== */
QPushButton {
    background-color: #182030;
    color: #E2EAF6;
    border: 1px solid #28344A;
    border-radius: 7px;
    padding: 5px 10px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #212C42;
    border-color: #3E5273;
    color: #FFFFFF;
}
QPushButton:pressed {
    background-color: #141B29;
}
QPushButton:checked {
    background-color: #272115;
    border-color: #EBB643;
    color: #FBE096;
}
QPushButton:disabled {
    color: #536076;
    background-color: #12161F;
    border-color: #1C2330;
}
QPushButton[accent="sparta"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #AF2026, stop:1 #D89828);
    border: 1px solid #EEBE52;
    color: #FFFFFF;
}
QPushButton[accent="sparta"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #C7262D, stop:1 #E8AA37);
}
QPushButton[accent="cyan"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0E4259, stop:1 #166F91);
    border: 1px solid #3CCEF2;
    color: #EAFBFF;
}
QPushButton[accent="cyan"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #135573, stop:1 #1D87B0);
}
QPushButton[accent="team_t"] {
    background-color: #46171B;
    border: 1px solid #D63A3E;
    color: #FFD9DB;
}
QPushButton[accent="team_t"]:hover {
    background-color: #611F24;
}
QPushButton[accent="team_ct"] {
    background-color: #16294B;
    border: 1px solid #3B82F6;
    color: #D8E8FF;
}
QPushButton[accent="team_ct"]:hover {
    background-color: #1E3A6B;
}
QPushButton[accent="ok"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #144029, stop:1 #1A5C3B);
    border: 1px solid #32CC72;
    color: #E2FDEE;
}
QPushButton[accent="ok"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1A5436, stop:1 #22754B);
    border-color: #54E690;
}
QPushButton[accent="ghost"] {
    background-color: transparent;
    border: 1px solid transparent;
    color: #B4C3DA;
    padding: 4px 8px;
    font-weight: 600;
}
QPushButton[accent="ghost"]:hover {
    background-color: #1B2435;
    border-color: #2B3952;
    color: #F4F8FF;
}
QPushButton[accent="ghost"]:checked {
    background-color: #1E2C42;
    border-color: #3CCEF2;
    color: #9EEBFF;
}

/* ==================== GROUP BOXES (REFINED STUDIO CARDS) ==================== */
QGroupBox {
    border: 1px solid #1E2839;
    border-radius: 9px;
    margin-top: 13px;
    padding: 12px 7px 7px 7px;
    background-color: #121824;
    font-weight: 700;
    font-size: 8.7pt;
    color: #E6B54C;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    background-color: #121824;
    border-radius: 4px;
}

/* ==================== INPUTS, COMBOS, SPINBOXES ==================== */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextEdit, QPlainTextEdit {
    background-color: #0D121B;
    color: #E7EEF8;
    border: 1px solid #263246;
    border-radius: 6px;
    padding: 4px 8px;
    selection-background-color: #9C242B;
}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {
    border-color: #384966;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {
    border-color: #E4AB36;
}
QComboBox QAbstractItemView {
    background-color: #131A27;
    color: #E7EEF8;
    border: 1px solid #2C3A52;
    selection-background-color: #273752;
    selection-color: #F6C85A;
    outline: none;
}

/* ==================== MODERN DARK CHECKBOXES & RADIOS ==================== */
QCheckBox {
    spacing: 6px;
    color: #C7D4E8;
    font-size: 8.9pt;
}
QCheckBox:hover {
    color: #F2F7FF;
}
QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid #354663;
    background-color: #121926;
}
QCheckBox::indicator:hover {
    border-color: #E4AB36;
    background-color: #182234;
}
QCheckBox::indicator:checked {
    background-color: #E5AE3B;
    border: 2px solid #FFF0C2;
}
QCheckBox::indicator:disabled {
    background-color: #10141C;
    border-color: #212A3A;
}

/* ==================== LISTS, TREES, TABLES ==================== */
QTreeWidget, QListWidget, QTableWidget {
    background-color: #0D121B;
    alternate-background-color: #111723;
    border: 1px solid #1E2839;
    border-radius: 7px;
    gridline-color: #1B2332;
    outline: none;
    padding: 2px;
}
QListWidget::item, QTreeWidget::item {
    padding: 4px 6px;
    border-radius: 5px;
}
QListWidget::item:hover, QTreeWidget::item:hover {
    background-color: #172030;
}
QListWidget::item:selected, QTreeWidget::item:selected, QTableWidget::item:selected {
    background-color: #25334C;
    color: #F8D171;
    border: none;
}
QHeaderView::section {
    background-color: #141B28;
    color: #B8C6DC;
    border: none;
    border-right: 1px solid #212B3D;
    border-bottom: 1px solid #212B3D;
    padding: 5px 7px;
    font-weight: 600;
}

/* ==================== SLIDERS & PROGRESS ==================== */
QSlider::groove:horizontal {
    height: 5px;
    background: #1F293B;
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #C5332E, stop:1 #E8B13E);
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #F6C85A;
    border: 2px solid #0E131D;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QSlider::handle:horizontal:hover {
    background: #FFE08A;
}
QProgressBar {
    border: 1px solid #243045;
    border-radius: 6px;
    background-color: #0D121B;
    text-align: center;
    color: #F5D177;
    font-weight: 700;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #AF2026, stop:1 #E8AE38);
    border-radius: 5px;
}

/* ==================== STATUS BAR & SCROLLBARS ==================== */
QStatusBar {
    background-color: #0D1119;
    border-top: 1px solid #1C2536;
    color: #93A5C0;
    font-size: 8.6pt;
}
QStatusBar::item {
    border: none;
}
QScrollArea {
    background-color: transparent;
    border: none;
}
QScrollBar:vertical {
    background: transparent;
    width: 7px;
    margin: 2px 1px;
}
QScrollBar::handle:vertical {
    background: #27344A;
    border-radius: 3px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: #C99632;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 7px;
    margin: 1px 2px;
}
QScrollBar::handle:horizontal {
    background: #27344A;
    border-radius: 3px;
    min-width: 28px;
}
QScrollBar::handle:horizontal:hover {
    background: #C99632;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
    width: 0px;
}
"""

SPARTA_LIGHT_QSS = """
QMainWindow, QDialog, QWidget {
    background-color: #F4F6FA;
    color: #1A2230;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 9.2pt;
}
QMenuBar, QToolBar, QStatusBar {
    background-color: #EAEFF6;
    border-color: #D2DBE8;
}
QToolBar {
    border: none;
    border-bottom: 1px solid #D2DBE8;
    spacing: 3px;
    padding: 4px 8px;
}
QToolButton {
    background-color: transparent;
    color: #1E2838;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 5px 8px;
    font-size: 8.7pt;
    font-weight: 600;
}
QToolButton:hover {
    background-color: #FFFFFF;
    border-color: #C7D3E3;
}
QToolButton[pill="primary"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #B52026, stop:1 #CF8D1E);
    border: 1px solid #A41E23;
    color: #FFFFFF;
}
QPushButton {
    background-color: #FFFFFF;
    color: #1A2230;
    border: 1px solid #C8D3E1;
    border-radius: 7px;
    padding: 5px 10px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #FFF9EE;
    border-color: #C88F24;
}
QPushButton[accent="sparta"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #B52026, stop:1 #CF8D1E);
    border: 1px solid #9E1B20;
    color: #FFFFFF;
}
QPushButton[accent="cyan"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0F5C7A, stop:1 #1682AB);
    border: 1px solid #0E4D66;
    color: #FFFFFF;
}
QPushButton[accent="ok"] {
    background-color: #197A4A;
    border: 1px solid #14633B;
    color: #FFFFFF;
}
QPushButton[accent="team_t"] {
    background-color: #FEE8E8;
    border: 1px solid #D93030;
    color: #8C1518;
}
QPushButton[accent="team_ct"] {
    background-color: #E6F0FF;
    border: 1px solid #2563EB;
    color: #143B8C;
}
QPushButton[accent="ghost"] {
    background-color: transparent;
    border: 1px solid transparent;
    color: #36455E;
}
QPushButton[accent="ghost"]:hover {
    background-color: #E3EBF5;
}
QFrame[panel="card"], QFrame[panel="dropzone"] {
    background-color: #FFFFFF;
    border: 1px solid #D3DCE8;
    border-radius: 10px;
}
QFrame[panel="metric"] {
    background-color: #F7F9FC;
    border: 1px solid #DCE3EE;
    border-radius: 7px;
}
QFrame[panel="strip"], QFrame[panel="camstrip"] {
    background-color: #EDF1F7;
    border-color: #D2DBE8;
}
QGroupBox {
    border: 1px solid #D0D9E5;
    border-radius: 9px;
    margin-top: 13px;
    padding: 12px 7px 7px 7px;
    background-color: #FFFFFF;
    font-weight: 700;
    color: #9A1E24;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    background-color: #FFFFFF;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextEdit, QPlainTextEdit, QTreeWidget, QListWidget, QTableWidget {
    background-color: #FFFFFF;
    color: #1A2230;
    border: 1px solid #C5D0DF;
    border-radius: 6px;
}
QTabBar::tab {
    background-color: transparent;
    color: #53647D;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 7px 9px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #FFFFFF;
    color: #A81C22;
    border-bottom: 2px solid #C88F24;
}
"""


def get_stylesheet(theme: str = "dark") -> str:
    return SPARTA_LIGHT_QSS if theme == "light" else SPARTA_DARK_QSS
