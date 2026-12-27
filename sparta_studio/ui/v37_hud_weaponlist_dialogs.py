"""v3.7.1 Interactive Visual Studio Editors (Win7 PySide2 & PySide6 safe, Obsidian + Warm Gold):
  1. WeaponListEditorDialog   — Visual CS 1.6 WeaponList Editor (mouse crop on 640hud*.spr + 29 weapons DB + weapon_*.txt + AMXX 1.10 code)
  2. HudMessageDesignerDialog — Visual CS 1.6 HUD / DHUD Designer (drag-and-drop on CS 1.6 4:3/16:9 screen, RGB palette,
                                safe-zone overlap detection, live effect playback, AMXX 1.10 Pawn & plugin .cfg export)
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

from PIL import Image

from sparta_studio.theme import set_qss
from sparta_studio.ui.kit import StudioDialog
from sparta_studio.app_info import APP_VERSION, discover_tools
from sparta_studio.core.mdl_v10 import MdlModel
from sparta_studio.core.spr_v2 import parse_spr
from sparta_studio.core.v37_hud_motd_studio import (
    build_custom_hud_pack,
    parse_weapon_hud_txt,
    render_mdl_silhouette_for_hud,
    serialize_weapon_hud_txt,
)
from sparta_studio.core.v37_weaponlist_hud_designer import (
    CS16_HUD_SAFE_ZONES,
    CS16_WEAPONLIST_DB,
    DHUD_MAX_UTF8_BYTES,
    HUD_COLOR_PRESETS,
    HUD_EFFECT_LABELS,
    HUD_LAYOUT_PRESETS,
    HudMessageLayer,
    build_default_weaponlist_slots,
    detect_hud_issues,
    estimate_hud_layer_rect,
    generate_hud_amxx_code,
    generate_hud_cfg_lines,
    generate_weaponlist_amxx_code,
    render_cs16_weapon_slot_preview,
    sanitize_weaponlist_name,
)
from sparta_studio.qt_compat import QtCore, QtGui, QtWidgets
from sparta_studio.ui.v30_dialogs import _pil_to_pix, _step_banner

Qt = QtCore.Qt
Signal = QtCore.Signal
QPoint = QtCore.QPoint
QRect = QtCore.QRect
QRectF = QtCore.QRectF
QTimer = QtCore.QTimer

QBrush = QtGui.QBrush
QColor = QtGui.QColor
QFont = QtGui.QFont
QFontMetrics = QtGui.QFontMetrics
QLinearGradient = QtGui.QLinearGradient
QPainter = QtGui.QPainter
QPen = QtGui.QPen

QApplication = QtWidgets.QApplication
QCheckBox = QtWidgets.QCheckBox
QColorDialog = QtWidgets.QColorDialog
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
QPushButton = QtWidgets.QPushButton
QScrollArea = QtWidgets.QScrollArea
QSpinBox = QtWidgets.QSpinBox
QTableWidget = QtWidgets.QTableWidget
QTableWidgetItem = QtWidgets.QTableWidgetItem
QTabWidget = QtWidgets.QTabWidget
QVBoxLayout = QtWidgets.QVBoxLayout
QWidget = QtWidgets.QWidget


# ===========================================================================
# 1. WeaponListSpriteCanvas + WeaponListEditorDialog
# ===========================================================================

class WeaponListSpriteCanvas(QWidget):
    """Interactive 2D canvas over a 640hud*.spr sheet: drag LMB to draw/update (x, y, w, h) for the active slot."""

    rectEdited = Signal(int, int, int, int)
    slotClicked = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pil_img: Image.Image | None = None
        self._pix: QtGui.QPixmap | None = None
        self._zoom: int = 2
        self._slots: list[dict[str, Any]] = []
        self._selected_idx: int = 0
        self._filter_sprite: str = ""
        self._dragging: bool = False
        self._drag_start: tuple[int, int] = (0, 0)
        self._drag_cur: tuple[int, int] = (0, 0)
        self.setMouseTracking(True)
        self.setMinimumSize(512, 256)

    def set_sheet(self, img: Image.Image | None, filter_sprite: str = "") -> None:
        self._pil_img = img.convert("RGBA") if img is not None else None
        self._filter_sprite = filter_sprite.strip().lower()
        if self._pil_img is not None:
            self._pix = _pil_to_pix(self._pil_img, self._pil_img.width, self._pil_img.height)
            self._update_canvas_size()
        else:
            self._pix = None
        self.update()

    def set_zoom(self, zoom: int) -> None:
        self._zoom = max(1, min(4, int(zoom)))
        self._update_canvas_size()
        self.update()

    def set_slots(self, slots: list[dict[str, Any]], selected_idx: int, filter_sprite: str = "") -> None:
        self._slots = slots
        self._selected_idx = selected_idx
        if filter_sprite:
            self._filter_sprite = filter_sprite.strip().lower()
        self.update()

    def _update_canvas_size(self) -> None:
        if self._pil_img is not None:
            self.setFixedSize(self._pil_img.width * self._zoom, self._pil_img.height * self._zoom)

    def _to_img_xy(self, pos: QPoint) -> tuple[int, int]:
        w = self._pil_img.width if self._pil_img is not None else 256
        h = self._pil_img.height if self._pil_img is not None else 128
        ix = max(0, min(w, int(pos.x() // self._zoom)))
        iy = max(0, min(h, int(pos.y() // self._zoom)))
        return ix, iy

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton and self._pil_img is not None:
            ix, iy = self._to_img_xy(ev.pos())
            self._dragging = True
            self._drag_start = (ix, iy)
            self._drag_cur = (ix, iy)
            self.update()

    def mouseMoveEvent(self, ev) -> None:
        if self._dragging and self._pil_img is not None:
            self._drag_cur = self._to_img_xy(ev.pos())
            self.update()

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            x0, y0 = self._drag_start
            x1, y1 = self._drag_cur
            rx, ry = min(x0, x1), min(y0, y1)
            rw, rh = abs(x1 - x0), abs(y1 - y0)
            if rw >= 4 and rh >= 4:
                self.rectEdited.emit(rx, ry, rw, rh)
            else:
                # Single click selects slot under cursor
                for idx, sl in enumerate(self._slots):
                    if self._filter_sprite and sl["sprite"].lower() != self._filter_sprite:
                        continue
                    sx, sy, sw, sh = int(sl["x"]), int(sl["y"]), int(sl["w"]), int(sl["h"])
                    if sx <= x0 <= sx + sw and sy <= y0 <= sy + sh:
                        self.slotClicked.emit(idx)
                        break
            self.update()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#080B12"))
        z = self._zoom
        if self._pix is not None and self._pil_img is not None:
            target = QRect(0, 0, self._pil_img.width * z, self._pil_img.height * z)
            p.drawPixmap(target, self._pix)
            # Subtle 16px helper grid
            p.setPen(QPen(QColor(255, 255, 255, 18), 1))
            for gx in range(0, self._pil_img.width + 1, 16):
                p.drawLine(gx * z, 0, gx * z, self._pil_img.height * z)
            for gy in range(0, self._pil_img.height + 1, 16):
                p.drawLine(0, gy * z, self._pil_img.width * z, gy * z)
        else:
            p.setPen(QColor("#8A9BB5"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Загрузите 640hud*.spr, PNG или сгенерируйте силуэт из 3D .mdl")
            return

        font = QFont("Consolas", 9, QFont.Weight.Bold)
        p.setFont(font)
        for idx, sl in enumerate(self._slots):
            if self._filter_sprite and sl["sprite"].lower() != self._filter_sprite:
                continue
            sx, sy, sw, sh = int(sl["x"]) * z, int(sl["y"]) * z, int(sl["w"]) * z, int(sl["h"]) * z
            is_sel = (idx == self._selected_idx)
            col = QColor("#F0BA49") if is_sel else QColor("#39D2F7")
            fill = QColor(240, 186, 73, 40) if is_sel else QColor(57, 210, 247, 18)
            p.fillRect(QRect(sx, sy, sw, sh), fill)
            p.setPen(QPen(col, 2 if is_sel else 1))
            p.drawRect(QRect(sx, sy, max(1, sw - 1), max(1, sh - 1)))
            p.drawText(sx + 4, sy + 13, f"{sl['name']} ({sl['w']}x{sl['h']})")

        if self._dragging:
            x0, y0 = self._drag_start
            x1, y1 = self._drag_cur
            rx, ry = min(x0, x1) * z, min(y0, y1) * z
            rw, rh = abs(x1 - x0) * z, abs(y1 - y0) * z
            p.fillRect(QRect(rx, ry, rw, rh), QColor(59, 212, 132, 55))
            p.setPen(QPen(QColor("#3BD484"), 2, Qt.PenStyle.DashLine))
            p.drawRect(QRect(rx, ry, rw, rh))


class WeaponListEditorDialog(StudioDialog):
    """Interactive Visual CS 1.6 WeaponList Editor (mouse crop on 640hud*.spr + 29 weapons DB + weapon_*.txt + AMXX 1.10)."""

    def __init__(self, current_mdl: MdlModel | None = None, parent=None) -> None:
        super().__init__(parent)
        self._sheet_img: Image.Image | None = None
        self._sheet_stem: str = "640hud_ak47_sparta"
        self._slots: list[dict[str, Any]] = []
        self._syncing_table: bool = False
        self._current_mdl_path: Path | None = current_mdl.path if current_mdl is not None else None

        self.setWindowTitle(f"SPARTA WeaponList Editor — Визуальный редактор weapon_*.txt и MSG_WeaponList (v{APP_VERSION})")
        self.resize(1260, 780)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        lay.addWidget(_step_banner("Выберите базовое оружие и выделите мышью рамки на спрайте 640hud*.spr. Программа сохранит weapon_*.txt, .spr и код MSG_WeaponList."))

        # Top weapon & sprite selector bar
        top = QHBoxLayout()
        self.cbBaseWeapon = QComboBox()
        for k, v in CS16_WEAPONLIST_DB.items():
            self.cbBaseWeapon.addItem(f"{v['label']}  ({k} · {v['csw_const']})", k)
        self.cbBaseWeapon.currentIndexChanged.connect(self._on_base_weapon_changed)

        self.edCustomName = QLineEdit("weapon_ak47_sparta")
        self.edCustomName.setMinimumWidth(170)
        self.edCustomName.textChanged.connect(self._rebuild_outputs)

        b_open_spr = QPushButton("📂 Открыть 640hud*.spr...")
        b_open_spr.clicked.connect(self._pick_spr)
        b_from_mdl = QPushButton("🎯 Силуэт из 3D .mdl...")
        b_from_mdl.setProperty("accent", "sparta")
        b_from_mdl.clicked.connect(self._pick_mdl_for_hud)
        b_open_txt = QPushButton("📄 Открыть weapon_*.txt...")
        b_open_txt.clicked.connect(self._pick_weapon_txt)

        top.addWidget(QLabel("База:"))
        top.addWidget(self.cbBaseWeapon)
        top.addWidget(QLabel("Имя WeaponList:"))
        top.addWidget(self.edCustomName)
        top.addWidget(b_open_spr)
        top.addWidget(b_from_mdl)
        top.addWidget(b_open_txt)
        lay.addLayout(top)

        # Main split: Left (Interactive Sprite Canvas + CS 1.6 Slot Preview) | Right (MSG_WeaponList + Slots + Code)
        mid = QHBoxLayout()

        # LEFT column
        left = QVBoxLayout()
        z_bar = QHBoxLayout()
        z_bar.addWidget(QLabel("Тяните ЛКМ по спрайту, чтобы задать прямоугольник (X, Y, W, H) выбранного слота:"))
        z_bar.addStretch(1)
        z_bar.addWidget(QLabel("Зум:"))
        self.cbZoom = QComboBox()
        self.cbZoom.addItem("1×", 1)
        self.cbZoom.addItem("2×", 2)
        self.cbZoom.addItem("3×", 3)
        self.cbZoom.setCurrentIndex(1)
        self.cbZoom.currentIndexChanged.connect(lambda: self.canvas.set_zoom(int(self.cbZoom.currentData() or 2)))
        z_bar.addWidget(self.cbZoom)
        left.addLayout(z_bar)

        self.scrollCanvas = QScrollArea()
        self.scrollCanvas.setWidgetResizable(False)
        self.scrollCanvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_qss(self.scrollCanvas, "background: #080B12; border: 1px solid #2D394D; border-radius: 6px;")
        self.canvas = WeaponListSpriteCanvas()
        self.canvas.rectEdited.connect(self._on_canvas_rect_edited)
        self.canvas.slotClicked.connect(self._on_canvas_slot_clicked)
        self.scrollCanvas.setWidget(self.canvas)
        left.addWidget(self.scrollCanvas, 3)

        # Live CS 1.6 Weapon Slot HUD Simulator
        sim_box = QGroupBox("Живой предпросмотр слота выбора оружия CS 1.6 (клавиши 1–5)")
        sim_lay = QHBoxLayout(sim_box)
        self.lblSlotNorm = QLabel("weapon")
        self.lblSlotNorm.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblSlotNorm.setFixedSize(228, 82)
        self.lblSlotSel = QLabel("weapon_s")
        self.lblSlotSel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lblSlotSel.setFixedSize(228, 82)
        self.lblSlotMeta = QLabel("Slot 0 · Pos 1 · Ammo 7.62mm")
        self.lblSlotMeta.setWordWrap(True)
        set_qss(self.lblSlotMeta, "color: #F0BA49; font-weight: 700;")
        sim_lay.addWidget(self.lblSlotNorm)
        sim_lay.addWidget(self.lblSlotSel)
        sim_lay.addWidget(self.lblSlotMeta, 1)
        left.addWidget(sim_box)

        # MSG_WeaponList numeric overrides (collapsible compact row)
        gb_msg = QGroupBox("Параметры сетевого пакета MSG_WeaponList (автозаполнены по базе CS 1.6)")
        ml = QHBoxLayout(gb_msg)
        self.spAmmoId = QSpinBox(); self.spAmmoId.setRange(-1, 32)
        self.spMaxAmmo = QSpinBox(); self.spMaxAmmo.setRange(-1, 255)
        self.spSlotId = QSpinBox(); self.spSlotId.setRange(0, 4)
        self.spNumSlot = QSpinBox(); self.spNumSlot.setRange(1, 20)
        self.spCswId = QSpinBox(); self.spCswId.setRange(1, 99)
        self.spFlags = QSpinBox(); self.spFlags.setRange(0, 63)
        for lbl_t, sp in (
            ("AmmoID:", self.spAmmoId), ("MaxAmmo:", self.spMaxAmmo),
            ("Slot:", self.spSlotId), ("Pos:", self.spNumSlot),
            ("CSW:", self.spCswId), ("Flags:", self.spFlags),
        ):
            sp.valueChanged.connect(self._rebuild_outputs)
            ml.addWidget(QLabel(lbl_t))
            ml.addWidget(sp)
        left.addWidget(gb_msg)
        mid.addLayout(left, 6)

        # RIGHT column: Tabs (Slots Table / weapon_*.txt / AMXX 1.10 Pawn Code)
        right = QVBoxLayout()
        self.rightTabs = QTabWidget()

        # Tab 0: Slots Table
        t_slots = QWidget()
        tsl = QVBoxLayout(t_slots)
        self.tblSlots = QTableWidget(0, 7)
        self.tblSlots.setProperty("emptyText", "Слотов пока нет")
        self.tblSlots.setHorizontalHeaderLabels(["Слот", "Res", "Спрайт", "X", "Y", "W", "H"])
        for ci in (0, 1, 3, 4, 5, 6):
            self.tblSlots.horizontalHeader().setSectionResizeMode(ci, QHeaderView.ResizeMode.ResizeToContents)
        self.tblSlots.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tblSlots.verticalHeader().setVisible(False)
        self.tblSlots.currentCellChanged.connect(lambda r, _c, _pr, _pc: self._on_slot_row_changed(r))
        self.tblSlots.itemChanged.connect(self._on_slot_item_edited)
        tsl.addWidget(self.tblSlots, 1)

        sr = QHBoxLayout()
        b_add_sl = QPushButton("+ Добавить слот")
        b_add_sl.clicked.connect(self._add_slot_row)
        b_del_sl = QPushButton("🗑 Удалить слот")
        b_del_sl.clicked.connect(self._del_slot_row)
        b_apply_spr = QPushButton("🔗 Прописать текущий спрайт в weapon/weapon_s")
        b_apply_spr.clicked.connect(self._bind_current_sprite_to_weapon_slots)
        sr.addWidget(b_add_sl)
        sr.addWidget(b_del_sl)
        sr.addWidget(b_apply_spr, 1)
        tsl.addLayout(sr)
        self.rightTabs.addTab(t_slots, "📐 Слоты")

        # Tab 1: weapon_*.txt preview
        t_txt = QWidget()
        ttl = QVBoxLayout(t_txt)
        self.txtWeaponTxt = QPlainTextEdit()
        self.txtWeaponTxt.setReadOnly(True)
        set_qss(self.txtWeaponTxt, "font-family: Consolas, monospace; font-size: 12px;")
        ttl.addWidget(self.txtWeaponTxt, 1)
        b_cp_txt = QPushButton("📋 Копировать weapon_*.txt")
        b_cp_txt.clicked.connect(lambda: QApplication.clipboard().setText(self.txtWeaponTxt.toPlainText()))
        ttl.addWidget(b_cp_txt)
        self.rightTabs.addTab(t_txt, "📄 weapon_*.txt")

        # Tab 2: AMXX 1.10 Pawn Code
        t_amxx = QWidget()
        tal = QVBoxLayout(t_amxx)
        self.chkFullSma = QCheckBox("Полный компилируемый плагин AMXX 1.10 (.sma)")
        self.chkFullSma.setChecked(True)
        self.chkFullSma.toggled.connect(self._rebuild_outputs)
        tal.addWidget(self.chkFullSma)
        self.txtAmxx = QPlainTextEdit()
        self.txtAmxx.setReadOnly(True)
        set_qss(self.txtAmxx, "font-family: Consolas, monospace; font-size: 12px;")
        tal.addWidget(self.txtAmxx, 1)
        ar = QHBoxLayout()
        b_cp_amxx = QPushButton("📋 Копировать Pawn-код")
        b_cp_amxx.clicked.connect(lambda: QApplication.clipboard().setText(self.txtAmxx.toPlainText()))
        b_sv_amxx = QPushButton("💾 Сохранить .sma...")
        b_sv_amxx.clicked.connect(self._save_sma)
        ar.addWidget(b_cp_amxx)
        ar.addWidget(b_sv_amxx)
        tal.addLayout(ar)
        self.rightTabs.addTab(t_amxx, "🔌 AMXX код")

        right.addWidget(self.rightTabs, 1)
        mid.addLayout(right, 5)
        lay.addLayout(mid, 1)

        # Bottom action buttons
        foot = QHBoxLayout()
        b_save_txt = QPushButton("💾 Сохранить weapon_*.txt…")
        b_save_txt.setProperty("accent", "ok")
        b_save_txt.setMinimumHeight(36)
        b_save_txt.clicked.connect(self._save_weapon_txt)
        b_save_all = QPushButton("📦 Весь комплект в папку…")
        b_save_all.setToolTip("weapon_*.txt, спрайт и исходник плагина")
        b_save_all.setMinimumHeight(36)
        b_save_all.clicked.connect(self._export_full_bundle)
        b_close = QPushButton("Закрыть")
        b_close.clicked.connect(self.accept)
        foot.addWidget(b_save_all)
        foot.addStretch(1)
        foot.addWidget(b_save_txt)
        foot.addWidget(b_close)
        lay.addLayout(foot)

        # Initialize defaults + auto-generate demo sheet from current_mdl or Steam v_ak47.mdl
        self._on_base_weapon_changed()
        self._try_load_initial_sheet()

    def _try_load_initial_sheet(self) -> None:
        cand = self._current_mdl_path
        if cand is None or not cand.is_file():
            cs_dir = discover_tools().get("cs16_dir")
            if cs_dir:
                p_ak = Path(cs_dir) / "models" / "v_ak47.mdl"
                if p_ak.is_file():
                    cand = p_ak
        if cand is not None and cand.is_file():
            self._generate_sheet_from_mdl(cand)

    def _on_base_weapon_changed(self) -> None:
        key = str(self.cbBaseWeapon.currentData() or "weapon_ak47")
        info = CS16_WEAPONLIST_DB.get(key, CS16_WEAPONLIST_DB["weapon_ak47"])
        for sp, val in (
            (self.spAmmoId, info["ammo_id"]),
            (self.spMaxAmmo, info["max_ammo"]),
            (self.spSlotId, info["slot"]),
            (self.spNumSlot, info["pos"]),
            (self.spCswId, info["csw_id"]),
            (self.spFlags, info["flags"]),
        ):
            sp.blockSignals(True)
            sp.setValue(int(val))
            sp.blockSignals(False)
        short = key.replace("weapon_", "")
        self.edCustomName.blockSignals(True)
        self.edCustomName.setText(f"weapon_{short}_sparta")
        self.edCustomName.blockSignals(False)
        self._sheet_stem = f"640hud_{short}_sparta"[:28]
        self._slots = build_default_weaponlist_slots(key, self._sheet_stem)
        self._populate_slots_table()
        self._rebuild_outputs()

    def _pick_spr(self) -> None:
        start_d = str(Path(discover_tools().get("cs16_dir") or "") / "sprites")
        f, _ = QFileDialog.getOpenFileName(self, "Выберите спрайт HUD (640hud*.spr) или PNG", start_d, "GoldSrc Sprite / PNG (*.spr *.png *.bmp *.tga)")
        if not f:
            return
        p = Path(f)
        if p.suffix.lower() == ".spr":
            sp = parse_spr(p)
            if sp.frames:
                self._sheet_img = sp.frame_to_rgba(0).convert("RGBA")
        else:
            self._sheet_img = Image.open(p).convert("RGBA")
        self._sheet_stem = p.stem.lower()
        self.canvas.set_sheet(self._sheet_img, filter_sprite=self._sheet_stem)
        self._bind_current_sprite_to_weapon_slots()

    def _pick_mdl_for_hud(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Выберите 3D модель оружия (.mdl)", "", "GoldSrc MDL (*.mdl)")
        if f:
            self._generate_sheet_from_mdl(Path(f))

    def _generate_sheet_from_mdl(self, mdl_p: Path) -> None:
        import tempfile
        icon = render_mdl_silhouette_for_hud(mdl_p, 170, 45, tint_rgb=(255, 180, 32), exclude_v_hands=True)
        wname = self.edCustomName.text().replace("weapon_", "").strip() or mdl_p.stem
        pack = build_custom_hud_pack(icon, wname, Path(tempfile.gettempdir()) / "sparta_wl_pv")
        self._sheet_img = pack["preview_sheet"]
        self._sheet_stem = pack["sprite_stem"]
        self.canvas.set_sheet(self._sheet_img, filter_sprite=self._sheet_stem)
        self._bind_current_sprite_to_weapon_slots()

    def _pick_weapon_txt(self) -> None:
        start_d = str(Path(discover_tools().get("cs16_dir") or "") / "sprites")
        f, _ = QFileDialog.getOpenFileName(self, "Открыть существующий sprites/weapon_*.txt", start_d, "WeaponList (*.txt)")
        if not f:
            return
        parsed = parse_weapon_hud_txt(f)
        if not parsed:
            QMessageBox.warning(self, "Пустой файл", "Не удалось распознать строки слотов в выбранном .txt.")
            return
        self._slots = parsed
        self.edCustomName.setText(Path(f).stem.lower())
        # Auto-load matching 640hud*.spr from the same sprites/ directory if present!
        for sl in parsed:
            if sl["name"] == "weapon" and int(sl["res"]) == 640:
                cand_spr = Path(f).parent / f"{sl['sprite']}.spr"
                if cand_spr.is_file():
                    sp = parse_spr(cand_spr)
                    if sp.frames:
                        self._sheet_img = sp.frame_to_rgba(0).convert("RGBA")
                        self._sheet_stem = cand_spr.stem.lower()
                        self.canvas.set_sheet(self._sheet_img, filter_sprite=self._sheet_stem)
                break
        self._populate_slots_table()
        self._rebuild_outputs()

    def _bind_current_sprite_to_weapon_slots(self) -> None:
        for sl in self._slots:
            if sl["name"] in ("weapon", "weapon_s"):
                sl["sprite"] = self._sheet_stem
        self._populate_slots_table()
        self._rebuild_outputs()

    def _populate_slots_table(self) -> None:
        self._syncing_table = True
        cur = max(0, self.tblSlots.currentRow())
        self.tblSlots.setRowCount(len(self._slots))
        for r, sl in enumerate(self._slots):
            vals = [sl["name"], str(sl["res"]), sl["sprite"], str(sl["x"]), str(sl["y"]), str(sl["w"]), str(sl["h"])]
            for c, txt in enumerate(vals):
                self.tblSlots.setItem(r, c, QTableWidgetItem(txt))
        self._syncing_table = False
        if self._slots:
            sel = min(cur, len(self._slots) - 1)
            self.tblSlots.selectRow(sel)
            self.canvas.set_slots(self._slots, sel, filter_sprite=self._sheet_stem)

    def _on_slot_row_changed(self, row: int) -> None:
        if 0 <= row < len(self._slots):
            self.canvas.set_slots(self._slots, row, filter_sprite=self._sheet_stem)
            self._update_slot_sim_preview()

    def _on_slot_item_edited(self, item: QTableWidgetItem) -> None:
        if self._syncing_table:
            return
        r = item.row()
        if not (0 <= r < len(self._slots)):
            return
        sl = self._slots[r]
        c = item.column()
        txt = item.text().strip()
        try:
            if c == 0:
                sl["name"] = txt or "weapon"
            elif c == 1:
                sl["res"] = int(txt)
            elif c == 2:
                sl["sprite"] = txt
            elif c == 3:
                sl["x"] = max(0, int(txt))
            elif c == 4:
                sl["y"] = max(0, int(txt))
            elif c == 5:
                sl["w"] = max(1, int(txt))
            elif c == 6:
                sl["h"] = max(1, int(txt))
        except ValueError:
            return
        self.canvas.set_slots(self._slots, r, filter_sprite=self._sheet_stem)
        self._rebuild_outputs()

    def _on_canvas_rect_edited(self, x: int, y: int, w: int, h: int) -> None:
        r = self.tblSlots.currentRow()
        if not (0 <= r < len(self._slots)):
            r = 0
        if not self._slots:
            return
        self._slots[r]["x"] = x
        self._slots[r]["y"] = y
        self._slots[r]["w"] = w
        self._slots[r]["h"] = h
        self._slots[r]["sprite"] = self._sheet_stem
        self._populate_slots_table()
        self.tblSlots.selectRow(r)
        self._rebuild_outputs()

    def _on_canvas_slot_clicked(self, idx: int) -> None:
        if 0 <= idx < self.tblSlots.rowCount():
            self.tblSlots.selectRow(idx)

    def _add_slot_row(self) -> None:
        self._slots.append({"name": "weapon_s", "res": 640, "sprite": self._sheet_stem, "x": 0, "y": 48, "w": 170, "h": 45})
        self._populate_slots_table()
        self.tblSlots.selectRow(len(self._slots) - 1)
        self._rebuild_outputs()

    def _del_slot_row(self) -> None:
        r = self.tblSlots.currentRow()
        if 0 <= r < len(self._slots) and len(self._slots) > 1:
            self._slots.pop(r)
            self._populate_slots_table()
            self._rebuild_outputs()

    def _update_slot_sim_preview(self) -> None:
        w_slot = next((s for s in self._slots if s["name"] == "weapon" and int(s["res"]) == 640), None) or (self._slots[0] if self._slots else None)
        ws_slot = next((s for s in self._slots if s["name"] == "weapon_s" and int(s["res"]) == 640), None) or w_slot
        slot_num = self.spSlotId.value() + 1
        if w_slot:
            im1 = render_cs16_weapon_slot_preview(self._sheet_img, (w_slot["x"], w_slot["y"], w_slot["w"], w_slot["h"]), selected_style=False, slot_num=slot_num)
            self.lblSlotNorm.setPixmap(_pil_to_pix(im1, 224, 76))
        if ws_slot:
            im2 = render_cs16_weapon_slot_preview(self._sheet_img, (ws_slot["x"], ws_slot["y"], ws_slot["w"], ws_slot["h"]), selected_style=True, slot_num=slot_num)
            self.lblSlotSel.setPixmap(_pil_to_pix(im2, 224, 76))
        key = str(self.cbBaseWeapon.currentData() or "weapon_ak47")
        info = CS16_WEAPONLIST_DB.get(key, CS16_WEAPONLIST_DB["weapon_ak47"])
        self.lblSlotMeta.setText(
            f"Клавиша [{slot_num}] · Позиция #{self.spNumSlot.value()}\n"
            f"Патроны: {info['ammo_label']} (ID={self.spAmmoId.value()})\n"
            f"{info['csw_const']} ({self.spCswId.value()}) · Flags={self.spFlags.value()}"
        )

    def _rebuild_outputs(self) -> None:
        self.txtWeaponTxt.setPlainText(serialize_weapon_hud_txt(self._slots))
        key = str(self.cbBaseWeapon.currentData() or "weapon_ak47")
        code = generate_weaponlist_amxx_code(
            self.edCustomName.text(),
            key,
            self._slots,
            ammo_id=self.spAmmoId.value(),
            max_ammo=self.spMaxAmmo.value(),
            slot_id=self.spSlotId.value(),
            num_in_slot=self.spNumSlot.value(),
            csw_id=self.spCswId.value(),
            flags=self.spFlags.value(),
            full_plugin=self.chkFullSma.isChecked(),
        )
        self.txtAmxx.setPlainText(code)
        self._update_slot_sim_preview()

    def _save_weapon_txt(self) -> None:
        wname = sanitize_weaponlist_name(self.edCustomName.text())
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить sprites/weapon_*.txt", f"{wname}.txt", "WeaponList (*.txt)")
        if not out_p:
            return
        Path(out_p).write_text(self.txtWeaponTxt.toPlainText(), encoding="ascii", errors="ignore")
        QMessageBox.information(self, "WeaponList сохранён", f"Файл: {out_p}")

    def _save_sma(self) -> None:
        wname = sanitize_weaponlist_name(self.edCustomName.text())
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить AMXX 1.10 плагин (.sma)", f"sparta_{wname}.sma", "AMXX Pawn (*.sma)")
        if not out_p:
            return
        Path(out_p).write_text(self.txtAmxx.toPlainText(), encoding="utf-8")
        QMessageBox.information(self, "Плагин .sma сохранён", f"Файл: {out_p}")

    def _export_full_bundle(self) -> None:
        out_d = QFileDialog.getExistingDirectory(self, "Выберите папку для экспорта комплекта (.txt + .spr + .sma)")
        if not out_d:
            return
        root = Path(out_d).resolve()
        spr_dir = root / "sprites"
        scr_dir = root / "addons" / "amxmodx" / "scripting"
        spr_dir.mkdir(parents=True, exist_ok=True)
        scr_dir.mkdir(parents=True, exist_ok=True)
        wname = sanitize_weaponlist_name(self.edCustomName.text())
        txt_p = spr_dir / f"{wname}.txt"
        txt_p.write_text(self.txtWeaponTxt.toPlainText(), encoding="ascii", errors="ignore")
        sma_p = scr_dir / f"sparta_{wname}.sma"
        sma_p.write_text(self.txtAmxx.toPlainText(), encoding="utf-8")
        spr_msg = ""
        if self._sheet_img is not None:
            from sparta_studio.core.spr_v2 import build_spr_from_images
            spr_p = spr_dir / f"{self._sheet_stem}.spr"
            build_spr_from_images([self._sheet_img], spr_p, spr_type=2, tex_format=1, dither=False, max_dim=max(256, self._sheet_img.width, self._sheet_img.height))
            spr_msg = f"\nСпрайт: {spr_p}"
        QMessageBox.information(self, "Комплект WeaponList готов", f"Конфиг: {txt_p}{spr_msg}\nAMXX код: {sma_p}")


# ===========================================================================
# 2. Cs16HudScreenCanvas + HudMessageDesignerDialog (HUD / DHUD Visual Editor)
# ===========================================================================

class Cs16HudScreenCanvas(QWidget):
    """Interactive CS 1.6 screen preview (4:3 or 16:9) with draggable HUD/DHUD layers, CS 1.6 UI zones & live effect animation."""

    layerSelected = Signal(int)
    layerMoved = Signal(int, float, float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._layers: list[HudMessageLayer] = []
        self._selected_idx: int = 0
        self._aspect: str = "4:3"
        self._bg_mode: str = "dust2"   # "dust2" | "inferno" | "dark" | "grid"
        self._show_cs16_ui: bool = True
        self._show_safe_zones: bool = True
        self._show_grid: bool = True
        self._dragging_idx: int = -1
        self._drag_offset: tuple[float, float] = (0.0, 0.0)
        self._anim_active: bool = False
        self._anim_t0: float = 0.0
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)
        self._anim_timer.timeout.connect(self._on_anim_tick)
        self.setMinimumSize(640, 440)
        self.setMouseTracking(True)

    def set_state(
        self,
        layers: list[HudMessageLayer],
        selected_idx: int,
        *,
        aspect: str | None = None,
        bg_mode: str | None = None,
        show_cs16_ui: bool | None = None,
        show_safe_zones: bool | None = None,
        show_grid: bool | None = None,
    ) -> None:
        self._layers = layers
        self._selected_idx = selected_idx
        if aspect is not None:
            self._aspect = aspect
        if bg_mode is not None:
            self._bg_mode = bg_mode
        if show_cs16_ui is not None:
            self._show_cs16_ui = show_cs16_ui
        if show_safe_zones is not None:
            self._show_safe_zones = show_safe_zones
        if show_grid is not None:
            self._show_grid = show_grid
        self.update()

    def play_effect_preview(self) -> None:
        self._anim_active = True
        self._anim_t0 = time.perf_counter()
        self._anim_timer.start()
        self.update()

    def stop_effect_preview(self) -> None:
        self._anim_active = False
        self._anim_timer.stop()
        self.update()

    def _on_anim_tick(self) -> None:
        if not self._anim_active:
            return
        max_dur = 2.0
        if 0 <= self._selected_idx < len(self._layers):
            l = self._layers[self._selected_idx]
            max_dur = max(1.5, l.fadeintime + l.holdtime + l.fadeouttime + 0.3)
        if time.perf_counter() - self._anim_t0 > max_dur:
            self.stop_effect_preview()
        else:
            self.update()

    def _screen_rect(self) -> QRectF:
        ratio = (16.0 / 9.0) if self._aspect == "16:9" else (4.0 / 3.0)
        avail_w = max(200.0, float(self.width() - 16))
        avail_h = max(150.0, float(self.height() - 16))
        if avail_w / avail_h > ratio:
            sh = avail_h
            sw = sh * ratio
        else:
            sw = avail_w
            sh = sw / ratio
        sx = (self.width() - sw) * 0.5
        sy = (self.height() - sh) * 0.5
        return QRectF(sx, sy, sw, sh)

    def _norm_to_px(self, sr: QRectF, nx: float, ny: float) -> tuple[float, float]:
        return sr.x() + nx * sr.width(), sr.y() + ny * sr.height()

    def _px_to_norm(self, sr: QRectF, px: float, py: float) -> tuple[float, float]:
        nx = (px - sr.x()) / max(1.0, sr.width())
        ny = (py - sr.y()) / max(1.0, sr.height())
        return max(0.0, min(0.98, nx)), max(0.0, min(0.98, ny))

    def mousePressEvent(self, ev) -> None:
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        sr = self._screen_rect()
        nx, ny = self._px_to_norm(sr, float(ev.pos().x()), float(ev.pos().y()))
        # Hit-test visible layers from top (last) to bottom
        for idx in range(len(self._layers) - 1, -1, -1):
            lay = self._layers[idx]
            if not lay.visible:
                continue
            x0, y0, x1, y1 = estimate_hud_layer_rect(lay, aspect=self._aspect)
            if x0 - 0.01 <= nx <= x1 + 0.01 and y0 - 0.01 <= ny <= y1 + 0.01:
                self._dragging_idx = idx
                self._drag_offset = (nx - x0, ny - y0)
                self._selected_idx = idx
                self.layerSelected.emit(idx)
                self.update()
                return

    def mouseMoveEvent(self, ev) -> None:
        if self._dragging_idx < 0 or self._dragging_idx >= len(self._layers):
            return
        sr = self._screen_rect()
        nx, ny = self._px_to_norm(sr, float(ev.pos().x()), float(ev.pos().y()))
        new_x = round(max(0.0, min(0.96, nx - self._drag_offset[0])), 2)
        new_y = round(max(0.0, min(0.96, ny - self._drag_offset[1])), 2)
        self.layerMoved.emit(self._dragging_idx, new_x, new_y)

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton and self._dragging_idx >= 0:
            self._dragging_idx = -1
            self.update()

    def _draw_background(self, p: QPainter, sr: QRectF) -> None:
        grad = QLinearGradient(sr.left(), sr.top(), sr.left(), sr.bottom())
        if self._bg_mode == "dust2":
            grad.setColorAt(0.0, QColor("#6E88A8"))
            grad.setColorAt(0.42, QColor("#C6B28E"))
            grad.setColorAt(0.45, QColor("#A9926E"))
            grad.setColorAt(1.0, QColor("#7B684B"))
        elif self._bg_mode == "inferno":
            grad.setColorAt(0.0, QColor("#2D2532"))
            grad.setColorAt(0.46, QColor("#61473A"))
            grad.setColorAt(1.0, QColor("#302623"))
        elif self._bg_mode == "dark":
            grad.setColorAt(0.0, QColor("#0B0E14"))
            grad.setColorAt(1.0, QColor("#141923"))
        else:
            grad.setColorAt(0.0, QColor("#121822"))
            grad.setColorAt(1.0, QColor("#121822"))
        p.fillRect(sr, QBrush(grad))

        if self._show_grid:
            p.setPen(QPen(QColor(255, 255, 255, 26), 1))
            f_sm = QFont("Consolas", 8)
            p.setFont(f_sm)
            for k in range(1, 10):
                t = k / 10.0
                x, _ = self._norm_to_px(sr, t, 0.0)
                _, y = self._norm_to_px(sr, 0.0, t)
                p.drawLine(int(x), int(sr.top()), int(x), int(sr.bottom()))
                p.drawLine(int(sr.left()), int(y), int(sr.right()), int(y))
                p.setPen(QColor(255, 255, 255, 95))
                p.drawText(int(x) + 2, int(sr.top()) + 11, f"{t:.1f}")
                p.drawText(int(sr.left()) + 3, int(y) - 2, f"{t:.1f}")
                p.setPen(QPen(QColor(255, 255, 255, 26), 1))

        # Center crosshair guide lines
        cx, cy = self._norm_to_px(sr, 0.5, 0.5)
        p.setPen(QPen(QColor(240, 186, 73, 55), 1, Qt.PenStyle.DashLine))
        p.drawLine(int(cx), int(sr.top()), int(cx), int(sr.bottom()))
        p.drawLine(int(sr.left()), int(cy), int(sr.right()), int(cy))

    def _draw_cs16_ui(self, p: QPainter, sr: QRectF) -> None:
        if not self._show_cs16_ui:
            return
        # 1. Radar (top-left)
        rx0, ry0 = self._norm_to_px(sr, 0.015, 0.02)
        r_rad = min(sr.width(), sr.height()) * 0.115
        p.setPen(QPen(QColor(150, 220, 165, 190), 2))
        p.setBrush(QColor(24, 58, 36, 155))
        p.drawEllipse(QRectF(rx0, ry0, r_rad * 2, r_rad * 2))
        p.setPen(QColor(180, 255, 195, 190))
        p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        p.drawText(QRectF(rx0, ry0, r_rad * 2, r_rad * 2), Qt.AlignmentFlag.AlignCenter, "RADAR")

        # 2. Killfeed (top-right)
        kx, ky = self._norm_to_px(sr, 0.70, 0.03)
        p.setFont(QFont("Tahoma", 9, QFont.Weight.Bold))
        p.setPen(QColor(255, 100, 100, 210))
        p.drawText(int(kx), int(ky + 12), "Player_T  [AK-47]  Bot_CT")
        p.setPen(QColor(110, 185, 255, 210))
        p.drawText(int(kx), int(ky + 28), "VIP_Pro   [AWP]    Enemy")

        # 3. Chat (bottom-left)
        chx, chy = self._norm_to_px(sr, 0.025, 0.72)
        p.setFont(QFont("Tahoma", 9))
        p.setPen(QColor(255, 210, 95, 190))
        p.drawText(int(chx), int(chy + 12), "[VIP] Player : го на Б!")
        p.setPen(QColor(135, 235, 145, 190))
        p.drawText(int(chx), int(chy + 28), "* Dead * Bot_1 : nice shot")

        # 4. Bottom CS 1.6 HUD bar (HP, Armor, Timer, Money, Ammo)
        by = sr.bottom() - sr.height() * 0.09
        p.setFont(QFont("Consolas", max(10, int(sr.height() * 0.032)), QFont.Weight.Bold))
        amber = QColor(255, 180, 32, 225)
        p.setPen(amber)
        p.drawText(int(sr.left() + sr.width() * 0.02), int(by + 24), "+ 100    ⛨ 100")
        p.drawText(int(sr.left() + sr.width() * 0.46), int(by + 24), "1:45")
        p.drawText(int(sr.left() + sr.width() * 0.80), int(by + 24), "30 | 90")
        p.setPen(QColor(100, 235, 110, 215))
        p.drawText(int(sr.left() + sr.width() * 0.83), int(by - 2), "$ 16000")

        # 5. Crosshair (center)
        cx, cy = self._norm_to_px(sr, 0.5, 0.5)
        p.setPen(QPen(QColor(50, 255, 80, 220), 2))
        p.drawLine(int(cx - 10), int(cy), int(cx - 3), int(cy))
        p.drawLine(int(cx + 3), int(cy), int(cx + 10), int(cy))
        p.drawLine(int(cx), int(cy - 10), int(cx), int(cy - 3))
        p.drawLine(int(cx), int(cy + 3), int(cx), int(cy + 10))

        # Optional faint safe-zone dashed boxes
        if self._show_safe_zones:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(255, 110, 110, 70), 1, Qt.PenStyle.DotLine))
            for z in CS16_HUD_SAFE_ZONES:
                zx0, zy0, zx1, zy1 = z["rect"]
                px0, py0 = self._norm_to_px(sr, zx0, zy0)
                px1, py1 = self._norm_to_px(sr, zx1, zy1)
                p.drawRect(QRectF(px0, py0, px1 - px0, py1 - py0))

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), QColor("#090C12"))
        sr = self._screen_rect()
        self._draw_background(p, sr)
        self._draw_cs16_ui(p, sr)

        # Determine overlapping layer indices for red warning border
        issues = detect_hud_issues(self._layers, aspect=self._aspect)
        warn_indices = {i["layer_index"] for i in issues}

        now_dt = (time.perf_counter() - self._anim_t0) if self._anim_active else -1.0

        for idx, lay in enumerate(self._layers):
            if not lay.visible:
                continue
            # Authentic CS 1.6 HUD vs DHUD typography measured via real QFontMetrics (zero clipping!)
            pt = max(8, int(sr.height() * (0.023 if lay.kind == "dhud" else 0.017)))
            font = QFont("Verdana" if lay.kind == "dhud" else "Tahoma", pt, QFont.Weight.Bold if lay.kind == "dhud" else QFont.Weight.DemiBold)
            p.setFont(font)
            fm = QFontMetrics(font)

            # Effect simulation when playing
            alpha = 255
            disp_text = lay.text or " "
            if self._anim_active and idx == self._selected_idx and now_dt >= 0.0:
                if lay.fadeintime > 0.01 and now_dt < lay.fadeintime:
                    alpha = int(255 * max(0.0, min(1.0, now_dt / lay.fadeintime)))
                elif now_dt > lay.fadeintime + lay.holdtime:
                    rem = max(0.0, 1.0 - (now_dt - lay.fadeintime - lay.holdtime) / max(0.05, lay.fadeouttime))
                    alpha = int(255 * rem)
                if lay.effect == 1:  # flicker
                    alpha = int(alpha * (0.45 + 0.55 * abs(math.sin(now_dt * 14.0))))
                elif lay.effect == 2:  # typewriter
                    cps = max(8.0, len(disp_text) / max(0.4, min(lay.fxtime, 2.5)))
                    shown = max(1, int(now_dt * cps))
                    disp_text = disp_text[:shown]

            lines = (lay.text or " ").splitlines() or [" "]
            bw = float(max(36, max(fm.horizontalAdvance(ln) for ln in lines) + 8))
            bh = float(max(18, fm.lineSpacing() * len(lines) + 4))
            px0 = (sr.center().x() - bw * 0.5) if lay.x < 0.0 else (sr.left() + lay.x * sr.width())
            py0 = (sr.center().y() - bh * 0.5) if lay.y < 0.0 else (sr.top() + lay.y * sr.height())
            px0 = max(sr.left() + 2.0, min(px0, sr.right() - bw - 2.0))
            py0 = max(sr.top() + 2.0, min(py0, sr.bottom() - bh - 2.0))
            box = QRectF(px0, py0, bw, bh)

            is_sel = (idx == self._selected_idx)
            has_warn = idx in warn_indices
            if is_sel or has_warn:
                bcol = QColor("#FF5C66") if has_warn else QColor("#F0BA49")
                p.setPen(QPen(bcol, 2 if is_sel else 1, Qt.PenStyle.DashLine if has_warn else Qt.PenStyle.SolidLine))
                p.setBrush(QColor(bcol.red(), bcol.green(), bcol.blue(), 24))
                p.drawRect(box.adjusted(-4, -3, 4, 3))

            align = Qt.AlignmentFlag.AlignHCenter if lay.x < 0.0 else Qt.AlignmentFlag.AlignLeft
            flags = align | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextDontClip

            # Crisp dark shadow for legibility on bright de_dust2
            p.setPen(QColor(0, 0, 0, min(220, alpha)))
            p.drawText(box.translated(1.5, 1.5), flags, disp_text)
            p.setPen(QColor(lay.r, lay.g, lay.b, alpha))
            p.drawText(box, flags, disp_text)

        # Screen outer border
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#384760"), 2))
        p.drawRect(sr)


class HudMessageDesignerDialog(StudioDialog):
    """Visual CS 1.6 HUD / DHUD Message Editor with Colors, Drag-and-Drop Coordinates & AMXX 1.10 Code Generator."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._layers: list[HudMessageLayer] = []
        self._syncing: bool = False
        self.setWindowTitle(f"SPARTA HUD / DHUD Редактор — Цвета, Координаты и AMXX 1.10 Код (v{APP_VERSION})")
        self.resize(1300, 790)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        lay.addWidget(_step_banner("Перетаскивайте надписи по экрану CS 1.6, подбирайте цвет и эффект. Готовый код AMXX или строки .cfg можно скопировать."))

        # Top toolbar: presets, aspect, background, toggles, play effect
        bar = QHBoxLayout()
        self.cbPreset = QComboBox()
        for pk, pv in HUD_LAYOUT_PRESETS.items():
            self.cbPreset.addItem(pv["name_ru"], pk)
        b_load_p = QPushButton("✨ Загрузить набор")
        b_load_p.setProperty("accent", "sparta")
        b_load_p.clicked.connect(self._load_preset)

        self.cbAspect = QComboBox()
        self.cbAspect.addItem("4:3 (1024×768)", "4:3")
        self.cbAspect.addItem("16:9 (1280×720)", "16:9")
        self.cbAspect.currentIndexChanged.connect(self._refresh_all)

        self.cbBg = QComboBox()
        self.cbBg.addItem("Фон: de_dust2 (светлый)", "dust2")
        self.cbBg.addItem("Фон: de_inferno (сумерки)", "inferno")
        self.cbBg.addItem("Фон: Тёмный тоннель / ZM", "dark")
        self.cbBg.addItem("Фон: Чистая сетка", "grid")
        self.cbBg.currentIndexChanged.connect(self._refresh_all)

        self.chkCsUi = QCheckBox("Интерфейс CS 1.6")
        self.chkCsUi.setChecked(True)
        self.chkCsUi.toggled.connect(self._refresh_all)
        self.chkGrid = QCheckBox("Сетка 0.1")
        self.chkGrid.setChecked(True)
        self.chkGrid.toggled.connect(self._refresh_all)

        b_play = QPushButton("▶ Тест эффекта")
        b_play.setProperty("accent", "ok")
        b_play.clicked.connect(lambda: self.canvas.play_effect_preview())

        bar.addWidget(self.cbPreset)
        bar.addWidget(b_load_p)
        bar.addWidget(self.cbAspect)
        bar.addWidget(self.cbBg)
        bar.addWidget(self.chkCsUi)
        bar.addWidget(self.chkGrid)
        bar.addWidget(b_play)
        lay.addLayout(bar)

        # Center split: Left (Interactive CS 1.6 Canvas + Overlap Warnings) | Right (Layers + Properties + Code)
        mid = QHBoxLayout()

        left = QVBoxLayout()
        self.canvas = Cs16HudScreenCanvas()
        self.canvas.layerSelected.connect(self._on_canvas_selected)
        self.canvas.layerMoved.connect(self._on_canvas_moved)
        left.addWidget(self.canvas, 1)

        self.lblWarnings = QLabel("Наездов на Радар / Чат / HP / Прицел не обнаружено.")
        self.lblWarnings.setWordWrap(True)
        set_qss(self.lblWarnings, "font-weight: 700; color: #3BD484; padding: 4px 2px;")
        left.addWidget(self.lblWarnings)

        # Quick alignment buttons directly under canvas
        al_row = QHBoxLayout()
        al_row.addWidget(QLabel("Быстро поставить:"))
        for lbl_b, ax, ay in (
            ("Под радар", 0.02, 0.26),
            ("Верх центр", -1.0, 0.04),
            ("Над прицелом", -1.0, 0.20),
            ("Под прицелом", -1.0, 0.56),
            ("Справа", 0.74, 0.24),
            ("Над HP", -1.0, 0.83),
        ):
            btn = QPushButton(lbl_b)
            btn.clicked.connect(lambda _=False, x=ax, y=ay: self._quick_place(x, y))
            al_row.addWidget(btn)
        left.addLayout(al_row)
        mid.addLayout(left, 6)

        # Right panel: Layer list + Properties + Output Code Tabs
        right = QVBoxLayout()

        # Layer list bar
        l_bar = QHBoxLayout()
        self.listLayers = QListWidget()
        self.listLayers.setProperty("rawColors", True)          # rows show the real colour of each message
        self.listLayers.setProperty("emptyText", "Добавьте надпись кнопкой HUD или DHUD")
        self.listLayers.setMaximumHeight(96)
        self.listLayers.currentRowChanged.connect(self._on_layer_row_changed)
        l_btns = QVBoxLayout()
        b_add_hud = QPushButton("+ HUD")
        b_add_hud.clicked.connect(lambda: self._add_layer("hud"))
        b_add_dhud = QPushButton("+ DHUD")
        b_add_dhud.clicked.connect(lambda: self._add_layer("dhud"))
        b_del_l = QPushButton("🗑 Удалить")
        b_del_l.clicked.connect(self._delete_layer)
        l_btns.addWidget(b_add_hud)
        l_btns.addWidget(b_add_dhud)
        l_btns.addWidget(b_del_l)
        l_bar.addWidget(self.listLayers, 1)
        l_bar.addLayout(l_btns)
        right.addLayout(l_bar)

        # Properties group
        gb = QGroupBox("Настройки выбранного HUD / DHUD слоя")
        f = QFormLayout(gb)
        f.setVerticalSpacing(5)

        r_nt = QHBoxLayout()
        self.edName = QLineEdit()
        self.edName.textChanged.connect(self._apply_ui_to_layer)
        self.cbKind = QComboBox()
        self.cbKind.addItem("HUD (4 канала)", "hud")
        self.cbKind.addItem("DHUD (жирный · 8 слотов)", "dhud")
        self.cbKind.currentIndexChanged.connect(self._apply_ui_to_layer)
        self.chkVis = QCheckBox("Видим")
        self.chkVis.setChecked(True)
        self.chkVis.toggled.connect(self._apply_ui_to_layer)
        r_nt.addWidget(self.edName, 1)
        r_nt.addWidget(self.cbKind)
        r_nt.addWidget(self.chkVis)
        f.addRow("Слой / Тип:", r_nt)

        self.txtMsg = QPlainTextEdit()
        self.txtMsg.setMaximumHeight(64)
        self.txtMsg.textChanged.connect(self._apply_ui_to_layer)
        f.addRow("Текст:", self.txtMsg)

        self.lblByteInfo = QLabel("")
        set_qss(self.lblByteInfo, "font-size: 11px; color: #9BB0CC;")
        f.addRow("", self.lblByteInfo)

        # Color row: palette button + R/G/B + 10 instant swatches
        col_r = QHBoxLayout()
        self.btnColorPick = QPushButton("🎨 Цвет")
        self.btnColorPick.clicked.connect(self._pick_color_dialog)
        self.spR = QSpinBox(); self.spR.setRange(0, 255); self.spR.setPrefix("R ")
        self.spG = QSpinBox(); self.spG.setRange(0, 255); self.spG.setPrefix("G ")
        self.spB = QSpinBox(); self.spB.setRange(0, 255); self.spB.setPrefix("B ")
        for sp in (self.spR, self.spG, self.spB):
            sp.valueChanged.connect(self._apply_ui_to_layer)
        col_r.addWidget(self.btnColorPick)
        col_r.addWidget(self.spR)
        col_r.addWidget(self.spG)
        col_r.addWidget(self.spB)
        f.addRow("Цвет RGB:", col_r)

        sw_r = QHBoxLayout()
        sw_r.setSpacing(4)
        for nm, (cr, cg, cb) in HUD_COLOR_PRESETS:
            b_sw = QPushButton("")
            b_sw.setFixedSize(26, 20)
            b_sw.setToolTip(f"{nm} ({cr}, {cg}, {cb})")
            set_qss(b_sw, f"background: rgb({cr},{cg},{cb}); border: 1px solid #3A4A64; border-radius: 3px;")
            b_sw.clicked.connect(lambda _=False, r=cr, g=cg, b=cb: self._set_rgb(r, g, b))
            sw_r.addWidget(b_sw)
        sw_r.addStretch(1)
        f.addRow("Пресеты:", sw_r)

        # Coordinates row: X / Y + Center checkboxes
        xy_r = QHBoxLayout()
        self.spX = QDoubleSpinBox(); self.spX.setRange(-1.0, 1.0); self.spX.setSingleStep(0.01); self.spX.setDecimals(2)
        self.spY = QDoubleSpinBox(); self.spY.setRange(-1.0, 1.0); self.spY.setSingleStep(0.01); self.spY.setDecimals(2)
        self.chkCenterX = QCheckBox("Центр X")
        self.chkCenterY = QCheckBox("Центр Y")
        self.spX.valueChanged.connect(self._apply_ui_to_layer)
        self.spY.valueChanged.connect(self._apply_ui_to_layer)
        self.chkCenterX.toggled.connect(self._on_center_toggled)
        self.chkCenterY.toggled.connect(self._on_center_toggled)
        xy_r.addWidget(QLabel("X:")); xy_r.addWidget(self.spX); xy_r.addWidget(self.chkCenterX)
        xy_r.addWidget(QLabel("Y:")); xy_r.addWidget(self.spY); xy_r.addWidget(self.chkCenterY)
        f.addRow("Координаты:", xy_r)

        # Effect & Timing
        ef_r = QHBoxLayout()
        self.cbEffect = QComboBox()
        for ek, ev in HUD_EFFECT_LABELS.items():
            self.cbEffect.addItem(ev, ek)
        self.cbEffect.currentIndexChanged.connect(self._apply_ui_to_layer)
        self.spChan = QSpinBox(); self.spChan.setRange(-1, 4); self.spChan.setPrefix("Канал ")
        self.spChan.valueChanged.connect(self._apply_ui_to_layer)
        ef_r.addWidget(self.cbEffect, 1)
        ef_r.addWidget(self.spChan)
        f.addRow("Эффект:", ef_r)

        tm_r = QHBoxLayout()
        self.spHold = QDoubleSpinBox(); self.spHold.setRange(0.1, 60.0); self.spHold.setDecimals(2); self.spHold.setPrefix("Hold ")
        self.spFadeIn = QDoubleSpinBox(); self.spFadeIn.setRange(0.0, 10.0); self.spFadeIn.setDecimals(2); self.spFadeIn.setPrefix("In ")
        self.spFadeOut = QDoubleSpinBox(); self.spFadeOut.setRange(0.0, 10.0); self.spFadeOut.setDecimals(2); self.spFadeOut.setPrefix("Out ")
        self.spFxTime = QDoubleSpinBox(); self.spFxTime.setRange(0.0, 30.0); self.spFxTime.setDecimals(2); self.spFxTime.setPrefix("FX ")
        for sp in (self.spHold, self.spFadeIn, self.spFadeOut, self.spFxTime):
            sp.valueChanged.connect(self._apply_ui_to_layer)
            tm_r.addWidget(sp)
        f.addRow("Тайминги (сек):", tm_r)
        right.addWidget(gb)

        # Live Code Tabs (AMXX 1.10 Pawn + Plugin .cfg)
        self.codeTabs = QTabWidget()
        t_p = QWidget()
        tpl = QVBoxLayout(t_p)
        opt_r = QHBoxLayout()
        self.chkSyncHud = QCheckBox("Использовать ShowSyncHudMsg (рекомендуется)")
        self.chkSyncHud.setChecked(True)
        self.chkSyncHud.toggled.connect(self._rebuild_code)
        self.chkFullHudSma = QCheckBox("Полный .sma")
        self.chkFullHudSma.toggled.connect(self._rebuild_code)
        opt_r.addWidget(self.chkSyncHud)
        opt_r.addWidget(self.chkFullHudSma)
        opt_r.addStretch(1)
        tpl.addLayout(opt_r)

        self.txtHudCode = QPlainTextEdit()
        self.txtHudCode.setReadOnly(True)
        set_qss(self.txtHudCode, "font-family: Consolas, monospace; font-size: 11px;")
        tpl.addWidget(self.txtHudCode, 1)
        self.codeTabs.addTab(t_p, "🔌 AMXX Pawn")

        t_c = QWidget()
        tcl = QVBoxLayout(t_c)
        self.txtCfgCode = QPlainTextEdit()
        self.txtCfgCode.setReadOnly(True)
        set_qss(self.txtCfgCode, "font-family: Consolas, monospace; font-size: 11px;")
        tcl.addWidget(self.txtCfgCode, 1)
        self.codeTabs.addTab(t_c, "⚙ Конфиг .cfg")
        right.addWidget(self.codeTabs, 1)

        mid.addLayout(right, 5)
        lay.addLayout(mid, 1)

        # Footer buttons
        foot = QHBoxLayout()
        b_copy = QPushButton("📋 Копировать код")
        b_copy.setProperty("accent", "sparta")
        b_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.txtHudCode.toPlainText()))
        b_copy_cfg = QPushButton("📋 Копировать .cfg")
        b_copy_cfg.clicked.connect(lambda: QApplication.clipboard().setText(self.txtCfgCode.toPlainText()))
        b_save_sma = QPushButton("💾 Сохранить .sma...")
        b_save_sma.setProperty("accent", "ok")
        b_save_sma.clicked.connect(self._save_sma)
        b_save_json = QPushButton("💾 Пресет (.json)...")
        b_save_json.clicked.connect(self._save_json_preset)
        b_load_json = QPushButton("📂 Загрузить (.json)...")
        b_load_json.clicked.connect(self._load_json_preset)
        b_close = QPushButton("Закрыть")
        b_close.clicked.connect(self.accept)
        foot.addWidget(b_copy)
        foot.addWidget(b_copy_cfg)
        foot.addWidget(b_load_json)
        foot.addWidget(b_save_json)
        foot.addStretch(1)
        foot.addWidget(b_save_sma)
        foot.addWidget(b_close)
        lay.addLayout(foot)

        self._load_preset()

    def _load_preset(self) -> None:
        pk = str(self.cbPreset.currentData() or "public_pack")
        preset = HUD_LAYOUT_PRESETS.get(pk, HUD_LAYOUT_PRESETS["public_pack"])
        self._layers = [HudMessageLayer.from_dict(l.to_dict()) for l in preset["layers"]]
        self._rebuild_layer_list(0)

    def _rebuild_layer_list(self, sel_idx: int) -> None:
        self._syncing = True
        self.listLayers.clear()
        for i, l in enumerate(self._layers):
            tag = "DHUD" if l.kind == "dhud" else f"HUD ch:{l.channel}"
            eye = "👁" if l.visible else "🚫"
            it = QListWidgetItem(f"{eye} [{tag}] {l.name}  ({l.x:.2f}, {l.y:.2f})")
            it.setForeground(QColor(l.r, l.g, l.b))
            self.listLayers.addItem(it)
        self._syncing = False
        if self._layers:
            sel = max(0, min(sel_idx, len(self._layers) - 1))
            self.listLayers.setCurrentRow(sel)
            self._load_layer_into_ui(sel)
        self._refresh_all()

    def _on_layer_row_changed(self, row: int) -> None:
        if self._syncing or not (0 <= row < len(self._layers)):
            return
        self._load_layer_into_ui(row)
        self._refresh_all()

    def _load_layer_into_ui(self, idx: int) -> None:
        l = self._layers[idx]
        self._syncing = True
        self.edName.setText(l.name)
        self.cbKind.setCurrentIndex(1 if l.kind == "dhud" else 0)
        self.chkVis.setChecked(l.visible)
        self.txtMsg.setPlainText(l.text)
        self.spR.setValue(l.r); self.spG.setValue(l.g); self.spB.setValue(l.b)
        self.chkCenterX.setChecked(l.x < 0.0)
        self.chkCenterY.setChecked(l.y < 0.0)
        self.spX.setValue(l.x); self.spY.setValue(l.y)
        self.spX.setEnabled(l.x >= 0.0)
        self.spY.setEnabled(l.y >= 0.0)
        self.cbEffect.setCurrentIndex(max(0, min(2, l.effect)))
        self.spChan.setValue(l.channel)
        self.spChan.setEnabled(l.kind == "hud")
        self.spHold.setValue(l.holdtime)
        self.spFadeIn.setValue(l.fadeintime)
        self.spFadeOut.setValue(l.fadeouttime)
        self.spFxTime.setValue(l.fxtime)
        self._update_color_button(l.r, l.g, l.b)
        self._update_byte_label(l)
        self._syncing = False

    def _update_color_button(self, r: int, g: int, b: int) -> None:
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        fg = "#0B0E14" if lum > 140 else "#FFFFFF"
        set_qss(self.btnColorPick, f"background: rgb({r},{g},{b}); color: {fg}; font-weight: 700;")

    def _update_byte_label(self, l: HudMessageLayer) -> None:
        nb = len(l.text.encode("utf-8"))
        if l.kind == "dhud":
            col = "#3BD484" if nb <= DHUD_MAX_UTF8_BYTES else "#FF5C66"
            self.lblByteInfo.setText(f"Длина DHUD: {nb} / {DHUD_MAX_UTF8_BYTES} байт UTF-8")
            set_qss(self.lblByteInfo, f"font-size: 11px; font-weight: 700; color: {col};")
        else:
            self.lblByteInfo.setText(f"Длина HUD: {nb} байт UTF-8 (лимит ~470 байт)")
            set_qss(self.lblByteInfo, "font-size: 11px; color: #9BB0CC;")

    def _on_center_toggled(self) -> None:
        if self._syncing:
            return
        self._syncing = True
        if self.chkCenterX.isChecked():
            self.spX.setValue(-1.0)
            self.spX.setEnabled(False)
        else:
            if self.spX.value() < 0.0:
                self.spX.setValue(0.35)
            self.spX.setEnabled(True)
        if self.chkCenterY.isChecked():
            self.spY.setValue(-1.0)
            self.spY.setEnabled(False)
        else:
            if self.spY.value() < 0.0:
                self.spY.setValue(0.25)
            self.spY.setEnabled(True)
        self._syncing = False
        self._apply_ui_to_layer()

    def _apply_ui_to_layer(self) -> None:
        if self._syncing:
            return
        idx = self.listLayers.currentRow()
        if not (0 <= idx < len(self._layers)):
            return
        l = self._layers[idx]
        l.name = self.edName.text().strip() or f"HUD #{idx + 1}"
        l.kind = str(self.cbKind.currentData() or "hud")
        l.visible = self.chkVis.isChecked()
        l.text = self.txtMsg.toPlainText()
        l.r, l.g, l.b = self.spR.value(), self.spG.value(), self.spB.value()
        l.x = -1.0 if self.chkCenterX.isChecked() else round(self.spX.value(), 2)
        l.y = -1.0 if self.chkCenterY.isChecked() else round(self.spY.value(), 2)
        l.effect = int(self.cbEffect.currentData() or 0)
        l.channel = self.spChan.value()
        l.holdtime = self.spHold.value()
        l.fadeintime = self.spFadeIn.value()
        l.fadeouttime = self.spFadeOut.value()
        l.fxtime = self.spFxTime.value()
        self.spChan.setEnabled(l.kind == "hud")
        self._update_color_button(l.r, l.g, l.b)
        self._update_byte_label(l)

        # Update list row label cleanly without resetting selection
        it = self.listLayers.item(idx)
        if it is not None:
            tag = "DHUD" if l.kind == "dhud" else f"HUD ch:{l.channel}"
            eye = "👁" if l.visible else "🚫"
            it.setText(f"{eye} [{tag}] {l.name}  ({l.x:.2f}, {l.y:.2f})")
            it.setForeground(QColor(l.r, l.g, l.b))
        self._refresh_all()

    def _set_rgb(self, r: int, g: int, b: int) -> None:
        self._syncing = True
        self.spR.setValue(r); self.spG.setValue(g); self.spB.setValue(b)
        self._syncing = False
        self._apply_ui_to_layer()

    def _pick_color_dialog(self) -> None:
        col = QColorDialog.getColor(QColor(self.spR.value(), self.spG.value(), self.spB.value()), self, "Выберите цвет HUD / DHUD")
        if col.isValid():
            self._set_rgb(col.red(), col.green(), col.blue())

    def _quick_place(self, ax: float, ay: float) -> None:
        idx = self.listLayers.currentRow()
        if not (0 <= idx < len(self._layers)):
            return
        l = self._layers[idx]
        l.x = ax
        l.y = ay
        self._load_layer_into_ui(idx)
        self._apply_ui_to_layer()

    def _on_canvas_selected(self, idx: int) -> None:
        if 0 <= idx < self.listLayers.count():
            self.listLayers.setCurrentRow(idx)

    def _on_canvas_moved(self, idx: int, nx: float, ny: float) -> None:
        if not (0 <= idx < len(self._layers)):
            return
        l = self._layers[idx]
        l.x = nx
        l.y = ny
        self._load_layer_into_ui(idx)
        self._apply_ui_to_layer()

    def _add_layer(self, kind: str) -> None:
        n = len(self._layers) + 1
        self._layers.append(HudMessageLayer(
            name=f"{'DHUD' if kind == 'dhud' else 'HUD'} #{n}",
            kind=kind,
            text="Новый текст HUD" if kind == "hud" else "ВАЖНОЕ СООБЩЕНИЕ!",
            r=240 if kind == "dhud" else 0,
            g=186 if kind == "dhud" else 225,
            b=73 if kind == "dhud" else 255,
            x=-1.0, y=0.32,
            channel=-1 if kind == "dhud" else min(4, n),
        ))
        self._rebuild_layer_list(len(self._layers) - 1)

    def _delete_layer(self) -> None:
        idx = self.listLayers.currentRow()
        if 0 <= idx < len(self._layers) and len(self._layers) > 1:
            self._layers.pop(idx)
            self._rebuild_layer_list(max(0, idx - 1))

    def _refresh_all(self) -> None:
        idx = max(0, self.listLayers.currentRow())
        aspect = str(self.cbAspect.currentData() or "4:3")
        bg = str(self.cbBg.currentData() or "dust2")
        self.canvas.set_state(
            self._layers, idx,
            aspect=aspect, bg_mode=bg,
            show_cs16_ui=self.chkCsUi.isChecked(),
            show_safe_zones=self.chkCsUi.isChecked(),
            show_grid=self.chkGrid.isChecked(),
        )
        issues = detect_hud_issues(self._layers, aspect=aspect)
        if not issues:
            self.lblWarnings.setText("Всё чисто: наездов на Радар / Чат / HP / Прицел и конфликтов каналов нет.")
            set_qss(self.lblWarnings, "font-weight: 700; color: #3BD484; padding: 4px 2px;")
        else:
            has_err = any(i["severity"] == "error" for i in issues)
            self.lblWarnings.setText(" · ".join(i["message"] for i in issues[:3]))
            set_qss(self.lblWarnings, f"font-weight: 700; color: {'#FF5C66' if has_err else '#F0BA49'}; padding: 4px 2px;")
        self._rebuild_code()

    def _rebuild_code(self) -> None:
        code = generate_hud_amxx_code(
            self._layers,
            use_sync_hud=self.chkSyncHud.isChecked(),
            full_plugin=self.chkFullHudSma.isChecked(),
        )
        self.txtHudCode.setPlainText(code)
        self.txtCfgCode.setPlainText(generate_hud_cfg_lines(self._layers))

    def _save_sma(self) -> None:
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить AMXX 1.10 HUD плагин (.sma)", "sparta_custom_hud.sma", "AMXX Pawn (*.sma)")
        if not out_p:
            return
        full_code = generate_hud_amxx_code(self._layers, use_sync_hud=self.chkSyncHud.isChecked(), full_plugin=True)
        Path(out_p).write_text(full_code, encoding="utf-8")
        QMessageBox.information(self, "Плагин HUD сохранён", f"Файл: {out_p}")

    def _save_json_preset(self) -> None:
        out_p, _ = QFileDialog.getSaveFileName(self, "Сохранить набор HUD слоёв (.json)", "sparta_hud_layout.json", "JSON (*.json)")
        if not out_p:
            return
        Path(out_p).write_text(json.dumps([l.to_dict() for l in self._layers], ensure_ascii=False, indent=2), encoding="utf-8")
        QMessageBox.information(self, "Пресет HUD сохранён", f"Файл: {out_p}")

    def _load_json_preset(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Загрузить набор HUD слоёв (.json)", "", "JSON (*.json)")
        if not f:
            return
        raw = json.loads(Path(f).read_text("utf-8"))
        if isinstance(raw, list) and raw:
            self._layers = [HudMessageLayer.from_dict(x) for x in raw if isinstance(x, dict)]
            self._rebuild_layer_list(0)
