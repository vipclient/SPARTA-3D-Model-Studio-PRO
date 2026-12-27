"""Regression suite for SPARTA 3D Model Studio PRO v3.7.1: functions that used to fail or silently do nothing.

Real CS 1.6 models are read from the Steam folder and never written to; every result goes to a temporary folder.
  python tests/test_v371_functions.py [core|build|ui]     (no argument runs all three groups)
"""

from __future__ import annotations

import os
import shutil
import struct
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image

from sparta_studio.app_info import friendly_error
from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.v36_headless_render import compute_goldsrc_bone_matrices_np

CSTRIKE = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Half-Life\cstrike")
SAS = CSTRIKE / "models" / "player" / "sas" / "sas.mdl"
AK = CSTRIKE / "models" / "v_ak47.mdl"


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _raises(fn, *words: str) -> str:
    try:
        fn()
    except (ValueError, RuntimeError) as exc:
        text = friendly_error(exc)
        _assert(all(w.lower() in text.lower() for w in words), f"Unclear message: {text}")
        return text
    raise AssertionError("An error was expected")


def _world(mdl, seq: int, frame: float) -> np.ndarray:
    """World positions of all vertices, the only honest measure that an edit did not move the model."""
    data, bones, out = mdl.raw_bytes, compute_goldsrc_bone_matrices_np(mdl, seq, frame), []

    def i32(at: int) -> int:
        return struct.unpack_from("<i", data, at)[0]

    for part in range(i32(204)):
        base = i32(208) + part * 76
        for k in range(i32(base + 64)):
            sub = i32(base + 72) + k * 112
            n = i32(sub + 80)
            owner = np.frombuffer(data, np.uint8, n, i32(sub + 84))
            pos = np.frombuffer(data, "<f4", n * 3, i32(sub + 88)).reshape(-1, 3)
            out.append(np.einsum("nij,nj->ni", bones[owner][:, :, :3], pos) + bones[owner][:, :, 3])
    return np.concatenate(out)


def _same(a, sa: int, fa: float, b, sb: int, fb: float, what: str) -> None:
    d = float(np.abs(_world(a, sa, fa) - _world(b, sb, fb)).max())
    _assert(d < 0.001, f"{what}: the model moved by {d:.4f} units")


def test_01_bones(tmp: Path) -> None:
    from sparta_studio.core.rig_anim_hitbox import edit_mdl_skeleton

    for src in (SAS, AK):
        old, w = parse_mdl(src), tmp / src.stem
        mid, out = len(old.bones) // 2, w / "out.mdl"
        probe = [(s, old.sequences[s].numframes // 2) for s in (0, 1, len(old.sequences) - 1)]

        def run(action: str, **kw):
            edit_mdl_skeleton(src, w, out, action, **kw)
            return parse_mdl(out)

        new = run("rename", bone_idx=mid, new_name="SPARTA_bone")
        _assert(new.bones[mid].name == "SPARTA_bone", f"{src.name}: rename lost")
        for s, f in probe:
            _same(old, s, f, new, s, f, "rename")
        new = run("add", new_name="SPARTA_mount", parent_idx=1, offset_xyz=[1.0, 2.0, 3.0])
        _assert(len(new.bones) == len(old.bones) + 1 and new.bones[-1].name == "SPARTA_mount", f"{src.name}: bone was not added")
        for s, f in probe:
            _same(old, s, f, new, s, f, "add")
        _assert(len(new.sequences) == len(old.sequences) and len(new.hitboxes) == len(old.hitboxes), "add: lost data")
        _raises(lambda: run("add", new_name=old.bones[0].name), "уже")
    print("      PASS: rename and add on a 111-sequence player model and a weapon, vertices did not move")


def test_02_sequences(tmp: Path) -> None:
    from sparta_studio.core.rig_anim_hitbox import edit_mdl_sequence
    from sparta_studio.core.v13_tools import replace_sequence_events_in_mdl
    from sparta_studio.core.v15_tools import manage_mdl_sequence_action

    for src in (SAS, AK):
        old, w = parse_mdl(src), tmp / src.stem
        out = w / "out.mdl"
        w.mkdir(exist_ok=True)
        k = max(range(len(old.sequences)), key=lambda i: old.sequences[i].numframes if old.sequences[i].numframes < 200 else 0)
        last = old.sequences[k].numframes - 1

        edit_mdl_sequence(src, w, out, k, new_fps=17.0, trim_start=2, trim_end=last - 1)      # the end is not included
        new = parse_mdl(out)
        _assert(new.sequences[k].numframes == last - 3 and abs(new.sequences[k].fps - 17.0) < 0.01, f"{src.name}: trim lost")
        _same(old, k, 5, new, k, 3, "trim")

        manage_mdl_sequence_action(src, k, "reverse", w, out)
        _same(old, k, 0, parse_mdl(out), k, last, "reverse")
        manage_mdl_sequence_action(src, 1, "delete", w, out)
        new = parse_mdl(out)
        _assert([q.label for q in new.sequences] == [q.label for i, q in enumerate(old.sequences) if i != 1], "delete: wrong list")
        _same(old, 4, 0, new, 3, 0, "delete")
        manage_mdl_sequence_action(src, 1, "rename", w, out, new_name="sparta_seq")
        _assert(parse_mdl(out).sequences[1].label == "sparta_seq", "sequence rename lost")

        events = [{"event": 5004, "frame": 1, "options": "weapons/a.wav"}, {"event": 5004, "frame": 3, "options": "weapons/b.wav"}]
        replace_sequence_events_in_mdl(src, w, out, k, events)
        new = parse_mdl(out)
        _assert([(e.frame, e.options) for e in new.sequences[k].events] == [(1, "weapons/a.wav"), (3, "weapons/b.wav")], "events lost")
        _same(old, k, 5, new, k, 5, "events")
    print("      PASS: trim, FPS, reverse, delete, rename and events reach the file, other animations are untouched")


def test_03_lazy_frames_and_messages(_tmp: Path) -> None:
    mdl = parse_mdl(SAS)
    frames = mdl.sequences[0].frames
    _assert(frames is mdl.sequences[0].frames and len(frames) == mdl.sequences[0].numframes, "lazy frames are wrong")
    text = friendly_error(PermissionError(13, "denied", "C:/a.mdl"))
    _assert("Нет доступа" in text and "Traceback" not in text, "permission message")
    _assert("KeyError" in friendly_error(KeyError("x")) and "журнал" in friendly_error(KeyError("x")), "internal error message")
    print("      PASS: frames are decoded once on demand, messages are readable")


def test_04_compiler(tmp: Path) -> None:
    from sparta_studio.core.smd_qc import _sanitize_bmps_for_studiomdl, compile_qc, decompile_mdl

    dec = decompile_mdl(SAS, tmp / "sas")
    qc, base, size = dec["qc_path"], SAS, 0
    for i in range(2):                      # the second build used to delete its own base model
        res = compile_qc(qc, cwd=dec["out_dir"], fallback_base_mdl=base)
        _assert(res["ok"], f"build {i + 1}: {res.get('hint')}")
        base = Path(res["mdl_path"])
        _assert(i == 0 or base.stat().st_size == size, "the second build differs from the first")
        size = base.stat().st_size
    source = qc.read_text("latin-1")
    qc.write_text("$foo 1\n" + source, "latin-1")
    res = compile_qc(qc, cwd=dec["out_dir"], fallback_base_mdl=base)
    _assert(not res["ok"] and base.is_file() and base.stat().st_size == size, "a failed build destroyed the previous model")
    _assert("foo" in res["hint"] and any("а" <= c <= "я" for c in res["hint"]), f"unclear hint: {res['hint']}")
    _assert(not list(Path(dec["out_dir"]).glob("_sparta*")), "temporary files left")

    bmp = sorted(Path(dec["tex_dir"]).glob("*.bmp"))[0]
    big = Image.new("RGB", (1024, 768), (90, 40, 20)).quantize(256)
    big.save(bmp)
    _assert(_sanitize_bmps_for_studiomdl(dec["out_dir"]) >= 1, "large BMP was ignored")
    with Image.open(bmp) as im:
        _assert(max(im.size) <= 512, f"large BMP was not reduced: {im.size}")
    print("      PASS: repeated and failed builds keep the model, reasons are in Russian, large BMPs are reduced")


def test_05_primitives(tmp: Path) -> None:
    from sparta_studio.core.geometry_ops import create_primitive_mdl

    for name in ("cube", "sphere", "cylinder", "cone", "plane"):
        res = create_primitive_mdl(name, tmp / name, tmp / name / f"{name}.mdl")     # output inside the work folder, as in the menu
        _assert(parse_mdl(res["mdl_path"]).total_triangles() > 0, f"{name} is empty")
    print("      PASS: all five primitives")


def test_06_hats_and_weapon_set(tmp: Path) -> None:
    from sparta_studio.core.cs16_wizards import generate_v_p_w_suite
    from sparta_studio.core.v35_hats_pack_builder import HatSlotItem, build_hats_pack_bundle

    sources = [CSTRIKE / "models" / "w_ak47.mdl", CSTRIKE / "models" / "p_knife.mdl"]
    build_hats_pack_bundle([HatSlotItem(str(p), p.stem) for p in sources], tmp / "hats", pack_name="t371")
    hats = parse_mdl(next((tmp / "hats").rglob("*.mdl")))
    want = sum(parse_mdl(p).total_triangles() for p in sources)
    _assert(hats.total_triangles() == want, f"hats: {hats.total_triangles()} polygons of {want}")

    res = generate_v_p_w_suite(AK, tmp / "w", tmp / "o", "v_ak47")
    for key in ("p_mdl", "w_mdl"):
        _assert(parse_mdl(res[key]).total_triangles() > 0, f"{key} is empty")
    print("      PASS: hats keep every polygon, v_/p_/w_ set is built")


def test_07_texture_resize(tmp: Path) -> None:
    from sparta_studio.core.texture_uv import cleanup_and_dedup_mdl_textures

    out = tmp / "small.mdl"
    cleanup_and_dedup_mdl_textures(SAS, tmp / "w", out, 128)
    old, new = parse_mdl(SAS), parse_mdl(out)
    _assert(max(max(t.width, t.height) for t in new.textures) <= 128, "textures were not reduced")
    _assert(new.total_triangles() == old.total_triangles() and len(new.sequences) == len(old.sequences), "model data lost")
    _assert(all((a.frames == b.frames).all() for a, b in zip(old.sequences[::20], new.sequences[::20])), "animations changed")
    print("      PASS: 128 px textures, polygons and animations are the same")


def test_08_interface(_tmp: Path) -> None:
    from sparta_studio.qt_compat import QtCore, QtWidgets
    from sparta_studio.theme import apply_theme
    from sparta_studio.ui.dialogs import QuickStartWizardDialog, WadManagerDialog

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_theme(app, "dark")
    host = QtWidgets.QWidget()
    before = len(app.topLevelWidgets())
    t = time.perf_counter()
    dlg = QuickStartWizardDialog("v_ak47.mdl", parent=host)
    took = time.perf_counter() - t
    _assert(len(app.topLevelWidgets()) == before + 1, "tool cards were created as separate windows")
    dlg.show()
    dlg.edSearch.setText("звук")
    app.processEvents()
    cards = [c for _cid, _h, _g, group in dlg.grid._sections for c in group]
    found = sum(c.isVisible() for c in cards)
    _assert(0 < found < len(cards), "search does not filter")
    dlg.edSearch.setText("")
    app.processEvents()
    _assert(all(c.isVisible() for c in cards), "cards did not come back")
    for theme in ("light", "dark"):
        apply_theme(app, theme)
        _assert(bool(app.styleSheet()), "style is missing after the switch")

    QtCore.QTimer.singleShot(0, dlg.accept)
    (dlg.exec if hasattr(dlg, "exec") else dlg.exec_)()
    QtCore.QCoreApplication.sendPostedEvents(None, 52)       # DeferredDelete
    _assert(not host.findChildren(QtWidgets.QDialog), "a closed window stays in memory")

    wad = WadManagerDialog(parent=host)
    wad._load_wad_path(CSTRIKE / "cstrike.wad")
    total = wad.listWad.count()
    name = wad.entries[total // 2].name
    wad.edSearch.setText(name)
    _assert(0 < wad.listWad.count() < total and name.lower() in wad._current_entry().name.lower(), "WAD search picked another texture")
    wad.edSearch.setText("no_such_texture")
    _assert(wad.listWad.count() == 0 and wad._current_entry() is None and not wad.lblTexDetail.text(), "old preview stayed after an empty search")
    print(f"      PASS: tools window in {took * 1000:.0f} ms, search, WAD search, theme switch, closed windows are freed")


GROUPS = {
    "core": [test_01_bones, test_02_sequences, test_03_lazy_frames_and_messages],
    "build": [test_04_compiler, test_05_primitives, test_06_hats_and_weapon_set, test_07_texture_resize],
    "ui": [test_08_interface],
}


def main() -> int:
    tests = GROUPS[sys.argv[1]] if len(sys.argv) > 1 else [t for g in GROUPS.values() for t in g]
    if not SAS.is_file() or not AK.is_file():
        print(f"SKIP: CS 1.6 models are not found in {CSTRIKE}")
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="sparta_t371_"))
    try:
        for i, fn in enumerate(tests, 1):
            print(f"[{i}/{len(tests)}] {fn.__name__}", flush=True)
            work = tmp / fn.__name__
            work.mkdir()
            fn(work)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\nALL {len(tests)}/{len(tests)} v3.7.1 FUNCTION TESTS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
