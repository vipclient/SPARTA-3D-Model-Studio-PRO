"""SPARTA Sprite Studio PRO Core Engine (v1.9.0) — Ultra-Simple GoldSrc .spr Creator & Editor.

Designed specifically for CS 1.6 server admins and modders:
  1. 1-click CS 1.6 Use-Case Presets (Map Preview Pack, Head VIP/Clan Icon, Glow/Laser FX,
     Wall Ad Banner, Ranks/Killmarks, Weapon HUD).
  2. Automatic Map Preview Card Builder: turn any folder of map screenshots (de_dust2.jpg,
     de_inferno.png, ...) into a polished, uniform, labeled multi-frame GoldSrc .spr +
     ready-to-use server frame index (.ini / AMXX snippet) in 2 clicks!
  3. Connected-component Corner/Color Background Removal (never punches holes inside logos!)
     + zero-#0000FF defringed SPR_ALPHTEST quantization.
  4. Built-in 6-Effect Animation Generator: turn any single logo or text into a smooth
     8-24 frame animated CS 1.6 sprite (Pulse Glow, Gold Shine Sweep, Float Bob, RGB Neon,
     3D Coin Spin, Flash Burst).
  5. Live in-game background simulator (Checkerboard, de_dust2 daylight, dark tunnel, CS HUD)
     with authentic 256-color GoldSrc preview.
"""

from __future__ import annotations

import math
import re
import struct
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps
from scipy import ndimage

from sparta_studio.app_info import atomic_write_bytes
from sparta_studio.core.paint_decal import AVAILABLE_FONTS, load_ttf_font, render_text_stamp_rgba
from sparta_studio.core.spr_v2 import SprFile, parse_spr
from sparta_studio.core.v16_tools import clean_masked_png_to_goldsrc


# ---------------------------------------------------------------------------
# 1-Click Beginner CS 1.6 Sprite Presets (Zero Need to Memorize GoldSrc Flags)
# ---------------------------------------------------------------------------

SPRITE_USECASE_PRESETS: dict[str, dict[str, Any]] = {
    "map_preview": {
        "name_ru": "🗺️ Фото карт (Map Preview)",
        "hint_ru": "Пак превью карт для голосования (MapChooser): 1 кадр = 1 карта (256×160, сочные цвета, рамка + подпись).",
        "spr_type": 2,      # VP_PARALLEL
        "tex_format": 0,    # SPR_NORMAL
        "width": 256,
        "height": 160,
        "fit_mode": "cover",
        "dither": True,
        "preview_bg": "cs_hud",
    },
    "head_icon": {
        "name_ru": "👑 Иконка VIP / Клан",
        "hint_ru": "Иконка над головой игрока (VIP, Админ, Девушка, Клан): прозрачный фон без синей каймы #0000FF.",
        "spr_type": 2,      # VP_PARALLEL (always faces player)
        "tex_format": 3,    # SPR_ALPHTEST
        "width": 128,
        "height": 128,
        "fit_mode": "contain",
        "dither": False,
        "preview_bg": "dust2",
    },
    "glow_fx": {
        "name_ru": "✨ Свечение / Эффект / Прицел",
        "hint_ru": "Светящийся эффект, аура, вспышка, лазер или прицел: чёрный фон становится на 100% прозрачным в CS 1.6!",
        "spr_type": 2,      # VP_PARALLEL
        "tex_format": 1,    # SPR_ADDITIVE
        "width": 128,
        "height": 128,
        "fit_mode": "contain",
        "dither": False,
        "preview_bg": "dark_tunnel",
    },
    "wall_banner": {
        "name_ru": "📢 Баннер на стену карты",
        "hint_ru": "Реклама сайта/Telegram на стене карты (de_dust2 и др.): ориентированный спрайт 256×128.",
        "spr_type": 3,      # ORIENTED
        "tex_format": 0,    # SPR_NORMAL
        "width": 256,
        "height": 128,
        "fit_mode": "cover",
        "dither": True,
        "preview_bg": "dust2",
    },
    "ranks_killmark": {
        "name_ru": "🏅 Ранги / Killmark (пак)",
        "hint_ru": "Серия званий, рангов AES/CSStatsX или килл-марок в 1 файле .spr с прозрачным фоном.",
        "spr_type": 2,      # VP_PARALLEL
        "tex_format": 3,    # SPR_ALPHTEST
        "width": 128,
        "height": 128,
        "fit_mode": "contain",
        "dither": False,
        "preview_bg": "cs_hud",
    },
}

MAP_CARD_STYLES: dict[str, dict[str, Any]] = {
    "sparta_gold": {
        "name_ru": "SPARTA Золото (Премиум)",
        "accent": (245, 197, 66),
        "text": (255, 255, 255),
        "badge_bg": (18, 22, 32, 210),
        "grad_rgb": (10, 13, 20),
        "border_px": 3,
    },
    "cyber_blue": {
        "name_ru": "Кибер Неон (Синий)",
        "accent": (56, 189, 248),
        "text": (240, 250, 255),
        "badge_bg": (8, 22, 38, 215),
        "grad_rgb": (6, 14, 28),
        "border_px": 3,
    },
    "crimson_pro": {
        "name_ru": "Красный CS / VIP",
        "accent": (239, 68, 68),
        "text": (255, 248, 240),
        "badge_bg": (38, 10, 14, 215),
        "grad_rgb": (24, 8, 12),
        "border_px": 3,
    },
    "clean_minimal": {
        "name_ru": "Минимализм (Чистое фото + подпись)",
        "accent": (230, 235, 245),
        "text": (255, 255, 255),
        "badge_bg": (12, 14, 18, 175),
        "grad_rgb": (8, 10, 14),
        "border_px": 1,
    },
    "none": {
        "name_ru": "Без рамки и подписи (только фото)",
        "accent": (0, 0, 0),
        "text": (255, 255, 255),
        "badge_bg": (0, 0, 0, 0),
        "grad_rgb": (0, 0, 0),
        "border_px": 0,
    },
}

SPRITE_ANIM_EFFECTS: dict[str, dict[str, str]] = {
    "pulse_glow": {
        "name_ru": "✨ Пульсация + Неоновое свечение",
        "desc_ru": "Плавное дыхание размера и пульсирующая аура — идеально для VIP/Админ иконок.",
    },
    "gold_shine": {
        "name_ru": "⚡ Золотой бегущий блик",
        "desc_ru": "Эффектный диагональный световой блик, пробегающий по логотипу или тексту.",
    },
    "float_bob": {
        "name_ru": "🎈 Плавное парение вверх-вниз",
        "desc_ru": "Мягкое левитирование с лёгким покачиванием — классика CS 1.6 иконок над головой.",
    },
    "rainbow_rgb": {
        "name_ru": "🌈 RGB-перелив (Неон)",
        "desc_ru": "Бесшовный цветовой цикл по всем оттенкам радуги (отлично на тёмных картах).",
    },
    "coin_spin": {
        "name_ru": "🪙 3D-вращение (Монетка)",
        "desc_ru": "Плавный объёмный поворот вокруг вертикальной оси с блеском — супер для эмблем кланов.",
    },
    "flash_burst": {
        "name_ru": "💥 Вспышка + Энерго-кольцо",
        "desc_ru": "Расходящееся светящееся кольцо и вспышка — идеально для Killmark / Hitmarker / Бонусов.",
    },
}

SPRITE_BG_MODES: dict[str, str] = {
    "auto_corner": "Авто по краям (умная вырезка фона)",
    "black_to_alpha": "Убрать чёрный фон (для неона/огня)",
    "white_to_alpha": "Убрать белый фон",
    "chroma_green": "Убрать зелёный фон (хромакей)",
}

SPRITESHEET_PRESETS: list[tuple[str, int, int]] = [
    ("4 × 4 (16 кадров — взрывы / огонь)", 4, 4),
    ("5 × 5 (25 кадров — длинный эффект)", 5, 5),
    ("8 × 2 (16 кадров — горизонтальная лента)", 8, 2),
    ("4 × 2 (8 кадров — быстрый эффект)", 4, 2),
    ("3 × 3 (9 кадров — монетка / аура)", 3, 3),
    ("8 × 1 (8 кадров в ряд)", 8, 1),
    ("6 × 1 (6 кадров в ряд)", 6, 1),
]

SPRITE_RECOLOR_PRESETS: dict[str, dict[str, Any]] = {
    "sparta_gold": {"name_ru": "Золото", "hex": "#FFBF1A", "strength": 0.94, "sat": 1.32, "bright": 1.08},
    "t_red": {"name_ru": "T Красн.", "hex": "#FF2A2A", "strength": 0.94, "sat": 1.30, "bright": 1.05},
    "ct_blue": {"name_ru": "CT Синий", "hex": "#1AA3FF", "strength": 0.94, "sat": 1.25, "bright": 1.06},
    "vip_purple": {"name_ru": "VIP Фиол.", "hex": "#C83BFF", "strength": 0.94, "sat": 1.28, "bright": 1.06},
    "toxic_green": {"name_ru": "ZM Зелён.", "hex": "#28E84B", "strength": 0.94, "sat": 1.30, "bright": 1.06},
    "ice_cyan": {"name_ru": "Циан", "hex": "#1EEBFF", "strength": 0.94, "sat": 1.25, "bright": 1.06},
}

SPRITE_ORIGIN_PRESETS: dict[str, str] = {
    "center": "По центру (карты / взрывы / баннеры)",
    "bottom": "По низу (иконка над головой VIP / на полу)",
    "top": "По верху (подвесной эффект)",
}


# ---------------------------------------------------------------------------
# Smart Image Fitting & Map Preview Card Stylizer
# ---------------------------------------------------------------------------

def fit_image_to_sprite_canvas(
    img: Image.Image,
    target_w: int,
    target_h: int,
    fit_mode: str = "cover",
    bg_rgba: tuple[int, int, int, int] = (0, 0, 0, 0),
) -> Image.Image:
    """Resize/crop any image cleanly into GoldSrc sprite dimensions without distortion."""
    tw = max(8, (int(target_w) // 2) * 2)
    th = max(8, (int(target_h) // 2) * 2)
    src = img.convert("RGBA")
    if src.size == (tw, th):
        return src.copy()

    if fit_mode == "cover":
        return ImageOps.fit(src, (tw, th), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
    if fit_mode == "contain":
        fitted = ImageOps.contain(src, (tw, th), method=Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (tw, th), bg_rgba)
        ox = (tw - fitted.width) // 2
        oy = (th - fitted.height) // 2
        canvas.paste(fitted, (ox, oy), fitted)
        return canvas
    return src.resize((tw, th), Image.Resampling.LANCZOS)


def clean_map_label_from_filename(raw_name: str) -> str:
    """Turn 'de_dust2_2x2.jpg' or '01_de_inferno' into a crisp map label 'DE_DUST2_2X2'."""
    stem = Path(raw_name).stem.strip()
    stem = re.sub(r"^\d+[\s_\-\.]+", "", stem)
    stem = re.sub(r"\s+", "_", stem).strip("_")
    return (stem or Path(raw_name).stem or "MAP").upper()


def style_map_preview_card(
    img: Image.Image,
    map_label: str,
    width: int = 256,
    height: int = 160,
    style_key: str = "sparta_gold",
    top_tag: str = "",
    font_key: str = "Impact (Жирный игровой)",
    enhance_photo: bool = True,
) -> Image.Image:
    """
    Transform ANY map screenshot into a sharp, uniform, CS 1.6-ready Map Preview Card:
    - Smart center-crop (zero stretching) + gentle contrast/sharpness boost for 256-color clarity
    - Smooth bottom dark vignette gradient for 100% readable title
    - Auto-sized bold map name + optional top server tag + crisp accent frame
    """
    st = MAP_CARD_STYLES.get(style_key, MAP_CARD_STYLES["sparta_gold"])
    card = fit_image_to_sprite_canvas(img, width, height, fit_mode="cover", bg_rgba=(12, 14, 20, 255))

    if enhance_photo:
        rgb = card.convert("RGB")
        rgb = ImageEnhance.Contrast(rgb).enhance(1.10)
        rgb = ImageEnhance.Color(rgb).enhance(1.12)
        rgb = ImageEnhance.Sharpness(rgb).enhance(1.18)
        card = rgb.convert("RGBA")

    if style_key == "none":
        return card

    w, h = card.size
    gr, gg, gb = st["grad_rgb"]
    acc_r, acc_g, acc_b = st["accent"]
    txt_r, txt_g, txt_b = st["text"]

    # Bottom gradient scrim (bottom 42% of card) for crystal-clear map name readability
    grad_h = max(24, int(round(h * 0.44)))
    grad = np.zeros((h, w, 4), dtype=np.uint8)
    y_start = h - grad_h
    t = np.linspace(0.0, 1.0, grad_h, dtype=np.float32)[:, None]
    alpha_band = np.clip((t ** 1.35) * 225.0, 0, 230).astype(np.uint8)
    grad[y_start:, :, 0] = gr
    grad[y_start:, :, 1] = gg
    grad[y_start:, :, 2] = gb
    grad[y_start:, :, 3] = alpha_band
    card = Image.alpha_composite(card, Image.fromarray(grad, mode="RGBA"))

    draw = ImageDraw.Draw(card)

    # Crisp accent border + subtle inner highlight
    bw = int(st["border_px"])
    if bw > 0:
        for b_i in range(bw):
            draw.rectangle([b_i, b_i, w - 1 - b_i, h - 1 - b_i], outline=(acc_r, acc_g, acc_b, 255))

    # Optional top server badge (e.g. "CS-SPARTA.COM")
    tag_clean = (top_tag or "").strip()
    if tag_clean:
        tag_sz = max(9, min(16, int(round(h * 0.085))))
        t_font = load_ttf_font("Segoe UI Bold", tag_sz)
        tb = draw.textbbox((0, 0), tag_clean, font=t_font)
        tw_t = tb[2] - tb[0]
        th_t = tb[3] - tb[1]
        pad_x, pad_y = 6, 3
        bx0 = bw + 4
        by0 = bw + 4
        bx1 = min(w - bw - 4, bx0 + tw_t + pad_x * 2)
        by1 = min(h // 2, by0 + th_t + pad_y * 2)
        draw.rounded_rectangle([bx0, by0, bx1, by1], radius=4, fill=st["badge_bg"], outline=(acc_r, acc_g, acc_b, 220), width=1)
        draw.text((bx0 + pad_x - tb[0], by0 + pad_y - tb[1]), tag_clean, font=t_font, fill=(acc_r, acc_g, acc_b, 255))

    # Auto-fit map label along the bottom center (never overflows left/right!)
    label = (map_label or "").strip()
    if label:
        max_text_w = max(24, w - (bw + 10) * 2)
        font_sz = max(12, int(round(h * 0.175)))
        font = load_ttf_font(font_key, font_sz)
        stroke_w = max(1, font_sz // 12)
        while font_sz > 10:
            bb = draw.textbbox((0, 0), label, font=font, stroke_width=stroke_w)
            if (bb[2] - bb[0]) <= max_text_w:
                break
            font_sz -= 1
            font = load_ttf_font(font_key, font_sz)
            stroke_w = max(1, font_sz // 12)
        bb = draw.textbbox((0, 0), label, font=font, stroke_width=stroke_w)
        tw_l = bb[2] - bb[0]
        th_l = bb[3] - bb[1]
        tx = int(round((w - tw_l) * 0.5 - bb[0]))
        ty = int(round(h - bw - th_l - max(6, int(h * 0.055)) - bb[1]))
        # Subtle accent underline bar beneath title
        bar_y = h - bw - 3
        draw.rectangle([bw + 8, bar_y - 1, w - bw - 8, bar_y], fill=(acc_r, acc_g, acc_b, 210))
        # Shadow + crisp stroked text
        draw.text((tx + 1, ty + 2), label, font=font, fill=(0, 0, 0, 210))
        draw.text(
            (tx, ty), label, font=font,
            fill=(txt_r, txt_g, txt_b, 255),
            stroke_width=stroke_w, stroke_fill=(10, 12, 18, 255),
        )

    return card


# ---------------------------------------------------------------------------
# 1-Click Magic Background Removal (Connected-Component Safe + Edge Defringe)
# ---------------------------------------------------------------------------

def remove_sprite_background(
    img: Image.Image,
    mode: str = "auto_corner",
    tolerance: int = 38,
    soft_feather: bool = False,
) -> Image.Image:
    """
    Remove solid/gradient backgrounds cleanly for CS 1.6 sprites:
    - 'auto_corner': samples border corners and removes ONLY outer connected background pixels
      so white/black details INSIDE the logo/text are never punched out!
    - 'black_to_alpha': turns black/dark pixels transparent (smooth luminance alpha for glow/FX).
    - 'white_to_alpha': turns white/bright background pixels transparent (connected from edges).
    - 'chroma_green': removes green-screen background.
    """
    rgba = img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8).copy()
    h, w = arr.shape[:2]
    rgb = arr[..., :3].astype(np.float32)
    alpha = arr[..., 3].astype(np.uint8)
    tol = float(max(4, min(140, int(tolerance))))

    if mode == "black_to_alpha":
        lum = np.max(rgb, axis=2)
        if soft_feather:
            new_a = np.clip((lum - tol * 0.35) / max(1.0, tol * 1.4) * 255.0, 0.0, 255.0).astype(np.uint8)
            arr[..., 3] = np.minimum(alpha, new_a)
        else:
            arr[lum <= tol, 3] = 0
        return Image.fromarray(arr, mode="RGBA")

    if mode == "chroma_green":
        # Green dominates red & blue strongly
        g_dom = rgb[..., 1] - np.maximum(rgb[..., 0], rgb[..., 2])
        bg_mask = (g_dom > max(18.0, 70.0 - tol * 0.55)) & (rgb[..., 1] > 60.0)
        arr[bg_mask, 3] = 0
        # Despill subtle green fringe on remaining edge pixels
        edge = ndimage.binary_dilation(bg_mask, iterations=2) & (~bg_mask)
        if np.any(edge):
            g_cap = np.maximum(rgb[..., 0], rgb[..., 2])
            arr[edge, 1] = np.minimum(arr[edge, 1], g_cap[edge].astype(np.uint8))
        return Image.fromarray(arr, mode="RGBA")

    if mode == "white_to_alpha":
        ref_colors = [np.array([255.0, 255.0, 255.0], dtype=np.float32)]
    else:
        # 'auto_corner': sample 4 corners (3x3 patch medians) to handle slight JPEG noise
        csz = max(1, min(4, min(w, h) // 8))
        corners = [
            rgb[:csz, :csz].reshape(-1, 3),
            rgb[:csz, w - csz :].reshape(-1, 3),
            rgb[h - csz :, :csz].reshape(-1, 3),
            rgb[h - csz :, w - csz :].reshape(-1, 3),
        ]
        ref_colors = [np.median(c, axis=0).astype(np.float32) for c in corners]

    # Build candidate mask matching ANY sampled corner color within Euclidean distance `tol`
    cand = np.zeros((h, w), dtype=bool)
    tol_sq = (tol * 1.55) ** 2
    for rc in ref_colors:
        d2 = np.sum((rgb - rc[None, None, :]) ** 2, axis=2)
        cand |= (d2 <= tol_sq)
    cand |= (alpha < 20)

    # Flood-fill strictly from outer border pixels so interior details remain 100% intact!
    labeled, n_comp = ndimage.label(cand)
    if n_comp > 0:
        border_labels = set(np.unique(labeled[0, :]).tolist())
        border_labels.update(np.unique(labeled[-1, :]).tolist())
        border_labels.update(np.unique(labeled[:, 0]).tolist())
        border_labels.update(np.unique(labeled[:, -1]).tolist())
        border_labels.discard(0)
        if border_labels:
            bg_connected = np.isin(labeled, list(border_labels))
            arr[bg_connected, 3] = 0
            if soft_feather:
                # 1-pixel anti-alias edge softening on adjacent opaque border
                near_bg = ndimage.binary_dilation(bg_connected, iterations=1) & (~bg_connected)
                arr[near_bg, 3] = np.minimum(arr[near_bg, 3], 185)

    return Image.fromarray(arr, mode="RGBA")


# ---------------------------------------------------------------------------
# From-Scratch Text / Logo Sprite Creator + 6-Effect Animation Generator
# ---------------------------------------------------------------------------

def create_text_sprite_frame(
    text: str,
    width: int = 256,
    height: int = 128,
    font_key: str = "Impact (Жирный игровой)",
    color_hex: str = "#F5C542",
    stroke_hex: str = "#111111",
    style: str = "metallic",
    bg_enabled: bool = False,
    bg_hex: str = "#101624",
    bg_border_hex: str = "#F5C542",
) -> Image.Image:
    """Create a razor-sharp text/banner sprite frame from scratch without Photoshop."""
    stamp = render_text_stamp_rgba(
        text=text or "SPARTA",
        font_key=font_key,
        font_size=max(24, min(72, int(round(height * 0.46)))),
        color_hex=color_hex,
        stroke_width=3,
        stroke_hex=stroke_hex,
        shadow=True,
        style=style,
        bg_enabled=bg_enabled,
        bg_hex=bg_hex,
        bg_opacity=0.88,
        bg_border_hex=bg_border_hex,
        bg_border_width=2,
    )
    pad_w = max(8, width - 12)
    pad_h = max(8, height - 12)
    fitted = ImageOps.contain(stamp, (pad_w, pad_h), method=Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    canvas.paste(fitted, ((width - fitted.width) // 2, (height - fitted.height) // 2), fitted)
    return canvas


def generate_animated_sprite_frames(
    base_img: Image.Image,
    effect_key: str = "pulse_glow",
    num_frames: int = 12,
    width: int = 128,
    height: int = 128,
    fit_mode: str = "contain",
    accent_rgb: tuple[int, int, int] = (245, 197, 66),
) -> list[Image.Image]:
    """
    Turn ANY single RGBA image (logo, VIP icon, map card, text) into a seamless looping
    animated sprite sequence (8..24 frames) ready to compile straight into GoldSrc .spr!
    """
    n = max(4, min(32, int(num_frames)))
    tw = max(16, (int(width) // 2) * 2)
    th = max(16, (int(height) // 2) * 2)
    base = fit_image_to_sprite_canvas(base_img, tw, th, fit_mode=fit_mode, bg_rgba=(0, 0, 0, 0))
    frames: list[Image.Image] = []

    for fi in range(n):
        phase = fi / float(n)  # [0, 1) seamless loop
        ang = phase * 2.0 * math.pi
        wave = 0.5 + 0.5 * math.sin(ang)  # 0..1 smooth

        if effect_key == "pulse_glow":
            sc = 0.86 + 0.14 * wave
            nw = max(4, int(round(tw * sc)))
            nh = max(4, int(round(th * sc)))
            scaled = base.resize((nw, nh), Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
            ox, oy = (tw - nw) // 2, (th - nh) // 2
            # Glowing silhouette aura underneath
            a_ch = scaled.getchannel("A")
            aura = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
            tint = Image.new("RGBA", (nw, nh), (*accent_rgb, int(round(90 + 140 * wave))))
            aura.paste(tint, (ox, oy), a_ch)
            aura = aura.filter(ImageFilter.GaussianBlur(radius=max(1.5, min(tw, th) * (0.03 + 0.04 * wave))))
            canvas = Image.alpha_composite(canvas, aura)
            fg = ImageEnhance.Brightness(scaled).enhance(0.95 + 0.25 * wave)
            canvas.paste(fg, (ox, oy), fg)
            frames.append(canvas)

        elif effect_key == "gold_shine":
            arr = np.asarray(base, dtype=np.float32).copy()
            yy, xx = np.mgrid[0:th, 0:tw]
            # Diagonal sweep coordinate across image
            diag = (xx / float(max(1, tw))) * 0.82 + (yy / float(max(1, th))) * 0.35
            center = -0.08 + phase * 1.32
            band = np.exp(-((diag - center) ** 2) / 0.011)
            a_mask = (arr[..., 3] > 20).astype(np.float32)
            glow = (band * a_mask)[..., None]
            shine_col = np.array([255.0, 240.0, 175.0], dtype=np.float32)
            arr[..., :3] = np.clip(arr[..., :3] + glow * (shine_col * 0.78), 0.0, 255.0)
            frames.append(Image.fromarray(arr.astype(np.uint8), mode="RGBA"))

        elif effect_key == "float_bob":
            amp_y = max(2.0, th * 0.075)
            dy = int(round(math.sin(ang) * amp_y))
            tilt = math.sin(ang) * 5.5
            # Slight shrink so bobbing never clips top/bottom border
            inner = base.resize((max(4, int(tw * 0.88)), max(4, int(th * 0.88))), Image.Resampling.LANCZOS)
            rot = inner.rotate(tilt, expand=True, resample=Image.Resampling.BICUBIC)
            canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
            ox = (tw - rot.width) // 2
            oy = (th - rot.height) // 2 + dy
            canvas.paste(rot, (ox, oy), rot)
            frames.append(canvas)

        elif effect_key == "rainbow_rgb":
            arr = np.asarray(base, dtype=np.uint8)
            hsv_img = base.convert("RGB").convert("HSV")
            h_arr = np.asarray(hsv_img, dtype=np.uint8).copy()
            shift = int(round(phase * 255.0))
            h_arr[..., 0] = ((h_arr[..., 0].astype(np.int32) + shift) % 256).astype(np.uint8)
            # Boost saturation slightly so neutral/white areas also show subtle neon tint
            h_arr[..., 1] = np.clip(h_arr[..., 1].astype(np.int32) + 45, 0, 255).astype(np.uint8)
            re_rgb = Image.fromarray(h_arr, mode="HSV").convert("RGB")
            out = np.concatenate([np.asarray(re_rgb, dtype=np.uint8), arr[..., 3:4]], axis=2)
            frames.append(Image.fromarray(out, mode="RGBA"))

        elif effect_key == "coin_spin":
            cos_a = math.cos(ang)
            w_sc = max(0.10, abs(cos_a))
            nw = max(4, int(round(tw * w_sc)))
            # Keep text/emblem readable from both sides while shading edge turn in 3D
            sq = base.resize((nw, th), Image.Resampling.LANCZOS)
            bright = 0.68 + 0.44 * abs(cos_a)
            sq = ImageEnhance.Brightness(sq).enhance(bright)
            canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
            canvas.paste(sq, ((tw - nw) // 2, 0), sq)
            frames.append(canvas)

        else:  # flash_burst
            canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
            ring = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
            rd = ImageDraw.Draw(ring)
            r_max = min(tw, th) * 0.47
            r_cur = max(4.0, r_max * (0.20 + 0.80 * phase))
            ring_a = int(round((1.0 - phase) * 235.0))
            cx, cy = tw * 0.5, th * 0.5
            rd.ellipse(
                [cx - r_cur, cy - r_cur, cx + r_cur, cy + r_cur],
                outline=(*accent_rgb, ring_a),
                width=max(2, int(round(min(tw, th) * 0.055 * (1.0 - 0.5 * phase)))),
            )
            ring = ring.filter(ImageFilter.GaussianBlur(radius=max(1.0, min(tw, th) * 0.02)))
            canvas = Image.alpha_composite(canvas, ring)
            sc = 0.88 + 0.12 * math.sin(phase * math.pi)
            nw, nh = max(4, int(round(tw * sc))), max(4, int(round(th * sc)))
            fg = base.resize((nw, nh), Image.Resampling.LANCZOS)
            fg = ImageEnhance.Brightness(fg).enhance(1.0 + 0.45 * max(0.0, 1.0 - phase * 2.5))
            canvas.paste(fg, ((tw - nw) // 2, (th - nh) // 2), fg)
            frames.append(canvas)

    return frames


# ---------------------------------------------------------------------------
# Feature 1 (v2.0): Sprite Sheet Slicer (4x4 / 5x5 / NxM -> Frames)
# ---------------------------------------------------------------------------

def draw_spritesheet_grid_overlay(
    img: Image.Image,
    cols: int,
    rows: int,
    pad_px: int = 0,
) -> Image.Image:
    """Draw a clear golden cut-grid + frame numbers over a sprite sheet image for live preview."""
    c = max(1, min(32, int(cols)))
    r = max(1, min(32, int(rows)))
    out = img.convert("RGBA").copy()
    w, h = out.size
    draw = ImageDraw.Draw(out)
    cw = w / float(c)
    ch = h / float(r)
    font = load_ttf_font("Arial Bold", max(10, min(16, int(min(cw, ch) * 0.24))))

    for i in range(1, c):
        x = int(round(i * cw))
        draw.line([(x, 0), (x, h - 1)], fill=(255, 200, 50, 225), width=max(1, w // 260))
    for j in range(1, r):
        y = int(round(j * ch))
        draw.line([(0, y), (w - 1, y)], fill=(255, 200, 50, 225), width=max(1, h // 260))
    draw.rectangle([0, 0, w - 1, h - 1], outline=(56, 210, 255, 235), width=max(1, min(w, h) // 180))

    idx = 0
    for j in range(r):
        for i in range(c):
            x0 = int(round(i * cw)) + max(0, int(pad_px))
            y0 = int(round(j * ch)) + max(0, int(pad_px))
            if pad_px > 0:
                x1 = max(x0 + 1, int(round((i + 1) * cw)) - int(pad_px) - 1)
                y1 = max(y0 + 1, int(round((j + 1) * ch)) - int(pad_px) - 1)
                draw.rectangle([x0, y0, x1, y1], outline=(70, 240, 150, 180), width=1)
            if c * r <= 64 and cw >= 18 and ch >= 16:
                draw.text((x0 + 3, y0 + 2), str(idx), font=font, fill=(255, 235, 110, 240), stroke_width=1, stroke_fill=(10, 12, 18, 240))
            idx += 1
    return out


def slice_spritesheet_to_frames(
    img: Image.Image,
    cols: int = 4,
    rows: int = 4,
    skip_empty: bool = True,
    pad_px: int = 0,
    auto_bg_mode: str | None = None,
    bg_tolerance: int = 36,
) -> list[Image.Image]:
    """Slice a cols x rows sprite sheet (row-major order) into individual RGBA frames."""
    c = max(1, min(32, int(cols)))
    r = max(1, min(32, int(rows)))
    src = img.convert("RGBA")
    w, h = src.size
    if w < c or h < r:
        raise ValueError(f"Картинка ({w}×{h}) слишком мала для сетки {c}×{r}.")

    cw = w / float(c)
    ch = h / float(r)
    pad = max(0, int(pad_px))
    frames: list[Image.Image] = []

    for j in range(r):
        for i in range(c):
            x0 = int(round(i * cw)) + pad
            y0 = int(round(j * ch)) + pad
            x1 = int(round((i + 1) * cw)) - pad
            y1 = int(round((j + 1) * ch)) - pad
            if x1 <= x0 or y1 <= y0:
                continue
            tile = src.crop((x0, y0, x1, y1))
            if auto_bg_mode and auto_bg_mode != "none":
                tile = remove_sprite_background(tile, mode=auto_bg_mode, tolerance=bg_tolerance)
            if skip_empty:
                arr = np.asarray(tile, dtype=np.uint8)
                alpha_ok = int(np.count_nonzero(arr[..., 3] > 14))
                lum_ok = int(np.count_nonzero(np.max(arr[..., :3], axis=2) > 12))
                if alpha_ok < 4 or lum_ok < 4:
                    continue
            frames.append(tile)

    if not frames:
        raise ValueError("После нарезки сетки не осталось непустых кадров (попробуйте снять «Пропустить пустые»).")
    return frames


# ---------------------------------------------------------------------------
# Feature 3 (v2.0): Sprite Recolor & Color Correction (All Frames in 1 Click)
# ---------------------------------------------------------------------------

def _hex_to_rgb(color_hex: str) -> tuple[int, int, int]:
    s = (color_hex or "#F5C542").strip().lstrip("#")
    if len(s) != 6:
        return (245, 197, 66)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (245, 197, 66)


def recolor_sprite_frame(
    img: Image.Image,
    hue_shift_deg: float = 0.0,
    sat_mul: float = 1.0,
    bright_mul: float = 1.0,
    contrast_mul: float = 1.0,
    tint_hex: str | None = None,
    tint_strength: float = 0.0,
) -> Image.Image:
    """Non-destructive recolor & color grading for CS 1.6 sprites while keeping alpha 100% intact."""
    rgba = img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8)
    alpha = arr[..., 3:4].copy()
    rgb_im = Image.fromarray(arr[..., :3], mode="RGB")

    # 1. Hue shift in HSV space (clean wrap-around 0..255)
    if abs(float(hue_shift_deg)) >= 0.5:
        hsv = np.asarray(rgb_im.convert("HSV"), dtype=np.uint8).copy()
        shift = int(round((float(hue_shift_deg) / 360.0) * 256.0))
        hsv[..., 0] = ((hsv[..., 0].astype(np.int32) + shift) % 256).astype(np.uint8)
        rgb_im = Image.fromarray(hsv, mode="HSV").convert("RGB")

    # 2. Optional luminance-preserving colorize/tint (great for converting blue FX -> SPARTA gold/red!)
    ts = max(0.0, min(1.0, float(tint_strength)))
    if tint_hex and ts > 0.005:
        tr, tg, tb = _hex_to_rgb(tint_hex)
        rgb_f = np.asarray(rgb_im, dtype=np.float32) / 255.0
        # Use perceptual value (mix of luminance & max channel) so blue/red FX stay vividly bright when recolored!
        lum = np.clip(
            0.55 * (0.299 * rgb_f[..., 0] + 0.587 * rgb_f[..., 1] + 0.114 * rgb_f[..., 2])
            + 0.45 * np.max(rgb_f, axis=2),
            0.0,
            1.0,
        )[..., None]
        t_col = np.array([tr / 255.0, tg / 255.0, tb / 255.0], dtype=np.float32)[None, None, :]
        # Midtones adopt target color vibrantly while pure white highlights stay crisp
        tinted = np.where(
            lum < 0.78,
            (lum / 0.78) * t_col,
            t_col + ((lum - 0.78) / 0.22) * (1.0 - t_col),
        )
        blended = np.clip((1.0 - ts) * rgb_f + ts * tinted, 0.0, 1.0)
        rgb_im = Image.fromarray(np.round(blended * 255.0).astype(np.uint8), mode="RGB")

    # 3. Saturation / Brightness / Contrast
    if abs(float(sat_mul) - 1.0) >= 0.01:
        rgb_im = ImageEnhance.Color(rgb_im).enhance(max(0.0, min(2.5, float(sat_mul))))
    if abs(float(bright_mul) - 1.0) >= 0.01:
        rgb_im = ImageEnhance.Brightness(rgb_im).enhance(max(0.2, min(2.5, float(bright_mul))))
    if abs(float(contrast_mul) - 1.0) >= 0.01:
        rgb_im = ImageEnhance.Contrast(rgb_im).enhance(max(0.3, min(2.5, float(contrast_mul))))

    out_arr = np.concatenate([np.asarray(rgb_im, dtype=np.uint8), alpha], axis=2)
    return Image.fromarray(out_arr, mode="RGBA")


# ---------------------------------------------------------------------------
# Feature 4 (v2.0): GoldSrc Origin Anchor & Uniform Animation Auto-Crop
# ---------------------------------------------------------------------------

def compute_goldsrc_sprite_origin(
    width: int,
    height: int,
    origin_mode: str = "center",
    offset_x: int = 0,
    offset_y: int = 0,
) -> tuple[int, int]:
    """
    Compute exact GoldSrc IDSP v2 frame origin (ox, oy):
    In GoldSrc, frame pixels span X=[ox .. ox+w], Y=[oy-h .. oy] (Y points UP in world space).
      - 'center': ox = -w//2, oy =  h//2  (centered on entity origin)
      - 'bottom': ox = -w//2, oy =  h     (bottom edge sits strictly AT anchor — ideal above player head!)
      - 'top':    ox = -w//2, oy =  0     (top edge hangs from anchor)
    """
    w = max(2, int(width))
    h = max(2, int(height))
    ox = -(w // 2) + int(offset_x)
    if origin_mode == "bottom":
        oy = h + int(offset_y)
    elif origin_mode == "top":
        oy = int(offset_y)
    else:
        oy = (h // 2) + int(offset_y)
    return int(ox), int(oy)


def autocrop_sprite_frames(
    frames_rgba: list[Image.Image],
    padding_px: int = 2,
    alpha_thresh: int = 14,
    uniform_union: bool = True,
    additive_black: bool = False,
) -> list[Image.Image]:
    """
    Trim wasted empty transparent/black margins around sprite frames so icons look up to 2x sharper
    at the same GoldSrc pixel budget. When uniform_union=True and frames share size, uses one shared
    bounding box across all frames so animations never wobble or jitter!
    """
    if not frames_rgba:
        return []
    pad = max(0, int(padding_px))

    def _mask_bbox(im: Image.Image) -> tuple[int, int, int, int] | None:
        arr = np.asarray(im.convert("RGBA"), dtype=np.uint8)
        if additive_black:
            m = (np.max(arr[..., :3], axis=2) > alpha_thresh) & (arr[..., 3] > alpha_thresh)
        else:
            m = arr[..., 3] > alpha_thresh
        ys, xs = np.nonzero(m)
        if len(xs) == 0:
            return None
        return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1

    sizes = {im.size for im in frames_rgba}
    if uniform_union and len(sizes) == 1:
        w, h = next(iter(sizes))
        ux0, uy0, ux1, uy1 = w, h, 0, 0
        found = False
        for im in frames_rgba:
            bb = _mask_bbox(im)
            if bb is not None:
                found = True
                ux0 = min(ux0, bb[0])
                uy0 = min(uy0, bb[1])
                ux1 = max(ux1, bb[2])
                uy1 = max(uy1, bb[3])
        if not found:
            return [im.convert("RGBA").copy() for im in frames_rgba]
        box = (max(0, ux0 - pad), max(0, uy0 - pad), min(w, ux1 + pad), min(h, uy1 + pad))
        return [im.convert("RGBA").crop(box) for im in frames_rgba]

    out: list[Image.Image] = []
    for im in frames_rgba:
        rgba = im.convert("RGBA")
        bb = _mask_bbox(rgba)
        if bb is None:
            out.append(rgba.copy())
        else:
            w, h = rgba.size
            box = (max(0, bb[0] - pad), max(0, bb[1] - pad), min(w, bb[2] + pad), min(h, bb[3] + pad))
            out.append(rgba.crop(box))
    return out


# ---------------------------------------------------------------------------
# Defringed Zero-Blue-Halo GoldSrc .spr Builder + Server Export Helpers
# ---------------------------------------------------------------------------

def build_spr_studio_file(
    frames_rgba: list[Image.Image],
    out_path: str | Path,
    spr_type: int = 2,
    tex_format: int = 3,
    width: int = 256,
    height: int = 160,
    fit_mode: str = "cover",
    dither: bool = False,
    defringe_alphatest: bool = True,
    origin_mode: str = "center",
    origin_offset_xy: tuple[int, int] = (0, 0),
) -> dict[str, Any]:
    """
    Compile 1..256 RGBA frames into a 100% GoldSrc/CS 1.6-compatible IDSP v2 .spr file:
    - Uniform smart fit (cover / contain / stretch) into even GoldSrc dimensions
    - Joint optimal 256-color palette shared across ALL frames
    - Zero-#0000FF blue-halo defringing for SPR_ALPHTEST (via clean_masked_png_to_goldsrc)
    - Clean premultiplied black transparency for SPR_ADDITIVE
    """
    if not frames_rgba:
        raise ValueError("Нет ни одного кадра для сборки спрайта.")

    tw = max(8, min(512, (int(width) // 2) * 2))
    th = max(8, min(512, (int(height) // 2) * 2))

    prepared: list[np.ndarray] = []
    for im in frames_rgba:
        bg = (0, 0, 0, 255) if tex_format in (0, 1) else (0, 0, 0, 0)
        fitted = fit_image_to_sprite_canvas(im, tw, th, fit_mode=fit_mode, bg_rgba=bg)
        arr = np.asarray(fitted, dtype=np.uint8).copy()
        if tex_format == 1:
            # SPR_ADDITIVE: premultiply alpha onto black -> transparent becomes pure black
            a = arr[..., 3:4].astype(np.float32) / 255.0
            arr[..., :3] = np.clip(arr[..., :3].astype(np.float32) * a, 0, 255).astype(np.uint8)
            arr[..., 3] = 255
        elif tex_format == 0:
            # SPR_NORMAL: composite cleanly over dark bg if source had alpha
            if int(arr[..., 3].min()) < 255:
                bg_im = Image.new("RGBA", (tw, th), (12, 14, 20, 255))
                bg_im = Image.alpha_composite(bg_im, fitted)
                arr = np.asarray(bg_im, dtype=np.uint8)
        prepared.append(arr)

    strip = np.vstack(prepared)  # (N*th, tw, 4)
    frame_len = tw * th

    if tex_format == 3:
        # SPR_ALPHTEST: defringed color-bleed quantization -> ZERO #0000FF blue halo!
        cleaned = clean_masked_png_to_goldsrc(
            strip,
            alpha_threshold=128,
            defringe_px=(2 if defringe_alphatest else 0),
            dither=dither,
        )
        idx_b = cleaned["indices"]
        pal_b = cleaned["palette"]
        frame_indices = [idx_b[i * frame_len : (i + 1) * frame_len] for i in range(len(prepared))]
    elif tex_format == 2:
        # SPR_INDEXALPHA
        lum = np.max(strip[..., :3], axis=2)
        idx_all = np.minimum(lum, strip[..., 3]).astype(np.uint8)
        pal_arr = np.zeros((256, 3), dtype=np.uint8)
        for k in range(256):
            pal_arr[k] = [k, k, k]
        pal_arr[255] = [255, 220, 120]
        pal_b = pal_arr.tobytes()
        frame_indices = [idx_all[i * th : (i + 1) * th].tobytes() for i in range(len(prepared))]
    else:
        # SPR_NORMAL / SPR_ADDITIVE: fast high-quality Pillow MEDIANCUT 256-color quantization
        strip_rgb = Image.fromarray(strip[..., :3], mode="RGB")
        dith = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
        q_im = strip_rgb.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=dith)
        idx_b = q_im.tobytes()
        pal_l = list(q_im.getpalette() or [0] * 768)[:768]
        if len(pal_l) < 768:
            pal_l.extend([0] * (768 - len(pal_l)))
        pal_b = bytes(pal_l)
        frame_indices = [idx_b[i * frame_len : (i + 1) * frame_len] for i in range(len(prepared))]

    b_rad = math.sqrt((tw * 0.5) ** 2 + (th * 0.5) ** 2)
    buf = bytearray()
    buf.extend(
        struct.pack(
            "<4siiifiiifi",
            b"IDSP", 2, int(spr_type), int(tex_format), float(b_rad),
            int(tw), int(th), len(frame_indices), 0.0, 0,
        )
    )
    buf.extend(struct.pack("<H", 256))
    buf.extend(pal_b[:768])

    ox, oy = compute_goldsrc_sprite_origin(tw, th, origin_mode=origin_mode, offset_x=origin_offset_xy[0], offset_y=origin_offset_xy[1])
    for f_pix in frame_indices:
        buf.extend(struct.pack("<i4i", 0, ox, oy, tw, th))
        buf.extend(f_pix)

    out_p = Path(out_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(out_p, bytes(buf), create_backup=False)

    # Immediate parse sanity verification
    ver = parse_spr(out_p)
    return {
        "ok": True,
        "spr_path": str(out_p),
        "spr_size": out_p.stat().st_size,
        "width": ver.width,
        "height": ver.height,
        "num_frames": ver.num_frames,
        "spr_type": ver.spr_type,
        "tex_format": ver.tex_format,
        "origin_xy": (ox, oy),
    }


def simulate_goldsrc_spr_frame(
    img: Image.Image,
    tex_format: int = 3,
    width: int = 128,
    height: int = 128,
    fit_mode: str = "contain",
    dither: bool = False,
) -> Image.Image:
    """Fast live single-frame preview of how an image will look after 256-color GoldSrc SPR quantization."""
    tw = max(8, min(512, (int(width) // 2) * 2))
    th = max(8, min(512, (int(height) // 2) * 2))
    bg = (0, 0, 0, 255) if tex_format in (0, 1) else (0, 0, 0, 0)
    fitted = fit_image_to_sprite_canvas(img, tw, th, fit_mode=fit_mode, bg_rgba=bg)
    arr = np.asarray(fitted, dtype=np.uint8).copy()

    if tex_format == 3:
        cl = clean_masked_png_to_goldsrc(arr, alpha_threshold=128, defringe_px=2, dither=dither)
        pal = np.frombuffer(cl["palette"], dtype=np.uint8).reshape(256, 3)
        idx = np.frombuffer(cl["indices"], dtype=np.uint8).reshape(th, tw)
        rgb = pal[idx]
        a = np.where(idx == 255, 0, 255).astype(np.uint8)
        return Image.fromarray(np.concatenate([rgb, a[..., None]], axis=2), mode="RGBA")

    if tex_format == 1:
        a = arr[..., 3:4].astype(np.float32) / 255.0
        arr[..., :3] = np.clip(arr[..., :3].astype(np.float32) * a, 0, 255).astype(np.uint8)
        dith = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
        q = Image.fromarray(arr[..., :3], mode="RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=dith).convert("RGB")
        q_rgb = np.asarray(q, dtype=np.uint8)
        q_a = np.max(q_rgb, axis=2).astype(np.uint8)
        return Image.fromarray(np.concatenate([q_rgb, q_a[..., None]], axis=2), mode="RGBA")

    dith = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
    q = fitted.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=dith).convert("RGBA")
    return q


def compose_sprite_preview_on_bg(
    frame_rgba: Image.Image,
    bg_mode: str = "checker",
    tex_format: int = 3,
    canvas_w: int = 440,
    canvas_h: int = 300,
    zoom: float = 0.0,  # 0 = auto fit
    show_origin: bool = False,
    origin_mode: str = "center",
    origin_offset_xy: tuple[int, int] = (0, 0),
    grid_overlay: tuple[int, int, int] | None = None,
) -> Image.Image:
    """Render a sprite frame over realistic CS 1.6 preview scenes (checker / de_dust2 / dark tunnel / CS HUD)."""
    cw, ch = max(120, int(canvas_w)), max(100, int(canvas_h))
    yy, xx = np.mgrid[0:ch, 0:cw]

    if bg_mode == "dust2":
        # Warm CS 1.6 de_dust2 sky + sunlit sandstone wall
        sky_split = int(ch * 0.42)
        bg = np.zeros((ch, cw, 3), dtype=np.uint8)
        t_sky = np.linspace(0.0, 1.0, sky_split, dtype=np.float32)[:, None]
        bg[:sky_split, :, 0] = (145 + 65 * t_sky).astype(np.uint8)
        bg[:sky_split, :, 1] = (175 + 45 * t_sky).astype(np.uint8)
        bg[:sky_split, :, 2] = (205 + 15 * t_sky).astype(np.uint8)
        t_wall = np.linspace(0.0, 1.0, ch - sky_split, dtype=np.float32)[:, None]
        bg[sky_split:, :, 0] = (202 - 42 * t_wall).astype(np.uint8)
        bg[sky_split:, :, 1] = (176 - 44 * t_wall).astype(np.uint8)
        bg[sky_split:, :, 2] = (132 - 38 * t_wall).astype(np.uint8)
        bg_im = Image.fromarray(bg, mode="RGB").convert("RGBA")
    elif bg_mode == "dark_tunnel":
        # Dark CS 1.6 tunnel / ZM map
        t = np.linspace(0.0, 1.0, ch, dtype=np.float32)[:, None]
        bg = np.zeros((ch, cw, 3), dtype=np.uint8)
        bg[:, :, 0] = (12 + 12 * t).astype(np.uint8)
        bg[:, :, 1] = (14 + 14 * t).astype(np.uint8)
        bg[:, :, 2] = (20 + 16 * t).astype(np.uint8)
        bg_im = Image.fromarray(bg, mode="RGB").convert("RGBA")
    elif bg_mode == "cs_hud":
        # Authentic CS 1.6 in-game screen mockup (green crosshair + amber HP/armor HUD)
        t = np.linspace(0.0, 1.0, ch, dtype=np.float32)[:, None]
        bg = np.zeros((ch, cw, 3), dtype=np.uint8)
        bg[:, :, 0] = (34 + 26 * t).astype(np.uint8)
        bg[:, :, 1] = (40 + 24 * t).astype(np.uint8)
        bg[:, :, 2] = (48 + 20 * t).astype(np.uint8)
        bg_im = Image.fromarray(bg, mode="RGB").convert("RGBA")
        d = ImageDraw.Draw(bg_im)
        cx, cy = cw // 2, ch // 2
        d.line([cx - 10, cy, cx - 3, cy], fill=(0, 255, 80, 170), width=1)
        d.line([cx + 3, cy, cx + 10, cy], fill=(0, 255, 80, 170), width=1)
        d.line([cx, cy - 10, cx, cy - 3], fill=(0, 255, 80, 170), width=1)
        d.line([cx, cy + 3, cx, cy + 10], fill=(0, 255, 80, 170), width=1)
        hud_f = load_ttf_font("Arial Bold", 13)
        d.text((12, ch - 22), "+ 100   |   100", font=hud_f, fill=(255, 192, 48, 200))
        d.text((cw - 88, ch - 22), "30 / 90", font=hud_f, fill=(255, 192, 48, 200))
    else:
        # Neutral transparency checkerboard
        chk = (((yy // 12) + (xx // 12)) % 2) == 0
        bg = np.empty((ch, cw, 3), dtype=np.uint8)
        bg[chk] = (52, 58, 70)
        bg[~chk] = (32, 36, 44)
        bg_im = Image.fromarray(bg, mode="RGB").convert("RGBA")

    fg_src = frame_rgba.convert("RGBA")
    if grid_overlay is not None:
        g_cols, g_rows, g_pad = grid_overlay
        fg_src = draw_spritesheet_grid_overlay(fg_src, g_cols, g_rows, g_pad)
    src_w, src_h = max(1, fg_src.width), max(1, fg_src.height)
    fg = fg_src
    if zoom > 0.05:
        dw = max(4, int(round(fg.width * zoom)))
        dh = max(4, int(round(fg.height * zoom)))
        if dw > cw - 8 or dh > ch - 8:
            sc = min((cw - 8) / float(dw), (ch - 8) / float(dh))
            dw, dh = max(4, int(round(dw * sc))), max(4, int(round(dh * sc)))
        resamp = Image.Resampling.NEAREST if zoom >= 2.0 else Image.Resampling.LANCZOS
        fg = fg.resize((dw, dh), resamp)
    else:
        fg = ImageOps.contain(fg, (cw - 24, ch - 24), method=Image.Resampling.LANCZOS)

    ox = (cw - fg.width) // 2
    oy = (ch - fg.height) // 2

    if tex_format == 1:
        # True GoldSrc Additive blending (dst + src RGB clamped to 255!)
        bg_arr = np.asarray(bg_im, dtype=np.int32).copy()
        fg_arr = np.asarray(fg, dtype=np.int32)
        roi = bg_arr[oy : oy + fg.height, ox : ox + fg.width]
        a_f = fg_arr[..., 3:4] / 255.0
        roi[..., :3] = np.clip(roi[..., :3] + np.round(fg_arr[..., :3] * a_f).astype(np.int32), 0, 255)
        bg_arr[oy : oy + fg.height, ox : ox + fg.width] = roi
        out_im = Image.fromarray(bg_arr.astype(np.uint8), mode="RGBA")
    else:
        bg_im.alpha_composite(fg, (ox, oy))
        out_im = bg_im

    if show_origin:
        # Map GoldSrc frame origin (f_ox, f_oy) into preview pixel coordinates:
        # Anchor pixel inside source frame is (-f_ox, f_oy) where Y=0 is top edge, Y=h is bottom edge!
        f_ox, f_oy = compute_goldsrc_sprite_origin(src_w, src_h, origin_mode, origin_offset_xy[0], origin_offset_xy[1])
        ax_norm = (-f_ox) / float(src_w)
        ay_norm = f_oy / float(src_h)
        px = int(round(ox + ax_norm * fg.width))
        py = int(round(oy + ay_norm * fg.height))
        px = max(4, min(cw - 5, px))
        py = max(4, min(ch - 5, py))
        d = ImageDraw.Draw(out_im)
        # Subtle frame border + bright GoldSrc origin crosshair
        d.rectangle([ox, oy, ox + fg.width - 1, oy + fg.height - 1], outline=(120, 180, 255, 110), width=1)
        d.line([(px - 14, py), (px + 14, py)], fill=(255, 70, 70, 240), width=2)
        d.line([(px, py - 14), (px, py + 14)], fill=(255, 70, 70, 240), width=2)
        d.ellipse([px - 5, py - 5, px + 5, py + 5], outline=(255, 225, 80, 250), width=2)

    return out_im


def export_sprite_frames_gif(frames_rgba: list[Image.Image], out_gif_path: str | Path, fps: int = 12) -> Path:
    """Export sprite animation frames cleanly as a looping GIF (with crisp alpha transparency)."""
    if not frames_rgba:
        raise ValueError("Нет кадров для экспорта GIF.")
    out_p = Path(out_gif_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    dur_ms = max(25, int(round(1000.0 / max(1, int(fps)))))

    has_alpha = any(int(np.asarray(im.convert("RGBA"))[..., 3].min()) < 250 for im in frames_rgba)
    pal_frames: list[Image.Image] = []
    for im in frames_rgba:
        rgba = im.convert("RGBA")
        if has_alpha:
            arr = np.asarray(rgba, dtype=np.uint8)
            q = rgba.convert("RGB").quantize(colors=255, method=Image.Quantize.MEDIANCUT)
            q_arr = np.asarray(q, dtype=np.uint8).copy()
            q_arr[arr[..., 3] < 96] = 255
            p_im = Image.fromarray(q_arr, mode="P")
            pal = list(q.getpalette() or [0] * 768)[:765]
            if len(pal) < 765:
                pal.extend([0] * (765 - len(pal)))
            pal.extend([0, 0, 0])  # index 255 = transparent
            p_im.putpalette(pal)
            pal_frames.append(p_im)
        else:
            pal_frames.append(rgba.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT))

    save_kw: dict[str, Any] = {
        "format": "GIF",
        "save_all": True,
        "append_images": pal_frames[1:],
        "duration": dur_ms,
        "loop": 0,
        "optimize": False,
    }
    if has_alpha:
        save_kw["transparency"] = 255
        save_kw["disposal"] = 2
    pal_frames[0].save(str(out_p), **save_kw)
    return out_p


def format_sprite_server_manifest(spr_filename: str, frame_labels: list[str]) -> str:
    """Generate a clean copy-pasteable CS 1.6 map/frame index table (.ini + AMXX comment)."""
    lines = [
        f"; SPARTA Sprite Studio PRO (CS-SPARTA.COM)",
        f"; Sprite: sprites/{spr_filename} | Кадров: {len(frame_labels)}",
        "",
        "[frames]",
    ]
    for idx, lbl in enumerate(frame_labels):
        clean_lbl = (lbl or f"frame_{idx}").strip()
        lines.append(f"{idx} = {clean_lbl}")
    lines.extend([
        "",
        f"// В AMXX / ReAPI: set_entvar(ent, var_frame, float(frame_idx)); // 0..{max(0, len(frame_labels) - 1)}",
    ])
    return "\n".join(lines) + "\n"
