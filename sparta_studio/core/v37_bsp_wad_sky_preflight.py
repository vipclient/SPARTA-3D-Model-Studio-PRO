"""v3.7.0 Extra Power Engines (#1 WAD->BSP Embedder, #2 Skybox Studio, #3 Brand Spray Helper, #4 Pre-Flight Map Audit):
  1. Embed external .wad textures directly into .bsp LUMP_TEXTURES (`-nowadtextures` post-compile — eliminates
     `FATAL ERROR: Couldn't open *.wad` crashes without Hammer!) + Export all .bsp textures into a .wad archive.
  2. GoldSrc Skybox Studio: exact Valve edge-verified 6-face orientation (rt/ft/lf/bk/up/dn), 24-bit uncompressed
     bottom-left TGA writer (+ optional 8-bit BMP for Software mode), 360° equirectangular panorama converter,
     6 seamless procedural atmospheric skies, skybox inspector, 4x3 cross preview, and 1-click apply to .bsp + .res + FastDL .bz2.
  3. Brand Clan/Server Spray Canvas renderer + Read-Only protection helper for CS 1.6 tempdecal.wad.
  4. Pre-Flight Map Audit for an entire cstrike/maps/ folder (missing .wad / 6-face skybox / models / sprites / sound,
     Linux case-sensitivity check, spawns <32, 512 precache risk) + 1-click batch .res, mapcycle.txt & maps.ini generator.
"""

from __future__ import annotations

import bz2
import math
import os
import stat
import struct
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from sparta_studio.app_info import APP_VERSION, atomic_write_bytes, discover_tools
from sparta_studio.core.v30_bsp_studio import (
    BSP_VERSION_GOLDSRC,
    LUMP_ENTITIES,
    LUMP_TEXTURES,
    NUM_LUMPS,
    _image_to_bsp_miptex_bytes,
    parse_bsp_v30,
)
from sparta_studio.core.v34_bsp_advanced import (
    inspect_bsp_advanced,
    parse_bsp_entities,
    scan_bsp_dependencies,
    serialize_bsp_entities,
)
from sparta_studio.core.wad3 import WAD3_TYPE_MIPTEX, Wad3Entry, build_wad3, parse_wad3


# ===========================================================================
# #1: Embed External .wad Textures into .bsp (`-nowadtextures` Post-Compile)
# ===========================================================================

def _wad_entry_to_bsp_miptex_bytes(entry: Wad3Entry, target_name: str, target_w: int, target_h: int) -> bytes:
    """Pack a Wad3Entry into a GoldSrc BSP miptex record, preserving original 8-bit palette when sizes match."""
    if entry.width != target_w or entry.height != target_h:
        rgba = Image.fromarray(entry.to_rgba_array(), mode="RGBA")
        return _image_to_bsp_miptex_bytes(rgba, target_name, target_w, target_h)

    w, h = int(target_w), int(target_h)
    pil_p = entry.to_pil_indexed()
    pal_img = Image.new("P", (1, 1))
    pal_list = list(entry.palette[:768])
    if len(pal_list) < 768:
        pal_list.extend([0] * (768 - len(pal_list)))
    pal_img.putpalette(pal_list)

    mip0 = np.asarray(pil_p, dtype=np.uint8).tobytes()
    rgb_src = pil_p.convert("RGB")
    is_masked = target_name.startswith("{") or entry.is_masked
    mips = [mip0]
    for div in (2, 4, 8):
        mw, mh = max(1, w // div), max(1, h // div)
        if is_masked:
            sub = pil_p.resize((mw, mh), Image.Resampling.NEAREST)
        else:
            sub = rgb_src.resize((mw, mh), Image.Resampling.BILINEAR).quantize(palette=pal_img, dither=Image.Dither.NONE)
        mips.append(np.asarray(sub, dtype=np.uint8).tobytes())

    off0 = 40
    off1 = off0 + len(mips[0])
    off2 = off1 + len(mips[1])
    off3 = off2 + len(mips[2])

    nm_b = target_name.encode("latin-1", errors="ignore")[:15]
    nm_16 = nm_b + b"\x00" * (16 - len(nm_b))
    out = bytearray()
    out.extend(struct.pack("<16s6I", nm_16, w, h, off0, off1, off2, off3))
    for m in mips:
        out.extend(m)
    out.extend(struct.pack("<H", 256))
    out.extend(bytes(pal_list[:768]))
    out.extend(b"\x00\x00")
    while len(out) % 4 != 0:
        out.append(0)
    return bytes(out)


def _discover_wad_lookup(
    bsp_path: Path,
    wad_names: list[str],
    extra_wad_dirs: list[str | Path] | None = None,
) -> tuple[dict[str, tuple[Wad3Entry, str]], list[str]]:
    """Locate .wad archives in priority order (explicit -> map dir -> parent cstrike -> Steam cstrike/valve) and index all textures."""
    search_dirs: list[Path] = []
    if extra_wad_dirs:
        for d in extra_wad_dirs:
            p = Path(d).resolve()
            if p.is_file() and p.suffix.lower() == ".wad":
                search_dirs.append(p.parent)
            elif p.is_dir():
                search_dirs.append(p)
    search_dirs.extend([bsp_path.parent, bsp_path.parent.parent, bsp_path.parent.parent.parent / "valve"])
    tools = discover_tools()
    for key in ("cs16_dir", "hl1_dir", "valve_dir"):
        val = tools.get(key)
        if val and Path(val).is_dir():
            p_v = Path(val)
            search_dirs.append(p_v)
            if (p_v.parent / "valve").is_dir():
                search_dirs.append(p_v.parent / "valve")

    seen_wads: set[Path] = set()
    ordered_wads: list[Path] = []

    # Explicit single .wad paths first
    if extra_wad_dirs:
        for d in extra_wad_dirs:
            p = Path(d).resolve()
            if p.is_file() and p.suffix.lower() == ".wad" and p not in seen_wads:
                seen_wads.add(p)
                ordered_wads.append(p)

    # Named WADs referenced by worldspawn["wad"] first
    for wn in wad_names:
        base = Path(wn.replace("\\", "/")).name
        if not base:
            continue
        for sd in search_dirs:
            if not sd.is_dir():
                continue
            cand = sd / base
            if cand.is_file() and cand.resolve() not in seen_wads:
                seen_wads.add(cand.resolve())
                ordered_wads.append(cand.resolve())
                break
            # Case-insensitive fallback
            for wp in sd.glob("*.wad"):
                if wp.name.lower() == base.lower() and wp.resolve() not in seen_wads:
                    seen_wads.add(wp.resolve())
                    ordered_wads.append(wp.resolve())
                    break

    # Any additional .wad files in search_dirs as fallback
    for sd in search_dirs:
        if not sd.is_dir():
            continue
        for wp in sorted(sd.glob("*.wad")):
            r = wp.resolve()
            if r not in seen_wads:
                seen_wads.add(r)
                ordered_wads.append(r)

    lookup: dict[str, tuple[Wad3Entry, str]] = {}
    used_wads: list[str] = []
    for wp in ordered_wads:
        try:
            entries = parse_wad3(wp)
            used_wads.append(wp.name)
            for e in entries:
                k = e.name.strip().lower()
                if k and k not in lookup:
                    lookup[k] = (e, wp.name)
        except Exception:
            continue
    return lookup, used_wads


def inspect_bsp_external_wads(
    bsp_path: str | Path,
    extra_wad_dirs: list[str | Path] | None = None,
) -> dict[str, Any]:
    """Inspect a .bsp map for external (non-embedded) WAD textures and show which ones can be embedded right now."""
    src_p = Path(bsp_path).resolve()
    bsp = parse_bsp_v30(src_p, load_textures=False)
    ext_tex = [t for t in bsp.textures if not t.embedded and not t.name.startswith("unused_")]
    lookup, scanned_wads = _discover_wad_lookup(src_p, bsp.wad_names, extra_wad_dirs=extra_wad_dirs)

    found: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    for t in ext_tex:
        hit = lookup.get(t.name.lower())
        if hit is not None:
            found.append({"index": t.index, "name": t.name, "size": f"{t.width}x{t.height}", "source_wad": hit[1]})
        else:
            missing.append({"index": t.index, "name": t.name, "size": f"{t.width}x{t.height}"})

    return {
        "bsp_path": str(src_p),
        "map_name": src_p.stem,
        "total_textures": len(bsp.textures),
        "embedded_count": sum(1 for t in bsp.textures if t.embedded),
        "external_count": len(ext_tex),
        "wad_list": list(bsp.wad_names),
        "scanned_wads": scanned_wads,
        "resolvable_count": len(found),
        "missing_count": len(missing),
        "resolvable": found,
        "missing": missing,
        "is_standalone": len(ext_tex) == 0 and len(bsp.wad_names) == 0,
    }


def embed_external_wads_into_bsp(
    bsp_path: str | Path,
    out_bsp_path: str | Path,
    *,
    extra_wad_dirs: list[str | Path] | None = None,
    clear_wad_key: bool = True,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    Embed all resolvable external WAD textures directly into a GoldSrc .bsp's LUMP_TEXTURES
    (post-compile `-nowadtextures`) and clean the `wad` key in worldspawn!
    """
    src_p = Path(bsp_path).resolve()
    out_p = Path(out_bsp_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    bsp = parse_bsp_v30(src_p, load_textures=False)
    lookup, scanned_wads = _discover_wad_lookup(src_p, bsp.wad_names, extra_wad_dirs=extra_wad_dirs)

    data = bsp.raw_bytes
    tex_off, tex_len = bsp.lumps[LUMP_TEXTURES]
    num_tex = struct.unpack_from("<I", data, tex_off)[0]
    old_rels = [struct.unpack_from("<i", data, tex_off + 4 + i * 4)[0] for i in range(num_tex)]
    valid_offsets = sorted(set(r for r in old_rels if r >= 0))
    next_end = {ro: (valid_offsets[k + 1] if k + 1 < len(valid_offsets) else tex_len) for k, ro in enumerate(valid_offsets)}

    embedded_now: list[str] = []
    still_missing: list[str] = []
    records: list[bytes | None] = []

    for i in range(num_tex):
        ro = old_rels[i]
        t = bsp.textures[i] if i < len(bsp.textures) else None
        if ro < 0 or t is None:
            records.append(None)
            continue
        if not t.embedded:
            hit = lookup.get(t.name.lower())
            if hit is not None:
                rec = _wad_entry_to_bsp_miptex_bytes(hit[0], t.name, t.width, t.height)
                records.append(rec)
                embedded_now.append(f"{t.name} ({hit[1]})")
                continue
            still_missing.append(t.name)
        raw_rec = data[tex_off + ro : tex_off + next_end[ro]]
        if len(raw_rec) % 4 != 0:
            raw_rec = raw_rec + b"\x00" * (4 - (len(raw_rec) % 4))
        records.append(raw_rec)

    new_lump_tex = bytearray()
    new_lump_tex.extend(struct.pack("<I", num_tex))
    new_lump_tex.extend(b"\x00" * (num_tex * 4))
    for i, rec in enumerate(records):
        if rec is None:
            struct.pack_into("<i", new_lump_tex, 4 + i * 4, -1)
        else:
            while len(new_lump_tex) % 4 != 0:
                new_lump_tex.append(0)
            struct.pack_into("<i", new_lump_tex, 4 + i * 4, len(new_lump_tex))
            new_lump_tex.extend(rec)

    # Optionally remove `wad` key from worldspawn when no missing external textures remain (or forced)
    ent_bytes: bytes | None = None
    if clear_wad_key and len(still_missing) == 0:
        ents = parse_bsp_entities(bsp.entities_text)
        if ents:
            ents[0] = [(k, v) for (k, v) in ents[0] if k.lower() != "wad"]
            ser = serialize_bsp_entities(ents)
            ent_bytes = bytes(ser) if isinstance(ser, (bytes, bytearray)) else (str(ser).encode("latin-1", errors="ignore") + b"\x00")

    out_buf = bytearray(124)
    struct.pack_into("<i", out_buf, 0, BSP_VERSION_GOLDSRC)
    for li in range(NUM_LUMPS):
        while len(out_buf) % 4 != 0:
            out_buf.append(0)
        if li == LUMP_TEXTURES:
            l_bytes = bytes(new_lump_tex)
        elif li == LUMP_ENTITIES and ent_bytes is not None:
            l_bytes = ent_bytes
        else:
            lo, ll = bsp.lumps[li]
            l_bytes = data[lo : lo + ll] if ll > 0 else b""
        new_off = len(out_buf) if len(l_bytes) > 0 else 0
        out_buf.extend(l_bytes)
        struct.pack_into("<2i", out_buf, 4 + li * 8, new_off, len(l_bytes))

    atomic_write_bytes(out_p, bytes(out_buf), create_backup=create_backup)
    ver = parse_bsp_v30(out_p, load_textures=False)
    return {
        "ok": True,
        "bsp_path": str(out_p),
        "before_kb": round(src_p.stat().st_size / 1024.0, 1),
        "after_kb": round(out_p.stat().st_size / 1024.0, 1),
        "embedded_now_count": len(embedded_now),
        "still_missing_count": len(still_missing),
        "still_missing": still_missing,
        "wad_key_cleared": ent_bytes is not None,
        "final_embedded_count": sum(1 for t in ver.textures if t.embedded),
        "final_external_count": sum(1 for t in ver.textures if not t.embedded and not t.name.startswith("unused_")),
        "scanned_wads": scanned_wads,
    }


def export_bsp_textures_to_wad(
    bsp_path: str | Path,
    out_wad_path: str | Path,
    *,
    include_external_resolved: bool = True,
) -> dict[str, Any]:
    """Export all embedded (and optionally resolved) textures from a .bsp map into a clean WAD3 (.wad) archive."""
    src_p = Path(bsp_path).resolve()
    bsp = parse_bsp_v30(src_p, load_textures=True)
    entries: list[Wad3Entry] = []
    seen: set[str] = set()
    for t in bsp.textures:
        if t.rgba is None or t.name.startswith("unused_"):
            continue
        if not include_external_resolved and not t.embedded:
            continue
        k = t.name.lower()
        if k in seen:
            continue
        seen.add(k)
        im = Image.fromarray(t.rgba, mode="RGBA")
        # Keep exact 16-aligned dims and quantize cleanly
        from sparta_studio.core.wad3 import quantize_goldsrc_detailed
        nw = max(16, (t.width // 16) * 16)
        nh = max(16, (t.height // 16) * 16)
        q = quantize_goldsrc_detailed(im, masked=t.name.startswith("{"), target_size=(nw, nh))
        entries.append(Wad3Entry(
            name=t.name[:15],
            lump_type=WAD3_TYPE_MIPTEX,
            width=q["width"],
            height=q["height"],
            indices=q["indices"],
            palette=q["palette"],
        ))
    res = build_wad3(entries, out_wad_path)
    return {
        "wad_path": res["wad_path"],
        "textures_exported": res["count"],
        "size_kb": round(res["size"] / 1024.0, 1),
    }


# ===========================================================================
# #2: GoldSrc Skybox Studio (Valve-Verified 6-Face Orientation + 24-bit TGA)
# ===========================================================================

GOLDSRC_SKY_SUFFIXES: tuple[str, ...] = ("rt", "ft", "lf", "bk", "up", "dn")

SKYBOX_PRESETS: dict[str, dict[str, Any]] = {
    "sparta_night": {
        "name_ru": "Звёздная ночь + Луна (Ночной паблик)",
        "zenith": (8, 12, 28),
        "horizon": (26, 36, 62),
        "ground": (10, 12, 18),
        "sun_dir": (0.45, 0.55, 0.62),
        "sun_color": (225, 236, 255),
        "sun_radius": 0.055,
        "stars": 0.95,
        "cloud_tint": (38, 52, 82),
        "cloud_amount": 0.25,
        "aurora": False,
    },
    "sparta_sunset": {
        "name_ru": "Кроваво-золотой закат (Атмосферный)",
        "zenith": (24, 20, 56),
        "horizon": (235, 112, 52),
        "ground": (38, 22, 24),
        "sun_dir": (-0.25, 0.92, 0.16),
        "sun_color": (255, 228, 145),
        "sun_radius": 0.085,
        "stars": 0.12,
        "cloud_tint": (248, 140, 74),
        "cloud_amount": 0.48,
        "aurora": False,
    },
    "sparta_winter": {
        "name_ru": "Зимнее небо + Северное сияние (XMAS)",
        "zenith": (10, 24, 42),
        "horizon": (102, 138, 168),
        "ground": (68, 82, 98),
        "sun_dir": (0.6, -0.4, 0.55),
        "sun_color": (210, 242, 255),
        "sun_radius": 0.045,
        "stars": 0.65,
        "cloud_tint": (150, 182, 205),
        "cloud_amount": 0.35,
        "aurora": True,
    },
    "sparta_cyber": {
        "name_ru": "Киберпанк Неон (Фиолет + Циан)",
        "zenith": (12, 8, 34),
        "horizon": (128, 36, 148),
        "ground": (14, 10, 26),
        "sun_dir": (0.15, 0.92, 0.28),
        "sun_color": (56, 238, 255),
        "sun_radius": 0.09,
        "stars": 0.85,
        "cloud_tint": (56, 215, 248),
        "cloud_amount": 0.32,
        "aurora": True,
    },
    "sparta_desert": {
        "name_ru": "Пустынный полдень HD (Стиль Dust2)",
        "zenith": (46, 112, 198),
        "horizon": (222, 206, 174),
        "ground": (148, 128, 98),
        "sun_dir": (0.35, 0.62, 0.68),
        "sun_color": (255, 248, 218),
        "sun_radius": 0.07,
        "stars": 0.0,
        "cloud_tint": (248, 242, 228),
        "cloud_amount": 0.38,
        "aurora": False,
    },
    "sparta_halloween": {
        "name_ru": "Хэллоуин — Багровая луна и гроза",
        "zenith": (16, 6, 14),
        "horizon": (124, 24, 28),
        "ground": (18, 10, 12),
        "sun_dir": (-0.52, 0.68, 0.44),
        "sun_color": (255, 76, 54),
        "sun_radius": 0.095,
        "stars": 0.45,
        "cloud_tint": (158, 38, 42),
        "cloud_amount": 0.58,
        "aurora": False,
    },
}


def _face_ray_directions(suffix: str, size: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Exact Valve GoldSrc skybox ray directions (dx, dy, dz) normalized per pixel for (size x size) face.
    Verified pixel-edge-by-edge against Valve's stock CS 1.6 `des*.tga`:
      ring: rt.R -> ft.L -> ft.R -> lf.L -> lf.R -> bk.L -> bk.R -> rt.L
      up:   up.bot == rt.TOP, up.right_rev == ft.TOP, up.top_rev == lf.TOP, up.left == bk.TOP
      dn:   dn.top == rt.BOT, dn.right == ft.BOT, dn.bot_rev == lf.BOT, dn.left_rev == bk.BOT
    """
    lin = np.linspace(-1.0 + 1.0 / size, 1.0 - 1.0 / size, size, dtype=np.float32)
    u, v = np.meshgrid(lin, lin)  # u: left->right (-1..+1), v: top->bottom (-1..+1)
    ones = np.ones_like(u)

    if suffix == "rt":
        x, y, z = ones, u, -v
    elif suffix == "ft":
        x, y, z = -u, ones, -v
    elif suffix == "lf":
        x, y, z = -ones, -u, -v
    elif suffix == "bk":
        x, y, z = u, -ones, -v
    elif suffix == "up":
        x, y, z = v, u, ones
    elif suffix == "dn":
        x, y, z = -v, u, -ones
    else:
        raise ValueError(f"Unknown GoldSrc sky suffix: {suffix}")

    inv_n = 1.0 / np.sqrt(x * x + y * y + z * z)
    return x * inv_n, y * inv_n, z * inv_n


def write_goldsrc_tga_24(rgb_img: Image.Image, out_tga_path: str | Path) -> Path:
    """Write a strict Valve GoldSrc 24-bit Uncompressed Bottom-Left BGR TGA (type=2, bpp=24, desc=0x00)."""
    im = rgb_img.convert("RGB")
    w, h = im.size
    arr = np.asarray(im, dtype=np.uint8)
    # Bottom-left origin (flip vertically) + BGR channel order matching Valve stock des*.tga
    bgr_flipped = np.ascontiguousarray(arr[::-1, :, ::-1])
    hdr = struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, w, h, 24, 0x00)
    out_p = Path(out_tga_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(out_p, hdr + bgr_flipped.tobytes(), create_backup=False)
    return out_p


def _write_skybox_faces(
    faces_rgb: dict[str, Image.Image],
    sky_name: str,
    out_env_dir: str | Path,
    *,
    also_save_bmp: bool = False,
) -> dict[str, Any]:
    clean_sky = "".join(c for c in sky_name.lower().strip() if c.isalnum() or c in "_-")[:20] or "sparta_sky"
    env_dir = Path(out_env_dir).resolve()
    env_dir.mkdir(parents=True, exist_ok=True)
    tga_files: list[str] = []
    bmp_files: list[str] = []
    for suf in GOLDSRC_SKY_SUFFIXES:
        im = faces_rgb[suf]
        tga_p = write_goldsrc_tga_24(im, env_dir / f"{clean_sky}{suf}.tga")
        tga_files.append(str(tga_p))
        if also_save_bmp:
            bmp_p = env_dir / f"{clean_sky}{suf}.bmp"
            q = im.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
            q.save(bmp_p, format="BMP")
            bmp_files.append(str(bmp_p))
    return {
        "sky_name": clean_sky,
        "out_dir": str(env_dir),
        "tga_files": tga_files,
        "bmp_files": bmp_files,
        "faces": faces_rgb,
        "cross_preview": render_skybox_cross_preview(faces_rgb),
    }


def _procedural_sky_sample(dx: np.ndarray, dy: np.ndarray, dz: np.ndarray, cfg: dict[str, Any]) -> np.ndarray:
    """Evaluate a seamless 3D spherical sky color at unit ray directions (dx, dy, dz)."""
    zen = np.array(cfg["zenith"], dtype=np.float32)
    hor = np.array(cfg["horizon"], dtype=np.float32)
    gnd = np.array(cfg["ground"], dtype=np.float32)

    up_t = np.clip(dz, 0.0, 1.0) ** 0.58
    dn_t = np.clip(-dz, 0.0, 1.0) ** 0.55
    sky = hor * (1.0 - up_t[..., None]) + zen * up_t[..., None]
    col = np.where(dz[..., None] >= 0.0, sky, hor * (1.0 - dn_t[..., None]) + gnd * dn_t[..., None])

    # Seamless 3D trigonometric fBM clouds on the sphere (zero seam across all 12 cube edges!)
    camt = float(cfg.get("cloud_amount", 0.35))
    if camt > 0.01:
        p1 = np.sin(dx * 3.7 + dy * 2.1) * np.cos(dy * 3.3 - dz * 4.2)
        p2 = np.sin(dx * 7.4 - dy * 6.2 + dz * 3.1) * 0.5
        p3 = np.cos(dx * 13.1 + dy * 11.7 - dz * 5.8) * 0.25
        c_val = np.clip((p1 + p2 + p3) * 0.5 + 0.32, 0.0, 1.0) ** 1.6
        # Fade clouds near nadir & horizon
        c_mask = c_val * np.clip((dz + 0.05) * 3.0, 0.0, 1.0) * camt
        ctint = np.array(cfg["cloud_tint"], dtype=np.float32)
        col = col * (1.0 - c_mask[..., None]) + ctint * c_mask[..., None]

    # Aurora curtains (for winter / cyber)
    if cfg.get("aurora"):
        az = np.arctan2(dy, dx)
        wave = np.sin(az * 3.0 + dz * 4.0) * 0.5 + np.cos(az * 5.0 - dz * 6.0) * 0.5
        band = np.exp(-((dz - 0.36 - 0.09 * wave) ** 2) / 0.018) * np.clip(wave * 0.6 + 0.5, 0.0, 1.0)
        aur_col = np.array([50.0, 245.0, 180.0], dtype=np.float32) if cfg["zenith"][2] > 35 else np.array([40.0, 230.0, 255.0], dtype=np.float32)
        col = np.clip(col + aur_col * (band[..., None] * 0.52), 0.0, 255.0)

    # Stars (hashed seamlessly in 3D direction space)
    st_amt = float(cfg.get("stars", 0.0))
    if st_amt > 0.01:
        gx = np.floor((dx + 1.0) * 72.0)
        gy = np.floor((dy + 1.0) * 72.0)
        gz = np.floor((dz + 1.0) * 72.0)
        h = np.sin(gx * 12.9898 + gy * 78.233 + gz * 37.719) * 43758.5453
        h = h - np.floor(h)
        st = (h > (1.0 - 0.0085 * st_amt)).astype(np.float32) * np.clip(dz * 3.0, 0.0, 1.0)
        bright = 160.0 + 95.0 * ((h * 97.0) % 1.0)
        col = np.clip(col + st[..., None] * bright[..., None], 0.0, 255.0)

    # Sun / Moon disc + atmospheric halo
    sd = np.array(cfg["sun_dir"], dtype=np.float32)
    sd = sd / max(1e-6, float(np.linalg.norm(sd)))
    dot_s = np.clip(dx * sd[0] + dy * sd[1] + dz * sd[2], -1.0, 1.0)
    ang = np.arccos(dot_s)
    r_disc = float(cfg.get("sun_radius", 0.065))
    disc = np.clip(1.0 - (ang - r_disc * 0.72) / max(0.005, r_disc * 0.35), 0.0, 1.0)
    halo = np.exp(-((ang / max(0.05, r_disc * 4.2)) ** 2)) * 0.55
    scol = np.array(cfg["sun_color"], dtype=np.float32)
    col = np.clip(col * (1.0 - disc[..., None]) + scol * (disc[..., None] + halo[..., None]), 0.0, 255.0)

    return np.clip(np.round(col), 0, 255).astype(np.uint8)


def generate_procedural_skybox(
    preset_key: str,
    sky_name: str,
    out_env_dir: str | Path,
    *,
    face_size: int = 256,
    also_save_bmp: bool = False,
) -> dict[str, Any]:
    """Generate a seamless 6-face GoldSrc skybox directly from a built-in atmospheric preset."""
    cfg = SKYBOX_PRESETS.get(preset_key, SKYBOX_PRESETS["sparta_night"])
    sz = 512 if int(face_size) >= 512 else 256
    faces: dict[str, Image.Image] = {}
    for suf in GOLDSRC_SKY_SUFFIXES:
        dx, dy, dz = _face_ray_directions(suf, sz)
        rgb = _procedural_sky_sample(dx, dy, dz, cfg)
        faces[suf] = Image.fromarray(rgb, mode="RGB")
    return _write_skybox_faces(faces, sky_name or preset_key, out_env_dir, also_save_bmp=also_save_bmp)


def convert_panorama_to_skybox(
    panorama_path_or_img: str | Path | Image.Image,
    sky_name: str,
    out_env_dir: str | Path,
    *,
    face_size: int = 256,
    also_save_bmp: bool = False,
) -> dict[str, Any]:
    """Convert any 360° equirectangular panorama (or standard landscape photo) into 6 seamless GoldSrc skybox TGA faces."""
    im = panorama_path_or_img.convert("RGB") if isinstance(panorama_path_or_img, Image.Image) else Image.open(str(panorama_path_or_img)).convert("RGB")
    src = np.asarray(im, dtype=np.float32)
    sh, sw, _ = src.shape
    sz = 512 if int(face_size) >= 512 else 256

    faces: dict[str, Image.Image] = {}
    for suf in GOLDSRC_SKY_SUFFIXES:
        dx, dy, dz = _face_ray_directions(suf, sz)
        # Equirectangular mapping: lon in [-pi, pi] -> x in [0, sw), lat in [pi/2, -pi/2] -> y in [0, sh)
        lon = np.arctan2(dy, dx)
        lat = np.arcsin(np.clip(dz, -1.0, 1.0))
        fx = ((lon / (2.0 * math.pi) + 0.5) * sw) % sw
        fy = np.clip((0.5 - lat / math.pi) * (sh - 1), 0.0, sh - 1.001)

        x0 = np.floor(fx).astype(np.int32) % sw
        y0 = np.floor(fy).astype(np.int32)
        x1 = (x0 + 1) % sw
        y1 = np.minimum(y0 + 1, sh - 1)
        tx = (fx - np.floor(fx))[..., None]
        ty = (fy - np.floor(fy))[..., None]

        top = src[y0, x0] * (1.0 - tx) + src[y0, x1] * tx
        bot = src[y1, x0] * (1.0 - tx) + src[y1, x1] * tx
        rgb = np.clip(np.round(top * (1.0 - ty) + bot * ty), 0, 255).astype(np.uint8)
        faces[suf] = Image.fromarray(rgb, mode="RGB")

    return _write_skybox_faces(faces, sky_name, out_env_dir, also_save_bmp=also_save_bmp)


def inspect_skybox_dir(any_face_tga_path: str | Path) -> dict[str, Any]:
    """Inspect an existing GoldSrc skybox in gfx/env/ given any one of its 6 face files."""
    p = Path(any_face_tga_path).resolve()
    stem = p.stem.lower()
    sky_base = stem
    for suf in GOLDSRC_SKY_SUFFIXES:
        if stem.endswith(suf) and len(stem) > len(suf):
            sky_base = p.stem[:-2]
            break

    env_dir = p.parent
    faces: dict[str, Image.Image] = {}
    missing: list[str] = []
    warnings: list[str] = []

    for suf in GOLDSRC_SKY_SUFFIXES:
        cand = env_dir / f"{sky_base}{suf}.tga"
        if not cand.is_file():
            # Case-insensitive lookup
            matches = [f for f in env_dir.glob("*.tga") if f.name.lower() == f"{sky_base}{suf}.tga".lower()]
            cand = matches[0] if matches else cand
        if not cand.is_file():
            missing.append(f"{sky_base}{suf}.tga")
            continue
        raw = cand.read_bytes()[:18]
        if len(raw) >= 18:
            _, _, itype, _, _, _, _, _, w, h, bpp, _desc = struct.unpack("<BBBHHBHHHHBB", raw)
            if itype != 2:
                warnings.append(f"{cand.name}: RLE/сжатый TGA (type={itype}) — часть клиентов CS 1.6 не отобразит небо!")
            if bpp not in (24, 32):
                warnings.append(f"{cand.name}: {bpp}-bit TGA (требуется 24-bit или 32-bit TGA).")
            if w != h or w not in (256, 512):
                warnings.append(f"{cand.name}: нестандартный размер {w}×{h} (рекомендуется 256×256).")
        faces[suf] = Image.open(cand).convert("RGB")

    return {
        "sky_name": sky_base,
        "env_dir": str(env_dir),
        "found_count": len(faces),
        "missing": missing,
        "warnings": warnings,
        "ok": len(missing) == 0 and len(warnings) == 0,
        "faces": faces,
        "cross_preview": render_skybox_cross_preview(faces) if faces else None,
    }


def render_skybox_cross_preview(faces_rgb: dict[str, Image.Image], cell: int = 160) -> Image.Image:
    """Render an intuitive 4x3 unfolded cube-cross preview matching Valve's exact horizontal ring (rt->ft->lf->bk)."""
    canvas = Image.new("RGB", (cell * 4, cell * 3), (12, 16, 24))
    d = ImageDraw.Draw(canvas)
    # Place ring rt (0,1), ft (1,1), lf (2,1), bk (3,1) so adjacent vertical edges match seamlessly!
    # Rotate up/dn cleanly so their edge bordering `rt` sits cleanly above/below `rt` (col 0)
    layout: list[tuple[str, int, int, int]] = [
        ("up", 0, 0, 0),
        ("rt", 0, 1, 0),
        ("ft", 1, 1, 0),
        ("lf", 2, 1, 0),
        ("bk", 3, 1, 0),
        ("dn", 0, 2, 0),
    ]
    for suf, cx, cy, rot in layout:
        x0, y0 = cx * cell, cy * cell
        im = faces_rgb.get(suf)
        if im is not None:
            tile = im.resize((cell, cell), Image.Resampling.LANCZOS)
            if rot:
                tile = tile.rotate(rot)
            canvas.paste(tile, (x0, y0))
        else:
            d.rectangle([x0, y0, x0 + cell - 1, y0 + cell - 1], fill=(28, 18, 22), outline=(220, 70, 70))
        d.rectangle([x0 + 4, y0 + 4, x0 + 36, y0 + 22], fill=(10, 14, 22))
        d.text((x0 + 9, y0 + 6), suf.upper(), fill=(240, 186, 73))
    return canvas


def apply_skybox_to_bsp_and_fastdl(
    bsp_path: str | Path,
    out_bsp_path: str | Path,
    sky_name: str,
    sky_env_dir: str | Path,
    *,
    also_update_res: bool = True,
    also_build_fastdl_bz2: bool = True,
    create_backup: bool = True,
) -> dict[str, Any]:
    """Patch `skyname` in worldspawn of a .bsp map, install the 6 .tga files into sibling gfx/env/, update .res & .bz2."""
    src_bsp = Path(bsp_path).resolve()
    out_bsp = Path(out_bsp_path).resolve()
    out_bsp.parent.mkdir(parents=True, exist_ok=True)
    clean_sky = sky_name.strip()

    bsp = parse_bsp_v30(src_bsp, load_textures=False)
    ents = parse_bsp_entities(bsp.entities_text)
    if not ents:
        raise ValueError("В карте отсутствует LUMP_ENTITIES / worldspawn.")

    old_sky = ""
    updated = False
    new_ws: list[tuple[str, str]] = []
    for k, v in ents[0]:
        if k.lower() == "skyname":
            old_sky = v
            new_ws.append((k, clean_sky))
            updated = True
        else:
            new_ws.append((k, v))
    if not updated:
        new_ws.append(("skyname", clean_sky))
    ents[0] = new_ws

    ser = serialize_bsp_entities(ents)
    ent_bytes = bytes(ser) if isinstance(ser, (bytes, bytearray)) else (str(ser).encode("latin-1", errors="ignore") + b"\x00")

    data = bsp.raw_bytes
    out_buf = bytearray(124)
    struct.pack_into("<i", out_buf, 0, BSP_VERSION_GOLDSRC)
    for li in range(NUM_LUMPS):
        while len(out_buf) % 4 != 0:
            out_buf.append(0)
        if li == LUMP_ENTITIES:
            l_bytes = ent_bytes
        else:
            lo, ll = bsp.lumps[li]
            l_bytes = data[lo : lo + ll] if ll > 0 else b""
        new_off = len(out_buf) if len(l_bytes) > 0 else 0
        out_buf.extend(l_bytes)
        struct.pack_into("<2i", out_buf, 4 + li * 8, new_off, len(l_bytes))
    atomic_write_bytes(out_bsp, bytes(out_buf), create_backup=create_backup)

    # Copy 6 TGA files to cstrike_out/gfx/env/ (sibling to maps/)
    src_env = Path(sky_env_dir).resolve()
    cstrike_out = out_bsp.parent.parent if out_bsp.parent.name.lower() == "maps" else out_bsp.parent
    dst_env = cstrike_out / "gfx" / "env"
    dst_env.mkdir(parents=True, exist_ok=True)
    copied_tgas: list[Path] = []
    res_rel_lines: list[str] = []
    for suf in GOLDSRC_SKY_SUFFIXES:
        s_f = src_env / f"{clean_sky}{suf}.tga"
        if s_f.is_file():
            d_f = dst_env / f"{clean_sky}{suf}.tga"
            if s_f != d_f:
                d_f.write_bytes(s_f.read_bytes())
            copied_tgas.append(d_f)
            res_rel_lines.append(f"gfx/env/{clean_sky}{suf}.tga")

    res_path: Path | None = None
    if also_update_res and res_rel_lines:
        res_path = out_bsp.with_suffix(".res")
        existing: list[str] = []
        if res_path.is_file():
            existing = [ln.strip() for ln in res_path.read_text("latin-1", errors="ignore").splitlines() if ln.strip()]
        low_set = {ln.lower() for ln in existing}
        for rl in res_rel_lines:
            if rl.lower() not in low_set:
                existing.append(rl)
                low_set.add(rl.lower())
        res_path.write_text("\n".join(existing) + "\n", encoding="ascii", errors="ignore")

    bz2_count = 0
    if also_build_fastdl_bz2:
        fdl_root = cstrike_out / "fastdl_bz2"
        (fdl_root / "maps").mkdir(parents=True, exist_ok=True)
        (fdl_root / "gfx" / "env").mkdir(parents=True, exist_ok=True)
        for p_in, rel_sub in [(out_bsp, Path("maps") / out_bsp.name)] + [(t, Path("gfx/env") / t.name) for t in copied_tgas]:
            dst_bz = fdl_root / f"{rel_sub.as_posix().lower()}.bz2"
            dst_bz.parent.mkdir(parents=True, exist_ok=True)
            dst_bz.write_bytes(bz2.compress(p_in.read_bytes(), compresslevel=6))
            bz2_count += 1

    return {
        "bsp_path": str(out_bsp),
        "old_skyname": old_sky,
        "new_skyname": clean_sky,
        "tgas_installed": len(copied_tgas),
        "res_path": str(res_path) if res_path else None,
        "bz2_files_created": bz2_count,
    }


# ===========================================================================
# #3: Brand Spray Graphic Generator + Read-Only Helper (tempdecal.wad)
# ===========================================================================

def _load_spray_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in (r"C:\Windows\Fonts\impact.ttf", r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"):
        if Path(p).is_file():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def render_brand_spray_image(
    title: str,
    subtitle: str = "",
    style_key: str = "sparta_shield",
    width: int = 256,
    height: int = 192,
) -> Image.Image:
    """Render a crisp transparent-background clan/server spray graphic ready for tempdecal.wad ({LOGO)."""
    im = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    styles = {
        "sparta_shield": ((22, 18, 28, 255), (242, 186, 62, 255), (205, 42, 48, 255), (255, 232, 148, 255)),
        "cyber_neon": ((12, 18, 34, 255), (0, 235, 255, 255), (168, 46, 255, 255), (225, 252, 255, 255)),
        "toxic_green": ((14, 24, 16, 255), (72, 255, 118, 255), (24, 165, 68, 255), (220, 255, 224, 255)),
        "crimson_pro": ((24, 10, 14, 255), (255, 72, 72, 255), (185, 20, 32, 255), (255, 238, 238, 255)),
    }
    bg_c, rim_c, acc_c, txt_c = styles.get(style_key, styles["sparta_shield"])

    # Heraldic shield polygon with crisp rim (transparent outside!)
    poly = [
        (22, 14), (width - 22, 14),
        (width - 14, int(height * 0.58)),
        (width // 2, height - 10),
        (14, int(height * 0.58)),
    ]
    d.polygon(poly, fill=bg_c, outline=rim_c)
    d.line(poly + [poly[0]], fill=rim_c, width=6)
    # Top accent stripe inside shield
    d.rectangle([28, 22, width - 28, 42], fill=acc_c)

    f_big = _load_spray_font(38)
    f_sub = _load_spray_font(20)
    t_clean = (title.strip() or "SPARTA")[:16]
    s_clean = subtitle.strip()[:22]

    bb = d.textbbox((0, 0), t_clean, font=f_big)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    tx = (width - tw) // 2
    ty = int(height * 0.34)
    d.text((tx + 2, ty + 2), t_clean, fill=(0, 0, 0, 255), font=f_big)
    d.text((tx, ty), t_clean, fill=txt_c, font=f_big)

    if s_clean:
        sb = d.textbbox((0, 0), s_clean, font=f_sub)
        sw = sb[2] - sb[0]
        sx = (width - sw) // 2
        sy = ty + th + 14
        d.text((sx + 1, sy + 1), s_clean, fill=(0, 0, 0, 255), font=f_sub)
        d.text((sx, sy), s_clean, fill=rim_c, font=f_sub)
    return im


def overlay_text_on_spray(src_img: Image.Image, text: str, color_rgb: tuple[int, int, int] = (255, 212, 72)) -> Image.Image:
    """Stamp crisp bottom clan-tag/text label onto any spray image with dark outline."""
    im = src_img.convert("RGBA").copy()
    txt = text.strip()
    if not txt:
        return im
    d = ImageDraw.Draw(im)
    f_sz = max(14, im.height // 6)
    font = _load_spray_font(f_sz)
    bb = d.textbbox((0, 0), txt, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    x = max(2, (im.width - tw) // 2)
    y = max(2, im.height - th - max(4, im.height // 16))
    for ox, oy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1)):
        d.text((x + ox, y + oy), txt, fill=(0, 0, 0, 255), font=font)
    d.text((x, y), txt, fill=(*color_rgb, 255), font=font)
    return im


def ensure_writable_before_save(path: str | Path) -> None:
    p = Path(path)
    if p.is_file():
        try:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass


def set_file_readonly(path: str | Path, readonly: bool = True) -> bool:
    p = Path(path)
    if not p.is_file():
        return False
    try:
        os.chmod(p, stat.S_IREAD if readonly else (stat.S_IWRITE | stat.S_IREAD))
        return True
    except OSError:
        return False


# ===========================================================================
# #4: Pre-Flight Map Audit + 1-Click .res / mapcycle.txt / maps.ini Builder
# ===========================================================================

def preflight_audit_maps_folder(
    cstrike_or_maps_dir: str | Path,
    *,
    extra_cstrike_dirs: list[str | Path] | None = None,
    max_maps: int = 300,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """
    Comprehensive Pre-Flight Crash & Readiness Audit for every maps/*.bsp before uploading to a CS 1.6 server:
      - Missing external .wad / models / sprites / sound / 6-face skybox TGA
      - Linux uppercase/case-mismatch risks
      - Spawns count (<32 warning)
      - 512 precache ceiling check
    """
    raw_root = Path(cstrike_or_maps_dir).resolve()
    if (raw_root / "maps").is_dir():
        cstrike_dir = raw_root
        maps_dir = raw_root / "maps"
    else:
        maps_dir = raw_root
        cstrike_dir = raw_root.parent if raw_root.name.lower() == "maps" else raw_root

    search_roots: list[Path] = [cstrike_dir]
    if (cstrike_dir.parent / "valve").is_dir():
        search_roots.append(cstrike_dir.parent / "valve")
    tools = discover_tools()
    for k in ("cs16_dir", "hl1_dir", "valve_dir"):
        v = tools.get(k)
        if v and Path(v).is_dir():
            pv = Path(v).resolve()
            if pv not in search_roots:
                search_roots.append(pv)
            if (pv.parent / "valve").is_dir() and (pv.parent / "valve").resolve() not in search_roots:
                search_roots.append((pv.parent / "valve").resolve())
    if extra_cstrike_dirs:
        for d in extra_cstrike_dirs:
            if Path(d).is_dir():
                pd = Path(d).resolve()
                if pd not in search_roots:
                    search_roots.append(pd)

    bsps = sorted(maps_dir.glob("*.bsp"))[:max_maps]
    rows: list[dict[str, Any]] = []
    ready_count = 0
    warn_count = 0
    crash_count = 0

    for idx, bp in enumerate(bsps, 1):
        if progress_cb:
            progress_cb(idx, len(bsps), bp.name)
        errors: list[str] = []
        warnings: list[str] = []
        try:
            bsp = parse_bsp_v30(bp, load_textures=False)
            adv = inspect_bsp_advanced(bsp)
            deps = scan_bsp_dependencies(bp, extra_cstrike_dirs=search_roots, include_stock_assets=False)

            t_cnt, ct_cnt = int(adv.get("t_count", 0)), int(adv.get("ct_count", 0))
            if t_cnt == 0 or ct_cnt == 0:
                errors.append(f"Нет спавнов команды (T={t_cnt}, CT={ct_cnt})")
            elif (t_cnt + ct_cnt) < 32:
                warnings.append(f"Мало спавнов: {t_cnt}T/{ct_cnt}CT (<32)")

            # Check external non-embedded textures
            ext_tex = sum(1 for t in bsp.textures if not t.embedded and not t.name.startswith("unused_"))
            dep_list = deps.get("dependencies", [])
            missing_items = [it for it in dep_list if not it.get("found")]
            missing_wads = [it["rel_path"] for it in missing_items if str(it.get("kind", "")).lower() == "wad"]
            missing_models = [it["rel_path"] for it in missing_items if str(it.get("kind", "")).lower() in ("model", "sprite")]
            missing_sky = [it["rel_path"] for it in missing_items if str(it.get("kind", "")).lower() == "sky"]
            missing_snd = [it["rel_path"] for it in missing_items if str(it.get("kind", "")).lower() == "sound"]

            if missing_wads:
                errors.append(f"Нет WAD ({len(missing_wads)}): {', '.join(missing_wads[:2])}")
            if missing_models:
                errors.append(f"Нет моделей/спрайтов ({len(missing_models)}): {', '.join(missing_models[:2])}")
            if missing_sky:
                warnings.append(f"Нет граней неба ({len(missing_sky)}/6): {adv.get('skyname', '')}")
            if missing_snd:
                warnings.append(f"Нет звуков ({len(missing_snd)})")
            if ext_tex > 0 and not missing_wads:
                warnings.append(f"{ext_tex} внеш. текстур в .wad (можно вшить в .bsp!)")

            # Linux uppercase risk inside custom deps
            upper_deps = [it["rel_path"] for it in dep_list if any(ch.isupper() for ch in str(it.get("rel_path", "")))]
            if upper_deps:
                warnings.append(f"Регистр Linux ({len(upper_deps)} файлов с заглавными)")

            # Check companion .res existence when map has custom assets
            custom_found = [it["rel_path"] for it in dep_list if it.get("found") and not it.get("is_stock")]
            has_res = bp.with_suffix(".res").is_file()
            if custom_found and not has_res:
                warnings.append(f"Нет .res ({len(custom_found)} каст. ресурсов)")

            if errors:
                status = "crash"
                crash_count += 1
            elif warnings:
                status = "warn"
                warn_count += 1
            else:
                status = "ok"
                ready_count += 1

            rows.append({
                "map_name": bp.stem,
                "bsp_path": str(bp),
                "size_kb": round(bp.stat().st_size / 1024.0, 1),
                "spawns": f"{t_cnt}T / {ct_cnt}CT",
                "t_count": t_cnt,
                "ct_count": ct_cnt,
                "skyname": adv.get("skyname", ""),
                "external_tex": ext_tex,
                "custom_deps_found": custom_found,
                "missing_count": len(missing_items),
                "has_res": has_res,
                "status": status,
                "errors": errors,
                "warnings": warnings,
            })
        except Exception as exc:
            crash_count += 1
            rows.append({
                "map_name": bp.stem,
                "bsp_path": str(bp),
                "size_kb": round(bp.stat().st_size / 1024.0, 1),
                "spawns": "?",
                "t_count": 0,
                "ct_count": 0,
                "skyname": "",
                "external_tex": 0,
                "custom_deps_found": [],
                "missing_count": 0,
                "has_res": False,
                "status": "crash",
                "errors": [f"Битый BSP: {str(exc)[:80]}"],
                "warnings": [],
            })

    return {
        "cstrike_dir": str(cstrike_dir),
        "maps_dir": str(maps_dir),
        "total_maps": len(rows),
        "ready_count": ready_count,
        "warn_count": warn_count,
        "crash_count": crash_count,
        "maps": rows,
    }


def generate_clean_res_for_maps(audit_rows: list[dict[str, Any]], *, lowercase_linux: bool = True) -> dict[str, Any]:
    """Generate clean, Linux-safe <map>.res files for every audited map that has custom resources."""
    written: list[str] = []
    skipped = 0
    for r in audit_rows:
        if r.get("status") == "crash":
            skipped += 1
            continue
        deps = r.get("custom_deps_found") or []
        if not deps:
            skipped += 1
            continue
        bp = Path(r["bsp_path"])
        res_p = bp.with_suffix(".res")
        lines = [f"// Generated by SPARTA 3D Model Studio PRO v{APP_VERSION} Pre-Flight"]
        seen: set[str] = set()
        for rel in deps:
            clean = rel.replace("\\", "/").lstrip("/")
            if lowercase_linux:
                clean = clean.lower()
            if clean and clean not in seen:
                seen.add(clean)
                lines.append(clean)
        res_p.write_text("\n".join(lines) + "\n", encoding="ascii", errors="ignore")
        written.append(str(res_p))
    return {"res_written_count": len(written), "skipped_count": skipped, "res_files": written}


def write_mapcycle_and_maps_ini(
    audit_rows: list[dict[str, Any]],
    out_cstrike_dir: str | Path,
    *,
    include_warnings: bool = True,
) -> dict[str, Any]:
    """Export clean mapcycle.txt and addons/amxmodx/configs/maps.ini containing ONLY crash-free maps."""
    allowed = {"ok", "warn"} if include_warnings else {"ok"}
    valid_names = [r["map_name"] for r in audit_rows if r.get("status") in allowed]
    root = Path(out_cstrike_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)

    mc_p = root / "mapcycle.txt"
    mc_p.write_text("\n".join(valid_names) + ("\n" if valid_names else ""), encoding="ascii", errors="ignore")

    ini_dir = root / "addons" / "amxmodx" / "configs"
    ini_dir.mkdir(parents=True, exist_ok=True)
    ini_p = ini_dir / "maps.ini"
    ini_lines = [f"; Generated by SPARTA 3D Model Studio PRO v{APP_VERSION} (Crash-Free Pre-Flight Maps)"]
    ini_lines.extend(f'{nm} "{nm}"' for nm in valid_names)
    ini_p.write_text("\n".join(ini_lines) + "\n", encoding="ascii", errors="ignore")

    return {
        "maps_included": len(valid_names),
        "excluded_crash_maps": len(audit_rows) - len(valid_names),
        "mapcycle_path": str(mc_p),
        "maps_ini_path": str(ini_p),
    }
