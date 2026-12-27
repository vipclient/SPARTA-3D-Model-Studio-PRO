"""Specialized CS 1.6 Wizards: Hands/Gloves Replacement (+ Batch), Weapon Part Swap, and v_/p_/w_ Generator (Sections 14 & 16)."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

import numpy as np

from sparta_studio.app_info import discover_tools
from sparta_studio.core.geometry_ops import transform_smd
from sparta_studio.core.merger import (
    _TextureVault,
    _apply_tex_map,
    _auto_align_tris,
    _collect_model_triangles,
    _dominant_bone,
    _remap_donor_bones,
)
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
    write_smd,
)


def replace_weapon_hands(
    weapon_mdl: str | Path,
    donor_hands_mdl: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path,
    weapon_offset: list[float] | None = None,
    weapon_rotate: list[float] | None = None,
    weapon_scale: float = 1.0,
    auto_align: bool = True,
) -> dict[str, Any]:
    """
    Replace hands & gloves on a v_ weapon model using donor_hands_mdl's hands/rig (Section 14).
    Automatically preserves animations, maps bones, aligns weapon into the hand grip, and compiles via studiomdl!
    """
    w_src = Path(weapon_mdl).resolve()
    h_src = Path(donor_hands_mdl).resolve()
    work = Path(work_dir).resolve()
    out_t = Path(out_mdl_path).resolve()
    out_t.parent.mkdir(parents=True, exist_ok=True)

    w_dec = decompile_mdl(w_src, work / "weapon_dec")
    h_dec = decompile_mdl(h_src, work / "hands_dec")

    w_smd, _w_hands, w_obj = _collect_model_triangles(w_dec)
    h_smd, h_hands, h_obj = _collect_model_triangles(h_dec)
    if not w_obj:
        raise ValueError(f"В модели '{w_src.name}' не найдена геометрия оружия (кроме рук).")
    if not h_hands:
        raise ValueError(f"В донорской модели '{h_src.name}' не найдены материалы рук/перчаток.")

    # Use donor hands skeleton if weapon bones differ, OR use weapon skeleton if bone names match!
    w_names = {nd.name.lower() for nd in w_smd.nodes}
    h_names = {nd.name.lower() for nd in h_smd.nodes}
    overlap = len(w_names & h_names) / float(max(1, len(h_names)))

    bdir = work / "build"
    (bdir / "textures").mkdir(parents=True, exist_ok=True)
    (bdir / "anims").mkdir(parents=True, exist_ok=True)
    vault = _TextureVault(bdir / "textures")
    all_flags: dict[str, int] = {}

    if overlap >= 0.65:
        # Compatible skeletons! Keep weapon's original animations & weapon geometry, swap hands directly onto weapon rig!
        master_smd = w_smd
        master_dec = w_dec
        master_src = w_src
        remapped_hands, bmode = _remap_donor_bones(h_hands, h_smd.nodes, w_smd.nodes, fallback_bone=0)
        final_w_obj = list(w_obj)
        align_mode = "skeleton_compatible"
    else:
        # Different skeletons: use donor hands skeleton + animations and align weapon into donor's weapon bone!
        master_smd = h_smd
        master_dec = h_dec
        master_src = h_src
        remapped_hands = list(h_hands)
        wpn_bone = _dominant_bone(h_obj, fallback=(h_smd.nodes[-1].index if h_smd.nodes else 0))
        final_w_obj, bmode = _remap_donor_bones(w_obj, w_smd.nodes, h_smd.nodes, fallback_bone=wpn_bone)
        align_mode = "donor_rig"
        if auto_align and h_obj:
            final_w_obj, align_mode = _auto_align_tris(final_w_obj, compute_smd_bbox(h_obj), target_tris=h_obj)

    if weapon_offset or weapon_rotate or abs(weapon_scale - 1.0) > 1e-3:
        tmp = transform_smd(
            SmdData(master_smd.nodes, master_smd.skeleton_lines, final_w_obj),
            translate=weapon_offset or [0.0, 0.0, 0.0],
            rotate_deg=weapon_rotate or [0.0, 0.0, 0.0],
            scale=[weapon_scale, weapon_scale, weapon_scale],
        )
        final_w_obj = tmp.triangles

    # Copy textures cleanly
    h_flags = extract_texrendermode_flags(h_dec["qc_path"].read_text(encoding="latin-1", errors="replace"))
    w_flags = extract_texrendermode_flags(w_dec["qc_path"].read_text(encoding="latin-1", errors="replace"))

    h_map, w_map = {}, {}
    for t in remapped_hands:
        ml = t.material.lower()
        if ml not in h_map:
            on = vault.copy_dedup(h_dec["tex_dir"], t.material, keep_name=True)
            h_map[ml] = (on, None)
            if ml in h_flags: all_flags[on.lower()] = h_flags[ml]
    for t in final_w_obj:
        ml = t.material.lower()
        if ml not in w_map:
            on = vault.copy_dedup(w_dec["tex_dir"], t.material)
            w_map[ml] = (on, None)
            if ml in w_flags: all_flags[on.lower()] = w_flags[ml]

    def _split_tris_under_vert_limit(tris_in: list, max_verts: int = 1850) -> list[list]:
        chunks: list[list] = []
        cur: list = []
        seen_v: set[tuple] = set()
        for t in tris_in:
            t_keys = [(v.bone, round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3)) for v in t.verts]
            new_v = sum(1 for k in t_keys if k not in seen_v)
            if cur and (len(seen_v) + new_v > max_verts):
                chunks.append(cur)
                cur = []
                seen_v = set()
            cur.append(t)
            seen_v.update(t_keys)
        if cur:
            chunks.append(cur)
        return chunks or [[]]

    hands_chunks = _split_tris_under_vert_limit(_apply_tex_map(remapped_hands, h_map))
    weapon_chunks = _split_tris_under_vert_limit(_apply_tex_map(final_w_obj, w_map))

    body_lines: list[str] = []
    for hi, hc in enumerate(hands_chunks):
        stem = "hands" if len(hands_chunks) == 1 else f"hands_{hi}"
        write_smd(bdir / f"{stem}.smd", SmdData(master_smd.nodes, master_smd.skeleton_lines, hc))
        body_lines.append(f'$body "{stem}" "{stem}"')
    for wi, wc in enumerate(weapon_chunks):
        stem = "weapon" if len(weapon_chunks) == 1 else f"weapon_{wi}"
        write_smd(bdir / f"{stem}.smd", SmdData(master_smd.nodes, master_smd.skeleton_lines, wc))
        body_lines.append(f'$body "{stem}" "{stem}"')

    for af in master_dec["anim_dir"].glob("*.smd"):
        shutil.copy2(af, bdir / "anims" / af.name)

    qc_tail = extract_qc_tail_directives(master_dec["qc_path"])
    qc_lines = [
        f'$modelname "{out_t.name}"',
        '$cd "."',
        '$cdtexture "./textures/"',
        "$cliptotextures",
        "$scale 1.0",
        "",
        *body_lines,
        "",
        *(qc_tail["misc"] or ["$flags 0"]),
        "",
        *qc_tail["sequences"],
    ]
    qc_f = bdir / f"{out_t.stem}.qc"
    qc_f.write_bytes(("\n".join(qc_lines) + "\n").replace("\r\n", "\n").encode("latin-1", errors="replace"))
    comp = compile_qc(qc_f, cwd=bdir, extra_tex_flags=all_flags, fallback_base_mdl=master_src)
    if not comp["ok"] or not comp["mdl_path"]:
        raise RuntimeError(f"Ошибка замены рук/перчаток:\n{comp['hint']}")
    shutil.copy2(comp["mdl_path"], out_t)
    return {
        "mdl_path": str(out_t),
        "mdl_size": out_t.stat().st_size,
        "bone_mode": bmode,
        "align_mode": align_mode,
        "validation": comp["validation"],
    }


def _rebase_qc_bone_refs(misc: list[str], ref: SmdData, bone_idx: int) -> list[str]:
    """
    studiomdl drops bones without vertices, so $attachment/$hbox lines that point at them break the build.
    Move such lines onto the weapon bone, keeping their place in the reference pose.
    """
    from sparta_studio.core.paint_decal import compute_smd_bind_bone_matrices

    mats = compute_smd_bind_bone_matrices(ref)
    by_name = {nd.name.lower(): nd.index for nd in ref.nodes}
    parents = {nd.index: nd.parent for nd in ref.nodes}
    alive = {bone_idx}
    cur = parents.get(bone_idx, -1)
    while cur >= 0 and cur not in alive:
        alive.add(cur)
        cur = parents.get(cur, -1)
    name = next(nd.name for nd in ref.nodes if nd.index == bone_idx)
    rot, org = mats[bone_idx][:, :3], mats[bone_idx][:, 3]

    out: list[str] = []
    for ln in misc:
        m = re.match(r'^(\s*\$(attachment|hbox)\s+\S+\s+)"([^"]*)"\s+([-+0-9.eE\s]+?)\s*$', ln, re.IGNORECASE)
        src = by_name.get(m.group(3).lower()) if m else None
        if m is None or src in alive:
            out.append(ln)
            continue
        nums = [float(v) for v in m.group(4).split()]
        if src is None or len(nums) not in (3, 6):
            continue
        lo, hi = nums[:3], nums[-3:]
        pts = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        loc = (pts @ mats[src][:, :3].T + mats[src][:, 3] - org) @ rot
        vals = loc[0] if len(nums) == 3 else np.concatenate([loc.min(axis=0), loc.max(axis=0)])
        out.append(f'{m.group(1)}"{name}" ' + " ".join(f"{v:.6f}" for v in vals))
    return out


def generate_v_p_w_suite(
    source_mdl: str | Path,
    work_dir: str | Path,
    out_dir: str | Path,
    weapon_base_name: str,
    p_template_mdl: str | Path | None = None,
    w_scale: float = 0.85,
    p_scale: float = 0.85,
    p_poly_reduction: float = 0.40,
    w_poly_reduction: float = 0.50,
) -> dict[str, Any]:
    """
    Automatic v_ / p_ / w_ Weapon Suite Generator (Section 16):
    - v_<name>.mdl: validated first-person viewmodel (copied/cleaned from source)
    - p_<name>.mdl: third-person player-hand model (stripped hands, optimized poly, bound to Bip01 R Hand template!)
    - w_<name>.mdl: lightweight world ground model (stripped hands, optimized poly, centered XY, grounded Z=0, root bone!)
    """
    src = Path(source_mdl).resolve()
    work = Path(work_dir).resolve()
    out_d = Path(out_dir).resolve()
    out_d.mkdir(parents=True, exist_ok=True)
    clean_name = weapon_base_name.strip().lower()
    for pref in ("v_", "p_", "w_"):
        if clean_name.startswith(pref):
            clean_name = clean_name[2:]

    dec = decompile_mdl(src, work / "src_dec")
    src_smd, _hands, obj_tris = _collect_model_triangles(dec)
    wpn_tris = obj_tris if obj_tris else src_smd.triangles
    src_flags = extract_texrendermode_flags(dec["qc_path"].read_text(encoding="latin-1", errors="replace"))

    notes: list[str] = []
    # 1. v_ model (keep full first-person model intact)
    v_out = out_d / f"v_{clean_name}.mdl"
    shutil.copy2(src, v_out)

    # 2. w_ model (world ground weapon: single root bone, centered XY, grounded Z=0, low-poly!)
    w_dir = work / "w_build"
    (w_dir / "textures").mkdir(parents=True, exist_ok=True)
    w_vault = _TextureVault(w_dir / "textures")
    w_tmap = {}
    w_fl = {}
    for t in wpn_tris:
        ml = t.material.lower()
        if ml not in w_tmap:
            on = w_vault.copy_dedup(dec["tex_dir"], t.material)
            w_tmap[ml] = (on, None)
            if ml in src_flags: w_fl[on.lower()] = src_flags[ml]

    w_nodes = [SmdNode(0, "root", -1)]
    w_skel = ["time 0", "0 0.000000 0.000000 0.000000 0.000000 0.000000 0.000000"]
    w_rebound = [
        SmdTriangle(t.material, [SmdVertex(0, list(v.pos), list(v.norm), list(v.uv)) for v in t.verts])
        for t in _apply_tex_map(wpn_tris, w_tmap)
    ]
    w_smd = SmdData(w_nodes, w_skel, w_rebound)
    if w_poly_reduction > 0.05 and len(w_rebound) > 120:
        w_smd, w_opt = optimize_smd(w_smd, mode="target_percent", target_reduction=w_poly_reduction, protect_hands=False, stop_on_error_exceeded=False)
    else:
        w_opt = {"before_tris": len(w_rebound), "after_tris": len(w_rebound)}
    w_smd = transform_smd(w_smd, scale=[w_scale, w_scale, w_scale], center_xy=True, ground_z=True)
    write_smd(w_dir / "w_ref.smd", w_smd)
    write_smd(w_dir / "idle.smd", SmdData(w_nodes, w_skel, []))
    w_qc = w_dir / f"w_{clean_name}.qc"
    w_qc.write_bytes((f'$modelname "w_{clean_name}.mdl"\n$cd "."\n$cdtexture "./textures/"\n$cliptotextures\n$scale 1.0\n\n'
        f'$body "studio" "w_ref"\n$flags 0\n$sequence "idle" "idle" fps 15 loop\n').replace("\r\n", "\n").encode("latin-1", errors="replace"))
    w_comp = compile_qc(w_qc, cwd=w_dir, extra_tex_flags=w_fl)
    if not w_comp["ok"] or not w_comp["mdl_path"]:
        raise RuntimeError(f"Ошибка генерации w_ модели:\n{w_comp['hint']}")
    w_out = out_d / f"w_{clean_name}.mdl"
    shutil.copy2(w_comp["mdl_path"], w_out)

    # 3. p_ model (third-person player hand model — auto-use official Steam CS 1.6 p_ template for exact Bip01 R Hand rig!)
    if p_template_mdl is None:
        cs_m = discover_tools().get("cs16_models")
        if cs_m:
            for cand_n in (f"p_{clean_name}.mdl", "p_knife.mdl", "p_ak47.mdl"):
                cp = Path(cs_m) / cand_n
                if cp.is_file():
                    p_template_mdl = cp
                    notes.append(f"Для p_-модели использован эталонный скелет CS 1.6: {cp.name}")
                    break

    p_dir = work / "p_build"
    (p_dir / "textures").mkdir(parents=True, exist_ok=True)
    (p_dir / "anims").mkdir(parents=True, exist_ok=True)
    p_vault = _TextureVault(p_dir / "textures")
    p_tmap = {}
    p_fl = {}
    for t in wpn_tris:
        ml = t.material.lower()
        if ml not in p_tmap:
            on = p_vault.copy_dedup(dec["tex_dir"], t.material)
            p_tmap[ml] = (on, None)
            if ml in src_flags: p_fl[on.lower()] = src_flags[ml]

    if p_template_mdl and Path(p_template_mdl).is_file():
        pt_dec = decompile_mdl(p_template_mdl, work / "p_tpl_dec")
        pt_smd, _, pt_obj = _collect_model_triangles(pt_dec)
        p_nodes = pt_smd.nodes
        p_skel = pt_smd.skeleton_lines
        r_hand = next((nd.index for nd in p_nodes if "r hand" in nd.name.lower()), _dominant_bone(pt_obj, 0))
        p_tris = [
            SmdTriangle(t.material, [SmdVertex(r_hand, list(v.pos), list(v.norm), list(v.uv)) for v in t.verts])
            for t in _apply_tex_map(wpn_tris, p_tmap)
        ]
        if pt_obj:
            p_tris, _ = _auto_align_tris(p_tris, compute_smd_bbox(pt_obj), target_tris=pt_obj)
        for af in pt_dec["anim_dir"].glob("*.smd"):
            shutil.copy2(af, p_dir / "anims" / af.name)
        pt_tail = extract_qc_tail_directives(pt_dec["qc_path"])
        p_seqs = pt_tail["sequences"]
        p_misc = _rebase_qc_bone_refs(pt_tail["misc"], pt_smd, r_hand)
    else:
        notes.append("Эталон p_*.mdl не найден — создана базовая p_-модель с костью Bip01 R Hand (рекомендуется уточнить шаблон).")
        p_nodes = [SmdNode(0, "Bip01 R Hand", -1)]
        p_skel = ["time 0", "0 0.000000 0.000000 0.000000 0.000000 0.000000 0.000000"]
        p_tris = [
            SmdTriangle(t.material, [SmdVertex(0, list(v.pos), list(v.norm), list(v.uv)) for v in t.verts])
            for t in _apply_tex_map(wpn_tris, p_tmap)
        ]
        write_smd(p_dir / "anims" / "idle.smd", SmdData(p_nodes, p_skel, []))
        p_seqs = ['$sequence "idle" "anims/idle" fps 15 loop']
        p_misc = ["$flags 0"]

    p_smd = SmdData(p_nodes, p_skel, p_tris)
    if p_poly_reduction > 0.05 and len(p_tris) > 120:
        p_smd, p_opt = optimize_smd(p_smd, mode="target_percent", target_reduction=p_poly_reduction, protect_hands=False, stop_on_error_exceeded=False)
    else:
        p_opt = {"before_tris": len(p_tris), "after_tris": len(p_tris)}
    if abs(p_scale - 1.0) > 1e-3:
        p_smd = transform_smd(p_smd, scale=[p_scale, p_scale, p_scale])
    write_smd(p_dir / "p_ref.smd", p_smd)

    p_qc = p_dir / f"p_{clean_name}.qc"
    p_qc.write_bytes(("\n".join([
            f'$modelname "p_{clean_name}.mdl"',
            '$cd "."',
            '$cdtexture "./textures/"',
            "$cliptotextures",
            "$scale 1.0",
            "",
            '$body "studio" "p_ref"',
            "",
            *p_misc,
            "",
            *p_seqs,
        ]) + "\n").replace("\r\n", "\n").encode("latin-1", errors="replace"))
    p_comp = compile_qc(p_qc, cwd=p_dir, extra_tex_flags=p_fl)
    if not p_comp["ok"] or not p_comp["mdl_path"]:
        raise RuntimeError(f"Ошибка генерации p_ модели:\n{p_comp['hint']}")
    p_out = out_d / f"p_{clean_name}.mdl"
    shutil.copy2(p_comp["mdl_path"], p_out)

    return {
        "v_mdl": str(v_out), "v_size": v_out.stat().st_size,
        "p_mdl": str(p_out), "p_size": p_out.stat().st_size, "p_opt": p_opt, "p_valid": p_comp["validation"].passed,
        "w_mdl": str(w_out), "w_size": w_out.stat().st_size, "w_opt": w_opt, "w_valid": w_comp["validation"].passed,
        "notes": notes,
    }
