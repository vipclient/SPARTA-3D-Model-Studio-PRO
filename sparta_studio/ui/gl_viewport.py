"""Hardware-accelerated Qt 6 OpenGL 3.3 Core 3D Viewport for GoldSrc MDL & universal meshes."""

from __future__ import annotations

import ctypes
import math
import time
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np
import OpenGL as _pyopengl
_pyopengl.ERROR_CHECKING = False
from OpenGL import GL
from PIL import Image


def _drain_gl_errors() -> None:
    """Clear any stale OpenGL error flags left by Qt5 FBO setup or legacy Windows 7 GPU drivers."""
    try:
        for _ in range(16):
            if GL.glGetError() == GL.GL_NO_ERROR:
                break
    except Exception:
        pass

from sparta_studio.qt_compat import QOpenGLWidget, QtCore, QtGui, qt_event_pos

Qt = QtCore.Qt
QTimer = QtCore.QTimer
Signal = QtCore.Signal
QImage = QtGui.QImage
QKeyEvent = QtGui.QKeyEvent
QMouseEvent = QtGui.QMouseEvent
QSurfaceFormat = QtGui.QSurfaceFormat
QWheelEvent = QtGui.QWheelEvent

from sparta_studio.app_info import (
    STUDIO_NF_ADDITIVE,
    STUDIO_NF_CHROME,
    STUDIO_NF_FLATSHADE,
    STUDIO_NF_FULLBRIGHT,
    STUDIO_NF_MASKED,
)
from sparta_studio.core.mdl_v10 import MdlModel

# ---------------------------------------------------------------------------
# Compact numpy matrix math (column-major float32 for OpenGL)
# ---------------------------------------------------------------------------

def _mat4_perspective(fov_rad: float, aspect: float, near: float, far: float) -> np.ndarray:
    f = 1.0 / math.tan(fov_rad * 0.5)
    nf = 1.0 / (near - far)
    m = np.zeros((4, 4), dtype=np.float32)
    m[0, 0] = f / max(1e-4, aspect)
    m[1, 1] = f
    m[2, 2] = (far + near) * nf
    m[3, 2] = -1.0
    m[2, 3] = 2.0 * far * near * nf
    return m


def _mat4_ortho(half_h: float, aspect: float, near: float, far: float) -> np.ndarray:
    half_w = half_h * max(1e-4, aspect)
    m = np.zeros((4, 4), dtype=np.float32)
    m[0, 0] = 1.0 / max(1e-4, half_w)
    m[1, 1] = 1.0 / max(1e-4, half_h)
    m[2, 2] = -2.0 / max(1e-4, far - near)
    m[2, 3] = -(far + near) / max(1e-4, far - near)
    m[3, 3] = 1.0
    return m


def _mat4_look_at(eye: np.ndarray, target: np.ndarray, up: np.ndarray) -> np.ndarray:
    z = eye - target
    zn = float(np.linalg.norm(z))
    z = z / zn if zn > 1e-6 else np.array([0.0, -1.0, 0.0], dtype=np.float32)
    x = np.cross(up, z)
    xn = float(np.linalg.norm(x))
    x = x / xn if xn > 1e-6 else np.array([1.0, 0.0, 0.0], dtype=np.float32)
    y = np.cross(z, x)
    m = np.eye(4, dtype=np.float32)
    m[0, :3] = x
    m[1, :3] = y
    m[2, :3] = z
    m[0, 3] = -float(np.dot(x, eye))
    m[1, 3] = -float(np.dot(y, eye))
    m[2, 3] = -float(np.dot(z, eye))
    return m


def _mat4_trs(tx: float, ty: float, tz: float, rx_d: float, ry_d: float, rz_d: float, sx: float, sy: float, sz: float) -> np.ndarray:
    rx, ry, rz = math.radians(rx_d), math.radians(ry_d), math.radians(rz_d)
    cx, sxr = math.cos(rx), math.sin(rx)
    cy, syr = math.cos(ry), math.sin(ry)
    cz, szr = math.cos(rz), math.sin(rz)
    Rx = np.array([[1, 0, 0], [0, cx, -sxr], [0, sxr, cx]], dtype=np.float32)
    Ry = np.array([[cy, 0, syr], [0, 1, 0], [-syr, 0, cy]], dtype=np.float32)
    Rz = np.array([[cz, -szr, 0], [szr, cz, 0], [0, 0, 1]], dtype=np.float32)
    R = Rz @ Ry @ Rx
    m = np.eye(4, dtype=np.float32)
    m[:3, 0] = R[:, 0] * sx
    m[:3, 1] = R[:, 1] * sy
    m[:3, 2] = R[:, 2] * sz
    m[:3, 3] = [tx, ty, tz]
    return m


def compute_goldsrc_bone_matrices(mdl: MdlModel, seq_idx: int, frame_idx: int) -> np.ndarray:
    """Compute world 3x4 bone matrices (B, 3, 4) float32 matching GoldSrc studio.cpp exactly (safe for out-of-order parents & cycles)."""
    n_bones = len(mdl.bones)
    if n_bones == 0:
        out = np.zeros((1, 3, 4), dtype=np.float32)
        out[0, :3, :3] = np.eye(3, dtype=np.float32)
        return out

    pose = None
    if mdl.sequences and 0 <= seq_idx < len(mdl.sequences):
        seq = mdl.sequences[seq_idx]
        if seq.frames is not None and len(seq.frames) > 0:
            pose = seq.frames[frame_idx % len(seq.frames)]

    locals_m = np.zeros((n_bones, 3, 4), dtype=np.float32)
    for i, b in enumerate(mdl.bones):
        vals = pose[i] if (pose is not None and i < len(pose)) else b.value
        x, y, z, rx, ry, rz = (
            float(vals[0]) if math.isfinite(float(vals[0])) else 0.0,
            float(vals[1]) if math.isfinite(float(vals[1])) else 0.0,
            float(vals[2]) if math.isfinite(float(vals[2])) else 0.0,
            float(vals[3]) if math.isfinite(float(vals[3])) else 0.0,
            float(vals[4]) if math.isfinite(float(vals[4])) else 0.0,
            float(vals[5]) if math.isfinite(float(vals[5])) else 0.0,
        )
        sr, cr = math.sin(rx * 0.5), math.cos(rx * 0.5)
        sp, cp = math.sin(ry * 0.5), math.cos(ry * 0.5)
        sy, cy = math.sin(rz * 0.5), math.cos(rz * 0.5)

        qx = sr * cp * cy - cr * sp * sy
        qy = cr * sp * cy + sr * cp * sy
        qz = cr * cp * sy - sr * sp * cy
        qw = cr * cp * cy + sr * sp * sy

        locals_m[i] = np.array([
            [1 - 2 * qy * qy - 2 * qz * qz, 2 * qx * qy - 2 * qw * qz, 2 * qx * qz + 2 * qw * qy, x],
            [2 * qx * qy + 2 * qw * qz, 1 - 2 * qx * qx - 2 * qz * qz, 2 * qy * qz - 2 * qw * qx, y],
            [2 * qx * qz - 2 * qw * qy, 2 * qy * qz + 2 * qw * qx, 1 - 2 * qx * qx - 2 * qy * qy, z],
        ], dtype=np.float32)

    mats = np.zeros((n_bones, 3, 4), dtype=np.float32)
    state = [0] * n_bones  # 0=unvisited, 1=visiting (cycle guard), 2=done

    def _resolve(idx: int) -> None:
        if state[idx] == 2:
            return
        state[idx] = 1
        p = mdl.bones[idx].parent
        loc = locals_m[idx]
        if 0 <= p < n_bones and p != idx and state[p] != 1:
            if state[p] == 0:
                _resolve(p)
            pm = mats[p]
            mats[idx, :, :3] = pm[:, :3] @ loc[:, :3]
            mats[idx, :, 3] = pm[:, :3] @ loc[:, 3] + pm[:, 3]
        else:
            mats[idx] = loc
        state[idx] = 2

    for i in range(n_bones):
        if state[i] == 0:
            _resolve(i)
    return mats


# ---------------------------------------------------------------------------
# OpenGL 3.3 Core Shaders
# ---------------------------------------------------------------------------

_MESH_VS = """#version 330 core
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 aNorm;
layout(location = 2) in vec2 aUV;

uniform mat4 uProj;
uniform mat4 uView;
uniform mat4 uModel;
uniform int uChrome;

out vec3 vNormal;
out vec3 vWorldPos;
out vec2 vUV;

void main() {
    vec4 world = uModel * vec4(aPos, 1.0);
    vWorldPos = world.xyz;
    mat3 mRot = mat3(uModel[0].xyz, uModel[1].xyz, uModel[2].xyz);
    vec3 wn = normalize(mRot * aNorm);
    vNormal = wn;
    if (uChrome == 1) {
        mat3 vRot = mat3(uView[0].xyz, uView[1].xyz, uView[2].xyz);
        vec3 vn = normalize(vRot * wn);
        vUV = vec2(vn.x * 0.5 + 0.5, 0.5 - vn.y * 0.5);
    } else {
        vUV = aUV;
    }
    gl_Position = uProj * uView * world;
}
"""

_MESH_FS = """#version 330 core
in vec3 vNormal;
in vec3 vWorldPos;
in vec2 vUV;

uniform sampler2D uTex;
uniform int uRenderMode;      // 0=textured, 1=normals, 2=clay, 3=solid_override
uniform int uMasked;
uniform int uFullbright;
uniform int uFlatshade;
uniform int uGoldSrcLight;
uniform vec3 uCamPos;
uniform vec3 uLightDir;
uniform float uAmbient;
uniform float uDiffuse;
uniform vec3 uLightTint;
uniform int uNvgMode;
uniform vec4 uOverrideColor;
uniform int uHighlight;

out vec4 outColor;

void main() {
    if (uRenderMode == 3) {
        outColor = uOverrideColor;
        return;
    }
    vec4 texCol = texture(uTex, vUV);
    if (uMasked == 1 && texCol.a < 0.5) {
        discard;
    }

    vec3 N = normalize(vNormal);
    if (uFlatshade == 1) {
        vec3 fn = cross(dFdx(vWorldPos), dFdy(vWorldPos));
        if (length(fn) > 1e-6) N = normalize(fn);
    }
    if (!gl_FrontFacing) N = -N;

    if (uRenderMode == 1) {
        outColor = vec4(N * 0.5 + 0.5, 1.0);
        return;
    }

    vec3 baseCol = (uRenderMode == 2) ? vec3(0.73, 0.76, 0.80) : texCol.rgb;
    if (uFullbright == 1) {
        vec3 fb = baseCol;
        if (uNvgMode == 1) {
            float lum = dot(fb, vec3(0.299, 0.587, 0.114));
            fb = vec3(lum * 0.30, min(1.0, lum * 1.25 + 0.22), lum * 0.32);
        }
        if (uHighlight == 1) fb = mix(fb, vec3(1.0, 0.75, 0.2), 0.28);
        outColor = vec4(clamp(fb, 0.0, 1.0), uOverrideColor.a);
        return;
    }

    vec3 L = normalize(uLightDir);
    vec3 V = normalize(uCamPos - vWorldPos);
    vec3 lit;
    if (uGoldSrcLight == 1) {
        // Authentic GoldSrc StudioModel lambertian wrap shading (R_StudioLighting)
        float wrap = (dot(N, L) + 0.5) / 1.5;
        float shade = clamp(uAmbient + max(wrap, 0.0) * uDiffuse, 0.08, 1.45);
        lit = baseCol * shade * uLightTint;
    } else {
        vec3 fillDir = normalize(vec3(-L.x, -L.y, 0.45));
        float dKey = max(dot(N, L), 0.0);
        float dHead = max(dot(N, V), 0.0);
        float dFill = max(dot(N, fillDir), 0.0);
        float halfL = dot(N, L) * 0.5 + 0.5;
        float rim = pow(1.0 - dHead, 2.8) * 0.22 * clamp(uDiffuse, 0.15, 1.2);
        lit = baseCol * (uAmbient + dKey * uDiffuse * 0.52 + dHead * 0.28 * clamp(uDiffuse, 0.2, 1.2) + halfL * 0.20 * clamp(uDiffuse, 0.2, 1.2) + dFill * 0.14 * clamp(uDiffuse, 0.2, 1.2)) * uLightTint
            + vec3(0.95, 0.80, 0.52) * uLightTint * rim;
    }
    if (uNvgMode == 1) {
        float lum = dot(lit, vec3(0.299, 0.587, 0.114));
        lit = vec3(lum * 0.22, min(1.0, lum * 1.32 + 0.14), lum * 0.26);
    }
    if (uHighlight == 1) {
        lit = mix(lit, vec3(1.0, 0.72, 0.2), 0.30);
    }
    outColor = vec4(clamp(lit, 0.0, 1.0), uOverrideColor.a);
}
"""

_LINE_VS = """#version 330 core
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 aColor;
uniform mat4 uMVP;
out vec3 vColor;
void main() {
    vColor = aColor;
    gl_Position = uMVP * vec4(aPos, 1.0);
}
"""

_LINE_FS = """#version 330 core
in vec3 vColor;
uniform float uAlpha;
out vec4 outColor;
void main() {
    outColor = vec4(vColor, uAlpha);
}
"""

# Legacy OpenGL 2.0 / 2.1 / 3.0 fallback shaders (GLSL 120, zero VAO dependency — Intel HD 2000/3000, VMs, Win7)
_MESH_VS_120 = """#version 120
attribute vec3 aPos;
attribute vec3 aNorm;
attribute vec2 aUV;

uniform mat4 uProj;
uniform mat4 uView;
uniform mat4 uModel;
uniform int uChrome;

varying vec3 vNormal;
varying vec3 vWorldPos;
varying vec2 vUV;

void main() {
    vec4 world = uModel * vec4(aPos, 1.0);
    vWorldPos = world.xyz;
    mat3 mRot = mat3(uModel[0].xyz, uModel[1].xyz, uModel[2].xyz);
    vec3 wn = normalize(mRot * aNorm);
    vNormal = wn;
    if (uChrome == 1) {
        mat3 vRot = mat3(uView[0].xyz, uView[1].xyz, uView[2].xyz);
        vec3 vn = normalize(vRot * wn);
        vUV = vec2(vn.x * 0.5 + 0.5, 0.5 - vn.y * 0.5);
    } else {
        vUV = aUV;
    }
    gl_Position = uProj * uView * world;
}
"""

_MESH_FS_120 = """#version 120
varying vec3 vNormal;
varying vec3 vWorldPos;
varying vec2 vUV;

uniform sampler2D uTex;
uniform int uRenderMode;
uniform int uMasked;
uniform int uFullbright;
uniform int uFlatshade;
uniform int uGoldSrcLight;
uniform vec3 uCamPos;
uniform vec3 uLightDir;
uniform float uAmbient;
uniform float uDiffuse;
uniform vec3 uLightTint;
uniform int uNvgMode;
uniform vec4 uOverrideColor;
uniform int uHighlight;

void main() {
    if (uRenderMode == 3) {
        gl_FragColor = uOverrideColor;
        return;
    }
    vec4 texCol = texture2D(uTex, vUV);
    if (uMasked == 1 && texCol.a < 0.5) {
        discard;
    }
    vec3 N = normalize(vNormal);
    if (!gl_FrontFacing) N = -N;
    if (uRenderMode == 1) {
        gl_FragColor = vec4(N * 0.5 + 0.5, 1.0);
        return;
    }
    vec3 baseCol = (uRenderMode == 2) ? vec3(0.73, 0.76, 0.80) : texCol.rgb;
    if (uFullbright == 1) {
        vec3 fb = baseCol;
        if (uNvgMode == 1) {
            float lum = dot(fb, vec3(0.299, 0.587, 0.114));
            fb = vec3(lum * 0.30, min(1.0, lum * 1.25 + 0.22), lum * 0.32);
        }
        if (uHighlight == 1) fb = mix(fb, vec3(1.0, 0.75, 0.2), 0.28);
        gl_FragColor = vec4(clamp(fb, 0.0, 1.0), uOverrideColor.a);
        return;
    }
    vec3 L = normalize(uLightDir);
    vec3 V = normalize(uCamPos - vWorldPos);
    vec3 lit;
    if (uGoldSrcLight == 1) {
        float wrap = (dot(N, L) + 0.5) / 1.5;
        float shade = clamp(uAmbient + max(wrap, 0.0) * uDiffuse, 0.08, 1.45);
        lit = baseCol * shade * uLightTint;
    } else {
        vec3 fillDir = normalize(vec3(-L.x, -L.y, 0.45));
        float dKey = max(dot(N, L), 0.0);
        float dHead = max(dot(N, V), 0.0);
        float dFill = max(dot(N, fillDir), 0.0);
        float halfL = dot(N, L) * 0.5 + 0.5;
        float rim = pow(1.0 - dHead, 2.8) * 0.22 * clamp(uDiffuse, 0.15, 1.2);
        lit = baseCol * (uAmbient + dKey * uDiffuse * 0.52 + dHead * 0.28 * clamp(uDiffuse, 0.2, 1.2) + halfL * 0.20 * clamp(uDiffuse, 0.2, 1.2) + dFill * 0.14 * clamp(uDiffuse, 0.2, 1.2)) * uLightTint
            + vec3(0.95, 0.80, 0.52) * uLightTint * rim;
    }
    if (uNvgMode == 1) {
        float lum = dot(lit, vec3(0.299, 0.587, 0.114));
        lit = vec3(lum * 0.22, min(1.0, lum * 1.32 + 0.14), lum * 0.26);
    }
    if (uHighlight == 1) {
        lit = mix(lit, vec3(1.0, 0.72, 0.2), 0.30);
    }
    gl_FragColor = vec4(clamp(lit, 0.0, 1.0), uOverrideColor.a);
}
"""

_LINE_VS_120 = """#version 120
attribute vec3 aPos;
attribute vec3 aColor;
uniform mat4 uMVP;
varying vec3 vColor;
void main() {
    vColor = aColor;
    gl_Position = uMVP * vec4(aPos, 1.0);
}
"""

_LINE_FS_120 = """#version 120
varying vec3 vColor;
uniform float uAlpha;
void main() {
    gl_FragColor = vec4(vColor, uAlpha);
}
"""


def _next_pot(v: int) -> int:
    p = 1
    while p < v and p < 512:
        p <<= 1
    return max(8, min(512, p))

HITGROUP_COLORS = {
    0: (0.78, 0.78, 0.78),
    1: (1.00, 0.22, 0.22),
    2: (0.24, 0.58, 1.00),
    3: (1.00, 0.78, 0.18),
    4: (0.22, 0.88, 0.45),
    5: (0.14, 0.78, 0.38),
    6: (0.22, 0.86, 0.96),
    7: (0.14, 0.72, 0.88),
    8: (0.88, 0.35, 1.00),
}


@dataclass
class RayHit:
    bodypart_idx: int
    submodel_idx: int
    mesh_idx: int
    tex_idx: int
    tri_idx: int
    distance: float
    world_pos: np.ndarray
    world_norm: np.ndarray
    uv: tuple[float, float]
    bone_idx: int = 0


class _GpuModelSlot:
    """GPU resources & skinned CPU cache for a single loaded MDL (supports primary + comparison slots)."""

    def __init__(self, mdl: MdlModel, offset_x: float = 0.0) -> None:
        self.mdl = mdl
        self.offset = np.array([offset_x, 0.0, 0.0], dtype=np.float32)
        # Smart default bodygroup selection: if the model would otherwise show 0 tris (e.g. cs-sparta_ct_1.mdl
        # whose single bodygroup starts with 'blank'), auto-pick the first non-empty submodel!
        sel_body = mdl.decode_body_value(0)
        init_body_value = 0
        init_tris = sum(bp.submodels[sel_body[bpi]].numtris for bpi, bp in enumerate(mdl.bodyparts) if bp.submodels)
        if init_tris == 0:
            for bpi, bp in enumerate(mdl.bodyparts):
                for smi, sm in enumerate(bp.submodels):
                    if sm.numtris > 0:
                        init_body_value, sel_body = mdl.set_bodygroup_value(init_body_value, bpi, smi, sync_linked=True)
                        break
                if sum(b.submodels[sel_body[i]].numtris for i, b in enumerate(mdl.bodyparts) if b.submodels) > 0:
                    break
        self.body_value: int = init_body_value
        self.selected_body: list[int] = sel_body
        self.selected_skin: int = 0
        # Smart default sequence: if sequence 0 is a lying-down death pose, pick first standing idle pose!
        sel_seq = 0
        if mdl.sequences:
            lbl0 = mdl.sequences[0].label.lower()
            if any(k in lbl0 for k in ("death", "die", "dead", "dummy")):
                for s in mdl.sequences:
                    sl = s.label.lower()
                    if any(k in sl for k in ("idle", "stand", "ref_aim", "dummy")) and not any(b in sl for b in ("death", "die", "crouch")):
                        sel_seq = s.index
                        break
        self.selected_seq: int = sel_seq
        self.anim_frame: float = 0.0
        self.tex_ids: list[int] = []
        self.tex_flags: list[int] = [t.flags for t in mdl.textures]
        self.tex_masked: list[bool] = [t.is_masked for t in mdl.textures]
        self.draw_meshes: list[dict[str, Any]] = []
        self.bone_mats: np.ndarray = compute_goldsrc_bone_matrices(mdl, sel_seq, 0)
        self.bounds: list[float] = [-20, -20, 0, 20, 20, 40]
        self.alpha: float = 1.0
        self.highlight_mesh_idx: int = -1
        self.dirty_buffers: bool = True


# v1.6.0 Feature 4: CS 1.6 Map Lighting Presets (works across all 3 GL tiers)
MAP_LIGHTING_PRESETS: dict[str, dict[str, Any]] = {
    "studio": {
        "name_ru": "Свет: Студия",
        "bg": (0.055, 0.068, 0.095, 1.0),
        "ambient": 0.48, "diffuse": 0.88, "az": 45.0, "el": 50.0,
        "tint": (1.0, 1.0, 1.0), "nvg": False,
    },
    "de_dust2": {
        "name_ru": "Карта: de_dust2 (Солнце)",
        "bg": (0.42, 0.48, 0.56, 1.0),
        "ambient": 0.60, "diffuse": 1.08, "az": 35.0, "el": 68.0,
        "tint": (1.06, 1.00, 0.90), "nvg": False,
    },
    "de_inferno": {
        "name_ru": "Карта: de_inferno (Сумерки)",
        "bg": (0.18, 0.14, 0.13, 1.0),
        "ambient": 0.42, "diffuse": 0.90, "az": 125.0, "el": 28.0,
        "tint": (1.08, 0.88, 0.70), "nvg": False,
    },
    "dark_tunnel": {
        "name_ru": "Карта: Тёмный тоннель / ZM",
        "bg": (0.02, 0.025, 0.032, 1.0),
        "ambient": 0.12, "diffuse": 0.24, "az": 45.0, "el": 35.0,
        "tint": (0.74, 0.82, 0.96), "nvg": False,
    },
    "nvg": {
        "name_ru": "Карта: Ночное видение (NVG)",
        "bg": (0.02, 0.14, 0.04, 1.0),
        "ambient": 0.56, "diffuse": 0.62, "az": 0.0, "el": 30.0,
        "tint": (0.45, 1.15, 0.48), "nvg": True,
    },
    "muzzle_flash": {
        "name_ru": "Карта: Вспышка выстрела",
        "bg": (0.09, 0.075, 0.065, 1.0),
        "ambient": 0.52, "diffuse": 1.24, "az": 0.0, "el": 10.0,
        "tint": (1.18, 0.94, 0.62), "nvg": False,
    },
}


class GoldSrcGLViewport(QOpenGLWidget):
    """Native hardware-accelerated OpenGL 3.3 Core viewport with full CS 1.6 studio features."""

    statsUpdated = Signal(dict)
    surfacePicked = Signal(object)       # RayHit
    paintStrokeAt = Signal(object, bool) # RayHit, is_new_stroke
    cloneSourcePicked = Signal(object)   # RayHit (Alt+LMB in paint mode)
    decalDragAt = Signal(object)         # RayHit during live drag in place_decal mode
    animFrameTriggered = Signal(int, int)  # (seq_idx, int_frame) for synchronized WAV playback
    hitboxPicked = Signal(int)           # Hitbox index clicked directly in 3D viewport
    overlayStrokeAt = Signal(object, bool)  # v3.1.0: RayHit, is_new_stroke for live multi-layer overlay mesh paint
    overlayColorPicked = Signal(object)     # v3.1.0: RayHit for 1-click plasma/makeup color isolation

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)

        self.primary: _GpuModelSlot | None = None
        self.compare_slots: list[_GpuModelSlot] = []
        self.compare_mode: str = "off"  # off | side_by_side | ghost_overlay

        # v1.3.0 Feature 1: Live Player Mannequin Accessory Fitting (Hats / Wings / p_ Weapons)
        self.mannequin_slot: _GpuModelSlot | None = None
        self.mannequin_bone_name: str = "Bip01 Head"
        self.mannequin_bone_idx: int = -1
        self.mannequin_active: bool = False
        self.mannequin_transform = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)  # tx, ty, tz, rx, ry, rz, scale

        # v1.3.0 Feature 3: CS 1.6 First-Person Crosshair & Aspect Guide (4:3 / 16:9)
        self.show_cs16_crosshair: bool = False
        self.fpv_aspect_guide: str = "off"  # off | 4:3 | 16:9
        self.fpv_fov_deg: float = 74.0
        self.fpv_left_hand: bool = False  # cl_righthand 0 live mirror preview in FPV
        self._last_emitted_frame: tuple[int, int] = (-1, -1)

        # Camera state (GoldSrc Z-up)
        self.cam_target = np.array([0.0, 0.0, 12.0], dtype=np.float32)
        self.cam_yaw = -0.75
        self.cam_pitch = 0.26
        self.cam_dist = 60.0
        self.fov_deg = 55.0
        self.ortho_mode = False
        self.free_cam_mode = False
        self.free_cam_pos = np.array([45.0, -45.0, 25.0], dtype=np.float32)
        self.first_person_mode = False
        self.auto_rotate = False

        # Render & lighting options
        self.view_mode = "textured"  # textured | shaded_wire | wire | normals | clay
        self.show_grid = True
        self.show_bones = False
        self.show_hitboxes = False
        self.show_attachments = False
        self.show_vertices = False
        self.show_normal_lines = False
        self.cull_backface = False
        self.goldsrc_shading = False
        self.pixelated_textures = False
        self.bg_color = (0.055, 0.068, 0.095, 1.0)
        self.light_azimuth = 45.0
        self.light_elevation = 50.0
        self.light_ambient = 0.46
        self.light_diffuse = 0.86
        self.light_tint = (1.0, 1.0, 1.0)
        self.nvg_mode = False
        self.map_lighting_preset = "studio"

        # Playback
        self.anim_playing = True
        self.anim_speed = 1.0

        # Interaction modes: orbit | pick | paint | place_decal | place_att
        self.interaction_mode = "orbit"
        self.preview_transform = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0)
        self.selected_att_idx: int = -1
        self.preview_att_override: tuple[int, list[float]] | None = None  # (bone_idx, [x,y,z]) live 3D crosshair
        self.selected_hitbox_idx: int = -1
        self.preview_hitbox_override: tuple[int, list[float], list[float]] | None = None  # (bone, bbmin, bbmax)
        self.preview_decal_hit: tuple[np.ndarray, np.ndarray] | None = None  # (pos, norm) subtle gold placement marker
        self.ref_hitbox_boxes: list[dict[str, Any]] = []  # Steam CS 1.6 Fair-Play reference hitbox wireframe overlay
        # v2.0.0: Live 3D billboard sprite preview over player/model head
        self._sprite_overlay: dict[str, Any] | None = None
        self._pending_del_tex_ids: list[int] = []
        self._sprite_vao: int = 0
        self._sprite_vbo_pos: int = 0
        self._sprite_vbo_norm: int = 0
        self._sprite_vbo_uv: int = 0
        # v3.0.0: Live 3D Kitbash accessory preview mounted on a bone of self.primary
        self.kitbash_slot: _GpuModelSlot | None = None
        self.kitbash_bone_idx: int = 0
        self.kitbash_transform = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)
        # v3.1.0: Live Multi-Layer Overlay Mesh Preview (painted makeup/fullbright plasma/additive aura before bake!)
        self._overlay_preview_chunks: list[dict[str, Any]] = []
        self._ovl_vao: int = 0
        self._ovl_vbo_pos: int = 0
        self._ovl_vbo_norm: int = 0
        self._ovl_vbo_uv: int = 0

        # Input state
        self._dragging = False
        self._drag_kind = "orbit"
        self._last_pos = (0.0, 0.0)
        self._keys_down: set[int] = set()
        self._gl_ready = False

        # GL handles & 3-tier renderer mode: 'glsl330' (VAO+VBO) | 'glsl120' (VBO, no VAO) | 'fixed_gl11' (pure GL 1.1)
        self._renderer_mode: str = "glsl330"
        self._force_renderer_mode: str | None = None
        self._gl_major: int = 3
        self._gl_init_error: str = ""
        self._mesh_prog = 0
        self._line_prog = 0
        self._white_tex = 0
        self._grid_vao = 0
        self._grid_vbo = 0
        self._grid_count = 0
        self._grid_arr: np.ndarray | None = None
        self._dyn_vao = 0
        self._dyn_vbo = 0
        self._last_proj = np.eye(4, dtype=np.float32)
        self._last_view = np.eye(4, dtype=np.float32)

        # 60 FPS animation timer
        self._last_tick = time.perf_counter()
        self._fps_frames = 0
        self._fps_t0 = time.perf_counter()
        self._fps_val = 60
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start(16)

        self.gpu_renderer_name = "OpenGL"

    # ------------------------------------------------------------------
    # OpenGL Setup (3-Tier Fallback: GLSL 330/130 VAO -> GLSL 120 VBO -> Fixed GL 1.1)
    # ------------------------------------------------------------------

    def _compile_shader(self, stype: int, src: str) -> int:
        if not bool(GL.glCreateShader):
            raise RuntimeError("glCreateShader unavailable")
        s = GL.glCreateShader(stype)
        if not s:
            raise RuntimeError("glCreateShader returned 0")
        GL.glShaderSource(s, src)
        GL.glCompileShader(s)
        if not GL.glGetShaderiv(s, GL.GL_COMPILE_STATUS):
            err = GL.glGetShaderInfoLog(s).decode("utf-8", errors="replace")
            GL.glDeleteShader(s)
            raise RuntimeError(err)
        return s

    def _build_program(self, v_src: str, f_src: str, bind_attrs: bool) -> int:
        if not bool(GL.glCreateProgram):
            raise RuntimeError("glCreateProgram unavailable")
        p = GL.glCreateProgram()
        if not p:
            raise RuntimeError("glCreateProgram returned 0")
        s1 = self._compile_shader(GL.GL_VERTEX_SHADER, v_src)
        try:
            s2 = self._compile_shader(GL.GL_FRAGMENT_SHADER, f_src)
        except Exception:
            GL.glDeleteShader(s1)
            GL.glDeleteProgram(p)
            raise
        GL.glAttachShader(p, s1)
        GL.glAttachShader(p, s2)
        if bind_attrs:
            if "aPos" in v_src:
                GL.glBindAttribLocation(p, 0, "aPos")
            if "aNorm" in v_src:
                GL.glBindAttribLocation(p, 1, "aNorm")
            if "aColor" in v_src:
                GL.glBindAttribLocation(p, 1, "aColor")
            if "aUV" in v_src:
                GL.glBindAttribLocation(p, 2, "aUV")
        GL.glLinkProgram(p)
        if not GL.glGetProgramiv(p, GL.GL_LINK_STATUS):
            err = GL.glGetProgramInfoLog(p).decode("utf-8", errors="replace")
            GL.glDeleteShader(s1)
            GL.glDeleteShader(s2)
            GL.glDeleteProgram(p)
            raise RuntimeError(err)
        GL.glDeleteShader(s1)
        GL.glDeleteShader(s2)
        return p

    def _link_program(self, vs: str, fs: str) -> int:
        try:
            return self._build_program(vs, fs, bind_attrs=False)
        except Exception:
            # Fallback for OpenGL 3.0 / 3.1 / GLSL 130
            import re as _re
            vs130 = _re.sub(r"layout\s*\(\s*location\s*=\s*\d+\s*\)\s+", "", vs.replace("#version 330 core", "#version 130"))
            fs130 = fs.replace("#version 330 core", "#version 130")
            return self._build_program(vs130, fs130, bind_attrs=True)

    def _prepare_gl_rgba(self, rgba: np.ndarray) -> tuple[np.ndarray, int, int]:
        """Resize NPOT textures to POT only on legacy GL 1.x contexts that lack GL_ARB_texture_non_power_of_two."""
        arr = np.ascontiguousarray(rgba, dtype=np.uint8)
        h, w = int(arr.shape[0]), int(arr.shape[1])
        if self._gl_major < 2 and ((w & (w - 1)) != 0 or (h & (h - 1)) != 0):
            nw, nh = _next_pot(w), _next_pot(h)
            im = Image.fromarray(arr, mode="RGBA").resize((nw, nh), Image.Resampling.BILINEAR)
            arr = np.ascontiguousarray(np.asarray(im, dtype=np.uint8), dtype=np.uint8)
            w, h = nw, nh
        return arr, w, h

    def initializeGL(self) -> None:
        _drain_gl_errors()
        self._gl_ready = True
        self._gl_init_error = ""
        self._mesh_prog = 0
        self._line_prog = 0
        self._grid_vao = 0
        self._grid_vbo = 0
        self._dyn_vao = 0
        self._dyn_vbo = 0
        self._gl_major = 3

        try:
            raw_r = GL.glGetString(GL.GL_RENDERER)
            raw_v = GL.glGetString(GL.GL_VERSION)
            r_str = raw_r.decode("utf-8", errors="ignore").strip() if raw_r else "OpenGL"
            v_str = raw_v.decode("utf-8", errors="ignore").split()[0] if raw_v else "1.1"
            try:
                self._gl_major = int(v_str.split(".")[0])
            except Exception:
                self._gl_major = 1
            self.gpu_renderer_name = f"{r_str} (GL {v_str})"
        except Exception:
            self._gl_major = 1
            self.gpu_renderer_name = "OpenGL 1.1"
        _drain_gl_errors()

        # Studio grid + subtle origin triad vertex buffer (used by all 3 tiers)
        verts: list[float] = []
        half, step = 64, 8
        for v in range(-half, half + 1, step):
            if v == 0:
                continue
            is_maj = (v % 16 == 0)
            r, g, b = (0.14, 0.175, 0.235) if is_maj else (0.092, 0.115, 0.155)
            verts.extend([-half, v, 0, r, g, b, half, v, 0, r, g, b])
            verts.extend([v, -half, 0, r, g, b, v, half, 0, r, g, b])
        # Quiet center cross + compact origin triad (never visually impales the model)
        verts.extend([-half, 0, 0, 0.18, 0.22, 0.29, half, 0, 0, 0.18, 0.22, 0.29])
        verts.extend([0, -half, 0, 0.18, 0.22, 0.29, 0, half, 0, 0.18, 0.22, 0.29])
        verts.extend([0, 0, 0.05, 0.78, 0.26, 0.28, 14, 0, 0.05, 0.78, 0.26, 0.28])
        verts.extend([0, 0, 0.05, 0.24, 0.72, 0.40, 0, 14, 0.05, 0.24, 0.72, 0.40])
        verts.extend([0, 0, 0.05, 0.28, 0.56, 0.90, 0, 0, 14, 0.28, 0.56, 0.90])
        arr = np.asarray(verts, dtype=np.float32)
        self._grid_arr = arr
        self._grid_count = len(arr) // 6

        # Fallback 1x1 white texture (pure OpenGL 1.1)
        try:
            self._white_tex = int(GL.glGenTextures(1))
            GL.glBindTexture(GL.GL_TEXTURE_2D, self._white_tex)
            px = np.array([210, 215, 224, 255], dtype=np.uint8)
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA, 1, 1, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, px)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_NEAREST)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_NEAREST)
        except Exception:
            self._white_tex = 0

        # Select renderer tier with automatic safe degradation
        forced = self._force_renderer_mode
        initialized_mode = ""

        # Tier 1: GLSL 330/130 + VAO + VBO
        if forced in (None, "glsl330") and self._gl_major >= 3:
            try:
                if not bool(GL.glGenVertexArrays) or not bool(GL.glGenBuffers):
                    raise RuntimeError("VAO/VBO functions unavailable")
                self._mesh_prog = self._link_program(_MESH_VS, _MESH_FS)
                self._line_prog = self._link_program(_LINE_VS, _LINE_FS)
                self._grid_vao = int(GL.glGenVertexArrays(1))
                self._grid_vbo = int(GL.glGenBuffers(1))
                if not self._grid_vao or not self._grid_vbo:
                    raise RuntimeError("VAO/VBO allocation returned 0")
                GL.glBindVertexArray(self._grid_vao)
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._grid_vbo)
                GL.glBufferData(GL.GL_ARRAY_BUFFER, arr.nbytes, arr, GL.GL_STATIC_DRAW)
                GL.glEnableVertexAttribArray(0)
                GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, 24, ctypes.c_void_p(0))
                GL.glEnableVertexAttribArray(1)
                GL.glVertexAttribPointer(1, 3, GL.GL_FLOAT, GL.GL_FALSE, 24, ctypes.c_void_p(12))
                GL.glBindVertexArray(0)

                self._dyn_vao = int(GL.glGenVertexArrays(1))
                self._dyn_vbo = int(GL.glGenBuffers(1))
                GL.glBindVertexArray(self._dyn_vao)
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._dyn_vbo)
                GL.glEnableVertexAttribArray(0)
                GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, 24, ctypes.c_void_p(0))
                GL.glEnableVertexAttribArray(1)
                GL.glVertexAttribPointer(1, 3, GL.GL_FLOAT, GL.GL_FALSE, 24, ctypes.c_void_p(12))
                GL.glBindVertexArray(0)
                initialized_mode = "glsl330"
            except Exception as exc:
                self._gl_init_error = f"GLSL330 fallback: {exc}"
                self._mesh_prog = 0
                self._line_prog = 0
            _drain_gl_errors()

        # Tier 2: GLSL 120 + VBO (NO VAO — OpenGL 2.0 / 2.1 / 3.0 / Intel HD 2000-3000 / VMs)
        if not initialized_mode and forced in (None, "glsl120") and self._gl_major >= 2:
            try:
                if not bool(GL.glGenBuffers):
                    raise RuntimeError("VBO functions unavailable")
                self._mesh_prog = self._build_program(_MESH_VS_120, _MESH_FS_120, bind_attrs=True)
                self._line_prog = self._build_program(_LINE_VS_120, _LINE_FS_120, bind_attrs=True)
                self._grid_vbo = int(GL.glGenBuffers(1))
                if not self._grid_vbo:
                    raise RuntimeError("VBO allocation returned 0")
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._grid_vbo)
                GL.glBufferData(GL.GL_ARRAY_BUFFER, arr.nbytes, arr, GL.GL_STATIC_DRAW)
                self._dyn_vbo = int(GL.glGenBuffers(1))
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
                initialized_mode = "glsl120"
            except Exception as exc:
                self._gl_init_error = f"GLSL120 fallback: {exc}"
                self._mesh_prog = 0
                self._line_prog = 0
            _drain_gl_errors()

        # Tier 3: Pure Fixed-Function OpenGL 1.1 (NO shaders, NO VBOs, NO VAOs — GDI Generic / ancient GPUs)
        if not initialized_mode:
            initialized_mode = "fixed_gl11"

        self._renderer_mode = initialized_mode
        if initialized_mode != "glsl330":
            self.gpu_renderer_name = f"{self.gpu_renderer_name} [{initialized_mode}]"
        _drain_gl_errors()

        if self.primary is not None:
            self._upload_slot_textures(self.primary)
            self._rebuild_slot_buffers(self.primary)
            self._skin_slot(self.primary)
            self.fit_to_model()
        for cs in self.compare_slots:
            self._upload_slot_textures(cs)
            self._rebuild_slot_buffers(cs)
            self._skin_slot(cs)

    def _free_slot_gpu(self, slot: _GpuModelSlot | None) -> None:
        if slot is None or not self._gl_ready:
            return
        self.makeCurrent()
        for tid in slot.tex_ids:
            if tid and tid != self._white_tex:
                try:
                    GL.glDeleteTextures([tid])
                except Exception:
                    pass
        slot.tex_ids = []
        for dm in slot.draw_meshes:
            for bkey in ("pos_vbo", "norm_vbo", "uv_vbo"):
                if dm.get(bkey):
                    try:
                        GL.glDeleteBuffers(1, [dm[bkey]])
                    except Exception:
                        pass
            if dm.get("vao"):
                try:
                    GL.glDeleteVertexArrays(1, [dm["vao"]])
                except Exception:
                    pass
        slot.draw_meshes = []

    def _upload_slot_textures(self, slot: _GpuModelSlot) -> None:
        if not self._gl_ready:
            return
        self.makeCurrent()
        for tid in slot.tex_ids:
            if tid and tid != self._white_tex:
                try:
                    GL.glDeleteTextures([tid])
                except Exception:
                    pass
        slot.tex_ids = []
        filt = GL.GL_NEAREST if self.pixelated_textures else GL.GL_LINEAR
        for tex in slot.mdl.textures:
            rgba, w, h = self._prepare_gl_rgba(tex.to_rgba_array())
            tid = int(GL.glGenTextures(1))
            GL.glBindTexture(GL.GL_TEXTURE_2D, tid)
            GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA, w, h, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, rgba)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_REPEAT)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, filt)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, filt)
            slot.tex_ids.append(tid)

    def update_primary_texture_rgba(self, tex_idx: int, rgba: np.ndarray, flags: int | None = None) -> None:
        """Hot-swap a single GPU texture in <2ms (used for Live Team Recolor & Live 3D Texture Paint)."""
        if self.primary is None or not self._gl_ready:
            return
        if not (0 <= tex_idx < len(self.primary.tex_ids)):
            return
        self.makeCurrent()
        arr, w, h = self._prepare_gl_rgba(rgba)
        tid = self.primary.tex_ids[tex_idx]
        GL.glBindTexture(GL.GL_TEXTURE_2D, tid)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA, w, h, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, arr)
        if flags is not None:
            self.primary.tex_flags[tex_idx] = flags
            self.primary.tex_masked[tex_idx] = bool(flags & STUDIO_NF_MASKED) or self.primary.mdl.textures[tex_idx].name.startswith("{")
        self.update()

    def set_texture_filtering(self, pixelated: bool) -> None:
        self.pixelated_textures = pixelated
        if self.primary and self._gl_ready:
            self.makeCurrent()
            filt = GL.GL_NEAREST if pixelated else GL.GL_LINEAR
            for tid in self.primary.tex_ids:
                GL.glBindTexture(GL.GL_TEXTURE_2D, tid)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, filt)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, filt)
            self.update()

    def _rebuild_slot_buffers(self, slot: _GpuModelSlot) -> None:
        if not self._gl_ready:
            slot.dirty_buffers = True
            return
        self.makeCurrent()
        for dm in slot.draw_meshes:
            for bkey in ("pos_vbo", "norm_vbo", "uv_vbo"):
                if dm.get(bkey):
                    try:
                        GL.glDeleteBuffers(1, [dm[bkey]])
                    except Exception:
                        pass
            if dm.get("vao"):
                try:
                    GL.glDeleteVertexArrays(1, [dm["vao"]])
                except Exception:
                    pass
        slot.draw_meshes = []

        mdl = slot.mdl
        for bp_idx, bp in enumerate(mdl.bodyparts):
            if not bp.submodels:
                continue
            sm_idx = min(slot.selected_body[bp_idx], len(bp.submodels) - 1)
            sm = bp.submodels[sm_idx]
            for m_idx, mesh in enumerate(sm.meshes):
                vc = mesh.numtris * 3
                if vc == 0:
                    continue
                uvs_c = np.ascontiguousarray(mesh.uvs, dtype=np.float32)
                vao = 0
                pos_vbo = 0
                norm_vbo = 0
                uv_vbo = 0

                if self._renderer_mode == "glsl330":
                    vao = int(GL.glGenVertexArrays(1))
                    pos_vbo = int(GL.glGenBuffers(1))
                    norm_vbo = int(GL.glGenBuffers(1))
                    uv_vbo = int(GL.glGenBuffers(1))

                    GL.glBindVertexArray(vao)
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, pos_vbo)
                    GL.glBufferData(GL.GL_ARRAY_BUFFER, mesh.positions.nbytes, None, GL.GL_DYNAMIC_DRAW)
                    GL.glEnableVertexAttribArray(0)
                    GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, 0, None)

                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, norm_vbo)
                    GL.glBufferData(GL.GL_ARRAY_BUFFER, mesh.normals.nbytes, None, GL.GL_DYNAMIC_DRAW)
                    GL.glEnableVertexAttribArray(1)
                    GL.glVertexAttribPointer(1, 3, GL.GL_FLOAT, GL.GL_FALSE, 0, None)

                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, uv_vbo)
                    GL.glBufferData(GL.GL_ARRAY_BUFFER, uvs_c.nbytes, uvs_c, GL.GL_STATIC_DRAW)
                    GL.glEnableVertexAttribArray(2)
                    GL.glVertexAttribPointer(2, 2, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
                    GL.glBindVertexArray(0)
                elif self._renderer_mode == "glsl120":
                    pos_vbo = int(GL.glGenBuffers(1))
                    norm_vbo = int(GL.glGenBuffers(1))
                    uv_vbo = int(GL.glGenBuffers(1))

                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, pos_vbo)
                    GL.glBufferData(GL.GL_ARRAY_BUFFER, mesh.positions.nbytes, None, GL.GL_DYNAMIC_DRAW)
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, norm_vbo)
                    GL.glBufferData(GL.GL_ARRAY_BUFFER, mesh.normals.nbytes, None, GL.GL_DYNAMIC_DRAW)
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, uv_vbo)
                    GL.glBufferData(GL.GL_ARRAY_BUFFER, uvs_c.nbytes, uvs_c, GL.GL_STATIC_DRAW)
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)

                slot.draw_meshes.append({
                    "bp_idx": bp_idx,
                    "sm_idx": sm_idx,
                    "mesh_idx": m_idx,
                    "mesh": mesh,
                    "vert_count": vc,
                    "vao": vao,
                    "pos_vbo": pos_vbo,
                    "norm_vbo": norm_vbo,
                    "uv_vbo": uv_vbo,
                    "uvs_c": uvs_c,
                    "skinned_pos": np.ascontiguousarray(mesh.positions, dtype=np.float32),
                    "skinned_norm": np.ascontiguousarray(mesh.normals, dtype=np.float32),
                })
        slot.dirty_buffers = False

    def _skin_slot(self, slot: _GpuModelSlot) -> None:
        if slot.dirty_buffers:
            self._rebuild_slot_buffers(slot)
        safe_frame = int(slot.anim_frame) if math.isfinite(slot.anim_frame) else 0
        mats = compute_goldsrc_bone_matrices(slot.mdl, slot.selected_seq, safe_frame)
        slot.bone_mats = mats
        max_b = len(mats) - 1
        mins = np.array([1e9, 1e9, 1e9], dtype=np.float32)
        maxs = np.array([-1e9, -1e9, -1e9], dtype=np.float32)

        for dm in slot.draw_meshes:
            mesh = dm["mesh"]
            vb = np.clip(mesh.vert_bones, 0, max_b)
            nb = np.clip(mesh.norm_bones, 0, max_b)

            # Fast vectorized numpy skinning: pos' = R_bone @ pos + T_bone
            bm_v = mats[vb]  # (V, 3, 4)
            s_pos = np.einsum("vij,vj->vi", bm_v[:, :, :3], mesh.positions) + bm_v[:, :, 3]
            bm_n = mats[nb]
            s_norm = np.einsum("vij,vj->vi", bm_n[:, :, :3], mesh.normals)

            if not np.all(np.isfinite(s_pos)):
                s_pos = np.nan_to_num(s_pos, nan=0.0, posinf=0.0, neginf=0.0)
            if not np.all(np.isfinite(s_norm)):
                s_norm = np.nan_to_num(s_norm, nan=0.0, posinf=0.0, neginf=0.0)

            s_pos = np.ascontiguousarray(s_pos, dtype=np.float32)
            s_norm = np.ascontiguousarray(s_norm, dtype=np.float32)
            dm["skinned_pos"] = s_pos
            dm["skinned_norm"] = s_norm

            if len(s_pos):
                mins = np.minimum(mins, s_pos.min(axis=0))
                maxs = np.maximum(maxs, s_pos.max(axis=0))

            if dm["pos_vbo"]:
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, dm["pos_vbo"])
                GL.glBufferSubData(GL.GL_ARRAY_BUFFER, 0, s_pos.nbytes, s_pos)
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, dm["norm_vbo"])
                GL.glBufferSubData(GL.GL_ARRAY_BUFFER, 0, s_norm.nbytes, s_norm)
                if self._renderer_mode == "glsl120":
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)

        if np.all(np.isfinite(mins)) and np.all(np.isfinite(maxs)) and mins[0] < maxs[0]:
            slot.bounds = [float(mins[0]), float(mins[1]), float(mins[2]), float(maxs[0]), float(maxs[1]), float(maxs[2])]

    # ------------------------------------------------------------------
    # Public Model API
    # ------------------------------------------------------------------

    def set_primary_model(self, mdl: MdlModel, preserve_camera: bool = False) -> None:
        self._free_slot_gpu(self.primary)
        self.primary = _GpuModelSlot(mdl, offset_x=0.0)
        self.preview_transform = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0)
        if self._gl_ready:
            self._upload_slot_textures(self.primary)
            self._rebuild_slot_buffers(self.primary)
            self._skin_slot(self.primary)
        if not preserve_camera:
            self.fit_to_model()
        self.update()

    def set_compare_models(self, models: list[MdlModel], mode: str = "side_by_side") -> None:
        for cs in self.compare_slots:
            self._free_slot_gpu(cs)
        self.compare_slots = []
        self.compare_mode = mode if models else "off"

        span_x = 36.0
        if self.primary:
            b = self.primary.bounds
            span_x = max(24.0, (b[3] - b[0]) * 1.35)

        for idx, m in enumerate(models, 1):
            off = 0.0 if mode == "ghost_overlay" else span_x * idx
            slot = _GpuModelSlot(m, offset_x=off)
            if self.primary and 0 <= self.primary.selected_seq < len(m.sequences):
                slot.selected_seq = self.primary.selected_seq
                slot.anim_frame = self.primary.anim_frame
            slot.alpha = 0.52 if mode == "ghost_overlay" else 1.0
            if self._gl_ready:
                self._upload_slot_textures(slot)
                self._rebuild_slot_buffers(slot)
            self.compare_slots.append(slot)
        self.update()

    def set_player_mannequin(
        self,
        player_mdl: MdlModel | None,
        bone_name: str = "Bip01 Head",
        seq_hint: str = "idle",
        alpha: float = 0.72,
    ) -> None:
        """Load or clear a live CS 1.6 player mannequin for real-time hat/wings/p_ weapon fitting."""
        self._free_slot_gpu(self.mannequin_slot)
        self.mannequin_slot = None
        self.mannequin_active = False
        if player_mdl is None:
            self.update()
            return
        slot = _GpuModelSlot(player_mdl, offset_x=0.0)
        slot.alpha = max(0.15, min(1.0, float(alpha)))
        self.mannequin_slot = slot
        self.mannequin_active = True
        self.set_mannequin_bone(bone_name)
        self.set_mannequin_pose(seq_hint)
        if self._gl_ready:
            self._upload_slot_textures(slot)
            self._rebuild_slot_buffers(slot)
            self._skin_slot(slot)
            # Frame the mannequin nicely so both player & fitted accessory are clearly visible
            b = slot.bounds
            cx, cy, cz = (b[0] + b[3]) * 0.5, (b[1] + b[4]) * 0.5, (b[2] + b[5]) * 0.5
            span = max(24.0, math.sqrt((b[3] - b[0]) ** 2 + (b[4] - b[1]) ** 2 + (b[5] - b[2]) ** 2))
            self.cam_target = np.array([cx, cy, cz], dtype=np.float32)
            self.cam_dist = span * 1.15
            self.cam_yaw = -0.65
            self.cam_pitch = 0.18
        self.update()

    def set_mannequin_bone(self, bone_name: str) -> int:
        self.mannequin_bone_name = bone_name
        self.mannequin_bone_idx = 0
        if self.mannequin_slot is not None:
            low = bone_name.strip().lower()
            for b in self.mannequin_slot.mdl.bones:
                if b.name.lower() == low or low in b.name.lower():
                    self.mannequin_bone_idx = b.index
                    break
        self.update()
        return self.mannequin_bone_idx

    def set_mannequin_pose(self, seq_hint: str) -> None:
        if self.mannequin_slot is None:
            return
        low = seq_hint.strip().lower()
        for s in self.mannequin_slot.mdl.sequences:
            if low in s.label.lower() and not any(bad in s.label.lower() for bad in ("death", "die")):
                self.mannequin_slot.selected_seq = s.index
                self.mannequin_slot.anim_frame = 0.0
                break
        self.update()

    def set_mannequin_alpha(self, alpha: float) -> None:
        if self.mannequin_slot is not None:
            self.mannequin_slot.alpha = max(0.15, min(1.0, float(alpha)))
            self.update()

    def set_ref_hitbox_overlay(self, boxes: list[dict[str, Any]] | None) -> None:
        """Set or clear Steam CS 1.6 Fair-Play reference hitboxes rendered on top of the active player model."""
        self.ref_hitbox_boxes = list(boxes) if boxes else []
        self.update()

    def set_body_submodel(self, bp_idx: int, sm_idx: int, *, sync_linked: bool = True) -> int:
        if self.primary and 0 <= bp_idx < len(self.primary.selected_body):
            mdl = self.primary.mdl
            _, shared_base = mdl.linked_siblings(bp_idx)
            if sync_linked:
                bv, sel = mdl.set_bodygroup_value(self.primary.body_value, bp_idx, sm_idx, sync_linked=True)
                self.primary.body_value = bv
                self.primary.selected_body = sel
            elif not shared_base:
                bv, sel = mdl.set_bodygroup_value(self.primary.body_value, bp_idx, sm_idx, sync_linked=False)
                self.primary.body_value = bv
                self.primary.selected_body = sel
            else:
                # Explicit unlinked preview override for a shared-base part (UI inspection only)
                self.primary.selected_body[bp_idx] = max(0, min(int(sm_idx), len(mdl.bodyparts[bp_idx].submodels) - 1))
                self.primary.body_value = mdl.encode_body_selection(self.primary.selected_body)
            self.primary.dirty_buffers = True
            self.update()
            return self.primary.body_value
        return 0

    def set_body_value(self, body_value: int) -> list[int]:
        """Set GoldSrc pev->body (Body Value) like Half-Life Asset Manager, updating all bodyparts."""
        if self.primary:
            bv = max(0, int(body_value))
            self.primary.body_value = bv
            self.primary.selected_body = self.primary.mdl.decode_body_value(bv)
            self.primary.dirty_buffers = True
            self.update()
            return list(self.primary.selected_body)
        return []

    def set_skin_family(self, skin_idx: int) -> None:
        if self.primary:
            self.primary.selected_skin = skin_idx
            self.update()

    def set_sequence(self, seq_idx: int) -> None:
        if self.primary:
            self.primary.selected_seq = seq_idx
            self.primary.anim_frame = 0.0
            for cs in self.compare_slots:
                if seq_idx < len(cs.mdl.sequences):
                    cs.selected_seq = seq_idx
                    cs.anim_frame = 0.0
            self.update()

    def set_frame(self, frame: float) -> None:
        if self.primary:
            self.primary.anim_frame = frame
            for cs in self.compare_slots:
                cs.anim_frame = frame
            self.update()

    def fit_to_model(self) -> None:
        self.first_person_mode = False
        self.free_cam_mode = False
        if not self.primary:
            return
        b = self.primary.bounds
        cx, cy, cz = (b[0] + b[3]) * 0.5, (b[1] + b[4]) * 0.5, (b[2] + b[5]) * 0.5
        span = max(8.0, math.sqrt((b[3] - b[0]) ** 2 + (b[4] - b[1]) ** 2 + (b[5] - b[2]) ** 2))
        self.cam_target = np.array([cx, cy, cz], dtype=np.float32)
        self.cam_dist = span * 1.18
        is_v = self.primary.mdl.path.name.lower().startswith("v_")
        self.cam_yaw = -1.25 if is_v else -0.65
        self.cam_pitch = 0.22
        self.fov_deg = 55.0
        self.update()

    def set_camera_preset(self, preset: str) -> None:
        self.free_cam_mode = False
        if preset == "fpv":
            self.first_person_mode = True
            self.ortho_mode = False
            self.fov_deg = float(self.fpv_fov_deg)
            self.update()
            return
        self.first_person_mode = False
        self.fov_deg = 55.0
        presets = {
            "front": (0.0, 0.04),
            "back": (math.pi, 0.04),
            "right": (-math.pi * 0.5, 0.04),
            "left": (math.pi * 0.5, 0.04),
            "top": (0.0, 1.50),
            "bottom": (0.0, -1.50),
        }
        if preset == "reset":
            self.fit_to_model()
        elif preset in presets:
            self.cam_yaw, self.cam_pitch = presets[preset]
            self.update()

    def set_map_lighting_preset(self, key: str) -> None:
        """Apply authentic CS 1.6 map lighting preset (de_dust2, de_inferno, dark_tunnel, NVG, etc.)."""
        cfg = MAP_LIGHTING_PRESETS.get(key, MAP_LIGHTING_PRESETS["studio"])
        self.map_lighting_preset = key if key in MAP_LIGHTING_PRESETS else "studio"
        self.bg_color = cfg["bg"]
        self.light_ambient = float(cfg["ambient"])
        self.light_diffuse = float(cfg["diffuse"])
        self.light_azimuth = float(cfg["az"])
        self.light_elevation = float(cfg["el"])
        self.light_tint = tuple(cfg["tint"])
        self.nvg_mode = bool(cfg["nvg"])
        self.update()

    def set_fpv_fov(self, fov_deg: float) -> None:
        self.fpv_fov_deg = max(55.0, min(120.0, float(fov_deg)))
        if self.first_person_mode:
            self.fov_deg = self.fpv_fov_deg
        self.update()

    def aim_camera_at_normal(self, world_norm: np.ndarray | list[float], world_pos: np.ndarray | list[float] | None = None) -> None:
        """Swing orbit camera straight in front of `world_norm` so auto-placed decals are immediately visible."""
        n = np.asarray(world_norm, dtype=np.float64).reshape(3)
        nl = float(np.linalg.norm(n))
        if nl < 1e-6:
            return
        n = n / nl
        self.first_person_mode = False
        self.free_cam_mode = False
        self.fov_deg = 55.0
        self.cam_yaw = math.atan2(float(n[1]), float(n[0]))
        self.cam_pitch = max(-1.25, min(1.25, math.asin(max(-0.95, min(0.95, float(n[2]))))))
        if world_pos is not None:
            wp = np.asarray(world_pos, dtype=np.float32).reshape(3)
            # Gently blend focus toward the decal area while keeping full model comfortably in frame
            self.cam_target = (0.65 * self.cam_target + 0.35 * wp).astype(np.float32)
        self.update()

    def set_fpv_left_hand(self, left_hand: bool) -> None:
        self.fpv_left_hand = bool(left_hand)
        self.update()

    # ------------------------------------------------------------------
    # v2.0.0: Live 3D Billboard Sprite Preview (Over Player Head / World)
    # ------------------------------------------------------------------

    def set_sprite_overlay(
        self,
        frames_rgba: list[Image.Image] | None,
        fps: float = 10.0,
        height_offset: float = 8.0,
        scale: float = 0.22,
        origin_mode: str = "bottom",
        tex_format: int = 3,
    ) -> None:
        """Display an animated camera-facing CS 1.6 sprite right above the active 3D player/model."""
        if self._sprite_overlay and self._sprite_overlay.get("tex_ids"):
            self._pending_del_tex_ids.extend(int(t) for t in self._sprite_overlay["tex_ids"] if t)
        if not frames_rgba:
            self._sprite_overlay = None
            self.update()
            return
        arrs = [np.ascontiguousarray(im.convert("RGBA"), dtype=np.uint8) for im in frames_rgba]
        h0, w0 = arrs[0].shape[:2]
        self._sprite_overlay = {
            "frames": arrs,
            "tex_ids": [],
            "fps": max(1.0, min(60.0, float(fps))),
            "height_offset": float(height_offset),
            "scale": max(0.04, min(2.0, float(scale))),
            "origin_mode": str(origin_mode or "bottom"),
            "tex_format": int(tex_format),
            "t0": time.perf_counter(),
            "w_px": int(w0),
            "h_px": int(h0),
        }
        self.update()

    def clear_sprite_overlay(self) -> None:
        self.set_sprite_overlay(None)

    def set_kitbash_accessory(
        self,
        acc_mdl: MdlModel | None,
        bone_name: str = "Bip01 Head",
        transform: tuple[float, float, float, float, float, float, float] = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0),
    ) -> None:
        """v3.0.0: Mount an accessory MDL live on a bone of the active player model for interactive Kitbash preview."""
        if self.kitbash_slot is not None:
            self._free_slot_gpu(self.kitbash_slot)
            self.kitbash_slot = None
        self.kitbash_transform = transform
        if acc_mdl is None:
            self.update()
            return
        slot = _GpuModelSlot(acc_mdl, offset_x=0.0)
        slot.alpha = 1.0
        if self._gl_ready:
            self._upload_slot_textures(slot)
            self._rebuild_slot_buffers(slot)
            self._skin_slot(slot)
        self.kitbash_slot = slot
        self.set_kitbash_bone(bone_name)
        self.update()

    def set_kitbash_bone(self, bone_name: str) -> None:
        self.kitbash_bone_idx = 0
        if self.primary is not None and self.primary.mdl.bones:
            from sparta_studio.core.v30_skin_kitbash import resolve_player_bone_index
            b_idx, _ = resolve_player_bone_index(self.primary.mdl, bone_name)
            self.kitbash_bone_idx = b_idx
        self.update()

    # ------------------------------------------------------------------
    # v3.1.0: Live Multi-Layer Overlay Mesh Preview (Fullbright/Additive/Masked/Chrome)
    # ------------------------------------------------------------------

    def set_overlay_preview_meshes(self, chunks: list[dict[str, Any]] | None) -> None:
        """Upload/replace live multi-layer overlay preview chunks rendered directly on top of self.primary."""
        for old in self._overlay_preview_chunks:
            tid = int(old.get("tex_id", 0) or 0)
            if tid:
                self._pending_del_tex_ids.append(tid)
        self._overlay_preview_chunks = []
        if chunks:
            for ch in chunks:
                item = dict(ch)
                item["tex_id"] = 0
                self._overlay_preview_chunks.append(item)
        self.update()

    def clear_overlay_preview_meshes(self) -> None:
        self.set_overlay_preview_meshes(None)

    def _draw_overlay_preview_meshes(self, proj: np.ndarray, view: np.ndarray, eye: np.ndarray) -> None:
        """Skin and render live multi-layer overlay meshes with exact GoldSrc material flags across all 3 GL tiers."""
        if not self._overlay_preview_chunks or self.primary is None or len(self.primary.bone_mats) == 0:
            return

        bmats = self.primary.bone_mats
        n_b = len(bmats)
        tx, ty, tz, rx, ry, rz, sx, sy, sz = self.preview_transform
        model_mat = _mat4_trs(tx + float(self.primary.offset[0]), ty, tz, rx, ry, rz, sx, sy, sz)

        la = math.radians(self.light_azimuth)
        le = math.radians(self.light_elevation)
        ldir = np.array([math.cos(le) * math.cos(la), math.cos(le) * math.sin(la), math.sin(le)], dtype=np.float32)

        # Lazy texture upload inside active paintGL context
        filt = GL.GL_NEAREST if self.pixelated_textures else GL.GL_LINEAR
        for ch in self._overlay_preview_chunks:
            if not ch.get("tex_id"):
                rgba, tw, th = self._prepare_gl_rgba(ch["rgba"])
                tid = int(GL.glGenTextures(1))
                GL.glBindTexture(GL.GL_TEXTURE_2D, tid)
                GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
                GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA, tw, th, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, rgba)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_REPEAT)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, filt)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, filt)
                ch["tex_id"] = tid

        # Skin each chunk's vertices & normals to live primary bone matrices
        skinned_chunks: list[tuple[dict[str, Any], np.ndarray, np.ndarray, np.ndarray]] = []
        for ch in self._overlay_preview_chunks:
            pos_l = ch["positions"]
            nrm_l = ch["normals"]
            uv_c = np.ascontiguousarray(ch["uvs"], dtype=np.float32)
            if len(pos_l) == 0:
                continue
            vb = np.clip(ch["vert_bones"], 0, n_b - 1)
            nb = np.clip(ch["norm_bones"], 0, n_b - 1)
            rm_v = bmats[vb, :, :3]
            tr_v = bmats[vb, :, 3]
            pos_s = np.ascontiguousarray(np.einsum("nij,nj->ni", rm_v, pos_l) + tr_v, dtype=np.float32)
            rm_n = bmats[nb, :, :3]
            nrm_s = np.ascontiguousarray(np.einsum("nij,nj->ni", rm_n, nrm_l), dtype=np.float32)
            skinned_chunks.append((ch, pos_s, nrm_s, uv_c))

        if not skinned_chunks:
            return

        GL.glDisable(GL.GL_CULL_FACE)
        GL.glEnable(GL.GL_BLEND)
        GL.glEnable(GL.GL_DEPTH_TEST)

        for additive_pass in (False, True):
            for ch, pos_s, nrm_s, uv_c in skinned_chunks:
                flags = int(ch.get("flags", 0))
                is_add = bool(flags & STUDIO_NF_ADDITIVE)
                if is_add != additive_pass:
                    continue
                is_masked = bool(ch.get("masked", False)) and not is_add
                is_fb = bool(flags & STUDIO_NF_FULLBRIGHT)
                is_chrome = bool(flags & STUDIO_NF_CHROME)
                tid = int(ch.get("tex_id", self._white_tex))
                n_verts = len(pos_s)

                if is_add:
                    GL.glDepthMask(GL.GL_FALSE)
                    GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE)
                else:
                    GL.glDepthMask(GL.GL_TRUE)
                    GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)

                if self._renderer_mode == "fixed_gl11":
                    if bool(GL.glUseProgram):
                        GL.glUseProgram(0)
                    GL.glMatrixMode(GL.GL_PROJECTION)
                    GL.glLoadMatrixf(np.ascontiguousarray(proj.T, dtype=np.float32))
                    GL.glMatrixMode(GL.GL_MODELVIEW)
                    GL.glLoadMatrixf(np.ascontiguousarray(view.T, dtype=np.float32))
                    GL.glMultMatrixf(np.ascontiguousarray(model_mat.T, dtype=np.float32))
                    if is_fb or is_add:
                        GL.glDisable(GL.GL_LIGHTING)
                    else:
                        GL.glEnable(GL.GL_LIGHTING)
                    if is_masked:
                        GL.glEnable(GL.GL_ALPHA_TEST)
                        GL.glAlphaFunc(GL.GL_GREATER, 0.5)
                    else:
                        GL.glDisable(GL.GL_ALPHA_TEST)
                    GL.glEnable(GL.GL_TEXTURE_2D)
                    GL.glBindTexture(GL.GL_TEXTURE_2D, tid)
                    GL.glColor4f(1.0, 1.0, 1.0, 1.0)
                    GL.glEnableClientState(GL.GL_VERTEX_ARRAY)
                    GL.glEnableClientState(GL.GL_NORMAL_ARRAY)
                    GL.glEnableClientState(GL.GL_TEXTURE_COORD_ARRAY)
                    GL.glVertexPointer(3, GL.GL_FLOAT, 0, pos_s)
                    GL.glNormalPointer(GL.GL_FLOAT, 0, nrm_s)
                    GL.glTexCoordPointer(2, GL.GL_FLOAT, 0, uv_c)
                    GL.glDrawArrays(GL.GL_TRIANGLES, 0, n_verts)
                    GL.glDisableClientState(GL.GL_TEXTURE_COORD_ARRAY)
                    GL.glDisableClientState(GL.GL_NORMAL_ARRAY)
                    GL.glDisableClientState(GL.GL_VERTEX_ARRAY)
                    GL.glDisable(GL.GL_ALPHA_TEST)
                    GL.glDisable(GL.GL_LIGHTING)
                else:
                    if not self._ovl_vbo_pos:
                        self._ovl_vbo_pos = int(GL.glGenBuffers(1))
                        self._ovl_vbo_norm = int(GL.glGenBuffers(1))
                        self._ovl_vbo_uv = int(GL.glGenBuffers(1))
                        if self._renderer_mode == "glsl330":
                            self._ovl_vao = int(GL.glGenVertexArrays(1))
                            GL.glBindVertexArray(self._ovl_vao)
                            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._ovl_vbo_pos)
                            GL.glBufferData(GL.GL_ARRAY_BUFFER, pos_s.nbytes, pos_s, GL.GL_DYNAMIC_DRAW)
                            GL.glEnableVertexAttribArray(0)
                            GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
                            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._ovl_vbo_norm)
                            GL.glBufferData(GL.GL_ARRAY_BUFFER, nrm_s.nbytes, nrm_s, GL.GL_DYNAMIC_DRAW)
                            GL.glEnableVertexAttribArray(1)
                            GL.glVertexAttribPointer(1, 3, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
                            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._ovl_vbo_uv)
                            GL.glBufferData(GL.GL_ARRAY_BUFFER, uv_c.nbytes, uv_c, GL.GL_DYNAMIC_DRAW)
                            GL.glEnableVertexAttribArray(2)
                            GL.glVertexAttribPointer(2, 2, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
                            GL.glBindVertexArray(0)

                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._ovl_vbo_pos)
                    GL.glBufferData(GL.GL_ARRAY_BUFFER, pos_s.nbytes, pos_s, GL.GL_DYNAMIC_DRAW)
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._ovl_vbo_norm)
                    GL.glBufferData(GL.GL_ARRAY_BUFFER, nrm_s.nbytes, nrm_s, GL.GL_DYNAMIC_DRAW)
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._ovl_vbo_uv)
                    GL.glBufferData(GL.GL_ARRAY_BUFFER, uv_c.nbytes, uv_c, GL.GL_DYNAMIC_DRAW)

                    GL.glUseProgram(self._mesh_prog)
                    GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._mesh_prog, "uProj"), 1, GL.GL_TRUE, proj)
                    GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._mesh_prog, "uView"), 1, GL.GL_TRUE, view)
                    GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._mesh_prog, "uModel"), 1, GL.GL_TRUE, model_mat)
                    GL.glUniform3fv(GL.glGetUniformLocation(self._mesh_prog, "uCamPos"), 1, eye)
                    GL.glUniform3fv(GL.glGetUniformLocation(self._mesh_prog, "uLightDir"), 1, ldir)
                    GL.glUniform1f(GL.glGetUniformLocation(self._mesh_prog, "uAmbient"), self.light_ambient)
                    GL.glUniform1f(GL.glGetUniformLocation(self._mesh_prog, "uDiffuse"), self.light_diffuse)
                    GL.glUniform3f(GL.glGetUniformLocation(self._mesh_prog, "uLightTint"), float(self.light_tint[0]), float(self.light_tint[1]), float(self.light_tint[2]))
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uNvgMode"), 1 if self.nvg_mode else 0)
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uGoldSrcLight"), 1 if self.goldsrc_shading else 0)
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uTex"), 0)
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uRenderMode"), 0)
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uChrome"), 1 if is_chrome else 0)
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uMasked"), 1 if is_masked else 0)
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uFullbright"), 1 if (is_fb or is_add) else 0)
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uFlatshade"), 0)
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uHighlight"), 0)
                    GL.glUniform4f(GL.glGetUniformLocation(self._mesh_prog, "uOverrideColor"), 1.0, 1.0, 1.0, 1.0)
                    GL.glActiveTexture(GL.GL_TEXTURE0)
                    GL.glBindTexture(GL.GL_TEXTURE_2D, tid)

                    if self._renderer_mode == "glsl330":
                        GL.glBindVertexArray(self._ovl_vao)
                        GL.glDrawArrays(GL.GL_TRIANGLES, 0, n_verts)
                        GL.glBindVertexArray(0)
                    else:
                        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._ovl_vbo_pos)
                        GL.glEnableVertexAttribArray(0)
                        GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
                        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._ovl_vbo_norm)
                        GL.glEnableVertexAttribArray(1)
                        GL.glVertexAttribPointer(1, 3, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
                        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._ovl_vbo_uv)
                        GL.glEnableVertexAttribArray(2)
                        GL.glVertexAttribPointer(2, 2, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
                        GL.glDrawArrays(GL.GL_TRIANGLES, 0, n_verts)
                        GL.glDisableVertexAttribArray(2)
                        GL.glDisableVertexAttribArray(1)
                        GL.glDisableVertexAttribArray(0)
                        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)

        GL.glDepthMask(GL.GL_TRUE)
        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)

    def _draw_sprite_overlay(self, proj: np.ndarray, view: np.ndarray, eye: np.ndarray) -> None:
        """Render the live 3D billboard sprite overlay across all 3 GL tiers (glsl330 / glsl120 / fixed_gl11)."""
        if self._pending_del_tex_ids:
            try:
                GL.glDeleteTextures(self._pending_del_tex_ids)
            except Exception:
                pass
            self._pending_del_tex_ids.clear()

        ov = self._sprite_overlay
        if not ov or not ov.get("frames"):
            return

        # Lazy GL texture upload inside active paintGL context
        if not ov["tex_ids"]:
            filt = GL.GL_NEAREST if self.pixelated_textures else GL.GL_LINEAR
            clamp = getattr(GL, "GL_CLAMP_TO_EDGE", GL.GL_CLAMP)
            for raw_rgba in ov["frames"]:
                rgba, tw, th = self._prepare_gl_rgba(raw_rgba)
                tid = int(GL.glGenTextures(1))
                GL.glBindTexture(GL.GL_TEXTURE_2D, tid)
                GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
                GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA, tw, th, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, rgba)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, clamp)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, clamp)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, filt)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, filt)
                ov["tex_ids"].append(tid)

        tids = ov["tex_ids"]
        if not tids:
            return
        fi = int((time.perf_counter() - ov["t0"]) * ov["fps"]) % len(tids)
        tid = tids[fi]

        # Anchor right above active model's top geometry (or head bone XY)
        ref_slot = self.mannequin_slot if (self.mannequin_active and self.mannequin_slot is not None) else self.primary
        if ref_slot is not None and ref_slot.draw_meshes:
            b = ref_slot.bounds
            cx = 0.5 * (float(b[0]) + float(b[3]))
            cy = 0.5 * (float(b[1]) + float(b[4]))
            top_z = max(float(dm["skinned_pos"][:, 2].max()) for dm in ref_slot.draw_meshes if len(dm["skinned_pos"]) > 0)
            # If player has a head bone, align XY gently over the actual head pose
            for bn in ref_slot.mdl.bones:
                if "head" in bn.name.lower() and 0 <= bn.index < len(ref_slot.bone_mats):
                    bm = ref_slot.bone_mats[bn.index]
                    cx = float(bm[0, 3])
                    cy = float(bm[1, 3])
                    break
            anchor = np.array([cx, cy, top_z + ov["height_offset"]], dtype=np.float32)
        else:
            anchor = np.array([0.0, 0.0, 36.0 + ov["height_offset"]], dtype=np.float32)

        cam_right = view[0, :3].astype(np.float32)
        cam_up = view[1, :3].astype(np.float32)
        cam_fwd = -view[2, :3].astype(np.float32)
        cam_right /= max(1e-6, float(np.linalg.norm(cam_right)))
        cam_up /= max(1e-6, float(np.linalg.norm(cam_up)))
        cam_fwd /= max(1e-6, float(np.linalg.norm(cam_fwd)))

        world_w = max(4.0, ov["w_px"] * ov["scale"])
        world_h = max(4.0, ov["h_px"] * ov["scale"])
        x0, x1 = -0.5 * world_w, 0.5 * world_w
        om = ov["origin_mode"]
        if om == "bottom":
            y0, y1 = 0.0, world_h
        elif om == "top":
            y0, y1 = -world_h, 0.0
        else:
            y0, y1 = -0.5 * world_h, 0.5 * world_h

        bl = anchor + cam_right * x0 + cam_up * y0
        br = anchor + cam_right * x1 + cam_up * y0
        tr = anchor + cam_right * x1 + cam_up * y1
        tl = anchor + cam_right * x0 + cam_up * y1

        pos = np.ascontiguousarray(np.vstack([bl, br, tr, bl, tr, tl]), dtype=np.float32)
        norm = np.ascontiguousarray(np.tile(cam_fwd, (6, 1)), dtype=np.float32)
        uv = np.ascontiguousarray([[0.0, 1.0], [1.0, 1.0], [1.0, 0.0], [0.0, 1.0], [1.0, 0.0], [0.0, 0.0]], dtype=np.float32)

        tex_fmt = ov["tex_format"]
        is_add = (tex_fmt == 1)
        is_masked = (tex_fmt == 3)

        GL.glDisable(GL.GL_CULL_FACE)
        GL.glEnable(GL.GL_BLEND)
        if is_add:
            GL.glDepthMask(GL.GL_FALSE)
            GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE)
        else:
            GL.glDepthMask(GL.GL_TRUE if is_masked else GL.GL_FALSE)
            GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)

        if self._renderer_mode == "fixed_gl11":
            if bool(GL.glUseProgram):
                GL.glUseProgram(0)
            if bool(GL.glBindVertexArray):
                GL.glBindVertexArray(0)
            if bool(GL.glBindBuffer):
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
            GL.glMatrixMode(GL.GL_PROJECTION)
            GL.glLoadMatrixf(np.ascontiguousarray(proj.T, dtype=np.float32))
            GL.glMatrixMode(GL.GL_MODELVIEW)
            GL.glLoadMatrixf(np.ascontiguousarray(view.T, dtype=np.float32))
            GL.glDisable(GL.GL_LIGHTING)
            GL.glEnable(GL.GL_TEXTURE_2D)
            GL.glBindTexture(GL.GL_TEXTURE_2D, tid)
            GL.glColor4f(1.0, 1.0, 1.0, 1.0)
            if is_masked:
                GL.glEnable(GL.GL_ALPHA_TEST)
                GL.glAlphaFunc(GL.GL_GREATER, 0.5)
            GL.glEnableClientState(GL.GL_VERTEX_ARRAY)
            GL.glEnableClientState(GL.GL_TEXTURE_COORD_ARRAY)
            GL.glVertexPointer(3, GL.GL_FLOAT, 0, pos)
            GL.glTexCoordPointer(2, GL.GL_FLOAT, 0, uv)
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)
            GL.glDisableClientState(GL.GL_TEXTURE_COORD_ARRAY)
            GL.glDisableClientState(GL.GL_VERTEX_ARRAY)
            GL.glDisable(GL.GL_ALPHA_TEST)
        else:
            if not self._sprite_vbo_pos:
                self._sprite_vbo_pos = int(GL.glGenBuffers(1))
                self._sprite_vbo_norm = int(GL.glGenBuffers(1))
                self._sprite_vbo_uv = int(GL.glGenBuffers(1))
                if self._renderer_mode == "glsl330":
                    self._sprite_vao = int(GL.glGenVertexArrays(1))
                    GL.glBindVertexArray(self._sprite_vao)
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._sprite_vbo_pos)
                    GL.glBufferData(GL.GL_ARRAY_BUFFER, pos.nbytes, pos, GL.GL_DYNAMIC_DRAW)
                    GL.glEnableVertexAttribArray(0)
                    GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._sprite_vbo_norm)
                    GL.glBufferData(GL.GL_ARRAY_BUFFER, norm.nbytes, norm, GL.GL_DYNAMIC_DRAW)
                    GL.glEnableVertexAttribArray(1)
                    GL.glVertexAttribPointer(1, 3, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._sprite_vbo_uv)
                    GL.glBufferData(GL.GL_ARRAY_BUFFER, uv.nbytes, uv, GL.GL_STATIC_DRAW)
                    GL.glEnableVertexAttribArray(2)
                    GL.glVertexAttribPointer(2, 2, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
                    GL.glBindVertexArray(0)

            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._sprite_vbo_pos)
            GL.glBufferData(GL.GL_ARRAY_BUFFER, pos.nbytes, pos, GL.GL_DYNAMIC_DRAW)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._sprite_vbo_norm)
            GL.glBufferData(GL.GL_ARRAY_BUFFER, norm.nbytes, norm, GL.GL_DYNAMIC_DRAW)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._sprite_vbo_uv)
            GL.glBufferData(GL.GL_ARRAY_BUFFER, uv.nbytes, uv, GL.GL_DYNAMIC_DRAW)

            GL.glUseProgram(self._mesh_prog)
            GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._mesh_prog, "uProj"), 1, GL.GL_TRUE, proj)
            GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._mesh_prog, "uView"), 1, GL.GL_TRUE, view)
            GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._mesh_prog, "uModel"), 1, GL.GL_TRUE, np.eye(4, dtype=np.float32))
            GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uTex"), 0)
            GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uRenderMode"), 0)
            GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uChrome"), 0)
            GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uMasked"), 1 if is_masked else 0)
            GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uFullbright"), 1)
            GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uFlatshade"), 0)
            GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uNvgMode"), 1 if self.nvg_mode else 0)
            GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uHighlight"), 0)
            GL.glUniform4f(GL.glGetUniformLocation(self._mesh_prog, "uOverrideColor"), 1.0, 1.0, 1.0, 1.0)
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, tid)

            if self._renderer_mode == "glsl330":
                GL.glBindVertexArray(self._sprite_vao)
                GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)
                GL.glBindVertexArray(0)
            else:
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._sprite_vbo_pos)
                GL.glEnableVertexAttribArray(0)
                GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._sprite_vbo_norm)
                GL.glEnableVertexAttribArray(1)
                GL.glVertexAttribPointer(1, 3, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._sprite_vbo_uv)
                GL.glEnableVertexAttribArray(2)
                GL.glVertexAttribPointer(2, 2, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
                GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)
                GL.glDisableVertexAttribArray(2)
                GL.glDisableVertexAttribArray(1)
                GL.glDisableVertexAttribArray(0)
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)

        GL.glDepthMask(GL.GL_TRUE)
        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _compute_camera(self, aspect: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        if self.first_person_mode:
            # GoldSrc CS 1.6 v_* viewmodels point down +X with eye at origin (0,0,0) and +Z up
            eye = np.array([0.0, 0.0, 0.0], dtype=np.float32)
            target = np.array([32.0, 0.0, 0.0], dtype=np.float32)
        elif self.free_cam_mode:
            eye = self.free_cam_pos.copy()
            cp = math.cos(self.cam_pitch)
            fwd = np.array([cp * math.cos(self.cam_yaw), cp * math.sin(self.cam_yaw), math.sin(self.cam_pitch)], dtype=np.float32)
            target = eye + fwd * 20.0
        else:
            cp = math.cos(self.cam_pitch)
            eye = self.cam_target + np.array([
                self.cam_dist * cp * math.cos(self.cam_yaw),
                self.cam_dist * cp * math.sin(self.cam_yaw),
                self.cam_dist * math.sin(self.cam_pitch),
            ], dtype=np.float32)
            target = self.cam_target

        up = np.array([0.0, 0.0, 1.0], dtype=np.float32)
        view = _mat4_look_at(eye, target, up)
        if self.ortho_mode and not self.first_person_mode:
            half_h = max(2.0, self.cam_dist * 0.52)
            proj = _mat4_ortho(half_h, aspect, -1500.0, 1500.0)
        else:
            proj = _mat4_perspective(math.radians(self.fov_deg), aspect, 0.25, 2500.0)
            if self.first_person_mode and self.fpv_left_hand:
                # Instant cl_righthand 0 live screen-X mirror preview
                proj = proj.copy()
                proj[0, :] *= -1.0
        return proj, view, eye

    def _draw_mesh_vbo_or_vao(self, dm: dict[str, Any], prim: int) -> None:
        if self._renderer_mode == "glsl330":
            GL.glBindVertexArray(dm["vao"])
            GL.glDrawArrays(prim, 0, dm["vert_count"])
        else:
            # GLSL 120 without VAOs: bind VBOs + generic vertex attributes directly
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, dm["pos_vbo"])
            GL.glEnableVertexAttribArray(0)
            GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, dm["norm_vbo"])
            GL.glEnableVertexAttribArray(1)
            GL.glVertexAttribPointer(1, 3, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, dm["uv_vbo"])
            GL.glEnableVertexAttribArray(2)
            GL.glVertexAttribPointer(2, 2, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
            GL.glDrawArrays(prim, 0, dm["vert_count"])
            GL.glDisableVertexAttribArray(2)
            GL.glDisableVertexAttribArray(1)
            GL.glDisableVertexAttribArray(0)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)

    def _draw_colored_lines(self, arr: np.ndarray, mvp: np.ndarray, alpha: float, is_static_grid: bool = False) -> None:
        if arr is None or len(arr) < 6:
            return
        n_verts = len(arr) // 6
        if not is_static_grid:
            # Some AMD drivers overflow a full channel when lines overlap: yellow bones turned green
            arr = np.array(arr, dtype=np.float32).reshape(-1, 6)
            np.minimum(arr[:, 3:], 0.96, out=arr[:, 3:])
            arr = arr.ravel()
        if self._renderer_mode == "fixed_gl11":
            if bool(GL.glUseProgram):
                GL.glUseProgram(0)
            if bool(GL.glBindVertexArray):
                GL.glBindVertexArray(0)
            if bool(GL.glBindBuffer):
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
            GL.glDisable(GL.GL_TEXTURE_2D)
            GL.glDisable(GL.GL_LIGHTING)
            GL.glMatrixMode(GL.GL_PROJECTION)
            GL.glLoadIdentity()
            GL.glMatrixMode(GL.GL_MODELVIEW)
            GL.glLoadMatrixf(np.ascontiguousarray(mvp.T, dtype=np.float32))
            mat6 = arr.reshape(-1, 6)
            pts = np.ascontiguousarray(mat6[:, :3], dtype=np.float32)
            cols = np.ascontiguousarray(mat6[:, 3:6], dtype=np.float32)
            GL.glEnableClientState(GL.GL_VERTEX_ARRAY)
            GL.glEnableClientState(GL.GL_COLOR_ARRAY)
            GL.glVertexPointer(3, GL.GL_FLOAT, 0, pts)
            GL.glColorPointer(3, GL.GL_FLOAT, 0, cols)
            GL.glDrawArrays(GL.GL_LINES, 0, len(pts))
            GL.glDisableClientState(GL.GL_COLOR_ARRAY)
            GL.glDisableClientState(GL.GL_VERTEX_ARRAY)
            return

        GL.glUseProgram(self._line_prog)
        GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._line_prog, "uMVP"), 1, GL.GL_TRUE, mvp)
        GL.glUniform1f(GL.glGetUniformLocation(self._line_prog, "uAlpha"), alpha)
        if self._renderer_mode == "glsl330":
            if is_static_grid:
                GL.glBindVertexArray(self._grid_vao)
                GL.glDrawArrays(GL.GL_LINES, 0, n_verts)
            else:
                GL.glBindVertexArray(self._dyn_vao)
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._dyn_vbo)
                GL.glBufferData(GL.GL_ARRAY_BUFFER, arr.nbytes, arr, GL.GL_DYNAMIC_DRAW)
                GL.glDrawArrays(GL.GL_LINES, 0, n_verts)
            GL.glBindVertexArray(0)
        else:
            vbo = self._grid_vbo if is_static_grid else self._dyn_vbo
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
            if not is_static_grid:
                GL.glBufferData(GL.GL_ARRAY_BUFFER, arr.nbytes, arr, GL.GL_DYNAMIC_DRAW)
            GL.glEnableVertexAttribArray(0)
            GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, 24, ctypes.c_void_p(0))
            GL.glEnableVertexAttribArray(1)
            GL.glVertexAttribPointer(1, 3, GL.GL_FLOAT, GL.GL_FALSE, 24, ctypes.c_void_p(12))
            GL.glDrawArrays(GL.GL_LINES, 0, n_verts)
            GL.glDisableVertexAttribArray(1)
            GL.glDisableVertexAttribArray(0)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)

    def _draw_slot_fixed_gl11(
        self, slot: _GpuModelSlot, proj: np.ndarray, view: np.ndarray, model_mat: np.ndarray, ldir: np.ndarray
    ) -> None:
        """Pure OpenGL 1.1 fixed-function fallback (runs even on Windows GDI Generic 1.1 / legacy Intel GMA)."""
        if bool(GL.glUseProgram):
            GL.glUseProgram(0)
        if bool(GL.glBindVertexArray):
            GL.glBindVertexArray(0)
        if bool(GL.glBindBuffer):
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
        GL.glMatrixMode(GL.GL_PROJECTION)
        GL.glLoadMatrixf(np.ascontiguousarray(proj.T, dtype=np.float32))
        GL.glMatrixMode(GL.GL_MODELVIEW)
        GL.glLoadMatrixf(np.ascontiguousarray(view.T, dtype=np.float32))

        GL.glEnable(GL.GL_LIGHTING)
        GL.glEnable(GL.GL_LIGHT0)
        GL.glEnable(GL.GL_COLOR_MATERIAL)
        GL.glEnable(GL.GL_NORMALIZE)
        amb = max(0.08, min(1.0, float(self.light_ambient) + 0.06))
        dif = max(0.10, min(1.3, float(self.light_diffuse)))
        tr, tg, tb = self.light_tint
        if self.nvg_mode:
            tr, tg, tb = 0.25, 1.25, 0.28
        GL.glLightfv(GL.GL_LIGHT0, GL.GL_POSITION, [float(ldir[0]), float(ldir[1]), float(ldir[2]), 0.0])
        GL.glLightfv(GL.GL_LIGHT0, GL.GL_AMBIENT, [amb * tr, amb * tg, amb * tb, 1.0])
        GL.glLightfv(GL.GL_LIGHT0, GL.GL_DIFFUSE, [dif * tr, dif * tg, dif * tb, 1.0])
        GL.glMultMatrixf(np.ascontiguousarray(model_mat.T, dtype=np.float32))

        def _pass_gl11(additive_only: bool) -> None:
            for idx_dm, dm in enumerate(slot.draw_meshes):
                t_idx = slot.mdl.resolve_texture_index(dm["mesh"].skinref, slot.selected_skin)
                flags = slot.tex_flags[t_idx] if 0 <= t_idx < len(slot.tex_flags) else 0
                is_add = bool(flags & STUDIO_NF_ADDITIVE)
                if is_add != additive_only:
                    continue
                if is_add:
                    GL.glDepthMask(GL.GL_FALSE)
                    GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE)
                else:
                    GL.glDepthMask(GL.GL_TRUE)
                    GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)

                if flags & STUDIO_NF_FULLBRIGHT:
                    GL.glDisable(GL.GL_LIGHTING)
                else:
                    GL.glEnable(GL.GL_LIGHTING)

                masked = (0 <= t_idx < len(slot.tex_masked) and slot.tex_masked[t_idx])
                if masked:
                    GL.glEnable(GL.GL_ALPHA_TEST)
                    GL.glAlphaFunc(GL.GL_GREATER, 0.5)
                else:
                    GL.glDisable(GL.GL_ALPHA_TEST)

                if self.view_mode == "clay":
                    GL.glDisable(GL.GL_TEXTURE_2D)
                    GL.glColor4f(0.75, 0.78, 0.82, slot.alpha)
                else:
                    tid = slot.tex_ids[t_idx] if 0 <= t_idx < len(slot.tex_ids) else self._white_tex
                    GL.glEnable(GL.GL_TEXTURE_2D)
                    GL.glBindTexture(GL.GL_TEXTURE_2D, tid)
                    if idx_dm == slot.highlight_mesh_idx:
                        GL.glColor4f(1.0, 0.85, 0.55, slot.alpha)
                    else:
                        GL.glColor4f(1.0, 1.0, 1.0, slot.alpha)

                GL.glEnableClientState(GL.GL_VERTEX_ARRAY)
                GL.glEnableClientState(GL.GL_NORMAL_ARRAY)
                GL.glEnableClientState(GL.GL_TEXTURE_COORD_ARRAY)
                GL.glVertexPointer(3, GL.GL_FLOAT, 0, dm["skinned_pos"])
                GL.glNormalPointer(GL.GL_FLOAT, 0, dm["skinned_norm"])
                GL.glTexCoordPointer(2, GL.GL_FLOAT, 0, dm["uvs_c"])
                GL.glDrawArrays(GL.GL_TRIANGLES, 0, dm["vert_count"])
                GL.glDisableClientState(GL.GL_TEXTURE_COORD_ARRAY)
                GL.glDisableClientState(GL.GL_NORMAL_ARRAY)
                GL.glDisableClientState(GL.GL_VERTEX_ARRAY)

            GL.glDisable(GL.GL_ALPHA_TEST)
            GL.glDepthMask(GL.GL_TRUE)
            GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)

        if self.view_mode != "wire":
            GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_FILL)
            if self.view_mode == "shaded_wire":
                GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
                GL.glPolygonOffset(1.0, 1.0)
            _pass_gl11(False)
            _pass_gl11(True)
            GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)

        GL.glDisable(GL.GL_TEXTURE_2D)
        GL.glDisable(GL.GL_LIGHTING)

        if self.view_mode in ("wire", "shaded_wire"):
            GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_LINE)
            if self.view_mode == "wire":
                GL.glColor4f(0.95, 0.76, 0.25, 0.95)
            else:
                GL.glColor4f(0.96, 0.30, 0.22, 0.55)
            GL.glEnableClientState(GL.GL_VERTEX_ARRAY)
            for dm in slot.draw_meshes:
                GL.glVertexPointer(3, GL.GL_FLOAT, 0, dm["skinned_pos"])
                GL.glDrawArrays(GL.GL_TRIANGLES, 0, dm["vert_count"])
            GL.glDisableClientState(GL.GL_VERTEX_ARRAY)
            GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_FILL)

        if self.show_vertices:
            GL.glPointSize(3.5)
            GL.glColor4f(0.3, 0.95, 1.0, 0.95)
            GL.glEnableClientState(GL.GL_VERTEX_ARRAY)
            for dm in slot.draw_meshes:
                GL.glVertexPointer(3, GL.GL_FLOAT, 0, dm["skinned_pos"])
                GL.glDrawArrays(GL.GL_POINTS, 0, dm["vert_count"])
            GL.glDisableClientState(GL.GL_VERTEX_ARRAY)

    def _draw_slot(
        self,
        slot: _GpuModelSlot,
        proj: np.ndarray,
        view: np.ndarray,
        eye: np.ndarray,
        apply_preview_tr: bool,
        override_model_mat: np.ndarray | None = None,
    ) -> None:
        self._skin_slot(slot)
        if override_model_mat is not None:
            model_mat = override_model_mat
        elif apply_preview_tr:
            tx, ty, tz, rx, ry, rz, sx, sy, sz = self.preview_transform
            model_mat = _mat4_trs(tx + float(slot.offset[0]), ty, tz, rx, ry, rz, sx, sy, sz)
        else:
            model_mat = _mat4_trs(float(slot.offset[0]), float(slot.offset[1]), float(slot.offset[2]), 0, 0, 0, 1, 1, 1)

        if self.cull_backface:
            GL.glEnable(GL.GL_CULL_FACE)
            GL.glFrontFace(GL.GL_CW if (self.first_person_mode and self.fpv_left_hand) else GL.GL_CCW)
            GL.glCullFace(GL.GL_BACK)
        else:
            GL.glDisable(GL.GL_CULL_FACE)
            GL.glFrontFace(GL.GL_CCW)

        la = math.radians(self.light_azimuth)
        le = math.radians(self.light_elevation)
        ldir = np.array([math.cos(le) * math.cos(la), math.cos(le) * math.sin(la), math.sin(le)], dtype=np.float32)

        if self._renderer_mode == "fixed_gl11":
            self._draw_slot_fixed_gl11(slot, proj, view, model_mat, ldir)
        else:
            def _pass(additive_only: bool) -> None:
                GL.glUseProgram(self._mesh_prog)
                GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._mesh_prog, "uProj"), 1, GL.GL_TRUE, proj)
                GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._mesh_prog, "uView"), 1, GL.GL_TRUE, view)
                GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._mesh_prog, "uModel"), 1, GL.GL_TRUE, model_mat)
                GL.glUniform3fv(GL.glGetUniformLocation(self._mesh_prog, "uCamPos"), 1, eye)
                GL.glUniform3fv(GL.glGetUniformLocation(self._mesh_prog, "uLightDir"), 1, ldir)
                GL.glUniform1f(GL.glGetUniformLocation(self._mesh_prog, "uAmbient"), self.light_ambient)
                GL.glUniform1f(GL.glGetUniformLocation(self._mesh_prog, "uDiffuse"), self.light_diffuse)
                GL.glUniform3f(GL.glGetUniformLocation(self._mesh_prog, "uLightTint"), float(self.light_tint[0]), float(self.light_tint[1]), float(self.light_tint[2]))
                GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uNvgMode"), 1 if self.nvg_mode else 0)
                GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uGoldSrcLight"), 1 if self.goldsrc_shading else 0)
                GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uTex"), 0)

                mode_int = 1 if self.view_mode == "normals" else (2 if self.view_mode == "clay" else 0)
                for idx_dm, dm in enumerate(slot.draw_meshes):
                    t_idx = slot.mdl.resolve_texture_index(dm["mesh"].skinref, slot.selected_skin)
                    flags = slot.tex_flags[t_idx] if 0 <= t_idx < len(slot.tex_flags) else 0
                    is_add = bool(flags & STUDIO_NF_ADDITIVE)
                    if is_add != additive_only:
                        continue

                    if is_add:
                        GL.glDepthMask(GL.GL_FALSE)
                        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE)
                    else:
                        GL.glDepthMask(GL.GL_TRUE)
                        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)

                    tid = slot.tex_ids[t_idx] if 0 <= t_idx < len(slot.tex_ids) else self._white_tex
                    GL.glActiveTexture(GL.GL_TEXTURE0)
                    GL.glBindTexture(GL.GL_TEXTURE_2D, tid)

                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uRenderMode"), mode_int)
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uChrome"), 1 if (flags & STUDIO_NF_CHROME) else 0)
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uMasked"), 1 if (0 <= t_idx < len(slot.tex_masked) and slot.tex_masked[t_idx]) else 0)
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uFullbright"), 1 if (flags & STUDIO_NF_FULLBRIGHT) else 0)
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uFlatshade"), 1 if (flags & STUDIO_NF_FLATSHADE) else 0)
                    GL.glUniform4f(GL.glGetUniformLocation(self._mesh_prog, "uOverrideColor"), 1.0, 1.0, 1.0, slot.alpha)
                    GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uHighlight"), 1 if idx_dm == slot.highlight_mesh_idx else 0)

                    self._draw_mesh_vbo_or_vao(dm, GL.GL_TRIANGLES)
                GL.glDepthMask(GL.GL_TRUE)
                GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)

            if self.view_mode != "wire":
                GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_FILL)
                if self.view_mode == "shaded_wire":
                    GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
                    GL.glPolygonOffset(1.0, 1.0)
                _pass(False)
                _pass(True)
                GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)

            if self.view_mode in ("wire", "shaded_wire"):
                GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_LINE)
                GL.glUseProgram(self._mesh_prog)
                GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._mesh_prog, "uProj"), 1, GL.GL_TRUE, proj)
                GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._mesh_prog, "uView"), 1, GL.GL_TRUE, view)
                GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._mesh_prog, "uModel"), 1, GL.GL_TRUE, model_mat)
                GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uRenderMode"), 3)
                if self.view_mode == "wire":
                    GL.glUniform4f(GL.glGetUniformLocation(self._mesh_prog, "uOverrideColor"), 0.95, 0.76, 0.25, 0.95)
                else:
                    GL.glUniform4f(GL.glGetUniformLocation(self._mesh_prog, "uOverrideColor"), 0.96, 0.30, 0.22, 0.55)
                for dm in slot.draw_meshes:
                    self._draw_mesh_vbo_or_vao(dm, GL.GL_TRIANGLES)
                GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_FILL)

            if self.show_vertices:
                GL.glPointSize(3.5)
                GL.glUseProgram(self._mesh_prog)
                GL.glUniform1i(GL.glGetUniformLocation(self._mesh_prog, "uRenderMode"), 3)
                GL.glUniform4f(GL.glGetUniformLocation(self._mesh_prog, "uOverrideColor"), 0.3, 0.95, 1.0, 0.95)
                for dm in slot.draw_meshes:
                    self._draw_mesh_vbo_or_vao(dm, GL.GL_POINTS)

            if self._renderer_mode == "glsl330":
                GL.glBindVertexArray(0)

        GL.glDisable(GL.GL_CULL_FACE)

        # Overlays (bones, hitboxes, attachments, decal target marker, normal vectors)
        if apply_preview_tr and (
            self.show_bones or self.show_hitboxes or self.show_attachments
            or self.show_normal_lines or self.preview_att_override is not None
            or self.preview_hitbox_override is not None
            or self.preview_decal_hit is not None
        ):
            self._draw_overlays(slot, proj @ view @ model_mat)

    def _draw_overlays(self, slot: _GpuModelSlot, mvp: np.ndarray) -> None:
        lines: list[float] = []
        mats = slot.bone_mats

        def push(p0, p1, c):
            lines.extend([p0[0], p0[1], p0[2], c[0], c[1], c[2], p1[0], p1[1], p1[2], c[0], c[1], c[2]])

        def xform(bm, x, y, z):
            return (
                bm[0, 0] * x + bm[0, 1] * y + bm[0, 2] * z + bm[0, 3],
                bm[1, 0] * x + bm[1, 1] * y + bm[1, 2] * z + bm[1, 3],
                bm[2, 0] * x + bm[2, 1] * y + bm[2, 2] * z + bm[2, 3],
            )

        if self.show_bones:
            for b in slot.mdl.bones:
                p = (float(mats[b.index, 0, 3]), float(mats[b.index, 1, 3]), float(mats[b.index, 2, 3]))
                if 0 <= b.parent < len(mats):
                    pp = (float(mats[b.parent, 0, 3]), float(mats[b.parent, 1, 3]), float(mats[b.parent, 2, 3]))
                    push(pp, p, (1.0, 0.78, 0.2))
                s = 0.6
                push((p[0] - s, p[1], p[2]), (p[0] + s, p[1], p[2]), (0.2, 1.0, 0.9))
                push((p[0], p[1] - s, p[2]), (p[0], p[1] + s, p[2]), (0.2, 1.0, 0.9))

        if self.show_hitboxes or self.preview_hitbox_override is not None:
            edges = ((0, 1), (1, 3), (3, 2), (2, 0), (4, 5), (5, 7), (7, 6), (6, 4), (0, 4), (1, 5), (2, 6), (3, 7))
            for hb in slot.mdl.hitboxes:
                is_sel = (hb.index == self.selected_hitbox_idx)
                if is_sel and self.preview_hitbox_override is not None:
                    b_i, bmin_v, bmax_v = self.preview_hitbox_override
                else:
                    b_i, bmin_v, bmax_v = hb.bone, hb.bbmin, hb.bbmax
                bm = mats[min(max(0, b_i), len(mats) - 1)]
                x0, y0, z0 = bmin_v
                x1, y1, z1 = bmax_v
                cs = [
                    xform(bm, x0, y0, z0), xform(bm, x1, y0, z0), xform(bm, x0, y1, z0), xform(bm, x1, y1, z0),
                    xform(bm, x0, y0, z1), xform(bm, x1, y0, z1), xform(bm, x0, y1, z1), xform(bm, x1, y1, z1),
                ]
                col = (1.0, 0.96, 0.35) if is_sel else HITGROUP_COLORS.get(hb.group, (0.9, 0.9, 0.9))
                for a, b_idx in edges:
                    push(cs[a], cs[b_idx], col)
                if is_sel:
                    # Draw bright XYZ center axes inside the active selected hitbox
                    cx, cy, cz = 0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.5 * (z0 + z1)
                    cp = xform(bm, cx, cy, cz)
                    sx = max(1.2, abs(x1 - x0) * 0.45)
                    sy = max(1.2, abs(y1 - y0) * 0.45)
                    sz = max(1.2, abs(z1 - z0) * 0.45)
                    push(cp, xform(bm, cx + sx, cy, cz), (1.0, 0.25, 0.25))
                    push(cp, xform(bm, cx, cy + sy, cz), (0.25, 1.0, 0.35))
                    push(cp, xform(bm, cx, cy, cz + sz), (0.30, 0.65, 1.0))

        if self.show_attachments or self.preview_att_override is not None:
            for att in slot.mdl.attachments:
                is_sel = (att.index == self.selected_att_idx)
                if is_sel and self.preview_att_override is not None:
                    b_i, org = self.preview_att_override
                else:
                    b_i, org = att.bone, att.org
                bm = mats[min(max(0, b_i), len(mats) - 1)]
                p = xform(bm, org[0], org[1], org[2])
                if is_sel:
                    # Bright RGB XYZ gizmo + gold diamond for active attachment
                    s = 3.8
                    push(p, xform(bm, org[0] + s, org[1], org[2]), (1.0, 0.25, 0.25))
                    push(p, xform(bm, org[0], org[1] + s, org[2]), (0.25, 1.0, 0.35))
                    push(p, xform(bm, org[0], org[1], org[2] + s), (0.30, 0.65, 1.0))
                    d = 1.4
                    for a_o, b_o in (
                        ((-d, 0, 0), (0, d, 0)), ((0, d, 0), (d, 0, 0)), ((d, 0, 0), (0, -d, 0)), ((0, -d, 0), (-d, 0, 0)),
                        ((-d, 0, 0), (0, 0, d)), ((d, 0, 0), (0, 0, d)), ((0, d, 0), (0, 0, d)), ((0, -d, 0), (0, 0, d)),
                        ((-d, 0, 0), (0, 0, -d)), ((d, 0, 0), (0, 0, -d)), ((0, d, 0), (0, 0, -d)), ((0, -d, 0), (0, 0, -d)),
                    ):
                        push((p[0] + a_o[0], p[1] + a_o[1], p[2] + a_o[2]), (p[0] + b_o[0], p[1] + b_o[1], p[2] + b_o[2]), (1.0, 0.85, 0.18))
                else:
                    s = 2.2
                    push((p[0] - s, p[1], p[2]), (p[0] + s, p[1], p[2]), (1.0, 0.2, 0.9))
                    push((p[0], p[1] - s, p[2]), (p[0], p[1] + s, p[2]), (1.0, 0.2, 0.9))
                    push((p[0], p[1], p[2] - s), (p[0], p[1], p[2] + s), (1.0, 0.2, 0.9))
            # If previewing a brand-new attachment (selected_att_idx < 0)
            if self.selected_att_idx < 0 and self.preview_att_override is not None:
                b_i, org = self.preview_att_override
                bm = mats[min(max(0, b_i), len(mats) - 1)]
                p = xform(bm, org[0], org[1], org[2])
                s = 4.0
                push(p, xform(bm, org[0] + s, org[1], org[2]), (1.0, 0.25, 0.25))
                push(p, xform(bm, org[0], org[1] + s, org[2]), (0.25, 1.0, 0.35))
                push(p, xform(bm, org[0], org[1], org[2] + s), (0.30, 0.65, 1.0))

        if self.preview_decal_hit is not None:
            dp, dn = self.preview_decal_hit
            n = dn / max(1e-6, float(np.linalg.norm(dn)))
            ref = np.array([0.0, 0.0, 1.0], dtype=np.float32) if abs(n[2]) < 0.9 else np.array([1.0, 0.0, 0.0], dtype=np.float32)
            t1 = np.cross(ref, n)
            t1 /= max(1e-6, float(np.linalg.norm(t1)))
            t2 = np.cross(n, t1)
            r_sz = 1.15
            c_pt = dp + n * 0.15
            push(c_pt - t1 * r_sz, c_pt + t1 * r_sz, (1.0, 0.84, 0.18))
            push(c_pt - t2 * r_sz, c_pt + t2 * r_sz, (1.0, 0.84, 0.18))
            push(c_pt, c_pt + n * 2.0, (0.25, 0.92, 1.0))

        if self.show_normal_lines:
            for dm in slot.draw_meshes:
                sp = dm["skinned_pos"]
                sn = dm["skinned_norm"]
                step = max(1, len(sp) // 900)
                for k in range(0, len(sp), step):
                    p = sp[k]
                    n = sn[k] * 1.4
                    push(p, p + n, (0.35, 0.72, 1.0))

        if not lines:
            return
        arr = np.asarray(lines, dtype=np.float32)
        GL.glDisable(GL.GL_DEPTH_TEST)
        self._draw_colored_lines(arr, mvp, 0.95, is_static_grid=False)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _draw_hud_crosshair_and_guides(self, w: int, h: int) -> None:
        """Draw authentic CS 1.6 green crosshair & optional 4:3 / 16:9 safe-frame guide in NDC (all 3 GL tiers)."""
        lines: list[float] = []
        aspect = float(w) / float(max(1, h))

        def push2d(x0: float, y0: float, x1: float, y1: float, c: tuple[float, float, float]) -> None:
            lines.extend([x0, y0, 0.0, c[0], c[1], c[2], x1, y1, 0.0, c[0], c[1], c[2]])

        if self.show_cs16_crosshair:
            gap_y = 0.022
            arm_y = 0.055
            gap_x = gap_y / max(0.3, aspect)
            arm_x = arm_y / max(0.3, aspect)
            col = (0.18, 1.0, 0.25)
            push2d(-arm_x, 0.0, -gap_x, 0.0, col)
            push2d(gap_x, 0.0, arm_x, 0.0, col)
            push2d(0.0, -arm_y, 0.0, -gap_y, col)
            push2d(0.0, gap_y, 0.0, arm_y, col)

        if self.fpv_aspect_guide in ("4:3", "16:9"):
            target_asp = (4.0 / 3.0) if self.fpv_aspect_guide == "4:3" else (16.0 / 9.0)
            if aspect > target_asp:
                rx = target_asp / aspect
                ry = 0.98
            else:
                rx = 0.98
                ry = aspect / target_asp
            gc = (0.95, 0.78, 0.25)
            push2d(-rx, -ry, rx, -ry, gc)
            push2d(rx, -ry, rx, ry, gc)
            push2d(rx, ry, -rx, ry, gc)
            push2d(-rx, ry, -rx, -ry, gc)

        if not lines:
            return
        arr = np.asarray(lines, dtype=np.float32)
        GL.glDisable(GL.GL_DEPTH_TEST)
        self._draw_colored_lines(arr, np.eye(4, dtype=np.float32), 0.92, is_static_grid=False)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _draw_ref_hitbox_overlay(self, mvp: np.ndarray) -> None:
        """Draw Steam CS 1.6 Fair-Play reference hitboxes (Gold = Head, Cyan = Body) across all 3 GL tiers."""
        if not self.ref_hitbox_boxes:
            return
        edges = ((0, 1), (1, 3), (3, 2), (2, 0), (4, 5), (5, 7), (7, 6), (6, 4), (0, 4), (1, 5), (2, 6), (3, 7))
        lines: list[float] = []
        for box in self.ref_hitbox_boxes:
            cs = box.get("corners")
            if not cs or len(cs) != 8:
                continue
            grp = int(box.get("group", 0))
            col = (1.0, 0.90, 0.15) if grp == 1 else (0.15, 0.95, 1.0)
            for a, b_i in edges:
                p0, p1 = cs[a], cs[b_i]
                lines.extend([
                    float(p0[0]), float(p0[1]), float(p0[2]), col[0], col[1], col[2],
                    float(p1[0]), float(p1[1]), float(p1[2]), col[0], col[1], col[2],
                ])
        if not lines:
            return
        arr = np.asarray(lines, dtype=np.float32)
        GL.glDisable(GL.GL_DEPTH_TEST)
        self._draw_colored_lines(arr, mvp, 0.88, is_static_grid=False)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def paintGL(self) -> None:
        if not self._gl_ready:
            return
        _drain_gl_errors()
        try:
            w = max(1, int(self.width() * self.devicePixelRatioF()))
            h = max(1, int(self.height() * self.devicePixelRatioF()))
            GL.glViewport(0, 0, w, h)
            GL.glClearColor(*self.bg_color)
            GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
            GL.glEnable(GL.GL_DEPTH_TEST)
            GL.glEnable(GL.GL_BLEND)
            GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)

            proj, view, eye = self._compute_camera(w / float(h))
            self._last_proj = proj
            self._last_view = view

            if self.show_grid and not self.first_person_mode and self._grid_arr is not None:
                grid_z = 0.0
                ref_slot = self.mannequin_slot if (self.mannequin_active and self.mannequin_slot is not None) else self.primary
                if ref_slot is not None and ref_slot.bounds[2] < -4.0:
                    grid_z = float(ref_slot.bounds[2])
                grid_mat = _mat4_trs(0.0, 0.0, grid_z, 0, 0, 0, 1, 1, 1)
                self._draw_colored_lines(self._grid_arr, proj @ view @ grid_mat, 0.85, is_static_grid=True)

            if self.mannequin_active and self.mannequin_slot is not None:
                # Draw live player mannequin, then attach primary model directly onto the selected player bone!
                self._draw_slot(self.mannequin_slot, proj, view, eye, apply_preview_tr=False)
                if self.primary is not None:
                    bmats = self.mannequin_slot.bone_mats
                    bidx = min(max(0, self.mannequin_bone_idx), len(bmats) - 1)
                    bone4 = np.eye(4, dtype=np.float32)
                    bone4[:3, :4] = bmats[bidx]
                    tx, ty, tz, rx, ry, rz, sc = self.mannequin_transform
                    acc_mat = bone4 @ _mat4_trs(tx, ty, tz, rx, ry, rz, sc, sc, sc)
                    self._draw_slot(self.primary, proj, view, eye, apply_preview_tr=False, override_model_mat=acc_mat)
            else:
                if self.primary is not None:
                    self._draw_slot(self.primary, proj, view, eye, apply_preview_tr=True)
                    if self._overlay_preview_chunks:
                        self._draw_overlay_preview_meshes(proj, view, eye)
                    if self.kitbash_slot is not None:
                        bmats = self.primary.bone_mats
                        if len(bmats) > 0:
                            bidx = min(max(0, self.kitbash_bone_idx), len(bmats) - 1)
                            bone4 = np.eye(4, dtype=np.float32)
                            bone4[:3, :4] = bmats[bidx]
                            tx, ty, tz, rx, ry, rz, sc = self.kitbash_transform
                            kb_mat = bone4 @ _mat4_trs(tx, ty, tz, rx, ry, rz, sc, sc, sc)
                            self._draw_slot(self.kitbash_slot, proj, view, eye, apply_preview_tr=False, override_model_mat=kb_mat)
                for cs in self.compare_slots:
                    self._draw_slot(cs, proj, view, eye, apply_preview_tr=False)

            if self.ref_hitbox_boxes:
                self._draw_ref_hitbox_overlay(proj @ view)

            if self._sprite_overlay is not None or self._pending_del_tex_ids:
                self._draw_sprite_overlay(proj, view, eye)

            if self.show_cs16_crosshair or self.fpv_aspect_guide != "off":
                self._draw_hud_crosshair_and_guides(w, h)
        except Exception as exc:
            _drain_gl_errors()
            # Never crash the app with a modal paintGL exception loop — auto-degrade to fixed_gl11
            if self._renderer_mode != "fixed_gl11":
                self._gl_init_error = f"Runtime {self._renderer_mode} -> fixed_gl11: {exc}"
                self._renderer_mode = "fixed_gl11"
                self._mesh_prog = 0
                self._line_prog = 0
                if "[fixed_gl11]" not in self.gpu_renderer_name:
                    self.gpu_renderer_name = f"{self.gpu_renderer_name} [fixed_gl11]"
                self.update()
            else:
                self._gl_init_error = f"paintGL error: {exc}"

    # ------------------------------------------------------------------
    # Exact 3D Raycast Picking (for Click-Select, 3D Painting, & 3D Text/Logo Stamp)
    # ------------------------------------------------------------------

    def get_camera_basis(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Return (eye, cam_right, cam_up) in GoldSrc world coordinates for camera-aligned 3D decal projection."""
        aspect = max(0.2, float(self.width()) / float(max(1, self.height())))
        _proj, view, eye = self._compute_camera(aspect)
        cam_right = view[0, :3].astype(np.float32)
        cam_up = view[1, :3].astype(np.float32)
        cam_right /= max(1e-6, float(np.linalg.norm(cam_right)))
        cam_up /= max(1e-6, float(np.linalg.norm(cam_up)))
        return eye.astype(np.float32), cam_right, cam_up

    def get_visible_projection_meshes(self) -> list[dict[str, Any]]:
        """Collect skinned world-space triangles + UVs + texture sizes for live 3D surface decal projection."""
        if self.primary is None or not self.primary.draw_meshes:
            return []
        mdl = self.primary.mdl
        out: list[dict[str, Any]] = []
        for dm in self.primary.draw_meshes:
            mesh = dm["mesh"]
            tidx = mdl.resolve_texture_index(mesh.skinref, self.primary.selected_skin)
            if not (0 <= tidx < len(mdl.textures)):
                continue
            tex = mdl.textures[tidx]
            out.append({
                "skinned_pos": dm["skinned_pos"],
                "skinned_norm": dm["skinned_norm"],
                "uvs": mesh.uvs,
                "tex_idx": tidx,
                "tex_w": tex.width,
                "tex_h": tex.height,
                "tex_name": tex.name,
                "vert_bones": mesh.vert_bones,
                "bodypart_idx": dm["bp_idx"],
                "submodel_idx": dm["sm_idx"],
            })
        return out

    def pick_hitbox_at(self, mx: float, my: float) -> int:
        """Ray-OBB intersection against all active model hitboxes in world space; returns closest hitbox index or -1."""
        if self.primary is None or not self.primary.mdl.hitboxes or self.primary.bone_mats is None:
            return -1
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        ndc_x = (2.0 * mx / w) - 1.0
        ndc_y = 1.0 - (2.0 * my / h)
        try:
            inv_vp = np.linalg.inv(self._last_proj @ self._last_view)
        except np.linalg.LinAlgError:
            return -1
        p_near = inv_vp @ np.array([ndc_x, ndc_y, -1.0, 1.0], dtype=np.float32)
        p_far = inv_vp @ np.array([ndc_x, ndc_y, 1.0, 1.0], dtype=np.float32)
        p_near = p_near[:3] / max(1e-6, float(p_near[3]))
        p_far = p_far[:3] / max(1e-6, float(p_far[3]))
        ray_dir = p_far - p_near
        rlen = float(np.linalg.norm(ray_dir))
        if rlen < 1e-6:
            return -1
        ray_dir = ray_dir / rlen

        mats = self.primary.bone_mats
        best_idx = -1
        best_t = 1e9
        for hb in self.primary.mdl.hitboxes:
            bm = mats[min(max(0, hb.bone), len(mats) - 1)]
            R = bm[:, :3].astype(np.float64)
            t_vec = bm[:, 3].astype(np.float64)
            ro = R.T @ (p_near.astype(np.float64) - t_vec)
            rd = R.T @ ray_dir.astype(np.float64)
            bmin = np.asarray(hb.bbmin, dtype=np.float64)
            bmax = np.asarray(hb.bbmax, dtype=np.float64)
            tmin, tmax = -1e9, 1e9
            hit = True
            for k in range(3):
                if abs(rd[k]) < 1e-8:
                    if ro[k] < bmin[k] or ro[k] > bmax[k]:
                        hit = False
                        break
                else:
                    t1 = (bmin[k] - ro[k]) / rd[k]
                    t2 = (bmax[k] - ro[k]) / rd[k]
                    if t1 > t2:
                        t1, t2 = t2, t1
                    tmin = max(tmin, t1)
                    tmax = min(tmax, t2)
                    if tmin > tmax:
                        hit = False
                        break
            if hit and tmax > 0.0:
                t_hit = tmin if tmin > 0.0 else tmax
                if t_hit < best_t:
                    best_t = t_hit
                    best_idx = hb.index
        return best_idx

    def pick_surface_at(self, mx: float, my: float) -> RayHit | None:
        if self.primary is None or not self.primary.draw_meshes:
            return None
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        ndc_x = (2.0 * mx / w) - 1.0
        ndc_y = 1.0 - (2.0 * my / h)

        try:
            inv_vp = np.linalg.inv(self._last_proj @ self._last_view)
        except np.linalg.LinAlgError:
            return None
        p_near = inv_vp @ np.array([ndc_x, ndc_y, -1.0, 1.0], dtype=np.float32)
        p_far = inv_vp @ np.array([ndc_x, ndc_y, 1.0, 1.0], dtype=np.float32)
        p_near = p_near[:3] / max(1e-6, p_near[3])
        p_far = p_far[:3] / max(1e-6, p_far[3])
        ray_dir = p_far - p_near
        ray_len = float(np.linalg.norm(ray_dir))
        if ray_len < 1e-6:
            return None
        ray_dir = ray_dir / ray_len

        best: RayHit | None = None
        best_t = 1e9

        for dm in self.primary.draw_meshes:
            sp = dm["skinned_pos"]
            if len(sp) < 3:
                continue
            tris = sp.reshape(-1, 3, 3)
            v0 = tris[:, 0]
            e1 = tris[:, 1] - v0
            e2 = tris[:, 2] - v0

            # Vectorized Moller-Trumbore ray-triangle intersection
            h_vec = np.cross(ray_dir[None, :], e2)
            a = np.einsum("ij,ij->i", e1, h_vec)
            valid = np.abs(a) > 1e-6
            if not np.any(valid):
                continue
            f = np.where(valid, 1.0 / np.where(valid, a, 1.0), 0.0)
            s = p_near[None, :] - v0
            u = f * np.einsum("ij,ij->i", s, h_vec)
            valid &= (u >= 0.0) & (u <= 1.0)
            if not np.any(valid):
                continue
            q = np.cross(s, e1)
            v = f * np.einsum("ij,j->i", q, ray_dir)
            valid &= (v >= 0.0) & ((u + v) <= 1.0)
            if not np.any(valid):
                continue
            t = f * np.einsum("ij,ij->i", e2, q)
            valid &= (t > 0.01) & (t < best_t)
            idxs = np.where(valid)[0]
            if len(idxs) == 0:
                continue

            min_i = int(idxs[np.argmin(t[idxs])])
            hit_t = float(t[min_i])
            best_t = hit_t
            bu = float(u[min_i])
            bv = float(v[min_i])
            bw = 1.0 - bu - bv

            mesh = dm["mesh"]
            uvs = mesh.uvs.reshape(-1, 3, 2)[min_i]
            uv_hit = bw * uvs[0] + bu * uvs[1] + bv * uvs[2]
            norms = dm["skinned_norm"].reshape(-1, 3, 3)[min_i]
            n_hit = bw * norms[0] + bu * norms[1] + bv * norms[2]
            nl = float(np.linalg.norm(n_hit))
            n_hit = n_hit / nl if nl > 1e-6 else np.array([0.0, 0.0, 1.0], dtype=np.float32)

            tex_idx = self.primary.mdl.resolve_texture_index(mesh.skinref, self.primary.selected_skin)
            tri_bones = mesh.vert_bones.reshape(-1, 3)[min_i]
            dom_corner = int(np.argmax([bw, bu, bv]))
            hit_bone = int(tri_bones[dom_corner])
            best = RayHit(
                bodypart_idx=dm["bp_idx"],
                submodel_idx=dm["sm_idx"],
                mesh_idx=dm["mesh_idx"],
                tex_idx=tex_idx,
                tri_idx=min_i,
                distance=hit_t,
                world_pos=p_near + ray_dir * hit_t,
                world_norm=n_hit,
                uv=(float(uv_hit[0]), float(uv_hit[1])),
                bone_idx=hit_bone,
            )
        return best

    # ------------------------------------------------------------------
    # Snapshot & 360 Turntable Frame Capture (Render Studio Section 21)
    # ------------------------------------------------------------------

    def capture_rgba_pil(
        self,
        transparent_bg: bool = False,
        hide_grid: bool = True,
        hide_hud_overlays: bool = True,
    ) -> Image.Image:
        old_bg = self.bg_color
        old_grid = self.show_grid
        old_xhair = self.show_cs16_crosshair
        old_guide = self.fpv_aspect_guide
        old_ref_hb = self.ref_hitbox_boxes
        old_spr_ov = self._sprite_overlay
        try:
            if transparent_bg:
                self.bg_color = (0.0, 0.0, 0.0, 0.0)
            if hide_grid:
                self.show_grid = False
            if hide_hud_overlays:
                self.show_cs16_crosshair = False
                self.fpv_aspect_guide = "off"
                self.ref_hitbox_boxes = []
                self._sprite_overlay = None
            self.repaint()
            qimg: QImage = self.grabFramebuffer().convertToFormat(QImage.Format.Format_RGBA8888)
            w, h = qimg.width(), qimg.height()
            ptr = qimg.constBits() if (not qimg.isNull() and w > 0 and h > 0) else None
            if ptr is None:
                # Headless/offscreen fallback when OpenGL framebuffer is unavailable
                if self.primary is not None:
                    from sparta_studio.core.v36_headless_render import render_mdl_headless_image
                    fw, fh = max(128, self.width() or 512), max(128, self.height() or 512)
                    rgb_im, _ = render_mdl_headless_image(
                        self.primary.mdl,
                        width=fw,
                        height=fh,
                        yaw_deg=math.degrees(self.cam_yaw),
                        pitch_deg=math.degrees(self.cam_pitch),
                        sequence=self.primary.selected_seq,
                        frame=int(self.primary.anim_frame),
                        body_selection=list(self.primary.selected_body),
                        sync_linked_bodyparts=False,
                        skin_family=self.primary.selected_skin,
                        bg_hex="#01fe02" if transparent_bg else None,
                        hud_label=False,
                    )
                    rgba_im = rgb_im.convert("RGBA")
                    if transparent_bg:
                        arr_fb = np.asarray(rgba_im, dtype=np.uint8).copy()
                        rh = arr_fb.shape[0]
                        grad = np.linspace(1.12, 0.84, rh, dtype=np.float32)[:, None]
                        bg_row = np.clip(np.array([[1.0, 254.0, 2.0]], dtype=np.float32) * grad, 0.0, 255.0).astype(np.int16)
                        diff = np.abs(arr_fb[:, :, :3].astype(np.int16) - bg_row[:, None, :]).max(axis=2)
                        arr_fb[diff <= 6, 3] = 0
                        return Image.fromarray(arr_fb, mode="RGBA")
                    return rgba_im
                return Image.new("RGBA", (max(1, self.width()), max(1, self.height())), (0, 0, 0, 0))
            bpl = qimg.bytesPerLine()
            if bpl == w * 4:
                arr = np.frombuffer(ptr, dtype=np.uint8, count=w * h * 4).reshape((h, w, 4)).copy()
            else:
                raw = np.frombuffer(ptr, dtype=np.uint8, count=bpl * h).reshape((h, bpl))
                arr = raw[:, : w * 4].reshape((h, w, 4)).copy()
            return Image.fromarray(arr, mode="RGBA")
        finally:
            self.bg_color = old_bg
            self.show_grid = old_grid
            self.show_cs16_crosshair = old_xhair
            self.fpv_aspect_guide = old_guide
            self.ref_hitbox_boxes = old_ref_hb
            self._sprite_overlay = old_spr_ov
            self.update()

    def capture_360_turntable_rgba(
        self,
        num_frames: int = 12,
        pitch_deg: float = 15.0,
        target_w: int = 128,
        target_h: int = 128,
        auto_crop: bool = True,
        single_angle: bool = False,
        progress=None,
    ) -> list[Image.Image]:
        """
        v2.0.0 Feature 2: Render the currently loaded 3D model into crisp transparent RGBA sprite frames
        (1 frame or full 360° turntable) using exact Dual-Background Alpha Matting (black + white pass).
        Works identically across HW OpenGL 3.3, GLSL 120, and Windows 7 Software OpenGL 1.1 with ZERO
        chroma-key bleed even on pure black or pure white models!
        """
        from sparta_studio.core.v19_sprite_studio import autocrop_sprite_frames, fit_image_to_sprite_canvas

        if self.primary is None:
            raise ValueError("Сначала откройте 3D-модель (.mdl / .glb / .obj) в главном окне!")

        n = 1 if single_angle else max(2, min(32, int(num_frames)))
        old_state = (
            self.bg_color, self.show_grid, self.show_bones, self.show_hitboxes, self.show_attachments,
            self.show_cs16_crosshair, self.fpv_aspect_guide, self.ref_hitbox_boxes,
            self.preview_decal_hit, self._sprite_overlay, self.auto_rotate, self.anim_playing,
            self.first_person_mode, self.free_cam_mode, self.cam_yaw, self.cam_pitch,
            self.cam_dist, self.cam_target.copy(),
        )
        raw_frames: list[Image.Image] = []
        try:
            self.show_grid = False
            self.show_bones = False
            self.show_hitboxes = False
            self.show_attachments = False
            self.show_cs16_crosshair = False
            self.fpv_aspect_guide = "off"
            self.ref_hitbox_boxes = []
            self.preview_decal_hit = None
            self._sprite_overlay = None
            self.auto_rotate = False
            self.anim_playing = False
            self.first_person_mode = False
            self.free_cam_mode = False

            if not single_angle:
                self.fit_to_model()
                self.cam_dist *= 1.08
                self.cam_pitch = math.radians(max(-75.0, min(75.0, float(pitch_deg))))
            start_yaw = float(self.cam_yaw)

            def _grab_rgb_f32() -> np.ndarray:
                self.repaint()
                qimg: QImage = self.grabFramebuffer().convertToFormat(QImage.Format.Format_RGBA8888)
                w, h = qimg.width(), qimg.height()
                ptr = qimg.constBits()
                arr = np.frombuffer(ptr, dtype=np.uint8, count=w * h * 4).reshape((h, w, 4)).copy()
                return arr[..., :3].astype(np.float32)

            for i in range(n):
                if progress is not None:
                    progress(i, n)
                if not single_angle:
                    self.cam_yaw = start_yaw + (2.0 * math.pi * i) / float(n)
                # Dual-background matting: exact alpha = 1 - (I_white - I_black) / 255
                self.bg_color = (0.0, 0.0, 0.0, 1.0)
                ib = _grab_rgb_f32()
                self.bg_color = (1.0, 1.0, 1.0, 1.0)
                iw = _grab_rgb_f32()
                diff = np.mean(np.maximum(0.0, iw - ib), axis=2)
                alpha = np.clip(255.0 - diff, 0.0, 255.0)
                a_norm = np.maximum(alpha / 255.0, 1e-4)[..., None]
                rgb = np.clip(ib / a_norm, 0.0, 255.0)
                rgb[alpha < 8.0] = 0.0
                alpha[alpha < 8.0] = 0.0
                rgba = np.concatenate([np.round(rgb).astype(np.uint8), np.round(alpha).astype(np.uint8)[..., None]], axis=2)
                raw_frames.append(Image.fromarray(rgba, mode="RGBA"))
        finally:
            (
                self.bg_color, self.show_grid, self.show_bones, self.show_hitboxes, self.show_attachments,
                self.show_cs16_crosshair, self.fpv_aspect_guide, self.ref_hitbox_boxes,
                self.preview_decal_hit, self._sprite_overlay, self.auto_rotate, self.anim_playing,
                self.first_person_mode, self.free_cam_mode, self.cam_yaw, self.cam_pitch,
                self.cam_dist, self.cam_target,
            ) = old_state
            self.update()

        if auto_crop and raw_frames:
            raw_frames = autocrop_sprite_frames(raw_frames, padding_px=4, alpha_thresh=14, uniform_union=True)
        return [
            fit_image_to_sprite_canvas(im, target_w, target_h, fit_mode="contain", bg_rgba=(0, 0, 0, 0))
            for im in raw_frames
        ]

    # ------------------------------------------------------------------
    # Timer & User Controls
    # ------------------------------------------------------------------

    def _on_tick(self) -> None:
        now = time.perf_counter()
        dt = min(0.1, now - self._last_tick)
        self._last_tick = now

        # Free camera WASD movement
        if self.free_cam_mode and self._keys_down:
            speed = 45.0 * dt
            cp = math.cos(self.cam_pitch)
            fwd = np.array([cp * math.cos(self.cam_yaw), cp * math.sin(self.cam_yaw), math.sin(self.cam_pitch)], dtype=np.float32)
            right = np.array([-math.sin(self.cam_yaw), math.cos(self.cam_yaw), 0.0], dtype=np.float32)
            if Qt.Key.Key_W in self._keys_down: self.free_cam_pos += fwd * speed
            if Qt.Key.Key_S in self._keys_down: self.free_cam_pos -= fwd * speed
            if Qt.Key.Key_D in self._keys_down: self.free_cam_pos += right * speed
            if Qt.Key.Key_A in self._keys_down: self.free_cam_pos -= right * speed
            if Qt.Key.Key_E in self._keys_down: self.free_cam_pos[2] += speed
            if Qt.Key.Key_Q in self._keys_down: self.free_cam_pos[2] -= speed

        if self.auto_rotate and not self.first_person_mode:
            self.cam_yaw += dt * 0.65

        if self.primary and self.anim_playing and self.primary.mdl.sequences:
            seq = self.primary.mdl.sequences[min(self.primary.selected_seq, len(self.primary.mdl.sequences) - 1)]
            if seq.frames is not None and len(seq.frames) > 1:
                eff_fps = seq.fps * (len(seq.frames) / float(max(1, seq.numframes)))
                if not math.isfinite(eff_fps) or eff_fps <= 0:
                    eff_fps = 30.0
                nxt_f = (self.primary.anim_frame + dt * eff_fps * self.anim_speed) % len(seq.frames)
                self.primary.anim_frame = nxt_f if math.isfinite(nxt_f) else 0.0
                for cs in self.compare_slots:
                    cs.anim_frame = self.primary.anim_frame
                # Emit integer frame transitions for synchronized WAV event playback
                scale_f = seq.numframes / float(max(1, len(seq.frames)))
                ev_frame = int(self.primary.anim_frame * scale_f) % max(1, seq.numframes)
                key_f = (self.primary.selected_seq, ev_frame)
                if key_f != self._last_emitted_frame:
                    self._last_emitted_frame = key_f
                    self.animFrameTriggered.emit(key_f[0], key_f[1])

        if self.mannequin_active and self.mannequin_slot and self.anim_playing and self.mannequin_slot.mdl.sequences:
            mseq = self.mannequin_slot.mdl.sequences[min(self.mannequin_slot.selected_seq, len(self.mannequin_slot.mdl.sequences) - 1)]
            if mseq.frames is not None and len(mseq.frames) > 1:
                m_fps = mseq.fps * (len(mseq.frames) / float(max(1, mseq.numframes)))
                if not math.isfinite(m_fps) or m_fps <= 0:
                    m_fps = 30.0
                self.mannequin_slot.anim_frame = (self.mannequin_slot.anim_frame + dt * m_fps * self.anim_speed) % len(mseq.frames)

        self._fps_frames += 1
        if now - self._fps_t0 >= 0.45:
            self._fps_val = int(round(self._fps_frames / (now - self._fps_t0)))
            self._fps_frames = 0
            self._fps_t0 = now
            active_tris = sum(dm["mesh"].numtris for dm in (self.primary.draw_meshes if self.primary else []))
            seq_len = 1
            cur_f = 0
            if self.primary and self.primary.mdl.sequences:
                seq = self.primary.mdl.sequences[min(self.primary.selected_seq, len(self.primary.mdl.sequences) - 1)]
                seq_len = len(seq.frames) if seq.frames is not None else 1
                cur_f = int(self.primary.anim_frame) % max(1, seq_len)
            self.statsUpdated.emit({
                "fps": self._fps_val,
                "active_tris": active_tris,
                "frame": cur_f,
                "total_frames": seq_len,
                "gpu": self.gpu_renderer_name,
            })

        if self.primary or self.compare_slots or self.auto_rotate or self._keys_down or self._sprite_overlay:
            self.update()

    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.setFocus()
        pos = qt_event_pos(e)
        self._last_pos = (pos.x(), pos.y())

        if e.button() == Qt.MouseButton.LeftButton:
            if self.show_hitboxes and (
                (e.modifiers() & Qt.KeyboardModifier.ControlModifier)
                or self.interaction_mode == "pick"
            ):
                hb_i = self.pick_hitbox_at(pos.x(), pos.y())
                if hb_i >= 0:
                    self.selected_hitbox_idx = hb_i
                    self.preview_hitbox_override = None
                    self.hitboxPicked.emit(hb_i)
                    self.update()
                    return
            if self.interaction_mode == "paint":
                hit = self.pick_surface_at(pos.x(), pos.y())
                if hit:
                    if e.modifiers() & Qt.KeyboardModifier.AltModifier:
                        self.cloneSourcePicked.emit(hit)
                        return
                    self._dragging = True
                    self._drag_kind = "paint"
                    self.paintStrokeAt.emit(hit, True)
                    return
            elif self.interaction_mode == "overlay_paint":
                hit = self.pick_surface_at(pos.x(), pos.y())
                if hit:
                    self._dragging = True
                    self._drag_kind = "overlay_paint"
                    self.overlayStrokeAt.emit(hit, True)
                    return
            elif self.interaction_mode == "overlay_pick_color":
                hit = self.pick_surface_at(pos.x(), pos.y())
                if hit:
                    self.overlayColorPicked.emit(hit)
                    return
            elif self.interaction_mode == "place_decal":
                hit = self.pick_surface_at(pos.x(), pos.y())
                if hit:
                    self._dragging = True
                    self._drag_kind = "place_decal"
                    self.preview_decal_hit = (hit.world_pos.copy(), hit.world_norm.copy())
                    self.surfacePicked.emit(hit)
                    self.update()
                    return
            elif self.interaction_mode in ("pick", "place_att"):
                hit = self.pick_surface_at(pos.x(), pos.y())
                if hit:
                    if self.primary:
                        for i, dm in enumerate(self.primary.draw_meshes):
                            if dm["bp_idx"] == hit.bodypart_idx and dm["mesh_idx"] == hit.mesh_idx:
                                self.primary.highlight_mesh_idx = i
                                break
                    self.surfacePicked.emit(hit)
                    self.update()
                    return

        self._dragging = True
        if e.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton) or (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self._drag_kind = "pan"
        else:
            self._drag_kind = "orbit"
            if self.first_person_mode:
                self.first_person_mode = False

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if not self._dragging:
            return
        pos = qt_event_pos(e)
        dx = pos.x() - self._last_pos[0]
        dy = pos.y() - self._last_pos[1]
        self._last_pos = (pos.x(), pos.y())

        if self._drag_kind == "paint":
            hit = self.pick_surface_at(pos.x(), pos.y())
            if hit:
                self.paintStrokeAt.emit(hit, False)
            return

        if self._drag_kind == "overlay_paint":
            hit = self.pick_surface_at(pos.x(), pos.y())
            if hit:
                self.overlayStrokeAt.emit(hit, False)
            return

        if self._drag_kind == "place_decal":
            hit = self.pick_surface_at(pos.x(), pos.y())
            if hit:
                self.preview_decal_hit = (hit.world_pos.copy(), hit.world_norm.copy())
                self.decalDragAt.emit(hit)
                self.update()
            return

        if self._drag_kind == "orbit":
            self.cam_yaw -= dx * 0.008
            self.cam_pitch = max(-1.53, min(1.53, self.cam_pitch + dy * 0.008))
        else:
            scale = self.cam_dist * 0.0017
            right = np.array([-math.sin(self.cam_yaw), math.cos(self.cam_yaw), 0.0], dtype=np.float32)
            self.cam_target -= right * (dx * scale)
            self.cam_target[2] += dy * scale
        self.update()

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self._dragging = False

    def wheelEvent(self, e: QWheelEvent) -> None:
        if self.first_person_mode:
            self.first_person_mode = False
        delta = e.angleDelta().y()
        factor = 0.88 if delta > 0 else 1.13
        self.cam_dist = max(2.0, min(800.0, self.cam_dist * factor))
        self.update()

    def keyPressEvent(self, e: QKeyEvent) -> None:
        self._keys_down.add(e.key())
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e: QKeyEvent) -> None:
        self._keys_down.discard(e.key())
        super().keyReleaseEvent(e)
