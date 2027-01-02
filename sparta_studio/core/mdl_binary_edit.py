"""Lossless in-place editing of GoldSrc MDL v10 skeletons and sequences.

Recompiling a player model through studiomdl.exe overflows on 111 sequences, and the transplant
fallback then keeps the original bones and animations, so edits made in QC/SMD were silently lost.
Everything here patches the binary directly: bones, sequence records and RLE animation blocks are
replaced in place and every file offset behind them is relocated, the rest stays byte-for-byte.
"""

from __future__ import annotations

import math
import shutil
import struct
from pathlib import Path
from typing import Any, Callable

import numpy as np

from sparta_studio.app_info import atomic_write_bytes

BONE, CTRL, HITBOX, SEQ, SEQGROUP, TEX = 112, 24, 32, 176, 104, 80
BODYPART, SUBMODEL, MESH, ATTACH, EVENT, PIVOT = 76, 112, 20, 88, 76, 20
MAX_BONES = 128


def _i(buf: bytes | bytearray, off: int) -> int:
    return struct.unpack_from("<i", buf, off)[0]


def _w(buf: bytearray, off: int, val: int) -> None:
    struct.pack_into("<i", buf, off, int(val))


def _name(buf: bytes | bytearray, off: int, size: int = 32) -> str:
    return bytes(buf[off : off + size]).split(b"\x00", 1)[0].decode("cp1251", errors="replace")


def clean_mdl_name(text: str, what: str) -> str:
    """Validate a bone/sequence name for the fixed 32-byte GoldSrc field."""
    name = (text or "").strip()
    if not name:
        raise ValueError(f"Введите имя {what}.")
    if not name.isascii() or '"' in name or any(ord(c) < 32 for c in name):
        raise ValueError(f"Имя {what} может содержать только латинские буквы, цифры и знаки, без кавычек.")
    if len(name) > 31:
        raise ValueError(f"Имя {what} длиннее 31 символа — GoldSrc его обрежет. Сократите имя.")
    return name


def _load(path: str | Path) -> bytearray:
    buf = bytearray(Path(path).resolve().read_bytes())
    if len(buf) < 244 or buf[:4] != b"IDST" or _i(buf, 4) != 10:
        raise ValueError("Файл не является моделью GoldSrc MDL v10.")
    return buf


def _save(src: Path, out: Path, buf: bytearray) -> dict[str, Any]:
    from sparta_studio.core.validator import validate_file_path

    _w(buf, 72, len(buf))
    atomic_write_bytes(out, bytes(buf), create_backup=False)
    # Keep external texture / sequence-group files next to the edited model
    if out.parent != src.parent or out.stem != src.stem:
        for sib in src.parent.glob("*.mdl"):
            tail = sib.stem[len(src.stem):]
            if sib.stem.lower().startswith(src.stem.lower()) and (tail.lower() == "t" or (len(tail) == 2 and tail.isdigit())):
                shutil.copy2(sib, out.with_name(out.stem + tail + sib.suffix))
    return {"mdl_path": str(out), "mdl_size": len(buf), "validation": validate_file_path(out)}


def ensure_self_contained(mdl_path: str | Path, work_dir: str | Path) -> Path:
    """Models with animations in external …01.mdl files are first rebuilt into a single file."""
    src = Path(mdl_path).resolve()
    buf = _load(src)
    if all(_i(buf, _i(buf, 168) + i * SEQ + 156) == 0 for i in range(_i(buf, 164))):
        return src
    from sparta_studio.core.smd_qc import compile_qc, decompile_mdl

    dec = decompile_mdl(src, Path(work_dir) / "self_contained")
    comp = compile_qc(dec["qc_path"], cwd=dec["out_dir"], validate_output=False)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Не удалось объединить модель с файлами анимаций.\n{comp['hint']}")
    return Path(comp["mdl_path"])


# ---------------------------------------------------------------------------
# Splicing with offset relocation
# ---------------------------------------------------------------------------

def _splice(buf: bytearray, edits: list[tuple[int, int, bytes]]) -> bytearray:
    """Replace [start, end) ranges and relocate every absolute offset of the MDL."""
    edits = sorted((e for e in edits if e[0] != e[1] or e[2]), key=lambda e: (e[0], e[1]))
    for a, b in zip(edits, edits[1:]):
        if b[0] < a[1]:
            raise ValueError("Блоки анимаций в файле перекрываются — такую модель можно править только через декомпиляцию.")
    if any((len(new) - (end - start)) % 4 for start, end, new in edits):
        raise ValueError("Внутренняя ошибка: нарушено выравнивание MDL.")

    def moved(off: int) -> int:
        shift = 0
        for start, end, new in edits:
            if off < end:
                break
            shift += len(new) - (end - start)
        return off + shift

    src = bytes(buf)
    n = len(src)

    def fix(off: int) -> None:
        val = _i(src, off)
        if 0 < val <= n:
            _w(buf, off, moved(val))

    # Header tables: bones, controllers, hitboxes, sequences, groups, textures, skins, bodyparts, attachments, sounds, transitions
    for off in (144, 152, 160, 168, 176, 184, 188, 200, 208, 216, 224, 232, 240):
        fix(off)
    for i in range(_i(src, 164)):
        so = _i(src, 168) + i * SEQ
        for field in (52, 64, 88, 92):
            fix(so + field)
        if _i(src, so + 156) == 0:
            fix(so + 124)
    for i in range(_i(src, 180)):
        fix(_i(src, 184) + i * TEX + 76)
    for m_at in _bodypart_models(src, fix):
        for field in (76, 84, 88, 96, 100, 108):
            fix(m_at + field)
        for k in range(_i(src, m_at + 72)):
            fix(_i(src, m_at + 76) + k * MESH + 4)

    out = bytearray()
    pos = 0
    for start, end, new in edits:
        out += buf[pos:start]
        out += new
        pos = end
    out += buf[pos:]
    _w(out, 72, len(out))
    return out


def _bodypart_models(src: bytes | bytearray, fix: Callable[[int], None] | None = None) -> list[int]:
    models: list[int] = []
    for i in range(_i(src, 204)):
        at = _i(src, 208) + i * BODYPART
        if fix is not None:
            fix(at + 72)
        models.extend(_i(src, at + 72) + k * SUBMODEL for k in range(_i(src, at + 64)))
    return models


# ---------------------------------------------------------------------------
# RLE animation blocks
# ---------------------------------------------------------------------------

def _stream_len(buf: bytes | bytearray, at: int, frames: int) -> int:
    pos, left, n = at, frames, len(buf)
    while left > 0 and pos + 2 <= n:
        valid, total = buf[pos], buf[pos + 1]
        pos += 2 + valid * 2
        if total == 0:
            break
        left -= total
    return pos - at


def anim_block_end(buf: bytes | bytearray, animidx: int, bones: int, blends: int, frames: int) -> int:
    """End offset of one sequence's animation block (offset table + RLE streams)."""
    n_buf = len(buf)
    end = animidx + bones * blends * 12
    for k in range(bones * blends):
        at = animidx + k * 12
        if at < 0 or at + 12 > n_buf:
            break
        for rel in struct.unpack_from("<6H", buf, at):
            if rel:
                end = max(end, at + rel + _stream_len(buf, at + rel, frames))
    return min(end, n_buf)


def _decode_stream(buf: bytes | bytearray, at: int, frames: int) -> list[int]:
    vals: list[int] = []
    pos = at
    n_buf = len(buf)
    while len(vals) < frames and 0 <= pos and pos + 2 <= n_buf:
        valid, total = buf[pos], buf[pos + 1]
        if total == 0:
            break
        if valid and pos + 2 + valid * 2 > n_buf:
            avail = max(0, (n_buf - (pos + 2)) // 2)
            run = list(struct.unpack_from(f"<{avail}h", buf, pos + 2)) if avail else [0]
            vals.extend(run[:total])
            vals.extend([run[-1]] * max(0, total - len(run)))
            break
        run = list(struct.unpack_from(f"<{valid}h", buf, pos + 2)) if valid else [0]
        vals.extend(run[:total])
        vals.extend([run[-1]] * (total - len(run)))
        pos += 2 + valid * 2
    vals.extend([vals[-1] if vals else 0] * (frames - len(vals)))
    return vals[:frames]


def _seq_block(buf: bytearray, seq_index: int) -> tuple[int, int, int, int, int]:
    """(sequence offset, animindex, block end, blends, frames); refuses external or shared blocks."""
    so = _i(buf, 168) + seq_index * SEQ
    if _i(buf, so + 156) != 0:
        raise ValueError(
            "Анимации этой модели лежат в отдельных файлах (…01.mdl). Сначала объедините их с моделью через вкладку QC."
        )
    anim, blends, frames = _i(buf, so + 124), max(1, _i(buf, so + 120)), max(1, _i(buf, so + 56))
    return so, anim, anim_block_end(buf, anim, _i(buf, 140), blends, frames), blends, frames


def _padded(data: bytes, old_len: int) -> bytes:
    """Pad so the size difference stays a multiple of four and later tables keep their alignment."""
    return data + b"\x00" * ((old_len - len(data)) % 4)


def _retable(buf: bytearray, anim: int, end: int, blends: int, bones: int, keep: list[int | None]) -> bytes:
    """Rebuild the per-bone offset tables for a new bone list; streams are copied verbatim."""
    old_tab, new_tab = bones * blends * 12, len(keep) * blends * 12
    table = bytearray(new_tab)
    for bl in range(blends):
        for ni, old in enumerate(keep):
            if old is None:
                continue
            old_at, new_at = (bl * bones + old) * 12, (bl * len(keep) + ni) * 12
            offs = []
            for rel in struct.unpack_from("<6H", buf, anim + old_at):
                if rel:
                    if old_at + rel < old_tab:
                        raise ValueError("Нестандартная раскладка анимаций — эту модель можно править только через декомпиляцию.")
                    rel = old_at + rel - old_tab + new_tab - new_at
                    if rel > 65535:
                        raise ValueError("Анимация слишком длинная: добавить ещё одну кость в этот файл нельзя.")
                offs.append(rel)
            struct.pack_into("<6H", table, new_at, *offs)
    return _padded(bytes(table) + bytes(buf[anim + old_tab : end]), end - anim)


# ---------------------------------------------------------------------------
# Skeleton
# ---------------------------------------------------------------------------

def _bind_matrices(buf: bytearray) -> np.ndarray:
    mats = np.tile(np.eye(4), (_i(buf, 140), 1, 1))
    for i in range(len(mats)):
        at = _i(buf, 144) + i * BONE
        x, y, z, rx, ry, rz = struct.unpack_from("<6f", buf, at + 64)
        cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
        local = np.eye(4)
        local[:3, :3] = (
            np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
            @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
            @ np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
        )
        local[:3, 3] = (x, y, z)
        parent = _i(buf, at + 32)
        mats[i] = mats[parent] @ local if 0 <= parent < i else local
    return mats


def _rebind_vertices(buf: bytearray, old: int, new: int) -> int:
    """Move all vertices and normals from one bone to another without moving them in the bind pose."""
    mats = _bind_matrices(buf)
    rel = np.linalg.inv(mats[new]) @ mats[old]
    moved = 0
    done: set[int] = set()
    for m_at in _bodypart_models(buf):
        nv, vinfo, verts, nn, ninfo, norms = struct.unpack_from("<6i", buf, m_at + 80)
        for cnt, info, data, is_pos in ((nv, vinfo, verts, True), (nn, ninfo, norms, False)):
            if cnt <= 0 or info in done:
                continue
            done.add(info)
            for k in range(cnt):
                if buf[info + k] != old:
                    continue
                buf[info + k] = new
                v = rel[:3, :3] @ np.array(struct.unpack_from("<3f", buf, data + k * 12))
                if is_pos:
                    v = v + rel[:3, 3]
                    moved += 1
                struct.pack_into("<3f", buf, data + k * 12, *(float(c) for c in v))
    return moved


def _bone_in_use(buf: bytearray, idx: int) -> str:
    """Why a bone cannot be removed from the file ('' if it can)."""
    n = _i(buf, 140)
    if any(_i(buf, _i(buf, 144) + i * BONE + 32) == idx for i in range(n)):
        return "у неё есть дочерние кости"
    if any(_i(buf, _i(buf, 160) + i * HITBOX) == idx for i in range(_i(buf, 156))):
        return "на ней держится хитбокс"
    if any(_i(buf, _i(buf, 216) + i * ATTACH + 36) == idx for i in range(_i(buf, 212))):
        return "на ней держится точка крепления"
    if any(_i(buf, _i(buf, 152) + i * CTRL) == idx for i in range(_i(buf, 148))):
        return "ею управляет контроллер"
    if any(_i(buf, _i(buf, 168) + i * SEQ + 156) != 0 for i in range(_i(buf, 164))):
        return "анимации лежат в отдельных файлах"
    return ""


def _resize_skeleton(buf: bytearray, keep: list[int | None], bone_table: bytes) -> bytearray:
    bones = _i(buf, 140)
    b0 = _i(buf, 144)
    edits = [(b0, b0 + bones * BONE, bone_table)]
    seen: dict[int, tuple[int, int]] = {}
    for i in range(_i(buf, 164)):
        _so, anim, end, blends, frames = _seq_block(buf, i)
        if anim <= 0:
            continue
        if anim in seen:
            if seen[anim] != (blends, frames):
                raise ValueError("Две секвенции используют один блок анимации по-разному — модель можно править только через декомпиляцию.")
            continue
        seen[anim] = (blends, frames)
        edits.append((anim, end, _retable(buf, anim, end, blends, bones, keep)))
    out = _splice(buf, edits)
    _w(out, 140, len(keep))
    return out


def edit_skeleton_binary(
    mdl_path: str | Path,
    out_mdl_path: str | Path,
    action: str,
    bone_idx: int = 0,
    new_name: str = "",
    parent_idx: int = -1,
    target_bone_idx: int = 0,
    offset_xyz: list[float] | None = None,
) -> dict[str, Any]:
    """rename | add | delete | rebind | reparent | offset_bone on any MDL v10, player models included."""
    src, out = Path(mdl_path).resolve(), Path(out_mdl_path).resolve()
    buf = _load(src)
    bones, b0 = _i(buf, 140), _i(buf, 144)
    names = [_name(buf, b0 + i * BONE) for i in range(bones)]
    if action != "add" and not 0 <= bone_idx < bones:
        raise ValueError("Выберите кость в списке.")
    at = b0 + bone_idx * BONE
    note = ""

    if action in ("rename", "add"):
        name = clean_mdl_name(new_name, "кости")
        if any(n.lower() == name.lower() for i, n in enumerate(names) if action == "add" or i != bone_idx):
            raise ValueError(f"Кость «{name}» в этой модели уже есть. Введите другое имя.")
        packed = name.encode("ascii").ljust(32, b"\x00")

    if action == "rename":
        buf[at : at + 32] = packed
        note = f"Кость «{names[bone_idx]}» теперь называется «{name}»."
    elif action == "add":
        if bones >= MAX_BONES:
            raise ValueError(f"В модели уже {MAX_BONES} костей — это предел GoldSrc.")
        parent = parent_idx if 0 <= parent_idx < bones else (0 if bones else -1)
        pos = [float(v) for v in (offset_xyz or [0.0, 0.0, 0.0])]
        record = packed + struct.pack("<2i6i12f", parent, 0, *([-1] * 6), *pos, 0.0, 0.0, 0.0, *([0.0] * 6))
        buf = _resize_skeleton(buf, [*range(bones), None], bytes(buf[b0 : b0 + bones * BONE]) + record)
        note = f"Добавлена кость «{name}»" + (f" к «{names[parent]}»." if parent >= 0 else ".")
    elif action == "reparent":
        if not -1 <= parent_idx < bone_idx:
            raise ValueError("Родительская кость должна стоять в списке выше выбранной.")
        _w(buf, at + 32, parent_idx)
    elif action == "offset_bone":
        cur = struct.unpack_from("<3f", buf, at + 64)
        struct.pack_into("<3f", buf, at + 64, *(c + float(d) for c, d in zip(cur, offset_xyz or [0.0, 0.0, 0.0])))
    elif action == "rebind":
        if not 0 <= target_bone_idx < bones or target_bone_idx == bone_idx:
            raise ValueError("Выберите другую кость, к которой привязать вершины.")
        note = f"Перенесено вершин: {_rebind_vertices(buf, bone_idx, target_bone_idx)}."
    elif action == "delete":
        parent = _i(buf, at + 32)
        if not 0 <= parent < bones:
            raise ValueError("Корневую кость удалить нельзя: на ней держится вся модель.")
        moved = _rebind_vertices(buf, bone_idx, parent)
        reason = _bone_in_use(buf, bone_idx)
        note = f"Вершины ({moved}) перенесены на «{names[parent]}»."
        if reason:
            note += f" Сама кость «{names[bone_idx]}» осталась: {reason}."
        else:
            keep = [i for i in range(bones) if i != bone_idx]
            low = lambda v: v - 1 if v > bone_idx else v  # noqa: E731
            for i in keep:
                _w(buf, b0 + i * BONE + 32, low(_i(buf, b0 + i * BONE + 32)))
            for cnt_off, idx_off, stride, field in ((156, 160, HITBOX, 0), (212, 216, ATTACH, 36), (148, 152, CTRL, 0), (164, 168, SEQ, 72)):
                for i in range(_i(buf, cnt_off)):
                    pos_f = _i(buf, idx_off) + i * stride + field
                    _w(buf, pos_f, low(_i(buf, pos_f)))
            done: set[int] = set()
            for m_at in _bodypart_models(buf):
                for cnt, info in ((_i(buf, m_at + 80), _i(buf, m_at + 84)), (_i(buf, m_at + 92), _i(buf, m_at + 96))):
                    if cnt > 0 and info not in done:
                        done.add(info)
                        buf[info : info + cnt] = bytes(low(v) for v in buf[info : info + cnt])
            table = b"".join(bytes(buf[b0 + i * BONE : b0 + (i + 1) * BONE]) for i in keep)
            buf = _resize_skeleton(buf, keep, table)
            note = f"Кость «{names[bone_idx]}» удалена. " + note
    else:
        raise ValueError(f"Неизвестное действие: {action}")
    return {**_save(src, out, buf), "note": note}


# ---------------------------------------------------------------------------
# Sequences
# ---------------------------------------------------------------------------

def _read_events(buf: bytearray, so: int) -> list[tuple[int, int, int, bytes]]:
    return [struct.unpack_from("<3i64s", buf, _i(buf, so + 52) + k * EVENT) for k in range(max(0, _i(buf, so + 48)))]


def _write_events(buf: bytearray, so: int, events: list[tuple[int, int, int, bytes]]) -> None:
    raw = b"".join(struct.pack("<3i64s", *ev) for ev in sorted(events, key=lambda e: e[0]))
    if len(events) <= max(0, _i(buf, so + 48)):
        at = _i(buf, so + 52)
        buf[at : at + len(raw)] = raw
    else:
        buf.extend(b"\x00" * (-len(buf) % 4))
        _w(buf, so + 52, len(buf))
        buf.extend(raw)
    _w(buf, so + 48, len(events))


def edit_sequence_binary(
    mdl_path: str | Path,
    out_mdl_path: str | Path,
    seq_index: int,
    action: str = "",                      # "" | "rename" | "delete" | "reverse"
    new_name: str = "",
    trim: tuple[int, int] | None = None,   # keep frames [start, end)
    add_event: tuple[int, int, str] | None = None,
    events: list[dict[str, Any]] | None = None,
    fps: float | None = None,
    loop: bool | None = None,
) -> dict[str, Any]:
    """Rename, delete, reverse, trim or re-time one sequence and edit its events without recompiling."""
    from sparta_studio.core.v35_anim_donor_tweaker import _encode_rle_int16_channel

    src, out = Path(mdl_path).resolve(), Path(out_mdl_path).resolve()
    buf = _load(src)
    count, s0 = _i(buf, 164), _i(buf, 168)
    if not 0 <= seq_index < count:
        raise IndexError("Выберите анимацию в списке.")
    so = s0 + seq_index * SEQ
    bones = _i(buf, 140)

    if action == "rename":
        name = clean_mdl_name(new_name, "секвенции")
        if any(_name(buf, s0 + i * SEQ).lower() == name.lower() for i in range(count) if i != seq_index):
            raise ValueError(f"Секвенция «{name}» в этой модели уже есть. Введите другое имя.")
        buf[so : so + 32] = name.encode("ascii").ljust(32, b"\x00")
    elif action == "delete":
        if count <= 1:
            raise ValueError("Нельзя удалить единственную анимацию модели.")
        edits = [(so, so + SEQ, b"")]
        if _i(buf, so + 156) == 0:
            _so, anim, end, _bl, _fr = _seq_block(buf, seq_index)
            others = [_seq_block(buf, i)[1:3] for i in range(count) if i != seq_index and _i(buf, s0 + i * SEQ + 156) == 0]
            if anim > 0 and all(e <= anim or a >= end for a, e in others):
                edits.append((anim, end - (end - anim) % 4, b""))
        buf = _splice(buf, edits)
        _w(buf, 164, count - 1)
        return _save(src, out, buf)
    elif action not in ("", "reverse"):
        raise ValueError(f"Неизвестное действие: {action}")

    if fps and fps > 0:
        struct.pack_into("<f", buf, so + 32, float(fps))
    if loop is not None:
        flags = _i(buf, so + 36)
        _w(buf, so + 36, flags | 1 if loop else flags & ~1)

    frames = max(1, _i(buf, so + 56))
    first, last = 0, frames
    if trim is not None:
        first, last = max(0, int(trim[0])), min(frames, int(trim[1]))
        if last <= first:
            raise ValueError(f"Неверный диапазон кадров: в анимации их {frames}.")
    evs = _read_events(buf, so)
    if events is not None:
        evs = [
            (max(0, int(e.get("frame", 0))), int(e.get("event", 5004)), 0,
             str(e.get("options", "")).replace('"', "").strip().encode("cp1251", errors="replace")[:63])
            for e in events
        ]
    if (first, last) != (0, frames):
        evs = [(f - first, e, t, o) for f, e, t, o in evs if first <= f < last]
    if add_event is not None:
        ev_id, ev_frame, ev_opt = add_event
        evs.append((max(0, min(last - first - 1, int(ev_frame))), int(ev_id), 0, str(ev_opt).replace('"', "").encode("cp1251", errors="replace")[:63]))
    if events is not None or add_event is not None or (first, last) != (0, frames):
        _write_events(buf, so, evs)

    if action == "reverse" or (first, last) != (0, frames):
        _so, anim, end, blends, _fr = _seq_block(buf, seq_index)
        for i in range(count):
            if i != seq_index and _i(buf, s0 + i * SEQ + 156) == 0 and _i(buf, s0 + i * SEQ + 124) == anim:
                raise ValueError("Эту анимацию использует ещё одна секвенция — удалите дубликат и повторите.")
        tab = bones * blends * 12
        table, data = bytearray(tab), bytearray()
        for k in range(bones * blends):
            offs = []
            for rel in struct.unpack_from("<6H", buf, anim + k * 12):
                new_rel = 0
                if rel:
                    vals = _decode_stream(buf, anim + k * 12 + rel, frames)[first:last]
                    if action == "reverse":
                        vals.reverse()
                    if any(vals):
                        new_rel = tab + len(data) - k * 12
                        if new_rel > 65535:
                            raise ValueError("Анимация слишком длинная для одного блока GoldSrc. Обрежьте её короче.")
                        data += _encode_rle_int16_channel(vals)
                offs.append(new_rel)
            struct.pack_into("<6H", table, k * 12, *offs)
        _w(buf, so + 56, last - first)
        if frames > 1 and last - first != frames:
            ratio = (last - first - 1) / float(frames - 1)
            struct.pack_into("<3f", buf, so + 76, *(v * ratio for v in struct.unpack_from("<3f", buf, so + 76)))
        buf = _splice(buf, [(anim, end, _padded(bytes(table + data), end - anim))])
    return _save(src, out, buf)
