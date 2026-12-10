"""v1.5.0 Pro Core Tools:
  1. Weapon Inspect Animation Generator, Sequence Donor Transfer & Sequence Manager (CS 1.6 v_*.mdl)
  3. Procedural CS:GO-Style Weapon Skin Generator (8 finishes + Wear/Float + Multi-Skin pev_skin Pack)
  7. Deep MDL Diff Inspector (Original vs Mod structural, animation, event, hitbox, texture & limit audit)
"""

from __future__ import annotations

import math
import re
import shutil
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from sparta_studio.app_info import (
    STUDIO_NF_ADDITIVE,
    STUDIO_NF_CHROME,
    STUDIO_NF_FLATSHADE,
    STUDIO_NF_FULLBRIGHT,
    STUDIO_NF_MASKED,
)
from sparta_studio.core.mdl_v10 import MdlModel, decode_texture_flags, parse_mdl, patch_mdl_binary
from sparta_studio.core.smd_qc import (
    SmdData,
    compile_qc,
    decompile_mdl,
    extract_texrendermode_flags,
    parse_qc_reference_smds,
    parse_smd,
    sanitize_qc_for_goldsrc,
    write_smd,
)
from sparta_studio.core.team_recolor import quantize_to_goldsrc
from sparta_studio.core.v14_tools import (
    HITGROUP_NAMES,
    _compute_true_skinned_bbox,
    _eval_bone_mats_frame,
    _hitbox_world_aabb,
    _pick_standing_seq_index,
)
from sparta_studio.core.validator import validate_mdl


# ===========================================================================
# FEATURE 1: WEAPON INSPECT ANIMATION GENERATOR & SEQUENCE DONOR TRANSFER
# ===========================================================================

INSPECT_PRESETS: list[tuple[str, str]] = [
    ("csgo_showcase", "CS:GO Классический осмотр (левый бок → правый бок → возврат, 90 кадр.)"),
    ("spin_360", "Трюк / Поворот 360° (эффектный оборот для ножа / пистолета, 75 кадр.)"),
    ("slow_tilt", "Плавный осмотр (спокойный показ для AWP / пулемёта, 105 кадр.)"),
]


def _euler_to_mat3(rx: float, ry: float, rz: float) -> np.ndarray:
    """GoldSrc SMD Euler ZYX convention: R = Rz(rz) @ Ry(ry) @ Rx(rx)."""
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    Rx = np.array([[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]], dtype=np.float64)
    Ry = np.array([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]], dtype=np.float64)
    Rz = np.array([[cz, -sz, 0.0], [sz, cz, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    return Rz @ Ry @ Rx


def _mat3_to_euler(R: np.ndarray) -> tuple[float, float, float]:
    """Inverse of _euler_to_mat3 (R = Rz(rz) @ Ry(ry) @ Rx(rx)), gimbal-safe."""
    s = max(-1.0, min(1.0, float(-R[2, 0])))
    ry = math.asin(s)
    cy = math.cos(ry)
    if abs(cy) > 1e-6:
        rx = math.atan2(float(R[2, 1]), float(R[2, 2]))
        rz = math.atan2(float(R[1, 0]), float(R[0, 0]))
    else:
        rx = math.atan2(float(-R[1, 2]), float(R[1, 1]))
        rz = 0.0
    return rx, ry, rz


def _smoothstep(t: float) -> float:
    t = max(0.0, min(1.0, float(t)))
    return t * t * (3.0 - 2.0 * t)


def _eval_keyframe_track(keys: list[tuple[float, list[float]]], u: float) -> list[float]:
    """Smooth Hermite interpolation across normalized keyframe tuples (t_norm, [vals...])."""
    u = max(0.0, min(1.0, float(u)))
    if u <= keys[0][0]:
        return list(keys[0][1])
    if u >= keys[-1][0]:
        return list(keys[-1][1])
    for i in range(len(keys) - 1):
        t0, v0 = keys[i]
        t1, v1 = keys[i + 1]
        if t0 <= u <= t1:
            local = _smoothstep((u - t0) / max(1e-6, t1 - t0))
            return [a + (b - a) * local for a, b in zip(v0, v1)]
    return list(keys[-1][1])


def _parse_smd_frames(skel_lines: list[str]) -> list[dict[int, list[float]]]:
    """Parse SMD skeleton lines into a list of per-frame {bone_id: [x,y,z,rx,ry,rz]} dicts."""
    frames: list[dict[int, list[float]]] = []
    cur: dict[int, list[float]] | None = None
    for ln in skel_lines:
        s = ln.strip()
        if not s:
            continue
        if s.lower().startswith("time"):
            cur = {}
            frames.append(cur)
            continue
        parts = s.split()
        if len(parts) >= 7 and cur is not None:
            try:
                bid = int(parts[0])
                vals = [float(parts[k]) for k in range(1, 7)]
                cur[bid] = vals
            except ValueError:
                continue
    return frames


def _serialize_smd_frames(frames: list[dict[int, list[float]]]) -> list[str]:
    lines: list[str] = []
    for fi, fd in enumerate(frames):
        lines.append(f"time {fi}")
        for bid in sorted(fd.keys()):
            x, y, z, rx, ry, rz = fd[bid]
            lines.append(f"  {bid} {x:.6f} {y:.6f} {z:.6f} {rx:.6f} {ry:.6f} {rz:.6f}")
    return lines


def _extract_sequence_blocks_from_qc(qc_text: str) -> list[dict[str, Any]]:
    """Parse all $sequence blocks from QC text with exact start/end line spans, label, smd_ref, fps, events."""
    lines = qc_text.splitlines()
    blocks: list[dict[str, Any]] = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s.lower().startswith("$sequence"):
            start = i
            m = re.match(r'^\$sequence\s+"([^"]+)"(?:\s+"([^"]+)")?', s, re.IGNORECASE)
            if not m:
                m = re.match(r'^\$sequence\s+(\S+)(?:\s+"([^"]+)")?', s, re.IGNORECASE)
            label = m.group(1) if m else f"seq_{len(blocks)}"
            smd_ref = (m.group(2) or "") if m else ""
            depth = s.count("{") - s.count("}")
            end = i + 1
            if depth > 0:
                while end < len(lines) and depth > 0:
                    depth += lines[end].count("{") - lines[end].count("}")
                    end += 1
            elif end < len(lines) and lines[end].strip().startswith("{"):
                depth = 0
                while end < len(lines):
                    depth += lines[end].count("{") - lines[end].count("}")
                    end += 1
                    if depth <= 0:
                        break
            block_txt = "\n".join(lines[start:end])
            # mdldec often places the animation SMD path on the line AFTER '$sequence "name" {'!
            if not smd_ref:
                for bl in lines[start + 1 : end]:
                    bs = bl.strip()
                    if not bs or bs.startswith("{") or bs.startswith("}") or "event" in bs.lower():
                        continue
                    mq = re.match(r'^"([^"]+)"', bs)
                    if mq:
                        smd_ref = mq.group(1)
                        break
            m_fps = re.search(r"\bfps\s+([0-9]+(?:\.[0-9]+)?)", block_txt, re.IGNORECASE)
            fps = float(m_fps.group(1)) if m_fps else 30.0
            blocks.append({
                "index": len(blocks),
                "label": label,
                "smd_ref": smd_ref,
                "fps": fps,
                "start_line": start,
                "end_line": end,
                "text": block_txt,
            })
            i = end
            continue
        i += 1
    return blocks


def _resolve_anim_smd_path(qc_dir: Path, smd_ref: str) -> Path | None:
    cand_name = smd_ref if smd_ref.lower().endswith(".smd") else f"{smd_ref}.smd"
    for p in (qc_dir / cand_name, qc_dir / "anims" / cand_name, qc_dir / Path(cand_name).name):
        if p.is_file():
            return p
    return None


def generate_inspect_animation_for_mdl(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    preset: str = "csgo_showcase",
    seq_name: str = "inspect",
    fps: float = 30.0,
    num_frames: int = 90,
    intensity: float = 1.0,
    replace_existing: bool = True,
) -> dict[str, Any]:
    """
    Generate a smooth, 100% rigid-hand-safe weapon 'inspect' animation directly inside ANY CS 1.6 v_*.mdl!
    Transforms ALL root bones (parent == -1, e.g. both Bone04 hands + Bone01 weapon in Steam CS 1.6)
    around the shared weapon center pivot so hands NEVER detach from the gun and frames 0 & N-1
    seamlessly match idle1 frame 0!
    """
    src = Path(mdl_path).resolve()
    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    dec = decompile_mdl(src, work / "insp_dec")
    qc_p: Path = dec["qc_path"]
    raw_qc = qc_p.read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)
    seq_blocks = _extract_sequence_blocks_from_qc(raw_qc)
    if not seq_blocks:
        raise RuntimeError("В QC-файле не найдено ни одной секвенции $sequence.")

    # Pick idle sequence as exact starting/ending rest pose
    idle_blk = next(
        (b for b in seq_blocks if any(k in b["label"].lower() for k in ("idle1", "idle"))),
        seq_blocks[0],
    )
    idle_smd_p = _resolve_anim_smd_path(dec["out_dir"], idle_blk["smd_ref"])
    if idle_smd_p is None:
        raise FileNotFoundError(f"Не найден SMD-файл базовой анимации '{idle_blk['smd_ref']}'.")
    idle_smd = parse_smd(idle_smd_p)
    idle_frames = _parse_smd_frames(idle_smd.skeleton_lines)
    if not idle_frames:
        raise RuntimeError(f"В базовой анимации '{idle_smd_p.name}' нет кадров скелета.")
    base_pose = idle_frames[0]

    # Compute exact weapon visual pivot in SMD coordinates (center of reference mesh vertices)
    ref_pts: list[list[float]] = []
    for r in parse_qc_reference_smds(qc_p):
        sp = r.get("smd_path")
        if sp and sp.is_file():
            rsmd = parse_smd(sp)
            for tri in rsmd.triangles:
                for v in tri.verts:
                    ref_pts.append(v.pos)
    if ref_pts:
        arr_p = np.asarray(ref_pts, dtype=np.float64)
        pivot = 0.5 * (arr_p.min(axis=0) + arr_p.max(axis=0))
    else:
        root_pts = [base_pose[nd.index][:3] for nd in idle_smd.nodes if nd.parent == -1 and nd.index in base_pose]
        pivot = np.mean(root_pts, axis=0) if root_pts else np.zeros(3, dtype=np.float64)

    # Identify all root bones (parent == -1) so multi-root CS 1.6 viewmodels stay 100% rigid together!
    root_ids = [nd.index for nd in idle_smd.nodes if nd.parent == -1]
    if not root_ids and idle_smd.nodes:
        root_ids = [idle_smd.nodes[0].index]

    # Pre-cache base 4x4 transforms of root bones
    root_base_mats: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    for rid in root_ids:
        vals = base_pose.get(rid, [0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        R0 = _euler_to_mat3(vals[3], vals[4], vals[5])
        t0 = np.array(vals[:3], dtype=np.float64)
        root_base_mats[rid] = (R0, t0)

    # Keyframe tracks in SMD axes:
    # Remember studiomdl rotates SMD by +90 deg Z into MDL:
    #   +X_smd = +Y_mdl (left), -Y_smd = +X_mdl (forward along barrel), +Z_smd = +Z_mdl (up)
    # Track values: [dx_smd, dy_smd, dz_smd, rot_x_deg, rot_y_deg (barrel roll), rot_z_deg (yaw)]
    sc = max(0.25, min(2.0, float(intensity)))
    if preset == "spin_360":
        keys = [
            (0.00, [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]),
            (0.18, [1.8 * sc, 1.5 * sc, 1.6 * sc, 12.0 * sc, 60.0, 14.0 * sc]),
            (0.50, [2.4 * sc, 2.0 * sc, 2.2 * sc, 16.0 * sc, 180.0, 18.0 * sc]),
            (0.82, [1.6 * sc, 1.2 * sc, 1.4 * sc, 10.0 * sc, 300.0, 10.0 * sc]),
            (1.00, [0.0, 0.0, 0.0, 0.0, 360.0, 0.0]),
        ]
    elif preset == "slow_tilt":
        keys = [
            (0.00, [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]),
            (0.28, [2.4 * sc, 1.6 * sc, 1.0 * sc, 10.0 * sc, -26.0 * sc, 24.0 * sc]),
            (0.52, [2.6 * sc, 1.8 * sc, 1.1 * sc, 11.0 * sc, -28.0 * sc, 26.0 * sc]),
            (0.78, [1.0 * sc, 0.8 * sc, 0.5 * sc, -6.0 * sc, 22.0 * sc, -12.0 * sc]),
            (1.00, [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]),
        ]
    else:  # csgo_showcase
        keys = [
            (0.00, [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]),
            (0.22, [3.2 * sc, 2.0 * sc, 1.4 * sc, 14.0 * sc, -36.0 * sc, 34.0 * sc]),
            (0.46, [3.4 * sc, 2.2 * sc, 1.5 * sc, 15.0 * sc, -40.0 * sc, 38.0 * sc]),
            (0.70, [1.4 * sc, 1.2 * sc, 0.9 * sc, -10.0 * sc, 38.0 * sc, -18.0 * sc]),
            (0.84, [1.2 * sc, 1.0 * sc, 0.7 * sc, -8.0 * sc, 32.0 * sc, -14.0 * sc]),
            (1.00, [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]),
        ]

    nf = max(15, min(240, int(num_frames)))
    out_frames: list[dict[int, list[float]]] = []
    for fi in range(nf):
        u = fi / float(max(1, nf - 1))
        dx, dy, dz, ax_d, ay_d, az_d = _eval_keyframe_track(keys, u)
        R_delta = _euler_to_mat3(math.radians(ax_d), math.radians(ay_d), math.radians(az_d))
        d_pos = np.array([dx, dy, dz], dtype=np.float64)

        frame_dict: dict[int, list[float]] = {bid: list(vals) for bid, vals in base_pose.items()}
        for rid in root_ids:
            R0, t0 = root_base_mats[rid]
            R_new = R_delta @ R0
            t_new = pivot + d_pos + R_delta @ (t0 - pivot)
            rx_n, ry_n, rz_n = _mat3_to_euler(R_new)
            frame_dict[rid] = [float(t_new[0]), float(t_new[1]), float(t_new[2]), rx_n, ry_n, rz_n]
        out_frames.append(frame_dict)

    safe_seq = re.sub(r"[^A-Za-z0-9_\-]", "_", seq_name.strip()) or "inspect"
    anim_dir = dec["anim_dir"]
    anim_dir.mkdir(parents=True, exist_ok=True)
    insp_smd_path = anim_dir / f"{safe_seq}.smd"
    write_smd(insp_smd_path, SmdData(idle_smd.nodes, _serialize_smd_frames(out_frames), []))

    rel_ref = f"anims/{safe_seq}" if anim_dir != dec["out_dir"] else safe_seq
    new_seq_line = f'$sequence "{safe_seq}" "{rel_ref}" fps {max(5.0, min(120.0, float(fps))):.1f}'

    # Replace existing sequence with same name or append at end (NEVER shift existing CS 1.6 sequence indices!)
    qc_lines = raw_qc.splitlines()
    existing_blk = next((b for b in seq_blocks if b["label"].lower() == safe_seq.lower()), None)
    if existing_blk is not None and replace_existing:
        qc_lines[existing_blk["start_line"] : existing_blk["end_line"]] = [new_seq_line]
    else:
        qc_lines.append("")
        qc_lines.append(new_seq_line)

    new_qc = "\n".join(qc_lines) + "\n"
    qc_p.write_bytes(
        sanitize_qc_for_goldsrc(new_qc, modelname=out_t.name)
        .replace("\r\n", "\n")
        .encode("latin-1", errors="replace")
    )
    comp = compile_qc(qc_p, cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=src)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка компиляции анимации осмотра:\n{comp['hint']}\n{comp['log'][-1200:]}")

    shutil.copy2(comp["mdl_path"], out_t)
    out_mdl = parse_mdl(out_t, decode_animations=True)
    insp_idx = next((s.index for s in out_mdl.sequences if s.label.lower() == safe_seq.lower()), len(out_mdl.sequences) - 1)
    val = validate_mdl(out_mdl)

    amxx_snippet = (
        f"// Вставьте индекс анимации '{safe_seq}' в ваш плагин осмотра оружия (CS 1.6 AMXX 1.10 + ReAPI):\n"
        f"const WEAPON_INSPECT_SEQ = {insp_idx}; // {out_t.name} ({nf} кадров @ {fps:.0f} FPS)\n"
        f"// Отправка игроку: set_entvar(id, var_weaponanim, WEAPON_INSPECT_SEQ);\n"
        f"// message_begin(MSG_ONE_UNRELIABLE, SVC_WEAPONANIM, _, id); write_byte(WEAPON_INSPECT_SEQ); write_byte(0); message_end();"
    )

    return {
        "mdl_path": str(out_t),
        "mdl_size": out_t.stat().st_size,
        "seq_name": safe_seq,
        "seq_index": insp_idx,
        "total_sequences": len(out_mdl.sequences),
        "num_frames": nf,
        "fps": float(fps),
        "root_bones_animated": len(root_ids),
        "validation": val,
        "amxx_snippet": amxx_snippet,
    }


def transfer_sequence_between_mdls(
    target_mdl_path: str | Path,
    donor_mdl_path: str | Path,
    donor_seq_index: int,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    new_seq_name: str | None = None,
    replace_existing: bool = True,
) -> dict[str, Any]:
    """
    Transfer a specific animation sequence (including its frames, FPS & { event 5004 ... } sounds)
    from a donor MDL onto a target MDL by matching bone names (unmatched bones keep target's idle pose).
    """
    tgt_p = Path(target_mdl_path).resolve()
    don_p = Path(donor_mdl_path).resolve()
    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    dec_t = decompile_mdl(tgt_p, work / "tgt_dec")
    dec_d = decompile_mdl(don_p, work / "don_dec")

    tgt_qc_p: Path = dec_t["qc_path"]
    tgt_qc = tgt_qc_p.read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(tgt_qc)
    tgt_blocks = _extract_sequence_blocks_from_qc(tgt_qc)

    don_qc = dec_d["qc_path"].read_text(encoding="latin-1", errors="replace")
    don_blocks = _extract_sequence_blocks_from_qc(don_qc)
    if not (0 <= donor_seq_index < len(don_blocks)):
        raise IndexError(f"Индекс секвенции донора {donor_seq_index} вне диапазона (0..{len(don_blocks)-1}).")

    d_blk = don_blocks[donor_seq_index]
    d_smd_p = _resolve_anim_smd_path(dec_d["out_dir"], d_blk["smd_ref"])
    if d_smd_p is None:
        raise FileNotFoundError(f"SMD донора '{d_blk['smd_ref']}' не найден.")
    d_smd = parse_smd(d_smd_p)
    d_frames = _parse_smd_frames(d_smd.skeleton_lines)
    if not d_frames:
        raise RuntimeError(f"В секвенции донора '{d_blk['label']}' нет кадров.")

    # Load target's idle pose for fallback on unmatched bones
    t_idle_blk = next((b for b in tgt_blocks if "idle" in b["label"].lower()), tgt_blocks[0])
    t_idle_smd_p = _resolve_anim_smd_path(dec_t["out_dir"], t_idle_blk["smd_ref"])
    if t_idle_smd_p is None:
        raise FileNotFoundError("Не найден базовый SMD целевой модели.")
    t_smd = parse_smd(t_idle_smd_p)
    t_frames = _parse_smd_frames(t_smd.skeleton_lines)
    t_rest = t_frames[0] if t_frames else {nd.index: [0.0] * 6 for nd in t_smd.nodes}

    # Map donor bone index -> target bone index by bone name (case-insensitive)
    don_name_to_idx = {nd.name.lower(): nd.index for nd in d_smd.nodes}
    tgt_to_don: dict[int, int] = {}
    for tnd in t_smd.nodes:
        di = don_name_to_idx.get(tnd.name.lower())
        if di is not None:
            tgt_to_don[tnd.index] = di

    remapped_frames: list[dict[int, list[float]]] = []
    for df in d_frames:
        nf_dict: dict[int, list[float]] = {}
        for tnd in t_smd.nodes:
            di = tgt_to_don.get(tnd.index)
            if di is not None and di in df:
                nf_dict[tnd.index] = list(df[di])
            else:
                nf_dict[tnd.index] = list(t_rest.get(tnd.index, [0.0] * 6))
        remapped_frames.append(nf_dict)

    final_name = re.sub(r"[^A-Za-z0-9_\-]", "_", (new_seq_name or d_blk["label"]).strip()) or "transferred_seq"
    anim_dir = dec_t["anim_dir"]
    anim_dir.mkdir(parents=True, exist_ok=True)
    out_smd_p = anim_dir / f"{final_name}.smd"
    write_smd(out_smd_p, SmdData(t_smd.nodes, _serialize_smd_frames(remapped_frames), []))

    # Preserve events & flags from donor $sequence block while substituting target name & smd_ref
    rel_ref = f"anims/{final_name}" if anim_dir != dec_t["out_dir"] else final_name
    ev_lines = [ln.strip() for ln in d_blk["text"].splitlines() if "{ event" in ln.lower() or "{event" in ln.lower()]
    is_loop = bool(re.search(r"\bloop\b", d_blk["text"], re.IGNORECASE))
    loop_tok = " loop" if is_loop else ""
    if ev_lines:
        seq_block_str = "\n".join([
            f'$sequence "{final_name}" "{rel_ref}" fps {d_blk["fps"]:.1f}{loop_tok} {{',
            *[f"\t{ev}" for ev in ev_lines],
            "}",
        ])
    else:
        seq_block_str = f'$sequence "{final_name}" "{rel_ref}" fps {d_blk["fps"]:.1f}{loop_tok}'

    qc_lines = tgt_qc.splitlines()
    existing_blk = next((b for b in tgt_blocks if b["label"].lower() == final_name.lower()), None)
    if existing_blk is not None and replace_existing:
        qc_lines[existing_blk["start_line"] : existing_blk["end_line"]] = seq_block_str.splitlines()
    else:
        qc_lines.append("")
        qc_lines.extend(seq_block_str.splitlines())

    tgt_qc_p.write_bytes(
        sanitize_qc_for_goldsrc("\n".join(qc_lines) + "\n", modelname=out_t.name)
        .replace("\r\n", "\n")
        .encode("latin-1", errors="replace")
    )
    comp = compile_qc(tgt_qc_p, cwd=dec_t["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=tgt_p)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка пересборки после переноса анимации:\n{comp['hint']}\n{comp['log'][-1200:]}")

    shutil.copy2(comp["mdl_path"], out_t)
    out_mdl = parse_mdl(out_t, decode_animations=True)
    new_idx = next((s.index for s in out_mdl.sequences if s.label.lower() == final_name.lower()), len(out_mdl.sequences) - 1)
    return {
        "mdl_path": str(out_t),
        "seq_name": final_name,
        "seq_index": new_idx,
        "matched_bones": len(tgt_to_don),
        "total_target_bones": len(t_smd.nodes),
        "frames": len(remapped_frames),
        "events_copied": len(ev_lines),
        "validation": validate_mdl(out_mdl),
    }


def manage_mdl_sequence_action(
    mdl_path: str | Path,
    seq_index: int,
    action: str,  # "reverse" | "delete" | "rename"
    work_dir: str | Path,
    out_mdl_path: str | Path,
    new_name: str = "",
) -> dict[str, Any]:
    """Reverse, rename, or delete a sequence cleanly via QC recompile."""
    src = Path(mdl_path).resolve()
    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    dec = decompile_mdl(src, work / "seq_mgr")
    qc_p: Path = dec["qc_path"]
    raw_qc = qc_p.read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)
    blocks = _extract_sequence_blocks_from_qc(raw_qc)
    if not (0 <= seq_index < len(blocks)):
        raise IndexError(f"Секвенция #{seq_index} не найдена.")

    blk = blocks[seq_index]
    qc_lines = raw_qc.splitlines()

    if action == "delete":
        if len(blocks) <= 1:
            raise ValueError("Нельзя удалить единственную анимацию модели.")
        del qc_lines[blk["start_line"] : blk["end_line"]]
    elif action == "rename":
        clean_n = re.sub(r"[^A-Za-z0-9_\-]", "_", new_name.strip())
        if not clean_n:
            raise ValueError("Укажите корректное латинское имя секвенции.")
        first_ln = qc_lines[blk["start_line"]]
        qc_lines[blk["start_line"]] = re.sub(
            r'^(\s*\$sequence\s+)(?:"[^"]+"|\S+)',
            rf'\1"{clean_n}"',
            first_ln,
            count=1,
            flags=re.IGNORECASE,
        )
    elif action == "reverse":
        sp = _resolve_anim_smd_path(dec["out_dir"], blk["smd_ref"])
        if sp is None:
            raise FileNotFoundError(f"SMD-файл '{blk['smd_ref']}' не найден.")
        smd = parse_smd(sp)
        frames = _parse_smd_frames(smd.skeleton_lines)
        if len(frames) >= 2:
            frames.reverse()
            write_smd(sp, SmdData(smd.nodes, _serialize_smd_frames(frames), []))
    else:
        raise ValueError(f"Неизвестное действие: {action}")

    qc_p.write_bytes(
        sanitize_qc_for_goldsrc("\n".join(qc_lines) + "\n", modelname=out_t.name)
        .replace("\r\n", "\n")
        .encode("latin-1", errors="replace")
    )
    comp = compile_qc(qc_p, cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=src)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка пересборки секвенций:\n{comp['hint']}\n{comp['log'][-1000:]}")

    shutil.copy2(comp["mdl_path"], out_t)
    out_mdl = parse_mdl(out_t, decode_animations=True)
    return {
        "mdl_path": str(out_t),
        "action": action,
        "total_sequences": len(out_mdl.sequences),
        "validation": validate_mdl(out_mdl),
    }


# ===========================================================================
# FEATURE 3: CS:GO-STYLE WEAPON SKIN GENERATOR & MULTI-SKIN PACK (pev_skin)
# ===========================================================================

HAND_TEXTURE_KEYWORDS = (
    "glove", "view_skin", "v_skin", "finger", "sleeve", "wrist",
    "view_hand", "v_hand", "hands", "c_arms", "t_arms", "ct_arms", "arm_skin", "palm", "thumb",
)
WEAPON_PART_EXCEPTIONS = ("handle", "handguard", "forearm", "forend", "carrying_handle")


def is_hand_texture_name(name: str) -> bool:
    low = Path(name).stem.lower()
    if any(ex in low for ex in WEAPON_PART_EXCEPTIONS):
        return False
    if low in ("hand", "arm", "arms", "skin"):
        return True
    return any(k in low for k in HAND_TEXTURE_KEYWORDS)


SKIN_FINISH_PRESETS: dict[str, dict[str, Any]] = {
    "fade": {
        "name_ru": "Fade (Градиент CS:GO)",
        "tag": "fade",
        "desc": "Фирменный металлический градиент фиолетовый → маджента → золото",
    },
    "doppler_ruby": {
        "name_ru": "Doppler Ruby (Рубин)",
        "tag": "ruby",
        "desc": "Глубокий глянцевый рубиново-алый мраморный узор",
    },
    "doppler_sapphire": {
        "name_ru": "Doppler Sapphire (Сапфир)",
        "tag": "sapph",
        "desc": "Кристальный королевско-синий и циановый узор Doppler",
    },
    "gold_arabesque": {
        "name_ru": "Gold Arabesque (Золото VIP)",
        "tag": "gold",
        "desc": "Шлифованное 24-каратное золото с металлической гравировкой",
    },
    "sparta_carbon": {
        "name_ru": "SPARTA Carbon (Карбон + Акцент)",
        "tag": "carb",
        "desc": "Тканый твил-карбон с фирменными красно-золотыми полосами SPARTA",
    },
    "digital_camo": {
        "name_ru": "Digital Tactical Camo (Камуфляж)",
        "tag": "camo",
        "desc": "Пиксельный тактический камуфляж (настраиваемый Seed)",
    },
    "cyber_neon": {
        "name_ru": "Cyberpunk Neon (Неон)",
        "tag": "neon",
        "desc": "Тёмный матовый корпус с яркими цианово-неоновыми линиями",
    },
    "case_hardened": {
        "name_ru": "Case Hardened (Поверхностная закалка)",
        "tag": "ch",
        "desc": "Органические переливы Blue Gem, фиолета и закалённой бронзы",
    },
}


def _value_noise_2d(h: int, w: int, grid_h: int, grid_w: int, rng: np.random.Generator) -> np.ndarray:
    """Fast smooth tileable-friendly 2D value noise using bilinear interpolation."""
    gh = max(2, int(grid_h))
    gw = max(2, int(grid_w))
    coarse = rng.random((gh, gw), dtype=np.float32)
    pil_n = Image.fromarray((coarse * 255.0).astype(np.uint8), mode="L").resize((w, h), Image.Resampling.BICUBIC)
    return np.asarray(pil_n, dtype=np.float32) / 255.0


def _fbm_2d(h: int, w: int, seed: int = 42, base_freq: int = 6) -> np.ndarray:
    rng = np.random.default_rng(int(seed) & 0xFFFFFFFF)
    acc = np.zeros((h, w), dtype=np.float32)
    amp = 0.55
    tot = 0.0
    freq = max(2, int(base_freq))
    for _ in range(4):
        acc += amp * _value_noise_2d(h, w, freq, freq, rng)
        tot += amp
        amp *= 0.5
        freq = min(max(h, w), freq * 2)
    return np.clip(acc / max(1e-6, tot), 0.0, 1.0)


def generate_weapon_skin_texture(
    orig_rgba: np.ndarray,
    finish: str = "fade",
    wear_float: float = 0.08,
    seed: int = 777,
    detail_preserve: float = 0.65,
    angle_deg: float = 22.0,
) -> np.ndarray:
    """
    Generate a rich CS:GO-style procedural finish over an existing weapon texture while preserving
    underlying bolts, grooves, AO shadows, and shading! Returns (H, W, 4) uint8 RGBA.
    """
    h, w = orig_rgba.shape[:2]
    src_rgb = orig_rgba[..., :3].astype(np.float32) / 255.0
    src_a = orig_rgba[..., 3:4].copy()

    # Extract original luminance & high-frequency structural detail (scratches, rivets, AO shading)
    luma = 0.299 * src_rgb[..., 0] + 0.587 * src_rgb[..., 1] + 0.114 * src_rgb[..., 2]
    luma_mean = float(np.mean(luma))
    # Normalized detail multiplier centered around 1.0 so bright/dark engravings carry cleanly onto the new skin
    detail_raw = np.clip((luma + 0.18) / max(0.28, luma_mean + 0.18), 0.35, 1.55)
    dp = float(np.clip(detail_preserve, 0.0, 1.0))
    detail_mul = (1.0 - dp) + dp * detail_raw

    # Normalized UV coordinates with optional pattern angle & seed offset
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / float(max(1, w - 1))
    v = yy / float(max(1, h - 1))
    ang = math.radians(float(angle_deg))
    ca, sa = math.cos(ang), math.sin(ang)
    ru = (u - 0.5) * ca - (v - 0.5) * sa + 0.5
    rv = (u - 0.5) * sa + (v - 0.5) * ca + 0.5

    pattern = np.zeros((h, w, 3), dtype=np.float32)

    if finish == "fade":
        # Classic CS:GO Fade: steel-blue -> royal purple -> hot magenta -> molten gold
        t = np.clip(ru * 1.15 - 0.08 + 0.08 * np.sin(rv * math.pi * 2.0), 0.0, 1.0)
        stops_t = np.array([0.0, 0.24, 0.52, 0.78, 1.0], dtype=np.float32)
        stops_c = np.array([
            [0.36, 0.40, 0.58],  # anodized steel-blue
            [0.44, 0.20, 0.78],  # deep purple
            [0.92, 0.18, 0.58],  # vibrant magenta
            [0.98, 0.56, 0.16],  # amber orange
            [0.99, 0.84, 0.24],  # bright gold tip
        ], dtype=np.float32)
        for ch in range(3):
            pattern[..., ch] = np.interp(t, stops_t, stops_c[:, ch])
        # Subtle brushed metallic sheen
        sheen = 0.90 + 0.18 * np.sin((ru * 18.0 + rv * 4.0) * math.pi)
        pattern = np.clip(pattern * sheen[..., None], 0.0, 1.0)

    elif finish == "doppler_ruby":
        n1 = _fbm_2d(h, w, seed=seed, base_freq=5)
        n2 = _fbm_2d(h, w, seed=seed + 13, base_freq=10)
        swirl = 0.5 + 0.5 * np.sin((ru * 5.0 + n1 * 4.2 + n2 * 1.8) * math.pi)
        t = np.clip(0.65 * swirl + 0.35 * n2, 0.0, 1.0)
        stops_t = np.array([0.0, 0.35, 0.70, 1.0], dtype=np.float32)
        stops_c = np.array([
            [0.24, 0.02, 0.05],
            [0.68, 0.04, 0.10],
            [0.94, 0.12, 0.20],
            [1.00, 0.42, 0.48],
        ], dtype=np.float32)
        for ch in range(3):
            pattern[..., ch] = np.interp(t, stops_t, stops_c[:, ch])

    elif finish == "doppler_sapphire":
        n1 = _fbm_2d(h, w, seed=seed, base_freq=5)
        n2 = _fbm_2d(h, w, seed=seed + 29, base_freq=10)
        swirl = 0.5 + 0.5 * np.sin((ru * 5.2 + n1 * 4.5 + n2 * 1.6) * math.pi)
        t = np.clip(0.65 * swirl + 0.35 * n2, 0.0, 1.0)
        stops_t = np.array([0.0, 0.35, 0.72, 1.0], dtype=np.float32)
        stops_c = np.array([
            [0.03, 0.05, 0.28],
            [0.07, 0.18, 0.74],
            [0.14, 0.44, 0.96],
            [0.44, 0.84, 1.00],
        ], dtype=np.float32)
        for ch in range(3):
            pattern[..., ch] = np.interp(t, stops_t, stops_c[:, ch])

    elif finish == "gold_arabesque":
        n_fine = _fbm_2d(h, w, seed=seed, base_freq=12)
        # Engraved geometric filigree wave + brushed directional gold sheen
        filigree = 0.5 + 0.5 * np.cos(ru * 26.0 * math.pi) * np.cos(rv * 26.0 * math.pi)
        brush = 0.88 + 0.16 * np.sin(rv * 48.0 * math.pi + n_fine * 2.0)
        t = np.clip(0.55 * brush + 0.25 * filigree + 0.20 * n_fine - 0.15, 0.0, 1.0)
        stops_t = np.array([0.0, 0.45, 0.80, 1.0], dtype=np.float32)
        stops_c = np.array([
            [0.44, 0.30, 0.07],
            [0.82, 0.62, 0.16],
            [0.98, 0.82, 0.32],
            [1.00, 0.95, 0.65],
        ], dtype=np.float32)
        for ch in range(3):
            pattern[..., ch] = np.interp(t, stops_t, stops_c[:, ch])

    elif finish == "sparta_carbon":
        # Authentic 2x2 twill carbon fiber weave + SPARTA crimson & gold racing stripes
        px = (xx.astype(np.int32) // 2) % 4
        py = (yy.astype(np.int32) // 2) % 4
        weave = (((px + py) % 4) < 2).astype(np.float32)
        sub_grad = 0.5 + 0.5 * np.sin(((xx + yy) * 0.55))
        carb_v = 0.12 + 0.13 * weave + 0.04 * sub_grad
        pattern[..., 0] = carb_v * 0.96
        pattern[..., 1] = carb_v * 1.00
        pattern[..., 2] = carb_v * 1.08
        # SPARTA diagonal crimson stripe + thin gold pinstripe
        d_stripe = np.abs((ru * 1.0 + rv * 0.35) - 0.68)
        red_mask = d_stripe < 0.065
        gold_mask = (d_stripe >= 0.065) & (d_stripe < 0.088)
        pattern[red_mask] = np.array([0.82, 0.12, 0.16], dtype=np.float32)
        pattern[gold_mask] = np.array([0.96, 0.76, 0.26], dtype=np.float32)

    elif finish == "digital_camo":
        # Crisp multi-scale blocky digital tactical camo
        rng = np.random.default_rng(int(seed) & 0xFFFFFFFF)
        c1 = np.asarray(Image.fromarray((rng.random((12, 12)) * 255).astype(np.uint8)).resize((w, h), Image.Resampling.NEAREST), dtype=np.float32) / 255.0
        c2 = np.asarray(Image.fromarray((rng.random((28, 28)) * 255).astype(np.uint8)).resize((w, h), Image.Resampling.NEAREST), dtype=np.float32) / 255.0
        v_camo = 0.62 * c1 + 0.38 * c2
        pal = np.array([
            [0.14, 0.17, 0.14],  # charcoal olive
            [0.26, 0.34, 0.22],  # dark moss
            [0.46, 0.45, 0.34],  # desert khaki
            [0.64, 0.60, 0.47],  # light tan
        ], dtype=np.float32)
        idx = np.clip((v_camo * 4.0).astype(np.int32), 0, 3)
        pattern = pal[idx]

    elif finish == "cyber_neon":
        # Dark stealth gunmetal + vibrant cyan & hot-magenta cyber circuit grid lines
        n_bg = _fbm_2d(h, w, seed=seed, base_freq=8)
        pattern[..., 0] = 0.09 + 0.06 * n_bg
        pattern[..., 1] = 0.10 + 0.07 * n_bg
        pattern[..., 2] = 0.15 + 0.09 * n_bg
        # Geometric diagonal neon lines & circuit glow
        g1 = np.abs(np.sin((ru * 6.0 + rv * 2.0) * math.pi))
        g2 = np.abs(np.sin((ru * 3.0 - rv * 5.0) * math.pi))
        cyan_line = np.exp(-np.power(g1 / 0.08, 2.0))
        mag_line = np.exp(-np.power(g2 / 0.07, 2.0))
        pattern[..., 0] = np.clip(pattern[..., 0] + 0.95 * mag_line + 0.08 * cyan_line, 0.0, 1.0)
        pattern[..., 1] = np.clip(pattern[..., 1] + 0.92 * cyan_line + 0.12 * mag_line, 0.0, 1.0)
        pattern[..., 2] = np.clip(pattern[..., 2] + 1.00 * cyan_line + 0.78 * mag_line, 0.0, 1.0)

    elif finish == "case_hardened":
        # Heat-tempered plasma blotches: Blue Gem + violet + golden bronze
        n1 = _fbm_2d(h, w, seed=seed, base_freq=5)
        n2 = _fbm_2d(h, w, seed=seed + 71, base_freq=9)
        t = np.clip(0.55 * n1 + 0.45 * np.sin((n2 * 3.2 + ru) * math.pi) * 0.5 + 0.22, 0.0, 1.0)
        stops_t = np.array([0.0, 0.30, 0.52, 0.76, 1.0], dtype=np.float32)
        stops_c = np.array([
            [0.10, 0.36, 0.88],  # Blue Gem
            [0.34, 0.56, 0.96],  # Bright cyan-blue
            [0.54, 0.26, 0.62],  # Heat violet
            [0.84, 0.66, 0.32],  # Gold bronze
            [0.48, 0.42, 0.36],  # Burnished steel
        ], dtype=np.float32)
        for ch in range(3):
            pattern[..., ch] = np.interp(t, stops_t, stops_c[:, ch])
    else:
        pattern = src_rgb.copy()

    # Multiply preserved gun shading/rivets/details onto the finish
    out_rgb = np.clip(pattern * detail_mul[..., None], 0.0, 1.0)

    # Apply realistic CS:GO Wear / Float (0.00 Factory New -> 1.00 Battle-Scarred)
    wf = float(np.clip(wear_float, 0.0, 1.0))
    if wf > 0.02:
        w_noise = _fbm_2d(h, w, seed=seed + 503, base_freq=10)
        # Scratch mask expands as wear_float rises, exposing dark worn gunmetal underneath
        thresh = 1.0 - wf * 0.85
        wear_m = np.clip((w_noise - thresh) / max(0.08, 0.25 * (1.0 - wf * 0.5)), 0.0, 1.0)
        worn_metal = np.clip(src_rgb * 0.55 + np.array([0.14, 0.15, 0.16], dtype=np.float32) * 0.45, 0.0, 1.0)
        out_rgb = out_rgb * (1.0 - wear_m[..., None]) + worn_metal * wear_m[..., None]

    out_u8 = np.clip(out_rgb * 255.0, 0, 255).astype(np.uint8)
    return np.concatenate([out_u8, src_a], axis=2)


def apply_weapon_skin_to_mdl(
    mdl_path: str | Path,
    out_mdl_path: str | Path,
    finish: str = "fade",
    wear_float: float = 0.08,
    seed: int = 777,
    detail_preserve: float = 0.65,
    angle_deg: float = 22.0,
    target_tex_indices: list[int] | None = None,
    protect_hands: bool = True,
) -> dict[str, Any]:
    """
    Mode A: Apply a CS:GO-style finish directly onto selected weapon textures via instant binary patch
    (<50 ms, zero recompile, 100% animation/event/attachment safe!).
    """
    src = Path(mdl_path).resolve()
    out_t = Path(out_mdl_path).resolve()
    mdl = parse_mdl(src, decode_animations=False)
    if not mdl.textures:
        raise ValueError("В модели нет текстур.")

    if target_tex_indices is None:
        chosen = [t.index for t in mdl.textures if not (protect_hands and is_hand_texture_name(t.name))]
        if not chosen:
            chosen = [t.index for t in mdl.textures]
    else:
        chosen = [i for i in target_tex_indices if 0 <= i < len(mdl.textures)]

    if not chosen:
        raise ValueError("Не выбрано ни одной текстуры оружия для нанесения скина.")

    updates: dict[int, dict[str, Any]] = {}
    for ti in chosen:
        tex = mdl.textures[ti]
        skinned_rgba = generate_weapon_skin_texture(
            tex.to_rgba_array(),
            finish=finish,
            wear_float=wear_float,
            seed=seed + ti * 17,
            detail_preserve=detail_preserve,
            angle_deg=angle_deg,
        )
        alpha_m = (skinned_rgba[..., 3] < 128) if tex.is_masked else None
        idx_b, pal_b, _ = quantize_to_goldsrc(skinned_rgba[..., :3], masked=tex.is_masked, alpha_mask=alpha_m, dither=True)
        updates[ti] = {"indices": idx_b, "palette": pal_b}

    saved = patch_mdl_binary(mdl, out_t, texture_updates=updates, create_backup=False)
    val = validate_mdl(parse_mdl(saved, decode_animations=False))
    return {
        "mdl_path": str(saved),
        "finish": finish,
        "wear_float": wear_float,
        "skinned_textures": len(chosen),
        "validation": val,
    }


def build_multiskin_pack_in_mdl(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    finishes: list[str],
    wear_float: float = 0.08,
    seed: int = 777,
    detail_preserve: float = 0.65,
    angle_deg: float = 22.0,
    target_tex_names: list[str] | None = None,
    protect_hands: bool = True,
    keep_stock_skin0: bool = True,
) -> dict[str, Any]:
    """
    Mode B: Pack multiple CS:GO-style finishes into a SINGLE GoldSrc .mdl using $texturegroup skinfamilies
    (pev_skin = 0..N) with shared hand textures — ZERO extra CS 1.6 precache slots!
    """
    src = Path(mdl_path).resolve()
    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    if not finishes:
        raise ValueError("Выберите хотя бы один скин для упаковки в $texturegroup.")

    mdl = parse_mdl(src, decode_animations=False)
    dec = decompile_mdl(src, work / "mskin_dec")
    qc_p: Path = dec["qc_path"]
    raw_qc = qc_p.read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)

    # Locate texture folder used by QC
    m_cd = re.search(r'^\$cdtexture\s+"([^"]+)"', raw_qc, re.IGNORECASE | re.MULTILINE)
    tex_dir = (dec["out_dir"] / m_cd.group(1)).resolve() if m_cd else dec["out_dir"]
    if not tex_dir.is_dir():
        tex_dir = dec["out_dir"]

    # Determine which textures to skin (preserving exact filenames from disk)
    disk_bmps = {p.name.lower(): p for p in tex_dir.glob("*.bmp")}
    if not disk_bmps:
        disk_bmps = {p.name.lower(): p for p in dec["out_dir"].glob("*.bmp")}
        tex_dir = dec["out_dir"]

    if target_tex_names:
        wanted_low = {Path(n).name.lower() for n in target_tex_names}
        base_bmps = [disk_bmps[k] for k in disk_bmps if k in wanted_low]
    else:
        base_bmps = [p for p in disk_bmps.values() if not (protect_hands and is_hand_texture_name(p.name))]
        if not base_bmps:
            base_bmps = list(disk_bmps.values())

    if not base_bmps:
        raise RuntimeError("Не найдено BMP-текстур оружия после декомпиляции.")

    est_total_tex = len(mdl.textures) + len(base_bmps) * len(finishes)
    if est_total_tex > 98:
        raise ValueError(
            f"Слишком много текстур ({est_total_tex} > лимита GoldSrc 98). "
            f"Уменьшите число скинов или выберите только основные текстуры корпуса оружия."
        )

    base_bmps.sort(key=lambda p: p.name.lower())
    # Pre-load original base textures into memory via BytesIO so Windows never locks files
    # AND finish #2..N always read the true original texture even when keep_stock_skin0=False!
    import io
    orig_rgba_by_name: dict[str, np.ndarray] = {}
    for bp in base_bmps:
        with Image.open(io.BytesIO(bp.read_bytes())) as im_raw:
            orig_rgba_by_name[bp.name] = np.asarray(im_raw.convert("RGBA"), dtype=np.uint8)

    rows: list[list[str]] = []
    skin_labels: list[str] = []

    if keep_stock_skin0:
        rows.append([p.name for p in base_bmps])
        skin_labels.append("Stock (Оригинал)")

    for fi, fkey in enumerate(finishes):
        tag = SKIN_FINISH_PRESETS.get(fkey, {}).get("tag", f"s{fi}")
        overwrite_base = (not keep_stock_skin0 and fi == 0)
        row_names: list[str] = []
        for bi, bp in enumerate(base_bmps):
            is_masked = bp.name.startswith("{")
            rgba = orig_rgba_by_name[bp.name]
            skinned = generate_weapon_skin_texture(
                rgba,
                finish=fkey,
                wear_float=wear_float,
                seed=seed + fi * 101 + bi * 17,
                detail_preserve=detail_preserve,
                angle_deg=angle_deg,
            )
            alpha_m = (skinned[..., 3] < 128) if is_masked else None
            idx_b, pal_b, _ = quantize_to_goldsrc(skinned[..., :3], masked=is_masked, alpha_mask=alpha_m, dither=True)
            pal_img = Image.frombytes("P", (skinned.shape[1], skinned.shape[0]), idx_b)
            pal_img.putpalette(list(pal_b))
            bmp_buf = io.BytesIO()
            pal_img.save(bmp_buf, format="BMP")

            if overwrite_base:
                out_bmp_name = bp.name
                bp.write_bytes(bmp_buf.getvalue())
            else:
                clean_stem = re.sub(r"[^A-Za-z0-9_\-]", "_", bp.stem.lstrip("{"))[:20] or f"t{bi}"
                pref = "{" if is_masked else ""
                out_bmp_name = f"{pref}sk{fi + 1}_{tag}_{clean_stem}.bmp"
                (tex_dir / out_bmp_name).write_bytes(bmp_buf.getvalue())
                # Propagate original texture render flags (chrome/masked/additive/fullbright) to variant
                if bp.name.lower() in t_flags:
                    t_flags[out_bmp_name.lower()] = t_flags[bp.name.lower()]
            row_names.append(out_bmp_name)

        rows.append(row_names)
        skin_labels.append(SKIN_FINISH_PRESETS.get(fkey, {}).get("name_ru", fkey))

    # Strip any old $texturegroup block and inject our new unified $texturegroup skinfamilies
    cleaned_qc = re.sub(r'\$texturegroup\s+"?[^"\s{]+"?\s*\{.*?\n[ \t]*\}', "", raw_qc, flags=re.IGNORECASE | re.DOTALL)
    rendered_rows = "\n".join("\t{ " + " ".join(f'"{t}"' for t in r) + " }" for r in rows)
    tg_block = f"$texturegroup skinfamilies\n{{\n{rendered_rows}\n}}"

    qc_lines = cleaned_qc.splitlines()
    ins_at = next((idx for idx, ln in enumerate(qc_lines) if ln.strip().lower().startswith("$sequence")), len(qc_lines))
    qc_lines[ins_at:ins_at] = ["", *tg_block.splitlines(), ""]

    qc_p.write_bytes(
        sanitize_qc_for_goldsrc("\n".join(qc_lines) + "\n", modelname=out_t.name)
        .replace("\r\n", "\n")
        .encode("latin-1", errors="replace")
    )
    comp = compile_qc(qc_p, cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=src)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка компиляции мульти-скина ($texturegroup):\n{comp['hint']}\n{comp['log'][-1200:]}")

    shutil.copy2(comp["mdl_path"], out_t)
    out_mdl = parse_mdl(out_t, decode_animations=True)
    return {
        "mdl_path": str(out_t),
        "mdl_size": out_t.stat().st_size,
        "skinfamilies": len(out_mdl.skinfamilies),
        "skin_labels": skin_labels,
        "total_textures": len(out_mdl.textures),
        "skinned_slots": len(base_bmps),
        "validation": validate_mdl(out_mdl),
    }


# ===========================================================================
# FEATURE 7: DEEP MDL DIFF INSPECTOR (ORIGINAL VS MOD AUDIT)
# ===========================================================================

def _tex_flag_names(flags: int) -> list[str]:
    out = []
    for bit, name in (
        (STUDIO_NF_FLATSHADE, "FLATSHADE"),
        (STUDIO_NF_CHROME, "CHROME"),
        (STUDIO_NF_FULLBRIGHT, "FULLBRIGHT"),
        (STUDIO_NF_MASKED, "MASKED"),
        (STUDIO_NF_ADDITIVE, "ADDITIVE"),
    ):
        if flags & bit:
            out.append(name)
    return out


def compare_mdl_deep(mdl_a_path: str | Path, mdl_b_path: str | Path) -> dict[str, Any]:
    """
    Perform a comprehensive structural, geometry, texture, skeleton, sequence, event, hitbox,
    attachment, and $bbox diff between two GoldSrc MDL v10 files (Original A vs Mod B).
    """
    pa = Path(mdl_a_path).resolve()
    pb = Path(mdl_b_path).resolve()
    ma = parse_mdl(pa, decode_animations=True)
    mb = parse_mdl(pb, decode_animations=True)
    va = validate_mdl(ma)
    vb = validate_mdl(mb)

    rows: list[dict[str, Any]] = []
    alerts: list[dict[str, str]] = []

    def add_row(cat: str, metric: str, val_a: Any, val_b: Any, delta: str, sev: str = "info") -> None:
        rows.append({
            "category": cat,
            "metric": metric,
            "val_a": str(val_a),
            "val_b": str(val_b),
            "delta": delta,
            "severity": sev,  # "ok" | "info" | "warn" | "breaking"
        })

    # 1. File size & validation
    sz_a, sz_b = ma.file_size, mb.file_size
    sz_pct = ((sz_b - sz_a) / float(max(1, sz_a))) * 100.0
    add_row(
        "Файл", "Размер MDL", f"{sz_a / 1024:.1f} КБ", f"{sz_b / 1024:.1f} КБ",
        f"{(sz_b - sz_a) / 1024:+.1f} КБ ({sz_pct:+.1f}%)",
        "warn" if sz_b > sz_a * 2.5 and sz_b > 1_500_000 else "info",
    )
    add_row(
        "Файл", "Валидация CS 1.6",
        "PASS" if va.passed else f"FAIL ({len(va.issues)})",
        "PASS" if vb.passed else f"FAIL ({len(vb.issues)})",
        "OK" if vb.passed else "ОШИБКИ В МОДЕ!",
        "ok" if vb.passed else "breaking",
    )
    if not vb.passed:
        alerts.append({"severity": "breaking", "text": f"Модель B ({pb.name}) не проходит валидацию CS 1.6!"})

    ext_a = ma.t_mdl_path is not None
    ext_b = mb.t_mdl_path is not None
    if ext_a != ext_b or ext_b:
        add_row("Файл", "Внешний *T.mdl", "Да" if ext_a else "Нет", "Да" if ext_b else "Нет", "Изменено" if ext_a != ext_b else "Одинаково", "warn" if ext_b else "ok")

    # 2. Geometry & Vertex Limits & $bbox
    tris_a, tris_b = ma.total_triangles(), mb.total_triangles()
    t_pct = ((tris_b - tris_a) / float(max(1, tris_a))) * 100.0
    add_row(
        "Геометрия", "Треугольники (всего)", tris_a, tris_b,
        f"{tris_b - tris_a:+d} ({t_pct:+.1f}%)",
        "warn" if tris_b > 8000 and tris_b > tris_a else "info",
    )
    maxv_a = max((sm.numverts for bp in ma.bodyparts for sm in bp.submodels), default=0)
    maxv_b = max((sm.numverts for bp in mb.bodyparts for sm in bp.submodels), default=0)
    add_row(
        "Геометрия", "Макс. вершин / сабмодель", maxv_a, maxv_b,
        f"{maxv_b - maxv_a:+d} (лимит 2048)",
        "breaking" if maxv_b > 2048 else "ok",
    )
    if maxv_b > 2048:
        alerts.append({"severity": "breaking", "text": f"В модели B превышен лимит GoldSrc 2048 вершин/сабмодель ({maxv_b})!"})

    subs_a = sum(len(bp.submodels) for bp in ma.bodyparts)
    subs_b = sum(len(bp.submodels) for bp in mb.bodyparts)
    add_row("Геометрия", "Bodygroups / Сабмодели", f"{len(ma.bodyparts)} / {subs_a}", f"{len(mb.bodyparts)} / {subs_b}", f"{subs_b - subs_a:+d} сабм.", "info")

    bmin_a, bmax_a = _compute_true_skinned_bbox(ma)
    bmin_b, bmax_b = _compute_true_skinned_bbox(mb)
    ext_va = [round(bmax_a[k] - bmin_a[k], 1) for k in range(3)]
    ext_vb = [round(bmax_b[k] - bmin_b[k], 1) for k in range(3)]
    max_ext_d = max(abs(ext_vb[k] - ext_va[k]) for k in range(3))
    add_row("Геометрия", "Габариты 3D (X×Y×Z)", f"{ext_va[0]}×{ext_va[1]}×{ext_va[2]}", f"{ext_vb[0]}×{ext_vb[1]}×{ext_vb[2]}", f"макс. Δ={max_ext_d:.1f} u", "warn" if max_ext_d > 6.0 else "ok")

    # 3. Textures, VRAM, SkinFamilies & Flags
    px_a = sum(t.width * t.height for t in ma.textures)
    px_b = sum(t.width * t.height for t in mb.textures)
    add_row("Текстуры", "Количество / Скины (pev_skin)", f"{len(ma.textures)} / {len(ma.skinfamilies)}", f"{len(mb.textures)} / {len(mb.skinfamilies)}", f"{len(mb.textures) - len(ma.textures):+d} текс., {len(mb.skinfamilies) - len(ma.skinfamilies):+d} скин.", "info")
    add_row("Текстуры", "Суммарный объём пикселей", f"{px_a / 1024:.0f} Kpx", f"{px_b / 1024:.0f} Kpx", f"{(px_b - px_a) / 1024:+.0f} Kpx", "warn" if px_b > px_a * 2.2 else "info")

    ta_map = {t.name.lower(): t for t in ma.textures}
    tb_map = {t.name.lower(): t for t in mb.textures}
    added_tex = sorted(set(tb_map) - set(ta_map))
    removed_tex = sorted(set(ta_map) - set(tb_map))
    flag_diffs: list[str] = []
    res_diffs: list[str] = []
    for k in sorted(set(ta_map) & set(tb_map)):
        ta, tb = ta_map[k], tb_map[k]
        if (ta.width, ta.height) != (tb.width, tb.height):
            res_diffs.append(f"{tb.name}: {ta.width}×{ta.height}→{tb.width}×{tb.height}")
        if ta.flags != tb.flags:
            flag_diffs.append(f"{tb.name}: {','.join(_tex_flag_names(ta.flags)) or 'STD'}→{','.join(_tex_flag_names(tb.flags)) or 'STD'}")
    if added_tex or removed_tex:
        add_row("Текстуры", "Добавлено / Удалено", f"-{len(removed_tex)}", f"+{len(added_tex)}", ", ".join((["+" + x for x in added_tex[:3]] + ["-" + x for x in removed_tex[:3]])), "info")
    if res_diffs:
        add_row("Текстуры", "Изменено разрешение", "—", f"{len(res_diffs)} шт.", "; ".join(res_diffs[:3]), "info")
    if flag_diffs:
        add_row("Текстуры", "Изменены флаги (Chrome/Masked...)", "—", f"{len(flag_diffs)} шт.", "; ".join(flag_diffs[:3]), "warn")

    # 4. Skeleton & Bones
    ba_names = [b.name for b in ma.bones]
    bb_names = [b.name for b in mb.bones]
    ba_set, bb_set = {n.lower() for n in ba_names}, {n.lower() for n in bb_names}
    add_row(
        "Скелет", "Количество костей", len(ma.bones), len(mb.bones),
        f"{len(mb.bones) - len(ma.bones):+d} (общих {len(ba_set & bb_set)})",
        "warn" if len(mb.bones) != len(ma.bones) else "ok",
    )

    # 5. Sequences ($sequence order & FPS & frames)
    sa_labels = [s.label for s in ma.sequences]
    sb_labels = [s.label for s in mb.sequences]
    sa_low = [l.lower() for l in sa_labels]
    sb_low = [l.lower() for l in sb_labels]
    added_seq = [l for l in sb_labels if l.lower() not in set(sa_low)]
    removed_seq = [l for l in sa_labels if l.lower() not in set(sb_low)]
    order_broken = [
        f"#{i}:{sa_labels[i]}≠{sb_labels[i]}"
        for i in range(min(len(sa_low), len(sb_low)))
        if sa_low[i] != sb_low[i]
    ]
    seq_sev = "breaking" if (removed_seq or order_broken) else ("info" if added_seq else "ok")
    add_row(
        "Анимации", "Секвенции ($sequence)", len(ma.sequences), len(mb.sequences),
        f"+{len(added_seq)} / -{len(removed_seq)}" + (f" | СБИТ ПОРЯДОК ({len(order_broken)})!" if order_broken else " | порядок совместим"),
        seq_sev,
    )
    if removed_seq:
        alerts.append({"severity": "breaking", "text": f"Удалены оригинальные анимации ({len(removed_seq)}): {', '.join(removed_seq[:5])}"})
    if order_broken:
        alerts.append({"severity": "breaking", "text": f"Сдвинут порядок секвенций (CS 1.6 может проигрывать не ту анимацию!): {', '.join(order_broken[:4])}"})
    if added_seq:
        add_row("Анимации", "Новые секвенции", "—", ", ".join(added_seq[:5]), f"+{len(added_seq)} шт.", "ok")

    fps_diffs: list[str] = []
    for sa in ma.sequences:
        sb = next((x for x in mb.sequences if x.label.lower() == sa.label.lower()), None)
        if sb and (abs(sa.fps - sb.fps) > 0.5 or sa.numframes != sb.numframes):
            fps_diffs.append(f"{sa.label}: {sa.numframes}f@{sa.fps:.0f}→{sb.numframes}f@{sb.fps:.0f}")
    if fps_diffs:
        add_row("Анимации", "Изменены кадры / FPS", "—", f"{len(fps_diffs)} секв.", "; ".join(fps_diffs[:3]), "info")

    # 6. Animation Events (5004 WAV / 5001 muzzle / 5011 shell)
    def _collect_events(mdl_obj: MdlModel) -> set[tuple[str, int, str]]:
        return {(s.label.lower(), ev.event, ev.options.strip().lower()) for s in mdl_obj.sequences for ev in s.events}

    ev_a = _collect_events(ma)
    ev_b = _collect_events(mb)
    ev_added = sorted(ev_b - ev_a)
    ev_removed = sorted(ev_a - ev_b)
    add_row(
        "События/Звуки", "Events (5004 / 5001 / 5011)", len(ev_a), len(ev_b),
        f"+{len(ev_added)} / -{len(ev_removed)}",
        "warn" if ev_removed else ("info" if ev_added else "ok"),
    )
    if ev_removed:
        sample = [f"{s}:{code}({opt})" for s, code, opt in ev_removed[:3]]
        alerts.append({"severity": "warn", "text": f"Пропали события/звуки ({len(ev_removed)}): {', '.join(sample)}"})

    # 7. Hitboxes ($hbox)
    add_row(
        "Хитбоксы", "Количество $hbox", len(ma.hitboxes), len(mb.hitboxes),
        f"{len(mb.hitboxes) - len(ma.hitboxes):+d}",
        "warn" if len(ma.hitboxes) != len(mb.hitboxes) else "ok",
    )
    if ma.hitboxes and mb.hitboxes:
        bma = _eval_bone_mats_frame(ma, _pick_standing_seq_index(ma), 0)
        bmb = _eval_bone_mats_frame(mb, _pick_standing_seq_index(mb), 0)

        def _grp_boxes(mdl_o: MdlModel, bm: np.ndarray) -> dict[int, tuple[np.ndarray, float]]:
            tmp_g: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {}
            for hb in mdl_o.hitboxes:
                lo, hi, _ = _hitbox_world_aabb(hb, bm)
                tmp_g.setdefault(hb.group, []).append((lo, hi))
            out_g: dict[int, tuple[np.ndarray, float]] = {}
            for g, lst in tmp_g.items():
                lo = np.min([x[0] for x in lst], axis=0)
                hi = np.max([x[1] for x in lst], axis=0)
                vol = sum(float(np.prod(np.maximum(0.1, x[1] - x[0]))) for x in lst)
                out_g[g] = (0.5 * (lo + hi), vol)
            return out_g

        ga, gb = _grp_boxes(ma, bma), _grp_boxes(mb, bmb)
        max_hb_shift = 0.0
        head_dz = 0.0
        for g in sorted(set(ga) & set(gb)):
            shift = float(np.linalg.norm(gb[g][0] - ga[g][0]))
            max_hb_shift = max(max_hb_shift, shift)
            if g == 1:
                head_dz = float(gb[g][0][2] - ga[g][0][2])
        hb_sev = "breaking" if abs(head_dz) > 4.0 else ("warn" if max_hb_shift > 3.0 else "ok")
        add_row("Хитбоксы", "Сдвиг центров (голова dZ)", "эталон A", f"макс. {max_hb_shift:.2f} u", f"Голова dZ={head_dz:+.2f} u", hb_sev)
        if abs(head_dz) > 4.0:
            alerts.append({"severity": "breaking", "text": f"Хитбокс головы смещён на {head_dz:+.2f} u относительно модели A!"})

    # 8. Attachments ($attachment)
    att_shift = 0.0
    if ma.attachments and mb.attachments:
        bma = _eval_bone_mats_frame(ma, 0, 0)
        bmb = _eval_bone_mats_frame(mb, 0, 0)
        for ai in range(min(len(ma.attachments), len(mb.attachments))):
            aa, ab = ma.attachments[ai], mb.attachments[ai]
            bm1 = bma[min(max(0, aa.bone), len(bma) - 1)]
            bm2 = bmb[min(max(0, ab.bone), len(bmb) - 1)]
            pa_w = bm1[:, :3] @ np.array(aa.org, dtype=np.float64) + bm1[:, 3]
            pb_w = bm2[:, :3] @ np.array(ab.org, dtype=np.float64) + bm2[:, 3]
            att_shift = max(att_shift, float(np.linalg.norm(pb_w - pa_w)))
    add_row(
        "Аттачи", "Attachments ($attachment)", len(ma.attachments), len(mb.attachments),
        f"{len(mb.attachments) - len(ma.attachments):+d} | макс. сдвиг {att_shift:.1f} u",
        "warn" if (len(ma.attachments) != len(mb.attachments) or att_shift > 4.0) else "ok",
    )

    has_breaking = any(r["severity"] == "breaking" for r in rows) or any(a["severity"] == "breaking" for a in alerts)
    has_warn = any(r["severity"] == "warn" for r in rows) or any(a["severity"] == "warn" for a in alerts)
    if has_breaking:
        verdict = "BREAKING — есть критические отличия / риски несовместимости в CS 1.6"
        status_code = "breaking"
    elif has_warn:
        verdict = "WARNING — совместимо с замечаниями (проверьте жёлтые пункты)"
        status_code = "warn"
    else:
        verdict = "COMPATIBLE — модели полностью совместимы по структуре CS 1.6"
        status_code = "ok"

    return {
        "path_a": str(pa),
        "path_b": str(pb),
        "name_a": pa.name,
        "name_b": pb.name,
        "status": status_code,
        "verdict": verdict,
        "rows": rows,
        "alerts": alerts,
        "added_sequences": added_seq,
        "removed_sequences": removed_seq,
        "order_broken": order_broken,
        "added_textures": added_tex,
        "removed_textures": removed_tex,
        "events_added": len(ev_added),
        "events_removed": len(ev_removed),
    }


def format_mdl_diff_markdown(report: dict[str, Any]) -> str:
    """Export a clean Markdown diff report ready for docs/Telegram/tickets."""
    lines = [
        f"# MDL Diff Report: `{report['name_a']}` vs `{report['name_b']}`",
        "",
        f"**Вердикт:** {report['verdict']}",
        "",
    ]
    if report["alerts"]:
        lines.append("## Ключевые предупреждения")
        for al in report["alerts"]:
            lines.append(f"- **[{al['severity'].upper()}]** {al['text']}")
        lines.append("")
    lines.extend([
        "## Сводная таблица отличий",
        "| Категория | Параметр | Модель A (Оригинал) | Модель B (Мод) | Изменение | Статус |",
        "|---|---|---|---|---|---|",
    ])
    for r in report["rows"]:
        lines.append(f"| {r['category']} | {r['metric']} | {r['val_a']} | {r['val_b']} | {r['delta']} | {r['severity'].upper()} |")
    return "\n".join(lines) + "\n"
