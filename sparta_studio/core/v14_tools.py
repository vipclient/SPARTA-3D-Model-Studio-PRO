"""v1.4.0 Pro Core Tools:
  1. MDL Doctor (Repair broken/protected MDLs, fix disappearing $bbox/$cbox, strip anti-decompile traps, auto-split >2048 verts)
  2. Hitbox Fair-Play Analyzer & Auto-Fit (compare vs Steam CS 1.6 sas.mdl, align skin to fair hitboxes OR auto-fit hitboxes to mesh)
  3. Modern 3D / CS:GO / Sketchfab -> CS 1.6 Port Wizard with PBR (Normal + AO + Roughness + Metallic + Emissive) -> 8-bit GoldSrc Diffuse baking
"""

from __future__ import annotations

import math
import re
import shutil
import struct
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from scipy.spatial import cKDTree

from sparta_studio.app_info import atomic_write_bytes, discover_tools
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl, patch_mdl_binary
from sparta_studio.core.model_io import quantize_pil_to_goldsrc_bmp
from sparta_studio.core.poly_optimizer import optimize_smd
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
    transplant_compiled_render_data,
    write_smd,
)
from sparta_studio.core.validator import validate_mdl

# ---------------------------------------------------------------------------
# Internal Skinning Helper (headless, zero OpenGL dependency)
# ---------------------------------------------------------------------------

def _eval_bone_mats_frame(mdl: MdlModel, seq_idx: int = 0, frame_idx: int = 0) -> np.ndarray:
    """Compute world 3x4 bone matrices for a given sequence & frame (handles arbitrary parent order safely)."""
    n_bones = len(mdl.bones)
    if n_bones == 0:
        return np.zeros((1, 3, 4), dtype=np.float32)

    pose = None
    if mdl.sequences and 0 <= seq_idx < len(mdl.sequences):
        seq = mdl.sequences[seq_idx]
        if seq.frames is not None and len(seq.frames) > 0:
            pose = seq.frames[frame_idx % len(seq.frames)]

    locals_m = np.zeros((n_bones, 3, 4), dtype=np.float32)
    for i, b in enumerate(mdl.bones):
        if pose is not None and i < len(pose):
            x, y, z, rx, ry, rz = [float(v) for v in pose[i]]
        else:
            x, y, z, rx, ry, rz = [float(v) for v in b.value]
        if not all(math.isfinite(v) for v in (x, y, z, rx, ry, rz)):
            x = y = z = rx = ry = rz = 0.0
        cr, sr = math.cos(rx * 0.5), math.sin(rx * 0.5)
        cp, sp = math.cos(ry * 0.5), math.sin(ry * 0.5)
        cy, sy = math.cos(rz * 0.5), math.sin(rz * 0.5)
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


def _pick_standing_seq_index(mdl: MdlModel) -> int:
    """Pick the best standing reference pose (idle1 / ref_aim_rifle / first non-death sequence)."""
    if not mdl.sequences:
        return 0
    for pref in ("idle1", "idle", "ref_aim_rifle", "ref_aim_ak47", "ref_aim_mp5", "stand"):
        for s in mdl.sequences:
            if s.label.lower() == pref:
                return s.index
    for s in mdl.sequences:
        sl = s.label.lower()
        if any(k in sl for k in ("idle", "stand", "ref_aim")) and not any(b in sl for b in ("death", "die", "crouch", "swim")):
            return s.index
    return 0


def _compute_true_skinned_bbox(mdl: MdlModel) -> tuple[list[float], list[float]]:
    """Compute true world-space AABB across all bodyparts/submodels (and sample animation frames)."""
    seq_indices = list({0, _pick_standing_seq_index(mdl)})
    g_min = np.array([1e9, 1e9, 1e9], dtype=np.float64)
    g_max = np.array([-1e9, -1e9, -1e9], dtype=np.float64)
    found = False

    for si in seq_indices:
        bm = _eval_bone_mats_frame(mdl, si, 0)
        nb = len(bm)
        for bp in mdl.bodyparts:
            for sm in bp.submodels:
                for ms in sm.meshes:
                    if len(ms.positions) == 0:
                        continue
                    vb = np.clip(ms.vert_bones, 0, max(0, nb - 1))
                    M = bm[vb]
                    wp = np.einsum("nij,nj->ni", M[:, :, :3], ms.positions) + M[:, :, 3]
                    finite = np.all(np.isfinite(wp), axis=1)
                    if not np.any(finite):
                        continue
                    wp = wp[finite]
                    g_min = np.minimum(g_min, wp.min(axis=0))
                    g_max = np.maximum(g_max, wp.max(axis=0))
                    found = True

    if not found:
        return [-16.0, -16.0, 0.0], [16.0, 16.0, 32.0]
    # Add small 1.0-unit padding so GoldSrc frustum culling never clips the model on screen edges
    return [round(float(v) - 1.0, 3) for v in g_min], [round(float(v) + 1.0, 3) for v in g_max]


def _clean_goldsrc_ident(raw: str, fallback: str, max_len: int, keep_tex_prefix: bool = False) -> str:
    """Strip anti-decompile traps (../, quotes, wildcards, control chars, non-ASCII) from MDL names."""
    s = (raw or "").replace("\\", "/")
    if "/" in s:
        s = s.rsplit("/", 1)[-1]
    prefix = ""
    if keep_tex_prefix and s and s[0] in ("{", "!", "+", "~"):
        prefix = s[0]
        s = s[1:]
    cleaned = re.sub(r"[^A-Za-z0-9_.\-]", "_", s).strip("._ ")
    if not cleaned:
        cleaned = fallback
    out = prefix + cleaned
    if keep_tex_prefix and not out.lower().endswith(".bmp"):
        stem = Path(out).stem or fallback
        out = (prefix if not stem.startswith(prefix) else "") + stem + ".bmp"
    return out[: max(1, max_len - 1)]


# ===========================================================================
# FEATURE 1: MDL DOCTOR (Anti-Decompile Unprotect, BBox/CBox & >2048 Repair)
# ===========================================================================

def _sanitize_mdl_binary_in_memory(raw_bytes: bytes, fix_bbox: bool = True, strip_traps: bool = True) -> tuple[bytes, list[str]]:
    """
    Directly sanitize a raw GoldSrc MDL v10 binary buffer in-place so:
      - Broken/protected anti-decompile names (../, ?, *, ", Cyrillic, duplicates) are cleanly fixed
      - Disappearing-model $bbox/$cbox/eyeposition NaN/zero/inverted bounds are recalculated from real geometry
    Returns (patched_bytes, list_of_fixes_applied).
    """
    data = bytearray(raw_bytes)
    n = len(data)
    if n < 244 or data[:4] != b"IDST":
        raise ValueError("Файл не является валидной GoldSrc MDL v10 (сигнатура IDST отсутствует).")

    fixes: list[str] = []

    def _read_cstr(off: int, length: int) -> str:
        chunk = bytes(data[off : off + length])
        z = chunk.find(b"\x00")
        if z >= 0:
            chunk = chunk[:z]
        return chunk.decode("latin-1", errors="replace")

    def _write_cstr(off: int, length: int, text: str) -> None:
        enc = text.encode("ascii", errors="ignore")[: length - 1]
        data[off : off + length] = enc + b"\x00" * (length - len(enc))

    if strip_traps:
        # 1. Header internal name (offset 8..72)
        h_name = _read_cstr(8, 64)
        bad_h = (not h_name) or (".." in h_name) or any(ord(c) < 32 or ord(c) > 126 or c in '*?"<>|' for c in h_name)
        if bad_h:
            clean_h = _clean_goldsrc_ident(h_name, "repaired_model", 60)
            if not clean_h.lower().endswith(".mdl"):
                clean_h += ".mdl"
            _write_cstr(8, 64, clean_h)
            fixes.append(f"Исправлено имя заголовка MDL: '{h_name[:28]}' → '{clean_h}'")

        # 2. Bones (mstudiobone_t = 112 bytes; name[32] at +0)
        numbones, boneindex = struct.unpack_from("<ii", data, 140)
        if 0 < numbones <= 256 and 0 < boneindex and boneindex + numbones * 112 <= n:
            seen_b: set[str] = set()
            fixed_b = 0
            for i in range(numbones):
                boff = boneindex + i * 112
                bname = _read_cstr(boff, 32)
                low = bname.lower()
                is_bad = (
                    not bname.strip()
                    or ".." in bname
                    or any(ord(c) < 32 or ord(c) > 126 or c in '"*?:<>|\\/' for c in bname)
                    or low in seen_b
                )
                if is_bad:
                    base = _clean_goldsrc_ident(bname, f"Bone_{i:02d}", 28)
                    cand = base
                    k = 1
                    while cand.lower() in seen_b:
                        cand = f"{base[:22]}_{k}"
                        k += 1
                    _write_cstr(boff, 32, cand)
                    seen_b.add(cand.lower())
                    fixed_b += 1
                else:
                    seen_b.add(low)
                # Fix invalid parent >= numbones or self-parent cycle
                parent = struct.unpack_from("<i", data, boff + 32)[0]
                if parent >= numbones or parent == i or parent < -1:
                    struct.pack_into("<i", data, boff + 32, -1 if i == 0 else 0)
                    fixed_b += 1
            if fixed_b:
                fixes.append(f"Очищены/дедуплицированы кости (anti-decompile): {fixed_b} шт.")

        # 3. Textures (mstudiotexture_t = 80 bytes; name[64] at +0)
        numtex, texindex = struct.unpack_from("<ii", data, 180)
        if 0 < numtex <= 512 and 0 < texindex and texindex + numtex * 80 <= n:
            seen_t: set[str] = set()
            fixed_t = 0
            for i in range(numtex):
                toff = texindex + i * 80
                tname = _read_cstr(toff, 64)
                low = tname.lower()
                is_bad = (
                    not tname.strip()
                    or ".." in tname
                    or "/" in tname
                    or "\\" in tname
                    or " " in tname
                    or any(ord(c) < 32 or ord(c) > 126 or c in '"*?:<>|' for c in tname)
                    or low in seen_t
                )
                if is_bad:
                    base = _clean_goldsrc_ident(tname, f"tex_{i:02d}", 56, keep_tex_prefix=True)
                    cand = base
                    k = 1
                    while cand.lower() in seen_t:
                        p_stem = Path(base).stem[:44]
                        cand = f"{p_stem}_{k}.bmp"
                        k += 1
                    _write_cstr(toff, 64, cand)
                    seen_t.add(cand.lower())
                    fixed_t += 1
                else:
                    seen_t.add(low)
            if fixed_t:
                fixes.append(f"Очищены имена текстур (пробелы / пути / дубли / anti-decompile): {fixed_t} шт.")

        # 4. Sequences (mstudioseqdesc_t = 176 bytes; label[32] at +0)
        numseq, seqindex = struct.unpack_from("<ii", data, 164)
        if 0 < numseq <= 512 and 0 < seqindex and seqindex + numseq * 176 <= n:
            seen_s: set[str] = set()
            fixed_s = 0
            for i in range(numseq):
                soff = seqindex + i * 176
                sname = _read_cstr(soff, 32)
                low = sname.lower()
                is_bad = (
                    not sname.strip()
                    or ".." in sname
                    or any(ord(c) < 32 or ord(c) > 126 or c in '"*?:<>|\\/' for c in sname)
                    or low in seen_s
                )
                if is_bad:
                    base = _clean_goldsrc_ident(sname, f"seq_{i:02d}", 26)
                    cand = base
                    k = 1
                    while cand.lower() in seen_s:
                        cand = f"{base[:20]}_{k}"
                        k += 1
                    _write_cstr(soff, 32, cand)
                    seen_s.add(cand.lower())
                    fixed_s += 1
                else:
                    seen_s.add(low)
            if fixed_s:
                fixes.append(f"Очищены/дедуплицированы имена анимаций: {fixed_s} шт.")

        # 5. Bodyparts & submodels (mstudiobodyparts_t = 76 bytes; mstudiomodel_t = 112 bytes)
        numbp, bpindex = struct.unpack_from("<ii", data, 204)
        if 0 < numbp <= 64 and 0 < bpindex and bpindex + numbp * 76 <= n:
            fixed_bp = 0
            for i in range(numbp):
                bpoff = bpindex + i * 76
                bpn = _read_cstr(bpoff, 64)
                if not bpn.strip() or any(ord(c) < 32 or ord(c) > 126 or c in '"*?:<>|\\/' for c in bpn):
                    _write_cstr(bpoff, 64, _clean_goldsrc_ident(bpn, f"body_{i}", 56))
                    fixed_bp += 1
                nummodels, _base, modelindex = struct.unpack_from("<iii", data, bpoff + 64)
                if 0 < nummodels <= 128 and 0 < modelindex and modelindex + nummodels * 112 <= n:
                    seen_m: set[str] = set()
                    for j in range(nummodels):
                        moff = modelindex + j * 112
                        mn = _read_cstr(moff, 64)
                        if mn.lower() == "blank":
                            continue
                        if not mn.strip() or ".." in mn or any(ord(c) < 32 or ord(c) > 126 or c in '"*?:<>|\\/' for c in mn) or mn.lower() in seen_m:
                            base = _clean_goldsrc_ident(mn, f"sub_{i}_{j}", 52)
                            cand = base
                            k = 1
                            while cand.lower() in seen_m:
                                cand = f"{base[:44]}_{k}"
                                k += 1
                            _write_cstr(moff, 64, cand)
                            seen_m.add(cand.lower())
                            fixed_bp += 1
                        else:
                            seen_m.add(mn.lower())
            if fixed_bp:
                fixes.append(f"Очищены имена bodygroups/сабмоделей: {fixed_bp} шт.")

    # 6. Sanitize eyeposition / $bbox / $cbox
    eye = list(struct.unpack_from("<3f", data, 76))
    if not all(math.isfinite(v) and abs(v) <= 250.0 for v in eye):
        struct.pack_into("<3f", data, 76, 0.0, 0.0, 0.0)
        fixes.append("Исправлен некорректный $eyeposition (NaN/выброс -> 0 0 0)")

    if fix_bbox:
        # Parse sanitized bytes via temporary parse_mdl to compute true world-space bounds
        import tempfile
        with tempfile.TemporaryDirectory(prefix="sparta_bbox_") as td:
            tp = Path(td) / "tmp_check.mdl"
            tp.write_bytes(bytes(data))
            mdl_obj = parse_mdl(tp, decode_animations=True)
            true_min, true_max = _compute_true_skinned_bbox(mdl_obj)

        cur_min = list(struct.unpack_from("<3f", data, 88))
        cur_max = list(struct.unpack_from("<3f", data, 100))
        cur_bbmin = list(struct.unpack_from("<3f", data, 112))
        cur_bbmax = list(struct.unpack_from("<3f", data, 124))

        def _bbox_broken(lo: list[float], hi: list[float]) -> bool:
            if not all(math.isfinite(v) for v in (*lo, *hi)):
                return True
            if any(hi[k] <= lo[k] + 0.1 for k in range(3)):
                return True
            # Check if header bbox fails to enclose real geometry (disappearing model bug!)
            if any(lo[k] > true_min[k] + 3.0 or hi[k] < true_max[k] - 3.0 for k in range(3)):
                return True
            # Check wildly bloated bbox (> 300 units beyond model)
            if any(abs(lo[k] - true_min[k]) > 180.0 or abs(hi[k] - true_max[k]) > 180.0 for k in range(3)):
                return True
            return False

        if _bbox_broken(cur_min, cur_max) or _bbox_broken(cur_bbmin, cur_bbmax):
            struct.pack_into("<3f", data, 88, *true_min)
            struct.pack_into("<3f", data, 100, *true_max)
            struct.pack_into("<3f", data, 112, *true_min)
            struct.pack_into("<3f", data, 124, *true_max)
            fixes.append(
                f"Пересчитаны точные $bbox/$cbox: min={[round(v, 1) for v in true_min]}, max={[round(v, 1) for v in true_max]} (убирает пропадание модели на краю экрана)"
            )

    return bytes(data), fixes


def diagnose_mdl_doctor(mdl_path: str | Path) -> dict[str, Any]:
    """Run deep diagnostic audit on a GoldSrc MDL for disappearing $bbox, anti-decompile traps, >2048 verts, *T.mdl, etc."""
    p = Path(mdl_path).resolve()
    raw = p.read_bytes()
    if len(raw) < 244 or raw[:4] != b"IDST":
        raise ValueError(f"'{p.name}' не является GoldSrc MDL v10 (IDST).")

    mdl = parse_mdl(p, decode_animations=True)
    true_min, true_max = _compute_true_skinned_bbox(mdl)

    hdr_min = list(struct.unpack_from("<3f", raw, 88))
    hdr_max = list(struct.unpack_from("<3f", raw, 100))
    hdr_bbmin = list(struct.unpack_from("<3f", raw, 112))
    hdr_bbmax = list(struct.unpack_from("<3f", raw, 124))
    eye = list(struct.unpack_from("<3f", raw, 76))
    numtex_hdr = struct.unpack_from("<i", raw, 180)[0]
    numseqgroups = struct.unpack_from("<i", raw, 172)[0]

    issues: list[dict[str, Any]] = []

    # 1. Check $bbox / $cbox clipping (disappearing model bug)
    bbox_bad = (
        not all(math.isfinite(v) for v in (*hdr_min, *hdr_max, *hdr_bbmin, *hdr_bbmax))
        or any(hdr_bbmax[k] <= hdr_bbmin[k] + 0.1 for k in range(3))
        or any(hdr_bbmin[k] > true_min[k] + 3.0 or hdr_bbmax[k] < true_max[k] - 3.0 for k in range(3))
        or any(hdr_max[k] <= hdr_min[k] + 0.1 for k in range(3))
    )
    if bbox_bad:
        issues.append({
            "code": "BAD_BBOX",
            "severity": "error",
            "title": "Сломан $bbox / $cbox — модель может пропадать при повороте камеры в CS 1.6!",
            "detail": f"В заголовке: min={[round(v, 1) for v in hdr_bbmin]}, max={[round(v, 1) for v in hdr_bbmax]} | Реально: min={[round(v, 1) for v in true_min]}, max={[round(v, 1) for v in true_max]}",
            "fixable": True,
        })

    if not all(math.isfinite(v) and abs(v) <= 250.0 for v in eye):
        issues.append({
            "code": "BAD_EYE",
            "severity": "warning",
            "title": "Некорректный $eyeposition (NaN или выброс координат)",
            "detail": f"eyeposition={eye}",
            "fixable": True,
        })

    # 2. Anti-decompile / illegal names check
    trap_hits: list[str] = []
    if any(ord(c) < 32 or ord(c) > 126 or c in '*?"<>|' for c in mdl.name) or ".." in mdl.name:
        trap_hits.append(f"header='{mdl.name[:24]}'")
    seen_b: set[str] = set()
    for b in mdl.bones:
        if not b.name.strip() or ".." in b.name or any(ord(c) < 32 or ord(c) > 126 or c in '"*?:<>|\\/' for c in b.name) or b.name.lower() in seen_b:
            trap_hits.append(f"bone='{b.name}'")
        seen_b.add(b.name.lower())
    seen_t: set[str] = set()
    for t in mdl.textures:
        if ".." in t.name or "/" in t.name or "\\" in t.name or " " in t.name or any(ord(c) < 32 or ord(c) > 126 for c in t.name) or t.name.lower() in seen_t:
            trap_hits.append(f"tex='{t.name}'")
        seen_t.add(t.name.lower())
    seen_s: set[str] = set()
    for s in mdl.sequences:
        if not s.label.strip() or ".." in s.label or any(ord(c) < 32 or ord(c) > 126 for c in s.label) or s.label.lower() in seen_s:
            trap_hits.append(f"seq='{s.label}'")
        seen_s.add(s.label.lower())
    if trap_hits:
        issues.append({
            "code": "ANTI_DECOMPILE",
            "severity": "error",
            "title": f"Обнаружены ловушки anti-decompile / битые имена ({len(trap_hits)} шт.)",
            "detail": ", ".join(trap_hits[:6]),
            "fixable": True,
        })

    # 3. Submodels exceeding 2048 vertex GoldSrc limit
    over_2048 = []
    for bp in mdl.bodyparts:
        for sm in bp.submodels:
            if sm.numverts > 2048:
                over_2048.append(f"{bp.name}/{sm.name} ({sm.numverts} верш.)")
    if over_2048:
        issues.append({
            "code": "OVER_2048_VERTS",
            "severity": "error",
            "title": f"Превышен лимит 2048 вершин на сабмодель ({len(over_2048)} шт.)",
            "detail": ", ".join(over_2048[:4]),
            "fixable": True,
        })

    # 4. External *T.mdl check
    if numtex_hdr == 0:
        issues.append({
            "code": "EXTERNAL_T_MDL",
            "severity": "warning",
            "title": "Внешние текстуры (*T.mdl) — риск чёрных текстур или лишнего файла на FastDL",
            "detail": f"Текстур загружено из *T.mdl: {len(mdl.textures)}",
            "fixable": bool(mdl.textures),
        })

    # 5. External *01.mdl seqgroups
    if numseqgroups > 1:
        issues.append({
            "code": "EXT_SEQGROUPS",
            "severity": "info",
            "title": f"Разделённые анимации (numseqgroups={numseqgroups}, файлы *01.mdl)",
            "detail": "Можно объединить при пересборке в один файл .mdl.",
            "fixable": False,
        })

    # 6. Parser issues
    for pi in mdl.parse_issues[:4]:
        issues.append({
            "code": "PARSE_WARN",
            "severity": "warning",
            "title": "Предупреждение структуры MDL",
            "detail": pi,
            "fixable": True,
        })

    return {
        "mdl_path": str(p),
        "name": p.name,
        "tris": mdl.total_triangles(),
        "bones": len(mdl.bones),
        "textures": len(mdl.textures),
        "sequences": len(mdl.sequences),
        "header_bbox": [hdr_bbmin, hdr_bbmax],
        "computed_bbox": [true_min, true_max],
        "over_2048": over_2048,
        "has_anti_decompile": bool(trap_hits),
        "is_external_t": numtex_hdr == 0,
        "issues": issues,
        "healthy": len([x for x in issues if x["severity"] == "error"]) == 0,
    }


def _split_smd_by_vertex_budget(smd: SmdData, max_verts: int = 1850) -> list[SmdData]:
    """Split an oversized SMD (>2048 verts) into GoldSrc-safe chunks <= max_verts unique vertices each."""
    chunks: list[list[SmdTriangle]] = []
    cur_tris: list[SmdTriangle] = []
    cur_verts: set[tuple[int, float, float, float]] = set()

    for tri in smd.triangles:
        t_keys = [(v.bone, round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3)) for v in tri.verts]
        new_cnt = sum(1 for k in t_keys if k not in cur_verts)
        if cur_tris and (len(cur_verts) + new_cnt > max_verts):
            chunks.append(cur_tris)
            cur_tris = []
            cur_verts = set()
        cur_tris.append(tri)
        cur_verts.update(t_keys)
    if cur_tris:
        chunks.append(cur_tris)
    return [SmdData(smd.nodes, smd.skeleton_lines, ct) for ct in chunks]


def repair_mdl_doctor(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    fix_bbox: bool = True,
    strip_anti_decompile: bool = True,
    split_over_2048: bool = True,
    embed_t_mdl: bool = True,
) -> dict[str, Any]:
    """
    One-click MDL Doctor:
      1) Binary-sanitizes anti-decompile traps & exact $bbox/$cbox
      2) Optionally embeds *T.mdl textures and splits any >2048-vert submodels cleanly via studiomdl
      3) Re-stamps exact computed $bbox/$cbox and validates for CS 1.6!
    """
    src = Path(mdl_path).resolve()
    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    diag_before = diagnose_mdl_doctor(src)
    sanitized_bytes, fixes = _sanitize_mdl_binary_in_memory(
        src.read_bytes(), fix_bbox=fix_bbox, strip_traps=strip_anti_decompile
    )
    san_mdl = work / f"san_{src.name}"
    san_mdl.write_bytes(sanitized_bytes)

    # Copy sibling *T.mdl next to sanitized copy if present so decompile/embed can find it
    for suf in ("T", "t", "_T", "_t"):
        t_cand = src.with_name(src.stem + suf + src.suffix)
        if t_cand.is_file():
            shutil.copy2(t_cand, san_mdl.with_name(san_mdl.stem + suf + san_mdl.suffix))

    need_recompile = (
        (split_over_2048 and bool(diag_before["over_2048"]))
        or (embed_t_mdl and diag_before["is_external_t"] and diag_before["textures"] > 0)
    )

    if need_recompile:
        dec = decompile_mdl(san_mdl, work / "doc_dec")
        qc_p: Path = dec["qc_path"]
        raw_qc = qc_p.read_text(encoding="latin-1", errors="replace")
        t_flags = extract_texrendermode_flags(raw_qc)

        # Strip $externaltextures when embedding *T.mdl
        if embed_t_mdl and diag_before["is_external_t"]:
            raw_qc = re.sub(r"^\s*\$externaltextures\b.*$", "", raw_qc, flags=re.IGNORECASE | re.MULTILINE)
            fixes.append("Вшиты внешние текстуры *T.mdl внутрь основного .mdl")

        # Split any >2048-vert reference SMD cleanly into extra $body chunks
        if split_over_2048 and diag_before["over_2048"]:
            refs = parse_qc_reference_smds(qc_p)
            qc_lines = raw_qc.splitlines()
            extra_bodies: list[str] = []
            split_cnt = 0
            for r in refs:
                sp = r.get("smd_path")
                if not sp or not sp.is_file():
                    continue
                smd = parse_smd(sp)
                uniq_v = {(v.bone, round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3)) for t in smd.triangles for v in t.verts}
                if len(uniq_v) <= 2048:
                    continue
                parts = _split_smd_by_vertex_budget(smd, max_verts=1850)
                write_smd(sp, parts[0])
                for pi, part_smd in enumerate(parts[1:], start=1):
                    p_stem = f"{sp.stem}_p{pi}"
                    write_smd(sp.with_name(f"{p_stem}.smd"), part_smd)
                    extra_bodies.append(f'$body "{p_stem}" "{p_stem}"')
                split_cnt += 1
            if extra_bodies:
                # Insert extra $body statements right before first $sequence
                ins_at = next((idx for idx, ln in enumerate(qc_lines) if ln.strip().lower().startswith("$sequence")), len(qc_lines))
                qc_lines = qc_lines[:ins_at] + extra_bodies + qc_lines[ins_at:]
                raw_qc = "\n".join(qc_lines) + "\n"
                fixes.append(f"Разбито перегруженных (>2048 верш.) сабмоделей: {split_cnt} (+{len(extra_bodies)} чанков)")

        qc_p.write_bytes(
            sanitize_qc_for_goldsrc(raw_qc, modelname=out_t.name)
            .replace("\r\n", "\n")
            .encode("latin-1", errors="replace")
        )
        comp = compile_qc(qc_p, cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=san_mdl)
        if not comp["ok"] or not comp["mdl_path"]:
            raise RuntimeError(f"Ошибка пересборки в Докторе MDL:\n{comp['hint']}")
        final_bytes = Path(comp["mdl_path"]).read_bytes()
        if fix_bbox:
            final_bytes, bbox_fixes = _sanitize_mdl_binary_in_memory(final_bytes, fix_bbox=True, strip_traps=False)
            fixes.extend(bbox_fixes)
        atomic_write_bytes(out_t, final_bytes, create_backup=False)
    else:
        atomic_write_bytes(out_t, sanitized_bytes, create_backup=False)

    if not fixes:
        fixes.append("Модель уже здорова — критических повреждений не обнаружено.")

    diag_after = diagnose_mdl_doctor(out_t)
    val = validate_mdl(parse_mdl(out_t, decode_animations=True))
    return {
        "mdl_path": str(out_t),
        "mdl_size": out_t.stat().st_size,
        "fixes": fixes,
        "before_issues": len(diag_before["issues"]),
        "after_issues": len(diag_after["issues"]),
        "bbox_after": diag_after["computed_bbox"],
        "validation": val,
    }


# ===========================================================================
# FEATURE 2: HITBOX FAIR-PLAY ANALYZER & AUTO-FIT (CS 1.6 Player Models)
# ===========================================================================

HITGROUP_NAMES: dict[int, str] = {
    0: "Общий (Generic)",
    1: "Голова (Head)",
    2: "Грудь (Chest)",
    3: "Живот (Stomach)",
    4: "Левая рука (L Arm)",
    5: "Правая рука (R Arm)",
    6: "Левая нога (L Leg)",
    7: "Правая нога (R Leg)",
    8: "Щит / Доп. (Shield)",
}


def _write_hitboxes_binary(mdl: MdlModel, out_path: Path, hitboxes: list[dict[str, Any]]) -> Path:
    """Lossless <5 ms binary patch of existing MDL hitboxes (preserves 111 animations & textures)."""
    return patch_mdl_binary(
        mdl,
        out_path,
        hitbox_updates={i: hb for i, hb in enumerate(hitboxes)},
        create_backup=False,
    )

def _find_steam_sas_mdl() -> Path | None:
    cs_m = discover_tools().get("cs16_models")
    if cs_m:
        for name in ("sas", "urban", "gign", "leet", "arctic"):
            cand = Path(cs_m) / "player" / name / f"{name}.mdl"
            if cand.is_file():
                return cand
    return None


def _hitbox_world_aabb(hb, bmats: np.ndarray) -> tuple[np.ndarray, np.ndarray, list[list[float]]]:
    """Transform a hitbox's 8 local corners into world space and return (min3, max3, corners8)."""
    bm = bmats[min(max(0, hb.bone), len(bmats) - 1)]
    x0, y0, z0 = hb.bbmin
    x1, y1, z1 = hb.bbmax
    local_c = np.array([
        [x0, y0, z0], [x1, y0, z0], [x0, y1, z0], [x1, y1, z0],
        [x0, y0, z1], [x1, y0, z1], [x0, y1, z1], [x1, y1, z1],
    ], dtype=np.float64)
    world_c = (local_c @ bm[:, :3].T) + bm[:, 3][None, :]
    return world_c.min(axis=0), world_c.max(axis=0), world_c.tolist()


def analyze_player_hitbox_fairplay(
    mdl_or_path: MdlModel | str | Path,
    ref_player_mdl: str | Path | None = None,
) -> dict[str, Any]:
    """
    Compare a custom CS 1.6 player model's visual mesh + hitboxes against official Steam CS 1.6 sas.mdl
    and return exact Fair-Play score, head offset, height delta, feet grounding, and 3D overlay boxes!
    """
    mdl = mdl_or_path if isinstance(mdl_or_path, MdlModel) else parse_mdl(mdl_or_path, decode_animations=True)
    ref_p = Path(ref_player_mdl) if ref_player_mdl else _find_steam_sas_mdl()
    if ref_p is None or not ref_p.is_file():
        raise FileNotFoundError("Эталонная модель Steam CS 1.6 (sas.mdl) не найдена — укажите её вручную.")
    ref = parse_mdl(ref_p, decode_animations=True)

    # Evaluate standing poses on both models
    ref_bm = _eval_bone_mats_frame(ref, _pick_standing_seq_index(ref), 0)
    tgt_bm = _eval_bone_mats_frame(mdl, _pick_standing_seq_index(mdl), 0)

    # Collect world-space reference hitboxes (also returned for live 3D overlay in GoldSrcGLViewport!)
    ref_boxes: list[dict[str, Any]] = []
    ref_by_grp: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {}
    for hb in ref.hitboxes:
        wmin, wmax, corners = _hitbox_world_aabb(hb, ref_bm)
        ref_boxes.append({"group": hb.group, "corners": corners, "min": wmin.tolist(), "max": wmax.tolist()})
        ref_by_grp.setdefault(hb.group, []).append((wmin, wmax))

    # Target model's own hitboxes in world space
    tgt_by_grp: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {}
    for hb in mdl.hitboxes:
        wmin, wmax, _ = _hitbox_world_aabb(hb, tgt_bm)
        tgt_by_grp.setdefault(hb.group, []).append((wmin, wmax))

    # Compute target model's ACTUAL skinned geometry overall bounds & head mesh bounds
    all_wp: list[np.ndarray] = []
    head_wp: list[np.ndarray] = []
    head_bone_ids = {b.index for b in mdl.bones if "head" in b.name.lower()}
    if not head_bone_ids:
        head_bone_ids = {hb.bone for hb in mdl.hitboxes if hb.group == 1}

    nb = len(tgt_bm)
    for bp in mdl.bodyparts:
        # Pick first non-blank submodel
        sm = next((s for s in bp.submodels if s.numtris > 0), None)
        if sm is None:
            continue
        for ms in sm.meshes:
            if len(ms.positions) == 0:
                continue
            vb = np.clip(ms.vert_bones, 0, max(0, nb - 1))
            M = tgt_bm[vb]
            wp = np.einsum("nij,nj->ni", M[:, :, :3], ms.positions) + M[:, :, 3]
            all_wp.append(wp)
            if head_bone_ids:
                h_mask = np.isin(vb, list(head_bone_ids))
                if np.any(h_mask):
                    head_wp.append(wp[h_mask])

    ref_wp: list[np.ndarray] = []
    rnb = len(ref_bm)
    for bp in ref.bodyparts:
        sm = next((s for s in bp.submodels if s.numtris > 0), None)
        if sm is None:
            continue
        for ms in sm.meshes:
            if len(ms.positions) == 0:
                continue
            vb = np.clip(ms.vert_bones, 0, max(0, rnb - 1))
            M = ref_bm[vb]
            ref_wp.append(np.einsum("nij,nj->ni", M[:, :, :3], ms.positions) + M[:, :, 3])

    pts_t = np.concatenate(all_wp) if all_wp else np.zeros((1, 3))
    pts_r = np.concatenate(ref_wp) if ref_wp else np.zeros((1, 3))
    t_zmin, t_zmax = float(pts_t[:, 2].min()), float(pts_t[:, 2].max())
    r_zmin, r_zmax = float(pts_r[:, 2].min()), float(pts_r[:, 2].max())
    t_height = max(1.0, t_zmax - t_zmin)
    r_height = max(1.0, r_zmax - r_zmin)

    def _grp_center(d: dict[int, list[tuple[np.ndarray, np.ndarray]]], g: int) -> np.ndarray | None:
        if g not in d or not d[g]:
            return None
        lo = np.min([x[0] for x in d[g]], axis=0)
        hi = np.max([x[1] for x in d[g]], axis=0)
        return 0.5 * (lo + hi)

    ref_head_c = _grp_center(ref_by_grp, 1)
    tgt_head_hb_c = _grp_center(tgt_by_grp, 1)
    if head_wp:
        h_pts = np.concatenate(head_wp)
        mesh_head_c = 0.5 * (h_pts.min(axis=0) + h_pts.max(axis=0))
    else:
        # Fallback: top 14% of mesh vertices represent the visual head
        top_cut = t_zmax - t_height * 0.14
        top_pts = pts_t[pts_t[:, 2] >= top_cut]
        mesh_head_c = 0.5 * (top_pts.min(axis=0) + top_pts.max(axis=0)) if len(top_pts) else np.array([0.0, 0.0, t_zmax - 4.0])

    head_mesh_vs_ref_dz = float(mesh_head_c[2] - ref_head_c[2]) if ref_head_c is not None else 0.0
    head_mesh_vs_own_dz = float(mesh_head_c[2] - tgt_head_hb_c[2]) if tgt_head_hb_c is not None else head_mesh_vs_ref_dz
    height_delta = t_height - r_height
    feet_delta = t_zmin - r_zmin

    rows: list[dict[str, Any]] = []
    max_grp_err = 0.0
    for grp in sorted(set(ref_by_grp.keys()) | set(tgt_by_grp.keys())):
        rc = _grp_center(ref_by_grp, grp)
        tc = _grp_center(tgt_by_grp, grp)
        if rc is not None and tc is not None:
            dist = float(np.linalg.norm(tc - rc))
            dz = float(tc[2] - rc[2])
        else:
            dist = 25.0
            dz = 0.0
        max_grp_err = max(max_grp_err, dist)
        st = "OK" if dist <= 3.0 else ("СДВИГ" if dist <= 7.0 else "НЕЧЕСТНЫЙ")
        rows.append({
            "group": grp,
            "name": HITGROUP_NAMES.get(grp, f"Group {grp}"),
            "ref_count": len(ref_by_grp.get(grp, [])),
            "tgt_count": len(tgt_by_grp.get(grp, [])),
            "delta_3d": round(dist, 2),
            "delta_z": round(dz, 2),
            "status": st,
        })

    # Compute overall Fair-Play score 0..100
    penalty = (
        abs(head_mesh_vs_ref_dz) * 4.5
        + abs(head_mesh_vs_own_dz) * 3.5
        + abs(height_delta) * 1.4
        + abs(feet_delta) * 1.5
        + max(0.0, max_grp_err - 2.0) * 1.5
    )
    score = int(round(max(0.0, min(100.0, 100.0 - penalty))))
    verdict = (
        "ЧЕСТНЫЙ (идеальное совпадение с CS 1.6)"
        if score >= 82
        else ("ЕСТЬ ОТКЛОНЕНИЯ (возможны промахи в голову)" if score >= 55 else "НЕЧЕСТНЫЙ СКИН (критическое расхождение хитбоксов!)")
    )

    return {
        "model_name": mdl.path.name,
        "ref_name": ref.path.name,
        "fairplay_score": score,
        "verdict": verdict,
        "model_height": round(t_height, 2),
        "ref_height": round(r_height, 2),
        "height_delta": round(height_delta, 2),
        "feet_z_delta": round(feet_delta, 2),
        "head_mesh_vs_ref_dz": round(head_mesh_vs_ref_dz, 2),
        "head_mesh_vs_own_dz": round(head_mesh_vs_own_dz, 2),
        "model_z_range": [round(t_zmin, 2), round(t_zmax, 2)],
        "ref_z_range": [round(r_zmin, 2), round(r_zmax, 2)],
        "hitbox_count": len(mdl.hitboxes),
        "ref_hitbox_count": len(ref.hitboxes),
        "rows": rows,
        "ref_world_boxes": ref_boxes,
    }


def compare_hitboxes_dynamic(
    mdl_or_path: MdlModel | str | Path,
    ref_mdl_path: str | Path,
    *,
    sequence: int | str | None = None,
    num_phase_samples: int = 5,
    max_sequences: int = 8,
) -> dict[str, Any]:
    """Compare world-space hitboxes of any model against an arbitrary `ref_mdl_path` dynamically across
    normalized animation phases (0.0..1.0), handling different frame counts and FPS cleanly!

    Returns per-hitgroup Max & RMS deviation (units), worst phase/frame pair, and overall score.
    """
    mdl = mdl_or_path if isinstance(mdl_or_path, MdlModel) else parse_mdl(mdl_or_path, decode_animations=True)
    ref_p = Path(ref_mdl_path).resolve()
    if not ref_p.is_file():
        raise FileNotFoundError(f"Эталонная модель не найдена: {ref_p}")
    ref = parse_mdl(ref_p, decode_animations=True)

    # Build sequence pairs (tgt_seq_idx, ref_seq_idx, label)
    ref_by_label = {s.label.strip().lower(): s.index for s in ref.sequences}
    pairs: list[tuple[int, int, str]] = []
    if sequence is not None:
        if isinstance(sequence, int):
            ts = max(0, min(len(mdl.sequences) - 1, sequence))
            rs = max(0, min(len(ref.sequences) - 1, sequence))
            pairs.append((ts, rs, mdl.sequences[ts].label if mdl.sequences else "seq0"))
        else:
            want = str(sequence).strip().lower()
            ts = next((s.index for s in mdl.sequences if s.label.strip().lower() == want), _pick_standing_seq_index(mdl))
            rs = ref_by_label.get(want, _pick_standing_seq_index(ref))
            pairs.append((ts, rs, mdl.sequences[ts].label if mdl.sequences else want))
    else:
        for s in mdl.sequences:
            k = s.label.strip().lower()
            if k in ref_by_label:
                pairs.append((s.index, ref_by_label[k], s.label))
                if len(pairs) >= max(1, int(max_sequences)):
                    break
        if not pairs:
            ts = _pick_standing_seq_index(mdl)
            rs = _pick_standing_seq_index(ref)
            pairs.append((ts, rs, mdl.sequences[ts].label if mdl.sequences else "standing"))

    n_ph = max(2, min(21, int(num_phase_samples)))
    phases = [i / float(n_ph - 1) for i in range(n_ph)]

    def _grp_center(boxes: list[tuple[np.ndarray, np.ndarray]]) -> np.ndarray:
        lo = np.min([x[0] for x in boxes], axis=0)
        hi = np.max([x[1] for x in boxes], axis=0)
        return 0.5 * (lo + hi)

    grp_errors: dict[int, list[float]] = {}
    grp_worst: dict[int, dict[str, Any]] = {}

    for ts, rs, seq_label in pairs:
        nf_t = max(1, mdl.sequences[ts].numframes) if mdl.sequences else 1
        nf_r = max(1, ref.sequences[rs].numframes) if ref.sequences else 1
        for ph in phases:
            ft = int(round(ph * max(0, nf_t - 1)))
            fr = int(round(ph * max(0, nf_r - 1)))
            bm_t = _eval_bone_mats_frame(mdl, ts, ft)
            bm_r = _eval_bone_mats_frame(ref, rs, fr)

            t_by_g: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {}
            for hb in mdl.hitboxes:
                wmin, wmax, _ = _hitbox_world_aabb(hb, bm_t)
                t_by_g.setdefault(hb.group, []).append((wmin, wmax))
            r_by_g: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {}
            for hb in ref.hitboxes:
                wmin, wmax, _ = _hitbox_world_aabb(hb, bm_r)
                r_by_g.setdefault(hb.group, []).append((wmin, wmax))

            for grp in sorted(set(t_by_g.keys()) & set(r_by_g.keys())):
                dist = float(np.linalg.norm(_grp_center(t_by_g[grp]) - _grp_center(r_by_g[grp])))
                grp_errors.setdefault(grp, []).append(dist)
                prev = grp_worst.get(grp)
                if prev is None or dist > prev["max_deviation_units"]:
                    grp_worst[grp] = {
                        "max_deviation_units": round(dist, 3),
                        "sequence": seq_label,
                        "phase": round(ph, 3),
                        "target_frame": ft,
                        "target_total_frames": nf_t,
                        "ref_frame": fr,
                        "ref_total_frames": nf_r,
                    }

    per_group: list[dict[str, Any]] = []
    all_errs: list[float] = []
    for grp in sorted(grp_errors.keys()):
        arr = np.asarray(grp_errors[grp], dtype=np.float64)
        all_errs.extend(grp_errors[grp])
        rms = float(np.sqrt(np.mean(arr * arr)))
        mx = float(np.max(arr))
        per_group.append({
            "group": grp,
            "name": HITGROUP_NAMES.get(grp, f"Group {grp}"),
            "samples": int(len(arr)),
            "max_deviation_units": round(mx, 3),
            "rms_deviation_units": round(rms, 3),
            "worst_sample": grp_worst[grp],
        })

    overall_max = round(max(all_errs), 3) if all_errs else 0.0
    overall_rms = round(float(np.sqrt(np.mean(np.square(all_errs)))), 3) if all_errs else 0.0
    return {
        "model_name": mdl.path.name,
        "ref_name": ref.path.name,
        "sequences_checked": [p[2] for p in pairs],
        "phase_samples_per_sequence": n_ph,
        "overall_max_deviation_units": overall_max,
        "overall_rms_deviation_units": overall_rms,
        "per_hitgroup": per_group,
    }


def autofit_hitboxes_to_geometry(
    mdl_path: str | Path,
    out_mdl_path: str | Path,
    min_half_size: float = 1.5,
    padding: float = 0.4,
) -> dict[str, Any]:
    """
    Mode B: Compute tight bone-local bbmin/bbmax directly from vertices bound to each bone,
    then write them via instant binary patch (<5 ms, 100% animation-safe!).
    """
    src = Path(mdl_path).resolve()
    out_t = Path(out_mdl_path).resolve()
    mdl = parse_mdl(src, decode_animations=True)
    if not mdl.hitboxes:
        raise ValueError("В модели нет хитбоксов для подгонки.")

    bone_pts: dict[int, list[np.ndarray]] = {}
    for bp in mdl.bodyparts:
        for sm in bp.submodels:
            for ms in sm.meshes:
                if len(ms.positions) == 0:
                    continue
                for b_id in np.unique(ms.vert_bones):
                    bi = int(b_id)
                    mask = (ms.vert_bones == bi)
                    bone_pts.setdefault(bi, []).append(ms.positions[mask])

    new_hbs: list[dict[str, Any]] = []
    updated = 0
    for hb in mdl.hitboxes:
        pts_list = bone_pts.get(hb.bone)
        if pts_list:
            pts = np.concatenate(pts_list, axis=0)
            lo = pts.min(axis=0) - padding
            hi = pts.max(axis=0) + padding
            # Ensure minimum thickness so bullets can always register cleanly
            for k in range(3):
                if hi[k] - lo[k] < min_half_size * 2.0:
                    mid = 0.5 * (lo[k] + hi[k])
                    lo[k] = mid - min_half_size
                    hi[k] = mid + min_half_size
            bbmin = [round(float(v), 3) for v in lo]
            bbmax = [round(float(v), 3) for v in hi]
            updated += 1
        else:
            bbmin, bbmax = list(hb.bbmin), list(hb.bbmax)
        new_hbs.append({"bone": hb.bone, "group": hb.group, "bbmin": bbmin, "bbmax": bbmax})

    saved = _write_hitboxes_binary(mdl, out_t, new_hbs)
    return {
        "mdl_path": str(saved),
        "updated_hitboxes": updated,
        "total_hitboxes": len(new_hbs),
    }


def align_player_skin_to_fair_hitboxes(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    ref_player_mdl: str | Path | None = None,
) -> dict[str, Any]:
    """
    Mode A (Fair-Play): Scale & ground the player model's visual mesh cleanly to match standard
    Steam CS 1.6 sas.mdl height & head Z-level, AND apply fair Steam CS 1.6 hitbox dimensions
    (preserving all 111 player animations via Stage 2/3 transplant!).
    """
    src = Path(mdl_path).resolve()
    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    ref_p = Path(ref_player_mdl) if ref_player_mdl else _find_steam_sas_mdl()
    if ref_p is None or not ref_p.is_file():
        raise FileNotFoundError("Эталонная модель Steam CS 1.6 (sas.mdl) не найдена.")

    before = analyze_player_hitbox_fairplay(src, ref_p)
    mdl = parse_mdl(src, decode_animations=True)
    ref = parse_mdl(ref_p, decode_animations=True)

    # Calculate uniform vertical scale & standing-pose floor correction relative to Steam CS 1.6 sas.mdl
    r_zmin, r_zmax = before["ref_z_range"]
    t_zmin, t_zmax = before["model_z_range"]
    t_h = max(10.0, t_zmax - t_zmin)
    r_h = max(10.0, r_zmax - r_zmin)
    scale_z = float(np.clip(r_h / t_h, 0.72, 1.38))
    feet_dz = float(r_zmin - t_zmin)

    need_mesh_align = abs(scale_z - 1.0) > 0.015 or abs(feet_dz) > 0.8
    working_mdl = src

    if need_mesh_align:
        dec = decompile_mdl(src, work / "fp_dec")
        qc_p: Path = dec["qc_path"]
        raw_qc = qc_p.read_text(encoding="latin-1", errors="replace")
        t_flags = extract_texrendermode_flags(raw_qc)
        ref_entries = parse_qc_reference_smds(qc_p)

        # Compute reference-SMD bind-pose pivot (cx, cy, bind_zmin) across all submodels so scaling
        # anchors cleanly at the feet in bind pose without double-shifting by idle1 root translation!
        parsed_refs: list[tuple[Path, SmdData]] = []
        all_bind_pts: list[list[float]] = []
        for r in ref_entries:
            sp = r.get("smd_path")
            if not sp or not sp.is_file():
                continue
            smd = parse_smd(sp)
            parsed_refs.append((sp, smd))
            for tri in smd.triangles:
                for v in tri.verts:
                    all_bind_pts.append(v.pos)

        if all_bind_pts:
            bp_arr = np.asarray(all_bind_pts, dtype=np.float64)
            cx_bind = float(0.5 * (bp_arr[:, 0].min() + bp_arr[:, 0].max()))
            cy_bind = float(0.5 * (bp_arr[:, 1].min() + bp_arr[:, 1].max()))
            zmin_bind = float(bp_arr[:, 2].min())
        else:
            cx_bind = cy_bind = zmin_bind = 0.0

        for sp, smd in parsed_refs:
            new_tris: list[SmdTriangle] = []
            for tri in smd.triangles:
                nverts = [
                    SmdVertex(
                        v.bone,
                        [
                            cx_bind + (v.pos[0] - cx_bind) * scale_z,
                            cy_bind + (v.pos[1] - cy_bind) * scale_z,
                            zmin_bind + (v.pos[2] - zmin_bind) * scale_z + feet_dz,
                        ],
                        list(v.norm),
                        list(v.uv),
                    )
                    for v in tri.verts
                ]
                new_tris.append(SmdTriangle(tri.material, nverts))
            write_smd(sp, SmdData(smd.nodes, smd.skeleton_lines, new_tris))

        qc_p.write_bytes(
            sanitize_qc_for_goldsrc(raw_qc, modelname=out_t.name)
            .replace("\r\n", "\n")
            .encode("latin-1", errors="replace")
        )
        comp = compile_qc(qc_p, cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=src)
        if not comp["ok"] or not comp["mdl_path"]:
            raise RuntimeError(f"Ошибка пересборки при выравнивании Fair-Play:\n{comp['hint']}")
        working_mdl = work / "aligned_mesh.mdl"
        shutil.copy2(comp["mdl_path"], working_mdl)

    # Match target model's hitboxes to Steam CS 1.6 fair dimensions by bone name (or hitgroup)
    mdl_now = parse_mdl(working_mdl, decode_animations=True)
    ref_hb_by_bone_name = {
        ref.bones[hb.bone].name.lower(): hb
        for hb in ref.hitboxes
        if 0 <= hb.bone < len(ref.bones)
    }
    ref_hb_by_grp: dict[int, list[Any]] = {}
    for hb in ref.hitboxes:
        ref_hb_by_grp.setdefault(hb.group, []).append(hb)
    grp_cursor: dict[int, int] = {}

    patched_hbs: list[dict[str, Any]] = []
    matched_cnt = 0
    for hb in mdl_now.hitboxes:
        bname = mdl_now.bones[hb.bone].name.lower() if 0 <= hb.bone < len(mdl_now.bones) else ""
        ref_match = ref_hb_by_bone_name.get(bname)
        if ref_match is None and hb.group in ref_hb_by_grp:
            idx_g = grp_cursor.get(hb.group, 0)
            ref_list = ref_hb_by_grp[hb.group]
            ref_match = ref_list[min(idx_g, len(ref_list) - 1)]
            grp_cursor[hb.group] = idx_g + 1
        if ref_match is not None:
            patched_hbs.append({
                "bone": hb.bone,
                "group": ref_match.group,
                "bbmin": list(ref_match.bbmin),
                "bbmax": list(ref_match.bbmax),
            })
            matched_cnt += 1
        else:
            patched_hbs.append({"bone": hb.bone, "group": hb.group, "bbmin": list(hb.bbmin), "bbmax": list(hb.bbmax)})

    if patched_hbs:
        _write_hitboxes_binary(mdl_now, out_t, patched_hbs)
    else:
        shutil.copy2(working_mdl, out_t)

    # Refresh exact $bbox/$cbox on output
    fixed_b, _ = _sanitize_mdl_binary_in_memory(out_t.read_bytes(), fix_bbox=True, strip_traps=False)
    atomic_write_bytes(out_t, fixed_b, create_backup=False)

    after = analyze_player_hitbox_fairplay(out_t, ref_p)
    return {
        "mdl_path": str(out_t),
        "scale_applied": round(scale_z, 4),
        "z_shift_applied": round(feet_dz, 2),
        "hitboxes_matched": matched_cnt,
        "score_before": before["fairplay_score"],
        "score_after": after["fairplay_score"],
        "head_dz_before": before["head_mesh_vs_ref_dz"],
        "head_dz_after": after["head_mesh_vs_ref_dz"],
        "report_after": after,
    }


# ===========================================================================
# FEATURE 3: MODERN 3D / CS:GO / SKETCHFAB -> CS 1.6 PORT WIZARD (PBR BAKER)
# ===========================================================================

PORT_ROLES: list[tuple[str, str]] = [
    ("v_weapon", "v_ Оружие (1-е лицо, ствол +X, длина ~26 u)"),
    ("p_weapon", "p_ Оружие в руках (кость Bip01 R Hand)"),
    ("w_prop", "w_ На земле / Проп (на полу Z=0)"),
    ("hat_accessory", "Шапка / Маска / Аксессуар (кость Bip01 Head)"),
    ("player_skin", "Скин игрока (рост 72 u, скелет SAS + 21 хитбокс)"),
]


def bake_pbr_to_goldsrc_diffuse(
    base_img: Image.Image,
    normal_img: Image.Image | None = None,
    ao_img: Image.Image | None = None,
    roughness_img: Image.Image | None = None,
    metallic_img: Image.Image | None = None,
    emissive_img: Image.Image | None = None,
    normal_strength: float = 0.70,
    ao_strength: float = 0.75,
    spec_strength: float = 0.35,
    target_size: int = 256,
) -> Image.Image:
    """
    Bake modern PBR maps (BaseColor + Normal + AO + Roughness + Metallic + Emissive)
    into a single rich, dimensional Diffuse texture ready for GoldSrc 8-bit 256-color BMP!
    """
    sz = max(64, min(512, (int(target_size) // 8) * 8))
    base_rgba = base_img.convert("RGBA")
    # Preserve aspect ratio while clamping longest side to sz and aligning multiples of 8
    bw, bh = base_rgba.size
    if bw >= bh:
        tw = sz
        th = max(8, (int(round(bh * (sz / float(max(1, bw))))) // 8) * 8)
    else:
        th = sz
        tw = max(8, (int(round(bw * (sz / float(max(1, bh))))) // 8) * 8)

    base_r = base_rgba.resize((tw, th), Image.Resampling.LANCZOS)
    arr = np.asarray(base_r, dtype=np.float32)
    rgb = arr[..., :3] / 255.0
    alpha = arr[..., 3:4]

    # 1. Ambient Occlusion (deepens crevices so GoldSrc doesn't look flat)
    if ao_img is not None and ao_strength > 0.01:
        ao_arr = np.asarray(ao_img.convert("L").resize((tw, th), Image.Resampling.LANCZOS), dtype=np.float32) / 255.0
        ao_factor = 1.0 - float(np.clip(ao_strength, 0.0, 1.0)) * (1.0 - ao_arr)
        rgb = rgb * ao_factor[..., None]

    # 2. Roughness & Metallic maps
    gloss = np.full((th, tw), 0.35, dtype=np.float32)
    if roughness_img is not None:
        r_arr = np.asarray(roughness_img.convert("RGBA").resize((tw, th), Image.Resampling.LANCZOS), dtype=np.float32) / 255.0
        # glTF packs Roughness in Green channel and Metallic in Blue channel; grayscale images have R=G=B
        rough = r_arr[..., 1]
        gloss = np.clip(1.0 - rough, 0.05, 0.98)
        if metallic_img is None and np.std(r_arr[..., 2] - r_arr[..., 1]) > 0.02:
            metal = r_arr[..., 2]
        else:
            metal = np.zeros((th, tw), dtype=np.float32)
    else:
        metal = np.zeros((th, tw), dtype=np.float32)

    if metallic_img is not None:
        metal = np.asarray(metallic_img.convert("L").resize((tw, th), Image.Resampling.LANCZOS), dtype=np.float32) / 255.0

    # 3. Normal Map -> Directional Studio Lighting + Blinn-Phong Specular baked into diffuse!
    if normal_img is not None and normal_strength > 0.01:
        n_arr = np.asarray(normal_img.convert("RGB").resize((tw, th), Image.Resampling.LANCZOS), dtype=np.float32) / 255.0
        nx = (n_arr[..., 0] * 2.0 - 1.0) * float(normal_strength)
        ny = (n_arr[..., 1] * 2.0 - 1.0) * float(normal_strength)
        nz = np.clip(n_arr[..., 2] * 2.0 - 1.0, 0.05, 1.0)
        nlen = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
        nx, ny, nz = nx / nlen, ny / nlen, nz / nlen

        # Key light from upper-right-front + soft cool fill from lower-left
        l_key = np.array([0.38, 0.52, 0.76], dtype=np.float32)
        l_key /= np.linalg.norm(l_key)
        ndotl = np.clip(nx * l_key[0] + ny * l_key[1] + nz * l_key[2], 0.0, 1.0)
        shade = 0.62 + 0.56 * ndotl

        # Half-vector specular highlight (V = (0,0,1))
        h_vec = l_key + np.array([0.0, 0.0, 1.0], dtype=np.float32)
        h_vec /= np.linalg.norm(h_vec)
        ndoth = np.clip(nx * h_vec[0] + ny * h_vec[1] + nz * h_vec[2], 0.0, 1.0)
        spec_pow = 8.0 + gloss * 40.0
        spec = np.power(ndoth, spec_pow) * float(spec_strength) * (0.35 + 0.85 * gloss) * (0.55 + 0.9 * metal)

        # Metallic surfaces tint specular by base color and slightly deepen base tone
        spec_tint = rgb * metal[..., None] + (1.0 - metal[..., None]) * 1.0
        rgb = rgb * (1.0 - 0.18 * metal[..., None]) * shade[..., None] + spec[..., None] * spec_tint
    elif float(np.mean(metal)) > 0.05:
        # Even without normal map, add subtle metallic contrast
        rgb = np.clip((rgb - 0.5) * (1.0 + 0.25 * metal[..., None]) + 0.5, 0.0, 1.0)

    # 4. Emissive map (additive glow accents)
    if emissive_img is not None:
        em_arr = np.asarray(emissive_img.convert("RGB").resize((tw, th), Image.Resampling.LANCZOS), dtype=np.float32) / 255.0
        rgb = np.clip(rgb + em_arr * 0.95, 0.0, 1.0)

    out_rgba = np.concatenate([np.clip(rgb * 255.0, 0, 255), alpha], axis=2).astype(np.uint8)
    return Image.fromarray(out_rgba, mode="RGBA")


def inspect_modern_3d_file(mesh_path: str | Path) -> dict[str, Any]:
    """Inspect an OBJ/FBX/GLB/GLTF/DAE/STL/PLY file for triangle count, materials, and embedded PBR textures."""
    import trimesh

    p = Path(mesh_path).resolve()
    loaded = trimesh.load(str(p), force="scene")
    geoms = list(loaded.geometry.values()) if hasattr(loaded, "geometry") else [loaded]
    tot_tris = 0
    mats: list[dict[str, Any]] = []
    for idx, g in enumerate(geoms):
        if not hasattr(g, "faces") or len(g.faces) == 0:
            continue
        tot_tris += len(g.faces)
        vis = getattr(g, "visual", None)
        mat = getattr(vis, "material", None) if vis is not None else None
        has_base = bool(getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None))
        has_norm = bool(getattr(mat, "normalTexture", None))
        has_ao = bool(getattr(mat, "occlusionTexture", None))
        has_mr = bool(getattr(mat, "metallicRoughnessTexture", None))
        has_em = bool(getattr(mat, "emissiveTexture", None))
        mats.append({
            "index": idx,
            "name": getattr(mat, "name", None) or f"mat_{idx}",
            "tris": len(g.faces),
            "base": has_base,
            "normal": has_norm,
            "ao": has_ao,
            "mr": has_mr,
            "emissive": has_em,
        })
    bounds = loaded.bounds if hasattr(loaded, "bounds") and loaded.bounds is not None else np.array([[0, 0, 0], [1, 1, 1]])
    extents = [round(float(v), 3) for v in (bounds[1] - bounds[0])]
    return {
        "path": str(p),
        "name": p.name,
        "triangles": tot_tris,
        "materials": mats,
        "extents": extents,
    }


def _extract_pbr_from_trimesh_mat(mat) -> dict[str, Image.Image | None]:
    out: dict[str, Image.Image | None] = {
        "base": None, "normal": None, "ao": None, "roughness": None, "metallic": None, "emissive": None
    }
    if mat is None:
        return out
    base = getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None)
    if isinstance(base, Image.Image):
        out["base"] = base
    elif getattr(mat, "baseColorFactor", None) is not None:
        col = [int(round(float(c) * 255)) if float(c) <= 1.0 else int(c) for c in mat.baseColorFactor[:3]]
        out["base"] = Image.new("RGBA", (64, 64), (col[0], col[1], col[2], 255))
    elif getattr(mat, "diffuse", None) is not None:
        col = [int(c) for c in mat.diffuse[:3]]
        out["base"] = Image.new("RGBA", (64, 64), (col[0], col[1], col[2], 255))

    for attr, key in (
        ("normalTexture", "normal"),
        ("occlusionTexture", "ao"),
        ("metallicRoughnessTexture", "roughness"),
        ("emissiveTexture", "emissive"),
    ):
        tex = getattr(mat, attr, None)
        if isinstance(tex, Image.Image):
            out[key] = tex
    return out


def port_modern_3d_to_cs16_mdl(
    mesh_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    target_role: str = "v_weapon",
    y_up_to_z_up: bool = True,
    yaw_deg: float = 0.0,
    target_size_units: float | None = None,
    max_tris: int = 3500,
    tex_size: int = 256,
    pbr_overrides: dict[str, str | Path | None] | None = None,
    normal_strength: float = 0.70,
    ao_strength: float = 0.75,
    spec_strength: float = 0.35,
) -> dict[str, Any]:
    """
    One-pass CS:GO / CS2 / Sketchfab (GLB/GLTF/FBX/OBJ/DAE/STL/PLY) -> GoldSrc CS 1.6 MDL Porter:
      - Auto-orients Y-up -> GoldSrc Z-up (barrel +X for weapons, standing +Z for players)
      - Auto-scales to authentic CS 1.6 proportions (v_=26u, p_=22u, w_=22u, hat=12u, player=72u)
      - Bakes PBR maps (embedded GLB or manual Normal/AO/Roughness/Metallic/Emissive) -> crisp 8-bit GoldSrc BMP
      - Auto-decimates via QEM if over poly budget & auto-splits >1850-vert submodels
      - Auto-rigs player_skin to Steam sas.mdl skeleton (111 animations + 21 hitboxes!) or binds p_/hat to CS 1.6 bone!
    """
    import trimesh

    src = Path(mesh_path).resolve()
    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    scene = trimesh.load(str(src), force="scene")
    if not isinstance(scene, trimesh.Scene):
        sc = trimesh.Scene()
        sc.add_geometry(scene)
        scene = sc

    # Flatten scene graph transforms cleanly into world-space meshes
    raw_meshes: list[tuple[str, Any, Any]] = []
    for node_name in scene.graph.nodes_geometry:
        mat4, geom_name = scene.graph[node_name]
        g = scene.geometry.get(geom_name)
        if g is None or not hasattr(g, "faces") or len(g.faces) == 0:
            continue
        gc = g.copy()
        gc.apply_transform(mat4)
        raw_meshes.append((geom_name, gc, getattr(getattr(gc, "visual", None), "material", None)))

    if not raw_meshes:
        raise RuntimeError(f"В файле '{src.name}' не найдено 3D-геометрии.")

    # Compute combined bounds after Y-up -> Z-up + optional yaw rotation
    R_yup = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]], dtype=np.float64) if y_up_to_z_up else np.eye(3)
    yr = math.radians(float(yaw_deg))
    R_yaw = np.array([[math.cos(yr), -math.sin(yr), 0.0], [math.sin(yr), math.cos(yr), 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    # Remember studiomdl rotates SMD by +90 deg Z into MDL space -> pre-rotate by -90 deg Z so +X_mdl aligns cleanly!
    R_pre = np.array([[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    R_orient = R_yaw @ R_yup

    all_v = np.vstack([(g.vertices @ R_orient.T) for _, g, _ in raw_meshes])
    bmin = all_v.min(axis=0)
    bmax = all_v.max(axis=0)
    ext = bmax - bmin
    max_ext = max(1e-4, float(ext.max()))
    height_z = max(1e-4, float(ext[2]))

    # Choose target dimensions by CS 1.6 role
    role_defaults = {
        "v_weapon": 26.0,
        "p_weapon": 22.0,
        "w_prop": 22.0,
        "hat_accessory": 12.0,
        "player_skin": 72.0,
    }
    desired_sz = float(target_size_units) if (target_size_units and target_size_units > 0.5) else role_defaults.get(target_role, 24.0)
    scale = (desired_sz / height_z) if target_role == "player_skin" else (desired_sz / max_ext)

    # Compute placement offset in MDL space
    center_xy = 0.5 * (bmin[:2] + bmax[:2]) * scale
    if target_role == "player_skin":
        # Steam CS 1.6 player feet rest at Z = -36.0
        shift_mdl = np.array([-center_xy[0], -center_xy[1], -36.0 - bmin[2] * scale], dtype=np.float64)
    elif target_role == "v_weapon":
        # Position weapon naturally in 1st-person view (+X forward, slight right/down offset)
        shift_mdl = np.array([12.0 - center_xy[0], -5.5 - center_xy[1], -5.0 - 0.5 * (bmin[2] + bmax[2]) * scale], dtype=np.float64)
    elif target_role == "hat_accessory":
        shift_mdl = np.array([-center_xy[0], -center_xy[1], -bmin[2] * scale], dtype=np.float64)
    else:
        shift_mdl = np.array([-center_xy[0], -center_xy[1], -bmin[2] * scale], dtype=np.float64)

    # Load optional manual PBR overrides
    ov = pbr_overrides or {}
    def _load_ov(key: str) -> Image.Image | None:
        val = ov.get(key)
        if val and Path(val).is_file():
            return Image.open(val)
        return None

    ov_base = _load_ov("base")
    ov_norm = _load_ov("normal")
    ov_ao = _load_ov("ao")
    ov_rough = _load_ov("roughness")
    ov_metal = _load_ov("metallic")
    ov_em = _load_ov("emissive")

    bdir = work / "port_build"
    tex_dir = bdir / "textures"
    tex_dir.mkdir(parents=True, exist_ok=True)

    # Optional SAS skeleton rig transfer for player_skin!
    # Align ported character DIRECTLY into sas_smd0's exact bind-pose SMD coordinate space
    # and transfer vertex bone weights from sas_smd0's vertex cloud so idle1/all 111 anims
    # land exact on the CS 1.6 floor (Z ≈ -36.5..+25.5) with ZERO double-offset or joint spikes!
    sas_ref_path = _find_steam_sas_mdl() if target_role == "player_skin" else None
    sas_tree = None
    sas_vert_bones: np.ndarray | None = None
    sas_bind_center_xy = np.array([0.0, 0.0], dtype=np.float64)
    sas_bind_zmin = 0.0
    sas_bind_height = 68.0
    sas_nodes: list[SmdNode] = []
    sas_skel_lines: list[str] = []
    if sas_ref_path is not None and sas_ref_path.is_file():
        sas_dec = decompile_mdl(sas_ref_path, work / "sas_ref_dec")
        sas_refs = parse_qc_reference_smds(sas_dec["qc_path"])
        sas_pts_list: list[list[float]] = []
        sas_b_list: list[int] = []
        for sr in sas_refs:
            sp_s = sr.get("smd_path")
            if not sp_s or not sp_s.is_file():
                continue
            s_smd = parse_smd(sp_s)
            if not sas_nodes and s_smd.nodes:
                sas_nodes = s_smd.nodes
                sas_skel_lines = s_smd.skeleton_lines
            for tri in s_smd.triangles:
                for sv in tri.verts:
                    sas_pts_list.append(sv.pos)
                    sas_b_list.append(int(sv.bone))
        if sas_pts_list and sas_nodes:
            sas_pts = np.asarray(sas_pts_list, dtype=np.float64)
            sas_vert_bones = np.asarray(sas_b_list, dtype=np.int32)
            sas_tree = cKDTree(sas_pts)
            sas_bind_center_xy = 0.5 * (sas_pts[:, :2].min(axis=0) + sas_pts[:, :2].max(axis=0))
            sas_bind_zmin = float(sas_pts[:, 2].min())
            sas_bind_height = max(20.0, float(sas_pts[:, 2].max() - sas_bind_zmin))

    if target_role == "player_skin" and sas_tree is not None:
        # Use exact Steam sas.mdl bind-pose height unless user explicitly asked for a custom size
        if not (target_size_units and target_size_units > 0.5):
            scale = sas_bind_height / height_z
        # Place directly in SMD bind-pose space (pre-rotated -90 deg Z to match sas_smd0)
        all_v_smd = (all_v @ R_pre.T) * scale
        smd_center_xy = 0.5 * (all_v_smd[:, :2].min(axis=0) + all_v_smd[:, :2].max(axis=0))
        smd_zmin = float(all_v_smd[:, 2].min())
        shift_smd_player = np.array([
            sas_bind_center_xy[0] - smd_center_xy[0],
            sas_bind_center_xy[1] - smd_center_xy[1],
            sas_bind_zmin - smd_zmin,
        ], dtype=np.float64)
    else:
        shift_smd_player = None

    if sas_nodes:
        nodes = sas_nodes
        skel_lines = sas_skel_lines
    else:
        root_bone = {
            "p_weapon": "Bip01 R Hand",
            "hat_accessory": "Bip01 Head",
        }.get(target_role, "root")
        nodes = [SmdNode(0, root_bone, -1)]
        skel_lines = ["time 0", "0 0.000000 0.000000 0.000000 0.000000 0.000000 0.000000"]

    all_tris: list[SmdTriangle] = []
    pbr_baked_cnt = 0
    before_tris = 0

    for mi, (_gname, g, mat) in enumerate(raw_meshes):
        bmp_name = f"port_mat_{mi:02d}.bmp"
        pbr = _extract_pbr_from_trimesh_mat(mat)
        base_i = ov_base or pbr["base"] or Image.new("RGBA", (64, 64), (168, 174, 184, 255))
        norm_i = ov_norm or pbr["normal"]
        ao_i = ov_ao or pbr["ao"]
        rough_i = ov_rough or pbr["roughness"]
        metal_i = ov_metal or pbr["metallic"]
        em_i = ov_em or pbr["emissive"]

        baked_pil = bake_pbr_to_goldsrc_diffuse(
            base_i,
            normal_img=norm_i,
            ao_img=ao_i,
            roughness_img=rough_i,
            metallic_img=metal_i,
            emissive_img=em_i,
            normal_strength=normal_strength,
            ao_strength=ao_strength,
            spec_strength=spec_strength,
            target_size=tex_size,
        )
        if any(x is not None for x in (norm_i, ao_i, rough_i, metal_i, em_i)):
            pbr_baked_cnt += 1
        quantize_pil_to_goldsrc_bmp(baked_pil, tex_dir / bmp_name, max_dim=tex_size)

        norms_mdl = np.asarray(g.vertex_normals, dtype=np.float64) @ R_orient.T
        nlen = np.linalg.norm(norms_mdl, axis=1, keepdims=True)
        norms_mdl = np.where(nlen > 1e-8, norms_mdl / np.maximum(nlen, 1e-8), np.array([[0.0, 0.0, 1.0]]))
        norms_smd = norms_mdl @ R_pre.T

        if shift_smd_player is not None:
            verts_smd = ((np.asarray(g.vertices, dtype=np.float64) @ R_orient.T) @ R_pre.T) * scale + shift_smd_player[None, :]
            verts_for_uv = verts_smd
        else:
            verts_mdl = (np.asarray(g.vertices, dtype=np.float64) @ R_orient.T) * scale + shift_mdl[None, :]
            verts_smd = verts_mdl @ R_pre.T
            verts_for_uv = verts_mdl

        uvs = getattr(getattr(g, "visual", None), "uv", None)
        if uvs is None or len(uvs) != len(g.vertices):
            # Clean planar/box UV fallback if source mesh had no UVs (e.g. STL)
            span = np.maximum(1e-4, verts_for_uv.max(axis=0) - verts_for_uv.min(axis=0))
            uvs = np.column_stack([
                (verts_for_uv[:, 0] - verts_for_uv[:, 0].min()) / span[0],
                (verts_for_uv[:, 2] - verts_for_uv[:, 2].min()) / span[2],
            ])
        else:
            uvs = np.asarray(uvs, dtype=np.float64)

        if sas_tree is not None and sas_vert_bones is not None:
            _dists, nearest_vi = sas_tree.query(verts_smd)
            bone_ids = np.clip(sas_vert_bones[nearest_vi], 0, max(0, len(nodes) - 1))
        else:
            bone_ids = np.zeros(len(g.vertices), dtype=int)

        faces = np.asarray(g.faces, dtype=int)
        before_tris += len(faces)
        for f in faces:
            tri_v = [
                SmdVertex(
                    int(bone_ids[vi]),
                    verts_smd[vi].tolist(),
                    norms_smd[vi].tolist(),
                    [float(uvs[vi, 0]), float(uvs[vi, 1])],
                )
                for vi in f
            ]
            all_tris.append(SmdTriangle(bmp_name, tri_v))

    full_smd = SmdData(nodes, skel_lines, all_tris)

    # Auto-QEM decimation if over GoldSrc poly budget
    if max_tris > 0 and len(full_smd.triangles) > max_tris:
        full_smd, _q_stats = optimize_smd(
            full_smd,
            mode="target_triangles",
            target_triangles=max_tris,
            protect_hands=False,
            preserve_uv_seams=True,
            preserve_bone_seams=True,
            stop_on_error_exceeded=False,
        )

    # Auto-split into <= 1850-vertex chunks so studiomdl NEVER crashes with "Too many vertices"
    parts = _split_smd_by_vertex_budget(full_smd, max_verts=1850)
    body_lines: list[str] = []
    for pi, p_smd in enumerate(parts):
        stem = f"mesh_{pi:02d}"
        write_smd(bdir / f"{stem}.smd", p_smd)
        body_lines.append(f'$body "{stem}" "{stem}"')

    write_smd(bdir / "idle.smd", SmdData(nodes, skel_lines, []))
    qc_lines = [
        '$modelname "ported_cs16.mdl"',
        '$cd "."',
        '$cdtexture "./textures/"',
        "$cliptotextures",
        "$scale 1.0",
        "",
        *body_lines,
        "$flags 0",
    ]
    if target_role == "v_weapon":
        # Add authentic muzzle attachment at front (+X) tip of weapon
        qc_lines.append(f'$attachment 0 "{nodes[0].name}" 0.0 {desired_sz * 0.52:.2f} -3.5')
    qc_lines.append('$sequence "idle" "idle" fps 15 loop')

    qc_p = bdir / "ported.qc"
    qc_p.write_bytes(("\n".join(qc_lines) + "\n").encode("latin-1", errors="replace"))

    comp = compile_qc(qc_p, cwd=bdir, fallback_base_mdl=None)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка компиляции портированной модели:\n{comp['hint']}")

    built_p = Path(comp["mdl_path"])
    if target_role == "player_skin" and sas_ref_path is not None and sas_nodes:
        # Splice ported character mesh onto Steam sas.mdl so it inherits ALL 111 CS 1.6 animations & 21 fair hitboxes!
        node_map = {nd.name.lower(): nd.index for nd in sas_nodes}
        trans_p = work / "ported_player_111seq.mdl"
        transplant_compiled_render_data(sas_ref_path, built_p, trans_p, smd_node_map=node_map)
        built_p = trans_p

    # Stamp exact $bbox/$cbox so model never clips in CS 1.6
    final_bytes, _ = _sanitize_mdl_binary_in_memory(built_p.read_bytes(), fix_bbox=True, strip_traps=False)
    atomic_write_bytes(out_t, final_bytes, create_backup=False)
    val = validate_mdl(parse_mdl(out_t, decode_animations=True))
    return {
        "mdl_path": str(out_t),
        "mdl_size": out_t.stat().st_size,
        "role": target_role,
        "before_tris": before_tris,
        "after_tris": len(full_smd.triangles),
        "chunks": len(parts),
        "materials": len(raw_meshes),
        "pbr_baked_materials": pbr_baked_cnt,
        "validation": val,
    }
