"""SPARTA 3D Model Studio PRO v3.0.0 — Beginner-Friendly Dedicated Studios for CS 1.6:
  1. SkinKitbashDialog       — Bake hats/wings/backpacks/shields directly into any player .mdl without Blender
  2. BspStudioDialog         — Interactive 3D .bsp map wall/floor placer (.ini) + In-place .bsp banner/texture replacer
  3. SoundStudioDialog       — CS 1.6 GoldSrc Sound Studio (MP3/M4A/WAV -> Mono 22kHz WAV + Waveform + Trim + Batch)
  4. SprayCreatorDialog      — 1-Click CS 1.6 tempdecal.wad Spray Builder (<=12288px + zero-#0000FF transparency)
  5. CrosshairStudioDialog   — CS 1.6 Crosshair & AWP Sniper Scope Studio (.spr + weapon_*.txt)
  6. SkyboxStudioDialog      — CS 1.6 Skybox 3D Generator & 360° Viewer (6 procedural skies + Panorama -> 6 TGA)
  7. ServerAuditorDialog     — Full cstrike/ Server Auditor & 1-Click Auto-Healer (WAV, *T.mdl, heavy .spr, FastDL)
  8. SpriteAmxxDialog        — 1-Click AMXX 1.10 + ReAPI .sma Generator & Compiler for Created Sprites
"""

from __future__ import annotations

import math
import platform
import tempfile
import threading
from pathlib import Path
from typing import Any

import numpy as np
from OpenGL import GL
from PIL import Image

from sparta_studio.theme import set_qss, token
from sparta_studio.ui.icons import get_icon
from sparta_studio.ui.kit import ColorButton, PresetBar, StudioDialog, set_button_text
from sparta_studio.app_info import friendly_error, discover_tools
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.v16_tools import compile_amxx_sma, find_local_amxxpc
from sparta_studio.core.v19_sprite_studio import SPRITE_BG_MODES, compose_sprite_preview_on_bg
from sparta_studio.core.v30_bsp_studio import (
    BspMapData,
    build_tempdecal_wad,
    compute_placement_from_wall_hit,
    export_bsp_placements_ini,
    extract_bsp_world_mesh,
    parse_bsp_v30,
    raycast_bsp_world,
    replace_bsp_texture_binary,
)
from sparta_studio.core.v34_animated_glow import (
    generate_animated_glow_frames,
    inject_animated_sequence_into_bsp,
    load_animation_frames_from_file,
)
from sparta_studio.core.v34_bsp_advanced import (
    CLASSIC_CS16_SKIES,
    LIGHTMAP_PRESETS,
    export_bsp_res_and_zip,
    inspect_bsp_advanced,
    patch_bsp_advanced,
    scan_bsp_dependencies,
)
from sparta_studio.core.v35_bsp_seasonal_reskin import (
    SEASONAL_THEMES,
    is_bsp_texture_protected,
    preview_seasonal_texture,
    reskin_bsp_seasonal_binary,
    reskin_wad3_seasonal,
)
from sparta_studio.app_info import discover_tools
from sparta_studio.core.v37_bsp_wad_sky_preflight import (
    apply_skybox_to_bsp_and_fastdl,
    ensure_writable_before_save,
    inspect_skybox_dir,
    overlay_text_on_spray,
    render_brand_spray_image,
    set_file_readonly,
    write_goldsrc_tga_24,
)
from sparta_studio.core.v36_bsp_ad_cleaner import (
    BANNER_STYLES,
    BspAdScanReport,
    clean_and_rebrand_bsp,
    render_server_banner_image,
    scan_bsp_ads,
)
from sparta_studio.core.v30_creative_tools import (
    CROSSHAIR_PRESETS,
    SKYBOX_PRESETS,
    SPRITE_AMXX_TEMPLATES,
    build_crosshair_or_scope_pack,
    generate_skybox_faces,
    generate_sprite_amxx_sma,
    render_crosshair_rgba,
    render_skybox_3d_preview,
    save_goldsrc_skybox_tga,
)
from sparta_studio.core.v30_server_auditor import audit_cs16_server_dir, autofix_cs16_server_issues
from sparta_studio.core.v30_skin_kitbash import (
    KITBASH_PRESETS,
    bake_accessory_into_player_mdl,
    resolve_player_bone_index,
)
from sparta_studio.core.v30_sound_studio import (
    GOLDSRC_SOUND_PRESETS,
    batch_convert_folder_to_goldsrc_wav,
    decode_audio_file,
    inspect_goldsrc_wav,
    process_audio_to_goldsrc_wav,
)
from sparta_studio.core.v31_overlay_mesh import (
    OVERLAY_BRUSH_SWATCHES,
    OVERLAY_MATERIAL_PRESETS,
    OverlayLayerSpec,
    compose_stamp_onto_overlay_rgba,
    export_overlay_png_kit,
    prepare_overlay_stamp_image,
)
from sparta_studio.core.texture_uv import render_uv_wireframe_png
from sparta_studio.qt_compat import QOpenGLWidget, QtCore, QtGui, QtWidgets, qt_event_pos
from sparta_studio.ui.gl_viewport import _mat4_look_at, _mat4_perspective
from sparta_studio.ui.icons import get_icon, make_color_dot_icon
from sparta_studio.ui.worker import StudioWorker

Qt = QtCore.Qt
QTimer = QtCore.QTimer
Signal = QtCore.Signal
QColor = QtGui.QColor
QIcon = QtGui.QIcon
QImage = QtGui.QImage
QPixmap = QtGui.QPixmap
QCheckBox = QtWidgets.QCheckBox
QColorDialog = QtWidgets.QColorDialog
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
QProgressDialog = QtWidgets.QProgressDialog
QApplication = QtWidgets.QApplication
QPushButton = QtWidgets.QPushButton
QSlider = QtWidgets.QSlider
QSpinBox = QtWidgets.QSpinBox
QTableWidget = QtWidgets.QTableWidget
QTableWidgetItem = QtWidgets.QTableWidgetItem
QTabWidget = QtWidgets.QTabWidget
QVBoxLayout = QtWidgets.QVBoxLayout
QWidget = QtWidgets.QWidget


def _pil_to_pix(im: Image.Image, max_w: int = 440, max_h: int = 300) -> QPixmap:
    rgba = im.convert("RGBA")
    arr = np.ascontiguousarray(np.asarray(rgba, dtype=np.uint8))
    h, w = arr.shape[:2]
    qimg = QImage(arr.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qimg).scaled(max_w, max_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def _step_banner(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setProperty("role", "hint")
    return lbl


def _run_async_dlg(parent: QDialog, title: str, fn, on_ok, err_title: str, *args, **kwargs) -> None:
    busy = QProgressDialog(title, None, 0, 0, parent)
    busy.setWindowTitle("SPARTA 3D Model Studio PRO")
    busy.setWindowModality(Qt.WindowModality.WindowModal)
    busy.setMinimumDuration(0)
    busy.setCancelButton(None)
    busy.show()

    w = StudioWorker(fn, *args, **kwargs)
    setattr(parent, "_v30_busy", busy)
    setattr(parent, "_v30_worker", w)

    def _ok(res: Any) -> None:
        busy.close()
        try:
            on_ok(res)
        except Exception as exc:
            QMessageBox.critical(parent, err_title, friendly_error(exc))

    def _fail(msg: str) -> None:
        busy.close()
        QMessageBox.critical(parent, err_title, msg[:1500])

    w.finishedOk.connect(_ok)
    w.failed.connect(_fail)
    w.start()


# ===========================================================================
# 1. FEATURE 1: SkinKitbashDialog (Bake Accessories Directly Into Player MDL)
# ===========================================================================

class SkinKitbashDialog(StudioDialog):
    """Zero-Blender Skin Kitbasher: weld hats, wings, backpacks, shields into any player .mdl."""

    mdlUpdated = Signal(str)

    def __init__(self, player_mdl: MdlModel, viewport=None, parent=None) -> None:
        super().__init__(parent)
        self.player_mdl = player_mdl
        self.vp = viewport
        self.acc_mdl: MdlModel | None = None
        self.setWindowTitle(f"Конструктор скина (Без Blender) — {player_mdl.path.name}")
        self.resize(620, 590)

        lay = QVBoxLayout(self)
        lay.setSpacing(7)
        lay.addWidget(_step_banner("Выберите аксессуар .mdl, укажите место крепления и подгоните положение прямо в 3D. После вшивки он держится на кости игрока и не требует отдельного плагина."))

        # Step 1: Accessory picker
        r_acc = QHBoxLayout()
        self.edAcc = QLineEdit()
        self.edAcc.setPlaceholderText("Выберите файл аксессуара (.mdl — шапка, крылья, рюкзак, меч)...")
        bPick = QPushButton("📂 Выбрать аксессуар (.mdl)...")
        bPick.setProperty("accent", "sparta")
        bPick.clicked.connect(self._pick_accessory)
        r_acc.addWidget(self.edAcc, 1)
        r_acc.addWidget(bPick)
        lay.addLayout(r_acc)

        # Step 2: 1-Click Zone Presets
        gb_pr = QGroupBox("1. Куда прикрепить (кость выбирается автоматически)")
        pg = QGridLayout(gb_pr)
        pg.setSpacing(5)
        for idx, (pk, pcfg) in enumerate(KITBASH_PRESETS.items()):
            bp = QPushButton(pcfg["name_ru"])
            bp.setToolTip(pcfg["hint_ru"])
            bp.clicked.connect(lambda _=False, k=pk: self._apply_preset(k))
            pg.addWidget(bp, idx // 2, idx % 2)
        lay.addWidget(gb_pr)

        # Step 3: Bone + Transform + Target Skin
        gb_tr = QGroupBox("2. Точная подгонка на модели (живой 3D-предпросмотр в главном окне)")
        tf = QFormLayout(gb_tr)

        self.cbBone = QComboBox()
        for b in player_mdl.bones:
            self.cbBone.addItem(f"[{b.index}] {b.name}", b.name)
        b_def, _ = resolve_player_bone_index(player_mdl, "Bip01 Head", ["Head", "Spine2"])
        if 0 <= b_def < self.cbBone.count():
            self.cbBone.setCurrentIndex(b_def)
        self.cbBone.currentIndexChanged.connect(self._update_live_preview)
        tf.addRow("Кость игрока:", self.cbBone)

        pos_r = QHBoxLayout()
        self.spPos = []
        for ax in ("X", "Y", "Z"):
            sp = QDoubleSpinBox(); sp.setRange(-100.0, 100.0); sp.setSingleStep(0.5); sp.setDecimals(1); sp.setPrefix(f"{ax}: ")
            sp.valueChanged.connect(self._update_live_preview)
            self.spPos.append(sp); pos_r.addWidget(sp)
        tf.addRow("Сдвиг (X/Y/Z):", pos_r)

        rot_r = QHBoxLayout()
        self.spRot = []
        for ax in ("RX", "RY", "RZ"):
            sp = QDoubleSpinBox(); sp.setRange(-180.0, 180.0); sp.setSingleStep(5.0); sp.setDecimals(1); sp.setPrefix(f"{ax}: "); sp.setSuffix("°")
            sp.valueChanged.connect(self._update_live_preview)
            self.spRot.append(sp); rot_r.addWidget(sp)
        tf.addRow("Поворот (°):", rot_r)

        sc_r = QHBoxLayout()
        self.spScale = QDoubleSpinBox(); self.spScale.setRange(0.10, 8.0); self.spScale.setSingleStep(0.05); self.spScale.setValue(1.0)
        self.spScale.valueChanged.connect(self._update_live_preview)
        bResetTr = QPushButton("↩ Сбросить позу")
        bResetTr.clicked.connect(self._reset_transform)
        sc_r.addWidget(self.spScale, 1); sc_r.addWidget(bResetTr)
        tf.addRow("Масштаб:", sc_r)

        self.cbMode = QComboBox()
        self.cbMode.addItem("Вшить намертво в выбранный скин (0 лишних слотов)", "merge_into_submodel")
        self.cbMode.addItem("Добавить как отдельный $bodygroup (вкл/выкл через pev_body)", "add_bodygroup")
        tf.addRow("Способ вшивки:", self.cbMode)

        self.cbSub = QComboBox()
        for bp in player_mdl.bodyparts:
            for sm in bp.submodels:
                if sm.numtris > 0:
                    self.cbSub.addItem(f"{bp.name} → #{sm.index} {sm.name} ({sm.numtris} полиг.)", (bp.index, sm.index))
        tf.addRow("В какой скин:", self.cbSub)

        self.chkAtlas = QCheckBox("Упаковать текстуры аксессуара в 1 атлас (экономит лимит CS 1.6)")
        tf.addRow(self.chkAtlas)
        lay.addWidget(gb_tr)

        self.lblHint = QLabel("Подсказка: отодвиньте это окно чуть в сторону — вы будете видеть аксессуар прямо на 3D-игроке.")
        self.lblHint.setWordWrap(True)
        set_qss(self.lblHint, "color: #9FB2C9; font-size: 11px;")
        lay.addWidget(self.lblHint)

        bot = QHBoxLayout()
        bBake = QPushButton("💾 Вшить аксессуар в .mdl навсегда...")
        bBake.setMinimumHeight(38)
        bBake.setProperty("accent", "ok")
        bBake.clicked.connect(self._run_bake)
        bClose = QPushButton("Закрыть")
        bClose.setMinimumHeight(36)
        bClose.clicked.connect(self.reject)
        bot.addWidget(bBake, 1)
        bot.addWidget(bClose)
        lay.addLayout(bot)

    def done(self, r: int) -> None:
        if self.vp is not None:
            self.vp.set_kitbash_accessory(None)
        super().done(r)

    def _pick_accessory(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите модель аксессуара (.mdl)", "", "CS 1.6 MDL (*.mdl *.MDL)")
        if not f:
            return
        try:
            self.acc_mdl = parse_mdl(f, decode_animations=False)
            self.edAcc.setText(f)
            self._update_live_preview()
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка открытия аксессуара", friendly_error(exc))

    def _apply_preset(self, key: str) -> None:
        cfg = KITBASH_PRESETS.get(key)
        if not cfg:
            return
        b_idx, _ = resolve_player_bone_index(self.player_mdl, cfg["bone_candidates"][0], cfg["bone_candidates"][1:])
        if 0 <= b_idx < self.cbBone.count():
            self.cbBone.setCurrentIndex(b_idx)
        for sp, val in zip(self.spPos, cfg["offset"]):
            sp.blockSignals(True); sp.setValue(float(val)); sp.blockSignals(False)
        for sp, val in zip(self.spRot, cfg["rot"]):
            sp.blockSignals(True); sp.setValue(float(val)); sp.blockSignals(False)
        self.spScale.blockSignals(True); self.spScale.setValue(float(cfg["scale"])); self.spScale.blockSignals(False)
        self.lblHint.setText(cfg["hint_ru"])
        self._update_live_preview()

    def _reset_transform(self) -> None:
        for sp in (*self.spPos, *self.spRot):
            sp.blockSignals(True); sp.setValue(0.0); sp.blockSignals(False)
        self.spScale.blockSignals(True); self.spScale.setValue(1.0); self.spScale.blockSignals(False)
        self._update_live_preview()

    def _update_live_preview(self) -> None:
        if self.vp is None or self.acc_mdl is None:
            return
        bone = str(self.cbBone.currentData() or "Bip01 Head")
        tr = (
            float(self.spPos[0].value()), float(self.spPos[1].value()), float(self.spPos[2].value()),
            float(self.spRot[0].value()), float(self.spRot[1].value()), float(self.spRot[2].value()),
            float(self.spScale.value()),
        )
        self.vp.set_kitbash_accessory(self.acc_mdl, bone_name=bone, transform=tr)

    def _run_bake(self) -> None:
        if self.acc_mdl is None:
            QMessageBox.warning(self, "Конструктор скина", "Сначала выберите файл аксессуара (.mdl).")
            return
        default_out = str(self.player_mdl.path.with_name(f"{self.player_mdl.path.stem}_kitbash.mdl"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить скин с вшитым аксессуаром (.mdl)", default_out, "CS 1.6 MDL (*.mdl)")
        if not out_p:
            return

        bp_sm = self.cbSub.currentData() or (0, 0)
        bone = str(self.cbBone.currentData() or "Bip01 Head")
        off = (float(self.spPos[0].value()), float(self.spPos[1].value()), float(self.spPos[2].value()))
        rot = (float(self.spRot[0].value()), float(self.spRot[1].value()), float(self.spRot[2].value()))
        sc = float(self.spScale.value())
        mode = str(self.cbMode.currentData() or "merge_into_submodel")

        def _done(res: dict[str, Any]) -> None:
            if self.vp is not None:
                self.vp.set_kitbash_accessory(None)
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(
                self,
                "Аксессуар успешно вшит",
                f"Файл: {res['mdl_path']}\n\n"
                f"Привязан к кости: {res['bone_name']} (#{res['bone_idx']})\n"
                f"Режим: {'вшит в скин' if res['mode_used'] == 'merge_into_submodel' else 'отдельный $bodygroup'}\n"
                f"Добавлено: +{res['added_tris']} полиг., +{res['added_verts']} верш.\n"
                f"Текстур всего: {res['texture_count']} | Анимаций сохранено: {res['sequences_count']} | Вес: {res['mdl_size'] // 1024} КБ",
            )
            self.accept()

        _run_async_dlg(
            self,
            f"Вшивка {self.acc_mdl.path.name} в {self.player_mdl.path.name}...",
            bake_accessory_into_player_mdl,
            _done,
            "Ошибка вшивки аксессуара",
            self.player_mdl.path,
            self.acc_mdl.path,
            out_p,
            bone_name=bone,
            offset_xyz=off,
            rot_deg_xyz=rot,
            scale=sc,
            target_bp_idx=int(bp_sm[0]),
            target_sm_idx=int(bp_sm[1]),
            mode=mode,
            bodygroup_name=self.acc_mdl.path.stem[:20],
            pack_atlas=self.chkAtlas.isChecked(),
            create_backup=True,
        )


# ===========================================================================
# 2. FEATURES 2 & 4a: BspStudioDialog (3D Map Placer + In-Place Texture Swapper)
# ===========================================================================

class BspMapGLWidget(QOpenGLWidget):
    """Lightweight interactive 3D GoldSrc BSP v30 fly-through & click-to-place OpenGL widget."""

    surfaceClicked = Signal(object)  # emits raycast hit dict

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.bsp: BspMapData | None = None
        self.mesh: dict[str, Any] | None = None
        self._tex_ids: dict[int, int] = {}
        self._need_tex_upload = False
        self._gl_ready = False

        self.cam_pos = np.array([0.0, 0.0, 128.0], dtype=np.float32)
        self.cam_yaw = 0.0
        self.cam_pitch = -0.15
        self._last_proj = np.eye(4, dtype=np.float32)
        self._last_view = np.eye(4, dtype=np.float32)

        self.markers: list[dict[str, Any]] = []  # [{"origin": (x,y,z), "normal": (nx,ny,nz)}]
        self._keys: set[int] = set()
        self._drag_btn: int | None = None
        self._drag_start = (0.0, 0.0)
        self._last_pos = (0.0, 0.0)
        self._moved_dist = 0.0

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(20)

    def load_bsp(self, bsp: BspMapData, mesh: dict[str, Any]) -> None:
        self.bsp = bsp
        self.mesh = mesh
        self._need_tex_upload = True
        self.markers = []
        if bsp.spawn_points:
            self._look_from_spawn(bsp.spawn_points[0])
        else:
            b = mesh["bounds"]
            self.cam_pos = np.array([0.5 * (b[0] + b[3]), 0.5 * (b[1] + b[4]), 0.5 * (b[2] + b[5]) + 64.0], dtype=np.float32)
            self.cam_yaw = 0.0
            self.cam_pitch = -0.25
        self.update()

    def teleport_to_spawn(self, idx: int) -> None:
        if self.bsp and 0 <= idx < len(self.bsp.spawn_points):
            self._look_from_spawn(self.bsp.spawn_points[idx])
            self.update()

    def _look_from_spawn(self, spawn: tuple[float, float, float, float]) -> None:
        """Stand at a spawn. If it faces a wall point-blank, turn to the most open side instead."""
        sx, sy, sz, syaw = spawn
        self.cam_pos = np.array([sx, sy, sz + 24.0], dtype=np.float32)
        self.cam_yaw = math.radians(syaw)
        self.cam_pitch = -0.08

        def room(yaw: float) -> float:
            hit = raycast_bsp_world(self.mesh, self.cam_pos, np.array([math.cos(yaw), math.sin(yaw), 0.0], dtype=np.float32))
            return min(2000.0, hit["distance"]) if hit else 2000.0

        if room(self.cam_yaw) < 400.0:
            # The neighbours count too: a single long ray may go through a narrow gap
            self.cam_yaw = max(
                (self.cam_yaw + i * math.pi / 8 for i in range(16)),
                key=lambda a: room(a) + room(a - 0.3) + room(a + 0.3),
            )

    def initializeGL(self) -> None:
        self._gl_ready = True
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glClearColor(0.11, 0.14, 0.19, 1.0)

    def _upload_bsp_textures(self) -> None:
        if not self._gl_ready or self.bsp is None:
            return
        if self._tex_ids:
            try:
                GL.glDeleteTextures(list(self._tex_ids.values()))
            except Exception:
                pass
            self._tex_ids.clear()
        for t in self.bsp.textures:
            if t.rgba is None:
                continue
            arr = np.ascontiguousarray(t.rgba, dtype=np.uint8)
            h, w = arr.shape[:2]
            tid = int(GL.glGenTextures(1))
            GL.glBindTexture(GL.GL_TEXTURE_2D, tid)
            GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA, w, h, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, arr)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_REPEAT)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
            self._tex_ids[t.index] = tid
        self._need_tex_upload = False

    def _camera_mats(self, aspect: float) -> tuple[np.ndarray, np.ndarray]:
        cp = math.cos(self.cam_pitch)
        fwd = np.array([cp * math.cos(self.cam_yaw), cp * math.sin(self.cam_yaw), math.sin(self.cam_pitch)], dtype=np.float32)
        view = _mat4_look_at(self.cam_pos, self.cam_pos + fwd * 64.0, np.array([0.0, 0.0, 1.0], dtype=np.float32))
        proj = _mat4_perspective(math.radians(78.0), aspect, 4.0, 9000.0)
        return proj, view

    def paintGL(self) -> None:
        if not self._gl_ready:
            return
        w = max(1, int(self.width() * self.devicePixelRatioF()))
        h = max(1, int(self.height() * self.devicePixelRatioF()))
        GL.glViewport(0, 0, w, h)
        GL.glClearColor(0.11, 0.14, 0.19, 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)

        if self.mesh is None:
            return
        if self._need_tex_upload:
            self._upload_bsp_textures()

        proj, view = self._camera_mats(w / float(h))
        self._last_proj = proj
        self._last_view = view

        # Pure OpenGL 1.1 compatibility path: renders smoothly on HW OpenGL AND Win7 Software OpenGL!
        if bool(GL.glUseProgram):
            GL.glUseProgram(0)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glMatrixMode(GL.GL_PROJECTION)
        GL.glLoadMatrixf(np.ascontiguousarray(proj.T, dtype=np.float32))
        GL.glMatrixMode(GL.GL_MODELVIEW)
        GL.glLoadMatrixf(np.ascontiguousarray(view.T, dtype=np.float32))

        GL.glEnable(GL.GL_LIGHTING)
        GL.glEnable(GL.GL_LIGHT0)
        GL.glEnable(GL.GL_COLOR_MATERIAL)
        GL.glLightfv(GL.GL_LIGHT0, GL.GL_POSITION, [0.45, 0.35, 0.82, 0.0])
        GL.glLightfv(GL.GL_LIGHT0, GL.GL_AMBIENT, [0.62, 0.62, 0.64, 1.0])
        GL.glLightfv(GL.GL_LIGHT0, GL.GL_DIFFUSE, [0.65, 0.63, 0.58, 1.0])

        GL.glEnableClientState(GL.GL_VERTEX_ARRAY)
        GL.glEnableClientState(GL.GL_NORMAL_ARRAY)
        GL.glEnableClientState(GL.GL_TEXTURE_COORD_ARRAY)

        for grp in self.mesh["groups"]:
            tid = self._tex_ids.get(grp["tex_idx"])
            if tid:
                GL.glEnable(GL.GL_TEXTURE_2D)
                GL.glBindTexture(GL.GL_TEXTURE_2D, tid)
                GL.glColor4f(1.0, 1.0, 1.0, 1.0)
            else:
                GL.glDisable(GL.GL_TEXTURE_2D)
                # Subtle deterministic sand/concrete shade for unresolved textures
                c = 0.55 + ((grp["tex_idx"] * 37) % 30) / 100.0
                GL.glColor4f(c, c * 0.94, c * 0.85, 1.0)
            GL.glVertexPointer(3, GL.GL_FLOAT, 0, grp["positions"])
            GL.glNormalPointer(GL.GL_FLOAT, 0, grp["normals"])
            GL.glTexCoordPointer(2, GL.GL_FLOAT, 0, grp["uvs"])
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, grp["vert_count"])

        GL.glDisableClientState(GL.GL_TEXTURE_COORD_ARRAY)
        GL.glDisableClientState(GL.GL_NORMAL_ARRAY)
        GL.glDisableClientState(GL.GL_VERTEX_ARRAY)
        GL.glDisable(GL.GL_TEXTURE_2D)
        GL.glDisable(GL.GL_LIGHTING)

        # Draw golden wall/floor banner markers so user sees every placed ad right on the 3D map!
        if self.markers:
            GL.glLineWidth(2.5)
            for mk in self.markers:
                ox, oy, oz = mk["origin"]
                nx, ny, nz = mk.get("normal", (0.0, 0.0, 1.0))
                n = np.array([nx, ny, nz], dtype=np.float32)
                n /= max(1e-6, float(np.linalg.norm(n)))
                ref = np.array([0.0, 0.0, 1.0], dtype=np.float32) if abs(n[2]) < 0.9 else np.array([1.0, 0.0, 0.0], dtype=np.float32)
                t1 = np.cross(ref, n); t1 /= max(1e-6, float(np.linalg.norm(t1)))
                t2 = np.cross(n, t1)
                c = np.array([ox, oy, oz], dtype=np.float32)
                hw, hh = 28.0, 16.0
                pts = [c - t1 * hw - t2 * hh, c + t1 * hw - t2 * hh, c + t1 * hw + t2 * hh, c - t1 * hw + t2 * hh]
                GL.glColor3f(1.0, 0.80, 0.18)
                GL.glBegin(GL.GL_LINE_LOOP)
                for p in pts:
                    GL.glVertex3f(float(p[0]), float(p[1]), float(p[2]))
                GL.glEnd()
                GL.glColor3f(0.25, 0.95, 1.0)
                GL.glBegin(GL.GL_LINES)
                GL.glVertex3f(float(c[0]), float(c[1]), float(c[2]))
                GL.glVertex3f(float(c[0] + n[0] * 26.0), float(c[1] + n[1] * 26.0), float(c[2] + n[2] * 26.0))
                GL.glEnd()

    def _tick(self) -> None:
        if not self._keys or self.mesh is None:
            return
        speed = 11.0 if Qt.Key.Key_Shift not in self._keys else 26.0
        cp = math.cos(self.cam_pitch)
        fwd = np.array([cp * math.cos(self.cam_yaw), cp * math.sin(self.cam_yaw), math.sin(self.cam_pitch)], dtype=np.float32)
        right = np.array([math.sin(self.cam_yaw), -math.cos(self.cam_yaw), 0.0], dtype=np.float32)
        if Qt.Key.Key_W in self._keys: self.cam_pos += fwd * speed
        if Qt.Key.Key_S in self._keys: self.cam_pos -= fwd * speed
        if Qt.Key.Key_D in self._keys: self.cam_pos += right * speed
        if Qt.Key.Key_A in self._keys: self.cam_pos -= right * speed
        if Qt.Key.Key_E in self._keys or Qt.Key.Key_Space in self._keys: self.cam_pos[2] += speed
        if Qt.Key.Key_Q in self._keys: self.cam_pos[2] -= speed
        self.update()

    def _pick_at(self, mx: float, my: float) -> dict[str, Any] | None:
        if self.mesh is None:
            return None
        w = max(1, self.width())
        h = max(1, self.height())
        ndc_x = (2.0 * mx / float(w)) - 1.0
        ndc_y = 1.0 - (2.0 * my / float(h))
        inv_vp = np.linalg.inv((self._last_proj @ self._last_view).astype(np.float64))
        p_near = inv_vp @ np.array([ndc_x, ndc_y, -1.0, 1.0], dtype=np.float64)
        p_far = inv_vp @ np.array([ndc_x, ndc_y, 1.0, 1.0], dtype=np.float64)
        p_near = p_near[:3] / p_near[3]
        p_far = p_far[:3] / p_far[3]
        rdir = p_far - p_near
        return raycast_bsp_world(self.mesh, p_near, rdir)

    def mousePressEvent(self, e) -> None:
        self.setFocus()
        pos = qt_event_pos(e)
        self._drag_btn = e.button()
        self._drag_start = (pos.x(), pos.y())
        self._last_pos = (pos.x(), pos.y())
        self._moved_dist = 0.0

    def mouseMoveEvent(self, e) -> None:
        if self._drag_btn is None:
            return
        pos = qt_event_pos(e)
        dx = pos.x() - self._last_pos[0]
        dy = pos.y() - self._last_pos[1]
        self._last_pos = (pos.x(), pos.y())
        self._moved_dist += abs(dx) + abs(dy)
        self.cam_yaw -= dx * 0.0065
        self.cam_pitch = max(-1.45, min(1.45, self.cam_pitch - dy * 0.0065))
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        pos = qt_event_pos(e)
        if self._drag_btn == Qt.MouseButton.LeftButton and self._moved_dist < 6.0:
            hit = self._pick_at(pos.x(), pos.y())
            if hit is not None:
                self.surfaceClicked.emit(hit)
        self._drag_btn = None

    def wheelEvent(self, e) -> None:
        if self.mesh is None:
            return
        step = 38.0 if e.angleDelta().y() > 0 else -38.0
        cp = math.cos(self.cam_pitch)
        fwd = np.array([cp * math.cos(self.cam_yaw), cp * math.sin(self.cam_yaw), math.sin(self.cam_pitch)], dtype=np.float32)
        self.cam_pos += fwd * step
        self.update()

    def keyPressEvent(self, e) -> None:
        self._keys.add(e.key())
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e) -> None:
        self._keys.discard(e.key())
        super().keyReleaseEvent(e)


class BspStudioDialog(StudioDialog):
    """Features 2 & 4a: 3D CS 1.6 Map Banner/Prop Placer (.bsp -> .ini) + Direct In-Place .bsp Texture Swapper."""

    def __init__(self, initial_bsp: str | None = None, initial_tab: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.bsp: BspMapData | None = None
        self.world_mesh: dict[str, Any] | None = None
        self.placements: list[dict[str, Any]] = []
        self._pending_tex_img: Image.Image | None = None
        self._ad_scan: BspAdScanReport | None = None
        self._ad_banner1_img: Image.Image | None = None
        self._ad_banner2_img: Image.Image | None = None
        self._ad_logo_img: Image.Image | None = None
        self._ad_show_all_tex: bool = False
        self.setWindowTitle("SPARTA BSP Map Studio — Очистка рекламы, Щиты, Спавны 32+, Зима/Ночь и .res ZIP (без Hammer)")
        self.resize(1200, 740)

        lay = QVBoxLayout(self)
        lay.setSpacing(6)
        lay.addWidget(_step_banner("Откройте карту .bsp. Здесь можно расставить рекламу, заменить щиты, добавить спавны, сменить освещение и собрать .res с архивом для FastDL."))

        top = QHBoxLayout()
        self.edBspPath = QLineEdit()
        self.edBspPath.setReadOnly(True)
        self.edBspPath.setPlaceholderText("Выберите карту CS 1.6 (.bsp)...")
        bOpen = QPushButton("📂 Открыть карту (.bsp)...")
        bOpen.setProperty("accent", "sparta")
        bOpen.clicked.connect(self._pick_bsp)
        bSteam = QPushButton("📁 Из Steam maps/")
        bSteam.clicked.connect(self._pick_steam_bsp)
        top.addWidget(self.edBspPath, 1)
        top.addWidget(bOpen)
        top.addWidget(bSteam)
        lay.addLayout(top)

        self.tabs = QTabWidget()
        set_qss(self.tabs, "QTabBar::tab { font-weight: normal; padding: 6px 10px; }")

        # --- Tab 1: 3D Wall/Floor Placer ---
        t1 = QWidget()
        l1 = QHBoxLayout(t1)

        vp_col = QVBoxLayout()
        nav_r = QHBoxLayout()
        self.cbSpawn = QComboBox()
        self.cbSpawn.addItem("Спавн-точки появятся после открытия карты")
        self.cbSpawn.currentIndexChanged.connect(lambda i: self.glMap.teleport_to_spawn(i))
        nav_r.addWidget(QLabel("Телепорт к точке:"))
        nav_r.addWidget(self.cbSpawn, 1)
        nav_r.addWidget(QLabel("Управление: WASD + мышь | Клик ЛКМ по стене = поставить метку"))
        vp_col.addLayout(nav_r)

        self.glMap = BspMapGLWidget()
        self.glMap.setMinimumSize(600, 440)
        self.glMap.surfaceClicked.connect(self._on_map_wall_clicked)
        vp_col.addWidget(self.glMap, 1)
        l1.addLayout(vp_col, 3)

        side = QVBoxLayout()
        gb_set = QGroupBox("Настройки ставимого баннера / объекта")
        sf = QFormLayout(gb_set)
        self.cbPlaceKind = QComboBox()
        self.cbPlaceKind.addItem("📢 Баннер / спрайт на стену (.spr)", "wall_sprite")
        self.cbPlaceKind.addItem("🗿 3D-объект / ёлка / статуя на пол (.mdl)", "floor_model")
        sf.addRow("Тип:", self.cbPlaceKind)
        self.edPlaceRes = QLineEdit("sprites/sparta_banner.spr")
        sf.addRow("Путь на сервере:", self.edPlaceRes)
        self.spPlaceScale = QDoubleSpinBox(); self.spPlaceScale.setRange(0.1, 4.0); self.spPlaceScale.setSingleStep(0.1); self.spPlaceScale.setValue(0.5)
        sf.addRow("Масштаб:", self.spPlaceScale)
        side.addWidget(gb_set)

        self.tblSpots = QTableWidget(0, 4)
        self.tblSpots.setProperty("emptyText", "Щёлкните по стене или полу в 3D, чтобы добавить точку")
        self.tblSpots.setHorizontalHeaderLabels(["Ресурс", "Origin (X Y Z)", "Углы (P Y R)", "Масшт."])
        self.tblSpots.verticalHeader().setVisible(False)
        hdr_sp = self.tblSpots.horizontalHeader()
        hdr_sp.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr_sp.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr_sp.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr_sp.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        side.addWidget(self.tblSpots, 1)

        sp_btns = QHBoxLayout()
        bDelSpot = QPushButton("🗑 Удалить точку")
        bDelSpot.clicked.connect(self._delete_spot)
        bClrSpot = QPushButton("Очистить")
        bClrSpot.clicked.connect(self._clear_spots)
        sp_btns.addWidget(bDelSpot); sp_btns.addWidget(bClrSpot)
        side.addLayout(sp_btns)

        ex_btns = QHBoxLayout()
        bCopyIni = QPushButton("📋 Скопировать .ini")
        bCopyIni.clicked.connect(self._copy_ini)
        bSaveIni = QPushButton("💾 Сохранить .ini...")
        bSaveIni.setProperty("accent", "ok")
        bSaveIni.clicked.connect(self._save_ini)
        ex_btns.addWidget(bCopyIni); ex_btns.addWidget(bSaveIni)
        side.addLayout(ex_btns)
        l1.addLayout(side, 2)
        self.tabs.addTab(t1, "📍 3D-реклама (.ini)")

        # --- Tab 2: In-Place BSP Texture Replacer ---
        t2 = QWidget()
        l2 = QHBoxLayout(t2)

        tl_col = QVBoxLayout()
        self.edTexFilter = QLineEdit()
        self.edTexFilter.setPlaceholderText("Поиск текстуры карты (например sign, poster, wall, crate)...")
        self.edTexFilter.textChanged.connect(self._filter_bsp_textures)
        tl_col.addWidget(self.edTexFilter)

        self.listBspTex = QListWidget()
        self.listBspTex.setProperty("emptyText", "Откройте карту .bsp")
        self.listBspTex.setIconSize(QtCore.QSize(56, 56))
        self.listBspTex.currentItemChanged.connect(self._on_bsp_tex_selected)
        tl_col.addWidget(self.listBspTex, 1)
        l2.addLayout(tl_col, 2)

        tr_col = QVBoxLayout()
        self.lblTexInfo = QLabel("Выберите текстуру карты слева, чтобы заменить её на баннер своего сервера.")
        self.lblTexInfo.setWordWrap(True)
        set_qss(self.lblTexInfo, "color: #F6C453; font-weight: 600;")
        tr_col.addWidget(self.lblTexInfo)

        pv_row = QHBoxLayout()
        self.lblOldTex = QLabel("Текущая текстура карты")
        self.lblOldTex.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblOldTex.setMinimumSize(220, 220)
        set_qss(self.lblOldTex, "background: #10151E; border: 1px solid #2D394D; border-radius: 5px;")
        self.lblNewTex = QLabel("Ваш новый баннер / картинка")
        self.lblNewTex.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblNewTex.setMinimumSize(220, 220)
        set_qss(self.lblNewTex, "background: #10151E; border: 1px solid #2D394D; border-radius: 5px;")
        pv_row.addWidget(self.lblOldTex, 1); pv_row.addWidget(self.lblNewTex, 1)
        tr_col.addLayout(pv_row, 1)

        bPickBanner = QPushButton("🖼 Выбрать свою картинку / баннер (PNG / JPG)...")
        bPickBanner.setProperty("accent", "sparta")
        bPickBanner.setMinimumHeight(34)
        bPickBanner.clicked.connect(self._pick_replacement_banner)
        tr_col.addWidget(bPickBanner)

        bSaveBsp = QPushButton("💾 Вшить баннер и сохранить обновлённую карту (.bsp)...")
        bSaveBsp.setProperty("accent", "ok")
        bSaveBsp.setMinimumHeight(38)
        bSaveBsp.clicked.connect(self._save_patched_bsp)
        tr_col.addWidget(bSaveBsp)

        bAnimBsp = QPushButton("✨ Вшить анимированный баннер (+0..+9 GIF / перелив) в .bsp...")
        bAnimBsp.setMinimumHeight(32)
        bAnimBsp.clicked.connect(self._inject_animated_banner_bsp)
        tr_col.addWidget(bAnimBsp)
        l2.addLayout(tr_col, 3)
        self.tabs.addTab(t2, "🖼 Замена текстур")

        # --- Tab 3 (v3.4.0): Spawns 32+ / Night & Winter Lightmap / Sky & Weather ---
        t3 = QWidget()
        l3 = QVBoxLayout(t3)
        l3.setSpacing(8)
        self.lblAdvBspInfo = QLabel("Откройте карту .bsp — здесь появятся статистика спавнов CT/T, текущее небо, погода и свет (LUMP_LIGHTING).")
        self.lblAdvBspInfo.setWordWrap(True)
        set_qss(self.lblAdvBspInfo, "color: #F0BA49; font-weight: 600; padding: 4px;")
        l3.addWidget(self.lblAdvBspInfo)

        adv_cols = QHBoxLayout()
        gb_spw = QGroupBox("1. Расширение спавнов (без застревания в стенах!)")
        f_spw = QFormLayout(gb_spw)
        self.cbExpandSpawns = QComboBox()
        self.cbExpandSpawns.addItem("Не изменять спавны", 0)
        self.cbExpandSpawns.addItem("Расширить до 32 слотов (16 CT + 16 T)", 16)
        self.cbExpandSpawns.addItem("Расширить до 36 слотов (18 CT + 18 T)", 18)
        self.cbExpandSpawns.addItem("Расширить до 40 слотов (20 CT + 20 T)", 20)
        f_spw.addRow("Авто-спавны:", self.cbExpandSpawns)
        lbl_sp_hint = QLabel("Проверяет реальное BSP-дерево коллизий (32×32×72 юнита) и твёрдый пол — игроки не спавнятся в стенах.")
        lbl_sp_hint.setWordWrap(True)
        set_qss(lbl_sp_hint, "color: #93A5C0; font-size: 11px;")
        f_spw.addRow(lbl_sp_hint)

        self.cbNewSky = QComboBox()
        self.cbNewSky.setEditable(True)
        self.cbNewSky.addItem("(не менять skyname)", "")
        for sk in CLASSIC_CS16_SKIES:
            self.cbNewSky.addItem(sk, sk)
        f_spw.addRow("Новое небо (skyname):", self.cbNewSky)

        self.cbWeather = QComboBox()
        self.cbWeather.addItem("Оставить текущую погоду", "keep")
        self.cbWeather.addItem("❄️ Добавить снег (env_snow)", "snow")
        self.cbWeather.addItem("🌧 Добавить дождь (env_rain)", "rain")
        self.cbWeather.addItem("Убрать снег / дождь", "none")
        f_spw.addRow("Погода на карте:", self.cbWeather)

        self.chkFog = QCheckBox("Добавить атмосферный туман (env_fog)")
        f_spw.addRow(self.chkFog)

        self.chkMuteAmb = QCheckBox("Отключить фоновые звуки карты (удалить ambient_generic)")
        f_spw.addRow(self.chkMuteAmb)
        adv_cols.addWidget(gb_spw, 1)

        gb_lm = QGroupBox("2. Освещение карты (LUMP_LIGHTING — Ночь / Зима без Hammer!)")
        f_lm = QFormLayout(gb_lm)
        self.cbLightPreset = QComboBox()
        self.cbLightPreset.addItem("Не менять освещение (оставить оригинал)", "")
        for lk, ld in LIGHTMAP_PRESETS.items():
            self.cbLightPreset.addItem(ld["name_ru"], lk)
        self.cbLightPreset.currentIndexChanged.connect(self._on_light_preset_changed)
        f_lm.addRow("Режим освещения:", self.cbLightPreset)

        self.lblLmHint = QLabel("Прямое бинарное затемнение/тонирование lightmap за <0.2 сек: сохраняет яркие фонари и тени карты.")
        self.lblLmHint.setWordWrap(True)
        set_qss(self.lblLmHint, "color: #93A5C0; font-size: 11px;")
        f_lm.addRow(self.lblLmHint)
        adv_cols.addWidget(gb_lm, 1)
        l3.addLayout(adv_cols)

        bSaveAdvBsp = QPushButton("💾 Применить правки (Спавны / Ночь / Погода) и сохранить .bsp...")
        bSaveAdvBsp.setProperty("accent", "ok")
        bSaveAdvBsp.setMinimumHeight(40)
        bSaveAdvBsp.clicked.connect(self._save_advanced_bsp)
        l3.addWidget(bSaveAdvBsp)
        l3.addStretch(1)
        self.tabs.addTab(t3, "🌙 Спавны 32+ / Ночь")

        # --- Tab 4 (v3.4.0): BSP Dependency Scanner -> maps/<map>.res + FastDL ZIP ---
        t4 = QWidget()
        l4 = QVBoxLayout(t4)
        l4.setSpacing(6)
        r4_top = QHBoxLayout()
        self.chkIncludeStock = QCheckBox("Включать стандартные ресурсы CS 1.6 (halflife.wad / desert)")
        bScanDeps = QPushButton("🔍 Просканировать зависимости карты (.wad / небо / модели / спрайты / звуки)")
        bScanDeps.setProperty("accent", "sparta")
        bScanDeps.clicked.connect(self._scan_bsp_deps)
        r4_top.addWidget(bScanDeps, 1)
        r4_top.addWidget(self.chkIncludeStock)
        l4.addLayout(r4_top)

        self.lblDepSummary = QLabel("Нажмите «Просканировать», чтобы проверить все файлы, нужные клиентам, и собрать maps/<map>.res + ZIP.")
        set_qss(self.lblDepSummary, "color: #F0BA49; font-weight: 600;")
        l4.addWidget(self.lblDepSummary)

        dep_split = QHBoxLayout()
        self.tblDeps = QTableWidget(0, 4)
        self.tblDeps.setProperty("emptyText", "Откройте карту, чтобы увидеть нужные ей файлы")
        self.tblDeps.setHorizontalHeaderLabels(["Тип", "Путь в cstrike/", "Статус", "КБ"])
        self.tblDeps.verticalHeader().setVisible(False)
        self.tblDeps.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tblDeps.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tblDeps.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tblDeps.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        dep_split.addWidget(self.tblDeps, 3)

        self.txtResPreview = QPlainTextEdit()
        self.txtResPreview.setReadOnly(True)
        self.txtResPreview.setPlaceholderText("Здесь появится готовый текст maps/<map>.res...")
        dep_split.addWidget(self.txtResPreview, 2)
        l4.addLayout(dep_split, 1)

        bExportResZip = QPushButton("📦 Сохранить maps/<map>.res + полный FastDL ZIP со всеми ресурсами...")
        bExportResZip.setProperty("accent", "ok")
        bExportResZip.setMinimumHeight(38)
        bExportResZip.clicked.connect(self._export_res_zip)
        l4.addWidget(bExportResZip)
        self.tabs.addTab(t4, "📦 .res + FastDL ZIP")

        # --- Tab 5 (v3.5.0): Seasonal Reskin (.bsp + .wad) ---
        t5 = QWidget()
        l5 = QVBoxLayout(t5)
        l5.setSpacing(7)
        l5.addWidget(_step_banner("Перекрашивает карту .bsp или архив .wad под выбранный сезон. Решётки, вода, анимированные и служебные текстуры не меняются."))

        s5_cols = QHBoxLayout()
        s5_left = QVBoxLayout()
        gb_s5 = QGroupBox("Настройки сезонного рескина")
        f5 = QFormLayout(gb_s5)

        self.cbSeasonTheme = QComboBox()
        for sk, scfg in SEASONAL_THEMES.items():
            self.cbSeasonTheme.addItem(scfg["name_ru"], sk)
        self.cbSeasonTheme.currentIndexChanged.connect(self._update_seasonal_preview)
        f5.addRow("Сезонная тема:", self.cbSeasonTheme)

        st_r = QHBoxLayout()
        self.sldSeasonStr = QSlider(Qt.Orientation.Horizontal)
        self.sldSeasonStr.setRange(20, 100)
        self.sldSeasonStr.setValue(90)
        self.lblSeasonStr = QLabel("90%")
        self.sldSeasonStr.valueChanged.connect(lambda v: (self.lblSeasonStr.setText(f"{v}%"), self._update_seasonal_preview()))
        st_r.addWidget(self.sldSeasonStr, 1)
        st_r.addWidget(self.lblSeasonStr)
        f5.addRow("Сила эффекта:", st_r)

        self.chkSeasonLm = QCheckBox("Также перекрасить освещение карты (Lightmap)")
        self.chkSeasonLm.setChecked(True)
        self.chkSeasonWeather = QCheckBox("Добавить погоду темы (env_snow / env_rain)")
        self.chkSeasonWeather.setChecked(True)
        self.chkSeasonSky = QCheckBox("Сменить небо (skyname) под выбранный сезон")
        self.chkSeasonSky.setChecked(True)
        f5.addRow(self.chkSeasonLm)
        f5.addRow(self.chkSeasonWeather)
        f5.addRow(self.chkSeasonSky)

        self.lblSeasonHint = QLabel("")
        self.lblSeasonHint.setWordWrap(True)
        set_qss(self.lblSeasonHint, "color: #93A5C0; font-size: 11px;")
        f5.addRow(self.lblSeasonHint)
        s5_left.addWidget(gb_s5)

        bReskinBsp = QPushButton("❄️ Перекрасить открытую карту (.bsp)...")
        bReskinBsp.setProperty("accent", "ok")
        bReskinBsp.setMinimumHeight(40)
        bReskinBsp.clicked.connect(self._run_seasonal_bsp)
        s5_left.addWidget(bReskinBsp)

        bReskinWad = QPushButton("🧱 Перекрасить отдельный WAD-архив (.wad) в выбранный сезон...")
        bReskinWad.setProperty("accent", "sparta")
        bReskinWad.setMinimumHeight(36)
        bReskinWad.clicked.connect(self._run_seasonal_wad)
        s5_left.addWidget(bReskinWad)
        s5_left.addStretch(1)
        s5_cols.addLayout(s5_left, 2)

        s5_right = QVBoxLayout()
        self.lblSeasonPvCap = QLabel("Живое превью текстуры карты (До / После):")
        set_qss(self.lblSeasonPvCap, "color: #F0BA49; font-weight: 600;")
        s5_right.addWidget(self.lblSeasonPvCap)
        pv5 = QHBoxLayout()
        self.lblSeasonOld = QLabel("Оригинал текстуры")
        self.lblSeasonOld.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblSeasonOld.setMinimumSize(210, 210)
        set_qss(self.lblSeasonOld, "background: #10151E; border: 1px solid #2D394D; border-radius: 5px;")
        self.lblSeasonNew = QLabel("После сезонного рескина")
        self.lblSeasonNew.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblSeasonNew.setMinimumSize(210, 210)
        set_qss(self.lblSeasonNew, "background: #10151E; border: 1px solid #2D394D; border-radius: 5px;")
        pv5.addWidget(self.lblSeasonOld, 1)
        pv5.addWidget(self.lblSeasonNew, 1)
        s5_right.addLayout(pv5, 1)
        s5_cols.addLayout(s5_right, 3)
        l5.addLayout(s5_cols, 1)
        self.tabs.addTab(t5, "❄️ Сезонный рескин")

        # --- Tab 6 (v3.6): 1-Click Ad Cleaner & Server Rebrander ---
        t6 = QWidget()
        l6 = QVBoxLayout(t6)
        l6.setSpacing(7)
        l6.addWidget(_step_banner("Находит чужие баннеры, логотипы, рекламные строки и объекты, затем заменяет их или стирает. Карта сохраняется под новым именем вместе с .res, оригинал остаётся."))

        ad_cols = QHBoxLayout()
        ad_cols.setSpacing(10)

        # Left: Found Ad Textures + Before/After Preview
        ad_left = QVBoxLayout()
        hdr6 = QHBoxLayout()
        self.lblAdSummary = QLabel("Откройте карту .bsp — реклама найдётся автоматически.")
        self.lblAdSummary.setWordWrap(True)
        set_qss(self.lblAdSummary, "color: #F0BA49; font-weight: 600;")
        hdr6.addWidget(self.lblAdSummary, 1)
        self.btnAdToggleAll = QPushButton("Показать все текстуры")
        self.btnAdToggleAll.setCheckable(True)
        self.btnAdToggleAll.toggled.connect(self._toggle_ad_all_textures)
        hdr6.addWidget(self.btnAdToggleAll)
        ad_left.addLayout(hdr6)

        self.listAdTex = QListWidget()
        self.listAdTex.setProperty("emptyText", "Откройте карту. Реклама найдётся автоматически")
        self.listAdTex.setIconSize(QtCore.QSize(56, 40))
        self.listAdTex.currentItemChanged.connect(self._update_ad_preview)
        ad_left.addWidget(self.listAdTex, 1)

        pv6 = QHBoxLayout()
        self.lblAdOld = QLabel("Чужая реклама (До)")
        self.lblAdOld.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblAdOld.setMinimumSize(210, 130)
        set_qss(self.lblAdOld, "background: #10151E; border: 1px solid #2D394D; border-radius: 5px;")
        self.lblAdNew = QLabel("Замена (После)")
        self.lblAdNew.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblAdNew.setMinimumSize(210, 130)
        set_qss(self.lblAdNew, "background: #10151E; border: 1px solid #2D394D; border-radius: 5px;")
        pv6.addWidget(self.lblAdOld, 1)
        pv6.addWidget(self.lblAdNew, 1)
        ad_left.addLayout(pv6)
        ad_cols.addLayout(ad_left, 5)

        # Right: Mode + Own Banner Generator / PNG Picker + Safety Checkboxes + Run CTA
        ad_body = QtWidgets.QWidget()
        ad_right = QVBoxLayout(ad_body)
        ad_right.setContentsMargins(0, 0, 4, 0)
        ad_scroll = QtWidgets.QScrollArea()
        ad_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        ad_scroll.setWidgetResizable(True)
        ad_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ad_scroll.setWidget(ad_body)
        gb_mode = QGroupBox("Шаг 1 — Что сделать с найденной рекламой")
        fm_m = QFormLayout(gb_mode)
        self.cbAdMode = QComboBox()
        self.cbAdMode.addItem("🎨 Убрать чужую и вставить свою рекламу", "replace_own")
        self.cbAdMode.addItem("🧹 Просто стереть рекламу (залить фоном/стеной карты)", "clean_neutral")
        self.cbAdMode.currentIndexChanged.connect(self._on_ad_mode_changed)
        fm_m.addRow("Действие:", self.cbAdMode)

        self.cbAdNeutral = QComboBox()
        self.cbAdNeutral.currentIndexChanged.connect(self._update_ad_preview)
        fm_m.addRow("Нейтральный фон:", self.cbAdNeutral)
        ad_right.addWidget(gb_mode)

        self.gbOwnAd = QGroupBox("Шаг 2 — Своя реклама")
        fm_o = QFormLayout(self.gbOwnAd)
        self.cbAdSource = QComboBox()
        self.cbAdSource.addItem("⚡ Сгенерировать баннер прямо здесь (текст + стиль)", "generate")
        self.cbAdSource.addItem("🖼 Загрузить свои картинки (PNG / JPG)", "png")
        self.cbAdSource.currentIndexChanged.connect(self._on_ad_mode_changed)
        fm_o.addRow("Источник:", self.cbAdSource)

        self.edAdTitle1 = QLineEdit("МОЙ СЕРВЕР CS 1.6")
        self.edAdTitle1.textChanged.connect(self._update_ad_preview)
        self.edAdSub1 = QLineEdit("IP: 127.0.0.1:27015 · t.me/myserver")
        self.edAdSub1.textChanged.connect(self._update_ad_preview)
        self.edAdTitle2 = QLineEdit("VIP БЕСПЛАТНО · /VIP")
        self.edAdTitle2.setPlaceholderText("2-я сторона перекидных щитов (необязательно)")
        self.edAdTitle2.textChanged.connect(self._update_ad_preview)
        self.edAdSub2 = QLineEdit("1000 FPS · БЕЗ ЛАГОВ")
        self.edAdSub2.textChanged.connect(self._update_ad_preview)
        self.cbAdStyle = QComboBox()
        for sk, sv in BANNER_STYLES.items():
            self.cbAdStyle.addItem(sv["name_ru"], sk)
        self.cbAdStyle.currentIndexChanged.connect(self._update_ad_preview)

        fm_o.addRow("Заголовок (сторона 1):", self.edAdTitle1)
        fm_o.addRow("IP / Сайт / TG:", self.edAdSub1)
        fm_o.addRow("Сторона 2 (щит 180°):", self.edAdTitle2)
        fm_o.addRow("Подзаголовок 2:", self.edAdSub2)
        fm_o.addRow("Стиль баннера:", self.cbAdStyle)

        png_row = QHBoxLayout()
        self.btnAdPng1 = QPushButton("🖼 Баннер #1...")
        self.btnAdPng1.clicked.connect(lambda: self._pick_ad_png(1))
        self.btnAdPng2 = QPushButton("🖼 Баннер #2 (180°)...")
        self.btnAdPng2.clicked.connect(lambda: self._pick_ad_png(2))
        self.btnAdLogo = QPushButton("🛡 Лого 1:1...")
        self.btnAdLogo.clicked.connect(lambda: self._pick_ad_png(3))
        png_row.addWidget(self.btnAdPng1)
        png_row.addWidget(self.btnAdPng2)
        png_row.addWidget(self.btnAdLogo)
        fm_o.addRow("Свои PNG:", png_row)
        ad_right.addWidget(self.gbOwnAd)

        gb_safe = QGroupBox("Шаг 3 — Безопасность сервера")
        vl_s = QVBoxLayout(gb_safe)
        self.chkAdMirror = QCheckBox("Зеркалить обратную сторону щитов")
        self.chkAdMirror.setChecked(True)
        self.chkAdMirror.toggled.connect(self._update_ad_preview)
        self.chkAdTxt = QCheckBox("Очистить рекламу в .txt и скопировать .res")
        self.chkAdTxt.setChecked(True)
        self.chkAdEnts = QCheckBox("Удалить рекламные game_text и спрайты")
        self.chkAdEnts.setChecked(True)
        self.chkAdKillRot = QCheckBox("Удалить вращающиеся щиты с карты")
        self.chkAdKillRot.setChecked(False)
        self.chkAdZip = QCheckBox("Упаковать карту и ресурсы в ZIP для FastDL")
        self.chkAdZip.setChecked(False)
        for ck in (self.chkAdMirror, self.chkAdTxt, self.chkAdEnts, self.chkAdKillRot, self.chkAdZip):
            vl_s.addWidget(ck)
        ad_right.addWidget(gb_safe)

        btnRunAdClean = QPushButton("🧹 Обработать и сохранить карту...")
        btnRunAdClean.setProperty("accent", "sparta")
        btnRunAdClean.setMinimumHeight(38)
        btnRunAdClean.clicked.connect(self._run_bsp_ad_cleaner)
        ad_right.addStretch(1)
        ad_side = QVBoxLayout()
        ad_side.addWidget(ad_scroll, 1)
        ad_side.addWidget(btnRunAdClean)
        ad_cols.addLayout(ad_side, 5)
        l6.addLayout(ad_cols, 1)
        self.tabs.addTab(t6, "🧹 Реклама на карте")

        if 0 <= int(initial_tab) < self.tabs.count():
            self.tabs.setCurrentIndex(int(initial_tab))
        self._on_ad_mode_changed()

        lay.addWidget(self.tabs, 1)

        bot = QHBoxLayout()
        self.lblMapStats = QLabel("Карта не загружена.")
        bot.addWidget(self.lblMapStats, 1)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        bot.addWidget(bClose)
        lay.addLayout(bot)

        if initial_bsp and Path(initial_bsp).is_file():
            self._load_bsp_file(initial_bsp)

    def _pick_bsp(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите карту CS 1.6 (.bsp)", "", "GoldSrc BSP (*.bsp *.BSP)")
        if f:
            self._load_bsp_file(f)

    def _pick_steam_bsp(self) -> None:
        cs_m = discover_tools().get("cs16_models")
        init_d = str(Path(cs_m).parent / "maps") if cs_m else ""
        f, _ = QFileDialog.getOpenFileName(self, "Выберите карту Steam CS 1.6 (.bsp)", init_d, "GoldSrc BSP (*.bsp *.BSP)")
        if f:
            self._load_bsp_file(f)

    def _load_bsp_file(self, path: str) -> None:
        def _work(p: str):
            b = parse_bsp_v30(p, load_textures=True)
            m = extract_bsp_world_mesh(b)
            return b, m

        def _done(res) -> None:
            b, m = res
            self.bsp = b
            self.world_mesh = m
            self.edBspPath.setText(str(b.path))
            self.placements.clear()
            self.tblSpots.setRowCount(0)
            self.glMap.load_bsp(b, m)
            self.cbSpawn.blockSignals(True)
            self.cbSpawn.clear()
            for idx, sp in enumerate(b.spawn_points[:16]):
                self.cbSpawn.addItem(f"Спавн #{idx + 1} ({int(sp[0])}, {int(sp[1])}, {int(sp[2])})", idx)
            if self.cbSpawn.count() == 0:
                self.cbSpawn.addItem("Центр карты", 0)
            self.cbSpawn.blockSignals(False)
            self._populate_tex_list()
            self._refresh_adv_bsp_info()
            self._update_seasonal_preview()
            self._refresh_ad_cleaner_scan()
            self.lblMapStats.setText(
                f"Карта: {b.path.name} | Треугольников: {m['total_triangles']} | Текстур: {len(b.textures)} | Спавнов: {len(b.spawn_points)}"
            )

        _run_async_dlg(self, f"Загрузка 3D-карты {Path(path).name}...", _work, _done, "Ошибка открытия BSP", path)

    def _populate_tex_list(self) -> None:
        self.listBspTex.clear()
        if not self.bsp:
            return
        q = self.edTexFilter.text().strip().lower()
        for t in self.bsp.textures:
            if q and q not in t.name.lower():
                continue
            src_tag = "в .bsp" if t.embedded else (t.wad_source or "внешн. WAD")
            it = QListWidgetItem(f"{t.name}  ({t.width}×{t.height} · {src_tag})")
            it.setData(Qt.ItemDataRole.UserRole, t.index)
            if t.rgba is not None:
                it.setIcon(QIcon(_pil_to_pix(Image.fromarray(t.rgba, mode="RGBA"), 56, 56)))
            self.listBspTex.addItem(it)

    def _filter_bsp_textures(self) -> None:
        self._populate_tex_list()

    def _on_bsp_tex_selected(self, cur, _prev) -> None:
        if cur is None or self.bsp is None:
            return
        ti = int(cur.data(Qt.ItemDataRole.UserRole))
        t = self.bsp.textures[ti]
        self.lblTexInfo.setText(f"Текстура #{ti}: {t.name} | Размер: {t.width}×{t.height} px | Источник: {'внутри .bsp' if t.embedded else (t.wad_source or 'WAD')}")
        if t.rgba is not None:
            self.lblOldTex.setPixmap(_pil_to_pix(Image.fromarray(t.rgba, mode="RGBA"), 240, 220))
        else:
            self.lblOldTex.setText("Нет превью (внешний WAD не найден)\nНо вы всё равно можете вшить свою картинку прямо в .bsp.")

    def _pick_replacement_banner(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите картинку/баннер", "", "Images (*.png *.jpg *.jpeg *.bmp *.tga *.webp)")
        if not f:
            return
        with Image.open(f) as im:
            self._pending_tex_img = im.convert("RGBA").copy()
        self.lblNewTex.setPixmap(_pil_to_pix(self._pending_tex_img, 240, 220))

    def _save_patched_bsp(self) -> None:
        if not self.bsp or self._pending_tex_img is None:
            QMessageBox.warning(self, "Замена текстуры", "Выберите текстуру карты слева и загрузите свою картинку справа.")
            return
        cur = self.listBspTex.currentItem()
        if cur is None:
            return
        ti = int(cur.data(Qt.ItemDataRole.UserRole))
        default_out = str(self.bsp.path.with_name(f"{self.bsp.path.stem}_ad.bsp"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить обновлённую карту (.bsp)", default_out, "GoldSrc BSP (*.bsp)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            QMessageBox.information(
                self, "Карта обновлена",
                f"Текстура «{res['replaced_name']}» ({res['width']}×{res['height']}) успешно вшита прямо в .bsp.\n"
                f"Файл: {res['bsp_path']} ({res['bsp_size'] // 1024} КБ)\n"
                f"Рекомендуем дать карте уникальное имя (например {Path(out_p).name}), чтобы игроки скачали её с FastDL.",
            )
            self._load_bsp_file(res["bsp_path"])

        _run_async_dlg(
            self, "Вшивка новой текстуры в .bsp (4 мипмапа + 256 цв.)...",
            replace_bsp_texture_binary, _done, "Ошибка патча BSP",
            self.bsp.path, ti, self._pending_tex_img, out_p, create_backup=True,
        )

    def _on_map_wall_clicked(self, hit: dict[str, Any]) -> None:
        kind = str(self.cbPlaceKind.currentData() or "wall_sprite")
        pl = compute_placement_from_wall_hit(hit["pos"], hit["normal"], kind=kind)
        pl["resource"] = self.edPlaceRes.text().strip() or "sprites/sparta_banner.spr"
        pl["scale"] = float(self.spPlaceScale.value())
        pl["label"] = f"spot_{len(self.placements) + 1}"
        self.placements.append(pl)
        self.glMap.markers = list(self.placements)
        self.glMap.update()

        row = self.tblSpots.rowCount()
        self.tblSpots.insertRow(row)
        ox, oy, oz = pl["origin"]
        ap, ay, ar = pl["angles"]
        self.tblSpots.setItem(row, 0, QTableWidgetItem(Path(pl["resource"]).name))
        self.tblSpots.setItem(row, 1, QTableWidgetItem(f"{ox:.1f} {oy:.1f} {oz:.1f}"))
        self.tblSpots.setItem(row, 2, QTableWidgetItem(f"{ap:.1f} {ay:.1f} {ar:.1f}"))
        self.tblSpots.setItem(row, 3, QTableWidgetItem(f"{pl['scale']:.2f}"))

    def _delete_spot(self) -> None:
        r = self.tblSpots.currentRow()
        if 0 <= r < len(self.placements):
            self.placements.pop(r)
            self.tblSpots.removeRow(r)
            self.glMap.markers = list(self.placements)
            self.glMap.update()

    def _clear_spots(self) -> None:
        self.placements.clear()
        self.tblSpots.setRowCount(0)
        self.glMap.markers = []
        self.glMap.update()

    def _copy_ini(self) -> None:
        if not self.placements:
            QMessageBox.information(self, "Экспорт координат", "Кликните ЛКМ по стене или полу карты в 3D, чтобы добавить точки.")
            return
        txt = export_bsp_placements_ini(self.bsp.path.name if self.bsp else "de_dust2", self.placements)
        cb = QtWidgets.QApplication.clipboard()
        if cb is not None:
            cb.setText(txt)
        QMessageBox.information(self, "Скопировано", f"Координаты ({len(self.placements)} точек) скопированы в буфер:\n\n{txt[:600]}")

    def _save_ini(self) -> None:
        if not self.placements:
            QMessageBox.information(self, "Экспорт координат", "Сначала поставьте хотя бы 1 точку кликом по стене карты.")
            return
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить конфиг координат (.ini)", "sparta_banners.ini", "INI Config (*.ini);;Text (*.txt)")
        if not out_p:
            return
        txt = export_bsp_placements_ini(self.bsp.path.name if self.bsp else "de_dust2", self.placements)
        Path(out_p).write_text(txt, encoding="utf-8")
        QMessageBox.information(self, "Сохранено", f"Готовый конфиг координат сохранён:\n{out_p}")

    def _refresh_adv_bsp_info(self) -> None:
        if not self.bsp:
            return
        info = inspect_bsp_advanced(self.bsp)
        warn = "  Мало для 32 слотов" if info["needs_more_spawns"] else "  Хватает на 32 слота"
        self.lblAdvBspInfo.setText(
            f"Карта: {info['map_name']}.bsp | Спавны: CT = {info['ct_count']}, T = {info['t_count']} (итого {info['total_slots']} слотов{warn})\n"
            f"Небо: {info['skyname']} | Погода: {', '.join(info['weather']) or 'нет'} | Звуков ambient_generic: {len(info['ambients'])} | Lightmap: {info['lightmap_bytes'] // 1024} КБ"
        )
        if info["needs_more_spawns"]:
            self.cbExpandSpawns.setCurrentIndex(1)

    def _on_light_preset_changed(self) -> None:
        lk = str(self.cbLightPreset.currentData() or "")
        if lk and lk in LIGHTMAP_PRESETS:
            self.lblLmHint.setText(LIGHTMAP_PRESETS[lk]["hint_ru"])
        else:
            self.lblLmHint.setText("Освещение карты останется оригинальным.")

    def _save_advanced_bsp(self) -> None:
        if not self.bsp:
            QMessageBox.warning(self, "Карта не открыта", "Сначала откройте .bsp карту сверху.")
            return
        lk = str(self.cbLightPreset.currentData() or "") or None
        sp_n = int(self.cbExpandSpawns.currentData() or 0)
        sky_txt = self.cbNewSky.currentData()
        if sky_txt is None:
            raw_t = self.cbNewSky.currentText().strip()
            sky_txt = "" if raw_t.startswith("(") else raw_t
        suffix = f"_{lk.split('_')[0]}" if lk else ("_32slots" if sp_n > 0 else "_mod")
        default_out = str(self.bsp.path.with_name(f"{self.bsp.path.stem}{suffix}.bsp"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить обновлённую карту (.bsp)", default_out, "GoldSrc BSP (*.bsp)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            QMessageBox.information(
                self, "Карта .bsp обновлена",
                f"Файл сохранён: {res['bsp_path']} ({res['bsp_size'] // 1024} КБ)\n"
                f"Спавны: CT = {res['ct_count']} (+{res['added_ct']}), T = {res['t_count']} (+{res['added_t']}) → {res['total_slots']} слотов\n"
                f"Небо: {res['skyname']} | Погода: {', '.join(res['weather']) or 'без изменений'}\n"
                f"Lightmap изменён: {'Да' if res['lightmap_patched'] else 'Нет'} | Отключено ambient-звуков: {res['muted_ambients']}",
            )
            self._load_bsp_file(res["bsp_path"])

        _run_async_dlg(
            self, "Патч карты .bsp (спавны / lightmap / сущности)...",
            patch_bsp_advanced, _done, "Ошибка патча BSP",
            self.bsp.path, out_p,
            expand_spawns_per_team=sp_n,
            lightmap_preset=lk,
            new_skyname=str(sky_txt or "") or None,
            weather_mode=str(self.cbWeather.currentData() or "keep"),
            fog_enabled=self.chkFog.isChecked(),
            mute_ambients=self.chkMuteAmb.isChecked(),
        )

    def _inject_animated_banner_bsp(self) -> None:
        if not self.bsp:
            QMessageBox.warning(self, "Карта не открыта", "Сначала откройте карту .bsp и выберите текстуру щита слева.")
            return
        cur = self.listBspTex.currentItem()
        if cur is None:
            QMessageBox.warning(self, "Выберите текстуру", "Выберите текстуру щита/стены в списке слева.")
            return
        ti = int(cur.data(Qt.ItemDataRole.UserRole))
        t = self.bsp.textures[ti]
        f, _ = QFileDialog.getOpenFileName(
            self, "Выберите GIF / WebP / MP4 (или статичный PNG для неонового перелива)", "",
            "Animations & Images (*.gif *.webp *.apng *.mp4 *.avi *.png *.jpg)",
        )
        if not f:
            return
        ext = Path(f).suffix.lower()
        try:
            if ext in (".gif", ".webp", ".apng", ".mp4", ".avi"):
                frames = load_animation_frames_from_file(f, (t.width, t.height), max_frames=8)
            else:
                with Image.open(f) as im:
                    frames = generate_animated_glow_frames(im.convert("RGBA").resize((t.width, t.height)), effect_key="neon_scan", num_frames=8)
        except Exception as ex:
            QMessageBox.warning(self, "Ошибка кадров", friendly_error(ex))
            return
        default_out = str(self.bsp.path.with_name(f"{self.bsp.path.stem}_animad.bsp"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить карту с анимированным баннером (.bsp)", default_out, "GoldSrc BSP (*.bsp)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            QMessageBox.information(
                self, "Анимированный баннер вшит",
                f"Вшита последовательность из {res['num_frames']} кадров ({', '.join(res['frame_names'])}).\n"
                f"Файл: {res['bsp_path']}\nВ CS 1.6 баннер начнёт анимироваться автоматически без плагинов.",
            )
            self._load_bsp_file(res["bsp_path"])

        _run_async_dlg(
            self, "Вшивка анимированной последовательности +0..+9 в .bsp...",
            inject_animated_sequence_into_bsp, _done, "Ошибка анимации BSP",
            self.bsp.path, ti, frames, out_p,
        )

    def _scan_bsp_deps(self) -> None:
        if not self.bsp:
            QMessageBox.warning(self, "Карта не открыта", "Сначала откройте .bsp карту.")
            return
        res = scan_bsp_dependencies(self.bsp.path, include_stock_assets=self.chkIncludeStock.isChecked())
        self.lblDepSummary.setText(
            f"Карта: {res['map_name']}.bsp | Всего зависимостей: {len(res['dependencies'])} | "
            f"Найдено на диске: {res['found_count']} | Отсутствует: {res['missing_count']}"
        )
        self.tblDeps.setRowCount(0)
        for it in res["dependencies"]:
            r = self.tblDeps.rowCount()
            self.tblDeps.insertRow(r)
            self.tblDeps.setItem(r, 0, QTableWidgetItem(it["kind"]))
            self.tblDeps.setItem(r, 1, QTableWidgetItem(it["rel_path"]))
            st = QTableWidgetItem("✅ Найден" if it["found"] else "❌ Не найден")
            st.setForeground(QColor("#3BD484" if it["found"] else "#FF6B72"))
            self.tblDeps.setItem(r, 2, st)
            self.tblDeps.setItem(r, 3, QTableWidgetItem(f"{it['size_kb']:.1f}" if it["found"] else "—"))
        self.txtResPreview.setPlainText(res["res_text"])

    def _export_res_zip(self) -> None:
        if not self.bsp:
            QMessageBox.warning(self, "Карта не открыта", "Сначала откройте .bsp карту.")
            return
        default_zip = str(self.bsp.path.with_name(f"{self.bsp.path.stem}_fastdl_pack.zip"))
        out_zip, _ = QFileDialog.getSaveFileName(self, "Сохранить FastDL ZIP карты + .res", default_zip, "ZIP Archive (*.zip)")
        if not out_zip:
            return

        def _done(res: dict[str, Any]) -> None:
            QMessageBox.information(
                self, "Архив карты и .res готовы",
                f"Упаковано файлов: {res['packed_files']} | Не найдено на диске: {res['missing_count']}\n"
                f"Файл .res: {res['res_path']}\nZIP-архив: {res['zip_path']} ({res['zip_size'] // 1024} КБ)",
            )

        _run_async_dlg(
            self, "Сборка maps/<map>.res и FastDL ZIP...",
            export_bsp_res_and_zip, _done, "Ошибка упаковки BSP",
            self.bsp.path, out_zip, include_stock_assets=self.chkIncludeStock.isChecked(),
        )

    def _update_seasonal_preview(self) -> None:
        tk = str(self.cbSeasonTheme.currentData() or "winter_snow")
        tcfg = SEASONAL_THEMES.get(tk, {})
        self.lblSeasonHint.setText(tcfg.get("hint_ru", ""))
        if not self.bsp:
            return
        # Pick current selected texture on Tab 2 or first valid embedded/loaded texture
        sample_tex = None
        cur = self.listBspTex.currentItem()
        if cur is not None:
            ti = int(cur.data(Qt.ItemDataRole.UserRole))
            if 0 <= ti < len(self.bsp.textures) and self.bsp.textures[ti].rgba is not None:
                sample_tex = self.bsp.textures[ti]
        if sample_tex is None:
            for t in self.bsp.textures:
                if t.rgba is not None and t.width >= 32 and t.height >= 32 and not is_bsp_texture_protected(t.name):
                    sample_tex = t
                    break
        if sample_tex is None or sample_tex.rgba is None:
            return
        strength = self.sldSeasonStr.value() / 100.0
        res_rgba = preview_seasonal_texture(sample_tex.rgba, sample_tex.name, theme_key=tk, strength=strength)
        self.lblSeasonPvCap.setText(f"Превью «{sample_tex.name}» ({sample_tex.width}×{sample_tex.height}) → {tcfg.get('name_ru', tk)}:")
        self.lblSeasonOld.setPixmap(_pil_to_pix(Image.fromarray(sample_tex.rgba, mode="RGBA"), 230, 220))
        self.lblSeasonNew.setPixmap(_pil_to_pix(Image.fromarray(res_rgba, mode="RGBA"), 230, 220))

    def _run_seasonal_bsp(self) -> None:
        if not self.bsp:
            QMessageBox.warning(self, "Карта не открыта", "Сначала откройте карту .bsp сверху.")
            return
        tk = str(self.cbSeasonTheme.currentData() or "winter_snow")
        sfx = tk.split("_")[0]
        default_out = str(self.bsp.path.with_name(f"{self.bsp.path.stem}_{sfx}.bsp"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить сезонную карту (.bsp)", default_out, "GoldSrc BSP (*.bsp)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            QMessageBox.information(
                self, "Сезонный рескин карты готов",
                f"Файл сохранён: {res['bsp_path']} ({res['bsp_size'] // 1024} КБ)\n"
                f"Перекрашено текстур: {res['reskinned_textures']} из {res['total_textures']} | Защищено (решётки/вода/clip): {res['skipped_protected']}\n"
                f"Lightmap: {'обновлён' if res['lightmap_patched'] else 'без изменений'} | Тема: {res['theme_key']}",
            )
            self._load_bsp_file(res["bsp_path"])

        _run_async_dlg(
            self, f"Сезонный рескин {self.bsp.path.name} ({tk})...",
            reskin_bsp_seasonal_binary, _done, "Ошибка сезонного рескина BSP",
            self.bsp.path, out_p,
            theme_key=tk,
            strength=self.sldSeasonStr.value() / 100.0,
            also_patch_lightmap=self.chkSeasonLm.isChecked(),
            also_add_weather=self.chkSeasonWeather.isChecked(),
            also_set_sky=self.chkSeasonSky.isChecked(),
        )

    def _run_seasonal_wad(self) -> None:
        wad_in, _ = QFileDialog.getOpenFileName(self, "Выберите WAD3-архив текстур (.wad)", "", "GoldSrc WAD3 (*.wad *.WAD)")
        if not wad_in:
            return
        tk = str(self.cbSeasonTheme.currentData() or "winter_snow")
        sfx = tk.split("_")[0]
        default_out = str(Path(wad_in).with_name(f"{Path(wad_in).stem}_{sfx}.wad"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить сезонный WAD3 (.wad)", default_out, "GoldSrc WAD3 (*.wad)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            prot_c = max(0, int(res["total_entries"]) - int(res["reskinned_count"]))
            QMessageBox.information(
                self, "Сезонный WAD готов",
                f"WAD сохранён: {res['wad_path']} ({res['wad_size'] // 1024} КБ)\n"
                f"Перекрашено текстур: {res['reskinned_count']} из {res['total_entries']} | Защищено/пропущено: {prot_c}",
            )

        _run_async_dlg(
            self, f"Сезонный рескин WAD3 ({tk})...",
            reskin_wad3_seasonal, _done, "Ошибка сезонного рескина WAD3",
            wad_in, out_p, theme_key=tk, strength=self.sldSeasonStr.value() / 100.0,
        )

    # --- Tab 6 (v3.6): 1-Click BSP Ad Cleaner & Rebrander ---

    def _on_ad_mode_changed(self) -> None:
        is_own = str(self.cbAdMode.currentData() or "replace_own") == "replace_own"
        self.gbOwnAd.setEnabled(is_own)
        self._update_ad_preview()

    def _toggle_ad_all_textures(self, checked: bool) -> None:
        self._ad_show_all_tex = bool(checked)
        self._populate_ad_tex_list()

    def _pick_ad_png(self, slot: int) -> None:
        titles = {1: "Баннер #1 (основной щит)", 2: "Баннер #2 (обратная сторона 180°)", 3: "Квадратный логотип 1:1"}
        f, _ = QFileDialog.getOpenFileName(self, titles.get(slot, "Баннер"), "", "Images (*.png *.jpg *.jpeg *.bmp *.tga *.webp)")
        if not f:
            return
        try:
            im = Image.open(f).convert("RGBA")
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка изображения", friendly_error(exc))
            return
        if slot == 1:
            self._ad_banner1_img = im
            set_button_text(self.btnAdPng1, f"✅ {Path(f).name[:14]}")
        elif slot == 2:
            self._ad_banner2_img = im
            set_button_text(self.btnAdPng2, f"✅ {Path(f).name[:14]}")
        else:
            self._ad_logo_img = im
            set_button_text(self.btnAdLogo, f"✅ {Path(f).name[:14]}")
        self.cbAdSource.setCurrentIndex(1)  # switch to PNG mode automatically
        self._update_ad_preview()

    def _refresh_ad_cleaner_scan(self) -> None:
        self._ad_scan = None
        self.listAdTex.clear()
        self.cbAdNeutral.clear()
        if not self.bsp:
            return
        try:
            _, rep = scan_bsp_ads(self.bsp.path)
            self._ad_scan = rep
        except Exception as exc:
            self.lblAdSummary.setText(f"Не удалось просканировать рекламу: {exc}")
            return

        # Fill neutral texture picker with clean embedded textures
        ad_set = {c.tex_index for c in rep.ad_textures}
        for t in self.bsp.textures:
            if t.rgba is None or t.index in ad_set or is_bsp_texture_protected(t.name):
                continue
            self.cbAdNeutral.addItem(f"[{t.index}] {t.name} ({t.width}×{t.height})", t.index)
        if rep.neutral_tex_index is not None:
            ni = self.cbAdNeutral.findData(rep.neutral_tex_index)
            if ni >= 0:
                self.cbAdNeutral.setCurrentIndex(ni)

        n_ads = len(rep.ad_textures)
        n_rot = len(rep.rotating_ad_entity_indices)
        n_txt = len(rep.txt_ad_lines)
        parts = [f"Найдено рекламных текстур: {n_ads}"]
        if n_rot:
            parts.append(f"поворотных щитов/планок: {n_rot}")
        if n_txt:
            parts.append(f"строк в .txt: {n_txt}")
        self.lblAdSummary.setText(" · ".join(parts) + (" — отмечены галочками ниже." if n_ads else " (нажмите «Показать все текстуры», если баннер скрыт под обычным именем)."))
        self._populate_ad_tex_list()

    def _populate_ad_tex_list(self) -> None:
        self.listAdTex.clear()
        if not self.bsp or not self._ad_scan:
            return
        items = self._ad_scan.all_textures if self._ad_show_all_tex else self._ad_scan.ad_textures
        if not items and not self._ad_show_all_tex:
            items = self._ad_scan.all_textures
        for c in items:
            tags: list[str] = [f"{c.width}×{c.height}", f"{c.faces_count} гр."]
            if c.auto_mirror_x:
                tags.append("⇄ Авто-зеркало X")
            if c.is_square_logo:
                tags.append("Лого 1:1")
            if c.is_rotating_billboard:
                tags.append("Призматрон")
            it = QListWidgetItem(f"[{c.tex_index}] {c.name}  ({' · '.join(tags)})")
            it.setData(Qt.ItemDataRole.UserRole, c.tex_index)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if c.is_likely_ad else Qt.CheckState.Unchecked)
            t = self.bsp.textures[c.tex_index]
            if t.rgba is not None:
                it.setIcon(QIcon(_pil_to_pix(Image.fromarray(t.rgba, mode="RGBA"), 56, 40)))
            self.listAdTex.addItem(it)
        if self.listAdTex.count() > 0:
            self.listAdTex.setCurrentRow(0)

    def _build_own_ad_images(self) -> tuple[Image.Image | None, Image.Image | None, Image.Image | None]:
        src_mode = str(self.cbAdSource.currentData() or "generate")
        if src_mode == "png":
            return self._ad_banner1_img, self._ad_banner2_img, self._ad_logo_img
        sk = str(self.cbAdStyle.currentData() or "sparta_gold")
        t1 = self.edAdTitle1.text().strip() or "CS 1.6 SERVER"
        s1 = self.edAdSub1.text().strip()
        t2 = self.edAdTitle2.text().strip() or t1
        s2 = self.edAdSub2.text().strip() or s1
        im1 = render_server_banner_image(t1, s1, 512, 256, style_key=sk)
        im2 = render_server_banner_image(t2, s2, 512, 256, style_key=sk)
        lg = render_server_banner_image(t1.split()[0][:10], "CS 1.6", 128, 128, style_key=sk)
        return im1, im2, lg

    def _update_ad_preview(self) -> None:
        if not self.bsp or not self._ad_scan:
            return
        cur = self.listAdTex.currentItem()
        if cur is None:
            return
        ti = int(cur.data(Qt.ItemDataRole.UserRole))
        t = self.bsp.textures[ti]
        cand = next((c for c in self._ad_scan.all_textures if c.tex_index == ti), None)
        if t.rgba is not None:
            self.lblAdOld.setPixmap(_pil_to_pix(Image.fromarray(t.rgba, mode="RGBA"), 220, 125))
        mode = str(self.cbAdMode.currentData() or "replace_own")
        if mode == "clean_neutral":
            n_idx = self.cbAdNeutral.currentData()
            if n_idx is not None and 0 <= int(n_idx) < len(self.bsp.textures) and self.bsp.textures[int(n_idx)].rgba is not None:
                im_new = Image.fromarray(self.bsp.textures[int(n_idx)].rgba, mode="RGBA")
                self.lblAdNew.setPixmap(_pil_to_pix(im_new, 220, 125))
            return
        im1, im2, lg = self._build_own_ad_images()
        if cand and cand.is_square_logo and lg is not None:
            pv = lg
        elif cand and cand.auto_mirror_x and (im2 or im1) is not None:
            pv = im2 or im1
        else:
            pv = im1
        if pv is not None:
            self.lblAdNew.setPixmap(_pil_to_pix(pv, 220, 125))

    def _run_bsp_ad_cleaner(self) -> None:
        if not self.bsp or not self._ad_scan:
            QMessageBox.information(self, "Карта не открыта", "Сначала откройте карту .bsp сверху.")
            return
        selected = [
            int(self.listAdTex.item(i).data(Qt.ItemDataRole.UserRole))
            for i in range(self.listAdTex.count())
            if self.listAdTex.item(i).checkState() == Qt.CheckState.Checked
        ]
        if not selected and not self.chkAdKillRot.isChecked() and not self.chkAdTxt.isChecked():
            QMessageBox.information(self, "Ничего не выбрано", "Отметьте галочками хотя бы одну рекламную текстуру слева.")
            return

        mode = str(self.cbAdMode.currentData() or "replace_own")
        im1, im2, lg = (self._build_own_ad_images() if mode == "replace_own" else (None, None, None))
        if mode == "replace_own" and im1 is None and im2 is None and lg is None:
            QMessageBox.warning(self, "Нет баннера", "Загрузите хотя бы Баннер #1 (PNG/JPG) или переключитесь на генератор баннера.")
            return

        rec_name = self._ad_scan.recommended_out_name
        default_out = str(self.bsp.path.with_name(rec_name))
        out_p, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить чистую карту под новым именем (.bsp)",
            default_out,
            "GoldSrc BSP (*.bsp)",
        )
        if not out_p:
            return
        if Path(out_p).name.lower() == self.bsp.path.name.lower():
            ans = QMessageBox.question(
                self,
                "Предупреждение CS 1.6 (Map differs)",
                "Вы сохраняете карту под тем же именем.\n"
                "Если игроки уже играли на оригинальной карте, сервер будет кикать их с ошибкой 'Map differs from server'.\n\n"
                "Рекомендуется сохранить под новым именем (например _clean.bsp). Всё равно продолжить?",
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        zip_out = str(Path(out_p).with_suffix(".zip")) if self.chkAdZip.isChecked() else None
        n_idx = self.cbAdNeutral.currentData()
        txt_hdr = f"*** {self.edAdTitle1.text().strip()} ***" if (mode == "replace_own" and self.edAdTitle1.text().strip()) else ""

        def _done(res: dict[str, Any]) -> None:
            lines = [
                f"Карта сохранена: {res['bsp_path']} ({res['file_size_bytes'] // 1024} КБ)",
                f"Заменено текстур: {res['textures_replaced']} из {res['textures_total']}",
            ]
            for d in res.get("replaced_details", []):
                mir = " (авто-зеркало X)" if d.get("mirrored_x") else ""
                lines.append(f"  • {d['name']} ({d['size']}) → {d['role']}{mir}")
            if res.get("entities_removed"):
                lines.append(f"Удалено рекламных entities: {res['entities_removed']}")
            if res.get("txt_out_path"):
                lines.append(f"Очищен .txt: удалено рекламных строк {res['txt_ad_lines_removed']} → {Path(res['txt_out_path']).name}")
            if res.get("res_out_path"):
                lines.append(f"Скопирован .res под новое имя: {Path(res['res_out_path']).name}")
            if res.get("zip_info"):
                lines.append(f"FastDL ZIP готов: {res['zip_info'].get('zip_path', '')}")
            QMessageBox.information(self, "Карта очищена от рекламы", "\n".join(lines))

        _run_async_dlg(
            self,
            "Очистка карты от чужой рекламы (пересборка BSP + 4 мипмапа)...",
            clean_and_rebrand_bsp,
            _done,
            "Ошибка очистки BSP",
            self.bsp.path,
            out_p,
            selected_tex_indices=selected,
            mode=mode,
            banner_image_1=im1,
            banner_image_2=im2,
            logo_image=lg,
            neutral_tex_index=int(n_idx) if n_idx is not None else None,
            respect_auto_mirror=self.chkAdMirror.isChecked(),
            remove_ad_entities=self.chkAdEnts.isChecked(),
            remove_rotating_billboards=self.chkAdKillRot.isChecked(),
            clean_companion_txt=self.chkAdTxt.isChecked(),
            custom_txt_header=txt_hdr,
            copy_companion_res=self.chkAdTxt.isChecked(),
            export_zip_path=zip_out,
        )


# ===========================================================================
# 3. FEATURE 3: SoundStudioDialog (CS 1.6 GoldSrc Sound Studio)
# ===========================================================================

class _WaveView(QtWidgets.QWidget):
    """Waveform with two markers. The nearest marker follows the mouse, so the part to keep is set right on the sound."""

    trimmed = Signal(float, float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._samples: np.ndarray | None = None
        self._peaks: np.ndarray | None = None
        self._dur = self._start = self._end = 0.0
        self._drag = ""
        self.setMinimumHeight(150)
        self.setMouseTracking(True)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)

    def set_sound(self, samples: np.ndarray, duration: float) -> None:
        # 4096 columns are enough for any window, a long track is not scanned again on every repaint
        arr = np.abs(np.asarray(samples, dtype=np.float32).reshape(-1))
        n = min(4096, max(1, len(arr)))
        self._peaks = np.maximum.reduceat(arr, np.arange(n) * len(arr) // n) if len(arr) else None
        self._dur = float(duration)
        self.update()

    def set_range(self, start: float, end: float) -> None:
        self._start, self._end = start, end if end > 0.01 else self._dur
        self.update()

    def _x(self, sec: float) -> float:
        return 1.0 + (self.width() - 3.0) * max(0.0, min(1.0, sec / self._dur)) if self._dur > 0 else 1.0

    def _sec(self, x: float) -> float:
        return max(0.0, min(self._dur, (x - 1.0) / max(1.0, self.width() - 3.0) * self._dur))

    def _nearest(self, x: float) -> str:
        return "start" if abs(x - self._x(self._start)) <= abs(x - self._x(self._end)) else "end"

    def mousePressEvent(self, e) -> None:
        if self._peaks is not None and e.button() == Qt.MouseButton.LeftButton:
            self._drag = self._nearest(qt_event_pos(e).x())
            self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._peaks is None:
            return
        x = qt_event_pos(e).x()
        near = min(abs(x - self._x(self._start)), abs(x - self._x(self._end))) < 8
        self.setCursor(Qt.CursorShape.SizeHorCursor if near or self._drag else Qt.CursorShape.ArrowCursor)
        if not self._drag:
            return
        sec, gap = self._sec(x), min(0.05, self._dur)
        if self._drag == "start":
            self._start = max(0.0, min(sec, self._end - gap))
        else:
            self._end = min(self._dur, max(sec, self._start + gap))
        self.trimmed.emit(self._start, self._end)
        self.update()

    def mouseReleaseEvent(self, _e) -> None:
        self._drag = ""

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        w, h = self.width(), self.height()
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        p.setPen(QColor(token("border")))
        p.setBrush(QColor(token("field")))
        p.drawRoundedRect(QtCore.QRectF(0.5, 0.5, w - 1.0, h - 1.0), 8, 8)
        if self._peaks is None:
            p.setPen(QColor(token("text3")))
            p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), "Здесь появится звуковая волна.\nПеретащите файл сюда или нажмите «Открыть звук».")
            return
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
        x0, x1 = self._x(self._start), self._x(self._end)
        p.fillRect(QtCore.QRectF(x0, 1, x1 - x0, h - 2), QColor(token("soft")))
        n, mid, amp = len(self._peaks), h / 2.0, h * 0.43
        cols = np.arange(w)
        first = cols * n // w
        last = np.maximum(first + 1, (cols + 1) * n // w)
        inside, outside = QColor(token("primary")), QColor(token("border_strong"))
        for x in range(2, w - 2):
            half = max(0.5, float(self._peaks[first[x]:last[x]].max()) * amp)
            p.fillRect(QtCore.QRectF(x, mid - half, 1, half * 2), inside if x0 <= x <= x1 else outside)
        for x, tone in ((x0, "green"), (x1, "red")):
            p.fillRect(QtCore.QRectF(x - 1, 1, 2, h - 2), QColor(token(tone)))
            p.fillRect(QtCore.QRectF(x - 4, 1, 8, 10), QColor(token(tone)))


class SoundStudioDialog(StudioDialog):
    """Beginner-friendly CS 1.6 Audio Converter (MP3/M4A/WAV/OGG -> strict GoldSrc Mono PCM WAV + Waveform + Batch)."""

    def __init__(self, initial_audio: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self._src_path: Path | None = None
        self._samples: np.ndarray | None = None
        self._sr: int = 22050
        self._dur: float = 0.0
        self._preset = "roundsound"
        self.setAcceptDrops(True)
        self.setWindowTitle("Звуковая студия")
        self.resize(820, 620)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        f_row = QHBoxLayout()
        self.edSrc = QLineEdit()
        self.edSrc.setReadOnly(True)
        self.edSrc.setPlaceholderText("MP3, M4A, WAV, WMA или OGG")
        bOpen = QPushButton("📂 Открыть звук…")
        bOpen.setProperty("accent", "sparta")
        bOpen.clicked.connect(self._pick_audio)
        bBatch = QPushButton("Целая папка…")
        bBatch.setIcon(get_icon("list", size=16))
        bBatch.setToolTip("Перевести все звуки папки в формат CS 1.6 с выбранными ниже настройками")
        bBatch.clicked.connect(self._batch_folder)
        f_row.addWidget(self.edSrc, 1)
        f_row.addWidget(bOpen)
        f_row.addWidget(bBatch)
        lay.addLayout(f_row)

        icons = {"roundsound": "sound", "weapon_sfx": "weapon", "fastdl_lite": "bolt"}
        self.presetBar = PresetBar([(k, c["name_ru"], icons.get(k, "sound"), c["hint_ru"]) for k, c in GOLDSRC_SOUND_PRESETS.items()])
        self.presetBar.picked.connect(self._apply_preset)
        lay.addWidget(self.presetBar)

        self.lblInfo = QLabel()
        self.lblInfo.setProperty("role", "muted")
        self.lblInfo.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        lay.addWidget(self.lblInfo)

        self.wave = _WaveView()
        self.wave.trimmed.connect(self._on_wave_trim)
        lay.addWidget(self.wave, 1)

        gb_cfg = QGroupBox("Обработка")
        grid = QtWidgets.QGridLayout(gb_cfg)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)

        self.spStart = QDoubleSpinBox(); self.spStart.setRange(0.0, 600.0); self.spStart.setSingleStep(0.5); self.spStart.setPrefix("с  "); self.spStart.setSuffix(" с")
        self.spEnd = QDoubleSpinBox(); self.spEnd.setRange(0.0, 600.0); self.spEnd.setSingleStep(0.5); self.spEnd.setPrefix("до  "); self.spEnd.setSuffix(" с"); self.spEnd.setSpecialValueText("до конца")
        self.spStart.valueChanged.connect(self._refresh_waveform)
        self.spEnd.valueChanged.connect(self._refresh_waveform)

        self.chkNorm = QCheckBox("Выровнять автоматически"); self.chkNorm.setChecked(True)
        self.spGain = QDoubleSpinBox(); self.spGain.setRange(-12.0, 12.0); self.spGain.setSingleStep(1.0); self.spGain.setDecimals(1); self.spGain.setValue(0.0); self.spGain.setPrefix("поправка  "); self.spGain.setSuffix(" дБ")

        self.spFadeIn = QSpinBox(); self.spFadeIn.setRange(0, 3000); self.spFadeIn.setSingleStep(100); self.spFadeIn.setValue(200); self.spFadeIn.setPrefix("нарастание  "); self.spFadeIn.setSuffix(" мс")
        self.spFadeOut = QSpinBox(); self.spFadeOut.setRange(0, 5000); self.spFadeOut.setSingleStep(100); self.spFadeOut.setValue(800); self.spFadeOut.setPrefix("затухание  "); self.spFadeOut.setSuffix(" мс")

        self.cbSr = QComboBox()
        self.cbSr.addItem("22050 Гц, стандарт CS 1.6", 22050)
        self.cbSr.addItem("11025 Гц, вдвое легче", 11025)
        self.cbBits = QComboBox()
        self.cbBits.addItem("16 бит, чистый звук", 16)
        self.cbBits.addItem("8 бит, вдвое легче", 8)

        for r, (cap, left, right) in enumerate((
            ("Отрезок:", self.spStart, self.spEnd), ("Громкость:", self.chkNorm, self.spGain),
            ("Края:", self.spFadeIn, self.spFadeOut), ("Формат:", self.cbSr, self.cbBits),
        )):
            grid.addWidget(QLabel(cap), r, 0)
            grid.addWidget(left, r, 1)
            grid.addWidget(right, r, 2)
        lay.addWidget(gb_cfg)

        bot = QHBoxLayout()
        self.btnListen = QPushButton("▶ Прослушать результат")
        self.btnListen.clicked.connect(self._preview_play)
        self.btnStop = QPushButton("⏹ Стоп")
        self.btnStop.clicked.connect(self._stop_play)
        self.btnSaveWav = QPushButton("💾 Сохранить .wav…")
        self.btnSaveWav.setProperty("accent", "ok")
        self.btnSaveWav.setMinimumHeight(38)
        self.btnSaveWav.clicked.connect(self._save_wav)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        bot.addWidget(self.btnListen); bot.addWidget(self.btnStop); bot.addStretch(1); bot.addWidget(self.btnSaveWav); bot.addWidget(bClose)
        lay.addLayout(bot)

        self._apply_preset("roundsound")
        self._show_info("Потяните зелёную и красную метки на волне, чтобы выбрать отрезок.")
        for b in (self.btnListen, self.btnStop, self.btnSaveWav):
            b.setEnabled(False)
        if initial_audio and Path(initial_audio).is_file():
            self._load_audio(initial_audio)

    def _show_info(self, text: str) -> None:
        self.lblInfo.setText(text)

    def _on_wave_trim(self, start: float, end: float) -> None:
        for sp, val in ((self.spStart, start), (self.spEnd, 0.0 if end >= self._dur - 0.005 else end)):
            sp.blockSignals(True)
            sp.setValue(val)
            sp.blockSignals(False)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if urls and Path(urls[0]).is_file():
            self._load_audio(urls[0])

    def done(self, r: int) -> None:
        self._stop_play()
        super().done(r)

    def _apply_preset(self, key: str) -> None:
        cfg = GOLDSRC_SOUND_PRESETS.get(key, GOLDSRC_SOUND_PRESETS["roundsound"])
        self._preset = key
        self.presetBar.select(key)
        self.cbSr.setCurrentIndex(0 if cfg["sample_rate"] >= 20000 else 1)
        self.cbBits.setCurrentIndex(0 if cfg["bits"] == 16 else 1)
        self.chkNorm.setChecked(cfg["normalize_db"] is not None)
        self.spFadeIn.setValue(int(cfg["fade_in_ms"]))
        self.spFadeOut.setValue(int(cfg["fade_out_ms"]))
        self._apply_length_limit()

    def _apply_length_limit(self) -> None:
        limit = float(GOLDSRC_SOUND_PRESETS[self._preset]["max_sec"])
        end = self.spStart.value() + limit
        self.spEnd.setValue(end if limit > 0.1 and end < self._dur - 0.005 else 0.0)
        self._refresh_waveform()

    def _pick_audio(self) -> None:
        f, _ = QFileDialog.getOpenFileName(
            self, "Выберите аудиофайл", "",
            "Аудио (*.mp3 *.wav *.m4a *.wma *.aac *.ogg *.flac *.mp4);;Все файлы (*.*)",
        )
        if f:
            self._load_audio(f)

    def _load_audio(self, path: str) -> None:
        try:
            dec = decode_audio_file(path)
            self._src_path = Path(path)
            self._samples = dec["samples"]
            self._sr = dec["sample_rate"]
            self._dur = dec["duration_sec"]
            self.edSrc.setText(str(self._src_path))
            self.edSrc.setCursorPosition(0)
            self.edSrc.setToolTip(str(self._src_path))
            self.spStart.blockSignals(True); self.spStart.setRange(0.0, max(0.5, self._dur)); self.spStart.setValue(0.0); self.spStart.blockSignals(False)
            self.spEnd.blockSignals(True); self.spEnd.setRange(0.0, max(0.5, self._dur)); self.spEnd.setValue(0.0); self.spEnd.blockSignals(False)
            extra = ""
            if self._src_path.suffix.lower() == ".wav":
                au = inspect_goldsrc_wav(self._src_path)
                extra = "  ·  уже подходит CS 1.6" if au["ok"] else f"  ·  {au['issues'][0]}"
            channels = {1: "моно", 2: "стерео"}.get(int(dec["orig_channels"]), f"каналов: {dec['orig_channels']}")
            self._show_info(f"{self._src_path.name}  ·  {f'{self._dur:.2f}'.replace('.', ',')} с  ·  {self._sr} Гц  ·  {channels}{extra}")
            self.wave.set_sound(self._samples, self._dur)
            self._apply_length_limit()
            for b in (self.btnListen, self.btnStop, self.btnSaveWav):
                b.setEnabled(True)
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка декодирования звука", friendly_error(exc))

    def _refresh_waveform(self) -> None:
        if self._samples is None:
            return
        self.wave.set_range(self.spStart.value(), self.spEnd.value())

    def _preview_play(self) -> None:
        if self._samples is None:
            return
        if platform.system() != "Windows":
            QMessageBox.information(self, "Прослушка", "Встроенная прослушка активна на Windows; сохраните .wav для проверки.")
            return
        try:
            import winsound
            tmp_w = Path(tempfile.gettempdir()) / "sparta_sound_preview.wav"
            process_audio_to_goldsrc_wav(
                self._samples, self._sr, tmp_w,
                target_sr=int(self.cbSr.currentData()), bits=int(self.cbBits.currentData()),
                trim_start_sec=self.spStart.value(), trim_end_sec=self.spEnd.value(),
                gain_db=self.spGain.value(),
                normalize_db=(GOLDSRC_SOUND_PRESETS[self._preset]["normalize_db"] if self.chkNorm.isChecked() else None),
                fade_in_ms=self.spFadeIn.value(), fade_out_ms=self.spFadeOut.value(),
            )
            winsound.PlaySound(str(tmp_w), winsound.SND_FILENAME | winsound.SND_ASYNC)
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка прослушки", friendly_error(exc))

    def _stop_play(self) -> None:
        if platform.system() == "Windows":
            try:
                import winsound
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass

    def _save_wav(self) -> None:
        if self._samples is None or self._src_path is None:
            QMessageBox.warning(self, "Звуковая студия", "Сначала выберите аудиофайл.")
            return
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить GoldSrc WAV", f"{self._src_path.stem}_cs16.wav", "CS 1.6 WAV (*.wav)")
        if not out_p:
            return
        try:
            res = process_audio_to_goldsrc_wav(
                self._samples, self._sr, out_p,
                target_sr=int(self.cbSr.currentData()), bits=int(self.cbBits.currentData()),
                trim_start_sec=self.spStart.value(), trim_end_sec=self.spEnd.value(),
                gain_db=self.spGain.value(),
                normalize_db=(GOLDSRC_SOUND_PRESETS[self._preset]["normalize_db"] if self.chkNorm.isChecked() else None),
                fade_in_ms=self.spFadeIn.value(), fade_out_ms=self.spFadeOut.value(),
            )
            QMessageBox.information(
                self, "Звук CS 1.6 готов",
                f"{res['wav_path']}\n\n"
                f"{res['sample_rate']} Гц, моно, {res['bits']} бит, {res['duration_sec']} с, {res['wav_size'] // 1024} КБ\n"
                f"{'Подходит для CS 1.6.' if res['ok'] else 'Файл тяжёлый для быстрой загрузки, проверьте вес.'}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка сохранения WAV", friendly_error(exc))

    def _batch_folder(self) -> None:
        in_d = QFileDialog.getExistingDirectory(self, "Папка с исходными MP3 / WAV треками")
        if not in_d:
            return
        out_d = QFileDialog.getExistingDirectory(self, "Куда сохранить готовые CS 1.6 WAV")
        if not out_d:
            return
        opts = {
            "sample_rate": int(self.cbSr.currentData()), "bits": int(self.cbBits.currentData()), "gain_db": self.spGain.value(),
            "fade_in_ms": self.spFadeIn.value(), "fade_out_ms": self.spFadeOut.value(),
        }
        if not self.chkNorm.isChecked():
            opts["normalize_db"] = None

        def _done(res: dict[str, Any]) -> None:
            msg = f"Конвертировано: {res['converted']} из {res['total']} файлов\nПапка: {res['out_dir']}"
            if res["errors"]:
                msg += "\n\nОшибки:\n" + "\n".join(res["errors"][:8])
            QMessageBox.information(self, "Пакетная конвертация завершена", msg)

        _run_async_dlg(self, "Пакетная конвертация папки в CS 1.6 WAV...", batch_convert_folder_to_goldsrc_wav, _done, "Ошибка пакетной конвертации", in_d, out_d, self._preset, opts)


# ===========================================================================
# 4. FEATURE 4b: SprayCreatorDialog (1-Click CS 1.6 tempdecal.wad Spray)
# ===========================================================================

class SprayCreatorDialog(StudioDialog):
    """1-Click CS 1.6 Custom Spray Builder (tempdecal.wad <= 12288px + zero-#0000FF transparency)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._src_img: Image.Image | None = None
        self.setAcceptDrops(True)
        self.setWindowTitle("SPARTA Spray Studio — Конструктор цветных спреев CS 1.6 (tempdecal.wad)")
        self.resize(840, 600)

        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner("Перетащите картинку или логотип. Программа подберёт наибольший допустимый размер (до 12288 пикселей), уберёт фон и соберёт tempdecal.wad."))

        mid = QHBoxLayout()
        self.lblPrev = QLabel("Перетащите картинку сюда или нажмите «Выбрать картинку»")
        self.lblPrev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblPrev.setMinimumSize(360, 300)
        set_qss(self.lblPrev, "background: #10151E; border: 1px solid #2D394D; border-radius: 6px; color: #9BAAC0;")
        mid.addWidget(self.lblPrev, 3)

        ctl = QVBoxLayout()
        bPick = QPushButton("📂 Выбрать картинку / логотип...")
        bPick.setProperty("accent", "sparta")
        bPick.clicked.connect(self._pick_img)
        ctl.addWidget(bPick)

        gb = QGroupBox("Настройки спрея CS 1.6")
        f = QFormLayout(gb)
        self.chkMasked = QCheckBox("Прозрачный фон ({LOGO без синей каймы #0000FF})"); self.chkMasked.setChecked(True)
        self.chkMasked.toggled.connect(self._refresh)
        f.addRow(self.chkMasked)

        self.chkAutoBg = QCheckBox("Автоматически вырезать фон картинки")
        self.chkAutoBg.toggled.connect(self._refresh)
        f.addRow(self.chkAutoBg)

        self.cbBgMode = QComboBox()
        for k, v in SPRITE_BG_MODES.items():
            self.cbBgMode.addItem(v, k)
        self.cbBgMode.currentIndexChanged.connect(self._refresh)
        f.addRow("Способ вырезки:", self.cbBgMode)

        self.cbFit = QComboBox()
        self.cbFit.addItem("Вписать целиком (без обрезки)", "contain")
        self.cbFit.addItem("Заполнить полностью (обрезка краёв)", "cover")
        self.cbFit.currentIndexChanged.connect(self._refresh)
        f.addRow("Подгонка:", self.cbFit)

        self.edSprayOverlay = QLineEdit()
        self.edSprayOverlay.setPlaceholderText("Необязательно: клантег / IP снизу...")
        self.edSprayOverlay.textChanged.connect(self._refresh)
        f.addRow("Текст поверх:", self.edSprayOverlay)

        self.chkReadOnly = QCheckBox("🔒 Поставить «Только чтение» (чтобы CS 1.6 не затёрла)")
        self.chkReadOnly.setChecked(True)
        f.addRow(self.chkReadOnly)
        ctl.addWidget(gb)

        gbBrand = QGroupBox("🛡 Создать бренд-спрей клана / сервера (без фотошопа)")
        fb = QFormLayout(gbBrand)
        self.cbBrandStyle = QComboBox()
        self.cbBrandStyle.addItem("🛡 Герб SPARTA (Золото + Красный)", "sparta_shield")
        self.cbBrandStyle.addItem("⚡ Кибер-Неон (Циан + Фиолет)", "cyber_neon")
        self.cbBrandStyle.addItem("☢ Токсик-Грин (Яркий зелёный)", "toxic_green")
        self.cbBrandStyle.addItem("🔥 Алый PRO (Красный + Чёрный)", "crimson_pro")
        self.edBrandTitle = QLineEdit("SPARTA")
        self.edBrandSub = QLineEdit("CS 1.6 PUBLIC")
        bGenBrand = QPushButton("✨ Сгенерировать бренд-спрей")
        bGenBrand.clicked.connect(self._generate_brand_spray)
        fb.addRow("Стиль:", self.cbBrandStyle)
        fb.addRow("Клан / Заголовок:", self.edBrandTitle)
        fb.addRow("Подпись / IP:", self.edBrandSub)
        fb.addRow(bGenBrand)
        ctl.addWidget(gbBrand)

        self.lblMeta = QLabel("Размер: авто-подбор под лимит CS 1.6 (≤ 12288 px)")
        self.lblMeta.setWordWrap(True)
        set_qss(self.lblMeta, "color: #5CE69A; font-weight: 600;")
        ctl.addWidget(self.lblMeta)
        ctl.addStretch(1)
        mid.addLayout(ctl, 2)
        lay.addLayout(mid, 1)

        save_r = QHBoxLayout()
        bSave = QPushButton("💾 Сохранить tempdecal.wad…")
        bSave.setProperty("accent", "ok")
        bSave.setMinimumHeight(36)
        bSave.clicked.connect(self._save_wad)
        bInstallSteam = QPushButton("Поставить в игру")
        bInstallSteam.setIcon(get_icon("import", size=16))
        bInstallSteam.setToolTip("Записать tempdecal.wad в cstrike установленной Steam CS 1.6")
        bInstallSteam.setMinimumHeight(36)
        bInstallSteam.clicked.connect(self._install_to_steam_cs16)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        save_r.addWidget(bInstallSteam)
        save_r.addStretch(1)
        save_r.addWidget(bSave)
        save_r.addWidget(bClose)
        lay.addLayout(save_r)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if urls and Path(urls[0]).is_file():
            self._load_img(urls[0])

    def _pick_img(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите картинку для спрея", "", "Images (*.png *.jpg *.jpeg *.bmp *.tga *.webp)")
        if f:
            self._load_img(f)

    def _load_img(self, path: str) -> None:
        with Image.open(path) as im:
            self._src_img = im.convert("RGBA").copy()
        self._refresh()

    def _generate_brand_spray(self) -> None:
        self._src_img = render_brand_spray_image(
            self.edBrandTitle.text(),
            self.edBrandSub.text(),
            style_key=str(self.cbBrandStyle.currentData() or "sparta_shield"),
        )
        self.chkMasked.setChecked(True)
        self.chkAutoBg.setChecked(False)
        self._refresh()

    def _composed_source_img(self) -> Image.Image:
        assert self._src_img is not None
        ov = self.edSprayOverlay.text().strip()
        return overlay_text_on_spray(self._src_img, ov) if ov else self._src_img

    def _refresh(self) -> None:
        if self._src_img is None:
            return
        tmp = Path(tempfile.gettempdir()) / "sparta_spray_prev.wad"
        res = build_tempdecal_wad(
            self._composed_source_img(), tmp,
            transparent_masked=self.chkMasked.isChecked(),
            auto_remove_bg=self.chkAutoBg.isChecked(),
            bg_mode=str(self.cbBgMode.currentData() or "auto_corner"),
            fit_mode=str(self.cbFit.currentData() or "contain"),
        )
        prev_im = Image.fromarray(res["preview_rgba"], mode="RGBA")
        comp = compose_sprite_preview_on_bg(prev_im, bg_mode="dust2", tex_format=3, canvas_w=360, canvas_h=300, zoom=2.0)
        self.lblPrev.setPixmap(_pil_to_pix(comp, 360, 300))
        self.lblMeta.setText(
            f"Законный размер CS 1.6: {res['width']}×{res['height']} px "
            f"({res['pixels']} / {res['max_pixels']} px) | Вес: {res['wad_size'] // 1024} КБ"
        )

    def _write_spray_target(self, out_p: str | Path) -> dict[str, Any]:
        ensure_writable_before_save(out_p)
        res = build_tempdecal_wad(
            self._composed_source_img(), out_p,
            transparent_masked=self.chkMasked.isChecked(),
            auto_remove_bg=self.chkAutoBg.isChecked(),
            bg_mode=str(self.cbBgMode.currentData() or "auto_corner"),
            fit_mode=str(self.cbFit.currentData() or "contain"),
        )
        if self.chkReadOnly.isChecked():
            set_file_readonly(out_p, True)
        return res

    def _save_wad(self) -> None:
        if self._src_img is None:
            QMessageBox.warning(self, "Спрей CS 1.6", "Сначала выберите картинку или сгенерируйте бренд-спрей.")
            return
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить спрей CS 1.6", "tempdecal.wad", "GoldSrc WAD3 (*.wad)")
        if not out_p:
            return
        res = self._write_spray_target(out_p)
        ro_note = "Атрибут «Только чтение» установлен автоматически." if self.chkReadOnly.isChecked() else "В свойствах файла рекомендуется включить «Только чтение»."
        QMessageBox.information(
            self, "Спрей tempdecal.wad готов",
            f"Сохранено: {res['wad_path']}\n"
            f"Размер: {res['width']}×{res['height']} px ({res['pixels']} / 12288 px)\n"
            f"{ro_note}\n\n"
            "Если в cstrike/ есть файл custom.hpk — удалите его, чтобы CS 1.6 подхватила новый спрей.",
        )

    def _install_to_steam_cs16(self) -> None:
        if self._src_img is None:
            QMessageBox.warning(self, "Спрей CS 1.6", "Сначала выберите картинку или сгенерируйте бренд-спрей.")
            return
        cs_dir = discover_tools().get("cs16_dir")
        if not cs_dir or not Path(cs_dir).is_dir():
            QMessageBox.warning(self, "Steam CS 1.6 не найден", "Папка Steam cstrike/ не обнаружена — используйте «Сохранить tempdecal.wad...».")
            return
        dst = Path(cs_dir) / "tempdecal.wad"
        res = self._write_spray_target(dst)
        QMessageBox.information(
            self, "Спрей установлен в Steam CS 1.6",
            f"Установлено: {res['wad_path']}\nРазмер: {res['width']}×{res['height']} px · Read-Only: {'Да' if self.chkReadOnly.isChecked() else 'Нет'}\n"
            "Не открывайте вкладку смены спрея в настройках CS 1.6 (и при необходимости удалите cstrike/custom.hpk).",
        )


# ===========================================================================
# 5. FEATURE 5: CrosshairStudioDialog (Crosshairs + AWP Scopes -> .spr + .txt)
# ===========================================================================

class CrosshairStudioDialog(StudioDialog):
    """Visual CS 1.6 Crosshair & Sniper Scope Designer (.spr + weapon_*.txt)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._color = QColor("#00FF55")
        self.setWindowTitle("SPARTA Crosshair & Scope Studio — Мастер прицелов и AWP-сеток CS 1.6")
        self.resize(820, 560)

        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner("Выберите стиль прицела или сетки AWP, настройте цвет и толщину. Сохраняется отцентрованный .spr и готовый weapon_*.txt."))

        icons = {"red_dot": "dot", "esports_circle": "circle_cross", "sparta_gold": "star", "awp_pro_scope": "search", "awp_neon_scope": "bolt"}
        self.presetBar = PresetBar([(k, c["name_ru"], icons.get(k, "target"), c.get("hint_ru", "")) for k, c in CROSSHAIR_PRESETS.items()])
        self.presetBar.picked.connect(self._apply_preset)
        lay.addWidget(self.presetBar)

        mid = QHBoxLayout()
        left = QVBoxLayout()
        self.cbBg = QComboBox()
        for bk, bl in [("dust2", "Фон: de_dust2"), ("dark_tunnel", "Фон: Тёмный тоннель"), ("cs_hud", "Фон: Экран CS 1.6")]:
            self.cbBg.addItem(bl, bk)
        self.cbBg.currentIndexChanged.connect(self._render)
        left.addWidget(self.cbBg)

        self.lblPrev = QLabel()
        self.lblPrev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblPrev.setMinimumSize(380, 340)
        self.lblPrev.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Ignored)
        set_qss(self.lblPrev, "background: #10151E; border: 1px solid #2D394D; border-radius: 6px;")
        left.addWidget(self.lblPrev, 1)
        mid.addLayout(left, 3)

        form_w = QGroupBox("Параметры прицела")
        f = QFormLayout(form_w)
        self.cbStyle = QComboBox()
        for sk, sl in [("cross", "Классический крест"), ("dot", "Точка Red-Dot"), ("circle_cross", "Круг + Крест"), ("awp_scope", "Снайперская сетка AWP / Scout")]:
            self.cbStyle.addItem(sl, sk)
        self.cbStyle.currentIndexChanged.connect(self._render)
        f.addRow("Форма:", self.cbStyle)

        self.spSize = QSpinBox(); self.spSize.setRange(32, 256); self.spSize.setSingleStep(32); self.spSize.setValue(64); self.spSize.setSuffix(" px")
        self.spSize.valueChanged.connect(self._render)
        f.addRow("Холст:", self.spSize)

        self.spLen = QSpinBox(); self.spLen.setRange(2, 120); self.spLen.setValue(9)
        self.spLen.valueChanged.connect(self._render)
        f.addRow("Длина лучей:", self.spLen)

        self.spThick = QSpinBox(); self.spThick.setRange(1, 8); self.spThick.setValue(2)
        self.spThick.valueChanged.connect(self._render)
        f.addRow("Толщина:", self.spThick)

        self.spGap = QSpinBox(); self.spGap.setRange(0, 40); self.spGap.setValue(4)
        self.spGap.valueChanged.connect(self._render)
        f.addRow("Зазор в центре:", self.spGap)

        self.chkDot = QCheckBox("Центральная точка"); self.chkDot.toggled.connect(self._render)
        self.chkOut = QCheckBox("Чёрная обводка (лучше видно на светлом)"); self.chkOut.setChecked(True); self.chkOut.toggled.connect(self._render)
        f.addRow(self.chkDot); f.addRow(self.chkOut)

        self.btnCol = ColorButton("#00FF55")
        self.btnCol.clicked.connect(self._pick_col)
        f.addRow("Цвет:", self.btnCol)

        self.edWpn = QLineEdit("weapon_ak47")
        f.addRow("Для оружия:", self.edWpn)

        self.edSprName = QLineEdit("sparta_crosshair")
        f.addRow("Имя .spr:", self.edSprName)

        mid.addWidget(form_w, 2)
        lay.addLayout(mid, 1)

        bot = QHBoxLayout()
        bSave = QPushButton("💾 Сохранить прицел…")
        bSave.setToolTip("Файл .spr и готовый weapon_*.txt")
        bSave.setProperty("accent", "ok")
        bSave.setMinimumHeight(38)
        bSave.clicked.connect(self._save_pack)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        bot.addStretch(1); bot.addWidget(bSave); bot.addWidget(bClose)
        lay.addLayout(bot)

        self._apply_preset(next(iter(CROSSHAIR_PRESETS)))

    def _apply_preset(self, key: str) -> None:
        cfg = CROSSHAIR_PRESETS[key]
        self.presetBar.select(key)
        for i in range(self.cbStyle.count()):
            if self.cbStyle.itemData(i) == cfg["style"]:
                self.cbStyle.setCurrentIndex(i); break
        self.spSize.setValue(int(cfg["size"]))
        self.spLen.setValue(int(cfg["length"]))
        self.spThick.setValue(int(cfg["thickness"]))
        self.spGap.setValue(int(cfg["gap"]))
        self.chkDot.setChecked(bool(cfg["dot"]))
        self.chkOut.setChecked(bool(cfg["outline"]))
        self._color = QColor(cfg["color"])
        self.btnCol.setText(cfg["color"])
        if cfg["style"] == "awp_scope":
            self.edWpn.setText("weapon_awp")
            self.edSprName.setText("sparta_awp_scope")
        self._render()

    def _pick_col(self) -> None:
        c = QColorDialog.getColor(self._color, self, "Цвет прицела")
        if c.isValid():
            self._color = c
            self.btnCol.setText(c.name().upper())
            self._render()

    def _render(self) -> None:
        im = render_crosshair_rgba(
            style=str(self.cbStyle.currentData() or "cross"),
            size=self.spSize.value(),
            length=self.spLen.value(),
            thickness=self.spThick.value(),
            gap=self.spGap.value(),
            dot=self.chkDot.isChecked(),
            outline=self.chkOut.isChecked(),
            color_hex=self._color.name(),
        )
        zoom = 1.0 if im.width >= 200 else 3.0
        cw, ch = max(380, self.lblPrev.width() - 4), max(340, self.lblPrev.height() - 4)
        comp = compose_sprite_preview_on_bg(im, bg_mode=str(self.cbBg.currentData() or "dust2"), tex_format=3, canvas_w=cw, canvas_h=ch, zoom=zoom)
        self.lblPrev.setPixmap(_pil_to_pix(comp, cw, ch))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        QTimer.singleShot(0, self._render)

    def _save_pack(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите папку для сохранения .spr и weapon_*.txt (например cstrike/sprites)")
        if not d:
            return
        res = build_crosshair_or_scope_pack(
            d, self.edSprName.text(), self.edWpn.text(),
            style=str(self.cbStyle.currentData() or "cross"),
            size=self.spSize.value(), length=self.spLen.value(), thickness=self.spThick.value(),
            gap=self.spGap.value(), dot=self.chkDot.isChecked(), outline=self.chkOut.isChecked(),
            color_hex=self._color.name(),
        )
        QMessageBox.information(
            self, "Прицел CS 1.6 готов",
            f"Создано:\n• {res['spr_path']} ({res['spr_size'] // 1024} КБ)\n• {res['txt_path']}\n\n"
            "Скопируйте оба файла в cstrike/sprites/!",
        )


# ===========================================================================
# 6. FEATURE 7: SkyboxStudioDialog (Interactive 360° CS 1.6 Skybox Generator)
# ===========================================================================

class _SkyDragPreview(QLabel):
    """Interactive drag-to-look 360° skybox viewport label."""
    viewChanged = Signal(float, float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._dragging = False
        self._last = (0.0, 0.0)
        self.yaw = 35.0
        self.pitch = 14.0
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, e) -> None:
        p = qt_event_pos(e)
        self._dragging = True
        self._last = (p.x(), p.y())
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e) -> None:
        if not self._dragging:
            return
        p = qt_event_pos(e)
        dx = p.x() - self._last[0]
        dy = p.y() - self._last[1]
        self._last = (p.x(), p.y())
        self.yaw = (self.yaw - dx * 0.45) % 360.0
        self.pitch = max(-75.0, min(75.0, self.pitch + dy * 0.35))
        self.viewChanged.emit(self.yaw, self.pitch)

    def mouseReleaseEvent(self, _e) -> None:
        self._dragging = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)


class SkyboxStudioDialog(StudioDialog):
    """CS 1.6 Skybox Studio: 6 seamless procedural skies + 360° Panorama -> 6 GoldSrc TGA faces + 3D viewer."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._faces: dict[str, Image.Image] = {}
        self._equirect: Image.Image | None = None
        self._preset_key = "sparta_sunset"
        self.setWindowTitle("SPARTA Skybox Studio — Генератор и 3D-просмотрщик Неба CS 1.6 (cstrike/gfx/env/)")
        self.resize(880, 610)

        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner("Выберите готовое небо или загрузите панораму 360° (JPG, PNG). Потяните изображение мышью, чтобы осмотреться, затем сохраните 6 граней .tga."))

        pr_r = QHBoxLayout()
        for pk, pcfg in SKYBOX_PRESETS.items():
            bp = QPushButton(pcfg["name_ru"].split("(")[0].strip())
            bp.clicked.connect(lambda _=False, k=pk: self._select_preset(k))
            pr_r.addWidget(bp)
        lay.addLayout(pr_r)

        self.lbl3d = _SkyDragPreview()
        self.lbl3d.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl3d.setMinimumSize(640, 290)
        set_qss(self.lbl3d, "background: #0D1118; border: 1px solid #2D394D; border-radius: 6px;")
        self.lbl3d.viewChanged.connect(lambda _y, _p: self._render_3d())
        lay.addWidget(self.lbl3d, 1)

        # 6 face thumbnail strip
        self._face_lbls: dict[str, QLabel] = {}
        f_row = QHBoxLayout()
        for fk in ("ft", "bk", "lf", "rt", "up", "dn"):
            box = QVBoxLayout()
            im_l = QLabel()
            im_l.setFixedSize(96, 96)
            im_l.setAlignment(Qt.AlignmentFlag.AlignCenter)
            set_qss(im_l, "border: 1px solid #30415C; background: #10151E;")
            cap = QLabel(fk.upper())
            cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            set_qss(cap, "color: #F6C453; font-size: 11px; font-weight: 600;")
            box.addWidget(im_l); box.addWidget(cap)
            self._face_lbls[fk] = im_l
            f_row.addLayout(box)
        lay.addLayout(f_row)

        ctl = QHBoxLayout()
        bPano = QPushButton("📂 360° панорама...")
        bPano.setProperty("accent", "sparta")
        bPano.clicked.connect(self._pick_panorama)
        bInsp = QPushButton("🔍 Открыть gfx/env/*.tga...")
        bInsp.clicked.connect(self._inspect_existing_skybox)
        self.edSkyName = QLineEdit("sparta_sunset")
        self.edSkyName.setMinimumWidth(125)
        self.edSkyName.setMaximumWidth(165)
        self.cbSkyRes = QComboBox()
        self.cbSkyRes.addItem("256×256 (Стандарт CS 1.6)", 256)
        self.cbSkyRes.addItem("512×512 (HD OpenGL)", 512)
        self.cbSkyRes.currentIndexChanged.connect(self._rebuild_faces)
        self.chkSkyBmp = QCheckBox("и .bmp")
        ctl.addWidget(bPano)
        ctl.addWidget(bInsp)
        ctl.addWidget(QLabel("Имя:"))
        ctl.addWidget(self.edSkyName)
        ctl.addWidget(self.cbSkyRes)
        ctl.addWidget(self.chkSkyBmp)
        lay.addLayout(ctl)

        ctl2 = QHBoxLayout()
        bSave = QPushButton("💾 Сохранить 6 файлов .tga (gfx/env/)...")
        bSave.setProperty("accent", "ok")
        bSave.setMinimumHeight(36)
        bSave.clicked.connect(self._save_skybox)
        bApplyBsp = QPushButton("🗺 Поставить на карту .bsp + .res + FastDL .bz2...")
        bApplyBsp.setProperty("accent", "sparta")
        bApplyBsp.setMinimumHeight(36)
        bApplyBsp.clicked.connect(self._apply_skybox_to_bsp)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        ctl2.addWidget(bSave, 1)
        ctl2.addWidget(bApplyBsp, 1)
        ctl2.addWidget(bClose)
        lay.addLayout(ctl2)

        self._rebuild_faces()

    def _select_preset(self, key: str) -> None:
        self._equirect = None
        self._preset_key = key
        self.edSkyName.setText(key)
        self._rebuild_faces()

    def _pick_panorama(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите 360° панораму (Equirectangular 2:1)", "", "Images (*.jpg *.jpeg *.png *.webp *.tga)")
        if not f:
            return
        with Image.open(f) as im:
            self._equirect = im.convert("RGB").copy()
        self.edSkyName.setText(Path(f).stem[:16].lower())
        self._rebuild_faces()

    def _rebuild_faces(self) -> None:
        sz = int(self.cbSkyRes.currentData() or 256)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._faces = generate_skybox_faces(self._preset_key, face_size=sz, equirect_img=self._equirect)
        finally:
            QApplication.restoreOverrideCursor()
        for fk, lbl in self._face_lbls.items():
            lbl.setPixmap(_pil_to_pix(self._faces[fk], 94, 94))
        self._render_3d()

    def _render_3d(self) -> None:
        if not self._faces:
            return
        im = render_skybox_3d_preview(self._faces, yaw_deg=self.lbl3d.yaw, pitch_deg=self.lbl3d.pitch, width=640, height=280)
        self.lbl3d.setPixmap(_pil_to_pix(im, max(540, self.lbl3d.width() - 6), max(260, self.lbl3d.height() - 6)))

    def _inspect_existing_skybox(self) -> None:
        start_d = str(Path(discover_tools().get("cs16_dir") or "") / "gfx" / "env")
        f, _ = QFileDialog.getOpenFileName(self, "Выберите любую грань скайбокса (*ft.tga / *bk.tga)", start_d, "TGA Skybox (*.tga)")
        if not f:
            return
        rep = inspect_skybox_dir(f)
        if rep["faces"]:
            self._faces = rep["faces"]
            self.edSkyName.setText(rep["sky_name"])
            for fk, lbl in self._face_lbls.items():
                if fk in self._faces:
                    lbl.setPixmap(_pil_to_pix(self._faces[fk], 94, 94))
            self._render_3d()
        msg = f"Небо: {rep['sky_name']} · Найдено граней: {rep['found_count']}/6\n"
        if rep["missing"]:
            msg += f"Отсутствуют: {', '.join(rep['missing'])}\n"
        if rep["warnings"]:
            msg += "Предупреждения:\n- " + "\n- ".join(rep["warnings"])
        elif not rep["missing"]:
            msg += "Все 6 граней TGA валидны для CS 1.6 (uncompressed 24/32-bit)."
        QMessageBox.information(self, "Проверка скайбокса CS 1.6", msg)

    def _save_skybox(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Папка для сохранения 6 граней неба (cstrike/gfx/env/)")
        if not d:
            return
        clean_sky = "".join(c for c in self.edSkyName.text().lower().strip() if c.isalnum() or c in "_-")[:20] or "sparta_sky"
        for fk, im in self._faces.items():
            write_goldsrc_tga_24(im, Path(d) / f"{clean_sky}{fk}.tga")
            if self.chkSkyBmp.isChecked():
                q = im.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
                q.save(Path(d) / f"{clean_sky}{fk}.bmp", format="BMP")
        QMessageBox.information(
            self, "Небо CS 1.6 готово",
            f"Сохранено 6 бесшовных 24-bit TGA-файлов{' (+ 6 BMP)' if self.chkSkyBmp.isChecked() else ''} в:\n{d}\n\n"
            f"Чтобы включить на сервере CS 1.6:\n  sv_skyname {clean_sky}",
        )

    def _apply_skybox_to_bsp(self) -> None:
        if len(self._faces) < 6:
            return
        bsp_in, _ = QFileDialog.getOpenFileName(self, "Выберите карту .bsp для установки этого неба", discover_tools().get("cs16_maps") or "", "GoldSrc BSP (*.bsp)")
        if not bsp_in:
            return
        clean_sky = "".join(c for c in self.edSkyName.text().lower().strip() if c.isalnum() or c in "_-")[:20] or "sparta_sky"
        default_out = str(Path(bsp_in).with_name(f"{Path(bsp_in).stem}_{clean_sky}.bsp"))
        bsp_out, _ = QFileDialog.getSaveFileName(self, "Сохранить карту .bsp с новым небом", default_out, "GoldSrc BSP (*.bsp)")
        if not bsp_out:
            return
        tmp_env = Path(tempfile.gettempdir()) / "sparta_sky_apply"
        tmp_env.mkdir(parents=True, exist_ok=True)
        for fk, im in self._faces.items():
            write_goldsrc_tga_24(im, tmp_env / f"{clean_sky}{fk}.tga")
        res = apply_skybox_to_bsp_and_fastdl(bsp_in, bsp_out, clean_sky, tmp_env, also_update_res=True, also_build_fastdl_bz2=True)
        QMessageBox.information(
            self, "Небо установлено на карту",
            f"Карта: {res['bsp_path']}\n"
            f"Небо (worldspawn skyname): {res['old_skyname'] or '(по умолч.)'} → {res['new_skyname']}\n"
            f"Скопировано в gfx/env/: {res['tgas_installed']} TGA · Обновлён .res · FastDL .bz2: {res['bz2_files_created']} файлов.",
        )


# ===========================================================================
# 7. FEATURE 10: ServerAuditorDialog (Full cstrike/ Audit + 1-Click Auto-Heal)
# ===========================================================================

class ServerAuditorDialog(StudioDialog):
    """Complete cstrike/ Server Health Auditor & 1-Click Auto-Healer (Models + Sprites + WAV + FastDL)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._last_report: dict[str, Any] | None = None
        self.setWindowTitle("SPARTA Server Auditor PRO — Ревизор папки cstrike/ и авто-лечение сервера")
        self.resize(980, 640)

        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner("Укажите папку cstrike/ сервера. Проверка найдёт причины вылетов и тишины, битые *T.mdl и превышение 512 precache. Большую часть можно исправить автоматически."))

        top = QHBoxLayout()
        self.edDir = QLineEdit()
        self.edDir.setPlaceholderText("Путь к папке cstrike/ сервера CS 1.6...")
        bPick = QPushButton("📂 Выбрать папку cstrike/...")
        bPick.clicked.connect(self._pick_dir)
        bScan = QPushButton("🔍 Проверить сервер")
        bScan.setProperty("accent", "sparta")
        bScan.clicked.connect(self._run_scan)
        top.addWidget(self.edDir, 1); top.addWidget(bPick); top.addWidget(bScan)
        lay.addLayout(top)

        self.lblSummary = QLabel("Ожидание проверки...")
        self.lblSummary.setWordWrap(True)
        set_qss(self.lblSummary, "font-size: 13px; font-weight: 700; color: #F6C453; padding: 4px 0;")
        lay.addWidget(self.lblSummary)

        self.tbl = QTableWidget(0, 4)
        self.tbl.setProperty("emptyText", "Выберите папку cstrike/ и нажмите «Проверить сервер»")
        self.tbl.setHorizontalHeaderLabels(["Статус", "Файл", "Проблема", "Авто-починка"])
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.tbl, 1)

        bot = QHBoxLayout()
        bFix = QPushButton("⚡ Починить найденное автоматически (с резервной копией .bak)")
        bFix.setProperty("accent", "ok")
        bFix.setMinimumHeight(38)
        bFix.clicked.connect(self._run_autofix)
        bFastdl = QPushButton("📋 Экспорт списка FastDL (.txt)")
        bFastdl.clicked.connect(self._export_fastdl)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        bot.addWidget(bFix, 1); bot.addWidget(bFastdl); bot.addWidget(bClose)
        lay.addLayout(bot)

    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите папку cstrike/ сервера CS 1.6")
        if d:
            self.edDir.setText(d)
            self._run_scan()

    def _run_scan(self) -> None:
        d = self.edDir.text().strip()
        if not d or not Path(d).is_dir():
            QMessageBox.warning(self, "Ревизор сервера", "Сначала выберите существующую папку cstrike/!")
            return

        def _done(rep: dict[str, Any]) -> None:
            self._last_report = rep
            sc = rep["health_score"]
            col = "#5CE69A" if sc >= 85 else ("#FFB84D" if sc >= 55 else "#FF6B6B")
            set_qss(self.lblSummary, f"font-size: 13px; font-weight: 700; color: {col}; padding: 4px 0;")
            self.lblSummary.setText(
                f"Здоровье сервера: {sc}/100  |  Моделей: {rep['models_scanned']} · Спрайтов: {rep['sprites_scanned']} · Звуков: {rep['wavs_scanned']}  |  "
                f"Precache: ~{rep['precache_estimate']}/512  |  FastDL: {rep['total_mb']} МБ  |  "
                f"Ошибок: {rep['errors']} · Предупреждений: {rep['warnings']} · Авто-чинится: {rep['fixable_count']}"
            )
            self.tbl.setRowCount(0)
            for it in rep["findings"]:
                r = self.tbl.rowCount()
                self.tbl.insertRow(r)
                sev = "🔴 Ошибка" if it["severity"] == "error" else "🟡 Внимание"
                self.tbl.setItem(r, 0, QTableWidgetItem(sev))
                self.tbl.setItem(r, 1, QTableWidgetItem(it["rel"]))
                self.tbl.setItem(r, 2, QTableWidgetItem(it["message"]))
                self.tbl.setItem(r, 3, QTableWidgetItem("✅ Да" if it["fixable"] else "Вручную"))

        _run_async_dlg(self, "Глубокий аудит cstrike/ (models, sprites, sound)...", audit_cs16_server_dir, _done, "Ошибка аудита сервера", d)

    def _run_autofix(self) -> None:
        if not self._last_report or self._last_report["fixable_count"] == 0:
            QMessageBox.information(self, "Авто-починка", "Нет проблем, требующих автоматического лечения (либо сначала нажмите «Проверить сервер!»).")
            return
        findings = self._last_report["findings"]

        def _done(res: dict[str, Any]) -> None:
            lines = [f"Автоматически исправлено: {res['fixed_count']} | Ошибок: {res['failed_count']}", ""]
            lines.extend(res["fixed"][:20])
            if res["failed"]:
                lines.append("\nНе удалось:")
                lines.extend(res["failed"][:10])
            QMessageBox.information(self, "Авто-лечение завершено", "\n".join(lines))
            self._run_scan()

        _run_async_dlg(self, "Автоматическое лечение WAV / *T.mdl / тяжёлых SPR...", autofix_cs16_server_issues, _done, "Ошибка авто-починки", findings, True)

    def _export_fastdl(self) -> None:
        if not self._last_report:
            return
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить список файлов FastDL", "fastdl_files.txt", "Text (*.txt)")
        if not out_p:
            return
        Path(out_p).write_text("\n".join(self._last_report["fastdl_list"]) + "\n", encoding="utf-8")
        QMessageBox.information(self, "Экспорт FastDL", f"Сохранено {len(self._last_report['fastdl_list'])} путей в:\n{out_p}")


# ===========================================================================
# 8. FEATURE 8: SpriteAmxxDialog (1-Click AMXX 1.10 + ReAPI Plugin for Sprites)
# ===========================================================================

class SpriteAmxxDialog(StudioDialog):
    """Generate & compile a warning-free AMXX 1.10 + ReAPI .sma plugin directly from Sprite Studio."""

    def __init__(self, sprite_name: str = "sparta_vip.spr", num_frames: int = 1, parent=None) -> None:
        super().__init__(parent)
        self.sprite_name = sprite_name
        self.num_frames = num_frames
        self._last_gen: dict[str, Any] = {}
        self.setWindowTitle(f"Генератор плагина AMXX 1.10 + ReAPI — {sprite_name}")
        self.resize(780, 580)

        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner("Выберите назначение спрайта. Программа напишет плагин AMXX 1.10 с ReAPI под ваш файл и проверит его сборку."))

        f = QFormLayout()
        self.cbTpl = QComboBox()
        for k, lbl in SPRITE_AMXX_TEMPLATES:
            self.cbTpl.addItem(lbl, k)
        self.cbTpl.currentIndexChanged.connect(self._regen)
        f.addRow("Тип плагина:", self.cbTpl)

        self.edSpr = QLineEdit(sprite_name)
        self.edSpr.textChanged.connect(self._regen)
        f.addRow("Имя файла .spr:", self.edSpr)

        r2 = QHBoxLayout()
        self.cbFlag = QComboBox()
        for fk, fl in [("ADMIN_LEVEL_H", "VIP флаг 't'"), ("0", "Всем игрокам"), ("ADMIN_BAN", "Админам 'd'")]:
            self.cbFlag.addItem(fl, fk)
        self.cbFlag.currentIndexChanged.connect(self._regen)
        self.spScale = QDoubleSpinBox(); self.spScale.setRange(0.1, 3.0); self.spScale.setSingleStep(0.05); self.spScale.setValue(0.35)
        self.spScale.valueChanged.connect(self._regen)
        r2.addWidget(QLabel("Доступ:")); r2.addWidget(self.cbFlag); r2.addWidget(QLabel("Масштаб:")); r2.addWidget(self.spScale)
        f.addRow("Параметры:", r2)
        lay.addLayout(f)

        self.txtCode = QPlainTextEdit()
        set_qss(self.txtCode, "font-family: Consolas, monospace; font-size: 11px;")
        lay.addWidget(self.txtCode, 1)

        bot = QHBoxLayout()
        bSave = QPushButton("💾 Сохранить .sma...")
        bSave.clicked.connect(self._save_sma)
        bComp = QPushButton("⚙ Скомпилировать .amxx…")
        bComp.setProperty("accent", "ok")
        bComp.clicked.connect(self._compile_sma)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        bot.addWidget(bSave); bot.addStretch(1); bot.addWidget(bComp); bot.addWidget(bClose)
        lay.addLayout(bot)

        self._regen()

    def _regen(self) -> None:
        self._last_gen = generate_sprite_amxx_sma(
            self.edSpr.text().strip() or "sparta_spr.spr",
            template_key=str(self.cbTpl.currentData() or "vip_head_icon"),
            num_frames=self.num_frames,
            access_flag=str(self.cbFlag.currentData() or "ADMIN_LEVEL_H"),
            scale=float(self.spScale.value()),
        )
        self.txtCode.setPlainText(self._last_gen["code"])

    def _save_sma(self) -> None:
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить исходник .sma", self._last_gen.get("filename", "sparta_spr.sma"), "AMXX Pawn (*.sma)")
        if not out_p:
            return
        Path(out_p).write_text(self.txtCode.toPlainText(), encoding="utf-8")
        QMessageBox.information(self, "Сохранено", f"Исходник плагина сохранён:\n{out_p}")

    def _compile_sma(self) -> None:
        if not find_local_amxxpc():
            QMessageBox.warning(self, "Компилятор AMXX", "Локальный amxxpc.exe не найден — сохраните .sma и скомпилируйте на сервере.")
            return
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить скомпилированный .amxx", Path(self._last_gen.get("filename", "sparta_spr.sma")).stem + ".amxx", "AMXX Plugin (*.amxx)")
        if not out_p:
            return
        sma_p = Path(out_p).with_suffix(".sma")
        sma_p.write_text(self.txtCode.toPlainText(), encoding="utf-8")

        def _done(res: dict[str, Any]) -> None:
            if res["ok"]:
                QMessageBox.information(
                    self, "Плагин скомпилирован",
                    f"Успешно (0 ошибок, предупреждений: {res['warnings']}).\n\n• {sma_p}\n• {res['amxx_path']}",
                )
            else:
                QMessageBox.warning(self, "Ошибки компиляции", res["output"][:1200])

        _run_async_dlg(self, "Компиляция плагина через amxxpc.exe...", compile_amxx_sma, _done, "Ошибка компиляции", sma_p, out_p)


# ===========================================================================
# 9. v3.1.0: AddExternalMeshLayerDialog (Attach External 3D Mesh + Material Layer)
# ===========================================================================

class AddExternalMeshLayerDialog(StudioDialog):
    """Beginner-friendly dialog to attach an external 3D mesh (.mdl/.obj/.glb/.stl) as an independent material layer."""

    def __init__(self, target_mdl: MdlModel, parent=None) -> None:
        super().__init__(parent)
        self.target_mdl = target_mdl
        self.result_layer: OverlayLayerSpec | None = None
        self.setWindowTitle("Добавить внешний 3D-меш поверх модели (со своей текстурой и свечением)")
        self.resize(620, 440)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(_step_banner("Добавляет к модели отдельный 3D-меш (.mdl, .obj, .glb, .stl) со своей текстурой и материалом. Исходные меши и текстуры не меняются."))

        fm = QFormLayout()
        fm.setSpacing(6)

        self.edName = QLineEdit("Внешний 3D-слой")
        fm.addRow("Название слоя:", self.edName)

        r_mesh = QHBoxLayout()
        self.edMesh = QLineEdit()
        self.edMesh.setPlaceholderText("Выберите 3D-файл (.mdl / .obj / .glb / .stl / .dae)...")
        bPickM = QPushButton("📂 Выбрать 3D-меш...")
        bPickM.setProperty("accent", "sparta")
        bPickM.clicked.connect(self._pick_mesh)
        r_mesh.addWidget(self.edMesh, 1); r_mesh.addWidget(bPickM)
        fm.addRow("3D-файл меша:", r_mesh)

        r_tex = QHBoxLayout()
        self.edTex = QLineEdit()
        self.edTex.setPlaceholderText("(Опционально) Своя текстура PNG/BMP/TGA — иначе возьмётся из модели")
        bPickT = QPushButton("🖼 Своя текстура...")
        bPickT.clicked.connect(self._pick_tex)
        r_tex.addWidget(self.edTex, 1); r_tex.addWidget(bPickT)
        fm.addRow("Текстура слоя:", r_tex)

        self.cbMat = QComboBox()
        for mk, mcfg in OVERLAY_MATERIAL_PRESETS.items():
            self.cbMat.addItem(mcfg["name_ru"], mk)
        fm.addRow("Материал GoldSrc:", self.cbMat)

        self.cbBone = QComboBox()
        for b in target_mdl.bones:
            self.cbBone.addItem(f"[{b.index}] {b.name}", b.name)
        fm.addRow("Привязать к кости:", self.cbBone)

        pos_r = QHBoxLayout()
        self.spPos = []
        for ax in ("X", "Y", "Z"):
            sp = QDoubleSpinBox(); sp.setRange(-200.0, 200.0); sp.setSingleStep(0.5); sp.setDecimals(2); sp.setPrefix(f"{ax}: ")
            self.spPos.append(sp); pos_r.addWidget(sp)
        fm.addRow("Сдвиг X/Y/Z:", pos_r)

        rot_r = QHBoxLayout()
        self.spRot = []
        for ax in ("RX", "RY", "RZ"):
            sp = QDoubleSpinBox(); sp.setRange(-180.0, 180.0); sp.setSingleStep(5.0); sp.setDecimals(1); sp.setPrefix(f"{ax}: "); sp.setSuffix("°")
            self.spRot.append(sp); rot_r.addWidget(sp)
        fm.addRow("Поворот °:", rot_r)

        self.spScale = QDoubleSpinBox(); self.spScale.setRange(0.05, 10.0); self.spScale.setSingleStep(0.05); self.spScale.setValue(1.0)
        fm.addRow("Масштаб:", self.spScale)
        lay.addLayout(fm)

        lay.addStretch(1)
        bot = QHBoxLayout()
        bOk = QPushButton("➕ Добавить 3D-слой в список")
        bOk.setProperty("accent", "ok")
        bOk.setMinimumHeight(36)
        bOk.clicked.connect(self._confirm)
        bCancel = QPushButton("Отмена")
        bCancel.setMinimumHeight(36)
        bCancel.clicked.connect(self.reject)
        bot.addWidget(bOk, 1); bot.addWidget(bCancel)
        lay.addLayout(bot)

    def _pick_mesh(self) -> None:
        f, _ = QFileDialog.getOpenFileName(
            self, "Выберите 3D-меш (.mdl / .obj / .glb / .stl / .dae / .ply)", "",
            "3D-модели (*.mdl *.MDL *.obj *.glb *.gltf *.stl *.dae *.ply);;Все файлы (*.*)",
        )
        if f:
            self.edMesh.setText(f)
            if self.edName.text().strip() == "Внешний 3D-слой":
                self.edName.setText(f"3D: {Path(f).stem}")

    def _pick_tex(self) -> None:
        f, _ = QFileDialog.getOpenFileName(
            self, "Выберите текстуру для нового меша", "",
            "Изображения (*.png *.bmp *.tga *.jpg *.jpeg *.webp);;Все файлы (*.*)",
        )
        if f:
            self.edTex.setText(f)

    def _confirm(self) -> None:
        mp = self.edMesh.text().strip()
        if not mp or not Path(mp).is_file():
            QMessageBox.warning(self, "Нет 3D-файла", "Сначала выберите существующий файл 3D-меша (.mdl / .obj / .glb / .stl).")
            return
        tp = self.edTex.text().strip() or None
        if tp and not Path(tp).is_file():
            tp = None
        mat_key = str(self.cbMat.currentData() or "fullbright_masked")
        self.result_layer = OverlayLayerSpec(
            name=self.edName.text().strip() or Path(mp).stem,
            material_key=mat_key,
            offset_units=0.0,
            visible=True,
            external_mesh_path=mp,
            external_tex_path=tp,
            external_bone_name=str(self.cbBone.currentData() or ""),
            external_transform=(
                float(self.spPos[0].value()), float(self.spPos[1].value()), float(self.spPos[2].value()),
                float(self.spRot[0].value()), float(self.spRot[1].value()), float(self.spRot[2].value()),
                float(self.spScale.value()),
            ),
        )
        self.accept()


# ===========================================================================
# 10. v3.3.0: Visual Interactive PNG Fitter onto Model Texture + UV + Live 3D
# ===========================================================================

class OverlayPngCanvas(QWidget):
    """Interactive 2D Texture + UV Canvas for dragging, scaling, and rotating a PNG stamp onto a GoldSrc layer."""

    stampMoved = Signal(float, float)       # normalized center (cx, cy)
    stampResized = Signal(float, float)     # normalized (scale_x, scale_y)
    wheelScaled = Signal(float)             # delta factor (e.g. +0.05 / -0.05)
    wheelRotated = Signal(float)            # delta degrees (e.g. +5.0 / -5.0)
    fileDropped = Signal(str)               # local image file path

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setMinimumSize(420, 420)

        self._base_pix: QPixmap | None = None
        self._uv_pix: QPixmap | None = None
        self._overlay_pix: QPixmap | None = None
        self._tex_w: int = 256
        self._tex_h: int = 256
        self._show_uv: bool = True

        # Active stamp bounding info (normalized 0..1 relative to texture rect)
        self._has_stamp: bool = False
        self._cx: float = 0.5
        self._cy: float = 0.5
        self._box_w_norm: float = 0.45
        self._box_h_norm: float = 0.45
        self._rot_deg: float = 0.0
        self._stamp_aspect: float = 1.0  # stamp_h / stamp_w

        # Mouse drag state
        self._drag_mode: str = ""  # "" | "move" | "corner"
        self._drag_start_pos: tuple[float, float] = (0.0, 0.0)
        self._drag_orig_c: tuple[float, float] = (0.5, 0.5)
        self._drag_orig_s: tuple[float, float] = (0.45, 0.45)

    def set_textures(
        self,
        base_rgba: np.ndarray,
        uv_im: Image.Image | None,
        overlay_rgba: np.ndarray | None,
        show_uv: bool = True,
    ) -> None:
        h, w = base_rgba.shape[:2]
        self._tex_w, self._tex_h = max(8, w), max(8, h)
        arr_b = np.ascontiguousarray(base_rgba, dtype=np.uint8)
        self._base_pix = QPixmap.fromImage(QImage(arr_b.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy())
        if uv_im is not None:
            ua = np.ascontiguousarray(np.asarray(uv_im.convert("RGBA"), dtype=np.uint8))
            uh, uw = ua.shape[:2]
            self._uv_pix = QPixmap.fromImage(QImage(ua.data, uw, uh, uw * 4, QImage.Format.Format_RGBA8888).copy())
        else:
            self._uv_pix = None
        self.set_overlay_rgba(overlay_rgba)
        self._show_uv = bool(show_uv)
        self.update()

    def set_overlay_rgba(self, overlay_rgba: np.ndarray | None) -> None:
        if overlay_rgba is not None and overlay_rgba.ndim == 3 and overlay_rgba.shape[2] == 4:
            oh, ow = overlay_rgba.shape[:2]
            arr_o = np.ascontiguousarray(overlay_rgba, dtype=np.uint8)
            self._overlay_pix = QPixmap.fromImage(QImage(arr_o.data, ow, oh, ow * 4, QImage.Format.Format_RGBA8888).copy())
        else:
            self._overlay_pix = None
        self.update()

    def set_show_uv(self, on: bool) -> None:
        self._show_uv = bool(on)
        self.update()

    def set_stamp_box(self, has_stamp: bool, cx: float, cy: float, bw_norm: float, bh_norm: float, rot_deg: float, stamp_aspect: float = 1.0) -> None:
        self._has_stamp = bool(has_stamp)
        self._cx = float(cx)
        self._cy = float(cy)
        self._box_w_norm = max(0.03, float(bw_norm))
        self._box_h_norm = max(0.03, float(bh_norm))
        self._rot_deg = float(rot_deg)
        self._stamp_aspect = max(0.05, float(stamp_aspect))
        self.update()

    def _tex_rect(self) -> QtCore.QRectF:
        pad = 14.0
        aw = max(40.0, float(self.width()) - pad * 2.0)
        ah = max(40.0, float(self.height()) - pad * 2.0)
        asp = float(self._tex_w) / float(max(1, self._tex_h))
        if aw / ah > asp:
            rh = ah
            rw = rh * asp
        else:
            rw = aw
            rh = rw / max(0.05, asp)
        rx = (self.width() - rw) * 0.5
        ry = (self.height() - rh) * 0.5
        return QtCore.QRectF(rx, ry, rw, rh)

    def _corner_points(self, tr: QtCore.QRectF) -> list[QtCore.QPointF]:
        cx = tr.left() + self._cx * tr.width()
        cy = tr.top() + self._cy * tr.height()
        hw = self._box_w_norm * tr.width() * 0.5
        hh = self._box_h_norm * tr.height() * 0.5
        rad = math.radians(self._rot_deg)
        ca, sa = math.cos(rad), math.sin(rad)
        out: list[QtCore.QPointF] = []
        for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)):
            rx = cx + dx * ca - dy * sa
            ry = cy + dx * sa + dy * ca
            out.append(QtCore.QPointF(rx, ry))
        return out

    def paintEvent(self, _ev) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, True)

        # Obsidian canvas background
        p.fillRect(self.rect(), QColor("#0B0F17"))
        tr = self._tex_rect()

        # Subtle checkerboard behind texture
        tile = 12
        p.save()
        p.setClipRect(tr)
        p.fillRect(tr, QColor("#141A24"))
        chk = QColor("#1B2330")
        y0 = int(tr.top())
        x0 = int(tr.left())
        for yy in range(y0, int(tr.bottom()) + tile, tile):
            row_i = (yy - y0) // tile
            for xx in range(x0, int(tr.right()) + tile, tile):
                if (((xx - x0) // tile) + row_i) % 2 == 0:
                    p.fillRect(QtCore.QRectF(xx, yy, tile, tile), chk)

        if self._base_pix is not None:
            p.drawPixmap(tr.toRect(), self._base_pix)
        if self._show_uv and self._uv_pix is not None:
            p.drawPixmap(tr.toRect(), self._uv_pix)
        if self._overlay_pix is not None:
            p.drawPixmap(tr.toRect(), self._overlay_pix)
        p.restore()

        # Crisp texture border
        p.setPen(QtGui.QPen(QColor("#2D3B55"), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(tr)

        # Selection box + 4 draggable golden corner handles
        if self._has_stamp:
            pts = self._corner_points(tr)
            poly = QtGui.QPolygonF(pts)
            pen_box = QtGui.QPen(QColor("#F5C654"), 1.6, Qt.PenStyle.DashLine)
            p.setPen(pen_box)
            p.drawPolygon(poly)
            # Center crosshair
            cx = tr.left() + self._cx * tr.width()
            cy = tr.top() + self._cy * tr.height()
            p.setPen(QtGui.QPen(QColor("#39D2F7"), 1.4))
            p.drawLine(QtCore.QPointF(cx - 6, cy), QtCore.QPointF(cx + 6, cy))
            p.drawLine(QtCore.QPointF(cx, cy - 6), QtCore.QPointF(cx, cy + 6))
            # 4 glowing corner handles
            p.setPen(QtGui.QPen(QColor("#0B0F17"), 1.4))
            p.setBrush(QColor("#F6C85A"))
            for pt in pts:
                p.drawRoundedRect(QtCore.QRectF(pt.x() - 5.0, pt.y() - 5.0, 10.0, 10.0), 2.0, 2.0)
        else:
            # Helpful empty-canvas prompt pill
            pill = QtCore.QRectF(tr.center().x() - 165, tr.center().y() - 28, 330, 56)
            p.setPen(QtGui.QPen(QColor("#324564"), 1.2, Qt.PenStyle.DashLine))
            p.setBrush(QColor(13, 18, 28, 210))
            p.drawRoundedRect(pill, 10.0, 10.0)
            p.setPen(QColor("#E2ECF8"))
            f = p.font()
            f.setPointSize(9)
            f.setBold(True)
            p.setFont(f)
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, "Перетащите картинку PNG / JPG сюда\nили нажмите «Выбрать картинку...» справа")

        p.end()

    def dragEnterEvent(self, ev) -> None:
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev) -> None:
        urls = ev.mimeData().urls()
        if urls:
            p = urls[0].toLocalFile()
            if p and Path(p).is_file():
                self.fileDropped.emit(p)

    def mousePressEvent(self, ev) -> None:
        if not self._has_stamp or ev.button() != Qt.MouseButton.LeftButton:
            return
        pt = qt_event_pos(ev)
        mx, my = float(pt.x()), float(pt.y())
        tr = self._tex_rect()
        for cp in self._corner_points(tr):
            if math.hypot(mx - cp.x(), my - cp.y()) <= 11.0:
                self._drag_mode = "corner"
                self._drag_start_pos = (mx, my)
                self._drag_orig_c = (self._cx, self._cy)
                self._drag_orig_s = (self._box_w_norm, self._box_h_norm)
                self.setCursor(Qt.CursorShape.SizeFDiagCursor)
                return
        if tr.contains(QtCore.QPointF(mx, my)):
            self._drag_mode = "move"
            self._drag_start_pos = (mx, my)
            self._drag_orig_c = (self._cx, self._cy)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, ev) -> None:
        if not self._has_stamp:
            return
        pt = qt_event_pos(ev)
        mx, my = float(pt.x()), float(pt.y())
        tr = self._tex_rect()
        if not self._drag_mode:
            for cp in self._corner_points(tr):
                if math.hypot(mx - cp.x(), my - cp.y()) <= 11.0:
                    self.setCursor(Qt.CursorShape.SizeFDiagCursor)
                    return
            self.setCursor(Qt.CursorShape.OpenHandCursor if tr.contains(QtCore.QPointF(mx, my)) else Qt.CursorShape.ArrowCursor)
            return

        if self._drag_mode == "move":
            dx = (mx - self._drag_start_pos[0]) / max(1.0, tr.width())
            dy = (my - self._drag_start_pos[1]) / max(1.0, tr.height())
            ncx = max(-0.2, min(1.2, self._drag_orig_c[0] + dx))
            ncy = max(-0.2, min(1.2, self._drag_orig_c[1] + dy))
            self.stampMoved.emit(ncx, ncy)
        elif self._drag_mode == "corner":
            cx = tr.left() + self._cx * tr.width()
            cy = tr.top() + self._cy * tr.height()
            d_cur_x = abs(mx - cx) * 2.0 / max(1.0, tr.width())
            d_cur_y = abs(my - cy) * 2.0 / max(1.0, tr.height())
            nsx = max(0.05, min(2.5, d_cur_x))
            nsy = max(0.05, min(2.5, d_cur_y))
            self.stampResized.emit(nsx, nsy)

    def mouseReleaseEvent(self, _ev) -> None:
        self._drag_mode = ""
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def wheelEvent(self, ev) -> None:
        if not self._has_stamp:
            return
        delta = ev.angleDelta().y()
        if delta == 0:
            return
        step = 1.0 if delta > 0 else -1.0
        if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.wheelRotated.emit(step * 5.0)
        else:
            self.wheelScaled.emit(step * 0.05)


class OverlayPngFitDialog(StudioDialog):
    """
    Visual 2D + Live 3D PNG Fitter for Overlay Layers (Грим / Свечение плазмы / Неон / Тату):
    Load any PNG/JPG/WEBP, cut out black/white/corner background in 1 click, drag/scale/stretch/rotate
    right over the model's texture + UV wireframe while watching live 3D updates in the main viewport!
    """

    livePreviewUpdated = Signal(int, object)  # (tex_idx, rgba_ndarray)

    def __init__(
        self,
        mdl: MdlModel,
        layer: OverlayLayerSpec,
        tex_idx: int = 0,
        skin_family: int = 0,
        highlight_uv: tuple[float, float] | None = None,
        initial_image_path: str | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.mdl = mdl
        self.layer = layer
        self.skin_family = int(skin_family)
        self.highlight_uv = highlight_uv
        self.tex_idx = max(0, min(len(mdl.textures) - 1, int(tex_idx)))

        # Snapshot original layer canvases so Cancel reverts cleanly
        self._orig_canvases: dict[int, np.ndarray] = {k: v.copy() for k, v in layer.canvases.items()}
        self._working_canvases: dict[int, np.ndarray] = {k: v.copy() for k, v in layer.canvases.items()}

        self._raw_stamp_im: Image.Image | None = None
        self._raw_stamp_path: str = ""
        self._prepared_stamp_im: Image.Image | None = None
        self._tint_hex: str | None = None
        self._cx: float = float(highlight_uv[0] % 1.0) if highlight_uv else 0.5
        self._cy: float = float(highlight_uv[1] % 1.0) if highlight_uv else 0.5
        self._flip_h: bool = False
        self._flip_v: bool = False
        self._current_composed: np.ndarray | None = None
        self._uv_cache: dict[int, Image.Image] = {}

        self._sync_timer = QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.timeout.connect(self._emit_live_3d)

        self.setWindowTitle(f"Подогнать картинку PNG на слой «{layer.name}» — {mdl.path.name}")
        self.resize(1120, 690)

        root_lay = QVBoxLayout(self)
        root_lay.setContentsMargins(12, 10, 12, 10)
        root_lay.setSpacing(8)

        root_lay.addWidget(_step_banner("Выберите картинку или перетащите её на текстуру, подвиньте мышью и при необходимости уберите фон. Результат сразу виден в главном окне."))

        body = QHBoxLayout()
        body.setSpacing(12)

        # ---- LEFT COLUMN: Texture Picker + Interactive 2D Canvas ----
        left_col = QVBoxLayout()
        left_col.setSpacing(6)

        tex_bar = QHBoxLayout()
        tex_bar.setSpacing(6)
        self.cbTex = QComboBox()
        for t in mdl.textures:
            arr_t = t.to_rgba_array()
            qim = QImage(np.ascontiguousarray(arr_t).data, t.width, t.height, t.width * 4, QImage.Format.Format_RGBA8888).copy()
            ic = QIcon(QPixmap.fromImage(qim).scaled(24, 24, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self.cbTex.addItem(ic, f"[{t.index}] {t.name} ({t.width}×{t.height})", t.index)
        self.cbTex.setCurrentIndex(self.tex_idx)
        self.cbTex.currentIndexChanged.connect(self._on_tex_changed)

        self.chkShowUv = QCheckBox("UV-сетка")
        self.chkShowUv.setChecked(True)
        self.chkShowUv.toggled.connect(lambda on: self.canvas.set_show_uv(on))

        bExpBaseUv = QPushButton(" База+UV в PNG")
        bExpBaseUv.setIcon(get_icon("export_png", "#DCE6F5", 14, "#F0BA49"))
        bExpBaseUv.setToolTip("Сохранить базовую текстуру с UV-сеткой в PNG для Photoshop / Paint.NET")
        bExpBaseUv.clicked.connect(self._export_base_uv_png)

        tex_bar.addWidget(QLabel("Текстура:"))
        tex_bar.addWidget(self.cbTex, 1)
        tex_bar.addWidget(self.chkShowUv)
        tex_bar.addWidget(bExpBaseUv)
        left_col.addLayout(tex_bar)

        self.canvas = OverlayPngCanvas()
        self.canvas.stampMoved.connect(self._on_canvas_moved)
        self.canvas.stampResized.connect(self._on_canvas_resized)
        self.canvas.wheelScaled.connect(self._on_canvas_wheel_scale)
        self.canvas.wheelRotated.connect(self._on_canvas_wheel_rot)
        self.canvas.fileDropped.connect(self.load_image)
        left_col.addWidget(self.canvas, 1)

        hint = QLabel("Мышь: ЛКМ — двигать  ·  Жёлтые углы — размер  ·  Колёсико — масштаб  ·  Shift + Колёсико — поворот")
        set_qss(hint, "color: #8498B5; font-size: 11px;")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left_col.addWidget(hint)
        body.addLayout(left_col, 3)

        # ---- RIGHT COLUMN: Clean Beginner Controls (in scroll area, strictly bounded!) ----
        right_scroll = QtWidgets.QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right_scroll.setMinimumWidth(452)
        right_scroll.setMaximumWidth(472)
        right_w = QWidget()
        right_w.setMaximumWidth(448)
        rl = QVBoxLayout(right_w)
        rl.setContentsMargins(2, 0, 8, 2)
        rl.setSpacing(7)

        # Card 1: Image Source & Quick Position
        gb_src = QGroupBox("1. Готовая картинка (PNG / JPG / WEBP)")
        vs = QVBoxLayout(gb_src)
        vs.setSpacing(6)
        bLoad = QPushButton(" Выбрать картинку с диска...")
        bLoad.setIcon(get_icon("open", "#FFFFFF", 15, "#FFF2C2"))
        bLoad.setProperty("accent", "sparta")
        bLoad.setMinimumHeight(34)
        bLoad.clicked.connect(self._pick_image)
        vs.addWidget(bLoad)

        self.lblImgInfo = QLabel("Картинка не выбрана (можно перетащить мышью слева)")
        self.lblImgInfo.setWordWrap(True)
        set_qss(self.lblImgInfo, "color: #93A6C2; font-size: 11px;")
        vs.addWidget(self.lblImgInfo)

        qrow = QHBoxLayout()
        qrow.setSpacing(4)
        bFlipH = QPushButton("⇄ H"); set_qss(bFlipH, "padding: 4px 6px;"); bFlipH.setToolTip("Отразить по горизонтали"); bFlipH.clicked.connect(self._toggle_flip_h)
        bFlipV = QPushButton("⇅ V"); set_qss(bFlipV, "padding: 4px 6px;"); bFlipV.setToolTip("Отразить по вертикали"); bFlipV.clicked.connect(self._toggle_flip_v)
        bCenter = QPushButton("Центр"); set_qss(bCenter, "padding: 4px 6px;"); bCenter.clicked.connect(self._center_stamp)
        bFitFull = QPushButton("1:1 Лист"); set_qss(bFitFull, "padding: 4px 6px;"); bFitFull.setToolTip("Растянуть ровно 1:1 на всю текстуру (идеально для файла из Photoshop)"); bFitFull.clicked.connect(self._fit_full_canvas)
        for b in (bFlipH, bFlipV, bCenter, bFitFull):
            qrow.addWidget(b, 1)
        vs.addLayout(qrow)
        rl.addWidget(gb_src)

        # Card 2: Smart Background Cutout
        gb_bg = QGroupBox("2. Убрать фон картинки")
        fbg = QFormLayout(gb_bg)
        fbg.setSpacing(5)
        self.cbBgMode = QComboBox()
        self.cbBgMode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cbBgMode.setMinimumContentsLength(14)
        self.cbBgMode.addItem("Оставить прозрачность PNG", "none")
        self.cbBgMode.addItem("Убрать фон по углам (Авто)", "auto_corner")
        self.cbBgMode.addItem("Убрать чёрный фон (Плазма / Неон)", "black")
        self.cbBgMode.addItem("Убрать белый фон (Грим / Тату)", "white")
        self.cbBgMode.currentIndexChanged.connect(self._rebuild_prepared_stamp)
        fbg.addRow("Режим:", self.cbBgMode)

        tol_r = QHBoxLayout()
        self.slTol = QSlider(Qt.Orientation.Horizontal); self.slTol.setRange(4, 120); self.slTol.setValue(36)
        self.lblTol = QLabel("36")
        self.slTol.valueChanged.connect(lambda v: (self.lblTol.setText(str(v)), self._rebuild_prepared_stamp()))
        tol_r.addWidget(self.slTol, 1); tol_r.addWidget(self.lblTol)
        fbg.addRow("Допуск:", tol_r)

        self.spFeather = QSpinBox(); self.spFeather.setRange(0, 5); self.spFeather.setValue(0); self.spFeather.setSuffix(" px")
        self.spFeather.setToolTip("Смягчить и подчистить рваные края вырезанной картинки")
        self.spFeather.valueChanged.connect(self._rebuild_prepared_stamp)
        fbg.addRow("Смягчение края:", self.spFeather)
        rl.addWidget(gb_bg)

        # Card 3: Position, Scale, Stretch, Rotation, Symmetry
        gb_tr = QGroupBox("3. Подгонка размера, поворота и симметрии")
        ftr = QFormLayout(gb_tr)
        ftr.setSpacing(5)

        opt_r = QHBoxLayout()
        self.chkKeepAspect = QCheckBox("Пропорции 1:1"); self.chkKeepAspect.setChecked(True)
        self.chkKeepAspect.toggled.connect(self._on_aspect_toggled)
        self.chkMirrorX = QCheckBox("Симметрия X (обе стороны)")
        self.chkMirrorX.setToolTip("Автоматически дублирует и зеркалит картинку на правую и левую половину текстуры")
        self.chkMirrorX.toggled.connect(self._recompose)
        opt_r.addWidget(self.chkKeepAspect); opt_r.addWidget(self.chkMirrorX)
        ftr.addRow(opt_r)

        def _slider_spin(lo: int, hi: int, val: int, suf: str):
            row = QHBoxLayout()
            row.setSpacing(6)
            sl = QSlider(Qt.Orientation.Horizontal); sl.setRange(lo, hi); sl.setValue(val)
            sp = QSpinBox(); sp.setRange(lo, hi); sp.setValue(val); sp.setSuffix(suf); sp.setFixedWidth(68)
            sl.valueChanged.connect(lambda v: (sp.blockSignals(True), sp.setValue(v), sp.blockSignals(False), self._on_transform_ui()))
            sp.valueChanged.connect(lambda v: (sl.blockSignals(True), sl.setValue(v), sl.blockSignals(False), self._on_transform_ui()))
            row.addWidget(sl, 1); row.addWidget(sp)
            return row, sl, sp

        r_sx, self.slScaleX, self.spScaleX = _slider_spin(5, 250, 48, "%")
        r_sy, self.slScaleY, self.spScaleY = _slider_spin(5, 250, 48, "%")
        r_rt, self.slRot, self.spRot = _slider_spin(-180, 180, 0, "°")
        r_op, self.slOpacity, self.spOpacity = _slider_spin(10, 100, 100, "%")
        self.slScaleY.setEnabled(False); self.spScaleY.setEnabled(False)
        ftr.addRow("Ширина:", r_sx)
        ftr.addRow("Высота:", r_sy)
        ftr.addRow("Поворот:", r_rt)
        ftr.addRow("Прозр.:", r_op)
        rl.addWidget(gb_tr)

        # Card 4: Quick Glow Tint & Brightness
        gb_col = QGroupBox("4. Подкраска и яркость свечения")
        vc = QVBoxLayout(gb_col)
        vc.setSpacing(6)
        tg = QGridLayout()
        tg.setSpacing(4)
        tint_items: list[tuple[str, str | None]] = [
            ("Оригинал", None),
            ("Плазма", "#00F0FF"),
            ("Токсик", "#39FF14"),
            ("Лава", "#FF4D00"),
            ("Неон", "#D938FF"),
            ("Золото", "#FFD43B"),
            ("Кровь", "#D61F26"),
            ("Белый", "#F5F7FA"),
        ]
        for ti, (t_lbl, t_hx) in enumerate(tint_items):
            bt = QPushButton(f" {t_lbl}")
            if t_hx:
                bt.setIcon(make_color_dot_icon(t_hx, 12))
            set_qss(bt, "padding: 4px 6px; font-size: 11px; text-align: left;")
            bt.clicked.connect(lambda _=False, hx=t_hx: self._set_tint(hx))
            tg.addWidget(bt, ti // 4, ti % 4)
        vc.addLayout(tg)

        br_r = QHBoxLayout()
        br_r.addWidget(QLabel("Яркость:"))
        self.slBright = QSlider(Qt.Orientation.Horizontal); self.slBright.setRange(40, 220); self.slBright.setValue(100)
        self.lblBright = QLabel("100%")
        self.slBright.valueChanged.connect(lambda v: (self.lblBright.setText(f"{v}%"), self._rebuild_prepared_stamp()))
        br_r.addWidget(self.slBright, 1); br_r.addWidget(self.lblBright)
        vc.addLayout(br_r)
        rl.addWidget(gb_col)

        rl.addStretch(1)
        right_scroll.setWidget(right_w)
        body.addWidget(right_scroll, 2)
        root_lay.addLayout(body, 1)

        # ---- BOTTOM ACTION BAR ----
        bot = QHBoxLayout()
        bot.setSpacing(8)
        bExpLyr = QPushButton(" Экспорт слоя PNG")
        bExpLyr.setIcon(get_icon("export_png", "#DCE6F5", 14, "#39D2F7"))
        bExpLyr.setToolTip("Сохранить готовую прозрачную маску этого слоя в отдельный PNG-файл")
        bExpLyr.clicked.connect(self._export_layer_png)

        bStampMore = QPushButton(" Закрепить + ещё PNG")
        bStampMore.setIcon(get_icon("image_fit", "#DCE6F5", 14, "#F0BA49"))
        bStampMore.setToolTip("Закрепить текущую картинку на слое и сразу добавить ещё одну (например на второй глаз или другую часть оружия)")
        bStampMore.clicked.connect(self._commit_and_add_another)

        bApply = QPushButton(" Применить на слой")
        bApply.setIcon(get_icon("save", "#E8FFF1", 15, "#7CF2AD"))
        bApply.setProperty("accent", "ok")
        bApply.setMinimumHeight(36)
        bApply.setMinimumWidth(180)
        bApply.clicked.connect(self._apply_and_close)

        bCancel = QPushButton("Отмена")
        bCancel.setMinimumHeight(36)
        bCancel.clicked.connect(self._cancel_and_revert)

        bot.addWidget(bExpLyr)
        bot.addWidget(bStampMore)
        bot.addStretch(1)
        bot.addWidget(bApply)
        bot.addWidget(bCancel)
        root_lay.addLayout(bot)

        self._load_tex_onto_canvas()
        if initial_image_path and Path(initial_image_path).is_file():
            self.load_image(initial_image_path)

    def _active_tex(self):
        return self.mdl.textures[self.tex_idx]

    def _load_tex_onto_canvas(self) -> None:
        tex = self._active_tex()
        if self.tex_idx not in self._uv_cache:
            self._uv_cache[self.tex_idx] = render_uv_wireframe_png(
                self.mdl,
                self.tex_idx,
                skin_family=self.skin_family,
                include_texture=False,
                scale=2,
                wire_rgba=(56, 224, 255, 165),
                highlight_uv=self.highlight_uv if self.tex_idx == int(self.cbTex.currentData() or 0) else None,
            )
        existing = self._working_canvases.get(self.tex_idx)
        self.canvas.set_textures(tex.to_rgba_array(), self._uv_cache[self.tex_idx], existing, show_uv=self.chkShowUv.isChecked())
        self._recompose()

    def _on_tex_changed(self, _idx: int) -> None:
        # Preserve any live stamp on previous texture? Keep separate working canvases cleanly.
        new_t = int(self.cbTex.currentData() or 0)
        if 0 <= new_t < len(self.mdl.textures):
            self.tex_idx = new_t
            self._load_tex_onto_canvas()

    def _pick_image(self) -> None:
        f, _ = QFileDialog.getOpenFileName(
            self, "Выберите картинку (PNG / JPG / WEBP / TGA / BMP)", "",
            "Изображения (*.png *.webp *.tga *.jpg *.jpeg *.bmp);;Все файлы (*.*)",
        )
        if f:
            self.load_image(f)

    def load_image(self, path: str) -> None:
        try:
            im = Image.open(path).convert("RGBA")
        except Exception as exc:
            QMessageBox.warning(self, "Не удалось открыть картинку", friendly_error(exc))
            return
        self._raw_stamp_im = im
        self._raw_stamp_path = str(path)
        self._flip_h = False
        self._flip_v = False
        self.lblImgInfo.setText(f"{Path(path).name}  ·  {im.width}×{im.height} px")

        # Smart auto-detection: if loaded image matches exact texture dimensions and has transparency, fit 1:1!
        tex = self._active_tex()
        arr = np.asarray(im, dtype=np.uint8)
        has_alpha = int(np.min(arr[..., 3])) < 245
        if has_alpha and im.size == (tex.width, tex.height):
            self._cx, self._cy = 0.5, 0.5
            self.chkKeepAspect.setChecked(False)
            self.spScaleX.setValue(100)
            self.spScaleY.setValue(100)
            self.spRot.setValue(0)
            self.cbBgMode.setCurrentIndex(0)
        else:
            # If opaque JPG/BMP, intelligently suggest black-bg cutout for dark images or auto_corner otherwise!
            if not has_alpha:
                corners = np.array([arr[0, 0, :3], arr[0, -1, :3], arr[-1, 0, :3], arr[-1, -1, :3]], dtype=np.float32)
                mean_c = float(np.mean(corners))
                if mean_c < 22.0:
                    self.cbBgMode.setCurrentIndex(2)  # black cutout (neon/plasma/fire!)
                elif mean_c > 235.0:
                    self.cbBgMode.setCurrentIndex(3)  # white cutout (tattoo/makeup!)
                else:
                    self.cbBgMode.setCurrentIndex(1)  # auto_corner
            else:
                self.cbBgMode.setCurrentIndex(0)
        self._rebuild_prepared_stamp()

    def _rebuild_prepared_stamp(self) -> None:
        if self._raw_stamp_im is None:
            self._prepared_stamp_im = None
            self._recompose()
            return
        self._prepared_stamp_im = prepare_overlay_stamp_image(
            self._raw_stamp_im,
            bg_mode=str(self.cbBgMode.currentData() or "none"),
            bg_tolerance=int(self.slTol.value()),
            feather_px=int(self.spFeather.value()),
            flip_h=self._flip_h,
            flip_v=self._flip_v,
            brightness=float(self.slBright.value()) / 100.0,
            tint_hex=self._tint_hex,
        )
        self._recompose()

    def _toggle_flip_h(self) -> None:
        self._flip_h = not self._flip_h
        self._rebuild_prepared_stamp()

    def _toggle_flip_v(self) -> None:
        self._flip_v = not self._flip_v
        self._rebuild_prepared_stamp()

    def _center_stamp(self) -> None:
        self._cx, self._cy = 0.5, 0.5
        self._recompose()

    def _fit_full_canvas(self) -> None:
        self._cx, self._cy = 0.5, 0.5
        self.chkKeepAspect.setChecked(False)
        self.spScaleX.setValue(100)
        self.spScaleY.setValue(100)
        self.spRot.setValue(0)
        self._recompose()

    def _set_tint(self, hx: str | None) -> None:
        self._tint_hex = hx
        self._rebuild_prepared_stamp()

    def _on_aspect_toggled(self, keep: bool) -> None:
        self.slScaleY.setEnabled(not keep)
        self.spScaleY.setEnabled(not keep)
        if keep:
            v = self.spScaleX.value()
            self.slScaleY.blockSignals(True); self.spScaleY.blockSignals(True)
            self.slScaleY.setValue(v); self.spScaleY.setValue(v)
            self.slScaleY.blockSignals(False); self.spScaleY.blockSignals(False)
        self._recompose()

    def _on_transform_ui(self) -> None:
        if self.chkKeepAspect.isChecked():
            v = self.spScaleX.value()
            self.slScaleY.blockSignals(True); self.spScaleY.blockSignals(True)
            self.slScaleY.setValue(v); self.spScaleY.setValue(v)
            self.slScaleY.blockSignals(False); self.spScaleY.blockSignals(False)
        self._recompose()

    def _on_canvas_moved(self, cx: float, cy: float) -> None:
        self._cx, self._cy = cx, cy
        self._recompose()

    def _on_canvas_resized(self, nsx: float, nsy: float) -> None:
        vx = max(5, min(250, int(round(nsx * 100.0))))
        vy = max(5, min(250, int(round(nsy * 100.0))))
        self.slScaleX.blockSignals(True); self.spScaleX.blockSignals(True)
        self.slScaleX.setValue(vx); self.spScaleX.setValue(vx)
        self.slScaleX.blockSignals(False); self.spScaleX.blockSignals(False)
        if not self.chkKeepAspect.isChecked():
            self.slScaleY.blockSignals(True); self.spScaleY.blockSignals(True)
            self.slScaleY.setValue(vy); self.spScaleY.setValue(vy)
            self.slScaleY.blockSignals(False); self.spScaleY.blockSignals(False)
        self._recompose()

    def _on_canvas_wheel_scale(self, delta: float) -> None:
        v = max(5, min(250, int(round(self.spScaleX.value() + delta * 100.0))))
        self.spScaleX.setValue(v)

    def _on_canvas_wheel_rot(self, delta_deg: float) -> None:
        v = int(round(self.spRot.value() + delta_deg))
        if v > 180:
            v -= 360
        elif v < -180:
            v += 360
        self.spRot.setValue(v)

    def _recompose(self) -> None:
        tex = self._active_tex()
        existing = self._working_canvases.get(self.tex_idx)
        if self._prepared_stamp_im is None:
            self._current_composed = existing.copy() if existing is not None else np.zeros((tex.height, tex.width, 4), dtype=np.uint8)
            self.canvas.set_overlay_rgba(self._current_composed)
            self.canvas.set_stamp_box(False, self._cx, self._cy, 0.45, 0.45, 0.0)
            return

        sx = float(self.spScaleX.value()) / 100.0
        sy = float(self.spScaleY.value()) / 100.0
        rot = float(self.spRot.value())
        op = float(self.spOpacity.value()) / 100.0
        keep_asp = self.chkKeepAspect.isChecked()

        composed = compose_stamp_onto_overlay_rgba(
            self._prepared_stamp_im,
            tex.width,
            tex.height,
            center_x=self._cx,
            center_y=self._cy,
            scale_x=sx,
            scale_y=sy,
            rotation_deg=rot,
            opacity=op,
            mirror_x=self.chkMirrorX.isChecked(),
            keep_aspect=keep_asp,
            existing_rgba=existing,
        )
        self._current_composed = composed
        self.canvas.set_overlay_rgba(composed)

        # Compute exact normalized box size on the canvas
        st_asp = float(self._prepared_stamp_im.height) / float(max(1, self._prepared_stamp_im.width))
        if keep_asp:
            bw_n = sx
            bh_n = (sx * tex.width * st_asp) / float(max(1, tex.height))
        else:
            bw_n = sx
            bh_n = sy
        self.canvas.set_stamp_box(True, self._cx, self._cy, bw_n, bh_n, rot, st_asp)
        self._sync_timer.start(55)

    def _emit_live_3d(self) -> None:
        if self._current_composed is not None:
            self.livePreviewUpdated.emit(self.tex_idx, self._current_composed)

    def _commit_and_add_another(self) -> None:
        if self._current_composed is None or self._prepared_stamp_im is None:
            self._pick_image()
            return
        self._working_canvases[self.tex_idx] = self._current_composed.copy()
        self._raw_stamp_im = None
        self._prepared_stamp_im = None
        self.lblImgInfo.setText("Картинка закреплена на слое. Выберите или перетащите следующую.")
        self._recompose()
        self._emit_live_3d()

    def _export_base_uv_png(self) -> None:
        tex = self._active_tex()
        stem = Path(tex.name).stem.replace("{", "_")
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить базу + UV-сетку в PNG", f"{stem}_base_UV.png", "PNG (*.png)")
        if not p:
            return
        im = render_uv_wireframe_png(self.mdl, self.tex_idx, skin_family=self.skin_family, include_texture=True, scale=2)
        im.save(p, format="PNG")
        QMessageBox.information(self, "PNG сохранён", f"Базовая текстура + UV-сетка сохранены ({im.width}×{im.height}):\n{p}")

    def _export_layer_png(self) -> None:
        tex = self._active_tex()
        arr = self._current_composed
        if arr is None:
            arr = np.zeros((tex.height, tex.width, 4), dtype=np.uint8)
        stem = Path(tex.name).stem.replace("{", "_")
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить прозрачный слой в PNG", f"{stem}_layer.png", "PNG (*.png)")
        if not p:
            return
        Image.fromarray(np.ascontiguousarray(arr, dtype=np.uint8), mode="RGBA").save(p, format="PNG")
        QMessageBox.information(self, "Слой сохранён в PNG", f"Прозрачный PNG слоя сохранён ({tex.width}×{tex.height}):\n{p}")

    def _apply_and_close(self) -> None:
        if self._current_composed is not None and int(np.max(self._current_composed[..., 3])) > 0:
            self._working_canvases[self.tex_idx] = self._current_composed.copy()
        self.layer.push_undo()
        self.layer.canvases = {k: v.copy() for k, v in self._working_canvases.items()}
        self.accept()

    def _cancel_and_revert(self) -> None:
        self.layer.canvases = {k: v.copy() for k, v in self._orig_canvases.items()}
        self.reject()

    def closeEvent(self, ev) -> None:
        if self.result() != QDialog.DialogCode.Accepted:
            self.layer.canvases = {k: v.copy() for k, v in self._orig_canvases.items()}
        super().closeEvent(ev)


