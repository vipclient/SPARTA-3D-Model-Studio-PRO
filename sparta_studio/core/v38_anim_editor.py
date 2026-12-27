"""Key-frame animation editing: small corrections of bones on top of the existing motion, written straight into the .mdl.

A key stores how a bone is turned and moved relative to the original animation in that frame. Between keys the correction is
blended smoothly, before the first and after the last key it is held. One key therefore changes the pose of the whole animation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from sparta_studio.core.mdl_v10 import MdlModel
from sparta_studio.core.v38_anim_core import (
    bind_pose, decode_poses, euler_to_mat, mat_to_euler, mat_to_rotvec, rotvec_to_mat, world_matrices, write_sequences,
)

WHOLE = -1              # the whole model as one piece, turned around its centre
MAX_FRAMES = 600
UNDO_STEPS = 200
Key = tuple             # (rotation vector (3,), shift (3,))

# Ready motions of the whole model: (part of the animation, turn X/Y/Z in degrees, shift forward/left/up in units)
MOTIONS: dict[str, tuple[str, list[tuple[float, tuple[float, float, float], tuple[float, float, float]]]]] = {
    "draw": ("Достать оружие", [(0.0, (0, 30, 0), (-1, 0, -9)), (0.45, (0, -5, 0), (0, 0, 0.6)), (0.75, (0, 1.5, 0), (0, 0, -0.2)), (1.0, (0, 0, 0), (0, 0, 0))]),
    "inspect": ("Осмотреть", [(0.0, (0, 0, 0), (0, 0, 0)), (0.18, (-28, -8, 18), (0, 1.5, 0.8)), (0.42, (-34, -10, 24), (0, 1.8, 1.0)),
                              (0.6, (30, -6, -14), (0, 0.6, 0.8)), (0.82, (34, -8, -18), (0, 0.4, 0.9)), (1.0, (0, 0, 0), (0, 0, 0))]),
    "reload": ("Перезарядка: наклон и рывок", [(0.0, (0, 0, 0), (0, 0, 0)), (0.2, (-16, -10, 6), (0, 0.5, -1.2)), (0.45, (-18, -12, 7), (0, 0.6, -1.4)),
                                                (0.52, (-15, -15, 7), (0, 0.6, -0.6)), (0.62, (-18, -11, 7), (0, 0.6, -1.4)), (0.8, (0, 4, 0), (-1.2, 0, 0)), (1.0, (0, 0, 0), (0, 0, 0))]),
    "idle": ("Покой: лёгкое дыхание", [(0.0, (0, 0, 0), (0, 0, 0)), (0.25, (0.4, -0.5, 0.3), (0, 0.05, 0.14)), (0.5, (0, 0, 0), (0, 0, 0)),
                                       (0.75, (-0.4, 0.4, -0.3), (0, -0.05, -0.12)), (1.0, (0, 0, 0), (0, 0, 0))]),
}


def _resample(poses: np.ndarray, frames: int) -> np.ndarray:
    """New length with smooth in-between frames; (..., F, B, 6) with the frame axis third from the end."""
    old = poses.shape[-3]
    if old == frames:
        return poses.copy()
    at = np.linspace(0, old - 1, frames) if frames > 1 else np.zeros(1)
    lo = np.floor(at).astype(int)
    hi = np.minimum(lo + 1, old - 1)
    w = (at - lo)[:, None, None]
    a, b = np.take(poses, lo, axis=-3), np.take(poses, hi, axis=-3)
    out = a + (b - a) * w
    ra, rb = euler_to_mat(a[..., 3:6]), euler_to_mat(b[..., 3:6])
    step = mat_to_rotvec(np.swapaxes(ra, -1, -2) @ rb)
    out[..., 3:6] = mat_to_euler(ra @ rotvec_to_mat(step * w))
    exact = np.isclose(at, lo)
    out[..., exact, :, :] = a[..., exact, :, :]
    return out


class AnimEdit:
    """One animation being edited. ``seq`` is None for a new animation, which is added to the end of the model."""

    def __init__(self, mdl: MdlModel, seq: int | None, *, name: str = "", source: tuple[int, int | None] | None = None, frames: int = 30, fps: float = 30.0, loop: bool = False) -> None:
        """New animation: ``source`` = (sequence, frame) freezes one pose, (sequence, None) copies the whole motion."""
        self.mdl, self.seq = mdl, seq
        self.parents = [b.parent for b in mdl.bones]
        if not mdl.bones:
            raise ValueError("В модели нет костей, анимировать нечего.")
        if seq is not None:
            s = mdl.sequences[seq]
            self.base = np.stack([decode_poses(mdl, seq, k) for k in range(max(1, s.numblends))])
            self.name, self.fps, self.loop, self.events = s.label, float(s.fps), bool(s.flags & 1), []
        else:
            if source is None or not mdl.sequences:
                self.base = np.repeat(bind_pose(mdl)[None, None], max(1, frames), axis=1)
            else:
                p = decode_poses(mdl, source[0])
                p = p if source[1] is None else np.repeat(p[max(0, min(source[1], len(p) - 1))][None], max(1, frames), axis=0)
                self.base = p[None].copy()
            self.name, self.fps, self.loop, self.events = name, float(fps), loop, []
        self.like = source[0] if source else 0
        self.original = self.base
        self.keys: dict[int, dict[int, Key]] = {}
        self._undo: list[tuple] = []
        self._redo: list[tuple] = []
        self._cache: np.ndarray | None = None
        w = world_matrices(self.base[0], self.parents)
        self.pivot = w[0, :, :, 3].mean(axis=0) if len(self.parents) else np.zeros(3)

    # ---- history -----------------------------------------------------------

    def _state(self) -> tuple:
        return {b: dict(k) for b, k in self.keys.items()}, self.base, self.fps, self.loop

    def _load(self, st: tuple) -> None:
        self.keys, self.base, self.fps, self.loop = {b: dict(k) for b, k in st[0].items()}, st[1], st[2], st[3]
        self._cache = None

    def begin(self) -> None:
        """Call before a user action: the next undo returns to this point."""
        self._undo = [*self._undo[-UNDO_STEPS + 1 :], self._state()]
        self._redo.clear()

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self._state())
        self._load(self._undo.pop())
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self._state())
        self._load(self._redo.pop())
        return True

    can_undo = property(lambda self: bool(self._undo))
    can_redo = property(lambda self: bool(self._redo))

    # ---- reading -----------------------------------------------------------

    @property
    def frames(self) -> int:
        return self.base.shape[1]

    @property
    def dirty(self) -> bool:
        return self.base is not self.original or any(np.abs(np.concatenate(k)).max() > 1e-9 for ks in self.keys.values() for k in ks.values())

    def key_frames(self, bone: int | None = None) -> list[int]:
        src = self.keys.values() if bone is None else [self.keys.get(bone, {})]
        return sorted({f for ks in src for f in ks})

    def correction(self, bone: int) -> tuple[np.ndarray, np.ndarray]:
        """((F, 3, 3) turn, (F, 3) shift) of one bone in every frame."""
        ks = self.keys.get(bone, {})
        n = self.frames
        rot, pos = np.repeat(np.eye(3)[None], n, axis=0), np.zeros((n, 3))
        if not ks:
            return rot, pos
        fr = sorted(ks)
        mats = [rotvec_to_mat(ks[f][0]) for f in fr]
        rot[: fr[0] + 1], pos[: fr[0] + 1] = mats[0], ks[fr[0]][1]
        rot[fr[-1] :], pos[fr[-1] :] = mats[-1], ks[fr[-1]][1]
        for (f0, m0), (f1, m1) in zip(zip(fr, mats), zip(fr[1:], mats[1:])):
            t = np.arange(f1 - f0 + 1) / (f1 - f0)
            t = t * t * (3.0 - 2.0 * t)
            step = mat_to_rotvec(m0.T @ m1)
            rot[f0 : f1 + 1] = m0 @ rotvec_to_mat(step[None] * t[:, None])
            pos[f0 : f1 + 1] = np.asarray(ks[f0][1])[None] * (1 - t[:, None]) + np.asarray(ks[f1][1])[None] * t[:, None]
        return rot, pos

    def all_poses(self) -> np.ndarray:
        """(blends, F, B, 6) with corrections."""
        if self._cache is None:
            out = self.base.copy()
            for b, ks in self.keys.items():
                if not ks or b == WHOLE:
                    continue
                rot, pos = self.correction(b)
                out[:, :, b, 3:6] = mat_to_euler(euler_to_mat(self.base[:, :, b, 3:6]) @ rot[None])
                out[:, :, b, :3] += pos[None]
            if self.keys.get(WHOLE):
                rot, pos = self.correction(WHOLE)
                for b, p in enumerate(self.parents):
                    if p < 0:
                        off = out[:, :, b, :3] - self.pivot
                        out[:, :, b, :3] = np.einsum("fij,kfj->kfi", rot, off) + self.pivot + pos[None]
                        out[:, :, b, 3:6] = mat_to_euler(rot[None] @ euler_to_mat(out[:, :, b, 3:6]))
            self._cache = out
        return self._cache

    def poses(self) -> np.ndarray:
        return self.all_poses()[self.base.shape[0] // 2]

    def world(self, frame: int) -> np.ndarray:
        return world_matrices(self.poses()[frame][None], self.parents)[0]

    def gizmo(self, bone: int, frame: int) -> np.ndarray:
        """Origin of the selected bone (or of the whole model) in the given frame."""
        if bone == WHOLE:
            return self.pivot + self.correction(WHOLE)[1][frame]
        return self.world(frame)[bone, :, 3]

    # ---- editing -----------------------------------------------------------

    def set_key(self, bone: int, frame: int, rotvec=None, shift=None) -> None:
        rot, pos = self.correction(bone)
        rv = mat_to_rotvec(rot[frame]) if rotvec is None else np.asarray(rotvec, dtype=np.float64)
        sh = pos[frame].copy() if shift is None else np.asarray(shift, dtype=np.float64)
        self.keys.setdefault(bone, {})[int(frame)] = (rv, sh)
        self._cache = None

    def delete_key(self, frame: int, bone: int | None = None) -> bool:
        hit = False
        for b in list(self.keys) if bone is None else [bone]:
            hit |= self.keys.get(b, {}).pop(int(frame), None) is not None
            if not self.keys.get(b, True):
                del self.keys[b]
        self._cache = None
        return hit

    def turn(self, bone: int, frame: int, axis, angle: float) -> None:
        """Turn around a world axis that goes through the bone."""
        r = rotvec_to_mat(np.asarray(axis, dtype=np.float64) * angle)
        rot, _ = self.correction(bone)
        if bone == WHOLE:
            new = r @ rot[frame]
        else:
            w = self.world(frame)[bone, :, :3]
            new = rot[frame] @ (w.T @ r @ w)
        self.set_key(bone, frame, rotvec=mat_to_rotvec(new))

    def move(self, bone: int, frame: int, delta) -> None:
        """Shift along world axes."""
        d = np.asarray(delta, dtype=np.float64)
        p = self.parents[bone] if bone != WHOLE else -1
        if p >= 0:
            d = self.world(frame)[p, :, :3].T @ d
        elif bone != WHOLE and self.keys.get(WHOLE):
            d = self.correction(WHOLE)[0][frame].T @ d
        self.set_key(bone, frame, shift=self.correction(bone)[1][frame] + d)

    def get_values(self, bone: int, frame: int) -> tuple[np.ndarray, np.ndarray]:
        """Correction for the number fields: degrees X/Y/Z and shift."""
        rot, pos = self.correction(bone)
        return np.degrees(mat_to_euler(rot[frame])), pos[frame]

    def set_values(self, bone: int, frame: int, degrees, shift) -> None:
        self.set_key(bone, frame, mat_to_rotvec(euler_to_mat(np.radians(np.asarray(degrees, dtype=np.float64)))), shift)

    def copy_pose(self, frame: int) -> np.ndarray:
        return self.poses()[frame].copy()

    def paste_pose(self, frame: int, pose: np.ndarray, bones: list[int] | None = None) -> int:
        """Make this frame look like ``pose``; returns the number of bones that got a key."""
        if len(pose) != len(self.parents):
            raise ValueError("Поза скопирована из модели с другим скелетом.")
        blend, n = self.base.shape[0] // 2, 0
        cur = self.poses()[frame]
        whole_r, whole_p = self.correction(WHOLE)
        for b in range(len(pose)) if bones is None else bones:
            same = np.abs(cur[b, :3] - pose[b, :3]).max() < 1e-4 and np.abs(euler_to_mat(cur[b, 3:6]) - euler_to_mat(pose[b, 3:6])).max() < 1e-5
            if same and frame not in self.keys.get(b, {}):
                continue
            r, t = euler_to_mat(pose[b, 3:6]), pose[b, :3]
            if self.parents[b] < 0:
                r, t = whole_r[frame].T @ r, whole_r[frame].T @ (t - self.pivot - whole_p[frame]) + self.pivot
            base = self.base[blend, frame, b]
            self.set_key(b, frame, mat_to_rotvec(euler_to_mat(base[3:6]).T @ r), t - base[:3])
            n += 1
        return n

    def reset_bone(self, bone: int | None) -> None:
        if bone is None:
            self.keys.clear()
        else:
            self.keys.pop(bone, None)
        self._cache = None

    def close_loop(self) -> None:
        """Last frame = first frame, so that a looped animation has no jump."""
        if self.frames < 2:
            return
        self.paste_pose(self.frames - 1, self.copy_pose(0))

    def set_length(self, frames: int) -> None:
        """Stretch or shrink the motion; keys move with it."""
        frames = int(frames)
        if not 1 <= frames <= MAX_FRAMES:
            raise ValueError(f"Длина анимации — от 1 до {MAX_FRAMES} кадров.")
        old = self.frames
        if frames == old:
            return
        k = (frames - 1) / max(1, old - 1)
        self.base = _resample(self.base, frames)
        self.keys = {b: {int(round(f * k)): v for f, v in sorted(ks.items())} for b, ks in self.keys.items()}
        self._cache = None

    def apply_motion(self, kind: str) -> None:
        """Put a ready motion on the whole model, keys stay editable."""
        if self.frames < 8:
            raise ValueError("Для готового движения нужно хотя бы 8 кадров. Увеличьте длину анимации.")
        self.keys[WHOLE] = {int(round(at * (self.frames - 1))): (mat_to_rotvec(euler_to_mat(np.radians(r))), np.asarray(s, dtype=np.float64))
                            for at, r, s in MOTIONS[kind][1]}
        self._cache = None

    # ---- saving ------------------------------------------------------------

    def save(self, src: str | Path, out: str | Path) -> dict[str, Any]:
        poses = self.all_poses()
        if self.seq is None:
            return {**write_sequences(src, out, append=[{"name": self.name, "poses": poses[0], "fps": self.fps, "loop": self.loop,
                                                         "events": self.events, "like": self.like}]), "seq": len(self.mdl.sequences)}
        s = self.mdl.sequences[self.seq]
        if not self.dirty and abs(self.fps - s.fps) < 1e-6 and self.loop == bool(s.flags & 1):
            raise ValueError("Изменений нет. Поверните кость или поставьте ключ.")
        if self.base is not self.original:
            bones = range(poses.shape[2])
        else:
            bones = [b for b in range(poses.shape[2]) if np.abs(poses[:, :, b] - self.base[:, :, b]).max() > 1e-9]
        spec = {"bones": {b: poses[:, :, b] for b in bones}, "frames": poses.shape[1], "fps": self.fps, "loop": self.loop}
        return {**write_sequences(src, out, {self.seq: spec}), "seq": self.seq}
