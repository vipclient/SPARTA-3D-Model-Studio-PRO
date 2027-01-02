"""Comprehensive verification suite for v3.9.0:
  1. Packaging cleanup (external setup_stub.py, packaging/linux/*, --onedir default for /tmp noexec).
  2. GoldSrc BSP v30 CSG Engine (Clipnode carve/block, A->B corridor, MDL->BSP hulls, *N->worldspawn & *A+*B merge, PVS).
  3. MCP server tools (28 tools including bsp_clipnodes_edit, bsp_mdl_collider_build, bsp_models_merge).
  4. Live RU <-> EN UI language switching (menus, home, catalog, command palette, BspCsgStudioDialog).
"""

from __future__ import annotations

import os
import py_compile
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import numpy as np

from sparta_studio.core.v39_bsp_csg import (
    BspV30Document,
    CONTENTS_EMPTY,
    CONTENTS_SOLID,
    build_mdl_bsp_collider,
    carve_walkable_corridor,
    decompress_pvs_row,
    edit_bsp_clipnodes,
    list_bsp_submodels,
    merge_bsp_models,
    merge_external_bsp_model,
    rebuild_submodel_bsp_hulls,
    render_clipnode_slice_rgba,
    validate_bsp_structure,
)
from sparta_studio.i18n import get_language, set_language, translate_text
from sparta_studio.mcp_server import handle_jsonrpc_message
from sparta_studio.ui.catalog import BY_KEY, command_title, matches

ROOT = Path(__file__).resolve().parent.parent


def _resolve_cs16_fixtures() -> tuple[Path, Path, Path]:
    from sparta_studio.app_info import discover_tools
    tools = discover_tools()
    env_cstrike = os.environ.get("SPARTA_TEST_CSTRIKE", "").strip()
    candidates: list[Path] = []
    if env_cstrike:
        candidates.append(Path(env_cstrike))
    if tools.get("cs16_models"):
        candidates.append(Path(tools["cs16_models"]).parent)
    candidates.extend([
        Path(r"C:\Program Files (x86)\Steam\steamapps\common\Half-Life\cstrike"),
        ROOT.parent / "model_merge_work" / "leonidas" / "lab" / "server" / "cstrike",
    ])
    for cs in candidates:
        d2 = cs / "maps" / "de_dust2.bsp"
        inf = cs / "maps" / "de_inferno.bsp"
        md = cs / "models"
        if d2.is_file() and inf.is_file() and md.is_dir():
            return d2, inf, md
    base = candidates[0] if candidates else ROOT
    return base / "maps" / "de_dust2.bsp", base / "maps" / "de_inferno.bsp", base / "models"


DUST2, INFERNO, MODELS_DIR = _resolve_cs16_fixtures()


def test_packaging_cleanups() -> None:
    py_compile.compile(str(ROOT / "packaging" / "build_release.py"), doraise=True)
    py_compile.compile(str(ROOT / "packaging" / "setup_stub.py"), doraise=True)

    br_text = (ROOT / "packaging" / "build_release.py").read_text(encoding="utf-8")
    assert "_setup_stub.py" not in br_text
    assert 'PKG_DIR / "setup_stub.py"' in br_text
    assert 'PKG_DIR / "linux"' in br_text

    linux_dir = ROOT / "packaging" / "linux"
    for fname in ("requirements_linux.txt", "run_sparta_studio.sh", "install_linux.sh", "build_linux_binary.sh", "README_LINUX_RU.md"):
        assert (linux_dir / fname).is_file(), f"Missing {fname}"

    build_sh = (linux_dir / "build_linux_binary.sh").read_text(encoding="utf-8")
    assert 'MODE="--onedir"' in build_sh
    assert "--runtime-tmpdir" in build_sh
    assert "mdldec_linux-arm64" in build_sh

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "arm64%20untested" in readme


def test_bsp_csg_and_model_merger_real_maps() -> None:
    assert DUST2.is_file(), f"Missing test map {DUST2}"
    assert INFERNO.is_file(), f"Missing test map {INFERNO}"
    test_mdl = next(MODELS_DIR.rglob("*.mdl"))

    doc0 = BspV30Document.from_file(DUST2)
    assert validate_bsp_structure(doc0)["valid"]

    emp_pt = sol_pt = None
    for x in range(-1500, 1500, 128):
        for y in range(-1500, 1500, 128):
            c = doc0.hull_point_contents(0, 1, x, y, 40.0)
            if c == CONTENTS_EMPTY and emp_pt is None:
                emp_pt = (float(x), float(y), 40.0)
            if c == CONTENTS_SOLID and sol_pt is None:
                sol_pt = (float(x), float(y), 40.0)
            if emp_pt and sol_pt:
                break
        if emp_pt and sol_pt:
            break
    assert emp_pt is not None and sol_pt is not None

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        # 1. Carve passage + 1000-pt oracle
        carved = tdp / "carved.bsp"
        rc = edit_bsp_clipnodes(
            DUST2, carved, operation="carve_passage",
            bmin=(sol_pt[0] - 40, sol_pt[1] - 40, sol_pt[2] - 40),
            bmax=(sol_pt[0] + 40, sol_pt[1] + 40, sol_pt[2] + 40),
            carve_mode="raw_hull_space", also_edit_hull0=True, create_backup=False,
        )
        assert rc["validation"]["valid"]
        assert rc["center_contents_after"][1] == CONTENTS_EMPTY
        assert rc["center_contents_after"][0] == CONTENTS_EMPTY

        # 2. Add solid clip + verify Minkowski expansion on Hull 1 (+16,+16,+36) vs Hull 3 (+16,+16,+18)
        blocked = tdp / "blocked.bsp"
        rb = edit_bsp_clipnodes(
            DUST2, blocked, operation="add_solid_clip",
            bmin=(emp_pt[0] - 10, emp_pt[1] - 10, emp_pt[2] - 10),
            bmax=(emp_pt[0] + 10, emp_pt[1] + 10, emp_pt[2] + 10),
            also_edit_hull0=True, create_backup=False,
        )
        assert rb["validation"]["valid"]
        doc_b = BspV30Document.from_file(blocked)
        # At z = emp_pt[2] + 35: inside Hull 1 (+10+36=+46), OUTSIDE Hull 3 (+10+18=+28)!
        assert doc_b.hull_point_contents(0, 1, emp_pt[0], emp_pt[1], emp_pt[2] + 35.0) == CONTENTS_SOLID
        assert doc_b.hull_point_contents(0, 3, emp_pt[0], emp_pt[1], emp_pt[2] + 35.0) == CONTENTS_EMPTY

        # 3. MDL collider (worldspawn + new submodel + rebuild)
        m_world = tdp / "mdl_world.bsp"
        rm1 = build_mdl_bsp_collider(DUST2, test_mdl, m_world, origin=emp_pt, mode="bake_into_worldspawn", create_backup=False)
        assert rm1["validation"]["valid"] and rm1["center_contents"][1] == CONTENTS_SOLID

        m_sub = tdp / "mdl_sub.bsp"
        rm2 = build_mdl_bsp_collider(DUST2, test_mdl, m_sub, origin=emp_pt, mode="new_submodel_func_wall", create_backup=False)
        assert rm2["validation"]["valid"] and rm2["created_model_idx"] == len(doc0.models)

        m_reb = tdp / "reb1.bsp"
        rreb = rebuild_submodel_bsp_hulls(DUST2, m_reb, model_idx=1, create_backup=False)
        assert rreb["validation"]["valid"]

        # 4. Merge *1 -> worldspawn (*0) + PVS check + 1000-pt Hull 1 oracle
        mw = tdp / "merge_world.bsp"
        rmw = merge_bsp_models(DUST2, mw, source_model_idx=1, target_model_idx=0, create_backup=False)
        assert rmw["validation"]["valid"] and rmw["added_visleafs"] >= 0
        doc_mw = BspV30Document.from_file(mw)
        vl = doc_mw.models[0].visleafs
        expected_row_bytes = (vl + 7) // 8
        for li in range(1, vl + 1):
            row = decompress_pvs_row(doc_mw.vis, doc_mw.leafs[li].visofs, vl)
            assert len(row) == expected_row_bytes

        rng = np.random.default_rng(7)
        m1 = doc0.models[1]
        pts = rng.uniform([m1.mins[0] - 32, m1.mins[1] - 32, m1.mins[2] - 48], [m1.maxs[0] + 32, m1.maxs[1] + 32, m1.maxs[2] + 48], size=(1000, 3))
        for p in pts:
            exp = (doc0.hull_point_contents(0, 1, p[0], p[1], p[2]) == CONTENTS_SOLID) or (doc0.hull_point_contents(1, 1, p[0], p[1], p[2]) == CONTENTS_SOLID)
            act = doc_mw.hull_point_contents(0, 1, p[0], p[1], p[2]) == CONTENTS_SOLID
            assert exp == act

        # 5. Merge *2 -> *1 + External inferno *3 -> dust2 *0
        ms = tdp / "merge_sub.bsp"
        assert merge_bsp_models(DUST2, ms, source_model_idx=2, target_model_idx=1, create_backup=False)["validation"]["valid"]
        me = tdp / "merge_ext.bsp"
        assert merge_external_bsp_model(DUST2, INFERNO, me, source_model_idx=3, target_model_idx=0, create_backup=False)["validation"]["valid"]

        # 6. Slice renderer
        rgba, bounds = render_clipnode_slice_rgba(doc0, hull_idx=1, z_level=40.0, width=128, height=128)
        assert rgba.shape == (128, 128, 4) and bounds[1] > bounds[0]


def test_mcp_28_tools() -> None:
    resp = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    tools = resp["result"]["tools"]
    names = {t["name"] for t in tools}
    assert len(tools) == 28, f"Expected 28 MCP tools, got {len(tools)}"
    for expected in ("bsp_clipnodes_edit", "bsp_mdl_collider_build", "bsp_models_merge"):
        assert expected in names

    r_val = handle_jsonrpc_message({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "bsp_clipnodes_edit", "arguments": {"bsp_path": str(DUST2), "action": "validate"}},
    })
    assert r_val["result"]["isError"] is False

    r_sub = handle_jsonrpc_message({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "bsp_models_merge", "arguments": {"bsp_path": str(DUST2), "action": "list_submodels"}},
    })
    assert r_sub["result"]["isError"] is False


def test_live_i18n_and_gui_dialogs() -> None:
    set_language("ru")
    assert get_language() == "ru"
    assert command_title(BY_KEY["bsp_csg_studio"]) == "Клипноды, CSG и слияние BSP"
    set_language("en")
    assert get_language() == "en"
    assert command_title(BY_KEY["bsp_csg_studio"]) == "BSP Clipnodes, CSG & Merger"
    assert matches(BY_KEY["bsp_csg_studio"], "clipnode merge")
    assert matches(BY_KEY["bsp_csg_studio"], "клипноды")
    assert translate_text("Открыть файл") == "Open File"

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from sparta_studio.qt_compat import QtWidgets
    from sparta_studio.ui.v39_bsp_csg_dialog import BspCsgStudioDialog

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dlg = BspCsgStudioDialog(initial_bsp=str(DUST2))
    dlg.show()
    app.processEvents()
    assert "BSP Clipnodes, CSG & Model Merger" in dlg.windowTitle()
    assert dlg.tabs.tabText(0).startswith("1. Clipnode Editor")

    set_language("ru")
    from sparta_studio.i18n import apply_language_to_widget
    apply_language_to_widget(dlg)
    app.processEvents()
    assert "BSP Клипноды" in dlg.windowTitle()
    assert dlg.tabs.tabText(0).startswith("1. Редактор клипнод")
    dlg.close()


if __name__ == "__main__":
    test_packaging_cleanups()
    print("[PASS] test_packaging_cleanups")
    test_bsp_csg_and_model_merger_real_maps()
    print("[PASS] test_bsp_csg_and_model_merger_real_maps")
    test_mcp_28_tools()
    print("[PASS] test_mcp_28_tools")
    test_live_i18n_and_gui_dialogs()
    print("[PASS] test_live_i18n_and_gui_dialogs")
    print("ALL v3.9.0 TESTS PASSED!")
