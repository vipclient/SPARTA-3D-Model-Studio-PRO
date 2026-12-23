"""v3.4.0 Feature #1: Seamless 3D PNG Decal / Sticker Projector directly onto 3D CS 1.6 .mdl models.

Unlike 2D UV fitting (which struggles when a model's UV map is split across crooked islands),
this engine projects ANY PNG/JPG/WEBP directly through 3D world-space raycast + orthonormal
tangent frame onto ALL qualifying 3D triangles — seamlessly bridging UV seams AND multiple
textures on the same model!

Supports:
  - 4 background cutout modes (none / auto_corner / black / white) + feather + tint + brightness
  - Adjustable 3D width/height, rotation, projection depth, normal cutoff angle (prevents back-bleed)
  - Optional cylindrical surface wrap for rounded barrels/arms/torsos
  - Optional X-symmetry (projects mirrored twin on opposite side!)
  - Two bake targets:
      1) Overlay Layer (Fullbright / Additive / Masked / Chrome — base textures stay 100% untouched!)
      2) Direct Base Texture composite (clean GoldSrc 256-color quantization)
  - 1-click Auto-Zones (Chest, Back, Weapon Side Left/Right, Camera Center) + exact 3D click point.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.paint_decal import _compute_smoothed_surface_frame
from sparta_studio.core.team_recolor import quantize_to_goldsrc
from sparta_studio.core.v16_tools import clean_masked_png_to_goldsrc
from sparta_studio.core.v17_pack_editor import _extract_raw_submodel_from_mdl, _safe_cstr64
from sparta_studio.core.v18_auto_decal import (
    build_projection_meshes_from_mdl,
    detect_decal_model_role,
    find_auto_decal_zone,
)
from sparta_studio.core.v31_overlay_mesh import (
    OVERLAY_MATERIAL_PRESETS,
    OverlayLayerSpec,
    _write_assembled_mdl,
    bake_overlay_layers_binary_mdl,
    prepare_overlay_stamp_image,
)
from sparta_studio.core.validator import validate_mdl


@dataclass
class Decal3DProjectionParams:
    hit_pos: tuple[float, float, float]
    hit_normal: tuple[float, float, float]
    cam_right: tuple[float, float, float] = (1.0, 0.0, 0.0)
    cam_up: tuple[float, float, float] = (0.0, 0.0, 1.0)
    width_3d: float = 10.0
    height_3d: float = 0.0        # 0 = preserve stamp aspect ratio automatically
    rotation_deg: float = 0.0
    depth_limit: float = 12.0     # max +/- distance along projection normal
    normal_cutoff_deg: float = 74.0
    cylindrical_wrap: float = 0.0 # 0.0 planar .. 1.0 curved wrap
    opacity: float = 1.0
    mirror_x: bool = False        # also project mirrored twin across X=0 (or Y=0 for weapons)
    only_tex_idx: int | None = None
    dilate_seam_px: int = 1


def _build_decal_basis(
    hit_normal: np.ndarray,
    cam_right: np.ndarray,
    cam_up: np.ndarray,
    rotation_deg: float = 0.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build a right-handed orthonormal (T_right, B_up, N_out) basis aligned upright to camera/world."""
    n = np.asarray(hit_normal, dtype=np.float64)
    n_len = float(np.linalg.norm(n))
    if n_len < 1e-6:
        n = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    else:
        n = n / n_len

    up_ref = np.asarray(cam_up, dtype=np.float64)
    if float(np.linalg.norm(up_ref)) < 1e-6 or abs(float(np.dot(up_ref / max(1e-6, float(np.linalg.norm(up_ref))), n))) > 0.96:
        up_ref = np.array([0.0, 0.0, 1.0], dtype=np.float64)
        if abs(float(np.dot(up_ref, n))) > 0.96:
            up_ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)

    # Project cam_right onto tangent plane so horizontal orientation matches user's screen
    r_ref = np.asarray(cam_right, dtype=np.float64)
    t = r_ref - n * float(np.dot(r_ref, n))
    t_len = float(np.linalg.norm(t))
    if t_len < 1e-5:
        t = np.cross(up_ref, n)
        t_len = float(np.linalg.norm(t))
    t = t / max(1e-6, t_len)
    b = np.cross(n, t)
    b_len = float(np.linalg.norm(b))
    b = b / max(1e-6, b_len)
    # Ensure b points in same general direction as up_ref
    if float(np.dot(b, up_ref)) < 0.0:
        b = -b
        t = -t

    if abs(rotation_deg) > 1e-4:
        rad = math.radians(float(rotation_deg))
        c, s = math.cos(rad), math.sin(rad)
        t_rot = t * c + b * s
        b_rot = -t * s + b * c
        t, b = t_rot, b_rot

    return t, b, n


def _bilinear_sample_rgba(img: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Vectorized bilinear RGBA sampler for normalized (u, v) in [0, 1], returning (K, 4) float32 [0..255]."""
    sh, sw = img.shape[0], img.shape[1]
    fx = np.clip(u, 0.0, 1.0) * max(1, sw - 1)
    fy = np.clip(v, 0.0, 1.0) * max(1, sh - 1)
    x0 = np.floor(fx).astype(np.int32)
    y0 = np.floor(fy).astype(np.int32)
    x1 = np.minimum(x0 + 1, sw - 1)
    y1 = np.minimum(y0 + 1, sh - 1)
    wx = (fx - x0)[:, None].astype(np.float32)
    wy = (fy - y0)[:, None].astype(np.float32)

    c00 = img[y0, x0].astype(np.float32)
    c10 = img[y0, x1].astype(np.float32)
    c01 = img[y1, x0].astype(np.float32)
    c11 = img[y1, x1].astype(np.float32)

    top = c00 * (1.0 - wx) + c10 * wx
    bot = c01 * (1.0 - wx) + c11 * wx
    return top * (1.0 - wy) + bot * wy


def _project_single_pass(
    projection_meshes: list[dict[str, Any]],
    stamp_arr: np.ndarray,
    hit_pos: np.ndarray,
    t_axis: np.ndarray,
    b_axis: np.ndarray,
    n_axis: np.ndarray,
    half_w: float,
    half_h: float,
    depth_limit: float,
    min_dot: float,
    cylindrical_wrap: float,
    opacity: float,
    only_tex_idx: int | None,
    canvases: dict[int, np.ndarray],
) -> dict[str, int]:
    """Rasterize 3D projection across every qualifying mesh triangle directly into UV canvases."""
    hit_tris = 0
    painted_pixels = 0
    bbox_radius = math.sqrt(half_w * half_w + half_h * half_h + depth_limit * depth_limit) * 1.35
    wrap_amt = float(np.clip(cylindrical_wrap, 0.0, 1.0))
    cyl_radius = max(half_w * 0.85, 1.5)

    for pm in projection_meshes:
        tidx = int(pm["tex_idx"])
        if only_tex_idx is not None and tidx != only_tex_idx:
            continue
        tw = int(pm["tex_w"])
        th = int(pm["tex_h"])
        if tw <= 0 or th <= 0:
            continue

        sp = pm.get("skinned_pos")
        uvs = pm.get("uvs")
        if sp is None or uvs is None or len(sp) < 3:
            continue

        n_tris = len(sp) // 3
        tris_p = sp[: n_tris * 3].reshape(n_tris, 3, 3).astype(np.float64)
        tris_uv = uvs[: n_tris * 3].reshape(n_tris, 3, 2).astype(np.float64)

        # Fast vectorized triangle cull by sphere + face normal
        rel_v = tris_p - hit_pos[None, None, :]
        tri_c = np.mean(rel_v, axis=1)
        dist_sq = np.sum(tri_c * tri_c, axis=1)
        # Also include large triangles whose edges span past center
        e1 = tris_p[:, 1] - tris_p[:, 0]
        e2 = tris_p[:, 2] - tris_p[:, 0]
        edge_max = np.maximum(np.sum(e1 * e1, axis=1), np.sum(e2 * e2, axis=1))
        cand_mask = dist_sq <= (bbox_radius + np.sqrt(edge_max) + 1.0) ** 2
        if not np.any(cand_mask):
            continue

        cand_idxs = np.where(cand_mask)[0]
        fn = np.cross(e1[cand_idxs], e2[cand_idxs])
        fn_len = np.linalg.norm(fn, axis=1)
        good_n = fn_len > 1e-8
        cand_idxs = cand_idxs[good_n]
        if len(cand_idxs) == 0:
            continue
        fn_unit = fn[good_n] / fn_len[good_n, None]
        dots = fn_unit @ n_axis
        facing = dots >= min_dot
        cand_idxs = cand_idxs[facing]
        if len(cand_idxs) == 0:
            continue

        # Ensure canvas exists for this texture
        canvas = canvases.get(tidx)
        if canvas is None:
            canvas = np.zeros((th, tw, 4), dtype=np.uint8)
            canvases[tidx] = canvas

        for ti in cand_idxs:
            p0, p1, p2 = tris_p[ti, 0], tris_p[ti, 1], tris_p[ti, 2]
            # Project triangle vertices into decal box for exact AABB cull
            rp = tris_p[ti] - hit_pos[None, :]
            lx = rp @ t_axis
            ly = rp @ b_axis
            lz = rp @ n_axis
            if (
                np.max(lx) < -half_w * 1.4 or np.min(lx) > half_w * 1.4
                or np.max(ly) < -half_h * 1.4 or np.min(ly) > half_h * 1.4
                or np.max(lz) < -depth_limit or np.min(lz) > depth_limit
            ):
                continue

            uv0, uv1, uv2 = tris_uv[ti, 0], tris_uv[ti, 1], tris_uv[ti, 2]
            # Handle wrapped UVs safely by shifting triangle into [0,1) around its mean tile
            tile_u = math.floor(float((uv0[0] + uv1[0] + uv2[0]) / 3.0))
            tile_v = math.floor(float((uv0[1] + uv1[1] + uv2[1]) / 3.0))
            x0, y0 = (uv0[0] - tile_u) * tw, (uv0[1] - tile_v) * th
            x1, y1 = (uv1[0] - tile_u) * tw, (uv1[1] - tile_v) * th
            x2, y2 = (uv2[0] - tile_u) * tw, (uv2[1] - tile_v) * th

            # Expand UV bounding box by 1 px so triangle borders never crack across UV seams
            min_x = int(math.floor(min(x0, x1, x2))) - 1
            max_x = int(math.ceil(max(x0, x1, x2))) + 1
            min_y = int(math.floor(min(y0, y1, y2))) - 1
            max_y = int(math.ceil(max(y0, y1, y2))) + 1

            # Safety guard against absurdly tiled UVs spanning >2x texture
            if (max_x - min_x) > tw * 2 or (max_y - min_y) > th * 2:
                min_x, max_x = max(0, min_x), min(tw - 1, max_x)
                min_y, max_y = max(0, min_y), min(th - 1, max_y)
            if max_x < min_x or max_y < min_y:
                continue

            denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
            if abs(denom) < 1e-6:
                continue
            inv_d = 1.0 / denom

            xs = np.arange(min_x, max_x + 1, dtype=np.float64) + 0.5
            ys = np.arange(min_y, max_y + 1, dtype=np.float64) + 0.5
            gx, gy = np.meshgrid(xs, ys)

            w0 = ((y1 - y2) * (gx - x2) + (x2 - x1) * (gy - y2)) * inv_d
            w1 = ((y2 - y0) * (gx - x2) + (x0 - x2) * (gy - y2)) * inv_d
            w2 = 1.0 - w0 - w1

            # Small epsilon tolerance (-0.06) cleanly covers 1-px UV seam borders without bleed
            inside = (w0 >= -0.06) & (w1 >= -0.06) & (w2 >= -0.06)
            if not np.any(inside):
                continue

            iw0 = np.clip(w0[inside], 0.0, 1.0)
            iw1 = np.clip(w1[inside], 0.0, 1.0)
            iw2 = np.clip(w2[inside], 0.0, 1.0)
            wsum = iw0 + iw1 + iw2
            iw0 /= wsum
            iw1 /= wsum
            iw2 /= wsum

            # Exact 3D world position for every covered texel!
            pts_3d = (
                iw0[:, None] * p0[None, :]
                + iw1[:, None] * p1[None, :]
                + iw2[:, None] * p2[None, :]
            )
            d_rel = pts_3d - hit_pos[None, :]
            px_l = d_rel @ t_axis
            py_l = d_rel @ b_axis
            pz_l = d_rel @ n_axis

            if wrap_amt > 1e-4:
                # Blend planar X with cylindrical arc-length X around (hit_pos - cyl_radius * N)
                ang = np.arctan2(px_l, cyl_radius + pz_l)
                arc_x = ang * cyl_radius
                px_eff = px_l * (1.0 - wrap_amt) + arc_x * wrap_amt
            else:
                px_eff = px_l

            in_box = (
                (np.abs(px_eff) <= half_w)
                & (np.abs(py_l) <= half_h)
                & (np.abs(pz_l) <= depth_limit)
            )
            if not np.any(in_box):
                continue

            su = (px_eff[in_box] / (2.0 * half_w)) + 0.5
            sv = 0.5 - (py_l[in_box] / (2.0 * half_h))
            sampled = _bilinear_sample_rgba(stamp_arr, su, sv)
            src_a = (sampled[:, 3] / 255.0) * float(np.clip(opacity, 0.0, 1.0))
            vis = src_a > 0.015
            if not np.any(vis):
                continue

            iy_all, ix_all = np.where(inside)
            px_coords = (min_x + ix_all[in_box][vis]) % tw
            py_coords = (min_y + iy_all[in_box][vis]) % th
            src_rgb = sampled[vis, :3]
            sa = src_a[vis, None]

            # Alpha-over composite into destination canvas
            dst = canvas[py_coords, px_coords].astype(np.float32)
            da = dst[:, 3:4] / 255.0
            out_a = sa + da * (1.0 - sa)
            safe_a = np.maximum(out_a, 1e-5)
            out_rgb = (src_rgb * sa + dst[:, :3] * da * (1.0 - sa)) / safe_a
            canvas[py_coords, px_coords, :3] = np.clip(np.round(out_rgb), 0, 255).astype(np.uint8)
            canvas[py_coords, px_coords, 3] = np.clip(np.round(out_a[:, 0] * 255.0), 0, 255).astype(np.uint8)

            hit_tris += 1
            painted_pixels += int(np.sum(vis))

    return {"hit_tris": hit_tris, "painted_pixels": painted_pixels}


def project_png_onto_3d_surface(
    projection_meshes: list[dict[str, Any]],
    stamp_rgba: Image.Image | np.ndarray,
    params: Decal3DProjectionParams,
    existing_canvases: dict[int, np.ndarray] | None = None,
) -> dict[str, Any]:
    """
    Project a prepared RGBA stamp seamlessly onto a 3D model's UV texture canvases!
    Returns `{ok, canvases, affected_textures, hit_tris, painted_pixels, width_3d, height_3d}`.
    """
    if isinstance(stamp_rgba, Image.Image):
        stamp_arr = np.asarray(stamp_rgba.convert("RGBA"), dtype=np.uint8)
    else:
        stamp_arr = np.asarray(stamp_rgba, dtype=np.uint8)
    if stamp_arr.ndim != 3 or stamp_arr.shape[2] != 4:
        raise ValueError("Ожидается RGBA-изображение для 3D-проекции.")

    sh, sw = stamp_arr.shape[0], stamp_arr.shape[1]
    width_3d = max(0.5, float(params.width_3d))
    height_3d = float(params.height_3d) if params.height_3d > 0.05 else width_3d * (float(sh) / float(max(1, sw)))
    half_w = width_3d * 0.5
    half_h = height_3d * 0.5
    depth_limit = max(0.5, float(params.depth_limit))
    min_dot = math.cos(math.radians(float(np.clip(params.normal_cutoff_deg, 15.0, 120.0))))

    hit_pos = np.asarray(params.hit_pos, dtype=np.float64)
    t_axis, b_axis, n_axis = _build_decal_basis(
        np.asarray(params.hit_normal, dtype=np.float64),
        np.asarray(params.cam_right, dtype=np.float64),
        np.asarray(params.cam_up, dtype=np.float64),
        rotation_deg=params.rotation_deg,
    )

    canvases: dict[int, np.ndarray] = {}
    if existing_canvases:
        for k, arr in existing_canvases.items():
            if arr is not None:
                canvases[int(k)] = arr.copy()

    stats = _project_single_pass(
        projection_meshes=projection_meshes,
        stamp_arr=stamp_arr,
        hit_pos=hit_pos,
        t_axis=t_axis,
        b_axis=b_axis,
        n_axis=n_axis,
        half_w=half_w,
        half_h=half_h,
        depth_limit=depth_limit,
        min_dot=min_dot,
        cylindrical_wrap=params.cylindrical_wrap,
        opacity=params.opacity,
        only_tex_idx=params.only_tex_idx,
        canvases=canvases,
    )

    # Optional X-symmetry: mirror hit position & normal across X=0 (or Y=0 if hit lies near X=0!)
    if params.mirror_x:
        # Pick symmetry plane automatically: mirror across Y=0 if |hit.y| > |hit.x|, else across X=0
        if abs(hit_pos[1]) >= abs(hit_pos[0]) and abs(hit_pos[1]) > 0.25:
            m_sign = np.array([1.0, -1.0, 1.0], dtype=np.float64)
        else:
            m_sign = np.array([-1.0, 1.0, 1.0], dtype=np.float64)
        m_pos = hit_pos * m_sign
        m_n = n_axis * m_sign
        m_t = -t_axis * m_sign  # keep texture upright & mirror-symmetric visually!
        m_b = b_axis * m_sign
        stamp_mir = np.ascontiguousarray(stamp_arr[:, ::-1, :])
        m_stats = _project_single_pass(
            projection_meshes=projection_meshes,
            stamp_arr=stamp_mir,
            hit_pos=m_pos,
            t_axis=m_t,
            b_axis=m_b,
            n_axis=m_n,
            half_w=half_w,
            half_h=half_h,
            depth_limit=depth_limit,
            min_dot=min_dot,
            cylindrical_wrap=params.cylindrical_wrap,
            opacity=params.opacity,
            only_tex_idx=params.only_tex_idx,
            canvases=canvases,
        )
        stats["hit_tris"] += m_stats["hit_tris"]
        stats["painted_pixels"] += m_stats["painted_pixels"]

    # Prune empty canvases that received 0 visible pixels
    active_canvases = {
        k: arr for k, arr in canvases.items()
        if arr is not None and int(np.max(arr[..., 3])) >= 8
    }

    return {
        "ok": len(active_canvases) > 0,
        "canvases": active_canvases,
        "affected_textures": sorted(active_canvases.keys()),
        "hit_tris": stats["hit_tris"],
        "painted_pixels": stats["painted_pixels"],
        "width_3d": width_3d,
        "height_3d": height_3d,
    }


def resolve_quick_3d_projection_anchor(
    mdl: MdlModel,
    zone_key: str,
    selected_body: list[int] | None = None,
    selected_skin: int = 0,
) -> dict[str, Any]:
    """Compute a clean 3D surface anchor (hit_pos, hit_normal, cam_right, cam_up, width_3d) for a quick zone."""
    proj_meshes, bmats = build_projection_meshes_from_mdl(mdl, selected_body=selected_body, selected_skin=selected_skin)
    if not proj_meshes:
        raise ValueError("В модели нет видимых треугольников для 3D-проекции.")

    if zone_key in ("auto_best", "player_back", "player_chest", "player_shoulder_r", "player_shoulder_l", "weapon_side_left", "weapon_side_right"):
        try:
            res = find_auto_decal_zone(mdl, proj_meshes, bmats, zone_key=zone_key)
        except Exception:
            res = None
        if res and "hit_pos" in res:
            pos = tuple(float(v) for v in res["hit_pos"])
            nrm = tuple(float(v) for v in res.get("hit_norm", res.get("hit_normal", (1.0, 0.0, 0.0))))
            t, b, _n = _build_decal_basis(
                np.asarray(nrm, dtype=np.float64),
                np.asarray(res.get("cam_right", (1.0, 0.0, 0.0)), dtype=np.float64),
                np.asarray(res.get("cam_up", (0.0, 0.0, 1.0)), dtype=np.float64),
            )
            return {
                "ok": True,
                "hit_pos": pos,
                "hit_normal": nrm,
                "cam_right": tuple(float(v) for v in t),
                "cam_up": tuple(float(v) for v in b),
                "width_3d": float(res.get("width_3d", 10.0)),
                "projection_meshes": proj_meshes,
            }

    # Generic fallback: model bounding-box center & front-most triangle facing +X or +Y
    all_pts = np.concatenate([pm["skinned_pos"] for pm in proj_meshes], axis=0)
    bmin = np.min(all_pts, axis=0)
    bmax = np.max(all_pts, axis=0)
    center = (bmin + bmax) * 0.5
    extent = float(np.linalg.norm(bmax - bmin))
    # Pick surface point closest to front (+X for player, +Y for weapon)
    role = detect_decal_model_role(mdl)
    pref_dir = np.array([1.0, 0.0, 0.0], dtype=np.float64) if role == "player" else np.array([0.0, 1.0, 0.0], dtype=np.float64)
    scores = (all_pts - center[None, :]) @ pref_dir
    best_idx = int(np.argmax(scores))
    hit_p = all_pts[best_idx].astype(np.float64)
    hit_n = pref_dir
    t, b, _n = _build_decal_basis(hit_n, np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, 1.0]))
    return {
        "ok": True,
        "hit_pos": tuple(float(v) for v in hit_p),
        "hit_normal": tuple(float(v) for v in hit_n),
        "cam_right": tuple(float(v) for v in t),
        "cam_up": tuple(float(v) for v in b),
        "width_3d": max(4.0, round(extent * 0.22, 1)),
        "projection_meshes": proj_meshes,
    }


def bake_3d_projected_decal_to_mdl(
    mdl_path: str | Path,
    canvases: dict[int, np.ndarray],
    out_mdl_path: str | Path,
    target_mode: str = "overlay",  # "overlay" | "base"
    material_key: str = "fullbright_masked",
    offset_units: float = 0.10,
    layer_name: str = "3D-Проекция PNG",
    bp_idx: int = 0,
    sm_idx: int = 0,
    skin_family: int = 0,
    selected_body: list[int] | None = None,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    Bake 3D-projected PNG canvases directly into an .mdl binary!
      - target_mode == 'overlay': creates a non-destructive multi-layer overlay mesh
        (Fullbright / Additive / Masked / Chrome) — base textures stay 100% untouched!
      - target_mode == 'base': alpha-composites directly onto the model's existing base textures
        and re-quantizes cleanly into 256 GoldSrc colors (0 #0000FF halo on {masked} textures).
    """
    src_p = Path(mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    if not canvases:
        raise ValueError("3D-проекция не задела ни одного пикселя модели.")

    if target_mode == "overlay":
        layer = OverlayLayerSpec(
            name=layer_name,
            material_key=material_key if material_key in OVERLAY_MATERIAL_PRESETS else "fullbright_masked",
            offset_units=float(offset_units),
            visible=True,
            canvases={int(k): v.copy() for k, v in canvases.items()},
        )
        return bake_overlay_layers_binary_mdl(
            src_p,
            [layer],
            out_p,
            bp_idx=bp_idx,
            sm_idx=sm_idx,
            skin_family=skin_family,
            create_backup=create_backup,
            selected_body=selected_body,
        )

    # Direct Base Texture composite mode (fast pure-Python binary write)
    mdl = parse_mdl(src_p, decode_animations=False)
    all_bp_subs: list[tuple[str, list[dict[str, Any]]]] = []
    for bp in mdl.bodyparts:
        subs = [_extract_raw_submodel_from_mdl(mdl, bp.index, sm.index) for sm in bp.submodels]
        all_bp_subs.append((bp.name, subs))

    global_textures: list[dict[str, Any]] = []
    modified_textures: list[str] = []
    for ti, t in enumerate(mdl.textures):
        ovl = canvases.get(ti)
        if ovl is not None and int(np.max(ovl[..., 3])) >= 8:
            base_rgba = t.to_rgba_array().astype(np.float32)
            if ovl.shape[0] != t.height or ovl.shape[1] != t.width:
                ovl_im = Image.fromarray(ovl, mode="RGBA").resize((t.width, t.height), Image.Resampling.LANCZOS)
                ovl = np.asarray(ovl_im, dtype=np.uint8)
            sa = (ovl[..., 3:4].astype(np.float32)) / 255.0
            comp_rgb = ovl[..., :3].astype(np.float32) * sa + base_rgba[..., :3] * (1.0 - sa)
            comp_a = np.maximum(base_rgba[..., 3:4], ovl[..., 3:4].astype(np.float32))
            comp = np.concatenate([np.clip(np.round(comp_rgb), 0, 255), np.clip(np.round(comp_a), 0, 255)], axis=2).astype(np.uint8)
            if t.is_masked:
                q = clean_masked_png_to_goldsrc(comp, alpha_threshold=128, defringe_px=2, dither=False)
                raw_td = q["indices"] + q["palette"]
            else:
                idx_b, pal_b, _qim = quantize_to_goldsrc(comp[..., :3], masked=False)
                raw_td = idx_b + pal_b
            modified_textures.append(t.name)
        else:
            raw_td = t.indices + t.palette

        global_textures.append({
            "name_bytes": _safe_cstr64(t.name, fallback=f"tex_{ti}.bmp"),
            "flags": int(t.flags),
            "w": int(t.width),
            "h": int(t.height),
            "data": raw_td,
        })

    n_fams = max(1, mdl.numskinfamilies)
    skin_rows = [list(row) for row in mdl.skinfamilies] if (mdl.skinfamilies and len(mdl.skinfamilies) == n_fams) else [list(range(len(global_textures))) for _ in range(n_fams)]
    _write_assembled_mdl(mdl, all_bp_subs, global_textures, skin_rows, out_p, create_backup=create_backup)

    verified = parse_mdl(out_p, decode_animations=False)
    val = validate_mdl(verified, "steam_cs16")
    return {
        "ok": True,
        "mdl_path": str(out_p),
        "mdl_size": out_p.stat().st_size,
        "target_mode": "base",
        "modified_textures": modified_textures,
        "texture_count": len(verified.textures),
        "validation": val,
    }
