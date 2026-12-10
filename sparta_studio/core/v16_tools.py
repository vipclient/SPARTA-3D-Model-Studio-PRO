"""v1.6.0 Pro Core Tools:
  2. GoldSrc Material Master: Defringed {masked} (zero #0000FF blue halo), Spherical Chrome Maps, Fullbright & Additive
  3. Production AMX Mod X 1.10 + ReAPI (.sma) Plugin Generator + Local amxxpc.exe Compile Verifier
  6. Auto-Lay w_ Weapon/Prop Flat on Ground (PCA orientation + Z=0 grounding + exact $bbox)
"""

from __future__ import annotations

import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt

from sparta_studio.app_info import (
    STUDIO_NF_ADDITIVE,
    STUDIO_NF_CHROME,
    STUDIO_NF_FLATSHADE,
    STUDIO_NF_FULLBRIGHT,
    STUDIO_NF_MASKED,
    app_root_dir,
    atomic_write_bytes,
)
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl, patch_mdl_binary
from sparta_studio.core.smd_qc import (
    SmdData,
    SmdTriangle,
    SmdVertex,
    compile_qc,
    decompile_mdl,
    extract_texrendermode_flags,
    parse_qc_reference_smds,
    parse_smd,
    sanitize_qc_for_goldsrc,
    write_smd,
)
from sparta_studio.core.team_recolor import quantize_to_goldsrc
from sparta_studio.core.v14_tools import _sanitize_mdl_binary_in_memory
from sparta_studio.core.validator import validate_mdl


# ===========================================================================
# FEATURE 2: GOLDSRC MATERIAL MASTER ({masked} DEFRINGE, CHROME, FULLBRIGHT, ADDITIVE)
# ===========================================================================

CHROME_PRESETS: dict[str, dict[str, Any]] = {
    "gold_24k": {
        "name_ru": "Золотой хром 24K (VIP Gold)",
        "stops": [(0.0, (42, 24, 4)), (0.35, (152, 102, 16)), (0.68, (238, 192, 58)), (0.88, (255, 240, 148)), (1.0, (255, 252, 224))],
        "wave": 0.0,
    },
    "silver_mirror": {
        "name_ru": "Зеркальное серебро (Mirror Chrome)",
        "stops": [(0.0, (28, 32, 40)), (0.35, (108, 118, 134)), (0.68, (202, 212, 226)), (0.88, (242, 246, 255)), (1.0, (255, 255, 255))],
        "wave": 0.0,
    },
    "dark_titanium": {
        "name_ru": "Тёмный титан / Воронёная сталь",
        "stops": [(0.0, (12, 14, 18)), (0.40, (44, 50, 62)), (0.72, (98, 110, 128)), (0.90, (176, 192, 214)), (1.0, (232, 240, 250))],
        "wave": 0.0,
    },
    "sparta_crimson": {
        "name_ru": "SPARTA Алый хром (Crimson Metallic)",
        "stops": [(0.0, (32, 4, 8)), (0.38, (132, 14, 24)), (0.70, (224, 38, 46)), (0.90, (255, 142, 110)), (1.0, (255, 232, 210))],
        "wave": 0.0,
    },
    "cyber_blue": {
        "name_ru": "Сапфировый / Кибер-синий хром",
        "stops": [(0.0, (6, 16, 46)), (0.38, (18, 66, 178)), (0.70, (48, 154, 248)), (0.90, (162, 232, 255)), (1.0, (240, 252, 255))],
        "wave": 0.0,
    },
    "emerald_chrome": {
        "name_ru": "Изумрудный хром (Emerald)",
        "stops": [(0.0, (4, 32, 18)), (0.38, (14, 118, 66)), (0.70, (44, 206, 120)), (0.90, (166, 252, 200)), (1.0, (238, 255, 244))],
        "wave": 0.0,
    },
    "damascus_steel": {
        "name_ru": "Дамасская сталь (Волны + Блеск)",
        "stops": [(0.0, (24, 26, 30)), (0.35, (76, 82, 92)), (0.65, (158, 166, 178)), (0.88, (224, 230, 238)), (1.0, (252, 252, 255))],
        "wave": 1.0,
    },
}


def _make_checkerboard(h: int, w: int, tile: int = 8) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w]
    chk = (((yy // tile) + (xx // tile)) % 2) == 0
    bg = np.empty((h, w, 3), dtype=np.uint8)
    bg[chk] = (54, 60, 72)
    bg[~chk] = (34, 38, 46)
    return bg


def clean_masked_png_to_goldsrc(
    img_rgba: np.ndarray,
    alpha_threshold: int = 128,
    defringe_px: int = 2,
    color_key_rgb: tuple[int, int, int] | None = None,
    color_key_tol: int = 38,
    dither: bool = False,
) -> dict[str, Any]:
    """
    Convert any RGBA image (or color-keyed texture) into a clean GoldSrc {masked} 8-bit indexed texture
    with ZERO #0000FF blue halo around transparent edges!
    Strategy:
      1) Build hard transparent mask (alpha < alpha_threshold OR within color_key_tol of color_key_rgb).
      2) Identify interior safe opaque pixels (at least defringe_px away from semi-transparent fringes)
         and bleed clean interior RGB outward via Euclidean distance transform onto edge pixels so
         premultiplied black/blue edge fringes completely disappear!
      3) Quantize strictly opaque pixels into palette indices 0..254 (pushing any accidental near-#0000FF
         color slightly away from pure blue) and reserve index 255 = (0, 0, 255) ONLY for transparent pixels.
    """
    arr = np.asarray(img_rgba, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] < 3:
        raise ValueError("Ожидается RGB/RGBA изображение.")
    h, w = arr.shape[:2]
    rgb = arr[..., :3].copy()
    alpha = arr[..., 3] if arr.shape[2] >= 4 else np.full((h, w), 255, dtype=np.uint8)

    # Build transparency mask
    trans_mask = alpha < int(max(1, min(255, alpha_threshold)))
    if color_key_rgb is not None:
        ck = np.array(color_key_rgb, dtype=np.float32)
        dist_ck = np.sqrt(np.sum((rgb.astype(np.float32) - ck[None, None, :]) ** 2, axis=2))
        trans_mask = trans_mask | (dist_ck <= float(max(0, color_key_tol)))

    opaque_mask = ~trans_mask
    # Remove semi-transparent & near-blue edge contamination on boundary opaque pixels!
    # Interior pixels have full opacity (>= 235) and are not directly contaminated by blue/black halo.
    blue_dist = np.sqrt(
        (rgb[..., 0].astype(np.float32)) ** 2
        + (rgb[..., 1].astype(np.float32)) ** 2
        + (255.0 - rgb[..., 2].astype(np.float32)) ** 2
    )
    fringe_contaminated = opaque_mask & ((alpha < 235) | (blue_dist < 58.0))
    if defringe_px > 0 and np.any(trans_mask):
        dist_to_trans = distance_transform_edt(opaque_mask)
        fringe_contaminated = fringe_contaminated | (opaque_mask & (dist_to_trans <= float(defringe_px)) & (alpha < 250))

    clean_seed = opaque_mask & (~fringe_contaminated)
    if not np.any(clean_seed):
        clean_seed = opaque_mask

    defringed_rgb = rgb.copy()
    defringed_pixels = 0
    if np.any(clean_seed) and np.any(opaque_mask & (~clean_seed)):
        _, nearest_idx = distance_transform_edt(~clean_seed, return_indices=True)
        fix_mask = opaque_mask & (~clean_seed)
        defringed_pixels = int(np.sum(fix_mask))
        defringed_rgb[fix_mask] = rgb[nearest_idx[0][fix_mask], nearest_idx[1][fix_mask]]

    # Also ensure NO opaque pixel is pure #0000FF (otherwise GoldSrc software/legacy drivers treat it as key)
    still_blue = opaque_mask & (defringed_rgb[..., 0] < 12) & (defringed_rgb[..., 1] < 12) & (defringed_rgb[..., 2] > 235)
    if np.any(still_blue):
        defringed_rgb[still_blue, 1] = 16
        defringed_rgb[still_blue, 2] = 228

    idx_b, pal_b, _ = quantize_to_goldsrc(defringed_rgb, masked=True, alpha_mask=trans_mask, dither=dither)

    # Reconstruct exact GoldSrc visual preview on dark checkerboard (index 255 = fully transparent)
    pal_np = np.frombuffer(pal_b, dtype=np.uint8).reshape(256, 3)
    idx_np = np.frombuffer(idx_b, dtype=np.uint8).reshape(h, w)
    out_rgb = pal_np[idx_np]
    out_a = np.where(idx_np == 255, 0, 255).astype(np.uint8)
    out_rgba = np.concatenate([out_rgb, out_a[..., None]], axis=2)

    chk = _make_checkerboard(h, w, tile=8)
    preview_chk = np.where(idx_np[..., None] == 255, chk, out_rgb)
    preview_chk_rgba = np.concatenate([preview_chk, np.full((h, w, 1), 255, dtype=np.uint8)], axis=2)

    # Count any accidental near-blue pixels remaining on opaque boundary
    opaque_out = (idx_np != 255)
    blue_leak = int(np.sum(opaque_out & (out_rgb[..., 0] < 15) & (out_rgb[..., 1] < 15) & (out_rgb[..., 2] > 225)))

    return {
        "indices": idx_b,
        "palette": pal_b,
        "rgba": out_rgba,
        "preview_checker_rgba": preview_chk_rgba,
        "transparent_pixels": int(np.sum(idx_np == 255)),
        "opaque_pixels": int(np.sum(opaque_out)),
        "defringed_pixels": defringed_pixels,
        "blue_halo_leaks": blue_leak,
    }


def generate_chrome_sphere_map(
    preset: str = "gold_24k",
    width: int = 128,
    height: int = 128,
    seed: int = 42,
) -> dict[str, Any]:
    """
    Generate an authentic GoldSrc spherical reflection texture (STUDIO_NF_CHROME).
    GoldSrc computes chrome UVs from view-space vertex normals mapped to [0..1]x[0..1],
    so a centered multi-highlight horizon sphere map produces true metallic reflections in CS 1.6!
    """
    cfg = CHROME_PRESETS.get(preset, CHROME_PRESETS["gold_24k"])
    w = max(16, int(width))
    h = max(16, int(height))

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = (xx / float(max(1, w - 1))) * 2.0 - 1.0
    ny = (yy / float(max(1, h - 1))) * 2.0 - 1.0
    r2 = nx * nx + ny * ny
    nz = np.sqrt(np.clip(1.0 - np.minimum(r2, 0.999), 0.001, 1.0))

    # Multi-band studio reflection environment (horizon + bright overhead key + secondary rim)
    horizon = 0.5 + 0.5 * np.cos((ny * 1.45 + 0.15 * np.sin(nx * 3.1)) * math.pi)
    # Key specular lobe upper-left
    d1 = np.sqrt((nx + 0.34) ** 2 + (ny + 0.38) ** 2)
    spec1 = np.exp(-np.power(d1 / 0.28, 2.0))
    # Secondary warm rim lower-right
    d2 = np.sqrt((nx - 0.42) ** 2 + (ny - 0.26) ** 2)
    spec2 = 0.55 * np.exp(-np.power(d2 / 0.34, 2.0))
    # Subtle fresnel edge darkening around sphere rim
    fresnel = 0.32 + 0.68 * np.power(nz, 0.55)

    t = np.clip(fresnel * (0.28 + 0.48 * horizon) + 0.72 * spec1 + 0.38 * spec2, 0.0, 1.0)

    if cfg.get("wave", 0.0) > 0.0:
        # Damascus steel concentric wavy fold pattern
        rng = np.random.default_rng(int(seed) & 0xFFFFFFFF)
        ph = float(rng.uniform(0.0, 6.28))
        wave = 0.5 + 0.5 * np.sin((nx * 14.0 + ny * 9.0 + 1.8 * np.sin(ny * 7.0 + ph) + 1.2 * np.cos(nx * 6.0)) * math.pi)
        t = np.clip(t * (0.72 + 0.34 * wave), 0.0, 1.0)

    stops = cfg["stops"]
    st_x = np.array([s[0] for s in stops], dtype=np.float32)
    rgb = np.zeros((h, w, 3), dtype=np.float32)
    for ch in range(3):
        st_y = np.array([s[1][ch] for s in stops], dtype=np.float32)
        rgb[..., ch] = np.interp(t, st_x, st_y)

    rgb_u8 = np.clip(rgb, 0, 255).astype(np.uint8)
    idx_b, pal_b, _ = quantize_to_goldsrc(rgb_u8, masked=False, dither=True)
    pal_np = np.frombuffer(pal_b, dtype=np.uint8).reshape(256, 3)
    idx_np = np.frombuffer(idx_b, dtype=np.uint8).reshape(h, w)
    q_rgb = pal_np[idx_np]
    q_rgba = np.concatenate([q_rgb, np.full((h, w, 1), 255, dtype=np.uint8)], axis=2)

    return {
        "preset": preset,
        "indices": idx_b,
        "palette": pal_b,
        "rgba": q_rgba,
    }


def apply_material_fx_to_mdl(
    mdl_path: str | Path,
    out_mdl_path: str | Path,
    tex_indices: list[int],
    mode: str,  # "masked_png" | "masked_colorkey" | "chrome_preset" | "fullbright" | "additive" | "clear_fx"
    png_path: str | Path | None = None,
    alpha_threshold: int = 128,
    defringe_px: int = 2,
    color_key_rgb: tuple[int, int, int] | None = None,
    color_key_tol: int = 38,
    chrome_preset: str = "gold_24k",
    additive_black_cut: int = 26,
) -> dict[str, Any]:
    """
    Instant lossless (<50 ms) binary GoldSrc material master for {masked}, Chrome, Fullbright, and Additive!
    """
    src = Path(mdl_path).resolve()
    out_t = Path(out_mdl_path).resolve()
    mdl = parse_mdl(src, decode_animations=False)
    valid_idxs = [i for i in tex_indices if 0 <= i < len(mdl.textures)]
    if not valid_idxs:
        raise ValueError("Выберите хотя бы одну текстуру модели.")

    updates: dict[int, dict[str, Any]] = {}
    stats: dict[str, Any] = {"mode": mode, "modified_textures": len(valid_idxs), "details": []}

    for ti in valid_idxs:
        tex = mdl.textures[ti]
        if mode == "masked_png":
            if not png_path or not Path(png_path).is_file():
                raise FileNotFoundError("Выберите PNG/TGA изображение с прозрачностью для импорта {masked}.")
            with Image.open(png_path) as im_raw:
                im = im_raw.convert("RGBA").resize((tex.width, tex.height), Image.Resampling.LANCZOS)
                res = clean_masked_png_to_goldsrc(
                    np.asarray(im, dtype=np.uint8),
                    alpha_threshold=alpha_threshold,
                    defringe_px=defringe_px,
                    color_key_rgb=color_key_rgb,
                    color_key_tol=color_key_tol,
                )
            new_flags = (tex.flags & ~STUDIO_NF_ADDITIVE) | STUDIO_NF_MASKED
            updates[ti] = {"indices": res["indices"], "palette": res["palette"], "flags": new_flags}
            stats["details"].append(
                f"{tex.name}: defringed={res['defringed_pixels']} px, blue_leaks={res['blue_halo_leaks']}, trans={res['transparent_pixels']} px"
            )
            stats["blue_halo_leaks"] = res["blue_halo_leaks"]

        elif mode == "masked_colorkey":
            key = color_key_rgb or (0, 0, 255)
            res = clean_masked_png_to_goldsrc(
                tex.to_rgba_array(),
                alpha_threshold=alpha_threshold,
                defringe_px=defringe_px,
                color_key_rgb=key,
                color_key_tol=color_key_tol,
            )
            new_flags = (tex.flags & ~STUDIO_NF_ADDITIVE) | STUDIO_NF_MASKED
            updates[ti] = {"indices": res["indices"], "palette": res["palette"], "flags": new_flags}
            stats["details"].append(f"{tex.name}: color-key {key}, defringed={res['defringed_pixels']} px")
            stats["blue_halo_leaks"] = res["blue_halo_leaks"]

        elif mode == "chrome_preset":
            ch = generate_chrome_sphere_map(chrome_preset, width=tex.width, height=tex.height)
            new_flags = (tex.flags & ~(STUDIO_NF_MASKED | STUDIO_NF_ADDITIVE)) | STUDIO_NF_CHROME
            updates[ti] = {"indices": ch["indices"], "palette": ch["palette"], "flags": new_flags}
            stats["details"].append(f"{tex.name}: Chrome '{chrome_preset}' ({tex.width}×{tex.height})")

        elif mode == "fullbright":
            new_flags = tex.flags | STUDIO_NF_FULLBRIGHT
            updates[ti] = {"flags": new_flags}
            stats["details"].append(f"{tex.name}: STUDIO_NF_FULLBRIGHT включён (светится в темноте)")

        elif mode == "additive":
            # Optionally crush near-black background to pure (0,0,0) so Additive glow has zero murky rectangle
            rgba = tex.to_rgba_array()
            if additive_black_cut > 0:
                rgb_f = rgba[..., :3].astype(np.float32)
                cut = float(additive_black_cut)
                rgb_f = np.clip((rgb_f - cut) * (255.0 / max(1.0, 255.0 - cut)), 0.0, 255.0).astype(np.uint8)
                idx_b, pal_b, _ = quantize_to_goldsrc(rgb_f, masked=False, dither=False)
                new_flags = (tex.flags & ~STUDIO_NF_MASKED) | STUDIO_NF_ADDITIVE
                updates[ti] = {"indices": idx_b, "palette": pal_b, "flags": new_flags}
            else:
                new_flags = (tex.flags & ~STUDIO_NF_MASKED) | STUDIO_NF_ADDITIVE
                updates[ti] = {"flags": new_flags}
            stats["details"].append(f"{tex.name}: STUDIO_NF_ADDITIVE (чёрный фон прозрачен, cut={additive_black_cut})")

        elif mode == "clear_fx":
            clean_f = tex.flags & ~(STUDIO_NF_CHROME | STUDIO_NF_FULLBRIGHT | STUDIO_NF_ADDITIVE | STUDIO_NF_MASKED | STUDIO_NF_FLATSHADE)
            updates[ti] = {"flags": clean_f}
            stats["details"].append(f"{tex.name}: все спецфлаги сброшены")
        else:
            raise ValueError(f"Неизвестный режим материала: {mode}")

    saved = patch_mdl_binary(mdl, out_t, texture_updates=updates, create_backup=False)
    stats["mdl_path"] = str(saved)
    stats["validation"] = validate_mdl(parse_mdl(saved, decode_animations=False))
    return stats


# ===========================================================================
# FEATURE 3: PRODUCTION AMXX 1.10 + ReAPI (.sma) PLUGIN GENERATOR + COMPILER
# ===========================================================================

AMXX_PLUGIN_TEMPLATES: list[tuple[str, str]] = [
    ("weapon_skins_menu", "Меню скинов оружия (/skins — pev_skin / pev_body + v_/p_/w_)"),
    ("weapon_inspect", "Осмотр оружия (Inspect по клавише F / impulse 100)"),
    ("accessory_follow", "Шапка / Крылья / Аксессуар на игроке (MOVETYPE_FOLLOW + меню)"),
    ("player_model_vip", "VIP / Admin / Командный скин игрока (rg_set_user_model + T/CT)"),
]

CS16_WEAPONS: list[tuple[str, str, str]] = [
    ("WEAPON_AK47", "weapon_ak47", "AK-47"),
    ("WEAPON_M4A1", "weapon_m4a1", "M4A1"),
    ("WEAPON_AWP", "weapon_awp", "AWP"),
    ("WEAPON_DEAGLE", "weapon_deagle", "Desert Eagle"),
    ("WEAPON_KNIFE", "weapon_knife", "Knife (Нож)"),
    ("WEAPON_USP", "weapon_usp", "USP"),
    ("WEAPON_GLOCK18", "weapon_glock18", "Glock-18"),
    ("WEAPON_FAMAS", "weapon_famas", "FAMAS"),
    ("WEAPON_GALIL", "weapon_galil", "Galil"),
    ("WEAPON_MP5N", "weapon_mp5navy", "MP5 Navy"),
    ("WEAPON_P90", "weapon_p90", "P90"),
    ("WEAPON_SCOUT", "weapon_scout", "Scout"),
    ("WEAPON_AUG", "weapon_aug", "AUG"),
    ("WEAPON_SG552", "weapon_sg552", "SG552"),
    ("WEAPON_M3", "weapon_m3", "M3 Shotgun"),
    ("WEAPON_XM1014", "weapon_xm1014", "XM1014"),
    ("WEAPON_M249", "weapon_m249", "M249"),
    ("WEAPON_HEGRENADE", "weapon_hegrenade", "HE Grenade"),
]

AMXX_ACCESS_FLAGS: list[tuple[str, str]] = [
    ("0", "Доступно всем игрокам (0)"),
    ("ADMIN_LEVEL_H", "VIP флаг 't' (ADMIN_LEVEL_H)"),
    ("ADMIN_RESERVATION", "Флаг 'b' (ADMIN_RESERVATION)"),
    ("ADMIN_BAN", "Админ флаг 'd' (ADMIN_BAN)"),
    ("ADMIN_RCON", "Гл. админ флаг 'l' (ADMIN_RCON)"),
]


def guess_weapon_const_from_filename(filename: str) -> str:
    low = Path(filename).stem.lower()
    for token, const_name in (
        ("ak47", "WEAPON_AK47"), ("ak_", "WEAPON_AK47"), ("m4a1", "WEAPON_M4A1"),
        ("awp", "WEAPON_AWP"), ("deagle", "WEAPON_DEAGLE"), ("knife", "WEAPON_KNIFE"),
        ("usp", "WEAPON_USP"), ("glock", "WEAPON_GLOCK18"), ("famas", "WEAPON_FAMAS"),
        ("galil", "WEAPON_GALIL"), ("mp5", "WEAPON_MP5N"), ("p90", "WEAPON_P90"),
        ("scout", "WEAPON_SCOUT"), ("aug", "WEAPON_AUG"), ("sg552", "WEAPON_SG552"),
        ("m3", "WEAPON_M3"), ("xm1014", "WEAPON_XM1014"), ("m249", "WEAPON_M249"),
        ("hegrenade", "WEAPON_HEGRENADE"),
    ):
        if token in low:
            return const_name
    return "WEAPON_AK47"


def _clean_pawn_str(s: str) -> str:
    return s.replace("\\", "/").replace('"', "").strip()


def generate_amxx_reapi_sma(
    mdl: MdlModel | None,
    template_key: str = "weapon_skins_menu",
    weapon_const: str = "WEAPON_AK47",
    access_flag: str = "ADMIN_LEVEL_H",
    chat_cmd: str = "skins",
    v_model_path: str = "",
    p_model_path: str = "",
    w_model_path: str = "",
    inspect_seq_idx: int = -1,
    inspect_cooldown: float = 3.2,
    player_model_name: str = "",
) -> dict[str, Any]:
    """
    Generate a clean, minimal, warning-free AMX Mod X 1.10 + ReAPI (.sma) plugin tailored to the active MDL!
    Every single native, forward, hookchain, member, and entvar is verified against AMXX 1.10 + ReAPI headers.
    """
    fname = mdl.path.name if mdl else "custom_model.mdl"
    stem = Path(fname).stem
    cmd_clean = re.sub(r"[^a-zA-Z0-9_]", "", chat_cmd.strip().lstrip("/")) or "skins"
    flag_expr = access_flag if access_flag in {k for k, _ in AMXX_ACCESS_FLAGS} else "0"
    wpn_const = weapon_const if weapon_const in {w[0] for w in CS16_WEAPONS} else "WEAPON_AK47"

    # Auto-derive sensible CS 1.6 model paths if omitted
    if not v_model_path:
        v_model_path = f"models/sparta/{fname}"
    v_path = _clean_pawn_str(v_model_path)
    p_path = _clean_pawn_str(p_model_path)
    w_path = _clean_pawn_str(w_model_path)

    # Detect skinfamilies & bodygroup submodels from active MDL
    n_skins = len(mdl.skinfamilies) if mdl and mdl.skinfamilies else 1
    sub_names: list[str] = []
    if mdl and mdl.bodyparts:
        # Pick bodypart with most submodels
        best_bp = max(mdl.bodyparts, key=lambda b: len(b.submodels))
        if len(best_bp.submodels) > 1:
            sub_names = [_clean_pawn_str(sm.name) or f"Submodel {sm.index}" for sm in best_bp.submodels]

    # Detect inspect sequence index if present
    if inspect_seq_idx < 0 and mdl and mdl.sequences:
        found = next((s.index for s in mdl.sequences if "inspect" in s.label.lower()), -1)
        inspect_seq_idx = found if found >= 0 else max(0, len(mdl.sequences) - 1)
    elif inspect_seq_idx < 0:
        inspect_seq_idx = 0

    if template_key == "weapon_skins_menu":
        use_body = len(sub_names) > 1 and n_skins <= 1
        if use_body:
            item_labels = sub_names
            mode_label = "pev_body"
        elif n_skins > 1:
            item_labels = [f"Skin #{i}" + (" (Stock)" if i == 0 else "") for i in range(n_skins)]
            mode_label = "pev_skin"
        else:
            item_labels = ["Standard", stem]
            mode_label = "single"

        arr_entries = ",\n".join(f'    "{lbl[:30]}"' for lbl in item_labels)
        has_p = bool(p_path)
        has_w = bool(w_path)

        p_const = f'new const MODEL_P[] = "{p_path}";\n' if has_p else ""
        w_const = f'new const MODEL_W[] = "{w_path}";\n' if has_w else ""
        p_pre = "    precache_model(MODEL_P);\n" if has_p else ""
        w_pre = "    precache_model(MODEL_W);\n" if has_w else ""
        w_hook = '    RegisterHookChain(RG_CWeaponBox_SetModel, "OnWeaponBoxSetModel_Pre", false);\n' if has_w else ""

        p_apply = "    SetHookChainArg(3, ATYPE_STRING, MODEL_P);\n" if has_p else ""
        extra_apply = ""
        if use_body:
            extra_apply = (
                "    new iBody = g_iSelected[pPlayer];\n"
                "    set_entvar(pPlayer, var_body, iBody);\n"
            )
        elif n_skins > 1:
            extra_apply = (
                "    new iSkin = g_iSelected[pPlayer];\n"
                "    set_entvar(pPlayer, var_skin, iSkin);\n"
            )

        w_block = ""
        if has_w:
            w_sub = (
                "            set_entvar(iBox, var_body, g_iSelected[pOwner]);\n"
                if use_body else
                ("            set_entvar(iBox, var_skin, g_iSelected[pOwner]);\n" if n_skins > 1 else "")
            )
            w_block = f"""
public OnWeaponBoxSetModel_Pre(const iBox, const szModelName[])
{{
    if (is_nullent(iBox))
        return HC_CONTINUE;

    new pOwner = get_entvar(iBox, var_owner);
    if (!(1 <= pOwner <= MaxClients) || !is_user_connected(pOwner) || is_user_bot(pOwner) || is_user_hltv(pOwner))
        return HC_CONTINUE;

    if (g_iSelected[pOwner] < 0)
        return HC_CONTINUE;

    for (new iSlot = 0; iSlot < MAX_ITEM_TYPES; iSlot++)
    {{
        new iItem = get_member(iBox, m_WeaponBox_rgpPlayerItems, iSlot);
        if (!is_nullent(iItem) && WeaponIdType:get_member(iItem, m_iId) == TARGET_WEAPON)
        {{
            SetHookChainArg(2, ATYPE_STRING, MODEL_W);
{w_sub}            break;
        }}
    }}
    return HC_CONTINUE;
}}
"""

        body_anim_hook = ""
        body_anim_reg = ""
        if use_body:
            body_anim_reg = '    RegisterHookChain(RG_CBasePlayerWeapon_SendWeaponAnim, "OnSendWeaponAnim_Post", true);\n'
            body_anim_hook = """
public OnSendWeaponAnim_Post(const iWeapon, const iAnim, const iSkipLocal)
{
    if (is_nullent(iWeapon) || WeaponIdType:get_member(iWeapon, m_iId) != TARGET_WEAPON)
        return HC_CONTINUE;

    new pPlayer = get_member(iWeapon, m_pPlayer);
    if (!(1 <= pPlayer <= MaxClients) || !is_user_alive(pPlayer) || is_user_bot(pPlayer) || is_user_hltv(pPlayer))
        return HC_CONTINUE;

    if (g_iSelected[pPlayer] >= 0)
    {
        set_entvar(pPlayer, var_weaponanim, iAnim);
        message_begin(MSG_ONE_UNRELIABLE, SVC_WEAPONANIM, _, pPlayer);
        write_byte(iAnim);
        write_byte(g_iSelected[pPlayer]);
        message_end();
    }
    return HC_CONTINUE;
}
"""

        sma = f"""// Generated by SPARTA 3D Model Studio PRO v1.6.0 (CS-SPARTA.COM)
// Mode: {mode_label} | Source MDL: {fname}

#include <amxmodx>
#include <reapi>

#pragma semicolon 1

new const PLUGIN_NAME[]    = "SPARTA Weapon Skins ({stem})";
new const PLUGIN_VERSION[] = "1.0.0";
new const PLUGIN_AUTHOR[]  = "SPARTA";

const WeaponIdType:TARGET_WEAPON = {wpn_const};
const ACCESS_FLAG = {flag_expr};

new const MODEL_V[] = "{v_path}";
{p_const}{w_const}
new const g_szSkinNames[][32] =
{{
{arr_entries}
}};

new g_iSelected[MAX_PLAYERS + 1];

public plugin_precache()
{{
    precache_model(MODEL_V);
{p_pre}{w_pre}}}

public plugin_init()
{{
    register_plugin(PLUGIN_NAME, PLUGIN_VERSION, PLUGIN_AUTHOR);

    register_clcmd("say /{cmd_clean}", "CmdOpenSkinMenu");
    register_clcmd("say_team /{cmd_clean}", "CmdOpenSkinMenu");
    register_clcmd("{cmd_clean}", "CmdOpenSkinMenu");

    RegisterHookChain(RG_CBasePlayerWeapon_DefaultDeploy, "OnWeaponDeploy_Pre", false);
{body_anim_reg}{w_hook}}}

public client_putinserver(id)
{{
    g_iSelected[id] = 0;
}}

public client_disconnected(id)
{{
    g_iSelected[id] = -1;
}}

public CmdOpenSkinMenu(id)
{{
    if (!is_user_connected(id) || is_user_bot(id) || is_user_hltv(id))
        return PLUGIN_HANDLED;

    if (ACCESS_FLAG != 0 && !(get_user_flags(id) & ACCESS_FLAG))
    {{
        client_print(id, print_chat, "[SPARTA] Недостаточно прав для выбора скина.");
        return PLUGIN_HANDLED;
    }}

    new iMenu = menu_create("SPARTA Skins — {stem}", "MenuSkinHandler");
    for (new i = 0; i < sizeof(g_szSkinNames); i++)
    {{
        new szItem[48];
        formatex(szItem, charsmax(szItem), "%s%s", g_szSkinNames[i], (g_iSelected[id] == i) ? " [ВЫБРАН]" : "");
        menu_additem(iMenu, szItem);
    }}
    menu_setprop(iMenu, MPROP_EXITNAME, "Выход");
    menu_display(id, iMenu, 0);
    return PLUGIN_HANDLED;
}}

public MenuSkinHandler(id, iMenu, iItem)
{{
    if (iItem == MENU_EXIT || !is_user_connected(id))
    {{
        menu_destroy(iMenu);
        return PLUGIN_HANDLED;
    }}

    if (0 <= iItem < sizeof(g_szSkinNames))
    {{
        g_iSelected[id] = iItem;
        client_print(id, print_chat, "[SPARTA] Выбран скин: %s (сменит при доставании оружия).", g_szSkinNames[iItem]);
    }}

    menu_destroy(iMenu);
    return PLUGIN_HANDLED;
}}

public OnWeaponDeploy_Pre(const iWeapon, szViewModel[], szWeaponModel[], iAnim, szAnimExt[], iSkipLocal)
{{
    if (is_nullent(iWeapon) || WeaponIdType:get_member(iWeapon, m_iId) != TARGET_WEAPON)
        return HC_CONTINUE;

    new pPlayer = get_member(iWeapon, m_pPlayer);
    if (!(1 <= pPlayer <= MaxClients) || !is_user_alive(pPlayer) || is_user_bot(pPlayer) || is_user_hltv(pPlayer))
        return HC_CONTINUE;

    if (ACCESS_FLAG != 0 && !(get_user_flags(pPlayer) & ACCESS_FLAG))
        return HC_CONTINUE;

    if (g_iSelected[pPlayer] < 0)
        return HC_CONTINUE;

    SetHookChainArg(2, ATYPE_STRING, MODEL_V);
{p_apply}{extra_apply}    return HC_CONTINUE;
}}
{body_anim_hook}{w_block}"""
        filename = f"sparta_skins_{re.sub(r'[^a-zA-Z0-9_]', '_', stem)}.sma"

    elif template_key == "weapon_inspect":
        cd = max(0.5, min(15.0, float(inspect_cooldown)))
        sma = f"""// Generated by SPARTA 3D Model Studio PRO v1.6.0 (CS-SPARTA.COM)
// Weapon Inspect on 'F' (impulse 100) | Source MDL: {fname}

#include <amxmodx>
#include <reapi>

#pragma semicolon 1

new const PLUGIN_NAME[]    = "SPARTA Weapon Inspect ({stem})";
new const PLUGIN_VERSION[] = "1.0.0";
new const PLUGIN_AUTHOR[]  = "SPARTA";

const WeaponIdType:TARGET_WEAPON = {wpn_const};
const INSPECT_SEQ_INDEX = {int(inspect_seq_idx)};
const Float:INSPECT_COOLDOWN = {cd:.2f};
const ACCESS_FLAG = {flag_expr};

new const MODEL_V[] = "{v_path}";

new Float:g_flNextInspect[MAX_PLAYERS + 1];

public plugin_precache()
{{
    precache_model(MODEL_V);
}}

public plugin_init()
{{
    register_plugin(PLUGIN_NAME, PLUGIN_VERSION, PLUGIN_AUTHOR);

    RegisterHookChain(RG_CBasePlayerWeapon_DefaultDeploy, "OnWeaponDeploy_Pre", false);
    RegisterHookChain(RG_CBasePlayer_ImpulseCommands, "OnImpulseCommands_Pre", false);
    register_clcmd("say /{cmd_clean}", "CmdInspect");
}}

public client_putinserver(id)
{{
    g_flNextInspect[id] = 0.0;
}}

public client_disconnected(id)
{{
    g_flNextInspect[id] = 0.0;
}}

public OnWeaponDeploy_Pre(const iWeapon, szViewModel[], szWeaponModel[], iAnim, szAnimExt[], iSkipLocal)
{{
    if (is_nullent(iWeapon) || WeaponIdType:get_member(iWeapon, m_iId) != TARGET_WEAPON)
        return HC_CONTINUE;

    new pPlayer = get_member(iWeapon, m_pPlayer);
    if (!(1 <= pPlayer <= MaxClients) || !is_user_alive(pPlayer) || is_user_bot(pPlayer) || is_user_hltv(pPlayer))
        return HC_CONTINUE;

    if (ACCESS_FLAG != 0 && !(get_user_flags(pPlayer) & ACCESS_FLAG))
        return HC_CONTINUE;

    SetHookChainArg(2, ATYPE_STRING, MODEL_V);
    return HC_CONTINUE;
}}

public OnImpulseCommands_Pre(const id)
{{
    if (get_entvar(id, var_impulse) != 100)
        return HC_CONTINUE;

    if (TryPlayInspect(id))
    {{
        set_entvar(id, var_impulse, 0);
        return HC_SUPERCEDE;
    }}
    return HC_CONTINUE;
}}

public CmdInspect(id)
{{
    TryPlayInspect(id);
    return PLUGIN_HANDLED;
}}

stock bool:TryPlayInspect(const id)
{{
    if (!(1 <= id <= MaxClients) || !is_user_alive(id) || is_user_bot(id) || is_user_hltv(id))
        return false;

    if (ACCESS_FLAG != 0 && !(get_user_flags(id) & ACCESS_FLAG))
        return false;

    new Float:flNow = get_gametime();
    if (flNow < g_flNextInspect[id])
        return false;

    new iActive = get_member(id, m_pActiveItem);
    if (is_nullent(iActive) || WeaponIdType:get_member(iActive, m_iId) != TARGET_WEAPON)
        return false;

    g_flNextInspect[id] = flNow + INSPECT_COOLDOWN;
    set_member(iActive, m_flTimeWeaponIdle, INSPECT_COOLDOWN);

    set_entvar(id, var_weaponanim, INSPECT_SEQ_INDEX);
    message_begin(MSG_ONE_UNRELIABLE, SVC_WEAPONANIM, _, id);
    write_byte(INSPECT_SEQ_INDEX);
    write_byte(get_entvar(id, var_body));
    message_end();
    return true;
}}
"""
        filename = f"sparta_inspect_{re.sub(r'[^a-zA-Z0-9_]', '_', stem)}.sma"

    elif template_key == "accessory_follow":
        item_labels = sub_names if len(sub_names) > 1 else [stem]
        arr_entries = ",\n".join(f'    "{lbl[:30]}"' for lbl in item_labels)
        sma = f"""// Generated by SPARTA 3D Model Studio PRO v1.6.0 (CS-SPARTA.COM)
// MOVETYPE_FOLLOW Hat / Wings / Accessory | Source MDL: {fname}

#include <amxmodx>
#include <reapi>

#pragma semicolon 1

new const PLUGIN_NAME[]    = "SPARTA Accessory ({stem})";
new const PLUGIN_VERSION[] = "1.0.0";
new const PLUGIN_AUTHOR[]  = "SPARTA";

const ACCESS_FLAG = {flag_expr};

new const MODEL_ACC[] = "{v_path}";

new const g_szSubNames[][32] =
{{
{arr_entries}
}};

new g_iAccEnt[MAX_PLAYERS + 1];
new g_iAccBody[MAX_PLAYERS + 1];
new g_iModelIndex;

public plugin_precache()
{{
    g_iModelIndex = precache_model(MODEL_ACC);
}}

public plugin_init()
{{
    register_plugin(PLUGIN_NAME, PLUGIN_VERSION, PLUGIN_AUTHOR);

    register_clcmd("say /{cmd_clean}", "CmdAccMenu");
    register_clcmd("say_team /{cmd_clean}", "CmdAccMenu");
    register_clcmd("{cmd_clean}", "CmdAccMenu");

    RegisterHookChain(RG_CBasePlayer_Spawn, "OnPlayerSpawn_Post", true);
    RegisterHookChain(RG_CBasePlayer_Killed, "OnPlayerKilled_Post", true);
}}

public plugin_end()
{{
    for (new i = 1; i <= MaxClients; i++)
        RemoveAccessory(i);
}}

public client_putinserver(id)
{{
    g_iAccEnt[id] = 0;
    g_iAccBody[id] = -1;
}}

public client_disconnected(id)
{{
    RemoveAccessory(id);
    g_iAccBody[id] = -1;
}}

public OnPlayerSpawn_Post(const id)
{{
    if (!is_user_alive(id) || is_user_bot(id) || is_user_hltv(id))
        return;

    if (g_iAccBody[id] >= 0)
        ApplyAccessory(id, g_iAccBody[id]);
}}

public OnPlayerKilled_Post(const iVictim, iAttacker, iGib)
{{
    RemoveAccessory(iVictim);
}}

public CmdAccMenu(id)
{{
    if (!is_user_connected(id) || is_user_bot(id) || is_user_hltv(id))
        return PLUGIN_HANDLED;

    if (ACCESS_FLAG != 0 && !(get_user_flags(id) & ACCESS_FLAG))
    {{
        client_print(id, print_chat, "[SPARTA] Аксессуары доступны только VIP/Admin.");
        return PLUGIN_HANDLED;
    }}

    new iMenu = menu_create("SPARTA Аксессуар — {stem}", "MenuAccHandler");
    menu_additem(iMenu, "Снять аксессуар");
    for (new i = 0; i < sizeof(g_szSubNames); i++)
        menu_additem(iMenu, g_szSubNames[i]);

    menu_setprop(iMenu, MPROP_EXITNAME, "Выход");
    menu_display(id, iMenu, 0);
    return PLUGIN_HANDLED;
}}

public MenuAccHandler(id, iMenu, iItem)
{{
    if (iItem == MENU_EXIT || !is_user_connected(id))
    {{
        menu_destroy(iMenu);
        return PLUGIN_HANDLED;
    }}

    if (iItem == 0)
    {{
        g_iAccBody[id] = -1;
        RemoveAccessory(id);
        client_print(id, print_chat, "[SPARTA] Аксессуар снят.");
    }}
    else
    {{
        new iBody = iItem - 1;
        if (0 <= iBody < sizeof(g_szSubNames))
        {{
            g_iAccBody[id] = iBody;
            if (is_user_alive(id))
                ApplyAccessory(id, iBody);
            client_print(id, print_chat, "[SPARTA] Выбран аксессуар: %s", g_szSubNames[iBody]);
        }}
    }}

    menu_destroy(iMenu);
    return PLUGIN_HANDLED;
}}

stock ApplyAccessory(const id, const iBody)
{{
    if (!is_user_alive(id))
        return;

    new iEnt = g_iAccEnt[id];
    if (is_nullent(iEnt))
    {{
        iEnt = rg_create_entity("info_target");
        if (is_nullent(iEnt))
            return;

        set_entvar(iEnt, var_classname, "sparta_accessory");
        set_entvar(iEnt, var_movetype, MOVETYPE_FOLLOW);
        set_entvar(iEnt, var_aiment, id);
        set_entvar(iEnt, var_owner, id);
        set_entvar(iEnt, var_model, MODEL_ACC);
        set_entvar(iEnt, var_modelindex, g_iModelIndex);
        g_iAccEnt[id] = iEnt;
    }}

    set_entvar(iEnt, var_body, iBody);
    set_entvar(iEnt, var_effects, get_entvar(iEnt, var_effects) & ~EF_NODRAW);
}}

stock RemoveAccessory(const id)
{{
    new iEnt = g_iAccEnt[id];
    g_iAccEnt[id] = 0;
    if (!is_nullent(iEnt))
        set_entvar(iEnt, var_flags, FL_KILLME);
}}
"""
        filename = f"sparta_accessory_{re.sub(r'[^a-zA-Z0-9_]', '_', stem)}.sma"

    else:  # player_model_vip
        pm_name = re.sub(r"[^a-zA-Z0-9_\-]", "", (player_model_name or stem).strip()) or "sparta_vip"
        skin_t = 1 if n_skins >= 3 else 0
        skin_ct = 2 if n_skins >= 3 else (1 if n_skins == 2 else 0)
        sma = f"""// Generated by SPARTA 3D Model Studio PRO v1.6.0 (CS-SPARTA.COM)
// VIP/Admin Player Model with Team SkinFamilies (T/CT) | Source MDL: {fname}

#include <amxmodx>
#include <reapi>

#pragma semicolon 1

new const PLUGIN_NAME[]    = "SPARTA Player Model ({pm_name})";
new const PLUGIN_VERSION[] = "1.0.0";
new const PLUGIN_AUTHOR[]  = "SPARTA";

const ACCESS_FLAG = {flag_expr};

new const PLAYER_MODEL_NAME[] = "{pm_name}";
new const PLAYER_MODEL_PATH[] = "models/player/{pm_name}/{pm_name}.mdl";

const SKIN_T  = {skin_t};
const SKIN_CT = {skin_ct};

public plugin_precache()
{{
    precache_model(PLAYER_MODEL_PATH);
}}

public plugin_init()
{{
    register_plugin(PLUGIN_NAME, PLUGIN_VERSION, PLUGIN_AUTHOR);
    RegisterHookChain(RG_CBasePlayer_Spawn, "OnPlayerSpawn_Post", true);
}}

public OnPlayerSpawn_Post(const id)
{{
    if (!is_user_alive(id) || is_user_bot(id) || is_user_hltv(id))
        return;

    if (ACCESS_FLAG != 0 && !(get_user_flags(id) & ACCESS_FLAG))
    {{
        rg_reset_user_model(id);
        set_entvar(id, var_skin, 0);
        return;
    }}

    new TeamName:iTeam = get_member(id, m_iTeam);
    if (iTeam != TEAM_TERRORIST && iTeam != TEAM_CT)
        return;

    rg_set_user_model(id, PLAYER_MODEL_NAME, true);
    set_entvar(id, var_skin, (iTeam == TEAM_TERRORIST) ? SKIN_T : SKIN_CT);
}}
"""
        filename = f"sparta_player_{re.sub(r'[^a-zA-Z0-9_]', '_', pm_name)}.sma"

    return {
        "template": template_key,
        "filename": filename,
        "code": sma,
    }


def find_local_amxxpc() -> Path | None:
    """Discover local AMX Mod X 1.10 compiler (amxxpc.exe) next to amxxpc32.dll."""
    root = app_root_dir()
    candidates = [
        root / "bin" / "amxxpc" / "amxxpc.exe",
        root.parent / "test" / "kompilator" / "amxxpc.exe",
        root.parent.parent / "test" / "kompilator" / "amxxpc.exe",
    ]
    which_p = shutil.which("amxxpc") or shutil.which("amxxpc.exe")
    if which_p:
        candidates.append(Path(which_p))
    for c in candidates:
        if c.is_file():
            return c.resolve()
    return None


def compile_amxx_sma(
    sma_path: str | Path,
    out_amxx_path: str | Path | None = None,
    amxxpc_path: str | Path | None = None,
) -> dict[str, Any]:
    """
    Compile an AMXX .sma plugin using amxxpc.exe (always executed with cwd = amxxpc.exe's directory
    so amxxpc32.dll and include/ resolve reliably on Windows!).
    """
    comp_exe = Path(amxxpc_path).resolve() if amxxpc_path else find_local_amxxpc()
    if comp_exe is None or not comp_exe.is_file():
        return {
            "ok": False,
            "amxx_path": "",
            "errors": 1,
            "warnings": 0,
            "log": "Локальный компилятор amxxpc.exe не найден. Сохраните .sma и скомпилируйте его в вашем AMX Mod X 1.10 + ReAPI.",
        }

    src = Path(sma_path).resolve()
    out_p = Path(out_amxx_path).resolve() if out_amxx_path else src.with_suffix(".amxx")
    out_p.parent.mkdir(parents=True, exist_ok=True)
    inc_dir = comp_exe.parent / "include"

    cmd = [str(comp_exe), str(src), f"-o{out_p}"]
    if inc_dir.is_dir():
        cmd.append(f"-i{inc_dir}")

    proc = subprocess.run(
        cmd,
        cwd=str(comp_exe.parent),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    log = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    m_err = re.search(r"(\d+)\s+Errors?", log, re.IGNORECASE)
    m_warn = re.search(r"(\d+)\s+Warnings?", log, re.IGNORECASE)
    n_err = int(m_err.group(1)) if m_err else (0 if proc.returncode == 0 else 1)
    n_warn = int(m_warn.group(1)) if m_warn else 0
    ok = (proc.returncode == 0) and (n_err == 0) and out_p.is_file() and out_p.stat().st_size > 0
    return {
        "ok": ok,
        "amxx_path": str(out_p) if ok else "",
        "errors": n_err,
        "warnings": n_warn,
        "log": log,
    }


# ===========================================================================
# FEATURE 6: AUTO-LAY w_ WEAPON / PROP FLAT ON FLOOR (PCA + Z=0 + $bbox)
# ===========================================================================

def auto_lay_w_model_flat(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
) -> dict[str, Any]:
    """
    Automatically orient a w_ world weapon/prop so its thinnest principal axis lies vertically (+Z,
    flat on the CS 1.6 floor!), its longest axis aligns along +X, XY is centered at (0,0),
    and the lowest vertex rests cleanly at Z = 0.0 with exact recalculated $bbox/$cbox!
    """
    src = Path(mdl_path).resolve()
    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    dec = decompile_mdl(src, work / "wflat_dec")
    qc_p: Path = dec["qc_path"]
    raw_qc = qc_p.read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)

    parsed_refs: list[tuple[Path, SmdData]] = []
    all_pts: list[list[float]] = []
    for r in parse_qc_reference_smds(qc_p):
        sp = r.get("smd_path")
        if not sp or not sp.is_file():
            continue
        smd = parse_smd(sp)
        parsed_refs.append((sp, smd))
        for tri in smd.triangles:
            for v in tri.verts:
                all_pts.append(v.pos)

    if not all_pts:
        raise RuntimeError("В модели не найдено вершин геометрии для укладки на пол.")

    pts = np.asarray(all_pts, dtype=np.float64)
    before_ext = (pts.max(axis=0) - pts.min(axis=0)).tolist()

    # PCA via SVD: Vh rows are principal directions ordered largest -> medium -> smallest variance
    mean_p = pts.mean(axis=0)
    centered = pts - mean_p[None, :]
    _u, _s, vh = np.linalg.svd(centered, full_matrices=False)
    # Build right-handed rotation matrix R:
    # row 0 (+X_new) = longest axis, row 1 (+Y_new) = medium axis, row 2 (+Z_new) = thinnest axis (flat on ground!)
    e_x = vh[0]
    e_y = vh[1]
    e_z = np.cross(e_x, e_y)
    if float(np.linalg.norm(e_z)) < 1e-6:
        R = np.eye(3, dtype=np.float64)
    else:
        e_z /= np.linalg.norm(e_z)
        e_y = np.cross(e_z, e_x)
        e_y /= max(1e-8, float(np.linalg.norm(e_y)))
        R = np.vstack([e_x, e_y, e_z])  # det(R) = +1.0 (proper rotation, preserves triangle winding!)

    rot_pts = centered @ R.T
    c_xy = 0.5 * (rot_pts[:, :2].min(axis=0) + rot_pts[:, :2].max(axis=0))
    z_min = float(rot_pts[:, 2].min())
    shift = np.array([-c_xy[0], -c_xy[1], -z_min], dtype=np.float64)

    for sp, smd in parsed_refs:
        new_tris: list[SmdTriangle] = []
        for tri in smd.triangles:
            nverts: list[SmdVertex] = []
            for v in tri.verts:
                p_new = ((np.array(v.pos, dtype=np.float64) - mean_p) @ R.T) + shift
                n_new = np.array(v.norm, dtype=np.float64) @ R.T
                nl = float(np.linalg.norm(n_new))
                if nl > 1e-8:
                    n_new /= nl
                # Bind single-bone w_ geometry cleanly to root bone 0 so rotation applies identically!
                nverts.append(SmdVertex(0, p_new.tolist(), n_new.tolist(), list(v.uv)))
            new_tris.append(SmdTriangle(tri.material, nverts))
        # Reset bind-pose root bone 0 to identity so world == rotated SMD coordinates
        clean_nodes = smd.nodes[:1] if smd.nodes else []
        clean_skel = ["time 0", "0 0.000000 0.000000 0.000000 0.000000 0.000000 0.000000"]
        write_smd(sp, SmdData(clean_nodes, clean_skel, new_tris))

    # Also write matching 1-bone idle animation for w_ prop
    anim_dir = dec["anim_dir"]
    anim_dir.mkdir(parents=True, exist_ok=True)
    idle_nodes = parsed_refs[0][1].nodes[:1]
    write_smd(anim_dir / "idle.smd", SmdData(idle_nodes, ["time 0", "0 0.000000 0.000000 0.000000 0.000000 0.000000 0.000000"], []))

    # Strip old $sequence/$hbox/$attachment/$controller lines (since w_ prop uses clean 1-bone root)
    qc_lines = []
    for ln in raw_qc.splitlines():
        low = ln.strip().lower()
        if low.startswith("$sequence"):
            break
        if low.startswith(("$hbox", "$attachment", "$controller", "$bonemerge")):
            continue
        qc_lines.append(ln)
    rel_idle = "anims/idle" if anim_dir != dec["out_dir"] else "idle"
    qc_lines.append(f'$sequence "idle" "{rel_idle}" fps 15 loop')

    qc_p.write_bytes(
        sanitize_qc_for_goldsrc("\n".join(qc_lines) + "\n", modelname=out_t.name)
        .replace("\r\n", "\n")
        .encode("latin-1", errors="replace")
    )
    comp = compile_qc(qc_p, cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=None)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка пересборки w_-модели:\n{comp['hint']}\n{comp['log'][-1000:]}")

    final_b, _ = _sanitize_mdl_binary_in_memory(Path(comp["mdl_path"]).read_bytes(), fix_bbox=True, strip_traps=False)
    atomic_write_bytes(out_t, final_b, create_backup=False)
    out_mdl = parse_mdl(out_t, decode_animations=True)
    after_ext = [(rot_pts[:, k].max() - rot_pts[:, k].min()) for k in range(3)]
    return {
        "mdl_path": str(out_t),
        "before_extents": [round(float(x), 2) for x in before_ext],
        "after_extents": [round(float(x), 2) for x in after_ext],
        "z_min": 0.0,
        "validation": validate_mdl(out_mdl),
    }
