"""Feature 10 (v3.0.0): Complete CS 1.6 Server cstrike/ Auditor & 1-Click Auto-Healer.

Scans models/, sprites/, and sound/ inside any cstrike/ folder:
  - GoldSrc 512 precache ceiling check
  - Broken / missing *T.mdl external textures (auto-fixable via embed_t_mdl_into_main!)
  - Heavy models (>3 MB) & high-poly models (>10k tris)
  - Broken / oversized sprites (>1 MB or >512px) (auto-fixable via auto-crop + resize!)
  - Incompatible CS 1.6 WAV files (Stereo / >22050 Hz / 24-bit / float — play SILENT in GoldSrc! Auto-fixable!)
  - Generates complete FastDL manifest + Health Score (0..100) + 1-click Auto-Heal with .bak safety!
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.spr_v2 import parse_spr
from sparta_studio.core.v19_sprite_studio import autocrop_sprite_frames, build_spr_studio_file
from sparta_studio.core.v30_sound_studio import decode_audio_file, inspect_goldsrc_wav, process_audio_to_goldsrc_wav
from sparta_studio.core.wad3 import embed_t_mdl_into_main, inspect_t_mdl_status


def audit_cs16_server_dir(cstrike_dir: str | Path, max_files_per_kind: int = 400) -> dict[str, Any]:
    """Comprehensive health audit of a CS 1.6 cstrike/ directory (models + sprites + sound + FastDL)."""
    root = Path(cstrike_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Папка сервера не найдена: {root}")

    findings: list[dict[str, Any]] = []
    fastdl_relpaths: list[str] = []
    total_bytes = 0

    models_dir = root / "models"
    sprites_dir = root / "sprites"
    sound_dir = root / "sound"

    mdl_files = sorted(models_dir.rglob("*.mdl"))[:max_files_per_kind] if models_dir.is_dir() else []
    spr_files = sorted(sprites_dir.rglob("*.spr"))[:max_files_per_kind] if sprites_dir.is_dir() else []
    wav_files = sorted(sound_dir.rglob("*.wav"))[:max_files_per_kind] if sound_dir.is_dir() else []

    # 1. Audit Models (.mdl)
    mdl_aux_skipped = 0
    for mp in mdl_files:
        rel = mp.relative_to(root).as_posix()
        fastdl_relpaths.append(rel)
        sz = mp.stat().st_size
        total_bytes += sz
        if mp.stem.lower().endswith("t") and mp.with_name(mp.stem[:-1] + mp.suffix).is_file():
            mdl_aux_skipped += 1
            continue
        try:
            t_st = inspect_t_mdl_status(mp)
            if t_st.get("uses_external_t"):
                if t_st.get("t_exists"):
                    findings.append({
                        "severity": "warn",
                        "kind": "mdl_external_t",
                        "path": str(mp),
                        "rel": rel,
                        "fixable": True,
                        "message": f"Внешний *T.mdl ({Path(t_st['t_path']).name}) — лучше вшить внутрь .mdl для FastDL.",
                    })
                else:
                    findings.append({
                        "severity": "error",
                        "kind": "mdl_missing_t",
                        "path": str(mp),
                        "rel": rel,
                        "fixable": False,
                        "message": "КРИТИЧНО: Отсутствует внешний файл текстур *T.mdl (сервер/клиент вылетит!).",
                    })
            m = parse_mdl(mp, decode_animations=False)
            tris = m.total_triangles()
            if sz > 3 * 1024 * 1024:
                findings.append({
                    "severity": "warn",
                    "kind": "mdl_heavy",
                    "path": str(mp),
                    "rel": rel,
                    "fixable": False,
                    "message": f"Тяжёлая модель для FastDL: {sz / (1024 * 1024):.2f} МБ ({tris} полиг.).",
                })
            elif tris > 12000:
                findings.append({
                    "severity": "warn",
                    "kind": "mdl_highpoly",
                    "path": str(mp),
                    "rel": rel,
                    "fixable": False,
                    "message": f"Много полигонов ({tris} tris) — возможны просадки FPS у игроков.",
                })
        except Exception as exc:
            findings.append({
                "severity": "error",
                "kind": "mdl_corrupt",
                "path": str(mp),
                "rel": rel,
                "fixable": False,
                "message": f"Ошибка чтения MDL: {str(exc)[:110]}",
            })

    # 2. Audit Sprites (.spr)
    for sp in spr_files:
        rel = sp.relative_to(root).as_posix()
        fastdl_relpaths.append(rel)
        sz = sp.stat().st_size
        total_bytes += sz
        try:
            sf = parse_spr(sp)
            if sz > 1024 * 1024 or sf.width > 512 or sf.height > 512:
                findings.append({
                    "severity": "warn",
                    "kind": "spr_heavy",
                    "path": str(sp),
                    "rel": rel,
                    "fixable": True,
                    "message": f"Тяжёлый спрайт ({sf.width}×{sf.height}, {sf.num_frames} кадр., {sz // 1024} КБ) — можно сжать под FastDL.",
                })
        except Exception as exc:
            findings.append({
                "severity": "error",
                "kind": "spr_corrupt",
                "path": str(sp),
                "rel": rel,
                "fixable": False,
                "message": f"Повреждённый SPR: {str(exc)[:110]}",
            })

    # 3. Audit Sounds (.wav)
    for wp in wav_files:
        rel = wp.relative_to(root).as_posix()
        fastdl_relpaths.append(rel)
        sz = wp.stat().st_size
        total_bytes += sz
        wa = inspect_goldsrc_wav(wp)
        if not wa["ok"]:
            findings.append({
                "severity": "error" if any("тишина" in x or "хрип" in x or "22050" in x for x in wa["issues"]) else "warn",
                "kind": "wav_bad_format",
                "path": str(wp),
                "rel": rel,
                "fixable": True,
                "message": "; ".join(wa["issues"]),
            })

    # 4. Precache 512 check
    precache_est = (len(mdl_files) - mdl_aux_skipped) + len(spr_files)
    if precache_est > 450:
        findings.insert(0, {
            "severity": "error" if precache_est >= 512 else "warn",
            "kind": "precache_limit",
            "path": str(root),
            "rel": "cstrike/",
            "fixable": False,
            "message": f"Опасно близко к лимиту GoldSrc 512 precache: найдено {precache_est} моделей+спрайтов!",
        })

    n_err = sum(1 for f in findings if f["severity"] == "error")
    n_warn = sum(1 for f in findings if f["severity"] == "warn")
    n_fixable = sum(1 for f in findings if f["fixable"])
    score = max(0, min(100, 100 - n_err * 12 - n_warn * 3))

    return {
        "root": str(root),
        "health_score": score,
        "models_scanned": len(mdl_files),
        "sprites_scanned": len(spr_files),
        "wavs_scanned": len(wav_files),
        "precache_estimate": precache_est,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "errors": n_err,
        "warnings": n_warn,
        "fixable_count": n_fixable,
        "findings": findings,
        "fastdl_list": fastdl_relpaths,
    }


def autofix_cs16_server_issues(findings: list[dict[str, Any]], create_backup: bool = True) -> dict[str, Any]:
    """Automatically heal all fixable issues (bad WAVs -> GoldSrc PCM, external *T.mdl -> embedded, heavy .spr -> optimized)."""
    fixed: list[str] = []
    failed: list[str] = []

    for item in findings:
        if not item.get("fixable"):
            continue
        p = Path(item["path"])
        kind = item.get("kind", "")
        if not p.is_file():
            continue
        try:
            if create_backup:
                bak = p.with_name(p.name + ".bak")
                if not bak.exists():
                    shutil.copy2(p, bak)

            if kind == "wav_bad_format":
                dec = decode_audio_file(p)
                res = process_audio_to_goldsrc_wav(
                    dec["samples"], dec["sample_rate"], p,
                    target_sr=22050, bits=16, normalize_db=-1.5,
                )
                if res["ok"]:
                    fixed.append(f"WAV починен: {item['rel']} (22050 Hz Mono 16-bit, {res['wav_size'] // 1024} КБ)")
                else:
                    failed.append(f"{item['rel']}: не прошёл повторный аудит")

            elif kind == "mdl_external_t":
                embed_t_mdl_into_main(p, p, create_backup=False)
                fixed.append(f"*T.mdl вшит внутрь: {item['rel']}")

            elif kind == "spr_heavy":
                sf = parse_spr(p)
                imgs = [sf.frame_to_rgba(i) for i in range(sf.num_frames)]
                imgs = autocrop_sprite_frames(imgs, padding_px=2, uniform_union=True, additive_black=(sf.tex_format == 1))
                nw = min(256, max(16, (sf.width // 2) * 2))
                nh = min(256, max(16, (sf.height // 2) * 2))
                res = build_spr_studio_file(
                    imgs, p, spr_type=sf.spr_type, tex_format=sf.tex_format,
                    width=nw, height=nh, fit_mode="contain",
                )
                fixed.append(f"SPR сжат под FastDL: {item['rel']} ({nw}×{nh}, {res['spr_size'] // 1024} КБ)")
        except Exception as exc:
            failed.append(f"{item['rel']}: {exc}")

    return {"fixed_count": len(fixed), "failed_count": len(failed), "fixed": fixed, "failed": failed}
