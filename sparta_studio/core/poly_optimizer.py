"""Intelligent 8-Mode QEM Polycount Optimizer, Visual Error Guard, and LOD Generator (Section 5)."""

from __future__ import annotations

import math
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

import fast_simplification
import numpy as np
from scipy.spatial import cKDTree

from sparta_studio.app_info import COMPATIBILITY_PROFILES, HAND_MATERIAL_KEYWORDS
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.smd_qc import (
    SmdData,
    SmdTriangle,
    SmdVertex,
    compile_qc,
    decompile_mdl,
    extract_texrendermode_flags,
    parse_qc_reference_smds,
    parse_smd,
    sanitize_qc_for_goldsrc,
    write_smd,
)


OPTIMIZER_MODES: dict[str, dict[str, Any]] = {
    "lossless": {
        "name_ru": "Без потерь (Lossless — только избыточные грани)",
        "default_reduction": 0.35,
        "max_error_limit": 0.04,
        "agg": 3.0,
        "lossless": True,
    },
    "max_quality": {
        "name_ru": "Максимальное качество (порог отклонения ≤ 0.10)",
        "default_reduction": 0.30,
        "max_error_limit": 0.10,
        "agg": 4.0,
        "lossless": False,
    },
    "balanced": {
        "name_ru": "Сбалансированный (оптимум CS 1.6 FPS / качество)",
        "default_reduction": 0.42,
        "max_error_limit": 0.28,
        "agg": 5.5,
        "lossless": False,
    },
    "max_perf": {
        "name_ru": "Максимальная производительность (слабые ПК / большие паки)",
        "default_reduction": 0.65,
        "max_error_limit": 0.65,
        "agg": 7.5,
        "lossless": False,
    },
    "target_percent": {
        "name_ru": "Уменьшение на заданный процент",
        "default_reduction": 0.40,
        "max_error_limit": 0.45,
        "agg": 5.5,
        "lossless": False,
    },
    "target_triangles": {
        "name_ru": "Указанное количество треугольников",
        "default_reduction": 0.40,
        "max_error_limit": 0.60,
        "agg": 6.0,
        "lossless": False,
    },
    "auto_cs16": {
        "name_ru": "Автоподбор под ограничения Steam CS 1.6 (≤2048 вершин)",
        "default_reduction": 0.35,
        "max_error_limit": 0.35,
        "agg": 5.0,
        "lossless": False,
    },
    "max_within_error": {
        "name_ru": "Макс. сокращение в пределах допустимой погрешности",
        "default_reduction": 0.70,
        "max_error_limit": 0.15,
        "agg": 4.5,
        "lossless": False,
    },
}


def _is_hand_mat(mat: str) -> bool:
    low = mat.lower()
    return any(k in low for k in HAND_MATERIAL_KEYWORDS)


def remove_degenerate_and_duplicate_tris(tris: list[SmdTriangle], min_area: float = 1e-9) -> tuple[list[SmdTriangle], int]:
    clean: list[SmdTriangle] = []
    seen: set[tuple] = set()
    for tri in tris:
        p0 = np.array(tri.verts[0].pos, dtype=np.float64)
        p1 = np.array(tri.verts[1].pos, dtype=np.float64)
        p2 = np.array(tri.verts[2].pos, dtype=np.float64)
        if float(np.linalg.norm(np.cross(p1 - p0, p2 - p0))) <= min_area:
            continue
        sig = (
            tri.material.lower(),
            tuple(sorted((round(v.pos[0], 4), round(v.pos[1], 4), round(v.pos[2], 4)) for v in tri.verts)),
        )
        if sig in seen:
            continue
        seen.add(sig)
        clean.append(tri)
    return clean, len(tris) - len(clean)


def _count_open_edges(faces: np.ndarray) -> int:
    """Count boundary/open edges (edges belonging to only 1 triangle) to guarantee zero mesh holes."""
    if len(faces) == 0:
        return 0
    e01 = np.sort(faces[:, [0, 1]], axis=1)
    e12 = np.sort(faces[:, [1, 2]], axis=1)
    e20 = np.sort(faces[:, [2, 0]], axis=1)
    edges = np.vstack([e01, e12, e20])
    _, counts = np.unique(edges, axis=0, return_counts=True)
    return int(np.sum(counts == 1))


def _label_uv_islands(tris: list[SmdTriangle]) -> np.ndarray:
    """Assign each triangle a UV-island ID so UV projection never jumps across texture seams."""
    n = len(tris)
    labels = np.zeros((n,), dtype=np.int32)
    if n < 2:
        return labels
    vert_to_tris: dict[tuple, list[int]] = defaultdict(list)
    tri_keys: list[list[tuple]] = []
    for ti, tri in enumerate(tris):
        ks = []
        for v in tri.verts:
            k = (round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3), round(v.uv[0], 3), round(v.uv[1], 3))
            ks.append(k)
            vert_to_tris[k].append(ti)
        tri_keys.append(ks)
    visited = [False] * n
    cur_id = 0
    for s in range(n):
        if visited[s]:
            continue
        stack = [s]
        visited[s] = True
        while stack:
            cur = stack.pop()
            labels[cur] = cur_id
            for k in tri_keys[cur]:
                for nb in vert_to_tris[k]:
                    if not visited[nb]:
                        visited[nb] = True
                        stack.append(nb)
        cur_id += 1
    return labels


def _project_corners_exact(
    query_pts: np.ndarray,
    orig_v0: np.ndarray,
    orig_v1: np.ndarray,
    orig_v2: np.ndarray,
    orig_uvs: np.ndarray,
    orig_norms: np.ndarray,
    orig_bones: np.ndarray,
    orig_islands: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float, float]:
    """
    Fast cKDTree-accelerated exact point-to-triangle barycentric projection.
    When orig_islands is provided, all 3 corners of each simplified triangle are projected onto
    the triangle's dominant UV island so textures never stretch across UV seams while 3D geometry stays watertight!
    """
    n_q, n_t = len(query_pts), len(orig_v0)
    out_uv = np.zeros((n_q, 2), dtype=np.float64)
    out_norm = np.zeros((n_q, 3), dtype=np.float64)
    out_bone = np.zeros((n_q,), dtype=np.int32)
    if n_q == 0 or n_t == 0:
        return out_uv, out_norm, out_bone, 0.0, 0.0

    ab = orig_v1 - orig_v0
    ac = orig_v2 - orig_v0
    centroids = (orig_v0 + orig_v1 + orig_v2) / 3.0
    tree = cKDTree(centroids)

    # Pre-build per-island KD-trees when multiple UV islands exist
    island_trees: dict[int, tuple[np.ndarray, cKDTree]] = {}
    if orig_islands is not None and len(orig_islands) == n_t:
        uniq_isl = np.unique(orig_islands)
        if len(uniq_isl) > 1:
            for isl in uniq_isl:
                idxs = np.where(orig_islands == isl)[0]
                island_trees[int(isl)] = (idxs, cKDTree(centroids[idxs]))

    k_cand = min(n_t, 28)
    dists_sq = np.zeros((n_q,), dtype=np.float64)

    def _project_single(p: np.ndarray, cids: np.ndarray) -> tuple[np.ndarray, np.ndarray, int, float]:
        a = orig_v0[cids]
        e0 = ab[cids]
        e1 = ac[cids]
        ap = p[None, :] - a
        d1 = np.einsum("ij,ij->i", e0, ap)
        d2 = np.einsum("ij,ij->i", e1, ap)
        dot00 = np.einsum("ij,ij->i", e0, e0)
        dot01 = np.einsum("ij,ij->i", e0, e1)
        dot11 = np.einsum("ij,ij->i", e1, e1)
        denom = dot00 * dot11 - dot01 * dot01
        safe_d = np.where(np.abs(denom) > 1e-12, denom, 1.0)
        u = (dot11 * d1 - dot01 * d2) / safe_d
        v = (dot00 * d2 - dot01 * d1) / safe_d
        w = 1.0 - u - v

        outside = (u < 0.0) | (v < 0.0) | (w < 0.0) | (np.abs(denom) <= 1e-12)
        if np.any(outside):
            bp = p[None, :] - orig_v1[cids]
            t_ab = np.clip(d1 / np.where(dot00 > 1e-12, dot00, 1.0), 0.0, 1.0)
            p_ab = a + e0 * t_ab[:, None]
            dist_ab = np.einsum("ij,ij->i", p[None, :] - p_ab, p[None, :] - p_ab)
            t_ac = np.clip(d2 / np.where(dot11 > 1e-12, dot11, 1.0), 0.0, 1.0)
            p_ac = a + e1 * t_ac[:, None]
            dist_ac = np.einsum("ij,ij->i", p[None, :] - p_ac, p[None, :] - p_ac)
            bc = orig_v2[cids] - orig_v1[cids]
            dot_bc = np.einsum("ij,ij->i", bc, bc)
            t_bc = np.clip(np.einsum("ij,ij->i", bc, bp) / np.where(dot_bc > 1e-12, dot_bc, 1.0), 0.0, 1.0)
            p_bc = orig_v1[cids] + bc * t_bc[:, None]
            dist_bc = np.einsum("ij,ij->i", p[None, :] - p_bc, p[None, :] - p_bc)
            best_e = np.argmin(np.stack([dist_ab, dist_ac, dist_bc], axis=1), axis=1)
            for idx_o in np.where(outside)[0]:
                be = best_e[idx_o]
                if be == 0:
                    u[idx_o], v[idx_o], w[idx_o] = t_ab[idx_o], 0.0, 1.0 - t_ab[idx_o]
                elif be == 1:
                    u[idx_o], v[idx_o], w[idx_o] = 0.0, t_ac[idx_o], 1.0 - t_ac[idx_o]
                else:
                    u[idx_o], v[idx_o], w[idx_o] = 1.0 - t_bc[idx_o], t_bc[idx_o], 0.0

        closest = w[:, None] * a + u[:, None] * orig_v1[cids] + v[:, None] * orig_v2[cids]
        d2_arr = np.einsum("ij,ij->i", p[None, :] - closest, p[None, :] - closest)
        bl = int(np.argmin(d2_arr))
        tid = int(cids[bl])
        bw, bu, bv = float(w[bl]), float(u[bl]), float(v[bl])
        uv_i = bw * orig_uvs[tid, 0] + bu * orig_uvs[tid, 1] + bv * orig_uvs[tid, 2]
        n_i = bw * orig_norms[tid, 0] + bu * orig_norms[tid, 1] + bv * orig_norms[tid, 2]
        nl = float(np.linalg.norm(n_i))
        n_i = n_i / nl if nl > 1e-8 else np.array([0.0, 0.0, 1.0])
        dom = int(np.argmax([bw, bu, bv]))
        return uv_i, n_i, int(orig_bones[tid, dom]), max(0.0, float(d2_arr[bl]))

    if island_trees and (n_q % 3 == 0):
        n_tri_q = n_q // 3
        tri_centers = query_pts.reshape(n_tri_q, 3, 3).mean(axis=1)
        _, center_nearest = tree.query(tri_centers, k=1)
        for fi in range(n_tri_q):
            isl_id = int(orig_islands[int(center_nearest[fi])])
            isl_idxs, isl_tree = island_trees[isl_id]
            k_isl = min(len(isl_idxs), 24)
            pts3 = query_pts[fi * 3 : fi * 3 + 3]
            _, loc_nb = isl_tree.query(pts3, k=k_isl)
            if k_isl == 1:
                loc_nb = loc_nb[:, None]
            for ci in range(3):
                cids = isl_idxs[loc_nb[ci]]
                uv_i, n_i, b_i, d2v = _project_single(pts3[ci], cids)
                gi = fi * 3 + ci
                out_uv[gi] = uv_i
                out_norm[gi] = n_i
                out_bone[gi] = b_i
                dists_sq[gi] = d2v
    else:
        _, cand_all = tree.query(query_pts, k=k_cand)
        if k_cand == 1:
            cand_all = cand_all[:, None]
        for gi in range(n_q):
            uv_i, n_i, b_i, d2v = _project_single(query_pts[gi], cand_all[gi])
            out_uv[gi] = uv_i
            out_norm[gi] = n_i
            out_bone[gi] = b_i
            dists_sq[gi] = d2v

    max_err = math.sqrt(float(dists_sq.max())) if len(dists_sq) else 0.0
    rms_err = math.sqrt(float(dists_sq.mean())) if len(dists_sq) else 0.0
    return out_uv, out_norm, out_bone, max_err, rms_err


def _decimate_chart(
    tris: list[SmdTriangle],
    target_reduction: float,
    lossless: bool,
    agg: float,
    preserve_uv_seams: bool,
) -> tuple[list[SmdTriangle], float, float]:
    """
    Watertight QEM decimation for a material cluster:
      - Welds vertices by 3D position so UV seams & bone joints NEVER crack open!
      - Passes preserve_border=True to fast_simplification so material boundaries and bodypart
        seams (e.g. 8-part HD player models) stay 100% locked with ZERO holes!
      - Verifies open-edge count after decimation (rejects any pass that introduces a hole).
      - Projects UV coordinates strictly per UV island so textures never stretch across seams.
    """
    n_tris = len(tris)
    if n_tris < 12 or (not lossless and target_reduction <= 0.005):
        return tris, 0.0, 0.0

    mat_name = tris[0].material
    vert_map: dict[tuple, int] = {}
    pts_list: list[list[float]] = []
    faces_list: list[list[int]] = []

    orig_v0 = np.empty((n_tris, 3), dtype=np.float64)
    orig_v1 = np.empty((n_tris, 3), dtype=np.float64)
    orig_v2 = np.empty((n_tris, 3), dtype=np.float64)
    orig_uvs = np.empty((n_tris, 3, 2), dtype=np.float64)
    orig_norms = np.empty((n_tris, 3, 3), dtype=np.float64)
    orig_bones = np.empty((n_tris, 3), dtype=np.int32)

    for ti, tri in enumerate(tris):
        orig_v0[ti] = tri.verts[0].pos
        orig_v1[ti] = tri.verts[1].pos
        orig_v2[ti] = tri.verts[2].pos
        f_idx: list[int] = []
        for vi, v in enumerate(tri.verts):
            orig_uvs[ti, vi] = v.uv
            orig_norms[ti, vi] = v.norm
            orig_bones[ti, vi] = v.bone
            # Always weld strictly by 3D position to keep mesh watertight across UV & bone seams!
            key = (round(v.pos[0], 4), round(v.pos[1], 4), round(v.pos[2], 4))
            idx = vert_map.get(key)
            if idx is None:
                idx = len(pts_list)
                vert_map[key] = idx
                pts_list.append(list(v.pos))
            f_idx.append(idx)
        if f_idx[0] != f_idx[1] and f_idx[1] != f_idx[2] and f_idx[2] != f_idx[0]:
            faces_list.append(f_idx)

    if len(faces_list) < 12:
        return tris, 0.0, 0.0

    pts_np = np.asarray(pts_list, dtype=np.float64)
    faces_np = np.asarray(faces_list, dtype=np.int32)
    orig_open_edges = _count_open_edges(faces_np)
    max_red = max(0.0, min(0.90, 1.0 - 10.0 / float(len(faces_np))))
    eff_red = min(target_reduction, max_red)

    new_pts, new_faces = None, None
    # Try with preserve_border=True; if holes appear (open edges increase), retry gentler or keep original!
    attempts = [(eff_red, agg), (eff_red * 0.65, min(agg, 4.5)), (eff_red * 0.35, 3.5)] if not lossless else [(max(0.05, eff_red), min(agg, 3.5))]
    for try_red, try_agg in attempts:
        if try_red < 0.02 and not lossless:
            break
        try:
            cand_pts, cand_faces = fast_simplification.simplify(
                pts_np, faces_np,
                target_reduction=try_red,
                agg=try_agg,
                lossless=lossless,
                preserve_border=True,
            )
        except TypeError:
            # fast_simplification 0.1.7 (Python 3.8 Win7/8/8.1 build): no preserve_border/lossless kwargs,
            # border locking is enabled internally in C++ Simplify.h and reinforced by _count_open_edges below.
            try:
                cand_pts, cand_faces = fast_simplification.simplify(
                    pts_np, faces_np,
                    target_reduction=try_red,
                    agg=max(1, int(round(try_agg))),
                )
            except Exception:
                continue
        except Exception:
            continue
        if len(cand_faces) == 0 or len(cand_faces) >= len(tris):
            continue
        # Guarantee ZERO new mesh holes!
        if _count_open_edges(cand_faces) <= orig_open_edges:
            new_pts, new_faces = cand_pts, cand_faces
            break

    if new_pts is None or new_faces is None:
        return tris, 0.0, 0.0

    n_f = len(new_faces)
    corner_pts = np.empty((n_f * 3, 3), dtype=np.float64)
    for fi, f in enumerate(new_faces):
        p0, p1, p2 = new_pts[int(f[0])], new_pts[int(f[1])], new_pts[int(f[2])]
        c = (p0 + p1 + p2) / 3.0
        corner_pts[fi * 3 + 0] = p0 * 0.996 + c * 0.004
        corner_pts[fi * 3 + 1] = p1 * 0.996 + c * 0.004
        corner_pts[fi * 3 + 2] = p2 * 0.996 + c * 0.004

    orig_islands = _label_uv_islands(tris) if preserve_uv_seams else None
    new_uvs, new_norms, _corner_bones, max_err, rms_err = _project_corners_exact(
        corner_pts, orig_v0, orig_v1, orig_v2, orig_uvs, orig_norms, orig_bones, orig_islands=orig_islands
    )

    # CRITICAL FOR SKELETAL ANIMATION (GoldSrc 1-bone rigid skinning):
    # Assign ONE consistent bone index per unique 3D vertex new_pts[vi] (NOT per triangle corner!),
    # otherwise adjacent triangles sharing a vertex pull apart into spikes/tears during animations!
    orig_v_pts = np.vstack([orig_v0, orig_v1, orig_v2])
    orig_v_bones = np.concatenate([orig_bones[:, 0], orig_bones[:, 1], orig_bones[:, 2]])
    v_tree = cKDTree(orig_v_pts)
    _, nearest_v = v_tree.query(new_pts, k=1)
    vert_bones = orig_v_bones[nearest_v]

    out_tris: list[SmdTriangle] = []
    for fi, f in enumerate(new_faces):
        i0, i1, i2 = int(f[0]), int(f[1]), int(f[2])
        if i0 == i1 or i1 == i2 or i2 == i0:
            continue
        p0, p1, p2 = new_pts[i0], new_pts[i1], new_pts[i2]
        fn = np.cross(p1 - p0, p2 - p0)
        if float(np.linalg.norm(fn)) <= 1e-9:
            continue
        c0, c1, c2 = fi * 3, fi * 3 + 1, fi * 3 + 2
        order = [(i0, c0), (i1, c1), (i2, c2)]
        if float(np.dot(fn, new_norms[c0] + new_norms[c1] + new_norms[c2])) < 0.0:
            order = [(i0, c0), (i2, c2), (i1, c1)]
        out_tris.append(
            SmdTriangle(
                mat_name,
                [
                    SmdVertex(
                        int(vert_bones[vi]),
                        [float(new_pts[vi, 0]), float(new_pts[vi, 1]), float(new_pts[vi, 2])],
                        [float(new_norms[ci, 0]), float(new_norms[ci, 1]), float(new_norms[ci, 2])],
                        [float(new_uvs[ci, 0]), float(new_uvs[ci, 1])],
                    )
                    for vi, ci in order
                ],
            )
        )
    return (out_tris, max_err, rms_err) if out_tris else (tris, 0.0, 0.0)


def _run_smd_pass(
    cleaned: list[SmdTriangle],
    smd: SmdData,
    eff_red: float,
    lossless: bool,
    agg: float,
    protect_hands: bool,
    protected_materials: set[str],
    preserve_uv_seams: bool,
    preserve_bone_seams: bool,
) -> tuple[list[SmdTriangle], float, float]:
    protected: list[SmdTriangle] = []
    work: list[SmdTriangle] = []
    for t in cleaned:
        ml = t.material.lower()
        if (protect_hands and _is_hand_mat(t.material)) or (ml in protected_materials):
            protected.append(t)
        else:
            work.append(t)

    # Group strictly by material (NEVER split by single bone or UV island before QEM, otherwise joints/seams tear open!)
    # Border preservation (preserve_border=True) locks all material & bodypart edges seamlessly.
    clusters: dict[str, list[SmdTriangle]] = defaultdict(list)
    for t in work:
        clusters[t.material.lower()].append(t)

    out_tris: list[SmdTriangle] = list(protected)
    max_e, rms_sum, rms_cnt = 0.0, 0.0, 0

    for _mat_key, c_tris in clusters.items():
        # Gently dampen reduction on tiny bone-heavy detail parts when bone seam protection is on
        eff_agg = min(agg, 4.8) if preserve_bone_seams else agg
        dec_t, me, re_ = _decimate_chart(c_tris, eff_red, lossless, eff_agg, preserve_uv_seams)
        out_tris.extend(dec_t)
        if me > max_e:
            max_e = me
        rms_sum += re_ * re_ * len(dec_t)
        rms_cnt += len(dec_t)

    rms_e = math.sqrt(rms_sum / max(1, rms_cnt))
    return out_tris, max_e, rms_e


def optimize_smd(
    smd: SmdData,
    mode: str = "balanced",
    target_reduction: float = 0.40,
    target_triangles: int | None = None,
    max_error_threshold: float | None = None,
    protect_hands: bool = True,
    protected_materials: set[str] | None = None,
    preserve_uv_seams: bool = True,
    preserve_bone_seams: bool = True,
    stop_on_error_exceeded: bool = True,
) -> tuple[SmdData, dict[str, Any]]:
    """
    Professional 8-mode QEM optimizer with automatic error-ceiling guard (Section 5).
    Stops automatically if further simplification exceeds visual error tolerance!
    """
    orig_count = len(smd.triangles)
    if orig_count == 0:
        return smd, {"before_tris": 0, "after_tris": 0, "reduction_pct": 0.0, "max_deviation": 0.0, "rms_deviation": 0.0}

    cleaned, removed_degen = remove_degenerate_and_duplicate_tris(smd.triangles)
    prot_mats = {m.lower() for m in (protected_materials or set())}
    cfg = OPTIMIZER_MODES.get(mode, OPTIMIZER_MODES["balanced"])

    is_lossless = bool(cfg["lossless"])
    agg = float(cfg["agg"])
    err_limit = float(max_error_threshold) if (max_error_threshold is not None and max_error_threshold > 0) else float(cfg["max_error_limit"])

    # Determine desired reduction fraction
    if mode == "target_triangles" and target_triangles and target_triangles > 0:
        eff_red = max(0.0, min(0.88, 1.0 - target_triangles / float(max(1, len(cleaned)))))
    elif mode == "auto_cs16":
        uniq_v = len({(v.bone, round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3)) for t in cleaned for v in t.verts})
        if uniq_v <= 1900 and len(cleaned) <= 2600:
            is_lossless = True
            eff_red = 0.30
        else:
            eff_red = max(0.20, min(0.82, 1.0 - (1800.0 / float(max(1, uniq_v)))))
    elif mode in ("target_percent", "max_within_error"):
        eff_red = max(0.05, min(0.88, target_reduction))
    else:
        eff_red = max(0.05, min(0.85, target_reduction if target_reduction > 0 else cfg["default_reduction"]))

    stopped_by_guard = False

    if mode == "max_within_error" or (stop_on_error_exceeded and not is_lossless and err_limit > 0):
        # Search for highest safe reduction <= eff_red that stays within err_limit
        best_tris, best_me, best_re = cleaned, 0.0, 0.0
        lo, hi = 0.0, eff_red
        # First try full requested eff_red directly (fast path)
        cand_tris, cand_me, cand_re = _run_smd_pass(
            cleaned, smd, eff_red, is_lossless, agg, protect_hands, prot_mats, preserve_uv_seams, preserve_bone_seams
        )
        if cand_me <= err_limit:
            best_tris, best_me, best_re = cand_tris, cand_me, cand_re
        else:
            stopped_by_guard = True
            # Binary search 4 iterations to find max safe reduction under error threshold
            for _ in range(4):
                mid = (lo + hi) * 0.5
                if mid < 0.04:
                    break
                ct, cme, cre = _run_smd_pass(
                    cleaned, smd, mid, False, max(3.5, agg - 1.0), protect_hands, prot_mats, preserve_uv_seams, preserve_bone_seams
                )
                if cme <= err_limit:
                    best_tris, best_me, best_re = ct, cme, cre
                    lo = mid
                else:
                    hi = mid
        out_tris, max_err, rms_err = best_tris, best_me, best_re
    else:
        out_tris, max_err, rms_err = _run_smd_pass(
            cleaned, smd, eff_red, is_lossless, agg, protect_hands, prot_mats, preserve_uv_seams, preserve_bone_seams
        )

    after_count = len(out_tris)
    red_pct = round((1.0 - after_count / float(orig_count)) * 100.0, 2) if orig_count else 0.0
    before_verts = len({(v.bone, round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3)) for t in smd.triangles for v in t.verts})
    after_verts = len({(v.bone, round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3)) for t in out_tris for v in t.verts})

    new_smd = SmdData(smd.nodes, smd.skeleton_lines, out_tris, smd.bind_pose)
    stats = {
        "before_tris": orig_count,
        "after_tris": after_count,
        "reduction_pct": red_pct,
        "before_verts": before_verts,
        "after_verts": after_verts,
        "removed_degenerate": removed_degen,
        "max_deviation": round(max_err, 4),
        "rms_deviation": round(rms_err, 4),
        "stopped_by_error_guard": stopped_by_guard,
        "error_limit": err_limit,
    }
    return new_smd, stats


def optimize_mdl_file(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    mode: str = "balanced",
    target_reduction: float = 0.40,
    target_triangles: int | None = None,
    max_error_threshold: float | None = None,
    protect_hands: bool = True,
    protected_materials: set[str] | None = None,
    preserve_uv_seams: bool = True,
    preserve_bone_seams: bool = True,
    stop_on_error_exceeded: bool = True,
    only_submodel: str | None = None,
) -> dict[str, Any]:
    """Full MDL optimize pipeline: decompile -> optimize reference SMDs -> compile via studiomdl -> validate."""
    src = Path(mdl_path).resolve()
    work = Path(work_dir).resolve()
    out = Path(out_mdl_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    before_size = src.stat().st_size

    dec = decompile_mdl(src, work / "dec")
    refs = parse_qc_reference_smds(dec["qc_path"])
    seen: set[Path] = set()
    sub_stats = []
    tot_b, tot_a, tot_vb, tot_va = 0, 0, 0, 0
    max_dev, rms_dev = 0.0, 0.0
    any_guard = False

    for r in refs:
        sp: Path | None = r["smd_path"]
        if not sp or sp in seen:
            continue
        if only_submodel and r["smd_ref"] != only_submodel and sp.stem != only_submodel:
            continue
        seen.add(sp)
        smd = parse_smd(sp)
        new_smd, st = optimize_smd(
            smd,
            mode=mode,
            target_reduction=target_reduction,
            target_triangles=target_triangles,
            max_error_threshold=max_error_threshold,
            protect_hands=protect_hands,
            protected_materials=protected_materials,
            preserve_uv_seams=preserve_uv_seams,
            preserve_bone_seams=preserve_bone_seams,
            stop_on_error_exceeded=stop_on_error_exceeded,
        )
        write_smd(sp, new_smd)
        tot_b += st["before_tris"]
        tot_a += st["after_tris"]
        tot_vb += st["before_verts"]
        tot_va += st["after_verts"]
        max_dev = max(max_dev, st["max_deviation"])
        rms_dev = max(rms_dev, st["rms_deviation"])
        any_guard = any_guard or st["stopped_by_error_guard"]
        sub_stats.append({"smd": sp.name, **st})

    raw_qc = dec["qc_path"].read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)
    dec["qc_path"].write_bytes((sanitize_qc_for_goldsrc(raw_qc, modelname=out.name)).replace("\r\n", "\n").encode("latin-1", errors="replace"))
    comp = compile_qc(dec["qc_path"], cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=src)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка компиляции после Poly-оптимизации:\n{comp['hint']}\n{comp['log'][-1500:]}")

    shutil.copy2(comp["mdl_path"], out)
    after_size = out.stat().st_size
    parsed = parse_mdl(out, decode_animations=False)
    return {
        "mdl_path": str(out),
        "before_tris": tot_b,
        "after_tris": tot_a,
        "reduction_pct": round((1.0 - tot_a / float(max(1, tot_b))) * 100.0, 2),
        "before_verts": tot_vb,
        "after_verts": tot_va,
        "before_size": before_size,
        "after_size": after_size,
        "size_saved_pct": round((1.0 - after_size / float(max(1, before_size))) * 100.0, 2),
        "texture_memory_bytes": parsed.texture_memory_bytes(),
        "max_deviation": round(max_dev, 4),
        "rms_deviation": round(rms_dev, 4),
        "stopped_by_error_guard": any_guard,
        "submodels": sub_stats,
        "compile_log": comp["log"],
        "validation": comp["validation"],
    }


def generate_lod_models(
    mdl_path: str | Path,
    work_dir: str | Path,
    out_dir: str | Path,
    lod_levels: list[tuple[str, float]] | None = None,
) -> list[dict[str, Any]]:
    """Generate separate LOD1 / LOD2 / LOD3 lightweight CS 1.6 MDL variants (Section 5)."""
    src = Path(mdl_path).resolve()
    out_d = Path(out_dir).resolve()
    out_d.mkdir(parents=True, exist_ok=True)
    levels = lod_levels or [("lod1", 0.30), ("lod2", 0.55), ("lod3", 0.72)]
    results = []
    for tag, red in levels:
        out_f = out_d / f"{src.stem}_{tag}.mdl"
        res = optimize_mdl_file(
            src, Path(work_dir) / tag, out_f,
            mode="target_percent",
            target_reduction=red,
            max_error_threshold=0.85,
            stop_on_error_exceeded=False,
        )
        res["lod_tag"] = tag
        results.append(res)
    return results
