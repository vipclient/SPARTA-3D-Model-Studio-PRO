"""v1.3.0 CS 1.6 Production Tools:
1. Player Mannequin Accessory Baker (Hats, Wings, Backpacks, p_ Weapons -> MOVETYPE_FOLLOW GoldSrc MDL)
2. Sequence Events & Sound Editor (event 5004/5001/5011 CRUD, WAV playback, standard CS 1.6 sound replacer)
3. First-Person Viewmodel Master ($origin baking + True Left/Right Hand LH<->RH Mirroring)
"""

from __future__ import annotations

import math
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from sparta_studio.app_info import discover_tools
from sparta_studio.core.geometry_ops import transform_smd
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.merger import _TextureVault, _apply_tex_map, _collect_model_triangles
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
# 1. Player Mannequin Reference Discovery & Accessory Baker (Hats / Wings / p_)
# ---------------------------------------------------------------------------

MANNEQUIN_BONE_PRESETS: list[tuple[str, str]] = [
    ("Bip01 Head", "Голова (шапки, шлемы, маски, нимбы)"),
    ("Bip01 Spine2", "Спина / Грудь (крылья, рюкзаки, плащи)"),
    ("Bip01 R Hand", "Правая рука (p_-оружие, щит, предмет)"),
    ("Bip01 L Hand", "Левая рука (щит, левое оружие)"),
    ("Bip01 Pelvis", "Пояс / Таз (хвосты, ауры, питомцы)"),
]


def find_reference_player_models() -> list[Path]:
    """Find installed Steam CS 1.6 player models for live accessory fitting."""
    out: list[Path] = []
    cs_m = discover_tools().get("cs16_models")
    if cs_m:
        pdir = Path(cs_m) / "player"
        if pdir.is_dir():
            for name in ("sas", "leet", "urban", "arctic", "gign", "gsg9", "guerilla", "terror"):
                cand = pdir / name / f"{name}.mdl"
                if cand.is_file():
                    out.append(cand)
    return out


def bake_accessory_on_player_bone(
    accessory_mdl: str | Path,
    target_bone_name: str,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    offset_xyz: list[float] | None = None,
    rotate_deg: list[float] | None = None,
    scale: float = 1.0,
) -> dict[str, Any]:
    """
    Bake a hat, wings, mask, backpack, or p_ weapon into a clean GoldSrc MOVETYPE_FOLLOW MDL
    bound to target_bone_name (e.g. 'Bip01 Head', 'Bip01 Spine2', 'Bip01 R Hand') with exact
    live-fitted offset, rotation, and scale!
    """
    src = Path(accessory_mdl).resolve()
    work = Path(work_dir).resolve()
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    dec = decompile_mdl(src, work / "acc_dec")
    smd, _hands, obj_tris = _collect_model_triangles(dec)
    all_tris = smd.triangles if smd.triangles else obj_tris
    if not all_tris:
        raise RuntimeError(f"В модели '{src.name}' не найдено треугольников для привязки.")

    src_flags = extract_texrendermode_flags(dec["qc_path"].read_text(encoding="latin-1", errors="replace"))

    bdir = work / "build"
    (bdir / "textures").mkdir(parents=True, exist_ok=True)
    vault = _TextureVault(bdir / "textures")
    tmap: dict[str, tuple[str, Any]] = {}
    out_flags: dict[str, int] = {}
    for t in all_tris:
        ml = t.material.lower()
        if ml not in tmap:
            new_n = vault.copy_dedup(dec["tex_dir"], t.material)
            tmap[ml] = (new_n, None)
            if ml in src_flags:
                out_flags[new_n.lower()] = src_flags[ml]

    bone_clean = (target_bone_name or "Bip01 Head").strip()
    nodes = [SmdNode(0, bone_clean, -1)]
    skel = ["time 0", "0 0.000000 0.000000 0.000000 0.000000 0.000000 0.000000"]

    # Bind every vertex cleanly to bone 0 (the named CS 1.6 player bone for MOVETYPE_FOLLOW)
    rebound = [
        SmdTriangle(
            t.material,
            [SmdVertex(0, list(v.pos), list(v.norm), list(v.uv)) for v in t.verts],
        )
        for t in _apply_tex_map(all_tris, tmap)
    ]
    out_smd = SmdData(nodes, skel, rebound)

    tx, ty, tz = [float(x) for x in (offset_xyz or [0.0, 0.0, 0.0])[:3]]
    rx, ry, rz = [float(x) for x in (rotate_deg or [0.0, 0.0, 0.0])[:3]]
    sc = max(0.01, float(scale))

    # studiomdl.exe rotates SMD coordinates by +90 deg around Z into MDL space:
    #   p_mdl = Rz(+90) @ p_smd = (-y_smd, +x_smd, +z_smd)
    # Apply the exact same MDL-space TRS transform used in gl_viewport.py, then map back to SMD via Rz(-90):
    #   p_smd_new = Rz(-90) @ (R_mdl @ (sc * Rz(+90) @ p_smd) + t_mdl)
    import math as _m
    import numpy as _np

    cx, sx = _m.cos(_m.radians(rx)), _m.sin(_m.radians(rx))
    cy, sy = _m.cos(_m.radians(ry)), _m.sin(_m.radians(ry))
    cz, sz = _m.cos(_m.radians(rz)), _m.sin(_m.radians(rz))
    Rx = _np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]], dtype=_np.float64)
    Ry = _np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=_np.float64)
    Rz = _np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]], dtype=_np.float64)
    R_mdl = Rz @ Ry @ Rx
    t_mdl = _np.array([tx, ty, tz], dtype=_np.float64)
    R_p90 = _np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]], dtype=_np.float64)
    R_m90 = R_p90.T
    R_eff = R_m90 @ R_mdl @ R_p90
    t_eff = R_m90 @ t_mdl

    fitted_tris: list[SmdTriangle] = []
    for tri in out_smd.triangles:
        fverts: list[SmdVertex] = []
        for v in tri.verts:
            p_new = R_eff @ (_np.asarray(v.pos, dtype=_np.float64) * sc) + t_eff
            n_new = R_eff @ _np.asarray(v.norm, dtype=_np.float64)
            nl = float(_np.linalg.norm(n_new))
            if nl > 1e-8:
                n_new = n_new / nl
            fverts.append(SmdVertex(v.bone, p_new.tolist(), n_new.tolist(), list(v.uv)))
        fitted_tris.append(SmdTriangle(tri.material, fverts))
    out_smd = SmdData(out_smd.nodes, out_smd.skeleton_lines, fitted_tris)

    write_smd(bdir / "accessory.smd", out_smd)
    write_smd(bdir / "idle.smd", SmdData(nodes, skel, []))
    qc_p = bdir / "accessory.qc"
    qc_txt = "\n".join([
        '$modelname "accessory_baked.mdl"',
        '$cd "."',
        '$cdtexture "./textures/"',
        "$cliptotextures",
        "$scale 1.0",
        "",
        '$body "studio" "accessory"',
        "$flags 0",
        '$sequence "idle" "idle" fps 15 loop',
    ]) + "\n"
    qc_p.write_bytes(qc_txt.encode("latin-1", errors="replace"))

    comp = compile_qc(qc_p, cwd=bdir, extra_tex_flags=out_flags)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка компиляции аксессуара:\n{comp['hint']}\n{comp['log'][-1200:]}")
    shutil.copy2(comp["mdl_path"], out_t)
    return {
        "mdl_path": str(out_t),
        "mdl_size": out_t.stat().st_size,
        "bone": bone_clean,
        "triangles": len(out_smd.triangles),
        "validation": comp["validation"],
    }


# ---------------------------------------------------------------------------
# 2. Sequence Events & CS 1.6 WAV Sound Editor / Previewer
# ---------------------------------------------------------------------------

COMMON_CS16_EVENTS: list[tuple[int, str]] = [
    (5004, "Звук клиента (.wav из sound/)"),
    (5001, "Вспышка дула (Attachment #0, options: 1..30)"),
    (5011, "Вспышка дула (Attachment #1)"),
    (5021, "Вспышка дула (Attachment #2)"),
    (5031, "Вспышка дула (Attachment #3)"),
    (5008, "Выброс гильзы / эффект"),
    (1004, "Серверный звук (.wav)"),
    (1008, "Событие движка"),
]

_STANDARD_WEAPON_SOUNDS: dict[str, dict[str, str]] = {
    "ak47": {
        "clipout": "weapons/ak47_clipout.wav",
        "clipin": "weapons/ak47_clipin.wav",
        "bolt": "weapons/ak47_boltpull.wav",
        "draw": "weapons/ak47_boltpull.wav",
        "shoot": "weapons/ak47-1.wav",
    },
    "m4a1": {
        "clipout": "weapons/m4a1_clipout.wav",
        "clipin": "weapons/m4a1_clipin.wav",
        "bolt": "weapons/m4a1_boltpull.wav",
        "deploy": "weapons/m4a1_deploy.wav",
        "sil_on": "weapons/m4a1_silencer_on.wav",
        "sil_off": "weapons/m4a1_silencer_off.wav",
        "shoot": "weapons/m4a1_unsil-1.wav",
    },
    "awp": {
        "clipout": "weapons/awp_clipout.wav",
        "clipin": "weapons/awp_clipin.wav",
        "bolt": "weapons/boltup.wav",
        "deploy": "weapons/awp_deploy.wav",
        "shoot": "weapons/awp1.wav",
    },
    "deagle": {
        "clipout": "weapons/de_clipout.wav",
        "clipin": "weapons/de_clipin.wav",
        "deploy": "weapons/de_deploy.wav",
        "shoot": "weapons/deagle-1.wav",
    },
    "usp": {
        "clipout": "weapons/usp_clipout.wav",
        "clipin": "weapons/usp_clipin.wav",
        "bolt": "weapons/usp_slideback.wav",
        "shoot": "weapons/usp_unsil-1.wav",
    },
    "glock": {
        "clipout": "weapons/clipout1.wav",
        "clipin": "weapons/clipin1.wav",
        "bolt": "weapons/slideback1.wav",
        "shoot": "weapons/glock18-2.wav",
    },
    "knife": {
        "deploy": "weapons/knife_deploy1.wav",
        "slash": "weapons/knife_slash1.wav",
        "hit": "weapons/knife_hit1.wav",
        "stab": "weapons/knife_stab.wav",
    },
}


def find_cs16_sound_file(rel_sound: str, model_path: str | Path | None = None) -> Path | None:
    """Resolve a GoldSrc sound event path (e.g. 'weapons/ak47_clipout.wav') on disk."""
    clean = (rel_sound or "").strip().strip('"').replace("\\", "/").lstrip("/")
    if not clean:
        return None
    if clean.lower().startswith("sound/"):
        clean = clean[6:]

    search_roots: list[Path] = []
    if model_path:
        mp = Path(model_path).resolve()
        for parent in mp.parents:
            cand_s = parent / "sound"
            if cand_s.is_dir():
                search_roots.append(cand_s)
                break
    cs_m = discover_tools().get("cs16_models")
    if cs_m:
        cstrike = Path(cs_m).parent
        search_roots.append(cstrike / "sound")
        search_roots.append(cstrike.parent / "valve" / "sound")

    for r in search_roots:
        exact = r / clean
        if exact.is_file():
            return exact
        # Case-insensitive fallback (Linux & mixed-case packs)
        parent_d = (r / clean).parent
        if parent_d.is_dir():
            low = Path(clean).name.lower()
            for f in parent_d.iterdir():
                if f.is_file() and f.name.lower() == low:
                    return f
    return None


def play_wav_async(wav_path: str | Path) -> bool:
    """Play a WAV sound asynchronously (winsound on Windows, aplay/paplay on Linux)."""
    p = Path(wav_path)
    if not p.is_file():
        return False
    try:
        if os.name == "nt":
            import winsound
            winsound.PlaySound(str(p), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            return True
        player = shutil.which("paplay") or shutil.which("aplay") or shutil.which("afplay")
        if player:
            subprocess.Popen([player, str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    except Exception:
        return False
    return False


def map_event_to_standard_cs16_sound(event_opt: str, model_name: str = "") -> str:
    """Convert custom FastDL weapon WAV paths to built-in standard CS 1.6 sounds (saves FastDL precache!)."""
    low_opt = (event_opt or "").lower().replace("\\", "/")
    low_m = (model_name or "").lower()
    wpn_key = None
    for k in _STANDARD_WEAPON_SOUNDS:
        if k in low_opt or k in low_m:
            wpn_key = k
            break
    if not wpn_key:
        return event_opt
    tbl = _STANDARD_WEAPON_SOUNDS[wpn_key]
    for tok, std_key in (
        ("clipout", "clipout"), ("magout", "clipout"), ("out", "clipout"),
        ("clipin", "clipin"), ("magin", "clipin"), ("in", "clipin"),
        ("silencer_on", "sil_on"), ("sil_on", "sil_on"),
        ("silencer_off", "sil_off"), ("sil_off", "sil_off"),
        ("bolt", "bolt"), ("slide", "bolt"), ("pull", "bolt"), ("cock", "bolt"),
        ("deploy", "deploy"), ("draw", "draw"), ("slash", "slash"),
        ("stab", "stab"), ("hit", "hit"), ("fire", "shoot"), ("shoot", "shoot"),
    ):
        if tok in low_opt and std_key in tbl:
            return tbl[std_key]
    return next(iter(tbl.values()), event_opt)


def replace_sequence_events_in_mdl(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    seq_index: int,
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Replace all events in sequence #seq_index of a GoldSrc MDL with `events`
    (each item: {"event": int, "frame": int, "options": str}), preserving animations & textures.
    """
    src = Path(mdl_path).resolve()
    work = Path(work_dir).resolve()
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    dec = decompile_mdl(src, work / "ev_dec")
    qc_p: Path = dec["qc_path"]
    raw_qc = qc_p.read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)

    lines = raw_qc.splitlines()
    seq_ranges: list[tuple[int, int]] = []
    i = 0
    while i < len(lines):
        if lines[i].strip().lower().startswith("$sequence"):
            s0 = i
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
            seq_ranges.append((s0, i))
        else:
            i += 1

    if not (0 <= seq_index < len(seq_ranges)):
        raise IndexError(f"Анимация #{seq_index} не найдена в QC (всего {len(seq_ranges)}).")

    s0, s1 = seq_ranges[seq_index]
    block_lines = lines[s0:s1]

    # Strip existing { event ... } clauses from the sequence block cleanly
    cleaned_block: list[str] = []
    for bl in block_lines:
        stripped = re.sub(r'\{\s*event\s+[^}]*\}', "", bl, flags=re.IGNORECASE).rstrip()
        if stripped.strip() or bl.strip() in ("{", "}"):
            cleaned_block.append(stripped)

    ev_lines = []
    for ev in events:
        ev_id = int(ev.get("event", 5004))
        ev_fr = max(0, int(ev.get("frame", 0)))
        ev_opt = str(ev.get("options", "")).replace('"', "").strip()
        ev_lines.append(f'\t{{ event {ev_id} {ev_fr} "{ev_opt}" }}')

    # Ensure block has braces { ... } if we are inserting events
    block_text = "\n".join(cleaned_block)
    if ev_lines:
        if "{" in block_text and "}" in block_text:
            r_idx = block_text.rfind("}")
            block_text = block_text[:r_idx].rstrip() + "\n" + "\n".join(ev_lines) + "\n" + block_text[r_idx:]
        else:
            block_text = block_text.rstrip() + " {\n" + "\n".join(ev_lines) + "\n}"

    new_lines = lines[:s0] + block_text.splitlines() + lines[s1:]
    qc_p.write_bytes(
        sanitize_qc_for_goldsrc("\n".join(new_lines), modelname=out_t.name)
        .replace("\r\n", "\n")
        .encode("latin-1", errors="replace")
    )

    # Do NOT pass fallback_base_mdl here: Stage-2 transplant preserves old sequences/events from src!
    comp = compile_qc(qc_p, cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=None)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка компиляции событий анимации:\n{comp['hint']}\n{comp['log'][-1200:]}")
    shutil.copy2(comp["mdl_path"], out_t)
    return {
        "mdl_path": str(out_t),
        "mdl_size": out_t.stat().st_size,
        "seq_index": seq_index,
        "event_count": len(events),
        "validation": comp["validation"],
    }


# ---------------------------------------------------------------------------
# 3. Viewmodel Master: $origin Shift/Rotate & True Left/Right Hand Mirror
# ---------------------------------------------------------------------------

def _mirror_smd_x(smd: SmdData, flip_winding: bool = True) -> SmdData:
    """Mirror an SMD cleanly across X=0 (positions, normals, triangle winding, AND animation skeleton!)."""
    new_skel: list[str] = []
    for ln in smd.skeleton_lines:
        s = ln.strip()
        parts = s.split()
        if len(parts) >= 7 and parts[0].lstrip("-").isdigit():
            try:
                bid = int(parts[0])
                x, y, z = -float(parts[1]), float(parts[2]), float(parts[3])
                rx, ry, rz = float(parts[4]), -float(parts[5]), -float(parts[6])
                new_skel.append(f"{bid} {x:.6f} {y:.6f} {z:.6f} {rx:.6f} {ry:.6f} {rz:.6f}")
                continue
            except ValueError:
                pass
        new_skel.append(ln)

    new_tris: list[SmdTriangle] = []
    for tri in smd.triangles:
        mverts = [
            SmdVertex(
                bone=v.bone,
                pos=[-v.pos[0], v.pos[1], v.pos[2]],
                norm=[-v.norm[0], v.norm[1], v.norm[2]],
                uv=list(v.uv),
            )
            for v in tri.verts
        ]
        if flip_winding and len(mverts) == 3:
            mverts = [mverts[0], mverts[2], mverts[1]]
        new_tris.append(SmdTriangle(tri.material, mverts))
    return SmdData(smd.nodes, new_skel, new_tris)


def bake_viewmodel_origin_and_mirror(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    offset_xyz: list[float] | None = None,
    yaw_deg: float = 0.0,
    mirror_hand: bool = False,
) -> dict[str, Any]:
    """
    Apply first-person viewmodel offset ($origin X Y Z [yaw]) and/or true Left<->Right hand mirroring
    across ALL reference and animation SMDs while preserving every sequence, sound event, and texture flag!
    """
    src = Path(mdl_path).resolve()
    work = Path(work_dir).resolve()
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    dec = decompile_mdl(src, work / "vm_dec")
    qc_p: Path = dec["qc_path"]
    raw_qc = qc_p.read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)

    if mirror_hand:
        all_smds = list(dec["out_dir"].glob("*.smd"))
        if dec["anim_dir"] != dec["out_dir"]:
            all_smds.extend(dec["anim_dir"].glob("*.smd"))
        for sp in all_smds:
            smd = parse_smd(sp)
            write_smd(sp, _mirror_smd_x(smd, flip_winding=bool(smd.triangles)))
        # Also mirror $attachment X coordinates in QC
        mirrored_qc: list[str] = []
        for ln in raw_qc.splitlines():
            m_att = re.match(
                r'^(\s*\$attachment\s+\d+\s+"[^"]+"\s+)([-0-9.eE]+)(\s+[-0-9.eE]+\s+[-0-9.eE]+.*)$',
                ln,
                re.IGNORECASE,
            )
            if m_att:
                try:
                    nx = -float(m_att.group(2))
                    ln = f"{m_att.group(1)}{nx:.6f}{m_att.group(3)}"
                except ValueError:
                    pass
            mirrored_qc.append(ln)
        raw_qc = "\n".join(mirrored_qc) + "\n"

    ox, oy, oz = [float(v) for v in (offset_xyz or [0.0, 0.0, 0.0])[:3]]
    yaw = float(yaw_deg)
    if abs(ox) > 1e-4 or abs(oy) > 1e-4 or abs(oz) > 1e-4 or abs(yaw) > 1e-3:
        # GoldSrc studiomdl rotates SMD by -90 deg around Z into MDL space:
        #   dX_mdl = +qc_y, dY_mdl = -qc_x, dZ_mdl = -qc_z
        # So writing $origin (-oy) (+ox) (-oz) shifts the compiled MDL by the exact
        # (+ox, +oy, +oz) shown in the 3D viewport live preview!
        lines = raw_qc.splitlines()
        out_lines: list[str] = []
        inserted = False
        orig_line = f"$origin {-oy:.4f} {ox:.4f} {-oz:.4f} {yaw:.2f}"
        for ln in lines:
            if not inserted and ln.strip().lower().startswith(("$body", "$bodygroup")):
                out_lines.append(orig_line)
                inserted = True
            out_lines.append(ln)
        if not inserted:
            out_lines.insert(0, orig_line)
        raw_qc = "\n".join(out_lines) + "\n"

    qc_p.write_bytes(
        sanitize_qc_for_goldsrc(raw_qc, modelname=out_t.name)
        .replace("\r\n", "\n")
        .encode("latin-1", errors="replace")
    )
    # Note: do NOT pass fallback_base_mdl when mirroring/origin-shifting animations, because we want
    # studiomdl.exe to compile the newly mirrored/shifted animation sequences directly!
    comp = compile_qc(qc_p, cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=None)
    if not comp["ok"] or not comp["mdl_path"]:
        # Fallback with base_mdl only if direct compile failed (e.g. 111-seq player)
        comp = compile_qc(qc_p, cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=src)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка перекомпиляции v_-модели:\n{comp['hint']}\n{comp['log'][-1200:]}")
    shutil.copy2(comp["mdl_path"], out_t)
    return {
        "mdl_path": str(out_t),
        "mdl_size": out_t.stat().st_size,
        "offset_xyz": [ox, oy, oz],
        "yaw_deg": yaw,
        "mirrored": mirror_hand,
        "validation": comp["validation"],
    }
