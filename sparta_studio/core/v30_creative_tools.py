"""Features 5, 6, 7, 8, 9 (v3.0.0):
  - Feature 5: CS 1.6 Crosshair & Sniper Scope Master (.spr + weapon_*.txt)
  - Feature 6: Serial Ranks / AES / Killstreak Pack Generator (8-20 frames -> .spr + .ini)
  - Feature 7: GoldSrc Skybox Studio (6 procedural skies + 360° Panorama -> 6 TGA faces + 3D preview)
  - Feature 8: 1-Click AMXX 1.10 + ReAPI (.sma) Plugin Generator for Sprites
  - Feature 9: Video (MP4/WMV/AVI/WebM/GIF) -> Sprite Extractor + Magic Wand / Eraser / Rotate-Flip
"""

from __future__ import annotations

import math
import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from sparta_studio.app_info import atomic_write_bytes
from sparta_studio.core.paint_decal import load_ttf_font
from sparta_studio.core.v19_sprite_studio import (
    build_spr_studio_file,
    fit_image_to_sprite_canvas,
    remove_sprite_background,
)
from sparta_studio.core.v30_sound_studio import decode_video_frames_media_foundation


# ===========================================================================
# FEATURE 5: CS 1.6 Crosshair & Sniper Scope Master (.spr + weapon_*.txt)
# ===========================================================================

CROSSHAIR_PRESETS: dict[str, dict[str, Any]] = {
    "csgo_classic": {
        "name_ru": "🎯 CS:GO Классический крест (зелёный)",
        "style": "cross",
        "size": 64,
        "length": 9,
        "thickness": 2,
        "gap": 4,
        "dot": False,
        "outline": True,
        "color": "#00FF55",
        "tex_format": 3,
    },
    "red_dot": {
        "name_ru": "🔴 Точка Red-Dot (прицел в голову)",
        "style": "dot",
        "size": 64,
        "length": 4,
        "thickness": 3,
        "gap": 0,
        "dot": True,
        "outline": True,
        "color": "#FF2A2A",
        "tex_format": 3,
    },
    "esports_circle": {
        "name_ru": "💠 Киберспорт Круг + Крест (циан)",
        "style": "circle_cross",
        "size": 64,
        "length": 8,
        "thickness": 2,
        "gap": 5,
        "dot": True,
        "outline": True,
        "color": "#26F7FF",
        "tex_format": 3,
    },
    "sparta_gold": {
        "name_ru": "👑 SPARTA Золотой тактический",
        "style": "circle_cross",
        "size": 64,
        "length": 10,
        "thickness": 2,
        "gap": 4,
        "dot": True,
        "outline": True,
        "color": "#FFD038",
        "tex_format": 3,
    },
    "awp_pro_scope": {
        "name_ru": "🔭 Снайперская сетка AWP / Scout (Тонкая)",
        "style": "awp_scope",
        "size": 256,
        "length": 115,
        "thickness": 1,
        "gap": 6,
        "dot": True,
        "outline": False,
        "color": "#FF3030",
        "tex_format": 3,
    },
    "awp_neon_scope": {
        "name_ru": "⚡ Снайперская сетка AWP Неон (Циан/Золото)",
        "style": "awp_scope",
        "size": 256,
        "length": 115,
        "thickness": 2,
        "gap": 10,
        "dot": True,
        "outline": False,
        "color": "#00F0FF",
        "tex_format": 3,
    },
}


def _parse_hex(h: str, default: tuple[int, int, int] = (0, 255, 85)) -> tuple[int, int, int]:
    s = (h or "").strip().lstrip("#")
    if len(s) != 6:
        return default
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return default


def render_crosshair_rgba(
    style: str = "cross",
    size: int = 64,
    length: int = 9,
    thickness: int = 2,
    gap: int = 4,
    dot: bool = False,
    outline: bool = True,
    color_hex: str = "#00FF55",
) -> Image.Image:
    """Render a pixel-exact centered CS 1.6 crosshair or AWP sniper scope RGBA image."""
    sz = max(32, min(256, (int(size) // 8) * 8))
    im = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    r, g, b = _parse_hex(color_hex)
    col = (r, g, b, 255)
    out_c = (8, 10, 14, 255)
    cx = sz // 2
    cy = sz // 2
    th = max(1, min(8, int(thickness)))
    ln = max(2, min(sz // 2 - 4, int(length)))
    gp = max(0, min(sz // 3, int(gap)))
    half_t = th // 2

    def _rect(x0: int, y0: int, x1: int, y1: int) -> None:
        if outline:
            dr.rectangle([x0 - 1, y0 - 1, x1 + 1, y1 + 1], fill=out_c)
        dr.rectangle([x0, y0, x1, y1], fill=col)

    if style == "awp_scope":
        yy, xx = np.mgrid[0:sz, 0:sz]
        dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
        rad = sz * 0.46
        arr = np.asarray(im, dtype=np.uint8).copy()
        arr[dist >= rad] = (6, 8, 12, 255)
        im = Image.fromarray(arr, mode="RGBA")
        dr = ImageDraw.Draw(im)
        dr.line([(0, cy), (cx - gp, cy)], fill=(12, 14, 18, 255), width=max(1, th))
        dr.line([(cx + gp, cy), (sz - 1, cy)], fill=(12, 14, 18, 255), width=max(1, th))
        dr.line([(cx, 0), (cx, cy - gp)], fill=(12, 14, 18, 255), width=max(1, th))
        dr.line([(cx, cy + gp), (cx, sz - 1)], fill=(12, 14, 18, 255), width=max(1, th))
        arm_in = min(int(rad * 0.65), gp + 32)
        dr.line([(cx - arm_in, cy), (cx - gp, cy)], fill=col, width=max(1, th))
        dr.line([(cx + gp, cy), (cx + arm_in, cy)], fill=col, width=max(1, th))
        dr.line([(cx, cy - arm_in), (cx, cy - gp)], fill=col, width=max(1, th))
        dr.line([(cx, cy + gp), (cx, cy + arm_in)], fill=col, width=max(1, th))
        for step in (18, 34, 50, 66):
            if step < rad - 6:
                dr.line([(cx - step, cy - 3), (cx - step, cy + 3)], fill=col, width=1)
                dr.line([(cx + step, cy - 3), (cx + step, cy + 3)], fill=col, width=1)
                dr.line([(cx - 3, cy + step), (cx + 3, cy + step)], fill=col, width=1)
        dr.ellipse([cx - int(rad), cy - int(rad), cx + int(rad), cy + int(rad)], outline=col, width=2)
        if dot:
            dr.ellipse([cx - 2, cy - 2, cx + 2, cy + 2], fill=col)
        return im

    if style in ("cross", "circle_cross"):
        _rect(cx - gp - ln, cy - half_t, cx - gp - 1, cy - half_t + th - 1)
        _rect(cx + gp + 1, cy - half_t, cx + gp + ln, cy - half_t + th - 1)
        _rect(cx - half_t, cy - gp - ln, cx - half_t + th - 1, cy - gp - 1)
        _rect(cx - half_t, cy + gp + 1, cx - half_t + th - 1, cy + gp + ln)

    if style == "circle_cross":
        r_c = max(6, gp + ln // 2)
        if outline:
            dr.ellipse([cx - r_c - 1, cy - r_c - 1, cx + r_c + 1, cy + r_c + 1], outline=out_c, width=th + 2)
        dr.ellipse([cx - r_c, cy - r_c, cx + r_c, cy + r_c], outline=col, width=max(1, th))

    if dot or style == "dot":
        dr_r = max(1, (th + 1) // 2) if style != "dot" else max(2, th)
        if outline:
            dr.ellipse([cx - dr_r - 1, cy - dr_r - 1, cx + dr_r + 1, cy + dr_r + 1], fill=out_c)
        dr.ellipse([cx - dr_r, cy - dr_r, cx + dr_r, cy + dr_r], fill=col)

    return im


def build_crosshair_or_scope_pack(
    out_dir: str | Path,
    sprite_name: str,
    weapon_name: str = "weapon_ak47",
    style: str = "cross",
    size: int = 64,
    length: int = 9,
    thickness: int = 2,
    gap: int = 4,
    dot: bool = False,
    outline: bool = True,
    color_hex: str = "#00FF55",
    tex_format: int = 3,
) -> dict[str, Any]:
    """Export centered CS 1.6 crosshair/scope .spr + ready-to-drop weapon_*.txt HUD config."""
    out_d = Path(out_dir).resolve()
    out_d.mkdir(parents=True, exist_ok=True)
    clean_spr = re.sub(r"[^a-zA-Z0-9_\-]", "_", Path(sprite_name).stem) or "sparta_crosshair"
    clean_wpn = re.sub(r"[^a-zA-Z0-9_\-]", "_", weapon_name.strip()) or "weapon_ak47"
    if not clean_wpn.startswith("weapon_"):
        clean_wpn = "weapon_" + clean_wpn

    im = render_crosshair_rgba(style, size, length, thickness, gap, dot, outline, color_hex)
    spr_path = out_d / f"{clean_spr}.spr"
    res = build_spr_studio_file(
        [im], spr_path, spr_type=2, tex_format=tex_format, width=im.width, height=im.height,
        fit_mode="contain", dither=False, defringe_alphatest=True, origin_mode="center",
    )

    is_scope = (style == "awp_scope")
    sz = im.width
    if is_scope:
        txt = (
            f"// SPARTA Crosshair & Scope Studio (CS-SPARTA.COM)\n"
            f"// Положите {clean_spr}.spr и {clean_wpn}.txt в cstrike/sprites/\n"
            f"10\n"
            f"weapon\t\t\t320 320hud1\t0\t0\t80\t20\n"
            f"weapon_s\t\t320 320hud1\t0\t20\t80\t20\n"
            f"ammo\t\t\t320 640hud7\t0\t72\t24\t24\n"
            f"crosshair\t\t320 crosshairs\t24\t0\t24\t24\n"
            f"autoaim\t\t\t320 crosshairs\t0\t72\t24\t24\n"
            f"zoom\t\t\t320 {clean_spr}\t0\t0\t{sz}\t{sz}\n"
            f"weapon\t\t\t640 640hud2\t0\t135\t170\t45\n"
            f"weapon_s\t\t640 640hud5\t0\t135\t170\t45\n"
            f"ammo\t\t\t640 640hud7\t0\t72\t24\t24\n"
            f"zoom\t\t\t640 {clean_spr}\t0\t0\t{sz}\t{sz}\n"
        )
    else:
        txt = (
            f"// SPARTA Crosshair & Scope Studio (CS-SPARTA.COM)\n"
            f"// Положите {clean_spr}.spr и {clean_wpn}.txt в cstrike/sprites/\n"
            f"10\n"
            f"weapon\t\t\t320 320hud1\t0\t0\t80\t20\n"
            f"weapon_s\t\t320 320hud1\t0\t20\t80\t20\n"
            f"ammo\t\t\t320 640hud7\t0\t72\t24\t24\n"
            f"crosshair\t\t320 {clean_spr}\t0\t0\t{sz}\t{sz}\n"
            f"autoaim\t\t\t320 {clean_spr}\t0\t0\t{sz}\t{sz}\n"
            f"weapon\t\t\t640 640hud2\t0\t0\t170\t45\n"
            f"weapon_s\t\t640 640hud5\t0\t0\t170\t45\n"
            f"ammo\t\t\t640 640hud7\t0\t72\t24\t24\n"
            f"crosshair\t\t640 {clean_spr}\t0\t0\t{sz}\t{sz}\n"
            f"autoaim\t\t\t640 {clean_spr}\t0\t0\t{sz}\t{sz}\n"
        )
    txt_path = out_d / f"{clean_wpn}.txt"
    atomic_write_bytes(txt_path, txt.encode("utf-8"), create_backup=False)
    return {
        "ok": True,
        "spr_path": str(spr_path),
        "txt_path": str(txt_path),
        "size": sz,
        "spr_size": res["spr_size"],
        "image": im,
    }


# ===========================================================================
# FEATURE 6: Serial Ranks / AES / Killstreak Pack Generator (8-20 Frames!)
# ===========================================================================

RANK_PACK_TEMPLATES: dict[str, dict[str, Any]] = {
    "killstreak": {
        "name_ru": "💥 Killstreak CS 1.6 (8 килл-марок)",
        "shape": "burst",
        "items": [
            ("FIRST BLOOD", "#FF4444"),
            ("DOUBLE KILL", "#FF8822"),
            ("TRIPLE KILL", "#FFD038"),
            ("MULTI KILL", "#42E87A"),
            ("ULTRA KILL", "#26E6FF"),
            ("RAMPAGE!", "#D04BFF"),
            ("HEADSHOT!", "#FF2424"),
            ("KNIFE KILL", "#F5C542"),
        ],
    },
    "sparta_shields": {
        "name_ru": "🛡 Звания SPARTA (12 щитов для AES / CSStatsX)",
        "shape": "shield",
        "items": [
            ("РЕКРУТ", "#8E9AAF"),
            ("БОЕЦ", "#9FB3C8"),
            ("ВОИН", "#64B5F6"),
            ("СЕРЖАНТ", "#4FC3F7"),
            ("ВЕТЕРАН", "#4DD0E1"),
            ("ОФИЦЕР", "#43E87A"),
            ("КАПИТАН", "#AEEA00"),
            ("МАЙОР", "#FFD54F"),
            ("ПОЛКОВНИК", "#FFB300"),
            ("ГЕНЕРАЛ", "#FF7043"),
            ("СПАРТАНЕЦ", "#EF5350"),
            ("ЛЕГЕНДА", "#F5C542"),
        ],
    },
    "army_ranks": {
        "name_ru": "⭐ Армейские звания (15 рангов)",
        "shape": "chevron",
        "items": [
            ("РЯДОВОЙ", "#8D99AE"),
            ("ЕФРЕЙТОР", "#99A8BD"),
            ("МЛ. СЕРЖАНТ", "#72B5E8"),
            ("СЕРЖАНТ", "#4CA6E8"),
            ("СТ. СЕРЖАНТ", "#2995E8"),
            ("СТАРШИНА", "#26C6DA"),
            ("ПРАПОРЩИК", "#26D99C"),
            ("МЛ. ЛЕЙТЕНАНТ", "#4CE062"),
            ("ЛЕЙТЕНАНТ", "#8AE038"),
            ("СТ. ЛЕЙТЕНАНТ", "#C5E028"),
            ("КАПИТАН", "#FFD230"),
            ("МАЙОР", "#FFA726"),
            ("ПОДПОЛКОВНИК", "#FF7043"),
            ("ПОЛКОВНИК", "#F44336"),
            ("МАРШАЛ", "#FFD700"),
        ],
    },
    "csgo_ranks": {
        "name_ru": "🏆 CS:GO / Premier Ранги (10 званий)",
        "shape": "medal",
        "items": [
            ("SILVER I", "#9EABB8"),
            ("SILVER ELITE", "#B8C6D4"),
            ("GOLD NOVA I", "#E6B84C"),
            ("GOLD NOVA M", "#F5C542"),
            ("MG I", "#4FC3F7"),
            ("MG ELITE", "#29B6F6"),
            ("DMG", "#7E57C2"),
            ("LE / LEM", "#AB47BC"),
            ("SUPREME", "#EF5350"),
            ("GLOBAL", "#FFD700"),
        ],
    },
}


def generate_rank_pack_frames(
    template_key: str = "killstreak",
    custom_labels: list[str] | None = None,
    width: int = 128,
    height: int = 128,
) -> list[tuple[str, Image.Image]]:
    """Procedurally generate a cohesive 8..20-frame CS 1.6 Rank / Killstreak badge pack."""
    tpl = RANK_PACK_TEMPLATES.get(template_key, RANK_PACK_TEMPLATES["killstreak"])
    shape = tpl["shape"]
    base_items = tpl["items"]
    if custom_labels:
        clean_l = [s.strip() for s in custom_labels if s.strip()]
        items = [(lbl, base_items[i % len(base_items)][1]) for i, lbl in enumerate(clean_l)]
    else:
        items = list(base_items)

    w = max(64, min(256, (int(width) // 2) * 2))
    h = max(64, min(256, (int(height) // 2) * 2))
    out: list[tuple[str, Image.Image]] = []
    n = max(1, len(items))

    for idx, (label, hex_c) in enumerate(items):
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        r, g, b = _parse_hex(hex_c, (245, 197, 66))
        dark = (max(10, r // 5), max(10, g // 5), max(14, b // 5), 235)
        mid_c = (max(20, r // 2), max(20, g // 2), max(24, b // 2), 245)
        bright = (min(255, r + 40), min(255, g + 40), min(255, b + 40), 255)
        cx, cy = w // 2, h // 2
        tier = (idx + 1) / float(n)
        stars = 1 + int(round(tier * 4))

        if shape == "shield":
            pts = [
                (int(w * 0.14), int(h * 0.14)), (int(w * 0.86), int(h * 0.14)),
                (int(w * 0.86), int(h * 0.56)), (cx, int(h * 0.90)), (int(w * 0.14), int(h * 0.56)),
            ]
            dr.polygon(pts, fill=dark, outline=(r, g, b, 255))
            inner = [
                (int(w * 0.20), int(h * 0.20)), (int(w * 0.80), int(h * 0.20)),
                (int(w * 0.80), int(h * 0.54)), (cx, int(h * 0.82)), (int(w * 0.20), int(h * 0.54)),
            ]
            dr.polygon(inner, fill=mid_c, outline=bright)
        elif shape == "burst":
            pts = []
            spikes = 14
            for k in range(spikes * 2):
                ang = (k * math.pi) / spikes
                rad = (min(w, h) * 0.45) if (k % 2 == 0) else (min(w, h) * 0.32)
                pts.append((cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
            dr.polygon(pts, fill=dark, outline=(r, g, b, 255))
            r_in = int(min(w, h) * 0.28)
            dr.ellipse([cx - r_in, cy - r_in, cx + r_in, cy + r_in], fill=mid_c, outline=bright, width=2)
        elif shape == "chevron":
            dr.rounded_rectangle([int(w * 0.10), int(h * 0.10), int(w * 0.90), int(h * 0.90)], radius=12, fill=dark, outline=(r, g, b, 255), width=3)
            n_chev = min(4, 1 + (idx // 4))
            for ch_i in range(n_chev):
                yc = int(h * 0.22) + ch_i * max(7, h // 14)
                dr.line([(int(w * 0.26), yc + 7), (cx, yc), (int(w * 0.74), yc + 7)], fill=bright, width=3)
        else:
            rad = int(min(w, h) * 0.43)
            dr.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=dark, outline=(r, g, b, 255), width=4)
            r2 = int(rad * 0.82)
            dr.ellipse([cx - r2, cy - r2, cx + r2, cy + r2], fill=mid_c, outline=bright, width=2)

        if shape != "chevron":
            pip_r = max(2, w // 36)
            span = (stars - 1) * (pip_r * 3)
            for s_i in range(stars):
                px = cx - span // 2 + s_i * (pip_r * 3)
                py = int(h * 0.26)
                dr.ellipse([px - pip_r, py - pip_r, px + pip_r, py + pip_r], fill=(255, 240, 140, 255))

        words = label.upper().split()
        lines = [label.upper()]
        if len(words) == 2 and len(label) > 8:
            lines = [words[0], words[1]]

        max_tw = int(w * 0.84)
        f_sz = max(11, int(h * (0.20 if len(lines) == 1 else 0.165)))
        font = load_ttf_font("Impact (Жирный игровой)", f_sz)
        while f_sz > 9:
            font = load_ttf_font("Impact (Жирный игровой)", f_sz)
            w_max = max((dr.textbbox((0, 0), ln, font=font)[2] for ln in lines), default=10)
            if w_max <= max_tw:
                break
            f_sz -= 1

        line_h = f_sz + 3
        y_base = int(h * 0.56) - (len(lines) * line_h) // 2
        for li, ln in enumerate(lines):
            bb = dr.textbbox((0, 0), ln, font=font)
            lw = bb[2] - bb[0]
            dr.text(
                (cx - lw // 2, y_base + li * line_h),
                ln, font=font, fill=(255, 255, 255, 255), stroke_width=2, stroke_fill=(8, 10, 14, 255),
            )

        out.append((label.upper(), im))
    return out


# ===========================================================================
# FEATURE 7: GoldSrc Skybox Studio (6 Procedural Skies + 360° Panorama -> 6 TGA)
# ===========================================================================

SKYBOX_PRESETS: dict[str, dict[str, Any]] = {
    "sparta_sunset": {
        "name_ru": "🌅 Закат SPARTA (Красно-золотой)",
        "zenith": (28, 22, 58), "horizon": (235, 118, 48), "ground": (42, 24, 22),
        "sun_dir": (0.72, 0.55, 0.24), "sun_col": (255, 230, 140), "stars": 0.15, "clouds": 0.65,
    },
    "starry_night": {
        "name_ru": "🌌 Звёздная ночь (Для Паблика / ZM)",
        "zenith": (6, 10, 26), "horizon": (24, 38, 68), "ground": (10, 14, 22),
        "sun_dir": (-0.5, 0.6, 0.45), "sun_col": (210, 232, 255), "stars": 1.0, "clouds": 0.25,
    },
    "cyber_neon": {
        "name_ru": "🌆 Киберпанк Неон (Фиол. + Циан)",
        "zenith": (18, 8, 48), "horizon": (215, 42, 165), "ground": (14, 28, 52),
        "sun_dir": (0.65, -0.5, 0.18), "sun_col": (60, 245, 255), "stars": 0.65, "clouds": 0.50,
    },
    "winter_alps": {
        "name_ru": "❄️ Зимнее морозное небо",
        "zenith": (45, 92, 158), "horizon": (210, 230, 248), "ground": (175, 195, 215),
        "sun_dir": (0.4, 0.7, 0.35), "sun_col": (255, 250, 235), "stars": 0.0, "clouds": 0.55,
    },
    "dust_day": {
        "name_ru": "🏜 Солнечная пустыня (de_dust)",
        "zenith": (52, 118, 205), "horizon": (238, 215, 175), "ground": (182, 150, 108),
        "sun_dir": (0.6, 0.45, 0.52), "sun_col": (255, 248, 215), "stars": 0.0, "clouds": 0.35,
    },
    "zombie_fog": {
        "name_ru": "☣️ Зомби-туман (Ядовито-зелёная ночь)",
        "zenith": (8, 20, 16), "horizon": (42, 118, 62), "ground": (12, 24, 16),
        "sun_dir": (-0.6, -0.4, 0.32), "sun_col": (140, 255, 120), "stars": 0.45, "clouds": 0.80,
    },
}

_GOLDSRC_SKY_BASIS: dict[str, tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]] = {
    "ft": ((0.0, -1.0, 0.0), (0.0, 0.0, -1.0), (1.0, 0.0, 0.0)),
    "bk": ((0.0, 1.0, 0.0), (0.0, 0.0, -1.0), (-1.0, 0.0, 0.0)),
    "lf": ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
    "rt": ((-1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, -1.0, 0.0)),
    "up": ((0.0, -1.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "dn": ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
}


def _eval_procedural_sky_dirs(dx: np.ndarray, dy: np.ndarray, dz: np.ndarray, cfg: dict[str, Any]) -> np.ndarray:
    z_col = np.array(cfg["zenith"], dtype=np.float32)
    h_col = np.array(cfg["horizon"], dtype=np.float32)
    g_col = np.array(cfg["ground"], dtype=np.float32)
    s_col = np.array(cfg["sun_col"], dtype=np.float32)

    up_t = np.clip(dz, 0.0, 1.0) ** 0.55
    dn_t = np.clip(-dz, 0.0, 1.0) ** 0.45
    rgb = np.where(
        dz[..., None] >= 0.0,
        h_col * (1.0 - up_t[..., None]) + z_col * up_t[..., None],
        h_col * (1.0 - dn_t[..., None]) + g_col * dn_t[..., None],
    )

    cl_amt = float(cfg.get("clouds", 0.4))
    if cl_amt > 0.01:
        c1 = np.sin(dx * 5.2 + dy * 3.1) * np.cos(dy * 4.7 - dz * 6.3)
        c2 = np.sin(dx * 11.4 - dz * 8.2 + 1.3) * np.cos(dy * 10.1 + dx * 6.4)
        c3 = np.sin(dx * 21.0 + dy * 19.0 + dz * 15.0)
        clouds = np.clip((c1 * 0.55 + c2 * 0.30 + c3 * 0.15) * 0.5 + 0.5, 0.0, 1.0)
        clouds = np.clip((clouds - 0.48) * 2.4, 0.0, 1.0) * np.clip(dz * 3.5, 0.0, 1.0) * cl_amt
        cloud_tint = 0.65 * h_col + 0.35 * s_col
        rgb = rgb * (1.0 - clouds[..., None] * 0.55) + cloud_tint * (clouds[..., None] * 0.55)

    sd = np.array(cfg["sun_dir"], dtype=np.float32)
    sd /= max(1e-6, float(np.linalg.norm(sd)))
    dot_s = np.clip(dx * sd[0] + dy * sd[1] + dz * sd[2], 0.0, 1.0)
    halo = (dot_s ** 18.0) * 0.55 + (dot_s ** 240.0) * 1.4
    rgb = np.clip(rgb + halo[..., None] * s_col, 0.0, 255.0)

    st_amt = float(cfg.get("stars", 0.0))
    if st_amt > 0.01:
        qx = np.floor(dx * 95.0)
        qy = np.floor(dy * 95.0)
        qz = np.floor(dz * 95.0)
        h_val = np.sin(qx * 12.9898 + qy * 78.233 + qz * 37.719) * 43758.5453
        frac = h_val - np.floor(h_val)
        star_m = ((frac > (0.9965 - 0.0025 * st_amt)) & (dz > 0.06)).astype(np.float32) * st_amt
        rgb = np.clip(rgb + star_m[..., None] * 235.0, 0.0, 255.0)

    return np.clip(rgb, 0.0, 255.0).astype(np.uint8)


def generate_skybox_faces(
    preset_key: str = "sparta_sunset",
    face_size: int = 256,
    equirect_img: Image.Image | None = None,
) -> dict[str, Image.Image]:
    """Generate all 6 seamless GoldSrc skybox faces ('ft','bk','lf','rt','up','dn') from preset OR 360° panorama."""
    sz = max(64, min(512, (int(face_size) // 16) * 16))
    u = np.linspace(-1.0, 1.0, sz, dtype=np.float32)
    v = np.linspace(-1.0, 1.0, sz, dtype=np.float32)
    uu, vv = np.meshgrid(u, v)

    eq_arr = np.asarray(equirect_img.convert("RGB"), dtype=np.uint8) if equirect_img is not None else None
    cfg = SKYBOX_PRESETS.get(preset_key, SKYBOX_PRESETS["sparta_sunset"])

    faces: dict[str, Image.Image] = {}
    for fk, (rv, dv, fv) in _GOLDSRC_SKY_BASIS.items():
        dx = fv[0] + uu * rv[0] + vv * dv[0]
        dy = fv[1] + uu * rv[1] + vv * dv[1]
        dz = fv[2] + uu * rv[2] + vv * dv[2]
        inv_l = 1.0 / np.maximum(1e-6, np.sqrt(dx * dx + dy * dy + dz * dz))
        dx *= inv_l; dy *= inv_l; dz *= inv_l

        if eq_arr is not None:
            eh, ew = eq_arr.shape[:2]
            lon = np.arctan2(dy, dx)
            lat = np.arcsin(np.clip(dz, -1.0, 1.0))
            px = np.clip(((lon / (2.0 * math.pi) + 0.5) * (ew - 1)).astype(np.int32), 0, ew - 1)
            py = np.clip(((0.5 - lat / math.pi) * (eh - 1)).astype(np.int32), 0, eh - 1)
            rgb = eq_arr[py, px]
        else:
            rgb = _eval_procedural_sky_dirs(dx, dy, dz, cfg)
        faces[fk] = Image.fromarray(rgb, mode="RGB")
    return faces


def render_skybox_3d_preview(
    faces: dict[str, Image.Image],
    yaw_deg: float = 0.0,
    pitch_deg: float = 12.0,
    width: int = 480,
    height: int = 270,
    fov_deg: float = 85.0,
) -> Image.Image:
    """Fast vectorized 3D camera ray-sample of a 6-face GoldSrc skybox for interactive drag-to-look preview."""
    w, h = max(120, int(width)), max(80, int(height))
    asp = w / float(h)
    tan_half = math.tan(math.radians(fov_deg * 0.5))
    sx = np.linspace(-1.0, 1.0, w, dtype=np.float32) * tan_half * asp
    sy = np.linspace(1.0, -1.0, h, dtype=np.float32) * tan_half
    gx, gy = np.meshgrid(sx, sy)

    yaw = math.radians(yaw_deg)
    pit = math.radians(max(-80.0, min(80.0, pitch_deg)))
    fwd = np.array([math.cos(pit) * math.cos(yaw), math.cos(pit) * math.sin(yaw), math.sin(pit)], dtype=np.float32)
    up_w = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    right = np.cross(fwd, up_w)
    right /= max(1e-6, float(np.linalg.norm(right)))
    up = np.cross(right, fwd)

    dx = fwd[0] + gx * right[0] + gy * up[0]
    dy = fwd[1] + gx * right[1] + gy * up[1]
    dz = fwd[2] + gx * right[2] + gy * up[2]

    ax, ay, az = np.abs(dx), np.abs(dy), np.abs(dz)
    out = np.zeros((h, w, 3), dtype=np.uint8)
    face_arrs = {k: np.asarray(im.convert("RGB"), dtype=np.uint8) for k, im in faces.items()}

    conds = [
        ("ft", (ax >= ay) & (ax >= az) & (dx >= 0)),
        ("bk", (ax >= ay) & (ax >= az) & (dx < 0)),
        ("lf", (ay > ax) & (ay >= az) & (dy >= 0)),
        ("rt", (ay > ax) & (ay >= az) & (dy < 0)),
        ("up", (az > ax) & (az > ay) & (dz >= 0)),
        ("dn", (az > ax) & (az > ay) & (dz < 0)),
    ]
    for fk, mask in conds:
        if not np.any(mask) or fk not in face_arrs:
            continue
        fa = face_arrs[fk]
        fh, fw = fa.shape[:2]
        rv, dv, fv = _GOLDSRC_SKY_BASIS[fk]
        vx, vy, vz = dx[mask], dy[mask], dz[mask]
        denom = np.maximum(1e-6, vx * fv[0] + vy * fv[1] + vz * fv[2])
        u_c = (vx * rv[0] + vy * rv[1] + vz * rv[2]) / denom
        v_c = (vx * dv[0] + vy * dv[1] + vz * dv[2]) / denom
        px = np.clip(((u_c * 0.5 + 0.5) * (fw - 1)).astype(np.int32), 0, fw - 1)
        py = np.clip(((v_c * 0.5 + 0.5) * (fh - 1)).astype(np.int32), 0, fh - 1)
        out[mask] = fa[py, px]
    return Image.fromarray(out, mode="RGB")


def save_goldsrc_skybox_tga(faces: dict[str, Image.Image], out_dir: str | Path, sky_name: str) -> dict[str, Any]:
    """Save all 6 GoldSrc skybox faces as uncompressed 24-bit TGA files (<name>up.tga .. <name>bk.tga)."""
    out_d = Path(out_dir).resolve()
    out_d.mkdir(parents=True, exist_ok=True)
    clean_nm = re.sub(r"[^a-zA-Z0-9_\-]", "_", sky_name.strip().lower()) or "sparta_sky"
    saved: list[str] = []
    for fk in ("up", "dn", "lf", "rt", "ft", "bk"):
        im = faces[fk].convert("RGB")
        p = out_d / f"{clean_nm}{fk}.tga"
        im.save(str(p), format="TGA", compression=None)
        saved.append(str(p))
    return {"ok": True, "sky_name": clean_nm, "files": saved, "sv_skyname_cmd": f'sv_skyname "{clean_nm}"'}


# ===========================================================================
# FEATURE 8: 1-Click AMXX 1.10 + ReAPI (.sma) Plugin Generator for Sprites
# ===========================================================================

SPRITE_AMXX_TEMPLATES: list[tuple[str, str]] = [
    ("vip_head_icon", "👑 Иконка над головой VIP / Админа (TE_PLAYERATTACHMENT)"),
    ("wall_ad_banner", "📢 Реклама / Баннер на стене карты (env_sprite + .ini)"),
    ("killmark_fx", "💥 Эффект / Киллмарк при убийстве (RG_CBasePlayer_Killed + TE_SPRITE)"),
]


def generate_sprite_amxx_sma(
    sprite_filename: str,
    template_key: str = "vip_head_icon",
    num_frames: int = 1,
    access_flag: str = "ADMIN_LEVEL_H",
    scale: float = 0.35,
    height_offset: int = 48,
    framerate: float = 10.0,
) -> dict[str, Any]:
    """Generate clean, minimal, warning-free AMXX 1.10 + ReAPI .sma tailored to a created CS 1.6 .spr!"""
    clean_spr = re.sub(r"[^a-zA-Z0-9_\-\.]", "_", Path(sprite_filename).name) or "sparta_sprite.spr"
    if not clean_spr.lower().endswith(".spr"):
        clean_spr += ".spr"
    stem = re.sub(r"[^a-zA-Z0-9_]", "_", Path(clean_spr).stem) or "sparta_spr"
    spr_path = f"sprites/{clean_spr}"
    flag_expr = access_flag if access_flag in ("0", "ADMIN_LEVEL_H", "ADMIN_RESERVATION", "ADMIN_BAN", "ADMIN_RCON") else "ADMIN_LEVEL_H"
    sc_val = max(0.05, min(5.0, float(scale)))
    fps_val = max(1.0, min(30.0, float(framerate)))
    h_off = max(16, min(96, int(height_offset)))

    if template_key == "vip_head_icon":
        sma = f"""// Generated by SPARTA 3D Model Studio PRO v3.0.0 (CS-SPARTA.COM)
// VIP / Admin Head Sprite Icon | AMXX 1.10 + ReAPI

#include <amxmodx>
#include <reapi>

#pragma semicolon 1

new const PLUGIN_NAME[]    = "SPARTA Head Sprite ({stem})";
new const PLUGIN_VERSION[] = "1.0.0";
new const PLUGIN_AUTHOR[]  = "SPARTA";

const ACCESS_FLAG = {flag_expr};
const SPRITE_HEIGHT = {h_off};
const SPRITE_LIFE_DEC = 150;
const Float:TASK_REFRESH_SEC = 14.0;
const TASK_ID_REFRESH = 4810;

new const SPRITE_FILE[] = "{spr_path}";

new g_iSprIndex;
new bool:g_bEnabled[MAX_PLAYERS + 1];

public plugin_precache()
{{
    g_iSprIndex = precache_model(SPRITE_FILE);
}}

public plugin_init()
{{
    register_plugin(PLUGIN_NAME, PLUGIN_VERSION, PLUGIN_AUTHOR);

    register_clcmd("say /icon", "CmdToggleIcon");
    register_clcmd("say_team /icon", "CmdToggleIcon");

    RegisterHookChain(RG_CBasePlayer_Spawn, "OnPlayerSpawn_Post", true);
    RegisterHookChain(RG_CBasePlayer_Killed, "OnPlayerKilled_Post", true);
}}

public plugin_end()
{{
    for (new i = 1; i <= MaxClients; i++)
        remove_task(TASK_ID_REFRESH + i);
}}

public client_putinserver(id)
{{
    g_bEnabled[id] = true;
}}

public client_disconnected(id)
{{
    g_bEnabled[id] = false;
    remove_task(TASK_ID_REFRESH + id);
    ClearHeadSprite(id);
}}

public CmdToggleIcon(id)
{{
    if (!is_user_connected(id) || is_user_bot(id) || is_user_hltv(id))
        return PLUGIN_HANDLED;

    if (ACCESS_FLAG != 0 && !(get_user_flags(id) & ACCESS_FLAG))
    {{
        client_print(id, print_chat, "[SPARTA] Доступно только для VIP/Админов.");
        return PLUGIN_HANDLED;
    }}

    g_bEnabled[id] = !g_bEnabled[id];
    if (g_bEnabled[id] && is_user_alive(id))
    {{
        ShowHeadSprite(id);
        client_print(id, print_chat, "[SPARTA] Иконка над головой включена.");
    }}
    else
    {{
        remove_task(TASK_ID_REFRESH + id);
        ClearHeadSprite(id);
        client_print(id, print_chat, "[SPARTA] Иконка над головой отключена.");
    }}
    return PLUGIN_HANDLED;
}}

public OnPlayerSpawn_Post(const id)
{{
    if (!is_user_alive(id) || is_user_bot(id) || is_user_hltv(id))
        return;

    if (!g_bEnabled[id])
        return;

    if (ACCESS_FLAG != 0 && !(get_user_flags(id) & ACCESS_FLAG))
        return;

    ShowHeadSprite(id);
    remove_task(TASK_ID_REFRESH + id);
    set_task(TASK_REFRESH_SEC, "TaskRefreshIcon", TASK_ID_REFRESH + id, _, _, "b");
}}

public OnPlayerKilled_Post(const iVictim, iAttacker, iGib)
{{
    remove_task(TASK_ID_REFRESH + iVictim);
    ClearHeadSprite(iVictim);
}}

public TaskRefreshIcon(iTaskId)
{{
    new id = iTaskId - TASK_ID_REFRESH;
    if (!(1 <= id <= MaxClients) || !is_user_alive(id) || !g_bEnabled[id])
    {{
        remove_task(iTaskId);
        return;
    }}
    ShowHeadSprite(id);
}}

stock ShowHeadSprite(const id)
{{
    message_begin(MSG_ALL, SVC_TEMPENTITY);
    write_byte(TE_PLAYERATTACHMENT);
    write_byte(id);
    write_coord(SPRITE_HEIGHT);
    write_short(g_iSprIndex);
    write_short(SPRITE_LIFE_DEC);
    message_end();
}}

stock ClearHeadSprite(const id)
{{
    message_begin(MSG_ALL, SVC_TEMPENTITY);
    write_byte(TE_KILLPLAYERATTACHMENTS);
    write_byte(id);
    message_end();
}}
"""
        fname = f"sparta_head_spr_{stem}.sma"

    elif template_key == "wall_ad_banner":
        sma = f"""// Generated by SPARTA 3D Model Studio PRO v3.0.0 (CS-SPARTA.COM)
// Wall Ad Banner Spawner (env_sprite) | Reads coords from configs/sparta_banners.ini

#include <amxmodx>
#include <reapi>

#pragma semicolon 1

new const PLUGIN_NAME[]    = "SPARTA Wall Banner ({stem})";
new const PLUGIN_VERSION[] = "1.0.0";
new const PLUGIN_AUTHOR[]  = "SPARTA";

new const SPRITE_FILE[]  = "{spr_path}";
new const CONFIG_FILE[]  = "sparta_banners.ini";
const Float:DEFAULT_SCALE = {sc_val:.2f};
const Float:DEFAULT_FPS   = {fps_val:.1f};
const SPRITE_STARTON_FLAG = 1; // SF_SPRITE_STARTON

public plugin_precache()
{{
    precache_model(SPRITE_FILE);
}}

public plugin_init()
{{
    register_plugin(PLUGIN_NAME, PLUGIN_VERSION, PLUGIN_AUTHOR);
    LoadMapBanners();
}}

stock LoadMapBanners()
{{
    new szConfigs[128], szPath[192], szMap[64];
    get_localinfo("amxx_configsdir", szConfigs, charsmax(szConfigs));
    formatex(szPath, charsmax(szPath), "%s/%s", szConfigs, CONFIG_FILE);
    if (!file_exists(szPath))
        return;

    get_mapname(szMap, charsmax(szMap));

    new fp = fopen(szPath, "rt");
    if (!fp)
        return;

    new szLine[256], szRes[96], szOrg[64], szAng[64], szSc[16];
    new bool:bInSection = false;

    while (!feof(fp))
    {{
        fgets(fp, szLine, charsmax(szLine));
        trim(szLine);
        if (!szLine[0] || szLine[0] == ';' || (szLine[0] == '/' && szLine[1] == '/'))
            continue;

        if (szLine[0] == '[')
        {{
            new szSec[64];
            copy(szSec, charsmax(szSec), szLine[1]);
            new iEnd = contain(szSec, "]");
            if (iEnd > 0) szSec[iEnd] = EOS;
            bInSection = bool:equali(szSec, szMap);
            continue;
        }}

        if (!bInSection)
            continue;

        szSc[0] = EOS;
        if (parse(szLine, szRes, charsmax(szRes), szOrg, charsmax(szOrg), szAng, charsmax(szAng), szSc, charsmax(szSc)) < 3)
            continue;

        new Float:vecOrg[3], Float:vecAng[3];
        if (!ParseVec3(szOrg, vecOrg) || !ParseVec3(szAng, vecAng))
            continue;

        new Float:flScale = szSc[0] ? str_to_float(szSc) : DEFAULT_SCALE;
        SpawnWallSprite(vecOrg, vecAng, flScale);
    }}
    fclose(fp);
}}

stock bool:ParseVec3(const szText[], Float:vecOut[3])
{{
    new s1[20], s2[20], s3[20];
    if (parse(szText, s1, charsmax(s1), s2, charsmax(s2), s3, charsmax(s3)) != 3)
        return false;
    vecOut[0] = str_to_float(s1);
    vecOut[1] = str_to_float(s2);
    vecOut[2] = str_to_float(s3);
    return true;
}}

stock SpawnWallSprite(const Float:vecOrg[3], const Float:vecAng[3], const Float:flScale)
{{
    new iEnt = rg_create_entity("env_sprite");
    if (is_nullent(iEnt))
        return;

    set_entvar(iEnt, var_model, SPRITE_FILE);
    set_entvar(iEnt, var_origin, vecOrg);
    set_entvar(iEnt, var_angles, vecAng);
    set_entvar(iEnt, var_scale, flScale);
    set_entvar(iEnt, var_framerate, DEFAULT_FPS);
    set_entvar(iEnt, var_rendermode, kRenderTransAlpha);
    set_entvar(iEnt, var_renderamt, 255.0);
    set_entvar(iEnt, var_spawnflags, SPRITE_STARTON_FLAG);
    set_entvar(iEnt, var_frame, 0.0);
}}
"""
        fname = f"sparta_wall_banner_{stem}.sma"

    else:  # killmark_fx
        sc_byte = max(2, min(40, int(round(sc_val * 20.0))))
        sma = f"""// Generated by SPARTA 3D Model Studio PRO v3.0.0 (CS-SPARTA.COM)
// Kill Effect Sprite (TE_SPRITE on Kill) | AMXX 1.10 + ReAPI

#include <amxmodx>
#include <reapi>

#pragma semicolon 1

new const PLUGIN_NAME[]    = "SPARTA Kill Sprite ({stem})";
new const PLUGIN_VERSION[] = "1.0.0";
new const PLUGIN_AUTHOR[]  = "SPARTA";

const ACCESS_FLAG = {flag_expr};
const SPRITE_SCALE_10 = {sc_byte};
const SPRITE_BRIGHTNESS = 235;

new const SPRITE_FILE[] = "{spr_path}";

new g_iSprIndex;

public plugin_precache()
{{
    g_iSprIndex = precache_model(SPRITE_FILE);
}}

public plugin_init()
{{
    register_plugin(PLUGIN_NAME, PLUGIN_VERSION, PLUGIN_AUTHOR);
    RegisterHookChain(RG_CBasePlayer_Killed, "OnPlayerKilled_Post", true);
}}

public OnPlayerKilled_Post(const iVictim, const iAttacker, iGib)
{{
    if (!(1 <= iAttacker <= MaxClients) || iAttacker == iVictim)
        return;

    if (!is_user_connected(iAttacker) || is_user_bot(iAttacker) || is_user_hltv(iAttacker))
        return;

    if (ACCESS_FLAG != 0 && !(get_user_flags(iAttacker) & ACCESS_FLAG))
        return;

    new iOrigin[3];
    get_user_origin(iVictim, iOrigin);

    message_begin(MSG_PVS, SVC_TEMPENTITY, iOrigin);
    write_byte(TE_SPRITE);
    write_coord(iOrigin[0]);
    write_coord(iOrigin[1]);
    write_coord(iOrigin[2] + 24);
    write_short(g_iSprIndex);
    write_byte(SPRITE_SCALE_10);
    write_byte(SPRITE_BRIGHTNESS);
    message_end();
}}
"""
        fname = f"sparta_kill_spr_{stem}.sma"

    return {
        "filename": fname,
        "code": sma,
        "sprite_path": spr_path,
        "num_frames": num_frames,
    }


# ===========================================================================
# FEATURE 9: Video (MP4/WMV/AVI/WebM/GIF) -> Sprite + Manual Pixel Touch-Up
# ===========================================================================

def extract_video_frames_for_sprite(
    video_path: str | Path,
    start_sec: float = 0.0,
    end_sec: float = 3.0,
    num_frames: int = 16,
    target_w: int = 128,
    target_h: int = 128,
    fit_mode: str = "contain",
    bg_mode: str | None = None,
    bg_tolerance: int = 36,
) -> list[Image.Image]:
    """Extract evenly spaced frames from MP4 / WMV / AVI / WebM / GIF / WebP into sprite-ready RGBA frames."""
    p = Path(video_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Видеофайл не найден: {p}")

    ext = p.suffix.lower()
    raw_frames: list[Image.Image] = []

    if ext in (".gif", ".webp", ".apng"):
        with Image.open(p) as im:
            n_tot = max(1, int(getattr(im, "n_frames", 1)))
            n_want = max(1, min(32, int(num_frames)))
            idxs = [int(round(i * (n_tot - 1) / float(max(1, n_want - 1)))) for i in range(n_want)] if n_want > 1 else [0]
            for fi in idxs:
                im.seek(fi)
                raw_frames.append(im.convert("RGBA").copy())
    else:
        ff = shutil.which("ffmpeg")
        if ff:
            tmp_d = Path(tempfile.mkdtemp(prefix="sparta_vid_"))
            try:
                dur = max(0.2, float(end_sec) - float(start_sec))
                fps_out = max(1.0, float(num_frames) / dur)
                cmd = [
                    ff, "-y", "-ss", f"{max(0.0, float(start_sec)):.2f}",
                    "-t", f"{dur:.2f}", "-i", str(p),
                    "-vf", f"fps={fps_out:.3f}",
                    "-vframes", str(max(1, min(32, int(num_frames)))),
                    str(tmp_d / "f_%03d.png"),
                ]
                subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
                for fp in sorted(tmp_d.glob("f_*.png")):
                    with Image.open(fp) as im:
                        raw_frames.append(im.convert("RGBA").copy())
            finally:
                shutil.rmtree(tmp_d, ignore_errors=True)

        if not raw_frames and platform.system() == "Windows":
            raw_frames = decode_video_frames_media_foundation(p, start_sec=start_sec, end_sec=end_sec, num_frames=num_frames)

    if not raw_frames:
        raise RuntimeError(
            f"Не удалось декодировать видео '{p.name}'. На Windows поддерживаются MP4/WMV/AVI/GIF/WebP; "
            "для WebM/MKV установите ffmpeg в PATH."
        )

    out: list[Image.Image] = []
    for im in raw_frames:
        fitted = fit_image_to_sprite_canvas(im, target_w, target_h, fit_mode=fit_mode, bg_rgba=(0, 0, 0, 0))
        if bg_mode and bg_mode != "none":
            fitted = remove_sprite_background(fitted, mode=bg_mode, tolerance=bg_tolerance)
        out.append(fitted)
    return out


def magic_wand_erase_at(img: Image.Image, px: int, py: int, tolerance: int = 36) -> Image.Image:
    """Connected-component Magic Wand erase starting strictly from the clicked pixel (px, py)."""
    rgba = img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8).copy()
    h, w = arr.shape[:2]
    x = max(0, min(w - 1, int(px)))
    y = max(0, min(h - 1, int(py)))
    ref = arr[y, x, :3].astype(np.float32)
    rgb = arr[..., :3].astype(np.float32)
    tol_sq = (float(max(4, min(140, tolerance))) * 1.55) ** 2
    cand = (np.sum((rgb - ref[None, None, :]) ** 2, axis=2) <= tol_sq) & (arr[..., 3] > 10)
    if not cand[y, x]:
        return rgba
    labeled, _ = ndimage.label(cand)
    lbl = int(labeled[y, x])
    if lbl > 0:
        arr[labeled == lbl, 3] = 0
    return Image.fromarray(arr, mode="RGBA")


def eraser_stroke_at(img: Image.Image, px: int, py: int, radius: int = 8) -> Image.Image:
    """Erase a circular brush stamp at (px, py) on an RGBA sprite frame."""
    rgba = img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8).copy()
    h, w = arr.shape[:2]
    r = max(1, min(64, int(radius)))
    x0 = max(0, int(px) - r)
    x1 = min(w, int(px) + r + 1)
    y0 = max(0, int(py) - r)
    y1 = min(h, int(py) + r + 1)
    if x1 <= x0 or y1 <= y0:
        return rgba
    yy, xx = np.mgrid[y0:y1, x0:x1]
    mask = ((xx - int(px)) ** 2 + (yy - int(py)) ** 2) <= (r * r)
    arr[y0:y1, x0:x1, 3][mask] = 0
    return Image.fromarray(arr, mode="RGBA")


def rotate_or_flip_frame(img: Image.Image, op: str) -> Image.Image:
    """Quick 90° rotate or horizontal/vertical flip on a sprite frame."""
    im = img.convert("RGBA")
    if op == "rot90":
        return im.transpose(Image.Transpose.ROTATE_270)
    if op == "flip_h":
        return im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if op == "flip_v":
        return im.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    return im
