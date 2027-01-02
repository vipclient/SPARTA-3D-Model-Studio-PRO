"""Movement for cloaks, hair, wings and tails: a chain of new bones inside the chosen piece and a wave written into animations.

GoldSrc has no cloth simulation, so the motion is baked. Aiming animations keep the piece still: on a player the engine takes
the new bones from the walking animation anyway, because they are added at the end of the skeleton.
"""

from __future__ import annotations

import math
import re
import struct
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from sparta_studio.core.mdl_binary_edit import BONE, MAX_BONES, _bodypart_models, _i, _load, _resize_skeleton, _save, ensure_self_contained
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.v35_bone_rig_paint import _decode_raw_mesh_vert_indices
from sparta_studio.core.v38_anim_core import bind_pose, mat_to_euler, rotvec_to_mat, world_matrices, write_sequences

# amp: swing at the tip, degrees; lift: how far the piece trails while running; freq: swings per second when standing;
# delay: how much the tip is late, turns; way: direction of the swing; stiff: part near the attachment that does not move
PRESETS: dict[str, dict[str, Any]] = {
    "cloak": {"title": "Плащ", "bones": 4, "amp": 18.0, "lift": 24.0, "freq": 0.45, "delay": 0.35, "way": "out", "stiff": 0.15},
    "hair": {"title": "Волосы", "bones": 3, "amp": 14.0, "lift": 20.0, "freq": 0.55, "delay": 0.25, "way": "out", "stiff": 0.30},
    "wings": {"title": "Крылья", "bones": 3, "amp": 24.0, "lift": 0.0, "freq": 0.6, "delay": 0.20, "way": "flap", "stiff": 0.10},
    "tail": {"title": "Хвост", "bones": 5, "amp": 26.0, "lift": 10.0, "freq": 0.7, "delay": 0.60, "way": "side", "stiff": 0.08},
}
WAYS = {"out": "Наружу от тела", "side": "Из стороны в сторону", "flap": "Вверх и вниз"}
MIN_FRAMES = 8


def _speed(label: str) -> float:
    """How fast the player moves in this animation: 0 stands, 1 runs."""
    low = label.lower()
    if "crouchrun" in low or "crouch_run" in low:
        return 0.45
    if "run" in low or "jump" in low or "swim" in low or "fly" in low:
        return 1.0
    return 0.45 if "walk" in low else 0.0


# ---------------------------------------------------------------------------
# Pieces of the mesh
# ---------------------------------------------------------------------------

def _raw_models(buf) -> list[dict[str, Any]]:
    out = []
    for at in _bodypart_models(buf):
        nmesh, meshes = _i(buf, at + 72), _i(buf, at + 76)
        nv, vinfo, verts, nn, ninfo, norms = struct.unpack_from("<6i", buf, at + 80)
        tris = [_decode_raw_mesh_vert_indices(bytes(buf[_i(buf, meshes + k * 20 + 4) : _i(buf, meshes + k * 20 + 4) + 2_000_000])).reshape(-1, 3) for k in range(nmesh)]
        skins = [_i(buf, meshes + k * 20 + 8) for k in range(nmesh)]
        out.append({"nv": nv, "vinfo": vinfo, "verts": verts, "nn": nn, "ninfo": ninfo, "norms": norms, "tris": tris, "skins": skins})
    return out


def _norm_users(buf, model_at: int, mesh: int) -> np.ndarray:
    """Pairs (vertex, normal) used by one mesh."""
    n_buf = len(buf)
    at = _i(buf, _i(buf, model_at + 76) + mesh * 20 + 4)
    out = []
    while 0 <= at and at + 2 <= n_buf:
        cmd = struct.unpack_from("<h", buf, at)[0]
        at += 2
        if cmd == 0:
            return np.concatenate(out).astype(np.int64) if out else np.zeros((0, 2), dtype=np.int64)
        n = abs(cmd)
        if at + n * 8 > n_buf:
            raise ValueError("Повреждены полигоны модели (выход за границы файла).")
        out.append(np.frombuffer(bytes(buf[at : at + n * 8]), dtype="<u2").reshape(-1, 4)[:, :2])
        at += n * 8
        if len(out) > 200000:
            raise ValueError("Повреждены полигоны модели.")
    return np.concatenate(out).astype(np.int64) if out else np.zeros((0, 2), dtype=np.int64)


def _components(tris: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """Connected component of every triangle; vertices in the same place are one vertex, so texture seams do not split a piece."""
    used = np.unique(tris)
    _u, weld = np.unique(np.round(pos[used] * 20).astype(np.int64), axis=0, return_inverse=True)
    weld = np.asarray(weld).ravel()
    look = np.zeros(int(used.max()) + 1, dtype=np.int64)
    look[used] = weld
    t = look[tris]
    label = np.arange(int(weld.max()) + 1)
    while True:
        low = label[t].min(axis=1)
        new = label.copy()
        for k in range(3):
            np.minimum.at(new, t[:, k], low)
        new = new[new]
        if np.array_equal(new, label):
            return label[t[:, 0]]
        label = new


def list_pieces(mdl: MdlModel, min_tris: int = 6) -> list[dict[str, Any]]:
    """Separate pieces of the mesh, the largest first: texture, bones that hold it, triangles for the 3D highlight."""
    buf = mdl.raw_bytes
    world = world_matrices(bind_pose(mdl)[None], [b.parent for b in mdl.bones])[0]
    out: list[dict[str, Any]] = []
    owner = [(bp, sm) for bp in mdl.bodyparts for sm in bp.submodels]
    family = mdl.skinfamilies[0] if mdl.skinfamilies else []
    for flat, m in enumerate(_raw_models(buf)):
        if m["nv"] <= 0:
            continue
        bones = np.frombuffer(buf, dtype=np.uint8, count=m["nv"], offset=m["vinfo"]).astype(np.int64)
        local = np.frombuffer(buf, dtype="<f4", count=m["nv"] * 3, offset=m["verts"]).reshape(-1, 3).astype(np.float64)
        w = world[np.minimum(bones, len(world) - 1)]
        pos = np.einsum("nij,nj->ni", w[..., :3], local) + w[..., 3]
        for k, tris in enumerate(m["tris"]):
            if len(tris) == 0:
                continue
            comp = _components(tris, pos)
            tex = family[m["skins"][k]] if 0 <= m["skins"][k] < len(family) else m["skins"][k]
            name = mdl.textures[tex].name if 0 <= tex < len(mdl.textures) else f"#{tex}"
            for c in np.unique(comp):
                part = tris[comp == c]
                if len(part) < min_tris:
                    continue
                vi = np.unique(part)
                p = pos[vi]
                cnt = np.bincount(bones[vi], minlength=len(mdl.bones))
                bp, sm = owner[flat] if flat < len(owner) else (None, None)
                out.append({
                    "model": flat, "mesh": k, "texture": name, "tris": len(part), "verts": vi, "tri_pos": pos[part], "tri_verts": part,
                    "size": (p.max(axis=0) - p.min(axis=0)), "center": p.mean(axis=0),
                    "bones": [mdl.bones[b].name for b in np.argsort(-cnt)[:3] if cnt[b]], "part": f"{bp.name}: {sm.name}" if bp else "",
                })
    out.sort(key=lambda r: -r["tris"])
    for i, r in enumerate(out):
        r["id"] = i
    return out


# ---------------------------------------------------------------------------
# Chain
# ---------------------------------------------------------------------------

def _default_attach(mdl: MdlModel, world: np.ndarray, pts: np.ndarray, vb: np.ndarray, kind: str) -> int:
    """Bone that holds the top of the piece; a cloak hangs on the spine, not on an arm."""
    names = [b.name.lower() for b in mdl.bones]
    if kind == "hair" and any(n.endswith(" head") for n in names):
        return next(i for i, n in enumerate(names) if n.endswith(" head"))
    top = pts[:, 2] >= np.quantile(pts[:, 2], 0.7) if kind in ("cloak", "hair") else np.ones(len(pts), dtype=bool)
    cnt = np.bincount(vb[top], minlength=len(names))
    if kind in ("cloak", "wings", "tail"):
        limb = re.compile(r"\b(l|r) (arm|upperarm|forearm|hand|finger|thigh|calf|foot|toe|clavicle)")
        body = [i for i, n in enumerate(names) if cnt[i] and not limb.search(n)]
        if body:
            return max(body, key=lambda i: cnt[i])
        spine = [i for i, n in enumerate(names) if n.startswith("bip01 spine")]
        if spine:
            d = np.linalg.norm(world[spine, :, 3] - pts[top].mean(axis=0), axis=1)
            return spine[int(d.argmin())]
    return int(cnt.argmax())


def _chain(pts: np.ndarray, anchor: np.ndarray, kind: str, n: int, stiff: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(joints (n+1, 3), place 0..1 of every vertex along the piece, direction)."""
    c = pts.mean(axis=0)
    if kind in ("cloak", "hair"):
        axis = np.array([0.0, 0.0, -1.0])
    else:
        cov = np.cov((pts - c).T) if len(pts) > 3 else np.eye(3)
        axis = np.linalg.eigh(cov)[1][:, -1]
        lo, hi = c + axis * ((pts - c) @ axis).min(), c + axis * ((pts - c) @ axis).max()
        if np.linalg.norm(hi - anchor) < np.linalg.norm(lo - anchor):
            axis = -axis
    t = pts @ axis
    span = float(t.max() - t.min())
    if span < 1.0:
        raise ValueError("Кусок слишком маленький, чтобы двигаться. Выберите другой.")
    t = (t - t.min()) / span
    joints = []
    for k in range(n + 1):
        at = stiff + (1.0 - stiff) * k / n
        w = np.exp(-(((t - at) / 0.09) ** 2))
        joints.append((pts * w[:, None]).sum(axis=0) / max(w.sum(), 1e-9) if w.sum() > 1e-6 else c + axis * span * (at - 0.5))
    return np.array(joints), t, axis


def sway_sequences(mdl: MdlModel, labels: list[int] | None = None) -> list[int]:
    return [s.index for s in mdl.sequences if s.numblends <= 1 and s.numframes >= MIN_FRAMES and (labels is None or s.index in labels)]


def apply_sway(
    mdl_path: str | Path, out_path: str | Path, piece_ids: list[int], kind: str = "cloak", attach: int | None = None,
    separate: bool | None = None, sequences: list[int] | None = None, **opts,
) -> dict[str, Any]:
    """Add bone chains to the chosen pieces and write the motion. ``opts`` override the numbers of the preset."""
    cfg = {**PRESETS[kind], **{k: v for k, v in opts.items() if v is not None}}
    n = int(cfg["bones"])
    if not 1 <= n <= 8:
        raise ValueError("В цепочке может быть от 1 до 8 костей.")
    if not piece_ids:
        raise ValueError("Отметьте хотя бы один кусок модели.")
    src0, out = Path(mdl_path).resolve(), Path(out_path).resolve()
    with tempfile.TemporaryDirectory(prefix="sparta_sway_") as tmp:
        src = ensure_self_contained(src0, tmp)
        mdl = parse_mdl(src)
        pieces = list_pieces(mdl)
        if min(piece_ids) < 0 or max(piece_ids) >= len(pieces):
            raise ValueError("Список кусков устарел. Откройте окно заново.")
        chosen = [pieces[i] for i in sorted(set(piece_ids))]
        separate = kind == "wings" if separate is None else separate
        groups = [[p] for p in chosen] if separate else [chosen]
        old = len(mdl.bones)
        if old + n * len(groups) > MAX_BONES:
            raise ValueError(f"Костей станет {old + n * len(groups)}, а предел GoldSrc — {MAX_BONES}. Уменьшите число костей или кусков.")
        seqs = sway_sequences(mdl, sequences)
        if not seqs:
            raise ValueError(f"Подходящих анимаций нет: нужны обычные анимации от {MIN_FRAMES} кадров, без прицеливания.")
        buf = _load(src)
        raw = bytes(buf)                # vertices before any change: two pieces may live in one submodel
        parents = [b.parent for b in mdl.bones]
        world = world_matrices(bind_pose(mdl)[None], parents)[0]
        models = _raw_models(buf)
        m_at = _bodypart_models(buf)
        taken = {b.name.lower() for b in mdl.bones}
        records = b""
        chains: list[dict[str, Any]] = []
        names: list[str] = []

        for g, group in enumerate(groups):
            # 1. Vertices of the group with world positions
            sets: dict[int, list[dict[str, Any]]] = {}
            for p in group:
                sets.setdefault(p["model"], []).append(p)
            verts: dict[int, np.ndarray] = {f: np.unique(np.concatenate([p["verts"] for p in ps])) for f, ps in sets.items()}
            pts, vbs = [], []
            for f, vi in verts.items():
                m = models[f]
                vb = np.clip(np.frombuffer(raw, dtype=np.uint8, count=m["nv"], offset=m["vinfo"]).astype(np.int64)[vi], 0, len(world) - 1)
                loc = np.frombuffer(raw, dtype="<f4", count=m["nv"] * 3, offset=m["verts"]).reshape(-1, 3).astype(np.float64)[vi]
                w = world[vb]
                pts.append(np.einsum("nij,nj->ni", w[..., :3], loc) + w[..., 3])
                vbs.append(vb)
            allp, allb = np.concatenate(pts), np.concatenate(vbs)
            root = _default_attach(mdl, world, allp, allb, kind) if attach is None else int(attach)
            if not 0 <= root < old:
                raise ValueError("Выберите кость, к которой крепится кусок.")
            joints, _t, axis = _chain(allp, world[root, :, 3], kind, n, float(cfg["stiff"]))
            # 2. Bones: same orientation as the attachment, so a turn is the same vector in every bone of the chain
            r_att = world[root, :, :3]
            first = old + g * n
            for k in range(n):
                prev = world[root, :, 3] if k == 0 else joints[k - 1]
                local = r_att.T @ (joints[k] - prev)
                num = 1
                while f"sway_{kind}{num}_{k + 1}" in taken:
                    num += 1
                name = f"Sway_{kind}{num}_{k + 1}"
                taken.add(name.lower())
                names.append(name)
                records += name.encode().ljust(32, b"\0") + struct.pack("<2i6i12f", root if k == 0 else first + k - 1, 0, *([-1] * 6), *local, 0, 0, 0, *([0.0] * 6))
            outward = allp.mean(axis=0) - world[root, :, 3]
            outward[2] = 0.0
            if np.linalg.norm(outward) < 0.8:
                outward = np.array([-1.0, 0.0, 0.0])
            outward = outward - axis * (outward @ axis)
            outward /= max(np.linalg.norm(outward), 1e-9)
            goal = {"out": outward, "side": np.cross(axis, outward), "flap": np.array([0.0, 0.0, 1.0])}[cfg["way"]]
            hinge = np.cross(axis, goal)
            if np.linalg.norm(hinge) < 1e-3:
                hinge = np.cross(axis, outward)
            hinge /= max(np.linalg.norm(hinge), 1e-9)
            chains.append({"first": first, "root": root, "hinge": r_att.T @ hinge, "local": [r_att.T @ (joints[k] - (world[root, :, 3] if k == 0 else joints[k - 1])) for k in range(n)]})
            # 3. Rebind: near the attachment to its bone, further down to the chain. Shared points of a seam move together
            stiff_clamped = max(0.0, min(0.95, float(cfg["stiff"])))
            for f, vi in verts.items():
                m = models[f]
                vb_all = np.clip(np.frombuffer(raw, dtype=np.uint8, count=m["nv"], offset=m["vinfo"]).astype(np.int64), 0, len(world) - 1)
                loc = np.frombuffer(raw, dtype="<f4", count=m["nv"] * 3, offset=m["verts"]).reshape(-1, 3).astype(np.float64)
                p_all = np.einsum("nij,nj->ni", world[vb_all][..., :3], loc) + world[vb_all][..., 3]
                d = p_all[vi] @ axis
                lo = (allp @ axis).min()
                place = (d - lo) / max((allp @ axis).max() - lo, 1e-9)
                k = np.clip(np.floor((place - stiff_clamped) / (1.0 - stiff_clamped) * n + 1e-6), -1, n - 1).astype(int)
                for v, kk in zip(vi, k):
                    org = world[root, :, 3] if kk < 0 else joints[kk]
                    buf[m["vinfo"] + int(v)] = root if kk < 0 else first + int(kk)
                    struct.pack_into("<3f", buf, m["verts"] + int(v) * 12, *(r_att.T @ (p_all[v] - org)))
                kv = dict(zip(vi.tolist(), k.tolist()))
                done: set[int] = set()
                for p in sets[f]:
                    for v, nrm in _norm_users(buf, m_at[f], p["mesh"]).tolist():
                        if v not in kv or nrm in done or not (0 <= nrm < m["nn"]):
                            continue
                        done.add(nrm)
                        nb = min(int(raw[m["ninfo"] + nrm]), len(world) - 1)
                        vec = r_att.T @ (world[nb, :, :3] @ np.array(struct.unpack_from("<3f", raw, m["norms"] + nrm * 12)))
                        struct.pack_into("<3f", buf, m["norms"] + nrm * 12, *vec)
                        buf[m["ninfo"] + nrm] = root if kv[v] < 0 else first + kv[v]

        b0 = _i(buf, 144)
        total = old + n * len(groups)
        buf = _resize_skeleton(buf, [*range(old), *([None] * (n * len(groups)))], bytes(buf[b0 : b0 + old * BONE]) + records)

        # 4. Motion: whole swings per loop, so the last frame meets the first
        replace: dict[int, dict[str, Any]] = {}
        for si in seqs:
            s = mdl.sequences[si]
            nf = s.numframes
            speed = _speed(s.label)
            secs = max(nf - 1, 1) / max(s.fps, 1.0)
            turns = max(1, round(secs * cfg["freq"] * (1.0 + 2.0 * speed)))
            u = np.arange(nf) / max(nf - 1, 1)
            bones: dict[int, np.ndarray] = {}
            for ch in chains:
                weights = np.arange(1, n + 1, dtype=np.float64)
                weights /= weights.sum()
                for k in range(n):
                    phase = 2 * math.pi * (turns * u - cfg["delay"] * (k + 1) / n)
                    wave = np.sin(phase)
                    amp = cfg["amp"] * (0.55 + 0.45 * speed)
                    # A cloak must not go into the back: it only swings away from the body
                    ang = amp * (0.5 + 0.5 * wave) if cfg["way"] == "out" else amp * wave
                    lift = cfg["lift"] * speed * (1.0 / n)
                    a = np.radians(lift + ang * weights[k])
                    pose = np.zeros((nf, 6))
                    pose[:, :3] = ch["local"][k]
                    pose[:, 3:6] = mat_to_euler(rotvec_to_mat(np.asarray(ch["hinge"])[None] * a[:, None]))
                    if s.flags & 1 or "death" not in s.label.lower():
                        pose[-1] = pose[0]
                    bones[ch["first"] + k] = pose
            replace[si] = {"bones": bones, "frames": nf}
        mid = Path(tmp) / src0.name
        _save(src, mid, buf)
        res = write_sequences(mid, out, replace)
    before = src0.stat().st_size
    return {**res, "bones_added": total - old, "bones_total": total, "names": names, "attach": [mdl.bones[c["root"]].name for c in chains],
            "sequences": len(seqs), "skipped": len(mdl.sequences) - len(seqs), "growth": res["mdl_size"] - before}


__all__ = ["PRESETS", "WAYS", "apply_sway", "list_pieces", "sway_sequences"]
