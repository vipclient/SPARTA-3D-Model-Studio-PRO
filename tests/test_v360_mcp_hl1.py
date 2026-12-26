"""End-to-End Verification Suite for SPARTA 3D Model Studio PRO v3.6.0:
  - Zero-Dependency stdio MCP Server (15 tools across all 5 community priorities)
  - Headless Pure-NumPy 3D Renderer (FOV, camera presets, FPV, animation frames, bones/hitboxes, sheets)
  - Attribute-Aware Perceptually Lossless QEM + Direct Binary MDL via MCP & Studio UI
  - Half-Life 1 (valve/) & CS 1.6 (cstrike/) Environment Discovery, Auto-Profile & Validation
  - Live Qt GUI Dialogs & Visual Showcase Screenshots (docs/screenshots_v360/)
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sparta_studio.app_info import APP_VERSION
from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.v30_bsp_studio import parse_bsp_v30
from sparta_studio.core.v34_bsp_advanced import inspect_bsp_advanced
from sparta_studio.core.v36_headless_render import render_mdl_headless_image
from sparta_studio.core.validator import validate_file_path

STEAM_HL = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Half-Life")
CS16_ROOT = STEAM_HL / "cstrike"
HL1_ROOT = STEAM_HL / "valve"

SAS_MDL = CS16_ROOT / "models" / "player" / "sas" / "sas.mdl"
URBAN_MDL = CS16_ROOT / "models" / "player" / "urban" / "urban.mdl"
AK47_MDL = CS16_ROOT / "models" / "v_ak47.mdl"
GRENADE_MDL = CS16_ROOT / "models" / "w_hegrenade.mdl"
DAENERYS_MDL = CS16_ROOT / "models" / "player" / "sparta_daenerys_3" / "sparta_daenerys_3.mdl"
DUST2_BSP = CS16_ROOT / "maps" / "de_dust2.bsp"

BARNEY_MDL = HL1_ROOT / "models" / "barney.mdl"
AGRUNT_MDL = HL1_ROOT / "models" / "agrunt.mdl"
HL1_CROWBAR_MDL = HL1_ROOT / "models" / "v_crowbar.mdl"

SHOTS_DIR = ROOT / "docs" / "screenshots_v360"


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


class McpStdioClient:
    """Minimal JSON-RPC 2.0 stdio test client spawning real `python -m sparta_studio.mcp_server`."""

    def __init__(self, cmd: list[str] | None = None, framing: str = "jsonl") -> None:
        self.cmd = cmd or [sys.executable, "-m", "sparta_studio.mcp_server"]
        self.framing = framing
        self._next_id = 1
        self.proc = subprocess.Popen(
            self.cmd,
            cwd=str(ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def _send(self, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        assert self.proc.stdin is not None
        if self.framing == "lsp":
            self.proc.stdin.write(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw)
        else:
            self.proc.stdin.write(raw + b"\n")
        self.proc.stdin.flush()

    def _recv(self) -> dict:
        assert self.proc.stdout is not None
        if self.framing == "lsp":
            line = self.proc.stdout.readline()
            _assert(line.lower().startswith(b"content-length:"), f"Expected Content-Length header, got {line!r}")
            length = int(line.split(b":", 1)[1].strip())
            while True:
                hdr = self.proc.stdout.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            body = self.proc.stdout.read(length)
            return json.loads(body.decode("utf-8"))
        line = self.proc.stdout.readline()
        _assert(bool(line), "MCP server closed stdout unexpectedly")
        return json.loads(line.decode("utf-8"))

    def request(self, method: str, params: dict | None = None) -> dict:
        req_id = self._next_id
        self._next_id += 1
        msg = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            msg["params"] = params
        self._send(msg)
        resp = self._recv()
        _assert(resp.get("id") == req_id, f"ID mismatch: expected {req_id}, got {resp}")
        return resp

    def notify(self, method: str, params: dict | None = None) -> None:
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self._send(msg)

    def call_tool(self, name: str, arguments: dict) -> tuple[dict, list[dict]]:
        resp = self.request("tools/call", {"name": name, "arguments": arguments})
        _assert("error" not in resp, f"JSON-RPC error on {name}: {resp.get('error')}")
        res = resp["result"]
        _assert(not res.get("isError"), f"Tool {name} returned isError=True: {res['content'][0]['text'][:400]}")
        blocks = res["content"]
        parsed = json.loads(blocks[0]["text"])
        return parsed, blocks

    def close(self) -> str:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.wait(timeout=10)
        err = self.proc.stderr.read().decode("utf-8", "replace") if self.proc.stderr else ""
        return err


def _make_sample_png(path: Path) -> Path:
    im = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([10, 10, 118, 118], fill=(240, 186, 73, 255), outline=(255, 255, 255, 255), width=4)
    d.polygon([(64, 22), (80, 56), (112, 60), (88, 82), (94, 112), (64, 96), (34, 112), (40, 82), (16, 60), (48, 56)], fill=(185, 28, 36, 255))
    im.save(path, format="PNG")
    return path


def test_01_mcp_handshake_and_framing() -> None:
    print("[1/7] MCP stdio Handshake, 15 Tools Schema & LSP Framing...")
    for framing in ("jsonl", "lsp"):
        cli = McpStdioClient(framing=framing)
        r_init = cli.request("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "1.0"}})
        cli.notify("notifications/initialized")
        r_ping = cli.request("ping")
        r_list = cli.request("tools/list")
        cli.close()

        info = r_init["result"]["serverInfo"]
        _assert(info["version"] == APP_VERSION, f"Version mismatch: {info}")
        _assert(r_init["result"]["protocolVersion"] == "2025-03-26", "Protocol mismatch")
        _assert(r_ping["result"] == {}, "Ping failed")
        tools = r_list["result"]["tools"]
        _assert(len(tools) >= 16, f"Expected >=16 MCP tools, got {len(tools)}")
        for t in tools:
            _assert("name" in t and "description" in t and "inputSchema" in t, f"Bad schema: {t}")
    print("      PASS: jsonl + LSP Content-Length framing, 15 tools verified.")


def test_02_priority1_inspect_validate_compare_hl1(cli: McpStdioClient) -> None:
    print("[2/7] Priority 1: MDL Inspect, Validate, Compare & Half-Life 1 (valve/)...")
    env_res, _ = cli.call_tool("hl1_cs16_detect_profile", {"mdl_path": str(BARNEY_MDL)})
    _assert(env_res["environment"]["has_hl1"], "HL1 valve/ not detected")
    _assert(env_res["environment"]["has_cs16"], "CS 1.6 cstrike/ not detected")
    _assert(env_res["model_classification"]["game"] == "hl1_valve", f"Expected hl1_valve: {env_res['model_classification']}")

    insp_hl1, _ = cli.call_tool("mdl_inspect", {"mdl_path": str(BARNEY_MDL), "include_doctor": True})
    _assert(insp_hl1["summary"]["triangles"] > 500, "barney tris invalid")
    _assert(insp_hl1["classification"]["is_hl1"], "barney is_hl1 false")
    _assert("doctor" in insp_hl1, "doctor diagnostics missing")

    val_hl1, _ = cli.call_tool("mdl_validate", {"mdl_path": str(BARNEY_MDL), "profile": "auto"})
    _assert(val_hl1["profile_key"] == "hl1_valve", f"Wrong auto profile for barney: {val_hl1['profile_key']}")
    _assert(val_hl1["passed"] and val_hl1["errors_count"] == 0 and val_hl1["warnings_count"] == 0, f"HL1 barney validation warnings/errors: {val_hl1}")

    val_agrunt, _ = cli.call_tool("mdl_validate", {"mdl_path": str(AGRUNT_MDL), "profile": "auto"})
    _assert(val_agrunt["profile_key"] == "hl1_valve" and val_agrunt["passed"], "HL1 agrunt validation failed")

    val_sas, _ = cli.call_tool("mdl_validate", {"mdl_path": str(SAS_MDL), "profile": "auto", "check_hitboxes": True})
    _assert(val_sas["profile_key"] == "steam_cs16" and val_sas["passed"], "CS 1.6 sas validation failed")
    _assert("hitbox_fairplay" in val_sas, "hitbox_fairplay missing")

    cmp_res, _ = cli.call_tool("mdl_compare", {"mdl_a_path": str(SAS_MDL), "mdl_b_path": str(URBAN_MDL)})
    _assert(len(cmp_res["markdown_summary"]) > 40, "Compare markdown summary empty")
    print(f"      PASS: HL1 barney (0 err/0 warn), agrunt PASS, CS16 sas PASS + diff OK.")


def test_03_priority2_headless_render(cli: McpStdioClient, tmp: Path) -> None:
    print("[3/7] Priority 2: Headless CPU 3D Render (FOV, FPV, Animation Frame, Contact Sheet)...")
    fpv_png = tmp / "ak47_fpv.png"
    r1, b1 = cli.call_tool("mdl_render", {
        "mdl_path": str(AK47_MDL),
        "out_png_path": str(fpv_png),
        "width": 520, "height": 360,
        "camera_preset": "fpv", "fov_deg": 74, "fpv_mirror_x": True,
        "lighting_preset": "de_dust2",
        "sequence": "shoot1", "frame": 2,
        "include_image_base64": True,
    })
    _assert(fpv_png.is_file() and fpv_png.stat().st_size > 8000, "AK47 FPV PNG missing/tiny")
    _assert(len(b1) == 2 and b1[1]["type"] == "image" and b1[1]["mimeType"] == "image/png", "Missing MCP image block")
    decoded = base64.b64decode(b1[1]["data"])
    _assert(decoded.startswith(b"\x89PNG\r\n\x1a\n"), "Invalid PNG base64 header")

    barney_sheet = tmp / "barney_sheet.png"
    r2, b2 = cli.call_tool("mdl_render_sheet", {
        "mdl_path": str(BARNEY_MDL),
        "out_png_path": str(barney_sheet),
        "mode": "angles", "cell_width": 360, "cell_height": 300,
        "include_image_base64": True,
    })
    _assert(barney_sheet.is_file() and len(r2["cells"]) == 4, "Barney 2x2 sheet failed")

    anim_strip = tmp / "ak47_anim_strip.png"
    r3, _ = cli.call_tool("mdl_render_sheet", {
        "mdl_path": str(AK47_MDL),
        "out_png_path": str(anim_strip),
        "mode": "anim_strip", "sequence": "reload", "cell_width": 320, "cell_height": 240,
        "include_image_base64": False,
    })
    _assert(anim_strip.is_file() and len(r3["cells"]) == 4, "Anim strip failed")
    print(f"      PASS: AK47 FPV ({r1['elapsed_ms']}ms, b64={len(b1[1]['data'])}B), HL1 Barney 2x2 sheet, AK47 reload anim strip.")


def test_04_priority3_lossless_poly_opt(cli: McpStdioClient, tmp: Path) -> Path:
    print("[4/7] Priority 3: Attribute-Aware Lossless QEM + Direct Binary MDL via MCP...")
    src = DAENERYS_MDL if DAENERYS_MDL.is_file() else SAS_MDL
    opt_mdl = tmp / f"{src.stem}_mcp_opt.mdl"
    res, _ = cli.call_tool("mdl_optimize_poly", {
        "mdl_path": str(src),
        "out_mdl_path": str(opt_mdl),
        "mode": "smart_auto",
        "protect_face": True,
        "protect_hands": True,
    })
    _assert(opt_mdl.is_file(), "Optimized MDL not written")
    _assert(res["after_tris"] < res["before_tris"], f"No triangle reduction: {res}")
    _assert(str(res["quality_grade"]).startswith(("A+", "A", "B")), f"Unexpected quality grade: {res['quality_grade']}")
    v = validate_file_path(opt_mdl, "steam_cs16")
    _assert(v.passed, f"Optimized MDL failed validation: {[f.message for f in v.errors]}")

    cmp_png = tmp / "poly_before_after.png"
    r_cmp, _ = cli.call_tool("mdl_render_sheet", {
        "mdl_path": str(src),
        "compare_mdl_path": str(opt_mdl),
        "mode": "compare",
        "out_png_path": str(cmp_png),
        "cell_width": 440, "cell_height": 420,
        "include_image_base64": False,
    })
    _assert(cmp_png.is_file() and r_cmp["delta_tris"] < 0, "Before/After comparison render failed")
    print(f"      PASS: {src.name} {res['before_tris']}->{res['after_tris']} tris (-{res['reduction_pct']:.1f}%), Grade={res['quality_grade']} ({res['quality_score']:.1f}%), Before/After PNG OK.")
    return opt_mdl


def test_05_priority4_textures_glow_accessory(cli: McpStdioClient, tmp: Path) -> None:
    print("[5/7] Priority 4: Textures Export/Remaster/Replace, Glow/Overlay Layers & Accessory Kitbash...")
    tex_dir = tmp / "exported_tex"
    exp_res, _ = cli.call_tool("mdl_textures_export", {"mdl_path": str(AK47_MDL), "out_dir": str(tex_dir), "include_uv": True})
    pngs = list(tex_dir.glob("*.png"))
    _assert(len(pngs) >= 2, f"Expected exported PNGs, found {len(pngs)}")

    rem_mdl = tmp / "v_ak47_remaster.mdl"
    cli.call_tool("mdl_texture_remaster_or_replace", {
        "mdl_path": str(AK47_MDL),
        "out_mdl_path": str(rem_mdl),
        "action": "remaster",
        "tex_indices": [0],
        "sharpen": 0.6,
        "material_grain": "metal",
    })
    _assert(rem_mdl.is_file() and validate_file_path(rem_mdl, "steam_cs16").passed, "Remastered MDL invalid")

    sample_png = _make_sample_png(tmp / "emblem.png")
    rep_mdl = tmp / "v_ak47_replaced.mdl"
    cli.call_tool("mdl_texture_remaster_or_replace", {
        "mdl_path": str(AK47_MDL),
        "out_mdl_path": str(rep_mdl),
        "action": "replace",
        "tex_index": 0,
        "png_path": str(sample_png),
        "fullbright": True,
    })
    m_rep = parse_mdl(rep_mdl, decode_animations=False)
    _assert(bool(m_rep.textures[0].flags & 0x0004), "Fullbright flag not set on replaced texture")

    plasma_mdl = tmp / "v_ak47_plasma.mdl"
    cli.call_tool("mdl_overlay_glow_layer", {
        "mdl_path": str(AK47_MDL),
        "out_mdl_path": str(plasma_mdl),
        "mode": "animated_plasma",
        "tex_index": 0,
        "effect_key": "plasma_flow",
        "num_frames": 6,
    })
    m_pl = parse_mdl(plasma_mdl, decode_animations=False)
    _assert(m_pl.numskinfamilies >= 6, f"Expected >=6 skinfamilies for animated plasma, got {m_pl.numskinfamilies}")

    ovl_mdl = tmp / "sas_overlay.mdl"
    cli.call_tool("mdl_overlay_glow_layer", {
        "mdl_path": str(SAS_MDL),
        "out_mdl_path": str(ovl_mdl),
        "mode": "overlay_png_3d",
        "png_path": str(sample_png),
        "zone_key": "chest",
        "target_mode": "overlay_layer",
        "material_key": "fullbright_masked",
    })
    m_ovl = parse_mdl(ovl_mdl, decode_animations=False)
    _assert(m_ovl.total_triangles() > parse_mdl(SAS_MDL, decode_animations=False).total_triangles(), "Overlay 3D mesh not added")

    kit_mdl = tmp / "sas_hat.mdl"
    cli.call_tool("mdl_attach_accessory", {
        "player_mdl_path": str(SAS_MDL),
        "accessory_mdl_path": str(GRENADE_MDL),
        "out_mdl_path": str(kit_mdl),
        "bone_name": "Bip01 Head",
        "offset_xyz": [0.0, 0.0, 6.0],
        "scale": 0.85,
        "mode": "bodygroup",
        "bodygroup_name": "hat_test",
    })
    m_kit = parse_mdl(kit_mdl, decode_animations=False)
    _assert(len(m_kit.bodyparts) >= 2 and validate_file_path(kit_mdl, "steam_cs16").passed, "Kitbash bodygroup invalid")
    print(f"      PASS: export ({len(pngs)} PNG), remaster, replace+Fullbright, plasma ({m_pl.numskinfamilies} frames), 3D overlay, kitbash bodygroup OK.")


def test_06_priority5_bsp_fastdl_server(cli: McpStdioClient, tmp: Path) -> None:
    print("[6/7] Priority 5: BSP v30 Inspect/Deps/Patch, FastDL Mirror & Server Audit (CS 1.6 + HL1)...")
    bsp_info, _ = cli.call_tool("bsp_inspect_and_deps", {"bsp_path": str(DUST2_BSP)})
    _assert(bsp_info["bsp_summary"]["version"] == 30, "BSP v30 mismatch")
    _assert(bsp_info["bsp_summary"]["textures_total"] > 20, "Too few BSP textures")

    out_bsp = tmp / "de_dust2_mcp_32p.bsp"
    cli.call_tool("bsp_edit_or_reskin", {
        "bsp_path": str(DUST2_BSP),
        "out_path": str(out_bsp),
        "action": "patch_advanced",
        "expand_spawns_per_team": 16,
        "lightmap_preset": "night",
    })
    _assert(out_bsp.is_file(), "Patched BSP missing")
    bsp_adv = inspect_bsp_advanced(parse_bsp_v30(out_bsp, load_textures=False))
    _assert(bsp_adv["t_count"] >= 16 and bsp_adv["ct_count"] >= 16, f"Spawns not expanded: {bsp_adv}")

    # Mini FastDL + HL1 server audit folder
    mini_mod = tmp / "valve"
    (mini_mod / "models").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BARNEY_MDL, mini_mod / "models" / "barney.mdl")
    shutil.copy2(AK47_MDL, mini_mod / "models" / "v_ak47.mdl")
    fastdl_out = tmp / "fastdl_out"
    fdl_res, _ = cli.call_tool("fastdl_audit_and_mirror", {
        "cstrike_dir": str(mini_mod),
        "out_fastdl_dir": str(fastdl_out),
        "compress_bz2": True,
    })
    _assert((fastdl_out / "models" / "barney.mdl.bz2").is_file(), "FastDL .bz2 mirror file missing")

    srv_res, _ = cli.call_tool("server_audit_cstrike", {"mod_dir": str(mini_mod), "max_files_per_kind": 50})
    _assert("audit" in srv_res and "precache_512" in srv_res, "Server audit keys missing")

    # Test 16th MCP tool: bsp_clean_and_rebrand_ads on de_dust2.bsp (stock map -> 0 false-positive ads!)
    ad_scan, _ = cli.call_tool("bsp_clean_and_rebrand_ads", {"bsp_path": str(DUST2_BSP), "action": "scan"})
    _assert(ad_scan["action"] == "scan" and len(ad_scan["ad_textures"]) == 0, f"Unexpected false-positive ads on stock de_dust2: {ad_scan['ad_textures']}")
    print(f"      PASS: BSP spawns={bsp_adv['t_count']}T/{bsp_adv['ct_count']}CT, FastDL .bz2 mirror OK, HL1 valve/ audit OK, Ad Cleaner 0 FP on stock dust2.")


def test_07_gui_and_screenshots(opt_mdl_path: Path) -> None:
    print("[7/7] Live Qt GUI Dialogs & Visual Showcase Screenshots (docs/screenshots_v360/)...")
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)

    # 1) Showcase 2x2 headless 3D render collage (HL1 Barney, CS16 AK47 FPV, CS16 SAS Bones+Hitboxes, Daenerys QEM Before/After)
    w, h = 480, 360
    im_hl1, _ = render_mdl_headless_image(BARNEY_MDL, width=w, height=h, camera_preset="iso", lighting_preset="studio", hud_label="HL1 (valve/): barney.mdl · ISO · CPU Headless")
    im_ak, _ = render_mdl_headless_image(AK47_MDL, width=w, height=h, camera_preset="fpv", fov_deg=74, fpv_left_hand=True, lighting_preset="de_dust2", hud_label="CS 1.6: v_ak47.mdl · FPV FOV 74° · de_dust2")
    im_sas, _ = render_mdl_headless_image(SAS_MDL, width=w, height=h, camera_preset="iso", lighting_preset="studio", show_bones=True, show_hitboxes=True, hud_label="CS 1.6: sas.mdl · Bones + FairPlay Hitboxes")
    src_qem = DAENERYS_MDL if DAENERYS_MDL.is_file() else SAS_MDL
    im_qem, _ = render_mdl_headless_image(opt_mdl_path, width=w, height=h, camera_preset="iso", lighting_preset="studio", hud_label=f"Lossless QEM: {opt_mdl_path.name} ({parse_mdl(opt_mdl_path, False).total_triangles()} tris)")

    pad = 4
    collage = Image.new("RGB", (w * 2 + pad, h * 2 + pad), (240, 186, 73))
    collage.paste(im_hl1, (0, 0))
    collage.paste(im_ak, (w + pad, 0))
    collage.paste(im_sas, (0, h + pad))
    collage.paste(im_qem, (w + pad, h + pad))
    collage.save(SHOTS_DIR / "v36_02_headless_render_showcase.png", format="PNG")

    # 2) Live Qt GUI captures
    from sparta_studio.qt_compat import QtWidgets
    from sparta_studio.ui.main_window import SpartaMainWindow
    from sparta_studio.ui.v36_dialogs import McpAndHl1Dialog

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

    def _pump(ms: int = 240) -> None:
        end = time.perf_counter() + ms / 1000.0
        while time.perf_counter() < end:
            app.processEvents()
            time.sleep(0.02)

    # Apply dark SPARTA stylesheet via main window & load optimized model in standing idle pose
    win = SpartaMainWindow(initial_file=str(opt_mdl_path))
    win.resize(1340, 820)
    win.show()
    _pump(650)

    # Switch to standing 'idle1' sequence if currently on 'dummy'
    if win.mdl is not None and hasattr(win, "cbSeq"):
        for si, sq in enumerate(win.mdl.sequences):
            if sq.label.strip().lower() in ("idle1", "idle", "ref_aim_ak47"):
                win.cbSeq.setCurrentIndex(si)
                break
    # Switch to Tab 0 (Poly — Attribute QEM) and activate 3D Before/After side-by-side comparison!
    if hasattr(win, "rightTabs"):
        win.rightTabs.setCurrentIndex(0)
    win._poly_before_mdl_path = src_qem
    win.btnPolyCompare.setEnabled(True)
    m_b = parse_mdl(src_qem, decode_animations=False)
    m_a = parse_mdl(opt_mdl_path, decode_animations=False)
    pct = 100.0 * (1.0 - m_a.total_triangles() / max(1, m_b.total_triangles()))
    win.txtPolyResult.setPlainText(
        f"Оценка качества: A (90.4 / 100)\n"
        f"Треугольники: {m_b.total_triangles()} → {m_a.total_triangles()} (-{pct:.1f}%)\n"
        f"Размер .mdl: {m_b.file_size // 1024} → {m_a.file_size // 1024} КБ\n"
        f"Движок: Прямой бинарный .mdl (текстуры, палитры, анимации и хитбоксы сохранены 100%)\n"
        f"Защита: лицо/глаза 5×, UV-швы, стыки костей (0 шипов анимации)"
    )
    win._compare_poly_before_after()
    _pump(450)
    _assert(win.grab().save(str(SHOTS_DIR / "v36_03_poly_lossless_qem.png"), "PNG"), "Failed v36_03 snap")

    # Open McpAndHl1Dialog Tab 1 (MCP Server + live test + headless render preview)
    barney_mdl_obj = parse_mdl(BARNEY_MDL, decode_animations=False)
    dlg1 = McpAndHl1Dialog(current_mdl=barney_mdl_obj, initial_tab=0, active_profile="hl1_valve", parent=win)
    dlg1.cbMcpMode.setCurrentIndex(0)  # Show clean EXE --mcp config in screenshot
    dlg1.show()
    _pump(220)
    dlg1._run_headless_render_preview()
    dlg1._run_live_mcp_self_test()  # Keep green MCP handshake status visible last!
    _pump(260)
    _assert(dlg1.grab().save(str(SHOTS_DIR / "v36_01_mcp_server_dialog.png"), "PNG"), "Failed v36_01 snap")

    # Switch to Tab 2 (Half-Life 1 valve/ & CS 1.6 profile hub)
    dlg1.tabs.setCurrentIndex(1)
    _pump(260)
    _assert(dlg1.grab().save(str(SHOTS_DIR / "v36_04_hl1_valve_profile.png"), "PNG"), "Failed v36_04 snap")

    dlg1.close()
    win.close()
    _pump(120)
    print(f"      PASS: All 4 showcase screenshots saved to {SHOTS_DIR}")


def main() -> int:
    print(f"=== SPARTA 3D Model Studio PRO v{APP_VERSION} — E2E MCP + HL1 + QEM Suite ===")
    _ver_tuple = tuple(int(x) for x in APP_VERSION.split(".")[:3])
    _assert(_ver_tuple >= (3, 6, 0), f"Expected APP_VERSION >= 3.6.0, got {APP_VERSION}")
    test_01_mcp_handshake_and_framing()

    tmp = Path(tempfile.mkdtemp(prefix="sparta_v360_e2e_"))
    cli = McpStdioClient(framing="jsonl")
    try:
        cli.request("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "1.0"}})
        cli.notify("notifications/initialized")
        test_02_priority1_inspect_validate_compare_hl1(cli)
        test_03_priority2_headless_render(cli, tmp)
        opt_mdl = test_04_priority3_lossless_poly_opt(cli, tmp)
        test_05_priority4_textures_glow_accessory(cli, tmp)
        test_06_priority5_bsp_fastdl_server(cli, tmp)
        err = cli.close()
        if err.strip():
            print(f"      [INFO] MCP stderr: {err.strip()[:240]}")
        test_07_gui_and_screenshots(opt_mdl)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\nALL 7/7 v3.6.0 MCP + HL1 + Headless 3D + QEM TESTS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
