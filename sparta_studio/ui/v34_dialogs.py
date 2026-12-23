"""v3.4.0 Flagship Interactive UI Dialogs (Obsidian + Warm Gold, PySide6 & PySide2 Win7 safe):
  1. Decal3DProjectorDialog   — Feature #1: Seamless 3D PNG Decal / Sticker Projector directly onto 3D .mdl
  2. AnimatedGlowDialog       — Feature #2: Animated Glow / Living Plasma (SkinFamilies .mdl + +0..+9 .wad + ReAPI .sma)
  3. WeaponPackBuilderDialog  — Feature #4: All-in-One Custom CS 1.6 Weapon Pack Builder (v_/p_/w_ + WAV + HUD + ReAPI)
  4. CsoAdapterDialog         — Feature #5: CSO / CS:CZ / CS:GO / Mixamo -> CS 1.6 Model Adapter & Fixer
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from sparta_studio.app_info import APP_VERSION
from sparta_studio.core.mdl_v10 import MdlModel
from sparta_studio.core.v13_tools import find_reference_player_models
from sparta_studio.core.v16_tools import AMXX_ACCESS_FLAGS, CS16_WEAPONS, compile_amxx_sma, find_local_amxxpc
from sparta_studio.core.v31_overlay_mesh import OVERLAY_MATERIAL_PRESETS, prepare_overlay_stamp_image
from sparta_studio.core.v34_animated_glow import (
    ANIM_GLOW_EFFECTS,
    bake_animated_skin_mdl,
    build_animated_bsp_banner_wad,
    generate_animated_glow_frames,
    generate_animated_skin_amxx_sma,
    load_animation_frames_from_file,
)
from sparta_studio.core.v34_cso_adapter import (
    adapt_player_to_cs16_mdl,
    adapt_weapon_to_cs16_mdl,
    diagnose_for_cs16_adaptation,
)
from sparta_studio.core.v34_decal_3d_projector import (
    Decal3DProjectionParams,
    bake_3d_projected_decal_to_mdl,
    project_png_onto_3d_surface,
    resolve_quick_3d_projection_anchor,
)
from sparta_studio.core.v34_weapon_pack_builder import (
    WEAPON_PACK_BASES,
    CustomWeaponPackConfig,
    build_custom_weapon_pack,
)
from sparta_studio.qt_compat import QtCore, QtGui, QtWidgets
from sparta_studio.ui.v30_dialogs import _pil_to_pix, _run_async_dlg, _step_banner

Qt = QtCore.Qt
QTimer = QtCore.QTimer
Signal = QtCore.Signal
QColor = QtGui.QColor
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


def _open_folder_in_os(path: Path) -> None:
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


# ===========================================================================
# 1. FEATURE #1: Decal3DProjectorDialog (Seamless 3D PNG Projector onto .mdl)
# ===========================================================================

class Decal3DProjectorDialog(QDialog):
    """Project ANY PNG/JPG/WEBP directly onto a 3D CS 1.6 model across UV seams & multiple textures."""

    previewCanvasesReady = Signal(dict, str)  # (canvases {tex_idx: rgba}, material_key)
    applyToLayerRequested = Signal(dict, str, str)  # (canvases, material_key, name)
    mdlUpdated = Signal(str)

    def __init__(
        self,
        mdl: MdlModel,
        projection_meshes: list[dict[str, Any]] | None = None,
        initial_anchor: dict[str, Any] | None = None,
        selected_body: list[int] | None = None,
        selected_skin: int = 0,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.mdl = mdl
        self.selected_body = selected_body
        self.selected_skin = selected_skin
        self._src_pil: Image.Image | None = None
        self._prepared_stamp: Image.Image | None = None
        self._last_canvases: dict[int, np.ndarray] = {}
        self._tint_hex: str | None = None

        self.setWindowTitle("SPARTA 3D-Проекция PNG — Бесшовное наложение прямо по 3D-модели")
        self.resize(940, 680)
        self.setAcceptDrops(True)

        # Resolve initial 3D anchor cleanly
        if initial_anchor and "hit_pos" in initial_anchor and projection_meshes:
            self._proj_meshes = projection_meshes
            self._hit_pos = list(initial_anchor["hit_pos"])
            self._hit_normal = list(initial_anchor["hit_normal"])
            self._cam_right = list(initial_anchor.get("cam_right", (1.0, 0.0, 0.0)))
            self._cam_up = list(initial_anchor.get("cam_up", (0.0, 0.0, 1.0)))
            init_w = float(initial_anchor.get("width_3d", 10.0))
        else:
            anc = resolve_quick_3d_projection_anchor(mdl, "auto_best", selected_body=selected_body, selected_skin=selected_skin)
            self._proj_meshes = projection_meshes or anc["projection_meshes"]
            self._hit_pos = list(anc["hit_pos"])
            self._hit_normal = list(anc["hit_normal"])
            self._cam_right = list(anc["cam_right"])
            self._cam_up = list(anc["cam_up"])
            init_w = float(anc["width_3d"])

        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(_step_banner(
            "🎯 3D-Проекция PNG работает даже на самых кривых UV-развёртках: выберите/перетащите PNG, "
            "укажите зону на модели (или кликните точку в 3D), отрегулируйте размер/поворот/обёртку "
            "— и студия бесшовно проецирует картинку через все швы UV и даже сразу на несколько текстур!"
        ))

        cols = QHBoxLayout()
        cols.setSpacing(10)

        # Left Column: Stamp preview + Cutout controls
        left = QVBoxLayout()
        gb_img = QGroupBox("1. Картинка PNG / JPG / WEBP (перетащите сюда)")
        vi = QVBoxLayout(gb_img)
        self.lblStampPrev = QLabel("Выберите или перетащите картинку\n(логотип, руна, шрам, плазма, граффити)")
        self.lblStampPrev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblStampPrev.setMinimumSize(290, 210)
        self.lblStampPrev.setStyleSheet("background: #0F141D; border: 1px dashed #394A66; border-radius: 7px; color: #9BB0CE;")
        vi.addWidget(self.lblStampPrev, 1)

        img_row = QHBoxLayout()
        bPick = QPushButton("🖼 Выбрать PNG / JPG...")
        bPick.setProperty("accent", "sparta")
        bPick.clicked.connect(self._pick_png)
        bTint = QPushButton("🎨 Тонировать")
        bTint.clicked.connect(self._pick_tint)
        bTintClr = QPushButton("Сброс цвета")
        bTintClr.clicked.connect(self._clear_tint)
        img_row.addWidget(bPick, 2)
        img_row.addWidget(bTint, 1)
        img_row.addWidget(bTintClr)
        vi.addLayout(img_row)

        cut_f = QFormLayout()
        self.cbCutout = QComboBox()
        self.cbCutout.addItem("Без вырезки (PNG с готовой прозрачностью)", "none")
        self.cbCutout.addItem("Убрать чёрный фон (Плазма / Неон)", "black")
        self.cbCutout.addItem("Убрать белый фон (Грим / Тату / Лого)", "white")
        self.cbCutout.addItem("Авто-вырезка фона по углам", "auto_corner")
        self.cbCutout.currentIndexChanged.connect(self._rebuild_stamp_and_project)
        cut_f.addRow("Вырезка фона:", self.cbCutout)

        self.spTol = QSpinBox()
        self.spTol.setRange(5, 140); self.spTol.setValue(36)
        self.spTol.valueChanged.connect(self._rebuild_stamp_and_project)
        cut_f.addRow("Допуск фона:", self.spTol)

        self.spFeather = QSpinBox()
        self.spFeather.setRange(0, 6); self.spFeather.setValue(0)
        self.spFeather.valueChanged.connect(self._rebuild_stamp_and_project)
        cut_f.addRow("Мягкий край (px):", self.spFeather)
        vi.addLayout(cut_f)
        left.addWidget(gb_img, 1)

        self.lblProjStats = QLabel("Ожидает выбора картинки PNG...")
        self.lblProjStats.setWordWrap(True)
        self.lblProjStats.setStyleSheet("color: #F0BA49; font-size: 11.5px; padding: 4px;")
        left.addWidget(self.lblProjStats)
        cols.addLayout(left, 2)

        # Right Column: 3D Zone, Projection Parameters & Target Material
        right = QVBoxLayout()

        gb_zone = QGroupBox("2. Точка и направление 3D-проекции")
        vz = QVBoxLayout(gb_zone)
        z_row = QHBoxLayout()
        for zk, zlbl in (
            ("auto_best", "✨ Авто"),
            ("player_back", "👕 Спина"),
            ("player_chest", "🛡 Грудь"),
            ("weapon_side_left", "🔫 Бок (лев)"),
            ("weapon_side_right", "🔫 Бок (прав)"),
        ):
            bz = QPushButton(zlbl)
            bz.clicked.connect(lambda _=False, k=zk: self._apply_quick_zone(k))
            z_row.addWidget(bz)
        vz.addLayout(z_row)

        pos_row = QHBoxLayout()
        self.spPosX = QDoubleSpinBox(); self.spPosX.setRange(-500, 500); self.spPosX.setSingleStep(0.5); self.spPosX.setValue(self._hit_pos[0])
        self.spPosY = QDoubleSpinBox(); self.spPosY.setRange(-500, 500); self.spPosY.setSingleStep(0.5); self.spPosY.setValue(self._hit_pos[1])
        self.spPosZ = QDoubleSpinBox(); self.spPosZ.setRange(-500, 500); self.spPosZ.setSingleStep(0.5); self.spPosZ.setValue(self._hit_pos[2])
        for sp in (self.spPosX, self.spPosY, self.spPosZ):
            sp.valueChanged.connect(self._on_pos_spin_changed)
        pos_row.addWidget(QLabel("X:")); pos_row.addWidget(self.spPosX)
        pos_row.addWidget(QLabel("Y:")); pos_row.addWidget(self.spPosY)
        pos_row.addWidget(QLabel("Z:")); pos_row.addWidget(self.spPosZ)
        vz.addLayout(pos_row)
        right.addWidget(gb_zone)

        gb_par = QGroupBox("3. Размер, поворот, обёртка и симметрия в 3D")
        pf = QFormLayout(gb_par)

        self.spWidth = QDoubleSpinBox()
        self.spWidth.setRange(1.0, 80.0); self.spWidth.setSingleStep(0.5); self.spWidth.setValue(max(2.0, min(40.0, init_w)))
        self.spWidth.valueChanged.connect(self._schedule_project)
        pf.addRow("Ширина в 3D (юниты):", self.spWidth)

        self.spRot = QDoubleSpinBox()
        self.spRot.setRange(-180.0, 180.0); self.spRot.setSingleStep(5.0); self.spRot.setValue(0.0)
        self.spRot.valueChanged.connect(self._schedule_project)
        pf.addRow("Поворот (°):", self.spRot)

        self.spDepth = QDoubleSpinBox()
        self.spDepth.setRange(1.0, 60.0); self.spDepth.setSingleStep(1.0); self.spDepth.setValue(12.0)
        self.spDepth.valueChanged.connect(self._schedule_project)
        pf.addRow("Глубина проекции:", self.spDepth)

        self.spWrap = QDoubleSpinBox()
        self.spWrap.setRange(0.0, 1.0); self.spWrap.setSingleStep(0.1); self.spWrap.setValue(0.25)
        self.spWrap.valueChanged.connect(self._schedule_project)
        pf.addRow("Обёртка по изгибу (0..1):", self.spWrap)

        self.spCutoff = QDoubleSpinBox()
        self.spCutoff.setRange(25.0, 105.0); self.spCutoff.setSingleStep(5.0); self.spCutoff.setValue(74.0)
        self.spCutoff.valueChanged.connect(self._schedule_project)
        pf.addRow("Отсечка угла (°):", self.spCutoff)

        self.spOpacity = QDoubleSpinBox()
        self.spOpacity.setRange(0.1, 1.0); self.spOpacity.setSingleStep(0.05); self.spOpacity.setValue(1.0)
        self.spOpacity.valueChanged.connect(self._schedule_project)
        pf.addRow("Непрозрачность:", self.spOpacity)

        self.chkMirror = QCheckBox("Симметрия на обе стороны модели (Mirror)")
        self.chkMirror.toggled.connect(self._schedule_project)
        pf.addRow(self.chkMirror)
        right.addWidget(gb_par)

        gb_tgt = QGroupBox("4. Куда нанести результат")
        tf = QFormLayout(gb_tgt)
        self.cbTarget = QComboBox()
        self.cbTarget.addItem("🔥 Слой Fullbright (светится в темноте, база не трогается!)", ("overlay", "fullbright_masked"))
        self.cbTarget.addItem("✨ Слой Additive (неон / голограмма / аура)", ("overlay", "additive_glow"))
        self.cbTarget.addItem("🎭 Слой Грим / Стикер (обычный свет карты, база не трогается!)", ("overlay", "normal_masked"))
        self.cbTarget.addItem("🪩 Слой Хром / Металл-узор (Chrome)", ("overlay", "chrome_masked"))
        self.cbTarget.addItem("🎨 Прямо в базовую текстуру модели (без нового меша)", ("base", "normal_masked"))
        self.cbTarget.currentIndexChanged.connect(self._emit_live_preview)
        tf.addRow("Режим:", self.cbTarget)

        self.spOffset = QDoubleSpinBox()
        self.spOffset.setRange(0.04, 1.5); self.spOffset.setSingleStep(0.02); self.spOffset.setValue(0.10)
        tf.addRow("Вынос слоя (юниты):", self.spOffset)
        right.addWidget(gb_tgt)

        cols.addLayout(right, 3)
        lay.addLayout(cols, 1)

        bot = QHBoxLayout()
        bToLayer = QPushButton("🎭 Отправить в редактор «Слои» (для доработки)")
        bToLayer.clicked.connect(self._send_to_layer)
        bBake = QPushButton("💾 Запечь 3D-проекцию в .mdl...")
        bBake.setProperty("accent", "ok")
        bBake.setMinimumHeight(36)
        bBake.clicked.connect(self._bake_to_mdl)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.reject)
        bot.addWidget(bToLayer)
        bot.addStretch(1)
        bot.addWidget(bBake)
        bot.addWidget(bClose)
        lay.addLayout(bot)

        self._proj_timer = QTimer(self)
        self._proj_timer.setSingleShot(True)
        self._proj_timer.setInterval(90)
        self._proj_timer.timeout.connect(self._run_projection)

    def dragEnterEvent(self, ev) -> None:
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev) -> None:
        urls = ev.mimeData().urls()
        if urls:
            p = urls[0].toLocalFile()
            if p and Path(p).is_file():
                self._load_stamp_file(p)

    def _pick_png(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите картинку PNG / JPG / WEBP", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.tga)")
        if f:
            self._load_stamp_file(f)

    def _load_stamp_file(self, path: str) -> None:
        try:
            with Image.open(path) as im:
                self._src_pil = im.convert("RGBA").copy()
        except Exception as ex:
            QMessageBox.warning(self, "Ошибка картинки", str(ex))
            return
        self._rebuild_stamp_and_project()

    def _pick_tint(self) -> None:
        c = QColorDialog.getColor(QColor("#00F0FF"), self, "Цвет тонировки 3D-проекции")
        if c.isValid():
            self._tint_hex = c.name()
            self._rebuild_stamp_and_project()

    def _clear_tint(self) -> None:
        self._tint_hex = None
        self._rebuild_stamp_and_project()

    def _apply_quick_zone(self, zone_key: str) -> None:
        try:
            anc = resolve_quick_3d_projection_anchor(self.mdl, zone_key, selected_body=self.selected_body, selected_skin=self.selected_skin)
            self._hit_pos = list(anc["hit_pos"])
            self._hit_normal = list(anc["hit_normal"])
            self._cam_right = list(anc["cam_right"])
            self._cam_up = list(anc["cam_up"])
            for sp, val in ((self.spPosX, self._hit_pos[0]), (self.spPosY, self._hit_pos[1]), (self.spPosZ, self._hit_pos[2])):
                sp.blockSignals(True); sp.setValue(val); sp.blockSignals(False)
            self.spWidth.blockSignals(True); self.spWidth.setValue(max(2.0, min(40.0, float(anc["width_3d"])))); self.spWidth.blockSignals(False)
            self._schedule_project()
        except Exception as ex:
            self.lblProjStats.setText(f"Зона недоступна: {ex}")

    def _on_pos_spin_changed(self) -> None:
        self._hit_pos = [float(self.spPosX.value()), float(self.spPosY.value()), float(self.spPosZ.value())]
        self._schedule_project()

    def _rebuild_stamp_and_project(self) -> None:
        if self._src_pil is None:
            return
        self._prepared_stamp = prepare_overlay_stamp_image(
            self._src_pil,
            bg_mode=str(self.cbCutout.currentData() or "none"),
            bg_tolerance=int(self.spTol.value()),
            feather_px=int(self.spFeather.value()),
            tint_hex=self._tint_hex,
        )
        self.lblStampPrev.setPixmap(_pil_to_pix(self._prepared_stamp, 290, 200))
        self._schedule_project()

    def _schedule_project(self) -> None:
        if self._prepared_stamp is not None:
            self._proj_timer.start()

    def _run_projection(self) -> None:
        if self._prepared_stamp is None:
            return
        params = Decal3DProjectionParams(
            hit_pos=(self._hit_pos[0], self._hit_pos[1], self._hit_pos[2]),
            hit_normal=(self._hit_normal[0], self._hit_normal[1], self._hit_normal[2]),
            cam_right=(self._cam_right[0], self._cam_right[1], self._cam_right[2]),
            cam_up=(self._cam_up[0], self._cam_up[1], self._cam_up[2]),
            width_3d=float(self.spWidth.value()),
            rotation_deg=float(self.spRot.value()),
            depth_limit=float(self.spDepth.value()),
            normal_cutoff_deg=float(self.spCutoff.value()),
            cylindrical_wrap=float(self.spWrap.value()),
            opacity=float(self.spOpacity.value()),
            mirror_x=self.chkMirror.isChecked(),
        )
        res = project_png_onto_3d_surface(self._proj_meshes, self._prepared_stamp, params)
        self._last_canvases = res["canvases"]
        if res["ok"]:
            self.lblProjStats.setText(
                f"3D-проекция готова! Задето текстур: {len(res['affected_textures'])} | "
                f"Треугольников: {res['hit_tris']} | Пикселей: {res['painted_pixels']} — смотрите живое 3D в главном окне!"
            )
            self._emit_live_preview()
        else:
            self.lblProjStats.setText("Проекция не попала на треугольники — увеличьте глубину/ширину или выберите другую зону.")

    def _emit_live_preview(self) -> None:
        if not self._last_canvases:
            return
        _tgt_mode, mat_key = self.cbTarget.currentData() or ("overlay", "fullbright_masked")
        self.previewCanvasesReady.emit(self._last_canvases, mat_key)

    def _send_to_layer(self) -> None:
        if not self._last_canvases:
            QMessageBox.information(self, "3D-Проекция", "Сначала выберите картинку PNG, чтобы построить проекцию.")
            return
        _tgt_mode, mat_key = self.cbTarget.currentData() or ("overlay", "fullbright_masked")
        self.applyToLayerRequested.emit(self._last_canvases, mat_key, "3D-Проекция PNG")
        self.accept()

    def _bake_to_mdl(self) -> None:
        if not self._last_canvases:
            QMessageBox.warning(self, "3D-Проекция", "Сначала выберите картинку PNG, чтобы спроецировать её на модель.")
            return
        tgt_mode, mat_key = self.cbTarget.currentData() or ("overlay", "fullbright_masked")
        default_out = str(self.mdl.path.with_name(f"{self.mdl.path.stem}_3dproj.mdl"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить модель с 3D-проекцией (.mdl)", default_out, "GoldSrc MDL (*.mdl)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(
                self, "3D-проекция вшита!",
                f"Готово! Модель сохранена:\n{res['mdl_path']} ({res['mdl_size'] // 1024} КБ)\n"
                f"Текстур в модели: {res['texture_count']}",
            )
            self.accept()

        _run_async_dlg(
            self, "Вшивка 3D-проекции в .mdl...",
            bake_3d_projected_decal_to_mdl, _done, "Ошибка вшивки 3D-проекции",
            self.mdl.path, self._last_canvases, out_p,
            target_mode=tgt_mode, material_key=mat_key, offset_units=float(self.spOffset.value()),
            skin_family=self.selected_skin, selected_body=self.selected_body,
        )


# ===========================================================================
# 2. FEATURE #2: AnimatedGlowDialog (Living Plasma SkinFamilies + +0..+9 + ReAPI)
# ===========================================================================

class AnimatedGlowDialog(QDialog):
    """Turn any overlay/model texture into a looping animated glow (SkinFamilies .mdl + +0..+9 .wad + ReAPI .sma)."""

    mdlUpdated = Signal(str)

    def __init__(self, mdl: MdlModel | None = None, parent=None) -> None:
        super().__init__(parent)
        self.mdl = mdl
        self._frames: list[np.ndarray] = []
        self._play_idx = 0
        self._primary_hex = "#00F0FF"
        self._secondary_hex = "#4D6BFF"
        self._imported_media: str | None = None

        self.setWindowTitle("SPARTA Живая плазма — Анимированное свечение (.mdl SkinFamilies / .wad +0..+9 / ReAPI)")
        self.resize(980, 690)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(_step_banner(
            "🌊 Создайте живую переливающуюся плазму, пульсирующий неон, огонь или RGB-перелив без studiomdl.exe! "
            "Студия сгенерирует 4–16 кадров SkinFamilies (pev_skin) — причём все остальные текстуры модели останутся в 1 копии, "
            "а рядом вы в 1 клик получите готовый плагин AMXX 1.10 + ReAPI или анимированный баннер +0..+9 для карты!"
        ))

        cols = QHBoxLayout()
        cols.setSpacing(10)

        # Left: Configuration
        left = QVBoxLayout()
        gb_src = QGroupBox("1. Целевая текстура и эффект")
        sf = QFormLayout(gb_src)

        self.cbTex = QComboBox()
        best_idx = 0
        if mdl and mdl.textures:
            for ti, t in enumerate(mdl.textures):
                is_ovl = t.name.lower().lstrip("{").startswith("ovl_")
                mark = "🔥 [Слой] " if is_ovl else ""
                self.cbTex.addItem(f"{mark}[{ti}] {t.name} ({t.width}×{t.height})", ti)
                if is_ovl and best_idx == 0:
                    best_idx = ti
            self.cbTex.setCurrentIndex(best_idx)
        else:
            self.cbTex.addItem("(Модель не открыта — режим генерации .wad / превью)", -1)
        self.cbTex.currentIndexChanged.connect(self._regenerate_frames)
        sf.addRow("Текстура модели:", self.cbTex)

        self.cbEffect = QComboBox()
        for ek, ed in ANIM_GLOW_EFFECTS.items():
            self.cbEffect.addItem(ed["name_ru"], ek)
        self.cbEffect.currentIndexChanged.connect(self._on_effect_changed)
        sf.addRow("Эффект:", self.cbEffect)

        self.lblEffHint = QLabel(ANIM_GLOW_EFFECTS["plasma_pulse"]["hint_ru"])
        self.lblEffHint.setWordWrap(True)
        self.lblEffHint.setStyleSheet("color: #96ABC7; font-size: 11px;")
        sf.addRow(self.lblEffHint)

        col_row = QHBoxLayout()
        self.btnCol1 = QPushButton("Цвет 1: #00F0FF")
        self.btnCol1.clicked.connect(lambda: self._pick_color(1))
        self.btnCol2 = QPushButton("Цвет 2: #4D6BFF")
        self.btnCol2.clicked.connect(lambda: self._pick_color(2))
        col_row.addWidget(self.btnCol1); col_row.addWidget(self.btnCol2)
        sf.addRow("Палитра:", col_row)

        self.spFrames = QSpinBox(); self.spFrames.setRange(4, 16); self.spFrames.setValue(8)
        self.spFrames.valueChanged.connect(self._regenerate_frames)
        sf.addRow("Кадров (SkinFamilies):", self.spFrames)

        self.spFps = QDoubleSpinBox(); self.spFps.setRange(2.0, 16.0); self.spFps.setSingleStep(1.0); self.spFps.setValue(8.0)
        self.spFps.valueChanged.connect(self._update_timer_fps)
        sf.addRow("Скорость (FPS):", self.spFps)

        self.cbDir = QComboBox()
        self.cbDir.addItem("↑ Вверх (плазма / огонь)", "up")
        self.cbDir.addItem("↓ Вниз (стекание)", "down")
        self.cbDir.addItem("→ Вправо (вдоль ствола)", "right")
        self.cbDir.addItem("← Влево", "left")
        self.cbDir.currentIndexChanged.connect(self._regenerate_frames)
        sf.addRow("Направление потока:", self.cbDir)

        self.spInten = QDoubleSpinBox(); self.spInten.setRange(0.2, 1.5); self.spInten.setSingleStep(0.1); self.spInten.setValue(0.95)
        self.spInten.valueChanged.connect(self._regenerate_frames)
        sf.addRow("Яркость / сила:", self.spInten)

        self.chkKeepBase = QCheckBox("Сохранять оттенки исходной текстуры")
        self.chkKeepBase.setChecked(True)
        self.chkKeepBase.toggled.connect(self._regenerate_frames)
        sf.addRow(self.chkKeepBase)

        self.cbMat = QComboBox()
        self.cbMat.addItem("Оставить флаги исходной текстуры", "")
        for mk, md in OVERLAY_MATERIAL_PRESETS.items():
            self.cbMat.addItem(md["name_ru"], mk)
        sf.addRow("Материал GoldSrc:", self.cbMat)

        bImportGif = QPushButton("🎞 Или загрузить свой GIF / WebP / MP4...")
        bImportGif.clicked.connect(self._import_media_file)
        sf.addRow(bImportGif)
        left.addWidget(gb_src)

        # Quick AMXX settings
        gb_amx = QGroupBox("2. Плагин AMXX 1.10 + ReAPI (для анимации в CS 1.6)")
        af = QFormLayout(gb_amx)
        self.cbAmxMode = QComboBox()
        self.cbAmxMode.addItem("🔫 Оружие (v_ / p_)", "weapon")
        self.cbAmxMode.addItem("👤 Модель игрока", "player")
        af.addRow("Тип:", self.cbAmxMode)

        self.cbAmxWpn = QComboBox()
        for wc, _went, wl in CS16_WEAPONS:
            self.cbAmxWpn.addItem(wl, wc)
        af.addRow("Базовое оружие:", self.cbAmxWpn)

        self.cbAmxFlag = QComboBox()
        for fk, fl in AMXX_ACCESS_FLAGS:
            self.cbAmxFlag.addItem(fl, fk)
        af.addRow("Доступ:", self.cbAmxFlag)
        left.addWidget(gb_amx)
        cols.addLayout(left, 2)

        # Right: Live Animated Preview Player
        right = QVBoxLayout()
        gb_prev = QGroupBox("Живое превью анимации (на тёмном фоне CS 1.6)")
        vp = QVBoxLayout(gb_prev)
        self.lblAnimPreview = QLabel("Генерация кадров...")
        self.lblAnimPreview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblAnimPreview.setMinimumSize(360, 340)
        self.lblAnimPreview.setStyleSheet("background: #070A10; border: 1px solid #2A384F; border-radius: 8px;")
        vp.addWidget(self.lblAnimPreview, 1)

        ctl = QHBoxLayout()
        self.btnPlay = QPushButton("⏸ Пауза")
        self.btnPlay.setCheckable(True)
        self.btnPlay.clicked.connect(self._toggle_play)
        self.lblFrameNum = QLabel("Кадр: 1 / 8")
        self.lblFrameNum.setStyleSheet("color: #F0BA49; font-weight: 600;")
        ctl.addWidget(self.btnPlay)
        ctl.addStretch(1)
        ctl.addWidget(self.lblFrameNum)
        vp.addLayout(ctl)
        right.addWidget(gb_prev, 1)

        bBakeMdl = QPushButton("💾 Запечь живую анимацию в .mdl (SkinFamilies)...")
        bBakeMdl.setProperty("accent", "ok")
        bBakeMdl.setMinimumHeight(38)
        bBakeMdl.setEnabled(bool(mdl and mdl.textures))
        bBakeMdl.clicked.connect(self._bake_mdl)
        right.addWidget(bBakeMdl)

        act_row = QHBoxLayout()
        bGenSma = QPushButton("🔌 Сохранить плагин ReAPI (.sma / .amxx)...")
        bGenSma.setProperty("accent", "sparta")
        bGenSma.setMinimumHeight(34)
        bGenSma.clicked.connect(self._export_amxx)
        bGenWad = QPushButton("🧱 Экспорт баннера +0..+9 (.wad)...")
        bGenWad.setMinimumHeight(34)
        bGenWad.clicked.connect(self._export_wad)
        act_row.addWidget(bGenSma, 1)
        act_row.addWidget(bGenWad, 1)
        right.addLayout(act_row)

        cols.addLayout(right, 3)
        lay.addLayout(cols, 1)

        bot = QHBoxLayout()
        bot.addStretch(1)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        bot.addWidget(bClose)
        lay.addLayout(bot)

        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._tick_preview)
        self._update_timer_fps()
        self._regenerate_frames()
        self._anim_timer.start()

    def _on_effect_changed(self) -> None:
        self._imported_media = None
        ek = str(self.cbEffect.currentData() or "plasma_pulse")
        ed = ANIM_GLOW_EFFECTS.get(ek, ANIM_GLOW_EFFECTS["plasma_pulse"])
        self._primary_hex = ed["default_color"]
        self._secondary_hex = ed["secondary_color"]
        self.btnCol1.setText(f"Цвет 1: {self._primary_hex}")
        self.btnCol2.setText(f"Цвет 2: {self._secondary_hex}")
        self.lblEffHint.setText(ed["hint_ru"])
        self._regenerate_frames()

    def _pick_color(self, slot: int) -> None:
        init = self._primary_hex if slot == 1 else self._secondary_hex
        c = QColorDialog.getColor(QColor(init), self, f"Выберите цвет {slot}")
        if not c.isValid():
            return
        if slot == 1:
            self._primary_hex = c.name()
            self.btnCol1.setText(f"Цвет 1: {self._primary_hex}")
        else:
            self._secondary_hex = c.name()
            self.btnCol2.setText(f"Цвет 2: {self._secondary_hex}")
        self._regenerate_frames()

    def _get_base_rgba(self) -> np.ndarray:
        ti = int(self.cbTex.currentData() if self.cbTex.currentData() is not None else -1)
        if self.mdl and 0 <= ti < len(self.mdl.textures):
            return self.mdl.textures[ti].to_rgba_array()
        # Synthetic glowing plasma preview sample when no model is open
        arr = np.zeros((128, 256, 4), dtype=np.uint8)
        arr[20:108, 24:232] = (140, 220, 255, 255)
        return arr

    def _import_media_file(self) -> None:
        f, _ = QFileDialog.getOpenFileName(
            self, "Выберите GIF / WebP / MP4 / AVI", "",
            "Animations (*.gif *.webp *.apng *.mp4 *.avi *.mkv *.mov)",
        )
        if not f:
            return
        self._imported_media = f
        base = self._get_base_rgba()
        try:
            self._frames = load_animation_frames_from_file(
                f,
                target_size=(base.shape[1], base.shape[0]),
                max_frames=int(self.spFrames.value()),
                mask_alpha=base[..., 3] if int(np.min(base[..., 3])) < 250 else None,
            )
            self._play_idx = 0
            self._tick_preview()
        except Exception as ex:
            QMessageBox.warning(self, "Ошибка импорта анимации", str(ex))

    def _regenerate_frames(self) -> None:
        if self._imported_media:
            return
        base = self._get_base_rgba()
        self._frames = generate_animated_glow_frames(
            base,
            effect_key=str(self.cbEffect.currentData() or "plasma_pulse"),
            num_frames=int(self.spFrames.value()),
            primary_hex=self._primary_hex,
            secondary_hex=self._secondary_hex,
            intensity=float(self.spInten.value()),
            preserve_base_colors=self.chkKeepBase.isChecked(),
            flow_direction=str(self.cbDir.currentData() or "up"),
        )
        self._play_idx = 0
        self._tick_preview()

    def _update_timer_fps(self) -> None:
        fps = max(1.0, float(self.spFps.value()))
        self._anim_timer.setInterval(int(round(1000.0 / fps)))

    def _toggle_play(self) -> None:
        if self.btnPlay.isChecked():
            self._anim_timer.stop()
            self.btnPlay.setText("▶ Играть")
        else:
            self._anim_timer.start()
            self.btnPlay.setText("⏸ Пауза")

    def _tick_preview(self) -> None:
        if not self._frames:
            return
        self._play_idx = self._play_idx % len(self._frames)
        fr = self._frames[self._play_idx]
        # Composite onto dark CS 1.6 tunnel backdrop for honest glow preview
        bg = np.full((fr.shape[0], fr.shape[1], 3), (10, 14, 22), dtype=np.float32)
        sa = fr[..., 3:4].astype(np.float32) / 255.0
        comp = np.clip(fr[..., :3].astype(np.float32) * sa + bg * (1.0 - sa), 0, 255).astype(np.uint8)
        self.lblAnimPreview.setPixmap(_pil_to_pix(Image.fromarray(comp, mode="RGB"), 350, 320))
        self.lblFrameNum.setText(f"Кадр: {self._play_idx + 1} / {len(self._frames)} (SkinFamily #{self._play_idx})")
        if not self.btnPlay.isChecked():
            self._play_idx = (self._play_idx + 1) % len(self._frames)

    def _bake_mdl(self) -> None:
        if not self.mdl or not self._frames:
            return
        ti = int(self.cbTex.currentData() if self.cbTex.currentData() is not None else -1)
        if ti < 0:
            return
        default_out = str(self.mdl.path.with_name(f"{self.mdl.path.stem}_anim.mdl"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить анимированную модель (.mdl)", default_out, "GoldSrc MDL (*.mdl)")
        if not out_p:
            return
        mat_key = str(self.cbMat.currentData() or "") or None

        def _done(res: dict[str, Any]) -> None:
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(
                self, "Живая анимация вшита!",
                f"Успешно создано {res['skinfamilies']} кадров SkinFamilies (pev_skin 0..{res['skinfamilies']-1})!\n"
                f"Файл: {res['mdl_path']} ({res['mdl_size'] // 1024} КБ)\n"
                f"Утечек синей каймы #0000FF: {res['blue_halo_leaks']}\n\n"
                "Теперь нажмите «Сохранить плагин ReAPI», чтобы анимация плавно играла на сервере CS 1.6!",
            )

        _run_async_dlg(
            self, f"Вшивка {len(self._frames)} кадров SkinFamilies в .mdl...",
            bake_animated_skin_mdl, _done, "Ошибка вшивки анимации",
            self.mdl.path, ti, self._frames, out_p, material_key=mat_key,
        )

    def _export_amxx(self) -> None:
        stem = self.mdl.path.stem if self.mdl else "plasma_ak47"
        gen = generate_animated_skin_amxx_sma(
            mode=str(self.cbAmxMode.currentData() or "weapon"),
            num_frames=max(2, len(self._frames)),
            fps=float(self.spFps.value()),
            weapon_const=str(self.cbAmxWpn.currentData() or "WEAPON_AK47"),
            v_model_path=f"models/sparta/{stem}_anim.mdl",
            player_model_name=stem,
            access_flag=str(self.cbAmxFlag.currentData() or "ADMIN_LEVEL_H"),
        )
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить плагин AMXX 1.10 + ReAPI (.sma)", gen["filename"], "AMXX Pawn (*.sma)")
        if not out_p:
            return
        Path(out_p).write_text(gen["sma_code"], encoding="utf-8")
        msg = f"Плагин сохранён:\n{out_p}"
        if find_local_amxxpc() is not None:
            cres = compile_amxx_sma(out_p)
            if cres.get("ok"):
                msg += f"\n\n✅ Успешно скомпилирован .amxx:\n{cres.get('amxx_path', '')}"
            else:
                msg += f"\n\n⚠️ Компиляция amxxpc:\n{cres.get('output', '')[:400]}"
        QMessageBox.information(self, "Плагин ReAPI готов!", msg)

    def _export_wad(self) -> None:
        if not self._frames:
            return
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить анимированный WAD (+0..+9)", "sparta_anim_banner.wad", "GoldSrc WAD3 (*.wad)")
        if not out_p:
            return
        res = build_animated_bsp_banner_wad(self._frames[:10], "sparta_fx", out_p, target_w=256, target_h=128)
        QMessageBox.information(
            self, "WAD создан!",
            f"Анимированный WAD готов ({res['num_frames']} кадров: {', '.join(res['frame_names'])})!\n"
            f"Файл: {res['wad_path']} ({res['wad_size'] // 1024} КБ)\n"
            "В CS 1.6 текстуры с префиксом +0..+9 анимируются движком автоматически без плагинов!",
        )


# ===========================================================================
# 3. FEATURE #4: WeaponPackBuilderDialog (All-in-One Custom Weapon Pack)
# ===========================================================================

class WeaponPackBuilderDialog(QDialog):
    """Unified step-by-step builder: v_/p_/w_ + auto WAV sounds + HUD .spr/.txt + ReAPI .sma/.amxx + ZIP."""

    def __init__(self, current_mdl: MdlModel | None = None, parent=None) -> None:
        super().__init__(parent)
        self.current_mdl = current_mdl
        self._last_out_dir: Path | None = None
        self._hud_tint_hex = "#00F0FF"

        self.setWindowTitle("SPARTA Конструктор кастомного оружия «под ключ» (v_/p_/w_ + Звук + HUD + ReAPI)")
        self.resize(980, 690)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(_step_banner(
            "🔫 Соберите готовый VIP / кастомный ствол для сервера CS 1.6 за 1 минуту: "
            "модели v_/p_/w_, авто-конвертация любых MP3/WAV в GoldSrc 22050 Hz Mono, HUD-иконка (.spr + weapon_*.txt), "
            "готовый ReAPI-плагин (урон, обойма, цена, скорострельность, анимация свечения) и архив cstrike/!"
        ))

        cols = QHBoxLayout()
        cols.setSpacing(10)

        # Left column: Gameplay & Access Settings
        gb_set = QGroupBox("1. Параметры оружия и баланс")
        f1 = QFormLayout(gb_set)

        self.edWpnId = QLineEdit("plasma_ak47")
        f1.addRow("ID оружия (латиница):", self.edWpnId)

        self.edDispName = QLineEdit("Plasma AK-47")
        f1.addRow("Название в чате:", self.edDispName)

        self.cbBase = QComboBox()
        for k, d in WEAPON_PACK_BASES.items():
            self.cbBase.addItem(d["label"], k)
        self.cbBase.currentIndexChanged.connect(self._on_base_changed)
        f1.addRow("Базовое оружие CS 1.6:", self.cbBase)

        self.edCmd = QLineEdit("plasma")
        f1.addRow("Чат-команда (/...):", self.edCmd)

        self.cbFlag = QComboBox()
        for fk, fl in AMXX_ACCESS_FLAGS:
            self.cbFlag.addItem(fl, fk)
        f1.addRow("Права доступа:", self.cbFlag)

        self.spCost = QSpinBox(); self.spCost.setRange(0, 16000); self.spCost.setSingleStep(500); self.spCost.setValue(0)
        self.spCost.setSuffix(" $ (0 = бесплатно)")
        f1.addRow("Цена покупки:", self.spCost)

        self.spDmg = QDoubleSpinBox(); self.spDmg.setRange(0.2, 5.0); self.spDmg.setSingleStep(0.05); self.spDmg.setValue(1.25)
        self.spDmg.setPrefix("x")
        f1.addRow("Множитель урона:", self.spDmg)

        self.spClip = QSpinBox(); self.spClip.setRange(1, 200); self.spClip.setValue(35)
        f1.addRow("Патронов в обойме:", self.spClip)

        self.spBpAmmo = QSpinBox(); self.spBpAmmo.setRange(0, 500); self.spBpAmmo.setValue(120)
        f1.addRow("Патронов в запасе:", self.spBpAmmo)

        self.spRate = QDoubleSpinBox(); self.spRate.setRange(0.4, 2.0); self.spRate.setSingleStep(0.05); self.spRate.setValue(0.95)
        self.spRate.setToolTip("< 1.0 = стреляет быстрее (например 0.85), > 1.0 = медленнее")
        f1.addRow("Задержка выстрела:", self.spRate)

        self.spAnimFps = QDoubleSpinBox(); self.spAnimFps.setRange(0.0, 16.0); self.spAnimFps.setSingleStep(1.0); self.spAnimFps.setValue(8.0)
        self.spAnimFps.setToolTip("Если в v_ модели есть SkinFamilies > 1 (живая плазма), плагин будет плавно их анимировать!")
        f1.addRow("FPS анимации скина:", self.spAnimFps)

        cols.addWidget(gb_set, 2)

        # Right column: Models, Sounds, HUD, Output
        right = QVBoxLayout()
        gb_res = QGroupBox("2. Файлы моделей, звуков и HUD-иконки")
        f2 = QFormLayout(gb_res)

        def _file_row(placeholder: str, flt: str, allow_current: bool = False) -> tuple[QLineEdit, QHBoxLayout]:
            ed = QLineEdit()
            ed.setPlaceholderText(placeholder)
            hb = QHBoxLayout()
            hb.addWidget(ed, 1)
            b = QPushButton("...")
            b.setMaximumWidth(36)
            b.clicked.connect(lambda _=False, e=ed, fl=flt: self._browse_into(e, fl))
            hb.addWidget(b)
            if allow_current and current_mdl is not None:
                bc = QPushButton("Текущая")
                bc.clicked.connect(lambda _=False, e=ed: e.setText(str(current_mdl.path)))
                hb.addWidget(bc)
            return ed, hb

        self.edV, rV = _file_row("Обязательно: v_*.mdl (вид от 1-го лица)", "GoldSrc MDL (*.mdl)", allow_current=True)
        if current_mdl is not None and current_mdl.path.name.lower().startswith("v_"):
            self.edV.setText(str(current_mdl.path))
        f2.addRow("Модель v_:", rV)

        self.edP, rP = _file_row("Необязательно: p_*.mdl (в руках игрока)", "GoldSrc MDL (*.mdl)")
        f2.addRow("Модель p_:", rP)

        self.edW, rW = _file_row("Необязательно: w_*.mdl (на земле)", "GoldSrc MDL (*.mdl)")
        f2.addRow("Модель w_:", rW)

        self.edFireSnd, rFS = _file_row("Необязательно: звук выстрела (MP3 / WAV / OGG)", "Audio (*.wav *.mp3 *.ogg *.m4a *.flac)")
        f2.addRow("Звук выстрела:", rFS)

        self.edRelSnd, rRS = _file_row("Необязательно: звук перезарядки (MP3 / WAV)", "Audio (*.wav *.mp3 *.ogg *.m4a *.flac)")
        f2.addRow("Звук перезарядки:", rRS)

        self.edHudIcon, rHI = _file_row("Необязательно: PNG-иконка (иначе авто-силуэт)", "Images (*.png *.jpg *.webp)")
        f2.addRow("HUD-иконка:", rHI)

        hud_row = QHBoxLayout()
        self.chkGenHud = QCheckBox("Создать HUD-спрайт (.spr + weapon_*.txt)")
        self.chkGenHud.setChecked(True)
        self.btnHudCol = QPushButton("Цвет HUD: #00F0FF")
        self.btnHudCol.clicked.connect(self._pick_hud_color)
        hud_row.addWidget(self.chkGenHud, 1)
        hud_row.addWidget(self.btnHudCol)
        f2.addRow(hud_row)

        opt_row = QHBoxLayout()
        self.chkCompile = QCheckBox("Скомпилировать .amxx (если есть amxxpc)")
        self.chkCompile.setChecked(True)
        self.chkZip = QCheckBox("Сразу собрать ZIP для сервера")
        self.chkZip.setChecked(True)
        opt_row.addWidget(self.chkCompile)
        opt_row.addWidget(self.chkZip)
        f2.addRow(opt_row)
        right.addWidget(gb_res)

        self.txtLog = QPlainTextEdit()
        self.txtLog.setReadOnly(True)
        self.txtLog.setPlaceholderText("Здесь появится список собранных файлов cstrike/, статус компиляции AMXX 1.10 + ReAPI и путь к ZIP...")
        right.addWidget(self.txtLog, 1)

        cols.addLayout(right, 3)
        lay.addLayout(cols, 1)

        bot = QHBoxLayout()
        self.btnOpenFolder = QPushButton("📂 Открыть папку пака")
        self.btnOpenFolder.setEnabled(False)
        self.btnOpenFolder.clicked.connect(lambda: _open_folder_in_os(self._last_out_dir) if self._last_out_dir else None)
        bBuild = QPushButton("🚀 Собрать полный пак оружия (cstrike/ + ReAPI + ZIP)...")
        bBuild.setProperty("accent", "ok")
        bBuild.setMinimumHeight(38)
        bBuild.clicked.connect(self._run_build)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        bot.addWidget(self.btnOpenFolder)
        bot.addStretch(1)
        bot.addWidget(bBuild)
        bot.addWidget(bClose)
        lay.addLayout(bot)

    def _browse_into(self, ed: QLineEdit, flt: str) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите файл", "", flt)
        if f:
            ed.setText(f)

    def _on_base_changed(self) -> None:
        bk = str(self.cbBase.currentData() or "ak47")
        d = WEAPON_PACK_BASES.get(bk, WEAPON_PACK_BASES["ak47"])
        is_kn = bk == "knife"
        self.spClip.setEnabled(not is_kn)
        self.spBpAmmo.setEnabled(not is_kn)
        if not is_kn:
            self.spClip.setValue(max(1, int(d["clip"])))
            self.spBpAmmo.setValue(max(0, int(d["bpammo"])))

    def _pick_hud_color(self) -> None:
        c = QColorDialog.getColor(QColor(self._hud_tint_hex), self, "Цвет HUD-иконки CS 1.6")
        if c.isValid():
            self._hud_tint_hex = c.name()
            self.btnHudCol.setText(f"Цвет HUD: {self._hud_tint_hex}")

    def _run_build(self) -> None:
        if not self.edV.text().strip() or not Path(self.edV.text().strip()).is_file():
            QMessageBox.warning(self, "Нет v_ модели", "Укажите существующий файл v_*.mdl (модель от 1-го лица).")
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Выберите папку для сохранения готового пака оружия")
        if not out_dir:
            return

        cfg = CustomWeaponPackConfig(
            weapon_id=self.edWpnId.text().strip() or "custom_wpn",
            display_name=self.edDispName.text().strip() or "Custom Weapon",
            base_weapon_key=str(self.cbBase.currentData() or "ak47"),
            chat_command=self.edCmd.text().strip() or "custom",
            access_flag=str(self.cbFlag.currentData() or "ADMIN_LEVEL_H"),
            buy_cost=int(self.spCost.value()),
            damage_mult=float(self.spDmg.value()),
            clip_size=int(self.spClip.value()),
            bpammo_size=int(self.spBpAmmo.value()),
            fire_rate_mult=float(self.spRate.value()),
            v_model_src=self.edV.text().strip(),
            p_model_src=self.edP.text().strip(),
            w_model_src=self.edW.text().strip(),
            fire_sound_src=self.edFireSnd.text().strip(),
            reload_sound_src=self.edRelSnd.text().strip(),
            hud_icon_src=self.edHudIcon.text().strip(),
            hud_tint_hex=self._hud_tint_hex,
            generate_hud_sprite=self.chkGenHud.isChecked(),
            animate_skin_fps=float(self.spAnimFps.value()),
            try_compile_amxx=self.chkCompile.isChecked(),
            also_create_zip=self.chkZip.isChecked(),
        )

        def _done(res: dict[str, Any]) -> None:
            self._last_out_dir = Path(res["out_dir"])
            self.btnOpenFolder.setEnabled(True)
            lines = [
                f"✅ Пак оружия успешно собран: {res['out_dir']}",
                f"Создано файлов в cstrike/: {len(res['created_files'])}",
                *[f"  • {p}" for p in res["created_files"]],
            ]
            if res["zip_path"]:
                lines.append(f"\n📦 ZIP-архив: {res['zip_path']}")
            comp = res["compile"]
            if comp["attempted"]:
                if comp["ok"]:
                    lines.append(f"\n🔌 AMXX 1.10 + ReAPI скомпилирован БЕЗ ОШИБОК: {comp['amxx_path']}")
                else:
                    lines.append(f"\n⚠️ Предупреждение компиляции amxxpc:\n{comp['output']}")
            else:
                lines.append(f"\nℹ️ Исходник .sma готов (amxxpc не найден рядом): {res['sma_path']}")
            if res["warnings"]:
                lines.append("\nЗамечания проверки:\n" + "\n".join(f"  - {w}" for w in res["warnings"]))
            self.txtLog.setPlainText("\n".join(lines))

        _run_async_dlg(
            self, "Сборка пака оружия (модели, WAV, HUD .spr, ReAPI .sma, ZIP)...",
            build_custom_weapon_pack, _done, "Ошибка сборки пака оружия",
            cfg, out_dir,
        )


# ===========================================================================
# 4. FEATURE #5: CsoAdapterDialog (CSO / CS:CZ / CS:GO / Mixamo -> CS 1.6)
# ===========================================================================

class CsoAdapterDialog(QDialog):
    """1-click diagnostic + Auto-Rig Player Transplant (55 bones / 111 anims / 21 hitboxes) + CSO Weapon Fixer."""

    mdlUpdated = Signal(str)

    def __init__(self, current_mdl: MdlModel | None = None, parent=None) -> None:
        super().__init__(parent)
        self.current_mdl = current_mdl
        self._diag: dict[str, Any] | None = None

        self.setWindowTitle("SPARTA Адаптер CSO / CS:CZ / CS:GO / Mixamo → CS 1.6 (Auto-Rig & Фиксер)")
        self.resize(960, 670)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(_step_banner(
            "🧬 Авто-адаптер для моделей из CSO, CS:CZ, Sven Co-op, CS:GO и Mixamo (.mdl / .glb / .obj / .fbx): "
            "пересаживает игрока на 55-костный скелет CS 1.6 (все 111 анимаций + 21 честный хитбокс), "
            "сжимает текстуры до ≤512×512, вшивает *T.mdl, разбивает >2048 вершин и чинит звуки event 5004!"
        ))

        top = QHBoxLayout()
        self.edSrc = QLineEdit()
        self.edSrc.setPlaceholderText("Выберите модель (.mdl / .glb / .obj / .fbx / .dae / .stl)...")
        bPick = QPushButton("📂 Выбрать модель...")
        bPick.setProperty("accent", "sparta")
        bPick.clicked.connect(self._pick_src)
        bCur = QPushButton("Текущая открытая")
        bCur.setEnabled(current_mdl is not None)
        bCur.clicked.connect(self._use_current)
        top.addWidget(self.edSrc, 1)
        top.addWidget(bPick)
        top.addWidget(bCur)
        lay.addLayout(top)

        # Diagnostic Table
        self.lblSummary = QLabel("Выберите файл модели выше — студия мгновенно покажет все несовместимости с CS 1.6.")
        self.lblSummary.setStyleSheet("color: #F0BA49; font-weight: 600; padding: 4px;")
        lay.addWidget(self.lblSummary)

        self.tblDiag = QTableWidget(0, 2)
        self.tblDiag.setHorizontalHeaderLabels(["Статус", "Диагностика совместимости со Steam CS 1.6"])
        self.tblDiag.verticalHeader().setVisible(False)
        self.tblDiag.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tblDiag.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tblDiag.setMinimumHeight(170)
        lay.addWidget(self.tblDiag, 1)

        # Adaptation Mode Tabs
        self.tabs = QTabWidget()

        # Tab 1: Player Auto-Rig Transplant
        t_plr = QWidget()
        fp = QFormLayout(t_plr)
        ref_row = QHBoxLayout()
        self.edRefSkel = QLineEdit()
        refs = find_reference_player_models()
        if refs:
            self.edRefSkel.setText(str(refs[0]))
        self.edRefSkel.setPlaceholderText("Эталон CS 1.6 игрока (например sas.mdl / urban.mdl)")
        bPickRef = QPushButton("...")
        bPickRef.setMaximumWidth(36)
        bPickRef.clicked.connect(self._pick_ref_skel)
        ref_row.addWidget(self.edRefSkel, 1); ref_row.addWidget(bPickRef)
        fp.addRow("Эталонный скелет CS 1.6:", ref_row)

        self.cbPlrTexMax = QComboBox()
        self.cbPlrTexMax.addItem("512×512 (максимум HD для GoldSrc)", 512)
        self.cbPlrTexMax.addItem("256×256 (компактно для FastDL)", 256)
        fp.addRow("Лимит текстур:", self.cbPlrTexMax)

        self.chkFitHeight = QCheckBox("Авто-подогнать рост (~70 юнитов) и поставить ровно на пол Z = -36")
        self.chkFitHeight.setChecked(True)
        fp.addRow(self.chkFitHeight)

        self.cbYaw = QComboBox()
        for deg, lbl in ((0.0, "0° (без поворота)"), (90.0, "+90°"), (180.0, "180° (развернуть лицом)"), (-90.0, "-90°")):
            self.cbYaw.addItem(lbl, deg)
        fp.addRow("Поворот модели (Yaw):", self.cbYaw)

        bAdaptPlr = QPushButton("✨ Адаптировать игрока под CS 1.6 (55 костей + 111 анимаций + 21 хитбокс)...")
        bAdaptPlr.setProperty("accent", "ok")
        bAdaptPlr.setMinimumHeight(38)
        bAdaptPlr.clicked.connect(self._run_adapt_player)
        fp.addRow(bAdaptPlr)
        self.tabs.addTab(t_plr, "👤 Игрок (CSO / CS:GO / Mixamo → CS 1.6)")

        # Tab 2: Weapon CSO / CS:GO Fixer
        t_wpn = QWidget()
        fw = QFormLayout(t_wpn)
        self.cbWpnTexMax = QComboBox()
        self.cbWpnTexMax.addItem("512×512 (HD для GoldSrc)", 512)
        self.cbWpnTexMax.addItem("256×256 (лёгкий FastDL)", 256)
        fw.addRow("Лимит текстур:", self.cbWpnTexMax)

        self.chkRemapEvents = QCheckBox("Переназначить нестандартные звуки CSO (event 5004) на штатные CS 1.6")
        self.chkRemapEvents.setChecked(True)
        fw.addRow(self.chkRemapEvents)

        self.chkSplit2048 = QCheckBox("Авто-разбиение >2048 вершин на безопасные чанки + вшивка *T.mdl")
        self.chkSplit2048.setChecked(True)
        fw.addRow(self.chkSplit2048)

        bAdaptWpn = QPushButton("🔧 Починить оружие CSO / CS:GO под Steam CS 1.6...")
        bAdaptWpn.setProperty("accent", "ok")
        bAdaptWpn.setMinimumHeight(38)
        bAdaptWpn.clicked.connect(self._run_adapt_weapon)
        fw.addRow(bAdaptWpn)
        self.tabs.addTab(t_wpn, "🔫 Оружие (CSO / CS:GO)")

        lay.addWidget(self.tabs)

        bot = QHBoxLayout()
        bot.addStretch(1)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        bot.addWidget(bClose)
        lay.addLayout(bot)

        if current_mdl is not None:
            self._use_current()

    def _pick_src(self) -> None:
        f, _ = QFileDialog.getOpenFileName(
            self, "Выберите модель CSO / CS:CZ / CS:GO / Mixamo", "",
            "3D Models (*.mdl *.glb *.gltf *.obj *.fbx *.dae *.stl *.ply)",
        )
        if f:
            self.edSrc.setText(f)
            self._run_diagnose(f)

    def _use_current(self) -> None:
        if self.current_mdl is not None:
            p = str(self.current_mdl.path)
            self.edSrc.setText(p)
            self._run_diagnose(p)

    def _pick_ref_skel(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите эталонного игрока CS 1.6 (sas.mdl)", "", "GoldSrc MDL (*.mdl)")
        if f:
            self.edRefSkel.setText(f)

    def _apply_diag_result(self, d: dict[str, Any]) -> None:
        self._diag = d
        self.lblSummary.setText(
            f"Тип: {d['archetype']} | Полигонов: {d['tris']} | Костей: {d['bones']} | "
            f"Анимаций: {d['sequences']} | Хитбоксов: {d['hitboxes']} | Текстур: {d['textures']}"
        )
        self.tabs.setCurrentIndex(0 if d["recommended_mode"] == "player" else 1)
        self.tblDiag.setRowCount(0)
        sev_colors = {"CRITICAL": "#FF6B72", "WARNING": "#F0BA49", "INFO": "#6BC5FF", "OK": "#3BD484"}
        for iss in d["issues"]:
            r = self.tblDiag.rowCount()
            self.tblDiag.insertRow(r)
            it0 = QTableWidgetItem(iss["severity"])
            it0.setForeground(QColor(sev_colors.get(iss["severity"], "#DCE6F5")))
            self.tblDiag.setItem(r, 0, it0)
            self.tblDiag.setItem(r, 1, QTableWidgetItem(iss["msg"]))

    def _run_diagnose(self, path: str) -> None:
        _run_async_dlg(self, "Диагностика совместимости с CS 1.6...", diagnose_for_cs16_adaptation, self._apply_diag_result, "Ошибка анализа", path)

    def _run_adapt_player(self) -> None:
        src = self.edSrc.text().strip()
        if not src or not Path(src).is_file():
            QMessageBox.warning(self, "Нет модели", "Сначала выберите исходный файл модели.")
            return
        ref = self.edRefSkel.text().strip()
        if not ref or not Path(ref).is_file():
            QMessageBox.warning(self, "Нет эталонного скелета", "Укажите эталонную модель игрока CS 1.6 (например sas.mdl).")
            return
        default_out = str(Path(src).with_name(f"{Path(src).stem}_cs16.mdl"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить адаптированного игрока (.mdl)", default_out, "GoldSrc MDL (*.mdl)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(
                self, "Игрок адаптирован под CS 1.6!",
                f"Готово! Файл: {res['mdl_path']} ({res['mdl_size'] // 1024} КБ)\n"
                f"Эталонный скелет: {res['ref_skeleton']} ({res['bones_total']} костей)\n"
                f"Перенесено анимаций: {res['sequences_count']} | Хитбоксов: {res['hitboxes_count']}\n"
                f"Чанков геометрии (<=2044 верш.): {res['bodyparts_chunks']} | Полигонов: {res['total_tris']} | Масштаб: x{res['scale_applied']}",
            )
            self.accept()

        _run_async_dlg(
            self, "Пересадка модели на скелет CS 1.6 (55 костей / 111 анимаций / 21 хитбокс)...",
            adapt_player_to_cs16_mdl, _done, "Ошибка адаптации игрока",
            src, out_p,
            ref_player_mdl_path=ref,
            max_tex_dim=int(self.cbPlrTexMax.currentData() or 512),
            auto_fit_height=self.chkFitHeight.isChecked(),
            yaw_offset_deg=float(self.cbYaw.currentData() or 0.0),
        )

    def _run_adapt_weapon(self) -> None:
        src = self.edSrc.text().strip()
        if not src or not Path(src).is_file() or Path(src).suffix.lower() != ".mdl":
            QMessageBox.warning(self, "Фиксер оружия", "Для режима фиксера оружия выберите .mdl файл.")
            return
        default_out = str(Path(src).with_name(f"{Path(src).stem}_cs16.mdl"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить исправленное оружие (.mdl)", default_out, "GoldSrc MDL (*.mdl)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(
                self, "Оружие исправлено под CS 1.6!",
                f"Готово! Файл: {res['mdl_path']} ({res['mdl_size'] // 1024} КБ)\n"
                f"Вшито *T.mdl текстур: {res['embedded_t_mdl']} | Сжато >512px текстур: {res['resized_textures']}\n"
                f"Разбито >2048-верш. чанков: {res['chunks_split']} | Переназначено звуков event 5004: {res['remapped_events']}",
            )
            self.accept()

        _run_async_dlg(
            self, "Исправление оружия CSO / CS:GO под Steam CS 1.6...",
            adapt_weapon_to_cs16_mdl, _done, "Ошибка исправления оружия",
            src, out_p,
            max_tex_dim=int(self.cbWpnTexMax.currentData() or 512),
            remap_events_to_stock_cs16=self.chkRemapEvents.isChecked(),
            split_over_2048_verts=self.chkSplit2048.isChecked(),
        )
