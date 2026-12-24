"""v3.5.0 Feature #6: 1-Click GoldSrc CS 1.6 HD Texture Remaster (128/256 -> 512x512)
with Debanding/Denoise, Crisp Edge Sharpening, 6 Procedural Material Micro-Textures
(Brushed Metal, Carbon, Ripstop Fabric, Micro-Camo, Wear Scratches, Gold Sheen),
Live PSNR Quality Score, and Binary Single/Batch `.mdl` Patcher!
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.team_recolor import quantize_to_goldsrc
from sparta_studio.core.v16_tools import clean_masked_png_to_goldsrc
from sparta_studio.core.v17_pack_editor import _extract_raw_submodel_from_mdl, _safe_cstr64
from sparta_studio.core.v31_overlay_mesh import _write_assembled_mdl
from sparta_studio.core.validator import validate_mdl


MATERIAL_GRAIN_PRESETS: dict[str, dict[str, str]] = {
    "none":           {"name_ru": "Без фактуры (только чистый HD-апскейл)"},
    "metal_brushed":  {"name_ru": "🔩 Воронёный шлифованный металл (оружие)"},
    "carbon":         {"name_ru": "🖤 Карбоновое переплетение (Carbon Fiber)"},
    "fabric_ripstop": {"name_ru": "👕 Тактическая ткань Ripstop (форма игрока)"},
    "camo_subtle":    {"name_ru": "🪖 Микро-камуфляж / Зернистость"},
    "wear_scratches": {"name_ru": "⚔ Боевой износ и микроцарапины"},
    "gold_sheen":     {"name_ru": "👑 Золотой металлический отблеск (VIP)"},
}


def _generate_procedural_grain(h: int, w: int, kind: str) -> np.ndarray:
    """Return a zero-centered float32 [-1..+1] (H, W, 3) micro-surface pattern."""
    rng = np.random.default_rng(3501)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)

    if kind == "metal_brushed":
        # Fine horizontal brushed steel streaks
        row_noise = rng.normal(0.0, 0.55, size=(h, 1)).astype(np.float32)
        fine = rng.normal(0.0, 0.22, size=(h, w)).astype(np.float32)
        wave = 0.28 * np.sin(yy * 0.85) + 0.14 * np.cos(xx * 0.08 + yy * 0.2)
        g = np.clip(row_noise + fine + wave, -1.0, 1.0)
        return np.repeat(g[..., None], 3, axis=2)

    if kind == "carbon":
        # Diagonal woven carbon fiber pattern
        cell = ((xx.astype(np.int32) // 3) + (yy.astype(np.int32) // 3)) % 2
        diag = np.sin((xx + yy) * 0.9) * 0.45 + np.cos((xx - yy) * 0.9) * 0.30
        g = np.where(cell == 0, diag + 0.22, -diag - 0.12).astype(np.float32)
        return np.repeat(np.clip(g, -1.0, 1.0)[..., None], 3, axis=2)

    if kind == "fabric_ripstop":
        # Crisp military ripstop cross-hatch weave
        grid_x = ((xx.astype(np.int32) % 6) == 0).astype(np.float32)
        grid_y = ((yy.astype(np.int32) % 6) == 0).astype(np.float32)
        weave = np.sin(xx * math.pi) * np.sin(yy * math.pi) * 0.25
        g = np.clip((grid_x + grid_y) * 0.45 - 0.18 + weave + rng.normal(0.0, 0.12, size=(h, w)), -1.0, 1.0).astype(np.float32)
        return np.repeat(g[..., None], 3, axis=2)

    if kind == "camo_subtle":
        # Smooth organic micro-mottling
        p = (
            np.sin(xx * 0.09 + np.sin(yy * 0.07) * 1.6) * 0.5
            + np.cos(yy * 0.11 - np.cos(xx * 0.06) * 1.4) * 0.5
        ).astype(np.float32)
        g = np.clip(p + rng.normal(0.0, 0.18, size=(h, w)), -1.0, 1.0).astype(np.float32)
        return np.stack([g * 0.85, g * 1.0, g * 0.72], axis=-1)

    if kind == "wear_scratches":
        # Fine angled battle scratches
        s1 = np.power(np.abs(np.sin((xx * 0.17 + yy * 0.43) + np.sin(xx * 0.05) * 3.0)), 14.0)
        s2 = np.power(np.abs(np.cos((xx * 0.31 - yy * 0.22) + np.cos(yy * 0.04) * 2.5)), 16.0)
        g = np.clip((s1 + s2) * 1.15 - 0.12 + rng.normal(0.0, 0.12, size=(h, w)), -1.0, 1.0).astype(np.float32)
        return np.repeat(g[..., None], 3, axis=2)

    if kind == "gold_sheen":
        sheen = (0.55 * np.sin((xx * 0.04 + yy * 0.04)) + 0.35 * np.cos((xx - yy) * 0.06)).astype(np.float32)
        return np.stack([sheen * 1.0 + 0.20, sheen * 0.78 + 0.10, sheen * 0.18 - 0.18], axis=-1)

    return np.zeros((h, w, 3), dtype=np.float32)


def _compute_psnr_db(ref_rgb: np.ndarray, test_rgb: np.ndarray) -> float:
    mse = float(np.mean((ref_rgb.astype(np.float32) - test_rgb.astype(np.float32)) ** 2))
    if mse < 1e-6:
        return 99.0
    return round(10.0 * math.log10((255.0 * 255.0) / mse), 2)


def remaster_texture_rgba(
    rgba: np.ndarray,
    target_mode: str = "auto_512",   # "keep" | "2x_max512" | "auto_512"
    denoise: float = 0.35,           # 0.0 .. 1.0
    sharpen: float = 0.65,           # 0.0 .. 1.5
    contrast: float = 1.08,          # 0.7 .. 1.5
    saturation: float = 1.06,        # 0.5 .. 1.6
    material_grain: str = "none",
    grain_strength: float = 0.22,    # 0.0 .. 0.6
    is_masked: bool = False,
) -> dict[str, Any]:
    """
    Remaster a low-res GoldSrc texture into crisp HD (<=512x512) and return:
      - `remastered_rgba` (pre-quantization HD RGBA)
      - `goldsrc_rgba` (post 256-color GoldSrc quantization RGBA for honest preview!)
      - `indices`, `palette`, `width`, `height`, `psnr_db`
    """
    arr = np.asarray(rgba, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] < 3:
        raise ValueError("Ожидается RGB/RGBA текстура.")
    if arr.shape[2] == 3:
        arr = np.concatenate([arr, np.full((arr.shape[0], arr.shape[1], 1), 255, dtype=np.uint8)], axis=2)

    orig_h, orig_w = arr.shape[0], arr.shape[1]
    if target_mode == "keep":
        tw, th = orig_w, orig_h
    elif target_mode == "2x_max512":
        scale = min(2.0, 512.0 / float(max(orig_w, orig_h)))
        tw = max(8, min(512, (int(round(orig_w * scale)) // 4) * 4))
        th = max(8, min(512, (int(round(orig_h * scale)) // 4) * 4))
    else:
        scale = 512.0 / float(max(orig_w, orig_h))
        tw = max(8, min(512, (int(round(orig_w * scale)) // 4) * 4))
        th = max(8, min(512, (int(round(orig_h * scale)) // 4) * 4))

    rgb_im = Image.fromarray(arr[..., :3], mode="RGB")
    alpha_im = Image.fromarray(arr[..., 3], mode="L")

    # 1. Gentle debanding / denoise before upscale so 8-bit compression speckles don't amplify
    dn = float(np.clip(denoise, 0.0, 1.0))
    if dn > 0.05:
        med = rgb_im.filter(ImageFilter.MedianFilter(size=3))
        rgb_im = Image.blend(rgb_im, med, alpha=dn * 0.62)

    # 2. High-quality Lanczos upscale (Nearest for masked alpha to preserve crisp cutouts!)
    if (tw, th) != (orig_w, orig_h):
        rgb_im = rgb_im.resize((tw, th), Image.Resampling.LANCZOS)
        alpha_im = alpha_im.resize((tw, th), Image.Resampling.NEAREST if is_masked else Image.Resampling.BILINEAR)

    # 3. Micro-contrast & crisp edge sharpening
    sh = float(np.clip(sharpen, 0.0, 1.5))
    if sh > 0.02:
        rgb_im = rgb_im.filter(ImageFilter.UnsharpMask(radius=1.4, percent=int(round(135 * sh)), threshold=3))

    if abs(contrast - 1.0) > 0.01:
        rgb_im = ImageEnhance.Contrast(rgb_im).enhance(float(np.clip(contrast, 0.6, 1.6)))
    if abs(saturation - 1.0) > 0.01:
        rgb_im = ImageEnhance.Color(rgb_im).enhance(float(np.clip(saturation, 0.4, 1.8)))

    rgb_f = np.asarray(rgb_im, dtype=np.float32) / 255.0

    # 4. Optional procedural material micro-texture overlay (preserves shadows & midtones!)
    gs = float(np.clip(grain_strength, 0.0, 0.6))
    if material_grain and material_grain != "none" and gs > 0.01:
        grain = _generate_procedural_grain(th, tw, material_grain)
        luma = 0.299 * rgb_f[..., 0] + 0.587 * rgb_f[..., 1] + 0.114 * rgb_f[..., 2]
        # Attenuate grain slightly in pure black shadows so dark seams stay clean
        shadow_w = np.clip(luma * 2.2, 0.15, 1.0)[..., None]
        rgb_f = np.clip(rgb_f + grain * gs * 0.38 * shadow_w, 0.0, 1.0)

    rem_rgb_u8 = np.clip(np.round(rgb_f * 255.0), 0, 255).astype(np.uint8)
    alpha_u8 = np.asarray(alpha_im, dtype=np.uint8)
    rem_rgba = np.concatenate([rem_rgb_u8, alpha_u8[..., None]], axis=2)

    # 5. Quantize cleanly to strict 256-color GoldSrc palette + compute honest PSNR!
    if is_masked:
        cl = clean_masked_png_to_goldsrc(rem_rgba, alpha_threshold=128, defringe_px=2, dither=False)
        idx_b, pal_b = cl["indices"], cl["palette"]
    else:
        idx_b, pal_b, _q = quantize_to_goldsrc(rem_rgb_u8, masked=False, dither=True)

    pal_arr = np.frombuffer(pal_b, dtype=np.uint8).reshape(256, 3)
    idx_arr = np.frombuffer(idx_b, dtype=np.uint8).reshape(th, tw)
    q_rgb = pal_arr[idx_arr]
    q_a = np.where(idx_arr == 255, 0, 255).astype(np.uint8) if is_masked else np.full((th, tw), 255, dtype=np.uint8)
    goldsrc_rgba = np.concatenate([q_rgb, q_a[..., None]], axis=2)

    psnr = _compute_psnr_db(rem_rgb_u8, q_rgb)
    return {
        "ok": True,
        "width": tw,
        "height": th,
        "orig_width": orig_w,
        "orig_height": orig_h,
        "remastered_rgba": rem_rgba,
        "goldsrc_rgba": goldsrc_rgba,
        "indices": idx_b,
        "palette": pal_b,
        "psnr_db": psnr,
    }


def apply_remaster_to_mdl_binary(
    mdl_path: str | Path,
    tex_indices: list[int] | None,
    out_mdl_path: str | Path,
    target_mode: str = "auto_512",
    denoise: float = 0.35,
    sharpen: float = 0.65,
    contrast: float = 1.08,
    saturation: float = 1.06,
    material_grain: str = "none",
    grain_strength: float = 0.22,
    create_backup: bool = True,
) -> dict[str, Any]:
    """Remaster 1 or ALL textures directly inside a GoldSrc `.mdl` binary (<0.5s, ZERO studiomdl.exe!)."""
    src_p = Path(mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    mdl = parse_mdl(src_p, decode_animations=False)
    all_bp_subs = [
        (bp.name, [_extract_raw_submodel_from_mdl(mdl, bp.index, sm.index) for sm in bp.submodels])
        for bp in mdl.bodyparts
    ]

    sel_set = set(tex_indices) if tex_indices is not None else set(range(len(mdl.textures)))
    global_textures: list[dict[str, Any]] = []
    remastered_names: list[str] = []
    psnr_list: list[float] = []

    for ti, t in enumerate(mdl.textures):
        if ti in sel_set:
            res = remaster_texture_rgba(
                t.to_rgba_array(),
                target_mode=target_mode,
                denoise=denoise,
                sharpen=sharpen,
                contrast=contrast,
                saturation=saturation,
                material_grain=material_grain,
                grain_strength=grain_strength,
                is_masked=t.is_masked,
            )
            global_textures.append({
                "name_bytes": _safe_cstr64(t.name, fallback=f"tex_{ti}.bmp"),
                "flags": int(t.flags),
                "w": int(res["width"]),
                "h": int(res["height"]),
                "data": res["indices"] + res["palette"],
            })
            remastered_names.append(f"{t.name} ({t.width}×{t.height} → {res['width']}×{res['height']})")
            psnr_list.append(float(res["psnr_db"]))
        else:
            global_textures.append({
                "name_bytes": _safe_cstr64(t.name, fallback=f"tex_{ti}.bmp"),
                "flags": int(t.flags),
                "w": int(t.width),
                "h": int(t.height),
                "data": t.indices + t.palette,
            })

    n_fams = max(1, mdl.numskinfamilies)
    skin_rows = [list(row) for row in mdl.skinfamilies] if (mdl.skinfamilies and len(mdl.skinfamilies) == n_fams) else [list(range(len(global_textures))) for _ in range(n_fams)]
    _write_assembled_mdl(mdl, all_bp_subs, global_textures, skin_rows, out_p, create_backup=create_backup)

    verified = parse_mdl(out_p, decode_animations=False)
    val = validate_mdl(verified, "steam_cs16")
    return {
        "ok": True,
        "mdl_path": str(out_p),
        "mdl_size": out_p.stat().st_size,
        "remastered_count": len(remastered_names),
        "remastered_names": remastered_names,
        "avg_psnr_db": round(sum(psnr_list) / max(1, len(psnr_list)), 2),
        "validation": val,
    }
