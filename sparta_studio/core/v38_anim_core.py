"""Shared animation maths and lossless animation writing for GoldSrc MDL v10.

Only the bones that really changed are encoded again; the streams of every other bone are copied byte for byte.
When a new motion does not fit the 16-bit range of a bone channel, the channel scale is widened and the same channel is
re-quantised in every sequence, so nothing is silently clipped.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

import numpy as np

from sparta_studio.core.mdl_binary_edit import (
    ATTACH, BONE, EVENT, SEQ, _decode_stream, _i, _load, _name, _save, _splice, _stream_len, _w, anim_block_end, clean_mdl_name,
)
from sparta_studio.core.v35_anim_donor_tweaker import _encode_rle_int16_channel

MAX_SEQUENCES = 2048


# ---------------------------------------------------------------------------
# Rotations: GoldSrc stores XYZ Euler angles, R = Rz * Ry * Rx
# ---------------------------------------------------------------------------

def euler_to_mat(ang: np.ndarray) -> np.ndarray:
    """(..., 3) radians -> (..., 3, 3)."""
    ang = np.asarray(ang, dtype=np.float64)
    c, s = np.cos(ang), np.sin(ang)
    cx, cy, cz = c[..., 0], c[..., 1], c[..., 2]
    sx, sy, sz = s[..., 0], s[..., 1], s[..., 2]
    m = np.empty(ang.shape[:-1] + (3, 3))
    m[..., 0, 0], m[..., 0, 1], m[..., 0, 2] = cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx
    m[..., 1, 0], m[..., 1, 1], m[..., 1, 2] = sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx
    m[..., 2, 0], m[..., 2, 1], m[..., 2, 2] = -sy, cy * sx, cy * cx
    return m


def mat_to_euler(m: np.ndarray) -> np.ndarray:
    """(..., 3, 3) -> (..., 3) radians, safe at the poles."""
    m = np.asarray(m, dtype=np.float64)
    flat = np.hypot(m[..., 0, 0], m[..., 1, 0])
    ry = np.arctan2(-m[..., 2, 0], flat)
    pole = flat < 1e-7
    rx = np.where(pole, np.arctan2(-m[..., 1, 2], m[..., 1, 1]), np.arctan2(m[..., 2, 1], m[..., 2, 2]))
    rz = np.where(pole, 0.0, np.arctan2(m[..., 1, 0], m[..., 0, 0]))
    return np.stack([rx, ry, rz], axis=-1)


def rotvec_to_mat(v: np.ndarray) -> np.ndarray:
    """Axis * angle (radians) -> rotation matrix."""
    v = np.asarray(v, dtype=np.float64)
    a = np.linalg.norm(v, axis=-1, keepdims=True)
    k = np.where(a > 1e-12, v / np.maximum(a, 1e-12), 0.0)
    x, y, z = k[..., 0], k[..., 1], k[..., 2]
    zero = np.zeros_like(x)
    km = np.stack([zero, -z, y, z, zero, -x, -y, x, zero], axis=-1).reshape(v.shape[:-1] + (3, 3))
    a = a[..., None]
    return np.eye(3) + np.sin(a) * km + (1.0 - np.cos(a)) * (km @ km)


def mat_to_rotvec(m: np.ndarray) -> np.ndarray:
    m = np.asarray(m, dtype=np.float64)
    w = np.stack([m[..., 2, 1] - m[..., 1, 2], m[..., 0, 2] - m[..., 2, 0], m[..., 1, 0] - m[..., 0, 1]], axis=-1)
    s = np.linalg.norm(w, axis=-1)
    c = np.trace(m, axis1=-2, axis2=-1) - 1.0
    a = np.arctan2(s, c)
    out = np.where(s[..., None] > 1e-9, w / np.maximum(s, 1e-9)[..., None] * a[..., None], w * 0.5)
    near_pi = (s <= 1e-6) & (c < 0)
    if np.any(near_pi):
        flat, fm = out.reshape(-1, 3), m.reshape(-1, 3, 3)
        for i in np.flatnonzero(near_pi.reshape(-1)):
            d = np.sqrt(np.maximum((np.diag(fm[i]) + 1.0) * 0.5, 0.0))
            k = int(np.argmax(d))
            axis = (fm[i][:, k] + np.eye(3)[k]) / max(2.0 * d[k], 1e-9)
            flat[i] = axis / max(np.linalg.norm(axis), 1e-9) * np.pi
        out = flat.reshape(out.shape)
    return out


def bone_order(parents: list[int]) -> list[int]:
    """Parents before children, damaged files with cycles included."""
    n, order, state = len(parents), [], [0] * len(parents)
    for i in range(n):
        chain, j = [], i
        while 0 <= j < n and state[j] == 0:
            state[j] = 1
            chain.append(j)
            j = parents[j]
        order.extend(reversed(chain))
    return order


def world_matrices(poses: np.ndarray, parents: list[int]) -> np.ndarray:
    """(F, B, 6) local poses -> (F, B, 3, 4) world matrices."""
    poses = np.nan_to_num(np.asarray(poses, dtype=np.float64))
    rot = euler_to_mat(poses[..., 3:6])
    out = np.empty(poses.shape[:2] + (3, 4))
    done = [False] * len(parents)
    for b in bone_order(parents):
        p = parents[b]
        if 0 <= p < len(parents) and p != b and done[p]:
            out[:, b, :, :3] = out[:, p, :, :3] @ rot[:, b]
            out[:, b, :, 3] = np.einsum("fij,fj->fi", out[:, p, :, :3], poses[:, b, :3]) + out[:, p, :, 3]
        else:
            out[:, b, :, :3] = rot[:, b]
            out[:, b, :, 3] = poses[:, b, :3]
        done[b] = True
    return out


def bind_pose(mdl) -> np.ndarray:
    return np.array([b.value for b in mdl.bones], dtype=np.float64).reshape(-1, 6)


def decode_poses(mdl, seq_index: int, blend: int = 0, frames: int | None = None) -> np.ndarray:
    """Every frame of one sequence as (F, B, 6); animations kept in …01.mdl files are read from there by the parser."""
    seq = mdl.sequences[seq_index]
    nf = max(1, int(seq.numframes))
    if seq.seqgroup != 0:
        if seq.frames is None:
            raise ValueError("Анимации этой модели лежат в отдельном файле …01.mdl, а его рядом нет.")
        return np.asarray(seq.frames, dtype=np.float64)
    base = bind_pose(mdl)
    out = np.repeat(base[None], nf, axis=0)
    buf, nb = mdl.raw_bytes, len(mdl.bones)
    blend = max(0, min(blend, max(1, seq.numblends) - 1))
    for b in range(nb):
        at = seq.animindex + (blend * nb + b) * 12
        if at < 0 or at + 12 > len(buf):
            continue
        for ch, rel in enumerate(struct.unpack_from("<6H", buf, at)):
            if rel:
                out[:, b, ch] += np.asarray(_decode_stream(buf, at + rel, nf), dtype=np.float64) * mdl.bones[b].scale[ch]
    return out if frames is None else out[:frames]


def gait_bones(mdl) -> list[int]:
    """Bones a player takes from the gait sequence (StudioSetupBones): everything outside the spine branch."""
    low = [b.name.strip().lower() for b in mdl.bones]
    if "bip01 spine" not in low or "bip01 pelvis" not in low:
        return []
    out, copy = [], True
    for i, b in enumerate(mdl.bones):
        if low[i] == "bip01 spine":
            copy = False
        elif 0 <= b.parent < len(low) and low[b.parent] == "bip01 pelvis":
            copy = True
        if copy:
            out.append(i)
    return out


def gait_for(mdl, label: str) -> int:
    """Sequence that drives the legs while the given upper-body sequence plays on a player; -1 if the sequence is full-body."""
    low = label.strip().lower()
    want = ("crouch_idle",) if low.startswith("crouch_") and low not in ("crouch_idle", "crouch_die") else ("idle1", "idle") if low.startswith("ref_") else ()
    for name in want:
        for s in mdl.sequences:
            if s.label.strip().lower() == name:
                return s.index
    return -1


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

def _wrap(delta: np.ndarray) -> np.ndarray:
    return (delta + np.pi) % (2.0 * np.pi) - np.pi


def _deltas(arr: np.ndarray, value: np.ndarray) -> np.ndarray:
    d = np.asarray(arr, dtype=np.float64) - value
    d[..., 3:6] = _wrap(d[..., 3:6])
    return d


def write_sequences(
    mdl_path: str | Path,
    out_path: str | Path,
    replace: dict[int, dict[str, Any]] | None = None,
    append: list[dict[str, Any]] | None = None,
    buf: bytearray | None = None,
) -> dict[str, Any]:
    """Write new motion into sequences.

    ``replace[seq] = {"bones": {bone: (blends, F, 6)}, "frames": F}`` and optional ``fps``, ``loop``; when the frame count changes all bones must be given.
    ``append`` items: ``{"name", "poses": (F, B, 6), "fps", "loop", "events": [(frame, id, type, bytes64)], "like": seq}``.
    New sequences go to the end of the list: plugins address sequences by number.
    """
    src, out = Path(mdl_path).resolve(), Path(out_path).resolve()
    buf = _load(src) if buf is None else buf
    replace, append = dict(replace or {}), list(append or [])
    bones, b0, nseq, s0 = _i(buf, 140), _i(buf, 144), _i(buf, 164), _i(buf, 168)
    if nseq + len(append) > MAX_SEQUENCES:
        raise ValueError(f"В модели не может быть больше {MAX_SEQUENCES} анимаций.")
    values = np.array([struct.unpack_from("<6f", buf, b0 + i * BONE + 64) for i in range(bones)], dtype=np.float64).reshape(-1, 6)
    scales = np.array([struct.unpack_from("<6f", buf, b0 + i * BONE + 88) for i in range(bones)], dtype=np.float64).reshape(-1, 6)

    names = {_name(buf, s0 + i * SEQ).lower() for i in range(nseq)}
    for item in append:
        item["name"] = clean_mdl_name(item["name"], "анимации")
        if item["name"].lower() in names:
            raise ValueError(f"Анимация «{item['name']}» в этой модели уже есть. Введите другое имя.")
        names.add(item["name"].lower())

    # 1. Range of the new motion -> channel scales
    need = np.zeros_like(scales)
    new_d: dict[tuple[int, int], np.ndarray] = {}
    for si, spec in replace.items():
        if not 0 <= si < nseq or _i(buf, s0 + si * SEQ + 156) != 0:
            raise ValueError("Эта анимация лежит в отдельном файле …01.mdl. Сначала объедините модель через вкладку QC.")
        blends, frames = max(1, _i(buf, s0 + si * SEQ + 120)), max(1, _i(buf, s0 + si * SEQ + 56))
        if int(spec.get("frames", frames)) != frames and len(spec["bones"]) != bones:
            raise ValueError("Внутренняя ошибка: при смене длины нужны все кости.")
        for b, arr in spec["bones"].items():
            arr = np.asarray(arr, dtype=np.float64)
            if arr.ndim == 2:
                arr = np.repeat(arr[None], blends, axis=0)
            if not np.all(np.isfinite(arr)):
                raise ValueError("В анимации получились неверные числа. Отмените последнее действие и повторите.")
            d = _deltas(arr, values[b])
            new_d[(si, b)] = d
            need[b] = np.maximum(need[b], np.abs(d).max(axis=(0, 1)))
    app_d = []
    for item in append:
        poses = np.asarray(item["poses"], dtype=np.float64)
        if poses.ndim != 3 or poses.shape[1:] != (bones, 6) or not np.all(np.isfinite(poses)):
            raise ValueError("Анимация не подходит к скелету этой модели.")
        d = _deltas(poses, values)
        app_d.append(d)
        need = np.maximum(need, np.abs(d).max(axis=0))
    eps = np.array([1e-4] * 3 + [1e-5] * 3)
    grow = (need > eps) & (need > np.abs(scales) * 32767.0)
    new_scales = np.where(grow, need / 32700.0, scales)
    ratio = np.where(grow & (scales != 0), scales / np.where(new_scales == 0, 1.0, new_scales), 1.0)
    safe = np.where(new_scales == 0, 1.0, new_scales)
    for b in range(bones):
        if grow[b].any():
            struct.pack_into("<6f", buf, b0 + b * BONE + 88, *(float(v) for v in new_scales[b]))

    def quant(d: np.ndarray, b: int, ch: int) -> bytes | None:
        if new_scales[b, ch] == 0:
            return None
        q = np.clip(np.rint(d / safe[b, ch]), -32767, 32767).astype(int)
        return _encode_rle_int16_channel(q.tolist()) if q.any() else None

    def pack(blends: int, stream) -> bytes:
        tab = bones * blends * 12
        table, data = bytearray(tab), bytearray()
        for k in range(bones * blends):
            offs = []
            for ch in range(6):
                raw = stream(k // bones, k % bones, ch)
                rel = 0
                if raw:
                    rel = tab + len(data) - k * 12
                    if rel > 65535:
                        raise ValueError("Анимация слишком длинная для одного блока GoldSrc (64 КБ). Уменьшите число кадров.")
                    data += raw
                offs.append(rel)
            struct.pack_into("<6H", table, k * 12, *offs)
        body = bytes(table + data)
        return body + b"\x00" * (-len(body) % 4)

    # 2. Rebuild every block that has new motion or a re-scaled channel
    any_grow = bool((ratio != 1.0).any())
    spans: dict[int, tuple[int, int]] = {}
    users: dict[int, list[int]] = {}
    for i in range(nseq):
        so = s0 + i * SEQ
        if _i(buf, so + 156) != 0:
            if any_grow:
                raise ValueError("Часть анимаций лежит в отдельных файлах …01.mdl. Сначала объедините модель через вкладку QC.")
            continue
        anim = _i(buf, so + 124)
        if anim > 0:
            users.setdefault(anim, []).append(i)
            end = anim_block_end(buf, anim, bones, max(1, _i(buf, so + 120)), max(1, _i(buf, so + 56)))
            spans[anim] = (anim, max(end, spans.get(anim, (0, 0))[1]))
    ordered = sorted(spans.values())
    tangled = any(b[0] < a[1] for a, b in zip(ordered, ordered[1:]))

    blocks: list[tuple[int, bytes, bool]] = []       # sequence, data, replace in place
    for anim, seqs in users.items():
        todo = [i for i in seqs if i in replace]
        rest = [i for i in seqs if i not in replace]
        if not any_grow:
            rest = []
        for i in todo + rest:
            so = s0 + i * SEQ
            blends, frames = max(1, _i(buf, so + 120)), max(1, _i(buf, so + 56))
            nframes = int(replace.get(i, {}).get("frames", frames))

            def stream(bl: int, b: int, ch: int, i=i, anim=anim, frames=frames) -> bytes | None:
                d = new_d.get((i, b))
                if d is not None:
                    return quant(d[min(bl, len(d) - 1), :, ch], b, ch)
                at = anim + (bl * bones + b) * 12
                rel = struct.unpack_from("<H", buf, at + ch * 2)[0]
                if not rel:
                    return None
                if ratio[b, ch] == 1.0:
                    return bytes(buf[at + rel : at + rel + _stream_len(buf, at + rel, frames)])
                vals = np.rint(np.asarray(_decode_stream(buf, at + rel, frames)) * ratio[b, ch]).astype(int)
                return _encode_rle_int16_channel(vals.tolist()) if vals.any() else None

            blocks.append((i, pack(blends, stream), not tangled and len(seqs) == 1))
            if "fps" in replace.get(i, {}):
                struct.pack_into("<f", buf, so + 32, float(replace[i]["fps"]))
                _w(buf, so + 36, _i(buf, so + 36) & ~1 | int(bool(replace[i].get("loop"))))
            if nframes != frames:
                _w(buf, so + 56, nframes)
                k_len = (nframes - 1) / max(1, frames - 1)          # sounds and flashes stay on their moment of the motion
                keep = [struct.unpack_from("<3i64s", buf, _i(buf, so + 52) + k * EVENT) for k in range(max(0, _i(buf, so + 48)))]
                raw = b"".join(struct.pack("<3i64s", max(0, min(int(round(f * k_len)), nframes - 1)), e, t, o) for f, e, t, o in keep)
                buf[_i(buf, so + 52) : _i(buf, so + 52) + len(raw)] = raw

    edits, tail = [], []
    for i, data, inplace in blocks:
        anim, end = spans[_i(buf, s0 + i * SEQ + 124)]
        if inplace:
            edits.append((anim, end, data + b"\x00" * ((end - anim - len(data)) % 4)))
        else:
            tail.append((i, data))
    # 3. New sequence records
    if append:
        records = b""
        for item, d in zip(append, app_d):
            like = s0 + max(0, min(nseq - 1, int(item.get("like", 0)))) * SEQ
            rec = bytearray(buf[like : like + SEQ]) if nseq else bytearray(SEQ)
            rec[0:32] = item["name"].encode("ascii").ljust(32, b"\x00")
            struct.pack_into("<f2i", rec, 32, float(item.get("fps", 30.0)), int(bool(item.get("loop"))), 0)      # fps, flags, activity
            struct.pack_into("<8i", rec, 44, 0, 0, 0, len(d), 0, 0, 0, 0)     # weight, events, frames, pivots, motion type, motion bone
            struct.pack_into("<3f", rec, 76, 0.0, 0.0, 0.0)                   # linear movement
            struct.pack_into("<2i", rec, 88, 0, 0)                            # automove indices
            struct.pack_into("<2i", rec, 120, 1, 0)                           # one blend, data offset is set below
            rec[128:176] = b"\x00" * 48                                       # blend params, sequence group, transitions
            records += bytes(rec)
        at = s0 + nseq * SEQ
        edits.append((at, at, records))
    if edits:
        buf = _splice(buf, edits)
        s0 = _i(buf, 168)
    if append:
        _w(buf, 164, nseq + len(append))
        for k, d in enumerate(app_d):
            tail.append((nseq + k, pack(1, lambda bl, b, ch, d=d: quant(d[:, b, ch], b, ch))))
    for i, data in tail:
        buf.extend(b"\x00" * (-len(buf) % 4))
        _w(buf, s0 + i * SEQ + 124, len(buf))
        buf.extend(data)
    for k, item in enumerate(append):
        evs = item.get("events") or []
        if evs:
            buf.extend(b"\x00" * (-len(buf) % 4))
            struct.pack_into("<2i", buf, s0 + (nseq + k) * SEQ + 48, len(evs), len(buf))
            for ev in evs:
                buf.extend(struct.pack("<3i64s", *ev))
    return _save(src, out, buf)


__all__ = [
    "ATTACH", "bind_pose", "bone_order", "decode_poses", "euler_to_mat", "mat_to_euler", "gait_bones", "gait_for", "mat_to_rotvec", "rotvec_to_mat",
    "world_matrices", "write_sequences",
]
