"""Home screen shown until a model is opened: start actions, recent files and all tools."""

from __future__ import annotations

from pathlib import Path

from sparta_studio.i18n import get_language
from sparta_studio.qt_compat import QtCore, QtWidgets
from sparta_studio.ui.catalog import CATEGORIES
from sparta_studio.ui.icons import get_icon, make_brand_badge_pixmap, tint_for_primary
from sparta_studio.ui.kit import ToolGrid

Qt = QtCore.Qt
Signal = QtCore.Signal

_FILE_ICON = {".mdl": "cube", ".s3dproj": "layers", ".spr": "sprites", ".bsp": "maps", ".wad": "pack", ".wav": "sound", ".mp3": "sound"}


class HomePage(QtWidgets.QScrollArea):
    openRequested = Signal()
    sampleRequested = Signal(str)
    fileChosen = Signal(str)
    commandChosen = Signal(str)
    languageChanged = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Home")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QtWidgets.QWidget()
        body.setObjectName("HomeBody")
        outer = QtWidgets.QHBoxLayout(body)
        outer.setContentsMargins(28, 26, 28, 28)
        column = QtWidgets.QWidget()
        column.setMaximumWidth(1180)
        outer.addStretch(1)
        outer.addWidget(column, 100)
        outer.addStretch(1)
        self.setWidget(body)

        lay = QtWidgets.QVBoxLayout(column)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(18)
        lay.addLayout(self._build_header())

        start = QtWidgets.QHBoxLayout()
        start.setSpacing(12)
        start.addWidget(self._build_drop_card(), 3)
        start.addWidget(self._build_recent_card(), 2)
        lay.addLayout(start)

        lay.addLayout(self._build_filter_row())
        self.grid = ToolGrid(max_columns=4)
        self.grid.chosen.connect(self.commandChosen)
        lay.addWidget(self.grid, 1)

    def _build_header(self) -> QtWidgets.QLayout:
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(14)
        badge = QtWidgets.QLabel()
        badge.setPixmap(make_brand_badge_pixmap(44))
        row.addWidget(badge)
        col = QtWidgets.QVBoxLayout()
        col.setSpacing(0)
        title = QtWidgets.QLabel("SPARTA 3D Model Studio PRO")
        title.setProperty("role", "h1")
        sub = QtWidgets.QLabel("Модели, текстуры, спрайты, карты и звуки для Counter-Strike 1.6")
        sub.setProperty("role", "muted")
        col.addWidget(title)
        col.addWidget(sub)
        row.addLayout(col, 1)

        # Convenient 1-click RU | EN language switcher right on the start screen
        self._lang_buttons: dict[str, QtWidgets.QToolButton] = {}
        lang_row = QtWidgets.QHBoxLayout()
        lang_row.setContentsMargins(0, 0, 0, 0)
        lang_row.setSpacing(0)
        for code, label, seg in (("ru", "RU", "first"), ("en", "EN", "last")):
            b = QtWidgets.QToolButton()
            b.setText(label)
            b.setProperty("_i18n_skip", True)
            b.setCheckable(True)
            b.setProperty("pill", "segment")
            b.setProperty("seg", seg)
            b.setMinimumHeight(30)
            b.setMinimumWidth(42)
            b.setToolTip("Сменить язык интерфейса: Русский / English (Ctrl+Shift+L)")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, c=code: self.languageChanged.emit(c))
            self._lang_buttons[code] = b
            lang_row.addWidget(b)
        self.sync_language(get_language())
        row.addLayout(lang_row)
        return row

    def sync_language(self, lang: str) -> None:
        active = "en" if str(lang).lower().startswith("en") else "ru"
        for code, btn in self._lang_buttons.items():
            btn.setChecked(code == active)

    def _build_drop_card(self) -> QtWidgets.QWidget:
        self.drop = QtWidgets.QFrame()
        self.drop.setProperty("panel", "dropzone")
        lay = QtWidgets.QVBoxLayout(self.drop)
        lay.setContentsMargins(22, 20, 22, 20)
        lay.setSpacing(6)
        lay.addStretch(1)
        title = QtWidgets.QLabel("Перетащите файл в окно")
        title.setProperty("role", "h2")
        formats = QtWidgets.QLabel("Модели .mdl, .glb, .fbx, .obj · спрайты .spr · карты .bsp · звуки .mp3, .wav · архивы .wad")
        formats.setProperty("role", "muted")
        formats.setWordWrap(True)
        lay.addWidget(title)
        lay.addWidget(formats)
        lay.addSpacing(10)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        open_btn = QtWidgets.QPushButton("Открыть файл")
        open_btn.setProperty("accent", "sparta")
        open_btn.setIcon(tint_for_primary(get_icon("open", size=16)))
        open_btn.setToolTip("Ctrl+O")
        open_btn.clicked.connect(self.openRequested)
        row.addWidget(open_btn)
        for kind, text, icon in (("player", "Пример: игрок", "user"), ("weapon", "Пример: оружие", "weapon")):
            b = QtWidgets.QPushButton(text)
            b.setIcon(get_icon(icon, size=16))
            b.setToolTip("Открыть стандартную модель из установленной CS 1.6")
            b.clicked.connect(lambda _=False, k=kind: self.sampleRequested.emit(k))
            row.addWidget(b)
        for i in range(row.count()):
            w = row.itemAt(i).widget()
            w.setMinimumHeight(36)
            w.setCursor(Qt.CursorShape.PointingHandCursor)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)
        return self.drop

    def _build_recent_card(self) -> QtWidgets.QWidget:
        card = QtWidgets.QFrame()
        card.setProperty("panel", "card")
        lay = QtWidgets.QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)
        title = QtWidgets.QLabel("Недавние файлы")
        title.setProperty("role", "section")
        lay.addWidget(title)
        self._recent_box = QtWidgets.QVBoxLayout()
        self._recent_box.setSpacing(1)
        lay.addLayout(self._recent_box)
        lay.addStretch(1)
        return card

    def _build_filter_row(self) -> QtWidgets.QLayout:
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(6)
        self._chips = QtWidgets.QButtonGroup(self)
        for cid, text in [("", "Все"), *((c, t) for c, t, _ in CATEGORIES)]:
            chip = QtWidgets.QToolButton()
            chip.setText(text)
            chip.setCheckable(True)
            chip.setProperty("pill", "chip")
            chip.setProperty("cat", cid)
            chip.setChecked(not cid)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            self._chips.addButton(chip)
            row.addWidget(chip)
        self._chips.buttonClicked.connect(self._refilter)
        row.addStretch(1)
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Найти инструмент")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(get_icon("search", "text3", 16), QtWidgets.QLineEdit.ActionPosition.LeadingPosition)
        self.search.setMinimumWidth(170)
        self.search.setMaximumWidth(280)
        self.search.setMinimumHeight(32)
        self.search.textChanged.connect(self._refilter)
        self.search.returnPressed.connect(self._open_first)
        row.addWidget(self.search, 1)
        return row

    def _refilter(self, *_args) -> None:
        self.grid.set_filter(self.search.text(), str(self._chips.checkedButton().property("cat") or ""))

    def _open_first(self) -> None:
        key = self.grid.first_visible()
        if self.search.text().strip() and key:
            self.commandChosen.emit(key)

    def set_recent(self, paths: list[str]) -> None:
        while self._recent_box.count():
            w = self._recent_box.takeAt(0).widget()
            if w is not None:
                w.hide()  # deletion is deferred: a visible old row would be painted over the new list
                w.deleteLater()
        for raw in paths[:4]:
            p = Path(raw)
            b = QtWidgets.QPushButton()
            b.setProperty("accent", "ghost")
            b.setStyleSheet("text-align: left; padding: 5px 6px;")
            b.setIcon(get_icon(_FILE_ICON.get(p.suffix.lower(), "file"), size=16))
            b.setText(b.fontMetrics().elidedText(p.name, Qt.TextElideMode.ElideMiddle, 300))
            b.setToolTip(str(p))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _=False, s=raw: self.fileChosen.emit(s))
            self._recent_box.addWidget(b)
        if not paths:
            empty = QtWidgets.QLabel("Здесь появятся файлы, с которыми вы работали.")
            empty.setProperty("role", "muted")
            empty.setWordWrap(True)
            self._recent_box.addWidget(empty)

    def set_drop_active(self, on: bool) -> None:
        self.drop.setProperty("hot", "true" if on else "false")
        self.drop.style().unpolish(self.drop)
        self.drop.style().polish(self.drop)
