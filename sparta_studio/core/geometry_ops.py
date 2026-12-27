"""Pro Geometry Editor (Object/Vertex/Edge/Face ops, Extrude, Bevel, Subdivide, Smooth, Fill Holes, Measure, Primitives) (Section 11)."""

from __future__ import annotations

import math
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import trimesh
from PIL import Image

from sparta_studio.core.model_io import quantize_pil_to_goldsrc_bmp
from sparta_studio.core.smd_qc import (
    SmdData,
    SmdNode,
    SmdTriangle,
    SmdVertex,
    compile_qc,
    compute_smd_bbox,
    decompile_mdl,
    extract_texrendermode_flags,
    parse_qc_reference_smds,
    parse_smd,
    sanitize_qc_for_goldsrc,
    write_smd,
)


def measure_smd(smd: SmdData) -> dict[str, Any]:
    """Measure exact model bounding dimensions, center, surface area, and counts."""
    tris = smd.triangles
    if not tris:
        return {"width_x": 0.0, "depth_y": 0.0, "height_z": 0.0, "diagonal": 0.0, "surface_area": 0.0, "triangles": 0}
    pts = np.array([v.pos for t in tris for v in t.verts], dtype=np.float64)
    mn, mx = pts.min(axis=0), pts.max(axis=0)
    span = mx - mn
    p = pts.reshape(-1, 3, 3)
    areas = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    return {
        "min": [round(float(x), 3) for x in mn],
        "max": [round(float(x), 3) for x in mx],
        "center": [round(float(x), 3) for x in (mn + mx) * 0.5],
        "width_x": round(float(span[0]), 3),
        "depth_y": round(float(span[1]), 3),
        "height_z": round(float(span[2]), 3),
        "diagonal": round(float(np.linalg.norm(span)), 3),
        "surface_area": round(float(areas.sum()), 3),
        "triangles": len(tris),
    }


def transform_smd(
    smd: SmdData,
    translate: list[float] | None = None,
    rotate_deg: list[float] | None = None,
    scale: list[float] | None = None,
    mirror_axis: str | None = None,
    center_xy: bool = False,
    ground_z: bool = False,
    grid_snap: float = 0.0,
    flip_normals: bool = False,
    recompute_normals: bool = False,
    material_filter: str | None = None,
    tri_indices: set[int] | None = None,
) -> SmdData:
    tx, ty, tz = translate or [0.0, 0.0, 0.0]
    rx_d, ry_d, rz_d = rotate_deg or [0.0, 0.0, 0.0]
    sx, sy, sz = scale or [1.0, 1.0, 1.0]

    rx, ry, rz = math.radians(rx_d), math.radians(ry_d), math.radians(rz_d)
    Rx = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]], dtype=np.float64)
    Ry = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]], dtype=np.float64)
    Rz = np.array([[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]], dtype=np.float64)
    R = Rz @ Ry @ Rx

    S = np.array([sx, sy, sz], dtype=np.float64)
    invert = False
    if mirror_axis == "x": S[0] *= -1.0; invert = not invert
    elif mirror_axis == "y": S[1] *= -1.0; invert = not invert
    elif mirror_axis == "z": S[2] *= -1.0; invert = not invert
    if S[0] * S[1] * S[2] < 0: invert = True
    if flip_normals: invert = not invert

    T = np.array([tx, ty, tz], dtype=np.float64)
    mat_low = material_filter.lower() if material_filter else None
    new_tris: list[SmdTriangle] = []
    affected: list[np.ndarray] = []

    for idx, tri in enumerate(smd.triangles):
        match = (mat_low is None or tri.material.lower() == mat_low) and (tri_indices is None or idx in tri_indices)
        if not match:
            new_tris.append(tri)
            continue
        nv = []
        inv_s = np.array([1.0 / S[i] if abs(S[i]) > 1e-8 else 1.0 for i in range(3)])
        for v in tri.verts:
            p = R @ (np.array(v.pos, dtype=np.float64) * S) + T
            if grid_snap > 0.0:
                p = np.round(p / grid_snap) * grid_snap
            n = R @ (np.array(v.norm, dtype=np.float64) * inv_s)
            if flip_normals:
                n = -n
            nl = float(np.linalg.norm(n))
            n = n / nl if nl > 1e-8 else np.array([0.0, 0.0, 1.0])
            affected.append(p)
            nv.append(SmdVertex(v.bone, p.tolist(), n.tolist(), list(v.uv)))
        if invert:
            nv = [nv[0], nv[2], nv[1]]
        new_tris.append(SmdTriangle(tri.material, nv))

    if (center_xy or ground_z) and affected:
        arr = np.vstack(affected)
        dx = -float((arr[:, 0].min() + arr[:, 0].max()) * 0.5) if center_xy else 0.0
        dy = -float((arr[:, 1].min() + arr[:, 1].max()) * 0.5) if center_xy else 0.0
        dz = -float(arr[:, 2].min()) if ground_z else 0.0
        for idx, tri in enumerate(new_tris):
            match = (mat_low is None or tri.material.lower() == mat_low) and (tri_indices is None or idx in tri_indices)
            if not match:
                continue
            for v in tri.verts:
                v.pos[0] += dx; v.pos[1] += dy; v.pos[2] += dz

    if recompute_normals and new_tris:
        acc: dict[tuple, np.ndarray] = defaultdict(lambda: np.zeros(3, dtype=np.float64))
        for tri in new_tris:
            p0, p1, p2 = [np.array(v.pos) for v in tri.verts]
            fn = np.cross(p1 - p0, p2 - p0)
            for v in tri.verts:
                acc[(v.bone, round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3))] += fn
        for tri in new_tris:
            for v in tri.verts:
                n = acc[(v.bone, round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3))]
                nl = float(np.linalg.norm(n))
                v.norm = (n / nl).tolist() if nl > 1e-8 else [0.0, 0.0, 1.0]

    return SmdData(smd.nodes, smd.skeleton_lines, new_tris, smd.bind_pose)


def edit_smd_topology(
    smd: SmdData,
    operation: str,
    material_filter: str | None = None,
    amount: float = 1.0,
    tri_indices: set[int] | None = None,
) -> SmdData:
    """
    Topology modeling operations preserving UV & bone skinning (Section 11):
    - delete: remove selected faces
    - duplicate: duplicate selected faces with offset `amount`
    - extrude: extrude selected faces along normals with side walls
    - bevel: inset/bevel selected faces
    - subdivide: 1->4 midpoint triangle subdivision
    - smooth: Laplacian smoothing preserving borders
    - merge_verts: weld close vertices within tolerance `amount`
    - symmetry_x: mirror + keep both halves symmetrically across X=0
    - fill_holes: detect open boundary loops and triangulate cap
    - fix_damaged: remove NaN, degenerate, and duplicate faces + recompute normals
    """
    mat_low = material_filter.lower() if material_filter else None

    def is_sel(idx: int, tri: SmdTriangle) -> bool:
        return (mat_low is None or tri.material.lower() == mat_low) and (tri_indices is None or idx in tri_indices)

    tris = smd.triangles
    out: list[SmdTriangle] = []

    if operation == "delete":
        out = [t for i, t in enumerate(tris) if not is_sel(i, t)]
        if not out:
            raise ValueError("Нельзя удалить все треугольники модели.")
    elif operation == "duplicate":
        out = list(tris)
        for i, t in enumerate(tris):
            if is_sel(i, t):
                out.append(SmdTriangle(t.material, [SmdVertex(v.bone, [v.pos[0] + amount, v.pos[1], v.pos[2]], list(v.norm), list(v.uv)) for v in t.verts]))
    elif operation == "extrude":
        dist = amount if abs(amount) > 1e-4 else 0.5
        for i, t in enumerate(tris):
            if not is_sel(i, t):
                out.append(t)
                continue
            p0, p1, p2 = [np.array(v.pos) for v in t.verts]
            fn = np.cross(p1 - p0, p2 - p0)
            nl = float(np.linalg.norm(fn))
            n = (fn / nl) if nl > 1e-8 else np.array([0.0, 0.0, 1.0])
            top_v = [SmdVertex(v.bone, (np.array(v.pos) + n * dist).tolist(), list(v.norm), list(v.uv)) for v in t.verts]
            out.append(SmdTriangle(t.material, top_v))
            # Side walls
            for a_i, b_i in ((0, 1), (1, 2), (2, 0)):
                ba, bb = t.verts[a_i], t.verts[b_i]
                ta, tb = top_v[a_i], top_v[b_i]
                out.append(SmdTriangle(t.material, [ba, bb, tb]))
                out.append(SmdTriangle(t.material, [ba, tb, ta]))
    elif operation == "bevel":
        inset = max(0.05, min(0.45, amount if amount < 1.0 else 0.18))
        for i, t in enumerate(tris):
            if not is_sel(i, t):
                out.append(t)
                continue
            c_pos = np.mean([v.pos for v in t.verts], axis=0)
            c_uv = np.mean([v.uv for v in t.verts], axis=0)
            inner = [
                SmdVertex(
                    v.bone,
                    (np.array(v.pos) * (1.0 - inset) + c_pos * inset).tolist(),
                    list(v.norm),
                    (np.array(v.uv) * (1.0 - inset) + c_uv * inset).tolist(),
                )
                for v in t.verts
            ]
            out.append(SmdTriangle(t.material, inner))
            for a_i, b_i in ((0, 1), (1, 2), (2, 0)):
                out.append(SmdTriangle(t.material, [t.verts[a_i], t.verts[b_i], inner[b_i]]))
                out.append(SmdTriangle(t.material, [t.verts[a_i], inner[b_i], inner[a_i]]))
    elif operation == "subdivide":
        for i, t in enumerate(tris):
            if not is_sel(i, t):
                out.append(t)
                continue
            v0, v1, v2 = t.verts
            def mid(a: SmdVertex, b: SmdVertex) -> SmdVertex:
                n = np.array(a.norm) + np.array(b.norm)
                nl = float(np.linalg.norm(n))
                n = (n / nl).tolist() if nl > 1e-6 else [0.0, 0.0, 1.0]
                return SmdVertex(
                    a.bone,
                    [(a.pos[k] + b.pos[k]) * 0.5 for k in range(3)],
                    n,
                    [(a.uv[0] + b.uv[0]) * 0.5, (a.uv[1] + b.uv[1]) * 0.5],
                )
            m01, m12, m20 = mid(v0, v1), mid(v1, v2), mid(v2, v0)
            out.extend([
                SmdTriangle(t.material, [v0, m01, m20]),
                SmdTriangle(t.material, [m01, v1, m12]),
                SmdTriangle(t.material, [m20, m12, v2]),
                SmdTriangle(t.material, [m01, m12, m20]),
            ])
    elif operation == "smooth":
        lam = max(0.05, min(0.75, amount if amount <= 1.0 else 0.35))
        nbrs: dict[tuple, set[tuple]] = defaultdict(set)
        edge_cnt: dict[tuple, int] = defaultdict(int)
        for t in tris:
            ks = [(round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3)) for v in t.verts]
            for a, b in ((ks[0], ks[1]), (ks[1], ks[2]), (ks[2], ks[0])):
                nbrs[a].add(b); nbrs[b].add(a)
                edge_cnt[tuple(sorted((a, b)))] += 1
        border = {k for e, c in edge_cnt.items() if c == 1 for k in e}
        new_pos: dict[tuple, list[float]] = {}
        for k, ns in nbrs.items():
            if k in border or not ns:
                new_pos[k] = list(k)
            else:
                avg = np.mean(list(ns), axis=0)
                new_pos[k] = (np.array(k) * (1.0 - lam) + avg * lam).tolist()
        for i, t in enumerate(tris):
            if not is_sel(i, t):
                out.append(t)
            else:
                out.append(SmdTriangle(t.material, [SmdVertex(v.bone, list(new_pos[(round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3))]), list(v.norm), list(v.uv)) for v in t.verts]))
    elif operation == "merge_verts":
        tol = max(0.001, amount if amount > 0 else 0.05)
        buckets: dict[tuple, list[list[float]]] = defaultdict(list)
        for t in tris:
            for v in t.verts:
                buckets[(round(v.pos[0] / tol), round(v.pos[1] / tol), round(v.pos[2] / tol))].append(v.pos)
        avg_map = {k: np.mean(ps, axis=0).tolist() for k, ps in buckets.items()}
        for t in tris:
            nv = [SmdVertex(v.bone, list(avg_map[(round(v.pos[0] / tol), round(v.pos[1] / tol), round(v.pos[2] / tol))]), list(v.norm), list(v.uv)) for v in t.verts]
            if len({tuple(round(x, 4) for x in v.pos) for v in nv}) == 3:
                out.append(SmdTriangle(t.material, nv))
    elif operation == "symmetry_x":
        out = list(tris)
        for i, t in enumerate(tris):
            if not is_sel(i, t):
                continue
            mv = [SmdVertex(v.bone, [-v.pos[0], v.pos[1], v.pos[2]], [-v.norm[0], v.norm[1], v.norm[2]], list(v.uv)) for v in t.verts]
            out.append(SmdTriangle(t.material, [mv[0], mv[2], mv[1]]))
    elif operation == "fill_holes":
        out = list(tris)
        # Find directed boundary half-edges occurring once and fan-fill small loops
        directed: dict[tuple, tuple[SmdVertex, SmdVertex, str]] = {}
        undirected_cnt: dict[tuple, int] = defaultdict(int)
        for t in tris:
            ks = [(round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3)) for v in t.verts]
            for a_i, b_i in ((0, 1), (1, 2), (2, 0)):
                ka, kb = ks[a_i], ks[b_i]
                undirected_cnt[tuple(sorted((ka, kb)))] += 1
                directed[(ka, kb)] = (t.verts[a_i], t.verts[b_i], t.material)
        adj: dict[tuple, list[tuple[tuple, SmdVertex, SmdVertex, str]]] = defaultdict(list)
        for (ka, kb), (va, vb, mat) in directed.items():
            if undirected_cnt[tuple(sorted((ka, kb)))] == 1:
                adj[kb].append((ka, vb, va, mat))
        used_e: set[tuple] = set()
        for start_k in list(adj.keys()):
            for nxt_k, v_start, v_nxt, mat in adj[start_k]:
                if (start_k, nxt_k) in used_e:
                    continue
                loop_v = [v_start]
                cur = nxt_k
                used_e.add((start_k, nxt_k))
                guard = 0
                while cur != start_k and guard < 64:
                    guard += 1
                    cands = [c for c in adj.get(cur, []) if (cur, c[0]) not in used_e]
                    if not cands:
                        break
                    nk, vc, _, _ = cands[0]
                    used_e.add((cur, nk))
                    loop_v.append(vc)
                    cur = nk
                if cur == start_k and 3 <= len(loop_v) <= 48:
                    for k in range(1, len(loop_v) - 1):
                        out.append(SmdTriangle(mat, [loop_v[0], loop_v[k], loop_v[k + 1]]))
    elif operation == "fix_damaged":
        from sparta_studio.core.poly_optimizer import remove_degenerate_and_duplicate_tris
        valid_tris = [t for t in tris if all(all(math.isfinite(x) for x in v.pos + v.norm + v.uv) for v in t.verts)]
        out, _ = remove_degenerate_and_duplicate_tris(valid_tris)
        return transform_smd(SmdData(smd.nodes, smd.skeleton_lines, out, smd.bind_pose), recompute_normals=True)
    else:
        out = list(tris)

    return SmdData(smd.nodes, smd.skeleton_lines, out, smd.bind_pose)


def create_primitive_mdl(
    primitive: str,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    size: float = 24.0,
    color_rgb: tuple[int, int, int] = (200, 165, 65),
) -> dict[str, Any]:
    """Create a brand new GoldSrc CS 1.6 MDL primitive (cube, sphere, cylinder, cone, plane) from scratch (Section 11)."""
    work = Path(work_dir).resolve()
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)
    tex_dir = work / "textures"
    tex_dir.mkdir(parents=True, exist_ok=True)

    if primitive == "sphere":
        tm = trimesh.creation.icosphere(subdivisions=2, radius=size * 0.5)
    elif primitive == "cylinder":
        tm = trimesh.creation.cylinder(radius=size * 0.35, height=size, sections=20)
    elif primitive == "cone":
        tm = trimesh.creation.cone(radius=size * 0.4, height=size, sections=20)
    elif primitive == "plane":
        tm = trimesh.creation.box(extents=[size, size, 0.5])
    else:
        tm = trimesh.creation.box(extents=[size, size, size])

    # Place bottom on Z=0
    verts = tm.vertices.copy()
    verts[:, 2] -= verts[:, 2].min()
    norms = tm.vertex_normals
    mn, span = verts.min(axis=0), np.maximum(verts.max(axis=0) - verts.min(axis=0), 1e-4)

    # Create textured checker/metallic BMP
    img = Image.new("RGB", (128, 128), color_rgb)
    quantize_pil_to_goldsrc_bmp(img, tex_dir / f"{primitive}.bmp")

    tris: list[SmdTriangle] = []
    for f in tm.faces:
        vs = []
        for idx in f:
            p = verts[idx]
            n = norms[idx]
            u = float((p[0] - mn[0]) / span[0])
            v = float((p[2] - mn[2]) / span[2])
            vs.append(SmdVertex(0, p.tolist(), n.tolist(), [u, v]))
        tris.append(SmdTriangle(f"{primitive}.bmp", vs))

    nodes = [SmdNode(0, "root", -1)]
    skel = ["time 0", "0 0.000000 0.000000 0.000000 0.000000 0.000000 0.000000"]
    write_smd(work / "ref.smd", SmdData(nodes, skel, tris))
    write_smd(work / "idle.smd", SmdData(nodes, skel, []))
    qc = work / f"{out_t.stem}.qc"
    qc.write_bytes((f'$modelname "{out_t.name}"\n$cd "."\n$cdtexture "./textures/"\n$cliptotextures\n$scale 1.0\n\n'
        f'$body "studio" "ref"\n$flags 0\n$eyeposition 0 0 {size * 0.5:.2f}\n'
        f'$sequence "idle" "idle" fps 30 loop\n').replace("\r\n", "\n").encode("latin-1", errors="replace"))
    comp = compile_qc(qc, cwd=work)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка создания примитива:\n{comp['hint']}")
    if Path(comp["mdl_path"]).resolve() != out_t:
        shutil.copy2(comp["mdl_path"], out_t)
    return {"mdl_path": str(out_t), "mdl_size": out_t.stat().st_size, "validation": comp["validation"]}


def apply_geometry_edit_to_mdl(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    operation: str = "transform",
    kwargs: dict[str, Any] | None = None,
    only_submodel: str | None = None,
) -> dict[str, Any]:
    """Decompile MDL, apply transform or topology edit to reference SMDs, recompile and validate."""
    src = Path(mdl_path).resolve()
    work = Path(work_dir).resolve()
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)
    kw = kwargs or {}

    dec = decompile_mdl(src, work / "dec")
    refs = parse_qc_reference_smds(dec["qc_path"])
    raw_qc = dec["qc_path"].read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)
    seen: set[Path] = set()

    for r in refs:
        sp = r["smd_path"]
        if not sp or sp in seen:
            continue
        if only_submodel and r["smd_ref"] != only_submodel and sp.stem != only_submodel:
            continue
        seen.add(sp)
        smd = parse_smd(sp)
        if operation == "transform":
            smd2 = transform_smd(smd, **kw)
        else:
            smd2 = edit_smd_topology(smd, operation=operation, **kw)
        write_smd(sp, smd2)

    dec["qc_path"].write_bytes((sanitize_qc_for_goldsrc(raw_qc, modelname=out_t.name)).replace("\r\n", "\n").encode("latin-1", errors="replace"))
    comp = compile_qc(dec["qc_path"], cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=src)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка перекомпиляции после правки геометрии:\n{comp['hint']}")
    shutil.copy2(comp["mdl_path"], out_t)
    return {"mdl_path": str(out_t), "mdl_size": out_t.stat().st_size, "compile_log": comp["log"], "validation": comp["validation"]}
