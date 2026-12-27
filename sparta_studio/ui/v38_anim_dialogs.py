"""v3.8.0 animation windows: key-frame editor with rotation rings, check of a model on all animations, cloth movement."""

from __future__ import annotations

import copy
import dataclasses
import math
import shutil
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from sparta_studio.app_info import friendly_error
from sparta_studio.core.mdl_binary_edit import clean_mdl_name, ensure_self_contained
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.v38_anim_core import bind_pose, decode_poses
from sparta_studio.core.v38_anim_editor import MAX_FRAMES, MOTIONS, WHOLE, AnimEdit
from sparta_studio.core.v38_pose_check import check_all_poses, game_poses, stretched_triangles
from sparta_studio.core.v38_sway import PRESETS, WAYS, apply_sway, list_pieces, sway_sequences
from sparta_studio.qt_compat import QtCore, QtGui, QtWidgets, qt_event_pos
from sparta_studio.theme import token
from sparta_studio.ui.gl_viewport import GL, GoldSrcGLViewport
from sparta_studio.ui.icons import get_icon
from sparta_studio.ui.kit import PresetBar, StudioDialog, menu_button
from sparta_studio.ui.v30_dialogs import _step_banner
from sparta_studio.ui.worker import StudioWorker

Qt = QtCore.Qt
Signal = QtCore.Signal
QHBoxLayout, QVBoxLayout, QLabel, QPushButton = QtWidgets.QHBoxLayout, QtWidgets.QVBoxLayout, QtWidgets.QLabel, QtWidgets.QPushButton
AXES = (np.array([1.0, 0, 0]), np.array([0, 1.0, 0]), np.array([0, 0, 1.0]))
AXIS_RGB = ((0.95, 0.35, 0.35), (0.35, 0.85, 0.5), (0.4, 0.62, 1.0))
AXIS_TOKEN = ("red", "green", "blue")


def run_task(parent, title: str, fn, on_ok, err_title: str, *args, cancel: bool = True, on_fail=None, **kwargs) -> None:
    """Run ``fn`` in the background with a progress window; ``fn`` takes ``progress_cb`` and ``cancel_event``."""
    box = QtWidgets.QProgressDialog(title, "Отменить" if cancel else None, 0, 0, parent)
    box.setWindowTitle("SPARTA 3D Model Studio PRO")
    box.setWindowModality(Qt.WindowModality.WindowModal)
    box.setMinimumWidth(420)
    box.setAutoClose(False)
    box.setAutoReset(False)
    if not cancel:
        box.setCancelButton(None)
    box.setMinimumDuration(250)
    w = StudioWorker(fn, *args, pass_controls=True, **kwargs)
    # An earlier task may still be leaving its thread: Qt aborts if a running QThread is destroyed
    parent._old_tasks = [t for t in getattr(parent, "_old_tasks", []) if t.isRunning()] + [w]
    parent._task, parent._task_box = w, box

    def step(cur: int, total: int, msg: str) -> None:
        if box.wasCanceled():
            return
        box.setRange(0, total)
        box.setValue(cur)
        box.setLabelText(f"{title}\n{msg[-70:]}")

    def finish(call, value) -> None:
        box.close()
        try:
            call(value)
        except Exception as exc:       # noqa: BLE001  a window must survive a bad result
            QtWidgets.QMessageBox.critical(parent, err_title, friendly_error(exc))
    w.progress.connect(step)
    box.canceled.connect(w.cancel)
    w.finishedOk.connect(lambda r: finish(on_ok, r))
    w.failed.connect(lambda m: finish(on_fail or (lambda t: QtWidgets.QMessageBox.critical(parent, err_title, t[:1500])), m))
    w.start()


def _spin(lo: float, hi: float, step: float, suffix: str, decimals: int = 1) -> QtWidgets.QDoubleSpinBox:
    s = QtWidgets.QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setSingleStep(step)
    s.setDecimals(decimals)
    s.setSuffix(suffix)
    s.setKeyboardTracking(False)
    return s


def _short(joint: str) -> str:
    return joint.replace("Bip01 ", "")


def _save_as(parent, title: str, src: Path, tail: str) -> str:
    out, _ = QtWidgets.QFileDialog.getSaveFileName(parent, title, str(src.with_name(f"{src.stem}_{tail}.mdl")), "CS 1.6 MDL (*.mdl)")
    return out


# ===========================================================================
# 3D window with poses, bones and handles
# ===========================================================================

class PoseViewport(GoldSrcGLViewport):
    """Shows given poses instead of the ones stored in the file and lets the user turn or move the chosen bone."""

    bonePicked = Signal(int)
    dragStarted = Signal()
    turned = Signal(int, float)         # axis 0..2, angle in radians since the last event
    moved = Signal(int, float)          # axis 0..2, units

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.tool = ""                  # "" | "turn" | "move"
        self.bone = WHOLE
        self.pivot = np.zeros(3)
        self.red_tris: np.ndarray | None = None
        self.gold_tris: np.ndarray | None = None
        self.anim_playing = False
        self._hot = -1
        self._grab: tuple[int, np.ndarray, float] | None = None
        self.setMinimumSize(320, 300)

    def show_poses(self, mdl: MdlModel, poses: np.ndarray, fps: float = 30.0, keep_camera: bool = False) -> None:
        """New model or a new animation: the slot gets a copy of the model with one sequence made of ``poses``."""
        seq = copy.copy(mdl.sequences[0]) if mdl.sequences else None
        if seq is None:
            self.set_primary_model(mdl, keep_camera)
            return
        seq.frames, seq.numframes, seq.fps, seq.events, seq.index = np.asarray(poses, dtype=np.float32), len(poses), float(fps), [], 0
        self.set_primary_model(dataclasses.replace(mdl, sequences=[seq]), keep_camera)

    def update_poses(self, poses: np.ndarray, fps: float | None = None) -> None:
        if self.primary is None or not self.primary.mdl.sequences:
            return
        seq = self.primary.mdl.sequences[0]
        seq.frames, seq.numframes = np.asarray(poses, dtype=np.float32), len(poses)
        if fps:
            seq.fps = float(fps)
        self.primary.anim_frame = min(self.primary.anim_frame, len(poses) - 1)
        self.update()

    @property
    def frame(self) -> int:
        return int(self.primary.anim_frame) if self.primary else 0

    # ---- projection --------------------------------------------------------

    def _screen(self, pts: np.ndarray) -> np.ndarray:
        """World (N, 3) -> widget pixels (N, 2); points behind the camera become NaN."""
        proj, view, _eye = self._compute_camera(max(0.2, self.width() / max(1, self.height())))
        p = np.concatenate([np.asarray(pts, dtype=np.float64), np.ones((len(pts), 1))], axis=1) @ (proj @ view).T
        w = np.where(p[:, 3] > 1e-4, p[:, 3], np.nan)
        return np.stack([(p[:, 0] / w * 0.5 + 0.5) * self.width(), (0.5 - p[:, 1] / w * 0.5) * self.height()], axis=1)

    def _size(self) -> float:
        _p, _v, eye = self._compute_camera(1.0)
        d = float(np.linalg.norm(np.asarray(eye, dtype=np.float64) - self.pivot))
        return max(0.3, d * math.tan(math.radians(self.fov_deg) * 0.5) * 0.30)

    def _handle(self, axis: int) -> np.ndarray:
        """Ring or arrow of one axis as a polyline."""
        r = self._size()
        if self.tool == "move":
            a = AXES[axis] * r * 1.25
            side = AXES[(axis + 1) % 3] * r * 0.09
            return self.pivot + np.array([np.zeros(3), a, a * 0.86 + side, a, a * 0.86 - side])
        t = np.linspace(0, 2 * np.pi, 65)
        u, v = AXES[(axis + 1) % 3], AXES[(axis + 2) % 3]
        return self.pivot + r * (np.cos(t)[:, None] * u + np.sin(t)[:, None] * v)

    def _hit(self, x: float, y: float) -> tuple[int, np.ndarray, float] | None:
        """(axis, screen direction, pixels per radian or unit) of the handle under the mouse."""
        if not self.tool or self.primary is None:
            return None
        best, res = 9.0, None
        for ax in range(3):
            s = self._screen(self._handle(ax))
            a, b = s[:-1], s[1:]
            if self.tool == "move":
                a, b = s[:1], s[1:2]
            d = b - a
            ln = np.maximum((d * d).sum(axis=1), 1e-9)
            t = np.clip(((np.array([x, y]) - a) * d).sum(axis=1) / ln, 0, 1)
            dist = np.linalg.norm(a + d * t[:, None] - (x, y), axis=1)
            if not np.isfinite(dist).any():
                continue
            k = int(np.nanargmin(dist))
            if dist[k] < best:
                px = float(np.sqrt(ln[k]))
                unit = self._size() * 1.25 if self.tool == "move" else 2 * np.pi / 64
                if px / unit < 1e-3:
                    continue
                best, res = float(dist[k]), (ax, d[k] / px, px / unit)
        return res

    # ---- mouse -------------------------------------------------------------

    def mousePressEvent(self, e) -> None:
        pos = qt_event_pos(e)
        if e.button() == Qt.MouseButton.LeftButton and self.tool and not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            hit = self._hit(pos.x(), pos.y())
            if hit is not None:
                self._grab, self._last_pos = hit, (pos.x(), pos.y())
                self.dragStarted.emit()
                return
            if self.show_bones and self.primary is not None:
                s = self._screen(self.primary.bone_mats[:, :, 3])
                d = np.linalg.norm(s - (pos.x(), pos.y()), axis=1)
                if np.isfinite(d).any() and np.nanmin(d) < 9:
                    self.bonePicked.emit(int(np.nanargmin(d)))
                    return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        pos = qt_event_pos(e)
        if self._grab is not None:
            ax, way, scale = self._grab
            step = float(np.dot((pos.x() - self._last_pos[0], pos.y() - self._last_pos[1]), way)) / scale
            self._last_pos = (pos.x(), pos.y())
            if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                step *= 0.2
            (self.moved if self.tool == "move" else self.turned).emit(ax, step)
            return
        if not self._dragging and self.tool:
            hit = self._hit(pos.x(), pos.y())
            hot = -1 if hit is None else hit[0]
            if hot != self._hot:
                self._hot = hot
                self.setCursor(Qt.CursorShape.SizeAllCursor if hot >= 0 else Qt.CursorShape.ArrowCursor)
                self.update()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        self._grab = None
        super().mouseReleaseEvent(e)

    # ---- drawing -----------------------------------------------------------

    def _draw_slot(self, slot, proj, view, eye, **kw) -> None:
        super()._draw_slot(slot, proj, view, eye, **kw)
        if slot is not self.primary:
            return
        mvp = proj @ view
        GL.glDisable(GL.GL_DEPTH_TEST)
        for tris, rgb in ((self.gold_tris, (0.96, 0.75, 0.3)), (self.red_tris, (1.0, 0.25, 0.25))):
            if tris is not None and len(tris):
                seg = np.asarray(tris, dtype=np.float32)[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 3)
                self._draw_colored_lines(np.concatenate([seg, np.tile(np.array(rgb, dtype=np.float32), (len(seg), 1))], axis=1).ravel(), mvp, 0.95)
        if self.tool:
            for ax in range(3):
                line = self._handle(ax).astype(np.float32)
                seg = np.stack([line[:-1], line[1:]], axis=1).reshape(-1, 3)
                active = ax == (self._grab[0] if self._grab else self._hot)
                rgb = (1.0, 0.86, 0.35) if active else AXIS_RGB[ax]
                self._draw_colored_lines(np.concatenate([seg, np.tile(np.array(rgb, dtype=np.float32), (len(seg), 1))], axis=1).ravel(), mvp, 1.0)
        GL.glEnable(GL.GL_DEPTH_TEST)


# ===========================================================================
# Timeline
# ===========================================================================

class Timeline(QtWidgets.QWidget):
    """Frames with key marks: gold for the chosen bone, grey for the others. Click or drag to move along the time."""

    frameChosen = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.frames, self.frame, self.own, self.other, self.marks = 1, 0, [], [], []
        self.setMinimumHeight(56)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Шкала кадров")
        self.setToolTip("Щёлкните по кадру. Стрелки ← → — соседний кадр. Ромб — ключ.")

    def set_state(self, frames: int, frame: int, own: list[int], other: list[int]) -> None:
        self.frames, self.frame, self.own, self.other = max(1, frames), frame, own, other
        self.update()

    def _x(self, f: float) -> float:
        return 16 + (self.width() - 32) * f / max(1, self.frames - 1)

    def _at(self, x: float) -> int:
        return max(0, min(self.frames - 1, round((x - 16) / max(1.0, self.width() - 32) * (self.frames - 1))))

    def mousePressEvent(self, e) -> None:
        self.setFocus()
        self.frameChosen.emit(self._at(qt_event_pos(e).x()))

    def mouseMoveEvent(self, e) -> None:
        if e.buttons() & Qt.MouseButton.LeftButton:
            self.frameChosen.emit(self._at(qt_event_pos(e).x()))

    def keyPressEvent(self, e) -> None:
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(e.key())
        if step is None:
            super().keyPressEvent(e)
            return
        self.frameChosen.emit(max(0, min(self.frames - 1, self.frame + step)))

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        p.setPen(QtGui.QPen(QtGui.QColor(token("primary" if self.hasFocus() else "border")), 1))
        p.setBrush(QtGui.QColor(token("field")))
        p.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        small = QtGui.QFont(self.font())
        small.setPointSizeF(max(7.5, self.font().pointSizeF() - 1))
        p.setFont(small)
        room = (self.width() - 32) / max(1, self.frames - 1)
        label = next((n for n in (1, 2, 5, 10, 20, 50, 100, 200) if n * room >= 34), 200)
        for f in range(self.frames):
            big = f % label == 0
            if not big and room < 4:
                continue
            x = self._x(f)
            p.setPen(QtGui.QColor(token("border_strong" if big else "border")))
            p.drawLine(QtCore.QPointF(x, 20), QtCore.QPointF(x, 27 if big else 24))
            if big:
                p.setPen(QtGui.QColor(token("text3")))
                p.drawText(QtCore.QRectF(x - 20, 3, 40, 15), int(Qt.AlignmentFlag.AlignCenter), str(f))
        p.setPen(QtGui.QPen(QtGui.QColor(token("border_strong")), 1))
        p.drawLine(QtCore.QPointF(self._x(0), 39), QtCore.QPointF(self._x(self.frames - 1), 39))
        for keys, color, r in ((self.other, "text3", 4.0), (self.own, "primary", 6.0)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(token(color)))
            for f in keys:
                x = self._x(f)
                p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x, 39 - r), QtCore.QPointF(x + r, 39), QtCore.QPointF(x, 39 + r), QtCore.QPointF(x - r, 39)]))
        x = self._x(self.frame)
        p.setPen(QtGui.QPen(QtGui.QColor(token("accent_text")), 2))
        p.drawLine(QtCore.QPointF(x, 18), QtCore.QPointF(x, self.height() - 5))


# ===========================================================================
# 1. Key-frame editor
# ===========================================================================

class NewAnimDialog(StudioDialog):
    """Name and source of a new animation."""

    def __init__(self, mdl: MdlModel, seq: int, frame: int, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Новая анимация")
        self.resize(460, 10)
        self._taken = {s.label.lower() for s in mdl.sequences}
        lay = QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        self.edName = QtWidgets.QLineEdit()
        self.edName.setPlaceholderText("Латиницей, например inspect")
        self.cbFrom = QtWidgets.QComboBox()
        self.cbFrom.addItem(f"Из текущей позы: {mdl.sequences[seq].label}, кадр {frame}", (seq, frame))
        self.cbFrom.addItem(f"Копия движения: {mdl.sequences[seq].label}", (seq, None))
        self.cbMotion = QtWidgets.QComboBox()
        self.cbMotion.addItem("Без движения, ключи поставлю сам", "")
        for key, (title, _k) in MOTIONS.items():
            self.cbMotion.addItem(title, key)
        self.spFrames = QtWidgets.QSpinBox()
        self.spFrames.setRange(8, MAX_FRAMES)
        self.spFrames.setValue(45)
        self.spFps = _spin(1, 120, 1, " к/с", 0)
        self.spFps.setValue(30)
        self.chkLoop = QtWidgets.QCheckBox("Повторять по кругу")
        for title, w in (("Имя", self.edName), ("Начать", self.cbFrom), ("Движение", self.cbMotion), ("Кадров", self.spFrames), ("Скорость", self.spFps), ("", self.chkLoop)):
            form.addRow(title, w)
        lay.addLayout(form)
        self.lblErr = QLabel("Новая анимация встаёт в конец списка, номера остальных не меняются.")
        self.lblErr.setWordWrap(True)
        self.lblErr.setProperty("role", "muted")
        lay.addWidget(self.lblErr)
        row = QHBoxLayout()
        row.addStretch(1)
        b_no = QPushButton("Отмена")
        b_no.clicked.connect(self.reject)
        b_ok = QPushButton("Создать")
        b_ok.setProperty("accent", "ok")
        b_ok.clicked.connect(self._ok)
        row.addWidget(b_no)
        row.addWidget(b_ok)
        lay.addLayout(row)
        self.cbFrom.currentIndexChanged.connect(lambda i: self.spFrames.setEnabled(i == 0))
        self.cbMotion.currentIndexChanged.connect(self._suggest)

    def _suggest(self) -> None:
        kind = self.cbMotion.currentData()
        if kind and not self.edName.text().strip():
            self.edName.setText(next(n for n in [kind] + [f"{kind}{i}" for i in range(2, 99)] if n not in self._taken))
        self.chkLoop.setChecked(kind == "idle")

    def _ok(self) -> None:
        try:
            name = clean_mdl_name(self.edName.text(), "анимации")
            if name.lower() in self._taken:
                raise ValueError(f"Анимация «{name}» в модели уже есть. Введите другое имя.")
        except ValueError as exc:
            self.lblErr.setText(friendly_error(exc))
            self.edName.setFocus()
            return
        self.edName.setText(name)
        self.accept()


class AnimEditorDialog(StudioDialog):
    """Turn bones with the mouse, put keys, save straight into the .mdl."""

    mdlUpdated = Signal(str)

    def __init__(self, mdl: MdlModel, parent=None) -> None:
        super().__init__(parent)
        self._tmp = tempfile.TemporaryDirectory(prefix="sparta_anim_")
        self.src = ensure_self_contained(mdl.path, self._tmp.name)
        self.home = mdl.path
        self.mdl = parse_mdl(self.src)
        if not self.mdl.sequences or not self.mdl.bones:
            raise ValueError("В модели нет костей или анимаций, редактировать нечего.")
        self.ed = AnimEdit(self.mdl, 0)
        self.bone, self.frame, self._pose, self._busy = WHOLE, 0, None, False
        self.setWindowTitle("Редактор анимаций")
        self.resize(1180, 760)

        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner("Выберите кость слева или точку на модели и тяните цветное кольцо. Каждый поворот ставит ключ в текущем кадре, движение между ключами программа рисует сама."))
        top = QHBoxLayout()
        self.cbSeq = QtWidgets.QComboBox()
        self.cbSeq.setMinimumWidth(240)
        for s in self.mdl.sequences:
            self.cbSeq.addItem(f"{s.index}. {s.label} · {s.numframes} кадр.", s.index)
        self.cbSeq.activated.connect(self._pick_seq)
        b_new = QPushButton("Новая анимация…")
        b_new.setIcon(get_icon("plus", size=16))
        b_new.clicked.connect(self._new)
        self.btnUndo = QPushButton("Отменить")
        self.btnUndo.setIcon(get_icon("undo", size=16))
        self.btnUndo.setShortcut(QtGui.QKeySequence("Ctrl+Z"))
        self.btnUndo.clicked.connect(lambda: self._history(self.ed.undo))
        self.btnRedo = QPushButton("Вернуть")
        self.btnRedo.setIcon(get_icon("redo", size=16))
        self.btnRedo.setShortcut(QtGui.QKeySequence("Ctrl+Y"))
        self.btnRedo.clicked.connect(lambda: self._history(self.ed.redo))
        top.addWidget(QLabel("Анимация"))
        top.addWidget(self.cbSeq, 1)
        top.addWidget(b_new)
        top.addSpacing(12)
        top.addWidget(self.btnUndo)
        top.addWidget(self.btnRedo)
        lay.addLayout(top)

        mid = QHBoxLayout()
        left = QVBoxLayout()
        self.edFind = QtWidgets.QLineEdit()
        self.edFind.setPlaceholderText("Найти кость")
        self.edFind.setClearButtonEnabled(True)
        self.edFind.textChanged.connect(self._filter)
        self.lstBones = QtWidgets.QTreeWidget()
        self.lstBones.setHeaderHidden(True)
        self.lstBones.setIndentation(12)
        self.lstBones.setMinimumWidth(190)
        self.lstBones.setMaximumWidth(260)
        items = {}
        whole = QtWidgets.QTreeWidgetItem(["Вся модель"])
        whole.setData(0, Qt.ItemDataRole.UserRole, WHOLE)
        self.lstBones.addTopLevelItem(whole)
        items[WHOLE] = whole
        for b in self.mdl.bones:
            it = QtWidgets.QTreeWidgetItem([b.name.strip() or f"Кость {b.index}"])
            it.setData(0, Qt.ItemDataRole.UserRole, b.index)
            it.setToolTip(0, b.name)
            items[b.index] = it
        for b in self.mdl.bones:
            if b.parent in items and b.parent >= 0 and b.parent != b.index:
                items[b.parent].addChild(items[b.index])
            else:
                self.lstBones.addTopLevelItem(items[b.index])
        self.lstBones.expandAll()
        self._items = items
        self.lstBones.currentItemChanged.connect(lambda cur, _p: cur is not None and self._pick_bone(cur.data(0, Qt.ItemDataRole.UserRole)))
        left.addWidget(self.edFind)
        left.addWidget(self.lstBones, 1)
        mid.addLayout(left)

        centre = QVBoxLayout()
        self.vp = PoseViewport()
        self.vp.show_bones = True
        self.vp.tool = "turn"
        self.vp.bonePicked.connect(lambda b: self.lstBones.setCurrentItem(self._items[b]))
        self.vp.dragStarted.connect(self._drag_begin)
        self.vp.turned.connect(self._turned)
        self.vp.moved.connect(self._moved)
        centre.addWidget(self.vp, 1)
        view = QHBoxLayout()
        self.chkBones = QtWidgets.QCheckBox("Показывать кости")
        self.chkBones.setChecked(True)
        self.chkBones.toggled.connect(self._show_bones)
        self.chkEyes = QtWidgets.QCheckBox("Вид из глаз")
        self.chkEyes.setToolTip("Как видит игрок. Для моделей v_")
        self.chkEyes.toggled.connect(self._eyes)
        self.chkEyes.setVisible(self.home.name.lower().startswith("v_"))
        hint = QLabel("Ctrl — точнее · Shift — двигать камеру · колесо — ближе")
        hint.setProperty("role", "caption")
        view.addWidget(self.chkBones)
        view.addWidget(self.chkEyes)
        view.addStretch(1)
        view.addWidget(hint)
        centre.addLayout(view)
        mid.addLayout(centre, 1)

        side = QWidgetColumn()
        self.tools = PresetBar([("turn", "Поворот", "refresh", "Кольца поворачивают кость"), ("move", "Сдвиг", "sliders", "Стрелки сдвигают кость")])
        self.tools.picked.connect(self._set_tool)
        self.tools.select("turn")
        side.add(self.tools)
        self.lblBone = QLabel()
        self.lblBone.setProperty("role", "section")
        self.lblBone.setWordWrap(True)
        side.add(self.lblBone)
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(6)
        self.spRot = [_spin(-180, 180, 1, "°") for _ in range(3)]
        self.spPos = [_spin(-200, 200, 0.5, "") for _ in range(3)]
        for c, t in ((1, "Поворот"), (2, "Сдвиг")):
            cap = QLabel(t)
            cap.setProperty("role", "caption")
            grid.addWidget(cap, 0, c)
        for i, ax in enumerate("XYZ"):
            grid.addWidget(QLabel(f"<b style='color:{token(AXIS_TOKEN[i])}'>{ax}</b>"), i + 1, 0)
            grid.addWidget(self.spRot[i], i + 1, 1)
            grid.addWidget(self.spPos[i], i + 1, 2)
        for s in (*self.spRot, *self.spPos):
            s.valueChanged.connect(self._typed)
        side.box.addLayout(grid)
        pose_row = QHBoxLayout()
        b_copy = QPushButton("Копировать позу")
        b_copy.clicked.connect(self._copy)
        self.btnPaste = QPushButton("Вставить")
        self.btnPaste.setEnabled(False)
        self.btnPaste.clicked.connect(self._paste)
        pose_row.addWidget(b_copy, 1)
        pose_row.addWidget(self.btnPaste)
        side.box.addLayout(pose_row)
        self.btnReset = menu_button("Сбросить правки", "eraser", [
            ("Этой кости", "bones", lambda: self._reset(self.bone), "Убрать ключи выбранной кости"),
            ("Все", "trash", lambda: self._reset(None), "Вернуть исходное движение"),
        ])
        side.add(self.btnReset)
        side.add(menu_button("Готовое движение", "film", [(t, "play", lambda k=k: self._motion(k), "Двигает всю модель, ключи можно менять") for k, (t, _m) in MOTIONS.items()],
                             "Ставит ключи на строку «Вся модель»"))
        form = QtWidgets.QFormLayout()
        self.spFrames = QtWidgets.QSpinBox()
        self.spFrames.setRange(1, MAX_FRAMES)
        self.spFrames.setKeyboardTracking(False)
        self.spFrames.valueChanged.connect(self._length)
        self.spFps = _spin(1, 200, 1, " к/с", 1)
        self.spFps.valueChanged.connect(self._speed)
        self.chkLoop = QtWidgets.QCheckBox("Повторять по кругу")
        self.chkLoop.toggled.connect(self._loop)
        form.addRow("Кадров", self.spFrames)
        form.addRow("Скорость", self.spFps)
        side.box.addLayout(form)
        side.add(self.chkLoop)
        b_close_loop = QPushButton("Сделать конец как начало")
        b_close_loop.setToolTip("Последний кадр повторит первый, повтор пойдёт без рывка")
        b_close_loop.clicked.connect(self._close_loop)
        side.add(b_close_loop)
        side.box.addStretch(1)
        mid.addWidget(side)
        lay.addLayout(mid, 1)

        line = QHBoxLayout()
        self.btnPlay = QPushButton("Пуск")
        self.btnPlay.setIcon(get_icon("play", size=16))
        self.btnPlay.setShortcut(QtGui.QKeySequence("Space"))
        self.btnPlay.clicked.connect(self._play)
        self.time = Timeline()
        self.time.frameChosen.connect(self._go)
        b_prev, b_next = QPushButton(), QPushButton()
        for b, icon, tip, way in ((b_prev, "prev", "Предыдущий ключ", -1), (b_next, "next", "Следующий ключ", 1)):
            b.setIcon(get_icon(icon, size=16))
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.clicked.connect(lambda _c=False, w=way: self._jump(w))
        self.btnKey = QPushButton("Поставить ключ")
        self.btnKey.setToolTip("Закрепить позу кости в этом кадре. Так правку можно ограничить частью анимации")
        self.btnKey.setMinimumWidth(self.btnKey.fontMetrics().horizontalAdvance("Поставить ключ") + 34)
        self.btnKey.clicked.connect(self._key)
        line.addWidget(self.btnPlay)
        line.addWidget(b_prev)
        line.addWidget(self.time, 1)
        line.addWidget(b_next)
        line.addWidget(self.btnKey)
        lay.addLayout(line)

        foot = QHBoxLayout()
        self.lblInfo = QLabel()
        self.lblInfo.setProperty("role", "muted")
        self.btnSave = QPushButton("Сохранить модель…")
        self.btnSave.setIcon(get_icon("save", size=16))
        self.btnSave.setProperty("accent", "ok")
        self.btnSave.clicked.connect(self._save)
        b_close = QPushButton("Закрыть")
        b_close.clicked.connect(self.reject)
        foot.addWidget(self.lblInfo, 1)
        foot.addWidget(self.btnSave)
        foot.addWidget(b_close)
        lay.addLayout(foot)

        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self.lstBones.setCurrentItem(whole)
        self._reload()

    # ---- state -> widgets --------------------------------------------------

    def _reload(self, keep_camera: bool = False) -> None:
        self.frame = min(self.frame, self.ed.frames - 1)
        self.vp.show_poses(self.mdl, self.ed.poses(), self.ed.fps, keep_camera)
        self._refresh()

    def _refresh(self) -> None:
        """Poses, timeline and numbers after any change."""
        ed = self.ed
        self.frame = max(0, min(self.frame, ed.frames - 1))
        self.vp.update_poses(ed.poses(), ed.fps)
        if not self.vp.anim_playing:
            self.vp.set_frame(self.frame)
        self.vp.bone, self.vp.pivot = self.bone, np.asarray(ed.gizmo(self.bone, self.frame), dtype=np.float64)
        own = ed.key_frames(self.bone)
        self.time.set_state(ed.frames, self.frame, own, [f for f in ed.key_frames() if f not in own])
        self._busy = True
        deg, pos = ed.get_values(self.bone, self.frame)
        for s, v in zip((*self.spRot, *self.spPos), (*deg, *pos)):
            s.setValue(float(v))
        self.spFrames.setValue(ed.frames)
        self.spFps.setValue(ed.fps)
        self.chkLoop.setChecked(ed.loop)
        self._busy = False
        name = "Вся модель" if self.bone == WHOLE else self.mdl.bones[self.bone].name.strip()
        self.lblBone.setText(name)
        self.btnKey.setText("Убрать ключ" if self.frame in own else "Поставить ключ")
        self.btnUndo.setEnabled(ed.can_undo)
        self.btnRedo.setEnabled(ed.can_redo)
        self.btnReset.setEnabled(bool(ed.keys))
        self.btnSave.setEnabled(self._changed())
        keys = len(ed.key_frames())
        self.lblInfo.setText(f"{ed.name} · кадр {self.frame} из {ed.frames - 1} · {ed.frames / max(ed.fps, 1):.1f} с · ключей: {sum(len(k) for k in ed.keys.values())} в {keys} кадр.")

    def _changed(self) -> bool:
        if self.ed.seq is None:
            return True
        s = self.mdl.sequences[self.ed.seq]
        return self.ed.dirty or abs(self.ed.fps - s.fps) > 1e-6 or self.ed.loop != bool(s.flags & 1)

    # ---- choosing ----------------------------------------------------------

    def _pick_bone(self, bone: int) -> None:
        self.bone = int(bone)
        self._refresh()

    def _filter(self, text: str) -> None:
        text = text.strip().lower()

        def walk(it) -> bool:
            kids = [walk(it.child(i)) for i in range(it.childCount())]
            show = any(kids) or text in it.text(0).lower()
            it.setHidden(not show)
            return show
        for i in range(self.lstBones.topLevelItemCount()):
            walk(self.lstBones.topLevelItem(i))

    def _leave_ok(self) -> bool:
        if not (self.ed.dirty or self.ed.seq is None):
            return True
        q = QtWidgets.QMessageBox
        return q.question(self, "Правки не сохранены", f"Правки анимации «{self.ed.name}» не сохранены. Продолжить без них?") == q.StandardButton.Yes

    def _pick_seq(self, i: int) -> None:
        si = self.cbSeq.itemData(i)
        if si is None or si == self.ed.seq:
            return
        if not self._leave_ok():
            self._sync_combo()
            return
        self._stop()
        self.ed, self.frame = AnimEdit(self.mdl, si), 0
        self._sync_combo()
        self._reload(True)

    def _sync_combo(self) -> None:
        extra = self.cbSeq.findData(None)
        if extra >= 0:
            self.cbSeq.removeItem(extra)
        if self.ed.seq is None:
            self.cbSeq.addItem(f"Новая: {self.ed.name}", None)
            self.cbSeq.setCurrentIndex(self.cbSeq.count() - 1)
        else:
            self.cbSeq.setCurrentIndex(self.cbSeq.findData(self.ed.seq))

    def _new(self) -> None:
        if not self._leave_ok():
            return
        base = self.ed.seq if self.ed.seq is not None else 0
        dlg = NewAnimDialog(self.mdl, base, min(self.frame, self.mdl.sequences[base].numframes - 1), self)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        self.start_new(dlg.edName.text(), dlg.cbFrom.currentData(), dlg.spFrames.value(), dlg.spFps.value(), dlg.chkLoop.isChecked(), dlg.cbMotion.currentData())

    def start_new(self, name: str, source, frames: int, fps: float, loop: bool, motion: str = "") -> None:
        self._stop()
        self.ed = AnimEdit(self.mdl, None, name=name, source=tuple(source), frames=frames, fps=fps, loop=loop)
        self.frame = 0
        if motion:
            self.ed.apply_motion(motion)
        self._sync_combo()
        self.lstBones.setCurrentItem(self._items[WHOLE])
        self._reload(True)

    # ---- editing -----------------------------------------------------------

    def _set_tool(self, key: str) -> None:
        self.vp.tool = key
        self.vp.update()

    def _show_bones(self, on: bool) -> None:
        self.vp.show_bones = on
        self.vp.update()

    def _eyes(self, on: bool) -> None:
        self.vp.first_person_mode = on
        if not on:
            self.vp.fit_to_model()
        self.vp.update()

    def _drag_begin(self) -> None:
        self._stop()
        self.ed.begin()

    def _turned(self, axis: int, angle: float) -> None:
        self.ed.turn(self.bone, self.frame, AXES[axis], angle)
        self._refresh()

    def _moved(self, axis: int, dist: float) -> None:
        self.ed.move(self.bone, self.frame, AXES[axis] * dist)
        self._refresh()

    def _act(self, fn, *args) -> None:
        self._stop()
        self.ed.begin()
        try:
            fn(*args)
        except ValueError as exc:
            self.ed.undo()
            QtWidgets.QMessageBox.information(self, "Редактор анимаций", friendly_error(exc))
        self._refresh()

    def _typed(self, _v=None) -> None:
        if not self._busy:
            self._act(self.ed.set_values, self.bone, self.frame, [s.value() for s in self.spRot], [s.value() for s in self.spPos])

    def _key(self) -> None:
        if self.frame in self.ed.key_frames(self.bone):
            self._act(self.ed.delete_key, self.frame, self.bone)
        else:
            self._act(self.ed.set_key, self.bone, self.frame)

    def _reset(self, bone) -> None:
        self._act(self.ed.reset_bone, bone)

    def _motion(self, kind: str) -> None:
        self.lstBones.setCurrentItem(self._items[WHOLE])
        self._act(self.ed.apply_motion, kind)

    def _copy(self) -> None:
        self._pose = self.ed.copy_pose(self.frame)
        self.btnPaste.setEnabled(True)
        self.lblInfo.setText(f"Поза кадра {self.frame} скопирована. Перейдите в другой кадр или анимацию и нажмите «Вставить».")

    def _paste(self) -> None:
        self._act(self.ed.paste_pose, self.frame, self._pose)

    def _close_loop(self) -> None:
        self._act(self.ed.close_loop)

    def _length(self, n: int) -> None:
        if not self._busy:
            self._act(self.ed.set_length, n)

    def _speed(self, v: float) -> None:
        if not self._busy:
            self._act(setattr, self.ed, "fps", v)

    def _loop(self, on: bool) -> None:
        if not self._busy:
            self._act(setattr, self.ed, "loop", on)

    def _history(self, fn) -> None:
        self._stop()
        fn()
        self._refresh()

    # ---- time --------------------------------------------------------------

    def _go(self, f: int) -> None:
        self._stop()
        self.frame = f
        self._refresh()

    def _jump(self, way: int) -> None:
        keys = self.ed.key_frames(self.bone) or self.ed.key_frames()
        nxt = [f for f in keys if (f - self.frame) * way > 0]
        if nxt:
            self._go(min(nxt) if way > 0 else max(nxt))

    def _play(self) -> None:
        if self.vp.anim_playing:
            self._stop()
            self._refresh()
            return
        self.vp.anim_playing = True
        self.vp.tool = ""
        self.btnPlay.setText("Стоп")
        self.btnPlay.setIcon(get_icon("pause", size=16))
        self._timer.start()

    def _stop(self) -> None:
        if self.vp.anim_playing:
            self.vp.anim_playing = False
            self._timer.stop()
            self.vp.tool = "move" if self.tools._buttons["move"].isChecked() else "turn"
            self.btnPlay.setText("Пуск")
            self.btnPlay.setIcon(get_icon("play", size=16))
            self.btnPlay.setShortcut(QtGui.QKeySequence("Space"))

    def _tick(self) -> None:
        self.frame = min(self.vp.frame, self.ed.frames - 1)
        self.time.frame = self.frame
        self.time.update()

    # ---- saving ------------------------------------------------------------

    def _save(self) -> None:
        out = _save_as(self, "Сохранить модель с новой анимацией", self.home, "anim")
        if out:
            self.save_to(out)

    def save_to(self, out: str) -> None:
        self._stop()
        try:
            res = self.ed.save(self.src, out)
        except (ValueError, OSError, RuntimeError) as exc:
            QtWidgets.QMessageBox.critical(self, "Модель не сохранена", friendly_error(exc))
            return
        # Go on from the saved file: the next edit must not lose this one
        self.home = Path(res["mdl_path"])
        self.src = Path(self._tmp.name) / "current.mdl"
        shutil.copy2(self.home, self.src)
        side = self.home.with_name(self.home.stem + "T.mdl")
        if side.is_file():
            shutil.copy2(side, self.src.with_name("currentT.mdl"))
        self.mdl = parse_mdl(self.src)
        self.ed = AnimEdit(self.mdl, res["seq"])
        self.cbSeq.clear()
        for s in self.mdl.sequences:
            self.cbSeq.addItem(f"{s.index}. {s.label} · {s.numframes} кадр.", s.index)
        self._sync_combo()
        self._reload(True)
        self.lblInfo.setText(f"Сохранено: {self.home.name}, {res['mdl_size'] / 1024:.0f} КБ. Номер анимации: {res['seq']}.")
        self.mdlUpdated.emit(str(self.home))

    def reject(self) -> None:
        if self._leave_ok():
            self._stop()
            super().reject()

    def done(self, r: int) -> None:
        super().done(r)
        self._tmp.cleanup()


class QWidgetColumn(QtWidgets.QWidget):
    """Narrow settings column."""

    def __init__(self, width: int = 250, parent=None) -> None:
        super().__init__(parent)
        self.setFixedWidth(width)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)

    def add(self, w) -> None:
        self.box.addWidget(w)


# ===========================================================================
# 2. Check on all animations
# ===========================================================================

class PoseCheckDialog(StudioDialog):
    """Finds the frames where the mesh tears and shows them."""

    toolRequested = Signal(str)

    def __init__(self, mdl: MdlModel, parent=None, auto: bool = True) -> None:
        super().__init__(parent)
        self.mdl = mdl
        self.report: dict[str, Any] | None = None
        self._poses: np.ndarray | None = None
        self._cur = (0, 0)
        self.setWindowTitle("Проверка на всех анимациях")
        self.resize(1140, 700)
        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner("Программа проигрывает все анимации и ищет места, где полигоны растягиваются между костями: плечи, локти, плащ. Выберите строку, чтобы увидеть кадр."))
        self.lblSum = QLabel("Проверка ещё не запускалась.")
        self.lblSum.setProperty("role", "metric")
        self.lblSum.setWordWrap(True)
        lay.addWidget(self.lblSum)
        mid = QHBoxLayout()
        self.tabs = QtWidgets.QTabWidget()
        self.tblJ = self._table(["Место", "Разрыв", "Анимация", "Кадр", "Анимаций"], 0)
        self.tblS = self._table(["Анимация", "Разрыв", "Место", "Кадр"], 2)
        self.tabs.addTab(self.tblJ, "По местам")
        self.tabs.addTab(self.tblS, "По анимациям")
        self.tabs.setMinimumWidth(430)
        mid.addWidget(self.tabs, 5)
        right = QVBoxLayout()
        self.vp = PoseViewport()
        right.addWidget(self.vp, 1)
        bar = QHBoxLayout()
        self.btnPlay = QPushButton("Пуск")
        self.btnPlay.setIcon(get_icon("play", size=16))
        self.btnPlay.clicked.connect(self._play)
        self.time = Timeline()
        self.time.frameChosen.connect(self._go)
        bar.addWidget(self.btnPlay)
        bar.addWidget(self.time, 1)
        right.addLayout(bar)
        mid.addLayout(right, 6)
        lay.addLayout(mid, 1)
        foot = QHBoxLayout()
        self.btnFix = QPushButton("Исправить кистью привязки…")
        self.btnFix.setIcon(get_icon("brush", size=16))
        self.btnFix.setProperty("accent", "sparta")
        self.btnFix.setEnabled(False)
        self.btnFix.clicked.connect(self._fix)
        b_again = QPushButton("Проверить снова")
        b_again.setIcon(get_icon("refresh", size=16))
        b_again.clicked.connect(self.start)
        b_close = QPushButton("Закрыть")
        b_close.clicked.connect(self.accept)
        foot.addWidget(self.btnFix)
        foot.addWidget(b_again)
        foot.addStretch(1)
        foot.addWidget(b_close)
        lay.addLayout(foot)
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        if mdl.sequences:
            self._show(0, 0, 0, None)
        if auto:
            QtCore.QTimer.singleShot(150, self.start)

    def _table(self, heads: list[str], stretch: int) -> QtWidgets.QTableWidget:
        t = QtWidgets.QTableWidget(0, len(heads))
        t.setProperty("emptyText", "Разрывов не найдено")
        t.setHorizontalHeaderLabels(heads)
        for c in range(len(heads)):
            t.horizontalHeader().setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeMode.Stretch if c == stretch else QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        t.setEditTriggers(QtWidgets.QTableWidget.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QtWidgets.QTableWidget.SelectionBehavior.SelectRows)
        t.setSelectionMode(QtWidgets.QTableWidget.SelectionMode.SingleSelection)
        t.verticalHeader().setVisible(False)
        t.itemSelectionChanged.connect(lambda t=t: self._row(t))
        return t

    def start(self) -> None:
        run_task(self, "Проверка анимаций", check_all_poses, self._done, "Проверка не выполнена", self.mdl)

    def _done(self, rep: dict[str, Any]) -> None:
        self.report = rep
        for t, rows, cells in (
            (self.tblJ, rep["joints"], lambda r: [_short(r["joint"]), f"{r['stretch']:.1f}", r["label"], str(r["frame"]), str(r["seqs"])]),
            (self.tblS, rep["sequences"], lambda r: [r["label"], f"{r['stretch']:.1f}", _short(r["joint"]), str(r["frame"])]),
        ):
            t.setRowCount(len(rows))
            for i, r in enumerate(rows):
                for c, text in enumerate(cells(r)):
                    it = QtWidgets.QTableWidgetItem(text)
                    it.setToolTip(text)
                    if c == 1:
                        it.setForeground(QtGui.QColor(token("red" if r["level"] == "bad" else "orange")))
                    t.setItem(i, c, it)
        skipped = f" Пропущено {len(rep['skipped'])}: анимации лежат в отдельном файле." if rep["skipped"] else ""
        state = "Проверка остановлена. " if rep["cancelled"] else ""
        if rep["bad"] or rep["warn"]:
            text = f"{state}Рвётся сетка: {rep['bad']} анимаций с сильным разрывом, {rep['warn']} с заметным. Проверено {rep['checked']} анимаций, {rep['frames']} кадров.{skipped}"
        else:
            text = f"{state}Разрывов нет. Проверено {rep['checked']} анимаций, {rep['frames']} кадров.{skipped}"
        self.lblSum.setText(text)
        self.btnFix.setEnabled(bool(rep["joints"]))
        if rep["joints"]:
            self.tblJ.selectRow(0)

    def _row(self, t) -> None:
        rows = t.selectionModel().selectedRows()
        if not rows or self.report is None:
            return
        i = rows[0].row()
        r = (self.report["joints"] if t is self.tblJ else self.report["sequences"])[i]
        j = r if "tri_ids" in r else next((x for x in self.report["joints"] if x["joint"] == r["joint"]), None)
        self._show(r["seq"], r["frame"], r["blend"], j["tri_ids"][0] if j else None)

    def _show(self, seq: int, frame: int, blend: int, tri) -> None:
        self._stop()
        self._cur, first = (seq, blend), self.vp.primary is None
        self._poses = game_poses(self.mdl, seq, blend)
        self.vp.show_poses(self.mdl, self._poses, self.mdl.sequences[seq].fps, keep_camera=not first)
        if tri is not None:
            self.vp.set_body_submodel(int(tri[0]), int(tri[1]))
        self._go(frame)

    def _body(self) -> list[int]:
        return list(self.vp.primary.selected_body) if self.vp.primary is not None else []

    def _go(self, f: int) -> None:
        self._stop()
        if self._poses is None:
            return
        f = max(0, min(f, len(self._poses) - 1))
        self.vp.set_frame(f)
        self.time.set_state(len(self._poses), f, [], [])
        self.vp.red_tris = stretched_triangles(self.mdl, self._cur[0], f, self._cur[1], self._body())

    def _play(self) -> None:
        if self.vp.anim_playing:
            self._go(self.vp.frame)
            return
        self.vp.red_tris = None
        self.vp.anim_playing = True
        self.btnPlay.setText("Стоп")
        self.btnPlay.setIcon(get_icon("pause", size=16))
        self._timer.start()

    def _stop(self) -> None:
        self.vp.anim_playing = False
        self._timer.stop()
        self.btnPlay.setText("Пуск")
        self.btnPlay.setIcon(get_icon("play", size=16))

    def _tick(self) -> None:
        self.time.frame = self.vp.frame
        self.time.update()

    def _fix(self) -> None:
        self.accept()
        self.toolRequested.emit("bone_rig_paint")


# ===========================================================================
# 3. Cloth movement
# ===========================================================================

_GUESS = {"cloak": ("cape", "cloak", "plash", "plasch", "mantle", "flag"), "hair": ("hair", "volos", "kosa"), "wings": ("wing", "kril", "kryl"), "tail": ("tail", "hvost")}


class SwayDialog(StudioDialog):
    """Pick a piece of the model and make it move."""

    mdlUpdated = Signal(str)

    def __init__(self, mdl: MdlModel, parent=None) -> None:
        super().__init__(parent)
        if not mdl.bones or not mdl.sequences:
            raise ValueError("В модели нет костей или анимаций, движение записать некуда.")
        self._tmp = tempfile.TemporaryDirectory(prefix="sparta_swaydlg_")
        self.mdl = mdl
        self.pieces = list_pieces(mdl)
        self.kind, self.result = "cloak", None
        self.shown: MdlModel = mdl
        self.setWindowTitle("Движение плаща, волос и крыльев")
        self.resize(1160, 740)
        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner("Отметьте кусок модели, выберите вид движения и нажмите «Посмотреть». Программа добавит кости и запишет покачивание в анимации. Исходный файл не меняется."))
        mid = QHBoxLayout()
        left = QVBoxLayout()
        cap = QLabel("Куски модели")
        cap.setProperty("role", "section")
        left.addWidget(cap)
        self.tbl = QtWidgets.QTableWidget(len(self.pieces), 3)
        self.tbl.setHorizontalHeaderLabels(["Текстура", "Полигонов", "Кость"])
        self.tbl.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for c in (1, 2):
            self.tbl.horizontalHeader().setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setEditTriggers(QtWidgets.QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QtWidgets.QTableWidget.SelectionBehavior.SelectRows)
        self.tbl.setMinimumWidth(330)
        guess = next(((k, w) for k, ws in _GUESS.items() for w in ws if any(w in p["texture"].lower() for p in self.pieces)), None)
        for i, p in enumerate(self.pieces):
            it = QtWidgets.QTableWidgetItem(p["texture"])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            on = guess is not None and any(w in p["texture"].lower() for w in _GUESS[guess[0]])
            it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            it.setToolTip(f"{p['texture']}\n{p['part']}\nРазмер {p['size'][0]:.0f} × {p['size'][1]:.0f} × {p['size'][2]:.0f}")
            self.tbl.setItem(i, 0, it)
            self.tbl.setItem(i, 1, QtWidgets.QTableWidgetItem(str(p["tris"])))
            self.tbl.setItem(i, 2, QtWidgets.QTableWidgetItem(p["bones"][0] if p["bones"] else ""))
        self.tbl.itemChanged.connect(self._marked)
        self.tbl.itemSelectionChanged.connect(self._marked)
        left.addWidget(self.tbl, 1)
        mid.addLayout(left, 4)

        centre = QVBoxLayout()
        self.vp = PoseViewport()
        centre.addWidget(self.vp, 1)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Анимация"))
        self.cbSeq = QtWidgets.QComboBox()
        good = sway_sequences(mdl)
        first = [i for want in ("run", "idle1", "walk", "crouchrun", "jump") for i in good if mdl.sequences[i].label.lower() == want]
        for i in first + [i for i in good if i not in first]:
            self.cbSeq.addItem(mdl.sequences[i].label, i)
        self.cbSeq.currentIndexChanged.connect(lambda _i: self._play_seq())
        bar.addWidget(self.cbSeq, 1)
        centre.addLayout(bar)
        mid.addLayout(centre, 6)

        side = QWidgetColumn(270)
        self.bar = PresetBar([("cloak", "Плащ", "", "Отходит от спины, при беге поднимается"), ("hair", "Волосы", "", "Крепятся к голове"),
                              ("wings", "Крылья", "", "Каждое крыло машет отдельно"), ("tail", "Хвост", "", "Волна из стороны в сторону")])
        self.bar.picked.connect(self._preset)
        side.add(self.bar)
        form = QtWidgets.QFormLayout()
        self.spAmp = _spin(0, 80, 1, "°", 0)
        self.spLift = _spin(0, 90, 2, "°", 0)
        self.spFreq = _spin(0.1, 5, 0.1, " раз/с")
        self.spBones = QtWidgets.QSpinBox()
        self.spBones.setRange(1, 8)
        self.cbWay = QtWidgets.QComboBox()
        for k, t in WAYS.items():
            self.cbWay.addItem(t, k)
        self.cbBone = QtWidgets.QComboBox()
        self.cbBone.addItem("Подобрать автоматически", None)
        for b in mdl.bones:
            self.cbBone.addItem(b.name.strip(), b.index)
        self.cbBone.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cbBone.setMinimumContentsLength(12)
        for t, w, tip in (("Размах", self.spAmp, "Насколько отклоняется край"), ("При беге", self.spLift, "Насколько край поднимается на бегу"),
                          ("Частота", self.spFreq, "Как часто качается стоя, на бегу быстрее"), ("Костей", self.spBones, "Больше костей — плавнее изгиб и больше файл"),
                          ("Куда", self.cbWay, ""), ("Крепится к", self.cbBone, "Кость, за которой движется кусок")):
            w.setToolTip(tip)
            form.addRow(t, w)
        side.box.addLayout(form)
        self.chkSep = QtWidgets.QCheckBox("Каждый кусок отдельно")
        self.chkSep.setToolTip("Для крыльев, кос и ленточек")
        side.add(self.chkSep)
        b_try = QPushButton("Посмотреть")
        b_try.setIcon(get_icon("play", size=16))
        b_try.clicked.connect(self._try)
        side.add(b_try)
        self.lblRes = QLabel()
        self.lblRes.setWordWrap(True)
        side.add(self.lblRes)
        note = QLabel("GoldSrc не считает ткань в игре, движение записано в анимации заранее. Плащ может пройти сквозь ноги в присяде и в падении, такие кадры правят в редакторе анимаций.")
        note.setProperty("role", "caption")
        note.setWordWrap(True)
        side.box.addStretch(1)
        side.add(note)
        mid.addWidget(side)
        lay.addLayout(mid, 1)
        foot = QHBoxLayout()
        self.lblInfo = QLabel()
        self.lblInfo.setProperty("role", "muted")
        self.btnSave = QPushButton("Сохранить модель…")
        self.btnSave.setIcon(get_icon("save", size=16))
        self.btnSave.setProperty("accent", "ok")
        self.btnSave.setEnabled(False)
        self.btnSave.clicked.connect(self._save)
        b_close = QPushButton("Закрыть")
        b_close.clicked.connect(self.reject)
        foot.addWidget(self.lblInfo, 1)
        foot.addWidget(self.btnSave)
        foot.addWidget(b_close)
        lay.addLayout(foot)
        for w in (self.spAmp, self.spLift, self.spFreq, self.spBones):
            w.valueChanged.connect(self._stale)
        for w in (self.cbWay, self.cbBone):
            w.currentIndexChanged.connect(self._stale)
        self.chkSep.toggled.connect(self._stale)
        self.bar.select(guess[0] if guess else "cloak")
        self._preset(guess[0] if guess else "cloak")
        self._bind_view()

    def _picked(self) -> list[int]:
        return [i for i in range(self.tbl.rowCount()) if self.tbl.item(i, 0).checkState() == Qt.CheckState.Checked]

    def _preset(self, kind: str) -> None:
        self.kind, p = kind, PRESETS[kind]
        self.spAmp.setValue(p["amp"])
        self.spLift.setValue(p["lift"])
        self.spFreq.setValue(p["freq"])
        self.spBones.setValue(p["bones"])
        self.cbWay.setCurrentIndex(self.cbWay.findData(p["way"]))
        self.chkSep.setChecked(kind == "wings")
        self._stale()

    def _stale(self, *_a) -> None:
        if self.result is not None:
            self.result = None
            self._bind_view()
        self.btnSave.setEnabled(False)
        self.lblRes.setText("")

    def _bind_view(self) -> None:
        """Still pose with the chosen pieces outlined."""
        first = self.vp.primary is None
        self.vp.anim_playing = False
        self.vp.show_poses(self.mdl, bind_pose(self.mdl)[None], 30)
        if first:
            self.vp.cam_yaw = 2.45
        self._outline()

    def _outline(self) -> None:
        ids = self._picked()
        rows = {i.row() for i in self.tbl.selectedItems()}
        show = [self.pieces[i]["tri_pos"] for i in sorted(set(ids) | rows)]
        self.vp.gold_tris = np.concatenate(show) if show else None
        n = sum(self.pieces[i]["tris"] for i in ids)
        self.lblInfo.setText(f"Отмечено кусков: {len(ids)}, полигонов: {n}." if ids else "Отметьте галочкой кусок, который должен двигаться.")
        self.vp.update()

    def _marked(self, *_a) -> None:
        self._stale()
        self._outline()

    def _try(self) -> None:
        ids = self._picked()
        if not ids:
            QtWidgets.QMessageBox.information(self, "Движение", "Сначала отметьте слева кусок модели, который должен двигаться.")
            return
        out = Path(self._tmp.name) / "try.mdl"
        try:
            QtWidgets.QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            res = apply_sway(self.mdl.path, out, ids, self.kind, self.cbBone.currentData(), self.chkSep.isChecked(), None, amp=self.spAmp.value(),
                             lift=self.spLift.value(), freq=self.spFreq.value(), bones=self.spBones.value(), way=self.cbWay.currentData())
        except (ValueError, RuntimeError, OSError) as exc:
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self, "Движение", friendly_error(exc))
            return
        QtWidgets.QApplication.restoreOverrideCursor()
        self.result, self.shown = res, parse_mdl(out)
        self.vp.gold_tris = None
        self._play_seq(keep_camera=False)
        self.vp.cam_yaw, self.vp.cam_pitch = 2.45, 0.18            # from behind: cloaks, hair, wings and tails are there
        self.btnSave.setEnabled(True)
        self.lblRes.setText(f"Добавлено костей: {res['bones_added']}, крепление: {', '.join(dict.fromkeys(res['attach']))}.\n"
                            f"Анимаций с движением: {res['sequences']}.\nФайл станет больше на {res['growth'] / 1024:.0f} КБ.")

    def _play_seq(self, keep_camera: bool = True) -> None:
        si = self.cbSeq.currentData()
        if self.result is None or si is None:
            return
        self.vp.show_poses(self.shown, decode_poses(self.shown, si), self.shown.sequences[si].fps, keep_camera)
        self.vp.anim_playing = True

    def _save(self) -> None:
        out = _save_as(self, "Сохранить модель с движением", self.mdl.path, "sway")
        if out:
            self.save_to(out)

    def save_to(self, out: str) -> None:
        src = Path(self._tmp.name) / "try.mdl"
        try:
            shutil.copy2(src, out)
            side = src.with_name("tryT.mdl")
            if side.is_file():
                shutil.copy2(side, Path(out).with_name(Path(out).stem + "T.mdl"))
        except OSError as exc:
            QtWidgets.QMessageBox.critical(self, "Модель не сохранена", friendly_error(exc))
            return
        self.lblInfo.setText(f"Сохранено: {Path(out).name}")
        self.mdlUpdated.emit(str(out))

    def done(self, r: int) -> None:
        super().done(r)
        self._tmp.cleanup()


