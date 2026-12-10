"""GoldSrc Texture Pipeline: 256-Color Palette Converter (with Gradient/Dither Preview), *T.mdl Repair/Split/Embed, and WAD3 Manager."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageEnhance

from sparta_studio.app_info import STUDIO_NF_MASKED, atomic_write_bytes
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl, patch_mdl_binary

# 4x4 Ordered Bayer matrix normalized to [-0.5, +0.5]
_BAYER_4X4 = (
    np.array(
        [
            [0, 8, 2, 10],
            [12, 4, 14, 6],
            [3, 11, 1, 9],
            [15, 7, 13, 5],
        ],
        dtype=np.float32,
    )
    / 16.0
    - 0.5
)


# ---------------------------------------------------------------------------
# 1. GoldSrc 256-Color Palette Converter + Gradient & Dithering Preview
# ---------------------------------------------------------------------------

def _apply_bayer_dither(rgb_u8: np.ndarray, strength: float = 14.0) -> np.ndarray:
    h, w, _ = rgb_u8.shape
    tile = np.tile(_BAYER_4X4, (h // 4 + 1, w // 4 + 1))[:h, :w, None]
    out = rgb_u8.astype(np.float32) + tile * strength
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def _render_palette_swatch(palette: bytes, cell_px: int = 12) -> Image.Image:
    """Render a 16x16 grid swatch of all 256 palette entries for visual inspection."""
    pal = np.frombuffer(palette[:768], dtype=np.uint8).reshape(256, 3)
    grid = np.zeros((16 * cell_px, 16 * cell_px, 3), dtype=np.uint8)
    for i in range(256):
        r, c = divmod(i, 16)
        grid[r * cell_px : (r + 1) * cell_px, c * cell_px : (c + 1) * cell_px] = pal[i]
    return Image.fromarray(grid, mode="RGB")


def _render_gradient_preview(palette: bytes, dither: str, width: int = 256, height: int = 44) -> Image.Image:
    """Build a smooth multi-hue + luminance gradient mapped onto the 256-color palette to expose banding."""
    xs = np.linspace(0.0, 1.0, width, dtype=np.float32)
    top_h = height // 2
    bot_h = height - top_h
    # Top half: grayscale ramp 0..255; Bottom half: warm-to-cool color ramp
    gray = np.clip(np.round(xs * 255.0), 0, 255).astype(np.uint8)
    top = np.repeat(gray[None, :, None], top_h, axis=0)
    top = np.repeat(top, 3, axis=2)

    r = np.clip(np.round(255.0 * np.clip(1.5 - np.abs(xs * 3.0 - 0.5), 0.0, 1.0)), 0, 255).astype(np.uint8)
    g = np.clip(np.round(255.0 * np.clip(1.5 - np.abs(xs * 3.0 - 1.5), 0.0, 1.0)), 0, 255).astype(np.uint8)
    b = np.clip(np.round(255.0 * np.clip(1.5 - np.abs(xs * 3.0 - 2.5), 0.0, 1.0)), 0, 255).astype(np.uint8)
    bot = np.repeat(np.stack([r, g, b], axis=-1)[None, :, :], bot_h, axis=0)
    grad_rgb = np.vstack([top, bot])

    if dither == "bayer4":
        grad_rgb = _apply_bayer_dither(grad_rgb, strength=18.0)

    pal_img = Image.new("P", (1, 1))
    pal_list = list(palette[:768])
    if len(pal_list) < 768:
        pal_list.extend([0] * (768 - len(pal_list)))
    pal_img.putpalette(pal_list)
    dflag = Image.Dither.FLOYDSTEINBERG if dither == "floyd" else Image.Dither.NONE
    mapped = Image.fromarray(grad_rgb, mode="RGB").quantize(palette=pal_img, dither=dflag)
    return mapped.convert("RGB")


def quantize_goldsrc_detailed(
    src_image: Image.Image | str | Path,
    method: str = "mediancut",       # "mediancut" | "octree" | "maxcoverage"
    dither: str = "none",            # "none" | "floyd" | "bayer4"
    masked: bool = False,
    brightness: float = 1.0,
    contrast: float = 1.0,
    align8: bool = True,
    max_dim: int = 512,
    target_size: tuple[int, int] | None = None,
) -> dict[str, Any]:
    """
    Convert any BMP/TGA/PNG/JPEG image to a strict 256-color GoldSrc indexed texture
    with palette grid preview, gradient banding preview, and PSNR/MAE quality metrics.
    """
    if isinstance(src_image, (str, Path)):
        with Image.open(src_image) as im_f:
            rgba_im = im_f.convert("RGBA")
    else:
        rgba_im = src_image.convert("RGBA")

    w, h = rgba_im.size
    if target_size is not None:
        nw, nh = max(8, int(target_size[0])), max(8, int(target_size[1]))
    else:
        scale = min(float(max_dim) / max(1, w), float(max_dim) / max(1, h), 1.0)
        nw = max(8, int(round(w * scale)))
        nh = max(8, int(round(h * scale)))
        if align8:
            nw = max(8, min(max_dim, int(round(nw / 8.0)) * 8))
            nh = max(8, min(max_dim, int(round(nh / 8.0)) * 8))

    if (nw, nh) != (w, h):
        rgba_im = rgba_im.resize((nw, nh), Image.Resampling.LANCZOS)

    rgb_im = rgba_im.convert("RGB")
    if abs(brightness - 1.0) > 1e-3:
        rgb_im = ImageEnhance.Brightness(rgb_im).enhance(brightness)
    if abs(contrast - 1.0) > 1e-3:
        rgb_im = ImageEnhance.Contrast(rgb_im).enhance(contrast)

    orig_rgb_u8 = np.asarray(rgb_im, dtype=np.uint8)
    alpha_u8 = np.asarray(rgba_im.split()[3], dtype=np.uint8)
    # Detect explicit blue key RGB(0,0,255) or alpha < 128 when masked=True
    blue_key = (orig_rgb_u8[..., 0] < 12) & (orig_rgb_u8[..., 1] < 12) & (orig_rgb_u8[..., 2] > 240)
    mask_bool = (alpha_u8 < 128) | blue_key if masked else np.zeros((nh, nw), dtype=bool)

    work_rgb = _apply_bayer_dither(orig_rgb_u8, strength=14.0) if dither == "bayer4" else orig_rgb_u8
    work_pil = Image.fromarray(work_rgb, mode="RGB")

    q_methods = {
        "mediancut": Image.Quantize.MEDIANCUT,
        "octree": Image.Quantize.FASTOCTREE,
        "maxcoverage": Image.Quantize.MAXCOVERAGE,
    }
    q_m = q_methods.get(method, Image.Quantize.MEDIANCUT)
    dflag = Image.Dither.FLOYDSTEINBERG if dither == "floyd" else Image.Dither.NONE

    n_colors = 255 if masked else 256
    q = work_pil.quantize(colors=n_colors, method=q_m, dither=dflag)
    idx_arr = np.asarray(q, dtype=np.uint8).copy()
    pal = list(q.getpalette() or [0] * 768)[:768]
    if len(pal) < 768:
        pal.extend([0] * (768 - len(pal)))

    if masked:
        idx_arr[mask_bool] = 255
        pal[255 * 3 : 255 * 3 + 3] = [0, 0, 255]

    pal_bytes = bytes(pal[:768])
    idx_bytes = idx_arr.tobytes()

    q_pil = Image.fromarray(idx_arr, mode="P")
    q_pil.putpalette(pal[:768])
    q_rgb_pil = q_pil.convert("RGB")
    q_rgb_u8 = np.asarray(q_rgb_pil, dtype=np.uint8)

    # Compute PSNR & MAE over opaque pixels
    valid_mask = ~mask_bool if masked and np.any(~mask_bool) else np.ones((nh, nw), dtype=bool)
    diff = orig_rgb_u8[valid_mask].astype(np.float64) - q_rgb_u8[valid_mask].astype(np.float64)
    mse = float(np.mean(diff * diff)) if diff.size else 0.0
    mae = float(np.mean(np.abs(diff))) if diff.size else 0.0
    psnr = 99.0 if mse < 1e-6 else round(10.0 * math.log10((255.0 * 255.0) / mse), 2)

    return {
        "width": nw,
        "height": nh,
        "indices": idx_bytes,
        "palette": pal_bytes,
        "pil_indexed": q_pil,
        "pil_before": rgb_im,
        "pil_after": q_rgb_pil,
        "pil_palette": _render_palette_swatch(pal_bytes, cell_px=12),
        "pil_gradient": _render_gradient_preview(pal_bytes, dither=dither),
        "psnr_db": psnr,
        "mae": round(mae, 2),
        "unique_colors": int(len(np.unique(idx_arr))),
        "masked": masked,
    }


def save_goldsrc_8bit_bmp(quant_res: dict[str, Any], out_bmp_path: str | Path) -> Path:
    """Save quantized 8-bit indexed GoldSrc BMP cleanly."""
    out = Path(out_bmp_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    quant_res["pil_indexed"].save(out, format="BMP")
    return out


# ---------------------------------------------------------------------------
# 2. External *T.mdl Repair, Split, and Embed Utilities
# ---------------------------------------------------------------------------

def inspect_t_mdl_status(mdl_path: str | Path) -> dict[str, Any]:
    """Diagnose main .mdl + external *T.mdl texture linkage and detect missing/corrupt *T.mdl."""
    src = Path(mdl_path).resolve()
    raw = src.read_bytes()
    if len(raw) < 244 or raw[:4] != b"IDST" or struct.unpack_from("<i", raw, 4)[0] != 10:
        return {"ok": False, "status": "Не является GoldSrc MDL v10."}

    numtex, texidx, texdata, numskinref, numskinfam, skinidx = struct.unpack_from("<6i", raw, 180)
    t_cand = None
    for ch in ("T", "t"):
        c = src.with_name(src.stem + ch + src.suffix)
        if c.is_file():
            t_cand = c
            break

    if numtex > 0:
        return {
            "ok": True,
            "mode": "embedded",
            "numtextures": numtex,
            "numskinfamilies": numskinfam,
            "t_mdl_exists": t_cand is not None,
            "t_mdl_path": str(t_cand) if t_cand else None,
            "summary": f"Текстуры вшиты внутрь ({numtex} шт., SkinFamilies: {numskinfam}). Внешний *T.mdl не требуется.",
        }

    if t_cand is None:
        return {
            "ok": False,
            "mode": "broken_missing_t",
            "numtextures": 0,
            "t_mdl_exists": False,
            "t_mdl_path": None,
            "summary": f"ОШИБКА: модель ссылается на внешний {src.stem}T.mdl, но файл не найден рядом! Модель в CS 1.6 будет белой/не загрузится.",
        }

    traw = t_cand.read_bytes()
    if len(traw) < 244 or traw[:4] != b"IDST":
        return {
            "ok": False,
            "mode": "broken_corrupt_t",
            "t_mdl_exists": True,
            "t_mdl_path": str(t_cand),
            "summary": f"ОШИБКА: внешний {t_cand.name} повреждён (неверный заголовок IDST).",
        }
    t_numtex, _, _, t_skinref, t_skinfam, _ = struct.unpack_from("<6i", traw, 180)
    return {
        "ok": t_numtex > 0,
        "mode": "external_t",
        "numtextures": t_numtex,
        "numskinfamilies": t_skinfam,
        "t_mdl_exists": True,
        "t_mdl_path": str(t_cand),
        "summary": f"Внешние текстуры в {t_cand.name} ({t_numtex} шт., SkinFamilies: {t_skinfam}). Можно безопасно вшить внутрь одного .mdl.",
    }


def _align4(buf: bytearray) -> int:
    rem = len(buf) & 3
    if rem:
        buf.extend(b"\x00" * (4 - rem))
    return len(buf)


def embed_t_mdl_into_main(mdl_path: str | Path, out_mdl_path: str | Path, explicit_t_mdl: str | Path | None = None) -> dict[str, Any]:
    """
    Repair / merge external *T.mdl textures directly into the main .mdl binary so the model
    becomes a single self-contained CS 1.6 MDL without needing *T.mdl on FastDL!
    """
    src = Path(mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    mdl = parse_mdl(src, decode_animations=False)
    t_path = Path(explicit_t_mdl).resolve() if explicit_t_mdl else mdl.t_mdl_path
    if not t_path or not t_path.is_file():
        if mdl.textures and not mdl.t_mdl_path:
            atomic_write_bytes(out_p, src.read_bytes(), create_backup=False)
            return {"mdl_path": str(out_p), "textures": len(mdl.textures), "note": "Текстуры уже были вшиты в основную модель."}
        raise FileNotFoundError(f"Внешний файл текстур {src.stem}T.mdl не найден.")

    t_mdl = parse_mdl(t_path, decode_animations=False)
    textures = t_mdl.textures if t_mdl.textures else mdl.textures
    skinfamilies = t_mdl.skinfamilies if t_mdl.skinfamilies else mdl.skinfamilies
    if not textures:
        raise ValueError(f"В файле {t_path.name} нет текстур.")

    base = bytearray(src.read_bytes())
    tex_table_off = _align4(base)
    base.extend(b"\x00" * (len(textures) * 80))

    n_ref = len(skinfamilies[0]) if skinfamilies else len(textures)
    skin_off = _align4(base)
    for row in (skinfamilies or [list(range(len(textures)))]):
        for val in row[:n_ref]:
            base.extend(struct.pack("<H", int(val)))

    tex_data_off = _align4(base)
    for i, tex in enumerate(textures):
        pix_off = _align4(base)
        base.extend(tex.indices)
        base.extend(tex.palette)
        nm = tex.name.encode("latin-1", errors="ignore")[:63]
        nm_p = nm + b"\x00" * (64 - len(nm))
        struct.pack_into("<64s4i", base, tex_table_off + i * 80, nm_p, int(tex.flags), int(tex.width), int(tex.height), pix_off)

    struct.pack_into("<3i", base, 180, len(textures), tex_table_off, tex_data_off)
    struct.pack_into("<3i", base, 192, n_ref, max(1, len(skinfamilies)), skin_off)
    struct.pack_into("<i", base, 72, len(base))
    atomic_write_bytes(out_p, bytes(base), create_backup=False)
    return {"mdl_path": str(out_p), "textures": len(textures), "size": out_p.stat().st_size, "note": f"Вшито {len(textures)} текстур из {t_path.name} в {out_p.name}."}


def split_mdl_to_t_mdl(mdl_path: str | Path, out_main_path: str | Path) -> dict[str, Any]:
    """
    Split embedded textures from a GoldSrc MDL into a valid external <name>T.mdl + light main <name>.mdl
    (e.g., for models sharing textures or WAD-style texture replacement).
    """
    src = Path(mdl_path).resolve()
    out_main = Path(out_main_path).resolve()
    out_t = out_main.with_name(out_main.stem + "T" + out_main.suffix)
    mdl = parse_mdl(src, decode_animations=False)
    if not mdl.textures:
        raise ValueError("В исходной модели нет текстур для выноса в *T.mdl.")

    # 1. Build standalone valid GoldSrc *T.mdl header (244 bytes) + texture headers + skinfamilies + pixel/palette data
    t_buf = bytearray(244)
    t_buf[0:4] = b"IDST"
    struct.pack_into("<i", t_buf, 4, 10)
    tn = out_t.name.encode("latin-1", errors="ignore")[:63]
    t_buf[8 : 8 + len(tn)] = tn

    tex_table_off = _align4(t_buf)
    t_buf.extend(b"\x00" * (len(mdl.textures) * 80))

    skinfam = mdl.skinfamilies or [list(range(len(mdl.textures)))]
    n_ref = len(skinfam[0])
    skin_off = _align4(t_buf)
    for row in skinfam:
        for val in row[:n_ref]:
            t_buf.extend(struct.pack("<H", int(val)))

    tex_data_off = _align4(t_buf)
    for i, tex in enumerate(mdl.textures):
        pix_off = _align4(t_buf)
        t_buf.extend(tex.indices)
        t_buf.extend(tex.palette)
        nm = tex.name.encode("latin-1", errors="ignore")[:63]
        nm_p = nm + b"\x00" * (64 - len(nm))
        struct.pack_into("<64s4i", t_buf, tex_table_off + i * 80, nm_p, int(tex.flags), int(tex.width), int(tex.height), pix_off)

    struct.pack_into("<3i", t_buf, 180, len(mdl.textures), tex_table_off, tex_data_off)
    struct.pack_into("<3i", t_buf, 192, n_ref, len(skinfam), skin_off)
    struct.pack_into("<i", t_buf, 72, len(t_buf))
    atomic_write_bytes(out_t, bytes(t_buf), create_backup=False)

    # 2. Strip texture pointers on main .mdl (truncate trailing texture data if textures sat at end of file)
    m_buf = bytearray(src.read_bytes())
    orig_tex_idx, orig_tex_data = struct.unpack_from("<2i", m_buf, 184)
    # Only truncate if all bodyparts/animations/bones live strictly before orig_tex_idx
    bp_idx = struct.unpack_from("<i", m_buf, 208)[0]
    seq_idx = struct.unpack_from("<i", m_buf, 168)[0]
    if orig_tex_idx > max(244, bp_idx, seq_idx) and orig_tex_data >= orig_tex_idx:
        # Safe truncation only when no pointers point past orig_tex_idx
        if orig_tex_idx < len(m_buf):
            del m_buf[orig_tex_idx:]
    struct.pack_into("<6i", m_buf, 180, 0, 0, 0, 0, 0, 0)
    struct.pack_into("<i", m_buf, 72, len(m_buf))
    mn = out_main.name.encode("latin-1", errors="ignore")[:63]
    m_buf[8:72] = mn + b"\x00" * (64 - len(mn))
    atomic_write_bytes(out_main, bytes(m_buf), create_backup=False)

    return {
        "main_mdl": str(out_main),
        "t_mdl": str(out_t),
        "main_size": out_main.stat().st_size,
        "t_size": out_t.stat().st_size,
        "textures": len(mdl.textures),
    }


# ---------------------------------------------------------------------------
# 3. Native GoldSrc WAD3 Manager (Read / Preview / Extract / Build / Bind to MDL)
# ---------------------------------------------------------------------------

WAD3_TYPE_QPIC = 0x42    # 66: simple 2D picture (HUD/decals)
WAD3_TYPE_MIPTEX = 0x43  # 67: standard GoldSrc mipmapped texture (4 mips + 256-color palette)


@dataclass
class Wad3Entry:
    name: str
    lump_type: int
    width: int
    height: int
    indices: bytes
    palette: bytes
    disk_size: int = 0

    @property
    def is_masked(self) -> bool:
        return self.name.startswith("{")

    @property
    def type_label(self) -> str:
        if self.lump_type == WAD3_TYPE_MIPTEX:
            return "MIPTEX"
        if self.lump_type == WAD3_TYPE_QPIC:
            return "QPIC"
        return f"0x{self.lump_type:02X}"

    def to_rgba_array(self) -> np.ndarray:
        idx = np.frombuffer(self.indices, dtype=np.uint8).reshape((self.height, self.width))
        pal = np.frombuffer(self.palette[:768], dtype=np.uint8).reshape((256, 3))
        rgb = pal[idx]
        alpha = np.full((self.height, self.width, 1), 255, dtype=np.uint8)
        if self.is_masked:
            alpha[idx == 255] = 0
        return np.concatenate([rgb, alpha], axis=2)

    def to_pil_indexed(self) -> Image.Image:
        idx = np.frombuffer(self.indices, dtype=np.uint8).reshape((self.height, self.width))
        im = Image.fromarray(idx, mode="P")
        im.putpalette(list(self.palette[:768]))
        return im


def parse_wad3(wad_path: str | Path) -> list[Wad3Entry]:
    """Safely parse any GoldSrc / CS 1.6 WAD3 (.wad) file into Wad3Entry textures."""
    p = Path(wad_path).resolve()
    data = p.read_bytes()
    n_data = len(data)
    if n_data < 12:
        raise ValueError("Файл слишком мал для заголовка WAD3.")
    ident, num_lumps, dir_off = struct.unpack_from("<4s2i", data, 0)
    if ident != b"WAD3":
        if ident == b"WAD2":
            raise ValueError("Обнаружен Quake WAD2 — для Counter-Strike 1.6 требуется формат GoldSrc WAD3.")
        raise ValueError(f"Неверная сигнатура WAD: {ident!r} (требуется b'WAD3').")
    if num_lumps < 0 or num_lumps > 16384 or dir_off < 12 or dir_off + num_lumps * 32 > n_data:
        raise ValueError("Повреждённый каталог WAD3.")

    entries: list[Wad3Entry] = []
    for i in range(num_lumps):
        off = dir_off + i * 32
        filepos, disksize, _uncomp_sz, ltype, comp, _pad, raw_name = struct.unpack_from("<3i2b2s16s", data, off)
        if comp != 0 or filepos < 0 or filepos + disksize > n_data:
            continue
        name = raw_name.split(b"\x00", 1)[0].decode("cp1251", errors="replace").strip() or f"tex_{i}"

        if ltype == WAD3_TYPE_MIPTEX and disksize >= 40:
            _mname, w, h, m0, m1, m2, m3 = struct.unpack_from("<16s6i", data, filepos)
            if not (1 <= w <= 2048 and 1 <= h <= 2048):
                continue
            pix_n = w * h
            pix_start = filepos + m0
            if pix_start + pix_n > filepos + disksize:
                continue
            indices = data[pix_start : pix_start + pix_n]
            # Palette sits immediately after mip3 (+ 2-byte uint16 color count == 256)
            mip3_sz = max(1, (w // 8)) * max(1, (h // 8))
            pal_cnt_off = filepos + m3 + mip3_sz
            if pal_cnt_off + 2 + 768 <= filepos + disksize:
                palette = data[pal_cnt_off + 2 : pal_cnt_off + 2 + 768]
            elif filepos + disksize >= 770:
                palette = data[filepos + disksize - 770 : filepos + disksize - 2]
            else:
                palette = bytes(768)
            entries.append(Wad3Entry(name=name, lump_type=ltype, width=w, height=h, indices=indices, palette=palette, disk_size=disksize))

        elif ltype == WAD3_TYPE_QPIC and disksize >= 12:
            w, h = struct.unpack_from("<2i", data, filepos)
            if not (1 <= w <= 2048 and 1 <= h <= 2048):
                continue
            pix_n = w * h
            pix_start = filepos + 8
            pal_off = pix_start + pix_n + 2
            if pal_off + 768 <= filepos + disksize:
                indices = data[pix_start : pix_start + pix_n]
                palette = data[pal_off : pal_off + 768]
                entries.append(Wad3Entry(name=name, lump_type=ltype, width=w, height=h, indices=indices, palette=palette, disk_size=disksize))

    return entries


def extract_wad3_textures(
    wad_path: str | Path,
    out_dir: str | Path,
    fmt: str = "bmp",                  # "bmp" (8-bit GoldSrc) | "png" (RGBA) | "tga"
    selected_names: set[str] | None = None,
) -> list[str]:
    """Extract textures from a WAD3 archive into 8-bit GoldSrc BMP, PNG, or TGA."""
    entries = parse_wad3(wad_path)
    dst = Path(out_dir).resolve()
    dst.mkdir(parents=True, exist_ok=True)
    exported: list[str] = []
    sel_low = {n.lower() for n in selected_names} if selected_names else None
    fmt_low = fmt.lower().lstrip(".")

    for e in entries:
        if sel_low is not None and e.name.lower() not in sel_low:
            continue
        safe = "".join(c if c not in '<>:"/\\|?*' else "_" for c in e.name).strip() or "tex"
        out_f = dst / f"{safe}.{fmt_low}"
        if fmt_low == "bmp":
            e.to_pil_indexed().save(out_f, format="BMP")
        elif fmt_low == "tga":
            Image.fromarray(e.to_rgba_array(), mode="RGBA").save(out_f, format="TGA")
        else:
            Image.fromarray(e.to_rgba_array(), mode="RGBA").save(out_f, format="PNG")
        exported.append(str(out_f))
    return exported


def image_to_wad3_entry(
    img_path: str | Path,
    name: str | None = None,
    dither: str = "none",
    method: str = "mediancut",
    max_dim: int = 512,
) -> Wad3Entry:
    """Quantize any PNG/BMP/TGA/JPEG into a 16-px aligned GoldSrc WAD3 MIPTEX entry."""
    p = Path(img_path).resolve()
    tex_name = (name or p.stem)[:15]
    is_masked = tex_name.startswith("{")
    with Image.open(p) as im_f:
        w, h = im_f.size
        scale = min(float(max_dim) / max(1, w), float(max_dim) / max(1, h), 1.0)
        # WAD3 MIPTEX dimensions MUST be multiples of 16 for exact 4 mip levels (w/8, h/8)
        nw = max(16, min(max_dim, int(round((w * scale) / 16.0)) * 16))
        nh = max(16, min(max_dim, int(round((h * scale) / 16.0)) * 16))
        q = quantize_goldsrc_detailed(im_f, method=method, dither=dither, masked=is_masked, target_size=(nw, nh))
    return Wad3Entry(
        name=tex_name,
        lump_type=WAD3_TYPE_MIPTEX,
        width=q["width"],
        height=q["height"],
        indices=q["indices"],
        palette=q["palette"],
    )


def build_wad3(entries: list[Wad3Entry], out_wad_path: str | Path) -> dict[str, Any]:
    """Assemble a valid GoldSrc WAD3 (.wad) file with 4 mipmaps + 256-color palette per texture."""
    out = Path(out_wad_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    buf = bytearray(12)  # header placeholder
    dir_entries: list[tuple[int, int, int, int, bytes]] = []

    for e in entries:
        lump_start = _align4(buf)
        # Ensure width/height are multiples of 16 for clean mipmaps
        w, h = e.width, e.height
        pil_p = e.to_pil_indexed()
        if w % 16 != 0 or h % 16 != 0:
            nw = max(16, ((w + 15) // 16) * 16)
            nh = max(16, ((h + 15) // 16) * 16)
            pil_p = pil_p.resize((nw, nh), Image.Resampling.NEAREST)
            w, h = nw, nh

        pal_img = Image.new("P", (1, 1))
        pal_list = list(e.palette[:768])
        pal_img.putpalette(pal_list)

        mip0 = np.asarray(pil_p, dtype=np.uint8).tobytes()
        rgb_src = pil_p.convert("RGB")
        mips = [mip0]
        for div in (2, 4, 8):
            mw, mh = max(1, w // div), max(1, h // div)
            if e.is_masked:
                sub = pil_p.resize((mw, mh), Image.Resampling.NEAREST)
            else:
                sub = rgb_src.resize((mw, mh), Image.Resampling.BILINEAR).quantize(palette=pal_img, dither=Image.Dither.NONE)
            mips.append(np.asarray(sub, dtype=np.uint8).tobytes())

        off0 = 40
        off1 = off0 + len(mips[0])
        off2 = off1 + len(mips[1])
        off3 = off2 + len(mips[2])

        nm_b = e.name.encode("latin-1", errors="ignore")[:15]
        nm_16 = nm_b + b"\x00" * (16 - len(nm_b))
        buf.extend(struct.pack("<16s6i", nm_16, w, h, off0, off1, off2, off3))
        for m in mips:
            buf.extend(m)
        buf.extend(struct.pack("<H", 256))
        buf.extend(e.palette[:768])
        buf.extend(b"\x00\x00")  # standard 2-byte GoldSrc padding

        lump_size = len(buf) - lump_start
        dir_entries.append((lump_start, lump_size, lump_size, WAD3_TYPE_MIPTEX, nm_16))

    dir_off = _align4(buf)
    for fpos, dsz, usz, ltype, nm_16 in dir_entries:
        buf.extend(struct.pack("<3i2b2s16s", fpos, dsz, usz, ltype, 0, b"\x00\x00", nm_16))

    buf[0:4] = b"WAD3"
    struct.pack_into("<2i", buf, 4, len(dir_entries), dir_off)
    atomic_write_bytes(out, bytes(buf), create_backup=False)
    return {"wad_path": str(out), "count": len(dir_entries), "size": out.stat().st_size}


def apply_wad_entry_to_mdl(
    mdl_path: str | Path,
    out_mdl_path: str | Path,
    tex_index: int,
    entry: Wad3Entry,
    dither: str = "none",
) -> dict[str, Any]:
    """Bind a texture directly from a WAD3 archive onto a texture slot of the active GoldSrc MDL."""
    src = Path(mdl_path).resolve()
    out_p = Path(out_mdl_path).resolve()
    mdl = parse_mdl(src, decode_animations=False)
    if not (0 <= tex_index < len(mdl.textures)):
        raise IndexError("Неверный индекс текстуры модели.")
    target_tex = mdl.textures[tex_index]
    is_masked = target_tex.is_masked or entry.is_masked

    if (entry.width, entry.height) == (target_tex.width, target_tex.height) and not (is_masked and not entry.is_masked):
        idx_b, pal_b = entry.indices, entry.palette
    else:
        im_rgba = Image.fromarray(entry.to_rgba_array(), mode="RGBA")
        q = quantize_goldsrc_detailed(
            im_rgba,
            dither=dither,
            masked=is_masked,
            target_size=(target_tex.width, target_tex.height),
        )
        idx_b, pal_b = q["indices"], q["palette"]

    new_flags = target_tex.flags | (STUDIO_NF_MASKED if is_masked else 0)
    patch_mdl_binary(mdl, out_p, {tex_index: {"indices": idx_b, "palette": pal_b, "flags": new_flags}}, create_backup=False)
    return {
        "mdl_path": str(out_p),
        "tex_index": tex_index,
        "tex_name": target_tex.name,
        "wad_texture": entry.name,
        "size": f"{target_tex.width}x{target_tex.height}",
    }
