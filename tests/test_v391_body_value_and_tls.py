"""Regression tests for GoldSrc Body Value (pev_body), linked bodyparts (Trim0/Trim1/Trim2),
MCP body_value / body_variants rendering, and strict TLS/certifi GitHub update checking.
"""

from __future__ import annotations

import json
import os
import ssl
import struct
import subprocess
import sys
import tempfile
import urllib.error
from pathlib import Path
from unittest import mock

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import numpy as np
from PIL import Image

from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.v35_updates_presets import (
    _build_tls_contexts,
    check_github_latest_release,
    urlopen_tls,
)
from sparta_studio.core.v36_headless_render import (
    render_mdl_contact_sheet_png,
    render_mdl_headless_image,
)


def _align4(buf: bytearray) -> None:
    while len(buf) % 4 != 0:
        buf.append(0)


def _build_synthetic_multi_bodypart_mdl(
    out_path: Path,
    bodypart_specs: list[tuple[str, int, list[tuple[str, float, float, int]]]],
) -> Path:
    """Build a valid binary GoldSrc StudioMDL v10 file with custom bodyparts, bases, and submodels.

    bodypart_specs: list of (bp_name, bp_base, [(sub_name, z_offset, x_scale, color_tex_idx), ...])
    """
    buf = bytearray(244)  # studiohdr_t placeholder

    # 1 bone (root)
    bone_off = len(buf)
    bone_name = b"root".ljust(32, b"\x00")
    buf += bone_name + struct.pack("<2i6i6f6f", -1, 0, -1, -1, -1, -1, -1, -1, 0, 0, 0, 0, 0, 0, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01)
    _align4(buf)

    # 1 sequence group
    seqgroup_off = len(buf)
    buf += b"default".ljust(32, b"\x00") + b"".ljust(64, b"\x00") + struct.pack("<2i", 0, 0)

    # 1 sequence (1 frame bind pose -> anim offset pointing to 6 zero uint16s)
    anim_off = len(buf)
    buf += struct.pack("<6H", 0, 0, 0, 0, 0, 0)
    _align4(buf)

    seq_off = len(buf)
    seq_hdr = bytearray(176)
    seq_hdr[0:4] = b"idle"
    struct.pack_into("<f", seq_hdr, 32, 30.0)   # fps
    struct.pack_into("<i", seq_hdr, 56, 1)      # numframes
    struct.pack_into("<i", seq_hdr, 108, 0)     # seqgroup
    struct.pack_into("<i", seq_hdr, 112, anim_off)
    struct.pack_into("<i", seq_hdr, 140, 1)     # numblends
    struct.pack_into("<i", seq_hdr, 144, anim_off)
    buf += seq_hdr
    _align4(buf)

    # 3 distinct solid-color 16x16 textures (red=0, blue=1, gold=2)
    tex_colors = [(220, 40, 40), (35, 110, 235), (245, 200, 45)]
    tex_hdr_off = len(buf)
    buf += bytearray(len(tex_colors) * 80)
    for ti, (r, g, b) in enumerate(tex_colors):
        pix_off = len(buf)
        buf += bytes([0] * (16 * 16))
        pal = bytearray(768)
        pal[0], pal[1], pal[2] = r, g, b
        buf += pal
        _align4(buf)
        t_off = tex_hdr_off + ti * 80
        nm = f"color_{ti}.bmp".encode("ascii").ljust(64, b"\x00")
        buf[t_off : t_off + 64] = nm
        struct.pack_into("<4i", buf, t_off + 64, 64, 16, 16, pix_off)  # STUDIO_NF_FULLBRIGHT=64

    skin_off = len(buf)
    buf += struct.pack(f"<{len(tex_colors)}H", *range(len(tex_colors)))
    _align4(buf)

    # Bodyparts + Submodels + Meshes
    bp_hdr_off = len(buf)
    buf += bytearray(len(bodypart_specs) * 76)

    for bpi, (bp_name, bp_base, subs) in enumerate(bodypart_specs):
        _align4(buf)
        sm_hdr_off = len(buf)
        buf += bytearray(len(subs) * 112)

        for smi, (sm_name, z_off, x_sc, tex_idx) in enumerate(subs):
            _align4(buf)
            # 4 vertices forming 2 triangles (quad facing +X/+Y)
            verts = [
                (-10.0 * x_sc, -10.0, z_off),
                (10.0 * x_sc, -10.0, z_off),
                (10.0 * x_sc, 10.0, z_off + 12.0),
                (-10.0 * x_sc, 10.0, z_off + 12.0),
            ]
            norms = [(0.0, 0.0, 1.0)] * 4

            vinfo_off = len(buf)
            buf += bytes([0, 0, 0, 0])
            vert_off = len(buf)
            for vx, vy, vz in verts:
                buf += struct.pack("<3f", vx, vy, vz)
            ninfo_off = len(buf)
            buf += bytes([0, 0, 0, 0])
            norm_off = len(buf)
            for nx, ny, nz in norms:
                buf += struct.pack("<3f", nx, ny, nz)

            # Triangle strip command: 4 verts -> 2 triangles
            tri_off = len(buf)
            buf += struct.pack("<h", 4)
            for vi, (u, v) in enumerate([(0, 0), (15, 0), (0, 15), (15, 15)]):
                # order (0,1,3,2) for valid strip
                vv = [0, 1, 3, 2][vi]
                buf += struct.pack("<4h", vv, vv, u, v)
            buf += struct.pack("<h", 0)
            _align4(buf)

            mesh_off = len(buf)
            buf += struct.pack("<5i", 2, tri_off, tex_idx, 4, 0)

            s_off = sm_hdr_off + smi * 112
            buf[s_off : s_off + 64] = sm_name.encode("ascii").ljust(64, b"\x00")[:64]
            struct.pack_into(
                "<if10i", buf, s_off + 64,
                0, 32.0,
                1, mesh_off,
                4, vinfo_off, vert_off,
                4, ninfo_off, norm_off,
                0, 0,
            )

        b_off = bp_hdr_off + bpi * 76
        buf[b_off : b_off + 64] = bp_name.encode("ascii").ljust(64, b"\x00")[:64]
        struct.pack_into("<3i", buf, b_off + 64, len(subs), bp_base, sm_hdr_off)

    # Finalize studiohdr_t
    struct.pack_into("<4si", buf, 0, b"IDST", 10)
    buf[8:72] = out_path.name.encode("ascii").ljust(64, b"\x00")[:64]
    struct.pack_into("<i", buf, 72, len(buf))
    struct.pack_into("<3f", buf, 76, 0.0, 0.0, 24.0)  # eyepos
    struct.pack_into("<3f3f", buf, 88, -24.0, -24.0, 0.0, 24.0, 24.0, 64.0)
    struct.pack_into("<3f3f", buf, 112, -24.0, -24.0, 0.0, 24.0, 24.0, 64.0)
    struct.pack_into("<i", buf, 136, 0)  # flags
    struct.pack_into("<2i", buf, 140, 1, bone_off)
    struct.pack_into("<2i", buf, 164, 1, seq_off)
    struct.pack_into("<2i", buf, 172, 1, seqgroup_off)
    struct.pack_into("<2i", buf, 180, len(tex_colors), tex_hdr_off)
    struct.pack_into("<i", buf, 188, tex_hdr_off)
    struct.pack_into("<3i", buf, 192, len(tex_colors), 1, skin_off)
    struct.pack_into("<2i", buf, 204, len(bodypart_specs), bp_hdr_off)

    out_path.write_bytes(bytes(buf))
    return out_path


def test_tls_certifi_and_update_checker() -> None:
    import certifi

    ca_path = Path(certifi.where())
    assert ca_path.is_file(), f"certifi CA bundle missing: {ca_path}"
    ctxs = _build_tls_contexts()
    assert len(ctxs) >= 2, f"Expected certifi + system SSL contexts, got {len(ctxs)}"
    for c in ctxs:
        assert c.verify_mode == ssl.CERT_REQUIRED
        tf = getattr(ssl, "VERIFY_X509_TRUSTED_FIRST", 0)
        if tf:
            assert (c.verify_flags & tf) == tf

    # Reject non-HTTP(S) schemes
    try:
        urlopen_tls("file:///C:/Windows/win.ini", timeout=1.0)
        raise AssertionError("urlopen_tls must reject file:// scheme")
    except ValueError:
        pass

    # Test fallback from first SSL context raising expired-cert error to second context
    calls = {"n": 0}
    class _FakeResp:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self, *_a): return b'{"tag_name":"v3.9.0"}'

    class _FakeOpener:
        def open(self, req, timeout=6.0):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate has expired"))
            return _FakeResp()

    with mock.patch("urllib.request.build_opener", side_effect=lambda *a, **kw: _FakeOpener()):
        with urlopen_tls("https://api.github.com/test", timeout=3.0) as r:
            assert b"v3.9.0" in r.read()
    assert calls["n"] == 2, f"Expected fallback to 2nd TLS context, calls={calls['n']}"

    # Live check against GitHub Releases API (date + assets + full body/notes)
    res = check_github_latest_release(current_version="3.8.0", timeout_sec=10.0)
    assert res["ok"], f"Live GitHub update check failed: {res}"
    assert res["latest_tag"].startswith("v3."), res
    assert res["has_update"] is True, res
    assert res["published_at"], f"published_at should be populated: {res}"
    assert len(res["body"]) > 100 and res["notes"], f"changelog body/notes should be populated: {res}"
    assert res["html_url"].startswith("https://github.com/vipclient/SPARTA-3D-Model-Studio-PRO/"), res
    assert len(res["assets"]) >= 4, res["assets"]

    # Test live HTTP 403 rate-limit fallback -> GitHub web redirect /releases/latest -> /releases/tag/v3.9.0
    from sparta_studio.core import v35_updates_presets as upd_mod
    orig_urlopen = upd_mod.urlopen_tls
    def _rate_limit_api(req, timeout=6.0):
        u = req.full_url if hasattr(req, "full_url") else str(req)
        if "api.github.com" in u:
            raise urllib.error.HTTPError(u, 403, "rate limit exceeded", {}, None)
        return orig_urlopen(req, timeout=timeout)

    with mock.patch.object(upd_mod, "urlopen_tls", side_effect=_rate_limit_api):
        res_fb = check_github_latest_release(current_version="3.8.0", timeout_sec=10.0)
        assert res_fb["ok"] and res_fb["source"] == "github_web_redirect", res_fb
        assert res_fb["latest_tag"].startswith("v3.") and res_fb["has_update"] is True, res_fb

    # Live Qt PresetsAndUpdatesDialog UI check (click button -> date, assets, and changelog populate!)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from sparta_studio.qt_compat import QtWidgets
    from sparta_studio.ui.v35_dialogs import PresetsAndUpdatesDialog
    import time

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dlg = PresetsAndUpdatesDialog(initial_tab=1)
    try:
        dlg.btnCheckUpdates.click()
        t_end = time.time() + 12.0
        while time.time() < t_end and not dlg.btnCheckUpdates.isEnabled():
            app.processEvents()
            time.sleep(0.05)
        app.processEvents()
        assert dlg.btnCheckUpdates.isEnabled(), "Update check button stayed disabled"
        status_txt = dlg.lblUpdateStatus.text()
        log_txt = dlg.txtChangelog.toPlainText()
        assert "v3." in status_txt, f"Unexpected status: {status_txt}"
        assert "Дата:" in log_txt and "Файлы релиза:" in log_txt and len(log_txt) > 300, f"Changelog incomplete:\n{log_txt[:400]}"
    finally:
        dlg.close()

    print(f"[PASS] test_tls_certifi_and_update_checker (certifi={certifi.__version__}, latest={res['latest_tag']}, UI changelog={len(log_txt)} chars, 403-fallback=OK)")


def test_body_value_and_linked_bodyparts_math(tmp: Path) -> tuple[Path, Path]:
    # Layout A: Exact HLAM shared-base model (Tree base=1 n=1; Trim0/Trim1/Trim2 ALL base=1 n=3)
    mdl_shared_p = _build_synthetic_multi_bodypart_mdl(
        tmp / "tree_shared_base.mdl",
        [
            ("Tree", 1, [("Trunk", 0.0, 0.4, 2)]),
            ("Trim0", 1, [("Koloski", 4.0, 1.0, 0), ("Vyshyvanka", 4.0, 1.0, 1), ("Tinsel", 4.0, 1.0, 2)]),
            ("Trim1", 1, [("Koloski", 20.0, 0.9, 0), ("Vyshyvanka", 20.0, 0.9, 1), ("Tinsel", 20.0, 0.9, 2)]),
            ("Trim2", 1, [("Koloski", 36.0, 0.8, 0), ("Vyshyvanka", 36.0, 0.8, 1), ("Tinsel", 36.0, 0.8, 2)]),
        ],
    )
    m_a = parse_mdl(mdl_shared_p, decode_animations=False)
    assert m_a.max_body_value() == 2, f"Shared base max_body_value should be 2, got {m_a.max_body_value()}"
    assert m_a.decode_body_value(0) == [0, 0, 0, 0]
    assert m_a.decode_body_value(1) == [0, 1, 1, 1]
    assert m_a.decode_body_value(2) == [0, 2, 2, 2]
    groups_a = m_a.find_linked_bodypart_groups()
    assert len(groups_a) == 1 and groups_a[0]["indices"] == [1, 2, 3] and groups_a[0]["shared_base"] is True, groups_a
    bv_a, sel_a = m_a.set_bodygroup_value(0, 1, 1, sync_linked=True)
    assert bv_a == 1 and sel_a == [0, 1, 1, 1], (bv_a, sel_a)

    # Layout B: Separate-base linked Trim0/Trim1/Trim2 (base=1, 3, 9)
    mdl_sep_p = _build_synthetic_multi_bodypart_mdl(
        tmp / "tree_separate_base.mdl",
        [
            ("Tree", 1, [("Trunk", 0.0, 0.4, 2)]),
            ("Trim0", 1, [("Koloski", 4.0, 1.0, 0), ("Vyshyvanka", 4.0, 1.0, 1), ("Tinsel", 4.0, 1.0, 2)]),
            ("Trim1", 3, [("Koloski", 20.0, 0.9, 0), ("Vyshyvanka", 20.0, 0.9, 1), ("Tinsel", 20.0, 0.9, 2)]),
            ("Trim2", 9, [("Koloski", 36.0, 0.8, 0), ("Vyshyvanka", 36.0, 0.8, 1), ("Tinsel", 36.0, 0.8, 2)]),
        ],
    )
    m_b = parse_mdl(mdl_sep_p, decode_animations=False)
    assert m_b.max_body_value() == 26, f"Separate base max_body_value should be 26, got {m_b.max_body_value()}"
    groups_b = m_b.find_linked_bodypart_groups()
    assert len(groups_b) == 1 and groups_b[0]["indices"] == [1, 2, 3] and groups_b[0]["shared_base"] is False, groups_b
    bv_sync, sel_sync = m_b.set_bodygroup_value(0, 1, 1, sync_linked=True)
    assert bv_sync == 13 and sel_sync == [0, 1, 1, 1], (bv_sync, sel_sync)
    bv_unsync, sel_unsync = m_b.set_bodygroup_value(0, 1, 1, sync_linked=False)
    assert bv_unsync == 1 and sel_unsync == [0, 1, 0, 0], (bv_unsync, sel_unsync)
    variants_b = m_b.enumerate_body_variants(max_items=8)
    assert [v["body_value"] for v in variants_b[:3]] == [0, 13, 26], variants_b[:3]

    print("[PASS] test_body_value_and_linked_bodyparts_math (shared_base + separate_base)")
    return mdl_shared_p, mdl_sep_p


def test_headless_render_and_mcp_body_value(mdl_shared_p: Path, mdl_sep_p: Path, tmp: Path) -> None:
    im0, mt0 = render_mdl_headless_image(mdl_shared_p, width=240, height=200, body_value=0)
    im1, mt1 = render_mdl_headless_image(mdl_shared_p, width=240, height=200, body_value=1)
    assert mt0["body_value"] == 0 and mt1["body_value"] == 1 and mt1["max_body_value"] == 2
    assert [p["submodel_name"] for p in mt1["active_bodyparts"][1:]] == ["Vyshyvanka", "Vyshyvanka", "Vyshyvanka"], mt1["active_bodyparts"]
    # Pixels must differ strongly (red Koloski vs blue Vyshyvanka)
    diff = float(np.abs(np.asarray(im0, dtype=np.float32) - np.asarray(im1, dtype=np.float32)).mean())
    assert diff > 5.0, f"Expected distinct visual pixels between body_value=0 and body_value=1, mean diff={diff}"

    # Partial body_selection {"Trim0": 2} on separate-base model syncs all 3 parts -> body_value=26
    im2, mt2 = render_mdl_headless_image(mdl_sep_p, width=240, height=200, body_selection={"Trim0": 2}, sync_linked_bodyparts=True)
    assert mt2["body_value"] == 26, mt2
    assert [p["submodel_name"] for p in mt2["active_bodyparts"][1:]] == ["Tinsel", "Tinsel", "Tinsel"], mt2["active_bodyparts"]

    # Contact sheet: body_variants & same-model compare (body_value=0 vs compare_body_value=1)
    sheet_v = render_mdl_contact_sheet_png(mdl_shared_p, tmp / "variants.png", mode="body_variants", cell_width=200, cell_height=180)
    assert sheet_v["body_values"] == [0, 1, 2] and Path(sheet_v["out_path"]).is_file(), sheet_v

    sheet_c = render_mdl_contact_sheet_png(mdl_shared_p, tmp / "compare_bv.png", mode="compare", body_value=0, compare_body_value=1, cell_width=200, cell_height=180)
    assert sheet_c["body_value_a"] == 0 and sheet_c["body_value_b"] == 1 and Path(sheet_c["out_path"]).is_file(), sheet_c

    # Live MCP stdio roundtrip
    proc = subprocess.Popen(
        [sys.executable, "-m", "sparta_studio.mcp_server"],
        cwd=_REPO_ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    def rpc(rid, method, params=None):
        msg = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            msg["params"] = params
        proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
        proc.stdin.flush()
        return json.loads(proc.stdout.readline().decode("utf-8"))

    try:
        rpc(1, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}})
        proc.stdin.write((json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n").encode("utf-8"))
        proc.stdin.flush()

        r_ins = rpc(2, "tools/call", {"name": "mdl_inspect", "arguments": {"mdl_path": str(mdl_shared_p)}})
        d_ins = json.loads(r_ins["result"]["content"][0]["text"])
        assert d_ins["summary"]["max_body_value"] == 2, d_ins["summary"]
        assert len(d_ins["linked_bodypart_groups"]) == 1, d_ins["linked_bodypart_groups"]
        assert len(d_ins["body_variants"]) == 3, d_ins["body_variants"]

        r_ren = rpc(3, "tools/call", {"name": "mdl_render", "arguments": {
            "mdl_path": str(mdl_shared_p), "body_value": 1, "width": 200, "height": 180, "include_image_base64": False,
        }})
        d_ren = json.loads(r_ren["result"]["content"][0]["text"])
        assert d_ren["body_value"] == 1 and [p["submodel_index"] for p in d_ren["active_bodyparts"]] == [0, 1, 1, 1], d_ren

        r_sh = rpc(4, "tools/call", {"name": "mdl_render_sheet", "arguments": {
            "mdl_path": str(mdl_sep_p), "mode": "body_variants", "body_values": [0, 13, 26], "cell_width": 180, "cell_height": 160, "include_image_base64": False,
        }})
        d_sh = json.loads(r_sh["result"]["content"][0]["text"])
        assert d_sh["body_values"] == [0, 13, 26] and len(d_sh["cells"]) == 3, d_sh
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)

    print("[PASS] test_headless_render_and_mcp_body_value (render + body_variants + compare + MCP stdio)")


def test_gui_body_value_and_sync(mdl_shared_p: Path, mdl_sep_p: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from sparta_studio.qt_compat import QtWidgets
    from sparta_studio.ui.main_window import SpartaMainWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = SpartaMainWindow()
    try:
        # 1) Shared-base Trim0/Trim1/Trim2 model
        win.show()
        win._load_mdl(mdl_shared_p, is_new_source=True)
        app.processEvents()
        assert win.sbBodyValue.maximum() == 2, win.sbBodyValue.maximum()
        assert (not win.chkSyncLinkedBody.isHidden()) and win.chkSyncLinkedBody.isChecked()
        assert "Trim0" in win.chkSyncLinkedBody.text()

        # Select Trim0 (index 1) and pick submodel 1 (Vyshyvanka) -> Body Value becomes 1, all 3 sync!
        win.cbBodyPart.setCurrentIndex(1)
        win.cbSubmodel.setCurrentIndex(1)
        assert win.sbBodyValue.value() == 1, win.sbBodyValue.value()
        assert win.viewport.primary.selected_body == [0, 1, 1, 1], win.viewport.primary.selected_body

        # Switch Body Value spinbox directly to 2 -> all 3 become 2 (Tinsel), cbSubmodel reflects 2!
        win.sbBodyValue.setValue(2)
        assert win.viewport.primary.selected_body == [0, 2, 2, 2], win.viewport.primary.selected_body
        assert win.cbSubmodel.currentIndex() == 2, win.cbSubmodel.currentIndex()

        # Live RU -> EN -> load new model -> RU must keep NEW model name & submodels (audit H9!)
        win._apply_language("en", save=False)
        assert win.chkSyncLinkedBody.text().startswith("Sync ("), win.chkSyncLinkedBody.text()
        win._load_mdl(mdl_sep_p, is_new_source=True)
        app.processEvents()
        win._apply_language("ru", save=False)
        assert win.lblModelInfo.text() == mdl_sep_p.name, f"H9 regression: {win.lblModelInfo.text()}"
        assert win.chkSyncLinkedBody.text().startswith("Синхр. ("), win.chkSyncLinkedBody.text()

        # Verify capture_rgba_pil() works cleanly in offscreen mode without NoneType crash (audit H8!)
        cap_im = win.viewport.capture_rgba_pil(transparent_bg=True)
        assert isinstance(cap_im, Image.Image) and cap_im.mode == "RGBA" and cap_im.width > 0, cap_im

        # 2) Separate-base Trim0/Trim1/Trim2 model (base=1,3,9) already loaded above
        assert win.sbBodyValue.maximum() == 26, win.sbBodyValue.maximum()
        win.cbBodyPart.setCurrentIndex(1)
        win.cbSubmodel.setCurrentIndex(1)  # synced -> 1+3+9 = 13
        assert win.sbBodyValue.value() == 13, win.sbBodyValue.value()
        assert win.viewport.primary.selected_body == [0, 1, 1, 1], win.viewport.primary.selected_body

        # Uncheck sync -> switching Trim0 to 2 changes ONLY Trim0 (13 - 1 + 2 = 14)
        win.chkSyncLinkedBody.setChecked(False)
        win.cbSubmodel.setCurrentIndex(2)
        assert win.sbBodyValue.value() == 14, win.sbBodyValue.value()
        assert win.viewport.primary.selected_body == [0, 2, 1, 1], win.viewport.primary.selected_body
    finally:
        win.close()

    print("[PASS] test_gui_body_value_and_sync (shared + separate bases + RU|EN H9 + capture_rgba_pil H8)")


def test_audit_security_and_shared_base_preservation(mdl_shared_p: Path, tmp: Path) -> None:
    import zipfile
    from sparta_studio.core.project_format import load_project
    from sparta_studio.core.poly_optimizer import optimize_mdl_binary
    from sparta_studio.core.v39_bsp_csg import BspV30Document

    # C1: Zip-slip prefix bypass and manifest traversal rejected
    bad_proj = tmp / "evil_prefix.s3dproj"
    with zipfile.ZipFile(bad_proj, "w") as zf:
        zf.writestr("sparta_project.json", json.dumps({"source_mdl_entry": "../../Windows/win.ini"}))
        zf.writestr("../extract_pwn/evil.txt", "pwn")
    try:
        load_project(bad_proj, tmp / "extract")
        raise AssertionError("load_project must reject Zip-Slip entry")
    except ValueError:
        pass

    # C6: Binary MDL rewriter preserves shared bp.base=1 on Trim0/Trim1/Trim2!
    opt_p = tmp / "tree_shared_opt.mdl"
    optimize_mdl_binary(mdl_shared_p, opt_p, mode="lossless", create_backup=False)
    m_opt = parse_mdl(opt_p, decode_animations=False)
    assert [bp.base for bp in m_opt.bodyparts] == [1, 1, 1, 1], f"Shared bp.base clobbered: {[bp.base for bp in m_opt.bodyparts]}"
    assert m_opt.max_body_value() == 2 and m_opt.decode_body_value(1) == [0, 1, 1, 1]

    # M5: BspV30Document rejects negative lump offsets
    bad_bsp = bytearray(124)
    struct.pack_into("<i", bad_bsp, 0, 30)
    struct.pack_into("<2i", bad_bsp, 4, -10, -10)
    try:
        BspV30Document.from_bytes(bytes(bad_bsp))
        raise AssertionError("BspV30Document must reject negative lump offsets")
    except ValueError:
        pass

    # C7: Linux scripts use readlink -f
    for sh_name in ("run_sparta_studio.sh", "install_linux.sh", "build_linux_binary.sh"):
        txt = (Path(_REPO_ROOT) / "packaging" / "linux" / sh_name).read_text(encoding="utf-8")
        assert "readlink -f" in txt, f"{sh_name} missing readlink -f"

    print("[PASS] test_audit_security_and_shared_base_preservation (C1, C6, C7, M5)")


def main() -> int:
    test_tls_certifi_and_update_checker()
    with tempfile.TemporaryDirectory(prefix="sparta_v391_test_") as td:
        tmp = Path(td)
        mdl_shared_p, mdl_sep_p = test_body_value_and_linked_bodyparts_math(tmp)
        test_headless_render_and_mcp_body_value(mdl_shared_p, mdl_sep_p, tmp)
        test_gui_body_value_and_sync(mdl_shared_p, mdl_sep_p)
        test_audit_security_and_shared_base_preservation(mdl_shared_p, tmp)
    print("ALL v3.9.1 BODY VALUE, TLS & AUDIT TESTS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
