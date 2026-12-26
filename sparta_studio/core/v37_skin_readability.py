"""v3.7.0 Feature #6: Team Skin Readability Master (ESL / Neon Rim / Anti-Invisible).

Evaluates how visible a player .mdl silhouette is in dark maps (dark_tunnel lighting)
using our headless 3D renderer, checks FairPlay hitbox fairness, and adds crisp
non-destructive Fullbright team accent overlay layers (T Red/Orange, CT Cyan/Blue,
ESL Lime/Yellow) WITHOUT touching the model's original base textures!
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.v14_tools import analyze_player_hitbox_fairplay
from sparta_studio.core.v31_overlay_mesh import OverlayLayerSpec, bake_overlay_layers_binary_mdl
from sparta_studio.core.v36_headless_render import render_mdl_headless_image

TEAM_ACCENT_PRESETS: dict[str, dict[str, Any]] = {
    "ct_cyan": {
        "name_ru": "CT — Тактический Циан / Синий (ESL)",
        "color_rgb": (0, 224, 255),
        "secondary_rgb": (45, 145, 255),
        "material_key": "fullbright_masked",
    },
    "t_orange_red": {
        "name_ru": "T — Яркий Оранжево-Красный (ESL)",
        "color_rgb": (255, 76, 36),
        "secondary_rgb": (255, 175, 40),
        "material_key": "fullbright_masked",
    },
    "esl_lime": {
        "name_ru": "Турнирный Кислотно-Зелёный (Max Visibility)",
        "color_rgb": (110, 255, 48),
        "secondary_rgb": (225, 255, 64),
        "material_key": "fullbright_masked",
    },
    "vip_gold": {
        "name_ru": "VIP — Золотой Неон (SPARTA)",
        "color_rgb": (255, 206, 66),
        "secondary_rgb": (255, 128, 32),
        "material_key": "fullbright_masked",
    },
}

ACCENT_PATTERN_MODES: dict[str, str] = {
    "neon_rim_contour": "Неоновый контур / швы брони (макс. читаемость силуэта)",
    "tactical_bands": "Тактические светящиеся полосы (плечи / грудь / спина)",
    "visor_and_edges": "Светящийся кант + акценты на самых тёмных участках",
}


def analyze_skin_dark_visibility(mdl_or_path: MdlModel | str | Path) -> dict[str, Any]:
    """Render player model under dark_tunnel lighting and measure silhouette readability (0..100)."""
    mdl = parse_mdl(mdl_or_path, decode_animations=False) if not isinstance(mdl_or_path, MdlModel) else mdl_or_path
    img_dark, _ = render_mdl_headless_image(
        mdl, width=320, height=360, camera_preset="iso",
        lighting_preset="dark_tunnel", bg_hex="#05070A", hud_label=False,
    )
    img_studio, _ = render_mdl_headless_image(
        mdl, width=320, height=360, camera_preset="iso",
        lighting_preset="studio", bg_hex="#05070A", hud_label=False,
    )
    arr_d = np.asarray(img_dark, dtype=np.float32)
    arr_s = np.asarray(img_studio, dtype=np.float32)

    # Identify silhouette pixels from well-lit studio render vs dark background (#05070A -> lum ~6)
    lum_s = arr_s[..., 0] * 0.299 + arr_s[..., 1] * 0.587 + arr_s[..., 2] * 0.114
    sil_mask = lum_s > 16.0
    sil_px = int(np.sum(sil_mask))

    if sil_px < 40:
        return {
            "visibility_score": 0.0,
            "grade": "Низкая (невидима)",
            "mean_dark_luma": 0.0,
            "bright_accent_pct": 0.0,
            "silhouette_pixels": sil_px,
            "dark_preview": img_dark,
        }

    lum_d = arr_d[..., 0] * 0.299 + arr_d[..., 1] * 0.587 + arr_d[..., 2] * 0.114
    sil_luma = lum_d[sil_mask]
    mean_luma = float(np.mean(sil_luma))
    p90_luma = float(np.percentile(sil_luma, 90))
    bright_pct = float(np.mean(sil_luma >= 85.0)) * 100.0

    # Weighted readability score (0..100): combines base brightness + bright Fullbright accent coverage
    score = min(100.0, max(0.0, mean_luma * 1.15 + p90_luma * 0.30 + bright_pct * 1.4))
    if score >= 72.0:
        grade = "Отличная (хорошо виден даже в темноте)"
    elif score >= 45.0:
        grade = "Средняя (читается нормально)"
    else:
        grade = "Опасно тёмный (сливается в тоннелях!)"

    fairplay = None
    try:
        fairplay = analyze_player_hitbox_fairplay(mdl)
    except Exception:
        pass

    return {
        "visibility_score": round(score, 1),
        "grade": grade,
        "mean_dark_luma": round(mean_luma, 1),
        "p90_dark_luma": round(p90_luma, 1),
        "bright_accent_pct": round(bright_pct, 1),
        "silhouette_pixels": sil_px,
        "fairplay_ok": fairplay.get("fair", True) if isinstance(fairplay, dict) else None,
        "dark_preview": img_dark,
    }


def _build_accent_overlay_for_texture(
    base_rgba: np.ndarray,
    color_rgb: tuple[int, int, int],
    secondary_rgb: tuple[int, int, int],
    pattern_mode: str = "neon_rim_contour",
    coverage: float = 0.22,
) -> np.ndarray | None:
    """Create a sharp, tasteful RGBA accent overlay mask for a player texture without covering faces/skin."""
    h, w = base_rgba.shape[:2]
    im_gray = Image.fromarray(base_rgba[..., :3], mode="RGB").convert("L")

    # Compute high-contrast structural edges (armor seams, vest straps, pouches, helmet rim)
    edges = np.asarray(im_gray.filter(ImageFilter.FIND_EDGES), dtype=np.float32)
    # Suppress 2px border artifact from FIND_EDGES
    edges[:2, :] = 0
    edges[-2:, :] = 0
    edges[:, :2] = 0
    edges[:, -2:] = 0

    cov = max(0.06, min(0.55, float(coverage)))
    mask = np.zeros((h, w), dtype=bool)

    if pattern_mode == "tactical_bands":
        # Clean horizontal/diagonal tactical stripes across mid-torso UV zone + subtle seam edge
        yy, xx = np.mgrid[0:h, 0:w]
        band_h = max(3, int(h * 0.035))
        b1 = (yy >= int(h * 0.26)) & (yy < int(h * 0.26) + band_h)
        b2 = (yy >= int(h * 0.54)) & (yy < int(h * 0.54) + band_h)
        thr = float(np.percentile(edges, max(60.0, 100.0 - cov * 50.0)))
        mask = b1 | b2 | (edges > max(28.0, thr))
    elif pattern_mode == "visor_and_edges":
        lum = np.asarray(im_gray, dtype=np.float32)
        thr_e = float(np.percentile(edges, max(65.0, 100.0 - cov * 75.0)))
        # Highlight seams especially inside dark areas (lum < 95)
        mask = (edges > max(24.0, thr_e)) & (lum < 115.0)
        if int(np.sum(mask)) < max(32, int(h * w * 0.02)):
            mask = edges > max(22.0, thr_e)
    else:
        # neon_rim_contour: crisp glowing seam contour lines following armor/clothing panels
        thr = float(np.percentile(edges, max(55.0, 100.0 - cov * 85.0)))
        mask = edges > max(26.0, thr)

    # Keep only opaque pixels of base texture
    mask &= (base_rgba[..., 3] >= 128)
    if int(np.sum(mask)) < 24:
        return None

    out = np.zeros((h, w, 4), dtype=np.uint8)
    # Blend primary & secondary vertically for pro tournament look
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    r_ch = (color_rgb[0] * (1.0 - ys) + secondary_rgb[0] * ys).astype(np.uint8)
    g_ch = (color_rgb[1] * (1.0 - ys) + secondary_rgb[1] * ys).astype(np.uint8)
    b_ch = (color_rgb[2] * (1.0 - ys) + secondary_rgb[2] * ys).astype(np.uint8)
    out[..., 0] = np.broadcast_to(r_ch, (h, w))
    out[..., 1] = np.broadcast_to(g_ch, (h, w))
    out[..., 2] = np.broadcast_to(b_ch, (h, w))
    out[..., 3] = np.where(mask, 255, 0).astype(np.uint8)
    return out


def apply_team_readability_accents_mdl(
    mdl_path: str | Path,
    out_mdl_path: str | Path,
    *,
    team_preset: str = "ct_cyan",
    pattern_mode: str = "neon_rim_contour",
    coverage: float = 0.22,
    offset_units: float = 0.14,
    protect_face_and_hands: bool = True,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    Add a non-destructive Fullbright team-accent overlay mesh onto a player .mdl
    (base textures stay 100% untouched!) and return Before/After dark visibility metrics.
    """
    src_p = Path(mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    mdl = parse_mdl(src_p, decode_animations=False)

    before_vis = analyze_skin_dark_visibility(mdl)
    preset = TEAM_ACCENT_PRESETS.get(team_preset, TEAM_ACCENT_PRESETS["ct_cyan"])

    skip_tokens = ("face", "head", "eye", "teeth", "mouth", "skin", "hand", "finger", "glove", "chrome")
    canvases: dict[int, np.ndarray] = {}
    for t in mdl.textures:
        low = t.name.lower()
        if protect_face_and_hands and any(k in low for k in skip_tokens):
            continue
        if t.width < 32 or t.height < 32:
            continue
        ov = _build_accent_overlay_for_texture(
            t.to_rgba_array(),
            preset["color_rgb"],
            preset["secondary_rgb"],
            pattern_mode=pattern_mode,
            coverage=coverage,
        )
        if ov is not None:
            canvases[t.index] = ov

    # Fallback if every texture matched skip_tokens (e.g., single-atlas player skin)
    if not canvases and mdl.textures:
        biggest = max(mdl.textures, key=lambda tx: tx.width * tx.height)
        ov = _build_accent_overlay_for_texture(
            biggest.to_rgba_array(),
            preset["color_rgb"],
            preset["secondary_rgb"],
            pattern_mode=pattern_mode,
            coverage=coverage,
        )
        if ov is not None:
            canvases[biggest.index] = ov

    if not canvases:
        raise ValueError("Не удалось построить слой подсветки для данной модели.")

    layer = OverlayLayerSpec(
        name=f"team_accent_{team_preset}",
        material_key=preset["material_key"],
        offset_units=float(offset_units),
        canvases=canvases,
    )
    baked = bake_overlay_layers_binary_mdl(
        src_p, [layer], out_p, create_backup=create_backup,
    )
    after_vis = analyze_skin_dark_visibility(out_p)

    return {
        "out_mdl_path": str(out_p),
        "team_preset": team_preset,
        "pattern_mode": pattern_mode,
        "accented_textures": len(canvases),
        "before_visibility": before_vis["visibility_score"],
        "after_visibility": after_vis["visibility_score"],
        "visibility_gain": round(after_vis["visibility_score"] - before_vis["visibility_score"], 1),
        "before_grade": before_vis["grade"],
        "after_grade": after_vis["grade"],
        "before_preview": before_vis["dark_preview"],
        "after_preview": after_vis["dark_preview"],
        "bake_info": baked,
    }
