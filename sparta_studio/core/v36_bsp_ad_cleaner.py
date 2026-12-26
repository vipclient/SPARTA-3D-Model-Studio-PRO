"""1-Click GoldSrc BSP v30 Ad Cleaner & Server Rebrander (v3.6.1 / Ad Cleaner Studio).

Automatically finds third-party ads on any CS 1.6 / Half-Life 1 .bsp map:
  1. Embedded / WAD ad textures (banners, logos, rotating prismatron slats)
  2. Exact 3D UV handedness detection (`dot(N, cross(S, T)) > 0`) to automatically mirror
     backface textures of rotating prismatron billboards (e.g. `sreklamamaps`) so your
     replacement text reads cleanly left-to-right in-game!
  3. Ad entities (`game_text` with URLs/promo, ad `env_sprite` / `cycler`, rotating ad managers)
  4. Ad lines inside companion `maps/<map>.txt` briefings + automatic `.res` cloning under
     the safe renamed `.bsp` (prevents `Your map differs from the server's` kicks!)
  5. Built-in Zero-Photoshop Server Banner Generator (5 clean GoldSrc-tuned styles)
  6. Single-pass binary BSP rebuild (replaces N textures + cleans LUMP_ENTITIES atomically
     in one pass, keeping all other 13 lumps bit-for-bit intact!).
"""

from __future__ import annotations

import math
import re
import shutil
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from sparta_studio.app_info import atomic_write_bytes
from sparta_studio.core.v30_bsp_studio import (
    BSP_VERSION_GOLDSRC,
    LUMP_ENTITIES,
    LUMP_FACES,
    LUMP_MODELS,
    LUMP_PLANES,
    LUMP_TEXINFO,
    LUMP_TEXTURES,
    NUM_LUMPS,
    BspMapData,
    _image_to_bsp_miptex_bytes,
    parse_bsp_v30,
)
from sparta_studio.core.v34_bsp_advanced import (
    export_bsp_res_and_zip,
    parse_bsp_entities,
    serialize_bsp_entities,
)
from sparta_studio.core.v35_bsp_seasonal_reskin import is_bsp_texture_protected

# Strong & medium keyword signals indicating an ad/logo/banner texture name
_AD_STRONG_TOKENS: tuple[str, ...] = (
    "reklama", "reklam", "rek_", "_rek", "banner", "baner", "advert", "adv_", "_adv",
    "promo", "maps16", "maps_16", "map16", "zakaz", "tme", "telegram", "vk_com", "vkcom",
    "discord", "sponsor", "monitoring", "topms", "boost", "strikes", "moy_su", "billboard",
    "shchit", "plakat", "watermark", "copyright", "madeby", "by_", "cs16maps", "cs_maps",
)
_AD_MEDIUM_TOKENS: tuple[str, ...] = (
    "logo", "brand", "site", "server", "clan", "project", "forum", "shop", "vip_", "_vip",
    "admin", "poster", "sign", "youtube", "insta", "credit", "author", "creo", "stand",
)

# Text patterns indicating third-party ad lines in maps/<map>.txt or game_text
_AD_TEXT_RE = re.compile(
    r"(https?://|www\.|t\.me/|telegram|vk\.com|vk\.cc|discord\.gg|maps-?16|moy\.su|"
    r"exclusive|заказ\w*\s+карт|реклам|скачан\w*\s+с|сайт\s*:|группа\s*:|\*{3,}.*\*{3,}|"
    r"\b[a-z0-9-]+\.(ru|su|com|net|org|ua|pro|xyz|gg|top|info)\b)",
    re.IGNORECASE,
)

BANNER_STYLES: dict[str, dict[str, Any]] = {
    "sparta_gold": {
        "name_ru": "SPARTA Gold (Тёмный + Золото)",
        "bg_top": (18, 22, 32),
        "bg_bot": (10, 12, 18),
        "border": (240, 186, 73),
        "accent": (186, 30, 38),
        "title": (255, 245, 220),
        "subtitle": (246, 198, 86),
    },
    "winter_frost": {
        "name_ru": "Зимний / Снежный (Для xmas-карт)",
        "bg_top": (20, 44, 72),
        "bg_bot": (10, 22, 40),
        "border": (135, 215, 255),
        "accent": (56, 152, 224),
        "title": (245, 252, 255),
        "subtitle": (155, 225, 255),
    },
    "cyber_neon": {
        "name_ru": "Кибер-Неон (Циан + Фиолет)",
        "bg_top": (16, 14, 34),
        "bg_bot": (8, 18, 32),
        "border": (0, 229, 255),
        "accent": (156, 77, 255),
        "title": (240, 252, 255),
        "subtitle": (0, 232, 255),
    },
    "crimson_pro": {
        "name_ru": "Красно-Чёрный (Агрессивный)",
        "bg_top": (38, 12, 16),
        "bg_bot": (14, 8, 10),
        "border": (235, 62, 70),
        "accent": (235, 62, 70),
        "title": (255, 248, 248),
        "subtitle": (255, 195, 120),
    },
    "tactical_dark": {
        "name_ru": "Тактический хаки / графит",
        "bg_top": (32, 36, 30),
        "bg_bot": (18, 20, 18),
        "border": (180, 196, 130),
        "accent": (122, 148, 82),
        "title": (240, 244, 232),
        "subtitle": (206, 222, 148),
    },
}


@dataclass
class BspAdTextureCandidate:
    tex_index: int
    name: str
    width: int
    height: int
    embedded: bool
    faces_count: int
    bmodel_count: int
    score: int
    is_likely_ad: bool
    auto_mirror_x: bool
    is_square_logo: bool
    is_rotating_billboard: bool
    reasons: list[str] = field(default_factory=list)


@dataclass
class BspAdScanReport:
    bsp_path: Path
    map_name: str
    total_textures: int
    ad_textures: list[BspAdTextureCandidate]
    all_textures: list[BspAdTextureCandidate]
    neutral_tex_index: int | None
    neutral_tex_name: str
    ad_entities: list[dict[str, Any]]
    rotating_ad_entity_indices: list[int]
    txt_path: Path | None
    txt_ad_lines: list[str]
    res_path: Path | None
    recommended_out_name: str


def _load_banner_font(size: int, bold: bool = True) -> ImageFont.ImageFont:
    cands = (
        [
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\impact.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for p in cands:
        if Path(p).is_file():
            try:
                return ImageFont.truetype(p, max(10, int(size)))
            except Exception:
                pass
    return ImageFont.load_default()


def render_server_banner_image(
    title: str,
    subtitle: str = "",
    width: int = 512,
    height: int = 256,
    style_key: str = "sparta_gold",
    badge_text: str = "",
) -> Image.Image:
    """Generate a crisp, high-contrast GoldSrc-ready server banner or square logo with zero Photoshop."""
    w = max(64, int(width))
    h = max(64, int(height))
    st = BANNER_STYLES.get(style_key, BANNER_STYLES["sparta_gold"])

    # Vertical gradient background
    t_rgb = np.array(st["bg_top"], dtype=np.float32)
    b_rgb = np.array(st["bg_bot"], dtype=np.float32)
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    grad = np.clip(t_rgb * (1.0 - ys) + b_rgb * ys, 0, 255).astype(np.uint8)
    bg = np.repeat(grad, w, axis=1)

    # Subtle diagonal stripe texture so GoldSrc 256-color quantization stays crisp without banding
    yy, xx = np.mgrid[0:h, 0:w]
    stripe = (((xx + yy) // max(8, min(w, h) // 16)) % 2 == 0)
    bg = np.where(stripe[:, :, None], np.clip(bg.astype(np.int16) + 6, 0, 255).astype(np.uint8), bg)

    img = Image.fromarray(bg, mode="RGB").convert("RGBA")
    d = ImageDraw.Draw(img, "RGBA")

    pad = max(4, min(w, h) // 24)
    bw = max(2, min(w, h) // 48)
    d.rectangle([pad, pad, w - pad - 1, h - pad - 1], outline=st["border"] + (255,), width=bw)
    # Top & bottom accent bars
    bar_h = max(4, h // 26)
    d.rectangle([pad + bw, pad + bw, w - pad - bw - 1, pad + bw + bar_h], fill=st["accent"] + (230,))
    d.rectangle([pad + bw, h - pad - bw - bar_h, w - pad - bw - 1, h - pad - bw - 1], fill=st["accent"] + (230,))

    def _fit_text(txt: str, max_w: int, max_size: int, bold: bool = True) -> tuple[ImageFont.ImageFont, int, int]:
        sz = max_size
        while sz >= 11:
            f = _load_banner_font(sz, bold=bold)
            bbox = d.textbbox((0, 0), txt, font=f)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            if tw <= max_w:
                return f, tw, th
            sz -= 2
        f = _load_banner_font(11, bold=bold)
        bbox = d.textbbox((0, 0), txt, font=f)
        return f, bbox[2] - bbox[0], bbox[3] - bbox[1]

    title_txt = (title or "CS 1.6 SERVER").strip()
    sub_txt = (subtitle or "").strip()
    badge_txt = (badge_text or "").strip()
    max_text_w = int(w * 0.86)

    f_title, tw_t, th_t = _fit_text(title_txt, max_text_w, max(18, int(h * 0.28)), bold=True)
    if sub_txt:
        f_sub, tw_s, th_s = _fit_text(sub_txt, max_text_w, max(13, int(h * 0.16)), bold=False)
        gap = max(8, h // 18)
        tot_h = th_t + gap + th_s
        y_top = (h - tot_h) // 2
        tx = (w - tw_t) // 2
        # Drop shadow + main text
        d.text((tx + 2, y_top + 2), title_txt, font=f_title, fill=(0, 0, 0, 210))
        d.text((tx, y_top), title_txt, font=f_title, fill=st["title"] + (255,))
        sx = (w - tw_s) // 2
        sy = y_top + th_t + gap
        d.text((sx + 2, sy + 2), sub_txt, font=f_sub, fill=(0, 0, 0, 210))
        d.text((sx, sy), sub_txt, font=f_sub, fill=st["subtitle"] + (255,))
    else:
        tx = (w - tw_t) // 2
        ty = (h - th_t) // 2
        d.text((tx + 2, ty + 2), title_txt, font=f_title, fill=(0, 0, 0, 210))
        d.text((tx, ty), title_txt, font=f_title, fill=st["title"] + (255,))

    if badge_txt and h >= 128:
        f_b, tw_b, th_b = _fit_text(badge_txt, int(w * 0.55), max(11, int(h * 0.09)), bold=True)
        b_box = d.textbbox((0, 0), badge_txt, font=f_b)
        bx = (w - tw_b) // 2
        by = pad + bw + bar_h + max(6, h // 26)
        d.rounded_rectangle(
            [bx - 10, by + b_box[1] - 4, bx + tw_b + 10, by + b_box[3] + 5],
            radius=5,
            fill=st["accent"] + (230,),
        )
        d.text((bx, by), badge_txt, font=f_b, fill=(255, 255, 255, 255))

    return img


def _tile_image_to_size(tile_img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Seamlessly tile a native map wall/snow texture to fill any banner resolution without stretching."""
    src = tile_img.convert("RGBA")
    sw, sh = max(1, src.width), max(1, src.height)
    out = Image.new("RGBA", (max(16, int(target_w)), max(16, int(target_h))))
    for y in range(0, out.height, sh):
        for x in range(0, out.width, sw):
            out.paste(src, (x, y))
    return out


def _pick_best_neutral_texture(bsp: BspMapData, ad_indices: set[int]) -> int | None:
    """Pick the best clean native wall/snow/stone embedded texture on the map to erase ads seamlessly."""
    preferred_tokens = ("sandwall", "snow", "wall", "brick", "rock", "stone", "concrete", "plaster", "wood")
    avoid_tokens = ("glow", "gift", "wrap", "fofxmas", "cp", "door", "wndw", "trim", "water", "crate", "crt", "black", "white", "lgt", "fifties", "xmas")
    best_idx: int | None = None
    best_score = -10_000

    for t in bsp.textures:
        if t.index in ad_indices or t.rgba is None:
            continue
        if is_bsp_texture_protected(t.name):
            continue
        low = t.name.lower()
        if low.startswith(("{", "!", "+", "~", "sky")):
            continue
        score = 0
        if t.width >= 128 and t.height >= 128:
            score += 30
        if any(k in low for k in preferred_tokens):
            score += 45
        if any(k in low for k in avoid_tokens):
            score -= 50
        # Prefer low-saturation neutral surfaces (walls/snow/stone) over neon or bright wrapping paper
        rgb = t.rgba[..., :3].astype(np.float32)
        sat = float(np.mean(np.max(rgb, axis=2) - np.min(rgb, axis=2)))
        lum = float(np.mean(rgb))
        if sat < 45.0:
            score += 25
        elif sat > 100.0:
            score -= 40
        if 40.0 <= lum <= 225.0:
            score += 15
        if score > best_score:
            best_score = score
            best_idx = t.index
    return best_idx


def scan_bsp_ads(
    bsp_path: str | Path,
    extra_wad_dirs: list[Path] | None = None,
) -> tuple[BspMapData, BspAdScanReport]:
    """Scan a GoldSrc BSP v30 map + companion .txt/.res for third-party ads and UV mirror orientation."""
    p = Path(bsp_path).resolve()
    bsp = parse_bsp_v30(p, load_textures=True, extra_wad_dirs=extra_wad_dirs)
    raw = bsp.raw_bytes
    ents = parse_bsp_entities(bsp.entities_text)

    # 1. Inspect LUMP_PLANES, LUMP_TEXINFO, LUMP_FACES, LUMP_MODELS for exact face/bmodel/UV-handedness stats
    pl_off, pl_len = bsp.lumps[LUMP_PLANES]
    n_planes = pl_len // 20
    planes = [np.array(struct.unpack_from("<3f", raw, pl_off + i * 20), dtype=np.float64) for i in range(n_planes)]

    ti_off, ti_len = bsp.lumps[LUMP_TEXINFO]
    n_ti = ti_len // 40
    texinfos: list[tuple[np.ndarray, np.ndarray, int]] = []
    for i in range(n_ti):
        sv = np.array(struct.unpack_from("<3f", raw, ti_off + i * 40), dtype=np.float64)
        tv = np.array(struct.unpack_from("<3f", raw, ti_off + i * 40 + 16), dtype=np.float64)
        mt = struct.unpack_from("<i", raw, ti_off + i * 40 + 32)[0]
        texinfos.append((sv, tv, mt))

    f_off, f_len = bsp.lumps[LUMP_FACES]
    n_faces = f_len // 20
    m_off, m_len = bsp.lumps[LUMP_MODELS]
    n_models = m_len // 64

    # Map face index -> bmodel index
    face_to_bmodel: list[int] = [0] * n_faces
    for mi in range(n_models):
        first_f, num_f = struct.unpack_from("<2i", raw, m_off + mi * 64 + 56)
        end_f = min(n_faces, first_f + num_f)
        for fi in range(max(0, first_f), end_f):
            face_to_bmodel[fi] = mi

    # Map bmodel index (*N) -> entity info
    bmodel_ents: dict[int, list[dict[str, str]]] = {}
    ad_entities: list[dict[str, Any]] = []
    rotating_ad_entity_indices: set[int] = set()
    ad_target_names: set[str] = set()

    # Pass 1 on entities: identify multi_manager / trigger_auto ad controllers (e.g. reklama_dl_1 -> door1..door15)
    for idx, pairs in enumerate(ents):
        ed = dict(pairs)
        cls = ed.get("classname", "").lower()
        tname = ed.get("targetname", "")
        tgt = ed.get("target", "")
        joined = " ".join(f"{k}={v}" for k, v in pairs).lower()

        if cls == "multi_manager" and any(tok in tname.lower() or tok in joined for tok in _AD_STRONG_TOKENS):
            rotating_ad_entity_indices.add(idx)
            ad_target_names.add(tname.lower())
            for k, _v in pairs:
                kl = k.lower()
                if kl not in ("classname", "origin", "angles", "targetname", "spawnflags"):
                    ad_target_names.add(kl)
            ad_entities.append({
                "ent_index": idx,
                "classname": cls,
                "kind": "rotating_ad_controller",
                "summary": f"Контроллер вращающихся щитов: {tname}",
            })
        elif cls == "game_text":
            msg = ed.get("message", "")
            if _AD_TEXT_RE.search(msg):
                ad_entities.append({
                    "ent_index": idx,
                    "classname": cls,
                    "kind": "game_text_ad",
                    "summary": f"Рекламный game_text: {msg[:80]}",
                })
        elif cls in ("env_sprite", "cycler", "cycler_sprite", "cycler_wreckage"):
            mdl_v = ed.get("model", "")
            stem_low = Path(mdl_v.replace("\\", "/")).stem.lower()
            ad_mdl_tokens = ("reklama", "reklam", "banner", "baner", "advert", "adv_", "promo", "logo", "billboard", "shchit", "sponsor", "maps16")
            if any(tok in stem_low for tok in ad_mdl_tokens):
                ad_entities.append({
                    "ent_index": idx,
                    "classname": cls,
                    "kind": "sprite_or_model_ad",
                    "summary": f"Рекламный объект ({cls}): {mdl_v}",
                })

    # Pass 2 on entities: link trigger_auto & func_door_rotating belonging to ad controllers + index bmodels
    for idx, pairs in enumerate(ents):
        ed = dict(pairs)
        cls = ed.get("classname", "").lower()
        tname = ed.get("targetname", "").lower()
        tgt = ed.get("target", "").lower()
        mdl_s = ed.get("model", "")
        if mdl_s.startswith("*") and mdl_s[1:].isdigit():
            bm_i = int(mdl_s[1:])
            bmodel_ents.setdefault(bm_i, []).append({"classname": cls, "targetname": tname, "ent_index": str(idx)})

        if cls == "trigger_auto" and tgt in ad_target_names:
            rotating_ad_entity_indices.add(idx)
        elif cls in ("func_door_rotating", "func_door", "func_rotating") and (tname in ad_target_names or any(tok in tname for tok in _AD_STRONG_TOKENS)):
            rotating_ad_entity_indices.add(idx)

    if rotating_ad_entity_indices:
        n_slats = sum(
            1 for ei in rotating_ad_entity_indices
            if dict(ents[ei]).get("classname", "").lower() in ("func_door_rotating", "func_door", "func_rotating")
        )
        if n_slats > 0:
            ad_entities.append({
                "ent_index": -1,
                "classname": "func_door_rotating",
                "kind": "rotating_ad_slats",
                "summary": f"Поворотные планки перекидных рекламных щитов: {n_slats} шт.",
            })

    # Accumulate per-texture faces, bmodels, and UV handedness (`det = dot(N, cross(S, T))`)
    n_tex = len(bsp.textures)
    tex_faces = [0] * n_tex
    tex_bmodels: list[set[int]] = [set() for _ in range(n_tex)]
    tex_det_pos = [0] * n_tex
    tex_det_neg = [0] * n_tex

    for fi in range(n_faces):
        pnum, side, _fe, _ne, ti_idx = struct.unpack_from("<HHihH", raw, f_off + fi * 20)
        if not (0 <= ti_idx < n_ti) or not (0 <= pnum < n_planes):
            continue
        sv, tv, mt = texinfos[ti_idx]
        if not (0 <= mt < n_tex):
            continue
        tex_faces[mt] += 1
        tex_bmodels[mt].add(face_to_bmodel[fi])
        n = -planes[pnum] if side else planes[pnum]
        det = float(np.dot(n, np.cross(sv, tv)))
        if det > 1e-6:
            tex_det_pos[mt] += 1
        elif det < -1e-6:
            tex_det_neg[mt] += 1

    # Score every texture
    all_cands: list[BspAdTextureCandidate] = []
    for t in bsp.textures:
        idx = t.index
        low = t.name.lower()
        score = 0
        reasons: list[str] = []
        is_rot_billboard = False

        if not is_bsp_texture_protected(t.name) and not low.startswith(("sky", "clip", "aaatrigger", "origin", "hint", "skip", "null")):
            for tok in _AD_STRONG_TOKENS:
                if tok in low:
                    score += 80
                    reasons.append(f"имя содержит '{tok}'")
                    break
            if score == 0:
                for tok in _AD_MEDIUM_TOKENS:
                    if tok in low:
                        score += 40
                        reasons.append(f"похоже на баннер/логотип ('{tok}')")
                        break

            # Check if texture sits on rotating ad billboard brush models
            bm_set = tex_bmodels[idx]
            rot_hits = 0
            for bm_i in bm_set:
                if bm_i == 0:
                    continue
                for einfo in bmodel_ents.get(bm_i, []):
                    if int(einfo["ent_index"]) in rotating_ad_entity_indices:
                        rot_hits += 1
            is_frame_trim = any(k in low for k in ("trim", "frame", "metal", "wood", "iron", "steel", "edge", "black", "grey", "gray"))
            if rot_hits >= 2 and (score > 0 or (t.width >= 128 and t.height >= 128 and not is_frame_trim)):
                is_rot_billboard = True
                score += 70
                reasons.append(f"на {rot_hits} поворотных планках щита")

            # Wide billboard aspect ratio (2:1 or wider, >= 256px wide) on small set of faces/bmodels
            aspect = float(t.width) / float(max(1, t.height))
            if t.width >= 256 and aspect >= 1.8 and score > 0:
                score += 15
                reasons.append(f"формат щита {t.width}×{t.height}")

        # Exact 3D UV mirror detection: in GoldSrc normal upright UV has det < 0; mirrored has det > 0!
        pos_c = tex_det_pos[idx]
        neg_c = tex_det_neg[idx]
        auto_mirror_x = (pos_c > 0) and (pos_c > neg_c * 2) and (is_rot_billboard or score >= 40)
        if auto_mirror_x:
            reasons.append("обратная/зеркальная сторона (авто-зеркало X)")

        aspect = float(t.width) / float(max(1, t.height))
        is_square_logo = (0.75 <= aspect <= 1.35) and (t.width <= 256) and (not is_rot_billboard)

        cand = BspAdTextureCandidate(
            tex_index=idx,
            name=t.name,
            width=t.width,
            height=t.height,
            embedded=t.embedded,
            faces_count=tex_faces[idx],
            bmodel_count=len(tex_bmodels[idx]),
            score=score,
            is_likely_ad=(score >= 60),
            auto_mirror_x=auto_mirror_x,
            is_square_logo=is_square_logo,
            is_rotating_billboard=is_rot_billboard,
            reasons=reasons,
        )
        all_cands.append(cand)

    ad_cands = sorted([c for c in all_cands if c.is_likely_ad], key=lambda c: (-c.score, c.tex_index))
    ad_idx_set = {c.tex_index for c in ad_cands}

    neutral_idx = _pick_best_neutral_texture(bsp, ad_idx_set)
    neutral_name = bsp.textures[neutral_idx].name if (neutral_idx is not None and 0 <= neutral_idx < n_tex) else ""

    # Companion .txt & .res next to .bsp
    txt_p = p.with_suffix(".txt")
    txt_ad_lines: list[str] = []
    if txt_p.is_file():
        raw_txt = txt_p.read_text("cp1251", errors="replace")
        for ln in raw_txt.splitlines():
            if _AD_TEXT_RE.search(ln):
                txt_ad_lines.append(ln.strip())
    else:
        txt_p = None

    res_p = p.with_suffix(".res")
    if not res_p.is_file():
        res_p = None

    stem = p.stem
    rec_name = f"{stem}_clean.bsp" if not stem.lower().endswith("_clean") else f"{stem}_v2.bsp"

    report = BspAdScanReport(
        bsp_path=p,
        map_name=stem,
        total_textures=n_tex,
        ad_textures=ad_cands,
        all_textures=all_cands,
        neutral_tex_index=neutral_idx,
        neutral_tex_name=neutral_name,
        ad_entities=ad_entities,
        rotating_ad_entity_indices=sorted(rotating_ad_entity_indices),
        txt_path=txt_p,
        txt_ad_lines=txt_ad_lines,
        res_path=res_p,
        recommended_out_name=rec_name,
    )
    return bsp, report


def _clean_map_txt_content(raw_text: str, custom_header: str = "") -> tuple[str, int]:
    """Strip third-party ad lines from maps/<map>.txt and optionally prepend clean server header."""
    out_lines: list[str] = []
    removed = 0
    for ln in raw_text.splitlines():
        if _AD_TEXT_RE.search(ln):
            removed += 1
            continue
        out_lines.append(ln)
    # Trim leading blank lines
    while out_lines and not out_lines[0].strip():
        out_lines.pop(0)
    if custom_header.strip():
        out_lines = [custom_header.strip(), ""] + out_lines
    return "\n".join(out_lines) + "\n", removed


def clean_and_rebrand_bsp(
    bsp_path: str | Path,
    out_bsp_path: str | Path,
    *,
    selected_tex_indices: list[int] | None = None,
    mode: str = "clean_neutral",  # "clean_neutral" | "replace_own"
    banner_image_1: Image.Image | str | Path | None = None,
    banner_image_2: Image.Image | str | Path | None = None,
    logo_image: Image.Image | str | Path | None = None,
    neutral_tex_index: int | None = None,
    respect_auto_mirror: bool = True,
    manual_mirror_overrides: dict[int, bool] | None = None,
    remove_ad_entities: bool = True,
    remove_rotating_billboards: bool = False,
    clean_companion_txt: bool = True,
    custom_txt_header: str = "",
    copy_companion_res: bool = True,
    export_zip_path: str | Path | None = None,
    extra_wad_dirs: list[Path] | None = None,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    Single-pass atomic GoldSrc BSP v30 Ad Cleaner & Rebrander!
    Replaces all selected ad textures (with auto-mirroring for rotating prismatron backfaces),
    optionally strips ad entities / rotating billboards, cleans companion .txt, clones .res
    under the new map name, and optionally packages a server + FastDL ZIP.
    """
    src_p = Path(bsp_path).resolve()
    out_p = Path(out_bsp_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    bsp, scan = scan_bsp_ads(src_p, extra_wad_dirs=extra_wad_dirs)
    cand_by_idx = {c.tex_index: c for c in scan.all_textures}

    if selected_tex_indices is None:
        target_indices = [c.tex_index for c in scan.ad_textures]
    else:
        target_indices = [int(i) for i in selected_tex_indices if 0 <= int(i) < len(bsp.textures)]

    def _load_im(src: Image.Image | str | Path | None) -> Image.Image | None:
        if src is None:
            return None
        if isinstance(src, Image.Image):
            return src.convert("RGBA")
        return Image.open(str(src)).convert("RGBA")

    im_b1 = _load_im(banner_image_1)
    im_b2 = _load_im(banner_image_2) or im_b1
    im_logo = _load_im(logo_image)

    # Prepare neutral tile image (native clean wall/snow texture from this map, or clean dark slate)
    eff_neutral_idx = neutral_tex_index if (neutral_tex_index is not None and 0 <= neutral_tex_index < len(bsp.textures)) else scan.neutral_tex_index
    neutral_tile: Image.Image | None = None
    if eff_neutral_idx is not None and bsp.textures[eff_neutral_idx].rgba is not None:
        neutral_tile = Image.fromarray(bsp.textures[eff_neutral_idx].rgba, mode="RGBA")
    if neutral_tile is None:
        neutral_tile = Image.new("RGBA", (64, 64), (72, 76, 82, 255))

    # Build per-texture replacement images
    replacements: dict[int, Image.Image] = {}
    replaced_details: list[dict[str, Any]] = []
    mode_l = (mode or "clean_neutral").strip().lower()
    mirror_ov = manual_mirror_overrides or {}

    for ti in target_indices:
        t_obj = bsp.textures[ti]
        cand = cand_by_idx[ti]
        do_mirror = bool(mirror_ov.get(ti, cand.auto_mirror_x if respect_auto_mirror else False))

        if mode_l == "replace_own":
            if cand.is_square_logo:
                if im_logo is not None:
                    chosen = im_logo
                    src_role = "own_logo"
                else:
                    chosen = _tile_image_to_size(neutral_tile, t_obj.width, t_obj.height)
                    src_role = "neutral_wall"
            elif do_mirror:
                chosen = im_b2 if im_b2 is not None else _tile_image_to_size(neutral_tile, t_obj.width, t_obj.height)
                src_role = "own_banner_2_mirrored" if im_b2 is not None else "neutral_wall"
            else:
                chosen = im_b1 if im_b1 is not None else _tile_image_to_size(neutral_tile, t_obj.width, t_obj.height)
                src_role = "own_banner_1" if im_b1 is not None else "neutral_wall"
            if do_mirror and src_role.startswith("own_"):
                chosen = ImageOps.mirror(chosen)
        else:
            chosen = _tile_image_to_size(neutral_tile, t_obj.width, t_obj.height)
            src_role = "neutral_wall"

        replacements[ti] = chosen
        replaced_details.append({
            "tex_index": ti,
            "name": t_obj.name,
            "size": f"{t_obj.width}x{t_obj.height}",
            "role": src_role,
            "mirrored_x": do_mirror and src_role.startswith("own_"),
        })

    # Rebuild LUMP_TEXTURES in a single pass
    data = bsp.raw_bytes
    tex_off, tex_len = bsp.lumps[LUMP_TEXTURES]
    num_tex = struct.unpack_from("<I", data, tex_off)[0]
    old_rels = [struct.unpack_from("<i", data, tex_off + 4 + i * 4)[0] for i in range(num_tex)]
    valid_offsets = sorted(set(r for r in old_rels if r >= 0))
    next_end: dict[int, int] = {
        ro: (valid_offsets[k + 1] if k + 1 < len(valid_offsets) else tex_len)
        for k, ro in enumerate(valid_offsets)
    }

    records: list[bytes | None] = []
    for i in range(num_tex):
        ro = old_rels[i]
        if i in replacements:
            t_obj = bsp.textures[i]
            records.append(_image_to_bsp_miptex_bytes(replacements[i], t_obj.name, t_obj.width, t_obj.height))
        elif ro < 0:
            records.append(None)
        else:
            raw_rec = data[tex_off + ro : tex_off + next_end[ro]]
            if len(raw_rec) % 4 != 0:
                raw_rec = raw_rec + b"\x00" * (4 - (len(raw_rec) % 4))
            records.append(raw_rec)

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

    # Optionally clean LUMP_ENTITIES (zero risk to bmodel indices!)
    drop_ent_indices: set[int] = set()
    if remove_ad_entities:
        for ae in scan.ad_entities:
            if ae["kind"] in ("game_text_ad", "sprite_or_model_ad") and ae["ent_index"] >= 0:
                drop_ent_indices.add(int(ae["ent_index"]))
    if remove_rotating_billboards:
        drop_ent_indices.update(scan.rotating_ad_entity_indices)

    new_lump_ent: bytes | None = None
    removed_entities_count = 0
    if drop_ent_indices:
        ents = parse_bsp_entities(bsp.entities_text)
        kept = [pairs for idx, pairs in enumerate(ents) if idx not in drop_ent_indices]
        removed_entities_count = len(ents) - len(kept)
        ser = serialize_bsp_entities(kept)
        new_lump_ent = ser if isinstance(ser, (bytes, bytearray)) else (str(ser).encode("cp1251", errors="replace") + b"\x00")

    # Assemble final GoldSrc BSP v30 binary cleanly (all 15 lumps 4-byte aligned)
    out_buf = bytearray(124)
    struct.pack_into("<i", out_buf, 0, BSP_VERSION_GOLDSRC)
    for li in range(NUM_LUMPS):
        while len(out_buf) % 4 != 0:
            out_buf.append(0)
        if li == LUMP_TEXTURES:
            l_bytes = bytes(new_lump_tex)
        elif li == LUMP_ENTITIES and new_lump_ent is not None:
            l_bytes = new_lump_ent
        else:
            lo, ll = bsp.lumps[li]
            l_bytes = data[lo : lo + ll] if ll > 0 else b""
        l_off = len(out_buf)
        out_buf.extend(l_bytes)
        struct.pack_into("<2i", out_buf, 4 + li * 8, l_off, len(l_bytes))

    atomic_write_bytes(out_p, bytes(out_buf), create_backup=create_backup)

    # Companion .txt & .res handling under the new map name!
    txt_out_path: str | None = None
    txt_lines_removed = 0
    if clean_companion_txt:
        src_txt = src_p.with_suffix(".txt")
        dst_txt = out_p.with_suffix(".txt")
        if src_txt.is_file():
            cleaned_txt, txt_lines_removed = _clean_map_txt_content(
                src_txt.read_text("cp1251", errors="replace"),
                custom_header=custom_txt_header,
            )
            dst_txt.write_text(cleaned_txt, encoding="cp1251", errors="replace")
            txt_out_path = str(dst_txt)
        elif custom_txt_header.strip():
            dst_txt.write_text(custom_txt_header.strip() + "\n", encoding="cp1251", errors="replace")
            txt_out_path = str(dst_txt)

    res_out_path: str | None = None
    if copy_companion_res:
        src_res = src_p.with_suffix(".res")
        dst_res = out_p.with_suffix(".res")
        if src_res.is_file() and src_res.resolve() != dst_res.resolve():
            shutil.copy2(src_res, dst_res)
            res_out_path = str(dst_res)
        elif src_res.is_file():
            res_out_path = str(src_res)

    # Verify the output BSP parses cleanly with zero errors!
    verify_bsp = parse_bsp_v30(out_p, load_textures=False)

    zip_info = None
    if export_zip_path:
        extra_dirs: list[Path] = []
        if src_p.parent.name.lower() == "maps":
            extra_dirs.append(src_p.parent.parent)
        if out_p.parent.name.lower() == "maps":
            extra_dirs.append(out_p.parent.parent)
        zip_info = export_bsp_res_and_zip(
            out_p,
            export_zip_path,
            extra_cstrike_dirs=extra_dirs,
            include_stock_assets=False,
            also_write_res_next_to_bsp=False,
        )

    return {
        "bsp_path": str(out_p),
        "file_size_bytes": out_p.stat().st_size,
        "renamed_safely": out_p.name.lower() != src_p.name.lower(),
        "mode": mode_l,
        "textures_total": len(verify_bsp.textures),
        "textures_replaced": len(replaced_details),
        "replaced_details": replaced_details,
        "entities_removed": removed_entities_count,
        "txt_out_path": txt_out_path,
        "txt_ad_lines_removed": txt_lines_removed,
        "res_out_path": res_out_path,
        "zip_info": zip_info,
    }
