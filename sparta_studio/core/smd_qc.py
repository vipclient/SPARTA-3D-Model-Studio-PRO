"""GoldSrc SMD v1 & QC parser/writer, mdldec/studiomdl subprocess engine, and post-compile validator."""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sparta_studio.app_info import (
    write_error_log,
    STUDIO_NF_ADDITIVE,
    STUDIO_NF_ALPHA,
    STUDIO_NF_CHROME,
    STUDIO_NF_FLATSHADE,
    STUDIO_NF_FULLBRIGHT,
    STUDIO_NF_MASKED,
    STUDIO_NF_NOMIPS,
    build_studiomdl_cmd,
    discover_tools,
)

_TEXRENDERMODE_FLAGS: dict[str, int] = {
    "flatshade": STUDIO_NF_FLATSHADE,
    "chrome": STUDIO_NF_CHROME,
    "fullbright": STUDIO_NF_FULLBRIGHT,
    "nomips": STUDIO_NF_NOMIPS,
    "alpha": STUDIO_NF_ALPHA,
    "additive": STUDIO_NF_ADDITIVE,
    "masked": STUDIO_NF_MASKED,
    "alphatest": STUDIO_NF_MASKED,
}


@dataclass
class SmdNode:
    index: int
    name: str
    parent: int


@dataclass
class SmdVertex:
    bone: int
    pos: list[float]
    norm: list[float]
    uv: list[float]


@dataclass
class SmdTriangle:
    material: str
    verts: list[SmdVertex]


@dataclass
class SmdData:
    nodes: list[SmdNode]
    skeleton_lines: list[str]
    triangles: list[SmdTriangle]
    bind_pose: dict[int, tuple[list[float], list[float]]] = field(default_factory=dict)


def parse_smd(path: str | Path) -> SmdData:
    text = Path(path).read_text(encoding="latin-1", errors="replace")
    lines = text.splitlines()
    nodes: list[SmdNode] = []
    skeleton_lines: list[str] = []
    bind_pose: dict[int, tuple[list[float], list[float]]] = {}
    triangles: list[SmdTriangle] = []

    i = 0
    n = len(lines)
    mode = None
    in_time0 = False

    while i < n:
        raw = lines[i]
        s = raw.strip()
        i += 1
        if not s or s.startswith("//"):
            continue
        if s == "nodes":
            mode = "nodes"
            continue
        if s == "skeleton":
            mode = "skeleton"
            in_time0 = False
            continue
        if s == "triangles":
            mode = "triangles"
            break
        if s == "end":
            mode = None
            continue

        if mode == "nodes":
            m = re.match(r'\s*(\d+)\s+"([^"]+)"\s+(-?\d+)', raw)
            if m:
                nodes.append(SmdNode(int(m.group(1)), m.group(2), int(m.group(3))))
        elif mode == "skeleton":
            skeleton_lines.append(raw)
            if s.startswith("time "):
                parts = s.split()
                in_time0 = len(parts) >= 2 and parts[1] == "0"
            elif in_time0:
                parts = s.split()
                if len(parts) >= 7:
                    try:
                        bid = int(parts[0])
                        bind_pose[bid] = (
                            [float(parts[1]), float(parts[2]), float(parts[3])],
                            [float(parts[4]), float(parts[5]), float(parts[6])],
                        )
                    except ValueError:
                        pass

    if mode == "triangles":
        while i < n:
            mat = lines[i].strip()
            i += 1
            if not mat or mat.startswith("//"):
                continue
            if mat == "end":
                break
            verts: list[SmdVertex] = []
            while len(verts) < 3 and i < n:
                vl = lines[i].strip()
                i += 1
                if not vl or vl.startswith("//"):
                    continue
                parts = vl.split()
                if len(parts) < 9:
                    break
                verts.append(
                    SmdVertex(
                        bone=int(float(parts[0])),
                        pos=[float(parts[1]), float(parts[2]), float(parts[3])],
                        norm=[float(parts[4]), float(parts[5]), float(parts[6])],
                        uv=[float(parts[7]), float(parts[8])],
                    )
                )
            if len(verts) == 3:
                triangles.append(SmdTriangle(material=mat, verts=verts))

    return SmdData(nodes=nodes, skeleton_lines=skeleton_lines, triangles=triangles, bind_pose=bind_pose)


def write_smd(path: str | Path, smd: SmdData) -> None:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    buf = ["version 1", "nodes"]
    for nd in smd.nodes:
        buf.append(f'{nd.index} "{nd.name}" {nd.parent}')
    buf.append("end")
    buf.append("skeleton")
    if smd.skeleton_lines:
        buf.extend(smd.skeleton_lines)
    else:
        buf.append("time 0")
        for nd in smd.nodes:
            buf.append(f"{nd.index} 0.000000 0.000000 0.000000 0.000000 0.000000 0.000000")
    buf.append("end")
    if smd.triangles:
        buf.append("triangles")
        for tri in smd.triangles:
            buf.append(tri.material)
            for v in tri.verts:
                buf.append(
                    f"  {v.bone} {v.pos[0]:.6f} {v.pos[1]:.6f} {v.pos[2]:.6f} "
                    f"{v.norm[0]:.6f} {v.norm[1]:.6f} {v.norm[2]:.6f} "
                    f"{v.uv[0]:.6f} {v.uv[1]:.6f}"
                )
        buf.append("end")
    out.write_bytes(("\n".join(buf) + "\n").replace("\r\n", "\n").encode("latin-1", errors="replace"))


def compute_smd_bbox(tris: list[SmdTriangle]) -> list[float] | None:
    if not tris:
        return None
    xs = [v.pos[0] for t in tris for v in t.verts]
    ys = [v.pos[1] for t in tris for v in t.verts]
    zs = [v.pos[2] for t in tris for v in t.verts]
    return [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)]


def decompile_mdl(mdl_path: str | Path, out_dir: str | Path) -> dict[str, Any]:
    """
    Decompile GoldSrc MDL v10 via mdldec_win32-amd64.exe safely on ANY Windows drive (C:, D:, E:),
    with spaces or Cyrillic in paths.
    Note: mdldec fails with 'Couldn't create directory C:.' when passed an absolute drive path as
    target directory, AND requires 'activities.txt' in cwd. Running inside a local staging dir with
    relative target 'out' avoids both bugs 100%.
    """
    tools = discover_tools()
    mdldec = tools.get("mdldec")
    if not mdldec or not Path(mdldec).is_file():
        raise RuntimeError("Не найден декомпилятор mdldec_win32-amd64.exe.")

    src = Path(mdl_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Файл модели не найден: {src}")
    dst = Path(out_dir).resolve()
    if dst.exists():
        shutil.rmtree(dst, ignore_errors=True)
    dst.parent.mkdir(parents=True, exist_ok=True)

    stage = dst.parent / f".mdldec_stage_{dst.name}_{os.getpid()}"
    if stage.exists():
        shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True, exist_ok=True)

    try:
        # 1. Place activities.txt directly in cwd (mdldec looks for it in cwd)
        act_path = tools.get("mdldec_activities")
        if not act_path or not Path(act_path).is_file():
            cand_act = Path(mdldec).parent / "activities.txt"
            act_path = str(cand_act) if cand_act.is_file() else None
        if act_path and Path(act_path).is_file():
            shutil.copy2(act_path, stage / "activities.txt")

        # 2. Stage model (+ external *T.mdl / *01.mdl) under safe ASCII filename in cwd
        safe_stem = re.sub(r"[^A-Za-z0-9_\-]", "_", src.stem).strip("_") or "model"
        local_mdl = f"{safe_stem}.mdl"
        shutil.copy2(src, stage / local_mdl)
        src_stem_low = src.stem.lower()
        for sibling in src.parent.glob("*.mdl"):
            if sibling.resolve() == src:
                continue
            s_low = sibling.stem.lower()
            if s_low.startswith(src_stem_low) and len(s_low) > len(src_stem_low):
                suffix_part = sibling.stem[len(src.stem):]
                if suffix_part.lower() == "t" or suffix_part.isdigit():
                    try:
                        shutil.copy2(sibling, stage / f"{safe_stem}{suffix_part}.mdl")
                    except OSError:
                        pass

        env = os.environ.copy()
        if act_path:
            env["MDLDEC_ACT_PATH"] = act_path
        if os.name != "nt":
            try:
                os.chmod(mdldec, 0o755)
            except OSError:
                pass

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out_sub = stage / "out"
        proc = subprocess.run(
            [mdldec, "-m", "-t", "-a", local_mdl, "out"],
            cwd=str(stage), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            creationflags=creationflags,
        )
        qcs = sorted(out_sub.glob("*.qc")) if out_sub.is_dir() else []
        if proc.returncode != 0 or not qcs:
            if out_sub.exists():
                shutil.rmtree(out_sub, ignore_errors=True)
            proc = subprocess.run(
                [mdldec, "-m", "-t", "-a", "-V", local_mdl, "out"],
                cwd=str(stage), env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace",
                creationflags=creationflags,
            )
            qcs = sorted(out_sub.glob("*.qc")) if out_sub.is_dir() else []

        if not qcs:
            raise RuntimeError(f"Ошибка декомпиляции '{src.name}' (код {proc.returncode}):\n{proc.stdout.strip()}")

        shutil.move(str(out_sub), str(dst))
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    qcs = sorted(dst.glob("*.qc"))
    tex_dir = dst / "textures"
    anim_dir = dst / "anims"
    return {
        "out_dir": dst,
        "qc_path": qcs[0],
        "tex_dir": tex_dir if tex_dir.is_dir() else dst,
        "anim_dir": anim_dir if anim_dir.is_dir() else dst,
        "log": proc.stdout,
    }


def extract_texrendermode_flags(qc_text: str) -> dict[str, int]:
    flags_map: dict[str, int] = {}
    for line in qc_text.splitlines():
        s = line.strip()
        if not s.lower().startswith("$texrendermode"):
            continue
        m = re.match(r'^\$texrendermode\s+"([^"]+)"\s+"?([a-zA-Z0-9_]+)"?', s, re.IGNORECASE)
        if not m:
            continue
        bit = _TEXRENDERMODE_FLAGS.get(m.group(2).lower(), 0)
        if bit:
            key = m.group(1).lower()
            flags_map[key] = flags_map.get(key, 0) | bit
    return flags_map


def safe_ascii_mdl_name(name: str) -> str:
    """Sanitize any model filename into clean ASCII safe for 1999 studiomdl.exe ($modelname)."""
    p = Path(str(name).replace("\\", "/"))
    stem = re.sub(r"[^A-Za-z0-9_\-]", "_", p.stem).strip("_") or "sparta_model"
    return f"{stem[:56]}.mdl"


def sanitize_qc_for_goldsrc(qc_text: str, modelname: str | None = None) -> str:
    safe_mn = safe_ascii_mdl_name(modelname) if modelname else None
    out: list[str] = []
    for line in qc_text.splitlines():
        s = line.strip()
        low = s.lower()
        if low.startswith(("$externaltextures", "$ambientboost", "$mostlyopaque", "$texrendermode")):
            continue
        if safe_mn and low.startswith("$modelname"):
            out.append(f'$modelname "{safe_mn}"')
            continue
        out.append(line)
    return "\n".join(out) + "\n"


def _resolve_smd_path(qc_dir: Path, ref: str) -> Path | None:
    clean = ref.replace("\\", "/").strip()
    for cand in (qc_dir / clean, qc_dir / (clean + ".smd")):
        if cand.is_file():
            return cand
    target_low = (clean if clean.lower().endswith(".smd") else clean + ".smd").lower()
    for p in qc_dir.glob("*.smd"):
        if p.name.lower() == Path(target_low).name:
            return p
    return None


def parse_qc_reference_smds(qc_path: str | Path) -> list[dict[str, Any]]:
    text = Path(qc_path).read_text(encoding="latin-1", errors="replace")
    qc_dir = Path(qc_path).parent
    entries: list[dict[str, Any]] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s or s.startswith("//"):
            i += 1
            continue
        m_body = re.match(r'^\$body\s+"([^"]+)"\s+"([^"]+)"', s, re.IGNORECASE)
        if m_body:
            bp_name, smd_ref = m_body.group(1), m_body.group(2)
            entries.append({
                "kind": "body", "bodypart": bp_name, "smd_ref": smd_ref,
                "smd_path": _resolve_smd_path(qc_dir, smd_ref), "blank": False,
            })
            i += 1
            continue
        m_bg = re.match(r'^\$bodygroup\s+"([^"]+)"', s, re.IGNORECASE)
        if m_bg:
            bp_name = m_bg.group(1)
            block = [s]
            depth = s.count("{") - s.count("}")
            i += 1
            while i < len(lines) and (depth > 0 or "{" not in "\n".join(block)):
                bl = lines[i].strip()
                block.append(bl)
                depth += bl.count("{") - bl.count("}")
                i += 1
                if depth <= 0 and "}" in bl:
                    break
            for bl in block:
                m_st = re.match(r'^studio\s+"([^"]+)"', bl, re.IGNORECASE)
                if m_st:
                    smd_ref = m_st.group(1)
                    entries.append({
                        "kind": "bodygroup", "bodypart": bp_name, "smd_ref": smd_ref,
                        "smd_path": _resolve_smd_path(qc_dir, smd_ref), "blank": False,
                    })
                elif bl.lower() == "blank":
                    entries.append({
                        "kind": "bodygroup", "bodypart": bp_name, "smd_ref": None,
                        "smd_path": None, "blank": True,
                    })
            continue
        i += 1
    return entries


def extract_qc_tail_directives(qc_path: str | Path) -> dict[str, list[str]]:
    text = Path(qc_path).read_text(encoding="latin-1", errors="replace")
    lines = text.splitlines()
    misc: list[str] = []
    texmodes: list[str] = []
    sequences: list[str] = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        s = raw.strip()
        low = s.lower()
        if not s or s.startswith("//"):
            i += 1
            continue
        if low.startswith("$sequence"):
            seq_block = [raw]
            if "{" in s and "}" not in s:
                depth = s.count("{") - s.count("}")
                i += 1
                while i < len(lines) and depth > 0:
                    seq_block.append(lines[i])
                    depth += lines[i].count("{") - lines[i].count("}")
                    i += 1
            else:
                j = i + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                if j < len(lines) and lines[j].strip().startswith("{"):
                    depth = 0
                    i = j
                    while i < len(lines):
                        seq_block.append(lines[i])
                        depth += lines[i].count("{") - lines[i].count("}")
                        i += 1
                        if depth <= 0 and "}" in seq_block[-1]:
                            break
                else:
                    i += 1
            sequences.append("\n".join(seq_block))
            continue
        if low.startswith("$texrendermode"):
            texmodes.append(s)
            i += 1
            continue
        if low.startswith(("$flags", "$eyeposition", "$bbox", "$cbox", "$gamma", "$controller", "$attachment", "$hbox")):
            misc.append(s)
            i += 1
            continue
        i += 1
    return {"misc": misc, "texmodes": texmodes, "sequences": sequences}


def inject_skinfamilies_into_qc(qc_text: str, skin_rows: list[list[str]]) -> str:
    lines = qc_text.splitlines()
    filtered: list[str] = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s.lower().startswith("$texturegroup"):
            depth = s.count("{") - s.count("}")
            i += 1
            while i < len(lines) and (depth > 0 or "{" not in s):
                bl = lines[i].strip()
                depth += bl.count("{") - bl.count("}")
                s += bl
                i += 1
                if depth <= 0 and "}" in bl:
                    break
            continue
        filtered.append(lines[i])
        i += 1

    block = ['$texturegroup "skinfamilies"', "{"]
    for row in skin_rows:
        block.append("\t{ " + " ".join(f'"{t}"' for t in row) + " }")
    block.append("}")
    insert_at = len(filtered)
    for idx, ln in enumerate(filtered):
        if ln.strip().lower().startswith("$sequence"):
            insert_at = idx
            break
    return "\n".join(filtered[:insert_at] + ["", "\n".join(block), ""] + filtered[insert_at:]) + "\n"


_COMPILE_ERRORS_RU: tuple[tuple[str, str], ...] = (
    (r"too many vert|maxstudioverts", "Превышен лимит вершин GoldSrc: 2048 на одну часть модели. Уменьшите число полигонов на вкладке «Полигоны» или разделите модель на части."),
    (r"too many norm", "Превышен лимит нормалей GoldSrc на одну часть модели. Уменьшите число полигонов или разделите модель на части."),
    (r"too many tri|maxstudiotriangles", "Превышен лимит полигонов GoldSrc на одну часть модели. Уменьшите их число на вкладке «Полигоны»."),
    (r"too many bones", "В модели больше 128 костей — это предел GoldSrc."),
    (r"illegal parent bone", "Скелет добавленной части не совпадает со скелетом модели: у одноимённых костей разные родители. Нужна часть, сделанная на том же скелете."),
    (r"unknown attachment link", "Точка крепления ссылается на кость, которой нет в собранной модели (компилятор убирает кости без вершин)."),
    (r"cannot find bone|unknown bone|bone .*not found|missing bone", "В файле анимации или хитбокса указана кость, которой нет в модели."),
    (r"duplicate(d)? bone|duplicate node", "В модели две кости с одинаковым именем. Переименуйте одну из них."),
    (r"bmp.*(not found|can.?t|cannot|unable)|(can.?t|cannot|unable|error) .*\.bmp", "Компилятор не нашёл текстуру BMP. Проверьте, что файл лежит в папке из $cdtexture."),
    (r"can.?t open|cannot open|could.?n.?t open|error opening|not found|doesn.?t exist", "Компилятор не нашёл файл, указанный в QC. Проверьте имена и пути."),
    (r"bad command|unknown command|unknown option|unknown studio", "В QC есть команда, которую компилятор GoldSrc не понимает."),
    (r"not 8 bit|8.?bit|palette", "Текстура BMP должна быть 8-битной, с палитрой 256 цветов."),
)


def studiomdl_error_line(log: str) -> str:
    """The compiler's own error line without the hundreds of progress lines around it."""
    hits = re.findall(r"^[*\s]*(?:ERROR|Error)\b[:\s*]*(.+?)\s*$", log or "", re.MULTILINE)
    return hits[-1][:220] if hits else ""


def explain_studiomdl_error_ru(log: str) -> str:
    """Plain-language reason first, then the original compiler line for those who need it."""
    line = studiomdl_error_line(log)
    if line:
        for pattern, text in _COMPILE_ERRORS_RU:
            if re.search(pattern, line, re.IGNORECASE):
                return f"{text}\nСообщение компилятора: {line}"
        return f"Компилятор studiomdl остановился с ошибкой: {line}"
    low = (log or "").lower()
    if "too many vertices" in low or "maxstudioverts" in low:
        return _COMPILE_ERRORS_RU[0][1]
    if "too many triangles" in low or "maxstudiotriangles" in low:
        return "Превышен лимит треугольников GoldSrc. Уменьшите количество полигонов."
    if "maxstudiotextures" in low or "too many textures" in low:
        return "Слишком много текстур (лимит компилятора). Объедините текстуры в атлас или удалите дубликаты."
    if "cannot open" in low or "error opening" in low:
        return "Компилятор не нашёл указанный BMP/SMD файл — проверьте пути $cdtexture и имена текстур."
    if "bad command" in low:
        return "Обнаружена QC-директива, не поддерживаемая классическим studiomdl.exe."
    if "memory" in low or "exceeds" in low or "overflow" in low:
        return "Превышен буфер памяти studiomdl (~2 МБ). Уменьшите размер атласа текстур (384/256) или polycount."
    if "not 8 bit" in low or "palette" in low:
        return "Текстура BMP должна быть 8-битной индексированной (256 цветов)."
    return "Компилятор studiomdl остановился без объяснения. Полный вывод записан в журнал ошибок программы."


def _compact_base_tail_for_transplant(base: bytearray) -> None:
    """
    Safely trim old replaced texture data (and trailing bodyparts if located after all animations/bones/hitboxes)
    from base_mdl before appending newly compiled render data so output file size shrinks instead of doubling!
    """
    import struct

    n = len(base)
    if n < 244:
        return
    numbones, boneidx = struct.unpack_from("<2i", base, 140)
    numctrl, ctrlidx = struct.unpack_from("<2i", base, 148)
    numhb, hbidx = struct.unpack_from("<2i", base, 156)
    numseq, seqidx = struct.unpack_from("<2i", base, 164)
    numsg, sgidx = struct.unpack_from("<2i", base, 172)
    numtex, texidx, texdataidx = struct.unpack_from("<3i", base, 180)
    numskinref, numskinfam, skinidx = struct.unpack_from("<3i", base, 192)
    numbp, bpidx = struct.unpack_from("<2i", base, 204)
    numatt, attidx = struct.unpack_from("<2i", base, 212)
    numtrans, transidx = struct.unpack_from("<2i", base, 236)

    # Compute conservative upper bound of every kept section (bones, controllers, hitboxes, attachments, sequences, anims, transitions)
    keep_end = 244
    for cnt, idx, stride in (
        (numbones, boneidx, 112),
        (numctrl, ctrlidx, 24),
        (numhb, hbidx, 32),
        (numseq, seqidx, 176),
        (numsg, sgidx, 104),
        (numatt, attidx, 88),
    ):
        if cnt > 0 and idx > 0:
            keep_end = max(keep_end, idx + cnt * stride)
    if numtrans > 0 and transidx > 0:
        keep_end = max(keep_end, transidx + numtrans * numtrans)

    # Scan all sequence events & animation RLE blocks (seqgroup == 0)
    for si in range(max(0, min(numseq, 512))):
        so = seqidx + si * 176
        if so + 176 > n:
            break
        numevents, eventidx, numframes, numpivots, pivotidx = struct.unpack_from("<5i", base, so + 48)
        numblends, animidx = struct.unpack_from("<2i", base, so + 120)
        seqgroup = struct.unpack_from("<i", base, so + 156)[0]
        if numevents > 0 and eventidx > 0:
            keep_end = max(keep_end, eventidx + numevents * 76)
        if numpivots > 0 and pivotidx > 0:
            keep_end = max(keep_end, pivotidx + numpivots * 20)
        if seqgroup == 0 and animidx > 0 and numbones > 0:
            # Each blend has numbones * 6 uint16 offsets relative to bone anim start
            for bl in range(max(1, min(numblends, 16))):
                b_base = animidx + bl * numbones * 12
                if b_base + numbones * 12 > n:
                    break
                keep_end = max(keep_end, b_base + numbones * 12)
                for bi in range(numbones):
                    bo = b_base + bi * 12
                    offs = struct.unpack_from("<6H", base, bo)
                    for ch_off in offs:
                        if ch_off > 0:
                            cur = bo + ch_off
                            # Walk RLE stream for numframes values
                            rem_f = max(1, numframes)
                            while rem_f > 0 and cur + 2 <= n:
                                valid_c = base[cur]
                                total_c = base[cur + 1]
                                if total_c == 0:
                                    cur += 2
                                    break
                                cur += 2 + valid_c * 2
                                rem_f -= total_c
                            keep_end = max(keep_end, cur)

    # Candidate trim start = earliest replaced section (bodyparts or textures) that lies strictly >= keep_end
    replaced_starts = [p for p in (texidx, texdataidx, skinidx, bpidx) if p >= keep_end and p < n]
    if replaced_starts:
        trim_at = min(replaced_starts)
        if trim_at >= keep_end and (n - trim_at) > 1024:
            del base[trim_at:]


def _build_bone_remap(
    orig_bones: list[str],
    new_bones: list[str],
    smd_node_name_to_orig_idx: dict[str, int] | None = None,
) -> list[int]:
    """
    Build exact bone index mapping from compiled geom_mdl -> base_mdl.
    Handles mdldec renaming '-- *' bones to 'MDLDEC_Bone1..K' even when studiomdl.exe strips
    unused bones and shifts local bone indices!
    """
    orig_by_low = {n.lower(): i for i, n in enumerate(orig_bones)}
    # Fallback table for '--' bones in original order (mdldec numbers them MDLDEC_Bone1, MDLDEC_Bone2, ...)
    dash_orig_indices = [i for i, n in enumerate(orig_bones) if n.startswith("-") or not n.strip()]
    bone_map: list[int] = []
    for ni, nm in enumerate(new_bones):
        low = nm.lower()
        mapped = orig_by_low.get(low)
        if mapped is None and smd_node_name_to_orig_idx:
            mapped = smd_node_name_to_orig_idx.get(low)
        if mapped is None:
            m_md = re.match(r"^mdldec_bone(\d+)$", low)
            if m_md:
                k = int(m_md.group(1)) - 1
                if 0 <= k < len(dash_orig_indices):
                    mapped = dash_orig_indices[k]
        if mapped is None:
            mapped = ni if ni < len(orig_bones) else 0
        bone_map.append(mapped)
    return bone_map


def _read_smd_node_map_from_dir(work_dir: Path | None) -> dict[str, int]:
    """Read exact node_name -> original_index table from any decompiled SMD in work_dir."""
    if not work_dir or not work_dir.is_dir():
        return {}
    for cand in list(work_dir.glob("*.smd"))[:3] + list((work_dir / "anims").glob("*.smd"))[:2]:
        try:
            smd = parse_smd(cand)
            if smd.nodes:
                return {nd.name.lower(): nd.index for nd in smd.nodes}
        except Exception:
            continue
    return {}


def transplant_compiled_render_data(
    base_mdl_path: str | Path,
    geom_mdl_path: str | Path,
    out_mdl_path: str | Path,
    extra_tex_flags: dict[str, int] | None = None,
    copy_attachments: bool = False,
    copy_hitboxes: bool = False,
    smd_node_map: dict[str, int] | None = None,
) -> Path:
    """
    Splice newly compiled geometry, bodyparts, textures, skinfamilies (and optionally attachments/hitboxes)
    from geom_mdl onto base_mdl while preserving ALL original bones, controllers, and all 111+ CS 1.6
    player animation sequences byte-for-byte!
    (Solves classic Valve Half-Life SDK studiomdl.exe's static array overflow on 111-sequence player models.)
    """
    import struct
    from sparta_studio.app_info import atomic_write_bytes

    base = bytearray(Path(base_mdl_path).read_bytes())
    geom = bytearray(Path(geom_mdl_path).read_bytes())

    def r_i(buf: bytearray, off: int) -> int:
        return struct.unpack_from("<i", buf, off)[0]

    def w_i(buf: bytearray, off: int, val: int) -> None:
        struct.pack_into("<i", buf, off, int(val))

    if base[:4] != b"IDST" or r_i(base, 4) != 10:
        raise ValueError("Базовый файл не является GoldSrc MDL v10.")
    if geom[:4] != b"IDST" or r_i(geom, 4) != 10:
        raise ValueError("Скомпилированный файл геометрии не является GoldSrc MDL v10.")

    def read_bone_names(buf: bytearray) -> list[str]:
        cnt, idx = struct.unpack_from("<2i", buf, 140)
        names = []
        for bi in range(cnt):
            at = idx + bi * 112
            raw = buf[at : at + 32].split(b"\x00", 1)[0].decode("cp1251", errors="replace")
            names.append(raw)
        return names

    orig_bones = read_bone_names(base)
    new_bones = read_bone_names(geom)
    bone_map = _build_bone_remap(orig_bones, new_bones, smd_node_map)

    _compact_base_tail_for_transplant(base)
    delta = (len(base) + 3) & ~3

    # Relocate bodyparts -> submodels -> meshes + remap bone indices
    bp_cnt, bp_idx = struct.unpack_from("<2i", geom, 204)
    for bpi in range(bp_cnt):
        bp_at = bp_idx + bpi * 76
        m_cnt, _m_base, m_idx = struct.unpack_from("<3i", geom, bp_at + 64)
        for mi in range(m_cnt):
            m_at = m_idx + mi * 112
            (
                meshes, mesh_idx,
                verts, v_bones, v_idx,
                norms, n_bones, n_idx,
                groups, g_idx,
            ) = struct.unpack_from("<10i", geom, m_at + 72)

            for start, cnt in ((v_bones, verts), (n_bones, norms)):
                if start > 0 and start + cnt <= len(geom):
                    for k in range(cnt):
                        b_old = geom[start + k]
                        geom[start + k] = bone_map[b_old] if b_old < len(bone_map) else 0

            for msi in range(meshes):
                ms_at = mesh_idx + msi * 20
                tri_ptr = r_i(geom, ms_at + 4)
                if tri_ptr > 0:
                    w_i(geom, ms_at + 4, tri_ptr + delta)

            for field_off in (76, 84, 88, 96, 100):
                val = r_i(geom, m_at + field_off)
                if val > 0:
                    w_i(geom, m_at + field_off, val + delta)
            if g_idx > 0:
                w_i(geom, m_at + 108, g_idx + delta)
        if m_idx > 0:
            w_i(geom, bp_at + 72, m_idx + delta)

    # Relocate textures & apply extra_tex_flags
    tex_cnt, tex_idx = struct.unpack_from("<2i", geom, 180)
    for ti in range(tex_cnt):
        t_at = tex_idx + ti * 80
        t_name = geom[t_at : t_at + 64].split(b"\x00", 1)[0].decode("cp1251", errors="replace").lower()
        t_flags, _tw, _th, pix_ptr = struct.unpack_from("<4i", geom, t_at + 64)
        if extra_tex_flags and t_name in extra_tex_flags:
            w_i(geom, t_at + 64, t_flags | int(extra_tex_flags[t_name]))
        if pix_ptr > 0:
            w_i(geom, t_at + 76, pix_ptr + delta)

    # Optionally remap & copy attachments / hitboxes from geom
    if copy_attachments:
        att_cnt, att_idx = struct.unpack_from("<2i", geom, 212)
        for ai in range(att_cnt):
            a_at = att_idx + ai * 88
            if a_at + 88 <= len(geom):
                b_old = r_i(geom, a_at + 36)
                w_i(geom, a_at + 36, bone_map[b_old] if 0 <= b_old < len(bone_map) else 0)
        w_i(base, 212, att_cnt)
        w_i(base, 216, att_idx + delta if att_cnt > 0 and att_idx > 0 else 0)

    if copy_hitboxes:
        hb_cnt, hb_idx = struct.unpack_from("<2i", geom, 156)
        for hi in range(hb_cnt):
            h_at = hb_idx + hi * 32
            if h_at + 32 <= len(geom):
                b_old = r_i(geom, h_at)
                w_i(geom, h_at, bone_map[b_old] if 0 <= b_old < len(bone_map) else 0)
        w_i(base, 156, hb_cnt)
        w_i(base, 160, hb_idx + delta if hb_cnt > 0 and hb_idx > 0 else 0)

    # Update header pointers on base (textures, skinfamilies, bodyparts)
    for count_off in (180, 192, 196, 204):
        w_i(base, count_off, r_i(geom, count_off))
    for ptr_off in (184, 188, 200, 208):
        val = r_i(geom, ptr_off)
        w_i(base, ptr_off, val + delta if val > 0 else 0)

    # Pad to 4-byte alignment & append relocated geom blob
    if delta > len(base):
        base.extend(b"\x00" * (delta - len(base)))
    base.extend(geom)
    w_i(base, 72, len(base))

    out_p = Path(out_mdl_path).resolve()
    name_b = out_p.name.encode("latin-1", errors="ignore")[:63]
    base[8:72] = name_b + b"\x00" * (64 - len(name_b))
    atomic_write_bytes(out_p, bytes(base), create_backup=False)
    return out_p


def _extract_first_sequence_block(lines: list[str]) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.strip().lower().startswith("$sequence"):
            out.append(ln)
            depth = ln.count("{") - ln.count("}")
            i += 1
            if depth > 0:
                while i < len(lines) and depth > 0:
                    out.append(lines[i])
                    depth += lines[i].count("{") - lines[i].count("}")
                    i += 1
            elif i < len(lines) and lines[i].strip().startswith("{"):
                depth = 0
                while i < len(lines):
                    out.append(lines[i])
                    depth += lines[i].count("{") - lines[i].count("}")
                    i += 1
                    if depth <= 0:
                        break
            break
        i += 1
    return out


def _parse_qc_bodyparts_structure(lines: list[str]) -> tuple[list[str], list[dict[str, Any]], list[list[str]]]:
    """Return (header_lines, bodypart_specs, texturegroup_rows)."""
    header: list[str] = []
    bps: list[dict[str, Any]] = []
    tex_rows: list[list[str]] = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        s = raw.strip()
        low = s.lower()
        if not s or s.startswith("//"):
            i += 1
            continue
        if low.startswith("$sequence"):
            break
        m_body = re.match(r'^\$body\s+"([^"]+)"\s+"([^"]+)"', s, re.IGNORECASE)
        if m_body:
            bps.append({"name": m_body.group(1), "entries": [{"blank": False, "smd_ref": m_body.group(2)}]})
            i += 1
            continue
        m_bg = re.match(r'^\$bodygroup\s+"([^"]+)"', s, re.IGNORECASE)
        if m_bg:
            bp_name = m_bg.group(1)
            block = [s]
            depth = s.count("{") - s.count("}")
            i += 1
            while i < len(lines) and (depth > 0 or "{" not in "\n".join(block)):
                bl = lines[i].strip()
                block.append(bl)
                depth += bl.count("{") - bl.count("}")
                i += 1
                if depth <= 0 and "}" in bl:
                    break
            entries = []
            for bl in block:
                m_st = re.match(r'^studio\s+"([^"]+)"', bl, re.IGNORECASE)
                if m_st:
                    entries.append({"blank": False, "smd_ref": m_st.group(1)})
                elif bl.lower() == "blank":
                    entries.append({"blank": True, "smd_ref": None})
            bps.append({"name": bp_name, "entries": entries})
            continue
        if low.startswith("$texturegroup"):
            block = [s]
            depth = s.count("{") - s.count("}")
            i += 1
            while i < len(lines) and (depth > 0 or "{" not in "\n".join(block)):
                bl = lines[i].strip()
                block.append(bl)
                depth += bl.count("{") - bl.count("}")
                i += 1
                if depth <= 0 and "}" in bl:
                    break
            full_tg = "\n".join(block)
            first_brace = full_tg.find("{")
            last_brace = full_tg.rfind("}")
            if first_brace != -1 and last_brace > first_brace:
                inner = full_tg[first_brace + 1 : last_brace]
                for m_row in re.finditer(r"\{([^{}]+)\}", inner):
                    quoted = re.findall(r'"([^"]+)"', m_row.group(1))
                    if quoted:
                        tex_rows.append(quoted)
            continue
        if not low.startswith("$modelname"):
            header.append(raw)
        i += 1
    return header, bps, tex_rows


def _compile_chunked_to_base(
    orig_qc_text: str,
    work_dir: Path,
    studiomdl: str,
    fallback_base_mdl: str | Path,
    out_mdl: Path,
    extra_tex_flags: dict[str, int] | None = None,
    copy_attachments: bool = False,
    copy_hitboxes: bool = False,
) -> tuple[bool, str]:
    """
    Bypass classic 1999 studiomdl.exe's 8 MB / 64-texture crash (0xC0000005) on mega player packs
    (e.g. 22 skins, 54k+ tris, 75+ textures, 15+ MB) by compiling submodels in tiny safe chunks
    (<= 2 submodels each) and assembling a single clean GoldSrc MDL v10 render block onto base_mdl!
    """
    import struct
    from sparta_studio.app_info import atomic_write_bytes

    clean_lines = sanitize_qc_for_goldsrc(orig_qc_text).splitlines()
    header_lines, bp_specs, tex_rows = _parse_qc_bodyparts_structure(clean_lines)
    seq_block = _extract_first_sequence_block(clean_lines)
    if not bp_specs or not seq_block:
        return False, "Не удалось разобрать структуру $body/$bodygroup или $sequence для чанковой сборки."

    # Flatten non-blank submodels to compile in chunks of 2
    flat_items: list[tuple[int, int, str]] = []
    for bpi, bp in enumerate(bp_specs):
        for smi, ent in enumerate(bp["entries"]):
            if not ent["blank"] and ent["smd_ref"]:
                flat_items.append((bpi, smi, ent["smd_ref"]))

    if not flat_items:
        return False, "Нет непустых сабмоделей для чанковой сборки."

    base = bytearray(Path(fallback_base_mdl).read_bytes())
    if base[:4] != b"IDST" or struct.unpack_from("<i", base, 4)[0] != 10:
        return False, "Базовый файл не является GoldSrc MDL v10."

    def read_bone_names(buf: bytes | bytearray) -> list[str]:
        cnt, idx = struct.unpack_from("<2i", buf, 140)
        return [buf[idx + bi * 112 : idx + bi * 112 + 32].split(b"\x00", 1)[0].decode("cp1251", errors="replace") for bi in range(cnt)]

    orig_bones = read_bone_names(base)
    smd_nmap = _read_smd_node_map_from_dir(work_dir)

    # Global deduplicated textures & collected compiled submodel payloads
    tex_by_name: dict[str, int] = {}
    global_textures: list[dict[str, Any]] = []
    compiled_subs: dict[tuple[int, int], dict[str, Any]] = {}
    first_chunk_att_bytes: tuple[int, bytes] | None = None
    first_chunk_hb_bytes: tuple[int, bytes] | None = None
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    logs: list[str] = []

    chunk_size = 1
    chunk_header = [
        hl for hl in header_lines
        if not (
            (not copy_hitboxes and hl.strip().lower().startswith("$hbox"))
            or (not copy_attachments and hl.strip().lower().startswith("$attachment"))
            or hl.strip().lower().startswith("$controller")
        )
    ]
    for ci in range(0, len(flat_items), chunk_size):
        batch = flat_items[ci : ci + chunk_size]
        c_qc = work_dir / f"_sparta_chunk_{ci}.qc"
        c_mdl = work_dir / f"_sparta_chunk_{ci}.mdl"
        qc_out = [f'$modelname "{c_mdl.name}"'] + chunk_header
        for bi_local, (_bpi, _smi, smd_ref) in enumerate(batch):
            qc_out.append(f'$body "c_{bi_local}" "{smd_ref}"')
        qc_out.extend(seq_block)
        c_qc.write_bytes(("\n".join(qc_out) + "\n").replace("\r\n", "\n").encode("latin-1", errors="replace"))
        if c_mdl.exists():
            c_mdl.unlink(missing_ok=True)
        try:
            pr = subprocess.run(
                build_studiomdl_cmd(studiomdl, c_qc.name), cwd=str(work_dir),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace",
                creationflags=creationflags,
            )
            if pr.returncode != 0 or not c_mdl.is_file() or c_mdl.stat().st_size < 244:
                logs.append(f"[chunk {ci}] FAIL rc={pr.returncode}: {(pr.stdout or '')[-400:]}")
                return False, "\n".join(logs)

            cbuf = c_mdl.read_bytes()
            c_bones = read_bone_names(cbuf)
            bmap = _build_bone_remap(orig_bones, c_bones, smd_nmap)

            if ci == 0 and copy_attachments:
                acnt, aidx = struct.unpack_from("<2i", cbuf, 212)
                ab = bytearray(cbuf[aidx : aidx + acnt * 88]) if acnt > 0 and aidx > 0 else bytearray()
                for ai in range(acnt):
                    bo = struct.unpack_from("<i", ab, ai * 88 + 36)[0]
                    struct.pack_into("<i", ab, ai * 88 + 36, bmap[bo] if 0 <= bo < len(bmap) else 0)
                first_chunk_att_bytes = (acnt, bytes(ab))

            if ci == 0 and copy_hitboxes:
                hcnt, hidx = struct.unpack_from("<2i", cbuf, 156)
                hb = bytearray(cbuf[hidx : hidx + hcnt * 32]) if hcnt > 0 and hidx > 0 else bytearray()
                for hi in range(hcnt):
                    bo = struct.unpack_from("<i", hb, hi * 32)[0]
                    struct.pack_into("<i", hb, hi * 32, bmap[bo] if 0 <= bo < len(bmap) else 0)
                first_chunk_hb_bytes = (hcnt, bytes(hb))

            # Map chunk textures into global_textures
            tcnt, tidx = struct.unpack_from("<2i", cbuf, 180)
            local_tex_to_global: list[int] = []
            for ti in range(tcnt):
                tat = tidx + ti * 80
                tname = cbuf[tat : tat + 64].split(b"\x00", 1)[0].decode("cp1251", errors="replace")
                tflags, tw, th, tptr = struct.unpack_from("<4i", cbuf, tat + 64)
                key = tname.lower()
                if key not in tex_by_name:
                    if extra_tex_flags and key in extra_tex_flags:
                        tflags |= int(extra_tex_flags[key])
                    pix_and_pal = cbuf[tptr : tptr + tw * th + 768]
                    tex_by_name[key] = len(global_textures)
                    global_textures.append({
                        "name_bytes": cbuf[tat : tat + 64],
                        "flags": tflags, "w": tw, "h": th,
                        "data": pix_and_pal,
                    })
                local_tex_to_global.append(tex_by_name[key])

            # Read skinref table of chunk (row 0)
            nskinref, nskinfam, skinidx = struct.unpack_from("<3i", cbuf, 192)
            chunk_skin0 = list(struct.unpack_from(f"<{nskinref}H", cbuf, skinidx)) if (nskinref > 0 and skinidx > 0) else list(range(tcnt))

            # Extract each compiled $body submodel in this chunk
            bp_cnt, bp_idx = struct.unpack_from("<2i", cbuf, 204)
            for bi_local, (bpi, smi, _smd_ref) in enumerate(batch):
                if bi_local >= bp_cnt:
                    break
                bp_at = bp_idx + bi_local * 76
                _mc, _mb, m_idx = struct.unpack_from("<3i", cbuf, bp_at + 64)
                m_at = m_idx  # 1 model per bodypart in chunk
                sm_name_bytes = cbuf[m_at : m_at + 64]
                sm_type, sm_rad, nmesh, mesh_idx, nverts, vinfo_i, vert_i, nnorms, ninfo_i, norm_i = struct.unpack_from("<if8i", cbuf, m_at + 64)

                vinfo = bytes(bmap[b] if b < len(bmap) else 0 for b in cbuf[vinfo_i : vinfo_i + nverts]) if nverts > 0 else b""
                verts_raw = cbuf[vert_i : vert_i + nverts * 12] if nverts > 0 else b""
                ninfo = bytes(bmap[b] if b < len(bmap) else 0 for b in cbuf[ninfo_i : ninfo_i + nnorms]) if nnorms > 0 else b""
                norms_raw = cbuf[norm_i : norm_i + nnorms * 12] if nnorms > 0 else b""

                meshes_out = []
                for msi in range(nmesh):
                    ms_at = mesh_idx + msi * 20
                    ntris, tri_ptr, skinref, m_nnorms, m_normidx = struct.unpack_from("<5i", cbuf, ms_at)
                    # Resolve global texture index
                    local_ti = chunk_skin0[skinref] if skinref < len(chunk_skin0) else skinref
                    g_ti = local_tex_to_global[local_ti] if local_ti < len(local_tex_to_global) else 0
                    # Measure exact tricmds byte length
                    pos = tri_ptr
                    while pos + 2 <= len(cbuf):
                        cmd_v = struct.unpack_from("<h", cbuf, pos)[0]
                        pos += 2
                        if cmd_v == 0:
                            break
                        pos += abs(cmd_v) * 8
                    tricmds_raw = cbuf[tri_ptr:pos]
                    meshes_out.append({
                        "ntris": ntris, "skinref": g_ti, "nnorms": m_nnorms,
                        "normidx": m_normidx, "tricmds": tricmds_raw,
                    })

                compiled_subs[(bpi, smi)] = {
                    "name_bytes": sm_name_bytes, "type": sm_type, "radius": sm_rad,
                    "nverts": nverts, "vinfo": vinfo, "verts": verts_raw,
                    "nnorms": nnorms, "ninfo": ninfo, "norms": norms_raw,
                    "meshes": meshes_out,
                }
        finally:
            c_qc.unlink(missing_ok=True)
            c_mdl.unlink(missing_ok=True)

    # Assemble clean GoldSrc render blob aligned to 4 bytes after base (compacting old replaced tail first!)
    _compact_base_tail_for_transplant(base)
    def align4(buf: bytearray) -> int:
        rem = len(buf) & 3
        if rem:
            buf.extend(b"\x00" * (4 - rem))
        return len(buf)

    align4(base)

    # Optional attachments / hitboxes
    if first_chunk_att_bytes is not None:
        acnt, ab = first_chunk_att_bytes
        att_off = align4(base)
        base.extend(ab)
        struct.pack_into("<2i", base, 212, acnt, att_off if acnt > 0 else 0)
    if first_chunk_hb_bytes is not None:
        hcnt, hb = first_chunk_hb_bytes
        hb_off = align4(base)
        base.extend(hb)
        struct.pack_into("<2i", base, 156, hcnt, hb_off if hcnt > 0 else 0)

    # 1. Bodyparts -> Submodels -> Meshes -> Vertex/Normal/Tricmd payloads
    bp_table_off = align4(base)
    base.extend(b"\x00" * (len(bp_specs) * 76))

    bp_base_acc = 1
    for bpi, bp in enumerate(bp_specs):
        entries = bp["entries"]
        sm_table_off = align4(base)
        base.extend(b"\x00" * (len(entries) * 112))

        bp_name_b = bp["name"].encode("latin-1", errors="ignore")[:63]
        bp_name_b = bp_name_b + b"\x00" * (64 - len(bp_name_b))
        struct.pack_into("<64s3i", base, bp_table_off + bpi * 76, bp_name_b, len(entries), bp_base_acc, sm_table_off)
        bp_base_acc *= max(1, len(entries))

        for smi, ent in enumerate(entries):
            sm_at = sm_table_off + smi * 112
            if ent["blank"] or (bpi, smi) not in compiled_subs:
                bname = b"blank" + b"\x00" * 59
                struct.pack_into("<64sif10i", base, sm_at, bname, 0, 0.0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
                continue
            sub = compiled_subs[(bpi, smi)]
            vinfo_off = align4(base); base.extend(sub["vinfo"])
            verts_off = align4(base); base.extend(sub["verts"])
            ninfo_off = align4(base); base.extend(sub["ninfo"])
            norms_off = align4(base); base.extend(sub["norms"])

            meshes = sub["meshes"]
            mesh_table_off = align4(base)
            base.extend(b"\x00" * (len(meshes) * 20))
            for msi, ms in enumerate(meshes):
                tri_off = align4(base)
                base.extend(ms["tricmds"])
                struct.pack_into("<5i", base, mesh_table_off + msi * 20, ms["ntris"], tri_off, ms["skinref"], ms["nnorms"], ms["normidx"])

            struct.pack_into(
                "<64sif10i", base, sm_at,
                sub["name_bytes"], sub["type"], sub["radius"],
                len(meshes), mesh_table_off,
                sub["nverts"], vinfo_off, verts_off,
                sub["nnorms"], ninfo_off, norms_off,
                0, 0,
            )

    # 2. Textures & Skinfamilies (also load any alternate $texturegroup BMPs not referenced directly by SMD triangles!)
    if len(tex_rows) > 1:
        from PIL import Image
        for alt_row in tex_rows[1:]:
            for raw_alt in alt_row:
                alt_key = Path(raw_alt).name.lower()
                if alt_key in tex_by_name:
                    continue
                bmp_p = None
                for tdir in (work_dir / "textures", work_dir):
                    if tdir.is_dir():
                        cand = next((p for p in tdir.iterdir() if p.is_file() and p.name.lower() == alt_key), None)
                        if cand is not None:
                            bmp_p = cand
                            break
                if bmp_p is None:
                    continue
                try:
                    with Image.open(bmp_p) as im_f:
                        im = im_f.copy()
                    if im.mode != "P":
                        im = im.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
                    w_a, h_a = im.size
                    idx_b = im.tobytes()
                    pal_list = list(im.getpalette() or [0] * 768)[:768]
                    if len(pal_list) < 768:
                        pal_list.extend([0] * (768 - len(pal_list)))
                    pal_b = bytes(pal_list)
                    t_flags = int((extra_tex_flags or {}).get(alt_key, 0))
                    if bmp_p.name.startswith("{"):
                        t_flags |= STUDIO_NF_MASKED
                    nm_b = bmp_p.name.encode("cp1251", errors="ignore")[:63]
                    nm_b = nm_b + b"\x00" * (64 - len(nm_b))
                    tex_by_name[alt_key] = len(global_textures)
                    global_textures.append({
                        "name_bytes": nm_b,
                        "flags": t_flags, "w": w_a, "h": h_a,
                        "data": idx_b + pal_b,
                    })
                except Exception:
                    continue

    tex_table_off = align4(base)
    base.extend(b"\x00" * (len(global_textures) * 80))

    # Build skinfamilies (default row 0 = identity; if $texturegroup was present, map additional rows)
    n_tex = len(global_textures)
    skin_rows_idx: list[list[int]] = [list(range(n_tex))]
    if len(tex_rows) > 1:
        base_row_names = [Path(r).name.lower() for r in tex_rows[0]]
        for alt_row in tex_rows[1:]:
            row_map = list(range(n_tex))
            for orig_n, alt_n in zip(base_row_names, [Path(x).name.lower() for x in alt_row]):
                if orig_n in tex_by_name and alt_n in tex_by_name:
                    row_map[tex_by_name[orig_n]] = tex_by_name[alt_n]
            skin_rows_idx.append(row_map)

    skin_table_off = align4(base)
    for row in skin_rows_idx:
        for val in row:
            base.extend(struct.pack("<H", val))

    tex_data_off = align4(base)
    for ti, gt in enumerate(global_textures):
        pix_off = align4(base)
        base.extend(gt["data"])
        struct.pack_into("<64s4i", base, tex_table_off + ti * 80, gt["name_bytes"], gt["flags"], gt["w"], gt["h"], pix_off)

    # 3. Patch main GoldSrc studiohdr_t header
    struct.pack_into("<3i", base, 180, n_tex, tex_table_off, tex_data_off)
    struct.pack_into("<3i", base, 192, n_tex, len(skin_rows_idx), skin_table_off)
    struct.pack_into("<2i", base, 204, len(bp_specs), bp_table_off)
    struct.pack_into("<i", base, 72, len(base))

    name_b = out_mdl.name.encode("latin-1", errors="ignore")[:63]
    base[8:72] = name_b + b"\x00" * (64 - len(name_b))
    atomic_write_bytes(out_mdl, bytes(base), create_backup=False)
    return True, f"[SPARTA PRO] Успешная чанковая сборка ({len(flat_items)} сабмоделей, {n_tex} текстур, {len(skin_rows_idx)} SkinFamilies) поверх оригинальных анимаций CS 1.6!"


def _sanitize_bmps_for_studiomdl(work_dir: Path, tex_flags: dict[str, int] | None = None) -> int:
    """
    Classic Valve studiomdl.exe has a fixed 512x512 pixel buffer and crashes (0xC0000005)
    on oversized BMPs (e.g. 552x552, 608x416) or non-8-bit BMPs found in custom server packs.
    GoldSrc SMD UVs are normalized [0..1], so safely fitting oversized BMPs into <=512x512
    (multiple of 8 px, 8-bit indexed, preserving MASKED index 255) keeps UVs exact and prevents crashes.
    """
    from PIL import Image
    import numpy as np

    fixed = 0
    tex_dirs = [work_dir / "textures", work_dir]
    seen: set[Path] = set()
    for td in tex_dirs:
        if not td.is_dir():
            continue
        for bmp in td.iterdir():
            if not bmp.is_file() or bmp.suffix.lower() != ".bmp":
                continue
            rp = bmp.resolve()
            if rp in seen:
                continue
            seen.add(rp)
            try:
                # Read through memory: Pillow maps BMP files, and Windows then refuses to overwrite them
                im = Image.open(io.BytesIO(bmp.read_bytes()))
                w, h = im.size
                needs_fix = (w > 512 or h > 512 or (w * h) > 262144 or im.mode != "P" or (w % 4 != 0))
                if not needs_fix:
                    continue
                is_masked = bmp.name.startswith("{") or bool((tex_flags or {}).get(bmp.name.lower(), 0) & STUDIO_NF_MASKED)
                scale = min(512.0 / max(1, w), 512.0 / max(1, h), 1.0)
                nw = max(8, min(512, int(round(w * scale / 8.0)) * 8))
                nh = max(8, min(512, int(round(h * scale / 8.0)) * 8))

                if is_masked and im.mode == "P":
                    idx_arr = np.asarray(im, dtype=np.uint8)
                    mask_255 = (idx_arr == 255)
                    rgb_im = im.convert("RGB").resize((nw, nh), Image.Resampling.LANCZOS)
                    mask_im = Image.fromarray((mask_255.astype(np.uint8) * 255), mode="L").resize((nw, nh), Image.Resampling.NEAREST)
                    m_bool = np.asarray(mask_im) >= 128
                    q = rgb_im.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
                    q_idx = np.asarray(q, dtype=np.uint8).copy()
                    q_idx[m_bool] = 255
                    pal = list(q.getpalette() or [0] * 768)[:768]
                    if len(pal) < 768:
                        pal.extend([0] * (768 - len(pal)))
                    pal[255 * 3 : 255 * 3 + 3] = [0, 0, 255]
                    out_im = Image.fromarray(q_idx, mode="P")
                    out_im.putpalette(pal)
                else:
                    rgb_im = im.convert("RGB")
                    if (nw, nh) != (w, h):
                        rgb_im = rgb_im.resize((nw, nh), Image.Resampling.LANCZOS)
                    out_im = rgb_im.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
                out_im.save(bmp, format="BMP")
                fixed += 1
            except Exception:
                continue
    return fixed


def compile_qc(
    qc_path: str | Path,
    cwd: str | Path | None = None,
    extra_tex_flags: dict[str, int] | None = None,
    validate_output: bool = True,
    fallback_base_mdl: str | Path | None = None,
    copy_attachments: bool = False,
    copy_hitboxes: bool = False,
) -> dict[str, Any]:
    """
    Compile QC with classic Half-Life SDK studiomdl.exe:
      Stage 1: Direct studiomdl.exe compile + $texrendermode flag patch
      Stage 2: 1-sequence geom_only + binary render-data transplant (fixes 111-seq player models)
      Stage 3: Chunked submodel compile + binary assembly onto base_mdl (fixes 65+ texture / 8+ MB mega player packs!)
    """
    tools = discover_tools()
    studiomdl = tools.get("studiomdl")
    if not studiomdl or not Path(studiomdl).is_file():
        raise RuntimeError("Не найден компилятор studiomdl.exe.")

    qc = Path(qc_path).resolve()
    work_dir = Path(cwd).resolve() if cwd else qc.parent
    orig_qc_text = qc.read_text(encoding="latin-1", errors="replace")
    tex_flags = extract_texrendermode_flags(orig_qc_text)
    if extra_tex_flags:
        for k, v in extra_tex_flags.items():
            tex_flags[k.lower()] = tex_flags.get(k.lower(), 0) | int(v)

    _sanitize_bmps_for_studiomdl(work_dir, tex_flags)

    m_name = re.search(r'^\s*\$modelname\s+"([^"]+)"', orig_qc_text, re.IGNORECASE | re.MULTILINE)
    raw_out_rel = m_name.group(1) if m_name else (qc.stem + ".mdl")
    raw_norm = raw_out_rel.replace("\\", "/")
    raw_parts = [p for p in raw_norm.split("/") if p]
    escapes_work = (
        Path(raw_out_rel).is_absolute()
        or raw_norm.startswith("/")
        or any(p in ("..", ".") or ":" in p for p in raw_parts)
    )
    if not escapes_work:
        try:
            cand_out = (work_dir / raw_out_rel).resolve()
            if work_dir.resolve() not in cand_out.parents:
                escapes_work = True
        except OSError:
            escapes_work = True
    need_safe_mn = escapes_work or any(ord(ch) > 127 or ch in "?*<>|" for ch in raw_out_rel)
    safe_out_rel = safe_ascii_mdl_name(Path(raw_norm).name or (qc.stem + ".mdl")) if need_safe_mn else raw_out_rel

    compile_qc_path = qc
    temp_created = False
    if need_safe_mn or any(tok in orig_qc_text.lower() for tok in ("$texrendermode", "$externaltextures", "$ambientboost")):
        compile_qc_path = work_dir / "_sparta_goldsrc_clean.qc"
        clean_txt = sanitize_qc_for_goldsrc(orig_qc_text, modelname=safe_out_rel if need_safe_mn else None)
        compile_qc_path.write_bytes(clean_txt.replace("\r\n", "\n").encode("latin-1", errors="replace"))
        temp_created = True

    out_mdl = (work_dir / safe_out_rel).resolve()
    out_mdl.parent.mkdir(parents=True, exist_ok=True)
    # Keep the previous build aside: it may be the transplant base itself, and a failed build must not destroy it
    prev_mdl: Path | None = None
    if out_mdl.exists():
        prev_mdl = out_mdl.with_name(f"_sparta_prev_{out_mdl.name}")
        try:
            os.replace(out_mdl, prev_mdl)
            if fallback_base_mdl and Path(fallback_base_mdl).resolve() == out_mdl:
                fallback_base_mdl = prev_mdl
        except OSError:
            prev_mdl = None

    qc_arg = compile_qc_path.name if compile_qc_path.parent.resolve() == work_dir else str(compile_qc_path)
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            build_studiomdl_cmd(studiomdl, qc_arg),
            cwd=str(work_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
    finally:
        if temp_created and compile_qc_path.exists():
            try:
                compile_qc_path.unlink()
            except OSError:
                pass

    log = proc.stdout or ""
    ok = proc.returncode == 0 and out_mdl.is_file() and out_mdl.stat().st_size > 244

    # Stage 1b: If cwd has non-ASCII characters (e.g. Cyrillic username on English Windows/Wine)
    # and classic ANSI studiomdl.exe couldn't open files, retry inside a short pure-ASCII temp dir.
    if not ok and any(ord(ch) > 127 for ch in str(work_dir)):
        import tempfile as _tf
        ascii_root = Path(r"C:\Temp") if (os.name == "nt" and Path(r"C:\Temp").is_dir()) else None
        if ascii_root is None:
            cand_tmp = Path(_tf.gettempdir())
            if all(ord(ch) <= 127 for ch in str(cand_tmp)):
                ascii_root = cand_tmp
        if ascii_root is not None:
            stage_dir = Path(_tf.mkdtemp(prefix="sparta_cmp_", dir=str(ascii_root)))
            try:
                for item in work_dir.iterdir():
                    dst_item = stage_dir / item.name
                    if item.is_dir():
                        shutil.copytree(item, dst_item, dirs_exist_ok=True)
                    elif item.is_file():
                        shutil.copy2(item, dst_item)
                st_qc = stage_dir / "_sparta_ascii.qc"
                st_clean = sanitize_qc_for_goldsrc(orig_qc_text, modelname=safe_out_rel)
                st_qc.write_bytes(st_clean.replace("\r\n", "\n").encode("latin-1", errors="replace"))
                st_proc = subprocess.run(
                    build_studiomdl_cmd(studiomdl, st_qc.name),
                    cwd=str(stage_dir),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=creationflags,
                )
                st_mdl = stage_dir / safe_out_rel
                if st_proc.returncode == 0 and st_mdl.is_file() and st_mdl.stat().st_size > 244:
                    shutil.copy2(st_mdl, out_mdl)
                    ok = True
                    log += "\n[SPARTA PRO] Успешная компиляция через ASCII-буфер (кириллический путь).\n" + (st_proc.stdout or "")
            finally:
                shutil.rmtree(stage_dir, ignore_errors=True)

    # Stage 2: 1-sequence geom_only + binary render-data transplant (111-sequence player models)
    used_transplant = False
    if not ok and fallback_base_mdl and Path(fallback_base_mdl).is_file():
        clean_lines = sanitize_qc_for_goldsrc(orig_qc_text, modelname="_geom_only_tmp.mdl").splitlines()
        geom_lines: list[str] = []
        for ln in clean_lines:
            if ln.strip().lower().startswith("$sequence"):
                break
            geom_lines.append(ln)
        geom_lines.extend(_extract_first_sequence_block(clean_lines))

        geom_qc = work_dir / "_sparta_geom_only.qc"
        geom_qc.write_bytes(("\n".join(geom_lines) + "\n").replace("\r\n", "\n").encode("latin-1", errors="replace"))
        geom_mdl = (work_dir / "_geom_only_tmp.mdl").resolve()
        try:
            proc2 = subprocess.run(
                build_studiomdl_cmd(studiomdl, geom_qc.name),
                cwd=str(work_dir),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
            )
            if proc2.returncode == 0 and geom_mdl.is_file() and geom_mdl.stat().st_size > 244:
                transplant_compiled_render_data(
                    fallback_base_mdl, geom_mdl, out_mdl,
                    extra_tex_flags=tex_flags,
                    copy_attachments=copy_attachments,
                    copy_hitboxes=copy_hitboxes,
                    smd_node_map=_read_smd_node_map_from_dir(work_dir),
                )
                ok = True
                used_transplant = True
                log += "\n[SPARTA PRO] Классический studiomdl.exe переполнился на 111+ анимациях — применён безопасный бинарный перенос геометрии/текстур с сохранением 100% оригинальных анимаций и хитбоксов CS 1.6!\n"
            elif not studiomdl_error_line(log):
                log += "\n" + (proc2.stdout or "")  # stage 1 crashed silently, this output names the cause
        finally:
            geom_qc.unlink(missing_ok=True)
            geom_mdl.unlink(missing_ok=True)

    # Stage 3: Chunked submodel compile + binary assembly (for 65+ texture / 8+ MB mega player packs!)
    if not ok and fallback_base_mdl and Path(fallback_base_mdl).is_file():
        c_ok, c_msg = _compile_chunked_to_base(
            orig_qc_text, work_dir, studiomdl, fallback_base_mdl, out_mdl,
            extra_tex_flags=tex_flags,
            copy_attachments=copy_attachments,
            copy_hitboxes=copy_hitboxes,
        )
        log += "\n" + c_msg + "\n"
        if c_ok and out_mdl.is_file() and out_mdl.stat().st_size > 244:
            ok = True
            used_transplant = True

    # Re-apply $texrendermode flags into compiled binary (when standard compile succeeded)
    if ok and tex_flags and not used_transplant:
        try:
            from sparta_studio.core.mdl_v10 import parse_mdl, patch_mdl_binary
            compiled_mdl = parse_mdl(out_mdl, decode_animations=False)
            upd = {}
            for tex in compiled_mdl.textures:
                bits = tex_flags.get(tex.name.lower(), 0)
                if bits:
                    upd[tex.index] = {"flags": tex.flags | bits}
            if upd:
                patch_mdl_binary(compiled_mdl, out_mdl, upd, create_backup=False)
        except Exception:
            pass

    validation = None
    if ok and validate_output:
        from sparta_studio.core.validator import validate_file_path
        validation = validate_file_path(out_mdl, "steam_cs16")

    if prev_mdl is not None:
        try:
            if ok:
                prev_mdl.unlink()
            else:
                os.replace(prev_mdl, out_mdl)
        except OSError:
            pass
    if not ok:
        write_error_log(f"studiomdl: {qc.name}", log[-6000:])

    return {
        "ok": ok,
        "returncode": 0 if ok else proc.returncode,
        "mdl_path": str(out_mdl) if ok and out_mdl.is_file() else None,
        "mdl_size": out_mdl.stat().st_size if ok and out_mdl.is_file() else 0,
        "log": log,
        "hint": "" if ok else explain_studiomdl_error_ru(log),
        "validation": validation,
        "used_transplant": used_transplant,
    }


# ---------------------------------------------------------------------------
# Visual QC Project Builders: Add Sub-models (pev_body / $bodygroup) & Skins (pev_skin / $texturegroup)
# ---------------------------------------------------------------------------

def _resolve_qc_texture_dir(qc_path: Path, qc_text: str) -> Path:
    m = re.search(r'^\s*\$cdtexture\s+"([^"]+)"', qc_text, re.IGNORECASE | re.MULTILINE)
    if m:
        rel = m.group(1).strip().replace("\\", "/")
        cand = (qc_path.parent / rel).resolve()
        cand.mkdir(parents=True, exist_ok=True)
        return cand
    td = qc_path.parent / "textures"
    return td if td.is_dir() else qc_path.parent


def list_qc_bodygroups_and_skins(qc_text: str, qc_dir: str | Path | None = None) -> dict[str, Any]:
    """Inspect a .qc file for $body / $bodygroup (pev_body), $texturegroup (pev_skin), and available .bmp textures."""
    bodygroups: list[dict[str, Any]] = []
    lines = qc_text.splitlines()
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        m_b = re.match(r'^\$body\s+"?([^"\s]+)"?\s+"([^"]+)"', s, re.IGNORECASE)
        if m_b:
            bodygroups.append({"name": m_b.group(1), "kind": "body", "items": [m_b.group(2)]})
            i += 1
            continue
        m_bg = re.match(r'^\$bodygroup\s+"?([^"\s{]+)"?', s, re.IGNORECASE)
        if m_bg:
            bg_name = m_bg.group(1)
            items: list[str] = []
            depth = s.count("{") - s.count("}")
            i += 1
            while i < len(lines):
                ln = lines[i].strip()
                depth += ln.count("{") - ln.count("}")
                m_st = re.match(r'^studio\s+"([^"]+)"', ln, re.IGNORECASE)
                if m_st:
                    items.append(m_st.group(1))
                elif ln.lower() == "blank":
                    items.append("blank")
                i += 1
                if depth <= 0:
                    break
            bodygroups.append({"name": bg_name, "kind": "bodygroup", "items": items})
            continue
        i += 1

    skin_rows: list[list[str]] = []
    m_tg = re.search(r'\$texturegroup\s+\S+\s*\{(.*?)\n\}', qc_text, re.IGNORECASE | re.DOTALL)
    if m_tg:
        for m_row in re.finditer(r'\{([^{}]+)\}', m_tg.group(1)):
            row_texs = re.findall(r'"([^"]+)"', m_row.group(1))
            if row_texs:
                skin_rows.append(row_texs)

    bmps: list[str] = []
    if qc_dir:
        qdir = Path(qc_dir)
        for td in (qdir / "textures", qdir):
            if td.is_dir():
                for b in sorted(td.glob("*.bmp")):
                    if b.name not in bmps:
                        bmps.append(b.name)

    return {
        "bodygroups": bodygroups,
        "skin_rows": skin_rows,
        "num_submodels": sum(len(bg["items"]) for bg in bodygroups),
        "num_skins": max(1, len(skin_rows)),
        "textures": bmps,
    }


def add_submodel_to_qc_folder(
    qc_path: str | Path,
    source_file: str | Path | None = None,
    bodygroup_name: str = "studio",
    add_blank: bool = False,
) -> dict[str, Any]:
    """
    Add a new sub-model (pev_body) from an .smd or .mdl file (or 'blank') directly into a decompiled QC project.
    Automatically upgrades $body -> $bodygroup if needed, copies SMD & textures safely, and writes updated .qc.
    """
    qc = Path(qc_path).resolve()
    if not qc.is_file():
        raise FileNotFoundError(f"QC файл не найден: {qc}")
    qc_text = qc.read_text(encoding="latin-1", errors="replace")
    tex_dir = _resolve_qc_texture_dir(qc, qc_text)
    bg_name = re.sub(r'[^A-Za-z0-9_\-]', '_', (bodygroup_name or "studio").strip()) or "studio"

    entry_line = "blank"
    copied_textures: list[str] = []
    stem_added = "blank"

    if not add_blank:
        if not source_file or not Path(source_file).is_file():
            raise FileNotFoundError("Выберите исходный .smd или .mdl файл для добавления суб-модели.")
        src = Path(source_file).resolve()
        safe_base = re.sub(r"[^A-Za-z0-9_\-]", "_", src.stem).strip("_") or "sub"
        # Pick unique SMD filename in QC folder
        cand_stem = safe_base
        idx = 1
        while (qc.parent / f"{cand_stem}.smd").exists():
            cand_stem = f"{safe_base}_{idx}"
            idx += 1
        dst_smd = qc.parent / f"{cand_stem}.smd"

        if src.suffix.lower() == ".mdl":
            import tempfile
            with tempfile.TemporaryDirectory(prefix="sparta_addsub_") as td:
                dec = decompile_mdl(src, Path(td) / "dec")
                refs = parse_qc_reference_smds(dec["qc_path"])
                ref_smd_p = next((r["smd_path"] for r in refs if r["smd_path"] and r["smd_path"].is_file()), None)
                if not ref_smd_p:
                    raise RuntimeError(f"В модели {src.name} не найден reference SMD.")
                smd_data = parse_smd(ref_smd_p)
                src_tex_dir = dec["out_dir"] / "textures"
                if not src_tex_dir.is_dir():
                    src_tex_dir = dec["out_dir"]
                # Copy referenced BMPs with safe unique prefix if a different texture with same name already exists
                mat_remap: dict[str, str] = {}
                for tri in smd_data.triangles:
                    ml = tri.material.lower()
                    if ml in mat_remap:
                        tri.material = mat_remap[ml]
                        continue
                    src_bmp = next((p for p in src_tex_dir.glob("*.bmp") if p.name.lower() == ml), None)
                    if src_bmp and src_bmp.is_file():
                        target_name = src_bmp.name
                        dst_bmp = tex_dir / target_name
                        if dst_bmp.exists() and dst_bmp.read_bytes() != src_bmp.read_bytes():
                            pref = "{" if target_name.startswith("{") else ""
                            core_n = target_name[1:] if pref else target_name
                            target_name = f"{pref}{cand_stem[:10]}_{core_n}"
                            dst_bmp = tex_dir / target_name
                        if not dst_bmp.exists():
                            shutil.copy2(src_bmp, dst_bmp)
                            copied_textures.append(target_name)
                        mat_remap[ml] = target_name
                        tri.material = target_name
                    else:
                        mat_remap[ml] = tri.material
                write_smd(dst_smd, smd_data)
        else:
            # Direct .smd copy + copy sibling .bmp textures if present
            shutil.copy2(src, dst_smd)
            smd_data = parse_smd(dst_smd)
            needed = {t.material.lower() for t in smd_data.triangles}
            for search_d in (src.parent / "textures", src.parent):
                if not search_d.is_dir():
                    continue
                for b in search_d.glob("*.bmp"):
                    if b.name.lower() in needed and not (tex_dir / b.name).exists():
                        shutil.copy2(b, tex_dir / b.name)
                        copied_textures.append(b.name)

        stem_added = cand_stem
        entry_line = f'studio "{cand_stem}"'

    # Patch QC text: update existing $bodygroup, upgrade existing $body, or append new $bodygroup
    lines = qc_text.splitlines()
    out_lines: list[str] = []
    inserted = False
    i = 0
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        m_bg = re.match(r'^\$bodygroup\s+"?([^"\s{]+)"?', s, re.IGNORECASE)
        if not inserted and m_bg and m_bg.group(1).lower() == bg_name.lower():
            out_lines.append(ln)
            depth = s.count("{") - s.count("}")
            i += 1
            while i < len(lines):
                cur = lines[i]
                next_depth = depth + cur.count("{") - cur.count("}")
                if next_depth <= 0 and "}" in cur:
                    out_lines.append(f"\t{entry_line}")
                    out_lines.append(cur)
                    inserted = True
                    i += 1
                    break
                out_lines.append(cur)
                depth = next_depth
                i += 1
            continue

        m_b = re.match(r'^\$body\s+"?([^"\s]+)"?\s+"([^"]+)"', s, re.IGNORECASE)
        if not inserted and m_b and m_b.group(1).lower() == bg_name.lower():
            out_lines.append(f'$bodygroup "{m_b.group(1)}"')
            out_lines.append("{")
            out_lines.append(f'\tstudio "{m_b.group(2)}"')
            out_lines.append(f"\t{entry_line}")
            out_lines.append("}")
            inserted = True
            i += 1
            continue

        out_lines.append(ln)
        i += 1

    if not inserted:
        # Insert new $bodygroup right before the first $sequence (or at end)
        block = [f'$bodygroup "{bg_name}"', "{", f"\t{entry_line}", "}"]
        seq_pos = next((idx_l for idx_l, l in enumerate(out_lines) if l.strip().lower().startswith("$sequence")), len(out_lines))
        out_lines[seq_pos:seq_pos] = block

    new_qc = "\n".join(out_lines) + "\n"
    qc.write_bytes(new_qc.replace("\r\n", "\n").encode("latin-1", errors="replace"))
    info = list_qc_bodygroups_and_skins(new_qc, qc.parent)
    return {
        "qc_text": new_qc,
        "bodygroup": bg_name,
        "submodel_stem": stem_added,
        "copied_textures": copied_textures,
        "info": info,
    }


def add_skin_family_to_qc_folder(
    qc_path: str | Path,
    base_texture_name: str,
    new_image_path: str | Path,
) -> dict[str, Any]:
    """
    Add a new skin family (pev_skin / $texturegroup skinfamilies) into a decompiled QC project.
    Accepts BMP/PNG/TGA/JPG/WebP, matches base texture size, quantizes to 8-bit 256-color GoldSrc BMP,
    saves into the QC $cdtexture folder, and updates $texturegroup skinfamilies in .qc.
    """
    from PIL import Image
    import numpy as np
    from sparta_studio.core.team_recolor import quantize_to_goldsrc

    qc = Path(qc_path).resolve()
    if not qc.is_file():
        raise FileNotFoundError(f"QC файл не найден: {qc}")
    src_img_p = Path(new_image_path).resolve()
    if not src_img_p.is_file():
        raise FileNotFoundError(f"Файл текстуры не найден: {src_img_p}")

    qc_text = qc.read_text(encoding="latin-1", errors="replace")
    tex_dir = _resolve_qc_texture_dir(qc, qc_text)
    base_name = Path(base_texture_name).name
    base_bmp = next((p for p in tex_dir.glob("*.bmp") if p.name.lower() == base_name.lower()), None)
    if base_bmp is None:
        base_bmp = next((p for p in qc.parent.glob("*.bmp") if p.name.lower() == base_name.lower()), None)

    is_masked = base_name.startswith("{")
    with Image.open(src_img_p) as im_raw:
        im = im_raw.convert("RGBA")
    if base_bmp is not None and base_bmp.is_file():
        with Image.open(base_bmp) as bm_im:
            tw, th = bm_im.size
        base_name = base_bmp.name  # preserve exact casing
    else:
        scale = min(512.0 / max(1, im.width), 512.0 / max(1, im.height), 1.0)
        tw = max(8, min(512, int(round(im.width * scale / 8.0)) * 8))
        th = max(8, min(512, int(round(im.height * scale / 8.0)) * 8))

    if im.size != (tw, th):
        im = im.resize((tw, th), Image.Resampling.LANCZOS)

    arr = np.asarray(im, dtype=np.uint8)
    alpha_m = (arr[..., 3] < 128) if is_masked else None
    idx_b, pal_b, _ = quantize_to_goldsrc(arr[..., :3], masked=is_masked, alpha_mask=alpha_m, dither=False)
    pal_img = Image.frombytes("P", (tw, th), idx_b)
    pal_img.putpalette(list(pal_b))

    safe_stem = re.sub(r"[^A-Za-z0-9_\-]", "_", src_img_p.stem).strip("_") or "skin"
    pref = "{" if is_masked else ""
    new_name = f"{pref}{safe_stem}.bmp"
    n_idx = 1
    while (tex_dir / new_name).exists() or new_name.lower() == base_name.lower():
        new_name = f"{pref}{safe_stem}_{n_idx}.bmp"
        n_idx += 1
    pal_img.save(tex_dir / new_name, format="BMP")

    # Update or create $texturegroup skinfamilies block in QC
    m_tg = re.search(r'(\$texturegroup\s+\S+\s*\{)(.*?)(\n\})', qc_text, re.IGNORECASE | re.DOTALL)
    if m_tg:
        rows: list[list[str]] = []
        for m_row in re.finditer(r'\{([^{}]+)\}', m_tg.group(2)):
            r_items = re.findall(r'"([^"]+)"', m_row.group(1))
            if r_items:
                rows.append(r_items)
        if not rows:
            rows = [[base_name]]
        col_idx = next((ci for ci, tn in enumerate(rows[0]) if tn.lower() == base_name.lower()), -1)
        if col_idx < 0:
            for r in rows:
                r.append(base_name)
            col_idx = len(rows[0]) - 1
        new_row = list(rows[0])
        new_row[col_idx] = new_name
        rows.append(new_row)
        rendered_rows = "\n".join("\t{ " + " ".join(f'"{t}"' for t in r) + " }" for r in rows)
        tg_block = f"$texturegroup skinfamilies\n{{\n{rendered_rows}\n}}"
        new_qc = qc_text[: m_tg.start()] + tg_block + qc_text[m_tg.end() :]
        skin_idx = len(rows) - 1
    else:
        tg_block = (
            "$texturegroup skinfamilies\n"
            "{\n"
            f'\t{{ "{base_name}" }}\n'
            f'\t{{ "{new_name}" }}\n'
            "}\n"
        )
        lines = qc_text.splitlines()
        seq_pos = next((idx_l for idx_l, l in enumerate(lines) if l.strip().lower().startswith("$sequence")), len(lines))
        lines[seq_pos:seq_pos] = tg_block.splitlines()
        new_qc = "\n".join(lines) + "\n"
        skin_idx = 1

    qc.write_bytes(new_qc.replace("\r\n", "\n").encode("latin-1", errors="replace"))
    info = list_qc_bodygroups_and_skins(new_qc, qc.parent)
    return {
        "qc_text": new_qc,
        "new_bmp": new_name,
        "skin_index": skin_idx,
        "info": info,
    }
