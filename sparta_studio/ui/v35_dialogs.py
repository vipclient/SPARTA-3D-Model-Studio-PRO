"""v3.5.0 Flagship Interactive UI Dialogs (Obsidian + Warm Gold, PySide6 & PySide2 Win7 safe):
  1. BoneRigPaintDialog      — Feature #1: 3D Bone Rigging Paint + Connected-Island + L<->R Symmetry + Live Pose Test + T/A-pose
  2. FastDlManagerDialog     — Feature #3: Incremental .bz2 FastDL Mirror + Linux Case Auditor + Live sv_downloadurl HTTP Probe
  3. CombatSimulatorDialog   — Feature #4: CS 1.6 First-Person Combat Simulator (HUD + Fire/Recoil/Flash/WAV) + 1-Click CS 1.6 Sandbox
  4. HatsPackBuilderDialog   — Feature #5: 1..40 Hats/Wings/Masks -> 1 hats_pack.mdl (1 precache slot) + ReAPI /hats + ZIP
  5. TextureRemasterDialog   — Feature #6: HD Texture Remaster (Before/After Split Slider + 6 Material Grains + PSNR + Batch MDL)
  6. AnimDonorTweakerDialog  — Feature #8: Visual Bone Pose Tweaker (XYZ/Rot/Breathing/Recoil) + Cross-MDL Animation Donor Transplant
  7. PresetsAndUpdatesDialog — Feature #9: Community Presets Gallery (.s3dpreset JSON) + GitHub Releases Update Checker
"""

from __future__ import annotations

import math
import os
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from sparta_studio.theme import set_qss
from sparta_studio.ui.kit import StudioDialog, set_button_text
from sparta_studio.app_info import friendly_error, APP_VERSION, discover_tools
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.v13_tools import find_reference_player_models, play_wav_async
from sparta_studio.core.v16_tools import AMXX_ACCESS_FLAGS
from sparta_studio.core.v35_anim_donor_tweaker import (
    transplant_sequences_from_donor_mdl,
    tweak_sequence_pose_binary,
)
from sparta_studio.core.v35_bone_rig_paint import (
    BoneRigSubmodelState,
    apply_tpose_arm_adjust_to_state,
    bake_bone_rig_to_mdl,
    build_bone_rig_state,
    generate_semantic_bone_palette,
    paint_bone_brush_3d,
)
from sparta_studio.core.v35_combat_sim import (
    cleanup_cs16_test_sandbox,
    detect_weapon_combat_sequences,
    render_cs16_hud_overlay_rgba,
    resolve_sequence_wav_path,
    stage_model_for_cs16_test,
)
from sparta_studio.core.v35_fastdl_manager import (
    build_incremental_bz2_mirror,
    probe_live_fastdl_url,
    scan_cstrike_for_fastdl,
)
from sparta_studio.core.v35_hats_pack_builder import (
    HAT_ANCHOR_PRESETS,
    HatSlotItem,
    build_hats_pack_bundle,
)
from sparta_studio.core.v35_texture_remaster import (
    MATERIAL_GRAIN_PRESETS,
    apply_remaster_to_mdl_binary,
    remaster_texture_rgba,
)
from sparta_studio.core.v35_updates_presets import (
    check_github_latest_release,
    export_preset_file,
    import_preset_file,
    list_all_presets,
)
from sparta_studio.qt_compat import QtCore, QtGui, QtWidgets, qt_event_pos
from sparta_studio.ui.gl_viewport import GoldSrcGLViewport, compute_goldsrc_bone_matrices
from sparta_studio.ui.v30_dialogs import _pil_to_pix, _run_async_dlg, _step_banner
from sparta_studio.ui.worker import StudioWorker

Qt = QtCore.Qt
QPointF = QtCore.QPointF
QRectF = QtCore.QRectF
QTimer = QtCore.QTimer
Signal = QtCore.Signal
QColor = QtGui.QColor
QIcon = QtGui.QIcon
QImage = QtGui.QImage
QPainter = QtGui.QPainter
QPen = QtGui.QPen
QPixmap = QtGui.QPixmap
QPolygonF = QtGui.QPolygonF

QCheckBox = QtWidgets.QCheckBox
QComboBox = QtWidgets.QComboBox
QDialog = QtWidgets.QDialog
QDoubleSpinBox = QtWidgets.QDoubleSpinBox
QFileDialog = QtWidgets.QFileDialog
QFormLayout = QtWidgets.QFormLayout
QGridLayout = QtWidgets.QGridLayout
QGroupBox = QtWidgets.QGroupBox
QHBoxLayout = QtWidgets.QHBoxLayout
QHeaderView = QtWidgets.QHeaderView
QLabel = QtWidgets.QLabel
QLineEdit = QtWidgets.QLineEdit
QListWidget = QtWidgets.QListWidget
QListWidgetItem = QtWidgets.QListWidgetItem
QMessageBox = QtWidgets.QMessageBox
QPlainTextEdit = QtWidgets.QPlainTextEdit
QPushButton = QtWidgets.QPushButton
QSlider = QtWidgets.QSlider
QSpinBox = QtWidgets.QSpinBox
QTableWidget = QtWidgets.QTableWidget
QTableWidgetItem = QtWidgets.QTableWidgetItem
QTabWidget = QtWidgets.QTabWidget
QVBoxLayout = QtWidgets.QVBoxLayout
QWidget = QtWidgets.QWidget


def _open_folder_os(path: str | Path) -> None:
    p = Path(path)
    if not p.exists():
        return
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception:
        pass


def _rgba_np_to_pixmap(rgba: np.ndarray) -> QPixmap:
    arr = np.ascontiguousarray(rgba, dtype=np.uint8)
    h, w = arr.shape[:2]
    qim = QImage(arr.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qim)


def _swatch_icon(rgb_u8: tuple[int, int, int], size: int = 16) -> QIcon:
    px = QPixmap(size, size)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor(int(rgb_u8[0]), int(rgb_u8[1]), int(rgb_u8[2])))
    p.setPen(QPen(QColor("#F5F8FD"), 1.2))
    p.drawRoundedRect(QRectF(1.0, 1.0, size - 2.0, size - 2.0), 3.0, 3.0)
    p.end()
    return QIcon(px)


# ===========================================================================
# 1. FEATURE #1: 3D Bone Rigging Paint + Live Pose Test + T/A-Pose Corrector
# ===========================================================================

class BoneRig3DCanvas(QWidget):
    """Self-contained interactive 3D Bone-Weight Viewer & Painter (100% Win7/GL-free/HiDPI safe).

    - LMB click/drag: paint 3D bone assignment (Sphere or Connected-Island mode)
    - RMB drag: orbit camera around model
    - Wheel: zoom in/out
    """

    paintedAt3D = Signal(tuple, bool)  # ((x, y, z) world pos, is_new_stroke)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(520, 440)
        self.setMouseTracking(True)
        self._mdl: MdlModel | None = None
        self._state: BoneRigSubmodelState | None = None
        self._palette: np.ndarray = np.zeros((1, 3), dtype=np.uint8)
        self._selected_bone: int = 0
        self._show_skeleton: bool = True
        self._seq_idx: int = 0
        self._frame_idx: int = 0
        self._base_bmats: np.ndarray | None = None
        self._pose_bmats: np.ndarray | None = None

        self._yaw: float = -0.55
        self._pitch: float = 0.22
        self._dist: float = 95.0
        self._center: np.ndarray = np.array([0.0, 0.0, 0.0], dtype=np.float32)

        self._drag_mode: str = ""
        self._last_mouse: tuple[float, float] = (0.0, 0.0)
        self._cached_world_verts: np.ndarray = np.zeros((0, 3), dtype=np.float32)
        self._cached_tri_idx: np.ndarray = np.zeros((0, 3), dtype=np.int32)

    def set_rig_data(
        self,
        mdl: MdlModel,
        state: BoneRigSubmodelState,
        palette: np.ndarray,
        reset_camera: bool = True,
    ) -> None:
        self._mdl = mdl
        self._state = state
        pal_arr = np.asarray(palette, dtype=np.float32)
        if pal_arr.size > 0 and float(pal_arr.max()) <= 1.5:
            pal_arr = np.clip(pal_arr * 255.0, 0.0, 255.0)
        self._palette = pal_arr.astype(np.uint8)
        self._base_bmats = compute_goldsrc_bone_matrices(mdl, 0, 0)
        self._pose_bmats = self._base_bmats.copy()
        if state.tri_vert_indices:
            flat_idx = np.concatenate([np.asarray(a, dtype=np.int32).ravel() for a in state.tri_vert_indices if len(a) >= 3])
            n3 = (len(flat_idx) // 3) * 3
            self._cached_tri_idx = flat_idx[:n3].reshape(-1, 3) if n3 > 0 else np.zeros((0, 3), dtype=np.int32)
        else:
            self._cached_tri_idx = np.zeros((0, 3), dtype=np.int32)
        if reset_camera and len(state.raw_verts_world) > 0:
            vmin = state.raw_verts_world.min(axis=0)
            vmax = state.raw_verts_world.max(axis=0)
            self._center = ((vmin + vmax) * 0.5).astype(np.float32)
            span = float(np.linalg.norm(vmax - vmin))
            self._dist = max(25.0, span * 1.45)
        self._recompute_posed_verts()
        self.update()

    def set_selected_bone(self, bone_idx: int) -> None:
        self._selected_bone = int(bone_idx)
        self.update()

    def set_show_skeleton(self, on: bool) -> None:
        self._show_skeleton = bool(on)
        self.update()

    def set_pose(self, seq_idx: int, frame_idx: int) -> None:
        self._seq_idx = int(seq_idx)
        self._frame_idx = int(frame_idx)
        if self._mdl is not None:
            self._pose_bmats = compute_goldsrc_bone_matrices(self._mdl, self._seq_idx, self._frame_idx)
            self._recompute_posed_verts()
        self.update()

    def refresh_after_edit(self) -> None:
        self._recompute_posed_verts()
        self.update()

    def _recompute_posed_verts(self) -> None:
        if self._state is None or len(self._state.raw_verts_world) == 0:
            self._cached_world_verts = np.zeros((0, 3), dtype=np.float32)
            return
        if self._base_bmats is None or self._pose_bmats is None or len(self._base_bmats) == 0:
            self._cached_world_verts = self._state.raw_verts_world.copy()
            return
        nb = len(self._base_bmats)
        vb = np.clip(self._state.vert_bones, 0, nb - 1)
        # Convert world rest pos -> local bone space using base_bmats -> posed world using pose_bmats
        Rb = self._base_bmats[vb, :, :3]
        tb = self._base_bmats[vb, :, 3]
        diff = self._state.raw_verts_world - tb
        loc = np.einsum("nji,nj->ni", Rb, diff)
        Rp = self._pose_bmats[vb, :, :3]
        tp = self._pose_bmats[vb, :, 3]
        self._cached_world_verts = np.einsum("nij,nj->ni", Rp, loc) + tp

    def _camera_basis(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        cy, sy = math.cos(self._yaw), math.sin(self._yaw)
        cp, sp = math.cos(self._pitch), math.sin(self._pitch)
        fwd = np.array([-cp * cy, -cp * sy, -sp], dtype=np.float32)
        eye = self._center - fwd * float(self._dist)
        up_ref = np.array([0.0, 0.0, 1.0], dtype=np.float32)
        right = np.cross(fwd, up_ref)
        rn = float(np.linalg.norm(right))
        right = right / rn if rn > 1e-5 else np.array([1.0, 0.0, 0.0], dtype=np.float32)
        up = np.cross(right, fwd)
        return eye, right, up, fwd

    def _project_points(self, pts: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        eye, right, up, fwd = self._camera_basis()
        rel = pts - eye[None, :]
        cx = rel @ right
        cy = rel @ up
        cz = np.maximum(0.5, rel @ fwd)
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        focal = min(w, h) * 1.15
        sx = w * 0.5 + (cx / cz) * focal
        sy = h * 0.5 - (cy / cz) * focal
        return sx, sy, cz

    def _pick_world_pos_at(self, mx: float, my: float) -> tuple[float, float, float] | None:
        if self._state is None or len(self._cached_world_verts) == 0:
            return None
        sx, sy, cz = self._project_points(self._cached_world_verts)
        d2 = (sx - mx) ** 2 + (sy - my) ** 2
        # Prefer front-most vertices within 26px of cursor
        close = np.where(d2 <= 26.0 ** 2)[0]
        if len(close) > 0:
            best = int(close[np.argmin(cz[close])])
        else:
            best = int(np.argmin(d2))
            if float(d2[best]) > 64.0 ** 2:
                return None
        # Return rest-pose world coordinates for consistent brush painting regardless of live test pose!
        p = self._state.raw_verts_world[best]
        return (float(p[0]), float(p[1]), float(p[2]))

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), QColor("#0B0F17"))

        if self._state is None or len(self._cached_world_verts) == 0 or len(self._cached_tri_idx) == 0:
            p.setPen(QColor("#8B9BB6"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Нет вершин для отображения привязки костей")
            p.end()
            return

        verts = self._cached_world_verts
        tris = self._cached_tri_idx
        sx, sy, cz = self._project_points(verts)

        # Triangle depths & back-to-front painter sort
        tri_z = (cz[tris[:, 0]] + cz[tris[:, 1]] + cz[tris[:, 2]]) / 3.0
        order = np.argsort(-tri_z)
        # Keep responsive even on 50k-tri models (subsample every 2nd if >14k)
        step = 1 if len(order) <= 14000 else max(1, len(order) // 12000)
        order = order[::step]

        # Compute face lighting
        p0 = verts[tris[order, 0]]
        p1 = verts[tris[order, 1]]
        p2 = verts[tris[order, 2]]
        fn = np.cross(p1 - p0, p2 - p0)
        fn_len = np.maximum(1e-6, np.linalg.norm(fn, axis=1, keepdims=True))
        fn = fn / fn_len
        eye, _r, _u, fwd = self._camera_basis()
        light_dir = -fwd * 0.8 + np.array([0.3, -0.2, 0.5], dtype=np.float32)
        light_dir /= max(1e-6, float(np.linalg.norm(light_dir)))
        ndotl = np.abs(fn @ light_dir)
        shade = 0.34 + 0.66 * ndotl

        vb = self._state.vert_bones
        pal = self._palette
        nb_pal = len(pal)
        sel_b = self._selected_bone

        t_ord = tris[order]
        tb = np.clip(vb[t_ord[:, 0]], 0, max(0, nb_pal - 1))
        base_cols = pal[tb].astype(np.float32)

        # Highlight triangles belonging to selected bone with warm golden glow
        is_sel = (tb == sel_b)
        if np.any(is_sel):
            base_cols[is_sel] = np.clip(base_cols[is_sel] * 1.25 + 42.0, 0.0, 255.0)
        lit_cols = np.clip(base_cols * shade[:, None], 0.0, 255.0).astype(np.uint8)

        sx0, sy0 = sx[t_ord[:, 0]], sy[t_ord[:, 0]]
        sx1, sy1 = sx[t_ord[:, 1]], sy[t_ord[:, 1]]
        sx2, sy2 = sx[t_ord[:, 2]], sy[t_ord[:, 2]]

        p.setPen(Qt.PenStyle.NoPen)
        for i in range(len(order)):
            col = QColor(int(lit_cols[i, 0]), int(lit_cols[i, 1]), int(lit_cols[i, 2]))
            p.setBrush(col)
            poly = QPolygonF([
                QPointF(float(sx0[i]), float(sy0[i])),
                QPointF(float(sx1[i]), float(sy1[i])),
                QPointF(float(sx2[i]), float(sy2[i])),
            ])
            p.drawPolygon(poly)

        # Draw skeleton bones overlay
        if self._show_skeleton and self._mdl is not None and self._pose_bmats is not None and len(self._pose_bmats) > 0:
            bpos = self._pose_bmats[:, :, 3]
            bsx, bsy, _bcz = self._project_points(bpos)
            for b in self._mdl.bones:
                if 0 <= b.parent < len(bpos):
                    is_hi = (b.index == sel_b or b.parent == sel_b)
                    pen = QPen(QColor("#FFE066" if is_hi else "#DCE6F5"), 2.4 if is_hi else 1.2)
                    p.setPen(pen)
                    p.drawLine(QPointF(float(bsx[b.parent]), float(bsy[b.parent])), QPointF(float(bsx[b.index]), float(bsy[b.index])))
            for b in self._mdl.bones:
                is_hi = (b.index == sel_b)
                r = 5.5 if is_hi else 2.6
                p.setPen(QPen(QColor("#0B0F17"), 1.0))
                p.setBrush(QColor("#FFE066") if is_hi else QColor("#39D2F7"))
                p.drawEllipse(QPointF(float(bsx[b.index]), float(bsy[b.index])), r, r)

        # HUD legend top-left
        p.setPen(QColor("#DCE6F5"))
        p.drawText(
            12, 22,
            f"ЛКМ: Красить костью #{sel_b}  |  ПКМ: Вращать 3D  |  Колёсико: Зум",
        )
        p.end()

    def mousePressEvent(self, ev) -> None:
        pos = qt_event_pos(ev)
        self._last_mouse = (float(pos.x()), float(pos.y()))
        if ev.button() == Qt.MouseButton.RightButton:
            self._drag_mode = "orbit"
        elif ev.button() == Qt.MouseButton.LeftButton:
            self._drag_mode = "paint"
            wp = self._pick_world_pos_at(float(pos.x()), float(pos.y()))
            if wp is not None:
                self.paintedAt3D.emit(wp, True)

    def mouseMoveEvent(self, ev) -> None:
        pos = qt_event_pos(ev)
        x, y = float(pos.x()), float(pos.y())
        dx = x - self._last_mouse[0]
        dy = y - self._last_mouse[1]
        self._last_mouse = (x, y)
        if self._drag_mode == "orbit":
            self._yaw -= dx * 0.012
            self._pitch = max(-1.35, min(1.35, self._pitch + dy * 0.012))
            self.update()
        elif self._drag_mode == "paint":
            wp = self._pick_world_pos_at(x, y)
            if wp is not None:
                self.paintedAt3D.emit(wp, False)

    def mouseReleaseEvent(self, _ev) -> None:
        self._drag_mode = ""

    def wheelEvent(self, ev) -> None:
        delta = ev.angleDelta().y()
        factor = 0.88 if delta > 0 else 1.14
        self._dist = max(12.0, min(500.0, self._dist * factor))
        self.update()


class BoneRigPaintDialog(StudioDialog):
    """Feature #1: 3D Bone Rigging Paint + Connected-Island + L<->R Symmetry + Live Pose Test + T/A-pose."""

    mdlUpdated = Signal(str)

    def __init__(self, mdl: MdlModel, bp_idx: int = 0, sm_idx: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.mdl = mdl
        self.bp_idx = max(0, min(bp_idx, max(0, len(mdl.bodyparts) - 1)))
        self.sm_idx = max(0, sm_idx)
        raw_pal = np.asarray(generate_semantic_bone_palette(mdl.bones), dtype=np.float32)
        if raw_pal.size > 0 and float(raw_pal.max()) <= 1.5:
            raw_pal = np.clip(raw_pal * 255.0, 0.0, 255.0)
        self._palette = raw_pal.astype(np.uint8)
        self._state: BoneRigSubmodelState = build_bone_rig_state(mdl, self.bp_idx, self.sm_idx)
        self._play_timer = QTimer(self)
        self._play_timer.timeout.connect(self._tick_pose_anim)

        self.setWindowTitle(f"3D-Кисть привязки к костям + Живой тест позы — {mdl.path.name}")
        self.resize(1120, 720)

        lay = QVBoxLayout(self)
        lay.setSpacing(7)
        lay.addWidget(_step_banner("В CS 1.6 каждая вершина привязана к одной кости. Выберите кость справа, она подсветится жёлтым, затем щёлкните проблемное место в 3D и проверьте анимацией внизу."))

        body = QHBoxLayout()

        # Left column: 3D bone canvas + live pose tester bar
        left_col = QVBoxLayout()
        self.canvas = BoneRig3DCanvas()
        self.canvas.set_rig_data(mdl, self._state, self._palette, reset_camera=True)
        self.canvas.paintedAt3D.connect(self._on_paint_3d)
        left_col.addWidget(self.canvas, 1)

        pose_box = QGroupBox("🎬 Живой тест позы (проверьте сгибы локтей, плеч и головы прямо во время покраски!)")
        pl = QHBoxLayout(pose_box)
        self.cbSeq = QComboBox()
        for s in mdl.sequences:
            self.cbSeq.addItem(f"[{s.index}] {s.label} ({s.numframes} к.)", s.index)
        self.cbSeq.currentIndexChanged.connect(self._on_seq_changed)
        pl.addWidget(QLabel("Анимация:"))
        pl.addWidget(self.cbSeq, 2)

        self.sldFrame = QSlider(Qt.Orientation.Horizontal)
        self.sldFrame.setRange(0, max(0, (mdl.sequences[0].numframes - 1) if mdl.sequences else 0))
        self.sldFrame.valueChanged.connect(self._on_frame_changed)
        pl.addWidget(QLabel("Кадр:"))
        pl.addWidget(self.sldFrame, 2)

        self.btnPlay = QPushButton("▶ Тест позы")
        self.btnPlay.setCheckable(True)
        self.btnPlay.toggled.connect(self._toggle_play)
        pl.addWidget(self.btnPlay)
        left_col.addWidget(pose_box)
        body.addLayout(left_col, 3)

        # Right column: Brush settings + Bone list + T/A-pose + Save
        right_col = QVBoxLayout()
        gb_br = QGroupBox("1. Кисть привязки к костям")
        bf = QFormLayout(gb_br)

        self.cbBrushMode = QComboBox()
        self.cbBrushMode.addItem("🖌 3D-Сфера (плавная кисть)", "sphere")
        self.cbBrushMode.addItem("🧩 Весь кусок / остров целиком", "island")
        bf.addRow("Режим:", self.cbBrushMode)

        rad_row = QHBoxLayout()
        self.sldRad = QSlider(Qt.Orientation.Horizontal)
        self.sldRad.setRange(1, 30)
        self.sldRad.setValue(6)
        self.lblRad = QLabel("6.0 ед.")
        self.sldRad.valueChanged.connect(lambda v: self.lblRad.setText(f"{float(v):.1f} ед."))
        rad_row.addWidget(self.sldRad, 1)
        rad_row.addWidget(self.lblRad)
        bf.addRow("Радиус:", rad_row)

        self.chkSym = QCheckBox("🪞 Зеркало L ↔ R (красит обе руки/ноги сразу)")
        self.chkSym.setChecked(True)
        bf.addRow(self.chkSym)

        self.chkSkel = QCheckBox("Показывать линии скелета поверх 3D")
        self.chkSkel.setChecked(True)
        self.chkSkel.toggled.connect(self.canvas.set_show_skeleton)
        bf.addRow(self.chkSkel)
        right_col.addWidget(gb_br)

        gb_bones = QGroupBox("2. Целевая кость (цвет = карта весов)")
        bl = QVBoxLayout(gb_bones)
        self.edBoneSearch = QLineEdit()
        self.edBoneSearch.setPlaceholderText("Поиск кости (Head, Spine, L Hand, R UpperArm)...")
        self.edBoneSearch.textChanged.connect(self._populate_bones)
        bl.addWidget(self.edBoneSearch)

        self.listBones = QListWidget()
        self.listBones.setProperty("emptyText", "В модели нет костей")
        self.listBones.currentItemChanged.connect(self._on_bone_selected)
        bl.addWidget(self.listBones, 1)
        right_col.addWidget(gb_bones, 1)

        gb_tp = QGroupBox("3. T / A-Pose корректор рук")
        tf = QFormLayout(gb_tp)
        self.spArmDrop = QDoubleSpinBox()
        self.spArmDrop.setRange(-45.0, 45.0)
        self.spArmDrop.setSingleStep(2.5)
        self.spArmDrop.setSuffix("°")
        self.spArmDrop.setValue(0.0)
        tf.addRow("Опустить / поднять руки:", self.spArmDrop)

        self.spShoulder = QDoubleSpinBox()
        self.spShoulder.setRange(0.75, 1.30)
        self.spShoulder.setSingleStep(0.02)
        self.spShoulder.setValue(1.00)
        tf.addRow("Ширина плеч (масштаб):", self.spShoulder)

        bApplyPose = QPushButton("🧍 Применить коррекцию рук T/A-pose")
        bApplyPose.clicked.connect(self._apply_tpose)
        tf.addRow(bApplyPose)
        right_col.addWidget(gb_tp)

        self.lblStats = QLabel("Готово к покраске костей.")
        self.lblStats.setWordWrap(True)
        set_qss(self.lblStats, "color: #F0BA49; font-weight: 600;")
        right_col.addWidget(self.lblStats)

        act_row = QHBoxLayout()
        bUndo = QPushButton("↶ Отменить")
        bUndo.clicked.connect(self._undo_paint)
        bReset = QPushButton("↺ Сбросить")
        bReset.clicked.connect(self._reset_paint)
        act_row.addWidget(bUndo)
        act_row.addWidget(bReset)
        right_col.addLayout(act_row)

        bSave = QPushButton("💾 Запечь привязку костей в .mdl...")
        bSave.setProperty("accent", "ok")
        bSave.setMinimumHeight(40)
        bSave.clicked.connect(self._save_baked_mdl)
        right_col.addWidget(bSave)

        body.addLayout(right_col, 2)
        lay.addLayout(body, 1)

        self._populate_bones()
        if self.listBones.count() > 0:
            self.listBones.setCurrentRow(0)

    def _populate_bones(self) -> None:
        cur_b = self._current_bone_idx()
        self.listBones.clear()
        q = self.edBoneSearch.text().strip().lower()
        vb = self._state.vert_bones
        counts = np.bincount(np.clip(vb, 0, max(0, len(self.mdl.bones) - 1)), minlength=len(self.mdl.bones)) if len(self.mdl.bones) else np.zeros(0)
        sel_row = 0
        for b in self.mdl.bones:
            if q and q not in b.name.lower() and q != str(b.index):
                continue
            cnt = int(counts[b.index]) if b.index < len(counts) else 0
            it = QListWidgetItem(f"[{b.index:02d}] {b.name}  ({cnt} верш.)")
            it.setData(Qt.ItemDataRole.UserRole, b.index)
            if b.index < len(self._palette):
                rgb = tuple(int(c) for c in self._palette[b.index])
                it.setIcon(_swatch_icon(rgb, 14))
            self.listBones.addItem(it)
            if b.index == cur_b:
                sel_row = self.listBones.count() - 1
        if self.listBones.count() > 0:
            self.listBones.setCurrentRow(sel_row)

    def _current_bone_idx(self) -> int:
        it = self.listBones.currentItem()
        return int(it.data(Qt.ItemDataRole.UserRole)) if it is not None else 0

    def _on_bone_selected(self, cur, _prev) -> None:
        if cur is None:
            return
        bi = int(cur.data(Qt.ItemDataRole.UserRole))
        self.canvas.set_selected_bone(bi)

    def _on_paint_3d(self, world_pos: tuple[float, float, float], is_new: bool) -> None:
        bi = self._current_bone_idx()
        mode = str(self.cbBrushMode.currentData() or "sphere")
        rad = float(self.sldRad.value())
        res = paint_bone_brush_3d(
            self._state,
            world_pos,
            bi,
            radius_3d=rad,
            mode=mode,
            symmetry_x=self.chkSym.isChecked(),
            bones_list=self.mdl.bones,
            push_undo=is_new,
        )
        if res["affected"] > 0:
            self.canvas.refresh_after_edit()
            self._populate_bones()
            tot_mod = int(np.sum(self._state.vert_bones != self._state.orig_vert_bones))
            self.lblStats.setText(
                f"Перепривязано вершин: +{res['affected']} (всего изменено: {tot_mod}) → кость [{bi}] {self.mdl.bones[bi].name}"
            )

    def _apply_tpose(self) -> None:
        deg = float(self.spArmDrop.value())
        sc = float(self.spShoulder.value())
        res = apply_tpose_arm_adjust_to_state(self._state, self.mdl, arm_drop_deg=deg, shoulder_scale=sc)
        self.canvas.refresh_after_edit()
        self.lblStats.setText(f"T/A-Pose применён: затронуто {res['moved']} вершин рук ({deg:+.1f}°, шир. {sc:.2f}×).")

    def _undo_paint(self) -> None:
        if self._state.undo_stack:
            self._state.vert_bones = self._state.undo_stack.pop()
            self.canvas.refresh_after_edit()
            self._populate_bones()
            self.lblStats.setText("Последний мазок отменён.")

    def _reset_paint(self) -> None:
        self._state = build_bone_rig_state(self.mdl, self.bp_idx, self.sm_idx)
        self.canvas.set_rig_data(self.mdl, self._state, self._palette, reset_camera=False)
        self._populate_bones()
        self.lblStats.setText("Привязка костей сброшена к оригиналу.")

    def _on_seq_changed(self) -> None:
        si = int(self.cbSeq.currentData() or 0)
        nf = max(1, self.mdl.sequences[si].numframes) if 0 <= si < len(self.mdl.sequences) else 1
        self.sldFrame.blockSignals(True)
        self.sldFrame.setRange(0, max(0, nf - 1))
        self.sldFrame.setValue(0)
        self.sldFrame.blockSignals(False)
        self.canvas.set_pose(si, 0)

    def _on_frame_changed(self, val: int) -> None:
        si = int(self.cbSeq.currentData() or 0)
        self.canvas.set_pose(si, int(val))

    def _toggle_play(self, checked: bool) -> None:
        if checked:
            set_button_text(self.btnPlay, "⏸ Пауза")
            self._play_timer.start(45)
        else:
            set_button_text(self.btnPlay, "▶ Тест позы")
            self._play_timer.stop()

    def _tick_pose_anim(self) -> None:
        mx = self.sldFrame.maximum()
        if mx <= 0:
            return
        nxt = (self.sldFrame.value() + 1) % (mx + 1)
        self.sldFrame.setValue(nxt)

    def _save_baked_mdl(self) -> None:
        default_out = str(self.mdl.path.with_name(f"{self.mdl.path.stem}_rerigged.mdl"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить .mdl с новой привязкой костей", default_out, "CS 1.6 MDL (*.mdl)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            self.mdlUpdated.emit(str(res["mdl_path"]))
            QMessageBox.information(
                self, "Привязка костей сохранена",
                f"Файл сохранён: {res['mdl_path']}\n"
                f"Изменено привязок вершин: {res['rebound_verts']} из {res['total_verts']}\n"
                f"Сохранено анимаций: {res['sequences_count']} | Хитбоксов: {res['hitboxes_count']}",
            )
            self.accept()

        _run_async_dlg(
            self, "Бинарная запись привязки костей в .mdl...",
            bake_bone_rig_to_mdl, _done, "Ошибка сохранения привязки костей",
            self.mdl.path, self._state, out_p, create_backup=True,
        )

    def closeEvent(self, ev) -> None:
        self._play_timer.stop()
        super().closeEvent(ev)


# ===========================================================================
# 2. FEATURE #3: FastDL Manager + Incremental .bz2 Mirror + Live URL Probe
# ===========================================================================

class FastDlManagerDialog(StudioDialog):
    """Feature #3: Incremental .bz2 FastDL Mirror + Linux Case Audit + Concurrent sv_downloadurl HTTP Probe."""

    def __init__(self, initial_cstrike: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self._last_scan: dict[str, Any] | None = None
        self.setWindowTitle("SPARTA FastDL Manager — .bz2 Зеркало + Аудит Linux + Живой тест sv_downloadurl")
        self.resize(1020, 680)

        lay = QVBoxLayout(self)
        lay.setSpacing(7)
        lay.addWidget(_step_banner("Собирает зеркало .bz2 для FastDL (пережимаются только изменённые файлы), находит ошибки в именах для Linux и проверяет, как отдаёт файлы ваш sv_downloadurl."))

        self.tabs = QTabWidget()
        set_qss(self.tabs, "QTabBar::tab { font-weight: normal; padding: 6px 14px; }")

        # --- Tab 1: Scan + Linux Audit + Incremental .bz2 Mirror ---
        t1 = QWidget()
        l1 = QVBoxLayout(t1)

        r_src = QHBoxLayout()
        self.edCstrike = QLineEdit()
        self.edCstrike.setPlaceholderText("Выберите папку cstrike/ вашего сервера CS 1.6...")
        if initial_cstrike:
            self.edCstrike.setText(initial_cstrike)
        else:
            cs_m = discover_tools().get("cs16_models")
            if cs_m:
                self.edCstrike.setText(str(Path(cs_m).parent))
        bBrowseSrc = QPushButton("📂 cstrike/...")
        bBrowseSrc.clicked.connect(self._pick_cstrike)
        bScan = QPushButton("🔍 Просканировать и проверить Linux-регистр")
        bScan.setProperty("accent", "sparta")
        bScan.clicked.connect(self._scan_cstrike)
        r_src.addWidget(QLabel("Папка сервера:"))
        r_src.addWidget(self.edCstrike, 1)
        r_src.addWidget(bBrowseSrc)
        r_src.addWidget(bScan)
        l1.addLayout(r_src)

        r_dst = QHBoxLayout()
        self.edFastdlOut = QLineEdit()
        self.edFastdlOut.setPlaceholderText("Папка для готового FastDL .bz2 зеркала...")
        bBrowseDst = QPushButton("📂 Куда собрать...")
        bBrowseDst.clicked.connect(self._pick_fastdl_out)
        r_dst.addWidget(QLabel("Зеркало FastDL:"))
        r_dst.addWidget(self.edFastdlOut, 1)
        r_dst.addWidget(bBrowseDst)
        l1.addLayout(r_dst)

        r_opts = QHBoxLayout()
        self.chkBz2 = QCheckBox("Сжимать в .bz2 (уровень 9)")
        self.chkBz2.setChecked(True)
        self.chkKeepRaw = QCheckBox("Также копировать без сжатия")
        self.chkLower = QCheckBox("Привести пути к нижнему регистру (Linux)")
        r_opts.addWidget(self.chkBz2)
        r_opts.addWidget(self.chkKeepRaw)
        r_opts.addWidget(self.chkLower)
        r_opts.addStretch(1)
        l1.addLayout(r_opts)

        self.lblScanSummary = QLabel("Выберите папку cstrike/ и нажмите «Просканировать».")
        set_qss(self.lblScanSummary, "color: #F0BA49; font-weight: 600;")
        l1.addWidget(self.lblScanSummary)

        self.tblFiles = QTableWidget(0, 4)
        self.tblFiles.setProperty("emptyText", "Выберите папку cstrike/ и запустите проверку")
        self.tblFiles.setHorizontalHeaderLabels(["Путь в cstrike/", "Тип", "Размер (КБ)", "Аудит Linux / FastDL"])
        self.tblFiles.verticalHeader().setVisible(False)
        self.tblFiles.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tblFiles.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tblFiles.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tblFiles.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        l1.addWidget(self.tblFiles, 1)

        b_row1 = QHBoxLayout()
        bBuildMirror = QPushButton("🚀 Собрать / Обновить .bz2 зеркало (инкрементально)")
        bBuildMirror.setProperty("accent", "ok")
        bBuildMirror.setMinimumHeight(38)
        bBuildMirror.clicked.connect(self._build_mirror)
        bOpenOut = QPushButton("📂 Открыть папку зеркала")
        bOpenOut.clicked.connect(lambda: _open_folder_os(self.edFastdlOut.text().strip()))
        b_row1.addWidget(bBuildMirror, 2)
        b_row1.addWidget(bOpenOut, 1)
        l1.addLayout(b_row1)
        self.tabs.addTab(t1, "📦 .bz2 Зеркало и Аудит Linux")

        # --- Tab 2: Live sv_downloadurl HTTP Probe ---
        t2 = QWidget()
        l2 = QVBoxLayout(t2)

        r_url = QHBoxLayout()
        self.edBaseUrl = QLineEdit()
        self.edBaseUrl.setPlaceholderText("http://fastdl.your-server.com/cstrike/")
        bFillFromScan = QPushButton("📋 Подставить из сканирования")
        bFillFromScan.clicked.connect(self._fill_probe_from_scan)
        bProbe = QPushButton("🌐 Проверить живой FastDL")
        bProbe.setProperty("accent", "sparta")
        bProbe.clicked.connect(self._run_live_probe)
        r_url.addWidget(QLabel("sv_downloadurl:"))
        r_url.addWidget(self.edBaseUrl, 1)
        r_url.addWidget(bFillFromScan)
        r_url.addWidget(bProbe)
        l2.addLayout(r_url)

        self.txtProbePaths = QPlainTextEdit()
        self.txtProbePaths.setMaximumHeight(96)
        self.txtProbePaths.setPlaceholderText(
            "Список относительных путей cstrike/ (по одному на строку), например:\n"
            "models/player/sparta_ct/sparta_ct.mdl\nmaps/de_dust2.bsp\nsprites/sparta_banner.spr"
        )
        l2.addWidget(self.txtProbePaths)

        self.lblProbeSummary = QLabel("Укажите URL вашего FastDL и список файлов для живой проверки HTTP HEAD/GET.")
        set_qss(self.lblProbeSummary, "color: #F0BA49; font-weight: 600;")
        l2.addWidget(self.lblProbeSummary)

        self.tblProbe = QTableWidget(0, 5)
        self.tblProbe.setProperty("emptyText", "Укажите адрес sv_downloadurl и запустите проверку")
        self.tblProbe.setHorizontalHeaderLabels(["Файл", "HTTP статус", "Формат", "Пинг (мс)", "Размер (КБ)"])
        self.tblProbe.verticalHeader().setVisible(False)
        self.tblProbe.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for ci in (1, 2, 3, 4):
            self.tblProbe.horizontalHeader().setSectionResizeMode(ci, QHeaderView.ResizeMode.ResizeToContents)
        l2.addWidget(self.tblProbe, 1)
        self.tabs.addTab(t2, "🌐 Живой тест sv_downloadurl")

        lay.addWidget(self.tabs, 1)

    def _pick_cstrike(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите папку cstrike/", self.edCstrike.text())
        if d:
            self.edCstrike.setText(d)
            if not self.edFastdlOut.text().strip():
                self.edFastdlOut.setText(str(Path(d).parent / "fastdl_mirror"))

    def _pick_fastdl_out(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Папка для FastDL зеркала", self.edFastdlOut.text())
        if d:
            self.edFastdlOut.setText(d)

    def _scan_cstrike(self) -> None:
        src = self.edCstrike.text().strip()
        if not src or not Path(src).is_dir():
            QMessageBox.warning(self, "Нет папки", "Сначала выберите существующую папку cstrike/.")
            return

        def _done(res: dict[str, Any]) -> None:
            self._last_scan = res
            self.lblScanSummary.setText(
                f"Найдено ресурсов FastDL: {res['total_files']} ({res['total_mb']:.2f} МБ) | "
                f"Проблем Linux-регистра: {res['uppercase_count']} | Пробелы/недопустимые символы: {res['bad_chars_count']}"
            )
            self.tblFiles.setRowCount(0)
            for item in res["files"][:600]:
                r = self.tblFiles.rowCount()
                self.tblFiles.insertRow(r)
                self.tblFiles.setItem(r, 0, QTableWidgetItem(item["rel_path"]))
                self.tblFiles.setItem(r, 1, QTableWidgetItem(item.get("ext", Path(item["rel_path"]).suffix.lower())))
                kb = float(item.get("size_kb", item.get("size_bytes", 0) / 1024.0))
                self.tblFiles.setItem(r, 2, QTableWidgetItem(f"{kb:.1f}"))
                issues = item.get("issues", [])
                if not issues:
                    if item.get("has_upper"):
                        issues.append("верхний регистр Linux")
                    if item.get("has_bad_chars"):
                        issues.append("пробелы/недопустимые символы")
                st_txt = "✅ OK" if not issues else "⚠️ " + ", ".join(issues)
                st_it = QTableWidgetItem(st_txt)
                st_it.setForeground(QColor("#3BD484" if not issues else "#FFB347"))
                self.tblFiles.setItem(r, 3, st_it)
            if not self.edFastdlOut.text().strip():
                self.edFastdlOut.setText(str(Path(src).parent / "fastdl_mirror"))

        _run_async_dlg(self, "Сканирование ресурсов cstrike/ и аудит Linux-регистра...", scan_cstrike_for_fastdl, _done, "Ошибка сканирования", src)

    def _build_mirror(self) -> None:
        src = self.edCstrike.text().strip()
        dst = self.edFastdlOut.text().strip()
        if not src or not Path(src).is_dir():
            QMessageBox.warning(self, "Нет папки cstrike/", "Выберите папку cstrike/.")
            return
        if not dst:
            dst = str(Path(src).parent / "fastdl_mirror")
            self.edFastdlOut.setText(dst)

        def _done(res: dict[str, Any]) -> None:
            QMessageBox.information(
                self, "Зеркало FastDL готово",
                f"Папка: {res['out_dir']}\n"
                f"Сжато новых/изменённых файлов: {res['compressed_now']}\n"
                f"Пропущено без изменений (кэш): {res['skipped_unchanged']}\n"
                f"Исходный объём: {res['raw_mb']:.2f} МБ → FastDL .bz2: {res['bz2_mb']:.2f} МБ "
                f"(сжатие: {res['ratio_pct']:.1f}%, экономия: {res['saved_mb']:.2f} МБ)",
            )

        _run_async_dlg(
            self, "Инкрементальная сборка .bz2 зеркала FastDL...",
            build_incremental_bz2_mirror, _done, "Ошибка сборки FastDL",
            src, dst,
            compress_bz2=self.chkBz2.isChecked(),
            keep_raw_copy=self.chkKeepRaw.isChecked(),
            lowercase_paths=self.chkLower.isChecked(),
        )

    def _fill_probe_from_scan(self) -> None:
        if not self._last_scan or not self._last_scan.get("files"):
            QMessageBox.information(self, "Нет данных", "Сначала просканируйте папку cstrike/ на первой вкладке.")
            return
        paths = [it["rel_path"] for it in self._last_scan["files"][:40]]
        self.txtProbePaths.setPlainText("\n".join(paths))

    def _run_live_probe(self) -> None:
        url = self.edBaseUrl.text().strip()
        lines = [ln.strip() for ln in self.txtProbePaths.toPlainText().splitlines() if ln.strip()]
        if not url or not lines:
            QMessageBox.warning(self, "Живой тест FastDL", "Введите URL (sv_downloadurl) и хотя бы 1 путь к файлу.")
            return

        def _done(res: dict[str, Any]) -> None:
            ok_total = int(res.get("ok_bz2", 0)) + int(res.get("ok_raw", 0))
            avg_ms = sum(float(x.get("ms", 0)) for x in res["results"]) / max(1, len(res["results"]))
            self.lblProbeSummary.setText(
                f"URL: {res['base_url']} | Доступно (200 OK): {ok_total} (.bz2: {res.get('ok_bz2', 0)}, raw: {res.get('ok_raw', 0)}) | "
                f"Ошибки (404/503/таймаут): {res.get('failed', 0)} | Средний пинг: {avg_ms:.0f} мс"
            )
            self.tblProbe.setRowCount(0)
            for r_it in res["results"]:
                row = self.tblProbe.rowCount()
                self.tblProbe.insertRow(row)
                self.tblProbe.setItem(row, 0, QTableWidgetItem(r_it["rel_path"]))
                code = int(r_it.get("status", 0))
                st = QTableWidgetItem(f"✅ {code} OK" if r_it["ok"] else f"❌ {code or 'ERR'} ({r_it.get('note', 'FAIL')})")
                st.setForeground(QColor("#3BD484" if r_it["ok"] else "#FF6B72"))
                self.tblProbe.setItem(row, 1, st)
                self.tblProbe.setItem(row, 2, QTableWidgetItem(r_it.get("mode", "—")))
                self.tblProbe.setItem(row, 3, QTableWidgetItem(f"{r_it.get('ms', 0)}"))
                kb = float(r_it.get("size_kb", 0.0))
                self.tblProbe.setItem(row, 4, QTableWidgetItem(f"{kb:.1f}" if kb > 0 else "—"))

        _run_async_dlg(self, f"Проверка {len(lines)} файлов по {url}...", probe_live_fastdl_url, _done, "Ошибка проверки FastDL", url, lines)


# ===========================================================================
# 3. FEATURE #4: CS 1.6 First-Person Combat Simulator + 1-Click CS 1.6 Sandbox
# ===========================================================================

class CombatSimulatorDialog(StudioDialog):
    """Feature #4: Interactive CS 1.6 First-Person Combat Simulator (HUD + Fire/Recoil/Flash/WAV) + Safe cstrike_addon/ Test."""

    def __init__(self, mdl: MdlModel | None = None, parent=None) -> None:
        super().__init__(parent)
        self.mdl: MdlModel | None = mdl
        self._seq_map: dict[str, Any] = {}
        self._clip: int = 30
        self._bpammo: int = 90
        self._recoil_kick: float = 0.0
        self._crosshair_spread: float = 0.0
        self._flash_alpha: float = 0.0
        self._action_ticks_left: int = 0
        self._firing_held: bool = False
        self._fire_cooldown: int = 0

        self.setWindowTitle("Симулятор боя CS 1.6 (1-е лицо) + Живой тест в CS 1.6")
        self.resize(1060, 680)

        lay = QVBoxLayout(self)
        lay.setSpacing(7)
        lay.addWidget(_step_banner("Показывает оружие от первого лица с HUD, отдачей, вспышкой и звуками. Затем его можно запустить в настоящей CS 1.6, оригинальные файлы игры не меняются."))

        top = QHBoxLayout()
        self.edMdl = QLineEdit(str(mdl.path) if mdl else "")
        self.edMdl.setReadOnly(True)
        self.edMdl.setPlaceholderText("Выберите v_*.mdl модель оружия (например v_ak47.mdl)...")
        bPick = QPushButton("📂 Открыть v_*.mdl...")
        bPick.clicked.connect(self._pick_mdl)
        top.addWidget(self.edMdl, 1)
        top.addWidget(bPick)
        lay.addLayout(top)

        body = QHBoxLayout()

        # Left: Stacked GL Viewport + Transparent CS 1.6 HUD Overlay
        stage_wrap = QWidget()
        stage_grid = QGridLayout(stage_wrap)
        stage_grid.setContentsMargins(0, 0, 0, 0)

        self.glVp = GoldSrcGLViewport()
        self.glVp.setMinimumSize(640, 440)
        self.glVp.first_person_mode = True
        self.glVp.show_grid = False
        self.glVp.show_cs16_crosshair = False  # Drawn with dynamic spread on HUD layer!
        self.glVp.bg_color = (0.14, 0.17, 0.21, 1.0)

        self.lblHudOverlay = QLabel()
        self.lblHudOverlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        set_qss(self.lblHudOverlay, "background: transparent;")
        self.lblHudOverlay.setScaledContents(True)

        stage_grid.addWidget(self.glVp, 0, 0)
        stage_grid.addWidget(self.lblHudOverlay, 0, 0)

        left_col = QVBoxLayout()
        left_col.addWidget(stage_wrap, 1)

        ctrl_row = QHBoxLayout()
        bFire = QPushButton("🔥 Выстрел (Space)")
        bFire.setProperty("accent", "sparta")
        bFire.setMinimumHeight(36)
        bFire.clicked.connect(self._fire_shot)
        bBurst = QPushButton("🔥🔥 Очередь (3)")
        bBurst.setMinimumHeight(36)
        bBurst.clicked.connect(self._fire_burst)
        bReload = QPushButton("🔄 Перезарядка (R)")
        bReload.setMinimumHeight(36)
        bReload.clicked.connect(self._do_reload)
        bDraw = QPushButton("🔪 Достать (Q)")
        bDraw.setMinimumHeight(36)
        bDraw.clicked.connect(self._do_draw)
        bInspect = QPushButton("✨ Осмотр (F)")
        bInspect.setMinimumHeight(36)
        bInspect.clicked.connect(self._do_inspect)
        for b in (bFire, bBurst, bReload, bDraw, bInspect):
            ctrl_row.addWidget(b, 1)
        left_col.addLayout(ctrl_row)
        body.addLayout(left_col, 3)

        # Right: Sequence bindings + HUD toggles + 1-click CS 1.6 Sandbox Launch
        right_col = QVBoxLayout()

        gb_hud = QGroupBox("1. Настройки HUD и рук")
        hf = QFormLayout(gb_hud)
        self.chkHud = QCheckBox("Показывать HUD CS 1.6 (HP / Патроны / Радар)")
        self.chkHud.setChecked(True)
        self.chkHud.toggled.connect(self._refresh_hud)
        self.chkLeftHand = QCheckBox("Левая рука (cl_righthand 0)")
        self.chkLeftHand.toggled.connect(self._toggle_left_hand)
        self.chkSound = QCheckBox("Воспроизводить звуки event 5004 (.wav)")
        self.chkSound.setChecked(True)
        self.cbIdleSeq = QComboBox()
        self.cbShootSeq = QComboBox()
        self.cbReloadSeq = QComboBox()
        self.cbDrawSeq = QComboBox()
        self.cbInspectSeq = QComboBox()
        hf.addRow(self.chkHud)
        hf.addRow(self.chkLeftHand)
        hf.addRow(self.chkSound)
        hf.addRow("Idle:", self.cbIdleSeq)
        hf.addRow("Shoot:", self.cbShootSeq)
        hf.addRow("Reload:", self.cbReloadSeq)
        hf.addRow("Draw:", self.cbDrawSeq)
        hf.addRow("Inspect:", self.cbInspectSeq)
        right_col.addWidget(gb_hud)

        gb_cs = QGroupBox("2. 🚀 Живой тест в настоящей CS 1.6 (песочница)")
        cf = QFormLayout(gb_cs)
        self.edReplaceRel = QLineEdit("models/v_ak47.mdl")
        cf.addRow("Заменить путь:", self.edReplaceRel)
        self.cbMap = QComboBox()
        self.cbMap.setEditable(True)
        for m in ("de_dust2", "de_inferno", "de_nuke", "aim_map", "fy_pool_day"):
            self.cbMap.addItem(m)
        cf.addRow("Карта теста:", self.cbMap)

        lbl_safe = QLabel("Копирует модель в безопасную папку cstrike_addon/ — оригинальные файлы Steam CS 1.6 не изменяются.")
        lbl_safe.setWordWrap(True)
        set_qss(lbl_safe, "color: #3BD484; font-size: 11px;")
        cf.addRow(lbl_safe)

        bStageOnly = QPushButton("📦 Подготовить песочницу cstrike_addon/")
        bStageOnly.clicked.connect(lambda: self._run_cs16_sandbox(launch=False))
        bLaunchCs = QPushButton("🚀 Запустить тест в CS 1.6 прямо сейчас")
        bLaunchCs.setProperty("accent", "ok")
        bLaunchCs.setMinimumHeight(38)
        bLaunchCs.clicked.connect(lambda: self._run_cs16_sandbox(launch=True))
        bCleanCs = QPushButton("🧹 Очистить песочницу cstrike_addon/")
        bCleanCs.clicked.connect(self._clean_cs16_sandbox)
        cf.addRow(bStageOnly)
        cf.addRow(bLaunchCs)
        cf.addRow(bCleanCs)
        right_col.addWidget(gb_cs)

        self.lblCombatStatus = QLabel("Нажмите Space / «Выстрел», чтобы проверить отдачу, вспышку и звук.")
        self.lblCombatStatus.setWordWrap(True)
        set_qss(self.lblCombatStatus, "color: #F0BA49; font-weight: 600;")
        right_col.addWidget(self.lblCombatStatus)
        right_col.addStretch(1)

        body.addLayout(right_col, 2)
        lay.addLayout(body, 1)

        self._sim_timer = QTimer(self)
        self._sim_timer.timeout.connect(self._tick_sim)
        self._sim_timer.start(40)

        if self.mdl is not None:
            self._load_model(self.mdl)
        else:
            self._refresh_hud()

    def _pick_mdl(self) -> None:
        cs_m = discover_tools().get("cs16_models") or ""
        f, _ = QFileDialog.getOpenFileName(self, "Выберите v_*.mdl модель оружия", cs_m, "CS 1.6 MDL (*.mdl *.MDL)")
        if f:
            self._load_model(parse_mdl(f))

    def _load_model(self, mdl: MdlModel) -> None:
        self.mdl = mdl
        self.edMdl.setText(str(mdl.path))
        self.glVp.set_primary_model(mdl, preserve_camera=True)
        self.glVp.set_camera_preset("fpv")
        self.glVp.show_grid = False
        QTimer.singleShot(60, lambda: self.glVp.set_camera_preset("fpv"))
        self._seq_map = detect_weapon_combat_sequences(mdl)

        for cb in (self.cbIdleSeq, self.cbShootSeq, self.cbReloadSeq, self.cbDrawSeq, self.cbInspectSeq):
            cb.clear()
            for s in mdl.sequences:
                cb.addItem(f"[{s.index}] {s.label}", s.index)

        def _sel(cb: QComboBox, idx: int | None) -> None:
            if idx is not None:
                pos = cb.findData(int(idx))
                if pos >= 0:
                    cb.setCurrentIndex(pos)

        _sel(self.cbIdleSeq, self._seq_map.get("idle"))
        sh_i = self._seq_map.get("shoot")
        if sh_i is None and self._seq_map.get("shoots_all"):
            sh_i = self._seq_map["shoots_all"][0]
        _sel(self.cbShootSeq, sh_i)
        _sel(self.cbReloadSeq, self._seq_map.get("reload"))
        _sel(self.cbDrawSeq, self._seq_map.get("draw"))
        _sel(self.cbInspectSeq, self._seq_map.get("inspect"))

        stem = mdl.path.name.lower()
        if stem.startswith(("v_", "p_", "w_")):
            self.edReplaceRel.setText(f"models/{stem}")
        else:
            self.edReplaceRel.setText(f"models/v_{mdl.path.stem.lower()}.mdl")

        idle_i = self.cbIdleSeq.currentData()
        if idle_i is not None:
            self.glVp.set_sequence(int(idle_i))
        self._refresh_hud()

    def _play_seq_and_sound(self, seq_idx: int | None, ticks: int = 18) -> None:
        if self.mdl is None or seq_idx is None:
            return
        si = int(seq_idx)
        self.glVp.set_sequence(si)
        self.glVp.set_frame(0.0)
        self._action_ticks_left = ticks
        if self.chkSound.isChecked():
            wav = resolve_sequence_wav_path(self.mdl, si)
            if wav is not None and wav.is_file():
                try:
                    play_wav_async(wav)
                except Exception:
                    pass

    def _fire_shot(self) -> None:
        if self._clip <= 0:
            self._do_reload()
            return
        self._clip = max(0, self._clip - 1)
        self._recoil_kick = min(6.5, self._recoil_kick + 2.8)
        self._crosshair_spread = min(1.0, self._crosshair_spread + 0.42)
        self._flash_alpha = 1.0
        self._play_seq_and_sound(self.cbShootSeq.currentData(), ticks=14)
        self.lblCombatStatus.setText(f"Выстрел. Патроны: {self._clip} / {self._bpammo}")
        self._refresh_hud()

    def _fire_burst(self) -> None:
        self._fire_shot()
        QTimer.singleShot(110, self._fire_shot)
        QTimer.singleShot(220, self._fire_shot)

    def _do_reload(self) -> None:
        need = 30 - self._clip
        take = min(need, self._bpammo)
        self._clip += take
        self._bpammo = max(0, self._bpammo - take)
        if self._bpammo == 0 and self._clip == 0:
            self._clip, self._bpammo = 30, 90
        self._play_seq_and_sound(self.cbReloadSeq.currentData(), ticks=42)
        self.lblCombatStatus.setText(f"Перезарядка завершена: {self._clip} / {self._bpammo}")
        self._refresh_hud()

    def _do_draw(self) -> None:
        self._play_seq_and_sound(self.cbDrawSeq.currentData(), ticks=24)
        self.lblCombatStatus.setText("Анимация доставания оружия (Draw)")

    def _do_inspect(self) -> None:
        self._play_seq_and_sound(self.cbInspectSeq.currentData(), ticks=48)
        self.lblCombatStatus.setText("Анимация осмотра оружия (Inspect)")

    def _toggle_left_hand(self, checked: bool) -> None:
        self.glVp.fpv_left_hand = bool(checked)
        self.glVp.update()

    def _tick_sim(self) -> None:
        dirty = False
        if self._flash_alpha > 0.01:
            self._flash_alpha = max(0.0, self._flash_alpha - 0.28)
            dirty = True
        if self._crosshair_spread > 0.01:
            self._crosshair_spread = max(0.0, self._crosshair_spread - 0.06)
            dirty = True
        if self._recoil_kick > 0.01:
            self._recoil_kick = max(0.0, self._recoil_kick - 0.45)
            self.glVp.preview_transform = (0.0, -self._recoil_kick * 0.35, self._recoil_kick * 0.14, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0)
            self.glVp.update()
        elif self.glVp.preview_transform[1] != 0.0:
            self.glVp.preview_transform = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0)
            self.glVp.update()
        if self._action_ticks_left > 0:
            self._action_ticks_left -= 1
            if self._action_ticks_left == 0 and self.mdl is not None:
                idle_i = self.cbIdleSeq.currentData()
                if idle_i is not None:
                    self.glVp.set_sequence(int(idle_i))
        if dirty:
            self._refresh_hud()

    def _refresh_hud(self) -> None:
        if not self.chkHud.isChecked():
            self.lblHudOverlay.clear()
            return
        w = max(320, self.glVp.width())
        h = max(220, self.glVp.height())
        wname = self.mdl.path.stem.upper() if self.mdl else "AK-47"
        im = render_cs16_hud_overlay_rgba(
            w, h,
            hp=100, armor=100,
            clip=self._clip, bpammo=self._bpammo,
            money=16000, weapon_name=wname,
            show_radar=True, show_crosshair=True,
            crosshair_spread=self._crosshair_spread,
            muzzle_flash_alpha=self._flash_alpha,
        )
        arr = np.asarray(im, dtype=np.uint8)
        self.lblHudOverlay.setPixmap(_rgba_np_to_pixmap(arr))

    def _run_cs16_sandbox(self, launch: bool) -> None:
        if self.mdl is None:
            QMessageBox.warning(self, "Нет модели", "Сначала откройте модель оружия .mdl.")
            return
        try:
            res = stage_model_for_cs16_test(
                self.mdl.path,
                replace_rel_path=self.edReplaceRel.text().strip(),
                map_name=self.cbMap.currentText().strip() or "de_dust2",
                launch=launch,
            )
            cmd_s = " ".join(res.get("command") or [])
            msg = (
                f"Модель скопирована в безопасную песочницу:\n{res['staged_path']}\n\n"
                f"Команда запуска CS 1.6:\n{cmd_s}"
            )
            if launch and res.get("launched"):
                msg += "\n\nHalf-Life / CS 1.6 запущена."
            QMessageBox.information(self, "Песочница CS 1.6 готова", msg)
        except Exception as exc:
            QMessageBox.warning(self, "Тест в CS 1.6", friendly_error(exc))

    def _clean_cs16_sandbox(self) -> None:
        res = cleanup_cs16_test_sandbox()
        QMessageBox.information(
            self, "Очистка песочницы",
            f"Удалено тестовых файлов: {res.get('removed', 0)}\nПапка cstrike_addon/ чиста."
        )

    def keyPressEvent(self, ev) -> None:
        k = ev.key()
        if k == Qt.Key.Key_Space:
            self._fire_shot()
            return
        if k == Qt.Key.Key_R:
            self._do_reload()
            return
        if k == Qt.Key.Key_Q:
            self._do_draw()
            return
        if k == Qt.Key.Key_F:
            self._do_inspect()
            return
        super().keyPressEvent(ev)

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        QTimer.singleShot(40, lambda: (self.glVp.set_camera_preset("fpv"), self._refresh_hud()))

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._refresh_hud()

    def closeEvent(self, ev) -> None:
        self._sim_timer.stop()
        super().closeEvent(ev)


# ===========================================================================
# 4. FEATURE #5: Hats / Wings / Masks Pack Builder (1..40 -> 1 precache slot)
# ===========================================================================

class HatsPackBuilderDialog(StudioDialog):
    """Feature #5: Combine 1..40 hats/wings/masks into 1 single sparta_hats_pack.mdl + ReAPI /hats plugin + cstrike ZIP."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._items: list[HatSlotItem] = []
        self._last_out_dir: Path | None = None
        self.setWindowTitle("Конструктор пака шапок / крыльев / масок (1 Precache слот + ReAPI /hats)")
        self.resize(1040, 680)

        lay = QVBoxLayout(self)
        lay.setSpacing(7)
        lay.addWidget(_step_banner("Объединяет до 40 шапок, масок и крыльев в один файл .mdl, то есть в один слот precache, и пишет плагин меню /hats с поддержкой VIP."))

        top_g = QGroupBox("1. Настройки пака и плагина /hats")
        tf = QGridLayout(top_g)
        self.edPackName = QLineEdit("sparta_hats_pack")
        self.edPackName.setMinimumWidth(160)
        self.edChatCmd = QLineEdit("hats")
        self.edChatCmd.setMaximumWidth(110)
        self.cbVipFlag = QComboBox()
        for fk, flbl in AMXX_ACCESS_FLAGS:
            self.cbVipFlag.addItem(flbl, fk)
        idx_h = self.cbVipFlag.findData("ADMIN_LEVEL_H")
        if idx_h >= 0:
            self.cbVipFlag.setCurrentIndex(idx_h)

        self.edRefPlayer = QLineEdit()
        refs = find_reference_player_models()
        if refs:
            first_ref = refs[0][1] if isinstance(refs[0], tuple) else refs[0]
            self.edRefPlayer.setText(str(first_ref))
        bPickRef = QPushButton("...")
        bPickRef.setFixedWidth(36)
        bPickRef.clicked.connect(self._pick_ref_player)

        self.chkCompileAmxx = QCheckBox("Скомпилировать .amxx (amxxpc)")
        self.chkCompileAmxx.setChecked(True)
        self.chkMakeZip = QCheckBox("Собрать готовый ZIP cstrike/")
        self.chkMakeZip.setChecked(True)

        tf.addWidget(QLabel("Имя файла пака:"), 0, 0)
        tf.addWidget(self.edPackName, 0, 1)
        tf.addWidget(QLabel("Команда в чате (/):"), 0, 2)
        tf.addWidget(self.edChatCmd, 0, 3)
        tf.addWidget(QLabel("VIP-флаг:"), 0, 4)
        tf.addWidget(self.cbVipFlag, 0, 5)

        ref_r = QHBoxLayout()
        ref_r.addWidget(self.edRefPlayer, 1)
        ref_r.addWidget(bPickRef)
        tf.addWidget(QLabel("Скелет игрока (ref):"), 1, 0)
        tf.addLayout(ref_r, 1, 1, 1, 3)
        tf.addWidget(self.chkCompileAmxx, 1, 4)
        tf.addWidget(self.chkMakeZip, 1, 5)
        lay.addWidget(top_g)

        # Toolbar for slots
        tb_r = QHBoxLayout()
        bAdd = QPushButton("➕ Добавить шапки / крылья / маски (.mdl / .obj / .glb)...")
        bAdd.setProperty("accent", "sparta")
        bAdd.clicked.connect(self._add_hats)
        self.cbAnchorPreset = QComboBox()
        for pk, pcfg in HAT_ANCHOR_PRESETS.items():
            self.cbAnchorPreset.addItem(pcfg["label"], pk)
        bApplyPreset = QPushButton("Применить пресет якоря к строке")
        bApplyPreset.clicked.connect(self._apply_preset_to_row)
        bDel = QPushButton("🗑 Удалить")
        bDel.clicked.connect(self._remove_row)
        bClear = QPushButton("Очистить")
        bClear.clicked.connect(self._clear_all)
        tb_r.addWidget(bAdd, 2)
        tb_r.addWidget(self.cbAnchorPreset, 1)
        tb_r.addWidget(bApplyPreset)
        tb_r.addWidget(bDel)
        tb_r.addWidget(bClear)
        lay.addLayout(tb_r)

        self.tblHats = QTableWidget(0, 7)
        self.tblHats.setProperty("emptyText", "Добавьте модели шапок .mdl")
        self.tblHats.setHorizontalHeaderLabels(["#", "Название в /hats", "Файл", "Кость", "Сдвиг Z", "Масштаб", "Только VIP"])
        self.tblHats.verticalHeader().setVisible(False)
        hdr = self.tblHats.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.tblHats, 1)

        self.txtLog = QPlainTextEdit()
        self.txtLog.setReadOnly(True)
        self.txtLog.setMaximumHeight(110)
        self.txtLog.setPlaceholderText("Здесь появится отчёт сборки пака, компиляции .amxx и экономии precache-слотов...")
        lay.addWidget(self.txtLog)

        bot = QHBoxLayout()
        bBuild = QPushButton("🔨 Собрать 1 пак .mdl + ReAPI /hats (.sma/.amxx) + ZIP...")
        bBuild.setProperty("accent", "ok")
        bBuild.setMinimumHeight(40)
        bBuild.clicked.connect(self._build_pack)
        bOpen = QPushButton("📂 Открыть папку")
        bOpen.clicked.connect(lambda: _open_folder_os(self._last_out_dir) if self._last_out_dir else None)
        bot.addWidget(bBuild, 3)
        bot.addWidget(bOpen, 1)
        lay.addLayout(bot)

    def _pick_ref_player(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите эталонную модель игрока (sas.mdl / urban.mdl)", "", "CS 1.6 MDL (*.mdl)")
        if f:
            self.edRefPlayer.setText(f)

    def _add_hats(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "Выберите 1..40 моделей шапок, масок или крыльев", "",
            "3D / MDL (*.mdl *.MDL *.obj *.glb *.gltf *.stl *.ply);;Все файлы (*.*)",
        )
        if not files:
            return
        pk = str(self.cbAnchorPreset.currentData() or "head_hat")
        pcfg = HAT_ANCHOR_PRESETS.get(pk, HAT_ANCHOR_PRESETS["head_hat"])
        ox, oy, oz = pcfg["offset"]
        for fp in files:
            if len(self._items) >= 40:
                break
            p = Path(fp)
            self._items.append(HatSlotItem(
                src_path=str(p),
                display_name=p.stem.replace("_", " ").title(),
                bone_name=str(pcfg["bone"]),
                tx=float(ox),
                ty=float(oy),
                tz=float(oz),
                scale=float(pcfg.get("scale", 1.0)),
                vip_only=False,
            ))
        self._refresh_table()

    def _refresh_table(self) -> None:
        self.tblHats.setRowCount(0)
        for i, it in enumerate(self._items):
            r = self.tblHats.rowCount()
            self.tblHats.insertRow(r)
            num_it = QTableWidgetItem(str(i + 1))
            num_it.setFlags(num_it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.tblHats.setItem(r, 0, num_it)
            self.tblHats.setItem(r, 1, QTableWidgetItem(it.display_name))
            fn_it = QTableWidgetItem(Path(it.src_path).name)
            fn_it.setFlags(fn_it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.tblHats.setItem(r, 2, fn_it)
            self.tblHats.setItem(r, 3, QTableWidgetItem(it.bone_name))
            self.tblHats.setItem(r, 4, QTableWidgetItem(f"{it.tz:.1f}"))
            self.tblHats.setItem(r, 5, QTableWidgetItem(f"{it.scale:.2f}"))
            chk = QCheckBox()
            chk.setChecked(it.vip_only)
            self.tblHats.setCellWidget(r, 6, chk)

    def _sync_from_table(self) -> None:
        for r, it in enumerate(self._items):
            if r >= self.tblHats.rowCount():
                break
            t_nm = self.tblHats.item(r, 1)
            t_bn = self.tblHats.item(r, 3)
            t_tz = self.tblHats.item(r, 4)
            t_sc = self.tblHats.item(r, 5)
            w_vip = self.tblHats.cellWidget(r, 6)
            if t_nm:
                it.display_name = t_nm.text().strip() or it.display_name
            if t_bn:
                it.bone_name = t_bn.text().strip() or it.bone_name
            try:
                it.tz = float(t_tz.text()) if t_tz else it.tz
            except ValueError:
                pass
            try:
                it.scale = max(0.05, float(t_sc.text())) if t_sc else it.scale
            except ValueError:
                pass
            if isinstance(w_vip, QCheckBox):
                it.vip_only = w_vip.isChecked()

    def _apply_preset_to_row(self) -> None:
        self._sync_from_table()
        r = self.tblHats.currentRow()
        if not (0 <= r < len(self._items)):
            return
        pk = str(self.cbAnchorPreset.currentData() or "head_hat")
        pcfg = HAT_ANCHOR_PRESETS.get(pk, HAT_ANCHOR_PRESETS["head_hat"])
        ox, oy, oz = pcfg["offset"]
        self._items[r].bone_name = str(pcfg["bone"])
        self._items[r].tx = float(ox)
        self._items[r].ty = float(oy)
        self._items[r].tz = float(oz)
        self._refresh_table()
        self.tblHats.selectRow(r)

    def _remove_row(self) -> None:
        self._sync_from_table()
        r = self.tblHats.currentRow()
        if 0 <= r < len(self._items):
            self._items.pop(r)
            self._refresh_table()

    def _clear_all(self) -> None:
        self._items.clear()
        self._refresh_table()

    def _build_pack(self) -> None:
        self._sync_from_table()
        if not self._items:
            QMessageBox.warning(self, "Пустой список", "Добавьте хотя бы 1 модель шапки / крыльев / маски.")
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Выберите папку для сохранения готового пака шапок")
        if not out_dir:
            return
        self._last_out_dir = Path(out_dir)

        def _done(res: dict[str, Any]) -> None:
            saved_slots = max(0, int(res["hats_count"]) - 1)
            lines = [
                f"Пак шапок собран: {res['mdl_path']} ({res['mdl_size'] / 1024.0:.1f} КБ)",
                f"Экономия precache: {res['hats_count']} аксессуаров → всего 1 слот (сэкономлено {saved_slots} слотов!)",
                f"Исходник ReAPI плагина: {res['sma_path']}",
            ]
            comp = res.get("compile") or {}
            if comp.get("ok"):
                lines.append(f"Скомпилировано amxxpc: {comp.get('amxx_path')} (0 ошибок!)")
            elif comp.get("log"):
                lines.append(f"Лог компилятора AMXX: {str(comp.get('log'))[:300]}")
            if res.get("zip_path"):
                lines.append(f"Архив для сервера (cstrike/): {res['zip_path']}")
            self.txtLog.setPlainText("\n".join(lines))
            QMessageBox.information(self, "Пак шапок готов", "\n".join(lines))

        _run_async_dlg(
            self, f"Сборка пака из {len(self._items)} аксессуаров + ReAPI /hats...",
            build_hats_pack_bundle, _done, "Ошибка сборки пака шапок",
            list(self._items), out_dir,
            pack_name=self.edPackName.text().strip() or "sparta_hats_pack",
            chat_cmd=self.edChatCmd.text().strip().lstrip("/") or "hats",
            vip_flag=str(self.cbVipFlag.currentData() or "ADMIN_LEVEL_H"),
            ref_player_mdl_path=self.edRefPlayer.text().strip() or None,
            try_compile_amxx=self.chkCompileAmxx.isChecked(),
            also_create_zip=self.chkMakeZip.isChecked(),
        )


# ===========================================================================
# 5. FEATURE #6: HD Texture Remaster with Interactive Before/After Split Slider
# ===========================================================================

class BeforeAfterSplitWidget(QWidget):
    """Interactive Before / After comparison canvas with draggable golden split divider."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(460, 420)
        self.setMouseTracking(True)
        self._before_pix: QPixmap | None = None
        self._after_pix: QPixmap | None = None
        self._split: float = 0.5
        self._dragging: bool = False

    def set_images(self, before_rgba: np.ndarray, after_rgba: np.ndarray) -> None:
        self._before_pix = _rgba_np_to_pixmap(before_rgba)
        self._after_pix = _rgba_np_to_pixmap(after_rgba)
        self.update()

    def _img_rect(self) -> QRectF:
        pad = 14.0
        aw = max(40.0, float(self.width()) - pad * 2.0)
        ah = max(40.0, float(self.height()) - pad * 2.0)
        if self._after_pix is None or self._after_pix.isNull():
            return QRectF(pad, pad, aw, ah)
        asp = float(self._after_pix.width()) / float(max(1, self._after_pix.height()))
        if aw / ah > asp:
            rh = ah
            rw = rh * asp
        else:
            rw = aw
            rh = rw / max(0.05, asp)
        return QRectF((self.width() - rw) * 0.5, (self.height() - rh) * 0.5, rw, rh)

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.fillRect(self.rect(), QColor("#0B0F17"))
        r = self._img_rect()
        if self._before_pix is None or self._after_pix is None:
            p.setPen(QColor("#8B9BB6"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Нет текстуры для ремастера")
            p.end()
            return

        split_x = r.left() + self._split * r.width()

        # Left side: BEFORE (pixelated upscale to show original raw quality honestly)
        p.save()
        p.setClipRect(QRectF(r.left(), r.top(), max(0.0, split_x - r.left()), r.height()))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        p.drawPixmap(r.toRect(), self._before_pix)
        p.restore()

        # Right side: AFTER (HD remaster quantized to real 256 GoldSrc colors)
        p.save()
        p.setClipRect(QRectF(split_x, r.top(), max(0.0, r.right() - split_x), r.height()))
        p.drawPixmap(r.toRect(), self._after_pix)
        p.restore()

        # Outer frame
        p.setPen(QPen(QColor("#2A364B"), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r)

        # Golden divider line + draggable pill handle
        p.setPen(QPen(QColor("#F0BA49"), 2.4))
        p.drawLine(QPointF(split_x, r.top()), QPointF(split_x, r.bottom()))
        cy = r.center().y()
        p.setBrush(QColor("#F0BA49"))
        p.setPen(QPen(QColor("#0B0F17"), 1.5))
        p.drawRoundedRect(QRectF(split_x - 16.0, cy - 12.0, 32.0, 24.0), 10.0, 10.0)
        p.setPen(QColor("#0B0F17"))
        p.drawText(QRectF(split_x - 16.0, cy - 12.0, 32.0, 24.0), Qt.AlignmentFlag.AlignCenter, "◀▶")

        # Corner badges
        for bx, bw, txt, col in ((r.left() + 8, 128, "ДО (Оригинал)", "#DCE6F5"), (r.right() - 156, 148, "ПОСЛЕ (HD GoldSrc)", "#F0BA49")):
            box = QRectF(bx, r.top() + 8, bw, 24)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(11, 15, 23, 210))
            p.drawRoundedRect(box, 5.0, 5.0)
            p.setPen(QColor(col))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, txt)
        p.end()

    def _update_split(self, mx: float) -> None:
        r = self._img_rect()
        self._split = max(0.02, min(0.98, (mx - r.left()) / max(1.0, r.width())))
        self.update()

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._update_split(float(qt_event_pos(ev).x()))

    def mouseMoveEvent(self, ev) -> None:
        if self._dragging:
            self._update_split(float(qt_event_pos(ev).x()))

    def mouseReleaseEvent(self, _ev) -> None:
        self._dragging = False


class TextureRemasterDialog(StudioDialog):
    """Feature #6: HD Texture Remaster (128/256 -> 512px) with Before/After Slider & 6 Procedural Material Grains."""

    mdlUpdated = Signal(str)

    def __init__(self, mdl: MdlModel, initial_tex_idx: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.mdl = mdl
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._recompute_preview)

        self.setWindowTitle(f"HD-Ремастер текстур CS 1.6 (До / После) — {mdl.path.name}")
        self.resize(1040, 680)

        lay = QVBoxLayout(self)
        lay.setSpacing(7)
        lay.addWidget(_step_banner("Повышает чёткость старых текстур до 512×512, убирает следы сжатия и добавляет фактуру. Потяните золотую линию, чтобы сравнить."))

        body = QHBoxLayout()

        self.splitCanvas = BeforeAfterSplitWidget()
        body.addWidget(self.splitCanvas, 3)

        right = QVBoxLayout()
        gb = QGroupBox("Параметры HD-ремастера")
        fm = QFormLayout(gb)

        self.cbTex = QComboBox()
        for t in mdl.textures:
            self.cbTex.addItem(f"[{t.index}] {t.name} ({t.width}×{t.height})", t.index)
        if 0 <= initial_tex_idx < self.cbTex.count():
            self.cbTex.setCurrentIndex(initial_tex_idx)
        self.cbTex.currentIndexChanged.connect(lambda: self._schedule_preview(15))
        fm.addRow("Текстура:", self.cbTex)

        self.cbScale = QComboBox()
        self.cbScale.addItem("Авто-HD до 512×512 (макс. GoldSrc)", "auto_512")
        self.cbScale.addItem("Увеличить ровно 2× (лимит 512px)", "2x")
        self.cbScale.addItem("Оставить исходный размер (только чистка/резкость)", "keep")
        self.cbScale.currentIndexChanged.connect(lambda: self._schedule_preview(15))
        fm.addRow("Разрешение:", self.cbScale)

        def _slider_row(mn: int, mx: int, val: int, fmt) -> tuple[QSlider, QLabel, QHBoxLayout]:
            s = QSlider(Qt.Orientation.Horizontal)
            s.setRange(mn, mx)
            s.setValue(val)
            lb = QLabel(fmt(val))
            lb.setMinimumWidth(46)
            s.valueChanged.connect(lambda v: (lb.setText(fmt(v)), self._schedule_preview(60)))
            h = QHBoxLayout()
            h.addWidget(s, 1)
            h.addWidget(lb)
            return s, lb, h

        self.sldDenoise, _, r_dn = _slider_row(0, 100, 35, lambda v: f"{v}%")
        self.sldSharp, _, r_sh = _slider_row(0, 150, 70, lambda v: f"{v}%")
        self.sldContrast, _, r_ct = _slider_row(70, 160, 110, lambda v: f"{v / 100.0:.2f}×")
        self.sldSat, _, r_st = _slider_row(50, 160, 108, lambda v: f"{v / 100.0:.2f}×")
        fm.addRow("Шумодав:", r_dn)
        fm.addRow("Резкость:", r_sh)
        fm.addRow("Контраст:", r_ct)
        fm.addRow("Насыщенность:", r_st)

        self.cbGrain = QComboBox()
        for gk, gcfg in MATERIAL_GRAIN_PRESETS.items():
            self.cbGrain.addItem(gcfg["name_ru"], gk)
        self.cbGrain.currentIndexChanged.connect(lambda: self._schedule_preview(20))
        fm.addRow("Фактура материала:", self.cbGrain)

        self.sldGrainStr, _, r_gs = _slider_row(0, 100, 25, lambda v: f"{v}%")
        fm.addRow("Сила фактуры:", r_gs)
        right.addWidget(gb)

        self.lblMetrics = QLabel("Расчёт превью...")
        self.lblMetrics.setWordWrap(True)
        set_qss(self.lblMetrics, "color: #F0BA49; font-weight: 600;")
        right.addWidget(self.lblMetrics)

        bApplyOne = QPushButton("💾 Применить ремастер к этой текстуре → .mdl...")
        bApplyOne.setProperty("accent", "sparta")
        bApplyOne.setMinimumHeight(38)
        bApplyOne.clicked.connect(lambda: self._apply_to_mdl(all_textures=False))
        right.addWidget(bApplyOne)

        bApplyAll = QPushButton("⚡ HD-Ремастер всех текстур модели сразу → .mdl...")
        bApplyAll.setProperty("accent", "ok")
        bApplyAll.setMinimumHeight(40)
        bApplyAll.clicked.connect(lambda: self._apply_to_mdl(all_textures=True))
        right.addWidget(bApplyAll)
        right.addStretch(1)

        body.addLayout(right, 2)
        lay.addLayout(body, 1)

        self._recompute_preview()

    def _schedule_preview(self, ms: int = 50) -> None:
        self._preview_timer.start(ms)

    def _params(self) -> dict[str, Any]:
        return {
            "target_mode": str(self.cbScale.currentData() or "auto_512"),
            "denoise": self.sldDenoise.value() / 100.0,
            "sharpen": self.sldSharp.value() / 100.0,
            "contrast": self.sldContrast.value() / 100.0,
            "saturation": self.sldSat.value() / 100.0,
            "material_grain": str(self.cbGrain.currentData() or "none"),
            "grain_strength": self.sldGrainStr.value() / 100.0,
        }

    def _recompute_preview(self) -> None:
        if not self.mdl.textures:
            return
        ti = int(self.cbTex.currentData() or 0)
        tex = self.mdl.textures[ti]
        base = tex.to_rgba_array()
        is_masked = tex.name.startswith("{") or bool(tex.flags & 0x40)
        res = remaster_texture_rgba(base, is_masked=is_masked, **self._params())
        # Show real GoldSrc 256-color quantized preview so there are zero surprises in CS 1.6!
        after_q = np.asarray(res["goldsrc_rgba"], dtype=np.uint8)
        self.splitCanvas.set_images(base, after_q)
        self.lblMetrics.setText(
            f"Размер: {tex.width}×{tex.height} → {res['width']}×{res['height']} px | "
            f"Качество палитры GoldSrc PSNR: {res['psnr_db']:.1f} dB"
        )

    def _apply_to_mdl(self, all_textures: bool) -> None:
        if not self.mdl.textures:
            return
        t_list = None if all_textures else [int(self.cbTex.currentData() or 0)]
        default_out = str(self.mdl.path.with_name(f"{self.mdl.path.stem}_hd.mdl"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить HD-ремастер модели (.mdl)", default_out, "CS 1.6 MDL (*.mdl)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            self.mdlUpdated.emit(str(res["mdl_path"]))
            QMessageBox.information(
                self, "HD-Ремастер готов",
                f"Файл сохранён: {res['mdl_path']} ({res['mdl_size'] / 1024.0:.1f} КБ)\n"
                f"Обновлено текстур: {res['remastered_count']} шт. (средний PSNR: {res['avg_psnr_db']:.1f} dB)",
            )
            self.accept()

        p = self._params()
        _run_async_dlg(
            self, "Применение HD-ремастера и сборка .mdl...",
            apply_remaster_to_mdl_binary, _done, "Ошибка HD-ремастера",
            self.mdl.path, t_list, out_p,
            target_mode=p["target_mode"],
            denoise=p["denoise"],
            sharpen=p["sharpen"],
            contrast=p["contrast"],
            saturation=p["saturation"],
            material_grain=p["material_grain"],
            grain_strength=p["grain_strength"],
            create_backup=True,
        )


# ===========================================================================
# 6. FEATURE #8: Animation Donor Transplant + Visual Bone Pose Tweaker
# ===========================================================================

class AnimDonorTweakerDialog(StudioDialog):
    """Feature #8: Pure-Python GoldSrc RLE mstudioanim_t Bone Pose Tweaker + Cross-MDL Sequence Donor Transplant."""

    mdlUpdated = Signal(str)

    def __init__(self, mdl: MdlModel, parent=None) -> None:
        super().__init__(parent)
        self.mdl = mdl
        self._donor_mdl: MdlModel | None = None
        self.setWindowTitle(f"Донор анимаций и Твикер поз оружия/рук — {mdl.path.name}")
        self.resize(980, 650)

        lay = QVBoxLayout(self)
        lay.setSpacing(7)
        lay.addWidget(_step_banner("Меняет положение и отдачу оружия, добавляет плавное движение в idle или переносит анимации с другой модели. studiomdl.exe не нужен."))

        self.tabs = QTabWidget()
        set_qss(self.tabs, "QTabBar::tab { font-weight: normal; padding: 6px 14px; }")

        # --- Tab 1: Visual Sequence Bone Pose Tweaker ---
        t1 = QWidget()
        l1 = QVBoxLayout(t1)
        gb1 = QGroupBox("Настройка позы выбранной анимации и кости")
        f1 = QFormLayout(gb1)

        self.cbSeq = QComboBox()
        for s in mdl.sequences:
            self.cbSeq.addItem(f"[{s.index}] {s.label} ({s.numframes} к., {s.fps:.0f} FPS)", s.index)
        f1.addRow("Анимация (Sequence):", self.cbSeq)

        self.cbBone = QComboBox()
        for b in mdl.bones:
            self.cbBone.addItem(f"[{b.index}] {b.name}", b.index)
        f1.addRow("Кость (обычно [0] корневая / рука):", self.cbBone)

        pos_r = QHBoxLayout()
        self.spPos = []
        for ax in ("ΔX", "ΔY", "ΔZ"):
            sp = QDoubleSpinBox()
            sp.setRange(-40.0, 40.0)
            sp.setSingleStep(0.25)
            sp.setDecimals(2)
            sp.setPrefix(f"{ax}: ")
            self.spPos.append(sp)
            pos_r.addWidget(sp)
        f1.addRow("Сдвиг позиции (юниты):", pos_r)

        rot_r = QHBoxLayout()
        self.spRot = []
        for ax in ("ΔRX", "ΔRY", "ΔRZ"):
            sp = QDoubleSpinBox()
            sp.setRange(-90.0, 90.0)
            sp.setSingleStep(1.0)
            sp.setDecimals(1)
            sp.setPrefix(f"{ax}: ")
            sp.setSuffix("°")
            self.spRot.append(sp)
            rot_r.addWidget(sp)
        f1.addRow("Поворот кости (°):", rot_r)

        self.spBreath = QDoubleSpinBox()
        self.spBreath.setRange(0.0, 4.0)
        self.spBreath.setSingleStep(0.1)
        self.spBreath.setDecimals(2)
        self.spBreath.setValue(0.0)
        self.spBreath.setSuffix(" ед. (плавное покачивание Z в idle)")
        f1.addRow("Дыхание (Idle Breathing):", self.spBreath)

        self.spRecoil = QDoubleSpinBox()
        self.spRecoil.setRange(0.1, 3.0)
        self.spRecoil.setSingleStep(0.1)
        self.spRecoil.setDecimals(2)
        self.spRecoil.setValue(1.0)
        self.spRecoil.setSuffix("× (0.5 = мягче, 1.5 = жёстче)")
        f1.addRow("Масштаб движения / отдачи:", self.spRecoil)
        l1.addWidget(gb1)

        bTweak = QPushButton("💾 Записать правку анимации в .mdl (бинарно RLE)...")
        bTweak.setProperty("accent", "ok")
        bTweak.setMinimumHeight(40)
        bTweak.clicked.connect(self._apply_tweak)
        l1.addWidget(bTweak)
        l1.addStretch(1)
        self.tabs.addTab(t1, "🎛 Твикер поз оружия / дыхания")

        # --- Tab 2: Cross-MDL Animation Donor Transplant ---
        t2 = QWidget()
        l2 = QVBoxLayout(t2)

        r_dn = QHBoxLayout()
        self.edDonor = QLineEdit()
        self.edDonor.setReadOnly(True)
        self.edDonor.setPlaceholderText("Выберите модель-донор .mdl (с красивыми draw / reload / inspect)...")
        bPickDonor = QPushButton("📂 Выбрать донор .mdl...")
        bPickDonor.setProperty("accent", "sparta")
        bPickDonor.clicked.connect(self._pick_donor)
        r_dn.addWidget(self.edDonor, 1)
        r_dn.addWidget(bPickDonor)
        l2.addLayout(r_dn)

        self.lblDonorCompat = QLabel("Откройте донорскую .mdl — программа автоматически сопоставит кости по именам и порядку.")
        set_qss(self.lblDonorCompat, "color: #F0BA49; font-weight: 600;")
        l2.addWidget(self.lblDonorCompat)

        self.tblDonorSeqs = QTableWidget(0, 5)
        self.tblDonorSeqs.setProperty("emptyText", "Выберите модель-донор")
        self.tblDonorSeqs.setHorizontalHeaderLabels(["Перенести", "Имя анимации", "Кадров", "FPS", "События (5004)"])
        self.tblDonorSeqs.verticalHeader().setVisible(False)
        self.tblDonorSeqs.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tblDonorSeqs.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for ci in (2, 3, 4):
            self.tblDonorSeqs.horizontalHeader().setSectionResizeMode(ci, QHeaderView.ResizeMode.ResizeToContents)
        l2.addWidget(self.tblDonorSeqs, 1)

        opt_r = QHBoxLayout()
        self.chkReplaceNames = QCheckBox("Заменять анимации с совпадающим именем")
        self.chkReplaceNames.setChecked(True)
        self.chkCopyEvents = QCheckBox("Перенести события и звуки (event 5004)")
        self.chkCopyEvents.setChecked(True)
        bSelKey = QPushButton("Выбрать draw/reload/inspect")
        bSelKey.clicked.connect(self._select_key_donor_seqs)
        opt_r.addWidget(self.chkReplaceNames)
        opt_r.addWidget(self.chkCopyEvents)
        opt_r.addStretch(1)
        opt_r.addWidget(bSelKey)
        l2.addLayout(opt_r)

        bTransplant = QPushButton("🧬 Перенести выбранные анимации с донора в текущую модель (.mdl)...")
        bTransplant.setProperty("accent", "ok")
        bTransplant.setMinimumHeight(40)
        bTransplant.clicked.connect(self._do_transplant)
        l2.addWidget(bTransplant)
        self.tabs.addTab(t2, "🧬 Донор анимаций (v_A → v_B)")

        lay.addWidget(self.tabs, 1)

    def _apply_tweak(self) -> None:
        si = int(self.cbSeq.currentData() or 0)
        bi = int(self.cbBone.currentData() or 0)
        default_out = str(self.mdl.path.with_name(f"{self.mdl.path.stem}_posed.mdl"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить .mdl с изменённой анимацией", default_out, "CS 1.6 MDL (*.mdl)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            self.mdlUpdated.emit(str(res["mdl_path"]))
            QMessageBox.information(
                self, "Анимация обновлена",
                f"Файл сохранён: {res['mdl_path']} ({res['mdl_size'] / 1024.0:.1f} КБ)\n"
                f"Анимация: {res['sequence_label']} ({res['num_frames']} кадров) | Кость: {res['bone_name']}\n"
                f"Закодировано бинарно GoldSrc RLE (без перекомпиляции studiomdl!).",
            )
            self.accept()

        _run_async_dlg(
            self, "Кодирование анимации GoldSrc RLE...",
            tweak_sequence_pose_binary, _done, "Ошибка твика анимации",
            self.mdl.path, si, bi, out_p,
            delta_pos=(self.spPos[0].value(), self.spPos[1].value(), self.spPos[2].value()),
            delta_rot_deg=(self.spRot[0].value(), self.spRot[1].value(), self.spRot[2].value()),
            add_idle_breath=self.spBreath.value(),
            recoil_scale=self.spRecoil.value(),
            create_backup=True,
        )

    def _pick_donor(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите донорскую модель (.mdl)", str(self.mdl.path.parent), "CS 1.6 MDL (*.mdl *.MDL)")
        if not f:
            return
        d = parse_mdl(f)
        self._donor_mdl = d
        self.edDonor.setText(str(d.path))
        t_names = {b.name.lower() for b in self.mdl.bones}
        matched = sum(1 for b in d.bones if b.name.lower() in t_names)
        self.lblDonorCompat.setText(
            f"Донор: {d.path.name} | Анимаций: {len(d.sequences)} | Совпало костей по имени: {matched} / {len(self.mdl.bones)}"
        )
        self.tblDonorSeqs.setRowCount(0)
        for s in d.sequences:
            r = self.tblDonorSeqs.rowCount()
            self.tblDonorSeqs.insertRow(r)
            chk = QCheckBox()
            chk.setProperty("seq_idx", s.index)
            self.tblDonorSeqs.setCellWidget(r, 0, chk)
            self.tblDonorSeqs.setItem(r, 1, QTableWidgetItem(s.label))
            self.tblDonorSeqs.setItem(r, 2, QTableWidgetItem(str(s.numframes)))
            self.tblDonorSeqs.setItem(r, 3, QTableWidgetItem(f"{s.fps:.1f}"))
            self.tblDonorSeqs.setItem(r, 4, QTableWidgetItem(str(len(s.events))))

    def _select_key_donor_seqs(self) -> None:
        for r in range(self.tblDonorSeqs.rowCount()):
            lbl = (self.tblDonorSeqs.item(r, 1).text() if self.tblDonorSeqs.item(r, 1) else "").lower()
            w = self.tblDonorSeqs.cellWidget(r, 0)
            if isinstance(w, QCheckBox):
                w.setChecked(any(k in lbl for k in ("draw", "reload", "inspect", "lookat", "shoot", "fire")))

    def _do_transplant(self) -> None:
        if self._donor_mdl is None:
            QMessageBox.warning(self, "Нет донора", "Сначала выберите донорскую модель .mdl.")
            return
        chosen: list[int] = []
        for r in range(self.tblDonorSeqs.rowCount()):
            w = self.tblDonorSeqs.cellWidget(r, 0)
            if isinstance(w, QCheckBox) and w.isChecked():
                chosen.append(int(w.property("seq_idx")))
        if not chosen:
            QMessageBox.warning(self, "Ничего не выбрано", "Отметьте галочками хотя бы 1 анимацию донора для переноса.")
            return
        default_out = str(self.mdl.path.with_name(f"{self.mdl.path.stem}_transplanted.mdl"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить .mdl с перенесёнными анимациями", default_out, "CS 1.6 MDL (*.mdl)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            self.mdlUpdated.emit(str(res["mdl_path"]))
            QMessageBox.information(
                self, "Анимации перенесены",
                f"Файл сохранён: {res['mdl_path']}\n"
                f"Заменено совпадающих анимаций: {res['replaced_count']} | Добавлено новых: {res['appended_count']}\n"
                f"Всего анимаций в модели: {res['total_sequences']} | Сопоставлено костей: {res['matched_bones']}",
            )
            self.accept()

        _run_async_dlg(
            self, f"Перенос {len(chosen)} анимаций с {self._donor_mdl.path.name}...",
            transplant_sequences_from_donor_mdl, _done, "Ошибка переноса анимаций",
            self.mdl.path, self._donor_mdl.path, chosen, out_p,
            replace_matching_names=self.chkReplaceNames.isChecked(),
            copy_events=self.chkCopyEvents.isChecked(),
            create_backup=True,
        )


# ===========================================================================
# 7. FEATURE #9: Community Presets Gallery (.s3dpreset) + GitHub Update Checker
# ===========================================================================

class PresetsAndUpdatesDialog(StudioDialog):
    """Feature #9: Built-in 10 Community Presets (.s3dpreset JSON import/export) + GitHub Releases Update Checker."""

    presetLaunchRequested = Signal(dict)

    def __init__(self, initial_tab: int = 0, parent=None) -> None:
        super().__init__(parent)
        self._presets: list[dict[str, Any]] = []
        self._latest_release_url: str = "https://github.com/vipclient/SPARTA-3D-Model-Studio-PRO/releases"
        self.setWindowTitle(f"Галерея пресетов сообщества (.s3dpreset) и Обновления — v{APP_VERSION}")
        self.resize(940, 620)

        lay = QVBoxLayout(self)
        lay.setSpacing(7)

        self.tabs = QTabWidget()
        set_qss(self.tabs, "QTabBar::tab { font-weight: normal; padding: 6px 14px; }")

        # --- Tab 1: Community Presets Gallery ---
        t1 = QWidget()
        l1 = QVBoxLayout(t1)

        f_r = QHBoxLayout()
        self.edSearch = QLineEdit()
        self.edSearch.setPlaceholderText("Поиск пресета (плазма, зима, ночь, неон, ремастер, CS:GO)...")
        self.edSearch.textChanged.connect(self._refresh_presets_list)
        bImport = QPushButton("📥 Импорт .s3dpreset...")
        bImport.clicked.connect(self._import_preset)
        bExport = QPushButton("📤 Экспорт .s3dpreset...")
        bExport.clicked.connect(self._export_preset)
        f_r.addWidget(self.edSearch, 1)
        f_r.addWidget(bImport)
        f_r.addWidget(bExport)
        l1.addLayout(f_r)

        split = QHBoxLayout()
        self.listPresets = QListWidget()
        self.listPresets.setProperty("emptyText", "Ничего не найдено")
        self.listPresets.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listPresets.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.listPresets.currentItemChanged.connect(self._on_preset_selected)
        split.addWidget(self.listPresets, 2)

        det_col = QVBoxLayout()
        self.lblPresetTitle = QLabel("Выберите пресет слева")
        set_qss(self.lblPresetTitle, "font-size: 14px; font-weight: 700; color: #F0BA49;")
        self.lblPresetTitle.setWordWrap(True)
        self.lblPresetDesc = QLabel("")
        self.lblPresetDesc.setWordWrap(True)
        self.txtPresetParams = QPlainTextEdit()
        self.txtPresetParams.setReadOnly(True)
        bLaunch = QPushButton("🚀 Открыть нужный инструмент с этим пресетом")
        bLaunch.setProperty("accent", "ok")
        bLaunch.setMinimumHeight(40)
        bLaunch.clicked.connect(self._launch_selected_preset)
        det_col.addWidget(self.lblPresetTitle)
        det_col.addWidget(self.lblPresetDesc)
        det_col.addWidget(self.txtPresetParams, 1)
        det_col.addWidget(bLaunch)
        split.addLayout(det_col, 3)
        l1.addLayout(split, 1)
        self.tabs.addTab(t1, "✨ Галерея пресетов (10+ .s3dpreset)")

        # --- Tab 2: GitHub Releases Update Checker ---
        t2 = QWidget()
        l2 = QVBoxLayout(t2)
        l2.addWidget(_step_banner(
            f"Установлена версия: SPARTA 3D Model Studio PRO v{APP_VERSION}  |  "
            "Репозиторий: github.com/vipclient/SPARTA-3D-Model-Studio-PRO"
        ))

        u_row = QHBoxLayout()
        self.btnCheckUpdates = QPushButton("🔍 Проверить обновления на GitHub Releases сейчас")
        self.btnCheckUpdates.setProperty("accent", "sparta")
        self.btnCheckUpdates.setMinimumHeight(38)
        self.btnCheckUpdates.clicked.connect(self._check_updates)
        bOpenWeb = QPushButton("🌐 Открыть страницу релизов GitHub")
        bOpenWeb.setMinimumHeight(38)
        bOpenWeb.clicked.connect(self._open_releases_page)
        u_row.addWidget(self.btnCheckUpdates, 2)
        u_row.addWidget(bOpenWeb, 1)
        l2.addLayout(u_row)

        self.lblUpdateStatus = QLabel("Нажмите «Проверить обновления», чтобы узнать о свежем релизе (ничего не скачивается без вашего согласия).")
        self.lblUpdateStatus.setWordWrap(True)
        set_qss(self.lblUpdateStatus, "color: #F0BA49; font-weight: 600; padding: 6px;")
        l2.addWidget(self.lblUpdateStatus)

        self.txtChangelog = QPlainTextEdit()
        self.txtChangelog.setReadOnly(True)
        self.txtChangelog.setPlaceholderText("Здесь появится список изменений последнего релиза с GitHub...")
        l2.addWidget(self.txtChangelog, 1)
        self.tabs.addTab(t2, "🔄 Обновления (GitHub Releases)")

        lay.addWidget(self.tabs, 1)
        self.tabs.setCurrentIndex(max(0, min(1, int(initial_tab))))
        self._reload_presets()

    def _reload_presets(self) -> None:
        self._presets = list_all_presets()
        self._refresh_presets_list()

    def _refresh_presets_list(self) -> None:
        self.listPresets.clear()
        q = self.edSearch.text().strip().lower()
        for pr in self._presets:
            blob = f"{pr.get('name', '')} {pr.get('category', '')} {pr.get('description', '')}".lower()
            if q and q not in blob:
                continue
            tag = "👤" if not pr.get("builtin", True) else "⭐"
            it = QListWidgetItem(f"{tag} {pr.get('name', 'Preset')}")
            it.setData(Qt.ItemDataRole.UserRole, pr)
            self.listPresets.addItem(it)
        if self.listPresets.count() > 0:
            self.listPresets.setCurrentRow(0)

    def _current_preset(self) -> dict[str, Any] | None:
        it = self.listPresets.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it is not None else None

    def _on_preset_selected(self, cur, _prev) -> None:
        if cur is None:
            return
        pr = cur.data(Qt.ItemDataRole.UserRole) or {}
        self.lblPresetTitle.setText(f"{pr.get('name', '')}  —  автор: {pr.get('author', 'SPARTA')}")
        self.lblPresetDesc.setText(pr.get("description", ""))
        import json
        self.txtPresetParams.setPlainText(json.dumps(pr.get("params", {}), ensure_ascii=False, indent=2))

    def _export_preset(self) -> None:
        pr = self._current_preset()
        if not pr:
            return
        out_p, _ = QFileDialog.getSaveFileName(self, "Экспортировать пресет (.s3dpreset)", f"{pr.get('id', 'preset')}.s3dpreset", "SPARTA Preset (*.s3dpreset *.json)")
        if not out_p:
            return
        export_preset_file(pr, out_p)
        QMessageBox.information(self, "Пресет экспортирован", f"Файл сохранён:\n{out_p}")

    def _import_preset(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Импортировать пресет (.s3dpreset)", "", "SPARTA Preset (*.s3dpreset *.json)")
        if not f:
            return
        try:
            pr = import_preset_file(f)
            self._reload_presets()
            QMessageBox.information(self, "Пресет импортирован", f"Добавлен пресет «{pr.get('name')}» в вашу библиотеку.")
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка импорта", friendly_error(exc))

    def _launch_selected_preset(self) -> None:
        pr = self._current_preset()
        if not pr:
            return
        self.presetLaunchRequested.emit(pr)
        self.accept()

    def _open_releases_page(self) -> None:
        url = str(self._latest_release_url or "").strip()
        if not url.startswith("https://github.com/vipclient/SPARTA-3D-Model-Studio-PRO/"):
            url = "https://github.com/vipclient/SPARTA-3D-Model-Studio-PRO/releases"
        webbrowser.open(url)

    def _check_updates(self) -> None:
        if not self.btnCheckUpdates.isEnabled():
            return
        self.btnCheckUpdates.setEnabled(False)
        self.lblUpdateStatus.setText("Проверяю последний релиз на GitHub Releases...")

        def _done(res: dict[str, Any]) -> None:
            self.btnCheckUpdates.setEnabled(True)
            if not res.get("ok"):
                self.lblUpdateStatus.setText(f"Не удалось проверить GitHub: {res.get('error', 'нет сети')}")
                return
            cand_url = str(res.get("html_url") or "")
            if cand_url.startswith("https://github.com/vipclient/SPARTA-3D-Model-Studio-PRO/"):
                self._latest_release_url = cand_url
            if res.get("has_update"):
                self.lblUpdateStatus.setText(
                    f"Доступно обновление: {res['latest_tag']} (у вас v{res['current_version']})."
                )
            else:
                self.lblUpdateStatus.setText(
                    f"У вас установлена актуальная версия (v{res['current_version']}, последний релиз GitHub: {res['latest_tag']})."
                )
            lines = [f"Релиз: {res.get('title') or res.get('latest_tag')}"]
            if res.get("published_at"):
                lines.append(f"Дата: {res['published_at']}")
            lines.append("")
            if res.get("assets"):
                lines.append("Файлы релиза:")
                for a in res["assets"]:
                    lines.append(f"  • {a['name']} ({a['size_mb']:.1f} МБ)")
                lines.append("")
            changelog = res.get("body") or res.get("notes") or ""
            if changelog:
                lines.append(changelog)
            self.txtChangelog.setPlainText("\n".join(lines))

        def _on_err(msg: str) -> None:
            self.btnCheckUpdates.setEnabled(True)
            self.lblUpdateStatus.setText(f"Не удалось проверить GitHub: {msg}")

        w = StudioWorker(check_github_latest_release, current_version=APP_VERSION)
        w.finishedOk.connect(_done)
        w.failed.connect(_on_err)
        self._active_worker = w
        w.start()
