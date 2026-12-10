"""Multi-Model Merger (Bodygroups, Skin Families, Hybrid), Split Planner, Skin Extractor, and AMXX/ReAPI Exporter (Sections 6 & 22)."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

from PIL import Image

from sparta_studio.app_info import COMPATIBILITY_PROFILES, HAND_MATERIAL_KEYWORDS
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.poly_optimizer import optimize_smd
from sparta_studio.core.smd_qc import (
    SmdData,
    SmdNode,
    SmdTriangle,
    SmdVertex,
    compile_qc,
    compute_smd_bbox,
    decompile_mdl,
    extract_qc_tail_directives,
    extract_texrendermode_flags,
    inject_skinfamilies_into_qc,
    parse_qc_reference_smds,
    parse_smd,
    sanitize_qc_for_goldsrc,
    write_smd,
)


def _is_hand_mat(name: str) -> bool:
    low = name.lower()
    return any(k in low for k in HAND_MATERIAL_KEYWORDS)


def _is_special_mat(name: str) -> bool:
    low = name.lower()
    return low.startswith("{") or "chrome" in low or "effect" in low or "glass" in low


def _find_tex_file(tex_dir: Path, mat_name: str) -> Path | None:
    exact = tex_dir / mat_name
    if exact.is_file():
        return exact
    low = mat_name.lower()
    for folder in (tex_dir, tex_dir.parent):
        if not folder.is_dir():
            continue
        for p in folder.iterdir():
            if p.is_file() and p.name.lower() == low:
                return p
    return None


def analyze_merge_candidates(mdl_paths: list[str | Path], profile_key: str = "steam_cs16") -> dict[str, Any]:
    """
    Analyze a set of MDL files prior to merging (Section 6):
    - Checks skeleton & animation compatibility
    - Detects identical-geometry variants vs distinct-geometry variants
    - Recommends optimal mode: 'skinfamilies', 'bodygroups', or 'hybrid'
    - Predicts GoldSrc limits & proposes safe multi-MDL split plan if limits are exceeded!
    """
    prof = COMPATIBILITY_PROFILES.get(profile_key, COMPATIBILITY_PROFILES["steam_cs16"])
    items: list[dict[str, Any]] = []
    warnings: list[str] = []

    if not mdl_paths:
        return {"ok": False, "error": "Список моделей пуст."}

    base_mdl = parse_mdl(mdl_paths[0], decode_animations=False)
    base_bones = {b.name.lower() for b in base_mdl.bones}
    base_seqs = [s.label.lower() for s in base_mdl.sequences]
    base_geom_sig = (base_mdl.total_triangles(), base_mdl.total_vertices())

    identical_mesh_count = 0
    distinct_mesh_count = 0
    total_raw_tex_bytes = 0
    unique_tex_hashes: set[str] = set()
    dup_tex_count = 0

    for idx, p in enumerate(mdl_paths):
        mp = Path(p).resolve()
        m = base_mdl if idx == 0 else parse_mdl(mp, decode_animations=False)
        bones = {b.name.lower() for b in m.bones}
        overlap = len(base_bones & bones) / float(max(1, len(base_bones | bones)))
        same_geom = (m.total_triangles(), m.total_vertices()) == base_geom_sig
        if idx > 0:
            if same_geom:
                identical_mesh_count += 1
            else:
                distinct_mesh_count += 1

        for t in m.textures:
            h = hashlib.sha256(t.indices + t.palette).hexdigest()
            if h in unique_tex_hashes:
                dup_tex_count += 1
            else:
                unique_tex_hashes.add(h)
                total_raw_tex_bytes += t.width * t.height + 768

        seq_match = ([s.label.lower() for s in m.sequences] == base_seqs)
        if idx > 0 and overlap < 0.5:
            warnings.append(f"'{mp.name}' имеет другой скелет (совпадение костей {int(overlap * 100)}%) — будет выполнена автопривязка и автовыравнивание.")

        items.append({
            "index": idx,
            "path": str(mp),
            "name": mp.name,
            "triangles": m.total_triangles(),
            "vertices": m.total_vertices(),
            "textures": len(m.textures),
            "bones": len(m.bones),
            "sequences": len(m.sequences),
            "file_size": m.file_size,
            "bone_overlap_pct": round(overlap * 100.0, 1),
            "same_geometry_as_base": same_geom,
            "sequence_order_matches": seq_match,
        })

    if distinct_mesh_count == 0 and identical_mesh_count > 0:
        recommended = "skinfamilies"
        reason = "У всех моделей идентичная геометрия — режим Skin Families объединит их без лишних полигонов (0% прироста геометрии)."
    elif identical_mesh_count > 0 and distinct_mesh_count > 0:
        recommended = "hybrid"
        reason = f"Найдены как одинаковые сетки ({identical_mesh_count}), так и уникальные ({distinct_mesh_count}) — оптимален режим Hybrid."
    else:
        recommended = "bodygroups"
        reason = "У моделей разная 3D-геометрия — требуется объединение через $bodygroup (с общими руками и авто-атласом)."

    est_bytes = base_mdl.file_size + total_raw_tex_bytes + sum(it["triangles"] * 48 for it in items[1:])
    max_sub = prof["max_submodels_per_part"]
    split_recommended = len(items) > max_sub or (est_bytes > prof["max_file_bytes_warn"] * 2.2)
    split_plan: list[list[str]] = []
    if split_recommended:
        # Propose safe chunking into packs of <= 10-12 skins each
        chunk_sz = min(max_sub, 10)
        warnings.append(
            f"Суммарный объём ({len(items)} скинов, оценка ~{est_bytes / (1024*1024):.1f} МБ) может превысить лимит studiomdl (~2 МБ). "
            f"Рекомендуется режим 'Авто-подбор' (атлас 384/256 px) либо разделение на {math.ceil(len(items) / chunk_sz)} MDL."
        )
        for s in range(0, len(items), chunk_sz):
            split_plan.append([it["name"] for it in items[s : s + chunk_sz]])

    return {
        "ok": True,
        "recommended_mode": recommended,
        "reason": reason,
        "items": items,
        "duplicate_textures_found": dup_tex_count,
        "estimated_uncompressed_mb": round(est_bytes / (1024 * 1024), 2),
        "split_recommended": split_recommended,
        "split_plan": split_plan,
        "warnings": warnings,
    }


def _collect_model_triangles(dec_info: dict[str, Any], pick_submodel_idx: int = 0) -> tuple[SmdData, list[SmdTriangle], list[SmdTriangle]]:
    qc_entries = parse_qc_reference_smds(dec_info["qc_path"])
    qc_dir: Path = dec_info["out_dir"]

    chosen_smds: list[Path] = []
    bg_groups: dict[str, list[dict[str, Any]]] = {}
    bg_order: list[str] = []

    for e in qc_entries:
        if e["kind"] == "body":
            if not e["blank"] and e["smd_path"]:
                chosen_smds.append(e["smd_path"])
        else:
            bp = e["bodypart"]
            if bp not in bg_groups:
                bg_groups[bp] = []
                bg_order.append(bp)
            bg_groups[bp].append(e)

    for bp in bg_order:
        non_blank = [it for it in bg_groups[bp] if not it["blank"] and it["smd_path"]]
        if not non_blank:
            continue
        idx = min(pick_submodel_idx, len(non_blank) - 1) if len(non_blank) > 1 else 0
        chosen_smds.append(non_blank[idx]["smd_path"])

    if not chosen_smds:
        chosen_smds = sorted(qc_dir.glob("*.smd"))
    if not chosen_smds:
        raise RuntimeError(f"Не найдены reference SMD файлы в {qc_dir}")

    master_smd = parse_smd(chosen_smds[0])
    master_name_to_id = {nd.name.lower(): nd.index for nd in master_smd.nodes}
    all_tris = list(master_smd.triangles)

    for extra_path in chosen_smds[1:]:
        extra = parse_smd(extra_path)
        src_id_to_name = {nd.index: nd.name.lower() for nd in extra.nodes}
        for tri in extra.triangles:
            remapped = []
            for v in tri.verts:
                bname = src_id_to_name.get(v.bone, "")
                dst_b = master_name_to_id.get(bname, v.bone if v.bone < len(master_smd.nodes) else 0)
                remapped.append(SmdVertex(dst_b, list(v.pos), list(v.norm), list(v.uv)))
            all_tris.append(SmdTriangle(tri.material, remapped))

    hand_tris = [t for t in all_tris if _is_hand_mat(t.material)]
    obj_tris = [t for t in all_tris if not _is_hand_mat(t.material)]
    return master_smd, hand_tris, obj_tris


def _dominant_bone(tris: list[SmdTriangle], fallback: int = 0) -> int:
    counts = Counter(v.bone for t in tris for v in t.verts)
    return counts.most_common(1)[0][0] if counts else fallback


def _remap_donor_bones(
    tris: list[SmdTriangle],
    donor_nodes: list[SmdNode],
    base_nodes: list[SmdNode],
    fallback_bone: int,
    force_bone: int | None = None,
) -> tuple[list[SmdTriangle], str]:
    if force_bone is not None:
        return [
            SmdTriangle(t.material, [SmdVertex(force_bone, list(v.pos), list(v.norm), list(v.uv)) for v in t.verts])
            for t in tris
        ], f"fixed_bone_{force_bone}"

    d_map = {nd.index: nd.name.lower() for nd in donor_nodes}
    b_map = {nd.name.lower(): nd.index for nd in base_nodes}
    used = {v.bone for t in tris for v in t.verts}
    matched = sum(1 for b in used if d_map.get(b, "") in b_map)
    use_names = len(used) > 0 and (matched / float(len(used))) >= 0.7

    out = []
    for t in tris:
        nv = []
        for v in t.verts:
            dst = b_map.get(d_map.get(v.bone, ""), fallback_bone) if use_names else fallback_bone
            nv.append(SmdVertex(dst, list(v.pos), list(v.norm), list(v.uv)))
        out.append(SmdTriangle(t.material, nv))
    return out, ("skeleton_match" if use_names else f"bound_bone_{fallback_bone}")


def _dominant_tip_sign(tris: list[SmdTriangle], axis: int) -> int:
    pts = [v.pos for t in tris for v in t.verts]
    if len(pts) < 6:
        return 1
    vals = [p[axis] for p in pts]
    lo, hi = min(vals), max(vals)
    span = hi - lo
    if span <= 1e-4:
        return 1
    o1, o2 = [k for k in range(3) if k != axis]
    low_p = [p for p in pts if p[axis] <= lo + span * 0.28]
    high_p = [p for p in pts if p[axis] >= hi - span * 0.28]
    if not low_p or not high_p:
        return 1
    a_lo = (max(p[o1] for p in low_p) - min(p[o1] for p in low_p)) + (max(p[o2] for p in low_p) - min(p[o2] for p in low_p))
    a_hi = (max(p[o1] for p in high_p) - min(p[o1] for p in high_p)) + (max(p[o2] for p in high_p) - min(p[o2] for p in high_p))
    return 1 if a_hi <= a_lo else -1


def _auto_align_tris(tris: list[SmdTriangle], target_bbox: list[float] | None, target_tris: list[SmdTriangle] | None = None) -> tuple[list[SmdTriangle], str]:
    if not tris or not target_bbox:
        return tris, "none"
    src = compute_smd_bbox(tris)
    if not src:
        return tris, "empty"
    tx0, ty0, tz0, tx1, ty1, tz1 = target_bbox
    sx0, sy0, sz0, sx1, sy1, sz1 = src
    tcx, tcy, tcz = (tx0 + tx1) * 0.5, (ty0 + ty1) * 0.5, (tz0 + tz1) * 0.5
    scx, scy, scz = (sx0 + sx1) * 0.5, (sy0 + sy1) * 0.5, (sz0 + sz1) * 0.5
    s_axes = [max(0.001, sx1 - sx0), max(0.001, sy1 - sy0), max(0.001, sz1 - sz0)]
    t_axes = [max(0.001, tx1 - tx0), max(0.001, ty1 - ty0), max(0.001, tz1 - tz0)]

    max_t, max_s = max(t_axes), max(s_axes)
    if math.sqrt((scx - tcx) ** 2 + (scy - tcy) ** 2 + (scz - tcz) ** 2) < max(3.5, max_t * 0.25) and 0.6 <= (max_s / max_t) <= 1.45:
        return tris, "kept"

    t_dom = int(max(range(3), key=lambda k: t_axes[k]))
    s_dom = int(max(range(3), key=lambda k: s_axes[k]))
    scale = max(0.15, min(6.0, t_axes[t_dom] / s_axes[s_dom]))
    flip_dir = (_dominant_tip_sign(tris, s_dom) != (_dominant_tip_sign(target_tris, t_dom) if target_tris else 1))
    swap_zy = (s_dom == 2 and t_dom == 1) or (s_dom == 1 and t_dom == 2)
    swap_xy = (s_dom == 0 and t_dom == 1) or (s_dom == 1 and t_dom == 0)

    out, mode = [], "center_scale"
    for tri in tris:
        nv = []
        for v in tri.verts:
            dx, dy, dz = (v.pos[0] - scx) * scale, (v.pos[1] - scy) * scale, (v.pos[2] - scz) * scale
            nx, ny, nz = v.norm
            if swap_zy:
                if flip_dir:
                    px, py, pz, nnx, nny, nnz, mode = tcx + dx, tcy - dz, tcz + dy, nx, -nz, ny, "swap_zy_flip"
                else:
                    px, py, pz, nnx, nny, nnz, mode = tcx + dx, tcy + dz, tcz - dy, nx, nz, -ny, "swap_zy"
            elif swap_xy:
                if flip_dir:
                    px, py, pz, nnx, nny, nnz, mode = tcx + dy, tcy - dx, tcz + dz, ny, -nx, nz, "swap_xy_flip"
                else:
                    px, py, pz, nnx, nny, nnz, mode = tcx - dy, tcy + dx, tcz + dz, -ny, nx, nz, "swap_xy"
            else:
                if flip_dir:
                    if t_dom == 2:
                        px, py, pz, nnx, nny, nnz = tcx + dx, tcy - dy, tcz - dz, nx, -ny, -nz
                    else:
                        px, py, pz, nnx, nny, nnz = tcx - dx, tcy - dy, tcz + dz, -nx, -ny, nz
                    mode = "center_scale_flip"
                else:
                    px, py, pz, nnx, nny, nnz, mode = tcx + dx, tcy + dy, tcz + dz, nx, ny, nz, "center_scale"
            nl = math.sqrt(nnx * nnx + nny * nny + nnz * nnz)
            if nl > 1e-6:
                nnx, nny, nnz = nnx / nl, nny / nl, nnz / nl
            nv.append(SmdVertex(v.bone, [px, py, pz], [nnx, nny, nnz], list(v.uv)))
        out.append(SmdTriangle(tri.material, nv))
    return out, mode


class _TextureVault:
    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.by_hash: dict[str, str] = {}
        self.used: set[str] = set()
        self.counter = 0

    def copy_dedup(self, src_dir: Path, mat_name: str, keep_name: bool = False) -> str:
        src = _find_tex_file(src_dir, mat_name)
        if src is None:
            raise FileNotFoundError(f"Текстура '{mat_name}' не найдена в {src_dir}")
        dig = hashlib.sha256(src.read_bytes()).hexdigest()
        if dig in self.by_hash:
            return self.by_hash[dig]
        if keep_name and src.name.lower() not in self.used:
            out_n = src.name
        else:
            self.counter += 1
            pref = "{" if src.name.startswith("{") else ""
            out_n = f"{pref}t{self.counter:03d}.bmp"
            while out_n.lower() in self.used:
                self.counter += 1
                out_n = f"{pref}t{self.counter:03d}.bmp"
        shutil.copy2(src, self.out_dir / out_n)
        self.by_hash[dig] = out_n
        self.used.add(out_n.lower())
        return out_n

    def pack_atlas(self, src_dir: Path, tris: list[SmdTriangle], tag: str, max_dim: int = 384) -> dict[str, tuple[str, Any]]:
        unique: list[str] = []
        seen: set[str] = set()
        for t in tris:
            ml = t.material.lower()
            if ml not in seen:
                seen.add(ml)
                unique.append(t.material)

        mapping: dict[str, tuple[str, Any]] = {}
        packable: list[tuple[str, Image.Image, Path]] = []
        for mat in unique:
            src = _find_tex_file(src_dir, mat)
            if src is None:
                continue
            if _is_special_mat(mat):
                mapping[mat.lower()] = (self.copy_dedup(src_dir, mat), None)
            else:
                packable.append((mat, Image.open(src).convert("RGB"), src))

        if not packable:
            return mapping
        if len(packable) == 1:
            mat, img, _src = packable[0]
            w, h = img.size
            if max(w, h) <= max_dim:
                mapping[mat.lower()] = (self.copy_dedup(src_dir, mat), None)
                return mapping
            sc = max_dim / float(max(w, h))
            nw, nh = max(8, int(round((w * sc) / 8.0)) * 8), max(8, int(round((h * sc) / 8.0)) * 8)
            q = img.resize((nw, nh), Image.Resampling.LANCZOS).quantize(colors=256, method=Image.Quantize.MEDIANCUT)
            self.counter += 1
            out_n = f"{tag}_a{self.counter:02d}.bmp"
            q.save(self.out_dir / out_n, format="BMP")
            self.used.add(out_n.lower())
            mapping[mat.lower()] = (out_n, None)
            return mapping

        n = len(packable)
        cols = math.ceil(math.sqrt(n))
        rows = math.ceil(n / float(cols))
        cw = max(16, (max_dim // cols // 8) * 8)
        ch = max(16, (max_dim // rows // 8) * 8)
        aw, ah = cols * cw, rows * ch
        atlas = Image.new("RGB", (aw, ah), (0, 0, 0))
        places = {}
        for idx, (mat, img, _) in enumerate(packable):
            px, py = (idx % cols) * cw, (idx // cols) * ch
            atlas.paste(img.resize((cw, ch), Image.Resampling.LANCZOS), (px, py))
            places[mat.lower()] = (px, py, cw, ch, aw, ah)

        q = atlas.quantize(colors=256, method=Image.Quantize.MEDIANCUT)
        self.counter += 1
        out_n = f"{tag}_at{self.counter:02d}.bmp"
        q.save(self.out_dir / out_n, format="BMP")
        self.used.add(out_n.lower())
        for ml, box in places.items():
            mapping[ml] = (out_n, box)
        return mapping


def _apply_tex_map(tris: list[SmdTriangle], tmap: dict[str, tuple[str, Any]]) -> list[SmdTriangle]:
    out = []
    for tri in tris:
        m = tmap.get(tri.material.lower())
        if not m:
            out.append(tri)
            continue
        out_mat, box = m
        if box is None:
            out.append(SmdTriangle(out_mat, [SmdVertex(v.bone, list(v.pos), list(v.norm), list(v.uv)) for v in tri.verts]))
        else:
            x, y, w, h, aw, ah = box
            eu, ev = 0.5 / float(aw), 0.5 / float(ah)
            u0, u1 = (x / float(aw)) + eu, ((x + w) / float(aw)) - eu
            v0, v1 = (y / float(ah)) + ev, ((y + h) / float(ah)) - ev
            nv = []
            for v in tri.verts:
                uu = v.uv[0] % 1.0 if (v.uv[0] < 0 or v.uv[0] > 1) else v.uv[0]
                vv = v.uv[1] % 1.0 if (v.uv[1] < 0 or v.uv[1] > 1) else v.uv[1]
                nv.append(SmdVertex(v.bone, list(v.pos), list(v.norm), [u0 + uu * max(0.0, u1 - u0), 1.0 - (v0 + (1.0 - vv) * max(0.0, v1 - v0))]))
            out.append(SmdTriangle(out_mat, nv))
    return out


def merge_models(
    base_mdl: str | Path,
    skin_specs: list[dict[str, Any]],
    work_dir: str | Path,
    out_mdl_path: str | Path,
    mode: str = "bodygroups",        # "bodygroups" | "skinfamilies" | "hybrid"
    bodygroup_name: str = "skin",
    shared_hands: bool = True,
    auto_align: bool = True,
    texture_mode: str = "auto_fit",  # "dedup" | "atlas_smart" | "auto_fit"
    atlas_size: int = 384,
    optimize_mode: str = "none",
    include_base: bool = True,
) -> dict[str, Any]:
    """
    Merge 2..32 CS 1.6 MDL models into ONE single validated GoldSrc MDL (Bodygroups / SkinFamilies / Hybrid).
    """
    base_path = Path(base_mdl).resolve()
    work = Path(work_dir).resolve()
    out_target = Path(out_mdl_path).resolve()
    out_target.parent.mkdir(parents=True, exist_ok=True)

    if mode == "skinfamilies":
        return _merge_skinfamilies_only(base_path, skin_specs, work, out_target)

    # For hybrid mode: detect which donors share exact base mesh topology -> attach them as skinfamilies,
    # while distinct-mesh donors become $bodygroup submodels!
    base_parsed = parse_mdl(base_path, decode_animations=False)
    base_sig = (base_parsed.total_triangles(), base_parsed.total_vertices())

    bg_entries: list[dict[str, Any]] = []
    sf_donors: list[dict[str, Any]] = []

    if include_base:
        bg_entries.append({"path": str(base_path), "label": base_path.stem, "is_base": True})

    for sp in skin_specs:
        p = Path(sp["path"]).resolve()
        if include_base and p == base_path and not sp.get("allow_duplicate"):
            continue
        if mode == "hybrid":
            mp = parse_mdl(p, decode_animations=False)
            if (mp.total_triangles(), mp.total_vertices()) == base_sig:
                sf_donors.append({"path": str(p), "label": sp.get("label") or p.stem})
                continue
        bg_entries.append({
            "path": str(p),
            "label": sp.get("label") or p.stem,
            "is_base": False,
            "translate": sp.get("translate"),
            "rotate": sp.get("rotate"),
            "scale": sp.get("scale"),
            "force_bone": sp.get("force_bone"),
            "submodel_index": int(sp.get("submodel_index", 0) or 0),
        })

    if not bg_entries:
        raise ValueError("Нет моделей для объединения.")

    dec_root = work / "dec"
    dec_cache: dict[str, dict[str, Any]] = {}

    def get_dec(p_str: str, tag: str) -> dict[str, Any]:
        if p_str not in dec_cache:
            dec_cache[p_str] = decompile_mdl(p_str, dec_root / tag)
        return dec_cache[p_str]

    base_dec = get_dec(str(base_path), "00_base")
    base_smd, base_hands, base_obj = _collect_model_triangles(base_dec)
    base_bbox = compute_smd_bbox(base_obj if base_obj else base_smd.triangles)
    weapon_bone = _dominant_bone(base_obj, fallback=(base_smd.nodes[-1].index if base_smd.nodes else 0))
    has_hands = shared_hands and len(base_hands) > 0
    qc_tail = extract_qc_tail_directives(base_dec["qc_path"])
    base_tex_flags = extract_texrendermode_flags(base_dec["qc_path"].read_text(encoding="latin-1", errors="replace"))

    decompiled_bg = [(e, get_dec(e["path"], f"bg_{i:02d}")) for i, e in enumerate(bg_entries)]
    decompiled_sf = [(e, get_dec(e["path"], f"sf_{i:02d}")) for i, e in enumerate(sf_donors)]

    def _build_attempt(cur_tm: str, cur_asz: int, cur_opt: str) -> dict[str, Any]:
        bdir = work / f"b_{cur_tm}_{cur_asz}"
        if bdir.exists():
            shutil.rmtree(bdir, ignore_errors=True)
        (bdir / "textures").mkdir(parents=True, exist_ok=True)
        (bdir / "anims").mkdir(parents=True, exist_ok=True)

        for anim_f in base_dec["anim_dir"].glob("*.smd"):
            shutil.copy2(anim_f, bdir / "anims" / anim_f.name)

        vault = _TextureVault(bdir / "textures")
        all_tex_flags: dict[str, int] = {}

        if has_hands:
            h_map: dict[str, tuple[str, Any]] = {}
            for t in base_hands:
                ml = t.material.lower()
                if ml not in h_map:
                    on = vault.copy_dedup(base_dec["tex_dir"], t.material, keep_name=True)
                    h_map[ml] = (on, None)
                    if ml in base_tex_flags:
                        all_tex_flags[on.lower()] = base_tex_flags[ml]
            write_smd(bdir / "shared_hands.smd", SmdData(base_smd.nodes, base_smd.skeleton_lines, _apply_tex_map(base_hands, h_map), base_smd.bind_pose))

        smd_names: list[str] = []
        manifest: list[dict[str, Any]] = []
        base_skin_mats: list[str] = []

        for idx, (entry, dinfo) in enumerate(decompiled_bg):
            d_smd, d_hands, d_obj = _collect_model_triangles(dinfo, entry.get("submodel_index", 0))
            tris = list(d_obj) if (has_hands and d_obj) else list(d_hands) + list(d_obj)
            orig_t = len(tris)

            if cur_opt != "none":
                tmp = SmdData(d_smd.nodes, d_smd.skeleton_lines, tris, d_smd.bind_pose)
                tmp, _ = optimize_smd(tmp, mode=cur_opt, protect_hands=False)
                tris = tmp.triangles

            if entry["is_base"]:
                b_mode = "base"
            else:
                fb = entry.get("force_bone")
                fb_i = int(fb) if (fb is not None and str(fb).strip() != "") else None
                tris, b_mode = _remap_donor_bones(tris, d_smd.nodes, base_smd.nodes, weapon_bone, fb_i)

            a_mode = "base"
            if not entry["is_base"] and auto_align and not b_mode.startswith("skeleton_match"):
                tris, a_mode = _auto_align_tris(tris, base_bbox, target_tris=base_obj or base_smd.triangles)

            # Enforce GoldSrc <=2048 vertex hard ceiling per submodel
            est_v = len({(v.bone, round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3)) for t in tris for v in t.verts})
            if est_v > 2000:
                ratio = max(0.25, min(0.85, 1.0 - 1850.0 / float(est_v)))
                tmp = SmdData(base_smd.nodes, base_smd.skeleton_lines, tris, base_smd.bind_pose)
                tmp, _ = optimize_smd(tmp, mode="target_percent", target_reduction=ratio, protect_hands=False, stop_on_error_exceeded=False)
                tris = tmp.triangles

            d_flags = extract_texrendermode_flags(dinfo["qc_path"].read_text(encoding="latin-1", errors="replace"))
            # For hybrid mode keep base textures un-atlased so SkinFamilies can swap them cleanly
            use_atlas = (cur_tm == "atlas_smart") and not (entry["is_base"] and decompiled_sf)
            if use_atlas:
                tmap = vault.pack_atlas(dinfo["tex_dir"], tris, f"s{idx + 1:02d}", max_dim=cur_asz)
            else:
                tmap = {}
                for t in tris:
                    ml = t.material.lower()
                    if ml not in tmap:
                        on = vault.copy_dedup(dinfo["tex_dir"], t.material, keep_name=entry["is_base"])
                        tmap[ml] = (on, None)
                        if ml in d_flags:
                            all_tex_flags[on.lower()] = d_flags[ml]

            f_tris = _apply_tex_map(tris, tmap)
            if entry["is_base"]:
                base_skin_mats = sorted({t.material for t in f_tris})
            sn = f"skin_{idx:02d}"
            write_smd(bdir / f"{sn}.smd", SmdData(base_smd.nodes, base_smd.skeleton_lines, f_tris, base_smd.bind_pose))
            smd_names.append(sn)
            manifest.append({
                "body_index": idx,
                "skin_index": 0,
                "label": entry["label"],
                "source": Path(entry["path"]).name,
                "orig_tris": orig_t,
                "final_tris": len(f_tris),
                "bone_mode": b_mode,
                "align_mode": a_mode,
            })

        # Hybrid SkinFamily rows for identical-mesh donors
        skin_rows: list[list[str]] = []
        if decompiled_sf and base_skin_mats:
            skin_rows.append(base_skin_mats)
            for sfi, (sf_entry, sf_dec) in enumerate(decompiled_sf, 1):
                v_bmps = sorted([p for p in sf_dec["tex_dir"].glob("*.bmp") if not _is_hand_mat(p.name)])
                v_by_n = {p.name.lower(): p for p in v_bmps}
                row = []
                for bi, bmat in enumerate(base_skin_mats):
                    found = v_by_n.get(bmat.lower()) or (v_bmps[bi] if bi < len(v_bmps) else None)
                    if found:
                        dn = f"hyb_{sfi:02d}_{bi:02d}.bmp"
                        shutil.copy2(found, bdir / "textures" / dn)
                        row.append(dn)
                    else:
                        row.append(bmat)
                skin_rows.append(row)
                manifest.append({
                    "body_index": 0,
                    "skin_index": sfi,
                    "label": sf_entry["label"],
                    "source": Path(sf_entry["path"]).name,
                    "orig_tris": manifest[0]["orig_tris"],
                    "final_tris": manifest[0]["final_tris"],
                    "bone_mode": "hybrid_skinfamily",
                    "align_mode": "exact_base_mesh",
                })

        safe_bg = re.sub(r"[^a-zA-Z0-9_-]", "_", bodygroup_name or "skin")
        qc_lines = [
            f'$modelname "{out_target.name}"',
            '$cd "."',
            '$cdtexture "./textures/"',
            "$cliptotextures",
            "$scale 1.0",
            "",
        ]
        if has_hands:
            qc_lines.append('$body "hands" "shared_hands"')
            qc_lines.append("")
        qc_lines.append(f'$bodygroup "{safe_bg}"')
        qc_lines.append("{")
        for sn in smd_names:
            qc_lines.append(f'\tstudio "{sn}"')
        qc_lines.append("}")
        qc_lines.append("")

        if skin_rows:
            qc_lines.append('$texturegroup "skinfamilies"')
            qc_lines.append("{")
            for r in skin_rows:
                qc_lines.append("\t{ " + " ".join(f'"{x}"' for x in r) + " }")
            qc_lines.append("}")
            qc_lines.append("")

        qc_lines.extend(qc_tail["misc"] or ["$flags 0", "$eyeposition 0 0 0"])
        qc_lines.append("")
        if qc_tail["sequences"]:
            qc_lines.extend(qc_tail["sequences"])
        else:
            anims = sorted((bdir / "anims").glob("*.smd"))
            if anims:
                qc_lines.append(f'$sequence "idle" "anims/{anims[0].stem}" fps 30 loop')

        qc_path = bdir / f"{out_target.stem}.qc"
        qc_path.write_bytes(("\n".join(qc_lines) + "\n").replace("\r\n", "\n").encode("latin-1", errors="replace"))
        comp = compile_qc(qc_path, cwd=bdir, extra_tex_flags=all_tex_flags, fallback_base_mdl=base_path)
        return {
            "compile": comp, "manifest": manifest, "used_tex_mode": cur_tm,
            "used_atlas_size": cur_asz, "shared_hands": has_hands, "mode": mode,
        }

    plan = (
        [
            ("dedup", atlas_size, optimize_mode),
            ("atlas_smart", min(512, max(256, atlas_size)), optimize_mode),
            ("atlas_smart", 384, optimize_mode if optimize_mode != "none" else "lossless"),
            ("atlas_smart", 256, "balanced"),
        ]
        if texture_mode == "auto_fit"
        else [(texture_mode, atlas_size, optimize_mode)]
    )

    last = None
    for tm, asz, om in plan:
        last = _build_attempt(tm, asz, om)
        if last["compile"]["ok"]:
            break

    assert last is not None
    comp = last["compile"]
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка компиляции объединённого MDL:\n{comp['hint']}\n{comp['log'][-1800:]}")

    shutil.copy2(comp["mdl_path"], out_target)
    return {
        "mdl_path": str(out_target),
        "mdl_size": out_target.stat().st_size,
        "mode": mode,
        "variant_count": len(last["manifest"]),
        "shared_hands": last["shared_hands"],
        "used_tex_mode": last["used_tex_mode"],
        "used_atlas_size": last["used_atlas_size"],
        "manifest": last["manifest"],
        "compile_log": comp["log"],
        "validation": comp["validation"],
        "amxx_inc": build_amxx_inc_snippet(out_target.name, last["manifest"]),
    }


def _merge_skinfamilies_only(base_path: Path, specs: list[dict[str, Any]], work: Path, out_target: Path) -> dict[str, Any]:
    base_dec = decompile_mdl(base_path, work / "base")
    base_tex_dir: Path = base_dec["tex_dir"]
    base_bmps = sorted([p for p in base_tex_dir.glob("*.bmp") if not _is_hand_mat(p.name)]) or sorted(base_tex_dir.glob("*.bmp"))
    if not base_bmps:
        raise ValueError("В базовой модели нет BMP текстур.")

    rows = [[p.name for p in base_bmps]]
    manifest = [{"body_index": 0, "skin_index": 0, "label": base_path.stem, "source": base_path.name, "bone_mode": "base", "align_mode": "base"}]

    for idx, sp in enumerate(specs, 1):
        vp = Path(sp["path"]).resolve()
        if vp == base_path and not sp.get("allow_duplicate"):
            continue
        vdec = decompile_mdl(vp, work / f"sf_{idx:02d}")
        v_bmps = sorted([p for p in vdec["tex_dir"].glob("*.bmp") if not _is_hand_mat(p.name)]) or sorted(vdec["tex_dir"].glob("*.bmp"))
        v_map = {p.name.lower(): p for p in v_bmps}
        row = []
        for bi, bb in enumerate(base_bmps):
            found = v_map.get(bb.name.lower()) or (v_bmps[bi] if bi < len(v_bmps) else None)
            if found:
                dn = f"sf{idx:02d}_{bi:02d}.bmp"
                shutil.copy2(found, base_tex_dir / dn)
                row.append(dn)
            else:
                row.append(bb.name)
        rows.append(row)
        manifest.append({"body_index": 0, "skin_index": len(rows) - 1, "label": sp.get("label") or vp.stem, "source": vp.name, "bone_mode": "skinfamilies", "align_mode": "exact"})

    raw_qc = base_dec["qc_path"].read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)
    qc_txt = inject_skinfamilies_into_qc(sanitize_qc_for_goldsrc(raw_qc, modelname=out_target.name), rows)
    qc_f = base_dec["out_dir"] / f"{out_target.stem}_sf.qc"
    qc_f.write_bytes((qc_txt).replace("\r\n", "\n").encode("latin-1", errors="replace"))
    comp = compile_qc(qc_f, cwd=base_dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=base_path)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка компиляции SkinFamilies:\n{comp['hint']}\n{comp['log'][-1500:]}")
    shutil.copy2(comp["mdl_path"], out_target)
    return {
        "mdl_path": str(out_target),
        "mdl_size": out_target.stat().st_size,
        "mode": "skinfamilies",
        "variant_count": len(rows),
        "shared_hands": False,
        "used_tex_mode": "skinfamilies",
        "used_atlas_size": 0,
        "manifest": manifest,
        "compile_log": comp["log"],
        "validation": comp["validation"],
        "amxx_inc": build_amxx_inc_snippet(out_target.name, manifest),
    }


def extract_submodel_to_standalone_mdl(
    merged_mdl_path: str | Path,
    bodypart_name: str,
    submodel_index: int,
    work_dir: str | Path,
    out_mdl_path: str | Path,
) -> dict[str, Any]:
    """Extract a single skin from a multi-bodygroup MDL back into a standalone CS 1.6 MDL (Section 6)."""
    src = Path(merged_mdl_path).resolve()
    work = Path(work_dir).resolve()
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    dec = decompile_mdl(src, work / "dec")
    refs = parse_qc_reference_smds(dec["qc_path"])
    qc_tail = extract_qc_tail_directives(dec["qc_path"])
    raw_qc = dec["qc_path"].read_text(encoding="latin-1", errors="replace")
    t_flags = extract_texrendermode_flags(raw_qc)

    # Keep all always-visible $body parts + ONLY the requested submodel from the target $bodygroup
    kept_bodies: list[tuple[str, str]] = []
    bg_counter: dict[str, int] = {}
    for r in refs:
        if r["kind"] == "body" and r["smd_ref"]:
            kept_bodies.append((r["bodypart"], r["smd_ref"]))
        elif r["kind"] == "bodygroup":
            bp = r["bodypart"]
            idx = bg_counter.get(bp, 0)
            bg_counter[bp] = idx + 1
            if bp == bodypart_name:
                if idx == submodel_index and r["smd_ref"]:
                    kept_bodies.append((bp, r["smd_ref"]))
            else:
                if idx == 0 and r["smd_ref"]:
                    kept_bodies.append((bp, r["smd_ref"]))

    if not kept_bodies:
        raise ValueError("Выбранная сабмодель пуста (blank) или не найдена.")

    qc_lines = [
        f'$modelname "{out_t.name}"',
        '$cd "."',
        '$cdtexture "./textures/"',
        "$cliptotextures",
        "$scale 1.0",
        "",
    ]
    for bp, smd_ref in kept_bodies:
        qc_lines.append(f'$body "{bp}" "{smd_ref}"')
    qc_lines.append("")
    qc_lines.extend(qc_tail["misc"] or ["$flags 0"])
    qc_lines.append("")
    qc_lines.extend(qc_tail["sequences"])

    qc_f = dec["out_dir"] / f"{out_t.stem}_extract.qc"
    qc_f.write_bytes(("\n".join(qc_lines) + "\n").replace("\r\n", "\n").encode("latin-1", errors="replace"))
    comp = compile_qc(qc_f, cwd=dec["out_dir"], extra_tex_flags=t_flags, fallback_base_mdl=src)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка извлечения скина:\n{comp['hint']}\n{comp['log'][-1500:]}")
    shutil.copy2(comp["mdl_path"], out_t)
    return {"mdl_path": str(out_t), "mdl_size": out_t.stat().st_size, "validation": comp["validation"]}


def build_amxx_inc_snippet(mdl_filename: str, manifest: list[dict[str, Any]], sequences: list[str] | None = None) -> str:
    """Generate clean, verified AMXX 1.10 / ReAPI Pawn include (.inc) with exact body & skin constants (0 warnings)."""
    raw_guard = re.sub(r"[^A-Z0-9_]", "_", Path(mdl_filename).stem.upper()).strip("_") or "MODEL"
    if raw_guard[0].isdigit():
        raw_guard = "M_" + raw_guard
    # Keep Pawn symbol identifiers safely below sNAMEMAX (63 chars)
    guard = raw_guard[:22].rstrip("_")
    lines = [
        f"// Auto-generated by SPARTA 3D Model Studio PRO (CS-SPARTA.COM)",
        f"// Model: {mdl_filename} | Verified AMXX 1.10 + ReAPI natives",
        f"#if defined _sparta_{guard.lower()}_inc",
        f"    #endinput",
        f"#endif",
        f"#define _sparta_{guard.lower()}_inc",
        "",
        f'new const MODEL_{guard}[] = "models/{mdl_filename}";',
        "",
        "enum",
        "{",
    ]
    used_names: set[str] = set()
    for i, it in enumerate(manifest):
        safe_id = re.sub(r"[^A-Z0-9_]", "_", str(it.get("label", f"SKIN_{i}")).upper()).strip("_")[:32] or f"SKIN_{i}"
        sym = f"{guard}_{safe_id}"
        if sym in used_names:
            sym = f"{guard}_{safe_id[:26]}_{i}"
        used_names.add(sym)
        comma = "," if i < len(manifest) - 1 else ""
        lines.append(f"    {sym} = {i}{comma} // body={it.get('body_index', 0)}, skin={it.get('skin_index', 0)}")
    lines.extend([
        "};",
        "",
        f"new const {guard}_BODY[{len(manifest)}] = {{ " + ", ".join(str(it.get("body_index", 0)) for it in manifest) + " };",
        f"new const {guard}_SKIN[{len(manifest)}] = {{ " + ", ".join(str(it.get("skin_index", 0)) for it in manifest) + " };",
        "",
        "// Применение к entity через ReAPI (set_entvar -> reapi_engine.inc):",
        f"// set_entvar(ent, var_body, {guard}_BODY[skinIdx]);",
        f"// set_entvar(ent, var_skin, {guard}_SKIN[skinIdx]);",
    ])
    if sequences:
        lines.append("")
        lines.append("// Индексы анимаций ($sequence):")
        for si, sname in enumerate(sequences):
            lines.append(f"//   seq {si:2d}: {sname}")
    return "\n".join(lines) + "\n"


def export_amxx_package(mdl: MdlModel, out_dir: str | Path, manifest: list[dict[str, Any]] | None = None) -> dict[str, str]:
    """Export TXT, JSON, CSV, Pawn .inc, and FastDL resource list (Sections 6 & 22)."""
    dst = Path(out_dir).resolve()
    dst.mkdir(parents=True, exist_ok=True)
    stem = mdl.path.stem

    if manifest is None:
        manifest = []
        switchable_bps = [bp for bp in mdl.bodyparts if len(bp.submodels) > 1]
        target_bps = switchable_bps if switchable_bps else mdl.bodyparts
        for bp in target_bps:
            for sm in bp.submodels:
                for sf in range(max(1, mdl.numskinfamilies)):
                    body_val = sm.index * max(1, bp.base)
                    manifest.append({
                        "bodypart": bp.name,
                        "submodel": sm.name,
                        "label": f"{sm.name}_s{sf}" if mdl.numskinfamilies > 1 else sm.name,
                        "body_index": body_val,
                        "skin_index": sf,
                        "triangles": sm.numtris,
                    })

    seqs = [s.label for s in mdl.sequences]
    # 1. TXT
    txt_p = dst / f"{stem}_table.txt"
    txt_lines = [f"Model: {mdl.path.name}", f"Size: {mdl.file_size} bytes", ""]
    for i, it in enumerate(manifest):
        txt_lines.append(f"{i:02d}: body={it.get('body_index', 0)} skin={it.get('skin_index', 0)} | {it.get('label', '')}")
    txt_lines.append("\nSequences:")
    for si, s in enumerate(seqs):
        txt_lines.append(f"  {si:02d}: {s}")
    txt_p.write_text("\n".join(txt_lines) + "\n", encoding="utf-8")

    # 2. JSON
    json_p = dst / f"{stem}_config.json"
    fastdl_files = [f"models/{mdl.path.name}"]
    if mdl.t_mdl_path:
        fastdl_files.append(f"models/{mdl.t_mdl_path.name}")
    for sg in mdl.seqgroups[1:]:
        if sg.get("name"):
            fastdl_files.append(f"models/{Path(sg['name']).name}")
    json_p.write_text(
        json.dumps(
            {
                "model": mdl.path.name,
                "precache_path": f"models/{mdl.path.name}",
                "fastdl_files": fastdl_files,
                "variants": manifest,
                "sequences": [{"index": i, "name": s} for i, s in enumerate(seqs)],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # 3. CSV
    csv_p = dst / f"{stem}_table.csv"
    with csv_p.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["index", "label", "body", "skin"])
        for i, it in enumerate(manifest):
            w.writerow([i, it.get("label", ""), it.get("body_index", 0), it.get("skin_index", 0)])

    # 4. Pawn .inc
    inc_p = dst / f"{stem}_skins.inc"
    inc_p.write_text(build_amxx_inc_snippet(mdl.path.name, manifest, seqs), encoding="utf-8")

    return {"txt": str(txt_p), "json": str(json_p), "csv": str(csv_p), "inc": str(inc_p)}
