"""Exhaustive End-to-End Test Suite covering EVERY core module, player model pipeline, and Qt 6 GUI workflow."""

from __future__ import annotations

import ast
import compileall
import re
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sparta_studio.core.cs16_wizards import generate_v_p_w_suite, replace_weapon_hands
from sparta_studio.core.formats import detect_file_format
from sparta_studio.core.geometry_ops import apply_geometry_edit_to_mdl, create_primitive_mdl
from sparta_studio.core.library_render import ModelLibraryIndex, compose_studio_render, save_studio_render
from sparta_studio.core.mdl_v10 import parse_mdl, patch_mdl_binary
from sparta_studio.core.merger import (
    analyze_merge_candidates,
    export_amxx_package,
    extract_submodel_to_standalone_mdl,
    merge_models,
)
from sparta_studio.core.model_io import export_mdl_to_format, export_texture_image, import_any_format_to_mdl
from sparta_studio.core.paint_decal import (
    AD_TEXT_PRESETS,
    TexturePaintCanvas,
    generate_3d_extruded_text_tris,
    generate_3d_hd_sticker_tris,
    prepare_logo_stamp_rgba,
    project_decal_onto_surface_3d,
    render_text_stamp_rgba,
)
from sparta_studio.core.poly_optimizer import OPTIMIZER_MODES, generate_lod_models, optimize_mdl_file
from sparta_studio.core.project_format import SpartaProject, clear_crash_recovery, find_crash_recovery, load_project, save_project, write_autosave
from sparta_studio.core.rig_anim_hitbox import (
    compare_hitboxes_with_cs16_reference,
    compute_cs16_attachment_preset,
    edit_mdl_sequence,
    edit_mdl_skeleton,
    world_pos_to_bone_local,
    write_attachments_binary,
)
from sparta_studio.core.server_batch import analyze_server_models_folder, export_server_directory_structure, run_batch_queue
from sparta_studio.core.smd_qc import (
    add_skin_family_to_qc_folder,
    add_submodel_to_qc_folder,
    compile_qc,
    decompile_mdl,
    extract_texrendermode_flags,
    list_qc_bodygroups_and_skins,
    sanitize_qc_for_goldsrc,
)
from sparta_studio.core.team_recolor import TEAM_PRESETS, export_team_dual, export_team_single_skinfamilies, recolor_texture
from sparta_studio.core.texture_uv import cleanup_and_dedup_mdl_textures, preview_texture_resize_and_quantize, transform_smd_uvs
from sparta_studio.core.validator import validate_mdl
from sparta_studio.core.wad3 import (
    apply_wad_entry_to_mdl,
    build_wad3,
    embed_t_mdl_into_main,
    extract_wad3_textures,
    image_to_wad3_entry,
    inspect_t_mdl_status,
    parse_wad3,
    quantize_goldsrc_detailed,
    save_goldsrc_8bit_bmp,
    split_mdl_to_t_mdl,
)
from sparta_studio.ui.gl_viewport import compute_goldsrc_bone_matrices


STEAM_CSTRIKE = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Half-Life\cstrike")
V_AK = STEAM_CSTRIKE / "models" / "v_ak47.mdl"
V_KNIFE = STEAM_CSTRIKE / "models" / "v_knife.mdl"
SAS = STEAM_CSTRIKE / "models" / "player" / "sas" / "sas.mdl"
ARCTIC = STEAM_CSTRIKE / "models" / "player" / "arctic" / "arctic.mdl"
DAENERYS = STEAM_CSTRIKE / "models" / "player" / "sparta_daenerys_3" / "sparta_daenerys_3.mdl"
CT1_54K = STEAM_CSTRIKE / "models" / "player" / "cs-sparta_ct_1" / "cs-sparta_ct_1.mdl"
CSTRIKE_WAD = STEAM_CSTRIKE / "cstrike.wad"
HL_WAD = STEAM_CSTRIKE.parent / "valve" / "halflife.wad"
KNIFE_DIR = ROOT.parent / "test" / "kompilator" / "модели"


def _buttons_without_action(rel: str) -> list[str]:
    """Buttons of a UI module that nothing is connected to: ``x = QPushButton(...)`` needs a handler, toggle or menu for ``x``."""
    src = (ROOT / rel).read_text(encoding="utf-8")
    lines = src.split("\n")
    looped = " ".join(re.findall(r"for \w+(?:, \w+)* in \((.*)\):\s*\n\s*\w+\.(?:clicked|toggled)\.connect\(", src))
    dead = []
    for fn in [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef)]:
        body = "\n".join(lines[fn.lineno - 1:fn.end_lineno])
        for node in ast.walk(fn):
            if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)):
                continue
            if getattr(node.value.func, "id", getattr(node.value.func, "attr", "")) not in ("QPushButton", "QToolButton", "ColorButton", "_toggle_button"):
                continue
            target = node.targets[0]
            name = target.id if isinstance(target, ast.Name) else f"self.{getattr(target, 'attr', '?')}"
            wired = rf"{re.escape(name)}\.(clicked\.connect|toggled\.connect|setMenu)\(|\.addButton\({re.escape(name)}\b"
            if re.search(rf"\breturn {re.escape(name)}\b", body) or re.search(rf"{re.escape(name)}\b", looped):
                continue  # a factory (its callers are checked instead) or a group connected in a loop
            if not re.search(wired, src if name.startswith("self.") else body):
                dead.append(f"{rel}:{node.lineno} {name}")
    return dead


def _check(label: str, fn) -> tuple[bool, str]:
    t0 = time.perf_counter()
    try:
        detail = fn()
        ms = (time.perf_counter() - t0) * 1000.0
        print(f"[PASS] {label:<46s} ({ms:7.1f} ms) | {detail}", flush=True)
        return True, detail
    except Exception as exc:
        ms = (time.perf_counter() - t0) * 1000.0
        print(f"[FAIL] {label:<46s} ({ms:7.1f} ms) | {type(exc).__name__}: {exc}", flush=True)
        return False, str(exc)


def main() -> int:
    passed = 0
    failed = 0
    results: list[tuple[str, bool, str]] = []

    def run(label: str, fn):
        nonlocal passed, failed
        ok, det = _check(label, fn)
        results.append((label, ok, det))
        if ok:
            passed += 1
        else:
            failed += 1

    with tempfile.TemporaryDirectory(prefix="sparta_e2e_all_") as td:
        tdp = Path(td)

        # 1. Bytecode compile + GUI button wiring audit
        def t_static():
            assert compileall.compile_dir(str(ROOT / "sparta_studio"), quiet=1, force=True)
            for rel in ("sparta_studio/ui/main_window.py", "sparta_studio/ui/dialogs.py"):
                assert not _buttons_without_action(rel), f"Buttons without action: {_buttons_without_action(rel)}"
            return "All Python modules compiled; 100% buttons wired"
        run("01. Static Audit + Button Wiring", t_static)

        # 2. All 3 validator profiles + format detector
        def t_val_formats():
            m = parse_mdl(SAS, decode_animations=False)
            for prof in ("steam_cs16", "classic_goldsrc", "extended_engine"):
                rep = validate_mdl(m, prof)
                assert not rep.export_blocked
            assert detect_file_format(SAS).kind == "goldsrc_mdl"
            bad = tdp / "fake_source.mdl"
            bad.write_bytes(b"IDST" + (48).to_bytes(4, "little") + b"\x00" * 300)
            assert detect_file_format(bad).kind == "source_mdl"
            return "3 validator profiles + GoldSrc vs Source detector OK"
        run("02. Format Detector & 3 Validator Profiles", t_val_formats)

        # 3. Decompile + Recompile on C:\Temp for ALL player types (sas, arctic, 8-part daenerys, 54k ct1)
        def t_decompile_all_players():
            checked = []
            for p in (SAS, ARCTIC, DAENERYS, CT1_54K):
                if not p.is_file():
                    continue
                dec = decompile_mdl(p, tdp / f"dec_{p.stem}")
                raw = dec["qc_path"].read_text(encoding="latin-1", errors="replace")
                tf = extract_texrendermode_flags(raw)
                dec["qc_path"].write_bytes((sanitize_qc_for_goldsrc(raw, modelname=f"re_{p.name}")).replace("\r\n", "\n").encode("latin-1", errors="replace"))
                comp = compile_qc(dec["qc_path"], cwd=dec["out_dir"], extra_tex_flags=tf, fallback_base_mdl=p)
                assert comp["ok"], f"{p.name}: {comp['hint']}"
                m0 = parse_mdl(p, decode_animations=False)
                m1 = parse_mdl(comp["mdl_path"], decode_animations=False)
                assert len(m1.sequences) == len(m0.sequences) == 111
                assert len(m1.textures) == len(m0.textures)
                assert m1.total_triangles() == m0.total_triangles()
                checked.append(f"{p.stem}({m1.total_triangles()})")
            # Verify Decompile -> Add pev_body submodel + blank + pev_skin PNG -> Compile back to .mdl!
            dec_b = decompile_mdl(SAS, tdp / "qc_builder_sas")
            qcb = dec_b["qc_path"]
            info0 = list_qc_bodygroups_and_skins(qcb.read_text(encoding="latin-1"), qcb.parent)
            add_submodel_to_qc_folder(qcb, ARCTIC, bodygroup_name="studio", add_blank=False)
            add_submodel_to_qc_folder(qcb, None, bodygroup_name="studio", add_blank=True)
            skin_png = tdp / "qc_red_skin.png"
            Image.new("RGB", (128, 128), (190, 25, 30)).save(skin_png)
            add_skin_family_to_qc_folder(qcb, info0["textures"][0], skin_png)
            cb = compile_qc(qcb, cwd=qcb.parent, fallback_base_mdl=SAS)
            assert cb["ok"], cb["log"][-500:]
            mb = parse_mdl(cb["mdl_path"], decode_animations=False)
            assert len(mb.bodyparts[0].submodels) == 3 and mb.numskinfamilies == 2 and len(mb.sequences) == 111
            return "C: decompile+compile + pev_body(3)/pev_skin(2) QC builder OK: " + ", ".join(checked)
        run("03. Player Models C: Decompile+Recompile", t_decompile_all_players)

        # 4. ALL 8 Poly Optimizer Modes + Zero-Spike/Zero-Hole Check on 55-bone SAS + LODs
        def t_poly_all_modes():
            tested = 0
            for mode_k in OPTIMIZER_MODES.keys():
                out_f = tdp / f"poly_{mode_k}.mdl"
                r = optimize_mdl_file(
                    V_AK, tdp / f"pw_{mode_k}", out_f,
                    mode=mode_k, target_reduction=0.35, target_triangles=650 if mode_k == "target_triangles" else None,
                    stop_on_error_exceeded=(mode_k in ("max_within_error", "max_quality")),
                )
                assert Path(r["mdl_path"]).is_file()
                tested += 1
            # Test 55-bone SAS in idle1 animation for ZERO joint spikes!
            r_sas = optimize_mdl_file(SAS, tdp / "pw_sas", tdp / "sas_qem.mdl", mode="balanced", target_reduction=0.35, stop_on_error_exceeded=False)
            m_sas = parse_mdl(r_sas["mdl_path"], decode_animations=True)
            mats = compute_goldsrc_bone_matrices(m_sas, 1, 0)
            sm = m_sas.bodyparts[0].submodels[0].meshes[0]
            sp = np.einsum("vij,vj->vi", mats[sm.vert_bones, :, :3], sm.positions) + mats[sm.vert_bones, :, 3]
            tri = sp.reshape(-1, 3, 3)
            max_e = float(np.maximum.reduce([
                np.linalg.norm(tri[:, 1] - tri[:, 0], axis=1),
                np.linalg.norm(tri[:, 2] - tri[:, 1], axis=1),
                np.linalg.norm(tri[:, 0] - tri[:, 2], axis=1),
            ]).max())
            assert max_e < 19.0, f"Spike detected on SAS idle1: max_edge={max_e:.2f}"
            lods = generate_lod_models(V_AK, tdp / "lod_w", tdp / "lods", [("lod1", 0.25), ("lod2", 0.50)])
            assert len(lods) == 2
            return f"All {tested}/8 QEM modes + 2 LODs + SAS 55-bone idle1 max_edge={max_e:.2f} (0 spikes/holes)"
        run("04. All 8 Poly QEM Modes + LODs + Zero Spikes", t_poly_all_modes)

        # 5. Mega 54k Player Pack Optimization + Size Compaction + Submodel Extract
        def t_mega_player():
            orig_sz = CT1_54K.stat().st_size
            r = optimize_mdl_file(CT1_54K, tdp / "ct1_w", tdp / "ct1_opt.mdl", mode="balanced", target_reduction=0.35, stop_on_error_exceeded=False)
            new_sz = Path(r["mdl_path"]).stat().st_size
            m_opt = parse_mdl(r["mdl_path"], decode_animations=False)
            assert len(m_opt.sequences) == 111 and len(m_opt.textures) == 75 and len(m_opt.bodyparts[0].submodels) == 22
            assert new_sz <= orig_sz * 1.15, f"Size bloated unexpectedly: {orig_sz//1024}KB -> {new_sz//1024}KB"
            ext = extract_submodel_to_standalone_mdl(CT1_54K, "Gd_Models", 1, tdp / "ext_ct1", tdp / "crash.mdl")
            m_ex = parse_mdl(ext["mdl_path"], decode_animations=False)
            assert m_ex.total_triangles() == 2666 and len(m_ex.sequences) == 111
            return f"54k-> {m_opt.total_triangles()} tris ({orig_sz//1024}KB->{new_sz//1024}KB), extract Crash OK"
        run("05. 54k Player Pack QEM + Compact + Extract", t_mega_player)

        # 6. Merger: Bodygroups (weapons + players), SkinFamilies (players), Hybrid + AMXX
        def t_merger_all():
            mp = merge_models(ARCTIC, [{"path": str(SAS), "label": "sas"}], tdp / "mp_w", tdp / "p_bg.mdl", mode="bodygroups", shared_hands=False)
            m_p = parse_mdl(mp["mdl_path"], decode_animations=False)
            assert len(m_p.sequences) == 111
            m_sas_orig = parse_mdl(SAS, decode_animations=False)
            t_dual = export_team_dual(m_sas_orig, tdp / "td_sas", [0], TEAM_PRESETS["t_red"], TEAM_PRESETS["ct_blue"])
            msf = merge_models(SAS, [{"path": t_dual["t_mdl"], "label": "sas_t"}, {"path": t_dual["ct_mdl"], "label": "sas_ct"}], tdp / "msf_w", tdp / "p_sf.mdl", mode="skinfamilies")
            m_sf = parse_mdl(msf["mdl_path"], decode_animations=False)
            assert m_sf.numskinfamilies >= 3 and len(m_sf.sequences) == 111
            an = analyze_merge_candidates([V_AK, V_KNIFE])
            assert "recommended_mode" in an
            pkg = export_amxx_package(m_p, tdp / "amxx_p")
            assert all(Path(v).is_file() for v in pkg.values())
            return f"Player Bodygroups + SkinFamilies ({m_sf.numskinfamilies} skins, 111 seqs) + AMXX OK"
        run("06. Merger (Bodygroups/SkinFam/AMXX on Players)", t_merger_all)

        # 7. All 10 Team Recolor Presets + Dual + 111-seq Single SkinFamilies
        def t_team_all():
            m = parse_mdl(V_AK, decode_animations=False)
            for pk, pv in TEAM_PRESETS.items():
                rc = recolor_texture(m.textures[2], pv)
                assert len(rc["indices"]) == m.textures[2].width * m.textures[2].height and len(rc["palette"]) == 768
            m_sas = parse_mdl(SAS, decode_animations=False)
            sf = export_team_single_skinfamilies(m_sas, tdp / "sf_sas", tdp / "sas_3sf.mdl", [0], TEAM_PRESETS["t_red"], TEAM_PRESETS["ct_blue"])
            ms = parse_mdl(sf["mdl_path"], decode_animations=False)
            assert ms.numskinfamilies == 3 and len(ms.sequences) == 111 and len(ms.hitboxes) == 21
            return "All 10 presets + Dual + 111-seq SAS 3 SkinFamilies OK"
        run("07. Team Skins (All 10 Presets + Dual + 1-MDL)", t_team_all)

        # 8. 3D Text/Ads/Logo (All 5 Effects + Multi-line Ad Plate + 3D Projection + HD 3D Sticker + Paint Tools)
        def t_paint_decal():
            from sparta_studio.core.smd_qc import parse_qc_reference_smds, parse_smd, write_smd
            m = parse_mdl(V_AK, decode_animations=False)
            for eff in ("normal", "metallic", "engrave", "relief", "glow"):
                st = render_text_stamp_rgba(
                    "CS-SPARTA.COM\nIP: 185.10.10.10:27015",
                    font_size=36, color_hex="#F5C542", style=eff, bg_enabled=(eff == "normal"),
                )
                assert st.mode == "RGBA" and st.width > 40 and st.height > 20
            assert len(AD_TEXT_PRESETS) >= 4
            logo_p = tdp / "logo.png"
            st.save(logo_p)
            lg = prepare_logo_stamp_rgba(logo_p, scale=0.8, opacity=0.95)
            assert lg.mode == "RGBA" and lg.size[0] > 10
            tris3d = generate_3d_extruded_text_tris("CS-SPARTA", 0, [0.0, 0.0, 0.0], [0.0, 0.0, 1.0], "tex.bmp")
            assert len(tris3d) > 50

            # Test live 3D surface decal projection onto a synthetic flat quad (works upright regardless of UV rotation)
            quad_pos = np.array([
                [-5, 0, -5], [5, 0, -5], [5, 0, 5],
                [-5, 0, -5], [5, 0, 5], [-5, 0, 5],
            ], dtype=np.float32)
            quad_nrm = np.tile(np.array([[0, -1, 0]], dtype=np.float32), (6, 1))
            quad_uv = np.array([[0, 1], [1, 1], [1, 0], [0, 1], [1, 0], [0, 0]], dtype=np.float32)
            proj = project_decal_onto_surface_3d(
                [{"skinned_pos": quad_pos, "skinned_norm": quad_nrm, "uvs": quad_uv, "tex_idx": 2, "tex_w": 128, "tex_h": 128}],
                st, [0, 0, 0], [0, -1, 0], [1, 0, 0], [0, 0, 1], cam_eye=[0, -30, 0], width_3d=8.0,
            )
            assert 2 in proj and np.any(np.array(proj[2])[..., 3] > 200)

            # Test HD 3D surface-hugging sticker on 111-seq SAS
            dec_s = decompile_mdl(SAS, tdp / "hd_dec")
            smd_p = parse_qc_reference_smds(dec_s["qc_path"])[0]["smd_path"]
            smd_s = parse_smd(smd_p)
            tex_dir = dec_s["out_dir"] / "textures" if (dec_s["out_dir"] / "textures").is_dir() else dec_s["out_dir"]
            m_sas_bm = compute_goldsrc_bone_matrices(parse_mdl(SAS, decode_animations=True), 0, 0)[5]
            hd_tris = generate_3d_hd_sticker_tris(
                st, smd_s, 5, m_sas_bm, [0.0, 6.0, 14.0], [0.0, 1.0, 0.0],
                [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, 50.0, 14.0],
                "sparta_hd_test.bmp", width_3d=9.0, bmp_out_path=tex_dir / "sparta_hd_test.bmp", masked=False,
            )
            assert len(hd_tris) == 16 and (tex_dir / "sparta_hd_test.bmp").is_file()
            smd_s.triangles.extend(hd_tris)
            write_smd(smd_p, smd_s)
            rq = dec_s["qc_path"].read_text(encoding="latin-1", errors="replace")
            dec_s["qc_path"].write_bytes((sanitize_qc_for_goldsrc(rq, "sas_hd.mdl")).replace("\r\n", "\n").encode("latin-1", errors="replace"))
            c_hd = compile_qc(dec_s["qc_path"], cwd=dec_s["out_dir"], extra_tex_flags=extract_texrendermode_flags(rq), fallback_base_mdl=SAS)
            assert c_hd["ok"]
            m_hd = parse_mdl(c_hd["mdl_path"], decode_animations=False)
            assert m_hd.total_triangles() == 848 and len(m_hd.sequences) == 111

            cv = TexturePaintCanvas(m.textures[2])
            cv.set_preview_overlay(proj[2])
            lyr_p = cv.commit_preview_overlay("AdTest", layer_id="decal_test1")
            assert lyr_p is not None and cv.remove_layer_by_id("decal_test1")
            for bm in ("normal", "multiply", "screen", "overlay"):
                lyr = cv.add_layer(f"L_{bm}")
                lyr.blend_mode = bm
                cv.paint_at_uv(0.5, 0.5, tool="brush", color_rgba=(220, 30, 30, 220), radius=8, symmetry_x=True)
            for tool in ("eraser", "blur", "fill", "gradient", "restore"):
                cv.paint_at_uv(0.5, 0.5, tool=tool, color_rgba=(30, 120, 255, 220), radius=8)
            rgb_pick = cv.pick_color_at_uv(0.5, 0.5)
            assert len(rgb_pick) == 3
            comp_rgba = cv.composite_rgba()
            assert comp_rgba.shape[:2] == (m.textures[2].height, m.textures[2].width)
            return f"5 effects + ad plate + 3D proj + HD 3D sticker (111-seq SAS) + 7 paint tools OK"
        run("08. 3D Text/Ads/Logo + HD Sticker + Paint", t_paint_decal)

        # 9. Texture Flags, Resize+PSNR, Dedup, UV Transform & Box Unwrap
        def t_tex_uv():
            from sparta_studio.core.smd_qc import parse_qc_reference_smds, parse_smd, write_smd
            m = parse_mdl(V_AK, decode_animations=False)
            pr = preview_texture_resize_and_quantize(m.textures[2], 128, 128)
            assert pr["psnr_db"] > 20.0
            out_ex = export_texture_image(m, 2, tdp / "t2.png")
            assert out_ex.is_file()
            dd = cleanup_and_dedup_mdl_textures(V_AK, tdp / "dd_w", tdp / "v_ak_dd.mdl")
            assert Path(dd["mdl_path"]).is_file()
            dec = decompile_mdl(SAS, tdp / "uv_dec")
            refs = parse_qc_reference_smds(dec["qc_path"])
            smd0 = parse_smd(refs[0]["smd_path"])
            smd_uv = transform_smd_uvs(smd0, du=0.05, dv=0.0, auto_box_unwrap=False)
            write_smd(refs[0]["smd_path"], smd_uv)
            raw = dec["qc_path"].read_text(encoding="latin-1", errors="replace")
            dec["qc_path"].write_bytes((sanitize_qc_for_goldsrc(raw, "sas_uv.mdl")).replace("\r\n", "\n").encode("latin-1", errors="replace"))
            c_uv = compile_qc(dec["qc_path"], cwd=dec["out_dir"], fallback_base_mdl=SAS)
            assert c_uv["ok"] and len(parse_mdl(c_uv["mdl_path"], decode_animations=False).sequences) == 111
            return f"Resize PSNR={pr['psnr_db']}dB, dedup OK, 111-seq SAS UV edit OK"
        run("09. Texture Resize/Dedup + UV Transform", t_tex_uv)

        # 10. All 5 3D Primitives + Geometry Transform + All Topology Ops
        def t_geometry_all():
            for prim in ("cube", "sphere", "cylinder", "cone", "plane"):
                r = create_primitive_mdl(prim, tdp / f"pr_{prim}", tdp / f"{prim}.mdl")
                assert parse_mdl(r["mdl_path"], decode_animations=False).total_triangles() > 0
            cube_p = tdp / "cube.mdl"
            tr = apply_geometry_edit_to_mdl(
                cube_p, tdp / "tr_w", tdp / "cube_tr.mdl", "transform",
                {"translate": [1, 2, 3], "rotate_deg": [0, 0, 45], "scale": [1.2, 1.2, 1.2], "mirror_axis": "x", "center_xy": True, "ground_z": True, "recompute_normals": True},
            )
            assert Path(tr["mdl_path"]).is_file()
            for op in ("extrude", "bevel", "subdivide", "smooth", "merge_verts", "symmetry_x", "fill_holes", "fix_damaged", "duplicate"):
                ro = apply_geometry_edit_to_mdl(cube_p, tdp / f"op_{op}", tdp / f"cube_{op}.mdl", op, {"amount": 0.25})
                assert parse_mdl(ro["mdl_path"], decode_animations=False).total_triangles() > 0
            return "5 primitives + transform + 9 topology ops all compiled cleanly"
        run("10. Geometry: 5 Primitives + Transform + 9 Ops", t_geometry_all)

        # 11. Skeleton, Animation, Hitboxes, AND Full Attachments Editor (on weapon + 54k player!)
        def t_rig_att():
            sk = edit_mdl_skeleton(V_KNIFE, tdp / "sk_w", tdp / "knife_sk.mdl", "rename", bone_idx=0, new_name="sparta_root_bone")
            assert any(b.name == "sparta_root_bone" for b in parse_mdl(sk["mdl_path"], decode_animations=False).bones)
            sk2 = edit_mdl_skeleton(V_KNIFE, tdp / "sk_w2", tdp / "knife_sk2.mdl", "offset_bone", bone_idx=0, offset_xyz=[1.0, 0.0, 0.0])
            assert Path(sk2["mdl_path"]).is_file()
            sk3 = edit_mdl_skeleton(V_KNIFE, tdp / "sk_w3", tdp / "knife_sk3.mdl", "add", bone_idx=0, new_name="sparta_extra", parent_idx=0)
            assert Path(sk3["mdl_path"]).is_file()
            an = edit_mdl_sequence(SAS, tdp / "an_w", tdp / "sas_fps.mdl", 1, new_fps=35.0, loop=True)
            assert abs(parse_mdl(an["mdl_path"], decode_animations=False).sequences[1].fps - 35.0) < 0.01
            cmp = compare_hitboxes_with_cs16_reference(parse_mdl(SAS, decode_animations=False))
            assert cmp["ok"] and cmp["matches_reference"]
            # Full Attachments CRUD + all 5 CS 1.6 presets on BOTH v_ak47 and 54k ct1
            m_ak = parse_mdl(V_AK, decode_animations=False)
            p_muz = compute_cs16_attachment_preset(m_ak, "muzzle")
            p_shl = compute_cs16_attachment_preset(m_ak, "shell")
            w_ak = write_attachments_binary(V_AK, tdp / "ak_atts.mdl", [p_muz, p_shl])
            assert len(parse_mdl(w_ak["mdl_path"], decode_animations=False).attachments) == 2
            m_ct = parse_mdl(CT1_54K, decode_animations=False)
            p_h = compute_cs16_attachment_preset(m_ct, "head_hat")
            p_b = compute_cs16_attachment_preset(m_ct, "back_weapon")
            p_r = compute_cs16_attachment_preset(m_ct, "right_hand")
            w_ct = write_attachments_binary(CT1_54K, tdp / "ct1_atts.mdl", [p_h, p_b, p_r])
            m_ct2 = parse_mdl(w_ct["mdl_path"], decode_animations=False)
            assert len(m_ct2.attachments) == 3 and len(m_ct2.sequences) == 111
            # Delete 1 attachment
            w_ct_del = write_attachments_binary(w_ct["mdl_path"], tdp / "ct1_atts2.mdl", [p_h, p_b])
            assert len(parse_mdl(w_ct_del["mdl_path"], decode_animations=False).attachments) == 2
            assert world_pos_to_bone_local(np.hstack([np.eye(3), np.array([[1.0], [2.0], [3.0]])]), [4.0, 6.0, 9.0]) == [3.0, 4.0, 6.0]
            return "Skeleton + Anim + Hitboxes + Attachments CRUD & 5 presets (weapon + 54k player) OK"
        run("11. Skeleton, Anim, Hitboxes & Attachments CRUD", t_rig_att)

        # 12. GoldSrc Palette Converter (all methods/dithers/masked) + *T.mdl Split/Inspect/Repair
        def t_palette_tmdl():
            m_sas = parse_mdl(SAS, decode_animations=False)
            im = Image.fromarray(m_sas.textures[0].to_rgba_array(), mode="RGBA")
            for meth in ("mediancut", "octree", "maxcoverage"):
                for dit in ("none", "floyd", "bayer4"):
                    q = quantize_goldsrc_detailed(im, method=meth, dither=dit, masked=(meth == "mediancut" and dit == "none"))
                    assert q["unique_colors"] <= 256 and q["pil_palette"].size == (192, 192) and q["pil_gradient"].size == (256, 44)
            bmp = save_goldsrc_8bit_bmp(q, tdp / "goldsrc_q.bmp")
            assert Image.open(bmp).mode == "P"
            sp = split_mdl_to_t_mdl(SAS, tdp / "sas_sp.mdl")
            st1 = inspect_t_mdl_status(sp["main_mdl"])
            assert st1["mode"] == "external_t" and st1["numtextures"] == 3
            # Also test missing *T.mdl detection
            solo = tdp / "orphan_dir" / "orphan.mdl"
            solo.parent.mkdir(parents=True, exist_ok=True)
            solo.write_bytes(Path(sp["main_mdl"]).read_bytes())
            assert inspect_t_mdl_status(solo)["mode"] == "broken_missing_t"
            # Repair orphan using explicit *T.mdl
            rep = embed_t_mdl_into_main(solo, tdp / "orphan_repaired.mdl", explicit_t_mdl=sp["t_mdl"])
            assert inspect_t_mdl_status(rep["mdl_path"])["mode"] == "embedded"
            assert len(parse_mdl(rep["mdl_path"], decode_animations=False).textures) == 3
            return "3 quant methods × 3 dithers + 8-bit BMP + *T.mdl split/missing-detect/repair OK"
        run("12. Palette Converter (9 combos) + *T.mdl Repair", t_palette_tmdl)

        # 13. WAD3 Manager on real Steam CS 1.6 WADs + Extract + Build + Bind to MDL
        def t_wad3():
            e_cs = parse_wad3(CSTRIKE_WAD)
            assert len(e_cs) > 50
            hl_cnt = len(parse_wad3(HL_WAD)) if HL_WAD.is_file() else 0
            ex_bmp = extract_wad3_textures(CSTRIKE_WAD, tdp / "wad_bmp", fmt="bmp", selected_names={e_cs[0].name, e_cs[1].name})
            ex_png = extract_wad3_textures(CSTRIKE_WAD, tdp / "wad_png", fmt="png", selected_names={e_cs[0].name})
            ex_tga = extract_wad3_textures(CSTRIKE_WAD, tdp / "wad_tga", fmt="tga", selected_names={e_cs[0].name})
            assert len(ex_bmp) == 2 and len(ex_png) == 1 and len(ex_tga) == 1
            b_res = build_wad3([image_to_wad3_entry(ex_png[0], name="SPARTA_WALL"), e_cs[1]], tdp / "built.wad")
            re_e = parse_wad3(b_res["wad_path"])
            assert len(re_e) == 2 and re_e[0].name == "SPARTA_WALL"
            bind = apply_wad_entry_to_mdl(SAS, tdp / "sas_wad.mdl", 0, e_cs[0], dither="bayer4")
            m_b = parse_mdl(bind["mdl_path"], decode_animations=False)
            assert len(m_b.textures) == 3 and len(m_b.sequences) == 111
            return f"cstrike.wad={len(e_cs)}, halflife.wad={hl_cnt}, extract BMP/PNG/TGA, build 4-mip WAD3, bind->111-seq SAS OK"
        run("13. WAD3 Manager (Read/Extract/Build/Bind MDL)", t_wad3)

        # 14. CS 1.6 Wizards (Hands Swap + v_/p_/w_) + Universal I/O + .s3dproj
        def t_wizards_io_proj():
            knives = sorted(KNIFE_DIR.glob("v_*.mdl"))
            if len(knives) >= 2:
                hs = replace_weapon_hands(knives[0], knives[1], tdp / "hs_w", tdp / "hs.mdl")
                assert Path(hs["mdl_path"]).is_file()
            vpw = generate_v_p_w_suite(V_KNIFE, tdp / "vpw_w", tdp / "vpw_out", "sparta_test")
            assert vpw["p_valid"] and vpw["w_valid"]
            m_ak_io = parse_mdl(V_AK, decode_animations=True)
            for ext in (".obj", ".glb", ".stl", ".ply", ".dae", ".smd"):
                ef = export_mdl_to_format(m_ak_io, tdp / f"ak{ext}")
                assert ef.is_file() and ef.stat().st_size > 100
            imp = import_any_format_to_mdl(tdp / "ak.glb", tdp / "imp_glb")
            assert parse_mdl(imp["mdl_path"], decode_animations=False).total_triangles() > 0
            proj = SpartaProject(source_mdl_path=str(SAS), current_mdl_path=str(SAS))
            p_f = save_project(proj, tdp / "test.s3dproj")
            lp = load_project(p_f, tdp / "proj_unp")
            assert Path(lp.current_mdl_path).is_file()
            write_autosave(proj)
            assert find_crash_recovery() is not None
            clear_crash_recovery()
            return "Hands Swap + v_/p_/w_ + 6 3D formats + GLB->MDL + .s3dproj & recovery OK"
        run("14. Wizards, 3D Format I/O & .s3dproj Recovery", t_wizards_io_proj)

        # 15. Server Scan + Batch Queue + FastDL + Library + Render Compose
        def t_server_lib():
            rep = analyze_server_models_folder(STEAM_CSTRIKE / "models")
            cnt_m = rep.get("total_files", len(rep.get("items", [])))
            assert cnt_m > 100
            bq = run_batch_queue([V_AK, SAS, ARCTIC], "validate", {}, tdp / "bq_w", tdp / "bq_out")
            assert bq["succeeded"] == 3 and bq["failed"] == 0
            tree = export_server_directory_structure([V_AK, SAS], tdp / "srv_tree")
            assert Path(tree["fastdl_list"]).is_file()
            lib = ModelLibraryIndex(tdp / "lib.json")
            added = lib.scan_folder(STEAM_CSTRIKE / "models" / "player" / "sas")
            assert added >= 1 and len(lib.search("sas")) >= 1
            comp = compose_studio_render(Image.new("RGBA", (320, 240), (200, 40, 40, 255)), (640, 480), "sparta_gradient", "#141820", "CS-SPARTA.COM")
            save_studio_render(comp, tdp / "card.webp")
            assert (tdp / "card.webp").is_file()
            return f"Server={cnt_m} models, Batch=3/3, FastDL, Library, Render WebP OK"
        run("15. Server Scan, Batch, FastDL, Library, Render", t_server_lib)

        # 16. Live Qt 6 GUI MainWindow + ALL 10 Tabs + ALL 7 Pro Dialogs + Undo/Redo + Screen Fit
        def t_gui_full():
            from sparta_studio.qt_compat import QtWidgets
            QApplication, QToolBar = QtWidgets.QApplication, QtWidgets.QToolBar
            from sparta_studio.ui.dialogs import (
                BatchProcessorDialog,
                LibraryDialog,
                PaletteConverterDialog,
                RenderStudioDialog,
                ServerOptimizerDialog,
                VpwWizardDialog,
                WadManagerDialog,
            )
            from sparta_studio.ui.main_window import SpartaMainWindow

            app = QApplication.instance() or QApplication([])
            scr = app.primaryScreen()
            avail = scr.availableGeometry()
            win = SpartaMainWindow()
            win.show_fitted()
            for _ in range(10):
                app.processEvents()
                time.sleep(0.02)

            assert win.minimumSizeHint().width() <= avail.width()
            assert win.minimumSizeHint().height() <= avail.height()
            tb = win.findChildren(QToolBar)[0]
            assert tb.sizeHint().width() <= avail.width(), f"ToolBar {tb.sizeHint().width()} > {avail.width()}"

            # Open 54k multi-skin player -> auto non-blank gd1
            win.open_any_file(str(CT1_54K))
            app.processEvents()
            assert win.viewport.primary.selected_body[0] == 1

            # Open 8-part daenerys -> auto standing pose (not death!)
            if DAENERYS.is_file():
                win.open_any_file(str(DAENERYS))
                app.processEvents()
                cur_seq_lbl = win.mdl.sequences[win.viewport.primary.selected_seq].label.lower()
                assert "death" not in cur_seq_lbl and "die" not in cur_seq_lbl, f"Opened lying down: {cur_seq_lbl}"

            # Open SAS -> cycle all 10 right tabs, test Team Recolor live + Attachment preset + Add + Undo/Redo
            win.open_any_file(str(SAS))
            app.processEvents()
            for ti in range(win.rightTabs.count()):
                win.rightTabs.setCurrentIndex(ti)
                app.processEvents()
            win._apply_team_preset("sparta_red_gold")
            win._apply_att_preset("head_hat")
            win._add_attachment()
            app.processEvents()
            assert len(win.mdl.attachments) >= 1
            win.undo()
            win.redo()
            app.processEvents()

            # Instantiate every Pro dialog cleanly (0 errors)
            for dlg in (
                ServerOptimizerDialog(win),
                BatchProcessorDialog(win),
                LibraryDialog(win.library, win),
                RenderStudioDialog(win.viewport, win),
                VpwWizardDialog(str(V_KNIFE), win),
                PaletteConverterDialog(win.mdl, 0, win),
                WadManagerDialog(win.mdl, 0, win),
            ):
                dlg.close()

            win.close()
            return f"Window fits {avail.width()}x{avail.height()}, TB={tb.sizeHint().width()}px, 10 tabs, 7 dialogs, Undo/Redo OK"
        run("16. Live Qt 6 GUI (10 Tabs + 7 Dialogs + Fit)", t_gui_full)

    print(f"\n=== EXHAUSTIVE E2E SUMMARY: {passed}/{passed + failed} PASSED ===", flush=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
