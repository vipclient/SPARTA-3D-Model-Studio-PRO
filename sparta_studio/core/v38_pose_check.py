"""Plays every animation of a model and finds the frames where the mesh tears.

GoldSrc binds a vertex to exactly one bone, so a wrong binding shows up as a triangle stretched between two bones.
Each triangle edge that crosses bones is measured in the bind pose and in every frame of every sequence.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import numpy as np

from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.v38_anim_core import bind_pose, decode_poses, gait_bones, gait_for, world_matrices

# An elbow or a knee opens by a few units in every healthy model. Extra length in units, calibrated on the stock CS 1.6
# files: players reach 13.9 (arctic, death3), first-person weapons 2.7.
LIMITS = {"player": (14.0, 20.0), "view": (3.5, 8.0)}
RATIO_MIN = 2.2         # and at least this many times longer than in the bind pose


def limits_for(mdl: MdlModel, name: str = "") -> tuple[float, float]:
    """(warn, bad) for this model: first-person weapons are close to the eye, small tears are visible there."""
    return LIMITS["view" if Path(name or mdl.name).name.lower().startswith("v_") else "player"]


def game_poses(mdl: MdlModel, seq: int, blend: int = 0) -> np.ndarray:
    """Poses as the game shows them: a player who aims or shoots takes the legs from the gait sequence."""
    pose = decode_poses(mdl, seq, blend)
    legs = gait_bones(mdl)
    gait = gait_for(mdl, mdl.sequences[seq].label) if legs else -1
    if gait >= 0 and gait != seq:
        g = decode_poses(mdl, gait)
        pose[:, legs] = g[np.arange(len(pose)) % len(g)][:, legs]
    return pose


def _edges(mdl: MdlModel, body: list[int] | None) -> list[dict[str, Any]]:
    """Unique edges between two bones, grouped by the bone pair."""
    pos, bones, tris = [], [], []
    for bp in mdl.bodyparts:
        for sm in bp.submodels:
            if body is not None and bp.index < len(body) and sm.index != body[bp.index]:
                continue
            for mi, mesh in enumerate(sm.meshes):
                n = len(mesh.positions) // 3 * 3
                if n == 0:
                    continue
                vb = np.asarray(mesh.vert_bones[:n], dtype=np.int64)
                tri = np.arange(n).reshape(-1, 3)
                a = np.concatenate([tri[:, 0], tri[:, 1], tri[:, 2]])
                b = np.concatenate([tri[:, 1], tri[:, 2], tri[:, 0]])
                t = np.tile(np.arange(len(tri)), 3)
                swap = vb[a] > vb[b]
                a, b = np.where(swap, b, a), np.where(swap, a, b)
                cross = vb[a] != vb[b]
                if not cross.any():
                    continue
                a, b, t = a[cross], b[cross], t[cross]
                p = np.asarray(mesh.positions, dtype=np.float32)
                pos.append(np.concatenate([p[a], p[b]], axis=1))
                bones.append(np.stack([vb[a], vb[b]], axis=1))
                tris.append(np.stack([np.full_like(t, bp.index), np.full_like(t, sm.index), np.full_like(t, mi), t], axis=1))
    if not pos:
        return []
    pos, bones, tris = np.concatenate(pos), np.concatenate(bones), np.concatenate(tris)
    key = np.concatenate([bones.astype(np.float32), np.round(pos, 4)], axis=1)
    _u, first, inv = np.unique(np.ascontiguousarray(key).view([("", key.dtype)] * key.shape[1]).ravel(), return_index=True, return_inverse=True)
    inv = np.asarray(inv).ravel()
    order = np.argsort(inv, kind="stable")
    owners = np.split(tris[order], np.cumsum(np.bincount(inv))[:-1])
    pairs, group = np.unique(bones[first], axis=0, return_inverse=True)
    group = np.asarray(group).ravel()
    return [
        {"ba": int(a), "bb": int(b), "pa": pos[first[sel], :3].astype(np.float64), "pb": pos[first[sel], 3:].astype(np.float64),
         "tris": [owners[k] for k in sel]}
        for g, (a, b) in enumerate(pairs) for sel in [np.flatnonzero(group == g)]
    ]


def _lengths(mats: np.ndarray, e: dict[str, Any]) -> np.ndarray:
    """(F, E) edge lengths, measured in the space of the first bone."""
    ma, mb = mats[:, e["ba"]], mats[:, e["bb"]]
    ra_t = np.transpose(ma[:, :, :3], (0, 2, 1))
    rel = ra_t @ mb[:, :, :3]
    off = (ra_t @ (mb[:, :, 3] - ma[:, :, 3])[..., None])[..., 0]
    d = e["pb"][None] @ np.transpose(rel, (0, 2, 1)) + off[:, None] - e["pa"][None]
    return np.sqrt((d * d).sum(axis=-1))


def _joint(names: list[str], a: int, b: int) -> str:
    return " — ".join(sorted((names[a], names[b])))


def check_all_poses(
    mdl_or_path: MdlModel | str | Path,
    body: list[int] | None = None,
    warn: float | None = None,
    bad: float | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event=None,
) -> dict[str, Any]:
    """Run all sequences (first, middle and last blend) and rank the worst frames.

    ``body`` selects one submodel per bodypart; without it every submodel of a pack is checked.
    """
    mdl = mdl_or_path if isinstance(mdl_or_path, MdlModel) else parse_mdl(Path(mdl_or_path))
    auto = limits_for(mdl, "" if isinstance(mdl_or_path, MdlModel) else str(mdl_or_path))
    warn, bad = auto[0] if warn is None else warn, auto[1] if bad is None else bad
    names = [b.name for b in mdl.bones]
    parents = [b.parent for b in mdl.bones]
    parts = _edges(mdl, body)
    findings: list[dict[str, Any]] = []
    joints: dict[str, dict[str, Any]] = {}
    seq_rows: list[dict[str, Any]] = []
    skipped: list[str] = []
    frames_total = 0
    rest = world_matrices(bind_pose(mdl)[None], parents) if mdl.bones else np.zeros((1, 0, 3, 4))
    for e in parts:
        e["rest"] = _lengths(rest, e)[0]
        e["min"] = RATIO_MIN * np.maximum(e["rest"], 0.5)
        e["joint"] = _joint(names, e["ba"], e["bb"])

    for si, seq in enumerate(mdl.sequences):
        if cancel_event is not None and cancel_event.is_set():
            break
        if progress_cb is not None:
            progress_cb(si, len(mdl.sequences), seq.label)
        nb = max(1, seq.numblends)
        worst = {"stretch": 0.0, "frame": 0, "blend": 0, "joint": ""}
        try:
            poses = [(bl, game_poses(mdl, si, bl)) for bl in sorted({0, nb // 2, nb - 1})]
        except (ValueError, IndexError):
            skipped.append(seq.label)
            continue
        for bl, pose in poses:
            frames_total += len(pose)
            mats = world_matrices(pose, parents)
            for e in parts:
                cur = _lengths(mats, e)
                extra = cur - e["rest"]
                hit = (extra >= warn) & (cur >= e["min"])
                if not hit.any():
                    continue
                score = np.where(hit, extra, 0.0)
                f, k = np.unravel_index(int(score.argmax()), score.shape)
                top = float(score[f, k])
                if top > worst["stretch"]:
                    worst.update(stretch=top, frame=int(f), blend=int(bl), joint=e["joint"])
                row = joints.setdefault(e["joint"], {"joint": e["joint"], "stretch": 0.0, "seqs": set(), "tris": set(), "seq": si, "frame": 0,
                                                     "blend": 0, "bones": (e["ba"], e["bb"])})
                row["seqs"].add(si)
                for j in np.flatnonzero(hit.any(axis=0)):
                    row["tris"].update(map(tuple, e["tris"][j].tolist()))
                if top > row["stretch"]:
                    row.update(stretch=top, seq=si, frame=int(f), blend=int(bl))
        if worst["stretch"] > 0:
            seq_rows.append({"seq": si, "label": seq.label, "frames": seq.numframes, **worst, "level": "bad" if worst["stretch"] >= bad else "warn"})

    for row in joints.values():
        findings.append({**row, "seqs": len(row["seqs"]), "tris": len(row["tris"]), "tri_ids": sorted(row["tris"]),
                         "label": mdl.sequences[row["seq"]].label, "level": "bad" if row["stretch"] >= bad else "warn"})
    findings.sort(key=lambda r: -r["stretch"])
    seq_rows.sort(key=lambda r: -r["stretch"])
    return {
        "joints": findings, "sequences": seq_rows, "checked": len(mdl.sequences) - len(skipped), "frames": frames_total, "skipped": skipped,
        "bad": sum(r["level"] == "bad" for r in seq_rows), "warn": sum(r["level"] == "warn" for r in seq_rows),
        "limits": (warn, bad), "cancelled": bool(cancel_event is not None and cancel_event.is_set()),
    }


def stretched_triangles(mdl: MdlModel, seq: int, frame: int, blend: int = 0, body: list[int] | None = None, warn: float | None = None) -> np.ndarray:
    """World positions (T, 3, 3) of the torn triangles in one frame, for the red overlay in the 3D view."""
    warn = limits_for(mdl)[0] if warn is None else warn
    parents = [b.parent for b in mdl.bones]
    pose = game_poses(mdl, seq, blend)
    mats = world_matrices(pose[max(0, min(frame, len(pose) - 1))][None], parents)
    rest = world_matrices(bind_pose(mdl)[None], parents)
    out = []
    bad_tris: dict[tuple[int, int, int], set[int]] = {}
    for e in _edges(mdl, body):
        cur, base = _lengths(mats, e)[0], _lengths(rest, e)[0]
        for k in np.flatnonzero((cur - base >= warn) & (cur >= RATIO_MIN * np.maximum(base, 0.5))):
            for bp, sm, mi, t in e["tris"][k].tolist():
                bad_tris.setdefault((bp, sm, mi), set()).add(t)
    for (bp, sm, mi), tris in bad_tris.items():
        mesh = mdl.bodyparts[bp].submodels[sm].meshes[mi]
        idx = (np.array(sorted(tris))[:, None] * 3 + np.arange(3)).ravel()
        m = mats[0][mesh.vert_bones[idx].astype(np.int64)]
        pos = np.einsum("nij,nj->ni", m[..., :3], mesh.positions[idx].astype(np.float64)) + m[..., 3]
        out.append(pos.reshape(-1, 3, 3))
    return np.concatenate(out) if out else np.zeros((0, 3, 3))
