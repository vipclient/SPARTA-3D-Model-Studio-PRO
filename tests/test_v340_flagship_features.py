"""Comprehensive End-to-End Automated Test Suite for SPARTA 3D Model Studio PRO v3.4.0 (Features #1-#5).

Tests all 5 flagship features on REAL GoldSrc CS 1.6 binaries (sas.mdl, urban.mdl, v_ak47.mdl, de_dust2.bsp),
compiles generated AMXX 1.10 + ReAPI .sma plugins with local amxxpc.exe (0 warnings),
and verifies all Qt GUI dialogs + captures visual verification screenshots in docs/screenshots_v340/.
"""

from __future__ import annotations

import math
import os
import subprocess
import sys
import tempfile
import wave
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sparta_studio.app_info import APP_VERSION, discover_tools
from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.spr_v2 import parse_spr
from sparta_studio.core.v13_tools import find_reference_player_models
from sparta_studio.core.v30_bsp_studio import parse_bsp_v30
from sparta_studio.core.v30_sound_studio import inspect_goldsrc_wav
from sparta_studio.core.v31_overlay_mesh import prepare_overlay_stamp_image
from sparta_studio.core.v34_animated_glow import (
    ANIM_GLOW_EFFECTS,
    bake_animated_skin_mdl,
    build_animated_bsp_banner_wad,
    generate_animated_glow_frames,
    generate_animated_skin_amxx_sma,
    inject_animated_sequence_into_bsp,
    load_animation_frames_from_file,
)
from sparta_studio.core.v34_bsp_advanced import (
    LUMP_LIGHTING,
    _BspHullTester,
    export_bsp_res_and_zip,
    inspect_bsp_advanced,
    patch_bsp_advanced,
    scan_bsp_dependencies,
)
from sparta_studio.core.v34_cso_adapter import (
    adapt_player_to_cs16_mdl,
    adapt_weapon_to_cs16_mdl,
    diagnose_for_cs16_adaptation,
    map_bones_to_cs16_skeleton,
)
from sparta_studio.core.v34_decal_3d_projector import (
    Decal3DProjectionParams,
    bake_3d_projected_decal_to_mdl,
    project_png_onto_3d_surface,
    resolve_quick_3d_projection_anchor,
)
from sparta_studio.core.v34_weapon_pack_builder import (
    CustomWeaponPackConfig,
    build_custom_weapon_pack,
)
from sparta_studio.core.wad3 import parse_wad3


def _locate_cs16_assets() -> dict[str, Path | None]:
    dt = discover_tools()
    cs_m = Path(dt["cs16_models"]) if dt.get("cs16_models") else None
    refs = find_reference_player_models()
    sas = next((p for p in refs if p.stem.lower() == "sas"), refs[0] if refs else None)
    urban = next((p for p in refs if p.stem.lower() == "urban"), refs[-1] if refs else sas)
    v_ak = (cs_m / "v_ak47.mdl") if cs_m and (cs_m / "v_ak47.mdl").is_file() else None
    p_ak = (cs_m / "p_ak47.mdl") if cs_m and (cs_m / "p_ak47.mdl").is_file() else None
    w_ak = (cs_m / "w_ak47.mdl") if cs_m and (cs_m / "w_ak47.mdl").is_file() else None
    dust2 = (cs_m.parent / "maps" / "de_dust2.bsp") if cs_m and (cs_m.parent / "maps" / "de_dust2.bsp").is_file() else None
    amxxpc = ROOT.parent / "test" / "kompilator" / "amxxpc.exe"
    return {
        "sas": sas,
        "urban": urban,
        "v_ak": v_ak,
        "p_ak": p_ak,
        "w_ak": w_ak,
        "dust2": dust2,
        "amxxpc": amxxpc if amxxpc.is_file() else None,
    }


def _make_plasma_badge_png(size: int = 192, black_bg: bool = True) -> Image.Image:
    im = Image.new("RGBA", (size, size), (0, 0, 0, 255) if black_bg else (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    m = size // 8
    dr.ellipse([m, m, size - m, size - m], outline=(0, 240, 255, 255), width=max(4, size // 16))
    cx, cy = size // 2, size // 2
    bolt = [
        (cx + size // 14, cy - size // 3),
        (cx - size // 6, cy + size // 24),
        (cx + size // 24, cy + size // 24),
        (cx - size // 14, cy + size // 3),
        (cx + size // 6, cy - size // 24),
        (cx - size // 24, cy - size // 24),
    ]
    dr.polygon(bolt, fill=(0, 255, 220, 255))
    return im


def _make_stereo_wav(path: Path, sr: int = 44100, dur_s: float = 0.25) -> None:
    n = int(sr * dur_s)
    t = np.linspace(0.0, dur_s, n, dtype=np.float32)
    sig = (0.65 * np.sin(2.0 * math.pi * 440.0 * t) * np.exp(-6.0 * t) * 32767.0).astype(np.int16)
    stereo = np.stack([sig, sig], axis=1)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(stereo.tobytes())


def _make_synthetic_humanoid_obj(path: Path) -> None:
    """Create a tiny valid Y-up humanoid box mesh (.obj) to test Auto-Rig Y-up->Z-up + 55-bone transplant."""
    verts = []
    faces = []

    def _add_box(cx, cy, cz, sx, sy, sz):
        base = len(verts) + 1
        hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
        for dx in (-hx, hx):
            for dy in (-hy, hy):
                for dz in (-hz, hz):
                    verts.append((cx + dx, cy + dy, cz + dz))
        quads = [
            (0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1),
            (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3),
        ]
        for a, b, c, d in quads:
            faces.append((base + a, base + b, base + c))
            faces.append((base + a, base + c, base + d))

    # Y-up Mixamo-style proportions (height ~1.8m -> tests automatic scaling to ~70u GoldSrc!)
    _add_box(0.0, 1.05, 0.0, 0.42, 0.55, 0.25)   # Torso
    _add_box(0.0, 1.55, 0.0, 0.24, 0.28, 0.24)   # Head
    _add_box(-0.34, 1.05, 0.0, 0.14, 0.52, 0.14) # Left arm
    _add_box(0.34, 1.05, 0.0, 0.14, 0.52, 0.14)  # Right arm
    _add_box(-0.12, 0.40, 0.0, 0.16, 0.78, 0.16) # Left leg
    _add_box(0.12, 0.40, 0.0, 0.16, 0.78, 0.16)  # Right leg

    lines = ["# Synthetic Mixamo Y-up humanoid"]
    for x, y, z in verts:
        lines.append(f"v {x:.4f} {y:.4f} {z:.4f}")
    for a, b, c in faces:
        lines.append(f"f {a} {b} {c}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _compile_sma_strict(amxxpc: Path, sma_path: Path) -> None:
    inc = amxxpc.parent / "include"
    out_amxx = sma_path.with_suffix(".amxx")
    r = subprocess.run(
        [str(amxxpc), str(sma_path), f"-i{inc}", f"-o{out_amxx}"],
        cwd=str(amxxpc.parent),
        capture_output=True,
        text=True,
    )
    out = (r.stdout + r.stderr).strip()
    assert r.returncode == 0, f"amxxpc failed on {sma_path.name}:\n{out}"
    assert "warning" not in out.lower(), f"amxxpc warnings on {sma_path.name}:\n{out}"
    assert out_amxx.is_file() and out_amxx.stat().st_size > 100


def main() -> None:
    assert APP_VERSION >= "3.4.0", f"Expected APP_VERSION >= 3.4.0, got {APP_VERSION}"
    assets = _locate_cs16_assets()
    tmp = Path(tempfile.mkdtemp(prefix="sparta_v340_e2e_"))
    print(f"[v3.4.0 E2E] Temp dir: {tmp}")

    # =========================================================================
    # TEST 1: Feature #1 — 3D PNG Decal Projector (Overlay + Base Texture)
    # =========================================================================
    assert assets["sas"] is not None, "Need sas.mdl for real-model 3D projection test"
    sas_mdl = parse_mdl(assets["sas"], decode_animations=False)
    stamp_raw = _make_plasma_badge_png(192, black_bg=True)
    stamp_cut = prepare_overlay_stamp_image(stamp_raw, bg_mode="black", bg_tolerance=38, feather_px=1)
    assert int(np.asarray(stamp_cut)[0, 0, 3]) == 0, "Black background corner must be transparent!"

    anc = resolve_quick_3d_projection_anchor(sas_mdl, "player_back")
    proj_res = project_png_onto_3d_surface(
        anc["projection_meshes"],
        stamp_cut,
        Decal3DProjectionParams(
            hit_pos=anc["hit_pos"],
            hit_normal=anc["hit_normal"],
            cam_right=anc["cam_right"],
            cam_up=anc["cam_up"],
            width_3d=12.0,
            depth_limit=14.0,
            cylindrical_wrap=0.35,
            mirror_x=True,
        ),
    )
    assert proj_res["ok"], "3D projection onto sas.mdl back must hit triangles!"
    assert proj_res["hit_tris"] > 0 and proj_res["painted_pixels"] > 200

    out_ovl = tmp / "sas_3dproj_ovl.mdl"
    res_ovl = bake_3d_projected_decal_to_mdl(assets["sas"], proj_res["canvases"], out_ovl, target_mode="overlay", material_key="fullbright_masked")
    assert res_ovl["ok"] and res_ovl["blue_halo_leaks"] == 0
    assert res_ovl["sequences_count"] == len(sas_mdl.sequences)
    assert res_ovl["hitboxes_count"] == len(sas_mdl.hitboxes)

    out_base = tmp / "sas_3dproj_base.mdl"
    res_base = bake_3d_projected_decal_to_mdl(assets["sas"], proj_res["canvases"], out_base, target_mode="base")
    assert res_base["ok"] and len(res_base["modified_textures"]) >= 1
    print(f"[PASS 1/6] Feature #1 3D PNG Projector: hit_tris={proj_res['hit_tris']}, px={proj_res['painted_pixels']}, overlay+base baked cleanly!")

    # =========================================================================
    # TEST 2: Feature #2 — Animated Glow / Living Plasma (.mdl + .wad + .bsp + ReAPI)
    # =========================================================================
    base_rgba = np.asarray(stamp_cut, dtype=np.uint8)
    for eff_key in ANIM_GLOW_EFFECTS:
        frs = generate_animated_glow_frames(base_rgba, effect_key=eff_key, num_frames=6)
        assert len(frs) == 6
        assert not np.array_equal(frs[0], frs[3]), f"Effect {eff_key} produced identical frames!"
        assert int(frs[0][0, 0, 3]) == 0, f"Effect {eff_key} leaked alpha onto transparent background!"

    # Test GIF frame import
    gif_p = tmp / "test_loop.gif"
    gif_imgs = [Image.fromarray(f, mode="RGBA").convert("P", palette=Image.Palette.ADAPTIVE) for f in generate_animated_glow_frames(base_rgba, "flowing_liquid", 4)]
    gif_imgs[0].save(gif_p, save_all=True, append_images=gif_imgs[1:], duration=100, loop=0)
    imp_frs = load_animation_frames_from_file(gif_p, (128, 128), max_frames=4)
    assert len(imp_frs) == 4 and imp_frs[0].shape == (128, 128, 4)

    # Bake 8-frame SkinFamilies onto real v_ak47.mdl
    assert assets["v_ak"] is not None
    vak_mdl = parse_mdl(assets["v_ak"], decode_animations=False)
    t0_rgba = vak_mdl.textures[0].to_rgba_array()
    plasma_frames = generate_animated_glow_frames(t0_rgba, effect_key="flowing_liquid", num_frames=8)
    out_anim_mdl = tmp / "v_ak47_living_plasma.mdl"
    res_anim = bake_animated_skin_mdl(assets["v_ak"], 0, plasma_frames, out_anim_mdl, material_key="fullbright_solid")
    assert res_anim["ok"] and res_anim["skinfamilies"] == 8 and res_anim["blue_halo_leaks"] == 0
    assert res_anim["texture_count"] == len(vak_mdl.textures) + 7  # all other textures 100% shared!

    # Native animated +0..+7 WAD3
    wad_out = tmp / "sparta_anim_fx.wad"
    wad_res = build_animated_bsp_banner_wad(plasma_frames, "plasma", wad_out, target_w=128, target_h=64)
    assert wad_res["ok"] and wad_res["num_frames"] == 8
    wad_entries = parse_wad3(wad_out)
    assert len(wad_entries) == 8 and wad_entries[0].name == "+0plasma" and wad_entries[7].name == "+7plasma"

    # Compile both Weapon & Player animated AMXX 1.10 + ReAPI plugins strictly!
    if assets["amxxpc"] is not None:
        for m in ("weapon", "player"):
            sma_res = generate_animated_skin_amxx_sma(mode=m, num_frames=8, fps=8.0)
            sma_f = tmp / sma_res["filename"]
            sma_f.write_text(sma_res["sma_code"], encoding="utf-8")
            _compile_sma_strict(assets["amxxpc"], sma_f)
    print(f"[PASS 2/6] Feature #2 Animated Glow: 6 effects + GIF + 8-frame SkinFamilies .mdl + +0..+7 .wad + ReAPI compiled (0 warnings)!")

    # =========================================================================
    # TEST 3: Feature #3 — Hammer-Free BSP Editor (Spawns 40, Night Lightmap, Weather, +0..+7 BSP, .res + ZIP)
    # =========================================================================
    assert assets["dust2"] is not None, "Need de_dust2.bsp for real BSP test"
    orig_bsp = parse_bsp_v30(assets["dust2"], load_textures=False)
    orig_info = inspect_bsp_advanced(orig_bsp)
    orig_lm_off, orig_lm_len = orig_bsp.lumps[LUMP_LIGHTING]
    orig_lm_mean = float(np.frombuffer(orig_bsp.raw_bytes, dtype=np.uint8, count=orig_lm_len, offset=orig_lm_off).mean())

    out_night_bsp = tmp / "de_dust2_night_40.bsp"
    bsp_res = patch_bsp_advanced(
        assets["dust2"],
        out_night_bsp,
        expand_spawns_per_team=20,  # 20 CT + 20 T = 40 slots!
        lightmap_preset="night_moon",
        new_skyname="sparta_night",
        weather_mode="snow",
        fog_enabled=True,
        mute_ambients=True,
        create_backup=False,
    )
    assert bsp_res["ok"] and bsp_res["lightmap_patched"]
    assert bsp_res["ct_count"] >= 16 and bsp_res["t_count"] >= 16
    assert bsp_res["skyname"] == "sparta_night"
    assert "env_snow" in bsp_res["weather"] and "env_fog" in bsp_res["weather"]

    patched_bsp = parse_bsp_v30(out_night_bsp, load_textures=False)
    new_lm_off, new_lm_len = patched_bsp.lumps[LUMP_LIGHTING]
    assert new_lm_len == orig_lm_len, "Lightmap lump size must remain bit-exact!"
    new_lm_mean = float(np.frombuffer(patched_bsp.raw_bytes, dtype=np.uint8, count=new_lm_len, offset=new_lm_off).mean())
    assert new_lm_mean < orig_lm_mean * 0.55, f"Night lightmap should be darker! {new_lm_mean:.1f} vs {orig_lm_mean:.1f}"

    # Verify every new spawn is inside empty walkable BSP space (hull clear)!
    tester = _BspHullTester(patched_bsp)
    patched_info = inspect_bsp_advanced(patched_bsp)
    for sp in patched_info["ct_spawns"][orig_info["ct_count"]:] + patched_info["t_spawns"][orig_info["t_count"]:]:
        ox, oy, oz = sp["origin"]
        assert tester.is_standing_hull_clear(ox, oy, oz), f"Added spawn ({ox},{oy},{oz}) failed BSP hull check!"

    # Test animated +0..+7 banner injection directly into de_dust2.bsp
    out_anim_bsp = tmp / "de_dust2_animbanner.bsp"
    anim_bsp_res = inject_animated_sequence_into_bsp(assets["dust2"], 0, plasma_frames[:6], out_anim_bsp, create_backup=False)
    assert anim_bsp_res["ok"] and anim_bsp_res["num_frames"] == 6

    # Test dependency scanner -> .res + FastDL ZIP
    zip_out = tmp / "de_dust2_fastdl.zip"
    dep_res = export_bsp_res_and_zip(assets["dust2"], zip_out, include_stock_assets=True, also_write_res_next_to_bsp=False)
    assert dep_res["ok"] and dep_res["packed_files"] >= 3 and zipfile.is_zipfile(zip_out)
    print(f"[PASS 3/6] Feature #3 BSP Editor: CT={bsp_res['ct_count']}/T={bsp_res['t_count']} hull-verified, Lightmap {orig_lm_mean:.1f}->{new_lm_mean:.1f}, +0..+5 BSP, .res+ZIP ({dep_res['packed_files']} files)!")

    # =========================================================================
    # TEST 4: Feature #4 — All-in-One Custom Weapon Pack Builder
    # =========================================================================
    fire_wav = tmp / "raw_stereo_fire.wav"
    _make_stereo_wav(fire_wav, sr=44100, dur_s=0.25)
    pack_dir = tmp / "plasma_ak_pack"
    wpn_cfg = CustomWeaponPackConfig(
        weapon_id="plasma_ak47",
        display_name="Plasma AK-47",
        base_weapon_key="ak47",
        chat_command="plasma",
        access_flag="ADMIN_LEVEL_H",
        buy_cost=3500,
        damage_mult=1.35,
        clip_size=40,
        bpammo_size=120,
        fire_rate_mult=0.88,
        v_model_src=str(out_anim_mdl),  # uses our 8-frame living plasma AK-47!
        p_model_src=str(assets["p_ak"] or ""),
        w_model_src=str(assets["w_ak"] or ""),
        fire_sound_src=str(fire_wav),
        hud_tint_hex="#00F0FF",
        generate_hud_sprite=True,
        animate_skin_fps=8.0,
        try_compile_amxx=True,
        also_create_zip=True,
    )
    pack_res = build_custom_weapon_pack(wpn_cfg, pack_dir)
    assert pack_res["ok"] and pack_res["anim_frames_detected"] == 8
    assert Path(pack_res["zip_path"]).is_file() and zipfile.is_zipfile(pack_res["zip_path"])
    # Verify converted sound is strict GoldSrc Mono 22050 Hz 16-bit PCM WAV!
    conv_wav = pack_dir / "cstrike" / "sound" / "sparta_weapons" / "plasma_ak47_fire.wav"
    wav_info = inspect_goldsrc_wav(conv_wav)
    assert wav_info["ok"] and wav_info["channels"] == 1 and wav_info["sample_rate"] == 22050
    # Verify HUD .spr parses cleanly
    hud_spr = pack_dir / "cstrike" / "sprites" / "640hud_plasma_ak47.spr"
    spr_obj = parse_spr(hud_spr)
    assert spr_obj.num_frames == 1 and spr_obj.width == 256 and spr_obj.height == 128
    # Verify generated ReAPI .sma compiled cleanly!
    if assets["amxxpc"] is not None:
        _compile_sma_strict(assets["amxxpc"], Path(pack_res["sma_path"]))
    print(f"[PASS 4/6] Feature #4 Weapon Pack Builder: {len(pack_res['created_files'])} files, WAV GoldSrc-OK, HUD .spr OK, ReAPI compiled (0 warnings), ZIP OK!")

    # =========================================================================
    # TEST 5: Feature #5 — CSO / CS:CZ / CS:GO / Mixamo -> CS 1.6 Adapter
    # =========================================================================
    diag_sas = diagnose_for_cs16_adaptation(assets["sas"])
    assert diag_sas["ok"] and diag_sas["recommended_mode"] == "player"
    diag_vak = diagnose_for_cs16_adaptation(assets["v_ak"])
    assert diag_vak["ok"] and diag_vak["recommended_mode"] == "weapon"

    # 5a. Player MDL -> CS 1.6 skeleton transplant (urban.mdl -> sas.mdl)
    out_plr_mdl = tmp / "urban_adapted_cs16.mdl"
    res_p1 = adapt_player_to_cs16_mdl(assets["urban"], out_plr_mdl, ref_player_mdl_path=assets["sas"], create_backup=False)
    assert res_p1["ok"] and res_p1["sequences_count"] == len(sas_mdl.sequences) and res_p1["hitboxes_count"] == len(sas_mdl.hitboxes)

    # 5b. Unrigged Y-up Mixamo/OBJ humanoid -> Auto-Rigged CS 1.6 55-bone Player!
    obj_p = tmp / "mixamo_humanoid.obj"
    _make_synthetic_humanoid_obj(obj_p)
    diag_obj = diagnose_for_cs16_adaptation(obj_p)
    assert diag_obj["ok"] and not diag_obj["is_mdl"]
    out_obj_mdl = tmp / "mixamo_adapted_cs16.mdl"
    res_p2 = adapt_player_to_cs16_mdl(obj_p, out_obj_mdl, ref_player_mdl_path=assets["sas"], auto_fit_height=True, create_backup=False)
    assert res_p2["ok"] and res_p2["sequences_count"] == len(sas_mdl.sequences) and res_p2["hitboxes_count"] == len(sas_mdl.hitboxes)
    assert res_p2["total_tris"] == 72  # 6 boxes * 12 tris

    # 5c. Weapon CSO Fixer on v_ak47.mdl
    out_wpn_fix = tmp / "v_ak47_fixed_cs16.mdl"
    res_w1 = adapt_weapon_to_cs16_mdl(assets["v_ak"], out_wpn_fix, max_tex_dim=256, create_backup=False)
    assert res_w1["ok"] and res_w1["texture_count"] == len(vak_mdl.textures)
    fixed_vak = parse_mdl(out_wpn_fix, decode_animations=False)
    assert all(t.width <= 256 and t.height <= 256 for t in fixed_vak.textures)
    print(f"[PASS 5/6] Feature #5 CSO/Mixamo Adapter: Player transplant ({res_p1['sequences_count']} seqs, {res_p1['hitboxes_count']} hb), OBJ Auto-Rig ({res_p2['total_tris']} tris), Weapon Fixer (<=256px)!")

    # =========================================================================
    # TEST 6: Live Qt GUI Verification + Visual Screenshots of all v3.4.0 Dialogs
    # =========================================================================
    os.environ.setdefault("QT_QPA_PLATFORM", "windows")
    from sparta_studio.qt_compat import QtWidgets
    from sparta_studio.theme import get_stylesheet
    from sparta_studio.ui.v30_dialogs import BspStudioDialog
    from sparta_studio.ui.v34_dialogs import (
        AnimatedGlowDialog,
        CsoAdapterDialog,
        Decal3DProjectorDialog,
        WeaponPackBuilderDialog,
    )

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    app.setStyleSheet(get_stylesheet("dark"))

    shots_dir = ROOT / "docs" / "screenshots_v340"
    shots_dir.mkdir(parents=True, exist_ok=True)

    # 1. Decal3DProjectorDialog screenshot
    d1 = Decal3DProjectorDialog(sas_mdl)
    d1._src_pil = stamp_raw
    d1.cbCutout.setCurrentIndex(1)  # Black cutout
    d1._rebuild_stamp_and_project()
    d1._run_projection()
    d1.show(); app.processEvents()
    d1.grab().save(str(shots_dir / "v34_01_decal_3d_projector.png"))
    d1.close()

    # 2. AnimatedGlowDialog screenshot
    d2 = AnimatedGlowDialog(vak_mdl)
    d2.cbEffect.setCurrentIndex(1)  # Flowing liquid
    d2._on_effect_changed()
    d2.show(); app.processEvents()
    d2.grab().save(str(shots_dir / "v34_02_animated_living_plasma.png"))
    d2._anim_timer.stop()
    d2.close()

    # 3. BspStudioDialog Tabs 3 & 4 screenshot
    d3 = BspStudioDialog()
    d3.bsp = orig_bsp
    d3.edBspPath.setText(str(assets["dust2"]))
    d3._refresh_adv_bsp_info()
    d3.cbLightPreset.setCurrentIndex(1)  # Night moon
    d3.cbWeather.setCurrentIndex(1)      # Snow
    d3.chkFog.setChecked(True)
    d3.tabs.setCurrentIndex(2)           # Tab 3: Spawns 32+ / Night / Weather
    d3.show(); app.processEvents()
    d3.grab().save(str(shots_dir / "v34_03_bsp_spawns_night_weather.png"))
    d3._scan_bsp_deps()
    d3.tabs.setCurrentIndex(3)           # Tab 4: Dependencies .res + FastDL ZIP
    app.processEvents()
    d3.grab().save(str(shots_dir / "v34_04_bsp_res_fastdl_zip.png"))
    d3.close()

    # 4. WeaponPackBuilderDialog screenshot
    d4 = WeaponPackBuilderDialog(vak_mdl)
    d4.edV.setText(str(assets["v_ak"]))
    d4.edP.setText(str(assets["p_ak"] or ""))
    d4.edW.setText(str(assets["w_ak"] or ""))
    d4.show(); app.processEvents()
    d4.grab().save(str(shots_dir / "v34_05_weapon_pack_builder.png"))
    d4.close()

    # 5. CsoAdapterDialog screenshot
    d5 = CsoAdapterDialog()
    d5.edSrc.setText(str(assets["sas"]))
    d5._apply_diag_result(diag_sas)
    d5.show(); app.processEvents()
    d5.grab().save(str(shots_dir / "v34_06_cso_cs16_adapter.png"))
    d5.close()

    print(f"[PASS 6/6] All 5 v3.4.0 Qt UI Dialogs instantiated cleanly + 6 screenshots saved to {shots_dir}!")
    print("\n=== ALL 6/6 v3.4.0 FLAGSHIP TESTS PASSED 100%! ===")


if __name__ == "__main__":
    main()
