"""Pure-NumPy + PIL Headless 3D Software Renderer for GoldSrc MDL v10 (v3.6.0).

Zero Qt, zero OpenGL, zero display server required — runs identically in GUI, CLI,
MCP stdio server (`--mcp`), Windows 7-11, Linux headless servers, and CI.
Supports exact FOV, orbit/preset/FPV cameras, animation sequence & frame skinning,
bodygroup/skinfamily selection, GoldSrc texture flags ({masked}, Fullbright,
Additive, Chrome, Flatshade), authentic map lighting presets, wireframe, bones,
hitboxes, multi-angle contact sheets, and side-by-side Before/After comparison.
"""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from sparta_studio.app_info import (
    STUDIO_NF_ADDITIVE,
    STUDIO_NF_CHROME,
    STUDIO_NF_FLATSHADE,
    STUDIO_NF_FULLBRIGHT,
)
from sparta_studio.core.mdl_v10 import MdlModel, _decode_anim_value, parse_mdl

HEADLESS_LIGHTING_PRESETS: dict[str, dict[str, Any]] = {
    "studio": {
        "bg": (16, 20, 28),
        "ambient": 0.46, "diffuse": 0.88, "az": 45.0, "el": 50.0,
        "tint": (1.0, 1.0, 1.0), "nvg": False,
    },
    "de_dust2": {
        "bg": (108, 124, 144),
        "ambient": 0.58, "diffuse": 1.05, "az": 35.0, "el": 68.0,
        "tint": (1.06, 1.00, 0.90), "nvg": False,
    },
    "de_inferno": {
        "bg": (46, 36, 34),
        "ambient": 0.40, "diffuse": 0.90, "az": 125.0, "el": 28.0,
        "tint": (1.08, 0.88, 0.70), "nvg": False,
    },
    "dark_tunnel": {
        "bg": (6, 8, 11),
        "ambient": 0.12, "diffuse": 0.24, "az": 45.0, "el": 35.0,
        "tint": (0.74, 0.82, 0.96), "nvg": False,
    },
    "nvg": {
        "bg": (6, 36, 12),
        "ambient": 0.56, "diffuse": 0.62, "az": 0.0, "el": 30.0,
        "tint": (0.45, 1.15, 0.48), "nvg": True,
    },
    "muzzle_flash": {
        "bg": (24, 19, 16),
        "ambient": 0.52, "diffuse": 1.24, "az": 0.0, "el": 10.0,
        "tint": (1.18, 0.94, 0.62), "nvg": False,
    },
}

_HITGROUP_COLORS: dict[int, tuple[int, int, int]] = {
    0: (190, 200, 215),  # generic
    1: (255, 70, 70),    # head
    2: (80, 235, 120),   # chest
    3: (75, 205, 255),   # stomach
    4: (255, 210, 75),   # left arm
    5: (255, 170, 65),   # right arm
    6: (215, 115, 255),  # left leg
    7: (175, 105, 255),  # right leg
}


def _mat4_perspective(fov_rad: float, aspect: float, near: float, far: float) -> np.ndarray:
    f = 1.0 / math.tan(max(0.05, fov_rad) * 0.5)
    nf = 1.0 / (near - far)
    m = np.zeros((4, 4), dtype=np.float32)
    m[0, 0] = f / max(1e-4, aspect)
    m[1, 1] = f
    m[2, 2] = (far + near) * nf
    m[3, 2] = -1.0
    m[2, 3] = 2.0 * far * near * nf
    return m


def _mat4_look_at(eye: np.ndarray, target: np.ndarray, up: np.ndarray) -> np.ndarray:
    z = eye - target
    zn = float(np.linalg.norm(z))
    z = z / zn if zn > 1e-6 else np.array([0.0, -1.0, 0.0], dtype=np.float32)
    x = np.cross(up, z)
    xn = float(np.linalg.norm(x))
    if xn < 1e-6:
        up = np.array([0.0, 1.0, 0.0], dtype=np.float32)
        x = np.cross(up, z)
        xn = float(np.linalg.norm(x))
    x = x / max(1e-6, xn)
    y = np.cross(z, x)
    m = np.eye(4, dtype=np.float32)
    m[0, :3] = x
    m[1, :3] = y
    m[2, :3] = z
    m[0, 3] = -float(np.dot(x, eye))
    m[1, 3] = -float(np.dot(y, eye))
    m[2, 3] = -float(np.dot(z, eye))
    return m


def _parse_hex_rgb(hex_str: str | None, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    if not hex_str:
        return fallback
    s = hex_str.strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            pass
    return fallback


def compute_goldsrc_bone_matrices_np(mdl: MdlModel, seq_idx: int = 0, frame_idx: int = 0) -> np.ndarray:
    """Pure-NumPy GoldSrc bone world matrices (B, 3, 4) with lazy single-frame sequence decoding."""
    n_bones = len(mdl.bones)
    if n_bones == 0:
        out = np.zeros((1, 3, 4), dtype=np.float32)
        out[0, :3, :3] = np.eye(3, dtype=np.float32)
        return out

    pose = None
    if mdl.sequences and 0 <= seq_idx < len(mdl.sequences):
        seq = mdl.sequences[seq_idx]
        if seq.frames is not None and len(seq.frames) > 0:
            pose = seq.frames[frame_idx % len(seq.frames)]
        elif seq.seqgroup == 0 and seq.animindex > 0 and mdl.bones:
            import struct
            nf = max(1, int(seq.numframes))
            target_f = int(frame_idx) % nf
            blob = mdl.raw_bytes
            blob_len = len(blob)
            pose_arr = np.array([b.value for b in mdl.bones], dtype=np.float32)
            for b_idx, b in enumerate(mdl.bones):
                s_off = seq.animindex + b_idx * 12
                if 0 <= s_off and s_off + 12 <= blob_len:
                    offs = struct.unpack_from("<6H", blob, s_off)
                    for j in range(6):
                        rel = offs[j]
                        if rel != 0:
                            delta = _decode_anim_value(blob, s_off + rel, target_f)
                            pose_arr[b_idx, j] = float(b.value[j]) + delta * float(b.scale[j])
            pose = pose_arr

    locals_m = np.zeros((n_bones, 3, 4), dtype=np.float32)
    for i, b in enumerate(mdl.bones):
        vals = pose[i] if (pose is not None and i < len(pose)) else b.value
        x, y, z, rx, ry, rz = (
            float(vals[0]) if math.isfinite(float(vals[0])) else 0.0,
            float(vals[1]) if math.isfinite(float(vals[1])) else 0.0,
            float(vals[2]) if math.isfinite(float(vals[2])) else 0.0,
            float(vals[3]) if math.isfinite(float(vals[3])) else 0.0,
            float(vals[4]) if math.isfinite(float(vals[4])) else 0.0,
            float(vals[5]) if math.isfinite(float(vals[5])) else 0.0,
        )
        sr, cr = math.sin(rx * 0.5), math.cos(rx * 0.5)
        sp, cp = math.sin(ry * 0.5), math.cos(ry * 0.5)
        sy, cy = math.sin(rz * 0.5), math.cos(rz * 0.5)
        qx = sr * cp * cy - cr * sp * sy
        qy = cr * sp * cy + sr * cp * sy
        qz = cr * cp * sy - sr * sp * cy
        qw = cr * cp * cy + sr * sp * sy
        locals_m[i] = np.array([
            [1 - 2 * qy * qy - 2 * qz * qz, 2 * qx * qy - 2 * qw * qz, 2 * qx * qz + 2 * qw * qy, x],
            [2 * qx * qy + 2 * qw * qz, 1 - 2 * qx * qx - 2 * qz * qz, 2 * qy * qz - 2 * qw * qx, y],
            [2 * qx * qz - 2 * qw * qy, 2 * qy * qz + 2 * qw * qx, 1 - 2 * qx * qx - 2 * qy * qy, z],
        ], dtype=np.float32)

    mats = np.zeros((n_bones, 3, 4), dtype=np.float32)
    state = [0] * n_bones

    def _resolve(idx: int) -> None:
        if state[idx] == 2:
            return
        state[idx] = 1
        p = mdl.bones[idx].parent
        loc = locals_m[idx]
        if 0 <= p < n_bones and p != idx and state[p] != 1:
            if state[p] == 0:
                _resolve(p)
            pm = mats[p]
            mats[idx, :, :3] = pm[:, :3] @ loc[:, :3]
            mats[idx, :, 3] = pm[:, :3] @ loc[:, 3] + pm[:, 3]
        else:
            mats[idx] = loc
        state[idx] = 2

    for i in range(n_bones):
        if state[i] == 0:
            _resolve(i)
    return mats


def _resolve_sequence_index(mdl: MdlModel, sequence: int | str | None) -> int:
    if not mdl.sequences:
        return 0
    if sequence is None or (isinstance(sequence, str) and sequence.strip().lower() in ("", "auto")):
        # Avoid CS 1.6 player 'dummy' pose (seq #0 lying/broken on stock player MDLs) when auto-selecting
        if mdl.sequences[0].label.strip().lower() == "dummy":
            for pref in ("idle1", "idle", "ref_aim_ak47", "ref_aim_knife", "look_idle"):
                for i, sq in enumerate(mdl.sequences):
                    if sq.label.strip().lower() == pref:
                        return i
            if len(mdl.sequences) > 1:
                return 1
        return 0
    if isinstance(sequence, int):
        return max(0, min(sequence, len(mdl.sequences) - 1))
    s = str(sequence).strip()
    if s.isdigit():
        return max(0, min(int(s), len(mdl.sequences) - 1))
    low = s.lower()
    for i, sq in enumerate(mdl.sequences):
        if sq.label.lower() == low:
            return i
    for i, sq in enumerate(mdl.sequences):
        if low in sq.label.lower():
            return i
    return 0


def _collect_skinned_batches(
    mdl: MdlModel,
    bone_mats: np.ndarray,
    body_selection: dict[int, int] | list[int] | None = None,
    skin_family: int = 0,
) -> tuple[list[dict[str, Any]], np.ndarray]:
    """Skin selected bodypart submodels and compute world-space vertex positions, normals, UVs, and AABB."""
    n_bones = len(bone_mats)
    batches: list[dict[str, Any]] = []
    min_pt = np.array([1e9, 1e9, 1e9], dtype=np.float32)
    max_pt = np.array([-1e9, -1e9, -1e9], dtype=np.float32)

    for bp in mdl.bodyparts:
        if not bp.submodels:
            continue
        sm_idx = 0
        if isinstance(body_selection, dict):
            sm_idx = int(body_selection.get(bp.index, body_selection.get(str(bp.index), 0)))
        elif isinstance(body_selection, (list, tuple)) and bp.index < len(body_selection):
            sm_idx = int(body_selection[bp.index])
        sm_idx = max(0, min(sm_idx, len(bp.submodels) - 1))
        sm = bp.submodels[sm_idx]

        for ms in sm.meshes:
            n_v = len(ms.positions)
            if n_v < 3:
                continue
            vb = np.clip(ms.vert_bones.astype(np.int32), 0, n_bones - 1)
            nb = np.clip(ms.norm_bones.astype(np.int32), 0, n_bones - 1)
            m_pos = bone_mats[vb]
            wpos = np.einsum("nij,nj->ni", m_pos[:, :, :3], ms.positions) + m_pos[:, :, 3]
            m_nrm = bone_mats[nb]
            wnrm = np.einsum("nij,nj->ni", m_nrm[:, :, :3], ms.normals)
            nlen = np.linalg.norm(wnrm, axis=1, keepdims=True)
            wnrm = wnrm / np.maximum(nlen, 1e-6)

            min_pt = np.minimum(min_pt, wpos.min(axis=0))
            max_pt = np.maximum(max_pt, wpos.max(axis=0))

            tex_idx = mdl.resolve_texture_index(ms.skinref, skin_family)
            tex = mdl.textures[tex_idx] if (0 <= tex_idx < len(mdl.textures)) else None
            batches.append({
                "pos": wpos.astype(np.float32),
                "norm": wnrm.astype(np.float32),
                "uv": ms.uvs.astype(np.float32),
                "tex": tex,
                "tex_idx": tex_idx,
            })

    if min_pt[0] > max_pt[0]:
        min_pt = np.array([-16.0, -16.0, 0.0], dtype=np.float32)
        max_pt = np.array([16.0, 16.0, 64.0], dtype=np.float32)
    return batches, np.concatenate([min_pt, max_pt])


def _load_hud_font(size: int = 12) -> ImageFont.ImageFont:
    for p in (
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(p).is_file():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _project_points(pts: np.ndarray, vp: np.ndarray, width: int, height: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Project (N, 3) world points to screen (sx, sy, ndc_z) + valid mask."""
    n = len(pts)
    hom = np.ones((n, 4), dtype=np.float32)
    hom[:, :3] = pts
    clip = hom @ vp.T
    w = clip[:, 3]
    valid = w > 0.05
    inv_w = 1.0 / np.where(valid, w, 1.0)
    ndc_x = clip[:, 0] * inv_w
    ndc_y = clip[:, 1] * inv_w
    ndc_z = clip[:, 2] * inv_w
    sx = (ndc_x * 0.5 + 0.5) * width
    sy = (0.5 - ndc_y * 0.5) * height
    return np.stack([sx, sy, ndc_z], axis=1), inv_w, valid


def _resolve_body_selection(
    mdl: MdlModel,
    *,
    body_value: int | None = None,
    body_selection: dict[Any, int] | list[int] | tuple[int, ...] | None = None,
    sync_linked_bodyparts: bool = True,
) -> tuple[list[int], int]:
    """Resolve GoldSrc pev->body (`body_value`) or per-bodypart `body_selection` into `(selected_body, eff_body_value)`."""
    if body_value is not None:
        eff_bv = max(0, int(body_value))
        return mdl.decode_body_value(eff_bv), eff_bv

    if body_selection is None:
        return mdl.decode_body_value(0), 0

    if isinstance(body_selection, (list, tuple)):
        if not sync_linked_bodyparts:
            sel = [
                max(0, min(int(body_selection[i]) if i < len(body_selection) else 0, max(0, len(bp.submodels) - 1)))
                for i, bp in enumerate(mdl.bodyparts)
            ]
            return sel, mdl.encode_body_selection(sel)
        bv = 0
        for i, sm_val in enumerate(body_selection):
            if i < len(mdl.bodyparts):
                bv, _ = mdl.set_bodygroup_value(bv, i, int(sm_val), sync_linked=False)
        return mdl.decode_body_value(bv), bv

    if isinstance(body_selection, dict):
        name_to_idx = {bp.name.lower(): bp.index for bp in mdl.bodyparts}
        explicit: list[tuple[int, int]] = []
        for k, v in body_selection.items():
            bp_idx = None
            if isinstance(k, int):
                bp_idx = k
            elif isinstance(k, str):
                ks = k.strip()
                if ks.isdigit():
                    bp_idx = int(ks)
                else:
                    bp_idx = name_to_idx.get(ks.lower())
            if bp_idx is not None and 0 <= bp_idx < len(mdl.bodyparts):
                explicit.append((bp_idx, int(v)))

        if not explicit:
            return mdl.decode_body_value(0), 0

        if not sync_linked_bodyparts:
            sel = mdl.decode_body_value(0)
            for bp_idx, sm_val in explicit:
                n = len(mdl.bodyparts[bp_idx].submodels)
                sel[bp_idx] = max(0, min(sm_val, max(0, n - 1)))
            return sel, mdl.encode_body_selection(sel)

        bv = 0
        # Apply explicit entries; if a user only named one linked part (e.g. {"Trim0": 1}), sync its linked group!
        explicit_set = {bp_idx for bp_idx, _ in explicit}
        for bp_idx, sm_val in explicit:
            sibs, _ = mdl.linked_siblings(bp_idx)
            # Only auto-propagate to siblings that were NOT explicitly specified separately
            do_sync = len(sibs) > 1 and not any((s != bp_idx and s in explicit_set) for s in sibs)
            bv, _ = mdl.set_bodygroup_value(bv, bp_idx, sm_val, sync_linked=do_sync)
        return mdl.decode_body_value(bv), bv

    return mdl.decode_body_value(0), 0


def render_mdl_headless_image(
    mdl_or_path: MdlModel | str | Path,
    *,
    width: int = 640,
    height: int = 480,
    fov_deg: float | None = None,
    goldsrc_horizontal_fov: float | None = None,
    camera_preset: str = "iso",
    yaw_deg: float | None = None,
    pitch_deg: float | None = None,
    distance_mult: float = 1.0,
    sequence: int | str | None = "auto",
    frame: int = 0,
    animation_phase: float | None = None,
    override_bounds: np.ndarray | None = None,
    body_value: int | None = None,
    body_selection: dict[Any, int] | list[int] | None = None,
    sync_linked_bodyparts: bool = True,
    skin_family: int = 0,
    lighting_preset: str = "studio",
    bg_hex: str | None = None,
    fpv_left_hand: bool = False,
    wireframe: bool = False,
    show_bones: bool = False,
    show_hitboxes: bool = False,
    double_sided: bool = True,
    hud_label: str | bool = True,
) -> tuple[Image.Image, dict[str, Any]]:
    """Render any GoldSrc v10 MDL into a PIL RGB Image using pure NumPy + PIL (zero OpenGL/Qt)."""
    t0 = time.perf_counter()
    width = max(128, min(1920, int(width)))
    height = max(128, min(1920, int(height)))
    mdl = parse_mdl(mdl_or_path, decode_animations=False) if not isinstance(mdl_or_path, MdlModel) else mdl_or_path

    seq_idx = _resolve_sequence_index(mdl, sequence)
    seq_name = mdl.sequences[seq_idx].label if mdl.sequences else "bind"
    seq_frames = mdl.sequences[seq_idx].numframes if mdl.sequences else 1
    if animation_phase is not None:
        phase_c = max(0.0, min(1.0, float(animation_phase)))
        frame_idx = int(round(phase_c * max(0, seq_frames - 1)))
    else:
        frame_idx = int(frame) % max(1, seq_frames)

    sel_body, eff_body_value = _resolve_body_selection(
        mdl,
        body_value=body_value,
        body_selection=body_selection,
        sync_linked_bodyparts=sync_linked_bodyparts,
    )
    active_bodyparts: list[dict[str, Any]] = []
    active_tris = 0
    for bp_i, bp in enumerate(mdl.bodyparts):
        if not bp.submodels:
            continue
        sm_i = max(0, min(sel_body[bp_i], len(bp.submodels) - 1)) if bp_i < len(sel_body) else 0
        sm = bp.submodels[sm_i]
        active_tris += sm.numtris
        active_bodyparts.append({
            "index": bp.index,
            "name": bp.name,
            "base": mdl.effective_bodypart_base(bp_i),
            "submodel_index": sm_i,
            "submodel_name": sm.name,
            "triangles": sm.numtris,
        })

    bone_mats = compute_goldsrc_bone_matrices_np(mdl, seq_idx, frame_idx)
    batches, own_bounds = _collect_skinned_batches(mdl, bone_mats, body_selection=sel_body, skin_family=skin_family)
    bounds = override_bounds if override_bounds is not None else own_bounds

    # Camera setup matching GoldSrc V_CalcRefdef (default_fov 90 horizontal 4:3 -> 73.74 deg vertical)
    preset = (camera_preset or "iso").strip().lower()
    is_v = mdl.path.name.lower().startswith("v_")
    is_fpv = preset == "fpv"
    if goldsrc_horizontal_fov is not None:
        hf = max(30.0, min(150.0, float(goldsrc_horizontal_fov)))
        # Exact GoldSrc 4:3 horizontal-to-vertical FOV formula (V_CalcRefdef)
        eff_fov = math.degrees(2.0 * math.atan(math.tan(math.radians(hf) * 0.5) * 0.75))
    elif fov_deg is None:
        eff_fov = 73.74 if is_fpv else 52.0
    else:
        eff_fov = max(15.0, min(130.0, float(fov_deg)))

    if is_fpv:
        eye = np.array([0.0, 0.0, 0.0], dtype=np.float32)
        target = np.array([32.0, 0.0, 0.0], dtype=np.float32)
        cam_dist = 32.0
    else:
        cx, cy, cz = (bounds[0] + bounds[3]) * 0.5, (bounds[1] + bounds[4]) * 0.5, (bounds[2] + bounds[5]) * 0.5
        span = max(8.0, math.sqrt((bounds[3] - bounds[0]) ** 2 + (bounds[4] - bounds[1]) ** 2 + (bounds[5] - bounds[2]) ** 2))
        target = np.array([cx, cy, cz], dtype=np.float32)
        # Auto-fit distance accounting for FOV so narrow/wide FOV frames cleanly
        fov_scale = math.tan(math.radians(52.0) * 0.5) / max(0.12, math.tan(math.radians(eff_fov) * 0.5))
        cam_dist = span * 1.12 * fov_scale * max(0.25, min(4.0, float(distance_mult)))

        preset_angles = {
            "iso": (-1.25 if is_v else -0.65, 0.22),
            "front": (0.0, 0.04),
            "back": (math.pi, 0.04),
            "right": (-math.pi * 0.5, 0.04),
            "left": (math.pi * 0.5, 0.04),
            "top": (0.0, 1.48),
            "bottom": (0.0, -1.48),
        }
        yaw_r, pitch_r = preset_angles.get(preset, preset_angles["iso"])
        if yaw_deg is not None:
            yaw_r = math.radians(float(yaw_deg))
        if pitch_deg is not None:
            pitch_r = math.radians(max(-88.0, min(88.0, float(pitch_deg))))
        cp = math.cos(pitch_r)
        eye = target + np.array([
            cam_dist * cp * math.cos(yaw_r),
            cam_dist * cp * math.sin(yaw_r),
            cam_dist * math.sin(pitch_r),
        ], dtype=np.float32)

    view = _mat4_look_at(eye, target, np.array([0.0, 0.0, 1.0], dtype=np.float32))
    proj = _mat4_perspective(math.radians(eff_fov), width / float(height), 0.25, 2500.0)
    if is_fpv and fpv_left_hand:
        proj = proj.copy()
        proj[0, :] *= -1.0
    vp = proj @ view
    view_rot = view[:3, :3]

    # Lighting configuration
    lcfg = HEADLESS_LIGHTING_PRESETS.get((lighting_preset or "studio").lower(), HEADLESS_LIGHTING_PRESETS["studio"])
    bg_rgb = _parse_hex_rgb(bg_hex, lcfg["bg"])
    az = math.radians(float(lcfg["az"]))
    el = math.radians(float(lcfg["el"]))
    light_dir = np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)], dtype=np.float32)
    light_dir /= max(1e-6, float(np.linalg.norm(light_dir)))
    fill_dir = np.array([-light_dir[0], -light_dir[1], 0.45], dtype=np.float32)
    fill_dir /= max(1e-6, float(np.linalg.norm(fill_dir)))
    l_amb = float(lcfg["ambient"])
    l_dif = float(lcfg["diffuse"])
    l_tint = np.array(lcfg["tint"], dtype=np.float32)
    nvg_mode = bool(lcfg["nvg"])

    # Subtle vertical gradient studio background
    grad = np.linspace(1.12, 0.84, height, dtype=np.float32)[:, None, None]
    fb = np.clip(np.array(bg_rgb, dtype=np.float32)[None, None, :] * grad, 0.0, 255.0).repeat(width, axis=1)
    zbuf = np.full((height, width), 1e9, dtype=np.float32)

    # Decode texture RGBA cache once per unique texture
    tex_cache: dict[int, np.ndarray] = {}
    for b in batches:
        ti = b["tex_idx"]
        if ti not in tex_cache and b["tex"] is not None:
            tex_cache[ti] = b["tex"].to_rgba_array()

    # Render opaque/masked first, additive second so Glow/Plasma overlays blend cleanly on top
    ordered_batches = sorted(
        batches,
        key=lambda b: 1 if (b["tex"] is not None and (b["tex"].flags & STUDIO_NF_ADDITIVE)) else 0,
    )

    tris_rendered = 0
    wire_segments: list[tuple[float, float, float, float]] = []

    for batch in ordered_batches:
        pos = batch["pos"]
        nrm = batch["norm"]
        uv = batch["uv"]
        tex = batch["tex"]
        tex_rgba = tex_cache.get(batch["tex_idx"])

        flags = int(tex.flags) if tex is not None else 0
        is_masked = bool(tex.is_masked) if tex is not None else False
        is_fullbright = bool(flags & STUDIO_NF_FULLBRIGHT)
        is_additive = bool(flags & STUDIO_NF_ADDITIVE)
        is_chrome = bool(flags & STUDIO_NF_CHROME)
        is_flat = bool(flags & STUDIO_NF_FLATSHADE)

        if is_chrome:
            vn = nrm @ view_rot.T
            vn_len = np.linalg.norm(vn, axis=1, keepdims=True)
            vn = vn / np.maximum(vn_len, 1e-6)
            eff_uv = np.stack([vn[:, 0] * 0.5 + 0.5, 0.5 - vn[:, 1] * 0.5], axis=1).astype(np.float32)
        else:
            eff_uv = uv

        # Compute per-vertex lighting multiplier (studio + GoldSrc wrap blend)
        if is_fullbright or is_additive:
            v_shade = np.ones((len(pos), 3), dtype=np.float32)
        else:
            v_view = eye[None, :] - pos
            v_vlen = np.linalg.norm(v_view, axis=1, keepdims=True)
            v_view = v_view / np.maximum(v_vlen, 1e-6)
            # Flip normal towards camera for double-sided readability
            ndv = np.sum(nrm * v_view, axis=1, keepdims=True)
            eff_n = np.where(ndv < 0.0, -nrm, nrm) if double_sided else nrm
            if is_flat:
                n_tri = len(pos) // 3
                p3 = pos.reshape(n_tri, 3, 3)
                fn = np.cross(p3[:, 1] - p3[:, 0], p3[:, 2] - p3[:, 0])
                fn_len = np.linalg.norm(fn, axis=1, keepdims=True)
                fn = fn / np.maximum(fn_len, 1e-6)
                eff_n = np.repeat(fn, 3, axis=0)
                ndv2 = np.sum(eff_n * v_view, axis=1, keepdims=True)
                eff_n = np.where(ndv2 < 0.0, -eff_n, eff_n)
            d_key = np.maximum(np.sum(eff_n * light_dir[None, :], axis=1), 0.0)
            d_head = np.maximum(np.sum(eff_n * v_view, axis=1), 0.0)
            d_fill = np.maximum(np.sum(eff_n * fill_dir[None, :], axis=1), 0.0)
            half_l = np.sum(eff_n * light_dir[None, :], axis=1) * 0.5 + 0.5
            s_scalar = np.clip(
                l_amb + d_key * l_dif * 0.54 + d_head * 0.26 * min(1.2, max(0.2, l_dif)) + half_l * 0.20 * min(1.2, max(0.2, l_dif)) + d_fill * 0.14,
                0.08, 1.45,
            )
            v_shade = s_scalar[:, None] * l_tint[None, :]

        scr, inv_w, valid = _project_points(pos, vp, width, height)
        n_tris = len(pos) // 3
        s3 = scr.reshape(n_tris, 3, 3)
        iw3 = inv_w.reshape(n_tris, 3)
        val3 = valid.reshape(n_tris, 3)
        uv3 = eff_uv.reshape(n_tris, 3, 2)
        sh3 = v_shade.reshape(n_tris, 3, 3)

        # Frustum & near-plane cull
        tri_ok = val3[:, 0] & val3[:, 1] & val3[:, 2]
        min_x_all = np.floor(np.min(s3[:, :, 0], axis=1)).astype(np.int32)
        max_x_all = np.ceil(np.max(s3[:, :, 0], axis=1)).astype(np.int32)
        min_y_all = np.floor(np.min(s3[:, :, 1], axis=1)).astype(np.int32)
        max_y_all = np.ceil(np.max(s3[:, :, 1], axis=1)).astype(np.int32)
        tri_ok &= (max_x_all >= 0) & (min_x_all < width) & (max_y_all >= 0) & (min_y_all < height)

        # Signed screen area (2x)
        x0, y0 = s3[:, 0, 0], s3[:, 0, 1]
        x1, y1 = s3[:, 1, 0], s3[:, 1, 1]
        x2, y2 = s3[:, 2, 0], s3[:, 2, 1]
        area2 = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)
        tri_ok &= np.abs(area2) > 0.05

        active_idx = np.nonzero(tri_ok)[0]
        if len(active_idx) == 0:
            continue

        th, tw = (tex_rgba.shape[0], tex_rgba.shape[1]) if tex_rgba is not None else (0, 0)

        for ti in active_idx:
            ax, ay, az_v = float(x0[ti]), float(y0[ti]), float(s3[ti, 0, 2])
            bx, by, bz_v = float(x1[ti]), float(y1[ti]), float(s3[ti, 1, 2])
            cx, cy, cz_v = float(x2[ti]), float(y2[ti]), float(s3[ti, 2, 2])
            a2 = float(area2[ti])

            if wireframe:
                wire_segments.append((ax, ay, bx, by))
                wire_segments.append((bx, by, cx, cy))
                wire_segments.append((cx, cy, ax, ay))

            x_lo = max(0, int(min_x_all[ti]))
            x_hi = min(width - 1, int(max_x_all[ti]))
            y_lo = max(0, int(min_y_all[ti]))
            y_hi = min(height - 1, int(max_y_all[ti]))
            if x_lo > x_hi or y_lo > y_hi:
                continue

            xs = np.arange(x_lo, x_hi + 1, dtype=np.float32) + 0.5
            ys = np.arange(y_lo, y_hi + 1, dtype=np.float32) + 0.5
            # Exact signed edge functions matching area2 = (B - A) x (C - A):
            # w0 = 1 at A, 0 on BC; w1 = 1 at B, 0 on CA; w2 = 1 at C, 0 on AB
            inv_a2 = 1.0 / a2
            w0 = ((cx - bx) * (ys[:, None] - by) - (cy - by) * (xs[None, :] - bx)) * inv_a2
            w1 = ((ax - cx) * (ys[:, None] - cy) - (ay - cy) * (xs[None, :] - cx)) * inv_a2
            w2 = 1.0 - w0 - w1

            # Handle both CW & CCW winding smoothly (double-sided GoldSrc support)
            mask = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
            if not np.any(mask):
                continue

            z_vals = w0 * az_v + w1 * bz_v + w2 * cz_v
            z_patch = zbuf[y_lo : y_hi + 1, x_lo : x_hi + 1]
            vis = mask & (z_vals < z_patch) & (z_vals >= -1.0) & (z_vals <= 1.0)
            if not np.any(vis):
                continue

            py_loc, px_loc = np.nonzero(vis)
            b0 = w0[py_loc, px_loc]
            b1 = w1[py_loc, px_loc]
            b2 = w2[py_loc, px_loc]

            # Perspective-correct interpolation weights
            pw0 = b0 * float(iw3[ti, 0])
            pw1 = b1 * float(iw3[ti, 1])
            pw2 = b2 * float(iw3[ti, 2])
            inv_pw = 1.0 / np.maximum(pw0 + pw1 + pw2, 1e-8)
            pc0, pc1, pc2 = pw0 * inv_pw, pw1 * inv_pw, pw2 * inv_pw

            if tex_rgba is not None:
                u_s = pc0 * float(uv3[ti, 0, 0]) + pc1 * float(uv3[ti, 1, 0]) + pc2 * float(uv3[ti, 2, 0])
                v_s = pc0 * float(uv3[ti, 0, 1]) + pc1 * float(uv3[ti, 1, 1]) + pc2 * float(uv3[ti, 2, 1])
                tx = np.floor(np.mod(u_s, 1.0) * tw).astype(np.int32) % tw
                ty = np.floor(np.mod(v_s, 1.0) * th).astype(np.int32) % th
                samp = tex_rgba[ty, tx]
                if is_masked:
                    keep = samp[:, 3] >= 128
                    if not np.any(keep):
                        continue
                    py_loc = py_loc[keep]
                    px_loc = px_loc[keep]
                    pc0, pc1, pc2 = pc0[keep], pc1[keep], pc2[keep]
                    samp = samp[keep]
                col = samp[:, :3].astype(np.float32)
            else:
                col = np.full((len(py_loc), 3), 185.0, dtype=np.float32)

            if not (is_fullbright or is_additive):
                sh = pc0[:, None] * sh3[ti, 0] + pc1[:, None] * sh3[ti, 1] + pc2[:, None] * sh3[ti, 2]
                col = col * sh

            gy = y_lo + py_loc
            gx = x_lo + px_loc
            if is_additive:
                fb[gy, gx] = np.clip(fb[gy, gx] + col, 0.0, 255.0)
            else:
                zbuf[gy, gx] = z_vals[py_loc, px_loc]
                fb[gy, gx] = np.clip(col, 0.0, 255.0)
            tris_rendered += 1

    if nvg_mode:
        lum = fb[:, :, 0] * 0.299 + fb[:, :, 1] * 0.587 + fb[:, :, 2] * 0.114
        fb[:, :, 0] = np.clip(lum * 0.22, 0.0, 255.0)
        fb[:, :, 1] = np.clip(lum * 1.30 + 28.0, 0.0, 255.0)
        fb[:, :, 2] = np.clip(lum * 0.26, 0.0, 255.0)

    img = Image.fromarray(np.clip(fb, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(img, "RGBA")

    if wireframe and wire_segments:
        # Cap wireframe segments on giant models so PIL draw stays instant
        step = max(1, len(wire_segments) // 18000)
        for seg in wire_segments[::step]:
            draw.line(seg, fill=(246, 196, 83, 120), width=1)

    if show_bones and mdl.bones:
        b_pts = bone_mats[:, :, 3]
        b_scr, _, b_val = _project_points(b_pts, vp, width, height)
        for bi, b in enumerate(mdl.bones):
            if not b_val[bi]:
                continue
            bx, by = float(b_scr[bi, 0]), float(b_scr[bi, 1])
            p = b.parent
            if 0 <= p < len(mdl.bones) and b_val[p]:
                px, py = float(b_scr[p, 0]), float(b_scr[p, 1])
                draw.line([(px, py), (bx, by)], fill=(80, 220, 255, 220), width=2)
            draw.ellipse([bx - 3, by - 3, bx + 3, by + 3], fill=(255, 220, 80, 240))

    if show_hitboxes and mdl.hitboxes:
        edges = (
            (0, 1), (1, 3), (3, 2), (2, 0),
            (4, 5), (5, 7), (7, 6), (6, 4),
            (0, 4), (1, 5), (2, 6), (3, 7),
        )
        for hb in mdl.hitboxes:
            if not (0 <= hb.bone < len(bone_mats)):
                continue
            bm = bone_mats[hb.bone]
            lo, hi = hb.bbmin, hb.bbmax
            corners = np.array([
                [lo[0], lo[1], lo[2]], [hi[0], lo[1], lo[2]],
                [lo[0], hi[1], lo[2]], [hi[0], hi[1], lo[2]],
                [lo[0], lo[1], hi[2]], [hi[0], lo[1], hi[2]],
                [lo[0], hi[1], hi[2]], [hi[0], hi[1], hi[2]],
            ], dtype=np.float32)
            w_corners = (corners @ bm[:, :3].T) + bm[:, 3]
            c_scr, _, c_val = _project_points(w_corners, vp, width, height)
            rgb = _HITGROUP_COLORS.get(hb.group, (200, 210, 220))
            for a, b_i in edges:
                if c_val[a] and c_val[b_i]:
                    draw.line(
                        [(float(c_scr[a, 0]), float(c_scr[a, 1])), (float(c_scr[b_i, 0]), float(c_scr[b_i, 1]))],
                        fill=(rgb[0], rgb[1], rgb[2], 215),
                        width=2,
                    )

    max_bv = mdl.max_body_value()
    if hud_label:
        font = _load_hud_font(12)
        if isinstance(hud_label, str):
            text = hud_label
        else:
            body_tag = f"  |  body={eff_body_value}/{max_bv}" if max_bv > 0 else ""
            text = (
                f"{mdl.path.name}  |  {preset.upper()} FOV {eff_fov:.0f}°{body_tag}  |  "
                f"seq #{seq_idx}:{seq_name} f{frame_idx}/{max(1, seq_frames)}  |  "
                f"{active_tris} полиг. · {len(mdl.bones)} костей"
            )
        bar_h = 24
        draw.rectangle([0, height - bar_h, width, height], fill=(10, 12, 18, 200))
        draw.text((8, height - bar_h + 5), text, fill=(235, 240, 250, 255), font=font)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    meta = {
        "file": str(mdl.path),
        "width": width,
        "height": height,
        "fov_deg": eff_fov,
        "camera_preset": preset,
        "lighting_preset": lighting_preset,
        "sequence_index": seq_idx,
        "sequence_name": seq_name,
        "frame_index": frame_idx,
        "total_frames": seq_frames,
        "body_value": eff_body_value,
        "max_body_value": max_bv,
        "active_bodyparts": active_bodyparts,
        "skin_family": skin_family,
        "triangles_active": active_tris,
        "triangles_total": mdl.total_triangles(),
        "triangles_rendered": tris_rendered,
        "elapsed_ms": elapsed_ms,
    }
    return img, meta


def render_mdl_headless_png(
    mdl_path: str | Path,
    out_png_path: str | Path,
    **kwargs: Any,
) -> dict[str, Any]:
    """Render a GoldSrc MDL headlessly and save to out_png_path."""
    img, meta = render_mdl_headless_image(mdl_path, **kwargs)
    out = Path(out_png_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, format="PNG")
    meta["out_path"] = str(out)
    meta["file_size_bytes"] = out.stat().st_size
    return meta


def render_mdl_contact_sheet_png(
    mdl_path: str | Path,
    out_png_path: str | Path,
    *,
    mode: str = "angles",
    compare_mdl_path: str | Path | None = None,
    cell_width: int = 440,
    cell_height: int = 360,
    fov_deg: float | None = None,
    goldsrc_horizontal_fov: float | None = None,
    sequence: int | str | None = "auto",
    frame: int = 0,
    animation_phase: float | None = None,
    shared_camera: bool = True,
    body_value: int | None = None,
    compare_body_value: int | None = None,
    body_values: list[int] | None = None,
    body_selection: dict[Any, int] | list[int] | None = None,
    sync_linked_bodyparts: bool = True,
    skin_family: int = 0,
    lighting_preset: str = "studio",
    show_bones: bool = False,
    show_hitboxes: bool = False,
    wireframe: bool = False,
) -> dict[str, Any]:
    """Render a 2x2 multi-angle sheet ('angles'), 4-frame animation strip ('anim_strip'),
    multi-variant Body Value grid ('body_variants'), or side-by-side comparison ('compare') PNG.

    Supports GoldSrc `body_value` (`pev_body`, matching HLAM) in all modes, plus `animation_phase` (0.0..1.0)
    and `shared_camera=True` for exact cross-model or cross-variant visual verification.
    """
    mdl = parse_mdl(mdl_path, decode_animations=False)
    is_v = mdl.path.name.lower().startswith("v_")
    mode_l = (mode or "angles").strip().lower()

    if mode_l == "compare" and (compare_mdl_path or compare_body_value is not None):
        mdl_b = parse_mdl(compare_mdl_path, decode_animations=False) if compare_mdl_path else mdl
        preset = "fpv" if is_v else "iso"
        bv_a = body_value
        bv_b = compare_body_value if compare_body_value is not None else body_value

        # Resolve normalized phase frames for both models cleanly
        seq_a = _resolve_sequence_index(mdl, sequence)
        seq_b = _resolve_sequence_index(mdl_b, sequence)
        nf_a = max(1, mdl.sequences[seq_a].numframes) if mdl.sequences else 1
        nf_b = max(1, mdl_b.sequences[seq_b].numframes) if mdl_b.sequences else 1
        if animation_phase is not None:
            ph = max(0.0, min(1.0, float(animation_phase)))
            f_a = int(round(ph * max(0, nf_a - 1)))
            f_b = int(round(ph * max(0, nf_b - 1)))
        else:
            f_a = int(frame) % nf_a
            f_b = int(frame) % nf_b

        sel_a, eff_bv_a = _resolve_body_selection(mdl, body_value=bv_a, body_selection=body_selection, sync_linked_bodyparts=sync_linked_bodyparts)
        sel_b, eff_bv_b = _resolve_body_selection(mdl_b, body_value=bv_b, body_selection=(None if compare_body_value is not None else body_selection), sync_linked_bodyparts=sync_linked_bodyparts)

        union_bounds = None
        if shared_camera and preset != "fpv":
            _, b_a = _collect_skinned_batches(mdl, compute_goldsrc_bone_matrices_np(mdl, seq_a, f_a), body_selection=sel_a, skin_family=skin_family)
            _, b_b = _collect_skinned_batches(mdl_b, compute_goldsrc_bone_matrices_np(mdl_b, seq_b, f_b), body_selection=sel_b, skin_family=skin_family)
            union_bounds = np.concatenate([np.minimum(b_a[:3], b_b[:3]), np.maximum(b_a[3:], b_b[3:])])

        phase_tag = f" · phase {animation_phase:.2f}" if animation_phase is not None else ""
        btag_a = f" · body={eff_bv_a}" if (eff_bv_a > 0 or eff_bv_b > 0 or mdl.max_body_value() > 0) else ""
        btag_b = f" · body={eff_bv_b}" if (eff_bv_a > 0 or eff_bv_b > 0 or mdl_b.max_body_value() > 0) else ""
        img_a, meta_a = render_mdl_headless_image(
            mdl, width=cell_width, height=cell_height, fov_deg=fov_deg,
            goldsrc_horizontal_fov=goldsrc_horizontal_fov,
            camera_preset=preset, sequence=seq_a, frame=f_a,
            body_value=eff_bv_a, skin_family=skin_family,
            override_bounds=union_bounds,
            lighting_preset=lighting_preset, show_bones=show_bones,
            show_hitboxes=show_hitboxes, wireframe=wireframe,
            hud_label=f"A: {mdl.path.name}{btag_a} (f{f_a}/{nf_a}{phase_tag})",
        )
        img_b, meta_b = render_mdl_headless_image(
            mdl_b, width=cell_width, height=cell_height, fov_deg=fov_deg,
            goldsrc_horizontal_fov=goldsrc_horizontal_fov,
            camera_preset=preset, sequence=seq_b, frame=f_b,
            body_value=eff_bv_b, skin_family=skin_family,
            override_bounds=union_bounds,
            lighting_preset=lighting_preset, show_bones=show_bones,
            show_hitboxes=show_hitboxes, wireframe=wireframe,
            hud_label=f"B: {mdl_b.path.name}{btag_b} (f{f_b}/{nf_b}{phase_tag})",
        )
        sheet = Image.new("RGB", (cell_width * 2 + 4, cell_height), (246, 196, 83))
        sheet.paste(img_a, (0, 0))
        sheet.paste(img_b, (cell_width + 4, 0))
        out = Path(out_png_path).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out, format="PNG")
        return {
            "mode": "compare",
            "out_path": str(out),
            "width": sheet.width,
            "height": sheet.height,
            "shared_camera": bool(shared_camera),
            "animation_phase": animation_phase,
            "body_value_a": eff_bv_a,
            "body_value_b": eff_bv_b,
            "before": meta_a,
            "after": meta_b,
            "delta_tris": mdl_b.total_triangles() - mdl.total_triangles(),
            "delta_bytes": mdl_b.file_size - mdl.file_size,
        }

    if mode_l == "body_variants":
        if body_values:
            bvs = [max(0, int(v)) for v in body_values[:16]]
        else:
            bvs = [v["body_value"] for v in mdl.enumerate_body_variants(max_items=16)]
        if not bvs:
            bvs = [0]

        seq_idx = _resolve_sequence_index(mdl, sequence)
        nf = max(1, mdl.sequences[seq_idx].numframes) if mdl.sequences else 1
        f_i = int(round(max(0.0, min(1.0, float(animation_phase))) * max(0, nf - 1))) if animation_phase is not None else (int(frame) % nf)
        preset = "fpv" if is_v else "iso"

        union_bounds = None
        if shared_camera and preset != "fpv":
            bm = compute_goldsrc_bone_matrices_np(mdl, seq_idx, f_i)
            for bv in bvs:
                _, bb = _collect_skinned_batches(mdl, bm, body_selection=mdl.decode_body_value(bv), skin_family=skin_family)
                if union_bounds is None:
                    union_bounds = bb.copy()
                else:
                    union_bounds = np.concatenate([np.minimum(union_bounds[:3], bb[:3]), np.maximum(union_bounds[3:], bb[3:])])

        cells_v: list[Image.Image] = []
        metas_v: list[dict[str, Any]] = []
        for bv in bvs:
            sel = mdl.decode_body_value(bv)
            part_names = []
            for bp, sm_i in zip(mdl.bodyparts, sel):
                if len(bp.submodels) > 1:
                    nm = bp.submodels[sm_i].name
                    if nm not in part_names:
                        part_names.append(nm)
            tag = ", ".join(part_names[:3])
            lbl = f"body={bv}" + (f" · {tag}" if tag else "")
            im, mt = render_mdl_headless_image(
                mdl, width=cell_width, height=cell_height, fov_deg=fov_deg,
                goldsrc_horizontal_fov=goldsrc_horizontal_fov,
                camera_preset=preset, sequence=seq_idx, frame=f_i,
                body_value=bv, skin_family=skin_family,
                override_bounds=union_bounds,
                lighting_preset=lighting_preset, show_bones=show_bones,
                show_hitboxes=show_hitboxes, wireframe=wireframe,
                hud_label=lbl,
            )
            cells_v.append(im)
            metas_v.append(mt)

        n_c = len(cells_v)
        cols = 1 if n_c == 1 else (2 if n_c <= 4 else (3 if n_c <= 9 else 4))
        rows = (n_c + cols - 1) // cols
        pad = 4
        sheet = Image.new("RGB", (cell_width * cols + pad * (cols - 1), cell_height * rows + pad * (rows - 1)), (32, 38, 50))
        for idx, im in enumerate(cells_v):
            r, c = divmod(idx, cols)
            sheet.paste(im, (c * (cell_width + pad), r * (cell_height + pad)))
        out = Path(out_png_path).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out, format="PNG")
        return {
            "mode": "body_variants",
            "out_path": str(out),
            "width": sheet.width,
            "height": sheet.height,
            "body_values": bvs,
            "max_body_value": mdl.max_body_value(),
            "shared_camera": bool(shared_camera),
            "cells": metas_v,
        }

    cells: list[Image.Image] = []
    metas: list[dict[str, Any]] = []
    if mode_l == "anim_strip":
        seq_idx = _resolve_sequence_index(mdl, sequence)
        nf = max(1, mdl.sequences[seq_idx].numframes) if mdl.sequences else 1
        frames = [int(round(i * (nf - 1) / 3.0)) for i in range(4)]
        preset = "fpv" if is_v else "iso"
        for f_i in frames:
            im, mt = render_mdl_headless_image(
                mdl, width=cell_width, height=cell_height, fov_deg=fov_deg,
                goldsrc_horizontal_fov=goldsrc_horizontal_fov,
                camera_preset=preset, sequence=seq_idx, frame=f_i,
                body_value=body_value, body_selection=body_selection,
                sync_linked_bodyparts=sync_linked_bodyparts, skin_family=skin_family,
                lighting_preset=lighting_preset, show_bones=show_bones,
                show_hitboxes=show_hitboxes, wireframe=wireframe,
            )
            cells.append(im)
            metas.append(mt)
    else:
        presets = ["fpv", "iso", "right", "top"] if is_v else ["iso", "front", "right", "back"]
        for pr in presets:
            im, mt = render_mdl_headless_image(
                mdl, width=cell_width, height=cell_height, fov_deg=fov_deg,
                goldsrc_horizontal_fov=goldsrc_horizontal_fov,
                camera_preset=pr, sequence=sequence, frame=frame,
                animation_phase=animation_phase,
                body_value=body_value, body_selection=body_selection,
                sync_linked_bodyparts=sync_linked_bodyparts, skin_family=skin_family,
                lighting_preset=lighting_preset, show_bones=show_bones,
                show_hitboxes=show_hitboxes, wireframe=wireframe,
            )
            cells.append(im)
            metas.append(mt)

    pad = 4
    sheet = Image.new("RGB", (cell_width * 2 + pad, cell_height * 2 + pad), (32, 38, 50))
    coords = [(0, 0), (cell_width + pad, 0), (0, cell_height + pad), (cell_width + pad, cell_height + pad)]
    for im, (px, py) in zip(cells, coords):
        sheet.paste(im, (px, py))

    out = Path(out_png_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, format="PNG")
    return {
        "mode": mode_l,
        "out_path": str(out),
        "width": sheet.width,
        "height": sheet.height,
        "cells": metas,
    }
