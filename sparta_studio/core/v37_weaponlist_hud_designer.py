"""v3.7.1 Core Engine:
  1. Interactive CS 1.6 WeaponList Editor (`sprites/weapon_*.txt` + `MSG_WeaponList` AMXX 1.10 / ReAPI)
  2. Visual HUD / DHUD Message Designer (`set_hudmessage` / `set_dhudmessage`, RGB colors, X/Y coords,
     CS 1.6 HUD safe-zone overlap detection, 128-byte DHUD check, AMXX 1.10 Pawn & plugin .cfg export)
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

from PIL import Image, ImageDraw

from sparta_studio.core.v37_hud_motd_studio import parse_weapon_hud_txt, serialize_weapon_hud_txt

# ===========================================================================
# 1. Complete Authentic CS 1.6 WeaponList Database (29 Weapons, ReGameDLL / CSW_*)
# ===========================================================================
# Verified against CS 1.6 CBasePlayerWeapon::GetItemInfo & AMXX 1.10 cstrike_const.inc:
#   ammo_id: 1=.338(AWP), 2=7.62(AK47/Scout/G3SG1), 3=5.56Box(M249), 4=5.56(M4A1/FAMAS/Galil/AUG/SG552/SG550),
#            5=12g(M3/XM1014), 6=.45ACP(USP/UMP45/MAC10), 7=5.7mm(FiveSeven/P90), 8=.50AE(Deagle),
#            9=.357SIG(P228), 10=9mm(Glock/MP5/TMP/Elite), 11=Flash, 12=HE, 13=Smoke, 14=C4, -1=Knife

CS16_WEAPONLIST_DB: dict[str, dict[str, Any]] = {
    "weapon_ak47":         {"label": "AK-47",              "csw_id": 28, "csw_const": "CSW_AK47",         "ammo_id": 2,  "max_ammo": 90,  "slot": 0, "pos": 1,  "flags": 0,  "ammo_label": "7.62mm (90)",     "ammo_rect": (72, 72, 24, 24), "zoom": False},
    "weapon_m4a1":         {"label": "M4A1",               "csw_id": 22, "csw_const": "CSW_M4A1",         "ammo_id": 4,  "max_ammo": 90,  "slot": 0, "pos": 6,  "flags": 0,  "ammo_label": "5.56mm (90)",     "ammo_rect": (0, 96, 24, 24),  "zoom": False},
    "weapon_awp":          {"label": "AWP",                "csw_id": 18, "csw_const": "CSW_AWP",          "ammo_id": 1,  "max_ammo": 30,  "slot": 0, "pos": 2,  "flags": 0,  "ammo_label": ".338 Mag (30)",   "ammo_rect": (24, 96, 24, 24), "zoom": True},
    "weapon_deagle":       {"label": "Desert Eagle",       "csw_id": 26, "csw_const": "CSW_DEAGLE",       "ammo_id": 8,  "max_ammo": 35,  "slot": 1, "pos": 1,  "flags": 0,  "ammo_label": ".50 AE (35)",     "ammo_rect": (24, 72, 24, 24), "zoom": False},
    "weapon_knife":        {"label": "Knife (Нож)",        "csw_id": 29, "csw_const": "CSW_KNIFE",        "ammo_id": -1, "max_ammo": -1,  "slot": 2, "pos": 1,  "flags": 0,  "ammo_label": "Нет патронов",    "ammo_rect": (72, 72, 24, 24), "zoom": False},
    "weapon_usp":          {"label": "USP .45",            "csw_id": 16, "csw_const": "CSW_USP",          "ammo_id": 6,  "max_ammo": 100, "slot": 1, "pos": 4,  "flags": 0,  "ammo_label": ".45 ACP (100)",   "ammo_rect": (96, 72, 24, 24), "zoom": False},
    "weapon_glock18":      {"label": "Glock-18",           "csw_id": 17, "csw_const": "CSW_GLOCK18",      "ammo_id": 10, "max_ammo": 120, "slot": 1, "pos": 2,  "flags": 0,  "ammo_label": "9mm (120)",       "ammo_rect": (48, 72, 24, 24), "zoom": False},
    "weapon_famas":        {"label": "FAMAS",              "csw_id": 15, "csw_const": "CSW_FAMAS",        "ammo_id": 4,  "max_ammo": 90,  "slot": 0, "pos": 18, "flags": 0,  "ammo_label": "5.56mm (90)",     "ammo_rect": (0, 96, 24, 24),  "zoom": False},
    "weapon_galil":        {"label": "Galil",              "csw_id": 14, "csw_const": "CSW_GALIL",        "ammo_id": 4,  "max_ammo": 90,  "slot": 0, "pos": 17, "flags": 0,  "ammo_label": "5.56mm (90)",     "ammo_rect": (0, 96, 24, 24),  "zoom": False},
    "weapon_aug":          {"label": "AUG (Bullpup)",      "csw_id": 8,  "csw_const": "CSW_AUG",          "ammo_id": 4,  "max_ammo": 90,  "slot": 0, "pos": 14, "flags": 0,  "ammo_label": "5.56mm (90)",     "ammo_rect": (0, 96, 24, 24),  "zoom": False},
    "weapon_sg552":        {"label": "SG-552 (Krieg)",     "csw_id": 27, "csw_const": "CSW_SG552",        "ammo_id": 4,  "max_ammo": 90,  "slot": 0, "pos": 10, "flags": 0,  "ammo_label": "5.56mm (90)",     "ammo_rect": (0, 96, 24, 24),  "zoom": False},
    "weapon_scout":        {"label": "Scout (SSG)",        "csw_id": 3,  "csw_const": "CSW_SCOUT",        "ammo_id": 2,  "max_ammo": 90,  "slot": 0, "pos": 9,  "flags": 0,  "ammo_label": "7.62mm (90)",     "ammo_rect": (72, 72, 24, 24), "zoom": True},
    "weapon_g3sg1":        {"label": "G3SG1",              "csw_id": 24, "csw_const": "CSW_G3SG1",        "ammo_id": 2,  "max_ammo": 90,  "slot": 0, "pos": 3,  "flags": 0,  "ammo_label": "7.62mm (90)",     "ammo_rect": (72, 72, 24, 24), "zoom": True},
    "weapon_sg550":        {"label": "SG-550",             "csw_id": 13, "csw_const": "CSW_SG550",        "ammo_id": 4,  "max_ammo": 90,  "slot": 0, "pos": 16, "flags": 0,  "ammo_label": "5.56mm (90)",     "ammo_rect": (0, 96, 24, 24),  "zoom": True},
    "weapon_mp5navy":      {"label": "MP5 Navy",           "csw_id": 19, "csw_const": "CSW_MP5NAVY",      "ammo_id": 10, "max_ammo": 120, "slot": 0, "pos": 7,  "flags": 0,  "ammo_label": "9mm (120)",       "ammo_rect": (48, 72, 24, 24), "zoom": False},
    "weapon_p90":          {"label": "P90",                "csw_id": 30, "csw_const": "CSW_P90",          "ammo_id": 7,  "max_ammo": 100, "slot": 0, "pos": 8,  "flags": 0,  "ammo_label": "5.7mm (100)",     "ammo_rect": (120, 72, 24, 24),"zoom": False},
    "weapon_ump45":        {"label": "UMP-45",             "csw_id": 12, "csw_const": "CSW_UMP45",        "ammo_id": 6,  "max_ammo": 100, "slot": 0, "pos": 15, "flags": 0,  "ammo_label": ".45 ACP (100)",   "ammo_rect": (96, 72, 24, 24), "zoom": False},
    "weapon_mac10":        {"label": "MAC-10",             "csw_id": 7,  "csw_const": "CSW_MAC10",        "ammo_id": 6,  "max_ammo": 100, "slot": 0, "pos": 13, "flags": 0,  "ammo_label": ".45 ACP (100)",   "ammo_rect": (96, 72, 24, 24), "zoom": False},
    "weapon_tmp":          {"label": "TMP",                "csw_id": 23, "csw_const": "CSW_TMP",          "ammo_id": 10, "max_ammo": 120, "slot": 0, "pos": 11, "flags": 0,  "ammo_label": "9mm (120)",       "ammo_rect": (48, 72, 24, 24), "zoom": False},
    "weapon_m3":           {"label": "M3 Shotgun",         "csw_id": 21, "csw_const": "CSW_M3",           "ammo_id": 5,  "max_ammo": 32,  "slot": 0, "pos": 5,  "flags": 0,  "ammo_label": "12 Gauge (32)",   "ammo_rect": (0, 72, 24, 24),  "zoom": False},
    "weapon_xm1014":       {"label": "XM1014 AutoShotgun", "csw_id": 5,  "csw_const": "CSW_XM1014",       "ammo_id": 5,  "max_ammo": 32,  "slot": 0, "pos": 12, "flags": 0,  "ammo_label": "12 Gauge (32)",   "ammo_rect": (0, 72, 24, 24),  "zoom": False},
    "weapon_m249":         {"label": "M249 SAW",           "csw_id": 20, "csw_const": "CSW_M249",         "ammo_id": 3,  "max_ammo": 200, "slot": 0, "pos": 4,  "flags": 0,  "ammo_label": "5.56 Box (200)",  "ammo_rect": (0, 96, 24, 24),  "zoom": False},
    "weapon_p228":         {"label": "P228",               "csw_id": 1,  "csw_const": "CSW_P228",         "ammo_id": 9,  "max_ammo": 52,  "slot": 1, "pos": 3,  "flags": 0,  "ammo_label": ".357 SIG (52)",   "ammo_rect": (120, 96, 24, 24),"zoom": False},
    "weapon_elite":        {"label": "Dual Elites",        "csw_id": 10, "csw_const": "CSW_ELITE",        "ammo_id": 10, "max_ammo": 120, "slot": 1, "pos": 5,  "flags": 0,  "ammo_label": "9mm (120)",       "ammo_rect": (48, 72, 24, 24), "zoom": False},
    "weapon_fiveseven":    {"label": "Five-Seven",         "csw_id": 11, "csw_const": "CSW_FIVESEVEN",    "ammo_id": 7,  "max_ammo": 100, "slot": 1, "pos": 6,  "flags": 0,  "ammo_label": "5.7mm (100)",     "ammo_rect": (120, 72, 24, 24),"zoom": False},
    "weapon_hegrenade":    {"label": "HE Grenade",         "csw_id": 4,  "csw_const": "CSW_HEGRENADE",    "ammo_id": 12, "max_ammo": 1,   "slot": 3, "pos": 1,  "flags": 24, "ammo_label": "HE (1)",          "ammo_rect": (48, 96, 24, 24), "zoom": False},
    "weapon_flashbang":    {"label": "Flashbang",          "csw_id": 25, "csw_const": "CSW_FLASHBANG",    "ammo_id": 11, "max_ammo": 2,   "slot": 3, "pos": 2,  "flags": 24, "ammo_label": "Flash (2)",       "ammo_rect": (72, 96, 24, 24), "zoom": False},
    "weapon_smokegrenade": {"label": "Smoke Grenade",      "csw_id": 9,  "csw_const": "CSW_SMOKEGRENADE", "ammo_id": 13, "max_ammo": 1,   "slot": 3, "pos": 3,  "flags": 24, "ammo_label": "Smoke (1)",       "ammo_rect": (96, 96, 24, 24), "zoom": False},
    "weapon_c4":           {"label": "C4 Bomb",            "csw_id": 6,  "csw_const": "CSW_C4",           "ammo_id": 14, "max_ammo": 1,   "slot": 4, "pos": 3,  "flags": 24, "ammo_label": "C4 (1)",          "ammo_rect": (96, 96, 24, 24), "zoom": False},
}

_STOCK_HUD_SPRITES: set[str] = {
    "640hud1", "640hud2", "640hud3", "640hud4", "640hud5", "640hud6", "640hud7",
    "640hud8", "640hud9", "640hud10", "640hud11", "640hud12", "640hud13", "640hud14",
    "640hud15", "640hud16", "640hud17", "640hud18", "640hud19", "640hud20",
    "320hud1", "320hud2", "crosshairs", "sniper_scope", "ch_sniper",
}


def sanitize_weaponlist_name(raw_name: str, fallback: str = "weapon_ak47_custom") -> str:
    clean = re.sub(r"[^a-z0-9_]", "_", raw_name.strip().lower()).strip("_")
    if not clean:
        return fallback
    if not clean.startswith("weapon_"):
        clean = "weapon_" + clean
    return clean[:32]


def build_default_weaponlist_slots(base_weapon_key: str, custom_sprite_stem: str) -> list[dict[str, Any]]:
    """Build standard CS 1.6 640-res slot definitions for any base weapon and custom sprite stem."""
    info = CS16_WEAPONLIST_DB.get(base_weapon_key, CS16_WEAPONLIST_DB["weapon_ak47"])
    ax, ay, aw, ah = info["ammo_rect"]
    spr = re.sub(r"[^a-z0-9_/-]", "_", custom_sprite_stem.strip().lower()) or "640hud_custom"
    slots: list[dict[str, Any]] = [
        {"name": "weapon",    "res": 640, "sprite": spr,          "x": 0,  "y": 0,  "w": 170, "h": 45},
        {"name": "weapon_s",  "res": 640, "sprite": spr,          "x": 0,  "y": 48, "w": 170, "h": 45},
        {"name": "ammo",      "res": 640, "sprite": "640hud7",    "x": ax, "y": ay, "w": aw,  "h": ah},
        {"name": "crosshair", "res": 640, "sprite": "crosshairs", "x": 24, "y": 0,  "w": 24,  "h": 24},
        {"name": "autoaim",   "res": 640, "sprite": "crosshairs", "x": 0,  "y": 72, "w": 24,  "h": 24},
    ]
    if info.get("zoom"):
        slots.append({"name": "zoom",         "res": 640, "sprite": "sniper_scope", "x": 0, "y": 0, "w": 256, "h": 256})
        slots.append({"name": "zoom_autoaim", "res": 640, "sprite": "sniper_scope", "x": 0, "y": 0, "w": 256, "h": 256})
    return slots


def generate_weaponlist_amxx_code(
    custom_weapon_name: str,
    base_weapon_key: str,
    slots: list[dict[str, Any]],
    *,
    ammo_id: int | None = None,
    max_ammo: int | None = None,
    sec_ammo_id: int = -1,
    sec_max_ammo: int = -1,
    slot_id: int | None = None,
    num_in_slot: int | None = None,
    csw_id: int | None = None,
    flags: int | None = None,
    full_plugin: bool = True,
) -> str:
    """
    Generate clean, warning-free AMX Mod X 1.10 Pawn code for a CS 1.6 custom WeaponList:
      - precache_generic() for sprites/<custom>.txt and every non-stock sprite used in slots
      - register_clcmd() forwarding custom weapon selection back to base weapon
      - SendWeaponList(id, bool:bCustom) helper with exact MSG_ONE WeaponList packet
    """
    info = CS16_WEAPONLIST_DB.get(base_weapon_key, CS16_WEAPONLIST_DB["weapon_ak47"])
    w_custom = sanitize_weaponlist_name(custom_weapon_name)
    w_base = base_weapon_key if base_weapon_key in CS16_WEAPONLIST_DB else "weapon_ak47"

    p_ammo = info["ammo_id"] if ammo_id is None else int(ammo_id)
    p_max = info["max_ammo"] if max_ammo is None else int(max_ammo)
    p_slot = info["slot"] if slot_id is None else int(slot_id)
    p_pos = info["pos"] if num_in_slot is None else int(num_in_slot)
    p_csw = info["csw_id"] if csw_id is None else int(csw_id)
    p_flags = info["flags"] if flags is None else int(flags)

    custom_sprs: list[str] = []
    for sl in slots:
        st = str(sl.get("sprite", "")).strip()
        if st and st.lower() not in _STOCK_HUD_SPRITES and st not in custom_sprs:
            custom_sprs.append(st)

    precache_lines = [f'    precache_generic("sprites/{w_custom}.txt");']
    for sp in custom_sprs:
        precache_lines.append(f'    precache_generic("sprites/{sp}.spr");')

    helper_block = f"""stock SendWeaponList(const id, const bool:bCustom = true)
{{
    if (!is_user_connected(id))
        return;

    message_begin(MSG_ONE, g_msgWeaponList, _, id);
    write_string(bCustom ? WEAPONLIST_CUSTOM : WEAPONLIST_BASE);
    write_byte({p_ammo});  // PrimaryAmmoID ({info['ammo_label']})
    write_byte({p_max});  // PrimaryAmmoMaxAmount
    write_byte({int(sec_ammo_id)});  // SecondaryAmmoID
    write_byte({int(sec_max_ammo)});  // SecondaryAmmoMaxAmount
    write_byte({p_slot});  // SlotID (0..4)
    write_byte({p_pos});  // NumberInSlot
    write_byte({p_csw});  // WeaponID ({info['csw_const']})
    write_byte({p_flags});  // Flags
    message_end();
}}"""

    if not full_plugin:
        return (
            f'// WeaponList: {w_custom} (база: {w_base})\n'
            f'new const WEAPONLIST_CUSTOM[] = "{w_custom}";\n'
            f'new const WEAPONLIST_BASE[]   = "{w_base}";\n'
            f'new g_msgWeaponList;\n\n'
            f'// В plugin_precache():\n' + "\n".join(precache_lines) + "\n\n"
            f'// В plugin_init():\n'
            f'    g_msgWeaponList = get_user_msgid("WeaponList");\n'
            f'    register_clcmd(WEAPONLIST_CUSTOM, "Cmd_SelectCustomWeapon");\n\n'
            + helper_block + "\n"
        )

    precache_str = "\n".join(precache_lines)
    return f"""// Generated by SPARTA 3D Model Studio PRO — WeaponList Editor (AMXX 1.10)
#include <amxmodx>

new const PLUGIN_NAME[]    = "SPARTA WeaponList: {w_custom}";
new const PLUGIN_VERSION[] = "1.0";
new const PLUGIN_AUTHOR[]  = "SPARTA";

new const WEAPONLIST_CUSTOM[] = "{w_custom}";
new const WEAPONLIST_BASE[]   = "{w_base}";

new g_msgWeaponList;

public plugin_precache()
{{
{precache_str}
}}

public plugin_init()
{{
    register_plugin(PLUGIN_NAME, PLUGIN_VERSION, PLUGIN_AUTHOR);
    g_msgWeaponList = get_user_msgid("WeaponList");
    register_clcmd(WEAPONLIST_CUSTOM, "Cmd_SelectCustomWeapon");
}}

public Cmd_SelectCustomWeapon(const id)
{{
    if (!is_user_alive(id))
        return PLUGIN_HANDLED;

    engclient_cmd(id, WEAPONLIST_BASE);
    return PLUGIN_HANDLED;
}}

{helper_block}
"""


def render_cs16_weapon_slot_preview(
    spr_rgba: Image.Image | None,
    slot_rect: tuple[int, int, int, int],
    *,
    selected_style: bool = True,
    slot_num: int = 1,
) -> Image.Image:
    """Render an authentic CS 1.6 HUD weapon-select box preview for a sprite crop rectangle."""
    w_box, h_box = 220, 74
    out = Image.new("RGBA", (w_box, h_box), (10, 14, 20, 255))
    d = ImageDraw.Draw(out)
    rim = (255, 188, 42, 235) if selected_style else (140, 110, 48, 170)
    fill = (42, 32, 12, 180) if selected_style else (18, 22, 30, 200)
    d.rectangle([2, 2, w_box - 3, h_box - 3], fill=fill, outline=rim, width=2 if selected_style else 1)
    d.text((8, 6), str(slot_num), fill=rim)

    if spr_rgba is not None:
        x, y, w, h = (int(v) for v in slot_rect)
        sw, sh = spr_rgba.size
        x0 = max(0, min(x, sw - 1))
        y0 = max(0, min(y, sh - 1))
        x1 = max(x0 + 1, min(x + max(1, w), sw))
        y1 = max(y0 + 1, min(y + max(1, h), sh))
        crop = spr_rgba.crop((x0, y0, x1, y1)).convert("RGBA")
        # Convert black background of additive HUD sprites to transparent for clean preview
        import numpy as np
        arr = np.asarray(crop, dtype=np.uint8).copy()
        mx = np.maximum(np.maximum(arr[..., 0], arr[..., 1]), arr[..., 2])
        arr[..., 3] = np.minimum(arr[..., 3], mx)
        crop = Image.fromarray(arr, mode="RGBA")
        crop.thumbnail((w_box - 26, h_box - 18), Image.Resampling.LANCZOS)
        px = (w_box - crop.width) // 2 + 6
        py = (h_box - crop.height) // 2
        out.alpha_composite(crop, (px, py))
    return out


# ===========================================================================
# 2. Visual CS 1.6 HUD / DHUD Message Designer (Colors, Coordinates, Safe Zones)
# ===========================================================================

DHUD_MAX_UTF8_BYTES = 128

HUD_COLOR_PRESETS: list[tuple[str, tuple[int, int, int]]] = [
    ("Янтарь CS 1.6",  (255, 180, 32)),
    ("Золото SPARTA",  (240, 186, 73)),
    ("Неон Циан",      (0, 225, 255)),
    ("Лайм Зелёный",   (50, 255, 100)),
    ("Алый Красный",   (255, 65, 65)),
    ("Фиолет VIP",     (195, 110, 255)),
    ("Чистый Белый",   (255, 255, 255)),
    ("Оранжевый",      (255, 128, 0)),
    ("Голубой CT",     (90, 175, 255)),
    ("Розовый Неон",   (255, 85, 195)),
]

HUD_EFFECT_LABELS: dict[int, str] = {
    0: "0 — Обычный (плавное появление / исчезновение)",
    1: "1 — Мерцание (Flicker / вспышка)",
    2: "2 — Печатная машинка (Typewriter по буквам)",
}

# Authentic normalized CS 1.6 built-in HUD exclusion zones (x0, y0, x1, y1)
CS16_HUD_SAFE_ZONES: list[dict[str, Any]] = [
    {"id": "radar",     "label": "Радар CS 1.6",           "rect": (0.00, 0.00, 0.19, 0.24)},
    {"id": "killfeed",  "label": "Killfeed (Убийства)",    "rect": (0.68, 0.01, 1.00, 0.19)},
    {"id": "chat",      "label": "Чат CS 1.6",             "rect": (0.01, 0.66, 0.48, 0.87)},
    {"id": "bottom_bar","label": "HP / Броня / Патроны",   "rect": (0.00, 0.89, 1.00, 1.00)},
    {"id": "crosshair", "label": "Прицел (Центр)",         "rect": (0.46, 0.45, 0.54, 0.55)},
]


@dataclass
class HudMessageLayer:
    name: str
    kind: str = "hud"           # "hud" | "dhud"
    text: str = "SPARTA PUBLIC 18+\nРаунд: 5 | Карта: de_dust2"
    r: int = 240
    g: int = 186
    b: int = 73
    x: float = 0.02             # 0.0..1.0 or -1.0 (centered)
    y: float = 0.27             # 0.0..1.0 or -1.0 (centered)
    effect: int = 0             # 0, 1, 2
    fxtime: float = 6.0
    holdtime: float = 5.0
    fadeintime: float = 0.1
    fadeouttime: float = 0.2
    channel: int = -1           # -1 auto or 1..4 (HUD only)
    visible: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "HudMessageLayer":
        return cls(
            name=str(d.get("name", "HUD")),
            kind="dhud" if str(d.get("kind", "hud")).lower() == "dhud" else "hud",
            text=str(d.get("text", "")),
            r=max(0, min(255, int(d.get("r", 255)))),
            g=max(0, min(255, int(d.get("g", 180)))),
            b=max(0, min(255, int(d.get("b", 32)))),
            x=float(d.get("x", -1.0)),
            y=float(d.get("y", 0.25)),
            effect=max(0, min(2, int(d.get("effect", 0)))),
            fxtime=max(0.0, float(d.get("fxtime", 6.0))),
            holdtime=max(0.1, float(d.get("holdtime", 5.0))),
            fadeintime=max(0.0, float(d.get("fadeintime", 0.1))),
            fadeouttime=max(0.0, float(d.get("fadeouttime", 0.2))),
            channel=max(-1, min(4, int(d.get("channel", -1)))),
            visible=bool(d.get("visible", True)),
        )


HUD_LAYOUT_PRESETS: dict[str, dict[str, Any]] = {
    "public_pack": {
        "name_ru": "Паблик-набор (Информер + VIP-баннер + Спектаторы)",
        "layers": [
            HudMessageLayer(
                name="Информер под радаром", kind="hud",
                text="Звание: Глобал\nОпыт: 1450 / 2000\nСкилл: [S+]",
                r=0, g=225, b=255, x=0.02, y=0.26, effect=0, holdtime=2.0, channel=1,
            ),
            HudMessageLayer(
                name="Верхний анонс (DHUD)", kind="dhud",
                text="НОЧНОЙ VIP · /vip",
                r=240, g=186, b=73, x=-1.0, y=0.04, effect=0, holdtime=6.0,
            ),
            HudMessageLayer(
                name="Список наблюдателей", kind="hud",
                text="Наблюдают (2):\n- Player_1\n- Admin_Pro",
                r=180, g=230, b=255, x=0.74, y=0.24, effect=0, holdtime=2.0, channel=2,
            ),
        ],
    },
    "damager_center": {
        "name_ru": "Дамагер + Убийство в голову (около прицела)",
        "layers": [
            HudMessageLayer(
                name="Нанесённый урон (Damager)", kind="hud",
                text="-27",
                r=0, g=200, b=255, x=-1.0, y=0.56, effect=0, holdtime=1.2, fadeintime=0.05, fadeouttime=0.1, channel=3,
            ),
            HudMessageLayer(
                name="Полученный урон", kind="hud",
                text="-42",
                r=255, g=60, b=60, x=0.42, y=0.50, effect=0, holdtime=1.2, fadeintime=0.05, fadeouttime=0.1, channel=4,
            ),
            HudMessageLayer(
                name="Хедшот (DHUD)", kind="dhud",
                text="HEADSHOT! +15 HP",
                r=255, g=85, b=60, x=-1.0, y=0.18, effect=2, fxtime=1.5, holdtime=3.0,
            ),
        ],
    },
    "dhud_event": {
        "name_ru": "Событие раунда / Разминка (Крупный DHUD)",
        "layers": [
            HudMessageLayer(
                name="Заголовок события", kind="dhud",
                text="РАЗМИНКА НА НОЖАХ · 25с",
                r=50, g=255, b=110, x=-1.0, y=0.22, effect=0, holdtime=1.5,
            ),
            HudMessageLayer(
                name="Подсказка внизу", kind="hud",
                text="Команды: /rs · /top15 · /rank · /mute",
                r=255, g=215, b=90, x=-1.0, y=0.84, effect=0, holdtime=4.0, channel=2,
            ),
        ],
    },
}


def estimate_hud_layer_rect(layer: HudMessageLayer, aspect: str = "4:3") -> tuple[float, float, float, float]:
    """Estimate normalized screen bounding rectangle (x0, y0, x1, y1) of a GoldSrc HUD/DHUD block."""
    lines = (layer.text or " ").splitlines() or [" "]
    max_chars = max(1, max(len(ln) for ln in lines))
    n_lines = len(lines)

    # DHUD uses a noticeably larger bold bitmap font in CS 1.6 than classic HUD
    scale_x = 0.78 if aspect == "16:9" else 1.0
    char_w = (0.0155 if layer.kind == "dhud" else 0.0108) * scale_x
    line_h = 0.042 if layer.kind == "dhud" else 0.028

    w = min(0.92, max(0.04, max_chars * char_w))
    h = min(0.75, max(0.03, n_lines * line_h))

    x0 = (0.5 - w * 0.5) if layer.x < 0.0 else max(0.0, min(1.0 - w, layer.x))
    y0 = (0.5 - h * 0.5) if layer.y < 0.0 else max(0.0, min(1.0 - h, layer.y))
    return (round(x0, 4), round(y0, 4), round(x0 + w, 4), round(y0 + h, 4))


def _rects_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def detect_hud_issues(layers: list[HudMessageLayer], aspect: str = "4:3") -> list[dict[str, Any]]:
    """Detect overlaps with CS 1.6 built-in UI zones, layer-to-layer collisions, channel conflicts & DHUD 128B limit."""
    issues: list[dict[str, Any]] = []
    rects: list[tuple[int, HudMessageLayer, tuple[float, float, float, float]]] = []

    for idx, lay in enumerate(layers):
        if not lay.visible:
            continue
        r = estimate_hud_layer_rect(lay, aspect=aspect)
        rects.append((idx, lay, r))

        # DHUD 128-byte UTF-8 hard limit in AMXX
        if lay.kind == "dhud":
            nb = len(lay.text.encode("utf-8"))
            if nb > DHUD_MAX_UTF8_BYTES:
                issues.append({
                    "layer_index": idx,
                    "severity": "error",
                    "message": f"«{lay.name}»: DHUD длиннее лимита 128 байт ({nb} Б) — CS 1.6 обрежет текст!",
                })

        for z in CS16_HUD_SAFE_ZONES:
            if _rects_overlap(r, z["rect"]):
                issues.append({
                    "layer_index": idx,
                    "severity": "warn",
                    "message": f"«{lay.name}» наезжает на «{z['label']}»",
                })

    # Layer vs layer overlap & identical explicit HUD channel
    for i in range(len(rects)):
        idx_a, la, ra = rects[i]
        for j in range(i + 1, len(rects)):
            idx_b, lb, rb = rects[j]
            if _rects_overlap(ra, rb):
                issues.append({
                    "layer_index": idx_a,
                    "severity": "warn",
                    "message": f"«{la.name}» перекрывает слой «{lb.name}»",
                })
            if la.kind == "hud" and lb.kind == "hud" and la.channel > 0 and la.channel == lb.channel:
                issues.append({
                    "layer_index": idx_a,
                    "severity": "warn",
                    "message": f"«{la.name}» и «{lb.name}» используют один HUD-канал #{la.channel} (перебьют друг друга)",
                })
    return issues


def _escape_pawn_str(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "^n")
    )


def generate_hud_amxx_code(
    layers: list[HudMessageLayer],
    *,
    use_sync_hud: bool = True,
    full_plugin: bool = False,
) -> str:
    """Generate clean, warning-free AMX Mod X 1.10 Pawn code for all visible HUD / DHUD layers."""
    active = [l for l in layers if l.visible]
    if not active:
        return "// Нет видимых HUD/DHUD слоёв.\n"

    hud_layers = [l for l in active if l.kind == "hud"]
    sync_decls: list[str] = []
    sync_inits: list[str] = []
    if use_sync_hud and hud_layers:
        for k, l in enumerate(hud_layers, 1):
            sync_decls.append(f"new g_hHudSync_{k}; // {l.name}")
            sync_inits.append(f"    g_hHudSync_{k} = CreateHudSyncObj();")

    body_lines: list[str] = []
    hud_idx = 0
    for l in active:
        esc = _escape_pawn_str(l.text)
        x_s = "-1.0" if l.x < 0.0 else f"{l.x:.2f}"
        y_s = "-1.0" if l.y < 0.0 else f"{l.y:.2f}"
        body_lines.append(f"    // {l.name} ({l.kind.upper()})")
        if l.kind == "dhud":
            body_lines.append(
                f"    set_dhudmessage({l.r}, {l.g}, {l.b}, {x_s}, {y_s}, {l.effect}, "
                f"{l.fxtime:.2f}, {l.holdtime:.2f}, {l.fadeintime:.2f}, {l.fadeouttime:.2f});"
            )
            body_lines.append(f'    show_dhudmessage(id, "{esc}");')
        else:
            hud_idx += 1
            body_lines.append(
                f"    set_hudmessage({l.r}, {l.g}, {l.b}, {x_s}, {y_s}, {l.effect}, "
                f"{l.fxtime:.2f}, {l.holdtime:.2f}, {l.fadeintime:.2f}, {l.fadeouttime:.2f}, {l.channel});"
            )
            if use_sync_hud:
                body_lines.append(f'    ShowSyncHudMsg(id, g_hHudSync_{hud_idx}, "{esc}");')
            else:
                body_lines.append(f'    show_hudmessage(id, "{esc}");')
        body_lines.append("")

    if not full_plugin:
        prefix = ""
        if sync_decls:
            prefix = "// Глобально:\n" + "\n".join(sync_decls) + "\n// В plugin_init():\n" + "\n".join(sync_inits) + "\n\n"
        return (
            prefix
            + "// Вызов для игрока (id) или всех (0):\n"
            + "stock ShowSpartaHud(const id)\n{\n"
            + "    if (id != 0 && !is_user_connected(id))\n        return;\n\n"
            + "\n".join(body_lines).rstrip()
            + "\n}\n"
        )

    decls_str = ("\n".join(sync_decls) + "\n\n") if sync_decls else ""
    inits_str = ("\n" + "\n".join(sync_inits)) if sync_inits else ""
    return f"""// Generated by SPARTA 3D Model Studio PRO — HUD/DHUD Designer (AMXX 1.10)
#include <amxmodx>

new const PLUGIN_NAME[]    = "SPARTA Custom HUD";
new const PLUGIN_VERSION[] = "1.0";
new const PLUGIN_AUTHOR[]  = "SPARTA";

{decls_str}public plugin_init()
{{
    register_plugin(PLUGIN_NAME, PLUGIN_VERSION, PLUGIN_AUTHOR);
    register_clcmd("say /testhud", "Cmd_TestHud");{inits_str}
}}

public Cmd_TestHud(const id)
{{
    ShowSpartaHud(id);
    return PLUGIN_HANDLED;
}}

stock ShowSpartaHud(const id)
{{
    if (id != 0 && !is_user_connected(id))
        return;

{chr(10).join(body_lines).rstrip()}
}}
"""


def generate_hud_cfg_lines(layers: list[HudMessageLayer]) -> str:
    """Export coordinates & RGB color strings ready to paste into popular CS 1.6 plugin .cfg/.ini files."""
    lines = ["// Готовые строки координат и цвета для конфигов CS 1.6 (AES / Army Ranks / Damager / InfoRank)"]
    for l in layers:
        if not l.visible:
            continue
        x_s = "-1.0" if l.x < 0.0 else f"{l.x:.2f}"
        y_s = "-1.0" if l.y < 0.0 else f"{l.y:.2f}"
        lines.append(f"; [{l.name}] ({l.kind.upper()}) -> RGB: {l.r} {l.g} {l.b} | XY: {x_s} {y_s}")
        lines.append(f'hud_color "{l.r} {l.g} {l.b}"')
        lines.append(f'hud_pos   "{x_s} {y_s}"')
        lines.append(f'aes_hud_info_color "{l.r} {l.g} {l.b}"')
        lines.append(f'aes_hud_info_pos   "{x_s} {y_s}"')
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
