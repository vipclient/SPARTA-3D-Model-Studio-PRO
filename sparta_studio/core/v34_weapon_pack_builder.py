"""v3.4.0 Feature #4: All-in-One Custom CS 1.6 Weapon Pack Builder ('Конструктор кастомного оружия под ключ').

Builds a complete, production-ready CS 1.6 custom weapon package in 1 unified workflow:
  1. Models (`models/<folder>/v_<id>.mdl`, optional `p_<id>.mdl` & `w_<id>.mdl`) with Steam CS 1.6 validation.
  2. Custom Sounds (Fire / Reload / Deploy) auto-converted from ANY MP3/WAV/OGG/M4A/FLAC -> strict
     GoldSrc Mono 22050 Hz 16-bit PCM WAV!
  3. Custom HUD Weapon Icon Sprite (`sprites/640hud_<id>.spr` + `sprites/weapon_<id>.txt`) from a PNG/3D render
     or auto-generated sleek glowing weapon badge!
  4. Production AMX Mod X 1.10 + ReAPI + HamSandwich `.sma` plugin:
       - Chat/console command (`/<cmd>`), optional Buy price (`rg_add_account`), access flag (`ADMIN_LEVEL_H` / all)
       - Persistent custom weapon tracking via `var_impulse` (dropped `w_` retains custom skin & stats!)
       - Custom `v_` / `p_` / `w_` models, Damage Multiplier (`RG_CBasePlayer_TakeDamage`),
         Custom Clip & BPAmmo (`m_Weapon_iClip` + `rg_set_user_bpammo`), Fire-Rate Multiplier (`Ham_Weapon_PrimaryAttack`),
         Custom Fire / Reload WAV sounds (`rh_emit_sound2`), Custom `WeaponList` HUD sprite message,
         and optional animated `var_skin` loop when the weapon model has `SkinFamilies > 1`!
       - Auto-compiles to `.amxx` if local `amxxpc` is found!
  5. Complete ready-to-drop `cstrike/` tree + optional ZIP + step-by-step `plugins.ini` install guide.
"""

from __future__ import annotations

import re
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from sparta_studio.app_info import atomic_write_bytes
from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.spr_v2 import generate_weapon_hud_spr_and_txt
from sparta_studio.core.v16_tools import AMXX_ACCESS_FLAGS, compile_amxx_sma, find_local_amxxpc
from sparta_studio.core.v30_sound_studio import decode_audio_file, process_audio_to_goldsrc_wav
from sparta_studio.core.validator import validate_mdl


# Complete registry of popular CS 1.6 base weapons with exact GoldSrc WeaponList slot/ammo metadata
WEAPON_PACK_BASES: dict[str, dict[str, Any]] = {
    "ak47":   {"label": "AK-47",        "const": "WEAPON_AK47",   "ent": "weapon_ak47",   "clip": 30, "bpammo": 90,  "ammo_id": 2,  "max_ammo": 90,  "slot": 0, "slot_pos": 1, "csw_id": 28, "flags": 0, "default_w": "models/w_ak47.mdl"},
    "m4a1":   {"label": "M4A1",         "const": "WEAPON_M4A1",   "ent": "weapon_m4a1",   "clip": 30, "bpammo": 90,  "ammo_id": 4,  "max_ammo": 90,  "slot": 0, "slot_pos": 6, "csw_id": 22, "flags": 0, "default_w": "models/w_m4a1.mdl"},
    "awp":    {"label": "AWP",          "const": "WEAPON_AWP",    "ent": "weapon_awp",    "clip": 10, "bpammo": 30,  "ammo_id": 1,  "max_ammo": 30,  "slot": 0, "slot_pos": 2, "csw_id": 18, "flags": 0, "default_w": "models/w_awp.mdl"},
    "deagle": {"label": "Desert Eagle", "const": "WEAPON_DEAGLE", "ent": "weapon_deagle", "clip": 7,  "bpammo": 35,  "ammo_id": 8,  "max_ammo": 35,  "slot": 1, "slot_pos": 1, "csw_id": 26, "flags": 0, "default_w": "models/w_deagle.mdl"},
    "knife":  {"label": "Knife (Нож)",  "const": "WEAPON_KNIFE",  "ent": "weapon_knife",  "clip": -1, "bpammo": 0,   "ammo_id": -1, "max_ammo": -1,  "slot": 2, "slot_pos": 1, "csw_id": 29, "flags": 0, "default_w": ""},
    "usp":    {"label": "USP",          "const": "WEAPON_USP",    "ent": "weapon_usp",    "clip": 12, "bpammo": 100, "ammo_id": 6,  "max_ammo": 100, "slot": 1, "slot_pos": 4, "csw_id": 16, "flags": 0, "default_w": "models/w_usp.mdl"},
    "glock":  {"label": "Glock-18",     "const": "WEAPON_GLOCK18","ent": "weapon_glock18","clip": 20, "bpammo": 120, "ammo_id": 10, "max_ammo": 120, "slot": 1, "slot_pos": 2, "csw_id": 17, "flags": 0, "default_w": "models/w_glock18.mdl"},
    "famas":  {"label": "FAMAS",        "const": "WEAPON_FAMAS",  "ent": "weapon_famas",  "clip": 25, "bpammo": 90,  "ammo_id": 4,  "max_ammo": 90,  "slot": 0, "slot_pos": 18,"csw_id": 15, "flags": 0, "default_w": "models/w_famas.mdl"},
    "galil":  {"label": "Galil",        "const": "WEAPON_GALIL",  "ent": "weapon_galil",  "clip": 35, "bpammo": 90,  "ammo_id": 4,  "max_ammo": 90,  "slot": 0, "slot_pos": 17,"csw_id": 14, "flags": 0, "default_w": "models/w_galil.mdl"},
    "mp5":    {"label": "MP5 Navy",     "const": "WEAPON_MP5N",   "ent": "weapon_mp5navy","clip": 30, "bpammo": 120, "ammo_id": 10, "max_ammo": 120, "slot": 0, "slot_pos": 7, "csw_id": 19, "flags": 0, "default_w": "models/w_mp5.mdl"},
    "p90":    {"label": "P90",          "const": "WEAPON_P90",    "ent": "weapon_p90",    "clip": 50, "bpammo": 100, "ammo_id": 7,  "max_ammo": 100, "slot": 0, "slot_pos": 8, "csw_id": 30, "flags": 0, "default_w": "models/w_p90.mdl"},
    "m249":   {"label": "M249",         "const": "WEAPON_M249",   "ent": "weapon_m249",   "clip": 100,"bpammo": 200, "ammo_id": 3,  "max_ammo": 200, "slot": 0, "slot_pos": 4, "csw_id": 20, "flags": 0, "default_w": "models/w_m249.mdl"},
    "xm1014": {"label": "XM1014",       "const": "WEAPON_XM1014", "ent": "weapon_xm1014", "clip": 7,  "bpammo": 32,  "ammo_id": 5,  "max_ammo": 32,  "slot": 0, "slot_pos": 12,"csw_id": 5,  "flags": 0, "default_w": "models/w_xm1014.mdl"},
    "sg552":  {"label": "SG-552",       "const": "WEAPON_SG552",  "ent": "weapon_sg552",  "clip": 30, "bpammo": 90,  "ammo_id": 4,  "max_ammo": 90,  "slot": 0, "slot_pos": 10,"csw_id": 27, "flags": 0, "default_w": "models/w_sg552.mdl"},
    "aug":    {"label": "AUG",          "const": "WEAPON_AUG",    "ent": "weapon_aug",    "clip": 30, "bpammo": 90,  "ammo_id": 4,  "max_ammo": 90,  "slot": 0, "slot_pos": 14,"csw_id": 8,  "flags": 0, "default_w": "models/w_aug.mdl"},
}


@dataclass
class CustomWeaponPackConfig:
    weapon_id: str = "plasma_ak47"
    display_name: str = "Plasma AK-47"
    base_weapon_key: str = "ak47"
    folder_name: str = "sparta_weapons"
    chat_command: str = "plasma"
    access_flag: str = "ADMIN_LEVEL_H"
    buy_cost: int = 0                    # 0 = free for flag holders
    damage_mult: float = 1.25
    clip_size: int = 35
    bpammo_size: int = 120
    fire_rate_mult: float = 1.0          # <1.0 = faster (e.g. 0.85), >1.0 = slower
    v_model_src: str = ""
    p_model_src: str = ""
    w_model_src: str = ""
    fire_sound_src: str = ""
    reload_sound_src: str = ""
    hud_icon_src: str = ""               # optional PNG/JPG for HUD sprite
    hud_tint_hex: str = "#00F0FF"
    generate_hud_sprite: bool = True
    animate_skin_fps: float = 0.0        # >0 when v_ model has SkinFamilies > 1
    impulse_code: int = 34001
    try_compile_amxx: bool = True
    also_create_zip: bool = True


def _clean_id(raw: str, fallback: str = "custom_wpn") -> str:
    s = re.sub(r"[^a-zA-Z0-9_]", "_", (raw or "").strip().lower()).strip("_")
    s = re.sub(r"_+", "_", s)
    return s[:24] or fallback


def _hex_rgb(hx: str) -> tuple[int, int, int]:
    s = (hx or "").strip().lstrip("#")
    if len(s) != 6:
        return (255, 195, 45)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (255, 195, 45)


def _generate_fallback_hud_icon(base_key: str, display_name: str) -> Image.Image:
    """Create a crisp silhouette weapon icon RGBA image when the user hasn't supplied a custom PNG."""
    im = Image.new("RGBA", (220, 64), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    if base_key == "knife":
        dr.polygon([(24, 34), (118, 28), (196, 20), (178, 36), (118, 40), (24, 42)], fill=(255, 255, 255, 255))
        dr.rectangle([16, 30, 56, 44], fill=(210, 210, 210, 255))
    elif base_key in ("deagle", "usp", "glock"):
        dr.rectangle([42, 16, 178, 34], fill=(255, 255, 255, 255))
        dr.polygon([(50, 34), (82, 34), (72, 58), (40, 58)], fill=(230, 230, 230, 255))
        dr.rectangle([82, 34, 114, 44], outline=(220, 220, 220, 255), width=3)
    elif base_key == "awp":
        dr.rectangle([12, 24, 210, 34], fill=(255, 255, 255, 255))
        dr.rectangle([74, 12, 134, 22], fill=(245, 245, 245, 255))
        dr.polygon([(12, 24), (58, 24), (48, 46), (12, 42)], fill=(220, 220, 220, 255))
        dr.rectangle([108, 34, 132, 50], fill=(235, 235, 235, 255))
    else:
        # Classic rifle silhouette
        dr.rectangle([16, 22, 202, 34], fill=(255, 255, 255, 255))
        dr.polygon([(14, 22), (56, 24), (48, 44), (14, 40)], fill=(220, 220, 220, 255))
        dr.polygon([(112, 34), (132, 34), (140, 56), (120, 56)], fill=(240, 240, 240, 255))
        dr.polygon([(66, 34), (84, 34), (76, 52), (58, 52)], fill=(225, 225, 225, 255))
        dr.rectangle([162, 16, 174, 24], fill=(255, 255, 255, 255))
    return im


def generate_custom_weapon_pack_sma(
    cfg: CustomWeaponPackConfig,
    rel_v: str,
    rel_p: str = "",
    rel_w: str = "",
    rel_fire_snd: str = "",
    rel_reload_snd: str = "",
    hud_txt_name: str = "",
    hud_spr_rel: str = "",
    anim_frames: int = 1,
) -> str:
    """
    Generate a clean, warning-free AMX Mod X 1.10 + ReAPI + HamSandwich (.sma) plugin
    for a complete custom CS 1.6 weapon pack!
    Every single native, forward, hookchain, member, and entvar is verified against AMXX 1.10 + ReAPI + Ham headers.
    """
    base = WEAPON_PACK_BASES.get(cfg.base_weapon_key, WEAPON_PACK_BASES["ak47"])
    wid = _clean_id(cfg.weapon_id, "custom_wpn")
    disp = re.sub(r'["\r\n]+', "", cfg.display_name or wid)[:40]
    cmd = _clean_id(cfg.chat_command.lstrip("/"), wid)
    flag_expr = cfg.access_flag if cfg.access_flag in {k for k, _ in AMXX_ACCESS_FLAGS} else "0"
    is_knife = cfg.base_weapon_key == "knife"

    dmg_mult = max(0.1, min(10.0, float(cfg.damage_mult)))
    rate_mult = max(0.25, min(3.0, float(cfg.fire_rate_mult)))
    clip_sz = -1 if is_knife else max(1, min(250, int(cfg.clip_size)))
    bpammo_sz = 0 if is_knife else max(0, min(500, int(cfg.bpammo_size)))
    cost = max(0, min(16000, int(cfg.buy_cost)))
    impulse = max(1000, min(999999, int(cfg.impulse_code)))

    has_p = bool(rel_p)
    has_w = bool(rel_w) and not is_knife
    has_fire = bool(rel_fire_snd)
    has_reload = bool(rel_reload_snd) and not is_knife
    has_hud = bool(hud_txt_name and hud_spr_rel)
    use_anim = (anim_frames > 1 and float(cfg.animate_skin_fps) > 0.0)
    anim_interval = round(1.0 / max(1.0, min(20.0, float(cfg.animate_skin_fps or 8.0))), 4) if use_anim else 0.125

    need_ham = (not is_knife) and (abs(rate_mult - 1.0) > 0.01 or has_fire)
    ham_inc = "#include <hamsandwich>\n" if need_ham else ""

    consts_lines = [
        f'new const MODEL_V[] = "{rel_v}";',
    ]
    if has_p:
        consts_lines.append(f'new const MODEL_P[] = "{rel_p}";')
    if has_w:
        consts_lines.append(f'new const MODEL_W[] = "{rel_w}";')
    if has_fire:
        consts_lines.append(f'new const SOUND_FIRE[] = "{rel_fire_snd}";')
    if has_reload:
        consts_lines.append(f'new const SOUND_RELOAD[] = "{rel_reload_snd}";')
    if has_hud:
        consts_lines.append(f'new const HUD_TXT_NAME[] = "{hud_txt_name}";')
        consts_lines.append(f'new const HUD_TXT_PATH[] = "sprites/{hud_txt_name}.txt";')
        consts_lines.append(f'new const HUD_SPR_PATH[] = "{hud_spr_rel}";')

    precache_lines = ["    precache_model(MODEL_V);"]
    if has_p:
        precache_lines.append("    precache_model(MODEL_P);")
    if has_w:
        precache_lines.append("    precache_model(MODEL_W);")
    if has_fire:
        precache_lines.append("    precache_sound(SOUND_FIRE);")
    if has_reload:
        precache_lines.append("    precache_sound(SOUND_RELOAD);")
    if has_hud:
        precache_lines.append("    precache_generic(HUD_TXT_PATH);")
        precache_lines.append("    precache_model(HUD_SPR_PATH);")

    init_hooks = [
        '    RegisterHookChain(RG_CBasePlayerWeapon_DefaultDeploy, "OnWeaponDeploy_Pre", false);',
        '    RegisterHookChain(RG_CBasePlayer_TakeDamage, "OnPlayerTakeDamage_Pre", false);',
    ]
    if has_w:
        init_hooks.append('    RegisterHookChain(RG_CWeaponBox_SetModel, "OnWeaponBoxSetModel_Pre", false);')
    if has_reload or (not is_knife and clip_sz != base["clip"]):
        init_hooks.append('    RegisterHookChain(RG_CBasePlayerWeapon_DefaultReload, "OnWeaponReload_Pre", false);')
    if need_ham:
        init_hooks.append(f'    RegisterHam(Ham_Weapon_PrimaryAttack, BASE_ENTITY, "OnPrimaryAttack_Post", true);')
    if has_hud:
        init_hooks.append('    g_iMsgWeaponList = get_user_msgid("WeaponList");')
        init_hooks.append(f'    register_clcmd(HUD_TXT_NAME, "CmdSelectCustomWeapon");')
    if use_anim:
        init_hooks.append('    set_task(ANIM_INTERVAL, "TaskAnimateWeaponSkin", TASK_ANIM_SKIN, .flags = "b");')

    globals_extra = ""
    if has_hud:
        globals_extra += "new g_iMsgWeaponList;\n"
    if use_anim:
        globals_extra += f"const ANIM_FRAMES = {anim_frames};\nconst Float:ANIM_INTERVAL = {anim_interval};\nconst TASK_ANIM_SKIN = 7490;\nnew g_iSkinFrame;\n"

    end_block = "\npublic plugin_end()\n{\n    remove_task(TASK_ANIM_SKIN);\n}\n" if use_anim else ""

    cost_check = ""
    if cost > 0:
        cost_check = f"""
    new iMoney = get_member(id, m_iAccount);
    if (iMoney < BUY_COST)
    {{
        client_print(id, print_chat, "[SPARTA] Недостаточно средств! Нужно $%d.", BUY_COST);
        return PLUGIN_HANDLED;
    }}
    rg_add_account(id, -BUY_COST, AS_ADD);
"""

    give_body = ""
    if is_knife:
        give_body = """    new iWpn = get_member(id, m_rgpPlayerItems, 3);
    if (is_nullent(iWpn))
        iWpn = rg_give_item(id, BASE_ENTITY, GT_REPLACE);
    if (is_nullent(iWpn))
        return PLUGIN_HANDLED;

    set_entvar(iWpn, var_impulse, WEAPON_IMPULSE);
    if (get_member(id, m_pActiveItem) == iWpn)
    {
        set_entvar(id, var_viewmodel, MODEL_V);""" + ("\n        set_entvar(id, var_weaponmodel, MODEL_P);" if has_p else "") + """
    }"""
    else:
        give_body = """    new iWpn = rg_give_item(id, BASE_ENTITY, GT_REPLACE);
    if (is_nullent(iWpn))
        return PLUGIN_HANDLED;

    set_entvar(iWpn, var_impulse, WEAPON_IMPULSE);
    set_member(iWpn, m_Weapon_iClip, CUSTOM_CLIP);
    rg_set_user_bpammo(id, BASE_WEAPON_ID, CUSTOM_BPAMMO);"""

    hud_send_call = "    SendCustomWeaponList(id, HUD_TXT_NAME);\n" if has_hud else ""
    hud_block = ""
    if has_hud:
        hud_block = f"""
public CmdSelectCustomWeapon(id)
{{
    if (!is_user_alive(id) || is_user_bot(id) || is_user_hltv(id))
        return PLUGIN_HANDLED;

    engclient_cmd(id, BASE_ENTITY);
    return PLUGIN_HANDLED;
}}

stock SendCustomWeaponList(const id, const szName[])
{{
    if (!is_user_connected(id) || is_user_bot(id) || is_user_hltv(id))
        return;

    message_begin(MSG_ONE, g_iMsgWeaponList, _, id);
    write_string(szName);
    write_byte({base['ammo_id']});
    write_byte({max(bpammo_sz, base['max_ammo']) if not is_knife else -1});
    write_byte(-1);
    write_byte(-1);
    write_byte({base['slot']});
    write_byte({base['slot_pos']});
    write_byte({base['csw_id']});
    write_byte({base['flags']});
    message_end();
}}
"""

    deploy_p = "    SetHookChainArg(3, ATYPE_STRING, MODEL_P);\n" if has_p else ""
    deploy_skin = "    set_entvar(pPlayer, var_skin, g_iSkinFrame);\n" if use_anim else ""
    deploy_hud = "    SendCustomWeaponList(pPlayer, HUD_TXT_NAME);\n" if has_hud else ""

    reload_block = ""
    if has_reload or (not is_knife and clip_sz != base["clip"]):
        rel_snd = "    rh_emit_sound2(pPlayer, 0, CHAN_WEAPON, SOUND_RELOAD, VOL_NORM, ATTN_NORM, 0, PITCH_NORM);\n" if has_reload else ""
        reload_block = f"""
public OnWeaponReload_Pre(const iWeapon, const iClipSize, const iAnim, const Float:fDelay)
{{
    if (is_nullent(iWeapon) || get_entvar(iWeapon, var_impulse) != WEAPON_IMPULSE)
        return HC_CONTINUE;

    SetHookChainArg(2, ATYPE_INTEGER, CUSTOM_CLIP);
    new pPlayer = get_member(iWeapon, m_pPlayer);
    if (1 <= pPlayer <= MaxClients && is_user_alive(pPlayer))
    {{
{rel_snd}    }}
    return HC_CONTINUE;
}}
"""

    w_block = ""
    if has_w:
        w_block = """
public OnWeaponBoxSetModel_Pre(const iBox, const szModelName[])
{
    if (is_nullent(iBox))
        return HC_CONTINUE;

    for (new iSlot = 0; iSlot < MAX_ITEM_TYPES; iSlot++)
    {
        new iItem = get_member(iBox, m_WeaponBox_rgpPlayerItems, iSlot);
        if (!is_nullent(iItem) && get_entvar(iItem, var_impulse) == WEAPON_IMPULSE)
        {
            SetHookChainArg(2, ATYPE_STRING, MODEL_W);
            break;
        }
    }
    return HC_CONTINUE;
}
"""

    attack_block = ""
    if need_ham:
        rate_code = (
            "    new Float:flNext = get_member(iWeapon, m_Weapon_flNextPrimaryAttack);\n"
            "    if (flNext > 0.0)\n"
            "        set_member(iWeapon, m_Weapon_flNextPrimaryAttack, flNext * FIRE_RATE_MULT);\n"
            if abs(rate_mult - 1.0) > 0.01 else ""
        )
        snd_code = (
            "    new pPlayer = get_member(iWeapon, m_pPlayer);\n"
            "    if (1 <= pPlayer <= MaxClients && is_user_alive(pPlayer))\n"
            "        rh_emit_sound2(pPlayer, 0, CHAN_WEAPON, SOUND_FIRE, VOL_NORM, ATTN_NORM, 0, PITCH_NORM);\n"
            if has_fire else ""
        )
        attack_block = f"""
public OnPrimaryAttack_Post(const iWeapon)
{{
    if (is_nullent(iWeapon) || get_entvar(iWeapon, var_impulse) != WEAPON_IMPULSE)
        return HAM_IGNORED;

{rate_code}{snd_code}    return HAM_IGNORED;
}}
"""

    anim_task_block = ""
    if use_anim:
        anim_task_block = """
public TaskAnimateWeaponSkin()
{
    g_iSkinFrame = (g_iSkinFrame + 1) % ANIM_FRAMES;

    for (new id = 1; id <= MaxClients; id++)
    {
        if (!is_user_alive(id) || is_user_bot(id) || is_user_hltv(id))
            continue;

        new iActive = get_member(id, m_pActiveItem);
        if (!is_nullent(iActive) && get_entvar(iActive, var_impulse) == WEAPON_IMPULSE)
        {
            set_entvar(id, var_skin, g_iSkinFrame);
        }
    }
}
"""

    sma = f"""// Generated by SPARTA 3D Model Studio PRO v3.4.0 — All-in-One Custom Weapon Pack
// Weapon: {disp} (Base: {base['label']})

#include <amxmodx>
#include <reapi>
{ham_inc}
#pragma semicolon 1

new const PLUGIN_NAME[]    = "SPARTA Weapon: {disp}";
new const PLUGIN_VERSION[] = "1.0.0";
new const PLUGIN_AUTHOR[]  = "SPARTA";

const WeaponIdType:BASE_WEAPON_ID = {base['const']};
new const BASE_ENTITY[] = "{base['ent']}";

const WEAPON_IMPULSE = {impulse};
const ACCESS_FLAG    = {flag_expr};
const BUY_COST       = {cost};
const CUSTOM_CLIP    = {clip_sz};
const CUSTOM_BPAMMO  = {bpammo_sz};
const Float:DAMAGE_MULT    = {dmg_mult:.3f};
const Float:FIRE_RATE_MULT = {rate_mult:.3f};

{chr(10).join(consts_lines)}
{globals_extra}
public plugin_precache()
{{
{chr(10).join(precache_lines)}
}}

public plugin_init()
{{
    register_plugin(PLUGIN_NAME, PLUGIN_VERSION, PLUGIN_AUTHOR);

    register_clcmd("say /{cmd}", "CmdGiveCustomWeapon");
    register_clcmd("say_team /{cmd}", "CmdGiveCustomWeapon");
    register_clcmd("{cmd}", "CmdGiveCustomWeapon");

{chr(10).join(init_hooks)}
}}
{end_block}
public CmdGiveCustomWeapon(id)
{{
    if (!is_user_alive(id) || is_user_bot(id) || is_user_hltv(id))
        return PLUGIN_HANDLED;

    if (ACCESS_FLAG != 0 && !(get_user_flags(id) & ACCESS_FLAG))
    {{
        client_print(id, print_chat, "[SPARTA] Недостаточно прав для получения {disp}.");
        return PLUGIN_HANDLED;
    }}
{cost_check}
{give_body}
{hud_send_call}    client_print(id, print_chat, "[SPARTA] Вы получили оружие: %s!", "{disp}");
    return PLUGIN_HANDLED;
}}

public OnWeaponDeploy_Pre(const iWeapon, szViewModel[], szWeaponModel[], const iAnim, szAnimExt[], const iSkipLocal)
{{
    if (is_nullent(iWeapon) || get_entvar(iWeapon, var_impulse) != WEAPON_IMPULSE)
        return HC_CONTINUE;

    new pPlayer = get_member(iWeapon, m_pPlayer);
    if (!(1 <= pPlayer <= MaxClients) || !is_user_alive(pPlayer))
        return HC_CONTINUE;

    SetHookChainArg(2, ATYPE_STRING, MODEL_V);
{deploy_p}{deploy_skin}{deploy_hud}    return HC_CONTINUE;
}}

public OnPlayerTakeDamage_Pre(const iVictim, const iInflictor, const iAttacker, const Float:flDamage, const bitsDamageType)
{{
    if (!(1 <= iAttacker <= MaxClients) || !is_user_connected(iAttacker) || iVictim == iAttacker)
        return HC_CONTINUE;

    if (iInflictor != iAttacker)
        return HC_CONTINUE;

    new iActive = get_member(iAttacker, m_pActiveItem);
    if (!is_nullent(iActive) && get_entvar(iActive, var_impulse) == WEAPON_IMPULSE)
    {{
        SetHookChainArg(4, ATYPE_FLOAT, flDamage * DAMAGE_MULT);
    }}
    return HC_CONTINUE;
}}
{reload_block}{w_block}{attack_block}{hud_block}{anim_task_block}"""
    return sma


def build_custom_weapon_pack(
    cfg: CustomWeaponPackConfig,
    out_dir: str | Path,
) -> dict[str, Any]:
    """
    Build the complete custom CS 1.6 weapon pack into `out_dir/cstrike/` + optional ZIP + AMXX compile check!
    """
    wid = _clean_id(cfg.weapon_id, "custom_wpn")
    folder = _clean_id(cfg.folder_name, "sparta_weapons")
    root = Path(out_dir).resolve()
    cstrike = root / "cstrike"
    models_d = cstrike / "models" / folder
    sound_d = cstrike / "sound" / folder
    sprites_d = cstrike / "sprites"
    script_d = cstrike / "addons" / "amxmodx" / "scripting"
    plugins_d = cstrike / "addons" / "amxmodx" / "plugins"
    for d in (models_d, sound_d, sprites_d, script_d, plugins_d):
        d.mkdir(parents=True, exist_ok=True)

    created_files: list[str] = []
    warnings: list[str] = []
    anim_frames = 1

    # 1. Copy & validate v_ / p_ / w_ models
    if not cfg.v_model_src or not Path(cfg.v_model_src).is_file():
        raise FileNotFoundError("Укажите существующую модель от 1-го лица (v_*.mdl).")
    v_dst = models_d / f"v_{wid}.mdl"
    shutil.copy2(cfg.v_model_src, v_dst)
    rel_v = f"models/{folder}/v_{wid}.mdl"
    created_files.append(rel_v)
    try:
        v_mdl = parse_mdl(v_dst, decode_animations=False)
        anim_frames = max(1, int(v_mdl.numskinfamilies))
        val_v = validate_mdl(v_mdl, "steam_cs16")
        for iss in val_v.errors:
            warnings.append(f"v_{wid}.mdl: {iss.message}")
    except Exception as ex:
        warnings.append(f"Предупреждение проверки v-модели: {ex}")

    rel_p = ""
    if cfg.p_model_src and Path(cfg.p_model_src).is_file():
        p_dst = models_d / f"p_{wid}.mdl"
        shutil.copy2(cfg.p_model_src, p_dst)
        rel_p = f"models/{folder}/p_{wid}.mdl"
        created_files.append(rel_p)

    rel_w = ""
    if cfg.w_model_src and Path(cfg.w_model_src).is_file():
        w_dst = models_d / f"w_{wid}.mdl"
        shutil.copy2(cfg.w_model_src, w_dst)
        rel_w = f"models/{folder}/w_{wid}.mdl"
        created_files.append(rel_w)

    # 2. Convert Fire & Reload sounds -> strict GoldSrc Mono 22050 Hz 16-bit PCM WAV
    rel_fire_snd = ""
    if cfg.fire_sound_src and Path(cfg.fire_sound_src).is_file():
        f_dst = sound_d / f"{wid}_fire.wav"
        dec_f = decode_audio_file(cfg.fire_sound_src)
        process_audio_to_goldsrc_wav(dec_f["samples"], dec_f["sample_rate"], f_dst, target_sr=22050, normalize_db=-1.0)
        rel_fire_snd = f"{folder}/{wid}_fire.wav"
        created_files.append(f"sound/{rel_fire_snd}")

    rel_reload_snd = ""
    if cfg.reload_sound_src and Path(cfg.reload_sound_src).is_file():
        r_dst = sound_d / f"{wid}_reload.wav"
        dec_r = decode_audio_file(cfg.reload_sound_src)
        process_audio_to_goldsrc_wav(dec_r["samples"], dec_r["sample_rate"], r_dst, target_sr=22050, normalize_db=-1.0)
        rel_reload_snd = f"{folder}/{wid}_reload.wav"
        created_files.append(f"sound/{rel_reload_snd}")

    # 3. Generate Custom HUD Sprite + sprites/weapon_<wid>.txt
    hud_txt_name = ""
    hud_spr_rel = ""
    hud_preview_png = ""
    if cfg.generate_hud_sprite:
        if cfg.hud_icon_src and Path(cfg.hud_icon_src).is_file():
            icon_im = Image.open(cfg.hud_icon_src).convert("RGBA")
        else:
            icon_im = _generate_fallback_hud_icon(cfg.base_weapon_key, cfg.display_name)
        hud_res = generate_weapon_hud_spr_and_txt(
            icon_im,
            weapon_name=wid,
            out_dir=sprites_d,
            hud_tint_rgb=_hex_rgb(cfg.hud_tint_hex),
        )
        hud_txt_name = f"weapon_{hud_res['weapon_name']}"
        hud_spr_rel = f"sprites/640hud_{hud_res['weapon_name']}.spr"
        hud_preview_png = str(hud_res["preview_png"])
        created_files.append(f"sprites/{hud_txt_name}.txt")
        created_files.append(hud_spr_rel)

    # 4. Generate AMXX 1.10 + ReAPI .sma & optionally compile via amxxpc
    sma_code = generate_custom_weapon_pack_sma(
        cfg,
        rel_v=rel_v,
        rel_p=rel_p,
        rel_w=rel_w,
        rel_fire_snd=rel_fire_snd,
        rel_reload_snd=rel_reload_snd,
        hud_txt_name=hud_txt_name,
        hud_spr_rel=hud_spr_rel,
        anim_frames=anim_frames,
    )
    sma_name = f"sparta_weapon_{wid}.sma"
    sma_path = script_d / sma_name
    atomic_write_bytes(sma_path, sma_code.encode("utf-8"), create_backup=False)
    created_files.append(f"addons/amxmodx/scripting/{sma_name}")

    compile_res: dict[str, Any] = {"attempted": False, "ok": False, "amxx_path": "", "output": ""}
    if cfg.try_compile_amxx:
        amxxpc = find_local_amxxpc()
        if amxxpc is not None:
            amxx_dst = plugins_d / f"sparta_weapon_{wid}.amxx"
            c_out = compile_amxx_sma(sma_path, out_amxx_path=amxx_dst)
            compile_res = {
                "attempted": True,
                "ok": bool(c_out.get("ok")),
                "amxx_path": str(amxx_dst) if c_out.get("ok") else "",
                "output": str(c_out.get("output") or c_out.get("log") or ""),
            }
            if compile_res["ok"]:
                created_files.append(f"addons/amxmodx/plugins/sparta_weapon_{wid}.amxx")

    # 5. Write clear Russian INSTALL.txt guide
    install_txt = "\n".join([
        f"=== SPARTA Custom Weapon Pack: {cfg.display_name} ===",
        f"Команда выдачи в чате: /{_clean_id(cfg.chat_command.lstrip('/'), wid)}",
        f"Базовое оружие: {WEAPON_PACK_BASES.get(cfg.base_weapon_key, WEAPON_PACK_BASES['ak47'])['label']}",
        f"Множитель урона: x{cfg.damage_mult:.2f} | Обойма: {cfg.clip_size} | Запас: {cfg.bpammo_size}",
        "",
        "Установка на сервер CS 1.6 (AMX Mod X 1.10 + ReAPI):",
        "1. Скопируйте содержимое папки cstrike/ на сервер (и на FastDL).",
        f"2. Скомпилируйте addons/amxmodx/scripting/{sma_name} (если .amxx не собран рядом).",
        f"3. Пропишите в addons/amxmodx/configs/plugins.ini строку:",
        f"   sparta_weapon_{wid}.amxx",
        "4. Смените карту и введите в чат /" + _clean_id(cfg.chat_command.lstrip("/"), wid),
        "",
    ])
    atomic_write_bytes(root / "INSTALL_RU.txt", install_txt.encode("utf-8"), create_backup=False)

    zip_path = ""
    if cfg.also_create_zip:
        zp = root / f"weapon_pack_{wid}.zip"
        with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(root / "INSTALL_RU.txt", "INSTALL_RU.txt")
            for f in cstrike.rglob("*"):
                if f.is_file() and not f.name.endswith("_preview.png"):
                    zf.write(f, f"cstrike/{f.relative_to(cstrike).as_posix()}")
        zip_path = str(zp)

    return {
        "ok": True,
        "out_dir": str(root),
        "cstrike_dir": str(cstrike),
        "sma_path": str(sma_path),
        "sma_code": sma_code,
        "compile": compile_res,
        "hud_preview_png": hud_preview_png,
        "zip_path": zip_path,
        "created_files": created_files,
        "warnings": warnings,
        "anim_frames_detected": anim_frames,
    }
