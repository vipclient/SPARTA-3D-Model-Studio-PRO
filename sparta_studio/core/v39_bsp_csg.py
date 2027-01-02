"""v3.9.0 GoldSrc BSP v30 Binary Space Partition (CSG, Clipnodes, MDL Colliders & Model Merger).

Implements exact GoldSrc BSP v30 (Half-Life SDK bspfile.h / pm_hull.c / gl_rsurf.c) operations:
  1. Clipnode & Node CSG Editor (`edit_bsp_clipnodes`):
     - Carve walkable passages through solid walls / invisible clip barriers (CSG Difference)
     - Add solid invisible clip blockers with exact Minkowski hull expansion (CSG Union)
     - Verify walkability & traces with exact GoldSrc `PM_HullPointContents` & `PM_RecursiveHullCheck`
     - Render 2D Hull cross-section maps (Solid / Empty / Water / Sky) at any Z height
  2. MDL -> BSP Hull 0/1/2/3 Node & Clipnode Recovery (`build_mdl_bsp_collider`, `rebuild_submodel_bsp_hulls`):
     - Reconstruct convex / multi-bodypart convex-hull colliders from GoldSrc `.mdl` meshes
     - Exact axial bevel planes (`AddBrushBevels`) + GoldSrc Hull 1/2/3 Minkowski sum expansion
     - Bake directly into `worldspawn` (*0), spawn a new `*N` `func_wall`, or repair existing `*N` hulls
  3. Exact BSP Model Merger (`merge_bsp_models`, `merge_external_bsp_model`):
     - Merge two submodels `*A + *B -> *A` (exact Hull 0 + Hull 1/2/3 CSG union + contiguous faces)
     - Merge a submodel `*N` (or model from another `.bsp`) directly into `worldspawn` (`*0`)
       with exact Hull 1/2/3 CSG union, Hull 0 node/leaf insertion, `LUMP_MARKSURFACES` update,
       contiguous `leafs[1..visleafs]` preservation, and full RLE `LUMP_VISIBILITY` (PVS) repacking!
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from sparta_studio.app_info import atomic_write_bytes
from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.v38_anim_core import bind_pose, decode_poses, world_matrices
from sparta_studio.core.v34_bsp_advanced import (
    _ent_get,
    _ent_set,
    parse_bsp_entities,
    serialize_bsp_entities,
)

# ---------------------------------------------------------------------------
# GoldSrc BSP v30 Constants & Engine Hard Limits (Half-Life SDK bspfile.h)
# ---------------------------------------------------------------------------

BSP_VERSION_GOLDSRC = 30
NUM_LUMPS = 15

LUMP_ENTITIES = 0
LUMP_PLANES = 1
LUMP_TEXTURES = 2
LUMP_VERTEXES = 3
LUMP_VISIBILITY = 4
LUMP_NODES = 5
LUMP_TEXINFO = 6
LUMP_FACES = 7
LUMP_LIGHTING = 8
LUMP_CLIPNODES = 9
LUMP_LEAVES = 10
LUMP_MARKSURFACES = 11
LUMP_EDGES = 12
LUMP_SURFEDGES = 13
LUMP_MODELS = 14

CONTENTS_EMPTY = -1
CONTENTS_SOLID = -2
CONTENTS_WATER = -3
CONTENTS_SLIME = -4
CONTENTS_LAVA = -5
CONTENTS_SKY = -6
CONTENTS_ORIGIN = -7
CONTENTS_CLIP = -8

PLANE_X = 0
PLANE_Y = 1
PLANE_Z = 2
PLANE_ANYX = 3
PLANE_ANYY = 4
PLANE_ANYZ = 5

# GoldSrc player/monster collision hulls (symmetric around origin):
# Hull 0: point trace / visibility (0, 0, 0)
# Hull 1: standing player  [-16, -16, -36] .. [+16, +16, +36]
# Hull 2: large hull       [-32, -32, -32] .. [+32, +32, +32]
# Hull 3: crouching player [-16, -16, -18] .. [+16, +16, +18]
HULL_HALF_EXTENTS: dict[int, tuple[float, float, float]] = {
    0: (0.0, 0.0, 0.0),
    1: (16.0, 16.0, 36.0),
    2: (32.0, 32.0, 32.0),
    3: (16.0, 16.0, 18.0),
}

# Hard GoldSrc engine ceilings
MAX_MAP_MODELS = 400
MAX_MAP_PLANES = 32767
MAX_MAP_NODES = 32767
MAX_MAP_CLIPNODES = 32767
MAX_MAP_LEAFS = 8192
MAX_MAP_VERTS = 65535
MAX_MAP_FACES = 65535
MAX_MAP_MARKSURFACES = 65535
MAX_MAP_EDGES = 256000
MAX_MAP_TEXINFO = 32767

_PLANE_NORM_EPS = 1e-5
_PLANE_DIST_EPS = 1e-3
_POLY_EPS = 1e-3
_WORLD_EXTENT = 16384.0


# ---------------------------------------------------------------------------
# Binary Data Structures
# ---------------------------------------------------------------------------

@dataclass
class BspPlane:
    nx: float
    ny: float
    nz: float
    dist: float
    ptype: int


@dataclass
class BspNode:
    planenum: int
    child0: int  # >=0 node idx, <0 leaf idx = -(child+1)
    child1: int
    mins: tuple[int, int, int]
    maxs: tuple[int, int, int]
    firstface: int
    numfaces: int


@dataclass
class BspClipNode:
    planenum: int
    child0: int  # >=0 clipnode idx, <0 CONTENTS_*
    child1: int


@dataclass
class BspLeaf:
    contents: int
    visofs: int
    mins: tuple[int, int, int]
    maxs: tuple[int, int, int]
    firstmarksurface: int
    nummarksurfaces: int
    ambient: tuple[int, int, int, int] = (0, 0, 0, 0)


@dataclass
class BspFace:
    planenum: int
    side: int
    firstedge: int
    numedges: int
    texinfo: int
    styles: tuple[int, int, int, int]
    lightofs: int


@dataclass
class BspTexInfo:
    s_vec: tuple[float, float, float]
    s_shift: float
    t_vec: tuple[float, float, float]
    t_shift: float
    miptex: int
    flags: int


@dataclass
class BspModel:
    mins: tuple[float, float, float]
    maxs: tuple[float, float, float]
    origin: tuple[float, float, float]
    headnode: list[int]  # 4 ints
    visleafs: int
    firstface: int
    numfaces: int


# ---------------------------------------------------------------------------
# Canonical Plane Math & PVS RLE Codec
# ---------------------------------------------------------------------------

def _classify_plane_type(nx: float, ny: float, nz: float) -> int:
    if abs(nx - 1.0) < _PLANE_NORM_EPS and abs(ny) < _PLANE_NORM_EPS and abs(nz) < _PLANE_NORM_EPS:
        return PLANE_X
    if abs(ny - 1.0) < _PLANE_NORM_EPS and abs(nx) < _PLANE_NORM_EPS and abs(nz) < _PLANE_NORM_EPS:
        return PLANE_Y
    if abs(nz - 1.0) < _PLANE_NORM_EPS and abs(nx) < _PLANE_NORM_EPS and abs(ny) < _PLANE_NORM_EPS:
        return PLANE_Z
    ax, ay, az = abs(nx), abs(ny), abs(nz)
    if ax >= ay and ax >= az:
        return PLANE_ANYX
    if ay >= ax and ay >= az:
        return PLANE_ANYY
    return PLANE_ANYZ


def canonicalize_plane(nx: float, ny: float, nz: float, dist: float) -> tuple[float, float, float, float, int, bool]:
    """Normalize and canonicalize a GoldSrc plane so axial planes ALWAYS have +1.0 normal.

    Returns (nx, ny, nz, dist, ptype, flipped). If flipped is True, front/back sides are swapped.
    """
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length < 1e-12:
        raise ValueError("Degenerate zero-length plane normal.")
    nx /= length
    ny /= length
    nz /= length
    dist /= length

    # Snap near-axial normals exactly (matches hlbsp SnapVector)
    if abs(abs(nx) - 1.0) < _PLANE_NORM_EPS and abs(ny) < _PLANE_NORM_EPS and abs(nz) < _PLANE_NORM_EPS:
        nx, ny, nz = (1.0 if nx > 0 else -1.0), 0.0, 0.0
    elif abs(abs(ny) - 1.0) < _PLANE_NORM_EPS and abs(nx) < _PLANE_NORM_EPS and abs(nz) < _PLANE_NORM_EPS:
        nx, ny, nz = 0.0, (1.0 if ny > 0 else -1.0), 0.0
    elif abs(abs(nz) - 1.0) < _PLANE_NORM_EPS and abs(nx) < _PLANE_NORM_EPS and abs(ny) < _PLANE_NORM_EPS:
        nx, ny, nz = 0.0, 0.0, (1.0 if nz > 0 else -1.0)

    # GoldSrc invariant: dominant normal component must be positive so PLANE_X/Y/Z fast-path works!
    ax, ay, az = abs(nx), abs(ny), abs(nz)
    flipped = False
    if ax >= ay and ax >= az:
        if nx < 0.0:
            flipped = True
    elif ay >= ax and ay >= az:
        if ny < 0.0:
            flipped = True
    else:
        if nz < 0.0:
            flipped = True

    if flipped:
        nx, ny, nz, dist = -nx, -ny, -nz, -dist

    # Avoid -0.0
    if abs(nx) < 1e-12:
        nx = 0.0
    if abs(ny) < 1e-12:
        ny = 0.0
    if abs(nz) < 1e-12:
        nz = 0.0
    if abs(dist) < 1e-12:
        dist = 0.0

    ptype = _classify_plane_type(nx, ny, nz)
    return nx, ny, nz, dist, ptype, flipped


def _clamp_i16(v: float) -> int:
    iv = int(round(v))
    if iv < -32768:
        return -32768
    if iv > 32767:
        return 32767
    return iv


def decompress_pvs_row(vis: bytes, visofs: int, num_visleafs: int) -> bytearray:
    """Exact GoldSrc Mod_DecompressVis RLE decoder for one leaf's PVS bitvector."""
    row_bytes = (num_visleafs + 7) // 8
    if row_bytes <= 0:
        return bytearray()
    if visofs < 0 or visofs >= len(vis):
        return bytearray([0xFF] * row_bytes)
    out = bytearray(row_bytes)
    src = visofs
    dst = 0
    vlen = len(vis)
    while dst < row_bytes and src < vlen:
        b = vis[src]
        src += 1
        if b != 0:
            out[dst] = b
            dst += 1
        else:
            if src >= vlen:
                break
            run = vis[src]
            src += 1
            dst += run  # out already zero-initialized
    return out


def compress_pvs_row(row: bytes | bytearray) -> bytes:
    """Exact GoldSrc CompressVis RLE encoder."""
    out = bytearray()
    i = 0
    n = len(row)
    while i < n:
        b = row[i]
        out.append(b)
        i += 1
        if b == 0:
            rep = 1
            while i < n and row[i] == 0 and rep < 255:
                rep += 1
                i += 1
            out.append(rep)
    return bytes(out)


# ---------------------------------------------------------------------------
# Full Mutable GoldSrc BSP v30 Document
# ---------------------------------------------------------------------------

class BspV30Document:
    """Lossless mutable representation of all 15 lumps of a GoldSrc BSP v30 file."""

    def __init__(self) -> None:
        self.source_path: Path | None = None
        self.entities_text: str = ""
        self.planes: list[BspPlane] = []
        self.textures_raw: bytes = b""
        self.verts: list[tuple[float, float, float]] = []
        self.vis: bytes = b""
        self.nodes: list[BspNode] = []
        self.texinfo: list[BspTexInfo] = []
        self.faces: list[BspFace] = []
        self.lighting: bytes = b""
        self.clipnodes: list[BspClipNode] = []
        self.leafs: list[BspLeaf] = []
        self.marksurfaces: list[int] = []
        self.edges: list[tuple[int, int]] = []
        self.surfedges: list[int] = []
        self.models: list[BspModel] = []
        self._plane_hash: dict[tuple[int, int, int, int, int], list[int]] = {}
        self._plane_hash_built = False

    @classmethod
    def from_file(cls, path: str | Path) -> "BspV30Document":
        p = Path(path).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"BSP файл не найден: {p}")
        doc = cls.from_bytes(p.read_bytes())
        doc.source_path = p
        return doc

    @classmethod
    def from_bytes(cls, data: bytes) -> "BspV30Document":
        if len(data) < 124:
            raise ValueError(f"Файл слишком мал для GoldSrc BSP ({len(data)} байт).")
        ver = struct.unpack_from("<i", data, 0)[0]
        if ver != BSP_VERSION_GOLDSRC:
            raise ValueError(f"Неподдерживаемая версия BSP: {ver} (нужен GoldSrc v30).")

        lumps = [struct.unpack_from("<2i", data, 4 + i * 8) for i in range(NUM_LUMPS)]

        def _slice(li: int) -> bytes:
            off, ln = lumps[li]
            if off < 0 or ln < 0:
                raise ValueError(f"Повреждённый заголовок lump {li}: отрицательные off={off}, len={ln}.")
            if ln == 0:
                return b""
            if off + ln > len(data):
                raise ValueError(f"Lump {li} выходит за пределы файла (off={off}, len={ln}, size={len(data)}).")
            return data[off : off + ln]

        doc = cls()
        ent_b = _slice(LUMP_ENTITIES)
        doc.entities_text = ent_b.rstrip(b"\x00").decode("latin-1", errors="replace")

        pb = _slice(LUMP_PLANES)
        doc.planes = [
            BspPlane(*struct.unpack_from("<4fi", pb, i * 20))
            for i in range(len(pb) // 20)
        ]

        doc.textures_raw = _slice(LUMP_TEXTURES)

        vb = _slice(LUMP_VERTEXES)
        doc.verts = [
            struct.unpack_from("<3f", vb, i * 12)
            for i in range(len(vb) // 12)
        ]

        doc.vis = _slice(LUMP_VISIBILITY)

        nb = _slice(LUMP_NODES)
        for i in range(len(nb) // 24):
            pnum, c0, c1, mn0, mn1, mn2, mx0, mx1, mx2, ff, nf = struct.unpack_from("<I2h3h3h2H", nb, i * 24)
            doc.nodes.append(BspNode(pnum, c0, c1, (mn0, mn1, mn2), (mx0, mx1, mx2), ff, nf))

        tib = _slice(LUMP_TEXINFO)
        for i in range(len(tib) // 40):
            s0, s1, s2, ss, t0, t1, t2, ts, mt, fl = struct.unpack_from("<8f2i", tib, i * 40)
            doc.texinfo.append(BspTexInfo((s0, s1, s2), ss, (t0, t1, t2), ts, mt, fl))

        fb = _slice(LUMP_FACES)
        for i in range(len(fb) // 20):
            pnum, side, fe, ne, ti, st0, st1, st2, st3, lo = struct.unpack_from("<Hhi2h4Bi", fb, i * 20)
            doc.faces.append(BspFace(pnum, side, fe, ne, ti, (st0, st1, st2, st3), lo))

        doc.lighting = _slice(LUMP_LIGHTING)

        cb = _slice(LUMP_CLIPNODES)
        doc.clipnodes = [
            BspClipNode(*struct.unpack_from("<i2h", cb, i * 8))
            for i in range(len(cb) // 8)
        ]

        lb = _slice(LUMP_LEAVES)
        for i in range(len(lb) // 28):
            cont, vo, mn0, mn1, mn2, mx0, mx1, mx2, fms, nms, a0, a1, a2, a3 = struct.unpack_from(
                "<2i3h3h2H4B", lb, i * 28
            )
            doc.leafs.append(BspLeaf(cont, vo, (mn0, mn1, mn2), (mx0, mx1, mx2), fms, nms, (a0, a1, a2, a3)))

        msb = _slice(LUMP_MARKSURFACES)
        doc.marksurfaces = list(struct.unpack_from(f"<{len(msb) // 2}H", msb, 0)) if len(msb) >= 2 else []

        eb = _slice(LUMP_EDGES)
        doc.edges = [
            struct.unpack_from("<2H", eb, i * 4)
            for i in range(len(eb) // 4)
        ]

        seb = _slice(LUMP_SURFEDGES)
        doc.surfedges = list(struct.unpack_from(f"<{len(seb) // 4}i", seb, 0)) if len(seb) >= 4 else []

        mb = _slice(LUMP_MODELS)
        for i in range(len(mb) // 64):
            vals = struct.unpack_from("<9f4i3i", mb, i * 64)
            doc.models.append(BspModel(
                mins=(vals[0], vals[1], vals[2]),
                maxs=(vals[3], vals[4], vals[5]),
                origin=(vals[6], vals[7], vals[8]),
                headnode=[vals[9], vals[10], vals[11], vals[12]],
                visleafs=vals[13],
                firstface=vals[14],
                numfaces=vals[15],
            ))

        return doc

    def _ensure_plane_hash(self) -> None:
        if self._plane_hash_built:
            return
        self._plane_hash.clear()
        for idx, pl in enumerate(self.planes):
            key = (
                pl.ptype,
                int(round(pl.nx * 1000.0)),
                int(round(pl.ny * 1000.0)),
                int(round(pl.nz * 1000.0)),
                int(round(pl.dist * 10.0)),
            )
            self._plane_hash.setdefault(key, []).append(idx)
        self._plane_hash_built = True

    def intern_plane(self, nx: float, ny: float, nz: float, dist: float) -> tuple[int, bool]:
        """Find or append a canonical GoldSrc plane. Returns (planenum, flipped)."""
        cnx, cny, cnz, cdist, ptype, flipped = canonicalize_plane(nx, ny, nz, dist)
        self._ensure_plane_hash()
        kx = int(round(cnx * 1000.0))
        ky = int(round(cny * 1000.0))
        kz = int(round(cnz * 1000.0))
        kd = int(round(cdist * 10.0))

        for dd in (0, -1, 1):
            cands = self._plane_hash.get((ptype, kx, ky, kz, kd + dd))
            if not cands:
                continue
            for idx in cands:
                pl = self.planes[idx]
                if (
                    abs(pl.nx - cnx) < _PLANE_NORM_EPS
                    and abs(pl.ny - cny) < _PLANE_NORM_EPS
                    and abs(pl.nz - cnz) < _PLANE_NORM_EPS
                    and abs(pl.dist - cdist) < _PLANE_DIST_EPS
                ):
                    return idx, flipped

        if len(self.planes) >= MAX_MAP_PLANES:
            raise ValueError(f"Превышен лимит GoldSrc MAX_MAP_PLANES ({MAX_MAP_PLANES}).")
        idx = len(self.planes)
        self.planes.append(BspPlane(cnx, cny, cnz, cdist, ptype))
        self._plane_hash.setdefault((ptype, kx, ky, kz, kd), []).append(idx)
        return idx, flipped

    def alloc_clipnode(self, planenum: int, child0: int, child1: int) -> int:
        if len(self.clipnodes) >= MAX_MAP_CLIPNODES:
            raise ValueError(f"Превышен лимит GoldSrc MAX_MAP_CLIPNODES ({MAX_MAP_CLIPNODES}).")
        idx = len(self.clipnodes)
        self.clipnodes.append(BspClipNode(planenum, int(child0), int(child1)))
        return idx

    def alloc_node(
        self,
        planenum: int,
        child0: int,
        child1: int,
        mins: tuple[int, int, int],
        maxs: tuple[int, int, int],
        firstface: int = 0,
        numfaces: int = 0,
    ) -> int:
        if len(self.nodes) >= MAX_MAP_NODES:
            raise ValueError(f"Превышен лимит GoldSrc MAX_MAP_NODES ({MAX_MAP_NODES}).")
        idx = len(self.nodes)
        self.nodes.append(BspNode(planenum, int(child0), int(child1), mins, maxs, firstface, numfaces))
        return idx

    def alloc_submodel_leaf(self, contents: int, mins: tuple[int, int, int], maxs: tuple[int, int, int]) -> int:
        if len(self.leafs) >= MAX_MAP_LEAFS:
            raise ValueError(f"Превышен лимит GoldSrc MAX_MAP_LEAFS ({MAX_MAP_LEAFS}).")
        idx = len(self.leafs)
        self.leafs.append(BspLeaf(contents, -1, mins, maxs, 0, 0, (0, 0, 0, 0)))
        return idx

    def to_bytes(self) -> bytes:
        compact_bsp_trees(self)
        report = validate_bsp_structure(self)
        if not report["valid"]:
            raise ValueError("Ошибка валидации структуры BSP: " + "; ".join(report["errors"][:5]))

        ent_bytes = (self.entities_text.rstrip("\x00") + "\x00").encode("latin-1", errors="replace")

        planes_b = bytearray(len(self.planes) * 20)
        for i, pl in enumerate(self.planes):
            struct.pack_into("<4fi", planes_b, i * 20, pl.nx, pl.ny, pl.nz, pl.dist, pl.ptype)

        verts_b = bytearray(len(self.verts) * 12)
        for i, (vx, vy, vz) in enumerate(self.verts):
            struct.pack_into("<3f", verts_b, i * 12, vx, vy, vz)

        nodes_b = bytearray(len(self.nodes) * 24)
        for i, nd in enumerate(self.nodes):
            struct.pack_into(
                "<I2h3h3h2H",
                nodes_b,
                i * 24,
                nd.planenum,
                nd.child0,
                nd.child1,
                nd.mins[0], nd.mins[1], nd.mins[2],
                nd.maxs[0], nd.maxs[1], nd.maxs[2],
                nd.firstface,
                nd.numfaces,
            )

        texinfo_b = bytearray(len(self.texinfo) * 40)
        for i, ti in enumerate(self.texinfo):
            struct.pack_into(
                "<8f2i",
                texinfo_b,
                i * 40,
                ti.s_vec[0], ti.s_vec[1], ti.s_vec[2], ti.s_shift,
                ti.t_vec[0], ti.t_vec[1], ti.t_vec[2], ti.t_shift,
                ti.miptex,
                ti.flags,
            )

        faces_b = bytearray(len(self.faces) * 20)
        for i, fc in enumerate(self.faces):
            struct.pack_into(
                "<Hhi2h4Bi",
                faces_b,
                i * 20,
                fc.planenum,
                fc.side,
                fc.firstedge,
                fc.numedges,
                fc.texinfo,
                fc.styles[0], fc.styles[1], fc.styles[2], fc.styles[3],
                fc.lightofs,
            )

        clip_b = bytearray(len(self.clipnodes) * 8)
        for i, cn in enumerate(self.clipnodes):
            struct.pack_into("<i2h", clip_b, i * 8, cn.planenum, cn.child0, cn.child1)

        leafs_b = bytearray(len(self.leafs) * 28)
        for i, lf in enumerate(self.leafs):
            struct.pack_into(
                "<2i3h3h2H4B",
                leafs_b,
                i * 28,
                lf.contents,
                lf.visofs,
                lf.mins[0], lf.mins[1], lf.mins[2],
                lf.maxs[0], lf.maxs[1], lf.maxs[2],
                lf.firstmarksurface,
                lf.nummarksurfaces,
                lf.ambient[0], lf.ambient[1], lf.ambient[2], lf.ambient[3],
            )

        ms_b = struct.pack(f"<{len(self.marksurfaces)}H", *self.marksurfaces) if self.marksurfaces else b""

        edges_b = bytearray(len(self.edges) * 4)
        for i, (v0, v1) in enumerate(self.edges):
            struct.pack_into("<2H", edges_b, i * 4, v0, v1)

        se_b = struct.pack(f"<{len(self.surfedges)}i", *self.surfedges) if self.surfedges else b""

        models_b = bytearray(len(self.models) * 64)
        for i, md in enumerate(self.models):
            struct.pack_into(
                "<9f4i3i",
                models_b,
                i * 64,
                md.mins[0], md.mins[1], md.mins[2],
                md.maxs[0], md.maxs[1], md.maxs[2],
                md.origin[0], md.origin[1], md.origin[2],
                md.headnode[0], md.headnode[1], md.headnode[2], md.headnode[3],
                md.visleafs,
                md.firstface,
                md.numfaces,
            )

        lump_blobs: list[bytes] = [
            ent_bytes,          # 0 ENTITIES
            bytes(planes_b),    # 1 PLANES
            self.textures_raw,  # 2 TEXTURES
            bytes(verts_b),     # 3 VERTEXES
            self.vis,           # 4 VISIBILITY
            bytes(nodes_b),     # 5 NODES
            bytes(texinfo_b),   # 6 TEXINFO
            bytes(faces_b),     # 7 FACES
            self.lighting,      # 8 LIGHTING
            bytes(clip_b),      # 9 CLIPNODES
            bytes(leafs_b),     # 10 LEAVES
            ms_b,               # 11 MARKSURFACES
            bytes(edges_b),     # 12 EDGES
            se_b,               # 13 SURFEDGES
            bytes(models_b),    # 14 MODELS
        ]

        out = bytearray(124)
        struct.pack_into("<i", out, 0, BSP_VERSION_GOLDSRC)
        for li, blob in enumerate(lump_blobs):
            while len(out) % 4 != 0:
                out.append(0)
            off = len(out) if blob else 0
            out.extend(blob)
            struct.pack_into("<2i", out, 4 + li * 8, off, len(blob))
        return bytes(out)

    def save(self, out_path: str | Path, create_backup: bool = True) -> Path:
        dst = Path(out_path).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(dst, self.to_bytes(), create_backup=create_backup)
        return dst

    # -----------------------------------------------------------------------
    # Exact GoldSrc PM_HullPointContents & PM_RecursiveHullCheck
    # -----------------------------------------------------------------------

    def _plane_dist_pt(self, planenum: int, x: float, y: float, z: float) -> float:
        pl = self.planes[planenum]
        if pl.ptype == PLANE_X:
            return x - pl.dist
        if pl.ptype == PLANE_Y:
            return y - pl.dist
        if pl.ptype == PLANE_Z:
            return z - pl.dist
        return pl.nx * x + pl.ny * y + pl.nz * z - pl.dist

    def hull_point_contents(self, model_idx: int, hull_idx: int, x: float, y: float, z: float) -> int:
        """Exact GoldSrc PM_HullPointContents / SV_HullPointContents for Hull 0..3."""
        if not (0 <= model_idx < len(self.models)):
            return CONTENTS_EMPTY
        num = self.models[model_idx].headnode[hull_idx]
        if hull_idx == 0:
            steps = 0
            while num >= 0 and steps < 4096:
                nd = self.nodes[num]
                d = self._plane_dist_pt(nd.planenum, x, y, z)
                num = nd.child0 if d >= 0.0 else nd.child1
                steps += 1
            if num >= 0:
                return CONTENTS_SOLID
            leaf_idx = -(num + 1)
            return self.leafs[leaf_idx].contents if 0 <= leaf_idx < len(self.leafs) else CONTENTS_SOLID
        else:
            steps = 0
            while num >= 0 and steps < 4096:
                cn = self.clipnodes[num]
                d = self._plane_dist_pt(cn.planenum, x, y, z)
                num = cn.child0 if d >= 0.0 else cn.child1
                steps += 1
            return num if num < 0 else CONTENTS_SOLID

    def hull_trace_line(
        self,
        model_idx: int,
        hull_idx: int,
        p0: Sequence[float],
        p1: Sequence[float],
    ) -> dict[str, Any]:
        """Exact GoldSrc PM_RecursiveHullCheck line trace for Hull 0 (nodes) or Hull 1..3 (clipnodes)."""
        ax, ay, az = float(p0[0]), float(p0[1]), float(p0[2])
        bx, by, bz = float(p1[0]), float(p1[1]), float(p1[2])

        c_start = self.hull_point_contents(model_idx, hull_idx, ax, ay, az)
        c_end = self.hull_point_contents(model_idx, hull_idx, bx, by, bz)
        if not (0 <= model_idx < len(self.models)):
            return {
                "hit": False, "allsolid": False, "startsolid": False,
                "fraction": 1.0, "endpos": (bx, by, bz), "hit_normal": None,
                "contents_start": c_start, "contents_end": c_end,
            }

        head = self.models[model_idx].headnode[hull_idx]
        state: dict[str, Any] = {
            "allsolid": True,
            "startsolid": False,
            "fraction": 1.0,
            "endpos": (bx, by, bz),
            "hit_normal": None,
        }
        DIST_EPSILON = 0.03125  # 1/32 unit (exact Half-Life SDK)

        def _leaf_contents(num: int) -> int:
            if hull_idx == 0:
                li = -(num + 1)
                return self.leafs[li].contents if 0 <= li < len(self.leafs) else CONTENTS_SOLID
            return num

        def _recurse(
            num: int,
            p1f: float,
            p2f: float,
            x1: float, y1: float, z1: float,
            x2: float, y2: float, z2: float,
            depth: int,
        ) -> bool:
            if depth > 512:
                return True
            if num < 0:
                cont = _leaf_contents(num)
                if cont != CONTENTS_SOLID:
                    state["allsolid"] = False
                else:
                    state["startsolid"] = True
                return True

            if hull_idx == 0:
                nd = self.nodes[num]
                pnum, c0, c1 = nd.planenum, nd.child0, nd.child1
            else:
                cn = self.clipnodes[num]
                pnum, c0, c1 = cn.planenum, cn.child0, cn.child1

            pl = self.planes[pnum]
            t1 = self._plane_dist_pt(pnum, x1, y1, z1)
            t2 = self._plane_dist_pt(pnum, x2, y2, z2)

            if t1 >= 0.0 and t2 >= 0.0:
                return _recurse(c0, p1f, p2f, x1, y1, z1, x2, y2, z2, depth + 1)
            if t1 < 0.0 and t2 < 0.0:
                return _recurse(c1, p1f, p2f, x1, y1, z1, x2, y2, z2, depth + 1)

            if t1 < 0.0:
                frac = (t1 + DIST_EPSILON) / (t1 - t2)
                side = 1
            else:
                frac = (t1 - DIST_EPSILON) / (t1 - t2)
                side = 0
            frac = max(0.0, min(1.0, frac))

            midf = p1f + (p2f - p1f) * frac
            mx = x1 + frac * (x2 - x1)
            my = y1 + frac * (y2 - y1)
            mz = z1 + frac * (z2 - z1)

            near_c = c0 if side == 0 else c1
            far_c = c1 if side == 0 else c0

            if not _recurse(near_c, p1f, midf, x1, y1, z1, mx, my, mz, depth + 1):
                return False

            if self._sub_point_contents(hull_idx, far_c, mx, my, mz) != CONTENTS_SOLID:
                return _recurse(far_c, midf, p2f, mx, my, mz, x2, y2, z2, depth + 1)

            if state["allsolid"]:
                return False

            # Real impact on this plane
            if side == 0:
                hit_n = (pl.nx, pl.ny, pl.nz)
            else:
                hit_n = (-pl.nx, -pl.ny, -pl.nz)

            # Back off slightly until not solid (matching PM_RecursiveHullCheck)
            while self.hull_point_contents(model_idx, hull_idx, mx, my, mz) == CONTENTS_SOLID:
                frac -= 0.1
                if frac < 0.0:
                    state["fraction"] = midf
                    state["endpos"] = (mx, my, mz)
                    state["hit_normal"] = hit_n
                    return False
                midf = p1f + (p2f - p1f) * frac
                mx = x1 + frac * (x2 - x1)
                my = y1 + frac * (y2 - y1)
                mz = z1 + frac * (z2 - z1)

            state["fraction"] = midf
            state["endpos"] = (mx, my, mz)
            state["hit_normal"] = hit_n
            return False

        _recurse(head, 0.0, 1.0, ax, ay, az, bx, by, bz, 0)
        if state["allsolid"]:
            state["startsolid"] = True
            state["fraction"] = 0.0
            state["endpos"] = (ax, ay, az)
        return {
            "hit": state["fraction"] < 1.0 or state["startsolid"],
            "allsolid": bool(state["allsolid"]),
            "startsolid": bool(state["startsolid"]),
            "fraction": float(state["fraction"]),
            "endpos": tuple(round(v, 3) for v in state["endpos"]),
            "hit_normal": state["hit_normal"],
            "contents_start": c_start,
            "contents_end": c_end,
        }

    def _sub_point_contents(self, hull_idx: int, num: int, x: float, y: float, z: float) -> int:
        if hull_idx == 0:
            steps = 0
            while num >= 0 and steps < 4096:
                nd = self.nodes[num]
                d = self._plane_dist_pt(nd.planenum, x, y, z)
                num = nd.child0 if d >= 0.0 else nd.child1
                steps += 1
            if num >= 0:
                return CONTENTS_SOLID
            li = -(num + 1)
            return self.leafs[li].contents if 0 <= li < len(self.leafs) else CONTENTS_SOLID
        else:
            steps = 0
            while num >= 0 and steps < 4096:
                cn = self.clipnodes[num]
                d = self._plane_dist_pt(cn.planenum, x, y, z)
                num = cn.child0 if d >= 0.0 else cn.child1
                steps += 1
            return num if num < 0 else CONTENTS_SOLID


# ---------------------------------------------------------------------------
# Full Structural GoldSrc BSP v30 Validator
# ---------------------------------------------------------------------------

def compact_bsp_trees(doc: BspV30Document) -> None:
    """Repack LUMP_NODES and LUMP_CLIPNODES into canonical hlbsp contiguous per-model/per-hull preorder blocks.

    Guarantees ALL GoldSrc / ReHLDS / Xash3D engine invariants simultaneously:
      - worldspawn (*0) Hull 0 starts at nodes[0] and occupies [0 .. model[1].headnode[0] - 1]
      - worldspawn (*0) Hull 1 starts at clipnodes[0] and Hulls 1, 2, 3 occupy disjoint contiguous ranges
      - Every model[*N] Hull h occupies a strictly contiguous range [headnode[h] .. block_end]
        so `hull->firstclipnode <= num <= hull->lastclipnode` ALWAYS holds in PM_RecursiveHullCheck!
      - Dead/orphaned copy-on-write nodes and clipnodes are garbage-collected automatically.
    """
    if not doc.models:
        return

    # 1. Compact LUMP_NODES (Hull 0) in model order 0 .. M-1 (iterative preorder — immune to RecursionError)
    if doc.nodes:
        old_nodes = doc.nodes
        n_old_nodes = len(old_nodes)
        new_nodes: list[BspNode] = []

        def _copy_node_tree(root: int) -> int:
            if root < 0 or root >= n_old_nodes:
                return root if root < 0 else -1
            memo: dict[int, int] = {}

            def _alloc(u: int) -> int:
                if u < 0 or u >= n_old_nodes:
                    return u if u < 0 else -1
                hit = memo.get(u)
                if hit is not None:
                    return hit
                nd = old_nodes[u]
                slot = len(new_nodes)
                new_nodes.append(BspNode(nd.planenum, -1, -1, nd.mins, nd.maxs, nd.firstface, nd.numfaces))
                memo[u] = slot
                return slot

            root_slot = _alloc(root)
            stack: list[tuple[int, int, int]] = [(root, root_slot, 0)]
            while stack:
                u, slot, child_idx = stack.pop()
                nd = old_nodes[u]
                if child_idx == 0:
                    stack.append((u, slot, 1))
                    c0 = nd.child0
                    if c0 < 0 or c0 >= n_old_nodes:
                        new_nodes[slot].child0 = c0 if c0 < 0 else -1
                    elif c0 in memo:
                        new_nodes[slot].child0 = memo[c0]
                    else:
                        c0_slot = _alloc(c0)
                        new_nodes[slot].child0 = c0_slot
                        stack.append((c0, c0_slot, 0))
                else:
                    c1 = nd.child1
                    if c1 < 0 or c1 >= n_old_nodes:
                        new_nodes[slot].child1 = c1 if c1 < 0 else -1
                    elif c1 in memo:
                        new_nodes[slot].child1 = memo[c1]
                    else:
                        c1_slot = _alloc(c1)
                        new_nodes[slot].child1 = c1_slot
                        stack.append((c1, c1_slot, 0))
            return root_slot

        new_h0: list[int] = [_copy_node_tree(md.headnode[0]) for md in doc.models]
        if len(new_nodes) > MAX_MAP_NODES:
            raise ValueError(f"Превышен лимит GoldSrc MAX_MAP_NODES ({len(new_nodes)} > {MAX_MAP_NODES}) после компактификации.")
        doc.nodes = new_nodes
        for md, h0 in zip(doc.models, new_h0):
            md.headnode[0] = h0

    # 2. Compact LUMP_CLIPNODES (Hulls 1, 2, 3) in canonical (model, hull) order (iterative preorder)
    if doc.clipnodes:
        old_clips = doc.clipnodes
        n_old_clips = len(old_clips)
        new_clips: list[BspClipNode] = []

        def _copy_clip_tree(root: int) -> int:
            if root < 0 or root >= n_old_clips:
                return root if root < 0 else CONTENTS_SOLID
            memo: dict[int, int] = {}

            def _alloc(u: int) -> int:
                if u < 0 or u >= n_old_clips:
                    return u if u < 0 else CONTENTS_SOLID
                hit = memo.get(u)
                if hit is not None:
                    return hit
                cn = old_clips[u]
                slot = len(new_clips)
                new_clips.append(BspClipNode(cn.planenum, CONTENTS_EMPTY, CONTENTS_EMPTY))
                memo[u] = slot
                return slot

            root_slot = _alloc(root)
            stack: list[tuple[int, int, int]] = [(root, root_slot, 0)]
            while stack:
                u, slot, child_idx = stack.pop()
                cn = old_clips[u]
                if child_idx == 0:
                    stack.append((u, slot, 1))
                    c0 = cn.child0
                    if c0 < 0 or c0 >= n_old_clips:
                        new_clips[slot].child0 = c0 if c0 < 0 else CONTENTS_SOLID
                    elif c0 in memo:
                        new_clips[slot].child0 = memo[c0]
                    else:
                        c0_slot = _alloc(c0)
                        new_clips[slot].child0 = c0_slot
                        stack.append((c0, c0_slot, 0))
                else:
                    c1 = cn.child1
                    if c1 < 0 or c1 >= n_old_clips:
                        new_clips[slot].child1 = c1 if c1 < 0 else CONTENTS_SOLID
                    elif c1 in memo:
                        new_clips[slot].child1 = memo[c1]
                    else:
                        c1_slot = _alloc(c1)
                        new_clips[slot].child1 = c1_slot
                        stack.append((c1, c1_slot, 0))
            return root_slot

        new_h123: list[tuple[int, int, int]] = []
        for md in doc.models:
            new_h123.append((
                _copy_clip_tree(md.headnode[1]),
                _copy_clip_tree(md.headnode[2]),
                _copy_clip_tree(md.headnode[3]),
            ))
        if len(new_clips) > MAX_MAP_CLIPNODES:
            raise ValueError(f"Превышен лимит GoldSrc MAX_MAP_CLIPNODES ({len(new_clips)} > {MAX_MAP_CLIPNODES}) после компактификации.")
        doc.clipnodes = new_clips
        for md, (h1, h2, h3) in zip(doc.models, new_h123):
            md.headnode[1] = h1
            md.headnode[2] = h2
            md.headnode[3] = h3


def validate_bsp_structure(doc: BspV30Document) -> dict[str, Any]:
    """Validate every GoldSrc engine limit, tree index, PVS offset, and cycle invariant."""
    errors: list[str] = []
    warnings: list[str] = []

    checks = [
        ("models", len(doc.models), MAX_MAP_MODELS),
        ("planes", len(doc.planes), MAX_MAP_PLANES),
        ("nodes", len(doc.nodes), MAX_MAP_NODES),
        ("clipnodes", len(doc.clipnodes), MAX_MAP_CLIPNODES),
        ("leafs", len(doc.leafs), MAX_MAP_LEAFS),
        ("verts", len(doc.verts), MAX_MAP_VERTS),
        ("faces", len(doc.faces), MAX_MAP_FACES),
        ("marksurfaces", len(doc.marksurfaces), MAX_MAP_MARKSURFACES),
        ("edges", len(doc.edges), MAX_MAP_EDGES),
        ("texinfo", len(doc.texinfo), MAX_MAP_TEXINFO),
    ]
    for name, count, limit in checks:
        if count > limit:
            errors.append(f"{name}={count} > MAX ({limit})")
        elif count > int(limit * 0.90):
            warnings.append(f"{name}={count} близко к лимиту ({limit})")

    n_planes = len(doc.planes)
    n_nodes = len(doc.nodes)
    n_clip = len(doc.clipnodes)
    n_leafs = len(doc.leafs)
    n_faces = len(doc.faces)
    n_ms = len(doc.marksurfaces)
    n_verts = len(doc.verts)
    n_edges = len(doc.edges)
    n_se = len(doc.surfedges)
    n_ti = len(doc.texinfo)

    for i, nd in enumerate(doc.nodes):
        if nd.planenum >= n_planes:
            errors.append(f"node[{i}].planenum={nd.planenum} >= {n_planes}")
            break
        for c in (nd.child0, nd.child1):
            if c >= 0 and c >= n_nodes:
                errors.append(f"node[{i}] child node {c} >= {n_nodes}")
                break
            if c < 0 and (-(c + 1)) >= n_leafs:
                errors.append(f"node[{i}] child leaf {-(c + 1)} >= {n_leafs}")
                break
        if nd.numfaces > 0 and nd.firstface + nd.numfaces > n_faces:
            errors.append(f"node[{i}] faces {nd.firstface}+{nd.numfaces} > {n_faces}")
            break

    for i, cn in enumerate(doc.clipnodes):
        if not (0 <= cn.planenum < n_planes):
            errors.append(f"clipnode[{i}].planenum={cn.planenum} out of range")
            break
        for c in (cn.child0, cn.child1):
            if c >= 0 and c >= n_clip:
                errors.append(f"clipnode[{i}] child {c} >= {n_clip}")
                break

    for i, lf in enumerate(doc.leafs):
        if lf.nummarksurfaces > 0 and lf.firstmarksurface + lf.nummarksurfaces > n_ms:
            errors.append(f"leaf[{i}] marksurfaces {lf.firstmarksurface}+{lf.nummarksurfaces} > {n_ms}")
            break
        if lf.visofs >= len(doc.vis) and lf.visofs >= 0:
            errors.append(f"leaf[{i}].visofs={lf.visofs} >= len(vis)={len(doc.vis)}")
            break

    for i, ms in enumerate(doc.marksurfaces):
        if ms >= n_faces:
            errors.append(f"marksurfaces[{i}]={ms} >= {n_faces}")
            break

    for i, fc in enumerate(doc.faces):
        if fc.planenum >= n_planes:
            errors.append(f"face[{i}].planenum={fc.planenum} >= {n_planes}")
            break
        if fc.texinfo < 0 or fc.texinfo >= n_ti:
            errors.append(f"face[{i}].texinfo={fc.texinfo} out of range 0..{n_ti - 1}")
            break
        if fc.numedges < 0 or fc.firstedge < 0 or fc.firstedge + fc.numedges > n_se:
            errors.append(f"face[{i}] surfedges {fc.firstedge}+{fc.numedges} > {n_se}")
            break

    n_edges = len(doc.edges)
    for i, se in enumerate(doc.surfedges):
        if abs(se) >= n_edges:
            errors.append(f"surfedges[{i}]={se} out of range |se|<{n_edges}")
            break

    for i, (v0, v1) in enumerate(doc.edges):
        if v0 >= n_verts or v1 >= n_verts:
            errors.append(f"edge[{i}]=({v0},{v1}) >= verts={n_verts}")
            break

    # Verify model headnodes and check for cycles on all 4 hulls
    for mi, md in enumerate(doc.models):
        if md.numfaces > 0 and (md.firstface < 0 or md.firstface + md.numfaces > n_faces):
            errors.append(f"model[{mi}] faces {md.firstface}+{md.numfaces} > {n_faces}")
        hn0 = md.headnode[0]
        if hn0 >= n_nodes:
            errors.append(f"model[{mi}].headnode[0]={hn0} >= {n_nodes}")
        elif hn0 >= 0:
            # Iterative cycle check on Hull 0
            vis_state: dict[int, int] = {}
            stack: list[tuple[int, int]] = [(hn0, 0)]
            while stack:
                u, stage = stack.pop()
                if stage == 0:
                    st = vis_state.get(u, 0)
                    if st == 1:
                        errors.append(f"Cycle detected in model[{mi}] Hull 0 at node {u}")
                        break
                    if st == 2:
                        continue
                    vis_state[u] = 1
                    stack.append((u, 1))
                    nd = doc.nodes[u]
                    if nd.child0 >= 0:
                        if nd.child0 < hn0:
                            errors.append(f"model[{mi}] Hull 0 node {u} child0={nd.child0} < headnode[0]={hn0} (PM_RecursiveHullCheck fail)")
                        stack.append((nd.child0, 0))
                    if nd.child1 >= 0:
                        if nd.child1 < hn0:
                            errors.append(f"model[{mi}] Hull 0 node {u} child1={nd.child1} < headnode[0]={hn0} (PM_RecursiveHullCheck fail)")
                        stack.append((nd.child1, 0))
                else:
                    vis_state[u] = 2
        for h in (1, 2, 3):
            hnh = md.headnode[h]
            if hnh >= n_clip:
                errors.append(f"model[{mi}].headnode[{h}]={hnh} >= {n_clip}")
            elif hnh >= 0:
                vis_state_c: dict[int, int] = {}
                stack_c: list[tuple[int, int]] = [(hnh, 0)]
                while stack_c:
                    u, stage = stack_c.pop()
                    if stage == 0:
                        st = vis_state_c.get(u, 0)
                        if st == 1:
                            errors.append(f"Cycle detected in model[{mi}] Hull {h} at clipnode {u}")
                            break
                        if st == 2:
                            continue
                        vis_state_c[u] = 1
                        stack_c.append((u, 1))
                        cn = doc.clipnodes[u]
                        if cn.child0 >= 0:
                            if cn.child0 < hnh:
                                errors.append(f"model[{mi}] Hull {h} clipnode {u} child0={cn.child0} < headnode[{h}]={hnh} (PM_RecursiveHullCheck fail)")
                            stack_c.append((cn.child0, 0))
                        if cn.child1 >= 0:
                            if cn.child1 < hnh:
                                errors.append(f"model[{mi}] Hull {h} clipnode {u} child1={cn.child1} < headnode[{h}]={hnh} (PM_RecursiveHullCheck fail)")
                            stack_c.append((cn.child1, 0))
                    else:
                        vis_state_c[u] = 2

    if doc.models:
        vl = doc.models[0].visleafs
        if vl + 1 > n_leafs:
            errors.append(f"model[0].visleafs={vl} exceeds leafs={n_leafs}")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "counts": {
            "models": len(doc.models),
            "planes": n_planes,
            "nodes": n_nodes,
            "clipnodes": n_clip,
            "leafs": n_leafs,
            "visleafs": doc.models[0].visleafs if doc.models else 0,
            "faces": n_faces,
            "marksurfaces": n_ms,
            "verts": n_verts,
            "edges": n_edges,
            "vis_bytes": len(doc.vis),
        },
        "limits": {
            "models": MAX_MAP_MODELS,
            "planes": MAX_MAP_PLANES,
            "nodes": MAX_MAP_NODES,
            "clipnodes": MAX_MAP_CLIPNODES,
            "leafs": MAX_MAP_LEAFS,
            "faces": MAX_MAP_FACES,
        },
    }


# ---------------------------------------------------------------------------
# Exact 3D Convex Polytope & Plane Splitting (for Zero-Bloat BSP CSG)
# ---------------------------------------------------------------------------

@dataclass
class PolyFace:
    """Convex polygon face of a 3D convex polytope; outward normal satisfies n·x <= d inside."""
    verts: np.ndarray        # (K, 3) float64 CCW looking from outside
    normal: np.ndarray       # (3,) float64 unit outward normal
    dist: float              # float64 plane distance (inside: dot(x, normal) <= dist)
    is_target: bool = True   # True if this plane belongs to the edited/target solid


def _polygon_area(verts: np.ndarray) -> float:
    if len(verts) < 3:
        return 0.0
    v0 = verts[0]
    e1 = verts[1:-1] - v0
    e2 = verts[2:] - v0
    cross = np.cross(e1, e2)
    return 0.5 * float(np.sum(np.linalg.norm(cross, axis=1)))


def _dedup_ring(pts: list[np.ndarray], eps: float = 1e-4) -> list[np.ndarray]:
    if not pts:
        return []
    out: list[np.ndarray] = [pts[0]]
    for p in pts[1:]:
        if float(np.linalg.norm(p - out[-1])) > eps:
            out.append(p)
    if len(out) > 1 and float(np.linalg.norm(out[-1] - out[0])) <= eps:
        out.pop()
    return out


def _clip_polygon_by_plane(
    verts: np.ndarray,
    normal: np.ndarray,
    dist: float,
    eps: float = _POLY_EPS,
) -> tuple[np.ndarray | None, np.ndarray | None, list[np.ndarray]]:
    """Split a convex 3D polygon by plane (n·x - d = 0) into (front >= 0, back <= 0, cap_points)."""
    sd = verts @ normal - dist
    max_sd = float(sd.max())
    min_sd = float(sd.min())
    if max_sd <= eps:
        return None, verts, []
    if min_sd >= -eps:
        return verts, None, []

    front_pts: list[np.ndarray] = []
    back_pts: list[np.ndarray] = []
    cap_pts: list[np.ndarray] = []
    n = len(verts)

    for i in range(n):
        a = verts[i]
        b = verts[(i + 1) % n]
        da = float(sd[i])
        db = float(sd[(i + 1) % n])

        a_in_f = da >= -eps
        a_in_b = da <= eps

        if a_in_f:
            front_pts.append(a)
        if a_in_b:
            back_pts.append(a)
        if abs(da) <= eps:
            cap_pts.append(a)

        # Strictly crossing edge
        if (da > eps and db < -eps) or (da < -eps and db > eps):
            t = da / (da - db)
            mid = a + t * (b - a)
            front_pts.append(mid)
            back_pts.append(mid)
            cap_pts.append(mid)

    f_clean = _dedup_ring(front_pts, eps=1e-4)
    b_clean = _dedup_ring(back_pts, eps=1e-4)
    f_arr = np.asarray(f_clean, dtype=np.float64) if len(f_clean) >= 3 else None
    b_arr = np.asarray(b_clean, dtype=np.float64) if len(b_clean) >= 3 else None
    if f_arr is not None and _polygon_area(f_arr) < 1e-4:
        f_arr = None
    if b_arr is not None and _polygon_area(b_arr) < 1e-4:
        b_arr = None
    return f_arr, b_arr, cap_pts


def _order_cap_polygon(points: list[np.ndarray], outward_normal: np.ndarray) -> np.ndarray | None:
    """Order coplanar intersection points into a clean convex CCW polygon wrt outward_normal."""
    if len(points) < 3:
        return None
    # Deduplicate points
    uniq: list[np.ndarray] = []
    for p in points:
        if all(float(np.linalg.norm(p - q)) > 1e-3 for q in uniq):
            uniq.append(p)
    if len(uniq) < 3:
        return None
    arr = np.asarray(uniq, dtype=np.float64)
    center = arr.mean(axis=0)

    # Orthonormal basis (u, v) on the plane
    n = outward_normal / max(1e-12, float(np.linalg.norm(outward_normal)))
    ref = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.8 else np.array([0.0, 1.0, 0.0])
    u = np.cross(n, ref)
    u /= max(1e-12, float(np.linalg.norm(u)))
    v = np.cross(n, u)

    rel = arr - center
    angles = np.arctan2(rel @ v, rel @ u)
    order = np.argsort(angles)
    ordered = arr[order]
    if _polygon_area(ordered) < 1e-4:
        return None
    return ordered


class ConvexPolytope:
    """Exact bounded 3D convex polytope supporting O(V) fast plane side-tests and exact splitting."""

    def __init__(self, faces: list[PolyFace]) -> None:
        self.faces: list[PolyFace] = faces
        if faces:
            self._verts = np.vstack([f.verts for f in faces])
            self.bmin = self._verts.min(axis=0)
            self.bmax = self._verts.max(axis=0)
        else:
            self._verts = np.empty((0, 3), dtype=np.float64)
            self.bmin = np.zeros(3, dtype=np.float64)
            self.bmax = np.zeros(3, dtype=np.float64)

    @property
    def is_empty(self) -> bool:
        return len(self.faces) < 4 or len(self._verts) < 4

    def target_planes(self) -> list[tuple[np.ndarray, float]]:
        """Return unique outward half-space planes (n, d) still bounding this polytope with is_target=True."""
        out: list[tuple[np.ndarray, float]] = []
        for f in self.faces:
            if f.is_target:
                out.append((f.normal, f.dist))
        return out

    @classmethod
    def from_aabb(
        cls,
        bmin: Sequence[float],
        bmax: Sequence[float],
        is_target: bool = True,
    ) -> "ConvexPolytope":
        x0, y0, z0 = float(bmin[0]), float(bmin[1]), float(bmin[2])
        x1, y1, z1 = float(bmax[0]), float(bmax[1]), float(bmax[2])
        if x1 <= x0 + 1e-3 or y1 <= y0 + 1e-3 or z1 <= z0 + 1e-3:
            return cls([])
        p000 = np.array([x0, y0, z0], dtype=np.float64)
        p100 = np.array([x1, y0, z0], dtype=np.float64)
        p110 = np.array([x1, y1, z0], dtype=np.float64)
        p010 = np.array([x0, y1, z0], dtype=np.float64)
        p001 = np.array([x0, y0, z1], dtype=np.float64)
        p101 = np.array([x1, y0, z1], dtype=np.float64)
        p111 = np.array([x1, y1, z1], dtype=np.float64)
        p011 = np.array([x0, y1, z1], dtype=np.float64)

        faces = [
            PolyFace(np.array([p100, p110, p111, p101]), np.array([1.0, 0.0, 0.0]), x1, is_target),
            PolyFace(np.array([p000, p001, p011, p010]), np.array([-1.0, 0.0, 0.0]), -x0, is_target),
            PolyFace(np.array([p010, p011, p111, p110]), np.array([0.0, 1.0, 0.0]), y1, is_target),
            PolyFace(np.array([p000, p100, p101, p001]), np.array([0.0, -1.0, 0.0]), -y0, is_target),
            PolyFace(np.array([p001, p101, p111, p011]), np.array([0.0, 0.0, 1.0]), z1, is_target),
            PolyFace(np.array([p000, p010, p110, p100]), np.array([0.0, 0.0, -1.0]), -z0, is_target),
        ]
        return cls(faces)

    @classmethod
    def from_halfspaces(
        cls,
        planes: Sequence[tuple[Sequence[float], float, bool]],
        bound: float = _WORLD_EXTENT,
    ) -> "ConvexPolytope":
        """Construct the exact bounded convex polytope satisfying n·x <= d for all planes."""
        poly: ConvexPolytope | None = cls.from_aabb(
            (-bound, -bound, -bound), (bound, bound, bound), is_target=False
        )
        for n_raw, d_raw, is_t in planes:
            if poly is None or poly.is_empty:
                return cls([])
            n = np.asarray(n_raw, dtype=np.float64)
            ln = float(np.linalg.norm(n))
            if ln < 1e-12:
                continue
            n = n / ln
            d = float(d_raw) / ln
            poly = poly.clip_keep_back(n, d, cap_is_target=is_t)
        return poly if poly is not None else cls([])

    def clip_keep_back(
        self,
        normal: np.ndarray,
        dist: float,
        cap_is_target: bool = True,
        eps: float = _POLY_EPS,
    ) -> "ConvexPolytope | None":
        """Intersect this polytope with the half-space (n·x <= d), keeping the back side."""
        if self.is_empty:
            return None
        sd = self._verts @ normal - dist
        if float(sd.min()) >= -eps:
            return None
        if float(sd.max()) <= eps:
            # Plane is outside or tangent; if tangent and cap_is_target, keep existing face
            return self

        back_faces: list[PolyFace] = []
        cap_pts: list[np.ndarray] = []
        for f in self.faces:
            _f_arr, b_arr, cp = _clip_polygon_by_plane(f.verts, normal, dist, eps=eps)
            if b_arr is not None:
                back_faces.append(PolyFace(b_arr, f.normal, f.dist, f.is_target))
            if cp:
                cap_pts.extend(cp)
        cap = _order_cap_polygon(cap_pts, normal)
        if cap is not None:
            back_faces.append(PolyFace(cap, normal.copy(), float(dist), cap_is_target))
        if len(back_faces) < 4:
            return None
        return ConvexPolytope(back_faces)

    def split(
        self,
        normal: np.ndarray,
        dist: float,
        eps: float = _POLY_EPS,
    ) -> tuple["ConvexPolytope | None", "ConvexPolytope | None"]:
        """Split this polytope by plane (n·x = d) into (front: n·x >= d, back: n·x <= d)."""
        if self.is_empty:
            return None, None
        sd = self._verts @ normal - dist
        if float(sd.max()) <= eps:
            return None, self
        if float(sd.min()) >= -eps:
            return self, None

        front_faces: list[PolyFace] = []
        back_faces: list[PolyFace] = []
        cap_pts: list[np.ndarray] = []

        for f in self.faces:
            f_arr, b_arr, cp = _clip_polygon_by_plane(f.verts, normal, dist, eps=eps)
            if f_arr is not None:
                front_faces.append(PolyFace(f_arr, f.normal, f.dist, f.is_target))
            if b_arr is not None:
                back_faces.append(PolyFace(b_arr, f.normal, f.dist, f.is_target))
            if cp:
                cap_pts.extend(cp)

        cap_back = _order_cap_polygon(cap_pts, normal)
        if cap_back is not None:
            # Split plane is already an ancestor BSP plane, so cap is_target=False
            back_faces.append(PolyFace(cap_back, normal.copy(), float(dist), False))
            front_faces.append(PolyFace(cap_back[::-1].copy(), -normal.copy(), float(-dist), False))

        f_poly = ConvexPolytope(front_faces) if len(front_faces) >= 4 else None
        b_poly = ConvexPolytope(back_faces) if len(back_faces) >= 4 else None
        return f_poly, b_poly

    def overlaps_aabb(self, bmin: Sequence[float], bmax: Sequence[float], pad: float = 1e-2) -> bool:
        if self.is_empty:
            return False
        return (
            self.bmax[0] >= bmin[0] - pad and self.bmin[0] <= bmax[0] + pad
            and self.bmax[1] >= bmin[1] - pad and self.bmin[1] <= bmax[1] + pad
            and self.bmax[2] >= bmin[2] - pad and self.bmin[2] <= bmax[2] + pad
        )


def expand_planes_for_hull(
    planes: Sequence[tuple[np.ndarray, float]],
    hull_idx: int,
) -> list[tuple[np.ndarray, float]]:
    """Exact Minkowski sum expansion of outward convex half-spaces n·x <= d by GoldSrc Hull k."""
    hx, hy, hz = HULL_HALF_EXTENTS[hull_idx]
    if hx == 0.0 and hy == 0.0 and hz == 0.0:
        return [(np.asarray(n, dtype=np.float64), float(d)) for n, d in planes]
    out: list[tuple[np.ndarray, float]] = []
    for n_raw, d_raw in planes:
        n = np.asarray(n_raw, dtype=np.float64)
        ln = float(np.linalg.norm(n))
        if ln < 1e-12:
            continue
        n = n / ln
        d = float(d_raw) / ln
        d_exp = d + abs(float(n[0])) * hx + abs(float(n[1])) * hy + abs(float(n[2])) * hz
        out.append((n, d_exp))
    return out


def add_axial_bevel_planes(
    planes: Sequence[tuple[np.ndarray, float]],
    verts: np.ndarray,
) -> list[tuple[np.ndarray, float]]:
    """Add GoldSrc hlbsp axial bevel planes (+-X, +-Y, +-Z) to prevent AABB snagging on sharp hull corners."""
    vmin = verts.min(axis=0)
    vmax = verts.max(axis=0)
    bevels: list[tuple[np.ndarray, float]] = [
        (np.array([1.0, 0.0, 0.0]), float(vmax[0])),
        (np.array([-1.0, 0.0, 0.0]), float(-vmin[0])),
        (np.array([0.0, 1.0, 0.0]), float(vmax[1])),
        (np.array([0.0, -1.0, 0.0]), float(-vmin[1])),
        (np.array([0.0, 0.0, 1.0]), float(vmax[2])),
        (np.array([0.0, 0.0, -1.0]), float(-vmin[2])),
    ]
    merged: list[tuple[np.ndarray, float]] = list(planes)
    for bn, bd in bevels:
        dup = False
        for pn, pd in merged:
            if float(np.dot(bn, pn)) > 1.0 - 1e-4 and abs(bd - pd) < 1e-2:
                dup = True
                break
        if not dup:
            merged.append((bn, bd))
    return merged


# ---------------------------------------------------------------------------
# Exact BSP Tree CSG Kernels (Clipnodes + Hull 0 Nodes)
# ---------------------------------------------------------------------------

def build_clipnode_chain_from_planes(
    doc: BspV30Document,
    planes: Sequence[tuple[np.ndarray, float]],
    inside_contents: int = CONTENTS_SOLID,
    outside_contents: int = CONTENTS_EMPTY,
) -> int:
    """Build a minimal linear GoldSrc dclipnode_t chain where (all n·x <= d) -> inside_contents."""
    if not planes:
        return inside_contents
    cur = inside_contents
    # Build bottom-up so each plane's outside goes to outside_contents and inside goes to cur
    for n, d in reversed(planes):
        pnum, flipped = doc.intern_plane(float(n[0]), float(n[1]), float(n[2]), float(d))
        if not flipped:
            # Original plane: front (>=0) is OUTSIDE, back (<0) is INSIDE
            cur = doc.alloc_clipnode(pnum, outside_contents, cur)
        else:
            # Flipped plane: front (>=0) is INSIDE, back (<0) is OUTSIDE
            cur = doc.alloc_clipnode(pnum, cur, outside_contents)
    return cur


def csg_clipnode_with_polytope(
    doc: BspV30Document,
    headnode: int,
    poly: ConvexPolytope,
    target_contents: int,
) -> int:
    """Copy-on-write exact CSG on a GoldSrc clipnode tree:

    Every point inside `poly` receives `target_contents` (e.g. CONTENTS_EMPTY to carve a passage,
    or CONTENTS_SOLID to add a clip barrier); every point outside `poly` is 100% unchanged!
    """
    if poly.is_empty:
        return headnode

    def _rec(node_id: int, region: ConvexPolytope) -> int:
        if region.is_empty:
            return node_id
        if node_id < 0:
            if node_id == target_contents:
                return node_id
            # Inside this leaf, set region -> target_contents, outside -> original leaf contents
            t_planes = region.target_planes()
            return build_clipnode_chain_from_planes(
                doc, t_planes, inside_contents=target_contents, outside_contents=node_id
            )

        cn = doc.clipnodes[node_id]
        pl = doc.planes[cn.planenum]
        n = np.array([pl.nx, pl.ny, pl.nz], dtype=np.float64)
        f_reg, b_reg = region.split(n, pl.dist)

        new_c0 = _rec(cn.child0, f_reg) if f_reg is not None else cn.child0
        new_c1 = _rec(cn.child1, b_reg) if b_reg is not None else cn.child1

        if new_c0 == cn.child0 and new_c1 == cn.child1:
            return node_id
        if new_c0 == new_c1:
            return new_c0
        return doc.alloc_clipnode(cn.planenum, new_c0, new_c1)

    return _rec(headnode, poly)


def _restrict_clipnode_tree(
    doc: BspV30Document,
    node_b: int,
    region: ConvexPolytope,
    empty_fallback: int,
) -> int:
    """Prune clipnode tree `node_b` to `region`, mapping CONTENTS_EMPTY leaves to `empty_fallback`."""
    if region.is_empty:
        return empty_fallback
    if node_b < 0:
        return empty_fallback if node_b == CONTENTS_EMPTY else node_b

    cn = doc.clipnodes[node_b]
    pl = doc.planes[cn.planenum]
    n = np.array([pl.nx, pl.ny, pl.nz], dtype=np.float64)
    f_reg, b_reg = region.split(n, pl.dist)

    if f_reg is None:
        return _restrict_clipnode_tree(doc, cn.child1, b_reg, empty_fallback) if b_reg is not None else empty_fallback
    if b_reg is None:
        return _restrict_clipnode_tree(doc, cn.child0, f_reg, empty_fallback)

    new_c0 = _restrict_clipnode_tree(doc, cn.child0, f_reg, empty_fallback)
    new_c1 = _restrict_clipnode_tree(doc, cn.child1, b_reg, empty_fallback)
    if new_c0 == new_c1:
        return new_c0
    if new_c0 == cn.child0 and new_c1 == cn.child1 and empty_fallback == CONTENTS_EMPTY:
        return node_b
    return doc.alloc_clipnode(cn.planenum, new_c0, new_c1)


def union_clipnode_trees(
    doc: BspV30Document,
    root_a: int,
    root_b: int,
    bbox_b_min: Sequence[float],
    bbox_b_max: Sequence[float],
) -> int:
    """Exact copy-on-write CSG Union of two GoldSrc clipnode trees (T_A U T_B).

    Guarantees: SOLID(A U B, p) == SOLID(A, p) or SOLID(B, p) for every point p in R^3,
    while touching ZERO clipnodes outside B's bounding volume!
    """
    if root_b == CONTENTS_EMPTY:
        return root_a
    if root_a == CONTENTS_SOLID:
        return CONTENTS_SOLID
    if root_a == CONTENTS_EMPTY:
        return root_b

    # Start with a slightly padded bounding polytope around B (is_target=False so we don't emit artificial box walls!)
    pad = 8.0
    region_b = ConvexPolytope.from_aabb(
        (bbox_b_min[0] - pad, bbox_b_min[1] - pad, bbox_b_min[2] - pad),
        (bbox_b_max[0] + pad, bbox_b_max[1] + pad, bbox_b_max[2] + pad),
        is_target=False,
    )
    if region_b.is_empty:
        return root_a

    def _rec(node_a: int, region: ConvexPolytope) -> int:
        if region.is_empty:
            return node_a
        if node_a < 0:
            if node_a == CONTENTS_SOLID:
                return CONTENTS_SOLID
            return _restrict_clipnode_tree(doc, root_b, region, empty_fallback=node_a)

        cn = doc.clipnodes[node_a]
        pl = doc.planes[cn.planenum]
        n = np.array([pl.nx, pl.ny, pl.nz], dtype=np.float64)
        f_reg, b_reg = region.split(n, pl.dist)

        new_c0 = _rec(cn.child0, f_reg) if f_reg is not None else cn.child0
        new_c1 = _rec(cn.child1, b_reg) if b_reg is not None else cn.child1

        if new_c0 == cn.child0 and new_c1 == cn.child1:
            return node_a
        if new_c0 == new_c1:
            return new_c0
        return doc.alloc_clipnode(cn.planenum, new_c0, new_c1)

    return _rec(root_a, region_b)


# ---------------------------------------------------------------------------
# Worldspawn Leaf Insertion & Exact PVS Repacking Helper
# ---------------------------------------------------------------------------

def _insert_worldspawn_leaves_and_repack_pvs(
    doc: BspV30Document,
    new_leaves: list[BspLeaf],
    parent_world_leaf_for_new: list[int],
) -> dict[int, int]:
    """Insert new non-solid worldspawn leaves right at `old_visleafs + 1` (BEFORE all submodel leaves!),
    remap every submodel node's negative leaf reference `>= old_visleafs + 1`, update `model[0].visleafs`,
    and expand/recompress `LUMP_VISIBILITY` symmetrically!

    Returns mapping `{temp_slot_idx: final_leaf_idx}` where `temp_slot_idx` is `0 .. len(new_leaves)-1`.
    """
    if not new_leaves:
        return {}
    if not doc.models:
        raise ValueError("В BSP отсутствует model[0] (worldspawn).")

    old_visleafs = doc.models[0].visleafs
    insert_at = old_visleafs + 1
    k = len(new_leaves)
    if len(doc.leafs) + k > MAX_MAP_LEAFS:
        raise ValueError(f"Превышен лимит GoldSrc MAX_MAP_LEAFS ({MAX_MAP_LEAFS}).")

    # 1. Remap ALL existing nodes and single-leaf submodels referencing real submodel leaves
    old_leaf_count = len(doc.leafs)
    for nd in doc.nodes:
        if nd.child0 < 0:
            li = -(nd.child0 + 1)
            if insert_at <= li < old_leaf_count:
                nd.child0 = -(li + k + 1)
        if nd.child1 < 0:
            li = -(nd.child1 + 1)
            if insert_at <= li < old_leaf_count:
                nd.child1 = -(li + k + 1)
    for md in doc.models[1:]:
        if md.headnode[0] < 0:
            li = -(md.headnode[0] + 1)
            if insert_at <= li < old_leaf_count:
                md.headnode[0] = -(li + k + 1)

    # 2. Splice new worldspawn leaves right after old_visleafs
    doc.leafs[insert_at:insert_at] = new_leaves
    new_visleafs = old_visleafs + k
    doc.models[0].visleafs = new_visleafs

    # 3. Expand & RLE-recompress LUMP_VISIBILITY symmetrically
    if doc.vis and old_visleafs > 0:
        old_rows: list[bytearray] = []
        for li in range(1, old_visleafs + 1):
            old_rows.append(decompress_pvs_row(doc.vis, doc.leafs[li].visofs, old_visleafs))

        new_row_len = (new_visleafs + 7) // 8
        full_rows: list[bytearray] = []
        for r in old_rows:
            nr = bytearray(new_row_len)
            nr[: len(r)] = r
            full_rows.append(nr)

        # New leaves inherit parent's visibility row (or all-visible if parent has no PVS / solid)
        for j, parent_li in enumerate(parent_world_leaf_for_new):
            new_li = insert_at + j
            new_bit_idx = new_li - 1
            if 1 <= parent_li <= old_visleafs:
                nr = bytearray(full_rows[parent_li - 1])
                # Mark parent & self visible
                nr[(parent_li - 1) >> 3] |= 1 << ((parent_li - 1) & 7)
                nr[new_bit_idx >> 3] |= 1 << (new_bit_idx & 7)
                full_rows.append(nr)
                # Symmetric: every existing leaf that saw parent_li now also sees new_li!
                p_byte = (parent_li - 1) >> 3
                p_mask = 1 << ((parent_li - 1) & 7)
                n_byte = new_bit_idx >> 3
                n_mask = 1 << (new_bit_idx & 7)
                for row in full_rows:
                    if row[p_byte] & p_mask:
                        row[n_byte] |= n_mask
            else:
                # Fallback: visible everywhere (safe, never flickers/hides!)
                nr = bytearray([0xFF] * new_row_len)
                full_rows.append(nr)
                n_byte = new_bit_idx >> 3
                n_mask = 1 << (new_bit_idx & 7)
                for row in full_rows:
                    row[n_byte] |= n_mask

        # Recompress all rows into LUMP_VISIBILITY with simple deduplication
        vis_buf = bytearray()
        dedup: dict[bytes, int] = {}
        for li in range(1, new_visleafs + 1):
            comp = compress_pvs_row(full_rows[li - 1])
            ofs = dedup.get(comp)
            if ofs is None:
                ofs = len(vis_buf)
                vis_buf.extend(comp)
                dedup[comp] = ofs
            doc.leafs[li].visofs = ofs
        doc.vis = bytes(vis_buf)
    else:
        for j in range(k):
            doc.leafs[insert_at + j].visofs = -1

    return {j: insert_at + j for j in range(k)}


def _repack_clipnode_subtree_preorder(doc: BspV30Document, root: int) -> int:
    """Emit a preorder copy of the clipnode subtree rooted at `root` so root == min(all reachable indices).
    Guarantees GoldSrc PM_RecursiveHullCheck invariant: every reachable node >= firstclipnode!
    """
    if root < 0:
        return root
    memo: dict[int, int] = {}

    def _rec(u: int) -> int:
        if u < 0:
            return u
        hit = memo.get(u)
        if hit is not None:
            return hit
        cn = doc.clipnodes[u]
        # Allocate parent BEFORE children so parent index < all descendant indices!
        slot = doc.alloc_clipnode(cn.planenum, CONTENTS_EMPTY, CONTENTS_EMPTY)
        memo[u] = slot
        c0 = _rec(cn.child0)
        c1 = _rec(cn.child1)
        doc.clipnodes[slot].child0 = c0
        doc.clipnodes[slot].child1 = c1
        return slot

    return _rec(root)


def _repack_node_subtree_preorder(doc: BspV30Document, root: int) -> int:
    """Emit a preorder copy of a Hull 0 node subtree so root == min(all reachable node indices)."""
    if root < 0:
        return root
    memo: dict[int, int] = {}

    def _rec(u: int) -> int:
        if u < 0:
            return u
        hit = memo.get(u)
        if hit is not None:
            return hit
        nd = doc.nodes[u]
        slot = doc.alloc_node(nd.planenum, -1, -1, nd.mins, nd.maxs, nd.firstface, nd.numfaces)
        memo[u] = slot
        c0 = _rec(nd.child0)
        c1 = _rec(nd.child1)
        doc.nodes[slot].child0 = c0
        doc.nodes[slot].child1 = c1
        return slot

    return _rec(root)


def _min_reachable_clipnode(doc: BspV30Document, root: int) -> int:
    if root < 0:
        return root
    best = root
    st = [root]
    seen: set[int] = set()
    while st:
        u = st.pop()
        if u < 0 or u in seen:
            continue
        seen.add(u)
        if u < best:
            best = u
        cn = doc.clipnodes[u]
        if cn.child0 >= 0:
            st.append(cn.child0)
        if cn.child1 >= 0:
            st.append(cn.child1)
    return best


def _min_reachable_node(doc: BspV30Document, root: int) -> int:
    if root < 0:
        return root
    best = root
    st = [root]
    seen: set[int] = set()
    while st:
        u = st.pop()
        if u < 0 or u in seen:
            continue
        seen.add(u)
        if u < best:
            best = u
        nd = doc.nodes[u]
        if nd.child0 >= 0:
            st.append(nd.child0)
        if nd.child1 >= 0:
            st.append(nd.child1)
    return best


def _install_hull0_root(doc: BspV30Document, model_idx: int, new_root: int) -> None:
    """Install Hull 0 root obeying BOTH GoldSrc engine invariants:
      1. worldspawn (*0) MUST be rooted at nodes[0] (Mod_PointInLeaf / Mod_SetParent / R_RecursiveWorldNode).
      2. Every node reachable from headnode[0] MUST have index >= headnode[0] (PM_RecursiveHullCheck).
    """
    if new_root < 0:
        doc.models[model_idx].headnode[0] = new_root
        return
    old_root = doc.models[model_idx].headnode[0]
    if model_idx == 0:
        refs_zero = any(nd.child0 == 0 or nd.child1 == 0 for nd in doc.nodes)
        other_zero = any(md.headnode[0] == 0 for md in doc.models[1:])
        if not refs_zero and not other_zero:
            if new_root != 0:
                doc.nodes[0] = doc.nodes[new_root]
            doc.models[0].headnode[0] = 0
            return
    if old_root >= 0 and new_root != old_root:
        refs_old = any(nd.child0 == old_root or nd.child1 == old_root for nd in doc.nodes)
        other_old = any(mi != model_idx and md.headnode[0] == old_root for mi, md in enumerate(doc.models))
        if not refs_old and not other_old and _min_reachable_node(doc, new_root) >= old_root:
            doc.nodes[old_root] = doc.nodes[new_root]
            doc.models[model_idx].headnode[0] = old_root
            return
    if _min_reachable_node(doc, new_root) < new_root:
        new_root = _repack_node_subtree_preorder(doc, new_root)
    doc.models[model_idx].headnode[0] = new_root


def _install_clip_root(doc: BspV30Document, model_idx: int, hull_idx: int, new_root: int) -> None:
    """Install Hull 1..3 clipnode root obeying GoldSrc PM_RecursiveHullCheck invariant:
    every clipnode reachable from `model.headnode[hull_idx]` MUST have index >= `model.headnode[hull_idx]`!
    """
    if new_root < 0:
        doc.models[model_idx].headnode[hull_idx] = new_root
        return
    old_root = doc.models[model_idx].headnode[hull_idx]
    if old_root >= 0 and new_root != old_root:
        refs_old = any(cn.child0 == old_root or cn.child1 == old_root for cn in doc.clipnodes)
        other_old = any(
            (mi != model_idx or h != hull_idx) and md.headnode[h] == old_root
            for mi, md in enumerate(doc.models)
            for h in (1, 2, 3)
        )
        if not refs_old and not other_old and _min_reachable_clipnode(doc, new_root) >= old_root:
            doc.clipnodes[old_root] = doc.clipnodes[new_root]
            doc.models[model_idx].headnode[hull_idx] = old_root
            return
    if _min_reachable_clipnode(doc, new_root) < new_root:
        new_root = _repack_clipnode_subtree_preorder(doc, new_root)
    doc.models[model_idx].headnode[hull_idx] = new_root


# Backwards-compatible aliases
def _install_world_hull0_root(doc: BspV30Document, new_root: int) -> None:
    _install_hull0_root(doc, 0, new_root)


def _install_world_clip_root(doc: BspV30Document, hull_idx: int, new_root: int) -> None:
    _install_clip_root(doc, 0, hull_idx, new_root)


def _csg_hull0_with_polytope(
    doc: BspV30Document,
    model_idx: int,
    poly: ConvexPolytope,
    target_contents: int,
) -> None:
    """Apply exact CSG to Hull 0 (LUMP_NODES + LUMP_LEAVES) of `model_idx`."""
    if poly.is_empty or not (0 <= model_idx < len(doc.models)):
        return

    is_world = (model_idx == 0)
    pending_world_leaves: list[BspLeaf] = []
    pending_world_parents: list[int] = []
    # Placeholder negative leaf indices: -100000 - slot
    TEMP_BASE = 100000

    def _make_leaf(contents: int, region: ConvexPolytope, parent_li: int) -> int:
        if contents == CONTENTS_SOLID and doc.leafs and doc.leafs[0].contents == CONTENTS_SOLID:
            return -1  # leaf 0 is shared solid leaf!
        mn = (_clamp_i16(region.bmin[0]), _clamp_i16(region.bmin[1]), _clamp_i16(region.bmin[2]))
        mx = (_clamp_i16(region.bmax[0]), _clamp_i16(region.bmax[1]), _clamp_i16(region.bmax[2]))
        if is_world:
            fms, nms = 0, 0
            if 0 <= parent_li < len(doc.leafs) and doc.leafs[parent_li].contents != CONTENTS_SOLID:
                fms = doc.leafs[parent_li].firstmarksurface
                nms = doc.leafs[parent_li].nummarksurfaces
            slot = len(pending_world_leaves)
            pending_world_leaves.append(BspLeaf(contents, -1, mn, mx, fms, nms, (0, 0, 0, 0)))
            pending_world_parents.append(parent_li)
            return -(TEMP_BASE + slot + 1)
        li = doc.alloc_submodel_leaf(contents, mn, mx)
        return -(li + 1)

    def _build_node_chain(
        planes: Sequence[tuple[np.ndarray, float]],
        inside_child: int,
        outside_child: int,
        region: ConvexPolytope,
    ) -> int:
        if not planes:
            return inside_child
        mn = (_clamp_i16(region.bmin[0]), _clamp_i16(region.bmin[1]), _clamp_i16(region.bmin[2]))
        mx = (_clamp_i16(region.bmax[0]), _clamp_i16(region.bmax[1]), _clamp_i16(region.bmax[2]))
        cur = inside_child
        for n, d in reversed(planes):
            pnum, flipped = doc.intern_plane(float(n[0]), float(n[1]), float(n[2]), float(d))
            if not flipped:
                cur = doc.alloc_node(pnum, outside_child, cur, mn, mx, 0, 0)
            else:
                cur = doc.alloc_node(pnum, cur, outside_child, mn, mx, 0, 0)
        return cur

    def _rec(node_id: int, region: ConvexPolytope) -> int:
        if region.is_empty:
            return node_id
        if node_id < 0:
            li = -(node_id + 1)
            cur_cont = doc.leafs[li].contents if 0 <= li < len(doc.leafs) else CONTENTS_SOLID
            if cur_cont == target_contents:
                return node_id
            inside_leaf = _make_leaf(target_contents, region, li)
            return _build_node_chain(region.target_planes(), inside_leaf, node_id, region)

        nd = doc.nodes[node_id]
        pl = doc.planes[nd.planenum]
        n = np.array([pl.nx, pl.ny, pl.nz], dtype=np.float64)
        f_reg, b_reg = region.split(n, pl.dist)

        new_c0 = _rec(nd.child0, f_reg) if f_reg is not None else nd.child0
        new_c1 = _rec(nd.child1, b_reg) if b_reg is not None else nd.child1
        if new_c0 == nd.child0 and new_c1 == nd.child1:
            return node_id

        # Expand node bbox if needed and preserve original faces on this node
        mn = (
            min(nd.mins[0], _clamp_i16(region.bmin[0])),
            min(nd.mins[1], _clamp_i16(region.bmin[1])),
            min(nd.mins[2], _clamp_i16(region.bmin[2])),
        )
        mx = (
            max(nd.maxs[0], _clamp_i16(region.bmax[0])),
            max(nd.maxs[1], _clamp_i16(region.bmax[1])),
            max(nd.maxs[2], _clamp_i16(region.bmax[2])),
        )
        return doc.alloc_node(nd.planenum, new_c0, new_c1, mn, mx, nd.firstface, nd.numfaces)

    new_root = _rec(doc.models[model_idx].headnode[0], poly)
    _install_hull0_root(doc, model_idx, new_root)

    if is_world and pending_world_leaves:
        slot_map = _insert_worldspawn_leaves_and_repack_pvs(doc, pending_world_leaves, pending_world_parents)
        # Resolve placeholder negative leaf refs
        for nd in doc.nodes:
            if nd.child0 < -TEMP_BASE:
                slot = -(nd.child0 + 1) - TEMP_BASE
                nd.child0 = -(slot_map[slot] + 1)
            if nd.child1 < -TEMP_BASE:
                slot = -(nd.child1 + 1) - TEMP_BASE
                nd.child1 = -(slot_map[slot] + 1)


# ---------------------------------------------------------------------------
# Feature #1 (Karaulov): Clipnode Passage Carve / Solid Barrier Editor
# ---------------------------------------------------------------------------

def _compute_hull_box_for_operation(
    bmin: Sequence[float],
    bmax: Sequence[float],
    hull_idx: int,
    operation: str,
    carve_mode: str,
    pass_axis: str,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Compute exact Hull-space AABB for carving a passage or adding a solid barrier."""
    x0, y0, z0 = min(bmin[0], bmax[0]), min(bmin[1], bmax[1]), min(bmin[2], bmax[2])
    x1, y1, z1 = max(bmin[0], bmax[0]), max(bmin[1], bmax[1]), max(bmin[2], bmax[2])
    hx, hy, hz = HULL_HALF_EXTENTS[hull_idx]

    if operation == "add_solid_clip":
        # Minkowski sum: expand solid obstacle by player hull half-extents
        return (x0 - hx, y0 - hy, z0 - hz), (x1 + hx, y1 + hy, z1 + hz)

    # operation == "carve_passage"
    if carve_mode == "raw_hull_space" or hull_idx == 0:
        return (x0, y0, z0), (x1, y1, z1)

    # carve_mode == "player_tunnel":
    # Along the travel axis through a wall, expand by +hull_half so the wall's Minkowski apron
    # is cleanly pierced on both sides. Across the corridor width/height, keep player center inside
    # the visual opening if wide enough (or guarantee at least a 4-unit center channel so player fits!).
    if pass_axis == "auto":
        dx, dy, dz = x1 - x0, y1 - y0, z1 - z0
        # Thinnest horizontal dimension is typically the wall thickness being pierced!
        if dx <= dy and dx <= dz:
            axes = ("x",)
        elif dy <= dx and dy <= dz:
            axes = ("y",)
        else:
            axes = ("z",)
    elif pass_axis == "all":
        axes = ("x", "y", "z")
    else:
        axes = (pass_axis.lower(),)

    nx0, nx1 = (x0 - hx, x1 + hx) if "x" in axes else ((x0 + hx, x1 - hx) if (x1 - x0) > 2 * hx + 4.0 else (0.5 * (x0 + x1) - 2.0, 0.5 * (x0 + x1) + 2.0))
    ny0, ny1 = (y0 - hy, y1 + hy) if "y" in axes else ((y0 + hy, y1 - hy) if (y1 - y0) > 2 * hy + 4.0 else (0.5 * (y0 + y1) - 2.0, 0.5 * (y0 + y1) + 2.0))
    nz0, nz1 = (z0 - hz, z1 + hz) if "z" in axes else ((z0 + hz, z1 - hz) if (z1 - z0) > 2 * hz + 4.0 else (0.5 * (z0 + z1) - 2.0, 0.5 * (z0 + z1) + 2.0))
    return (nx0, ny0, nz0), (nx1, ny1, nz1)


def edit_bsp_clipnodes(
    bsp_path: str | Path,
    out_path: str | Path,
    *,
    operation: str = "carve_passage",    # "carve_passage" | "add_solid_clip"
    bmin: Sequence[float],
    bmax: Sequence[float],
    model_idx: int = 0,
    hulls: Sequence[int] = (1, 2, 3),
    carve_mode: str = "player_tunnel",   # "player_tunnel" | "raw_hull_space"
    pass_axis: str = "auto",             # "auto" | "x" | "y" | "z" | "all"
    also_edit_hull0: bool = False,
    create_backup: bool = True,
) -> dict[str, Any]:
    """Carve a walkable passage or add a solid invisible clip barrier directly into a GoldSrc .bsp!"""
    if operation not in ("carve_passage", "add_solid_clip"):
        raise ValueError(f"Неизвестная операция clipnode: {operation}")

    doc = BspV30Document.from_file(bsp_path)
    if not (0 <= model_idx < len(doc.models)):
        raise ValueError(f"model_idx={model_idx} вне диапазона (0..{len(doc.models) - 1}).")

    before_clipnodes = len(doc.clipnodes)
    before_nodes = len(doc.nodes)
    before_planes = len(doc.planes)
    cx = 0.5 * (float(bmin[0]) + float(bmax[0]))
    cy = 0.5 * (float(bmin[1]) + float(bmax[1]))
    cz = 0.5 * (float(bmin[2]) + float(bmax[2]))

    before_center = {
        h: doc.hull_point_contents(model_idx, h, cx, cy, cz) for h in (0, 1, 2, 3)
    }

    target_contents = CONTENTS_EMPTY if operation == "carve_passage" else CONTENTS_SOLID
    hull_boxes: dict[int, tuple[tuple[float, float, float], tuple[float, float, float]]] = {}

    for h in hulls:
        if h not in (1, 2, 3):
            continue
        hmin, hmax = _compute_hull_box_for_operation(bmin, bmax, h, operation, carve_mode, pass_axis)
        hull_boxes[h] = (hmin, hmax)
        poly = ConvexPolytope.from_aabb(hmin, hmax, is_target=True)
        old_head = doc.models[model_idx].headnode[h]
        new_head = csg_clipnode_with_polytope(doc, old_head, poly, target_contents)
        _install_clip_root(doc, model_idx, h, new_head)

    if also_edit_hull0:
        h0_min = (min(float(bmin[0]), float(bmax[0])), min(float(bmin[1]), float(bmax[1])), min(float(bmin[2]), float(bmax[2])))
        h0_max = (max(float(bmin[0]), float(bmax[0])), max(float(bmin[1]), float(bmax[1])), max(float(bmin[2]), float(bmax[2])))
        hull_boxes[0] = (h0_min, h0_max)
        _csg_hull0_with_polytope(doc, model_idx, ConvexPolytope.from_aabb(h0_min, h0_max, is_target=True), target_contents)

    after_center = {
        h: doc.hull_point_contents(model_idx, h, cx, cy, cz) for h in (0, 1, 2, 3)
    }
    compact_bsp_trees(doc)
    validation = validate_bsp_structure(doc)
    saved = doc.save(out_path, create_backup=create_backup)

    return {
        "out_path": str(saved),
        "operation": operation,
        "model_idx": model_idx,
        "hulls_edited": sorted(hull_boxes.keys()),
        "hull_boxes": {str(k): [list(v[0]), list(v[1])] for k, v in hull_boxes.items()},
        "center_point": [cx, cy, cz],
        "center_contents_before": before_center,
        "center_contents_after": after_center,
        "added_clipnodes": len(doc.clipnodes) - before_clipnodes,
        "added_nodes": len(doc.nodes) - before_nodes,
        "added_planes": len(doc.planes) - before_planes,
        "validation": validation,
    }


def carve_walkable_corridor(
    bsp_path: str | Path,
    out_path: str | Path,
    point_a: Sequence[float],
    point_b: Sequence[float],
    *,
    corridor_half_width: float = 24.0,
    corridor_half_height: float = 40.0,
    model_idx: int = 0,
    also_edit_hull0: bool = False,
    create_backup: bool = True,
) -> dict[str, Any]:
    """Carve a guaranteed walkable tunnel between two 3D player positions A -> B and verify with PM_RecursiveHullCheck!"""
    doc = BspV30Document.from_file(bsp_path)
    pa = np.asarray(point_a, dtype=np.float64)
    pb = np.asarray(point_b, dtype=np.float64)
    delta = pb - pa
    dist_ab = float(np.linalg.norm(delta))
    if dist_ab < 1.0:
        raise ValueError("Точки A и B слишком близко (< 1 юнита).")

    trace_before_h1 = doc.hull_trace_line(model_idx, 1, pa, pb)
    trace_before_h3 = doc.hull_trace_line(model_idx, 3, pa, pb)

    # Build oriented corridor box (OBB) aligned with A->B so diagonal corridors work cleanly!
    fwd = delta / dist_ab
    up_ref = np.array([0.0, 0.0, 1.0]) if abs(fwd[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    right = np.cross(fwd, up_ref)
    right /= max(1e-12, float(np.linalg.norm(right)))
    up = np.cross(right, fwd)
    up /= max(1e-12, float(np.linalg.norm(up)))

    center = 0.5 * (pa + pb)
    half_len = 0.5 * dist_ab + 8.0  # slight overlap into A and B open zones
    hw = max(4.0, float(corridor_half_width))
    hh = max(4.0, float(corridor_half_height))

    planes_raw: list[tuple[Sequence[float], float, bool]] = [
        (fwd, float(np.dot(fwd, center) + half_len), True),
        (-fwd, float(np.dot(-fwd, center) + half_len), True),
        (right, float(np.dot(right, center) + hw), True),
        (-right, float(np.dot(-right, center) + hw), True),
        (up, float(np.dot(up, center) + hh), True),
        (-up, float(np.dot(-up, center) + hh), True),
    ]
    poly = ConvexPolytope.from_halfspaces(planes_raw)
    before_clip = len(doc.clipnodes)

    for h in (1, 2, 3):
        nh = csg_clipnode_with_polytope(
            doc, doc.models[model_idx].headnode[h], poly, CONTENTS_EMPTY
        )
        _install_clip_root(doc, model_idx, h, nh)
    if also_edit_hull0:
        _csg_hull0_with_polytope(doc, model_idx, poly, CONTENTS_EMPTY)

    trace_after_h1 = doc.hull_trace_line(model_idx, 1, pa, pb)
    trace_after_h3 = doc.hull_trace_line(model_idx, 3, pa, pb)
    compact_bsp_trees(doc)
    validation = validate_bsp_structure(doc)
    saved = doc.save(out_path, create_backup=create_backup)

    return {
        "out_path": str(saved),
        "point_a": [float(v) for v in pa],
        "point_b": [float(v) for v in pb],
        "distance_units": round(dist_ab, 2),
        "trace_before_standing": trace_before_h1,
        "trace_after_standing": trace_after_h1,
        "trace_before_crouch": trace_before_h3,
        "trace_after_crouch": trace_after_h3,
        "walkable_standing": not trace_after_h1["hit"],
        "walkable_crouch": not trace_after_h3["hit"],
        "added_clipnodes": len(doc.clipnodes) - before_clip,
        "validation": validation,
    }


def render_clipnode_slice_rgba(
    doc: BspV30Document,
    *,
    model_idx: int = 0,
    hull_idx: int = 1,
    z_level: float = 0.0,
    width: int = 512,
    height: int = 512,
    bounds_xy: tuple[float, float, float, float] | None = None,
    highlight_boxes: Sequence[tuple[tuple[float, float, float, float], tuple[int, int, int, int]]] = (),
) -> tuple[np.ndarray, tuple[float, float, float, float]]:
    """Render a fast 2D horizontal slice of Hull 0..3 contents at `z_level` for interactive visual editing."""
    if bounds_xy is None:
        md = doc.models[model_idx] if 0 <= model_idx < len(doc.models) else None
        if md is not None:
            x0, x1 = md.mins[0] - 64.0, md.maxs[0] + 64.0
            y0, y1 = md.mins[1] - 64.0, md.maxs[1] + 64.0
        else:
            x0, x1, y0, y1 = -2048.0, 2048.0, -2048.0, 2048.0
    else:
        x0, x1, y0, y1 = bounds_xy

    xs = np.linspace(x0, x1, width, dtype=np.float64)
    ys = np.linspace(y1, y0, height, dtype=np.float64)  # top = +Y

    # Vectorized BSP tree walk for blazing-fast 512x512 preview!
    gx, gy = np.meshgrid(xs, ys)
    px = gx.ravel()
    py = gy.ravel()
    n_pts = px.size
    head = doc.models[model_idx].headnode[hull_idx] if 0 <= model_idx < len(doc.models) else CONTENTS_EMPTY
    cur = np.full(n_pts, head, dtype=np.int32)

    if doc.planes and ((hull_idx == 0 and doc.nodes) or (hull_idx > 0 and doc.clipnodes)):
        pl_nx = np.array([p.nx for p in doc.planes], dtype=np.float64)
        pl_ny = np.array([p.ny for p in doc.planes], dtype=np.float64)
        pl_nz = np.array([p.nz for p in doc.planes], dtype=np.float64)
        pl_d = np.array([p.dist for p in doc.planes], dtype=np.float64)
        if hull_idx == 0:
            nd_p = np.array([n.planenum for n in doc.nodes], dtype=np.int32)
            nd_c0 = np.array([n.child0 for n in doc.nodes], dtype=np.int32)
            nd_c1 = np.array([n.child1 for n in doc.nodes], dtype=np.int32)
            lf_c = np.array([l.contents for l in doc.leafs], dtype=np.int32)
        else:
            nd_p = np.array([c.planenum for c in doc.clipnodes], dtype=np.int32)
            nd_c0 = np.array([c.child0 for c in doc.clipnodes], dtype=np.int32)
            nd_c1 = np.array([c.child1 for c in doc.clipnodes], dtype=np.int32)
            lf_c = None

        n_nd_arr = len(nd_p)
        n_pl_arr = len(pl_nx)
        active = np.flatnonzero((cur >= 0) & (cur < n_nd_arr))
        for _ in range(4096):
            if active.size == 0:
                break
            nodes_a = cur[active]
            pnums = nd_p[nodes_a]
            valid_p = (pnums >= 0) & (pnums < n_pl_arr)
            if not np.all(valid_p):
                cur[active[~valid_p]] = CONTENTS_SOLID
                active = active[valid_p]
                if active.size == 0:
                    break
                nodes_a = cur[active]
                pnums = nd_p[nodes_a]
            d = pl_nx[pnums] * px[active] + pl_ny[pnums] * py[active] + pl_nz[pnums] * z_level - pl_d[pnums]
            nxt = np.where(d >= 0.0, nd_c0[nodes_a], nd_c1[nodes_a])
            cur[active] = nxt
            active = active[(nxt >= 0) & (nxt < n_nd_arr)]

        if hull_idx == 0 and lf_c is not None:
            leaf_mask = cur < 0
            leaf_idx = -(cur[leaf_mask] + 1)
            leaf_idx = np.clip(leaf_idx, 0, max(0, len(lf_c) - 1))
            cur[leaf_mask] = lf_c[leaf_idx]

    grid = cur.reshape(height, width)
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[:, :, 3] = 255
    # Empty = walkable dark emerald; Solid = crimson; Water = steel blue; Sky = cyan
    rgba[grid == CONTENTS_EMPTY, :3] = (24, 54, 42)
    rgba[grid == CONTENTS_SOLID, :3] = (140, 38, 44)
    rgba[grid == CONTENTS_WATER, :3] = (34, 88, 152)
    rgba[grid == CONTENTS_SKY, :3] = (46, 130, 165)
    rgba[(grid != CONTENTS_EMPTY) & (grid != CONTENTS_SOLID) & (grid != CONTENTS_WATER) & (grid != CONTENTS_SKY), :3] = (165, 118, 36)

    # Highlight edges between solid and empty for crisp visual wall lines
    solid_mask = (grid == CONTENTS_SOLID)
    edge = np.zeros_like(solid_mask)
    edge[:-1, :] |= (solid_mask[:-1, :] != solid_mask[1:, :])
    edge[:, :-1] |= (solid_mask[:, :-1] != solid_mask[:, 1:])
    rgba[edge, :3] = (235, 192, 92)

    # Optional overlay boxes (xmin, xmax, ymin, ymax)
    dx = max(1e-6, x1 - x0)
    dy = max(1e-6, y1 - y0)
    for (bx0, bx1, by0, by1), col in highlight_boxes:
        ix0 = max(0, min(width - 1, int((min(bx0, bx1) - x0) / dx * (width - 1))))
        ix1 = max(0, min(width - 1, int((max(bx0, bx1) - x0) / dx * (width - 1))))
        iy0 = max(0, min(height - 1, int((y1 - max(by0, by1)) / dy * (height - 1))))
        iy1 = max(0, min(height - 1, int((y1 - min(by0, by1)) / dy * (height - 1))))
        if ix1 > ix0 and iy1 > iy0:
            alpha = col[3] / 255.0
            for ch in range(3):
                rgba[iy0:iy1 + 1, ix0:ix1 + 1, ch] = (
                    rgba[iy0:iy1 + 1, ix0:ix1 + 1, ch] * (1.0 - alpha) + col[ch] * alpha
                ).astype(np.uint8)
            rgba[iy0, ix0:ix1 + 1, :3] = col[:3]
            rgba[iy1, ix0:ix1 + 1, :3] = col[:3]
            rgba[iy0:iy1 + 1, ix0, :3] = col[:3]
            rgba[iy0:iy1 + 1, ix1, :3] = col[:3]

    return rgba, (x0, x1, y0, y1)


# ---------------------------------------------------------------------------
# Feature #2 (Karaulov): MDL -> BSP Nodes & Clipnodes Recovery
# ---------------------------------------------------------------------------

def _euler_to_matrix_goldsrc(pitch_deg: float, yaw_deg: float, roll_deg: float) -> np.ndarray:
    """Exact GoldSrc AngleVectors rotation matrix (angles = pitch, yaw, roll in degrees)."""
    sp, cp = math.sin(math.radians(pitch_deg)), math.cos(math.radians(pitch_deg))
    sy, cy = math.sin(math.radians(yaw_deg)), math.cos(math.radians(yaw_deg))
    sr, cr = math.sin(math.radians(roll_deg)), math.cos(math.radians(roll_deg))
    # forward = (cp*cy, cp*sy, -sp)
    # right   = (-sr*sp*cy + cr*sy, -sr*sp*sy - cr*cy, -sr*cp) -> left = -right
    # up      = (cr*sp*cy + sr*sy, cr*sp*sy - sr*cy, cr*cp)
    fwd = np.array([cp * cy, cp * sy, -sp], dtype=np.float64)
    left = np.array([sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, sr * cp], dtype=np.float64)
    up = np.array([cr * sp * cy + sr * sy, cr * sp * sy - sr * cy, cr * cp], dtype=np.float64)
    return np.column_stack([fwd, left, up])


def _convex_planes_from_points(
    pts: np.ndarray,
    max_planes: int = 24,
) -> list[tuple[np.ndarray, float]]:
    """Compute outward convex hull half-spaces (n·x <= d) + GoldSrc axial bevel planes from a 3D point cloud."""
    if len(pts) < 4:
        return []
    vmin = pts.min(axis=0)
    vmax = pts.max(axis=0)
    span = vmax - vmin
    if float(np.min(span)) < 0.25:
        # Flat/thin mesh: thicken slightly to 1u so hull is non-degenerate
        for ax in range(3):
            if span[ax] < 0.5:
                vmin[ax] -= 0.5
                vmax[ax] += 0.5
        return [
            (np.array([1.0, 0.0, 0.0]), float(vmax[0])),
            (np.array([-1.0, 0.0, 0.0]), float(-vmin[0])),
            (np.array([0.0, 1.0, 0.0]), float(vmax[1])),
            (np.array([0.0, -1.0, 0.0]), float(-vmin[1])),
            (np.array([0.0, 0.0, 1.0]), float(vmax[2])),
            (np.array([0.0, 0.0, -1.0]), float(-vmin[2])),
        ]

    try:
        from scipy.spatial import ConvexHull
        hull = ConvexHull(pts)
        # equations rows are [nx, ny, nz, offset] with n·x + offset <= 0 -> n·x <= -offset
        raw_planes: list[tuple[np.ndarray, float, float]] = []
        # Measure approximate face area per simplex to prioritize largest structural planes
        for simp, eq in zip(hull.simplices, hull.equations):
            n = np.asarray(eq[:3], dtype=np.float64)
            ln = float(np.linalg.norm(n))
            if ln < 1e-12:
                continue
            n /= ln
            d = float(-eq[3]) / ln
            tri = pts[simp]
            area = 0.5 * float(np.linalg.norm(np.cross(tri[1] - tri[0], tri[2] - tri[0])))
            raw_planes.append((n, d, area))
    except Exception:
        return [
            (np.array([1.0, 0.0, 0.0]), float(vmax[0])),
            (np.array([-1.0, 0.0, 0.0]), float(-vmin[0])),
            (np.array([0.0, 1.0, 0.0]), float(vmax[1])),
            (np.array([0.0, -1.0, 0.0]), float(-vmin[1])),
            (np.array([0.0, 0.0, 1.0]), float(vmax[2])),
            (np.array([0.0, 0.0, -1.0]), float(-vmin[2])),
        ]

    # Merge nearly coplanar normals (keep maximal outward support distance so hull stays conservative!)
    raw_planes.sort(key=lambda item: item[2], reverse=True)
    cos_thresh = math.cos(math.radians(8.0))
    kept: list[tuple[np.ndarray, float]] = []
    for n, d, _area in raw_planes:
        merged = False
        for i, (kn, kd) in enumerate(kept):
            if float(np.dot(n, kn)) >= cos_thresh:
                # Recompute conservative support dist along kn over all vertices
                sup_d = float(np.max(pts @ kn))
                kept[i] = (kn, max(kd, sup_d))
                merged = True
                break
        if not merged:
            sup_d = float(np.max(pts @ n))
            kept.append((n, max(d, sup_d)))
            if len(kept) >= max(6, max_planes - 6):
                break

    # Always include the 6 exact GoldSrc axial bevel planes
    return add_axial_bevel_planes(kept, pts)


def _extract_mdl_point_clusters(
    mdl_path: str | Path,
    *,
    origin: Sequence[float] = (0.0, 0.0, 0.0),
    angles_deg: Sequence[float] = (0.0, 0.0, 0.0),
    scale: float = 1.0,
    decomposition: str = "convex_hull",  # "convex_hull" | "per_bodypart" | "aabb"
) -> list[np.ndarray]:
    """Extract StudioSetupBones-skinned world-transformed vertex clusters from a GoldSrc .mdl model."""
    mdl = parse_mdl(mdl_path, decode_animations=False)
    rot = _euler_to_matrix_goldsrc(float(angles_deg[0]), float(angles_deg[1]), float(angles_deg[2]))
    org = np.asarray(origin, dtype=np.float64)
    sc = float(scale)

    # Compute exact GoldSrc bone world matrices at sequence 0 frame 0 (or bind pose fallback)
    bone_mats: np.ndarray | None = None
    if mdl.bones:
        parents = [int(b.parent) for b in mdl.bones]
        try:
            poses = decode_poses(mdl, 0, frames=1) if mdl.sequences else bind_pose(mdl)[None]
        except Exception:
            poses = bind_pose(mdl)[None]
        bone_mats = world_matrices(poses, parents)[0]  # (B, 3, 4)

    clusters: list[np.ndarray] = []
    all_pts: list[np.ndarray] = []
    for bp in mdl.bodyparts:
        if not bp.submodels:
            continue
        sub = bp.submodels[0]
        if sub.numtris == 0:
            for cand_sm in bp.submodels:
                if cand_sm.numtris > 0:
                    sub = cand_sm
                    break
        bp_pts: list[np.ndarray] = []
        for mesh in sub.meshes:
            if mesh.positions is None or len(mesh.positions) < 3:
                continue
            v = np.asarray(mesh.positions, dtype=np.float64)
            if bone_mats is not None and mesh.vert_bones is not None and len(mesh.vert_bones) == len(v):
                vb = np.clip(np.asarray(mesh.vert_bones, dtype=np.int32), 0, len(bone_mats) - 1)
                R = bone_mats[vb, :, :3]
                T = bone_mats[vb, :, 3]
                v = np.einsum("nij,nj->ni", R, v) + T
            vw = (v * sc) @ rot.T + org
            bp_pts.append(vw)
        if bp_pts:
            bp_arr = np.vstack(bp_pts)
            all_pts.append(bp_arr)
            if decomposition == "per_bodypart":
                clusters.append(bp_arr)

    if not all_pts:
        raise ValueError(f"В модели .mdl нет геометрии вершин: {mdl_path}")

    if decomposition == "per_bodypart" and len(clusters) >= 1:
        return clusters
    return [np.vstack(all_pts)]


def _build_hull0_submodel_from_polytopes(
    doc: BspV30Document,
    polys: Sequence[ConvexPolytope],
) -> tuple[int, int, int, tuple[float, float, float], tuple[float, float, float]]:
    """Build Hull 0 (LUMP_NODES + LUMP_LEAVES + invisible CLIP faces) for a convex or multi-convex submodel.

    Returns (headnode0, firstface, numfaces, mins, maxs).
    """
    valid = [p for p in polys if not p.is_empty]
    if not valid:
        raise ValueError("Пустой набор выпуклых политопов для построения Hull 0.")

    # Compute overall bounds
    gmin = np.min(np.vstack([p.bmin for p in valid]), axis=0)
    gmax = np.max(np.vstack([p.bmax for p in valid]), axis=0)
    mn_i = (_clamp_i16(gmin[0]), _clamp_i16(gmin[1]), _clamp_i16(gmin[2]))
    mx_i = (_clamp_i16(gmax[0]), _clamp_i16(gmax[1]), _clamp_i16(gmax[2]))

    # Ensure a solid leaf (leaf 0) and an empty leaf exist
    solid_leaf_ref = -1 if (doc.leafs and doc.leafs[0].contents == CONTENTS_SOLID) else -(doc.alloc_submodel_leaf(CONTENTS_SOLID, mn_i, mx_i) + 1)
    empty_leaf_ref = -(doc.alloc_submodel_leaf(CONTENTS_EMPTY, mn_i, mx_i) + 1)

    # Start with single-convex Hull 0 tree from first polytope, then union any additional polytopes!
    def _poly_to_node_chain(poly: ConvexPolytope, out_child: int) -> int:
        cur = solid_leaf_ref
        pmn = (_clamp_i16(poly.bmin[0]), _clamp_i16(poly.bmin[1]), _clamp_i16(poly.bmin[2]))
        pmx = (_clamp_i16(poly.bmax[0]), _clamp_i16(poly.bmax[1]), _clamp_i16(poly.bmax[2]))
        for n, d in reversed(poly.target_planes()):
            pnum, flipped = doc.intern_plane(float(n[0]), float(n[1]), float(n[2]), float(d))
            if not flipped:
                cur = doc.alloc_node(pnum, out_child, cur, pmn, pmx, 0, 0)
            else:
                cur = doc.alloc_node(pnum, cur, out_child, pmn, pmx, 0, 0)
        return cur

    root0 = _poly_to_node_chain(valid[0], empty_leaf_ref)
    for extra_poly in valid[1:]:
        # Union extra convex polytope into Hull 0 tree via exact CSG
        def _union_h0(node_id: int, region: ConvexPolytope) -> int:
            if region.is_empty:
                return node_id
            if node_id < 0:
                li = -(node_id + 1)
                if 0 <= li < len(doc.leafs) and doc.leafs[li].contents == CONTENTS_SOLID:
                    return node_id
                return _poly_to_node_chain(region, node_id)
            nd = doc.nodes[node_id]
            pl = doc.planes[nd.planenum]
            n = np.array([pl.nx, pl.ny, pl.nz], dtype=np.float64)
            f_reg, b_reg = region.split(n, pl.dist)
            nc0 = _union_h0(nd.child0, f_reg) if f_reg is not None else nd.child0
            nc1 = _union_h0(nd.child1, b_reg) if b_reg is not None else nd.child1
            if nc0 == nd.child0 and nc1 == nd.child1:
                return node_id
            return doc.alloc_node(
                nd.planenum, nc0, nc1,
                (min(nd.mins[0], mn_i[0]), min(nd.mins[1], mn_i[1]), min(nd.mins[2], mn_i[2])),
                (max(nd.maxs[0], mx_i[0]), max(nd.maxs[1], mx_i[1]), max(nd.maxs[2], mx_i[2])),
                nd.firstface, nd.numfaces,
            )
        root0 = _union_h0(root0, extra_poly)

    return root0, 0, 0, (float(gmin[0]), float(gmin[1]), float(gmin[2])), (float(gmax[0]), float(gmax[1]), float(gmax[2]))


def list_bsp_mdl_entities(bsp_path: str | Path) -> list[dict[str, Any]]:
    """List entities in a GoldSrc .bsp that reference `.mdl` models (cycler, env_model, etc.)."""
    doc = BspV30Document.from_file(bsp_path)
    ents = parse_bsp_entities(doc.entities_text)
    found: list[dict[str, Any]] = []
    for idx, pairs in enumerate(ents):
        mdl = _ent_get(pairs, "model", "").strip()
        if not mdl.lower().endswith(".mdl"):
            continue
        org_s = _ent_get(pairs, "origin", "0 0 0").split()
        ang_s = _ent_get(pairs, "angles", "").split()
        try:
            org = [float(org_s[0]), float(org_s[1]), float(org_s[2])] if len(org_s) >= 3 else [0.0, 0.0, 0.0]
        except ValueError:
            org = [0.0, 0.0, 0.0]
        try:
            if len(ang_s) >= 3:
                ang = [float(ang_s[0]), float(ang_s[1]), float(ang_s[2])]
            else:
                yaw = float(_ent_get(pairs, "angle", "0").split()[0])
                ang = [0.0, yaw, 0.0]
        except ValueError:
            ang = [0.0, 0.0, 0.0]
        found.append({
            "entity_index": idx,
            "classname": _ent_get(pairs, "classname", ""),
            "model": mdl,
            "origin": org,
            "angles": ang,
            "targetname": _ent_get(pairs, "targetname", ""),
        })
    return found


def build_mdl_bsp_collider(
    bsp_path: str | Path,
    mdl_path: str | Path,
    out_path: str | Path,
    *,
    origin: Sequence[float] = (0.0, 0.0, 0.0),
    angles_deg: Sequence[float] = (0.0, 0.0, 0.0),
    scale: float = 1.0,
    decomposition: str = "convex_hull",        # "convex_hull" | "per_bodypart" | "aabb"
    mode: str = "bake_into_worldspawn",        # "bake_into_worldspawn" | "new_submodel_func_wall" | "rebuild_existing_submodel"
    target_model_idx: int = 0,
    max_planes_per_part: int = 24,
    also_build_hull0: bool = True,
    create_backup: bool = True,
) -> dict[str, Any]:
    """Reconstruct exact GoldSrc BSP Hull 0/1/2/3 nodes & clipnodes for an imported `.mdl` model!"""
    doc = BspV30Document.from_file(bsp_path)
    clusters = _extract_mdl_point_clusters(
        mdl_path, origin=origin, angles_deg=angles_deg, scale=scale, decomposition=decomposition
    )

    before_clip = len(doc.clipnodes)
    before_nodes = len(doc.nodes)
    before_planes = len(doc.planes)

    # Build base unexpanded convex half-spaces per cluster
    cluster_planes: list[list[tuple[np.ndarray, float]]] = []
    for pts in clusters:
        if decomposition == "aabb":
            vmin, vmax = pts.min(axis=0), pts.max(axis=0)
            pls = [
                (np.array([1.0, 0.0, 0.0]), float(vmax[0])),
                (np.array([-1.0, 0.0, 0.0]), float(-vmin[0])),
                (np.array([0.0, 1.0, 0.0]), float(vmax[1])),
                (np.array([0.0, -1.0, 0.0]), float(-vmin[1])),
                (np.array([0.0, 0.0, 1.0]), float(vmax[2])),
                (np.array([0.0, 0.0, -1.0]), float(-vmin[2])),
            ]
        else:
            pls = _convex_planes_from_points(pts, max_planes=max_planes_per_part)
        cluster_planes.append(pls)

    all_pts = np.vstack(clusters)
    bbox_min = all_pts.min(axis=0)
    bbox_max = all_pts.max(axis=0)
    center = 0.5 * (bbox_min + bbox_max)

    # Build Hull 0 polytopes (unexpanded) + Hull 1/2/3 Minkowski-expanded polytopes
    hull0_polys = [
        ConvexPolytope.from_halfspaces([(n, d, True) for n, d in pls])
        for pls in cluster_planes
    ]
    hull_polys: dict[int, list[ConvexPolytope]] = {}
    for h in (1, 2, 3):
        hull_polys[h] = [
            ConvexPolytope.from_halfspaces([(n, d, True) for n, d in expand_planes_for_hull(pls, h)])
            for pls in cluster_planes
        ]

    created_model_idx: int | None = None
    if mode == "bake_into_worldspawn":
        for h in (1, 2, 3):
            for poly in hull_polys[h]:
                nh = csg_clipnode_with_polytope(
                    doc, doc.models[0].headnode[h], poly, CONTENTS_SOLID
                )
                _install_world_clip_root(doc, h, nh)
        if also_build_hull0:
            for poly in hull0_polys:
                _csg_hull0_with_polytope(doc, 0, poly, CONTENTS_SOLID)
        target_mi = 0

    elif mode in ("new_submodel_func_wall", "rebuild_existing_submodel"):
        # Build fresh Hull 0..3 trees for this brush submodel
        head0, ff, nf, mn, mx = _build_hull0_submodel_from_polytopes(doc, hull0_polys)
        heads = [head0, CONTENTS_EMPTY, CONTENTS_EMPTY, CONTENTS_EMPTY]
        for h in (1, 2, 3):
            cur_h = CONTENTS_EMPTY
            for poly in hull_polys[h]:
                if cur_h == CONTENTS_EMPTY:
                    cur_h = build_clipnode_chain_from_planes(doc, poly.target_planes(), CONTENTS_SOLID, CONTENTS_EMPTY)
                else:
                    cur_h = csg_clipnode_with_polytope(doc, cur_h, poly, CONTENTS_SOLID)
            heads[h] = cur_h

        if mode == "new_submodel_func_wall":
            if len(doc.models) >= MAX_MAP_MODELS:
                raise ValueError(f"Превышен лимит GoldSrc MAX_MAP_MODELS ({MAX_MAP_MODELS}).")
            created_model_idx = len(doc.models)
            heads[0] = _repack_node_subtree_preorder(doc, heads[0]) if _min_reachable_node(doc, heads[0]) < heads[0] else heads[0]
            for h in (1, 2, 3):
                if heads[h] >= 0 and _min_reachable_clipnode(doc, heads[h]) < heads[h]:
                    heads[h] = _repack_clipnode_subtree_preorder(doc, heads[h])
            doc.models.append(BspModel(
                mins=mn, maxs=mx, origin=(0.0, 0.0, 0.0),
                headnode=heads, visleafs=0, firstface=ff, numfaces=nf,
            ))
            # Add invisible solid func_wall referencing *N
            ents = parse_bsp_entities(doc.entities_text)
            ents.append([
                ("classname", "func_wall"),
                ("model", f"*{created_model_idx}"),
                ("rendermode", "2"),
                ("renderamt", "0"),
                ("sparta_mdl_collider", Path(mdl_path).name),
            ])
            doc.entities_text = serialize_bsp_entities(ents).rstrip(b"\x00").decode("latin-1", errors="replace")
            target_mi = created_model_idx
        else:
            if not (1 <= target_model_idx < len(doc.models)):
                raise ValueError(f"target_model_idx={target_model_idx} должен быть в 1..{len(doc.models) - 1}.")
            md = doc.models[target_model_idx]
            md.headnode = heads
            md.mins = mn
            md.maxs = mx
            target_mi = target_model_idx
    else:
        raise ValueError(f"Неизвестный режим mode={mode}")

    # Verify center point is solid on all 4 hulls
    center_solid = {
        h: doc.hull_point_contents(target_mi, h, float(center[0]), float(center[1]), float(center[2]))
        for h in (0, 1, 2, 3)
    }
    compact_bsp_trees(doc)
    validation = validate_bsp_structure(doc)
    saved = doc.save(out_path, create_backup=create_backup)

    return {
        "out_path": str(saved),
        "mdl_name": Path(mdl_path).name,
        "mode": mode,
        "decomposition": decomposition,
        "convex_parts": len(cluster_planes),
        "target_model_idx": target_mi,
        "created_model_idx": created_model_idx,
        "bbox_min": [round(float(v), 2) for v in bbox_min],
        "bbox_max": [round(float(v), 2) for v in bbox_max],
        "center_contents": center_solid,
        "added_clipnodes": len(doc.clipnodes) - before_clip,
        "added_nodes": len(doc.nodes) - before_nodes,
        "added_planes": len(doc.planes) - before_planes,
        "validation": validation,
    }


def rebuild_submodel_bsp_hulls(
    bsp_path: str | Path,
    out_path: str | Path,
    model_idx: int,
    *,
    max_planes: int = 32,
    create_backup: bool = True,
) -> dict[str, Any]:
    """Rebuild missing/damaged Hull 0/1/2/3 nodes & clipnodes of an existing BSP brush submodel `*N` from its own faces."""
    doc = BspV30Document.from_file(bsp_path)
    if not (1 <= model_idx < len(doc.models)):
        raise ValueError(f"model_idx={model_idx} должен быть сабмоделью (1..{len(doc.models) - 1}).")
    md = doc.models[model_idx]
    pts_list: list[tuple[float, float, float]] = []
    for fi in range(md.firstface, md.firstface + md.numfaces):
        fc = doc.faces[fi]
        for ei in range(fc.numedges):
            se = doc.surfedges[fc.firstedge + ei]
            e = doc.edges[abs(se)]
            vi = e[0] if se >= 0 else e[1]
            pts_list.append(doc.verts[vi])
    if len(pts_list) < 4:
        raise ValueError(f"У сабмодели *{model_idx} недостаточно вершин граней ({len(pts_list)}).")

    pts = np.asarray(pts_list, dtype=np.float64)
    pls = _convex_planes_from_points(pts, max_planes=max_planes)
    before_clip = len(doc.clipnodes)
    before_nodes = len(doc.nodes)

    hull0_poly = ConvexPolytope.from_halfspaces([(n, d, True) for n, d in pls])
    head0, _ff, _nf, mn, mx = _build_hull0_submodel_from_polytopes(doc, [hull0_poly])
    heads = [head0, CONTENTS_EMPTY, CONTENTS_EMPTY, CONTENTS_EMPTY]
    for h in (1, 2, 3):
        exp = expand_planes_for_hull(pls, h)
        hp = ConvexPolytope.from_halfspaces([(n, d, True) for n, d in exp])
        heads[h] = build_clipnode_chain_from_planes(doc, hp.target_planes(), CONTENTS_SOLID, CONTENTS_EMPTY)

    md.headnode = heads
    md.mins = mn
    md.maxs = mx
    compact_bsp_trees(doc)
    validation = validate_bsp_structure(doc)
    saved = doc.save(out_path, create_backup=create_backup)

    return {
        "out_path": str(saved),
        "model_idx": model_idx,
        "rebuilt_headnodes": heads,
        "added_clipnodes": len(doc.clipnodes) - before_clip,
        "added_nodes": len(doc.nodes) - before_nodes,
        "validation": validation,
    }


# ---------------------------------------------------------------------------
# Feature #3 (Karaulov): Exact BSP Model Merger (*A + *B and *N -> worldspawn)
# ---------------------------------------------------------------------------

def _parse_origin_str(s: str) -> tuple[float, float, float]:
    parts = s.split()
    if len(parts) >= 3:
        try:
            return float(parts[0]), float(parts[1]), float(parts[2])
        except ValueError:
            pass
    return 0.0, 0.0, 0.0


def _entity_origin_for_model(ents: list[list[tuple[str, str]]], model_idx: int) -> tuple[float, float, float]:
    tag = f"*{model_idx}"
    for pairs in ents:
        if _ent_get(pairs, "model", "").strip() == tag:
            return _parse_origin_str(_ent_get(pairs, "origin", ""))
    return 0.0, 0.0, 0.0


def _clone_clipnode_subtree_shifted(
    src_doc: BspV30Document,
    dst_doc: BspV30Document,
    root: int,
    offset: tuple[float, float, float],
) -> int:
    """Clone a clipnode subtree from `src_doc` into `dst_doc`, shifting planes by `offset`."""
    ox, oy, oz = offset
    memo: dict[int, int] = {}

    def _rec(node_id: int) -> int:
        if node_id < 0:
            return node_id
        hit = memo.get(node_id)
        if hit is not None:
            return hit
        cn = src_doc.clipnodes[node_id]
        pl = src_doc.planes[cn.planenum]
        new_dist = pl.dist + pl.nx * ox + pl.ny * oy + pl.nz * oz
        new_pnum, flipped = dst_doc.intern_plane(pl.nx, pl.ny, pl.nz, new_dist)
        c0 = _rec(cn.child0)
        c1 = _rec(cn.child1)
        if flipped:
            c0, c1 = c1, c0
        new_id = dst_doc.alloc_clipnode(new_pnum, c0, c1)
        memo[node_id] = new_id
        return new_id

    return _rec(root)


def _merge_textures_lump(dst_doc: BspV30Document, src_doc: BspV30Document) -> dict[int, int]:
    """Merge `src_doc.textures_raw` miptex records into `dst_doc.textures_raw` (deduplicating by name).

    Returns mapping `{src_miptex_idx: dst_miptex_idx}`.
    """
    def _unpack_miptex_list(raw: bytes) -> list[tuple[str, bytes | None]]:
        if len(raw) < 4:
            return []
        count = struct.unpack_from("<I", raw, 0)[0]
        offsets = [struct.unpack_from("<i", raw, 4 + i * 4)[0] for i in range(count)]
        # Sort valid offsets to determine exact blob lengths cleanly
        valid_sorted = sorted(o for o in offsets if o >= 0)
        next_map: dict[int, int] = {}
        for k, o in enumerate(valid_sorted):
            next_map[o] = valid_sorted[k + 1] if k + 1 < len(valid_sorted) else len(raw)
        entries: list[tuple[str, bytes | None]] = []
        for o in offsets:
            if o < 0 or o + 40 > len(raw):
                entries.append(("", None))
            else:
                blob = raw[o : next_map[o]]
                nm = blob[:16].split(b"\x00", 1)[0].decode("latin-1", errors="replace").strip().lower()
                entries.append((nm, blob))
        return entries

    dst_entries = _unpack_miptex_list(dst_doc.textures_raw)
    src_entries = _unpack_miptex_list(src_doc.textures_raw)

    name_to_idx: dict[str, int] = {}
    for i, (nm, blob) in enumerate(dst_entries):
        if nm and blob is not None and nm not in name_to_idx:
            name_to_idx[nm] = i

    remap: dict[int, int] = {}
    for si, (nm, blob) in enumerate(src_entries):
        if nm and nm in name_to_idx:
            remap[si] = name_to_idx[nm]
        else:
            di = len(dst_entries)
            dst_entries.append((nm, blob))
            if nm and blob is not None:
                name_to_idx[nm] = di
            remap[si] = di

    # Repack LUMP_TEXTURES with 4-byte aligned offsets
    n = len(dst_entries)
    hdr_size = 4 + 4 * n
    buf = bytearray(hdr_size)
    struct.pack_into("<I", buf, 0, n)
    for i, (_nm, blob) in enumerate(dst_entries):
        if blob is None:
            struct.pack_into("<i", buf, 4 + i * 4, -1)
        else:
            while len(buf) % 4 != 0:
                buf.append(0)
            struct.pack_into("<i", buf, 4 + i * 4, len(buf))
            buf.extend(blob)
    dst_doc.textures_raw = bytes(buf)
    return remap


def _clone_model_faces_shifted(
    src_doc: BspV30Document,
    dst_doc: BspV30Document,
    src_model_idx: int,
    offset: tuple[float, float, float],
    miptex_remap: dict[int, int] | None,
    light_base_ofs: int,
) -> tuple[dict[int, int], list[int]]:
    """Copy all faces (plus vertices, edges, surfedges, planes, texinfo) of `src_model_idx`
    into `dst_doc`, shifted by `offset`.

    Returns `(face_idx_map: {src_face_idx: dst_face_idx}, new_dst_face_indices)`.
    """
    ox, oy, oz = offset
    md = src_doc.models[src_model_idx]
    vert_map: dict[int, int] = {}
    ti_map: dict[int, int] = {}
    face_map: dict[int, int] = {}
    new_faces: list[int] = []

    def _copy_vert(svi: int) -> int:
        hit = vert_map.get(svi)
        if hit is not None:
            return hit
        vx, vy, vz = src_doc.verts[svi]
        dvi = len(dst_doc.verts)
        dst_doc.verts.append((vx + ox, vy + oy, vz + oz))
        vert_map[svi] = dvi
        return dvi

    def _copy_texinfo(sti: int) -> int:
        hit = ti_map.get(sti)
        if hit is not None:
            return hit
        ti = src_doc.texinfo[sti]
        new_s = ti.s_shift - (ti.s_vec[0] * ox + ti.s_vec[1] * oy + ti.s_vec[2] * oz)
        new_t = ti.t_shift - (ti.t_vec[0] * ox + ti.t_vec[1] * oy + ti.t_vec[2] * oz)
        mt = miptex_remap[ti.miptex] if (miptex_remap is not None and ti.miptex in miptex_remap) else ti.miptex
        dti = len(dst_doc.texinfo)
        dst_doc.texinfo.append(BspTexInfo(ti.s_vec, new_s, ti.t_vec, new_t, mt, ti.flags))
        ti_map[sti] = dti
        return dti

    for sfi in range(md.firstface, md.firstface + md.numfaces):
        fc = src_doc.faces[sfi]
        pl = src_doc.planes[fc.planenum]
        new_dist = pl.dist + pl.nx * ox + pl.ny * oy + pl.nz * oz
        new_pnum, flipped = dst_doc.intern_plane(pl.nx, pl.ny, pl.nz, new_dist)
        new_side = (1 - fc.side) if flipped else fc.side

        first_se = len(dst_doc.surfedges)
        for ei in range(fc.numedges):
            se = src_doc.surfedges[fc.firstedge + ei]
            e = src_doc.edges[abs(se)]
            dv0 = _copy_vert(e[0])
            dv1 = _copy_vert(e[1])
            de_idx = len(dst_doc.edges)
            dst_doc.edges.append((dv0, dv1))
            dst_doc.surfedges.append(de_idx if se >= 0 else -de_idx)

        new_lo = (fc.lightofs + light_base_ofs) if (fc.lightofs >= 0 and light_base_ofs > 0) else fc.lightofs
        dfi = len(dst_doc.faces)
        dst_doc.faces.append(BspFace(
            planenum=new_pnum,
            side=new_side,
            firstedge=first_se,
            numedges=fc.numedges,
            texinfo=_copy_texinfo(fc.texinfo),
            styles=fc.styles,
            lightofs=new_lo,
        ))
        face_map[sfi] = dfi
        new_faces.append(dfi)

    return face_map, new_faces


def _clone_hull0_subtree_shifted(
    src_doc: BspV30Document,
    dst_doc: BspV30Document,
    root: int,
    offset: tuple[float, float, float],
    face_map: dict[int, int],
) -> tuple[int, dict[int, int]]:
    """Clone a submodel's Hull 0 node/leaf subtree shifted by `offset` into `dst_doc` (for submodel-to-submodel merge)."""
    ox, oy, oz = offset
    node_memo: dict[int, int] = {}
    leaf_memo: dict[int, int] = {}

    def _rec(node_id: int) -> int:
        if node_id < 0:
            sli = -(node_id + 1)
            hit = leaf_memo.get(sli)
            if hit is not None:
                return -(hit + 1)
            lf = src_doc.leafs[sli]
            if lf.contents == CONTENTS_SOLID and dst_doc.leafs and dst_doc.leafs[0].contents == CONTENTS_SOLID:
                leaf_memo[sli] = 0
                return -1
            mn = (_clamp_i16(lf.mins[0] + ox), _clamp_i16(lf.mins[1] + oy), _clamp_i16(lf.mins[2] + oz))
            mx = (_clamp_i16(lf.maxs[0] + ox), _clamp_i16(lf.maxs[1] + oy), _clamp_i16(lf.maxs[2] + oz))
            dli = dst_doc.alloc_submodel_leaf(lf.contents, mn, mx)
            leaf_memo[sli] = dli
            return -(dli + 1)

        hit_n = node_memo.get(node_id)
        if hit_n is not None:
            return hit_n
        nd = src_doc.nodes[node_id]
        pl = src_doc.planes[nd.planenum]
        new_dist = pl.dist + pl.nx * ox + pl.ny * oy + pl.nz * oz
        new_pnum, flipped = dst_doc.intern_plane(pl.nx, pl.ny, pl.nz, new_dist)
        c0 = _rec(nd.child0)
        c1 = _rec(nd.child1)
        if flipped:
            c0, c1 = c1, c0
        mn = (_clamp_i16(nd.mins[0] + ox), _clamp_i16(nd.mins[1] + oy), _clamp_i16(nd.mins[2] + oz))
        mx = (_clamp_i16(nd.maxs[0] + ox), _clamp_i16(nd.maxs[1] + oy), _clamp_i16(nd.maxs[2] + oz))
        # Remap contiguous face block if present
        ff, nf = 0, 0
        if nd.numfaces > 0 and nd.firstface in face_map:
            ff = face_map[nd.firstface]
            nf = nd.numfaces
        dni = dst_doc.alloc_node(new_pnum, c0, c1, mn, mx, ff, nf)
        node_memo[node_id] = dni
        return dni

    return _rec(root), leaf_memo


def _union_hull0_submodel_trees(
    doc: BspV30Document,
    root_a: int,
    root_b: int,
    bbox_b_min: Sequence[float],
    bbox_b_max: Sequence[float],
) -> int:
    """Exact Hull 0 CSG Union of two non-world submodel trees (for *A + *B -> *A)."""
    if root_b < 0:
        li = -(root_b + 1)
        if 0 <= li < len(doc.leafs) and doc.leafs[li].contents == CONTENTS_EMPTY:
            return root_a
        return root_b

    pad = 8.0
    region_b = ConvexPolytope.from_aabb(
        (bbox_b_min[0] - pad, bbox_b_min[1] - pad, bbox_b_min[2] - pad),
        (bbox_b_max[0] + pad, bbox_b_max[1] + pad, bbox_b_max[2] + pad),
        is_target=False,
    )

    def _restrict_b(nb_id: int, reg: ConvexPolytope, fallback_leaf: int) -> int:
        if reg.is_empty:
            return fallback_leaf
        if nb_id < 0:
            li = -(nb_id + 1)
            if 0 <= li < len(doc.leafs) and doc.leafs[li].contents == CONTENTS_EMPTY:
                return fallback_leaf
            return nb_id
        nd = doc.nodes[nb_id]
        pl = doc.planes[nd.planenum]
        n = np.array([pl.nx, pl.ny, pl.nz], dtype=np.float64)
        fr, br = reg.split(n, pl.dist)
        if fr is None:
            return _restrict_b(nd.child1, br, fallback_leaf) if br is not None else fallback_leaf
        if br is None:
            return _restrict_b(nd.child0, fr, fallback_leaf)
        nc0 = _restrict_b(nd.child0, fr, fallback_leaf)
        nc1 = _restrict_b(nd.child1, br, fallback_leaf)
        if nc0 == nc1:
            return nc0
        return doc.alloc_node(nd.planenum, nc0, nc1, nd.mins, nd.maxs, nd.firstface, nd.numfaces)

    def _rec(na_id: int, reg: ConvexPolytope) -> int:
        if reg.is_empty:
            return na_id
        if na_id < 0:
            li = -(na_id + 1)
            if 0 <= li < len(doc.leafs) and doc.leafs[li].contents == CONTENTS_SOLID:
                return na_id
            return _restrict_b(root_b, reg, fallback_leaf=na_id)
        nd = doc.nodes[na_id]
        pl = doc.planes[nd.planenum]
        n = np.array([pl.nx, pl.ny, pl.nz], dtype=np.float64)
        fr, br = reg.split(n, pl.dist)
        nc0 = _rec(nd.child0, fr) if fr is not None else nd.child0
        nc1 = _rec(nd.child1, br) if br is not None else nd.child1
        if nc0 == nd.child0 and nc1 == nd.child1:
            return na_id
        mn = (
            min(nd.mins[0], _clamp_i16(reg.bmin[0])),
            min(nd.mins[1], _clamp_i16(reg.bmin[1])),
            min(nd.mins[2], _clamp_i16(reg.bmin[2])),
        )
        mx = (
            max(nd.maxs[0], _clamp_i16(reg.bmax[0])),
            max(nd.maxs[1], _clamp_i16(reg.bmax[1])),
            max(nd.maxs[2], _clamp_i16(reg.bmax[2])),
        )
        return doc.alloc_node(nd.planenum, nc0, nc1, mn, mx, nd.firstface, nd.numfaces)

    return _rec(root_a, region_b)


def _insert_submodel_into_worldspawn_hull0(
    src_doc: BspV30Document,
    dst_doc: BspV30Document,
    src_root0: int,
    offset: tuple[float, float, float],
    face_map: dict[int, int],
    new_dst_faces: list[int],
    bbox_min: tuple[float, float, float],
    bbox_max: tuple[float, float, float],
) -> int:
    """Insert a brush model's Hull 0 BSP subtree + faces directly into `worldspawn` (*0)!

    Preserves GoldSrc R_RecursiveWorldNode invariants:
      - Every inserted face sits on a dnode_t with matching `planenum`.
      - Every newly created worldspawn visible leaf inherits the original leaf's `marksurfaces`
        PLUS all touching merged submodel faces so GoldSrc draws both original world and merged faces.
      - New worldspawn leaves are spliced cleanly at `old_visleafs + 1` with symmetric PVS repacking.
      - Ancestor dnode_t mins/maxs are expanded so frustum culling never clips merged geometry.
    """
    ox, oy, oz = offset
    pad = 4.0
    region_b = ConvexPolytope.from_aabb(
        (bbox_min[0] - pad, bbox_min[1] - pad, bbox_min[2] - pad),
        (bbox_max[0] + pad, bbox_max[1] + pad, bbox_max[2] + pad),
        is_target=False,
    )
    if region_b.is_empty:
        return 0

    # Pre-clone shifted Hull 0 subtree into dst_doc so all planes & faces are in dst_doc coordinates
    shifted_root_b, _ = _clone_hull0_subtree_shifted(src_doc, dst_doc, src_root0, offset, face_map)

    # Check if shifted_root_b nodes actually reference all new_dst_faces; collect any face missing from nodes
    faces_on_b_nodes: set[int] = set()
    if shifted_root_b >= 0:
        st = [shifted_root_b]
        seen_b: set[int] = set()
        while st:
            u = st.pop()
            if u < 0 or u in seen_b:
                continue
            seen_b.add(u)
            nd = dst_doc.nodes[u]
            for fi in range(nd.firstface, nd.firstface + nd.numfaces):
                faces_on_b_nodes.add(fi)
            st.extend([nd.child0, nd.child1])

    pending_world_leaves: list[BspLeaf] = []
    pending_world_parents: list[int] = []
    TEMP_BASE = 100000

    def _clone_world_leaf_with_extra_faces(parent_li: int, reg: ConvexPolytope, extra_faces: list[int]) -> int:
        plf = dst_doc.leafs[parent_li] if 0 <= parent_li < len(dst_doc.leafs) else None
        orig_ms: list[int] = []
        if plf is not None and plf.nummarksurfaces > 0:
            orig_ms = dst_doc.marksurfaces[plf.firstmarksurface : plf.firstmarksurface + plf.nummarksurfaces]
        combined = list(orig_ms)
        seen_ms = set(orig_ms)
        for fi in extra_faces:
            if fi not in seen_ms:
                combined.append(fi)
                seen_ms.add(fi)

        fms = len(dst_doc.marksurfaces)
        dst_doc.marksurfaces.extend(combined)
        mn = (_clamp_i16(reg.bmin[0]), _clamp_i16(reg.bmin[1]), _clamp_i16(reg.bmin[2]))
        mx = (_clamp_i16(reg.bmax[0]), _clamp_i16(reg.bmax[1]), _clamp_i16(reg.bmax[2]))
        cont = plf.contents if plf is not None else CONTENTS_EMPTY
        amb = plf.ambient if plf is not None else (0, 0, 0, 0)
        slot = len(pending_world_leaves)
        pending_world_leaves.append(BspLeaf(cont, -1, mn, mx, fms, len(combined), amb))
        pending_world_parents.append(parent_li)
        return -(TEMP_BASE + slot + 1)

    claimed_world_faces: set[int] = set()

    def _claim_unique_node_faces(firstface: int, numfaces: int) -> tuple[int, int, list[int]]:
        """Ensure every live worldspawn node owns disjoint LUMP_FACES indices.

        Prevents GoldSrc R_RecursiveWorldNode from linking surf->texturechain = surf
        into an infinite loop when a world split plane divides a merged submodel across leaves.
        """
        if numfaces <= 0:
            return 0, 0, []
        orig_ids = list(range(firstface, firstface + numfaces))
        if not any(fi in claimed_world_faces for fi in orig_ids):
            claimed_world_faces.update(orig_ids)
            return firstface, numfaces, orig_ids
        new_first = len(dst_doc.faces)
        new_ids: list[int] = []
        for fi in orig_ids:
            fc = dst_doc.faces[fi]
            new_idx = len(dst_doc.faces)
            dst_doc.faces.append(BspFace(fc.planenum, fc.side, fc.firstedge, fc.numedges, fc.texinfo, fc.styles, fc.lightofs))
            claimed_world_faces.add(new_idx)
            new_ids.append(new_idx)
        return new_first, len(new_ids), new_ids

    def _restrict_b_for_world_leaf(nb_id: int, reg: ConvexPolytope, parent_world_li: int, collected_faces: list[int]) -> int:
        if reg.is_empty:
            return -(parent_world_li + 1)
        if nb_id < 0:
            li = -(nb_id + 1)
            cont = dst_doc.leafs[li].contents if 0 <= li < len(dst_doc.leafs) else CONTENTS_SOLID
            if cont == CONTENTS_SOLID:
                return -1  # shared world solid leaf 0!
            # Non-solid side adjacent to merged faces: attach marksurfaces so R_RecursiveWorldNode draws them!
            if collected_faces:
                return _clone_world_leaf_with_extra_faces(parent_world_li, reg, collected_faces)
            return -(parent_world_li + 1)

        nd = dst_doc.nodes[nb_id]
        pl = dst_doc.planes[nd.planenum]
        n = np.array([pl.nx, pl.ny, pl.nz], dtype=np.float64)
        fr, br = reg.split(n, pl.dist)

        if fr is None:
            if br is None:
                return -(parent_world_li + 1)
            # If faces sit coplanar on this split plane, keep back-facing ones attached to the back leaf
            if nd.numfaces > 0:
                nf_first, nf_cnt, node_faces = _claim_unique_node_faces(nd.firstface, nd.numfaces)
                f_back_cop = list(collected_faces) + [fi for fi in node_faces if dst_doc.faces[fi].side != 0]
                nc1_cop = _restrict_b_for_world_leaf(nd.child1, br, parent_world_li, f_back_cop)
                mn = (min(nd.mins[0], _clamp_i16(reg.bmin[0])), min(nd.mins[1], _clamp_i16(reg.bmin[1])), min(nd.mins[2], _clamp_i16(reg.bmin[2])))
                mx = (max(nd.maxs[0], _clamp_i16(reg.bmax[0])), max(nd.maxs[1], _clamp_i16(reg.bmax[1])), max(nd.maxs[2], _clamp_i16(reg.bmax[2])))
                return dst_doc.alloc_node(nd.planenum, -(parent_world_li + 1), nc1_cop, mn, mx, nf_first, nf_cnt)
            return _restrict_b_for_world_leaf(nd.child1, br, parent_world_li, collected_faces)
        if br is None:
            if nd.numfaces > 0:
                nf_first, nf_cnt, node_faces = _claim_unique_node_faces(nd.firstface, nd.numfaces)
                f_front_cop = list(collected_faces) + [fi for fi in node_faces if dst_doc.faces[fi].side == 0]
                nc0_cop = _restrict_b_for_world_leaf(nd.child0, fr, parent_world_li, f_front_cop)
                mn = (min(nd.mins[0], _clamp_i16(reg.bmin[0])), min(nd.mins[1], _clamp_i16(reg.bmin[1])), min(nd.mins[2], _clamp_i16(reg.bmin[2])))
                mx = (max(nd.maxs[0], _clamp_i16(reg.bmax[0])), max(nd.maxs[1], _clamp_i16(reg.bmax[1])), max(nd.maxs[2], _clamp_i16(reg.bmax[2])))
                return dst_doc.alloc_node(nd.planenum, nc0_cop, -(parent_world_li + 1), mn, mx, nf_first, nf_cnt)
            return _restrict_b_for_world_leaf(nd.child0, fr, parent_world_li, collected_faces)

        nf_first, nf_cnt, node_faces = _claim_unique_node_faces(nd.firstface, nd.numfaces)
        # Faces with side==0 face front (child0), side==1 face back (child1)
        f_front = list(collected_faces) + [fi for fi in node_faces if dst_doc.faces[fi].side == 0]
        f_back = list(collected_faces) + [fi for fi in node_faces if dst_doc.faces[fi].side != 0]

        nc0 = _restrict_b_for_world_leaf(nd.child0, fr, parent_world_li, f_front)
        nc1 = _restrict_b_for_world_leaf(nd.child1, br, parent_world_li, f_back)
        if nc0 == nc1 and nf_cnt == 0:
            return nc0
        mn = (
            min(nd.mins[0], _clamp_i16(reg.bmin[0])),
            min(nd.mins[1], _clamp_i16(reg.bmin[1])),
            min(nd.mins[2], _clamp_i16(reg.bmin[2])),
        )
        mx = (
            max(nd.maxs[0], _clamp_i16(reg.bmax[0])),
            max(nd.maxs[1], _clamp_i16(reg.bmax[1])),
            max(nd.maxs[2], _clamp_i16(reg.bmax[2])),
        )
        return dst_doc.alloc_node(nd.planenum, nc0, nc1, mn, mx, nf_first, nf_cnt)

    def _rec_world(nw_id: int, reg: ConvexPolytope) -> int:
        if reg.is_empty:
            return nw_id
        if nw_id < 0:
            wli = -(nw_id + 1)
            cont = dst_doc.leafs[wli].contents if 0 <= wli < len(dst_doc.leafs) else CONTENTS_SOLID
            if cont == CONTENTS_SOLID:
                return nw_id
            return _restrict_b_for_world_leaf(shifted_root_b, reg, wli, [])

        nd = dst_doc.nodes[nw_id]
        pl = dst_doc.planes[nd.planenum]
        n = np.array([pl.nx, pl.ny, pl.nz], dtype=np.float64)
        fr, br = reg.split(n, pl.dist)
        nc0 = _rec_world(nd.child0, fr) if fr is not None else nd.child0
        nc1 = _rec_world(nd.child1, br) if br is not None else nd.child1
        if nc0 == nd.child0 and nc1 == nd.child1:
            return nw_id
        mn = (
            min(nd.mins[0], _clamp_i16(bbox_min[0])),
            min(nd.mins[1], _clamp_i16(bbox_min[1])),
            min(nd.mins[2], _clamp_i16(bbox_min[2])),
        )
        mx = (
            max(nd.maxs[0], _clamp_i16(bbox_max[0])),
            max(nd.maxs[1], _clamp_i16(bbox_max[1])),
            max(nd.maxs[2], _clamp_i16(bbox_max[2])),
        )
        return dst_doc.alloc_node(nd.planenum, nc0, nc1, mn, mx, nd.firstface, nd.numfaces)

    new_w0 = _rec_world(dst_doc.models[0].headnode[0], region_b)
    _install_world_hull0_root(dst_doc, new_w0)

    # Expand worldspawn model bounds
    m0 = dst_doc.models[0]
    m0.mins = (min(m0.mins[0], bbox_min[0]), min(m0.mins[1], bbox_min[1]), min(m0.mins[2], bbox_min[2]))
    m0.maxs = (max(m0.maxs[0], bbox_max[0]), max(m0.maxs[1], bbox_max[1]), max(m0.maxs[2], bbox_max[2]))

    if pending_world_leaves:
        slot_map = _insert_worldspawn_leaves_and_repack_pvs(dst_doc, pending_world_leaves, pending_world_parents)
        for nd in dst_doc.nodes:
            if nd.child0 < -TEMP_BASE:
                slot = -(nd.child0 + 1) - TEMP_BASE
                nd.child0 = -(slot_map[slot] + 1)
            if nd.child1 < -TEMP_BASE:
                slot = -(nd.child1 + 1) - TEMP_BASE
                nd.child1 = -(slot_map[slot] + 1)

    return len(pending_world_leaves)


def merge_bsp_models(
    bsp_path: str | Path,
    out_path: str | Path,
    source_model_idx: int,
    target_model_idx: int = 0,
    *,
    merge_clipnodes: bool = True,
    remove_source_entity: bool = True,
    create_backup: bool = True,
) -> dict[str, Any]:
    """Merge brush model `*source_model_idx` into `*target_model_idx` (including `0 = worldspawn`!) inside a `.bsp`!"""
    doc = BspV30Document.from_file(bsp_path)
    if not (1 <= source_model_idx < len(doc.models)):
        raise ValueError(f"source_model_idx={source_model_idx} вне диапазона сабмоделей 1..{len(doc.models) - 1}.")
    if not (0 <= target_model_idx < len(doc.models)):
        raise ValueError(f"target_model_idx={target_model_idx} вне диапазона 0..{len(doc.models) - 1}.")
    if source_model_idx == target_model_idx:
        raise ValueError("Исходная и целевая модели совпадают.")

    ents = parse_bsp_entities(doc.entities_text)
    src_ent_org = _entity_origin_for_model(ents, source_model_idx)
    dst_ent_org = _entity_origin_for_model(ents, target_model_idx) if target_model_idx > 0 else (0.0, 0.0, 0.0)

    src_m = doc.models[source_model_idx]
    dst_m = doc.models[target_model_idx]

    offset = (
        (src_ent_org[0] + src_m.origin[0]) - (dst_ent_org[0] + dst_m.origin[0]),
        (src_ent_org[1] + src_m.origin[1]) - (dst_ent_org[1] + dst_m.origin[1]),
        (src_ent_org[2] + src_m.origin[2]) - (dst_ent_org[2] + dst_m.origin[2]),
    )

    before_clip = len(doc.clipnodes)
    before_nodes = len(doc.nodes)
    before_visleafs = doc.models[0].visleafs

    bbox_min = (src_m.mins[0] + offset[0], src_m.mins[1] + offset[1], src_m.mins[2] + offset[2])
    bbox_max = (src_m.maxs[0] + offset[0], src_m.maxs[1] + offset[1], src_m.maxs[2] + offset[2])

    # Clone source model faces into dst frame
    face_map, new_faces = _clone_model_faces_shifted(doc, doc, source_model_idx, offset, None, 0)
    added_visleafs = 0

    if target_model_idx == 0:
        # Merge into worldspawn (*0)
        added_visleafs = _insert_submodel_into_worldspawn_hull0(
            doc, doc, src_m.headnode[0], offset, face_map, new_faces, bbox_min, bbox_max
        )
    else:
        # Merge two non-world submodels (*A + *B -> *A):
        # 1. Build contiguous face range (original *A faces + shifted *B faces)
        orig_a_faces = doc.faces[dst_m.firstface : dst_m.firstface + dst_m.numfaces]
        shifted_b_faces = [doc.faces[fi] for fi in new_faces]
        new_first = len(doc.faces)
        doc.faces.extend(orig_a_faces)
        b_start = len(doc.faces)
        doc.faces.extend(shifted_b_faces)
        # Update face_map so cloned Hull 0 nodes point to the new contiguous range
        contiguous_map = {sfi: b_start + k for k, sfi in enumerate(range(src_m.firstface, src_m.firstface + src_m.numfaces))}
        dst_m.firstface = new_first
        dst_m.numfaces = len(orig_a_faces) + len(shifted_b_faces)

        # 2. Union Hull 0 trees
        shifted_b_h0, _ = _clone_hull0_subtree_shifted(doc, doc, src_m.headnode[0], offset, contiguous_map)
        new_h0 = _union_hull0_submodel_trees(doc, dst_m.headnode[0], shifted_b_h0, bbox_min, bbox_max)
        _install_hull0_root(doc, target_model_idx, new_h0)
        dst_m.mins = (min(dst_m.mins[0], bbox_min[0]), min(dst_m.mins[1], bbox_min[1]), min(dst_m.mins[2], bbox_min[2]))
        dst_m.maxs = (max(dst_m.maxs[0], bbox_max[0]), max(dst_m.maxs[1], bbox_max[1]), max(dst_m.maxs[2], bbox_max[2]))

    # Exact CSG Union of Hulls 1, 2, 3 clipnodes!
    if merge_clipnodes:
        for h in (1, 2, 3):
            hx, hy, hz = HULL_HALF_EXTENTS[h]
            shifted_b_clip = _clone_clipnode_subtree_shifted(doc, doc, src_m.headnode[h], offset)
            nh = union_clipnode_trees(
                doc,
                doc.models[target_model_idx].headnode[h],
                shifted_b_clip,
                (bbox_min[0] - hx, bbox_min[1] - hy, bbox_min[2] - hz),
                (bbox_max[0] + hx, bbox_max[1] + hy, bbox_max[2] + hz),
            )
            _install_clip_root(doc, target_model_idx, h, nh)

    removed_entities = 0
    if remove_source_entity:
        tag = f"*{source_model_idx}"
        kept_ents = []
        for pairs in ents:
            if _ent_get(pairs, "model", "").strip() == tag:
                removed_entities += 1
            else:
                kept_ents.append(pairs)
        doc.entities_text = serialize_bsp_entities(kept_ents).rstrip(b"\x00").decode("latin-1", errors="replace")

    compact_bsp_trees(doc)
    validation = validate_bsp_structure(doc)
    saved = doc.save(out_path, create_backup=create_backup)

    return {
        "out_path": str(saved),
        "source_model_idx": source_model_idx,
        "target_model_idx": target_model_idx,
        "offset_applied": [round(v, 2) for v in offset],
        "merged_faces": len(new_faces),
        "merge_clipnodes": merge_clipnodes,
        "removed_entities": removed_entities,
        "added_visleafs": doc.models[0].visleafs - before_visleafs,
        "added_nodes": len(doc.nodes) - before_nodes,
        "added_clipnodes": len(doc.clipnodes) - before_clip,
        "validation": validation,
    }


def merge_external_bsp_model(
    target_bsp_path: str | Path,
    source_bsp_path: str | Path,
    out_path: str | Path,
    *,
    source_model_idx: int = 1,
    target_model_idx: int = 0,       # 0 = bake into worldspawn, -1 = create new submodel *N, >0 = merge into existing *M
    offset: Sequence[float] = (0.0, 0.0, 0.0),
    merge_clipnodes: bool = True,
    create_backup: bool = True,
) -> dict[str, Any]:
    """Import a brush model `*source_model_idx` from `source_bsp_path` (including textures & lightmaps!)
    and merge it into `target_bsp_path` (`worldspawn` *0, existing `*M`, or a brand-new `*N` submodel)."""
    dst_doc = BspV30Document.from_file(target_bsp_path)
    src_doc = BspV30Document.from_file(source_bsp_path)

    if not (0 <= source_model_idx < len(src_doc.models)):
        raise ValueError(f"source_model_idx={source_model_idx} вне диапазона (0..{len(src_doc.models) - 1}).")

    ox, oy, oz = float(offset[0]), float(offset[1]), float(offset[2])
    src_m = src_doc.models[source_model_idx]
    before_clip = len(dst_doc.clipnodes)
    before_nodes = len(dst_doc.nodes)
    before_visleafs = dst_doc.models[0].visleafs

    # 1. Merge textures & lightmaps cleanly
    miptex_remap = _merge_textures_lump(dst_doc, src_doc)
    light_base = len(dst_doc.lighting)
    if src_doc.lighting:
        dst_doc.lighting = dst_doc.lighting + src_doc.lighting

    # 2. Clone faces shifted by offset
    face_map, new_faces = _clone_model_faces_shifted(src_doc, dst_doc, source_model_idx, (ox, oy, oz), miptex_remap, light_base)
    bbox_min = (src_m.mins[0] + ox, src_m.mins[1] + oy, src_m.mins[2] + oz)
    bbox_max = (src_m.maxs[0] + ox, src_m.maxs[1] + oy, src_m.maxs[2] + oz)

    created_model_idx: int | None = None
    if target_model_idx == 0:
        _insert_submodel_into_worldspawn_hull0(
            src_doc, dst_doc, src_m.headnode[0], (ox, oy, oz), face_map, new_faces, bbox_min, bbox_max
        )
        final_target = 0
    elif target_model_idx < 0:
        if len(dst_doc.models) >= MAX_MAP_MODELS:
            raise ValueError(f"Превышен лимит GoldSrc MAX_MAP_MODELS ({MAX_MAP_MODELS}).")
        head0, _ = _clone_hull0_subtree_shifted(src_doc, dst_doc, src_m.headnode[0], (ox, oy, oz), face_map)
        heads = [head0, CONTENTS_EMPTY, CONTENTS_EMPTY, CONTENTS_EMPTY]
        if merge_clipnodes:
            for h in (1, 2, 3):
                heads[h] = _clone_clipnode_subtree_shifted(src_doc, dst_doc, src_m.headnode[h], (ox, oy, oz))
        created_model_idx = len(dst_doc.models)
        dst_doc.models.append(BspModel(
            mins=bbox_min, maxs=bbox_max, origin=(0.0, 0.0, 0.0),
            headnode=heads, visleafs=0,
            firstface=new_faces[0] if new_faces else 0,
            numfaces=len(new_faces),
        ))
        ents = parse_bsp_entities(dst_doc.entities_text)
        ents.append([("classname", "func_wall"), ("model", f"*{created_model_idx}")])
        dst_doc.entities_text = serialize_bsp_entities(ents).rstrip(b"\x00").decode("latin-1", errors="replace")
        final_target = created_model_idx
    else:
        if not (1 <= target_model_idx < len(dst_doc.models)):
            raise ValueError(f"target_model_idx={target_model_idx} вне диапазона.")
        dst_m = dst_doc.models[target_model_idx]
        orig_a_faces = dst_doc.faces[dst_m.firstface : dst_m.firstface + dst_m.numfaces]
        shifted_b_faces = [dst_doc.faces[fi] for fi in new_faces]
        new_first = len(dst_doc.faces)
        dst_doc.faces.extend(orig_a_faces)
        b_start = len(dst_doc.faces)
        dst_doc.faces.extend(shifted_b_faces)
        contiguous_map = {sfi: b_start + k for k, sfi in enumerate(range(src_m.firstface, src_m.firstface + src_m.numfaces))}
        dst_m.firstface = new_first
        dst_m.numfaces = len(orig_a_faces) + len(shifted_b_faces)
        shifted_b_h0, _ = _clone_hull0_subtree_shifted(src_doc, dst_doc, src_m.headnode[0], (ox, oy, oz), contiguous_map)
        dst_m.headnode[0] = _union_hull0_submodel_trees(dst_doc, dst_m.headnode[0], shifted_b_h0, bbox_min, bbox_max)
        dst_m.mins = (min(dst_m.mins[0], bbox_min[0]), min(dst_m.mins[1], bbox_min[1]), min(dst_m.mins[2], bbox_min[2]))
        dst_m.maxs = (max(dst_m.maxs[0], bbox_max[0]), max(dst_m.maxs[1], bbox_max[1]), max(dst_m.maxs[2], bbox_max[2]))
        final_target = target_model_idx

    if merge_clipnodes and target_model_idx >= 0:
        for h in (1, 2, 3):
            hx, hy, hz = HULL_HALF_EXTENTS[h]
            shifted_b_clip = _clone_clipnode_subtree_shifted(src_doc, dst_doc, src_m.headnode[h], (ox, oy, oz))
            nh = union_clipnode_trees(
                dst_doc,
                dst_doc.models[final_target].headnode[h],
                shifted_b_clip,
                (bbox_min[0] - hx, bbox_min[1] - hy, bbox_min[2] - hz),
                (bbox_max[0] + hx, bbox_max[1] + hy, bbox_max[2] + hz),
            )
            _install_clip_root(dst_doc, final_target, h, nh)

    compact_bsp_trees(dst_doc)
    validation = validate_bsp_structure(dst_doc)
    saved = dst_doc.save(out_path, create_backup=create_backup)

    return {
        "out_path": str(saved),
        "source_bsp": str(Path(source_bsp_path).name),
        "source_model_idx": source_model_idx,
        "target_model_idx": final_target,
        "created_model_idx": created_model_idx,
        "offset": [ox, oy, oz],
        "merged_faces": len(new_faces),
        "added_visleafs": dst_doc.models[0].visleafs - before_visleafs,
        "added_nodes": len(dst_doc.nodes) - before_nodes,
        "added_clipnodes": len(dst_doc.clipnodes) - before_clip,
        "validation": validation,
    }


def list_bsp_submodels(bsp_path: str | Path) -> list[dict[str, Any]]:
    """Summarize all BSP brush models (*0 worldspawn .. *N submodels) with entity classnames & hull stats."""
    doc = BspV30Document.from_file(bsp_path)
    ents = parse_bsp_entities(doc.entities_text)
    ent_by_model: dict[str, list[dict[str, str]]] = {}
    for pairs in ents:
        m = _ent_get(pairs, "model", "").strip()
        if m.startswith("*"):
            ent_by_model.setdefault(m, []).append({
                "classname": _ent_get(pairs, "classname", ""),
                "targetname": _ent_get(pairs, "targetname", ""),
                "origin": _ent_get(pairs, "origin", ""),
            })
    out: list[dict[str, Any]] = []
    for i, md in enumerate(doc.models):
        tag = f"*{i}"
        linked = ent_by_model.get(tag, [])
        cls_names = ", ".join(e["classname"] for e in linked) if linked else ("worldspawn" if i == 0 else "(unlinked)")
        out.append({
            "model_idx": i,
            "tag": tag,
            "classname": cls_names,
            "numfaces": md.numfaces,
            "visleafs": md.visleafs,
            "headnode": list(md.headnode),
            "mins": [round(v, 1) for v in md.mins],
            "maxs": [round(v, 1) for v in md.maxs],
            "size": [round(md.maxs[k] - md.mins[k], 1) for k in range(3)],
            "origin": [round(v, 1) for v in md.origin],
        })
    return out
