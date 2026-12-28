"""v3.9.0 Interactive GUI Dialog: GoldSrc BSP v30 Clipnodes, CSG, MDL Colliders & Model Merger."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from sparta_studio.app_info import friendly_error
from sparta_studio.core.v39_bsp_csg import (
    BspV30Document,
    CONTENTS_EMPTY,
    CONTENTS_SOLID,
    build_mdl_bsp_collider,
    carve_walkable_corridor,
    edit_bsp_clipnodes,
    list_bsp_mdl_entities,
    list_bsp_submodels,
    merge_bsp_models,
    merge_external_bsp_model,
    rebuild_submodel_bsp_hulls,
    render_clipnode_slice_rgba,
    validate_bsp_structure,
)
from sparta_studio.qt_compat import QtCore, QtGui, QtWidgets
from sparta_studio.ui.icons import get_icon
from sparta_studio.ui.kit import StudioDialog

Qt = QtCore.Qt
Signal = QtCore.Signal


class ClipnodeSliceCanvas(QtWidgets.QLabel):
    """Interactive 2D GoldSrc BSP hull cross-section canvas: drag with mouse to pick X/Y box."""

    boxSelected = Signal(float, float, float, float)  # x0, x1, y0, y1 in world units

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(360, 360)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet("background: #0d1117; border: 1px solid #30363d; border-radius: 6px;")
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._bounds: tuple[float, float, float, float] = (-2048.0, 2048.0, -2048.0, 2048.0)
        self._base_pix: QtGui.QPixmap | None = None
        self._drag_start: QtCore.QPoint | None = None
        self._drag_cur: QtCore.QPoint | None = None

    def set_slice(self, rgba: np.ndarray, bounds_xy: tuple[float, float, float, float]) -> None:
        self._bounds = bounds_xy
        h, w, _ = rgba.shape
        buf = np.ascontiguousarray(rgba, dtype=np.uint8)
        fmt = QtGui.QImage.Format.Format_RGBA8888
        img = QtGui.QImage(buf.data, w, h, w * 4, fmt).copy()
        self._base_pix = QtGui.QPixmap.fromImage(img)
        self._redraw()

    def _pixmap_rect(self) -> QtCore.QRect:
        if self._base_pix is None or self._base_pix.isNull():
            return self.rect()
        scaled = self._base_pix.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        x = (self.width() - scaled.width()) // 2
        y = (self.height() - scaled.height()) // 2
        return QtCore.QRect(x, y, scaled.width(), scaled.height())

    def _px_to_world(self, pt: QtCore.QPoint) -> tuple[float, float]:
        rc = self._pixmap_rect()
        x0, x1, y0, y1 = self._bounds
        u = max(0.0, min(1.0, (pt.x() - rc.left()) / max(1, rc.width())))
        v = max(0.0, min(1.0, (pt.y() - rc.top()) / max(1, rc.height())))
        wx = x0 + u * (x1 - x0)
        wy = y1 - v * (y1 - y0)
        return wx, wy

    def _redraw(self) -> None:
        if self._base_pix is None:
            return
        scaled = self._base_pix.scaled(
            self.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation
        )
        if self._drag_start is not None and self._drag_cur is not None:
            rc = self._pixmap_rect()
            p = QtGui.QPainter(scaled)
            pen = QtGui.QPen(QtGui.QColor(246, 196, 83, 240), 2)
            p.setPen(pen)
            p.setBrush(QtGui.QColor(246, 196, 83, 55))
            r = QtCore.QRect(self._drag_start - rc.topLeft(), self._drag_cur - rc.topLeft()).normalized()
            p.drawRect(r)
            p.end()
        self.setPixmap(scaled)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._redraw()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._base_pix is not None:
            self._drag_start = event.pos()
            self._drag_cur = event.pos()
            self._redraw()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_start is not None:
            self._drag_cur = event.pos()
            self._redraw()

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_start is not None and event.button() == Qt.MouseButton.LeftButton:
            p0 = self._px_to_world(self._drag_start)
            p1 = self._px_to_world(event.pos())
            self._drag_start = None
            self._drag_cur = None
            self._redraw()
            if abs(p1[0] - p0[0]) >= 4.0 and abs(p1[1] - p0[1]) >= 4.0:
                self.boxSelected.emit(min(p0[0], p1[0]), max(p0[0], p1[0]), min(p0[1], p1[1]), max(p0[1], p1[1]))


class BspCsgStudioDialog(StudioDialog):
    """Unified GoldSrc BSP v30 Clipnode Editor, MDL Collider Builder, and BSP Model Merger."""

    def __init__(self, parent=None, initial_bsp: str = "", initial_tab: int = 0) -> None:
        super().__init__(parent)
        self.setWindowTitle("BSP Клипноды, CSG и Слияние моделей (GoldSrc BSP v30)")
        self.resize(1040, 740)
        self._doc: BspV30Document | None = None
        self._submodels: list[dict[str, Any]] = []
        self._mdl_entities: list[dict[str, Any]] = []

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # --- Top BSP path bar ---
        top = QtWidgets.QHBoxLayout()
        top.addWidget(QtWidgets.QLabel("Карта .bsp:"))
        self.edBsp = QtWidgets.QLineEdit(initial_bsp)
        top.addWidget(self.edBsp, 1)
        b_pick = QtWidgets.QPushButton("Выбрать…")
        b_pick.setIcon(get_icon("open", size=16))
        b_pick.clicked.connect(self._pick_bsp)
        top.addWidget(b_pick)
        b_val = QtWidgets.QPushButton("Проверить структуру и лимиты BSP")
        b_val.setIcon(get_icon("auditor", size=16))
        b_val.clicked.connect(self._validate_current)
        top.addWidget(b_val)
        root.addLayout(top)

        self.lblSummary = QtWidgets.QLabel("Выберите карту .bsp для анализа нод, клипнод и сабмоделей.")
        self.lblSummary.setProperty("role", "muted")
        root.addWidget(self.lblSummary)

        # --- Main tabs ---
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self._build_clipnode_tab(), "1. Редактор клипнод (Проходы / Барьеры)")
        self.tabs.addTab(self._build_mdl_collider_tab(), "2. Ноды и клипноды для .mdl")
        self.tabs.addTab(self._build_merger_tab(), "3. Слияние BSP-моделей (*N → worldspawn)")
        if 0 <= initial_tab < self.tabs.count():
            self.tabs.setCurrentIndex(initial_tab)
        root.addWidget(self.tabs, 1)

        # --- Output log ---
        self.logBox = QtWidgets.QPlainTextEdit()
        self.logBox.setReadOnly(True)
        self.logBox.setMaximumHeight(110)
        root.addWidget(self.logBox)

        if initial_bsp and Path(initial_bsp).is_file():
            self._load_bsp(initial_bsp)

    # ------------------------------------------------------------------
    # Tab 1: Clipnode Editor (Carve Passage / Add Solid Clip / A->B Tunnel)
    # ------------------------------------------------------------------

    def _build_clipnode_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setSpacing(12)

        # Left: 2D Hull cross-section preview
        left = QtWidgets.QVBoxLayout()
        ctrl = QtWidgets.QHBoxLayout()
        ctrl.addWidget(QtWidgets.QLabel("Халл (Hull):"))
        self.cbSliceHull = QtWidgets.QComboBox()
        self.cbSliceHull.addItem("Hull 1 — Стоящий игрок (32×32×72)", 1)
        self.cbSliceHull.addItem("Hull 3 — Сидящий игрок (32×32×36)", 3)
        self.cbSliceHull.addItem("Hull 2 — Крупный (64×64×64)", 2)
        self.cbSliceHull.addItem("Hull 0 — Визуальные ноды / пули", 0)
        self.cbSliceHull.currentIndexChanged.connect(self._refresh_slice)
        ctrl.addWidget(self.cbSliceHull, 1)

        ctrl.addWidget(QtWidgets.QLabel("Срез Z (высота):"))
        self.spSliceZ = QtWidgets.QDoubleSpinBox()
        self.spSliceZ.setRange(-8192.0, 8192.0)
        self.spSliceZ.setSingleStep(16.0)
        self.spSliceZ.setValue(40.0)
        self.spSliceZ.valueChanged.connect(self._refresh_slice)
        ctrl.addWidget(self.spSliceZ)
        left.addLayout(ctrl)

        self.canvas = ClipnodeSliceCanvas()
        self.canvas.boxSelected.connect(self._on_canvas_box)
        left.addWidget(self.canvas, 1)

        hint = QtWidgets.QLabel("Подсказка: тяните мышью по 2D-срезу, чтобы выделить область прохода или клип-барьера.")
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        left.addWidget(hint)
        lay.addLayout(left, 3)

        # Right: CSG parameters
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(8)

        self.cbClipOp = QtWidgets.QComboBox()
        self.cbClipOp.addItem("Пробить проходимый проход (CSG Вычитание)", "carve_passage")
        self.cbClipOp.addItem("Добавить невидимый клип-барьер (CSG Объединение)", "add_solid_clip")
        self.cbClipOp.addItem("Пробить туннель от точки A до точки B", "corridor_ab")
        right.addWidget(self.cbClipOp)

        form = QtWidgets.QGridLayout()
        self._box_spins: dict[str, QtWidgets.QDoubleSpinBox] = {}
        for row_i, (k_min, k_max, lbl_a, lbl_b, v0, v1) in enumerate((
            ("x0", "x1", "X min / A.x:", "X max / B.x:", -64.0, 64.0),
            ("y0", "y1", "Y min / A.y:", "Y max / B.y:", -64.0, 64.0),
            ("z0", "z1", "Z min / A.z:", "Z max / B.z:", 0.0, 96.0),
        )):
            s0 = QtWidgets.QDoubleSpinBox()
            s0.setRange(-16384.0, 16384.0)
            s0.setValue(v0)
            s0.valueChanged.connect(self._refresh_slice)
            s1 = QtWidgets.QDoubleSpinBox()
            s1.setRange(-16384.0, 16384.0)
            s1.setValue(v1)
            s1.valueChanged.connect(self._refresh_slice)
            self._box_spins[k_min] = s0
            self._box_spins[k_max] = s1
            form.addWidget(QtWidgets.QLabel(lbl_a), row_i, 0)
            form.addWidget(s0, row_i, 1)
            form.addWidget(QtWidgets.QLabel(lbl_b), row_i, 2)
            form.addWidget(s1, row_i, 3)
        right.addLayout(form)

        row_mode = QtWidgets.QHBoxLayout()
        row_mode.addWidget(QtWidgets.QLabel("Режим пробивки:"))
        self.cbCarveMode = QtWidgets.QComboBox()
        self.cbCarveMode.addItem("Проход для игрока (авто-снятие Minkowski-отступа)", "player_tunnel")
        self.cbCarveMode.addItem("Точные координаты центров (Raw Hull Space)", "raw_hull_space")
        row_mode.addWidget(self.cbCarveMode, 1)
        right.addLayout(row_mode)

        row_ax = QtWidgets.QHBoxLayout()
        row_ax.addWidget(QtWidgets.QLabel("Ось прохода:"))
        self.cbPassAxis = QtWidgets.QComboBox()
        self.cbPassAxis.addItem("Авто (по тонкой стороне стены)", "auto")
        self.cbPassAxis.addItem("X", "x")
        self.cbPassAxis.addItem("Y", "y")
        self.cbPassAxis.addItem("Z", "z")
        self.cbPassAxis.addItem("Все оси (X+Y+Z)", "all")
        row_ax.addWidget(self.cbPassAxis, 1)
        right.addLayout(row_ax)

        self.chkClipHull0 = QtWidgets.QCheckBox("Также обновить Hull 0 (пули / лучи / гранаты)")
        self.chkClipHull0.setChecked(True)
        right.addWidget(self.chkClipHull0)

        b_trace = QtWidgets.QPushButton("Проверить проходимость A → B (PM_RecursiveHullCheck)")
        b_trace.setIcon(get_icon("target", size=16))
        b_trace.clicked.connect(self._test_trace_ab)
        right.addWidget(b_trace)

        b_exec = QtWidgets.QPushButton("Выполнить операцию и сохранить .bsp")
        b_exec.setProperty("accent", "sparta")
        b_exec.setIcon(get_icon("save", size=16))
        b_exec.clicked.connect(self._run_clipnode_op)
        right.addWidget(b_exec)

        right.addStretch(1)
        lay.addLayout(right, 2)
        return w

    # ------------------------------------------------------------------
    # Tab 2: MDL -> BSP Nodes & Clipnodes Recovery
    # ------------------------------------------------------------------

    def _build_mdl_collider_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setSpacing(10)

        r_ent = QtWidgets.QHBoxLayout()
        r_ent.addWidget(QtWidgets.QLabel("Взять .mdl-энтити с карты:"))
        self.cbMapMdlEnts = QtWidgets.QComboBox()
        self.cbMapMdlEnts.setProperty("_i18n_skip", True)
        self.cbMapMdlEnts.currentIndexChanged.connect(self._on_pick_map_mdl_ent)
        r_ent.addWidget(self.cbMapMdlEnts, 1)
        lay.addLayout(r_ent)

        r_mdl = QtWidgets.QHBoxLayout()
        r_mdl.addWidget(QtWidgets.QLabel("Файл .mdl:"))
        self.edMdlPath = QtWidgets.QLineEdit()
        r_mdl.addWidget(self.edMdlPath, 1)
        b_m = QtWidgets.QPushButton("Выбрать…")
        b_m.setIcon(get_icon("open", size=16))
        b_m.clicked.connect(self._pick_mdl)
        r_mdl.addWidget(b_m)
        lay.addLayout(r_mdl)

        grid = QtWidgets.QGridLayout()
        self._mdl_spins: dict[str, QtWidgets.QDoubleSpinBox] = {}
        for row_i, specs in enumerate((
            (("ox", "Origin X:", 0.0), ("oy", "Origin Y:", 0.0), ("oz", "Origin Z:", 0.0)),
            (("ap", "Pitch:", 0.0), ("ay", "Yaw:", 0.0), ("ar", "Roll:", 0.0)),
        )):
            for col_i, (key, cap, val) in enumerate(specs):
                grid.addWidget(QtWidgets.QLabel(cap), row_i, col_i * 2)
                sp = QtWidgets.QDoubleSpinBox()
                sp.setRange(-16384.0, 16384.0)
                sp.setValue(val)
                self._mdl_spins[key] = sp
                grid.addWidget(sp, row_i, col_i * 2 + 1)
        lay.addLayout(grid)

        r_dec = QtWidgets.QHBoxLayout()
        r_dec.addWidget(QtWidgets.QLabel("Разбиение геометрии:"))
        self.cbMdlDecomp = QtWidgets.QComboBox()
        self.cbMdlDecomp.addItem("Выпуклая оболочка (Convex Hull + Bevel-плоскости)", "convex_hull")
        self.cbMdlDecomp.addItem("По частям / мешам (сохраняет проёмы и арки)", "per_bodypart")
        self.cbMdlDecomp.addItem("Простой бокс (AABB — минимум клипнод)", "aabb")
        r_dec.addWidget(self.cbMdlDecomp, 1)
        lay.addLayout(r_dec)

        r_plc = QtWidgets.QHBoxLayout()
        r_plc.addWidget(QtWidgets.QLabel("Куда записать коллизию:"))
        self.cbMdlMode = QtWidgets.QComboBox()
        self.cbMdlMode.addItem("Впечь прямо в worldspawn (*0) — 0 лишних entity", "bake_into_worldspawn")
        self.cbMdlMode.addItem("Создать новую сабмодель *N + невидимый func_wall", "new_submodel_func_wall")
        self.cbMdlMode.addItem("Пересобрать халлы существующей сабмодели *N", "rebuild_existing_submodel")
        r_plc.addWidget(self.cbMdlMode, 1)
        self.spMdlTargetIdx = QtWidgets.QSpinBox()
        self.spMdlTargetIdx.setRange(1, 399)
        self.spMdlTargetIdx.setPrefix("*")
        r_plc.addWidget(self.spMdlTargetIdx)
        lay.addLayout(r_plc)

        self.chkMdlHull0 = QtWidgets.QCheckBox("Также обновить Hull 0 (пули / лучи / гранаты)")
        self.chkMdlHull0.setChecked(True)
        lay.addWidget(self.chkMdlHull0)

        row_btns = QtWidgets.QHBoxLayout()
        b_build = QtWidgets.QPushButton("Построить ноды/клипноды из .mdl и сохранить .bsp")
        b_build.setProperty("accent", "sparta")
        b_build.setIcon(get_icon("save", size=16))
        b_build.clicked.connect(self._run_mdl_collider)
        row_btns.addWidget(b_build, 2)

        b_reb = QtWidgets.QPushButton("Пересобрать Hull 0–3 выбранной сабмодели *N по её граням")
        b_reb.setIcon(get_icon("refresh", size=16))
        b_reb.clicked.connect(self._run_rebuild_submodel)
        row_btns.addWidget(b_reb, 1)
        lay.addLayout(row_btns)
        lay.addStretch(1)
        return w

    # ------------------------------------------------------------------
    # Tab 3: Merge BSP Models (*N -> worldspawn / *A + *B / External BSP)
    # ------------------------------------------------------------------

    def _build_merger_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setSpacing(8)

        self.tblModels = QtWidgets.QTableWidget(0, 5)
        self.tblModels.setHorizontalHeaderLabels(["Модель", "Класс / Entity", "Грани", "Размер (X×Y×Z)", "Headnodes [0..3]"])
        self.tblModels.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.tblModels.setEditTriggers(QtWidgets.QTableWidget.EditTrigger.NoEditTriggers)
        self.tblModels.setSelectionBehavior(QtWidgets.QTableWidget.SelectionBehavior.SelectRows)
        self.tblModels.verticalHeader().setVisible(False)
        lay.addWidget(self.tblModels, 1)

        r_src = QtWidgets.QHBoxLayout()
        r_src.addWidget(QtWidgets.QLabel("Источник слияния:"))
        self.cbMergeSrcKind = QtWidgets.QComboBox()
        self.cbMergeSrcKind.addItem("Сабмодель внутри этой карты (*N)", "internal")
        self.cbMergeSrcKind.addItem("Модель из другого файла .bsp", "external")
        self.cbMergeSrcKind.currentIndexChanged.connect(self._sync_merge_ui)
        r_src.addWidget(self.cbMergeSrcKind, 1)
        lay.addLayout(r_src)

        self._extWidget = QtWidgets.QWidget()
        ext_lay = QtWidgets.QHBoxLayout(self._extWidget)
        ext_lay.setContentsMargins(0, 0, 0, 0)
        ext_lay.addWidget(QtWidgets.QLabel("Внешний файл .bsp:"))
        self.edExtBsp = QtWidgets.QLineEdit()
        ext_lay.addWidget(self.edExtBsp, 1)
        b_ext = QtWidgets.QPushButton("Выбрать…")
        b_ext.setIcon(get_icon("open", size=16))
        b_ext.clicked.connect(self._pick_ext_bsp)
        ext_lay.addWidget(b_ext)
        self._ext_off: list[QtWidgets.QDoubleSpinBox] = []
        for ax in ("dX:", "dY:", "dZ:"):
            ext_lay.addWidget(QtWidgets.QLabel(ax))
            sp = QtWidgets.QDoubleSpinBox()
            sp.setRange(-16384.0, 16384.0)
            self._ext_off.append(sp)
            ext_lay.addWidget(sp)
        lay.addWidget(self._extWidget)
        self._extWidget.setVisible(False)

        r_idx = QtWidgets.QHBoxLayout()
        r_idx.addWidget(QtWidgets.QLabel("Исходная модель:"))
        self.spMergeSrc = QtWidgets.QSpinBox()
        self.spMergeSrc.setRange(0, 399)
        self.spMergeSrc.setValue(1)
        self.spMergeSrc.setPrefix("*")
        r_idx.addWidget(self.spMergeSrc)

        r_idx.addWidget(QtWidgets.QLabel("Целевая модель:"))
        self.cbMergeTarget = QtWidgets.QComboBox()
        self.cbMergeTarget.addItem("worldspawn (*0) — впечь прямо в мир + пересчитать PVS", 0)
        self.cbMergeTarget.addItem("Новая сабмодель (*N) + func_wall", -1)
        r_idx.addWidget(self.cbMergeTarget, 1)
        lay.addLayout(r_idx)

        opts = QtWidgets.QHBoxLayout()
        self.chkMergeClip = QtWidgets.QCheckBox("Объединять клипноды коллизии (Hull 1/2/3)")
        self.chkMergeClip.setChecked(True)
        self.chkRemoveEnt = QtWidgets.QCheckBox("Удалить старую entity слитой сабмодели")
        self.chkRemoveEnt.setChecked(True)
        opts.addWidget(self.chkMergeClip)
        opts.addWidget(self.chkRemoveEnt)
        opts.addStretch(1)
        lay.addLayout(opts)

        b_merge = QtWidgets.QPushButton("Объединить модели и сохранить .bsp")
        b_merge.setProperty("accent", "sparta")
        b_merge.setIcon(get_icon("merge", size=16))
        b_merge.clicked.connect(self._run_merge_models)
        lay.addWidget(b_merge)
        return w

    # ------------------------------------------------------------------
    # Data Loading & Interactive Handlers
    # ------------------------------------------------------------------

    def _log(self, msg: str) -> None:
        self.logBox.appendPlainText(msg)

    def _pick_bsp(self) -> None:
        f, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Открыть карту GoldSrc .bsp", "", "GoldSrc BSP (*.bsp *.BSP)")
        if f:
            self.edBsp.setText(f)
            self._load_bsp(f)

    def _pick_mdl(self) -> None:
        f, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Выбрать модель GoldSrc .mdl", "", "GoldSrc MDL (*.mdl *.MDL)")
        if f:
            self.edMdlPath.setText(f)

    def _pick_ext_bsp(self) -> None:
        f, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Выбрать внешний .bsp источник", "", "GoldSrc BSP (*.bsp *.BSP)")
        if f:
            self.edExtBsp.setText(f)

    def _sync_merge_ui(self) -> None:
        is_ext = self.cbMergeSrcKind.currentData() == "external"
        self._extWidget.setVisible(is_ext)
        self.chkRemoveEnt.setEnabled(not is_ext)

    def _load_bsp(self, path: str) -> None:
        try:
            self._doc = BspV30Document.from_file(path)
            val = validate_bsp_structure(self._doc)
            c = val["counts"]
            self.lblSummary.setText(
                f"{Path(path).name}: models={c['models']} | planes={c['planes']} | "
                f"nodes={c['nodes']} | clipnodes={c['clipnodes']} | visleafs={c['visleafs']} | valid={val['valid']}"
            )
            self._submodels = list_bsp_submodels(path)
            self._mdl_entities = list_bsp_mdl_entities(path)

            # Populate submodel table & target combo
            self.tblModels.setRowCount(len(self._submodels))
            self.cbMergeTarget.clear()
            self.cbMergeTarget.addItem("worldspawn (*0) — впечь прямо в мир + пересчитать PVS", 0)
            self.cbMergeTarget.addItem("Новая сабмодель (*N) + func_wall", -1)
            for row_i, s in enumerate(self._submodels):
                self.tblModels.setItem(row_i, 0, QtWidgets.QTableWidgetItem(s["tag"]))
                self.tblModels.setItem(row_i, 1, QtWidgets.QTableWidgetItem(s["classname"]))
                self.tblModels.setItem(row_i, 2, QtWidgets.QTableWidgetItem(str(s["numfaces"])))
                sz = s["size"]
                self.tblModels.setItem(row_i, 3, QtWidgets.QTableWidgetItem(f"{sz[0]:.0f}×{sz[1]:.0f}×{sz[2]:.0f}"))
                self.tblModels.setItem(row_i, 4, QtWidgets.QTableWidgetItem(str(s["headnode"])))
                if s["model_idx"] >= 1:
                    self.cbMergeTarget.addItem(f"{s['tag']} ({s['classname']}, {s['numfaces']} faces)", s["model_idx"])

            # Populate MDL entities combo
            self.cbMapMdlEnts.clear()
            self.cbMapMdlEnts.addItem("— Ввести вручную / выбрать файл .mdl —", None)
            for e in self._mdl_entities:
                self.cbMapMdlEnts.addItem(
                    f"{e['classname']} | {e['model']} @ {e['origin']}", e
                )

            # Set slice Z to midpoint of worldspawn
            if self._doc.models:
                m0 = self._doc.models[0]
                self.spSliceZ.blockSignals(True)
                self.spSliceZ.setValue(round(0.5 * (m0.mins[2] + m0.maxs[2]), 1))
                self.spSliceZ.blockSignals(False)
            self._refresh_slice()
            self._log(f"Загружена карта: {path} (valid={val['valid']})")
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Ошибка", friendly_error(exc))

    def _on_pick_map_mdl_ent(self) -> None:
        ent = self.cbMapMdlEnts.currentData()
        if not isinstance(ent, dict):
            return
        ox, oy, oz = ent["origin"]
        ap, ay, ar = ent["angles"]
        self._mdl_spins["ox"].setValue(ox)
        self._mdl_spins["oy"].setValue(oy)
        self._mdl_spins["oz"].setValue(oz)
        self._mdl_spins["ap"].setValue(ap)
        self._mdl_spins["ay"].setValue(ay)
        self._mdl_spins["ar"].setValue(ar)
        # Try resolving relative models/... path from BSP parent (cstrike/)
        bsp_p = Path(self.edBsp.text().strip())
        cand = bsp_p.parent.parent / ent["model"]
        if cand.is_file():
            self.edMdlPath.setText(str(cand))

    def _on_canvas_box(self, x0: float, x1: float, y0: float, y1: float) -> None:
        z = self.spSliceZ.value()
        for k, v in (("x0", x0), ("x1", x1), ("y0", y0), ("y1", y1), ("z0", z - 40.0), ("z1", z + 40.0)):
            self._box_spins[k].blockSignals(True)
            self._box_spins[k].setValue(round(v, 1))
            self._box_spins[k].blockSignals(False)
        self._refresh_slice()

    def _refresh_slice(self) -> None:
        if self._doc is None:
            return
        hull_idx = int(self.cbSliceHull.currentData() or 0)
        z = float(self.spSliceZ.value())
        bx0 = self._box_spins["x0"].value()
        bx1 = self._box_spins["x1"].value()
        by0 = self._box_spins["y0"].value()
        by1 = self._box_spins["y1"].value()
        op = str(self.cbClipOp.currentData() or "carve_passage")
        col = (64, 224, 144, 110) if op != "add_solid_clip" else (255, 168, 48, 120)
        rgba, bounds = render_clipnode_slice_rgba(
            self._doc,
            model_idx=0,
            hull_idx=hull_idx,
            z_level=z,
            width=360,
            height=360,
            highlight_boxes=[((bx0, bx1, by0, by1), col)],
        )
        self.canvas.set_slice(rgba, bounds)

    def _validate_current(self) -> None:
        if self._doc is None:
            return
        val = validate_bsp_structure(self._doc)
        self._log(f"[VALIDATE] valid={val['valid']} counts={val['counts']} errors={val['errors']} warnings={val['warnings']}")

    def _ask_save_bsp(self, suffix: str) -> str:
        src = Path(self.edBsp.text().strip())
        default = str(src.with_name(f"{src.stem}_{suffix}.bsp"))
        out, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Сохранить .bsp", default, "GoldSrc BSP (*.bsp)")
        return out

    def _test_trace_ab(self) -> None:
        if self._doc is None:
            return
        pa = (self._box_spins["x0"].value(), self._box_spins["y0"].value(), self._box_spins["z0"].value())
        pb = (self._box_spins["x1"].value(), self._box_spins["y1"].value(), self._box_spins["z1"].value())
        t1 = self._doc.hull_trace_line(0, 1, pa, pb)
        t3 = self._doc.hull_trace_line(0, 3, pa, pb)
        self._log(f"[TRACE A->B] Hull1(stand) hit={t1['hit']} frac={t1['fraction']:.3f} | Hull3(crouch) hit={t3['hit']} frac={t3['fraction']:.3f}")

    def _run_clipnode_op(self) -> None:
        bsp = self.edBsp.text().strip()
        if not bsp or not Path(bsp).is_file():
            return
        op = str(self.cbClipOp.currentData())
        out = self._ask_save_bsp("csg")
        if not out:
            return
        try:
            bmin = (self._box_spins["x0"].value(), self._box_spins["y0"].value(), self._box_spins["z0"].value())
            bmax = (self._box_spins["x1"].value(), self._box_spins["y1"].value(), self._box_spins["z1"].value())
            if op == "corridor_ab":
                res = carve_walkable_corridor(
                    bsp, out, bmin, bmax, also_edit_hull0=self.chkClipHull0.isChecked()
                )
            else:
                res = edit_bsp_clipnodes(
                    bsp,
                    out,
                    operation=op,
                    bmin=bmin,
                    bmax=bmax,
                    carve_mode=str(self.cbCarveMode.currentData()),
                    pass_axis=str(self.cbPassAxis.currentData()),
                    also_edit_hull0=self.chkClipHull0.isChecked(),
                )
            self._log(f"[OK] {op} -> {out} | +clipnodes={res.get('added_clipnodes')} | valid={res['validation']['valid']}")
            self.edBsp.setText(out)
            self._load_bsp(out)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Ошибка", friendly_error(exc))

    def _run_mdl_collider(self) -> None:
        bsp = self.edBsp.text().strip()
        mdl = self.edMdlPath.text().strip()
        if not bsp or not mdl:
            return
        out = self._ask_save_bsp("mdl_clip")
        if not out:
            return
        try:
            res = build_mdl_bsp_collider(
                bsp,
                mdl,
                out,
                origin=(self._mdl_spins["ox"].value(), self._mdl_spins["oy"].value(), self._mdl_spins["oz"].value()),
                angles_deg=(self._mdl_spins["ap"].value(), self._mdl_spins["ay"].value(), self._mdl_spins["ar"].value()),
                decomposition=str(self.cbMdlDecomp.currentData()),
                mode=str(self.cbMdlMode.currentData()),
                target_model_idx=int(self.spMdlTargetIdx.value()),
                also_build_hull0=self.chkMdlHull0.isChecked(),
            )
            self._log(f"[OK] MDL collider ({res['mode']}, parts={res['convex_parts']}) -> {out} | +clip={res['added_clipnodes']}")
            self.edBsp.setText(out)
            self._load_bsp(out)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Ошибка", friendly_error(exc))

    def _run_rebuild_submodel(self) -> None:
        bsp = self.edBsp.text().strip()
        if not bsp:
            return
        out = self._ask_save_bsp("rebuilt")
        if not out:
            return
        try:
            res = rebuild_submodel_bsp_hulls(bsp, out, model_idx=int(self.spMdlTargetIdx.value()))
            self._log(f"[OK] Rebuilt *{res['model_idx']} hulls -> {out} | headnodes={res['rebuilt_headnodes']}")
            self.edBsp.setText(out)
            self._load_bsp(out)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Ошибка", friendly_error(exc))

    def _run_merge_models(self) -> None:
        bsp = self.edBsp.text().strip()
        if not bsp:
            return
        out = self._ask_save_bsp("merged")
        if not out:
            return
        try:
            src_idx = int(self.spMergeSrc.value())
            tgt_idx = int(self.cbMergeTarget.currentData())
            if self.cbMergeSrcKind.currentData() == "external":
                ext_bsp = self.edExtBsp.text().strip()
                off = tuple(sp.value() for sp in self._ext_off)
                res = merge_external_bsp_model(
                    bsp,
                    ext_bsp,
                    out,
                    source_model_idx=src_idx,
                    target_model_idx=tgt_idx,
                    offset=off,
                    merge_clipnodes=self.chkMergeClip.isChecked(),
                )
            else:
                if tgt_idx < 0:
                    tgt_idx = 0
                res = merge_bsp_models(
                    bsp,
                    out,
                    source_model_idx=src_idx,
                    target_model_idx=tgt_idx,
                    merge_clipnodes=self.chkMergeClip.isChecked(),
                    remove_source_entity=self.chkRemoveEnt.isChecked(),
                )
            self._log(
                f"[OK] Merged *{src_idx} -> *{res['target_model_idx']} | faces={res['merged_faces']} "
                f"+visleafs={res['added_visleafs']} +clip={res['added_clipnodes']} valid={res['validation']['valid']}"
            )
            self.edBsp.setText(out)
            self._load_bsp(out)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Ошибка", friendly_error(exc))
