"""End-to-End Verification & Live Qt GUI Screenshot Suite for SPARTA 3D Model Studio PRO v3.7.0:
  #1 Batch Map Ad Cleaner & Rebrander (maps/*.bsp + FastDL .bz2) + MCP bsp_batch_clean_ads
  #2 Visual BSP Entity X-Ray Editor (LUMP_ENTITIES structured edit & binary rewrite) + MCP bsp_entities_and_spawns
  #3 2D Radar Overview Auto-Generator (overviews/<map>.bmp 8-bit #00FF00 + calibrated .txt) + MCP bsp_overview_radar
  #4 Interactive Spawn Collision Checker (32x32x72 BSP hull) & CSDM (*.spawns.cfg) Export/Import
  #5 Server FPS & Weight Top-20 Profiler + 1-Click Lossless Auto-Optimizer (QEM + WAV 22kHz Mono) + MCP server_fps_profiler
  #6 Team Skin Readability Master (ESL / Neon Rim / Anti-Invisible) + Dark Tunnel Visibility Gain
  #7 Visual HUD Icons & Killfeed Editor (640hud*.spr + weapon_*.txt + 3D .mdl silhouette with auto-hand strip)
  #8 CS 1.6 MOTD Builder & 1536-byte SVC_MOTD Limit Emulator + HTML Minifier & Web Redirect
  #9 Live Qt GUI Instantiation & Visual Showcase Screenshots (docs/screenshots_v370/, 8 screenshots)
"""

from __future__ import annotations

import os
import base64
import math
import shutil
import struct
import sys
import tempfile
import time
import wave
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sparta_studio.app_info import APP_VERSION
from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.spr_v2 import parse_spr
from sparta_studio.core.v30_bsp_studio import parse_bsp_v30
from sparta_studio.core.v37_bsp_suite import (
    batch_clean_and_rebrand_maps,
    check_bsp_spawn_clearance,
    export_csdm_spawns_cfg,
    generate_bsp_overview_pack,
    import_csdm_spawns_cfg,
    list_bsp_entities_structured,
    list_bsp_spawns_detailed,
    patch_bsp_entities_binary,
    save_spawns_to_bsp_binary,
    scan_maps_folder_for_ads,
)
from sparta_studio.core.v37_hud_motd_studio import (
    CS16_MOTD_HARD_BYTE_LIMIT,
    MOTD_TEMPLATES,
    build_custom_hud_pack,
    build_motd_redirect_html,
    draw_hud_grid_overlay,
    measure_motd_bytes,
    optimize_motd_html,
    parse_weapon_hud_txt,
    patch_hud_sprite_slot,
    render_mdl_silhouette_for_hud,
    render_motd_template,
    serialize_weapon_hud_txt,
)
from sparta_studio.core.v37_server_profiler import (
    auto_optimize_top_offenders,
    profile_cstrike_fps_and_weight,
)
from sparta_studio.core.v37_skin_readability import (
    analyze_skin_dark_visibility,
    apply_team_readability_accents_mdl,
)
from sparta_studio.core.v37_bsp_wad_sky_preflight import (
    apply_skybox_to_bsp_and_fastdl,
    convert_panorama_to_skybox,
    embed_external_wads_into_bsp,
    export_bsp_textures_to_wad,
    generate_clean_res_for_maps,
    generate_procedural_skybox,
    inspect_bsp_external_wads,
    inspect_skybox_dir,
    overlay_text_on_spray,
    preflight_audit_maps_folder,
    render_brand_spray_image,
    set_file_readonly,
    write_mapcycle_and_maps_ini,
)
from sparta_studio.core.v37_mdl_geometry_doctor import (
    diagnose_mdl_geometry_and_hitboxes,
    fix_mdl_floor_and_bounds_binary,
    refit_mdl_hitboxes_to_mesh_binary,
)
from sparta_studio.core.v30_bsp_studio import build_tempdecal_wad
from sparta_studio.core.v37_weaponlist_hud_designer import (
    CS16_WEAPONLIST_DB,
    HUD_LAYOUT_PRESETS,
    HudMessageLayer,
    build_default_weaponlist_slots,
    detect_hud_issues,
    generate_hud_amxx_code,
    generate_hud_cfg_lines,
    generate_weaponlist_amxx_code,
)

AMXXPC_EXE = ROOT.parent / "test" / "kompilator" / "amxxpc.exe"
AMXX_INC = ROOT.parent / "test" / "kompilator" / "include"
from sparta_studio.core.validator import validate_file_path
from tests.test_v360_mcp_hl1 import McpStdioClient

STEAM_HL = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Half-Life")
CS16_ROOT = STEAM_HL / "cstrike"

DUST2_BSP = CS16_ROOT / "maps" / "de_dust2.bsp"
SAS_MDL = CS16_ROOT / "models" / "player" / "sas" / "sas.mdl"
AK47_MDL = CS16_ROOT / "models" / "v_ak47.mdl"
DAENERYS_MDL = CS16_ROOT / "models" / "player" / "sparta_daenerys_3" / "sparta_daenerys_3.mdl"
STOCK_HUD_SPR = CS16_ROOT / "sprites" / "640hud1.spr"
STOCK_WEAPON_TXT = CS16_ROOT / "sprites" / "weapon_ak47.txt"

# A map with foreign ads; without it the tests use de_dust2
XMAS_AD_MAP_DIR = Path(os.environ.get("SPARTA_TEST_AD_MAPS", ROOT / "tests" / "maps"))
XMAS_AD_BSP = XMAS_AD_MAP_DIR / "de_dust2_2k26_xmas.bsp"

SHOTS_DIR = ROOT / "docs" / "screenshots_v370"


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _write_heavy_stereo_wav(path: Path, seconds: float = 2.0, rate: int = 44100) -> None:
    """Create a 44.1kHz 16-bit Stereo WAV (GoldSrc incompatible / heavy) to test auto-optimizer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(rate * seconds)
    frames = bytearray()
    for i in range(n):
        v = int(18000 * math.sin(2.0 * math.pi * 440.0 * i / rate))
        frames.extend(struct.pack("<hh", v, -v))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(bytes(frames))


def _prepare_batch_maps_dir(tmp: Path) -> Path:
    batch_dir = tmp / "batch_maps"
    batch_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(DUST2_BSP, batch_dir / "de_dust2.bsp")
    if XMAS_AD_BSP.is_file():
        for ext in (".bsp", ".txt", ".res"):
            src = XMAS_AD_BSP.with_suffix(ext)
            if src.is_file():
                shutil.copy2(src, batch_dir / src.name)
    return batch_dir


def test_01_batch_map_ad_cleaner(cli: McpStdioClient, tmp: Path) -> Path:
    print("[1/9] #1 Batch Map Ad Cleaner & Rebrander (maps/*.bsp + FastDL .bz2 + MCP)...")
    batch_dir = _prepare_batch_maps_dir(tmp)
    rows = scan_maps_folder_for_ads(batch_dir)
    _assert(len(rows) >= 1, "No maps found in batch_dir")
    by_name = {r["map_name"]: r for r in rows}
    _assert("de_dust2" in by_name and not by_name["de_dust2"]["has_ads"], f"Stock de_dust2 false positive: {by_name.get('de_dust2')}")

    if XMAS_AD_BSP.is_file():
        _assert("de_dust2_2k26_xmas" in by_name and by_name["de_dust2_2k26_xmas"]["has_ads"], "Xmas ad map not flagged")
        _assert(by_name["de_dust2_2k26_xmas"]["ad_textures_count"] >= 3, f"Expected >=3 ads: {by_name['de_dust2_2k26_xmas']}")
        out_dir = tmp / "batch_rebranded"
        res = batch_clean_and_rebrand_maps(
            [str(batch_dir / "de_dust2_2k26_xmas.bsp")],
            out_dir,
            mode="replace_own",
            name_suffix="_sparta",
            banner_title="SPARTA PUBLIC 18+",
            banner_subtitle="79.175.93.155:27015",
            banner_style="sparta_gold",
            also_build_bz2_fastdl=True,
        )
        _assert(res["processed_count"] == 1 and res["errors_count"] == 0, f"Batch error: {res}")
        _assert(res["total_textures_replaced"] >= 3, f"Expected >=3 replaced textures: {res}")
        _assert(res["bz2_files_created"] >= 2, f"Expected FastDL .bz2 files: {res}")
        out_bsp = Path(res["maps_dir"]) / "de_dust2_2k26_xmas_sparta.bsp"
        _assert(out_bsp.is_file() and len(parse_bsp_v30(out_bsp, load_textures=False).textures) > 0, "Rebranded BSP invalid")

    # MCP tool #17: bsp_batch_clean_ads (scan)
    mcp_scan, _ = cli.call_tool("bsp_batch_clean_ads", {"maps_dir": str(batch_dir), "action": "scan"})
    _assert(mcp_scan["maps_count"] == len(rows), f"MCP scan mismatch: {mcp_scan}")
    print(f"      PASS: {len(rows)} maps scanned, rebranded + FastDL .bz2 mirror + MCP bsp_batch_clean_ads OK.")
    return batch_dir


def test_02_entity_xray_editor(cli: McpStdioClient, tmp: Path) -> None:
    print("[2/9] #2 Visual BSP Entity X-Ray Editor (parse, edit, binary rewrite + MCP)...")
    src_bsp = XMAS_AD_BSP if XMAS_AD_BSP.is_file() else DUST2_BSP
    ents = list_bsp_entities_structured(src_bsp)
    _assert(len(ents) >= 50, f"Too few entities: {len(ents)}")
    _assert(ents[0]["classname"] == "worldspawn", "Entity #0 must be worldspawn")

    # Modify worldspawn message & remove all ambient_generic (if any) or add a clean game_text
    edited_pairs = [list(e["pairs"]) for e in ents]
    edited_pairs[0].append(["_sparta_v37_test", "ok"])
    before_amb = sum(1 for e in ents if e["classname"] == "ambient_generic")
    if before_amb > 0:
        edited_pairs = [p for i, p in enumerate(edited_pairs) if i == 0 or dict(p).get("classname") != "ambient_generic"]

    out_bsp = tmp / f"{src_bsp.stem}_ent_edit.bsp"
    res = patch_bsp_entities_binary(src_bsp, out_bsp, edited_pairs)
    _assert(out_bsp.is_file(), "Patched entity BSP missing")
    ents_after = list_bsp_entities_structured(out_bsp)
    _assert(len(ents_after) == len(edited_pairs), f"Entity count mismatch: {len(ents_after)} vs {len(edited_pairs)}")
    _assert(dict(ents_after[0]["pairs"]).get("_sparta_v37_test") == "ok", "Edited KV missing in saved BSP")

    # MCP tool #19: bsp_entities_and_spawns (list_entities)
    mcp_e, _ = cli.call_tool("bsp_entities_and_spawns", {"bsp_path": str(DUST2_BSP), "action": "list_entities", "classname_filter": "info_player"})
    _assert(mcp_e["entities_count"] >= 32, f"Expected >=32 spawns via MCP: {mcp_e['entities_count']}")
    print(f"      PASS: {len(ents)} -> {len(ents_after)} entities binary rewrite OK + MCP bsp_entities_and_spawns OK.")


def test_03_2d_radar_overview_generator(cli: McpStdioClient, tmp: Path) -> None:
    print("[3/9] #3 2D Radar Overview Auto-Generator (8-bit #00FF00 BMP + .txt + MCP image)...")
    src_bsp = XMAS_AD_BSP if XMAS_AD_BSP.is_file() else DUST2_BSP
    ov_dir = tmp / "overviews"
    res = generate_bsp_overview_pack(src_bsp, ov_dir, ceiling_cut_ratio=0.72, draw_markers=True)
    bmp_p = Path(res["bmp_path"])
    txt_p = Path(res["txt_path"])
    _assert(bmp_p.is_file() and txt_p.is_file(), "Overview BMP or TXT missing")

    im = Image.open(bmp_p)
    _assert(im.mode == "P" and im.size == (1024, 768), f"Expected 1024x768 8-bit 'P' BMP, got {im.mode} {im.size}")
    pal = im.getpalette()
    _assert(pal is not None and pal[255 * 3 : 255 * 3 + 3] == [0, 255, 0], f"Palette index 255 must be #00FF00, got {pal[255*3:255*3+3] if pal else None}")
    txt = txt_p.read_text("ascii")
    _assert("global" in txt and "ZOOM" in txt and "ORIGIN" in txt and "layer" in txt, f"Malformed overview txt:\n{txt}")
    _assert(res["markers_drawn"] >= 2, f"Expected T/CT markers drawn: {res}")

    # MCP tool #18: bsp_overview_radar with base64 PNG preview
    mcp_ov, blocks = cli.call_tool("bsp_overview_radar", {
        "bsp_path": str(DUST2_BSP),
        "out_overviews_dir": str(tmp / "mcp_overviews"),
        "include_image_base64": True,
    })
    _assert(len(blocks) == 2 and blocks[1]["type"] == "image", "MCP bsp_overview_radar missing image block")
    _assert(base64.b64decode(blocks[1]["data"]).startswith(b"\x89PNG"), "Invalid PNG base64 from MCP overview")
    print(f"      PASS: {bmp_p.name} 1024x768 P-mode (#00FF00 idx 255), ZOOM={res['zoom']}, markers={res['markers_drawn']} + MCP image OK.")


def test_04_spawns_collision_and_csdm(cli: McpStdioClient, tmp: Path) -> None:
    print("[4/9] #4 Spawn Collision Checker (32x32x72 BSP hull) & CSDM Export/Import...")
    bsp = parse_bsp_v30(DUST2_BSP, load_textures=False)
    spawns = list_bsp_spawns_detailed(bsp)
    _assert(len(spawns) >= 32, f"Expected >=32 spawns on de_dust2, got {len(spawns)}")
    ok_count = sum(1 for s in spawns if s["clearance"]["ok"])
    _assert(ok_count == len(spawns), f"Stock de_dust2 spawns should all clear collision: {ok_count}/{len(spawns)}")

    # Deliberately test a point deep inside solid void (-4000, -4000, -4000) -> MUST fail clearance!
    bad_cl = check_bsp_spawn_clearance(bsp, (-4000.0, -4000.0, -4000.0))
    _assert(not bad_cl["ok"], f"Point inside solid world must fail collision check: {bad_cl}")

    # CSDM round-trip
    cfg_p = tmp / "de_dust2.spawns.cfg"
    exp = export_csdm_spawns_cfg(spawns, cfg_p)
    _assert(cfg_p.is_file() and exp["spawns_written"] == len(spawns), f"CSDM export mismatch: {exp}")
    reimp = import_csdm_spawns_cfg(cfg_p)
    _assert(len(reimp) == len(spawns), f"CSDM import mismatch: {len(reimp)} vs {len(spawns)}")

    # Save modified spawns into binary BSP
    out_bsp = tmp / "de_dust2_spawns_v37.bsp"
    saved = save_spawns_to_bsp_binary(DUST2_BSP, out_bsp, spawns)
    _assert(out_bsp.is_file() and saved["t_count"] > 0 and saved["ct_count"] > 0, f"BSP spawn save failed: {saved}")
    spawns_after = list_bsp_spawns_detailed(out_bsp)
    _assert(len(spawns_after) == len(spawns), f"Reloaded spawn count mismatch: {len(spawns_after)}")

    # MCP tool #19: bsp_entities_and_spawns (list_spawns + export CSDM)
    mcp_sp, _ = cli.call_tool("bsp_entities_and_spawns", {
        "bsp_path": str(DUST2_BSP),
        "action": "list_spawns",
        "export_csdm_path": str(tmp / "mcp_dust2.spawns.cfg"),
    })
    _assert(mcp_sp["ok_count"] == mcp_sp["spawns_count"] and Path(tmp / "mcp_dust2.spawns.cfg").is_file(), "MCP list_spawns failed")
    print(f"      PASS: {ok_count}/{len(spawns)} spawns clear, solid-wall trap caught, CSDM round-trip + BSP save + MCP OK.")


def test_05_server_fps_profiler_and_optimizer(cli: McpStdioClient, tmp: Path) -> None:
    print("[5/9] #5 Server FPS & Weight Top-20 Profiler + 1-Click Auto-Optimizer + MCP...")
    mini_cs = tmp / "mini_cstrike"
    (mini_cs / "models" / "player" / "heavy").mkdir(parents=True, exist_ok=True)
    (mini_cs / "sound" / "sparta").mkdir(parents=True, exist_ok=True)
    (mini_cs / "maps").mkdir(parents=True, exist_ok=True)

    src_heavy = DAENERYS_MDL if DAENERYS_MDL.is_file() else SAS_MDL
    dst_heavy = mini_cs / "models" / "player" / "heavy" / src_heavy.name
    shutil.copy2(src_heavy, dst_heavy)
    dst_wav = mini_cs / "sound" / "sparta" / "heavy_stereo_44k.wav"
    _write_heavy_stereo_wav(dst_wav, seconds=2.0, rate=44100)
    shutil.copy2(DUST2_BSP, mini_cs / "maps" / "de_dust2.bsp")

    rep = profile_cstrike_fps_and_weight(mini_cs)
    _assert(rep["total_files_scanned"] == 3, f"Expected 3 scanned files: {rep['total_files_scanned']}")
    _assert(rep["bad_wavs_count"] == 1, f"Heavy stereo 44.1kHz WAV not flagged: {rep}")
    wav_size_before = dst_wav.stat().st_size
    tris_before = parse_mdl(dst_heavy, decode_animations=False).total_triangles()

    opt = auto_optimize_top_offenders(rep["top_fps"], max_items=10)
    _assert(opt["optimized_count"] >= 1 and opt["errors_count"] == 0, f"Auto-optimize failed: {opt}")
    wav_size_after = dst_wav.stat().st_size
    _assert(wav_size_after < wav_size_before * 0.5, f"WAV not downsampled/mono: {wav_size_before} -> {wav_size_after}")
    with wave.open(str(dst_wav), "rb") as wf:
        _assert(wf.getnchannels() == 1 and wf.getframerate() == 22050, f"Expected 22050Hz Mono WAV, got {wf.getnchannels()}ch {wf.getframerate()}Hz")
    if DAENERYS_MDL.is_file():
        tris_after = parse_mdl(dst_heavy, decode_animations=False).total_triangles()
        _assert(tris_after < tris_before, f"Heavy MDL not optimized: {tris_before} -> {tris_after}")
        _assert(validate_file_path(dst_heavy, "steam_cs16").passed, "Auto-optimized MDL failed validation")

    # MCP tool #20: server_fps_profiler
    mcp_fp, _ = cli.call_tool("server_fps_profiler", {"mod_dir": str(mini_cs), "auto_optimize_top": False})
    _assert(mcp_fp["bad_wavs_count"] == 0, f"After auto-optimize WAV should be clean: {mcp_fp}")
    print(f"      PASS: WAV {wav_size_before//1024}->{wav_size_after//1024}KB (22050Hz Mono), opt={opt['optimized_count']}, saved_tris={opt['saved_tris']} + MCP OK.")


def test_06_team_skin_readability(tmp: Path) -> dict:
    print("[6/9] #6 Team Skin Readability Master (Dark Tunnel Before -> After Fullbright)...")
    before_rep = analyze_skin_dark_visibility(SAS_MDL)
    out_mdl = tmp / "sas_ct_cyan.mdl"
    res = apply_team_readability_accents_mdl(
        SAS_MDL,
        out_mdl,
        team_preset="ct_cyan",
        pattern_mode="neon_rim_contour",
        coverage=0.22,
        protect_face_and_hands=True,
        create_backup=False,
    )
    _assert(out_mdl.is_file(), "Accented MDL not saved")
    _assert(res["after_visibility"] > res["before_visibility"] + 30.0, f"Insufficient dark visibility boost: {res}")
    _assert(res["accented_textures"] >= 1, f"No textures accented: {res}")
    val = validate_file_path(out_mdl, "steam_cs16")
    _assert(val.passed, f"Accented MDL failed CS 1.6 validation: {[f.message for f in val.errors]}")
    print(f"      PASS: {SAS_MDL.name} dark visibility {before_rep['visibility_score']} -> {res['after_visibility']} (+{res['visibility_gain']}), valid CS 1.6 MDL.")
    return res


def test_07_hud_icons_and_killfeed(tmp: Path) -> None:
    print("[7/9] #7 Visual HUD Icons & Killfeed Editor (3D .mdl silhouette + 640hud*.spr + weapon_*.txt)...")
    icon = render_mdl_silhouette_for_hud(AK47_MDL, 170, 45, tint_rgb=(255, 180, 32), exclude_v_hands=True)
    _assert(icon.size == (170, 45), f"Unexpected icon size: {icon.size}")

    pack_dir = tmp / "hud_pack"
    pack = build_custom_hud_pack(icon, "ak47_sparta", pack_dir)
    spr_p = Path(pack["spr_path"])
    txt_p = Path(pack["txt_path"])
    _assert(spr_p.is_file() and txt_p.is_file(), "HUD pack files missing")

    sp = parse_spr(spr_p)
    _assert(len(sp.frames) == 1 and sp.frames[0].width == 256 and sp.frames[0].height == 128, f"Bad HUD SPR: {sp.frames[0].width}x{sp.frames[0].height}")
    slots = parse_weapon_hud_txt(txt_p)
    _assert(len(slots) >= 5, f"Expected >=5 weapon slots, got {len(slots)}")
    reserialized = serialize_weapon_hud_txt(slots)
    _assert("weapon_s" in reserialized and "640hud_ak47_sparta" in reserialized, "Serialized weapon_*.txt malformed")

    ov = draw_hud_grid_overlay(pack["preview_sheet"], slots, selected_idx=0, filter_sprite_stem=pack["sprite_stem"])
    _assert(ov.size == (256, 128), f"Grid overlay size mismatch: {ov.size}")

    # Patch slot in real stock 640hud1.spr if present
    if STOCK_HUD_SPR.is_file() and STOCK_WEAPON_TXT.is_file():
        stock_slots = parse_weapon_hud_txt(STOCK_WEAPON_TXT)
        _assert(len(stock_slots) >= 3, "Stock weapon_ak47.txt parse failed")
        patched_spr = tmp / "640hud1_patched.spr"
        p_res = patch_hud_sprite_slot(STOCK_HUD_SPR, (0, 0, 170, 45), icon, patched_spr)
        _assert(patched_spr.is_file() and len(parse_spr(patched_spr).frames) >= 1, f"Patched 640hud1.spr invalid: {p_res}")
    print(f"      PASS: 3D v_ak47 silhouette (hands stripped) -> {spr_p.name} ({spr_p.stat().st_size//1024}KB) + {len(slots)} slots + stock SPR slot patch OK.")


def test_08_motd_builder() -> None:
    print("[8/9] #8 CS 1.6 MOTD Builder (4 Templates, 1536-byte SVC_MOTD Meter, Minifier, Redirect)...")
    for key in MOTD_TEMPLATES:
        html = render_motd_template(
            key,
            server_name="SPARTA PUBLIC 18+",
            server_ip="79.175.93.155:27015",
            contacts="t.me/cs_sparta",
            url="https://example.com/motd.html",
        )
        m = measure_motd_bytes(html)
        _assert(m["fits_utf8"] and m["utf8_bytes"] <= CS16_MOTD_HARD_BYTE_LIMIT, f"Template '{key}' exceeds 1536B: {m}")

    sample = render_motd_template("welcome", server_name="SPARTA PUBLIC", server_ip="79.175.93.155:27015", contacts="t.me/cs_sparta")
    padded = "<!-- big comment block for test -->\n   " + sample + "\n   <!-- another comment -->"
    mini = optimize_motd_html(padded)
    _assert(len(mini.encode("utf-8")) < len(padded.encode("utf-8")), "HTML minifier did not shrink padded HTML")

    huge = "<html><body>" + ("A" * 2000) + "</body></html>"
    m_huge = measure_motd_bytes(huge)
    _assert(not m_huge["fits_utf8"] and len(m_huge["warnings"]) >= 1, f"Oversized MOTD not flagged: {m_huge}")

    redir = build_motd_redirect_html("https://example.com/motd.html", "SPARTA")
    m_red = measure_motd_bytes(redir)
    _assert(m_red["fits_utf8"] and m_red["utf8_bytes"] < 400, f"Redirect too large: {m_red}")
    print(f"      PASS: All {len(MOTD_TEMPLATES)} templates fit <1536B, minifier OK, overflow alert OK, redirect={m_red['utf8_bytes']}B.")


def test_09_extra_5_power_tools(cli: McpStdioClient, tmp: Path) -> tuple[dict, Path]:
    print("[9/10] Extra #1..#5: WAD->BSP Embed, Skybox Studio, Brand Spray RO, Pre-Flight Audit & MDL Floor/Hitbox Doctor...")
    # Extra #1: Embed all 29 external WAD textures into stock de_dust2.bsp -> 0 external, worldspawn wad cleared!
    insp = inspect_bsp_external_wads(DUST2_BSP)
    _assert(insp["external_count"] > 0 and insp["resolvable_count"] == insp["external_count"], f"Expected all dust2 WADs resolved: {insp}")
    out_nowad = tmp / "de_dust2_nowad.bsp"
    emb = embed_external_wads_into_bsp(DUST2_BSP, out_nowad, clear_wad_key=True, create_backup=False)
    _assert(emb["final_external_count"] == 0 and emb["wad_key_cleared"], f"WAD embed incomplete: {emb}")
    exp_wad = export_bsp_textures_to_wad(out_nowad, tmp / "de_dust2_dump.wad")
    _assert(exp_wad["textures_exported"] >= 30 and Path(exp_wad["wad_path"]).is_file(), f"WAD export failed: {exp_wad}")
    mcp_wad, _ = cli.call_tool("bsp_embed_wads", {"bsp_path": str(DUST2_BSP), "action": "inspect"})
    _assert(mcp_wad["resolvable_count"] == insp["resolvable_count"], "MCP bsp_embed_wads mismatch")

    # Extra #2: Skybox Studio (procedural + panorama + inspect Valve des*.tga + apply to BSP + .res + .bz2)
    sky_dir = tmp / "sky_env"
    sk = generate_procedural_skybox("sparta_sunset", "sparta_sunset", sky_dir, face_size=256, also_save_bmp=True)
    _assert(len(sk["tga_files"]) == 6 and len(sk["bmp_files"]) == 6, "Skybox 6 faces missing")
    ins_sk = inspect_skybox_dir(sky_dir / "sparta_sunsetft.tga")
    _assert(ins_sk["ok"] and ins_sk["found_count"] == 6, f"Generated skybox failed inspection: {ins_sk}")
    ins_des = inspect_skybox_dir(CS16_ROOT / "gfx" / "env" / "desft.tga")
    _assert(ins_des["ok"] and ins_des["found_count"] == 6, f"Valve des skybox inspection failed: {ins_des}")
    sk_p = convert_panorama_to_skybox(Image.new("RGB", (512, 256), (30, 70, 130)), "pano_sky", sky_dir)
    _assert(len(sk_p["tga_files"]) == 6, "Panorama skybox failed")
    ap = apply_skybox_to_bsp_and_fastdl(DUST2_BSP, tmp / "sky_cs" / "maps" / "de_dust2_sky.bsp", "sparta_sunset", sky_dir, create_backup=False)
    _assert(ap["new_skyname"] == "sparta_sunset" and ap["tgas_installed"] == 6 and ap["bz2_files_created"] == 7, f"Skybox apply failed: {ap}")

    # Extra #3: Brand Spray + Overlay + Read-Only tempdecal.wad
    brand = overlay_text_on_spray(render_brand_spray_image("SPARTA", "CS 1.6 PRO"), "VIP")
    ro_wad = tmp / "tempdecal_ro.wad"
    sp_res = build_tempdecal_wad(brand, ro_wad, transparent_masked=True)
    _assert(ro_wad.is_file() and sp_res["pixels"] <= 12288, f"Brand spray WAD invalid: {sp_res}")
    _assert(set_file_readonly(ro_wad, True), "Failed to set Read-Only attribute")
    set_file_readonly(ro_wad, False)  # Restore writable so temp cleanup succeeds on Windows!

    # Extra #4: Pre-Flight Map Audit + .res + mapcycle.txt/maps.ini + MCP
    pf_dir = tmp / "pf_cstrike"
    (pf_dir / "maps").mkdir(parents=True, exist_ok=True)
    shutil.copy2(out_nowad, pf_dir / "maps" / "de_dust2_nowad.bsp")
    pf = preflight_audit_maps_folder(pf_dir)
    _assert(pf["total_maps"] == 1 and pf["crash_count"] == 0, f"Pre-Flight failed on standalone dust2: {pf}")
    mc = write_mapcycle_and_maps_ini(pf["maps"], pf_dir)
    _assert(mc["maps_included"] == 1 and Path(mc["mapcycle_path"]).is_file() and Path(mc["maps_ini_path"]).is_file(), "mapcycle export failed")
    mcp_pf, _ = cli.call_tool("maps_preflight_audit", {"maps_or_cstrike_dir": str(pf_dir)})
    _assert(mcp_pf["total_maps"] == 1 and mcp_pf["crash_count"] == 0, "MCP maps_preflight_audit failed")

    # Extra #5: MDL Geometry, Floor Alignment & Hitbox Doctor + MCP
    sunk_mdl = tmp / "sas_sunk_test.mdl"
    fix_mdl_floor_and_bounds_binary(SAS_MDL, sunk_mdl, shift_z=-12.0, create_backup=False)
    d_sunk = diagnose_mdl_geometry_and_hitboxes(sunk_mdl, render_preview=False)
    _assert(any(i["code"] == "FLOOR_SINK" for i in d_sunk["issues"]), f"Sunken floor not detected: {d_sunk['issues']}")
    fixed_mdl = tmp / "sas_floor_fixed.mdl"
    f_res = fix_mdl_floor_and_bounds_binary(sunk_mdl, fixed_mdl, create_backup=False)
    _assert(abs(f_res["after_floor_z"] - (-36.5)) < 0.2 and validate_file_path(fixed_mdl, "steam_cs16").passed, f"Floor auto-fix off: {f_res}")
    hb_mdl = tmp / "sas_hb_refit.mdl"
    hb_res = refit_mdl_hitboxes_to_mesh_binary(SAS_MDL, hb_mdl, create_backup=False)
    _assert(hb_res["hitboxes_patched"] >= 15 and hb_res["after_bad"] == 0 and validate_file_path(hb_mdl, "steam_cs16").passed, f"Hitbox refit failed: {hb_res}")
    mcp_doc, _ = cli.call_tool("mdl_geometry_hitbox_doctor", {"mdl_path": str(sunk_mdl), "action": "diagnose"})
    _assert(mcp_doc["recommended_shift_z"] > 10.0, f"MCP doctor mismatch: {mcp_doc}")

    print(f"      PASS: WAD embed ({emb['embedded_now_count']}->0 ext), Skybox (6 TGA+BMP+BSP+7 bz2), Spray RO, Pre-Flight, MDL Doctor (Z {f_res['before_floor_z']}->{f_res['after_floor_z']}, HBs {hb_res['before_bad']}->0) OK.")
    return hb_res, sunk_mdl


def test_10_weaponlist_and_hud_designer(cli: McpStdioClient, tmp: Path) -> None:
    print("[10/11] Visual WeaponList & HUD/DHUD Designers + Real amxxpc.exe Compile + MCP #24/#25...")
    _assert(len(CS16_WEAPONLIST_DB) == 29, f"Expected 29 CS 1.6 weapons, got {len(CS16_WEAPONLIST_DB)}")

    # 1) WeaponList generation + real amxxpc compile (0 errors, 0 warnings!)
    slots_awp = build_default_weaponlist_slots("weapon_awp", "640hud_awp_sparta")
    _assert(any(s["name"] == "zoom" for s in slots_awp), "AWP weaponlist missing zoom slot")
    wl_sma = generate_weaponlist_amxx_code("weapon_awp_sparta", "weapon_awp", slots_awp, full_plugin=True)
    _assert("g_msgWeaponList" in wl_sma and 'precache_generic("sprites/weapon_awp_sparta.txt")' in wl_sma, "Bad WeaponList AMXX code")

    # 2) HUD / DHUD overlap detection + 128-byte DHUD check + real amxxpc compile!
    pack_layers = HUD_LAYOUT_PRESETS["public_pack"]["layers"]
    _assert(len(detect_hud_issues(pack_layers, aspect="4:3")) == 0, f"Public pack preset should have 0 overlaps: {detect_hud_issues(pack_layers)}")

    radar_hit = [HudMessageLayer(name="BadRadar", kind="dhud", text="А" * 80, x=0.02, y=0.04)]
    iss = detect_hud_issues(radar_hit, aspect="4:3")
    _assert(any("128 байт" in x["message"] for x in iss), f"DHUD >128B not caught: {iss}")
    _assert(any("Радар" in x["message"] for x in iss), f"Radar overlap not caught: {iss}")

    hud_sma = generate_hud_amxx_code(pack_layers, use_sync_hud=True, full_plugin=True)
    hud_cfg = generate_hud_cfg_lines(pack_layers)
    _assert("ShowSyncHudMsg" in hud_sma and "set_dhudmessage" in hud_sma and "aes_hud_info_pos" in hud_cfg, "Bad HUD code/cfg")

    compiled_cnt = 0
    if AMXXPC_EXE.is_file():
        import subprocess
        for fname, src in (("sparta_wl_test.sma", wl_sma), ("sparta_hud_test.sma", hud_sma)):
            sma_p = tmp / fname
            amxx_p = tmp / fname.replace(".sma", ".amxx")
            sma_p.write_text(src, encoding="utf-8")
            p = subprocess.run(
                [str(AMXXPC_EXE), str(sma_p), f"-i{AMXX_INC}", f"-o{amxx_p}"],
                cwd=str(AMXXPC_EXE.parent),
                capture_output=True, text=True, timeout=30,
            )
            _assert(p.returncode == 0 and amxx_p.is_file(), f"amxxpc failed on {fname}:\n{p.stdout}\n{p.stderr}")
            _assert("warning" not in (p.stdout + p.stderr).lower(), f"amxxpc warnings in {fname}:\n{p.stdout}")
            compiled_cnt += 1

    # 3) MCP tools #24 & #25
    m_wl, _ = cli.call_tool("weaponlist_generate", {"base_weapon": "weapon_ak47", "custom_name": "weapon_ak47_vip", "out_dir": str(tmp / "mcp_wl")})
    _assert(Path(m_wl["files"]["txt_path"]).is_file() and Path(m_wl["files"]["sma_path"]).is_file(), "MCP weaponlist_generate failed")
    m_hud, _ = cli.call_tool("hud_message_generate", {"kind": "dhud", "text": "SPARTA PRO", "r": 240, "g": 186, "b": 73, "x": -1.0, "y": 0.14})
    _assert("set_dhudmessage(240, 186, 73, -1.0, 0.14" in m_hud["amxx_code"] and len(m_hud["issues"]) == 0, f"MCP hud_message_generate failed: {m_hud}")
    print(f"      PASS: 29 weapons DB, overlap & 128B DHUD guards, amxxpc compiled {compiled_cnt}/2 plugins (0 errors / 0 warnings), MCP #24/#25 OK.")


def test_11_live_qt_gui_and_screenshots(batch_dir: Path, skin_res: dict, hb_res: dict, sunk_mdl: Path) -> None:
    print("[11/11] Live Qt GUI Instantiation & 15 Visual Showcase Screenshots (docs/screenshots_v370/)...")
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)

    from sparta_studio.qt_compat import QtWidgets
    from sparta_studio.ui.main_window import SpartaMainWindow
    from sparta_studio.ui.v30_dialogs import SkyboxStudioDialog, SprayCreatorDialog
    from sparta_studio.ui.v37_dialogs import (
        HudIconEditorDialog,
        MapToolsProDialog,
        MdlGeometryDoctorDialog,
        MotdBuilderDialog,
        ServerFpsProfilerDialog,
        SkinReadabilityDialog,
    )
    from sparta_studio.ui.v37_hud_weaponlist_dialogs import (
        HudMessageDesignerDialog,
        WeaponListEditorDialog,
    )

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

    def _pump(ms: int = 220) -> None:
        end = time.perf_counter() + ms / 1000.0
        while time.perf_counter() < end:
            app.processEvents()
            time.sleep(0.02)

    # Apply global dark Obsidian + Gold stylesheet via main window (hidden parent)
    win = SpartaMainWindow()
    _pump(180)

    src_ad_bsp = str(XMAS_AD_BSP if XMAS_AD_BSP.is_file() else DUST2_BSP)

    # 1..4, 9, 10: MapToolsProDialog (all 6 tabs!)
    d_map = MapToolsProDialog(initial_bsp=src_ad_bsp, initial_maps_dir=str(batch_dir), initial_tab=0, parent=win)
    d_map.show()
    _pump(260)
    _assert(d_map.grab().save(str(SHOTS_DIR / "v37_01_batch_map_ads.png"), "PNG"), "Failed v37_01")

    d_map.tabs.setCurrentIndex(1)
    _pump(220)
    _assert(d_map.grab().save(str(SHOTS_DIR / "v37_02_bsp_entity_xray.png"), "PNG"), "Failed v37_02")

    d_map.tabs.setCurrentIndex(2)
    d_map._run_generate_overview()
    _pump(280)
    _assert(d_map.grab().save(str(SHOTS_DIR / "v37_03_bsp_2d_radar.png"), "PNG"), "Failed v37_03")

    d_map._load_bsp(str(DUST2_BSP))
    d_map.tabs.setCurrentIndex(3)
    _pump(240)
    _assert(d_map.grab().save(str(SHOTS_DIR / "v37_04_spawns_csdm.png"), "PNG"), "Failed v37_04")

    d_map.tabs.setCurrentIndex(4)
    _pump(220)
    _assert(d_map.grab().save(str(SHOTS_DIR / "v37_09_wad_embed_bsp.png"), "PNG"), "Failed v37_09")

    d_map.tabs.setCurrentIndex(5)
    pf_real = preflight_audit_maps_folder(CS16_ROOT / "maps", max_maps=12)
    d_map._apply_preflight_report(pf_real)
    _pump(240)
    _assert(d_map.grab().save(str(SHOTS_DIR / "v37_10_preflight_maps.png"), "PNG"), "Failed v37_10")
    d_map.close()

    # 5: ServerFpsProfilerDialog (real Steam cstrike/ scan!)
    d_fps = ServerFpsProfilerDialog(initial_dir=str(CS16_ROOT), parent=win)
    d_fps.show()
    fps_rep = profile_cstrike_fps_and_weight(CS16_ROOT, max_files_per_kind=120)
    d_fps._apply_scan_report(fps_rep)
    _pump(240)
    _assert(d_fps.grab().save(str(SHOTS_DIR / "v37_05_fps_profiler.png"), "PNG"), "Failed v37_05")
    d_fps.close()

    # 6: SkinReadabilityDialog (sas.mdl Dark Tunnel Before -> After!)
    sas_obj = parse_mdl(SAS_MDL, decode_animations=False)
    d_skin = SkinReadabilityDialog(mdl=sas_obj, parent=win)
    d_skin.show()
    d_skin._apply_readability_result(skin_res)
    _pump(240)
    _assert(d_skin.grab().save(str(SHOTS_DIR / "v37_06_skin_readability.png"), "PNG"), "Failed v37_06")
    d_skin.close()

    # 7: HudIconEditorDialog (3D v_ak47.mdl silhouette -> HUD sheet + slot grid!)
    ak_obj = parse_mdl(AK47_MDL, decode_animations=False)
    d_hud = HudIconEditorDialog(current_mdl=ak_obj, parent=win)
    d_hud.show()
    _pump(260)
    _assert(d_hud.grab().save(str(SHOTS_DIR / "v37_07_hud_icon_editor.png"), "PNG"), "Failed v37_07")
    d_hud.close()

    # 8: MotdBuilderDialog (Welcome template + live HTML preview + green 1536B meter)
    d_motd = MotdBuilderDialog(parent=win)
    d_motd.show()
    _pump(240)
    _assert(d_motd.grab().save(str(SHOTS_DIR / "v37_08_motd_builder.png"), "PNG"), "Failed v37_08")
    d_motd.close()

    # 11: MdlGeometryDoctorDialog (sunken sas.mdl -> fixed hitboxes preview!)
    sunk_obj = parse_mdl(sunk_mdl, decode_animations=False)
    d_doc = MdlGeometryDoctorDialog(mdl=sunk_obj, parent=win)
    d_doc.show()
    if hb_res.get("after_preview") is not None:
        from sparta_studio.ui.v30_dialogs import _pil_to_pix
        d_doc.lblPrevAfter.setPixmap(_pil_to_pix(hb_res["after_preview"], 290, 310))
    _pump(260)
    _assert(d_doc.grab().save(str(SHOTS_DIR / "v37_11_mdl_geometry_doctor.png"), "PNG"), "Failed v37_11")
    d_doc.close()

    # 12: Upgraded SprayCreatorDialog (Brand Shield Spray + Read-Only + Steam 1-Click)
    d_spr = SprayCreatorDialog(parent=win)
    d_spr.show()
    d_spr._generate_brand_spray()
    _pump(240)
    _assert(d_spr.grab().save(str(SHOTS_DIR / "v37_12_brand_spray_ro.png"), "PNG"), "Failed v37_12")
    d_spr.close()

    # 13: Upgraded SkyboxStudioDialog (6 faces + 3D viewer + Inspect + Apply to BSP/FastDL)
    d_sky = SkyboxStudioDialog(parent=win)
    d_sky.show()
    _pump(260)
    _assert(d_sky.grab().save(str(SHOTS_DIR / "v37_13_skybox_apply_bsp.png"), "PNG"), "Failed v37_13")
    d_sky.close()

    # 14: WeaponListEditorDialog (interactive sprite crop + CS 1.6 slot sim + AMXX 1.10 code)
    d_wl = WeaponListEditorDialog(current_mdl=ak_obj, parent=win)
    d_wl.show()
    _pump(260)
    _assert(d_wl.grab().save(str(SHOTS_DIR / "v37_14_weaponlist_editor.png"), "PNG"), "Failed v37_14")
    d_wl.close()

    # 15: HudMessageDesignerDialog (interactive CS 1.6 screen + multi-layer HUD/DHUD + RGB + AMXX code)
    d_hd = HudMessageDesignerDialog(parent=win)
    d_hd.show()
    _pump(260)
    _assert(d_hd.grab().save(str(SHOTS_DIR / "v37_15_hud_dhud_designer.png"), "PNG"), "Failed v37_15")
    d_hd.close()

    win.close()
    _pump(120)
    shots = sorted(SHOTS_DIR.glob("v37_*.png"))
    _assert(len(shots) == 15, f"Expected 15 screenshots, got {len(shots)}")
    print(f"      PASS: All 15 live Qt GUI screenshots saved to {SHOTS_DIR}")


def main() -> int:
    print(f"=== SPARTA 3D Model Studio PRO v{APP_VERSION} — E2E 15 Flagship Features + 28 MCP Tools + GUI Suite ===")
    _ver_tuple = tuple(int(x) for x in APP_VERSION.split(".")[:3])
    _assert(_ver_tuple >= (3, 7, 0), f"Expected APP_VERSION >= 3.7.0, got {APP_VERSION}")

    tmp = Path(tempfile.mkdtemp(prefix="sparta_v370_e2e_"))
    cli = McpStdioClient(framing="jsonl")
    try:
        cli.request("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "e2e_v370", "version": "1.0"}})
        cli.notify("notifications/initialized")
        r_list = cli.request("tools/list")
        tools = r_list["result"]["tools"]
        _assert(len(tools) >= 25, f"Expected >= 25 MCP tools, got {len(tools)}")
        print(f"      [MCP] Verified {len(tools)} tools registered over live stdio JSON-RPC.")
        skipped_fixtures: list[str] = []
        if not XMAS_AD_BSP.is_file():
            skipped_fixtures.append(f"XMAS_AD_BSP ({XMAS_AD_BSP.name}) not present — used stock de_dust2 fallback")
        if not DAENERYS_MDL.is_file():
            skipped_fixtures.append(f"DAENERYS_MDL ({DAENERYS_MDL.name}) not present — used stock sas.mdl fallback")

        batch_dir = test_01_batch_map_ad_cleaner(cli, tmp)
        test_02_entity_xray_editor(cli, tmp)
        test_03_2d_radar_overview_generator(cli, tmp)
        test_04_spawns_collision_and_csdm(cli, tmp)
        test_05_server_fps_profiler_and_optimizer(cli, tmp)
        skin_res = test_06_team_skin_readability(tmp)
        test_07_hud_icons_and_killfeed(tmp)
        test_08_motd_builder()
        hb_res, sunk_mdl = test_09_extra_5_power_tools(cli, tmp)
        test_10_weaponlist_and_hud_designer(cli, tmp)
        err = cli.close()
        if err.strip():
            print(f"      [INFO] MCP stderr: {err.strip()[:240]}")
        test_11_live_qt_gui_and_screenshots(batch_dir, skin_res, hb_res, sunk_mdl)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\nSUMMARY: PASS=11 FAIL=0 SKIP_FIXTURES={len(skipped_fixtures)}")
    for sf in skipped_fixtures:
        print(f"  [SKIP] {sf}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
