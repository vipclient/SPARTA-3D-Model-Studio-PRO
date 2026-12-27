"""v3.8.0 server windows: precache counter, comparison of two builds, upload over SFTP with undo."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from sparta_studio.app_info import atomic_write_bytes, discover_tools, friendly_error, open_folder_in_file_manager, user_data_dir
from sparta_studio.core.v38_build_diff import KINDS, STATUS, collect_update, compare_builds, export_csv
from sparta_studio.core.v38_deploy import Target, UnknownHost, list_history, run_check, run_rollback, run_upload, trust_host
from sparta_studio.core.v38_dump_plugin import save_plugin
from sparta_studio.core.v38_precache import analyze_precache, merge_advice, parse_dump, scan_all_maps
from sparta_studio.qt_compat import QtCore, QtGui, QtWidgets
from sparta_studio.theme import token
from sparta_studio.ui.icons import get_icon
from sparta_studio.ui.kit import StudioDialog, menu_button
from sparta_studio.ui.v30_dialogs import _step_banner
from sparta_studio.ui.v38_anim_dialogs import run_task

Qt = QtCore.Qt
Signal = QtCore.Signal
QHBoxLayout, QVBoxLayout, QLabel, QPushButton = QtWidgets.QHBoxLayout, QtWidgets.QVBoxLayout, QtWidgets.QLabel, QtWidgets.QPushButton
Resize = QtWidgets.QHeaderView.ResizeMode


def _size(n: int) -> str:
    return f"{n} Б" if n < 1024 else f"{n / 1024:.0f} КБ" if n < 1024 * 1024 else f"{n / 1048576:.1f} МБ"


def _table(heads: list[str], stretch: int, empty: str) -> QtWidgets.QTableWidget:
    t = QtWidgets.QTableWidget(0, len(heads))
    t.setProperty("emptyText", empty)
    t.setHorizontalHeaderLabels(heads)
    for c in range(len(heads)):
        t.horizontalHeader().setSectionResizeMode(c, Resize.Stretch if c == stretch else Resize.ResizeToContents)
    t.setEditTriggers(QtWidgets.QTableWidget.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QtWidgets.QTableWidget.SelectionBehavior.SelectRows)
    t.setSelectionMode(QtWidgets.QTableWidget.SelectionMode.ExtendedSelection)
    t.verticalHeader().setVisible(False)
    return t


class _Num(QtWidgets.QTableWidgetItem):
    """Cell sorted by its number, not by its text."""

    def __init__(self, value: float, text: str | None = None) -> None:
        super().__init__(str(value) if text is None else text)
        self.value = value

    def __lt__(self, other) -> bool:
        return self.value < other.value if isinstance(other, _Num) else super().__lt__(other)


def _fill(t: QtWidgets.QTableWidget, rows: list[list[Any]], colors: list[str | None] | None = None, color_col: int = 0) -> None:
    t.setSortingEnabled(False)
    t.setUpdatesEnabled(False)
    t.setRowCount(len(rows))
    for r, cells in enumerate(rows):
        for c, v in enumerate(cells):
            it = _Num(*v) if isinstance(v, tuple) else _Num(v) if isinstance(v, (int, float)) else QtWidgets.QTableWidgetItem(v)
            if not isinstance(it, _Num):
                it.setToolTip(str(v))
            if c == 0:
                it.setData(Qt.ItemDataRole.UserRole, r)
            if colors and colors[r] and c == color_col:
                it.setForeground(QtGui.QColor(token(colors[r])))
            t.setItem(r, c, it)
    t.setUpdatesEnabled(True)


def _folder_row(caption: str, value: str, parent, on_change=None) -> tuple[QHBoxLayout, QtWidgets.QLineEdit]:
    row = QHBoxLayout()
    ed = QtWidgets.QLineEdit(value)
    b = QPushButton("Выбрать…")
    b.setIcon(get_icon("open", size=16))

    def pick() -> None:
        d = QtWidgets.QFileDialog.getExistingDirectory(parent, caption, ed.text())
        if d:
            ed.setText(d)
    b.clicked.connect(pick)
    if on_change:
        ed.textChanged.connect(on_change)
    lab = QLabel(caption)
    lab.setMinimumWidth(110)
    row.addWidget(lab)
    row.addWidget(ed, 1)
    row.addWidget(b)
    return row, ed


# ===========================================================================
# 1. Precache counter
# ===========================================================================

class SlotBar(QtWidgets.QWidget):
    """Used slots out of 511, coloured by the owner group."""

    PARTS = (("Карта", "blue"), ("Игра", "text3"), ("Плагины", "primary"))

    def __init__(self, title: str, parent=None) -> None:
        super().__init__(parent)
        self.title, self.parts, self.used, self.limit = title, (0, 0, 0), 0, 511
        self.setFixedHeight(62)

    def set_total(self, total: dict[str, Any]) -> None:
        own = dict(total["by_owner"])
        a, b = own.get("Карта", 0), own.get("Игра", 0)
        self.used, self.limit, self.parts = total["used"], total["limit"], (a, b, total["used"] - a - b)
        self.setAccessibleName(f"{self.title}: {self.used} из {self.limit}")
        self.update()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        free = self.limit - self.used
        level = "red" if free < 0 else "orange" if free < 25 else "text"
        f = QtGui.QFont(self.font())
        f.setWeight(QtGui.QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QtGui.QColor(token("text")))
        fm = QtGui.QFontMetrics(f)
        p.drawText(0, fm.ascent() + 1, self.title)
        p.setPen(QtGui.QColor(token(level)))
        tail = "сервер упадёт при загрузке карты" if free < 0 else f"свободно {free}"
        text = f"{self.used} из {self.limit}, {tail}" if self.used else "—"
        p.drawText(self.width() - fm.horizontalAdvance(text), fm.ascent() + 1, text)
        y, w = fm.height() + 5, self.width()
        p.setPen(Qt.PenStyle.NoPen)
        path = QtGui.QPainterPath()
        path.addRoundedRect(QtCore.QRectF(0, y, w, 12), 6, 6)
        p.setClipPath(path)
        p.fillRect(QtCore.QRectF(0, y, w, 12), QtGui.QColor(token("control")))
        x, scale = 0.0, w / max(self.limit, self.used, 1)
        for n, (_t, color) in zip(self.parts, self.PARTS):
            p.fillRect(QtCore.QRectF(x, y, n * scale, 12), QtGui.QColor(token("red" if free < 0 and color == "primary" else color)))
            x += n * scale
        p.setClipping(False)
        small = QtGui.QFont(self.font())
        small.setPointSizeF(max(7.5, self.font().pointSizeF() - 1))
        p.setFont(small)
        fs = QtGui.QFontMetrics(small)
        x = 0.0
        for n, (t, color) in zip(self.parts, self.PARTS):
            p.setBrush(QtGui.QColor(token(color)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QtCore.QRectF(x, y + 22, 8, 8))
            p.setPen(QtGui.QColor(token("text2")))
            cap = f"{t} {n}" if self.used else t
            p.drawText(QtCore.QPointF(x + 13, y + 22 + fs.ascent() - 3), cap)
            x += 13 + fs.horizontalAdvance(cap) + 18


class PrecacheDialog(StudioDialog):
    """Who takes the 512 precache slots on every map."""

    def __init__(self, initial_dir: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self.cache: dict[str, Any] = {}
        self.report: dict[str, Any] | None = None
        self.setWindowTitle("Счётчик precache")
        self.resize(1080, 740)
        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner("Движок даёт 511 мест для моделей со спрайтами и 511 для звуков. Если карта и плагины просят больше, сервер падает при загрузке. Здесь видно, кто сколько занял."))
        row, self.edDir = _folder_row("Папка cstrike", initial_dir or discover_tools().get("cs16_dir") or "", self, self._dir_changed)
        lay.addLayout(row)
        bar = QHBoxLayout()
        cap = QLabel("Карта")
        cap.setMinimumWidth(110)
        self.cbMap = QtWidgets.QComboBox()
        self.cbMap.setEditable(True)
        self.cbMap.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        self.cbMap.setMinimumWidth(230)
        self.chkRe = QtWidgets.QCheckBox("Сервер на ReHLDS")
        self.chkRe.setChecked(True)
        self.chkRe.setToolTip("ReHLDS не занимает места под части карты, которые никто не использует")
        self.btnRun = QPushButton("Посчитать")
        self.btnRun.setIcon(get_icon("chart", size=16))
        self.btnRun.setProperty("accent", "ok")
        self.btnRun.clicked.connect(self._run)
        b_all = QPushButton("Все карты")
        b_all.setIcon(get_icon("maps", size=16))
        b_all.clicked.connect(self._run_all)
        self.btnDump = menu_button("Точный замер", "target", [
            ("Сохранить плагин замера…", "plugin", self._save_plugin, "Плагин записывает на сервере настоящий список"),
            ("Открыть замер с сервера…", "open", self._open_dump, "Файл из addons/amxmodx/data/sparta_precache"),
        ], "Расчёт по файлам может ошибиться на несколько мест. Плагин на сервере даёт точный список")
        bar.addWidget(cap)
        bar.addWidget(self.cbMap, 1)
        bar.addWidget(self.chkRe)
        bar.addWidget(self.btnRun)
        bar.addWidget(b_all)
        bar.addWidget(self.btnDump)
        lay.addLayout(bar)
        bars = QHBoxLayout()
        self.barM, self.barS = SlotBar("Модели и спрайты"), SlotBar("Звуки")
        bars.addWidget(self.barM)
        bars.addSpacing(24)
        bars.addWidget(self.barS)
        lay.addLayout(bars)
        self.tabs = QtWidgets.QTabWidget()
        hint = "Выберите карту и нажмите «Посчитать»"
        self.tblWho = _table(["Кто занял", "Моделей", "Звуков"], 0, hint)
        self.tblWho.itemDoubleClicked.connect(self._owner_files)
        files = QtWidgets.QWidget()
        fl = QVBoxLayout(files)
        fl.setContentsMargins(0, 8, 0, 0)
        self.edFind = QtWidgets.QLineEdit()
        self.edFind.setPlaceholderText("Найти файл или плагин")
        self.edFind.setClearButtonEnabled(True)
        self.edFind.textChanged.connect(self._show_files)
        fl.addWidget(self.edFind)
        self.tblFiles = _table(["Файл", "Тип", "Кто занял", "Замечание"], 0, hint)
        fl.addWidget(self.tblFiles, 1)
        self.tblMaps = _table(["Карта", "Моделей", "Звуков", "Из них частей карты", "Состояние"], 0, "Нажмите «Все карты»")
        self.tblMaps.itemDoubleClicked.connect(self._open_map)
        self.tblMerge = _table(["Что объединить", "Моделей", "Освободится", "Как"], 3, "Подходящих моделей нет")
        self.lstNotes = QtWidgets.QListWidget()
        self.lstNotes.setWordWrap(True)
        self.lstNotes.setProperty("emptyText", "Замечаний нет")
        for w, t in ((self.tblWho, "Кто занял место"), (files, "Все файлы"), (self.tblMaps, "Карты"), (self.tblMerge, "Что объединить"), (self.lstNotes, "Замечания")):
            self.tabs.addTab(w, t)
        lay.addWidget(self.tabs, 1)
        foot = QHBoxLayout()
        self.lblInfo = QLabel()
        self.lblInfo.setProperty("role", "muted")
        self.lblInfo.setWordWrap(True)
        self.btnCsv = QPushButton("Сохранить список…")
        self.btnCsv.setIcon(get_icon("export", size=16))
        self.btnCsv.setEnabled(False)
        self.btnCsv.clicked.connect(self._csv)
        b_close = QPushButton("Закрыть")
        b_close.clicked.connect(self.accept)
        foot.addWidget(self.lblInfo, 1)
        foot.addWidget(self.btnCsv)
        foot.addWidget(b_close)
        lay.addLayout(foot)
        self._dir_changed()

    def root(self) -> Path:
        d = Path(self.edDir.text().strip().strip('"'))
        return d / "cstrike" if (d / "cstrike" / "maps").is_dir() else d

    def _dir_changed(self, *_a) -> None:
        self.cache = {}
        cur = self.cbMap.currentText()
        self.cbMap.clear()
        try:
            maps = sorted((f.stem for f in (self.root() / "maps").glob("*.bsp")), key=str.lower) if self.edDir.text().strip() else []
        except OSError:
            maps = []
        self.cbMap.addItems(maps)
        pick = cur if cur in maps else "de_dust2" if "de_dust2" in maps else ""
        if pick:
            self.cbMap.setCurrentText(pick)
        self.btnRun.setEnabled(bool(maps))
        plug = (self.root() / "addons" / "amxmodx" / "configs" / "plugins.ini").is_file()
        self.lblInfo.setText("В этой папке нет maps с картами. Выберите папку cstrike сервера." if not maps else
                             f"Карт: {len(maps)}." + ("" if plug else " Плагинов AMXX в папке нет, считается только игра и карта."))

    def _run(self, dump: str | None = None) -> None:
        def job(progress_cb=None, cancel_event=None):
            rep = analyze_precache(self.root(), name, dump=dump, rehlds=re_on, cache=self.cache)
            return rep, merge_advice(rep)
        name, re_on = self.cbMap.currentText().strip(), self.chkRe.isChecked()
        run_task(self, "Подсчёт мест", job, self._done, "Не удалось посчитать", cancel=False)

    def _done(self, res) -> None:
        rep, advice = res
        self.report = rep
        self.barM.set_total(rep["models"])
        self.barS.set_total(rep["sounds"])
        m, s = dict(rep["models"]["by_owner"]), dict(rep["sounds"]["by_owner"])
        who = sorted(set(m) | set(s), key=lambda o: -(m.get(o, 0) * 2 + s.get(o, 0)))
        _fill(self.tblWho, [[o, m.get(o, 0), s.get(o, 0)] for o in who])
        self.tblWho.setSortingEnabled(True)
        self.tblWho.sortItems(1, Qt.SortOrder.DescendingOrder)
        self._show_files()
        _fill(self.tblMerge, [[g["title"], len(g["models"]), g["saves"], g["how"]] for g in advice])
        for r, g in enumerate(advice):
            for c in range(4):
                self.tblMerge.item(r, c).setToolTip("\n".join(g["models"][:40]))
        self.lstNotes.clear()
        for n in rep["missing"][:200]:
            self.lstNotes.addItem(f"⚠ Файла нет на диске: {n}")
        self.lstNotes.addItems(rep["notes"])
        if rep["unprecached"]:
            self.lstNotes.addItem(f"Модуль Unprecacher убирает лишнее: {rep['unprecached']}.")
        n = self.lstNotes.count()
        self.tabs.setTabText(4, f"Замечания ({n})" if n else "Замечания")
        self.btnCsv.setEnabled(True)
        self.lblInfo.setText(f"{rep['map']}: точный замер с сервера." if rep["measured"] else
                             f"{rep['map']}: расчёт по файлам, плагинов: {len(rep['plugins'])}. Возможна ошибка в несколько мест, точный список даёт плагин замера.")

    def _show_files(self, *_a) -> None:
        if self.report is None:
            return
        q = self.edFind.text().strip().lower()
        rows, colors = [], []
        for kind, cap in (("models", "Модель"), ("sounds", "Звук")):
            for r in self.report["rows"][kind]:
                own = ", ".join(r["owners"])
                if q and q not in r["name"].lower() and q not in own.lower():
                    continue
                note = "нет на диске" if r["missing"] else "из настроек, может не понадобиться" if r["source"] not in ("map", "game", "plugin", "dump") else ""
                rows.append([r["name"], "Спрайт" if r["name"].lower().endswith(".spr") else "Часть карты" if r["name"].startswith("*") else cap, own, note])
                colors.append("red" if r["missing"] else None)
        _fill(self.tblFiles, rows, colors, 3)

    def _owner_files(self, it) -> None:
        self.edFind.setText(self.tblWho.item(it.row(), 0).text())
        self.tabs.setCurrentIndex(1)

    def _run_all(self) -> None:
        run_task(self, "Подсчёт по всем картам", scan_all_maps, self._all_done, "Не удалось посчитать", self.root(), self.chkRe.isChecked(), cache=self.cache)

    def _all_done(self, rows: list[dict[str, Any]]) -> None:
        cells, colors = [], []
        for r in rows:
            top = max(r["models"], r["sounds"])
            state = f"Не прочитана: {r['error']}" if r["error"] else "Сервер упадёт" if top > 511 else "Почти полно" if top > 486 else "Хватает"
            colors.append("red" if r["error"] or top > 511 else "orange" if top > 486 else "green")
            cells.append([r["map"], r["models"], r["sounds"], r["map_models"], state])
        _fill(self.tblMaps, cells, colors, 4)
        self.tblMaps.setSortingEnabled(True)
        self.tblMaps.sortItems(1, Qt.SortOrder.DescendingOrder)
        self.tabs.setCurrentIndex(2)
        bad = sum(c == "red" for c in colors)
        self.lblInfo.setText(f"Карт: {len(rows)}. " + (f"Не поместятся или не читаются: {bad}. " if bad else "Все помещаются. ") + "Двойной щелчок по карте покажет подробности.")

    def _open_map(self, it) -> None:
        self.cbMap.setCurrentText(self.tblMaps.item(it.row(), 0).text())
        self.tabs.setCurrentIndex(0)
        self._run()

    def _save_plugin(self) -> None:
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Куда сохранить плагин замера")
        if not d:
            return
        try:
            save_plugin(d)
        except OSError as exc:
            QtWidgets.QMessageBox.critical(self, "Плагин не сохранён", friendly_error(exc))
            return
        QtWidgets.QMessageBox.information(
            self, "Плагин замера сохранён",
            "1. Положите sparta_precache_dump.amxx в addons/amxmodx/plugins.\n"
            "2. Впишите его первой строкой в configs/plugins.ini. Нужен модуль ReAPI.\n"
            "3. Смените карту и подождите 5 секунд.\n"
            "4. Скачайте файл карты из addons/amxmodx/data/sparta_precache и откройте его здесь: «Точный замер», «Открыть замер с сервера».\n\n"
            "На игру плагин не влияет. После замера строку можно убрать.",
        )

    def _open_dump(self) -> None:
        f, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Замер с сервера", str(self.root()), "Замер precache (*.txt)")
        if not f:
            return
        try:
            name = parse_dump(f)["map"]
        except (ValueError, OSError) as exc:
            QtWidgets.QMessageBox.warning(self, "Замер", friendly_error(exc))
            return
        self.cbMap.setCurrentText(name)
        self._run(f)

    def _csv(self) -> None:
        f, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Сохранить список", f"precache_{self.report['map']}.csv", "Таблица CSV (*.csv)")
        if f:
            try:
                with open(f, "w", newline="", encoding="utf-8-sig") as fh:
                    w = csv.writer(fh, delimiter=";")
                    w.writerow(["Тип", "Файл", "Кто занял", "Нет на диске"])
                    for kind, cap in (("models", "Модель"), ("sounds", "Звук")):
                        w.writerows([cap, r["name"], ", ".join(r["owners"]), "да" if r["missing"] else ""] for r in self.report["rows"][kind])
            except OSError as exc:
                QtWidgets.QMessageBox.critical(self, "Список не сохранён", friendly_error(exc))
                return
            self.lblInfo.setText(f"Список сохранён: {Path(f).name}")


# ===========================================================================
# 2. Comparison of two builds
# ===========================================================================

_ST_COLOR = {"added": "green", "changed": "orange", "missing": "red", "moved": "blue", "case": "orange"}


class BuildDiffDialog(StudioDialog):
    """What was added, changed or lost between two cstrike folders."""

    compareRequested = Signal(str, str)
    deployRequested = Signal(str)

    def __init__(self, initial_dir: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self.report: dict[str, Any] | None = None
        self.setWindowTitle("Сравнение двух сборок")
        self.resize(1060, 700)
        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner("Сравнивает две папки cstrike по содержимому файлов. Отличия можно собрать в папку обновления и отправить на сервер."))
        row, self.edOld = _folder_row("Было", "", self)
        lay.addLayout(row)
        row, self.edNew = _folder_row("Стало", initial_dir or discover_tools().get("cs16_dir") or "", self)
        lay.addLayout(row)
        bar = QHBoxLayout()
        self.chkAll = QtWidgets.QCheckBox("Сравнивать плагины и настройки")
        self.cbShow = QtWidgets.QComboBox()
        self.cbShow.addItem("Все отличия", "")
        for k in ("missing", "changed", "added", "moved", "case"):
            self.cbShow.addItem(STATUS[k], k)
        self.cbKind = QtWidgets.QComboBox()
        self.cbKind.addItem("Все типы", "")
        for k, (t, _e) in KINDS.items():
            self.cbKind.addItem(t, k)
        self.cbShow.currentIndexChanged.connect(self._show)
        self.cbKind.currentIndexChanged.connect(self._show)
        self.edFind = QtWidgets.QLineEdit()
        self.edFind.setPlaceholderText("Найти файл")
        self.edFind.setClearButtonEnabled(True)
        self.edFind.textChanged.connect(self._show)
        b_run = QPushButton("Сравнить")
        b_run.setIcon(get_icon("split", size=16))
        b_run.setProperty("accent", "sparta")
        b_run.clicked.connect(self._run)
        for w in (b_run, self.chkAll):
            bar.addWidget(w)
        bar.addStretch(1)
        for w in (self.cbShow, self.cbKind, self.edFind):
            bar.addWidget(w)
        lay.addLayout(bar)
        self.lblSum = QLabel("Выберите прежнюю и новую папку cstrike.")
        self.lblSum.setProperty("role", "metric")
        self.lblSum.setWordWrap(True)
        lay.addWidget(self.lblSum)
        self.tbl = _table(["Что произошло", "Файл", "Тип", "Было", "Стало", "Примечание"], 1, "Отличий нет или сравнение ещё не запускалось")
        self.tbl.itemDoubleClicked.connect(self._open)
        lay.addWidget(self.tbl, 1)
        foot = QHBoxLayout()
        self.btnCsv = QPushButton("Сохранить список…")
        self.btnCsv.setIcon(get_icon("export", size=16))
        self.btnCsv.clicked.connect(self._csv)
        self.btnPack = QPushButton("Собрать обновление…")
        self.btnPack.setIcon(get_icon("pack", size=16))
        self.btnPack.setProperty("accent", "ok")
        self.btnPack.setToolTip("Скопировать новые и изменённые файлы в отдельную папку")
        self.btnPack.clicked.connect(self._pack)
        b_close = QPushButton("Закрыть")
        b_close.clicked.connect(self.accept)
        hint = QLabel("Двойной щелчок по изменённой модели сравнит её подробно.")
        hint.setProperty("role", "muted")
        foot.addWidget(hint, 1)
        for w in (self.btnCsv, self.btnPack, b_close):
            foot.addWidget(w)
        lay.addLayout(foot)
        for b in (self.btnCsv, self.btnPack):
            b.setEnabled(False)

    def _run(self) -> None:
        a, b = self.edOld.text().strip().strip('"'), self.edNew.text().strip().strip('"')
        if not a or not b:
            QtWidgets.QMessageBox.information(self, "Сравнение", "Укажите обе папки: прежнюю и новую.")
            return
        run_task(self, "Сравнение файлов", compare_builds, self._done, "Не удалось сравнить", a, b, not self.chkAll.isChecked())

    def _done(self, rep: dict[str, Any]) -> None:
        self.report = rep
        n = rep["counts"]
        self.lblSum.setText(f"Пропало {n['missing']}, изменено {n['changed']}, новых {n['added']}, перенесено {n['moved'] + n['case']}. Одинаковых файлов: {rep['same']}.")
        self.btnCsv.setEnabled(bool(rep["rows"]))
        self.btnPack.setEnabled(any(r["status"] != "missing" for r in rep["rows"]))
        self._show()

    def _show(self, *_a) -> None:
        if self.report is None:
            return
        st, kind, q = self.cbShow.currentData(), self.cbKind.currentData(), self.edFind.text().strip().lower()
        self._rows = [r for r in self.report["rows"] if (not st or r["status"] == st) and (not kind or r["kind"] == kind) and q in r["rel"].lower()]
        _fill(self.tbl, [[STATUS[r["status"]], r["rel"], KINDS[r["kind"]][0], (r["old_size"], _size(r["old_size"]) if r["old_size"] else ""),
                          (r["new_size"], _size(r["new_size"]) if r["new_size"] else ""), r["note"]] for r in self._rows], [_ST_COLOR[r["status"]] for r in self._rows], 0)
        self.tbl.setSortingEnabled(True)

    def _open(self, it) -> None:
        r = self._rows[self.tbl.item(it.row(), 0).data(Qt.ItemDataRole.UserRole)]
        if r["status"] == "changed" and r["rel"].lower().endswith(".mdl"):
            self.compareRequested.emit(str(Path(self.report["old"]) / r["rel"]), str(Path(self.report["new"]) / r["rel"]))
        elif r["status"] != "missing":
            open_folder_in_file_manager((Path(self.report["new"]) / r["rel"]).parent)

    def _csv(self) -> None:
        f, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Сохранить список отличий", "build_diff.csv", "Таблица CSV (*.csv)")
        if f:
            try:
                export_csv(self.report, f)
            except OSError as exc:
                QtWidgets.QMessageBox.critical(self, "Список не сохранён", friendly_error(exc))

    def _pack(self) -> None:
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Пустая папка для обновления")
        if d:
            self.pack_to(d)

    def pack_to(self, d: str) -> None:
        try:
            res = collect_update(self.report, d)
        except (ValueError, OSError) as exc:
            QtWidgets.QMessageBox.warning(self, "Обновление не собрано", friendly_error(exc))
            return
        q = QtWidgets.QMessageBox
        if q.question(self, "Обновление собрано", f"Скопировано файлов: {res['files']}, {_size(res['bytes'])}.\n\nОткрыть отправку на сервер?") == q.StandardButton.Yes:
            self.accept()
            self.deployRequested.emit(res["folder"])


# ===========================================================================
# 3. Upload to the server
# ===========================================================================

def _guarded(fn):
    """The worker passes only text of errors, but an unknown host needs its key: return it as a result."""
    def job(*a, **kw):
        try:
            return fn(*a, **kw)
        except UnknownHost as exc:
            return exc
    return job


class DeployDialog(StudioDialog):
    """Compare, back up, upload, verify, undo."""

    def __init__(self, folder: str = "", parent=None, data_dir: Path | None = None) -> None:
        super().__init__(parent)
        base = data_dir or user_data_dir() / "deploy"
        base.mkdir(parents=True, exist_ok=True)
        self.known, self.history, self.profiles_file = base / "known_hosts", base / "history", base / "profiles.json"
        self.history.mkdir(exist_ok=True)
        try:
            self.profiles: dict[str, dict[str, Any]] = json.loads(self.profiles_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.profiles = {}
        self.plan: list[dict[str, Any]] = []
        self._checked_for: tuple | None = None
        self.setWindowTitle("Отправка на сервер")
        self.resize(1120, 740)
        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner("Программа сравнит папку с сервером, сделает копию заменяемых файлов, загрузит новые и проверит их. Прошлую отправку можно откатить."))
        self.tabs = QtWidgets.QTabWidget()
        lay.addWidget(self.tabs, 1)

        page = QtWidgets.QWidget()
        cols = QHBoxLayout(page)
        cols.setContentsMargins(0, 10, 0, 0)
        side = QtWidgets.QGroupBox("Сервер")
        side.setMaximumWidth(400)
        form = QtWidgets.QFormLayout(side)
        prow = QHBoxLayout()
        self.cbProf = QtWidgets.QComboBox()
        self.cbProf.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.btnDel = QPushButton()
        self.btnDel.setIcon(get_icon("trash", size=16))
        self.btnDel.setToolTip("Удалить сервер из списка")
        self.btnDel.setAccessibleName("Удалить сервер из списка")
        self.btnDel.clicked.connect(self._del_profile)
        prow.addWidget(self.cbProf, 1)
        prow.addWidget(self.btnDel)
        form.addRow("Список", prow)
        self.edHost = QtWidgets.QLineEdit()
        self.edHost.setPlaceholderText("IP или имя")
        self.spPort = QtWidgets.QSpinBox()
        self.spPort.setRange(1, 65535)
        self.spPort.setValue(22)
        self.edUser = QtWidgets.QLineEdit()
        self.edUser.setPlaceholderText("Пользователь SSH")
        self.edPass = QtWidgets.QLineEdit()
        self.edPass.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.edPass.setPlaceholderText("Не сохраняется")
        krow = QHBoxLayout()
        self.edKey = QtWidgets.QLineEdit()
        self.edKey.setPlaceholderText("Если вход по ключу")
        b_key = QPushButton("Файл…")
        b_key.clicked.connect(self._pick_key)
        krow.addWidget(self.edKey, 1)
        krow.addWidget(b_key)
        self.edRoot = QtWidgets.QLineEdit()
        self.edRoot.setPlaceholderText("/home/hlds/cstrike")
        self.edFast = QtWidgets.QLineEdit()
        self.edFast.setPlaceholderText("/var/www/fastdl/cstrike, если есть")
        self.chkBz = QtWidgets.QCheckBox("Класть на FastDL сжатые копии .bz2")
        self.chkBz.setChecked(True)
        for t, w in (("Адрес", self.edHost), ("Порт SSH", self.spPort), ("Логин", self.edUser), ("Пароль", self.edPass), ("Ключ", krow), ("cstrike", self.edRoot), ("FastDL", self.edFast)):
            form.addRow(t, w)
        form.addRow(self.chkBz)
        b_store = QPushButton("Запомнить сервер")
        b_store.setIcon(get_icon("save", size=16))
        b_store.setToolTip("Адрес и папки сохранятся на этом компьютере. Пароль не сохраняется")
        b_store.clicked.connect(self._store_profile)
        form.addRow(b_store)
        note = QLabel("Нужен SFTP: доступ по SSH к серверу. Обычный FTP не подойдёт, он передаёт пароль открыто.")
        note.setWordWrap(True)
        note.setProperty("role", "caption")
        form.addRow(note)
        cols.addWidget(side, 2)

        main = QVBoxLayout()
        row, self.edLocal = _folder_row("Папка", folder, self, self._stale)
        self.edLocal.setPlaceholderText("Папка с models, sprites, sound, maps")
        main.addLayout(row)
        self.lblSum = QLabel("Заполните данные сервера и нажмите «Проверить». На этом шаге на сервере ничего не меняется.")
        self.lblSum.setWordWrap(True)
        main.addWidget(self.lblSum)
        self.tbl = _table(["Файл", "Куда", "Что будет", "Размер", "Примечание"], 0, "Здесь появятся отличия от сервера")
        self.tbl.itemChanged.connect(lambda _i: self._count())
        main.addWidget(self.tbl, 1)
        act = QHBoxLayout()
        self.chkSame = QtWidgets.QCheckBox("Показывать одинаковые")
        self.chkSame.toggled.connect(self._show)
        self.btnCheck = QPushButton("Проверить")
        self.btnCheck.setIcon(get_icon("search", size=16))
        self.btnCheck.clicked.connect(self._check)
        self.btnSend = QPushButton("Отправить")
        self.btnSend.setIcon(get_icon("up", size=16))
        self.btnSend.setProperty("accent", "ok")
        self.btnSend.setEnabled(False)
        self.btnSend.setMinimumWidth(190)
        self.btnSend.clicked.connect(self._send)
        act.addWidget(self.chkSame)
        act.addStretch(1)
        act.addWidget(self.btnCheck)
        act.addWidget(self.btnSend)
        main.addLayout(act)
        cols.addLayout(main, 5)
        self.tabs.addTab(page, "Отправка")

        past = QtWidgets.QWidget()
        pl = QVBoxLayout(past)
        pl.setContentsMargins(0, 10, 0, 0)
        self.tblPast = _table(["Когда", "Сервер", "Новых", "Заменено", "Состояние"], 1, "Отправок ещё не было")
        self.tblPast.setSelectionMode(QtWidgets.QTableWidget.SelectionMode.SingleSelection)
        self.tblPast.itemSelectionChanged.connect(self._past_pick)
        pl.addWidget(self.tblPast, 1)
        pr = QHBoxLayout()
        self.lblPast = QLabel("Прежние файлы хранятся на этом компьютере. Откат вернёт их на сервер.")
        self.lblPast.setProperty("role", "muted")
        self.lblPast.setWordWrap(True)
        self.btnOpen = QPushButton("Открыть папку с копией")
        self.btnOpen.setIcon(get_icon("open", size=16))
        self.btnOpen.clicked.connect(self._open_copy)
        self.btnBack = QPushButton("Откатить эту отправку")
        self.btnBack.setIcon(get_icon("undo", size=16))
        self.btnBack.clicked.connect(self._rollback)
        pr.addWidget(self.lblPast, 1)
        pr.addWidget(self.btnOpen)
        pr.addWidget(self.btnBack)
        pl.addLayout(pr)
        self.tabs.addTab(past, "Прошлые отправки")
        foot = QHBoxLayout()
        foot.addStretch(1)
        b_close = QPushButton("Закрыть")
        b_close.clicked.connect(self.accept)
        foot.addWidget(b_close)
        lay.addLayout(foot)
        for w in (self.edHost, self.edUser, self.edRoot, self.edFast):
            w.textChanged.connect(self._stale)
        self.spPort.valueChanged.connect(self._stale)
        self.chkBz.toggled.connect(self._stale)
        self.cbProf.activated.connect(lambda _i: self._load_profile(self.cbProf.currentText()))
        self._fill_profiles()
        self._load_profile(self.cbProf.currentText())
        self._show_past()

    # ---- profiles ----------------------------------------------------------

    def _fill_profiles(self, pick: str = "") -> None:
        self.cbProf.clear()
        self.cbProf.addItems(sorted(self.profiles, key=str.lower) or ["Новый сервер"])
        if pick:
            self.cbProf.setCurrentText(pick)
        self.btnDel.setEnabled(bool(self.profiles))

    def _load_profile(self, name: str) -> None:
        p = self.profiles.get(name)
        if not p:
            return
        self.edHost.setText(str(p.get("host", "")))
        self.spPort.setValue(int(p.get("port", 22)))
        self.edUser.setText(str(p.get("user", "")))
        self.edKey.setText(str(p.get("key_path", "")))
        self.edRoot.setText(str(p.get("remote_root", "")))
        self.edFast.setText(str(p.get("fastdl_root", "")))
        self.chkBz.setChecked(bool(p.get("bz2", True)))
        self.edPass.clear()

    def _write_profiles(self) -> None:
        atomic_write_bytes(self.profiles_file, json.dumps(self.profiles, ensure_ascii=False, indent=1).encode("utf-8"), create_backup=False)

    def _store_profile(self) -> None:
        try:
            t = self.target()
            self.profiles[f"{t.user}@{t.host}"] = {k: getattr(t, k) for k in ("host", "port", "user", "key_path", "remote_root", "fastdl_root", "bz2")}
            self._write_profiles()
        except (ValueError, OSError) as exc:
            QtWidgets.QMessageBox.warning(self, "Сервер не сохранён", friendly_error(exc))
            return
        self._fill_profiles(f"{t.user}@{t.host}")
        self.lblSum.setText("Сервер добавлен в список. Пароль не сохраняется, его нужно вводить каждый раз.")

    def _del_profile(self) -> None:
        name, q = self.cbProf.currentText(), QtWidgets.QMessageBox
        if name in self.profiles and q.question(self, "Удалить сервер", f"Удалить «{name}» из списка? Копии прошлых отправок останутся.") == q.StandardButton.Yes:
            del self.profiles[name]
            self._write_profiles()
            self._fill_profiles()
            self._load_profile(self.cbProf.currentText())

    def _pick_key(self) -> None:
        f, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Закрытый ключ SSH", str(Path.home() / ".ssh"))
        if f:
            self.edKey.setText(f)

    def target(self) -> Target:
        return Target(self.edHost.text(), self.edUser.text(), self.edRoot.text(), self.spPort.value(), self.edKey.text().strip(), self.edFast.text(), self.chkBz.isChecked()).clean()

    # ---- check and upload --------------------------------------------------

    def _stale(self, *_a) -> None:
        if self.plan:
            self.plan = []
            self.tbl.setRowCount(0)
            self.lblSum.setText("Данные изменились. Нажмите «Проверить» ещё раз.")
        if hasattr(self, "btnSend"):
            self.btnSend.setEnabled(False)
            self.btnSend.setText("Отправить")

    def _go(self, title: str, fn, done, err: str, *args) -> None:
        """Run a server job; for a new server show its fingerprint first and repeat."""
        try:
            t = self.target()
        except ValueError as exc:
            QtWidgets.QMessageBox.information(self, "Проверьте данные", friendly_error(exc))
            return
        password = self.edPass.text()

        def finish(res) -> None:
            if isinstance(res, UnknownHost):
                q = QtWidgets.QMessageBox
                if q.question(self, "Первое подключение", f"Программа ещё не подключалась к {res.host}.\n\nОтпечаток ключа сервера:\n{res.fingerprint}\n\n"
                              "Сверьте его с отпечатком у хостера. Если совпадает, подключиться и запомнить?") == q.StandardButton.Yes:
                    trust_host(t, res.key, self.known)
                    self._go(title, fn, done, err, *args)
                return
            done(res)
        run_task(self, title, _guarded(fn), finish, err, t, password, self.known, *args)

    def _check(self) -> None:
        d = self.edLocal.text().strip().strip('"')
        if not d:
            QtWidgets.QMessageBox.information(self, "Проверьте данные", "Выберите папку с файлами, которые нужно отправить.")
            return
        self._go("Сравнение с сервером", run_check, self._checked, "Проверка не выполнена", d)

    def _checked(self, res: dict[str, Any]) -> None:
        self.plan = res["plan"]
        for p in self.plan:
            p["on"] = p["status"] != "same"
        skip = res["skipped"]
        self._skip = (f" Не отправляются {len(skip)}: {skip[0][1]}." if skip else "")
        self._show()

    def _show(self, *_a) -> None:
        if not self.plan:
            return
        self._rows = [p for p in self.plan if self.chkSame.isChecked() or p["status"] != "same"]
        cap = {"new": "Добавится", "changed": "Заменится", "same": "Не изменится"}
        self.tbl.blockSignals(True)
        _fill(self.tbl, [[p["rel"] + (".bz2" if p["packed"] else ""), "FastDL" if p["side"] == "fastdl" else "Сервер", cap[p["status"]], (p["size"], _size(p["size"])), p["note"]]
                         for p in self._rows], [{"new": "green", "changed": "orange", "same": None}[p["status"]] for p in self._rows], 2)
        for r, p in enumerate(self._rows):
            it = self.tbl.item(r, 0)
            if p["status"] != "same":
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if p["on"] else Qt.CheckState.Unchecked)
        self.tbl.blockSignals(False)
        self._count()

    def _count(self) -> None:
        if not self.plan:
            return
        for r, p in enumerate(self._rows):
            if p["status"] != "same" and self.tbl.item(r, 0) is not None:
                p["on"] = self.tbl.item(r, 0).checkState() == Qt.CheckState.Checked
        on = [p for p in self.plan if p["on"]]
        new, chg = sum(p["status"] == "new" for p in on), sum(p["status"] == "changed" for p in on)
        same = sum(p["status"] == "same" for p in self.plan)
        self.btnSend.setEnabled(bool(on))
        self.btnSend.setText(f"Отправить: {len(on)}" if on else "Отправить")
        self.lblSum.setText((f"Добавится {new}, заменится {chg}, всего {_size(sum(p['size'] for p in on))}. Уже одинаковых: {same}." if on else
                             "Отправлять нечего: на сервере такие же файлы." if same == len(self.plan) else "Ничего не отмечено.") + self._skip)

    def _send(self) -> None:
        on, q = [p for p in self.plan if p["on"]], QtWidgets.QMessageBox
        chg = sum(p["status"] == "changed" for p in on)
        text = f"Отправить на {self.edHost.text().strip()} файлов: {len(on)}?\n\n" + (
            f"{chg} из них заменят файлы на сервере. Прежние сохранятся на этом компьютере, их можно вернуть.\n" if chg else "") + "Игроки увидят новые файлы после смены карты."
        if q.question(self, "Отправка на сервер", text) == q.StandardButton.Yes:
            self._go("Отправка на сервер", run_upload, self._sent, "Файлы не отправлены", on, self.history)

    def _sent(self, res: dict[str, Any]) -> None:
        self._show_past()
        self._stale()
        self.lblSum.setText(f"Готово. Отправлено и проверено файлов: {res['uploaded']}, {_size(res['bytes'])}. Смените карту, чтобы сервер взял новые файлы.")

    # ---- history -----------------------------------------------------------

    def _show_past(self) -> None:
        self.past = list_history(self.history)
        cap = {"done": ("Отправлено", "green"), "rolled_back": ("Возвращено", "text3"), "partial": ("Возвращено не всё", "orange"),
               "swapping": ("Прервано, нужен откат", "red"), "started": ("Не завершено", "text3"), "cancelled": ("Отменено, сервер не менялся", "text3"),
               "failed": ("Ошибка, прежние файлы возвращены", "orange")}
        _fill(self.tblPast, [[h["time"], h["target"]["host"], sum(i["status"] == "new" for i in h["items"]), sum(i["status"] == "changed" for i in h["items"]),
                              cap.get(h["state"], (h["state"], None))[0]] for h in self.past], [cap.get(h["state"], ("", None))[1] for h in self.past], 4)
        self._past_pick()

    def _picked(self) -> dict[str, Any] | None:
        rows = self.tblPast.selectionModel().selectedRows()
        return self.past[rows[0].row()] if rows else None

    def _past_pick(self) -> None:
        h = self._picked()
        self.btnOpen.setEnabled(h is not None)
        self.btnBack.setEnabled(h is not None and h["state"] in ("done", "swapping", "partial"))

    def _open_copy(self) -> None:
        h = self._picked()
        if h:
            open_folder_in_file_manager(h["folder"])

    def _rollback(self) -> None:
        h, q = self._picked(), QtWidgets.QMessageBox
        if h is None:
            return
        t = h["target"]
        name = f"{t['user']}@{t['host']}"
        if self.edHost.text().strip() != t["host"] or self.spPort.value() != int(t["port"]):
            self.profiles.setdefault(name, t)
            self._fill_profiles(name)
            self._load_profile(name)
        if not self.edPass.text() and not self.edKey.text().strip():
            self.tabs.setCurrentIndex(0)
            self.edPass.setFocus()
            q.information(self, "Откат", f"Введите пароль для {name} и повторите откат.")
            return
        if q.question(self, "Откат", f"Вернуть на {t['host']} файлы, которые были до {h['time']}?\nНовые файлы этой отправки удалятся.") == q.StandardButton.Yes:
            self._go("Откат", run_rollback, self._rolled, "Откат не выполнен", h["folder"])

    def _rolled(self, res: dict[str, Any]) -> None:
        self._show_past()
        self._stale()
        text = f"Возвращено {res['restored']}, удалено новых {res['removed']}."
        if res["conflicts"]:
            text += f" Не тронуты {len(res['conflicts'])}: их кто-то изменил после отправки. Например, {res['conflicts'][0]}."
        self.lblPast.setText(text + " Смените карту на сервере.")


