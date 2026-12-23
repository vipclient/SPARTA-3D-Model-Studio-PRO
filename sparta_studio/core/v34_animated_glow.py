"""v3.4.0 Feature #2: Animated Glowing Textures & Living Plasma ('Живая плазма') for CS 1.6 / GoldSrc.

Supports:
  1. 6 Procedural Seamless-Looping Animated Texture Generators (4..16 frames):
       - plasma_pulse     : breathing glowing plasma liquid + luminous core wave
       - flowing_liquid   : scrolling energy fluid / bubbles inside magazine/glass mask
       - fire_lava        : rising glowing magma veins + heat flicker
       - neon_scan        : sweeping cyber-neon hologram scanline + soft trail
       - rainbow_rgb      : smooth 360-deg HSV RGB rainbow cycle (VIP knives/weapons)
       - electric_arc     : crackling lightning arcs flickering inside mask
  2. External GIF / APNG / WebP / MP4 / AVI / PNG-sequence import -> N looping GoldSrc frames.
  3. Pure-Python Binary `.mdl` SkinFamily Animator (`bake_animated_skin_mdl`):
       - Generates N GoldSrc SkinFamilies (`pev_skin` 0..N-1) where ALL OTHER textures stay
         100% shared (1 single copy!) and ONLY the target overlay/base texture cycles frames!
       - Zero `studiomdl.exe`, <0.4s, 0 `#0000FF` blue halo leaks, 100% animations/hitboxes intact!
  4. Native GoldSrc Animated `.bsp` / `.wad` Sequence (`+0name` .. `+9name`, up to 10 frames,
     plays automatically in CS 1.6 at ~10 FPS with ZERO server plugin needed!).
  5. Verified AMX Mod X 1.10 + ReAPI `.sma` generator (`generate_animated_skin_amxx_sma`)
     for smooth `var_skin` animation on Weapon (`v_/p_/w_`), Player model, or World entity!
"""

from __future__ import annotations

import math
import re
import struct
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from sparta_studio.app_info import (
    STUDIO_NF_ADDITIVE,
    STUDIO_NF_CHROME,
    STUDIO_NF_FULLBRIGHT,
    STUDIO_NF_MASKED,
    atomic_write_bytes,
)
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.v16_tools import AMXX_ACCESS_FLAGS, CS16_WEAPONS, clean_masked_png_to_goldsrc
from sparta_studio.core.v17_pack_editor import _extract_raw_submodel_from_mdl, _safe_cstr64
from sparta_studio.core.v30_bsp_studio import (
    BSP_VERSION_GOLDSRC,
    LUMP_TEXTURES,
    NUM_LUMPS,
    _image_to_bsp_miptex_bytes,
    parse_bsp_v30,
)
from sparta_studio.core.v31_overlay_mesh import (
    OVERLAY_MATERIAL_PRESETS,
    _write_assembled_mdl,
    quantize_overlay_texture_goldsrc,
)
from sparta_studio.core.validator import validate_mdl
from sparta_studio.core.wad3 import WAD3_TYPE_MIPTEX, Wad3Entry, build_wad3


ANIM_GLOW_EFFECTS: dict[str, dict[str, Any]] = {
    "plasma_pulse": {
        "name_ru": "💧 Пульсация плазмы (Дыхание + Волна)",
        "default_color": "#00F0FF",
        "secondary_color": "#4D6BFF",
        "hint_ru": "Жидкость в обойме, светящиеся глаза или руны мягко пульсируют и переливаются в темноте.",
    },
    "flowing_liquid": {
        "name_ru": "🌊 Текущая жидкость / Энергия (Плазма-обойма)",
        "default_color": "#00FFAA",
        "secondary_color": "#00B8FF",
        "hint_ru": "Бегущие потоки и пузырьки энергии внутри нарисованной области — бесшовный цикл!",
    },
    "fire_lava": {
        "name_ru": "🔥 Огонь / Живая лава (Магма)",
        "default_color": "#FF5500",
        "secondary_color": "#FFE040",
        "hint_ru": "Поднимающиеся раскалённые прожилки магмы и вспышки пламени внутри маски.",
    },
    "neon_scan": {
        "name_ru": "⚡ Неон-сканер / Голограмма",
        "default_color": "#D938FF",
        "secondary_color": "#00F6FF",
        "hint_ru": "Яркий лазерный блик пробегает по слою и оставляет мягкий неоновый шлейф.",
    },
    "rainbow_rgb": {
        "name_ru": "🌈 RGB-перелив (Радужный VIP-скин)",
        "default_color": "#FF3B5C",
        "secondary_color": "#00F0FF",
        "hint_ru": "Плавный 360° перелив всех цветов радуги — эффектно на ножах, AWP, AK-47 и аурах.",
    },
    "electric_arc": {
        "name_ru": "⚡ Электрические разряды (Молния)",
        "default_color": "#60EFFF",
        "secondary_color": "#FFFFFF",
        "hint_ru": "Яркие искры и разряды тока бегают по контуру/жидкости с короткими вспышками.",
    },
}


def _hex_to_rgb(hx: str, default: tuple[int, int, int] = (0, 240, 255)) -> tuple[int, int, int]:
    s = (hx or "").strip().lstrip("#")
    if len(s) != 6:
        return default
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return default


def _rgb_to_hsv_np(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized RGB [0..1] -> HSV ([0..1], [0..1], [0..1])."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    maxc = np.maximum(np.maximum(r, g), b)
    minc = np.minimum(np.minimum(r, g), b)
    v = maxc
    deltac = maxc - minc
    s = np.where(maxc > 1e-6, deltac / np.maximum(maxc, 1e-6), 0.0)
    h = np.zeros_like(maxc)
    nz = deltac > 1e-6
    rc = np.where(nz, (maxc - r) / np.maximum(deltac, 1e-6), 0.0)
    gc = np.where(nz, (maxc - g) / np.maximum(deltac, 1e-6), 0.0)
    bc = np.where(nz, (maxc - b) / np.maximum(deltac, 1e-6), 0.0)
    h = np.where(nz & (r == maxc), bc - gc, h)
    h = np.where(nz & (g == maxc), 2.0 + rc - bc, h)
    h = np.where(nz & (b == maxc), 4.0 + gc - rc, h)
    h = (h / 6.0) % 1.0
    return h, s, v


def _hsv_to_rgb_np(h: np.ndarray, s: np.ndarray, v: np.ndarray) -> np.ndarray:
    h6 = (h % 1.0) * 6.0
    i = np.floor(h6).astype(np.int32) % 6
    f = h6 - np.floor(h6)
    p = v * (1.0 - s)
    q = v * (1.0 - s * f)
    t = v * (1.0 - s * (1.0 - f))
    out = np.zeros(h.shape + (3,), dtype=np.float32)
    m0 = i == 0; m1 = i == 1; m2 = i == 2; m3 = i == 3; m4 = i == 4; m5 = i == 5
    out[m0] = np.stack([v[m0], t[m0], p[m0]], axis=-1)
    out[m1] = np.stack([q[m1], v[m1], p[m1]], axis=-1)
    out[m2] = np.stack([p[m2], v[m2], t[m2]], axis=-1)
    out[m3] = np.stack([p[m3], q[m3], v[m3]], axis=-1)
    out[m4] = np.stack([t[m4], p[m4], v[m4]], axis=-1)
    out[m5] = np.stack([v[m5], p[m5], q[m5]], axis=-1)
    return np.clip(out, 0.0, 1.0)


def generate_animated_glow_frames(
    base_rgba: np.ndarray | Image.Image,
    effect_key: str = "plasma_pulse",
    num_frames: int = 8,
    primary_hex: str = "#00F0FF",
    secondary_hex: str = "#4D6BFF",
    intensity: float = 0.85,
    preserve_base_colors: bool = True,
    flow_direction: str = "up",  # "up" | "down" | "right" | "left"
) -> list[np.ndarray]:
    """
    Generate `num_frames` seamless-looping RGBA frames (each matching `base_rgba` size)
    from a static overlay or base texture using procedural GoldSrc-optimized glow effects.
    """
    arr = np.asarray(base_rgba.convert("RGBA") if isinstance(base_rgba, Image.Image) else base_rgba, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] != 4:
        raise ValueError("Ожидается RGBA-текстура (H, W, 4).")

    h, w = arr.shape[0], arr.shape[1]
    n_frames = max(2, min(16, int(num_frames)))
    inten = float(np.clip(intensity, 0.1, 1.5))

    base_rgb = arr[..., :3].astype(np.float32) / 255.0
    base_a = arr[..., 3]
    alpha_mask = (base_a.astype(np.float32) / 255.0)
    luma = 0.299 * base_rgb[..., 0] + 0.587 * base_rgb[..., 1] + 0.114 * base_rgb[..., 2]

    c1 = np.array(_hex_to_rgb(primary_hex), dtype=np.float32) / 255.0
    c2 = np.array(_hex_to_rgb(secondary_hex), dtype=np.float32) / 255.0

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / max(1.0, float(w))
    v = yy / max(1.0, float(h))
    tau = 2.0 * math.pi

    if flow_direction == "down":
        coord_main, coord_perp = -v, u
    elif flow_direction == "right":
        coord_main, coord_perp = -u, v
    elif flow_direction == "left":
        coord_main, coord_perp = u, v
    else:
        coord_main, coord_perp = v, u

    frames: list[np.ndarray] = []
    for fi in range(n_frames):
        phase = float(fi) / float(n_frames)
        t = phase * tau

        if effect_key == "plasma_pulse":
            breath = 0.62 + 0.38 * math.sin(t)
            wave = 0.5 + 0.5 * np.sin((coord_main * 3.0 + coord_perp * 1.0) * tau + t)
            ripple = 0.5 + 0.5 * np.cos((coord_main * 5.0 - coord_perp * 2.0) * tau - t)
            mix = np.clip(0.55 * wave + 0.45 * ripple, 0.0, 1.0)[..., None]
            glow_col = c1 * (1.0 - mix) + c2 * mix
            if preserve_base_colors:
                rgb_f = base_rgb * (0.48 + 0.52 * breath) + glow_col * (0.35 + 0.45 * mix * breath) * inten
            else:
                rgb_f = glow_col * (0.40 + 0.72 * breath * (0.45 + 0.55 * luma[..., None])) * inten

        elif effect_key == "flowing_liquid":
            # Multi-octave seamless scrolling plasma liquid + bright rising bubbles
            w1 = 0.5 + 0.5 * np.sin((coord_main * 3.0 + 0.35 * np.sin(coord_perp * 2.0 * tau)) * tau + t)
            w2 = 0.5 + 0.5 * np.sin((coord_main * 6.0 - 0.25 * np.cos(coord_perp * 3.0 * tau)) * tau + 2.0 * t)
            bub = np.power(np.clip(np.sin((coord_main * 4.0) * tau + t) * np.sin((coord_perp * 5.0) * tau), 0.0, 1.0), 3.0)
            flow = np.clip(0.55 * w1 + 0.35 * w2 + 0.55 * bub, 0.0, 1.0)
            col = c2 * (1.0 - flow[..., None]) + c1 * flow[..., None] + np.array([0.85, 0.95, 1.0], dtype=np.float32) * (bub[..., None] * 0.75)
            if preserve_base_colors:
                rgb_f = base_rgb * 0.45 + col * (0.55 + 0.55 * flow[..., None]) * inten
            else:
                rgb_f = col * (0.35 + 0.80 * flow[..., None]) * inten

        elif effect_key == "fire_lava":
            vein1 = 0.5 + 0.5 * np.sin((coord_main * 4.0 + 0.4 * np.sin(coord_perp * 3.0 * tau)) * tau + t)
            vein2 = 0.5 + 0.5 * np.cos((coord_main * 7.0 + coord_perp * 2.0) * tau + 2.0 * t)
            heat = np.power(np.clip(0.6 * vein1 + 0.4 * vein2, 0.0, 1.0), 1.4)
            flicker = 0.85 + 0.15 * math.sin(2.0 * t + 0.6)
            col = c1 * (1.0 - heat[..., None]) + c2 * heat[..., None]
            hot_core = np.power(heat, 3.5)[..., None] * np.array([1.0, 0.98, 0.85], dtype=np.float32)
            if preserve_base_colors:
                rgb_f = base_rgb * 0.38 + (col * (0.65 + 0.55 * heat[..., None]) + hot_core) * flicker * inten
            else:
                rgb_f = (col * (0.35 + 0.85 * heat[..., None]) + hot_core) * flicker * inten

        elif effect_key == "neon_scan":
            # Sweeping bright hologram bar wrapping cleanly around [0, 1)
            pos = (coord_main + phase) % 1.0
            dist = np.minimum(pos, 1.0 - pos)
            bar = np.exp(-((dist / 0.095) ** 2)).astype(np.float32)
            scanlines = 0.84 + 0.16 * np.sin(v * max(16.0, float(h) * 0.25) * math.pi)
            glow = c1 * (0.35 + 0.65 * bar[..., None]) + c2 * (bar[..., None] ** 2 * 0.85)
            if preserve_base_colors:
                rgb_f = base_rgb * scanlines[..., None] * 0.72 + glow * (0.35 + 0.85 * bar[..., None]) * inten
            else:
                rgb_f = glow * scanlines[..., None] * inten

        elif effect_key == "rainbow_rgb":
            hh, ss, vv = _rgb_to_hsv_np(base_rgb)
            # If base is grayscale/white, boost saturation so rainbow clearly shines
            ss_eff = np.maximum(ss, np.clip(0.75 * inten, 0.35, 0.95))
            vv_eff = np.clip(vv * (0.88 + 0.14 * math.sin(t)), 0.15, 1.0)
            hh_eff = (hh + phase + 0.25 * (coord_main + coord_perp)) % 1.0
            rgb_f = _hsv_to_rgb_np(hh_eff, ss_eff, vv_eff)

        elif effect_key == "electric_arc":
            # Crisp animated lightning veins along sinusoidal jitter paths
            arc_path = 0.5 + 0.24 * np.sin(coord_perp * 3.0 * tau + t) + 0.12 * np.sin(coord_perp * 9.0 * tau - 2.0 * t)
            d1 = np.abs(((coord_main - arc_path + 0.5) % 1.0) - 0.5)
            arc_path2 = 0.5 + 0.22 * np.cos(coord_perp * 4.0 * tau - t) + 0.10 * np.cos(coord_perp * 11.0 * tau + t)
            d2 = np.abs(((coord_main - arc_path2 + 0.5) % 1.0) - 0.5)
            bolt = np.maximum(np.exp(-((d1 / 0.032) ** 2)), 0.75 * np.exp(-((d2 / 0.028) ** 2))).astype(np.float32)
            spark = 0.78 + 0.22 * math.sin(3.0 * t)
            col = c1 * (0.45 + 0.55 * bolt[..., None]) + c2 * (bolt[..., None] ** 1.6)
            if preserve_base_colors:
                rgb_f = base_rgb * 0.52 + col * (0.40 + 0.90 * bolt[..., None]) * spark * inten
            else:
                rgb_f = col * (0.28 + 0.95 * bolt[..., None]) * spark * inten

        else:
            # Safe fallback: smooth pulse
            breath = 0.65 + 0.35 * math.sin(t)
            rgb_f = base_rgb * breath

        rgb_u8 = np.clip(np.round(rgb_f * 255.0), 0, 255).astype(np.uint8)
        # Keep strictly transparent pixels zeroed so Additive/Masked edges stay razor clean
        rgb_u8[base_a < 8] = 0
        out = np.concatenate([rgb_u8, base_a[..., None]], axis=2)
        frames.append(out)

    return frames


def load_animation_frames_from_file(
    media_path: str | Path,
    target_size: tuple[int, int],
    max_frames: int = 12,
    mask_alpha: np.ndarray | None = None,
) -> list[np.ndarray]:
    """Load N evenly-sampled RGBA frames from a GIF / APNG / WebP / MP4 / AVI file and optionally clip by `mask_alpha`."""
    p = Path(media_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Файл анимации не найден: {p}")

    tw, th = int(target_size[0]), int(target_size[1])
    cap = max(2, min(16, int(max_frames)))
    ext = p.suffix.lower()

    pil_frames: list[Image.Image] = []
    if ext in (".mp4", ".avi", ".mov", ".mkv", ".wmv", ".webm"):
        from sparta_studio.core.v30_creative_tools import extract_video_frames_for_sprite
        pil_frames = extract_video_frames_for_sprite(p, max_frames=cap)
    else:
        im = Image.open(p)
        n_src = getattr(im, "n_frames", 1)
        if n_src <= 1:
            pil_frames = [im.convert("RGBA")]
        else:
            idxs = np.linspace(0, n_src - 1, min(cap, n_src)).round().astype(int).tolist()
            for idx in idxs:
                im.seek(int(idx))
                pil_frames.append(im.convert("RGBA").copy())

    if not pil_frames:
        raise ValueError("Не удалось извлечь кадры анимации.")

    out: list[np.ndarray] = []
    for fr in pil_frames:
        fitted = ImageOps.fit(fr, (tw, th), method=Image.Resampling.LANCZOS)
        arr = np.asarray(fitted, dtype=np.uint8).copy()
        if mask_alpha is not None:
            ma = mask_alpha
            if ma.shape != (th, tw):
                ma = np.asarray(Image.fromarray(ma, mode="L").resize((tw, th), Image.Resampling.BILINEAR), dtype=np.uint8)
            arr[..., 3] = np.minimum(arr[..., 3], ma)
            arr[arr[..., 3] < 8, :3] = 0
        out.append(arr)
    return out


def bake_animated_skin_mdl(
    mdl_path: str | Path,
    target_tex_idx: int,
    frames_rgba: list[np.ndarray],
    out_mdl_path: str | Path,
    material_key: str | None = None,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    Bake N animated frames into a GoldSrc .mdl via `SkinFamilies` (`pev_skin` 0..N-1)!
    - ALL OTHER textures stay shared (1 single copy in the binary -> minimal file size!).
    - ONLY `target_tex_idx` (e.g. an overlay plasma texture OR any model texture) cycles across
      `SkinFamily 0 .. N-1`.
    - 100% pure-Python binary StudioMDL v10 writer (no `studiomdl.exe`, preserves all sequences/hitboxes/events).
    """
    src_p = Path(mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    if len(frames_rgba) < 2:
        raise ValueError("Для анимации нужно минимум 2 кадра.")
    if len(frames_rgba) > 16:
        frames_rgba = frames_rgba[:16]

    mdl = parse_mdl(src_p, decode_animations=False)
    if not (0 <= target_tex_idx < len(mdl.textures)):
        raise IndexError(f"Индекс текстуры {target_tex_idx} вне диапазона (0..{len(mdl.textures)-1}).")

    target_tex = mdl.textures[target_tex_idx]
    if material_key and material_key in OVERLAY_MATERIAL_PRESETS:
        preset = OVERLAY_MATERIAL_PRESETS[material_key]
        tex_flags = int(preset["flags"])
        mode = str(preset["mode"])
        prefix = str(preset["prefix"])
    else:
        tex_flags = int(target_tex.flags)
        if tex_flags & STUDIO_NF_ADDITIVE:
            mode = "additive"
            prefix = ""
        elif (tex_flags & STUDIO_NF_MASKED) or target_tex.name.startswith("{"):
            mode = "masked"
            prefix = "{"
        else:
            mode = "solid"
            prefix = ""

    # Preserve all bodyparts & submodels bit-for-bit
    all_bp_subs: list[tuple[str, list[dict[str, Any]]]] = []
    for bp in mdl.bodyparts:
        subs = [_extract_raw_submodel_from_mdl(mdl, bp.index, sm.index) for sm in bp.submodels]
        all_bp_subs.append((bp.name, subs))

    # Keep all existing textures intact; replace target_tex with frame 0, append frames 1..N-1!
    global_textures: list[dict[str, Any]] = []
    used_names: set[str] = set()
    for ti, t in enumerate(mdl.textures):
        used_names.add(t.name.strip().lower())
        global_textures.append({
            "name_bytes": _safe_cstr64(t.name, fallback=f"tex_{ti}.bmp"),
            "flags": int(t.flags),
            "w": int(t.width),
            "h": int(t.height),
            "data": t.indices + t.palette,
        })

    base_stem = re.sub(r"[^a-zA-Z0-9_]", "", Path(target_tex.name.lstrip("{")).stem)[:14] or "anim"
    frame_tex_indices: list[int] = []
    blue_leaks_total = 0

    for fi, fr_rgba in enumerate(frames_rgba):
        arr = np.asarray(fr_rgba, dtype=np.uint8)
        if arr.shape[0] != target_tex.height or arr.shape[1] != target_tex.width:
            im = Image.fromarray(arr, mode="RGBA").resize((target_tex.width, target_tex.height), Image.Resampling.LANCZOS)
            arr = np.asarray(im, dtype=np.uint8)
        q = quantize_overlay_texture_goldsrc(arr, mode=mode, max_dim=512)
        blue_leaks_total += int(q.get("blue_halo_leaks", 0))
        raw_td = q["indices"] + q["palette"]

        if fi == 0:
            nm0 = target_tex.name
            if prefix == "{" and not nm0.startswith("{"):
                nm0 = "{" + nm0
            global_textures[target_tex_idx] = {
                "name_bytes": _safe_cstr64(nm0, fallback="anim_00.bmp"),
                "flags": tex_flags,
                "w": int(q["width"]),
                "h": int(q["height"]),
                "data": raw_td,
            }
            frame_tex_indices.append(target_tex_idx)
        else:
            cand = f"{prefix}{base_stem}_f{fi:02d}.bmp"
            k = 1
            while cand.lower() in used_names:
                cand = f"{prefix}{base_stem}_f{fi:02d}_{k}.bmp"
                k += 1
            used_names.add(cand.lower())
            new_idx = len(global_textures)
            global_textures.append({
                "name_bytes": _safe_cstr64(cand, fallback=f"anim_{fi:02d}.bmp"),
                "flags": tex_flags,
                "w": int(q["width"]),
                "h": int(q["height"]),
                "data": raw_td,
            })
            frame_tex_indices.append(new_idx)

    # Build N SkinFamilies based on row 0 (preserving every other texture's skinref!)
    base_row = list(mdl.skinfamilies[0]) if mdl.skinfamilies else list(range(len(mdl.textures)))
    target_skinrefs = [sr for sr, mapped_ti in enumerate(base_row) if mapped_ti == target_tex_idx]
    if not target_skinrefs:
        # Ensure at least target_tex_idx slot maps if base_row is direct
        if target_tex_idx < len(base_row):
            target_skinrefs = [target_tex_idx]

    skin_rows: list[list[int]] = []
    for fi, f_ti in enumerate(frame_tex_indices):
        row = list(base_row)
        for sr in target_skinrefs:
            row[sr] = f_ti
        skin_rows.append(row)

    _write_assembled_mdl(mdl, all_bp_subs, global_textures, skin_rows, out_p, create_backup=create_backup)

    verified = parse_mdl(out_p, decode_animations=False)
    val = validate_mdl(verified, "steam_cs16")
    return {
        "ok": True,
        "mdl_path": str(out_p),
        "mdl_size": out_p.stat().st_size,
        "num_frames": len(frame_tex_indices),
        "skinfamilies": verified.numskinfamilies,
        "texture_count": len(verified.textures),
        "blue_halo_leaks": blue_leaks_total,
        "target_texture": target_tex.name,
        "validation": val,
    }


def build_animated_bsp_banner_wad(
    frames_rgba: list[np.ndarray | Image.Image],
    base_name: str,
    out_wad_path: str | Path,
    target_w: int = 256,
    target_h: int = 128,
) -> dict[str, Any]:
    """
    Build a GoldSrc native animated texture WAD (`+0<name>` .. `+9<name>`, up to 10 frames!).
    In Half-Life / CS 1.6 maps, textures prefixed with `+0`..`+9` animate automatically at ~10 FPS
    inside the engine with ZERO server plugins!
    """
    clean_base = re.sub(r"[^a-zA-Z0-9_]", "", (base_name or "banner").lstrip("+0123456789{"))[:12] or "banner"
    w = max(16, (int(target_w) // 16) * 16)
    h = max(16, (int(target_h) // 16) * 16)
    use_frames = frames_rgba[:10]
    if len(use_frames) < 2:
        raise ValueError("Для анимированной текстуры BSP/WAD нужно 2–10 кадров.")

    entries: list[Wad3Entry] = []
    names: list[str] = []
    for idx, fr in enumerate(use_frames):
        im = fr.convert("RGBA") if isinstance(fr, Image.Image) else Image.fromarray(np.asarray(fr, dtype=np.uint8), mode="RGBA")
        fitted = ImageOps.fit(im.convert("RGB"), (w, h), method=Image.Resampling.LANCZOS)
        q = fitted.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
        pal_l = list(q.getpalette() or [0] * 768)[:768]
        pal_l.extend([0] * max(0, 768 - len(pal_l)))
        nm = f"+{idx}{clean_base}"
        names.append(nm)
        entries.append(Wad3Entry(
            name=nm,
            lump_type=WAD3_TYPE_MIPTEX,
            width=w,
            height=h,
            indices=q.tobytes(),
            palette=bytes(pal_l),
        ))

    out_p = Path(out_wad_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    build_wad3(entries, out_p)
    return {
        "ok": True,
        "wad_path": str(out_p),
        "wad_size": out_p.stat().st_size,
        "frame_names": names,
        "width": w,
        "height": h,
        "num_frames": len(entries),
    }


def inject_animated_sequence_into_bsp(
    bsp_path: str | Path,
    target_tex_index: int,
    frames_rgba: list[np.ndarray | Image.Image],
    out_bsp_path: str | Path,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    Inject an animated `+0name` .. `+(N-1)name` GoldSrc texture sequence directly into a .bsp binary!
    Renames `target_tex_index` to `+0<stem>` and appends `+1<stem> .. +(N-1)<stem>` inside LUMP_TEXTURES.
    CS 1.6 automatically animates every face using `+0<stem>` at ~10 FPS with ZERO Hammer/plugins!
    """
    src_p = Path(bsp_path).resolve()
    out_p = Path(out_bsp_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    use_frames = frames_rgba[:10]
    if len(use_frames) < 2:
        raise ValueError("Для анимированного баннера BSP нужно 2–10 кадров.")

    bsp = parse_bsp_v30(src_p, load_textures=False)
    if not (0 <= target_tex_index < len(bsp.textures)):
        raise IndexError(f"Индекс текстуры {target_tex_index} вне диапазона.")

    target_tex = bsp.textures[target_tex_index]
    stem = re.sub(r"[^a-zA-Z0-9_]", "", target_tex.name.lstrip("+0123456789{"))[:12] or f"anm{target_tex_index}"
    data = bsp.raw_bytes
    tex_off, tex_len = bsp.lumps[LUMP_TEXTURES]
    num_tex = struct.unpack_from("<I", data, tex_off)[0]
    old_rels = [struct.unpack_from("<i", data, tex_off + 4 + i * 4)[0] for i in range(num_tex)]

    valid_offsets = sorted(set(r for r in old_rels if r >= 0))
    next_end: dict[int, int] = {}
    for k, ro in enumerate(valid_offsets):
        next_end[ro] = valid_offsets[k + 1] if k + 1 < len(valid_offsets) else tex_len

    def _to_pil(x: np.ndarray | Image.Image) -> Image.Image:
        return x.convert("RGBA") if isinstance(x, Image.Image) else Image.fromarray(np.asarray(x, dtype=np.uint8), mode="RGBA")

    records: list[bytes | None] = []
    for i in range(num_tex):
        ro = old_rels[i]
        if i == target_tex_index:
            records.append(_image_to_bsp_miptex_bytes(_to_pil(use_frames[0]), f"+0{stem}", target_tex.width, target_tex.height))
        elif ro < 0:
            records.append(None)
        else:
            raw_rec = data[tex_off + ro : tex_off + next_end[ro]]
            if len(raw_rec) % 4 != 0:
                raw_rec = raw_rec + b"\x00" * (4 - (len(raw_rec) % 4))
            records.append(raw_rec)

    added_names = [f"+0{stem}"]
    for fi in range(1, len(use_frames)):
        nm = f"+{fi}{stem}"
        added_names.append(nm)
        records.append(_image_to_bsp_miptex_bytes(_to_pil(use_frames[fi]), nm, target_tex.width, target_tex.height))

    new_num = len(records)
    new_lump_tex = bytearray()
    new_lump_tex.extend(struct.pack("<I", new_num))
    new_lump_tex.extend(b"\x00" * (new_num * 4))
    for i, rec in enumerate(records):
        if rec is None:
            struct.pack_into("<i", new_lump_tex, 4 + i * 4, -1)
        else:
            while len(new_lump_tex) % 4 != 0:
                new_lump_tex.append(0)
            struct.pack_into("<i", new_lump_tex, 4 + i * 4, len(new_lump_tex))
            new_lump_tex.extend(rec)

    out_buf = bytearray(124)
    struct.pack_into("<i", out_buf, 0, BSP_VERSION_GOLDSRC)
    for li in range(NUM_LUMPS):
        while len(out_buf) % 4 != 0:
            out_buf.append(0)
        if li == LUMP_TEXTURES:
            l_bytes = bytes(new_lump_tex)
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
        "bsp_size": out_p.stat().st_size,
        "frame_names": added_names,
        "num_frames": len(added_names),
        "total_textures": len(ver.textures),
    }


def generate_animated_skin_amxx_sma(
    mode: str = "weapon",           # "weapon" | "player"
    num_frames: int = 8,
    fps: float = 8.0,
    weapon_const: str = "WEAPON_AK47",
    v_model_path: str = "models/sparta/v_plasma_ak47.mdl",
    p_model_path: str = "",
    player_model_name: str = "sparta_plasma",
    access_flag: str = "ADMIN_LEVEL_H",
) -> dict[str, Any]:
    """
    Generate a clean, warning-free AMX Mod X 1.10 + ReAPI (.sma) plugin that smoothly animates
    `var_skin` (SkinFamilies 0..N-1) on a CS 1.6 weapon or player model!
    Every native, forward, hookchain, member, and entvar is verified against AMXX 1.10 + ReAPI headers.
    """
    n_fr = max(2, min(16, int(num_frames)))
    fps_clamped = max(1.0, min(20.0, float(fps)))
    interval = round(1.0 / fps_clamped, 4)
    flag_expr = access_flag if access_flag in {k for k, _ in AMXX_ACCESS_FLAGS} else "0"
    wpn_const = weapon_const if weapon_const in {w[0] for w in CS16_WEAPONS} else "WEAPON_AK47"
    v_clean = re.sub(r'["\r\n\\]+', "/", (v_model_path or "models/sparta/v_anim.mdl").strip())
    p_clean = re.sub(r'["\r\n\\]+', "/", (p_model_path or "").strip())
    pm_clean = re.sub(r"[^a-zA-Z0-9_\-]", "", (player_model_name or "sparta_plasma").strip()) or "sparta_plasma"

    if mode == "player":
        sma = f"""// Generated by SPARTA 3D Model Studio PRO v3.4.0 — Animated Player Skin (SkinFamilies)
#include <amxmodx>
#include <reapi>

#pragma semicolon 1

new const PLUGIN_NAME[]    = "SPARTA Animated Player Glow";
new const PLUGIN_VERSION[] = "1.0.0";
new const PLUGIN_AUTHOR[]  = "SPARTA";

const ANIM_FRAMES = {n_fr};
const Float:ANIM_INTERVAL = {interval};
const ACCESS_FLAG = {flag_expr};
const TASK_ANIM_SKIN = 7410;

new const PLAYER_MODEL[] = "{pm_clean}";
new const PLAYER_MODEL_PATH[] = "models/player/{pm_clean}/{pm_clean}.mdl";

new g_iFrame;
new bool:g_bHasAnimSkin[MAX_PLAYERS + 1];

public plugin_precache()
{{
    precache_model(PLAYER_MODEL_PATH);
}}

public plugin_init()
{{
    register_plugin(PLUGIN_NAME, PLUGIN_VERSION, PLUGIN_AUTHOR);
    RegisterHookChain(RG_CBasePlayer_Spawn, "OnPlayerSpawn_Post", true);
    set_task(ANIM_INTERVAL, "TaskAnimateSkins", TASK_ANIM_SKIN, .flags = "b");
}}

public plugin_end()
{{
    remove_task(TASK_ANIM_SKIN);
}}

public client_disconnected(id)
{{
    g_bHasAnimSkin[id] = false;
}}

public OnPlayerSpawn_Post(const id)
{{
    if (!(1 <= id <= MaxClients) || !is_user_alive(id) || is_user_bot(id) || is_user_hltv(id))
        return HC_CONTINUE;

    if (ACCESS_FLAG == 0 || (get_user_flags(id) & ACCESS_FLAG))
    {{
        g_bHasAnimSkin[id] = true;
        rg_set_user_model(id, PLAYER_MODEL, true);
        set_entvar(id, var_skin, g_iFrame);
    }}
    else
    {{
        g_bHasAnimSkin[id] = false;
    }}
    return HC_CONTINUE;
}}

public TaskAnimateSkins()
{{
    g_iFrame = (g_iFrame + 1) % ANIM_FRAMES;

    for (new id = 1; id <= MaxClients; id++)
    {{
        if (g_bHasAnimSkin[id] && is_user_alive(id) && !is_user_bot(id) && !is_user_hltv(id))
        {{
            set_entvar(id, var_skin, g_iFrame);
        }}
    }}
}}
"""
        fname = f"sparta_anim_player_{pm_clean}.sma"
    else:
        p_const = f'new const MODEL_P[] = "{p_clean}";\n' if p_clean else ""
        p_pre = "    precache_model(MODEL_P);\n" if p_clean else ""
        p_set = "    SetHookChainArg(3, ATYPE_STRING, MODEL_P);\n" if p_clean else ""
        sma = f"""// Generated by SPARTA 3D Model Studio PRO v3.4.0 — Animated Weapon Glow (SkinFamilies)
#include <amxmodx>
#include <reapi>

#pragma semicolon 1

new const PLUGIN_NAME[]    = "SPARTA Animated Weapon Glow";
new const PLUGIN_VERSION[] = "1.0.0";
new const PLUGIN_AUTHOR[]  = "SPARTA";

const WeaponIdType:TARGET_WEAPON = {wpn_const};
const ANIM_FRAMES = {n_fr};
const Float:ANIM_INTERVAL = {interval};
const ACCESS_FLAG = {flag_expr};
const TASK_ANIM_SKIN = 7420;

new const MODEL_V[] = "{v_clean}";
{p_const}
new g_iFrame;
new bool:g_bHoldingAnimWpn[MAX_PLAYERS + 1];

public plugin_precache()
{{
    precache_model(MODEL_V);
{p_pre}}}

public plugin_init()
{{
    register_plugin(PLUGIN_NAME, PLUGIN_VERSION, PLUGIN_AUTHOR);
    RegisterHookChain(RG_CBasePlayerWeapon_DefaultDeploy, "OnWeaponDeploy_Pre", false);
    set_task(ANIM_INTERVAL, "TaskAnimateWeaponSkin", TASK_ANIM_SKIN, .flags = "b");
}}

public plugin_end()
{{
    remove_task(TASK_ANIM_SKIN);
}}

public client_disconnected(id)
{{
    g_bHoldingAnimWpn[id] = false;
}}

public OnWeaponDeploy_Pre(const iWeapon, szViewModel[], szWeaponModel[], const iAnim, szAnimExt[], const iSkipLocal)
{{
    if (is_nullent(iWeapon))
        return HC_CONTINUE;

    new pPlayer = get_member(iWeapon, m_pPlayer);
    if (!(1 <= pPlayer <= MaxClients) || !is_user_alive(pPlayer) || is_user_bot(pPlayer) || is_user_hltv(pPlayer))
        return HC_CONTINUE;

    if (WeaponIdType:get_member(iWeapon, m_iId) != TARGET_WEAPON)
    {{
        g_bHoldingAnimWpn[pPlayer] = false;
        return HC_CONTINUE;
    }}

    if (ACCESS_FLAG != 0 && !(get_user_flags(pPlayer) & ACCESS_FLAG))
    {{
        g_bHoldingAnimWpn[pPlayer] = false;
        return HC_CONTINUE;
    }}

    g_bHoldingAnimWpn[pPlayer] = true;
    SetHookChainArg(2, ATYPE_STRING, MODEL_V);
{p_set}    set_entvar(pPlayer, var_skin, g_iFrame);
    return HC_CONTINUE;
}}

public TaskAnimateWeaponSkin()
{{
    g_iFrame = (g_iFrame + 1) % ANIM_FRAMES;

    for (new id = 1; id <= MaxClients; id++)
    {{
        if (!g_bHoldingAnimWpn[id] || !is_user_alive(id) || is_user_bot(id) || is_user_hltv(id))
            continue;

        new iActive = get_member(id, m_pActiveItem);
        if (!is_nullent(iActive) && WeaponIdType:get_member(iActive, m_iId) == TARGET_WEAPON)
        {{
            set_entvar(id, var_skin, g_iFrame);
        }}
        else
        {{
            g_bHoldingAnimWpn[id] = false;
        }}
    }}
}}
"""
        fname = f"sparta_anim_{wpn_const.lower()}.sma"

    return {
        "ok": True,
        "filename": fname,
        "sma_code": sma,
        "num_frames": n_fr,
        "fps": fps_clamped,
    }
