"""v3.1.0 Core Engine: Multi-Layer Overlay Meshes (Грим, Свечение, Плазма, Неон, Внешние 3D-меши)
Directly on Existing GoldSrc CS 1.6 .mdl Models — Without Touching Original Textures!

Key GoldSrc engineering principles:
  1. Original base meshes & textures stay 100% untouched (honest map shading & shadows).
  2. Each overlay layer generates a lean bone-skinned mstudiomesh_t pushed slightly outward
     along smooth welded bone-local vertex normals (+0.06..0.50 units, zero cracks, zero Z-fighting)
     using ONLY triangles that actually carry painted/masked pixels (typically 30..250 verts!).
  3. Each overlay mesh gets its OWN dedicated 256-color GoldSrc texture with independent flags:
       - Fullbright + {masked}   (STUDIO_NF_FULLBRIGHT | STUDIO_NF_MASKED) — glowing plasma liquid, eyes, warpaint!
       - Additive + Fullbright   (STUDIO_NF_ADDITIVE | STUDIO_NF_FULLBRIGHT) — soft neon/energy aura (black=transparent)!
       - Normal {masked}         (STUDIO_NF_MASKED) — face makeup, scars, blood, dirt with honest map shadows!
       - Chrome + {masked}       (STUDIO_NF_CHROME | STUDIO_NF_MASKED) — metallic inlays / gold trim!
       - Fullbright solid        (STUDIO_NF_FULLBRIGHT) — solid glowing external 3D attachment/part!
  4. Multi-layer stacking: stack unlimited layers (e.g. makeup + plasma liquid + plasma aura)
     with automatic progressive surface offset (+0.08 per layer) & automatic 2048-vert overflow bodypart safety.
  5. Pure-Python binary StudioMDL v10 writer (<0.3s, ZERO studiomdl.exe, 100% animations/hitboxes/events intact!).
"""

from __future__ import annotations

import hashlib
import math
import struct
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from sparta_studio.app_info import (
    STUDIO_NF_ADDITIVE,
    STUDIO_NF_CHROME,
    STUDIO_NF_FULLBRIGHT,
    STUDIO_NF_MASKED,
    atomic_write_bytes,
)
from sparta_studio.core.mdl_v10 import MdlModel, MdlSubmodel, decode_texture_flags, parse_mdl
from sparta_studio.core.smd_qc import _compact_base_tail_for_transplant
from sparta_studio.core.v16_tools import clean_masked_png_to_goldsrc
from sparta_studio.core.v17_pack_editor import (
    GOLDSRC_MAX_VERTS_PER_SUBMODEL,
    _align4,
    _extract_raw_submodel_from_mdl,
    _safe_cstr64,
)
from sparta_studio.core.v19_sprite_studio import remove_sprite_background
from sparta_studio.core.v30_skin_kitbash import resolve_player_bone_index
from sparta_studio.core.validator import validate_mdl


# ---------------------------------------------------------------------------
# Material Presets & Beginner Brush Swatches
# ---------------------------------------------------------------------------

OVERLAY_MATERIAL_PRESETS: dict[str, dict[str, Any]] = {
    "fullbright_masked": {
        "name_ru": "🔥 Свечение в темноте (Fullbright + Прозр.)",
        "short_ru": "🔥 Fullbright",
        "flags": STUDIO_NF_FULLBRIGHT | STUDIO_NF_MASKED,
        "mode": "masked",
        "prefix": "{",
        "default_offset": 0.10,
        "hint_ru": "Плазменная жидкость в обойме, светящиеся глаза, руны и неон-грим: ярко горит в темноте, остальная модель в тени!",
    },
    "additive_glow": {
        "name_ru": "✨ Неон / Энергия / Аура (Additive)",
        "short_ru": "✨ Additive",
        "flags": STUDIO_NF_ADDITIVE | STUDIO_NF_FULLBRIGHT,
        "mode": "additive",
        "prefix": "",
        "default_offset": 0.16,
        "hint_ru": "Мягкое полупрозрачное свечение, плазма, дымка и энерго-ореол (чёрный цвет 100% невидим в CS 1.6).",
    },
    "normal_masked": {
        "name_ru": "🎭 Обычный грим / Кровь / Шрамы (Masked)",
        "short_ru": "🎭 Грим",
        "flags": STUDIO_NF_MASKED,
        "mode": "masked",
        "prefix": "{",
        "default_offset": 0.08,
        "hint_ru": "Грим на лицо, боевая раскраска, шрамы, грязь, кровь или наклейка поверх скина — реагирует на тени карты!",
    },
    "chrome_masked": {
        "name_ru": "🪩 Хром / Металл-вставка (Chrome + Прозр.)",
        "short_ru": "🪩 Хром",
        "flags": STUDIO_NF_CHROME | STUDIO_NF_MASKED,
        "mode": "masked",
        "prefix": "{",
        "default_offset": 0.10,
        "hint_ru": "Блестящий металлический хром / золотые узоры / отражающий визор поверх обычной текстуры.",
    },
    "fullbright_solid": {
        "name_ru": "💡 Сплошное свечение (Fullbright)",
        "short_ru": "💡 Solid Glow",
        "flags": STUDIO_NF_FULLBRIGHT,
        "mode": "solid",
        "prefix": "",
        "default_offset": 0.10,
        "hint_ru": "Сплошной светящийся материал без прозрачности (удобно для внешней 3D-детали, колбы или прицела).",
    },
}

OVERLAY_BRUSH_SWATCHES: list[tuple[str, str]] = [
    ("💧 Плазма", "#00F0FF"),
    ("☢ Токсик", "#39FF14"),
    ("🔥 Лава", "#FF4D00"),
    ("⚡ Неон", "#D938FF"),
    ("👑 Золото", "#FFD43B"),
    ("🩸 Кровь", "#C8141A"),
    ("🎭 Белый", "#F5F7FA"),
    ("🖤 Тёмный", "#181C24"),
]


@dataclass
class OverlayLayerSpec:
    """In-memory multi-layer overlay definition (painted, color-isolated, PNG mask, or external 3D mesh)."""

    layer_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    name: str = "Слой свечения 1"
    material_key: str = "fullbright_masked"
    offset_units: float = 0.10
    visible: bool = True
    glow_halo_px: int = 0
    opacity: float = 1.0
    # Maps base_tex_idx -> (H, W, 4) uint8 RGBA transparent overlay canvas
    canvases: dict[int, np.ndarray] = field(default_factory=dict)
    undo_snaps: list[dict[int, np.ndarray]] = field(default_factory=list)
    _last_uv: dict[int, tuple[float, float]] = field(default_factory=dict)
    # Optional external 3D mesh attachment (.mdl / .obj / .glb / .stl / .dae / .ply)
    external_mesh_path: str | None = None
    external_tex_path: str | None = None
    external_bone_name: str = ""
    external_transform: tuple[float, float, float, float, float, float, float] = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)

    @property
    def is_external(self) -> bool:
        return bool(self.external_mesh_path)

    def has_paint(self) -> bool:
        if self.is_external:
            return True
        for arr in self.canvases.values():
            if arr is not None and int(np.max(arr[..., 3])) >= 16:
                return True
        return False

    def painted_tex_count(self) -> int:
        return sum(1 for arr in self.canvases.values() if arr is not None and int(np.max(arr[..., 3])) >= 16)

    def push_undo(self) -> None:
        snap = {k: v.copy() for k, v in self.canvases.items()}
        self.undo_snaps.append(snap)
        if len(self.undo_snaps) > 15:
            self.undo_snaps.pop(0)

    def pop_undo(self) -> bool:
        if not self.undo_snaps:
            return False
        self.canvases = self.undo_snaps.pop()
        self._last_uv.clear()
        return True


# ---------------------------------------------------------------------------
# 1. Painting, Halo Glow & 1-Click Color Isolation Helpers
# ---------------------------------------------------------------------------

def _hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    s = hex_str.strip().lstrip("#")
    if len(s) == 6:
        try:
            return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
        except ValueError:
            pass
    return (0, 240, 255)


def apply_overlay_halo_rgba(
    rgba: np.ndarray,
    halo_px: int = 0,
    opacity: float = 1.0,
    additive_mode: bool = False,
) -> np.ndarray:
    """Apply optional luminous Gaussian glow halo and layer opacity without polluting alpha/blue key."""
    arr = np.asarray(rgba, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] != 4:
        return arr
    out = arr.astype(np.float32)

    if halo_px > 0 and int(np.max(arr[..., 3])) > 0:
        im = Image.fromarray(arr, mode="RGBA")
        # Premultiply before blur so glow inherits exact stroke color, not black fringes!
        rgb_pm = (out[..., :3] * (out[..., 3:4] / 255.0)).clip(0, 255).astype(np.uint8)
        glow_rgb_im = Image.fromarray(rgb_pm, mode="RGB").filter(ImageFilter.GaussianBlur(radius=float(halo_px)))
        glow_a_im = im.split()[3].filter(ImageFilter.GaussianBlur(radius=float(halo_px)))
        g_rgb = np.asarray(glow_rgb_im, dtype=np.float32)
        g_a = np.asarray(glow_a_im, dtype=np.float32)[..., None]

        # Boost soft glow intensity nicely
        boost = 1.65 if additive_mode else 1.25
        g_a_b = np.clip(g_a * boost, 0.0, 255.0)
        # Un-premultiply glow color gently where g_a > 1
        safe_ga = np.maximum(g_a / 255.0, 1e-4)
        g_col = np.clip(g_rgb / safe_ga, 0.0, 255.0)
        # Composite sharp core OVER luminous halo
        src_a = out[..., 3:4] / 255.0
        dst_a = g_a_b / 255.0
        comp_a = src_a + dst_a * (1.0 - src_a)
        safe_ca = np.maximum(comp_a, 1e-5)
        comp_rgb = (out[..., :3] * src_a + g_col * dst_a * (1.0 - src_a)) / safe_ca
        out = np.concatenate([np.clip(comp_rgb, 0.0, 255.0), np.clip(comp_a * 255.0, 0.0, 255.0)], axis=2)

    op = max(0.05, min(1.0, float(opacity)))
    if op < 0.999:
        out[..., 3] = np.clip(out[..., 3] * op, 0.0, 255.0)

    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def paint_overlay_stroke(
    layer: OverlayLayerSpec,
    base_tex_idx: int,
    tex_w: int,
    tex_h: int,
    u: float,
    v: float,
    color_rgba: tuple[int, int, int, int] = (0, 240, 255, 255),
    radius: int = 8,
    hardness: float = 0.72,
    tool: str = "brush",  # "brush" | "eraser"
    symmetry_x: bool = False,
    is_new_stroke: bool = False,
) -> np.ndarray:
    """Paint a smooth continuous brush/eraser dab directly onto `layer.canvases[base_tex_idx]`."""
    w = max(8, int(tex_w))
    h = max(8, int(tex_h))
    if base_tex_idx not in layer.canvases or layer.canvases[base_tex_idx].shape[:2] != (h, w):
        layer.canvases[base_tex_idx] = np.zeros((h, w, 4), dtype=np.uint8)

    if is_new_stroke:
        layer.push_undo()
        layer._last_uv.pop(base_tex_idx, None)

    canvas = layer.canvases[base_tex_idx]
    uu = float(u) % 1.0
    vv = float(v) % 1.0
    cx = uu * (w - 1)
    cy = vv * (h - 1)

    pts: list[tuple[float, float]] = [(cx, cy)]
    prev = layer._last_uv.get(base_tex_idx)
    if prev is not None and not is_new_stroke:
        px, py = prev[0] * (w - 1), prev[1] * (h - 1)
        dist = math.hypot(cx - px, cy - py)
        # Only interpolate across short continuous drags (skip UV island wrap jumps!)
        if 1.0 < dist < max(w, h) * 0.25:
            steps = max(2, int(dist / max(1.0, radius * 0.35)))
            pts = [
                (px + (cx - px) * (k / steps), py + (cy - py) * (k / steps))
                for k in range(1, steps + 1)
            ]
    layer._last_uv[base_tex_idx] = (uu, vv)

    r = max(1, int(radius))
    hard = max(0.05, min(1.0, float(hardness)))
    col = np.array(color_rgba[:3], dtype=np.float32)
    alpha_max = float(color_rgba[3]) / 255.0

    def _stamp(sx: float, sy: float) -> None:
        x0 = max(0, int(math.floor(sx - r - 1)))
        x1 = min(w, int(math.ceil(sx + r + 2)))
        y0 = max(0, int(math.floor(sy - r - 1)))
        y1 = min(h, int(math.ceil(sy + r + 2)))
        if x1 <= x0 or y1 <= y0:
            return
        yy, xx = np.mgrid[y0:y1, x0:x1]
        d = np.sqrt((xx.astype(np.float32) - sx) ** 2 + (yy.astype(np.float32) - sy) ** 2) / float(r)
        mask = np.clip(1.0 - np.maximum(0.0, (d - hard) / max(1e-4, 1.0 - hard)), 0.0, 1.0)
        mask[d > 1.0] = 0.0
        if not np.any(mask > 0.005):
            return

        patch = canvas[y0:y1, x0:x1].astype(np.float32)
        if tool == "eraser":
            patch[..., 3] = patch[..., 3] * (1.0 - mask * alpha_max)
            patch[patch[..., 3] < 2.0, :] = 0.0
        else:
            sa = (mask * alpha_max)[..., None]
            da = patch[..., 3:4] / 255.0
            oa = sa + da * (1.0 - sa)
            safe_oa = np.maximum(oa, 1e-5)
            patch[..., :3] = (col[None, None, :] * sa + patch[..., :3] * da * (1.0 - sa)) / safe_oa
            patch[..., 3:4] = oa * 255.0
        canvas[y0:y1, x0:x1] = np.clip(np.round(patch), 0, 255).astype(np.uint8)

    for px_i, py_i in pts:
        _stamp(px_i, py_i)
        if symmetry_x:
            _stamp((w - 1) - px_i, py_i)

    return canvas


def isolate_color_to_overlay_rgba(
    base_rgba: np.ndarray,
    seed_u: float,
    seed_v: float,
    tolerance: int = 38,
    connected_only: bool = True,
    recolor_hex: str | None = None,
    boost_brightness: float = 1.28,
    dilate_px: int = 1,
) -> dict[str, Any]:
    """
    1-Click Magic Isolation: click on plasma liquid in a magazine (or glowing eyes / runes on a skin)
    and automatically isolate ONLY that region/color onto a crisp transparent overlay layer!
    """
    src = np.asarray(base_rgba, dtype=np.uint8)
    h, w = src.shape[:2]
    sx = int(round((float(seed_u) % 1.0) * (w - 1)))
    sy = int(round((float(seed_v) % 1.0) * (h - 1)))
    sx = max(0, min(w - 1, sx))
    sy = max(0, min(h - 1, sy))

    seed_rgb = src[sy, sx, :3].astype(np.int32)
    rgb = src[..., :3].astype(np.int32)
    dist = np.sqrt(np.sum((rgb - seed_rgb[None, None, :]) ** 2, axis=2))
    tol = max(4.0, float(tolerance) * 1.75)
    match = (dist <= tol) & (src[..., 3] >= 64)

    if connected_only:
        from collections import deque

        visited = np.zeros((h, w), dtype=bool)
        if match[sy, sx]:
            q = deque([(sy, sx)])
            visited[sy, sx] = True
            while q:
                cy, cx = q.popleft()
                for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                    if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and match[ny, nx]:
                        visited[ny, nx] = True
                        q.append((ny, nx))
        mask = visited
    else:
        mask = match

    if dilate_px > 0 and np.any(mask):
        m_im = Image.fromarray((mask.astype(np.uint8) * 255), mode="L")
        for _ in range(min(3, int(dilate_px))):
            m_im = m_im.filter(ImageFilter.MaxFilter(3))
        mask = np.asarray(m_im, dtype=np.uint8) >= 128

    out = np.zeros((h, w, 4), dtype=np.uint8)
    if np.any(mask):
        if recolor_hex:
            tr, tg, tb = _hex_to_rgb(recolor_hex)
            lum = (
                0.299 * src[..., 0].astype(np.float32)
                + 0.587 * src[..., 1].astype(np.float32)
                + 0.114 * src[..., 2].astype(np.float32)
            ) / 255.0
            # Keep glowing intensity rich so plasma looks alive!
            shade = np.clip(0.42 + lum * 0.85 * float(boost_brightness), 0.25, 1.35)
            out[mask, 0] = np.clip(tr * shade[mask], 0, 255).astype(np.uint8)
            out[mask, 1] = np.clip(tg * shade[mask], 0, 255).astype(np.uint8)
            out[mask, 2] = np.clip(tb * shade[mask], 0, 255).astype(np.uint8)
        else:
            boosted = np.clip(src[..., :3].astype(np.float32) * float(boost_brightness), 0, 255).astype(np.uint8)
            out[mask, :3] = boosted[mask]
        out[mask, 3] = 255

    return {
        "rgba": out,
        "seed_rgb": tuple(int(c) for c in seed_rgb),
        "pixel_count": int(np.sum(mask)),
        "coverage_pct": round(100.0 * float(np.sum(mask)) / max(1, w * h), 2),
    }


def load_png_into_overlay_rgba(
    img_path: str | Path,
    target_w: int,
    target_h: int,
    auto_remove_bg: bool = False,
    bg_tolerance: int = 36,
) -> np.ndarray:
    """Load any PNG/TGA/BMP/JPG mask into an exact `(target_h, target_w, 4)` uint8 RGBA overlay canvas."""
    im = Image.open(img_path).convert("RGBA")
    if auto_remove_bg:
        im = remove_sprite_background(im, mode="auto_corner", tolerance=bg_tolerance)
    if im.size != (int(target_w), int(target_h)):
        im = im.resize((int(target_w), int(target_h)), Image.Resampling.LANCZOS)
    return np.ascontiguousarray(np.asarray(im, dtype=np.uint8))


def prepare_overlay_stamp_image(
    img_or_path: str | Path | Image.Image,
    bg_mode: str = "none",  # "none" | "auto_corner" | "black" | "white"
    bg_tolerance: int = 36,
    feather_px: int = 0,
    flip_h: bool = False,
    flip_v: bool = False,
    hue_shift_deg: float = 0.0,
    saturation: float = 1.0,
    brightness: float = 1.0,
    tint_hex: str | None = None,
) -> Image.Image:
    """
    Prepare any user image (PNG/JPG/WEBP/TGA/BMP) as a clean RGBA overlay stamp:
      - Background cutout modes: keep alpha, auto-corner flood-fill, black-to-alpha (neon/plasma/fire),
        or white-to-alpha (tattoos/skulls/makeup on white paper).
      - Optional edge feathering, H/V flips, brightness/saturation/hue tuning, and 1-click glow tinting.
    """
    if isinstance(img_or_path, Image.Image):
        im = img_or_path.convert("RGBA").copy()
    else:
        im = Image.open(img_or_path).convert("RGBA")

    tol = max(4, min(140, int(bg_tolerance)))
    mode = str(bg_mode or "none").lower()

    if mode == "auto_corner":
        im = remove_sprite_background(im, mode="auto_corner", tolerance=tol)
    elif mode == "black":
        # Ideal for glowing neon / plasma / fire / lightning images on black background
        arr = np.asarray(im, dtype=np.float32)
        peak = np.max(arr[..., :3], axis=2)
        lo = max(2.0, float(tol) * 0.65)
        hi = min(255.0, lo + max(28.0, float(tol) * 1.45))
        luma_a = np.clip((peak - lo) / max(1.0, hi - lo), 0.0, 1.0)
        new_a = (arr[..., 3] / 255.0) * luma_a
        # Boost dark semi-transparent RGB slightly so neon stays vibrant instead of muddy
        boost = np.where(luma_a > 0.02, np.minimum(1.8, 1.0 / np.maximum(luma_a, 0.35)), 0.0)
        arr[..., :3] = np.clip(arr[..., :3] * boost[..., None], 0.0, 255.0)
        arr[..., 3] = np.clip(new_a * 255.0, 0.0, 255.0)
        im = Image.fromarray(arr.astype(np.uint8), mode="RGBA")
    elif mode == "white":
        # Ideal for makeup / scars / tribal / skull graphics on white background
        arr = np.asarray(im, dtype=np.float32)
        darkness = 255.0 - np.min(arr[..., :3], axis=2)
        lo = max(2.0, float(tol) * 0.65)
        hi = min(255.0, lo + max(28.0, float(tol) * 1.45))
        inv_a = np.clip((darkness - lo) / max(1.0, hi - lo), 0.0, 1.0)
        arr[..., 3] = np.clip((arr[..., 3] / 255.0) * inv_a * 255.0, 0.0, 255.0)
        im = Image.fromarray(arr.astype(np.uint8), mode="RGBA")

    if flip_h:
        im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if flip_v:
        im = im.transpose(Image.Transpose.FLIP_TOP_BOTTOM)

    arr = np.asarray(im, dtype=np.float32)
    alpha = arr[..., 3]

    if tint_hex:
        tr, tg, tb = _hex_to_rgb(tint_hex)
        lum = (0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]) / 255.0
        # Preserve light/dark nuance while strongly tinting into chosen plasma/makeup color
        shade = np.clip(0.32 + lum * 0.92, 0.15, 1.35)
        arr[..., 0] = np.clip(tr * shade, 0.0, 255.0)
        arr[..., 1] = np.clip(tg * shade, 0.0, 255.0)
        arr[..., 2] = np.clip(tb * shade, 0.0, 255.0)
    else:
        # Optional HSV hue shift / saturation / brightness adjustments
        need_hsv = abs(float(hue_shift_deg)) > 0.5 or abs(float(saturation) - 1.0) > 0.01
        if need_hsv:
            rgb_im = Image.fromarray(np.clip(arr[..., :3], 0, 255).astype(np.uint8), mode="RGB").convert("HSV")
            hsv = np.asarray(rgb_im, dtype=np.float32)
            if abs(float(hue_shift_deg)) > 0.5:
                hsv[..., 0] = (hsv[..., 0] + (float(hue_shift_deg) / 360.0) * 255.0) % 255.0
            if abs(float(saturation) - 1.0) > 0.01:
                hsv[..., 1] = np.clip(hsv[..., 1] * float(saturation), 0.0, 255.0)
            rgb_out = Image.fromarray(hsv.astype(np.uint8), mode="HSV").convert("RGB")
            arr[..., :3] = np.asarray(rgb_out, dtype=np.float32)

    br = max(0.2, min(2.5, float(brightness)))
    if abs(br - 1.0) > 0.01:
        arr[..., :3] = np.clip(arr[..., :3] * br, 0.0, 255.0)

    if int(feather_px) > 0 and int(np.max(alpha)) > 0:
        rad = min(6, max(1, int(feather_px)))
        a_im = Image.fromarray(np.clip(alpha, 0, 255).astype(np.uint8), mode="L")
        # Gently erode then blur alpha edges so harsh fringes vanish cleanly
        a_er = a_im.filter(ImageFilter.MinFilter(3))
        a_bl = a_er.filter(ImageFilter.GaussianBlur(radius=float(rad) * 0.65))
        # Preserve opaque core interior while softening only the perimeter
        arr[..., 3] = np.minimum(alpha, np.asarray(a_bl, dtype=np.float32))

    return Image.fromarray(np.clip(np.round(arr), 0, 255).astype(np.uint8), mode="RGBA")


def compose_stamp_onto_overlay_rgba(
    stamp_im: Image.Image,
    target_w: int,
    target_h: int,
    center_x: float = 0.5,
    center_y: float = 0.5,
    scale_x: float = 0.45,
    scale_y: float = 0.45,
    rotation_deg: float = 0.0,
    opacity: float = 1.0,
    mirror_x: bool = False,
    keep_aspect: bool = True,
    existing_rgba: np.ndarray | None = None,
) -> np.ndarray:
    """
    Place a prepared RGBA stamp onto a `(target_h, target_w, 4)` overlay canvas at exact
    normalized coordinates `(center_x, center_y)`, scale `(scale_x, scale_y)`, rotation,
    opacity, and optional bilateral X-mirror symmetry, composited cleanly over `existing_rgba`.
    """
    tw = max(8, int(target_w))
    th = max(8, int(target_h))

    if existing_rgba is not None and existing_rgba.shape[:2] == (th, tw) and existing_rgba.shape[2] == 4:
        base = Image.fromarray(np.ascontiguousarray(existing_rgba, dtype=np.uint8), mode="RGBA")
    else:
        base = Image.new("RGBA", (tw, th), (0, 0, 0, 0))

    src = stamp_im.convert("RGBA")
    sw0, sh0 = max(1, src.width), max(1, src.height)

    sx = max(0.03, min(3.0, float(scale_x)))
    sy = max(0.03, min(3.0, float(scale_y)))
    if keep_aspect:
        # Scale proportionally relative to target canvas width while honoring aspect ratio
        fit_w = max(4, int(round(tw * sx)))
        fit_h = max(4, int(round(fit_w * (sh0 / float(sw0)))))
    else:
        fit_w = max(4, int(round(tw * sx)))
        fit_h = max(4, int(round(th * sy)))

    scaled = src.resize((fit_w, fit_h), Image.Resampling.LANCZOS)
    op = max(0.05, min(1.0, float(opacity)))
    if op < 0.999:
        a_arr = np.asarray(scaled.split()[3], dtype=np.float32) * op
        scaled.putalpha(Image.fromarray(np.clip(np.round(a_arr), 0, 255).astype(np.uint8), mode="L"))

    def _paste_one(img_to_place: Image.Image, cx_norm: float, cy_norm: float, rot_deg: float) -> None:
        nonlocal base
        placed = img_to_place
        if abs(rot_deg) > 0.1:
            placed = placed.rotate(-rot_deg, resample=Image.Resampling.BICUBIC, expand=True)
        layer_tmp = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        px = int(round(cx_norm * tw - placed.width * 0.5))
        py = int(round(cy_norm * th - placed.height * 0.5))
        layer_tmp.paste(placed, (px, py), placed)
        base = Image.alpha_composite(base, layer_tmp)

    _paste_one(scaled, float(center_x), float(center_y), float(rotation_deg))
    if mirror_x:
        mir = scaled.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        _paste_one(mir, 1.0 - float(center_x), float(center_y), -float(rotation_deg))

    return np.ascontiguousarray(np.asarray(base, dtype=np.uint8))


def export_overlay_png_kit(
    mdl: MdlModel,
    tex_idx: int,
    out_dir: str | Path,
    layer: OverlayLayerSpec | None = None,
    skin_family: int = 0,
    uv_scale: int = 2,
) -> dict[str, Any]:
    """
    Export a 1-click Photoshop/GIMP/Paint.NET PNG kit for `tex_idx`:
      1. `<stem>_base.png`       — clean base texture at exact WxH
      2. `<stem>_base_UV.png`    — base texture + crisp UV wireframe overlay
      3. `<stem>_layer_EDIT.png` — transparent RGBA layer PNG (exact WxH) ready to edit & auto-sync!
    """
    from sparta_studio.core.texture_uv import render_uv_wireframe_png

    if not (0 <= tex_idx < len(mdl.textures)):
        raise IndexError(f"Неверный индекс текстуры: {tex_idx}")
    out_p = Path(out_dir)
    out_p.mkdir(parents=True, exist_ok=True)
    tex = mdl.textures[tex_idx]
    stem = Path(tex.name).stem.replace("{", "_").strip() or f"tex_{tex_idx}"

    base_png = out_p / f"{stem}_base.png"
    uv_png = out_p / f"{stem}_base_UV.png"
    layer_png = out_p / f"{stem}_layer_EDIT.png"

    tex.to_pil_rgba().save(base_png, format="PNG")
    uv_im = render_uv_wireframe_png(
        mdl, tex_idx, skin_family=skin_family, include_texture=True, scale=max(1, min(4, int(uv_scale)))
    )
    uv_im.save(uv_png, format="PNG")

    if layer is not None and tex_idx in layer.canvases and layer.canvases[tex_idx].shape[:2] == (tex.height, tex.width):
        lyr_im = Image.fromarray(np.ascontiguousarray(layer.canvases[tex_idx], dtype=np.uint8), mode="RGBA")
    else:
        lyr_im = Image.new("RGBA", (tex.width, tex.height), (0, 0, 0, 0))
    lyr_im.save(layer_png, format="PNG")

    return {
        "ok": True,
        "tex_idx": tex_idx,
        "tex_name": tex.name,
        "width": tex.width,
        "height": tex.height,
        "base_png": str(base_png),
        "uv_png": str(uv_png),
        "layer_png": str(layer_png),
        "out_dir": str(out_p),
    }


def export_all_mdl_textures_png(
    mdl: MdlModel,
    out_dir: str | Path,
    include_uv: bool = False,
    skin_family: int = 0,
) -> dict[str, Any]:
    """Batch-export every texture in `mdl` to crisp lossless PNG files (+ optional UV templates)."""
    from sparta_studio.core.texture_uv import render_uv_wireframe_png

    out_p = Path(out_dir)
    out_p.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    uv_saved: list[str] = []
    for t in mdl.textures:
        safe_stem = Path(t.name).stem.replace("{", "mask_").replace(" ", "_") or f"tex_{t.index}"
        dst = out_p / f"{t.index:02d}_{safe_stem}.png"
        t.to_pil_rgba().save(dst, format="PNG")
        saved.append(str(dst))
        if include_uv:
            uv_dst = out_p / f"{t.index:02d}_{safe_stem}_UV.png"
            render_uv_wireframe_png(mdl, t.index, skin_family=skin_family, include_texture=True, scale=2).save(uv_dst, format="PNG")
            uv_saved.append(str(uv_dst))
    return {
        "ok": True,
        "count": len(saved),
        "files": saved,
        "uv_files": uv_saved,
        "out_dir": str(out_p),
    }


# ---------------------------------------------------------------------------
# 2. Strict GoldSrc 256-Color Quantization for Overlay Materials
# ---------------------------------------------------------------------------

def quantize_overlay_texture_goldsrc(
    rgba_arr: np.ndarray,
    mode: str = "masked",  # "masked" | "additive" | "solid"
    max_dim: int = 512,
) -> dict[str, Any]:
    """
    Quantize an overlay RGBA canvas into a strict 256-color GoldSrc texture:
      - masked:   uses clean_masked_png_to_goldsrc (index 255 = #0000FF, ZERO opaque blue-key leaks!)
      - additive: premultiplies over pure black (0,0,0), locks palette index 0 = (0,0,0) so black stays 100% invisible!
      - solid:    standard 256-color MedianCut GoldSrc palette.
    """
    arr = np.asarray(rgba_arr, dtype=np.uint8)
    h, w = arr.shape[:2]
    # GoldSrc likes dimensions <= 512 and multiples of 8
    nw = max(8, min(max_dim, int(round(w / 8.0)) * 8))
    nh = max(8, min(max_dim, int(round(h / 8.0)) * 8))
    if (nw, nh) != (w, h):
        im = Image.fromarray(arr, mode="RGBA").resize((nw, nh), Image.Resampling.LANCZOS)
        arr = np.asarray(im, dtype=np.uint8)
        w, h = nw, nh

    if mode == "masked":
        cl = clean_masked_png_to_goldsrc(arr, alpha_threshold=96, defringe_px=2, dither=False)
        return {
            "width": w,
            "height": h,
            "indices": cl["indices"],
            "palette": cl["palette"],
            "blue_halo_leaks": cl.get("blue_halo_leaks", 0),
        }

    if mode == "additive":
        # Premultiply RGBA over pure black (0, 0, 0) — black is 100% transparent in GoldSrc STUDIO_NF_ADDITIVE!
        a = arr[..., 3:4].astype(np.float32) / 255.0
        rgb_pm = np.clip(np.round(arr[..., :3].astype(np.float32) * a), 0, 255).astype(np.uint8)
        near_black = np.max(rgb_pm, axis=2) < 6

        # Quantize non-black colors into 255 slots (indices 1..255), reserve index 0 strictly for pure (0,0,0)!
        q = Image.fromarray(rgb_pm, mode="RGB").quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        q_idx = np.asarray(q, dtype=np.uint8)
        q_pal = list(q.getpalette() or [0] * 768)[:765]
        q_pal.extend([0] * max(0, 765 - len(q_pal)))

        pal_full = [0, 0, 0] + q_pal[:765]
        idx_shifted = np.clip(q_idx.astype(np.int32) + 1, 1, 255).astype(np.uint8)
        idx_shifted[near_black] = 0
        return {
            "width": w,
            "height": h,
            "indices": idx_shifted.tobytes(),
            "palette": bytes(pal_full[:768]),
            "blue_halo_leaks": 0,
        }

    # Solid 256-color
    rgb = Image.fromarray(arr, mode="RGBA").convert("RGB")
    q = rgb.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal_l = list(q.getpalette() or [0] * 768)[:768]
    pal_l.extend([0] * max(0, 768 - len(pal_l)))
    return {
        "width": w,
        "height": h,
        "indices": q.tobytes(),
        "palette": bytes(pal_l[:768]),
        "blue_halo_leaks": 0,
    }


# ---------------------------------------------------------------------------
# 3. Smooth Outward Normal Calculation & Active-Triangle Overlay Mesh Builder
# ---------------------------------------------------------------------------

def _compute_smooth_bone_normals_for_submodel(submodel: MdlSubmodel) -> dict[tuple[int, int, int, int], np.ndarray]:
    """
    Compute smooth welded bone-local normals keyed by (bone_idx, round(x*100), round(y*100), round(z*100))
    so adjacent overlay triangles push outward together with ZERO cracks or tearing!
    """
    accum: dict[tuple[int, int, int, int], np.ndarray] = {}
    for ms in submodel.meshes:
        n_c = len(ms.positions)
        if n_c < 3:
            continue
        pos = ms.positions
        nrm = ms.normals
        vb = ms.vert_bones
        n_tris = n_c // 3
        for ti in range(n_tris):
            i0, i1, i2 = ti * 3, ti * 3 + 1, ti * 3 + 2
            p0, p1, p2 = pos[i0], pos[i1], pos[i2]
            b0, b1, b2 = int(vb[i0]), int(vb[i1]), int(vb[i2])
            # Prefer geometric face normal when all 3 verts share a bone; fall back to stored vertex normal
            face_n = None
            if b0 == b1 == b2:
                fn = np.cross((p1 - p0).astype(np.float64), (p2 - p0).astype(np.float64))
                fn_len = float(np.linalg.norm(fn))
                if fn_len > 1e-8:
                    # Ensure outward orientation matches stored MDL normals!
                    avg_stored = (nrm[i0] + nrm[i1] + nrm[i2]).astype(np.float64)
                    if float(np.dot(fn, avg_stored)) < 0.0:
                        fn = -fn
                    face_n = fn  # area-weighted!
            for idx in (i0, i1, i2):
                p = pos[idx]
                key = (int(vb[idx]), int(round(float(p[0]) * 100.0)), int(round(float(p[1]) * 100.0)), int(round(float(p[2]) * 100.0)))
                add_n = face_n if face_n is not None else nrm[idx].astype(np.float64)
                prev = accum.get(key)
                if prev is None:
                    accum[key] = add_n.copy()
                else:
                    prev += add_n

    out: dict[tuple[int, int, int, int], np.ndarray] = {}
    for k, vec in accum.items():
        ln = float(np.linalg.norm(vec))
        out[k] = (vec / ln).astype(np.float32) if ln > 1e-7 else np.array([0.0, 0.0, 1.0], dtype=np.float32)
    return out


def _triangle_touches_active_mask(
    uv0: np.ndarray,
    uv1: np.ndarray,
    uv2: np.ndarray,
    active_mask: np.ndarray,
) -> bool:
    """
    Fast, accurate check: does triangle (uv0, uv1, uv2) intersect ANY active painted pixel in `active_mask (H, W)`?
    Uses dense triangle rasterization inside UV bounding box (handles wrapped UVs cleanly too!).
    """
    h, w = active_mask.shape
    # Check vertices & edge midpoints + centroid first (super fast O(1) hit for most painted triangles!)
    for bu, bv in (
        (0.0, 0.0), (1.0, 0.0), (0.0, 1.0),
        (0.5, 0.0), (0.0, 0.5), (0.5, 0.5),
        (1.0 / 3.0, 1.0 / 3.0),
    ):
        bw = 1.0 - bu - bv
        u = float(uv0[0] * bw + uv1[0] * bu + uv2[0] * bv) % 1.0
        v = float(uv0[1] * bw + uv1[1] * bu + uv2[1] * bv) % 1.0
        px = min(w - 1, max(0, int(u * (w - 1))))
        py = min(h - 1, max(0, int(v * (h - 1))))
        if active_mask[py, px]:
            return True

    # Rasterize triangle interior in pixel space so small brush dots inside large triangles are NEVER missed!
    p0x, p0y = float(uv0[0]) * (w - 1), float(uv0[1]) * (h - 1)
    p1x, p1y = float(uv1[0]) * (w - 1), float(uv1[1]) * (h - 1)
    p2x, p2y = float(uv2[0]) * (w - 1), float(uv2[1]) * (h - 1)

    min_x = int(math.floor(min(p0x, p1x, p2x)))
    max_x = int(math.ceil(max(p0x, p1x, p2x)))
    min_y = int(math.floor(min(p0y, p1y, p2y)))
    max_y = int(math.ceil(max(p0y, p1y, p2y)))

    # Clamp oversized tiled triangles to 1 full texture span
    if max_x - min_x > w:
        max_x = min_x + w - 1
    if max_y - min_y > h:
        max_y = min_y + h - 1

    # Quick coarse bbox reject if triangle doesn't wrap
    if 0 <= min_x and max_x < w and 0 <= min_y and max_y < h:
        if not np.any(active_mask[min_y : max_y + 1, min_x : max_x + 1]):
            return False

    # Exact edge-function test on pixel grid inside bbox (step 1 or 2 px for huge tris)
    step = 1 if (max_x - min_x) * (max_y - min_y) <= 16384 else 2
    xs = np.arange(min_x, max_x + 1, step, dtype=np.float32)
    ys = np.arange(min_y, max_y + 1, step, dtype=np.float32)
    gx, gy = np.meshgrid(xs, ys)

    # Check active mask first (wrapped modulo w, h)
    ix = np.mod(gx.astype(np.int32), w)
    iy = np.mod(gy.astype(np.int32), h)
    cand = active_mask[iy, ix]
    if not np.any(cand):
        return False

    # Barycentric point-in-triangle only on active candidate pixels
    cx = gx[cand]
    cy = gy[cand]
    v0x, v0y = p2x - p0x, p2y - p0y
    v1x, v1y = p1x - p0x, p1y - p0y
    v2x, v2y = cx - p0x, cy - p0y
    dot00 = v0x * v0x + v0y * v0y
    dot01 = v0x * v1x + v0y * v1y
    dot11 = v1x * v1x + v1y * v1y
    denom = dot00 * dot11 - dot01 * dot01
    if abs(denom) < 1e-6:
        return True  # degenerate sliver touching active pixel
    inv_d = 1.0 / denom
    dot02 = v0x * v2x + v0y * v2y
    dot12 = v1x * v2x + v1y * v2y
    u_b = (dot11 * dot02 - dot01 * dot12) * inv_d
    v_b = (dot00 * dot12 - dot01 * dot02) * inv_d
    eps = 0.04
    inside = (u_b >= -eps) & (v_b >= -eps) & (u_b + v_b <= 1.0 + eps)
    return bool(np.any(inside))


def build_overlay_mesh_geometry_for_texture(
    mdl: MdlModel,
    bp_idx: int,
    sm_idx: int,
    base_tex_idx: int,
    overlay_rgba: np.ndarray,
    offset_units: float = 0.10,
    mode: str = "masked",
    skin_family: int = 0,
    smooth_normals_cache: dict[tuple[int, int, int, int], np.ndarray] | None = None,
) -> dict[str, Any] | None:
    """
    Extract ONLY triangles of `(bp_idx, sm_idx)` using `base_tex_idx` that intersect painted pixels
    of `overlay_rgba`, weld their bone-local vertices/normals, and push them cleanly outward by `offset_units`.
    """
    if not (0 <= bp_idx < len(mdl.bodyparts)):
        return None
    bp = mdl.bodyparts[bp_idx]
    if not (0 <= sm_idx < len(bp.submodels)):
        return None
    sm = bp.submodels[sm_idx]
    if sm.numtris <= 0:
        return None

    arr = np.asarray(overlay_rgba, dtype=np.uint8)
    if mode == "additive":
        # Premultiply check: visible if alpha >= 14 and max RGB >= 12
        rgb_vis = np.max(arr[..., :3], axis=2) >= 12
        active_mask = (arr[..., 3] >= 14) & rgb_vis
    else:
        active_mask = arr[..., 3] >= 20

    if not np.any(active_mask):
        return None

    smooth_map = smooth_normals_cache if smooth_normals_cache is not None else _compute_smooth_bone_normals_for_submodel(sm)
    off = float(offset_units)

    vert_map: dict[tuple[int, int, int, int], int] = {}
    verts_local: list[np.ndarray] = []
    vinfo: list[int] = []
    norm_map: dict[tuple[int, int, int, int], int] = {}
    norms_local: list[np.ndarray] = []
    ninfo: list[int] = []
    tris: list[tuple[tuple[int, int, float, float], tuple[int, int, float, float], tuple[int, int, float, float]]] = []

    for ms in sm.meshes:
        t_idx = mdl.resolve_texture_index(ms.skinref, skin_family)
        if t_idx != base_tex_idx:
            continue
        n_tris = len(ms.positions) // 3
        for ti in range(n_tris):
            i0, i1, i2 = ti * 3, ti * 3 + 1, ti * 3 + 2
            uv0, uv1, uv2 = ms.uvs[i0], ms.uvs[i1], ms.uvs[i2]
            if not _triangle_touches_active_mask(uv0, uv1, uv2, active_mask):
                continue

            corners = []
            for idx in (i0, i1, i2):
                p = ms.positions[idx]
                n = ms.normals[idx]
                vb = int(ms.vert_bones[idx])
                nb = int(ms.norm_bones[idx])
                pk = (vb, int(round(float(p[0]) * 100.0)), int(round(float(p[1]) * 100.0)), int(round(float(p[2]) * 100.0)))
                vi = vert_map.get(pk)
                if vi is None:
                    sn = smooth_map.get(pk)
                    if sn is None:
                        nl = float(np.linalg.norm(n))
                        sn = (n / nl).astype(np.float32) if nl > 1e-6 else np.array([0.0, 0.0, 1.0], dtype=np.float32)
                    pushed = (p + sn * off).astype(np.float32)
                    vi = len(verts_local)
                    vert_map[pk] = vi
                    verts_local.append(pushed)
                    vinfo.append(vb)

                nk = (nb, int(round(float(n[0]) * 1000.0)), int(round(float(n[1]) * 1000.0)), int(round(float(n[2]) * 1000.0)))
                ni = norm_map.get(nk)
                if ni is None:
                    nl = float(np.linalg.norm(n))
                    nu = (n / nl).astype(np.float32) if nl > 1e-6 else np.array([0.0, 0.0, 1.0], dtype=np.float32)
                    ni = len(norms_local)
                    norm_map[nk] = ni
                    norms_local.append(nu)
                    ninfo.append(nb)

                corners.append((vi, ni, float(ms.uvs[idx, 0]), float(ms.uvs[idx, 1])))
            tris.append((corners[0], corners[1], corners[2]))

    if not tris:
        return None

    return {
        "base_tex_idx": base_tex_idx,
        "verts_local": np.asarray(verts_local, dtype="<f4"),
        "vinfo": bytes(vinfo),
        "norms_local": np.asarray(norms_local, dtype="<f4"),
        "ninfo": bytes(ninfo),
        "tris": tris,
        "ntris": len(tris),
        "nverts": len(verts_local),
        "nnorms": len(norms_local),
    }


def build_live_gl_preview_for_layers(
    mdl: MdlModel,
    layers: list[OverlayLayerSpec],
    bp_idx: int = 0,
    sm_idx: int = 0,
    skin_family: int = 0,
    selected_body: list[int] | None = None,
) -> list[dict[str, Any]]:
    """
    Build real-time OpenGL overlay preview chunks for `GoldSrcGLViewport.set_overlay_preview_meshes(...)`.
    Automatically spans ALL active bodyparts (e.g. v_ak47 hands + receiver + magazine) so beginners never
    have to guess which bodypart holds a painted texture!
    """
    if not mdl.bodyparts:
        return []
    if selected_body is not None and len(selected_body) == len(mdl.bodyparts):
        active_pairs = [
            (bi, max(0, min(len(mdl.bodyparts[bi].submodels) - 1, int(selected_body[bi]))))
            for bi in range(len(mdl.bodyparts))
            if mdl.bodyparts[bi].submodels
        ]
    else:
        active_pairs = [
            (bi, (sm_idx if bi == bp_idx else 0))
            for bi in range(len(mdl.bodyparts))
            if mdl.bodyparts[bi].submodels
        ]
        active_pairs = [
            (bi, max(0, min(len(mdl.bodyparts[bi].submodels) - 1, si)))
            for bi, si in active_pairs
        ]

    smooth_caches: dict[tuple[int, int], dict[tuple[int, int, int, int], np.ndarray]] = {}
    out: list[dict[str, Any]] = []

    for lyr in layers:
        if not lyr.visible or lyr.is_external:
            continue
        preset = OVERLAY_MATERIAL_PRESETS.get(lyr.material_key, OVERLAY_MATERIAL_PRESETS["fullbright_masked"])
        mode = str(preset["mode"])
        flags = int(preset["flags"])

        for base_tex_idx, raw_rgba in lyr.canvases.items():
            if raw_rgba is None or int(np.max(raw_rgba[..., 3])) < 16:
                continue
            eff_rgba = apply_overlay_halo_rgba(
                raw_rgba,
                halo_px=lyr.glow_halo_px,
                opacity=lyr.opacity,
                additive_mode=(mode == "additive"),
            )
            # For additive preview, premultiply RGB by alpha over black just like GoldSrc!
            if mode == "additive":
                a_f = eff_rgba[..., 3:4].astype(np.float32) / 255.0
                disp_rgba = np.empty_like(eff_rgba)
                disp_rgba[..., :3] = np.clip(np.round(eff_rgba[..., :3].astype(np.float32) * a_f), 0, 255).astype(np.uint8)
                disp_rgba[..., 3] = 255
            else:
                disp_rgba = eff_rgba
            disp_rgba_c = np.ascontiguousarray(disp_rgba, dtype=np.uint8)

            for bi, si in active_pairs:
                sm = mdl.bodyparts[bi].submodels[si]
                if sm.numtris <= 0:
                    continue
                if (bi, si) not in smooth_caches:
                    smooth_caches[(bi, si)] = _compute_smooth_bone_normals_for_submodel(sm)
                geom = build_overlay_mesh_geometry_for_texture(
                    mdl, bi, si, base_tex_idx, eff_rgba,
                    offset_units=lyr.offset_units, mode=mode,
                    skin_family=skin_family, smooth_normals_cache=smooth_caches[(bi, si)],
                )
                if geom is None:
                    continue

                n_t = geom["ntris"]
                vl = geom["verts_local"]
                vi_b = np.frombuffer(geom["vinfo"], dtype=np.uint8)
                nl = geom["norms_local"]
                ni_b = np.frombuffer(geom["ninfo"], dtype=np.uint8)

                pos_arr = np.empty((n_t * 3, 3), dtype=np.float32)
                nrm_arr = np.empty((n_t * 3, 3), dtype=np.float32)
                uv_arr = np.empty((n_t * 3, 2), dtype=np.float32)
                vb_arr = np.empty((n_t * 3,), dtype=np.uint16)
                nb_arr = np.empty((n_t * 3,), dtype=np.uint16)

                for ti, (c0, c1, c2) in enumerate(geom["tris"]):
                    for ci, (vi, ni, u, v) in enumerate((c0, c1, c2)):
                        k = ti * 3 + ci
                        pos_arr[k] = vl[vi]
                        nrm_arr[k] = nl[ni]
                        uv_arr[k, 0] = u
                        uv_arr[k, 1] = v
                        vb_arr[k] = int(vi_b[vi])
                        nb_arr[k] = int(ni_b[ni])

                out.append({
                    "layer_id": lyr.layer_id,
                    "base_tex_idx": base_tex_idx,
                    "positions": pos_arr,
                    "normals": nrm_arr,
                    "uvs": uv_arr,
                    "vert_bones": vb_arr,
                    "norm_bones": nb_arr,
                    "rgba": disp_rgba_c,
                    "flags": flags,
                    "masked": (mode == "masked"),
                })
    return out


# ---------------------------------------------------------------------------
# 4. External 3D Mesh Loader (Attach .mdl / .obj / .glb / .stl onto a Bone!)
# ---------------------------------------------------------------------------

def _load_external_mesh_for_layer(
    mesh_path: Path,
    bone_idx: int,
    transform: tuple[float, float, float, float, float, float, float],
    override_tex_path: str | None = None,
) -> dict[str, Any]:
    """Load an external .mdl or universal 3D mesh (.obj/.glb/.stl/.dae/.ply) in local bone coordinates."""
    tx, ty, tz, rx_d, ry_d, rz_d, sc = transform
    rx, ry, rz = math.radians(rx_d), math.radians(ry_d), math.radians(rz_d)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]], dtype=np.float32)
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=np.float32)
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]], dtype=np.float32)
    R = Rz @ Ry @ Rx
    t_vec = np.array([tx, ty, tz], dtype=np.float32)
    sc_f = max(0.01, float(sc))

    suf = mesh_path.suffix.lower()
    tex_rgba: np.ndarray | None = None
    if override_tex_path and Path(override_tex_path).is_file():
        tex_rgba = np.asarray(Image.open(override_tex_path).convert("RGBA"), dtype=np.uint8)

    if suf == ".mdl":
        src_mdl = parse_mdl(mesh_path, decode_animations=False)
        if not src_mdl.bodyparts:
            raise ValueError(f"В файле {mesh_path.name} нет геометрии.")
        pos_l, nrm_l, uv_l = [], [], []
        first_tex = None
        for bp in src_mdl.bodyparts:
            sm = next((s for s in bp.submodels if s.numtris > 0), None)
            if sm is None:
                continue
            for ms in sm.meshes:
                if len(ms.positions) < 3:
                    continue
                if first_tex is None:
                    ti = src_mdl.resolve_texture_index(ms.skinref, 0)
                    if 0 <= ti < len(src_mdl.textures):
                        first_tex = src_mdl.textures[ti].to_rgba_array()
                pos_l.append(ms.positions)
                nrm_l.append(ms.normals)
                uv_l.append(ms.uvs)
        if not pos_l:
            raise ValueError(f"В {mesh_path.name} 0 треугольников.")
        raw_p = np.vstack(pos_l).astype(np.float32)
        raw_n = np.vstack(nrm_l).astype(np.float32)
        raw_u = np.vstack(uv_l).astype(np.float32)
        if tex_rgba is None and first_tex is not None:
            tex_rgba = first_tex
    else:
        import trimesh

        loaded = trimesh.load(str(mesh_path), force="mesh")
        if isinstance(loaded, trimesh.Scene):
            geoms = [g for g in loaded.geometry.values() if hasattr(g, "faces") and len(g.faces) > 0]
            if not geoms:
                raise ValueError(f"В 3D-файле {mesh_path.name} не найдено треугольников.")
            loaded = trimesh.util.concatenate(geoms)
        verts = np.asarray(loaded.vertices, dtype=np.float32)
        faces = np.asarray(loaded.faces, dtype=np.int32)
        vnorms = np.asarray(loaded.vertex_normals, dtype=np.float32)
        if hasattr(loaded.visual, "uv") and loaded.visual.uv is not None and len(loaded.visual.uv) == len(verts):
            uvs_v = np.asarray(loaded.visual.uv, dtype=np.float32).copy()
            uvs_v[:, 1] = 1.0 - uvs_v[:, 1]
        else:
            # Simple planar UV fallback
            span = np.maximum(verts.max(axis=0) - verts.min(axis=0), 1e-4)
            uvs_v = np.stack([(verts[:, 0] - verts[:, 0].min()) / span[0], (verts[:, 2] - verts[:, 2].min()) / span[2]], axis=1).astype(np.float32)
        if tex_rgba is None and hasattr(loaded.visual, "material") and getattr(loaded.visual.material, "image", None) is not None:
            tex_rgba = np.asarray(loaded.visual.material.image.convert("RGBA"), dtype=np.uint8)
        raw_p = verts[faces.reshape(-1)]
        raw_n = vnorms[faces.reshape(-1)]
        raw_u = uvs_v[faces.reshape(-1)]

    if tex_rgba is None:
        # Clean bright cyan plasma default texture if external mesh had no texture
        tex_rgba = np.full((64, 64, 4), (0, 235, 255, 255), dtype=np.uint8)

    # Transform to bone local space
    p_xf = (raw_p * sc_f) @ R.T + t_vec[None, :]
    n_xf = raw_n @ R.T
    n_len = np.linalg.norm(n_xf, axis=1, keepdims=True)
    n_xf = np.where(n_len > 1e-6, n_xf / np.maximum(n_len, 1e-6), np.array([[0.0, 0.0, 1.0]], dtype=np.float32))

    # Deduplicate vertices & normals tightly
    vert_map: dict[tuple[int, int, int], int] = {}
    v_list: list[np.ndarray] = []
    norm_map: dict[tuple[int, int, int], int] = {}
    n_list: list[np.ndarray] = []
    tris = []
    n_tris = len(p_xf) // 3
    for ti in range(n_tris):
        cs = []
        for ci in range(3):
            k = ti * 3 + ci
            p = p_xf[k]
            n = n_xf[k]
            pk = (int(round(float(p[0]) * 100.0)), int(round(float(p[1]) * 100.0)), int(round(float(p[2]) * 100.0)))
            vi = vert_map.get(pk)
            if vi is None:
                vi = len(v_list)
                vert_map[pk] = vi
                v_list.append(p)
            nk = (int(round(float(n[0]) * 500.0)), int(round(float(n[1]) * 500.0)), int(round(float(n[2]) * 500.0)))
            ni = norm_map.get(nk)
            if ni is None:
                ni = len(n_list)
                norm_map[nk] = ni
                n_list.append(n)
            cs.append((vi, ni, float(raw_u[k, 0]), float(raw_u[k, 1])))
        tris.append((cs[0], cs[1], cs[2]))

    b_byte = max(0, min(255, int(bone_idx)))
    return {
        "verts_local": np.asarray(v_list, dtype="<f4"),
        "vinfo": bytes([b_byte] * len(v_list)),
        "norms_local": np.asarray(n_list, dtype="<f4"),
        "ninfo": bytes([b_byte] * len(n_list)),
        "tris": tris,
        "ntris": len(tris),
        "nverts": len(v_list),
        "nnorms": len(n_list),
        "tex_rgba": tex_rgba,
    }


# ---------------------------------------------------------------------------
# 5. Pure-Python Binary Multi-Layer MDL v10 Baker & Layer Inspector / Remover
# ---------------------------------------------------------------------------

def _encode_overlay_tricmds(
    tris: list[tuple[tuple[int, int, float, float], tuple[int, int, float, float], tuple[int, int, float, float]]],
    v_base: int,
    n_base: int,
    tex_w: int,
    tex_h: int,
) -> bytes:
    """Encode triangles into GoldSrc tristrip cmd=+3 using exact (c0, c2, c1) outward parity."""
    tw = float(tex_w)
    th = float(tex_h)
    tbuf = bytearray()
    for c0, c1, c2 in tris:
        tbuf.extend(struct.pack("<h", 3))
        for vi, ni, u, v in (c0, c2, c1):
            s = max(-32768, min(32767, int(round(u * tw))))
            t = max(-32768, min(32767, int(round(v * th))))
            tbuf.extend(struct.pack("<HHhh", v_base + vi, n_base + ni, s, t))
    tbuf.extend(struct.pack("<h", 0))
    return bytes(tbuf)


def _write_assembled_mdl(
    mdl: MdlModel,
    all_bp_subs: list[tuple[str, list[dict[str, Any]]]],
    global_textures: list[dict[str, Any]],
    skin_rows: list[list[int]],
    out_p: Path,
    create_backup: bool = True,
) -> None:
    """Assemble and atomically write a complete GoldSrc StudioMDL v10 binary preserving all sequences/hitboxes/events."""
    buf = bytearray(mdl.raw_bytes)
    _compact_base_tail_for_transplant(buf)
    _align4(buf)

    bp_table_off = _align4(buf)
    buf.extend(b"\x00" * (len(all_bp_subs) * 76))
    # Preserve original GoldSrc bp.base (including shared bases like Trim0/Trim1/Trim2 base=1!)
    orig_bases: list[int] = []
    if len(all_bp_subs) == len(mdl.bodyparts) and all(
        int(mdl.bodyparts[i].base) >= 1 and len(all_bp_subs[i][1]) == len(mdl.bodyparts[i].submodels)
        for i in range(len(all_bp_subs))
    ):
        orig_bases = [int(bp.base) for bp in mdl.bodyparts]
    else:
        acc = 1
        seen_shared: dict[int, tuple[int, int]] = {}
        for bpi, (_, subs) in enumerate(all_bp_subs):
            n_cur = max(1, len(subs))
            ob = int(mdl.bodyparts[bpi].base) if bpi < len(mdl.bodyparts) else 0
            # Check if original model had multiple bodyparts sharing this exact base
            same_orig = [k for k, obp in enumerate(mdl.bodyparts) if ob >= 1 and int(obp.base) == ob]
            if len(same_orig) > 1:
                if ob not in seen_shared:
                    max_n = max(max(1, len(all_bp_subs[k][1])) for k in same_orig if k < len(all_bp_subs))
                    seen_shared[ob] = (acc, max_n)
                    acc *= max_n
                orig_bases.append(seen_shared[ob][0])
            else:
                orig_bases.append(acc)
                acc *= n_cur

    for bpi, (bp_name, subs) in enumerate(all_bp_subs):
        sm_table_off = _align4(buf)
        buf.extend(b"\x00" * (len(subs) * 112))
        struct.pack_into(
            "<64s3i",
            buf,
            bp_table_off + bpi * 76,
            _safe_cstr64(bp_name, fallback=f"body_{bpi}"),
            len(subs),
            orig_bases[bpi],
            sm_table_off,
        )

        for smi, sub in enumerate(subs):
            sm_at = sm_table_off + smi * 112
            if sub.get("is_blank"):
                struct.pack_into("<64sif10i", buf, sm_at, sub["name_bytes"], 0, 0.0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
                continue
            vinfo_off = _align4(buf); buf.extend(sub["vinfo"])
            verts_off = _align4(buf); buf.extend(sub["verts"])
            ninfo_off = _align4(buf); buf.extend(sub["ninfo"])
            norms_off = _align4(buf); buf.extend(sub["norms"])
            meshes = sub["meshes"]
            mesh_table_off = _align4(buf)
            buf.extend(b"\x00" * (len(meshes) * 20))
            for msi, ms in enumerate(meshes):
                tri_off = _align4(buf)
                buf.extend(ms["tricmds"])
                struct.pack_into(
                    "<5i",
                    buf,
                    mesh_table_off + msi * 20,
                    int(ms["ntris"]),
                    tri_off,
                    int(ms["orig_skinref"]),
                    int(ms["nnorms"]),
                    int(ms["normidx"]),
                )
            struct.pack_into(
                "<64sif10i",
                buf,
                sm_at,
                sub["name_bytes"],
                int(sub["type"]),
                float(sub["radius"]),
                len(meshes),
                mesh_table_off,
                int(sub["nverts"]),
                vinfo_off,
                verts_off,
                int(sub["nnorms"]),
                ninfo_off,
                norms_off,
                0,
                0,
            )

    n_tex = len(global_textures)
    numskinref = len(skin_rows[0]) if skin_rows and skin_rows[0] else n_tex
    tex_table_off = _align4(buf)
    buf.extend(b"\x00" * (n_tex * 80))
    skin_table_off = _align4(buf)
    for row in skin_rows:
        for val in row:
            buf.extend(struct.pack("<H", int(val)))
    tex_data_off = _align4(buf)
    for ti, gt in enumerate(global_textures):
        pix_off = _align4(buf)
        buf.extend(gt["data"])
        struct.pack_into(
            "<64s4i",
            buf,
            tex_table_off + ti * 80,
            gt["name_bytes"],
            int(gt["flags"]),
            int(gt["w"]),
            int(gt["h"]),
            pix_off,
        )

    struct.pack_into("<3i", buf, 180, n_tex, tex_table_off, tex_data_off)
    struct.pack_into("<3i", buf, 192, numskinref, len(skin_rows), skin_table_off)
    struct.pack_into("<2i", buf, 204, len(all_bp_subs), bp_table_off)
    struct.pack_into("<i", buf, 72, len(buf))
    buf[8:72] = _safe_cstr64(out_p.name, fallback="model.mdl")

    atomic_write_bytes(out_p, bytes(buf), create_backup=create_backup)


def bake_overlay_layers_binary_mdl(
    mdl_path: str | Path,
    layers: list[OverlayLayerSpec],
    out_mdl_path: str | Path,
    bp_idx: int = 0,
    sm_idx: int = 0,
    skin_family: int = 0,
    create_backup: bool = True,
    selected_body: list[int] | None = None,
) -> dict[str, Any]:
    """
    Bake one or more multi-layer overlay meshes (makeup, fullbright plasma, additive neon aura,
    chrome inlays, or external 3D meshes) DIRECTLY into a GoldSrc CS 1.6 .mdl binary!

    Automatically spans ALL active bodyparts (so v_ak47 hands + receiver + magazine all work seamlessly!).
    100% of original base meshes & textures remain UNTOUCHED.
    """
    src_p = Path(mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    active_layers = [lyr for lyr in layers if lyr.visible and lyr.has_paint()]
    if not active_layers:
        raise ValueError("Нет видимых слоёв с рисунком или 3D-мешем для вшивки.")

    mdl = parse_mdl(src_p, decode_animations=False)
    if not mdl.bodyparts:
        raise ValueError("В модели нет bodyparts.")

    bp_i = max(0, min(len(mdl.bodyparts) - 1, int(bp_idx)))
    sm_i = max(0, min(len(mdl.bodyparts[bp_i].submodels) - 1, int(sm_idx)))

    if selected_body is not None and len(selected_body) == len(mdl.bodyparts):
        active_pairs = [
            (bi, max(0, min(len(mdl.bodyparts[bi].submodels) - 1, int(selected_body[bi]))))
            for bi in range(len(mdl.bodyparts))
            if mdl.bodyparts[bi].submodels
        ]
    else:
        active_pairs = [
            (bi, max(0, min(len(mdl.bodyparts[bi].submodels) - 1, sm_i if bi == bp_i else 0)))
            for bi in range(len(mdl.bodyparts))
            if mdl.bodyparts[bi].submodels
        ]

    # Extract ALL existing bodyparts/submodels bit-for-bit
    all_bp_subs: list[tuple[str, list[dict[str, Any]]]] = []
    for bp in mdl.bodyparts:
        subs = [_extract_raw_submodel_from_mdl(mdl, bp.index, sm.index) for sm in bp.submodels]
        all_bp_subs.append((bp.name, subs))

    default_sub = all_bp_subs[bp_i][1][sm_i]
    if default_sub.get("is_blank"):
        non_b = next(((bi, si) for bi, si in active_pairs if not all_bp_subs[bi][1][si].get("is_blank")), None)
        if non_b is None:
            raise ValueError("Выбран пустой слот (blank). Выберите видимый скин модели.")
        bp_i, sm_i = non_b
        default_sub = all_bp_subs[bp_i][1][sm_i]

    # Preserve ALL existing textures & skinfamilies cleanly
    global_textures: list[dict[str, Any]] = []
    used_names: set[str] = set()
    tex_hash_to_idx: dict[str, int] = {}
    for ti, t in enumerate(mdl.textures):
        used_names.add(t.name.strip().lower())
        raw_td = t.indices + t.palette
        global_textures.append({
            "name_bytes": _safe_cstr64(t.name, fallback=f"tex_{ti}.bmp"),
            "flags": int(t.flags),
            "w": int(t.width),
            "h": int(t.height),
            "data": raw_td,
        })

    n_fams = max(1, mdl.numskinfamilies)
    if mdl.skinfamilies and len(mdl.skinfamilies) == n_fams:
        skin_rows = [list(row) for row in mdl.skinfamilies]
    else:
        skin_rows = [list(range(len(global_textures))) for _ in range(n_fams)]

    def _next_ovl_tex_name(prefix: str, tag: str) -> str:
        clean_tag = "".join(c for c in tag.lower() if c.isalnum() or c == "_")[:12] or "fx"
        n = 1
        while True:
            cand = f"{prefix}ovl_{n:02d}_{clean_tag}.bmp"
            if cand.lower() not in used_names:
                used_names.add(cand.lower())
                return cand
            n += 1

    smooth_caches: dict[tuple[int, int], dict[tuple[int, int, int, int], np.ndarray]] = {}
    added_meshes_count = 0
    added_tris_total = 0
    added_verts_total = 0
    overflow_bodyparts_created = 0
    blue_halo_leaks_total = 0
    layer_reports: list[dict[str, Any]] = []

    def _attach_chunk_to_model(
        dest_sub: dict[str, Any],
        chunk: dict[str, Any],
        tex_name: str,
        tex_flags: int,
        q_tex: dict[str, Any],
        lyr_label: str,
    ) -> None:
        nonlocal added_meshes_count, added_tris_total, added_verts_total, overflow_bodyparts_created

        raw_td = q_tex["indices"] + q_tex["palette"]
        sig = hashlib.sha256(struct.pack("<3i", tex_flags, q_tex["width"], q_tex["height"]) + raw_td).hexdigest()
        if sig in tex_hash_to_idx:
            tex_idx = tex_hash_to_idx[sig]
        else:
            tex_idx = len(global_textures)
            tex_hash_to_idx[sig] = tex_idx
            global_textures.append({
                "name_bytes": _safe_cstr64(tex_name, fallback=f"ovl_{tex_idx}.bmp"),
                "flags": int(tex_flags),
                "w": int(q_tex["width"]),
                "h": int(q_tex["height"]),
                "data": raw_td,
            })

        new_skinref = len(skin_rows[0])
        for row in skin_rows:
            row.append(tex_idx)

        n_new_v = int(chunk["nverts"])
        n_new_n = int(chunk["nnorms"])
        n_new_t = int(chunk["ntris"])

        can_fit_target = (
            not dest_sub.get("is_blank")
            and int(dest_sub["nverts"]) + n_new_v <= GOLDSRC_MAX_VERTS_PER_SUBMODEL - 4
            and int(dest_sub["nnorms"]) + n_new_n <= GOLDSRC_MAX_VERTS_PER_SUBMODEL - 4
        )

        if can_fit_target:
            v_base = int(dest_sub["nverts"])
            n_base = int(dest_sub["nnorms"])
            dest_sub["vinfo"] = dest_sub["vinfo"] + chunk["vinfo"]
            dest_sub["verts"] = dest_sub["verts"] + chunk["verts_local"].tobytes()
            dest_sub["nverts"] = v_base + n_new_v
            dest_sub["ninfo"] = dest_sub["ninfo"] + chunk["ninfo"]
            dest_sub["norms"] = dest_sub["norms"] + chunk["norms_local"].tobytes()
            dest_sub["nnorms"] = n_base + n_new_n

            tricmds = _encode_overlay_tricmds(chunk["tris"], v_base, n_base, q_tex["width"], q_tex["height"])
            dest_sub["meshes"].append({
                "ntris": n_new_t,
                "tricmds": tricmds,
                "orig_skinref": new_skinref,
                "nnorms": n_new_n,
                "normidx": 0,
                "source_kind": "overlay",
            })
        else:
            if n_new_v > GOLDSRC_MAX_VERTS_PER_SUBMODEL - 4 or n_new_n > GOLDSRC_MAX_VERTS_PER_SUBMODEL - 4:
                raise ValueError(
                    f"Слой '{lyr_label}' содержит слишком много вершин ({n_new_v} > 2044). "
                    "Уменьшите закрашиваемую область или упростите внешний 3D-меш."
                )
            overflow_bodyparts_created += 1
            bp_nm = f"sparta_ovl_{overflow_bodyparts_created}"
            tricmds = _encode_overlay_tricmds(chunk["tris"], 0, 0, q_tex["width"], q_tex["height"])
            new_sub = {
                "is_blank": False,
                "name_bytes": _safe_cstr64(bp_nm, fallback="ovl"),
                "type": 0,
                "radius": 0.0,
                "nverts": n_new_v,
                "vinfo": chunk["vinfo"],
                "verts": chunk["verts_local"].tobytes(),
                "nnorms": n_new_n,
                "ninfo": chunk["ninfo"],
                "norms": chunk["norms_local"].tobytes(),
                "meshes": [{
                    "ntris": n_new_t,
                    "tricmds": tricmds,
                    "orig_skinref": new_skinref,
                    "nnorms": n_new_n,
                    "normidx": 0,
                    "source_kind": "overlay",
                }],
            }
            all_bp_subs.append((bp_nm, [new_sub]))

        added_meshes_count += 1
        added_tris_total += n_new_t
        added_verts_total += n_new_v

    for lyr in active_layers:
        preset = OVERLAY_MATERIAL_PRESETS.get(lyr.material_key, OVERLAY_MATERIAL_PRESETS["fullbright_masked"])
        tex_flags = int(preset["flags"])
        mode = str(preset["mode"])
        prefix = str(preset["prefix"])

        if lyr.is_external and lyr.external_mesh_path:
            ext_p = Path(lyr.external_mesh_path)
            b_idx, b_nm = resolve_player_bone_index(mdl, lyr.external_bone_name or (mdl.bones[0].name if mdl.bones else ""))
            chunk = _load_external_mesh_for_layer(ext_p, b_idx, lyr.external_transform, lyr.external_tex_path)
            eff_rgba = apply_overlay_halo_rgba(chunk["tex_rgba"], halo_px=lyr.glow_halo_px, opacity=lyr.opacity, additive_mode=(mode == "additive"))
            q_tex = quantize_overlay_texture_goldsrc(eff_rgba, mode=mode, max_dim=512)
            blue_halo_leaks_total += int(q_tex.get("blue_halo_leaks", 0))
            tname = _next_ovl_tex_name(prefix, ext_p.stem)
            _attach_chunk_to_model(default_sub, chunk, tname, tex_flags, q_tex, lyr.name)
            layer_reports.append({
                "name": lyr.name,
                "material": preset["short_ru"],
                "texture": tname,
                "tris": chunk["ntris"],
                "verts": chunk["nverts"],
                "bone": b_nm,
            })
        else:
            lyr_tris = 0
            lyr_verts = 0
            lyr_texs: list[str] = []
            for base_tex_idx, raw_rgba in lyr.canvases.items():
                if raw_rgba is None or int(np.max(raw_rgba[..., 3])) < 16:
                    continue
                eff_rgba = apply_overlay_halo_rgba(
                    raw_rgba,
                    halo_px=lyr.glow_halo_px,
                    opacity=lyr.opacity,
                    additive_mode=(mode == "additive"),
                )
                q_tex: dict[str, Any] | None = None
                tname_cached: str | None = None
                for bi, si in active_pairs:
                    sm_m = mdl.bodyparts[bi].submodels[si]
                    if sm_m.numtris <= 0:
                        continue
                    if (bi, si) not in smooth_caches:
                        smooth_caches[(bi, si)] = _compute_smooth_bone_normals_for_submodel(sm_m)
                    chunk = build_overlay_mesh_geometry_for_texture(
                        mdl, bi, si, base_tex_idx, eff_rgba,
                        offset_units=lyr.offset_units, mode=mode,
                        skin_family=skin_family, smooth_normals_cache=smooth_caches[(bi, si)],
                    )
                    if chunk is None:
                        continue
                    if q_tex is None:
                        q_tex = quantize_overlay_texture_goldsrc(eff_rgba, mode=mode, max_dim=512)
                        blue_halo_leaks_total += int(q_tex.get("blue_halo_leaks", 0))
                        tname_cached = _next_ovl_tex_name(prefix, lyr.material_key[:6])
                        lyr_texs.append(tname_cached)
                    _attach_chunk_to_model(all_bp_subs[bi][1][si], chunk, tname_cached or "ovl.bmp", tex_flags, q_tex, lyr.name)
                    lyr_tris += chunk["ntris"]
                    lyr_verts += chunk["nverts"]
            if lyr_tris > 0:
                layer_reports.append({
                    "name": lyr.name,
                    "material": preset["short_ru"],
                    "texture": ", ".join(lyr_texs),
                    "tris": lyr_tris,
                    "verts": lyr_verts,
                })

    if added_meshes_count == 0:
        raise ValueError("Ни один слой не задел треугольников модели — нарисуйте область прямо по 3D-модели или выделите цвет.")

    _write_assembled_mdl(mdl, all_bp_subs, global_textures, skin_rows, out_p, create_backup=create_backup)

    verified = parse_mdl(out_p, decode_animations=False)
    val = validate_mdl(verified, "steam_cs16")
    return {
        "ok": True,
        "mdl_path": str(out_p),
        "mdl_size": out_p.stat().st_size,
        "added_meshes": added_meshes_count,
        "added_tris": added_tris_total,
        "added_verts": added_verts_total,
        "overflow_bodyparts": overflow_bodyparts_created,
        "blue_halo_leaks": blue_halo_leaks_total,
        "texture_count": len(verified.textures),
        "sequences_count": len(verified.sequences),
        "hitboxes_count": len(verified.hitboxes),
        "layer_reports": layer_reports,
        "parse_issues": verified.parse_issues,
        "validation": val,
    }


def inspect_mdl_mesh_layers(
    mdl: MdlModel,
    bp_idx: int = 0,
    sm_idx: int = 0,
    skin_family: int = 0,
    selected_body: list[int] | None = None,
) -> list[dict[str, Any]]:
    """List all meshes across active bodyparts of the model, flagging added overlay layers."""
    rows: list[dict[str, Any]] = []
    if not mdl.bodyparts:
        return rows

    if selected_body is not None and len(selected_body) == len(mdl.bodyparts):
        targets = [
            (bi, max(0, min(len(mdl.bodyparts[bi].submodels) - 1, int(selected_body[bi]))))
            for bi in range(len(mdl.bodyparts))
            if mdl.bodyparts[bi].submodels
        ]
    else:
        targets = [
            (bi, max(0, min(len(mdl.bodyparts[bi].submodels) - 1, sm_idx if bi == bp_idx else 0)))
            for bi in range(len(mdl.bodyparts))
            if mdl.bodyparts[bi].submodels
        ]

    for bpi, smi in targets:
        bp = mdl.bodyparts[bpi]
        sm = bp.submodels[smi]
        for mi, ms in enumerate(sm.meshes):
            ti = mdl.resolve_texture_index(ms.skinref, skin_family)
            t = mdl.textures[ti] if 0 <= ti < len(mdl.textures) else None
            tname = t.name if t else f"skinref_{ms.skinref}"
            fl_list = decode_texture_flags(t.flags) if t else []
            low = tname.lower().lstrip("{")
            is_ovl = low.startswith("ovl_") or bp.name.lower().startswith("sparta_ovl_") or low.startswith("sparta_ad_")
            rows.append({
                "bp_idx": bpi,
                "sm_idx": smi,
                "mesh_idx": mi,
                "bp_name": bp.name,
                "tex_idx": ti,
                "tex_name": tname,
                "flags": t.flags if t else 0,
                "flags_str": ", ".join(fl_list) if fl_list else "Normal",
                "tris": ms.numtris,
                "is_overlay": is_ovl,
            })
    return rows


def remove_mdl_mesh_layer_binary(
    mdl_path: str | Path,
    bp_idx: int,
    sm_idx: int,
    mesh_idx: int,
    out_mdl_path: str | Path,
    create_backup: bool = True,
) -> dict[str, Any]:
    """Safely remove a baked overlay mesh from an MDL binary while keeping all original base meshes & textures intact."""
    src_p = Path(mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    mdl = parse_mdl(src_p, decode_animations=False)

    all_bp_subs: list[tuple[str, list[dict[str, Any]]]] = []
    for bp in mdl.bodyparts:
        subs = [_extract_raw_submodel_from_mdl(mdl, bp.index, sm.index) for sm in bp.submodels]
        all_bp_subs.append((bp.name, subs))

    if not (0 <= bp_idx < len(all_bp_subs)):
        raise IndexError("Неверный bodypart.")
    bp_name, subs = all_bp_subs[bp_idx]
    if not (0 <= sm_idx < len(subs)):
        raise IndexError("Неверный submodel.")
    sub = subs[sm_idx]
    meshes = sub.get("meshes", [])
    if not (0 <= mesh_idx < len(meshes)):
        raise IndexError("Неверный индекс меша.")

    if len(meshes) <= 1:
        if bp_name.lower().startswith("sparta_ovl_") and len(all_bp_subs) > 1:
            all_bp_subs.pop(bp_idx)
        else:
            raise ValueError("Нельзя удалить последний оставшийся базовый меш модели.")
    else:
        meshes.pop(mesh_idx)

    global_textures = [
        {
            "name_bytes": _safe_cstr64(t.name, fallback=f"tex_{ti}.bmp"),
            "flags": int(t.flags),
            "w": int(t.width),
            "h": int(t.height),
            "data": t.indices + t.palette,
        }
        for ti, t in enumerate(mdl.textures)
    ]
    n_fams = max(1, mdl.numskinfamilies)
    skin_rows = [list(row) for row in mdl.skinfamilies] if (mdl.skinfamilies and len(mdl.skinfamilies) == n_fams) else [list(range(len(global_textures))) for _ in range(n_fams)]

    _write_assembled_mdl(mdl, all_bp_subs, global_textures, skin_rows, out_p, create_backup=create_backup)
    ver = parse_mdl(out_p, decode_animations=False)
    return {"ok": True, "mdl_path": str(out_p), "total_tris": ver.total_triangles(), "meshes_left": sum(len(s.meshes) for bp in ver.bodyparts for s in bp.submodels)}
