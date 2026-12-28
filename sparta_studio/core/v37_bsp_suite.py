"""v3.7.0 BSP Map Super-Tools Core (Features #1, #2, #3, #4 — pure Python, zero GUI dependency):
  #1 Batch Map Ad Cleaner & Rebrander (`scan_maps_folder_for_ads`, `batch_clean_and_rebrand_maps`)
  #2 Visual BSP Entity X-Ray Editor (`list_bsp_entities_structured`, `patch_bsp_entities_binary`)
  #3 1-Click 2D Radar Overview Generator (`generate_bsp_overview_pack` -> overviews/<map>.bmp + .txt)
  #4 3D Interactive Spawn Editor & CSDM Exporter (`check_bsp_spawn_clearance`, `save_spawns_to_bsp_binary`, `export_csdm_spawns_cfg`, `import_csdm_spawns_cfg`)
"""

from __future__ import annotations

import bz2
import math
import shutil
import struct
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from sparta_studio.app_info import APP_VERSION, atomic_write_bytes
from sparta_studio.core.v30_bsp_studio import (
    BSP_VERSION_GOLDSRC,
    LUMP_ENTITIES,
    LUMP_FACES,
    LUMP_MODELS,
    LUMP_PLANES,
    LUMP_TEXINFO,
    NUM_LUMPS,
    BspMapData,
    extract_bsp_world_mesh,
    parse_bsp_v30,
)
from sparta_studio.core.v34_bsp_advanced import (
    CONTENTS_EMPTY,
    CONTENTS_SOLID,
    _BspHullTester,
    parse_bsp_entities,
    serialize_bsp_entities,
)
from sparta_studio.core.v36_bsp_ad_cleaner import (
    clean_and_rebrand_bsp,
    render_server_banner_image,
    scan_bsp_ads,
)


# ===========================================================================
# Feature #1: Batch Map Folder Ad Scanner & 1-Click Rebrander
# ===========================================================================

def scan_maps_folder_for_ads(
    maps_dir: str | Path,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> list[dict[str, Any]]:
    """Scan all .bsp maps in a folder and summarize third-party ads, rotating billboards, and .txt ad lines."""
    root = Path(maps_dir).resolve()
    if (root / "maps").is_dir():
        root = root / "maps"
    bsps = sorted(p for p in root.glob("*.bsp") if p.is_file())
    results: list[dict[str, Any]] = []
    total = len(bsps)
    for idx, bp in enumerate(bsps, 1):
        if progress_cb:
            progress_cb(idx, total, bp.name)
        try:
            _bsp, rep = scan_bsp_ads(bp)
            results.append({
                "bsp_path": str(bp),
                "map_name": bp.stem,
                "size_kb": round(bp.stat().st_size / 1024.0, 1),
                "total_textures": rep.total_textures,
                "ad_textures_count": len(rep.ad_textures),
                "ad_texture_names": [c.name for c in rep.ad_textures],
                "has_mirrored_backface": any(c.auto_mirror_x for c in rep.ad_textures),
                "rotating_slats_count": len(rep.rotating_ad_entity_indices),
                "ad_entities_count": len(rep.ad_entities),
                "txt_ad_lines_count": len(rep.txt_ad_lines),
                "has_ads": bool(rep.ad_textures or rep.txt_ad_lines or any(e["kind"] in ("game_text_ad", "sprite_or_model_ad") for e in rep.ad_entities)),
                "recommended_out_name": rep.recommended_out_name,
                "error": None,
            })
        except Exception as exc:
            results.append({
                "bsp_path": str(bp),
                "map_name": bp.stem,
                "size_kb": round(bp.stat().st_size / 1024.0, 1),
                "ad_textures_count": 0,
                "ad_texture_names": [],
                "has_mirrored_backface": False,
                "rotating_slats_count": 0,
                "ad_entities_count": 0,
                "txt_ad_lines_count": 0,
                "has_ads": False,
                "recommended_out_name": f"{bp.stem}_clean.bsp",
                "error": str(exc),
            })
    return results


def batch_clean_and_rebrand_maps(
    bsp_paths: list[str | Path],
    out_dir: str | Path,
    *,
    mode: str = "replace_own",  # "clean_neutral" | "replace_own"
    name_suffix: str = "_clean",
    banner_image_1: Image.Image | str | Path | None = None,
    banner_image_2: Image.Image | str | Path | None = None,
    logo_image: Image.Image | str | Path | None = None,
    banner_title: str = "",
    banner_subtitle: str = "",
    banner_title_2: str = "",
    banner_subtitle_2: str = "",
    banner_style: str = "sparta_gold",
    respect_auto_mirror: bool = True,
    remove_ad_entities: bool = True,
    remove_rotating_billboards: bool = False,
    clean_companion_txt: bool = True,
    copy_companion_res: bool = True,
    also_build_bz2_fastdl: bool = True,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Batch-clean or rebrand an entire list of .bsp maps in 1 click, with optional FastDL .bz2 mirror."""
    out_root = Path(out_dir).resolve()
    maps_out = out_root / "cstrike" / "maps"
    maps_out.mkdir(parents=True, exist_ok=True)
    fastdl_maps = out_root / "fastdl" / "maps"
    if also_build_bz2_fastdl:
        fastdl_maps.mkdir(parents=True, exist_ok=True)

    im1, im2, lg = banner_image_1, banner_image_2, logo_image
    if mode == "replace_own" and im1 is None and banner_title.strip():
        im1 = render_server_banner_image(banner_title, banner_subtitle, 512, 256, style_key=banner_style)
        if im2 is None:
            im2 = render_server_banner_image(
                banner_title_2.strip() or banner_title,
                banner_subtitle_2.strip() or banner_subtitle,
                512, 256, style_key=banner_style,
            )
        if lg is None:
            lg = render_server_banner_image(banner_title.strip().split()[0][:10], "CS 1.6", 128, 128, style_key=banner_style)

    sfx = (name_suffix or "_clean").strip()
    if sfx and not sfx.startswith("_"):
        sfx = "_" + sfx

    processed: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    total_tex_replaced = 0
    total_ents_removed = 0
    total_txt_cleaned = 0
    bz2_created = 0

    for idx, raw_p in enumerate(bsp_paths, 1):
        src_p = Path(raw_p).resolve()
        if progress_cb:
            progress_cb(idx, len(bsp_paths), src_p.name)
        try:
            stem = src_p.stem
            new_stem = stem if (not sfx or stem.lower().endswith(sfx.lower())) else f"{stem}{sfx}"
            out_bsp = maps_out / f"{new_stem}.bsp"
            res = clean_and_rebrand_bsp(
                src_p,
                out_bsp,
                mode=mode,
                banner_image_1=im1,
                banner_image_2=im2,
                logo_image=lg,
                respect_auto_mirror=respect_auto_mirror,
                remove_ad_entities=remove_ad_entities,
                remove_rotating_billboards=remove_rotating_billboards,
                clean_companion_txt=clean_companion_txt,
                custom_txt_header=f"*** {banner_title.strip()} ***" if (mode == "replace_own" and banner_title.strip()) else "",
                copy_companion_res=copy_companion_res,
                create_backup=False,
            )
            total_tex_replaced += int(res["textures_replaced"])
            total_ents_removed += int(res["entities_removed"])
            total_txt_cleaned += int(res["txt_ad_lines_removed"])

            if also_build_bz2_fastdl:
                for comp in (out_bsp, out_bsp.with_suffix(".res"), out_bsp.with_suffix(".txt")):
                    if comp.is_file():
                        bz_dst = fastdl_maps / f"{comp.name.lower()}.bz2"
                        bz_dst.write_bytes(bz2.compress(comp.read_bytes(), compresslevel=6))
                        bz2_created += 1

            processed.append({
                "src": src_p.name,
                "out": out_bsp.name,
                "textures_replaced": res["textures_replaced"],
                "entities_removed": res["entities_removed"],
                "txt_removed": res["txt_ad_lines_removed"],
                "size_kb": round(out_bsp.stat().st_size / 1024.0, 1),
            })
        except Exception as exc:
            errors.append({"src": src_p.name, "error": str(exc)})

    return {
        "out_dir": str(out_root),
        "maps_dir": str(maps_out),
        "fastdl_dir": str(fastdl_maps) if also_build_bz2_fastdl else None,
        "processed_count": len(processed),
        "errors_count": len(errors),
        "total_textures_replaced": total_tex_replaced,
        "total_entities_removed": total_ents_removed,
        "total_txt_lines_removed": total_txt_cleaned,
        "bz2_files_created": bz2_created,
        "processed": processed,
        "errors": errors,
    }


# ===========================================================================
# Feature #2: Visual BSP Entity X-Ray Editor (Zero Hammer / Zero ripent)
# ===========================================================================

def _classify_entity(cls: str) -> str:
    c = cls.lower()
    if c in ("info_player_start", "info_player_deathmatch", "info_vip_start"):
        return "Спавны"
    if c.startswith(("func_buy", "func_bomb", "func_hostage", "func_escape", "func_vip", "info_bomb", "info_map", "game_player", "player_weaponstrip", "armoury_entity")):
        return "Геймплей / Зоны"
    if c in ("ambient_generic", "env_sound", "env_sprite", "env_beam", "env_laser", "env_glow", "env_fog", "env_rain", "env_snow", "env_spark", "game_text"):
        return "Звук / Эффекты / Текст"
    if c.startswith(("light",)):
        return "Освещение"
    if c.startswith(("cycler", "hostage_entity", "monster_")):
        return "Модели / NPC"
    if c.startswith(("func_door", "func_wall", "func_illusionary", "func_breakable", "func_button", "func_rot", "func_ladder", "func_water", "func_pushable")):
        return "Браши / Двери"
    if c.startswith(("trigger_", "multi_manager")):
        return "Триггеры / Логика"
    return "Прочее"


def _compute_bmodel_centers(bsp: BspMapData) -> dict[int, tuple[float, float, float]]:
    """Compute world-space bounding-box centers for every BSP brush submodel (*0..*N)."""
    m_off, m_len = bsp.lumps[LUMP_MODELS]
    n_models = m_len // 64
    out: dict[int, tuple[float, float, float]] = {}
    raw = bsp.raw_bytes
    for mi in range(n_models):
        mnx, mny, mnz, mxx, mxy, mxz = struct.unpack_from("<6f", raw, m_off + mi * 64)
        out[mi] = ((mnx + mxx) * 0.5, (mny + mxy) * 0.5, (mnz + mxz) * 0.5)
    return out


def list_bsp_entities_structured(bsp_or_path: BspMapData | str | Path) -> list[dict[str, Any]]:
    """Return structured, editable list of every entity in LUMP_ENTITIES with 3D world position & category."""
    bsp = parse_bsp_v30(bsp_or_path, load_textures=False) if not isinstance(bsp_or_path, BspMapData) else bsp_or_path
    bm_centers = _compute_bmodel_centers(bsp)
    ents = parse_bsp_entities(bsp.entities_text)
    out: list[dict[str, Any]] = []
    for idx, pairs in enumerate(ents):
        ed = dict(pairs)
        cls = ed.get("classname", "unknown")
        origin: tuple[float, float, float] | None = None
        if "origin" in ed:
            parts = ed["origin"].split()
            if len(parts) >= 3:
                try:
                    origin = (float(parts[0]), float(parts[1]), float(parts[2]))
                except ValueError:
                    pass
        if origin is None and ed.get("model", "").startswith("*") and ed["model"][1:].isdigit():
            origin = bm_centers.get(int(ed["model"][1:]))

        summary_bits: list[str] = []
        for key in ("targetname", "target", "model", "message", "skyname", "team"):
            if ed.get(key):
                summary_bits.append(f"{key}={ed[key][:40]}")
        out.append({
            "index": idx,
            "classname": cls,
            "category": _classify_entity(cls),
            "origin": list(origin) if origin else None,
            "targetname": ed.get("targetname", ""),
            "model": ed.get("model", ""),
            "summary": " · ".join(summary_bits[:3]),
            "pairs": [[k, v] for k, v in pairs],
        })
    return out


def patch_bsp_entities_binary(
    bsp_path: str | Path,
    out_bsp_path: str | Path,
    new_entities: list[list[tuple[str, str]] | list[list[str]]],
    create_backup: bool = True,
) -> dict[str, Any]:
    """Atomically write updated LUMP_ENTITIES into a GoldSrc BSP v30 preserving all 14 other lumps bit-for-bit."""
    src_p = Path(bsp_path).resolve()
    out_p = Path(out_bsp_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    bsp = parse_bsp_v30(src_p, load_textures=False)
    old_count = len(parse_bsp_entities(bsp.entities_text))

    norm_ents: list[list[tuple[str, str]]] = [
        [(str(kv[0]), str(kv[1])) for kv in ent if len(kv) >= 2 and str(kv[0]).strip()]
        for ent in new_entities
        if ent
    ]
    ser = serialize_bsp_entities(norm_ents)
    new_lump_ent = ser if isinstance(ser, (bytes, bytearray)) else (str(ser).encode("cp1251", errors="replace") + b"\x00")

    data = bsp.raw_bytes
    out_buf = bytearray(124)
    struct.pack_into("<i", out_buf, 0, BSP_VERSION_GOLDSRC)
    for li in range(NUM_LUMPS):
        while len(out_buf) % 4 != 0:
            out_buf.append(0)
        if li == LUMP_ENTITIES:
            l_bytes = bytes(new_lump_ent)
        else:
            lo, ll = bsp.lumps[li]
            l_bytes = data[lo : lo + ll] if ll > 0 else b""
        l_off = len(out_buf)
        out_buf.extend(l_bytes)
        struct.pack_into("<2i", out_buf, 4 + li * 8, l_off, len(l_bytes))

    atomic_write_bytes(out_p, bytes(out_buf), create_backup=create_backup)
    verify = parse_bsp_v30(out_p, load_textures=False)
    return {
        "bsp_path": str(out_p),
        "old_entities_count": old_count,
        "new_entities_count": len(parse_bsp_entities(verify.entities_text)),
        "file_size_bytes": out_p.stat().st_size,
    }


# ===========================================================================
# Feature #3: 1-Click 2D Radar Overview Generator (overviews/<map>.bmp + .txt)
# ===========================================================================

def _load_font(size: int = 16) -> ImageFont.ImageFont:
    for p in (r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if Path(p).is_file():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def generate_bsp_overview_pack(
    bsp_path: str | Path,
    out_overviews_dir: str | Path,
    *,
    width: int = 1024,
    height: int = 768,
    ceiling_cut_ratio: float = 0.72,
    draw_markers: bool = True,
    extra_wad_dirs: list[Path] | None = None,
) -> dict[str, Any]:
    """
    Generate an authentic GoldSrc CS 1.6 2D radar overview:
      - `overviews/<map>.bmp` (8-bit indexed BMP with transparent green #00FF00 background!)
      - `overviews/<map>.txt` (exact GoldSrc ZOOM, ORIGIN X Y Z, ROTATED, HEIGHT calibration!)
    """
    src_p = Path(bsp_path).resolve()
    out_dir = Path(out_overviews_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    bsp = parse_bsp_v30(src_p, load_textures=True, extra_wad_dirs=extra_wad_dirs)
    wmesh = extract_bsp_world_mesh(bsp, skip_tool_textures=True)
    batches = wmesh.get("groups", [])
    if not batches:
        raise ValueError("Не удалось извлечь геометрию карты для построения 2D-радара.")

    # Gather all upward-facing / walkable & architectural world triangles
    tris_xy: list[np.ndarray] = []
    tris_z: list[np.ndarray] = []
    tris_col: list[np.ndarray] = []
    all_pts = []

    for b in batches:
        pos = b.get("positions")  # (N*3, 3) float32
        nrm = b.get("normals")
        if pos is None or len(pos) < 3:
            continue
        p3 = pos.reshape(-1, 3, 3)
        all_pts.append(pos)

        # Use authentic BSP plane normal from extract_bsp_world_mesh (GoldSrc triangle winding is CW -> cross product points inward!)
        if nrm is not None and len(nrm) == len(pos):
            nz = nrm.reshape(-1, 3, 3)[:, 0, 2]
        else:
            fn = np.cross(p3[:, 2] - p3[:, 0], p3[:, 1] - p3[:, 0])
            nz = fn[:, 2] / np.maximum(np.linalg.norm(fn, axis=1), 1e-6)
        # Keep upward-facing floors/ramps & vertical walls (skip downward-facing ceilings nz < -0.25!)
        keep = nz >= -0.25
        if not np.any(keep):
            continue
        p3 = p3[keep]
        nz_k = np.clip(nz[keep], 0.0, 1.0)
        z_mean = np.mean(p3[:, :, 2], axis=1)

        # Average texture RGB per batch for crisp readable architectural top-down palette
        ti = int(b.get("tex_idx", -1))
        if 0 <= ti < len(bsp.textures) and bsp.textures[ti].rgba is not None:
            rgb_mean = np.mean(bsp.textures[ti].rgba[..., :3].astype(np.float32), axis=(0, 1))
        else:
            rgb_mean = np.array([148.0, 142.0, 132.0], dtype=np.float32)

        # Height & slope shading for crisp 3D depth perception on 2D radar
        shade = (0.58 + 0.42 * nz_k)[:, None]
        cols = np.clip(rgb_mean[None, :] * shade, 24.0, 242.0).astype(np.uint8)
        tris_xy.append(p3[:, :, :2])
        tris_z.append(z_mean)
        tris_col.append(cols)

    pts_cat = np.concatenate(all_pts, axis=0)
    bmin = pts_cat.min(axis=0)
    bmax = pts_cat.max(axis=0)

    # Filter out high ceiling roofs above ceiling_cut_z so interior tunnels & rooms stay visible!
    xy_all = np.concatenate(tris_xy, axis=0)
    z_all = np.concatenate(tris_z, axis=0)
    col_all = np.concatenate(tris_col, axis=0)

    z_lo = float(np.percentile(z_all, 2))
    z_hi = float(np.percentile(z_all, 98))
    z_cut = z_lo + (z_hi - z_lo) * max(0.35, min(1.0, float(ceiling_cut_ratio)))
    vis_mask = z_all <= z_cut
    if np.sum(vis_mask) < 50:
        vis_mask = np.ones(len(z_all), dtype=bool)
    xy_all = xy_all[vis_mask]
    z_all = z_all[vis_mask]
    col_all = col_all[vis_mask]

    # Exact GoldSrc overview projection:
    # In GoldSrc, at ZOOM=1.0, 1024x768 covers 4096 x 3072 world units centered at ORIGIN=(ox, oy).
    min_x, max_x = float(xy_all[:, :, 0].min()), float(xy_all[:, :, 0].max())
    min_y, max_y = float(xy_all[:, :, 1].min()), float(xy_all[:, :, 1].max())
    span_x = max(256.0, max_x - min_x)
    span_y = max(256.0, max_y - min_y)
    ox = (min_x + max_x) * 0.5
    oy = (min_y + max_y) * 0.5
    oz = float(np.median(z_all))

    rotated = 1 if (span_y > span_x * 1.15) else 0
    eff_w_u = span_y if rotated else span_x
    eff_h_u = span_x if rotated else span_y
    margin = 1.10
    zoom_x = 4096.0 / (eff_w_u * margin)
    zoom_y = 3072.0 / (eff_h_u * margin)
    zoom = round(max(0.25, min(8.0, min(zoom_x, zoom_y))), 2)

    # World -> pixel transform matching GoldSrc engine overview exactly
    world_w_view = 4096.0 / zoom
    world_h_view = 3072.0 / zoom
    px_per_u_x = width / world_w_view
    px_per_u_y = height / world_h_view

    def _w2px(wx: float, wy: float) -> tuple[float, float]:
        if rotated:
            sx = (wy - oy) * px_per_u_x + width * 0.5
            sy = (wx - ox) * px_per_u_y + height * 0.5
        else:
            sx = (wx - ox) * px_per_u_x + width * 0.5
            sy = (oy - wy) * px_per_u_y + height * 0.5
        return sx, sy

    # Render painter's algorithm bottom-to-top onto GoldSrc transparent green (#00FF00) canvas!
    order = np.argsort(z_all)
    img = Image.new("RGB", (width, height), (0, 255, 0))
    draw = ImageDraw.Draw(img)

    z_span = max(1.0, float(z_all.max() - z_all.min()))
    for ti in order:
        pts_tri = xy_all[ti]
        z_norm = (float(z_all[ti]) - float(z_all.min())) / z_span
        elev_boost = 0.78 + 0.34 * z_norm
        c = col_all[ti]
        rgb = (
            min(248, max(18, int(c[0] * elev_boost))),
            min(248, max(18, int(c[1] * elev_boost))),
            min(248, max(18, int(c[2] * elev_boost))),
        )
        # Avoid exact transparent green (0, 255, 0) inside map geometry
        if rgb[1] > 235 and rgb[0] < 25 and rgb[2] < 25:
            rgb = (28, 225, 28)
        poly = [_w2px(float(pts_tri[k, 0]), float(pts_tri[k, 1])) for k in range(3)]
        draw.polygon(poly, fill=rgb, outline=(max(8, rgb[0] - 28), max(8, rgb[1] - 28), max(8, rgb[2] - 28)))

    # Draw tactical markers (T, CT, Bomb Sites A/B) from BSP entities
    markers_drawn = 0
    if draw_markers:
        ents = parse_bsp_entities(bsp.entities_text)
        bm_centers = _compute_bmodel_centers(bsp)
        t_pts: list[tuple[float, float]] = []
        ct_pts: list[tuple[float, float]] = []
        bomb_pts: list[tuple[float, float]] = []

        for pairs in ents:
            ed = dict(pairs)
            cls = ed.get("classname", "").lower()
            if cls == "info_player_deathmatch" and "origin" in ed:
                p = ed["origin"].split()
                if len(p) >= 2:
                    t_pts.append((float(p[0]), float(p[1])))
            elif cls == "info_player_start" and "origin" in ed:
                p = ed["origin"].split()
                if len(p) >= 2:
                    ct_pts.append((float(p[0]), float(p[1])))
            elif cls in ("func_bomb_target", "info_bomb_target"):
                if "origin" in ed:
                    p = ed["origin"].split()
                    if len(p) >= 2:
                        bomb_pts.append((float(p[0]), float(p[1])))
                elif ed.get("model", "").startswith("*") and ed["model"][1:].isdigit():
                    c3 = bm_centers.get(int(ed["model"][1:]))
                    if c3:
                        bomb_pts.append((c3[0], c3[1]))

        font = _load_font(16)
        def _draw_badge(wx: float, wy: float, label: str, fill_rgb: tuple[int, int, int]) -> None:
            nonlocal markers_drawn
            sx, sy = _w2px(wx, wy)
            r = 14
            draw.ellipse([sx - r, sy - r, sx + r, sy + r], fill=fill_rgb, outline=(255, 255, 255), width=2)
            bb = draw.textbbox((0, 0), label, font=font)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            draw.text((sx - tw / 2, sy - th / 2 - bb[1]), label, font=font, fill=(255, 255, 255))
            markers_drawn += 1

        if t_pts:
            _draw_badge(sum(p[0] for p in t_pts) / len(t_pts), sum(p[1] for p in t_pts) / len(t_pts), "T", (205, 48, 42))
        if ct_pts:
            _draw_badge(sum(p[0] for p in ct_pts) / len(ct_pts), sum(p[1] for p in ct_pts) / len(ct_pts), "CT", (42, 118, 224))
        for bi, bp_xy in enumerate(bomb_pts[:2]):
            _draw_badge(bp_xy[0], bp_xy[1], "A" if bi == 0 else "B", (226, 154, 24))

    # Quantize to strict 8-bit indexed BMP keeping exact #00FF00 green key for GoldSrc transparency!
    arr = np.asarray(img, dtype=np.uint8)
    is_bg = (arr[..., 0] == 0) & (arr[..., 1] == 255) & (arr[..., 2] == 0)
    q = img.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    idx_arr = np.asarray(q, dtype=np.uint8).copy()
    pal = list(q.getpalette() or [0] * 768)[:768]
    pal.extend([0] * max(0, 768 - len(pal)))
    # Reserve index 255 = exact (0, 255, 0) green key
    idx_arr[is_bg] = 255
    pal[255 * 3 : 255 * 3 + 3] = [0, 255, 0]
    bmp_im = Image.fromarray(idx_arr, mode="P")
    bmp_im.putpalette(pal[:768])

    map_name = src_p.stem
    bmp_path = out_dir / f"{map_name}.bmp"
    txt_path = out_dir / f"{map_name}.txt"
    bmp_im.save(bmp_path, format="BMP")

    # Also save an RGB preview PNG copy if caller inspects in Qt/PIL cleanly
    txt_content = (
        f"// Overview description file for {map_name}.bsp\n"
        f"// Generated by SPARTA 3D Model Studio PRO v{APP_VERSION}\n\n"
        f"global\n{{\n"
        f"\tZOOM\t{zoom:.2f}\n"
        f"\tORIGIN\t{ox:.1f}\t{oy:.1f}\t{oz:.1f}\n"
        f"\tROTATED\t{rotated}\n}}\n\n"
        f"layer\n{{\n"
        f"\tIMAGE\t\"overviews/{map_name}.bmp\"\n"
        f"\tHEIGHT\t{z_lo:.1f}\n}}\n"
    )
    txt_path.write_text(txt_content, encoding="ascii", errors="replace")

    return {
        "map_name": map_name,
        "bmp_path": str(bmp_path),
        "txt_path": str(txt_path),
        "bmp_size_bytes": bmp_path.stat().st_size,
        "width": width,
        "height": height,
        "zoom": zoom,
        "origin": [round(ox, 1), round(oy, 1), round(oz, 1)],
        "rotated": rotated,
        "height_z": round(z_lo, 1),
        "markers_drawn": markers_drawn,
        "preview_image": img,
    }


# ===========================================================================
# Feature #4: 3D Interactive Spawn Editor & CSDM (.spawns.cfg) Exporter
# ===========================================================================

def check_bsp_spawn_clearance(
    bsp: BspMapData,
    origin: tuple[float, float, float],
    existing_spawns: list[tuple[float, float, float]] | None = None,
    min_separation: float = 52.0,
) -> dict[str, Any]:
    """Validate CS 1.6 standing player hull (32x32x72) + floor solidity + overlap against BSP collision tree."""
    # Unpacking the BSP tree is the slow part: do it once per opened map, not once per spawn
    col = bsp.__dict__.get("_hull_tester")
    if col is None:
        col = bsp.__dict__["_hull_tester"] = _BspHullTester(bsp)
    x, y, z = float(origin[0]), float(origin[1]), float(origin[2])

    # Check 3x3x3 standing hull sample points ([-16..+16, -16..+16, -34..+35])
    solid_hits = 0
    for dx in (-15.0, 0.0, 15.0):
        for dy in (-15.0, 0.0, 15.0):
            for dz in (-32.0, 0.0, 34.0):
                if col.point_contents(x + dx, y + dy, z + dz) != CONTENTS_EMPTY:
                    solid_hits += 1

    # Check floor below feet (z - 37 .. z - 96)
    floor_dist = None
    for drop in range(37, 100, 3):
        if col.point_contents(x, y, z - float(drop)) == CONTENTS_SOLID:
            floor_dist = drop - 36
            break

    overlap = False
    min_dist = 9999.0
    if existing_spawns:
        for ex, ey, ez in existing_spawns:
            d = math.sqrt((x - ex) ** 2 + (y - ey) ** 2 + (z - ez) ** 2)
            if d < min_dist:
                min_dist = d
            if d < min_separation and d > 0.5:
                overlap = True

    if solid_hits > 0:
        status = "stuck_wall"
        msg = f"Застревание в стене/полу ({solid_hits}/27 точек в твёрдом теле!)"
    elif floor_dist is None:
        status = "floating"
        msg = "Нет пола под ногами (висит высоко в воздухе!)"
    elif overlap:
        status = "overlap"
        msg = f"Слишком близко к другому спавну ({min_dist:.0f}u < {min_separation:.0f}u)!"
    else:
        status = "ok"
        msg = f"Свободно (пол на -{floor_dist}u, ближайший спавн {min_dist:.0f}u)"

    return {
        "ok": status == "ok",
        "status": status,
        "message": msg,
        "solid_hits": solid_hits,
        "floor_gap": floor_dist,
        "nearest_spawn_dist": round(min_dist, 1) if min_dist < 9990 else None,
    }


def list_bsp_spawns_detailed(bsp_or_path: BspMapData | str | Path) -> list[dict[str, Any]]:
    """Extract all T (info_player_deathmatch) and CT (info_player_start) spawns with clearance check."""
    bsp = parse_bsp_v30(bsp_or_path, load_textures=False) if not isinstance(bsp_or_path, BspMapData) else bsp_or_path
    ents = parse_bsp_entities(bsp.entities_text)
    spawns: list[dict[str, Any]] = []
    coords: list[tuple[float, float, float]] = []
    for idx, pairs in enumerate(ents):
        ed = dict(pairs)
        cls = ed.get("classname", "").lower()
        if cls not in ("info_player_start", "info_player_deathmatch"):
            continue
        parts = ed.get("origin", "0 0 0").split()
        if len(parts) < 3:
            continue
        ox, oy, oz = float(parts[0]), float(parts[1]), float(parts[2])
        yaw = 0.0
        if "angle" in ed:
            try:
                yaw = float(ed["angle"].split()[0])
            except ValueError:
                pass
        elif "angles" in ed:
            ap = ed["angles"].split()
            if len(ap) >= 2:
                try:
                    yaw = float(ap[1])
                except ValueError:
                    pass
        coords.append((ox, oy, oz))
        spawns.append({
            "ent_index": idx,
            "team": "CT" if cls == "info_player_start" else "T",
            "classname": cls,
            "origin": [round(ox, 1), round(oy, 1), round(oz, 1)],
            "yaw": round(yaw, 1),
        })

    for i, sp in enumerate(spawns):
        others = [c for j, c in enumerate(coords) if j != i]
        sp["clearance"] = check_bsp_spawn_clearance(bsp, tuple(sp["origin"]), existing_spawns=others)  # type: ignore[arg-type]
    return spawns


def save_spawns_to_bsp_binary(
    bsp_path: str | Path,
    out_bsp_path: str | Path,
    spawns: list[dict[str, Any]],
    create_backup: bool = True,
) -> dict[str, Any]:
    """Replace all info_player_start / info_player_deathmatch in LUMP_ENTITIES with the edited spawns list."""
    bsp = parse_bsp_v30(bsp_path, load_textures=False)
    ents = parse_bsp_entities(bsp.entities_text)
    kept = [
        pairs for pairs in ents
        if dict(pairs).get("classname", "").lower() not in ("info_player_start", "info_player_deathmatch")
    ]
    t_cnt = 0
    ct_cnt = 0
    for sp in spawns:
        team = str(sp.get("team", "CT")).upper()
        cls = "info_player_deathmatch" if team == "T" else "info_player_start"
        if team == "T":
            t_cnt += 1
        else:
            ct_cnt += 1
        ox, oy, oz = sp["origin"]
        yaw = float(sp.get("yaw", 0.0))
        kept.append([
            ("classname", cls),
            ("origin", f"{ox:.1f} {oy:.1f} {oz:.1f}"),
            ("angles", f"0 {yaw:.1f} 0"),
        ])

    res = patch_bsp_entities_binary(bsp_path, out_bsp_path, kept, create_backup=create_backup)
    res["t_count"] = t_cnt
    res["ct_count"] = ct_cnt
    res["total_spawns"] = t_cnt + ct_cnt
    return res


def export_csdm_spawns_cfg(spawns: list[dict[str, Any]], out_cfg_path: str | Path) -> dict[str, Any]:
    """Export spawns in authentic AMXX CSDM DeathMatch format: `x y z pitch yaw roll team v_x v_y v_z`."""
    out_p = Path(out_cfg_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for sp in spawns:
        ox, oy, oz = sp["origin"]
        yaw = int(round(float(sp.get("yaw", 0.0))))
        # CSDM team: 0 = FFA/any, 1 = T, 2 = CT
        t_raw = str(sp.get("team", "0")).upper()
        team_num = 1 if t_raw == "T" else (2 if t_raw == "CT" else 0)
        lines.append(f"{int(round(ox))} {int(round(oy))} {int(round(oz))} 0 {yaw} 0 {team_num} 0 {yaw} 0")
    out_p.write_text("\n".join(lines) + "\n", encoding="ascii")
    return {"cfg_path": str(out_p), "spawns_written": len(lines)}


def import_csdm_spawns_cfg(cfg_path: str | Path) -> list[dict[str, Any]]:
    """Parse an existing CSDM *.spawns.cfg file back into editable spawn dicts."""
    p = Path(cfg_path).resolve()
    spawns: list[dict[str, Any]] = []
    for raw in p.read_text("ascii", errors="ignore").splitlines():
        s = raw.strip()
        if not s or s.startswith(("/", ";", "#")):
            continue
        parts = s.split()
        if len(parts) < 3:
            continue
        try:
            ox, oy, oz = float(parts[0]), float(parts[1]), float(parts[2])
            yaw = float(parts[4]) if len(parts) >= 5 else 0.0
            team_num = int(parts[6]) if len(parts) >= 7 else 0
            team = "T" if team_num == 1 else ("CT" if team_num == 2 else "T")
            spawns.append({"team": team, "origin": [ox, oy, oz], "yaw": yaw})
        except ValueError:
            continue
    return spawns
