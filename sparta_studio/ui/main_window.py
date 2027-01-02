"""Main Qt 6 Window for SPARTA 3D Model Studio PRO (Sections 4–26)."""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import time
import traceback
import uuid
from pathlib import Path
from typing import Any

import numpy as np
import psutil
from PIL import Image

from sparta_studio.qt_compat import QAction, QtCore, QtGui, QtWidgets

QByteArray = QtCore.QByteArray
QSettings = QtCore.QSettings
QSize = QtCore.QSize
Qt = QtCore.Qt
QTimer = QtCore.QTimer
QColor = QtGui.QColor
QDragEnterEvent = QtGui.QDragEnterEvent
QDropEvent = QtGui.QDropEvent
QIcon = QtGui.QIcon
QImage = QtGui.QImage
QKeySequence = QtGui.QKeySequence
QPixmap = QtGui.QPixmap
QApplication = QtWidgets.QApplication
QCheckBox = QtWidgets.QCheckBox
QColorDialog = QtWidgets.QColorDialog
QComboBox = QtWidgets.QComboBox
QDockWidget = QtWidgets.QDockWidget
QDoubleSpinBox = QtWidgets.QDoubleSpinBox
QFileDialog = QtWidgets.QFileDialog
QFormLayout = QtWidgets.QFormLayout
QFrame = QtWidgets.QFrame
QGridLayout = QtWidgets.QGridLayout
QGroupBox = QtWidgets.QGroupBox
QHBoxLayout = QtWidgets.QHBoxLayout
QInputDialog = QtWidgets.QInputDialog
QLabel = QtWidgets.QLabel
QLineEdit = QtWidgets.QLineEdit
QListWidget = QtWidgets.QListWidget
QListWidgetItem = QtWidgets.QListWidgetItem
QMainWindow = QtWidgets.QMainWindow
QMenu = QtWidgets.QMenu
QMessageBox = QtWidgets.QMessageBox
QPlainTextEdit = QtWidgets.QPlainTextEdit
QProgressDialog = QtWidgets.QProgressDialog
QPushButton = QtWidgets.QPushButton
QScrollArea = QtWidgets.QScrollArea
QSlider = QtWidgets.QSlider
QSpinBox = QtWidgets.QSpinBox
QStackedWidget = QtWidgets.QStackedWidget
QStatusBar = QtWidgets.QStatusBar
QTabWidget = QtWidgets.QTabWidget
QToolBar = QtWidgets.QToolBar
QToolButton = QtWidgets.QToolButton
QTreeWidget = QtWidgets.QTreeWidget
QTreeWidgetItem = QtWidgets.QTreeWidgetItem
QVBoxLayout = QtWidgets.QVBoxLayout
QWidget = QtWidgets.QWidget

from sparta_studio.app_info import (
    friendly_error,
    APP_NAME,
    APP_VERSION,
    COMPATIBILITY_PROFILES,
    STUDIO_NF_ADDITIVE,
    STUDIO_NF_CHROME,
    STUDIO_NF_FLATSHADE,
    STUDIO_NF_FULLBRIGHT,
    STUDIO_NF_MASKED,
    discover_tools,
    error_log_path,
    open_folder_in_file_manager,
    safe_copy_atomic,
    sessions_dir,
)
from sparta_studio.core.cs16_wizards import replace_weapon_hands
from sparta_studio.core.formats import detect_file_format
from sparta_studio.core.geometry_ops import apply_geometry_edit_to_mdl, create_primitive_mdl, measure_smd
from sparta_studio.core.library_render import ModelLibraryIndex
from sparta_studio.core.mdl_v10 import MdlModel, decode_texture_flags, parse_mdl, patch_mdl_binary
from sparta_studio.core.merger import (
    analyze_merge_candidates,
    export_amxx_package,
    extract_submodel_to_standalone_mdl,
    merge_models,
)
from sparta_studio.core.model_io import export_mdl_to_format, export_texture_image, import_any_format_to_mdl, quantize_pil_to_goldsrc_bmp
from sparta_studio.core.paint_decal import (
    AD_TEXT_PRESETS,
    AVAILABLE_FONTS,
    TexturePaintCanvas,
    build_2d_uv_stamp_overlay,
    generate_3d_extruded_text_tris,
    generate_3d_hd_sticker_tris,
    prepare_logo_stamp_rgba,
    project_decal_onto_surface_3d,
    render_text_stamp_rgba,
)
from sparta_studio.core.poly_optimizer import OPTIMIZER_MODES, generate_lod_models, optimize_mdl_file
from sparta_studio.core.project_format import (
    SpartaProject,
    clear_crash_recovery,
    find_crash_recovery,
    load_project,
    save_project,
    write_autosave,
)
from sparta_studio.core.rig_anim_hitbox import (
    compare_hitboxes_with_cs16_reference,
    compute_cs16_attachment_preset,
    edit_mdl_sequence,
    edit_mdl_skeleton,
    update_hitboxes_or_attachments_qc,
    world_pos_to_bone_local,
    write_attachments_binary,
)
from sparta_studio.core.server_batch import export_server_directory_structure
from sparta_studio.core.smd_qc import (
    add_skin_family_to_qc_folder,
    add_submodel_to_qc_folder,
    compile_qc,
    decompile_mdl,
    extract_texrendermode_flags,
    list_qc_bodygroups_and_skins,
    parse_qc_reference_smds,
    parse_smd,
    sanitize_qc_for_goldsrc,
    write_smd,
)
from sparta_studio.core.team_recolor import (
    TEAM_PRESETS,
    auto_select_recolor_indices,
    classify_texture_region,
    export_team_dual,
    export_team_single_skinfamilies,
    recolor_texture,
)
from sparta_studio.core.texture_uv import (
    cleanup_and_dedup_mdl_textures,
    preview_texture_resize_and_quantize,
    render_uv_wireframe_png,
    transform_smd_uvs,
)
from sparta_studio.core.validator import validate_mdl
from sparta_studio.core.v13_tools import (
    MANNEQUIN_BONE_PRESETS,
    bake_accessory_on_player_bone,
    bake_viewmodel_origin_and_mirror,
    find_cs16_sound_file,
    find_reference_player_models,
    play_wav_async,
)
from sparta_studio.core.v16_tools import auto_lay_w_model_flat
from sparta_studio.core.v17_pack_editor import extract_submodel_binary
from sparta_studio.core.v18_auto_decal import (
    attach_hd_stickers_binary_mdl,
    detect_decal_model_role,
    estimate_auto_width_at_hit,
    find_auto_decal_zone,
)
from sparta_studio.core.v31_overlay_mesh import (
    OVERLAY_BRUSH_SWATCHES,
    OVERLAY_MATERIAL_PRESETS,
    OverlayLayerSpec,
    bake_overlay_layers_binary_mdl,
    build_live_gl_preview_for_layers,
    export_all_mdl_textures_png,
    export_overlay_png_kit,
    inspect_mdl_mesh_layers,
    isolate_color_to_overlay_rgba,
    load_png_into_overlay_rgba,
    paint_overlay_stroke,
    remove_mdl_mesh_layer_binary,
)
from sparta_studio.i18n import apply_language_to_widget, get_language, set_language, tr
from sparta_studio.theme import apply_theme, set_qss, sync_title_bar, token
from sparta_studio.ui.catalog import BY_KEY, CATEGORIES, CATEGORY_ACCENT, commands_in
from sparta_studio.ui.dialogs import (
    AmxxPluginGenDialog,
    BatchProcessorDialog,
    HitboxFairplayDialog,
    InspectAnimDialog,
    LibraryDialog,
    MaterialMasterDialog,
    MdlDiffInspectorDialog,
    MdlDoctorDialog,
    ModernPortWizardDialog,
    PaletteConverterDialog,
    QuickStartWizardDialog,
    RenderStudioDialog,
    SequenceEventsDialog,
    ServerOptimizerDialog,
    SkinPackManagerDialog,
    SprManagerDialog,
    UvEditorDialog,
    VpwWizardDialog,
    WadManagerDialog,
    WeaponSkinGeneratorDialog,
)
from sparta_studio.ui.gl_viewport import MAP_LIGHTING_PRESETS, GoldSrcGLViewport, RayHit
from sparta_studio.ui.home import HomePage
from sparta_studio.ui.icons import get_icon, make_color_dot_icon, tint_for_primary
from sparta_studio.ui.kit import AdaptiveRow, ColorButton, CommandPalette, DockHeader, EmptyHint, NavRail, ToolGrid, WrapRow, polish, split_emoji
from sparta_studio.ui.v30_dialogs import (
    AddExternalMeshLayerDialog,
    BspStudioDialog,
    CrosshairStudioDialog,
    OverlayPngFitDialog,
    ServerAuditorDialog,
    SkinKitbashDialog,
    SkyboxStudioDialog,
    SoundStudioDialog,
    SprayCreatorDialog,
)
from sparta_studio.ui.v34_dialogs import (
    AnimatedGlowDialog,
    CsoAdapterDialog,
    Decal3DProjectorDialog,
    WeaponPackBuilderDialog,
)
from sparta_studio.ui.v35_dialogs import (
    AnimDonorTweakerDialog,
    BoneRigPaintDialog,
    CombatSimulatorDialog,
    FastDlManagerDialog,
    HatsPackBuilderDialog,
    PresetsAndUpdatesDialog,
    TextureRemasterDialog,
)
from sparta_studio.ui.v36_dialogs import McpAndHl1Dialog
from sparta_studio.ui.v37_dialogs import (
    HudIconEditorDialog,
    MapToolsProDialog,
    MdlGeometryDoctorDialog,
    MotdBuilderDialog,
    ServerFpsProfilerDialog,
    SkinReadabilityDialog,
)
from sparta_studio.ui.v37_hud_weaponlist_dialogs import (
    HudMessageDesignerDialog,
    WeaponListEditorDialog,
)
from sparta_studio.ui.worker import StudioWorker


def _make_qpixmap_from_rgba(rgba: np.ndarray, size: int = 36) -> QPixmap:
    h, w = rgba.shape[:2]
    arr = np.ascontiguousarray(rgba, dtype=np.uint8)
    qimg = QImage(arr.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qimg).scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


LEFT_WIDTH, RIGHT_WIDTH = 288, 452
TAB_TASKS = 10
SIMPLE_TABS = {10, 11, 3, 4, 2, 0}
TOOL_TAB_ORDER = (10, 11, 3, 4, 2, 0, 1, 5, 6, 7, 8, 9)
# index: rail caption, icon, tooltip
TOOL_TABS = {
    0: ("Полигоны", "poly", "Уменьшить количество полигонов"),
    1: ("Слияние", "merge", "Объединить несколько скинов в один .mdl"),
    2: ("Цвет", "palette", "Перекрасить скин: T, CT, VIP и свои цвета"),
    3: ("Текст", "text", "Надпись или логотип на модели"),
    4: ("Кисть", "brush", "Рисовать по текстуре прямо в 3D"),
    5: ("Геометрия", "ruler", "Сдвиг, поворот, масштаб и топология"),
    6: ("Скелет", "bones", "Кости, хитбоксы и точки крепления"),
    7: ("Примерка", "user", "Аксессуары на игроке, вид от первого лица, руки"),
    8: ("Проверка", "auditor", "Проверить модель для CS 1.6"),
    9: ("QC", "code", "Декомпиляция, правка QC и сборка"),
    10: ("Задачи", "home", "Все инструменты и поиск"),
    11: ("Слои", "layers", "Свечение, грим и 3D-меши поверх модели"),
}
TOOL_TITLES = {
    0: "Уменьшить полигоны", 1: "Объединить модели", 2: "Перекрасить скин", 3: "Текст и логотип", 4: "Кисть и текстуры", 5: "Геометрия",
    6: "Кости, хитбоксы и аттачи", 7: "Примерка и вид из глаз", 8: "Проверка модели", 9: "Декомпиляция и QC", 10: "Что сделать?", 11: "Слои и свечение",
}
TOOL_HINTS = {
    0: "Задайте предел сжатия и запустите. Лицо, руки, UV-швы и кости защищены.",
    1: "Выберите базовую модель, добавьте скины и объедините их в один файл.",
    2: "Нажмите готовый цвет. Тени, складки и лицо сохраняются.",
    3: "Выберите место или кликните по модели, затем настройте надпись.",
    4: "Включите рисование и водите левой кнопкой по модели.",
    5: "Изменения видны сразу, в файл попадают после «Применить».",
    6: "Точная правка для CS 1.6. Хитбокс можно выбрать мышью: Ctrl и клик.",
    7: "Проверьте шапку на игроке и оружие от первого лица.",
    8: "Ограничения движка, текстуры, кости и анимации.",
    9: "Разберите модель, измените QC и соберите её обратно.",
    10: "Выберите задачу или найдите её по слову.",
    11: "Рисунок лежит поверх модели, исходные текстуры не меняются.",
}


class SpartaMainWindow(QMainWindow):
    def __init__(self, initial_file: str | None = None) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self.resize(1280, 760)

        self.settings = QSettings("SPARTA", "SPARTA_3D_Model_Studio_PRO")
        self.theme_name = "light" if str(self.settings.value("theme", "dark")) == "light" else "dark"
        self._panels = {n: str(self.settings.value(f"panel_{n}", "1")) != "0" for n in ("left", "right", "bottom")}
        self._focus_vp = False
        recent = self.settings.value("recent_commands") or []
        self._recent_commands: list[str] = [recent] if isinstance(recent, str) else [str(k) for k in recent]
        self.ui_mode = str(self.settings.value("ui_mode", "simple"))
        if self.ui_mode not in ("simple", "pro"):
            self.ui_mode = "simple"
        set_language(str(self.settings.value("lang", "ru")))

        self.session_dir = sessions_dir() / time.strftime("ses_%Y%m%d_%H%M%S")
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self._step_id = 0

        self.mdl: MdlModel | None = None
        self.project = SpartaProject()
        self.undo_stack: list[Path] = []
        self.redo_stack: list[Path] = []
        self.paint_canvases: dict[int, TexturePaintCanvas] = {}
        self.selected_tex_idx: int = -1
        self.last_hit: RayHit | None = None
        self.merge_queue_paths: list[str] = []
        self.qc_file_path: Path | None = None
        self.hitbox_locked: bool = True
        self.library = ModelLibraryIndex()
        self._active_worker: StudioWorker | None = None
        self._busy_dlg: QProgressDialog | None = None
        self._paint_color = QColor(218, 36, 36, 235)
        self._decal_color = QColor(245, 197, 66, 255)
        self._decal_stroke_color = QColor(17, 17, 17, 255)
        self._decal_bg_color = QColor(14, 19, 29, 255)
        self._decal_border_color = QColor(245, 197, 66, 255)
        self._decal_logo_path = ""
        self._decal_source_mode = "text"  # "text" | "logo"
        self._decal_active_hit: RayHit | None = None
        self._decal_active_basis: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None
        self._decal_preview_texs: set[int] = set()
        self._placed_decals: list[dict[str, Any]] = []
        self._decal_timer = QTimer(self)
        self._decal_timer.setSingleShot(True)
        self._decal_timer.timeout.connect(self._update_decal_live_preview)
        self._rc_color = QColor(217, 38, 38)
        self._rc_timer = QTimer(self)
        self._rc_timer.setSingleShot(True)
        self._rc_timer.timeout.connect(self._preview_recolor_live)
        # v3.1.0: Multi-Layer Overlay Meshes (Грим / Свечение / Плазма / Неон поверх модели)
        self._overlay_layers: list[OverlayLayerSpec] = []
        self._ovl_brush_color = QColor(0, 240, 255, 255)
        self._ovl_paint_tool = "brush"  # "brush" | "eraser"
        self._ovl_dark_test = False
        self._ovl_prev_light_key = "studio"
        self._ovl_preview_timer = QTimer(self)
        self._ovl_preview_timer.setSingleShot(True)
        self._ovl_preview_timer.timeout.connect(self._ovl_refresh_gl_preview)
        # v3.3.0: Live PNG Auto-Sync watcher (Ctrl+S in Photoshop / Paint.NET / GIMP -> instant 3D update!)
        self._ovl_watch_path: Path | None = None
        self._ovl_watch_tex_idx: int = -1
        self._ovl_watch_layer_id: str = ""
        self._ovl_watch_sig: tuple[int, int] = (0, 0)
        self._ovl_watch_timer = QTimer(self)
        self._ovl_watch_timer.timeout.connect(self._ovl_poll_watched_png)

        self._build_ui()
        self._apply_theme(self.theme_name)
        self._restore_workspace()
        self._apply_ui_mode(self.ui_mode, save=False)
        self._apply_language(get_language(), save=False)

        # Autosave timer every 2 minutes (Section 23/24)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.timeout.connect(self._do_autosave)
        self._autosave_timer.start(120_000)

        self._log(f"{APP_NAME} v{APP_VERSION} запущен. Инструменты: {self._tools_summary()}")

        if initial_file and Path(initial_file).is_file():
            QTimer.singleShot(150, lambda: self.open_any_file(initial_file))
        else:
            QTimer.singleShot(250, self._check_crash_recovery)

    def _next_work(self, tag: str) -> Path:
        self._step_id += 1
        d = self.session_dir / f"{self._step_id:03d}_{tag}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _tools_summary(self) -> str:
        t = discover_tools()
        return f"studiomdl={'OK' if t['studiomdl'] else 'НЕТ'} | mdldec={'OK' if t['mdldec'] else 'НЕТ'} | Steam CS 1.6={'OK' if t['cs16_models'] else 'НЕТ'}"

    def _log(self, text: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        self.consoleLog.appendPlainText(f"[{stamp}] {text}")

    def _record_error(self, context: str, exc: Exception) -> Path | None:
        tb = traceback.format_exc()
        self._log(f"ОШИБКА ({context}): {exc}")
        try:
            log_p = error_log_path()
            log_p.parent.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            with log_p.open("a", encoding="utf-8", errors="replace") as f:
                f.write(f"\n=== [{stamp}] {context} ===\n{tb}\n")
            return log_p
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Build UI Layout (Section 23)
    # ------------------------------------------------------------------

    def _open_sample_model(self, kind: str = "player") -> None:
        tools = discover_tools()
        cs_models = Path(tools["cs16_models"]) if tools.get("cs16_models") else None
        candidates: list[Path] = []
        if cs_models and cs_models.is_dir():
            if kind == "weapon":
                candidates = [cs_models / "v_ak47.mdl", cs_models / "v_m4a1.mdl", cs_models / "v_knife.mdl"]
            else:
                candidates = [
                    cs_models / "player" / "sas" / "sas.mdl",
                    cs_models / "player" / "gign" / "gign.mdl",
                    cs_models / "player" / "arctic" / "arctic.mdl",
                ]
        for cand in candidates:
            if cand.is_file():
                self.open_any_file(str(cand))
                return
        self._say("CS 1.6 на этом компьютере не найдена. Выберите модель вручную.")
        self._dlg_open_file()

    def _build_ui(self) -> None:
        self.setWindowTitle(tr("app_title"))
        self.setWindowIcon(get_icon("brand_shield", "#FFF4D6", 32, "#F0BA49"))
        # Side panels take the full height, the timeline stays under the 3D view
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.RightDockWidgetArea)

        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.lblVpHud = QLabel("")
        self.status.addPermanentWidget(self.lblVpHud)

        # Page 0 - home screen, page 1 - 3D workspace
        self.centerStack = QStackedWidget()
        self._homePage = HomePage()
        self._homePage.openRequested.connect(self._dlg_open_file)
        self._homePage.sampleRequested.connect(self._open_sample_model)
        self._homePage.fileChosen.connect(self._open_recent)
        self._homePage.commandChosen.connect(self._run_command)
        self._homePage.languageChanged.connect(self._apply_language)
        self.centerStack.addWidget(self._homePage)
        self.centerStack.addWidget(self._build_workspace())
        self.setCentralWidget(self.centerStack)

        self._build_menus_and_toolbar()
        self._build_left_dock()
        self._build_right_dock()
        self._build_bottom_dock()
        # One main action per panel, so every tool panel is polished on its own
        for panel in (self._homePage, self.leftDock, self.bottomDock, *(self.rightTabs.widget(i) for i in range(self.rightTabs.count()))):
            polish(panel)
        for view, text in (
            (self.listMerge, "Добавьте скины .mdl, которые нужно объединить"),
            (self.listOvlLayers, "Слоёв пока нет. Выберите тип слоя выше"),
            (self.listBakedMeshes, "Дополнительных мешей в файле нет"),
            (self.listTextures, "Текстуры появятся после открытия модели"),
            (self.listPlacedDecals, "Надписей пока нет"),
        ):
            EmptyHint(view, text)
        self._refresh_recent()
        if self._panels["left"] and self._panels["right"]:
            self._show_side_panel("right")
        self._sync_shell()

    @staticmethod
    def _toggle_button(text: str, icon: str, tip: str) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setIcon(get_icon(icon, size=16))
        b.setCheckable(True)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        return b

    def _build_workspace(self) -> QWidget:
        center = QWidget()
        c_lay = QVBoxLayout(center)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(0)

        self.viewport = GoldSrcGLViewport(self)
        self.viewport.setMinimumSize(320, 220)

        # --- Display strip above the 3D view ---
        self._vp_strip = AdaptiveRow("strip")
        self.cbViewMode = QComboBox()
        self.cbViewMode.setToolTip("Как показывать модель")
        for k, lbl in [("textured", "Текстуры"), ("shaded_wire", "Текстуры и сетка"), ("wire", "Сетка"), ("normals", "Нормали"), ("clay", "Глина")]:
            self.cbViewMode.addItem(lbl, k)
        self.cbViewMode.currentIndexChanged.connect(self._on_view_mode_changed)

        self.cbInteract = QComboBox()
        self.cbInteract.setToolTip("Что делает левая кнопка мыши в 3D-окне")
        for k, lbl in [
            ("orbit", "Вращать камеру"),
            ("pick", "Выбирать мышью"),
            ("overlay_paint", "Рисовать по слою"),
            ("overlay_pick_color", "Выделять по цвету"),
            ("paint", "Рисовать по текстуре"),
            ("place_decal", "Ставить надпись"),
            ("place_att", "Ставить аттач"),
        ]:
            self.cbInteract.addItem(lbl, k)
        self.cbInteract.currentIndexChanged.connect(lambda: setattr(self.viewport, "interaction_mode", self.cbInteract.currentData()))
        for cb in (self.cbViewMode, self.cbInteract):
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(13)
        self._vp_strip.row.addWidget(self.cbViewMode)
        self._vp_strip.add_optional(self.cbInteract)
        self._vp_strip.row.addSpacing(6)

        self.chkGrid = self._toggle_button("Пол", "floor", "Показать сетку пола")
        self.chkBones = self._toggle_button("Кости", "bones", "Показать скелет")
        self.chkHitboxes = self._toggle_button("Хитбоксы", "hitbox", "Показать хитбоксы")
        self.chkAttach = self._toggle_button("Аттачи", "pin", "Показать точки крепления")
        for b, attr in ((self.chkGrid, "show_grid"), (self.chkBones, "show_bones"), (self.chkHitboxes, "show_hitboxes"), (self.chkAttach, "show_attachments")):
            b.toggled.connect(lambda v, a=attr: self._set_vp(a, v))
            self._vp_strip.add_flex(b)
        self.chkGrid.setChecked(True)
        self._vp_strip.row.addStretch(1)

        self.btnVpDarkTest = self._toggle_button("Тест в темноте", "bulb", "Погасить свет и проверить свечение Fullbright и Additive")
        self.btnVpDarkTest.clicked.connect(lambda checked: self._set_dark_test_state(checked))
        self._vp_strip.add_flex(self.btnVpDarkTest)

        more = QToolButton()
        more.setText("Вид")
        more.setIcon(get_icon("sliders", size=16))
        more.setToolTip("Дополнительные настройки 3D-окна")
        more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._viewMenu = QMenu(more)

        def view_toggle(text: str, slot, tip: str = "") -> QAction:
            a = QAction(text, self)
            a.setCheckable(True)
            a.setStatusTip(tip)
            a.toggled.connect(slot)
            self._viewMenu.addAction(a)
            return a

        self.chkVerts = view_toggle("Вершины", lambda v: self._set_vp("show_vertices", v))
        self.chkNormLines = view_toggle("Векторы нормалей", lambda v: self._set_vp("show_normal_lines", v))
        self.chkGoldSrc = view_toggle("Освещение как в игре (GoldSrc)", self._toggle_goldsrc_sim, "Свет и пиксельная фильтрация как в CS 1.6")
        self._viewMenu.addSeparator()
        self.chkOrtho = view_toggle("Без перспективы", lambda v: self._set_vp("ortho_mode", v))
        self.chkFreeCam = view_toggle("Свободный полёт (WASD)", lambda v: self._set_vp("free_cam_mode", v))
        self.chkRot = view_toggle("Вращать автоматически", lambda v: self._set_vp("auto_rotate", v))
        self._viewMenu.addSeparator()
        self._viewMenu.addAction(get_icon("palette", size=16), "Цвет фона...", self._pick_bg_color)
        self._viewMenu.addAction(get_icon("sun", size=16), "Повернуть источник света", self._cycle_lighting)
        more.setMenu(self._viewMenu)
        self._vp_strip.add_flex(more)

        fs = QToolButton()
        fs.setIcon(get_icon("expand", size=16))
        fs.setToolTip("Только 3D-окно, без панелей (F11)")
        fs.setAccessibleName("Развернуть 3D-окно")
        fs.clicked.connect(self._toggle_fullscreen_vp)
        self._vp_strip.row.addWidget(fs)
        c_lay.addWidget(self._vp_strip)

        # --- 3D view ---
        self.viewport.statsUpdated.connect(self._on_vp_stats)
        self.viewport.surfacePicked.connect(self._on_surface_picked)
        self.viewport.paintStrokeAt.connect(self._on_paint_stroke)
        self.viewport.overlayStrokeAt.connect(self._on_overlay_stroke)
        self.viewport.overlayColorPicked.connect(self._on_overlay_color_picked)
        self.viewport.decalDragAt.connect(self._on_decal_drag)
        self.viewport.cloneSourcePicked.connect(self._on_clone_source_picked)
        self.viewport.animFrameTriggered.connect(self._on_anim_frame_sound)
        self.viewport.hitboxPicked.connect(self._on_hitbox_picked_3d)
        c_lay.addWidget(self.viewport, 1)

        # --- Camera strip below ---
        cam = AdaptiveRow("camstrip")
        cam.row.setSpacing(1)
        for code, lbl, tip in [
            ("reset", "Вся модель", "Показать модель целиком (R)"), ("fpv", "1-е лицо", "Как в игре, из глаз игрока"), ("front", "Спереди", "Вид спереди"),
            ("back", "Сзади", "Вид сзади"), ("right", "Сбоку", "Вид сбоку"), ("top", "Сверху", "Вид сверху"),
        ]:
            b = QToolButton()
            b.setText(lbl)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, c=code: self.viewport.set_camera_preset(c))
            if code in ("back", "top"):
                cam.add_optional(b)
            else:
                cam.row.addWidget(b)
        cam.row.addStretch(1)
        self.cbLightPreset = QComboBox()
        self.cbLightPreset.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cbLightPreset.setMinimumContentsLength(14)
        self.cbLightPreset.setToolTip("Освещение как на картах CS 1.6")
        for lk, lcfg in MAP_LIGHTING_PRESETS.items():
            self.cbLightPreset.addItem(lcfg["name_ru"], lk)
        self.cbLightPreset.currentIndexChanged.connect(lambda: self.viewport.set_map_lighting_preset(str(self.cbLightPreset.currentData() or "studio")))
        cam.add_optional(self.cbLightPreset)
        c_lay.addWidget(cam)
        self._viewportContainer = center
        return center

    def _set_vp(self, attr: str, val: Any) -> None:
        setattr(self.viewport, attr, val)
        self.viewport.update()

    def _on_view_mode_changed(self) -> None:
        self.viewport.view_mode = self.cbViewMode.currentData()
        self.viewport.update()

    def _toggle_goldsrc_sim(self, on: bool) -> None:
        self.viewport.goldsrc_shading = on
        self.viewport.set_texture_filtering(on)
        self.viewport.update()

    def _pick_bg_color(self) -> None:
        c = QColorDialog.getColor(QColor(19, 22, 27), self, "Цвет фона 3D-окна")
        if c.isValid():
            self.viewport.bg_color = (c.redF(), c.greenF(), c.blueF(), 1.0)
            self.viewport.update()

    def _cycle_lighting(self) -> None:
        self.viewport.light_azimuth = (self.viewport.light_azimuth + 60.0) % 360.0
        self.viewport.update()

    def _toggle_fullscreen_vp(self) -> None:
        self._focus_vp = not self._focus_vp
        self._sync_shell()

    # ------------------------------------------------------------------
    # Shell: which panels are visible, recent files, command palette
    # ------------------------------------------------------------------

    def _show_side_panel(self, name: str) -> None:
        """Open a side panel. A small screen has room for one of them, so the other one closes."""
        self._panels[name] = True
        scr = self.screen() or QApplication.primaryScreen()
        if scr is not None and scr.availableGeometry().width() < LEFT_WIDTH + RIGHT_WIDTH + 500:
            self._panels["left" if name == "right" else "right"] = False

    def _sync_shell(self) -> None:
        """Panels follow the task: a clean home screen without a model, the full workspace with one."""
        has_model = self.mdl is not None and self.centerStack.currentIndex() == 1
        free = not self._focus_vp
        docks = [
            (self.leftDock, free and has_model and self._panels["left"]),
            (self.bottomDock, free and has_model and self._panels["bottom"]),
            (self.rightDock, free and self._panels["right"] and (has_model or self.rightTabs.currentIndex() != TAB_TASKS)),
        ]
        # Hide first: two side panels open even for a moment would widen the window on a small screen
        for dock, on in sorted(docks, key=lambda d: d[1]):
            dock.setVisible(on)
        for name, act in self._panel_actions.items():
            act.blockSignals(True)
            act.setChecked(self._panels[name])
            act.setEnabled(has_model or name == "right")
            act.blockSignals(False)
        for act in self._model_actions:
            act.setEnabled(has_model)
        self._refresh_undo_state()

    def _refresh_undo_state(self) -> None:
        self.actUndo.setEnabled(len(self.undo_stack) > 1)
        self.actRedo.setEnabled(bool(self.redo_stack))

    def _set_panel(self, name: str, on: bool) -> None:
        self._panels[name] = bool(on)
        if on and name != "bottom":
            self._show_side_panel(name)
        self._focus_vp = False
        self.settings.setValue(f"panel_{name}", "1" if on else "0")
        self._sync_shell()

    def _on_tool_tab_changed(self, idx: int) -> None:
        if idx != TAB_TASKS:
            self._show_side_panel("right")
            self._focus_vp = False
        self.toolRail.set_visible_tabs(None if self.ui_mode == "pro" else SIMPLE_TABS | {idx})
        self._sync_shell()
        self._update_beginner_guide()

    def _recent_files(self) -> list[str]:
        raw = self.settings.value("recent_files") or []
        items = [raw] if isinstance(raw, str) else list(raw)
        return [str(p) for p in items if Path(str(p)).is_file()]

    def _remember_file(self, path: Path) -> None:
        p = str(Path(path).resolve())
        items = [p] + [x for x in self._recent_files() if x.lower() != p.lower()]
        self.settings.setValue("recent_files", items[:8])
        self._refresh_recent()

    def _refresh_recent(self) -> None:
        items = self._recent_files()
        self._homePage.set_recent(items)
        self._recentMenu.clear()
        for p in items:
            a = self._recentMenu.addAction(Path(p).name)
            a.setToolTip(p)
            a.triggered.connect(lambda _=False, s=p: self._open_recent(s))
        if not items:
            self._recentMenu.addAction("Список пока пуст").setEnabled(False)

    def _open_recent(self, path: str) -> None:
        if Path(path).is_file():
            self.open_any_file(path)
        else:
            self._refresh_recent()
            self._say(f"Файл {Path(path).name} не найден: перемещён или удалён.")

    def _open_palette_cmd(self) -> None:
        extra = [
            ("@open", "Открыть файл", "open", "Ctrl+O"), ("@save", "Сохранить модель", "save", "Ctrl+S"), ("@export", "Экспорт в другой формат", "export", "Ctrl+E"),
            ("@primitive", "Создать 3D-примитив", "cube", "Ctrl+N"), ("@theme", "Сменить тему: тёмная или светлая", "sun", ""),
            ("@mode", "Простой или профессиональный режим", "sliders", ""), ("@lang", "Язык интерфейса: Русский / English", "globe", "Ctrl+Shift+L"),
        ]
        pal = CommandPalette(self._recent_commands, extra, self)
        pal.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        # Run after the popup is gone, otherwise a modal tool would open underneath it
        pal.chosen.connect(lambda key: QTimer.singleShot(0, lambda: self._run_command(key)))
        pal.open_over(self)

    # ------------------------------------------------------------------
    # Menus & Toolbar
    # ------------------------------------------------------------------

    def _build_menus_and_toolbar(self) -> None:
        mb = self.menuBar()
        self._model_actions: list[QAction] = []

        def act(menu, text, slot, shortcut="", icon="", model=False):
            a = QAction(text, self)
            if icon:
                a.setIcon(get_icon(icon, size=16))
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            a.triggered.connect(lambda _checked=False: slot())
            menu.addAction(a)
            if model:
                self._model_actions.append(a)
            return a

        mFile = mb.addMenu(tr("menu_file"))
        act(mFile, "Открыть...", self._dlg_open_file, "Ctrl+O", "open")
        self._recentMenu = QMenu("Недавние файлы", self)
        self._recentMenu.setIcon(get_icon("recent", size=16))
        mFile.addMenu(self._recentMenu)
        act(mFile, "Создать 3D-примитив...", self._dlg_create_primitive, "Ctrl+N", "cube")
        mFile.addSeparator()
        act(mFile, "Сохранить модель...", self._dlg_save_mdl, "Ctrl+S", "save", model=True)
        act(mFile, "Экспорт в OBJ, GLB, FBX, STL, SMD...", self._dlg_export_format, "Ctrl+E", "export", model=True)
        mFile.addSeparator()
        act(mFile, "Открыть проект...", self._dlg_open_project)
        act(mFile, "Сохранить проект...", self._dlg_save_project, "Ctrl+Shift+S", model=True)
        mFile.addSeparator()
        act(mFile, "Выход", self.close, "Ctrl+Q")

        mEdit = mb.addMenu(tr("menu_edit"))
        self.actUndo = act(mEdit, "Отменить", self.undo, "Ctrl+Z", "undo")
        self.actRedo = act(mEdit, "Повторить", self.redo, "Ctrl+Y", "redo")

        mView = mb.addMenu(tr("menu_view"))
        self._panel_actions: dict[str, QAction] = {}
        for name, title in (("left", "Панель модели"), ("right", "Панель инструментов"), ("bottom", "Анимация")):
            a = QAction(title, self)
            a.setCheckable(True)
            a.toggled.connect(lambda on, n=name: self._set_panel(n, on))
            mView.addAction(a)
            self._panel_actions[name] = a
        act(mView, "Вернуть панели на место", self._reset_docks)
        act(mView, "Начальный экран", self._toggle_home, "Ctrl+H", "home")
        mView.addSeparator()
        act(mView, "Показать модель целиком", self.viewport.fit_to_model, "R", "target", model=True)
        act(mView, "Только 3D-окно", self._toggle_fullscreen_vp, "F11", "expand", model=True)

        for cid, title, accent in CATEGORIES:
            menu, group = mb.addMenu(title), None
            for cmd in commands_in(cid):
                if group is not None and cmd.group != group:
                    menu.addSeparator()
                group = cmd.group
                a = act(menu, cmd.title, lambda k=cmd.key: self._run_command(k), cmd.shortcut)
                a.setIcon(get_icon(cmd.icon, size=16, accent=accent))
                a.setStatusTip(cmd.desc)

        mSet = mb.addMenu(tr("menu_settings"))
        act(mSet, "Найти инструмент...", self._open_palette_cmd, "Ctrl+K", "search")
        act(mSet, "Все инструменты...", self._open_quick_start_dlg, "F1", "hub")
        mSet.addSeparator()
        self.actSimpleUi = QAction("Простой режим", self)
        self.actSimpleUi.setCheckable(True)
        self.actSimpleUi.setStatusTip("Оставить только основные панели")
        self.actSimpleUi.toggled.connect(lambda on: self._apply_ui_mode("simple" if on else "pro", save=True))
        mSet.addAction(self.actSimpleUi)
        act(mSet, "Сменить тему", self._toggle_theme, "", "sun")
        act(mSet, "Язык интерфейса: Русский / English", self._toggle_lang, "Ctrl+Shift+L", "globe")
        self.actSoftGl = QAction("Совместимость 3D для старых видеокарт", self)
        self.actSoftGl.setCheckable(True)
        self.actSoftGl.setChecked(str(self.settings.value("force_software_gl", False)).strip().lower() in ("1", "true", "yes"))
        self.actSoftGl.triggered.connect(lambda _checked=False: self._toggle_software_gl_pref())
        mSet.addAction(self.actSoftGl)
        mSet.addSeparator()
        act(mSet, "Проверить обновления...", lambda: self._open_presets_updates_dlg(1), "", "refresh")

        # --- One toolbar for both modes ---
        tb = QToolBar("Основная панель")
        tb.setObjectName("HeaderToolBar")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.toggleViewAction().setEnabled(False)
        self.addToolBar(tb)
        self.mainToolBar = tb
        head = AdaptiveRow("bare")
        head.row.setContentsMargins(0, 0, 0, 0)
        head.row.setSpacing(3)
        head.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Preferred)
        self._header = head

        def button(text, icon, tip, slot=None, action=None, accent="gold"):
            b = QToolButton()
            b.setText(text)
            b.setIcon(get_icon(icon, size=17, accent=accent))
            b.setIconSize(QSize(17, 17))
            b.setToolTip(tip)
            b.setAccessibleName(text or tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if text else Qt.ToolButtonStyle.ToolButtonIconOnly)
            if slot is not None:
                b.clicked.connect(lambda _checked=False: slot())
            if action is not None:
                action.changed.connect(lambda: b.setEnabled(action.isEnabled()))
            return b

        def separator():
            line = QFrame()
            line.setFixedSize(1, 22)
            set_qss(line, "background: @border;")
            head.row.addSpacing(4)
            head.row.addWidget(line)
            head.row.addSpacing(4)

        b_open = button("Открыть", "open", "Открыть файл (Ctrl+O). Стрелка справа: недавние файлы", self._dlg_open_file)
        b_open.setProperty("pill", "primary")
        b_open.setIcon(tint_for_primary(b_open.icon()))
        b_open.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        b_open.setMenu(self._recentMenu)
        head.row.addWidget(b_open)
        save_action = next(a for a in self._model_actions if a.shortcut() == QKeySequence("Ctrl+S"))
        head.row.addWidget(button("Сохранить", "save", "Сохранить модель (Ctrl+S)", self._dlg_save_mdl, save_action))
        head.row.addWidget(button("", "undo", "Отменить (Ctrl+Z)", self.undo, self.actUndo))
        head.row.addWidget(button("", "redo", "Повторить (Ctrl+Y)", self.redo, self.actRedo))
        separator()
        for text, key in (
            ("Слои", "overlay_meshes"), ("Пак скинов", "skin_pack"), ("Спрайты", "sprite_studio"),
            ("Карты", "bsp_studio"), ("Звуки", "sound_studio"), ("Сервер", "server_auditor"),
        ):
            cmd = BY_KEY[key]
            head.add_flex(button(text, cmd.icon, f"{cmd.title}. {cmd.desc}", lambda k=key: self._run_command(k), accent=CATEGORY_ACCENT[cmd.cat]))
        # Engineering tools live in one menu, so the captions of the main ones always fit
        self._proButton = button("Ещё", "more", "Проверка, сравнение, UV, WAD и рендер")
        pro_menu = QMenu(self._proButton)
        pro_menu.setToolTipsVisible(True)
        for key in ("validate", "compare", "uv_editor", "wad_manager", "render"):
            cmd = BY_KEY[key]
            act = pro_menu.addAction(get_icon(cmd.icon, size=16, accent=CATEGORY_ACCENT[cmd.cat]), cmd.title)
            act.setToolTip(cmd.desc)
            act.triggered.connect(lambda _checked=False, k=key: self._run_command(k))
            if cmd.needs_model:
                self._model_actions.append(act)
        self._proButton.setMenu(pro_menu)
        self._proButton.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        head.add_flex(self._proButton)
        head.row.addStretch(1)

        b_find = button("Найти инструмент    Ctrl+K", "search", "Поиск по всем инструментам", self._open_palette_cmd)
        b_find.setProperty("pill", "search")
        head.add_flex(b_find)
        head.row.addSpacing(6)
        self._mode_buttons: dict[str, QToolButton] = {}
        for mode, text, tip, seg in (("simple", "Простой", "Только основные панели", "first"), ("pro", "Профи", "Все панели и инженерные вкладки", "last")):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.setCheckable(True)
            b.setProperty("pill", "segment")
            b.setProperty("seg", seg)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _checked=False, m=mode: self._apply_ui_mode(m, save=True))
            self._mode_buttons[mode] = b
            head.row.addWidget(b)
            if seg == "first":
                head.row.addSpacing(-head.row.spacing() * 2 - 1)
        head.row.addSpacing(4)
        self._lang_buttons: dict[str, QToolButton] = {}
        for code, label, seg in (("ru", "RU", "first"), ("en", "EN", "last")):
            lb = QToolButton()
            lb.setText(label)
            lb.setProperty("_i18n_skip", True)
            lb.setToolTip(tr("lang_tooltip"))
            lb.setCheckable(True)
            lb.setProperty("pill", "segment")
            lb.setProperty("seg", seg)
            lb.setCursor(Qt.CursorShape.PointingHandCursor)
            lb.clicked.connect(lambda _checked=False, c=code: self._apply_language(c, save=True))
            self._lang_buttons[code] = lb
            head.row.addWidget(lb)
            if seg == "first":
                head.row.addSpacing(-head.row.spacing() * 2 - 1)
        head.row.addSpacing(4)
        self._themeButton = button("", "sun", "Светлая или тёмная тема", self._toggle_theme)
        head.row.addWidget(self._themeButton)
        tb.addWidget(head)

    # ------------------------------------------------------------------
    # Left Dock: Model Info, Bodygroups, Skin Families, Textures, Scene Tree
    # ------------------------------------------------------------------

    def _build_left_dock(self) -> None:
        self.leftDock = QDockWidget(tr("dock_scene"), self)
        self.leftDock.setObjectName("LeftSceneDock")
        self.leftDock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.leftDock.setTitleBarWidget(DockHeader(tr("dock_scene"), lambda: self._set_panel("left", False)))
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(10)

        # --- Model summary ---
        card = QFrame()
        card.setProperty("panel", "card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(7)
        self.lblModelInfo = QLabel("Модель не открыта")
        self.lblModelInfo.setProperty("role", "h2")
        self.lblModelInfo.setWordWrap(True)
        cl.addWidget(self.lblModelInfo)
        self.lblModelRoleBadge = QLabel("Перетащите .mdl в окно")
        self.lblModelRoleBadge.setProperty("role", "badge")
        self.lblModelRoleBadge.setSizePolicy(QtWidgets.QSizePolicy.Policy.Maximum, QtWidgets.QSizePolicy.Policy.Fixed)
        cl.addWidget(self.lblModelRoleBadge)

        mgrid = QGridLayout()
        mgrid.setHorizontalSpacing(12)
        mgrid.setVerticalSpacing(6)
        metrics = []
        for i, (cap, tip) in enumerate((
            ("Полигоны, всего", "Во всех сабмоделях файла. На экране видна только выбранная, поэтому в углу 3D-окна число меньше"), ("Вершины", "Самая тяжёлая сабмодель. Предел движка: 2048"),
            ("Анимации", "Количество секвенций"), ("Размер", "Размер файла .mdl"),
        )):
            box = QVBoxLayout()
            box.setSpacing(0)
            lc, lv = QLabel(cap), QLabel("–")
            lc.setProperty("role", "caption")
            lv.setProperty("role", "metric")
            lc.setToolTip(tip)
            lv.setToolTip(tip)
            box.addWidget(lc)
            box.addWidget(lv)
            mgrid.addLayout(box, i // 2, i % 2)
            metrics.append(lv)
        self._metricTris, self._metricVerts, self._metricAnims, self._metricSize = metrics
        cl.addLayout(mgrid)
        self.lblLimits = QLabel("")
        self.lblLimits.setProperty("role", "caption")
        self.lblLimits.setWordWrap(True)
        cl.addWidget(self.lblLimits)
        lay.addWidget(card)

        # --- Skins and submodels ---
        gb_bg = QGroupBox("Скины и сабмодели")
        form = QFormLayout(gb_bg)
        self.cbBodyPart, self.cbSubmodel, self.cbSkinFam = QComboBox(), QComboBox(), QComboBox()
        for cap, cb, tip in (
            ("Часть", self.cbBodyPart, "Bodygroup модели"), ("Скин", self.cbSubmodel, "Сабмодель (pev_body)"), ("Цвет", self.cbSkinFam, "Набор текстур (pev_skin)"),
        ):
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(8)
            cb.setToolTip(tip)
            form.addRow(cap, cb)
        self.sbBodyValue = QSpinBox()
        self.sbBodyValue.setRange(0, 0)
        self.sbBodyValue.setToolTip("Общий GoldSrc Body Value (pev_body), как в Half-Life Asset Manager. Переключает все части модели синхронно.")
        self.sbBodyValue.valueChanged.connect(self._on_body_value_changed)
        form.addRow("Body Value", self.sbBodyValue)
        self.chkSyncLinkedBody = QCheckBox("Синхр. связанные части")
        self.chkSyncLinkedBody.setChecked(True)
        self.chkSyncLinkedBody.setToolTip("Автоматически переключать связанные части модели (например Trim0 / Trim1 / Trim2) вместе, как в HLAM.")
        self.chkSyncLinkedBody.setVisible(False)
        form.addRow(self.chkSyncLinkedBody)
        self.cbBodyPart.currentIndexChanged.connect(self._sync_submodel_combo)
        self.cbSubmodel.currentIndexChanged.connect(self._on_submodel_changed)
        self.cbSkinFam.currentIndexChanged.connect(lambda idx: self.viewport.set_skin_family(max(0, idx)))
        btnPackMgr = QPushButton("Пак скинов")
        btnPackMgr.setIcon(get_icon("pack", size=16))
        btnPackMgr.setToolTip("Добавить, заменить или удалить скин в этом .mdl")
        btnPackMgr.clicked.connect(self._open_skin_pack_manager)
        btnExtract = QPushButton("Извлечь")
        btnExtract.setIcon(get_icon("extract", size=16))
        btnExtract.setToolTip("Сохранить выбранный скин отдельным файлом .mdl")
        btnExtract.clicked.connect(self._extract_active_submodel)
        pack_row = QHBoxLayout()
        pack_row.setSpacing(6)
        pack_row.addWidget(btnPackMgr, 1)
        pack_row.addWidget(btnExtract, 1)
        form.addRow(pack_row)
        lay.addWidget(gb_bg)

        # --- Textures ---
        gb_tx = QGroupBox("Текстуры")
        txl = QVBoxLayout(gb_tx)
        txl.setSpacing(6)
        self.listTextures = QListWidget()
        self.listTextures.setMinimumHeight(120)
        self.listTextures.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listTextures.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.listTextures.setIconSize(QSize(28, 28))
        self.listTextures.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.listTextures.customContextMenuRequested.connect(self._on_textures_context_menu)
        self.listTextures.currentRowChanged.connect(self._on_texture_selected)
        self.listTextures.setToolTip("Правая кнопка мыши: экспорт, замена и другие действия")
        txl.addWidget(self.listTextures, 1)
        tx_row = QHBoxLayout()
        tx_row.setSpacing(6)
        for text, tip, slot in (
            ("Сохранить PNG", "Сохранить выбранную текстуру в PNG", self._export_selected_texture_png_quick),
            ("Все в PNG", "Сохранить все текстуры модели в папку", self._export_all_textures_png_quick),
        ):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            tx_row.addWidget(b, 1)
        txl.addLayout(tx_row)
        lay.addWidget(gb_tx, 2)

        # --- Bones, hitboxes, attachments (Pro mode) ---
        self._gb_scene_tree = QGroupBox("Структура модели")
        trl = QVBoxLayout(self._gb_scene_tree)
        self.sceneTree = QTreeWidget()
        self.sceneTree.setMinimumHeight(110)
        self.sceneTree.setHeaderLabels(["Элемент", "Сведения"])
        self.sceneTree.setColumnWidth(0, 150)
        trl.addWidget(self.sceneTree)
        lay.addWidget(self._gb_scene_tree, 1)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_scroll.setWidget(w)
        w.setAutoFillBackground(False)
        left_scroll.viewport().setAutoFillBackground(False)
        self.leftDock.setWidget(left_scroll)
        self.leftDock.setMinimumWidth(LEFT_WIDTH)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.leftDock)

    # ------------------------------------------------------------------
    # Right Dock: Clean Flat Studio Tabs (indices 0..11 preserved 100%)
    # ------------------------------------------------------------------

    def _build_right_dock(self) -> None:
        self.rightDock = QDockWidget(tr("dock_inspector"), self)
        self.rightDock.setObjectName("RightToolsDock")
        self.rightTabs = QTabWidget()
        self.rightTabs.setObjectName("ToolPanels")
        self.rightTabs.setDocumentMode(True)
        self.rightTabs.tabBar().hide()

        def add(widget: QWidget, title: str) -> None:
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            sc.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
            sc.setWidget(widget)
            widget.setAutoFillBackground(False)
            sc.viewport().setAutoFillBackground(False)
            # A long item must not make the whole panel wider than the dock
            for cb in widget.findChildren(QComboBox):
                cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                cb.setMinimumContentsLength(8)
            if widget.layout() is not None:
                widget.layout().setContentsMargins(10, 10, 4, 12)
                widget.layout().setSpacing(10)
            self.rightTabs.addTab(sc, title)

        # Tab indices are part of the internal contract (presets, tests, tips): add new tabs at the end only
        add(self._build_tab_poly(), "Полигоны")
        add(self._build_tab_merge(), "Слияние")
        add(self._build_tab_team(), "Цвет")
        add(self._build_tab_decal(), "Текст")
        add(self._build_tab_paint_uv(), "Кисть")
        add(self._build_tab_geom(), "Геометрия")
        add(self._build_tab_rig_hb(), "Скелет")
        add(self._build_tab_cs16(), "Примерка")
        add(self._build_tab_validator(), "Проверка")
        add(self._build_tab_qc_amxx(), "QC")
        add(self._build_tab_quickstart(), "Задачи")
        add(self._build_tab_overlay_meshes(), "Слои")
        self.rightTabs.setCurrentIndex(TAB_TASKS)

        self.toolRail = NavRail(self.rightTabs, [(i, *TOOL_TABS[i]) for i in TOOL_TAB_ORDER])

        head = QFrame()
        head.setProperty("panel", "header")
        hl = QGridLayout(head)
        hl.setContentsMargins(14, 9, 6, 9)
        hl.setVerticalSpacing(3)
        self.lblToolTitle = QLabel("")
        self.lblToolTitle.setProperty("role", "h2")
        self.lblBeginnerGuide = QLabel("")
        self.lblBeginnerGuide.setProperty("role", "muted")
        self.lblBeginnerGuide.setWordWrap(True)
        hide = QToolButton()
        hide.setIcon(get_icon("close", "text3", 14))
        hide.setToolTip("Скрыть панель. Вернуть её можно в меню «Вид»")
        hide.setAccessibleName("Скрыть панель инструментов")
        hide.clicked.connect(lambda _checked=False: self._set_panel("right", False))
        hl.addWidget(self.lblToolTitle, 0, 0)
        hl.addWidget(hide, 0, 1, Qt.AlignmentFlag.AlignTop)
        hl.addWidget(self.lblBeginnerGuide, 1, 0, 1, 2)
        hl.setColumnStretch(0, 1)

        body = QWidget()
        body.setObjectName("Surface")
        body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(body)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self.toolRail)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(head)
        col.addWidget(self.rightTabs, 1)
        row.addLayout(col, 1)

        self.rightTabs.currentChanged.connect(self._on_tool_tab_changed)
        self.rightDock.setTitleBarWidget(QWidget())
        self.rightDock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.rightDock.setWidget(body)
        self.rightDock.setMinimumWidth(RIGHT_WIDTH)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.rightDock)

    # --- Tab 1: Poly Optimizer (Section 5 + Smart Lossless Attribute-Aware QEM) ---
    def _build_tab_poly(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        gb = QGroupBox("Настройки сжатия")
        f = QFormLayout(gb)
        self.cbPolyMode = QComboBox()
        self.cbPolyMode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cbPolyMode.setMinimumContentsLength(10)
        for k, v in OPTIMIZER_MODES.items():
            self.cbPolyMode.addItem(v["name_ru"], k)
            self.cbPolyMode.setItemData(self.cbPolyMode.count() - 1, v["hint_ru"], Qt.ItemDataRole.ToolTipRole)
        self.cbPolyMode.setCurrentIndex(0)  # Default: Smart Lossless Auto
        self.cbPolyMode.currentIndexChanged.connect(self._on_poly_mode_changed)
        f.addRow("Режим:", self.cbPolyMode)
        self.lblPolyHint = QLabel(OPTIMIZER_MODES["smart_auto"]["hint_ru"])
        self.lblPolyHint.setProperty("role", "muted")
        self.lblPolyHint.setWordWrap(True)
        f.addRow(self.lblPolyHint)

        self.spPolyPct = QSpinBox(); self.spPolyPct.setRange(5, 85); self.spPolyPct.setValue(55); self.spPolyPct.setSuffix("%")
        f.addRow("Убрать не более:", self.spPolyPct)

        self.spPolyTris = QSpinBox(); self.spPolyTris.setRange(0, 60000); self.spPolyTris.setValue(0)
        self.spPolyTris.setSpecialValueText("Подобрать")
        f.addRow("Оставить полигонов:", self.spPolyTris)

        self.spPolyErr = QDoubleSpinBox(); self.spPolyErr.setRange(0.01, 5.0); self.spPolyErr.setValue(0.22); self.spPolyErr.setSingleStep(0.05)
        f.addRow("Погрешность:", self.spPolyErr)

        self.cbPolySub = QComboBox()
        self.cbPolySub.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cbPolySub.setMinimumContentsLength(10)
        self.cbPolySub.addItem("Вся модель", "")
        f.addRow("Сабмодель:", self.cbPolySub)

        self.chkPolyFace = QCheckBox("Беречь лицо и глаза"); self.chkPolyFace.setChecked(True)
        self.chkPolyHands = QCheckBox("Беречь руки и перчатки (v_)"); self.chkPolyHands.setChecked(True)
        self.chkPolyUv = QCheckBox("Беречь UV-швы и надписи"); self.chkPolyUv.setChecked(True)
        self.chkPolyBones = QCheckBox("Беречь стыки костей"); self.chkPolyBones.setChecked(True)
        self.chkPolyGuard = QCheckBox("Остановиться до потери качества"); self.chkPolyGuard.setChecked(True)
        self.chkPolyFastBin = QCheckBox("Без перекомпиляции"); self.chkPolyFastBin.setChecked(True)
        self.chkPolyFastBin.setToolTip("Прямая запись в .mdl: быстрее и сохраняет текстуры, палитры, анимации и хитбоксы")
        f.addRow(self.chkPolyFace); f.addRow(self.chkPolyHands); f.addRow(self.chkPolyUv)
        f.addRow(self.chkPolyBones); f.addRow(self.chkPolyGuard); f.addRow(self.chkPolyFastBin)

        btnRun = QPushButton("Уменьшить полигоны")
        btnRun.setProperty("accent", "sparta")
        btnRun.setMinimumHeight(34)
        btnRun.clicked.connect(self._run_poly_opt)
        f.addRow(btnRun)

        self.btnPolyCompare = QPushButton("Сравнить до и после")
        self.btnPolyCompare.setEnabled(False)
        self.btnPolyCompare.clicked.connect(self._compare_poly_before_after)
        f.addRow(self.btnPolyCompare)

        btnLod = QPushButton("Создать LOD 1–3")
        btnLod.clicked.connect(self._run_generate_lods)
        f.addRow(btnLod)
        lay.addWidget(gb)

        self._poly_before_mdl_path: Path | None = None
        self.txtPolyResult = QPlainTextEdit(); self.txtPolyResult.setReadOnly(True); self.txtPolyResult.setMaximumHeight(165); self.txtPolyResult.setPlaceholderText("Здесь появится результат сжатия")
        lay.addWidget(self.txtPolyResult)
        lay.addStretch(1)
        return w

    def _on_poly_mode_changed(self) -> None:
        mk = str(self.cbPolyMode.currentData() or "smart_auto")
        cfg = OPTIMIZER_MODES.get(mk)
        if not cfg:
            return
        self.lblPolyHint.setText(cfg["hint_ru"])
        self.spPolyPct.setValue(int(round(float(cfg.get("default_reduction", 0.40)) * 100)))
        self.spPolyErr.setValue(float(cfg.get("max_error_limit", 0.22)))

    # --- Tab 2: Multi-Model Merger (Section 6) ---
    def _build_tab_merge(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w)
        gb = QGroupBox("Что объединить")
        vl = QVBoxLayout(gb)

        self.cbMergeMode = QComboBox()
        self.cbMergeMode.addItem("Разные модели (pev_body)", "bodygroups")
        self.cbMergeMode.addItem("Одна модель, разные текстуры (pev_skin)", "skinfamilies")
        self.cbMergeMode.addItem("Смешанный: модели и текстуры", "hybrid")
        vl.addWidget(self.cbMergeMode)

        hb = QHBoxLayout()
        self.edMergeBase = QLineEdit(); self.edMergeBase.setPlaceholderText("Базовая модель: скелет и анимации")
        bCur = QPushButton("Текущая"); bCur.clicked.connect(lambda: self.mdl and self.edMergeBase.setText(str(self.mdl.path)))
        bPick = QPushButton("..."); bPick.clicked.connect(self._pick_merge_base)
        hb.addWidget(self.edMergeBase, 1); hb.addWidget(bCur); hb.addWidget(bPick)
        vl.addLayout(hb)

        hb2 = QHBoxLayout()
        bAdd = QPushButton("Добавить скины"); bAdd.setProperty("accent", "soft"); bAdd.clicked.connect(self._add_merge_skins)
        bAn = QPushButton("Анализ"); bAn.clicked.connect(self._analyze_merge)
        bClr = QPushButton("Очистить"); bClr.clicked.connect(self._clear_merge)
        hb2.addWidget(bAdd); hb2.addWidget(bAn); hb2.addWidget(bClr)
        vl.addLayout(hb2)

        self.listMerge = QListWidget(); self.listMerge.setMaximumHeight(140)
        vl.addWidget(self.listMerge)

        hb_ord = QHBoxLayout()
        bUp = QPushButton("Выше"); bUp.clicked.connect(lambda: self._move_merge_item(-1))
        bDn = QPushButton("Ниже"); bDn.clicked.connect(lambda: self._move_merge_item(1))
        bRm = QPushButton("Удалить"); bRm.clicked.connect(self._remove_merge_item)
        hb_ord.addWidget(bUp); hb_ord.addWidget(bDn); hb_ord.addWidget(bRm)
        vl.addLayout(hb_ord)

        f = QFormLayout()
        self.edMergeBgName = QLineEdit("skin")
        self.cbMergeTexMode = QComboBox()
        self.cbMergeTexMode.addItem("Уложиться в 2 МБ", "auto_fit")
        self.cbMergeTexMode.addItem("Общий атлас", "atlas_smart")
        self.cbMergeTexMode.addItem("Без потерь", "dedup")
        self.cbMergeAtlas = QComboBox()
        for sz in (512, 384, 256): self.cbMergeAtlas.addItem(f"{sz}×{sz}", sz)
        self.cbMergeAtlas.setCurrentIndex(1)
        self.chkMergeHands = QCheckBox("Общие руки v_ для всех скинов"); self.chkMergeHands.setChecked(True)
        self.chkMergeAlign = QCheckBox("Выровнять скины по базовой модели"); self.chkMergeAlign.setChecked(True)
        f.addRow("Имя группы:", self.edMergeBgName)
        f.addRow("Текстуры:", self.cbMergeTexMode)
        f.addRow("Атлас:", self.cbMergeAtlas)
        f.addRow(self.chkMergeHands); f.addRow(self.chkMergeAlign)
        vl.addLayout(f)

        btnMerge = QPushButton("Объединить в один .mdl")
        btnMerge.setProperty("accent", "sparta")
        btnMerge.clicked.connect(self._run_merge)
        vl.addWidget(btnMerge)

        self.txtMergeLog = QPlainTextEdit(); self.txtMergeLog.setReadOnly(True); self.txtMergeLog.setMaximumHeight(140); self.txtMergeLog.setPlaceholderText("Ход объединения")
        vl.addWidget(self.txtMergeLog)
        lay.addWidget(gb)
        lay.addStretch(1)
        return w

    # --- Tab 3: Team Skins (Section 7 — All 10 Presets) ---
    def _build_tab_team(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w)
        gb1 = QGroupBox("Готовые цвета")
        grid = QGridLayout(gb1)
        presets_order = [
            ("t_red", "T Красный", "team_t"), ("ct_blue", "CT Синий", "team_ct"),
            ("vip_gold", "VIP Золотой", ""), ("admin_black", "ADMIN Чёрный", ""),
            ("premium_purple", "PREMIUM Фиолетовый", ""), ("sparta_red_gold", "SPARTA", ""),
            ("camo", "Камуфляж", ""), ("military", "Военный", ""),
            ("metallic", "Металлический", ""), ("custom", "Свой цвет...", ""),
        ]
        for idx, (pk, title, acc) in enumerate(presets_order):
            b = QPushButton(title)
            if acc: b.setProperty("accent", acc)
            b.clicked.connect(lambda _=False, k=pk: self._apply_team_preset(k))
            grid.addWidget(b, idx // 2, idx % 2)
        lay.addWidget(gb1)

        gb2 = QGroupBox("Точная настройка")
        f = QFormLayout(gb2)
        self.cbRcMode = QComboBox()
        for k, lbl in [
            ("smart_team", "С тенями и складками"),
            ("duotone_sparta", "Красно-золотой SPARTA"),
            ("metallic_tint", "Металлический блеск"),
            ("camo_pattern", "Тактический камуфляж"),
            ("hue_shift", "Сдвиг оттенка"),
            ("selective_hue", "Замена выбранного цвета"),
        ]:
            self.cbRcMode.addItem(lbl, k)
        self.cbRcMode.currentIndexChanged.connect(lambda: self._rc_timer.start(80))
        f.addRow("Способ:", self.cbRcMode)

        self.btnRcColor = ColorButton("#D92626"); self.btnRcColor.clicked.connect(self._pick_rc_color)
        f.addRow("Цвет:", self.btnRcColor)

        self.slRcStrength = QSlider(Qt.Orientation.Horizontal); self.slRcStrength.setRange(0, 100); self.slRcStrength.setValue(88)
        self.slRcSat = QSlider(Qt.Orientation.Horizontal); self.slRcSat.setRange(0, 100); self.slRcSat.setValue(86)
        self.slRcBright = QSlider(Qt.Orientation.Horizontal); self.slRcBright.setRange(40, 160); self.slRcBright.setValue(103)
        self.slRcSkin = QSlider(Qt.Orientation.Horizontal); self.slRcSkin.setRange(0, 100); self.slRcSkin.setValue(85)
        self.slRcDark = QSlider(Qt.Orientation.Horizontal); self.slRcDark.setRange(0, 100); self.slRcDark.setValue(25)
        for sl in (self.slRcStrength, self.slRcSat, self.slRcBright, self.slRcSkin, self.slRcDark):
            sl.valueChanged.connect(lambda: self._rc_timer.start(90))
        f.addRow("Сила:", self.slRcStrength)
        f.addRow("Насыщенность:", self.slRcSat)
        f.addRow("Яркость:", self.slRcBright)
        f.addRow("Беречь кожу:", self.slRcSkin)
        f.addRow("Беречь тени:", self.slRcDark)

        self.chkRcDither = QCheckBox("Сглаживать палитру"); self.chkRcFullbright = QCheckBox("Светиться в темноте")
        f.addRow(self.chkRcDither, self.chkRcFullbright)

        self.listRcTex = QListWidget(); self.listRcTex.setMaximumHeight(115)
        self.listRcTex.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listRcTex.itemChanged.connect(lambda: self._rc_timer.start(80))
        f.addRow("Текстуры:", self.listRcTex)

        hb = QHBoxLayout()
        bRst = QPushButton("Сбросить"); bRst.clicked.connect(self._reset_recolor_preview)
        bApp = QPushButton("Применить цвет"); bApp.setProperty("accent", "ok"); bApp.clicked.connect(self._apply_recolor_commit)
        hb.addWidget(bRst); hb.addWidget(bApp)
        f.addRow(hb)
        lay.addWidget(gb2)

        gb3 = QGroupBox("Скины для двух команд")
        vl3 = QVBoxLayout(gb3)
        self.chkTeamOrig = QCheckBox("Оставить исходный цвет как Skin 0"); self.chkTeamOrig.setChecked(True)
        b1 = QPushButton("T и CT в одном файле .mdl")
        b1.setToolTip("Skin 1: T, Skin 2: CT. Переключается через pev_skin"); b1.clicked.connect(self._export_team_single)
        b2 = QPushButton("Два файла: _t.mdl и _ct.mdl")
        b2.clicked.connect(self._export_team_dual)
        bWpnSkin = QPushButton("Скины оружия в стиле CS:GO...")
        bWpnSkin.clicked.connect(self._open_weapon_skin_dlg)
        vl3.addWidget(self.chkTeamOrig); vl3.addWidget(b1); vl3.addWidget(b2); vl3.addWidget(bWpnSkin)
        lay.addWidget(gb3)
        lay.addStretch(1)
        return w

    # --- Tab 4: 3D Text, Ads & Logo Projector (Section 8 — Live Interactive 3D Placement) ---
    def _build_tab_decal(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w)
        lay.setSpacing(6)

        gbPlace = QGroupBox("1. Где разместить")
        vp = QVBoxLayout(gbPlace)

        auto_grid = QGridLayout()
        auto_grid.setSpacing(4)
        for z_idx, (z_lbl, z_tip, z_fn) in enumerate([
            ("👕 Спина", "Автоматически положить ровно по центру спины с авто-размером", lambda: self._auto_place_decal_zone("player_back")),
            ("🛡️ Грудь", "Автоматически положить ровно по центру груди с авто-размером", lambda: self._auto_place_decal_zone("player_chest")),
            ("👕 Спина и грудь", "Положить рекламу ровно на спину и грудь (или оба бока оружия)", self._auto_place_both_zones),
            ("🔫 Оружие", "Автоматически положить ровно вдоль корпуса оружия (не задевая руки)", lambda: self._auto_place_decal_zone("weapon_side_left")),
            ("👤 Плечо", "Компактная нашивка / логотип ровно на плечо модели игрока", lambda: self._auto_place_decal_zone("player_shoulder_r")),
            ("📐 Подобрать размер", "Автоматически подобрать идеальный размер под текущее место на модели", self._auto_fit_current_decal_size),
        ]):
            bz = QPushButton(z_lbl)
            bz.setToolTip(z_tip)
            bz.clicked.connect(z_fn)
            auto_grid.addWidget(bz, z_idx // 2, z_idx % 2)
        vp.addLayout(auto_grid)

        self.chkDecalAutoWrap = QCheckBox("Повторять форму модели")
        self.chkDecalAutoWrap.setChecked(True)
        self.chkDecalAutoWrap.setToolTip("Сглаживает неровные треугольники, держит текст ровно по горизонту и равномерно оборачивает вокруг изогнутой груди/спины/ствола")
        self.chkDecalAutoWrap.toggled.connect(self._schedule_decal_preview)
        vp.addWidget(self.chkDecalAutoWrap)

        self.chkDecalAutoSize = QCheckBox("Подбирать размер по месту")
        self.chkDecalAutoSize.setChecked(True)
        self.chkDecalAutoSize.setToolTip("При клике по модели автоматически подбирает размер надписи под ширину поверхности")
        vp.addWidget(self.chkDecalAutoSize)

        self.btnPlaceDecalMode = QPushButton("Указать место на модели")
        self.btnPlaceDecalMode.clicked.connect(self._arm_decal_click)
        vp.addWidget(self.btnPlaceDecalMode)

        self.lblDecalQuality = QLabel("Выберите место выше или укажите его мышью.")
        self.lblDecalQuality.setWordWrap(True)
        set_qss(self.lblDecalQuality, "color: #9AA7B8; font-size: 11px;")
        vp.addWidget(self.lblDecalQuality)

        # 1-click ad templates
        pr_row = QGridLayout()
        pr_row.setSpacing(4)
        for idx, (pkey, pdata) in enumerate(AD_TEXT_PRESETS.items()):
            bp = QPushButton(pdata["label"])
            bp.setToolTip(f"Быстрый шаблон рекламы: {pdata['text']}")
            bp.clicked.connect(lambda _=False, k=pkey: self._apply_decal_preset(k))
            pr_row.addWidget(bp, idx // 2, idx % 2)
        vp.addLayout(pr_row)

        src_row = QHBoxLayout()
        self.btnDecalModeText = QPushButton("Свой текст")
        self.btnDecalModeText.clicked.connect(self._set_decal_source_text)
        self.btnDecalPickLogo = QPushButton("Логотип PNG...")
        self.btnDecalPickLogo.clicked.connect(self._pick_decal_logo)
        src_row.addWidget(self.btnDecalModeText)
        src_row.addWidget(self.btnDecalPickLogo)
        vp.addLayout(src_row)

        self.lblDecalSource = QLabel("Сейчас: текст")
        self.lblDecalSource.setWordWrap(True)
        set_qss(self.lblDecalSource, "color: #E8C067; font-size: 11px; font-weight: 600;")
        vp.addWidget(self.lblDecalSource)
        lay.addWidget(gbPlace)

        gb = QGroupBox("2. Текст, стиль и подложка")
        f = QFormLayout(gb)
        f.setSpacing(5)

        self.edDecalText = QPlainTextEdit("CS-SPARTA.COM")
        self.edDecalText.setPlaceholderText("Одна или несколько строк")
        self.edDecalText.setMaximumHeight(54)
        self.edDecalText.textChanged.connect(self._schedule_decal_preview)
        f.addRow("Текст:", self.edDecalText)

        self.cbDecalProj = QComboBox()
        self.cbDecalProj.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cbDecalProj.setMinimumContentsLength(14)
        self.cbDecalProj.addItem("3D-проекция", "3d")
        self.cbDecalProj.addItem("По развёртке текстуры", "2d")
        self.cbDecalProj.currentIndexChanged.connect(self._schedule_decal_preview)
        f.addRow("Режим:", self.cbDecalProj)

        self.chkDecalCrossTex = QCheckBox("Переходить на соседние текстуры")
        self.chkDecalCrossTex.setChecked(False)
        self.chkDecalCrossTex.toggled.connect(self._schedule_decal_preview)
        f.addRow(self.chkDecalCrossTex)

        # Live 3D Size slider + spinbox
        sz_row = QHBoxLayout()
        self.slDecalSize = QSlider(Qt.Orientation.Horizontal)
        self.slDecalSize.setRange(15, 450)  # 1.5 .. 45.0 GoldSrc units
        self.slDecalSize.setValue(110)
        self.spDecalWidth3d = QDoubleSpinBox()
        self.spDecalWidth3d.setRange(1.5, 45.0)
        self.spDecalWidth3d.setSingleStep(0.5)
        self.spDecalWidth3d.setValue(11.0)
        self.spDecalWidth3d.setDecimals(1)
        self.slDecalSize.valueChanged.connect(lambda v: (self.spDecalWidth3d.blockSignals(True), self.spDecalWidth3d.setValue(v / 10.0), self.spDecalWidth3d.blockSignals(False), self._schedule_decal_preview()))
        self.spDecalWidth3d.valueChanged.connect(lambda v: (self.slDecalSize.blockSignals(True), self.slDecalSize.setValue(int(round(v * 10))), self.slDecalSize.blockSignals(False), self._schedule_decal_preview()))
        sz_row.addWidget(self.slDecalSize, 1)
        sz_row.addWidget(self.spDecalWidth3d)
        f.addRow("Размер:", sz_row)

        # Live Rotation slider + spinbox
        rot_row = QHBoxLayout()
        self.slDecalRot = QSlider(Qt.Orientation.Horizontal)
        self.slDecalRot.setRange(-180, 180)
        self.slDecalRot.setValue(0)
        self.spDecalRot = QSpinBox()
        self.spDecalRot.setRange(-180, 180)
        self.spDecalRot.setValue(0)
        self.spDecalRot.setSuffix("°")
        self.slDecalRot.valueChanged.connect(lambda v: (self.spDecalRot.blockSignals(True), self.spDecalRot.setValue(v), self.spDecalRot.blockSignals(False), self._schedule_decal_preview()))
        self.spDecalRot.valueChanged.connect(lambda v: (self.slDecalRot.blockSignals(True), self.slDecalRot.setValue(v), self.slDecalRot.blockSignals(False), self._schedule_decal_preview()))
        rot_row.addWidget(self.slDecalRot, 1)
        rot_row.addWidget(self.spDecalRot)
        f.addRow("Поворот:", rot_row)

        self.cbDecalFont = QComboBox()
        for k in AVAILABLE_FONTS:
            self.cbDecalFont.addItem(k)
        self.cbDecalFont.currentIndexChanged.connect(self._schedule_decal_preview)
        f.addRow("Шрифт:", self.cbDecalFont)

        self.cbDecalStyle = QComboBox()
        for k, lbl in [("normal", "Обычный с обводкой"), ("metallic", "Металл"), ("engrave", "Гравировка"), ("relief", "Рельеф"), ("glow", "Неон")]:
            self.cbDecalStyle.addItem(lbl, k)
        self.cbDecalStyle.currentIndexChanged.connect(self._schedule_decal_preview)
        f.addRow("Эффект:", self.cbDecalStyle)

        col_row = QHBoxLayout()
        self.btnDecalColor = ColorButton("#F5C542"); self.btnDecalColor.clicked.connect(self._pick_decal_color)
        self.btnDecalStrokeColor = ColorButton("#111111"); self.btnDecalStrokeColor.clicked.connect(self._pick_decal_stroke_color)
        self.spDecalStroke = QSpinBox(); self.spDecalStroke.setRange(0, 8); self.spDecalStroke.setValue(2); self.spDecalStroke.setSuffix("px")
        self.spDecalStroke.valueChanged.connect(self._schedule_decal_preview)
        col_row.addWidget(self.btnDecalColor); col_row.addWidget(self.btnDecalStrokeColor); col_row.addWidget(self.spDecalStroke)
        f.addRow("Цвета:", col_row)

        self.spDecalSize = QSpinBox(); self.spDecalSize.setRange(10, 128); self.spDecalSize.setValue(40); self.spDecalSize.setSuffix("px")
        self.spDecalSize.setToolTip("Разрешение шрифта штампа (для 2D UV-режима задаёт размер в пикселях)")
        self.spDecalSize.valueChanged.connect(self._schedule_decal_preview)
        self.spDecalOpacity = QSpinBox(); self.spDecalOpacity.setRange(10, 100); self.spDecalOpacity.setValue(100); self.spDecalOpacity.setSuffix("%"); self.spDecalOpacity.setToolTip("Непрозрачность надписи")
        self.spDecalOpacity.valueChanged.connect(self._schedule_decal_preview)
        op_row = QHBoxLayout()
        op_row.addWidget(self.spDecalSize); op_row.addWidget(self.spDecalOpacity)
        f.addRow("Кегль:", op_row)

        self.spDecalCurve = QDoubleSpinBox(); self.spDecalCurve.setRange(-1.0, 1.0); self.spDecalCurve.setSingleStep(0.1); self.spDecalCurve.setValue(0.0)
        self.spDecalCurve.valueChanged.connect(self._schedule_decal_preview)
        f.addRow("Кривизна:", self.spDecalCurve)

        fl_row = QHBoxLayout()
        self.chkDecalShadow = QCheckBox("Тень"); self.chkDecalShadow.setChecked(True); self.chkDecalShadow.toggled.connect(self._schedule_decal_preview)
        self.chkDecalFlipH = QCheckBox("Отразить ↔"); self.chkDecalFlipH.toggled.connect(self._schedule_decal_preview)
        self.chkDecalFlipV = QCheckBox("Отразить ↕"); self.chkDecalFlipV.toggled.connect(self._schedule_decal_preview)
        fl_row.addWidget(self.chkDecalShadow); fl_row.addWidget(self.chkDecalFlipH); fl_row.addWidget(self.chkDecalFlipV)
        f.addRow(fl_row)

        # Readable Ad Banner Plate
        self.chkDecalBg = QCheckBox("Подложка под надписью")
        self.chkDecalBg.toggled.connect(self._schedule_decal_preview)
        f.addRow(self.chkDecalBg)

        bg_row = QHBoxLayout()
        self.btnDecalBgCol = ColorButton("#0E131D"); self.btnDecalBgCol.clicked.connect(self._pick_decal_bg_color)
        self.btnDecalBorderCol = ColorButton("#F5C542"); self.btnDecalBorderCol.clicked.connect(self._pick_decal_border_color)
        self.spDecalBgOp = QSpinBox(); self.spDecalBgOp.setRange(15, 100); self.spDecalBgOp.setValue(82); self.spDecalBgOp.setSuffix("%")
        self.spDecalBgOp.valueChanged.connect(self._schedule_decal_preview)
        bg_row.addWidget(self.btnDecalBgCol); bg_row.addWidget(self.btnDecalBorderCol); bg_row.addWidget(self.spDecalBgOp)
        f.addRow("Фон и рамка:", bg_row)
        lay.addWidget(gb)

        gbMgr = QGroupBox("3. Сохранить в модель")
        vm = QVBoxLayout(gbMgr)
        act_row = QHBoxLayout()
        bPin = QPushButton("Закрепить")
        bPin.setProperty("accent", "soft")
        bPin.setToolTip("Зафиксировать текущую надпись на модели, чтобы разместить следующую на другом участке")
        bPin.clicked.connect(self._commit_current_decal)
        bClrPrev = QPushButton("Убрать")
        bClrPrev.clicked.connect(self._clear_decal_preview)
        act_row.addWidget(bPin, 2); act_row.addWidget(bClrPrev, 1)
        vm.addLayout(act_row)

        self.listPlacedDecals = QListWidget()
        self.listPlacedDecals.setMaximumHeight(80)
        vm.addWidget(self.listPlacedDecals)

        del_row = QHBoxLayout()
        bDelD = QPushButton("Удалить"); bDelD.clicked.connect(self._delete_selected_placed_decal)
        bClrAll = QPushButton("Удалить все"); bClrAll.clicked.connect(self._clear_all_placed_decals)
        del_row.addWidget(bDelD); del_row.addWidget(bClrAll)
        vm.addLayout(del_row)

        bSaveMdl = QPushButton("Нанести на текстуру")
        bSaveMdl.setProperty("accent", "ok")
        bSaveMdl.setToolTip("Мгновенно запекает все надписи в текстуру модели без перекомпиляции")
        bSaveMdl.clicked.connect(self._save_decals_to_mdl)
        vm.addWidget(bSaveMdl)

        bHdSticker = QPushButton("Чёткая наклейка поверх модели")
        bHdSticker.setToolTip("Отдельный меш со своей текстурой 256 px повторяет форму модели. Подходит для зеркальных UV")
        bHdSticker.clicked.connect(self._bake_hd_3d_sticker)
        vm.addWidget(bHdSticker)

        b3dText = QPushButton("Объёмные буквы")
        b3dText.clicked.connect(self._bake_3d_extruded_text)
        vm.addWidget(b3dText)
        lay.addWidget(gbMgr)

        lay.addStretch(1)
        return w

    # --- Tab 5: 3D Texture Paint & UV Editor (Sections 9 & 10) ---
    def _build_tab_paint_uv(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w)
        gb1 = QGroupBox("Рисование по модели")
        f1 = QFormLayout(gb1)

        self.cbPaintTool = QComboBox()
        for k, lbl in [
            ("brush", "Кисть"),
            ("clone", "Заплатка (Alt и клик)"),
            ("eraser", "Ластик"),
            ("fill", "Заливка слоя"),
            ("eyedropper", "Пипетка"),
            ("gradient", "Градиент"),
            ("blur", "Размытие"),
            ("restore", "Восстановить оригинал"),
        ]:
            self.cbPaintTool.addItem(lbl, k)
        self.cbPaintTool.setToolTip("Совет: в режиме «Заплатка / Клон» зажмите Alt+ЛКМ по чистому участку, затем рисуйте ЛКМ поверх чужой рекламы/логотипа.")
        f1.addRow("Инструмент:", self.cbPaintTool)

        self.btnPaintCol = ColorButton("#DA2424"); self.btnPaintCol.clicked.connect(self._pick_paint_color)
        f1.addRow("Цвет кисти:", self.btnPaintCol)

        self.spBrushRad = QSpinBox(); self.spBrushRad.setRange(1, 80); self.spBrushRad.setValue(10); self.spBrushRad.setSuffix(" px")
        self.spBrushHard = QSpinBox(); self.spBrushHard.setRange(5, 100); self.spBrushHard.setValue(65); self.spBrushHard.setSuffix("%")
        self.spBrushOp = QSpinBox(); self.spBrushOp.setRange(5, 100); self.spBrushOp.setValue(90); self.spBrushOp.setSuffix("%")
        f1.addRow("Размер:", self.spBrushRad); f1.addRow("Жёсткость:", self.spBrushHard); f1.addRow("Непрозрачность:", self.spBrushOp)

        self.chkPaintSym = QCheckBox("Рисовать симметрично")
        f1.addRow(self.chkPaintSym)

        bStartPaint = QPushButton("Начать рисовать")
        bStartPaint.setProperty("accent", "soft")
        bStartPaint.clicked.connect(self._activate_paint_mode)
        f1.addRow(bStartPaint)

        self.listLayers = QListWidget(); self.listLayers.setMaximumHeight(90)
        self.listLayers.currentRowChanged.connect(self._on_layer_changed)
        f1.addRow("Слои:", self.listLayers)

        hl = QHBoxLayout()
        bAddL = QPushButton("Добавить"); bAddL.clicked.connect(self._add_paint_layer)
        bDelL = QPushButton("Удалить"); bDelL.clicked.connect(self._del_paint_layer)
        bRstL = QPushButton("Очистить"); bRstL.clicked.connect(self._restore_paint_texture)
        hl.addWidget(bAddL); hl.addWidget(bDelL); hl.addWidget(bRstL)
        f1.addRow(hl)

        bCommitPaint = QPushButton("Сохранить рисунок в модель")
        bCommitPaint.setProperty("accent", "ok")
        bCommitPaint.clicked.connect(self._commit_paint_to_mdl)
        f1.addRow(bCommitPaint)
        lay.addWidget(gb1)

        gb2 = QGroupBox("Выбранная текстура")
        f2 = QFormLayout(gb2)
        self.chkTfFlat = QCheckBox("Без теней"); self.chkTfChrome = QCheckBox("Хром")
        self.chkTfFull = QCheckBox("Светится"); self.chkTfAdd = QCheckBox("Сложение цвета"); self.chkTfMask = QCheckBox("Прозрачность {")
        for c, tip in ((self.chkTfFlat, "Flatshade"), (self.chkTfChrome, "Chrome"), (self.chkTfFull, "Fullbright"), (self.chkTfAdd, "Additive: чёрный цвет невидим"), (self.chkTfMask, "Masked: синий цвет палитры невидим")):
            c.setToolTip(tip)
        f2.addRow(self.chkTfChrome, self.chkTfMask)
        f2.addRow(self.chkTfAdd, self.chkTfFull)
        f2.addRow(self.chkTfFlat)

        bUvEdit = QPushButton("UV-редактор...")
        bUvEdit.clicked.connect(self._open_uv_editor_dlg)
        bPalConv = QPushButton("Палитры 256 цветов...")
        bPalConv.clicked.connect(self._open_palette_dlg)
        bWadMgr = QPushButton("Архивы WAD3...")
        bWadMgr.clicked.connect(self._open_wad_dlg)
        bSaveFl = QPushButton("Записать свойства"); bSaveFl.clicked.connect(self._save_tex_flags)
        bRepTex = QPushButton("Заменить..."); bRepTex.clicked.connect(self._replace_selected_texture)
        bExpTex = QPushButton("Экспорт..."); bExpTex.clicked.connect(self._export_selected_texture)
        bResize = QPushButton("Изменить размер..."); bResize.clicked.connect(self._resize_selected_texture)
        bDedup = QPushButton("Убрать лишние"); bDedup.clicked.connect(self._dedup_textures)
        bUvBox = QPushButton("Развернуть UV"); bUvBox.clicked.connect(self._auto_uv_unwrap)
        bDedup.setToolTip("Удалить дубликаты и неиспользуемые текстуры")
        bUvBox.setToolTip("Автоматическая развёртка выбранной текстуры (Box Unwrap)")
        bSaveFl.setToolTip("Сохранить отмеченные свойства в модель")
        tex_grid = QGridLayout()
        tex_grid.setSpacing(6)
        for i, b in enumerate((bSaveFl, bRepTex, bExpTex, bResize, bDedup, bUvBox, bUvEdit, bPalConv, bWadMgr)):
            tex_grid.addWidget(b, i // 2, i % 2, 1, 2 if i == 8 else 1)
        f2.addRow(tex_grid)
        lay.addWidget(gb2)
        lay.addStretch(1)
        return w

    # --- Tab 6: Geometry Editor (Section 11) ---
    def _build_tab_geom(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w)
        gb1 = QGroupBox("Положение и размер")
        f = QFormLayout(gb1)

        def vec3_row(vals, step=0.5):
            hb = QHBoxLayout()
            sps = []
            for v in vals:
                sp = QDoubleSpinBox(); sp.setRange(-500, 500); sp.setSingleStep(step); sp.setValue(v)
                sp.valueChanged.connect(self._update_live_tr)
                hb.addWidget(sp); sps.append(sp)
            return hb, sps

        h_t, self.spTrT = vec3_row([0, 0, 0], 1.0)
        h_r, self.spTrR = vec3_row([0, 0, 0], 5.0)
        h_s, self.spTrS = vec3_row([1, 1, 1], 0.05)
        f.addRow("Сдвиг:", h_t); f.addRow("Поворот, °:", h_r); f.addRow("Масштаб:", h_s)

        self.cbMirror = QComboBox()
        for k, lbl in [("", "Нет"), ("x", "По X: левша или правша"), ("y", "По Y"), ("z", "По Z")]:
            self.cbMirror.addItem(lbl, k)
        f.addRow("Отражение:", self.cbMirror)

        self.spSnap = QDoubleSpinBox(); self.spSnap.setRange(0.0, 16.0); self.spSnap.setValue(0.0); self.spSnap.setSingleStep(0.5); self.spSnap.setSpecialValueText("Нет")
        f.addRow("Шаг сетки:", self.spSnap)

        self.chkGCenter = QCheckBox("По центру"); self.chkGGround = QCheckBox("На пол")
        self.chkGFlip = QCheckBox("Вывернуть"); self.chkGRecalc = QCheckBox("Сгладить нормали")
        f.addRow(self.chkGCenter, self.chkGGround); f.addRow(self.chkGFlip, self.chkGRecalc)

        bApplyTr = QPushButton("Применить"); bApplyTr.setProperty("accent", "sparta"); bApplyTr.clicked.connect(self._apply_geom_transform)
        f.addRow(bApplyTr)
        lay.addWidget(gb1)

        gb2 = QGroupBox("Правка сетки")
        g2 = QGridLayout(gb2)
        self.spTopoAmt = QDoubleSpinBox(); self.spTopoAmt.setRange(0.01, 20.0); self.spTopoAmt.setValue(0.35); self.spTopoAmt.setSingleStep(0.1)
        g2.addWidget(QLabel("Величина:"), 0, 0); g2.addWidget(self.spTopoAmt, 0, 1)
        ops = [
            ("extrude", "Выдавить"), ("bevel", "Снять фаску"), ("subdivide", "Разбить грани"), ("smooth", "Сгладить"),
            ("merge_verts", "Слить вершины"), ("symmetry_x", "Симметрия по X"), ("fill_holes", "Закрыть дыры"), ("fix_damaged", "Починить сетку"),
            ("duplicate", "Дублировать"), ("delete", "Удалить материал"),
        ]
        for i, (code, title) in enumerate(ops):
            b = QPushButton(title)
            b.clicked.connect(lambda _=False, op=code: self._apply_topo_op(op))
            g2.addWidget(b, 1 + i // 2, i % 2)
        bMeas = QPushButton("Измерить модель"); bMeas.clicked.connect(self._measure_model)
        g2.addWidget(bMeas, 7, 0, 1, 2)
        lay.addWidget(gb2)
        lay.addStretch(1)
        return w

    # --- Tab 7: Skeleton & Hitboxes / Attachments (Sections 12 & 15) ---
    def _build_tab_rig_hb(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w)
        gb1 = QGroupBox("Кости")
        f1 = QFormLayout(gb1)
        self.cbBones = QComboBox()
        f1.addRow("Кость:", self.cbBones)
        self.edBoneName = QLineEdit(); self.edBoneName.setPlaceholderText("Новое имя")
        f1.addRow("Имя:", self.edBoneName)
        hb1 = QHBoxLayout()
        bRen = QPushButton("Переименовать"); bRen.clicked.connect(lambda: self._edit_skeleton("rename"))
        bAdd = QPushButton("Добавить"); bAdd.clicked.connect(lambda: self._edit_skeleton("add"))
        bDel = QPushButton("Удалить"); bDel.clicked.connect(lambda: self._edit_skeleton("delete"))
        hb1.addWidget(bRen); hb1.addWidget(bAdd); hb1.addWidget(bDel)
        f1.addRow(hb1)

        gb2 = QGroupBox("Хитбоксы")
        f2 = QFormLayout(gb2)
        self.chkHbLock = QCheckBox("Защитить от случайных правок"); self.chkHbLock.setChecked(True)
        self.chkHbLock.toggled.connect(lambda v: setattr(self, "hitbox_locked", v))
        f2.addRow(self.chkHbLock)

        self.cbHitbox = QComboBox(); self.cbHitbox.currentIndexChanged.connect(self._sync_hitbox_fields)
        f2.addRow("Хитбокс:", self.cbHitbox)
        self.spHbGroup = QSpinBox(); self.spHbGroup.setRange(0, 8)
        self.spHbGroup.setToolTip("0 общая, 1 голова, 2 грудь, 3 живот, 4 левая рука, 5 правая рука, 6 левая нога, 7 правая нога, 8 щит")
        f2.addRow("Группа:", self.spHbGroup)
        self.edHbMin = QLineEdit(); self.edHbMax = QLineEdit()
        f2.addRow("Угол min:", self.edHbMin); f2.addRow("Угол max:", self.edHbMax)

        # v1.6.0 Feature 6: Live interactive 3D hitbox Center & Size sliders + Ctrl+click picking in 3D!
        hb_c_row = QHBoxLayout()
        self.spHbCenter: list[QDoubleSpinBox] = []
        for _ in range(3):
            sp = QDoubleSpinBox(); sp.setRange(-250.0, 250.0); sp.setSingleStep(0.5); sp.setDecimals(2)
            sp.valueChanged.connect(self._on_hitbox_sliders_changed)
            hb_c_row.addWidget(sp); self.spHbCenter.append(sp)
        f2.addRow("Центр:", hb_c_row)

        hb_s_row = QHBoxLayout()
        self.spHbSize: list[QDoubleSpinBox] = []
        for _ in range(3):
            sp = QDoubleSpinBox(); sp.setRange(0.5, 250.0); sp.setSingleStep(0.5); sp.setDecimals(2); sp.setValue(6.0)
            sp.valueChanged.connect(self._on_hitbox_sliders_changed)
            hb_s_row.addWidget(sp); self.spHbSize.append(sp)
        f2.addRow("Размер:", hb_s_row)

        lblHbTip = QLabel("Включите показ хитбоксов над 3D-окном и выберите нужный мышью: Ctrl и клик.")
        lblHbTip.setWordWrap(True); set_qss(lblHbTip, "color: #9AA7B8; font-size: 11px;")
        f2.addRow(lblHbTip)

        bSaveHb = QPushButton("Сохранить хитбокс"); bSaveHb.setProperty("accent", "soft"); bSaveHb.clicked.connect(self._save_hitbox_patch)
        bCmpHb = QPushButton("Сравнить с эталоном CS 1.6"); bCmpHb.setToolTip("Эталон: sas.mdl из Steam CS 1.6"); bCmpHb.clicked.connect(self._compare_hitboxes_cs16)
        bFairHb = QPushButton("Честность и автоподгонка..."); bFairHb.clicked.connect(self._open_hitbox_fairplay_dlg)
        f2.addRow(bSaveHb); f2.addRow(bCmpHb); f2.addRow(bFairHb)

        # Full CS 1.6 Attachments Editor (CRUD + Live 3D XYZ Crosshair + 3D Click + 5 CS 1.6 Presets)
        gb3 = QGroupBox("Точки крепления, не более 4")
        f3 = QFormLayout(gb3)
        self.cbAttach = QComboBox()
        self.cbAttach.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cbAttach.setMinimumContentsLength(12)
        self.cbAttach.currentIndexChanged.connect(self._sync_attach_fields)
        f3.addRow("Аттач:", self.cbAttach)

        self.edAttName = QLineEdit(); self.edAttName.setPlaceholderText("muzzle, shell, head_hat")
        f3.addRow("Имя:", self.edAttName)

        self.cbAttBone = QComboBox()
        self.cbAttBone.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cbAttBone.setMinimumContentsLength(12)
        self.cbAttBone.currentIndexChanged.connect(self._preview_attach_live)
        f3.addRow("Кость:", self.cbAttBone)

        self.spAttType = QSpinBox(); self.spAttType.setRange(0, 16)
        f3.addRow("Тип:", self.spAttType)

        att_xyz = QHBoxLayout()
        self.spAttOrg: list[QDoubleSpinBox] = []
        for _ in range(3):
            sp = QDoubleSpinBox(); sp.setRange(-500.0, 500.0); sp.setDecimals(2); sp.setSingleStep(0.5)
            sp.valueChanged.connect(self._preview_attach_live)
            att_xyz.addWidget(sp); self.spAttOrg.append(sp)
        f3.addRow("X, Y, Z:", att_xyz)

        row_att_act = QHBoxLayout()
        bSaveAtt = QPushButton("Сохранить"); bSaveAtt.setProperty("accent", "soft"); bSaveAtt.clicked.connect(self._save_attach_patch)
        bAddAtt = QPushButton("Добавить"); bAddAtt.clicked.connect(self._add_attachment)
        bDelAtt = QPushButton("Удалить"); bDelAtt.clicked.connect(self._delete_attachment)
        row_att_act.addWidget(bSaveAtt); row_att_act.addWidget(bAddAtt); row_att_act.addWidget(bDelAtt)
        f3.addRow(row_att_act)

        bPickAtt = QPushButton("Указать место на модели")
        bPickAtt.clicked.connect(self._start_att_click_mode)
        f3.addRow(bPickAtt)

        pr_grid = QGridLayout()
        for pi, (pkey, plbl) in enumerate([
            ("muzzle", "Дуло"),
            ("shell", "Гильзы"),
            ("head_hat", "Голова"),
            ("back_weapon", "Спина"),
            ("right_hand", "Рука"),
        ]):
            bp = QPushButton(plbl)
            bp.clicked.connect(lambda _=False, k=pkey: self._apply_att_preset(k))
            pr_grid.addWidget(bp, pi // 3, pi % 3)
        f3.addRow("Готовые:", pr_grid)
        lay.addWidget(gb3)
        lay.addWidget(gb2)
        lay.addWidget(gb1)
        lay.addStretch(1)
        return w

    # --- Tab 8: Specialized CS 1.6 Wizards (Sections 14, 16 & v1.3.0 Features 1 & 3) ---
    def _build_tab_cs16(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w)

        # Feature 1: Live Player Mannequin & MOVETYPE_FOLLOW Accessory Fitting
        gbMan = QGroupBox("Аксессуар на игроке")
        fm = QFormLayout(gbMan)
        self.chkMannequinShow = QCheckBox("Показать игрока")
        self.chkMannequinShow.toggled.connect(self._toggle_mannequin)
        fm.addRow(self.chkMannequinShow)

        man_row = QHBoxLayout()
        self.cbMannequinPlayer = QComboBox()
        self.cbMannequinPlayer.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cbMannequinPlayer.setMinimumContentsLength(10)
        for p_ref in find_reference_player_models():
            self.cbMannequinPlayer.addItem(p_ref.name, str(p_ref))
        self.cbMannequinPlayer.currentIndexChanged.connect(lambda: self._toggle_mannequin(True) if self.chkMannequinShow.isChecked() else None)
        bPickMan = QPushButton("...")
        bPickMan.setToolTip("Выбрать свой .mdl игрока CS 1.6 для примерки")
        bPickMan.clicked.connect(self._pick_custom_mannequin)
        man_row.addWidget(self.cbMannequinPlayer, 1); man_row.addWidget(bPickMan)
        fm.addRow("Игрок:", man_row)

        self.cbMannequinBone = QComboBox()
        for b_key, b_lbl in MANNEQUIN_BONE_PRESETS:
            self.cbMannequinBone.addItem(b_lbl, b_key)
        self.cbMannequinBone.currentIndexChanged.connect(self._update_mannequin_live)
        fm.addRow("Кость:", self.cbMannequinBone)

        self.cbMannequinPose = QComboBox()
        for pk, pl in [("idle", "Стоит"), ("run", "Бежит"), ("crouch_idle", "Сидит")]:
            self.cbMannequinPose.addItem(pl, pk)
        self.cbMannequinPose.currentIndexChanged.connect(self._update_mannequin_pose)
        fm.addRow("Поза:", self.cbMannequinPose)

        self.slMannequinAlpha = QSlider(Qt.Orientation.Horizontal)
        self.slMannequinAlpha.setRange(20, 100); self.slMannequinAlpha.setValue(82)
        self.slMannequinAlpha.valueChanged.connect(lambda v: self.viewport.set_mannequin_alpha(v / 100.0))
        fm.addRow("Видимость:", self.slMannequinAlpha)

        def _man_vec(vals, lo, hi, step):
            hb = QHBoxLayout()
            out_s = []
            for v in vals:
                sp = QDoubleSpinBox(); sp.setRange(lo, hi); sp.setSingleStep(step); sp.setValue(v)
                sp.valueChanged.connect(self._update_mannequin_live)
                hb.addWidget(sp); out_s.append(sp)
            return hb, out_s

        hm_t, self.spManT = _man_vec([0.0, 0.0, 0.0], -100.0, 100.0, 0.5)
        hm_r, self.spManR = _man_vec([0.0, 0.0, 0.0], -180.0, 180.0, 5.0)
        fm.addRow("Сдвиг:", hm_t); fm.addRow("Поворот, °:", hm_r)
        self.spManScale = QDoubleSpinBox(); self.spManScale.setRange(0.05, 5.0); self.spManScale.setValue(1.0); self.spManScale.setSingleStep(0.05)
        self.spManScale.valueChanged.connect(self._update_mannequin_live)
        fm.addRow("Масштаб:", self.spManScale)

        bBakeMan = QPushButton("Сохранить посадку в .mdl")
        bBakeMan.setToolTip("Модель закрепляется на кости игрока через MOVETYPE_FOLLOW")
        bBakeMan.setProperty("accent", "sparta")
        bBakeMan.clicked.connect(self._bake_mannequin_accessory)
        fm.addRow(bBakeMan)
        lay.addWidget(gbMan)

        # Feature 3: First-Person Viewmodel Master (Crosshair, 4:3/16:9, $origin, LH <-> RH)
        gbVm = QGroupBox("Оружие от первого лица")
        fv = QFormLayout(gbVm)
        row_hud = QHBoxLayout()
        self.chkFpvCrosshair = QCheckBox("Прицел")
        self.chkFpvCrosshair.toggled.connect(lambda v: self._set_vp("show_cs16_crosshair", v))
        self.cbFpvGuide = QComboBox()
        for gk, gl in [("off", "Без рамки"), ("4:3", "Рамка 4:3"), ("16:9", "Рамка 16:9")]:
            self.cbFpvGuide.addItem(gl, gk)
        self.cbFpvGuide.currentIndexChanged.connect(lambda: self._set_vp("fpv_aspect_guide", self.cbFpvGuide.currentData()))
        row_hud.addWidget(self.chkFpvCrosshair); row_hud.addWidget(self.cbFpvGuide)
        fv.addRow(row_hud)

        bFpvEnter = QPushButton("Показать из глаз игрока")
        bFpvEnter.clicked.connect(self._enter_viewmodel_fpv)
        fv.addRow(bFpvEnter)

        row_fov = QHBoxLayout()
        self.cbFpvFov = QComboBox()
        for fv_v, fv_lbl in [(74.0, "74° GoldSrc"), (90.0, "90° CS 1.6"), (105.0, "105° широкий")]:
            self.cbFpvFov.addItem(fv_lbl, fv_v)
        self.cbFpvFov.currentIndexChanged.connect(lambda: self.viewport.set_fpv_fov(float(self.cbFpvFov.currentData() or 74.0)))
        self.chkFpvLeftHand = QCheckBox("В левой руке")
        self.chkFpvLeftHand.setToolTip("Как при cl_righthand 0")
        self.chkFpvLeftHand.toggled.connect(self.viewport.set_fpv_left_hand)
        row_fov.addWidget(self.cbFpvFov, 1); row_fov.addWidget(self.chkFpvLeftHand)
        fv.addRow("Обзор:", row_fov)

        hv_o = QHBoxLayout()
        self.spVmOff: list[QDoubleSpinBox] = []
        for _ in range(3):
            sp = QDoubleSpinBox(); sp.setRange(-40.0, 40.0); sp.setSingleStep(0.25); sp.setValue(0.0)
            sp.valueChanged.connect(self._update_viewmodel_live)
            hv_o.addWidget(sp); self.spVmOff.append(sp)
        fv.addRow("Сдвиг:", hv_o)

        self.spVmYaw = QDoubleSpinBox(); self.spVmYaw.setRange(-180.0, 180.0); self.spVmYaw.setSingleStep(1.0); self.spVmYaw.setValue(0.0)
        self.spVmYaw.valueChanged.connect(self._update_viewmodel_live)
        fv.addRow("Поворот, °:", self.spVmYaw)

        row_vm_act = QHBoxLayout()
        bBakeVm = QPushButton("Сохранить положение")
        bBakeVm.setProperty("accent", "soft")
        bBakeVm.setToolTip("Записать $origin в .mdl")
        bBakeVm.clicked.connect(lambda: self._bake_viewmodel_origin(False))
        bMirrorVm = QPushButton("Отразить руку")
        bMirrorVm.setToolTip("Сделать модель для другой руки")
        bMirrorVm.clicked.connect(lambda: self._bake_viewmodel_origin(True))
        row_vm_act.addWidget(bBakeVm); row_vm_act.addWidget(bMirrorVm)
        fv.addRow(row_vm_act)
        lay.addWidget(gbVm)

        gb1 = QGroupBox("Руки и перчатки")
        f1 = QFormLayout(gb1)
        h1 = QHBoxLayout()
        self.edDonorHands = QLineEdit(); self.edDonorHands.setPlaceholderText("Модель с нужными руками")
        bH = QPushButton("..."); bH.clicked.connect(self._pick_donor_hands)
        h1.addWidget(self.edDonorHands, 1); h1.addWidget(bH)
        f1.addRow("Откуда взять:", h1)
        self.spHandScale = QDoubleSpinBox(); self.spHandScale.setRange(0.2, 3.0); self.spHandScale.setValue(1.0); self.spHandScale.setSingleStep(0.05)
        f1.addRow("Масштаб:", self.spHandScale)
        bSwap = QPushButton("Заменить руки"); bSwap.setProperty("accent", "soft"); bSwap.clicked.connect(self._run_hands_swap)
        f1.addRow(bSwap)
        lay.addWidget(gb1)

        gb2 = QGroupBox("Сравнение и внешние программы")
        grid = QGridLayout(gb2)
        for i, (text, tip, slot) in enumerate((
            ("Поставить рядом...", "Вторая модель рядом с текущей", lambda: self._dlg_compare_model("side_by_side")),
            ("Наложить...", "Вторая модель полупрозрачно поверх текущей", lambda: self._dlg_compare_model("ghost_overlay")),
            ("Убрать сравнение", "Оставить только текущую модель", lambda: self.viewport.set_compare_models([])),
            ("Положить w_ на пол", "Повернуть модель оружия плашмя, Z = 0", self._auto_lay_w_flat),
            ("Открыть в HLMV", "Half-Life Model Viewer", lambda: self._launch_ext("hlmv")),
            ("Открыть в HLAM", "Half-Life Asset Manager", lambda: self._launch_ext("hlam")),
        )):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _checked=False, fn=slot: fn())
            grid.addWidget(b, i // 2, i % 2)
        lay.addWidget(gb2)
        lay.addStretch(1)
        return w

    # --- Tab 9: Smart GoldSrc Validator (Section 18) ---
    def _build_tab_validator(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w)
        gb = QGroupBox("Результат")
        vl = QVBoxLayout(gb)
        self.cbValProfile = QComboBox()
        for k, v in COMPATIBILITY_PROFILES.items():
            self.cbValProfile.addItem(v["name_ru"], k)
        self.cbValProfile.currentIndexChanged.connect(self._refresh_validator)
        vl.addWidget(self.cbValProfile)

        hb = QHBoxLayout()
        bCheck = QPushButton("Проверить"); bCheck.clicked.connect(self._refresh_validator)
        bFix = QPushButton("Исправить"); bFix.setProperty("accent", "ok"); bFix.clicked.connect(self._auto_fix_model)
        hb.addWidget(bCheck); hb.addWidget(bFix)
        vl.addLayout(hb)

        bDoctor = QPushButton("Починить модель...")
        bDoctor.clicked.connect(self._open_mdl_doctor_dlg)

        bDiff = QPushButton("Сравнить два файла...")
        bDiff.clicked.connect(lambda: self._open_mdl_diff_dlg())
        self.listValid = QListWidget()
        self.listValid.setWordWrap(True)
        self.listValid.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        vl.addWidget(self.listValid, 1)
        more = QHBoxLayout()
        more.addWidget(bDoctor)
        more.addWidget(bDiff)
        vl.addLayout(more)
        lay.addWidget(gb, 1)
        return w

    # --- Tab 10: Decompiler, pev_body/pev_skin Builder, QC Compiler & AMXX/ReAPI (Sections 17 & 22) ---
    def _build_tab_qc_amxx(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w)
        lay.setSpacing(6)

        gb1 = QGroupBox("1. Разобрать модель")
        vl1 = QVBoxLayout(gb1)
        row_d1 = QHBoxLayout()
        bDecDir = QPushButton("📂 В папку...")
        bDecDir.setToolTip("Распаковать открытую модель .mdl в выбранную папку (QC, SMD, анимации и BMP)")
        bDecDir.clicked.connect(self._decompile_to_folder)
        bOpenQc = QPushButton("📄 Открыть QC...")
        bOpenQc.setToolTip("Открыть любой существующий .qc файл с диска для редактирования и компиляции в .mdl")
        bOpenQc.clicked.connect(self._open_external_qc)
        row_d1.addWidget(bDecDir); row_d1.addWidget(bOpenQc)
        vl1.addLayout(row_d1)

        row_d2 = QHBoxLayout()
        bDecQuick = QPushButton("⚡ Быстро")
        bDecQuick.setToolTip("Разобрать во временную папку программы")
        bDecQuick.clicked.connect(self._decompile_to_qc)
        bOpenFolder = QPushButton("📁 Папка")
        bOpenFolder.clicked.connect(self._open_qc_folder)
        bReloadQc = QPushButton("🔄 Обновить")
        bReloadQc.clicked.connect(self._reload_qc_from_disk)
        row_d2.addWidget(bDecQuick); row_d2.addWidget(bOpenFolder); row_d2.addWidget(bReloadQc)
        vl1.addLayout(row_d2)

        self.lblQcInfo = QLabel("QC не открыт. Разберите модель или откройте готовый файл .qc")
        self.lblQcInfo.setWordWrap(True)
        set_qss(self.lblQcInfo, "color: #E8C067; font-size: 11px;")
        vl1.addWidget(self.lblQcInfo)
        lay.addWidget(gb1)

        gbAdd = QGroupBox("2. Добавить части и скины")
        vl_add = QVBoxLayout(gbAdd)
        row_b = QHBoxLayout()
        bAddSub = QPushButton("➕ Сабмодель")
        bAddSub.setToolTip("Добавить .smd или .mdl как новую суб-модель ($bodygroup / pev_body) прямо в QC")
        bAddSub.clicked.connect(self._qc_add_submodel)
        bAddBlank = QPushButton("Пустая")
        bAddBlank.setToolTip("Добавить пустую суб-модель 'blank' в $bodygroup (чтобы скрывать часть через pev_body)")
        bAddBlank.clicked.connect(self._qc_add_blank_submodel)
        row_b.addWidget(bAddSub, 3); row_b.addWidget(bAddBlank, 1)
        vl_add.addLayout(row_b)

        bAddSkin = QPushButton("➕ Текстура скина")
        bAddSkin.setToolTip("Добавить новый скин из PNG/BMP/TGA/JPG — автоконвертация в 8-bit GoldSrc BMP и запись в $texturegroup")
        bAddSkin.clicked.connect(self._qc_add_skin_family)
        vl_add.addWidget(bAddSkin)
        lay.addWidget(gbAdd)

        gbComp = QGroupBox("3. Изменить и собрать")
        vl_c = QVBoxLayout(gbComp)
        self.edQc = QPlainTextEdit(); self.edQc.setMinimumHeight(180)
        vl_c.addWidget(self.edQc)

        row_c = QHBoxLayout()
        bComp = QPushButton("Собрать и открыть")
        bComp.setProperty("accent", "ok")
        bComp.setToolTip("Сохранить .qc, скомпилировать в .mdl и сразу открыть результат в 3D-окне")
        bComp.clicked.connect(self._compile_from_qc)
        bCompSave = QPushButton("Собрать в файл...")
        bCompSave.setToolTip("Скомпилировать .qc и сохранить готовый .mdl в выбранную папку")
        bCompSave.clicked.connect(self._compile_qc_save_as)
        row_c.addWidget(bComp); row_c.addWidget(bCompSave)
        vl_c.addLayout(row_c)
        lay.addWidget(gbComp)

        gb2 = QGroupBox("4. Для сервера")
        vl2 = QVBoxLayout(gb2)
        bGenSma = QPushButton("Генератор плагина AMXX...")
        bGenSma.clicked.connect(self._open_amxx_gen_dlg)
        bExpAmxx = QPushButton("Список для плагинов: TXT, JSON, CSV, .inc")
        bExpAmxx.clicked.connect(self._dlg_export_amxx_all)
        bExpTree = QPushButton("Папка cstrike/models и FastDL")
        bExpTree.clicked.connect(self._export_single_server_tree)
        vl2.addWidget(bGenSma); vl2.addWidget(bExpAmxx); vl2.addWidget(bExpTree)
        lay.addWidget(gb2)
        lay.addStretch(1)
        return w

    # ------------------------------------------------------------------
    # Bottom Dock: Animation Timeline + Console Log (Section 13 & 23)
    # ------------------------------------------------------------------

    def _build_bottom_dock(self) -> None:
        self.bottomDock = QDockWidget(tr("dock_timeline"), self)
        self.bottomDock.setObjectName("BottomTimelineDock")
        self.bottomDock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        self.bottomDock.setTitleBarWidget(QWidget())
        w = QWidget()
        w.setObjectName("Surface")
        w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(7)

        bar = AdaptiveRow("bare")
        row1 = bar.row
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(6)
        self.cbSeq = QComboBox()
        self.cbSeq.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cbSeq.setMinimumContentsLength(9)
        self.cbSeq.setMaximumWidth(260)
        self.cbSeq.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.cbSeq.setToolTip("Анимация модели")
        self.cbSeq.currentIndexChanged.connect(self._on_seq_changed)

        def tool(icon: str, tip: str, slot) -> QToolButton:
            b = QToolButton()
            b.setIcon(get_icon(icon, size=16))
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.clicked.connect(lambda _checked=False: slot())
            return b

        self.btnPlay = tool("pause", "Пауза", self._toggle_play)
        self.slFrame = QSlider(Qt.Orientation.Horizontal)
        self.slFrame.setRange(0, 1)
        self.slFrame.setMinimumWidth(80)
        self.slFrame.sliderMoved.connect(self._on_scrub)
        self.lblFrame = QLabel("0 / 0")
        self.lblFrame.setProperty("role", "muted")
        self.lblFrame.setMinimumWidth(58)
        self.lblFrame.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cbSpeed = QComboBox()
        for sp in (0.25, 0.5, 1.0, 1.5, 2.0):
            self.cbSpeed.addItem(f"{sp:g}×", sp)
        self.cbSpeed.setCurrentIndex(2)
        self.cbSpeed.setToolTip("Скорость воспроизведения")
        self.cbSpeed.currentIndexChanged.connect(lambda: setattr(self.viewport, "anim_speed", float(self.cbSpeed.currentData())))
        self.btnToggleTimelineDetails = self._toggle_button("Правка и журнал", "sliders", "Частота кадров, обрезка, события и журнал программы")
        self.btnToggleTimelineDetails.toggled.connect(self._toggle_timeline_details)

        row1.addWidget(self.cbSeq, 1)
        row1.addWidget(tool("prev", "Предыдущий кадр", lambda: self._step_frame(-1)))
        row1.addWidget(self.btnPlay)
        row1.addWidget(tool("next", "Следующий кадр", lambda: self._step_frame(1)))
        row1.addWidget(self.slFrame, 2)
        row1.addWidget(self.lblFrame)
        bar.add_optional(self.cbSpeed)
        bar.add_flex(self.btnToggleTimelineDetails)
        lay.addWidget(bar)

        self.spSeqFps = QDoubleSpinBox()
        self.spSeqFps.setRange(1.0, 200.0)
        self.spSeqFps.setDecimals(1)
        self.spSeqFps.setValue(30.0)
        self.spSeqFps.setSuffix(" к/с")
        self.spSeqFps.setToolTip("Частота кадров анимации")
        self.chkSeqLoop = QCheckBox("Повтор")
        self.chkSeqLoop.setToolTip("Зациклить анимацию (loop)")
        self.spTrimA, self.spTrimB = QSpinBox(), QSpinBox()
        for sp, prefix, tip in ((self.spTrimA, "с ", "Первый кадр после обрезки"), (self.spTrimB, "по ", "Последний кадр после обрезки")):
            sp.setRange(1, 5000)          # counted from 1, like the frame counter next to the timeline
            sp.setPrefix(prefix)
            sp.setToolTip(tip)
        bSaveAnim = QPushButton("Применить")
        bSaveAnim.setToolTip("Записать частоту, повтор и обрезку в модель")
        bSaveAnim.clicked.connect(self._apply_anim_edit)
        self.chkAnimSound = QCheckBox("Звук")
        self.chkAnimSound.setToolTip("Проигрывать звуки WAV (event 5004) вместе с анимацией")
        self.btnSeqEvents = QPushButton("События: 0")
        self.btnSeqEvents.setToolTip("События анимации 5004, 5001 и 5011, прослушивание и замена звуков")
        self.btnSeqEvents.clicked.connect(self._open_seq_events_dlg)
        self._timeline_row2_widget = WrapRow(
            [self.spSeqFps, self.chkSeqLoop, self.spTrimA, self.spTrimB, bSaveAnim], [self.chkAnimSound, self.btnSeqEvents]
        )
        lay.addWidget(self._timeline_row2_widget)

        self.consoleLog = QPlainTextEdit()
        self.consoleLog.setReadOnly(True)
        self.consoleLog.setMinimumHeight(56)
        self.consoleLog.setPlaceholderText("Здесь появятся сообщения программы")
        lay.addWidget(self.consoleLog, 1)

        self.bottomDock.setWidget(w)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.bottomDock)

    def createPopupMenu(self):
        """No stock right-click menu on panels: visibility is controlled from the View menu."""
        return None

    def _say(self, text: str) -> None:
        """Status bar message in the studio tone: no pictograms, no exclamation marks."""
        clean = re.sub(r"!+(?=\s|\)|$)", ".", split_emoji(str(text))[1]).replace(").", ").")
        self.status.showMessage(re.sub(r"\.\)$", ")", clean))

    def on_theme_changed(self) -> None:
        if self.mdl is not None:
            self._refresh_validator()
            self._show_vertex_metric()

    def _show_vertex_metric(self) -> None:
        max_v, _ = self.mdl.max_submodel_vertices()
        self._metricVerts.setText(f"{max_v} / 2048")
        set_qss(self._metricVerts, "color: @red;" if max_v > 2048 else "color: @text;")

    def _show_play_state(self) -> None:
        playing = self.viewport.anim_playing
        self.btnPlay.setIcon(get_icon("pause" if playing else "play", size=16))
        self.btnPlay.setToolTip("Пауза" if playing else "Воспроизвести")

    def _toggle_timeline_details(self, checked: bool = False) -> None:
        show = bool(checked)
        self._timeline_row2_widget.setVisible(show)
        self.consoleLog.setVisible(show)
        w = self.bottomDock.widget()
        w.layout().activate()
        h = w.minimumSizeHint().height()
        # Without details the timeline is exactly one row high; with them the log can be stretched
        self.bottomDock.setMinimumHeight(0 if show else h)
        self.bottomDock.setMaximumHeight(420 if show else h)
        self.resizeDocks([self.bottomDock], [max(h, 170) if show else h], Qt.Orientation.Vertical)

    # ------------------------------------------------------------------
    # Background Runner Helper
    # ------------------------------------------------------------------

    def _run_async(self, title: str, fn, on_ok, *args, **kwargs) -> None:
        self._busy_dlg = QProgressDialog(title, None, 0, 0, self)
        self._busy_dlg.setWindowTitle(APP_NAME)
        self._busy_dlg.setWindowModality(Qt.WindowModality.WindowModal)
        self._busy_dlg.setMinimumDuration(0)
        self._busy_dlg.show()

        self._active_worker = StudioWorker(fn, *args, **kwargs)
        self._active_worker.finishedOk.connect(lambda r: self._finish_async(r, on_ok))
        self._active_worker.failed.connect(self._fail_async)
        self._active_worker.start()

    def _finish_async(self, result: Any, on_ok) -> None:
        if self._busy_dlg:
            self._busy_dlg.close()
            self._busy_dlg = None
        try:
            on_ok(result)
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка", friendly_error(exc))

    def _fail_async(self, err: str) -> None:
        if self._busy_dlg:
            self._busy_dlg.close()
            self._busy_dlg = None
        self._log("ОШИБКА: " + err.splitlines()[0])
        QMessageBox.critical(self, "Ошибка операции", err[:1500])

    # ------------------------------------------------------------------
    # Model Loading, Undo/Redo, Drag & Drop, Project Save/Restore
    # ------------------------------------------------------------------

    def dragEnterEvent(self, e: QDragEnterEvent) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._homePage.set_drop_active(True)

    def dragLeaveEvent(self, e) -> None:
        self._homePage.set_drop_active(False)
        super().dragLeaveEvent(e)

    def dropEvent(self, e: QDropEvent) -> None:
        self._homePage.set_drop_active(False)
        urls = e.mimeData().urls()
        if urls:
            p = urls[0].toLocalFile()
            if p:
                self.open_any_file(p)

    def _dlg_open_file(self) -> None:
        f, _ = QFileDialog.getOpenFileName(
            self,
            "Открыть модель, спрайт, карту .bsp, звук, WAD или проект",
            str(self.mdl.path.parent) if self.mdl else "",
            "Все поддерживаемые (*.mdl *.MDL *.spr *.SPR *.bsp *.BSP *.wav *.WAV *.mp3 *.MP3 *.m4a *.wma *.ogg *.flac *.wad *.WAD *.s3dproj *.smd *.SMD *.qc *.QC *.obj *.fbx *.gltf *.glb *.stl *.dae *.ply);;"
            "CS 1.6 MDL (*.mdl *.MDL);;GoldSrc Sprite (*.spr *.SPR);;Карта CS 1.6 (*.bsp *.BSP);;"
            "Аудио CS 1.6 (*.wav *.mp3 *.m4a *.wma *.ogg *.flac);;GoldSrc WAD3 (*.wad *.WAD);;"
            "SPARTA Project (*.s3dproj);;Все файлы (*.*)",
        )
        if f:
            self.open_any_file(f)

    def _find_main_mdl_for_aux(self, aux_path: Path, is_seqgroup: bool) -> Path | None:
        """Locate the sibling primary .mdl when a user opens *T.mdl or *01.mdl (IDSQ) directly."""
        stem = aux_path.stem
        candidates: list[str] = []
        if is_seqgroup:
            if len(stem) > 2 and stem[-2:].isdigit():
                candidates.append(stem[:-2])
            elif len(stem) > 1 and stem[-1:].isdigit():
                candidates.append(stem[:-1])
        else:
            if len(stem) > 2 and stem.lower().endswith("_t"):
                candidates.append(stem[:-2])
            if len(stem) > 1 and stem.lower().endswith("t"):
                candidates.append(stem[:-1])
        for base_stem in candidates:
            for ext in (aux_path.suffix, ".mdl", ".MDL"):
                cand = aux_path.with_name(base_stem + ext)
                if cand.is_file() and cand.resolve() != aux_path.resolve():
                    if detect_file_format(cand).kind == "goldsrc_mdl":
                        return cand
        return None

    def open_any_file(self, path: str) -> None:
        try:
            p = Path(path)
            suf = p.suffix.lower()
            if suf in (".spr", ".bsp", ".wav", ".mp3", ".m4a", ".wma", ".ogg", ".flac", ".aac", ".wad") and p.is_file():
                self._remember_file(p)
            if suf == ".spr" and p.is_file():
                self._open_spr_dlg(str(p))
                return
            if suf == ".bsp" and p.is_file():
                self._open_bsp_studio_dlg(str(p))
                return
            if suf in (".wav", ".mp3", ".m4a", ".wma", ".ogg", ".flac", ".aac") and p.is_file():
                self._open_sound_studio_dlg(str(p))
                return
            if suf == ".wad" and p.is_file():
                self._open_wad_dlg(str(p))
                return
            det = detect_file_format(p)
            if det.supported and p.is_file():
                self._remember_file(p)
            if det.kind == "s3dproj":
                self._open_project_file(str(p))
                return
            if det.kind == "goldsrc_seqgroup":
                main_cand = self._find_main_mdl_for_aux(p, is_seqgroup=True)
                if main_cand is not None:
                    self._log(f"Файл анимаций {p.name} (IDSQ) — автоматически открыта основная модель {main_cand.name}.")
                    self._load_mdl(main_cand, is_new_source=True)
                    return
                QMessageBox.warning(self, "Вспомогательный файл анимаций", f"{det.description}\n{det.warning}")
                return
            if det.kind == "goldsrc_mdl":
                self._load_mdl(p, is_new_source=True)
                return
            if not det.supported:
                QMessageBox.warning(self, "Неподдерживаемый формат", f"{det.description}\n{det.warning}")
                return
            # Universal import (OBJ/FBX/GLB/GLTF/STL/DAE/PLY/SMD/QC -> CS 1.6 MDL)
            work = self._next_work("import")
            self._run_async(
                f"Импорт {det.description} -> GoldSrc MDL...",
                import_any_format_to_mdl,
                lambda res: self._load_mdl(Path(res["mdl_path"]), is_new_source=True),
                str(p), work,
            )
        except Exception as exc:
            log_p = self._record_error(f"open_any_file({path})", exc)
            extra = f"\n\nЛог ошибки: {log_p}" if log_p else ""
            QMessageBox.critical(self, "Ошибка открытия файла", f"Не удалось открыть файл:\n{path}\n\nПричина: {exc}{extra}")

    def _load_mdl(self, path: Path, is_new_source: bool = False, preserve_camera: bool = False) -> None:
        t0 = time.perf_counter()
        try:
            mdl = parse_mdl(path, decode_animations=True)
        except Exception as exc:
            log_p = self._record_error(f"parse_mdl({path})", exc)
            extra = f"\n\nЖурнал ошибки: {log_p}" if log_p else ""
            QMessageBox.critical(self, "Ошибка открытия MDL", f"{friendly_error(exc)}{extra}")
            return

        # Auto-redirect external texture-only *T.mdl files to their sibling main .mdl
        if mdl.total_triangles() == 0 and len(mdl.textures) > 0:
            main_cand = self._find_main_mdl_for_aux(mdl.path, is_seqgroup=False)
            if main_cand is not None:
                try:
                    main_mdl = parse_mdl(main_cand, decode_animations=True)
                    if main_mdl.total_triangles() > 0:
                        self._log(
                            f"Открыт файл внешних текстур {mdl.path.name} — автоматически загружена основная модель {main_cand.name} (с текстурами из {mdl.path.name})."
                        )
                        mdl = main_mdl
                        path = main_cand
                except Exception:
                    pass

        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        try:
            self.mdl = mdl
            self.setWindowTitle(f"{mdl.path.name} — {APP_NAME}")
            if is_new_source:
                self.viewport.set_ref_hitbox_overlay([])
                self.viewport.selected_hitbox_idx = -1
                self.viewport.preview_hitbox_override = None
                self.undo_stack = [path]
                self.redo_stack = []
                self.project = SpartaProject(source_mdl_path=str(path), current_mdl_path=str(path))
            else:
                if not self.undo_stack or self.undo_stack[-1] != path:
                    self.undo_stack.append(path)
                self.redo_stack.clear()
                self.project.current_mdl_path = str(path)

            # Rebuild per-texture paint canvases & reset transient decal preview state
            self.paint_canvases = {t.index: TexturePaintCanvas(t) for t in mdl.textures}
            self.selected_tex_idx = 0 if mdl.textures else -1
            self._decal_active_hit = None
            self._decal_active_basis = None
            self._decal_preview_texs.clear()
            self._placed_decals.clear()
            self.viewport.preview_decal_hit = None
            self._overlay_layers.clear()
            self._ovl_stop_live_watch()
            self.viewport.clear_overlay_preview_meshes()
            if hasattr(self, "listOvlLayers"):
                self._ovl_refresh_layers_list()
            if hasattr(self, "listPlacedDecals"):
                self._refresh_placed_decals_ui()
            if is_new_source and hasattr(self, "spVmOff"):
                for sp in self.spVmOff:
                    sp.blockSignals(True); sp.setValue(0.0); sp.blockSignals(False)
                self.spVmYaw.blockSignals(True); self.spVmYaw.setValue(0.0); self.spVmYaw.blockSignals(False)

            if hasattr(self, "centerStack"):
                self.centerStack.setCurrentIndex(1)
            self.viewport.set_primary_model(mdl, preserve_camera=preserve_camera)
            self._sync_all_ui_from_mdl()
            self._focus_vp = False
            self._sync_shell()
            self._log(f"Открыта модель {mdl.path.name} ({mdl.total_triangles()} полиг., анимаций: {len(mdl.sequences)}) за {elapsed_ms:.1f} мс")
            if mdl.parse_issues:
                self._log("Замечания парсера: " + " | ".join(mdl.parse_issues[:3]))
            if mdl.total_triangles() == 0:
                if len(mdl.textures) > 0:
                    self._log("ВНИМАНИЕ: файл содержит только текстуры (*T.mdl) без 3D-геометрии — откройте основной .mdl рядом.")
                    QMessageBox.information(
                        self,
                        "Файл внешних текстур (*T.mdl)",
                        f"Файл {mdl.path.name} содержит только текстуры ({len(mdl.textures)} шт.) и 0 полигонов.\n"
                        "Чтобы увидеть 3D-модель, откройте основной файл модели (без буквы T в конце) — текстуры из *T.mdl подключатся автоматически.",
                    )
                else:
                    self._log("ВНИМАНИЕ: в модели 0 треугольников (пустая геометрия).")
            self._say(f"{mdl.path.name} | {mdl.model_role()} | {mdl.file_size / 1024:.1f} КБ")
        except Exception as exc:
            log_p = self._record_error(f"_load_mdl({path})", exc)
            extra = f"\n\nЛог ошибки: {log_p}" if log_p else ""
            QMessageBox.critical(self, "Ошибка отображения MDL", f"Модель прочитана, но произошла ошибка при загрузке в редактор:\n{exc}{extra}")

    def _sync_all_ui_from_mdl(self) -> None:
        m = self.mdl
        if m is None:
            return
        self.lblModelInfo.setText(m.path.name)
        if hasattr(self, "lblModelRoleBadge"):
            self.lblModelRoleBadge.setText(m.model_role())
        if hasattr(self, "_metricTris"):
            self._metricTris.setText(f"{m.total_triangles():,}".replace(",", " "))
            self._show_vertex_metric()
            self._metricAnims.setText(str(len(m.sequences)))
            kb = m.file_size / 1024.0
            self._metricSize.setText(f"{kb / 1024.0:.2f} МБ" if kb >= 1024.0 else f"{kb:.0f} КБ")
        self.lblLimits.setText(
            f"Кости: {len(m.bones)}/128  ·  Текстуры: {len(m.textures)}  ·  Хитбоксы: {len(m.hitboxes)}"
        )

        # Bodyparts
        self.cbBodyPart.blockSignals(True)
        self.cbBodyPart.clear()
        self.cbPolySub.clear(); self.cbPolySub.addItem("Вся модель", "")
        linked_groups = m.find_linked_bodypart_groups()
        linked_map: dict[int, dict[str, Any]] = {}
        for g in linked_groups:
            for idx in g["indices"]:
                linked_map[idx] = g
        for bp in m.bodyparts:
            self.cbBodyPart.addItem(f"{bp.name} ({len(bp.submodels)})", bp.index)
            g = linked_map.get(bp.index)
            bp_tip = f"{bp.name}: {len(bp.submodels)} вар. · base={m.effective_bodypart_base(bp.index)}"
            if g:
                bp_tip += f"\nСвязана с: {', '.join(g['names'])}"
            self.cbBodyPart.setItemData(self.cbBodyPart.count() - 1, bp_tip, Qt.ItemDataRole.ToolTipRole)
            for sm in bp.submodels:
                if sm.name != "blank":
                    self.cbPolySub.addItem(f"{bp.name} / {sm.name} ({sm.numtris} полиг.)", sm.name)
        self.cbBodyPart.blockSignals(False)

        # Body Value (pev_body) + linked parts sync (HLAM parity)
        max_bv = m.max_body_value()
        cur_bv = self.viewport.primary.body_value if self.viewport.primary else 0
        self.sbBodyValue.blockSignals(True)
        self.sbBodyValue.setRange(0, max(0, max_bv))
        self.sbBodyValue.setSuffix(f" / {max_bv}" if max_bv > 0 else "")
        self.sbBodyValue.setValue(min(cur_bv, max_bv))
        self.sbBodyValue.setEnabled(max_bv > 0)
        self.sbBodyValue.blockSignals(False)

        if linked_groups:
            names_preview = " / ".join(linked_groups[0]["names"][:4])
            if len(linked_groups[0]["names"]) > 4:
                names_preview += "…"
            ru_lbl = f"Синхр. ({names_preview})"
            self.chkSyncLinkedBody.setProperty("_i18n_ru_text", ru_lbl)
            self.chkSyncLinkedBody.setText(ru_lbl if get_language() == "ru" else f"Sync ({names_preview})")
            self.chkSyncLinkedBody.setChecked(True)
            self.chkSyncLinkedBody.setVisible(True)
        else:
            self.chkSyncLinkedBody.setVisible(False)

        self._sync_submodel_combo()

        # Skin families
        self.cbSkinFam.blockSignals(True)
        self.cbSkinFam.clear()
        for i in range(max(1, m.numskinfamilies)):
            self.cbSkinFam.addItem(f"Skin {i}", i)
        self.cbSkinFam.blockSignals(False)

        # Textures list + recolor checklist
        self.listTextures.blockSignals(True)
        self.listTextures.clear()
        self.listRcTex.blockSignals(True)
        self.listRcTex.clear()
        auto_sel = set(auto_select_recolor_indices(m, True))
        for t in m.textures:
            icon = QIcon(_make_qpixmap_from_rgba(t.to_rgba_array(), 32))
            cat = classify_texture_region(t.name)
            fl_list = decode_texture_flags(t.flags)
            fl = ", ".join(fl_list)
            short_nm = Path(t.name).stem
            badge_tags = []
            if t.flags & STUDIO_NF_FULLBRIGHT:
                badge_tags.append("FB")
            if t.flags & STUDIO_NF_ADDITIVE:
                badge_tags.append("ADD")
            if t.flags & STUDIO_NF_MASKED:
                badge_tags.append("{M}")
            if t.flags & STUDIO_NF_CHROME:
                badge_tags.append("CHR")
            tag_s = f"  [{' '.join(badge_tags)}]" if badge_tags else ""
            item = QListWidgetItem(icon, f"{short_nm}  ·  {t.width}×{t.height}{tag_s}")
            item.setToolTip(f"[{t.index}] {t.name}\nРазмер: {t.width}×{t.height} px | Зона: {cat}" + (f"\nФлаги: {fl}" if fl else ""))
            self.listTextures.addItem(item)

            rc_it = QListWidgetItem(f"[{t.index}] {t.name} ({cat})")
            rc_it.setFlags(rc_it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            rc_it.setCheckState(Qt.CheckState.Checked if t.index in auto_sel else Qt.CheckState.Unchecked)
            rc_it.setData(Qt.ItemDataRole.UserRole, t.index)
            self.listRcTex.addItem(rc_it)
        self.listTextures.blockSignals(False)
        self.listRcTex.blockSignals(False)
        if m.textures:
            self.listTextures.setCurrentRow(0)
            self._on_texture_selected(0)

        # Scene tree (Bones, Hitboxes, Attachments)
        self.sceneTree.clear()
        n_b = QTreeWidgetItem(self.sceneTree, [f"Кости ({len(m.bones)})", ""])
        self.cbBones.clear()
        self.cbAttBone.blockSignals(True); self.cbAttBone.clear()
        for b in m.bones:
            QTreeWidgetItem(n_b, [f"[{b.index}] {b.name}", f"parent={b.parent}"])
            self.cbBones.addItem(f"[{b.index}] {b.name}", b.index)
            self.cbAttBone.addItem(f"[{b.index}] {b.name}", b.index)
        self.cbAttBone.blockSignals(False)

        n_hb = QTreeWidgetItem(self.sceneTree, [f"Хитбоксы ({len(m.hitboxes)})", ""])
        self.cbHitbox.blockSignals(True); self.cbHitbox.clear()
        for hb in m.hitboxes:
            bname = m.bones[hb.bone].name if 0 <= hb.bone < len(m.bones) else str(hb.bone)
            QTreeWidgetItem(n_hb, [f"#{hb.index} grp={hb.group}", bname])
            self.cbHitbox.addItem(f"#{hb.index} grp={hb.group} ({bname})", hb.index)
        self.cbHitbox.blockSignals(False)
        self._sync_hitbox_fields()

        n_at = QTreeWidgetItem(self.sceneTree, [f"Attachments ({len(m.attachments)})", ""])
        self.cbAttach.blockSignals(True); self.cbAttach.clear()
        for att in m.attachments:
            bname = m.bones[att.bone].name if 0 <= att.bone < len(m.bones) else str(att.bone)
            QTreeWidgetItem(n_at, [f"#{att.index} {att.name}", bname])
            self.cbAttach.addItem(f"#{att.index} {att.name} ({bname})", att.index)
        self.cbAttach.blockSignals(False)
        self._sync_attach_fields()

        # Sequences timeline (respect smart standing pose auto-picked by viewport)
        self.cbSeq.blockSignals(True)
        self.cbSeq.clear()
        for seq in m.sequences:
            self.cbSeq.addItem(f"[{seq.index}] {seq.label}", seq.index)
        init_seq = self.viewport.primary.selected_seq if self.viewport.primary else 0
        if 0 <= init_seq < self.cbSeq.count():
            self.cbSeq.setCurrentIndex(init_seq)
        self.cbSeq.blockSignals(False)
        self._on_seq_changed(init_seq)

        # Auto-select Half-Life 1 (valve/) vs Steam CS 1.6 (cstrike/) profile when opening a model from either mod
        try:
            from sparta_studio.core.v36_hl1_profiles import resolve_profile_for_path
            cur_p = str(self.cbValProfile.currentData() or "steam_cs16")
            if cur_p in ("steam_cs16", "hl1_valve"):
                auto_p = resolve_profile_for_path(m.path, fallback=cur_p)
                if auto_p != cur_p:
                    pi = self.cbValProfile.findData(auto_p)
                    if pi >= 0:
                        self.cbValProfile.blockSignals(True)
                        self.cbValProfile.setCurrentIndex(pi)
                        self.cbValProfile.blockSignals(False)
        except Exception:
            pass

        self._refresh_validator()
        self._refresh_baked_mesh_layers_ui()
        self._update_beginner_guide()

    def _sync_submodel_combo(self) -> None:
        if not self.mdl:
            return
        bp_idx = self.cbBodyPart.currentIndex()
        if not (0 <= bp_idx < len(self.mdl.bodyparts)):
            return
        bp = self.mdl.bodyparts[bp_idx]
        self.cbSubmodel.blockSignals(True)
        self.cbSubmodel.clear()
        for sm in bp.submodels:
            self.cbSubmodel.addItem(f"{sm.index}. {sm.name}, {sm.numtris} полиг.", sm.index)
            self.cbSubmodel.setItemData(self.cbSubmodel.count() - 1, f"{sm.name}: {sm.numtris} полигонов, {sm.numverts} вершин", Qt.ItemDataRole.ToolTipRole)
        cur = self.viewport.primary.selected_body[bp_idx] if self.viewport.primary else 0
        self.cbSubmodel.setCurrentIndex(min(cur, max(0, len(bp.submodels) - 1)))
        self.cbSubmodel.blockSignals(False)

    def _sync_body_value_spin(self) -> None:
        if not self.mdl or not self.viewport.primary:
            return
        bv = int(self.viewport.primary.body_value)
        self.sbBodyValue.blockSignals(True)
        self.sbBodyValue.setValue(max(self.sbBodyValue.minimum(), min(bv, self.sbBodyValue.maximum())))
        self.sbBodyValue.blockSignals(False)

    def _on_submodel_changed(self, sm_idx: int) -> None:
        bp_idx = self.cbBodyPart.currentIndex()
        if sm_idx >= 0 and bp_idx >= 0:
            sync_linked = bool(self.chkSyncLinkedBody.isChecked()) if not self.chkSyncLinkedBody.isHidden() else True
            self.viewport.set_body_submodel(bp_idx, sm_idx, sync_linked=sync_linked)
            self._sync_body_value_spin()
            self._refresh_baked_mesh_layers_ui()

    def _on_body_value_changed(self, body_val: int) -> None:
        if not self.mdl or not self.viewport.primary:
            return
        self.viewport.set_body_value(body_val)
        self._sync_submodel_combo()
        self._refresh_baked_mesh_layers_ui()

    def _on_texture_selected(self, row: int) -> None:
        if not self.mdl or not (0 <= row < len(self.mdl.textures)):
            return
        self.selected_tex_idx = row
        t = self.mdl.textures[row]
        self.chkTfFlat.setChecked(bool(t.flags & STUDIO_NF_FLATSHADE))
        self.chkTfChrome.setChecked(bool(t.flags & STUDIO_NF_CHROME))
        self.chkTfFull.setChecked(bool(t.flags & STUDIO_NF_FULLBRIGHT))
        self.chkTfAdd.setChecked(bool(t.flags & STUDIO_NF_ADDITIVE))
        self.chkTfMask.setChecked(bool(t.flags & STUDIO_NF_MASKED))
        self._refresh_paint_layers_ui()

    def undo(self) -> None:
        if len(self.undo_stack) <= 1:
            return
        cur = self.undo_stack.pop()
        redo = self.redo_stack + [cur]
        self._load_mdl(self.undo_stack[-1], is_new_source=False, preserve_camera=True)
        # Keep undo stack exact without re-appending
        if len(self.undo_stack) >= 2 and self.undo_stack[-1] == self.undo_stack[-2]:
            self.undo_stack.pop()
        self.redo_stack = redo          # loading a model clears the redo history
        self._refresh_undo_state()
        self._log("Отменено последнее изменение.")

    def redo(self) -> None:
        if not self.redo_stack:
            return
        *redo, nxt = self.redo_stack
        self.undo_stack.append(nxt)
        self._load_mdl(nxt, is_new_source=False, preserve_camera=True)
        self.redo_stack = redo
        self._refresh_undo_state()
        self._log("Возвращено отменённое изменение.")

    # ------------------------------------------------------------------
    # Save / Export / Project (.s3dproj) / Crash Recovery
    # ------------------------------------------------------------------

    def _dlg_save_mdl(self) -> None:
        if not self.mdl:
            return
        rep = validate_mdl(self.mdl, self.cbValProfile.currentData())
        if rep.export_blocked:
            QMessageBox.critical(
                self, "Экспорт заблокирован валидатором",
                "В модели обнаружены критические ошибки:\n" + "\n".join(f.message for f in rep.errors[:5]),
            )
            return
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить CS 1.6 MDL", self.mdl.path.name, "CS 1.6 MDL (*.mdl)")
        if not p:
            return
        safe_copy_atomic(self.mdl.path, p, create_backup=True)
        if self.mdl.t_mdl_path and self.mdl.t_mdl_path.is_file():
            safe_copy_atomic(self.mdl.t_mdl_path, Path(p).with_name(Path(p).stem + "T.mdl"), create_backup=True)
        self._log(f"Сохранено: {p}")
        QMessageBox.information(self, "Сохранено", f"Модель успешно сохранена:\n{p}")

    def _dlg_export_format(self) -> None:
        if not self.mdl:
            return
        p, _ = QFileDialog.getSaveFileName(
            self, "Экспорт модели",
            f"{self.mdl.path.stem}.glb",
            "GLB (*.glb);;OBJ (*.obj);;DAE Collada (*.dae);;STL (*.stl);;PLY (*.ply);;FBX (*.fbx);;SMD (*.smd);;QC (*.qc);;MDL (*.mdl)",
        )
        if not p:
            return
        body = self.viewport.primary.selected_body if self.viewport.primary else None
        skin = self.viewport.primary.selected_skin if self.viewport.primary else 0
        seq = self.viewport.primary.selected_seq if self.viewport.primary else 0
        frm = int(self.viewport.primary.anim_frame) if self.viewport.primary else 0
        self._run_async(
            f"Экспорт в {Path(p).suffix}...",
            export_mdl_to_format,
            lambda dst: QMessageBox.information(self, "Экспорт завершён", f"Файл сохранён:\n{dst}"),
            self.mdl, p, body, skin, seq, frm,
        )

    def _dlg_save_project(self) -> None:
        if not self.mdl:
            return
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить проект SPARTA", f"{self.mdl.path.stem}.s3dproj", "SPARTA Project (*.s3dproj)")
        if not p:
            return
        self.project.paint_layers = [lyr for cv in self.paint_canvases.values() for lyr in cv.layers]
        thumb = self.viewport.capture_rgba_pil(transparent_bg=False, hide_grid=True)
        saved = save_project(self.project, p, thumbnail=thumb)
        self._log(f"Проект сохранён: {saved}")
        QMessageBox.information(self, "Проект сохранён", f"Редактируемый проект со слоями сохранён:\n{saved}")

    def _dlg_open_project(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Открыть проект SPARTA", "", "SPARTA Project (*.s3dproj)")
        if p:
            self._open_project_file(p)

    def _open_project_file(self, p: str) -> None:
        try:
            proj = load_project(p, self._next_work("proj_open"))
            self.project = proj
            if proj.current_mdl_path and Path(proj.current_mdl_path).is_file():
                self._load_mdl(Path(proj.current_mdl_path), is_new_source=True)
                # Restore saved paint layers into canvases
                for lyr in proj.paint_layers:
                    if lyr.tex_idx in self.paint_canvases:
                        self.paint_canvases[lyr.tex_idx].layers.append(lyr)
                        self.viewport.update_primary_texture_rgba(lyr.tex_idx, self.paint_canvases[lyr.tex_idx].composite_rgba())
                self._refresh_paint_layers_ui()
            self._log(f"Открыт проект {Path(p).name} (слоёв: {len(proj.paint_layers)})")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка открытия проекта", friendly_error(exc))

    def _do_autosave(self) -> None:
        if self.mdl:
            try:
                self.project.paint_layers = [lyr for cv in self.paint_canvases.values() for lyr in cv.layers]
                write_autosave(self.project)
            except Exception:
                pass

    def _check_crash_recovery(self) -> None:
        rec = find_crash_recovery()
        if rec:
            ans = QMessageBox.question(self, "Восстановление сессии", "Обнаружено автосохранение прошлой сессии. Восстановить?")
            if ans == QMessageBox.StandardButton.Yes:
                self._open_project_file(str(rec))
            clear_crash_recovery()

    def closeEvent(self, event) -> None:
        # Stop all periodic timers cleanly before teardown
        for tname in ("_decal_timer", "_rc_timer", "_ovl_preview_timer", "_ovl_watch_timer", "_autosave_timer"):
            tm = getattr(self, tname, None)
            if tm is not None and hasattr(tm, "stop"):
                try:
                    tm.stop()
                except Exception:
                    pass
        if getattr(self, "viewport", None) is not None:
            vt = getattr(self.viewport, "_timer", None)
            if vt is not None:
                try:
                    vt.stop()
                except Exception:
                    pass
        # Wait gracefully for any running async worker so Qt never aborts on a destroyed QThread
        w = getattr(self, "_active_worker", None)
        if w is not None and hasattr(w, "isRunning") and w.isRunning():
            try:
                w.wait(2500)
            except Exception:
                pass
        self.settings.setValue("geometry_v2", self.saveGeometry())
        self.settings.setValue("windowState_v3", self.saveState())
        self.settings.setValue("maximized_v2", self.isMaximized())
        clear_crash_recovery()
        super().closeEvent(event)

    def _restore_workspace(self) -> None:
        g = self.settings.value("geometry_v2")
        s = self.settings.value("windowState_v3")
        if isinstance(g, QByteArray):
            self.restoreGeometry(g)
        if isinstance(s, QByteArray):
            self.restoreState(s)
        self._ensure_fits_screen()

    def _start_mode(self, key: str) -> None:
        """Select what the left mouse button does in the 3D view."""
        self.cbInteract.setCurrentIndex(max(0, self.cbInteract.findData(key)))

    def _toggle_home(self) -> None:
        if self.mdl is None:
            return
        if self.centerStack.currentIndex() == 1:
            # The home screen is shown clean; the open tool comes back together with the model
            self._tab_before_home = self.rightTabs.currentIndex()
            self.centerStack.setCurrentIndex(0)
            self.rightTabs.setCurrentIndex(TAB_TASKS)
        else:
            panels = dict(self._panels)
            self.centerStack.setCurrentIndex(1)
            if self.rightTabs.currentIndex() == TAB_TASKS:
                self.rightTabs.setCurrentIndex(getattr(self, "_tab_before_home", TAB_TASKS))
                self._panels = panels
        self._sync_shell()

    def _ensure_fits_screen(self) -> None:
        scr = self.screen() or QApplication.primaryScreen()
        if scr is None:
            return
        avail = scr.availableGeometry()
        # Clamp normal geometry strictly inside the monitor so titlebar buttons (_ □ X) are NEVER off-screen
        fg = self.frameGeometry()
        if fg.width() > avail.width() or fg.height() > avail.height() or fg.right() > avail.right() or fg.left() < avail.left() or fg.top() < avail.top():
            w = min(max(960, self.minimumSizeHint().width()), avail.width() - 24)
            h = min(max(640, self.minimumSizeHint().height()), avail.height() - 40)
            self.resize(w, h)
            x = avail.left() + max(0, (avail.width() - w) // 2)
            y = avail.top() + max(0, (avail.height() - h) // 2)
            self.move(x, y)

    def show_fitted(self) -> None:
        """Show window safely fitted inside the screen; maximize by default so all controls and _ □ X buttons are visible."""
        saved_max = self.settings.value("maximized_v2")
        self._ensure_fits_screen()
        sync_title_bar(self)
        if saved_max is None or str(saved_max).lower() in ("true", "1"):
            self.showMaximized()
        else:
            self.show()
            self._ensure_fits_screen()
        QTimer.singleShot(60, lambda: self.resizeDocks([self.leftDock, self.rightDock], [LEFT_WIDTH, RIGHT_WIDTH], Qt.Orientation.Horizontal))

    def _reset_docks(self) -> None:
        self._panels.update(left=True, right=True, bottom=True)
        self._show_side_panel("right")
        self._focus_vp = False
        for name in self._panels:
            self.settings.setValue(f"panel_{name}", "1")
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.leftDock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.rightDock)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.bottomDock)
        self._sync_shell()
        self.resizeDocks([self.leftDock, self.rightDock], [LEFT_WIDTH, RIGHT_WIDTH], Qt.Orientation.Horizontal)

    def _apply_theme(self, theme: str) -> None:
        self.theme_name = theme
        self.settings.setValue("theme", theme)
        apply_theme(QApplication.instance(), theme)
        self._themeButton.setIcon(get_icon("sun" if theme == "dark" else "moon", size=17))

    def _toggle_theme(self) -> None:
        self._apply_theme("light" if self.theme_name == "dark" else "dark")

    def _apply_language(self, lang: str, save: bool = True) -> None:
        code = "en" if str(lang).lower().startswith("en") else "ru"
        set_language(code)
        if save:
            self.settings.setValue("lang", code)
        for c, btn in getattr(self, "_lang_buttons", {}).items():
            btn.setChecked(c == code)
            btn.setToolTip(tr("lang_tooltip"))
        if hasattr(self, "_homePage"):
            self._homePage.sync_language(code)
        apply_language_to_widget(self)
        if hasattr(self, "_header"):
            self._header.refit()
        if save:
            self._say(tr("lang_switched"))

    def _toggle_lang(self) -> None:
        self._apply_language("en" if get_language() == "ru" else "ru", save=True)

    def _toggle_software_gl_pref(self) -> None:
        on = bool(self.actSoftGl.isChecked())
        self.settings.setValue("force_software_gl", on)
        QMessageBox.information(
            self,
            "Режим совместимости 3D (OpenGL)",
            f"Программный OpenGL (Mesa LLVMpipe): {'ВКЛЮЧЁН' if on else 'ВЫКЛЮЧЕН (авто)'}.\n\n"
            "Перезапустите программу, чтобы новый режим OpenGL вступил в силу.",
        )

    # ------------------------------------------------------------------
    # Viewport Signals (Stats, Raycast Pick, 3D Painting)
    # ------------------------------------------------------------------

    def _on_vp_stats(self, st: dict[str, Any]) -> None:
        ram_mb = psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
        gpu = st["gpu"].replace("(TM)", "").replace("(R)", "").replace("NVIDIA ", "").replace("AMD ", "").split("(")[0].strip()
        tris = f"{st['active_tris']:,}".replace(",", " ")
        self.lblVpHud.setText(f"{st['fps']} FPS  ·  на экране {tris} полиг.  ·  {ram_mb:.0f} МБ  ·  {gpu[:26]}")
        if not self.slFrame.isSliderDown():
            self.slFrame.setMaximum(max(0, st["total_frames"] - 1))
            self.slFrame.setValue(st["frame"])
        self.lblFrame.setText(f"{st['frame'] + 1} / {st['total_frames']}")

    def _on_surface_picked(self, hit: RayHit) -> None:
        self.last_hit = hit
        if self.mdl and 0 <= hit.tex_idx < len(self.mdl.textures):
            self.listTextures.setCurrentRow(hit.tex_idx)
            tname = self.mdl.textures[hit.tex_idx].name
            self._say(f"Выбрана поверхность: tex={tname} UV=({hit.uv[0]:.3f}, {hit.uv[1]:.3f}) tri=#{hit.tri_idx}")
            if self.viewport.interaction_mode == "place_decal":
                first_click = self._decal_active_hit is None
                self._on_decal_drag(hit, auto_size=(first_click and self.chkDecalAutoSize.isChecked()))
            elif self.viewport.interaction_mode == "place_att":
                self._place_att_at_hit(hit)
                self.cbInteract.setCurrentIndex(0)

    def _on_decal_drag(self, hit: RayHit, auto_size: bool = False) -> None:
        if not self.mdl:
            return
        self.last_hit = hit
        self._decal_active_hit = hit
        self._decal_active_basis = self.viewport.get_camera_basis()
        self.viewport.preview_decal_hit = (hit.world_pos.copy(), hit.world_norm.copy())
        if auto_size:
            self._auto_fit_current_decal_size(update_preview=False)
        self._update_decal_live_preview()

    def _on_paint_stroke(self, hit: RayHit, is_new: bool) -> None:
        if not self.mdl or hit.tex_idx not in self.paint_canvases:
            return
        cv = self.paint_canvases[hit.tex_idx]
        tool = self.cbPaintTool.currentData()
        if tool == "eyedropper":
            r, g, b = cv.pick_color_at_uv(hit.uv[0], hit.uv[1])
            self._paint_color = QColor(r, g, b, int(self.spBrushOp.value() * 2.55))
            self.btnPaintCol.setText(self._paint_color.name().upper())
            return
        col = (self._paint_color.red(), self._paint_color.green(), self._paint_color.blue(), int(self.spBrushOp.value() * 2.55))
        comp = cv.paint_at_uv(
            hit.uv[0], hit.uv[1], tool=tool, color_rgba=col,
            radius=self.spBrushRad.value(), hardness=self.spBrushHard.value() / 100.0,
            symmetry_x=self.chkPaintSym.isChecked(), is_new_stroke=is_new,
        )
        self.viewport.update_primary_texture_rgba(hit.tex_idx, comp)

    def _on_clone_source_picked(self, hit: RayHit) -> None:
        """v1.3.0 Feature 5: Alt+LMB in 3D paint sets the clone stamp source patch."""
        if not self.mdl or hit.tex_idx not in self.paint_canvases:
            return
        cv = self.paint_canvases[hit.tex_idx]
        cv.set_clone_source_uv(hit.uv[0], hit.uv[1])
        idx_clone = self.cbPaintTool.findData("clone")
        if idx_clone >= 0:
            self.cbPaintTool.setCurrentIndex(idx_clone)
        tname = self.mdl.textures[hit.tex_idx].name if 0 <= hit.tex_idx < len(self.mdl.textures) else f"#{hit.tex_idx}"
        self._say(
            f"Источник Заплатки/Клона задан на {tname} UV=({hit.uv[0]:.3f}, {hit.uv[1]:.3f}) — рисуйте ЛКМ по рекламе/логотипу."
        )
        self._log(f"Заплатка/Клон: источник на {tname} UV=({hit.uv[0]:.3f}, {hit.uv[1]:.3f})")

    def _on_anim_frame_sound(self, seq_idx: int, frame_idx: int) -> None:
        """v1.3.0 Feature 2: Play CS 1.6 WAV events synchronized with timeline frames."""
        if not self.mdl or not getattr(self, "chkAnimSound", None) or not self.chkAnimSound.isChecked():
            return
        if not (0 <= seq_idx < len(self.mdl.sequences)):
            return
        seq = self.mdl.sequences[seq_idx]
        for ev in seq.events:
            if ev.frame == frame_idx and ev.event in (5004, 1004) and ev.options:
                wav = find_cs16_sound_file(ev.options, self.mdl.path)
                if wav is not None:
                    play_wav_async(wav)

    # ------------------------------------------------------------------
    # Tool Actions Implementation
    # ------------------------------------------------------------------

    def _run_poly_opt(self) -> None:
        if not self.mdl:
            return
        self._poly_before_mdl_path = Path(self.mdl.path)
        work = self._next_work("poly")
        out = work / self.mdl.path.name
        mode_k = str(self.cbPolyMode.currentData() or "smart_auto")
        self._run_async(
            "Интеллектуальная оптимизация Poly без потерь качества...",
            optimize_mdl_file,
            self._on_poly_done,
            self.mdl.path, work, out,
            mode=mode_k,
            target_reduction=self.spPolyPct.value() / 100.0,
            target_triangles=self.spPolyTris.value() or None,
            max_error_threshold=self.spPolyErr.value(),
            protect_hands=self.chkPolyHands.isChecked(),
            protect_face=self.chkPolyFace.isChecked(),
            preserve_uv_seams=self.chkPolyUv.isChecked(),
            preserve_bone_seams=self.chkPolyBones.isChecked(),
            stop_on_error_exceeded=self.chkPolyGuard.isChecked(),
            only_submodel=self.cbPolySub.currentData() or None,
            use_binary_fast=self.chkPolyFastBin.isChecked(),
        )

    def _on_poly_done(self, r: dict[str, Any]) -> None:
        self._load_mdl(Path(r["mdl_path"]), preserve_camera=True)
        if hasattr(self, "btnPolyCompare") and self._poly_before_mdl_path and self._poly_before_mdl_path.is_file():
            self.btnPolyCompare.setEnabled(True)
        q_sc = r.get("quality_score", 100.0)
        q_gr = r.get("quality_grade", "A+")
        copl = int(r.get("coplanar_removed", 0))
        elap = r.get("elapsed_sec", 0.0)
        eng_lbl = "Бинарный (0 потерь текстур/анимаций)" if r.get("engine") == "binary_attribute_qem" else "SMD/QC"
        txt = (
            f"Качество: {q_sc:.1f}% — {q_gr}\n"
            f"Полигоны: {r['before_tris']} → {r['after_tris']} (-{r['reduction_pct']}%)"
            + (f"  (плоских без потерь: {copl})" if copl > 0 else "") + "\n"
            f"Вершины: {r['before_verts']} → {r['after_verts']}  |  Время: {elap:.2f} сек\n"
            f"Размер: {r['before_size']/1024:.1f} → {r['after_size']/1024:.1f} КБ ({r['size_saved_pct']:+.1f}%)\n"
            f"Отклонение: геом. {r.get('max_geom_rel_pct', 0.0):.3f}% ({r['max_deviation']} ед.) · норм. {r.get('max_normal_deg', 0.0):.1f}° · UV {r.get('max_uv_px', 0.0):.2f} px\n"
            f"Движок: {eng_lbl}"
            + ("\n[🛡️ Авто-стоп: достигнут предел без потерь качества]" if r["stopped_by_error_guard"] else "")
        )
        self.txtPolyResult.setPlainText(txt)
        self._log(
            f"Poly-оптимизация ({q_sc:.1f}%): {r['before_tris']} -> {r['after_tris']} (-{r['reduction_pct']}%), "
            f"UV ≤ {r.get('max_uv_px', 0.0):.2f}px, норм. ≤ {r.get('max_normal_deg', 0.0):.1f}° [{elap:.2f}s]"
        )

    def _compare_poly_before_after(self) -> None:
        if not self.mdl or not self._poly_before_mdl_path or not self._poly_before_mdl_path.is_file():
            return
        try:
            orig_mdl = parse_mdl(self._poly_before_mdl_path, decode_animations=True)
            self.viewport.set_compare_models([orig_mdl], mode="side_by_side")
            if self.viewport.primary is not None:
                self.viewport.fit_to_model()
                if self.viewport.compare_slots:
                    mid_x = float(self.viewport.compare_slots[0].offset[0]) * 0.5
                    self.viewport.cam_target[0] += mid_x
                self.viewport.cam_yaw = -1.48
                self.viewport.cam_pitch = 0.14
                self.viewport.cam_dist *= 1.55
                self.viewport.update()
            self._say("Сравнение До / После включено: слева оптимизированная модель, справа оригинал.")
        except Exception as exc:
            QMessageBox.warning(self, "Сравнение До / После", friendly_error(exc))

    def _run_generate_lods(self) -> None:
        if not self.mdl:
            return
        out_d = QFileDialog.getExistingDirectory(self, "Папка для сохранения LOD1 / LOD2 / LOD3 моделей")
        if not out_d:
            return
        self._run_async(
            "Генерация LOD1 / LOD2 / LOD3...",
            generate_lod_models,
            lambda res: QMessageBox.information(
                self, "LOD-модели созданы",
                "\n".join(f"{x['lod_tag'].upper()}: {x['before_tris']}→{x['after_tris']} (-{x['reduction_pct']}%) — {x['mdl_path']}" for x in res),
            ),
            self.mdl.path, self._next_work("lods"), out_d,
        )

    # --- Merge ---
    def _pick_merge_base(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Базовая модель", "", "CS 1.6 MDL (*.mdl)")
        if f: self.edMergeBase.setText(f)

    def _add_merge_skins(self) -> None:
        fs, _ = QFileDialog.getOpenFileNames(self, "Выберите до 30 скинов .mdl", "", "CS 1.6 MDL (*.mdl)")
        for f in fs:
            if not self.edMergeBase.text().strip():
                self.edMergeBase.setText(f)
                continue
            if f not in self.merge_queue_paths:
                self.merge_queue_paths.append(f)
                self.listMerge.addItem(Path(f).name)

    def _clear_merge(self) -> None:
        self.merge_queue_paths.clear(); self.listMerge.clear()

    def _move_merge_item(self, delta: int) -> None:
        r = self.listMerge.currentRow()
        nr = r + delta
        if 0 <= r < len(self.merge_queue_paths) and 0 <= nr < len(self.merge_queue_paths):
            self.merge_queue_paths[r], self.merge_queue_paths[nr] = self.merge_queue_paths[nr], self.merge_queue_paths[r]
            self.listMerge.clear()
            for p in self.merge_queue_paths: self.listMerge.addItem(Path(p).name)
            self.listMerge.setCurrentRow(nr)

    def _remove_merge_item(self) -> None:
        r = self.listMerge.currentRow()
        if 0 <= r < len(self.merge_queue_paths):
            self.merge_queue_paths.pop(r)
            self.listMerge.takeItem(r)

    def _analyze_merge(self) -> None:
        all_p = ([self.edMergeBase.text().strip()] if self.edMergeBase.text().strip() else []) + self.merge_queue_paths
        if len(all_p) < 2:
            QMessageBox.information(self, "Анализ", "Добавьте базовую модель и хотя бы 1 скин.")
            return
        an = analyze_merge_candidates(all_p, self.cbValProfile.currentData())
        idx = self.cbMergeMode.findData(an["recommended_mode"])
        if idx >= 0: self.cbMergeMode.setCurrentIndex(idx)
        msg = f"Рекомендуемый режим: {an['recommended_mode']}\n{an['reason']}\nДубликатов текстур: {an['duplicate_textures_found']}\nОценка без сжатия: {an['estimated_uncompressed_mb']} МБ"
        if an["warnings"]:
            msg += "\n\nПредупреждения:\n" + "\n".join("• " + w for w in an["warnings"])
        self.txtMergeLog.setPlainText(msg)

    def _run_merge(self) -> None:
        base = self.edMergeBase.text().strip()
        if not base or not self.merge_queue_paths:
            QMessageBox.warning(self, "Слияние", "Укажите базовую модель и добавьте скины.")
            return
        out, _ = QFileDialog.getSaveFileName(self, "Сохранить объединённый MDL", f"{Path(base).stem}_merged_{len(self.merge_queue_paths)+1}.mdl", "CS 1.6 MDL (*.mdl)")
        if not out:
            return
        specs = [{"path": p, "label": Path(p).stem} for p in self.merge_queue_paths]
        self._run_async(
            f"Объединение {len(specs)+1} моделей в 1 MDL...",
            merge_models,
            self._on_merge_done,
            base, specs, self._next_work("merge"), out,
            mode=self.cbMergeMode.currentData(),
            bodygroup_name=self.edMergeBgName.text().strip() or "skin",
            shared_hands=self.chkMergeHands.isChecked(),
            auto_align=self.chkMergeAlign.isChecked(),
            texture_mode=self.cbMergeTexMode.currentData(),
            atlas_size=int(self.cbMergeAtlas.currentData()),
        )

    def _on_merge_done(self, r: dict[str, Any]) -> None:
        self._load_mdl(Path(r["mdl_path"]), is_new_source=False)
        self.txtMergeLog.setPlainText(
            f"ГОТОВО! Скинов: {r['variant_count']} | Размер: {r['mdl_size']/1024:.1f} КБ | Режим: {r['used_tex_mode']} ({r['used_atlas_size']}px)\n\n"
            + r["amxx_inc"]
        )
        self._log(f"Слияние завершено: {r['mdl_path']} ({r['variant_count']} скинов)")

    def _extract_active_submodel(self) -> None:
        if not self.mdl:
            return
        bp_i = self.cbBodyPart.currentIndex()
        sm_i = self.cbSubmodel.currentIndex()
        if not (0 <= bp_i < len(self.mdl.bodyparts)):
            return
        bp = self.mdl.bodyparts[bp_i]
        if not (0 <= sm_i < len(bp.submodels)):
            return
        if bp.submodels[sm_i].numtris == 0:
            QMessageBox.information(self, "Извлечение скина", "Выбран пустой слот (blank) — выберите реальный скин.")
            return
        out, _ = QFileDialog.getSaveFileName(self, "Извлечь скин в отдельный MDL", f"{bp.submodels[sm_i].name}.mdl", "CS 1.6 MDL (*.mdl)")
        if not out:
            return
        self._run_async(
            "Извлечение скина в самостоятельный MDL...",
            extract_submodel_binary,
            lambda r: QMessageBox.information(self, "Извлечено", f"Скин сохранён:\n{r['mdl_path']} ({r['mdl_size']//1024} КБ, {r['texture_count']} текс., {r['sequences_count']} аним.)"),
            self.mdl.path, bp_i, sm_i, out,
        )

    # --- Team Skins ---
    def _checked_rc_indices(self) -> list[int]:
        out = []
        for i in range(self.listRcTex.count()):
            it = self.listRcTex.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                out.append(int(it.data(Qt.ItemDataRole.UserRole)))
        return out

    def _current_rc_params(self) -> dict[str, Any]:
        return {
            "hex": self._rc_color.name(),
            "mode": self.cbRcMode.currentData(),
            "strength": self.slRcStrength.value() / 100.0,
            "saturation": self.slRcSat.value() / 100.0,
            "brightness": self.slRcBright.value() / 100.0,
            "contrast": 1.10,
            "protect_skin": self.slRcSkin.value() / 100.0,
            "protect_dark": self.slRcDark.value() / 100.0,
            "dither": self.chkRcDither.isChecked(),
            "set_fullbright": self.chkRcFullbright.isChecked(),
        }

    def _apply_team_preset(self, key: str) -> None:
        if key == "custom":
            self._pick_rc_color()
            return
        p = TEAM_PRESETS[key]
        self._rc_color = QColor(p["hex"])
        self.btnRcColor.setText(p["hex"])
        idx = self.cbRcMode.findData(p.get("mode", "smart_team"))
        if idx >= 0: self.cbRcMode.setCurrentIndex(idx)
        self.slRcStrength.setValue(int(p["strength"] * 100))
        self.slRcSat.setValue(int(p["saturation"] * 100))
        self.slRcBright.setValue(int(p["brightness"] * 100))
        self.slRcSkin.setValue(int(p["protect_skin"] * 100))
        self.slRcDark.setValue(int(p["protect_dark"] * 100))
        self._preview_recolor_live()

    def _pick_rc_color(self) -> None:
        c = QColorDialog.getColor(self._rc_color, self, "Выберите цвет модели")
        if c.isValid():
            self._rc_color = c
            self.btnRcColor.setText(c.name().upper())
            self._preview_recolor_live()

    def _preview_recolor_live(self) -> None:
        if not self.mdl:
            return
        sel = set(self._checked_rc_indices())
        params = self._current_rc_params()
        for t in self.mdl.textures:
            if t.index in sel:
                r = recolor_texture(t, params)
                self.viewport.update_primary_texture_rgba(t.index, r["rgba"], r["flags"])
            else:
                self.viewport.update_primary_texture_rgba(t.index, t.to_rgba_array(), t.flags)

    def _reset_recolor_preview(self) -> None:
        if not self.mdl:
            return
        for t in self.mdl.textures:
            self.viewport.update_primary_texture_rgba(t.index, t.to_rgba_array(), t.flags)

    def _apply_recolor_commit(self) -> None:
        if not self.mdl:
            return
        sel = self._checked_rc_indices()
        if not sel:
            return
        params = self._current_rc_params()
        upd = {i: recolor_texture(self.mdl.textures[i], params) for i in sel}
        out = self._next_work("recolor") / self.mdl.path.name
        patch_mdl_binary(self.mdl, out, upd, create_backup=False)
        self._load_mdl(out, preserve_camera=True)
        self._log(f"Применена перекраска {params['hex']} ({params['mode']}) на {len(sel)} текстур.")

    def _export_team_single(self) -> None:
        if not self.mdl:
            return
        sel = self._checked_rc_indices()
        out, _ = QFileDialog.getSaveFileName(self, "Сохранить 1 MDL (T + CT SkinFamilies)", f"{self.mdl.path.stem}_t_ct.mdl", "CS 1.6 MDL (*.mdl)")
        if not out:
            return
        self._run_async(
            "Сборка T (Красный) + CT (Синий) в 1 MDL...",
            export_team_single_skinfamilies,
            lambda r: (self._load_mdl(Path(r["mdl_path"]), preserve_camera=True), QMessageBox.information(self, "Готово", f"1 MDL с T+CT собран ({r['mdl_size']//1024} КБ).\nПереключайте Skin 0 / 1 / 2 в левой панели.")),
            self.mdl, self._next_work("team_sf"), out, sel,
            TEAM_PRESETS["t_red"], TEAM_PRESETS["ct_blue"], self.chkTeamOrig.isChecked(),
        )

    def _export_team_dual(self) -> None:
        if not self.mdl:
            return
        sel = self._checked_rc_indices()
        d = QFileDialog.getExistingDirectory(self, "Папка для сохранения _t.mdl и _ct.mdl")
        if not d:
            return
        res = export_team_dual(self.mdl, d, sel, TEAM_PRESETS["t_red"], TEAM_PRESETS["ct_blue"])
        QMessageBox.information(self, "Готово", f"Созданы файлы:\nT: {res['t_mdl']}\nCT: {res['ct_mdl']}")

    # --- Text / Ads / Logo / Live 3D Decal Placement ---
    def _activate_decal_mode(self) -> None:
        self.rightTabs.setCurrentIndex(3)
        self._arm_decal_click()

    def _arm_decal_click(self) -> None:
        self._start_mode("place_decal")
        self._say("Режим размещения рекламы/надписи: кликните или тяните ЛКМ по любому участку 3D-модели (ЛКМ по фону — вращать).")

    def _set_decal_source_text(self) -> None:
        self._decal_source_mode = "text"
        self.lblDecalSource.setText("Сейчас: текст")
        self._schedule_decal_preview()

    def _pick_decal_logo(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите PNG/изображение логотипа или стикера", "", "Images (*.png *.bmp *.tga *.jpg *.jpeg *.webp)")
        if not f:
            return
        self._decal_logo_path = f
        self._decal_source_mode = "logo"
        self.lblDecalSource.setText(f"Сейчас: логотип {Path(f).name}. Укажите место на модели.")
        self._arm_decal_click()
        self._update_decal_live_preview()

    def _apply_decal_preset(self, preset_key: str) -> None:
        p = AD_TEXT_PRESETS.get(preset_key)
        if not p:
            return
        self._decal_source_mode = "text"
        self.lblDecalSource.setText(f"Сейчас: шаблон «{p['label']}»")
        for w in (self.edDecalText, self.cbDecalFont, self.cbDecalStyle, self.spDecalStroke, self.chkDecalBg, self.spDecalWidth3d, self.slDecalSize):
            w.blockSignals(True)
        self.edDecalText.setPlainText(p["text"])
        fi = self.cbDecalFont.findText(p["font_key"])
        if fi >= 0:
            self.cbDecalFont.setCurrentIndex(fi)
        si = self.cbDecalStyle.findData(p["style"])
        if si >= 0:
            self.cbDecalStyle.setCurrentIndex(si)
        self._decal_color = QColor(p["color_hex"])
        self.btnDecalColor.setText(self._decal_color.name().upper())
        self._decal_stroke_color = QColor(p["stroke_hex"])
        self.btnDecalStrokeColor.setText(self._decal_stroke_color.name().upper())
        self.spDecalStroke.setValue(int(p["stroke_width"]))
        self.chkDecalBg.setChecked(bool(p["bg_enabled"]))
        self._decal_bg_color = QColor(p["bg_hex"])
        self.btnDecalBgCol.setText(self._decal_bg_color.name().upper())
        self._decal_border_color = QColor(p["bg_border_hex"])
        self.btnDecalBorderCol.setText(self._decal_border_color.name().upper())
        self.spDecalWidth3d.setValue(float(p["width_3d"]))
        self.slDecalSize.setValue(int(round(float(p["width_3d"]) * 10)))
        for w in (self.edDecalText, self.cbDecalFont, self.cbDecalStyle, self.spDecalStroke, self.chkDecalBg, self.spDecalWidth3d, self.slDecalSize):
            w.blockSignals(False)
        self._arm_decal_click()
        self._update_decal_live_preview()

    def _pick_decal_color(self) -> None:
        c = QColorDialog.getColor(self._decal_color, self, "Цвет надписи")
        if c.isValid():
            self._decal_color = c
            self.btnDecalColor.setText(c.name().upper())
            self._schedule_decal_preview()

    def _pick_decal_stroke_color(self) -> None:
        c = QColorDialog.getColor(self._decal_stroke_color, self, "Цвет обводки")
        if c.isValid():
            self._decal_stroke_color = c
            self.btnDecalStrokeColor.setText(c.name().upper())
            self._schedule_decal_preview()

    def _pick_decal_bg_color(self) -> None:
        c = QColorDialog.getColor(self._decal_bg_color, self, "Цвет подложки рекламы")
        if c.isValid():
            self._decal_bg_color = c
            self.btnDecalBgCol.setText(c.name().upper())
            self._schedule_decal_preview()

    def _pick_decal_border_color(self) -> None:
        c = QColorDialog.getColor(self._decal_border_color, self, "Цвет рамки подложки")
        if c.isValid():
            self._decal_border_color = c
            self.btnDecalBorderCol.setText(c.name().upper())
            self._schedule_decal_preview()

    def _schedule_decal_preview(self, *_args) -> None:
        if self._decal_active_hit is not None and self.mdl is not None:
            self._decal_timer.start(25)

    def _build_current_decal_stamp(self, for_3d_proj: bool) -> Image.Image:
        op = self.spDecalOpacity.value() / 100.0
        rot_2d = 0.0 if for_3d_proj else float(self.spDecalRot.value())
        if self._decal_source_mode == "logo" and self._decal_logo_path and Path(self._decal_logo_path).is_file():
            scale = 1.0 if for_3d_proj else max(0.08, self.spDecalWidth3d.value() / 22.0)
            img = prepare_logo_stamp_rgba(
                self._decal_logo_path,
                scale=scale,
                opacity=op,
                rotation_deg=rot_2d,
                flip_h=self.chkDecalFlipH.isChecked(),
                flip_v=self.chkDecalFlipV.isChecked(),
            )
            # Keep logo stamp crisp & fast for live 3D sampling (<= 384px max side)
            if for_3d_proj and max(img.width, img.height) > 384:
                img.thumbnail((384, 384), Image.Resampling.LANCZOS)
            return img

        txt = self.edDecalText.toPlainText()
        # High-res stamp in 3D projection mode so bilinear projection onto model stays razor sharp
        f_sz = max(36, self.spDecalSize.value()) if for_3d_proj else self.spDecalSize.value()
        return render_text_stamp_rgba(
            txt,
            font_key=self.cbDecalFont.currentText(),
            font_size=f_sz,
            color_hex=self._decal_color.name(),
            stroke_width=self.spDecalStroke.value(),
            stroke_hex=self._decal_stroke_color.name(),
            shadow=self.chkDecalShadow.isChecked(),
            opacity=op,
            rotation_deg=rot_2d,
            curvature=self.spDecalCurve.value(),
            flip_h=self.chkDecalFlipH.isChecked(),
            flip_v=self.chkDecalFlipV.isChecked(),
            style=self.cbDecalStyle.currentData(),
            bg_enabled=self.chkDecalBg.isChecked(),
            bg_hex=self._decal_bg_color.name(),
            bg_opacity=self.spDecalBgOp.value() / 100.0,
            bg_border_hex=self._decal_border_color.name(),
            bg_border_width=2,
        )

    def _clear_previous_decal_overlays(self) -> None:
        for tidx in list(self._decal_preview_texs):
            cv = self.paint_canvases.get(tidx)
            if cv is not None:
                comp = cv.set_preview_overlay(None)
                self.viewport.update_primary_texture_rgba(tidx, comp)
        self._decal_preview_texs.clear()

    def _update_decal_live_preview(self) -> None:
        if not self.mdl or self._decal_active_hit is None:
            return
        hit = self._decal_active_hit
        mode = self.cbDecalProj.currentData() or "3d"
        overlays: dict[int, Image.Image] = {}

        if mode == "3d":
            stamp = self._build_current_decal_stamp(for_3d_proj=True)
            basis = self._decal_active_basis or self.viewport.get_camera_basis()
            eye, cam_right, cam_up = basis
            pmeshes = self.viewport.get_visible_projection_meshes()
            auto_wrap = bool(self.chkDecalAutoWrap.isChecked())
            diag: dict[str, Any] = {}
            overlays = project_decal_onto_surface_3d(
                pmeshes,
                stamp,
                hit.world_pos,
                hit.world_norm,
                cam_right,
                cam_up,
                cam_eye=eye,
                width_3d=float(self.spDecalWidth3d.value()),
                rotation_deg=float(self.spDecalRot.value()),
                only_tex_idx=None if self.chkDecalCrossTex.isChecked() else hit.tex_idx,
                smooth_normal=auto_wrap,
                auto_level=auto_wrap,
                wrap_curved=auto_wrap,
                exclude_hand_textures=(detect_decal_model_role(self.mdl) == "weapon"),
                diag_out=diag,
            )
            self._last_decal_diag = diag
            # Graceful fallback to 2D UV if clicked triangle is degenerate in 3D
            if not overlays and hit.tex_idx in self.paint_canvases:
                cv = self.paint_canvases[hit.tex_idx]
                s2 = self._build_current_decal_stamp(for_3d_proj=False)
                overlays = {hit.tex_idx: build_2d_uv_stamp_overlay(cv.width, cv.height, s2, hit.uv[0], hit.uv[1])}
            self._update_decal_quality_badge(diag, len(overlays))
        else:
            if hit.tex_idx in self.paint_canvases:
                cv = self.paint_canvases[hit.tex_idx]
                s2 = self._build_current_decal_stamp(for_3d_proj=False)
                overlays = {hit.tex_idx: build_2d_uv_stamp_overlay(cv.width, cv.height, s2, hit.uv[0], hit.uv[1])}
            set_qss(self.lblDecalQuality, "color: #9AA7B8; font-size: 11px;")
            self.lblDecalQuality.setText("2D UV-режим: накладка прямо в координаты текстуры.")

        # Clear textures that are no longer touched by the moved decal
        stale = self._decal_preview_texs - set(overlays.keys())
        for tidx in stale:
            cv = self.paint_canvases.get(tidx)
            if cv is not None:
                self.viewport.update_primary_texture_rgba(tidx, cv.set_preview_overlay(None))
        self._decal_preview_texs.clear()

        for tidx, ov_img in overlays.items():
            cv = self.paint_canvases.get(tidx)
            if cv is not None:
                comp = cv.set_preview_overlay(ov_img)
                self.viewport.update_primary_texture_rgba(tidx, comp)
                self._decal_preview_texs.add(tidx)

        tname = self.mdl.textures[hit.tex_idx].name if 0 <= hit.tex_idx < len(self.mdl.textures) else f"#{hit.tex_idx}"
        self._say(
            f"Живой предпросмотр надписи ({len(overlays)} текс., центр: {tname}) — настройте размер/поворот и нажмите «Закрепить» или «Сохранить в .mdl»."
        )

    def _clear_decal_preview(self) -> None:
        self._clear_previous_decal_overlays()
        self._decal_active_hit = None
        self._decal_active_basis = None
        self.viewport.preview_decal_hit = None
        self.viewport.update()
        self._say("Предпросмотр надписи убран.")

    def _commit_current_decal(self) -> bool:
        if not self.mdl or not self._decal_preview_texs:
            return False
        gid = f"decal_{uuid.uuid4().hex[:8]}"
        if self._decal_source_mode == "logo" and self._decal_logo_path:
            lbl = f"Лого: {Path(self._decal_logo_path).name}"
        else:
            one_line = " ".join(self.edDecalText.toPlainText().strip().splitlines())
            lbl = f"Текст: {one_line[:24] or 'Надпись'}"
        t_list = sorted(self._decal_preview_texs)
        for tidx in t_list:
            cv = self.paint_canvases.get(tidx)
            if cv is not None:
                cv.commit_preview_overlay(lbl, layer_id=gid)
                self.viewport.update_primary_texture_rgba(tidx, cv.composite_rgba())
        self._decal_preview_texs.clear()
        self._decal_active_hit = None
        self._decal_active_basis = None
        self.viewport.preview_decal_hit = None
        self.viewport.update()
        self._placed_decals.append({"id": gid, "label": lbl, "tex_indices": t_list})
        self.project.decals.append({"id": gid, "label": lbl, "tex_indices": t_list})
        self._refresh_placed_decals_ui()
        self._refresh_paint_layers_ui()
        self._log(f"Закреплена надпись «{lbl}» (текстуры: {t_list}). Можно разместить следующую или сохранить в .mdl.")
        return True

    def _refresh_placed_decals_ui(self) -> None:
        self.listPlacedDecals.clear()
        for idx, d in enumerate(self._placed_decals, start=1):
            self.listPlacedDecals.addItem(f"{idx}. {d['label']} ({len(d['tex_indices'])} текс.)")

    def _delete_selected_placed_decal(self) -> None:
        r = self.listPlacedDecals.currentRow()
        if not (0 <= r < len(self._placed_decals)):
            return
        d = self._placed_decals.pop(r)
        for tidx in d["tex_indices"]:
            cv = self.paint_canvases.get(tidx)
            if cv is not None:
                cv.remove_layer_by_id(d["id"])
                self.viewport.update_primary_texture_rgba(tidx, cv.composite_rgba())
        self._refresh_placed_decals_ui()
        self._refresh_paint_layers_ui()
        self._log(f"Удалена надпись «{d['label']}».")

    def _clear_all_placed_decals(self) -> None:
        self._clear_decal_preview()
        for d in self._placed_decals:
            for tidx in d["tex_indices"]:
                cv = self.paint_canvases.get(tidx)
                if cv is not None:
                    cv.remove_layer_by_id(d["id"])
                    self.viewport.update_primary_texture_rgba(tidx, cv.composite_rgba())
        self._placed_decals.clear()
        self._refresh_placed_decals_ui()
        self._refresh_paint_layers_ui()
        self._log("Все незапечённые надписи очищены.")

    def _save_decals_to_mdl(self) -> None:
        if not self.mdl:
            return
        if self._decal_preview_texs:
            self._commit_current_decal()
        self._commit_paint_to_mdl()
        self._say("Надписи и реклама успешно сохранены в .mdl (можно отменить через Ctrl+Z).")

    def _update_decal_quality_badge(self, diag: dict[str, Any], n_overlays: int) -> None:
        if n_overlays <= 0:
            set_qss(self.lblDecalQuality, "color: #F6C453; font-size: 11px;")
            self.lblDecalQuality.setText("Поверхность не попала под штамп — кликните по более крупному участку или нажмите кнопку авто-наложения.")
            return
        if diag.get("uv_mirrored"):
            set_qss(self.lblDecalQuality, "color: #FFB84D; font-size: 11px; font-weight: 600;")
            self.lblDecalQuality.setText(
                "На этом месте зеркальная UV-развёртка (текст в текстуре может отразиться). "
                "Нажмите зелёную кнопку «Приклеить HD-стикер» ниже — ляжет идеально ровно."
            )
        elif diag.get("low_res_uv"):
            px_s = int(diag.get("effective_px_span", 0))
            set_qss(self.lblDecalQuality, "color: #FFB84D; font-size: 11px; font-weight: 600;")
            self.lblDecalQuality.setText(
                f"Мелкая текстура на этом участке (~{px_s} px). "
                "Для максимальной чёткости нажмите «Приклеить HD-стикер» (своя 256px текстура)."
            )
        else:
            curve_txt = f" (авто-обёртка по дуге R={diag['curved_radius_x']:.1f})" if diag.get("curved_radius_x") else " (ровно по горизонту)"
            set_qss(self.lblDecalQuality, "color: #5CE69A; font-size: 11px; font-weight: 600;")
            self.lblDecalQuality.setText(f"Надпись легла ровно{curve_txt}. Нажмите «В текстуру .mdl» или «HD-стикер».")

    def _set_decal_width_ui(self, width_3d: float) -> None:
        w = max(1.5, min(45.0, float(width_3d)))
        self.spDecalWidth3d.blockSignals(True)
        self.spDecalWidth3d.setValue(w)
        self.spDecalWidth3d.blockSignals(False)
        self.slDecalSize.blockSignals(True)
        self.slDecalSize.setValue(int(round(w * 10)))
        self.slDecalSize.blockSignals(False)

    def _set_decal_rot_ui(self, rot_deg: int) -> None:
        r = max(-180, min(180, int(rot_deg)))
        self.spDecalRot.blockSignals(True)
        self.spDecalRot.setValue(r)
        self.spDecalRot.blockSignals(False)
        self.slDecalRot.blockSignals(True)
        self.slDecalRot.setValue(r)
        self.slDecalRot.blockSignals(False)

    def _auto_fit_current_decal_size(self, update_preview: bool = True) -> None:
        if not self.mdl or self._decal_active_hit is None:
            if update_preview:
                QMessageBox.information(self, "Авто-размер", "Сначала выберите место на модели (или нажмите кнопку авто-наложения).")
            return
        stamp = self._build_current_decal_stamp(for_3d_proj=True)
        aspect = float(stamp.height) / float(max(1, stamp.width))
        hit = self._decal_active_hit
        basis = self._decal_active_basis or self.viewport.get_camera_basis()
        _eye, cam_right, cam_up = basis
        pmeshes = self.viewport.get_visible_projection_meshes()
        est = estimate_auto_width_at_hit(
            pmeshes,
            hit.world_pos,
            hit.world_norm,
            cam_right,
            cam_up,
            stamp_aspect=aspect,
            only_tex_idx=None if self.chkDecalCrossTex.isChecked() else hit.tex_idx,
        )
        self._set_decal_width_ui(est["width_3d"])
        if update_preview:
            self._update_decal_live_preview()

    def _apply_auto_zone_dict(self, zone: dict[str, Any], aim_camera: bool = True) -> None:
        hit = RayHit(
            bodypart_idx=int(zone["bodypart_idx"]),
            submodel_idx=int(zone["submodel_idx"]),
            mesh_idx=0,
            tri_idx=0,
            tex_idx=int(zone["tex_idx"]),
            uv=tuple(zone["uv"]),
            world_pos=np.asarray(zone["hit_pos"], dtype=np.float32),
            world_norm=np.asarray(zone["hit_norm"], dtype=np.float32),
            bone_idx=int(zone["bone_idx"]),
            distance=10.0,
        )
        self.last_hit = hit
        self._decal_active_hit = hit
        self._decal_active_basis = (
            np.asarray(zone["cam_eye"], dtype=np.float32),
            np.asarray(zone["cam_right"], dtype=np.float32),
            np.asarray(zone["cam_up"], dtype=np.float32),
        )
        self._set_decal_width_ui(float(zone["width_3d"]))
        self._set_decal_rot_ui(0)
        self.cbDecalProj.setCurrentIndex(0)  # 3D conformal projection
        self.chkDecalCrossTex.setChecked(True)  # seamless wrap across chest/back texture seams
        self.viewport.preview_decal_hit = (hit.world_pos.copy(), hit.world_norm.copy())
        if aim_camera:
            self.viewport.aim_camera_at_normal(zone["hit_norm"], zone["hit_pos"])
        self._update_decal_live_preview()

    def _auto_place_decal_zone(self, zone_key: str) -> None:
        if not self._ensure_mdl_open("Выберите модель .mdl для авто-наложения рекламы / надписи"):
            return
        assert self.mdl is not None
        if not self.viewport.primary or self.viewport.primary.bone_mats is None:
            return
        pmeshes = self.viewport.get_visible_projection_meshes()
        stamp = self._build_current_decal_stamp(for_3d_proj=True)
        aspect = float(stamp.height) / float(max(1, stamp.width))
        try:
            zone = find_auto_decal_zone(
                self.mdl,
                pmeshes,
                self.viewport.primary.bone_mats,
                zone_key=zone_key,
                stamp_aspect=aspect,
            )
            self._apply_auto_zone_dict(zone, aim_camera=True)
            self._say(
                f"Авто-наложение «{zone['zone_label']}» готово (ширина {zone['width_3d']} u, ровно по центру и форме)."
            )
        except Exception as exc:
            QMessageBox.warning(self, "Авто-наложение", friendly_error(exc))

    def _auto_place_both_zones(self) -> None:
        if not self._ensure_mdl_open("Выберите модель .mdl для двустороннего авто-наложения"):
            return
        assert self.mdl is not None
        if not self.viewport.primary or self.viewport.primary.bone_mats is None:
            return
        role = detect_decal_model_role(self.mdl)
        pair = ("player_back", "player_chest") if role == "player" else ("weapon_side_left", "weapon_side_right")
        pmeshes = self.viewport.get_visible_projection_meshes()
        bmats = self.viewport.primary.bone_mats
        stamp = self._build_current_decal_stamp(for_3d_proj=True)
        aspect = float(stamp.height) / float(max(1, stamp.width))

        zones = []
        for zk in pair:
            try:
                zones.append(find_auto_decal_zone(self.mdl, pmeshes, bmats, zone_key=zk, stamp_aspect=aspect))
            except Exception:
                continue
        if not zones:
            QMessageBox.warning(self, "Обе стороны", "Не удалось автоматически определить поверхности модели.")
            return

        # Place & pin both sides cleanly; check whether mirrored/low-res UV suggests HD stickers!
        any_uv_issue = False
        for idx, z in enumerate(zones):
            self._apply_auto_zone_dict(z, aim_camera=(idx == 0))
            diag = getattr(self, "_last_decal_diag", {}) or {}
            if diag.get("uv_mirrored") or diag.get("low_res_uv"):
                any_uv_issue = True
            self._commit_current_decal()

        self.viewport.aim_camera_at_normal(zones[0]["hit_norm"], zones[0]["hit_pos"])
        if any_uv_issue:
            ans = QMessageBox.question(
                self,
                "Обнаружены зеркальные / мелкие UV",
                "На этой модели зеркальная или мелкая UV-развёртка — обычная проекция в текстуру может отразиться или быть мутной.\n\n"
                "Приклеить обе стороны сразу в виде ровных HD-стикеров (своя чёткая 256px текстура, идеально читается в CS 1.6)?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if ans == QMessageBox.StandardButton.Yes:
                self._clear_all_placed_decals()
                masked = not self.chkDecalBg.isChecked()
                stickers = [
                    {
                        "stamp_rgba": stamp.copy(),
                        "hit_pos": z["hit_pos"],
                        "hit_norm": z["hit_norm"],
                        "cam_right": z["cam_right"],
                        "cam_up": z["cam_up"],
                        "cam_eye": z["cam_eye"],
                        "width_3d": float(z["width_3d"]),
                        "rotation_deg": 0.0,
                        "masked": masked,
                        "bone_idx": int(z["bone_idx"]),
                        "bodypart_idx": int(z["bodypart_idx"]),
                        "submodel_idx": int(z["submodel_idx"]),
                        "projection_meshes": pmeshes,
                        "bone_mats": bmats.copy(),
                        "auto_level": True,
                    }
                    for z in zones
                ]
                work = self._next_work("hd_both")
                out = work / self.mdl.path.name
                self._run_async(
                    f"Приклеивание {len(stickers)} ровных HD-стикеров в .mdl...",
                    attach_hd_stickers_binary_mdl,
                    lambda r: (
                        self._load_mdl(Path(r["mdl_path"]), preserve_camera=True),
                        self.viewport.aim_camera_at_normal(zones[0]["hit_norm"], zones[0]["hit_pos"]),
                        self._log(f"Приклеено {r['stickers_added']} HD-стикеров (+{r['added_tris']} полиг., текстур: {r['texture_count']})."),
                    ),
                    self.mdl.path,
                    stickers,
                    out,
                    seq_idx=self.viewport.primary.selected_seq,
                    frame_idx=int(self.viewport.primary.anim_frame),
                    create_backup=False,
                )
                return

        self._say(
            f"Надпись автоматически размещена на {len(zones)} сторонах. Нажмите «В текстуру .mdl» для сохранения."
        )

    def _bake_hd_3d_sticker(self) -> None:
        if not self._ensure_mdl_open("Выберите модель .mdl для приклеивания ровного HD-стикера"):
            return
        assert self.mdl is not None
        if not self.viewport.primary or self.viewport.primary.bone_mats is None:
            return
        stamp = self._build_current_decal_stamp(for_3d_proj=True)
        pmeshes = self.viewport.get_visible_projection_meshes()
        bmats = self.viewport.primary.bone_mats.copy()

        hit = self._decal_active_hit or self.last_hit
        if hit is None:
            # Zero-friction beginner behavior: auto-pick best zone instead of failing!
            aspect = float(stamp.height) / float(max(1, stamp.width))
            zone = find_auto_decal_zone(self.mdl, pmeshes, bmats, zone_key="auto_best", stamp_aspect=aspect)
            self._apply_auto_zone_dict(zone, aim_camera=True)
            hit = self._decal_active_hit
        assert hit is not None

        basis = self._decal_active_basis or self.viewport.get_camera_basis()
        eye, cam_right, cam_up = basis
        width_3d = float(self.spDecalWidth3d.value())
        rot_deg = float(self.spDecalRot.value())
        masked = not self.chkDecalBg.isChecked()
        auto_lvl = bool(self.chkDecalAutoWrap.isChecked())
        seq_i = int(self.viewport.primary.selected_seq)
        frm_i = int(self.viewport.primary.anim_frame)

        sticker_spec = [{
            "stamp_rgba": stamp,
            "hit_pos": hit.world_pos.copy(),
            "hit_norm": hit.world_norm.copy(),
            "cam_right": np.asarray(cam_right, dtype=np.float32),
            "cam_up": np.asarray(cam_up, dtype=np.float32),
            "cam_eye": np.asarray(eye, dtype=np.float32),
            "width_3d": width_3d,
            "rotation_deg": rot_deg,
            "masked": masked,
            "bone_idx": int(hit.bone_idx),
            "bodypart_idx": int(hit.bodypart_idx),
            "submodel_idx": int(hit.submodel_idx),
            "projection_meshes": pmeshes,
            "bone_mats": bmats,
            "auto_level": auto_lvl,
        }]

        # Remove live texture preview overlay so only the crisp HD sticker is visible after reload
        self._clear_decal_preview()
        work = self._next_work("hd_sticker")
        out = work / self.mdl.path.name

        self._run_async(
            "Приклеивание ровного HD-стикера напрямую в .mdl...",
            attach_hd_stickers_binary_mdl,
            lambda r: (
                self._load_mdl(Path(r["mdl_path"]), preserve_camera=True),
                self._log(f"Приклеен HD 3D-стикер (+{r['added_tris']} полиг., +{r['added_verts']} верш., текстур: {r['texture_count']})."),
                self._say("HD-стикер приклеен ровно по форме модели (Ctrl+Z для отмены)."),
            ),
            self.mdl.path,
            sticker_spec,
            out,
            seq_idx=seq_i,
            frame_idx=frm_i,
            create_backup=False,
        )

    def _bake_3d_extruded_text(self) -> None:
        if not self.mdl:
            return
        text = self.edDecalText.toPlainText().strip() or "SPARTA"
        hit = self._decal_active_hit or self.last_hit
        basis = self._decal_active_basis or self.viewport.get_camera_basis()
        _eye, cam_right, cam_up = basis
        width_u = float(self.spDecalWidth3d.value())
        work = self._next_work("text3d")
        out = work / self.mdl.path.name

        def _do():
            dec = decompile_mdl(self.mdl.path, work / "dec")
            refs = parse_qc_reference_smds(dec["qc_path"])
            target_smd_p = next((r["smd_path"] for r in refs if r["smd_path"]), None)
            if not target_smd_p:
                raise RuntimeError("Не найден reference SMD.")
            smd = parse_smd(target_smd_p)
            mat = smd.triangles[0].material if smd.triangles else "text.bmp"
            org = hit.world_pos.tolist() if hit else [0.0, 0.0, 12.0]
            nrm = hit.world_norm.tolist() if hit else [0.0, -1.0, 0.0]
            bone_i = int(hit.bone_idx) if (hit and 0 <= hit.bone_idx < len(smd.nodes)) else (smd.triangles[0].verts[0].bone if smd.triangles else 0)
            extra = generate_3d_extruded_text_tris(
                text, bone_i, org, nrm, mat,
                width_units=max(2.0, width_u),
                depth_units=0.35,
                cam_right=cam_right.tolist(),
                cam_up=cam_up.tolist(),
            )
            smd.triangles.extend(extra)
            write_smd(target_smd_p, smd)
            raw_qc = dec["qc_path"].read_text(encoding="latin-1", errors="replace")
            t_fl = extract_texrendermode_flags(raw_qc)
            dec["qc_path"].write_bytes((sanitize_qc_for_goldsrc(raw_qc, out.name)).replace("\r\n", "\n").encode("latin-1", errors="replace"))
            comp = compile_qc(dec["qc_path"], cwd=dec["out_dir"], extra_tex_flags=t_fl, fallback_base_mdl=self.mdl.path)
            if not comp["ok"]:
                raise RuntimeError(f"{comp['hint']}")
            shutil.copy2(comp["mdl_path"], out)
            return out

        self._run_async(f"Генерация 3D-надписи '{text}'...", _do, lambda p: self._load_mdl(p, preserve_camera=True))

    # --- Paint & UV ---
    def _activate_paint_mode(self) -> None:
        self.rightTabs.setCurrentIndex(4)
        self._start_mode("paint")
        self._say("Режим 3D-кисти активен: рисуйте ЛКМ прямо по поверхности модели (ПКМ — вращение/сдвиг).")

    def _pick_paint_color(self) -> None:
        c = QColorDialog.getColor(self._paint_color, self, "Цвет кисти")
        if c.isValid():
            self._paint_color = c
            self.btnPaintCol.setText(c.name().upper())

    def _refresh_paint_layers_ui(self) -> None:
        self.listLayers.blockSignals(True)
        self.listLayers.clear()
        cv = self.paint_canvases.get(self.selected_tex_idx)
        if cv:
            for lyr in cv.layers:
                it = QListWidgetItem(get_icon("eye" if lyr.visible else "close", size=16), f"{lyr.name} ({int(lyr.opacity * 100)}%)")
                self.listLayers.addItem(it)
            self.listLayers.setCurrentRow(cv.active_layer_idx)
        self.listLayers.blockSignals(False)

    def _on_layer_changed(self, r: int) -> None:
        cv = self.paint_canvases.get(self.selected_tex_idx)
        if cv and 0 <= r < len(cv.layers):
            cv.active_layer_idx = r

    def _add_paint_layer(self) -> None:
        cv = self.paint_canvases.get(self.selected_tex_idx)
        if cv:
            cv.add_layer(f"Слой {len(cv.layers)+1}")
            self._refresh_paint_layers_ui()

    def _del_paint_layer(self) -> None:
        cv = self.paint_canvases.get(self.selected_tex_idx)
        if cv:
            cv.remove_active_layer()
            self.viewport.update_primary_texture_rgba(self.selected_tex_idx, cv.composite_rgba())
            self._refresh_paint_layers_ui()

    def _restore_paint_texture(self) -> None:
        cv = self.paint_canvases.get(self.selected_tex_idx)
        if cv:
            cv.restore_original()
            self.viewport.update_primary_texture_rgba(self.selected_tex_idx, cv.composite_rgba())
            self._refresh_paint_layers_ui()

    def _commit_paint_to_mdl(self) -> None:
        if not self.mdl:
            return
        upd = {}
        for tidx, cv in self.paint_canvases.items():
            ib, pb, _ = cv.export_goldsrc_indexed(dither=self.chkRcDither.isChecked())
            upd[tidx] = {"indices": ib, "palette": pb}
        out = self._next_work("painted") / self.mdl.path.name
        patch_mdl_binary(self.mdl, out, upd, create_backup=False)
        self._load_mdl(out, preserve_camera=True)
        self._log("Слои покраски запечены в 8-bit текстуры MDL.")

    def _save_tex_flags(self) -> None:
        if not self.mdl or self.selected_tex_idx < 0:
            return
        fl = 0
        if self.chkTfFlat.isChecked(): fl |= STUDIO_NF_FLATSHADE
        if self.chkTfChrome.isChecked(): fl |= STUDIO_NF_CHROME
        if self.chkTfFull.isChecked(): fl |= STUDIO_NF_FULLBRIGHT
        if self.chkTfAdd.isChecked(): fl |= STUDIO_NF_ADDITIVE
        if self.chkTfMask.isChecked(): fl |= STUDIO_NF_MASKED
        out = self._next_work("tflags") / self.mdl.path.name
        patch_mdl_binary(self.mdl, out, {self.selected_tex_idx: {"flags": fl}}, create_backup=False)
        self._load_mdl(out, preserve_camera=True)

    def _replace_selected_texture(self) -> None:
        if not self.mdl or self.selected_tex_idx < 0:
            return
        f, _ = QFileDialog.getOpenFileName(self, "Заменить текстуру", "", "Images (*.png *.bmp *.tga *.jpg *.jpeg *.webp)")
        if not f:
            return
        tex = self.mdl.textures[self.selected_tex_idx]
        img = Image.open(f).convert("RGBA").resize((tex.width, tex.height), Image.Resampling.LANCZOS)
        arr = np.array(img, dtype=np.uint8)
        from sparta_studio.core.team_recolor import quantize_to_goldsrc
        ib, pb, _ = quantize_to_goldsrc(arr[..., :3], masked=tex.is_masked, alpha_mask=(arr[..., 3] < 128) if tex.is_masked else None)
        out = self._next_work("texrep") / self.mdl.path.name
        patch_mdl_binary(self.mdl, out, {self.selected_tex_idx: {"indices": ib, "palette": pb}}, create_backup=False)
        self._load_mdl(out, preserve_camera=True)

    def _export_selected_texture(self) -> None:
        if not self.mdl or self.selected_tex_idx < 0:
            return
        t = self.mdl.textures[self.selected_tex_idx]
        p, _ = QFileDialog.getSaveFileName(self, "Экспорт текстуры", f"{Path(t.name).stem}.png", "PNG (*.png);;GoldSrc 8-bit BMP (*.bmp);;TGA (*.tga);;JPEG (*.jpg)")
        if p:
            export_texture_image(self.mdl, self.selected_tex_idx, p)
            self._log(f"Текстура экспортирована: {p}")

    def _resize_selected_texture(self) -> None:
        if not self.mdl or self.selected_tex_idx < 0:
            return
        tex = self.mdl.textures[self.selected_tex_idx]
        val, ok = QInputDialog.getInt(self, "Размер текстуры", "Новый размер (кратно 8, макс. 512):", min(256, tex.width), 32, 512, 8)
        if not ok:
            return
        r = preview_texture_resize_and_quantize(tex, val, val, dither=self.chkRcDither.isChecked())
        QMessageBox.information(
            self, "Оценка сжатия текстуры",
            f"{tex.width}×{tex.height} → {r['width']}×{r['height']}\n"
            f"Вес: {r['before_bytes']//1024} КБ → {r['after_bytes']//1024} КБ\n"
            f"Качество PSNR: {r['psnr_db']} дБ | MAE: {r['mae']}",
        )
        out = self._next_work("texresize") / self.mdl.path.name
        self._run_async(
            "Перекомпиляция с новым размером текстур...",
            cleanup_and_dedup_mdl_textures,
            lambda res: self._load_mdl(Path(res["mdl_path"]), preserve_camera=True),
            self.mdl.path, self._next_work("texres_w"), out, val,
        )

    def _dedup_textures(self) -> None:
        if not self.mdl:
            return
        out = self._next_work("texdedup") / self.mdl.path.name
        self._run_async(
            "Поиск дубликатов и очистка текстур...",
            cleanup_and_dedup_mdl_textures,
            lambda r: (self._load_mdl(Path(r["mdl_path"]), preserve_camera=True), QMessageBox.information(self, "Текстуры очищены", f"Дубликатов удалено: {r['deduplicated']}\nНеиспользуемых: {r['removed_unused']}\nРесайз: {r['resized']}\nРазмер: {r['before_size']//1024}→{r['after_size']//1024} КБ")),
            self.mdl.path, self._next_work("texdedup_w"), out,
        )

    def _auto_uv_unwrap(self) -> None:
        if not self.mdl:
            return
        mat_name = self.mdl.textures[self.selected_tex_idx].name if 0 <= self.selected_tex_idx < len(self.mdl.textures) else None
        work = self._next_work("uv_unwrap")
        out = work / self.mdl.path.name

        def _do():
            dec = decompile_mdl(self.mdl.path, work / "dec")
            for r in parse_qc_reference_smds(dec["qc_path"]):
                if r["smd_path"]:
                    smd = parse_smd(r["smd_path"])
                    write_smd(r["smd_path"], transform_smd_uvs(smd, material_filter=mat_name, auto_box_unwrap=True))
            raw = dec["qc_path"].read_text(encoding="latin-1", errors="replace")
            tf = extract_texrendermode_flags(raw)
            dec["qc_path"].write_bytes((sanitize_qc_for_goldsrc(raw, out.name)).replace("\r\n", "\n").encode("latin-1", errors="replace"))
            c = compile_qc(dec["qc_path"], cwd=dec["out_dir"], extra_tex_flags=tf, fallback_base_mdl=self.mdl.path)
            if not c["ok"]: raise RuntimeError(c["hint"])
            shutil.copy2(c["mdl_path"], out)
            return out

        self._run_async("Автоматическая Box-UV развёртка...", _do, lambda p: self._load_mdl(p, preserve_camera=True))

    # --- Geometry ---
    def _update_live_tr(self) -> None:
        self.viewport.preview_transform = (
            self.spTrT[0].value(), self.spTrT[1].value(), self.spTrT[2].value(),
            self.spTrR[0].value(), self.spTrR[1].value(), self.spTrR[2].value(),
            self.spTrS[0].value(), self.spTrS[1].value(), self.spTrS[2].value(),
        )
        self.viewport.update()

    def _apply_geom_transform(self) -> None:
        if not self.mdl:
            return
        kw = {
            "translate": [s.value() for s in self.spTrT],
            "rotate_deg": [s.value() for s in self.spTrR],
            "scale": [s.value() for s in self.spTrS],
            "mirror_axis": self.cbMirror.currentData() or None,
            "center_xy": self.chkGCenter.isChecked(),
            "ground_z": self.chkGGround.isChecked(),
            "grid_snap": self.spSnap.value(),
            "flip_normals": self.chkGFlip.isChecked(),
            "recompute_normals": self.chkGRecalc.isChecked(),
        }
        out = self._next_work("geom_tr") / self.mdl.path.name
        self._run_async(
            "Применение 3D трансформации...",
            apply_geometry_edit_to_mdl,
            lambda r: self._load_mdl(Path(r["mdl_path"]), preserve_camera=True),
            self.mdl.path, self._next_work("geom_w"), out, "transform", kw,
        )

    def _apply_topo_op(self, op: str) -> None:
        if not self.mdl:
            return
        mat_f = self.mdl.textures[self.selected_tex_idx].name if (op == "delete" and 0 <= self.selected_tex_idx < len(self.mdl.textures)) else None
        out = self._next_work(f"topo_{op}") / self.mdl.path.name
        self._run_async(
            f"Операция геометрии ({op})...",
            apply_geometry_edit_to_mdl,
            lambda r: self._load_mdl(Path(r["mdl_path"]), preserve_camera=True),
            self.mdl.path, self._next_work("topo_w"), out, op, {"amount": self.spTopoAmt.value(), "material_filter": mat_f},
        )

    def _measure_model(self) -> None:
        if not self.mdl or not self.viewport.primary:
            return
        b = self.viewport.primary.bounds
        w, d, h = b[3] - b[0], b[4] - b[1], b[5] - b[2]
        QMessageBox.information(
            self, "Измерение модели (GoldSrc юниты)",
            f"Ширина X: {w:.2f}\nГлубина Y: {d:.2f}\nВысота Z: {h:.2f}\n"
            f"Min: ({b[0]:.2f}, {b[1]:.2f}, {b[2]:.2f})\nMax: ({b[3]:.2f}, {b[4]:.2f}, {b[5]:.2f})",
        )

    def _dlg_create_primitive(self) -> None:
        kinds = {"Куб": "cube", "Сфера": "sphere", "Цилиндр": "cylinder", "Конус": "cone", "Плоскость": "plane"}
        title, ok = QInputDialog.getItem(self, "Создать 3D-примитив CS 1.6", "Выберите объект:", list(kinds), 0, False)
        if not ok:
            return
        prim = kinds[title]
        work = self._next_work(f"prim_{prim}")
        out = work / f"sparta_{prim}.mdl"
        self._run_async(f"Создание: {title.lower()}...", create_primitive_mdl, lambda r: self._load_mdl(Path(r["mdl_path"]), is_new_source=True), prim, work, out)

    # --- Skeleton & Hitboxes ---
    def _edit_skeleton(self, action: str) -> None:
        if not self.mdl:
            return
        bidx = self.cbBones.currentData() or 0
        name = self.edBoneName.text().strip()
        if action == "add" and not name:
            taken = {b.name.lower() for b in self.mdl.bones}
            name = next(n for n in (f"bone_custom{i or ''}" for i in range(999)) if n not in taken)
        out = self._next_work("skel") / self.mdl.path.name
        self._run_async(
            "Правка скелета...",
            edit_mdl_skeleton,
            lambda r: (self._load_mdl(Path(r["mdl_path"]), preserve_camera=True), self._log(r["note"]), self._say(r["note"])),
            self.mdl.path, self._next_work("skel_w"), out, action,
            bone_idx=int(bidx), new_name=name, parent_idx=int(bidx),
        )

    def _sync_hitbox_fields(self) -> None:
        if not self.mdl: return
        i = self.cbHitbox.currentIndex()
        self.viewport.selected_hitbox_idx = i if (0 <= i < len(self.mdl.hitboxes)) else -1
        self.viewport.preview_hitbox_override = None
        if 0 <= i < len(self.mdl.hitboxes):
            hb = self.mdl.hitboxes[i]
            self.spHbGroup.setValue(hb.group)
            self.edHbMin.setText(f"{hb.bbmin[0]:.2f} {hb.bbmin[1]:.2f} {hb.bbmin[2]:.2f}")
            self.edHbMax.setText(f"{hb.bbmax[0]:.2f} {hb.bbmax[1]:.2f} {hb.bbmax[2]:.2f}")
            for k in range(3):
                c = 0.5 * (hb.bbmin[k] + hb.bbmax[k])
                sz = max(0.5, abs(hb.bbmax[k] - hb.bbmin[k]))
                self.spHbCenter[k].blockSignals(True); self.spHbCenter[k].setValue(c); self.spHbCenter[k].blockSignals(False)
                self.spHbSize[k].blockSignals(True); self.spHbSize[k].setValue(sz); self.spHbSize[k].blockSignals(False)
        self.viewport.update()

    def _on_hitbox_sliders_changed(self) -> None:
        if not self.mdl:
            return
        i = self.cbHitbox.currentIndex()
        if not (0 <= i < len(self.mdl.hitboxes)):
            return
        hb = self.mdl.hitboxes[i]
        bmin = [self.spHbCenter[k].value() - 0.5 * self.spHbSize[k].value() for k in range(3)]
        bmax = [self.spHbCenter[k].value() + 0.5 * self.spHbSize[k].value() for k in range(3)]
        self.edHbMin.setText(f"{bmin[0]:.2f} {bmin[1]:.2f} {bmin[2]:.2f}")
        self.edHbMax.setText(f"{bmax[0]:.2f} {bmax[1]:.2f} {bmax[2]:.2f}")
        self.viewport.selected_hitbox_idx = i
        self.viewport.preview_hitbox_override = (hb.bone, bmin, bmax)
        if not self.viewport.show_hitboxes:
            self.chkHitboxes.setChecked(True)
        self.viewport.update()

    def _on_hitbox_picked_3d(self, hb_idx: int) -> None:
        if not self.mdl or not (0 <= hb_idx < len(self.mdl.hitboxes)):
            return
        self.rightTabs.setCurrentIndex(6)
        self.cbHitbox.setCurrentIndex(hb_idx)
        hb = self.mdl.hitboxes[hb_idx]
        bname = self.mdl.bones[hb.bone].name if 0 <= hb.bone < len(self.mdl.bones) else f"bone {hb.bone}"
        self._say(f"Выбран хитбокс #{hb_idx} ({bname}, group={hb.group}) — настройте центр/размер X/Y/Z справа.")

    def _save_hitbox_patch(self) -> None:
        if not self.mdl: return
        if self.hitbox_locked:
            QMessageBox.warning(self, "Защита хитбоксов", "Снимите флажок «Защита хитбоксов» чтобы изменить игровые хитбоксы.")
            return
        i = self.cbHitbox.currentIndex()
        if not (0 <= i < len(self.mdl.hitboxes)): return
        bmin = [float(x) for x in self.edHbMin.text().split()[:3]]
        bmax = [float(x) for x in self.edHbMax.text().split()[:3]]
        out = self._next_work("hb") / self.mdl.path.name
        patch_mdl_binary(self.mdl, out, hitbox_updates={i: {"group": self.spHbGroup.value(), "bbmin": bmin, "bbmax": bmax}}, create_backup=False)
        self._load_mdl(out, preserve_camera=True)

    def _compare_hitboxes_cs16(self) -> None:
        if not self.mdl: return
        r = compare_hitboxes_with_cs16_reference(self.mdl)
        if not r["ok"]:
            QMessageBox.warning(self, "Эталон CS 1.6", r["reason"])
            return
        msg = f"Эталон: {r['reference_model']} ({r['reference_hitboxes']} хитбоксов)\nТекущая: {r['model_hitboxes']} хитбоксов\n"
        msg += "Полное соответствие эталону CS 1.6." if r["matches_reference"] else "Отклонения:\n" + "\n".join("• " + d for d in r["differences"])
        QMessageBox.information(self, "Сравнение хитбоксов с CS 1.6", msg)

    def _sync_attach_fields(self) -> None:
        if not self.mdl:
            return
        i = self.cbAttach.currentIndex()
        self.viewport.selected_att_idx = i if (0 <= i < len(self.mdl.attachments)) else -1
        self.viewport.preview_att_override = None
        if 0 <= i < len(self.mdl.attachments):
            att = self.mdl.attachments[i]
            self.edAttName.setText(att.name)
            self.cbAttBone.blockSignals(True)
            b_idx = min(max(0, att.bone), max(0, self.cbAttBone.count() - 1))
            self.cbAttBone.setCurrentIndex(b_idx)
            self.cbAttBone.blockSignals(False)
            self.spAttType.setValue(att.att_type)
            for k in range(3):
                self.spAttOrg[k].blockSignals(True)
                v = float(att.org[k]) if math.isfinite(float(att.org[k])) else 0.0
                self.spAttOrg[k].setValue(v)
                self.spAttOrg[k].blockSignals(False)
        self.viewport.update()

    def _preview_attach_live(self) -> None:
        if not self.mdl:
            return
        b_idx = int(self.cbAttBone.currentData() or 0)
        org = [s.value() for s in self.spAttOrg]
        self.viewport.preview_att_override = (b_idx, org)
        if not self.chkAttach.isChecked():
            self.chkAttach.setChecked(True)
        self.viewport.update()

    def _collect_current_att_dicts(self) -> list[dict[str, Any]]:
        if not self.mdl:
            return []
        return [
            {"name": a.name, "type": a.att_type, "bone": a.bone, "org": list(a.org)}
            for a in self.mdl.attachments
        ]

    def _save_attach_patch(self) -> None:
        if not self.mdl:
            return
        atts = self._collect_current_att_dicts()
        i = self.cbAttach.currentIndex()
        item = {
            "name": self.edAttName.text().strip() or f"att_{max(0, i)}",
            "type": self.spAttType.value(),
            "bone": int(self.cbAttBone.currentData() or 0),
            "org": [s.value() for s in self.spAttOrg],
        }
        if 0 <= i < len(atts):
            atts[i] = item
        elif len(atts) < 4:
            atts.append(item)
        else:
            QMessageBox.warning(self, "Лимит CS 1.6", "В GoldSrc / CS 1.6 поддерживается максимум 4 Attachment на модель.")
            return
        out = self._next_work("att_save") / self.mdl.path.name
        write_attachments_binary(self.mdl.path, out, atts)
        self.viewport.preview_att_override = None
        self._load_mdl(out, preserve_camera=True)
        self.chkAttach.setChecked(True)
        self._log(f"Сохранён Attachment «{item['name']}» (кость #{item['bone']}, org={item['org']})")

    def _add_attachment(self) -> None:
        if not self.mdl:
            return
        atts = self._collect_current_att_dicts()
        if len(atts) >= 4:
            QMessageBox.warning(self, "Лимит CS 1.6", "Достигнут лимит клиента CS 1.6 (максимум 4 Attachment на модель).")
            return
        item = {
            "name": self.edAttName.text().strip() or f"att_{len(atts)}",
            "type": self.spAttType.value(),
            "bone": int(self.cbAttBone.currentData() or 0),
            "org": [s.value() for s in self.spAttOrg],
        }
        atts.append(item)
        out = self._next_work("att_add") / self.mdl.path.name
        write_attachments_binary(self.mdl.path, out, atts)
        self.viewport.preview_att_override = None
        self._load_mdl(out, preserve_camera=True)
        if self.cbAttach.count() > 0:
            self.cbAttach.setCurrentIndex(self.cbAttach.count() - 1)
        self.chkAttach.setChecked(True)
        self._log(f"Добавлен Attachment #{len(atts) - 1} «{item['name']}».")

    def _delete_attachment(self) -> None:
        if not self.mdl:
            return
        i = self.cbAttach.currentIndex()
        atts = self._collect_current_att_dicts()
        if not (0 <= i < len(atts)):
            return
        removed = atts.pop(i)
        out = self._next_work("att_del") / self.mdl.path.name
        write_attachments_binary(self.mdl.path, out, atts)
        self.viewport.preview_att_override = None
        self._load_mdl(out, preserve_camera=True)
        self._log(f"Удалён Attachment «{removed['name']}».")

    def _start_att_click_mode(self) -> None:
        if not self.mdl:
            return
        self.chkAttach.setChecked(True)
        idx = self.cbInteract.findData("place_att")
        if idx >= 0:
            self.cbInteract.setCurrentIndex(idx)
        self._say("Кликните ЛКМ по нужной точке 3D-модели (ствол, голова, спина...) чтобы выставить кость и координаты Аттача.")

    def _place_att_at_hit(self, hit: RayHit) -> None:
        if not self.mdl or not self.viewport.primary:
            return
        mats = self.viewport.primary.bone_mats
        b_idx = min(max(0, hit.bone_idx), len(mats) - 1)
        loc = world_pos_to_bone_local(mats[b_idx], hit.world_pos)
        self.cbAttBone.blockSignals(True)
        self.cbAttBone.setCurrentIndex(b_idx)
        self.cbAttBone.blockSignals(False)
        for k in range(3):
            self.spAttOrg[k].blockSignals(True)
            self.spAttOrg[k].setValue(loc[k])
            self.spAttOrg[k].blockSignals(False)
        self.rightTabs.setCurrentIndex(6)
        self._preview_attach_live()
        bname = self.mdl.bones[b_idx].name if 0 <= b_idx < len(self.mdl.bones) else str(b_idx)
        self._say(f"Аттач наведён на кость [{b_idx}] {bname}, локальные XYZ=({loc[0]:.2f}, {loc[1]:.2f}, {loc[2]:.2f}). Нажмите «Сохранить» или «+ Добавить».")

    def _apply_att_preset(self, preset_key: str) -> None:
        if not self.mdl:
            return
        mats = self.viewport.primary.bone_mats if self.viewport.primary else None
        pr = compute_cs16_attachment_preset(self.mdl, preset_key, bone_mats=mats)
        self.edAttName.setText(pr["name"])
        self.cbAttBone.blockSignals(True)
        self.cbAttBone.setCurrentIndex(min(max(0, pr["bone"]), max(0, self.cbAttBone.count() - 1)))
        self.cbAttBone.blockSignals(False)
        self.spAttType.setValue(pr["type"])
        for k in range(3):
            self.spAttOrg[k].blockSignals(True)
            self.spAttOrg[k].setValue(float(pr["org"][k]))
            self.spAttOrg[k].blockSignals(False)
        self._preview_attach_live()
        self._log(f"Применён пресет аттача «{pr['name']}» (кость #{pr['bone']}, org={pr['org']}). Нажмите «Сохранить» или «+ Добавить».")

    def _open_palette_dlg(self) -> None:
        dlg = PaletteConverterDialog(self.mdl, self.selected_tex_idx, self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_wad_dlg(self, initial_wad: str | None = None) -> None:
        dlg = WadManagerDialog(self.mdl, self.selected_tex_idx, self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        if initial_wad and Path(initial_wad).is_file():
            dlg._load_wad_path(Path(initial_wad))
        dlg.exec()

    # --- CS 1.6 Wizards & External ---
    def _pick_donor_hands(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Донорская модель рук/перчаток", "", "CS 1.6 MDL (*.mdl)")
        if f: self.edDonorHands.setText(f)

    def _run_hands_swap(self) -> None:
        if not self.mdl or not self.edDonorHands.text().strip():
            QMessageBox.warning(self, "Замена рук", "Откройте v_ модель и выберите донор рук/перчаток.")
            return
        out = self._next_work("hands") / f"{self.mdl.path.stem}_newhands.mdl"
        self._run_async(
            "Замена рук/перчаток и выравнивание оружия...",
            replace_weapon_hands,
            lambda r: self._load_mdl(Path(r["mdl_path"]), preserve_camera=False),
            self.mdl.path, self.edDonorHands.text().strip(), self._next_work("hands_w"), out,
            weapon_scale=self.spHandScale.value(),
        )

    def _open_vpw_wizard(self) -> None:
        dlg = VpwWizardDialog(str(self.mdl.path) if self.mdl else "", self)
        dlg.exec()

    def _dlg_compare_model(self, mode: str = "side_by_side") -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите модель для сравнения", "", "CS 1.6 MDL (*.mdl *.MDL)")
        if f:
            try:
                m2 = parse_mdl(f, decode_animations=True)
                self.viewport.set_compare_models([m2], mode=mode)
                self._log(f"Включено сравнение ({mode}) с {m2.path.name}")
            except Exception as exc:
                self._record_error(f"compare_model({f})", exc)
                QMessageBox.critical(self, "Ошибка сравнения", friendly_error(exc))

    def _launch_ext(self, which: str) -> None:
        if not self.mdl: return
        exe = discover_tools().get(which)
        if not exe:
            QMessageBox.warning(self, which.upper(), f"{which.upper()} не найден на компьютере.")
            return
        subprocess.Popen([exe, str(self.mdl.path)], cwd=str(Path(exe).parent))

    # --- Validator ---
    def _run_validator_tab(self) -> None:
        self.rightTabs.setCurrentIndex(8)
        # Auto-select Half-Life 1 (valve/) vs Steam CS 1.6 (cstrike/) profile when opening a model from either mod
        try:
            from sparta_studio.core.v36_hl1_profiles import resolve_profile_for_path
            cur_p = str(self.cbValProfile.currentData() or "steam_cs16")
            if self.mdl and cur_p in ("steam_cs16", "hl1_valve"):
                auto_p = resolve_profile_for_path(self.mdl.path, fallback=cur_p)
                if auto_p != cur_p:
                    pi = self.cbValProfile.findData(auto_p)
                    if pi >= 0:
                        self.cbValProfile.blockSignals(True)
                        self.cbValProfile.setCurrentIndex(pi)
                        self.cbValProfile.blockSignals(False)
        except Exception:
            pass

        self._refresh_validator()
        self._refresh_baked_mesh_layers_ui()
        self._update_beginner_guide()

    def _refresh_validator(self) -> None:
        self.listValid.clear()
        if not self.mdl:
            return
        rep = validate_mdl(self.mdl, self.cbValProfile.currentData())
        hdr = QListWidgetItem(
            get_icon("check" if rep.passed else "warning", "green" if rep.passed else "red", 16),
            f"{'Модель готова' if rep.passed else 'Есть ошибки'}: {rep.profile_name}",
        )
        hdr.setForeground(QColor(token("green" if rep.passed else "red")))
        self.listValid.addItem(hdr)
        look = {"error": ("close", "red"), "warning": ("warning", "orange")}
        for f in rep.findings:
            icon, color = look.get(f.severity, ("help", "text3"))
            it = QListWidgetItem(get_icon(icon, color, 16, color), f.message)
            it.setToolTip(f.message)
            self.listValid.addItem(it)

    def _auto_fix_model(self) -> None:
        if not self.mdl:
            return
        out = self._next_work("autofix") / self.mdl.path.name
        self._run_async(
            "Автоматическое исправление (текстуры + лимиты CS 1.6)...",
            optimize_mdl_file,
            lambda r: (self._load_mdl(Path(r["mdl_path"]), preserve_camera=True), self._refresh_validator()),
            self.mdl.path, self._next_work("autofix_w"), out, mode="auto_cs16",
        )

    # --- QC Decompiler, pev_body/pev_skin Builder, Compiler & AMXX ---
    def _refresh_qc_summary(self) -> None:
        if not self.qc_file_path or not self.qc_file_path.is_file():
            self.lblQcInfo.setText("QC не открыт. Разберите модель или откройте готовый файл .qc")
            return
        info = list_qc_bodygroups_and_skins(self.edQc.toPlainText(), self.qc_file_path.parent)
        bgs = ", ".join(f"{b['name']}({len(b['items'])})" for b in info["bodygroups"]) or "нет"
        self.lblQcInfo.setText(
            f"Файл: {self.qc_file_path.name} ({self.qc_file_path.parent.name})\n"
            f"pev_body: {bgs} | pev_skin: {info['num_skins']} | BMP: {len(info['textures'])}"
        )

    def _load_qc_into_editor(self, qc_path: Path) -> None:
        self.qc_file_path = qc_path.resolve()
        self.edQc.setPlainText(self.qc_file_path.read_text(encoding="latin-1", errors="replace"))
        self._refresh_qc_summary()

    def _decompile_to_qc(self) -> None:
        if not self.mdl:
            QMessageBox.information(self, "Декомпиляция", "Сначала откройте .mdl модель.")
            return
        def _do():
            return decompile_mdl(self.mdl.path, self._next_work("qc_edit"))
        def _ok(dec):
            self._load_qc_into_editor(Path(dec["qc_path"]))
            self._log(f"Декомпилировано во временную папку: {self.qc_file_path}")
        self._run_async("Декомпиляция MDL в QC/SMD/BMP...", _do, _ok)

    def _decompile_to_folder(self) -> None:
        if not self.mdl:
            QMessageBox.information(self, "Декомпиляция", "Сначала откройте .mdl модель.")
            return
        d = QFileDialog.getExistingDirectory(self, "Выберите папку для декомпиляции модели (QC + SMD + BMP)")
        if not d:
            return
        out_dir = Path(d) / f"{self.mdl.path.stem}_qc"
        def _do():
            return decompile_mdl(self.mdl.path, out_dir)
        def _ok(dec):
            self._load_qc_into_editor(Path(dec["qc_path"]))
            self._log(f"Модель декомпилирована в папку: {dec['out_dir']}")
            QMessageBox.information(
                self, "Декомпиляция завершена",
                f"Файлы (QC, SMD, анимации и текстуры BMP) распакованы в:\n{dec['out_dir']}\n\n"
                "Теперь вы можете добавить суб-модели (pev_body), скины (pev_skin) или отредактировать файлы вручную и скомпилировать обратно в .mdl.",
            )
        self._run_async(f"Декомпиляция {self.mdl.path.name} в папку...", _do, _ok)

    def _open_external_qc(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Открыть QC-файл проекта", "", "GoldSrc QC (*.qc);;All Files (*.*)")
        if not f:
            return
        self._load_qc_into_editor(Path(f))
        self._log(f"Открыт внешний QC: {f}")

    def _open_qc_folder(self) -> None:
        if not self.qc_file_path or not self.qc_file_path.parent.is_dir():
            QMessageBox.information(self, "Папка QC", "Сначала декомпилируйте модель или откройте .qc.")
            return
        open_folder_in_file_manager(self.qc_file_path.parent)

    def _reload_qc_from_disk(self) -> None:
        if not self.qc_file_path or not self.qc_file_path.is_file():
            return
        self._load_qc_into_editor(self.qc_file_path)
        self._log(f"QC перечитан с диска: {self.qc_file_path.name}")

    def _ensure_qc_ready(self) -> bool:
        if self.qc_file_path and self.qc_file_path.is_file():
            # Save any manual edits in editor before modifying QC
            self.qc_file_path.write_bytes((self.edQc.toPlainText()).replace("\r\n", "\n").encode("latin-1", errors="replace"))
            return True
        QMessageBox.information(self, "Проект QC", "Сначала нажмите «Декомпил. в папку...» (или «Быстрая декомпил.» / «Открыть .qc...»).")
        return False

    def _qc_add_submodel(self) -> None:
        if not self._ensure_qc_ready():
            return
        src, _ = QFileDialog.getOpenFileName(self, "Выберите суб-модель (.smd или .mdl) для добавления в pev_body", "", "SMD / MDL (*.smd *.mdl);;All Files (*.*)")
        if not src:
            return
        info = list_qc_bodygroups_and_skins(self.edQc.toPlainText(), self.qc_file_path.parent)
        default_bg = info["bodygroups"][0]["name"] if info["bodygroups"] else "studio"
        bg_name, ok = QInputDialog.getText(self, "Имя группы $bodygroup (pev_body)", "Введите имя $bodygroup (существующее — добавит внутрь, новое — создаст новую группу):", text=default_bg)
        if not ok or not bg_name.strip():
            return
        def _do():
            return add_submodel_to_qc_folder(self.qc_file_path, src, bodygroup_name=bg_name.strip(), add_blank=False)
        def _done(res):
            self.edQc.setPlainText(res["qc_text"])
            self._refresh_qc_summary()
            self._log(f"В $bodygroup '{res['bodygroup']}' добавлена суб-модель '{res['submodel_stem']}' (+{len(res['copied_textures'])} BMP).")
        self._run_async("Добавление суб-модели (pev_body) в QC...", _do, _done)

    def _qc_add_blank_submodel(self) -> None:
        if not self._ensure_qc_ready():
            return
        info = list_qc_bodygroups_and_skins(self.edQc.toPlainText(), self.qc_file_path.parent)
        default_bg = info["bodygroups"][0]["name"] if info["bodygroups"] else "studio"
        bg_name, ok = QInputDialog.getText(self, "Добавить blank в $bodygroup", "Имя $bodygroup (pev_body):", text=default_bg)
        if not ok or not bg_name.strip():
            return
        res = add_submodel_to_qc_folder(self.qc_file_path, None, bodygroup_name=bg_name.strip(), add_blank=True)
        self.edQc.setPlainText(res["qc_text"])
        self._refresh_qc_summary()
        self._log(f"В $bodygroup '{res['bodygroup']}' добавлена пустая суб-модель 'blank'.")

    def _qc_add_skin_family(self) -> None:
        if not self._ensure_qc_ready():
            return
        info = list_qc_bodygroups_and_skins(self.edQc.toPlainText(), self.qc_file_path.parent)
        if not info["textures"]:
            QMessageBox.warning(self, "Скины (pev_skin)", "В папке QC не найдено ни одной .bmp текстуры.")
            return
        base_tex, ok = QInputDialog.getItem(self, "Базовая текстура для нового скина (pev_skin)", "Какую текстуру заменить в новом скине:", info["textures"], 0, False)
        if not ok or not base_tex:
            return
        img_f, _ = QFileDialog.getOpenFileName(self, f"Выберите новую текстуру для замены {base_tex}", "", "Images (*.png *.bmp *.tga *.jpg *.jpeg *.webp)")
        if not img_f:
            return
        try:
            res = add_skin_family_to_qc_folder(self.qc_file_path, base_tex, img_f)
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка добавления скина", friendly_error(exc))
            return
        self.edQc.setPlainText(res["qc_text"])
        self._refresh_qc_summary()
        self._log(f"Добавлен скин pev_skin={res['skin_index']} ({base_tex} → {res['new_bmp']}). Нажмите «Скомпилировать».")

    def _compile_from_qc(self) -> None:
        if not self._ensure_qc_ready():
            return
        self._qc_save_target: Path | None = None
        self._run_async(
            "Компиляция QC → MDL...",
            compile_qc,
            self._on_qc_compiled,
            self.qc_file_path, self.qc_file_path.parent, None, True,
            self.mdl.path if self.mdl else None,
        )

    def _compile_qc_save_as(self) -> None:
        if not self._ensure_qc_ready():
            return
        default_name = f"{self.qc_file_path.stem}_compiled.mdl"
        out, _ = QFileDialog.getSaveFileName(self, "Сохранить скомпилированную модель .mdl", str(self.qc_file_path.parent / default_name), "CS 1.6 MDL (*.mdl)")
        if not out:
            return
        self._qc_save_target = Path(out)
        self._run_async(
            f"Компиляция QC → {self._qc_save_target.name}...",
            compile_qc,
            self._on_qc_compiled,
            self.qc_file_path, self.qc_file_path.parent, None, True,
            self.mdl.path if self.mdl else None,
        )

    def _on_qc_compiled(self, comp: dict[str, Any]) -> None:
        self._log(comp["log"][-800:])
        if not comp["ok"]:
            QMessageBox.critical(self, "Ошибка компиляции", f"{comp['hint']}")
            return
        built_p = Path(comp["mdl_path"])
        target_p = getattr(self, "_qc_save_target", None)
        if target_p is not None:
            safe_copy_atomic(built_p, target_p, create_backup=True)
            built_p = target_p
            self._qc_save_target = None
        self._load_mdl(built_p, preserve_camera=True)
        QMessageBox.information(
            self, "Скомпилировано в .mdl",
            f"Модель успешно собрана ({built_p.stat().st_size // 1024} КБ):\n{built_p}\n\n"
            "Суб-модели (pev_body) и скины (pev_skin) можно сразу переключать в левой панели.",
        )

    def _dlg_export_amxx_all(self) -> None:
        if not self.mdl: return
        d = QFileDialog.getExistingDirectory(self, "Папка для экспорта AMXX/ReAPI (TXT, JSON, CSV, .inc)")
        if not d: return
        res = export_amxx_package(self.mdl, d)
        QMessageBox.information(self, "AMXX / ReAPI экспорт", "\n".join(f"{k.upper()}: {v}" for k, v in res.items()))

    def _export_single_server_tree(self) -> None:
        if not self.mdl: return
        d = QFileDialog.getExistingDirectory(self, "Папка для создания структуры cstrike/models + FastDL")
        if not d: return
        res = export_server_directory_structure([self.mdl.path], d)
        QMessageBox.information(self, "Готово", f"Серверная структура собрана:\n{res['out_root']}\nFastDL: {res['fastdl_list']}")

    # --- Animation Timeline ---
    def _on_seq_changed(self, idx: int) -> None:
        if not self.mdl or not (0 <= idx < len(self.mdl.sequences)):
            return
        seq = self.mdl.sequences[idx]
        self.viewport.set_sequence(idx)
        self.spSeqFps.setValue(seq.fps)
        self.chkSeqLoop.setChecked(bool(seq.flags & 1))
        self.spTrimA.setValue(1)
        self.spTrimB.setValue(seq.numframes)
        if hasattr(self, "btnSeqEvents"):
            self.btnSeqEvents.setText(f"События: {len(seq.events)}")

    def _toggle_play(self) -> None:
        self.viewport.anim_playing = not self.viewport.anim_playing
        self._show_play_state()

    def _step_frame(self, delta: int) -> None:
        self.viewport.anim_playing = False
        self._show_play_state()
        if self.viewport.primary:
            cur = int(self.viewport.primary.anim_frame) + delta
            self.viewport.set_frame(max(0, cur))

    def _on_scrub(self, val: int) -> None:
        self.viewport.anim_playing = False
        self._show_play_state()
        self.viewport.set_frame(float(val))

    def _apply_anim_edit(self) -> None:
        if not self.mdl or not self.mdl.sequences:
            return
        idx = self.cbSeq.currentIndex()
        seq = self.mdl.sequences[idx]
        t_a = self.spTrimA.value() - 1 if self.spTrimA.value() > 1 else None
        t_b = self.spTrimB.value() if self.spTrimB.value() < seq.numframes else None
        out = self._next_work("anim") / self.mdl.path.name
        self._run_async(
            "Применение правок анимации...",
            edit_mdl_sequence,
            lambda r: self._load_mdl(Path(r["mdl_path"]), preserve_camera=True),
            self.mdl.path, self._next_work("anim_w"), out, idx,
            new_fps=self.spSeqFps.value(), loop=self.chkSeqLoop.isChecked(), trim_start=t_a, trim_end=t_b,
        )

    # --- Pro Dialog Launchers ---
    def _open_server_opt(self) -> None:
        dlg = ServerOptimizerDialog(self)
        dlg.openModelRequested.connect(self.open_any_file)
        dlg.exec()

    def _open_batch_dlg(self) -> None:
        BatchProcessorDialog(self).exec()

    def _open_library_dlg(self) -> None:
        dlg = LibraryDialog(self.library, self)
        dlg.openModelRequested.connect(self.open_any_file)
        dlg.exec()

    def _open_render_dlg(self) -> None:
        if not self.mdl:
            QMessageBox.information(self, "Render Studio", "Сначала откройте модель .mdl для рендера превью.")
            return
        RenderStudioDialog(self.viewport, self).exec()

    # ------------------------------------------------------------------
    # v1.3.0 Features 1, 2, 3, 4, 5 Handlers
    # ------------------------------------------------------------------

    def _open_spr_dlg(self, initial_spr: str | None = None) -> None:
        dlg = SprManagerDialog(self.viewport, self.mdl, self)
        if initial_spr and Path(initial_spr).is_file():
            dlg._open_spr_path(initial_spr)
        dlg.exec()

    def _open_uv_editor_dlg(self) -> None:
        if not self.mdl or not self.mdl.textures:
            QMessageBox.information(self, "2D UV-редактор", "Сначала откройте модель .mdl с текстурами.")
            return
        h_uv = self.last_hit.uv if (self.last_hit and self.last_hit.tex_idx == self.selected_tex_idx) else None
        skin_f = self.viewport.primary.selected_skin if self.viewport.primary else 0
        dlg = UvEditorDialog(self.mdl, max(0, self.selected_tex_idx), skin_family=skin_f, highlight_uv=h_uv, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_seq_events_dlg(self) -> None:
        if not self.mdl or not self.mdl.sequences:
            QMessageBox.information(self, "События анимации", "Сначала откройте модель .mdl с анимациями.")
            return
        dlg = SequenceEventsDialog(self.mdl, self.cbSeq.currentIndex(), self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    # --- Feature 1: Live Player Mannequin & MOVETYPE_FOLLOW Baker ---
    def _pick_custom_mannequin(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите модель игрока CS 1.6 (.mdl)", "", "CS 1.6 MDL (*.mdl *.MDL)")
        if not f:
            return
        p = Path(f)
        self.cbMannequinPlayer.addItem(p.name, str(p))
        self.cbMannequinPlayer.setCurrentIndex(self.cbMannequinPlayer.count() - 1)
        if self.chkMannequinShow.isChecked():
            self._toggle_mannequin(True)

    def _toggle_mannequin(self, on: bool) -> None:
        if not on:
            self.viewport.set_player_mannequin(None)
            self._log("Манекен игрока CS 1.6 скрыт.")
            return
        p_str = self.cbMannequinPlayer.currentData()
        if not p_str or not Path(p_str).is_file():
            self._pick_custom_mannequin()
            p_str = self.cbMannequinPlayer.currentData()
            if not p_str or not Path(p_str).is_file():
                self.chkMannequinShow.setChecked(False)
                return
        try:
            man_mdl = parse_mdl(p_str, decode_animations=True)
            bone = str(self.cbMannequinBone.currentData() or "Bip01 Head")
            self.viewport.set_player_mannequin(man_mdl, bone_name=bone, alpha=self.slMannequinAlpha.value() / 100.0)
            self._update_mannequin_pose()
            self._update_mannequin_live()
            self._log(f"Включена примерка на игроке {man_mdl.path.name} (кость: {bone}).")
        except Exception as exc:
            self.chkMannequinShow.setChecked(False)
            QMessageBox.critical(self, "Ошибка загрузки манекена", friendly_error(exc))

    def _update_mannequin_pose(self) -> None:
        pose = str(self.cbMannequinPose.currentData() or "idle")
        self.viewport.set_mannequin_pose(pose)

    def _update_mannequin_live(self) -> None:
        bone = str(self.cbMannequinBone.currentData() or "Bip01 Head")
        self.viewport.set_mannequin_bone(bone)
        sc = float(self.spManScale.value())
        self.viewport.mannequin_transform = (
            float(self.spManT[0].value()), float(self.spManT[1].value()), float(self.spManT[2].value()),
            float(self.spManR[0].value()), float(self.spManR[1].value()), float(self.spManR[2].value()),
            sc,
        )
        self.viewport.update()

    def _bake_mannequin_accessory(self) -> None:
        if not self.mdl:
            QMessageBox.information(self, "Примерка аксессуара", "Сначала откройте модель шапки / крыльев / p_-оружия.")
            return
        bone = str(self.cbMannequinBone.currentData() or "Bip01 Head")
        t_xyz = [float(sp.value()) for sp in self.spManT]
        r_xyz = [float(sp.value()) for sp in self.spManR]
        sc = float(self.spManScale.value())
        work = self._next_work("mannequin_bake")
        out = work / f"{self.mdl.path.stem}_fitted.mdl"

        def _done(res: dict[str, Any]) -> None:
            for sp in (*self.spManT, *self.spManR):
                sp.blockSignals(True); sp.setValue(0.0); sp.blockSignals(False)
            self.spManScale.blockSignals(True); self.spManScale.setValue(1.0); self.spManScale.blockSignals(False)
            self._update_mannequin_live()
            self._load_mdl(Path(res["mdl_path"]), preserve_camera=True)
            QMessageBox.information(
                self, "Аксессуар запечён",
                f"Модель привязана к кости '{res['bone']}' для MOVETYPE_FOLLOW в CS 1.6.\n"
                f"Треугольников: {res['triangles']} | Файл: {Path(res['mdl_path']).name}",
            )

        self._run_async(
            f"Запекание аксессуара на кость {bone}...",
            bake_accessory_on_player_bone,
            _done,
            self.mdl.path, bone, work, out, t_xyz, r_xyz, sc,
        )

    # --- Feature 3: Viewmodel 1st-Person Master ($origin & LH <-> RH Mirror) ---
    def _enter_viewmodel_fpv(self) -> None:
        self.viewport.set_camera_preset("fpv")
        self.chkFpvCrosshair.setChecked(True)
        if self.cbFpvGuide.currentData() == "off":
            self.cbFpvGuide.setCurrentIndex(1)  # 4:3 default CS 1.6 guide
        self._say("Режим 1-го лица CS 1.6 активен: настройте $origin (X/Y/Z/Yaw) или отзеркальте руку (LH ↔ RH).")

    def _update_viewmodel_live(self) -> None:
        self.viewport.preview_transform = (
            float(self.spVmOff[0].value()), float(self.spVmOff[1].value()), float(self.spVmOff[2].value()),
            0.0, 0.0, float(self.spVmYaw.value()),
            1.0, 1.0, 1.0,
        )
        self.viewport.update()

    def _bake_viewmodel_origin(self, mirror: bool = False) -> None:
        if not self.mdl:
            QMessageBox.information(self, "Мастер v_-оружия", "Сначала откройте v_-модель оружия.")
            return
        off = [float(sp.value()) for sp in self.spVmOff]
        yaw = float(self.spVmYaw.value())
        work = self._next_work("vm_mirror" if mirror else "vm_origin")
        suf = "_lh_rh" if mirror else "_origin"
        out = work / f"{self.mdl.path.stem}{suf}.mdl"

        def _done(res: dict[str, Any]) -> None:
            for sp in self.spVmOff:
                sp.blockSignals(True); sp.setValue(0.0); sp.blockSignals(False)
            self.spVmYaw.blockSignals(True); self.spVmYaw.setValue(0.0); self.spVmYaw.blockSignals(False)
            self.viewport.preview_transform = (0, 0, 0, 0, 0, 0, 1, 1, 1)
            self._load_mdl(Path(res["mdl_path"]), preserve_camera=True)
            QMessageBox.information(
                self, "v_-модель обновлена",
                f"Запечено: сдвиг={res['offset_xyz']}, Yaw={res['yaw_deg']}°, зеркало руки={'ДА (LH↔RH)' if res['mirrored'] else 'Нет'}.\n"
                f"Размер: {res['mdl_size'] // 1024} КБ | Файл: {Path(res['mdl_path']).name}",
            )

        self._run_async(
            "Зеркалирование руки (LH ↔ RH)..." if mirror else "Запекание $origin в v_-модель...",
            bake_viewmodel_origin_and_mirror,
            _done,
            self.mdl.path, work, out, off, yaw, mirror,
        )

    # --- v1.4.0 Launchers: MDL Doctor, Hitbox Fair-Play & Modern 3D/PBR Porter ---
    def _open_mdl_doctor_dlg(self) -> None:
        dlg = MdlDoctorDialog(self.mdl, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=False))
        dlg.exec()

    def _open_hitbox_fairplay_dlg(self) -> None:
        if not self.mdl:
            QMessageBox.information(self, "Контроль честности хитбоксов", "Сначала откройте модель игрока .mdl CS 1.6.")
            return
        dlg = HitboxFairplayDialog(self.viewport, self.mdl, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_modern_port_dlg(self) -> None:
        dlg = ModernPortWizardDialog(parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), is_new_source=True, preserve_camera=False))
        dlg.exec()

    # --- v1.5.0 Launchers: Inspect/Anim Master, Weapon Skin Generator, Deep MDL Diff Inspector ---
    def _open_inspect_anim_dlg(self) -> None:
        if not self.mdl:
            QMessageBox.information(self, "Мастер осмотра (Inspect)", "Сначала откройте модель оружия .mdl CS 1.6.")
            return
        dlg = InspectAnimDialog(self.mdl, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_weapon_skin_dlg(self) -> None:
        if not self.mdl or not self.mdl.textures:
            QMessageBox.information(self, "Генератор скинов оружия", "Сначала откройте модель .mdl с текстурами.")
            return
        dlg = WeaponSkinGeneratorDialog(self.mdl, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_mdl_diff_dlg(self, pair: tuple[str, str] | None = None) -> None:
        dlg = MdlDiffInspectorDialog(self.mdl, parent=self, pair=pair or None)

        def _compare_pair(pa: str, pb: str) -> None:
            self._load_mdl(Path(pa), is_new_source=True, preserve_camera=False)
            try:
                mb = parse_mdl(pb, decode_animations=True)
                self.viewport.set_compare_models([mb], mode="side_by_side")
                self._log(f"3D-сравнение Side-by-Side: {Path(pa).name} ↔ {Path(pb).name}")
            except Exception as exc:
                QMessageBox.warning(self, "3D-сравнение", friendly_error(exc))

        dlg.compare3dRequested.connect(_compare_pair)
        dlg.exec()

    # --- v1.6.0 Launchers: Material Master, AMXX ReAPI Generator, Auto-Lay w_ Flat ---
    def _open_material_master_dlg(self) -> None:
        if not self.mdl or not self.mdl.textures:
            QMessageBox.information(self, "Мастер материалов", "Сначала откройте модель .mdl с текстурами.")
            return
        dlg = MaterialMasterDialog(self.mdl, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_amxx_gen_dlg(self) -> None:
        dlg = AmxxPluginGenDialog(self.mdl, parent=self)
        dlg.exec()

    def _auto_lay_w_flat(self) -> None:
        if not self.mdl:
            QMessageBox.information(self, "Укладка w_-модели", "Сначала откройте w_-модель оружия или пропа.")
            return
        work = self._next_work("w_flat")
        out = work / f"{self.mdl.path.stem}_flat.mdl"

        def _done(res: dict[str, Any]) -> None:
            self._load_mdl(Path(res["mdl_path"]), preserve_camera=False)
            QMessageBox.information(
                self,
                "w_-модель уложена на пол",
                f"Габариты (X×Y×Z): {res['before_extents']} → {res['after_extents']}\n"
                f"Нижняя точка строго на полу Z = 0.00, пересчитан точный $bbox.",
            )

        self._run_async(
            f"Авто-укладка {self.mdl.path.name} плашмя на пол (Z = 0)...",
            auto_lay_w_model_flat,
            _done,
            self.mdl.path,
            work,
            out,
        )

    # --- v1.7.0 / v3.0.0: Simple Beginner Mode + Categorized Quick Start Hub + Dedicated Studios ---

    def _build_tab_quickstart(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.edQuickSearch = QLineEdit()
        self.edQuickSearch.setPlaceholderText("Поиск: свечение, пак, звук, карта")
        self.edQuickSearch.setClearButtonEnabled(True)
        self.edQuickSearch.addAction(get_icon("search", "text3", 16), QLineEdit.ActionPosition.LeadingPosition)
        self.edQuickSearch.setMinimumHeight(32)
        lay.addWidget(self.edQuickSearch)
        self.taskGrid = ToolGrid(max_columns=1, compact=True)
        self.taskGrid.chosen.connect(self._run_command)
        self.edQuickSearch.textChanged.connect(self.taskGrid.set_filter)
        self.edQuickSearch.returnPressed.connect(self._run_first_task)
        lay.addWidget(self.taskGrid, 1)
        return w

    def _run_first_task(self) -> None:
        key = self.taskGrid.first_visible()
        if self.edQuickSearch.text().strip() and key:
            self._run_command(key)

    def _apply_ui_mode(self, mode: str, save: bool = True) -> None:
        self.ui_mode = "pro" if str(mode).lower() == "pro" else "simple"
        is_simple = self.ui_mode == "simple"
        if save:
            self.settings.setValue("ui_mode", self.ui_mode)
        for name, b in self._mode_buttons.items():
            b.setChecked(name == self.ui_mode)
        self.actSimpleUi.blockSignals(True)
        self.actSimpleUi.setChecked(is_simple)
        self.actSimpleUi.blockSignals(False)
        self._proButton.setVisible(not is_simple)
        self._header.refit()
        self._gb_scene_tree.setVisible(not is_simple)
        self.btnToggleTimelineDetails.blockSignals(True)
        self.btnToggleTimelineDetails.setChecked(not is_simple)
        self.btnToggleTimelineDetails.blockSignals(False)
        self._toggle_timeline_details(not is_simple)
        if is_simple and self.rightTabs.currentIndex() not in SIMPLE_TABS:
            self.rightTabs.setCurrentIndex(TAB_TASKS)
        self.toolRail.set_visible_tabs(SIMPLE_TABS if is_simple else None)
        self._sync_shell()
        self._update_beginner_guide()

    def _run_command(self, key: str) -> None:
        """Single entry point for menus, cards, toolbar and the command palette."""
        window_actions = {
            "@open": self._dlg_open_file, "@save": self._dlg_save_mdl, "@export": self._dlg_export_format,
            "@primitive": self._dlg_create_primitive, "@theme": self._toggle_theme, "@mode": self._toggle_ui_mode, "@lang": self._toggle_lang,
        }
        if key in window_actions:
            window_actions[key]()
            return
        cmd = BY_KEY.get(key)
        if cmd is None:
            return
        if cmd.needs_model and not self._ensure_mdl_open(f"{cmd.title}: выберите модель .mdl"):
            return
        if self.mdl is not None:
            self.centerStack.setCurrentIndex(1)
            self._sync_shell()
        self._recent_commands = [key] + [k for k in self._recent_commands if k != key][:7]
        self.settings.setValue("recent_commands", self._recent_commands)

        def tab(i: int):
            return lambda: self.rightTabs.setCurrentIndex(i)

        handlers = {
            "optimize": tab(0), "merge_models": tab(1), "team_recolor": tab(2), "geometry": tab(5), "rig": tab(6), "qc_editor": tab(9),
            "skin_pack": self._open_skin_pack_manager, "skin_kitbash": self._open_skin_kitbash_dlg,
            "bone_rig_paint": self._open_bone_rig_paint_dlg, "mdl_geom_doctor": self._open_mdl_geom_doctor_dlg,
            "hitbox_fairplay": self._open_hitbox_fairplay_dlg, "anim_donor": self._open_anim_donor_dlg,
            "inspect_anim": self._open_inspect_anim_dlg, "seq_events": self._open_seq_events_dlg, "combat_sim": self._open_combat_sim_dlg,
            "doctor_fairplay": self._open_mdl_doctor_dlg, "validate": self._run_validator_tab, "mdl_diff": self._open_mdl_diff_dlg,
            "compare": self._dlg_compare_model, "port_3d": self._open_modern_port_dlg, "cso_adapter": self._open_cso_adapter_dlg,
            "vpw_wizard": self._open_vpw_wizard,
            "overlay_meshes": self._activate_overlay_mesh_tab, "animated_glow": self._open_animated_glow_dlg,
            "decal_logo": self._activate_decal_mode, "decal_3d_proj": self._open_decal_3d_proj_dlg, "paint_3d": self._activate_paint_mode,
            "weapon_skins": self._open_weapon_skin_dlg, "skin_readability": self._open_skin_readability_dlg,
            "texture_remaster": self._open_texture_remaster_dlg, "material_master": self._open_material_master_dlg,
            "uv_editor": self._open_uv_editor_dlg, "palette": self._open_palette_dlg, "wad_manager": self._open_wad_dlg,
            "sprite_studio": self._open_spr_dlg, "crosshair_studio": self._open_crosshair_studio_dlg, "spray_creator": self._open_spray_creator_dlg,
            "hud_icon_editor": self._open_hud_icon_editor_dlg, "weaponlist_editor": self._open_weaponlist_editor_dlg,
            "hud_message_designer": self._open_hud_message_designer_dlg,
            "bsp_studio": self._open_bsp_studio_dlg, "bsp_ad_cleaner": lambda: self._open_bsp_studio_dlg(initial_tab=5),
            "bsp_csg_studio": self._open_bsp_csg_studio_dlg,
            "bsp_batch_ads": lambda: self._open_map_tools_pro_dlg(0), "bsp_entities": lambda: self._open_map_tools_pro_dlg(1),
            "bsp_overview": lambda: self._open_map_tools_pro_dlg(2), "bsp_spawns_csdm": lambda: self._open_map_tools_pro_dlg(3),
            "bsp_embed_wads": lambda: self._open_map_tools_pro_dlg(4), "maps_preflight": lambda: self._open_map_tools_pro_dlg(5),
            "skybox_studio": self._open_skybox_studio_dlg, "sound_studio": self._open_sound_studio_dlg,
            "server_auditor": self._open_server_auditor_dlg, "fps_profiler": self._open_fps_profiler_dlg, "server_opt": self._open_server_opt,
            "batch": self._open_batch_dlg, "fastdl_manager": self._open_fastdl_manager_dlg, "motd_builder": self._open_motd_builder_dlg,
            "export_amxx": self._dlg_export_amxx_all, "weapon_pack": self._open_weapon_pack_dlg, "hats_pack": self._open_hats_pack_dlg,
            "amxx_plugin": self._open_amxx_gen_dlg, "library": self._open_library_dlg, "render": self._open_render_dlg,
            "presets_updates": lambda: self._open_presets_updates_dlg(0), "mcp_server": lambda: self._open_mcp_hl1_dlg(0),
            "hl1_profile": lambda: self._open_mcp_hl1_dlg(1),
            "anim_editor": lambda: self._open_v38_model_dlg("AnimEditorDialog"), "pose_check": lambda: self._open_v38_model_dlg("PoseCheckDialog"),
            "cloth_sway": lambda: self._open_v38_model_dlg("SwayDialog"),
            "precache_counter": self._open_precache_dlg, "build_diff": self._open_build_diff_dlg, "deploy": self._open_deploy_dlg,
        }
        handlers[key]()

    def _toggle_ui_mode(self) -> None:
        self._apply_ui_mode("pro" if self.ui_mode == "simple" else "simple", save=True)

    def _ensure_mdl_open(self, prompt_title: str) -> bool:
        if self.mdl is not None:
            return True
        f, _ = QFileDialog.getOpenFileName(self, prompt_title, "", "CS 1.6 MDL (*.mdl *.MDL)")
        if not f:
            return False
        self.open_any_file(f)
        return self.mdl is not None

    def _open_quick_start_dlg(self) -> None:
        cur_nm = self.mdl.path.name if self.mdl else ""
        dlg = QuickStartWizardDialog(cur_nm, simple_mode=(self.ui_mode == "simple"), parent=self)
        dlg.actionChosen.connect(self._run_command)
        dlg.exec()
        want_simple = dlg.chkSimple.isChecked()
        if want_simple != (self.ui_mode == "simple"):
            self._apply_ui_mode("simple" if want_simple else "pro", save=True)

    def _preview_pack_submodel(self, bp_idx: int, sm_idx: int) -> None:
        if not self.mdl or not (0 <= bp_idx < len(self.mdl.bodyparts)):
            return
        bp = self.mdl.bodyparts[bp_idx]
        if not (0 <= sm_idx < len(bp.submodels)):
            return
        self.cbBodyPart.blockSignals(True)
        self.cbBodyPart.setCurrentIndex(bp_idx)
        self.cbBodyPart.blockSignals(False)
        self._sync_submodel_combo()
        if 0 <= sm_idx < self.cbSubmodel.count():
            self.cbSubmodel.setCurrentIndex(sm_idx)

    def _open_skin_pack_manager(self) -> None:
        if not self._ensure_mdl_open("Выберите готовый пак скинов (.mdl), например cs-sparta_ct_1.mdl"):
            return
        assert self.mdl is not None
        dlg = SkinPackManagerDialog(self.mdl, parent=self)
        dlg.previewSubmodelRequested.connect(self._preview_pack_submodel)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_skin_kitbash_dlg(self) -> None:
        if not self._ensure_mdl_open("Выберите скин игрока (.mdl), в который нужно вшить шапку / крылья / рюкзак"):
            return
        assert self.mdl is not None
        dlg = SkinKitbashDialog(self.mdl, viewport=self.viewport, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        try:
            dlg.exec()
        finally:
            self.viewport.set_kitbash_accessory(None)

    def _open_bsp_studio_dlg(self, initial_bsp: str | None = None, initial_tab: int = 0) -> None:
        dlg = BspStudioDialog(initial_bsp=initial_bsp, initial_tab=initial_tab, parent=self)
        dlg.exec()

    def _open_bsp_csg_studio_dlg(self, initial_bsp: str = "", initial_tab: int = 0) -> None:
        from sparta_studio.ui.v39_bsp_csg_dialog import BspCsgStudioDialog

        dlg = BspCsgStudioDialog(parent=self, initial_bsp=initial_bsp, initial_tab=initial_tab)
        dlg.exec()

    def _open_sound_studio_dlg(self, initial_audio: str | None = None) -> None:
        dlg = SoundStudioDialog(initial_audio=initial_audio, parent=self)
        dlg.exec()

    def _open_spray_creator_dlg(self) -> None:
        dlg = SprayCreatorDialog(parent=self)
        dlg.exec()

    def _open_crosshair_studio_dlg(self) -> None:
        dlg = CrosshairStudioDialog(parent=self)
        dlg.exec()

    def _open_skybox_studio_dlg(self) -> None:
        dlg = SkyboxStudioDialog(parent=self)
        dlg.exec()

    def _open_server_auditor_dlg(self) -> None:
        dlg = ServerAuditorDialog(parent=self)
        dlg.exec()

    def _open_decal_3d_proj_dlg(self) -> None:
        if not self._ensure_mdl_open("Сначала откройте модель .mdl для 3D-проекции PNG"):
            return
        assert self.mdl is not None
        proj_meshes = self.viewport.get_visible_projection_meshes()
        sel_body = list(self.viewport.primary.selected_body) if self.viewport.primary else None
        sel_skin = self.viewport.primary.selected_skin if self.viewport.primary else 0
        dlg = Decal3DProjectorDialog(
            self.mdl,
            projection_meshes=proj_meshes or None,
            selected_body=sel_body,
            selected_skin=sel_skin,
            parent=self,
        )
        dlg.previewCanvasesReady.connect(self._on_decal_3d_live_preview)
        dlg.applyToLayerRequested.connect(self._on_decal_3d_apply_to_layer)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _on_decal_3d_live_preview(self, canvases: dict, mat_key: str) -> None:
        if not self.mdl or not canvases:
            return
        temp_lyr = OverlayLayerSpec(
            name="3D-Превью",
            material_key=mat_key,
            offset_units=0.12,
            visible=True,
            canvases={int(k): v.copy() for k, v in canvases.items()},
        )
        bp_i = max(0, self.cbBodyPart.currentIndex())
        sm_i = max(0, self.cbSubmodel.currentIndex())
        sf = self.viewport.primary.selected_skin if self.viewport.primary else 0
        sel_body = list(self.viewport.primary.selected_body) if self.viewport.primary else None
        items = build_live_gl_preview_for_layers(
            self.mdl, [temp_lyr], bp_idx=bp_i, sm_idx=sm_i, skin_family=sf, selected_body=sel_body,
        )
        self.viewport.set_overlay_preview_meshes(items)

    def _on_decal_3d_apply_to_layer(self, canvases: dict, mat_key: str, name: str) -> None:
        if not self.mdl or not canvases:
            return
        lyr = OverlayLayerSpec(
            name=name or "3D-Проекция PNG",
            material_key=mat_key,
            offset_units=0.10,
            visible=True,
            canvases={int(k): v.copy() for k, v in canvases.items()},
        )
        self._overlay_layers.append(lyr)
        self._activate_overlay_mesh_tab()
        self._ovl_refresh_layers_list(keep_row=len(self._overlay_layers) - 1)
        self._ovl_refresh_gl_preview()
        self._say("3D-проекция PNG добавлена в слои. Нажмите «Сохранить слои в модель» или доработайте.")

    def _open_animated_glow_dlg(self) -> None:
        dlg = AnimatedGlowDialog(self.mdl, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_weapon_pack_dlg(self) -> None:
        dlg = WeaponPackBuilderDialog(self.mdl, parent=self)
        dlg.exec()

    def _open_cso_adapter_dlg(self) -> None:
        dlg = CsoAdapterDialog(self.mdl, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_bone_rig_paint_dlg(self) -> None:
        if not self._ensure_mdl_open("Сначала откройте модель .mdl для 3D-кисти привязки к костям"):
            return
        assert self.mdl is not None
        bp_i = max(0, self.cbBodyPart.currentIndex()) if hasattr(self, "cbBodyPart") else 0
        sm_i = max(0, self.cbSubmodel.currentIndex()) if hasattr(self, "cbSubmodel") else 0
        dlg = BoneRigPaintDialog(self.mdl, bp_idx=bp_i, sm_idx=sm_i, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_fastdl_manager_dlg(self) -> None:
        dlg = FastDlManagerDialog(parent=self)
        dlg.exec()

    def _open_combat_sim_dlg(self) -> None:
        dlg = CombatSimulatorDialog(self.mdl, parent=self)
        dlg.exec()

    def _open_hats_pack_dlg(self) -> None:
        dlg = HatsPackBuilderDialog(parent=self)
        dlg.exec()

    def _open_texture_remaster_dlg(self) -> None:
        if not self._ensure_mdl_open("Сначала откройте модель .mdl для HD-ремастера текстур"):
            return
        assert self.mdl is not None
        t_idx = max(0, min(len(self.mdl.textures) - 1, self.selected_tex_idx)) if self.mdl.textures else 0
        dlg = TextureRemasterDialog(self.mdl, initial_tex_idx=t_idx, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_anim_donor_dlg(self) -> None:
        if not self._ensure_mdl_open("Сначала откройте модель .mdl для переноса или твика анимаций"):
            return
        assert self.mdl is not None
        dlg = AnimDonorTweakerDialog(self.mdl, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_v38_model_dlg(self, name: str) -> None:
        """Animation editor, check on all animations, cloth movement."""
        from sparta_studio.ui import v38_anim_dialogs

        assert self.mdl is not None
        try:
            dlg = getattr(v38_anim_dialogs, name)(self.mdl, parent=self)
        except Exception as exc:
            QMessageBox.warning(self, "Окно не открыто", friendly_error(exc))
            return
        if hasattr(dlg, "mdlUpdated"):
            dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        follow: list[str] = []
        if hasattr(dlg, "toolRequested"):
            dlg.toolRequested.connect(follow.append)
        dlg.exec()
        for key in follow:
            self._run_command(key)

    def _open_precache_dlg(self) -> None:
        from sparta_studio.ui.v38_server_dialogs import PrecacheDialog

        PrecacheDialog(parent=self).exec()

    def _open_build_diff_dlg(self) -> None:
        from sparta_studio.ui.v38_server_dialogs import BuildDiffDialog

        dlg = BuildDiffDialog(parent=self)
        folders: list[str] = []
        dlg.deployRequested.connect(folders.append)
        dlg.compareRequested.connect(lambda a, b: self._open_mdl_diff_dlg((a, b)))
        dlg.exec()
        if folders:
            self._open_deploy_dlg(folders[0])

    def _open_deploy_dlg(self, folder: str = "") -> None:
        from sparta_studio.ui.v38_server_dialogs import DeployDialog

        DeployDialog(folder, parent=self).exec()

    def _open_presets_updates_dlg(self, tab_idx: int = 0) -> None:
        dlg = PresetsAndUpdatesDialog(initial_tab=tab_idx, parent=self)
        dlg.presetLaunchRequested.connect(self._launch_community_preset)
        dlg.exec()

    def _open_mcp_hl1_dlg(self, tab_idx: int = 0) -> None:
        cur_prof = str(self.cbValProfile.currentData() or "steam_cs16") if hasattr(self, "cbValProfile") else "steam_cs16"
        dlg = McpAndHl1Dialog(current_mdl=self.mdl, initial_tab=tab_idx, active_profile=cur_prof, parent=self)
        dlg.profileSelected.connect(self._set_validation_profile_key)
        dlg.modelOpenRequested.connect(lambda p: self._load_mdl(Path(p)))
        dlg.exec()

    def _open_map_tools_pro_dlg(self, tab_idx: int = 0) -> None:
        dlg = MapToolsProDialog(initial_tab=tab_idx, parent=self)
        dlg.exec()

    def _open_fps_profiler_dlg(self) -> None:
        dlg = ServerFpsProfilerDialog(parent=self)
        dlg.exec()

    def _open_skin_readability_dlg(self) -> None:
        dlg = SkinReadabilityDialog(mdl=self.mdl, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_hud_icon_editor_dlg(self) -> None:
        dlg = HudIconEditorDialog(current_mdl=self.mdl, parent=self)
        dlg.exec()

    def _open_motd_builder_dlg(self) -> None:
        dlg = MotdBuilderDialog(parent=self)
        dlg.exec()

    def _open_mdl_geom_doctor_dlg(self) -> None:
        dlg = MdlGeometryDoctorDialog(mdl=self.mdl, parent=self)
        dlg.mdlUpdated.connect(lambda p: self._load_mdl(Path(p), preserve_camera=True))
        dlg.exec()

    def _open_weaponlist_editor_dlg(self) -> None:
        dlg = WeaponListEditorDialog(current_mdl=self.mdl, parent=self)
        dlg.exec()

    def _open_hud_message_designer_dlg(self) -> None:
        dlg = HudMessageDesignerDialog(parent=self)
        dlg.exec()

    def _set_validation_profile_key(self, profile_key: str) -> None:
        if hasattr(self, "cbValProfile"):
            idx = self.cbValProfile.findData(profile_key)
            if idx >= 0:
                self.cbValProfile.setCurrentIndex(idx)
        self._say(f"Профиль валидации: {COMPATIBILITY_PROFILES.get(profile_key, {}).get('name_ru', profile_key)}")

    def _launch_community_preset(self, preset: dict[str, Any]) -> None:
        tool = str(preset.get("tool_action") or preset.get("tool") or "")
        mapping = {
            "animated_glow": "animated_glow",
            "bsp_seasonal": "bsp_studio",
            "bsp_studio": "bsp_studio",
            "texture_remaster": "texture_remaster",
            "hats_pack": "hats_pack",
            "fastdl_manager": "fastdl_manager",
            "combat_sim": "combat_sim",
            "bone_rig_paint": "bone_rig_paint",
            "anim_donor": "anim_donor",
            "cso_adapter": "cso_adapter",
            "weapon_pack": "weapon_pack",
            "decal_3d_proj": "decal_3d_proj",
            "overlay_meshes": "overlay_meshes",
        }
        action = mapping.get(tool)
        if action:
            self._say(f"Загружен пресет «{preset.get('name', '')}» → открываем инструмент...")
            self._run_command(action)

    # ------------------------------------------------------------------
    # v3.1.0: Beginner Context Guide Ribbon + Multi-Layer Overlay Meshes (Грим / Свечение / Плазма)
    # ------------------------------------------------------------------

    def _update_beginner_guide(self, _tab_idx: int | None = None) -> None:
        idx = self.rightTabs.currentIndex()
        title = TOOL_TITLES[idx]
        hint = TOOL_HINTS[idx]
        if idx == TAB_TASKS and self.mdl is not None:
            hint = f"Открыта {self.mdl.path.name}. Выберите, что с ней сделать."
        self.lblToolTitle.setText(title)
        self.lblBeginnerGuide.setText(hint)

    def _activate_overlay_mesh_tab(self) -> None:
        if not self._ensure_mdl_open("Выберите модель .mdl (оружие или игрок), на которую нужно добавить слои грима / свечения"):
            return
        self.rightTabs.setCurrentIndex(11)
        if not self._overlay_layers:
            self._ovl_add_layer("fullbright_masked", auto_paint=True)
        self._update_beginner_guide()

    def _build_tab_overlay_meshes(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(6)
        lay.setContentsMargins(8, 8, 10, 8)

        # --- Block 1: Multi-Layer Stack ---
        gb1 = QGroupBox("1. Слои")
        v1 = QVBoxLayout(gb1)
        v1.setSpacing(6)

        add_grid = QGridLayout()
        add_grid.setSpacing(5)
        bAddGlow = QPushButton("Свечение")
        bAddGlow.setIcon(get_icon("spark", "#FFFFFF", 15, "#FFE38A"))
        bAddGlow.setProperty("accent", "soft")
        bAddGlow.setMinimumHeight(31)
        bAddGlow.setCursor(Qt.CursorShape.PointingHandCursor)
        bAddGlow.setToolTip("Новый слой с Fullbright + {masked}: плазма в обойме, светящиеся глаза, неон-грим в темноте.")
        bAddGlow.clicked.connect(lambda: self._ovl_add_layer("fullbright_masked", auto_paint=True))

        bAddAdd = QPushButton("Аура")
        bAddAdd.setIcon(get_icon("aura", "#EAFBFF", 15, "#6CE5FF"))
        bAddAdd.setMinimumHeight(31)
        bAddAdd.setCursor(Qt.CursorShape.PointingHandCursor)
        bAddAdd.setToolTip("Новый полупрозрачный слой свечения / энергии / огня (чёрный цвет 100% невидим в CS 1.6)")
        bAddAdd.clicked.connect(lambda: self._ovl_add_layer("additive_glow", auto_paint=True))

        bAddMakeup = QPushButton("Грим")
        bAddMakeup.setIcon(get_icon("mask", "#D8E5F7", 15, "#F0BA49"))
        bAddMakeup.setMinimumHeight(30)
        bAddMakeup.setCursor(Qt.CursorShape.PointingHandCursor)
        bAddMakeup.setToolTip("Новый слой с честными тенями карты ({masked}): грим на лице, шрамы, кровь, камуфляж")
        bAddMakeup.clicked.connect(lambda: self._ovl_add_layer("normal_masked", auto_paint=True))

        bAddExt3d = QPushButton("3D-меш")
        bAddExt3d.setIcon(get_icon("cube", "#D8E5F7", 15, "#5DA6FF"))
        bAddExt3d.setMinimumHeight(30)
        bAddExt3d.setCursor(Qt.CursorShape.PointingHandCursor)
        bAddExt3d.setToolTip("Прикрепить готовый внешний 3D-меш (.mdl/.obj/.glb/.stl) со своей текстурой и флагами")
        bAddExt3d.clicked.connect(self._ovl_add_external_mesh_layer)

        add_grid.addWidget(bAddGlow, 0, 0)
        add_grid.addWidget(bAddAdd, 0, 1)
        add_grid.addWidget(bAddMakeup, 1, 0)
        add_grid.addWidget(bAddExt3d, 1, 1)
        v1.addLayout(add_grid)

        self.listOvlLayers = QListWidget()
        self.listOvlLayers.setMinimumHeight(86)
        self.listOvlLayers.setMaximumHeight(124)
        self.listOvlLayers.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listOvlLayers.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.listOvlLayers.currentRowChanged.connect(self._ovl_on_layer_selected)
        v1.addWidget(self.listOvlLayers)

        lblBaseLock = QLabel("Исходная модель всегда остаётся под слоями без изменений.")
        lblBaseLock.setWordWrap(True)
        set_qss(lblBaseLock, "color: #7E92AE; font-size: 10.5px; background: transparent;")
        v1.addWidget(lblBaseLock)

        lr_row = QHBoxLayout()
        lr_row.setSpacing(4)
        self.btnOvlVis = QPushButton("Скрыть")
        self.btnOvlVis.clicked.connect(self._ovl_toggle_visible)
        self.btnOvlUp = QPushButton(); self.btnOvlUp.setToolTip("Слой выше"); self.btnOvlUp.clicked.connect(lambda: self._ovl_move_layer(-1))
        self.btnOvlDown = QPushButton(); self.btnOvlDown.setToolTip("Слой ниже"); self.btnOvlDown.clicked.connect(lambda: self._ovl_move_layer(1))
        for b, icon in ((self.btnOvlUp, "up"), (self.btnOvlDown, "down")):
            b.setIcon(get_icon(icon, size=16))
            b.setFixedWidth(38)
            b.setAccessibleName(b.toolTip())
        self.btnOvlDel = QPushButton("Удалить")
        self.btnOvlDel.setIcon(get_icon("trash", size=15, accent="red"))
        self.btnOvlDel.clicked.connect(self._ovl_delete_layer)
        lr_row.addWidget(self.btnOvlVis, 1); lr_row.addWidget(self.btnOvlUp); lr_row.addWidget(self.btnOvlDown); lr_row.addWidget(self.btnOvlDel, 1)
        self._ovl_sync_layer_buttons()
        v1.addLayout(lr_row)
        lay.addWidget(gb1)

        # --- Block 2: Fit PNG (Recommended!) / Export PNG + Live Sync / 3D Paint / Color Isolation ---
        gb2 = QGroupBox("2. Рисунок")
        v2 = QVBoxLayout(gb2)
        v2.setSpacing(6)

        bFitPng = QPushButton("Подогнать картинку PNG...")
        bFitPng.setIcon(get_icon("image_fit", "#FFFFFF", 16, "#FFF2C2"))
        bFitPng.setProperty("accent", "sparta")
        bFitPng.setMinimumHeight(34)
        bFitPng.setCursor(Qt.CursorShape.PointingHandCursor)
        bFitPng.setToolTip(
            "Самый удобный способ. Откроет визуальный 2D-редактор поверх текстуры + UV-сетки:\n"
            "перетащите готовый PNG/JPG, уберите фон, подгоните размер/поворот мышью и смотрите живое 3D!"
        )
        bFitPng.clicked.connect(self._ovl_open_png_fitter)
        v2.addWidget(bFitPng)

        v34_ovl_row = QHBoxLayout()
        v34_ovl_row.setSpacing(5)
        bProj3D = QPushButton("3D-проекция...")
        bProj3D.setIcon(get_icon("target", "#DCE6F5", 14, "#F0BA49"))
        bProj3D.setCursor(Qt.CursorShape.PointingHandCursor)
        bProj3D.setToolTip("Бесшовная 3D-проекция PNG прямо по 3D-модели через все швы UV и несколько текстур.")
        bProj3D.clicked.connect(self._open_decal_3d_proj_dlg)

        bAnimGlow = QPushButton("Живая плазма...")
        bAnimGlow.setIcon(get_icon("bolt", "#DCE6F5", 14, "#00F0FF"))
        bAnimGlow.setCursor(Qt.CursorShape.PointingHandCursor)
        bAnimGlow.setToolTip("Превратить слой свечения в анимированную живую плазму / огонь / RGB (SkinFamilies + ReAPI).")
        bAnimGlow.clicked.connect(self._open_animated_glow_dlg)
        v34_ovl_row.addWidget(bProj3D, 1)
        v34_ovl_row.addWidget(bAnimGlow, 1)
        v2.addLayout(v34_ovl_row)

        exp_sync_row = QHBoxLayout()
        exp_sync_row.setSpacing(5)
        self.btnOvlExportPng = QPushButton(" Экспорт PNG ▾")
        self.btnOvlExportPng.setIcon(get_icon("export_png", "#DCE6F5", 14, "#F0BA49"))
        self.btnOvlExportPng.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btnOvlExportPng.setToolTip("Экспортировать текстуру, UV-шаблон, прозрачный слой PNG или комплект для Photoshop с авто-обновлением")
        self.btnOvlExportPng.clicked.connect(self._ovl_show_export_png_menu)

        self.btnOvlLiveWatch = QPushButton("Следить за PNG")
        self.btnOvlLiveWatch.setIcon(get_icon("link", "#DCE6F5", 14, "#3BD484"))
        self.btnOvlLiveWatch.setCheckable(True)
        self.btnOvlLiveWatch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btnOvlLiveWatch.setToolTip(
            "Живая связь с PNG на диске: сохраняете файл в Photoshop / Paint.NET / GIMP (Ctrl+S) —\n"
            "и 3D-модель в SPARTA Studio обновляется автоматически за полсекунды."
        )
        self.btnOvlLiveWatch.clicked.connect(self._ovl_toggle_live_watch)
        exp_sync_row.addWidget(self.btnOvlExportPng, 1)
        exp_sync_row.addWidget(self.btnOvlLiveWatch, 1)
        v2.addLayout(exp_sync_row)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(4)
        self.btnOvlPaintMode = QPushButton("Рисовать")
        self.btnOvlPaintMode.setIcon(get_icon("brush", "#EAFBFF", 13, "#6CE5FF"))
        self.btnOvlPaintMode.setCheckable(True)
        self.btnOvlPaintMode.setToolTip("Включить рисование прямо мышью по 3D-модели (правая кнопка — двигать, «Камера» — вращать)")
        self.btnOvlPaintMode.clicked.connect(self._ovl_start_paint)

        self.btnOvlPickColorMode = QPushButton("По цвету")
        self.btnOvlPickColorMode.setIcon(get_icon("target", "#DCE6F5", 13, "#F0BA49"))
        self.btnOvlPickColorMode.setCheckable(True)
        self.btnOvlPickColorMode.setToolTip("Кликните по жидкости в обойме / глазам / полосе на 3D-модели — программа сама вырежет эту область в светящийся слой.")
        self.btnOvlPickColorMode.clicked.connect(self._ovl_start_pick_color)

        bOrbit = QPushButton("Камера")
        bOrbit.setIcon(get_icon("camera", "#DCE6F5", 13, "#9EB4D1"))
        bOrbit.setToolTip("Вернуться к обычному вращению камеры (Orbit)")
        bOrbit.clicked.connect(self._ovl_orbit_mode)

        mode_row.addWidget(self.btnOvlPaintMode, 1)
        mode_row.addWidget(self.btnOvlPickColorMode, 1)
        mode_row.addWidget(bOrbit, 1)
        v2.addLayout(mode_row)

        # 8 Vivid 1-click swatches with glowing circular color dots (zero OS emoji clutter!)
        sw_grid = QGridLayout()
        sw_grid.setSpacing(4)
        for s_idx, (s_lbl, s_hex) in enumerate(OVERLAY_BRUSH_SWATCHES):
            clean_sw = s_lbl.split(" ", 1)[1] if " " in s_lbl else s_lbl
            bs = QPushButton(f" {clean_sw}")
            bs.setIcon(make_color_dot_icon(s_hex, 13))
            bs.setCursor(Qt.CursorShape.PointingHandCursor)
            bs.setToolTip(f"Выбрать цвет {s_hex} для кисти и перекраски свечения")
            set_qss(bs,
                f"QPushButton {{ text-align: left; padding: 4px 8px; font-size: 11px; "
                f"background: #141B28; border: 1px solid #243146; border-radius: 6px; }} "
                f"QPushButton:hover {{ border-color: {s_hex}; background: #1A2436; }}"
            )
            bs.clicked.connect(lambda _=False, hx=s_hex: self._ovl_set_color(hx))
            sw_grid.addWidget(bs, s_idx // 2, s_idx % 2)
        v2.addLayout(sw_grid)

        t_row = QHBoxLayout()
        t_row.setSpacing(4)
        self.btnOvlCustomCol = ColorButton("#00F0FF")
        self.btnOvlCustomCol.clicked.connect(self._ovl_pick_custom_color)
        self.btnOvlEraser = QPushButton(" Ластик")
        self.btnOvlEraser.setIcon(get_icon("eraser", "#DCE6F5", 14, "#F0BA49"))
        self.btnOvlEraser.setCheckable(True)
        self.btnOvlEraser.clicked.connect(self._ovl_toggle_eraser)
        bUndoSt = QPushButton(" Отмена")
        bUndoSt.setIcon(get_icon("undo", "#DCE6F5", 14, "#F0BA49"))
        bUndoSt.setToolTip("Отменить последний мазок кисти на текущем слое")
        bUndoSt.clicked.connect(self._ovl_undo_stroke)
        t_row.addWidget(self.btnOvlCustomCol); t_row.addWidget(self.btnOvlEraser); t_row.addWidget(bUndoSt)
        v2.addLayout(t_row)

        f2 = QFormLayout()
        f2.setSpacing(4)
        self.spOvlRadius = QSpinBox(); self.spOvlRadius.setRange(1, 64); self.spOvlRadius.setValue(10); self.spOvlRadius.setSuffix(" px")
        self.spOvlHard = QSpinBox(); self.spOvlHard.setRange(10, 100); self.spOvlHard.setValue(75); self.spOvlHard.setSuffix("%")
        br_r = QHBoxLayout()
        br_r.addWidget(self.spOvlRadius); br_r.addWidget(QLabel("Жёсткость:")); br_r.addWidget(self.spOvlHard)
        f2.addRow("Кисть:", br_r)

        self.spOvlTol = QSpinBox(); self.spOvlTol.setRange(4, 90); self.spOvlTol.setValue(36)
        self.chkOvlConnected = QCheckBox("Только указанный участок"); self.chkOvlConnected.setChecked(True)
        self.chkOvlRecolorIso = QCheckBox("Перекрасить в выбранный цвет")
        self.chkOvlSym = QCheckBox("Рисовать симметрично")
        f2.addRow("Допуск:", self.spOvlTol)
        f2.addRow(self.chkOvlConnected)
        f2.addRow(self.chkOvlRecolorIso)
        f2.addRow(self.chkOvlSym)
        v2.addLayout(f2)

        png_row = QHBoxLayout()
        png_row.setSpacing(5)
        bLoadPng = QPushButton("Загрузить 1:1...")
        bLoadPng.setIcon(get_icon("open", "#DCE6F5", 14, "#39D2F7"))
        bLoadPng.setToolTip("Быстро натянуть готовую прозрачную PNG-маску ровно 1:1 на текущую текстуру слоя")
        bLoadPng.clicked.connect(self._ovl_load_png_mask)
        bUvPng = QPushButton("UV-редактор")
        bUvPng.setIcon(get_icon("hub", "#DCE6F5", 14, "#F0BA49"))
        bUvPng.setToolTip("Открыть 2D UV-редактор и инструменты развёртки")
        bUvPng.clicked.connect(self._open_uv_editor_dlg)
        png_row.addWidget(bLoadPng, 1); png_row.addWidget(bUvPng, 1)
        v2.addLayout(png_row)
        lay.addWidget(gb2)

        # --- Block 3: Material, Offset, Halo, Dark-Room Test & Binary Bake ---
        gb3 = QGroupBox("3. Материал и сохранение")
        f3 = QFormLayout(gb3)
        f3.setSpacing(6)

        self.cbOvlMat = QComboBox()
        self.cbOvlMat.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cbOvlMat.setMinimumContentsLength(10)
        for mk, mcfg in OVERLAY_MATERIAL_PRESETS.items():
            self.cbOvlMat.addItem(mcfg["name_ru"], mk)
        self.cbOvlMat.currentIndexChanged.connect(self._ovl_on_props_changed)
        f3.addRow("Материал:", self.cbOvlMat)

        self.lblOvlMatHint = QLabel(OVERLAY_MATERIAL_PRESETS["fullbright_masked"]["hint_ru"])
        self.lblOvlMatHint.setWordWrap(True)
        set_qss(self.lblOvlMatHint, "color: #8CA2BF; font-size: 10.5px; background: transparent;")
        f3.addRow(self.lblOvlMatHint)

        self.spOvlOffset = QDoubleSpinBox()
        self.spOvlOffset.setRange(0.02, 1.00)
        self.spOvlOffset.setSingleStep(0.02)
        self.spOvlOffset.setDecimals(2)
        self.spOvlOffset.setValue(0.10)
        self.spOvlOffset.setToolTip("На сколько юнитов приподнять новый меш над базовой поверхностью (убирает мерцание Z-fighting и разделяет слои)")
        self.spOvlOffset.valueChanged.connect(self._ovl_on_props_changed)

        self.spOvlHalo = QSpinBox()
        self.spOvlHalo.setRange(0, 12)
        self.spOvlHalo.setValue(0)
        self.spOvlHalo.setSuffix(" px")
        self.spOvlHalo.setToolTip("Мягкий светящийся ореол вокруг нарисованной плазмы / неона")
        self.spOvlHalo.valueChanged.connect(self._ovl_on_props_changed)

        oh_row = QHBoxLayout()
        oh_row.addWidget(self.spOvlOffset)
        oh_row.addWidget(QLabel("Ореол:"))
        oh_row.addWidget(self.spOvlHalo)
        f3.addRow("Высота:", oh_row)

        self.btnOvlDarkTest = QPushButton("Проверить в темноте")
        self.btnOvlDarkTest.setIcon(get_icon("bulb", "#DCE6F5", 15, "#39D2F7"))
        self.btnOvlDarkTest.setCheckable(True)
        self.btnOvlDarkTest.setMinimumHeight(33)
        self.btnOvlDarkTest.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btnOvlDarkTest.setToolTip("Гасит свет в 3D-окне (Тёмный тоннель): базовая модель темнеет, а Fullbright / Additive слои ярко светятся.")
        self.btnOvlDarkTest.clicked.connect(self._ovl_toggle_dark_test)
        f3.addRow(self.btnOvlDarkTest)

        bBakeOvl = QPushButton("Сохранить слои в модель")
        bBakeOvl.setIcon(get_icon("save", "#E8FFF1", 16, "#7CF2AD"))
        bBakeOvl.setProperty("accent", "ok")
        bBakeOvl.setMinimumHeight(38)
        bBakeOvl.setCursor(Qt.CursorShape.PointingHandCursor)
        bBakeOvl.setToolTip("Мгновенно (<0.3 сек, без studiomdl.exe) добавляет новые меши со своими 256-цветными текстурами и флагами в .mdl — оригинал не трогается.")
        bBakeOvl.clicked.connect(self._ovl_bake_all_layers)
        f3.addRow(bBakeOvl)
        lay.addWidget(gb3)

        # --- Block 4: Existing Baked Meshes Inspector ---
        gb4 = QGroupBox("4. Меши в файле")
        v4 = QVBoxLayout(gb4)
        v4.setSpacing(5)
        self.listBakedMeshes = QListWidget()
        self.listBakedMeshes.setMinimumHeight(70)
        self.listBakedMeshes.setMaximumHeight(115)
        self.listBakedMeshes.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listBakedMeshes.setTextElideMode(Qt.TextElideMode.ElideRight)
        v4.addWidget(self.listBakedMeshes)
        bRmBaked = QPushButton("Удалить выбранный меш")
        bRmBaked.setIcon(get_icon("trash", "#DCE6F5", 14, "#E85D68"))
        bRmBaked.setToolTip("Безопасно удаляет выбранный оверлей-меш из файла .mdl (базовые меши модели защищены)")
        bRmBaked.clicked.connect(self._ovl_remove_baked_mesh)
        v4.addWidget(bRmBaked)
        lay.addWidget(gb4)

        lay.addStretch(1)
        return w

    def _ovl_current_layer(self) -> OverlayLayerSpec | None:
        if not hasattr(self, "listOvlLayers"):
            return None
        row = self.listOvlLayers.currentRow()
        if 0 <= row < len(self._overlay_layers):
            return self._overlay_layers[row]
        return None

    def _ovl_refresh_layers_list(self, keep_row: int | None = None) -> None:
        if not hasattr(self, "listOvlLayers"):
            return
        cur = keep_row if keep_row is not None else self.listOvlLayers.currentRow()
        self.listOvlLayers.blockSignals(True)
        self.listOvlLayers.clear()
        for idx, lyr in enumerate(self._overlay_layers):
            pr = OVERLAY_MATERIAL_PRESETS.get(lyr.material_key, OVERLAY_MATERIAL_PRESETS["fullbright_masked"])
            vis_dot = "●" if lyr.visible else "○"
            short_mat = pr["short_ru"].split(" ", 1)[1] if " " in pr["short_ru"] else pr["short_ru"]
            if lyr.is_external:
                st_txt = f"3D: {Path(lyr.external_mesh_path or '').name}"
            else:
                tc = lyr.painted_tex_count()
                st_txt = f"текст.: {tc}" if tc > 0 else "рисуйте по 3D"
            item = QListWidgetItem(f"{vis_dot} #{idx + 1} {lyr.name}  ·  {short_mat} (+{lyr.offset_units:.2f}) [{st_txt}]")
            self.listOvlLayers.addItem(item)
        if self._overlay_layers:
            sel = max(0, min(len(self._overlay_layers) - 1, cur if cur >= 0 else len(self._overlay_layers) - 1))
            self.listOvlLayers.setCurrentRow(sel)
        self.listOvlLayers.blockSignals(False)
        self._ovl_on_layer_selected(self.listOvlLayers.currentRow())

    def _ovl_add_layer(self, material_key: str = "fullbright_masked", auto_paint: bool = False) -> None:
        if not self._ensure_mdl_open("Сначала откройте модель .mdl, чтобы добавить слой поверх неё"):
            return
        pr = OVERLAY_MATERIAL_PRESETS.get(material_key, OVERLAY_MATERIAL_PRESETS["fullbright_masked"])
        idx = len(self._overlay_layers) + 1
        base_off = float(pr["default_offset"])
        # Auto-stack each additional layer +0.06 units higher so multi-layer stacks NEVER z-fight!
        stack_off = round(min(0.80, base_off + 0.06 * len(self._overlay_layers)), 2)
        default_names = {
            "fullbright_masked": f"Свечение #{idx}",
            "additive_glow": f"Аура / Плазма #{idx}",
            "normal_masked": f"Грим #{idx}",
            "chrome_masked": f"Хром-вставка #{idx}",
            "fullbright_solid": f"Свет. слой #{idx}",
        }
        lyr = OverlayLayerSpec(
            name=default_names.get(material_key, f"Слой #{idx}"),
            material_key=material_key,
            offset_units=stack_off,
            visible=True,
            glow_halo_px=2 if material_key == "additive_glow" else 0,
        )
        self._overlay_layers.append(lyr)
        self._ovl_refresh_layers_list(keep_row=len(self._overlay_layers) - 1)
        if auto_paint:
            self._ovl_start_paint()
        self._log(f"Добавлен слой '{lyr.name}' ({pr['short_ru']}, высота +{stack_off:.2f}). Рисуйте прямо по модели или выделите область по цвету.")

    def _ovl_add_external_mesh_layer(self) -> None:
        if not self._ensure_mdl_open("Сначала откройте базовую модель .mdl"):
            return
        assert self.mdl is not None
        dlg = AddExternalMeshLayerDialog(self.mdl, parent=self)
        if dlg.exec() and dlg.result_layer is not None:
            self._overlay_layers.append(dlg.result_layer)
            self._ovl_refresh_layers_list(keep_row=len(self._overlay_layers) - 1)
            self._log(f"Добавлен внешний 3D-слой '{dlg.result_layer.name}' ({dlg.result_layer.external_mesh_path}).")

    def _ovl_toggle_visible(self) -> None:
        lyr = self._ovl_current_layer()
        if lyr is None:
            return
        lyr.visible = not lyr.visible
        self._ovl_refresh_layers_list()
        self._ovl_schedule_preview(10)

    def _ovl_move_layer(self, delta: int) -> None:
        row = self.listOvlLayers.currentRow()
        nxt = row + delta
        if not (0 <= row < len(self._overlay_layers) and 0 <= nxt < len(self._overlay_layers)):
            return
        self._overlay_layers[row], self._overlay_layers[nxt] = self._overlay_layers[nxt], self._overlay_layers[row]
        self._ovl_refresh_layers_list(keep_row=nxt)
        self._ovl_schedule_preview(10)

    def _ovl_delete_layer(self) -> None:
        row = self.listOvlLayers.currentRow()
        if not (0 <= row < len(self._overlay_layers)):
            return
        removed = self._overlay_layers.pop(row)
        self._ovl_refresh_layers_list(keep_row=max(0, row - 1))
        self._ovl_schedule_preview(10)
        self._log(f"Удалён рабочий слой '{removed.name}'.")

    def _ovl_sync_layer_buttons(self) -> None:
        row, n = self.listOvlLayers.currentRow(), len(self._overlay_layers)
        has = 0 <= row < n
        shown = not has or self._overlay_layers[row].visible
        self.btnOvlVis.setText("Скрыть" if shown else "Показать")
        self.btnOvlVis.setIcon(get_icon("eye_off" if shown else "eye", size=15, accent="cyan"))
        self.btnOvlVis.setEnabled(has)
        self.btnOvlDel.setEnabled(has)
        self.btnOvlUp.setEnabled(has and row > 0)
        self.btnOvlDown.setEnabled(has and row < n - 1)

    def _ovl_on_layer_selected(self, row: int) -> None:
        self._ovl_sync_layer_buttons()
        if not (0 <= row < len(self._overlay_layers)):
            return
        lyr = self._overlay_layers[row]
        self.cbOvlMat.blockSignals(True)
        mi = self.cbOvlMat.findData(lyr.material_key)
        if mi >= 0:
            self.cbOvlMat.setCurrentIndex(mi)
        self.cbOvlMat.blockSignals(False)
        self.spOvlOffset.blockSignals(True)
        self.spOvlOffset.setValue(float(lyr.offset_units))
        self.spOvlOffset.blockSignals(False)
        self.spOvlHalo.blockSignals(True)
        self.spOvlHalo.setValue(int(lyr.glow_halo_px))
        self.spOvlHalo.blockSignals(False)
        pr = OVERLAY_MATERIAL_PRESETS.get(lyr.material_key, OVERLAY_MATERIAL_PRESETS["fullbright_masked"])
        self.lblOvlMatHint.setText(pr["hint_ru"])

    def _ovl_on_props_changed(self) -> None:
        lyr = self._ovl_current_layer()
        if lyr is None:
            return
        mk = str(self.cbOvlMat.currentData() or "fullbright_masked")
        lyr.material_key = mk
        lyr.offset_units = float(self.spOvlOffset.value())
        lyr.glow_halo_px = int(self.spOvlHalo.value())
        pr = OVERLAY_MATERIAL_PRESETS.get(mk, OVERLAY_MATERIAL_PRESETS["fullbright_masked"])
        self.lblOvlMatHint.setText(pr["hint_ru"])
        self._ovl_refresh_layers_list(keep_row=self.listOvlLayers.currentRow())
        self._ovl_schedule_preview(40)

    def _ovl_set_color(self, hex_str: str) -> None:
        self._ovl_brush_color = QColor(hex_str)
        hx = self._ovl_brush_color.name().upper()
        self.btnOvlCustomCol.setText(hx)
        self._ovl_paint_tool = "brush"
        self.btnOvlEraser.setChecked(False)

    def _ovl_pick_custom_color(self) -> None:
        c = QColorDialog.getColor(self._ovl_brush_color, self, "Цвет кисти / свечения слоя")
        if c.isValid():
            self._ovl_set_color(c.name())

    def _ovl_toggle_eraser(self) -> None:
        self._ovl_paint_tool = "eraser" if self.btnOvlEraser.isChecked() else "brush"

    def _ovl_start_paint(self) -> None:
        if not self.mdl:
            return
        if not self._overlay_layers:
            self._ovl_add_layer("fullbright_masked", auto_paint=False)
        self.btnOvlPaintMode.setChecked(True)
        self.btnOvlPickColorMode.setChecked(False)
        idx = self.cbInteract.findData("overlay_paint")
        if idx >= 0:
            self.cbInteract.setCurrentIndex(idx)
        self.viewport.interaction_mode = "overlay_paint"
        self._say("Режим рисования слоем: водите ЛКМ прямо по 3D-модели. (ПКМ — сдвиг, кнопка «Камера» — вращать)")

    def _ovl_start_pick_color(self) -> None:
        if not self.mdl:
            return
        if not self._overlay_layers:
            self._ovl_add_layer("fullbright_masked", auto_paint=False)
        self.btnOvlPickColorMode.setChecked(True)
        self.btnOvlPaintMode.setChecked(False)
        idx = self.cbInteract.findData("overlay_pick_color")
        if idx >= 0:
            self.cbInteract.setCurrentIndex(idx)
        self.viewport.interaction_mode = "overlay_pick_color"
        self._say("Режим выделения цвета: кликните ЛКМ по жидкости в обойме / глазам / полосе на 3D-модели.")

    def _ovl_orbit_mode(self) -> None:
        self.btnOvlPaintMode.setChecked(False)
        self.btnOvlPickColorMode.setChecked(False)
        idx = self.cbInteract.findData("orbit")
        if idx >= 0:
            self.cbInteract.setCurrentIndex(idx)
        self.viewport.interaction_mode = "orbit"

    def _ovl_undo_stroke(self) -> None:
        lyr = self._ovl_current_layer()
        if lyr and lyr.pop_undo():
            self._ovl_refresh_layers_list(keep_row=self.listOvlLayers.currentRow())
            self._ovl_schedule_preview(10)
            self._say(f"Отменён последний мазок на слое '{lyr.name}'.")

    def _ovl_load_png_mask(self) -> None:
        if not self.mdl or not self.mdl.textures:
            QMessageBox.information(self, "PNG-маска слоя", "Сначала откройте модель .mdl с текстурами.")
            return
        lyr = self._ovl_current_layer()
        if lyr is None or lyr.is_external:
            self._ovl_add_layer("fullbright_masked", auto_paint=False)
            lyr = self._ovl_current_layer()
        assert lyr is not None
        f, _ = QFileDialog.getOpenFileName(
            self, "Выберите PNG-маску (грим / свечение / узор) для слоя", "",
            "Изображения (*.png *.tga *.bmp *.jpg *.jpeg *.webp);;Все файлы (*.*)",
        )
        if not f:
            return
        t_idx = max(0, min(len(self.mdl.textures) - 1, self.selected_tex_idx))
        tex = self.mdl.textures[t_idx]
        lyr.push_undo()
        arr = load_png_into_overlay_rgba(f, tex.width, tex.height, auto_remove_bg=False)
        # If image is fully opaque (e.g. JPG on black/white), offer smart background cutout automatically
        if int(np.min(arr[..., 3])) >= 250 and OVERLAY_MATERIAL_PRESETS[lyr.material_key]["mode"] == "masked":
            arr = load_png_into_overlay_rgba(f, tex.width, tex.height, auto_remove_bg=True, bg_tolerance=36)
        lyr.canvases[t_idx] = arr
        self._ovl_refresh_layers_list(keep_row=self.listOvlLayers.currentRow())
        self._ovl_schedule_preview(10)
        self._log(f"На слой '{lyr.name}' загружена PNG-маска {Path(f).name} (привязана к текстуре [{t_idx}] {tex.name}).")

    def _set_dark_test_state(self, on: bool) -> None:
        self._ovl_dark_test = bool(on)
        for btn in (getattr(self, "btnOvlDarkTest", None), getattr(self, "btnVpDarkTest", None)):
            if btn is not None:
                btn.blockSignals(True)
                btn.setChecked(self._ovl_dark_test)
                btn.blockSignals(False)
        if self._ovl_dark_test:
            cur_k = str(self.cbLightPreset.currentData() or "studio")
            if cur_k != "dark_tunnel":
                self._ovl_prev_light_key = cur_k
            idx = self.cbLightPreset.findData("dark_tunnel")
            if idx >= 0:
                self.cbLightPreset.setCurrentIndex(idx)
            self.viewport.set_map_lighting_preset("dark_tunnel")
            self.btnOvlDarkTest.setText("Вернуть обычный свет")
            self.btnOvlDarkTest.setIcon(get_icon("sun", "#F6C85A", 15, "#F6C85A"))
            if hasattr(self, "btnVpDarkTest"):
                self.btnVpDarkTest.setText("Обычный свет")
                self.btnVpDarkTest.setIcon(get_icon("sun", "#F6C85A", 14, "#F6C85A"))
            self._say("Включён тест в темноте: базовая модель в тени, а Fullbright / Additive слои ярко светятся.")
        else:
            idx = self.cbLightPreset.findData(self._ovl_prev_light_key)
            if idx >= 0:
                self.cbLightPreset.setCurrentIndex(idx)
            self.viewport.set_map_lighting_preset(self._ovl_prev_light_key)
            self.btnOvlDarkTest.setText("Проверить в темноте")
            self.btnOvlDarkTest.setIcon(get_icon("bulb", "#DCE6F5", 15, "#39D2F7"))
            if hasattr(self, "btnVpDarkTest"):
                self.btnVpDarkTest.setText("Тест в темноте")
                self.btnVpDarkTest.setIcon(get_icon("bulb", "#DCE7F7", 14, "#39D2F7"))

    def _ovl_toggle_dark_test(self) -> None:
        self._set_dark_test_state(self.btnOvlDarkTest.isChecked())

    def _ovl_schedule_preview(self, delay_ms: int = 65) -> None:
        self._ovl_preview_timer.start(max(10, int(delay_ms)))

    def _ovl_refresh_gl_preview(self) -> None:
        if not self.mdl or not self.viewport.primary:
            self.viewport.clear_overlay_preview_meshes()
            return
        bp_i = max(0, self.cbBodyPart.currentIndex())
        sm_i = max(0, self.cbSubmodel.currentIndex())
        sf = self.viewport.primary.selected_skin
        sel_body = list(self.viewport.primary.selected_body)
        chunks = build_live_gl_preview_for_layers(
            self.mdl, self._overlay_layers, bp_idx=bp_i, sm_idx=sm_i, skin_family=sf, selected_body=sel_body
        )
        self.viewport.set_overlay_preview_meshes(chunks)

    def _on_overlay_stroke(self, hit: RayHit, is_new: bool) -> None:
        if not self.mdl or not (0 <= hit.tex_idx < len(self.mdl.textures)):
            return
        lyr = self._ovl_current_layer()
        if lyr is None or lyr.is_external:
            self._ovl_add_layer("fullbright_masked", auto_paint=False)
            lyr = self._ovl_current_layer()
        if lyr is None:
            return
        tex = self.mdl.textures[hit.tex_idx]
        col = (self._ovl_brush_color.red(), self._ovl_brush_color.green(), self._ovl_brush_color.blue(), 255)
        paint_overlay_stroke(
            lyr,
            hit.tex_idx,
            tex.width,
            tex.height,
            hit.uv[0],
            hit.uv[1],
            color_rgba=col,
            radius=int(self.spOvlRadius.value()),
            hardness=float(self.spOvlHard.value()) / 100.0,
            tool=self._ovl_paint_tool,
            symmetry_x=self.chkOvlSym.isChecked(),
            is_new_stroke=is_new,
        )
        if is_new:
            self._ovl_refresh_layers_list(keep_row=self.listOvlLayers.currentRow())
        self._ovl_schedule_preview(45)

    def _on_overlay_color_picked(self, hit: RayHit) -> None:
        if not self.mdl or not (0 <= hit.tex_idx < len(self.mdl.textures)):
            return
        lyr = self._ovl_current_layer()
        if lyr is None or lyr.is_external:
            self._ovl_add_layer("fullbright_masked", auto_paint=False)
            lyr = self._ovl_current_layer()
        if lyr is None:
            return
        tex = self.mdl.textures[hit.tex_idx]
        base_rgba = tex.to_rgba_array()
        recol = self._ovl_brush_color.name() if self.chkOvlRecolorIso.isChecked() else None
        res = isolate_color_to_overlay_rgba(
            base_rgba,
            hit.uv[0],
            hit.uv[1],
            tolerance=int(self.spOvlTol.value()),
            connected_only=self.chkOvlConnected.isChecked(),
            recolor_hex=recol,
            boost_brightness=1.28,
            dilate_px=1,
        )
        if res["pixel_count"] <= 0:
            self._say("Область не выделилась — попробуйте увеличить «Допуск».")
            return
        lyr.push_undo()
        existing = lyr.canvases.get(hit.tex_idx)
        if existing is not None and existing.shape == res["rgba"].shape:
            # Merge newly isolated region on top of existing layer strokes!
            mask = res["rgba"][..., 3] > 0
            merged = existing.copy()
            merged[mask] = res["rgba"][mask]
            lyr.canvases[hit.tex_idx] = merged
        else:
            lyr.canvases[hit.tex_idx] = res["rgba"]
        self._ovl_refresh_layers_list(keep_row=self.listOvlLayers.currentRow())
        self._ovl_refresh_gl_preview()
        self._say(
            f"Выделено {res['pixel_count']} px ({res['coverage_pct']}%) с текстуры {tex.name} в слой '{lyr.name}'. Проверьте свечение кнопкой «Темнота»."
        )
        self._log(f"Выделение по цвету на {tex.name}: {res['pixel_count']} px ({res['coverage_pct']}%) → слой '{lyr.name}'.")

    def _ovl_bake_all_layers(self) -> None:
        if not self.mdl:
            return
        active = [lyr for lyr in self._overlay_layers if lyr.visible and lyr.has_paint()]
        if not active:
            QMessageBox.information(
                self,
                "Нет рисунка на слоях",
                "Сначала нарисуйте область на модели, выделите цвет детали, загрузите PNG-маску или добавьте 3D-меш.",
            )
            return
        bp_i = max(0, self.cbBodyPart.currentIndex())
        sm_i = max(0, self.cbSubmodel.currentIndex())
        sf = self.viewport.primary.selected_skin if self.viewport.primary else 0
        sel_body = list(self.viewport.primary.selected_body) if self.viewport.primary else None
        out_p = self._next_work("overlay_layers") / f"{self.mdl.path.stem}_layers.mdl"

        def _done(res: dict[str, Any]) -> None:
            self._ovl_orbit_mode()
            self._load_mdl(Path(res["mdl_path"]), preserve_camera=True)
            lines = [
                f"Добавлено новых мешей: {res['added_meshes']} (+{res['added_tris']} полиг., +{res['added_verts']} верш.)",
                f"Оригинальные текстуры: 100% не тронуты | Всего текстур: {res['texture_count']} | Анимаций: {res['sequences_count']}",
                f"Утечка синей каймы #0000FF: {res['blue_halo_leaks']}",
            ]
            if res["overflow_bodyparts"]:
                lines.append(f"Авто-защита лимита 2048 верш.: создано доп. bodyparts = {res['overflow_bodyparts']}")
            lines.append("")
            for lr in res["layer_reports"]:
                lines.append(f"• {lr['name']} ({lr['material']}): {lr['texture']} — {lr['tris']} полиг.")
            lines.append("\nНажмите «Проверить свечение в темноте» или сохраните готовый .mdl через Ctrl+S!")
            QMessageBox.information(self, "Слои мешей успешно вшиты в .mdl", "\n".join(lines))

        self._run_async(
            f"Бинарная вшивка {len(active)} слоёв мешей в .mdl...",
            bake_overlay_layers_binary_mdl,
            _done,
            self.mdl.path,
            active,
            out_p,
            bp_idx=bp_i,
            sm_idx=sm_i,
            skin_family=sf,
            create_backup=False,
            selected_body=sel_body,
        )

    def _refresh_baked_mesh_layers_ui(self) -> None:
        if not hasattr(self, "listBakedMeshes"):
            return
        self.listBakedMeshes.clear()
        if not self.mdl:
            return
        bp_i = max(0, self.cbBodyPart.currentIndex()) if hasattr(self, "cbBodyPart") else 0
        sm_i = max(0, self.cbSubmodel.currentIndex()) if hasattr(self, "cbSubmodel") else 0
        sf = self.viewport.primary.selected_skin if self.viewport.primary else 0
        sel_body = list(self.viewport.primary.selected_body) if self.viewport.primary else None
        rows = inspect_mdl_mesh_layers(self.mdl, bp_idx=bp_i, sm_idx=sm_i, skin_family=sf, selected_body=sel_body)
        for r in rows:
            tag = "Слой" if r["is_overlay"] else "База"
            it = QListWidgetItem(f"{tag} | {r['tex_name']} [{r['flags_str']}] ({r['tris']} полиг.)")
            it.setData(Qt.ItemDataRole.UserRole, r)
            self.listBakedMeshes.addItem(it)

    def _ovl_remove_baked_mesh(self) -> None:
        if not self.mdl or not hasattr(self, "listBakedMeshes"):
            return
        it = self.listBakedMeshes.currentItem()
        if it is None:
            QMessageBox.information(self, "Удаление меша", "Выберите добавленный меш (с пометкой «Слой») в списке выше.")
            return
        meta = it.data(Qt.ItemDataRole.UserRole)
        if not meta:
            return
        if not meta.get("is_overlay"):
            ans = QMessageBox.question(
                self, "Базовый меш модели",
                f"Меш '{meta['tex_name']}' является базовым мешем модели. Всё равно удалить его?",
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        out_p = self._next_work("remove_ovl") / f"{self.mdl.path.stem}_rmlayer.mdl"
        try:
            remove_mdl_mesh_layer_binary(
                self.mdl.path, int(meta["bp_idx"]), int(meta["sm_idx"]), int(meta["mesh_idx"]), out_p, create_backup=False
            )
            self._load_mdl(out_p, preserve_camera=True)
            self._log(f"Удалён меш '{meta['tex_name']}' из модели (Undo доступен через Ctrl+Z).")
        except Exception as exc:
            QMessageBox.warning(self, "Удаление меша", friendly_error(exc))

    # ------------------------------------------------------------------
    # v3.3.0: 1-Click PNG Export (Left Dock + Layers Tab), Visual PNG Fitter & Live Ctrl+S Sync
    # ------------------------------------------------------------------

    def _on_textures_context_menu(self, pos) -> None:
        if not self.mdl or not self.mdl.textures:
            return
        menu = QMenu(self)
        a_png = menu.addAction(get_icon("export_png", "#DCE6F5", 14, "#F0BA49"), "Экспортировать выбранную текстуру в PNG...")
        a_uv = menu.addAction(get_icon("hub", "#DCE6F5", 14, "#39D2F7"), "Экспортировать текстуру + UV-сетку в PNG...")
        menu.addSeparator()
        a_fit = menu.addAction(get_icon("image_fit", "#DCE6F5", 14, "#F0BA49"), "Подогнать картинку PNG на слой (Грим / Свечение)...")
        a_kit = menu.addAction(get_icon("link", "#DCE6F5", 14, "#3BD484"), "Комплект для Photoshop/Paint.NET + Авто-обновление (Ctrl+S)...")
        menu.addSeparator()
        a_all = menu.addAction(get_icon("open", "#DCE6F5", 14, "#39D2F7"), "Экспортировать все текстуры модели в папку (PNG)...")
        a_rep = menu.addAction(get_icon("save", "#DCE6F5", 14, "#F0BA49"), "Заменить базовую текстуру из PNG/BMP...")

        chosen = menu.exec_(self.listTextures.viewport().mapToGlobal(pos))
        if chosen == a_png:
            self._export_selected_texture_png_quick()
        elif chosen == a_uv:
            self._export_selected_texture_uv_png_quick()
        elif chosen == a_fit:
            self.rightTabs.setCurrentIndex(11)
            self._ovl_open_png_fitter()
        elif chosen == a_kit:
            self.rightTabs.setCurrentIndex(11)
            self._ovl_export_photoshop_kit_and_watch()
        elif chosen == a_all:
            self._export_all_textures_png_quick()
        elif chosen == a_rep:
            self._replace_selected_texture()

    def _export_selected_texture_png_quick(self) -> None:
        if not self.mdl or not self.mdl.textures:
            QMessageBox.information(self, "Экспорт PNG", "Сначала откройте модель .mdl с текстурами.")
            return
        t_idx = max(0, min(len(self.mdl.textures) - 1, self.selected_tex_idx))
        tex = self.mdl.textures[t_idx]
        stem = Path(tex.name).stem.replace("{", "_") or f"tex_{t_idx}"
        default_p = str(self.mdl.path.parent / f"{stem}.png")
        p, _ = QFileDialog.getSaveFileName(self, f"Экспорт текстуры {tex.name} в PNG", default_p, "PNG (*.png)")
        if not p:
            return
        tex.to_pil_rgba().save(p, format="PNG")
        self._log(f"Текстура [{t_idx}] {tex.name} ({tex.width}×{tex.height}) экспортирована в PNG: {p}")
        self._say(f"PNG сохранён: {Path(p).name} ({tex.width}×{tex.height})")

    def _export_selected_texture_uv_png_quick(self) -> None:
        if not self.mdl or not self.mdl.textures:
            QMessageBox.information(self, "Экспорт PNG + UV", "Сначала откройте модель .mdl с текстурами.")
            return
        t_idx = max(0, min(len(self.mdl.textures) - 1, self.selected_tex_idx))
        tex = self.mdl.textures[t_idx]
        stem = Path(tex.name).stem.replace("{", "_") or f"tex_{t_idx}"
        sf = self.viewport.primary.selected_skin if self.viewport.primary else 0
        default_p = str(self.mdl.path.parent / f"{stem}_base_UV.png")
        p, _ = QFileDialog.getSaveFileName(self, f"Экспорт {tex.name} + UV-сетка в PNG", default_p, "PNG (*.png)")
        if not p:
            return
        im = render_uv_wireframe_png(self.mdl, t_idx, skin_family=sf, include_texture=True, scale=2)
        im.save(p, format="PNG")
        self._log(f"Текстура + UV-сетка [{t_idx}] {tex.name} сохранены в PNG ({im.width}×{im.height}): {p}")
        self._say(f"PNG + UV сохранён: {Path(p).name}")

    def _export_all_textures_png_quick(self) -> None:
        if not self.mdl or not self.mdl.textures:
            QMessageBox.information(self, "Экспорт всех текстур в PNG", "Сначала откройте модель .mdl с текстурами.")
            return
        d = QFileDialog.getExistingDirectory(self, f"Выберите папку для экспорта всех {len(self.mdl.textures)} текстур в PNG", str(self.mdl.path.parent))
        if not d:
            return
        sf = self.viewport.primary.selected_skin if self.viewport.primary else 0
        res = export_all_mdl_textures_png(self.mdl, d, include_uv=False, skin_family=sf)
        self._log(f"Экспортировано {res['count']} текстур модели {self.mdl.path.name} в PNG: {res['out_dir']}")
        QMessageBox.information(
            self,
            "Все текстуры экспортированы в PNG!",
            f"Сохранено текстур PNG: {res['count']} шт.\nПапка: {res['out_dir']}",
        )
        open_folder_in_file_manager(res["out_dir"])

    def _ovl_open_png_fitter(self, initial_image: str | None = None) -> None:
        if not self._ensure_mdl_open("Сначала откройте модель .mdl, на которую хотите подогнать картинку PNG"):
            return
        assert self.mdl is not None
        if not self.mdl.textures:
            QMessageBox.information(self, "Подогнать картинку PNG", "В открытой модели нет текстур.")
            return
        lyr = self._ovl_current_layer()
        if lyr is None or lyr.is_external:
            self._ovl_add_layer("fullbright_masked", auto_paint=False)
            lyr = self._ovl_current_layer()
        if lyr is None:
            return
        t_idx = max(0, min(len(self.mdl.textures) - 1, self.selected_tex_idx))
        sf = self.viewport.primary.selected_skin if self.viewport.primary else 0
        hl_uv = self.last_hit.uv if (self.last_hit is not None and self.last_hit.tex_idx == t_idx) else None

        dlg = OverlayPngFitDialog(
            self.mdl,
            lyr,
            tex_idx=t_idx,
            skin_family=sf,
            highlight_uv=hl_uv,
            initial_image_path=initial_image,
            parent=self,
        )

        def _on_live(ti: int, rgba_arr) -> None:
            lyr.canvases[int(ti)] = rgba_arr
            self._ovl_schedule_preview(20)

        dlg.livePreviewUpdated.connect(_on_live)
        accepted = bool(dlg.exec())
        self._ovl_refresh_layers_list(keep_row=self.listOvlLayers.currentRow())
        self._ovl_refresh_gl_preview()
        if accepted:
            self._log(f"Картинка PNG подогнана и применена на слой '{lyr.name}' (текстура #{dlg.tex_idx}).")
            self._say(
                f"Картинка PNG применена на слой '{lyr.name}'! Нажмите «Тёмный тест» или «Вшить все слои в .mdl»."
            )

    def _ovl_show_export_png_menu(self) -> None:
        if not self.mdl or not self.mdl.textures:
            QMessageBox.information(self, "Экспорт PNG", "Сначала откройте модель .mdl.")
            return
        menu = QMenu(self)
        a_kit = menu.addAction(get_icon("link", "#DCE6F5", 14, "#3BD484"), "Комплект для Photoshop/Paint.NET + Авто-обновление (Ctrl+S)...")
        menu.addSeparator()
        a_base = menu.addAction(get_icon("export_png", "#DCE6F5", 14, "#F0BA49"), "Базовая текстура модели → PNG...")
        a_uv = menu.addAction(get_icon("hub", "#DCE6F5", 14, "#39D2F7"), "Базовая текстура + UV-сетка → PNG...")
        a_lyr = menu.addAction(get_icon("layers", "#DCE6F5", 14, "#39D2F7"), "Текущий слой → прозрачный PNG...")
        menu.addSeparator()
        a_all = menu.addAction(get_icon("open", "#DCE6F5", 14, "#F0BA49"), "Все текстуры модели в папку (PNG)...")

        pt = self.btnOvlExportPng.mapToGlobal(self.btnOvlExportPng.rect().bottomLeft())
        chosen = menu.exec_(pt)
        if chosen == a_kit:
            self._ovl_export_photoshop_kit_and_watch()
        elif chosen == a_base:
            self._export_selected_texture_png_quick()
        elif chosen == a_uv:
            self._export_selected_texture_uv_png_quick()
        elif chosen == a_lyr:
            self._ovl_export_layer_png_only()
        elif chosen == a_all:
            self._export_all_textures_png_quick()

    def _ovl_export_layer_png_only(self) -> None:
        if not self.mdl or not self.mdl.textures:
            return
        t_idx = max(0, min(len(self.mdl.textures) - 1, self.selected_tex_idx))
        tex = self.mdl.textures[t_idx]
        lyr = self._ovl_current_layer()
        stem = Path(tex.name).stem.replace("{", "_") or f"tex_{t_idx}"
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить прозрачный PNG слоя", str(self.mdl.path.parent / f"{stem}_layer.png"), "PNG (*.png)")
        if not p:
            return
        if lyr is not None and t_idx in lyr.canvases and lyr.canvases[t_idx].shape[:2] == (tex.height, tex.width):
            im = Image.fromarray(np.ascontiguousarray(lyr.canvases[t_idx], dtype=np.uint8), mode="RGBA")
        else:
            im = Image.new("RGBA", (tex.width, tex.height), (0, 0, 0, 0))
        im.save(p, format="PNG")
        self._log(f"Прозрачный PNG слоя сохранён ({tex.width}×{tex.height}): {p}")
        self._say(f"Слой сохранён в PNG: {Path(p).name}")

    def _ovl_export_photoshop_kit_and_watch(self) -> None:
        if not self.mdl or not self.mdl.textures:
            return
        lyr = self._ovl_current_layer()
        if lyr is None or lyr.is_external:
            self._ovl_add_layer("fullbright_masked", auto_paint=False)
            lyr = self._ovl_current_layer()
        if lyr is None:
            return
        t_idx = max(0, min(len(self.mdl.textures) - 1, self.selected_tex_idx))
        tex = self.mdl.textures[t_idx]
        sf = self.viewport.primary.selected_skin if self.viewport.primary else 0
        default_dir = str(self.mdl.path.parent)
        out_dir = QFileDialog.getExistingDirectory(self, f"Папка для PNG-комплекта ({tex.name})", default_dir)
        if not out_dir:
            return
        res = export_overlay_png_kit(self.mdl, t_idx, out_dir, layer=lyr, skin_family=sf, uv_scale=2)
        self._ovl_start_live_watch(Path(res["layer_png"]), t_idx, lyr.layer_id)
        open_folder_in_file_manager(res["out_dir"])
        QMessageBox.information(
            self,
            "Комплект PNG готов + Авто-синхронизация ВКЛ!",
            f"Сохранены 3 файла для редактирования в Photoshop / Paint.NET / GIMP:\n"
            f"• {Path(res['base_png']).name} — чистая база ({tex.width}×{tex.height})\n"
            f"• {Path(res['uv_png']).name} — база с UV-сеткой (ориентир)\n"
            f"• {Path(res['layer_png']).name} — ваш прозрачный слой (связан с 3D!)\n\n"
            f"Как работать: наложите картинку поверх базы в редакторе, скройте базу и нажмите Ctrl+S в файл "
            f"«{Path(res['layer_png']).name}» — 3D-модель в SPARTA Studio обновится сама через полсекунды.",
        )

    def _ovl_toggle_live_watch(self) -> None:
        if not self.btnOvlLiveWatch.isChecked():
            self._ovl_stop_live_watch()
            self._say("Авто-синхронизация PNG выключена.")
            return
        if not self.mdl or not self.mdl.textures:
            self._ovl_stop_live_watch()
            QMessageBox.information(self, "Авто-синхронизация PNG", "Сначала откройте модель .mdl.")
            return
        lyr = self._ovl_current_layer()
        if lyr is None or lyr.is_external:
            self._ovl_add_layer("fullbright_masked", auto_paint=False)
            lyr = self._ovl_current_layer()
        if lyr is None:
            self._ovl_stop_live_watch()
            return
        f, _ = QFileDialog.getOpenFileName(
            self, "Выберите PNG-файл для живой авто-синхронизации (Ctrl+S → 3D)", str(self.mdl.path.parent),
            "PNG / Изображения (*.png *.tga *.webp *.bmp *.jpg);;Все файлы (*.*)",
        )
        if not f:
            self._ovl_stop_live_watch()
            return
        t_idx = max(0, min(len(self.mdl.textures) - 1, self.selected_tex_idx))
        self._ovl_start_live_watch(Path(f), t_idx, lyr.layer_id)
        self._ovl_poll_watched_png(force=True)

    def _ovl_start_live_watch(self, png_path: Path, tex_idx: int, layer_id: str) -> None:
        self._ovl_watch_path = png_path
        self._ovl_watch_tex_idx = int(tex_idx)
        self._ovl_watch_layer_id = str(layer_id)
        try:
            st = png_path.stat()
            self._ovl_watch_sig = (int(st.st_mtime_ns), int(st.st_size))
        except Exception:
            self._ovl_watch_sig = (0, 0)
        self._ovl_watch_timer.start(450)
        if hasattr(self, "btnOvlLiveWatch"):
            self.btnOvlLiveWatch.blockSignals(True)
            self.btnOvlLiveWatch.setChecked(True)
            self.btnOvlLiveWatch.setProperty("accent", "ok")
            self.btnOvlLiveWatch.setText(" Синхр: ВКЛ")
            self.btnOvlLiveWatch.style().unpolish(self.btnOvlLiveWatch)
            self.btnOvlLiveWatch.style().polish(self.btnOvlLiveWatch)
            self.btnOvlLiveWatch.blockSignals(False)
        self._log(f"Живая авто-синхронизация PNG включена: {png_path.name} → текстура #{tex_idx}")

    def _ovl_stop_live_watch(self) -> None:
        if hasattr(self, "_ovl_watch_timer"):
            self._ovl_watch_timer.stop()
        self._ovl_watch_path = None
        self._ovl_watch_tex_idx = -1
        self._ovl_watch_layer_id = ""
        self._ovl_watch_sig = (0, 0)
        if hasattr(self, "btnOvlLiveWatch"):
            self.btnOvlLiveWatch.blockSignals(True)
            self.btnOvlLiveWatch.setChecked(False)
            self.btnOvlLiveWatch.setProperty("accent", "")
            self.btnOvlLiveWatch.setText("Следить за PNG")
            self.btnOvlLiveWatch.style().unpolish(self.btnOvlLiveWatch)
            self.btnOvlLiveWatch.style().polish(self.btnOvlLiveWatch)
            self.btnOvlLiveWatch.blockSignals(False)

    def _ovl_poll_watched_png(self, force: bool = False) -> None:
        p = self._ovl_watch_path
        if p is None or not self.mdl or not p.is_file():
            return
        try:
            st = p.stat()
            sig = (int(st.st_mtime_ns), int(st.st_size))
        except Exception:
            return
        if not force and sig == self._ovl_watch_sig:
            return
        if sig[1] <= 0:
            return
        target_lyr = next((x for x in self._overlay_layers if x.layer_id == self._ovl_watch_layer_id), None)
        if target_lyr is None or not (0 <= self._ovl_watch_tex_idx < len(self.mdl.textures)):
            self._ovl_stop_live_watch()
            return
        tex = self.mdl.textures[self._ovl_watch_tex_idx]
        try:
            arr = load_png_into_overlay_rgba(p, tex.width, tex.height, auto_remove_bg=False)
            if int(np.min(arr[..., 3])) >= 250 and OVERLAY_MATERIAL_PRESETS[target_lyr.material_key]["mode"] == "masked":
                arr = load_png_into_overlay_rgba(p, tex.width, tex.height, auto_remove_bg=True, bg_tolerance=36)
        except Exception:
            # File may still be mid-flush by Photoshop/Paint.NET — retry on next 450ms tick
            return
        self._ovl_watch_sig = sig
        target_lyr.canvases[self._ovl_watch_tex_idx] = arr
        self._ovl_refresh_layers_list(keep_row=self.listOvlLayers.currentRow())
        self._ovl_refresh_gl_preview()
        self._say(f"Авто-синхронизация: обновлено из {p.name} ({time.strftime('%H:%M:%S')})")
        self._log(f"Авто-синхронизация PNG: подгружены изменения из {p.name}")
