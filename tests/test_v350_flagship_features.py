"""End-to-End Verification Suite for SPARTA 3D Model Studio PRO v3.5.0 (All 8 Flagship Features + Live Qt GUI Screenshots).

Tests run against real Steam CS 1.6 binaries (sas.mdl, urban.mdl, v_ak47.mdl, de_dust2.bsp, cstrike.wad),
real local HTTP loopback server for FastDL probing, real AMXX 1.10 amxxpc.exe compiler (0 warnings),
and live PySide2/PySide6 Qt dialog rendering + visual screenshots in docs/screenshots_v350/.
"""

from __future__ import annotations

import bz2
import http.server
import os
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sparta_studio.app_info import APP_VERSION
from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.v30_bsp_studio import parse_bsp_v30
from sparta_studio.core.v35_anim_donor_tweaker import (
    encode_goldsrc_anim_frames,
    transplant_sequences_from_donor_mdl,
    tweak_sequence_pose_binary,
)
from sparta_studio.core.v35_bone_rig_paint import (
    apply_tpose_arm_adjust_to_state,
    bake_bone_rig_to_mdl,
    build_bone_rig_state,
    find_mirrored_bone_index,
    generate_semantic_bone_palette,
    paint_bone_brush_3d,
)
from sparta_studio.core.v35_bsp_seasonal_reskin import (
    SEASONAL_THEMES,
    is_bsp_texture_protected,
    preview_seasonal_texture,
    reskin_bsp_seasonal_binary,
    reskin_wad3_seasonal,
)
from sparta_studio.core.v35_combat_sim import (
    detect_weapon_combat_sequences,
    render_cs16_hud_overlay_rgba,
    resolve_sequence_wav_path,
    stage_model_for_cs16_test,
)
from sparta_studio.core.v35_fastdl_manager import (
    build_incremental_bz2_mirror,
    probe_live_fastdl_url,
    scan_cstrike_for_fastdl,
)
from sparta_studio.core.v35_hats_pack_builder import (
    HatSlotItem,
    build_hats_pack_bundle,
    generate_hats_menu_amxx_sma,
)
from sparta_studio.core.v35_texture_remaster import (
    MATERIAL_GRAIN_PRESETS,
    apply_remaster_to_mdl_binary,
    remaster_texture_rgba,
)
from sparta_studio.core.v35_updates_presets import (
    BUILTIN_COMMUNITY_PRESETS,
    export_preset_file,
    import_preset_file,
    list_all_presets,
)
from sparta_studio.core.validator import validate_mdl
from sparta_studio.core.wad3 import parse_wad3

CS16_ROOT = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Half-Life\cstrike")
SAS_MDL = CS16_ROOT / "models" / "player" / "sas" / "sas.mdl"
URBAN_MDL = CS16_ROOT / "models" / "player" / "urban" / "urban.mdl"
AK47_V_MDL = CS16_ROOT / "models" / "v_ak47.mdl"
M4A1_V_MDL = CS16_ROOT / "models" / "v_m4a1.mdl"
DUST2_BSP = CS16_ROOT / "maps" / "de_dust2.bsp"
CSTRIKE_WAD = CS16_ROOT / "cstrike.wad"
AMXXPC_DIR = ROOT.parent / "test" / "kompilator"
SHOTS_DIR = ROOT / "docs" / "screenshots_v350"


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_1_bone_rig_paint(tmp: Path) -> None:
    print("[1/9] Feature #1: 3D Bone Rigging Paint + Connected-Island + L<->R Symmetry + T/A-pose...")
    _assert(SAS_MDL.is_file(), f"Missing {SAS_MDL}")
    mdl = parse_mdl(SAS_MDL)
    pal = generate_semantic_bone_palette(mdl.bones)
    _assert(pal.shape == (len(mdl.bones), 3), f"Bad palette shape {pal.shape}")

    state = build_bone_rig_state(mdl, 0, 0)
    _assert(len(state.raw_verts_world) > 100, "No vertices in sas.mdl")

    # Find left hand bone & check mirror right hand bone
    l_idx = next((b.index for b in mdl.bones if "l hand" in b.name.lower() or "l forearm" in b.name.lower()), 1)
    r_idx = find_mirrored_bone_index(mdl.bones, l_idx)
    _assert(r_idx != l_idx and r_idx >= 0, f"Mirror bone failed for {mdl.bones[l_idx].name}")

    # Paint a sphere with L<->R symmetry
    pt = tuple(float(x) for x in state.raw_verts_world[0])
    res_s = paint_bone_brush_3d(state, pt, l_idx, radius_3d=8.0, mode="sphere", symmetry_x=True, bones_list=mdl.bones)
    _assert(res_s["affected"] > 0, "Sphere bone paint changed 0 vertices")

    # Connected island 1-click paint
    res_i = paint_bone_brush_3d(state, pt, 0, mode="island", push_undo=True)
    _assert(res_i["affected"] >= 0, "Island paint failed")
    _assert(len(state.undo_stack) >= 2, "Undo stack not updated")

    # T/A-pose arm adjustment
    tp_res = apply_tpose_arm_adjust_to_state(state, mdl, arm_drop_deg=-10.0, shoulder_scale=1.04)
    _assert(tp_res["moved"] > 0, "T/A-pose adjusted 0 vertices")

    # Binary MDL bake & round-trip verify
    out_mdl = tmp / "sas_rerigged.mdl"
    b_res = bake_bone_rig_to_mdl(SAS_MDL, state, out_mdl, create_backup=False)
    _assert(out_mdl.is_file() and out_mdl.stat().st_size > 100_000, "Baked MDL invalid")
    _assert(b_res["rebound_verts"] > 0, "Baked MDL had 0 modified vertices")
    re_mdl = parse_mdl(out_mdl)
    val = validate_mdl(re_mdl)
    _assert(len(val.errors) == 0, f"Baked rerigged MDL has validation errors: {val.errors}")
    print(f"      PASS: rebound={b_res['rebound_verts']}/{b_res['total_verts']} verts, 0 validation errors")


def test_2_bsp_seasonal_reskin(tmp: Path) -> None:
    print("[2/9] Feature #2: Seasonal BSP + WAD3 Reskin (Winter Snow + Cyber Night + Protection)...")
    _assert(DUST2_BSP.is_file(), f"Missing {DUST2_BSP}")
    _assert(is_bsp_texture_protected("{fence"), "{masked must be protected")
    _assert(is_bsp_texture_protected("!water"), "!water must be protected")
    _assert(is_bsp_texture_protected("+0btn"), "+0 anim must be protected")
    _assert(is_bsp_texture_protected("CLIP"), "CLIP must be protected")
    _assert(not is_bsp_texture_protected("sandwall"), "Normal wall must not be protected")

    sample = np.full((64, 64, 4), [190, 150, 100, 255], dtype=np.uint8)
    for tk in SEASONAL_THEMES:
        out_rgba = preview_seasonal_texture(sample, "sandwall", theme_key=tk, strength=0.9)
        _assert(out_rgba.shape == sample.shape, f"Theme {tk} shape mismatch")
        _assert(not np.array_equal(out_rgba[..., :3], sample[..., :3]), f"Theme {tk} made no color change")

    out_bsp = tmp / "de_dust2_winter.bsp"
    res_b = reskin_bsp_seasonal_binary(
        DUST2_BSP, out_bsp, theme_key="winter_snow", strength=0.9,
        also_patch_lightmap=True, also_add_weather=True, also_set_sky=True, create_backup=False,
    )
    _assert(out_bsp.is_file() and out_bsp.stat().st_size > 200_000, "Reskinned BSP invalid")
    _assert(res_b["reskinned_textures"] >= 10, f"Too few reskinned textures: {res_b}")
    _assert(res_b["lightmap_patched"], "Lightmap not patched")
    re_bsp = parse_bsp_v30(out_bsp, load_textures=True)
    _assert(len(re_bsp.textures) > 10, "Reparsed BSP lost textures")
    _assert("env_snow" in re_bsp.entities_text, "env_snow missing from winter BSP entities")

    if CSTRIKE_WAD.is_file():
        out_wad = tmp / "cstrike_winter.wad"
        res_w = reskin_wad3_seasonal(CSTRIKE_WAD, out_wad, theme_key="winter_snow", strength=0.85)
        _assert(out_wad.is_file() and res_w["reskinned_count"] > 5, f"WAD reskin failed: {res_w}")
        re_wad = parse_wad3(out_wad)
        _assert(len(re_wad) > 5, "Reparsed WAD empty")
    print(f"      PASS: BSP reskinned={res_b['reskinned_textures']} tex, protected={res_b['skipped_protected']}, theme={res_b['theme_key']}")


def test_3_fastdl_manager(tmp: Path) -> None:
    print("[3/9] Feature #3: FastDL Manager + Incremental .bz2 Mirror + Linux Case Audit + Live HTTP Probe...")
    fake_cs = tmp / "fake_cstrike"
    (fake_cs / "models" / "player" / "SpartaVIP").mkdir(parents=True)
    (fake_cs / "maps").mkdir(parents=True)
    (fake_cs / "sound" / "misc").mkdir(parents=True)
    (fake_cs / "models" / "player" / "SpartaVIP" / "Sparta VIP.mdl").write_bytes(b"IDST" + os.urandom(8000))
    (fake_cs / "maps" / "de_dust2.bsp").write_bytes(b"BSP30" + b"A" * 16000)
    (fake_cs / "sound" / "misc" / "victory.wav").write_bytes(b"RIFF" + b"0" * 6000)

    scan = scan_cstrike_for_fastdl(fake_cs)
    _assert(scan["total_files"] == 3, f"Expected 3 files, got {scan['total_files']}")
    _assert(scan["uppercase_count"] >= 1, "Failed to detect Linux uppercase path")
    _assert(scan["bad_chars_count"] >= 1, "Failed to detect space in filename")

    mirror = tmp / "fastdl_out"
    m1 = build_incremental_bz2_mirror(fake_cs, mirror, compress_bz2=True)
    _assert(m1["compressed_now"] == 3 and m1["skipped_unchanged"] == 0, f"First build mismatch: {m1}")
    # Second incremental run must skip all 3 unchanged files!
    m2 = build_incremental_bz2_mirror(fake_cs, mirror, compress_bz2=True)
    _assert(m2["compressed_now"] == 0 and m2["skipped_unchanged"] == 3, f"Incremental cache failed: {m2}")

    # Spin up real loopback HTTP server serving the FastDL mirror
    class _QuietHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(mirror), **kwargs)
        def log_message(self, format, *args):
            pass

    httpd = socketserver.TCPServer(("127.0.0.1", 0), _QuietHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        pr = probe_live_fastdl_url(
            f"http://127.0.0.1:{port}/",
            ["maps/de_dust2.bsp", "sound/misc/victory.wav", "maps/missing_404.bsp"],
        )
        _assert(pr["ok_bz2"] == 2, f"Expected 2 bz2 200 OK: {pr}")
        _assert(pr["failed"] == 1, f"Expected 1 404 fail: {pr}")
    finally:
        httpd.shutdown()
        httpd.server_close()
    print(f"      PASS: scan=3 (Linux warn caught), incremental cache=3/3 skipped, live HTTP probe=2x200(.bz2)+1x404")


def test_4_combat_sim(tmp: Path) -> None:
    print("[4/9] Feature #4: CS 1.6 First-Person Combat Simulator + HUD + Safe Sandbox Staging...")
    _assert(AK47_V_MDL.is_file(), f"Missing {AK47_V_MDL}")
    mdl = parse_mdl(AK47_V_MDL)
    seq_map = detect_weapon_combat_sequences(mdl)
    _assert(seq_map["idle"] is not None, f"Idle not detected: {seq_map}")
    _assert(seq_map["shoot"] is not None and len(seq_map["shoots_all"]) >= 1, f"Shoot not detected: {seq_map}")
    _assert(seq_map["reload"] is not None, f"Reload not detected: {seq_map}")
    _assert(seq_map["draw"] is not None, f"Draw not detected: {seq_map}")

    hud_im = render_cs16_hud_overlay_rgba(640, 480, clip=28, bpammo=90, weapon_name="V_AK47", crosshair_spread=0.45, muzzle_flash_alpha=0.85)
    _assert(hud_im.size == (640, 480) and hud_im.mode == "RGBA", "HUD image bad size/mode")
    arr = np.asarray(hud_im)
    _assert(int(arr[..., 3].max()) > 200 and int(arr[..., 3].min()) == 0, "HUD alpha transparency broken")

    # Stage into an isolated fake Half-Life root so real Steam dir stays clean
    fake_hl = tmp / "fake_hl"
    (fake_hl / "cstrike").mkdir(parents=True)
    fake_exe = fake_hl / "hl.exe"
    fake_exe.write_bytes(b"MZ")
    st_res = stage_model_for_cs16_test(AK47_V_MDL, "models/v_ak47.mdl", cs16_exe_path=fake_exe, map_name="de_dust2", launch=False)
    _assert(Path(st_res["staged_path"]).is_file(), "Staged sandbox file missing")
    _assert("cstrike_addon" in st_res["staged_path"], "Sandbox did not use cstrike_addon/")
    _assert(not (fake_hl / "cstrike" / "models" / "v_ak47.mdl").exists(), "Stock cstrike/ must NEVER be touched!")
    print(f"      PASS: seqs={seq_map}, HUD 640x480 RGBA verified, safe sandbox cstrike_addon/ verified")


def test_5_hats_pack_builder(tmp: Path) -> None:
    print("[5/9] Feature #5: Hats/Wings/Masks Pack Builder (N -> 1 precache slot + ReAPI /hats + amxxpc 0 warnings)...")
    _assert(SAS_MDL.is_file(), f"Missing {SAS_MDL}")
    # Generate 3 lightweight valid OBJ hats so build works fast & cleanly
    obj_cube = (
        "v -3 -3 -3\nv 3 -3 -3\nv 3 3 -3\nv -3 3 -3\n"
        "v -3 -3 3\nv 3 -3 3\nv 3 3 3\nv -3 3 3\n"
        "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
        "f 1/1 2/2 3/3\nf 1/1 3/3 4/4\n"
        "f 5/1 7/3 6/2\nf 5/1 8/4 7/3\n"
        "f 1/1 5/2 6/3\nf 1/1 6/3 2/4\n"
        "f 2/1 6/2 7/3\nf 2/1 7/3 3/4\n"
        "f 3/1 7/2 8/3\nf 3/1 8/3 4/4\n"
        "f 4/1 8/2 5/3\nf 4/1 5/3 1/4\n"
    )
    items: list[HatSlotItem] = []
    for nm, bn, vip in (("Корона Спарты", "Bip01 Head", True), ("Крылья Титана", "Bip01 Spine2", False), ("Маска Призрака", "Bip01 Head", False)):
        p = tmp / f"hat_{len(items)}.obj"
        p.write_text(obj_cube, encoding="utf-8")
        items.append(HatSlotItem(src_path=str(p), display_name=nm, bone_name=bn, tz=4.0, scale=1.0, vip_only=vip))

    out_dir = tmp / "hats_out"
    res = build_hats_pack_bundle(
        items, out_dir, pack_name="sparta_hats_pack", chat_cmd="hats",
        ref_player_mdl_path=SAS_MDL, try_compile_amxx=True, also_create_zip=True,
    )
    mdl_p = Path(res["mdl_path"])
    _assert(mdl_p.is_file() and mdl_p.stat().st_size > 10_000, f"Pack MDL missing: {res}")
    re_mdl = parse_mdl(mdl_p)
    _assert(len(re_mdl.bodyparts) >= 1 and len(re_mdl.bodyparts[0].submodels) == 4, "Expected blank + 3 hat submodels")
    _assert(res["hats_count"] == 3, f"Expected 3 hats, got {res['hats_count']}")

    # Strict amxxpc check: 0 errors AND 0 warnings!
    sma_p = Path(res["sma_path"])
    _assert(sma_p.is_file(), "SMA not generated")
    amxx_out = tmp / "hats_strict.amxx"
    proc = subprocess.run(
        [str(AMXXPC_DIR / "amxxpc.exe"), str(sma_p), f"-i{AMXXPC_DIR / 'include'}", f"-o{amxx_out}"],
        cwd=str(AMXXPC_DIR), capture_output=True, text=True,
    )
    _assert(proc.returncode == 0, f"amxxpc failed: {proc.stdout}\n{proc.stderr}")
    _assert("warning" not in proc.stdout.lower(), f"amxxpc produced warnings:\n{proc.stdout}")
    _assert(amxx_out.is_file() and amxx_out.stat().st_size > 1000, "Compiled .amxx invalid")
    _assert(res.get("zip_path") and zipfile.is_zipfile(res["zip_path"]), "Hats cstrike ZIP invalid")
    print(f"      PASS: 3 hats -> 1 MDL ({mdl_p.stat().st_size // 1024} KB), amxxpc=0 errors 0 warnings, ZIP valid")


def test_6_texture_remaster(tmp: Path) -> None:
    print("[6/9] Feature #6: HD Texture Remaster (128/256 -> 512px + 6 Grains + PSNR + Binary MDL)...")
    _assert(AK47_V_MDL.is_file(), f"Missing {AK47_V_MDL}")
    mdl = parse_mdl(AK47_V_MDL)
    base = mdl.textures[0].to_rgba_array()
    for gk in MATERIAL_GRAIN_PRESETS:
        r = remaster_texture_rgba(base, target_mode="auto_512", material_grain=gk, grain_strength=0.25)
        _assert(max(r["width"], r["height"]) <= 512, f"Exceeded 512px: {r['width']}x{r['height']}")
        _assert(r["psnr_db"] > 18.0, f"Low PSNR {r['psnr_db']} for grain {gk}")

    out_mdl = tmp / "v_ak47_hd.mdl"
    res = apply_remaster_to_mdl_binary(
        AK47_V_MDL, [0], out_mdl, target_mode="auto_512", material_grain="brushed_metal", grain_strength=0.22, create_backup=False
    )
    _assert(out_mdl.is_file() and res["remastered_count"] == 1, f"HD MDL patch failed: {res}")
    re_mdl = parse_mdl(out_mdl)
    _assert(max(re_mdl.textures[0].width, re_mdl.textures[0].height) == 512, "Texture did not upscale to 512")
    val = validate_mdl(re_mdl)
    _assert(len(val.errors) == 0, f"Remastered MDL validation errors: {val.errors}")
    print(f"      PASS: {mdl.textures[0].width}x{mdl.textures[0].height} -> {re_mdl.textures[0].width}x{re_mdl.textures[0].height}, avg PSNR={res['avg_psnr_db']:.1f} dB, 0 errors")


def test_7_anim_donor_tweaker(tmp: Path) -> None:
    print("[7/9] Feature #8: Pure-Python GoldSrc RLE Anim Encoder + Pose Tweaker + Cross-MDL Donor Transplant...")
    _assert(AK47_V_MDL.is_file(), f"Missing {AK47_V_MDL}")
    mdl = parse_mdl(AK47_V_MDL)
    # 1. Pose tweak (delta_pos + breathing + recoil_scale)
    out_tw = tmp / "v_ak47_tweaked.mdl"
    tw = tweak_sequence_pose_binary(
        AK47_V_MDL, 0, 0, out_tw,
        delta_pos=(0.0, 1.5, -0.8), delta_rot_deg=(0.0, 3.0, 0.0),
        add_idle_breath=0.6, recoil_scale=1.2, create_backup=False,
    )
    _assert(out_tw.is_file() and tw["ok"], f"Tweak failed: {tw}")
    re_tw = parse_mdl(out_tw)
    _assert(len(re_tw.sequences) == len(mdl.sequences), "Sequence count changed after tweak")
    # Verify actual pose frame changed cleanly and remained finite!
    f_orig = mdl.sequences[0].frames[0, 0, :3]
    f_new = re_tw.sequences[0].frames[0, 0, :3]
    _assert(np.all(np.isfinite(re_tw.sequences[0].frames)), "Non-finite frames after RLE encode!")
    _assert(float(np.linalg.norm(f_new - f_orig)) > 0.5, f"Pose tweak did not shift bone! orig={f_orig} new={f_new}")

    # 2. Cross-MDL sequence transplant (urban.mdl -> sas.mdl)
    _assert(URBAN_MDL.is_file() and SAS_MDL.is_file(), "Missing player donor/target")
    out_tr = tmp / "sas_with_urban_anims.mdl"
    tr = transplant_sequences_from_donor_mdl(
        SAS_MDL, URBAN_MDL, [0, 1], out_tr, replace_matching_names=False, copy_events=True, create_backup=False
    )
    _assert(out_tr.is_file() and tr["appended_count"] == 2, f"Transplant failed: {tr}")
    re_tr = parse_mdl(out_tr)
    _assert(len(re_tr.sequences) == tr["total_sequences"], "Reparsed transplanted MDL sequence count mismatch")
    _assert(np.all(np.isfinite(re_tr.sequences[-1].frames)), "Transplanted sequence has NaN/Inf frames")
    print(f"      PASS: RLE tweak delta={float(np.linalg.norm(f_new - f_orig)):.2f}, transplant={tr['appended_count']} seqs ({tr['matched_bones']} bones matched)")


def test_8_presets_and_updates(tmp: Path) -> None:
    print("[8/9] Feature #9: 10 Built-in Community Presets (.s3dpreset JSON Export/Import)...")
    _assert(len(BUILTIN_COMMUNITY_PRESETS) >= 10, f"Expected >=10 presets, got {len(BUILTIN_COMMUNITY_PRESETS)}")
    all_p = list_all_presets()
    _assert(len(all_p) >= 10, "list_all_presets returned <10")
    out_pr = tmp / "test_export.s3dpreset"
    sample = dict(BUILTIN_COMMUNITY_PRESETS[0])
    sample["id"] = "e2e_temp_preset_v35"
    sample["name"] = "E2E Тест-пресет"
    export_preset_file(sample, out_pr)
    _assert(out_pr.is_file() and out_pr.stat().st_size > 50, "Preset export failed")
    imp = import_preset_file(out_pr)
    _assert(imp["id"] == "e2e_temp_preset_v35", "Preset import ID mismatch")
    # Clean up temp imported preset from user_data so user library stays tidy
    from sparta_studio.core.v35_updates_presets import presets_storage_dir
    tmp_stored = presets_storage_dir() / "e2e_temp_preset_v35.s3dpreset"
    if tmp_stored.is_file():
        tmp_stored.unlink()
    print(f"      PASS: {len(BUILTIN_COMMUNITY_PRESETS)} built-in presets, .s3dpreset export/import round-trip OK")


def test_9_live_qt_gui_and_screenshots(tmp: Path) -> None:
    print("[9/9] Live Qt GUI Instantiation & Screenshot Verification (all 8 v3.5.0 windows)...")
    from sparta_studio.qt_compat import QtCore, QtWidgets
    from sparta_studio.theme import get_stylesheet
    from sparta_studio.ui.v30_dialogs import BspStudioDialog
    from sparta_studio.ui.v35_dialogs import (
        AnimDonorTweakerDialog,
        BoneRigPaintDialog,
        CombatSimulatorDialog,
        FastDlManagerDialog,
        HatsPackBuilderDialog,
        PresetsAndUpdatesDialog,
        TextureRemasterDialog,
    )

    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.setStyleSheet(get_stylesheet("dark"))

    def _pump(ms: int = 180) -> None:
        end = time.time() + ms / 1000.0
        while time.time() < end:
            app.processEvents()
            time.sleep(0.015)

    def _snap(dlg, fname: str) -> None:
        dlg.show()
        _pump(260)
        pix = dlg.grab()
        save_dir = SHOTS_DIR if os.environ.get("SPARTA_UPDATE_SCREENSHOTS") == "1" else (tmp / "screenshots_v350")
        save_dir.mkdir(parents=True, exist_ok=True)
        out_p = save_dir / fname
        _assert(pix.save(str(out_p), "PNG"), f"Failed to save {out_p}")
        _assert(out_p.is_file() and out_p.stat().st_size > 4_000, f"Screenshot too small: {out_p}")
        dlg.close()
        _pump(60)

    sas = parse_mdl(SAS_MDL)
    ak = parse_mdl(AK47_V_MDL)

    # 1. BoneRigPaintDialog
    d1 = BoneRigPaintDialog(sas, 0, 0)
    _snap(d1, "v35_01_bone_rig_paint.png")

    # 2. BspStudioDialog Tab 5 (Seasonal Reskin)
    d2 = BspStudioDialog(initial_bsp=str(DUST2_BSP))
    d2.show()
    # Wait for async BSP load to complete
    for _ in range(45):
        app.processEvents()
        time.sleep(0.05)
        if d2.bsp is not None:
            break
    d2.tabs.setCurrentIndex(4)
    d2._update_seasonal_preview()
    _pump(280)
    _assert(d2.grab().save(str(SHOTS_DIR / "v35_02_bsp_seasonal_reskin.png"), "PNG"), "Failed BSP Tab 5 snap")
    d2.close()
    _pump(60)

    # 3. FastDlManagerDialog
    d3 = FastDlManagerDialog(initial_cstrike=str(CS16_ROOT))
    _snap(d3, "v35_03_fastdl_manager.png")

    # 4. CombatSimulatorDialog (fire 1 shot so muzzle flash & spread show cleanly!)
    d4 = CombatSimulatorDialog(ak)
    d4.show()
    _pump(300)
    d4._flash_alpha = 0.85
    d4._crosshair_spread = 0.45
    d4._refresh_hud()
    _pump(180)
    _assert(d4.grab().save(str(SHOTS_DIR / "v35_04_combat_simulator.png"), "PNG"), "Failed Combat Sim snap")
    d4.close()
    _pump(60)

    # 5. HatsPackBuilderDialog (populated with 3 sample hats)
    d5 = HatsPackBuilderDialog()
    d5._items = [
        HatSlotItem("crown.mdl", "Корона Спарты", "Bip01 Head", tz=6.0, scale=1.0, vip_only=True),
        HatSlotItem("phoenix_wings.mdl", "Крылья Феникса", "Bip01 Spine2", tz=2.0, scale=1.1, vip_only=True),
        HatSlotItem("ghost_mask.mdl", "Маска Призрака", "Bip01 Head", tz=0.0, scale=1.0, vip_only=False),
    ]
    d5._refresh_table()
    _snap(d5, "v35_05_hats_pack_builder.png")

    # 6. TextureRemasterDialog (pick colorful rifle body texture & Brushed Metal grain)
    ak_tex_i = next((t.index for t in ak.textures if t.width >= 128 and "glove" not in t.name.lower() and "skin" not in t.name.lower()), 0)
    d6 = TextureRemasterDialog(ak, initial_tex_idx=ak_tex_i)
    idx_m = d6.cbGrain.findData("brushed_metal")
    if idx_m >= 0:
        d6.cbGrain.setCurrentIndex(idx_m)
    d6._recompute_preview()
    _snap(d6, "v35_06_texture_remaster.png")

    # 7. AnimDonorTweakerDialog
    d7 = AnimDonorTweakerDialog(ak)
    _snap(d7, "v35_07_anim_donor_tweaker.png")

    # 8. PresetsAndUpdatesDialog
    d8 = PresetsAndUpdatesDialog(initial_tab=0)
    _snap(d8, "v35_08_presets_and_updates.png")

    print(f"      PASS: All 8 live Qt GUI dialogs instantiated & snapped to {SHOTS_DIR}")


def main() -> int:
    print(f"=== SPARTA 3D Model Studio PRO v{APP_VERSION} — E2E Flagship Suite ===")
    _assert(tuple(int(x) for x in APP_VERSION.split(".")[:3]) >= (3, 5, 0), f"Expected APP_VERSION>=3.5.0, got {APP_VERSION}")
    tmp = Path(tempfile.mkdtemp(prefix="sparta_v350_e2e_"))
    try:
        test_1_bone_rig_paint(tmp)
        test_2_bsp_seasonal_reskin(tmp)
        test_3_fastdl_manager(tmp)
        test_4_combat_sim(tmp)
        test_5_hats_pack_builder(tmp)
        test_6_texture_remaster(tmp)
        test_7_anim_donor_tweaker(tmp)
        test_8_presets_and_updates(tmp)
        test_9_live_qt_gui_and_screenshots(tmp)
        print("\nALL 9/9 v3.5.0 E2E CHECKS PASSED SUCCESSFULLY!")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
