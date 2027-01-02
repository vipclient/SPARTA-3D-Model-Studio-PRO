"""v3.5.0 Feature #4: CS 1.6 First-Person Combat Simulator (HUD + Fire/Recoil + Muzzle Flash + Event WAV)
& Safe 1-Click Local CS 1.6 Launcher (`cstrike_addon/` sandbox — NEVER overwrites original Steam models!).
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from sparta_studio.app_info import discover_tools
from sparta_studio.core.mdl_v10 import MdlModel
from sparta_studio.core.paint_decal import load_ttf_font
from sparta_studio.core.v13_tools import find_cs16_sound_file


def detect_weapon_combat_sequences(mdl: MdlModel) -> dict[str, Any]:
    """Auto-detect idle, shoot, reload, draw, inspect sequences and event 5004 WAV sounds for a v_ weapon."""
    idle = 0
    shoots: list[int] = []
    reloads: list[int] = []
    draws: list[int] = []
    inspects: list[int] = []
    seq_sounds: dict[int, list[str]] = {}

    for s in mdl.sequences:
        lbl = s.label.strip().lower()
        if any(k in lbl for k in ("idle", "stand")) and idle == 0:
            idle = s.index
        if any(k in lbl for k in ("shoot", "fire", "attack", "slash", "stab", "throw")):
            shoots.append(s.index)
        if "reload" in lbl:
            reloads.append(s.index)
        if any(k in lbl for k in ("draw", "deploy")):
            draws.append(s.index)
        if any(k in lbl for k in ("inspect", "lookat", "f_")):
            inspects.append(s.index)

        ev_snds = [ev.options.strip() for ev in s.events if ev.event == 5004 and ev.options.strip()]
        if ev_snds:
            seq_sounds[s.index] = ev_snds

    return {
        "idle": idle,
        "shoot": shoots[0] if shoots else (min(1, len(mdl.sequences) - 1) if mdl.sequences else 0),
        "shoots_all": shoots,
        "reload": reloads[0] if reloads else idle,
        "draw": draws[0] if draws else idle,
        "inspect": inspects[0] if inspects else (draws[0] if draws else idle),
        "seq_sounds": seq_sounds,
        "has_muzzle_attachment": len(mdl.attachments) > 0,
    }


def resolve_sequence_wav_path(mdl: MdlModel, seq_idx: int) -> Path | None:
    """Resolve the first playable WAV file attached to `event 5004` of sequence `seq_idx`."""
    if not (0 <= seq_idx < len(mdl.sequences)):
        return None
    for ev in mdl.sequences[seq_idx].events:
        if ev.event == 5004 and ev.options.strip():
            found = find_cs16_sound_file(ev.options.strip(), model_path=mdl.path)
            if found is not None and found.is_file():
                return found
    return None


def render_cs16_hud_overlay_rgba(
    w: int,
    h: int,
    hp: int = 100,
    armor: int = 100,
    clip: int = 30,
    bpammo: int = 90,
    money: int = 16000,
    weapon_name: str = "AK-47",
    show_radar: bool = True,
    show_crosshair: bool = True,
    crosshair_spread: float = 0.0,
    muzzle_flash_alpha: float = 0.0,
    muzzle_uv: tuple[float, float] = (0.56, 0.56),
) -> Image.Image:
    """
    Render an authentic translucent Counter-Strike 1.6 HUD overlay (RGBA) directly over the 3D viewport:
      - Top-left CS 1.6 green circular radar
      - Top-right killfeed strip
      - Dynamic expanding CS 1.6 green crosshair
      - Bottom amber/gold HP + Armor + Timer + Ammo + Money indicators
      - Glowing warm muzzle-flash starburst when firing!
    """
    cw, ch = max(320, int(w)), max(200, int(h))
    im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)

    amber = (255, 184, 32, 220)
    amber_dim = (255, 184, 32, 130)
    green_hud = (72, 255, 96, 220)

    # 1. Muzzle Flash Starburst (when firing!)
    mf = float(np.clip(muzzle_flash_alpha, 0.0, 1.0))
    if mf > 0.03:
        mx = int(cw * muzzle_uv[0])
        my = int(ch * muzzle_uv[1])
        r_outer = int(min(cw, ch) * 0.14 * (0.65 + 0.45 * mf))
        r_inner = int(r_outer * 0.38)
        # Soft outer orange halo
        dr.ellipse([mx - r_outer, my - r_outer, mx + r_outer, my + r_outer], fill=(255, 140, 20, int(95 * mf)))
        # Crisp 8-point GoldSrc muzzle star
        pts = []
        for k in range(16):
            ang = k * (math.pi / 8.0)
            rad = r_outer if (k % 2 == 0) else r_inner
            pts.append((mx + math.cos(ang) * rad, my + math.sin(ang) * rad))
        dr.polygon(pts, fill=(255, 224, 96, int(210 * mf)))
        r_core = max(6, r_inner // 2)
        dr.ellipse([mx - r_core, my - r_core, mx + r_core, my + r_core], fill=(255, 255, 235, int(245 * mf)))

    # 2. Classic Top-Left CS 1.6 Radar
    if show_radar:
        rad_r = max(38, min(62, ch // 11))
        rx, ry = 18 + rad_r, 18 + rad_r
        dr.ellipse([rx - rad_r, ry - rad_r, rx + rad_r, ry + rad_r], fill=(16, 44, 24, 135), outline=(92, 210, 110, 175), width=2)
        dr.line([(rx - rad_r + 4, ry), (rx + rad_r - 4, ry)], fill=(92, 210, 110, 90), width=1)
        dr.line([(rx, ry - rad_r + 4), (rx, ry + rad_r - 4)], fill=(92, 210, 110, 90), width=1)
        # FOV cone & friendly dots
        dr.line([(rx, ry), (rx - rad_r // 2, ry - int(rad_r * 0.72))], fill=(140, 255, 160, 120), width=1)
        dr.line([(rx, ry), (rx + rad_r // 2, ry - int(rad_r * 0.72))], fill=(140, 255, 160, 120), width=1)
        for dx, dy, col in ((-12, -16, (90, 230, 255, 230)), (16, 10, (90, 230, 255, 230)), (4, -24, (255, 90, 70, 230))):
            dr.ellipse([rx + dx - 3, ry + dy - 3, rx + dx + 3, ry + dy + 3], fill=col)

    # 3. Dynamic CS 1.6 Green Crosshair
    if show_crosshair:
        cx, cy = cw // 2, ch // 2
        gap = int(5 + float(np.clip(crosshair_spread, 0.0, 24.0)))
        arm = 11
        dr.line([(cx - gap - arm, cy), (cx - gap, cy)], fill=green_hud, width=2)
        dr.line([(cx + gap, cy), (cx + gap + arm, cy)], fill=green_hud, width=2)
        dr.line([(cx, cy - gap - arm), (cx, cy - gap)], fill=green_hud, width=2)
        dr.line([(cx, cy + gap), (cx, cy + gap + arm)], fill=green_hud, width=2)

    # 4. Bottom CS 1.6 Amber Numeric HUD Bar (HP / Armor / Timer / Ammo / Money)
    font_lg = load_ttf_font("Consolas Bold (Техно)", max(18, min(28, ch // 24)))
    font_sm = load_ttf_font("Arial Bold", max(11, min(14, ch // 46)))
    by = ch - 42

    # Subtle bottom bar shadow backdrop
    dr.rectangle([12, by - 8, 250, ch - 10], fill=(8, 12, 18, 105))
    dr.text((22, by), f"+ {hp}", font=font_lg, fill=amber)
    ax, ay = 132, by + 3          # armor shield drawn by hand: the font has no such glyph
    dr.polygon([(ax, ay), (ax + 8, ay + 3), (ax + 16, ay), (ax + 16, ay + 10), (ax + 8, ay + 19), (ax, ay + 10)], fill=amber)
    dr.text((154, by), f"{armor}", font=font_lg, fill=amber)

    # Round Timer (bottom center)
    dr.text((cw // 2 - 34, by + 2), "1:45", font=font_lg, fill=amber_dim)

    # Ammo & Money (bottom right)
    ammo_txt = f"{clip}  |  {bpammo}"
    dr.rectangle([cw - 220, by - 40, cw - 14, ch - 10], fill=(8, 12, 18, 105))
    dr.text((cw - 170, by - 34), f"$ {money}", font=font_sm, fill=(90, 235, 110, 215))
    dr.text((cw - 195, by), ammo_txt, font=font_lg, fill=amber)

    # Top-right killfeed / weapon tag
    dr.rectangle([cw - 265, 16, cw - 14, 42], fill=(8, 12, 18, 115))
    dr.text((cw - 255, 21), f"SPARTA  [{weapon_name[:18]}]  Bot", font=font_sm, fill=(245, 200, 86, 225))
    return im


def stage_model_for_cs16_test(
    mdl_path: str | Path,
    replace_rel_path: str = "",
    cs16_exe_path: str | Path | None = None,
    map_name: str = "de_dust2",
    launch: bool = False,
) -> dict[str, Any]:
    """
    Safely stage an edited `.mdl` into Steam CS 1.6's `cstrike_addon/` directory (so stock Steam
    files in `cstrike/` are NEVER overwritten!) and optionally launch `hl.exe` directly onto `map_name`!
    """
    src_p = Path(mdl_path).resolve()
    if not src_p.is_file():
        raise FileNotFoundError(f"Модель не найдена: {src_p}")

    tools = discover_tools()
    hl_exe = Path(cs16_exe_path).resolve() if cs16_exe_path else (Path(tools["cs16_exe"]) if tools.get("cs16_exe") else None)
    if hl_exe is None or not hl_exe.is_file():
        raise FileNotFoundError("Не найден hl.exe (Steam CS 1.6). Укажите путь к hl.exe вручную.")

    hl_dir = hl_exe.parent
    addon_root = (hl_dir / "cstrike_addon").resolve()

    # Auto-infer destination path inside cstrike_addon/models/
    rel = (replace_rel_path or "").strip().replace("\\", "/").lstrip("/")
    if not rel:
        low = src_p.name.lower()
        if low.startswith(("v_", "p_", "w_")):
            rel = f"models/{src_p.name}"
        else:
            # Default player test slot: CT sas.mdl
            rel = "models/player/sas/sas.mdl"

    parts = [seg for seg in rel.split("/") if seg]
    if not parts or any(seg in (".", "..") or ":" in seg for seg in parts):
        raise ValueError(f"Небезопасный путь внутри cstrike_addon: {rel}")
    rel = "/".join(parts)
    dst_p = (addon_root / rel).resolve()
    if addon_root not in dst_p.parents:
        raise ValueError(f"Путь выходит за пределы песочницы cstrike_addon: {rel}")
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_p, dst_p)

    # Record staged test file in manifest so user can clean it up in 1 click!
    man_p = addon_root / ".sparta_test_manifest.json"
    staged_list: list[str] = []
    if man_p.is_file():
        try:
            staged_list = json.loads(man_p.read_text(encoding="utf-8"))
        except Exception:
            staged_list = []
    if rel not in staged_list:
        staged_list.append(rel)
    man_p.write_text(json.dumps(staged_list, indent=2), encoding="utf-8")

    clean_map = "".join(c for c in (map_name or "de_dust2").strip() if c.isalnum() or c in ("_", "-")) or "de_dust2"
    cmd = [
        str(hl_exe),
        "-game", "cstrike",
        "-windowed",
        "+sv_cheats", "1",
        "+allow_custom_addon", "1",
        "+map", clean_map,
    ]

    pid = None
    if launch:
        proc = subprocess.Popen(cmd, cwd=str(hl_dir))
        pid = proc.pid

    return {
        "ok": True,
        "hl_exe": str(hl_exe),
        "staged_path": str(dst_p),
        "rel_path": rel,
        "command": cmd,
        "launched": launch,
        "pid": pid,
    }


def cleanup_cs16_test_sandbox(cs16_exe_path: str | Path | None = None) -> dict[str, Any]:
    """Remove only files previously copied by SPARTA into `cstrike_addon/`."""
    tools = discover_tools()
    hl_exe = Path(cs16_exe_path).resolve() if cs16_exe_path else (Path(tools["cs16_exe"]) if tools.get("cs16_exe") else None)
    if hl_exe is None or not hl_exe.is_file():
        return {"ok": False, "removed": 0}
    addon_root = (hl_exe.parent / "cstrike_addon").resolve()
    man_p = addon_root / ".sparta_test_manifest.json"
    if not man_p.is_file():
        return {"ok": True, "removed": 0}
    removed = 0
    try:
        items = json.loads(man_p.read_text(encoding="utf-8"))
        for rel in items:
            raw = str(rel or "").replace("\\", "/").lstrip("/")
            parts = [seg for seg in raw.split("/") if seg]
            if not parts or any(seg in (".", "..") or ":" in seg for seg in parts):
                continue
            fp = (addon_root / "/".join(parts)).resolve()
            if addon_root in fp.parents and fp.is_file():
                fp.unlink()
                removed += 1
        man_p.unlink(missing_ok=True)
    except Exception:
        pass
    return {"ok": True, "removed": removed}
