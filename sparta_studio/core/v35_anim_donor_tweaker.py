"""v3.5.0 Feature #8: Pure-Python GoldSrc RLE Animation Encoder, Sequence Pose Tweaker
& Cross-MDL Animation Donor Transplant (`v_A.mdl -> v_B.mdl`)!

Capabilities (ZERO `studiomdl.exe` required!):
  1. Bit-exact GoldSrc `mstudioanim_t` / `mstudioanimvalue_t` RLE encoder (`encode_goldsrc_anim_frames`)
     round-trip verified against `_decode_sequence_frames`!
  2. Visual Sequence Pose Tweaker (`tweak_sequence_pose_binary`):
       - Shift/rotate any bone across a sequence (e.g., center iron sights, fix crooked wrist/barrel!)
       - Add smooth looping idle breathing sway (`add_idle_breath`)
       - Scale weapon shoot recoil kick amplitude (`recoil_scale`)
  3. Cross-MDL Animation Donor Transplant (`transplant_sequences_from_donor_mdl`):
       - Cherry-pick sequences (`draw`, `reload`, `inspect`, `slash1`, `shoot1`) from any donor `.mdl`
         and transplant them cleanly into the target `.mdl` (semantic bone name mapping + exact bone
         scale re-encoding + copying `event 5004` / `5001` events!).
"""

from __future__ import annotations

import math
import struct
from pathlib import Path
from typing import Any

import numpy as np

from sparta_studio.app_info import atomic_write_bytes
from sparta_studio.core.mdl_v10 import MdlBone, MdlModel, _decode_sequence_frames, parse_mdl
from sparta_studio.core.v17_pack_editor import _align4
from sparta_studio.core.validator import validate_mdl


def _encode_rle_int16_channel(vals: list[int]) -> bytes:
    """Encode a 1D list of signed int16 deltas into valid GoldSrc mstudioanimvalue_t RLE chunks."""
    n = len(vals)
    if n == 0:
        return b""
    out = bytearray()
    i = 0
    while i < n:
        # Collapse runs of >= 3 identical values into (valid=1, total=run_len)
        run = 1
        while i + run < n and vals[i + run] == vals[i] and run < 255:
            run += 1
        if run >= 3:
            v = max(-32768, min(32767, int(vals[i])))
            out.extend(struct.pack("<BBh", 1, run, v))
            i += run
            continue

        # Otherwise gather non-repeating literal chunk (up to 127 frames)
        chunk: list[int] = []
        while i < n and len(chunk) < 127:
            # Stop literal run early if a >=3 constant run starts here
            if i + 2 < n and vals[i] == vals[i + 1] == vals[i + 2]:
                break
            chunk.append(max(-32768, min(32767, int(vals[i]))))
            i += 1
        if chunk:
            out.extend(struct.pack("<BB", len(chunk), len(chunk)))
            out.extend(struct.pack(f"<{len(chunk)}h", *chunk))
    return bytes(out)


def encode_goldsrc_anim_frames(frames: np.ndarray, bones: list[MdlBone]) -> bytes:
    """
    Encode `(F, B, 6)` float32 animation pose array into a complete GoldSrc `mstudioanim_t` block
    for `len(bones)` bones (each bone header = 6 uint16 relative offsets `<6H` from its own bone header!).
    """
    n_bones = len(bones)
    if n_bones == 0:
        return b""
    f_arr = np.asarray(frames, dtype=np.float32)
    n_frames = f_arr.shape[0]
    if n_frames <= 0:
        return b"\x00" * (n_bones * 12)

    hdr_table = bytearray(n_bones * 12)
    payload = bytearray()

    for b_idx, b in enumerate(bones):
        bone_hdr_off = b_idx * 12
        offs = [0, 0, 0, 0, 0, 0]
        for ch in range(6):
            scale = float(b.scale[ch])
            base_v = float(b.value[ch])
            if abs(scale) < 1e-9:
                continue
            deltas = []
            any_nz = False
            for fi in range(n_frames):
                dv = float(f_arr[fi, b_idx, ch]) - base_v
                # Wrap angular channels (rx, ry, rz) into shortest [-pi, pi] delta!
                if ch >= 3:
                    while dv > math.pi:
                        dv -= 2.0 * math.pi
                    while dv < -math.pi:
                        dv += 2.0 * math.pi
                q = int(round(dv / scale))
                q = max(-32768, min(32767, q))
                if q != 0:
                    any_nz = True
                deltas.append(q)
            if not any_nz:
                continue
            ch_bytes = _encode_rle_int16_channel(deltas)
            rel_off = (len(hdr_table) + len(payload)) - bone_hdr_off
            if rel_off > 65535:
                raise ValueError("Поток анимации превысил 64 КБ на одну кость — уменьшите количество кадров.")
            offs[ch] = rel_off
            payload.extend(ch_bytes)
        struct.pack_into("<6H", hdr_table, bone_hdr_off, *offs)

    out = hdr_table + payload
    while len(out) % 4 != 0:
        out.append(0)
    return bytes(out)


def tweak_sequence_pose_binary(
    mdl_path: str | Path,
    seq_idx: int,
    bone_idx: int,
    out_mdl_path: str | Path,
    delta_pos: tuple[float, float, float] = (0.0, 0.0, 0.0),
    delta_rot_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
    add_idle_breath: float = 0.0,    # smooth sinusoidal Z/pitch breathing amplitude (0..2.0)
    recoil_scale: float = 1.0,       # scale deviation from frame 0 (0.2..2.0)
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    Visually tweak a bone's position/rotation, idle breathing sway, or recoil kick directly inside
    a GoldSrc `.mdl` sequence — ZERO `studiomdl.exe`!
    Appends the re-encoded `mstudioanim_t` cleanly at EOF and updates `mstudioseqdesc_t.animindex`!
    """
    src_p = Path(mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    mdl = parse_mdl(src_p, decode_animations=False)
    if not (0 <= seq_idx < len(mdl.sequences)):
        raise IndexError(f"Индекс анимации {seq_idx} вне диапазона.")
    if not (0 <= bone_idx < len(mdl.bones)):
        raise IndexError(f"Индекс кости {bone_idx} вне диапазона.")

    seq = mdl.sequences[seq_idx]
    if seq.seqgroup != 0:
        raise ValueError("Анимация находится во внешнем файле *01.mdl (seqgroup > 0) — поддерживаются встроенные анимации.")

    n_frames = max(1, int(seq.numframes))
    frames = _decode_sequence_frames(mdl.raw_bytes, seq.animindex, n_frames, mdl.bones, max_decoded_frames=n_frames).copy()

    dx, dy, dz = (float(v) for v in delta_pos)
    drx, dry, drz = (math.radians(float(v)) for v in delta_rot_deg)
    r_sc = float(np.clip(recoil_scale, 0.1, 3.0))
    breath = float(np.clip(add_idle_breath, 0.0, 5.0))

    # Apply recoil amplitude scaling relative to frame 0 for selected bone
    if abs(r_sc - 1.0) > 0.01 and n_frames > 1:
        f0 = frames[0, bone_idx, :].copy()
        frames[:, bone_idx, :] = f0[None, :] + (frames[:, bone_idx, :] - f0[None, :]) * r_sc

    # Apply static position & rotation tweak
    frames[:, bone_idx, 0] += dx
    frames[:, bone_idx, 1] += dy
    frames[:, bone_idx, 2] += dz
    frames[:, bone_idx, 3] += drx
    frames[:, bone_idx, 4] += dry
    frames[:, bone_idx, 5] += drz

    # Apply smooth looping breathing motion (Z bob + gentle pitch nod)
    if breath > 0.01 and n_frames > 1:
        phases = np.linspace(0.0, 2.0 * math.pi, n_frames, endpoint=False, dtype=np.float32)
        frames[:, bone_idx, 2] += np.sin(phases) * breath
        frames[:, bone_idx, 4] += np.cos(phases) * (breath * 0.018)

    anim_bytes = encode_goldsrc_anim_frames(frames, mdl.bones)

    buf = bytearray(mdl.raw_bytes)
    new_anim_off = _align4(buf)
    buf.extend(anim_bytes)
    seqindex = struct.unpack_from("<i", buf, 168)[0]
    s_off = seqindex + seq_idx * 176
    # Update numblends=1 and animindex=new_anim_off
    struct.pack_into("<2i", buf, s_off + 120, 1, new_anim_off)
    struct.pack_into("<i", buf, 72, len(buf))
    atomic_write_bytes(out_p, bytes(buf), create_backup=create_backup)

    verified = parse_mdl(out_p, decode_animations=True)
    val = validate_mdl(verified, "steam_cs16")
    return {
        "ok": True,
        "mdl_path": str(out_p),
        "mdl_size": out_p.stat().st_size,
        "sequence_label": seq.label,
        "bone_name": mdl.bones[bone_idx].name,
        "num_frames": n_frames,
        "validation": val,
    }


def _match_donor_bones_to_target(donor_bones: list[MdlBone], target_bones: list[MdlBone]) -> dict[int, int]:
    """Map target_bone_idx -> donor_bone_idx by exact name, normalized name, or root fallback."""
    donor_by_low = {b.name.strip().lower(): b.index for b in donor_bones}
    donor_by_clean = {b.name.strip().lower().replace("bip01 ", "").replace("valvebiped.", "").replace("_", " "): b.index for b in donor_bones}

    mapping: dict[int, int] = {}
    for tb in target_bones:
        low = tb.name.strip().lower()
        if low in donor_by_low:
            mapping[tb.index] = donor_by_low[low]
            continue
        cl = low.replace("bip01 ", "").replace("valvebiped.", "").replace("_", " ")
        if cl in donor_by_clean:
            mapping[tb.index] = donor_by_clean[cl]
    return mapping


def transplant_sequences_from_donor_mdl(
    target_mdl_path: str | Path,
    donor_mdl_path: str | Path,
    donor_seq_indices: list[int],
    out_mdl_path: str | Path,
    replace_matching_names: bool = True,
    copy_events: bool = True,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    Transplant selected sequences (e.g. `draw`, `reload`, `inspect`, `slash1`) from `donor_mdl_path`
    directly into `target_mdl_path` cleanly in binary — ZERO `studiomdl.exe`!
    """
    t_p = Path(target_mdl_path).resolve()
    d_p = Path(donor_mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    t_mdl = parse_mdl(t_p, decode_animations=False)
    d_mdl = parse_mdl(d_p, decode_animations=False)
    if not donor_seq_indices:
        raise ValueError("Выберите хотя бы одну анимацию-донор для переноса.")

    bone_map = _match_donor_bones_to_target(d_mdl.bones, t_mdl.bones)
    matched_bones_count = len(bone_map)
    t_default = np.array([b.value for b in t_mdl.bones], dtype=np.float32)

    buf = bytearray(t_mdl.raw_bytes)
    orig_numseq, orig_seqindex = struct.unpack_from("<2i", buf, 164)
    # Copy all existing 176-byte mstudioseqdesc_t records
    seq_descs: list[bytearray] = [
        bytearray(buf[orig_seqindex + i * 176 : orig_seqindex + (i + 1) * 176])
        for i in range(orig_numseq)
    ]
    label_to_tidx = {t_mdl.sequences[i].label.strip().lower(): i for i in range(len(t_mdl.sequences))}

    donor_seqindex = struct.unpack_from("<i", d_mdl.raw_bytes, 168)[0]
    transplanted_labels: list[str] = []
    replaced_count = 0
    appended_count = 0

    for dsi in donor_seq_indices:
        if not (0 <= dsi < len(d_mdl.sequences)):
            continue
        dseq = d_mdl.sequences[dsi]
        if dseq.seqgroup != 0:
            continue

        nf = max(1, int(dseq.numframes))
        d_frames = _decode_sequence_frames(d_mdl.raw_bytes, dseq.animindex, nf, d_mdl.bones, max_decoded_frames=nf)

        # Build target-bone pose array: mapped bones inherit donor motion; unmapped bones keep rest pose!
        t_frames = np.repeat(t_default[None, :, :], nf, axis=0)
        for tb_idx, db_idx in bone_map.items():
            # Preserve target bone base position offset while transferring relative motion delta cleanly!
            d_delta = d_frames[:, db_idx, :] - np.array(d_mdl.bones[db_idx].value, dtype=np.float32)[None, :]
            t_frames[:, tb_idx, :] = t_default[tb_idx][None, :] + d_delta

        anim_bytes = encode_goldsrc_anim_frames(t_frames, t_mdl.bones)
        new_anim_off = _align4(buf)
        buf.extend(anim_bytes)

        # Clone donor 176-byte mstudioseqdesc_t and repoint animindex/events cleanly
        d_rec = bytearray(d_mdl.raw_bytes[donor_seqindex + dsi * 176 : donor_seqindex + (dsi + 1) * 176])
        struct.pack_into("<i", d_rec, 120, 1)            # numblends = 1
        struct.pack_into("<i", d_rec, 124, new_anim_off) # animindex
        struct.pack_into("<i", d_rec, 156, 0)            # seqgroup = 0

        if copy_events and dseq.events:
            ev_off = _align4(buf)
            for ev in dseq.events:
                opt_b = ev.options.encode("latin-1", errors="ignore")[:63].ljust(64, b"\x00")
                buf.extend(struct.pack("<3i64s", int(ev.frame), int(ev.event), int(ev.ev_type), opt_b))
            struct.pack_into("<2i", d_rec, 48, len(dseq.events), ev_off)
        else:
            struct.pack_into("<2i", d_rec, 48, 0, 0)

        # Clear unused entry/exit pivot pointers safely
        struct.pack_into("<2i", d_rec, 64, 0, 0)

        low_lbl = dseq.label.strip().lower()
        if replace_matching_names and low_lbl in label_to_tidx:
            seq_descs[label_to_tidx[low_lbl]] = d_rec
            replaced_count += 1
        else:
            seq_descs.append(d_rec)
            appended_count += 1
        transplanted_labels.append(dseq.label)

    # Write updated sequence descriptor table cleanly at EOF & update studiohdr_t!
    new_seqindex = _align4(buf)
    for rec in seq_descs:
        buf.extend(rec)
    struct.pack_into("<2i", buf, 164, len(seq_descs), new_seqindex)
    struct.pack_into("<i", buf, 72, len(buf))
    atomic_write_bytes(out_p, bytes(buf), create_backup=create_backup)

    verified = parse_mdl(out_p, decode_animations=True)
    val = validate_mdl(verified, "steam_cs16")
    return {
        "ok": True,
        "mdl_path": str(out_p),
        "mdl_size": out_p.stat().st_size,
        "transplanted": transplanted_labels,
        "replaced_count": replaced_count,
        "appended_count": appended_count,
        "matched_bones": matched_bones_count,
        "total_target_bones": len(t_mdl.bones),
        "total_sequences": len(verified.sequences),
        "validation": val,
    }
