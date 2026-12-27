"""CS 1.6 Server Collection Optimizer, Multi-Threaded Batch Queue Processor, and AMXX/FastDL Packager (Sections 19, 20, 22)."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

from sparta_studio.app_info import backups_dir
from sparta_studio.core.cs16_wizards import replace_weapon_hands
from sparta_studio.core.formats import detect_file_format
from sparta_studio.core.mdl_v10 import parse_mdl, patch_mdl_binary
from sparta_studio.core.merger import export_amxx_package
from sparta_studio.core.model_io import export_mdl_to_format
from sparta_studio.core.paint_decal import TexturePaintCanvas, render_text_stamp_rgba
from sparta_studio.core.poly_optimizer import optimize_mdl_file
from sparta_studio.core.smd_qc import compile_qc, decompile_mdl
from sparta_studio.core.team_recolor import (
    TEAM_PRESETS,
    auto_select_recolor_indices,
    export_team_dual,
    export_team_single_skinfamilies,
    recolor_texture,
)
from sparta_studio.core.texture_uv import cleanup_and_dedup_mdl_textures
from sparta_studio.core.validator import validate_mdl


def _inspect_single_server_mdl(path: Path, profile_key: str) -> dict[str, Any]:
    det = detect_file_format(path)
    sz = path.stat().st_size if path.is_file() else 0
    if det.kind == "goldsrc_seqgroup":
        return {"path": str(path), "name": path.name, "kind": "seqgroup", "size": sz, "valid": True, "errors": 0, "warnings": 0}
    if det.kind != "goldsrc_mdl":
        return {"path": str(path), "name": path.name, "kind": det.kind, "size": sz, "valid": False, "errors": 1, "warnings": 0, "error_msg": det.warning or det.description}
    try:
        mdl = parse_mdl(path, decode_animations=False)
        rep = validate_mdl(mdl, profile_key)
        fhash = hashlib.sha256(mdl.raw_bytes).hexdigest()
        tex_hashes = [hashlib.sha256(t.indices + t.palette).hexdigest() for t in mdl.textures]
        max_v, _ = mdl.max_submodel_vertices()
        return {
            "path": str(path),
            "name": path.name,
            "kind": "goldsrc_mdl",
            "role": mdl.model_role(),
            "size": sz,
            "file_hash": fhash,
            "triangles": mdl.total_triangles(),
            "vertices": mdl.total_vertices(),
            "max_sub_verts": max_v,
            "textures": len(mdl.textures),
            "tex_mem_bytes": mdl.texture_memory_bytes(),
            "tex_hashes": tex_hashes,
            "bones": len(mdl.bones),
            "sequences": len(mdl.sequences),
            "bodyparts": len(mdl.bodyparts),
            "skinfamilies": mdl.numskinfamilies,
            "valid": rep.passed,
            "errors": len(rep.errors),
            "warnings": len(rep.warnings),
            "error_msg": "; ".join(f.message for f in rep.errors[:2]),
        }
    except Exception as exc:
        return {"path": str(path), "name": path.name, "kind": "corrupt", "size": sz, "valid": False, "errors": 1, "warnings": 0, "error_msg": str(exc)}


def analyze_server_models_folder(
    folder: str | Path,
    profile_key: str = "steam_cs16",
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """
    CS 1.6 Server Collection Analyzer (Section 19):
    Scans a models/ directory recursively using thread pool and builds a complete optimization report.
    """
    root = Path(folder).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Папка не найдена: {root}")

    mdl_files = sorted(p for p in root.rglob("*.mdl") if p.is_file())
    total = len(mdl_files)
    items: list[dict[str, Any]] = []

    workers = min(8, max(2, os.cpu_count() or 4))
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_inspect_single_server_mdl, p, profile_key): p for p in mdl_files}
        for fut in as_completed(futs):
            if cancel_event and cancel_event.is_set():
                break
            p = futs[fut]
            items.append(fut.result())
            done += 1
            if progress_cb:
                progress_cb(done, total, p.name)

    items.sort(key=lambda x: x.get("size", 0), reverse=True)

    # Duplicate models & duplicate textures across collection
    by_fhash: dict[str, list[str]] = defaultdict(list)
    by_thash: dict[str, list[str]] = defaultdict(list)
    merge_groups: dict[str, list[str]] = defaultdict(list)

    for it in items:
        if it.get("file_hash"):
            by_fhash[it["file_hash"]].append(it["name"])
        for th in it.get("tex_hashes", []):
            by_thash[th].append(it["name"])
        if it.get("kind") == "goldsrc_mdl":
            # Group potential merge candidates by weapon prefix (e.g. v_*knife*, v_*ak47*, v_*m4a1*)
            low = it["name"].lower()
            for kw in ("knife", "ak47", "m4a1", "awp", "deagle", "usp", "glock", "famas", "galil", "hegrenade"):
                if low.startswith("v_") and kw in low:
                    merge_groups[f"v_{kw}"].append(it["path"])
                    break

    dup_models = [names for names in by_fhash.values() if len(names) > 1]
    dup_tex_groups = sum(1 for names in by_thash.values() if len(names) > 1)
    merge_candidates = {k: v for k, v in merge_groups.items() if len(v) >= 2}

    heaviest = items[:15]
    high_poly = sorted([it for it in items if it.get("triangles", 0) >= 2500], key=lambda x: x["triangles"], reverse=True)
    corrupt_or_bad = [it for it in items if not it.get("valid", True)]

    total_bytes = sum(it.get("size", 0) for it in items)
    total_tex_mem = sum(it.get("tex_mem_bytes", 0) for it in items)

    plan = []
    if corrupt_or_bad:
        plan.append(f"Исправить или удалить {len(corrupt_or_bad)} повреждённых/несовместимых моделей.")
    if high_poly:
        plan.append(f"Оптимизировать Poly для {len(high_poly)} высокополигональных моделей (от 2500 полигонов).")
    if dup_models:
        plan.append(f"Устранить {len(dup_models)} групп полных дубликатов .mdl.")
    if merge_candidates:
        plan.append(f"Объединить в Bodygroup-паки ({len(merge_candidates)} категорий: {', '.join(merge_candidates.keys())}) для экономии слотов прекеша CS 1.6 (лимит 512 ресурсов).")
    if dup_tex_groups > 0:
        plan.append(f"Найдено {dup_tex_groups} повторяющихся текстур между моделями.")

    return {
        "folder": str(root),
        "total_files": len(items),
        "total_download_bytes": total_bytes,
        "total_download_mb": round(total_bytes / (1024 * 1024), 2),
        "total_tex_mem_mb": round(total_tex_mem / (1024 * 1024), 2),
        "items": items,
        "heaviest": heaviest,
        "high_poly": high_poly,
        "corrupt": corrupt_or_bad,
        "duplicate_models": dup_models,
        "duplicate_texture_groups": dup_tex_groups,
        "merge_candidates": merge_candidates,
        "plan": plan,
        "honest_note": (
            "Уменьшение веса .mdl и объединение скинов снижает объём скачивания FastDL, число прекеш-слотов (лимит 512) и нагрузку на память/FPS клиента CS 1.6; "
            "оно само по себе не гарантирует снижения CPU сервера или игрового сетевого трафика."
        ),
    }


# ---------------------------------------------------------------------------
# Section 20: Multi-Threaded Batch Queue Processor (100+ models, error-isolated, cancelable)
# ---------------------------------------------------------------------------

def run_batch_queue(
    files: list[str | Path],
    operation: str,
    params: dict[str, Any],
    out_dir: str | Path,
    work_root: str | Path,
    max_workers: int = 4,
    progress_cb: Callable[[int, int, str, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """
    Execute a batch operation over dozens or hundreds of CS 1.6 models safely in parallel.
    Errors on any individual model are isolated and logged without stopping the queue!
    """
    dst = Path(out_dir).resolve()
    dst.mkdir(parents=True, exist_ok=True)
    wroot = Path(work_root).resolve()
    wroot.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    results: list[dict[str, Any]] = []
    total = len(files)
    lock = threading.Lock()
    done_cnt = 0

    def _process_one(idx: int, raw_p: str | Path) -> dict[str, Any]:
        nonlocal done_cnt
        if cancel_event and cancel_event.is_set():
            return {"path": str(raw_p), "ok": False, "status": "cancelled"}
        src = Path(raw_p).resolve()
        item_work = wroot / f"job_{idx:04d}"
        before_sz = src.stat().st_size if src.is_file() else 0
        try:
            out_file = dst / src.name
            if operation == "validate":
                mdl = parse_mdl(src, decode_animations=False)
                rep = validate_mdl(mdl, params.get("profile_key", "steam_cs16"))
                info = f"valid={rep.passed} err={len(rep.errors)} warn={len(rep.warnings)}"
                res = {"path": str(src), "name": src.name, "ok": rep.passed, "before_size": before_sz, "after_size": before_sz, "info": info}
            elif operation == "optimize_poly":
                r = optimize_mdl_file(
                    src, item_work, out_file,
                    mode=params.get("mode", "balanced"),
                    target_reduction=float(params.get("target_reduction", 0.35)),
                    protect_hands=bool(params.get("protect_hands", True)),
                )
                res = {"path": str(src), "name": src.name, "ok": True, "out": r["mdl_path"], "before_size": before_sz, "after_size": r["after_size"], "info": f"{r['before_tris']}->{r['after_tris']} (-{r['reduction_pct']}%)"}
            elif operation == "optimize_textures":
                r = cleanup_and_dedup_mdl_textures(src, item_work, out_file, max_tex_dim=int(params.get("max_tex_dim", 512)))
                res = {"path": str(src), "name": src.name, "ok": True, "out": r["mdl_path"], "before_size": before_sz, "after_size": r["after_size"], "info": f"dedup={r['deduplicated']} resized={r['resized']}"}
            elif operation == "recolor":
                mdl = parse_mdl(src, decode_animations=False)
                preset_k = params.get("preset", "t_red")
                rc_p = {**TEAM_PRESETS.get(preset_k, TEAM_PRESETS["t_red"]), **params.get("override_params", {})}
                sel = auto_select_recolor_indices(mdl, bool(params.get("exclude_skin", True)))
                upd = {i: recolor_texture(mdl.textures[i], rc_p) for i in sel}
                saved = patch_mdl_binary(mdl, out_file, upd, create_backup=False)
                res = {"path": str(src), "name": src.name, "ok": True, "out": str(saved), "before_size": before_sz, "after_size": saved.stat().st_size, "info": f"preset={preset_k} tex={len(sel)}"}
            elif operation == "create_t_ct_dual":
                mdl = parse_mdl(src, decode_animations=False)
                sel = auto_select_recolor_indices(mdl, True)
                d = export_team_dual(mdl, dst, sel, TEAM_PRESETS["t_red"], TEAM_PRESETS["ct_blue"])
                res = {"path": str(src), "name": src.name, "ok": True, "out": d["t_mdl"], "before_size": before_sz, "after_size": Path(d["t_mdl"]).stat().st_size, "info": "T+CT dual OK"}
            elif operation == "create_t_ct_single":
                mdl = parse_mdl(src, decode_animations=False)
                sel = auto_select_recolor_indices(mdl, True)
                r = export_team_single_skinfamilies(mdl, item_work, dst / f"{src.stem}_team.mdl", sel, TEAM_PRESETS["t_red"], TEAM_PRESETS["ct_blue"])
                res = {"path": str(src), "name": src.name, "ok": True, "out": r["mdl_path"], "before_size": before_sz, "after_size": r["mdl_size"], "info": "T+CT SkinFamilies OK"}
            elif operation == "brand_sparta":
                mdl = parse_mdl(src, decode_animations=False)
                sel = auto_select_recolor_indices(mdl, True)
                stamp = render_text_stamp_rgba(params.get("text", "CS-SPARTA.COM"), font_size=int(params.get("font_size", 24)), style="metallic")
                upd = {}
                if sel:
                    t0_tex = mdl.textures[sel[0]]
                    cv = TexturePaintCanvas(t0_tex)
                    cv.stamp_image_at_uv(stamp, 0.5, 0.5, "CS-SPARTA.COM")
                    ib, pb, _ = cv.export_goldsrc_indexed()
                    upd[t0_tex.index] = {"indices": ib, "palette": pb}
                saved = patch_mdl_binary(mdl, out_file, upd, create_backup=False)
                res = {"path": str(src), "name": src.name, "ok": True, "out": str(saved), "before_size": before_sz, "after_size": saved.stat().st_size, "info": "Branded CS-SPARTA.COM"}
            elif operation == "replace_hands":
                donor = params.get("donor_hands_mdl")
                if not donor:
                    raise ValueError("Не указана модель донорских рук/перчаток.")
                r = replace_weapon_hands(src, donor, item_work, out_file)
                res = {"path": str(src), "name": src.name, "ok": True, "out": r["mdl_path"], "before_size": before_sz, "after_size": r["mdl_size"], "info": f"hands={r['align_mode']}"}
            elif operation in ("convert_obj", "convert_glb", "convert_stl"):
                ext = "." + operation.split("_")[1]
                mdl = parse_mdl(src, decode_animations=False)
                saved = export_mdl_to_format(mdl, dst / f"{src.stem}{ext}")
                res = {"path": str(src), "name": src.name, "ok": True, "out": str(saved), "before_size": before_sz, "after_size": saved.stat().st_size, "info": f"Export {ext}"}
            elif operation == "decompile":
                dec = decompile_mdl(src, dst / src.stem)
                res = {"path": str(src), "name": src.name, "ok": True, "out": str(dec["qc_path"]), "before_size": before_sz, "after_size": before_sz, "info": "Decompiled"}
            elif operation == "compile_qc":
                comp = compile_qc(src, cwd=src.parent)
                if not comp["ok"]:
                    raise RuntimeError(comp["hint"])
                shutil.copy2(comp["mdl_path"], dst / Path(comp["mdl_path"]).name)
                res = {"path": str(src), "name": src.name, "ok": True, "out": str(dst / Path(comp["mdl_path"]).name), "before_size": before_sz, "after_size": comp["mdl_size"], "info": "Compiled"}
            elif operation == "rename_prefix":
                pref = params.get("prefix", "sparta_")
                target_f = dst / f"{pref}{src.name}"
                shutil.copy2(src, target_f)
                res = {"path": str(src), "name": src.name, "ok": True, "out": str(target_f), "before_size": before_sz, "after_size": before_sz, "info": f"-> {target_f.name}"}
            else:
                raise ValueError(f"Неизвестная пакетная операция: {operation}")
        except Exception as exc:
            res = {"path": str(src), "name": src.name, "ok": False, "before_size": before_sz, "after_size": before_sz, "error": str(exc), "info": f"ERROR: {exc}"}
        finally:
            shutil.rmtree(item_work, ignore_errors=True)
            with lock:
                done_cnt += 1
                if progress_cb:
                    progress_cb(done_cnt, total, src.name, res.get("info", ""))
        return res

    workers = max(1, min(max_workers, os.cpu_count() or 4))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_process_one, i, f) for i, f in enumerate(files)]
        for fut in as_completed(futs):
            results.append(fut.result())

    elapsed = round(time.perf_counter() - t0, 2)
    ok_cnt = sum(1 for r in results if r.get("ok"))
    err_cnt = sum(1 for r in results if not r.get("ok") and r.get("status") != "cancelled")
    before_tot = sum(r.get("before_size", 0) for r in results)
    after_tot = sum(r.get("after_size", 0) for r in results)
    return {
        "operation": operation,
        "total": total,
        "processed": len(results),
        "succeeded": ok_cnt,
        "failed": err_cnt,
        "cancelled": bool(cancel_event and cancel_event.is_set()),
        "elapsed_sec": elapsed,
        "before_total_bytes": before_tot,
        "after_total_bytes": after_tot,
        "saved_bytes": max(0, before_tot - after_tot),
        "results": results,
    }


def export_server_directory_structure(
    mdl_paths: list[str | Path],
    out_root: str | Path,
    subdir: str = "sparta",
) -> dict[str, Any]:
    """Build ready-to-upload CS 1.6 server + FastDL directory tree and AMXX precache/config files (Section 22)."""
    root = Path(out_root).resolve()
    models_dir = root / "cstrike" / "models" / subdir
    models_dir.mkdir(parents=True, exist_ok=True)
    amxx_dir = root / "cstrike" / "addons" / "amxmodx" / "scripting" / "include"
    amxx_dir.mkdir(parents=True, exist_ok=True)

    fastdl_list: list[str] = []
    precache_lines: list[str] = [
        "// Auto-generated by SPARTA 3D Model Studio PRO (CS-SPARTA.COM)",
        "// Uses standard AMX Mod X native precache_model() -> amxmodx.inc",
        "stock sparta_precache_pack()",
        "{",
    ]
    for p in mdl_paths:
        src = Path(p).resolve()
        if not src.is_file():
            continue
        dst = models_dir / src.name
        shutil.copy2(src, dst)
        rel = f"models/{subdir}/{src.name}"
        fastdl_list.append(rel)
        precache_lines.append(f'    precache_model("{rel}");')
        # Also copy sibling T.mdl if present
        t_cand = src.with_name(src.stem + "T.mdl")
        if t_cand.is_file():
            shutil.copy2(t_cand, models_dir / t_cand.name)
            fastdl_list.append(f"models/{subdir}/{t_cand.name}")
        mdl = parse_mdl(src, decode_animations=False)
        export_amxx_package(mdl, amxx_dir)

    precache_lines.append("}")
    (root / "fastdl_files.txt").write_text("\n".join(fastdl_list) + "\n", encoding="utf-8")
    (amxx_dir / "sparta_pack_precache.inc").write_text("\n".join(precache_lines) + "\n", encoding="utf-8")
    return {"out_root": str(root), "files_count": len(fastdl_list), "fastdl_list": str(root / "fastdl_files.txt")}


def analyze_server_precache_512(folder: str | Path, baseline_engine_models: int = 160) -> dict[str, Any]:
    """
    CS 1.6 / GoldSrc 512 Precache Limit Analyzer:
    Counts precache slots across cstrike/models (.mdl, separating external *T.mdl / *01.mdl),
    cstrike/sprites (.spr), and cstrike/sound (.wav), estimates risk of
    'Host_Error: PF_precache_model_I > 512', and finds concrete merge groups (via Merger)
    that save precache slots & FastDL megabytes!
    """
    p = Path(folder).resolve()
    if p.name.lower() == "models" and (p.parent / "sprites").is_dir() or p.name.lower() == "models":
        cstrike_root = p.parent
        models_dir = p
    elif (p / "models").is_dir():
        cstrike_root = p
        models_dir = p / "models"
    else:
        cstrike_root = p
        models_dir = p

    sprites_dir = cstrike_root / "sprites"
    sound_dir = cstrike_root / "sound"

    main_mdls: list[Path] = []
    aux_t_mdls: list[Path] = []
    aux_seq_mdls: list[Path] = []
    mdl_bytes = 0

    for root_d, _dirs, files in os.walk(str(models_dir), onerror=lambda _e: None):
        for fn in files:
            if not fn.lower().endswith(".mdl"):
                continue
            fp = Path(root_d) / fn
            try:
                sz = fp.stat().st_size
            except OSError:
                continue
            mdl_bytes += sz
            stem_low = fp.stem.lower()
            # Check IDSQ or *T.mdl quickly via header / suffix
            try:
                with fp.open("rb") as f:
                    head = f.read(8)
                if head[:4] == b"IDSQ":
                    aux_seq_mdls.append(fp)
                    continue
            except OSError:
                continue
            if stem_low.endswith("t") and fp.with_name(fp.stem[:-1] + fp.suffix).is_file():
                aux_t_mdls.append(fp)
                continue
            main_mdls.append(fp)

    spr_files: list[Path] = []
    spr_bytes = 0
    if sprites_dir.is_dir():
        for root_d, _dirs, files in os.walk(str(sprites_dir), onerror=lambda _e: None):
            for fn in files:
                if fn.lower().endswith(".spr"):
                    fp = Path(root_d) / fn
                    spr_files.append(fp)
                    try:
                        spr_bytes += fp.stat().st_size
                    except OSError:
                        pass

    wav_files: list[Path] = []
    wav_bytes = 0
    if sound_dir.is_dir():
        for root_d, _dirs, files in os.walk(str(sound_dir), onerror=lambda _e: None):
            for fn in files:
                if fn.lower().endswith(".wav"):
                    fp = Path(root_d) / fn
                    wav_files.append(fp)
                    try:
                        wav_bytes += fp.stat().st_size
                    except OSError:
                        pass

    # Group mergeable custom models (e.g. multiple v_ak47*, v_m4a1*, v_knife*, v_awp*, v_deagle*, player skins)
    weapon_tokens = (
        "ak47", "m4a1", "awp", "deagle", "knife", "usp", "glock", "famas", "galil",
        "mp5", "p90", "scout", "m3", "xm1014", "aug", "sg552", "m249", "hegrenade",
    )
    groups: dict[str, list[Path]] = {}
    for mp in main_mdls:
        low = mp.name.lower()
        rel_low = mp.relative_to(models_dir).as_posix().lower() if models_dir in mp.parents else low
        if low.startswith(("v_", "p_", "w_")):
            pref = low[:2]
            matched = next((wk for wk in weapon_tokens if wk in low), None)
            if matched:
                groups.setdefault(f"{pref}{matched}*", []).append(mp)
        elif "/player/" in ("/" + rel_low):
            groups.setdefault("player/* (модели игроков)", []).append(mp)

    merge_recs: list[dict[str, Any]] = []
    total_savable_slots = 0
    for gname, plist in sorted(groups.items(), key=lambda kv: len(kv[1]), reverse=True):
        if len(plist) < 2:
            continue
        # GoldSrc allows up to ~15-20 submodels per merged MDL safely
        target_packs = max(1, int(math.ceil(len(plist) / 15.0)))
        saved_slots = max(0, len(plist) - target_packs)
        tot_mb = round(sum(p.stat().st_size for p in plist) / (1024.0 * 1024.0), 2)
        total_savable_slots += saved_slots
        merge_recs.append({
            "group": gname,
            "count": len(plist),
            "target_packs": target_packs,
            "saved_slots": saved_slots,
            "total_mb": tot_mb,
            "sample_paths": [str(x) for x in plist[:5]],
        })

    # Note: GoldSrc shares one 512 table (MAX_MODELS=512) for BOTH .mdl AND .spr precache!
    model_spr_on_disk = len(main_mdls) + len(spr_files)
    # Only custom/non-default assets add on top of CS 1.6 baseline, or if scanning full cstrike/, cap estimate realistically
    is_full_cstrike = any(m.name.lower() == "v_ak47.mdl" and m.parent == models_dir for m in main_mdls)
    estimated_map_slots = model_spr_on_disk if is_full_cstrike else (baseline_engine_models + model_spr_on_disk)

    if estimated_map_slots >= 512:
        risk = "CRITICAL"
        risk_ru = "КРИТИЧЕСКИЙ РИСК КРАША (PF_precache_model_I > 512)!"
    elif estimated_map_slots >= 430:
        risk = "WARNING"
        risk_ru = "ВЫСОКИЙ РИСК (>430 / 512 слотов) — рекомендуется слияние скинов!"
    else:
        risk = "OK"
        risk_ru = "В ПРЕДЕЛАХ НОРМЫ (<430 / 512 слотов)"

    return {
        "cstrike_root": str(cstrike_root),
        "models_dir": str(models_dir),
        "main_mdl_count": len(main_mdls),
        "aux_t_mdl_count": len(aux_t_mdls),
        "aux_seq_mdl_count": len(aux_seq_mdls),
        "spr_count": len(spr_files),
        "wav_count": len(wav_files),
        "models_mb": round(mdl_bytes / (1024.0 * 1024.0), 2),
        "sprites_mb": round(spr_bytes / (1024.0 * 1024.0), 2),
        "sounds_mb": round(wav_bytes / (1024.0 * 1024.0), 2),
        "model_spr_total": model_spr_on_disk,
        "estimated_model_slots": estimated_map_slots,
        "max_model_slots": 512,
        "max_sound_slots": 512,
        "risk": risk,
        "risk_ru": risk_ru,
        "total_savable_slots": total_savable_slots,
        "merge_recommendations": merge_recs,
    }
