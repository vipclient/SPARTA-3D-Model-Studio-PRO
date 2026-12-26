"""v3.6.0 Studio UI Dialog: Zero-Dependency MCP Server for AI Agents + Half-Life 1 (valve/) Profile Hub."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from sparta_studio.app_info import APP_VERSION, COMPATIBILITY_PROFILES, app_root_dir, is_frozen
from sparta_studio.core.mdl_v10 import MdlModel
from sparta_studio.core.v36_headless_render import render_mdl_headless_image
from sparta_studio.core.v36_hl1_profiles import classify_goldsrc_model, detect_goldsrc_installations
from sparta_studio.mcp_server import MCP_TOOLS, get_mcp_client_config
from sparta_studio.qt_compat import QtCore, QtGui, QtWidgets
from sparta_studio.ui.v30_dialogs import _pil_to_pix, _step_banner

Qt = QtCore.Qt
Signal = QtCore.Signal
QApplication = QtWidgets.QApplication
QComboBox = QtWidgets.QComboBox
QDialog = QtWidgets.QDialog
QFileDialog = QtWidgets.QFileDialog
QGroupBox = QtWidgets.QGroupBox
QHBoxLayout = QtWidgets.QHBoxLayout
QHeaderView = QtWidgets.QHeaderView
QLabel = QtWidgets.QLabel
QMessageBox = QtWidgets.QMessageBox
QPlainTextEdit = QtWidgets.QPlainTextEdit
QPushButton = QtWidgets.QPushButton
QTableWidget = QtWidgets.QTableWidget
QTableWidgetItem = QtWidgets.QTableWidgetItem
QTabWidget = QtWidgets.QTabWidget
QVBoxLayout = QtWidgets.QVBoxLayout
QWidget = QtWidgets.QWidget


class McpAndHl1Dialog(QDialog):
    """v3.6.0 Dialog: MCP Server (15 tools for AI agents) + Half-Life 1 (valve/) & CS 1.6 Profile Hub."""

    profileSelected = Signal(str)
    modelOpenRequested = Signal(str)

    def __init__(self, current_mdl: MdlModel | None = None, initial_tab: int = 0, active_profile: str = "steam_cs16", parent=None) -> None:
        super().__init__(parent)
        self.current_mdl = current_mdl
        self.active_profile = active_profile
        self.setWindowTitle(f"MCP-сервер для ИИ и профиль Half-Life 1 / CS 1.6 — v{APP_VERSION}")
        self.resize(1080, 720)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_mcp_tab(), f"🤖 MCP-сервер ({len(MCP_TOOLS)} инструментов)")
        self.tabs.addTab(self._build_hl1_tab(), "☢️ Half-Life 1 и CS 1.6")
        self.tabs.setCurrentIndex(max(0, min(1, int(initial_tab))))
        lay.addWidget(self.tabs, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        btn_close = QPushButton("Закрыть")
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        lay.addLayout(foot)

    # ------------------------------------------------------------------
    # Tab 1: Zero-Dependency stdio MCP Server
    # ------------------------------------------------------------------
    def _build_mcp_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(10)

        lay.addWidget(
            _step_banner(
                "<b>🤖 Встроенный MCP-сервер (JSON-RPC 2.0 · stdio · без внешних зависимостей)</b><br>"
                "Подключите SPARTA 3D Model Studio PRO к Claude Desktop, Cursor, Windsurf, Codex CLI или Antigravity. "
                "ИИ-агент сможет анализировать, валидировать, рендерить в 3D (headless CPU, с FOV и кадром анимации), "
                "оптимизировать полигоны без потерь, редактировать текстуры/свечение/аксессуары и проверять карты .bsp и FastDL!"
            )
        )

        # Config + Quick Actions
        cfg_box = QGroupBox("Конфигурация подключения (вставьте в настройки вашего ИИ-клиента)")
        cfg_lay = QVBoxLayout(cfg_box)

        top_row = QHBoxLayout()
        top_row.addWidget(QLabel("Режим запуска:"))
        self.cbMcpMode = QComboBox()
        self.cbMcpMode.addItem("Готовый EXE (SPARTA_3D_Model_Studio_PRO.exe --mcp)", "exe")
        self.cbMcpMode.addItem("Из исходников Python (python -m sparta_studio.mcp_server)", "python")
        self.cbMcpMode.setCurrentIndex(0 if is_frozen() else 1)
        self.cbMcpMode.currentIndexChanged.connect(self._refresh_mcp_json)
        top_row.addWidget(self.cbMcpMode, 1)

        btn_copy = QPushButton("📋 Копировать JSON")
        btn_copy.setProperty("accent", "sparta")
        btn_copy.clicked.connect(self._copy_mcp_json)
        top_row.addWidget(btn_copy)

        btn_test = QPushButton("🧪 Живой тест MCP (stdio)")
        btn_test.setProperty("accent", "ok")
        btn_test.clicked.connect(self._run_live_mcp_self_test)
        top_row.addWidget(btn_test)
        cfg_lay.addLayout(top_row)

        self.txtMcpConfig = QPlainTextEdit()
        self.txtMcpConfig.setReadOnly(True)
        self.txtMcpConfig.setMaximumHeight(128)
        self.txtMcpConfig.setStyleSheet("font-family: Consolas, 'Courier New', monospace; font-size: 12px;")
        cfg_lay.addWidget(self.txtMcpConfig)

        self.lblMcpStatus = QLabel(f"Статус: готов к запуску (--mcp · {len(MCP_TOOLS)} инструментов · JSON-RPC 2.0 stdio)")
        self.lblMcpStatus.setStyleSheet("color: #93D9A6; font-weight: 600;")
        cfg_lay.addWidget(self.lblMcpStatus)
        lay.addWidget(cfg_box)

        # Tools Table + Headless Render Preview side-by-side
        mid = QHBoxLayout()
        mid.setSpacing(10)

        tbl_box = QGroupBox(f"Доступные MCP-инструменты ({len(MCP_TOOLS)} шт. · все 5 приоритетов)")
        tbl_lay = QVBoxLayout(tbl_box)
        self.tblTools = QTableWidget(len(MCP_TOOLS), 3)
        self.tblTools.setHorizontalHeaderLabels(["Инструмент", "Приоритет", "Назначение"])
        self.tblTools.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tblTools.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tblTools.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tblTools.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tblTools.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tblTools.verticalHeader().setVisible(False)
        short_cat = {
            1: "1. Анализ .mdl",
            2: "2. 3D-рендер",
            3: "3. Полигоны",
            4: "4. Текстуры / FX",
            5: "5. Карты / FastDL",
        }
        ru_desc = {
            "mdl_inspect": "Анализ .mdl: полигоны, вершины, кости, текстуры, анимации, HL1/CS16 и MDL Doctor",
            "mdl_validate": "Валидация лимитов GoldSrc (CS 1.6 / HL1 / Xash3D) + проверка хитбоксов FairPlay",
            "mdl_compare": "Глубокий Diff двух .mdl (оригинал vs мод): размеры, SHA-256 текстур, геометрия",
            "mdl_render": "Headless CPU 3D-рендер .mdl в PNG + base64: FOV, ракурс, FPV, кадр анимации, кости",
            "mdl_render_sheet": "Контакт-лист 2×2 с ракурсов, лента 4 кадров анимации или сравнение ДО vs ПОСЛЕ",
            "mdl_optimize_poly": "Attribute-Aware Lossless QEM + бинарный .mdl (защита лица 5×, рук, UV и костей)",
            "mdl_textures_export": "Экспорт всех текстур .mdl в PNG + UV-развёртки",
            "mdl_texture_remaster_or_replace": "HD-ремастер текстур, бинарная замена из PNG и флаги Fullbright/Additive/Chrome",
            "mdl_overlay_glow_layer": "Слой свечения/грима поверх 3D-модели или анимированная плазма (SkinFamilies)",
            "mdl_attach_accessory": "Бинарный Kitbash аксессуара (.mdl) на кость игрока (шапка/крылья/bodygroup)",
            "bsp_inspect_and_deps": "Анализ карты .bsp v30: спавны, небо, текстуры, все зависимости и отсутствующие файлы",
            "bsp_edit_or_reskin": "Спавны 32–40, свет/ночь/погода, сезонный рескин Зима/Ночь, замена баннера и .res ZIP",
            "bsp_clean_and_rebrand_ads": "Автопоиск и очистка чужой рекламы с .bsp + вставка своих баннеров (с авто-зеркалом X!)",
            "bsp_batch_clean_ads": "Пакетная очистка и ребрендинг всей папки карт maps/*.bsp + FastDL .bz2 зеркало",
            "bsp_overview_radar": "Автогенератор 2D-радара overviews/<map>.bmp + .txt из 3D-геометрии .bsp",
            "bsp_entities_and_spawns": "Инспектор Entities карты .bsp и проверка коллизий спавнов + экспорт CSDM",
            "server_fps_profiler": "Профайлер «FPS и вес сборки» cstrike/ (ТОП-20 + 1-клик оптимизация QEM/WAV)",
            "bsp_embed_wads": "Вшивание внешних .wad текстур внутрь .bsp (Анти-краш Couldn't open *.wad)",
            "maps_preflight_audit": "Pre-Flight аудит всех карт maps/*.bsp (+ генератор .res и mapcycle.txt)",
            "mdl_geometry_hitbox_doctor": "Доктор посадки на пол (Z=-36.5/0) и честных хитбоксов .mdl (бинарно)",
            "fastdl_audit_and_mirror": "Аудит FastDL и Linux-регистра, сборка .bz2 зеркала и live HTTP-тест sv_downloadurl",
            "server_audit_cstrike": "Ревизор сборки cstrike/ и valve/: битые WAV/*T.mdl/.spr, лимит 512 precache и авто-фикс",
            "hl1_cs16_detect_profile": "Поиск Steam CS 1.6 (cstrike/) и Half-Life 1 (valve/) + классификация .mdl",
        }
        for row, t in enumerate(MCP_TOOLS):
            it_name = QTableWidgetItem(t["name"])
            it_name.setForeground(QtGui.QColor("#F0BA49"))
            self.tblTools.setItem(row, 0, it_name)
            self.tblTools.setItem(row, 1, QTableWidgetItem(short_cat.get(int(t.get("priority", 1)), "")))
            self.tblTools.setItem(row, 2, QTableWidgetItem(ru_desc.get(t["name"], t["description"])))
        tbl_lay.addWidget(self.tblTools)
        mid.addWidget(tbl_box, 4)

        ren_box = QGroupBox("Headless 3D-рендер (для ИИ)")
        ren_lay = QVBoxLayout(ren_box)
        self.lblRenderPreview = QLabel("Нажмите кнопку ниже,\nчтобы проверить CPU-рендер\nбез OpenGL (как видит ИИ).")
        self.lblRenderPreview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblRenderPreview.setMinimumSize(250, 210)
        self.lblRenderPreview.setStyleSheet("background: #10141C; border: 1px solid #2A3446; border-radius: 6px; color: #9AA6BC;")
        ren_lay.addWidget(self.lblRenderPreview, 1)

        self.cbRenderPreset = QComboBox()
        for k, label in (
            ("iso", "Изометрия (3/4)"),
            ("front", "Спереди (Front)"),
            ("fpv", "От 1-го лица (FPV · v_*)"),
            ("back", "Сзади (Back)"),
        ):
            self.cbRenderPreset.addItem(label, k)
        ren_lay.addWidget(self.cbRenderPreset)

        btn_ren = QPushButton("🖼 Проверить Headless 3D-рендер")
        btn_ren.clicked.connect(self._run_headless_render_preview)
        ren_lay.addWidget(btn_ren)
        mid.addWidget(ren_box, 1)

        lay.addLayout(mid, 1)
        self._refresh_mcp_json()
        return w

    def _refresh_mcp_json(self) -> None:
        mode = str(self.cbMcpMode.currentData() or "auto")
        cfg = get_mcp_client_config(mode)
        self.txtMcpConfig.setPlainText(json.dumps(cfg, ensure_ascii=False, indent=2))

    def _copy_mcp_json(self) -> None:
        QApplication.clipboard().setText(self.txtMcpConfig.toPlainText())
        self.lblMcpStatus.setText("✅ JSON-конфигурация MCP скопирована в буфер обмена!")
        self.lblMcpStatus.setStyleSheet("color: #3BD484; font-weight: 600;")

    def _run_live_mcp_self_test(self) -> None:
        t0 = time.perf_counter()
        try:
            mode = str(self.cbMcpMode.currentData() or "auto")
            if mode == "exe" and is_frozen():
                cmd = [str(Path(sys.executable).resolve()), "--mcp"]
                cwd = str(app_root_dir())
            else:
                cmd = [str(Path(sys.executable).resolve()), "-m", "sparta_studio.mcp_server"]
                cwd = str(app_root_dir())
                if is_frozen():
                    cmd = [str(Path(sys.executable).resolve()), "--mcp"]

            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.Popen(
                cmd,
                cwd=cwd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=creationflags,
            )
            assert proc.stdin is not None and proc.stdout is not None

            def _rpc(obj: dict[str, Any]) -> dict[str, Any] | None:
                proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
                proc.stdin.flush()
                if "id" in obj:
                    line = proc.stdout.readline()
                    return json.loads(line.decode("utf-8"))
                return None

            r_init = _rpc({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "sparta-ui-check", "version": APP_VERSION}},
            })
            _rpc({"jsonrpc": "2.0", "method": "notifications/initialized"})
            r_list = _rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            proc.stdin.close()
            proc.wait(timeout=8)

            proto = (r_init or {}).get("result", {}).get("protocolVersion", "?")
            tools_n = len((r_list or {}).get("result", {}).get("tools", []))
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            self.lblMcpStatus.setText(f"✅ Живой тест MCP пройден: protocol {proto} · {tools_n} инструментов · ответ за {ms} мс!")
            self.lblMcpStatus.setStyleSheet("color: #3BD484; font-weight: 700;")
        except Exception as exc:
            self.lblMcpStatus.setText(f"❌ Ошибка теста MCP: {exc}")
            self.lblMcpStatus.setStyleSheet("color: #FF6B72; font-weight: 700;")

    def _run_headless_render_preview(self) -> None:
        if self.current_mdl is None:
            QMessageBox.information(self, "Нет открытой модели", "Сначала откройте любую модель .mdl (CS 1.6 или Half-Life 1) в главном окне.")
            return
        preset = str(self.cbRenderPreset.currentData() or "iso")
        try:
            img, meta = render_mdl_headless_image(
                self.current_mdl,
                width=420,
                height=320,
                camera_preset=preset,
                show_hitboxes=(preset != "fpv" and len(self.current_mdl.hitboxes) <= 25),
            )
            pix = _pil_to_pix(img).scaled(
                self.lblRenderPreview.width() - 6,
                self.lblRenderPreview.height() - 6,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.lblRenderPreview.setPixmap(pix)
            self.lblMcpStatus.setText(
                f"✅ Headless CPU 3D-рендер: {meta['elapsed_ms']} мс · {meta['triangles_rendered']} tris · FOV {meta['fov_deg']:.0f}°"
            )
            self.lblMcpStatus.setStyleSheet("color: #39D2F7; font-weight: 600;")
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка рендера", str(exc))

    # ------------------------------------------------------------------
    # Tab 2: Half-Life 1 (valve/) & CS 1.6 (cstrike/) Profile Hub
    # ------------------------------------------------------------------
    def _build_hl1_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(10)

        lay.addWidget(
            _step_banner(
                "<b>☢️ Полная поддержка Half-Life 1 (valve/) и Counter-Strike 1.6 (cstrike/)</b><br>"
                "Обе игры работают на едином движке GoldSrc (StudioMDL v10, BSP v30, WAD3, SPR v2). "
                "Профиль Half-Life 1 учитывает особенности оригинальных NPC и оружия valve/ (нестандартные размеры текстур, контроллеры мимики, хитбоксы)."
            )
        )

        # Profile Switcher
        prof_box = QGroupBox("Активный профиль валидации моделей в Студии")
        prof_lay = QHBoxLayout(prof_box)
        self.cbGameProfile = QComboBox()
        for k, v in COMPATIBILITY_PROFILES.items():
            self.cbGameProfile.addItem(f"{v['name_ru']}  (≤{v['max_verts_per_submodel']} verts · ≤{v['max_textures']} tex)", k)
        idx = self.cbGameProfile.findData(self.active_profile)
        if idx >= 0:
            self.cbGameProfile.setCurrentIndex(idx)
        prof_lay.addWidget(self.cbGameProfile, 1)

        btn_apply_prof = QPushButton("✓ Применить профиль")
        btn_apply_prof.setProperty("accent", "sparta")
        btn_apply_prof.clicked.connect(self._apply_selected_profile)
        prof_lay.addWidget(btn_apply_prof)
        lay.addWidget(prof_box)

        # Detected local Steam installations
        env = detect_goldsrc_installations()
        self._env_info = env
        env_box = QGroupBox("Найденные локальные каталоги Steam Half-Life / CS 1.6")
        env_lay = QVBoxLayout(env_box)

        mods = env.get("detected_mods", {})
        self.tblMods = QTableWidget(max(1, len(mods)), 5)
        self.tblMods.setHorizontalHeaderLabels(["Мод", "Путь", ".mdl", ".bsp", ".spr / .wad"])
        self.tblMods.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tblMods.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tblMods.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tblMods.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tblMods.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.tblMods.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tblMods.verticalHeader().setVisible(False)
        if mods:
            for r, (mname, minfo) in enumerate(mods.items()):
                self.tblMods.setItem(r, 0, QTableWidgetItem(mname))
                self.tblMods.setItem(r, 1, QTableWidgetItem(minfo["path"]))
                self.tblMods.setItem(r, 2, QTableWidgetItem(str(minfo["mdl_count"])))
                self.tblMods.setItem(r, 3, QTableWidgetItem(str(minfo["bsp_count"])))
                self.tblMods.setItem(r, 4, QTableWidgetItem(f"{minfo['spr_count']} / {minfo['wad_count']}"))
        else:
            self.tblMods.setItem(0, 0, QTableWidgetItem("—"))
            self.tblMods.setItem(0, 1, QTableWidgetItem("Каталоги Steam Half-Life не найдены автоматически (можно открыть любой .mdl вручную)"))
        env_lay.addWidget(self.tblMods)

        btn_row = QHBoxLayout()
        btn_hl1_open = QPushButton("☢️ Открыть модель из Half-Life 1 (valve/models)...")
        btn_hl1_open.setProperty("accent", "sparta")
        btn_hl1_open.clicked.connect(lambda: self._browse_mod_model("valve"))
        btn_cs16_open = QPushButton("🎯 Открыть модель из CS 1.6 (cstrike/models)...")
        btn_cs16_open.clicked.connect(lambda: self._browse_mod_model("cstrike"))
        btn_row.addWidget(btn_hl1_open)
        btn_row.addWidget(btn_cs16_open)
        env_lay.addLayout(btn_row)
        lay.addWidget(env_box, 1)

        # Current Model Classification
        cls_box = QGroupBox("Авто-классификация текущей открытой модели")
        cls_lay = QVBoxLayout(cls_box)
        self.txtModelClass = QPlainTextEdit()
        self.txtModelClass.setReadOnly(True)
        self.txtModelClass.setMaximumHeight(130)
        if self.current_mdl is not None:
            c = classify_goldsrc_model(self.current_mdl)
            lines = [
                f"Файл: {c['name']}  ({c['file']})",
                f"Игра / профиль: {c['recommended_profile_name']}  [{c['game']}]",
                f"Роль: {c['role_ru']}",
                f"Геометрия: {c['triangles']} tris · {c['vertices']} verts · {c['bones']} костей · {c['textures']} текстур · {c['sequences']} анимаций · {c['hitboxes']} хитбоксов",
                "Причины определения: " + "; ".join(c["reasons"]),
            ]
            self.txtModelClass.setPlainText("\n".join(lines))
        else:
            self.txtModelClass.setPlainText("Откройте любую модель .mdl из Half-Life 1 (например valve/models/barney.mdl или v_crowbar.mdl) или CS 1.6, чтобы увидеть подробную классификацию.")
        cls_lay.addWidget(self.txtModelClass)
        lay.addWidget(cls_box)
        return w

    def _apply_selected_profile(self) -> None:
        key = str(self.cbGameProfile.currentData() or "steam_cs16")
        self.active_profile = key
        self.profileSelected.emit(key)
        QMessageBox.information(
            self,
            "Профиль обновлён",
            f"Активный профиль валидации переключён на:\n{COMPATIBILITY_PROFILES[key]['name_ru']}",
        )

    def _browse_mod_model(self, mod_name: str) -> None:
        mods = self._env_info.get("detected_mods", {})
        start_dir = ""
        if mod_name in mods:
            cand = Path(mods[mod_name]["path"]) / "models"
            if cand.is_dir():
                start_dir = str(cand)
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"Открыть модель .mdl ({mod_name})",
            start_dir,
            "GoldSrc Models (*.mdl);;Все файлы (*.*)",
        )
        if path:
            if mod_name == "valve":
                self.profileSelected.emit("hl1_valve")
            elif mod_name == "cstrike":
                self.profileSelected.emit("steam_cs16")
            self.modelOpenRequested.emit(path)
            self.accept()
