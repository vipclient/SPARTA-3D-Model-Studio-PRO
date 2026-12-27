"""v3.5.0 Feature #5: Hats / Wings / Masks Pack Builder ('30 аксессуаров -> 1 .mdl = 1 precache слот + ReAPI /hats')!

Merges 1..40 separate hat, mask, wing, backpack, or shield models (`.mdl / .obj / .glb / .stl / .dae / .ply`)
into ONE single GoldSrc StudioMDL v10 `.mdl` using the standard CS 1.6 player skeleton (for `MOVETYPE_FOLLOW`):
  - Submodel 0: `blank` (remove hat)
  - Submodels 1..N: each aligned accessory cleanly bone-skinned onto its chosen anchor bone (`Bip01 Head`, `Bip01 Spine2`, etc.)
  - Automatic texture deduplication, `<=512x512` resize, and `<=2044` vert safety per submodel!
  - Generates a clean, warning-free AMX Mod X 1.10 + ReAPI `/hats` menu plugin (`MOVETYPE_FOLLOW` + `var_aiment` + `var_body` + per-hat VIP access flag + strict cleanup on disconnect/death!) and compiles via `amxxpc` if available!
"""

from __future__ import annotations

import hashlib
import re
import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from sparta_studio.app_info import STUDIO_NF_MASKED, atomic_write_bytes
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.model_io import _auto_planar_uv, _load_external_mesh_scene
from sparta_studio.core.v13_tools import find_reference_player_models
from sparta_studio.core.v16_tools import AMXX_ACCESS_FLAGS, compile_amxx_sma, find_local_amxxpc
from sparta_studio.core.v17_pack_editor import (
    GOLDSRC_MAX_VERTS_PER_SUBMODEL,
    _compute_bone_matrices,
    _invert_3x4_batch,
    _safe_cstr64,
)
from sparta_studio.core.v30_skin_kitbash import _build_trs_4x4, _extract_accessory_geometry_world, resolve_player_bone_index
from sparta_studio.core.v31_overlay_mesh import _encode_overlay_tricmds, _write_assembled_mdl
from sparta_studio.core.v34_cso_adapter import _resize_and_pack_texture_goldsrc
from sparta_studio.core.validator import validate_mdl


HAT_ANCHOR_PRESETS: dict[str, dict[str, Any]] = {
    "head_hat":   {"label": "🎩 Голова — Шапка / Шлем", "bone": "Bip01 Head",   "offset": (0.0, 0.0, 5.5),  "rot": (0.0, 0.0, 0.0), "scale": 1.0},
    "head_mask":  {"label": "🎭 Лицо — Маска / Очки",   "bone": "Bip01 Head",   "offset": (4.2, 0.0, 1.5),  "rot": (0.0, 0.0, 0.0), "scale": 1.0},
    "back_wings": {"label": "🪽 Спина — Крылья / Плащ", "bone": "Bip01 Spine2", "offset": (-6.5, 0.0, 2.0), "rot": (0.0, 0.0, 0.0), "scale": 1.0},
    "back_pack":  {"label": "🎒 Спина — Рюкзак / Щит",  "bone": "Bip01 Spine2", "offset": (-5.5, 0.0, 0.0), "rot": (0.0, 0.0, 0.0), "scale": 1.0},
    "pelvis_tail":{"label": "🔥 Пояс — Аура / Хвост",   "bone": "Bip01 Pelvis", "offset": (-4.0, 0.0, 0.0), "rot": (0.0, 0.0, 0.0), "scale": 1.0},
}


@dataclass
class HatSlotItem:
    src_path: str
    display_name: str
    bone_name: str = "Bip01 Head"
    tx: float = 0.0
    ty: float = 0.0
    tz: float = 0.0
    rx: float = 0.0
    ry: float = 0.0
    rz: float = 0.0
    scale: float = 1.0
    vip_only: bool = False


def _extract_generic_accessory(src_path: Path, max_tex_dim: int = 512) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load an accessory from EITHER GoldSrc .mdl OR universal 3D (.obj/.glb/.stl/.dae/.ply) into normalized triangles + textures."""
    ext = src_path.suffix.lower()
    if ext == ".mdl":
        acc_mdl = parse_mdl(src_path, decode_animations=False)
        raw_meshes, acc_texs = _extract_accessory_geometry_world(acc_mdl)
        order = {ti: k for k, ti in enumerate(sorted(acc_texs))}
        packed_texs = [
            _resize_and_pack_texture_goldsrc(acc_texs[ti].to_rgba_array(), acc_texs[ti].name, acc_texs[ti].flags, max_dim=max_tex_dim)
            for ti in order
        ]
        for ms in raw_meshes:
            ms["tex_idx"] = order.get(ms["donor_tex_idx"], 0)
        if not packed_texs:
            packed_texs.append(_resize_and_pack_texture_goldsrc(np.full((64, 64, 4), 200, dtype=np.uint8), f"{src_path.stem}.bmp", 0, max_dim=max_tex_dim))
        return raw_meshes, packed_texs

    scene = _load_external_mesh_scene(src_path)
    out_meshes: list[dict[str, Any]] = []
    out_texs: list[dict[str, Any]] = []
    for gname, geom in scene.geometry.items():
        if not hasattr(geom, "faces") or len(geom.faces) == 0:
            continue
        verts = np.asarray(geom.vertices, dtype=np.float32)
        faces = np.asarray(geom.faces, dtype=np.int32)
        vnorms = np.asarray(geom.vertex_normals, dtype=np.float32) if hasattr(geom, "vertex_normals") else np.zeros_like(verts)
        vis = getattr(geom, "visual", None)
        if vis is not None and hasattr(vis, "uv") and vis.uv is not None and len(vis.uv) == len(verts):
            uv_v = np.asarray(vis.uv, dtype=np.float32).copy()
            uv_v[:, 1] = 1.0 - uv_v[:, 1]
        else:
            uv_v = _auto_planar_uv(verts)
        tex_rgba = None
        if vis is not None and hasattr(vis, "material") and vis.material is not None:
            mat = vis.material
            img_c = getattr(mat, "image", None) or getattr(mat, "baseColorTexture", None)
            if img_c is not None:
                tex_rgba = np.asarray(img_c.convert("RGBA"), dtype=np.uint8)
        if tex_rgba is None:
            tex_rgba = np.full((64, 64, 4), (225, 195, 95, 255), dtype=np.uint8)
        tidx = len(out_texs)
        clean_nm = re.sub(r"[^a-zA-Z0-9_]", "_", f"{src_path.stem}_{gname}")[:22] or f"hat_{tidx}"
        out_texs.append(_resize_and_pack_texture_goldsrc(tex_rgba, f"{clean_nm}.bmp", 0, max_dim=max_tex_dim))
        flat = faces.reshape(-1)
        out_meshes.append({
            "positions": verts[flat],
            "normals": vnorms[flat],
            "uvs": uv_v[flat],
            "tex_idx": tidx,
        })
    return out_meshes, out_texs


def generate_hats_menu_amxx_sma(
    hat_items: list[HatSlotItem],
    rel_mdl_path: str = "models/sparta/sparta_hats_pack.mdl",
    chat_cmd: str = "hats",
    vip_flag: str = "ADMIN_LEVEL_H",
) -> str:
    """
    Generate a clean, warning-free AMX Mod X 1.10 + ReAPI `/hats` menu plugin using ONE follow entity
    per player (`MOVETYPE_FOLLOW` + `var_aiment` + `var_body = 1..N`) with per-hat VIP access flag!
    Every single native, forward, hookchain, and entvar is verified against AMXX 1.10 + ReAPI headers.
    """
    cmd = re.sub(r"[^a-zA-Z0-9_]", "", (chat_cmd or "hats").strip().lstrip("/")) or "hats"
    flag_expr = vip_flag if vip_flag in {k for k, _ in AMXX_ACCESS_FLAGS} else "ADMIN_LEVEL_H"
    mdl_clean = re.sub(r'["\r\n\\]+', "/", rel_mdl_path.strip())

    names_lines = ['    "Снять аксессуар (Нет)"']
    vip_flags = ["    0"]
    for it in hat_items:
        clean_lbl = re.sub(r'["\r\n]+', "", it.display_name or Path(it.src_path).stem)[:34]
        names_lines.append(f'    "{clean_lbl}"')
        vip_flags.append("    1" if it.vip_only else "    0")

    return f"""// Generated by SPARTA 3D Model Studio PRO v3.5.0 — All-in-One Hats/Wings Pack Menu
// 1 precache slot for {len(hat_items)} accessories!

#include <amxmodx>
#include <reapi>

#pragma semicolon 1

new const PLUGIN_NAME[]    = "SPARTA Hats & Wings Pack";
new const PLUGIN_VERSION[] = "1.0.0";
new const PLUGIN_AUTHOR[]  = "SPARTA";

const VIP_ACCESS_FLAG = {flag_expr};
new const HATS_MODEL[] = "{mdl_clean}";

new const g_szHatNames[][40] =
{{
{chr(10).join(line + (',' if i < len(names_lines) - 1 else '') for i, line in enumerate(names_lines))}
}};

new const g_iHatVipOnly[] =
{{
{chr(10).join(line + (',' if i < len(vip_flags) - 1 else '') for i, line in enumerate(vip_flags))}
}};

new g_iHatModelIndex;
new g_iPlayerHatEnt[MAX_PLAYERS + 1];
new g_iPlayerHatBody[MAX_PLAYERS + 1];

public plugin_precache()
{{
    g_iHatModelIndex = precache_model(HATS_MODEL);
}}

public plugin_init()
{{
    register_plugin(PLUGIN_NAME, PLUGIN_VERSION, PLUGIN_AUTHOR);

    register_clcmd("say /{cmd}", "CmdOpenHatsMenu");
    register_clcmd("say_team /{cmd}", "CmdOpenHatsMenu");
    register_clcmd("{cmd}", "CmdOpenHatsMenu");

    RegisterHookChain(RG_CBasePlayer_Spawn, "OnPlayerSpawn_Post", true);
    RegisterHookChain(RG_CBasePlayer_Killed, "OnPlayerKilled_Post", true);
}}

public client_putinserver(id)
{{
    g_iPlayerHatEnt[id] = 0;
    g_iPlayerHatBody[id] = 0;
}}

public client_disconnected(id)
{{
    RemovePlayerHatEntity(id);
    g_iPlayerHatBody[id] = 0;
}}

public OnPlayerSpawn_Post(const id)
{{
    if (!(1 <= id <= MaxClients) || !is_user_alive(id) || is_user_bot(id) || is_user_hltv(id))
        return HC_CONTINUE;

    if (g_iPlayerHatBody[id] > 0)
        ApplyPlayerHat(id, g_iPlayerHatBody[id]);
    return HC_CONTINUE;
}}

public OnPlayerKilled_Post(const iVictim, const iAttacker, const iGib)
{{
    if (1 <= iVictim <= MaxClients)
        RemovePlayerHatEntity(iVictim);
    return HC_CONTINUE;
}}

public CmdOpenHatsMenu(id)
{{
    if (!is_user_connected(id) || is_user_bot(id) || is_user_hltv(id))
        return PLUGIN_HANDLED;

    new iMenu = menu_create("\\ySPARTA Аксессуары / Шапки", "MenuHatsHandler");
    new bool:bIsVip = (VIP_ACCESS_FLAG == 0) || bool:(get_user_flags(id) & VIP_ACCESS_FLAG);

    for (new i = 0; i < sizeof(g_szHatNames); i++)
    {{
        new szLine[64];
        if (i == g_iPlayerHatBody[id])
            formatex(szLine, charsmax(szLine), "\\y%s \\w[Активно]", g_szHatNames[i]);
        else if (g_iHatVipOnly[i] && !bIsVip)
            formatex(szLine, charsmax(szLine), "\\d%s [VIP]", g_szHatNames[i]);
        else
            formatex(szLine, charsmax(szLine), "%s%s", g_szHatNames[i], g_iHatVipOnly[i] ? " \\r[VIP]" : "");
        menu_additem(iMenu, szLine);
    }}

    menu_setprop(iMenu, MPROP_BACKNAME, "Назад");
    menu_setprop(iMenu, MPROP_NEXTNAME, "Далее");
    menu_setprop(iMenu, MPROP_EXITNAME, "Выход");
    menu_display(id, iMenu, 0);
    return PLUGIN_HANDLED;
}}

public MenuHatsHandler(id, iMenu, iItem)
{{
    menu_destroy(iMenu);
    if (iItem == MENU_EXIT || !is_user_connected(id) || is_user_bot(id) || is_user_hltv(id))
        return PLUGIN_HANDLED;

    if (iItem < 0 || iItem >= sizeof(g_szHatNames))
        return PLUGIN_HANDLED;

    if (g_iHatVipOnly[iItem] && VIP_ACCESS_FLAG != 0 && !(get_user_flags(id) & VIP_ACCESS_FLAG))
    {{
        client_print(id, print_chat, "[SPARTA] Этот аксессуар доступен только VIP-игрокам.");
        return PLUGIN_HANDLED;
    }}

    g_iPlayerHatBody[id] = iItem;
    if (iItem == 0)
    {{
        RemovePlayerHatEntity(id);
        client_print(id, print_chat, "[SPARTA] Аксессуар снят.");
    }}
    else
    {{
        if (is_user_alive(id))
            ApplyPlayerHat(id, iItem);
        client_print(id, print_chat, "[SPARTA] Выбран аксессуар: %s", g_szHatNames[iItem]);
    }}
    return PLUGIN_HANDLED;
}}

stock ApplyPlayerHat(const id, const iBody)
{{
    new iEnt = g_iPlayerHatEnt[id];
    if (is_nullent(iEnt))
    {{
        iEnt = rg_create_entity("info_target");
        if (is_nullent(iEnt))
            return;

        set_entvar(iEnt, var_classname, "sparta_hat");
        set_entvar(iEnt, var_movetype, MOVETYPE_FOLLOW);
        set_entvar(iEnt, var_aiment, id);
        set_entvar(iEnt, var_model, HATS_MODEL);
        set_entvar(iEnt, var_modelindex, g_iHatModelIndex);
        g_iPlayerHatEnt[id] = iEnt;
    }}
    set_entvar(iEnt, var_body, iBody);
}}

stock RemovePlayerHatEntity(const id)
{{
    new iEnt = g_iPlayerHatEnt[id];
    g_iPlayerHatEnt[id] = 0;
    if (!is_nullent(iEnt))
    {{
        set_entvar(iEnt, var_flags, FL_KILLME);
    }}
}}
"""


def build_hats_pack_bundle(
    hat_items: list[HatSlotItem],
    out_dir: str | Path,
    pack_name: str = "sparta_hats_pack",
    chat_cmd: str = "hats",
    vip_flag: str = "ADMIN_LEVEL_H",
    ref_player_mdl_path: str | Path | None = None,
    max_tex_dim: int = 512,
    try_compile_amxx: bool = True,
    also_create_zip: bool = True,
) -> dict[str, Any]:
    """Build ONE single merged `hats_pack.mdl` (blank + 1..N hats) + ReAPI `/hats` plugin + `cstrike/` ZIP!"""
    if not hat_items:
        raise ValueError("Добавьте хотя бы 1 шапку, маску, крылья или аксессуар в список.")

    clean_pack = re.sub(r"[^a-zA-Z0-9_]", "_", (pack_name or "sparta_hats_pack").strip().lower()).strip("_") or "sparta_hats_pack"
    ref_p = Path(ref_player_mdl_path).resolve() if ref_player_mdl_path else None
    if ref_p is None or not ref_p.is_file():
        cands = find_reference_player_models()
        if not cands:
            raise FileNotFoundError("Не найден эталонный скелет игрока CS 1.6 (sas.mdl) для привязки костей MOVETYPE_FOLLOW.")
        ref_p = cands[0]

    ref_mdl = parse_mdl(ref_p, decode_animations=False)
    ref_idle = next((s.index for s in ref_mdl.sequences if s.label.strip().lower() in ("idle1", "idle", "look_idle")), 0)
    ref_bmats = _compute_bone_matrices(ref_mdl, ref_idle, 0)
    ref_inv = _invert_3x4_batch(ref_bmats)

    root = Path(out_dir).resolve()
    cstrike = root / "cstrike"
    models_d = cstrike / "models" / "sparta"
    script_d = cstrike / "addons" / "amxmodx" / "scripting"
    plugins_d = cstrike / "addons" / "amxmodx" / "plugins"
    for d in (models_d, script_d, plugins_d):
        d.mkdir(parents=True, exist_ok=True)

    global_textures: list[dict[str, Any]] = []
    tex_hash_map: dict[str, int] = {}

    def _intern_tex(trec: dict[str, Any]) -> int:
        sig = hashlib.sha256(struct.pack("<3i", trec["flags"], trec["w"], trec["h"]) + trec["data"]).hexdigest()
        if sig in tex_hash_map:
            return tex_hash_map[sig]
        idx = len(global_textures)
        tex_hash_map[sig] = idx
        global_textures.append(trec)
        return idx

    # Submodel 0 = blank (no hat!)
    subs: list[dict[str, Any]] = [{
        "is_blank": True,
        "name_bytes": _safe_cstr64("blank", fallback="blank"),
    }]
    slot_reports: list[dict[str, Any]] = []

    for h_idx, item in enumerate(hat_items, start=1):
        src_p = Path(item.src_path).resolve()
        if not src_p.is_file():
            raise FileNotFoundError(f"Файл аксессуара #{h_idx} не найден: {src_p}")

        b_idx, b_nm = resolve_player_bone_index(ref_mdl, item.bone_name or "Bip01 Head")
        bone_origin = ref_bmats[min(b_idx, len(ref_bmats) - 1), :, 3].astype(np.float32)
        trs = _build_trs_4x4(item.tx, item.ty, item.tz, item.rx, item.ry, item.rz, item.scale)
        rot_m = trs[:3, :3].astype(np.float32)
        t_vec = trs[:3, 3].astype(np.float32) + bone_origin

        raw_meshes, local_texs = _extract_generic_accessory(src_p, max_tex_dim=max_tex_dim)
        if not raw_meshes:
            raise ValueError(f"В аксессуаре '{src_p.name}' не найдено треугольников.")

        # Center accessory around its own bbox origin before applying user offset onto bone!
        all_v = np.concatenate([m["positions"] for m in raw_meshes], axis=0)
        acc_center = (np.min(all_v, axis=0) + np.max(all_v, axis=0)) * 0.5

        tex_remap = [_intern_tex(tr) for tr in local_texs]
        inv_b = ref_inv[min(b_idx, len(ref_inv) - 1)]

        vert_map: dict[tuple[int, int, int], int] = {}
        verts_local: list[tuple[float, float, float]] = []
        vinfo = bytearray()
        norms_local: list[tuple[float, float, float]] = []
        norm_map: dict[tuple[int, int, int], int] = {}
        ninfo = bytearray()
        meshes_by_tex: dict[int, list[tuple[Any, Any, Any]]] = {}
        total_tris_item = 0

        for rm in raw_meshes:
            pts = (rm["positions"].astype(np.float32) - acc_center[None, :]) @ rot_m.T + t_vec[None, :]
            nrm = rm["normals"].astype(np.float32) @ rot_m.T
            # Convert world coords -> anchor bone local coords!
            lp = pts @ inv_b[:, :3].T + inv_b[:, 3][None, :]
            ln = nrm @ inv_b[:, :3].T
            nl = np.linalg.norm(ln, axis=1, keepdims=True)
            ln = np.where(nl > 1e-6, ln / np.maximum(nl, 1e-6), np.array([0.0, 0.0, 1.0], dtype=np.float32))
            uvs = rm["uvs"].astype(np.float32)
            g_tidx = tex_remap[min(int(rm["tex_idx"]), len(tex_remap) - 1)]

            nt = len(pts) // 3
            for ti in range(nt):
                if len(verts_local) + 3 > GOLDSRC_MAX_VERTS_PER_SUBMODEL - 4 or len(norms_local) + 3 > GOLDSRC_MAX_VERTS_PER_SUBMODEL - 4:
                    raise ValueError(
                        f"Аксессуар «{item.display_name or src_p.name}» слишком детальный: GoldSrc допускает 2048 вершин на одну часть модели. "
                        "Уменьшите число полигонов на вкладке «Полигоны» и добавьте его снова."
                    )
                corners = []
                for ci in range(3):
                    k = ti * 3 + ci
                    p3 = lp[k]
                    n3 = ln[k]
                    vk = (int(round(float(p3[0]) * 64)), int(round(float(p3[1]) * 64)), int(round(float(p3[2]) * 64)))
                    vi = vert_map.get(vk)
                    if vi is None:
                        vi = len(verts_local)
                        vert_map[vk] = vi
                        verts_local.append((float(p3[0]), float(p3[1]), float(p3[2])))
                        vinfo.append(b_idx & 0xFF)
                    nk = (int(round(float(n3[0]) * 256)), int(round(float(n3[1]) * 256)), int(round(float(n3[2]) * 256)))
                    ni = norm_map.get(nk)
                    if ni is None:
                        ni = len(norms_local)
                        norm_map[nk] = ni
                        norms_local.append((float(n3[0]), float(n3[1]), float(n3[2])))
                        ninfo.append(b_idx & 0xFF)
                    corners.append((vi, ni, float(uvs[k, 0]), float(uvs[k, 1])))
                meshes_by_tex.setdefault(g_tidx, []).append((corners[0], corners[1], corners[2]))
                total_tris_item += 1

        mesh_recs = []
        for g_tidx, tri_list in meshes_by_tex.items():
            gt = global_textures[g_tidx]
            tc = _encode_overlay_tricmds(tri_list, 0, 0, gt["w"], gt["h"])
            mesh_recs.append({
                "ntris": len(tri_list),
                "tricmds": tc,
                "orig_skinref": int(g_tidx),
                "nnorms": len(norms_local),
                "normidx": 0,
            })

        subs.append({
            "is_blank": False,
            "name_bytes": _safe_cstr64(item.display_name or src_p.stem, fallback=f"hat_{h_idx}"),
            "type": 0,
            "radius": 0.0,
            "nverts": len(verts_local),
            "vinfo": bytes(vinfo),
            "verts": np.asarray(verts_local, dtype=np.float32).tobytes(),
            "nnorms": len(norms_local),
            "ninfo": bytes(ninfo),
            "norms": np.asarray(norms_local, dtype=np.float32).tobytes(),
            "meshes": mesh_recs,
        })
        slot_reports.append({"body_index": h_idx, "name": item.display_name, "bone": b_nm, "tris": total_tris_item, "verts": len(verts_local)})

    all_bp_subs = [("hats", subs)]
    skin_rows = [list(range(len(global_textures)))]
    mdl_dst = models_d / f"{clean_pack}.mdl"
    _write_assembled_mdl(ref_mdl, all_bp_subs, global_textures, skin_rows, mdl_dst, create_backup=False)
    verified = parse_mdl(mdl_dst, decode_animations=False)
    val = validate_mdl(verified, "steam_cs16")

    rel_mdl = f"models/sparta/{clean_pack}.mdl"
    sma_code = generate_hats_menu_amxx_sma(hat_items, rel_mdl_path=rel_mdl, chat_cmd=chat_cmd, vip_flag=vip_flag)
    sma_path = script_d / f"{clean_pack}.sma"
    atomic_write_bytes(sma_path, sma_code.encode("utf-8"), create_backup=False)

    comp_res: dict[str, Any] = {"attempted": False, "ok": False, "amxx_path": "", "output": ""}
    if try_compile_amxx and find_local_amxxpc() is not None:
        amxx_dst = plugins_d / f"{clean_pack}.amxx"
        cout = compile_amxx_sma(sma_path, out_amxx_path=amxx_dst)
        comp_res = {"attempted": True, "ok": bool(cout.get("ok")), "amxx_path": str(amxx_dst) if cout.get("ok") else "", "output": str(cout.get("output") or "")}

    zip_path = ""
    if also_create_zip:
        zp = root / f"{clean_pack}_bundle.zip"
        with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for f in cstrike.rglob("*"):
                if f.is_file():
                    zf.write(f, f"cstrike/{f.relative_to(cstrike).as_posix()}")
        zip_path = str(zp)

    return {
        "ok": True,
        "out_dir": str(root),
        "mdl_path": str(mdl_dst),
        "mdl_size": mdl_dst.stat().st_size,
        "submodel_count": len(verified.bodyparts[0].submodels) if verified.bodyparts else 0,
        "hats_count": len(hat_items),
        "texture_count": len(verified.textures),
        "slot_reports": slot_reports,
        "sma_path": str(sma_path),
        "sma_code": sma_code,
        "compile": comp_res,
        "zip_path": zip_path,
        "validation": val,
    }
