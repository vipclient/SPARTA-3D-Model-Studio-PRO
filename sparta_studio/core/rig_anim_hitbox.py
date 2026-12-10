"""Skeleton/Bone Editor, Animation Timeline Editor, and Hitbox/Attachment Editor with Steam CS 1.6 Reference Comparison (Sections 12, 13, 15)."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from sparta_studio.app_info import discover_tools
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl, patch_mdl_binary
from sparta_studio.core.smd_qc import (
    SmdData,
    SmdNode,
    SmdTriangle,
    SmdVertex,
    compile_qc,
    decompile_mdl,
    extract_texrendermode_flags,
    parse_qc_reference_smds,
    parse_smd,
    sanitize_qc_for_goldsrc,
    write_smd,
)


# ---------------------------------------------------------------------------
# Section 12: Skeleton & Bone Operations
# ---------------------------------------------------------------------------

def edit_mdl_skeleton(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    action: str,                 # "rename" | "add" | "delete" | "rebind" | "reparent" | "offset_bone"
    bone_idx: int = 0,
    new_name: str = "",
    parent_idx: int = -1,
    target_bone_idx: int = 0,
    offset_xyz: list[float] | None = None,
) -> dict[str, Any]:
    """Edit skeleton hierarchy or rebind vertices across all reference & animation SMDs safely."""
    src = Path(mdl_path).resolve()
    work = Path(work_dir).resolve()
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    dec = decompile_mdl(src, work / "dec")
    qc_path: Path = dec["qc_path"]
    raw_qc = qc_path.read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)

    all_smds = list(dec["out_dir"].glob("*.smd"))
    if dec["anim_dir"] != dec["out_dir"]:
        all_smds.extend(dec["anim_dir"].glob("*.smd"))

    old_name = ""
    for sp in all_smds:
        smd = parse_smd(sp)
        if action == "rename" and 0 <= bone_idx < len(smd.nodes):
            old_name = old_name or smd.nodes[bone_idx].name
            smd.nodes[bone_idx].name = new_name or smd.nodes[bone_idx].name
        elif action == "reparent" and 0 <= bone_idx < len(smd.nodes):
            if parent_idx < bone_idx:
                smd.nodes[bone_idx].parent = parent_idx
        elif action == "add":
            new_id = len(smd.nodes)
            smd.nodes.append(SmdNode(new_id, new_name or f"bone_{new_id}", min(parent_idx, new_id - 1)))
            # Append bind pose line to every time frame
            new_skel: list[str] = []
            for ln in smd.skeleton_lines:
                new_skel.append(ln)
                if ln.strip().startswith("time "):
                    ox, oy, oz = offset_xyz or [0.0, 0.0, 0.0]
                    new_skel.append(f"{new_id} {ox:.6f} {oy:.6f} {oz:.6f} 0.000000 0.000000 0.000000")
            smd.skeleton_lines = new_skel
        elif action == "rebind":
            for tri in smd.triangles:
                for v in tri.verts:
                    if v.bone == bone_idx:
                        v.bone = target_bone_idx
        elif action == "offset_bone" and offset_xyz:
            dx, dy, dz = offset_xyz
            updated: list[str] = []
            for ln in smd.skeleton_lines:
                parts = ln.strip().split()
                if len(parts) >= 7 and parts[0].isdigit() and int(parts[0]) == bone_idx:
                    x, y, z = float(parts[1]) + dx, float(parts[2]) + dy, float(parts[3]) + dz
                    updated.append(f"{bone_idx} {x:.6f} {y:.6f} {z:.6f} {parts[4]} {parts[5]} {parts[6]}")
                else:
                    updated.append(ln)
            smd.skeleton_lines = updated
        elif action == "delete" and 0 <= bone_idx < len(smd.nodes) and len(smd.nodes) > 1:
            fallback = max(0, smd.nodes[bone_idx].parent)
            if fallback == bone_idx:
                fallback = 0
            for tri in smd.triangles:
                for v in tri.verts:
                    if v.bone == bone_idx:
                        v.bone = fallback
        write_smd(sp, smd)

    # Also update bone name references inside QC ($hbox, $attachment) when renaming
    qc_updated = raw_qc
    if action == "rename" and old_name and new_name:
        qc_updated = qc_updated.replace(f'"{old_name}"', f'"{new_name}"')

    qc_path.write_bytes((sanitize_qc_for_goldsrc(qc_updated, modelname=out_t.name)).replace("\r\n", "\n").encode("latin-1", errors="replace"))
    comp = compile_qc(qc_path, cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=src)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка перекомпиляции после правки скелета:\n{comp['hint']}\n{comp['log'][-1500:]}")
    shutil.copy2(comp["mdl_path"], out_t)
    return {"mdl_path": str(out_t), "mdl_size": out_t.stat().st_size, "validation": comp["validation"]}


# ---------------------------------------------------------------------------
# Section 13: Animation Timeline Editor (Trim, Speed/FPS, Loop, Transfer, Create, Events)
# ---------------------------------------------------------------------------

def _parse_anim_frames(smd_path: Path) -> tuple[list[SmdNode], list[list[str]]]:
    smd = parse_smd(smd_path)
    frames: list[list[str]] = []
    cur: list[str] | None = None
    for ln in smd.skeleton_lines:
        s = ln.strip()
        if s.startswith("time "):
            if cur is not None:
                frames.append(cur)
            cur = []
        elif cur is not None and s:
            cur.append(s)
    if cur is not None:
        frames.append(cur)
    return smd.nodes, frames


def _write_anim_frames(smd_path: Path, nodes: list[SmdNode], frames: list[list[str]]) -> None:
    skel = []
    for fi, flines in enumerate(frames):
        skel.append(f"time {fi}")
        skel.extend(flines)
    write_smd(smd_path, SmdData(nodes, skel, []))


def edit_mdl_sequence(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    seq_index: int,
    new_fps: float | None = None,
    loop: bool | None = None,
    trim_start: int | None = None,
    trim_end: int | None = None,
    add_event: tuple[int, int, str] | None = None,  # (event_id, frame, options)
    speed_multiplier: float = 1.0,
) -> dict[str, Any]:
    """Edit sequence FPS, speed, loop, frame trim, or events while preserving exact CS 1.6 sequence order."""
    src = Path(mdl_path).resolve()
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    # Fast lossless binary path when only changing FPS or loop flag!
    if trim_start is None and trim_end is None and add_event is None:
        mdl = parse_mdl(src, decode_animations=False)
        if not (0 <= seq_index < len(mdl.sequences)):
            raise IndexError("Неверный индекс анимации.")
        seq = mdl.sequences[seq_index]
        upd: dict[str, Any] = {}
        eff_fps = (new_fps if new_fps and new_fps > 0 else seq.fps) * max(0.1, speed_multiplier)
        upd["fps"] = eff_fps
        if loop is not None:
            upd["flags"] = (seq.flags | 1) if loop else (seq.flags & ~1)
        patch_mdl_binary(mdl, out_t, sequence_updates={seq_index: upd})
        from sparta_studio.core.validator import validate_file_path
        return {"mdl_path": str(out_t), "mdl_size": out_t.stat().st_size, "validation": validate_file_path(out_t)}

    # Full QC+SMD path for frame trimming or event editing
    dec = decompile_mdl(src, Path(work_dir) / "dec")
    qc_path: Path = dec["qc_path"]
    raw_qc = qc_path.read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)

    # Locate sequence block #seq_index in QC
    lines = raw_qc.splitlines()
    seq_ranges: list[tuple[int, int]] = []
    i = 0
    while i < len(lines):
        if lines[i].strip().lower().startswith("$sequence"):
            start_i = i
            depth = lines[i].count("{") - lines[i].count("}")
            i += 1
            if depth > 0:
                while i < len(lines) and depth > 0:
                    depth += lines[i].count("{") - lines[i].count("}")
                    i += 1
            elif i < len(lines) and lines[i].strip().startswith("{"):
                depth = 0
                while i < len(lines):
                    depth += lines[i].count("{") - lines[i].count("}")
                    i += 1
                    if depth <= 0:
                        break
            seq_ranges.append((start_i, i))
        else:
            i += 1

    if not (0 <= seq_index < len(seq_ranges)):
        raise IndexError("Анимация не найдена в QC.")
    s0, s1 = seq_ranges[seq_index]
    block_text = "\n".join(lines[s0:s1])

    # Trim animation SMD frames if requested
    if trim_start is not None or trim_end is not None:
        m_ref = re.findall(r'"([^"]+)"', block_text)
        if len(m_ref) >= 2:
            anim_rel = m_ref[1]
            for cand in (dec["out_dir"] / (anim_rel + ".smd"), dec["out_dir"] / anim_rel, dec["anim_dir"] / (Path(anim_rel).stem + ".smd")):
                if cand.is_file():
                    nodes, frames = _parse_anim_frames(cand)
                    a = max(0, int(trim_start or 0))
                    b = min(len(frames), int(trim_end or len(frames)))
                    if b > a:
                        _write_anim_frames(cand, nodes, frames[a:b])
                    break

    if new_fps and new_fps > 0:
        eff_fps = new_fps * max(0.1, speed_multiplier)
        if re.search(r"\bfps\s+[0-9.]+", block_text, re.IGNORECASE):
            block_text = re.sub(r"\bfps\s+[0-9.]+", f"fps {eff_fps:.2f}", block_text, count=1, flags=re.IGNORECASE)
        elif "}" in block_text:
            block_text = block_text.replace("}", f"\tfps {eff_fps:.2f}\n}}", 1)

    if add_event is not None:
        ev_id, ev_frame, ev_opt = add_event
        ev_line = f'\t{{ event {ev_id} {ev_frame} "{ev_opt}" }}'
        if "}" in block_text:
            idx_r = block_text.rfind("}")
            block_text = block_text[:idx_r] + ev_line + "\n" + block_text[idx_r:]

    new_lines = lines[:s0] + block_text.splitlines() + lines[s1:]
    qc_path.write_bytes((sanitize_qc_for_goldsrc("\n".join(new_lines), modelname=out_t.name)).replace("\r\n", "\n").encode("latin-1", errors="replace"))
    comp = compile_qc(qc_path, cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=src)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка компиляции анимации:\n{comp['hint']}\n{comp['log'][-1500:]}")
    shutil.copy2(comp["mdl_path"], out_t)
    return {"mdl_path": str(out_t), "mdl_size": out_t.stat().st_size, "validation": comp["validation"]}


# ---------------------------------------------------------------------------
# Section 15: Hitbox & Attachment Editor + Steam CS 1.6 Reference Comparison
# ---------------------------------------------------------------------------

def compare_hitboxes_with_cs16_reference(mdl: MdlModel) -> dict[str, Any]:
    """Compare a player model's hitboxes against the official Steam CS 1.6 reference player model (sas.mdl)."""
    cs_models = discover_tools().get("cs16_models")
    if not cs_models:
        return {"ok": False, "reason": "Не найдена папка официального Steam CS 1.6 cstrike/models."}
    ref_path = None
    for cand in ("player/sas/sas.mdl", "player/urban/urban.mdl", "player/terror/terror.mdl"):
        p = Path(cs_models) / cand
        if p.is_file():
            ref_path = p
            break
    if not ref_path:
        return {"ok": False, "reason": "Эталонная модель игрока CS 1.6 не найдена."}

    ref = parse_mdl(ref_path, decode_animations=False)
    ref_groups = {}
    for hb in ref.hitboxes:
        ref_groups.setdefault(hb.group, []).append(hb)
    cur_groups = {}
    for hb in mdl.hitboxes:
        cur_groups.setdefault(hb.group, []).append(hb)

    diffs = []
    # Check Head (group 1) specifically — critical for CS 1.6 headshot fairness!
    for grp, gname in ((1, "Голова (Group 1)"), (2, "Грудь (Group 2)"), (3, "Живот (Group 3)"), (4, "Л.Рука (4)"), (5, "П.Рука (5)"), (6, "Л.Нога (6)"), (7, "П.Нога (7)")):
        r_list = ref_groups.get(grp, [])
        c_list = cur_groups.get(grp, [])
        if len(r_list) != len(c_list):
            diffs.append(f"{gname}: количество хитбоксов {len(c_list)} vs эталон {len(r_list)}")
        elif r_list and c_list:
            r_vol = sum((h.bbmax[0] - h.bbmin[0]) * (h.bbmax[1] - h.bbmin[1]) * (h.bbmax[2] - h.bbmin[2]) for h in r_list)
            c_vol = sum((h.bbmax[0] - h.bbmin[0]) * (h.bbmax[1] - h.bbmin[1]) * (h.bbmax[2] - h.bbmin[2]) for h in c_list)
            ratio = (c_vol / max(1e-3, r_vol)) * 100.0
            if ratio < 75.0 or ratio > 130.0:
                diffs.append(f"{gname}: объём {ratio:.0f}% от эталона Steam CS 1.6 ({ref_path.name})")

    return {
        "ok": True,
        "reference_model": ref_path.name,
        "model_hitboxes": len(mdl.hitboxes),
        "reference_hitboxes": len(ref.hitboxes),
        "matches_reference": len(diffs) == 0,
        "differences": diffs,
    }


def update_hitboxes_or_attachments_qc(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    hitboxes: list[dict[str, Any]] | None = None,
    attachments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Add/delete/edit hitboxes or attachments by updating $hbox / $attachment directives and recompiling."""
    src = Path(mdl_path).resolve()
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)
    dec = decompile_mdl(src, Path(work_dir) / "dec")
    qc_path: Path = dec["qc_path"]
    raw_qc = qc_path.read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)

    lines = raw_qc.splitlines()
    filtered = []
    for ln in lines:
        low = ln.strip().lower()
        if hitboxes is not None and low.startswith("$hbox"):
            continue
        if attachments is not None and low.startswith("$attachment"):
            continue
        filtered.append(ln)

    insert_at = len(filtered)
    for idx, ln in enumerate(filtered):
        if ln.strip().lower().startswith("$sequence"):
            insert_at = idx
            break

    extra: list[str] = []
    if attachments is not None:
        for ai, att in enumerate(attachments):
            org = att["org"]
            extra.append(f'$attachment {ai} "{att["bone_name"]}" {org[0]:.4f} {org[1]:.4f} {org[2]:.4f}')
    if hitboxes is not None:
        for hb in hitboxes:
            bmin, bmax = hb["bbmin"], hb["bbmax"]
            extra.append(
                f'$hbox {int(hb["group"])} "{hb["bone_name"]}" '
                f'{bmin[0]:.4f} {bmin[1]:.4f} {bmin[2]:.4f} {bmax[0]:.4f} {bmax[1]:.4f} {bmax[2]:.4f}'
            )

    new_qc = "\n".join(filtered[:insert_at] + extra + [""] + filtered[insert_at:])
    qc_path.write_bytes((sanitize_qc_for_goldsrc(new_qc, modelname=out_t.name)).replace("\r\n", "\n").encode("latin-1", errors="replace"))
    comp = compile_qc(
        qc_path, cwd=dec["out_dir"], extra_tex_flags=t_flags,
        fallback_base_mdl=src,
        copy_attachments=(attachments is not None),
        copy_hitboxes=(hitboxes is not None),
    )
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка компиляции хитбоксов/attachments:\n{comp['hint']}\n{comp['log'][-1500:]}")
    shutil.copy2(comp["mdl_path"], out_t)
    return {"mdl_path": str(out_t), "mdl_size": out_t.stat().st_size, "validation": comp["validation"]}


# ---------------------------------------------------------------------------
# Instant Lossless Binary Attachments Editor (0 recompile, 100% 111-seq & 54k-tri safe!)
# ---------------------------------------------------------------------------

def write_attachments_binary(
    mdl_path: str | Path,
    out_mdl_path: str | Path,
    attachments: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Directly write the GoldSrc mstudioattachment_t table (88 bytes/entry) onto any MDL v10 file
    without recompiling geometry or touching any of the 111+ player animations!
    Each item: {"name": str, "type": int, "bone": int, "org": [x, y, z]}.
    """
    import struct
    from sparta_studio.app_info import atomic_write_bytes
    from sparta_studio.core.validator import validate_file_path

    src = Path(mdl_path).resolve()
    out_t = Path(out_mdl_path).resolve()
    mdl = parse_mdl(src, decode_animations=False)
    n_bones = max(1, len(mdl.bones))

    # GoldSrc client hard limit is 4 attachments; enforce safely
    cleaned = attachments[:4]
    raw = bytearray(src.read_bytes())

    rem = len(raw) & 3
    if rem:
        raw.extend(b"\x00" * (4 - rem))

    att_off = len(raw) if cleaned else 0
    for idx, att in enumerate(cleaned):
        nm = str(att.get("name") or f"att_{idx}").encode("latin-1", errors="ignore")[:31]
        nm_padded = nm + b"\x00" * (32 - len(nm))
        a_type = int(att.get("type", 0))
        a_bone = max(0, min(n_bones - 1, int(att.get("bone", 0))))
        org = att.get("org", [0.0, 0.0, 0.0])
        ox, oy, oz = float(org[0]), float(org[1]), float(org[2])
        # Standard identity local basis vectors[3][3]
        raw.extend(struct.pack("<32s2i3f9f", nm_padded, a_type, a_bone, ox, oy, oz, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0))

    struct.pack_into("<2i", raw, 212, len(cleaned), att_off)
    struct.pack_into("<i", raw, 72, len(raw))
    atomic_write_bytes(out_t, bytes(raw), create_backup=False)
    return {"mdl_path": str(out_t), "count": len(cleaned), "mdl_size": out_t.stat().st_size, "validation": validate_file_path(out_t)}


def world_pos_to_bone_local(bone_mat_3x4, world_xyz: list[float] | tuple[float, float, float]) -> list[float]:
    """Convert a 3D world-space click coordinate into a bone's local attachment origin."""
    import numpy as np

    R = np.asarray(bone_mat_3x4[:3, :3], dtype=np.float64)
    T = np.asarray(bone_mat_3x4[:3, 3], dtype=np.float64)
    p = np.asarray(world_xyz, dtype=np.float64)
    # R is orthonormal (bone rotation), so inv(R) == R.T; use linalg.lstsq fallback if scaled
    try:
        loc = np.linalg.solve(R, p - T)
    except np.linalg.LinAlgError:
        loc = R.T @ (p - T)
    return [round(float(loc[0]), 3), round(float(loc[1]), 3), round(float(loc[2]), 3)]


def compute_cs16_attachment_preset(mdl: MdlModel, preset_key: str, bone_mats=None) -> dict[str, Any]:
    """Build smart CS 1.6 attachment presets: muzzle, shell, head_hat, back_weapon, right_hand."""
    import numpy as np

    def find_bone(*keywords: str, fallback: int = 0) -> int:
        for kw in keywords:
            for b in mdl.bones:
                if kw in b.name.lower():
                    return b.index
        return min(fallback, max(0, len(mdl.bones) - 1))

    if preset_key == "head_hat":
        b = find_bone("head", "neck")
        return {"name": "head_hat", "type": 0, "bone": b, "org": [4.0, 0.0, 0.0]}
    if preset_key == "back_weapon":
        b = find_bone("spine2", "spine1", "spine", "chest")
        return {"name": "back_weapon", "type": 0, "bone": b, "org": [0.0, -7.5, 0.0]}
    if preset_key == "right_hand":
        b = find_bone("r hand", "r_hand", "righthand", "hand", "weapon")
        return {"name": "right_hand", "type": 0, "bone": b, "org": [2.5, 0.0, 0.0]}

    # Weapon muzzle (#0) or shell eject (#1): estimate tip from non-hand weapon vertices
    b_wpn = find_bone("barrel", "muzzle", "gun", "weapon", "body", "rifle", "pistol", fallback=len(mdl.bones) - 1)
    all_pts = []
    for bp in mdl.bodyparts:
        for sm in bp.submodels:
            for ms in sm.meshes:
                if len(ms.positions):
                    all_pts.append(ms.positions)
    if all_pts:
        pts = np.vstack(all_pts)
        # Weapon forward axis is longest span
        spans = pts.max(axis=0) - pts.min(axis=0)
        axis = int(np.argmax(spans))
        tip = pts.mean(axis=0)
        if preset_key == "muzzle":
            tip[axis] = float(pts[:, axis].max())
            loc = world_pos_to_bone_local(bone_mats[b_wpn], tip) if bone_mats is not None and b_wpn < len(bone_mats) else [round(float(tip[0]), 2), round(float(tip[1]), 2), round(float(tip[2]), 2)]
            return {"name": "muzzle", "type": 0, "bone": b_wpn, "org": loc}
        else:
            # Shell eject: side near receiver center
            tip[axis] = float(pts[:, axis].min() + spans[axis] * 0.42)
            side = (axis + 1) % 3
            tip[side] = float(pts[:, side].max() + 1.2)
            loc = world_pos_to_bone_local(bone_mats[b_wpn], tip) if bone_mats is not None and b_wpn < len(bone_mats) else [round(float(tip[0]), 2), round(float(tip[1]), 2), round(float(tip[2]), 2)]
            return {"name": "shell_eject", "type": 0, "bone": b_wpn, "org": loc}

    return {"name": preset_key, "type": 0, "bone": b_wpn, "org": [0.0, 0.0, 0.0]}
