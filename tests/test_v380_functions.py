"""Regression suite for SPARTA 3D Model Studio PRO v3.8.0: animation editor, pose check, cloth sway, precache counter,
build comparison and server upload.

Real CS 1.6 models are read from the Steam folder and never written to. The upload is tested against a local SFTP server on 127.0.0.1.
  python tests/test_v380_functions.py [anim|server|ui]     (no argument runs all groups)
"""

from __future__ import annotations

import bz2
import os
import shutil
import struct
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np

from sparta_studio.app_info import friendly_error
from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.v38_anim_core import bind_pose, decode_poses, euler_to_mat, mat_to_euler, mat_to_rotvec, rotvec_to_mat, world_matrices, write_sequences

CSTRIKE = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Half-Life\cstrike")
SAS = CSTRIKE / "models" / "player" / "sas" / "sas.mdl"
AK = CSTRIKE / "models" / "v_ak47.mdl"


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _raises(fn, *words: str) -> str:
    try:
        fn()
    except (ValueError, RuntimeError, OSError) as exc:
        text = friendly_error(exc)
        _assert(all(w.lower() in text.lower() for w in words), f"Unclear message: {text}")
        return text
    raise AssertionError("An error was expected")


def _raw(mdl, si: int, skip: set = frozenset()) -> np.ndarray:
    nb = max(1, mdl.sequences[si].numblends)
    p = np.stack([decode_poses(mdl, si, b) for b in range(nb)])
    return np.delete(p, sorted(skip), axis=2)


# ---------------------------------------------------------------------------
# Animation
# ---------------------------------------------------------------------------

def test_01_rotation_maths(_tmp: Path) -> None:
    rng = np.random.default_rng(1)
    ang = rng.uniform(-np.pi, np.pi, (4000, 3))
    ang[:200, 1] = np.pi / 2 * rng.choice([-1, 1], 200)
    m = euler_to_mat(ang)
    _assert(np.abs(euler_to_mat(mat_to_euler(m)) - m).max() < 1e-3, "Euler round trip")
    v = rng.normal(size=(4000, 3))
    v *= (rng.uniform(0, np.pi, 4000) / np.linalg.norm(v, axis=1))[:, None]
    v[0], v[1] = 0, (np.pi, 0, 0)
    r = rotvec_to_mat(v)
    _assert(np.abs(rotvec_to_mat(mat_to_rotvec(r)) - r).max() < 1e-4, "Axis-angle round trip")
    print("      PASS: rotations survive a round trip, poles and 180 degrees included")


def test_02_write_sequences(tmp: Path) -> None:
    for src in (SAS, AK):
        mdl = parse_mdl(src)
        n, names = len(mdl.bones), [b.name for b in mdl.bones]
        si = next(i for i, s in enumerate(mdl.sequences) if s.numblends > 1) if src == SAS else 3
        bone = names.index("Bip01 Head") if "Bip01 Head" in names else n // 2
        cur = _raw(mdl, si)[:, :, bone].copy()
        # A turn far outside the stored range: the scale has to grow and nobody else may move
        cur[..., 3:6] += np.linspace(0, 2.0, cur.shape[1])[None, :, None]
        cur[..., :3] += np.linspace(0, 40.0, cur.shape[1])[None, :, None]
        poses = decode_poses(mdl, 0)
        new = np.repeat(poses[:1], 25, axis=0)
        new[:, bone, 3] += np.sin(np.linspace(0, 2 * np.pi, 25)) * 0.5
        out = tmp / src.name
        write_sequences(src, out, {si: {"bones": {bone: cur}, "frames": cur.shape[1]}},
                        [{"name": "my_inspect", "poses": new, "fps": 24, "loop": True, "events": [(3, 5004, 0, b"weapons/ak47_clipin.wav".ljust(64, b"\0"))], "like": 0}])
        res = parse_mdl(out)
        _assert(len(res.sequences) == len(mdl.sequences) + 1, "sequence count")
        for k, s in enumerate(mdl.sequences):
            q = res.sequences[k]
            _assert((q.label, q.numframes, q.fps, q.numblends) == (s.label, s.numframes, s.fps, s.numblends), f"{s.label}: header changed")
            _assert(np.array_equal(_raw(mdl, k, {bone}), _raw(res, k, {bone})), f"{s.label}: another bone moved")
            if k != si:
                a, b = _raw(mdl, k)[:, :, bone], _raw(res, k)[:, :, bone]
                tol = np.array(res.bones[bone].scale) * 0.51 + 1e-6
                _assert((np.abs(a - b) <= tol).all(), f"{s.label}: the edited bone lost precision {np.abs(a - b).max()}")
        got = _raw(res, si)[:, :, bone]
        d = np.abs(euler_to_mat(got[..., 3:6]) - euler_to_mat(cur[..., 3:6])).max()
        _assert(d < 2e-3 and np.abs(got[..., :3] - cur[..., :3]).max() < 2e-2, f"written motion differs: {d}")
        last = res.sequences[-1]
        _assert(last.label == "my_inspect" and last.numframes == 25 and abs(last.fps - 24) < 1e-6 and last.numblends == 1, "new sequence header")
        _assert(np.abs(world_matrices(decode_poses(res, len(res.sequences) - 1), [b.parent for b in res.bones])
                       - world_matrices(new, [b.parent for b in mdl.bones])).max() < 0.05, "new sequence motion")
        _assert(last.events and last.events[0].frame == 3, "event of the new sequence")
        # Shorter and longer
        for frames in (5, 60):
            full = _raw(mdl, 0)
            idx = np.linspace(0, full.shape[1] - 1, frames).round().astype(int)
            write_sequences(src, tmp / "len.mdl", {0: {"bones": {b: full[:, idx, b] for b in range(n)}, "frames": frames}})
            r2 = parse_mdl(tmp / "len.mdl")
            _assert(r2.sequences[0].numframes == frames and np.array_equal(_raw(mdl, 1), _raw(r2, 1)), "length change broke a neighbour")
        _raises(lambda: write_sequences(src, tmp / "x.mdl", append=[{"name": mdl.sequences[0].label, "poses": new}]), "уже есть")
    print("      PASS: one bone rewritten, others identical bit for bit, new sequence, blends, length change")


def test_05_editor(tmp: Path) -> None:
    from sparta_studio.core.v38_anim_editor import MOTIONS, WHOLE, AnimEdit
    mdl = parse_mdl(AK)
    pa = [b.parent for b in mdl.bones]
    ed = AnimEdit(mdl, 0)
    base = ed.poses().copy()
    b = next(i for i, p in enumerate(pa) if p > 0)
    _raises(lambda: ed.save(AK, tmp / "none.mdl"), "Изменений нет")
    f, last = ed.frames // 2, ed.frames - 1
    w0 = ed.world(f)
    ed.begin()
    ed.turn(b, f, (0, 0, 1), 0.5)
    w1 = ed.world(f)
    _assert(np.abs(w1[b, :, :3] - rotvec_to_mat(np.array([0, 0, 0.5])) @ w0[b, :, :3]).max() < 1e-9 and np.abs(w1[b, :, 3] - w0[b, :, 3]).max() < 1e-9, "world turn")
    ed.move(b, f, (1.0, 2.0, 3.0))
    _assert(np.abs(ed.world(f)[b, :, 3] - w0[b, :, 3] - (1, 2, 3)).max() < 1e-9, "world shift")
    ed.set_key(b, 0, np.zeros(3), np.zeros(3))
    ed.set_key(b, last, np.zeros(3), np.zeros(3))
    _assert(np.abs(euler_to_mat(ed.poses()[[0, last], :, 3:]) - euler_to_mat(base[[0, last], :, 3:])).max() < 1e-9, "neutral keys keep the ends")
    d = [np.linalg.norm(ed.correction(b)[1][i]) for i in range(f + 1)]
    _assert(all(y >= x - 1e-9 for x, y in zip(d, d[1:])), "smooth growth to the key")
    edited = ed.poses().copy()
    _assert(ed.undo() and np.array_equal(ed.poses(), base) and ed.redo() and np.allclose(ed.poses(), edited), "undo and redo")
    ed.turn(WHOLE, f, (1, 0, 0), 0.3)
    pose = ed.copy_pose(f)
    ed.paste_pose(1, pose)
    _assert(np.abs(world_matrices(ed.poses()[1][None], pa) - world_matrices(pose[None], pa)).max() < 1e-6, "pasted pose")
    ed.close_loop()
    _assert(np.abs(ed.world(0) - ed.world(last)).max() < 1e-6, "closed loop")
    ed.save(AK, tmp / "a.mdl")
    res = parse_mdl(tmp / "a.mdl")
    _assert(np.abs(world_matrices(decode_poses(res, 0), pa) - world_matrices(ed.poses(), pa)).max() < 0.02, "saved motion differs from the preview")
    _assert(all(np.array_equal(_raw(mdl, k), _raw(res, k)) or np.abs(_raw(mdl, k) - _raw(res, k)).max() < 2e-3 for k in range(1, len(mdl.sequences))), "other animations moved")
    ed.set_length(ed.frames * 2)
    ed.fps = 45.0
    ed.save(AK, tmp / "b.mdl")
    res = parse_mdl(tmp / "b.mdl")
    _assert(res.sequences[0].numframes == ed.frames and abs(res.sequences[0].fps - 45) < 1e-6 and [e.event for e in res.sequences[0].events] == [e.event for e in mdl.sequences[0].events], "length, speed, events")
    for kind in MOTIONS:
        new = AnimEdit(mdl, None, name="sp_" + kind, source=(0, 0), frames=40, fps=30)
        new.apply_motion(kind)
        out = new.save(AK, tmp / f"{kind}.mdl")
        res = parse_mdl(tmp / f"{kind}.mdl")
        _assert(res.sequences[out["seq"]].label == "sp_" + kind and np.abs(world_matrices(decode_poses(res, out["seq"]), pa) - world_matrices(new.poses(), pa)).max() < 0.02, kind)
        # The weapon and the hands move as one body: distances between bones stay
        w = world_matrices(new.poses(), pa)[:, :, :, 3]
        dist = np.linalg.norm(w[:, :, None] - w[:, None], axis=-1)
        _assert(np.abs(dist - dist[:1]).max() < 1e-6, f"{kind}: the weapon fell apart")
    # Aiming: the correction goes into every blend
    p = parse_mdl(SAS)
    si = next(i for i, s in enumerate(p.sequences) if s.numblends > 1)
    e2 = AnimEdit(p, si)
    head = next(x.index for x in p.bones if x.name == "Bip01 Head")
    e2.turn(head, 0, (0, 0, 1), 0.4)
    e2.save(SAS, tmp / "sas.mdl")
    r2 = parse_mdl(tmp / "sas.mdl")
    _assert(all(np.abs(euler_to_mat(decode_poses(r2, si, k)[:, head, 3:]) - euler_to_mat(decode_poses(p, si, k)[:, head, 3:])).max() > 0.05 for k in range(p.sequences[si].numblends)), "blends")
    print("      PASS: turn, shift, smooth keys, undo, copy pose, loop, length, ready motions, aiming blends, saved file = preview")


def test_06_sway(tmp: Path) -> None:
    from sparta_studio.core.v38_sway import apply_sway, list_pieces
    mdl = parse_mdl(SAS)
    pieces = list_pieces(mdl)
    ids = [p["id"] for p in pieces if p["texture"].lower().startswith("backpack")][:2]
    pa = [b.parent for b in mdl.bones]

    def world(m, mats, normals: bool = False) -> list:
        out = []
        for bp in m.bodyparts:
            for sm in bp.submodels:
                for me in sm.meshes:
                    w = mats[(me.norm_bones if normals else me.vert_bones).astype(int)]
                    out.append(np.einsum("nij,nj->ni", w[..., :3], me.normals) if normals else np.einsum("nij,nj->ni", w[..., :3], me.positions) + w[..., 3])
        return out
    for kind in ("cloak", "hair", "wings", "tail"):
        res = apply_sway(SAS, tmp / f"{kind}.mdl", ids, kind)
        new = parse_mdl(tmp / f"{kind}.mdl")
        pb = [b.parent for b in new.bones]
        n = len(mdl.bones)
        _assert(len(new.bones) == n + res["bones_added"] and res["sequences"] > 20, f"{kind}: {res}")
        ma, mb = world_matrices(bind_pose(mdl)[None], pa)[0], world_matrices(bind_pose(new)[None], pb)[0]
        for flag in (False, True):
            _assert(max(np.abs(a - b).max() for a, b in zip(world(mdl, ma, flag), world(new, mb, flag))) < 1e-3, f"{kind}: the model changed its shape")
        for s in mdl.sequences:
            _assert(np.array_equal(decode_poses(mdl, s.index), decode_poses(new, s.index)[:, :n]), f"{kind}: {s.label}: old bones moved")
        run = next(s for s in new.sequences if s.label == "run")
        p = decode_poses(new, run.index)
        _assert(np.ptp(p[:, n:, 3:], axis=0).max() > 0.02 and np.abs(p[0] - p[-1])[n:].max() < 1e-6, f"{kind}: no motion or a jump in the loop")
    _raises(lambda: apply_sway(SAS, tmp / "x.mdl", []), "Отметьте")
    _raises(lambda: apply_sway(SAS, tmp / "x.mdl", ids, "tail", bones=8, separate=True, attach=999), "кость")
    print("      PASS: cloak, hair, wings, tail; shape and old animations are untouched, the loop has no jump")


def test_07_pose_check(tmp: Path) -> None:
    from sparta_studio.core.mdl_binary_edit import _bodypart_models, _i, _load
    from sparta_studio.core.v38_pose_check import check_all_poses, stretched_triangles
    for src in (SAS, AK):
        rep = check_all_poses(src)
        _assert(rep["bad"] == 0 and rep["warn"] == 0 and rep["checked"] == len(parse_mdl(src).sequences), f"{src.name}: a stock model is reported {rep['joints'][:2]}")
    # Break the model on purpose: a few points of the chest follow a hand
    buf = _load(SAS)
    names = [b.name for b in parse_mdl(SAS).bones]
    chest, hand = names.index("Bip01 Spine3"), names.index("Bip01 R Hand")
    m = _bodypart_models(buf)[0]
    mats = world_matrices(bind_pose(parse_mdl(SAS))[None], [b.parent for b in parse_mdl(SAS).bones])[0]
    left = 3
    for k in range(_i(buf, m + 80)):
        if left and buf[_i(buf, m + 84) + k] == chest:
            left -= 1
            buf[_i(buf, m + 84) + k] = hand
            at = _i(buf, m + 88) + k * 12
            p = mats[chest, :, :3] @ np.array(struct.unpack_from("<3f", buf, at)) + mats[chest, :, 3]
            struct.pack_into("<3f", buf, at, *(mats[hand, :, :3].T @ (p - mats[hand, :, 3])))
    (tmp / "sas.mdl").write_bytes(bytes(buf))
    rep = check_all_poses(tmp / "sas.mdl")
    top = rep["joints"][0]
    _assert(rep["bad"] > 0 and "Hand" in top["joint"], f"the tear is not found: {rep['joints'][:1]}")
    _assert(len(stretched_triangles(parse_mdl(tmp / "sas.mdl"), top["seq"], top["frame"], top["blend"])) > 0, "no triangles to show")
    print("      PASS: stock models are clean, a wrong binding is found with its joint, animation and frame")


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------

class SftpStand:
    """A small SFTP server that serves one folder, with switches to imitate failures."""

    def __init__(self, root: Path, posix_rename: bool = True, shell: bool = False) -> None:
        import socket

        import paramiko
        self.root, self.fail_after, self.renames, self.corrupt = root, None, 0, False
        stand = self
        self.key = paramiko.ECDSAKey.generate()

        class Server(paramiko.ServerInterface):
            def check_auth_password(self, user, password):
                return paramiko.AUTH_SUCCESSFUL if (user, password) == ("cs", "secret") else paramiko.AUTH_FAILED

            def get_allowed_auths(self, _user):
                return "password"

            def check_channel_request(self, _kind, _chan):
                return paramiko.OPEN_SUCCEEDED

            def check_channel_exec_request(self, chan, command):
                import hashlib
                import shlex
                if not shell:
                    return False
                f = stand.real(shlex.split(command.decode())[-1])

                def answer():
                    time.sleep(0.01)
                    chan.sendall((hashlib.sha256(f.read_bytes()).hexdigest() + "  x\n").encode())
                    chan.send_exit_status(0)
                    chan.close()
                threading.Thread(target=answer, daemon=True).start()
                return True

        class Handle(paramiko.SFTPHandle):
            def write(self, offset, data):
                if stand.corrupt:
                    data = b"X" + data[1:]
                return super().write(offset, data)

            def stat(self):
                return paramiko.SFTPAttributes.from_stat(os.fstat(self.readfile.fileno()))

        class Fs(paramiko.SFTPServerInterface):
            def _do(self, fn):
                try:
                    fn()
                    return paramiko.SFTP_OK
                except OSError as exc:
                    return paramiko.SFTPServer.convert_errno(exc.errno)

            def list_folder(self, path):
                try:
                    out = []
                    for f in stand.real(path).iterdir():
                        a = paramiko.SFTPAttributes.from_stat(f.stat())
                        a.filename = f.name
                        out.append(a)
                    return out
                except OSError as exc:
                    return paramiko.SFTPServer.convert_errno(exc.errno)

            def stat(self, path):
                try:
                    return paramiko.SFTPAttributes.from_stat(stand.real(path).stat())
                except OSError as exc:
                    return paramiko.SFTPServer.convert_errno(exc.errno)
            lstat = stat

            def open(self, path, flags, attr):
                try:
                    fd = os.open(stand.real(path), flags | getattr(os, "O_BINARY", 0), 0o644)
                except OSError as exc:
                    return paramiko.SFTPServer.convert_errno(exc.errno)
                h = Handle(flags)
                f = os.fdopen(fd, "wb" if flags & os.O_WRONLY else "rb")
                h.readfile = h.writefile = f
                return h

            def remove(self, path):
                return self._do(lambda: stand.real(path).unlink())

            def mkdir(self, path, attr):
                return self._do(lambda: stand.real(path).mkdir())

            def rmdir(self, path):
                return self._do(lambda: stand.real(path).rmdir())

            def chattr(self, path, attr):
                return paramiko.SFTP_OK

            def _swap(self, a, b, overwrite):
                stand.renames += 1
                if stand.fail_after is not None and stand.renames == stand.fail_after:
                    return paramiko.SFTP_FAILURE
                if not overwrite and stand.real(b).exists():
                    return paramiko.SFTP_FAILURE
                return self._do(lambda: os.replace(stand.real(a), stand.real(b)))

            def rename(self, a, b):
                return self._swap(a, b, False)

            def posix_rename(self, a, b):
                return self._swap(a, b, True) if posix_rename else paramiko.SFTP_OP_UNSUPPORTED

        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.transports = []

        def loop():
            while True:
                try:
                    conn, _ = self.sock.accept()
                except OSError:
                    return
                t = paramiko.Transport(conn)
                t.add_server_key(self.key)
                t.set_subsystem_handler("sftp", paramiko.SFTPServer, Fs)
                self.transports.append(t)
                t.start_server(event=threading.Event(), server=Server())
        threading.Thread(target=loop, daemon=True).start()

    def real(self, path: str) -> Path:
        return self.root / path.strip("/")

    def close(self) -> None:
        self.sock.close()
        for t in self.transports:
            t.close()


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_03_server_upload(tmp: Path) -> None:
    import logging

    from sparta_studio.core import v38_deploy as d
    logging.getLogger("paramiko").setLevel(logging.CRITICAL)
    local = tmp / "local"
    for rel, data in {"models/new.mdl": b"IDST" + bytes(300_000), "models/player/x/x.mdl": b"B" * 70_000, "sound/a.wav": b"new sound", "maps/same.bsp": b"same",
                      "addons/amxmodx/plugins/p.amxx": b"x", "models/bad name.mdl": b"x", "models/T.mdl": b"case"}.items():
        (local / rel).parent.mkdir(parents=True, exist_ok=True)
        (local / rel).write_bytes(data)
    for name, posix, shell, bz in (("sftp only", True, False, False), ("shell", True, True, True), ("no posix rename", False, False, False)):
        root = tmp / name.replace(" ", "_")
        for rel, data in {"srv/cstrike/liblist.gam": b"game", "srv/cstrike/sound/a.wav": b"old sound", "srv/cstrike/maps/same.bsp": b"same",
                          "srv/cstrike/models/x.txt": b"1", "srv/fast/maps/same.bsp": b"same", "srv/fast/sound/a.wav.bz2": bz2.compress(b"old sound")}.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(data)
        stand = SftpStand(root, posix, shell)
        try:
            known, hist = tmp / f"known_{stand.port}", tmp / f"hist_{stand.port}"
            t = d.Target("127.0.0.1", "cs", "/srv/cstrike", stand.port, fastdl_root="/srv/fast", bz2=bz)
            before = _tree(root)
            try:
                d.run_check(t, "secret", known, local)
                raise AssertionError("an unknown host must ask")
            except d.UnknownHost as exc:
                _assert(exc.fingerprint.startswith("SHA256:"), "fingerprint")
                d.trust_host(t, exc.key, known)
            _raises(lambda: d.run_check(t, "wrong", known, local), "не принял")
            _raises(lambda: d.run_check(d.Target("127.0.0.1", "cs", "/srv/nothing", stand.port), "secret", known, local), "не найдена")
            _raises(lambda: d.run_check(d.Target("127.0.0.1", "cs", "/srv/../etc", stand.port), "secret", known, local), "полный путь")
            chk = d.run_check(t, "secret", known, local)
            st = {(i["side"], i["rel"], i["packed"]): i["status"] for i in chk["plan"]}
            _assert(st[("server", "maps/same.bsp", False)] == "same" and st[("server", "sound/a.wav", False)] == "changed" and st[("server", "models/new.mdl", False)] == "new", f"plan {st}")
            _assert(not any("addons" in i["rel"] or " " in i["rel"] for i in chk["plan"]) and len(chk["skipped"]) == 2, "plugins must not be uploaded")
            _assert(not bz or st[("fastdl", "sound/a.wav", True)] == "changed", "bz2 plan")

            # Damaged transfer, then a failure in the middle of the swap: the server stays as it was
            stand.corrupt = True
            _raises(lambda: d.run_upload(t, "secret", known, chk["plan"], hist), "с ошибкой")
            stand.corrupt = False
            _assert(_tree(root) == before, "a damaged transfer changed the server")
            stand.renames, stand.fail_after = 0, 3 if posix else 4
            if posix:
                stand.fail_after = 3
            err = None
            try:
                d.run_upload(t, "secret", known, chk["plan"], hist)
            except d.DeployError as exc:
                err = str(exc)
            stand.fail_after = None
            if err is not None:
                _assert("возвращены" in err and _tree(root) == before, f"the server was left half updated: {err}")
            else:           # the fallback path retried the rename and succeeded: undo and go on
                d.run_rollback(t, "secret", known, d.list_history(hist)[0]["folder"])
                _assert(_tree(root) == before, "undo after a retried rename")
            _assert(not (root / "srv/cstrike/models/player").exists(), "new folders must be removed")

            cancel = threading.Event()
            cancel.set()
            _raises(lambda: d.run_upload(t, "secret", known, chk["plan"], hist, None, cancel), "отменена")
            _assert(_tree(root) == before, "cancel changed the server")

            res = d.run_upload(t, "secret", known, chk["plan"], hist)
            now = _tree(root)
            for rel in ("models/new.mdl", "models/player/x/x.mdl", "sound/a.wav"):
                _assert(now["srv/cstrike/" + rel] == (local / rel).read_bytes() == now["srv/fast/" + rel], f"{rel} is not uploaded")
                _assert(not bz or bz2.decompress(now[f"srv/fast/{rel}.bz2"]) == (local / rel).read_bytes(), "bz2")
            _assert(not any(".sparta-" in k for k in now) and res["changed"] >= 1, "temporary files are left")
            _raises(lambda: d.run_upload(t, "secret", known, d.run_check(t, "secret", known, local)["plan"], hist), "нечего")
            _assert(b"secret" not in b"".join(_tree(hist).values()), "the password must not be saved")

            # Somebody replaced a file after us: undo keeps it
            (root / "srv/cstrike/sound/a.wav").write_bytes(b"admin edit")
            last = next(h for h in d.list_history(hist) if h["state"] == "done")
            back = d.run_rollback(t, "secret", known, last["folder"])
            _assert(back["conflicts"] == ["/srv/cstrike/sound/a.wav"], f"conflict {back}")
            (root / "srv/cstrike/sound/a.wav").write_bytes(b"new sound")
            d.run_rollback(t, "secret", known, last["folder"])
            _assert(_tree(root) == before, "undo did not return the server")

            # The server changed between the check and the upload
            chk = d.run_check(t, "secret", known, local)
            (root / "srv/cstrike/sound/a.wav").write_bytes(b"someone else")
            _raises(lambda: d.run_upload(t, "secret", known, chk["plan"], hist), "изменился после проверки")
        finally:
            stand.close()
    # A replaced server key must stop the connection
    stand = SftpStand(root)
    try:
        import paramiko
        t.port = stand.port
        d.trust_host(t, paramiko.ECDSAKey.generate(), tmp / "wrong_key")
        _raises(lambda: d.run_check(t, "secret", tmp / "wrong_key", local), "изменился", "подмена")
    finally:
        stand.close()
    print("      PASS: check, copy, verify, failure in the middle, cancel, undo, conflict, unknown and changed server key")


def test_04_build_diff(tmp: Path) -> None:
    from sparta_studio.core.v38_build_diff import collect_update, compare_builds, export_csv
    a, b = tmp / "old" / "cstrike", tmp / "new" / "cstrike"
    for root, files in ((a, {"models/same.mdl": b"1", "models/ch.mdl": b"1", "models/gone.mdl": b"gone", "sound/Ak.wav": b"case", "sprites/m.spr": b"moved", "addons/x.cfg": b"1"}),
                        (b, {"models/same.mdl": b"1", "models/ch.mdl": b"2", "models/add.mdl": b"add", "sound/ak.wav": b"case", "sprites/s/m.spr": b"moved", "addons/x.cfg": b"2"})):
        for rel, data in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(data)
    rep = compare_builds(tmp / "old", tmp / "new")
    got = {r["rel"]: r["status"] for r in rep["rows"]}
    _assert(got == {"models/ch.mdl": "changed", "models/gone.mdl": "missing", "models/add.mdl": "added", "sound/ak.wav": "case", "sprites/s/m.spr": "moved"}, f"diff {got}")
    _assert(rep["same"] == 1 and compare_builds(a, b, False)["counts"]["changed"] == 2, "plugins only on request")
    res = collect_update(rep, tmp / "upd")
    _assert(res["files"] == 4 and (tmp / "upd/models/ch.mdl").read_bytes() == b"2", "update folder")
    _raises(lambda: collect_update(rep, tmp / "upd"), "не пустая")
    _raises(lambda: collect_update(rep, b / "models"), "вне")
    _raises(lambda: compare_builds(a, tmp / "old"), "одна и та же")
    _assert(export_csv(rep, tmp / "r.csv").read_text("utf-8-sig").count("\n") >= 6, "csv")
    print("      PASS: added, changed, lost, moved, letter case, update folder")


def _tiny_bsp(path: Path, entities: str, brushes: int) -> None:
    """The smallest file the counter reads: header, entities, brush models."""
    text = entities.encode("cp1252") + b"\0"
    lumps = [(0, 0)] * 15
    lumps[0], lumps[14] = (124, len(text)), (124 + len(text), brushes * 64)
    path.write_bytes(struct.pack("<i", 30) + b"".join(struct.pack("<2i", *x) for x in lumps) + text + bytes(brushes * 64))


def test_08_precache(tmp: Path) -> None:
    from sparta_studio.core.v38_dump_plugin import save_plugin
    from sparta_studio.core.v38_precache import analyze_precache, map_precache, parse_dump, scan_all_maps
    from sparta_studio.core.v38_precache_base import BASE_MODELS, BASE_SOUNDS

    root = tmp / "cstrike"
    (root / "maps").mkdir(parents=True)
    doors = '{"classname" "worldspawn"}{"classname" "func_door" "model" "*1" "movesnd" "3" "stopsnd" "1"}{"classname" "env_sprite" "model" "sprites/zz_glow.spr"}'
    _tiny_bsp(root / "maps/de_tiny.bsp", doors, 4)
    own = map_precache(root / "maps/de_tiny.bsp")
    _assert(set(own["models"]) == {"maps/de_tiny.bsp", "*1", "sprites/zz_glow.spr"}, f"map models {own['models']}")
    _assert(set(own["sounds"]) == {"doors/doormove3.wav", "doors/doorstop1.wav"}, f"map sounds {own['sounds']}")
    _assert({"*2", "*3"} <= set(map_precache(root / "maps/de_tiny.bsp", rehlds=False)["models"]), "plain HLDS keeps every brush")
    rep = analyze_precache(root, "de_tiny")
    _assert(rep["models"]["used"] == len(set(BASE_MODELS) | set(own["models"])), "models total")
    _assert(rep["sounds"]["used"] == len(set(BASE_SOUNDS) | set(own["sounds"])), "sounds total")
    _assert(rep["models"]["free"] == rep["models"]["limit"] - rep["models"]["used"] and "sprites/zz_glow.spr" in rep["missing"], "free and missing")
    # Too many brush models: the server would stop on this map
    _tiny_bsp(root / "maps/de_heavy.bsp", "".join(f'{{"classname" "func_wall" "model" "*{i}"}}' for i in range(1, 500)), 500)
    (root / "maps/de_broken.bsp").write_bytes(b"not a map")
    rows = scan_all_maps(root)
    _assert(rows[0]["map"] == "de_heavy" and rows[0]["models"] > 511, f"heavy map first {rows[0]}")
    _assert(next(r for r in rows if r["map"] == "de_broken")["error"], "a broken map must not stop the scan")
    # A dump from the server replaces the estimate
    dump = tmp / "de_tiny.txt"
    dump.write_text("SPARTA_PRECACHE 1 de_tiny\nM 2 models/w_a.mdl\nM 3 models/w_b.mdl\nS 1 a.wav\nEND\n", encoding="cp1251")
    r = analyze_precache(root, "de_tiny", dump=dump)
    _assert(r["measured"] and r["sounds"]["used"] == 1 and r["models"]["used"] == 4, f"measured {r['models']}")
    _raises(lambda: analyze_precache(root, "de_heavy", dump=dump), "de_tiny", "de_heavy")
    dump.write_text("SPARTA_PRECACHE 1 de_tiny\nM 2 models/w_a.mdl\n", encoding="cp1251")
    _raises(lambda: parse_dump(dump), "не до конца")
    _raises(lambda: analyze_precache(root, "no_map"), "не найдена")
    files = save_plugin(tmp / "plugin")
    _assert(files[0].read_bytes()[:4] == b"XXMA" and "register_plugin" in files[1].read_text("utf-8"), "measuring plugin")
    print(f"      PASS: map, game and dump are counted, {len(rows)} maps scanned")


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------

def test_09_windows(tmp: Path) -> None:
    from sparta_studio.qt_compat import QtWidgets
    from sparta_studio.ui import v38_anim_dialogs as va
    from sparta_studio.ui import v38_server_dialogs as vs
    from sparta_studio.ui.catalog import BY_KEY

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    boxes: list[str] = []
    for name in ("critical", "warning", "information"):
        setattr(QtWidgets.QMessageBox, name, staticmethod(lambda _p, t, m="", *a: boxes.append(f"{t}: {m}")))

    def wait(cond, sec: float = 60) -> None:
        end = time.time() + sec
        while not cond():
            app.processEvents()
            _assert(time.time() < end and not boxes, f"window did not finish: {boxes}")
            time.sleep(0.005)

    _assert({"anim_editor", "pose_check", "cloth_sway", "precache_counter", "build_diff", "deploy"} <= set(BY_KEY), "commands in the catalogue")
    sas, ak = parse_mdl(SAS), parse_mdl(AK)
    ed = va.AnimEditorDialog(ak)
    ed.show()
    app.processEvents()
    ed.close()

    pc = va.PoseCheckDialog(sas)
    pc.show()
    wait(lambda: pc.report is not None)
    pc.close()

    sw = va.SwayDialog(sas)
    sw.show()
    app.processEvents()
    sw.close()

    root = tmp / "srv" / "cstrike"
    (root / "maps").mkdir(parents=True)
    _tiny_bsp(root / "maps/de_tiny.bsp", '{"classname" "worldspawn"}', 1)
    pr = vs.PrecacheDialog(str(root))
    pr.show()
    pr.cbMap.setCurrentText("de_tiny")
    pr._run()
    wait(lambda: pr.report is not None)
    _assert(pr.tblFiles.rowCount() > 100, "file list is empty")
    pr._run_all()
    wait(lambda: pr.tblMaps.rowCount() == 1)
    pr.close()

    bd = vs.BuildDiffDialog(str(root))
    bd.show()
    app.processEvents()
    bd.close()
    dp = vs.DeployDialog(str(root), data_dir=tmp / "deploy")
    dp.show()
    app.processEvents()
    dp.close()
    _assert(not boxes, f"messages: {boxes}")
    print("      PASS: six windows open, count and check without errors")


GROUPS = {
    "anim": [test_01_rotation_maths, test_02_write_sequences, test_05_editor, test_06_sway, test_07_pose_check],
    "server": [test_03_server_upload, test_04_build_diff, test_08_precache],
    "ui": [test_09_windows],
}


def main() -> int:
    pick = sys.argv[1] if len(sys.argv) > 1 else ""
    tests = GROUPS.get(pick) or [t for g in GROUPS.values() for t in g if pick in t.__name__]
    if not SAS.is_file() or not AK.is_file():
        print(f"SKIP: CS 1.6 models are not found in {CSTRIKE}")
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="sparta_t380_"))
    try:
        for i, fn in enumerate(tests, 1):
            print(f"[{i}/{len(tests)}] {fn.__name__}", flush=True)
            work = tmp / fn.__name__
            work.mkdir()
            fn(work)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\nALL {len(tests)}/{len(tests)} v3.8.0 FUNCTION TESTS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
