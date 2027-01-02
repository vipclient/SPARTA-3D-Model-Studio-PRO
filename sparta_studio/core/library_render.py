"""Model Collection Library Manager & CS-SPARTA.COM / GameCMS Render Studio (PNG/JPEG/WebP/Spinning GIF) (Section 21)."""

from __future__ import annotations

import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

import imageio.v2 as imageio
import numpy as np
from PIL import Image, ImageDraw

from sparta_studio.app_info import user_data_dir
from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.paint_decal import load_ttf_font


LIBRARY_CATEGORIES = [
    "Оружие",
    "Ножи",
    "Игроки",
    "Перчатки / Руки",
    "VIP / ADMIN",
    "Гранаты / Бомба",
    "Прочее",
]


def _guess_category(filename: str) -> str:
    low = filename.lower()
    if "knife" in low or "bayonet" in low or "karambit" in low or "m9" in low:
        return "Ножи"
    if "glove" in low or "hand" in low:
        return "Перчатки / Руки"
    if any(k in low for k in ("vip", "admin", "boss", "sparta")):
        return "VIP / ADMIN"
    if any(k in low for k in ("hegrenade", "flashbang", "smokegrenade", "c4", "backpack")):
        return "Гранаты / Бомба"
    if low.startswith(("v_", "p_", "w_")):
        return "Оружие"
    if any(k in low for k in ("sas", "urban", "terror", "leet", "arctic", "gsg9", "gign", "guerilla", "player")):
        return "Игроки"
    return "Прочее"


class ModelLibraryIndex:
    """Persistent searchable library with categories, tags, favorites, duplicates, and presets."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (user_data_dir() / "library_index.json")
        self.thumbs_dir = user_data_dir() / "thumbnails"
        self.thumbs_dir.mkdir(parents=True, exist_ok=True)
        self.data: dict[str, Any] = {"items": [], "presets": []}
        self.load()

    def load(self) -> None:
        if self.db_path.is_file():
            try:
                self.data = json.loads(self.db_path.read_text(encoding="utf-8"))
            except Exception:
                self.data = {"items": [], "presets": []}

    def save(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")

    def scan_folder(self, folder: str | Path) -> int:
        root = Path(folder).resolve()
        existing = {it["path"].lower(): it for it in self.data.get("items", [])}
        added = 0
        for p in sorted(root.rglob("*.mdl")):
            if not p.is_file() or p.name.lower().endswith("t.mdl"):
                continue
            key = str(p).lower()
            if key in existing:
                continue
            try:
                m = parse_mdl(p, decode_animations=False)
                fh = hashlib.sha256(m.raw_bytes[:65536]).hexdigest()[:16]
                self.data["items"].append({
                    "path": str(p),
                    "name": p.name,
                    "category": _guess_category(p.name),
                    "tags": [m.model_role()],
                    "favorite": False,
                    "triangles": m.total_triangles(),
                    "size": m.file_size,
                    "textures": len(m.textures),
                    "sequences": len(m.sequences),
                    "hash": fh,
                    "added_at": time.strftime("%Y-%m-%d %H:%M"),
                    "thumbnail": "",
                })
                added += 1
            except Exception:
                continue
        self.save()
        return added

    def search(self, query: str = "", category: str = "Все", only_favorites: bool = False, sort_by: str = "name") -> list[dict[str, Any]]:
        q = query.strip().lower()
        out = []
        for it in self.data.get("items", []):
            if only_favorites and not it.get("favorite"):
                continue
            if category and category != "Все" and it.get("category") != category:
                continue
            if q:
                hay = (it["name"] + " " + " ".join(it.get("tags", [])) + " " + it.get("category", "")).lower()
                if q not in hay:
                    continue
            out.append(it)
        if sort_by == "size":
            out.sort(key=lambda x: x.get("size", 0), reverse=True)
        elif sort_by == "triangles":
            out.sort(key=lambda x: x.get("triangles", 0), reverse=True)
        else:
            out.sort(key=lambda x: x.get("name", "").lower())
        return out

    def toggle_favorite(self, path: str) -> bool:
        for it in self.data.get("items", []):
            if it["path"].lower() == path.lower():
                it["favorite"] = not it.get("favorite", False)
                self.save()
                return it["favorite"]
        return False

    def set_tags_and_category(self, path: str, category: str, tags: list[str]) -> None:
        for it in self.data.get("items", []):
            if it["path"].lower() == path.lower():
                it["category"] = category
                it["tags"] = tags
                self.save()
                return

    def find_duplicates(self) -> list[list[dict[str, Any]]]:
        by_h: dict[str, list[dict[str, Any]]] = {}
        for it in self.data.get("items", []):
            by_h.setdefault(it.get("hash", ""), []).append(it)
        return [g for h, g in by_h.items() if h and len(g) > 1]


# ---------------------------------------------------------------------------
# Render Studio Post-Processing & Spinning GIF Generator (Section 21)
# ---------------------------------------------------------------------------

def compose_studio_render(
    fg_rgba: Image.Image,
    out_size: tuple[int, int] = (800, 600),
    bg_mode: str = "transparent",    # transparent | sparta_gradient | solid
    bg_hex: str = "#141820",
    watermark_text: str = "CS-SPARTA.COM",
) -> Image.Image:
    """Compose final store/GameCMS preview card with transparent or SPARTA gradient background and watermark."""
    w, h = out_size
    fg = fg_rgba.convert("RGBA")
    # Preserve aspect ratio fit
    fg.thumbnail((w, h), Image.Resampling.LANCZOS)

    if bg_mode == "transparent":
        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    elif bg_mode == "solid":
        s = bg_hex.strip().lstrip("#")
        rgb = (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)) if len(s) == 6 else (20, 24, 32)
        canvas = Image.new("RGBA", (w, h), (*rgb, 255))
    else:
        # SPARTA dark graphite + subtle crimson-gold studio radial vignette
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        nx = (xx / max(1.0, w) - 0.5) * 2.0
        ny = (yy / max(1.0, h) - 0.5) * 2.0
        rad = np.clip(1.0 - np.sqrt(nx * nx + ny * ny) * 0.75, 0.0, 1.0)
        arr = np.zeros((h, w, 4), dtype=np.uint8)
        arr[..., 0] = np.clip(18 + rad * 36, 0, 255).astype(np.uint8)
        arr[..., 1] = np.clip(20 + rad * 22, 0, 255).astype(np.uint8)
        arr[..., 2] = np.clip(26 + rad * 24, 0, 255).astype(np.uint8)
        arr[..., 3] = 255
        canvas = Image.fromarray(arr, mode="RGBA")

    px = (w - fg.width) // 2
    py = (h - fg.height) // 2
    canvas.alpha_composite(fg, (px, py))

    if watermark_text.strip():
        draw = ImageDraw.Draw(canvas)
        font = load_ttf_font("Segoe UI Bold", max(14, int(h * 0.032)))
        bb = draw.textbbox((0, 0), watermark_text, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        wx, wy = w - tw - 16, h - th - 14
        draw.text((wx + 1, wy + 1), watermark_text, font=font, fill=(0, 0, 0, 170))
        draw.text((wx, wy), watermark_text, font=font, fill=(240, 192, 72, 200))
    return canvas


def save_studio_render(img: Image.Image, out_path: str | Path) -> Path:
    dst = Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    ext = dst.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        img.convert("RGB").save(dst, format="JPEG", quality=94)
    elif ext == ".webp":
        img.save(dst, format="WEBP", quality=92)
    else:
        img.save(dst, format="PNG")
    return dst


def capture_turntable_gif(
    viewport,
    out_gif_path: str | Path,
    num_frames: int = 24,
    out_size: tuple[int, int] = (480, 360),
    fps: float = 15.0,
    bg_mode: str = "sparta_gradient",
    watermark_text: str = "CS-SPARTA.COM",
    progress=None,
) -> Path:
    """Capture a smooth 360-degree spinning GIF preview directly from the OpenGL viewport (Section 21)."""
    dst = Path(out_gif_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    orig_yaw = viewport.cam_yaw
    orig_rot = viewport.auto_rotate
    viewport.auto_rotate = False
    frames = []
    try:
        for i in range(max(6, num_frames)):
            if progress is not None:
                progress(i, max(6, num_frames))
            viewport.cam_yaw = orig_yaw + (2.0 * math.pi * i) / float(num_frames)
            raw = viewport.capture_rgba_pil(transparent_bg=(bg_mode != "solid"), hide_grid=True)
            comp = compose_studio_render(raw, out_size=out_size, bg_mode=bg_mode if bg_mode != "transparent" else "sparta_gradient", watermark_text=watermark_text)
            frames.append(np.array(comp.convert("RGB"), dtype=np.uint8))
    finally:
        viewport.cam_yaw = orig_yaw
        viewport.auto_rotate = orig_rot
        viewport.update()

    imageio.mimsave(str(dst), frames, duration=1.0 / max(1.0, fps), loop=0)
    return dst


def compose_catalog_card(
    fg_rgba: Image.Image,
    title_text: str,
    subtitle_text: str = "",
    out_size: tuple[int, int] = (640, 420),
    bg_mode: str = "sparta_gradient",
    brand_text: str = "CS-SPARTA.COM",
) -> Image.Image:
    """Compose a ready-to-publish GameCMS / Telegram skin card with title banner & brand badge."""
    w, h = out_size
    base = compose_studio_render(
        fg_rgba,
        out_size=(w, h),
        bg_mode=bg_mode,
        watermark_text="" if bg_mode == "transparent" else brand_text,
    )
    if bg_mode == "transparent":
        return base

    draw = ImageDraw.Draw(base)
    # Top accent bar + crisp bottom dark plate for skin title & pev_body/pev_skin badge
    draw.rectangle([0, 0, w, 4], fill=(181, 32, 38, 255))
    bar_h = max(46, int(h * 0.14))
    plate = Image.new("RGBA", (w, bar_h), (12, 14, 20, 215))
    base.alpha_composite(plate, (0, h - bar_h))
    draw = ImageDraw.Draw(base)
    draw.line([(0, h - bar_h), (w, h - bar_h)], fill=(232, 192, 103, 180), width=1)

    f_title = load_ttf_font("Segoe UI Bold", max(15, int(bar_h * 0.36)))
    f_sub = load_ttf_font("Segoe UI", max(11, int(bar_h * 0.25)))
    draw.text((14, h - bar_h + 7), title_text[:48], font=f_title, fill=(246, 196, 83, 255))
    if subtitle_text:
        draw.text((14, h - bar_h + max(24, int(bar_h * 0.52))), subtitle_text[:64], font=f_sub, fill=(190, 200, 216, 235))
    return base


def build_contact_sheet(
    cards: list[Image.Image],
    out_path: str | Path,
    cols: int = 4,
    cell_size: tuple[int, int] = (320, 210),
) -> Path:
    """Assemble multiple rendered sub-model cards into a single Telegram/GameCMS overview collage PNG."""
    if not cards:
        raise ValueError("Нет карточек для сборки коллажа.")
    c = max(1, min(cols, len(cards)))
    rows = int(math.ceil(len(cards) / float(c)))
    cw, ch = cell_size
    pad = 8
    sheet = Image.new("RGBA", (c * cw + (c + 1) * pad, rows * ch + (rows + 1) * pad), (15, 17, 23, 255))
    for i, card in enumerate(cards):
        r_i = i // c
        c_i = i % c
        thumb = card.convert("RGBA").resize((cw, ch), Image.Resampling.LANCZOS)
        sheet.alpha_composite(thumb, (pad + c_i * (cw + pad), pad + r_i * (ch + pad)))
    return save_studio_render(sheet, out_path)


def batch_render_submodels_and_skins(
    viewport,
    out_dir: str | Path,
    mode: str = "body",              # "body" | "skin" | "both"
    bodypart_idx: int = 0,
    out_size: tuple[int, int] = (640, 420),
    bg_mode: str = "sparta_gradient",
    ext: str = ".png",
    brand_text: str = "CS-SPARTA.COM",
    make_collage: bool = True,
) -> dict[str, Any]:
    """
    Automatically iterate through every pev_body submodel and/or pev_skin family of the currently
    loaded MDL in `viewport`, render crisp GameCMS/Telegram preview cards, and restore state!
    """
    if viewport.primary is None:
        raise RuntimeError("Сначала откройте 3D-модель .mdl.")

    mdl = viewport.primary.mdl
    out_d = Path(out_dir).resolve()
    out_d.mkdir(parents=True, exist_ok=True)
    clean_ext = ext if ext.startswith(".") else "." + ext

    orig_body = list(viewport.primary.selected_body)
    orig_skin = int(viewport.primary.selected_skin)
    orig_playing = bool(viewport.anim_playing)
    viewport.anim_playing = False

    # Pick target bodypart (prefer one with >1 submodels if default has only 1)
    bp_i = max(0, min(bodypart_idx, max(0, len(mdl.bodyparts) - 1)))
    if mode in ("body", "both") and mdl.bodyparts and len(mdl.bodyparts[bp_i].submodels) <= 1:
        for cand_i, bp in enumerate(mdl.bodyparts):
            if len(bp.submodels) > 1:
                bp_i = cand_i
                break

    combos: list[tuple[int, int, str]] = []
    n_skins = max(1, mdl.numskinfamilies)
    if mode == "skin":
        cur_sm = orig_body[bp_i] if bp_i < len(orig_body) else 0
        for sk in range(n_skins):
            combos.append((cur_sm, sk, f"skin_{sk:02d}"))
    elif mode == "both":
        subs = mdl.bodyparts[bp_i].submodels if mdl.bodyparts else []
        for sm in subs:
            if sm.numtris == 0 or sm.name.lower() == "blank":
                continue
            for sk in range(n_skins):
                combos.append((sm.index, sk, f"{sm.name}_skin{sk}"))
    else:
        subs = mdl.bodyparts[bp_i].submodels if mdl.bodyparts else []
        for sm in subs:
            if sm.numtris == 0 or sm.name.lower() == "blank":
                continue
            combos.append((sm.index, orig_skin, sm.name))

    if not combos:
        combos = [(0, 0, mdl.path.stem)]

    saved_files: list[str] = []
    cards: list[Image.Image] = []
    orig_body_val = int(getattr(viewport.primary, "body_value", 0)) if viewport.primary else 0
    try:
        for idx, (sm_i, sk_i, label) in enumerate(combos):
            eff_bv = viewport.set_body_submodel(bp_i, sm_i) if mdl.bodyparts else 0
            viewport.set_skin_family(sk_i)
            raw = viewport.capture_rgba_pil(transparent_bg=(bg_mode != "solid"), hide_grid=True)
            safe_lbl = "".join(ch for ch in label if ch.isalnum() or ch in ("_", "-")).strip("_") or f"item_{idx:02d}"
            title = f"{mdl.path.stem} — {label}"
            sub = f"pev_body = {eff_bv}  |  pev_skin = {sk_i}"
            card = compose_catalog_card(
                raw, title_text=title, subtitle_text=sub,
                out_size=out_size, bg_mode=bg_mode, brand_text=brand_text,
            )
            dst = out_d / f"{idx:02d}_{safe_lbl}{clean_ext}"
            save_studio_render(card, dst)
            saved_files.append(str(dst))
            cards.append(card)
    finally:
        if hasattr(viewport, "set_body_value"):
            viewport.set_body_value(orig_body_val)
        for i_b, sm_v in enumerate(orig_body):
            viewport.set_body_submodel(i_b, sm_v, sync_linked=False)
        viewport.set_skin_family(orig_skin)
        viewport.anim_playing = orig_playing
        viewport.update()

    collage_path = None
    if make_collage and len(cards) > 1:
        cp = build_contact_sheet(cards, out_d / f"{mdl.path.stem}_catalog_sheet.png", cols=min(4, len(cards)))
        collage_path = str(cp)

    return {
        "out_dir": str(out_d),
        "count": len(saved_files),
        "files": saved_files,
        "collage_path": collage_path,
    }
