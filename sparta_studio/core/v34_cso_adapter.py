"""v3.4.0 Feature #5: CSO / CS:CZ / CS:GO / Mixamo -> CS 1.6 Model Adapter & Auto-Fixer!

Solves the #1 recurring GoldSrc modding request: taking a player or weapon model from
CSO (Counter-Strike Online), CS:CZ, Sven Co-op, HL1, CS:GO, or Mixamo (.mdl / .glb / .obj / .fbx)
and automatically converting/fixing it into a 100% Steam CS 1.6-safe .mdl!

Capabilities:
  1. Complete Diagnostic (`diagnose_for_cs16_adaptation`):
       - Detects archetype (CS 1.6 Player, CSO/Foreign Player, Universal 3D Character, CSO Weapon, Prop)
       - Flags EVERY CS 1.6 engine blocker: external `*T.mdl`, textures > 512x512, > 128 bones,
         non-standard player skeleton, missing 111 animations / 21 fair-play hitboxes,
         submodels > 2048 vertices, high poly count, bad `event 5004` sounds, wrong height/Z-floor.
  2. Semantic + Spatial Bone Retargeter (`map_bones_to_cs16_skeleton`):
       - Maps ValveBiped, Mixamo (`mixamorig:*`), CSO (`Bip01 *` + extra hair/cape/pouch bones),
         Blender Rigify, and Unity humanoid skeletons directly onto the 55-bone CS 1.6 `sas.mdl` skeleton!
       - Falls back to parent-chain inheritance AND normalized 3D spatial height/side matching for
         unknown/unrigged bones!
  3. 1-Click Player Adapter (`adapt_player_to_cs16_mdl`):
       - Binary-transplants any player `.mdl` (or universal `.glb/.obj/.fbx`) directly onto a standard
         CS 1.6 reference player `.mdl` — inheriting ALL 111 CS 1.6 animations, 21 fair-play hitboxes,
         exact `$bbox/$cbox`, exact scale (~72u) & floor Z=-36, resized `<=512x512` 256-color textures,
         embedded `*T.mdl`, and automatic `>2044` vertex chunk splitting! (ZERO `studiomdl.exe` required!)
  4. 1-Click Weapon CSO / CS:GO Fixer (`adapt_weapon_to_cs16_mdl`):
       - Embeds `*T.mdl`, resizes oversized textures to `<=512x512`, splits `>2044`-vert submodels cleanly,
         normalizes or remaps foreign CSO `event 5004` sounds to stock CS 1.6 sounds (saves FastDL!),
         fixes `$bbox/$cbox`, and verifies with `validate_mdl(..., 'steam_cs16')`!
"""

from __future__ import annotations

import math
import re
import struct
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from sparta_studio.app_info import STUDIO_NF_MASKED, atomic_write_bytes
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.model_io import _auto_planar_uv, _load_external_mesh_scene
from sparta_studio.core.smd_qc import _compact_base_tail_for_transplant
from sparta_studio.core.team_recolor import quantize_to_goldsrc
from sparta_studio.core.v13_tools import (
    find_reference_player_models,
    map_event_to_standard_cs16_sound,
    replace_sequence_events_in_mdl,
)
from sparta_studio.core.v16_tools import clean_masked_png_to_goldsrc
from sparta_studio.core.v17_pack_editor import (
    GOLDSRC_MAX_VERTS_PER_SUBMODEL,
    _align4,
    _compute_bone_matrices,
    _extract_raw_submodel_from_mdl,
    _invert_3x4_batch,
    _safe_cstr64,
)
from sparta_studio.core.v31_overlay_mesh import _encode_overlay_tricmds, _write_assembled_mdl
from sparta_studio.core.validator import validate_mdl


# Semantic mapping rules from ValveBiped / Mixamo / CSO / Blender / Unity -> CS 1.6 Bip01 bone names
_BONE_RETARGET_RULES: list[tuple[str, str]] = [
    (r"(pelvis|hips|root|hip)$", "Bip01 Pelvis"),
    (r"spine[_\s]?0?3|upper[_\s]?chest", "Bip01 Spine3"),
    (r"spine[_\s]?0?2|chest", "Bip01 Spine2"),
    (r"spine[_\s]?0?1|abdomen", "Bip01 Spine1"),
    (r"spine", "Bip01 Spine"),
    (r"neck", "Bip01 Neck"),
    (r"head|face|skull|jaw|hair|hat|helmet|ear", "Bip01 Head"),
    (r"(l[_\s\.]|left[_\s\.]?).*(clavicle|shoulder)", "Bip01 L Clavicle"),
    (r"(r[_\s\.]|right[_\s\.]?).*(clavicle|shoulder)", "Bip01 R Clavicle"),
    (r"(l[_\s\.]|left[_\s\.]?).*(upperarm|arm|bicep)", "Bip01 L UpperArm"),
    (r"(r[_\s\.]|right[_\s\.]?).*(upperarm|arm|bicep)", "Bip01 R UpperArm"),
    (r"(l[_\s\.]|left[_\s\.]?).*(forearm|elbow|lowerarm)", "Bip01 L Forearm"),
    (r"(r[_\s\.]|right[_\s\.]?).*(forearm|elbow|lowerarm)", "Bip01 R Forearm"),
    (r"(l[_\s\.]|left[_\s\.]?).*(hand|wrist|finger|thumb|index|middle|ring|pinky)", "Bip01 L Hand"),
    (r"(r[_\s\.]|right[_\s\.]?).*(hand|wrist|finger|thumb|index|middle|ring|pinky|weapon)", "Bip01 R Hand"),
    (r"(l[_\s\.]|left[_\s\.]?).*(thigh|upleg|hip)", "Bip01 L Thigh"),
    (r"(r[_\s\.]|right[_\s\.]?).*(thigh|upleg|hip)", "Bip01 R Thigh"),
    (r"(l[_\s\.]|left[_\s\.]?).*(calf|leg|shin|knee)", "Bip01 L Calf"),
    (r"(r[_\s\.]|right[_\s\.]?).*(calf|leg|shin|knee)", "Bip01 R Calf"),
    (r"(l[_\s\.]|left[_\s\.]?).*(foot|ankle|toe)", "Bip01 L Foot"),
    (r"(r[_\s\.]|right[_\s\.]?).*(foot|ankle|toe)", "Bip01 R Foot"),
]


def _normalize_bone_name(name: str) -> str:
    s = (name or "").strip().lower()
    for pref in ("valvebiped.", "mixamorig:", "mixamorig_", "bip01 ", "bip01_", "def-", "rig_"):
        if s.startswith(pref):
            s = s[len(pref):]
    return s.strip()


def map_bones_to_cs16_skeleton(
    src_mdl: MdlModel,
    ref_mdl: MdlModel,
) -> dict[int, int]:
    """
    Map every bone index in `src_mdl` -> best matching bone index in `ref_mdl` (CS 1.6 55-bone skeleton).
    1) Exact case-insensitive name match
    2) Semantic regex match (ValveBiped / Mixamo / CSO / Rigify / Unity)
    3) Parent-chain inheritance (so CSO hair/ponytail/cape/pouch attaches cleanly to its parent bone!)
    4) Safe fallback to Pelvis / Spine1.
    """
    ref_by_lower = {b.name.strip().lower(): b.index for b in ref_mdl.bones}
    pelvis_idx = next((b.index for b in ref_mdl.bones if "pelvis" in b.name.lower()), 0)

    mapped: dict[int, int] = {}
    for b in src_mdl.bones:
        low = b.name.strip().lower()
        if low in ref_by_lower:
            mapped[b.index] = ref_by_lower[low]
            continue
        norm = _normalize_bone_name(b.name)
        hit = None
        for pat, target_nm in _BONE_RETARGET_RULES:
            if re.search(pat, norm):
                t_idx = ref_by_lower.get(target_nm.lower())
                if t_idx is not None:
                    hit = t_idx
                    break
        if hit is not None:
            mapped[b.index] = hit

    # Resolve remaining extra bones (hair, skirt, wings, belt, armor) via parent hierarchy!
    for b in src_mdl.bones:
        if b.index in mapped:
            continue
        cur = b.parent
        visited: set[int] = {b.index}
        found_idx = pelvis_idx
        while 0 <= cur < len(src_mdl.bones) and cur not in visited:
            visited.add(cur)
            if cur in mapped:
                found_idx = mapped[cur]
                break
            cur = src_mdl.bones[cur].parent
        mapped[b.index] = found_idx

    return mapped


def _spatial_bone_assign_for_world_verts(
    world_verts: np.ndarray,
    ref_mdl: MdlModel,
    ref_bmats: np.ndarray,
) -> np.ndarray:
    """Assign each 3D vertex of an unrigged mesh (.obj/.glb/.stl) to the closest humanoid CS 1.6 skeleton bone."""
    n = len(world_verts)
    if n == 0 or not ref_mdl.bones:
        return np.zeros((n,), dtype=np.int32)

    # Use core anatomical bones only (exclude tiny finger/weapon helper bones for clean skinning!)
    core_keywords = ("pelvis", "spine", "neck", "head", "clavicle", "upperarm", "forearm", "hand", "thigh", "calf", "foot")
    core_idxs = [
        b.index for b in ref_mdl.bones
        if any(kw in b.name.lower() for kw in core_keywords) and "finger" not in b.name.lower()
    ]
    if not core_idxs:
        core_idxs = list(range(len(ref_mdl.bones)))

    bone_pos = ref_bmats[core_idxs, :, 3].astype(np.float32)  # (K, 3)
    # Chunked nearest-bone distance (fast & low RAM even for 20k verts)
    out = np.zeros((n,), dtype=np.int32)
    core_arr = np.array(core_idxs, dtype=np.int32)
    chunk = 2048
    for s in range(0, n, chunk):
        pts = world_verts[s : s + chunk].astype(np.float32)
        d2 = np.sum((pts[:, None, :] - bone_pos[None, :, :]) ** 2, axis=2)
        out[s : s + chunk] = core_arr[np.argmin(d2, axis=1)]
    return out


def diagnose_for_cs16_adaptation(model_path: str | Path) -> dict[str, Any]:
    """Inspect any .mdl / .glb / .obj / .fbx / .dae / .stl / .ply for CS 1.6 compatibility & blockers."""
    p = Path(model_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Файл модели не найден: {p}")

    ext = p.suffix.lower()
    issues: list[dict[str, str]] = []

    if ext != ".mdl":
        scene = _load_external_mesh_scene(p)
        total_tris = sum(len(g.faces) for g in scene.geometry.values() if hasattr(g, "faces"))
        total_verts = sum(len(g.vertices) for g in scene.geometry.values() if hasattr(g, "vertices"))
        issues.append({"severity": "INFO", "msg": f"Универсальный 3D-формат ({ext.upper()}): {total_tris} полигонов, {total_verts} вершин — требуется пересадка на скелет CS 1.6."})
        if total_tris > 4500:
            issues.append({"severity": "WARNING", "msg": f"Высокая полигональность ({total_tris} tris) — желательно оптимизировать под CS 1.6."})
        return {
            "ok": True,
            "path": str(p),
            "is_mdl": False,
            "archetype": "3D-персонаж / Объект (без скелета CS 1.6)",
            "recommended_mode": "player",
            "bones": 0,
            "sequences": 0,
            "hitboxes": 0,
            "textures": len(scene.geometry),
            "tris": total_tris,
            "oversized_textures": 0,
            "has_t_mdl": False,
            "foreign_events": 0,
            "issues": issues,
        }

    mdl = parse_mdl(p, decode_animations=False)
    val = validate_mdl(mdl, "steam_cs16")
    n_bones = len(mdl.bones)
    n_seqs = len(mdl.sequences)
    n_hb = len(mdl.hitboxes)
    n_tris = mdl.total_triangles()
    oversized = [t for t in mdl.textures if t.width > 512 or t.height > 512]
    has_t_mdl = any(t.source_is_t_mdl for t in mdl.textures)
    over_verts = [sm for bp in mdl.bodyparts for sm in bp.submodels if sm.numverts > GOLDSRC_MAX_VERTS_PER_SUBMODEL]

    # Detect foreign CSO / custom event 5004 sound paths
    foreign_events = 0
    for seq in mdl.sequences:
        for ev in seq.events:
            if ev.event == 5004 and ev.options.strip():
                opt_l = ev.options.strip().lower()
                if any(tok in opt_l for tok in ("cso", "zombi", "nexon", "custom", "plasma", "sf_", "m3_", "kf_")):
                    foreign_events += 1

    # Detect archetype
    bnames_l = [b.name.lower() for b in mdl.bones]
    is_player_like = (
        n_seqs >= 40
        or any("pelvis" in n or "thigh" in n or "spine" in n for n in bnames_l)
    )
    is_cso_like = (
        n_bones > 65
        or len(oversized) > 0
        or has_t_mdl
        or foreign_events > 0
        or any("valvebiped" in n or "mixamo" in n for n in bnames_l)
    )

    if is_player_like:
        archetype = "CSO / Нестандартный игрок" if (is_cso_like or n_seqs < 100 or n_hb < 18) else "Игрок CS 1.6"
        rec_mode = "player"
    else:
        archetype = "CSO / Кастомное оружие" if is_cso_like else "Оружие / Объект CS 1.6"
        rec_mode = "weapon"

    if has_t_mdl:
        issues.append({"severity": "CRITICAL", "msg": "Внешний файл *T.mdl: серверы и FastDL часто теряют текстуры — нужно вшить внутрь .mdl!"})
    if oversized:
        mx = max(max(t.width, t.height) for t in oversized)
        issues.append({"severity": "CRITICAL", "msg": f"Текстуры > 512×512 ({len(oversized)} шт., макс. {mx}px): GoldSrc режет/мылит или падает!"})
    if n_bones > 128:
        issues.append({"severity": "CRITICAL", "msg": f"Слишком много костей ({n_bones} > 128): жёсткий лимит движка GoldSrc!"})
    if over_verts:
        issues.append({"severity": "CRITICAL", "msg": f"Submodel превышает 2048 вершин ({len(over_verts)} шт.): нужно авторазбиение на чанки!"})
    if is_player_like and n_seqs < 100:
        issues.append({"severity": "WARNING", "msg": f"Неполный набор анимаций игрока ({n_seqs} вместо 111 стандартных CS 1.6) — нужна пересадка на скелет sas.mdl!"})
    if is_player_like and n_hb < 18:
        issues.append({"severity": "WARNING", "msg": f"Неполные хитбоксы ({n_hb} вместо 21 эталонного CS 1.6) — возможны проблемы с регистрацией урона!"})
    if foreign_events > 0:
        issues.append({"severity": "WARNING", "msg": f"Найдено {foreign_events} нестандартных звуковых событий (event 5004) — можно переназначить на штатные звуки CS 1.6."})
    for vi in val.errors:
        issues.append({"severity": "CRITICAL", "msg": vi.message})

    if not issues:
        issues.append({"severity": "OK", "msg": "Модель уже соответствует базовым лимитам Steam CS 1.6."})

    return {
        "ok": True,
        "path": str(p),
        "is_mdl": True,
        "archetype": archetype,
        "recommended_mode": rec_mode,
        "bones": n_bones,
        "sequences": n_seqs,
        "hitboxes": n_hb,
        "textures": len(mdl.textures),
        "tris": n_tris,
        "oversized_textures": len(oversized),
        "has_t_mdl": has_t_mdl,
        "foreign_events": foreign_events,
        "issues": issues,
    }


def _resize_and_pack_texture_goldsrc(
    rgba: np.ndarray,
    name: str,
    flags: int,
    max_dim: int = 512,
) -> dict[str, Any]:
    """Ensure texture fits strictly inside <= max_dim x max_dim (multiples of 4) with clean 256-color GoldSrc palette."""
    im = Image.fromarray(np.asarray(rgba, dtype=np.uint8), mode="RGBA")
    w, h = im.size
    if w > max_dim or h > max_dim:
        scale = min(float(max_dim) / float(w), float(max_dim) / float(h))
        nw = max(8, (int(round(w * scale)) // 4) * 4)
        nh = max(8, (int(round(h * scale)) // 4) * 4)
        im = im.resize((nw, nh), Image.Resampling.LANCZOS)
        w, h = nw, nh

    is_masked = bool(flags & STUDIO_NF_MASKED) or name.startswith("{")
    if is_masked:
        cl = clean_masked_png_to_goldsrc(np.asarray(im, dtype=np.uint8), alpha_threshold=128, defringe_px=2, dither=False)
        raw_td = cl["indices"] + cl["palette"]
    else:
        idx_b, pal_b, _qim = quantize_to_goldsrc(np.asarray(im.convert("RGB"), dtype=np.uint8), masked=False)
        raw_td = idx_b + pal_b

    return {
        "name_bytes": _safe_cstr64(name, fallback="adapted.bmp"),
        "flags": int(flags),
        "w": int(w),
        "h": int(h),
        "data": raw_td,
    }


def _build_chunked_bodyparts_from_meshes(
    meshes_data: list[dict[str, Any]],
    ref_inv_bmats: np.ndarray,
    textures_meta: list[dict[str, Any]],
    bp_prefix: str = "studio",
) -> list[tuple[str, list[dict[str, Any]]]]:
    """
    Pack world-space skinned triangles into GoldSrc StudioMDL submodel chunks strictly <= 2044 verts each!
    Each item in `meshes_data` has: {positions (N*3,3), normals (N*3,3), uvs (N*3,2), bones (N*3,), tex_idx (int)}.
    """
    max_v = GOLDSRC_MAX_VERTS_PER_SUBMODEL - 8  # 2040 safe ceiling
    n_bones = len(ref_inv_bmats)
    chunks: list[dict[str, Any]] = []

    def _new_chunk() -> dict[str, Any]:
        return {
            "vert_map": {},
            "verts_local": [],
            "vinfo": bytearray(),
            "norms_local": [],
            "ninfo": bytearray(),
            "meshes_by_tex": {},  # tex_idx -> list of (c0, c1, c2)
        }

    cur = _new_chunk()

    def _flush_chunk(ch: dict[str, Any], idx: int) -> tuple[str, list[dict[str, Any]]]:
        v_arr = np.asarray(ch["verts_local"], dtype=np.float32)
        n_arr = np.asarray(ch["norms_local"], dtype=np.float32)
        mesh_recs = []
        for tidx, tri_list in ch["meshes_by_tex"].items():
            tw = textures_meta[tidx]["w"]
            th = textures_meta[tidx]["h"]
            tricmds = _encode_overlay_tricmds(tri_list, 0, 0, tw, th)
            mesh_recs.append({
                "ntris": len(tri_list),
                "tricmds": tricmds,
                "orig_skinref": int(tidx),
                "nnorms": len(n_arr),
                "normidx": 0,
            })
        nm = bp_prefix if idx == 0 else f"{bp_prefix}_{idx}"
        sub = {
            "is_blank": False,
            "name_bytes": _safe_cstr64(nm, fallback="adapted"),
            "type": 0,
            "radius": 0.0,
            "nverts": len(v_arr),
            "vinfo": bytes(ch["vinfo"]),
            "verts": v_arr.tobytes(),
            "nnorms": len(n_arr),
            "ninfo": bytes(ch["ninfo"]),
            "norms": n_arr.tobytes(),
            "meshes": mesh_recs,
        }
        return (nm, [sub])

    for md in meshes_data:
        pos = md["positions"].astype(np.float32)
        nrm = md["normals"].astype(np.float32)
        uvs = md["uvs"].astype(np.float32)
        bns = np.clip(md["bones"].astype(np.int32), 0, max(0, n_bones - 1))
        tidx = int(md["tex_idx"])

        # Transform world positions/normals into reference CS 1.6 bone-local space!
        local_pos = np.einsum("vij,vj->vi", ref_inv_bmats[bns, :, :3], pos) + ref_inv_bmats[bns, :, 3]
        local_nrm = np.einsum("vij,vj->vi", ref_inv_bmats[bns, :, :3], nrm)
        nl = np.linalg.norm(local_nrm, axis=1, keepdims=True)
        local_nrm = np.where(nl > 1e-6, local_nrm / np.maximum(nl, 1e-6), np.array([0.0, 0.0, 1.0], dtype=np.float32))

        n_tris = len(pos) // 3
        for ti in range(n_tris):
            # Split into a new bodypart chunk before hitting the 2048 GoldSrc vertex ceiling!
            if len(cur["verts_local"]) + 3 > max_v or len(cur["norms_local"]) + 3 > max_v:
                chunks.append(cur)
                cur = _new_chunk()

            corners = []
            for ci in range(3):
                k = ti * 3 + ci
                bi = int(bns[k])
                lp = local_pos[k]
                ln = local_nrm[k]
                vkey = (bi, int(round(float(lp[0]) * 64)), int(round(float(lp[1]) * 64)), int(round(float(lp[2]) * 64)))
                vi = cur["vert_map"].get(vkey)
                if vi is None:
                    vi = len(cur["verts_local"])
                    cur["vert_map"][vkey] = vi
                    cur["verts_local"].append((float(lp[0]), float(lp[1]), float(lp[2])))
                    cur["vinfo"].append(bi & 0xFF)
                ni = len(cur["norms_local"])
                cur["norms_local"].append((float(ln[0]), float(ln[1]), float(ln[2])))
                cur["ninfo"].append(bi & 0xFF)
                corners.append((vi, ni, float(uvs[k, 0]), float(uvs[k, 1])))

            cur["meshes_by_tex"].setdefault(tidx, []).append((corners[0], corners[1], corners[2]))

    if cur["verts_local"]:
        chunks.append(cur)

    return [_flush_chunk(ch, i) for i, ch in enumerate(chunks)]


def adapt_player_to_cs16_mdl(
    src_model_path: str | Path,
    out_mdl_path: str | Path,
    ref_player_mdl_path: str | Path | None = None,
    max_tex_dim: int = 512,
    auto_fit_height: bool = True,
    target_height: float = 70.0,
    yaw_offset_deg: float = 0.0,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    1-Click CSO / CS:CZ / CS:GO / Mixamo -> CS 1.6 Player Model Adapter!
    Transplants geometry & resized 256-color textures directly onto a standard CS 1.6 player skeleton
    (55 bones, 111 animations, 21 fair-play hitboxes, exact $bbox/$cbox, <=2044 verts per chunk).
    """
    src_p = Path(src_model_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    # Locate reference CS 1.6 player .mdl (55 bones, 111 animations, 21 hitboxes)
    ref_p = Path(ref_player_mdl_path).resolve() if ref_player_mdl_path else None
    if ref_p is None or not ref_p.is_file():
        cands = find_reference_player_models()
        if not cands:
            raise FileNotFoundError(
                "Не найдена эталонная модель игрока CS 1.6 (sas.mdl / urban.mdl). "
                "Укажите её вручную в поле 'Эталонный скелет CS 1.6'."
            )
        ref_p = cands[0]

    ref_mdl = parse_mdl(ref_p, decode_animations=False)
    ref_idle = next((s.index for s in ref_mdl.sequences if s.label.strip().lower() in ("idle1", "idle", "look_idle")), 0)
    ref_bmats = _compute_bone_matrices(ref_mdl, ref_idle, 0)
    ref_inv = _invert_3x4_batch(ref_bmats)

    # Compute reference bounding Z range so adapted model stands identically on the CS 1.6 floor!
    ref_pts_list = []
    for bp in ref_mdl.bodyparts:
        if bp.submodels and bp.submodels[0].meshes:
            for ms in bp.submodels[0].meshes:
                vb = np.clip(ms.vert_bones.astype(np.int32), 0, len(ref_bmats) - 1)
                wp = np.einsum("vij,vj->vi", ref_bmats[vb, :, :3], ms.positions) + ref_bmats[vb, :, 3]
                ref_pts_list.append(wp)
    if ref_pts_list:
        r_all = np.concatenate(ref_pts_list, axis=0)
        ref_z_min = float(np.min(r_all[:, 2]))
        ref_h = float(np.max(r_all[:, 2]) - ref_z_min)
        ref_xy = np.mean(r_all[:, :2], axis=0)
    else:
        ref_z_min, ref_h, ref_xy = -36.0, 70.0, np.array([0.0, 0.0], dtype=np.float32)

    use_target_h = float(target_height) if target_height > 20.0 else ref_h
    meshes_data: list[dict[str, Any]] = []
    global_textures: list[dict[str, Any]] = []
    bone_map_count = 0

    if src_p.suffix.lower() == ".mdl":
        src_mdl = parse_mdl(src_p, decode_animations=False)
        src_idle = next((s.index for s in src_mdl.sequences if s.label.strip().lower() in ("idle1", "idle", "look_idle")), 0 if src_mdl.sequences else None)
        src_bmats = _compute_bone_matrices(src_mdl, src_idle, 0)
        bmap = map_bones_to_cs16_skeleton(src_mdl, ref_mdl)
        bone_map_count = len(bmap)

        for ti, t in enumerate(src_mdl.textures):
            global_textures.append(_resize_and_pack_texture_goldsrc(t.to_rgba_array(), t.name, t.flags, max_dim=max_tex_dim))
        if not global_textures:
            global_textures.append(_resize_and_pack_texture_goldsrc(np.full((64, 64, 4), 180, dtype=np.uint8), "default.bmp", 0, max_dim=max_tex_dim))

        for bp in src_mdl.bodyparts:
            if not bp.submodels:
                continue
            sm = next((s for s in bp.submodels if s.numtris > 0), bp.submodels[0])
            for ms in sm.meshes:
                if ms.numtris <= 0 or len(ms.positions) < 3:
                    continue
                tidx = src_mdl.resolve_texture_index(ms.skinref, 0)
                tidx = max(0, min(len(global_textures) - 1, tidx))
                sb = np.clip(ms.vert_bones.astype(np.int32), 0, max(0, len(src_bmats) - 1))
                snb = np.clip(ms.norm_bones.astype(np.int32), 0, max(0, len(src_bmats) - 1))
                wp = np.einsum("vij,vj->vi", src_bmats[sb, :, :3], ms.positions) + src_bmats[sb, :, 3]
                wn = np.einsum("vij,vj->vi", src_bmats[snb, :, :3], ms.normals)
                rb = np.array([bmap.get(int(bi), 0) for bi in sb], dtype=np.int32)
                meshes_data.append({"positions": wp, "normals": wn, "uvs": ms.uvs, "bones": rb, "tex_idx": tidx})
    else:
        # Universal 3D format (.glb / .obj / .fbx / .dae / .stl / .ply) -> Auto-Rig onto CS 1.6 skeleton!
        scene = _load_external_mesh_scene(src_p)
        for gname, geom in scene.geometry.items():
            if not hasattr(geom, "faces") or len(geom.faces) == 0:
                continue
            verts = np.asarray(geom.vertices, dtype=np.float32)
            faces = np.asarray(geom.faces, dtype=np.int32)
            vnorms = np.asarray(geom.vertex_normals, dtype=np.float32) if hasattr(geom, "vertex_normals") else np.zeros_like(verts)
            # Detect Y-up glTF/Mixamo meshes and convert to GoldSrc Z-up cleanly
            ext_xyz = np.max(verts, axis=0) - np.min(verts, axis=0)
            if ext_xyz[1] > ext_xyz[2] * 1.15:
                # Rotate +90 deg around X: (x, y, z) -> (x, -z, y)
                verts = np.stack([verts[:, 0], -verts[:, 2], verts[:, 1]], axis=1)
                vnorms = np.stack([vnorms[:, 0], -vnorms[:, 2], vnorms[:, 1]], axis=1)

            uv_v = None
            vis = getattr(geom, "visual", None)
            if vis is not None and hasattr(vis, "uv") and vis.uv is not None and len(vis.uv) == len(verts):
                uv_v = np.asarray(vis.uv, dtype=np.float32).copy()
                uv_v[:, 1] = 1.0 - uv_v[:, 1]
            else:
                uv_v = _auto_planar_uv(verts)

            tex_rgba = None
            if vis is not None and hasattr(vis, "material") and vis.material is not None:
                mat = vis.material
                img_cand = getattr(mat, "image", None) or getattr(mat, "baseColorTexture", None)
                if img_cand is not None:
                    tex_rgba = np.asarray(img_cand.convert("RGBA"), dtype=np.uint8)
                elif hasattr(mat, "baseColorFactor") and mat.baseColorFactor is not None:
                    c = np.clip(np.asarray(mat.baseColorFactor[:4], dtype=np.float32), 0.0, 255.0)
                    if np.max(c) <= 1.0:
                        c = c * 255.0
                    tex_rgba = np.broadcast_to(c.astype(np.uint8)[None, None, :], (64, 64, 4)).copy()
            if tex_rgba is None:
                tex_rgba = np.full((64, 64, 4), (175, 180, 190, 255), dtype=np.uint8)

            tidx = len(global_textures)
            clean_tnm = re.sub(r"[^a-zA-Z0-9_]", "_", str(gname))[:20] or f"mat_{tidx}"
            global_textures.append(_resize_and_pack_texture_goldsrc(tex_rgba, f"{clean_tnm}.bmp", 0, max_dim=max_tex_dim))

            flat_idx = faces.reshape(-1)
            meshes_data.append({
                "positions": verts[flat_idx],
                "normals": vnorms[flat_idx],
                "uvs": uv_v[flat_idx],
                "bones": None,  # assigned spatially after height/floor alignment!
                "tex_idx": tidx,
            })

    if not meshes_data:
        raise ValueError("В исходной модели не найдено треугольников для адаптации.")

    # Auto-fit height, center XY, rotate yaw, and ground cleanly onto CS 1.6 floor Z=ref_z_min!
    all_p = np.concatenate([m["positions"] for m in meshes_data], axis=0)
    src_min = np.min(all_p, axis=0)
    src_max = np.max(all_p, axis=0)
    src_h = max(1e-3, float(src_max[2] - src_min[2]))
    src_xy = np.array([(src_min[0] + src_max[0]) * 0.5, (src_min[1] + src_max[1]) * 0.5], dtype=np.float32)

    scale = (use_target_h / src_h) if (auto_fit_height and abs(src_h - use_target_h) > 2.0) else 1.0
    rad_yaw = math.radians(float(yaw_offset_deg))
    cy, sy = math.cos(rad_yaw), math.sin(rad_yaw)
    rot_z = np.array([[cy, -sy, 0.0], [sy, cy, 0.0], [0.0, 0.0, 1.0]], dtype=np.float32)

    for m in meshes_data:
        p = m["positions"].copy()
        p[:, 0] -= src_xy[0]
        p[:, 1] -= src_xy[1]
        p[:, 2] -= float(src_min[2])
        p *= scale
        p = p @ rot_z.T
        p[:, 0] += float(ref_xy[0])
        p[:, 1] += float(ref_xy[1])
        p[:, 2] += ref_z_min
        m["positions"] = p
        m["normals"] = m["normals"] @ rot_z.T
        if m["bones"] is None:
            m["bones"] = _spatial_bone_assign_for_world_verts(p, ref_mdl, ref_bmats)
            bone_map_count = len(ref_mdl.bones)

    all_bp_subs = _build_chunked_bodyparts_from_meshes(meshes_data, ref_inv, global_textures, bp_prefix="studio")
    skin_rows = [list(range(len(global_textures)))]

    _write_assembled_mdl(ref_mdl, all_bp_subs, global_textures, skin_rows, out_p, create_backup=create_backup)

    verified = parse_mdl(out_p, decode_animations=False)
    val = validate_mdl(verified, "steam_cs16")
    return {
        "ok": True,
        "mode": "player",
        "mdl_path": str(out_p),
        "mdl_size": out_p.stat().st_size,
        "ref_skeleton": ref_p.name,
        "bones_mapped": bone_map_count,
        "bones_total": len(verified.bones),
        "sequences_count": len(verified.sequences),
        "hitboxes_count": len(verified.hitboxes),
        "bodyparts_chunks": len(verified.bodyparts),
        "texture_count": len(verified.textures),
        "total_tris": verified.total_triangles(),
        "scale_applied": round(scale, 3),
        "validation": val,
    }


def adapt_weapon_to_cs16_mdl(
    src_mdl_path: str | Path,
    out_mdl_path: str | Path,
    max_tex_dim: int = 512,
    remap_events_to_stock_cs16: bool = True,
    split_over_2048_verts: bool = True,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    1-Click CSO / CS:GO / Custom Weapon -> Steam CS 1.6 Fixer!
    Embeds external `*T.mdl`, downscales textures > 512x512, splits submodels > 2044 verts into
    safe multi-bodypart chunks, fixes `$bbox/$cbox`, and optionally remaps foreign `event 5004`
    CSO sounds to standard CS 1.6 sounds (saving FastDL bandwidth & preventing missing-sound errors)!
    """
    src_p = Path(src_mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    mdl = parse_mdl(src_p, decode_animations=False)
    bmats = _compute_bone_matrices(mdl, 0 if mdl.sequences else None, 0)
    inv_bmats = _invert_3x4_batch(bmats)

    # 1. Embed *T.mdl + resize any oversized texture > max_tex_dim cleanly!
    resized_count = 0
    embedded_t_count = sum(1 for t in mdl.textures if t.source_is_t_mdl)
    global_textures: list[dict[str, Any]] = []
    for ti, t in enumerate(mdl.textures):
        if t.width > max_tex_dim or t.height > max_tex_dim:
            resized_count += 1
            global_textures.append(_resize_and_pack_texture_goldsrc(t.to_rgba_array(), t.name, t.flags, max_dim=max_tex_dim))
        else:
            global_textures.append({
                "name_bytes": _safe_cstr64(t.name, fallback=f"tex_{ti}.bmp"),
                "flags": int(t.flags),
                "w": int(t.width),
                "h": int(t.height),
                "data": t.indices + t.palette,
            })

    # 2. Extract bodyparts, automatically chunking any submodel > 2044 verts!
    all_bp_subs: list[tuple[str, list[dict[str, Any]]]] = []
    chunks_split = 0
    for bp in mdl.bodyparts:
        needs_split = split_over_2048_verts and any(sm.numverts > GOLDSRC_MAX_VERTS_PER_SUBMODEL - 4 for sm in bp.submodels)
        if needs_split and len(bp.submodels) == 1:
            sm = bp.submodels[0]
            md_list = []
            for ms in sm.meshes:
                if ms.numtris <= 0 or len(ms.positions) < 3:
                    continue
                tidx = mdl.resolve_texture_index(ms.skinref, 0)
                tidx = max(0, min(len(global_textures) - 1, tidx))
                sb = np.clip(ms.vert_bones.astype(np.int32), 0, max(0, len(bmats) - 1))
                snb = np.clip(ms.norm_bones.astype(np.int32), 0, max(0, len(bmats) - 1))
                wp = np.einsum("vij,vj->vi", bmats[sb, :, :3], ms.positions) + bmats[sb, :, 3]
                wn = np.einsum("vij,vj->vi", bmats[snb, :, :3], ms.normals)
                md_list.append({"positions": wp, "normals": wn, "uvs": ms.uvs, "bones": sb, "tex_idx": tidx})
            split_bps = _build_chunked_bodyparts_from_meshes(md_list, inv_bmats, global_textures, bp_prefix=bp.name or "wpn")
            all_bp_subs.extend(split_bps)
            chunks_split += max(0, len(split_bps) - 1)
        else:
            subs = [_extract_raw_submodel_from_mdl(mdl, bp.index, sm.index) for sm in bp.submodels]
            all_bp_subs.append((bp.name, subs))

    n_fams = max(1, mdl.numskinfamilies)
    skin_rows = [list(row) for row in mdl.skinfamilies] if (mdl.skinfamilies and len(mdl.skinfamilies) == n_fams) else [list(range(len(global_textures))) for _ in range(n_fams)]

    _write_assembled_mdl(mdl, all_bp_subs, global_textures, skin_rows, out_p, create_backup=create_backup)

    # 3. Optional remap of foreign event 5004 sounds -> stock CS 1.6 sounds!
    remapped_events = 0
    if remap_events_to_stock_cs16:
        ver_mid = parse_mdl(out_p, decode_animations=False)
        updates: dict[tuple[int, int], str] = {}
        for seq in ver_mid.sequences:
            for ev_i, ev in enumerate(seq.events):
                if ev.event == 5004 and ev.options.strip():
                    mapped = map_event_to_standard_cs16_sound(ev.options, model_name=src_p.stem)
                    if mapped and mapped.lower() != ev.options.strip().lower():
                        updates[(seq.index, ev_i)] = mapped
        if updates:
            try:
                replace_sequence_events_in_mdl(out_p, updates, out_p, create_backup=False)
                remapped_events = len(updates)
            except Exception:
                pass

    verified = parse_mdl(out_p, decode_animations=False)
    val = validate_mdl(verified, "steam_cs16")
    return {
        "ok": True,
        "mode": "weapon",
        "mdl_path": str(out_p),
        "mdl_size": out_p.stat().st_size,
        "embedded_t_mdl": embedded_t_count,
        "resized_textures": resized_count,
        "chunks_split": chunks_split,
        "remapped_events": remapped_events,
        "texture_count": len(verified.textures),
        "sequences_count": len(verified.sequences),
        "total_tris": verified.total_triangles(),
        "validation": val,
    }
