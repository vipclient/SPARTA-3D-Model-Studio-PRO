"""Texture & UV Studio: Resize, Quantization Diff, UV Islands, Auto-Unwrap, Packing, Dedup & Unused Cleanup (Section 10)."""

from __future__ import annotations

import hashlib
import io
import math
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from sparta_studio.core.mdl_v10 import MdlModel, MdlTexture
from sparta_studio.core.smd_qc import SmdData, SmdTriangle, SmdVertex, compile_qc, decompile_mdl, extract_texrendermode_flags, parse_qc_reference_smds, parse_smd, sanitize_qc_for_goldsrc, write_smd
from sparta_studio.core.team_recolor import quantize_to_goldsrc


def compute_compression_quality(orig_rgb: np.ndarray, quantized_rgb: np.ndarray) -> dict[str, float]:
    """Measure visual quality loss after 8-bit palette quantization / downscale (PSNR dB & MAE)."""
    if orig_rgb.shape != quantized_rgb.shape:
        q_pil = Image.fromarray(quantized_rgb, mode="RGB").resize((orig_rgb.shape[1], orig_rgb.shape[0]), Image.Resampling.LANCZOS)
        quantized_rgb = np.array(q_pil, dtype=np.uint8)
    diff = orig_rgb.astype(np.float64) - quantized_rgb.astype(np.float64)
    mse = float(np.mean(diff * diff))
    mae = float(np.mean(np.abs(diff)))
    psnr = 99.0 if mse < 1e-6 else round(10.0 * math.log10((255.0 * 255.0) / mse), 2)
    return {"psnr_db": psnr, "mae": round(mae, 2)}


def preview_texture_resize_and_quantize(
    tex: MdlTexture,
    new_w: int,
    new_h: int,
    dither: bool = False,
) -> dict[str, Any]:
    """Resize a GoldSrc texture (aligned to multiple of 8) and compare before/after quality."""
    nw = max(8, min(512, int(round(new_w / 8.0)) * 8))
    nh = max(8, min(512, int(round(new_h / 8.0)) * 8))
    orig_rgba = tex.to_rgba_array()
    pil = Image.fromarray(orig_rgba, mode="RGBA").resize((nw, nh), Image.Resampling.LANCZOS)
    arr = np.array(pil, dtype=np.uint8)
    alpha_m = (arr[..., 3] < 128) if tex.is_masked else None
    idx_b, pal_b, pil_p = quantize_to_goldsrc(arr[..., :3], masked=tex.is_masked, alpha_mask=alpha_m, dither=dither)

    pal_np = np.frombuffer(pal_b, dtype=np.uint8).reshape(256, 3)
    idx_np = np.frombuffer(idx_b, dtype=np.uint8).reshape(nh, nw)
    q_rgb = pal_np[idx_np]
    q_a = np.full((nh, nw, 1), 255, dtype=np.uint8)
    if tex.is_masked:
        q_a[idx_np == 255] = 0
    q_rgba = np.concatenate([q_rgb, q_a], axis=2)

    metrics = compute_compression_quality(orig_rgba[..., :3], q_rgb)
    return {
        "width": nw, "height": nh, "indices": idx_b, "palette": pal_b,
        "pil_indexed": pil_p, "rgba": q_rgba,
        "before_bytes": tex.width * tex.height + 768,
        "after_bytes": nw * nh + 768,
        **metrics,
    }


def transform_smd_uvs(
    smd: SmdData,
    material_filter: str | None = None,
    du: float = 0.0,
    dv: float = 0.0,
    su: float = 1.0,
    sv: float = 1.0,
    auto_box_unwrap: bool = False,
) -> SmdData:
    """Shift/scale UV islands or perform automatic 6-plane box UV unwrapping on a material."""
    filt = material_filter.lower() if material_filter else None
    bbox = None
    if auto_box_unwrap:
        pts = np.array([v.pos for t in smd.triangles if (not filt or t.material.lower() == filt) for v in t.verts], dtype=np.float64)
        if len(pts):
            bbox = (pts.min(axis=0), np.maximum(pts.max(axis=0) - pts.min(axis=0), 1e-4))

    out_tris = []
    for tri in smd.triangles:
        if filt and tri.material.lower() != filt:
            out_tris.append(tri)
            continue
        nv = []
        if auto_box_unwrap and bbox is not None:
            p0, p1, p2 = [np.array(v.pos) for v in tri.verts]
            fn = np.abs(np.cross(p1 - p0, p2 - p0))
            dom = int(np.argmax(fn))
            mn, sp = bbox
            for v in tri.verts:
                p = (np.array(v.pos) - mn) / sp
                if dom == 0:
                    uu, vv = p[1], p[2]
                elif dom == 1:
                    uu, vv = p[0], p[2]
                else:
                    uu, vv = p[0], p[1]
                nv.append(SmdVertex(v.bone, list(v.pos), list(v.norm), [float(uu * su + du), float(vv * sv + dv)]))
        else:
            for v in tri.verts:
                nv.append(SmdVertex(v.bone, list(v.pos), list(v.norm), [v.uv[0] * su + du, v.uv[1] * sv + dv]))
        out_tris.append(SmdTriangle(tri.material, nv))
    return SmdData(smd.nodes, smd.skeleton_lines, out_tris, smd.bind_pose)


def cleanup_and_dedup_mdl_textures(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    max_tex_dim: int = 512,
    dither: bool = False,
) -> dict[str, Any]:
    """
    Find & merge duplicate textures, remove unused textures, align dimensions to multiples of 8,
    downscale oversized textures, and recompile cleanly via studiomdl (Section 10).
    """
    src = Path(mdl_path).resolve()
    work = Path(work_dir).resolve()
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)
    before_sz = src.stat().st_size

    dec = decompile_mdl(src, work / "dec")
    tex_dir: Path = dec["tex_dir"]
    refs = parse_qc_reference_smds(dec["qc_path"])
    raw_qc = dec["qc_path"].read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)

    # Hash existing BMPs and map duplicates -> canonical filename
    by_hash: dict[str, str] = {}
    rename_map: dict[str, str] = {}
    resized_count = 0
    dedup_count = 0

    for bmp in sorted(tex_dir.glob("*.bmp")):
        dig = hashlib.sha256(bmp.read_bytes()).hexdigest()
        if dig in by_hash:
            rename_map[bmp.name.lower()] = by_hash[dig]
            dedup_count += 1
            continue
        by_hash[dig] = bmp.name
        # Read through memory: Pillow maps BMP files, and Windows then refuses to overwrite them
        img = Image.open(io.BytesIO(bmp.read_bytes()))
        w, h = img.size
        if w % 8 != 0 or h % 8 != 0 or max(w, h) > max_tex_dim or (w * h) > (max_tex_dim * max_tex_dim):
            sc = min(1.0, max_tex_dim / float(max(w, h)))
            nw = max(8, int(round((w * sc) / 8.0)) * 8)
            nh = max(8, int(round((h * sc) / 8.0)) * 8)
            rgb = img.convert("RGB").resize((nw, nh), Image.Resampling.LANCZOS)
            is_m = bmp.name.startswith("{")
            alpha_m = None
            if is_m and img.mode == "P":
                idx_orig = np.array(img, dtype=np.uint8)
                am = Image.fromarray((idx_orig == 255).astype(np.uint8) * 255).resize((nw, nh), Image.Resampling.NEAREST)
                alpha_m = np.array(am) > 128
            _, _, pil_p = quantize_to_goldsrc(np.array(rgb), masked=is_m, alpha_mask=alpha_m, dither=dither)
            pil_p.save(bmp, format="BMP")
            resized_count += 1

    # Rewrite SMD materials to canonical deduplicated names
    seen_smds: set[Path] = set()
    used_mats: set[str] = set()
    for r in refs:
        sp = r["smd_path"]
        if not sp or sp in seen_smds:
            continue
        seen_smds.add(sp)
        smd = parse_smd(sp)
        for tri in smd.triangles:
            canon = rename_map.get(tri.material.lower())
            if canon:
                tri.material = canon
            used_mats.add(tri.material.lower())
        write_smd(sp, smd)

    # Remove unused BMPs
    removed_unused = 0
    for bmp in list(tex_dir.glob("*.bmp")):
        if bmp.name.lower() not in used_mats:
            bmp.unlink(missing_ok=True)
            removed_unused += 1

    dec["qc_path"].write_bytes((sanitize_qc_for_goldsrc(raw_qc, modelname=out_t.name)).replace("\r\n", "\n").encode("latin-1", errors="replace"))
    comp = compile_qc(dec["qc_path"], cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=src)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка перекомпиляции после очистки текстур:\n{comp['hint']}")
    shutil.copy2(comp["mdl_path"], out_t)
    return {
        "mdl_path": str(out_t),
        "before_size": before_sz,
        "after_size": out_t.stat().st_size,
        "deduplicated": dedup_count,
        "resized": resized_count,
        "removed_unused": removed_unused,
        "validation": comp["validation"],
    }


def render_uv_wireframe_png(
    mdl: MdlModel,
    tex_idx: int,
    skin_family: int = 0,
    include_texture: bool = True,
    scale: int = 2,
    wire_rgba: tuple[int, int, int, int] = (40, 255, 170, 220),
    highlight_uv: tuple[float, float] | None = None,
) -> Image.Image:
    """
    Render a crisp 2D UV wireframe map for `tex_idx` either overlaid on the texture
    or on a transparent canvas (ready to import into Photoshop / GIMP as a UV guide).
    """
    if not (0 <= tex_idx < len(mdl.textures)):
        raise IndexError(f"Неверный индекс текстуры: {tex_idx}")
    tex = mdl.textures[tex_idx]
    sc = max(1, min(4, int(scale)))
    w = max(8, tex.width * sc)
    h = max(8, tex.height * sc)

    if include_texture:
        base = tex.to_pil_rgba().resize((w, h), Image.Resampling.NEAREST)
    else:
        base = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    for bp in mdl.bodyparts:
        for sm in bp.submodels:
            for mesh in sm.meshes:
                t_resolved = mdl.resolve_texture_index(mesh.skinref, skin_family)
                if t_resolved != tex_idx or len(mesh.uvs) < 3:
                    continue
                tris_uv = mesh.uvs.reshape(-1, 3, 2)
                for tri in tris_uv:
                    pts = [
                        (
                            float(tri[k, 0] % 1.0) * (w - 1),
                            float(tri[k, 1] % 1.0) * (h - 1),
                        )
                        for k in range(3)
                    ]
                    # Skip wrap-around seam lines that jump across >75% of the texture
                    for a, b in ((0, 1), (1, 2), (2, 0)):
                        if abs(pts[a][0] - pts[b][0]) < w * 0.75 and abs(pts[a][1] - pts[b][1]) < h * 0.75:
                            draw.line([pts[a], pts[b]], fill=wire_rgba, width=1)

    if highlight_uv is not None:
        hx = float(highlight_uv[0] % 1.0) * (w - 1)
        hy = float(highlight_uv[1] % 1.0) * (h - 1)
        r = max(4, 5 * sc)
        draw.ellipse([hx - r, hy - r, hx + r, hy + r], outline=(255, 215, 45, 255), width=max(2, sc))
        draw.line([(hx - r * 1.6, hy), (hx + r * 1.6, hy)], fill=(255, 70, 70, 255), width=max(1, sc))
        draw.line([(hx, hy - r * 1.6), (hx, hy + r * 1.6)], fill=(255, 70, 70, 255), width=max(1, sc))

    return Image.alpha_composite(base, overlay)


def apply_uv_transform_to_mdl(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    material_filter: str | None = None,
    du: float = 0.0,
    dv: float = 0.0,
    su: float = 1.0,
    sv: float = 1.0,
    flip_u: bool = False,
    flip_v: bool = False,
    rotate_90: bool = False,
) -> dict[str, Any]:
    """Apply exact 2D UV shift/scale/flip/rotate90 to a material (or all materials) and recompile MDL."""
    src = Path(mdl_path).resolve()
    work = Path(work_dir).resolve()
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    dec = decompile_mdl(src, work / "uv_dec")
    refs = parse_qc_reference_smds(dec["qc_path"])
    filt = material_filter.lower() if material_filter else None

    seen: set[Path] = set()
    modified_tris = 0
    for r in refs:
        sp = r["smd_path"]
        if not sp or sp in seen:
            continue
        seen.add(sp)
        smd = parse_smd(sp)
        out_tris: list[SmdTriangle] = []
        for tri in smd.triangles:
            if filt and tri.material.lower() != filt:
                out_tris.append(tri)
                continue
            modified_tris += 1
            nvs: list[SmdVertex] = []
            for v in tri.verts:
                u, vv = float(v.uv[0]), float(v.uv[1])
                if flip_u:
                    u = 1.0 - u
                if flip_v:
                    vv = 1.0 - vv
                if rotate_90:
                    u, vv = vv, 1.0 - u
                u = (u - 0.5) * su + 0.5 + du
                vv = (vv - 0.5) * sv + 0.5 + dv
                nvs.append(SmdVertex(v.bone, list(v.pos), list(v.norm), [u, vv]))
            out_tris.append(SmdTriangle(tri.material, nvs))
        write_smd(sp, SmdData(smd.nodes, smd.skeleton_lines, out_tris, smd.bind_pose))

    raw_qc = dec["qc_path"].read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)
    dec["qc_path"].write_bytes(
        sanitize_qc_for_goldsrc(raw_qc, modelname=out_t.name).replace("\r\n", "\n").encode("latin-1", errors="replace")
    )
    comp = compile_qc(dec["qc_path"], cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=src)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка перекомпиляции UV:\n{comp['hint']}")
    shutil.copy2(comp["mdl_path"], out_t)
    return {
        "mdl_path": str(out_t),
        "mdl_size": out_t.stat().st_size,
        "modified_tris": modified_tris,
        "validation": comp["validation"],
    }
