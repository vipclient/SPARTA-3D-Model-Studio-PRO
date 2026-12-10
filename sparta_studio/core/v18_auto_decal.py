"""Smart Auto-Placement, Auto-Sizing & Direct Binary Curved HD Sticker Engine (v1.8.0).

Solves the #1 frustration of putting server ads/text/logos onto CS 1.6 models:
  1. 1-click Auto-Zones: Player Back, Player Chest, Back+Chest, Shoulders, Weapon Left/Right Sides.
     Automatically computes true torso/barrel axes in the active animation frame, centers on the
     flattest/widest surface panel, avoids hands/gloves/arms, and aims the camera straight at it.
  2. Auto-Size Estimator: measures the continuous local surface width/height around ANY clicked
     point and picks a proportional 3D width automatically.
  3. Direct Binary Curved HD Sticker (NO studiomdl.exe!): snaps a curved, per-vertex bone-skinned
     high-res sticker patch directly onto the active submodel inside any .mdl (including 15+ MB /
     75+ texture packs like cs-sparta_ct_1.mdl) in <0.5s with zero mirrored-UV or low-res blur!
"""

from __future__ import annotations

import hashlib
import math
import re
import struct
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from sparta_studio.app_info import STUDIO_NF_MASKED, atomic_write_bytes
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.paint_decal import _compute_smoothed_surface_frame
from sparta_studio.core.smd_qc import _compact_base_tail_for_transplant
from sparta_studio.core.team_recolor import quantize_to_goldsrc
from sparta_studio.core.v15_tools import is_hand_texture_name
from sparta_studio.core.v16_tools import clean_masked_png_to_goldsrc
from sparta_studio.core.v17_pack_editor import (
    GOLDSRC_MAX_VERTS_PER_SUBMODEL,
    _align4,
    _compute_bone_matrices,
    _extract_raw_submodel_from_mdl,
    _invert_3x4_batch,
    _safe_cstr64,
)
from sparta_studio.core.validator import validate_mdl


AUTO_DECAL_ZONES: dict[str, dict[str, str]] = {
    "player_back": {"label": "👕 На спину (авто)", "role": "player"},
    "player_chest": {"label": "🛡️ На грудь (авто)", "role": "player"},
    "player_shoulder_r": {"label": "💪 Прав. плечо", "role": "player"},
    "player_shoulder_l": {"label": "💪 Лев. плечо", "role": "player"},
    "weapon_side_left": {"label": "🔫 Бок оружия (к игроку)", "role": "weapon"},
    "weapon_side_right": {"label": "🔫 Внешн. бок оружия", "role": "weapon"},
}


def detect_decal_model_role(mdl: MdlModel) -> str:
    """Detect whether an MDL is a player character or a weapon/prop."""
    if len(mdl.sequences) >= 50:
        return "player"
    bnames = {b.name.strip().lower() for b in mdl.bones}
    if any("bip01 spine" in n or "bip01 pelvis" in n for n in bnames):
        return "player"
    return "weapon"


def build_projection_meshes_from_mdl(
    mdl: MdlModel,
    selected_body: list[int] | None = None,
    selected_skin: int = 0,
    seq_idx: int | None = None,
    frame_idx: int = 0,
) -> tuple[list[dict[str, Any]], np.ndarray]:
    """Headless helper building projection_meshes + bone_mats identical to GoldSrcGLViewport."""
    if seq_idx is None:
        seq_idx = next(
            (s.index for s in mdl.sequences if s.label.strip().lower() in ("idle1", "idle", "look_idle")),
            0 if mdl.sequences else None,
        )
    bmats = _compute_bone_matrices(mdl, seq_idx, frame_idx)
    n_b = max(1, len(bmats))
    out: list[dict[str, Any]] = []
    for bp in mdl.bodyparts:
        if not bp.submodels:
            continue
        if selected_body and bp.index < len(selected_body):
            sm_i = min(max(0, int(selected_body[bp.index])), len(bp.submodels) - 1)
        else:
            sm_i = 0
            if bp.submodels[0].numtris == 0:
                sm_i = next((s.index for s in bp.submodels if s.numtris > 0), 0)
        sm = bp.submodels[sm_i]
        for ms in sm.meshes:
            if ms.numtris <= 0 or len(ms.positions) < 3:
                continue
            tidx = mdl.resolve_texture_index(ms.skinref, selected_skin)
            if not (0 <= tidx < len(mdl.textures)):
                continue
            tex = mdl.textures[tidx]
            vb = np.clip(ms.vert_bones.astype(np.int32), 0, n_b - 1)
            nb = np.clip(ms.norm_bones.astype(np.int32), 0, n_b - 1)
            sp = np.einsum("vij,vj->vi", bmats[vb, :, :3], ms.positions) + bmats[vb, :, 3]
            sn = np.einsum("vij,vj->vi", bmats[nb, :, :3], ms.normals)
            out.append({
                "skinned_pos": np.ascontiguousarray(sp, dtype=np.float32),
                "skinned_norm": np.ascontiguousarray(sn, dtype=np.float32),
                "uvs": ms.uvs,
                "tex_idx": tidx,
                "tex_w": tex.width,
                "tex_h": tex.height,
                "tex_name": tex.name,
                "vert_bones": ms.vert_bones,
                "bodypart_idx": bp.index,
                "submodel_idx": sm.index,
            })
    return out, bmats


# ---------------------------------------------------------------------------
# Fast Vectorized Ray-Triangle Intersection
# ---------------------------------------------------------------------------

def _pack_raycast_pool(
    projection_meshes: list[dict[str, Any]],
    allowed_bones: set[int] | None = None,
    exclude_hand_textures: bool = False,
    only_tex_idx: int | None = None,
) -> dict[str, np.ndarray] | None:
    tri_pos_list = []
    tri_uv_list = []
    tri_bone_list = []
    tri_tex_list = []
    tri_bp_list = []
    tri_sm_list = []

    for pm in projection_meshes:
        tidx = int(pm["tex_idx"])
        if only_tex_idx is not None and tidx != only_tex_idx:
            continue
        tname = str(pm.get("tex_name", ""))
        if exclude_hand_textures and tname and is_hand_texture_name(tname):
            continue
        sp = pm.get("skinned_pos")
        uvs = pm.get("uvs")
        if sp is None or len(sp) < 3:
            continue
        n_tris = len(sp) // 3
        pts = sp[: n_tris * 3].reshape(n_tris, 3, 3).astype(np.float64)
        tuv = (
            uvs[: n_tris * 3].reshape(n_tris, 3, 2).astype(np.float64)
            if (uvs is not None and len(uvs) >= n_tris * 3)
            else np.full((n_tris, 3, 2), 0.5, dtype=np.float64)
        )
        vb = pm.get("vert_bones")
        if vb is not None and len(vb) >= n_tris * 3:
            tb = vb[: n_tris * 3].reshape(n_tris, 3).astype(np.int32)
        else:
            tb = np.zeros((n_tris, 3), dtype=np.int32)

        if allowed_bones is not None:
            # Keep triangles where at least 2 of 3 vertices belong to allowed_bones
            in_b = np.isin(tb, list(allowed_bones)).sum(axis=1) >= 2
            if not np.any(in_b):
                continue
            pts = pts[in_b]
            tuv = tuv[in_b]
            tb = tb[in_b]

        m = len(pts)
        tri_pos_list.append(pts)
        tri_uv_list.append(tuv)
        tri_bone_list.append(tb[:, 0])
        tri_tex_list.append(np.full((m,), tidx, dtype=np.int32))
        tri_bp_list.append(np.full((m,), int(pm.get("bodypart_idx", 0)), dtype=np.int32))
        tri_sm_list.append(np.full((m,), int(pm.get("submodel_idx", 0)), dtype=np.int32))

    if not tri_pos_list:
        return None

    pts_all = np.concatenate(tri_pos_list, axis=0)
    e1 = pts_all[:, 1] - pts_all[:, 0]
    e2 = pts_all[:, 2] - pts_all[:, 0]
    fn = np.cross(e1, e2)
    fn_len = np.linalg.norm(fn, axis=1)
    fn_u = np.where(fn_len[:, None] > 1e-8, fn / np.maximum(fn_len[:, None], 1e-8), np.array([[0.0, 0.0, 1.0]]))

    return {
        "v0": pts_all[:, 0],
        "e1": e1,
        "e2": e2,
        "fn_u": fn_u,
        "uvs": np.concatenate(tri_uv_list, axis=0),
        "bones": np.concatenate(tri_bone_list, axis=0),
        "tex_idx": np.concatenate(tri_tex_list, axis=0),
        "bp_idx": np.concatenate(tri_bp_list, axis=0),
        "sm_idx": np.concatenate(tri_sm_list, axis=0),
    }


def _raycast_pool(
    pool: dict[str, np.ndarray],
    ray_o: np.ndarray,
    ray_d: np.ndarray,
    require_front: bool = True,
) -> dict[str, Any] | None:
    """Closest ray-triangle intersection against prepacked pool."""
    rd = np.asarray(ray_d, dtype=np.float64).reshape(3)
    rd /= max(1e-9, float(np.linalg.norm(rd)))
    ro = np.asarray(ray_o, dtype=np.float64).reshape(3)

    v0 = pool["v0"]
    e1 = pool["e1"]
    e2 = pool["e2"]

    h_v = np.cross(rd[None, :], e2)
    a = np.einsum("ij,ij->i", e1, h_v)
    valid = np.abs(a) > 1e-7
    if not np.any(valid):
        return None
    f = np.where(valid, 1.0 / np.where(valid, a, 1.0), 0.0)
    s = ro[None, :] - v0
    u = f * np.einsum("ij,ij->i", s, h_v)
    valid &= (u >= -1e-4) & (u <= 1.0001)
    if not np.any(valid):
        return None
    q = np.cross(s, e1)
    v = f * np.einsum("ij,j->i", q, rd)
    valid &= (v >= -1e-4) & ((u + v) <= 1.0001)
    if not np.any(valid):
        return None
    t = f * np.einsum("ij,ij->i", e2, q)
    valid &= t > 1e-4
    if require_front:
        dots = np.einsum("ij,j->i", pool["fn_u"], -rd)
        front_valid = valid & (dots > 0.05)
        if np.any(front_valid):
            valid = front_valid
    if not np.any(valid):
        return None

    idxs = np.where(valid)[0]
    best = int(idxs[int(np.argmin(t[idxs]))])
    bt = float(t[best])
    bu = float(u[best])
    bv = float(v[best])
    bw = 1.0 - bu - bv
    pos = ro + rd * bt
    fn = pool["fn_u"][best].copy()
    if float(np.dot(fn, -rd)) < 0.0:
        fn = -fn
    uv = pool["uvs"][best, 0] * bw + pool["uvs"][best, 1] * bu + pool["uvs"][best, 2] * bv
    return {
        "t": bt,
        "world_pos": pos.astype(np.float32),
        "world_norm": fn.astype(np.float32),
        "uv": (float(uv[0]), float(uv[1])),
        "bone_idx": int(pool["bones"][best]),
        "tex_idx": int(pool["tex_idx"][best]),
        "bodypart_idx": int(pool["bp_idx"][best]),
        "submodel_idx": int(pool["sm_idx"][best]),
    }


# ---------------------------------------------------------------------------
# Auto-Size Estimator (Measures Clean Continuous Surface Span Around Any Point)
# ---------------------------------------------------------------------------

def estimate_auto_width_at_hit(
    projection_meshes: list[dict[str, Any]],
    hit_pos: np.ndarray | list[float],
    hit_norm: np.ndarray | list[float],
    r_axis: np.ndarray | list[float],
    u_axis: np.ndarray | list[float],
    stamp_aspect: float = 0.28,
    only_tex_idx: int | None = None,
    allowed_bones: set[int] | None = None,
    exclude_hand_textures: bool = False,
    max_probe: float = 16.0,
) -> dict[str, Any]:
    """
    Probe outward from `hit_pos` along ±r_axis and ±u_axis onto the surface to measure the exact
    usable flat/gently-curved panel width & height (stopping at silhouettes, sharp creases, or holes).
    Returns {"width_3d", "span_x", "span_y", "left_ext", "right_ext", "center_shift_x", "center_shift_y"}.
    """
    pool = _pack_raycast_pool(
        projection_meshes,
        allowed_bones=allowed_bones,
        exclude_hand_textures=exclude_hand_textures,
        only_tex_idx=only_tex_idx,
    )
    if pool is None:
        return {"width_3d": 10.0, "span_x": 12.0, "span_y": 8.0, "center_shift_x": 0.0, "center_shift_y": 0.0}

    hp = np.asarray(hit_pos, dtype=np.float64).reshape(3)
    hn = np.asarray(hit_norm, dtype=np.float64).reshape(3)
    hn /= max(1e-8, float(np.linalg.norm(hn)))
    ra = np.asarray(r_axis, dtype=np.float64).reshape(3)
    ra /= max(1e-8, float(np.linalg.norm(ra)))
    ua = np.asarray(u_axis, dtype=np.float64).reshape(3)
    ua /= max(1e-8, float(np.linalg.norm(ua)))

    def _march(axis_vec: np.ndarray, sign: float) -> float:
        step = max(0.35, max_probe / 22.0)
        cur_p = hp.copy()
        cur_n = hn.copy()
        traveled = 0.0
        for _ in range(22):
            probe_pt = cur_p + axis_vec * (sign * step)
            res = _raycast_pool(pool, probe_pt + cur_n * 5.0, -cur_n, require_front=True)
            if res is None:
                break
            hit_p = res["world_pos"].astype(np.float64)
            hit_n = res["world_norm"].astype(np.float64)
            depth_jump = abs(float(np.dot(hit_p - cur_p, cur_n)))
            # Stop at sharp drop-offs (>1.6u step) or steep angle turning >68 deg from center normal
            if depth_jump > max(1.6, step * 2.1):
                break
            if float(np.dot(hit_n, hn)) < 0.32:
                break
            traveled += step
            cur_p = hit_p
            cur_n = 0.7 * cur_n + 0.3 * hit_n
            cur_n /= max(1e-8, float(np.linalg.norm(cur_n)))
        return traveled

    right_ext = _march(ra, +1.0)
    left_ext = _march(ra, -1.0)
    up_ext = _march(ua, +1.0)
    down_ext = _march(ua, -1.0)

    span_x = max(2.0, left_ext + right_ext)
    span_y = max(1.5, up_ext + down_ext)
    aspect = max(0.10, min(2.0, float(stamp_aspect)))

    # Fit cleanly inside 74% of usable panel width AND 78% of usable panel height
    w_from_x = span_x * 0.74
    w_from_y = (span_y * 0.78) / aspect
    ideal_w = max(2.2, min(24.0, min(w_from_x, w_from_y)))

    return {
        "width_3d": round(float(ideal_w), 1),
        "span_x": round(float(span_x), 2),
        "span_y": round(float(span_y), 2),
        "left_ext": round(float(left_ext), 2),
        "right_ext": round(float(right_ext), 2),
        "center_shift_x": float((right_ext - left_ext) * 0.5),
        "center_shift_y": float((up_ext - down_ext) * 0.5),
    }


# ---------------------------------------------------------------------------
# 1-Click Auto-Zone Placement (Player Back/Chest/Shoulders + Weapon Sides)
# ---------------------------------------------------------------------------

def _find_bone_idx(mdl: MdlModel, patterns: tuple[str, ...]) -> int | None:
    for pat in patterns:
        for b in mdl.bones:
            if pat in b.name.strip().lower():
                return b.index
    return None


def find_auto_decal_zone(
    mdl: MdlModel,
    projection_meshes: list[dict[str, Any]],
    bone_mats: np.ndarray,
    zone_key: str = "auto_best",
    stamp_aspect: float = 0.28,
) -> dict[str, Any]:
    """
    Automatically find the cleanest, centered, straight, proportionally-sized decal placement
    for any CS 1.6 player or weapon zone!
    Returns dict with:
      hit_pos, hit_norm, cam_right, cam_up, cam_eye, width_3d,
      bone_idx, tex_idx, bodypart_idx, submodel_idx, uv, zone_key, zone_label.
    """
    if not projection_meshes:
        raise ValueError("Нет видимой 3D-геометрии для авто-размещения.")

    role = detect_decal_model_role(mdl)
    if zone_key == "auto_best":
        zone_key = "player_back" if role == "player" else "weapon_side_left"

    world_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)

    # ---------------- PLAYER ZONES (Back / Chest / Shoulders) ----------------
    if zone_key.startswith("player_"):
        n_b = len(bone_mats)
        b_sp1 = _find_bone_idx(mdl, ("bip01 spine1", "spine1"))
        b_sp2 = _find_bone_idx(mdl, ("bip01 spine2", "spine2"))
        b_sp3 = _find_bone_idx(mdl, ("bip01 spine3", "spine3"))
        b_sp0 = _find_bone_idx(mdl, ("bip01 spine", "spine"))
        b_pel = _find_bone_idx(mdl, ("bip01 pelvis", "pelvis"))
        b_lua = _find_bone_idx(mdl, ("bip01 l upperarm", "l upperarm", "upperarm_l"))
        b_rua = _find_bone_idx(mdl, ("bip01 r upperarm", "r upperarm", "upperarm_r"))
        b_head = _find_bone_idx(mdl, ("bip01 head", "head"))
        b_lhand = _find_bone_idx(mdl, ("bip01 l hand", "l hand"))
        b_rhand = _find_bone_idx(mdl, ("bip01 r hand", "r hand"))

        torso_bones = {i for i in (b_pel, b_sp0, b_sp1, b_sp2, b_sp3) if i is not None and 0 <= i < n_b}

        # Compute exact torso center & orientation in current animation pose
        pts_all = np.vstack([pm["skinned_pos"] for pm in projection_meshes if len(pm["skinned_pos"]) > 0])
        bbox_min = pts_all.min(axis=0).astype(np.float64)
        bbox_max = pts_all.max(axis=0).astype(np.float64)
        bbox_h = max(10.0, float(bbox_max[2] - bbox_min[2]))

        if b_sp2 is not None and b_sp3 is not None:
            torso_center = 0.45 * bone_mats[b_sp2, :, 3].astype(np.float64) + 0.55 * bone_mats[b_sp3, :, 3].astype(np.float64)
        elif b_sp2 is not None:
            torso_center = bone_mats[b_sp2, :, 3].astype(np.float64)
        elif b_sp1 is not None:
            torso_center = bone_mats[b_sp1, :, 3].astype(np.float64) + np.array([0.0, 0.0, 5.0])
        else:
            torso_center = np.array([
                0.5 * (bbox_min[0] + bbox_max[0]),
                0.5 * (bbox_min[1] + bbox_max[1]),
                bbox_min[2] + bbox_h * 0.68,
            ], dtype=np.float64)

        torso_width_hint = 13.5
        if b_lua is not None and b_rua is not None:
            p_l = bone_mats[b_lua, :, 3].astype(np.float64)
            p_r = bone_mats[b_rua, :, 3].astype(np.float64)
            sh_vec = p_l - p_r
            sh_horiz = np.array([sh_vec[0], sh_vec[1], 0.0], dtype=np.float64)
            sh_len = float(np.linalg.norm(sh_horiz))
            if sh_len > 1.5:
                torso_width_hint = sh_len
                sh_u = sh_horiz / sh_len
                chest_fwd = np.cross(sh_u, world_up)
                chest_fwd /= max(1e-8, float(np.linalg.norm(chest_fwd)))
                # Sanity check chest forward direction against hands / head offset (immune to mirrored rigs!)
                fwd_refs = [bone_mats[bi, :, 3].astype(np.float64) for bi in (b_lhand, b_rhand, b_head) if bi is not None]
                if fwd_refs:
                    ref_avg = np.mean(fwd_refs, axis=0) - torso_center
                    if float(np.dot(ref_avg[:2], chest_fwd[:2])) < -1.0:
                        chest_fwd = -chest_fwd
            else:
                chest_fwd = np.array([1.0, 0.0, 0.0], dtype=np.float64)
                sh_u = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        else:
            chest_fwd = np.array([1.0, 0.0, 0.0], dtype=np.float64)
            sh_u = np.array([0.0, 1.0, 0.0], dtype=np.float64)

        if zone_key == "player_back":
            out_dir = -chest_fwd
            target_bones = torso_bones if torso_bones else None
            probe_center = torso_center.copy()
            probe_w_cap = torso_width_hint * 0.78
            max_w_cap = 15.5
        elif zone_key == "player_chest":
            out_dir = chest_fwd
            target_bones = torso_bones if torso_bones else None
            # Mid-chest (Spine2) sits cleanly below raised gun-holding arms in idle1!
            if b_sp2 is not None and b_sp1 is not None:
                probe_center = 0.72 * bone_mats[b_sp2, :, 3].astype(np.float64) + 0.28 * bone_mats[b_sp1, :, 3].astype(np.float64)
            elif b_sp2 is not None:
                probe_center = bone_mats[b_sp2, :, 3].astype(np.float64)
            else:
                probe_center = torso_center - world_up * 2.5
            probe_w_cap = torso_width_hint * 0.64
            max_w_cap = 12.5
        elif zone_key == "player_shoulder_r":
            out_dir = -sh_u
            target_bones = {b_rua} if b_rua is not None else None
            probe_center = bone_mats[b_rua, :, 3].astype(np.float64) if b_rua is not None else torso_center - sh_u * 6.5
            probe_w_cap = 6.5
            max_w_cap = 6.5
        else:  # player_shoulder_l
            out_dir = sh_u
            target_bones = {b_lua} if b_lua is not None else None
            probe_center = bone_mats[b_lua, :, 3].astype(np.float64) if b_lua is not None else torso_center + sh_u * 6.5
            probe_w_cap = 6.5
            max_w_cap = 6.5

        # Prefer torso-only pool first so arms/gun in front of chest NEVER block the chest ray!
        pool = _pack_raycast_pool(projection_meshes, allowed_bones=target_bones)
        if pool is None:
            pool = _pack_raycast_pool(projection_meshes)
        if pool is None:
            raise ValueError("Не удалось найти поверхность модели в выбранной зоне.")

        # Lateral & up axes for probing
        right_dir = np.cross(world_up, out_dir)
        right_dir /= max(1e-8, float(np.linalg.norm(right_dir)))

        # Probe central vertical strip first (preferring unoccluded spots visible in current pose!)
        full_vis_pool = _pack_raycast_pool(projection_meshes)
        best_hit = None
        fallback_hit = None
        dz_order = (-0.5, -2.0, 1.0, -3.5, 2.5) if zone_key == "player_chest" else (0.5, 2.0, -1.5, 3.5, -3.5)
        for dz in dz_order:
            for dx in (0.0, 1.0, -1.0, 2.2, -2.2):
                origin = probe_center + right_dir * dx + world_up * dz + out_dir * 32.0
                h = _raycast_pool(pool, origin, -out_dir, require_front=True)
                if h is None:
                    continue
                if fallback_hit is None:
                    fallback_hit = h
                # Verify spot isn't hidden behind a raised forearm/hand
                occluded = False
                if full_vis_pool is not None:
                    hf = _raycast_pool(full_vis_pool, origin, -out_dir, require_front=True)
                    if hf is not None and hf["t"] + 0.6 < h["t"]:
                        occluded = True
                if not occluded:
                    best_hit = h
                    break
            if best_hit is not None:
                break
        if best_hit is None:
            best_hit = fallback_hit

        if best_hit is None:
            # Fallback to full-model pool if bone naming was non-standard
            full_pool = _pack_raycast_pool(projection_meshes)
            if full_pool is not None:
                best_hit = _raycast_pool(full_pool, probe_center + out_dir * 32.0, -out_dir, require_front=True)
                pool = full_pool
        if best_hit is None:
            raise ValueError("Не удалось найти поверхность модели в этой зоне.")

        # Measure symmetric span and auto-recenter horizontally onto exact center of back/chest!
        cam_right = right_dir.astype(np.float32)
        cam_up = world_up.astype(np.float32)
        cam_eye = (best_hit["world_pos"].astype(np.float64) + out_dir * 45.0).astype(np.float32)

        span_info = estimate_auto_width_at_hit(
            projection_meshes,
            best_hit["world_pos"],
            out_dir,
            cam_right,
            cam_up,
            stamp_aspect=stamp_aspect,
            allowed_bones=target_bones,
            max_probe=max(8.0, probe_w_cap),
        )
        # Snap horizontally toward true center of the detected torso panel
        if abs(span_info["center_shift_x"]) > 0.4 and abs(span_info["center_shift_x"]) < 6.0:
            re_org = best_hit["world_pos"].astype(np.float64) + right_dir * span_info["center_shift_x"] + out_dir * 20.0
            re_hit = _raycast_pool(pool, re_org, -out_dir, require_front=True)
            if re_hit is not None:
                best_hit = re_hit
                cam_eye = (best_hit["world_pos"].astype(np.float64) + out_dir * 45.0).astype(np.float32)

        auto_w = min(max_w_cap, max(3.5, min(span_info["width_3d"], probe_w_cap)))
        return {
            "hit_pos": best_hit["world_pos"],
            "hit_norm": out_dir.astype(np.float32),  # clean torso axis -> smooth_normal refines gently without skew!
            "cam_right": cam_right,
            "cam_up": cam_up,
            "cam_eye": cam_eye,
            "width_3d": round(float(auto_w), 1),
            "bone_idx": best_hit["bone_idx"],
            "tex_idx": best_hit["tex_idx"],
            "bodypart_idx": best_hit["bodypart_idx"],
            "submodel_idx": best_hit["submodel_idx"],
            "uv": best_hit["uv"],
            "zone_key": zone_key,
            "zone_label": AUTO_DECAL_ZONES.get(zone_key, {}).get("label", zone_key),
        }

    # ---------------- WEAPON / PROP ZONES (Left & Right Sides Along Barrel) ----------------
    pool = _pack_raycast_pool(projection_meshes, exclude_hand_textures=True)
    if pool is None:
        pool = _pack_raycast_pool(projection_meshes, exclude_hand_textures=False)
    if pool is None:
        raise ValueError("Нет видимой геометрии оружия для авто-размещения.")

    w_verts = pool["v0"]
    mean_v = w_verts.mean(axis=0)
    centered = w_verts - mean_v
    cov = (centered.T @ centered) / max(1.0, float(len(centered)))
    eigvals, eigvecs = np.linalg.eigh(cov)
    # Principal axis = barrel / blade length axis
    barrel_axis = eigvecs[:, int(np.argmax(eigvals))].astype(np.float64)
    barrel_axis /= max(1e-8, float(np.linalg.norm(barrel_axis)))
    # Orient barrel axis consistently (+X forward on CS 1.6 weapons)
    if abs(barrel_axis[0]) >= abs(barrel_axis[1]) and barrel_axis[0] < 0.0:
        barrel_axis = -barrel_axis
    elif abs(barrel_axis[1]) > abs(barrel_axis[0]) and barrel_axis[1] < 0.0:
        barrel_axis = -barrel_axis

    v_up = world_up - float(np.dot(world_up, barrel_axis)) * barrel_axis
    if float(np.linalg.norm(v_up)) < 1e-4:
        v_up = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    v_up /= max(1e-8, float(np.linalg.norm(v_up)))

    # Side normal perpendicular to barrel & up (+Y in HL1 viewmodels = left side facing player!)
    side_left = np.cross(v_up, barrel_axis)
    side_left /= max(1e-8, float(np.linalg.norm(side_left)))
    if side_left[1] < 0.0:
        side_left = -side_left

    out_dir = side_left if zone_key == "weapon_side_left" else -side_left
    # Text left-to-right axis when looking directly at `out_dir` with `v_up` up:
    text_right = np.cross(v_up, out_dir)
    text_right /= max(1e-8, float(np.linalg.norm(text_right)))

    # Project weapon vertices onto (barrel_axis, v_up) to probe candidate stations along receiver body
    proj_l = centered @ barrel_axis
    proj_u = centered @ v_up
    l_min, l_max = float(np.percentile(proj_l, 5)), float(np.percentile(proj_l, 95))
    u_min, u_max = float(np.percentile(proj_u, 15)), float(np.percentile(proj_u, 85))
    body_len = max(4.0, l_max - l_min)

    # Also pack full pool (including hands) so we avoid placing anywhere a glove/hand overlaps the text!
    full_pool = _pack_raycast_pool(projection_meshes, exclude_hand_textures=False)

    best_score = -1.0
    best_hit = None
    best_span = None

    for frac_l in (0.24, 0.30, 0.36, 0.44, 0.52, 0.60, 0.68):
        ll = l_min + body_len * frac_l
        for frac_u in (0.56, 0.68, 0.44):
            uu = u_min + (u_max - u_min) * frac_u
            pt = mean_v + barrel_axis * ll + v_up * uu
            h = _raycast_pool(pool, pt + out_dir * 25.0, -out_dir, require_front=True)
            if h is None:
                continue
            align_dot = float(np.dot(h["world_norm"].astype(np.float64), out_dir))
            if align_dot < 0.45:
                continue
            sp_i = estimate_auto_width_at_hit(
                projection_meshes,
                h["world_pos"],
                out_dir,
                text_right,
                v_up,
                stamp_aspect=stamp_aspect,
                exclude_hand_textures=True,
                max_probe=min(10.0, body_len * 0.34),
            )
            # Check hand/glove occlusion at 5 points across the full width of the candidate sticker!
            occ_hits = 0
            if full_pool is not None:
                half_chk = min(3.4, sp_i["width_3d"] * 0.48)
                for mul_x in (-1.0, -0.5, 0.0, 0.5, 1.0):
                    chk_p = h["world_pos"].astype(np.float64) + text_right * (mul_x * half_chk)
                    hw = _raycast_pool(pool, chk_p + out_dir * 25.0, -out_dir, require_front=True)
                    hf = _raycast_pool(full_pool, chk_p + out_dir * 25.0, -out_dir, require_front=True)
                    if hf is not None and (hw is None or hf["t"] + 0.25 < hw["t"]):
                        occ_hits += 1
            # Strongly prefer 100% unoccluded, wide, flat receiver panels clearly visible to the player!
            occ_mul = 1.0 if occ_hits == 0 else (0.28 if occ_hits == 1 else 0.08)
            score = sp_i["width_3d"] * (0.55 + 0.45 * align_dot) * (1.0 - 0.16 * abs(frac_l - 0.36)) * occ_mul
            if score > best_score:
                best_score = score
                best_hit = h
                best_span = sp_i

    if best_hit is None:
        # Fallback: direct ray toward centroid
        best_hit = _raycast_pool(pool, mean_v + out_dir * 25.0, -out_dir, require_front=True)
        if best_hit is None:
            raise ValueError("Не удалось найти боковую поверхность оружия.")
        best_span = {"width_3d": max(3.5, min(8.5, body_len * 0.28)), "center_shift_x": 0.0}

    auto_w = max(2.8, min(9.2, body_len * 0.32, float(best_span["width_3d"])))
    cam_eye = (best_hit["world_pos"].astype(np.float64) + out_dir * 26.0).astype(np.float32)

    return {
        "hit_pos": best_hit["world_pos"],
        "hit_norm": out_dir.astype(np.float32),
        "cam_right": text_right.astype(np.float32),
        "cam_up": v_up.astype(np.float32),
        "cam_eye": cam_eye,
        "width_3d": round(float(auto_w), 1),
        "bone_idx": best_hit["bone_idx"],
        "tex_idx": best_hit["tex_idx"],
        "bodypart_idx": best_hit["bodypart_idx"],
        "submodel_idx": best_hit["submodel_idx"],
        "uv": best_hit["uv"],
        "zone_key": zone_key,
        "zone_label": AUTO_DECAL_ZONES.get(zone_key, {}).get("label", zone_key),
    }


# ---------------------------------------------------------------------------
# Direct Binary Curved HD Surface-Hugging Sticker Engine (ZERO studiomdl.exe!)
# ---------------------------------------------------------------------------

def _build_curved_sticker_patch(
    projection_meshes: list[dict[str, Any]],
    bone_mats: np.ndarray,
    stamp_rgba: Image.Image,
    hit_pos: np.ndarray,
    hit_norm: np.ndarray,
    cam_right: np.ndarray,
    cam_up: np.ndarray,
    cam_eye: np.ndarray | None,
    width_3d: float,
    rotation_deg: float,
    fallback_bone: int,
    max_new_verts: int,
    masked: bool = True,
    lift_units: float = 0.42,
    auto_level: bool = True,
) -> dict[str, Any]:
    """
    Build a smooth, curved, ray-snapped, per-vertex bone-skinned HD sticker mesh + crisp GoldSrc
    256-color texture (without #0000FF blue halo on masked edges!).
    """
    hp = np.asarray(hit_pos, dtype=np.float32).reshape(3)
    r_axis, u_axis, hn, rad_x, rad_y = _compute_smoothed_surface_frame(
        projection_meshes,
        hp,
        np.asarray(hit_norm, dtype=np.float32).reshape(3),
        np.asarray(cam_right, dtype=np.float32).reshape(3),
        np.asarray(cam_up, dtype=np.float32).reshape(3),
        np.asarray(cam_eye, dtype=np.float32).reshape(3) if cam_eye is not None else None,
        width_3d=width_3d,
        rotation_deg=rotation_deg,
        smooth_normal=True,
        auto_level=auto_level,
    )

    # Crisp dedicated GoldSrc BMP dimensions (multiple of 8, up to 256px wide for razor-sharp text)
    sw, sh = max(8, stamp_rgba.width), max(8, stamp_rgba.height)
    aspect = float(sh) / float(sw)
    bw = 256 if sw >= 140 else max(64, ((sw + 7) // 8) * 8)
    bh = max(32, min(256, int(round((bw * aspect) / 8.0)) * 8))

    resized = stamp_rgba.convert("RGBA").resize((bw, bh), Image.Resampling.LANCZOS)
    if masked:
        # Clean v1.6 defringed {masked} conversion -> ZERO blue #0000FF edge halo!
        cleaned = clean_masked_png_to_goldsrc(
            np.asarray(resized, dtype=np.uint8),
            alpha_threshold=115,
            defringe_px=2,
            dither=False,
        )
        tex_indices = cleaned["indices"]
        tex_palette = cleaned["palette"]
        tex_flags = STUDIO_NF_MASKED
    else:
        # Fast high-quality 256-color GoldSrc quantization (~20ms vs slow iterative k-means)
        q_im = resized.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        tex_indices = q_im.tobytes()
        pal_l = list(q_im.getpalette() or [0] * 768)[:768]
        if len(pal_l) < 768:
            pal_l.extend([0] * (768 - len(pal_l)))
        tex_palette = bytes(pal_l)
        tex_flags = 0

    # Adapt grid resolution cleanly to stay safely within GoldSrc <= 2048 vertex ceiling
    if max_new_verts >= 35:
        nx_g, ny_g = 7, 5
    elif max_new_verts >= 21:
        nx_g, ny_g = 7, 3
    elif max_new_verts >= 15:
        nx_g, ny_g = 5, 3
    elif max_new_verts >= 9:
        nx_g, ny_g = 3, 3
    elif max_new_verts >= 6:
        nx_g, ny_g = 3, 2
    elif max_new_verts >= 4:
        nx_g, ny_g = 2, 2
    else:
        raise ValueError("Сабмодель уже у предела 2048 вершин — сначала слегка сожмите полигоны (Poly).")

    half_w = max(0.5, float(width_3d)) * 0.5
    half_h = half_w * (float(bh) / float(bw))

    pool = _pack_raycast_pool(projection_meshes)
    p_inv = _invert_3x4_batch(bone_mats)
    n_b = len(bone_mats)
    fb = max(0, min(n_b - 1, int(fallback_bone)))

    # First snap center to guarantee exact depth baseline
    c_hit = _raycast_pool(pool, hp.astype(np.float64) + hn.astype(np.float64) * 5.0, -hn.astype(np.float64), require_front=True) if pool else None
    center_w = c_hit["world_pos"].astype(np.float64) if c_hit is not None else hp.astype(np.float64)
    if c_hit is not None:
        fb = max(0, min(n_b - 1, int(c_hit["bone_idx"])))

    grid_w = np.zeros((ny_g, nx_g, 3), dtype=np.float64)
    grid_n = np.zeros((ny_g, nx_g, 3), dtype=np.float64)
    grid_b = np.full((ny_g, nx_g), fb, dtype=np.int32)
    grid_snapped = np.zeros((ny_g, nx_g), dtype=bool)
    grid_uv = np.zeros((ny_g, nx_g, 2), dtype=np.float32)

    ra64 = r_axis.astype(np.float64)
    ua64 = u_axis.astype(np.float64)
    hn64 = hn.astype(np.float64)

    for iy in range(ny_g):
        fv = iy / float(ny_g - 1)  # 0 (top) .. 1 (bottom)
        arc_y = (0.5 - fv) * (2.0 * half_h)
        for ix in range(nx_g):
            fu = ix / float(nx_g - 1)  # 0 (left) .. 1 (right)
            arc_x = (fu - 0.5) * (2.0 * half_w)
            grid_uv[iy, ix] = (fu, fv)

            # Place probe point along estimated curved cylinder/sphere for accurate radial snapping!
            if rad_x is not None and rad_x > half_w * 0.65:
                ang_x = max(-1.15, min(1.15, arc_x / rad_x))
                off_x = rad_x * math.sin(ang_x)
                off_zx = rad_x * (math.cos(ang_x) - 1.0)
                ray_n = hn64 * math.cos(ang_x) + ra64 * math.sin(ang_x)
            else:
                off_x = arc_x
                off_zx = 0.0
                ray_n = hn64.copy()

            if rad_y is not None and rad_y > half_h * 0.65:
                ang_y = max(-1.0, min(1.0, arc_y / rad_y))
                off_y = rad_y * math.sin(ang_y)
                off_zy = rad_y * (math.cos(ang_y) - 1.0)
            else:
                off_y = arc_y
                off_zy = 0.0

            ray_n /= max(1e-8, float(np.linalg.norm(ray_n)))
            base_pt = center_w + ra64 * off_x + ua64 * off_y + hn64 * (off_zx + off_zy)

            hit = _raycast_pool(pool, base_pt + ray_n * 5.5, -ray_n, require_front=True) if pool else None
            if hit is not None:
                h_p = hit["world_pos"].astype(np.float64)
                h_n = hit["world_norm"].astype(np.float64)
                # Guard against jumping onto a distant arm/leg behind the silhouette
                if abs(float(np.dot(h_p - base_pt, ray_n))) <= max(3.5, half_w * 0.55) and float(np.dot(h_n, hn64)) >= 0.15:
                    n_blend = 0.65 * h_n + 0.35 * ray_n
                    n_blend /= max(1e-8, float(np.linalg.norm(n_blend)))
                    grid_w[iy, ix] = h_p + n_blend * float(lift_units)
                    grid_n[iy, ix] = n_blend
                    grid_b[iy, ix] = max(0, min(n_b - 1, int(hit["bone_idx"])))
                    grid_snapped[iy, ix] = True
                    continue

            grid_w[iy, ix] = base_pt + ray_n * float(lift_units)
            grid_n[iy, ix] = ray_n

    # Smooth any unsnapped outer corner smoothly toward its snapped neighbor's depth & bone
    for iy in range(ny_g):
        for ix in range(nx_g):
            if grid_snapped[iy, ix]:
                continue
            neigh_d = []
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                ny2, nx2 = iy + dy, ix + dx
                if 0 <= ny2 < ny_g and 0 <= nx2 < nx_g and grid_snapped[ny2, nx2]:
                    neigh_d.append((grid_w[ny2, nx2], grid_b[ny2, nx2]))
            if neigh_d:
                avg_n = np.mean([p for p, _ in neigh_d], axis=0)
                cur_z = float(np.dot(grid_w[iy, ix] - avg_n, hn64))
                grid_w[iy, ix] -= hn64 * cur_z
                grid_b[iy, ix] = neigh_d[0][1]

    # Convert grid vertices & normals into each vertex's own bone-local coordinate space!
    verts_local = []
    vinfo = []
    norms_local = []
    ninfo = []
    for iy in range(ny_g):
        for ix in range(nx_g):
            b = int(grid_b[iy, ix])
            pw = grid_w[iy, ix].astype(np.float32)
            nw = grid_n[iy, ix].astype(np.float32)
            pl = (p_inv[b, :, :3] @ pw) + p_inv[b, :, 3]
            nl = p_inv[b, :, :3] @ nw
            nl /= max(1e-6, float(np.linalg.norm(nl)))
            verts_local.append(pl)
            vinfo.append(b)
            norms_local.append(nl)
            ninfo.append(b)

    # Build quad-grid triangles with outward-facing winding (matching GoldSrc cmd=+3 -> (c0, c2, c1))
    tris: list[tuple[int, int, int]] = []
    for iy in range(ny_g - 1):
        for ix in range(nx_g - 1):
            i00 = iy * nx_g + ix
            i10 = iy * nx_g + (ix + 1)
            i01 = (iy + 1) * nx_g + ix
            i11 = (iy + 1) * nx_g + (ix + 1)
            # Check outward orientation in world space once to guarantee front-facing normals!
            e1 = grid_w[iy + 1, ix] - grid_w[iy, ix]
            e2 = grid_w[iy, ix + 1] - grid_w[iy, ix]
            if float(np.dot(np.cross(e1, e2), hn64)) >= 0.0:
                tris.append((i00, i01, i10))
                tris.append((i10, i01, i11))
            else:
                tris.append((i00, i10, i01))
                tris.append((i10, i11, i01))

    return {
        "verts_local": np.asarray(verts_local, dtype="<f4"),
        "vinfo": bytes(vinfo),
        "norms_local": np.asarray(norms_local, dtype="<f4"),
        "ninfo": bytes(ninfo),
        "uvs": grid_uv.reshape(-1, 2),
        "tris": tris,
        "tex_w": bw,
        "tex_h": bh,
        "tex_indices": tex_indices,
        "tex_palette": tex_palette,
        "tex_flags": tex_flags,
        "masked": masked,
    }


def attach_hd_stickers_binary_mdl(
    mdl_path: str | Path,
    stickers: list[dict[str, Any]],
    out_mdl_path: str | Path,
    seq_idx: int | None = None,
    frame_idx: int = 0,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    Attach one or more curved, surface-hugging, bone-skinned HD 3D stickers DIRECTLY inside any
    GoldSrc .mdl binary (including 15+ MB / 75+ texture multi-skin packs) without studiomdl.exe!

    Each item in `stickers` contains:
      - stamp_rgba: PIL.Image (RGBA)
      - hit_pos, hit_norm, cam_right, cam_up, cam_eye
      - width_3d: float, rotation_deg: float, masked: bool
      - bone_idx: int, bodypart_idx: int, submodel_idx: int
      - (optional) projection_meshes, bone_mats, auto_level
    """
    src_p = Path(mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    if not stickers:
        raise ValueError("Список HD-наклеек пуст.")

    mdl = parse_mdl(src_p, decode_animations=False)
    if not mdl.bodyparts:
        raise ValueError("В модели нет bodyparts.")

    # Extract all existing bodyparts/submodels bit-for-bit
    all_bp_subs: list[tuple[str, list[dict[str, Any]]]] = []
    for bp in mdl.bodyparts:
        subs = [_extract_raw_submodel_from_mdl(mdl, bp.index, sm.index) for sm in bp.submodels]
        all_bp_subs.append((bp.name, subs))

    # Build global texture list preserving ALL existing textures & skinfamilies cleanly
    global_textures: list[dict[str, Any]] = []
    used_names: set[str] = set()
    for ti, t in enumerate(mdl.textures):
        used_names.add(t.name.strip().lower())
        global_textures.append({
            "name_bytes": _safe_cstr64(t.name, fallback=f"tex_{ti}.bmp"),
            "flags": int(t.flags),
            "w": int(t.width),
            "h": int(t.height),
            "data": t.indices + t.palette,
        })

    n_fams = max(1, mdl.numskinfamilies)
    if mdl.skinfamilies and len(mdl.skinfamilies) == n_fams:
        skin_rows = [list(row) for row in mdl.skinfamilies]
    else:
        skin_rows = [list(range(len(global_textures))) for _ in range(n_fams)]

    def _next_sticker_name(is_masked: bool) -> str:
        prefix = "{" if is_masked else ""
        n = 1
        while True:
            cand = f"{prefix}sparta_ad_{n:02d}.bmp"
            if cand.lower() not in used_names:
                used_names.add(cand.lower())
                return cand
            n += 1

    # Cache projection meshes per (selected_body) if caller didn't pass them
    fallback_bmats = _compute_bone_matrices(mdl, seq_idx, frame_idx)
    added_tris_total = 0
    added_verts_total = 0

    for st in stickers:
        bp_i = max(0, min(len(all_bp_subs) - 1, int(st.get("bodypart_idx", 0))))
        bp_subs = all_bp_subs[bp_i][1]
        sm_i = max(0, min(len(bp_subs) - 1, int(st.get("submodel_idx", 0))))
        sub = bp_subs[sm_i]
        if sub.get("is_blank"):
            # Fall back to first non-blank submodel in bodypart
            non_b = next((idx for idx, s in enumerate(bp_subs) if not s.get("is_blank")), None)
            if non_b is None:
                raise ValueError("Нельзя приклеить HD-стикер к пустому слоту (blank).")
            sm_i = non_b
            sub = bp_subs[sm_i]

        bmats = st.get("bone_mats")
        if bmats is None:
            bmats = fallback_bmats
        pmeshes = st.get("projection_meshes")
        if not pmeshes:
            sel_body = [0] * len(mdl.bodyparts)
            sel_body[bp_i] = sm_i
            pmeshes, bmats = build_projection_meshes_from_mdl(mdl, selected_body=sel_body, seq_idx=seq_idx, frame_idx=frame_idx)

        room_v = max(0, GOLDSRC_MAX_VERTS_PER_SUBMODEL - 4 - int(sub["nverts"]))
        room_n = max(0, GOLDSRC_MAX_VERTS_PER_SUBMODEL - 4 - int(sub["nnorms"]))
        patch = _build_curved_sticker_patch(
            projection_meshes=pmeshes,
            bone_mats=bmats,
            stamp_rgba=st["stamp_rgba"],
            hit_pos=st["hit_pos"],
            hit_norm=st["hit_norm"],
            cam_right=st["cam_right"],
            cam_up=st["cam_up"],
            cam_eye=st.get("cam_eye"),
            width_3d=float(st.get("width_3d", 10.0)),
            rotation_deg=float(st.get("rotation_deg", 0.0)),
            fallback_bone=int(st.get("bone_idx", 0)),
            max_new_verts=min(room_v, room_n),
            masked=bool(st.get("masked", True)),
            lift_units=float(st.get("lift_units", 0.42)),
            auto_level=bool(st.get("auto_level", True)),
        )

        # Register dedicated sticker texture in global table + all skinfamily rows
        tex_idx = len(global_textures)
        tname = _next_sticker_name(patch["masked"])
        global_textures.append({
            "name_bytes": _safe_cstr64(tname, fallback=f"ad_{tex_idx}.bmp"),
            "flags": int(patch["tex_flags"]),
            "w": int(patch["tex_w"]),
            "h": int(patch["tex_h"]),
            "data": patch["tex_indices"] + patch["tex_palette"],
        })
        new_skinref = len(skin_rows[0])
        for row in skin_rows:
            row.append(tex_idx)

        # Append vertices & normals to target submodel
        v_base = int(sub["nverts"])
        n_base = int(sub["nnorms"])
        n_new = len(patch["verts_local"])

        sub["vinfo"] = sub["vinfo"] + patch["vinfo"]
        sub["verts"] = sub["verts"] + patch["verts_local"].tobytes()
        sub["nverts"] = v_base + n_new
        sub["ninfo"] = sub["ninfo"] + patch["ninfo"]
        sub["norms"] = sub["norms"] + patch["norms_local"].tobytes()
        sub["nnorms"] = n_base + n_new

        # Encode GoldSrc tristrip cmd=+3 with (c0, c2, c1) exact parity
        tw = float(patch["tex_w"])
        th = float(patch["tex_h"])
        uvs = patch["uvs"]
        tbuf = bytearray()
        for c0, c1, c2 in patch["tris"]:
            tbuf.extend(struct.pack("<h", 3))
            for c in (c0, c2, c1):
                vi = v_base + c
                ni = n_base + c
                s = max(-32768, min(32767, int(round(float(uvs[c, 0]) * tw))))
                t = max(-32768, min(32767, int(round(float(uvs[c, 1]) * th))))
                tbuf.extend(struct.pack("<HHhh", vi, ni, s, t))
        tbuf.extend(struct.pack("<h", 0))

        sub["meshes"].append({
            "ntris": len(patch["tris"]),
            "tricmds": bytes(tbuf),
            "orig_skinref": new_skinref,
            "nnorms": n_new,
            "normidx": 0,
            "source_kind": "pack",
        })
        added_tris_total += len(patch["tris"])
        added_verts_total += n_new

    # Assemble updated MDL binary cleanly (zero studiomdl.exe!)
    buf = bytearray(mdl.raw_bytes)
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
    buf[8:72] = _safe_cstr64(out_p.name, fallback="model.mdl")

    atomic_write_bytes(out_p, bytes(buf), create_backup=create_backup)

    verified = parse_mdl(out_p, decode_animations=False)
    val = validate_mdl(verified, "steam_cs16")
    return {
        "ok": True,
        "mdl_path": str(out_p),
        "mdl_size": out_p.stat().st_size,
        "stickers_added": len(stickers),
        "added_tris": added_tris_total,
        "added_verts": added_verts_total,
        "texture_count": len(verified.textures),
        "sequences_count": len(verified.sequences),
        "parse_issues": verified.parse_issues,
        "validation": val,
    }
