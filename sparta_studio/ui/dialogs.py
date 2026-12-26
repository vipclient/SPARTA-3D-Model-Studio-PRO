"""Dedicated Pro Dialogs: Server Optimizer, Batch Queue, Collection Library, Render Studio, v_/p_/w_ Wizard, Hands Wizard."""

from __future__ import annotations

import json
import re
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any

from sparta_studio.qt_compat import QtCore, QtGui, QtWidgets, qt_event_pos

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
QInputDialog = QtWidgets.QInputDialog
QLabel = QtWidgets.QLabel
QLineEdit = QtWidgets.QLineEdit
QListWidget = QtWidgets.QListWidget
QListWidgetItem = QtWidgets.QListWidgetItem
QMessageBox = QtWidgets.QMessageBox
QPlainTextEdit = QtWidgets.QPlainTextEdit
QProgressBar = QtWidgets.QProgressBar
QProgressDialog = QtWidgets.QProgressDialog
QPushButton = QtWidgets.QPushButton
QSlider = QtWidgets.QSlider
QSpinBox = QtWidgets.QSpinBox
QTableWidget = QtWidgets.QTableWidget
QTableWidgetItem = QtWidgets.QTableWidgetItem
QTabWidget = QtWidgets.QTabWidget
QVBoxLayout = QtWidgets.QVBoxLayout
QWidget = QtWidgets.QWidget

from sparta_studio.app_info import COMPATIBILITY_PROFILES, STUDIO_NF_MASKED, app_root_dir, backups_dir, discover_tools, sessions_dir
from sparta_studio.core.cs16_wizards import generate_v_p_w_suite, replace_weapon_hands
from sparta_studio.core.library_render import (
    LIBRARY_CATEGORIES,
    ModelLibraryIndex,
    batch_render_submodels_and_skins,
    capture_turntable_gif,
    compose_studio_render,
    save_studio_render,
)
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl, patch_mdl_binary
from sparta_studio.core.spr_v2 import (
    SPR_FORMATS,
    SPR_TYPES,
    SprFile,
    build_spr_from_images,
    generate_weapon_hud_spr_and_txt,
    load_images_for_sprite,
    parse_spr,
)
from sparta_studio.core.texture_uv import apply_uv_transform_to_mdl, render_uv_wireframe_png
from sparta_studio.core.v13_tools import (
    COMMON_CS16_EVENTS,
    find_cs16_sound_file,
    map_event_to_standard_cs16_sound,
    play_wav_async,
    replace_sequence_events_in_mdl,
)
from sparta_studio.core.v14_tools import (
    PORT_ROLES,
    align_player_skin_to_fair_hitboxes,
    analyze_player_hitbox_fairplay,
    autofit_hitboxes_to_geometry,
    bake_pbr_to_goldsrc_diffuse,
    diagnose_mdl_doctor,
    inspect_modern_3d_file,
    port_modern_3d_to_cs16_mdl,
    repair_mdl_doctor,
)
from sparta_studio.core.v15_tools import (
    INSPECT_PRESETS,
    SKIN_FINISH_PRESETS,
    apply_weapon_skin_to_mdl,
    build_multiskin_pack_in_mdl,
    compare_mdl_deep,
    format_mdl_diff_markdown,
    generate_inspect_animation_for_mdl,
    generate_weapon_skin_texture,
    is_hand_texture_name,
    manage_mdl_sequence_action,
    transfer_sequence_between_mdls,
)
from sparta_studio.core.v16_tools import (
    AMXX_ACCESS_FLAGS,
    AMXX_PLUGIN_TEMPLATES,
    CHROME_PRESETS,
    CS16_WEAPONS,
    apply_material_fx_to_mdl,
    clean_masked_png_to_goldsrc,
    compile_amxx_sma,
    find_local_amxxpc,
    generate_amxx_reapi_sma,
    generate_chrome_sphere_map,
    guess_weapon_const_from_filename,
)
from sparta_studio.core.v17_pack_editor import (
    CS16_SAFE_TEXTURE_LIMIT,
    build_pack_edit_mdl,
    extract_submodel_binary,
    inspect_mdl_pack,
    list_donor_skin_choices,
)
from sparta_studio.core.v19_sprite_studio import (
    MAP_CARD_STYLES,
    SPRITESHEET_PRESETS,
    SPRITE_ANIM_EFFECTS,
    SPRITE_BG_MODES,
    SPRITE_ORIGIN_PRESETS,
    SPRITE_RECOLOR_PRESETS,
    SPRITE_USECASE_PRESETS,
    autocrop_sprite_frames,
    build_spr_studio_file,
    clean_map_label_from_filename,
    compose_sprite_preview_on_bg,
    create_text_sprite_frame,
    export_sprite_frames_gif,
    format_sprite_server_manifest,
    generate_animated_sprite_frames,
    recolor_sprite_frame,
    remove_sprite_background,
    simulate_goldsrc_spr_frame,
    slice_spritesheet_to_frames,
    style_map_preview_card,
)
from sparta_studio.core.v30_creative_tools import (
    RANK_PACK_TEMPLATES,
    eraser_stroke_at,
    extract_video_frames_for_sprite,
    generate_rank_pack_frames,
    magic_wand_erase_at,
    rotate_or_flip_frame,
)
from sparta_studio.core.wad3 import (
    Wad3Entry,
    apply_wad_entry_to_mdl,
    build_wad3,
    embed_t_mdl_into_main,
    extract_wad3_textures,
    image_to_wad3_entry,
    inspect_t_mdl_status,
    parse_wad3,
    quantize_goldsrc_detailed,
    save_goldsrc_8bit_bmp,
    split_mdl_to_t_mdl,
)
from sparta_studio.core.server_batch import (
    analyze_server_models_folder,
    analyze_server_precache_512,
    export_server_directory_structure,
    run_batch_queue,
)
from sparta_studio.core.team_recolor import TEAM_PRESETS
from sparta_studio.ui.worker import StudioWorker


def _run_dialog_async(dlg: QDialog, title: str, fn, on_ok, err_title: str, *args, **kwargs) -> None:
    """
    v1.6.0 Feature 1: Run any heavy compile/decompile/port operation in a background StudioWorker thread
    so the Qt dialog NEVER freezes ('Не отвечает') on large 10k-54k CS 1.6 models!
    """
    if getattr(dlg, "_async_busy", False):
        return
    dlg._async_busy = True
    prog = QProgressDialog(title, None, 0, 0, dlg)
    prog.setWindowTitle("SPARTA 3D Model Studio PRO")
    prog.setWindowModality(Qt.WindowModality.WindowModal)
    prog.setCancelButton(None)
    prog.setMinimumDuration(0)
    prog.show()
    dlg._async_prog = prog

    worker = StudioWorker(fn, *args, **kwargs)

    def _cleanup() -> None:
        dlg._async_busy = False
        p = getattr(dlg, "_async_prog", None)
        if p is not None:
            p.close()
            dlg._async_prog = None

    def _ok(res: Any) -> None:
        _cleanup()
        try:
            on_ok(res)
        except Exception as exc:
            QMessageBox.critical(dlg, err_title, str(exc))

    def _fail(err: str) -> None:
        _cleanup()
        QMessageBox.critical(dlg, err_title, err[:1600])

    worker.finishedOk.connect(_ok)
    worker.failed.connect(_fail)
    dlg._async_worker = worker
    worker.start()


# ---------------------------------------------------------------------------
# Section 19: CS 1.6 Server Collection Optimizer Dialog
# ---------------------------------------------------------------------------

class ServerOptimizerDialog(QDialog):
    openModelRequested = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Оптимизация сервера CS 1.6 — Анализ папки models/")
        self.resize(1020, 680)
        self._report: dict[str, Any] | None = None
        self._worker: StudioWorker | None = None

        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        self.edFolder = QLineEdit()
        self.edFolder.setPlaceholderText("Выберите папку cstrike/models сервера CS 1.6...")
        cs_m = discover_tools().get("cs16_models")
        if cs_m:
            self.edFolder.setText(cs_m)
        btnBrowse = QPushButton("Обзор...")
        btnBrowse.clicked.connect(self._browse)
        self.cbProfile = QComboBox()
        for k, v in COMPATIBILITY_PROFILES.items():
            self.cbProfile.addItem(v["name_ru"], k)
        self.btnScan = QPushButton("Анализировать коллекцию")
        self.btnScan.setProperty("accent", "sparta")
        self.btnScan.clicked.connect(self._scan)
        self.btnPrecache = QPushButton("Лимит 512 Precache")
        self.btnPrecache.setProperty("accent", "ok")
        self.btnPrecache.setToolTip("Посчитать слоты precache (.mdl + .spr + .wav) и найти группы скинов для слияния")
        self.btnPrecache.clicked.connect(self._analyze_precache_512)
        top.addWidget(self.edFolder, 1)
        top.addWidget(btnBrowse)
        top.addWidget(self.cbProfile)
        top.addWidget(self.btnScan)
        top.addWidget(self.btnPrecache)
        lay.addLayout(top)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        lay.addWidget(self.progress)

        self.lblSummary = QLabel("Выберите папку models/ и нажмите «Анализировать коллекцию».")
        self.lblSummary.setWordWrap(True)
        lay.addWidget(self.lblSummary)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["Файл", "Тип", "Размер (КБ)", "Tris", "Макс. верш.", "Текстур", "Статус", "Путь"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.cellDoubleClicked.connect(self._on_dbl)
        lay.addWidget(self.table, 1)

        self.txtPlan = QPlainTextEdit()
        self.txtPlan.setReadOnly(True)
        self.txtPlan.setMaximumHeight(130)
        lay.addWidget(self.txtPlan)

        bot = QHBoxLayout()
        self.btnOptHighPoly = QPushButton("Пакетно оптимизировать тяжёлые модели (с бэкапом)")
        self.btnOptHighPoly.setProperty("accent", "ok")
        self.btnOptHighPoly.setEnabled(False)
        self.btnOptHighPoly.clicked.connect(self._batch_opt)
        self.btnExportSrv = QPushButton("Экспорт структуры FastDL + AMXX")
        self.btnExportSrv.setEnabled(False)
        self.btnExportSrv.clicked.connect(self._export_srv)
        btnClose = QPushButton("Закрыть")
        btnClose.clicked.connect(self.accept)
        bot.addWidget(self.btnOptHighPoly)
        bot.addWidget(self.btnExportSrv)
        bot.addStretch(1)
        bot.addWidget(btnClose)
        lay.addLayout(bot)

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите папку models/", self.edFolder.text())
        if d:
            self.edFolder.setText(d)

    def _scan(self) -> None:
        folder = self.edFolder.text().strip()
        if not folder or not Path(folder).is_dir():
            QMessageBox.warning(self, "Ошибка", "Укажите существующую папку models/.")
            return
        self.btnScan.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self._worker = StudioWorker(
            analyze_server_models_folder,
            folder,
            self.cbProfile.currentData(),
            pass_controls=True,
        )
        self._worker.progress.connect(self._on_prog)
        self._worker.finishedOk.connect(self._on_done)
        self._worker.failed.connect(self._on_err)
        self._worker.start()

    def _on_prog(self, cur: int, tot: int, name: str) -> None:
        self.progress.setMaximum(max(1, tot))
        self.progress.setValue(cur)
        self.lblSummary.setText(f"Сканирование {cur}/{tot}: {name}")

    def _on_done(self, rep: dict[str, Any]) -> None:
        self._report = rep
        self.btnScan.setEnabled(True)
        self.progress.setVisible(False)
        self.btnOptHighPoly.setEnabled(bool(rep["high_poly"]))
        self.btnExportSrv.setEnabled(bool(rep["items"]))

        self.lblSummary.setText(
            f"Найдено моделей: {rep['total_files']} | Объём FastDL: {rep['total_download_mb']} МБ | "
            f"Память текстур: {rep['total_tex_mem_mb']} МБ | Высокополиг. (≥2500 tris): {len(rep['high_poly'])} | "
            f"Дубликатов моделей: {len(rep['duplicate_models'])} | Повреждённых: {len(rep['corrupt'])}"
        )

        items = rep["items"]
        self.table.setRowCount(len(items))
        for r, it in enumerate(items):
            vals = [
                it.get("name", ""),
                it.get("role", it.get("kind", "")),
                f"{it.get('size', 0) / 1024:.1f}",
                str(it.get("triangles", 0)),
                str(it.get("max_sub_verts", 0)),
                str(it.get("textures", 0)),
                "OK" if it.get("valid") else f"ERR ({it.get('errors', 1)})",
                it.get("path", ""),
            ]
            for c, v in enumerate(vals):
                self.table.setItem(r, c, QTableWidgetItem(v))

        plan_txt = "ПЛАН ОПТИМИЗАЦИИ:\n" + ("\n".join(f"• {p}" for p in rep["plan"]) if rep["plan"] else "• Критических проблем не обнаружено.")
        plan_txt += f"\n\nПримечание: {rep['honest_note']}"
        self.txtPlan.setPlainText(plan_txt)

    def _on_err(self, msg: str) -> None:
        self.btnScan.setEnabled(True)
        self.progress.setVisible(False)
        QMessageBox.critical(self, "Ошибка анализа", msg[:1000])

    def _analyze_precache_512(self) -> None:
        folder = self.edFolder.text().strip()
        if not folder or not Path(folder).is_dir():
            QMessageBox.warning(self, "Лимит 512 Precache", "Укажите существующую папку cstrike/ или cstrike/models/.")
            return
        try:
            rep = analyze_server_precache_512(folder)
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка анализа Precache", str(exc))
            return
        lines = [
            f"=== АНАЛИЗ ЛИМИТА 512 PRECACHE CS 1.6 ({rep['risk']}) ===",
            f"Статус: {rep['risk_ru']}",
            f"Модели (.mdl): {rep['main_mdl_count']} основных ({rep['models_mb']} МБ) + {rep['aux_t_mdl_count']} *T.mdl + {rep['aux_seq_mdl_count']} IDSQ",
            f"Спрайты (.spr): {rep['spr_count']} ({rep['sprites_mb']} МБ) | Звуки (.wav): {rep['wav_count']}/{rep['max_sound_slots']} ({rep['sounds_mb']} МБ)",
            f"Оценка слотов MAX_MODELS (модели + спрайты): ~{rep['estimated_model_slots']} / {rep['max_model_slots']}",
            f"Потенциал экономии через «Слияние»: -{rep['total_savable_slots']} слотов precache!",
            "",
            "РЕКОМЕНДУЕМЫЕ ГРУППЫ ДЛЯ СЛИЯНИЯ В 1 .MDL (Bodygroups / SkinFamilies):",
        ]
        if rep["merge_recommendations"]:
            for g in rep["merge_recommendations"][:12]:
                lines.append(
                    f"• {g['group']}: {g['count']} файлов ({g['total_mb']} МБ) → слить в {g['target_packs']} пак(ов) — экономия -{g['saved_slots']} слотов"
                )
        else:
            lines.append("• Явных дублирующихся групп оружия/игроков не найдено.")
        txt = "\n".join(lines)
        self.lblSummary.setText(
            f"[Precache 512] {rep['risk_ru']} | Модели+Спрайты: ~{rep['estimated_model_slots']}/512 | "
            f"Звуки: {rep['wav_count']}/512 | Можно сэкономить слиянием: -{rep['total_savable_slots']} слотов"
        )
        self.txtPlan.setPlainText(txt)

    def _on_dbl(self, row: int, _col: int) -> None:
        it = self.table.item(row, 7)
        if it and Path(it.text()).is_file():
            self.openModelRequested.emit(it.text())

    def _batch_opt(self) -> None:
        if not self._report or not self._report["high_poly"]:
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Папка для сохранения оптимизированных моделей (исходники не трогаются)")
        if not out_dir:
            return
        files = [it["path"] for it in self._report["high_poly"]]
        self.progress.setVisible(True)
        self.btnOptHighPoly.setEnabled(False)
        self._worker = StudioWorker(
            run_batch_queue,
            files, "optimize_poly", {"mode": "balanced", "target_reduction": 0.38, "protect_hands": True},
            out_dir, sessions_dir() / "srv_opt_work",
            pass_controls=False,
        )
        self._worker.finishedOk.connect(lambda res: self._on_opt_done(res, out_dir))
        self._worker.failed.connect(self._on_err)
        self._worker.start()

    def _on_opt_done(self, res: dict[str, Any], out_dir: str) -> None:
        self.progress.setVisible(False)
        self.btnOptHighPoly.setEnabled(True)
        saved_kb = res["saved_bytes"] / 1024.0
        QMessageBox.information(
            self,
            "Оптимизация завершена",
            f"Успешно: {res['succeeded']}/{res['total']} (ошибок: {res['failed']})\n"
            f"Время: {res['elapsed_sec']} с | Экономия размера: {saved_kb:.1f} КБ\nПапка: {out_dir}",
        )

    def _export_srv(self) -> None:
        if not self._report:
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Выберите папку для экспорта структуры сервера + FastDL")
        if not out_dir:
            return
        paths = [it["path"] for it in self._report["items"] if it.get("valid") and it.get("kind") == "goldsrc_mdl"][:100]
        res = export_server_directory_structure(paths, out_dir)
        QMessageBox.information(self, "Готово", f"Экспортировано {res['files_count']} файлов в:\n{res['out_root']}")


# ---------------------------------------------------------------------------
# Section 20: Multi-Threaded Batch Queue Processor Dialog (100+ models)
# ---------------------------------------------------------------------------

class BatchProcessorDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Пакетная обработка моделей (Очередь 100+ моделей)")
        self.resize(940, 640)
        self._files: list[str] = []
        self._worker: StudioWorker | None = None
        self._cancel_ev = threading.Event()

        lay = QVBoxLayout(self)

        row1 = QHBoxLayout()
        btnAddFiles = QPushButton("+ Добавить .mdl файлы")
        btnAddFiles.clicked.connect(self._add_files)
        btnAddDir = QPushButton("+ Добавить папку")
        btnAddDir.clicked.connect(self._add_dir)
        btnClear = QPushButton("Очистить")
        btnClear.clicked.connect(self._clear)
        btnSaveScen = QPushButton("Сохранить сценарий")
        btnSaveScen.clicked.connect(self._save_scenario)
        btnLoadScen = QPushButton("Загрузить сценарий")
        btnLoadScen.clicked.connect(self._load_scenario)
        row1.addWidget(btnAddFiles); row1.addWidget(btnAddDir); row1.addWidget(btnClear)
        row1.addStretch(1); row1.addWidget(btnSaveScen); row1.addWidget(btnLoadScen)
        lay.addLayout(row1)

        self.listFiles = QListWidget()
        self.listFiles.setMaximumHeight(165)
        lay.addWidget(self.listFiles)

        form = QFormLayout()
        self.cbOp = QComboBox()
        for code, lbl in [
            ("validate", "Проверка валидатором CS 1.6 (Validate)"),
            ("optimize_poly", "Оптимизация Poly (QEM Balanced)"),
            ("optimize_textures", "Оптимизация и дедупликация текстур"),
            ("create_t_ct_dual", "Пакетное создание T (Красный) + CT (Синий) — 2 файла"),
            ("create_t_ct_single", "Пакетное создание T + CT в 1 MDL (SkinFamilies)"),
            ("recolor", "Перекрасить коллекцию (выбранный пресет)"),
            ("brand_sparta", "Брендировать надписью CS-SPARTA.COM"),
            ("replace_hands", "Массовая замена рук/перчаток (выбрать донор)"),
            ("convert_obj", "Конвертация в OBJ"),
            ("convert_glb", "Конвертация в GLB (glTF 2.0)"),
            ("decompile", "Массовая декомпиляция (QC + SMD + BMP)"),
            ("rename_prefix", "Переименование с префиксом"),
        ]:
            self.cbOp.addItem(lbl, code)
        form.addRow("Операция:", self.cbOp)

        self.cbPreset = QComboBox()
        for pk, pv in TEAM_PRESETS.items():
            self.cbPreset.addItem(pv["name"], pk)
        form.addRow("Пресет цвета (для покраски):", self.cbPreset)

        h_donor = QHBoxLayout()
        self.edDonor = QLineEdit()
        self.edDonor.setPlaceholderText("Донорская модель рук/перчаток (для замены рук) или текст/префикс...")
        btnDonor = QPushButton("...")
        btnDonor.clicked.connect(self._pick_donor)
        h_donor.addWidget(self.edDonor, 1); h_donor.addWidget(btnDonor)
        form.addRow("Донор / Параметр:", h_donor)

        h_out = QHBoxLayout()
        self.edOut = QLineEdit(str(sessions_dir() / "batch_output"))
        btnOut = QPushButton("Папка...")
        btnOut.clicked.connect(self._pick_out)
        h_out.addWidget(self.edOut, 1); h_out.addWidget(btnOut)
        form.addRow("Папка результата:", h_out)

        self.spThreads = QSpinBox()
        self.spThreads.setRange(1, 12)
        self.spThreads.setValue(4)
        form.addRow("Потоков:", self.spThreads)
        lay.addLayout(form)

        self.progress = QProgressBar()
        lay.addWidget(self.progress)

        self.logBox = QPlainTextEdit()
        self.logBox.setReadOnly(True)
        lay.addWidget(self.logBox, 1)

        bot = QHBoxLayout()
        self.btnStart = QPushButton("Запустить очередь")
        self.btnStart.setProperty("accent", "sparta")
        self.btnStart.clicked.connect(self._run)
        self.btnCancel = QPushButton("Отменить")
        self.btnCancel.setEnabled(False)
        self.btnCancel.clicked.connect(self._cancel)
        btnClose = QPushButton("Закрыть")
        btnClose.clicked.connect(self.accept)
        bot.addWidget(self.btnStart); bot.addWidget(self.btnCancel); bot.addStretch(1); bot.addWidget(btnClose)
        lay.addLayout(bot)

    def _add_files(self) -> None:
        fs, _ = QFileDialog.getOpenFileNames(self, "Выберите .mdl модели", "", "CS 1.6 MDL (*.mdl);;All (*.*)")
        for f in fs:
            if f not in self._files:
                self._files.append(f)
                self.listFiles.addItem(f)

    def _add_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите папку с .mdl моделями")
        if not d:
            return
        for p in sorted(Path(d).rglob("*.mdl")):
            s = str(p)
            if s not in self._files and not p.name.lower().endswith("t.mdl"):
                self._files.append(s)
                self.listFiles.addItem(s)

    def _clear(self) -> None:
        self._files.clear()
        self.listFiles.clear()

    def _pick_donor(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите донорскую модель рук", "", "CS 1.6 MDL (*.mdl)")
        if f:
            self.edDonor.setText(f)

    def _pick_out(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Папка вывода", self.edOut.text())
        if d:
            self.edOut.setText(d)

    def _save_scenario(self) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить сценарий", "batch_scenario.json", "JSON (*.json)")
        if not p:
            return
        data = {
            "operation": self.cbOp.currentData(),
            "preset": self.cbPreset.currentData(),
            "donor_or_param": self.edDonor.text(),
            "out_dir": self.edOut.text(),
            "threads": self.spThreads.value(),
        }
        Path(p).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _load_scenario(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Загрузить сценарий", "", "JSON (*.json)")
        if not p:
            return
        data = json.loads(Path(p).read_text(encoding="utf-8"))
        idx = self.cbOp.findData(data.get("operation"))
        if idx >= 0: self.cbOp.setCurrentIndex(idx)
        idx2 = self.cbPreset.findData(data.get("preset"))
        if idx2 >= 0: self.cbPreset.setCurrentIndex(idx2)
        self.edDonor.setText(data.get("donor_or_param", ""))
        if data.get("out_dir"): self.edOut.setText(data["out_dir"])
        self.spThreads.setValue(int(data.get("threads", 4)))

    def _run(self) -> None:
        if not self._files:
            QMessageBox.warning(self, "Очередь пуста", "Добавьте хотя бы одну модель.")
            return
        self._cancel_ev.clear()
        self.btnStart.setEnabled(False)
        self.btnCancel.setEnabled(True)
        self.logBox.clear()
        self.progress.setMaximum(len(self._files))
        self.progress.setValue(0)

        op = self.cbOp.currentData()
        params = {
            "preset": self.cbPreset.currentData(),
            "donor_hands_mdl": self.edDonor.text().strip(),
            "text": self.edDonor.text().strip() or "CS-SPARTA.COM",
            "prefix": self.edDonor.text().strip() or "sparta_",
            "mode": "balanced",
            "target_reduction": 0.35,
        }

        def _job():
            return run_batch_queue(
                self._files, op, params, self.edOut.text(),
                sessions_dir() / "batch_tmp",
                max_workers=self.spThreads.value(),
                progress_cb=lambda c, t, nm, inf: self._worker.progress.emit(c, t, f"{nm}: {inf}"),
                cancel_event=self._cancel_ev,
            )

        self._worker = StudioWorker(_job)
        self._worker.progress.connect(self._on_prog)
        self._worker.finishedOk.connect(self._on_done)
        self._worker.failed.connect(self._on_err)
        self._worker.start()

    def _cancel(self) -> None:
        self._cancel_ev.set()
        self.logBox.appendPlainText("Запрошена отмена очереди...")

    def _on_prog(self, cur: int, tot: int, info: str) -> None:
        self.progress.setMaximum(max(1, tot))
        self.progress.setValue(cur)
        self.logBox.appendPlainText(f"[{cur}/{tot}] {info}")

    def _on_done(self, res: dict[str, Any]) -> None:
        self.btnStart.setEnabled(True)
        self.btnCancel.setEnabled(False)
        self.logBox.appendPlainText(
            f"\n=== ГОТОВО === Обработано: {res['processed']}/{res['total']} | "
            f"Успешно: {res['succeeded']} | Ошибок: {res['failed']} | Время: {res['elapsed_sec']} с"
        )

    def _on_err(self, msg: str) -> None:
        self.btnStart.setEnabled(True)
        self.btnCancel.setEnabled(False)
        QMessageBox.critical(self, "Ошибка пакетной обработки", msg[:1000])


# ---------------------------------------------------------------------------
# Section 21: Collection Library Manager Dialog
# ---------------------------------------------------------------------------

class LibraryDialog(QDialog):
    openModelRequested = Signal(str)

    def __init__(self, library: ModelLibraryIndex, parent=None) -> None:
        super().__init__(parent)
        self.lib = library
        self.setWindowTitle("Менеджер коллекций моделей SPARTA")
        self.resize(960, 620)
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        self.edSearch = QLineEdit()
        self.edSearch.setPlaceholderText("Поиск по имени, тегу, категории...")
        self.edSearch.textChanged.connect(self._refresh)
        self.cbCat = QComboBox()
        self.cbCat.addItem("Все")
        for c in LIBRARY_CATEGORIES:
            self.cbCat.addItem(c)
        self.cbCat.currentTextChanged.connect(self._refresh)
        self.chkFav = QCheckBox("★ Избранное")
        self.chkFav.toggled.connect(self._refresh)
        self.cbSort = QComboBox()
        self.cbSort.addItem("По имени", "name")
        self.cbSort.addItem("По размеру", "size")
        self.cbSort.addItem("По полигонам", "triangles")
        self.cbSort.currentIndexChanged.connect(self._refresh)
        btnScan = QPushButton("+ Сканировать папку")
        btnScan.setProperty("accent", "sparta")
        btnScan.clicked.connect(self._scan)
        btnDup = QPushButton("Найти дубликаты")
        btnDup.clicked.connect(self._show_dups)
        top.addWidget(self.edSearch, 1); top.addWidget(self.cbCat); top.addWidget(self.chkFav)
        top.addWidget(self.cbSort); top.addWidget(btnScan); top.addWidget(btnDup)
        lay.addLayout(top)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["★", "Файл", "Категория", "Tris", "Размер (КБ)", "Аним.", "Путь"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.cellDoubleClicked.connect(self._open_sel)
        lay.addWidget(self.table, 1)

        bot = QHBoxLayout()
        btnFav = QPushButton("★ В избранное")
        btnFav.clicked.connect(self._toggle_fav)
        btnOpen = QPushButton("Открыть в 3D")
        btnOpen.setProperty("accent", "sparta")
        btnOpen.clicked.connect(self._open_cur)
        btnClose = QPushButton("Закрыть")
        btnClose.clicked.connect(self.accept)
        bot.addWidget(btnFav); bot.addWidget(btnOpen); bot.addStretch(1); bot.addWidget(btnClose)
        lay.addLayout(bot)
        self._refresh()

    def _scan(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите папку с моделями CS 1.6")
        if not d:
            return
        added = self.lib.scan_folder(d)
        self._refresh()
        QMessageBox.information(self, "Библиотека обновлена", f"Добавлено новых моделей: {added}")

    def _refresh(self) -> None:
        items = self.lib.search(self.edSearch.text(), self.cbCat.currentText(), self.chkFav.isChecked(), self.cbSort.currentData())
        self.table.setRowCount(len(items))
        for r, it in enumerate(items):
            vals = [
                "★" if it.get("favorite") else "☆",
                it["name"], it.get("category", ""), str(it.get("triangles", 0)),
                f"{it.get('size', 0)/1024:.1f}", str(it.get("sequences", 0)), it["path"],
            ]
            for c, v in enumerate(vals):
                self.table.setItem(r, c, QTableWidgetItem(v))

    def _toggle_fav(self) -> None:
        r = self.table.currentRow()
        if r >= 0:
            p = self.table.item(r, 6).text()
            self.lib.toggle_favorite(p)
            self._refresh()

    def _open_sel(self, row: int, _col: int) -> None:
        p = self.table.item(row, 6).text()
        if Path(p).is_file():
            self.openModelRequested.emit(p)
            self.accept()

    def _open_cur(self) -> None:
        r = self.table.currentRow()
        if r >= 0:
            self._open_sel(r, 0)

    def _show_dups(self) -> None:
        dups = self.lib.find_duplicates()
        if not dups:
            QMessageBox.information(self, "Дубликаты", "Дубликатов в библиотеке не найдено.")
        else:
            txt = "\n\n".join(" = ".join(x["name"] for x in g) for g in dups[:20])
            QMessageBox.information(self, f"Найдено групп дубликатов: {len(dups)}", txt)


# ---------------------------------------------------------------------------
# Section 21: CS-SPARTA.COM / GameCMS Render Studio Dialog
# ---------------------------------------------------------------------------

class RenderStudioDialog(QDialog):
    def __init__(self, viewport, parent=None) -> None:
        super().__init__(parent)
        self.vp = viewport
        self.setWindowTitle("Render Studio — Превью скинов для CS-SPARTA.COM и GameCMS")
        self.resize(520, 520)
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.cbRes = QComboBox()
        for w, h in ((800, 600), (1024, 768), (640, 420), (512, 512), (1280, 720)):
            self.cbRes.addItem(f"{w} × {h}", (w, h))
        form.addRow("Разрешение:", self.cbRes)

        self.cbBg = QComboBox()
        self.cbBg.addItem("Прозрачный фон (PNG / WebP)", "transparent")
        self.cbBg.addItem("SPARTA Градиент (Графит + Красный)", "sparta_gradient")
        self.cbBg.addItem("Сплошной цвет", "solid")
        form.addRow("Фон:", self.cbBg)

        self.edBgHex = QLineEdit("#141820")
        form.addRow("Цвет фона (#HEX):", self.edBgHex)

        self.edWatermark = QLineEdit("CS-SPARTA.COM")
        form.addRow("Водяной знак / Бренд:", self.edWatermark)

        self.spGifFrames = QSpinBox()
        self.spGifFrames.setRange(8, 60)
        self.spGifFrames.setValue(24)
        form.addRow("Кадров в 360° GIF:", self.spGifFrames)
        lay.addLayout(form)

        btnPng = QPushButton("Сохранить рендер (PNG / JPEG / WebP)")
        btnPng.setProperty("accent", "sparta")
        btnPng.clicked.connect(self._render_still)
        btnGif = QPushButton("Создать вращающийся 360° GIF-превью")
        btnGif.setProperty("accent", "ok")
        btnGif.clicked.connect(self._render_gif)

        # v1.3.0 Feature 6: Batch Render ALL pev_body / pev_skin submodels for GameCMS & Telegram!
        gb_sub = QGroupBox("Пакетный рендер всех суб-моделей (pev_body / pev_skin) для GameCMS / Telegram")
        sl = QVBoxLayout(gb_sub)
        sf = QFormLayout()
        self.cbSubMode = QComboBox()
        self.cbSubMode.addItem("Все суб-модели (pev_body)", "body")
        self.cbSubMode.addItem("Все скины (pev_skin / SkinFamilies)", "skin")
        self.cbSubMode.addItem("Все комбинации (pev_body × pev_skin)", "both")
        sf.addRow("Режим перебора:", self.cbSubMode)
        self.cbSubFmt = QComboBox()
        self.cbSubFmt.addItem("PNG", ".png")
        self.cbSubFmt.addItem("WebP (для GameCMS)", ".webp")
        sf.addRow("Формат карточек:", self.cbSubFmt)
        self.chkSubCollage = QCheckBox("Собрать общий лист-коллаж (catalog_sheet.png) для Telegram")
        self.chkSubCollage.setChecked(True)
        sl.addLayout(sf)
        sl.addWidget(self.chkSubCollage)
        btnSubBatch = QPushButton("Отрeндерить все суб-модели / скины в папку...")
        btnSubBatch.setProperty("accent", "sparta")
        btnSubBatch.clicked.connect(self._batch_render_submodels)
        sl.addWidget(btnSubBatch)

        btnBatch = QPushButton("Пакетный рендер папки отдельных .mdl (PNG)")
        btnBatch.clicked.connect(self._batch_render)
        lay.addWidget(btnPng); lay.addWidget(btnGif); lay.addWidget(gb_sub); lay.addWidget(btnBatch); lay.addStretch(1)

    def _batch_render_submodels(self) -> None:
        if self.vp.primary is None:
            QMessageBox.warning(self, "Render Studio", "Сначала откройте 3D-модель .mdl.")
            return
        out_d = QFileDialog.getExistingDirectory(self, "Выберите папку для карточек превью суб-моделей")
        if not out_d:
            return
        w, h = self.cbRes.currentData()
        bg = self.cbBg.currentData()
        try:
            res = batch_render_submodels_and_skins(
                self.vp, out_d,
                mode=self.cbSubMode.currentData(),
                out_size=(w, h),
                bg_mode=bg,
                ext=self.cbSubFmt.currentData(),
                brand_text=self.edWatermark.text().strip() or "CS-SPARTA.COM",
                make_collage=self.chkSubCollage.isChecked(),
            )
            extra = f"\nОбщий коллаж: {res['collage_path']}" if res["collage_path"] else ""
            QMessageBox.information(
                self, "Карточки готовы!",
                f"Отрендерено карточек суб-моделей/скинов: {res['count']}\nПапка: {res['out_dir']}{extra}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка рендера суб-моделей", str(exc))

    def _render_still(self) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить рендер", "skin_preview.png", "PNG (*.png);;WebP (*.webp);;JPEG (*.jpg)")
        if not p:
            return
        w, h = self.cbRes.currentData()
        bg = self.cbBg.currentData()
        raw = self.vp.capture_rgba_pil(transparent_bg=(bg != "solid"), hide_grid=True)
        comp = compose_studio_render(raw, (w, h), bg, self.edBgHex.text(), self.edWatermark.text())
        save_studio_render(comp, p)
        QMessageBox.information(self, "Готово", f"Рендер сохранён:\n{p}")

    def _render_gif(self) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить 360° GIF", "skin_turntable.gif", "Animated GIF (*.gif)")
        if not p:
            return
        w, h = self.cbRes.currentData()
        gif_w, gif_h = min(640, w), min(480, h)
        capture_turntable_gif(
            self.vp, p, num_frames=self.spGifFrames.value(),
            out_size=(gif_w, gif_h), fps=15.0,
            bg_mode=self.cbBg.currentData(), watermark_text=self.edWatermark.text(),
        )
        QMessageBox.information(self, "Готово", f"360° GIF сохранён:\n{p}")

    def _batch_render(self) -> None:
        src_d = QFileDialog.getExistingDirectory(self, "Папка с .mdl для пакетного рендера")
        if not src_d:
            return
        out_d = QFileDialog.getExistingDirectory(self, "Папка для сохранения PNG превью")
        if not out_d:
            return
        w, h = self.cbRes.currentData()
        bg = self.cbBg.currentData()
        old_mdl = self.vp.primary.mdl if self.vp.primary else None
        cnt = 0
        for p in sorted(Path(src_d).glob("*.mdl"))[:50]:
            if p.name.lower().endswith("t.mdl"):
                continue
            try:
                m = parse_mdl(p, decode_animations=False)
                self.vp.set_primary_model(m, preserve_camera=False)
                raw = self.vp.capture_rgba_pil(transparent_bg=(bg != "solid"), hide_grid=True)
                comp = compose_studio_render(raw, (w, h), bg, self.edBgHex.text(), self.edWatermark.text())
                save_studio_render(comp, Path(out_d) / f"{p.stem}.png")
                cnt += 1
            except Exception:
                continue
        if old_mdl is not None:
            self.vp.set_primary_model(old_mdl, preserve_camera=False)
        QMessageBox.information(self, "Пакетный рендер завершён", f"Создано превью: {cnt} в {out_d}")


# ---------------------------------------------------------------------------
# Section 16 & 14: v_/p_/w_ Wizard & Hands/Gloves Wizard Dialogs
# ---------------------------------------------------------------------------

class VpwWizardDialog(QDialog):
    def __init__(self, current_mdl_path: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Мастер автоматической генерации v_ / p_ / w_ комплекта CS 1.6")
        self.resize(540, 340)
        lay = QVBoxLayout(self)
        form = QFormLayout()

        h1 = QHBoxLayout()
        self.edSrc = QLineEdit(current_mdl_path)
        b1 = QPushButton("..."); b1.clicked.connect(lambda: self._pick(self.edSrc))
        h1.addWidget(self.edSrc, 1); h1.addWidget(b1)
        form.addRow("Исходная модель (v_):", h1)

        _stem = Path(current_mdl_path).stem if current_mdl_path else "sparta_weapon"
        if _stem.startswith("v_"):
            _stem = _stem[2:]
        self.edName = QLineEdit(_stem)
        form.addRow("Базовое имя оружия:", self.edName)

        h2 = QHBoxLayout()
        self.edTpl = QLineEdit()
        self.edTpl.setPlaceholderText("Авто (эталонный p_*.mdl из Steam CS 1.6)")
        b2 = QPushButton("..."); b2.clicked.connect(lambda: self._pick(self.edTpl))
        h2.addWidget(self.edTpl, 1); h2.addWidget(b2)
        form.addRow("Шаблон скелета p_:", h2)

        self.spScale = QDoubleSpinBox(); self.spScale.setRange(0.1, 4.0); self.spScale.setValue(0.85); self.spScale.setSingleStep(0.05)
        form.addRow("Масштаб p_ / w_:", self.spScale)

        self.spPRed = QSpinBox(); self.spPRed.setRange(0, 80); self.spPRed.setValue(40); self.spPRed.setSuffix("%")
        form.addRow("Оптимизация poly p_:", self.spPRed)

        self.spWRed = QSpinBox(); self.spWRed.setRange(0, 80); self.spWRed.setValue(50); self.spWRed.setSuffix("%")
        form.addRow("Оптимизация poly w_:", self.spWRed)
        lay.addLayout(form)

        btnRun = QPushButton("Сгенерировать комплект v_ + p_ + w_")
        btnRun.setProperty("accent", "sparta")
        btnRun.clicked.connect(self._run)
        lay.addWidget(btnRun)

    def _pick(self, ed: QLineEdit) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите .mdl", ed.text(), "CS 1.6 MDL (*.mdl)")
        if f: ed.setText(f)

    def _run(self) -> None:
        if not self.edSrc.text().strip():
            return
        out_d = QFileDialog.getExistingDirectory(self, "Папка для сохранения v_, p_, w_ моделей")
        if not out_d:
            return
        try:
            res = generate_v_p_w_suite(
                self.edSrc.text().strip(),
                sessions_dir() / "vpw_wizard",
                out_d,
                self.edName.text().strip() or "weapon",
                p_template_mdl=self.edTpl.text().strip() or None,
                w_scale=self.spScale.value(),
                p_scale=self.spScale.value(),
                p_poly_reduction=self.spPRed.value() / 100.0,
                w_poly_reduction=self.spWRed.value() / 100.0,
            )
            notes = "\n".join(res["notes"])
            QMessageBox.information(
                self, "Комплект v_/p_/w_ готов!",
                f"v_: {res['v_mdl']} ({res['v_size']//1024} КБ)\n"
                f"p_: {res['p_mdl']} ({res['p_size']//1024} КБ, valid={res['p_valid']})\n"
                f"w_: {res['w_mdl']} ({res['w_size']//1024} КБ, valid={res['w_valid']})\n\n{notes}",
            )
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка генерации", str(exc))


# ---------------------------------------------------------------------------
# Texture Pipeline 1: GoldSrc 256-Color Palette Converter + *T.mdl Repair
# ---------------------------------------------------------------------------

def _pil_to_qpixmap(pil_img, max_w: int = 240, max_h: int = 240) -> QPixmap:
    import numpy as np
    rgba = np.ascontiguousarray(pil_img.convert("RGBA"), dtype=np.uint8)
    h, w = rgba.shape[:2]
    qimg = QImage(rgba.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qimg).scaled(max_w, max_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)


class PaletteConverterDialog(QDialog):
    """BMP/TGA/PNG -> GoldSrc 256-color palette converter with gradient/dither preview + *T.mdl repair/split/embed."""

    mdlUpdated = Signal(str)

    def __init__(self, active_mdl: MdlModel | None = None, selected_tex_idx: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.active_mdl = active_mdl
        self.selected_tex_idx = selected_tex_idx
        self.src_pil = None
        self.last_quant: dict[str, Any] | None = None

        self.setWindowTitle("Пайплайн текстур — Конвертер палитр GoldSrc (256 цв.) и *T.mdl")
        self.resize(940, 660)
        root_lay = QVBoxLayout(self)

        # Top source bar
        top = QHBoxLayout()
        btnLoadImg = QPushButton("Открыть изображение (PNG / BMP / TGA / JPG)...")
        btnLoadImg.setProperty("accent", "sparta")
        btnLoadImg.clicked.connect(self._load_file)
        btnFromMdl = QPushButton("Взять текстуру из открытой 3D-модели")
        btnFromMdl.clicked.connect(self._load_from_active_mdl)
        self.cbMdlSlot = QComboBox()
        if active_mdl and active_mdl.textures:
            for t in active_mdl.textures:
                self.cbMdlSlot.addItem(f"[{t.index}] {t.name} ({t.width}×{t.height})", t.index)
            if 0 <= selected_tex_idx < len(active_mdl.textures):
                self.cbMdlSlot.setCurrentIndex(selected_tex_idx)
        else:
            btnFromMdl.setEnabled(False)
            self.cbMdlSlot.setEnabled(False)
        top.addWidget(btnLoadImg); top.addWidget(btnFromMdl); top.addWidget(self.cbMdlSlot, 1)
        root_lay.addLayout(top)

        # Settings + Live Visual Previews
        mid = QHBoxLayout()

        # Left controls
        ctrl_gb = QGroupBox("Параметры квантования GoldSrc")
        cf = QFormLayout(ctrl_gb)
        self.cbMethod = QComboBox()
        self.cbMethod.addItem("Median Cut (точный баланс)", "mediancut")
        self.cbMethod.addItem("Fast Octree (резкие детали)", "octree")
        self.cbMethod.addItem("Max Coverage (насыщенные цвета)", "maxcoverage")
        self.cbMethod.currentIndexChanged.connect(self._recompute)
        cf.addRow("Алгоритм палитры:", self.cbMethod)

        self.cbDither = QComboBox()
        self.cbDither.addItem("Без дизеринга (чистые цвета)", "none")
        self.cbDither.addItem("Floyd-Steinberg (мягкие градиенты)", "floyd")
        self.cbDither.addItem("Ordered Bayer 4×4 (ретро GoldSrc)", "bayer4")
        self.cbDither.currentIndexChanged.connect(self._recompute)
        cf.addRow("Dithering:", self.cbDither)

        self.cbMaxDim = QComboBox()
        for d in (512, 384, 256, 128):
            self.cbMaxDim.addItem(f"≤ {d}×{d} px", d)
        self.cbMaxDim.currentIndexChanged.connect(self._recompute)
        cf.addRow("Макс. размер:", self.cbMaxDim)

        self.spBright = QDoubleSpinBox(); self.spBright.setRange(0.4, 1.8); self.spBright.setSingleStep(0.05); self.spBright.setValue(1.0)
        self.spBright.valueChanged.connect(self._recompute)
        self.spContr = QDoubleSpinBox(); self.spContr.setRange(0.4, 2.0); self.spContr.setSingleStep(0.05); self.spContr.setValue(1.0)
        self.spContr.valueChanged.connect(self._recompute)
        cf.addRow("Яркость:", self.spBright); cf.addRow("Контраст:", self.spContr)

        self.chkAlign8 = QCheckBox("Выровнять размер кратно 8 px"); self.chkAlign8.setChecked(True)
        self.chkAlign8.toggled.connect(self._recompute)
        self.chkMasked = QCheckBox("Прозрачность MASKED ({ — индекс 255 синий)")
        self.chkMasked.toggled.connect(self._recompute)
        cf.addRow(self.chkAlign8); cf.addRow(self.chkMasked)

        self.lblMetrics = QLabel("Загрузите изображение или выберите текстуру модели.")
        self.lblMetrics.setWordWrap(True)
        self.lblMetrics.setStyleSheet("color: #F6C453; font-weight: 600;")
        cf.addRow(self.lblMetrics)

        btnSaveBmp = QPushButton("Сохранить 8-bit GoldSrc BMP...")
        btnSaveBmp.setProperty("accent", "ok")
        btnSaveBmp.clicked.connect(self._save_bmp)
        btnApplyMdl = QPushButton("Применить в выбранный слот 3D-модели")
        btnApplyMdl.setProperty("accent", "sparta")
        btnApplyMdl.clicked.connect(self._apply_to_mdl)
        if not active_mdl or not active_mdl.textures:
            btnApplyMdl.setEnabled(False)
        cf.addRow(btnSaveBmp); cf.addRow(btnApplyMdl)
        mid.addWidget(ctrl_gb, 0)

        # Right preview grid (Before / After / Palette 16x16 / Gradient ramp)
        prev_gb = QGroupBox("Предпросмотр До / После, палитра 256 цветов и градиенты")
        pv = QVBoxLayout(prev_gb)
        row_ba = QHBoxLayout()
        self.lblBefore = QLabel("Оригинал"); self.lblBefore.setAlignment(Qt.AlignmentFlag.AlignCenter); self.lblBefore.setMinimumSize(210, 210); self.lblBefore.setStyleSheet("border:1px solid #2A303C; background:#0D1014;")
        self.lblAfter = QLabel("GoldSrc 256 цв."); self.lblAfter.setAlignment(Qt.AlignmentFlag.AlignCenter); self.lblAfter.setMinimumSize(210, 210); self.lblAfter.setStyleSheet("border:1px solid #2A303C; background:#0D1014;")
        row_ba.addWidget(self.lblBefore, 1); row_ba.addWidget(self.lblAfter, 1)
        pv.addLayout(row_ba)

        row_pg = QHBoxLayout()
        self.lblPalette = QLabel("Палитра 16×16"); self.lblPalette.setAlignment(Qt.AlignmentFlag.AlignCenter); self.lblPalette.setFixedSize(196, 196); self.lblPalette.setStyleSheet("border:1px solid #2A303C; background:#0D1014;")
        grad_col = QVBoxLayout()
        grad_col.addWidget(QLabel("Тест градиентов через 256-цветную палитру (проверка бандинга / dithering):"))
        self.lblGradient = QLabel("Градиент"); self.lblGradient.setAlignment(Qt.AlignmentFlag.AlignCenter); self.lblGradient.setMinimumSize(260, 64); self.lblGradient.setStyleSheet("border:1px solid #2A303C; background:#0D1014;")
        grad_col.addWidget(self.lblGradient)
        grad_col.addStretch(1)
        row_pg.addWidget(self.lblPalette); row_pg.addLayout(grad_col, 1)
        pv.addLayout(row_pg)
        mid.addWidget(prev_gb, 1)
        root_lay.addLayout(mid, 1)

        # Bottom block: *T.mdl Repair / Split / Embed
        t_gb = QGroupBox("Сохранение и починка *T.mdl (внешние текстуры GoldSrc / WAD-пайплайн)")
        tv = QVBoxLayout(t_gb)
        self.lblTStatus = QLabel("Откройте .mdl в главном окне или выберите файл для диагностики *T.mdl.")
        self.lblTStatus.setWordWrap(True)
        tv.addWidget(self.lblTStatus)
        tb = QHBoxLayout()
        btnCheckT = QPushButton("Проверить *T.mdl..."); btnCheckT.clicked.connect(self._check_t_mdl)
        btnEmbedT = QPushButton("Починить: вшить *T.mdl внутрь основного .mdl"); btnEmbedT.setProperty("accent", "ok"); btnEmbedT.clicked.connect(self._embed_t_mdl)
        btnSplitT = QPushButton("Разделить: вынести текстуры в внешний *T.mdl"); btnSplitT.clicked.connect(self._split_t_mdl)
        tb.addWidget(btnCheckT); tb.addWidget(btnEmbedT); tb.addWidget(btnSplitT)
        tv.addLayout(tb)
        root_lay.addWidget(t_gb)

        if active_mdl:
            st = inspect_t_mdl_status(active_mdl.path)
            self.lblTStatus.setText(f"[{active_mdl.path.name}] {st['summary']}")
            if active_mdl.textures:
                self._load_from_active_mdl()

    def _load_file(self) -> None:
        from PIL import Image
        f, _ = QFileDialog.getOpenFileName(self, "Выберите изображение", "", "Изображения (*.png *.bmp *.tga *.jpg *.jpeg *.webp)")
        if not f:
            return
        with Image.open(f) as im:
            self.src_pil = im.convert("RGBA")
        self.chkMasked.setChecked(Path(f).name.startswith("{"))
        self._recompute()

    def _load_from_active_mdl(self) -> None:
        from PIL import Image
        if not self.active_mdl or not self.active_mdl.textures:
            return
        idx = self.cbMdlSlot.currentData()
        if idx is None or not (0 <= idx < len(self.active_mdl.textures)):
            return
        tex = self.active_mdl.textures[idx]
        self.src_pil = Image.fromarray(tex.to_rgba_array(), mode="RGBA")
        self.chkMasked.setChecked(tex.is_masked)
        self._recompute()

    def _recompute(self) -> None:
        if self.src_pil is None:
            return
        q = quantize_goldsrc_detailed(
            self.src_pil,
            method=self.cbMethod.currentData(),
            dither=self.cbDither.currentData(),
            masked=self.chkMasked.isChecked(),
            brightness=self.spBright.value(),
            contrast=self.spContr.value(),
            align8=self.chkAlign8.isChecked(),
            max_dim=int(self.cbMaxDim.currentData()),
        )
        self.last_quant = q
        self.lblBefore.setPixmap(_pil_to_qpixmap(q["pil_before"], 230, 210))
        self.lblAfter.setPixmap(_pil_to_qpixmap(q["pil_after"], 230, 210))
        self.lblPalette.setPixmap(_pil_to_qpixmap(q["pil_palette"], 192, 192))
        self.lblGradient.setPixmap(_pil_to_qpixmap(q["pil_gradient"], 360, 62))
        self.lblMetrics.setText(
            f"Размер: {q['width']}×{q['height']} px | Уникальных цветов: {q['unique_colors']}/256\n"
            f"Качество: PSNR = {q['psnr_db']} дБ | MAE = {q['mae']} (меньше — точнее)"
        )

    def _save_bmp(self) -> None:
        if not self.last_quant:
            return
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить 8-bit GoldSrc BMP", "texture_goldsrc.bmp", "8-bit GoldSrc BMP (*.bmp)")
        if not p:
            return
        save_goldsrc_8bit_bmp(self.last_quant, p)
        QMessageBox.information(self, "Сохранено", f"8-битная GoldSrc текстура сохранена:\n{p}")

    def _apply_to_mdl(self) -> None:
        if not self.active_mdl or self.src_pil is None:
            return
        idx = self.cbMdlSlot.currentData()
        if idx is None or not (0 <= idx < len(self.active_mdl.textures)):
            return
        tex = self.active_mdl.textures[idx]
        q = quantize_goldsrc_detailed(
            self.src_pil,
            method=self.cbMethod.currentData(),
            dither=self.cbDither.currentData(),
            masked=self.chkMasked.isChecked(),
            brightness=self.spBright.value(),
            contrast=self.spContr.value(),
            target_size=(tex.width, tex.height),
        )
        out = sessions_dir() / f"pal_{self.active_mdl.path.name}"
        new_fl = (tex.flags | STUDIO_NF_MASKED) if self.chkMasked.isChecked() else (tex.flags & ~STUDIO_NF_MASKED)
        patch_mdl_binary(self.active_mdl, out, {idx: {"indices": q["indices"], "palette": q["palette"], "flags": new_fl}}, create_backup=False)
        self.mdlUpdated.emit(str(out))
        QMessageBox.information(self, "Применено", f"Текстура #{idx} ({tex.name}) обновлена в 3D-модели (PSNR={q['psnr_db']} дБ).")

    def _check_t_mdl(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите .mdl для проверки *T.mdl", str(self.active_mdl.path.parent) if self.active_mdl else "", "CS 1.6 MDL (*.mdl)")
        if not f:
            return
        st = inspect_t_mdl_status(f)
        self.lblTStatus.setText(f"[{Path(f).name}] {st['summary']}")

    def _embed_t_mdl(self) -> None:
        src = str(self.active_mdl.path) if self.active_mdl else ""
        if not src:
            src, _ = QFileDialog.getOpenFileName(self, "Выберите основной .mdl (с внешним *T.mdl)", "", "CS 1.6 MDL (*.mdl)")
        if not src:
            return
        t_expl = None
        st = inspect_t_mdl_status(src)
        if st.get("mode") == "broken_missing_t":
            t_expl, _ = QFileDialog.getOpenFileName(self, "Укажите файл *T.mdl вручную", str(Path(src).parent), "CS 1.6 Texture MDL (*T.mdl *.mdl)")
            if not t_expl:
                return
        out, _ = QFileDialog.getSaveFileName(self, "Сохранить починенный единый .mdl", f"{Path(src).stem}_fixed.mdl", "CS 1.6 MDL (*.mdl)")
        if not out:
            return
        try:
            res = embed_t_mdl_into_main(src, out, explicit_t_mdl=t_expl)
            self.lblTStatus.setText(res["note"])
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(self, "Готово", f"{res['note']}\nФайл: {res['mdl_path']}")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка *T.mdl", str(exc))

    def _split_t_mdl(self) -> None:
        src = str(self.active_mdl.path) if self.active_mdl else ""
        if not src:
            src, _ = QFileDialog.getOpenFileName(self, "Выберите .mdl для разделения на .mdl + *T.mdl", "", "CS 1.6 MDL (*.mdl)")
        if not src:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Сохранить основной .mdl (рядом создастся *T.mdl)", f"{Path(src).stem}_split.mdl", "CS 1.6 MDL (*.mdl)")
        if not out:
            return
        try:
            res = split_mdl_to_t_mdl(src, out)
            self.lblTStatus.setText(f"Создана пара: {Path(res['main_mdl']).name} ({res['main_size']//1024} КБ) + {Path(res['t_mdl']).name} ({res['t_size']//1024} КБ)")
            QMessageBox.information(self, "Готово", f"Основной файл: {res['main_mdl']}\nВнешние текстуры: {res['t_mdl']} ({res['textures']} шт.)")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка разделения *T.mdl", str(exc))


# ---------------------------------------------------------------------------
# Texture Pipeline 2: Built-in GoldSrc WAD3 Manager
# ---------------------------------------------------------------------------

class WadManagerDialog(QDialog):
    """Browse, unpack, build/edit GoldSrc WAD3 (.wad) archives and bind textures directly onto the open 3D MDL."""

    mdlUpdated = Signal(str)

    def __init__(self, active_mdl: MdlModel | None = None, selected_tex_idx: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.active_mdl = active_mdl
        self.entries: list[Wad3Entry] = []
        self.filtered_indices: list[int] = []
        self.current_wad_path: Path | None = None

        self.setWindowTitle("WAD3-менеджер CS 1.6 / GoldSrc (Просмотр, Распаковка, Сборка, Привязка к MDL)")
        self.resize(960, 640)
        lay = QVBoxLayout(self)

        # Top toolbar
        top = QHBoxLayout()
        bOpen = QPushButton("Открыть .wad..."); bOpen.setProperty("accent", "sparta"); bOpen.clicked.connect(self._open_wad)
        bNew = QPushButton("Новый WAD"); bNew.clicked.connect(self._new_wad)
        bAddImg = QPushButton("+ Добавить PNG/BMP/TGA в WAD..."); bAddImg.clicked.connect(self._add_images)
        bDel = QPushButton("Удалить выбранную"); bDel.clicked.connect(self._del_selected)
        bSaveWad = QPushButton("Сохранить .wad..."); bSaveWad.setProperty("accent", "ok"); bSaveWad.clicked.connect(self._save_wad)
        top.addWidget(bOpen); top.addWidget(bNew); top.addWidget(bAddImg); top.addWidget(bDel); top.addWidget(bSaveWad)
        lay.addLayout(top)

        # Search + info
        sr = QHBoxLayout()
        self.edSearch = QLineEdit(); self.edSearch.setPlaceholderText("Поиск текстуры в WAD по имени...")
        self.edSearch.textChanged.connect(self._refresh_list)
        self.lblWadInfo = QLabel("Откройте любой .wad (например cstrike.wad, halflife.wad) или создайте новый.")
        sr.addWidget(self.edSearch, 1); sr.addWidget(self.lblWadInfo, 1)
        lay.addLayout(sr)

        # Main split: List on left, Preview + Unpack + Bind to MDL on right
        body = QHBoxLayout()
        self.listWad = QListWidget()
        self.listWad.currentRowChanged.connect(self._on_select)
        body.addWidget(self.listWad, 1)

        right = QVBoxLayout()
        self.lblPreview = QLabel("Превью текстуры")
        self.lblPreview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblPreview.setMinimumSize(300, 260)
        self.lblPreview.setStyleSheet("border:1px solid #2A303C; background:#0D1014;")
        right.addWidget(self.lblPreview)

        self.lblTexDetail = QLabel("—")
        self.lblTexDetail.setStyleSheet("color: #F6C453; font-weight: 600;")
        right.addWidget(self.lblTexDetail)

        # Extract group
        gb_ex = QGroupBox("Распаковка текстур из WAD")
        ef = QFormLayout(gb_ex)
        self.cbExFmt = QComboBox()
        self.cbExFmt.addItem("8-bit GoldSrc BMP (.bmp)", "bmp")
        self.cbExFmt.addItem("PNG RGBA (.png)", "png")
        self.cbExFmt.addItem("TGA (.tga)", "tga")
        ef.addRow("Формат:", self.cbExFmt)
        eh = QHBoxLayout()
        bExOne = QPushButton("Распаковать выбранную..."); bExOne.clicked.connect(lambda: self._extract(False))
        bExAll = QPushButton("Распаковать ВСЕ..."); bExAll.clicked.connect(lambda: self._extract(True))
        eh.addWidget(bExOne); eh.addWidget(bExAll)
        ef.addRow(eh)
        right.addWidget(gb_ex)

        # Bind directly to open 3D model
        gb_bind = QGroupBox("Привязать текстуру из WAD к открытой 3D-модели (.mdl)")
        bf = QFormLayout(gb_bind)
        self.cbTargetSlot = QComboBox()
        if active_mdl and active_mdl.textures:
            for t in active_mdl.textures:
                self.cbTargetSlot.addItem(f"[{t.index}] {t.name} ({t.width}×{t.height})", t.index)
            if 0 <= selected_tex_idx < len(active_mdl.textures):
                self.cbTargetSlot.setCurrentIndex(selected_tex_idx)
        self.cbBindDither = QComboBox()
        self.cbBindDither.addItem("Без дизеринга", "none")
        self.cbBindDither.addItem("Floyd-Steinberg", "floyd")
        self.cbBindDither.addItem("Bayer 4×4", "bayer4")
        bf.addRow("Слот модели:", self.cbTargetSlot)
        bf.addRow("Dithering:", self.cbBindDither)
        bBind = QPushButton("Привязать выбранную WAD-текстуру к 3D-модели!")
        bBind.setProperty("accent", "sparta")
        bBind.clicked.connect(self._bind_to_mdl)
        if not active_mdl or not active_mdl.textures:
            bBind.setEnabled(False)
            self.cbTargetSlot.setEnabled(False)
        bf.addRow(bBind)
        right.addWidget(gb_bind)
        right.addStretch(1)
        body.addLayout(right, 1)
        lay.addLayout(body, 1)

        # Auto-discover Steam CS 1.6 cstrike.wad if available
        cs_models = discover_tools().get("cs16_models")
        if cs_models:
            cstrike_dir = Path(cs_models).parent
            for cand in ("cstrike.wad", "de_dust.wad", "halflife.wad"):
                wp = cstrike_dir / cand
                if wp.is_file():
                    self._load_wad_path(wp)
                    break

    def _open_wad(self) -> None:
        start_dir = str(self.current_wad_path.parent) if self.current_wad_path else ""
        if not start_dir:
            cm = discover_tools().get("cs16_models")
            if cm:
                start_dir = str(Path(cm).parent)
        f, _ = QFileDialog.getOpenFileName(self, "Открыть GoldSrc WAD3", start_dir, "GoldSrc WAD3 (*.wad)")
        if f:
            self._load_wad_path(Path(f))

    def _load_wad_path(self, p: Path) -> None:
        try:
            self.entries = parse_wad3(p)
            self.current_wad_path = p
            self.lblWadInfo.setText(f"{p.name}: {len(self.entries)} текстур ({p.stat().st_size / 1024:.1f} КБ)")
            self._refresh_list()
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка открытия WAD", str(exc))

    def _new_wad(self) -> None:
        self.entries = []
        self.current_wad_path = None
        self.lblWadInfo.setText("Новый пустой WAD3 — добавьте изображения PNG/BMP/TGA.")
        self._refresh_list()

    def _refresh_list(self) -> None:
        q = self.edSearch.text().strip().lower()
        self.listWad.clear()
        self.filtered_indices = []
        for idx, e in enumerate(self.entries):
            if q and q not in e.name.lower():
                continue
            self.filtered_indices.append(idx)
            it = QListWidgetItem(f"{e.name}  ({e.width}×{e.height}, {e.type_label})")
            self.listWad.addItem(it)
        if self.filtered_indices:
            self.listWad.setCurrentRow(0)

    def _current_entry(self) -> Wad3Entry | None:
        row = self.listWad.currentRow()
        if 0 <= row < len(self.filtered_indices):
            return self.entries[self.filtered_indices[row]]
        return None

    def _on_select(self, _row: int) -> None:
        from PIL import Image
        e = self._current_entry()
        if e is None:
            return
        im = Image.fromarray(e.to_rgba_array(), mode="RGBA")
        self.lblPreview.setPixmap(_pil_to_qpixmap(im, 320, 260))
        self.lblTexDetail.setText(f"{e.name} | {e.width}×{e.height} px | {e.type_label} | Masked={e.is_masked}")

    def _add_images(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Добавить текстуры в WAD3", "", "Изображения (*.png *.bmp *.tga *.jpg *.jpeg)")
        if not files:
            return
        added = 0
        for f in files:
            try:
                self.entries.append(image_to_wad3_entry(f))
                added += 1
            except Exception as exc:
                QMessageBox.warning(self, "Пропущен файл", f"{Path(f).name}: {exc}")
        self.lblWadInfo.setText(f"Текстур в WAD: {len(self.entries)} (+{added})")
        self._refresh_list()

    def _del_selected(self) -> None:
        row = self.listWad.currentRow()
        if 0 <= row < len(self.filtered_indices):
            self.entries.pop(self.filtered_indices[row])
            self.lblWadInfo.setText(f"Текстур в WAD: {len(self.entries)}")
            self._refresh_list()

    def _save_wad(self) -> None:
        if not self.entries:
            QMessageBox.warning(self, "Пустой WAD", "Добавьте хотя бы одну текстуру.")
            return
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить GoldSrc WAD3", "sparta_custom.wad", "GoldSrc WAD3 (*.wad)")
        if not p:
            return
        res = build_wad3(self.entries, p)
        self.current_wad_path = Path(p)
        QMessageBox.information(self, "WAD3 собран", f"Сохранено текстур: {res['count']} (с 4 мип-уровнями)\nФайл: {res['wad_path']} ({res['size']//1024} КБ)")

    def _extract(self, all_items: bool) -> None:
        if not self.entries:
            return
        d = QFileDialog.getExistingDirectory(self, "Папка для распаковки текстур WAD")
        if not d:
            return
        fmt = self.cbExFmt.currentData()
        from PIL import Image
        items = self.entries if all_items else ([self._current_entry()] if self._current_entry() else [])
        dst = Path(d)
        for e in items:
            safe = "".join(c if c not in '<>:"/\\|?*' else "_" for c in e.name).strip() or "tex"
            out_f = dst / f"{safe}.{fmt}"
            if fmt == "bmp":
                e.to_pil_indexed().save(out_f, format="BMP")
            elif fmt == "tga":
                Image.fromarray(e.to_rgba_array(), mode="RGBA").save(out_f, format="TGA")
            else:
                Image.fromarray(e.to_rgba_array(), mode="RGBA").save(out_f, format="PNG")
        QMessageBox.information(self, "Распаковано", f"Экспортировано текстур: {len(items)} в\n{d}")

    def _bind_to_mdl(self) -> None:
        e = self._current_entry()
        if not e or not self.active_mdl:
            return
        idx = self.cbTargetSlot.currentData()
        if idx is None:
            return
        out = sessions_dir() / f"wadbind_{uuid.uuid4().hex[:6]}_{self.active_mdl.path.name}"
        res = apply_wad_entry_to_mdl(self.active_mdl.path, out, int(idx), e, dither=self.cbBindDither.currentData())
        self.mdlUpdated.emit(res["mdl_path"])
        QMessageBox.information(
            self, "Текстура привязана!",
            f"WAD-текстура «{res['wad_texture']}» применена к слоту #{res['tex_index']} ({res['tex_name']}, {res['size']}) в 3D-модели!",
        )


# ---------------------------------------------------------------------------
# v1.3.0 Feature 4: Native GoldSrc SPR v2 Manager (.spr Viewer, Builder & HUD)
# ---------------------------------------------------------------------------

class _InteractiveSpriteLabel(QLabel):
    """Clickable/draggable sprite preview canvas for Magic Wand & Eraser touch-up (Feature 9)."""

    canvasClicked = Signal(float, float, bool)  # (nx, ny in [0..1] inside displayed sprite, is_press)

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(text, parent)
        self._dragging = False
        self._sprite_rect = (0, 0, 1, 1)  # (ox, oy, sw, sh) inside current pixmap

    def set_sprite_draw_rect(self, ox: int, oy: int, sw: int, sh: int) -> None:
        self._sprite_rect = (int(ox), int(oy), max(1, int(sw)), max(1, int(sh)))

    def _emit_from_pos(self, pos, is_press: bool) -> None:
        pm = self.pixmap()
        if pm is None or pm.isNull():
            return
        px_off = (self.width() - pm.width()) * 0.5
        py_off = (self.height() - pm.height()) * 0.5
        lx = pos.x() - px_off
        ly = pos.y() - py_off
        ox, oy, sw, sh = self._sprite_rect
        nx = (lx - ox) / float(sw)
        ny = (ly - oy) / float(sh)
        if 0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0:
            self.canvasClicked.emit(nx, ny, is_press)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._emit_from_pos(qt_event_pos(e), True)
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._dragging:
            self._emit_from_pos(qt_event_pos(e), False)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        self._dragging = False
        super().mouseReleaseEvent(e)


class SprManagerDialog(QDialog):
    """SPARTA Sprite Studio PRO (v3.0.0) — Ultra-simple visual CS 1.6 .spr editor & creator."""

    def __init__(self, viewport=None, active_mdl: MdlModel | None = None, parent=None) -> None:
        super().__init__(parent)
        self.vp = viewport
        self.active_mdl = active_mdl
        self.spr: SprFile | None = None
        self.cur_frame: int = 0
        # Unified editable frame list: [{"orig": PIL.Image, "image": PIL.Image, "label": str}]
        self._frames: list[dict[str, Any]] = []
        self._text_color = QColor("#F5C542")
        self._recolor_tint_hex: str | None = None
        self._recolor_tint_strength: float = 0.0
        self._frame_undo_stack: list[Any] = []
        self._last_spr_name = "sparta_maps.spr"
        self.setAcceptDrops(True)

        self.setWindowTitle("SPARTA Sprite Studio PRO — Простой редактор спрайтов CS 1.6 (.spr)")
        self.resize(1160, 735)
        lay = QVBoxLayout(self)
        lay.setSpacing(6)

        # Row 1: 1-Click Use-Case Presets (no GoldSrc guesswork for beginners!)
        preset_bar = QHBoxLayout()
        preset_bar.setSpacing(5)
        self._preset_btns: dict[str, QPushButton] = {}
        for pkey, pcfg in SPRITE_USECASE_PRESETS.items():
            bp = QPushButton(pcfg["name_ru"])
            bp.setToolTip(pcfg["hint_ru"])
            bp.setMinimumHeight(32)
            if pkey == "map_preview":
                bp.setProperty("accent", "sparta")
            bp.clicked.connect(lambda _=False, k=pkey: self._apply_usecase_preset(k))
            self._preset_btns[pkey] = bp
            preset_bar.addWidget(bp)
        b360Top = QPushButton("📸 3D → 360°")
        b360Top.setToolTip("Снять открытую 3D-модель в вращающийся 360° спрайт CS 1.6 на прозрачном фоне!")
        b360Top.setMinimumHeight(32)
        b360Top.clicked.connect(self._capture_3d_turntable_sprite)
        preset_bar.addWidget(b360Top)
        bHudGen = QPushButton("🔫 HUD из 3D")
        bHudGen.setToolTip("Создать готовый HUD-спрайт 640hud_*.spr + weapon_*.txt из открытой 3D-модели оружия")
        bHudGen.setMinimumHeight(32)
        bHudGen.clicked.connect(self._gen_hud_from_3d)
        preset_bar.addWidget(bHudGen)
        lay.addLayout(preset_bar)

        self.lblPresetHint = QLabel(SPRITE_USECASE_PRESETS["map_preview"]["hint_ru"])
        self.lblPresetHint.setWordWrap(True)
        self.lblPresetHint.setStyleSheet(
            "background: #1A2332; border: 1px solid #30415C; border-radius: 5px; "
            "padding: 5px 9px; color: #DCE7F7; font-size: 12px;"
        )
        lay.addWidget(self.lblPresetHint)

        # Main workspace: Left Live Stage + Filmstrip | Right 4 Simple Tool Tabs
        mid = QHBoxLayout()
        mid.setSpacing(8)

        # ---------------- LEFT: Live Preview + Player + Visual Thumbnail Strip ----------------
        left_col = QVBoxLayout()
        left_col.setSpacing(5)

        prev_ctl = QHBoxLayout()
        self.cbPrevBg = QComboBox()
        for bk, blbl in [
            ("checker", "Фон: Шахматка"),
            ("dust2", "Фон: Карта de_dust2"),
            ("dark_tunnel", "Фон: Тёмный тоннель"),
            ("cs_hud", "Фон: Экран CS 1.6"),
        ]:
            self.cbPrevBg.addItem(blbl, bk)
        self.cbPrevBg.currentIndexChanged.connect(lambda: self._render_preview())

        self.cbPrevZoom = QComboBox()
        for zv, zlbl in [(0.0, "Масштаб: Авто"), (1.0, "1× (оригинал)"), (2.0, "2×"), (3.0, "3×")]:
            self.cbPrevZoom.addItem(zlbl, zv)
        self.cbPrevZoom.currentIndexChanged.connect(lambda: self._render_preview())

        self.chkSim256 = QCheckBox("256 цв. CS 1.6")
        self.chkSim256.setToolTip("Показать точную симуляцию 256-цветной палитры и прозрачности GoldSrc")
        self.chkSim256.toggled.connect(lambda: self._render_preview())

        self.chkShowOrigin = QCheckBox("🎯 Привязка")
        self.chkShowOrigin.setToolTip("Показать точку привязки (Origin) спрайта на превью (центр / низ над головой / верх)")
        self.chkShowOrigin.toggled.connect(lambda: self._render_preview())

        prev_ctl.addWidget(self.cbPrevBg)
        prev_ctl.addWidget(self.cbPrevZoom)
        prev_ctl.addWidget(self.chkSim256)
        prev_ctl.addWidget(self.chkShowOrigin)
        prev_ctl.addStretch(1)
        left_col.addLayout(prev_ctl)

        self.lblSprPreview = _InteractiveSpriteLabel(
            "Перетащите сюда фото карт (PNG/JPG/GIF), Sprite Sheet, видео MP4 или .spr\n"
            "или нажмите «➕ Фото / GIF / .spr» / «📸 3D → 360°»!"
        )
        self.lblSprPreview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblSprPreview.setMinimumSize(460, 320)
        self.lblSprPreview.setStyleSheet(
            "background: #10151E; border: 1px solid #2D394D; border-radius: 6px; color: #9BAAC0; font-size: 13px;"
        )
        self.lblSprPreview.canvasClicked.connect(self._on_canvas_touchup)
        left_col.addWidget(self.lblSprPreview, 1)

        # Playback controls
        play_row = QHBoxLayout()
        self.btnPlay = QPushButton("▶ Играть")
        self.btnPlay.clicked.connect(self._toggle_play)
        bPrev = QPushButton("◀")
        bPrev.setMaximumWidth(34)
        bPrev.clicked.connect(lambda: self._step(-1))
        bNext = QPushButton("▶")
        bNext.setMaximumWidth(34)
        bNext.clicked.connect(lambda: self._step(1))
        self.spFps = QSpinBox(); self.spFps.setRange(1, 30); self.spFps.setValue(10); self.spFps.setSuffix(" FPS")
        self.spFps.valueChanged.connect(self._update_timer_fps)
        self.lblSprInfo = QLabel("Кадров: 0")
        self.lblSprInfo.setStyleSheet("color: #F6C453; font-weight: 600;")
        play_row.addWidget(self.btnPlay)
        play_row.addWidget(bPrev)
        play_row.addWidget(bNext)
        play_row.addWidget(self.spFps)
        play_row.addWidget(self.lblSprInfo, 1)
        left_col.addLayout(play_row)

        # Visual filmstrip of thumbnails
        self.listFrames = QListWidget()
        self.listFrames.setViewMode(QtWidgets.QListView.ViewMode.IconMode)
        self.listFrames.setFlow(QtWidgets.QListView.Flow.LeftToRight)
        self.listFrames.setWrapping(False)
        self.listFrames.setResizeMode(QtWidgets.QListView.ResizeMode.Adjust)
        self.listFrames.setMovement(QtWidgets.QListView.Movement.Static)
        self.listFrames.setIconSize(QtCore.QSize(78, 52))
        self.listFrames.setGridSize(QtCore.QSize(96, 80))
        self.listFrames.setFixedHeight(104)
        self.listFrames.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.listFrames.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listFrames.currentRowChanged.connect(self._on_frame_selected)
        left_col.addWidget(self.listFrames)

        # Frame management bar
        f_bar = QHBoxLayout()
        bAddFiles = QPushButton("➕ Фото / GIF / .spr")
        bAddFiles.setProperty("accent", "sparta")
        bAddFiles.setToolTip("Добавить 1 или сразу 20+ фото карт, PNG-иконок, Sprite Sheet, GIF или кадры из .spr")
        bAddFiles.clicked.connect(self._add_build_images)
        bAddFolder = QPushButton("📂 Папка карт")
        bAddFolder.setToolTip("Загрузить сразу всю папку со скриншотами карт (de_dust2.jpg, de_inferno.png, ...)")
        bAddFolder.clicked.connect(self._add_folder_images)
        bImportVid = QPushButton("🎞 Видео → .spr")
        bImportVid.setToolTip("Извлечь 8–24 кадра из короткого видео (MP4 / WMV / AVI / WebM / GIF) прямо в спрайт!")
        bImportVid.clicked.connect(self._import_video_to_sprite)
        bRepFrame = QPushButton("🔄 Заменить")
        bRepFrame.clicked.connect(self._replace_current_frame)
        bMoveL = QPushButton("◀")
        bMoveL.setMaximumWidth(28)
        bMoveL.setToolTip("Переместить кадр влево")
        bMoveL.clicked.connect(lambda: self._move_frame(-1))
        bMoveR = QPushButton("▶")
        bMoveR.setMaximumWidth(28)
        bMoveR.setToolTip("Переместить кадр вправо")
        bMoveR.clicked.connect(lambda: self._move_frame(1))
        bDelFrame = QPushButton("🗑")
        bDelFrame.setMaximumWidth(32)
        bDelFrame.setToolTip("Удалить выбранный кадр")
        bDelFrame.clicked.connect(self._delete_current_frame)
        bClear = QPushButton("Очистить")
        bClear.clicked.connect(self._clear_build_images)
        for bw in (bAddFiles, bAddFolder, bImportVid, bRepFrame, bMoveL, bMoveR, bDelFrame, bClear):
            f_bar.addWidget(bw)
        left_col.addLayout(f_bar)

        mid.addLayout(left_col, 3)

        # ---------------- RIGHT: 4 Super-Simple Beginner Tool Tabs ----------------
        self.sprTabs = QTabWidget()
        self.sprTabs.setMinimumWidth(445)
        self.sprTabs.setUsesScrollButtons(False)
        self.sprTabs.setStyleSheet("QTabBar::tab { font-weight: normal; padding: 6px 10px; }")

        # --- Tab 0: Map Cards & From-Scratch Text ---
        tab_cards = QWidget()
        cl = QVBoxLayout(tab_cards)

        gb_map = QGroupBox("🗺️ Оформление фото карт (Map Preview)")
        mf = QFormLayout(gb_map)
        self.cbCardStyle = QComboBox()
        for sk, scfg in MAP_CARD_STYLES.items():
            self.cbCardStyle.addItem(scfg["name_ru"], sk)
        mf.addRow("Стиль рамки:", self.cbCardStyle)

        self.edFrameLabel = QLineEdit()
        self.edFrameLabel.setPlaceholderText("DE_DUST2 (берётся из имени файла)")
        self.edFrameLabel.editingFinished.connect(self._update_cur_frame_label)
        mf.addRow("Подпись кадра:", self.edFrameLabel)

        self.edMapTag = QLineEdit("CS-SPARTA.COM")
        self.edMapTag.setPlaceholderText("Необязательно: тег сервера в углу")
        mf.addRow("Тег в углу:", self.edMapTag)

        row_mc = QHBoxLayout()
        bStyleOne = QPushButton("Оформить этот кадр")
        bStyleOne.clicked.connect(lambda: self._apply_map_card_style(apply_all=False))
        bStyleAll = QPushButton("✨ Оформить ВСЕ кадры!")
        bStyleAll.setProperty("accent", "sparta")
        bStyleAll.setToolTip("Красиво подписать и оформить все добавленные фото карт в едином стиле за 1 клик!")
        bStyleAll.clicked.connect(lambda: self._apply_map_card_style(apply_all=True))
        row_mc.addWidget(bStyleOne)
        row_mc.addWidget(bStyleAll)
        mf.addRow(row_mc)
        cl.addWidget(gb_map)

        gb_txt = QGroupBox("✏️ Создать кадр с текстом с нуля (без Photoshop)")
        tf = QFormLayout(gb_txt)
        self.edNewText = QLineEdit("VIP • SPARTA")
        self.edNewText.setPlaceholderText("Текст для спрайта (например VIP, ADMIN, HEADSHOT!)")
        tf.addRow("Текст:", self.edNewText)

        self.cbNewTextStyle = QComboBox()
        for k, lbl in [("metallic", "Металл / Золото"), ("glow", "Неон / Свечение"), ("relief", "Объёмный рельеф"), ("normal", "Чёткий + обводка")]:
            self.cbNewTextStyle.addItem(lbl, k)
        tf.addRow("Стиль:", self.cbNewTextStyle)

        tc_row = QHBoxLayout()
        self.btnSprTextCol = QPushButton("#F5C542")
        self.btnSprTextCol.clicked.connect(self._pick_text_color)
        self.chkSprTextBg = QCheckBox("Плашка-фон")
        tc_row.addWidget(self.btnSprTextCol)
        tc_row.addWidget(self.chkSprTextBg)
        tf.addRow("Цвет:", tc_row)

        bAddTextFrame = QPushButton("➕ Создать и добавить текстовый кадр")
        bAddTextFrame.setProperty("accent", "ok")
        bAddTextFrame.clicked.connect(self._create_text_frame)
        tf.addRow(bAddTextFrame)
        cl.addWidget(gb_txt)

        gb_ranks = QGroupBox("🏅 Генератор пака Званий / Killstreak (8–15 кадров за 1 клик!)")
        rf = QHBoxLayout(gb_ranks)
        self.cbRankTpl = QComboBox()
        for rk_k, rk_cfg in RANK_PACK_TEMPLATES.items():
            self.cbRankTpl.addItem(rk_cfg["name_ru"], rk_k)
        bGenRanks = QPushButton("✨ Собрать пак!")
        bGenRanks.setProperty("accent", "sparta")
        bGenRanks.clicked.connect(self._generate_rank_pack)
        rf.addWidget(self.cbRankTpl, 1); rf.addWidget(bGenRanks)
        cl.addWidget(gb_ranks)
        cl.addStretch(1)
        self.sprTabs.addTab(tab_cards, "Карты / Текст")

        # --- Tab 1: Background Removal + Feature 1 (Sprite Sheet Slicer) + Auto-Crop ---
        tab_cut = QWidget()
        fl = QVBoxLayout(tab_cut)

        gb_bg = QGroupBox("✂ Убрать фон в 1 клик (прозрачность без синей каймы)")
        bf_bg = QFormLayout(gb_bg)
        self.cbBgMode = QComboBox()
        for mk, mlbl in SPRITE_BG_MODES.items():
            self.cbBgMode.addItem(mlbl, mk)
        bf_bg.addRow("Способ:", self.cbBgMode)

        tol_row = QHBoxLayout()
        self.slBgTol = QSlider(Qt.Orientation.Horizontal)
        self.slBgTol.setRange(5, 110)
        self.slBgTol.setValue(38)
        self.lblBgTol = QLabel("38")
        self.slBgTol.valueChanged.connect(lambda v: self.lblBgTol.setText(str(v)))
        tol_row.addWidget(self.slBgTol, 1)
        tol_row.addWidget(self.lblBgTol)
        bf_bg.addRow("Сила вырезки:", tol_row)

        bg_btns = QHBoxLayout()
        bRemBgOne = QPushButton("✂ Убрать фон (кадр)")
        bRemBgOne.setProperty("accent", "sparta")
        bRemBgOne.clicked.connect(lambda: self._run_remove_bg(apply_all=False))
        bRemBgAll = QPushButton("Для ВСЕХ")
        bRemBgAll.clicked.connect(lambda: self._run_remove_bg(apply_all=True))
        bRevertOrig = QPushButton("↩ Оригинал")
        bRevertOrig.setToolTip("Вернуть исходную нетронутую картинку этого кадра")
        bRevertOrig.clicked.connect(self._revert_current_frame)
        bg_btns.addWidget(bRemBgOne)
        bg_btns.addWidget(bRemBgAll)
        bg_btns.addWidget(bRevertOrig)
        bf_bg.addRow(bg_btns)
        fl.addWidget(gb_bg)

        gb_sheet = QGroupBox("⊞ Нарезка Sprite Sheet (Сетка → Кадры)")
        sf_l = QFormLayout(gb_sheet)
        self.cbSheetPreset = QComboBox()
        for lbl_s, sc, sr in SPRITESHEET_PRESETS:
            self.cbSheetPreset.addItem(lbl_s, (sc, sr))
        self.cbSheetPreset.currentIndexChanged.connect(self._on_sheet_preset_changed)
        sf_l.addRow("Шаблон сетки:", self.cbSheetPreset)

        grid_rc = QHBoxLayout()
        self.spGridCols = QSpinBox(); self.spGridCols.setRange(1, 32); self.spGridCols.setValue(4); self.spGridCols.setPrefix("Кол: ")
        self.spGridRows = QSpinBox(); self.spGridRows.setRange(1, 32); self.spGridRows.setValue(4); self.spGridRows.setPrefix("Стр: ")
        self.spGridPad = QSpinBox(); self.spGridPad.setRange(0, 16); self.spGridPad.setValue(0); self.spGridPad.setPrefix("Отст: ")
        self.spGridCols.valueChanged.connect(lambda: self._render_preview())
        self.spGridRows.valueChanged.connect(lambda: self._render_preview())
        self.spGridPad.valueChanged.connect(lambda: self._render_preview())
        grid_rc.addWidget(self.spGridCols); grid_rc.addWidget(self.spGridRows); grid_rc.addWidget(self.spGridPad)
        sf_l.addRow("Размеры:", grid_rc)

        grid_chk = QHBoxLayout()
        self.chkShowGrid = QCheckBox("Показать сетку на превью")
        self.chkShowGrid.setToolTip("Рисует линии разреза и номера кадров прямо поверх картинки")
        self.chkShowGrid.toggled.connect(lambda: self._render_preview())
        self.chkSkipEmpty = QCheckBox("Пропустить пустые")
        self.chkSkipEmpty.setChecked(True)
        grid_chk.addWidget(self.chkShowGrid); grid_chk.addWidget(self.chkSkipEmpty)
        sf_l.addRow(grid_chk)

        bSliceSheet = QPushButton("✂ Разрезать сетку в кадры анимации!")
        bSliceSheet.setProperty("accent", "ok")
        bSliceSheet.setMinimumHeight(32)
        bSliceSheet.clicked.connect(self._slice_current_spritesheet)
        sf_l.addRow(bSliceSheet)
        fl.addWidget(gb_sheet)

        bAutoCrop = QPushButton("📐 Авто-обрезка пустых полей всех кадров (Auto-Crop)")
        bAutoCrop.setToolTip("Обрезает лишнюю пустую рамку вокруг иконки — спрайт становится чётче без потери плавности анимации!")
        bAutoCrop.clicked.connect(self._autocrop_all_frames)
        fl.addWidget(bAutoCrop)

        gb_man = QGroupBox("✏ Ручная доводка мышкой на превью + Поворот")
        ml = QVBoxLayout(gb_man)
        mr1 = QHBoxLayout()
        self.cbTouchTool = QComboBox()
        self.cbTouchTool.addItem("🔍 Обычный просмотр", "none")
        self.cbTouchTool.addItem("✂ Волшебная палочка (клик по фону)", "wand")
        self.cbTouchTool.addItem("🧽 Ластик (стирать лишнее мышкой)", "eraser")
        self.spEraserRad = QSpinBox(); self.spEraserRad.setRange(2, 32); self.spEraserRad.setValue(8); self.spEraserRad.setPrefix("R: "); self.spEraserRad.setSuffix("px")
        mr1.addWidget(self.cbTouchTool, 2); mr1.addWidget(self.spEraserRad, 1)
        ml.addLayout(mr1)

        mr2 = QHBoxLayout()
        bRot90 = QPushButton("↻ Повернуть 90°")
        bRot90.clicked.connect(lambda: self._transform_cur_frame("rot90"))
        bFlipH = QPushButton("⇄ Отразить")
        bFlipH.clicked.connect(lambda: self._transform_cur_frame("flip_h"))
        bUndoTouch = QPushButton("↶ Отменить штрих")
        bUndoTouch.clicked.connect(self._undo_touchup)
        mr2.addWidget(bRot90); mr2.addWidget(bFlipH); mr2.addWidget(bUndoTouch)
        ml.addLayout(mr2)
        fl.addWidget(gb_man)
        fl.addStretch(1)
        self.sprTabs.addTab(tab_cut, "Фон / Сетка")

        # --- Tab 2: Feature 3 (Recolor & Color Grading) + 6-Effect Animation Generator ---
        tab_fx = QWidget()
        fx_l = QVBoxLayout(tab_fx)

        gb_col = QGroupBox("🎨 Перекраска готового спрайта (.spr) в 1 клик")
        cf = QVBoxLayout(gb_col)
        col_grid = QGridLayout()
        col_grid.setSpacing(4)
        for p_idx, (rk, rcfg) in enumerate(SPRITE_RECOLOR_PRESETS.items()):
            bc = QPushButton(rcfg["name_ru"])
            bc.setToolTip(f"Перекрасить все кадры спрайта в «{rcfg['name_ru']}» ({rcfg['hex']})")
            bc.setStyleSheet(f"QPushButton {{ border-left: 4px solid {rcfg['hex']}; }}")
            bc.clicked.connect(lambda _=False, k=rk: self._apply_recolor_preset(k))
            col_grid.addWidget(bc, p_idx // 3, p_idx % 3)
        cf.addLayout(col_grid)

        col_form = QFormLayout()
        self.slHue = QSlider(Qt.Orientation.Horizontal); self.slHue.setRange(-180, 180); self.slHue.setValue(0)
        self.lblHue = QLabel("0°")
        self.slHue.valueChanged.connect(lambda v: (self.lblHue.setText(f"{v:+d}°"), self._render_preview()))
        r_h = QHBoxLayout(); r_h.addWidget(self.slHue, 1); r_h.addWidget(self.lblHue)
        col_form.addRow("Оттенок (Hue):", r_h)

        self.slSat = QSlider(Qt.Orientation.Horizontal); self.slSat.setRange(0, 220); self.slSat.setValue(100)
        self.lblSat = QLabel("100%")
        self.slSat.valueChanged.connect(lambda v: (self.lblSat.setText(f"{v}%"), self._render_preview()))
        r_s = QHBoxLayout(); r_s.addWidget(self.slSat, 1); r_s.addWidget(self.lblSat)
        col_form.addRow("Насыщенность:", r_s)

        self.slBri = QSlider(Qt.Orientation.Horizontal); self.slBri.setRange(40, 180); self.slBri.setValue(100)
        self.lblBri = QLabel("100%")
        self.slBri.valueChanged.connect(lambda v: (self.lblBri.setText(f"{v}%"), self._render_preview()))
        r_b = QHBoxLayout(); r_b.addWidget(self.slBri, 1); r_b.addWidget(self.lblBri)
        col_form.addRow("Яркость:", r_b)

        self.slCon = QSlider(Qt.Orientation.Horizontal); self.slCon.setRange(50, 180); self.slCon.setValue(100)
        self.lblCon = QLabel("100%")
        self.slCon.valueChanged.connect(lambda v: (self.lblCon.setText(f"{v}%"), self._render_preview()))
        r_c = QHBoxLayout(); r_c.addWidget(self.slCon, 1); r_c.addWidget(self.lblCon)
        col_form.addRow("Контраст:", r_c)
        cf.addLayout(col_form)

        col_btns = QHBoxLayout()
        bColOne = QPushButton("Применить (кадр)")
        bColOne.clicked.connect(lambda: self._commit_recolor(apply_all=False))
        bColAll = QPushButton("✨ Ко ВСЕМ кадрам")
        bColAll.setProperty("accent", "sparta")
        bColAll.clicked.connect(lambda: self._commit_recolor(apply_all=True))
        bColRst = QPushButton("↩ Сброс")
        bColRst.clicked.connect(self._reset_recolor_controls)
        col_btns.addWidget(bColOne); col_btns.addWidget(bColAll); col_btns.addWidget(bColRst)
        cf.addLayout(col_btns)
        fx_l.addWidget(gb_col)

        gb_anim = QGroupBox("🎬 Сделать анимированный спрайт из 1 картинки!")
        af = QFormLayout(gb_anim)
        self.cbAnimFx = QComboBox()
        for ek, ecfg in SPRITE_ANIM_EFFECTS.items():
            self.cbAnimFx.addItem(ecfg["name_ru"], ek)
        self.cbAnimFx.currentIndexChanged.connect(self._update_anim_desc)
        af.addRow("Эффект:", self.cbAnimFx)

        self.lblAnimDesc = QLabel(SPRITE_ANIM_EFFECTS["pulse_glow"]["desc_ru"])
        self.lblAnimDesc.setWordWrap(True)
        self.lblAnimDesc.setStyleSheet("color: #A5B4C9; font-size: 11px;")
        af.addRow(self.lblAnimDesc)

        self.spAnimFrames = QSpinBox()
        self.spAnimFrames.setRange(6, 24)
        self.spAnimFrames.setValue(12)
        self.spAnimFrames.setSuffix(" кадров")
        af.addRow("Плавность:", self.spAnimFrames)

        bGenAnim = QPushButton("✨ Сгенерировать анимацию из текущего кадра!")
        bGenAnim.setProperty("accent", "ok")
        bGenAnim.setMinimumHeight(32)
        bGenAnim.clicked.connect(self._generate_animation_from_current)
        af.addRow(bGenAnim)
        fx_l.addWidget(gb_anim)
        fx_l.addStretch(1)
        self.sprTabs.addTab(tab_fx, "Цвет / Аним.")

        # --- Tab 3: Feature 2 (3D -> 360°), Feature 4 (Origin + 3D Head Preview) & Export ---
        tab_cfg_scroll = QtWidgets.QScrollArea()
        tab_cfg_scroll.setWidgetResizable(True)
        tab_cfg_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        tab_cfg = QWidget()
        cfg_l = QVBoxLayout(tab_cfg)
        cfg_l.setSpacing(6)

        gb_3d = QGroupBox("📸 3D-модель → вращающийся 360° спрайт")
        f3d = QFormLayout(gb_3d)
        self.cb360Count = QComboBox()
        for cnt, lbl3 in [
            (12, "12 кадров — 360° вращение (оптимум CS 1.6)"),
            (16, "16 кадров — 360° супер-плавное"),
            (8, "8 кадров — 360° минимальный вес"),
            (1, "1 кадр — текущий ракурс из 3D-окна"),
        ]:
            self.cb360Count.addItem(lbl3, cnt)
        f3d.addRow("Режим съёмки:", self.cb360Count)

        p3d_row = QHBoxLayout()
        self.sp360Pitch = QSpinBox(); self.sp360Pitch.setRange(-45, 60); self.sp360Pitch.setValue(15); self.sp360Pitch.setSuffix("°")
        self.chk360Crop = QCheckBox("Авто-обрезка полей"); self.chk360Crop.setChecked(True)
        p3d_row.addWidget(self.sp360Pitch); p3d_row.addWidget(self.chk360Crop, 1)
        f3d.addRow("Наклон камеры:", p3d_row)

        bCap360 = QPushButton("📸 Снять открытую 3D-модель в спрайт!")
        bCap360.setProperty("accent", "sparta")
        bCap360.setMinimumHeight(32)
        bCap360.clicked.connect(self._capture_3d_turntable_sprite)
        f3d.addRow(bCap360)
        cfg_l.addWidget(gb_3d)

        gb_org = QGroupBox("🎯 Точка привязки (Origin) и 3D-примерка над игроком")
        fo = QFormLayout(gb_org)
        self.cbOriginMode = QComboBox()
        for ok_k, ok_lbl in SPRITE_ORIGIN_PRESETS.items():
            self.cbOriginMode.addItem(ok_lbl, ok_k)
        self.cbOriginMode.currentIndexChanged.connect(lambda: self._render_preview())
        fo.addRow("Привязка:", self.cbOriginMode)

        off_row = QHBoxLayout()
        self.spOrigX = QSpinBox(); self.spOrigX.setRange(-256, 256); self.spOrigX.setValue(0); self.spOrigX.setPrefix("X: ")
        self.spOrigY = QSpinBox(); self.spOrigY.setRange(-256, 256); self.spOrigY.setValue(0); self.spOrigY.setPrefix("Y: ")
        self.spOrigX.valueChanged.connect(lambda: self._render_preview())
        self.spOrigY.valueChanged.connect(lambda: self._render_preview())
        off_row.addWidget(self.spOrigX); off_row.addWidget(self.spOrigY)
        fo.addRow("Сдвиг (px):", off_row)

        pv3d_row = QHBoxLayout()
        self.sp3dHeight = QSpinBox(); self.sp3dHeight.setRange(-40, 80); self.sp3dHeight.setValue(8); self.sp3dHeight.setPrefix("Выс: "); self.sp3dHeight.setSuffix("u")
        self.sp3dScale = QDoubleSpinBox(); self.sp3dScale.setRange(0.05, 1.50); self.sp3dScale.setSingleStep(0.05); self.sp3dScale.setValue(0.22); self.sp3dScale.setPrefix("Масш: ")
        pv3d_row.addWidget(self.sp3dHeight); pv3d_row.addWidget(self.sp3dScale)
        fo.addRow("В 3D-окне:", pv3d_row)

        pv3d_btns = QHBoxLayout()
        bTry3d = QPushButton("👁 Примерить в 3D над игроком")
        bTry3d.setProperty("accent", "ok")
        bTry3d.setToolTip("Показать текущий спрайт (с анимацией!) прямо над головой открытого игрока в 3D-окне!")
        bTry3d.clicked.connect(self._preview_in_3d_viewport)
        bHide3d = QPushButton("✖ Скрыть из 3D")
        bHide3d.clicked.connect(self._clear_3d_viewport_preview)
        pv3d_btns.addWidget(bTry3d, 2); pv3d_btns.addWidget(bHide3d, 1)
        fo.addRow(pv3d_btns)
        cfg_l.addWidget(gb_org)

        gb_fmt = QGroupBox("⚙️ Параметры CS 1.6 (.spr) и экспорт")
        bf = QFormLayout(gb_fmt)

        self.cbQuickSize = QComboBox()
        for sw, sh, slbl in [
            (256, 160, "256×160 (Фото карт 16:10)"),
            (320, 192, "320×192 (HD фото карт)"),
            (256, 128, "256×128 (Баннер / HUD)"),
            (128, 128, "128×128 (Иконка VIP / Ранг / 360°)"),
            (64, 64, "64×64 (Мини-иконка / Прицел)"),
            (256, 256, "256×256 (Крупный квадрат)"),
        ]:
            self.cbQuickSize.addItem(slbl, (sw, sh))
        self.cbQuickSize.currentIndexChanged.connect(self._on_quick_size_changed)
        bf.addRow("Размер:", self.cbQuickSize)

        dim_row = QHBoxLayout()
        self.spSprW = QSpinBox(); self.spSprW.setRange(16, 512); self.spSprW.setSingleStep(8); self.spSprW.setValue(256); self.spSprW.setSuffix(" px")
        self.spSprH = QSpinBox(); self.spSprH.setRange(16, 512); self.spSprH.setSingleStep(8); self.spSprH.setValue(160); self.spSprH.setSuffix(" px")
        self.spSprW.valueChanged.connect(self._on_settings_changed)
        self.spSprH.valueChanged.connect(self._on_settings_changed)
        dim_row.addWidget(self.spSprW); dim_row.addWidget(QLabel("×")); dim_row.addWidget(self.spSprH)
        bf.addRow("Точный:", dim_row)

        self.cbFitMode = QComboBox()
        self.cbFitMode.addItem("Умная обрезка (без сплющивания)", "cover")
        self.cbFitMode.addItem("Вписать целиком (с полями)", "contain")
        self.cbFitMode.addItem("Растянуть точно", "stretch")
        self.cbFitMode.currentIndexChanged.connect(self._on_settings_changed)
        bf.addRow("Подгонка:", self.cbFitMode)

        self.cbSprFmt = QComboBox()
        for k, v in SPR_FORMATS.items():
            self.cbSprFmt.addItem(v, k)
        self.cbSprFmt.currentIndexChanged.connect(self._on_settings_changed)
        bf.addRow("Формат:", self.cbSprFmt)

        self.cbSprType = QComboBox()
        for k, v in SPR_TYPES.items():
            self.cbSprType.addItem(v, k)
        self.cbSprType.setCurrentIndex(2)
        bf.addRow("Поворот:", self.cbSprType)

        self.chkSprDither = QCheckBox("Сглаживание градиентов (дитеринг)")
        self.chkSprDither.setChecked(True)
        self.chkSprDither.toggled.connect(self._on_settings_changed)
        bf.addRow(self.chkSprDither)

        ex_r1 = QHBoxLayout()
        bExpPng = QPushButton("PNG-кадры...")
        bExpPng.clicked.connect(self._export_frames)
        bExpGif = QPushButton("GIF...")
        bExpGif.clicked.connect(self._export_gif)
        bCopyIni = QPushButton("📋 .ini / AMXX")
        bCopyIni.setToolTip("Скопировать таблицу «0 = de_dust2, 1 = de_inferno, ...» для MapChooser / AMXX")
        bCopyIni.clicked.connect(self._copy_server_manifest)
        ex_r1.addWidget(bExpPng); ex_r1.addWidget(bExpGif); ex_r1.addWidget(bCopyIni)
        bf.addRow(ex_r1)
        cfg_l.addWidget(gb_fmt)

        self.lblHealth = QLabel("✅ Готов к сборке спрайта CS 1.6")
        self.lblHealth.setWordWrap(True)
        self.lblHealth.setStyleSheet("color: #5CE69A; font-weight: 600;")
        cfg_l.addWidget(self.lblHealth)
        cfg_l.addStretch(1)
        tab_cfg_scroll.setWidget(tab_cfg)
        self.sprTabs.addTab(tab_cfg_scroll, "3D / Экспорт")

        mid.addWidget(self.sprTabs, 2)
        lay.addLayout(mid, 1)

        # Always-visible bottom action bar
        bot = QHBoxLayout()
        bOpen = QPushButton("📂 Открыть .spr")
        bOpen.clicked.connect(self._open_spr)
        bSteam = QPushButton("📁 Steam sprites/")
        bSteam.clicked.connect(self._open_steam_spr)
        bSprAmxx = QPushButton("🔌 Плагин AMXX (.sma)")
        bSprAmxx.setToolTip("Сгенерировать и скомпилировать готовый плагин AMXX 1.10 + ReAPI под этот спрайт!")
        bSprAmxx.clicked.connect(self._open_sprite_amxx_dlg)
        bSaveSpr = QPushButton("💾 Сохранить готовый .spr...")
        bSaveSpr.setMinimumHeight(38)
        bSaveSpr.setProperty("accent", "ok")
        bSaveSpr.clicked.connect(self._build_spr)
        bClose = QPushButton("Закрыть")
        bClose.setMinimumHeight(36)
        bClose.clicked.connect(self.accept)
        bot.addWidget(bOpen)
        bot.addWidget(bSteam)
        bot.addWidget(bSprAmxx)
        bot.addStretch(1)
        bot.addWidget(bSaveSpr)
        bot.addWidget(bClose)
        lay.addLayout(bot)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_anim_tick)
        self._playing = False
        self._apply_usecase_preset("map_preview")

    def done(self, r: int) -> None:
        self._playing = False
        if hasattr(self, "_timer") and self._timer is not None:
            self._timer.stop()
        super().done(r)

    # --- Drag & Drop files or folders straight into Sprite Studio ---
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self._ingest_paths(paths)

    def _apply_usecase_preset(self, key: str) -> None:
        cfg = SPRITE_USECASE_PRESETS.get(key, SPRITE_USECASE_PRESETS["map_preview"])
        for pk, btn in self._preset_btns.items():
            btn.setProperty("accent", "sparta" if pk == key else "")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.lblPresetHint.setText(f"{cfg['name_ru']} — {cfg['hint_ru']}")
        self.spSprW.blockSignals(True); self.spSprW.setValue(int(cfg["width"])); self.spSprW.blockSignals(False)
        self.spSprH.blockSignals(True); self.spSprH.setValue(int(cfg["height"])); self.spSprH.blockSignals(False)
        for i in range(self.cbSprType.count()):
            if self.cbSprType.itemData(i) == cfg["spr_type"]:
                self.cbSprType.setCurrentIndex(i); break
        for i in range(self.cbSprFmt.count()):
            if self.cbSprFmt.itemData(i) == cfg["tex_format"]:
                self.cbSprFmt.setCurrentIndex(i); break
        for i in range(self.cbFitMode.count()):
            if self.cbFitMode.itemData(i) == cfg["fit_mode"]:
                self.cbFitMode.setCurrentIndex(i); break
        for i in range(self.cbPrevBg.count()):
            if self.cbPrevBg.itemData(i) == cfg["preview_bg"]:
                self.cbPrevBg.setCurrentIndex(i); break
        self.chkSprDither.setChecked(bool(cfg["dither"]))
        want_orig = "bottom" if key == "head_icon" else "center"
        for i in range(self.cbOriginMode.count()):
            if self.cbOriginMode.itemData(i) == want_orig:
                self.cbOriginMode.setCurrentIndex(i); break
        if key == "map_preview":
            self.sprTabs.setCurrentIndex(0)
            self._last_spr_name = "sparta_maps.spr"
        elif key in ("head_icon", "glow_fx"):
            self.sprTabs.setCurrentIndex(1)
            self._last_spr_name = "sparta_vip.spr" if key == "head_icon" else "sparta_fx.spr"
        elif key == "wall_banner":
            self.sprTabs.setCurrentIndex(0)
            self._last_spr_name = "sparta_banner.spr"
        else:
            self._last_spr_name = "sparta_ranks.spr"
        self._on_settings_changed()

    def _on_quick_size_changed(self) -> None:
        sz = self.cbQuickSize.currentData()
        if sz:
            self.spSprW.blockSignals(True); self.spSprW.setValue(int(sz[0])); self.spSprW.blockSignals(False)
            self.spSprH.blockSignals(True); self.spSprH.setValue(int(sz[1])); self.spSprH.blockSignals(False)
            self._on_settings_changed()

    def _on_settings_changed(self) -> None:
        w, h = int(self.spSprW.value()), int(self.spSprH.value())
        n = len(self._frames)
        est_kb = max(1, (n * w * h + 850) // 1024)
        if n == 0:
            self.lblHealth.setStyleSheet("color: #9BAAC0;")
            self.lblHealth.setText(f"Размер: {w}×{h} px | Добавьте фото карт, PNG или GIF.")
        elif w > 512 or h > 512 or est_kb > 4096:
            self.lblHealth.setStyleSheet("color: #FFB84D; font-weight: 600;")
            self.lblHealth.setText(f"⚠️ Большой спрайт: {w}×{h} px × {n} кадров (~{est_kb} КБ). Рекомендуется ≤ 320 px.")
        else:
            self.lblHealth.setStyleSheet("color: #5CE69A; font-weight: 600;")
            self.lblHealth.setText(f"✅ Идеально для CS 1.6: {w}×{h} px | Кадров: {n} | Вес: ~{est_kb} КБ")
        self._render_preview()

    def _refresh_filmstrip(self, select_idx: int | None = None) -> None:
        self.listFrames.blockSignals(True)
        self.listFrames.clear()
        for idx, fr in enumerate(self._frames):
            thumb = _pil_to_qpixmap(fr["image"], 78, 52)
            lbl = fr.get("label") or f"#{idx}"
            short_lbl = f"#{idx} {lbl[:11]}"
            it = QListWidgetItem(QIcon(thumb), short_lbl)
            it.setToolTip(f"Кадр #{idx}: {lbl} ({fr['image'].width}×{fr['image'].height})")
            self.listFrames.addItem(it)
        self.listFrames.blockSignals(False)

        if self._frames:
            idx = self.cur_frame if select_idx is None else select_idx
            idx = max(0, min(len(self._frames) - 1, idx))
            self.cur_frame = idx
            self.listFrames.setCurrentRow(idx)
            self.edFrameLabel.setText(self._frames[idx].get("label", ""))
        else:
            self.cur_frame = 0
            self.edFrameLabel.setText("")
            self.lblSprPreview.clear()
            self.lblSprPreview.setText("Добавьте фото карт, PNG/GIF или откройте .spr")
        self._on_settings_changed()

    def _on_frame_selected(self, row: int) -> None:
        if 0 <= row < len(self._frames):
            self.cur_frame = row
            self.edFrameLabel.setText(self._frames[row].get("label", ""))
            self._render_preview()

    def _update_cur_frame_label(self) -> None:
        if 0 <= self.cur_frame < len(self._frames):
            new_l = self.edFrameLabel.text().strip()
            if new_l and new_l != self._frames[self.cur_frame].get("label"):
                self._frames[self.cur_frame]["label"] = new_l
                it = self.listFrames.item(self.cur_frame)
                if it is not None:
                    it.setText(f"#{self.cur_frame} {new_l[:11]}")

    def _has_active_color_sliders(self) -> bool:
        return (
            self.slHue.value() != 0
            or self.slSat.value() != 100
            or self.slBri.value() != 100
            or self.slCon.value() != 100
            or (self._recolor_tint_hex is not None and self._recolor_tint_strength > 0.005)
        )

    def _apply_live_color_to_img(self, im):
        if not self._has_active_color_sliders():
            return im
        return recolor_sprite_frame(
            im,
            hue_shift_deg=float(self.slHue.value()),
            sat_mul=self.slSat.value() / 100.0,
            bright_mul=self.slBri.value() / 100.0,
            contrast_mul=self.slCon.value() / 100.0,
            tint_hex=self._recolor_tint_hex,
            tint_strength=self._recolor_tint_strength,
        )

    def _render_preview(self) -> None:
        if not self._frames:
            self.lblSprInfo.setText("Кадров: 0")
            return
        idx = max(0, min(len(self._frames) - 1, self.cur_frame))
        fr = self._frames[idx]
        im = self._apply_live_color_to_img(fr["image"])
        fmt = int(self.cbSprFmt.currentData() if self.cbSprFmt.currentData() is not None else 3)
        w = int(self.spSprW.value())
        h = int(self.spSprH.value())
        fit_m = str(self.cbFitMode.currentData() or "cover")

        if self.chkSim256.isChecked():
            im_disp = simulate_goldsrc_spr_frame(
                im, tex_format=fmt, width=w, height=h, fit_mode=fit_m, dither=self.chkSprDither.isChecked()
            )
        else:
            im_disp = im

        bg_m = str(self.cbPrevBg.currentData() or "checker")
        zoom = float(self.cbPrevZoom.currentData() or 0.0)
        cw = max(360, self.lblSprPreview.width() - 6)
        ch = max(260, self.lblSprPreview.height() - 6)
        grid_ov = (
            (int(self.spGridCols.value()), int(self.spGridRows.value()), int(self.spGridPad.value()))
            if self.chkShowGrid.isChecked()
            else None
        )
        comp = compose_sprite_preview_on_bg(
            im_disp,
            bg_mode=bg_m,
            tex_format=fmt,
            canvas_w=cw,
            canvas_h=ch,
            zoom=zoom,
            show_origin=self.chkShowOrigin.isChecked(),
            origin_mode=str(self.cbOriginMode.currentData() or "center"),
            origin_offset_xy=(int(self.spOrigX.value()), int(self.spOrigY.value())),
            grid_overlay=grid_ov,
        )
        # Track displayed sprite bounds for pixel-exact Magic Wand / Eraser touch-up
        from PIL import ImageOps as _ImageOps
        if zoom > 0.05:
            dw = max(4, int(round(im_disp.width * zoom)))
            dh = max(4, int(round(im_disp.height * zoom)))
            if dw > cw - 8 or dh > ch - 8:
                sc = min((cw - 8) / float(dw), (ch - 8) / float(dh))
                dw, dh = max(4, int(round(dw * sc))), max(4, int(round(dh * sc)))
        else:
            fitted_sz = _ImageOps.contain(im_disp, (cw - 24, ch - 24)).size
            dw, dh = fitted_sz
        self.lblSprPreview.set_sprite_draw_rect((cw - dw) // 2, (ch - dh) // 2, dw, dh)
        self.lblSprPreview.setPixmap(_pil_to_qpixmap(comp, cw, ch))
        self.lblSprInfo.setText(
            f"Кадр #{idx} из {len(self._frames)} | {fr.get('label', '')} | Цель: {w}×{h} px"
        )

    def _ingest_paths(self, raw_paths: list[str], replace_existing: bool = False) -> None:
        expanded: list[Path] = []
        img_exts = {".png", ".jpg", ".jpeg", ".bmp", ".tga", ".webp", ".gif", ".spr"}
        for rp in raw_paths:
            p = Path(rp)
            if p.is_dir():
                for child in sorted(p.iterdir()):
                    if child.is_file() and child.suffix.lower() in img_exts:
                        expanded.append(child)
            elif p.is_file():
                expanded.append(p)
        if not expanded:
            return
        if replace_existing:
            self._frames.clear()

        added = 0
        for p in expanded:
            if p.suffix.lower() == ".spr":
                try:
                    sf = parse_spr(p)
                    self.spr = sf
                    self._last_spr_name = p.name
                    if replace_existing:
                        self.spSprW.blockSignals(True); self.spSprW.setValue(max(16, min(512, sf.width))); self.spSprW.blockSignals(False)
                        self.spSprH.blockSignals(True); self.spSprH.setValue(max(16, min(512, sf.height))); self.spSprH.blockSignals(False)
                        for i in range(self.cbSprType.count()):
                            if self.cbSprType.itemData(i) == sf.spr_type:
                                self.cbSprType.setCurrentIndex(i); break
                        for i in range(self.cbSprFmt.count()):
                            if self.cbSprFmt.itemData(i) == sf.tex_format:
                                self.cbSprFmt.setCurrentIndex(i); break
                    for fi in range(len(sf.frames)):
                        rgba = sf.frame_to_rgba(fi)
                        self._frames.append({"orig": rgba.copy(), "image": rgba, "label": f"{p.stem}_{fi}"})
                        added += 1
                except Exception as exc:
                    QMessageBox.warning(self, "Ошибка открытия SPR", f"{p.name}:\n{exc}")
            else:
                imgs = load_images_for_sprite([p])
                base_lbl = clean_map_label_from_filename(p.name)
                for k, im in enumerate(imgs):
                    lbl = base_lbl if len(imgs) == 1 else f"{base_lbl}_{k}"
                    self._frames.append({"orig": im.copy(), "image": im, "label": lbl})
                    added += 1

        if added:
            self._refresh_filmstrip(select_idx=0 if replace_existing else len(self._frames) - 1)

    def _open_spr_path(self, f: str) -> None:
        self._playing = False
        self._timer.stop()
        self.btnPlay.setText("▶ Играть")
        self._ingest_paths([f], replace_existing=True)
        if len(self._frames) > 1:
            self._playing = True
            self.btnPlay.setText("⏸ Пауза")
            self._timer.start(max(30, int(1000 / self.spFps.value())))

    def _open_spr(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Открыть GoldSrc Sprite (.spr) для правки", "", "GoldSrc Sprite (*.spr *.SPR);;All (*.*)")
        if f:
            self._open_spr_path(f)

    def _open_steam_spr(self) -> None:
        cs_m = discover_tools().get("cs16_models")
        init_d = str(Path(cs_m).parent / "sprites") if cs_m else ""
        f, _ = QFileDialog.getOpenFileName(self, "Выбрать спрайт CS 1.6", init_d, "GoldSrc Sprite (*.spr *.SPR)")
        if f:
            self._open_spr_path(f)

    def _add_build_images(self) -> None:
        fs, _ = QFileDialog.getOpenFileNames(
            self, "Выберите фото карт, PNG/JPG/GIF или .spr", "",
            "Images, GIF & SPR (*.png *.jpg *.jpeg *.bmp *.tga *.webp *.gif *.spr)",
        )
        if fs:
            self._ingest_paths(fs, replace_existing=False)

    def _add_folder_images(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите папку со скриншотами карт / иконками")
        if d:
            self._ingest_paths([d], replace_existing=False)

    def _replace_current_frame(self) -> None:
        if not (0 <= self.cur_frame < len(self._frames)):
            QMessageBox.information(self, "Замена кадра", "Сначала выберите кадр в ленте ниже.")
            return
        f, _ = QFileDialog.getOpenFileName(
            self, "Выберите новую картинку вместо текущего кадра", "",
            "Images (*.png *.jpg *.jpeg *.bmp *.tga *.webp)",
        )
        if not f:
            return
        imgs = load_images_for_sprite([f])
        if imgs:
            self._frames[self.cur_frame] = {
                "orig": imgs[0].copy(),
                "image": imgs[0],
                "label": clean_map_label_from_filename(f),
            }
            self._refresh_filmstrip(select_idx=self.cur_frame)

    def _move_frame(self, delta: int) -> None:
        i = self.cur_frame
        j = i + delta
        if 0 <= i < len(self._frames) and 0 <= j < len(self._frames):
            self._frames[i], self._frames[j] = self._frames[j], self._frames[i]
            self._refresh_filmstrip(select_idx=j)

    def _delete_current_frame(self) -> None:
        if 0 <= self.cur_frame < len(self._frames):
            self._frames.pop(self.cur_frame)
            self._refresh_filmstrip(select_idx=min(self.cur_frame, max(0, len(self._frames) - 1)))

    def _clear_build_images(self) -> None:
        self._playing = False
        self._timer.stop()
        self.btnPlay.setText("▶ Играть")
        self._frames.clear()
        self._refresh_filmstrip()

    # --- Map Cards & From-Scratch Text ---
    def _apply_map_card_style(self, apply_all: bool = False) -> None:
        if not self._frames:
            QMessageBox.information(self, "Оформление карт", "Сначала добавьте хотя бы одно фото карты (кнопка «➕ Фото» или «📂 Папка карт»).")
            return
        self._update_cur_frame_label()
        style_k = str(self.cbCardStyle.currentData() or "sparta_gold")
        tag = self.edMapTag.text().strip()
        w, h = int(self.spSprW.value()), int(self.spSprH.value())
        indices = list(range(len(self._frames))) if apply_all else [self.cur_frame]
        for idx in indices:
            fr = self._frames[idx]
            fr["image"] = style_map_preview_card(
                fr["orig"],
                map_label=fr.get("label", f"MAP_{idx}"),
                width=w,
                height=h,
                style_key=style_k,
                top_tag=tag,
            )
        self._refresh_filmstrip(select_idx=self.cur_frame)

    def _pick_text_color(self) -> None:
        c = QColorDialog.getColor(self._text_color, self, "Цвет текста спрайта")
        if c.isValid():
            self._text_color = c
            self.btnSprTextCol.setText(c.name().upper())

    def _create_text_frame(self) -> None:
        txt = self.edNewText.text().strip() or "SPARTA"
        w, h = int(self.spSprW.value()), int(self.spSprH.value())
        im = create_text_sprite_frame(
            txt,
            width=w,
            height=h,
            color_hex=self._text_color.name(),
            style=str(self.cbNewTextStyle.currentData() or "metallic"),
            bg_enabled=self.chkSprTextBg.isChecked(),
        )
        self._frames.append({"orig": im.copy(), "image": im, "label": clean_map_label_from_filename(txt)})
        self._refresh_filmstrip(select_idx=len(self._frames) - 1)

    # --- Background Removal & Built-In 6-Effect Animation Generator ---
    def _run_remove_bg(self, apply_all: bool = False) -> None:
        if not self._frames:
            QMessageBox.information(self, "Удаление фона", "Сначала добавьте изображение.")
            return
        mode = str(self.cbBgMode.currentData() or "auto_corner")
        tol = int(self.slBgTol.value())
        indices = list(range(len(self._frames))) if apply_all else [self.cur_frame]
        for idx in indices:
            fr = self._frames[idx]
            fr["image"] = remove_sprite_background(fr["orig"], mode=mode, tolerance=tol)
        # Switch transparency automatically to SPR_ALPHTEST or SPR_ADDITIVE if currently SPR_NORMAL
        if int(self.cbSprFmt.currentData() or 0) == 0:
            want_fmt = 1 if mode == "black_to_alpha" else 3
            for i in range(self.cbSprFmt.count()):
                if self.cbSprFmt.itemData(i) == want_fmt:
                    self.cbSprFmt.setCurrentIndex(i); break
        self._refresh_filmstrip(select_idx=self.cur_frame)

    def _revert_current_frame(self) -> None:
        if 0 <= self.cur_frame < len(self._frames):
            self._frames[self.cur_frame]["image"] = self._frames[self.cur_frame]["orig"].copy()
            self._refresh_filmstrip(select_idx=self.cur_frame)

    def _update_anim_desc(self) -> None:
        k = str(self.cbAnimFx.currentData() or "pulse_glow")
        self.lblAnimDesc.setText(SPRITE_ANIM_EFFECTS.get(k, {}).get("desc_ru", ""))

    def _generate_animation_from_current(self) -> None:
        if not self._frames:
            QMessageBox.information(self, "Генератор анимации", "Сначала добавьте картинку/логотип или создайте текстовый кадр!")
            return
        fr = self._frames[self.cur_frame]
        fx_k = str(self.cbAnimFx.currentData() or "pulse_glow")
        n_f = int(self.spAnimFrames.value())
        w, h = int(self.spSprW.value()), int(self.spSprH.value())
        fit_m = str(self.cbFitMode.currentData() or "contain")
        acc = (self._text_color.red(), self._text_color.green(), self._text_color.blue())
        anim_imgs = generate_animated_sprite_frames(
            fr["image"], effect_key=fx_k, num_frames=n_f, width=w, height=h, fit_mode=fit_m, accent_rgb=acc
        )
        base_lbl = fr.get("label", "anim")
        self._frames = [{"orig": im.copy(), "image": im, "label": f"{base_lbl}_{i:02d}"} for i, im in enumerate(anim_imgs)]
        self._refresh_filmstrip(select_idx=0)
        # Immediately play animation so user sees the smooth loop live!
        self._playing = True
        self.btnPlay.setText("⏸ Пауза")
        self._timer.start(max(30, int(1000 / self.spFps.value())))

    # --- v2.0.0 Feature 1: Sprite Sheet Slicer & Auto-Crop ---
    def _on_sheet_preset_changed(self) -> None:
        d = self.cbSheetPreset.currentData()
        if d:
            self.spGridCols.blockSignals(True); self.spGridCols.setValue(int(d[0])); self.spGridCols.blockSignals(False)
            self.spGridRows.blockSignals(True); self.spGridRows.setValue(int(d[1])); self.spGridRows.blockSignals(False)
            self._render_preview()

    def _slice_current_spritesheet(self) -> None:
        if not self._frames:
            QMessageBox.information(self, "Нарезка сетки", "Сначала добавьте картинку-сетку (Sprite Sheet) PNG/JPG.")
            return
        fr = self._frames[self.cur_frame]
        cols = int(self.spGridCols.value())
        rows = int(self.spGridRows.value())
        pad = int(self.spGridPad.value())
        skip_e = self.chkSkipEmpty.isChecked()
        try:
            tiles = slice_spritesheet_to_frames(fr["image"], cols=cols, rows=rows, skip_empty=skip_e, pad_px=pad)
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка нарезки сетки", str(exc))
            return
        base_lbl = fr.get("label", "sheet")
        self._frames = [{"orig": im.copy(), "image": im, "label": f"{base_lbl}_{i:02d}"} for i, im in enumerate(tiles)]
        self.chkShowGrid.blockSignals(True); self.chkShowGrid.setChecked(False); self.chkShowGrid.blockSignals(False)
        self._refresh_filmstrip(select_idx=0)
        if len(self._frames) > 1:
            self._playing = True
            self.btnPlay.setText("⏸ Пауза")
            self._timer.start(max(30, int(1000 / self.spFps.value())))

    def _autocrop_all_frames(self) -> None:
        if not self._frames:
            QMessageBox.information(self, "Авто-обрезка", "Сначала добавьте кадры.")
            return
        is_add = (int(self.cbSprFmt.currentData() or 0) == 1)
        cropped = autocrop_sprite_frames(
            [f["image"] for f in self._frames], padding_px=2, alpha_thresh=14, uniform_union=True, additive_black=is_add
        )
        for fr, cim in zip(self._frames, cropped):
            fr["image"] = cim
        self._refresh_filmstrip(select_idx=self.cur_frame)

    # --- v2.0.0 Feature 3: Batch Sprite Recolor & Color Grading ---
    def _reset_recolor_controls(self) -> None:
        self._recolor_tint_hex = None
        self._recolor_tint_strength = 0.0
        for sl, lbl, val, suf in [
            (self.slHue, self.lblHue, 0, "°"),
            (self.slSat, self.lblSat, 100, "%"),
            (self.slBri, self.lblBri, 100, "%"),
            (self.slCon, self.lblCon, 100, "%"),
        ]:
            sl.blockSignals(True); sl.setValue(val); sl.blockSignals(False)
            lbl.setText(f"{val}{suf}")
        self._render_preview()

    def _apply_recolor_preset(self, preset_key: str) -> None:
        if not self._frames:
            QMessageBox.information(self, "Перекраска спрайта", "Сначала добавьте кадры или откройте .spr!")
            return
        cfg = SPRITE_RECOLOR_PRESETS.get(preset_key)
        if not cfg:
            return
        for fr in self._frames:
            fr["image"] = recolor_sprite_frame(
                fr["orig"],
                sat_mul=float(cfg["sat"]),
                bright_mul=float(cfg["bright"]),
                tint_hex=str(cfg["hex"]),
                tint_strength=float(cfg["strength"]),
            )
        self._reset_recolor_controls()
        self._refresh_filmstrip(select_idx=self.cur_frame)

    def _commit_recolor(self, apply_all: bool = False) -> None:
        if not self._frames:
            QMessageBox.information(self, "Цветокоррекция", "Сначала добавьте кадры.")
            return
        indices = list(range(len(self._frames))) if apply_all else [self.cur_frame]
        for idx in indices:
            self._frames[idx]["image"] = self._apply_live_color_to_img(self._frames[idx]["image"])
        self._reset_recolor_controls()
        self._refresh_filmstrip(select_idx=self.cur_frame)

    # --- v2.0.0 Feature 2: 3D Model -> 360° Turntable Sprite ---
    def _capture_3d_turntable_sprite(self) -> None:
        if self.vp is None or self.vp.primary is None:
            QMessageBox.information(
                self,
                "3D → 360° спрайт",
                "Сначала откройте любую 3D-модель (.mdl, .glb, .fbx, .obj) в главном окне программы,\n"
                "а затем нажмите «📸 3D → 360°» — студия сама снимет 360° вращение с прозрачным фоном!",
            )
            return
        cnt = int(self.cb360Count.currentData() or 12)
        pitch = float(self.sp360Pitch.value())
        tw = int(self.spSprW.value())
        th = int(self.spSprH.value())
        # Default square 128x128 if still on wide map_preview size
        if tw == 256 and th == 160:
            tw, th = 128, 128
            self.spSprW.blockSignals(True); self.spSprW.setValue(128); self.spSprW.blockSignals(False)
            self.spSprH.blockSignals(True); self.spSprH.setValue(128); self.spSprH.blockSignals(False)
        try:
            frames = self.vp.capture_360_turntable_rgba(
                num_frames=cnt,
                pitch_deg=pitch,
                target_w=tw,
                target_h=th,
                auto_crop=self.chk360Crop.isChecked(),
                single_angle=(cnt <= 1),
            )
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка съёмки 3D → спрайт", str(exc))
            return

        stem = self.active_mdl.path.stem if self.active_mdl else "model3d"
        self._last_spr_name = f"{stem}_360.spr"
        self._frames = [{"orig": im.copy(), "image": im, "label": f"{stem}_{i:02d}"} for i, im in enumerate(frames)]
        # Auto-configure optimal CS 1.6 transparent billboard settings
        for i in range(self.cbSprFmt.count()):
            if self.cbSprFmt.itemData(i) == 3:
                self.cbSprFmt.setCurrentIndex(i); break
        for i in range(self.cbFitMode.count()):
            if self.cbFitMode.itemData(i) == "contain":
                self.cbFitMode.setCurrentIndex(i); break
        for i in range(self.cbOriginMode.count()):
            if self.cbOriginMode.itemData(i) == "bottom":
                self.cbOriginMode.setCurrentIndex(i); break
        self._refresh_filmstrip(select_idx=0)
        if len(self._frames) > 1:
            self._playing = True
            self.btnPlay.setText("⏸ Пауза")
            self._timer.start(max(30, int(1000 / self.spFps.value())))

    # --- v2.0.0 Feature 4: Live 3D Billboard Preview Above Player ---
    def _preview_in_3d_viewport(self) -> None:
        if self.vp is None:
            QMessageBox.information(self, "3D-примерка", "3D-вьюпорт недоступен в этом режиме.")
            return
        if not self._frames:
            QMessageBox.information(self, "3D-примерка", "Сначала добавьте хотя бы 1 кадр спрайта.")
            return
        imgs = [self._apply_live_color_to_img(f["image"]) for f in self._frames]
        self.vp.set_sprite_overlay(
            imgs,
            fps=float(self.spFps.value()),
            height_offset=float(self.sp3dHeight.value()),
            scale=float(self.sp3dScale.value()),
            origin_mode=str(self.cbOriginMode.currentData() or "bottom"),
            tex_format=int(self.cbSprFmt.currentData() if self.cbSprFmt.currentData() is not None else 3),
        )
        self.vp.repaint()
        self.lblHealth.setStyleSheet("color: #6CE5FF; font-weight: 600;")
        self.lblHealth.setText("👁 Спрайт отображается в главном 3D-окне! Отодвиньте или закройте диалог, чтобы покрутить игрока.")

    def _clear_3d_viewport_preview(self) -> None:
        if self.vp is not None:
            self.vp.clear_sprite_overlay()
        self._on_settings_changed()

    # --- v3.0.0 Features 6, 8, 9 inside Sprite Studio ---
    def _generate_rank_pack(self) -> None:
        tpl_k = str(self.cbRankTpl.currentData() or "killstreak")
        w, h = int(self.spSprW.value()), int(self.spSprH.value())
        if w == 256 and h == 160:
            w, h = 128, 128
            self.spSprW.blockSignals(True); self.spSprW.setValue(128); self.spSprW.blockSignals(False)
            self.spSprH.blockSignals(True); self.spSprH.setValue(128); self.spSprH.blockSignals(False)
        pairs = generate_rank_pack_frames(tpl_k, width=w, height=h)
        self._frames = [{"orig": im.copy(), "image": im, "label": lbl} for lbl, im in pairs]
        self._last_spr_name = f"sparta_{tpl_k}.spr"
        for i in range(self.cbSprFmt.count()):
            if self.cbSprFmt.itemData(i) == 3:
                self.cbSprFmt.setCurrentIndex(i); break
        for i in range(self.cbFitMode.count()):
            if self.cbFitMode.itemData(i) == "contain":
                self.cbFitMode.setCurrentIndex(i); break
        self._refresh_filmstrip(select_idx=0)

    def _import_video_to_sprite(self) -> None:
        f, _ = QFileDialog.getOpenFileName(
            self, "Выберите видео (MP4 / WMV / AVI / WebM / GIF) для спрайта", "",
            "Видео и анимации (*.mp4 *.wmv *.avi *.mov *.webm *.gif *.webp);;Все файлы (*.*)",
        )
        if not f:
            return
        n_f, ok = QInputDialog.getInt(self, "Видео → Анимированный спрайт", "Сколько кадров извлечь (6..24):", 12, 6, 24, 1)
        if not ok:
            return
        dur_s, ok2 = QInputDialog.getDouble(self, "Видео → Анимированный спрайт", "Длительность отрезка (сек от начала):", 3.0, 0.3, 30.0, 1)
        if not ok2:
            return
        w, h = int(self.spSprW.value()), int(self.spSprH.value())
        fit_m = str(self.cbFitMode.currentData() or "contain")

        def _done(frames_out) -> None:
            stem = Path(f).stem[:16]
            self._last_spr_name = f"{stem}.spr"
            self._frames = [{"orig": im.copy(), "image": im, "label": f"{stem}_{i:02d}"} for i, im in enumerate(frames_out)]
            self._refresh_filmstrip(select_idx=0)
            if len(self._frames) > 1:
                self._playing = True
                self.btnPlay.setText("⏸ Пауза")
                self._timer.start(max(30, int(1000 / self.spFps.value())))

        _run_dialog_async(
            self, f"Извлечение {n_f} кадров из {Path(f).name}...",
            extract_video_frames_for_sprite, _done, "Ошибка импорта видео",
            f, start_sec=0.0, end_sec=float(dur_s), num_frames=int(n_f),
            target_w=w, target_h=h, fit_mode=fit_m,
        )

    def _on_canvas_touchup(self, nx: float, ny: float, is_press: bool) -> None:
        tool = str(self.cbTouchTool.currentData() or "none")
        if tool == "none" or not (0 <= self.cur_frame < len(self._frames)):
            return
        fr = self._frames[self.cur_frame]
        im = fr["image"]
        px = int(round(nx * (im.width - 1)))
        py = int(round(ny * (im.height - 1)))
        if is_press:
            self._frame_undo_stack.append((self.cur_frame, im.copy()))
            if len(self._frame_undo_stack) > 20:
                self._frame_undo_stack.pop(0)
        if tool == "wand" and is_press:
            fr["image"] = magic_wand_erase_at(im, px, py, tolerance=int(self.slBgTol.value()))
            self._refresh_filmstrip(select_idx=self.cur_frame)
        elif tool == "eraser":
            fr["image"] = eraser_stroke_at(im, px, py, radius=int(self.spEraserRad.value()))
            self._render_preview()

    def _undo_touchup(self) -> None:
        if not self._frame_undo_stack:
            return
        f_idx, prev_im = self._frame_undo_stack.pop()
        if 0 <= f_idx < len(self._frames):
            self._frames[f_idx]["image"] = prev_im
            self._refresh_filmstrip(select_idx=f_idx)

    def _transform_cur_frame(self, op: str) -> None:
        if not (0 <= self.cur_frame < len(self._frames)):
            return
        fr = self._frames[self.cur_frame]
        self._frame_undo_stack.append((self.cur_frame, fr["image"].copy()))
        fr["image"] = rotate_or_flip_frame(fr["image"], op)
        self._refresh_filmstrip(select_idx=self.cur_frame)

    def _open_sprite_amxx_dlg(self) -> None:
        from sparta_studio.ui.v30_dialogs import SpriteAmxxDialog
        dlg = SpriteAmxxDialog(self._last_spr_name, max(1, len(self._frames)), parent=self)
        dlg.exec()

    # --- Playback ---
    def _toggle_play(self) -> None:
        if len(self._frames) <= 1:
            return
        self._playing = not self._playing
        if self._playing:
            self.btnPlay.setText("⏸ Пауза")
            self._timer.start(max(30, int(1000 / self.spFps.value())))
        else:
            self.btnPlay.setText("▶ Играть")
            self._timer.stop()

    def _update_timer_fps(self) -> None:
        if self._playing:
            self._timer.start(max(30, int(1000 / self.spFps.value())))

    def _step(self, delta: int) -> None:
        self._playing = False
        self.btnPlay.setText("▶ Играть")
        self._timer.stop()
        if self._frames:
            nxt = (self.cur_frame + delta) % len(self._frames)
            self.listFrames.setCurrentRow(nxt)

    def _on_anim_tick(self) -> None:
        if len(self._frames) > 1:
            nxt = (self.cur_frame + 1) % len(self._frames)
            self.cur_frame = nxt
            self.listFrames.blockSignals(True)
            self.listFrames.setCurrentRow(nxt)
            self.listFrames.blockSignals(False)
            self._render_preview()

    # --- Save / Export ---
    def _build_spr(self) -> None:
        if not self._frames:
            QMessageBox.warning(self, "Сборка SPR", "Сначала добавьте хотя бы 1 фото карты, логотип или текстовый кадр.")
            return
        out, _ = QFileDialog.getSaveFileName(self, "Сохранить GoldSrc спрайт (.spr)", self._last_spr_name, "GoldSrc Sprite (*.spr)")
        if not out:
            return
        self._last_spr_name = Path(out).name
        imgs = [self._apply_live_color_to_img(f["image"]) for f in self._frames]

        def _done(res: dict[str, Any]) -> None:
            self.spr = parse_spr(res["spr_path"])
            oxy = res.get("origin_xy", (0, 0))
            QMessageBox.information(
                self,
                "Спрайт .spr готов!",
                f"Сохранено: {res['spr_path']}\n\n"
                f"Размер: {res['width']}×{res['height']} px | Кадров: {res['num_frames']} | Вес: {res['spr_size'] // 1024} КБ\n"
                f"Привязка Origin: ({oxy[0]}, {oxy[1]})\n"
                f"Кидайте файл в папку cstrike/sprites/ на сервере CS 1.6!",
            )

        _run_dialog_async(
            self,
            f"Сборка 256-цветного спрайта CS 1.6 ({len(imgs)} кадров)...",
            build_spr_studio_file,
            _done,
            "Ошибка сборки SPR",
            imgs,
            out,
            spr_type=int(self.cbSprType.currentData()),
            tex_format=int(self.cbSprFmt.currentData()),
            width=int(self.spSprW.value()),
            height=int(self.spSprH.value()),
            fit_mode=str(self.cbFitMode.currentData() or "cover"),
            dither=self.chkSprDither.isChecked(),
            defringe_alphatest=True,
            origin_mode=str(self.cbOriginMode.currentData() or "center"),
            origin_offset_xy=(int(self.spOrigX.value()), int(self.spOrigY.value())),
        )

    def _export_frames(self) -> None:
        if not self._frames:
            QMessageBox.information(self, "Экспорт PNG", "Нет кадров для экспорта.")
            return
        d = QFileDialog.getExistingDirectory(self, "Папка для экспорта кадров PNG")
        if not d:
            return
        for i, fr in enumerate(self._frames):
            safe = re.sub(r"[^a-zA-Z0-9_\-]", "_", fr.get("label", f"frame_{i}"))[:32] or f"frame_{i}"
            fr["image"].save(Path(d) / f"{i:02d}_{safe}.png")
        QMessageBox.information(self, "Готово", f"Сохранено PNG-кадров: {len(self._frames)} в\n{d}")

    def _export_gif(self) -> None:
        if not self._frames:
            QMessageBox.information(self, "Экспорт GIF", "Нет кадров для экспорта.")
            return
        out, _ = QFileDialog.getSaveFileName(self, "Сохранить анимацию в GIF", Path(self._last_spr_name).stem + ".gif", "GIF (*.gif)")
        if not out:
            return
        export_sprite_frames_gif([f["image"] for f in self._frames], out, fps=int(self.spFps.value()))
        QMessageBox.information(self, "GIF готов!", f"Сохранено:\n{out}")

    def _copy_server_manifest(self) -> None:
        if not self._frames:
            QMessageBox.information(self, "Список кадров", "Сначала добавьте кадры.")
            return
        txt = format_sprite_server_manifest(self._last_spr_name, [f.get("label", f"frame_{i}") for i, f in enumerate(self._frames)])
        cb = QtWidgets.QApplication.clipboard()
        if cb is not None:
            cb.setText(txt)
        QMessageBox.information(self, "Скопировано!", f"Список всех {len(self._frames)} кадров скопирован в буфер:\n\n{txt[:600]}")

    def _gen_hud_from_3d(self) -> None:
        if self.vp is None or self.vp.primary is None:
            QMessageBox.warning(self, "HUD-спрайт", "Сначала откройте 3D-модель оружия (.mdl) в главном окне.")
            return
        out_d = QFileDialog.getExistingDirectory(self, "Выберите папку для сохранения 640hud_*.spr и weapon_*.txt")
        if not out_d:
            return
        try:
            raw = self.vp.capture_rgba_pil(transparent_bg=True, hide_grid=True)
            wname = self.active_mdl.path.stem if self.active_mdl else "custom_wpn"
            res = generate_weapon_hud_spr_and_txt(raw, wname, out_d)
            self._open_spr_path(res["spr_path"])
            QMessageBox.information(
                self, "HUD-спрайт готов!",
                f"Создан CS 1.6 HUD-комплект:\n• {res['spr_path']}\n• {res['txt_path']}\n• {res['preview_png']}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка генерации HUD SPR", str(exc))


# ---------------------------------------------------------------------------
# v1.3.0 Feature 2: Sequence Events & CS 1.6 WAV Sound Editor Dialog
# ---------------------------------------------------------------------------

class SequenceEventsDialog(QDialog):
    """Edit { event 5004/5001/5011 ... } on the active sequence, preview WAV sounds, and replace with standard CS 1.6 sounds."""

    mdlUpdated = Signal(str)

    def __init__(self, mdl: MdlModel, seq_index: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.mdl = mdl
        self.seq_idx = max(0, min(seq_index, max(0, len(mdl.sequences) - 1)))
        self.seq = mdl.sequences[self.seq_idx] if mdl.sequences else None
        self.events: list[dict[str, Any]] = [
            {"frame": ev.frame, "event": ev.event, "options": ev.options}
            for ev in (self.seq.events if self.seq else [])
        ]

        seq_title = f"[{self.seq_idx}] {self.seq.label} ({self.seq.numframes} кадров)" if self.seq else "нет анимаций"
        self.setWindowTitle(f"События и звуки анимации — {seq_title}")
        self.resize(780, 480)
        lay = QVBoxLayout(self)

        self.lblHdr = QLabel(f"Модель: {mdl.path.name} | Анимация: {seq_title}")
        self.lblHdr.setStyleSheet("font-weight: 700; color: #F6C453;")
        lay.addWidget(self.lblHdr)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Кадр", "ID события", "Параметр / Путь WAV", "WAV на диске"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.currentCellChanged.connect(self._on_row_selected)
        lay.addWidget(self.table, 1)

        # Edit form
        frm = QHBoxLayout()
        self.spFrame = QSpinBox()
        self.spFrame.setRange(0, max(1, (self.seq.numframes - 1) if self.seq else 100))
        self.spFrame.setPrefix("Кадр: ")
        self.cbEvId = QComboBox()
        self.cbEvId.setEditable(True)
        for ev_id, desc in COMMON_CS16_EVENTS:
            self.cbEvId.addItem(f"{ev_id} — {desc}", ev_id)
        self.edOpt = QLineEdit()
        self.edOpt.setPlaceholderText("weapons/ak47_clipout.wav или параметр вспышки (11, 21...)")
        bPickWav = QPushButton("WAV...")
        bPickWav.clicked.connect(self._pick_wav)
        frm.addWidget(self.spFrame); frm.addWidget(self.cbEvId, 2); frm.addWidget(self.edOpt, 3); frm.addWidget(bPickWav)
        lay.addLayout(frm)

        row_btn = QHBoxLayout()
        bAdd = QPushButton("+ Добавить событие")
        bAdd.setProperty("accent", "ok")
        bAdd.clicked.connect(self._add_ev)
        bUpd = QPushButton("Обновить выбранное")
        bUpd.clicked.connect(self._update_ev)
        bDel = QPushButton("Удалить")
        bDel.clicked.connect(self._del_ev)
        bPlay = QPushButton("▶ Прослушать WAV")
        bPlay.clicked.connect(self._play_selected)
        bStd = QPushButton("Заменить на стандарт. звуки CS 1.6 (FastDL)")
        bStd.setToolTip("Автоматически заменяет кастомные пути .wav на встроенные звуки CS 1.6 для экономии FastDL")
        bStd.clicked.connect(self._replace_standard)
        row_btn.addWidget(bAdd); row_btn.addWidget(bUpd); row_btn.addWidget(bDel); row_btn.addWidget(bPlay); row_btn.addWidget(bStd)
        lay.addLayout(row_btn)

        bot = QHBoxLayout()
        bSave = QPushButton("Сохранить события в .mdl")
        bSave.setProperty("accent", "sparta")
        bSave.clicked.connect(self._save_to_mdl)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.reject)
        bot.addStretch(1); bot.addWidget(bSave); bot.addWidget(bClose)
        lay.addLayout(bot)
        self._refresh_table()

    def _parse_ev_id(self) -> int:
        txt = self.cbEvId.currentText().strip()
        num_str = txt.split()[0] if txt else "5004"
        try:
            return int(num_str)
        except ValueError:
            return 5004

    def _refresh_table(self) -> None:
        self.events.sort(key=lambda x: (int(x["frame"]), int(x["event"])))
        self.table.setRowCount(len(self.events))
        for r, ev in enumerate(self.events):
            found = "—"
            if int(ev["event"]) in (5004, 1004):
                p = find_cs16_sound_file(ev["options"], self.mdl.path)
                found = f"OK ({p.parent.name})" if p else "НЕ НАЙДЕН"
            for c, val in enumerate([str(ev["frame"]), str(ev["event"]), ev["options"], found]):
                self.table.setItem(r, c, QTableWidgetItem(val))

    def _on_row_selected(self, row: int, *_args) -> None:
        if 0 <= row < len(self.events):
            ev = self.events[row]
            self.spFrame.setValue(int(ev["frame"]))
            self.cbEvId.setCurrentText(str(ev["event"]))
            self.edOpt.setText(str(ev["options"]))

    def _pick_wav(self) -> None:
        cs_m = discover_tools().get("cs16_models")
        s_dir = str(Path(cs_m).parent / "sound" / "weapons") if cs_m else ""
        f, _ = QFileDialog.getOpenFileName(self, "Выберите WAV звук CS 1.6", s_dir, "WAV Audio (*.wav *.WAV)")
        if not f:
            return
        fp = Path(f).resolve()
        low_s = fp.as_posix().lower()
        idx_s = low_s.find("/sound/")
        rel = fp.as_posix()[idx_s + 7 :] if idx_s >= 0 else f"weapons/{fp.name}"
        self.edOpt.setText(rel)

    def _add_ev(self) -> None:
        self.events.append({"frame": self.spFrame.value(), "event": self._parse_ev_id(), "options": self.edOpt.text().strip()})
        self._refresh_table()

    def _update_ev(self) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self.events):
            self.events[r] = {"frame": self.spFrame.value(), "event": self._parse_ev_id(), "options": self.edOpt.text().strip()}
            self._refresh_table()

    def _del_ev(self) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self.events):
            self.events.pop(r)
            self._refresh_table()

    def _play_selected(self) -> None:
        opt = self.edOpt.text().strip()
        if not opt and 0 <= self.table.currentRow() < len(self.events):
            opt = self.events[self.table.currentRow()]["options"]
        p = find_cs16_sound_file(opt, self.mdl.path)
        if not p:
            QMessageBox.warning(self, "Звук не найден", f"Файл '{opt}' не найден в cstrike/sound/.")
            return
        play_wav_async(p)

    def _replace_standard(self) -> None:
        changed = 0
        for ev in self.events:
            if int(ev["event"]) in (5004, 1004):
                nxt = map_event_to_standard_cs16_sound(ev["options"], self.mdl.path.name)
                if nxt != ev["options"]:
                    ev["options"] = nxt
                    changed += 1
        self._refresh_table()
        QMessageBox.information(self, "Стандартные звуки CS 1.6", f"Заменено путей на стандартные CS 1.6: {changed}")

    def _save_to_mdl(self) -> None:
        try:
            work = sessions_dir() / f"ev_edit_{uuid.uuid4().hex[:6]}_{self.mdl.path.stem}"
            out = work / self.mdl.path.name
            res = replace_sequence_events_in_mdl(self.mdl.path, work, out, self.seq_idx, self.events)
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(self, "Сохранено", f"События анимации ({res['event_count']} шт.) сохранены в .mdl!")
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка сохранения событий", str(exc))


# ---------------------------------------------------------------------------
# v1.3.0 Feature 5: Interactive 2D UV Wireframe Editor & Photoshop Template
# ---------------------------------------------------------------------------

class UvEditorDialog(QDialog):
    """Inspect 2D UV wireframe over texture, export Photoshop PNG UV guide, re-import edited PNG, or transform UVs."""

    mdlUpdated = Signal(str)

    def __init__(
        self,
        mdl: MdlModel,
        tex_idx: int = 0,
        skin_family: int = 0,
        highlight_uv: tuple[float, float] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.mdl = mdl
        self.skin_family = skin_family
        self.highlight_uv = highlight_uv
        self.setWindowTitle(f"2D UV-редактор и шаблон развёртки — {mdl.path.name}")
        self.resize(860, 620)
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        self.cbTex = QComboBox()
        for t in mdl.textures:
            self.cbTex.addItem(f"[{t.index}] {t.name} ({t.width}×{t.height})", t.index)
        if 0 <= tex_idx < self.cbTex.count():
            self.cbTex.setCurrentIndex(tex_idx)
        self.cbTex.currentIndexChanged.connect(self._refresh_preview)
        self.chkShowTex = QCheckBox("Показать текстуру под UV-сеткой")
        self.chkShowTex.setChecked(True)
        self.chkShowTex.toggled.connect(self._refresh_preview)
        top.addWidget(QLabel("Текстура:")); top.addWidget(self.cbTex, 1); top.addWidget(self.chkShowTex)
        lay.addLayout(top)

        mid = QHBoxLayout()
        self.lblUvCanvas = QLabel("UV-развёртка")
        self.lblUvCanvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblUvCanvas.setMinimumSize(460, 440)
        self.lblUvCanvas.setStyleSheet("background: #0D1016; border: 1px solid #2A3140;")
        mid.addWidget(self.lblUvCanvas, 3)

        right = QVBoxLayout()
        gb_exp = QGroupBox("Шаблон UV для Photoshop / GIMP")
        vl_e = QVBoxLayout(gb_exp)
        bExpOv = QPushButton("Экспорт UV поверх текстуры (PNG)...")
        bExpOv.setProperty("accent", "sparta")
        bExpOv.clicked.connect(lambda: self._export_uv(True))
        bExpTr = QPushButton("Экспорт прозрачной UV-сетки (PNG)...")
        bExpTr.clicked.connect(lambda: self._export_uv(False))
        bImpPng = QPushButton("Загрузить отредактированную PNG обратно в MDL...")
        bImpPng.setProperty("accent", "ok")
        bImpPng.clicked.connect(self._import_edited_png)
        vl_e.addWidget(bExpOv); vl_e.addWidget(bExpTr); vl_e.addWidget(bImpPng)
        right.addWidget(gb_exp)

        gb_tr = QGroupBox("Трансформация UV материала")
        tf = QFormLayout(gb_tr)
        self.spDu = QDoubleSpinBox(); self.spDu.setRange(-2.0, 2.0); self.spDu.setSingleStep(0.05)
        self.spDv = QDoubleSpinBox(); self.spDv.setRange(-2.0, 2.0); self.spDv.setSingleStep(0.05)
        self.spSu = QDoubleSpinBox(); self.spSu.setRange(0.1, 4.0); self.spSu.setValue(1.0); self.spSu.setSingleStep(0.1)
        self.spSv = QDoubleSpinBox(); self.spSv.setRange(0.1, 4.0); self.spSv.setValue(1.0); self.spSv.setSingleStep(0.1)
        self.chkFlipU = QCheckBox("Отразить U (горизонтально)")
        self.chkFlipV = QCheckBox("Отразить V (вертикально)")
        self.chkRot90 = QCheckBox("Повернуть UV на 90°")
        tf.addRow("Сдвиг U:", self.spDu); tf.addRow("Сдвиг V:", self.spDv)
        tf.addRow("Масштаб U:", self.spSu); tf.addRow("Масштаб V:", self.spSv)
        tf.addRow("", self.chkFlipU); tf.addRow("", self.chkFlipV); tf.addRow("", self.chkRot90)
        bApplyUv = QPushButton("Применить UV-правки в .mdl")
        bApplyUv.setProperty("accent", "sparta")
        bApplyUv.clicked.connect(self._apply_uv_transform)
        tf.addRow(bApplyUv)
        right.addWidget(gb_tr)
        right.addStretch(1)
        mid.addLayout(right, 2)
        lay.addLayout(mid, 1)

        self._refresh_preview()

    def _refresh_preview(self) -> None:
        tidx = self.cbTex.currentData()
        if tidx is None or not (0 <= int(tidx) < len(self.mdl.textures)):
            return
        im = render_uv_wireframe_png(
            self.mdl, int(tidx), skin_family=self.skin_family,
            include_texture=self.chkShowTex.isChecked(), scale=2, highlight_uv=self.highlight_uv,
        )
        self.lblUvCanvas.setPixmap(_pil_to_qpixmap(im, 450, 430))

    def _export_uv(self, with_tex: bool) -> None:
        tidx = int(self.cbTex.currentData() or 0)
        tex = self.mdl.textures[tidx]
        suf = "_uv_tex.png" if with_tex else "_uv_wire.png"
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить UV-шаблон PNG", f"{Path(tex.name).stem}{suf}", "PNG (*.png)")
        if not p:
            return
        im = render_uv_wireframe_png(self.mdl, tidx, skin_family=self.skin_family, include_texture=with_tex, scale=2)
        im.save(p, format="PNG")
        QMessageBox.information(self, "UV-шаблон сохранён", f"Файл готов для Photoshop/GIMP ({im.width}×{im.height}):\n{p}")

    def _import_edited_png(self) -> None:
        tidx = int(self.cbTex.currentData() or 0)
        tex = self.mdl.textures[tidx]
        f, _ = QFileDialog.getOpenFileName(self, f"Загрузить новую текстуру для {tex.name}", "", "Images (*.png *.bmp *.tga *.jpg *.jpeg *.webp)")
        if not f:
            return
        from PIL import Image
        import numpy as np
        from sparta_studio.core.team_recolor import quantize_to_goldsrc
        img = Image.open(f).convert("RGBA").resize((tex.width, tex.height), Image.Resampling.LANCZOS)
        arr = np.asarray(img, dtype=np.uint8)
        ib, pb, _ = quantize_to_goldsrc(arr[..., :3], masked=tex.is_masked, alpha_mask=(arr[..., 3] < 128) if tex.is_masked else None)
        out = sessions_dir() / f"uv_imp_{uuid.uuid4().hex[:6]}_{self.mdl.path.name}"
        patch_mdl_binary(self.mdl, out, {tidx: {"indices": ib, "palette": pb}}, create_backup=False)
        self.mdlUpdated.emit(str(out))
        QMessageBox.information(self, "Текстура обновлена", f"Новая текстура применена к слоту #{tidx} ({tex.name})!")
        self.accept()

    def _apply_uv_transform(self) -> None:
        tidx = int(self.cbTex.currentData() or 0)
        tex = self.mdl.textures[tidx]
        try:
            work = sessions_dir() / f"uv_tr_{uuid.uuid4().hex[:6]}_{self.mdl.path.stem}"
            out = work / self.mdl.path.name
            res = apply_uv_transform_to_mdl(
                self.mdl.path, work, out, material_filter=tex.name,
                du=self.spDu.value(), dv=self.spDv.value(),
                su=self.spSu.value(), sv=self.spSv.value(),
                flip_u=self.chkFlipU.isChecked(), flip_v=self.chkFlipV.isChecked(),
                rotate_90=self.chkRot90.isChecked(),
            )
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(self, "UV обновлены", f"Трансформация UV применена ({res['modified_tris']} треугольников).")
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка UV-трансформации", str(exc))


# ---------------------------------------------------------------------------
# v1.4.0 Feature 1: MDL Doctor (Unprotect, $bbox/$cbox Repair, >2048 Split, *T.mdl Embed)
# ---------------------------------------------------------------------------

class MdlDoctorDialog(QDialog):
    mdlUpdated = Signal(str)

    def __init__(self, active_mdl: MdlModel | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Доктор MDL — Лечение $bbox, Anti-Decompile, >2048 вершин и *T.mdl")
        self.resize(820, 560)
        self._report: dict[str, Any] | None = None

        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        self.edPath = QLineEdit(str(active_mdl.path) if active_mdl else "")
        self.edPath.setPlaceholderText("Выберите файл .mdl CS 1.6 для диагностики и лечения...")
        bPick = QPushButton("Обзор...")
        bPick.clicked.connect(self._pick_mdl)
        bDiag = QPushButton("Диагностировать")
        bDiag.setProperty("accent", "sparta")
        bDiag.clicked.connect(self._run_diag)
        top.addWidget(QLabel("Файл MDL:"))
        top.addWidget(self.edPath, 1)
        top.addWidget(bPick)
        top.addWidget(bDiag)
        lay.addLayout(top)

        self.lblSummary = QLabel("Нажмите «Диагностировать» для проверки заголовка, $bbox, anti-decompile ловушек и лимитов GoldSrc.")
        self.lblSummary.setWordWrap(True)
        self.lblSummary.setStyleSheet("color: #E8C067; font-weight: 600;")
        lay.addWidget(self.lblSummary)

        self.listIssues = QListWidget()
        lay.addWidget(self.listIssues, 1)

        gbOpt = QGroupBox("Операции лечения")
        fl = QVBoxLayout(gbOpt)
        self.chkFixBbox = QCheckBox("Пересчитать точные $bbox / $cbox и $eyeposition (убирает пропадание модели на краю экрана)")
        self.chkFixBbox.setChecked(True)
        self.chkStripTraps = QCheckBox("Снять anti-decompile ловушки (битые имена костей, текстур, анимаций, bodygroups, циклы костей)")
        self.chkStripTraps.setChecked(True)
        self.chkSplit2048 = QCheckBox("Авто-разбить сабмодели >2048 вершин на безопасные чанки (<=1850 вершин)")
        self.chkSplit2048.setChecked(True)
        self.chkEmbedT = QCheckBox("Вшить внешние текстуры *T.mdl внутрь основного .mdl")
        self.chkEmbedT.setChecked(True)
        for chk in (self.chkFixBbox, self.chkStripTraps, self.chkSplit2048, self.chkEmbedT):
            fl.addWidget(chk)
        lay.addWidget(gbOpt)

        bot = QHBoxLayout()
        bFix = QPushButton("Вылечить модель и открыть в 3D")
        bFix.setProperty("accent", "ok")
        bFix.clicked.connect(self._run_repair)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.reject)
        bot.addWidget(bFix, 1)
        bot.addWidget(bClose)
        lay.addLayout(bot)

        if self.edPath.text().strip() and Path(self.edPath.text().strip()).is_file():
            self._run_diag()

    def _pick_mdl(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите файл .mdl CS 1.6", "", "CS 1.6 MDL (*.mdl *.MDL)")
        if f:
            self.edPath.setText(f)
            self._run_diag()

    def _run_diag(self) -> None:
        p_str = self.edPath.text().strip()
        if not p_str or not Path(p_str).is_file():
            QMessageBox.information(self, "Доктор MDL", "Выберите существующий файл .mdl.")
            return
        try:
            rep = diagnose_mdl_doctor(p_str)
            self._report = rep
            self.listIssues.clear()
            status = "ЗДОРОВА (ошибок нет)" if rep["healthy"] else f"НУЖНО ЛЕЧЕНИЕ ({len(rep['issues'])} замечаний)"
            self.lblSummary.setText(
                f"{rep['name']} — {status} | Полигонов: {rep['tris']} | Костей: {rep['bones']} | "
                f"Текстур: {rep['textures']} | Анимаций: {rep['sequences']}"
            )
            if not rep["issues"]:
                it = QListWidgetItem("[OK] Критических дефектов, ловушек anti-decompile и ошибок $bbox не обнаружено.")
                it.setForeground(QColor("#5CE69A"))
                self.listIssues.addItem(it)
            else:
                for iss in rep["issues"]:
                    sev = iss["severity"].upper()
                    it = QListWidgetItem(f"[{sev}] {iss['title']}\n    {iss['detail']}")
                    if iss["severity"] == "error":
                        it.setForeground(QColor("#FF6B6B"))
                    elif iss["severity"] == "warning":
                        it.setForeground(QColor("#F6C453"))
                    else:
                        it.setForeground(QColor("#78D2FF"))
                    self.listIssues.addItem(it)
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка диагностики MDL", str(exc))

    def _run_repair(self) -> None:
        p_str = self.edPath.text().strip()
        if not p_str or not Path(p_str).is_file():
            QMessageBox.information(self, "Доктор MDL", "Сначала выберите файл .mdl.")
            return
        src = Path(p_str)
        work = sessions_dir() / f"doc_{uuid.uuid4().hex[:6]}_{src.stem}"
        out_p = work / f"{src.stem}_fixed.mdl"

        def _done(res: dict[str, Any]) -> None:
            self.edPath.setText(res["mdl_path"])
            self._run_diag()
            self.mdlUpdated.emit(res["mdl_path"])
            fixes_txt = "\n• ".join(res["fixes"])
            QMessageBox.information(
                self,
                "Модель вылечена!",
                f"Файл готов и открыт в 3D ({res['mdl_size'] // 1024} КБ):\n{res['mdl_path']}\n\n"
                f"Выполненные исправления:\n• {fixes_txt}",
            )

        _run_dialog_async(
            self,
            f"Доктор MDL лечит {src.name}...",
            repair_mdl_doctor,
            _done,
            "Ошибка лечения MDL",
            src,
            work,
            out_p,
            fix_bbox=self.chkFixBbox.isChecked(),
            strip_anti_decompile=self.chkStripTraps.isChecked(),
            split_over_2048=self.chkSplit2048.isChecked(),
            embed_t_mdl=self.chkEmbedT.isChecked(),
        )


# ---------------------------------------------------------------------------
# v1.4.0 Feature 2: Hitbox Fair-Play Analyzer, 3D Overlay & Auto-Fit Dialog
# ---------------------------------------------------------------------------

class HitboxFairplayDialog(QDialog):
    mdlUpdated = Signal(str)

    def __init__(self, viewport, active_mdl: MdlModel, parent=None) -> None:
        super().__init__(parent)
        self.viewport = viewport
        self.mdl_path = active_mdl.path
        self.ref_path: Path | None = None
        self._report: dict[str, Any] | None = None
        self.setWindowTitle(f"Контроль честности хитбоксов (CS 1.6 Fair-Play) — {active_mdl.path.name}")
        self.resize(860, 600)

        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        self.lblScore = QLabel("Анализ модели...")
        self.lblScore.setWordWrap(True)
        self.lblScore.setStyleSheet("font-size: 14px; font-weight: 700; color: #F6C453;")
        bPickRef = QPushButton("Эталон...")
        bPickRef.setToolTip("Выбрать свой эталонный .mdl игрока CS 1.6 (по умолчанию Steam sas.mdl)")
        bPickRef.clicked.connect(self._pick_ref)
        top.addWidget(self.lblScore, 1)
        top.addWidget(bPickRef)
        lay.addLayout(top)

        self.lblMetrics = QLabel("—")
        self.lblMetrics.setWordWrap(True)
        lay.addWidget(self.lblMetrics)

        self.chkOverlay3d = QCheckBox("Показать эталонные хитбоксы Steam CS 1.6 в 3D-окне поверх скина (Золотой = Голова, Голубой = Тело)")
        self.chkOverlay3d.toggled.connect(self._toggle_overlay)
        lay.addWidget(self.chkOverlay3d)

        self.tbl = QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels(["Hitgroup", "Зона тела", "Эталон", "Скин", "Сдвиг 3D (u)", "Статус"])
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tbl, 1)

        act_row = QHBoxLayout()
        bAlign = QPushButton("Выровнять скин под честные хитбоксы CS 1.6 (Fair-Play)")
        bAlign.setProperty("accent", "sparta")
        bAlign.setToolTip("Масштабирует и ставит скин на пол по росту Steam CS 1.6 + ставит честные 21 хитбокс (сохраняя 111 анимаций)")
        bAlign.clicked.connect(self._run_align_fairplay)

        bAutofit = QPushButton("Подогнать хитбоксы по геометрии (<5 мс)")
        bAutofit.setProperty("accent", "ok")
        bAutofit.setToolTip("Мгновенный бинарный патч: строит точные хитбоксы по костям и вершинам текущей модели")
        bAutofit.clicked.connect(self._run_autofit)

        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)

        act_row.addWidget(bAlign, 2)
        act_row.addWidget(bAutofit, 2)
        act_row.addWidget(bClose)
        lay.addLayout(act_row)

        self._refresh_report()

    def _pick_ref(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите эталонную модель игрока CS 1.6 (.mdl)", "", "CS 1.6 MDL (*.mdl *.MDL)")
        if f:
            self.ref_path = Path(f)
            self._refresh_report()

    def _toggle_overlay(self, on: bool) -> None:
        if self.viewport is None:
            return
        if on and self._report and self._report.get("ref_world_boxes"):
            self.viewport.set_ref_hitbox_overlay(self._report["ref_world_boxes"])
        else:
            self.viewport.set_ref_hitbox_overlay([])

    def _refresh_report(self) -> None:
        try:
            rep = analyze_player_hitbox_fairplay(self.mdl_path, self.ref_path)
            self._report = rep
            sc = rep["fairplay_score"]
            col = "#5CE69A" if sc >= 82 else ("#F6C453" if sc >= 55 else "#FF6B6B")
            self.lblScore.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {col};")
            self.lblScore.setText(f"Оценка честности: {sc} / 100 — {rep['verdict']}")
            self.lblMetrics.setText(
                f"Эталон: {rep['ref_name']} | Рост модели: {rep['model_height']} u (эталон {rep['ref_height']} u, Δ={rep['height_delta']:+.2f} u) | "
                f"Смещение головы vs эталон: {rep['head_mesh_vs_ref_dz']:+.2f} u | vs свой хитбокс: {rep['head_mesh_vs_own_dz']:+.2f} u | "
                f"Ноги (пол Z): {rep['feet_z_delta']:+.2f} u"
            )
            rows = rep["rows"]
            self.tbl.setRowCount(len(rows))
            for i, r in enumerate(rows):
                self.tbl.setItem(i, 0, QTableWidgetItem(str(r["group"])))
                self.tbl.setItem(i, 1, QTableWidgetItem(str(r["name"])))
                self.tbl.setItem(i, 2, QTableWidgetItem(str(r["ref_count"])))
                self.tbl.setItem(i, 3, QTableWidgetItem(str(r["tgt_count"])))
                self.tbl.setItem(i, 4, QTableWidgetItem(f"{r['delta_3d']:.2f} (dZ={r['delta_z']:+.2f})"))
                it_st = QTableWidgetItem(r["status"])
                if r["status"] == "OK":
                    it_st.setForeground(QColor("#5CE69A"))
                elif r["status"] == "СДВИГ":
                    it_st.setForeground(QColor("#F6C453"))
                else:
                    it_st.setForeground(QColor("#FF6B6B"))
                self.tbl.setItem(i, 5, it_st)
            if self.chkOverlay3d.isChecked():
                self._toggle_overlay(True)
        except Exception as exc:
            self.lblScore.setText(f"Ошибка анализа: {exc}")

    def _run_align_fairplay(self) -> None:
        work = sessions_dir() / f"fairplay_{uuid.uuid4().hex[:6]}_{self.mdl_path.stem}"
        out_p = work / f"{self.mdl_path.stem}_fair.mdl"

        def _done(res: dict[str, Any]) -> None:
            self.mdl_path = Path(res["mdl_path"])
            self.mdlUpdated.emit(str(self.mdl_path))
            self._refresh_report()
            QMessageBox.information(
                self,
                "Скин выровнен (Fair-Play)!",
                f"Оценка честности: {res['score_before']} → {res['score_after']} / 100\n"
                f"Смещение головы dZ: {res['head_dz_before']:+.2f} u → {res['head_dz_after']:+.2f} u\n"
                f"Масштаб: {res['scale_applied']}x | Сдвиг Z: {res['z_shift_applied']:+.2f} u | Хитбоксов синхронизировано: {res['hitboxes_matched']}",
            )

        _run_dialog_async(
            self,
            f"Fair-Play выравнивание {self.mdl_path.name}...",
            align_player_skin_to_fair_hitboxes,
            _done,
            "Ошибка Fair-Play выравнивания",
            self.mdl_path,
            work,
            out_p,
            ref_player_mdl=self.ref_path,
        )

    def _run_autofit(self) -> None:
        try:
            out_p = sessions_dir() / f"hb_fit_{uuid.uuid4().hex[:6]}_{self.mdl_path.name}"
            res = autofit_hitboxes_to_geometry(self.mdl_path, out_p)
            self.mdl_path = Path(res["mdl_path"])
            self.mdlUpdated.emit(str(self.mdl_path))
            self._refresh_report()
            QMessageBox.information(
                self,
                "Хитбоксы подогнаны!",
                f"Обновлено {res['updated_hitboxes']} из {res['total_hitboxes']} хитбоксов по реальной геометрии (бинарный патч без потери анимаций).",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка авто-подгонки хитбоксов", str(exc))


# ---------------------------------------------------------------------------
# v1.4.0 Feature 3: Modern 3D / CS:GO / Sketchfab -> CS 1.6 Port Wizard (PBR Baker)
# ---------------------------------------------------------------------------

class ModernPortWizardDialog(QDialog):
    mdlUpdated = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Мастер порта CS:GO / CS2 / Sketchfab → CS 1.6 (Запекание PBR → 256 цветов)")
        self.resize(940, 680)
        self._pbr_edits: dict[str, QLineEdit] = {}

        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        self.edSrc = QLineEdit()
        self.edSrc.setPlaceholderText("Выберите 3D-модель (GLB / GLTF / FBX / OBJ / DAE / STL / PLY)...")
        bSrc = QPushButton("Выбрать 3D-файл...")
        bSrc.setProperty("accent", "sparta")
        bSrc.clicked.connect(self._pick_src)
        top.addWidget(QLabel("Исходник 3D:"))
        top.addWidget(self.edSrc, 1)
        top.addWidget(bSrc)
        lay.addLayout(top)

        self.lblInspect = QLabel("Поддерживаются встроенные PBR-текстуры GLB/GLTF и ручные карты BaseColor / Normal / AO / Roughness / Emissive.")
        self.lblInspect.setWordWrap(True)
        self.lblInspect.setStyleSheet("color: #E8C067;")
        lay.addWidget(self.lblInspect)

        mid = QHBoxLayout()

        # Left column: CS 1.6 Role & Geometry settings + Optional PBR Overrides
        left_col = QVBoxLayout()
        gbGeo = QGroupBox("1. Назначение и пропорции в CS 1.6")
        fg = QFormLayout(gbGeo)

        self.cbRole = QComboBox()
        for r_key, r_lbl in PORT_ROLES:
            self.cbRole.addItem(r_lbl, r_key)
        fg.addRow("Тип модели:", self.cbRole)

        self.chkYup = QCheckBox("Авто-поворот Y-up → Z-up (Sketchfab / Blender / FBX / GLB)")
        self.chkYup.setChecked(True)
        fg.addRow(self.chkYup)

        self.spYaw = QDoubleSpinBox()
        self.spYaw.setRange(-180.0, 180.0)
        self.spYaw.setSingleStep(90.0)
        self.spYaw.setValue(0.0)
        fg.addRow("Доп. поворот Yaw °:", self.spYaw)

        self.spSize = QDoubleSpinBox()
        self.spSize.setRange(0.0, 200.0)
        self.spSize.setSingleStep(2.0)
        self.spSize.setValue(0.0)
        self.spSize.setSpecialValueText("Авто по роли CS 1.6")
        fg.addRow("Размер (юниты):", self.spSize)

        self.spMaxTris = QSpinBox()
        self.spMaxTris.setRange(200, 20000)
        self.spMaxTris.setSingleStep(500)
        self.spMaxTris.setValue(3500)
        fg.addRow("Бюджет полигонов:", self.spMaxTris)

        self.cbTexSize = QComboBox()
        for ts in (128, 256, 512):
            self.cbTexSize.addItem(f"{ts} × {ts} (8-bit BMP)", ts)
        self.cbTexSize.setCurrentIndex(1)
        fg.addRow("Размер текстуры:", self.cbTexSize)
        left_col.addWidget(gbGeo)

        gbPbr = QGroupBox("2. PBR-карты (опционально — заменяют/дополняют встроенные из GLB)")
        fp = QFormLayout(gbPbr)

        def _add_pbr_picker(key: str, label: str) -> None:
            row = QHBoxLayout()
            ed = QLineEdit()
            ed.setPlaceholderText("Авто из GLB или выберите PNG/JPG/TGA...")
            b = QPushButton("...")
            b.clicked.connect(lambda _=False, e=ed, lbl=label: self._pick_img(e, lbl))
            row.addWidget(ed, 1)
            row.addWidget(b)
            self._pbr_edits[key] = ed
            fp.addRow(label, row)

        for pk, pl in [
            ("base", "BaseColor:"),
            ("normal", "Normal Map:"),
            ("ao", "Ambient Occlusion:"),
            ("roughness", "Roughness / MR:"),
            ("emissive", "Emissive (свечение):"),
        ]:
            _add_pbr_picker(pk, pl)

        self.slNorm = QSlider(Qt.Orientation.Horizontal); self.slNorm.setRange(0, 150); self.slNorm.setValue(75)
        self.slAo = QSlider(Qt.Orientation.Horizontal); self.slAo.setRange(0, 100); self.slAo.setValue(75)
        self.slSpec = QSlider(Qt.Orientation.Horizontal); self.slSpec.setRange(0, 100); self.slSpec.setValue(35)
        fp.addRow("Рельеф Normal:", self.slNorm)
        fp.addRow("Тени AO:", self.slAo)
        fp.addRow("Блики Specular:", self.slSpec)
        left_col.addWidget(gbPbr)
        mid.addLayout(left_col, 3)

        # Right column: Live PBR Before / After Preview
        gbPrev = QGroupBox("3. Предпросмотр запекания PBR → GoldSrc (256 цв.)")
        vp = QVBoxLayout(gbPrev)
        self.lblBefore = QLabel("ДО (плоский Albedo)")
        self.lblBefore.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblBefore.setMinimumSize(240, 210)
        self.lblBefore.setStyleSheet("background: #14171D; border: 1px solid #353B45;")

        self.lblAfter = QLabel("ПОСЛЕ (запечённый объём PBR → 256 цв.)")
        self.lblAfter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblAfter.setMinimumSize(240, 210)
        self.lblAfter.setStyleSheet("background: #14171D; border: 1px solid #353B45;")

        bPrev = QPushButton("Предпросмотр PBR → GoldSrc (256 цв.)")
        bPrev.clicked.connect(self._preview_pbr)
        vp.addWidget(QLabel("Оригинал BaseColor:"))
        vp.addWidget(self.lblBefore, 1)
        vp.addWidget(QLabel("Результат для CS 1.6 (Normal + AO + Блики + Emissive):"))
        vp.addWidget(self.lblAfter, 1)
        vp.addWidget(bPrev)
        mid.addWidget(gbPrev, 2)
        lay.addLayout(mid, 1)

        bot = QHBoxLayout()
        bPort = QPushButton("Портировать в CS 1.6 (.mdl) и открыть в 3D")
        bPort.setProperty("accent", "ok")
        bPort.clicked.connect(self._run_port)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.reject)
        bot.addWidget(bPort, 1)
        bot.addWidget(bClose)
        lay.addLayout(bot)

    def _pick_img(self, ed: QLineEdit, title: str) -> None:
        f, _ = QFileDialog.getOpenFileName(self, f"Выбрать текстуру ({title})", "", "Images (*.png *.jpg *.jpeg *.tga *.bmp *.webp)")
        if f:
            ed.setText(f)

    def _pick_src(self) -> None:
        f, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите 3D-модель (CS:GO / CS2 / Sketchfab)",
            "",
            "3D Models (*.glb *.gltf *.fbx *.obj *.dae *.stl *.ply);;Все файлы (*.*)",
        )
        if not f:
            return
        self.edSrc.setText(f)
        try:
            info = inspect_modern_3d_file(f)
            pbr_mats = sum(1 for m in info["materials"] if any((m["normal"], m["ao"], m["mr"], m["emissive"])))
            self.lblInspect.setText(
                f"{info['name']} | Треугольников: {info['triangles']} | Материалов: {len(info['materials'])} "
                f"(с встроенными PBR-картами: {pbr_mats}) | Габариты: {info['extents']}"
            )
            self._preview_pbr()
        except Exception as exc:
            self.lblInspect.setText(f"Не удалось проанализировать 3D-файл: {exc}")

    def _collect_overrides(self) -> dict[str, str | None]:
        return {k: (ed.text().strip() or None) for k, ed in self._pbr_edits.items()}

    def _preview_pbr(self) -> None:
        from PIL import Image
        from sparta_studio.core.v14_tools import _extract_pbr_from_trimesh_mat

        ov = self._collect_overrides()
        imgs: dict[str, Any] = {k: None for k in ("base", "normal", "ao", "roughness", "metallic", "emissive")}

        src_s = self.edSrc.text().strip()
        if src_s and Path(src_s).is_file():
            try:
                import trimesh
                sc = trimesh.load(src_s, force="scene")
                geoms = list(sc.geometry.values()) if hasattr(sc, "geometry") else [sc]
                for g in geoms:
                    mat = getattr(getattr(g, "visual", None), "material", None)
                    ext = _extract_pbr_from_trimesh_mat(mat)
                    if ext.get("base") is not None:
                        imgs = ext
                        break
            except Exception:
                pass

        for k, path_s in ov.items():
            if path_s and Path(path_s).is_file():
                imgs[k] = Image.open(path_s)

        if imgs["base"] is None:
            self.lblBefore.setText("Нет текстуры BaseColor")
            self.lblAfter.setText("Выберите GLB с текстурой или BaseColor вручную")
            return

        baked = bake_pbr_to_goldsrc_diffuse(
            imgs["base"],
            normal_img=imgs["normal"],
            ao_img=imgs["ao"],
            roughness_img=imgs["roughness"],
            metallic_img=imgs["metallic"],
            emissive_img=imgs["emissive"],
            normal_strength=self.slNorm.value() / 100.0,
            ao_strength=self.slAo.value() / 100.0,
            spec_strength=self.slSpec.value() / 100.0,
            target_size=int(self.cbTexSize.currentData() or 256),
        )
        # Show quantized 256-color preview so artist sees exact CS 1.6 appearance!
        q_prev = baked.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG).convert("RGBA")
        self.lblBefore.setPixmap(_pil_to_qpixmap(imgs["base"].convert("RGBA"), 250, 210))
        self.lblAfter.setPixmap(_pil_to_qpixmap(q_prev, 250, 210))

    def _run_port(self) -> None:
        src_s = self.edSrc.text().strip()
        if not src_s or not Path(src_s).is_file():
            QMessageBox.information(self, "Мастер порта", "Сначала выберите исходную 3D-модель (GLB/FBX/OBJ/DAE/STL/PLY).")
            return
        src = Path(src_s)
        role = str(self.cbRole.currentData() or "v_weapon")
        pref = {"v_weapon": "v_", "p_weapon": "p_", "w_prop": "w_", "hat_accessory": "hat_", "player_skin": "player_"}.get(role, "")
        stem = src.stem if src.stem.lower().startswith(pref) else f"{pref}{src.stem}"
        work = sessions_dir() / f"port_{uuid.uuid4().hex[:6]}_{src.stem}"
        out_p = work / f"{stem}.mdl"

        def _done(res: dict[str, Any]) -> None:
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(
                self,
                "Порт в CS 1.6 завершён!",
                f"Модель готова и открыта в 3D ({res['mdl_size'] // 1024} КБ):\n{res['mdl_path']}\n\n"
                f"Роль: {res['role']} | Полигонов: {res['before_tris']} → {res['after_tris']} | "
                f"Чанков: {res['chunks']} | Запечено PBR-материалов: {res['pbr_baked_materials']} / {res['materials']}",
            )
            self.accept()

        _run_dialog_async(
            self,
            f"Портирование {src.name} в CS 1.6 ({role}) + запекание PBR...",
            port_modern_3d_to_cs16_mdl,
            _done,
            "Ошибка порта в CS 1.6",
            src,
            work,
            out_p,
            target_role=role,
            y_up_to_z_up=self.chkYup.isChecked(),
            yaw_deg=float(self.spYaw.value()),
            target_size_units=float(self.spSize.value()) if self.spSize.value() > 0.5 else None,
            max_tris=int(self.spMaxTris.value()),
            tex_size=int(self.cbTexSize.currentData() or 256),
            pbr_overrides=self._collect_overrides(),
            normal_strength=self.slNorm.value() / 100.0,
            ao_strength=self.slAo.value() / 100.0,
            spec_strength=self.slSpec.value() / 100.0,
        )


# ---------------------------------------------------------------------------
# v1.5.0 Feature 1: Weapon Inspect Animation Generator & Sequence Donor Transfer
# ---------------------------------------------------------------------------

class InspectAnimDialog(QDialog):
    mdlUpdated = Signal(str)

    def __init__(self, active_mdl: MdlModel, parent=None) -> None:
        super().__init__(parent)
        self.mdl = active_mdl
        self.donor_mdl: MdlModel | None = None
        self.setWindowTitle(f"Мастер осмотра оружия (Inspect) & Анимации — {active_mdl.path.name}")
        self.resize(860, 580)

        lay = QVBoxLayout(self)
        tabs = QTabWidget()

        # --- Sub-tab 1: Procedural Inspect Generator ---
        t_gen = QWidget()
        lg = QVBoxLayout(t_gen)
        fg = QFormLayout()

        self.cbPreset = QComboBox()
        for pk, pl in INSPECT_PRESETS:
            self.cbPreset.addItem(pl, pk)
        self.cbPreset.currentIndexChanged.connect(self._on_preset_changed)
        fg.addRow("Стиль осмотра:", self.cbPreset)

        self.edSeqName = QLineEdit("inspect")
        fg.addRow("Имя секвенции:", self.edSeqName)

        self.spFps = QDoubleSpinBox(); self.spFps.setRange(10.0, 90.0); self.spFps.setValue(30.0)
        fg.addRow("FPS:", self.spFps)

        self.spFrames = QSpinBox(); self.spFrames.setRange(20, 200); self.spFrames.setValue(90)
        fg.addRow("Длина (кадров):", self.spFrames)

        self.spIntensity = QDoubleSpinBox(); self.spIntensity.setRange(0.3, 1.8); self.spIntensity.setSingleStep(0.1); self.spIntensity.setValue(1.0)
        fg.addRow("Амплитуда наклона:", self.spIntensity)

        self.chkReplace = QCheckBox("Заменить существующую секвенцию с таким же именем (не сдвигая индексы остальных)")
        self.chkReplace.setChecked(True)
        fg.addRow(self.chkReplace)
        lg.addLayout(fg)

        bGen = QPushButton("Сгенерировать анимацию inspect и открыть в 3D")
        bGen.setProperty("accent", "sparta")
        bGen.clicked.connect(self._run_generate_inspect)
        lg.addWidget(bGen)

        lg.addWidget(QLabel("Готовый фрагмент AMXX 1.10 + ReAPI (появится после генерации с точным индексом):"))
        self.edAmxx = QPlainTextEdit()
        self.edAmxx.setReadOnly(True)
        self.edAmxx.setMinimumHeight(110)
        lg.addWidget(self.edAmxx, 1)
        tabs.addTab(t_gen, "1. Генератор Inspect")

        # --- Sub-tab 2: Donor Sequence Transfer ---
        t_don = QWidget()
        ld = QVBoxLayout(t_don)
        row_d = QHBoxLayout()
        self.edDonor = QLineEdit()
        self.edDonor.setPlaceholderText("Выберите донорский .mdl с нужной анимацией (inspect / draw / reload)...")
        bPickDon = QPushButton("Выбрать донора...")
        bPickDon.clicked.connect(self._pick_donor)
        row_d.addWidget(QLabel("Донор MDL:"))
        row_d.addWidget(self.edDonor, 1)
        row_d.addWidget(bPickDon)
        ld.addLayout(row_d)

        self.lblDonCompat = QLabel("Выберите донорскую модель .mdl для проверки совместимости скелета.")
        self.lblDonCompat.setWordWrap(True)
        self.lblDonCompat.setStyleSheet("color: #E8C067;")
        ld.addWidget(self.lblDonCompat)

        fd = QFormLayout()
        self.cbDonSeq = QComboBox()
        fd.addRow("Секвенция донора:", self.cbDonSeq)
        self.edDonName = QLineEdit()
        self.edDonName.setPlaceholderText("Оставьте пустым, чтобы сохранить имя донора...")
        fd.addRow("Имя в целевой модели:", self.edDonName)
        self.chkDonReplace = QCheckBox("Заменить, если секвенция с таким именем уже есть")
        self.chkDonReplace.setChecked(True)
        fd.addRow(self.chkDonReplace)
        ld.addLayout(fd)

        bTransfer = QPushButton("Перенести секвенцию + звуки (event 5004) в текущую модель")
        bTransfer.setProperty("accent", "ok")
        bTransfer.clicked.connect(self._run_transfer)
        ld.addWidget(bTransfer)
        ld.addStretch(1)
        tabs.addTab(t_don, "2. Перенос с донора")

        # --- Sub-tab 3: Sequence Manager (Reverse / Rename / Delete) ---
        t_mgr = QWidget()
        lm = QVBoxLayout(t_mgr)
        self.listSeqs = QListWidget()
        lm.addWidget(self.listSeqs, 1)

        ren_row = QHBoxLayout()
        self.edRename = QLineEdit()
        self.edRename.setPlaceholderText("Новое имя секвенции (латиница)...")
        bRen = QPushButton("Переименовать")
        bRen.clicked.connect(lambda: self._run_seq_action("rename"))
        ren_row.addWidget(self.edRename, 1)
        ren_row.addWidget(bRen)
        lm.addLayout(ren_row)

        act_row = QHBoxLayout()
        bRev = QPushButton("Реверс анимации (задом наперёд)")
        bRev.clicked.connect(lambda: self._run_seq_action("reverse"))
        bDel = QPushButton("Удалить секвенцию")
        bDel.clicked.connect(lambda: self._run_seq_action("delete"))
        act_row.addWidget(bRev)
        act_row.addWidget(bDel)
        lm.addLayout(act_row)
        tabs.addTab(t_mgr, "3. Менеджер секвенций")

        lay.addWidget(tabs, 1)

        bot = QHBoxLayout()
        bot.addStretch(1)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        bot.addWidget(bClose)
        lay.addLayout(bot)

        self._refresh_seq_list()

    def _on_preset_changed(self) -> None:
        pk = self.cbPreset.currentData()
        defaults = {"csgo_showcase": 90, "spin_360": 75, "slow_tilt": 105}
        if pk in defaults:
            self.spFrames.setValue(defaults[pk])

    def _refresh_seq_list(self) -> None:
        self.listSeqs.clear()
        for s in self.mdl.sequences:
            self.listSeqs.addItem(f"#{s.index:02d}  {s.label}  ({s.numframes} кадр. @ {s.fps:.1f} FPS, событий: {len(s.events)})")
        if self.listSeqs.count() > 0:
            self.listSeqs.setCurrentRow(0)

    def _run_generate_inspect(self) -> None:
        work = sessions_dir() / f"insp_{uuid.uuid4().hex[:6]}_{self.mdl.path.stem}"
        out_p = work / f"{self.mdl.path.stem}_inspect.mdl"

        def _done(res: dict[str, Any]) -> None:
            self.mdl = parse_mdl(res["mdl_path"], decode_animations=True)
            self._refresh_seq_list()
            self.edAmxx.setPlainText(res["amxx_snippet"])
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(
                self,
                "Анимация осмотра готова!",
                f"Секвенция '{res['seq_name']}' добавлена под индексом #{res['seq_index']} ({res['num_frames']} кадр. @ {res['fps']:.0f} FPS).\n"
                f"Анимировано корневых костей синхронно: {res['root_bones_animated']} (руки и оружие жёстко связаны).\n"
                f"Выберите её на нижнем таймлайне 3D-окна для просмотра!",
            )

        _run_dialog_async(
            self,
            f"Генерация анимации inspect для {self.mdl.path.name}...",
            generate_inspect_animation_for_mdl,
            _done,
            "Ошибка генерации inspect",
            self.mdl.path,
            work,
            out_p,
            preset=str(self.cbPreset.currentData() or "csgo_showcase"),
            seq_name=self.edSeqName.text().strip() or "inspect",
            fps=float(self.spFps.value()),
            num_frames=int(self.spFrames.value()),
            intensity=float(self.spIntensity.value()),
            replace_existing=self.chkReplace.isChecked(),
        )

    def _pick_donor(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите донорскую модель CS 1.6 (.mdl)", "", "CS 1.6 MDL (*.mdl *.MDL)")
        if not f:
            return
        try:
            don = parse_mdl(f, decode_animations=False)
            self.donor_mdl = don
            self.edDonor.setText(f)
            self.cbDonSeq.clear()
            for s in don.sequences:
                self.cbDonSeq.addItem(f"#{s.index:02d} {s.label} ({s.numframes}f @ {s.fps:.0f} FPS, ev={len(s.events)})", s.index)
            t_names = {b.name.lower() for b in self.mdl.bones}
            d_names = {b.name.lower() for b in don.bones}
            matched = len(t_names & d_names)
            self.lblDonCompat.setText(
                f"Донор: {don.path.name} | Совпадение костей: {matched} / {len(self.mdl.bones)} "
                f"({'ОТЛИЧНАЯ совместимость' if matched >= len(self.mdl.bones) * 0.5 else 'частичная совместимость'})"
            )
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка чтения донора", str(exc))

    def _run_transfer(self) -> None:
        if self.donor_mdl is None or self.cbDonSeq.currentData() is None:
            QMessageBox.information(self, "Перенос анимации", "Сначала выберите донорскую модель .mdl и секвенцию.")
            return
        work = sessions_dir() / f"trseq_{uuid.uuid4().hex[:6]}_{self.mdl.path.stem}"
        out_p = work / f"{self.mdl.path.stem}_seq.mdl"

        def _done(res: dict[str, Any]) -> None:
            self.mdl = parse_mdl(res["mdl_path"], decode_animations=True)
            self._refresh_seq_list()
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(
                self,
                "Анимация перенесена!",
                f"Секвенция '{res['seq_name']}' (#{res['seq_index']}, {res['frames']} кадр., событий скопировано: {res['events_copied']})\n"
                f"Сопоставлено костей: {res['matched_bones']} / {res['total_target_bones']}.",
            )

        _run_dialog_async(
            self,
            f"Перенос секвенции из {self.donor_mdl.path.name}...",
            transfer_sequence_between_mdls,
            _done,
            "Ошибка переноса анимации",
            self.mdl.path,
            self.donor_mdl.path,
            int(self.cbDonSeq.currentData()),
            work,
            out_p,
            new_seq_name=self.edDonName.text().strip() or None,
            replace_existing=self.chkDonReplace.isChecked(),
        )

    def _run_seq_action(self, action: str) -> None:
        idx = self.listSeqs.currentRow()
        if idx < 0:
            return
        work = sessions_dir() / f"seqm_{uuid.uuid4().hex[:6]}_{self.mdl.path.stem}"
        out_p = work / f"{self.mdl.path.stem}_{action}.mdl"

        def _done(res: dict[str, Any]) -> None:
            self.mdl = parse_mdl(res["mdl_path"], decode_animations=True)
            self._refresh_seq_list()
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(self, "Секвенции обновлены", f"Операция '{action}' выполнена (всего секвенций: {res['total_sequences']}).")

        _run_dialog_async(
            self,
            f"Обработка секвенции ({action})...",
            manage_mdl_sequence_action,
            _done,
            "Ошибка редактирования секвенции",
            self.mdl.path,
            idx,
            action,
            work,
            out_p,
            new_name=self.edRename.text().strip(),
        )


# ---------------------------------------------------------------------------
# v1.5.0 Feature 3: CS:GO-Style Weapon Skin Generator & Multi-Skin Pack
# ---------------------------------------------------------------------------

class WeaponSkinGeneratorDialog(QDialog):
    mdlUpdated = Signal(str)

    def __init__(self, active_mdl: MdlModel, parent=None) -> None:
        super().__init__(parent)
        self.mdl = active_mdl
        self.setWindowTitle(f"Генератор CS:GO-скинов оружия (+ мульти-скин pev_skin) — {active_mdl.path.name}")
        self.resize(980, 660)
        self._pack_chks: dict[str, QCheckBox] = {}

        lay = QVBoxLayout(self)
        mid = QHBoxLayout()

        # Left column: Skin parameters + Target texture checkboxes + Multi-skin pack picker
        left_col = QVBoxLayout()
        gb1 = QGroupBox("1. Настройка скина и износа (Float / Wear)")
        f1 = QFormLayout(gb1)

        self.cbFinish = QComboBox()
        for fk, fdata in SKIN_FINISH_PRESETS.items():
            self.cbFinish.addItem(fdata["name_ru"], fk)
        self.cbFinish.currentIndexChanged.connect(self._update_preview)
        f1.addRow("Покрытие:", self.cbFinish)

        w_row = QHBoxLayout()
        self.slWear = QSlider(Qt.Orientation.Horizontal); self.slWear.setRange(0, 100); self.slWear.setValue(8)
        self.lblWear = QLabel("0.08 (Factory New)")
        self.slWear.valueChanged.connect(self._on_wear_changed)
        w_row.addWidget(self.slWear, 1); w_row.addWidget(self.lblWear)
        f1.addRow("Износ (Float):", w_row)

        s_row = QHBoxLayout()
        self.spSeed = QSpinBox(); self.spSeed.setRange(1, 99999); self.spSeed.setValue(777)
        self.spSeed.valueChanged.connect(self._update_preview)
        bRand = QPushButton("Случайный Seed")
        bRand.clicked.connect(self._randomize_seed)
        s_row.addWidget(self.spSeed, 1); s_row.addWidget(bRand)
        f1.addRow("Pattern Seed:", s_row)

        self.slDetail = QSlider(Qt.Orientation.Horizontal); self.slDetail.setRange(0, 100); self.slDetail.setValue(68)
        self.slDetail.valueChanged.connect(self._update_preview)
        f1.addRow("Сохр. рельефа:", self.slDetail)

        self.spAngle = QSpinBox(); self.spAngle.setRange(-180, 180); self.spAngle.setSingleStep(15); self.spAngle.setValue(22); self.spAngle.setSuffix("°")
        self.spAngle.valueChanged.connect(self._update_preview)
        f1.addRow("Угол узора:", self.spAngle)
        left_col.addWidget(gb1)

        gb2 = QGroupBox("2. Текстуры модели (руки и перчатки защищены автоматически)")
        v2 = QVBoxLayout(gb2)
        self.listTex = QListWidget()
        self.listTex.setMaximumHeight(150)
        for t in self.mdl.textures:
            is_h = is_hand_texture_name(t.name)
            it = QListWidgetItem(f"{t.name} ({t.width}×{t.height})" + ("  [РУКИ — защищено]" if is_h else ""))
            it.setData(Qt.ItemDataRole.UserRole, t.index)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Unchecked if is_h else Qt.CheckState.Checked)
            self.listTex.addItem(it)
        self.listTex.itemChanged.connect(self._on_tex_selection_changed)
        self.listTex.currentRowChanged.connect(lambda _: self._update_preview())
        v2.addWidget(self.listTex)
        left_col.addWidget(gb2)

        gb3 = QGroupBox("3. Мульти-скин пак в 1 MDL ($texturegroup / pev_skin)")
        v3 = QVBoxLayout(gb3)
        grid_p = QtWidgets.QGridLayout()
        default_pack = {"fade", "gold_arabesque", "sparta_carbon", "cyber_neon"}
        for idx, (fk, fdata) in enumerate(SKIN_FINISH_PRESETS.items()):
            chk = QCheckBox(fdata["name_ru"].split(" (")[0])
            chk.setChecked(fk in default_pack)
            chk.toggled.connect(self._refresh_budget_label)
            self._pack_chks[fk] = chk
            grid_p.addWidget(chk, idx // 2, idx % 2)
        v3.addLayout(grid_p)
        self.chkKeepStock = QCheckBox("Оставить Skin 0 = Оригинал Stock")
        self.chkKeepStock.setChecked(True)
        self.chkKeepStock.toggled.connect(self._refresh_budget_label)
        v3.addWidget(self.chkKeepStock)
        self.lblBudget = QLabel("")
        self.lblBudget.setStyleSheet("color: #E8C067; font-weight: 600;")
        v3.addWidget(self.lblBudget)
        left_col.addWidget(gb3)
        mid.addLayout(left_col, 3)

        # Right column: Live Before / After 256-color GoldSrc Preview
        gbPrev = QGroupBox("Предпросмотр текстуры (8-bit 256 цветов CS 1.6)")
        vp = QVBoxLayout(gbPrev)
        self.lblPrevTitle = QLabel("Текстура: —")
        self.lblPrevBefore = QLabel("ДО")
        self.lblPrevBefore.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblPrevBefore.setMinimumSize(280, 210)
        self.lblPrevBefore.setStyleSheet("background: #14171D; border: 1px solid #353B45;")

        self.lblPrevAfter = QLabel("ПОСЛЕ (256 цв.)")
        self.lblPrevAfter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblPrevAfter.setMinimumSize(280, 210)
        self.lblPrevAfter.setStyleSheet("background: #14171D; border: 1px solid #353B45;")

        vp.addWidget(self.lblPrevTitle)
        vp.addWidget(QLabel("Оригинал:"))
        vp.addWidget(self.lblPrevBefore, 1)
        vp.addWidget(QLabel("Сгенерированный скин (квантование 256 цв.):"))
        vp.addWidget(self.lblPrevAfter, 1)
        mid.addWidget(gbPrev, 2)
        lay.addLayout(mid, 1)

        bot = QHBoxLayout()
        bApplyOne = QPushButton("Применить 1 скин мгновенно (<50 мс)")
        bApplyOne.setProperty("accent", "sparta")
        bApplyOne.clicked.connect(self._apply_single_skin)
        bBuildPack = QPushButton("Собрать мульти-скин пак (pev_skin / $texturegroup)")
        bBuildPack.setProperty("accent", "ok")
        bBuildPack.clicked.connect(self._build_multiskin)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        bot.addWidget(bApplyOne, 2)
        bot.addWidget(bBuildPack, 2)
        bot.addWidget(bClose)
        lay.addLayout(bot)

        # Select first checked weapon texture for initial preview
        for i in range(self.listTex.count()):
            if self.listTex.item(i).checkState() == Qt.CheckState.Checked:
                self.listTex.setCurrentRow(i)
                break
        self._refresh_budget_label()
        self._update_preview()

    def _on_wear_changed(self, v: int) -> None:
        wf = v / 100.0
        grade = (
            "Factory New" if wf < 0.08 else
            ("Minimal Wear" if wf < 0.16 else
             ("Field-Tested" if wf < 0.38 else
              ("Well-Worn" if wf < 0.46 else "Battle-Scarred")))
        )
        self.lblWear.setText(f"{wf:.2f} ({grade})")
        self._update_preview()

    def _randomize_seed(self) -> None:
        import random
        self.spSeed.setValue(random.randint(1, 99999))

    def _selected_tex_indices(self) -> list[int]:
        out = []
        for i in range(self.listTex.count()):
            it = self.listTex.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                out.append(int(it.data(Qt.ItemDataRole.UserRole)))
        return out

    def _on_tex_selection_changed(self, _item) -> None:
        self._refresh_budget_label()
        self._update_preview()

    def _refresh_budget_label(self) -> None:
        n_sel = len(self._selected_tex_indices())
        n_fin = sum(1 for c in self._pack_chks.values() if c.isChecked())
        extra_sets = n_fin if self.chkKeepStock.isChecked() else max(0, n_fin - 1)
        est = len(self.mdl.textures) + n_sel * extra_sets
        col = "#5CE69A" if est <= 64 else ("#F6C453" if est <= 95 else "#FF6B6B")
        self.lblBudget.setStyleSheet(f"color: {col}; font-weight: 600;")
        self.lblBudget.setText(
            f"Текстур после упаковки: {est} / 98 | Скинов (pev_skin): {n_fin + (1 if self.chkKeepStock.isChecked() else 0)} в 1 слоте precache!"
        )

    def _update_preview(self) -> None:
        if not self.mdl.textures:
            return
        from PIL import Image
        row = self.listTex.currentRow()
        tidx = int(self.listTex.item(row).data(Qt.ItemDataRole.UserRole)) if row >= 0 else 0
        tex = self.mdl.textures[min(max(0, tidx), len(self.mdl.textures) - 1)]
        self.lblPrevTitle.setText(f"Текстура: {tex.name} ({tex.width}×{tex.height})")

        fk = str(self.cbFinish.currentData() or "fade")
        tex_rgba = tex.to_rgba_array()
        skinned = generate_weapon_skin_texture(
            tex_rgba,
            finish=fk,
            wear_float=self.slWear.value() / 100.0,
            seed=int(self.spSeed.value()),
            detail_preserve=self.slDetail.value() / 100.0,
            angle_deg=float(self.spAngle.value()),
        )
        orig_pil = Image.fromarray(tex_rgba, mode="RGBA")
        q_pil = Image.fromarray(skinned[..., :3], mode="RGB").quantize(
            colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG
        ).convert("RGBA")
        self.lblPrevBefore.setPixmap(_pil_to_qpixmap(orig_pil, 280, 210))
        self.lblPrevAfter.setPixmap(_pil_to_qpixmap(q_pil, 280, 210))

    def _apply_single_skin(self) -> None:
        sel = self._selected_tex_indices()
        if not sel:
            QMessageBox.information(self, "Генератор скинов", "Отметьте хотя бы одну текстуру оружия.")
            return
        try:
            fk = str(self.cbFinish.currentData() or "fade")
            out_p = sessions_dir() / f"skin_{fk}_{uuid.uuid4().hex[:6]}_{self.mdl.path.name}"
            res = apply_weapon_skin_to_mdl(
                self.mdl.path,
                out_p,
                finish=fk,
                wear_float=self.slWear.value() / 100.0,
                seed=int(self.spSeed.value()),
                detail_preserve=self.slDetail.value() / 100.0,
                angle_deg=float(self.spAngle.value()),
                target_tex_indices=sel,
                protect_hands=False,
            )
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(
                self, "Скин применён!",
                f"Покрытие '{SKIN_FINISH_PRESETS[fk]['name_ru']}' (Float {res['wear_float']:.2f}) применено к {res['skinned_textures']} текстурам!",
            )
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка генерации скина", str(exc))

    def _build_multiskin(self) -> None:
        sel_fin = [fk for fk, c in self._pack_chks.items() if c.isChecked()]
        sel_idx = self._selected_tex_indices()
        if not sel_fin or not sel_idx:
            QMessageBox.information(self, "Мульти-скин пак", "Отметьте хотя бы 1 покрытие и 1 текстуру оружия.")
            return
        sel_names = [self.mdl.textures[i].name for i in sel_idx]
        work = sessions_dir() / f"mpack_{uuid.uuid4().hex[:6]}_{self.mdl.path.stem}"
        out_p = work / f"{self.mdl.path.stem}_pack.mdl"

        def _done(res: dict[str, Any]) -> None:
            self.mdlUpdated.emit(res["mdl_path"])
            labels_str = "\n".join(f"  pev_skin = {i}: {lbl}" for i, lbl in enumerate(res["skin_labels"]))
            QMessageBox.information(
                self,
                "Мульти-скин пак готов!",
                f"Собрано {res['skinfamilies']} скинов в 1 файле .mdl ({res['mdl_size'] // 1024} КБ, {res['total_textures']} текстур):\n\n"
                f"{labels_str}\n\nПереключайте их слева в списке «Скин (pev_skin)»!",
            )
            self.accept()

        _run_dialog_async(
            self,
            f"Сборка мульти-скин пака ({len(sel_fin)} скинов) для {self.mdl.path.name}...",
            build_multiskin_pack_in_mdl,
            _done,
            "Ошибка сборки мульти-скин пака",
            self.mdl.path,
            work,
            out_p,
            finishes=sel_fin,
            wear_float=self.slWear.value() / 100.0,
            seed=int(self.spSeed.value()),
            detail_preserve=self.slDetail.value() / 100.0,
            angle_deg=float(self.spAngle.value()),
            target_tex_names=sel_names,
            protect_hands=False,
            keep_stock_skin0=self.chkKeepStock.isChecked(),
        )


# ---------------------------------------------------------------------------
# v1.5.0 Feature 7: Deep MDL Diff Inspector (Original vs Mod)
# ---------------------------------------------------------------------------

class MdlDiffInspectorDialog(QDialog):
    compare3dRequested = Signal(str, str)

    def __init__(self, active_mdl: MdlModel | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Глубокий Diff-инспектор двух .mdl (Оригинал A vs Мод B)")
        self.resize(960, 640)
        self._report: dict[str, Any] | None = None

        lay = QVBoxLayout(self)

        fg = QFormLayout()
        row_a = QHBoxLayout()
        self.edA = QLineEdit(str(active_mdl.path) if active_mdl else "")
        self.edA.setPlaceholderText("Модель A (Оригинал / Эталон Steam CS 1.6)...")
        bPickA = QPushButton("Выбрать A...")
        bPickA.clicked.connect(lambda: self._pick_file(self.edA))
        row_a.addWidget(self.edA, 1); row_a.addWidget(bPickA)
        fg.addRow("Модель A:", row_a)

        row_b = QHBoxLayout()
        self.edB = QLineEdit()
        self.edB.setPlaceholderText("Модель B (Мод / После оптимизации или правок)...")
        bPickB = QPushButton("Выбрать B...")
        bPickB.clicked.connect(lambda: self._pick_file(self.edB))
        row_b.addWidget(self.edB, 1); row_b.addWidget(bPickB)
        fg.addRow("Модель B:", row_b)
        lay.addLayout(fg)

        bRun = QPushButton("Выполнить глубокий Diff-аудит (Геометрия / Анимации / Events 5004 / Хитбоксы / Текстуры)")
        bRun.setProperty("accent", "sparta")
        bRun.clicked.connect(self._run_diff)
        lay.addWidget(bRun)

        self.lblVerdict = QLabel("Выберите две модели .mdl и нажмите «Выполнить глубокий Diff-аудит».")
        self.lblVerdict.setWordWrap(True)
        self.lblVerdict.setStyleSheet("font-size: 13px; font-weight: 700; color: #E8C067;")
        lay.addWidget(self.lblVerdict)

        self.listAlerts = QListWidget()
        self.listAlerts.setMaximumHeight(95)
        lay.addWidget(self.listAlerts)

        self.tbl = QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels(["Категория", "Параметр", "Модель A", "Модель B", "Изменение", "Статус"])
        self.tbl.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tbl, 1)

        bot = QHBoxLayout()
        bShow3d = QPushButton("Показать A и B рядом в 3D-окне")
        bShow3d.setProperty("accent", "ok")
        bShow3d.clicked.connect(self._open_in_3d)
        bExport = QPushButton("Экспорт отчёта (.md / .txt)...")
        bExport.clicked.connect(self._export_report)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        bot.addWidget(bShow3d)
        bot.addWidget(bExport)
        bot.addStretch(1)
        bot.addWidget(bClose)
        lay.addLayout(bot)

    def _pick_file(self, ed: QLineEdit) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите файл .mdl CS 1.6", "", "CS 1.6 MDL (*.mdl *.MDL)")
        if f:
            ed.setText(f)

    def _run_diff(self) -> None:
        pa, pb = self.edA.text().strip(), self.edB.text().strip()
        if not pa or not pb or not Path(pa).is_file() or not Path(pb).is_file():
            QMessageBox.information(self, "Diff-инспектор", "Выберите оба существующих файла .mdl (Модель A и Модель B).")
            return
        try:
            rep = compare_mdl_deep(pa, pb)
            self._report = rep
            col_map = {"ok": "#5CE69A", "warn": "#F6C453", "breaking": "#FF6B6B"}
            self.lblVerdict.setStyleSheet(f"font-size: 13px; font-weight: 700; color: {col_map.get(rep['status'], '#E8C067')};")
            self.lblVerdict.setText(f"{rep['name_a']}  ↔  {rep['name_b']}  —  {rep['verdict']}")

            self.listAlerts.clear()
            if not rep["alerts"]:
                it = QListWidgetItem("[OK] Критических расхождений и сломанных индексов анимаций не обнаружено.")
                it.setForeground(QColor("#5CE69A"))
                self.listAlerts.addItem(it)
            else:
                for al in rep["alerts"]:
                    it = QListWidgetItem(f"[{al['severity'].upper()}] {al['text']}")
                    it.setForeground(QColor("#FF6B6B" if al["severity"] == "breaking" else "#F6C453"))
                    self.listAlerts.addItem(it)

            rows = rep["rows"]
            self.tbl.setRowCount(len(rows))
            for i, r in enumerate(rows):
                self.tbl.setItem(i, 0, QTableWidgetItem(r["category"]))
                self.tbl.setItem(i, 1, QTableWidgetItem(r["metric"]))
                self.tbl.setItem(i, 2, QTableWidgetItem(r["val_a"]))
                self.tbl.setItem(i, 3, QTableWidgetItem(r["val_b"]))
                self.tbl.setItem(i, 4, QTableWidgetItem(r["delta"]))
                it_s = QTableWidgetItem(r["severity"].upper())
                if r["severity"] == "breaking":
                    it_s.setForeground(QColor("#FF6B6B"))
                elif r["severity"] == "warn":
                    it_s.setForeground(QColor("#F6C453"))
                elif r["severity"] == "ok":
                    it_s.setForeground(QColor("#5CE69A"))
                self.tbl.setItem(i, 5, it_s)
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка Diff-инспектора", str(exc))

    def _open_in_3d(self) -> None:
        pa, pb = self.edA.text().strip(), self.edB.text().strip()
        if not pa or not pb or not Path(pa).is_file() or not Path(pb).is_file():
            QMessageBox.information(self, "3D Сравнение", "Сначала выберите оба файла .mdl.")
            return
        self.compare3dRequested.emit(pa, pb)
        self.accept()

    def _export_report(self) -> None:
        if not self._report:
            QMessageBox.information(self, "Экспорт Diff", "Сначала выполните сравнение двух моделей.")
            return
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить отчёт Diff", "mdl_diff_report.md", "Markdown (*.md);;Text (*.txt)")
        if not p:
            return
        Path(p).write_text(format_mdl_diff_markdown(self._report), encoding="utf-8")
        QMessageBox.information(self, "Отчёт сохранён", f"Diff-отчёт успешно записан:\n{p}")


# ---------------------------------------------------------------------------
# v1.6.0 Feature 2: GoldSrc Material Master ({masked} Defringe, Chrome, Fullbright, Additive)
# ---------------------------------------------------------------------------

class MaterialMasterDialog(QDialog):
    mdlUpdated = Signal(str)

    def __init__(self, active_mdl: MdlModel, parent=None) -> None:
        super().__init__(parent)
        self.mdl = active_mdl
        self._color_key: tuple[int, int, int] = (0, 0, 255)
        self.setWindowTitle(f"Мастер материалов GoldSrc ({'{masked}'} / Chrome / Fullbright / Additive) — {active_mdl.path.name}")
        self.resize(960, 620)

        lay = QVBoxLayout(self)
        mid = QHBoxLayout()

        # Left: target textures selector
        gbTex = QGroupBox("Текстуры модели")
        vt = QVBoxLayout(gbTex)
        self.listTex = QListWidget()
        for t in self.mdl.textures:
            it = QListWidgetItem(f"#{t.index} {t.name} ({t.width}×{t.height})")
            it.setData(Qt.ItemDataRole.UserRole, t.index)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if t.index == 0 else Qt.CheckState.Unchecked)
            self.listTex.addItem(it)
        if self.listTex.count() > 0:
            self.listTex.setCurrentRow(0)
        self.listTex.currentRowChanged.connect(lambda _: self._update_previews())
        vt.addWidget(self.listTex, 1)
        mid.addWidget(gbTex, 2)

        # Right: 3 Material Master tabs
        tabs = QTabWidget()

        # Tab 1: {masked} without #0000FF blue halo
        t_mask = QWidget()
        lm = QVBoxLayout(t_mask)
        fm = QFormLayout()
        r_png = QHBoxLayout()
        self.edPng = QLineEdit()
        self.edPng.setPlaceholderText("Выберите PNG/TGA с альфа-каналом (крылья, волосы, сетка, прицел)...")
        bPickPng = QPushButton("Выбрать PNG/TGA...")
        bPickPng.clicked.connect(self._pick_masked_png)
        r_png.addWidget(self.edPng, 1); r_png.addWidget(bPickPng)
        fm.addRow("Файл PNG/TGA:", r_png)

        self.slAlpha = QSlider(Qt.Orientation.Horizontal); self.slAlpha.setRange(10, 245); self.slAlpha.setValue(128)
        self.slAlpha.valueChanged.connect(lambda _: self._update_previews())
        fm.addRow("Порог альфы:", self.slAlpha)

        self.spDefringe = QSpinBox(); self.spDefringe.setRange(0, 6); self.spDefringe.setValue(2); self.spDefringe.setSuffix(" px")
        self.spDefringe.valueChanged.connect(lambda _: self._update_previews())
        fm.addRow("Очистка каймы:", self.spDefringe)

        r_ck = QHBoxLayout()
        self.bPickCk = QPushButton("Цвет ключа: #0000FF")
        self.bPickCk.clicked.connect(self._pick_color_key)
        self.spCkTol = QSpinBox(); self.spCkTol.setRange(5, 120); self.spCkTol.setValue(38); self.spCkTol.setPrefix("Допуск: ")
        self.spCkTol.valueChanged.connect(lambda _: self._update_previews())
        r_ck.addWidget(self.bPickCk); r_ck.addWidget(self.spCkTol)
        fm.addRow("Ключ-цвет:", r_ck)
        lm.addLayout(fm)

        self.lblMaskPrev = QLabel("Предпросмотр {masked} на шахматном фоне (0 синей каймы #0000FF)")
        self.lblMaskPrev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblMaskPrev.setMinimumSize(280, 220)
        self.lblMaskPrev.setStyleSheet("background: #14171D; border: 1px solid #353B45;")
        lm.addWidget(self.lblMaskPrev, 1)

        self.lblMaskInfo = QLabel("—")
        self.lblMaskInfo.setStyleSheet("color: #5CE69A;")
        lm.addWidget(self.lblMaskInfo)

        rm_btn = QHBoxLayout()
        bAppMaskPng = QPushButton("Импортировать PNG как чистый {masked}")
        bAppMaskPng.setProperty("accent", "sparta")
        bAppMaskPng.clicked.connect(lambda: self._apply_fx("masked_png"))
        bAppMaskCk = QPushButton("Очистить текущую по ключу ({masked})")
        bAppMaskCk.setProperty("accent", "ok")
        bAppMaskCk.clicked.connect(lambda: self._apply_fx("masked_colorkey"))
        rm_btn.addWidget(bAppMaskPng); rm_btn.addWidget(bAppMaskCk)
        lm.addLayout(rm_btn)
        tabs.addTab(t_mask, "1. {masked} без синей каймы")

        # Tab 2: Chrome Spherical Reflection Maps
        t_chr = QWidget()
        lc = QVBoxLayout(t_chr)
        fc = QFormLayout()
        self.cbChrome = QComboBox()
        for ck, cd in CHROME_PRESETS.items():
            self.cbChrome.addItem(cd["name_ru"], ck)
        self.cbChrome.currentIndexChanged.connect(lambda _: self._update_previews())
        fc.addRow("Пресет Chrome:", self.cbChrome)
        lc.addLayout(fc)

        self.lblChromePrev = QLabel("Сферическая карта Chrome (STUDIO_NF_CHROME)")
        self.lblChromePrev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblChromePrev.setMinimumSize(256, 256)
        self.lblChromePrev.setStyleSheet("background: #14171D; border: 1px solid #353B45;")
        lc.addWidget(self.lblChromePrev, 1)

        bAppChrome = QPushButton("Применить Chrome-карту к отмеченным текстурам (<50 мс)")
        bAppChrome.setProperty("accent", "sparta")
        bAppChrome.clicked.connect(lambda: self._apply_fx("chrome_preset"))
        lc.addWidget(bAppChrome)
        tabs.addTab(t_chr, "2. Chrome-карты")

        # Tab 3: Fullbright & Additive Glow
        t_fx = QWidget()
        lf = QVBoxLayout(t_fx)
        lf.addWidget(QLabel(
            "Быстрая настройка свечения в темноте и голограмм CS 1.6 для отмеченных текстур:\n"
            "• Fullbright — текстура светится на 100% даже в абсолютно тёмном тоннеле (глаза, прицелы, неон).\n"
            "• Additive — чёрный цвет становится прозрачным, светлые зоны дают свечение (ауры, лазеры, линзы)."
        ))
        self.spAddCut = QSpinBox(); self.spAddCut.setRange(0, 90); self.spAddCut.setValue(24); self.spAddCut.setPrefix("Отсечка тёмного фона для Additive: ")
        lf.addWidget(self.spAddCut)
        bFb = QPushButton("Сделать светящимся в темноте (Fullbright)")
        bFb.setProperty("accent", "sparta")
        bFb.clicked.connect(lambda: self._apply_fx("fullbright"))
        bAdd = QPushButton("Сделать голограммой / аурой (Additive)")
        bAdd.setProperty("accent", "ok")
        bAdd.clicked.connect(lambda: self._apply_fx("additive"))
        bClr = QPushButton("Сбросить спецфлаги (обычная текстура)")
        bClr.clicked.connect(lambda: self._apply_fx("clear_fx"))
        lf.addWidget(bFb); lf.addWidget(bAdd); lf.addWidget(bClr)
        lf.addStretch(1)
        tabs.addTab(t_fx, "3. Fullbright / Additive")

        mid.addWidget(tabs, 4)
        lay.addLayout(mid, 1)

        bot = QHBoxLayout()
        bot.addStretch(1)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        bot.addWidget(bClose)
        lay.addLayout(bot)

        self._update_previews()

    def _selected_indices(self) -> list[int]:
        out = []
        for i in range(self.listTex.count()):
            it = self.listTex.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                out.append(int(it.data(Qt.ItemDataRole.UserRole)))
        return out

    def _pick_masked_png(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите PNG/TGA с прозрачностью", "", "Images (*.png *.tga *.webp *.bmp)")
        if f:
            self.edPng.setText(f)
            self._update_previews()

    def _pick_color_key(self) -> None:
        c = QColorDialog.getColor(QColor(*self._color_key), self, "Выберите цвет фона для удаления")
        if c.isValid():
            self._color_key = (c.red(), c.green(), c.blue())
            self.bPickCk.setText(f"Цвет ключа: #{c.red():02X}{c.green():02X}{c.blue():02X}")
            self._update_previews()

    def _update_previews(self) -> None:
        from PIL import Image
        import numpy as np

        # Chrome preview
        ck = str(self.cbChrome.currentData() or "gold_24k")
        ch = generate_chrome_sphere_map(ck, 192, 192)
        self.lblChromePrev.setPixmap(_pil_to_qpixmap(Image.fromarray(ch["rgba"], mode="RGBA"), 240, 240))

        # Masked preview
        png_s = self.edPng.text().strip()
        rgba = None
        if png_s and Path(png_s).is_file():
            with Image.open(png_s) as im:
                rgba = np.asarray(im.convert("RGBA").resize((256, 256), Image.Resampling.LANCZOS), dtype=np.uint8)
        elif self.mdl.textures:
            r = max(0, self.listTex.currentRow())
            rgba = self.mdl.textures[min(r, len(self.mdl.textures) - 1)].to_rgba_array()
        if rgba is not None:
            res = clean_masked_png_to_goldsrc(
                rgba,
                alpha_threshold=self.slAlpha.value(),
                defringe_px=self.spDefringe.value(),
                color_key_rgb=None if (png_s and Path(png_s).is_file()) else self._color_key,
                color_key_tol=self.spCkTol.value(),
            )
            self.lblMaskPrev.setPixmap(_pil_to_qpixmap(Image.fromarray(res["preview_checker_rgba"], mode="RGBA"), 280, 220))
            self.lblMaskInfo.setText(
                f"Прозрачных: {res['transparent_pixels']} px | Очищено краевых пикселей: {res['defringed_pixels']} px | Утечек синего #0000FF: {res['blue_halo_leaks']}"
            )

    def _apply_fx(self, mode: str) -> None:
        idxs = self._selected_indices()
        if not idxs:
            QMessageBox.information(self, "Мастер материалов", "Отметьте галочкой хотя бы одну текстуру слева.")
            return
        try:
            out_p = sessions_dir() / f"mat_{mode}_{uuid.uuid4().hex[:6]}_{self.mdl.path.name}"
            res = apply_material_fx_to_mdl(
                self.mdl.path,
                out_p,
                tex_indices=idxs,
                mode=mode,
                png_path=self.edPng.text().strip() or None,
                alpha_threshold=self.slAlpha.value(),
                defringe_px=self.spDefringe.value(),
                color_key_rgb=self._color_key if mode == "masked_colorkey" else None,
                color_key_tol=self.spCkTol.value(),
                chrome_preset=str(self.cbChrome.currentData() or "gold_24k"),
                additive_black_cut=self.spAddCut.value(),
            )
            self.mdl = parse_mdl(res["mdl_path"], decode_animations=False)
            self.mdlUpdated.emit(res["mdl_path"])
            QMessageBox.information(
                self,
                "Материал применён!",
                "Обновлено текстур: " + str(res["modified_textures"]) + "\n• " + "\n• ".join(res["details"]),
            )
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка мастера материалов", str(exc))


# ---------------------------------------------------------------------------
# v1.6.0 Feature 3: Production AMX Mod X 1.10 + ReAPI (.sma) Plugin Generator
# ---------------------------------------------------------------------------

class AmxxPluginGenDialog(QDialog):
    def __init__(self, active_mdl: MdlModel | None = None, parent=None) -> None:
        super().__init__(parent)
        self.mdl = active_mdl
        self._last_filename = "sparta_plugin.sma"
        self.setWindowTitle("Генератор плагинов AMX Mod X 1.10 + ReAPI (.sma) под открытую модель")
        self.resize(960, 680)

        lay = QVBoxLayout(self)

        fg = QFormLayout()
        self.cbTpl = QComboBox()
        for tk, tl in AMXX_PLUGIN_TEMPLATES:
            self.cbTpl.addItem(tl, tk)
        self.cbTpl.currentIndexChanged.connect(self._regenerate_code)
        fg.addRow("Тип плагина:", self.cbTpl)

        row_wf = QHBoxLayout()
        self.cbWeapon = QComboBox()
        for wc, _cls, wlbl in CS16_WEAPONS:
            self.cbWeapon.addItem(f"{wlbl} ({wc})", wc)
        if active_mdl:
            g_wc = guess_weapon_const_from_filename(active_mdl.path.name)
            idx_w = self.cbWeapon.findData(g_wc)
            if idx_w >= 0:
                self.cbWeapon.setCurrentIndex(idx_w)
        self.cbWeapon.currentIndexChanged.connect(self._regenerate_code)

        self.cbFlag = QComboBox()
        for fk, fl in AMXX_ACCESS_FLAGS:
            self.cbFlag.addItem(fl, fk)
        self.cbFlag.setCurrentIndex(1)  # ADMIN_LEVEL_H default
        self.cbFlag.currentIndexChanged.connect(self._regenerate_code)
        row_wf.addWidget(self.cbWeapon, 1); row_wf.addWidget(self.cbFlag, 1)
        fg.addRow("Оружие / Флаг:", row_wf)

        row_cmd = QHBoxLayout()
        self.edCmd = QLineEdit("skins")
        self.edCmd.textChanged.connect(self._regenerate_code)
        self.spInspSeq = QSpinBox(); self.spInspSeq.setRange(0, 255)
        if active_mdl and active_mdl.sequences:
            found_i = next((s.index for s in active_mdl.sequences if "inspect" in s.label.lower()), len(active_mdl.sequences) - 1)
            self.spInspSeq.setValue(found_i)
        self.spInspSeq.valueChanged.connect(self._regenerate_code)
        row_cmd.addWidget(QLabel("Команда /")); row_cmd.addWidget(self.edCmd, 1)
        row_cmd.addWidget(QLabel("Индекс inspect:")); row_cmd.addWidget(self.spInspSeq)
        fg.addRow("Команда / Inspect:", row_cmd)

        fname = active_mdl.path.name if active_mdl else "v_custom.mdl"
        self.edVPath = QLineEdit(f"models/sparta/{fname}")
        self.edVPath.textChanged.connect(self._regenerate_code)
        self.edPPath = QLineEdit("")
        self.edPPath.setPlaceholderText("Опционально: models/sparta/p_ak47.mdl")
        self.edPPath.textChanged.connect(self._regenerate_code)
        self.edWPath = QLineEdit("")
        self.edWPath.setPlaceholderText("Опционально: models/sparta/w_ak47.mdl")
        self.edWPath.textChanged.connect(self._regenerate_code)
        fg.addRow("Путь v_ / модели:", self.edVPath)
        fg.addRow("Путь p_ (опц.):", self.edPPath)
        fg.addRow("Путь w_ (опц.):", self.edWPath)
        lay.addLayout(fg)

        self.edCode = QPlainTextEdit()
        self.edCode.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        lay.addWidget(self.edCode, 1)

        amxxpc = find_local_amxxpc()
        self.lblComp = QLabel(
            f"Локальный компилятор AMXX 1.10 найден: {amxxpc}" if amxxpc else "Локальный amxxpc.exe не найден (можно сохранить готовый .sma)."
        )
        self.lblComp.setWordWrap(True)
        self.lblComp.setStyleSheet("color: #5CE69A;" if amxxpc else "color: #F6C453;")
        lay.addWidget(self.lblComp)

        bot = QHBoxLayout()
        bGen = QPushButton("Обновить код .sma")
        bGen.clicked.connect(self._regenerate_code)
        bCompile = QPushButton("Проверить компиляцию (AMXX 1.10 + ReAPI)")
        bCompile.setProperty("accent", "sparta")
        bCompile.clicked.connect(self._test_compile)
        bSave = QPushButton("Сохранить .sma...")
        bSave.setProperty("accent", "ok")
        bSave.clicked.connect(self._save_sma)
        bCopy = QPushButton("Копировать код")
        bCopy.clicked.connect(self._copy_code)
        bClose = QPushButton("Закрыть")
        bClose.clicked.connect(self.accept)
        bot.addWidget(bGen)
        bot.addWidget(bCompile)
        bot.addWidget(bSave)
        bot.addWidget(bCopy)
        bot.addStretch(1)
        bot.addWidget(bClose)
        lay.addLayout(bot)

        # Auto-pick best template based on open MDL role
        if active_mdl:
            nl = active_mdl.path.name.lower()
            if any("inspect" in s.label.lower() for s in active_mdl.sequences):
                self.cbTpl.setCurrentIndex(1)
            elif len(active_mdl.sequences) >= 60:
                self.cbTpl.setCurrentIndex(3)
            elif nl.startswith(("hat_", "wings_", "acc_")):
                self.cbTpl.setCurrentIndex(2)
        self._regenerate_code()

    def _regenerate_code(self) -> None:
        res = generate_amxx_reapi_sma(
            self.mdl,
            template_key=str(self.cbTpl.currentData() or "weapon_skins_menu"),
            weapon_const=str(self.cbWeapon.currentData() or "WEAPON_AK47"),
            access_flag=str(self.cbFlag.currentData() or "ADMIN_LEVEL_H"),
            chat_cmd=self.edCmd.text().strip() or "skins",
            v_model_path=self.edVPath.text().strip(),
            p_model_path=self.edPPath.text().strip(),
            w_model_path=self.edWPath.text().strip(),
            inspect_seq_idx=int(self.spInspSeq.value()),
        )
        self._last_filename = res["filename"]
        self.edCode.setPlainText(res["code"])

    def _test_compile(self) -> None:
        work = sessions_dir() / f"amxx_build_{uuid.uuid4().hex[:6]}"
        work.mkdir(parents=True, exist_ok=True)
        sma_p = work / self._last_filename
        sma_p.write_text(self.edCode.toPlainText(), encoding="utf-8")

        def _done(res: dict[str, Any]) -> None:
            if res["ok"]:
                self.lblComp.setStyleSheet("color: #5CE69A; font-weight: 600;")
                self.lblComp.setText(f"УСПЕШНО СКОМПИЛИРОВАНО! Errors: {res['errors']}, Warnings: {res['warnings']} -> {res['amxx_path']}")
                QMessageBox.information(self, "Компиляция AMXX 1.10 + ReAPI: OK", f"Собрано без ошибок!\n{res['amxx_path']}\n\n{res['log'][-600:]}")
            else:
                self.lblComp.setStyleSheet("color: #FF6B6B; font-weight: 600;")
                self.lblComp.setText(f"Ошибка компиляции (Errors: {res['errors']}, Warnings: {res['warnings']})")
                QMessageBox.warning(self, "Результат компиляции AMXX", res["log"][-1400:])

        _run_dialog_async(
            self,
            f"Компиляция {self._last_filename} (AMXX 1.10 + ReAPI)...",
            compile_amxx_sma,
            _done,
            "Ошибка компилятора AMXX",
            sma_p,
        )

    def _save_sma(self) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить AMXX .sma плагин", self._last_filename, "AMXX Pawn (*.sma)")
        if not p:
            return
        Path(p).write_text(self.edCode.toPlainText(), encoding="utf-8")
        QMessageBox.information(self, "Плагин сохранён", f"Файл .sma сохранён:\n{p}")

    def _copy_code(self) -> None:
        cb = QtWidgets.QApplication.clipboard()
        if cb is not None:
            cb.setText(self.edCode.toPlainText())
        self.lblComp.setText("Код плагина .sma скопирован в буфер обмена!")


# ---------------------------------------------------------------------------
# v1.7.0: 1-Click Skin Pack Manager (20 -> 21 skins in 1 MDL, zero studiomdl limits!)
# ---------------------------------------------------------------------------

class SkinPackManagerDialog(QDialog):
    """Dead-simple visual manager to add, replace, rename, delete, or extract skins in any .mdl pack."""

    mdlUpdated = Signal(str)
    previewSubmodelRequested = Signal(int, int)  # (bp_idx, sm_idx)

    def __init__(self, mdl: MdlModel, parent=None) -> None:
        super().__init__(parent)
        self.mdl = mdl
        self.info = inspect_mdl_pack(mdl)
        self.target_bp_idx = int(self.info["primary_bp_idx"])
        self._slots: list[dict[str, Any]] = []
        self._dirty = False

        self.setWindowTitle(f"Менеджер пака скинов — {mdl.path.name}")
        self.resize(920, 620)

        lay = QVBoxLayout(self)

        # Beginner-friendly header banner
        self.lblHint = QLabel(
            "Всё просто: нажмите «➕ Добавить скин (.mdl)», выберите новый скин игрока или оружия "
            "и нажмите «💾 Сохранить пак». Старые скины, хитбоксы и все анимации останутся нетронутыми!"
        )
        self.lblHint.setWordWrap(True)
        self.lblHint.setStyleSheet(
            "background: #1B2432; border: 1px solid #354763; border-radius: 6px; "
            "padding: 8px 10px; color: #DCE6F5; font-size: 12px;"
        )
        lay.addWidget(self.lblHint)

        top_bar = QHBoxLayout()
        self.lblSummary = QLabel("")
        self.lblSummary.setWordWrap(True)
        self.lblSummary.setStyleSheet("font-weight: 700; font-size: 13px; color: #F6C453;")
        top_bar.addWidget(self.lblSummary, 1)

        self.cbBodypart = QComboBox()
        for bp in self.info["bodyparts"]:
            self.cbBodypart.addItem(f"Группа: {bp['name']} ({len(bp['submodels'])} слотов)", bp["index"])
        self.cbBodypart.setCurrentIndex(self.target_bp_idx)
        self.cbBodypart.currentIndexChanged.connect(self._on_bodypart_changed)
        if len(self.info["bodyparts"]) <= 1:
            self.cbBodypart.setVisible(False)
        top_bar.addWidget(self.cbBodypart)
        lay.addLayout(top_bar)

        # Main split: Table of skins (left) + Big friendly action buttons (right)
        body = QHBoxLayout()

        self.tbl = QTableWidget(0, 5)
        self.tbl.setHorizontalHeaderLabels(["№ (pev_body)", "Название скина", "Полигоны", "Текстуры", "Статус"])
        self.tbl.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.verticalHeader().setVisible(False)
        hdr = self.tbl.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl.currentCellChanged.connect(self._on_row_selected)
        body.addWidget(self.tbl, 1)

        act_col = QVBoxLayout()
        act_col.setSpacing(8)

        bAdd = QPushButton("➕ Добавить скин (.mdl)")
        bAdd.setMinimumHeight(40)
        bAdd.setProperty("accent", "sparta")
        bAdd.setToolTip("Добавить один или сразу несколько новых скинов в конец этого пака (например, 21-й скин)")
        bAdd.clicked.connect(self._add_skins)

        bReplace = QPushButton("🔄 Заменить этот скин")
        bReplace.setMinimumHeight(34)
        bReplace.setToolTip("Поставить новый .mdl ровно на место выбранного номера — номера остальных скинов не собьются")
        bReplace.clicked.connect(self._replace_skin)

        bRename = QPushButton("✏ Переименовать")
        bRename.setMinimumHeight(32)
        bRename.clicked.connect(self._rename_skin)

        bDelete = QPushButton("🗑 Удалить скин")
        bDelete.setMinimumHeight(32)
        bDelete.setToolTip("Удалить выбранный скин (можно оставить пустой слот, чтобы не сбить номера на сервере)")
        bDelete.clicked.connect(self._delete_skin)

        bExtract = QPushButton("📤 Вытащить в отдельный .mdl")
        bExtract.setMinimumHeight(32)
        bExtract.setToolTip("Сохранить выбранный скин из пака как обычный отдельный .mdl файл")
        bExtract.clicked.connect(self._extract_skin)

        bCopyIds = QPushButton("📋 Скопировать номера (pev_body)")
        bCopyIds.setMinimumHeight(32)
        bCopyIds.setToolTip("Скопировать список номеров скинов для настройки плагина на сервере CS 1.6")
        bCopyIds.clicked.connect(self._copy_body_list)

        for btn in (bAdd, bReplace, bRename, bDelete, bExtract, bCopyIds):
            btn.setMinimumWidth(235)
            act_col.addWidget(btn)
        act_col.addStretch(1)

        body.addLayout(act_col)
        lay.addLayout(body, 1)

        # Simple safe option for classic CS 1.6 ~100-texture cap
        self.chkPackAtlas = QCheckBox(
            "Сжимать текстуры новых скинов в 1 атлас (экономит лимит ~100 текстур в CS 1.6 — рекомендуется для больших паков)"
        )
        self.chkPackAtlas.setChecked(bool(self.info["should_recommend_atlas"]))
        lay.addWidget(self.chkPackAtlas)

        # Bottom Save bar
        bot = QHBoxLayout()
        bSaveAs = QPushButton("💾 Сохранить как новый файл...")
        bSaveAs.setMinimumHeight(36)
        bSaveAs.clicked.connect(lambda: self._save_pack(save_as=True))

        bSave = QPushButton("💾 Сохранить готовый пак (.mdl)")
        bSave.setMinimumHeight(38)
        bSave.setProperty("accent", "ok")
        bSave.setToolTip("Сохранить изменения в текущий файл (автоматически создаётся резервная копия .bak)")
        bSave.clicked.connect(lambda: self._save_pack(save_as=False))

        bClose = QPushButton("Закрыть")
        bClose.setMinimumHeight(36)
        bClose.clicked.connect(self.accept)

        bot.addWidget(bSaveAs)
        bot.addWidget(bSave)
        bot.addStretch(1)
        bot.addWidget(bClose)
        lay.addLayout(bot)

        self._load_slots_for_bp(self.target_bp_idx)

    def _load_slots_for_bp(self, bp_idx: int) -> None:
        self.target_bp_idx = bp_idx
        self._slots = []
        if 0 <= bp_idx < len(self.info["bodyparts"]):
            bp = self.info["bodyparts"][bp_idx]
            for sm in bp["submodels"]:
                self._slots.append({
                    "kind": "blank" if sm["is_blank"] else "keep",
                    "orig_sm_idx": sm["index"],
                    "name": sm["name"],
                    "tris": sm["tris"],
                    "tex_count": sm["tex_count"],
                    "status": "⬜ Пустой слот (blank)" if sm["is_blank"] else "Есть в паке",
                })
        self._dirty = False
        self._refresh_table()

    def _on_bodypart_changed(self, idx: int) -> None:
        bp_idx = int(self.cbBodypart.itemData(idx) or 0)
        self._load_slots_for_bp(bp_idx)

    def _refresh_table(self, select_row: int | None = None) -> None:
        bp_base = 1
        if 0 <= self.target_bp_idx < len(self.info["bodyparts"]):
            bp_base = max(1, int(self.info["bodyparts"][self.target_bp_idx]["base"]))

        self.tbl.setRowCount(len(self._slots))
        real_skins = 0
        new_count = 0
        est_added_tex = 0
        for row, sl in enumerate(self._slots):
            body_val = row * bp_base
            is_blank = (sl["kind"] == "blank")
            if not is_blank:
                real_skins += 1
            if sl["kind"] == "donor":
                new_count += 1
                est_added_tex += 1 if sl.get("pack_atlas") else int(sl.get("tex_count", 1))

            it_id = QTableWidgetItem(str(body_val))
            it_id.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_nm = QTableWidgetItem(sl["name"] + ("  (пустой)" if is_blank else ""))
            it_tr = QTableWidgetItem("—" if is_blank else f"{int(sl.get('tris', 0)):,}".replace(",", " "))
            it_tr.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            tex_lbl = "—" if is_blank else (
                "1 (атлас)" if (sl["kind"] == "donor" and sl.get("pack_atlas")) else str(sl.get("tex_count", "?"))
            )
            it_tx = QTableWidgetItem(tex_lbl)
            it_tx.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_st = QTableWidgetItem(str(sl.get("status", "Есть в паке")))

            if sl["kind"] == "donor":
                for it in (it_id, it_nm, it_tr, it_tx, it_st):
                    it.setForeground(QColor("#5CE69A"))
            elif is_blank:
                for it in (it_id, it_nm, it_tr, it_tx, it_st):
                    it.setForeground(QColor("#8C99AD"))

            self.tbl.setItem(row, 0, it_id)
            self.tbl.setItem(row, 1, it_nm)
            self.tbl.setItem(row, 2, it_tr)
            self.tbl.setItem(row, 3, it_tx)
            self.tbl.setItem(row, 4, it_st)

        est_tex = self.info["total_textures"] + est_added_tex
        tex_ok = "✅" if est_tex <= CS16_SAFE_TEXTURE_LIMIT else "⚠️ много (включите атлас!)"
        blanks = len(self._slots) - real_skins
        extra = f" | Новых/изменённых: {new_count}" if new_count else ""
        self.lblSummary.setText(
            f"Пак: {self.mdl.path.name}  |  Скинов: {real_skins}"
            + (f" (+{blanks} пуст.)" if blanks else "")
            + f"  |  Текстур: ~{est_tex} / {CS16_SAFE_TEXTURE_LIMIT} {tex_ok}"
            + f"  |  {self.info['file_size_mb']} МБ{extra}"
        )
        if select_row is not None and 0 <= select_row < self.tbl.rowCount():
            self.tbl.selectRow(select_row)

    def _on_row_selected(self, row: int, _col: int, _pr: int, _pc: int) -> None:
        if 0 <= row < len(self._slots):
            sl = self._slots[row]
            if sl["kind"] == "keep" and sl.get("orig_sm_idx") is not None:
                self.previewSubmodelRequested.emit(self.target_bp_idx, int(sl["orig_sm_idx"]))

    def _pick_donor_slot_info(self, mdl_path: str) -> dict[str, Any] | None:
        p = Path(mdl_path)
        try:
            dm = parse_mdl(p, decode_animations=False)
        except Exception as exc:
            QMessageBox.warning(self, "Не удалось открыть скин", f"{p.name}:\n{exc}")
            return None

        donor_bp_idx = None
        donor_sm_idx = None
        default_name = p.stem
        tris = dm.total_triangles()
        tex_cnt = len(dm.textures)

        choices = list_donor_skin_choices(p)
        if choices:
            labels = [c["label"] for c in choices]
            picked, ok = QInputDialog.getItem(
                self,
                "В файле несколько скинов",
                f"В файле «{p.name}» уже несколько скинов ({len(choices)} шт.).\nКакой именно добавить?",
                labels,
                0,
                False,
            )
            if not ok:
                return None
            ch = choices[labels.index(picked)]
            donor_bp_idx = ch["bp_idx"]
            donor_sm_idx = ch["sm_idx"]
            default_name = ch["name"] or p.stem
            tris = ch["tris"]
        else:
            # Default pev_body=0 tris count
            tris = sum(bp.submodels[0].numtris for bp in dm.bodyparts if bp.submodels) or dm.total_triangles()

        return {
            "kind": "donor",
            "path": str(p),
            "name": default_name,
            "donor_bp_idx": donor_bp_idx,
            "donor_sm_idx": donor_sm_idx,
            "tris": tris,
            "tex_count": tex_cnt,
            "pack_atlas": self.chkPackAtlas.isChecked(),
            "atlas_max_dim": 512,
        }

    def _add_skins(self) -> None:
        start_dir = str(self.mdl.path.parent)
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Выберите 1 или несколько скинов (.mdl) для добавления в пак",
            start_dir,
            "CS 1.6 MDL (*.mdl *.MDL)",
        )
        if not files:
            return
        added = 0
        for f in files:
            info = self._pick_donor_slot_info(f)
            if info is None:
                continue
            info["status"] = "➕ Новый (будет добавлен)"
            self._slots.append(info)
            added += 1
        if added:
            self._dirty = True
            self._refresh_table(select_row=len(self._slots) - 1)

    def _replace_skin(self) -> None:
        row = self.tbl.currentRow()
        if not (0 <= row < len(self._slots)):
            QMessageBox.information(self, "Замена скина", "Сначала выберите скин в таблице слева.")
            return
        f, _ = QFileDialog.getOpenFileName(
            self,
            f"Выберите новый .mdl вместо «{self._slots[row]['name']}» (слот #{row})",
            str(self.mdl.path.parent),
            "CS 1.6 MDL (*.mdl *.MDL)",
        )
        if not f:
            return
        info = self._pick_donor_slot_info(f)
        if info is None:
            return
        info["status"] = "🔄 Заменён (номер сохранится)"
        self._slots[row] = info
        self._dirty = True
        self._refresh_table(select_row=row)

    def _rename_skin(self) -> None:
        row = self.tbl.currentRow()
        if not (0 <= row < len(self._slots)):
            QMessageBox.information(self, "Переименование", "Сначала выберите скин в таблице.")
            return
        cur = self._slots[row]["name"]
        new_nm, ok = QInputDialog.getText(self, "Переименовать скин", "Новое имя скина (латиница без пробелов):", text=cur)
        if ok and new_nm.strip():
            self._slots[row]["name"] = new_nm.strip()
            if self._slots[row]["kind"] == "keep":
                self._slots[row]["status"] = "✏ Переименован"
            self._dirty = True
            self._refresh_table(select_row=row)

    def _delete_skin(self) -> None:
        row = self.tbl.currentRow()
        if not (0 <= row < len(self._slots)):
            QMessageBox.information(self, "Удаление скина", "Сначала выберите скин в таблице.")
            return
        if len(self._slots) <= 1:
            QMessageBox.warning(self, "Удаление скина", "Нельзя удалить последний оставшийся слот в модели.")
            return
        name = self._slots[row]["name"]
        box = QMessageBox(self)
        box.setWindowTitle("Как удалить скин?")
        box.setText(f"Удалить скин #{row} «{name}»?")
        box.setInformativeText(
            "Если этот пак уже стоит на сервере CS 1.6, лучше оставить пустой слот (blank) — "
            "тогда номера pev_body всех остальных скинов НЕ собьются!"
        )
        b_blank = box.addButton("Оставить пустой слот (безопасно)", QMessageBox.ButtonRole.AcceptRole)
        b_full = box.addButton("Удалить строку полностью", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked == b_blank:
            self._slots[row] = {
                "kind": "blank",
                "name": "blank",
                "tris": 0,
                "tex_count": 0,
                "status": "⬜ Очищен (номера сохранены)",
            }
            self._dirty = True
            self._refresh_table(select_row=row)
        elif clicked == b_full:
            self._slots.pop(row)
            self._dirty = True
            self._refresh_table(select_row=min(row, len(self._slots) - 1))

    def _extract_skin(self) -> None:
        row = self.tbl.currentRow()
        if not (0 <= row < len(self._slots)):
            QMessageBox.information(self, "Извлечение скина", "Сначала выберите скин в таблице.")
            return
        sl = self._slots[row]
        if sl["kind"] != "keep":
            QMessageBox.information(self, "Извлечение скина", "Извлечь можно скин, который уже сохранён в паке.")
            return
        default_out = str(self.mdl.path.parent / f"{sl['name']}.mdl")
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить скин как отдельный .mdl", default_out, "CS 1.6 MDL (*.mdl)")
        if not out_p:
            return

        def _done(res: dict[str, Any]) -> None:
            QMessageBox.information(
                self,
                "Скин извлечён!",
                f"Готово! Скин «{sl['name']}» сохранён как отдельный файл:\n{res['mdl_path']}\n\n"
                f"Размер: {res['mdl_size'] / (1024 * 1024):.2f} МБ | Текстур: {res['texture_count']} | Анимаций: {res['sequences_count']}",
            )

        _run_dialog_async(
            self,
            f"Извлечение скина «{sl['name']}» в отдельный .mdl...",
            extract_submodel_binary,
            _done,
            "Ошибка извлечения скина",
            self.mdl.path,
            self.target_bp_idx,
            int(sl["orig_sm_idx"]),
            out_p,
        )

    def _copy_body_list(self) -> None:
        bp_base = 1
        if 0 <= self.target_bp_idx < len(self.info["bodyparts"]):
            bp_base = max(1, int(self.info["bodyparts"][self.target_bp_idx]["base"]))
        lines = [f"{self.mdl.path.name} — номера скинов (pev_body):"]
        for row, sl in enumerate(self._slots):
            tag = " [пустой]" if sl["kind"] == "blank" else ""
            lines.append(f"  pev_body = {row * bp_base:<3d} -> {sl['name']}{tag}")
        cb = QtWidgets.QApplication.clipboard()
        if cb is not None:
            cb.setText("\n".join(lines) + "\n")
        QMessageBox.information(self, "Скопировано", "Список всех номеров pev_body скопирован в буфер обмена!")

    def _save_pack(self, save_as: bool = False) -> None:
        # Propagate current atlas checkbox to all newly added/replaced donor slots
        pack_atlas = self.chkPackAtlas.isChecked()
        prepared_slots: list[dict[str, Any]] = []
        for sl in self._slots:
            entry = dict(sl)
            if entry["kind"] == "donor":
                entry["pack_atlas"] = pack_atlas
            prepared_slots.append(entry)

        if save_as:
            default_out = str(self.mdl.path.with_name(f"{self.mdl.path.stem}_updated.mdl"))
            out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить обновлённый пак скинов (.mdl)", default_out, "CS 1.6 MDL (*.mdl)")
            if not out_p:
                return
            create_bak = False
        else:
            out_p = str(self.mdl.path)
            create_bak = True

        def _done(res: dict[str, Any]) -> None:
            self.mdlUpdated.emit(res["mdl_path"])
            new_idx = len(prepared_slots) - 1
            for i in range(len(prepared_slots) - 1, -1, -1):
                if prepared_slots[i]["kind"] == "donor":
                    new_idx = i
                    break
            self.previewSubmodelRequested.emit(self.target_bp_idx, new_idx)

            details = [
                f"Файл: {res['mdl_path']}",
                f"Скинов в паке: {res['non_blank_count']} (всего слотов: {res['submodel_count']})",
                f"Текстур: {res['old_texture_count']} → {res['texture_count']} / {CS16_SAFE_TEXTURE_LIMIT}",
                f"Размер: {res['old_size'] / (1024 * 1024):.2f} МБ → {res['mdl_size'] / (1024 * 1024):.2f} МБ",
                f"Анимаций сохранено: {res['sequences_count']}",
            ]
            if res["donor_reports"]:
                details.append("")
                for dr in res["donor_reports"]:
                    flags_txt = []
                    if dr.get("used_atlas"):
                        flags_txt.append("атлас")
                    if dr.get("auto_decimated"):
                        flags_txt.append("авто-сжатие <=2048 верш.")
                    extra_s = f" ({', '.join(flags_txt)})" if flags_txt else ""
                    details.append(f"  + {dr['name']}: {dr['tris']} полиг., {dr['verts']} верш.{extra_s}")
            if create_bak:
                details.append("\nРезервная копия старого файла (.bak) сохранена рядом.")
            QMessageBox.information(self, "Пак скинов успешно сохранён!", "\n".join(details))
            self.accept()

        _run_dialog_async(
            self,
            f"Сборка пака скинов ({len(prepared_slots)} слотов)...",
            build_pack_edit_mdl,
            _done,
            "Ошибка сохранения пака скинов",
            self.mdl.path,
            self.target_bp_idx,
            prepared_slots,
            out_p,
            create_backup=create_bak,
        )


# ---------------------------------------------------------------------------
# v3.0.0: Beginner-Friendly Categorized Quick Start Hub ("Что вы хотите сделать?")
# ---------------------------------------------------------------------------

QUICK_START_CATEGORIES: list[tuple[str, list[tuple[str, str, str]]]] = [
    ("👤 Модели и Скины CS 1.6", [
        ("overlay_meshes", "🎭 Грим, Свечение и Слои мешей (Плазма / Неон)", "Новые меши со своими текстурами поверх модели (Fullbright / Additive / Masked) — оригинал не трогается!"),
        ("decal_3d_proj", "🎯 3D-Проекция PNG прямо по 3D-модели", "Бесшовное наложение PNG/логотипа через все швы UV и несколько текстур — в слой Fullbright или на базу!"),
        ("animated_glow", "🌊 Живая плазма и Анимированное свечение", "Переливы плазмы, неон, огонь, RGB (4–16 кадров SkinFamilies .mdl + ReAPI плагин + баннер +0..+9)!"),
        ("bone_rig_paint", "🦴 3D-Кисть привязки костей + Тест позы + T/A-pose (NEW v3.5)", "Исправить рвущиеся плечи и локти в 3D (кисть + 1-клик остров + L↔R зеркало + живой тест анимации)!"),
        ("texture_remaster", "✨ HD-Ремастер старых текстур CS 1.6 До/После (NEW v3.5)", "Апскейл 128/256 → 512px без мыла + 6 фактур (металл, карбон, ткань, золото) + ползунок До/После!"),
        ("anim_donor", "🎬 Донор анимаций (v_A → v_B) и Твикер поз (NEW v3.5)", "Перенос draw/reload/inspect + 5004 с донора, настройка высоты/поворота, дыхания и отдачи без studiomdl!"),
        ("combat_sim", "🔫 Симулятор боя 1-го лица + Тест в CS 1.6 (NEW v3.5)", "HUD CS 1.6, стрельба, отдача, дульная вспышка, звук 5004 и 1-клик запуск в безопасной cstrike_addon/!"),
        ("cso_adapter", "🧬 Адаптер CSO / CS:CZ / CS:GO / Mixamo → CS 1.6", "Пересадка на 55-костный скелет (111 анимаций + 21 хитбокс), сжатие ≤512px, вшивка *T.mdl и фикс звуков!"),
        ("skin_pack", "📦 Пак скинов (+21-й скин / заменить / удалить)", "Добавить новый скин в готовый пак (cs-sparta_ct_1.mdl) за 2 клика без studiomdl!"),
        ("skin_kitbash", "👕 Вшить шапку / крылья / рюкзак в скин (без Blender)", "Намертво привязать аксессуар к голове или спине игрока — 0 лишних precache!"),
        ("team_recolor", "🎨 Перекрасить скин (T / CT / VIP / SPARTA)", "Быстро перекрасить модель игрока или оружия с сохранением теней и кожи."),
        ("decal_logo", "✏️ Нанести рекламу / логотип ровно на модель", "1 клик: Спина, Грудь, Оружие — ровный горизонт и обёртка по изгибу!"),
        ("weapon_skins", "🔫 CS:GO-скины на оружие и осмотр (F)", "Fade, Doppler, Gold Arabesque + анимация осмотра Inspect по кнопке F."),
        ("port_3d", "📥 Перенести 3D-модель (GLB / FBX / OBJ → CS 1.6)", "Автоконвертация моделей CS:GO / Sketchfab с запеканием PBR в 256 цветов."),
        ("optimize", "⚡ Сжать тяжёлую модель (убрать лаги и вес)", "Уменьшить полигоны QEM без потери вида и без артефактов на костях."),
        ("doctor_fairplay", "🩺 Починить сломанный .mdl / проверить хитбоксы", "Исправить $bbox, вшить *T.mdl, снять защиту и проверить честность хитбоксов."),
        ("skin_readability", "👕 Мастер читаемости скинов команд (ESL / Неон-кант) (NEW v3.7)", "Тест видимости в тёмном тоннеле (0–100) + 1-клик Fullbright-акценты команды (T/CT/ESL/VIP) без порчи базовых текстур!"),
        ("mdl_geom_doctor", "📐 Доктор посадки на пол (Z=-36.5) и хитбоксов .mdl (NEW v3.7)", "Чинит проваливающиеся в пол модели и «не регает»: авто-сдвиг корневой кости и точная подгонка хитбоксов по телу!"),
    ]),
    ("🎞 Спрайты, Прицелы и Спреи", [
        ("hud_icon_editor", "🔫 Редактор HUD-иконок и Killfeed (640hud*.spr + weapon_*.txt) (NEW v3.7)", "Сетка слотов поверх 640hud*.spr + генерация иконки прямо из 3D-модели .mdl (авто-вырезка рук v_*) или PNG!"),
        ("sprite_studio", "🎞 Редактор спрайтов (.spr): карты, 360°, сетки, видео", "Фото карт в .spr, Sprite Sheet, 3D→360°, вырезка фона, ранги и анимации!"),
        ("crosshair_studio", "🎯 Мастер прицелов и AWP-сеток (.spr + weapon_*.txt)", "Крест, точка Red-Dot, CS2, снайперская сетка AWP с проверкой на de_dust2."),
        ("spray_creator", "🎨 Конструктор спреев CS 1.6 (tempdecal.wad)", "Цветной прозрачный спрей строго в лимите ≤ 12288 px (не слетает в лямбду!)."),
    ]),
    ("🗺️ Карты, Небо и Звуки", [
        ("bsp_ad_cleaner", "🧹 Убрать чужую рекламу с карты .bsp и вставить свою (NEW v3.7)", "Автопоиск чужих баннеров/щитов/логотипов + авто-зеркало 180° + встроенный генератор баннера + чистка .txt и копия .res!"),
        ("bsp_batch_ads", "📦 Пакетная очистка и ребрендинг всей папки maps/*.bsp (NEW v3.7)", "Сканирует сразу 20–50 карт, ставит единый бренд сервера на все карты с рекламой и собирает FastDL .bz2 пак!"),
        ("bsp_entities", "🔬 Редактор Entities карты .bsp («Рентген» без Hammer/ripent) (NEW v3.7)", "Убрать музыку ambient_generic, спрайты, поправить зоны покупок, двери, game_player_equip и любые поля без перекомпиляции!"),
        ("bsp_overview", "🗺️ Генератор 2D-радара карты (overviews/<map>.bmp + .txt) (NEW v3.7)", "Точный ортографический 2D-радар 1024×768 из 3D-геометрии .bsp с калибровкой ZOOM/ORIGIN и метками T/CT/A/B!"),
        ("bsp_spawns_csdm", "🎯 Редактор спавнов .bsp + экспорт CSDM (*.spawns.cfg) (NEW v3.7)", "Проверка каждого спавна T/CT по BSP-дереву коллизий (32×32×72), запись в .bsp и экспорт/импорт DeathMatch CSDM!"),
        ("bsp_embed_wads", "📦 Вшить внешние .wad внутрь .bsp (Анти-краш Couldn't open *.wad) (NEW v3.7)", "Эффект -nowadtextures без перекомпиляции: вшивает текстуры из .wad прямо в .bsp и чистит worldspawn — 0 вылетов!"),
        ("bsp_studio", "🗺️ Карты .bsp: Зима/Ночь, Спавны 32+, .res ZIP и Щиты", "1-клик Сезонный рескин карт (.bsp/.wad: Зима, Кибер-Ночь, Хэллоуин), спавны 32+, Lightmap, .res ZIP и щиты!"),
        ("skybox_studio", "🌌 Генератор и 3D-просмотрщик Неба (Skybox .tga)", "6 красивых небес или ваша 360°-панорама → 6 готовых файлов cstrike/gfx/env/."),
        ("sound_studio", "🔊 Звуковая студия CS 1.6 (MP3 / WAV → GoldSrc WAV)", "Музыка конца раунда и звуки: обрезка на волне, громкость, 22050 Hz Mono!"),
    ]),
    ("🚀 Сервер, FastDL, Плагины и Пресеты", [
        ("fps_profiler", "📊 Профайлер «FPS и вес сборки» (ТОП-20 + 1-клик оптимизация) (NEW v3.7)", "Находит ТОП-20 пожирателей FPS и трафика FastDL в cstrike/ и оптимизирует модели (Lossless QEM) + WAV в 1 клик!"),
        ("maps_preflight", "✅ Pre-Flight аудит всех карт maps/*.bsp (+ .res / mapcycle.txt) (NEW v3.7)", "Проверяет всю папку карт на краши (.wad, модели, 6 граней неба, Linux регистр, <32 спавнов) и строит .res / mapcycle!"),
        ("motd_builder", "📄 Конструктор motd.txt (эмулятор CS 1.6 + лимит 1536 байт) (NEW v3.7)", "Шаблоны Приветствие/Правила/VIP, живое превью, строгий счётчик 1536 байт SVC_MOTD, сжатие HTML и веб-редирект!"),
        ("hats_pack", "🎩 Конструктор пака шапок / крыльев (1 Precache + /hats) (NEW v3.5)", "1..40 шапок/масок/крыльев → 1 sparta_hats_pack.mdl (= 1 слот precache) + готовый ReAPI плагин /hats + ZIP!"),
        ("fastdl_manager", "🌐 Менеджер FastDL: .bz2 зеркало + Linux-аудит + URL-тест (NEW v3.5)", "Инкрементальная сборка .bz2 зеркала, аудит Linux-регистра и живой тест sv_downloadurl (200 OK / 404 / 503)!"),
        ("weapon_pack", "🔫 Конструктор кастомного оружия «под ключ»", "v_/p_/w_ + авто-конвертация WAV + HUD-спрайт (.spr/.txt) + готовый ReAPI .sma/.amxx и ZIP cstrike/!"),
        ("server_auditor", "🚀 Ревизор сборки сервера cstrike/ (+Авто-починка)", "Найдёт битые WAV, *T.mdl, >512 precache и тяжёлые файлы — и починит в 1 клик!"),
        ("amxx_plugin", "🔌 Генератор плагинов AMXX 1.10 + ReAPI (.sma)", "Готовый компилируемый плагин под ваши скины, аксессуары или спрайты."),
        ("mcp_server", "🤖 MCP-сервер для ИИ-агентов (23 инструмента + Headless 3D) (NEW v3.7)", "Подключите студию к Claude, Cursor, Codex или Antigravity по stdio (--mcp): 23 инструмента для MDL, BSP, WAD, FastDL и сервера!"),
        ("hl1_profile", "☢️ Поддержка Half-Life 1 (valve/) и профили GoldSrc (NEW v3.6)", "Переключение CS 1.6 ↔ Half-Life 1 (valve/), автопоиск моделей/карт HL1 и корректная валидация NPC и оружия valve/!"),
        ("presets_updates", "✨ Пресеты сообщества (.s3dpreset) и Обновления GitHub", "10 готовых пресетов сообщества (экспорт/импорт .s3dpreset) + проверка новых версий на GitHub Releases!"),
    ]),
]

QUICK_START_ACTIONS: list[tuple[str, str, str]] = [
    item for _cat, items in QUICK_START_CATEGORIES for item in items
]


class QuickStartWizardDialog(QDialog):
    """Simple, zero-jargon categorized Russian task hub for CS 1.6 beginners & server owners."""

    actionChosen = Signal(str)

    def __init__(self, current_model_name: str = "", simple_mode: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("SPARTA 3D Model Studio PRO — Центр задач")
        self.resize(950, 710)

        from sparta_studio.ui.icons import QUICK_ACTION_ICONS, get_icon, make_brand_badge_pixmap
        import textwrap

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        # Hero Header Strip
        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(12)
        badge = QLabel()
        badge.setPixmap(make_brand_badge_pixmap(42))
        badge.setFixedSize(44, 44)
        hdr_row.addWidget(badge)

        hdr_col = QVBoxLayout()
        hdr_col.setSpacing(2)
        title = QLabel("Что вы хотите сделать?")
        title.setStyleSheet("font-size: 17px; font-weight: 700; color: #F5F8FD;")
        sub_txt = (
            f"Открыта модель: {current_model_name}  ·  Выберите задачу ниже — инструмент откроется сразу"
            if current_model_name
            else "Выберите задачу ниже или перетащите .mdl / .spr / .bsp / .mp3 / .wav / .wad прямо в окно"
        )
        sub = QLabel(sub_txt)
        sub.setStyleSheet("color: #93A5C0; font-size: 11.5px;")
        hdr_col.addWidget(title)
        hdr_col.addWidget(sub)
        hdr_row.addLayout(hdr_col, 1)

        # Live Search Input
        self.edSearch = QLineEdit()
        self.edSearch.setPlaceholderText("Поиск инструмента (плазма, звук, карта, спрайт...)")
        self.edSearch.setFixedWidth(280)
        self.edSearch.setMinimumHeight(34)
        self.edSearch.setClearButtonEnabled(True)
        self.edSearch.textChanged.connect(self._filter_cards)
        hdr_row.addWidget(self.edSearch)
        lay.addLayout(hdr_row)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(2, 4, 6, 4)
        bl.setSpacing(10)

        self._cat_widgets: list[tuple[QLabel, list[tuple[QPushButton, str]]]] = []
        for cat_title, items in QUICK_START_CATEGORIES:
            # Strip leading emoji for crisp uppercase section header
            clean_cat = cat_title.split(" ", 1)[1] if " " in cat_title else cat_title
            c_lbl = QLabel(clean_cat.upper())
            c_lbl.setStyleSheet(
                "font-size: 10.5px; font-weight: 700; color: #8DA2C0; "
                "letter-spacing: 0.8px; padding-top: 6px; padding-bottom: 2px;"
            )
            bl.addWidget(c_lbl)
            grid = QGridLayout()
            grid.setSpacing(8)
            tot = len(items)
            cat_btns: list[tuple[QPushButton, str]] = []
            for idx, (key, heading, desc) in enumerate(items):
                clean_h = heading.split(" ", 1)[1] if " " in heading else heading
                wrapped_desc = textwrap.fill(desc, width=44)
                b = QPushButton(f"{clean_h}\n{wrapped_desc}")
                ic_name, ic_acc = QUICK_ACTION_ICONS.get(key, ("hub", "#F0BA49"))
                b.setIcon(get_icon(ic_name, "#E3ECF9", 21, ic_acc))
                b.setIconSize(QtCore.QSize(22, 22))
                b.setMinimumHeight(84)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setStyleSheet(
                    f"QPushButton {{ text-align: left; padding: 8px 11px; font-size: 11px; "
                    f"background: #131A26; border: 1px solid #222E42; border-left: 3px solid {ic_acc}; "
                    f"border-radius: 9px; color: #EAF1FC; }} "
                    f"QPushButton:hover {{ background: #1B2536; border-color: {ic_acc}; color: #FFFFFF; }}"
                )
                b.clicked.connect(lambda _=False, k=key: self._pick(k))
                if tot % 2 == 1 and idx == tot - 1:
                    grid.addWidget(b, idx // 2, 0, 1, 2)
                else:
                    grid.addWidget(b, idx // 2, idx % 2)
                cat_btns.append((b, f"{heading} {desc} {clean_cat}".lower()))
            self._cat_widgets.append((c_lbl, cat_btns))
            bl.addLayout(grid)

        bl.addStretch(1)
        scroll.setWidget(body)
        lay.addWidget(scroll, 1)

        bot = QHBoxLayout()
        self.chkSimple = QCheckBox("Простой режим интерфейса (чистая рабочая среда для быстрого старта)")
        self.chkSimple.setChecked(simple_mode)
        bot.addWidget(self.chkSimple)
        bot.addStretch(1)
        bClose = QPushButton("Закрыть")
        bClose.setMinimumWidth(100)
        bClose.clicked.connect(self.accept)
        bot.addWidget(bClose)
        lay.addLayout(bot)

    def _filter_cards(self, query: str) -> None:
        q = query.strip().lower()
        for c_lbl, btns in self._cat_widgets:
            any_vis = False
            for btn, hay in btns:
                vis = (not q) or (q in hay)
                btn.setVisible(vis)
                if vis:
                    any_vis = True
            c_lbl.setVisible(any_vis)

    def _pick(self, key: str) -> None:
        self.actionChosen.emit(key)
        self.accept()

