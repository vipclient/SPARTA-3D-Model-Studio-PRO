"""Universal 14-format 3D & Image Importer/Exporter (MDL, SMD, QC, OBJ, FBX, GLTF, GLB, STL, DAE, PLY, PNG, BMP, TGA, JPEG)."""

from __future__ import annotations

import io
import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import trimesh
from PIL import Image

from sparta_studio.app_info import discover_tools
from sparta_studio.core.formats import detect_file_format
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl
from sparta_studio.core.smd_qc import (
    SmdData,
    SmdNode,
    SmdTriangle,
    SmdVertex,
    compile_qc,
    compute_smd_bbox,
    decompile_mdl,
    parse_smd,
    safe_ascii_mdl_name,
    write_smd,
)
from sparta_studio.ui.gl_viewport import compute_goldsrc_bone_matrices


def quantize_pil_to_goldsrc_bmp(
    img: Image.Image,
    out_path: Path,
    masked: bool = False,
    dither: bool = False,
    max_dim: int = 512,
) -> tuple[int, int]:
    """Convert any PIL image (PNG/TGA/JPG/BMP/WebP) to a GoldSrc-safe 8-bit indexed BMP (dims multiple of 8)."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    scale = min(1.0, max_dim / float(max(w, h, 1)))
    nw = max(8, int(round((w * scale) / 8.0)) * 8)
    nh = max(8, int(round((h * scale) / 8.0)) * 8)
    while nw * nh > 512 * 512 and (nw > 16 or nh > 16):
        nw = max(8, int(round((nw * 0.85) / 8.0)) * 8)
        nh = max(8, int(round((nh * 0.85) / 8.0)) * 8)
    if (nw, nh) != (w, h):
        rgba = rgba.resize((nw, nh), Image.Resampling.LANCZOS)

    arr = np.array(rgba, dtype=np.uint8)
    dither_f = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
    rgb_pil = Image.fromarray(arr[..., :3], mode="RGB")

    if masked:
        alpha_mask = arr[..., 3] < 128
        q = rgb_pil.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=dither_f)
        idx = np.minimum(np.array(q, dtype=np.uint8), 254)
        idx[alpha_mask] = 255
        pal = list((q.getpalette() or [0] * 768)[:768])
        if len(pal) < 768:
            pal += [0] * (768 - len(pal))
        pal[255 * 3 : 255 * 3 + 3] = [0, 0, 255]
        out_img = Image.frombytes("P", (nw, nh), idx.tobytes())
        out_img.putpalette(pal)
    else:
        out_img = rgb_pil.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=dither_f)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_img.save(out_path, format="BMP")
    return nw, nh


def _convert_fbx_via_blender(fbx_path: Path, out_glb: Path) -> bool:
    """Convert binary FBX to GLB using installed Blender headlessly if available."""
    import json as _json
    blender = discover_tools().get("blender")
    if not blender or not Path(blender).is_file():
        return False
    script = (
        "import bpy\n"
        "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
        f"bpy.ops.import_scene.fbx(filepath={_json.dumps(str(fbx_path))})\n"
        f"bpy.ops.export_scene.gltf(filepath={_json.dumps(str(out_glb))}, export_format='GLB')\n"
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        [blender, "--background", "--python-expr", script],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
        creationflags=creationflags,
    )
    return proc.returncode == 0 and out_glb.is_file()


def _parse_ascii_fbx_basic(fbx_path: Path) -> trimesh.Trimesh:
    """Lightweight ASCII FBX polygon reader when Blender is unavailable."""
    import re
    txt = fbx_path.read_text(encoding="utf-8", errors="ignore")
    m_v = re.search(r"Vertices:\s*\*\d+\s*\{\s*a:\s*([0-9eE.,+\-\s]+)\}", txt)
    m_i = re.search(r"PolygonVertexIndex:\s*\*\d+\s*\{\s*a:\s*([0-9,\-\s]+)\}", txt)
    if not m_v or not m_i:
        raise RuntimeError("Не удалось прочитать геометрию ASCII FBX.")
    v_nums = [float(x) for x in m_v.group(1).replace("\n", "").split(",") if x.strip()]
    verts = np.array(v_nums, dtype=np.float64).reshape(-1, 3)
    idx_nums = [int(x) for x in m_i.group(1).replace("\n", "").split(",") if x.strip()]
    faces: list[list[int]] = []
    poly: list[int] = []
    for raw_i in idx_nums:
        if raw_i < 0:
            poly.append(-raw_i - 1)
            for k in range(1, len(poly) - 1):
                faces.append([poly[0], poly[k], poly[k + 1]])
            poly = []
        else:
            poly.append(raw_i)
    return trimesh.Trimesh(vertices=verts, faces=np.array(faces, dtype=np.int32), process=False)


def _load_external_mesh_scene(src_path: Path) -> trimesh.Scene:
    det = detect_file_format(src_path)
    if det.kind == "fbx":
        with tempfile.TemporaryDirectory(prefix="sparta_fbx_") as td:
            glb = Path(td) / "conv.glb"
            if _convert_fbx_via_blender(src_path, glb):
                loaded = trimesh.load(str(glb), force="scene")
                return loaded if isinstance(loaded, trimesh.Scene) else trimesh.Scene(loaded)
        if "ASCII" in det.description:
            return trimesh.Scene(_parse_ascii_fbx_basic(src_path))
        raise RuntimeError(
            "Binary FBX требует Blender для конвертации (или экспортируйте модель в GLB/OBJ/DAE)."
        )

    loaded = trimesh.load(str(src_path), force="scene")
    if isinstance(loaded, trimesh.Scene):
        return loaded
    return trimesh.Scene(loaded)


def _auto_planar_uv(verts: np.ndarray) -> np.ndarray:
    """Fallback box/planar UV generation when an imported STL/PLY has no UVs."""
    if len(verts) == 0:
        return np.zeros((0, 2), dtype=np.float32)
    mn = verts.min(axis=0)
    mx = verts.max(axis=0)
    span = np.maximum(mx - mn, 1e-4)
    u = (verts[:, 0] - mn[0]) / span[0]
    v = (verts[:, 2] - mn[2]) / span[2]
    return np.stack([u, v], axis=1).astype(np.float32)


def import_any_format_to_mdl(
    src_path: str | Path,
    work_dir: str | Path,
    out_mdl_path: str | Path | None = None,
    target_height: float = 36.0,
    auto_orient_z_up: bool = True,
    max_verts_budget: int = 1950,
) -> dict[str, Any]:
    """
    Universal Importer (Section 3): converts GoldSrc MDL, SMD, QC, OBJ, FBX, GLTF, GLB, STL, DAE, PLY
    into a valid compiled GoldSrc MDL v10 ready for CS 1.6!
    """
    src = Path(src_path).resolve()
    det = detect_file_format(src)
    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)

    if det.kind == "goldsrc_mdl":
        return {"mdl_path": str(src), "format": det, "converted": False, "log": "Открыт напрямую GoldSrc MDL v10."}
    if det.kind == "source_mdl":
        raise ValueError(det.warning)
    if not det.supported:
        raise ValueError(f"Неподдерживаемый формат: {det.description}")

    # Direct QC compile
    if det.kind == "qc":
        res = compile_qc(src, cwd=src.parent)
        if not res["ok"] or not res["mdl_path"]:
            raise RuntimeError(f"Ошибка компиляции QC:\n{res['hint']}")
        dst = Path(out_mdl_path).resolve() if out_mdl_path else Path(res["mdl_path"])
        if dst != Path(res["mdl_path"]):
            shutil.copy2(res["mdl_path"], dst)
        return {"mdl_path": str(dst), "format": det, "converted": True, "log": res["log"]}

    tex_dir = work / "textures"
    tex_dir.mkdir(parents=True, exist_ok=True)
    out_name = safe_ascii_mdl_name(Path(out_mdl_path).name if out_mdl_path else f"{src.stem}_cs16.mdl")

    # Direct SMD compile
    if det.kind == "smd":
        smd = parse_smd(src)
        tex_dir_res = tex_dir.resolve()
        src_parent_res = src.parent.resolve()
        src_tex_res = (src.parent / "textures").resolve()
        # Sanitize SMD material names to safe basenames preventing ../../ traversal
        mat_remap: dict[str, str] = {}
        for t in smd.triangles:
            raw_m = str(t.material or "").strip()
            if raw_m not in mat_remap:
                bn = Path(raw_m.replace("\\", "/")).name
                bn = "".join(ch if (ch.isascii() and (ch.isalnum() or ch in "._-")) else "_" for ch in bn).strip(".")
                if not bn:
                    bn = "texture.bmp"
                if not bn.lower().endswith(".bmp"):
                    bn = f"{Path(bn).stem}.bmp"
                mat_remap[raw_m] = bn
            t.material = mat_remap[raw_m]
        smd_copy = work / "reference.smd"
        write_smd(smd_copy, smd)
        # Ensure all referenced BMP materials exist (create clean default texture if missing)
        mats = sorted({t.material for t in smd.triangles})
        for mat in mats:
            dst_mat = (tex_dir_res / mat).resolve()
            if dst_mat.parent != tex_dir_res:
                continue
            cand = (src_parent_res / mat).resolve()
            cand_t = (src_tex_res / mat).resolve()
            if cand.parent == src_parent_res and cand.is_file():
                shutil.copy2(cand, dst_mat)
            elif cand_t.parent == src_tex_res and cand_t.is_file():
                shutil.copy2(cand_t, dst_mat)
            else:
                img = Image.new("RGB", (128, 128), (150, 155, 165))
                quantize_pil_to_goldsrc_bmp(img, dst_mat)
        idle_smd = SmdData(smd.nodes or [SmdNode(0, "root", -1)], smd.skeleton_lines, [])
        write_smd(work / "idle.smd", idle_smd)
        qc_path = work / f"{Path(out_name).stem}.qc"
        qc_path.write_bytes((f'$modelname "{out_name}"\n$cd "."\n$cdtexture "./textures/"\n$cliptotextures\n$scale 1.0\n\n'
            f'$body "studio" "reference"\n$sequence "idle" "idle" fps 30 loop\n').replace("\r\n", "\n").encode("latin-1", errors="replace"))
        res = compile_qc(qc_path, cwd=work)
        if not res["ok"] or not res["mdl_path"]:
            raise RuntimeError(f"Ошибка компиляции SMD:\n{res['hint']}")
        dst = Path(out_mdl_path).resolve() if out_mdl_path else Path(res["mdl_path"])
        if dst != Path(res["mdl_path"]):
            shutil.copy2(res["mdl_path"], dst)
        return {"mdl_path": str(dst), "format": det, "converted": True, "log": res["log"]}

    # Universal Mesh Formats: OBJ, FBX, GLTF, GLB, STL, DAE, PLY
    scene = _load_external_mesh_scene(src)
    dumped = scene.dump()
    meshes: list[trimesh.Trimesh] = [m for m in dumped if isinstance(m, trimesh.Trimesh) and len(m.faces) > 0]
    if not meshes:
        raise RuntimeError(f"В файле '{src.name}' не найдено треугольных мешей.")

    # Compute overall bounds to normalize scale cleanly for GoldSrc units
    all_v = np.vstack([m.vertices for m in meshes])
    span = np.maximum(all_v.max(axis=0) - all_v.min(axis=0), 1e-4)
    max_span = float(span.max())
    scale_factor = (target_height / max_span) if (target_height > 0 and (max_span < 2.0 or max_span > 220.0)) else 1.0

    # Auto-rotate Y-up modern formats (GLTF/GLB/OBJ/FBX) into Z-up GoldSrc
    rotate_yup = auto_orient_z_up and det.kind in ("gltf", "glb", "obj", "fbx")
    center = (all_v.min(axis=0) + all_v.max(axis=0)) * 0.5

    smd_tris: list[SmdTriangle] = []
    for mi, mesh in enumerate(meshes):
        mat_bmp = f"mat_{mi:02d}.bmp"
        # Extract material texture or PBR baseColorFactor into GoldSrc 8-bit BMP
        tex_img: Image.Image | None = None
        try:
            vis = mesh.visual
            if hasattr(vis, "material"):
                mat = vis.material
                for attr in ("baseColorTexture", "image"):
                    cand_img = getattr(mat, attr, None)
                    if isinstance(cand_img, Image.Image):
                        tex_img = cand_img
                        break
                if tex_img is None:
                    base_col = getattr(mat, "baseColorFactor", None) or getattr(mat, "diffuse", None)
                    if base_col is not None and len(base_col) >= 3:
                        rgb = [int(c * 255) if c <= 1.0 else int(c) for c in base_col[:3]]
                        tex_img = Image.new("RGB", (64, 64), tuple(max(0, min(255, x)) for x in rgb))
        except Exception:
            pass
        if tex_img is None:
            tex_img = Image.new("RGB", (64, 64), (168, 174, 184))
        quantize_pil_to_goldsrc_bmp(tex_img, tex_dir / mat_bmp, max_dim=512)

        verts = (mesh.vertices - center) * scale_factor
        norms = mesh.vertex_normals if len(mesh.vertex_normals) == len(verts) else np.tile([0, 0, 1.0], (len(verts), 1))
        if rotate_yup:
            # (x, y, z) Y-up -> (x, -z, y) Z-up
            verts = np.stack([verts[:, 0], -verts[:, 2], verts[:, 1]], axis=1)
            norms = np.stack([norms[:, 0], -norms[:, 2], norms[:, 1]], axis=1)

        uvs = None
        try:
            if hasattr(mesh.visual, "uv") and mesh.visual.uv is not None and len(mesh.visual.uv) == len(verts):
                uvs = np.asarray(mesh.visual.uv, dtype=np.float32)
        except Exception:
            pass
        if uvs is None:
            uvs = _auto_planar_uv(verts)

        for face in mesh.faces:
            i0, i1, i2 = int(face[0]), int(face[1]), int(face[2])
            vs = [
                SmdVertex(
                    bone=0,
                    pos=[float(verts[k, 0]), float(verts[k, 1]), float(verts[k, 2])],
                    norm=[float(norms[k, 0]), float(norms[k, 1]), float(norms[k, 2])],
                    uv=[float(uvs[k, 0]), float(uvs[k, 1])],
                )
                for k in (i0, i1, i2)
            ]
            smd_tris.append(SmdTriangle(mat_bmp, vs))

    # Place model bottom nicely at Z=0
    bbox = compute_smd_bbox(smd_tris)
    if bbox:
        dz = -bbox[2]
        for t in smd_tris:
            for v in t.verts:
                v.pos[2] += dz

    nodes = [SmdNode(0, "root", -1)]
    skel = ["time 0", "0 0.000000 0.000000 0.000000 0.000000 0.000000 0.000000"]
    ref_smd = SmdData(nodes, skel, smd_tris)

    # Auto-split or decimate if mesh exceeds GoldSrc 2048 verts/submodel limit
    unique_v = {(round(v.pos[0], 3), round(v.pos[1], 3), round(v.pos[2], 3)) for t in smd_tris for v in t.verts}
    if len(unique_v) > max_verts_budget:
        from sparta_studio.core.poly_optimizer import optimize_smd
        target_ratio = max(0.2, min(0.88, 1.0 - (max_verts_budget * 0.85) / float(len(unique_v))))
        ref_smd, _ = optimize_smd(ref_smd, mode="target_percent", target_reduction=target_ratio, protect_hands=False)

    write_smd(work / "reference.smd", ref_smd)
    write_smd(work / "idle.smd", SmdData(nodes, skel, []))

    qc_path = work / f"{Path(out_name).stem}.qc"
    qc_path.write_bytes((f'$modelname "{out_name}"\n$cd "."\n$cdtexture "./textures/"\n$cliptotextures\n$scale 1.0\n\n'
        f'$body "studio" "reference"\n$flags 0\n$eyeposition 0 0 0\n'
        f'$sequence "idle" "idle" fps 30 loop\n').replace("\r\n", "\n").encode("latin-1", errors="replace"))
    res = compile_qc(qc_path, cwd=work)
    if not res["ok"] or not res["mdl_path"]:
        raise RuntimeError(f"Ошибка конвертации '{src.name}' в GoldSrc MDL:\n{res['hint']}")

    dst = Path(out_mdl_path).resolve() if out_mdl_path else Path(res["mdl_path"])
    if dst != Path(res["mdl_path"]):
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(res["mdl_path"], dst)
    return {"mdl_path": str(dst), "format": det, "converted": True, "log": res["log"]}


def export_mdl_to_format(
    mdl: MdlModel,
    out_path: str | Path,
    selected_body: list[int] | None = None,
    skin_family: int = 0,
    seq_idx: int = 0,
    frame_idx: int = 0,
) -> Path:
    """Export an open GoldSrc MDL to OBJ, GLB, GLTF, STL, PLY, DAE, FBX (via Blender), SMD, or QC+SMD folder."""
    dst = Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    ext = dst.suffix.lower()

    if ext == ".mdl":
        shutil.copy2(mdl.path, dst)
        return dst

    if ext in (".smd", ".qc"):
        dec = decompile_mdl(mdl.path, dst.parent / f"{dst.stem}_decompiled")
        if ext == ".qc":
            shutil.copy2(dec["qc_path"], dst)
        else:
            smds = sorted(dec["out_dir"].glob("*.smd"))
            if not smds:
                raise RuntimeError("SMD не найден после декомпиляции.")
            shutil.copy2(smds[0], dst)
        return dst

    # Build posed trimesh.Scene with textures for universal 3D export
    mats = compute_goldsrc_bone_matrices(mdl, seq_idx, frame_idx)
    max_b = len(mats) - 1
    scene = trimesh.Scene()

    for bp_i, bp in enumerate(mdl.bodyparts):
        if not bp.submodels:
            continue
        sm_i = selected_body[bp_i] if (selected_body and bp_i < len(selected_body)) else 0
        sm = bp.submodels[min(sm_i, len(bp.submodels) - 1)]
        for m_i, mesh in enumerate(sm.meshes):
            if mesh.numtris == 0:
                continue
            vb = np.clip(mesh.vert_bones, 0, max_b)
            nb = np.clip(mesh.norm_bones, 0, max_b)
            bm_v = mats[vb]
            s_pos = np.einsum("vij,vj->vi", bm_v[:, :, :3], mesh.positions) + bm_v[:, :, 3]
            bm_n = mats[nb]
            s_norm = np.einsum("vij,vj->vi", bm_n[:, :, :3], mesh.normals)

            faces = np.arange(len(s_pos), dtype=np.int32).reshape(-1, 3)
            t_idx = mdl.resolve_texture_index(mesh.skinref, skin_family)
            uv_flip = mesh.uvs.copy()
            uv_flip[:, 1] = 1.0 - uv_flip[:, 1]

            vis = None
            if 0 <= t_idx < len(mdl.textures):
                tex_pil = mdl.textures[t_idx].to_pil_rgba()
                mat = trimesh.visual.material.SimpleMaterial(image=tex_pil)
                vis = trimesh.visual.TextureVisuals(uv=uv_flip, image=tex_pil, material=mat)

            tm = trimesh.Trimesh(
                vertices=s_pos,
                faces=faces,
                vertex_normals=s_norm,
                visual=vis,
                process=False,
            )
            scene.add_geometry(tm, node_name=f"{bp.name}_{sm.name}_m{m_i}")

    if ext == ".fbx":
        blender = discover_tools().get("blender")
        if not blender or not Path(blender).is_file():
            raise RuntimeError("Экспорт в FBX требует Blender; используйте GLB/OBJ/DAE или установите Blender.")
        with tempfile.TemporaryDirectory(prefix="sparta_exp_fbx_") as td:
            tmp_glb = Path(td) / "export.glb"
            scene.export(str(tmp_glb))
            import json as _json
            script = (
                "import bpy\n"
                "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
                f"bpy.ops.import_scene.gltf(filepath={_json.dumps(str(tmp_glb))})\n"
                f"bpy.ops.export_scene.fbx(filepath={_json.dumps(str(dst))}, embed_textures=True)\n"
            )
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run([blender, "--background", "--python-expr", script], creationflags=creationflags)
            if proc.returncode != 0 or not dst.is_file():
                raise RuntimeError("Ошибка экспорта FBX через Blender.")
        return dst

    if ext == ".dae":
        import collada
        mesh_dae = collada.Collada()
        nodes = []
        for idx_g, (gname, tm) in enumerate(scene.geometry.items()):
            v_arr = np.asarray(tm.vertices, dtype=np.float32)
            n_arr = np.asarray(tm.vertex_normals, dtype=np.float32)
            f_arr = np.asarray(tm.faces, dtype=np.int32)
            vert_src = collada.source.FloatSource(f"vsrc_{idx_g}", v_arr.ravel(), ("X", "Y", "Z"))
            norm_src = collada.source.FloatSource(f"nsrc_{idx_g}", n_arr.ravel(), ("X", "Y", "Z"))
            sources = [vert_src, norm_src]
            inp = collada.source.InputList()
            inp.addInput(0, "VERTEX", f"#vsrc_{idx_g}")
            inp.addInput(1, "NORMAL", f"#nsrc_{idx_g}")
            idx_tri = np.repeat(f_arr.ravel(), 2)
            try:
                if hasattr(tm.visual, "uv") and tm.visual.uv is not None and len(tm.visual.uv) == len(v_arr):
                    uv_arr = np.asarray(tm.visual.uv, dtype=np.float32)
                    uv_src = collada.source.FloatSource(f"uvsrc_{idx_g}", uv_arr.ravel(), ("S", "T"))
                    sources.append(uv_src)
                    inp.addInput(2, "TEXCOORD", f"#uvsrc_{idx_g}", set="0")
                    idx_tri = np.repeat(f_arr.ravel(), 3)
            except Exception:
                pass
            geom = collada.geometry.Geometry(mesh_dae, f"geom_{idx_g}", gname, sources)
            triset = geom.createTriangleSet(idx_tri, inp, f"mat_{idx_g}")
            geom.primitives.append(triset)
            mesh_dae.geometries.append(geom)
            eff = collada.material.Effect(f"eff_{idx_g}", [], "phong", diffuse=(0.8, 0.8, 0.8, 1.0))
            mat = collada.material.Material(f"matnode_{idx_g}", f"mat_{idx_g}", eff)
            mesh_dae.effects.append(eff)
            mesh_dae.materials.append(mat)
            gnode = collada.scene.GeometryNode(geom, [collada.scene.MaterialNode(f"mat_{idx_g}", mat, inputs=[])])
            nodes.append(collada.scene.Node(f"node_{idx_g}", children=[gnode]))
        myscene = collada.scene.Scene("sparta_scene", nodes)
        mesh_dae.scenes.append(myscene)
        mesh_dae.scene = myscene
        mesh_dae.write(str(dst))
        return dst

    if ext in (".stl", ".ply"):
        merged = scene.to_mesh()
        merged.export(str(dst))
        return dst

    # OBJ / GLB / GLTF
    scene.export(str(dst))
    return dst


def export_texture_image(mdl: MdlModel, tex_idx: int, out_path: str | Path) -> Path:
    """Export a model texture to PNG, BMP (GoldSrc 8-bit indexed), TGA, JPEG, or WebP."""
    if not (0 <= tex_idx < len(mdl.textures)):
        raise IndexError("Неверный индекс текстуры.")
    tex = mdl.textures[tex_idx]
    dst = Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    ext = dst.suffix.lower()
    if ext == ".bmp":
        tex.to_pil_indexed().save(dst, format="BMP")
    elif ext in (".jpg", ".jpeg"):
        tex.to_pil_rgba().convert("RGB").save(dst, format="JPEG", quality=95)
    elif ext == ".tga":
        tex.to_pil_rgba().save(dst, format="TGA")
    elif ext == ".webp":
        tex.to_pil_rgba().save(dst, format="WEBP", quality=95)
    else:
        tex.to_pil_rgba().save(dst, format="PNG")
    return dst
