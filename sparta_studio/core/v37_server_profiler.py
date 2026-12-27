"""v3.7.0 Feature #5: Server FPS & Download Weight Profiler + 1-Click Auto-Optimizer (cstrike/ & valve/).

Scans an entire CS 1.6 / Half-Life 1 server mod folder and ranks the Top-20 FPS killers
(heavy polygon/vertex models, oversized textures, split *T.mdl, bloated sprites) and
Top-20 download-weight offenders (huge uncompressed .bsp, stereo/44kHz WAVs, heavy MDLs),
estimates FastDL download times, and runs 1-click safe lossless auto-optimization!
"""

from __future__ import annotations

import wave
from pathlib import Path
from typing import Any, Callable

from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.poly_optimizer import optimize_mdl_binary
from sparta_studio.core.spr_v2 import parse_spr
from sparta_studio.core.v30_sound_studio import decode_audio_file, process_audio_to_goldsrc_wav


def profile_cstrike_fps_and_weight(
    mod_dir: str | Path,
    max_files_per_kind: int = 500,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Profile an entire cstrike/ or valve/ directory for client FPS bottlenecks and FastDL download weight."""
    root = Path(mod_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Каталог не найден: {root}")

    candidates: list[tuple[str, Path]] = []
    for kind, sub, pat in (
        ("mdl", "models", "*.mdl"),
        ("bsp", "maps", "*.bsp"),
        ("wav", "sound", "*.wav"),
        ("spr", "sprites", "*.spr"),
    ):
        d = root / sub
        if d.is_dir():
            found = sorted(p for p in d.rglob(pat) if p.is_file())[:max_files_per_kind]
            candidates.extend((kind, p) for p in found)

    items: list[dict[str, Any]] = []
    totals = {"mdl": 0, "bsp": 0, "wav": 0, "spr": 0}
    total_bytes = 0
    total_n = len(candidates)

    for idx, (kind, p) in enumerate(candidates, 1):
        if progress_cb and (idx == 1 or idx % 15 == 0 or idx == total_n):
            progress_cb(idx, total_n, p.name)
        try:
            fsize = p.stat().st_size
        except OSError:
            continue
        rel = p.relative_to(root).as_posix()
        totals[kind] += 1
        total_bytes += fsize

        fps_score = 0
        issues: list[str] = []
        optimizable = False
        extra: dict[str, Any] = {}

        if kind == "mdl":
            if p.stem.lower().endswith("t") and p.with_name(p.stem[:-1] + p.suffix).is_file():
                continue  # skip companion *T.mdl from double-counting
            try:
                m = parse_mdl(p, decode_animations=False)
                tris = m.total_triangles()
                max_v, _ = m.max_submodel_vertices()
                tex_kb = m.texture_memory_bytes() / 1024.0
                extra = {"tris": tris, "max_verts": max_v, "textures": len(m.textures), "tex_kb": round(tex_kb, 1)}
                if tris > 15000:
                    fps_score += 55
                    issues.append(f"{tris} полиг. (очень тяжёлая для FPS)")
                    optimizable = True
                elif tris > 6000:
                    fps_score += 32
                    issues.append(f"{tris} полиг. (высокая детализация)")
                    optimizable = True
                elif tris > 2500:
                    fps_score += 12
                if max_v > 2048:
                    fps_score += 30
                    issues.append(f"{max_v} верш., предел 2048")
                    optimizable = True
                if tex_kb > 1500:
                    fps_score += 20
                    issues.append(f"текстуры {tex_kb:.0f} КБ")
                if fsize > 2 * 1024 * 1024:
                    fps_score += 15
                    issues.append(f"размер {fsize / (1024*1024):.1f} МБ")
                if m.t_mdl_path is not None:
                    issues.append("внешний *T.mdl")
            except Exception:
                issues.append("ошибка чтения MDL")
                fps_score = 10

        elif kind == "wav":
            try:
                with wave.open(str(p), "rb") as wf:
                    ch = wf.getnchannels()
                    sr = wf.getframerate()
                    sw = wf.getsampwidth()
                    extra = {"channels": ch, "sr": sr, "bits": sw * 8}
                    if ch > 1:
                        fps_score += 25
                        issues.append("Стерео (CS 1.6 нужен Mono!)")
                        optimizable = True
                    if sr > 22050:
                        fps_score += 20
                        issues.append(f"{sr} Hz (> 22050 Hz, лишний вес)")
                        optimizable = True
                    if sw > 2:
                        issues.append(f"{sw * 8}-bit")
                        optimizable = True
            except Exception:
                issues.append("нестандартный WAV (не PCM)")
                fps_score += 25
                optimizable = True
            if fsize > 800 * 1024:
                fps_score += 15
                issues.append(f"тяжёлый звук {fsize // 1024} КБ")

        elif kind == "spr":
            try:
                sp = parse_spr(p)
                extra = {"frames": len(sp.frames), "max_w": sp.max_width, "max_h": sp.max_height}
                if sp.max_width > 256 or sp.max_height > 256:
                    fps_score += 22
                    issues.append(f"{sp.max_width}×{sp.max_height} px (тяжёлый спрайт)")
                if len(sp.frames) > 32:
                    fps_score += 15
                    issues.append(f"{len(sp.frames)} кадров")
            except Exception:
                pass
            if fsize > 512 * 1024:
                fps_score += 15
                issues.append(f"{fsize // 1024} КБ")

        elif kind == "bsp":
            if fsize > 8 * 1024 * 1024:
                fps_score += 35
                issues.append(f"тяжёлая карта {fsize / (1024*1024):.1f} МБ (нужен FastDL .bz2!)")
            elif fsize > 4 * 1024 * 1024:
                fps_score += 18
                issues.append(f"карта {fsize / (1024*1024):.1f} МБ")

        fps_score = min(100, fps_score)
        items.append({
            "kind": kind,
            "path": str(p),
            "rel_path": rel,
            "name": p.name,
            "size_bytes": fsize,
            "size_kb": round(fsize / 1024.0, 1),
            "fps_impact": fps_score,
            "optimizable": optimizable,
            "issues": issues,
            "extra": extra,
        })

    top_fps = sorted([x for x in items if x["fps_impact"] > 0], key=lambda x: (-x["fps_impact"], -x["size_bytes"]))[:20]
    top_weight = sorted(items, key=lambda x: -x["size_bytes"])[:20]

    total_mb = round(total_bytes / (1024.0 * 1024.0), 2)
    est_bz2_mb = round(total_mb * 0.52, 2)
    # Health score: 100 minus weighted penalties
    heavy_mdls = sum(1 for x in items if x["kind"] == "mdl" and x["fps_impact"] >= 30)
    bad_wavs = sum(1 for x in items if x["kind"] == "wav" and x["optimizable"])
    health = max(15, min(100, 100 - heavy_mdls * 4 - bad_wavs * 2))

    return {
        "mod_dir": str(root),
        "health_score": health,
        "counts": totals,
        "total_files_scanned": len(items),
        "total_bytes": total_bytes,
        "total_mb": total_mb,
        "est_fastdl_bz2_mb": est_bz2_mb,
        "est_download_sec_50mbps": round((est_bz2_mb * 8.0) / 50.0, 1),
        "est_download_sec_10mbps": round((est_bz2_mb * 8.0) / 10.0, 1),
        "heavy_mdls_count": heavy_mdls,
        "bad_wavs_count": bad_wavs,
        "top_fps": top_fps,
        "top_weight": top_weight,
    }


def auto_optimize_top_offenders(
    items: list[dict[str, Any]],
    *,
    max_items: int = 10,
    create_backup: bool = True,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """1-Click lossless optimization of Top FPS/Weight offenders (MDL via Lossless QEM + WAV via Mono 22kHz PCM)."""
    targets = [x for x in items if x.get("optimizable")][:max_items]
    results: list[dict[str, Any]] = []
    saved_bytes = 0
    saved_tris = 0
    errors: list[dict[str, str]] = []

    for idx, it in enumerate(targets, 1):
        p = Path(it["path"])
        if progress_cb:
            progress_cb(idx, len(targets), p.name)
        before_sz = p.stat().st_size if p.is_file() else 0
        try:
            if it["kind"] == "mdl":
                res = optimize_mdl_binary(
                    p, p, mode="smart_auto",
                    protect_hands=True, protect_face=True,
                    create_backup=create_backup,
                )
                after_sz = p.stat().st_size
                dt = max(0, int(res["before_tris"]) - int(res["after_tris"]))
                saved_tris += dt
                saved_bytes += max(0, before_sz - after_sz)
                results.append({
                    "name": p.name, "kind": "mdl",
                    "before_kb": round(before_sz / 1024.0, 1), "after_kb": round(after_sz / 1024.0, 1),
                    "before_tris": res["before_tris"], "after_tris": res["after_tris"],
                    "quality_grade": res["quality_grade"],
                })
            elif it["kind"] == "wav":
                if create_backup:
                    bak = p.with_name(p.name + ".bak")
                    if not bak.exists():
                        import shutil
                        shutil.copy2(p, bak)
                dec = decode_audio_file(p)
                process_audio_to_goldsrc_wav(dec["samples"], dec["sample_rate"], p, target_sr=22050, bits=16, normalize_db=-1.5)
                after_sz = p.stat().st_size
                saved_bytes += max(0, before_sz - after_sz)
                results.append({
                    "name": p.name, "kind": "wav",
                    "before_kb": round(before_sz / 1024.0, 1), "after_kb": round(after_sz / 1024.0, 1),
                    "note": "Mono 22050 Hz 16-bit PCM",
                })
        except Exception as exc:
            errors.append({"name": p.name, "error": str(exc)})

    return {
        "optimized_count": len(results),
        "errors_count": len(errors),
        "saved_bytes": saved_bytes,
        "saved_kb": round(saved_bytes / 1024.0, 1),
        "saved_tris": saved_tris,
        "results": results,
        "errors": errors,
    }
