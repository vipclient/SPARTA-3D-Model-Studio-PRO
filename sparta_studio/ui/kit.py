"""Reusable studio widgets: dialog base class, tool cards, navigation rail, command palette, empty states."""

from __future__ import annotations

import re

from sparta_studio.i18n import apply_language_to_widget, translate_text
from sparta_studio.qt_compat import QtCore, QtGui, QtWidgets
from sparta_studio.theme import map_color, sync_title_bar, token
from sparta_studio.ui.catalog import (
    CATEGORIES,
    CATEGORY_ACCENT,
    CATEGORY_TITLE,
    COMMANDS,
    Command,
    category_title,
    command_desc,
    command_title,
    commands_in,
    matches,
)
from sparta_studio.ui.icons import get_icon, make_swatch_icon, tint_for_primary

Qt = QtCore.Qt
Signal = QtCore.Signal

# ---------------------------------------------------------------------------
# Leading emoji -> vector icon
# ---------------------------------------------------------------------------

_EMOJI_ICON = {
    "💾": "save", "📂": "open", "📁": "open", "🎯": "target", "✨": "simple", "📦": "pack", "🔫": "weapon", "📋": "copy",
    "🎨": "palette", "🚀": "bolt", "🔍": "search", "🧹": "eraser", "🖼": "image", "➕": "plus", "🗑": "trash", "🗺": "maps",
    "⏸": "pause", "▶": "play", "⏹": "stop", "👕": "shirt", "🔄": "refresh", "🔥": "spark", "👁": "eye", "🔌": "plugin",
    "⚡": "bolt", "📄": "file", "🌐": "globe", "📸": "camera", "🎥": "camera", "🎞": "film", "📐": "ruler", "🎬": "film",
    "🎭": "mask", "🧬": "merge", "🤖": "command", "☢": "cube", "★": "star", "☆": "star", "✂": "scissors", "📤": "export",
    "📥": "import", "👤": "user", "🛡": "auditor", "🏷": "tag", "❄": "snow", "✏": "brush", "🖌": "brush", "🌊": "aura",
    "🦴": "bones", "🩺": "doctor", "🔬": "search", "🌌": "sky", "🔊": "sound", "🎵": "sound", "📊": "chart", "🎩": "star",
    "⚙": "sliders", "🎛": "sliders", "🚫": "close", "✖": "close", "✕": "close", "❌": "close", "🌙": "moon", "🔒": "lock",
    "🧱": "layers", "🛑": "stop", "🔪": "weapon", "🏠": "home", "💎": "poly", "💪": "user", "📍": "pin", "📌": "pin", "📝": "file",
    "🔧": "sliders", "🧩": "plugin", "✅": "check", "✔": "check", "✓": "check", "👑": "star", "🎒": "pack", "🪄": "simple",
    "🎖": "star", "🏅": "star", "📢": "bell", "🗿": "cube", "🧽": "eraser", "↩": "undo", "↶": "undo", "↷": "redo", "↺": "refresh",
    "🖱": "target", "🪞": "copy", "🌧": "snow", "🔤": "text", "💧": "aura", "🌅": "sun", "🌇": "sun", "🌠": "sky", "🌃": "moon",
    "🏜": "sun", "🧟": "mask", "⚠": "warning", "🔗": "link", "🎲": "refresh", "🔴": "stop", "🟡": "warning", "🌈": "palette", "🖤": "cube",
}
_LEAD = re.compile(
    "^\\s*(\\d+\\.\\s*)?((?:[\U0001F000-\U0001FAFF\u2190-\u21FF\u2300-\u23FF\u25A0-\u27BF\u2B00-\u2BFF][\uFE0E\uFE0F\u200D]*\\s*)+)(?=\\S)"
)
_KEEP = "←↑→↓↔↕▸▾▴◂•"          # arrows that carry meaning in the caption itself


def split_emoji(text: str) -> tuple[str | None, str]:
    """``"💾 Сохранить"`` -> ``("save", "Сохранить")``. Captions made only of a symbol are left alone."""
    m = _LEAD.match(text)
    if not m or m.group(2)[0] in _KEEP:
        if text.startswith("+ ") and len(text) > 3:
            return "plus", text[2:]
        return None, text
    name = next((_EMOJI_ICON[ch] for ch in m.group(2) if ch in _EMOJI_ICON), None)
    return name, (m.group(1) or "") + text[m.end():].lstrip("+ ")


def set_button_text(button, text: str) -> None:
    """``setText`` that turns a leading emoji into the matching vector icon."""
    name, clean = split_emoji(text)
    button.setText(clean)
    if name:
        button.setIcon(get_icon(name, size=16))
        if str(button.property("accent") or "") in ("sparta", "ok"):
            button.setIcon(tint_for_primary(button.icon()))


class ColorButton(QtWidgets.QPushButton):
    """Colour picker button: shows a sample of the ``#RRGGBB`` written in its caption."""

    _HEX = re.compile(r"#[0-9A-Fa-f]{6}")

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setText(text)

    def setText(self, text: str) -> None:
        super().setText(text)
        m = self._HEX.search(text)
        if m:
            self.setIconSize(QtCore.QSize(20, 16))
            self.setIcon(make_swatch_icon(m.group(0)))


class PresetBar(QtWidgets.QWidget):
    """Joined row of presets where the chosen one stays lit. ``items`` holds (key, caption, icon, hint)."""

    picked = Signal(str)

    def __init__(self, items, parent=None) -> None:
        super().__init__(parent)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self._group = QtWidgets.QButtonGroup(self)
        self._buttons: dict[str, QtWidgets.QPushButton] = {}
        for i, (key, caption, icon, hint) in enumerate(items):
            b = QtWidgets.QPushButton(caption)
            if icon:
                b.setIcon(get_icon(icon, size=16))
            b.setToolTip(hint)
            b.setCheckable(True)
            b.setProperty("pill", "segment")
            b.setProperty("seg", "first" if i == 0 else ("last" if i == len(items) - 1 else "mid"))
            b.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
            b.setMinimumHeight(34)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _checked=False, k=key: self.picked.emit(k))
            self._group.addButton(b)
            self._buttons[key] = b
            row.addWidget(b)

    def select(self, key: str) -> None:
        if key in self._buttons:
            self._buttons[key].setChecked(True)


def menu_button(text: str, icon: str, items, tip: str = "", accent: str = "") -> QtWidgets.QPushButton:
    """Button with a drop-down list. ``items`` holds (caption, icon, slot, hint), None is a separator."""
    b = QtWidgets.QPushButton(text)
    b.setProperty("menu", True)
    b.setIcon(get_icon(icon, size=16))
    b.setToolTip(tip)
    if accent:
        b.setProperty("accent", accent)
    menu = QtWidgets.QMenu(b)
    menu.setToolTipsVisible(True)
    for item in items:
        if item is None:
            menu.addSeparator()
            continue
        caption, name, slot, hint = item
        act = menu.addAction(get_icon(name, size=16), caption)
        act.setToolTip(hint)
        act.triggered.connect(lambda _checked=False, s=slot: s())
    b.setMenu(menu)
    return b


_SOFT_TEXT = re.compile(r"!+(?=\s|$|<)")


def _final_actions(root, buttons) -> dict:
    """One main button per dialog page: maps every highlighted button to True (stays gold) or False (steps back).

    ``ok`` marks the result of a page, ``sparta`` an important step. A result button outside the tabs wins over the
    ones inside them; among equals the last one wins, because dialogs end with their result.
    """
    pages = [tabs.widget(i) for tabs in root.findChildren(QtWidgets.QTabWidget) for i in range(tabs.count())]
    marked = [(b, str(b.property("accent") or "")) for b in buttons]
    # Nested tabs follow the outer ones in the list, so the innermost page is the last match
    marked = [(b, next((p for p in reversed(pages) if p.isAncestorOf(b)), None), a) for b, a in marked if a in ("sparta", "ok")]
    winner: dict = {}
    for b, pg, accent in marked:
        if accent == "ok" or winner.get(pg, (None, ""))[1] != "ok":
            winner[pg] = (b, accent)
    root_ok = winner.get(None, (None, ""))[1] == "ok"
    has_pages = any(pg is not None for pg in winner)
    res = {}
    for b, pg, accent in marked:
        keep = winner[pg][0] is b
        if pg is not None and root_ok or pg is None and has_pages and accent != "ok":
            keep = False
        res[b] = keep
    return res


_BANG = re.compile(r"!+(?=\)|$)")


def polish(root) -> None:
    """Bring a finished widget tree to the studio standard: vector icons, one main action, quiet captions."""
    buttons = root.findChildren(QtWidgets.QAbstractButton)
    final = _final_actions(root, buttons)
    for b in buttons:
        if isinstance(b, QtWidgets.QToolButton) and b.property("pill"):
            continue
        name, clean = split_emoji(b.text())
        clean = _BANG.sub("", clean)
        if clean != b.text():
            b.setText(clean)
            if name and b.icon().isNull() and not isinstance(b, (QtWidgets.QCheckBox, QtWidgets.QRadioButton)):
                b.setIcon(get_icon(name, size=16))
        if final.get(b) is False:
            b.setProperty("accent", "soft")
            b.style().unpolish(b)
            b.style().polish(b)
        elif b in final:
            b.setIcon(tint_for_primary(b.icon()))
        if isinstance(b, QtWidgets.QPushButton):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setAutoDefault(False)
    for g in root.findChildren(QtWidgets.QGroupBox):
        g.setTitle(_BANG.sub("", split_emoji(g.title())[1]))
    for lb in root.findChildren(QtWidgets.QLabel):
        t = lb.text()
        if t and not t.lstrip().startswith("<"):
            lb.setText(_SOFT_TEXT.sub(".", split_emoji(t)[1]) if lb.wordWrap() else split_emoji(t)[1])
        elif t:
            lb.setText(re.sub(r"^(\s*(?:<[^>]+>\s*)+)(.*)$", lambda m: m.group(1) + split_emoji(m.group(2))[1], t, flags=re.S))
    for spin in root.findChildren(QtWidgets.QAbstractSpinBox):
        # QSS padding does not reach the inner editor of a spin box
        spin.findChild(QtWidgets.QLineEdit).setTextMargins(6, 0, 0, 0)
    for tabs in root.findChildren(QtWidgets.QTabWidget):
        for i in range(tabs.count()):
            name, clean = split_emoji(tabs.tabText(i))
            if clean != tabs.tabText(i):
                tabs.setTabText(i, clean)
                if name:
                    tabs.setTabIcon(i, get_icon(name, size=16))
    for cb in root.findChildren(QtWidgets.QComboBox):
        if cb.isEditable():
            continue
        for i in range(cb.count()):
            clean = _BANG.sub("", split_emoji(cb.itemText(i))[1])
            if clean != cb.itemText(i):
                cb.setItemText(i, clean)
        # Long captions must not widen a narrow panel; the full text is in the popup and the tooltip
        cb.view().setTextElideMode(Qt.TextElideMode.ElideNone)


class IconTextDelegate(QtWidgets.QStyledItemDelegate):
    """Draws a leading status symbol of a table or list item as a vector icon. The item text stays as it is."""

    _COLORS = {"check": "green", "warning": "orange", "close": "red", "stop": "red"}

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        if brush is not None and not self.parent().property("rawColors"):
            color = QtGui.QColor(map_color(QtGui.QBrush(brush).color().name()))
            option.palette.setColor(QtGui.QPalette.ColorRole.Text, color)
        name, clean = split_emoji(option.text)
        if clean == option.text or option.text.startswith("+ "):
            return
        option.text = clean
        if name and option.icon.isNull():
            color = self._COLORS.get(name, "text2")
            option.icon = get_icon(name, color, 14, color)
            option.decorationSize = QtCore.QSize(14, 14)
            option.features |= QtWidgets.QStyleOptionViewItem.ViewItemFeature.HasDecoration


# ---------------------------------------------------------------------------
# Empty states
# ---------------------------------------------------------------------------

class EmptyHint(QtWidgets.QLabel):
    """Quiet caption over an empty list or table, hidden as soon as there is data."""

    def __init__(self, view: QtWidgets.QAbstractItemView, text: str) -> None:
        super().__init__(text, view.viewport())
        self._view = view
        self.setProperty("role", "muted")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        view.viewport().installEventFilter(self)
        model = view.model()
        for sig in (model.rowsInserted, model.rowsRemoved, model.modelReset, model.layoutChanged):
            sig.connect(self.refresh)
        self.refresh()

    def refresh(self, *_args) -> None:
        vp = self._view.viewport()
        self.setGeometry(vp.rect().adjusted(12, 6, -12, -6))
        self.setVisible(self._view.model().rowCount() == 0 and vp.height() > 34)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QtCore.QEvent.Type.Resize:
            self.refresh()
        return False


# ---------------------------------------------------------------------------
# Dialog base
# ---------------------------------------------------------------------------

class StudioDialog(QtWidgets.QDialog):
    """Base of all studio dialogs: consistent look, fits the screen, remembers its size."""

    _polished_once = False

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        # Flags are set before the first show: changing them later hides the window
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)

    def showEvent(self, event) -> None:
        if not self._polished_once:
            self._polished_once = True
            self.setWindowTitle(split_emoji(self.windowTitle())[1])
            polish(self)
            for view in self.findChildren(QtWidgets.QAbstractItemView):
                if isinstance(view, (QtWidgets.QListWidget, QtWidgets.QTableWidget, QtWidgets.QTreeWidget)):
                    view.setItemDelegate(IconTextDelegate(view))
                    if view.findChild(EmptyHint) is None:
                        EmptyHint(view, str(view.property("emptyText") or "Пока пусто"))
                if isinstance(view, QtWidgets.QTableWidget):
                    view.verticalHeader().setDefaultSectionSize(max(28, view.verticalHeader().defaultSectionSize()))
            self._restore_size()
        apply_language_to_widget(self)
        sync_title_bar(self)
        super().showEvent(event)

    def exec(self) -> int:
        """Run modally, then free the window: wait for ALL running QThreads (direct or in containers) before deleteLater."""
        try:
            return super().exec() if hasattr(QtWidgets.QDialog, "exec") else super().exec_()
        finally:
            busy: list[QtCore.QThread] = []
            for v in self.__dict__.values():
                if isinstance(v, QtCore.QThread) and v.isRunning():
                    busy.append(v)
                elif isinstance(v, (list, tuple, set)):
                    for item in v:
                        if isinstance(item, QtCore.QThread) and item.isRunning():
                            busy.append(item)
            if busy:
                remaining = {"n": len(busy)}
                def _on_one_done() -> None:
                    remaining["n"] -= 1
                    if remaining["n"] <= 0:
                        self.deleteLater()
                for th in busy:
                    th.finished.connect(_on_one_done)
            else:
                self.deleteLater()

    exec_ = exec

    def _size_key(self) -> str:
        return f"dialog_size/{type(self).__name__}"

    def _restore_size(self) -> None:
        saved = QtCore.QSettings("SPARTA", "SPARTA_3D_Model_Studio_PRO").value(self._size_key())
        if isinstance(saved, QtCore.QSize) and saved.isValid():
            self.resize(saved)
        parent = self.parentWidget()
        screen = (parent.window().screen() if parent is not None and hasattr(parent.window(), "screen") else None) or QtWidgets.QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        w, h = min(self.width(), avail.width() - 24), min(self.height(), avail.height() - 56)
        if (w, h) != (self.width(), self.height()):
            self.setMinimumSize(min(self.minimumWidth(), w), min(self.minimumHeight(), h))
            self.resize(w, h)

    def done(self, result: int) -> None:
        if self._polished_once and not self.isMaximized():
            QtCore.QSettings("SPARTA", "SPARTA_3D_Model_Studio_PRO").setValue(self._size_key(), self.size())
        super().done(result)


# ---------------------------------------------------------------------------
# Tool cards
# ---------------------------------------------------------------------------

class ToolCard(QtWidgets.QAbstractButton):
    """Icon, title and a two-line description. Text is laid out by real width, nothing is cut by character count."""

    def __init__(self, cmd: Command, compact: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.cmd = cmd
        self._compact = compact
        self.setFixedHeight(64 if compact else 74)
        self.setMinimumWidth(180)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setText(cmd.title)
        self.setAccessibleName(cmd.title)
        self.setAccessibleDescription(cmd.desc)
        self.setToolTip(cmd.desc)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(260, self.height())

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        hot, focus = self.underMouse(), self.hasFocus()
        rect = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QtGui.QPen(QtGui.QColor(token("primary" if focus else ("border_strong" if hot else "border"))), 1.0))
        p.setBrush(QtGui.QColor(token("control_press" if self.isDown() else ("control_hover" if hot else "card"))))
        p.drawRoundedRect(rect, 8, 8)

        size = 20 if self._compact else 24
        left = 14
        get_icon(self.cmd.icon, "text2", size, CATEGORY_ACCENT[self.cmd.cat]).paint(p, left, (self.height() - size) // 2, size, size)
        x = left + size + 12
        width = self.width() - x - 10

        title_font = QtGui.QFont(self.font())
        title_font.setWeight(QtGui.QFont.Weight.DemiBold)
        fm = QtGui.QFontMetrics(title_font)
        small = QtGui.QFont(self.font())
        small.setPointSizeF(max(7.5, self.font().pointSizeF() - 0.75))
        fs = QtGui.QFontMetrics(small)
        title_txt = command_title(self.cmd)
        desc_txt = command_desc(self.cmd)
        lines = self._wrap(desc_txt, fs, width, 2)
        total = fm.height() + 2 + len(lines) * fs.height()
        y = max(6, (self.height() - total) // 2)

        p.setFont(title_font)
        p.setPen(QtGui.QColor(token("text")))
        p.drawText(x, y + fm.ascent(), fm.elidedText(title_txt, Qt.TextElideMode.ElideRight, width))
        p.setFont(small)
        p.setPen(QtGui.QColor(token("text3")))
        y += fm.height() + 2
        for line in lines:
            p.drawText(x, y + fs.ascent(), line)
            y += fs.height()

    @staticmethod
    def _wrap(text: str, fm: QtGui.QFontMetrics, width: int, max_lines: int) -> list[str]:
        lines, cur = [], ""
        words = text.split()
        for i, word in enumerate(words):
            trial = f"{cur} {word}".strip()
            if not cur or fm.horizontalAdvance(trial) <= width:
                cur = trial
                continue
            if len(lines) == max_lines - 1:
                return lines + [fm.elidedText(" ".join([cur] + words[i:]), Qt.TextElideMode.ElideRight, width)]
            lines.append(cur)
            cur = word
        return lines + [fm.elidedText(cur, Qt.TextElideMode.ElideRight, width)]


class ToolGrid(QtWidgets.QWidget):
    """All commands as cards grouped by category; the number of columns follows the width."""

    chosen = Signal(str)

    def __init__(self, max_columns: int = 4, compact: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._max_cols, self._cols, self._query, self._cat = max_columns, 0, "", ""
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self._sections: list[tuple[str, QtWidgets.QLabel, QtWidgets.QGridLayout, list[ToolCard]]] = []
        for cid, title, _accent in CATEGORIES:
            head = QtWidgets.QLabel(title, self)
            head.setProperty("role", "section")
            head.setContentsMargins(0, 8, 0, 0)
            grid = QtWidgets.QGridLayout()
            grid.setSpacing(8)
            cards = []
            for cmd in commands_in(cid):
                card = ToolCard(cmd, compact, self)
                card.clicked.connect(lambda _=False, k=cmd.key: self.chosen.emit(k))
                cards.append(card)
            lay.addWidget(head)
            lay.addLayout(grid)
            self._sections.append((cid, head, grid, cards))
        self._empty = QtWidgets.QLabel("Ничего не найдено. Попробуйте другое слово: «свечение», «карта», «звук».", self)
        self._empty.setProperty("role", "muted")
        self._empty.setWordWrap(True)
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.setMinimumHeight(80)
        lay.addWidget(self._empty)
        lay.addStretch(1)
        self._reflow(1)

    def set_filter(self, query: str = "", cat: str = "") -> None:
        self._query, self._cat = query.strip(), cat
        self._reflow(self._cols)

    def first_visible(self) -> str | None:
        return next((c.cmd.key for cid, _h, _g, cards in self._sections for c in cards if self._shown(cid, c)), None)

    def _shown(self, cid: str, card: ToolCard) -> bool:
        return (not self._cat or cid == self._cat) and matches(card.cmd, self._query)

    def _reflow(self, cols: int) -> None:
        self._cols, found = cols, False
        for cid, head, grid, cards in self._sections:
            for c in range(self._max_cols):
                grid.setColumnStretch(c, 1 if c < cols else 0)
            shown = [c for c in cards if self._shown(cid, c)]
            for card in cards:
                grid.removeWidget(card)
                card.setVisible(card in shown)
            for i, card in enumerate(shown):
                grid.addWidget(card, i // cols, i % cols)
            head.setVisible(bool(shown))
            found = found or bool(shown)
        self._empty.setVisible(not found)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        cols = max(1, min(self._max_cols, self.width() // 258))
        if cols != self._cols:
            self._reflow(cols)


# ---------------------------------------------------------------------------
# Navigation rail and panel headers
# ---------------------------------------------------------------------------

class NavRail(QtWidgets.QScrollArea):
    """Vertical switcher for a QTabWidget: icon with a full caption, always visible, no scrolling tab bar."""

    WIDTH = 76

    def __init__(self, tabs: QtWidgets.QTabWidget, items: list[tuple[int, str, str, str]], parent=None) -> None:
        super().__init__(parent)
        self._tabs = tabs
        self.setObjectName("RailScroll")
        self.setFixedWidth(self.WIDTH)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QtWidgets.QWidget()
        body.setObjectName("Rail")
        lay = QtWidgets.QVBoxLayout(body)
        lay.setContentsMargins(0, 4, 1, 4)
        lay.setSpacing(1)
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[int, QtWidgets.QToolButton] = {}
        for index, title, icon, tip in items:
            b = QtWidgets.QToolButton()
            b.setProperty("pill", "nav")
            b.setCheckable(True)
            b.setText(title)
            b.setIcon(get_icon(icon, "text2", 20))
            b.setIconSize(QtCore.QSize(20, 20))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedSize(self.WIDTH - 1, 47)
            b.clicked.connect(lambda _=False, i=index: tabs.setCurrentIndex(i))
            self._group.addButton(b)
            self._buttons[index] = b
            lay.addWidget(b)
        lay.addStretch(1)
        self.setWidget(body)
        tabs.currentChanged.connect(self._sync)
        self._sync(tabs.currentIndex())

    def set_visible_tabs(self, visible: set[int] | None) -> None:
        for index, b in self._buttons.items():
            b.setVisible(visible is None or index in visible)

    def _sync(self, index: int) -> None:
        b = self._buttons.get(index)
        if b is not None:
            b.setChecked(True)
            if not b.isHidden():
                self.ensureWidgetVisible(b, 0, 8)


class DockHeader(QtWidgets.QFrame):
    """Thin title bar of a dock panel with a hide button."""

    def __init__(self, title: str, on_hide) -> None:
        super().__init__()
        self.setProperty("panel", "header")
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(12, 5, 6, 5)
        self.title = QtWidgets.QLabel(title)
        self.title.setProperty("role", "section")
        lay.addWidget(self.title, 1)
        hide = QtWidgets.QToolButton()
        hide.setIcon(get_icon("close", "text3", 14))
        hide.setToolTip("Скрыть панель. Вернуть её можно в меню «Вид».")
        hide.setAccessibleName("Скрыть панель")
        hide.clicked.connect(lambda _checked=False: on_hide())
        lay.addWidget(hide)


class AdaptiveRow(QtWidgets.QFrame):
    """Horizontal bar for windows of any width: first the captions go, then the optional controls."""

    def __init__(self, panel: str, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("panel", panel)
        self.row = QtWidgets.QHBoxLayout(self)
        self.row.setContentsMargins(8, 5, 8, 5)
        self.row.setSpacing(4)
        self._flex: list[QtWidgets.QToolButton] = []
        self._optional: list[QtWidgets.QWidget] = []
        self._widths: tuple[int, int, int] | None = None      # full, icons only, without the optional controls

    def add_flex(self, button: QtWidgets.QToolButton) -> None:
        self._flex.append(button)
        self.row.addWidget(button)

    def add_optional(self, widget: QtWidgets.QWidget) -> None:
        self._optional.append(widget)
        self.row.addWidget(widget)

    def minimumSizeHint(self) -> QtCore.QSize:
        width = self._widths[2] if self._widths else 120
        return QtCore.QSize(width, super().minimumSizeHint().height())

    def sizeHint(self) -> QtCore.QSize:
        return self.minimumSizeHint()

    def _apply(self, level: int) -> None:
        style = Qt.ToolButtonStyle.ToolButtonTextBesideIcon if level == 0 else Qt.ToolButtonStyle.ToolButtonIconOnly
        for b in self._flex:
            if b.toolButtonStyle() != style:
                b.setToolButtonStyle(style)
        for w in self._optional:
            if w.isHidden() != (level == 2):
                w.setVisible(level != 2)

    def refit(self) -> None:
        widths = []
        for level in range(3):
            self._apply(level)
            self.row.invalidate()
            widths.append(self.row.sizeHint().width() if level == 0 else self.row.minimumSize().width())
        self._widths = tuple(widths)
        self._choose()
        self.updateGeometry()

    def _choose(self) -> None:
        full, compact, _least = self._widths
        self._apply(0 if self.width() >= full else (1 if self.width() >= compact else 2))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._widths:
            self._choose()


class WrapRow(QtWidgets.QWidget):
    """Two groups of controls in one line, or one under the other when the window is narrow."""

    def __init__(self, left: list[QtWidgets.QWidget], right: list[QtWidgets.QWidget], parent=None) -> None:
        super().__init__(parent)
        self._grid = QtWidgets.QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(6)
        self._grid.setColumnStretch(0, 1)
        self._groups = []
        for widgets in (left, right):
            box = QtWidgets.QWidget()
            row = QtWidgets.QHBoxLayout(box)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            for w in widgets:
                row.addWidget(w)
            self._groups.append(box)
        self._wrapped: bool | None = None
        self._place(True)

    def _place(self, wrapped: bool) -> None:
        if wrapped == self._wrapped:
            return
        self._wrapped = wrapped
        for box in self._groups:
            self._grid.removeWidget(box)
        left = Qt.AlignmentFlag.AlignLeft
        self._grid.addWidget(self._groups[0], 0, 0, left)
        self._grid.addWidget(self._groups[1], 1 if wrapped else 0, 0 if wrapped else 1, left)

    def minimumSizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(max(b.minimumSizeHint().width() for b in self._groups), super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place(self.width() < sum(b.sizeHint().width() for b in self._groups) + 12)


# ---------------------------------------------------------------------------
# Command palette
# ---------------------------------------------------------------------------

def _title_distance(title: str, words: list[str]) -> int:
    """Sort key of the search: exact words of the title first, then longer forms, then matches elsewhere."""
    low = title.lower().replace("ё", "е")
    tokens = re.findall(r"\w+", low)
    total = 0
    for w in words:
        tails = [len(t) - len(w) for t in tokens if t.startswith(w)]
        total += min(tails) if tails else (50 if w in low else 100)
    return total


class CommandPalette(QtWidgets.QDialog):
    """Ctrl+K: type a few letters, press Enter."""

    chosen = Signal(str)

    def __init__(self, recent: list[str], extra: list[tuple[str, str, str, str]], parent=None) -> None:
        """``extra``: (key, title, icon, shortcut) of window actions that are not in the catalogue."""
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setAccessibleName("Поиск инструмента")
        self.setFixedWidth(560)
        self._recent, self._extra = recent, extra
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 8)
        lay.setSpacing(8)
        self.edit = QtWidgets.QLineEdit()
        self.edit.setPlaceholderText("Что нужно сделать? Например: свечение, радар, пак скинов")
        self.edit.setMinimumHeight(36)
        self.edit.addAction(get_icon("search", "text3", 16), QtWidgets.QLineEdit.ActionPosition.LeadingPosition)
        self.edit.textChanged.connect(self._fill)
        self.edit.installEventFilter(self)
        self.list = QtWidgets.QListWidget()
        self.list.setIconSize(QtCore.QSize(18, 18))
        self.list.setMinimumHeight(340)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.itemClicked.connect(self._accept)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tip = QtWidgets.QLabel("↑ ↓  выбрать      Enter  открыть      Esc  закрыть")
        tip.setProperty("role", "caption")
        lay.addWidget(self.edit)
        lay.addWidget(self.list)
        lay.addWidget(tip)
        self._hint = EmptyHint(self.list, "Ничего не найдено")
        self._fill("")

    def _add(self, key: str, title: str, icon: str, note: str, accent: str = "gold") -> None:
        it = QtWidgets.QListWidgetItem(get_icon(icon, "text2", 18, accent), f"{title}   ·   {note}" if note else title)
        it.setData(Qt.ItemDataRole.UserRole, key)
        it.setSizeHint(QtCore.QSize(100, 32))
        self.list.addItem(it)

    def _fill(self, text: str) -> None:
        self.list.clear()
        q = text.strip()
        words = q.lower().replace("ё", "е").split()
        found = [c for c in COMMANDS if matches(c, q)]
        if not q:
            found.sort(key=lambda c: self._recent.index(c.key) if c.key in self._recent else 999)
        else:
            found.sort(key=lambda c: _title_distance(command_title(c), words))
        for c in found:
            self._add(c.key, command_title(c), c.icon, category_title(c.cat), CATEGORY_ACCENT[c.cat])
        for key, title, icon, shortcut in self._extra:
            t_loc = translate_text(title)
            if all(w in f"{title} {t_loc}".lower().replace("ё", "е") for w in words):
                self._add(key, t_loc, icon, shortcut)
        self.list.setCurrentRow(0)

    def _accept(self, item=None) -> None:
        item = item or self.list.currentItem()
        if item is not None:
            key = str(item.data(Qt.ItemDataRole.UserRole))
            self.close()
            self.chosen.emit(key)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.edit and event.type() == QtCore.QEvent.Type.KeyPress:
            k, n = event.key(), self.list.count()
            if k in (Qt.Key.Key_Down, Qt.Key.Key_Up) and n:
                self.list.setCurrentRow((self.list.currentRow() + (1 if k == Qt.Key.Key_Down else -1)) % n)
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._accept()
                return True
        return super().eventFilter(obj, event)

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        p.setPen(QtGui.QColor(token("border_strong")))
        p.setBrush(QtGui.QColor(token("card")))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def open_over(self, window: QtWidgets.QWidget) -> None:
        apply_language_to_widget(self)
        self.adjustSize()
        top = window.mapToGlobal(QtCore.QPoint((window.width() - self.width()) // 2, min(96, window.height() // 8)))
        self.move(top)
        self.show()
        self.edit.setFocus()
