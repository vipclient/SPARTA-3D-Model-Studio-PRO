"""v3.5.0 Feature #2: Seasonal BSP Map & WAD3 Texture Reskinner (Winter/Snow, Cyberpunk/Neon, Halloween, Jungle, Desert)!

Pairs directly with v3.4.0's LUMP_LIGHTING grader + env_snow + Skybox so server owners can transform
`de_dust2.bsp` into a real snow-covered `de_dust2_winter.bsp` in ~5 seconds WITHOUT Valve Hammer Editor!

Safety rules strictly enforced:
  - NEVER touches `{`-masked transparent grates/fences, `+0..+9` animated sequences, `!water`,
    `sky`, `aaatrigger`, `clip`, `origin`, `hint`, `skip`, `null`, `scroll`, or `bevel` tool textures!
  - Embeds all 4 GoldSrc mipmaps + clean 256-color palette cleanly into `LUMP_TEXTURES` (works even
    if original textures lived in external `cs_dust.wad` / `halflife.wad`!).
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from sparta_studio.app_info import atomic_write_bytes
from sparta_studio.core.v30_bsp_studio import (
    BSP_VERSION_GOLDSRC,
    LUMP_ENTITIES,
    LUMP_TEXTURES,
    NUM_LUMPS,
    _image_to_bsp_miptex_bytes,
    parse_bsp_v30,
)
from sparta_studio.core.v34_bsp_advanced import (
    LUMP_LIGHTING,
    _ent_get,
    _ent_set,
    grade_bsp_lightmap_bytes,
    parse_bsp_entities,
    serialize_bsp_entities,
)
from sparta_studio.core.wad3 import WAD3_TYPE_MIPTEX, Wad3Entry, build_wad3, parse_wad3


SEASONAL_THEMES: dict[str, dict[str, Any]] = {
    "winter_snow": {
        "name_ru": "❄️ Зима / Снег и иней (Новый год)",
        "lightmap_preset": "winter_cold",
        "weather": "snow",
        "sky": "snow",
        "hint_ru": "Превращает песок, землю, траву и крыши в хрустящий снег с морозным оттенком, аккуратно сохраняя ящики и двери!",
    },
    "night_cyber": {
        "name_ru": "🌃 Киберпанк / Неон-ночь",
        "lightmap_preset": "night_moon",
        "weather": "keep",
        "sky": "backalley",
        "hint_ru": "Глубокий тёмно-синий хай-тек камень с холодным неоновым контрастом для ночных и футуристических серверов.",
    },
    "halloween": {
        "name_ru": "🎃 Хэллоуин / Мрак и осень",
        "lightmap_preset": "horror_crimson",
        "weather": "keep",
        "sky": "dusk",
        "hint_ru": "Мрачные готические стены и осенне-багровые оттенки для Хэллоуин-ивента или Zombie Mod.",
    },
    "jungle_moss": {
        "name_ru": "🌿 Джунгли / Заросший мох",
        "lightmap_preset": "twilight",
        "weather": "rain",
        "sky": "forest",
        "hint_ru": "Покрывает землю и старый камень влажным мхом и зеленью джунглей — отлично смотрится с дождём.",
    },
    "desert_gold": {
        "name_ru": "🏜 Золотая пустыня / Песчаник",
        "lightmap_preset": "sunset_gold",
        "weather": "none",
        "sky": "desert",
        "hint_ru": "Тёплый солнечный песчаник и выгоревший камень в духе классического Востока.",
    },
}

_PROTECTED_TOOL_EXACT = {
    "sky", "aaatrigger", "clip", "origin", "hint", "skip", "null", "bevel", "nodraw", "black", "white",
}
_WOOD_METAL_HINTS = ("crate", "box", "wood", "door", "metal", "iron", "steel", "sign", "poster", "decal", "logo", "banner")
_GROUND_HINTS = ("sand", "ground", "floor", "dirt", "grass", "soil", "road", "path", "gravel", "dust", "snow", "mud", "roof", "rock", "stone", "sandwall")


def is_bsp_texture_protected(tex_name: str) -> bool:
    """Return True if a BSP/WAD texture must NOT be seasonally recolored (tool, masked, animated, water)."""
    nm = (tex_name or "").strip().lower()
    if not nm:
        return True
    if nm in _PROTECTED_TOOL_EXACT:
        return True
    if nm[0] in ("{", "+", "!", "*"):
        return True
    if any(tok in nm for tok in ("scroll", "water", "slime", "lava", "trigger", "clip", "sky", "laser", "glass")):
        return True
    return False


def preview_seasonal_texture(
    rgba: np.ndarray,
    tex_name: str,
    theme_key: str = "winter_snow",
    strength: float = 1.0,
) -> np.ndarray:
    """Apply seasonal/theme color transformation to a single GoldSrc texture RGBA array cleanly."""
    arr = np.asarray(rgba, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] < 3 or is_bsp_texture_protected(tex_name):
        return arr.copy()

    st = float(np.clip(strength, 0.0, 1.5))
    if st <= 0.01:
        return arr.copy()

    rgb = arr[..., :3].astype(np.float32) / 255.0
    luma = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    nm = tex_name.lower()
    is_wood_metal = any(k in nm for k in _WOOD_METAL_HINTS)
    is_ground = any(k in nm for k in _GROUND_HINTS)

    # Detect warm/sandy/earthy pixels (classic de_dust2 sand & walls) vs cool/dark pixels
    warmth = np.clip((rgb[..., 0] - rgb[..., 2]) * 1.6, 0.0, 1.0)
    greenness = np.clip((rgb[..., 1] - np.maximum(rgb[..., 0], rgb[..., 2])) * 2.2, 0.0, 1.0)

    if theme_key == "winter_snow":
        if is_wood_metal:
            # Gently frost crates & doors without erasing their wood/metal character!
            frost = np.stack([luma * 0.94 + 0.05, luma * 0.98 + 0.06, np.minimum(1.0, luma * 1.08 + 0.10)], axis=-1)
            out = rgb * (1.0 - 0.32 * st) + frost * (0.32 * st)
        else:
            # Ground / sand / grass / roofs -> crisp snowy albedo with ice-blue micro-shadows!
            snow_w = np.clip((0.78 if is_ground else 0.52) + 0.35 * warmth + 0.45 * greenness, 0.0, 1.0) * min(1.0, st)
            # Preserve fine pebble/brick texture contrast around bright snow level
            detail = luma - float(np.mean(luma))
            snow_luma = np.clip(0.76 + detail * 0.65 + (luma - 0.5) * 0.22, 0.38, 0.99)
            snow_rgb = np.stack([
                snow_luma * 0.93,
                snow_luma * 0.97,
                np.minimum(1.0, snow_luma * 1.05 + 0.04),
            ], axis=-1)
            out = rgb * (1.0 - snow_w[..., None]) + snow_rgb * snow_w[..., None]

    elif theme_key == "night_cyber":
        # Dark slate blue-violet base + subtle cyan accent on bright trims
        hi = np.clip((luma - 0.62) / 0.38, 0.0, 1.0) ** 1.6
        dark_stone = np.stack([luma * 0.34, luma * 0.44, np.minimum(1.0, luma * 0.72 + 0.06)], axis=-1)
        neon_edge = np.stack([hi * 0.20, hi * 0.88, hi * 1.00], axis=-1)
        target = np.clip(dark_stone + neon_edge * 0.45, 0.0, 1.0)
        w = min(1.0, st) * (0.55 if is_wood_metal else 0.85)
        out = rgb * (1.0 - w) + target * w

    elif theme_key == "halloween":
        # Gothic desaturated dark stone + eerie burnt-orange highlights
        gothic = np.stack([
            np.minimum(1.0, luma * 0.78 + warmth * 0.24),
            luma * 0.52 + warmth * 0.06,
            luma * 0.46,
        ], axis=-1)
        w = min(1.0, st) * (0.55 if is_wood_metal else 0.85)
        out = rgb * (1.0 - w) + gothic * w

    elif theme_key == "jungle_moss":
        # Overgrown mossy green tint on ground/stone, weathered dark wood on crates
        moss_amt = (0.72 if is_ground else 0.48) * min(1.0, st)
        if is_wood_metal:
            moss_amt *= 0.45
        moss = np.stack([luma * 0.48, np.minimum(1.0, luma * 0.86 + 0.06), luma * 0.42], axis=-1)
        out = rgb * (1.0 - moss_amt) + moss * moss_amt

    elif theme_key == "desert_gold":
        sand = np.stack([
            np.minimum(1.0, luma * 1.18 + 0.06),
            np.minimum(1.0, luma * 0.98 + 0.02),
            luma * 0.68,
        ], axis=-1)
        w = min(1.0, st) * (0.45 if is_wood_metal else 0.78)
        out = rgb * (1.0 - w) + sand * w

    else:
        out = rgb

    out_u8 = np.clip(np.round(out * 255.0), 0, 255).astype(np.uint8)
    if arr.shape[2] == 4:
        return np.concatenate([out_u8, arr[..., 3:4]], axis=2)
    return out_u8


def reskin_bsp_seasonal_binary(
    bsp_path: str | Path,
    out_bsp_path: str | Path,
    theme_key: str = "winter_snow",
    selected_tex_indices: list[int] | None = None,
    strength: float = 1.0,
    also_patch_lightmap: bool = True,
    also_add_weather: bool = True,
    also_set_sky: bool = True,
    extra_wad_dirs: list[Path] | None = None,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    1-Click Full Seasonal Map Conversion (e.g. `de_dust2.bsp` -> `de_dust2_winter.bsp`) WITHOUT Hammer!
    Recolors & embeds all selected map textures (4 mipmaps + 256-color palette) into LUMP_TEXTURES
    while optionally applying matching LUMP_LIGHTING, weather (`env_snow`/`env_rain`), and `skyname`!
    """
    src_p = Path(bsp_path).resolve()
    out_p = Path(out_bsp_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    theme = SEASONAL_THEMES.get(theme_key, SEASONAL_THEMES["winter_snow"])
    bsp = parse_bsp_v30(src_p, load_textures=True, extra_wad_dirs=extra_wad_dirs)
    data = bsp.raw_bytes

    tex_off, tex_len = bsp.lumps[LUMP_TEXTURES]
    num_tex = struct.unpack_from("<I", data, tex_off)[0]
    old_rels = [struct.unpack_from("<i", data, tex_off + 4 + i * 4)[0] for i in range(num_tex)]
    valid_offsets = sorted(set(r for r in old_rels if r >= 0))
    next_end = {ro: (valid_offsets[k + 1] if k + 1 < len(valid_offsets) else tex_len) for k, ro in enumerate(valid_offsets)}

    sel_set = set(selected_tex_indices) if selected_tex_indices is not None else None
    records: list[bytes | None] = []
    reskinned_count = 0
    skipped_protected = 0
    skipped_no_pixels = 0

    for i in range(num_tex):
        ro = old_rels[i]
        t = bsp.textures[i] if i < len(bsp.textures) else None
        should_reskin = (
            t is not None
            and (sel_set is None or i in sel_set)
            and not is_bsp_texture_protected(t.name)
            and t.rgba is not None
        )
        if t is not None and is_bsp_texture_protected(t.name):
            skipped_protected += 1
        elif t is not None and t.rgba is None:
            skipped_no_pixels += 1

        if should_reskin and t is not None and t.rgba is not None:
            new_rgba = preview_seasonal_texture(t.rgba, t.name, theme_key=theme_key, strength=strength)
            rec = _image_to_bsp_miptex_bytes(Image.fromarray(new_rgba, mode="RGBA"), t.name, t.width, t.height)
            records.append(rec)
            reskinned_count += 1
        elif ro < 0:
            records.append(None)
        else:
            raw_rec = data[tex_off + ro : tex_off + next_end[ro]]
            if len(raw_rec) % 4 != 0:
                raw_rec = raw_rec + b"\x00" * (4 - (len(raw_rec) % 4))
            records.append(raw_rec)

    # Assemble new LUMP_TEXTURES
    new_lump_tex = bytearray()
    new_lump_tex.extend(struct.pack("<I", num_tex))
    new_lump_tex.extend(b"\x00" * (num_tex * 4))
    for i, rec in enumerate(records):
        if rec is None:
            struct.pack_into("<i", new_lump_tex, 4 + i * 4, -1)
        else:
            while len(new_lump_tex) % 4 != 0:
                new_lump_tex.append(0)
            struct.pack_into("<i", new_lump_tex, 4 + i * 4, len(new_lump_tex))
            new_lump_tex.extend(rec)

    overrides: dict[int, bytes] = {LUMP_TEXTURES: bytes(new_lump_tex)}

    # Optional matching LUMP_LIGHTING
    lm_patched = False
    if also_patch_lightmap and theme.get("lightmap_preset"):
        lo, ll = bsp.lumps[LUMP_LIGHTING]
        if ll > 0:
            overrides[LUMP_LIGHTING] = grade_bsp_lightmap_bytes(data[lo : lo + ll], preset_key=theme["lightmap_preset"])
            lm_patched = True

    # Optional matching skyname & weather in LUMP_ENTITIES
    if also_add_weather or also_set_sky:
        entities = parse_bsp_entities(bsp.entities_text)
        dirty = False
        if also_set_sky and theme.get("sky"):
            for ent in entities:
                if _ent_get(ent, "classname").lower() == "worldspawn":
                    _ent_set(ent, "skyname", str(theme["sky"]))
                    dirty = True
                    break
        if also_add_weather and theme.get("weather") in ("snow", "rain", "none"):
            entities = [e for e in entities if _ent_get(e, "classname").lower() not in ("env_snow", "env_rain")]
            if theme["weather"] == "snow":
                entities.append([("classname", "env_snow")])
            elif theme["weather"] == "rain":
                entities.append([("classname", "env_rain")])
            dirty = True
        if dirty:
            overrides[LUMP_ENTITIES] = serialize_bsp_entities(entities)

    out_buf = bytearray(124)
    struct.pack_into("<i", out_buf, 0, BSP_VERSION_GOLDSRC)
    for li in range(NUM_LUMPS):
        while len(out_buf) % 4 != 0:
            out_buf.append(0)
        if li in overrides:
            l_bytes = overrides[li]
        else:
            lo, ll = bsp.lumps[li]
            l_bytes = data[lo : lo + ll] if ll > 0 else b""
        new_off = len(out_buf) if len(l_bytes) > 0 else 0
        out_buf.extend(l_bytes)
        struct.pack_into("<2i", out_buf, 4 + li * 8, new_off, len(l_bytes))

    atomic_write_bytes(out_p, bytes(out_buf), create_backup=create_backup)
    ver = parse_bsp_v30(out_p, load_textures=False)
    return {
        "ok": True,
        "bsp_path": str(out_p),
        "bsp_size": out_p.stat().st_size,
        "theme_key": theme_key,
        "reskinned_textures": reskinned_count,
        "skipped_protected": skipped_protected,
        "skipped_no_pixels": skipped_no_pixels,
        "lightmap_patched": lm_patched,
        "total_textures": len(ver.textures),
    }


def reskin_wad3_seasonal(
    wad_path: str | Path,
    out_wad_path: str | Path,
    theme_key: str = "winter_snow",
    strength: float = 1.0,
) -> dict[str, Any]:
    """Seasonally recolor an entire GoldSrc `.wad` archive while protecting tool/{masked}/+0..+9 textures."""
    src_p = Path(wad_path).resolve()
    out_p = Path(out_wad_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    entries = parse_wad3(src_p)
    new_entries: list[Wad3Entry] = []
    reskinned = 0
    for e in entries:
        if e.lump_type == WAD3_TYPE_MIPTEX and not is_bsp_texture_protected(e.name):
            rgba = e.to_rgba_array()
            new_rgba = preview_seasonal_texture(rgba, e.name, theme_key=theme_key, strength=strength)
            rgb = Image.fromarray(new_rgba[..., :3], mode="RGB")
            q = rgb.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
            pal = list(q.getpalette() or [0] * 768)[:768]
            pal.extend([0] * max(0, 768 - len(pal)))
            new_entries.append(Wad3Entry(e.name, e.lump_type, e.width, e.height, q.tobytes(), bytes(pal)))
            reskinned += 1
        else:
            new_entries.append(e)

    build_wad3(new_entries, out_p)
    return {
        "ok": True,
        "wad_path": str(out_p),
        "wad_size": out_p.stat().st_size,
        "total_entries": len(new_entries),
        "reskinned_count": reskinned,
    }
