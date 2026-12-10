"""Automatic Team Skins Engine: 10 Presets (T/CT/VIP/ADMIN/PREMIUM/SPARTA/Camo/Military/Metallic/Custom) & Batch T+CT (Section 7)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from sparta_studio.app_info import FACE_SKIN_KEYWORDS, HAND_MATERIAL_KEYWORDS, STUDIO_NF_CHROME, STUDIO_NF_FULLBRIGHT
from sparta_studio.core.mdl_v10 import MdlModel, MdlTexture, parse_mdl, patch_mdl_binary
from sparta_studio.core.smd_qc import (
    compile_qc,
    decompile_mdl,
    extract_texrendermode_flags,
    inject_skinfamilies_into_qc,
    sanitize_qc_for_goldsrc,
)


TEAM_PRESETS: dict[str, dict[str, Any]] = {
    "t_red": {
        "name": "Terrorist — Красный (T)",
        "hex": "#D92626", "mode": "smart_team",
        "strength": 0.88, "saturation": 0.86, "brightness": 1.03, "contrast": 1.10,
        "protect_skin": 0.85, "protect_dark": 0.25,
    },
    "ct_blue": {
        "name": "Counter-Terrorist — Синий (CT)",
        "hex": "#1E6BFF", "mode": "smart_team",
        "strength": 0.88, "saturation": 0.88, "brightness": 1.05, "contrast": 1.10,
        "protect_skin": 0.85, "protect_dark": 0.25,
    },
    "vip_gold": {
        "name": "VIP — Золотой",
        "hex": "#E6B422", "mode": "metallic_tint",
        "strength": 0.88, "saturation": 0.88, "brightness": 1.10, "contrast": 1.18,
        "protect_skin": 0.85, "protect_dark": 0.22,
    },
    "admin_black": {
        "name": "ADMIN — Тактический чёрный",
        "hex": "#2A2F38", "mode": "smart_team",
        "strength": 0.90, "saturation": 0.14, "brightness": 0.56, "contrast": 1.25,
        "protect_skin": 0.90, "protect_dark": 0.10,
    },
    "premium_purple": {
        "name": "PREMIUM — Фиолетовый",
        "hex": "#8B2CF5", "mode": "smart_team",
        "strength": 0.88, "saturation": 0.88, "brightness": 1.06, "contrast": 1.10,
        "protect_skin": 0.85, "protect_dark": 0.25,
    },
    "sparta_red_gold": {
        "name": "SPARTA — Красно-золотой",
        "hex": "#C81E24", "secondary_hex": "#E8B030", "mode": "duotone_sparta",
        "strength": 0.90, "saturation": 0.90, "brightness": 1.06, "contrast": 1.16,
        "protect_skin": 0.85, "protect_dark": 0.20,
    },
    "camo": {
        "name": "Камуфляж (Тактический)",
        "hex": "#4E6B3A", "mode": "camo_pattern",
        "strength": 0.86, "saturation": 0.58, "brightness": 0.96, "contrast": 1.08,
        "protect_skin": 0.90, "protect_dark": 0.30,
    },
    "military": {
        "name": "Военный (Olive Drab)",
        "hex": "#5C6842", "mode": "smart_team",
        "strength": 0.84, "saturation": 0.48, "brightness": 0.95, "contrast": 1.08,
        "protect_skin": 0.90, "protect_dark": 0.30,
    },
    "metallic": {
        "name": "Металлический (Сталь/Титан)",
        "hex": "#A8B8CC", "mode": "metallic_tint",
        "strength": 0.88, "saturation": 0.18, "brightness": 1.12, "contrast": 1.32,
        "protect_skin": 0.90, "protect_dark": 0.15,
    },
    "custom": {
        "name": "Пользовательский цвет",
        "hex": "#22C55E", "mode": "smart_team",
        "strength": 0.88, "saturation": 0.85, "brightness": 1.02, "contrast": 1.08,
        "protect_skin": 0.80, "protect_dark": 0.25,
    },
}


def classify_texture_region(tex_name: str) -> str:
    """Classify a GoldSrc texture name into CS 1.6 part categories for smart selective recoloring."""
    low = tex_name.lower()
    if any(k in low for k in ("face", "head", "eye", "hair", "teeth", "mouth", "beard")):
        return "Лицо / Кожа"
    if any(k in low for k in ("helmet", "hat", "cap", "beret", "visor", "mask")):
        return "Шлем / Головной убор"
    if any(k in low for k in HAND_MATERIAL_KEYWORDS):
        return "Руки / Перчатки"
    if any(k in low for k in ("vest", "armor", "kevlar", "chest", "torso", "suit", "pant", "leg", "boot", "body", "jacket")):
        return "Одежда / Броня"
    if any(k in low for k in ("ak", "m4", "awp", "knife", "blade", "barrel", "mag", "clip", "gun", "silencer", "scope", "handle", "part_")):
        return "Оружие"
    return "Общий материал"


def _hex_to_rgb01(h: str) -> tuple[float, float, float]:
    s = h.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return (0.85, 0.15, 0.15)
    return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0)


def _rgb_to_hsv(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    maxc = np.maximum(np.maximum(r, g), b)
    minc = np.minimum(np.minimum(r, g), b)
    delta = maxc - minc
    h = np.zeros_like(maxc)
    nz = delta > 1e-6
    mr = nz & (maxc == r)
    mg = nz & (maxc == g) & (~mr)
    mb = nz & (~mr) & (~mg)
    h[mr] = 60.0 * (((g[mr] - b[mr]) / delta[mr]) % 6.0)
    h[mg] = 60.0 * (((b[mg] - r[mg]) / delta[mg]) + 2.0)
    h[mb] = 60.0 * (((r[mb] - g[mb]) / delta[mb]) + 4.0)
    h = np.mod(h, 360.0)
    s = np.where(maxc > 1e-6, delta / np.where(maxc > 1e-6, maxc, 1.0), 0.0)
    return h, s, maxc


def _hsv_to_rgb(h: np.ndarray, s: np.ndarray, v: np.ndarray) -> np.ndarray:
    h = np.mod(h, 360.0)
    c = v * s
    x = c * (1.0 - np.abs(np.mod(h / 60.0, 2.0) - 1.0))
    m = v - c
    r, g, b = np.zeros_like(h), np.zeros_like(h), np.zeros_like(h)
    for lo, hi, rr, gg, bb in (
        (0, 60, c, x, 0), (60, 120, x, c, 0), (120, 180, 0, c, x),
        (180, 240, 0, x, c), (240, 300, x, 0, c), (300, 360, c, 0, x),
    ):
        mask = (h >= lo) & (h < hi)
        r[mask] = rr[mask] if isinstance(rr, np.ndarray) else rr
        g[mask] = gg[mask] if isinstance(gg, np.ndarray) else gg
        b[mask] = bb[mask] if isinstance(bb, np.ndarray) else bb
    return np.clip(np.stack([r + m, g + m, b + m], axis=-1), 0.0, 1.0)


def _skin_mask(rgb: np.ndarray) -> np.ndarray:
    r, g, b = rgb[..., 0] * 255.0, rgb[..., 1] * 255.0, rgb[..., 2] * 255.0
    cb = 128.0 - 0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 128.0 + 0.5 * r - 0.418688 * g - 0.081312 * b
    cb_d = np.maximum(0.0, np.maximum(82.0 - cb, cb - 124.0)) / 10.0
    cr_d = np.maximum(0.0, np.maximum(135.0 - cr, cr - 172.0)) / 10.0
    y = 0.299 * r + 0.587 * g + 0.114 * b
    y_ok = np.clip((y - 45.0) / 35.0, 0.0, 1.0)
    h, s, _ = _rgb_to_hsv(rgb)
    ok = ((h >= 6.0) & (h <= 42.0) & (s >= 0.14) & (s <= 0.62) & (r > g) & (g >= b * 0.95)).astype(np.float32)
    return np.clip(np.exp(-0.5 * (cb_d ** 2 + cr_d ** 2)) * y_ok * (0.55 + 0.45 * ok), 0.0, 1.0)


def _generate_camo_field(h: int, w: int) -> np.ndarray:
    """Deterministic multi-octave tactical camo pattern preserving texture shading."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx, ny = xx / max(1.0, w) * 6.0, yy / max(1.0, h) * 6.0
    f1 = np.sin(nx * 2.1 + np.cos(ny * 1.9)) + np.cos(ny * 2.4 - np.sin(nx * 1.7))
    f2 = np.sin(nx * 5.3 - ny * 4.1) * 0.45
    val = f1 + f2
    out = np.zeros((h, w, 3), dtype=np.float32)
    # 4 tactical woodland/urban tones
    c0 = np.array([0.22, 0.28, 0.18], dtype=np.float32)
    c1 = np.array([0.36, 0.44, 0.26], dtype=np.float32)
    c2 = np.array([0.46, 0.42, 0.30], dtype=np.float32)
    c3 = np.array([0.16, 0.17, 0.14], dtype=np.float32)
    out[val < -0.6] = c3
    out[(val >= -0.6) & (val < 0.2)] = c0
    out[(val >= 0.2) & (val < 0.95)] = c1
    out[val >= 0.95] = c2
    return out


def recolor_rgb_smart(
    rgb_u8: np.ndarray,
    params: dict[str, Any],
    region_mask: np.ndarray | None = None,
) -> np.ndarray:
    """
    Detail-, shadow-, scratch-, and metal-preserving recoloring engine (Section 7).
    Never washes textures into a flat monochrome blob!
    """
    rgb = rgb_u8.astype(np.float32) / 255.0
    h_img, w_img = rgb.shape[:2]
    mode = params.get("mode", "smart_team")
    target_hex = params.get("hex", "#D92626")
    tr, tg, tb = _hex_to_rgb01(target_hex)
    target_rgb = np.array([tr, tg, tb], dtype=np.float32)
    t_h_arr, t_s_arr, _ = _rgb_to_hsv(target_rgb.reshape(1, 1, 3))
    target_h = float(t_h_arr[0, 0])
    target_s = float(np.clip(params.get("saturation", t_s_arr[0, 0]), 0.0, 1.0))
    strength = float(np.clip(params.get("strength", 0.88), 0.0, 1.0))
    brightness = float(params.get("brightness", 1.02))
    contrast = float(params.get("contrast", 1.08))
    protect_skin = float(np.clip(params.get("protect_skin", 0.82), 0.0, 1.0))
    protect_dark = float(np.clip(params.get("protect_dark", 0.25), 0.0, 1.0))

    h, s, v = _rgb_to_hsv(rgb)
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]

    # High-frequency micro-detail (scratches, rivets, cloth weave) preserved via local detail ratio
    mask = np.full((h_img, w_img), strength, dtype=np.float32)
    if region_mask is not None:
        mask *= np.clip(region_mask.astype(np.float32), 0.0, 1.0)
    if protect_skin > 0.01:
        mask *= 1.0 - protect_skin * _skin_mask(rgb)
    if protect_dark > 0.01:
        dw = np.clip((lum - 0.04) / 0.15, 0.0, 1.0)
        ww = np.clip((0.96 - lum) / 0.12, 0.0, 1.0)
        mask *= 1.0 - protect_dark * (1.0 - dw * ww)

    if mode == "selective_hue" and params.get("source_hue") is not None:
        sh = float(params["source_hue"])
        tol = max(8.0, float(params.get("source_hue_tolerance", 45.0)))
        dh = np.abs(np.mod(h - sh + 180.0, 360.0) - 180.0)
        mask *= np.clip(1.0 - np.maximum(0.0, dh - tol * 0.65) / (tol * 0.5), 0.0, 1.0) * np.clip((s - 0.07) / 0.12, 0.0, 1.0)

    lum_adj = np.clip((lum - 0.5) * contrast + 0.5, 0.0, 1.0) * brightness
    lum_adj = np.clip(lum_adj, 0.0, 1.0)

    # Auto-lift very dark CS 1.6 tactical uniforms (e.g., SAS/GIGN/Urban) when painting bright team colors,
    # keeping creases, pockets, and shadow contrast intact so T-Red / CT-Blue stays vivid in-game.
    mean_lum = float(np.mean(lum))
    if mean_lum < 0.28 and target_s >= 0.35 and brightness >= 0.85:
        gamma = max(0.58, 0.58 + (mean_lum / 0.28) * 0.32)
        lum_adj = np.clip(np.power(np.clip(lum_adj, 0.0, 1.0), gamma) * 1.15, 0.0, 1.0)

    if mode == "duotone_sparta":
        # SPARTA Red-Gold: deep crimson midtones + rich gold highlights!
        r2, g2, b2 = _hex_to_rgb01(params.get("secondary_hex", "#E8B030"))
        gold = np.array([r2, g2, b2], dtype=np.float32)
        hi_w = np.clip((lum_adj - 0.52) / 0.36, 0.0, 1.0)[..., None]
        base_tone = target_rgb[None, None, :] * (1.0 - hi_w) + gold[None, None, :] * hi_w
        recol = np.clip(base_tone * (0.28 + 1.18 * lum_adj[..., None]), 0.0, 1.0)
    elif mode == "camo_pattern":
        camo = _generate_camo_field(h_img, w_img)
        # Multiply camo with original luminance so folds, creases & pockets stay sharp
        recol = np.clip(camo * (0.35 + 1.35 * lum_adj[..., None]), 0.0, 1.0)
    elif mode == "metallic_tint":
        # S-curve specular sheen preserving metallic highlights & brushed scratches
        spec = np.power(lum_adj, 1.65) * 0.38
        sat_c = target_s * (0.85 - 0.35 * lum_adj)
        recol = _hsv_to_rgb(np.full_like(h, target_h), np.clip(sat_c, 0.0, 1.0), np.clip(lum_adj * 1.15, 0.0, 1.0))
        recol = np.clip(recol + spec[..., None], 0.0, 1.0)
    elif mode == "hue_shift":
        ns = np.clip(np.maximum(s, target_s * 0.45) * (0.65 + 0.55 * target_s), 0.0, 1.0)
        recol = _hsv_to_rgb(np.full_like(h, target_h), ns, np.clip(v * brightness, 0.0, 1.0))
    else:
        sat_c = target_s * (0.72 + 0.28 * np.sin(lum_adj * np.pi))
        val_c = np.clip(lum_adj * 1.12 + 0.04 * target_s, 0.0, 1.0)
        recol = _hsv_to_rgb(np.full_like(h, target_h), np.clip(sat_c, 0.0, 1.0), val_c)

    blended = rgb * (1.0 - mask[..., None]) + recol * mask[..., None]
    return np.clip(np.round(blended * 255.0), 0, 255).astype(np.uint8)


def quantize_to_goldsrc(rgb_u8: np.ndarray, masked: bool = False, alpha_mask: np.ndarray | None = None, dither: bool = False) -> tuple[bytes, bytes, Image.Image]:
    h, w, _ = rgb_u8.shape
    pil_rgb = Image.fromarray(rgb_u8, mode="RGB")
    dflag = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
    if masked and alpha_mask is not None and np.any(alpha_mask):
        q = pil_rgb.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=dflag)
        idx = np.minimum(np.array(q, dtype=np.uint8), 254)
        idx[alpha_mask] = 255
        pal = list((q.getpalette() or [0] * 768)[:768])
        if len(pal) < 768:
            pal += [0] * (768 - len(pal))
        pal[255 * 3 : 255 * 3 + 3] = [0, 0, 255]
        out = Image.frombytes("P", (w, h), idx.tobytes())
        out.putpalette(pal)
        return idx.tobytes(), bytes(pal), out
    q = pil_rgb.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=dflag)
    pal = list((q.getpalette() or [0] * 768)[:768])
    if len(pal) < 768:
        pal += [0] * (768 - len(pal))
    return q.tobytes(), bytes(pal), q


def recolor_texture(tex: MdlTexture, params: dict[str, Any], region_mask: np.ndarray | None = None) -> dict[str, Any]:
    rgba = tex.to_rgba_array()
    alpha_mask = (rgba[..., 3] < 128) if tex.is_masked else None
    new_rgb = recolor_rgb_smart(rgba[..., :3], params, region_mask=region_mask)
    idx_b, pal_b, pil_p = quantize_to_goldsrc(new_rgb, masked=tex.is_masked, alpha_mask=alpha_mask, dither=bool(params.get("dither", False)))

    pal_np = np.frombuffer(pal_b, dtype=np.uint8).reshape(256, 3)
    idx_np = np.frombuffer(idx_b, dtype=np.uint8).reshape(tex.height, tex.width)
    prev_a = np.full((tex.height, tex.width, 1), 255, dtype=np.uint8)
    if tex.is_masked:
        prev_a[idx_np == 255] = 0
    prev_rgba = np.concatenate([pal_np[idx_np], prev_a], axis=2)

    flags = tex.flags
    if params.get("set_fullbright"):
        flags |= STUDIO_NF_FULLBRIGHT
    if params.get("set_chrome"):
        flags |= STUDIO_NF_CHROME

    return {"index": tex.index, "indices": idx_b, "palette": pal_b, "flags": flags, "pil_indexed": pil_p, "rgba": prev_rgba}


def auto_select_recolor_indices(mdl: MdlModel, exclude_face_and_hands: bool = True) -> list[int]:
    if not exclude_face_and_hands:
        return list(range(len(mdl.textures)))
    picked = [t.index for t in mdl.textures if classify_texture_region(t.name) not in ("Лицо / Кожа", "Руки / Перчатки")]
    return picked if picked else list(range(len(mdl.textures)))


def export_team_dual(mdl: MdlModel, out_dir: str | Path, selected_indices: list[int], t_params: dict[str, Any], ct_params: dict[str, Any]) -> dict[str, str]:
    dst = Path(out_dir).resolve()
    dst.mkdir(parents=True, exist_ok=True)
    t_upd = {i: recolor_texture(mdl.textures[i], t_params) for i in selected_indices if 0 <= i < len(mdl.textures)}
    ct_upd = {i: recolor_texture(mdl.textures[i], ct_params) for i in selected_indices if 0 <= i < len(mdl.textures)}
    t_p = patch_mdl_binary(mdl, dst / f"{mdl.path.stem}_t.mdl", t_upd)
    ct_p = patch_mdl_binary(mdl, dst / f"{mdl.path.stem}_ct.mdl", ct_upd)
    return {"t_mdl": str(t_p), "ct_mdl": str(ct_p)}


def export_team_single_skinfamilies(
    mdl: MdlModel,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    selected_indices: list[int],
    t_params: dict[str, Any],
    ct_params: dict[str, Any],
    include_original: bool = True,
) -> dict[str, Any]:
    dec = decompile_mdl(mdl.path, Path(work_dir) / "dec")
    tex_dir: Path = dec["tex_dir"]
    tex_files = {p.name.lower(): p for p in tex_dir.iterdir() if p.is_file()}
    orig_row, t_row, ct_row = [], [], []

    for idx in sorted(set(selected_indices)):
        if not (0 <= idx < len(mdl.textures)):
            continue
        tex = mdl.textures[idx]
        src_bmp = tex_files.get(tex.name.lower())
        if not src_bmp:
            continue
        tn, ctn = f"{src_bmp.stem}_T.bmp", f"{src_bmp.stem}_CT.bmp"
        recolor_texture(tex, t_params)["pil_indexed"].save(tex_dir / tn, format="BMP")
        recolor_texture(tex, ct_params)["pil_indexed"].save(tex_dir / ctn, format="BMP")
        orig_row.append(src_bmp.name)
        t_row.append(tn)
        ct_row.append(ctn)

    if not orig_row:
        raise ValueError("Не выбраны текстуры для SkinFamilies.")

    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)
    raw_qc = dec["qc_path"].read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)
    for o, t_n, ct_n in zip(orig_row, t_row, ct_row):
        fl = t_flags.get(o.lower(), 0)
        if fl:
            t_flags[t_n.lower()] = fl
            t_flags[ct_n.lower()] = fl
    rows = ([orig_row] if include_original else []) + [t_row, ct_row]
    qc_txt = inject_skinfamilies_into_qc(sanitize_qc_for_goldsrc(raw_qc, modelname=out_t.name), rows)
    qc_f = dec["out_dir"] / f"{out_t.stem}_team.qc"
    qc_f.write_bytes((qc_txt).replace("\r\n", "\n").encode("latin-1", errors="replace"))
    comp = compile_qc(qc_f, cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=mdl.path)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка сборки T+CT SkinFamilies:\n{comp['hint']}\n{comp['log'][-1500:]}")
    shutil.copy2(comp["mdl_path"], out_t)
    return {"mdl_path": str(out_t), "mdl_size": out_t.stat().st_size, "validation": comp["validation"]}
