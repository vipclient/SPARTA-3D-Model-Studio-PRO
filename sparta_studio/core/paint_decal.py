"""3D Text/Logo Surface Projector, CS-SPARTA.COM Branding, 3D Extruded Text, and Layered Texture Paint Engine (Sections 8 & 9)."""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from sparta_studio.core.mdl_v10 import MdlModel, MdlTexture
from sparta_studio.core.project_format import PaintLayerData
from sparta_studio.core.smd_qc import SmdData, SmdTriangle, SmdVertex
from sparta_studio.core.team_recolor import quantize_to_goldsrc


WINDOWS_FONTS_DIR = Path(r"C:\Windows\Fonts")

AVAILABLE_FONTS: dict[str, str] = {
    "Impact (Жирный игровой)": "impact.ttf",
    "Arial Bold": "arialbd.ttf",
    "Segoe UI Bold": "segoeuib.ttf",
    "Consolas Bold (Техно)": "consolab.ttf",
    "Verdana Bold": "verdanab.ttf",
    "Times New Roman Bold": "timesbd.ttf",
    "Tahoma Bold": "tahomabd.ttf",
    "Georgia Bold": "georgiab.ttf",
}


def load_ttf_font(font_key: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fname = AVAILABLE_FONTS.get(font_key, font_key)
    cands = [
        Path(fname),
        WINDOWS_FONTS_DIR / fname,
        WINDOWS_FONTS_DIR / "arialbd.ttf",
        WINDOWS_FONTS_DIR / "arial.ttf",
        # Cross-platform Linux TrueType fonts (with full Cyrillic support)
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"),
        Path("/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
    ]
    for c in cands:
        if c.is_file():
            try:
                return ImageFont.truetype(str(c), max(6, int(size)))
            except Exception:
                continue
    return ImageFont.load_default()


AD_TEXT_PRESETS: dict[str, dict[str, Any]] = {
    "sparta_site": {
        "label": "CS-SPARTA.COM",
        "text": "CS-SPARTA.COM",
        "font_key": "Impact (Жирный игровой)",
        "style": "metallic",
        "color_hex": "#F5C542",
        "stroke_hex": "#111111",
        "stroke_width": 3,
        "bg_enabled": False,
        "bg_hex": "#0E131D",
        "bg_border_hex": "#F5C542",
        "width_3d": 12.0,
    },
    "server_ip": {
        "label": "IP Сервера",
        "text": "CS-SPARTA.COM\nIP: 185.10.10.10:27015",
        "font_key": "Arial Bold",
        "style": "normal",
        "color_hex": "#FFFFFF",
        "stroke_hex": "#0A0C10",
        "stroke_width": 2,
        "bg_enabled": True,
        "bg_hex": "#111622",
        "bg_border_hex": "#F5C542",
        "width_3d": 14.0,
    },
    "telegram": {
        "label": "Telegram",
        "text": "TELEGRAM\n@CS_SPARTA",
        "font_key": "Segoe UI Bold",
        "style": "glow",
        "color_hex": "#38BDF8",
        "stroke_hex": "#082F49",
        "stroke_width": 2,
        "bg_enabled": True,
        "bg_hex": "#0B1624",
        "bg_border_hex": "#38BDF8",
        "width_3d": 12.0,
    },
    "vip_tag": {
        "label": "VIP / ADMIN",
        "text": "VIP • SPARTA",
        "font_key": "Impact (Жирный игровой)",
        "style": "relief",
        "color_hex": "#F5C542",
        "stroke_hex": "#240606",
        "stroke_width": 3,
        "bg_enabled": True,
        "bg_hex": "#7A1216",
        "bg_border_hex": "#F5C542",
        "width_3d": 11.0,
    },
}


# ---------------------------------------------------------------------------
# Section 8: Text & Logo Stamp Renderer (RU/EN, Multi-line, Ad Plate, Stroke, Shadow, Curvature, Engrave, Metallic, Glow)
# ---------------------------------------------------------------------------

def render_text_stamp_rgba(
    text: str,
    font_key: str = "Impact (Жирный игровой)",
    font_size: int = 36,
    color_hex: str = "#F5C542",
    stroke_width: int = 2,
    stroke_hex: str = "#111111",
    shadow: bool = True,
    opacity: float = 1.0,
    rotation_deg: float = 0.0,
    skew_x: float = 0.0,
    curvature: float = 0.0,      # -1.0 .. +1.0 arc curve
    flip_h: bool = False,
    flip_v: bool = False,
    style: str = "normal",       # normal | engrave | metallic | relief | glow
    bg_enabled: bool = False,
    bg_hex: str = "#0E131D",
    bg_opacity: float = 0.82,
    bg_border_hex: str = "#F5C542",
    bg_border_width: int = 2,
    bg_radius: int = 10,
) -> Image.Image:
    """Render high-quality Russian/English single- or multi-line text / ad banner with surface effects into RGBA."""
    clean_text = (text or "").replace("\\n", "\n").strip("\r")
    if not clean_text.strip():
        return Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    font = load_ttf_font(font_key, font_size)
    line_spacing = max(3, int(round(font_size * 0.18)))

    def _hex_rgba(hx: str, a: int = 255) -> tuple[int, int, int, int]:
        s = hx.strip().lstrip("#")
        if len(s) != 6:
            return (245, 197, 66, a)
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), a)

    dummy = ImageDraw.Draw(Image.new("RGBA", (16, 16)))
    bbox = dummy.multiline_textbbox(
        (0, 0), clean_text, font=font, stroke_width=stroke_width, align="center", spacing=line_spacing,
    )
    tw = max(8, int(math.ceil(bbox[2] - bbox[0])))
    th = max(8, int(math.ceil(bbox[3] - bbox[1])))
    pad = max(16, int(font_size * 0.55) + stroke_width * 2 + (10 if bg_enabled else 0))
    cw, ch = int(tw + pad * 2), int(th + pad * 2)

    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    ox, oy = int(round(pad - bbox[0])), int(round(pad - bbox[1]))

    if bg_enabled:
        bp_x = max(8, int(font_size * 0.35))
        bp_y = max(6, int(font_size * 0.24))
        rx0 = max(2, pad - bp_x)
        ry0 = max(2, pad - bp_y)
        rx1 = min(cw - 3, pad + tw + bp_x)
        ry1 = min(ch - 3, pad + th + bp_y)
        rad = max(2, min(bg_radius, (ry1 - ry0) // 2))
        bg_alpha = int(round(max(0.05, min(1.0, bg_opacity)) * 255))
        brd_w = max(0, int(bg_border_width))
        draw.rounded_rectangle(
            [rx0, ry0, rx1, ry1],
            radius=rad,
            fill=_hex_rgba(bg_hex, bg_alpha),
            outline=_hex_rgba(bg_border_hex, min(255, bg_alpha + 40)) if brd_w > 0 else None,
            width=brd_w,
        )

    if style == "glow":
        glow_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow_layer)
        gd.multiline_text(
            (ox, oy), clean_text, font=font, fill=_hex_rgba(color_hex, 230),
            stroke_width=stroke_width + 2, stroke_fill=_hex_rgba(color_hex, 200),
            align="center", spacing=line_spacing,
        )
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=max(2.0, font_size * 0.12)))
        canvas = Image.alpha_composite(canvas, glow_layer)
        draw = ImageDraw.Draw(canvas)

    if shadow and style != "engrave":
        sh_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh_layer)
        off = max(2, font_size // 14)
        sd.multiline_text((ox + off, oy + off), clean_text, font=font, fill=(0, 0, 0, 175), align="center", spacing=line_spacing)
        sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(radius=1.5))
        canvas = Image.alpha_composite(canvas, sh_layer)
        draw = ImageDraw.Draw(canvas)

    if style == "engrave":
        draw.multiline_text((ox + 1, oy + 1), clean_text, font=font, fill=(255, 255, 255, 130), align="center", spacing=line_spacing)
        draw.multiline_text((ox - 1, oy - 1), clean_text, font=font, fill=(10, 10, 12, 200), align="center", spacing=line_spacing)
        draw.multiline_text((ox, oy), clean_text, font=font, fill=(32, 34, 38, 175), align="center", spacing=line_spacing)
    elif style == "relief":
        draw.multiline_text((ox - 1, oy - 1), clean_text, font=font, fill=(255, 255, 255, 170), align="center", spacing=line_spacing)
        draw.multiline_text((ox + 2, oy + 2), clean_text, font=font, fill=(0, 0, 0, 180), align="center", spacing=line_spacing)
        draw.multiline_text(
            (ox, oy), clean_text, font=font, fill=_hex_rgba(color_hex, 255),
            stroke_width=stroke_width, stroke_fill=_hex_rgba(stroke_hex, 255),
            align="center", spacing=line_spacing,
        )
    elif style == "metallic":
        mask = Image.new("L", (cw, ch), 0)
        ImageDraw.Draw(mask).multiline_text((ox, oy), clean_text, font=font, fill=255, align="center", spacing=line_spacing)
        arr = np.zeros((ch, cw, 4), dtype=np.uint8)
        cr, cg, cb, _ = _hex_rgba(color_hex)
        for y in range(ch):
            t = (y - pad) / float(max(1, th))
            sheen = 0.55 + 0.55 * math.sin(max(0.0, min(1.0, t)) * math.pi * 1.8)
            arr[y, :, 0] = min(255, int(cr * sheen + 38 * max(0.0, sheen - 0.8)))
            arr[y, :, 1] = min(255, int(cg * sheen + 38 * max(0.0, sheen - 0.8)))
            arr[y, :, 2] = min(255, int(cb * sheen + 30 * max(0.0, sheen - 0.8)))
            arr[y, :, 3] = 255
        grad = Image.fromarray(arr, mode="RGBA")
        if stroke_width > 0:
            draw.multiline_text(
                (ox, oy), clean_text, font=font, fill=(0, 0, 0, 0),
                stroke_width=stroke_width, stroke_fill=_hex_rgba(stroke_hex, 255),
                align="center", spacing=line_spacing,
            )
        canvas.paste(grad, (0, 0), mask)
    else:
        draw.multiline_text(
            (ox, oy), clean_text, font=font, fill=_hex_rgba(color_hex, 255),
            stroke_width=stroke_width, stroke_fill=_hex_rgba(stroke_hex, 255),
            align="center", spacing=line_spacing,
        )

    # Optional curvature (vertical arc warp)
    if abs(curvature) > 0.02:
        src_arr = np.array(canvas, dtype=np.uint8)
        warped = np.zeros_like(src_arr)
        amp = curvature * th * 0.65
        for x in range(cw):
            nx = (x - cw * 0.5) / max(1.0, tw * 0.5)
            dy = int(round(amp * (nx * nx)))
            if dy == 0:
                warped[:, x] = src_arr[:, x]
            elif dy > 0 and dy < ch:
                warped[dy:, x] = src_arr[: ch - dy, x]
            elif dy < 0 and -dy < ch:
                warped[: ch + dy, x] = src_arr[-dy:, x]
        canvas = Image.fromarray(warped, mode="RGBA")

    if abs(skew_x) > 0.01:
        canvas = canvas.transform(
            canvas.size, Image.Transform.AFFINE,
            (1, -skew_x, skew_x * ch * 0.5, 0, 1, 0),
            resample=Image.Resampling.BICUBIC,
        )
    if flip_h:
        canvas = canvas.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if flip_v:
        canvas = canvas.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    if abs(rotation_deg) > 0.1:
        canvas = canvas.rotate(rotation_deg, expand=True, resample=Image.Resampling.BICUBIC)

    if opacity < 0.999:
        a = canvas.getchannel("A").point(lambda v: int(v * max(0.0, min(1.0, opacity))))
        canvas.putalpha(a)

    bb = canvas.getbbox()
    return canvas.crop(bb) if bb else canvas


def prepare_logo_stamp_rgba(
    img_path: str | Path,
    scale: float = 1.0,
    opacity: float = 1.0,
    rotation_deg: float = 0.0,
    flip_h: bool = False,
    flip_v: bool = False,
) -> Image.Image:
    img = Image.open(img_path).convert("RGBA")
    if abs(scale - 1.0) > 0.01:
        nw = max(4, int(round(img.width * scale)))
        nh = max(4, int(round(img.height * scale)))
        img = img.resize((nw, nh), Image.Resampling.LANCZOS)
    if flip_h:
        img = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if flip_v:
        img = img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    if abs(rotation_deg) > 0.1:
        img = img.rotate(rotation_deg, expand=True, resample=Image.Resampling.BICUBIC)
    if opacity < 0.999:
        a = img.getchannel("A").point(lambda v: int(v * max(0.0, min(1.0, opacity))))
        img.putalpha(a)
    return img


def generate_3d_extruded_text_tris(
    text: str,
    bone_idx: int,
    origin: list[float],
    normal: list[float],
    material: str,
    width_units: float = 6.0,
    depth_units: float = 0.35,
    cam_right: list[float] | None = None,
    cam_up: list[float] | None = None,
) -> list[SmdTriangle]:
    """
    Generate real optimized 3D extruded geometric lettering attached to a model bone & surface normal (Section 8).
    Uses compact voxel-merged 2D glyph silhouette extruded along `normal` so polycount stays CS 1.6 safe!
    """
    stamp = render_text_stamp_rgba(text, font_size=28, stroke_width=0, shadow=False, style="normal")
    # Downsample to crisp low-poly grid (<= 48 columns) to keep GoldSrc triangle budget tiny
    target_w = min(44, max(12, len(text) * 5))
    target_h = max(6, int(round(stamp.height * (target_w / float(max(1, stamp.width))))))
    mask = np.array(stamp.getchannel("A").resize((target_w, target_h), Image.Resampling.BILINEAR)) > 110

    n = np.asarray(normal, dtype=np.float64)
    nl = float(np.linalg.norm(n))
    n = n / nl if nl > 1e-6 else np.array([0.0, 0.0, 1.0])
    if cam_up is not None and cam_right is not None:
        cu = np.asarray(cam_up, dtype=np.float64)
        cr = np.asarray(cam_right, dtype=np.float64)
        bitangent = cu - np.dot(cu, n) * n
        bl = float(np.linalg.norm(bitangent))
        if bl < 1e-4:
            bitangent = np.cross(n, cr)
            bl = float(np.linalg.norm(bitangent))
        bitangent = bitangent / max(1e-6, bl)
        tangent = np.cross(bitangent, n)
        tl = float(np.linalg.norm(tangent))
        tangent = tangent / max(1e-6, tl)
        if float(np.dot(tangent, cr)) < 0.0:
            tangent = -tangent
    else:
        ref = np.array([0.0, 0.0, 1.0]) if abs(n[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
        bitangent = ref - np.dot(ref, n) * n
        bitangent /= max(1e-6, float(np.linalg.norm(bitangent)))
        tangent = np.cross(bitangent, n)
        tangent /= max(1e-6, float(np.linalg.norm(tangent)))

    cell = width_units / float(max(1, target_w))
    org = np.asarray(origin, dtype=np.float64) + n * 0.06  # slight lift so zero Z-fighting
    tris: list[SmdTriangle] = []

    def add_quad(p0, p1, p2, p3, qn):
        v0 = SmdVertex(bone_idx, p0.tolist(), qn.tolist(), [0.5, 0.5])
        v1 = SmdVertex(bone_idx, p1.tolist(), qn.tolist(), [0.52, 0.5])
        v2 = SmdVertex(bone_idx, p2.tolist(), qn.tolist(), [0.52, 0.52])
        v3 = SmdVertex(bone_idx, p3.tolist(), qn.tolist(), [0.5, 0.52])
        tris.append(SmdTriangle(material, [v0, v1, v2]))
        tris.append(SmdTriangle(material, [v0, v2, v3]))

    # Merge horizontal spans per row to slash triangle count dramatically!
    for r in range(target_h):
        c = 0
        while c < target_w:
            if not mask[r, c]:
                c += 1
                continue
            c0 = c
            while c < target_w and mask[r, c]:
                c += 1
            c1 = c
            u0 = (c0 - target_w * 0.5) * cell
            u1 = (c1 - target_w * 0.5) * cell
            v0 = ((target_h - r - 1) - target_h * 0.5) * cell
            v1 = ((target_h - r) - target_h * 0.5) * cell

            b0 = org + tangent * u0 + bitangent * v0
            b1 = org + tangent * u1 + bitangent * v0
            b2 = org + tangent * u1 + bitangent * v1
            b3 = org + tangent * u0 + bitangent * v1
            f0, f1, f2, f3 = b0 + n * depth_units, b1 + n * depth_units, b2 + n * depth_units, b3 + n * depth_units
            # Front cap + side walls
            add_quad(f0, f1, f2, f3, n)
            add_quad(b0, b1, f1, f0, -bitangent)
            add_quad(b3, f3, f2, b2, bitangent)
            add_quad(b0, f0, f3, b3, -tangent)
            add_quad(b1, b2, f2, f1, tangent)
    return tris


def build_2d_uv_stamp_overlay(tex_w: int, tex_h: int, stamp: Image.Image, u: float, v: float) -> Image.Image:
    """Place an RGBA stamp directly at UV (u, v) on a transparent overlay canvas of size (tex_w, tex_h)."""
    base = Image.new("RGBA", (max(1, int(tex_w)), max(1, int(tex_h))), (0, 0, 0, 0))
    px = int(round((u % 1.0) * (base.width - 1)))
    py = int(round((v % 1.0) * (base.height - 1)))
    base.paste(stamp, (px - stamp.width // 2, py - stamp.height // 2), stamp)
    return base


def _compute_smoothed_surface_frame(
    projection_meshes: list[dict[str, Any]],
    hit_pos: np.ndarray,
    hit_norm: np.ndarray,
    cam_right: np.ndarray,
    cam_up: np.ndarray,
    cam_eye: np.ndarray | None,
    width_3d: float,
    rotation_deg: float = 0.0,
    smooth_normal: bool = True,
    auto_level: bool = True,
    only_tex_idx: int | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float | None, float | None]:
    """
    Build a smooth, level, curvature-aware orthonormal frame (r_axis, u_axis, hn) at hit_pos.
    Returns (r_axis, u_axis, hn, radius_x_or_None, radius_y_or_None).
    - Smooths noisy single-triangle normals over neighboring front-facing triangles.
    - Auto-levels horizontal axis against world Z-up on upright surfaces (chests/backs/gun sides)
      so text never tilts awkwardly when clicking slanted triangles or orbited cameras.
    - Estimates local horizontal & vertical bend radii (R_x, R_y) for conformal arc-length wrapping.
    """
    hp = np.asarray(hit_pos, dtype=np.float32).reshape(3)
    hn = np.asarray(hit_norm, dtype=np.float32).reshape(3)
    nl = float(np.linalg.norm(hn))
    hn = hn / nl if nl > 1e-6 else np.array([0.0, -1.0, 0.0], dtype=np.float32)

    if cam_eye is not None:
        vdir = np.asarray(cam_eye, dtype=np.float32).reshape(3) - hp
        if float(np.dot(hn, vdir)) < 0.0:
            hn = -hn

    # 1. Area- & Gaussian-weighted normal smoothing over local surface patch
    patch_pts: list[np.ndarray] = []
    if smooth_normal and projection_meshes:
        sm_rad = max(1.6, min(9.0, float(width_3d) * 0.42))
        sm_rad2 = sm_rad * sm_rad
        acc_n = hn.astype(np.float64) * 0.15
        for pm in projection_meshes:
            if only_tex_idx is not None and int(pm["tex_idx"]) != only_tex_idx:
                continue
            sp = pm.get("skinned_pos")
            if sp is None or len(sp) < 3:
                continue
            pts = sp.reshape(-1, 3, 3)
            cents = pts.mean(axis=1)
            dvec = cents - hp[None, :]
            d2 = np.einsum("ij,ij->i", dvec, dvec)
            near = d2 <= sm_rad2
            if not np.any(near):
                continue
            n_pts = pts[near]
            e1 = n_pts[:, 1] - n_pts[:, 0]
            e2 = n_pts[:, 2] - n_pts[:, 0]
            fn = np.cross(e1, e2)
            area2 = np.linalg.norm(fn, axis=1)
            ok = area2 > 1e-6
            if not np.any(ok):
                continue
            fn_u = fn[ok] / area2[ok, None]
            dots = np.einsum("ij,j->i", fn_u, hn)
            # Align only triangles facing the same outward side (ignore opposite side of thin torso/blade!)
            front = dots > 0.25
            if not np.any(front):
                continue
            w_g = np.exp(-d2[near][ok][front] / max(0.5, 0.55 * sm_rad2)) * area2[ok][front] * dots[front]
            acc_n += (fn_u[front] * w_g[:, None]).sum(axis=0)
            patch_pts.append(cents[near][ok][front])

        al = float(np.linalg.norm(acc_n))
        if al > 1e-6:
            hn_cand = (acc_n / al).astype(np.float32)
            if float(np.dot(hn_cand, hn)) > 0.35:
                hn = hn_cand

    # 2. Build upright orthonormal basis (auto-level to world Z-up on non-top/bottom surfaces)
    cr = np.asarray(cam_right, dtype=np.float32).reshape(3)
    cu = np.asarray(cam_up, dtype=np.float32).reshape(3)
    world_up = np.array([0.0, 0.0, 1.0], dtype=np.float32)

    if auto_level and abs(float(hn[2])) < 0.80:
        # Lock vertical up to world Z projected onto tangent plane -> always horizontal & straight!
        ref_up = world_up if float(np.dot(cu, world_up)) >= -0.2 else -world_up
        u_axis = ref_up - float(np.dot(ref_up, hn)) * hn
    else:
        u_axis = cu - float(np.dot(cu, hn)) * hn

    ul = float(np.linalg.norm(u_axis))
    if ul < 1e-4:
        u_axis = np.cross(hn, cr)
        ul = float(np.linalg.norm(u_axis))
    if ul < 1e-4:
        fallback = world_up if abs(float(hn[2])) < 0.9 else np.array([1.0, 0.0, 0.0], dtype=np.float32)
        u_axis = fallback - float(np.dot(fallback, hn)) * hn
        ul = float(np.linalg.norm(u_axis))
    u_axis = u_axis / max(1e-6, ul)

    r_axis = np.cross(u_axis, hn)
    rl = float(np.linalg.norm(r_axis))
    r_axis = r_axis / max(1e-6, rl)
    if float(np.dot(r_axis, cr)) < 0.0:
        r_axis = -r_axis
        u_axis = np.cross(hn, r_axis)
        u_axis /= max(1e-6, float(np.linalg.norm(u_axis)))

    if abs(rotation_deg) > 1e-3:
        rad = math.radians(rotation_deg)
        ca, sa = math.cos(rad), math.sin(rad)
        r_axis, u_axis = r_axis * ca + u_axis * sa, -r_axis * sa + u_axis * ca

    # 3. Estimate local convex curvature radii (R_x, R_y) for uniform arc-length wrapping
    rad_x: float | None = None
    rad_y: float | None = None
    if patch_pts:
        pp = np.vstack(patch_pts)
        if len(pp) >= 5:
            rel = pp - hp[None, :]
            px = np.einsum("ij,j->i", rel, r_axis)
            py = np.einsum("ij,j->i", rel, u_axis)
            pz = np.einsum("ij,j->i", rel, hn)
            # Fit tz ≈ -0.5 * kx * px^2 on points bending backward (pz <= 0.4)
            hw = max(0.5, float(width_3d) * 0.5)
            mx = (np.abs(px) > hw * 0.15) & (np.abs(py) < hw * 0.55) & (pz < 0.5)
            if int(mx.sum()) >= 3:
                x2 = px[mx] * px[mx]
                denom_x = float(np.sum(x2 * x2))
                if denom_x > 1e-4:
                    kx = float(-2.0 * np.sum(x2 * pz[mx]) / denom_x)
                    if kx > 1e-3:
                        rx_est = 1.0 / kx
                        if hw * 0.55 <= rx_est <= hw * 18.0:
                            rad_x = float(rx_est)
            my = (np.abs(py) > hw * 0.15) & (np.abs(px) < hw * 0.55) & (pz < 0.5)
            if int(my.sum()) >= 3:
                y2 = py[my] * py[my]
                denom_y = float(np.sum(y2 * y2))
                if denom_y > 1e-4:
                    ky = float(-2.0 * np.sum(y2 * pz[my]) / denom_y)
                    if ky > 1e-3:
                        ry_est = 1.0 / ky
                        if hw * 0.65 <= ry_est <= hw * 18.0:
                            rad_y = float(ry_est)

    return r_axis.astype(np.float32), u_axis.astype(np.float32), hn.astype(np.float32), rad_x, rad_y


def project_decal_onto_surface_3d(
    projection_meshes: list[dict[str, Any]],
    stamp_rgba: Image.Image,
    hit_pos: np.ndarray | list[float],
    hit_norm: np.ndarray | list[float],
    cam_right: np.ndarray | list[float],
    cam_up: np.ndarray | list[float],
    cam_eye: np.ndarray | list[float] | None = None,
    width_3d: float = 10.0,
    rotation_deg: float = 0.0,
    depth_3d: float | None = None,
    min_ndot: float = 0.14,
    only_tex_idx: int | None = None,
    smooth_normal: bool = True,
    auto_level: bool = True,
    wrap_curved: bool = True,
    exclude_hand_textures: bool = False,
    diag_out: dict[str, Any] | None = None,
) -> dict[int, Image.Image]:
    """
    Auto-leveled, curvature-wrapping 3D surface decal projector: projects any text/ad/logo stamp
    straight and evenly onto ANY spot of a 3D model!
    - Smooths noisy single-triangle normals over local patch so decals never tilt crookedly.
    - Auto-levels horizontal axis to world horizon on upright surfaces.
    - Uses conformal cylindrical/arc-length wrapping on curved chests, backs, sleeves, helmets,
      and weapon barrels so every letter keeps equal width without edge stretching or cutoff.
    - Optionally populates `diag_out` with mirrored-UV overlap & texture resolution quality metrics.
    Returns {tex_idx: RGBA PIL.Image overlay} for every texture touched by the decal.
    """
    if not projection_meshes or stamp_rgba.width < 2 or stamp_rgba.height < 2:
        return {}

    hp = np.asarray(hit_pos, dtype=np.float32).reshape(3)
    r_axis, u_axis, hn, rad_x, rad_y = _compute_smoothed_surface_frame(
        projection_meshes,
        hp,
        np.asarray(hit_norm, dtype=np.float32).reshape(3),
        np.asarray(cam_right, dtype=np.float32).reshape(3),
        np.asarray(cam_up, dtype=np.float32).reshape(3),
        np.asarray(cam_eye, dtype=np.float32).reshape(3) if cam_eye is not None else None,
        width_3d=width_3d,
        rotation_deg=rotation_deg,
        smooth_normal=smooth_normal,
        auto_level=auto_level,
        only_tex_idx=only_tex_idx,
    )

    w3 = max(0.5, float(width_3d))
    half_w = w3 * 0.5
    aspect = float(stamp_rgba.height) / float(max(1, stamp_rgba.width))
    half_h = max(0.25, half_w * aspect)
    # Curved wrap reaches slightly deeper around rounded torsos/sleeves while staying front-facing
    max_d = float(depth_3d) if depth_3d is not None else max(2.4, min(16.0, w3 * (0.62 if wrap_curved else 0.48)))
    eff_min_ndot = min(float(min_ndot), 0.08) if wrap_curved else float(min_ndot)

    stamp_arr = np.asarray(stamp_rgba.convert("RGBA"), dtype=np.float32)
    sh, sw = stamp_arr.shape[:2]

    out_bufs: dict[int, np.ndarray] = {}
    out_dims: dict[int, tuple[int, int]] = {}
    # Optional mirrored-UV detector tracks first written local-X per pixel (only when diag_out is passed)
    track_diag = diag_out is not None
    written_lx: dict[int, np.ndarray] = {}
    overlap_px_total = 0
    written_px_total = 0
    touched: set[int] = set()

    from sparta_studio.core.v15_tools import is_hand_texture_name

    for pm in projection_meshes:
        tidx = int(pm["tex_idx"])
        if only_tex_idx is not None and tidx != only_tex_idx:
            continue
        if exclude_hand_textures and pm.get("tex_name") and is_hand_texture_name(str(pm["tex_name"])):
            continue
        tex_w = int(pm["tex_w"])
        tex_h = int(pm["tex_h"])
        if tex_w < 2 or tex_h < 2:
            continue
        sp = pm["skinned_pos"]
        uvs = pm["uvs"]
        if len(sp) < 3 or len(uvs) != len(sp):
            continue

        pts = sp.reshape(-1, 3, 3)
        tuv = uvs.reshape(-1, 3, 2)

        # Face normal & backface cull against smoothed outward decal direction
        e1 = pts[:, 1] - pts[:, 0]
        e2 = pts[:, 2] - pts[:, 0]
        fn = np.cross(e1, e2)
        fn_len = np.linalg.norm(fn, axis=1)
        valid_f = fn_len > 1e-7
        if not np.any(valid_f):
            continue
        ndot = np.zeros(len(pts), dtype=np.float32)
        ndot[valid_f] = np.einsum("ij,j->i", fn[valid_f], hn) / fn_len[valid_f]
        cand_mask = valid_f & (ndot >= eff_min_ndot)
        if not np.any(cand_mask):
            continue

        rel = pts[cand_mask] - hp[None, None, :]
        lx = np.einsum("ijk,k->ij", rel, r_axis)
        ly = np.einsum("ijk,k->ij", rel, u_axis)
        lz = np.einsum("ijk,k->ij", rel, hn)

        # Conservative AABB culling in decal local space (slightly wider margin when arc-wrapping)
        cull_w = half_w * (1.20 if (wrap_curved and rad_x is not None) else 1.0)
        cull_h = half_h * (1.20 if (wrap_curved and rad_y is not None) else 1.0)
        in_box = (
            (lx.max(axis=1) >= -cull_w) & (lx.min(axis=1) <= cull_w)
            & (ly.max(axis=1) >= -cull_h) & (ly.min(axis=1) <= cull_h)
            & (lz.max(axis=1) >= -max_d) & (lz.min(axis=1) <= max_d)
        )
        hit_idxs = np.where(in_box)[0]
        if len(hit_idxs) == 0:
            continue

        cand_uv = tuv[cand_mask]
        if tidx not in out_bufs:
            out_bufs[tidx] = np.zeros((tex_h, tex_w, 4), dtype=np.uint8)
            out_dims[tidx] = (tex_w, tex_h)
            if track_diag:
                written_lx[tidx] = np.full((tex_h, tex_w), np.nan, dtype=np.float32)
        buf = out_bufs[tidx]

        for k in hit_idxs:
            u3 = cand_uv[k, :, 0]
            v3 = cand_uv[k, :, 1]
            # Keep triangle UV continuous in pixel space, then modulo-wrap into texture bounds
            u_base = math.floor(float(u3.min()))
            v_base = math.floor(float(v3.min()))
            px0, px1, px2 = (u3 - u_base) * tex_w
            py0, py1, py2 = (v3 - v_base) * tex_h

            denom = (py1 - py2) * (px0 - px2) + (px2 - px1) * (py0 - py2)
            if abs(denom) < 1e-4:
                continue

            x_min = int(math.floor(min(px0, px1, px2))) - 1
            x_max = int(math.ceil(max(px0, px1, px2))) + 1
            y_min = int(math.floor(min(py0, py1, py2))) - 1
            y_max = int(math.ceil(max(py0, py1, py2))) + 1
            if (x_max - x_min) > tex_w * 2 or (y_max - y_min) > tex_h * 2:
                continue

            xs = np.arange(x_min, x_max + 1, dtype=np.float32) + 0.5
            ys = np.arange(y_min, y_max + 1, dtype=np.float32) + 0.5
            gx, gy = np.meshgrid(xs, ys)

            inv_d = 1.0 / denom
            b0 = ((py1 - py2) * (gx - px2) + (px2 - px1) * (gy - py2)) * inv_d
            b1 = ((py2 - py0) * (gx - px2) + (px0 - px2) * (gy - py2)) * inv_d
            b2 = 1.0 - b0 - b1

            inside = (b0 >= -0.025) & (b1 >= -0.025) & (b2 >= -0.025)
            if not np.any(inside):
                continue

            bi0, bi1, bi2 = b0[inside], b1[inside], b2[inside]
            tx = lx[k, 0] * bi0 + lx[k, 1] * bi1 + lx[k, 2] * bi2
            ty = ly[k, 0] * bi0 + ly[k, 1] * bi1 + ly[k, 2] * bi2
            tz = lz[k, 0] * bi0 + lz[k, 1] * bi1 + lz[k, 2] * bi2

            # Conformal cylindrical arc-length mapping along curved surfaces (equal letter spacing!)
            if wrap_curved and rad_x is not None:
                arc_x = rad_x * np.arctan2(tx, np.maximum(0.25 * rad_x, rad_x + tz))
            else:
                arc_x = tx
            if wrap_curved and rad_y is not None:
                arc_y = rad_y * np.arctan2(ty, np.maximum(0.25 * rad_y, rad_y + tz))
            else:
                arc_y = ty

            su = (arc_x / half_w) * 0.5 + 0.5
            sv = 0.5 - (arc_y / half_h) * 0.5
            in_stamp = (su >= 0.0) & (su <= 1.0) & (sv >= 0.0) & (sv <= 1.0) & (np.abs(tz) <= max_d)
            if not np.any(in_stamp):
                continue

            # Bilinear sampling from RGBA stamp
            fx = su[in_stamp] * (sw - 1)
            fy = sv[in_stamp] * (sh - 1)
            x0i = np.floor(fx).astype(np.int32)
            y0i = np.floor(fy).astype(np.int32)
            x1i = np.minimum(x0i + 1, sw - 1)
            y1i = np.minimum(y0i + 1, sh - 1)
            dx = (fx - x0i)[:, None]
            dy = (fy - y0i)[:, None]

            c00 = stamp_arr[y0i, x0i]
            c10 = stamp_arr[y0i, x1i]
            c01 = stamp_arr[y1i, x0i]
            c11 = stamp_arr[y1i, x1i]
            rgba_f = (
                c00 * ((1.0 - dx) * (1.0 - dy))
                + c10 * (dx * (1.0 - dy))
                + c01 * ((1.0 - dx) * dy)
                + c11 * (dx * dy)
            )
            rgba_u8 = np.clip(np.round(rgba_f), 0, 255).astype(np.uint8)
            vis = rgba_u8[:, 3] > 2
            if not np.any(vis):
                continue

            ix = (np.floor(gx[inside][in_stamp][vis]).astype(np.int32)) % tex_w
            iy = (np.floor(gy[inside][in_stamp][vis]).astype(np.int32)) % tex_h
            samp = rgba_u8[vis]

            if track_diag:
                ax_vis = arc_x[in_stamp][vis]
                prev_lx = written_lx[tidx][iy, ix]
                already = ~np.isnan(prev_lx)
                if np.any(already):
                    # Two distant 3D spots writing the exact same texture pixel = mirrored/shared UV!
                    overlap_px_total += int(np.sum(np.abs(ax_vis[already] - prev_lx[already]) > max(0.8, w3 * 0.12)))
                new_px = ~already
                written_px_total += int(np.sum(new_px))
                written_lx[tidx][iy[new_px], ix[new_px]] = ax_vis[new_px]

            # Write where new sample alpha is higher (avoids double-darkening UV triangle borders)
            cur_a = buf[iy, ix, 3]
            better = samp[:, 3] >= cur_a
            if np.any(better):
                buf[iy[better], ix[better]] = samp[better]
                touched.add(tidx)

    if track_diag and diag_out is not None:
        max_span_px = 0
        for tidx in touched:
            ys_t, xs_t = np.where(out_bufs[tidx][:, :, 3] > 20)
            if len(xs_t) > 0:
                span = max(int(xs_t.max() - xs_t.min() + 1), int(ys_t.max() - ys_t.min() + 1))
                max_span_px = max(max_span_px, span)
        overlap_ratio = overlap_px_total / float(max(1, written_px_total))
        diag_out["uv_mirrored"] = bool(overlap_ratio > 0.12 and overlap_px_total >= 12)
        diag_out["uv_overlap_ratio"] = round(overlap_ratio, 3)
        diag_out["effective_px_span"] = int(max_span_px)
        diag_out["low_res_uv"] = bool(0 < max_span_px < 44)
        diag_out["curved_radius_x"] = round(rad_x, 2) if rad_x is not None else None
        diag_out["curved_radius_y"] = round(rad_y, 2) if rad_y is not None else None
        diag_out["smoothed_normal"] = hn.tolist()

    return {tidx: Image.fromarray(out_bufs[tidx], mode="RGBA") for tidx in touched}


def compute_smd_bind_bone_matrices(smd: SmdData) -> dict[int, np.ndarray]:
    """Compute world-space 3x4 bind-pose matrices for every bone in a reference SMD."""
    parents = {n.index: n.parent for n in smd.nodes}
    mats: dict[int, np.ndarray] = {}

    def _local_mat(bi: int) -> np.ndarray:
        pos_rot = smd.bind_pose.get(bi)
        if pos_rot is not None:
            px, py, pz = pos_rot[0][:3]
            rx, ry, rz = pos_rot[1][:3]
        else:
            px = py = pz = rx = ry = rz = 0.0
        cx, sx = math.cos(rx), math.sin(rx)
        cy, sy = math.cos(ry), math.sin(ry)
        cz, sz = math.cos(rz), math.sin(rz)
        m = np.zeros((3, 4), dtype=np.float64)
        m[0, 0] = cy * cz
        m[1, 0] = cy * sz
        m[2, 0] = -sy
        m[0, 1] = sx * sy * cz - cx * sz
        m[1, 1] = sx * sy * sz + cx * cz
        m[2, 1] = sx * cy
        m[0, 2] = cx * sy * cz + sx * sz
        m[1, 2] = cx * sy * sz - sx * cz
        m[2, 2] = cx * cy
        m[0, 3], m[1, 3], m[2, 3] = px, py, pz
        return m

    def _get(bi: int) -> np.ndarray:
        if bi in mats:
            return mats[bi]
        loc = _local_mat(bi)
        par = parents.get(bi, -1)
        if par >= 0 and par != bi and par in parents:
            pm = _get(par)
            out = np.zeros((3, 4), dtype=np.float64)
            out[:, :3] = pm[:, :3] @ loc[:, :3]
            out[:, 3] = pm[:, :3] @ loc[:, 3] + pm[:, 3]
            mats[bi] = out
        else:
            mats[bi] = loc
        return mats[bi]

    for n in smd.nodes:
        _get(n.index)
    return mats


def generate_3d_hd_sticker_tris(
    stamp_rgba: Image.Image,
    smd: SmdData,
    bone_idx: int,
    cur_bone_mat: np.ndarray,
    hit_pos: list[float] | np.ndarray,
    hit_norm: list[float] | np.ndarray,
    cam_right: list[float] | np.ndarray,
    cam_up: list[float] | np.ndarray,
    cam_eye: list[float] | np.ndarray | None,
    material_name: str,
    width_3d: float = 10.0,
    rotation_deg: float = 0.0,
    lift_units: float = 0.35,
    bmp_out_path: str | Path | None = None,
    masked: bool = True,
    surface_meshes: list[dict[str, Any]] | None = None,
) -> list[SmdTriangle]:
    """
    Create a razor-sharp surface-hugging HD 3D sticker (up to 4×2 curved patch = 16 tris) attached to
    `bone_idx` right at `hit_pos`, with its OWN dedicated 8-bit GoldSrc BMP texture (up to 256×256)
    so server ads/IPs/logos stay crystal-clear in CS 1.6 even on curved, mirrored, or low-res UVs!
    """
    hp = np.asarray(hit_pos, dtype=np.float64).reshape(3)
    hn = np.asarray(hit_norm, dtype=np.float64).reshape(3)
    hn /= max(1e-6, float(np.linalg.norm(hn)))
    if cam_eye is not None:
        vdir = np.asarray(cam_eye, dtype=np.float64).reshape(3) - hp
        if float(np.dot(hn, vdir)) < 0.0:
            hn = -hn

    cr = np.asarray(cam_right, dtype=np.float64).reshape(3)
    cu = np.asarray(cam_up, dtype=np.float64).reshape(3)
    u_axis = cu - float(np.dot(cu, hn)) * hn
    if float(np.linalg.norm(u_axis)) < 1e-4:
        u_axis = np.cross(hn, cr)
    u_axis /= max(1e-6, float(np.linalg.norm(u_axis)))
    r_axis = np.cross(u_axis, hn)
    r_axis /= max(1e-6, float(np.linalg.norm(r_axis)))
    if float(np.dot(r_axis, cr)) < 0.0:
        r_axis = -r_axis
        u_axis = np.cross(hn, r_axis)
        u_axis /= max(1e-6, float(np.linalg.norm(u_axis)))

    if abs(rotation_deg) > 1e-3:
        rad = math.radians(rotation_deg)
        ca, sa = math.cos(rad), math.sin(rad)
        r_axis, u_axis = r_axis * ca + u_axis * sa, -r_axis * sa + u_axis * ca

    # Save dedicated GoldSrc 8-bit indexed BMP (power-of-8 aligned, up to 256px wide for crystal readability)
    sw, sh = max(8, stamp_rgba.width), max(8, stamp_rgba.height)
    aspect = float(sh) / float(sw)
    bw = 256 if sw >= 160 else max(64, ((sw + 7) // 8) * 8)
    bh = max(32, min(256, int(round((bw * aspect) / 8.0)) * 8))
    if bmp_out_path is not None:
        resized = stamp_rgba.convert("RGBA").resize((bw, bh), Image.Resampling.LANCZOS)
        arr = np.asarray(resized, dtype=np.uint8)
        alpha_m = (arr[..., 3] < 110) if masked else None
        idx_b, pal_b, _ = quantize_to_goldsrc(arr[..., :3], masked=masked, alpha_mask=alpha_m, dither=False)
        pal_img = Image.frombytes("P", (bw, bh), idx_b)
        pal_img.putpalette(list(pal_b))
        pal_img.save(str(bmp_out_path), format="BMP")

    half_w = max(0.5, float(width_3d)) * 0.5
    half_h = half_w * (float(bh) / float(bw))

    # Build a 5x3 (8x2 = 16 tris) grid in current animated world space and snap each grid point onto the surface!
    nx_g, ny_g = 5, 3
    all_tris = None
    if surface_meshes:
        chunks = [pm["skinned_pos"].reshape(-1, 3, 3) for pm in surface_meshes if len(pm.get("skinned_pos", [])) >= 3]
        if chunks:
            t_cat = np.concatenate(chunks, axis=0).astype(np.float64)
            # Pre-filter triangles near decal patch for instant ray-snapping
            d_rel = t_cat - hp[None, None, :]
            rad_lim = math.hypot(half_w, half_h) + 4.5
            near = (np.abs(d_rel).max(axis=(1, 2)) <= rad_lim)
            if np.any(near):
                all_tris = t_cat[near]

    def _ray_snap(pt_plane: np.ndarray) -> np.ndarray:
        if all_tris is None or len(all_tris) == 0:
            return pt_plane + hn * float(lift_units)
        ray_o = pt_plane + hn * 4.0
        ray_d = -hn
        v0 = all_tris[:, 0]
        e1 = all_tris[:, 1] - v0
        e2 = all_tris[:, 2] - v0
        h_v = np.cross(ray_d[None, :], e2)
        a = np.einsum("ij,ij->i", e1, h_v)
        valid = np.abs(a) > 1e-6
        if not np.any(valid):
            return pt_plane + hn * float(lift_units)
        f = np.where(valid, 1.0 / np.where(valid, a, 1.0), 0.0)
        s = ray_o[None, :] - v0
        u = f * np.einsum("ij,ij->i", s, h_v)
        valid &= (u >= -0.02) & (u <= 1.02)
        if not np.any(valid):
            return pt_plane + hn * float(lift_units)
        q = np.cross(s, e1)
        v = f * np.einsum("ij,j->i", q, ray_d)
        valid &= (v >= -0.02) & ((u + v) <= 1.02)
        if not np.any(valid):
            return pt_plane + hn * float(lift_units)
        t = f * np.einsum("ij,ij->i", e2, q)
        valid &= (t >= 0.05) & (t <= 8.0)
        idxs = np.where(valid)[0]
        if len(idxs) == 0:
            return pt_plane + hn * float(lift_units)
        best_t = float(np.min(t[idxs]))  # outermost (closest to viewer!) surface hit
        return ray_o + ray_d * best_t + hn * float(lift_units)

    # Transform snapped grid vertices from current animated pose -> bone local -> SMD bind pose!
    bm_cur = np.asarray(cur_bone_mat, dtype=np.float64).reshape(3, 4)
    r_cur, t_cur = bm_cur[:, :3], bm_cur[:, 3]
    smd_mats = compute_smd_bind_bone_matrices(smd)
    safe_bi = bone_idx if bone_idx in smd_mats else (smd.nodes[0].index if smd.nodes else 0)
    bm_smd = smd_mats.get(safe_bi, np.hstack([np.eye(3), np.zeros((3, 1))]))
    r_smd, t_smd = bm_smd[:, :3], bm_smd[:, 3]

    n_w = r_smd @ (r_cur.T @ hn)
    n_w /= max(1e-6, float(np.linalg.norm(n_w)))
    nv = n_w.tolist()

    grid_verts: list[list[SmdVertex]] = []
    for iy in range(ny_g):
        vy = iy / float(ny_g - 1)  # 0=bottom .. 1=top (SMD UV v!)
        row: list[SmdVertex] = []
        for ix in range(nx_g):
            ux = ix / float(nx_g - 1)  # 0=left .. 1=right
            lx = (ux * 2.0 - 1.0) * half_w
            ly = (vy * 2.0 - 1.0) * half_h
            p_cur = _ray_snap(hp + r_axis * lx + u_axis * ly)
            p_smd = r_smd @ (r_cur.T @ (p_cur - t_cur)) + t_smd
            row.append(SmdVertex(safe_bi, p_smd.tolist(), nv, [ux, vy]))
        grid_verts.append(row)

    tris: list[SmdTriangle] = []
    for iy in range(ny_g - 1):
        for ix in range(nx_g - 1):
            v00 = grid_verts[iy][ix]
            v10 = grid_verts[iy][ix + 1]
            v11 = grid_verts[iy + 1][ix + 1]
            v01 = grid_verts[iy + 1][ix]
            tris.append(SmdTriangle(material_name, [v00, v10, v11]))
            tris.append(SmdTriangle(material_name, [v00, v11, v01]))
    return tris


# ---------------------------------------------------------------------------
# Section 9: Layered 3D Texture Paint Canvas
# ---------------------------------------------------------------------------

class TexturePaintCanvas:
    """Multi-layer RGBA texture painting studio per model texture with direct 3D stroke painting."""

    def __init__(self, tex: MdlTexture) -> None:
        self.tex_idx = tex.index
        self.width = tex.width
        self.height = tex.height
        self.masked = tex.is_masked
        self.original_rgba = tex.to_rgba_array().copy()
        self.layers: list[PaintLayerData] = [
            PaintLayerData(
                layer_id=uuid.uuid4().hex[:8],
                name="Слой 1 (Покраска)",
                tex_idx=tex.index,
                visible=True,
                opacity=1.0,
                blend_mode="normal",
                image_rgba=Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0)),
            )
        ]
        self.active_layer_idx: int = 0
        self.selection_mask: np.ndarray | None = None  # optional bool (H, W)
        self._last_pt: tuple[int, int] | None = None
        self.preview_overlay: Image.Image | None = None
        self.clone_src_px: tuple[int, int] | None = None
        self._clone_offset: tuple[int, int] | None = None
        self._clone_snapshot: np.ndarray | None = None

    def set_clone_source_uv(self, u: float, v: float) -> tuple[int, int]:
        """Set source point for Clone Stamp / Patch tool (Alt+Click on 3D model to erase foreign ads/logos)."""
        self.clone_src_px = self._uv_to_px(u, v)
        self._clone_offset = None
        return self.clone_src_px

    def set_preview_overlay(self, overlay_rgba: Image.Image | None) -> np.ndarray:
        """Set or clear a non-destructive live decal preview overlay (e.g. while dragging text/ad on 3D mesh)."""
        if overlay_rgba is not None and overlay_rgba.size != (self.width, self.height):
            overlay_rgba = overlay_rgba.resize((self.width, self.height), Image.Resampling.BILINEAR)
        self.preview_overlay = overlay_rgba
        return self.composite_rgba()

    def commit_preview_overlay(self, layer_name: str = "Надпись / Реклама", layer_id: str | None = None) -> PaintLayerData | None:
        """Promote the active non-destructive preview_overlay into a permanent editable paint layer."""
        if self.preview_overlay is None:
            return None
        lyr = self.add_layer(layer_name)
        if layer_id:
            lyr.layer_id = layer_id
        lyr.image_rgba = self.preview_overlay.copy()
        self.preview_overlay = None
        return lyr

    def remove_layer_by_id(self, layer_id: str) -> bool:
        """Delete a layer by its layer_id (used by the Placed Ads / Decals manager)."""
        for idx, lyr in enumerate(self.layers):
            if lyr.layer_id == layer_id:
                if len(self.layers) > 1:
                    self.layers.pop(idx)
                    self.active_layer_idx = min(self.active_layer_idx, len(self.layers) - 1)
                else:
                    lyr.image_rgba = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
                    lyr.layer_id = uuid.uuid4().hex[:8]
                return True
        return False

    def active_layer(self) -> PaintLayerData:
        if not self.layers:
            self.add_layer("Слой 1")
        self.active_layer_idx = min(max(0, self.active_layer_idx), len(self.layers) - 1)
        return self.layers[self.active_layer_idx]

    def add_layer(self, name: str = "Новый слой") -> PaintLayerData:
        lyr = PaintLayerData(
            layer_id=uuid.uuid4().hex[:8],
            name=name,
            tex_idx=self.tex_idx,
            visible=True,
            opacity=1.0,
            blend_mode="normal",
            image_rgba=Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0)),
        )
        self.layers.append(lyr)
        self.active_layer_idx = len(self.layers) - 1
        return lyr

    def remove_active_layer(self) -> None:
        if len(self.layers) > 1:
            self.layers.pop(self.active_layer_idx)
            self.active_layer_idx = max(0, self.active_layer_idx - 1)
        else:
            self.layers[0].image_rgba = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))

    def restore_original(self) -> None:
        self.preview_overlay = None
        for lyr in self.layers:
            lyr.image_rgba = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))

    def _uv_to_px(self, u: float, v: float) -> tuple[int, int]:
        uu = u % 1.0
        vv = v % 1.0
        px = int(round(uu * (self.width - 1)))
        py = int(round(vv * (self.height - 1)))
        return max(0, min(self.width - 1, px)), max(0, min(self.height - 1, py))

    def _draw_dab(
        self,
        arr: np.ndarray,
        cx: int,
        cy: int,
        radius: int,
        rgba_col: tuple[int, int, int, int],
        hardness: float,
        tool: str,
    ) -> None:
        r = max(1, int(radius))
        x0, x1 = max(0, cx - r), min(self.width, cx + r + 1)
        y0, y1 = max(0, cy - r), min(self.height, cy + r + 1)
        if x0 >= x1 or y0 >= y1:
            return
        yy, xx = np.mgrid[y0:y1, x0:x1]
        dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / float(r)
        inside = dist <= 1.0
        if self.selection_mask is not None:
            inside &= self.selection_mask[y0:y1, x0:x1]
        if not np.any(inside):
            return

        h_clamped = max(0.05, min(0.99, hardness))
        falloff = np.where(dist <= h_clamped, 1.0, np.clip((1.0 - dist) / (1.0 - h_clamped), 0.0, 1.0))
        falloff = np.where(inside, falloff, 0.0).astype(np.float32)

        patch = arr[y0:y1, x0:x1].astype(np.float32)
        if tool == "eraser":
            patch[..., 3] *= (1.0 - falloff * (rgba_col[3] / 255.0))
            arr[y0:y1, x0:x1] = np.clip(patch, 0, 255).astype(np.uint8)
        elif tool == "restore":
            # Paint transparent alpha onto layer so original base texture shines back through
            patch[..., 3] *= (1.0 - falloff)
            arr[y0:y1, x0:x1] = np.clip(patch, 0, 255).astype(np.uint8)
        elif tool == "clone":
            src_img = self._clone_snapshot if self._clone_snapshot is not None else self.composite_rgba()
            dx, dy = self._clone_offset if self._clone_offset is not None else (0, 0)
            sx = np.clip(xx + dx, 0, self.width - 1)
            sy = np.clip(yy + dy, 0, self.height - 1)
            sampled = src_img[sy, sx].astype(np.float32)
            sa = (rgba_col[3] / 255.0) * falloff
            da = patch[..., 3] / 255.0
            out_a = sa + da * (1.0 - sa)
            safe_oa = np.where(out_a > 1e-5, out_a, 1.0)
            out_rgb = (sampled[..., :3] * sa[..., None] + patch[..., :3] * (da * (1.0 - sa))[..., None]) / safe_oa[..., None]
            arr[y0:y1, x0:x1, :3] = np.clip(out_rgb, 0, 255).astype(np.uint8)
            arr[y0:y1, x0:x1, 3] = np.clip(out_a * 255.0, 0, 255).astype(np.uint8)
        elif tool == "blur":
            comp = self.composite_rgba()
            sub = Image.fromarray(comp[y0:y1, x0:x1], mode="RGBA").filter(ImageFilter.GaussianBlur(radius=max(1.0, r * 0.25)))
            sub_arr = np.array(sub, dtype=np.float32)
            a = falloff[..., None] * (rgba_col[3] / 255.0)
            out_rgb = patch[..., :3] * (1.0 - a) + sub_arr[..., :3] * a
            out_a = np.maximum(patch[..., 3], falloff * rgba_col[3])
            arr[y0:y1, x0:x1, :3] = np.clip(out_rgb, 0, 255).astype(np.uint8)
            arr[y0:y1, x0:x1, 3] = np.clip(out_a, 0, 255).astype(np.uint8)
        else:
            # Normal alpha-over brush stroke
            sa = (rgba_col[3] / 255.0) * falloff
            da = patch[..., 3] / 255.0
            out_a = sa + da * (1.0 - sa)
            safe_oa = np.where(out_a > 1e-5, out_a, 1.0)
            col = np.array(rgba_col[:3], dtype=np.float32)
            out_rgb = (col[None, None, :] * sa[..., None] + patch[..., :3] * (da * (1.0 - sa))[..., None]) / safe_oa[..., None]
            arr[y0:y1, x0:x1, :3] = np.clip(out_rgb, 0, 255).astype(np.uint8)
            arr[y0:y1, x0:x1, 3] = np.clip(out_a * 255.0, 0, 255).astype(np.uint8)

    def paint_at_uv(
        self,
        u: float,
        v: float,
        tool: str = "brush",
        color_rgba: tuple[int, int, int, int] = (220, 35, 35, 230),
        radius: int = 10,
        hardness: float = 0.65,
        symmetry_x: bool = False,
        is_new_stroke: bool = True,
    ) -> np.ndarray:
        lyr = self.active_layer()
        if lyr.image_rgba is None:
            lyr.image_rgba = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        px, py = self._uv_to_px(u, v)

        if tool == "fill":
            # Flood fill on active layer
            arr = np.array(lyr.image_rgba, dtype=np.uint8)
            if self.selection_mask is not None:
                arr[self.selection_mask] = color_rgba
            else:
                arr[:, :] = color_rgba
            lyr.image_rgba = Image.fromarray(arr, mode="RGBA")
            return self.composite_rgba()

        if tool == "gradient":
            arr = np.zeros((self.height, self.width, 4), dtype=np.uint8)
            t = np.linspace(0.0, 1.0, self.height, dtype=np.float32)[:, None]
            arr[..., 0] = color_rgba[0]
            arr[..., 1] = color_rgba[1]
            arr[..., 2] = color_rgba[2]
            arr[..., 3] = np.clip((1.0 - t) * color_rgba[3], 0, 255).astype(np.uint8)
            lyr.image_rgba = Image.fromarray(arr, mode="RGBA")
            return self.composite_rgba()

        arr = np.array(lyr.image_rgba, dtype=np.uint8)
        if tool == "clone" and is_new_stroke:
            self._clone_snapshot = self.composite_rgba()
            if self.clone_src_px is not None:
                self._clone_offset = (self.clone_src_px[0] - px, self.clone_src_px[1] - py)
            else:
                # Default smart neighbor offset (shift by +2*radius horizontally) if user hasn't Alt-clicked yet
                shift = min(max(8, radius * 2), max(8, self.width // 6))
                sx_def = px - shift if px + shift >= self.width else px + shift
                self._clone_offset = (sx_def - px, 0)
        pts = [(px, py)]
        if not is_new_stroke and self._last_pt is not None:
            lx, ly = self._last_pt
            dist = math.hypot(px - lx, py - ly)
            if 1.0 < dist < min(self.width, self.height) * 0.45:
                steps = max(1, int(dist / max(1.0, radius * 0.35)))
                pts = [(int(round(lx + (px - lx) * k / steps)), int(round(ly + (py - ly) * k / steps))) for k in range(1, steps + 1)]
        self._last_pt = (px, py)

        for cx, cy in pts:
            self._draw_dab(arr, cx, cy, radius, color_rgba, hardness, tool)
            if symmetry_x:
                self._draw_dab(arr, self.width - 1 - cx, cy, radius, color_rgba, hardness, tool)

        lyr.image_rgba = Image.fromarray(arr, mode="RGBA")
        return self.composite_rgba()

    def pick_color_at_uv(self, u: float, v: float) -> tuple[int, int, int]:
        comp = self.composite_rgba()
        px, py = self._uv_to_px(u, v)
        return (int(comp[py, px, 0]), int(comp[py, px, 1]), int(comp[py, px, 2]))

    def stamp_image_at_uv(self, stamp: Image.Image, u: float, v: float, layer_name: str = "Надпись / Логотип") -> np.ndarray:
        """Bake a text or logo RGBA stamp cleanly into a dedicated editable layer centered at UV (u, v)."""
        lyr = self.add_layer(layer_name)
        base = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        px, py = self._uv_to_px(u, v)
        x0 = px - stamp.width // 2
        y0 = py - stamp.height // 2
        base.paste(stamp, (x0, y0), stamp)
        lyr.image_rgba = base
        return self.composite_rgba()

    def apply_layer_adjustments(self, sat: float = 1.0, bright: float = 1.0, contrast: float = 1.0) -> np.ndarray:
        """Apply Hue/Sat/Brightness/Contrast onto a new adjustment snapshot layer."""
        comp_img = Image.fromarray(self.composite_rgba(), mode="RGBA")
        rgb = comp_img.convert("RGB")
        if abs(sat - 1.0) > 0.01:
            rgb = ImageEnhance.Color(rgb).enhance(sat)
        if abs(bright - 1.0) > 0.01:
            rgb = ImageEnhance.Brightness(rgb).enhance(bright)
        if abs(contrast - 1.0) > 0.01:
            rgb = ImageEnhance.Contrast(rgb).enhance(contrast)
        rgba = rgb.convert("RGBA")
        rgba.putalpha(comp_img.getchannel("A"))
        lyr = self.add_layer("Коррекция цвета")
        lyr.image_rgba = rgba
        return self.composite_rgba()

    def composite_rgba(self) -> np.ndarray:
        """Flatten base texture + all visible layers respecting opacity, blend modes, and '{' mask transparency."""
        out = self.original_rgba.astype(np.float32) / 255.0
        for lyr in self.layers:
            if not lyr.visible or lyr.image_rgba is None or lyr.opacity <= 0.0:
                continue
            la = np.array(lyr.image_rgba.resize((self.width, self.height)), dtype=np.float32) / 255.0
            a = la[..., 3:4] * float(np.clip(lyr.opacity, 0.0, 1.0))
            src = la[..., :3]
            dst = out[..., :3]
            if lyr.blend_mode == "multiply":
                blended = dst * src
            elif lyr.blend_mode == "screen":
                blended = 1.0 - (1.0 - dst) * (1.0 - src)
            elif lyr.blend_mode == "overlay":
                blended = np.where(dst < 0.5, 2.0 * dst * src, 1.0 - 2.0 * (1.0 - dst) * (1.0 - src))
            else:
                blended = src
            out[..., :3] = dst * (1.0 - a) + blended * a
        if self.preview_overlay is not None:
            pa = np.array(
                self.preview_overlay if self.preview_overlay.size == (self.width, self.height)
                else self.preview_overlay.resize((self.width, self.height)),
                dtype=np.float32,
            ) / 255.0
            a = pa[..., 3:4]
            out[..., :3] = out[..., :3] * (1.0 - a) + pa[..., :3] * a
        res = np.clip(np.round(out * 255.0), 0, 255).astype(np.uint8)
        if self.masked:
            res[..., 3] = self.original_rgba[..., 3]
        return res

    def export_goldsrc_indexed(self, dither: bool = False) -> tuple[bytes, bytes, Image.Image]:
        comp = self.composite_rgba()
        alpha_m = (comp[..., 3] < 128) if self.masked else None
        return quantize_to_goldsrc(comp[..., :3], masked=self.masked, alpha_mask=alpha_m, dither=dither)
