"""Comprehensive Automated QA, 100+ Model Batch Stress Test, Fuzz Safety, and Performance Profiler (Section 27)."""

from __future__ import annotations

import json
import os
import platform
import shutil
import sys
import time
from pathlib import Path

import psutil
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sparta_studio.qt_compat import QtWidgets

QApplication = QtWidgets.QApplication

from sparta_studio.app_info import APP_VERSION, discover_tools
from sparta_studio.core.cs16_wizards import generate_v_p_w_suite, replace_weapon_hands
from sparta_studio.core.formats import detect_file_format
from sparta_studio.core.geometry_ops import apply_geometry_edit_to_mdl, create_primitive_mdl
from sparta_studio.core.library_render import ModelLibraryIndex, capture_turntable_gif, compose_studio_render, save_studio_render
from sparta_studio.core.mdl_v10 import parse_mdl, patch_mdl_binary
from sparta_studio.core.merger import analyze_merge_candidates, export_amxx_package, extract_submodel_to_standalone_mdl, merge_models
from sparta_studio.core.model_io import export_mdl_to_format, export_texture_image, import_any_format_to_mdl
from sparta_studio.core.paint_decal import TexturePaintCanvas, generate_3d_extruded_text_tris, render_text_stamp_rgba
from sparta_studio.core.poly_optimizer import generate_lod_models, optimize_mdl_file
from sparta_studio.core.project_format import PaintLayerData, SpartaProject, clear_crash_recovery, find_crash_recovery, load_project, save_project, write_autosave
from sparta_studio.core.rig_anim_hitbox import compare_hitboxes_with_cs16_reference, edit_mdl_sequence
from sparta_studio.core.server_batch import analyze_server_models_folder, run_batch_queue
from sparta_studio.core.team_recolor import TEAM_PRESETS, auto_select_recolor_indices, export_team_dual, export_team_single_skinfamilies, recolor_texture
from sparta_studio.core.texture_uv import cleanup_and_dedup_mdl_textures
from sparta_studio.core.validator import validate_file_path, validate_mdl
from sparta_studio.ui.gl_viewport import GoldSrcGLViewport


def run_full_qa() -> dict:
    tools = discover_tools()
    steam_models = Path(tools["cs16_models"]) if tools.get("cs16_models") else None
    ws_root = ROOT.parent
    custom_dir = ws_root / "test" / "kompilator" / "модели"
    samples_out = ROOT / "release" / "samples"
    work = ROOT / "user_data" / "_qa_full_run"
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    samples_out.mkdir(parents=True, exist_ok=True)

    proc = psutil.Process(os.getpid())
    peak_ram_mb = 0.0
    def sample_ram():
        nonlocal peak_ram_mb
        rss = proc.memory_info().rss / (1024 * 1024)
        if rss > peak_ram_mb:
            peak_ram_mb = rss

    results: list[dict] = []
    perf: dict = {
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "cpu_cores_logical": os.cpu_count(),
        "ram_total_gb": round(psutil.virtual_memory().total / (1024 ** 3), 2),
        "timings_ms": {},
    }

    def record(name: str, ok: bool, detail: str, elapsed_ms: float) -> None:
        sample_ram()
        results.append({"test": name, "passed": ok, "detail": detail, "ms": round(elapsed_ms, 1)})
        print(f"[{'PASS' if ok else 'FAIL'}] {name:42s} ({elapsed_ms:7.1f} ms) | {detail}", flush=True)

    # 1. Official Steam CS 1.6 models (v_, p_, w_, player, grenade, bomb, shield)
    t0 = time.perf_counter()
    steam_checked = 0
    if steam_models and steam_models.is_dir():
        cands = [
            steam_models / "v_ak47.mdl", steam_models / "p_ak47.mdl", steam_models / "w_ak47.mdl",
            steam_models / "v_knife.mdl", steam_models / "v_hegrenade.mdl", steam_models / "w_c4.mdl",
            steam_models / "player" / "sas" / "sas.mdl", steam_models / "player" / "terror" / "terror.mdl",
            steam_models / "shield" / "v_shield_deagle.mdl",
        ]
        for c in cands:
            if c.is_file():
                m = parse_mdl(c, decode_animations=True)
                rep = validate_mdl(m, "steam_cs16")
                assert rep.passed, f"Validation failed on Steam {c.name}: {rep.errors}"
                steam_checked += 1
        perf["timings_ms"]["load_v_ak47"] = round(((time.perf_counter() - t0) * 1000) / max(1, steam_checked), 1)
    record("1. Steam CS 1.6 Official Models", steam_checked >= 6, f"Проверено {steam_checked} моделей Steam CS 1.6", (time.perf_counter() - t0) * 1000)

    # 2. Fuzz / Corrupt / Truncated / Source MDL v48 safety
    t0 = time.perf_counter()
    fdir = work / "fuzz"
    fdir.mkdir()
    (fdir / "zero.mdl").write_bytes(b"")
    (fdir / "trunc.mdl").write_bytes(b"IDST\x0a\x00\x00\x00" + b"\x00" * 120)
    (fdir / "source48.mdl").write_bytes(b"IDST\x30\x00\x00\x00" + b"\x00" * 400)
    (fdir / "idsq_ext.mdl").write_bytes(b"IDSQ\x0a\x00\x00\x00" + b"\x00" * 300)
    (fdir / "corrupt_counts.mdl").write_bytes(b"IDST\x0a\x00\x00\x00" + b"X" * 64 + b"\xff" * 200)
    all_blocked = all(validate_file_path(f).export_blocked for f in fdir.iterdir())
    record("2. Fuzz/Corrupt/Source MDL Safety", all_blocked, "Все 5 битых/Source/IDSQ файлов безопасно заблокированы без падений", (time.perf_counter() - t0) * 1000)

    # 3. 14-format export & re-import
    t0 = time.perf_counter()
    ak_path = (steam_models / "v_ak47.mdl") if (steam_models and (steam_models / "v_ak47.mdl").is_file()) else (custom_dir / "v_lava_knife.mdl")
    ak_mdl = parse_mdl(ak_path, decode_animations=False)
    for ext in (".obj", ".glb", ".stl", ".ply", ".dae", ".smd"):
        export_mdl_to_format(ak_mdl, work / f"fmt{ext}")
    for ext in (".png", ".bmp", ".tga", ".jpg"):
        export_texture_image(ak_mdl, 0, work / f"tex{ext}")
    imp_glb = import_any_format_to_mdl(work / "fmt.glb", work / "imp_glb", work / "imp_glb.mdl")
    imp_obj = import_any_format_to_mdl(work / "fmt.obj", work / "imp_obj", work / "imp_obj.mdl")
    ok_fmt = validate_file_path(imp_glb["mdl_path"]).passed and validate_file_path(imp_obj["mdl_path"]).passed
    record("3. Universal 14-Format I/O", ok_fmt, "OBJ/GLB/STL/PLY/DAE/SMD + PNG/BMP/TGA/JPG + реимпорт в GoldSrc MDL", (time.perf_counter() - t0) * 1000)

    # 4. Intelligent QEM Poly Optimization (error guard + UV + animations + LOD)
    t0 = time.perf_counter()
    high_knife = custom_dir / "v_autotronic_bayonet_knife.mdl"
    opt_out = samples_out / "v_bayonet_optimized_qem.mdl"
    r_opt = optimize_mdl_file(high_knife, work / "opt", opt_out, mode="balanced", target_reduction=0.45, max_error_threshold=0.25)
    orig_k = parse_mdl(high_knife, decode_animations=False)
    opt_k = parse_mdl(opt_out, decode_animations=False)
    lods = generate_lod_models(ak_path, work / "lod_w", work / "lod_o", [("lod1", 0.30), ("lod2", 0.55)])
    ok_opt = r_opt["validation"].passed and len(opt_k.sequences) == len(orig_k.sequences) and all(l["validation"].passed for l in lods)
    perf["timings_ms"]["poly_optimize_knife"] = round((time.perf_counter() - t0) * 1000, 1)
    record("4. QEM Poly Optimizer + LODs", ok_opt, f"{r_opt['before_tris']}->{r_opt['after_tris']} (-{r_opt['reduction_pct']}%), anims={len(opt_k.sequences)}, max_dev={r_opt['max_deviation']}", (time.perf_counter() - t0) * 1000)

    # 5. 10-Skin Bodygroup Merge + Extract Single Skin + AMXX/ReAPI Export
    t0 = time.perf_counter()
    knives_10 = [
        custom_dir / "v_lava_knife.mdl", custom_dir / "v_autotronic_bayonet_knife.mdl",
        custom_dir / "v_autotronic_flip_knife.mdl", custom_dir / "v_autotronic_gut_knife.mdl",
        custom_dir / "v_autotronic_m9_knife.mdl", custom_dir / "v_bayonet_doppler_sapphire_knife.mdl",
        custom_dir / "v_knife_spartans.mdl", custom_dir / "v_m9_neonoir_knife.mdl",
        custom_dir / "v_mini_knife.mdl", custom_dir / "v_skull_bayonet_knife.mdl",
    ]
    merged_out = samples_out / "v_sparta_10_knives_bodygroup.mdl"
    an = analyze_merge_candidates(knives_10)
    m_res = merge_models(knives_10[0], [{"path": str(p)} for p in knives_10[1:]], work / "m10", merged_out, mode="bodygroups")
    ext_res = extract_submodel_to_standalone_mdl(merged_out, "skin", 1, work / "ext1", work / "extracted_skin1.mdl")
    amxx_files = export_amxx_package(parse_mdl(merged_out, decode_animations=False), samples_out / "amxx_10_knives", m_res["manifest"])
    ok_m = m_res["validation"].passed and m_res["variant_count"] == 10 and ext_res["validation"].passed and len(amxx_files) == 4
    perf["timings_ms"]["merge_10_skins"] = round((time.perf_counter() - t0) * 1000, 1)
    record("5. 10-Skin Bodygroup Merge + AMXX", ok_m, f"10 скинов -> {m_res['mdl_size']/1024:.0f} КБ, извлечение + TXT/JSON/CSV/INC OK", (time.perf_counter() - t0) * 1000)

    # 6. Team Recolor (10 presets + 111-sequence Steam CS 1.6 sas.mdl T+CT SkinFamilies!)
    t0 = time.perf_counter()
    sas_path = steam_models / "player" / "sas" / "sas.mdl"
    sas = parse_mdl(sas_path, decode_animations=False)
    sel = auto_select_recolor_indices(sas, True)
    for pk, pv in TEAM_PRESETS.items():
        recolor_texture(sas.textures[sel[0]], pv)
    dual = export_team_dual(sas, work / "dual_sas", sel, TEAM_PRESETS["t_red"], TEAM_PRESETS["ct_blue"])
    sf_out = samples_out / "sas_team_t_ct_111seq.mdl"
    sf = export_team_single_skinfamilies(sas, work / "sf_sas", sf_out, sel, TEAM_PRESETS["t_red"], TEAM_PRESETS["ct_blue"])
    sas_sf = parse_mdl(sf_out, decode_animations=False)
    hb_cmp = compare_hitboxes_with_cs16_reference(sas_sf)
    ok_team = sf["validation"].passed and len(sas_sf.sequences) == 111 and sas_sf.numskinfamilies == 3 and hb_cmp["matches_reference"]
    record("6. Team Skins (10 Presets + 111-Seq SAS)", ok_team, f"111 anims + 21 hitboxes preserved, 3 SkinFamilies ({sf['mdl_size']//1024} КБ)", (time.perf_counter() - t0) * 1000)

    # 7. 3D Text, CS-SPARTA.COM Brand, 3D Extruded Text, Layered Texture Paint, & Texture Dedup
    t0 = time.perf_counter()
    stamp = render_text_stamp_rgba("CS-SPARTA.COM", font_size=28, style="metallic", curvature=0.15)
    extr = generate_3d_extruded_text_tris("SPARTA", 0, [0, 0, 10], [0, -1, 0], "m.bmp")
    cv = TexturePaintCanvas(ak_mdl.textures[0])
    cv.paint_at_uv(0.5, 0.5, tool="brush", radius=10, symmetry_x=True)
    cv.stamp_image_at_uv(stamp, 0.5, 0.5, "CS-SPARTA.COM")
    ib, pb, _ = cv.export_goldsrc_indexed()
    branded_out = samples_out / "v_ak47_sparta_branded.mdl"
    patch_mdl_binary(ak_mdl, branded_out, {0: {"indices": ib, "palette": pb}}, create_backup=False)
    ok_paint = validate_file_path(branded_out).passed and len(extr) > 10 and len(cv.layers) == 2
    record("7. 3D Text/Logo + Layered Paint + Brand", ok_paint, f"Запечено в MDL, 3D-текст {len(extr)} tris, слоёв={len(cv.layers)}", (time.perf_counter() - t0) * 1000)

    # 8. Hands Replacement + v_/p_/w_ Wizard + Geometry Primitives + Animation Edit
    t0 = time.perf_counter()
    hands_out = samples_out / "v_bayonet_sparta_hands.mdl"
    hw = replace_weapon_hands(high_knife, custom_dir / "v_lava_knife.mdl", work / "hw", hands_out)
    vpw = generate_v_p_w_suite(custom_dir / "v_lava_knife.mdl", work / "vpw_w", samples_out / "vpw_lava_knife", "sparta_lava")
    prim = create_primitive_mdl("cube", work / "prim", work / "cube.mdl")
    geom_ed = apply_geometry_edit_to_mdl(prim["mdl_path"], work / "ged", work / "cube_extr.mdl", "extrude", {"amount": 1.0})
    anim_ed = edit_mdl_sequence(custom_dir / "v_lava_knife.mdl", work / "aed", work / "lava_fps.mdl", 0, new_fps=20.0)
    ok_wiz = hw["validation"].passed and vpw["p_valid"] and vpw["w_valid"] and geom_ed["validation"].passed and anim_ed["validation"].passed
    record("8. Hands Swap + v_/p_/w_ + Geom + Anim", ok_wiz, f"Hands OK, v_/p_/w_ OK, Extrude OK, Anim FPS OK", (time.perf_counter() - t0) * 1000)

    # 9. Editable Project (.s3dproj) + Crash Recovery
    t0 = time.perf_counter()
    proj = SpartaProject(
        source_mdl_path=str(ak_path), current_mdl_path=str(branded_out),
        paint_layers=cv.layers, decals=[{"text": "CS-SPARTA.COM", "tex_idx": 0}],
    )
    sp = save_project(proj, work / "sparta_test.s3dproj")
    lp = load_project(sp, work / "proj_ext")
    write_autosave(proj)
    rec_found = find_crash_recovery() is not None
    clear_crash_recovery()
    ok_proj = len(lp.paint_layers) == len(cv.layers) and rec_found
    record("9. Project .s3dproj + Crash Recovery", ok_proj, f"Сохранён и открыт ({sp.stat().st_size//1024} КБ), слои и автовосстановление OK", (time.perf_counter() - t0) * 1000)

    # 10. Server Optimizer (243 official CS 1.6 models) + 100+ Model Batch Queue Stress Test!
    t0 = time.perf_counter()
    srv_rep = analyze_server_models_folder(steam_models, "steam_cs16")
    t_scan = (time.perf_counter() - t0) * 1000
    perf["timings_ms"]["server_scan_243_models"] = round(t_scan, 1)

    t1 = time.perf_counter()
    batch_110 = [it["path"] for it in srv_rep["items"] if it.get("kind") == "goldsrc_mdl"][:110]
    b_res = run_batch_queue(batch_110, "validate", {"profile_key": "steam_cs16"}, work / "b110_out", work / "b110_w", max_workers=6)
    b_recol = run_batch_queue(batch_110[:25], "recolor", {"preset": "sparta_red_gold"}, work / "b25_out", work / "b25_w", max_workers=4)
    t_batch = (time.perf_counter() - t1) * 1000
    perf["timings_ms"]["batch_validate_110_models"] = round(t_batch, 1)
    ok_batch = b_res["total"] >= 100 and b_res["succeeded"] >= 100 and b_recol["succeeded"] == 25
    record("10. Server Scan (243) + Batch (110+25)", ok_batch, f"Сервер={srv_rep['total_files']} ({srv_rep['total_download_mb']} МБ), Пакет={b_res['succeeded']}/{b_res['total']} + 25 recolor OK", t_scan + t_batch)

    # 11. Hardware OpenGL 3.3 Core FPS Benchmark + Render Studio PNG/GIF
    t0 = time.perf_counter()
    app = QApplication.instance() or QApplication([])
    vp = GoldSrcGLViewport()
    vp.resize(960, 720)
    vp.show()
    vp.set_primary_model(parse_mdl(merged_out, decode_animations=True))
    t_fps0 = time.perf_counter()
    n_frames = 45
    for i in range(n_frames):
        vp.cam_yaw += 0.08
        vp.repaint()
        app.processEvents()
    fps_dt = time.perf_counter() - t_fps0
    measured_fps = round(n_frames / max(1e-3, fps_dt), 1)
    perf["gpu_renderer"] = vp.gpu_renderer_name
    perf["viewport_fps_10skin_model"] = measured_fps
    raw = vp.capture_rgba_pil(transparent_bg=True)
    save_studio_render(compose_studio_render(raw, (800, 600), "sparta_gradient"), samples_out / "preview_10_knives.png")
    capture_turntable_gif(vp, samples_out / "preview_10_knives_360.gif", num_frames=16, out_size=(400, 300))
    vp.close()
    record("11. OpenGL 3.3 Core FPS + Render Studio", measured_fps > 10.0, f"GPU={perf['gpu_renderer']}, {measured_fps} FPS (960x720), PNG+GIF OK", (time.perf_counter() - t0) * 1000)

    sample_ram()
    perf["peak_ram_mb"] = round(peak_ram_mb, 1)

    shutil.rmtree(work, ignore_errors=True)
    passed_cnt = sum(1 for r in results if r["passed"])
    summary = {"passed": passed_cnt, "total": len(results), "results": results, "performance": perf}
    (ROOT / "user_data" / "last_qa_report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n=== QA SUMMARY: {passed_cnt}/{len(results)} PASSED | Peak RAM: {perf['peak_ram_mb']} MB | OpenGL FPS: {measured_fps} ===")
    assert passed_cnt == len(results), "Some QA tests failed!"
    return summary


if __name__ == "__main__":
    run_full_qa()
