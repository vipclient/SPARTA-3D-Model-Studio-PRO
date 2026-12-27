"""Reads compiled AMX Mod X plugins (.amxx): natives, text constants and the exact arguments of precache calls."""

from __future__ import annotations

import re
import struct
import zlib
from pathlib import Path
from typing import Any

import numpy as np

_AMX_MAGIC = 0xF1E0
_FLAG_COMPACT = 0x04
_OP_PUSH_C, _OP_SYSREQ_C = 39, 123
MAX_IMAGE = 64 * 1024 * 1024


def _expand(comp: np.ndarray, count: int) -> np.ndarray:
    """Unpack the variable-length cells of a compact AMX image (7 bits per byte, big-endian, signed first group)."""
    ends = np.flatnonzero((comp & 0x80) == 0)
    if len(ends) == 0:
        return np.zeros(count, dtype=np.uint32)
    starts = np.concatenate([[0], ends[:-1] + 1])
    lens = ends - starts + 1
    first = comp[starts]
    val = np.where(first & 0x40, np.int64(-1), np.int64(0))
    for k in range(int(min(5, lens.max()))):
        on = lens > k
        val[on] = (val[on] << 7) | (comp[starts[on] + k] & 0x7F)
    out = np.zeros(count, dtype=np.uint32)
    n = min(count, len(val))
    out[:n] = (val[:n] & 0xFFFFFFFF).astype(np.uint32)
    return out


def read_amxx(path: str | Path) -> dict[str, Any]:
    """``{"natives", "strings": {address: text}, "calls": [(native, text)]}`` for one plugin."""
    data = Path(path).read_bytes()
    if len(data) < 24 or data[:4] != b"XXMA":
        raise ValueError("Файл не является плагином AMX Mod X.")
    _magic, _ver, sections = struct.unpack_from("<IHB", data, 0)
    image = None
    for i in range(sections):
        cell, disk, size, _mem, off = struct.unpack_from("<BIIII", data, 7 + i * 17)
        if cell == 4 and size <= MAX_IMAGE:
            image = zlib.decompressobj().decompress(data[off : off + disk], MAX_IMAGE)
    if image is None or len(image) < 56:
        raise ValueError("В плагине нет 32-битного кода.")
    _size, magic, _fv, _av, flags, defsize = struct.unpack_from("<iHbbhh", image, 0)
    cod, dat, hea, _stp, _cip, _publics, natives, libs, _pubvars, _tags, _names = struct.unpack_from("<11i", image, 12)
    if magic != _AMX_MAGIC or not 0 < cod <= dat <= hea <= MAX_IMAGE or defsize < 8:
        raise ValueError("Плагин повреждён или собран под другую версию.")
    names = []
    for at in range(natives, libs, defsize):
        p = struct.unpack_from("<I", image, at + 4)[0]
        names.append(image[p : image.index(b"\0", p)].decode("latin-1"))
    total = (hea - cod) // 4
    if flags & _FLAG_COMPACT:
        cells = _expand(np.frombuffer(image, dtype=np.uint8, offset=cod), total)
    else:
        body = image[cod : cod + total * 4]
        cells = np.zeros(total, dtype=np.uint32)
        got = np.frombuffer(body[: len(body) // 4 * 4], dtype="<u4")
        cells[: len(got)] = got
    ncode = (dat - cod) // 4
    code, mem = cells[:ncode], cells[ncode:]
    text = np.where((mem > 0) & (mem < 256), mem, 0).astype(np.uint8).tobytes()
    strings = {m.start() * 4: m.group().decode("cp1251", "replace") for m in re.finditer(rb"[\x20-\xff]{2,}", text)}

    def string_at(addr: int) -> str:
        k = addr // 4
        if addr % 4 or not 0 <= k < len(text):
            return ""
        return text[k : text.find(b"\0", k) if text.find(b"\0", k) >= 0 else len(text)].decode("cp1251", "replace")

    calls: list[tuple[str, str]] = []
    for idx, name in enumerate(names):
        if "precache" not in name.lower():
            continue
        for p in np.flatnonzero((code[:-1] == _OP_SYSREQ_C) & (code[1:] == idx)):
            # push.c <text> ; push.c 4 ; sysreq.c <native>
            if p >= 4 and code[p - 4] == _OP_PUSH_C and code[p - 2] == _OP_PUSH_C and code[p - 1] == 4:
                calls.append((name, string_at(int(code[p - 3]))))
            else:
                calls.append((name, ""))
    return {"natives": names, "strings": strings, "calls": calls}
