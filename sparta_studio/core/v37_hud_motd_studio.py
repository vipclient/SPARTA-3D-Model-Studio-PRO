"""v3.7.0 Features #7 & #8:
  #7 Visual HUD Icons & Killfeed Editor (`640hud*.spr` + `weapon_*.txt` + 1-click 3D .mdl -> HUD silhouette)
  #8 CS 1.6 MOTD Builder & 1536-Byte Limit Emulator (`SVC_MOTD` safe templates, minifier, redirect wrapper)
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from sparta_studio.core.spr_v2 import build_spr_from_images, parse_spr
from sparta_studio.core.v36_headless_render import render_mdl_headless_image

SPR_VP_PARALLEL = 2
SPR_ADDITIVE = 1


# ===========================================================================
# Feature #7: Visual HUD Icons & Killfeed Editor (640hud*.spr + weapon_*.txt)
# ===========================================================================

def parse_weapon_hud_txt(txt_path: str | Path) -> list[dict[str, Any]]:
    """Parse a GoldSrc CS 1.6 sprites/weapon_*.txt or hud.txt into structured slot rectangles."""
    p = Path(txt_path).resolve()
    raw = p.read_text("latin-1", errors="ignore")
    slots: list[dict[str, Any]] = []
    for ln in raw.splitlines():
        clean = ln.split("//", 1)[0].strip()
        if not clean:
            continue
        parts = clean.split()
        if len(parts) == 1 and parts[0].isdigit():
            continue
        if len(parts) >= 7:
            try:
                slots.append({
                    "name": parts[0],
                    "res": int(parts[1]),
                    "sprite": parts[2],
                    "x": int(parts[3]),
                    "y": int(parts[4]),
                    "w": int(parts[5]),
                    "h": int(parts[6]),
                })
            except ValueError:
                continue
    return slots


def serialize_weapon_hud_txt(slots: list[dict[str, Any]]) -> str:
    """Serialize slot definitions back into valid CS 1.6 sprites/weapon_*.txt format."""
    lines = [str(len(slots))]
    for sl in slots:
        lines.append(f"{sl['name']}\t{int(sl['res'])}\t{sl['sprite']}\t{int(sl['x'])}\t{int(sl['y'])}\t{int(sl['w'])}\t{int(sl['h'])}")
    return "\n".join(lines) + "\n"


def draw_hud_grid_overlay(
    spr_rgba: Image.Image,
    slots: list[dict[str, Any]],
    selected_idx: int = -1,
    filter_sprite_stem: str | None = None,
) -> Image.Image:
    """Draw labeled slot bounding boxes directly over a 640hud*.spr sheet image (true alpha-composite)."""
    base = spr_rgba.convert("RGBA")
    out = Image.new("RGBA", base.size, (14, 18, 26, 255))
    out.alpha_composite(base)
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    for idx, sl in enumerate(slots):
        if filter_sprite_stem and sl["sprite"].lower() != filter_sprite_stem.lower():
            continue
        x, y, w, h = int(sl["x"]), int(sl["y"]), int(sl["w"]), int(sl["h"])
        is_sel = (idx == selected_idx)
        col = (240, 186, 73, 255) if is_sel else (64, 210, 255, 210)
        fill = (240, 186, 73, 34) if is_sel else (64, 210, 255, 16)
        d.rectangle([x, y, x + w - 1, y + h - 1], fill=fill, outline=col, width=2 if is_sel else 1)
        d.text((x + 4, y + 2), sl["name"], fill=col)
    out.alpha_composite(overlay)
    return out


def render_mdl_silhouette_for_hud(
    mdl_path: str | Path,
    target_w: int = 170,
    target_h: int = 45,
    tint_rgb: tuple[int, int, int] = (255, 180, 32),
    camera_preset: str = "right",
    exclude_v_hands: bool = True,
) -> Image.Image:
    """Render any 3D GoldSrc .mdl directly into a crisp additive CS 1.6 HUD/Killfeed icon silhouette (auto-hides v_* arms!)."""
    import copy
    from sparta_studio.app_info import HAND_MATERIAL_KEYWORDS
    from sparta_studio.core.mdl_v10 import parse_mdl

    w = max(16, int(target_w))
    h = max(16, int(target_h))
    mdl = parse_mdl(mdl_path, decode_animations=False)

    # On v_* viewmodels, strip hand/glove/arm meshes in-memory so the HUD icon shows ONLY the weapon itself!
    if exclude_v_hands and mdl.path.name.lower().startswith("v_"):
        hand_tex_ids = {
            t.index for t in mdl.textures
            if any(kw in t.name.lower() for kw in HAND_MATERIAL_KEYWORDS)
        }
        if hand_tex_ids:
            mdl_clean = copy.copy(mdl)
            new_bps = []
            kept_any = False
            for bp in mdl.bodyparts:
                bp_c = copy.copy(bp)
                new_sms = []
                for sm in bp.submodels:
                    sm_c = copy.copy(sm)
                    sm_c.meshes = [
                        ms for ms in sm.meshes
                        if mdl.resolve_texture_index(ms.skinref, 0) not in hand_tex_ids
                    ]
                    if sm_c.meshes:
                        kept_any = True
                    new_sms.append(sm_c)
                bp_c.submodels = new_sms
                new_bps.append(bp_c)
            if kept_any:
                mdl_clean.bodyparts = new_bps
                mdl = mdl_clean

    # Render high-res side profile against pure black background
    ren, _ = render_mdl_headless_image(
        mdl, width=w * 2, height=h * 2,
        camera_preset=camera_preset, fov_deg=38.0, distance_mult=0.92,
        lighting_preset="studio", bg_hex="#000000", hud_label=False,
    )
    arr = np.asarray(ren, dtype=np.float32)
    lum = arr[..., 0] * 0.299 + arr[..., 1] * 0.587 + arr[..., 2] * 0.114
    mask = lum > 10.0

    # Tight auto-crop around weapon silhouette + clean padding
    ys, xs = np.nonzero(mask)
    if len(xs) > 16:
        y0, y1 = max(0, int(ys.min()) - 2), min(arr.shape[0], int(ys.max()) + 3)
        x0, x1 = max(0, int(xs.min()) - 2), min(arr.shape[1], int(xs.max()) + 3)
        crop_lum = lum[y0:y1, x0:x1]
        crop_mask = mask[y0:y1, x0:x1]
    else:
        crop_lum = lum
        crop_mask = mask

    # Normalize brightness inside silhouette so details stay subtly shaded like stock CS 1.6 amber HUD icons!
    norm = np.zeros_like(crop_lum)
    if np.any(crop_mask):
        lo = float(np.percentile(crop_lum[crop_mask], 10))
        hi = max(lo + 10.0, float(np.percentile(crop_lum[crop_mask], 95)))
        norm[crop_mask] = np.clip(0.45 + 0.55 * (crop_lum[crop_mask] - lo) / (hi - lo), 0.35, 1.0)

    rgba = np.zeros((crop_lum.shape[0], crop_lum.shape[1], 4), dtype=np.uint8)
    rgba[..., 0] = np.clip(norm * tint_rgb[0], 0, 255).astype(np.uint8)
    rgba[..., 1] = np.clip(norm * tint_rgb[1], 0, 255).astype(np.uint8)
    rgba[..., 2] = np.clip(norm * tint_rgb[2], 0, 255).astype(np.uint8)
    rgba[..., 3] = np.where(crop_mask, 255, 0).astype(np.uint8)

    icon = Image.fromarray(rgba, mode="RGBA")
    pad = max(2, min(w, h) // 12)
    icon.thumbnail((w - pad * 2, h - pad * 2), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    canvas.alpha_composite(icon, ((w - icon.width) // 2, (h - icon.height) // 2))
    return canvas


def patch_hud_sprite_slot(
    spr_path: str | Path,
    slot_rect: tuple[int, int, int, int],
    new_icon: Image.Image | str | Path,
    out_spr_path: str | Path,
    *,
    frame_index: int = 0,
    additive_bg_black: bool = True,
    tint_rgb: tuple[int, int, int] | None = None,
) -> dict[str, Any]:
    """Replace one rectangular HUD/Killfeed slot inside an existing 640hud*.spr and save cleanly."""
    sp = parse_spr(spr_path)
    if not (0 <= frame_index < len(sp.frames)):
        raise IndexError(f"Кадр {frame_index} вне диапазона (0..{len(sp.frames) - 1}).")

    x, y, w, h = (int(v) for v in slot_rect)
    ic = new_icon.convert("RGBA") if isinstance(new_icon, Image.Image) else Image.open(str(new_icon)).convert("RGBA")
    ic.thumbnail((max(8, w - 2), max(8, h - 2)), Image.Resampling.LANCZOS)

    if tint_rgb is not None:
        arr = np.asarray(ic, dtype=np.float32)
        lum = (arr[..., 0] * 0.299 + arr[..., 1] * 0.587 + arr[..., 2] * 0.114) / 255.0
        arr[..., 0] = np.clip(lum * tint_rgb[0], 0, 255)
        arr[..., 1] = np.clip(lum * tint_rgb[1], 0, 255)
        arr[..., 2] = np.clip(lum * tint_rgb[2], 0, 255)
        ic = Image.fromarray(arr.astype(np.uint8), mode="RGBA")

    frames_out: list[Image.Image] = []
    for fi, _fr in enumerate(sp.frames):
        base = sp.frame_to_rgba(fi).convert("RGBA")
        if fi == frame_index:
            bg_fill = (0, 0, 0, 255) if additive_bg_black else (0, 0, 0, 0)
            d = ImageDraw.Draw(base)
            d.rectangle([x, y, x + w - 1, y + h - 1], fill=bg_fill)
            px = x + (w - ic.width) // 2
            py = y + (h - ic.height) // 2
            base.alpha_composite(ic, (px, py))
        frames_out.append(base)

    out_p = Path(out_spr_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    build_spr_from_images(
        frames_out,
        out_p,
        spr_type=sp.spr_type if sp.spr_type is not None else SPR_VP_PARALLEL,
        tex_format=sp.tex_format if sp.tex_format is not None else SPR_ADDITIVE,
        dither=False,
        max_dim=max(512, sp.width, sp.height),
    )
    return {
        "out_spr_path": str(out_p),
        "file_size_bytes": out_p.stat().st_size,
        "slot_rect": [x, y, w, h],
        "frames": len(frames_out),
    }


def build_custom_hud_pack(
    icon_rgba: Image.Image,
    weapon_name: str,
    out_dir: str | Path,
    *,
    hud_tint_rgb: tuple[int, int, int] = (255, 180, 32),
) -> dict[str, Any]:
    """Build a complete standalone sprites/640hud_<weapon>.spr (256x128) + sprites/weapon_<weapon>.txt pack."""
    clean_w = re.sub(r"[^a-z0-9_]", "_", weapon_name.lower().strip()).strip("_") or "custom"
    spr_stem = f"640hud_{clean_w}"[:28]
    out_root = Path(out_dir).resolve()
    spr_dir = out_root / "sprites"
    spr_dir.mkdir(parents=True, exist_ok=True)

    sheet = Image.new("RGBA", (256, 128), (0, 0, 0, 255))
    # Slot 1: weapon (normal amber, 170x45 at 0,0)
    ic1 = icon_rgba.convert("RGBA").copy()
    ic1.thumbnail((166, 41), Image.Resampling.LANCZOS)
    sheet.alpha_composite(ic1, ((170 - ic1.width) // 2, (45 - ic1.height) // 2))
    # Slot 2: weapon_s (selected brighter highlight, 170x45 at 0,48)
    arr2 = np.asarray(ic1, dtype=np.float32).copy()
    arr2[..., :3] = np.clip(arr2[..., :3] * 1.25 + 25.0, 0, 255)
    ic2 = Image.fromarray(arr2.astype(np.uint8), mode="RGBA")
    sheet.alpha_composite(ic2, ((170 - ic2.width) // 2, 48 + (45 - ic2.height) // 2))
    # Slot 3: killfeed death icon (64x24 at 176,0)
    ic3 = icon_rgba.convert("RGBA").copy()
    ic3.thumbnail((60, 22), Image.Resampling.LANCZOS)
    sheet.alpha_composite(ic3, (176 + (64 - ic3.width) // 2, (24 - ic3.height) // 2))

    spr_path = spr_dir / f"{spr_stem}.spr"
    build_spr_from_images([sheet], spr_path, spr_type=SPR_VP_PARALLEL, tex_format=SPR_ADDITIVE, dither=False, max_dim=256)

    slots = [
        {"name": "weapon", "res": 640, "sprite": spr_stem, "x": 0, "y": 0, "w": 170, "h": 45},
        {"name": "weapon_s", "res": 640, "sprite": spr_stem, "x": 0, "y": 48, "w": 170, "h": 45},
        {"name": "ammo", "res": 640, "sprite": "640hud7", "x": 24, "y": 72, "w": 24, "h": 24},
        {"name": "crosshair", "res": 640, "sprite": "crosshairs", "x": 24, "y": 0, "w": 24, "h": 24},
        {"name": "autoaim", "res": 640, "sprite": "crosshairs", "x": 0, "y": 72, "w": 24, "h": 24},
    ]
    txt_path = spr_dir / f"weapon_{clean_w}.txt"
    txt_path.write_text(serialize_weapon_hud_txt(slots), encoding="ascii")

    return {
        "spr_path": str(spr_path),
        "txt_path": str(txt_path),
        "sprite_stem": spr_stem,
        "slots": slots,
        "preview_sheet": sheet,
    }


# ===========================================================================
# Feature #8: CS 1.6 MOTD Builder & 1536-Byte Limit Emulator (SVC_MOTD)
# ===========================================================================

CS16_MOTD_HARD_BYTE_LIMIT = 1536

MOTD_TEMPLATES: dict[str, dict[str, str]] = {
    "welcome": {
        "name_ru": "Приветствие сервера (SPARTA Dark + Gold)",
        "html": (
            '<!DOCTYPE html><html><head><meta charset="utf-8"><style>'
            'body{margin:0;padding:14px;background:#0e121a;color:#e8edf5;font-family:Tahoma,Arial,sans-serif;font-size:13px}'
            '.box{border:2px solid #e5ae3b;background:#151c29;padding:14px}'
            'h1{margin:0 0 6px;color:#f5c352;font-size:20px;text-align:center}'
            '.ip{text-align:center;color:#39d2f7;font-weight:bold;margin-bottom:10px}'
            'ul{margin:6px 0 10px 18px;padding:0;line-height:1.55}'
            '.ft{text-align:center;color:#93a1b8;font-size:11px;border-top:1px solid #2b364a;padding-top:8px}'
            '</style></head><body><div class="box">'
            '<h1>{SERVER_NAME}</h1>'
            '<div class="ip">IP: {SERVER_IP} | {CONTACTS}</div>'
            '<ul>'
            '<li><b>Команды в чате:</b> /vip · /rs · /top15 · /rank · /mute</li>'
            '<li><b>Запрещено:</b> читы, скрипты, оскорбления, реклама.</li>'
            '<li><b>Ночной VIP:</b> бесплатно с 23:00 до 09:00!</li>'
            '</ul>'
            '<div class="ft">Приятной игры и честных фрагов!</div>'
            '</div></body></html>'
        ),
    },
    "rules": {
        "name_ru": "Правила сервера (Чёткий список)",
        "html": (
            '<!DOCTYPE html><html><head><meta charset="utf-8"><style>'
            'body{margin:0;padding:12px;background:#10141c;color:#e6ecf5;font-family:Tahoma,Arial,sans-serif;font-size:13px}'
            '.c{border:1px solid #d63b42;background:#171d28;padding:12px}'
            'h2{margin:0 0 8px;color:#ff6b72;text-align:center}'
            'ol{margin:4px 0 8px 20px;line-height:1.6}b{color:#f5c352}'
            '</style></head><body><div class="c">'
            '<h2>ПРАВИЛА — {SERVER_NAME}</h2><ol>'
            '<li><b>Читы / алиасы / модели-невидимки</b> — бан навсегда.</li>'
            '<li><b>Оскорбления / флуд в микрофон</b> — мут / гаг.</li>'
            '<li><b>Реклама других серверов</b> — бан.</li>'
            '<li><b>Не мешай команде:</b> выполняй задачу карты (C4 / заложники).</li>'
            '</ol><p style="text-align:center;color:#39d2f7">Разбан / жалобы: {CONTACTS}</p></div></body></html>'
        ),
    },
    "vip_shop": {
        "name_ru": "Привилегии VIP / ADMIN (Таблица тарифов)",
        "html": (
            '<!DOCTYPE html><html><head><meta charset="utf-8"><style>'
            'body{margin:0;padding:12px;background:#0d1017;color:#eef3fa;font-family:Tahoma,Arial,sans-serif;font-size:12px}'
            'h2{margin:0 0 8px;color:#f5c352;text-align:center}'
            'table{width:100%;border-collapse:collapse;background:#161d2b}'
            'th,td{border:1px solid #2b384e;padding:7px;text-align:left}'
            'th{background:#1f2a3d;color:#f5c352}'
            '</style></head><body>'
            '<h2>ПРИВИЛЕГИИ — {SERVER_NAME}</h2>'
            '<table><tr><th>Тариф</th><th>Что входит</th><th>Цена</th></tr>'
            '<tr><td><b>VIP</b></td><td>Броня + гранаты, меню оружия, тег, +HP за фраг</td><td>150 ₽/мес</td></tr>'
            '<tr><td><b>VIP PRO</b></td><td>Всё из VIP + эксклюзивные скины + авто-респавн</td><td>250 ₽/мес</td></tr>'
            '<tr><td><b>ADMIN</b></td><td>Кик/бан/мут/голосование за карту + VIP PRO</td><td>400 ₽/мес</td></tr>'
            '</table><p style="text-align:center;color:#39d2f7;margin-top:8px">Покупка: {CONTACTS} | IP: {SERVER_IP}</p>'
            '</body></html>'
        ),
    },
    "redirect": {
        "name_ru": "Короткий веб-редирект (Если страница > 1536 байт!)",
        "html": (
            '<!DOCTYPE html><html><head>'
            '<meta charset="utf-8">'
            '<meta http-equiv="refresh" content="0;url={URL}">'
            '</head><body style="background:#0e121a;color:#f5c352;font-family:Tahoma;text-align:center;padding-top:40px">'
            'Загрузка {SERVER_NAME}...</body></html>'
        ),
    },
}


def measure_motd_bytes(html_text: str) -> dict[str, Any]:
    """Measure exact UTF-8 and CP1251 byte sizes against GoldSrc CS 1.6 SVC_MOTD 1536-byte hard ceiling."""
    utf8_len = len(html_text.encode("utf-8"))
    cp1251_len = len(html_text.encode("cp1251", errors="replace"))
    warnings: list[str] = []
    if utf8_len > CS16_MOTD_HARD_BYTE_LIMIT:
        warnings.append(
            f"UTF-8 размер {utf8_len} байт превышает жёсткий лимит CS 1.6 ({CS16_MOTD_HARD_BYTE_LIMIT} байт) — "
            "MOTD обрежется в игре! Нажмите «Сжать HTML» или используйте короткий веб-редирект."
        )
    low = html_text.lower()
    if any(tok in low for tok in ("display:flex", "display: flex", "display:grid", "display: grid", "var(--")):
        warnings.append("Обнаружен современный CSS (flex/grid/var) — в старом движке MOTD Steam CS 1.6 используйте table/inline-стили.")
    if "<script" in low:
        warnings.append("Тег <script> часто блокируется или зависает в встроенном браузере CS 1.6.")
    return {
        "utf8_bytes": utf8_len,
        "cp1251_bytes": cp1251_len,
        "limit_bytes": CS16_MOTD_HARD_BYTE_LIMIT,
        "fits_utf8": utf8_len <= CS16_MOTD_HARD_BYTE_LIMIT,
        "fits_cp1251": cp1251_len <= CS16_MOTD_HARD_BYTE_LIMIT,
        "usage_pct": round(100.0 * utf8_len / float(CS16_MOTD_HARD_BYTE_LIMIT), 1),
        "warnings": warnings,
    }


def optimize_motd_html(html_text: str) -> str:
    """Minify HTML/CSS whitespace & comments safely to squeeze MOTD cleanly under 1536 bytes."""
    s = re.sub(r"<!--[\s\S]*?-->", "", html_text)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r">\s+<", "><", s)
    s = re.sub(r"\s*([{}:;,])\s*", r"\1", s)
    return s.strip()


def render_motd_template(
    template_key: str,
    server_name: str = "SPARTA PUBLIC CS 1.6",
    server_ip: str = "79.175.93.155:27015",
    contacts: str = "t.me/myserver",
    url: str = "https://example.com",
) -> str:
    """Safely render a CS 1.6 MOTD template without colliding with CSS curly braces."""
    tpl = MOTD_TEMPLATES.get(template_key, MOTD_TEMPLATES["welcome"])["html"]
    return (
        tpl.replace("{SERVER_NAME}", server_name.strip() or "CS 1.6 Server")
        .replace("{SERVER_IP}", server_ip.strip() or "127.0.0.1:27015")
        .replace("{CONTACTS}", contacts.strip() or "t.me/server")
        .replace("{URL}", url.strip() or "https://example.com")
    )


def build_motd_redirect_html(url: str, server_name: str = "CS 1.6 Server") -> str:
    """Build an ultra-compact (~210 bytes) CS 1.6 MOTD redirect page pointing to an external web URL."""
    u = url.strip()
    if u and not u.lower().startswith(("http://", "https://")):
        u = "https://" + u
    return render_motd_template("redirect", server_name=server_name, url=u)
