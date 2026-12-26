"""v3.7.0 Feature #5: GoldSrc MDL Geometry, Floor Alignment & Hitbox Fair-Reg Doctor.

Diagnoses and binary-patches (without decompiling/recompiling!) the most common CS 1.6 custom model defects:
  1. Sinking into the floor or floating above ground (world Z vs CS 1.6 standard: Player Z=-36.5, w_* Z=0.0)
  2. Incorrect player height (too tall -> head pokes above cover; too short -> unfair small hitbox/visual)
  3. Oversized / undersized / shifted hitboxes (bullets failing to register or registering in empty air)
  4. Direct binary fixes:
     - `fix_mdl_floor_and_bounds_binary`: shifts root bone `value[2]` (+ header/seq Z bounds) so EVERY frame of
       EVERY animation lands flush on the exact GoldSrc floor without distorting skeleton or file size!
     - `refit_mdl_hitboxes_to_mesh_binary`: tightly refits each hitbox's `bbmin`/`bbmax` to the real local vertices
       bound to its bone (robust 2%-98% percentile outlier rejection + clean padding) so bullets register 1:1 on the body!
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from sparta_studio.app_info import atomic_write_bytes
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.v36_headless_render import (
    _resolve_sequence_index,
    compute_goldsrc_bone_matrices_np,
    render_mdl_headless_image,
)

CS16_PLAYER_FLOOR_Z = -36.5
CS16_WORLD_WEAPON_FLOOR_Z = 0.0
CS16_PLAYER_HEIGHT_MIN = 54.0
CS16_PLAYER_HEIGHT_MAX = 69.0


def _collect_world_bounds_and_bone_local_verts(
    mdl: MdlModel,
    seq_idx: int = 0,
    frame_idx: int = 0,
) -> tuple[np.ndarray, np.ndarray, dict[int, np.ndarray]]:
    """Compute world-space AABB (min, max) at chosen standing pose + dict of local vertices per bone."""
    bm = compute_goldsrc_bone_matrices_np(mdl, seq_idx=seq_idx, frame_idx=frame_idx)
    world_chunks: list[np.ndarray] = []
    local_by_bone: dict[int, list[np.ndarray]] = {}

    for bp in mdl.bodyparts:
        if not bp.submodels:
            continue
        sm = bp.submodels[0]
        for ms in sm.meshes:
            if len(ms.positions) == 0:
                continue
            vb = np.clip(ms.vert_bones.astype(np.int32), 0, max(0, len(bm) - 1))
            R = bm[vb, :3, :3]
            T = bm[vb, :3, 3]
            wp = np.einsum("nij,nj->ni", R, ms.positions) + T
            world_chunks.append(wp)

            for b_id in np.unique(vb):
                b_int = int(b_id)
                local_by_bone.setdefault(b_int, []).append(ms.positions[vb == b_id])

    if world_chunks:
        all_w = np.vstack(world_chunks)
        w_min = all_w.min(axis=0).astype(np.float32)
        w_max = all_w.max(axis=0).astype(np.float32)
    else:
        w_min = np.zeros(3, dtype=np.float32)
        w_max = np.zeros(3, dtype=np.float32)

    merged_local = {b_id: np.vstack(arrs) for b_id, arrs in local_by_bone.items() if arrs}
    return w_min, w_max, merged_local


def _expected_floor_z_for_role(mdl: MdlModel) -> tuple[float | None, str]:
    role = mdl.model_role()
    if role == "Модель игрока":
        return CS16_PLAYER_FLOOR_Z, "Модель игрока (эталон пола CS 1.6: Z = -36.5)"
    if role.startswith("w_"):
        return CS16_WORLD_WEAPON_FLOOR_Z, "Оружие на земле w_* (эталон пола: Z = 0.0)"
    return None, role


def _compute_tight_box(pts: np.ndarray, padding: float = 0.65) -> tuple[list[float], list[float]]:
    if len(pts) >= 24:
        lo = np.percentile(pts, 1.5, axis=0) - padding
        hi = np.percentile(pts, 98.5, axis=0) + padding
    else:
        lo = pts.min(axis=0) - padding
        hi = pts.max(axis=0) + padding
    # Guarantee minimum 1.0u thickness so GoldSrc tracebox never degenerates
    span = hi - lo
    for ax in range(3):
        if span[ax] < 1.0:
            mid = 0.5 * (lo[ax] + hi[ax])
            lo[ax] = mid - 0.5
            hi[ax] = mid + 0.5
    return [round(float(v), 2) for v in lo], [round(float(v), 2) for v in hi]


def diagnose_mdl_geometry_and_hitboxes(
    mdl_or_path: MdlModel | str | Path,
    *,
    render_preview: bool = True,
) -> dict[str, Any]:
    """Full geometry, floor contact, height, and hitbox-to-mesh registration audit for a GoldSrc .mdl."""
    mdl = parse_mdl(mdl_or_path, decode_animations=False) if not isinstance(mdl_or_path, MdlModel) else mdl_or_path
    seq_idx = _resolve_sequence_index(mdl, "auto")
    seq_name = mdl.sequences[seq_idx].label if mdl.sequences else "-"

    w_min, w_max, local_by_bone = _collect_world_bounds_and_bone_local_verts(mdl, seq_idx=seq_idx, frame_idx=0)
    floor_z = float(w_min[2])
    top_z = float(w_max[2])
    height = float(top_z - floor_z)
    target_floor_z, role_desc = _expected_floor_z_for_role(mdl)
    floor_offset = (target_floor_z - floor_z) if target_floor_z is not None else 0.0

    issues: list[dict[str, str]] = []
    if target_floor_z is not None:
        if floor_offset > 2.2:
            issues.append({
                "severity": "error" if floor_offset > 6.0 else "warn",
                "code": "FLOOR_SINK",
                "message": f"Модель проваливается в пол на {abs(floor_offset):.1f}u (текущий Z={floor_z:.1f}, нужно {target_floor_z:.1f}).",
            })
        elif floor_offset < -2.2:
            issues.append({
                "severity": "error" if abs(floor_offset) > 6.0 else "warn",
                "code": "FLOOR_FLOAT",
                "message": f"Модель висит в воздухе на {abs(floor_offset):.1f}u (текущий Z={floor_z:.1f}, нужно {target_floor_z:.1f}).",
            })

    if mdl.model_role() == "Модель игрока":
        if height < CS16_PLAYER_HEIGHT_MIN:
            issues.append({
                "severity": "warn",
                "code": "HEIGHT_LOW",
                "message": f"Слишком низкий рост скина ({height:.1f}u < {CS16_PLAYER_HEIGHT_MIN:.0f}u — преимущество в перестрелке).",
            })
        elif height > CS16_PLAYER_HEIGHT_MAX:
            issues.append({
                "severity": "warn",
                "code": "HEIGHT_HIGH",
                "message": f"Слишком высокий рост скина ({height:.1f}u > {CS16_PLAYER_HEIGHT_MAX:.0f}u — голова видна над укрытием).",
            })

    # Inspect every hitbox vs actual local vertices of its bone
    hb_rows: list[dict[str, Any]] = []
    bad_hbs = 0
    for hb in mdl.hitboxes:
        b_name = mdl.bones[hb.bone].name if 0 <= hb.bone < len(mdl.bones) else f"INVALID({hb.bone})"
        h_min = np.array(hb.bbmin, dtype=np.float32)
        h_max = np.array(hb.bbmax, dtype=np.float32)
        h_size = h_max - h_min
        pts = local_by_bone.get(hb.bone)

        status = "ok"
        note = "Совпадает с мешем"
        ideal_min, ideal_max = hb.bbmin, hb.bbmax
        center_shift = 0.0
        vol_ratio = 1.0

        if not (0 <= hb.bone < len(mdl.bones)):
            status = "bad"
            note = "Несуществующая кость!"
        elif np.any(h_size <= 0.01):
            status = "bad"
            note = "Нулевой или вывернутый хитбокс (min >= max)!"
        elif pts is not None and len(pts) >= 4:
            ideal_min, ideal_max = _compute_tight_box(pts, padding=0.65)
            i_min = np.array(ideal_min, dtype=np.float32)
            i_max = np.array(ideal_max, dtype=np.float32)
            h_ctr = 0.5 * (h_min + h_max)
            i_ctr = 0.5 * (i_min + i_max)
            center_shift = float(np.linalg.norm(h_ctr - i_ctr))
            h_vol = float(np.prod(np.maximum(0.5, h_size)))
            i_vol = float(np.prod(np.maximum(0.5, i_max - i_min)))
            vol_ratio = h_vol / max(1.0, i_vol)

            if center_shift > 4.2:
                status = "bad"
                note = f"Смещён от тела на {center_shift:.1f}u (пули мимо!)"
            elif vol_ratio > 2.6:
                status = "warn"
                note = f"Раздут в {vol_ratio:.1f}× (регает по воздуху)"
            elif vol_ratio < 0.35:
                status = "bad"
                note = f"Слишком мал ({vol_ratio:.2f}× — не регает попадания!)"
        else:
            note = "Кость без прямых вершин (оставить как есть)"

        if status == "bad":
            bad_hbs += 1
        hb_rows.append({
            "index": hb.index,
            "bone": hb.bone,
            "bone_name": b_name,
            "group": hb.group,
            "bbmin": [round(v, 2) for v in hb.bbmin],
            "bbmax": [round(v, 2) for v in hb.bbmax],
            "ideal_min": ideal_min,
            "ideal_max": ideal_max,
            "verts_on_bone": int(len(pts)) if pts is not None else 0,
            "center_shift": round(center_shift, 2),
            "vol_ratio": round(vol_ratio, 2),
            "status": status,
            "note": note,
        })

    if bad_hbs > 0:
        issues.append({
            "severity": "error",
            "code": "HITBOX_MISMATCH",
            "message": f"Проблемных хитбоксов (смещены/малы/биты): {bad_hbs} из {len(mdl.hitboxes)} — рекомендуется авто-подгонка!",
        })

    preview_im: Image.Image | None = None
    if render_preview:
        preview_im, _ = render_mdl_headless_image(
            mdl, width=360, height=340,
            camera_preset="iso", sequence=seq_idx, frame=0,
            lighting_preset="studio", show_hitboxes=True, show_bones=False,
            hud_label=f"Z={floor_z:.1f} | H={height:.1f}u | HBs={len(mdl.hitboxes)} (bad:{bad_hbs})",
        )

    score = max(10, 100 - sum(22 if i["severity"] == "error" else 9 for i in issues))
    return {
        "mdl_path": str(mdl.path),
        "role": mdl.model_role(),
        "role_desc": role_desc,
        "pose_sequence": seq_name,
        "floor_z": round(floor_z, 2),
        "top_z": round(top_z, 2),
        "height": round(height, 2),
        "target_floor_z": target_floor_z,
        "recommended_shift_z": round(floor_offset, 2),
        "eyeposition": [round(v, 2) for v in mdl.eyeposition],
        "hitboxes_total": len(mdl.hitboxes),
        "hitboxes_bad": bad_hbs,
        "hitboxes": hb_rows,
        "issues": issues,
        "health_score": score,
        "preview_image": preview_im,
    }


def fix_mdl_floor_and_bounds_binary(
    mdl_path: str | Path,
    out_mdl_path: str | Path,
    *,
    shift_z: float | None = None,
    target_floor_z: float | None = None,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    Shift a GoldSrc .mdl cleanly along Z so its feet/base rest flush on the floor on EVERY frame of EVERY animation.
    Patches root bones (`parent == -1`) `value[2]` + non-zero header/sequence Z bounds bit-for-bit in place!
    """
    src_p = Path(mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    diag_before = diagnose_mdl_geometry_and_hitboxes(src_p, render_preview=False)
    if shift_z is not None:
        dz = float(shift_z)
    else:
        tgt = float(target_floor_z) if target_floor_z is not None else (
            float(diag_before["target_floor_z"]) if diag_before["target_floor_z"] is not None else 0.0
        )
        dz = tgt - float(diag_before["floor_z"])

    mdl = parse_mdl(src_p, decode_animations=False)
    buf = bytearray(mdl.raw_bytes)
    numbones, boneindex = struct.unpack_from("<2i", buf, 140)
    roots_patched = 0

    for i, b in enumerate(mdl.bones):
        if b.parent == -1:
            off_z = boneindex + i * 112 + 64 + 8  # mstudiobone_t.value[2]
            if off_z + 4 <= len(buf):
                old_z = struct.unpack_from("<f", buf, off_z)[0]
                struct.pack_into("<f", buf, off_z, float(old_z + dz))
                roots_patched += 1

    # Shift non-zero header bounds (min/max/bbmin/bbmax Z)
    for off_z in (88 + 8, 100 + 8, 112 + 8, 124 + 8):
        val = struct.unpack_from("<f", buf, off_z)[0]
        if abs(val) > 1e-4:
            struct.pack_into("<f", buf, off_z, float(val + dz))

    # Shift non-zero sequence bbmin/bbmax Z (verified studio.h offsets: bbmin=96, bbmax=108)
    for sq in mdl.sequences:
        if sq.file_offset > 0:
            for rel_z in (96 + 8, 108 + 8):
                o = sq.file_offset + rel_z
                if o + 4 <= len(buf):
                    val = struct.unpack_from("<f", buf, o)[0]
                    if abs(val) > 1e-4:
                        struct.pack_into("<f", buf, o, float(val + dz))

    atomic_write_bytes(out_p, bytes(buf), create_backup=create_backup)
    diag_after = diagnose_mdl_geometry_and_hitboxes(out_p, render_preview=True)
    return {
        "out_mdl_path": str(out_p),
        "applied_shift_z": round(dz, 2),
        "roots_patched": roots_patched,
        "before_floor_z": diag_before["floor_z"],
        "after_floor_z": diag_after["floor_z"],
        "after_health_score": diag_after["health_score"],
        "after_preview": diag_after["preview_image"],
    }


def refit_mdl_hitboxes_to_mesh_binary(
    mdl_path: str | Path,
    out_mdl_path: str | Path,
    *,
    padding_units: float = 0.65,
    only_problematic: bool = False,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    Binary-patch GoldSrc MDL hitboxes (`mstudiobbox_t`) so each hitbox tightly wraps the real local vertices
    bound to its bone — fixing both 'bullets not registering' and 'oversized pay-to-lose hitboxes'!
    """
    src_p = Path(mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    mdl = parse_mdl(src_p, decode_animations=False)
    diag_before = diagnose_mdl_geometry_and_hitboxes(mdl, render_preview=False)
    _, _, local_by_bone = _collect_world_bounds_and_bone_local_verts(mdl, seq_idx=_resolve_sequence_index(mdl, "auto"), frame_idx=0)

    buf = bytearray(mdl.raw_bytes)
    patched_count = 0
    for hb, row in zip(mdl.hitboxes, diag_before["hitboxes"]):
        if only_problematic and row["status"] == "ok":
            continue
        pts = local_by_bone.get(hb.bone)
        if pts is None or len(pts) < 4 or hb.file_offset <= 0 or hb.file_offset + 32 > len(buf):
            continue
        nmin, nmax = _compute_tight_box(pts, padding=float(padding_units))
        struct.pack_into("<3f", buf, hb.file_offset + 8, nmin[0], nmin[1], nmin[2])
        struct.pack_into("<3f", buf, hb.file_offset + 20, nmax[0], nmax[1], nmax[2])
        patched_count += 1

    atomic_write_bytes(out_p, bytes(buf), create_backup=create_backup)
    diag_after = diagnose_mdl_geometry_and_hitboxes(out_p, render_preview=True)
    return {
        "out_mdl_path": str(out_p),
        "hitboxes_patched": patched_count,
        "before_bad": diag_before["hitboxes_bad"],
        "after_bad": diag_after["hitboxes_bad"],
        "before_health_score": diag_before["health_score"],
        "after_health_score": diag_after["health_score"],
        "after_preview": diag_after["preview_image"],
    }
