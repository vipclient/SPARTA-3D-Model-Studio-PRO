"""Feature 1 (v3.0.0): Zero-Blender CS 1.6 Skin Kitbash — Bake Accessories (Hats, Wings, Backpacks, Shields)
Directly Into Any Player .mdl Binary (including 15+ MB / 75+ texture packs) with 100% animation preservation!
"""

from __future__ import annotations

import hashlib
import math
import struct
from pathlib import Path
from typing import Any

import numpy as np

from sparta_studio.app_info import atomic_write_bytes
from sparta_studio.core.mdl_v10 import MdlModel, MdlTexture, parse_mdl
from sparta_studio.core.smd_qc import _compact_base_tail_for_transplant
from sparta_studio.core.v17_pack_editor import (
    GOLDSRC_MAX_VERTS_PER_SUBMODEL,
    _align4,
    _compute_bone_matrices,
    _decimate_donor_tris_if_over_limit,
    _extract_raw_submodel_from_mdl,
    _pack_donor_textures_to_atlas,
    _safe_cstr64,
)
from sparta_studio.core.validator import validate_mdl


KITBASH_PRESETS: dict[str, dict[str, Any]] = {
    "hat_head": {
        "name_ru": "👑 Шапка / Шлем / Маска (Голова)",
        "bone_candidates": ["Bip01 Head", "Head", "head"],
        "offset": (0.0, 0.0, 0.0),
        "rot": (0.0, 0.0, 0.0),
        "scale": 1.0,
        "hint_ru": "Привязка к кости головы — шапка/маска двигается и наклоняется вместе с головой игрока.",
    },
    "wings_back": {
        "name_ru": "✨ Крылья / Плащ (За спиной)",
        "bone_candidates": ["Bip01 Spine2", "Bip01 Spine1", "Spine2", "Spine"],
        "offset": (0.0, 0.0, 0.0),
        "rot": (0.0, 0.0, 0.0),
        "scale": 1.0,
        "hint_ru": "Привязка к верхней части спины (Spine2) — идеально для крыльев, рюкзака и плаща.",
    },
    "backpack_back": {
        "name_ru": "🎒 Рюкзак / Щит / Меч за спину",
        "bone_candidates": ["Bip01 Spine2", "Bip01 Spine1", "Spine2", "Spine"],
        "offset": (0.0, -4.0, 0.0),
        "rot": (0.0, 0.0, 0.0),
        "scale": 1.0,
        "hint_ru": "Смещение чуть назад на спину — двигается со спиной при беге и приседании.",
    },
    "chest_badge": {
        "name_ru": "🎖 Броня / Нагрудник / Значок (Грудь)",
        "bone_candidates": ["Bip01 Spine2", "Bip01 Spine1", "Spine2"],
        "offset": (0.0, 4.0, 0.0),
        "rot": (0.0, 0.0, 0.0),
        "scale": 1.0,
        "hint_ru": "Крепится на груди игрока (бронежилет, знак VIP, медаль).",
    },
    "waist_prop": {
        "name_ru": "🔫 Пояс / Кобура / Хвост (Таз)",
        "bone_candidates": ["Bip01 Pelvis", "Pelvis", "pelvis", "Bip01 Spine"],
        "offset": (0.0, 0.0, 0.0),
        "rot": (0.0, 0.0, 0.0),
        "scale": 1.0,
        "hint_ru": "Привязка к центру тела (Pelvis) — для поясов, хвостов, ауры вокруг тела.",
    },
    "right_hand": {
        "name_ru": "🗡 Аксессуар в правую руку",
        "bone_candidates": ["Bip01 R Hand", "R Hand", "RightHand"],
        "offset": (0.0, 0.0, 0.0),
        "rot": (0.0, 0.0, 0.0),
        "scale": 1.0,
        "hint_ru": "Крепится строго к кисти правой руки.",
    },
}


def resolve_player_bone_index(mdl: MdlModel, bone_name: str, fallback_candidates: list[str] | None = None) -> tuple[int, str]:
    """Find best matching bone index in a player MDL by exact or substring match."""
    if not mdl.bones:
        return 0, "root"
    wanted = [bone_name] + list(fallback_candidates or [])
    for w in wanted:
        wl = (w or "").strip().lower()
        if not wl:
            continue
        for b in mdl.bones:
            if b.name.strip().lower() == wl:
                return int(b.index), b.name
    for w in wanted:
        wl = (w or "").strip().lower()
        if not wl:
            continue
        for b in mdl.bones:
            if wl in b.name.strip().lower():
                return int(b.index), b.name
    return 0, mdl.bones[0].name


def _build_trs_4x4(tx: float, ty: float, tz: float, rx_deg: float, ry_deg: float, rz_deg: float, sc: float) -> np.ndarray:
    """Exact same TRS matrix convention as GoldSrcGLViewport._mat4_trs (Rx -> Ry -> Rz -> Scale -> Translate)."""
    rx, ry, rz = math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)

    mx = np.array([[1, 0, 0, 0], [0, cx, -sx, 0], [0, sx, cx, 0], [0, 0, 0, 1]], dtype=np.float32)
    my = np.array([[cy, 0, sy, 0], [0, 1, 0, 0], [-sy, 0, cy, 0], [0, 0, 0, 1]], dtype=np.float32)
    mz = np.array([[cz, -sz, 0, 0], [sz, cz, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=np.float32)
    ms = np.diag([sc, sc, sc, 1.0]).astype(np.float32)
    mt = np.eye(4, dtype=np.float32)
    mt[0, 3], mt[1, 3], mt[2, 3] = tx, ty, tz
    return (mt @ mz @ my @ mx @ ms).astype(np.float32)


def _extract_accessory_geometry_world(acc_mdl: MdlModel) -> tuple[list[dict[str, Any]], dict[int, MdlTexture]]:
    """Extract all visible triangles of an accessory MDL in its rest/idle world pose."""
    d_mats = _compute_bone_matrices(acc_mdl, 0 if acc_mdl.sequences else None, 0)
    acc_texs: dict[int, MdlTexture] = {}
    meshes: list[dict[str, Any]] = []

    for bp in acc_mdl.bodyparts:
        if not bp.submodels:
            continue
        # Pick first non-empty submodel of each bodypart
        sm = next((s for s in bp.submodels if s.numtris > 0), None)
        if sm is None:
            continue
        for ms in sm.meshes:
            if ms.numtris <= 0 or len(ms.positions) == 0:
                continue
            ti = acc_mdl.resolve_texture_index(ms.skinref, 0)
            if 0 <= ti < len(acc_mdl.textures):
                acc_texs[ti] = acc_mdl.textures[ti]
            else:
                ti = 0
                if acc_mdl.textures:
                    acc_texs[0] = acc_mdl.textures[0]

            vb = np.clip(ms.vert_bones.astype(np.int32), 0, max(0, len(d_mats) - 1))
            nb = np.clip(ms.norm_bones.astype(np.int32), 0, max(0, len(d_mats) - 1))
            pw = np.einsum("vij,vj->vi", d_mats[vb, :, :3], ms.positions) + d_mats[vb, :, 3]
            nw = np.einsum("vij,vj->vi", d_mats[nb, :, :3], ms.normals)
            nl = np.linalg.norm(nw, axis=1, keepdims=True)
            nw = np.where(nl > 1e-6, nw / np.maximum(nl, 1e-6), np.array([[0.0, 0.0, 1.0]], dtype=np.float32))
            meshes.append({
                "donor_tex_idx": ti,
                "positions": pw.astype(np.float32),
                "normals": nw.astype(np.float32),
                "uvs": ms.uvs.astype(np.float32),
            })

    if not meshes:
        raise ValueError(f"В модели аксессуара '{acc_mdl.path.name}' не найдено 3D-геометрии.")
    if not acc_texs:
        acc_texs[0] = MdlTexture(0, "acc_default.bmp", 0, 8, 8, 0, 0, False, bytes(64), bytes([180] * 768))
    return meshes, acc_texs


def bake_accessory_into_player_mdl(
    player_mdl_path: str | Path,
    accessory_mdl_path: str | Path,
    out_mdl_path: str | Path,
    bone_name: str = "Bip01 Head",
    offset_xyz: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rot_deg_xyz: tuple[float, float, float] = (0.0, 0.0, 0.0),
    scale: float = 1.0,
    target_bp_idx: int = 0,
    target_sm_idx: int = 0,
    mode: str = "merge_into_submodel",  # "merge_into_submodel" | "add_bodygroup"
    bodygroup_name: str = "accessory",
    pack_atlas: bool = False,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    Pure-Python binary GoldSrc MDL v10 Skin Kitbasher:
    Welds ANY CS 1.6 accessory (hat, mask, wings, backpack, shield, sword) straight onto a chosen
    player bone inside an existing player .mdl — ZERO studiomdl.exe, ZERO Blender, 100% of all
    player animations/hitboxes/skins preserved!
    """
    p_path = Path(player_mdl_path).resolve()
    a_path = Path(accessory_mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    player = parse_mdl(p_path, decode_animations=False)
    accessory = parse_mdl(a_path, decode_animations=False)
    if not player.bodyparts:
        raise ValueError("В базовой модели игрока отсутствуют bodyparts.")

    bone_idx, resolved_bone_name = resolve_player_bone_index(player, bone_name)
    raw_meshes, acc_texs = _extract_accessory_geometry_world(accessory)

    # Transform accessory into target player bone's local coordinate space using exact viewport TRS!
    sc = max(0.05, min(20.0, float(scale)))
    tx, ty, tz = float(offset_xyz[0]), float(offset_xyz[1]), float(offset_xyz[2])
    rx, ry, rz = float(rot_deg_xyz[0]), float(rot_deg_xyz[1]), float(rot_deg_xyz[2])
    trs = _build_trs_4x4(tx, ty, tz, rx, ry, rz, sc)
    rot_m = trs[:3, :3] / sc  # Pure orthonormal 3x3 rotation for normals

    for ms in raw_meshes:
        p = ms["positions"]
        ms["positions"] = (p @ trs[:3, :3].T + trs[:3, 3]).astype(np.float32)
        n = ms["normals"] @ rot_m.T
        nl = np.linalg.norm(n, axis=1, keepdims=True)
        ms["normals"] = np.where(nl > 1e-6, n / np.maximum(nl, 1e-6), np.array([[0.0, 0.0, 1.0]], dtype=np.float32))
        ms["bones"] = np.full((len(p),), bone_idx, dtype=np.uint8)

    # Extract all existing player bodyparts & submodels bit-for-bit
    all_bp_subs: list[tuple[str, list[dict[str, Any]]]] = []
    for bp in player.bodyparts:
        subs = [_extract_raw_submodel_from_mdl(player, bp.index, sm.index) for sm in bp.submodels]
        all_bp_subs.append((bp.name, subs))

    bp_i = max(0, min(len(all_bp_subs) - 1, int(target_bp_idx)))
    bp_subs = all_bp_subs[bp_i][1]
    sm_i = max(0, min(len(bp_subs) - 1, int(target_sm_idx)))

    # Check whether target submodel has room for merging vertices (GoldSrc <= 2048 verts/submodel)
    used_mode = mode
    room_verts = GOLDSRC_MAX_VERTS_PER_SUBMODEL - 4
    if used_mode == "merge_into_submodel":
        sub_t = bp_subs[sm_i]
        if sub_t.get("is_blank"):
            non_b = next((k for k, s in enumerate(bp_subs) if not s.get("is_blank")), None)
            if non_b is not None:
                sm_i = non_b
                sub_t = bp_subs[sm_i]
        room_verts = max(0, GOLDSRC_MAX_VERTS_PER_SUBMODEL - 4 - max(int(sub_t.get("nverts", 0)), int(sub_t.get("nnorms", 0))))
        if room_verts < 120:
            # Submodel is already near the 2048 vertex ceiling -> cleanly attach as dedicated always-on bodygroup!
            used_mode = "add_bodygroup"
            room_verts = GOLDSRC_MAX_VERTS_PER_SUBMODEL - 4

    # Prepare accessory textures (original or packed 1-texture atlas)
    acc_stem = a_path.stem[:18]
    if pack_atlas and len(acc_texs) > 1:
        prep_texs, tex_remap = _pack_donor_textures_to_atlas(acc_texs, raw_meshes, f"kb_{acc_stem}", max_dim=512)
    else:
        prep_texs = []
        tex_remap = {}
        for d_ti in sorted(acc_texs.keys()):
            t = acc_texs[d_ti]
            idx = len(prep_texs)
            prep_texs.append({
                "name": t.name,
                "flags": int(t.flags),
                "w": int(t.width),
                "h": int(t.height),
                "indices": t.indices,
                "palette": t.palette,
            })
            tex_remap[d_ti] = (idx, None)

    # Concatenate accessory triangles
    all_pos, all_norm, all_uv, all_bone, all_ltex = [], [], [], [], []
    for ms in raw_meshes:
        lti, rect = tex_remap[ms["donor_tex_idx"]]
        uv = ms["uvs"].copy()
        if rect is not None:
            u0, u1, v0, v1 = rect
            uv[:, 0] = u0 + np.clip(uv[:, 0], 0.0, 1.0) * (u1 - u0)
            uv[:, 1] = v0 + np.clip(uv[:, 1], 0.0, 1.0) * (v1 - v0)
        n_tris = len(ms["positions"]) // 3
        if n_tris <= 0:
            continue
        nc = n_tris * 3
        all_pos.append(ms["positions"][:nc])
        all_norm.append(ms["normals"][:nc])
        all_uv.append(uv[:nc])
        all_bone.append(ms["bones"][:nc])
        all_ltex.append(np.full((n_tris,), lti, dtype=np.int32))

    cat_pos = np.vstack(all_pos)
    cat_norm = np.vstack(all_norm)
    cat_uv = np.vstack(all_uv)
    cat_bone = np.concatenate(all_bone)
    cat_tex = np.concatenate(all_ltex)

    # Auto-decimate accessory if needed to stay cleanly inside vertex budget
    cat_pos, cat_norm, cat_uv, cat_bone, cat_tex, was_decimated = _decimate_donor_tris_if_over_limit(
        cat_pos, cat_norm, cat_uv, cat_bone, cat_tex, player.bones, max_verts=min(2000, room_verts)
    )
    cat_bone[:] = bone_idx  # Ensure strict single-bone lock after any decimation

    # Weld unique vertices & normals
    v_map: dict[tuple[float, float, float], int] = {}
    u_verts: list[tuple[float, float, float]] = []
    corner_vi = np.empty((len(cat_pos),), dtype=np.int32)
    for k in range(len(cat_pos)):
        p = cat_pos[k]
        key = (round(float(p[0]), 4), round(float(p[1]), 4), round(float(p[2]), 4))
        idx = v_map.get(key)
        if idx is None:
            idx = len(u_verts)
            v_map[key] = idx
            u_verts.append((float(p[0]), float(p[1]), float(p[2])))
        corner_vi[k] = idx

    n_map: dict[tuple[float, float, float], int] = {}
    u_norms: list[tuple[float, float, float]] = []
    corner_ni = np.empty((len(cat_norm),), dtype=np.int32)
    for k in range(len(cat_norm)):
        nv = cat_norm[k]
        key = (round(float(nv[0]), 3), round(float(nv[1]), 3), round(float(nv[2]), 3))
        idx = n_map.get(key)
        if idx is None:
            idx = len(u_norms)
            n_map[key] = idx
            u_norms.append((float(nv[0]), float(nv[1]), float(nv[2])))
        corner_ni[k] = idx

    # Build global texture table with SHA-256 deduplication
    global_textures: list[dict[str, Any]] = []
    tex_hash_map: dict[str, int] = {}
    used_names: set[str] = set()
    for ti, t in enumerate(player.textures):
        blob = t.indices + t.palette
        hkey = hashlib.sha256(blob + struct.pack("<3i", t.width, t.height, t.flags)).hexdigest()
        tex_hash_map[hkey] = ti
        used_names.add(t.name.strip().lower())
        global_textures.append({
            "name_bytes": _safe_cstr64(t.name, fallback=f"tex_{ti}.bmp"),
            "flags": int(t.flags),
            "w": int(t.width),
            "h": int(t.height),
            "data": blob,
        })

    n_fams = max(1, player.numskinfamilies)
    if player.skinfamilies and len(player.skinfamilies) == n_fams:
        skin_rows = [list(row) for row in player.skinfamilies]
    else:
        skin_rows = [list(range(len(global_textures))) for _ in range(n_fams)]

    def _unique_tex_name(raw_name: str, fallback: str) -> str:
        nm = (raw_name or fallback).strip()
        if nm.lower() not in used_names:
            used_names.add(nm.lower())
            return nm
        prefix = "{" if nm.startswith("{") else ""
        stem = Path(nm.lstrip("{")).stem[:42]
        ext = Path(nm).suffix or ".bmp"
        k = 1
        while True:
            cand = f"{prefix}{stem}_kb{k}{ext}"
            if cand.lower() not in used_names:
                used_names.add(cand.lower())
                return cand
            k += 1

    # Register accessory textures into global table + skinfamilies
    local_to_skinref: dict[int, int] = {}
    local_tex_dims: dict[int, tuple[int, int]] = {}
    for lti, pt in enumerate(prep_texs):
        blob = pt["indices"] + pt["palette"]
        hkey = hashlib.sha256(blob + struct.pack("<3i", pt["w"], pt["h"], pt["flags"])).hexdigest()
        g_ti = tex_hash_map.get(hkey)
        if g_ti is None:
            g_ti = len(global_textures)
            tex_hash_map[hkey] = g_ti
            tname = _unique_tex_name(pt["name"], f"kb_{g_ti}.bmp")
            global_textures.append({
                "name_bytes": _safe_cstr64(tname, fallback=f"kb_{g_ti}.bmp"),
                "flags": int(pt["flags"]),
                "w": int(pt["w"]),
                "h": int(pt["h"]),
                "data": blob,
            })
        # Find or append skinref column
        sref = len(skin_rows[0])
        for row in skin_rows:
            row.append(g_ti)
        local_to_skinref[lti] = sref
        local_tex_dims[lti] = (max(1, int(pt["w"])), max(1, int(pt["h"])))

    # Encode accessory vertices, normals, and meshes
    acc_vinfo = bytes([bone_idx & 0xFF] * len(u_verts))
    acc_verts_b = np.asarray(u_verts, dtype=np.float32).tobytes()
    acc_ninfo = bytes([bone_idx & 0xFF] * len(u_norms))
    acc_norms_b = np.asarray(u_norms, dtype=np.float32).tobytes()

    def _build_acc_meshes(v_base: int, n_base: int) -> list[dict[str, Any]]:
        out_ms: list[dict[str, Any]] = []
        n_tris_total = len(cat_tex)
        by_lti: dict[int, list[int]] = {}
        for ti_idx in range(n_tris_total):
            by_lti.setdefault(int(cat_tex[ti_idx]), []).append(ti_idx)
        for lti, tri_ids in by_lti.items():
            tw, th = local_tex_dims[lti]
            tbuf = bytearray()
            for t_i in tri_ids:
                c0, c1, c2 = t_i * 3, t_i * 3 + 1, t_i * 3 + 2
                tbuf.extend(struct.pack("<h", 3))
                # GoldSrc triangle strip winding: (c0, c2, c1) matches mdl_v10 parser parity
                for c in (c0, c2, c1):
                    vi = v_base + int(corner_vi[c])
                    ni = n_base + int(corner_ni[c])
                    s = max(-32768, min(32767, int(round(float(cat_uv[c, 0]) * tw))))
                    t = max(-32768, min(32767, int(round(float(cat_uv[c, 1]) * th))))
                    tbuf.extend(struct.pack("<HHhh", vi, ni, s, t))
            tbuf.extend(struct.pack("<h", 0))
            out_ms.append({
                "ntris": len(tri_ids),
                "tricmds": bytes(tbuf),
                "orig_skinref": local_to_skinref[lti],
                "nnorms": len(u_norms),
                "normidx": 0,
            })
        return out_ms

    if used_mode == "merge_into_submodel":
        sub = bp_subs[sm_i]
        v_base = int(sub["nverts"])
        n_base = int(sub["nnorms"])
        sub["vinfo"] = sub["vinfo"] + acc_vinfo
        sub["verts"] = sub["verts"] + acc_verts_b
        sub["nverts"] = v_base + len(u_verts)
        sub["ninfo"] = sub["ninfo"] + acc_ninfo
        sub["norms"] = sub["norms"] + acc_norms_b
        sub["nnorms"] = n_base + len(u_norms)
        sub["meshes"].extend(_build_acc_meshes(v_base, n_base))
    else:
        # Add dedicated bodygroup: slot 0 = accessory (visible by default!), slot 1 = blank (can hide via pev_body!)
        acc_sub = {
            "is_blank": False,
            "name_bytes": _safe_cstr64(a_path.stem, fallback="accessory"),
            "type": 0,
            "radius": 0.0,
            "nverts": len(u_verts),
            "vinfo": acc_vinfo,
            "verts": acc_verts_b,
            "nnorms": len(u_norms),
            "ninfo": acc_ninfo,
            "norms": acc_norms_b,
            "meshes": _build_acc_meshes(0, 0),
        }
        blank_sub = {
            "is_blank": True,
            "name_bytes": _safe_cstr64("blank", fallback="blank"),
        }
        all_bp_subs.append((bodygroup_name or "accessory", [acc_sub, blank_sub]))

    # Assemble updated GoldSrc MDL v10 binary cleanly
    buf = bytearray(player.raw_bytes)
    _compact_base_tail_for_transplant(buf)
    _align4(buf)

    bp_table_off = _align4(buf)
    buf.extend(b"\x00" * (len(all_bp_subs) * 76))
    bp_base_acc = 1
    for bpi, (bp_name, subs) in enumerate(all_bp_subs):
        sm_table_off = _align4(buf)
        buf.extend(b"\x00" * (len(subs) * 112))
        struct.pack_into(
            "<64s3i",
            buf,
            bp_table_off + bpi * 76,
            _safe_cstr64(bp_name, fallback=f"body_{bpi}"),
            len(subs),
            bp_base_acc,
            sm_table_off,
        )
        bp_base_acc *= max(1, len(subs))
        for smi, sub in enumerate(subs):
            sm_at = sm_table_off + smi * 112
            if sub.get("is_blank"):
                struct.pack_into("<64sif10i", buf, sm_at, sub["name_bytes"], 0, 0.0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
                continue
            vinfo_off = _align4(buf); buf.extend(sub["vinfo"])
            verts_off = _align4(buf); buf.extend(sub["verts"])
            ninfo_off = _align4(buf); buf.extend(sub["ninfo"])
            norms_off = _align4(buf); buf.extend(sub["norms"])
            meshes = sub["meshes"]
            mesh_table_off = _align4(buf)
            buf.extend(b"\x00" * (len(meshes) * 20))
            for msi, ms in enumerate(meshes):
                tri_off = _align4(buf)
                buf.extend(ms["tricmds"])
                struct.pack_into(
                    "<5i",
                    buf,
                    mesh_table_off + msi * 20,
                    int(ms["ntris"]),
                    tri_off,
                    int(ms["orig_skinref"]),
                    int(ms["nnorms"]),
                    int(ms["normidx"]),
                )
            struct.pack_into(
                "<64sif10i",
                buf,
                sm_at,
                sub["name_bytes"],
                int(sub["type"]),
                float(sub["radius"]),
                len(meshes),
                mesh_table_off,
                int(sub["nverts"]),
                vinfo_off,
                verts_off,
                int(sub["nnorms"]),
                ninfo_off,
                norms_off,
                0,
                0,
            )

    n_tex = len(global_textures)
    numskinref = len(skin_rows[0]) if skin_rows and skin_rows[0] else n_tex
    tex_table_off = _align4(buf)
    buf.extend(b"\x00" * (n_tex * 80))
    skin_table_off = _align4(buf)
    for row in skin_rows:
        for val in row:
            buf.extend(struct.pack("<H", int(val)))
    tex_data_off = _align4(buf)
    for ti, gt in enumerate(global_textures):
        pix_off = _align4(buf)
        buf.extend(gt["data"])
        struct.pack_into(
            "<64s4i",
            buf,
            tex_table_off + ti * 80,
            gt["name_bytes"],
            int(gt["flags"]),
            int(gt["w"]),
            int(gt["h"]),
            pix_off,
        )

    struct.pack_into("<3i", buf, 180, n_tex, tex_table_off, tex_data_off)
    struct.pack_into("<3i", buf, 192, numskinref, len(skin_rows), skin_table_off)
    struct.pack_into("<2i", buf, 204, len(all_bp_subs), bp_table_off)
    struct.pack_into("<i", buf, 72, len(buf))
    buf[8:72] = _safe_cstr64(out_p.name, fallback="player.mdl")

    atomic_write_bytes(out_p, bytes(buf), create_backup=create_backup)

    verified = parse_mdl(out_p, decode_animations=False)
    val = validate_mdl(verified, "steam_cs16")
    return {
        "ok": True,
        "mdl_path": str(out_p),
        "mdl_size": out_p.stat().st_size,
        "mode_used": used_mode,
        "bone_idx": bone_idx,
        "bone_name": resolved_bone_name,
        "added_tris": len(cat_tex),
        "added_verts": len(u_verts),
        "auto_decimated": was_decimated,
        "texture_count": len(verified.textures),
        "sequences_count": len(verified.sequences),
        "bodyparts_count": len(verified.bodyparts),
        "validation": val,
    }
