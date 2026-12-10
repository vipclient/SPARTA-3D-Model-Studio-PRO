"""Native GoldSrc Sprite v2 (IDSP) parser, animated viewer decoder, 256-color builder, and CS 1.6 HUD generator."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from sparta_studio.app_info import atomic_write_bytes
from sparta_studio.core.team_recolor import quantize_to_goldsrc

SPR_TYPES: dict[int, str] = {
    0: "VP_PARALLEL_UPRIGHT (вертикальный)",
    1: "FACING_UPRIGHT (лицом к игроку)",
    2: "VP_PARALLEL (обычный / HUD)",
    3: "ORIENTED (ориентированный)",
    4: "VP_PARALLEL_ORIENTED (вращаемый)",
}

SPR_FORMATS: dict[int, str] = {
    0: "SPR_NORMAL (обычный)",
    1: "SPR_ADDITIVE (свечение / HUD / вспышка)",
    2: "SPR_INDEXALPHA (цвет по последнему индексу)",
    3: "SPR_ALPHTEST (прозрачность по индексу 255)",
}


@dataclass
class SprFrame:
    index: int
    origin_x: int
    origin_y: int
    width: int
    height: int
    indices: bytes
    interval: float = 0.1


@dataclass
class SprFile:
    path: Path | None
    version: int
    spr_type: int
    tex_format: int
    bounding_radius: float
    width: int
    height: int
    num_frames: int
    beam_length: float
    sync_type: int
    palette: bytes  # 768 bytes RGB
    frames: list[SprFrame] = field(default_factory=list)

    def frame_to_rgba(self, frame_idx: int) -> Image.Image:
        fr = self.frames[max(0, min(frame_idx, len(self.frames) - 1))]
        pal = np.frombuffer(self.palette, dtype=np.uint8).reshape(256, 3)
        idx = np.frombuffer(fr.indices, dtype=np.uint8).reshape(fr.height, fr.width)
        rgb = pal[idx]
        if self.tex_format == 3:  # SPR_ALPHTEST: index 255 is transparent
            alpha = np.where(idx == 255, 0, 255).astype(np.uint8)
        elif self.tex_format == 1:  # SPR_ADDITIVE: black is transparent
            alpha = np.max(rgb, axis=2).astype(np.uint8)
        elif self.tex_format == 2:  # SPR_INDEXALPHA: palette[255] color, index is alpha
            base_c = pal[255]
            rgb = np.broadcast_to(base_c, (fr.height, fr.width, 3)).copy()
            alpha = idx.copy()
        else:
            alpha = np.full((fr.height, fr.width), 255, dtype=np.uint8)
        rgba = np.concatenate([rgb, alpha[..., None]], axis=2)
        return Image.fromarray(rgba, mode="RGBA")


def parse_spr(path: str | Path) -> SprFile:
    """Safely parse any GoldSrc IDSP v2 .spr file (single-frame or animated groups)."""
    p = Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Файл спрайта не найден: {p}")
    data = p.read_bytes()
    n = len(data)
    if n < 42:
        raise ValueError(f"Файл слишком мал для GoldSrc SPR ({n} байт).")

    ident, version, spr_type, tex_fmt, b_rad, max_w, max_h, num_frames, beam_len, sync_type = struct.unpack_from(
        "<4siiifiiifi", data, 0
    )
    if ident != b"IDSP":
        raise ValueError(f"Неверная сигнатура '{ident.decode('latin-1', errors='replace')}' (ожидается 'IDSP').")
    if version != 2:
        raise ValueError(f"Неподдерживаемая версия SPR: {version} (для CS 1.6 / GoldSrc нужна v2).")

    pal_cnt = struct.unpack_from("<H", data, 40)[0]
    off = 42
    pal_bytes_len = pal_cnt * 3
    if off + pal_bytes_len > n:
        raise ValueError("Палитра SPR выходит за границы файла.")
    raw_pal = data[off : off + pal_bytes_len]
    if len(raw_pal) < 768:
        raw_pal = raw_pal + bytes(768 - len(raw_pal))
    else:
        raw_pal = raw_pal[:768]
    off += pal_bytes_len

    frames: list[SprFrame] = []
    safe_n = max(0, min(num_frames, 512))
    for _ in range(safe_n):
        if off + 4 > n:
            break
        group_flag = struct.unpack_from("<i", data, off)[0]
        off += 4
        if group_flag == 0:
            if off + 16 > n:
                break
            ox, oy, fw, fh = struct.unpack_from("<4i", data, off)
            off += 16
            if not (1 <= fw <= 2048 and 1 <= fh <= 2048) or off + fw * fh > n:
                break
            pix = data[off : off + fw * fh]
            off += fw * fh
            frames.append(SprFrame(len(frames), ox, oy, fw, fh, pix, interval=0.1))
        else:
            if off + 4 > n:
                break
            sub_cnt = struct.unpack_from("<i", data, off)[0]
            off += 4
            sub_cnt = max(0, min(sub_cnt, 256))
            if off + sub_cnt * 4 > n:
                break
            intervals = list(struct.unpack_from(f"<{sub_cnt}f", data, off))
            off += sub_cnt * 4
            prev_t = 0.0
            for si in range(sub_cnt):
                if off + 16 > n:
                    break
                ox, oy, fw, fh = struct.unpack_from("<4i", data, off)
                off += 16
                if not (1 <= fw <= 2048 and 1 <= fh <= 2048) or off + fw * fh > n:
                    break
                pix = data[off : off + fw * fh]
                off += fw * fh
                dt = max(0.02, float(intervals[si]) - prev_t) if si < len(intervals) else 0.1
                prev_t = float(intervals[si]) if si < len(intervals) else prev_t + 0.1
                frames.append(SprFrame(len(frames), ox, oy, fw, fh, pix, interval=dt))

    if not frames:
        raise ValueError("В файле .spr не найдено ни одного валидного кадра.")

    return SprFile(
        path=p,
        version=version,
        spr_type=spr_type,
        tex_format=tex_fmt,
        bounding_radius=float(b_rad),
        width=max_w,
        height=max_h,
        num_frames=len(frames),
        beam_length=float(beam_len),
        sync_type=sync_type,
        palette=raw_pal,
        frames=frames,
    )


def load_images_for_sprite(paths: list[str | Path]) -> list[Image.Image]:
    """Load one or more PNG/BMP/TGA/JPG/WebP or animated GIF files into a list of RGBA PIL frames."""
    out: list[Image.Image] = []
    for raw_p in paths:
        p = Path(raw_p)
        if not p.is_file():
            continue
        with Image.open(p) as im:
            n_f = getattr(im, "n_frames", 1)
            for fi in range(max(1, min(n_f, 128))):
                try:
                    im.seek(fi)
                except EOFError:
                    break
                out.append(im.convert("RGBA").copy())
    return out


def build_spr_from_images(
    images: list[Image.Image],
    out_path: str | Path,
    spr_type: int = 2,
    tex_format: int = 3,
    dither: bool = False,
    max_dim: int = 256,
    fixed_size: tuple[int, int] | None = None,
) -> dict[str, Any]:
    """
    Build a 100% GoldSrc/CS 1.6-compatible IDSP v2 .spr file from 1+ RGBA PIL images.
    Builds a single shared 256-color palette across all frames, preserving index 255 transparency for SPR_ALPHTEST.
    """
    if not images:
        raise ValueError("Не передано ни одного изображения для сборки спрайта.")

    # Normalize dimensions (multiple of 2, <= max_dim)
    if fixed_size is not None:
        tw, th = max(8, int(fixed_size[0])), max(8, int(fixed_size[1]))
    else:
        w0, h0 = images[0].size
        sc = min(1.0, float(max_dim) / float(max(1, w0, h0)))
        tw = max(8, min(max_dim, int(round(w0 * sc / 2.0)) * 2))
        th = max(8, min(max_dim, int(round(h0 * sc / 2.0)) * 2))

    prepared: list[np.ndarray] = []
    for im in images:
        rgba = im.convert("RGBA")
        if rgba.size != (tw, th):
            rgba = rgba.resize((tw, th), Image.Resampling.LANCZOS)
        arr = np.asarray(rgba, dtype=np.uint8).copy()
        if tex_format == 1:
            # For SPR_ADDITIVE, premultiply RGB by alpha onto black so transparent areas become pure black
            a = arr[..., 3:4].astype(np.float32) / 255.0
            arr[..., :3] = np.clip(arr[..., :3].astype(np.float32) * a, 0, 255).astype(np.uint8)
        prepared.append(arr)

    # Quantize all frames jointly via vertical strip so they share one optimal 256-color palette!
    strip = np.vstack(prepared)  # (N*th, tw, 4)
    is_alphatest = (tex_format == 3)
    alpha_mask = (strip[..., 3] < 128) if is_alphatest else None

    if tex_format == 2:
        # SPR_INDEXALPHA: index = alpha/luminance, palette[255] = dominant bright color
        lum = np.max(strip[..., :3], axis=2)
        idx_all = np.minimum(lum, strip[..., 3]).astype(np.uint8)
        pal_arr = np.zeros((256, 3), dtype=np.uint8)
        for k in range(256):
            pal_arr[k] = [k, k, k]
        pal_arr[255] = [255, 220, 120]
        pal_b = pal_arr.tobytes()
        frame_indices = [idx_all[i * th : (i + 1) * th].tobytes() for i in range(len(prepared))]
    else:
        idx_b, pal_b, _ = quantize_to_goldsrc(
            strip[..., :3], masked=is_alphatest, alpha_mask=alpha_mask, dither=dither
        )
        frame_len = tw * th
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

    ox = -(tw // 2)
    oy = th // 2
    for f_pix in frame_indices:
        buf.extend(struct.pack("<i4i", 0, ox, oy, tw, th))
        buf.extend(f_pix)

    out_p = Path(out_path).resolve()
    atomic_write_bytes(out_p, bytes(buf), create_backup=False)
    return {
        "spr_path": str(out_p),
        "spr_size": out_p.stat().st_size,
        "width": tw,
        "height": th,
        "num_frames": len(frame_indices),
        "spr_type": spr_type,
        "tex_format": tex_format,
    }


def generate_weapon_hud_spr_and_txt(
    rgba_render: Image.Image,
    weapon_name: str,
    out_dir: str | Path,
    hud_tint_rgb: tuple[int, int, int] = (255, 195, 45),
) -> dict[str, Any]:
    """
    Create a complete CS 1.6 HUD sprite (640hud_<weapon>.spr, SPR_ADDITIVE 256x128) + sprites/weapon_<weapon>.txt
    directly from a transparent 3D viewport render of the opened weapon!
    """
    clean = "".join(ch for ch in weapon_name.lower().strip() if ch.isalnum() or ch == "_") or "custom_wpn"
    for pref in ("v_", "p_", "w_", "weapon_"):
        if clean.startswith(pref):
            clean = clean[len(pref):]
    clean = clean or "custom_wpn"

    out_d = Path(out_dir).resolve()
    out_d.mkdir(parents=True, exist_ok=True)

    # Auto-crop transparent margins around weapon silhouette
    rgba = rgba_render.convert("RGBA")
    bbox = rgba.getbbox()
    if bbox:
        rgba = rgba.crop(bbox)

    def _make_hud_icon(box_w: int, box_h: int, intensity: float) -> Image.Image:
        pad_w, pad_h = max(4, box_w - 8), max(4, box_h - 6)
        fit = ImageOps.contain(rgba, (pad_w, pad_h), Image.Resampling.LANCZOS)
        arr = np.asarray(fit, dtype=np.float32)
        # Convert weapon render into crisp classic CS 1.6 amber/gold additive HUD glyph
        lum = (0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]) / 255.0
        a = arr[..., 3] / 255.0
        # Boost contrast so silhouette & gun details read sharply in CS 1.6 HUD
        boosted = np.clip(0.32 + lum * 0.85, 0.0, 1.0) * a * intensity
        out_arr = np.zeros((fit.height, fit.width, 4), dtype=np.uint8)
        out_arr[..., 0] = np.clip(boosted * hud_tint_rgb[0], 0, 255).astype(np.uint8)
        out_arr[..., 1] = np.clip(boosted * hud_tint_rgb[1], 0, 255).astype(np.uint8)
        out_arr[..., 2] = np.clip(boosted * hud_tint_rgb[2], 0, 255).astype(np.uint8)
        out_arr[..., 3] = 255
        canvas = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 255))
        ox = (box_w - fit.width) // 2
        oy = (box_h - fit.height) // 2
        canvas.paste(Image.fromarray(out_arr, mode="RGBA"), (ox, oy))
        return canvas

    sheet = Image.new("RGBA", (256, 128), (0, 0, 0, 255))
    # Row 0 (y=0..45): normal weapon HUD icon (170x45)
    sheet.paste(_make_hud_icon(170, 45, 0.72), (0, 0))
    # Row 1 (y=48..93): active selected weapon HUD icon (170x45, bright)
    sheet.paste(_make_hud_icon(170, 45, 1.05), (0, 48))
    # Row 2 (y=96..118): deathmsg / killfeed icon (64x22)
    sheet.paste(_make_hud_icon(64, 22, 0.95), (0, 96))

    spr_stem = f"640hud_{clean}"
    spr_path = out_d / f"{spr_stem}.spr"
    spr_res = build_spr_from_images([sheet], spr_path, spr_type=2, tex_format=1, dither=False, fixed_size=(256, 128))

    txt_path = out_d / f"weapon_{clean}.txt"
    txt_body = "\n".join([
        "10",
        f"weapon\t\t\t320 {spr_stem}\t0\t0\t170\t45",
        f"weapon_s\t\t320 {spr_stem}\t0\t48\t170\t45",
        "ammo\t\t\t320 640hud7\t24\t72\t24\t24",
        "crosshair\t\t320 crosshairs\t24\t0\t24\t24",
        "autoaim\t\t\t320 crosshairs\t0\t72\t24\t24",
        f"weapon\t\t\t640 {spr_stem}\t0\t0\t170\t45",
        f"weapon_s\t\t640 {spr_stem}\t0\t48\t170\t45",
        "ammo\t\t\t640 640hud7\t24\t72\t24\t24",
        "crosshair\t\t640 crosshairs\t24\t0\t24\t24",
        "autoaim\t\t\t640 crosshairs\t0\t72\t24\t24",
        f"// d_{clean} (killfeed): {spr_stem} 0 96 64 22",
    ]) + "\n"
    txt_path.write_bytes(txt_body.encode("utf-8"))

    preview_png = out_d / f"{spr_stem}_preview.png"
    sheet.save(preview_png)

    return {
        "spr_path": str(spr_path),
        "spr_size": spr_res["spr_size"],
        "txt_path": str(txt_path),
        "preview_png": str(preview_png),
        "weapon_name": clean,
    }
