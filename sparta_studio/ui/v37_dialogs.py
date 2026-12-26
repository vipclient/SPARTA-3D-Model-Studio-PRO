"""v3.7.0 Flagship Interactive UI Dialogs (All 8 Community Features, Obsidian + Warm Gold, Win7 PySide2 & PySide6 safe):
  1. MapToolsProDialog       — #1 Batch Map Ad Cleaner, #2 Entity X-Ray Editor, #3 2D Radar Overview Generator, #4 3D Spawn & CSDM Editor
  2. ServerFpsProfilerDialog — #5 cstrike/ FPS & Weight Top-20 Profiler + 1-Click Auto-Optimizer
  3. SkinReadabilityDialog   — #6 Team Readability Master (ESL / Neon Rim / Anti-Invisible) + Dark Tunnel Before/After
  4. HudIconEditorDialog     — #7 Visual HUD Icons & Killfeed Editor (640hud*.spr + weapon_*.txt + 3D .mdl silhouette)
  5. MotdBuilderDialog       — #8 CS 1.6 MOTD Builder & 1536-Byte Limit Emulator + Live Preview + Minifier / Redirect
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image

from sparta_studio.app_info import APP_VERSION, discover_tools
from sparta_studio.core.mdl_v10 import MdlModel
from sparta_studio.core.spr_v2 import parse_spr
from sparta_studio.core.v30_bsp_studio import BspMapData, parse_bsp_v30
from sparta_studio.core.v36_bsp_ad_cleaner import BANNER_STYLES
from sparta_studio.core.v37_bsp_suite import (
    batch_clean_and_rebrand_maps,
    check_bsp_spawn_clearance,
    export_csdm_spawns_cfg,
    generate_bsp_overview_pack,
    import_csdm_spawns_cfg,
    list_bsp_entities_structured,
    list_bsp_spawns_detailed,
    patch_bsp_entities_binary,
    save_spawns_to_bsp_binary,
    scan_maps_folder_for_ads,
)
from sparta_studio.core.v37_hud_motd_studio import (
    CS16_MOTD_HARD_BYTE_LIMIT,
    MOTD_TEMPLATES,
    build_custom_hud_pack,
    build_motd_redirect_html,
    draw_hud_grid_overlay,
    measure_motd_bytes,
    optimize_motd_html,
    parse_weapon_hud_txt,
    patch_hud_sprite_slot,
    render_mdl_silhouette_for_hud,
    render_motd_template,
)
from sparta_studio.core.v37_server_profiler import (
    auto_optimize_top_offenders,
    profile_cstrike_fps_and_weight,
)
from sparta_studio.core.v37_skin_readability import (
    ACCENT_PATTERN_MODES,
    TEAM_ACCENT_PRESETS,
    analyze_skin_dark_visibility,
    apply_team_readability_accents_mdl,
)
from sparta_studio.core.v37_bsp_wad_sky_preflight import (
    embed_external_wads_into_bsp,
    export_bsp_textures_to_wad,
    generate_clean_res_for_maps,
    inspect_bsp_external_wads,
    preflight_audit_maps_folder,
    write_mapcycle_and_maps_ini,
)
from sparta_studio.core.v37_mdl_geometry_doctor import (
    diagnose_mdl_geometry_and_hitboxes,
    fix_mdl_floor_and_bounds_binary,
    refit_mdl_hitboxes_to_mesh_binary,
)
from sparta_studio.qt_compat import QtCore, QtGui, QtWidgets
from sparta_studio.ui.v30_dialogs import _pil_to_pix, _run_async_dlg, _step_banner

Qt = QtCore.Qt
Signal = QtCore.Signal
QColor = QtGui.QColor

QCheckBox = QtWidgets.QCheckBox
QComboBox = QtWidgets.QComboBox
QDialog = QtWidgets.QDialog
QDoubleSpinBox = QtWidgets.QDoubleSpinBox
QFileDialog = QtWidgets.QFileDialog
QFormLayout = QtWidgets.QFormLayout
QGroupBox = QtWidgets.QGroupBox
QHBoxLayout = QtWidgets.QHBoxLayout
QHeaderView = QtWidgets.QHeaderView
QLabel = QtWidgets.QLabel
QLineEdit = QtWidgets.QLineEdit
QListWidget = QtWidgets.QListWidget
QListWidgetItem = QtWidgets.QListWidgetItem
QMessageBox = QtWidgets.QMessageBox
QPlainTextEdit = QtWidgets.QPlainTextEdit
QProgressBar = QtWidgets.QProgressBar
QPushButton = QtWidgets.QPushButton
QSlider = QtWidgets.QSlider
QSpinBox = QtWidgets.QSpinBox
QTableWidget = QtWidgets.QTableWidget
QTableWidgetItem = QtWidgets.QTableWidgetItem
QTabWidget = QtWidgets.QTabWidget
QTextBrowser = QtWidgets.QTextBrowser
QVBoxLayout = QtWidgets.QVBoxLayout
QWidget = QtWidgets.QWidget


# ===========================================================================
# 1. MapToolsProDialog — Features #1, #2, #3, #4
# ===========================================================================

class MapToolsProDialog(QDialog):
    """4-in-1 Map Power Suite: Batch Ad Cleaner, Entity X-Ray Editor, 2D Radar Overview, Spawns & CSDM."""

    def __init__(self, initial_bsp: str | None = None, initial_maps_dir: str | None = None, initial_tab: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.bsp: BspMapData | None = None
        self._batch_rows: list[dict[str, Any]] = []
        self._entities: list[dict[str, Any]] = []
        self._spawns: list[dict[str, Any]] = []
        self._overview_res: dict[str, Any] | None = None
        self._wad_inspect: dict[str, Any] | None = None
        self._preflight_rep: dict[str, Any] | None = None

        self.setWindowTitle(f"SPARTA Карты PRO — Реклама, Entities, 2D-Радар, Спавны, Вшить .wad и Pre-Flight (v{APP_VERSION})")
        self.resize(1240, 750)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        # Shared single-BSP loader bar (used by Tabs 1, 2, 3)
        top = QHBoxLayout()
        self.edBsp = QLineEdit()
        self.edBsp.setReadOnly(True)
        self.edBsp.setPlaceholderText("Активная карта .bsp (для Entities, 2D-Радара и Спавнов CSDM)...")
        b_open = QPushButton("📂 Открыть карту (.bsp)...")
        b_open.setProperty("accent", "sparta")
        b_open.clicked.connect(self._pick_bsp)
        b_steam = QPushButton("📁 Из Steam maps/")
        b_steam.clicked.connect(self._pick_steam_bsp)
        top.addWidget(self.edBsp, 1)
        top.addWidget(b_open)
        top.addWidget(b_steam)
        lay.addLayout(top)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_tab_batch(), "🧹 Пакет карт")
        self.tabs.addTab(self._build_tab_entities(), "🔬 Entities (.bsp)")
        self.tabs.addTab(self._build_tab_overview(), "🗺 2D-Радар")
        self.tabs.addTab(self._build_tab_spawns(), "🎯 Спавны / CSDM")
        self.tabs.addTab(self._build_tab_wad_embed(), "📦 Вшить .wad")
        self.tabs.addTab(self._build_tab_preflight(), "✅ Pre-Flight")
        self.tabs.setCurrentIndex(max(0, min(5, int(initial_tab))))
        lay.addWidget(self.tabs, 1)

        foot = QHBoxLayout()
        self.lblFoot = QLabel("Готов к работе.")
        foot.addWidget(self.lblFoot, 1)
        b_close = QPushButton("Закрыть")
        b_close.clicked.connect(self.accept)
        foot.addWidget(b_close)
        lay.addLayout(foot)

        if initial_bsp and Path(initial_bsp).is_file():
            self._load_bsp(initial_bsp)
        if initial_maps_dir and Path(initial_maps_dir).is_dir():
            self.edBatchDir.setText(str(Path(initial_maps_dir).resolve()))
            self._scan_batch_dir()

    def _pick_bsp(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Открыть карту .bsp", "", "GoldSrc BSP (*.bsp *.BSP)")
        if f:
            self._load_bsp(f)

    def _pick_steam_bsp(self) -> None:
        d = discover_tools().get("cs16_maps") or ""
        f, _ = QFileDialog.getOpenFileName(self, "Открыть карту Steam CS 1.6 (.bsp)", d, "GoldSrc BSP (*.bsp *.BSP)")
        if f:
            self._load_bsp(f)

    def _load_bsp(self, path: str) -> None:
        try:
            self.bsp = parse_bsp_v30(path, load_textures=False)
            self.edBsp.setText(str(self.bsp.path))
            self._entities = list_bsp_entities_structured(self.bsp)
            self._refresh_entities_list()
            self._spawns = list_bsp_spawns_detailed(self.bsp)
            self._refresh_spawns_table()
            self._refresh_wad_embed_tab()
            self.lblFoot.setText(
                f"Карта: {self.bsp.path.name} · Entities: {len(self._entities)} · Спавнов: {len(self._spawns)}"
            )
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка открытия BSP", str(exc))

    # --- Tab 0: Feature #1 Batch Map Ad Cleaner ---
    def _build_tab_batch(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(8)
        lay.addWidget(_step_banner(
            "<b>🧹 Пакетная очистка и ребрендинг ВСЕЙ папки карт (maps/*.bsp) в 1 клик</b><br>"
            "Сканирует сразу десятки карт, отмечает карты с чужими баннерами / .txt-рекламой и заменяет их на единый бренд вашего сервера + собирает FastDL .bz2!"
        ))

        r1 = QHBoxLayout()
        self.edBatchDir = QLineEdit()
        self.edBatchDir.setPlaceholderText("Выберите папку cstrike/maps/ с картами .bsp...")
        b_dir = QPushButton("📁 Выбрать папку maps/...")
        b_dir.clicked.connect(self._pick_batch_dir)
        b_scan = QPushButton("🔍 Просканировать все карты")
        b_scan.setProperty("accent", "sparta")
        b_scan.clicked.connect(self._scan_batch_dir)
        r1.addWidget(self.edBatchDir, 1)
        r1.addWidget(b_dir)
        r1.addWidget(b_scan)
        lay.addLayout(r1)

        cols = QHBoxLayout()
        self.tblBatch = QTableWidget(0, 6)
        self.tblBatch.setHorizontalHeaderLabels(["✓", "Карта", "Вес", "Рекл.", "Щиты/.txt", "Найденные баннеры"])
        self.tblBatch.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tblBatch.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tblBatch.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tblBatch.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tblBatch.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.tblBatch.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.tblBatch.verticalHeader().setVisible(False)
        cols.addWidget(self.tblBatch, 5)

        gb = QGroupBox("Единый бренд для всех выбранных карт")
        gb.setMaximumWidth(410)
        f = QFormLayout(gb)
        self.cbBatchMode = QComboBox()
        self.cbBatchMode.addItem("🎨 Заменить чужую рекламу на СВОЙ бренд", "replace_own")
        self.cbBatchMode.addItem("🧹 Стереть рекламу (залить фоном карты)", "clean_neutral")
        f.addRow("Режим:", self.cbBatchMode)

        self.edBatchTitle = QLineEdit("SPARTA PUBLIC 18+")
        self.edBatchSub = QLineEdit("79.175.93.155:27015 · t.me/cs_sparta")
        self.edBatchSfx = QLineEdit("_clean")
        self.cbBatchStyle = QComboBox()
        for k, v in BANNER_STYLES.items():
            self.cbBatchStyle.addItem(v["name_ru"], k)
        f.addRow("Название сервера:", self.edBatchTitle)
        f.addRow("IP / TG / Сайт:", self.edBatchSub)
        f.addRow("Стиль баннера:", self.cbBatchStyle)
        f.addRow("Суффикс новых .bsp:", self.edBatchSfx)

        self.chkBatchMirror = QCheckBox("⇄ Авто-зеркало обратной стороны щитов")
        self.chkBatchMirror.setChecked(True)
        self.chkBatchBz2 = QCheckBox("📦 Сразу собрать FastDL .bz2 зеркало")
        self.chkBatchBz2.setChecked(True)
        self.chkBatchKillRot = QCheckBox("🛑 Демонтировать поворотные щиты")
        f.addRow(self.chkBatchMirror)
        f.addRow(self.chkBatchBz2)
        f.addRow(self.chkBatchKillRot)

        b_run = QPushButton("🚀 Очистить / Ребрендить выбранные карты...")
        b_run.setProperty("accent", "sparta")
        b_run.setMinimumHeight(38)
        b_run.clicked.connect(self._run_batch_clean)
        f.addRow(b_run)
        cols.addWidget(gb, 2)
        lay.addLayout(cols, 1)
        return w

    def _pick_batch_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите папку maps/ с картами .bsp", self.edBatchDir.text())
        if d:
            self.edBatchDir.setText(d)
            self._scan_batch_dir()

    def _scan_batch_dir(self) -> None:
        d = self.edBatchDir.text().strip()
        if not d or not Path(d).is_dir():
            return
        rows = scan_maps_folder_for_ads(d)
        self._batch_rows = rows
        self.tblBatch.setRowCount(len(rows))
        ad_maps = 0
        for r, item in enumerate(rows):
            chk = QTableWidgetItem("")
            chk.setFlags(chk.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            chk.setCheckState(Qt.CheckState.Checked if item["has_ads"] else Qt.CheckState.Unchecked)
            self.tblBatch.setItem(r, 0, chk)
            self.tblBatch.setItem(r, 1, QTableWidgetItem(item["map_name"]))
            self.tblBatch.setItem(r, 2, QTableWidgetItem(f"{item['size_kb']:.0f} КБ"))
            it_ad = QTableWidgetItem(str(item["ad_textures_count"]))
            if item["has_ads"]:
                ad_maps += 1
                it_ad.setForeground(QColor("#F0BA49"))
            self.tblBatch.setItem(r, 3, it_ad)
            self.tblBatch.setItem(r, 4, QTableWidgetItem(f"{item['rotating_slats_count']} / {item['txt_ad_lines_count']}"))
            self.tblBatch.setItem(r, 5, QTableWidgetItem(", ".join(item["ad_texture_names"]) or ("чисто" if not item["error"] else item["error"])))
        self.lblFoot.setText(f"Просканировано карт: {len(rows)} · С найденной рекламой: {ad_maps}")

    def _run_batch_clean(self) -> None:
        chosen = [
            self._batch_rows[r]["bsp_path"]
            for r in range(self.tblBatch.rowCount())
            if self.tblBatch.item(r, 0) and self.tblBatch.item(r, 0).checkState() == Qt.CheckState.Checked
        ]
        if not chosen:
            QMessageBox.information(self, "Нет выбранных карт", "Отметьте галочками хотя бы одну карту в таблице.")
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Папка для сохранения чистых карт + FastDL")
        if not out_dir:
            return

        def _done(res: dict[str, Any]) -> None:
            QMessageBox.information(
                self, "Пакетная очистка завершена!",
                f"Обработано карт: {res['processed_count']} (ошибок: {res['errors_count']})\n"
                f"Заменено рекламных текстур: {res['total_textures_replaced']}\n"
                f"Удалено строк в .txt: {res['total_txt_lines_removed']}\n"
                f"Собрано FastDL .bz2: {res['bz2_files_created']}\n\nПапка: {res['out_dir']}",
            )

        _run_async_dlg(
            self, f"Пакетная очистка {len(chosen)} карт...",
            batch_clean_and_rebrand_maps, _done, "Ошибка пакетной очистки",
            chosen, out_dir,
            mode=str(self.cbBatchMode.currentData() or "replace_own"),
            name_suffix=self.edBatchSfx.text().strip() or "_clean",
            banner_title=self.edBatchTitle.text().strip(),
            banner_subtitle=self.edBatchSub.text().strip(),
            banner_style=str(self.cbBatchStyle.currentData() or "sparta_gold"),
            respect_auto_mirror=self.chkBatchMirror.isChecked(),
            remove_rotating_billboards=self.chkBatchKillRot.isChecked(),
            also_build_bz2_fastdl=self.chkBatchBz2.isChecked(),
        )

    # --- Tab 1: Feature #2 Entity X-Ray Editor ---
    def _build_tab_entities(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(7)
        lay.addWidget(_step_banner(
            "<b>🔬 Визуальный редактор Entities карты .bsp («Рентген карты» без Hammer и ripent)</b><br>"
            "Выключайте навязчивую музыку (<code>ambient_generic</code>), удаляйте тормозящие спрайты/лучи, правьте <code>func_buyzone</code>, <code>game_player_equip</code> и любые поля — без перекомпиляции карты!"
        ))

        flt = QHBoxLayout()
        self.cbEntCat = QComboBox()
        for c in ("Все категории", "Звук / Эффекты / Текст", "Геймплей / Зоны", "Браши / Двери", "Модели / NPC", "Спавны", "Триггеры / Логика", "Освещение", "Прочее"):
            self.cbEntCat.addItem(c)
        self.cbEntCat.currentIndexChanged.connect(self._refresh_entities_list)
        self.edEntSearch = QLineEdit()
        self.edEntSearch.setPlaceholderText("Поиск по classname, model, targetname, тексту...")
        self.edEntSearch.textChanged.connect(self._refresh_entities_list)
        b_mute = QPushButton("🔇 Удалить всю музыку (ambient_generic)")
        b_mute.clicked.connect(lambda: self._quick_delete_by_class("ambient_generic"))
        flt.addWidget(self.cbEntCat)
        flt.addWidget(self.edEntSearch, 1)
        flt.addWidget(b_mute)
        lay.addLayout(flt)

        cols = QHBoxLayout()
        self.listEnts = QListWidget()
        self.listEnts.currentItemChanged.connect(self._on_ent_selected)
        cols.addWidget(self.listEnts, 2)

        right = QVBoxLayout()
        self.tblEntKv = QTableWidget(0, 2)
        self.tblEntKv.setHorizontalHeaderLabels(["Ключ (Key)", "Значение (Value)"])
        self.tblEntKv.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tblEntKv.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tblEntKv.verticalHeader().setVisible(False)
        right.addWidget(self.tblEntKv, 1)

        er = QHBoxLayout()
        b_add_kv = QPushButton("+ Поле")
        b_add_kv.clicked.connect(self._ent_add_kv)
        b_apply_kv = QPushButton("✓ Применить правки")
        b_apply_kv.clicked.connect(self._ent_apply_kv)
        b_clone = QPushButton("📋 Клонировать")
        b_clone.clicked.connect(self._ent_clone)
        b_del = QPushButton("🗑 Удалить Entity")
        b_del.clicked.connect(self._ent_delete)
        er.addWidget(b_add_kv)
        er.addWidget(b_apply_kv)
        er.addWidget(b_clone)
        er.addWidget(b_del)
        right.addLayout(er)

        b_save_ent = QPushButton("💾 Сохранить изменённые Entities в карту (.bsp)...")
        b_save_ent.setProperty("accent", "sparta")
        b_save_ent.setMinimumHeight(36)
        b_save_ent.clicked.connect(self._save_entities_bsp)
        right.addWidget(b_save_ent)
        cols.addLayout(right, 3)
        lay.addLayout(cols, 1)
        return w

    def _refresh_entities_list(self) -> None:
        self.listEnts.clear()
        cat = self.cbEntCat.currentText()
        q = self.edEntSearch.text().strip().lower()
        for idx, e in enumerate(self._entities):
            if cat != "Все категории" and e["category"] != cat:
                continue
            blob = f"{e['classname']} {e['summary']}".lower()
            if q and q not in blob:
                continue
            it = QListWidgetItem(f"[{idx}] {e['classname']}  —  {e['summary'] or e['category']}")
            it.setData(Qt.ItemDataRole.UserRole, idx)
            self.listEnts.addItem(it)
        if self.listEnts.count() > 0:
            self.listEnts.setCurrentRow(0)

    def _on_ent_selected(self, cur, _prev) -> None:
        if cur is None:
            self.tblEntKv.setRowCount(0)
            return
        idx = int(cur.data(Qt.ItemDataRole.UserRole))
        if not (0 <= idx < len(self._entities)):
            return
        pairs = self._entities[idx]["pairs"]
        self.tblEntKv.setRowCount(len(pairs))
        for r, (k, v) in enumerate(pairs):
            self.tblEntKv.setItem(r, 0, QTableWidgetItem(str(k)))
            self.tblEntKv.setItem(r, 1, QTableWidgetItem(str(v)))

    def _ent_add_kv(self) -> None:
        r = self.tblEntKv.rowCount()
        self.tblEntKv.insertRow(r)
        self.tblEntKv.setItem(r, 0, QTableWidgetItem("new_key"))
        self.tblEntKv.setItem(r, 1, QTableWidgetItem(""))

    def _ent_apply_kv(self) -> None:
        cur = self.listEnts.currentItem()
        if cur is None:
            return
        idx = int(cur.data(Qt.ItemDataRole.UserRole))
        new_pairs = []
        for r in range(self.tblEntKv.rowCount()):
            k = (self.tblEntKv.item(r, 0).text() if self.tblEntKv.item(r, 0) else "").strip()
            v = (self.tblEntKv.item(r, 1).text() if self.tblEntKv.item(r, 1) else "").strip()
            if k:
                new_pairs.append([k, v])
        if new_pairs:
            self._entities[idx]["pairs"] = new_pairs
            ed = dict(new_pairs)
            self._entities[idx]["classname"] = ed.get("classname", "unknown")
            self._refresh_entities_list()

    def _ent_clone(self) -> None:
        cur = self.listEnts.currentItem()
        if cur is None:
            return
        idx = int(cur.data(Qt.ItemDataRole.UserRole))
        if idx == 0:
            return
        dup = dict(self._entities[idx])
        dup["pairs"] = [list(kv) for kv in self._entities[idx]["pairs"]]
        self._entities.append(dup)
        self._refresh_entities_list()

    def _ent_delete(self) -> None:
        cur = self.listEnts.currentItem()
        if cur is None:
            return
        idx = int(cur.data(Qt.ItemDataRole.UserRole))
        if idx == 0:
            QMessageBox.warning(self, "Защита worldspawn", "Сущность #0 (worldspawn) удалять нельзя!")
            return
        self._entities.pop(idx)
        self._refresh_entities_list()

    def _quick_delete_by_class(self, cls_name: str) -> None:
        before = len(self._entities)
        self._entities = [e for i, e in enumerate(self._entities) if i == 0 or e["classname"].lower() != cls_name.lower()]
        removed = before - len(self._entities)
        self._refresh_entities_list()
        self.lblFoot.setText(f"Удалено объектов {cls_name}: {removed} (нажмите «Сохранить в .bsp» для записи).")

    def _save_entities_bsp(self) -> None:
        if not self.bsp:
            return
        default_out = str(self.bsp.path.with_name(f"{self.bsp.path.stem}_ent.bsp"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить карту с обновлёнными Entities", default_out, "GoldSrc BSP (*.bsp)")
        if not out_p:
            return
        res = patch_bsp_entities_binary(self.bsp.path, out_p, [e["pairs"] for e in self._entities])
        QMessageBox.information(
            self, "Entities сохранены!",
            f"Карта: {res['bsp_path']}\nEntities: {res['old_entities_count']} → {res['new_entities_count']}",
        )

    # --- Tab 2: Feature #3 2D Radar Overview Generator ---
    def _build_tab_overview(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(8)
        lay.addWidget(_step_banner(
            "<b>🗺️ Автогенератор 2D-радара (overviews/&lt;map&gt;.bmp + .txt) за 1 секунду</b><br>"
            "Строит точный вид сверху прямо из 3D-геометрии .bsp, автоматически вычисляет <code>ZOOM / ORIGIN / ROTATED / HEIGHT</code> и сохраняет 8-битный BMP с прозрачным зелёным фоном #00FF00!"
        ))

        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("Срез крыш (%):"))
        self.sldOvCut = QSlider(Qt.Orientation.Horizontal)
        self.sldOvCut.setRange(40, 100)
        self.sldOvCut.setValue(72)
        self.lblOvCut = QLabel("72%")
        self.sldOvCut.valueChanged.connect(lambda v: self.lblOvCut.setText(f"{v}%"))
        self.chkOvMarkers = QCheckBox("Метки T / CT / A / B")
        self.chkOvMarkers.setChecked(True)
        b_gen = QPushButton("🗺️ Сгенерировать 2D-радар (Превью)")
        b_gen.setProperty("accent", "sparta")
        b_gen.clicked.connect(self._run_generate_overview)
        b_save = QPushButton("💾 Сохранить overviews/*.bmp + .txt...")
        b_save.setProperty("accent", "ok")
        b_save.clicked.connect(self._save_overview_pack)
        ctrl.addWidget(self.sldOvCut, 1)
        ctrl.addWidget(self.lblOvCut)
        ctrl.addWidget(self.chkOvMarkers)
        ctrl.addWidget(b_gen)
        ctrl.addWidget(b_save)
        lay.addLayout(ctrl)

        cols = QHBoxLayout()
        self.lblOvPreview = QLabel("Откройте карту .bsp и нажмите «Сгенерировать 2D-радар».")
        self.lblOvPreview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblOvPreview.setMinimumSize(580, 420)
        self.lblOvPreview.setStyleSheet("background: #10151E; border: 1px solid #2D394D; border-radius: 6px;")
        cols.addWidget(self.lblOvPreview, 3)

        self.txtOvCalib = QPlainTextEdit()
        self.txtOvCalib.setReadOnly(True)
        self.txtOvCalib.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.txtOvCalib.setMinimumWidth(330)
        self.txtOvCalib.setPlaceholderText("Здесь появится точный конфиг overviews/<map>.txt...")
        self.txtOvCalib.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        cols.addWidget(self.txtOvCalib, 2)
        lay.addLayout(cols, 1)
        return w

    def _run_generate_overview(self) -> None:
        if not self.bsp:
            QMessageBox.information(self, "Нет карты", "Сначала откройте карту .bsp сверху.")
            return
        import tempfile
        tmp_d = Path(tempfile.gettempdir()) / "sparta_ov_preview"
        res = generate_bsp_overview_pack(
            self.bsp.path, tmp_d,
            ceiling_cut_ratio=self.sldOvCut.value() / 100.0,
            draw_markers=self.chkOvMarkers.isChecked(),
        )
        self._overview_res = res
        self.lblOvPreview.setPixmap(_pil_to_pix(res["preview_image"], 620, 460))
        self.txtOvCalib.setPlainText(Path(res["txt_path"]).read_text("ascii", errors="ignore"))
        self.lblFoot.setText(f"2D-радар готов: ZOOM={res['zoom']} · ROTATED={res['rotated']} · Меток: {res['markers_drawn']}")

    def _save_overview_pack(self) -> None:
        if not self.bsp:
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Выберите папку cstrike/overviews/ для сохранения .bmp + .txt")
        if not out_dir:
            return
        res = generate_bsp_overview_pack(
            self.bsp.path, out_dir,
            ceiling_cut_ratio=self.sldOvCut.value() / 100.0,
            draw_markers=self.chkOvMarkers.isChecked(),
        )
        self._overview_res = res
        QMessageBox.information(
            self, "2D-радар сохранён!",
            f"BMP (8-bit GoldSrc): {res['bmp_path']}\nTXT калибровка: {res['txt_path']}\nZOOM={res['zoom']} · ORIGIN={res['origin']}",
        )

    # --- Tab 3: Feature #4 Interactive Spawn Editor & CSDM Exporter ---
    def _build_tab_spawns(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(8)
        lay.addWidget(_step_banner(
            "<b>🎯 Редактор спавнов карты с проверкой коллизий (32×32×72) и экспортом в CSDM (*.spawns.cfg)</b><br>"
            "Мгновенно проверяет каждый спавн T и CT на застревание в стенах/полу по реальному BSP-дереву коллизий и сохраняет в .bsp или конфиг DeathMatch!"
        ))

        cols = QHBoxLayout()
        self.tblSpawns = QTableWidget(0, 6)
        self.tblSpawns.setHorizontalHeaderLabels(["#", "Команда", "X", "Y", "Z", "Коллизия (32×32×72)"])
        for c_idx in range(5):
            self.tblSpawns.horizontalHeader().setSectionResizeMode(c_idx, QHeaderView.ResizeMode.ResizeToContents)
        self.tblSpawns.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.tblSpawns.verticalHeader().setVisible(False)
        self.tblSpawns.currentCellChanged.connect(lambda r, _c, _pr, _pc: self._on_spawn_row(r))
        cols.addWidget(self.tblSpawns, 5)

        gb = QGroupBox("Редактирование / Добавление точки")
        gb.setMaximumWidth(390)
        f = QFormLayout(gb)
        self.cbSpTeam = QComboBox()
        self.cbSpTeam.addItems(["T", "CT"])
        self.spSpX = QDoubleSpinBox(); self.spSpX.setRange(-8192, 8192); self.spSpX.setDecimals(1)
        self.spSpY = QDoubleSpinBox(); self.spSpY.setRange(-8192, 8192); self.spSpY.setDecimals(1)
        self.spSpZ = QDoubleSpinBox(); self.spSpZ.setRange(-8192, 8192); self.spSpZ.setDecimals(1)
        self.spSpYaw = QDoubleSpinBox(); self.spSpYaw.setRange(-360, 360); self.spSpYaw.setDecimals(1)
        f.addRow("Команда:", self.cbSpTeam)
        f.addRow("X:", self.spSpX)
        f.addRow("Y:", self.spSpY)
        f.addRow("Z:", self.spSpZ)
        f.addRow("Поворот (Yaw°):", self.spSpYaw)

        r_btn = QHBoxLayout()
        b_add = QPushButton("+ Добавить")
        b_add.clicked.connect(self._spawn_add)
        b_upd = QPushButton("✓ Обновить")
        b_upd.clicked.connect(self._spawn_update)
        b_del = QPushButton("🗑 Удалить")
        b_del.clicked.connect(self._spawn_delete)
        r_btn.addWidget(b_add); r_btn.addWidget(b_upd); r_btn.addWidget(b_del)
        f.addRow(r_btn)

        b_save_bsp = QPushButton("💾 Сохранить спавны в .bsp...")
        b_save_bsp.setProperty("accent", "sparta")
        b_save_bsp.clicked.connect(self._save_spawns_bsp)
        b_exp_csdm = QPushButton("📤 Экспорт CSDM (*.spawns.cfg)...")
        b_exp_csdm.setProperty("accent", "ok")
        b_exp_csdm.clicked.connect(self._export_csdm)
        b_imp_csdm = QPushButton("📥 Импорт CSDM (*.spawns.cfg)...")
        b_imp_csdm.clicked.connect(self._import_csdm)
        f.addRow(b_save_bsp)
        f.addRow(b_exp_csdm)
        f.addRow(b_imp_csdm)
        cols.addWidget(gb, 2)
        lay.addLayout(cols, 1)
        return w

    def _refresh_spawns_table(self) -> None:
        self.tblSpawns.setRowCount(len(self._spawns))
        for r, sp in enumerate(self._spawns):
            self.tblSpawns.setItem(r, 0, QTableWidgetItem(str(r + 1)))
            it_t = QTableWidgetItem(sp["team"])
            it_t.setForeground(QColor("#FF6B72" if sp["team"] == "T" else "#5DA6FF"))
            self.tblSpawns.setItem(r, 1, it_t)
            ox, oy, oz = sp["origin"]
            self.tblSpawns.setItem(r, 2, QTableWidgetItem(f"{ox:.1f}"))
            self.tblSpawns.setItem(r, 3, QTableWidgetItem(f"{oy:.1f}"))
            self.tblSpawns.setItem(r, 4, QTableWidgetItem(f"{oz:.1f}"))
            cl = sp.get("clearance")
            if cl is None and self.bsp is not None:
                others = [tuple(s["origin"]) for j, s in enumerate(self._spawns) if j != r]
                cl = check_bsp_spawn_clearance(self.bsp, (ox, oy, oz), existing_spawns=others)  # type: ignore[arg-type]
                sp["clearance"] = cl
            st_txt = ("✅ " + cl["message"]) if (cl and cl["ok"]) else ("❌ " + (cl["message"] if cl else "?"))
            it_cl = QTableWidgetItem(st_txt)
            it_cl.setForeground(QColor("#3BD484" if (cl and cl["ok"]) else "#FF6B72"))
            self.tblSpawns.setItem(r, 5, it_cl)
        if self._spawns:
            cur_r = self.tblSpawns.currentRow()
            if not (0 <= cur_r < len(self._spawns)):
                cur_r = 0
                self.tblSpawns.selectRow(0)
            self._on_spawn_row(cur_r)

    def _on_spawn_row(self, row: int) -> None:
        if not (0 <= row < len(self._spawns)):
            return
        sp = self._spawns[row]
        self.cbSpTeam.setCurrentText(sp["team"])
        self.spSpX.setValue(float(sp["origin"][0]))
        self.spSpY.setValue(float(sp["origin"][1]))
        self.spSpZ.setValue(float(sp["origin"][2]))
        self.spSpYaw.setValue(float(sp.get("yaw", 0.0)))

    def _spawn_add(self) -> None:
        self._spawns.append({
            "team": self.cbSpTeam.currentText(),
            "origin": [self.spSpX.value(), self.spSpY.value(), self.spSpZ.value()],
            "yaw": self.spSpYaw.value(),
        })
        self._refresh_spawns_table()

    def _spawn_update(self) -> None:
        r = self.tblSpawns.currentRow()
        if not (0 <= r < len(self._spawns)):
            return
        self._spawns[r]["team"] = self.cbSpTeam.currentText()
        self._spawns[r]["origin"] = [self.spSpX.value(), self.spSpY.value(), self.spSpZ.value()]
        self._spawns[r]["yaw"] = self.spSpYaw.value()
        self._spawns[r].pop("clearance", None)
        self._refresh_spawns_table()

    def _spawn_delete(self) -> None:
        r = self.tblSpawns.currentRow()
        if 0 <= r < len(self._spawns):
            self._spawns.pop(r)
            self._refresh_spawns_table()

    def _save_spawns_bsp(self) -> None:
        if not self.bsp:
            return
        default_out = str(self.bsp.path.with_name(f"{self.bsp.path.stem}_spawns.bsp"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить .bsp с обновлёнными спавнами", default_out, "GoldSrc BSP (*.bsp)")
        if not out_p:
            return
        res = save_spawns_to_bsp_binary(self.bsp.path, out_p, self._spawns)
        QMessageBox.information(self, "Спавны сохранены!", f"Карта: {res['bsp_path']}\nT: {res['t_count']} · CT: {res['ct_count']}")

    def _export_csdm(self) -> None:
        stem = self.bsp.path.stem if self.bsp else "map"
        out_p, _ = QFileDialog.getSaveFileName(self, "Экспорт CSDM спавнов", f"{stem}.spawns.cfg", "CSDM Config (*.cfg)")
        if not out_p:
            return
        res = export_csdm_spawns_cfg(self._spawns, out_p)
        QMessageBox.information(self, "CSDM конфиг готов!", f"Сохранено точек: {res['spawns_written']}\nФайл: {res['cfg_path']}")

    def _import_csdm(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Импорт CSDM (*.spawns.cfg)", "", "CSDM Config (*.cfg);;Все файлы (*.*)")
        if not f:
            return
        self._spawns = import_csdm_spawns_cfg(f)
        self._refresh_spawns_table()

    # --- Tab 4: Extra #1 Embed External .wad Textures into .bsp (`-nowadtextures`) ---
    def _build_tab_wad_embed(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(8)
        lay.addWidget(_step_banner(
            "<b>📦 Вшивание внешних .wad внутрь .bsp (Анти-краш «Couldn't open *.wad» без перекомпиляции!)</b><br>"
            "Вытягивает нужные текстуры из внешних .wad (включая Steam cstrike/ и valve/) и вшивает их прямо в <code>LUMP_TEXTURES</code> карты. "
            "Игрокам больше не нужно качать 15 МБ .wad ради 3 текстур, а сервер перестанет выкидывать игроков с ошибкой WAD!"
        ))

        r_extra = QHBoxLayout()
        self.edExtraWadDir = QLineEdit()
        self.edExtraWadDir.setPlaceholderText("Доп. папка с .wad (необязательно — cstrike/ и valve/ ищутся автоматически)...")
        b_pick_w = QPushButton("📁 Папка с .wad...")
        b_pick_w.clicked.connect(self._pick_extra_wad_dir)
        b_rescan = QPushButton("🔍 Проверить .wad карты")
        b_rescan.clicked.connect(self._refresh_wad_embed_tab)
        r_extra.addWidget(self.edExtraWadDir, 1)
        r_extra.addWidget(b_pick_w)
        r_extra.addWidget(b_rescan)
        lay.addLayout(r_extra)

        self.lblWadSummary = QLabel("Откройте карту .bsp сверху, чтобы проверить её внешние .wad-зависимости.")
        self.lblWadSummary.setWordWrap(True)
        self.lblWadSummary.setStyleSheet("font-size: 13px; font-weight: 700; color: #F0BA49;")
        lay.addWidget(self.lblWadSummary)

        self.tblWadExt = QTableWidget(0, 4)
        self.tblWadExt.setHorizontalHeaderLabels(["#", "Текстура", "Размер", "Статус / Источник .wad"])
        for c_i in (0, 1, 2):
            self.tblWadExt.horizontalHeader().setSectionResizeMode(c_i, QHeaderView.ResizeMode.ResizeToContents)
        self.tblWadExt.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tblWadExt.verticalHeader().setVisible(False)
        self.tblWadExt.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.tblWadExt, 1)

        act_r = QHBoxLayout()
        self.chkClearWadKey = QCheckBox("Очистить список wad в worldspawn (сделать .bsp 100% автономной)")
        self.chkClearWadKey.setChecked(True)
        b_emb = QPushButton("📦 Вшить все внешние .wad внутрь .bsp...")
        b_emb.setProperty("accent", "sparta")
        b_emb.setMinimumHeight(36)
        b_emb.clicked.connect(self._run_embed_wads)
        b_exp = QPushButton("📤 Экспортировать текстуры карты в .wad...")
        b_exp.setProperty("accent", "ok")
        b_exp.setMinimumHeight(36)
        b_exp.clicked.connect(self._run_export_bsp_wad)
        act_r.addWidget(self.chkClearWadKey, 1)
        act_r.addWidget(b_emb)
        act_r.addWidget(b_exp)
        lay.addLayout(act_r)
        return w

    def _pick_extra_wad_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите дополнительную папку с файлами .wad", self.edExtraWadDir.text())
        if d:
            self.edExtraWadDir.setText(d)
            self._refresh_wad_embed_tab()

    def _refresh_wad_embed_tab(self) -> None:
        if not self.bsp:
            return
        extra = [self.edExtraWadDir.text().strip()] if self.edExtraWadDir.text().strip() else None
        rep = inspect_bsp_external_wads(self.bsp.path, extra_wad_dirs=extra)
        self._wad_inspect = rep
        if rep["external_count"] == 0:
            self.lblWadSummary.setText(
                f"✅ Карта {rep['map_name']}.bsp уже автономна: все {rep['embedded_count']} текстур вшиты внутрь (0 внешних .wad)."
            )
            self.lblWadSummary.setStyleSheet("font-size: 13px; font-weight: 700; color: #3BD484;")
        else:
            self.lblWadSummary.setText(
                f"Карта {rep['map_name']}.bsp · Вшито: {rep['embedded_count']} · Внешних (в .wad): {rep['external_count']} · "
                f"Найдено для вшивки: {rep['resolvable_count']} · Не найдено: {rep['missing_count']}  |  WAD: {', '.join(rep['wad_list']) or 'нет'}"
            )
            self.lblWadSummary.setStyleSheet("font-size: 13px; font-weight: 700; color: #F0BA49;")

        rows = [("ok", x) for x in rep["resolvable"]] + [("miss", x) for x in rep["missing"]]
        self.tblWadExt.setRowCount(len(rows))
        for r, (kind, x) in enumerate(rows):
            self.tblWadExt.setItem(r, 0, QTableWidgetItem(str(x["index"])))
            self.tblWadExt.setItem(r, 1, QTableWidgetItem(x["name"]))
            self.tblWadExt.setItem(r, 2, QTableWidgetItem(x["size"]))
            if kind == "ok":
                it = QTableWidgetItem(f"✅ Найдено в {x['source_wad']} — готово к вшивке")
                it.setForeground(QColor("#3BD484"))
            else:
                it = QTableWidgetItem("❌ Не найдено (укажите папку с кастомным .wad выше)")
                it.setForeground(QColor("#FF6B72"))
            self.tblWadExt.setItem(r, 3, it)

    def _run_embed_wads(self) -> None:
        if not self.bsp:
            QMessageBox.information(self, "Нет карты", "Сначала откройте карту .bsp сверху.")
            return
        default_out = str(self.bsp.path.with_name(f"{self.bsp.path.stem}_nowad.bsp"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить автономную карту .bsp (с вшитыми .wad)", default_out, "GoldSrc BSP (*.bsp)")
        if not out_p:
            return
        extra = [self.edExtraWadDir.text().strip()] if self.edExtraWadDir.text().strip() else None

        def _done(res: dict[str, Any]) -> None:
            QMessageBox.information(
                self, "Текстуры .wad вшиты в .bsp!",
                f"Карта: {res['bsp_path']}\n"
                f"Вшито текстур: {res['embedded_now_count']} · Осталось внешних: {res['final_external_count']}\n"
                f"Размер: {res['before_kb']} → {res['after_kb']} КБ\n"
                f"Поле wad в worldspawn очищено: {'Да' if res['wad_key_cleared'] else 'Нет'}",
            )
            self._load_bsp(res["bsp_path"])

        _run_async_dlg(
            self, "Вшивание внешних .wad текстур в .bsp...",
            embed_external_wads_into_bsp, _done, "Ошибка вшивания WAD",
            self.bsp.path, out_p,
            extra_wad_dirs=extra,
            clear_wad_key=self.chkClearWadKey.isChecked(),
        )

    def _run_export_bsp_wad(self) -> None:
        if not self.bsp:
            return
        out_w, _ = QFileDialog.getSaveFileName(self, "Экспортировать текстуры карты в WAD3", f"{self.bsp.path.stem}.wad", "GoldSrc WAD3 (*.wad)")
        if not out_w:
            return

        def _done(res: dict[str, Any]) -> None:
            QMessageBox.information(self, "WAD3 создан!", f"Экспортировано текстур: {res['textures_exported']} ({res['size_kb']} КБ)\n{res['wad_path']}")

        _run_async_dlg(self, "Экспорт текстур карты в WAD3...", export_bsp_textures_to_wad, _done, "Ошибка экспорта WAD", self.bsp.path, out_w)

    # --- Tab 5: Extra #4 Pre-Flight Audit of maps/ + Batch .res / mapcycle.txt / maps.ini ---
    def _build_tab_preflight(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(8)
        lay.addWidget(_step_banner(
            "<b>✅ Pre-Flight Аудит карт перед заливкой на сервер + 1-клик .res / mapcycle.txt / maps.ini</b><br>"
            "Проверяет ВСЕ карты в <code>cstrike/maps/</code> на причины вылетов (отсутствующие .wad, модели, спрайты, 6 граней неба, регистр Linux, спавны &lt;32) и в 1 клик строит чистые конфиги!"
        ))

        top = QHBoxLayout()
        self.edPfDir = QLineEdit(discover_tools().get("cs16_maps") or "")
        self.edPfDir.setPlaceholderText("Выберите папку cstrike/ или cstrike/maps/...")
        b_pick = QPushButton("📁 Папка cstrike/ или maps/...")
        b_pick.clicked.connect(self._pick_pf_dir)
        b_scan = QPushButton("🔍 Запустить Pre-Flight аудит")
        b_scan.setProperty("accent", "sparta")
        b_scan.clicked.connect(self._run_preflight_scan)
        top.addWidget(self.edPfDir, 1)
        top.addWidget(b_pick)
        top.addWidget(b_scan)
        lay.addLayout(top)

        self.lblPfSummary = QLabel("Выберите папку карт сервера и нажмите «Запустить Pre-Flight аудит».")
        self.lblPfSummary.setStyleSheet("font-size: 13px; font-weight: 700; color: #F0BA49;")
        lay.addWidget(self.lblPfSummary)

        self.tblPf = QTableWidget(0, 6)
        self.tblPf.setHorizontalHeaderLabels(["Статус", "Карта", "Вес", "Спавны", "Внеш. WAD", "Ошибки / Предупреждения"])
        for c_i in range(5):
            self.tblPf.horizontalHeader().setSectionResizeMode(c_i, QHeaderView.ResizeMode.ResizeToContents)
        self.tblPf.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.tblPf.verticalHeader().setVisible(False)
        self.tblPf.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.tblPf, 1)

        foot_pf = QHBoxLayout()
        self.btnPfRes = QPushButton("📄 Сгенерировать чистые .res (Linux) для всех карт")
        self.btnPfRes.setProperty("accent", "ok")
        self.btnPfRes.setEnabled(False)
        self.btnPfRes.clicked.connect(self._run_pf_gen_res)
        self.btnPfCycle = QPushButton("📋 Сохранить mapcycle.txt + maps.ini (без краш-карт)...")
        self.btnPfCycle.setProperty("accent", "sparta")
        self.btnPfCycle.setEnabled(False)
        self.btnPfCycle.clicked.connect(self._run_pf_write_cycle)
        foot_pf.addWidget(self.btnPfRes)
        foot_pf.addWidget(self.btnPfCycle)
        lay.addLayout(foot_pf)
        return w

    def _pick_pf_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите папку cstrike/ или cstrike/maps/", self.edPfDir.text())
        if d:
            self.edPfDir.setText(d)

    def _apply_preflight_report(self, rep: dict[str, Any]) -> None:
        self._preflight_rep = rep
        rows = rep["maps"]
        self.tblPf.setRowCount(len(rows))
        for r, item in enumerate(rows):
            st = item["status"]
            st_lbl = "✅ ГОТОВА" if st == "ok" else ("⚠ ПРЕДУПР." if st == "warn" else "❌ КРАШ-РИСК")
            it_st = QTableWidgetItem(st_lbl)
            it_st.setForeground(QColor("#3BD484" if st == "ok" else ("#F0BA49" if st == "warn" else "#FF6B72")))
            self.tblPf.setItem(r, 0, it_st)
            self.tblPf.setItem(r, 1, QTableWidgetItem(item["map_name"]))
            self.tblPf.setItem(r, 2, QTableWidgetItem(f"{item['size_kb']:.0f} КБ"))
            self.tblPf.setItem(r, 3, QTableWidgetItem(item["spawns"]))
            self.tblPf.setItem(r, 4, QTableWidgetItem(str(item["external_tex"])))
            notes = item["errors"] + item["warnings"]
            self.tblPf.setItem(r, 5, QTableWidgetItem("; ".join(notes) or "Всё чисто — готова к запуску!"))
        self.lblPfSummary.setText(
            f"Проверено карт: {rep['total_maps']}  |  ✅ Готовы: {rep['ready_count']}  |  ⚠ Предупреждений: {rep['warn_count']}  |  ❌ Краш-риск: {rep['crash_count']}"
        )
        self.btnPfRes.setEnabled(len(rows) > 0)
        self.btnPfCycle.setEnabled(len(rows) > 0)

    def _run_preflight_scan(self) -> None:
        d = self.edPfDir.text().strip()
        if not d or not Path(d).is_dir():
            return
        _run_async_dlg(self, "Pre-Flight аудит карт перед заливкой на сервер...", preflight_audit_maps_folder, self._apply_preflight_report, "Ошибка Pre-Flight аудита", d)

    def _run_pf_gen_res(self) -> None:
        if not self._preflight_rep:
            return
        res = generate_clean_res_for_maps(self._preflight_rep["maps"], lowercase_linux=True)
        QMessageBox.information(
            self, "Файлы .res готовы!",
            f"Создано/обновлено .res файлов: {res['res_written_count']}\nПропущено (без кастомных ресурсов или с ошибками): {res['skipped_count']}",
        )

    def _run_pf_write_cycle(self) -> None:
        if not self._preflight_rep:
            return
        out_d = QFileDialog.getExistingDirectory(self, "Папка cstrike/ для сохранения mapcycle.txt и maps.ini", self._preflight_rep["cstrike_dir"])
        if not out_d:
            return
        res = write_mapcycle_and_maps_ini(self._preflight_rep["maps"], out_d, include_warnings=True)
        QMessageBox.information(
            self, "Списки карт готовы!",
            f"Включено валидных карт: {res['maps_included']} (отсеяно краш-карт: {res['excluded_crash_maps']})\n\n"
            f"mapcycle.txt: {res['mapcycle_path']}\nmaps.ini: {res['maps_ini_path']}",
        )


# ===========================================================================
# 2. ServerFpsProfilerDialog — Feature #5
# ===========================================================================

class ServerFpsProfilerDialog(QDialog):
    """Top-20 Server FPS Killers & FastDL Weight Profiler + 1-Click Auto-Optimizer."""

    def __init__(self, initial_dir: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self._report: dict[str, Any] | None = None
        self.setWindowTitle(f"SPARTA Профайлер «FPS и вес сборки» — cstrike/ & valve/ (v{APP_VERSION})")
        self.resize(1060, 690)

        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner(
            "<b>📊 Профайлер «FPS и вес сборки» (ТОП-20 пожирателей FPS и трафика FastDL)</b><br>"
            "Показывает, какие именно модели (.mdl), звуки (.wav), карты (.bsp) и спрайты (.spr) просаживают FPS игроков и тормозят скачивание — и оптимизирует весь ТОП в 1 клик!"
        ))

        top = QHBoxLayout()
        self.edDir = QLineEdit(initial_dir or (discover_tools().get("cs16_dir") or ""))
        b_pick = QPushButton("📁 Папка cstrike/ или valve/...")
        b_pick.clicked.connect(self._pick_dir)
        b_scan = QPushButton("🔍 Просканировать сборку")
        b_scan.setProperty("accent", "sparta")
        b_scan.clicked.connect(self._run_scan)
        top.addWidget(self.edDir, 1)
        top.addWidget(b_pick)
        top.addWidget(b_scan)
        lay.addLayout(top)

        self.lblSummary = QLabel("Выберите папку сборки сервера и нажмите «Просканировать сборку».")
        self.lblSummary.setStyleSheet("font-size: 13px; font-weight: 700; color: #F0BA49; padding: 4px 0;")
        lay.addWidget(self.lblSummary)

        self.tabs = QTabWidget()
        self.tblFps = self._make_table()
        self.tblWeight = self._make_table()
        self.tabs.addTab(self.tblFps, "🔥 ТОП-20 по FPS")
        self.tabs.addTab(self.tblWeight, "📦 ТОП-20 по весу")
        lay.addWidget(self.tabs, 1)

        foot = QHBoxLayout()
        self.btnOptTop = QPushButton("⚡ Оптимизировать весь ТОП без потерь (Lossless QEM + WAV 22kHz Mono)")
        self.btnOptTop.setProperty("accent", "ok")
        self.btnOptTop.setEnabled(False)
        self.btnOptTop.clicked.connect(self._run_opt_top)
        b_close = QPushButton("Закрыть")
        b_close.clicked.connect(self.accept)
        foot.addWidget(self.btnOptTop, 1)
        foot.addWidget(b_close)
        lay.addLayout(foot)

    def _make_table(self) -> QTableWidget:
        t = QTableWidget(0, 5)
        t.setHorizontalHeaderLabels(["Тип", "Файл", "Вес", "Удар по FPS", "Проблемы / Рекомендации"])
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        t.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        t.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        t.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        t.verticalHeader().setVisible(False)
        return t

    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите папку cstrike/ или valve/", self.edDir.text())
        if d:
            self.edDir.setText(d)

    def _fill_table(self, tbl: QTableWidget, rows: list[dict[str, Any]]) -> None:
        tbl.setRowCount(len(rows))
        for r, x in enumerate(rows):
            tbl.setItem(r, 0, QTableWidgetItem(x["kind"].upper()))
            tbl.setItem(r, 1, QTableWidgetItem(x["rel_path"]))
            tbl.setItem(r, 2, QTableWidgetItem(f"{x['size_kb']:.0f} КБ"))
            it_f = QTableWidgetItem(f"{x['fps_impact']} / 100")
            it_f.setForeground(QColor("#FF6B72" if x["fps_impact"] >= 45 else ("#F0BA49" if x["fps_impact"] >= 20 else "#3BD484")))
            tbl.setItem(r, 3, it_f)
            tbl.setItem(r, 4, QTableWidgetItem("; ".join(x["issues"]) or "Норма"))

    def _apply_scan_report(self, rep: dict[str, Any]) -> None:
        self._report = rep
        self._fill_table(self.tblFps, rep["top_fps"])
        self._fill_table(self.tblWeight, rep["top_weight"])
        self.lblSummary.setText(
            f"Оценка FPS-здоровья: {rep['health_score']}/100  |  Файлов: {rep['total_files_scanned']} ({rep['total_mb']} МБ)  |  "
            f"FastDL .bz2 ~{rep['est_fastdl_bz2_mb']} МБ (~{rep['est_download_sec_50mbps']}с при 50 Мбит/с)  |  "
            f"Тяжёлых MDL: {rep['heavy_mdls_count']} · Проблемных WAV: {rep['bad_wavs_count']}"
        )
        self.btnOptTop.setEnabled(any(x.get("optimizable") for x in rep["top_fps"]))

    def _run_scan(self) -> None:
        d = self.edDir.text().strip()
        if not d or not Path(d).is_dir():
            return

        _run_async_dlg(self, "Сканирование сборки сервера (FPS и вес)...", profile_cstrike_fps_and_weight, self._apply_scan_report, "Ошибка сканирования", d)

    def _run_opt_top(self) -> None:
        if not self._report:
            return
        ans = QMessageBox.question(
            self, "Оптимизация ТОП-файлов",
            "Автоматически оптимизировать тяжёлые модели (Lossless QEM) и проблемные WAV (22050 Hz Mono)?\n"
            "Для каждого файла создаётся резервная копия (.bak).",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        def _done(res: dict[str, Any]) -> None:
            QMessageBox.information(
                self, "Оптимизация завершена!",
                f"Оптимизировано файлов: {res['optimized_count']} (ошибок: {res['errors_count']})\n"
                f"Сэкономлено места: {res['saved_kb']:.1f} КБ\nСнято лишних полигонов: {res['saved_tris']} tris",
            )
            self._run_scan()

        _run_async_dlg(self, "Оптимизация ТОП-пожирателей FPS...", auto_optimize_top_offenders, _done, "Ошибка оптимизации", self._report["top_fps"])


# ===========================================================================
# 3. SkinReadabilityDialog — Feature #6
# ===========================================================================

class SkinReadabilityDialog(QDialog):
    """Team Skin Readability Master (ESL / Neon Rim / Anti-Invisible) with Dark Tunnel Before/After."""

    mdlUpdated = Signal(str)

    def __init__(self, mdl: MdlModel | None = None, parent=None) -> None:
        super().__init__(parent)
        self._mdl_path: Path | None = mdl.path if mdl is not None else None
        self.setWindowTitle(f"SPARTA Мастер читаемости скинов команд (ESL / Неон-кант) — v{APP_VERSION}")
        self.resize(980, 650)

        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner(
            "<b>👕 Мастер читаемости скинов команд (ESL / Neon Rim / Анти-невидимка)</b><br>"
            "Измеряет видимость скина игрока в тёмном тоннеле (0–100) и добавляет поверх аккуратные <b>Fullbright-акценты команды</b> (T/CT/ESL/VIP) без порчи базовых текстур!"
        ))

        top = QHBoxLayout()
        self.edMdl = QLineEdit(str(self._mdl_path) if self._mdl_path else "")
        self.edMdl.setReadOnly(True)
        b_pick = QPushButton("📂 Выбрать скин игрока (.mdl)...")
        b_pick.clicked.connect(self._pick_mdl)
        top.addWidget(self.edMdl, 1)
        top.addWidget(b_pick)
        lay.addLayout(top)

        cols = QHBoxLayout()
        # Left: Dark Tunnel Before vs After
        pv_box = QGroupBox("Тест видимости в тёмном тоннеле (До → После)")
        pv_lay = QHBoxLayout(pv_box)
        self.lblBefore = QLabel("Оригинал\n(в темноте)")
        self.lblBefore.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblBefore.setMinimumSize(250, 310)
        self.lblBefore.setStyleSheet("background: #05070A; border: 1px solid #2D394D; border-radius: 6px;")
        self.lblAfter = QLabel("После подсветки\n(Fullbright-слой)")
        self.lblAfter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblAfter.setMinimumSize(250, 310)
        self.lblAfter.setStyleSheet("background: #05070A; border: 1px solid #2D394D; border-radius: 6px;")
        pv_lay.addWidget(self.lblBefore, 1)
        pv_lay.addWidget(self.lblAfter, 1)
        cols.addWidget(pv_box, 3)

        # Right: Settings
        ctrl = QGroupBox("Настройки подсветки команды")
        f = QFormLayout(ctrl)
        self.cbTeam = QComboBox()
        for k, v in TEAM_ACCENT_PRESETS.items():
            self.cbTeam.addItem(v["name_ru"], k)
        self.cbPattern = QComboBox()
        for k, v in ACCENT_PATTERN_MODES.items():
            self.cbPattern.addItem(v, k)
        self.sldCov = QSlider(Qt.Orientation.Horizontal)
        self.sldCov.setRange(8, 45)
        self.sldCov.setValue(22)
        self.chkProtectFace = QCheckBox("Защитить лицо / кожу / руки")
        self.chkProtectFace.setChecked(True)
        f.addRow("Цвет команды:", self.cbTeam)
        f.addRow("Рисунок слоя:", self.cbPattern)
        f.addRow("Насыщенность контура:", self.sldCov)
        f.addRow(self.chkProtectFace)

        self.lblScore = QLabel("Оценка видимости появится после анализа.")
        self.lblScore.setWordWrap(True)
        self.lblScore.setStyleSheet("color: #39D2F7; font-weight: 700;")
        f.addRow(self.lblScore)

        b_apply = QPushButton("✨ Применить подсветку и сохранить .mdl...")
        b_apply.setProperty("accent", "sparta")
        b_apply.setMinimumHeight(38)
        b_apply.clicked.connect(self._run_apply)
        f.addRow(b_apply)
        cols.addWidget(ctrl, 2)
        lay.addLayout(cols, 1)

        if self._mdl_path and self._mdl_path.is_file():
            self._analyze_current()

    def _pick_mdl(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите модель игрока (.mdl)", "", "GoldSrc MDL (*.mdl)")
        if f:
            self._mdl_path = Path(f)
            self.edMdl.setText(f)
            self._analyze_current()

    def _analyze_current(self) -> None:
        if not self._mdl_path or not self._mdl_path.is_file():
            return
        rep = analyze_skin_dark_visibility(self._mdl_path)
        self.lblBefore.setPixmap(_pil_to_pix(rep["dark_preview"], 270, 320))
        self.lblScore.setText(f"Оригинал в темноте: {rep['visibility_score']}/100 — {rep['grade']}")

    def _apply_readability_result(self, res: dict[str, Any]) -> None:
        self.lblBefore.setPixmap(_pil_to_pix(res["before_preview"], 270, 320))
        self.lblAfter.setPixmap(_pil_to_pix(res["after_preview"], 270, 320))
        self.lblScore.setText(
            f"✅ Видимость в темноте: {res['before_visibility']} → {res['after_visibility']} (+{res['visibility_gain']})\n"
            f"{res['after_grade']} · Слоёв: {res['accented_textures']}"
        )

    def _run_apply(self) -> None:
        if not self._mdl_path or not self._mdl_path.is_file():
            return
        tp = str(self.cbTeam.currentData() or "ct_cyan")
        default_out = str(self._mdl_path.with_name(f"{self._mdl_path.stem}_{tp}.mdl"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить скин с подсветкой команды (.mdl)", default_out, "GoldSrc MDL (*.mdl)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            self._apply_readability_result(res)
            self.mdlUpdated.emit(res["out_mdl_path"])
            QMessageBox.information(self, "Скин готов!", f"Сохранён: {res['out_mdl_path']}\nВидимость в темноте: {res['before_visibility']} → {res['after_visibility']}")

        _run_async_dlg(
            self, "Добавление Fullbright-акцентов команды...",
            apply_team_readability_accents_mdl, _done, "Ошибка обработки скина",
            self._mdl_path, out_p,
            team_preset=tp,
            pattern_mode=str(self.cbPattern.currentData() or "neon_rim_contour"),
            coverage=self.sldCov.value() / 100.0,
            protect_face_and_hands=self.chkProtectFace.isChecked(),
        )


# ===========================================================================
# 4. HudIconEditorDialog — Feature #7
# ===========================================================================

class HudIconEditorDialog(QDialog):
    """Visual HUD Icons & Killfeed Editor (640hud*.spr + weapon_*.txt + 1-click 3D .mdl silhouette)."""

    def __init__(self, current_mdl: MdlModel | None = None, parent=None) -> None:
        super().__init__(parent)
        self._icon_img: Image.Image | None = None
        self._spr_path: Path | None = None
        self._slots: list[dict[str, Any]] = []
        self._current_mdl_path: Path | None = current_mdl.path if current_mdl is not None else None
        self.setWindowTitle(f"SPARTA Редактор HUD-иконок и Killfeed (640hud*.spr + weapon_*.txt) — v{APP_VERSION}")
        self.resize(1040, 680)

        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner(
            "<b>🔫 Визуальный редактор HUD-иконок оружия и Killfeed (640hud*.spr + weapon_*.txt)</b><br>"
            "Соберите готовый HUD-пак прямо из 3D-модели <code>.mdl</code> (руки <code>v_*</code> вырезаются автоматически!) или из PNG — либо отредактируйте слот в существующем <code>640hud*.spr</code>!"
        ))

        cols = QHBoxLayout()
        # Left: Sheet Preview + Slot Grid
        left = QVBoxLayout()
        self.lblSheet = QLabel("Сгенерируйте иконку из 3D .mdl или загрузите PNG / 640hud*.spr")
        self.lblSheet.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblSheet.setMinimumSize(480, 260)
        self.lblSheet.setStyleSheet("background: #080A10; border: 1px solid #2D394D; border-radius: 6px;")
        left.addWidget(self.lblSheet, 2)

        self.tblSlots = QTableWidget(0, 6)
        self.tblSlots.setHorizontalHeaderLabels(["Слот", "Res", "Спрайт", "X", "Y", "W × H"])
        for c_idx in (0, 1, 3, 4, 5):
            self.tblSlots.horizontalHeader().setSectionResizeMode(c_idx, QHeaderView.ResizeMode.ResizeToContents)
        self.tblSlots.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tblSlots.verticalHeader().setVisible(False)
        self.tblSlots.currentCellChanged.connect(lambda r, _c, _pr, _pc: self._redraw_loaded_spr(r))
        left.addWidget(self.tblSlots, 1)
        cols.addLayout(left, 3)

        # Right: Builder & Slot Patcher
        right = QVBoxLayout()
        gb1 = QGroupBox("1. Источник иконки (3D .mdl → силуэт или PNG)")
        f1 = QFormLayout(gb1)
        self.edWeaponName = QLineEdit("ak47_custom")
        self.cbTint = QComboBox()
        for nm, rgb in (
            ("Классический янтарь CS 1.6", (255, 180, 32)),
            ("Золото SPARTA", (255, 215, 70)),
            ("Кибер-Циан", (0, 230, 255)),
            ("Красный / Алый", (255, 72, 62)),
            ("Чистый белый", (255, 255, 255)),
        ):
            self.cbTint.addItem(nm, rgb)
        f1.addRow("Имя оружия (weapon_*):", self.edWeaponName)
        f1.addRow("Цвет свечения HUD:", self.cbTint)
        self.cbTint.currentIndexChanged.connect(self._on_tint_changed)

        b_mdl = QPushButton("🎯 Срендерить силуэт из 3D-модели (.mdl)...")
        b_mdl.setProperty("accent", "sparta")
        b_mdl.clicked.connect(self._render_from_mdl)
        b_png = QPushButton("🖼 Загрузить готовую PNG-иконку...")
        b_png.clicked.connect(self._pick_icon_png)
        f1.addRow(b_mdl)
        f1.addRow(b_png)

        b_build = QPushButton("📦 Собрать новый пак 640hud_*.spr + weapon_*.txt...")
        b_build.setProperty("accent", "ok")
        b_build.setMinimumHeight(36)
        b_build.clicked.connect(self._build_new_pack)
        f1.addRow(b_build)
        right.addWidget(gb1)

        gb2 = QGroupBox("2. Редактирование существующего 640hud*.spr + weapon_*.txt")
        v2 = QVBoxLayout(gb2)
        b_open_spr = QPushButton("📂 Открыть 640hud*.spr + weapon_*.txt...")
        b_open_spr.clicked.connect(self._open_existing_hud)
        b_patch = QPushButton("✏️ Заменить выбранный слот текущей иконкой и сохранить .spr...")
        b_patch.clicked.connect(self._patch_selected_slot)
        v2.addWidget(b_open_spr)
        v2.addWidget(b_patch)
        right.addWidget(gb2)
        right.addStretch(1)
        cols.addLayout(right, 2)
        lay.addLayout(cols, 1)

        if self._current_mdl_path and self._current_mdl_path.is_file():
            self._generate_from_mdl_path(self._current_mdl_path)

    def _on_tint_changed(self) -> None:
        if self._current_mdl_path and self._current_mdl_path.is_file():
            self._generate_from_mdl_path(self._current_mdl_path)

    def _render_from_mdl(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите .mdl оружия (v_ / w_ / p_)", "", "GoldSrc MDL (*.mdl)")
        if f:
            self._current_mdl_path = Path(f)
            self._generate_from_mdl_path(self._current_mdl_path)

    def _generate_from_mdl_path(self, mdl_p: Path) -> None:
        tint = self.cbTint.currentData() or (255, 180, 32)
        self._icon_img = render_mdl_silhouette_for_hud(mdl_p, 170, 45, tint_rgb=tint, exclude_v_hands=True)
        stem = mdl_p.stem.lower()
        for pref in ("v_", "p_", "w_"):
            if stem.startswith(pref):
                stem = stem[2:]
        self.edWeaponName.setText(stem)
        self._preview_new_pack()

    def _pick_icon_png(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите PNG-иконку оружия", "", "Images (*.png *.bmp *.tga *.jpg)")
        if f:
            self._icon_img = Image.open(f).convert("RGBA")
            self._preview_new_pack()

    def _preview_new_pack(self) -> None:
        if self._icon_img is None:
            return
        import tempfile
        tint = self.cbTint.currentData() or (255, 180, 32)
        res = build_custom_hud_pack(self._icon_img, self.edWeaponName.text(), Path(tempfile.gettempdir()) / "sparta_hud_pv", hud_tint_rgb=tint)
        self._slots = res["slots"]
        self._fill_slots_table()
        ov = draw_hud_grid_overlay(res["preview_sheet"], self._slots, selected_idx=0, filter_sprite_stem=res["sprite_stem"])
        self.lblSheet.setPixmap(_pil_to_pix(ov, 460, 230))

    def _fill_slots_table(self) -> None:
        self.tblSlots.setRowCount(len(self._slots))
        for r, sl in enumerate(self._slots):
            self.tblSlots.setItem(r, 0, QTableWidgetItem(sl["name"]))
            self.tblSlots.setItem(r, 1, QTableWidgetItem(str(sl["res"])))
            self.tblSlots.setItem(r, 2, QTableWidgetItem(sl["sprite"]))
            self.tblSlots.setItem(r, 3, QTableWidgetItem(str(sl["x"])))
            self.tblSlots.setItem(r, 4, QTableWidgetItem(str(sl["y"])))
            self.tblSlots.setItem(r, 5, QTableWidgetItem(f"{sl['w']}×{sl['h']}"))

    def _build_new_pack(self) -> None:
        if self._icon_img is None:
            QMessageBox.information(self, "Нет иконки", "Сначала срендерите силуэт из .mdl или загрузите PNG.")
            return
        out_d = QFileDialog.getExistingDirectory(self, "Папка cstrike/ для сохранения sprites/640hud_*.spr + weapon_*.txt")
        if not out_d:
            return
        tint = self.cbTint.currentData() or (255, 180, 32)
        res = build_custom_hud_pack(self._icon_img, self.edWeaponName.text(), out_d, hud_tint_rgb=tint)
        QMessageBox.information(self, "HUD-пак создан!", f"Спрайт: {res['spr_path']}\nКонфиг: {res['txt_path']}")

    def _open_existing_hud(self) -> None:
        spr_f, _ = QFileDialog.getOpenFileName(self, "Выберите 640hud*.spr", "", "GoldSrc Sprite (*.spr)")
        if not spr_f:
            return
        self._spr_path = Path(spr_f)
        txt_f, _ = QFileDialog.getOpenFileName(self, "Выберите weapon_*.txt (или hud.txt)", str(self._spr_path.parent), "Text (*.txt)")
        if txt_f:
            self._slots = parse_weapon_hud_txt(txt_f)
            self._fill_slots_table()
        self._redraw_loaded_spr(0)

    def _redraw_loaded_spr(self, sel_row: int) -> None:
        if self._spr_path is None or not self._spr_path.is_file():
            return
        sp = parse_spr(self._spr_path)
        if not sp.frames:
            return
        base = sp.frame_to_rgba(0)
        ov = draw_hud_grid_overlay(base, self._slots, selected_idx=sel_row, filter_sprite_stem=self._spr_path.stem)
        self.lblSheet.setPixmap(_pil_to_pix(ov, 460, 230))

    def _patch_selected_slot(self) -> None:
        if self._spr_path is None or self._icon_img is None:
            QMessageBox.information(self, "Нужен спрайт и иконка", "Откройте 640hud*.spr и подготовьте иконку сверху.")
            return
        r = self.tblSlots.currentRow()
        if not (0 <= r < len(self._slots)):
            QMessageBox.information(self, "Выберите слот", "Выберите строку слота в таблице слева.")
            return
        sl = self._slots[r]
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить обновлённый .spr", str(self._spr_path.with_name(f"{self._spr_path.stem}_mod.spr")), "GoldSrc Sprite (*.spr)")
        if not out_p:
            return
        res = patch_hud_sprite_slot(self._spr_path, (sl["x"], sl["y"], sl["w"], sl["h"]), self._icon_img, out_p)
        QMessageBox.information(self, "Слот обновлён!", f"Сохранён: {res['out_spr_path']}")


# ===========================================================================
# 5. MotdBuilderDialog — Feature #8
# ===========================================================================

class MotdBuilderDialog(QDialog):
    """Visual CS 1.6 motd.txt Builder with Live Preview, 1536-byte SVC_MOTD Meter, HTML Minifier & Redirect."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"SPARTA Конструктор motd.txt CS 1.6 (Контроль 1536 байт) — v{APP_VERSION}")
        self.resize(1100, 700)

        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner(
            "<b>📄 Конструктор motd.txt с контролем жёсткого лимита CS 1.6 (1536 байт SVC_MOTD)</b><br>"
            "Готовые шаблоны под старый встроенный браузер CS 1.6 (без поломанного CSS), живое превью, сжатие HTML в 1 клик и генератор короткого веб-редиректа!"
        ))

        bar = QHBoxLayout()
        self.cbTpl = QComboBox()
        for k, v in MOTD_TEMPLATES.items():
            self.cbTpl.addItem(v["name_ru"], k)
        self.edSrvName = QLineEdit("SPARTA PUBLIC 18+")
        self.edSrvName.setCursorPosition(0)
        self.edSrvIp = QLineEdit("79.175.93.155:27015")
        self.edSrvIp.setCursorPosition(0)
        self.edContacts = QLineEdit("t.me/cs_sparta")
        self.edContacts.setCursorPosition(0)
        b_apply_tpl = QPushButton("✨ Подставить шаблон")
        b_apply_tpl.setProperty("accent", "sparta")
        b_apply_tpl.clicked.connect(self._apply_template)
        bar.addWidget(self.cbTpl)
        bar.addWidget(self.edSrvName)
        bar.addWidget(self.edSrvIp)
        bar.addWidget(self.edContacts)
        bar.addWidget(b_apply_tpl)
        lay.addLayout(bar)

        # 1536-byte meter
        m_row = QHBoxLayout()
        self.pbBytes = QProgressBar()
        self.pbBytes.setRange(0, CS16_MOTD_HARD_BYTE_LIMIT)
        self.lblBytes = QLabel("0 / 1536 байт")
        self.lblBytes.setStyleSheet("font-weight: 700;")
        b_min = QPushButton("⚡ Сжать HTML")
        b_min.clicked.connect(self._minify_html)
        b_red = QPushButton("🌐 Веб-редирект (<300 Б)")
        b_red.clicked.connect(self._make_redirect)
        m_row.addWidget(QLabel("Лимит CS 1.6 (SVC_MOTD):"))
        m_row.addWidget(self.pbBytes, 1)
        m_row.addWidget(self.lblBytes)
        m_row.addWidget(b_min)
        m_row.addWidget(b_red)
        lay.addLayout(m_row)

        cols = QHBoxLayout()
        self.txtHtml = QPlainTextEdit()
        self.txtHtml.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        self.txtHtml.textChanged.connect(self._on_html_changed)
        cols.addWidget(self.txtHtml, 1)

        pv_col = QVBoxLayout()
        pv_col.addWidget(QLabel("Живой предпросмотр окна MOTD в CS 1.6:"))
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        self.browser.setStyleSheet("background: #0C1018; color: #E8ECF2; border: 1px solid #2D394D; border-radius: 6px;")
        pv_col.addWidget(self.browser, 1)
        self.lblWarn = QLabel("")
        self.lblWarn.setWordWrap(True)
        self.lblWarn.setStyleSheet("color: #FF8C42;")
        pv_col.addWidget(self.lblWarn)
        cols.addLayout(pv_col, 1)
        lay.addLayout(cols, 1)

        foot = QHBoxLayout()
        b_open = QPushButton("📂 Открыть motd.txt...")
        b_open.clicked.connect(self._open_motd)
        b_save = QPushButton("💾 Сохранить motd.txt (UTF-8)...")
        b_save.setProperty("accent", "sparta")
        b_save.clicked.connect(self._save_motd)
        b_close = QPushButton("Закрыть")
        b_close.clicked.connect(self.accept)
        foot.addWidget(b_open)
        foot.addWidget(b_save)
        foot.addStretch(1)
        foot.addWidget(b_close)
        lay.addLayout(foot)

        self._apply_template()

    def _apply_template(self) -> None:
        k = str(self.cbTpl.currentData() or "welcome")
        html = render_motd_template(
            k,
            server_name=self.edSrvName.text(),
            server_ip=self.edSrvIp.text(),
            contacts=self.edContacts.text(),
            url="https://example.com/motd.html",
        )
        self.txtHtml.setPlainText(html)

    def _on_html_changed(self) -> None:
        html = self.txtHtml.toPlainText()
        m = measure_motd_bytes(html)
        ub = m["utf8_bytes"]
        self.pbBytes.setValue(min(CS16_MOTD_HARD_BYTE_LIMIT, ub))
        if m["fits_utf8"]:
            self.lblBytes.setText(f"✅ {ub} / 1536 байт ({m['usage_pct']}%)")
            self.lblBytes.setStyleSheet("color: #3BD484; font-weight: 700;")
        else:
            self.lblBytes.setText(f"❌ {ub} / 1536 байт (ПРЕВЫШЕН ЛИМИТ!)")
            self.lblBytes.setStyleSheet("color: #FF6B72; font-weight: 700;")
        self.lblWarn.setText("\n".join("⚠ " + w for w in m["warnings"]))
        self.browser.setHtml(html)

    def _minify_html(self) -> None:
        self.txtHtml.setPlainText(optimize_motd_html(self.txtHtml.toPlainText()))

    def _make_redirect(self) -> None:
        url, ok = QtWidgets.QInputDialog.getText(self, "URL веб-страницы MOTD", "Ссылка на вашу HTML-страницу:", text="https://example.com/motd.html")
        if ok and url.strip():
            self.txtHtml.setPlainText(build_motd_redirect_html(url.strip(), self.edSrvName.text()))

    def _open_motd(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Открыть motd.txt", "", "MOTD / HTML (*.txt *.html *.htm)")
        if f:
            raw = Path(f).read_bytes()
            try:
                txt = raw.decode("utf-8")
            except UnicodeDecodeError:
                txt = raw.decode("cp1251", errors="replace")
            self.txtHtml.setPlainText(txt)

    def _save_motd(self) -> None:
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить motd.txt", "motd.txt", "MOTD Text (*.txt);;HTML (*.html)")
        if not out_p:
            return
        html = self.txtHtml.toPlainText()
        Path(out_p).write_text(html, encoding="utf-8")
        m = measure_motd_bytes(html)
        QMessageBox.information(self, "motd.txt сохранён!", f"Файл: {out_p}\nРазмер: {m['utf8_bytes']} / 1536 байт")


# ===========================================================================
# 6. MdlGeometryDoctorDialog — Extra #5 (Floor Alignment & Fair-Reg Hitbox Doctor)
# ===========================================================================

class MdlGeometryDoctorDialog(QDialog):
    """GoldSrc MDL Geometry, Floor Alignment (Z=-36.5 / 0.0) & Fair-Reg Hitbox Auto-Fit Doctor."""

    mdlUpdated = Signal(str)

    def __init__(self, mdl: MdlModel | None = None, parent=None) -> None:
        super().__init__(parent)
        self._mdl_path: Path | None = mdl.path if mdl is not None else None
        self._diag: dict[str, Any] | None = None
        self.setWindowTitle(f"SPARTA Доктор геометрии, посадки на пол и хитбоксов .mdl — v{APP_VERSION}")
        self.resize(1260, 710)

        lay = QVBoxLayout(self)
        lay.addWidget(_step_banner(
            "<b>🩺 Доктор геометрии, посадки на пол и хитбоксов .mdl (исправление «проваливается в пол» и «не регает»)</b><br>"
            "Проверяет по эталону CS 1.6 уровень пола (<code>Z = -36.5</code> для игрока, <code>Z = 0.0</code> для <code>w_*</code>), рост и совпадение каждого хитбокса с реальными вершинами костей — и чинит бинарно в 1 клик!"
        ))

        top = QHBoxLayout()
        self.edMdl = QLineEdit(str(self._mdl_path) if self._mdl_path else "")
        self.edMdl.setReadOnly(True)
        b_pick = QPushButton("📂 Выбрать модель (.mdl)...")
        b_pick.clicked.connect(self._pick_mdl)
        b_scan = QPushButton("🔍 Провести диагностику")
        b_scan.setProperty("accent", "sparta")
        b_scan.clicked.connect(self._run_diagnose)
        top.addWidget(self.edMdl, 1)
        top.addWidget(b_pick)
        top.addWidget(b_scan)
        lay.addLayout(top)

        self.lblSummary = QLabel("Выберите .mdl для проверки посадки на пол и точности хитбоксов.")
        self.lblSummary.setWordWrap(True)
        self.lblSummary.setStyleSheet("font-size: 13px; font-weight: 700; color: #F0BA49;")
        lay.addWidget(self.lblSummary)

        cols = QHBoxLayout()
        # Left: 3D preview with hitboxes Before -> After
        pv_col = QVBoxLayout()
        pv_row = QHBoxLayout()
        self.lblPrevBefore = QLabel("До лечения\n(3D + Хитбоксы)")
        self.lblPrevBefore.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblPrevBefore.setMinimumSize(250, 290)
        self.lblPrevBefore.setStyleSheet("background: #0D1118; border: 1px solid #2D394D; border-radius: 6px;")
        self.lblPrevAfter = QLabel("После лечения\n(3D + Хитбоксы)")
        self.lblPrevAfter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblPrevAfter.setMinimumSize(250, 290)
        self.lblPrevAfter.setStyleSheet("background: #0D1118; border: 1px solid #2D394D; border-radius: 6px;")
        pv_row.addWidget(self.lblPrevBefore, 1)
        pv_row.addWidget(self.lblPrevAfter, 1)
        pv_col.addLayout(pv_row, 1)

        # Controls under preview
        act_box = QGroupBox("1-клик бинарное лечение (без декомпиляции и studiomdl)")
        af = QFormLayout(act_box)
        r_fl = QHBoxLayout()
        self.spShiftZ = QDoubleSpinBox()
        self.spShiftZ.setRange(-256.0, 256.0)
        self.spShiftZ.setDecimals(2)
        self.spShiftZ.setSuffix(" u")
        b_floor = QPushButton("📐 Поставить на пол и сохранить .mdl...")
        b_floor.setProperty("accent", "sparta")
        b_floor.clicked.connect(self._run_fix_floor)
        r_fl.addWidget(QLabel("Сдвиг Z:"))
        r_fl.addWidget(self.spShiftZ)
        r_fl.addWidget(b_floor, 1)
        af.addRow("Посадка:", r_fl)

        r_hb = QHBoxLayout()
        self.spPad = QDoubleSpinBox()
        self.spPad.setRange(0.0, 5.0)
        self.spPad.setDecimals(2)
        self.spPad.setValue(0.65)
        self.spPad.setSuffix(" u")
        self.chkOnlyBad = QCheckBox("Только битые")
        b_hb = QPushButton("🎯 Подогнать хитбоксы и сохранить .mdl...")
        b_hb.setProperty("accent", "ok")
        b_hb.clicked.connect(self._run_refit_hitboxes)
        r_hb.addWidget(QLabel("Запас:"))
        r_hb.addWidget(self.spPad)
        r_hb.addWidget(self.chkOnlyBad)
        r_hb.addWidget(b_hb, 1)
        af.addRow("Хитбоксы:", r_hb)
        pv_col.addWidget(act_box)
        cols.addLayout(pv_col, 5)

        # Right: Hitbox table
        self.tblHb = QTableWidget(0, 5)
        self.tblHb.setMinimumWidth(460)
        self.tblHb.setHorizontalHeaderLabels(["#", "Кость", "Сдвиг", "Объём", "Диагноз"])
        for c_i in range(4):
            self.tblHb.horizontalHeader().setSectionResizeMode(c_i, QHeaderView.ResizeMode.ResizeToContents)
        self.tblHb.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.tblHb.verticalHeader().setVisible(False)
        self.tblHb.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        cols.addWidget(self.tblHb, 4)
        lay.addLayout(cols, 1)

        if self._mdl_path and self._mdl_path.is_file():
            self._run_diagnose()

    def _pick_mdl(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите модель .mdl", "", "GoldSrc MDL (*.mdl)")
        if f:
            self._mdl_path = Path(f)
            self.edMdl.setText(f)
            self._run_diagnose()

    def _apply_diagnosis(self, rep: dict[str, Any]) -> None:
        self._diag = rep
        self.spShiftZ.setValue(float(rep["recommended_shift_z"]))
        iss_txt = " · ".join(i["message"] for i in rep["issues"]) or "✅ Геометрия и хитбоксы в норме!"
        self.lblSummary.setText(
            f"Оценка: {rep['health_score']}/100  |  {rep['role_desc']}  |  Пол Z={rep['floor_z']} · Рост={rep['height']}u  |  {iss_txt}"
        )
        self.lblSummary.setStyleSheet(
            f"font-size: 12px; font-weight: 700; color: {'#3BD484' if rep['health_score'] >= 90 else ('#F0BA49' if rep['health_score'] >= 65 else '#FF6B72')};"
        )
        if rep.get("preview_image") is not None:
            self.lblPrevBefore.setPixmap(_pil_to_pix(rep["preview_image"], 290, 310))

        hbs = rep["hitboxes"]
        self.tblHb.setRowCount(len(hbs))
        for r, h in enumerate(hbs):
            self.tblHb.setItem(r, 0, QTableWidgetItem(str(h["index"])))
            self.tblHb.setItem(r, 1, QTableWidgetItem(h["bone_name"]))
            self.tblHb.setItem(r, 2, QTableWidgetItem(f"{h['center_shift']:.1f}u"))
            self.tblHb.setItem(r, 3, QTableWidgetItem(f"{h['vol_ratio']:.2f}×"))
            it = QTableWidgetItem(("✅ " if h["status"] == "ok" else ("⚠ " if h["status"] == "warn" else "❌ ")) + h["note"])
            it.setForeground(QColor("#3BD484" if h["status"] == "ok" else ("#F0BA49" if h["status"] == "warn" else "#FF6B72")))
            self.tblHb.setItem(r, 4, it)

    def _run_diagnose(self) -> None:
        if not self._mdl_path or not self._mdl_path.is_file():
            return
        rep = diagnose_mdl_geometry_and_hitboxes(self._mdl_path, render_preview=True)
        self._apply_diagnosis(rep)

    def _run_fix_floor(self) -> None:
        if not self._mdl_path:
            return
        default_out = str(self._mdl_path.with_name(f"{self._mdl_path.stem}_floor.mdl"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить модель с исправленной посадкой (.mdl)", default_out, "GoldSrc MDL (*.mdl)")
        if not out_p:
            return
        res = fix_mdl_floor_and_bounds_binary(self._mdl_path, out_p, shift_z=self.spShiftZ.value())
        if res.get("after_preview") is not None:
            self.lblPrevAfter.setPixmap(_pil_to_pix(res["after_preview"], 290, 310))
        self.mdlUpdated.emit(res["out_mdl_path"])
        QMessageBox.information(
            self, "Посадка на пол исправлена!",
            f"Сохранено: {res['out_mdl_path']}\nПол Z: {res['before_floor_z']} → {res['after_floor_z']} (сдвиг {res['applied_shift_z']:+.2f}u)",
        )

    def _run_refit_hitboxes(self) -> None:
        if not self._mdl_path:
            return
        default_out = str(self._mdl_path.with_name(f"{self._mdl_path.stem}_hitboxes.mdl"))
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить модель с честными хитбоксами (.mdl)", default_out, "GoldSrc MDL (*.mdl)")
        if not out_p:
            return
        res = refit_mdl_hitboxes_to_mesh_binary(
            self._mdl_path, out_p,
            padding_units=self.spPad.value(),
            only_problematic=self.chkOnlyBad.isChecked(),
        )
        if res.get("after_preview") is not None:
            self.lblPrevAfter.setPixmap(_pil_to_pix(res["after_preview"], 290, 310))
        self.mdlUpdated.emit(res["out_mdl_path"])
        QMessageBox.information(
            self, "Хитбоксы подогнаны по телу!",
            f"Сохранено: {res['out_mdl_path']}\nОбновлено хитбоксов: {res['hitboxes_patched']}\nПроблемных: {res['before_bad']} → {res['after_bad']}",
        )
