"""Zero-Dependency MCP (Model Context Protocol) JSON-RPC 2.0 stdio server for SPARTA 3D Model Studio PRO (v3.6.0).

Launch modes:
  - Frozen Windows EXE:  SPARTA_3D_Model_Studio_PRO.exe --mcp
  - From Python source:  python -m sparta_studio.mcp_server

Pure Python stdlib transport (no Python 3.10+ SDK required -> runs on Python 3.8-3.12,
Windows 7-11, and Linux headless servers with ZERO Qt / OpenGL / display dependencies!).

Implements all 5 community priorities for AI-assisted CS 1.6 & Half-Life 1 GoldSrc workflows:
  1. MDL inspect, validate (CS 1.6 & HL1 profiles), and deep compare
  2. Headless pure-NumPy 3D rendering with exact FOV, camera presets, animation sequence/frame, and Before/After sheets
  3. Attribute-Aware Perceptually Lossless QEM + Direct Binary MDL polygon optimization
  4. Textures export/remaster/replace, multi-layer Glow/Overlay & animated plasma skins, and 3D accessory kitbash
  5. BSP v30 inspection/dependencies/reskin/spawns, FastDL audit + .bz2 mirror + HTTP probe, and server cstrike/valve audit
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Any, Callable

from sparta_studio.app_info import (
    APP_NAME,
    APP_VERSION,
    STUDIO_NF_ADDITIVE,
    STUDIO_NF_CHROME,
    STUDIO_NF_FLATSHADE,
    STUDIO_NF_FULLBRIGHT,
    STUDIO_NF_MASKED,
    app_root_dir,
    is_frozen,
)

MCP_SERVER_NAME = "sparta-3d-model-studio-pro"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")


def get_mcp_client_config(mode: str = "auto") -> dict[str, Any]:
    """Return ready-to-paste MCP client JSON configuration for Claude Desktop, Cursor, Windsurf, Codex, Antigravity."""
    use_exe = (mode == "exe") or (mode == "auto" and is_frozen())
    if use_exe:
        exe_path = str(Path(sys.executable).resolve()) if is_frozen() else str((app_root_dir() / "SPARTA_3D_Model_Studio_PRO.exe").resolve())
        entry = {
            "command": exe_path,
            "args": ["--mcp"],
        }
    else:
        entry = {
            "command": str(Path(sys.executable).resolve()),
            "args": ["-m", "sparta_studio.mcp_server"],
            "cwd": str(app_root_dir().resolve()),
        }
    return {
        "mcpServers": {
            "sparta-3d-studio": entry,
        }
    }


def _json_safe(obj: Any) -> Any:
    """Recursively coerce Paths, dataclasses, numpy scalars/arrays, and sets into strict JSON primitives."""
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, bytes):
        return f"<{len(obj)} bytes>"
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_json_safe(v) for v in obj]
    # numpy scalar/array check without hard top-level dependency
    cls_mod = type(obj).__module__
    if cls_mod.startswith("numpy"):
        if hasattr(obj, "item") and getattr(obj, "ndim", 0) == 0:
            return obj.item()
        if hasattr(obj, "tolist"):
            return obj.tolist()
    if hasattr(obj, "__dataclass_fields__"):
        return {k: _json_safe(getattr(obj, k)) for k in obj.__dataclass_fields__}
    return str(obj)


def _text_result(payload: Any) -> dict[str, Any]:
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(_json_safe(payload), ensure_ascii=False, indent=2),
            }
        ],
        "isError": False,
    }


def _image_and_text_result(payload: Any, png_path: Path | None, include_image_base64: bool = True) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": json.dumps(_json_safe(payload), ensure_ascii=False, indent=2),
        }
    ]
    if include_image_base64 and png_path is not None and png_path.is_file():
        b64 = base64.b64encode(png_path.read_bytes()).decode("ascii")
        blocks.append({
            "type": "image",
            "data": b64,
            "mimeType": "image/png",
        })
    return {"content": blocks, "isError": False}


# ---------------------------------------------------------------------------
# Priority 1: Inspect, Validate, Compare .mdl
# ---------------------------------------------------------------------------

def _tool_mdl_inspect(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.mdl_v10 import decode_texture_flags, parse_mdl
    from sparta_studio.core.v36_hl1_profiles import classify_goldsrc_model

    mdl_path = str(args["mdl_path"])
    include_doctor = bool(args.get("include_doctor", False))
    mdl = parse_mdl(mdl_path, decode_animations=False)
    cls_info = classify_goldsrc_model(mdl)
    max_v, max_v_sm = mdl.max_submodel_vertices()

    data: dict[str, Any] = {
        "file": str(mdl.path),
        "name": mdl.name,
        "version": mdl.version,
        "file_size_bytes": mdl.file_size,
        "file_size_kb": round(mdl.file_size / 1024.0, 2),
        "has_t_mdl": mdl.t_mdl_path is not None,
        "t_mdl_path": str(mdl.t_mdl_path) if mdl.t_mdl_path else None,
        "classification": cls_info,
        "summary": {
            "triangles": mdl.total_triangles(),
            "vertices": mdl.total_vertices(),
            "max_submodel_vertices": max_v,
            "max_submodel_name": max_v_sm,
            "bones": len(mdl.bones),
            "textures": len(mdl.textures),
            "texture_memory_kb": round(mdl.texture_memory_bytes() / 1024.0, 2),
            "bodyparts": len(mdl.bodyparts),
            "max_body_value": mdl.max_body_value(),
            "skinfamilies": mdl.numskinfamilies,
            "sequences": len(mdl.sequences),
            "hitboxes": len(mdl.hitboxes),
            "attachments": len(mdl.attachments),
            "eyeposition": mdl.eyeposition,
            "bbmin": mdl.bbmin,
            "bbmax": mdl.bbmax,
        },
        "bodyparts": [
            {
                "index": bp.index,
                "name": bp.name,
                "base": bp.base,
                "effective_base": mdl.effective_bodypart_base(bp.index),
                "submodels": [
                    {
                        "index": sm.index,
                        "name": sm.name,
                        "vertices": sm.numverts,
                        "triangles": sm.numtris,
                        "meshes": len(sm.meshes),
                    }
                    for sm in bp.submodels
                ],
            }
            for bp in mdl.bodyparts
        ],
        "linked_bodypart_groups": mdl.find_linked_bodypart_groups(),
        "body_variants": mdl.enumerate_body_variants(max_items=16),
        "textures": [
            {
                "index": t.index,
                "name": t.name,
                "width": t.width,
                "height": t.height,
                "flags": t.flags,
                "flag_names": decode_texture_flags(t.flags),
                "is_masked": t.is_masked,
                "source_is_t_mdl": t.source_is_t_mdl,
            }
            for t in mdl.textures
        ],
        "sequences": [
            {
                "index": sq.index,
                "label": sq.label,
                "fps": sq.fps,
                "numframes": sq.numframes,
                "events": [{"frame": e.frame, "event": e.event, "options": e.options} for e in sq.events],
            }
            for sq in mdl.sequences
        ],
        "bones": [
            {"index": b.index, "name": b.name, "parent": b.parent}
            for b in mdl.bones
        ],
        "attachments": [
            {"index": a.index, "name": a.name, "bone": a.bone, "org": a.org}
            for a in mdl.attachments
        ],
        "parse_issues": mdl.parse_issues,
    }
    if include_doctor:
        from sparta_studio.core.v14_tools import diagnose_mdl_doctor
        data["doctor"] = diagnose_mdl_doctor(mdl_path)
    return _text_result(data)


def _tool_mdl_validate(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.validator import validate_file_path

    mdl_path = str(args["mdl_path"])
    profile = str(args.get("profile", "auto"))
    check_hitboxes = bool(args.get("check_hitboxes", False))
    rep = validate_file_path(mdl_path, profile_key=profile)

    payload: dict[str, Any] = {
        "file": str(Path(mdl_path).resolve()),
        "profile_key": rep.profile_key,
        "profile_name": rep.profile_name,
        "passed": rep.passed,
        "export_blocked": rep.export_blocked,
        "errors_count": len(rep.errors),
        "warnings_count": len(rep.warnings),
        "metrics": rep.metrics,
        "findings": [
            {
                "severity": f.severity,
                "code": f.code,
                "message": f.message,
                "fixable": f.fixable,
            }
            for f in rep.findings
        ],
    }
    if check_hitboxes:
        from sparta_studio.core.v14_tools import analyze_player_hitbox_fairplay, compare_hitboxes_dynamic

        ref_path = args.get("reference_mdl_path")
        if ref_path:
            payload["hitbox_fairplay"] = analyze_player_hitbox_fairplay(mdl_path, ref_player_mdl=str(ref_path))
            if bool(args.get("dynamic_hitboxes", True)):
                payload["hitbox_dynamic"] = compare_hitboxes_dynamic(
                    mdl_path,
                    str(ref_path),
                    sequence=args.get("sequence"),
                    num_phase_samples=int(args.get("phase_samples", 5)),
                )
        elif rep.profile_key == "hl1_valve":
            payload["hitbox_fairplay"] = {
                "skipped": True,
                "reason": "Для Half-Life 1 (hl1_valve) укажите reference_mdl_path (например valve/models/player/barney/barney.mdl или оригинальную модель) — CS 1.6 sas.mdl не применяется по умолчанию.",
            }
        else:
            payload["hitbox_fairplay"] = analyze_player_hitbox_fairplay(mdl_path)
    return _text_result(payload)


def _tool_mdl_compare(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v15_tools import compare_mdl_deep, format_mdl_diff_markdown

    mdl_a = str(args["mdl_a_path"])
    mdl_b = str(args["mdl_b_path"])
    profile = str(args.get("profile", "auto"))
    rep = compare_mdl_deep(mdl_a, mdl_b, profile_key=profile)
    md = format_mdl_diff_markdown(rep)
    return _text_result({"diff": rep, "markdown_summary": md})


# ---------------------------------------------------------------------------
# Priority 2: Headless 3D Rendering (FOV, Camera, Animation Frame, Sheets)
# ---------------------------------------------------------------------------

def _tool_mdl_render(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v36_headless_render import render_mdl_headless_png

    mdl_path = Path(str(args["mdl_path"])).resolve()
    out_png = args.get("out_png_path")
    if not out_png:
        out_dir = Path(tempfile.gettempdir()) / "sparta_mcp_renders"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_png = str(out_dir / f"{mdl_path.stem}_{args.get('camera_preset', 'iso')}.png")

    meta = render_mdl_headless_png(
        mdl_path,
        out_png,
        width=int(args.get("width", 640)),
        height=int(args.get("height", 480)),
        fov_deg=float(args["fov_deg"]) if args.get("fov_deg") is not None else None,
        goldsrc_horizontal_fov=float(args["goldsrc_horizontal_fov"]) if args.get("goldsrc_horizontal_fov") is not None else None,
        camera_preset=str(args.get("camera_preset", "iso")),
        yaw_deg=float(args["yaw_deg"]) if args.get("yaw_deg") is not None else None,
        pitch_deg=float(args["pitch_deg"]) if args.get("pitch_deg") is not None else None,
        distance_mult=float(args.get("distance_mult", 1.0)),
        sequence=args.get("sequence", "auto"),
        frame=int(args.get("frame", 0)),
        animation_phase=float(args["animation_phase"]) if args.get("animation_phase") is not None else None,
        body_value=int(args["body_value"]) if args.get("body_value") is not None else None,
        body_selection=args.get("body_selection"),
        sync_linked_bodyparts=bool(args.get("sync_linked_bodyparts", True)),
        skin_family=int(args.get("skin_family", 0)),
        lighting_preset=str(args.get("lighting_preset", "studio")),
        bg_hex=args.get("bg_hex"),
        fpv_left_hand=bool(args.get("fpv_mirror_x", False)),
        wireframe=bool(args.get("wireframe", False)),
        show_bones=bool(args.get("show_bones", False)),
        show_hitboxes=bool(args.get("show_hitboxes", False)),
        hud_label=args.get("hud_label", True),
    )
    include_b64 = bool(args.get("include_image_base64", True))
    return _image_and_text_result(meta, Path(meta["out_path"]), include_image_base64=include_b64)


def _tool_mdl_render_sheet(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v36_headless_render import render_mdl_contact_sheet_png

    mdl_path = Path(str(args["mdl_path"])).resolve()
    mode = str(args.get("mode", "angles"))
    out_png = args.get("out_png_path")
    if not out_png:
        out_dir = Path(tempfile.gettempdir()) / "sparta_mcp_renders"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_png = str(out_dir / f"{mdl_path.stem}_sheet_{mode}.png")

    meta = render_mdl_contact_sheet_png(
        mdl_path,
        out_png,
        mode=mode,
        compare_mdl_path=args.get("compare_mdl_path"),
        cell_width=int(args.get("cell_width", 420)),
        cell_height=int(args.get("cell_height", 340)),
        fov_deg=float(args["fov_deg"]) if args.get("fov_deg") is not None else None,
        goldsrc_horizontal_fov=float(args["goldsrc_horizontal_fov"]) if args.get("goldsrc_horizontal_fov") is not None else None,
        sequence=args.get("sequence", "auto"),
        frame=int(args.get("frame", 0)),
        animation_phase=float(args["animation_phase"]) if args.get("animation_phase") is not None else None,
        shared_camera=bool(args.get("shared_camera", True)),
        body_value=int(args["body_value"]) if args.get("body_value") is not None else None,
        compare_body_value=int(args["compare_body_value"]) if args.get("compare_body_value") is not None else None,
        body_values=[int(v) for v in args["body_values"]] if args.get("body_values") is not None else None,
        body_selection=args.get("body_selection"),
        sync_linked_bodyparts=bool(args.get("sync_linked_bodyparts", True)),
        skin_family=int(args.get("skin_family", 0)),
        lighting_preset=str(args.get("lighting_preset", "studio")),
        show_bones=bool(args.get("show_bones", False)),
        show_hitboxes=bool(args.get("show_hitboxes", False)),
        wireframe=bool(args.get("wireframe", False)),
    )
    include_b64 = bool(args.get("include_image_base64", True))
    return _image_and_text_result(meta, Path(meta["out_path"]), include_image_base64=include_b64)


# ---------------------------------------------------------------------------
# Priority 3: Attribute-Aware Lossless Polygon Optimization
# ---------------------------------------------------------------------------

def _tool_mdl_optimize_poly(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.poly_optimizer import optimize_mdl_binary

    mdl_path = Path(str(args["mdl_path"])).resolve()
    out_path = str(args.get("out_mdl_path") or mdl_path.with_name(f"{mdl_path.stem}_opt.mdl"))
    res = optimize_mdl_binary(
        mdl_path,
        out_path,
        mode=str(args.get("mode", "smart_auto")),
        target_reduction=float(args["target_reduction"]) if args.get("target_reduction") is not None else None,
        target_triangles=int(args["target_triangles"]) if args.get("target_triangles") is not None else None,
        max_error_threshold=float(args["max_error_threshold"]) if args.get("max_error_threshold") is not None else None,
        protect_hands=bool(args.get("protect_hands", True)),
        protect_face=bool(args.get("protect_face", True)),
        protected_materials=set(args["protected_materials"]) if args.get("protected_materials") else None,
        preserve_uv_seams=bool(args.get("preserve_uv_seams", True)),
        preserve_bone_seams=bool(args.get("preserve_bone_seams", True)),
        stop_on_error_exceeded=bool(args.get("stop_on_error_exceeded", True)),
        only_submodel=args.get("only_submodel"),
        create_backup=bool(args.get("create_backup", True)),
    )
    return _text_result(res)


# ---------------------------------------------------------------------------
# Priority 4: Textures, Glow/Overlay Layers & Accessories
# ---------------------------------------------------------------------------

def _tool_mdl_textures_export(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.mdl_v10 import parse_mdl
    from sparta_studio.core.v31_overlay_mesh import export_all_mdl_textures_png

    mdl = parse_mdl(str(args["mdl_path"]), decode_animations=False)
    out_dir = Path(str(args["out_dir"])).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    res = export_all_mdl_textures_png(
        mdl,
        out_dir,
        include_uv=bool(args.get("include_uv", True)),
        skin_family=int(args.get("skin_family", 0)),
    )
    return _text_result({"out_dir": str(out_dir), "exported": res})


def _tool_mdl_texture_remaster_or_replace(args: dict[str, Any]) -> dict[str, Any]:
    mdl_path = Path(str(args["mdl_path"])).resolve()
    out_path = Path(str(args.get("out_mdl_path") or mdl_path.with_name(f"{mdl_path.stem}_tex.mdl"))).resolve()
    action = str(args.get("action", "remaster")).strip().lower()

    if action == "replace":
        from PIL import Image
        from sparta_studio.core.mdl_v10 import parse_mdl, patch_mdl_binary
        from sparta_studio.core.wad3 import quantize_goldsrc_detailed

        mdl = parse_mdl(mdl_path, decode_animations=False)
        tex_idx = int(args.get("tex_index", 0))
        if not (0 <= tex_idx < len(mdl.textures)):
            raise ValueError(f"tex_index={tex_idx} вне диапазона (всего текстур: {len(mdl.textures)}).")
        orig_tex = mdl.textures[tex_idx]
        src_img = Image.open(str(args["png_path"])).convert("RGBA")
        masked = bool(args.get("masked", orig_tex.is_masked))
        dither_arg = args.get("dither", "floyd")
        if isinstance(dither_arg, bool):
            dither_str = "floyd" if dither_arg else "none"
        else:
            dither_str = str(dither_arg)
        q = quantize_goldsrc_detailed(
            src_img,
            masked=masked,
            dither=dither_str,
            target_size=(orig_tex.width, orig_tex.height),
        )
        new_flags = int(orig_tex.flags)
        if args.get("fullbright") is True:
            new_flags |= STUDIO_NF_FULLBRIGHT
        elif args.get("fullbright") is False:
            new_flags &= ~STUDIO_NF_FULLBRIGHT
        if args.get("additive") is True:
            new_flags |= STUDIO_NF_ADDITIVE
        elif args.get("additive") is False:
            new_flags &= ~STUDIO_NF_ADDITIVE
        if args.get("chrome") is True:
            new_flags |= STUDIO_NF_CHROME
        elif args.get("chrome") is False:
            new_flags &= ~STUDIO_NF_CHROME
        if masked:
            new_flags |= STUDIO_NF_MASKED

        written = patch_mdl_binary(
            mdl,
            out_path,
            texture_updates={tex_idx: {"indices": q["indices"], "palette": q["palette"], "flags": new_flags}},
            create_backup=bool(args.get("create_backup", True)),
        )
        return _text_result({
            "action": "replace",
            "out_path": str(written),
            "tex_index": tex_idx,
            "tex_name": orig_tex.name,
            "size": [orig_tex.width, orig_tex.height],
            "flags": new_flags,
        })

    if action == "material_fx":
        from sparta_studio.core.v16_tools import apply_material_fx_to_mdl

        tex_indices = [int(i) for i in args.get("tex_indices", [int(args.get("tex_index", 0))])]
        res = apply_material_fx_to_mdl(
            mdl_path,
            out_path,
            tex_indices=tex_indices,
            mode=str(args.get("fx_mode", "fullbright")),
            png_path=args.get("png_path"),
            chrome_preset=str(args.get("chrome_preset", "gold")),
        )
        return _text_result({"action": "material_fx", "result": res})

    # Default: AI / Detail Texture Remaster
    from sparta_studio.core.mdl_v10 import parse_mdl
    from sparta_studio.core.v35_texture_remaster import apply_remaster_to_mdl_binary

    mdl = parse_mdl(mdl_path, decode_animations=False)
    tex_indices = args.get("tex_indices")
    if tex_indices is None:
        tex_indices = list(range(len(mdl.textures)))
    res = apply_remaster_to_mdl_binary(
        mdl_path,
        [int(i) for i in tex_indices],
        out_path,
        target_mode=str(args.get("target_mode", "keep")),
        denoise=float(args.get("denoise", 0.25)),
        sharpen=float(args.get("sharpen", 0.55)),
        contrast=float(args.get("contrast", 1.08)),
        saturation=float(args.get("saturation", 1.06)),
        material_grain=str(args.get("material_grain", "none")),
        grain_strength=float(args.get("grain_strength", 0.15)),
        create_backup=bool(args.get("create_backup", True)),
    )
    return _text_result({"action": "remaster", "result": res})


def _tool_mdl_overlay_glow_layer(args: dict[str, Any]) -> dict[str, Any]:
    mdl_path = Path(str(args["mdl_path"])).resolve()
    out_path = Path(str(args.get("out_mdl_path") or mdl_path.with_name(f"{mdl_path.stem}_glow.mdl"))).resolve()
    mode = str(args.get("mode", "animated_plasma")).strip().lower()

    if mode == "animated_plasma":
        from sparta_studio.core.mdl_v10 import parse_mdl
        from sparta_studio.core.v34_animated_glow import bake_animated_skin_mdl, generate_animated_glow_frames

        mdl = parse_mdl(mdl_path, decode_animations=False)
        tex_idx = int(args.get("tex_index", 0))
        if not (0 <= tex_idx < len(mdl.textures)):
            raise ValueError(f"tex_index={tex_idx} вне диапазона.")
        base_rgba = mdl.textures[tex_idx].to_rgba_array()
        frames = generate_animated_glow_frames(
            base_rgba,
            effect_key=str(args.get("effect_key", "plasma_flow")),
            num_frames=int(args.get("num_frames", 8)),
            primary_hex=str(args.get("primary_hex", "#00E5FF")),
            secondary_hex=str(args.get("secondary_hex", "#7C4DFF")),
            intensity=float(args.get("intensity", 0.72)),
            preserve_base_colors=bool(args.get("preserve_base_colors", True)),
            flow_direction=str(args.get("flow_direction", "horizontal")),
        )
        res = bake_animated_skin_mdl(
            mdl_path,
            tex_idx,
            frames,
            out_path,
            material_key=str(args.get("material_key", "fullbright")),
            create_backup=bool(args.get("create_backup", True)),
        )
        return _text_result({"mode": "animated_plasma", "result": res})

    # 3D PNG overlay/decal projection onto surface (separate multi-layer overlay mesh or baked into base texture)
    from PIL import Image
    from sparta_studio.core.mdl_v10 import parse_mdl
    from sparta_studio.core.v34_decal_3d_projector import (
        Decal3DProjectionParams,
        bake_3d_projected_decal_to_mdl,
        project_png_onto_3d_surface,
        resolve_quick_3d_projection_anchor,
    )

    png_path = str(args["png_path"])
    mdl = parse_mdl(mdl_path, decode_animations=False)
    stamp = Image.open(png_path).convert("RGBA")
    raw_zone = str(args.get("zone_key", "auto_best")).strip().lower()
    zone_map = {
        "chest": "player_chest",
        "back": "player_back",
        "shoulder_r": "player_shoulder_r",
        "shoulder_l": "player_shoulder_l",
        "weapon_left": "weapon_side_left",
        "weapon_right": "weapon_side_right",
    }
    zone_key = zone_map.get(raw_zone, raw_zone)
    anchor = resolve_quick_3d_projection_anchor(mdl, zone_key)
    proj_meshes = anchor["projection_meshes"]
    params = Decal3DProjectionParams(
        hit_pos=anchor["hit_pos"],
        hit_normal=anchor["hit_normal"],
        cam_right=anchor["cam_right"],
        cam_up=anchor["cam_up"],
        width_3d=float(args.get("width_3d", anchor.get("width_3d", 14.0))),
        rotation_deg=float(args.get("rotation_deg", 0.0)),
        depth_limit=float(args.get("depth_3d", 14.0)),
    )
    proj_res = project_png_onto_3d_surface(proj_meshes, stamp, params)
    canvases = proj_res["canvases"] if isinstance(proj_res, dict) and "canvases" in proj_res else proj_res
    raw_tmode = str(args.get("target_mode", "overlay")).strip().lower()
    tmode = "base" if raw_tmode in ("base", "base_texture") else "overlay"
    baked = bake_3d_projected_decal_to_mdl(
        mdl_path,
        canvases,
        out_path,
        target_mode=tmode,
        material_key=str(args.get("material_key", "fullbright_masked")),
        offset_units=float(args.get("offset_units", 0.14)),
        layer_name=str(args.get("layer_name", "mcp_overlay")),
        create_backup=bool(args.get("create_backup", True)),
    )
    return _text_result({"mode": "overlay_png_3d", "zone_key": zone_key, "result": baked})


def _tool_mdl_attach_accessory(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v30_skin_kitbash import bake_accessory_into_player_mdl

    player_mdl = Path(str(args["player_mdl_path"])).resolve()
    acc_mdl = Path(str(args["accessory_mdl_path"])).resolve()
    out_path = Path(str(args.get("out_mdl_path") or player_mdl.with_name(f"{player_mdl.stem}_kitbash.mdl"))).resolve()
    offset_xyz = tuple(float(v) for v in args.get("offset_xyz", [0.0, 0.0, 0.0]))
    rot_deg_xyz = tuple(float(v) for v in args.get("rot_deg_xyz", [0.0, 0.0, 0.0]))

    res = bake_accessory_into_player_mdl(
        player_mdl,
        acc_mdl,
        out_path,
        bone_name=str(args.get("bone_name", "Bip01 Head")),
        offset_xyz=offset_xyz,  # type: ignore[arg-type]
        rot_deg_xyz=rot_deg_xyz,  # type: ignore[arg-type]
        scale=float(args.get("scale", 1.0)),
        target_bp_idx=int(args.get("target_bp_idx", 0)),
        target_sm_idx=int(args.get("target_sm_idx", 0)),
        mode=str(args.get("mode", "bodygroup")),
        bodygroup_name=str(args.get("bodygroup_name", "accessory")),
        pack_atlas=bool(args.get("pack_atlas", False)),
        create_backup=bool(args.get("create_backup", True)),
    )
    return _text_result(res)


# ---------------------------------------------------------------------------
# Priority 5: BSP v30 Map Audit/Edit, FastDL Audit/Mirror, Server Audit
# ---------------------------------------------------------------------------

def _tool_bsp_inspect_and_deps(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v30_bsp_studio import parse_bsp_v30
    from sparta_studio.core.v34_bsp_advanced import inspect_bsp_advanced, scan_bsp_dependencies

    bsp_path = Path(str(args["bsp_path"])).resolve()
    bsp = parse_bsp_v30(bsp_path, load_textures=False)
    adv = inspect_bsp_advanced(bsp)
    extra_dirs = args.get("extra_cstrike_dirs")
    deps = scan_bsp_dependencies(
        bsp_path,
        extra_cstrike_dirs=extra_dirs,
        include_stock_assets=bool(args.get("include_stock_assets", False)),
    )
    return _text_result({
        "file": str(bsp_path),
        "file_size_kb": round(bsp_path.stat().st_size / 1024.0, 2),
        "bsp_summary": {
            "version": 30,
            "textures_total": len(bsp.textures),
            "embedded_textures": sum(1 for t in bsp.textures if t.embedded),
            "external_wad_textures": sum(1 for t in bsp.textures if not t.embedded),
            "wad_list": bsp.wad_names,
            "spawns_detected": len(bsp.spawn_points),
        },
        "advanced": adv,
        "dependencies": deps,
    })


def _tool_bsp_edit_or_reskin(args: dict[str, Any]) -> dict[str, Any]:
    bsp_path = Path(str(args["bsp_path"])).resolve()
    action = str(args.get("action", "patch_advanced")).strip().lower()

    if action == "export_res_zip":
        from sparta_studio.core.v34_bsp_advanced import export_bsp_res_and_zip

        out_zip = Path(str(args.get("out_path") or bsp_path.with_suffix(".zip"))).resolve()
        res = export_bsp_res_and_zip(
            bsp_path,
            out_zip,
            extra_cstrike_dirs=args.get("extra_cstrike_dirs"),
            include_stock_assets=bool(args.get("include_stock_assets", False)),
            also_write_res_next_to_bsp=bool(args.get("also_write_res_next_to_bsp", False)),
        )
        return _text_result({"action": "export_res_zip", "result": res})

    out_bsp = Path(str(args.get("out_path") or bsp_path.with_name(f"{bsp_path.stem}_mod.bsp"))).resolve()

    if action == "seasonal_reskin":
        from sparta_studio.core.v35_bsp_seasonal_reskin import reskin_bsp_seasonal_binary

        res = reskin_bsp_seasonal_binary(
            bsp_path,
            out_bsp,
            theme_key=str(args.get("theme_key", "winter")),
            selected_tex_indices=args.get("selected_tex_indices"),
            strength=float(args.get("strength", 0.85)),
            also_patch_lightmap=bool(args.get("also_patch_lightmap", True)),
            also_add_weather=bool(args.get("also_add_weather", True)),
            also_set_sky=bool(args.get("also_set_sky", True)),
            extra_wad_dirs=args.get("extra_wad_dirs"),
            create_backup=bool(args.get("create_backup", True)),
        )
        return _text_result({"action": "seasonal_reskin", "result": res})

    if action == "replace_texture":
        from PIL import Image
        from sparta_studio.core.v30_bsp_studio import replace_bsp_texture_binary

        tex_index = int(args["tex_index"])
        img = Image.open(str(args["png_path"])).convert("RGBA")
        res = replace_bsp_texture_binary(
            bsp_path,
            tex_index,
            img,
            out_bsp,
            create_backup=bool(args.get("create_backup", True)),
        )
        return _text_result({"action": "replace_texture", "result": res})

    # Default: patch_advanced (spawns 32-40, lightmap, sky, weather, fog)
    from sparta_studio.core.v34_bsp_advanced import patch_bsp_advanced

    res = patch_bsp_advanced(
        bsp_path,
        out_bsp,
        expand_spawns_per_team=int(args["expand_spawns_per_team"]) if args.get("expand_spawns_per_team") is not None else 0,
        lightmap_preset=str(args.get("lightmap_preset", "none")),
        new_skyname=args.get("new_skyname"),
        weather_mode=str(args.get("weather_mode", "keep")),
        fog_enabled=bool(args.get("fog_enabled", False)),
        fog_density=float(args.get("fog_density", 0.0012)),
        mute_ambients=bool(args.get("mute_ambients", False)),
        create_backup=bool(args.get("create_backup", True)),
    )
    return _text_result({"action": "patch_advanced", "result": res})


def _tool_bsp_clean_and_rebrand_ads(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v36_bsp_ad_cleaner import (
        clean_and_rebrand_bsp,
        render_server_banner_image,
        scan_bsp_ads,
    )

    bsp_path = Path(str(args["bsp_path"])).resolve()
    action = str(args.get("action", "scan")).strip().lower()
    if action == "scan":
        _bsp, rep = scan_bsp_ads(bsp_path)
        return _text_result({
            "action": "scan",
            "map_name": rep.map_name,
            "total_textures": rep.total_textures,
            "ad_textures": rep.ad_textures,
            "neutral_tex_index": rep.neutral_tex_index,
            "neutral_tex_name": rep.neutral_tex_name,
            "ad_entities": rep.ad_entities,
            "rotating_ad_entities_count": len(rep.rotating_ad_entity_indices),
            "txt_ad_lines": rep.txt_ad_lines,
            "recommended_out_name": rep.recommended_out_name,
        })

    out_bsp = Path(str(args.get("out_bsp_path") or bsp_path.with_name(f"{bsp_path.stem}_clean.bsp"))).resolve()
    b1 = args.get("banner_png_1")
    b2 = args.get("banner_png_2")
    lg = args.get("logo_png")
    style_key = str(args.get("banner_style", "sparta_gold"))
    if action == "replace_own" and not b1 and args.get("banner_title"):
        b1 = render_server_banner_image(
            str(args["banner_title"]),
            str(args.get("banner_subtitle", "")),
            512, 256, style_key=style_key, badge_text=str(args.get("banner_badge", "")),
        )
        if not b2:
            t2 = str(args.get("banner_title_2") or args["banner_title"])
            s2 = str(args.get("banner_subtitle_2") or args.get("banner_subtitle", ""))
            b2 = render_server_banner_image(t2, s2, 512, 256, style_key=style_key, badge_text=str(args.get("banner_badge", "")))
        if not lg:
            lg = render_server_banner_image(str(args["banner_title"]).split()[0][:10], "CS 1.6", 128, 128, style_key=style_key)

    res = clean_and_rebrand_bsp(
        bsp_path,
        out_bsp,
        selected_tex_indices=args.get("selected_tex_indices"),
        mode="replace_own" if action == "replace_own" else "clean_neutral",
        banner_image_1=b1,
        banner_image_2=b2,
        logo_image=lg,
        respect_auto_mirror=bool(args.get("respect_auto_mirror", True)),
        remove_ad_entities=bool(args.get("remove_ad_entities", True)),
        remove_rotating_billboards=bool(args.get("remove_rotating_billboards", False)),
        clean_companion_txt=bool(args.get("clean_companion_txt", True)),
        custom_txt_header=str(args.get("custom_txt_header", "")),
        copy_companion_res=bool(args.get("copy_companion_res", True)),
        export_zip_path=args.get("export_zip_path"),
        create_backup=bool(args.get("create_backup", True)),
    )
    return _text_result({"action": action, "result": res})


def _tool_bsp_batch_clean_ads(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v37_bsp_suite import batch_clean_and_rebrand_maps, scan_maps_folder_for_ads

    maps_dir = str(args["maps_dir"])
    action = str(args.get("action", "scan")).strip().lower()
    rows = scan_maps_folder_for_ads(maps_dir)
    if action == "scan":
        return _text_result({"action": "scan", "maps_count": len(rows), "maps_with_ads": sum(1 for r in rows if r["has_ads"]), "maps": rows})
    targets = [r["bsp_path"] for r in rows if r["has_ads"]] if bool(args.get("only_with_ads", True)) else [r["bsp_path"] for r in rows]
    out_dir = str(args.get("out_dir") or (Path(maps_dir).resolve().parent / "maps_rebranded"))
    res = batch_clean_and_rebrand_maps(
        targets, out_dir,
        mode="replace_own" if action == "replace_own" else "clean_neutral",
        name_suffix=str(args.get("name_suffix", "_clean")),
        banner_title=str(args.get("banner_title", "")),
        banner_subtitle=str(args.get("banner_subtitle", "")),
        banner_style=str(args.get("banner_style", "sparta_gold")),
        also_build_bz2_fastdl=bool(args.get("also_build_bz2_fastdl", True)),
    )
    return _text_result({"action": action, "result": res})


def _tool_bsp_overview_radar(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v37_bsp_suite import generate_bsp_overview_pack

    bsp_p = Path(str(args["bsp_path"])).resolve()
    out_dir = Path(str(args.get("out_overviews_dir") or (Path(tempfile.gettempdir()) / "sparta_mcp_overviews"))).resolve()
    res = generate_bsp_overview_pack(
        bsp_p, out_dir,
        ceiling_cut_ratio=float(args.get("ceiling_cut_ratio", 0.72)),
        draw_markers=bool(args.get("draw_markers", True)),
    )
    pv_png = out_dir / f"{bsp_p.stem}_preview.png"
    res.pop("preview_image").save(pv_png, format="PNG")
    res["preview_png"] = str(pv_png)
    return _image_and_text_result(res, pv_png, include_image_base64=bool(args.get("include_image_base64", True)))


def _tool_bsp_entities_and_spawns(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v37_bsp_suite import (
        export_csdm_spawns_cfg,
        list_bsp_entities_structured,
        list_bsp_spawns_detailed,
    )

    bsp_p = str(args["bsp_path"])
    action = str(args.get("action", "list_entities")).strip().lower()
    if action == "list_spawns":
        sp = list_bsp_spawns_detailed(bsp_p)
        out = {"spawns_count": len(sp), "ok_count": sum(1 for s in sp if s["clearance"]["ok"]), "spawns": sp}
        if args.get("export_csdm_path"):
            out["csdm"] = export_csdm_spawns_cfg(sp, str(args["export_csdm_path"]))
        return _text_result(out)
    ents = list_bsp_entities_structured(bsp_p)
    cls_flt = str(args.get("classname_filter", "")).strip().lower()
    if cls_flt:
        ents = [e for e in ents if cls_flt in e["classname"].lower()]
    return _text_result({"entities_count": len(ents), "entities": ents[:200]})


def _tool_server_fps_profiler(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v37_server_profiler import auto_optimize_top_offenders, profile_cstrike_fps_and_weight

    rep = profile_cstrike_fps_and_weight(str(args["mod_dir"]), max_files_per_kind=int(args.get("max_files_per_kind", 400)))
    if bool(args.get("auto_optimize_top", False)):
        rep["auto_optimize"] = auto_optimize_top_offenders(rep["top_fps"], max_items=int(args.get("max_optimize", 10)))
    return _text_result(rep)


def _tool_bsp_embed_wads(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v37_bsp_wad_sky_preflight import embed_external_wads_into_bsp, inspect_bsp_external_wads

    bsp_p = str(args["bsp_path"])
    action = str(args.get("action", "inspect")).strip().lower()
    extra = args.get("extra_wad_dirs")
    if action == "embed":
        out_p = str(args.get("out_bsp_path") or Path(bsp_p).with_name(f"{Path(bsp_p).stem}_nowad.bsp"))
        return _text_result(embed_external_wads_into_bsp(bsp_p, out_p, extra_wad_dirs=extra, clear_wad_key=bool(args.get("clear_wad_key", True))))
    return _text_result(inspect_bsp_external_wads(bsp_p, extra_wad_dirs=extra))


def _tool_maps_preflight_audit(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v37_bsp_wad_sky_preflight import (
        generate_clean_res_for_maps,
        preflight_audit_maps_folder,
        write_mapcycle_and_maps_ini,
    )

    rep = preflight_audit_maps_folder(str(args["maps_or_cstrike_dir"]), max_maps=int(args.get("max_maps", 200)))
    if bool(args.get("generate_res", False)):
        rep["res_generation"] = generate_clean_res_for_maps(rep["maps"], lowercase_linux=True)
    if args.get("out_mapcycle_dir"):
        rep["mapcycle_export"] = write_mapcycle_and_maps_ini(rep["maps"], str(args["out_mapcycle_dir"]))
    return _text_result(rep)


def _tool_mdl_geometry_hitbox_doctor(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v37_mdl_geometry_doctor import (
        diagnose_mdl_geometry_and_hitboxes,
        fix_mdl_floor_and_bounds_binary,
        refit_mdl_hitboxes_to_mesh_binary,
    )

    mdl_p = str(args["mdl_path"])
    action = str(args.get("action", "diagnose")).strip().lower()
    if action == "fix_floor":
        out_p = str(args.get("out_mdl_path") or Path(mdl_p).with_name(f"{Path(mdl_p).stem}_floor.mdl"))
        res = fix_mdl_floor_and_bounds_binary(mdl_p, out_p, shift_z=args.get("shift_z"), target_floor_z=args.get("target_floor_z"))
        res.pop("after_preview", None)
        return _text_result(res)
    if action == "refit_hitboxes":
        out_p = str(args.get("out_mdl_path") or Path(mdl_p).with_name(f"{Path(mdl_p).stem}_hitboxes.mdl"))
        res = refit_mdl_hitboxes_to_mesh_binary(
            mdl_p, out_p,
            padding_units=float(args.get("padding_units", 0.65)),
            only_problematic=bool(args.get("only_problematic", False)),
        )
        res.pop("after_preview", None)
        return _text_result(res)
    rep = diagnose_mdl_geometry_and_hitboxes(mdl_p, render_preview=False)
    rep.pop("preview_image", None)
    return _text_result(rep)


def _tool_weaponlist_generate(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v37_hud_motd_studio import serialize_weapon_hud_txt
    from sparta_studio.core.v37_weaponlist_hud_designer import (
        CS16_WEAPONLIST_DB,
        build_default_weaponlist_slots,
        generate_weaponlist_amxx_code,
        sanitize_weaponlist_name,
    )

    base_key = str(args.get("base_weapon", "weapon_ak47")).strip().lower()
    if not base_key.startswith("weapon_"):
        base_key = "weapon_" + base_key
    if base_key not in CS16_WEAPONLIST_DB:
        base_key = "weapon_ak47"
    custom_name = sanitize_weaponlist_name(str(args.get("custom_name", f"{base_key}_custom")))
    spr_stem = str(args.get("sprite_stem") or f"640hud_{custom_name.replace('weapon_', '')}")[:28]
    slots = args.get("slots") or build_default_weaponlist_slots(base_key, spr_stem)
    txt = serialize_weapon_hud_txt(slots)
    sma = generate_weaponlist_amxx_code(custom_name, base_key, slots, full_plugin=bool(args.get("full_plugin", True)))
    out_files: dict[str, str] = {}
    if args.get("out_dir"):
        root = Path(str(args["out_dir"])).resolve()
        (root / "sprites").mkdir(parents=True, exist_ok=True)
        (root / "addons" / "amxmodx" / "scripting").mkdir(parents=True, exist_ok=True)
        tp = root / "sprites" / f"{custom_name}.txt"
        sp = root / "addons" / "amxmodx" / "scripting" / f"sparta_{custom_name}.sma"
        tp.write_text(txt, encoding="ascii", errors="ignore")
        sp.write_text(sma, encoding="utf-8")
        out_files = {"txt_path": str(tp), "sma_path": str(sp)}
    return _text_result({
        "custom_name": custom_name,
        "base_weapon": base_key,
        "weapon_meta": CS16_WEAPONLIST_DB[base_key],
        "weapon_txt": txt,
        "amxx_code": sma,
        "files": out_files,
    })


def _tool_hud_message_generate(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v37_weaponlist_hud_designer import (
        HudMessageLayer,
        detect_hud_issues,
        generate_hud_amxx_code,
        generate_hud_cfg_lines,
    )

    raw_layers = args.get("layers") or []
    if not raw_layers:
        raw_layers = [{
            "name": str(args.get("name", "HUD")),
            "kind": str(args.get("kind", "hud")),
            "text": str(args.get("text", "SPARTA CS 1.6")),
            "r": int(args.get("r", 240)),
            "g": int(args.get("g", 186)),
            "b": int(args.get("b", 73)),
            "x": float(args.get("x", -1.0)),
            "y": float(args.get("y", 0.25)),
            "effect": int(args.get("effect", 0)),
            "holdtime": float(args.get("holdtime", 5.0)),
            "channel": int(args.get("channel", -1)),
        }]
    layers = [HudMessageLayer.from_dict(x) for x in raw_layers if isinstance(x, dict)]
    aspect = str(args.get("aspect", "4:3"))
    issues = detect_hud_issues(layers, aspect=aspect)
    amxx = generate_hud_amxx_code(
        layers,
        use_sync_hud=bool(args.get("use_sync_hud", True)),
        full_plugin=bool(args.get("full_plugin", False)),
    )
    cfg = generate_hud_cfg_lines(layers)
    return _text_result({
        "layers_count": len(layers),
        "issues": issues,
        "amxx_code": amxx,
        "cfg_lines": cfg,
    })


def _tool_fastdl_audit_and_mirror(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v35_fastdl_manager import (
        build_incremental_bz2_mirror,
        probe_live_fastdl_url,
        scan_cstrike_for_fastdl,
    )

    cstrike_dir = str(args["cstrike_dir"])
    max_files = int(args.get("max_files", 4000))
    scan = scan_cstrike_for_fastdl(cstrike_dir, max_files=max_files)

    result: dict[str, Any] = {"scan": scan}
    if args.get("out_fastdl_dir"):
        result["mirror"] = build_incremental_bz2_mirror(
            cstrike_dir,
            str(args["out_fastdl_dir"]),
            compress_bz2=bool(args.get("compress_bz2", True)),
            keep_raw_copy=bool(args.get("keep_raw_copy", True)),
            lowercase_paths=bool(args.get("lowercase_paths", True)),
        )
    if args.get("probe_url"):
        rel_paths = args.get("probe_rel_paths")
        if not rel_paths:
            items = scan.get("files", []) if isinstance(scan, dict) else []
            rel_paths = [it.get("rel_path") for it in items[:25] if isinstance(it, dict) and it.get("rel_path")]
        result["http_probe"] = probe_live_fastdl_url(
            str(args["probe_url"]),
            rel_paths,
            timeout_sec=float(args.get("timeout_sec", 5.0)),
        )
    return _text_result(result)


def _tool_server_audit_cstrike(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.server_batch import analyze_server_precache_512
    from sparta_studio.core.v30_server_auditor import audit_cs16_server_dir, autofix_cs16_server_issues

    mod_dir = str(args["mod_dir"])
    max_per_kind = int(args.get("max_files_per_kind", 300))
    audit = audit_cs16_server_dir(mod_dir, max_files_per_kind=max_per_kind)
    precache = analyze_server_precache_512(mod_dir)
    out: dict[str, Any] = {
        "mod_dir": str(Path(mod_dir).resolve()),
        "audit": audit,
        "precache_512": precache,
    }
    if bool(args.get("autofix", False)):
        findings = audit.get("findings", []) if isinstance(audit, dict) else getattr(audit, "findings", [])
        out["autofix"] = autofix_cs16_server_issues(findings, create_backup=bool(args.get("create_backup", True)))
    return _text_result(out)


# ---------------------------------------------------------------------------
# Half-Life 1 (valve/) & CS 1.6 (cstrike/) Environment / Profile Detector
# ---------------------------------------------------------------------------

def _tool_hl1_cs16_detect_profile(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v36_hl1_profiles import classify_goldsrc_model, detect_goldsrc_installations

    out: dict[str, Any] = {
        "environment": detect_goldsrc_installations(args.get("extra_root")),
    }
    if args.get("mdl_path"):
        out["model_classification"] = classify_goldsrc_model(str(args["mdl_path"]))
    return _text_result(out)


def _tool_bsp_clipnodes_edit(args: dict[str, Any]) -> dict[str, Any]:
    from PIL import Image
    from sparta_studio.core.v39_bsp_csg import (
        BspV30Document,
        carve_walkable_corridor,
        edit_bsp_clipnodes,
        render_clipnode_slice_rgba,
        validate_bsp_structure,
    )

    bsp_p = Path(str(args["bsp_path"])).resolve()
    action = str(args.get("action", "carve_passage"))
    if action == "validate":
        doc = BspV30Document.from_file(bsp_p)
        return _text_result({"bsp_path": str(bsp_p), "validation": validate_bsp_structure(doc)})

    if action == "render_slice":
        doc = BspV30Document.from_file(bsp_p)
        hull_idx = int(args.get("hull_idx", 1))
        z_level = float(args.get("z_level", 40.0))
        size = int(args.get("size", 512))
        rgba, bounds = render_clipnode_slice_rgba(doc, model_idx=int(args.get("model_idx", 0)), hull_idx=hull_idx, z_level=z_level, width=size, height=size)
        out_png = Path(str(args["out_path"])) if args.get("out_path") else Path(tempfile.gettempdir()) / f"{bsp_p.stem}_hull{hull_idx}_z{int(z_level)}.png"
        Image.fromarray(rgba, mode="RGBA").save(out_png)
        return _image_and_text_result(
            {"bsp_path": str(bsp_p), "hull_idx": hull_idx, "z_level": z_level, "bounds_xy": list(bounds), "png_path": str(out_png)},
            out_png,
            include_image_base64=bool(args.get("include_image_base64", True)),
        )

    out_p = Path(str(args.get("out_bsp_path") or args.get("out_path") or bsp_p.with_name(f"{bsp_p.stem}_csg.bsp"))).resolve()
    if action == "corridor_ab":
        res = carve_walkable_corridor(
            bsp_p,
            out_p,
            point_a=args["point_a"],
            point_b=args["point_b"],
            corridor_half_width=float(args.get("corridor_half_width", 24.0)),
            corridor_half_height=float(args.get("corridor_half_height", 40.0)),
            model_idx=int(args.get("model_idx", 0)),
            also_edit_hull0=bool(args.get("also_edit_hull0", False)),
            create_backup=bool(args.get("create_backup", True)),
        )
        return _text_result(res)

    res = edit_bsp_clipnodes(
        bsp_p,
        out_p,
        operation=action,
        bmin=args["bmin"],
        bmax=args["bmax"],
        model_idx=int(args.get("model_idx", 0)),
        hulls=tuple(int(h) for h in args.get("hulls", [1, 2, 3])),
        carve_mode=str(args.get("carve_mode", "player_tunnel")),
        pass_axis=str(args.get("pass_axis", "auto")),
        also_edit_hull0=bool(args.get("also_edit_hull0", False)),
        create_backup=bool(args.get("create_backup", True)),
    )
    return _text_result(res)


def _tool_bsp_mdl_collider_build(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v39_bsp_csg import (
        build_mdl_bsp_collider,
        list_bsp_mdl_entities,
        rebuild_submodel_bsp_hulls,
    )

    bsp_p = Path(str(args["bsp_path"])).resolve()
    action = str(args.get("action", "build_from_mdl"))
    if action == "list_mdl_entities":
        return _text_result({"bsp_path": str(bsp_p), "mdl_entities": list_bsp_mdl_entities(bsp_p)})

    out_p = Path(str(args.get("out_bsp_path") or bsp_p.with_name(f"{bsp_p.stem}_collider.bsp"))).resolve()
    if action == "rebuild_submodel":
        res = rebuild_submodel_bsp_hulls(
            bsp_p,
            out_p,
            model_idx=int(args["target_model_idx"]),
            max_planes=int(args.get("max_planes", 32)),
            create_backup=bool(args.get("create_backup", True)),
        )
        return _text_result(res)

    res = build_mdl_bsp_collider(
        bsp_p,
        Path(str(args["mdl_path"])).resolve(),
        out_p,
        origin=args.get("origin", [0.0, 0.0, 0.0]),
        angles_deg=args.get("angles_deg", [0.0, 0.0, 0.0]),
        scale=float(args.get("scale", 1.0)),
        decomposition=str(args.get("decomposition", "convex_hull")),
        mode=str(args.get("mode", "bake_into_worldspawn")),
        target_model_idx=int(args.get("target_model_idx", 0)),
        max_planes_per_part=int(args.get("max_planes_per_part", 24)),
        also_build_hull0=bool(args.get("also_build_hull0", True)),
        create_backup=bool(args.get("create_backup", True)),
    )
    return _text_result(res)


def _tool_bsp_models_merge(args: dict[str, Any]) -> dict[str, Any]:
    from sparta_studio.core.v39_bsp_csg import (
        list_bsp_submodels,
        merge_bsp_models,
        merge_external_bsp_model,
    )

    bsp_p = Path(str(args["bsp_path"])).resolve()
    action = str(args.get("action", "merge_internal"))
    if action == "list_submodels":
        return _text_result({"bsp_path": str(bsp_p), "submodels": list_bsp_submodels(bsp_p)})

    out_p = Path(str(args.get("out_bsp_path") or bsp_p.with_name(f"{bsp_p.stem}_merged.bsp"))).resolve()
    if action == "merge_external":
        res = merge_external_bsp_model(
            bsp_p,
            Path(str(args["source_bsp_path"])).resolve(),
            out_p,
            source_model_idx=int(args.get("source_model_idx", 1)),
            target_model_idx=int(args.get("target_model_idx", 0)),
            offset=args.get("offset", [0.0, 0.0, 0.0]),
            merge_clipnodes=bool(args.get("merge_clipnodes", True)),
            create_backup=bool(args.get("create_backup", True)),
        )
        return _text_result(res)

    res = merge_bsp_models(
        bsp_p,
        out_p,
        source_model_idx=int(args["source_model_idx"]),
        target_model_idx=int(args.get("target_model_idx", 0)),
        merge_clipnodes=bool(args.get("merge_clipnodes", True)),
        remove_source_entity=bool(args.get("remove_source_entity", True)),
        create_backup=bool(args.get("create_backup", True)),
    )
    return _text_result(res)


# ---------------------------------------------------------------------------
# Tool Registry (28 tools covering all 5 priorities + HL1 + BSP CSG)
# ---------------------------------------------------------------------------

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "mdl_inspect",
        "priority": 1,
        "category_ru": "1. Анализ и сравнение .mdl",
        "description": "Inspect a GoldSrc v10 (.mdl) model for CS 1.6 or Half-Life 1: triangles, vertices per submodel, bones, textures & flags, sequences/events, hitboxes, attachments, and HL1/CS16 role classification.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdl_path": {"type": "string", "description": "Absolute or relative path to .mdl file."},
                "include_doctor": {"type": "boolean", "default": False, "description": "Also run MDL Doctor diagnostics (anti-decompile, bbox, *T.mdl, >2048 verts)."},
            },
            "required": ["mdl_path"],
        },
        "handler": _tool_mdl_inspect,
    },
    {
        "name": "mdl_validate",
        "priority": 1,
        "category_ru": "1. Анализ и сравнение .mdl",
        "description": "Validate a GoldSrc .mdl against client limits (auto, steam_cs16, hl1_valve, classic_goldsrc, extended_engine) and optionally run player hitbox FairPlay check.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdl_path": {"type": "string", "description": "Path to .mdl file."},
                "profile": {"type": "string", "enum": ["auto", "steam_cs16", "hl1_valve", "classic_goldsrc", "extended_engine"], "default": "auto"},
                "check_hitboxes": {"type": "boolean", "default": False, "description": "Run player hitbox FairPlay alignment check."},
                "reference_mdl_path": {"type": "string", "description": "Optional custom reference .mdl for hitbox comparison (recommended for Half-Life 1 / custom skeletons)."},
                "dynamic_hitboxes": {"type": "boolean", "default": True, "description": "When reference_mdl_path is provided, also compute dynamic per-hitgroup Max & RMS deviation across normalized animation phases."},
                "sequence": {"description": "Optional animation sequence name or index for dynamic hitbox check."},
                "phase_samples": {"type": "integer", "default": 5, "description": "Number of normalized animation phases (0.0..1.0) to sample per sequence."},
            },
            "required": ["mdl_path"],
        },
        "handler": _tool_mdl_validate,
    },
    {
        "name": "mdl_compare",
        "priority": 1,
        "category_ru": "1. Анализ и сравнение .mdl",
        "description": "Deeply compare two GoldSrc .mdl files (e.g., original vs modified): size delta, triangles/verts, bones, texture SHA-256 diffs, sequences, hitboxes, attachments, and Markdown diff summary.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdl_a_path": {"type": "string", "description": "Path to original/baseline .mdl."},
                "mdl_b_path": {"type": "string", "description": "Path to modified/target .mdl."},
                "profile": {"type": "string", "enum": ["auto", "steam_cs16", "hl1_valve", "classic_goldsrc", "extended_engine"], "default": "auto"},
            },
            "required": ["mdl_a_path", "mdl_b_path"],
        },
        "handler": _tool_mdl_compare,
    },
    {
        "name": "mdl_render",
        "priority": 2,
        "category_ru": "2. Headless 3D-рендер (FOV/ракурс/анимация)",
        "description": "Render a GoldSrc .mdl headlessly (zero GPU/Qt) to PNG with custom FOV, camera preset or yaw/pitch, animation sequence/frame, skin family, map lighting, wireframe, bones, and hitboxes. Returns both JSON telemetry and base64 PNG image.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdl_path": {"type": "string", "description": "Path to .mdl file."},
                "out_png_path": {"type": "string", "description": "Optional output PNG path (defaults to temp folder)."},
                "width": {"type": "integer", "default": 640},
                "height": {"type": "integer", "default": 480},
                "fov_deg": {"type": "number", "description": "Vertical FOV in degrees (15..130). Defaults to 73.74 (GoldSrc default_fov 90 @ 4:3) for fpv and 52 for orbit."},
                "goldsrc_horizontal_fov": {"type": "number", "description": "Optional GoldSrc default_fov (e.g. 90) — automatically converted to exact 4:3 vertical FOV."},
                "camera_preset": {"type": "string", "enum": ["iso", "front", "back", "left", "right", "top", "bottom", "fpv"], "default": "iso"},
                "yaw_deg": {"type": "number", "description": "Optional custom camera yaw in degrees."},
                "pitch_deg": {"type": "number", "description": "Optional custom camera pitch in degrees (-88..88)."},
                "distance_mult": {"type": "number", "default": 1.0},
                "sequence": {"description": "Animation sequence index (int) or label name (string), or 'auto'."},
                "frame": {"type": "integer", "default": 0, "description": "Animation frame index."},
                "animation_phase": {"type": "number", "description": "Normalized animation phase (0.0..1.0), overrides frame for consistent cross-model comparison."},
                "body_value": {"type": "integer", "description": "Global GoldSrc Body Value (pev_body), matching Half-Life Asset Manager — decodes submodel=(body_value//base)%nummodels for all bodyparts at once."},
                "body_selection": {"description": "Optional per-bodypart submodel selection: list [sm0, sm1, ...] or object {\"Trim0\": 1} / {\"0\": 1}. Ignored if body_value is set."},
                "sync_linked_bodyparts": {"type": "boolean", "default": True, "description": "When using partial body_selection (e.g. {\"Trim0\": 1}), automatically sync linked parts (Trim0/Trim1/Trim2)."},
                "skin_family": {"type": "integer", "default": 0},
                "bg_hex": {"type": "string", "description": "Optional hex background color (e.g. '#13161B')."},
                "hud_label": {"description": "Boolean or custom footer text string for HUD bar.", "default": True},
                "lighting_preset": {"type": "string", "enum": ["studio", "de_dust2", "de_inferno", "dark_tunnel", "nvg", "muzzle_flash"], "default": "studio"},
                "fpv_mirror_x": {"type": "boolean", "default": False, "description": "Mirror X in FPV mode (cl_righthand 1 preview for CS 1.6 v_* models)."},
                "wireframe": {"type": "boolean", "default": False},
                "show_bones": {"type": "boolean", "default": False},
                "show_hitboxes": {"type": "boolean", "default": False},
                "include_image_base64": {"type": "boolean", "default": True},
            },
            "required": ["mdl_path"],
        },
        "handler": _tool_mdl_render,
    },
    {
        "name": "mdl_render_sheet",
        "priority": 2,
        "category_ru": "2. Headless 3D-рендер (FOV/ракурс/анимация)",
        "description": "Render a 2x2 multi-angle sheet ('angles'), 4-frame animation strip ('anim_strip'), multi-variant Body Value grid ('body_variants'), or side-by-side comparison ('compare') PNG headlessly.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdl_path": {"type": "string", "description": "Primary (or Before) .mdl path."},
                "mode": {"type": "string", "enum": ["angles", "anim_strip", "compare", "body_variants"], "default": "angles"},
                "compare_mdl_path": {"type": "string", "description": "After .mdl path for mode='compare' (optional if compare_body_value is set to compare two Body Values of the same model)."},
                "out_png_path": {"type": "string"},
                "cell_width": {"type": "integer", "default": 420},
                "cell_height": {"type": "integer", "default": 340},
                "fov_deg": {"type": "number"},
                "goldsrc_horizontal_fov": {"type": "number"},
                "sequence": {"description": "Sequence index or name, or 'auto'."},
                "frame": {"type": "integer", "default": 0},
                "animation_phase": {"type": "number", "description": "Normalized animation phase (0.0..1.0) so sequences of different frame counts align identically in compare mode."},
                "shared_camera": {"type": "boolean", "default": True, "description": "Use one unified camera bounding box for all panels in compare and body_variants modes."},
                "body_value": {"type": "integer", "description": "GoldSrc Body Value (pev_body, matching HLAM) for the model (or panel A in compare mode)."},
                "compare_body_value": {"type": "integer", "description": "GoldSrc Body Value for panel B in compare mode."},
                "body_values": {"type": "array", "items": {"type": "integer"}, "description": "Explicit list of Body Values to render in mode='body_variants' (defaults to all detected variants)."},
                "body_selection": {"description": "Optional per-bodypart submodel selection (used when body_value is omitted)."},
                "sync_linked_bodyparts": {"type": "boolean", "default": True},
                "skin_family": {"type": "integer", "default": 0},
                "bg_hex": {"type": "string", "description": "Optional hex background color (e.g. '#13161B')."},
                "hud_label": {"description": "Boolean or custom footer text string for HUD bar.", "default": True},
                "lighting_preset": {"type": "string", "enum": ["studio", "de_dust2", "de_inferno", "dark_tunnel", "nvg", "muzzle_flash"], "default": "studio"},
                "show_bones": {"type": "boolean", "default": False},
                "show_hitboxes": {"type": "boolean", "default": False},
                "wireframe": {"type": "boolean", "default": False},
                "include_image_base64": {"type": "boolean", "default": True},
            },
            "required": ["mdl_path"],
        },
        "handler": _tool_mdl_render_sheet,
    },
    {
        "name": "mdl_optimize_poly",
        "priority": 3,
        "category_ru": "3. Оптимизация полигонов без потерь",
        "description": "Optimize polygons of a GoldSrc .mdl using Attribute-Aware Perceptually Lossless QEM + Direct Binary MDL engine (preserves UV, bones, animations, textures, hitboxes, and attachments; 5x face/eye & hands protection).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdl_path": {"type": "string"},
                "out_mdl_path": {"type": "string", "description": "Output .mdl path (defaults to <stem>_opt.mdl)."},
                "mode": {"type": "string", "enum": ["smart_auto", "lossless", "balanced", "server_budget", "custom"], "default": "smart_auto"},
                "target_reduction": {"type": "number", "default": 0.35, "description": "Target reduction fraction (0.05..0.85) for balanced/custom modes."},
                "target_triangles": {"type": "integer"},
                "protect_hands": {"type": "boolean", "default": True},
                "protect_face": {"type": "boolean", "default": True},
                "preserve_uv_seams": {"type": "boolean", "default": True},
                "preserve_bone_seams": {"type": "boolean", "default": True},
            },
            "required": ["mdl_path"],
        },
        "handler": _tool_mdl_optimize_poly,
    },
    {
        "name": "mdl_textures_export",
        "priority": 4,
        "category_ru": "4. Текстуры, свечение и аксессуары",
        "description": "Export all textures from a GoldSrc .mdl to PNG files (plus optional UV wireframe overlays).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdl_path": {"type": "string"},
                "out_dir": {"type": "string"},
                "include_uv": {"type": "boolean", "default": True},
                "skin_family": {"type": "integer", "default": 0},
            },
            "required": ["mdl_path", "out_dir"],
        },
        "handler": _tool_mdl_textures_export,
    },
    {
        "name": "mdl_texture_remaster_or_replace",
        "priority": 4,
        "category_ru": "4. Текстуры, свечение и аксессуары",
        "description": "Remaster/upscale MDL textures ('remaster'), replace a specific texture from PNG with GoldSrc 8-bit quantization & flags ('replace'), or apply GoldSrc material FX ('material_fx': fullbright/additive/chrome/masked).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdl_path": {"type": "string"},
                "out_mdl_path": {"type": "string"},
                "action": {"type": "string", "enum": ["remaster", "replace", "material_fx"], "default": "remaster"},
                "tex_index": {"type": "integer", "default": 0},
                "tex_indices": {"type": "array", "items": {"type": "integer"}},
                "png_path": {"type": "string", "description": "PNG source image path (for action='replace' or masked/decal FX)."},
                "target_mode": {"type": "string", "enum": ["keep", "upscale_2x", "cap_512"], "default": "keep"},
                "sharpen": {"type": "number", "default": 0.55},
                "denoise": {"type": "number", "default": 0.25},
                "material_grain": {"type": "string", "enum": ["none", "metal", "wood", "fabric", "tactical"], "default": "none"},
                "fx_mode": {"type": "string", "enum": ["fullbright", "additive", "chrome", "masked"], "default": "fullbright"},
                "fullbright": {"type": "boolean"},
                "additive": {"type": "boolean"},
                "chrome": {"type": "boolean"},
                "masked": {"type": "boolean"},
            },
            "required": ["mdl_path"],
        },
        "handler": _tool_mdl_texture_remaster_or_replace,
    },
    {
        "name": "mdl_overlay_glow_layer",
        "priority": 4,
        "category_ru": "4. Текстуры, свечение и аксессуары",
        "description": "Add a glowing/animated SkinFamily plasma effect ('animated_plasma') OR project a PNG decal/makeup/emblem onto a separate 3D Fullbright/Additive/Masked overlay mesh ('overlay_png_3d') without touching base textures.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdl_path": {"type": "string"},
                "out_mdl_path": {"type": "string"},
                "mode": {"type": "string", "enum": ["animated_plasma", "overlay_png_3d"], "default": "animated_plasma"},
                "tex_index": {"type": "integer", "default": 0},
                "effect_key": {"type": "string", "enum": ["plasma_flow", "neon_pulse", "lava_veins", "cyber_scan", "toxic_ooze"], "default": "plasma_flow"},
                "num_frames": {"type": "integer", "default": 8},
                "primary_hex": {"type": "string", "default": "#00E5FF"},
                "secondary_hex": {"type": "string", "default": "#7C4DFF"},
                "png_path": {"type": "string", "description": "PNG path for mode='overlay_png_3d'."},
                "zone_key": {"type": "string", "default": "chest", "description": "Anchor zone (chest, back, helmet, receiver, magazine, blade)."},
                "target_mode": {"type": "string", "enum": ["overlay_layer", "base_texture"], "default": "overlay_layer"},
                "material_key": {"type": "string", "default": "fullbright_masked"},
                "width_3d": {"type": "number"},
            },
            "required": ["mdl_path"],
        },
        "handler": _tool_mdl_overlay_glow_layer,
    },
    {
        "name": "mdl_attach_accessory",
        "priority": 4,
        "category_ru": "4. Текстуры, свечение и аксессуары",
        "description": "Binary-kitbash a GoldSrc accessory .mdl (hat, mask, wings, backpack) onto a player .mdl bone (e.g. 'Bip01 Head', 'Bip01 Spine2') as a toggleable bodygroup or merged mesh.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "player_mdl_path": {"type": "string"},
                "accessory_mdl_path": {"type": "string"},
                "out_mdl_path": {"type": "string"},
                "bone_name": {"type": "string", "default": "Bip01 Head"},
                "offset_xyz": {"type": "array", "items": {"type": "number"}, "default": [0.0, 0.0, 0.0]},
                "rot_deg_xyz": {"type": "array", "items": {"type": "number"}, "default": [0.0, 0.0, 0.0]},
                "scale": {"type": "number", "default": 1.0},
                "mode": {"type": "string", "enum": ["bodygroup", "merge"], "default": "bodygroup"},
                "bodygroup_name": {"type": "string", "default": "accessory"},
            },
            "required": ["player_mdl_path", "accessory_mdl_path"],
        },
        "handler": _tool_mdl_attach_accessory,
    },
    {
        "name": "bsp_inspect_and_deps",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Inspect a GoldSrc BSP v30 map (T/CT spawns, skybox, embedded vs WAD textures, entities) and scan all required dependencies (.wad, .mdl, .spr, .wav, skybox) flagging missing files.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "bsp_path": {"type": "string"},
                "extra_cstrike_dirs": {"type": "array", "items": {"type": "string"}},
                "include_stock_assets": {"type": "boolean", "default": False},
            },
            "required": ["bsp_path"],
        },
        "handler": _tool_bsp_inspect_and_deps,
    },
    {
        "name": "bsp_edit_or_reskin",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Binary-patch a GoldSrc BSP v30 map: expand spawns to 32-40 + lightmap/night/weather/fog ('patch_advanced'), apply Winter/Autumn/Night/Cyberpunk seasonal reskin ('seasonal_reskin'), replace a texture/banner ('replace_texture'), or package .res + ZIP ('export_res_zip').",
        "inputSchema": {
            "type": "object",
            "properties": {
                "bsp_path": {"type": "string"},
                "out_path": {"type": "string"},
                "action": {"type": "string", "enum": ["patch_advanced", "seasonal_reskin", "replace_texture", "export_res_zip"], "default": "patch_advanced"},
                "expand_spawns_per_team": {"type": "integer", "description": "Target spawns per team (e.g. 16 for 32 slots, 20 for 40 slots)."},
                "lightmap_preset": {"type": "string", "default": "none"},
                "new_skyname": {"type": "string"},
                "weather_mode": {"type": "string", "enum": ["keep", "none", "rain", "snow"], "default": "keep"},
                "fog_enabled": {"type": "boolean", "default": False},
                "theme_key": {"type": "string", "enum": ["winter", "autumn", "night_neon", "cyberpunk", "desert_gold", "toxic_zm"], "default": "winter"},
                "strength": {"type": "number", "default": 0.85},
                "tex_index": {"type": "integer"},
                "png_path": {"type": "string"},
            },
            "required": ["bsp_path"],
        },
        "handler": _tool_bsp_edit_or_reskin,
    },
    {
        "name": "bsp_clean_and_rebrand_ads",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Auto-detect third-party ads on a GoldSrc BSP v30 map (textures, rotating prismatron billboards with exact 3D UV mirror detection, ad entities, .txt lines) and either erase them to native map wall/snow ('clean_neutral') or replace them with your own server banners/logo ('replace_own') in one pass + rename .txt/.res safely.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "bsp_path": {"type": "string"},
                "out_bsp_path": {"type": "string", "description": "Output .bsp path under a new safe map name (defaults to <stem>_clean.bsp)."},
                "action": {"type": "string", "enum": ["scan", "clean_neutral", "replace_own"], "default": "scan"},
                "selected_tex_indices": {"type": "array", "items": {"type": "integer"}},
                "banner_png_1": {"type": "string", "description": "Path to your main banner PNG/JPG (side 1)."},
                "banner_png_2": {"type": "string", "description": "Optional path to second banner PNG/JPG (backface 180° — auto-mirrored!)."},
                "logo_png": {"type": "string", "description": "Optional path to 1:1 logo PNG/JPG."},
                "banner_title": {"type": "string", "description": "Auto-generate banner title (no PNG needed)."},
                "banner_subtitle": {"type": "string", "description": "Auto-generate banner subtitle (IP / Telegram / site)."},
                "banner_title_2": {"type": "string"},
                "banner_subtitle_2": {"type": "string"},
                "banner_style": {"type": "string", "enum": ["sparta_gold", "winter_frost", "cyber_neon", "crimson_pro", "tactical_dark"], "default": "sparta_gold"},
                "respect_auto_mirror": {"type": "boolean", "default": True},
                "remove_rotating_billboards": {"type": "boolean", "default": False},
                "clean_companion_txt": {"type": "boolean", "default": True},
                "custom_txt_header": {"type": "string"},
                "export_zip_path": {"type": "string"},
            },
            "required": ["bsp_path"],
        },
        "handler": _tool_bsp_clean_and_rebrand_ads,
    },
    {
        "name": "bsp_batch_clean_ads",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Scan an entire maps/ folder for third-party ads across all .bsp maps and batch-clean or rebrand them with unified server banners + optional FastDL .bz2 mirror.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "maps_dir": {"type": "string"},
                "out_dir": {"type": "string"},
                "action": {"type": "string", "enum": ["scan", "clean_neutral", "replace_own"], "default": "scan"},
                "banner_title": {"type": "string"},
                "banner_subtitle": {"type": "string"},
                "banner_style": {"type": "string", "default": "sparta_gold"},
                "name_suffix": {"type": "string", "default": "_clean"},
                "also_build_bz2_fastdl": {"type": "boolean", "default": True},
            },
            "required": ["maps_dir"],
        },
        "handler": _tool_bsp_batch_clean_ads,
    },
    {
        "name": "bsp_overview_radar",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Generate an authentic calibrated CS 1.6 2D radar overview (overviews/<map>.bmp 8-bit indexed + <map>.txt ZOOM/ORIGIN/ROTATED) directly from BSP 3D geometry, returning preview PNG + base64.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "bsp_path": {"type": "string"},
                "out_overviews_dir": {"type": "string"},
                "ceiling_cut_ratio": {"type": "number", "default": 0.72},
                "draw_markers": {"type": "boolean", "default": True},
                "include_image_base64": {"type": "boolean", "default": True},
            },
            "required": ["bsp_path"],
        },
        "handler": _tool_bsp_overview_radar,
    },
    {
        "name": "bsp_entities_and_spawns",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Inspect structured BSP v30 entities (with 3D centers & categories) OR list all T/CT spawns with exact 32x32x72 hull collision check and optional CSDM *.spawns.cfg export.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "bsp_path": {"type": "string"},
                "action": {"type": "string", "enum": ["list_entities", "list_spawns"], "default": "list_entities"},
                "classname_filter": {"type": "string"},
                "export_csdm_path": {"type": "string"},
            },
            "required": ["bsp_path"],
        },
        "handler": _tool_bsp_entities_and_spawns,
    },
    {
        "name": "server_fps_profiler",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Profile a cstrike/ or valve/ directory for Top-20 client FPS killers and Top-20 heaviest FastDL files, estimating download time and optionally auto-optimizing heavy MDLs (Lossless QEM) and WAVs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mod_dir": {"type": "string"},
                "max_files_per_kind": {"type": "integer", "default": 400},
                "auto_optimize_top": {"type": "boolean", "default": False},
            },
            "required": ["mod_dir"],
        },
        "handler": _tool_server_fps_profiler,
    },
    {
        "name": "fastdl_audit_and_mirror",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Scan a cstrike/ or valve/ server directory for FastDL & Linux case-sensitivity issues, optionally build an incremental .bz2 mirror, and optionally HTTP-probe a live sv_downloadurl.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cstrike_dir": {"type": "string", "description": "Path to cstrike/ or valve/ directory."},
                "out_fastdl_dir": {"type": "string", "description": "Optional output directory to build incremental .bz2 mirror."},
                "compress_bz2": {"type": "boolean", "default": True},
                "lowercase_paths": {"type": "boolean", "default": True},
                "probe_url": {"type": "string", "description": "Optional live sv_downloadurl base URL to HTTP HEAD/GET check."},
                "max_files": {"type": "integer", "default": 4000},
            },
            "required": ["cstrike_dir"],
        },
        "handler": _tool_fastdl_audit_and_mirror,
    },
    {
        "name": "server_audit_cstrike",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Audit a GoldSrc server mod folder (cstrike/ or valve/) for broken MDL/SPR/WAV/BSP resources, Linux filename hazards, and the 512 precache limit, with optional safe autofix.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mod_dir": {"type": "string", "description": "Path to cstrike/ or valve/ folder."},
                "max_files_per_kind": {"type": "integer", "default": 300},
                "autofix": {"type": "boolean", "default": False},
            },
            "required": ["mod_dir"],
        },
        "handler": _tool_server_audit_cstrike,
    },
    {
        "name": "hl1_cs16_detect_profile",
        "priority": 1,
        "category_ru": "1. Анализ и сравнение .mdl",
        "description": "Discover local Steam Half-Life 1 (valve/) and Counter-Strike 1.6 (cstrike/) installations & asset counts, and optionally classify a specific .mdl between HL1 and CS 1.6 profiles.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdl_path": {"type": "string", "description": "Optional .mdl file to classify."},
                "extra_root": {"type": "string", "description": "Optional custom Half-Life root or mod directory."},
            },
        },
        "handler": _tool_hl1_cs16_detect_profile,
    },
    {
        "name": "bsp_embed_wads",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Inspect or embed all external .wad textures directly inside a GoldSrc .bsp (post-compile -nowadtextures, eliminates 'Couldn't open *.wad' crashes without Hammer).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "bsp_path": {"type": "string"},
                "action": {"type": "string", "enum": ["inspect", "embed"], "default": "inspect"},
                "out_bsp_path": {"type": "string"},
                "extra_wad_dirs": {"type": "array", "items": {"type": "string"}},
                "clear_wad_key": {"type": "boolean", "default": True},
            },
            "required": ["bsp_path"],
        },
        "handler": _tool_bsp_embed_wads,
    },
    {
        "name": "maps_preflight_audit",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Run a Pre-Flight crash & readiness audit across all maps/*.bsp in a cstrike/ folder (missing .wad/models/sprites/skybox/sound, Linux case, spawns <32), with optional batch .res and mapcycle.txt/maps.ini export.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "maps_or_cstrike_dir": {"type": "string"},
                "max_maps": {"type": "integer", "default": 200},
                "generate_res": {"type": "boolean", "default": False},
                "out_mapcycle_dir": {"type": "string"},
            },
            "required": ["maps_or_cstrike_dir"],
        },
        "handler": _tool_maps_preflight_audit,
    },
    {
        "name": "mdl_geometry_hitbox_doctor",
        "priority": 1,
        "category_ru": "1. Анализ и сравнение .mdl",
        "description": "Diagnose and binary-fix GoldSrc .mdl floor alignment (CS 1.6 Player Z=-36.5 / w_* Z=0.0) and refit hitboxes tightly to real bone mesh vertices to fix sunken models and hit-registration.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdl_path": {"type": "string"},
                "action": {"type": "string", "enum": ["diagnose", "fix_floor", "refit_hitboxes"], "default": "diagnose"},
                "out_mdl_path": {"type": "string"},
                "shift_z": {"type": "number"},
                "target_floor_z": {"type": "number"},
                "padding_units": {"type": "number", "default": 0.65},
                "only_problematic": {"type": "boolean", "default": False},
            },
            "required": ["mdl_path"],
        },
        "handler": _tool_mdl_geometry_hitbox_doctor,
    },
    {
        "name": "weaponlist_generate",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Generate CS 1.6 sprites/weapon_<custom>.txt and warning-free AMXX 1.10 MSG_WeaponList Pawn code for any of the 29 base CS 1.6 weapons.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "base_weapon": {"type": "string", "default": "weapon_ak47"},
                "custom_name": {"type": "string", "default": "weapon_ak47_sparta"},
                "sprite_stem": {"type": "string"},
                "full_plugin": {"type": "boolean", "default": True},
                "out_dir": {"type": "string"},
            },
        },
        "handler": _tool_weaponlist_generate,
    },
    {
        "name": "hud_message_generate",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Validate CS 1.6 HUD/DHUD screen coordinates & RGB colors against built-in CS 1.6 UI safe zones (radar/chat/HP/killfeed/crosshair, 128-byte DHUD limit) and generate AMXX 1.10 Pawn + plugin .cfg lines.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "layers": {"type": "array", "items": {"type": "object"}},
                "kind": {"type": "string", "enum": ["hud", "dhud"], "default": "hud"},
                "text": {"type": "string"},
                "r": {"type": "integer", "default": 240},
                "g": {"type": "integer", "default": 186},
                "b": {"type": "integer", "default": 73},
                "x": {"type": "number", "default": -1.0},
                "y": {"type": "number", "default": 0.25},
                "aspect": {"type": "string", "enum": ["4:3", "16:9"], "default": "4:3"},
                "use_sync_hud": {"type": "boolean", "default": True},
                "full_plugin": {"type": "boolean", "default": False},
            },
        },
        "handler": _tool_hud_message_generate,
    },
    {
        "name": "bsp_clipnodes_edit",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "GoldSrc BSP v30 Clipnode/Node CSG Editor: carve walkable passages through walls/clip barriers ('carve_passage' / 'corridor_ab'), add solid clip blockers ('add_solid_clip'), render 2D Hull 0-3 cross-sections ('render_slice'), or validate BSP limits ('validate').",
        "inputSchema": {
            "type": "object",
            "properties": {
                "bsp_path": {"type": "string"},
                "out_bsp_path": {"type": "string", "description": "Output .bsp path (alias: out_path)."},
                "out_path": {"type": "string", "description": "Output .bsp path."},
                "action": {"type": "string", "enum": ["carve_passage", "add_solid_clip", "corridor_ab", "render_slice", "validate"], "default": "carve_passage"},
                "bmin": {"type": "array", "items": {"type": "number"}},
                "bmax": {"type": "array", "items": {"type": "number"}},
                "point_a": {"type": "array", "items": {"type": "number"}},
                "point_b": {"type": "array", "items": {"type": "number"}},
                "corridor_half_width": {"type": "number", "default": 48.0},
                "corridor_half_height": {"type": "number", "default": 48.0},
                "hulls": {"type": "array", "items": {"type": "integer"}},
                "model_idx": {"type": "integer", "default": 0},
                "carve_mode": {"type": "string", "enum": ["player_tunnel", "raw_hull_space"], "default": "player_tunnel"},
                "pass_axis": {"type": "string", "enum": ["auto", "x", "y", "z", "all"], "default": "auto"},
                "also_edit_hull0": {"type": "boolean", "default": False},
                "hull_idx": {"type": "integer", "default": 1},
                "z_level": {"type": "number", "default": 40.0},
                "size": {"type": "integer", "default": 512},
                "include_image_base64": {"type": "boolean", "default": True},
                "create_backup": {"type": "boolean", "default": True},
            },
            "required": ["bsp_path"],
        },
        "handler": _tool_bsp_clipnodes_edit,
    },
    {
        "name": "bsp_mdl_collider_build",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Reconstruct GoldSrc BSP Hull 0/1/2/3 nodes & clipnodes for an imported .mdl model (with GoldSrc bevel planes & Minkowski expansion) and bake into worldspawn, create a *N func_wall, or rebuild an existing *N submodel's hulls.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "bsp_path": {"type": "string"},
                "mdl_path": {"type": "string"},
                "out_bsp_path": {"type": "string"},
                "action": {"type": "string", "enum": ["build_from_mdl", "rebuild_submodel", "list_mdl_entities"], "default": "build_from_mdl"},
                "origin": {"type": "array", "items": {"type": "number"}},
                "angles_deg": {"type": "array", "items": {"type": "number"}},
                "scale": {"type": "number", "default": 1.0},
                "decomposition": {"type": "string", "enum": ["convex_hull", "per_bodypart", "aabb"], "default": "convex_hull"},
                "mode": {"type": "string", "enum": ["bake_into_worldspawn", "new_submodel_func_wall", "rebuild_existing_submodel"], "default": "bake_into_worldspawn"},
                "target_model_idx": {"type": "integer", "default": 0},
                "also_build_hull0": {"type": "boolean", "default": True},
            },
            "required": ["bsp_path"],
        },
        "handler": _tool_bsp_mdl_collider_build,
    },
    {
        "name": "bsp_models_merge",
        "priority": 5,
        "category_ru": "5. Аудит карт (.bsp), FastDL и сервера",
        "description": "Merge two GoldSrc BSP v30 brush models together (*A + *B -> *A) or bake a submodel (*N) / external .bsp model directly into worldspawn (*0) with exact Hull 0-3 CSG union, marksurfaces, and symmetric RLE PVS repacking.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "bsp_path": {"type": "string"},
                "source_bsp_path": {"type": "string"},
                "out_bsp_path": {"type": "string"},
                "action": {"type": "string", "enum": ["merge_internal", "merge_external", "list_submodels"], "default": "merge_internal"},
                "source_model_idx": {"type": "integer", "default": 1},
                "target_model_idx": {"type": "integer", "default": 0},
                "offset": {"type": "array", "items": {"type": "number"}},
                "merge_clipnodes": {"type": "boolean", "default": True},
                "remove_source_entity": {"type": "boolean", "default": True},
            },
            "required": ["bsp_path"],
        },
        "handler": _tool_bsp_models_merge,
    },
]

_TOOL_MAP: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    t["name"]: t["handler"] for t in MCP_TOOLS
}


def list_mcp_tools_public() -> list[dict[str, Any]]:
    """Return MCP tools/list descriptors (without internal handler keys)."""
    return [
        {
            "name": t["name"],
            "description": t["description"],
            "inputSchema": t["inputSchema"],
        }
        for t in MCP_TOOLS
    ]


def handle_jsonrpc_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Process one decoded JSON-RPC 2.0 request/notification dict and return response dict (or None for notifications)."""
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or method == "notifications/cancelled":
        return None

    if method == "initialize":
        client_ver = str(params.get("protocolVersion", "2024-11-05"))
        proto = client_ver if client_ver in SUPPORTED_PROTOCOL_VERSIONS else "2024-11-05"
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": proto,
                "capabilities": {
                    "tools": {"listChanged": False},
                },
                "serverInfo": {
                    "name": MCP_SERVER_NAME,
                    "title": APP_NAME,
                    "version": APP_VERSION,
                },
                "instructions": (
                    "SPARTA 3D Model Studio PRO MCP Server for GoldSrc (Counter-Strike 1.6 & Half-Life 1). "
                    "Use mdl_inspect/mdl_validate/mdl_compare for diagnostics, mdl_render/mdl_render_sheet for headless 3D visual inspection, "
                    "mdl_optimize_poly for lossless QEM optimization, mdl_textures_export/mdl_texture_remaster_or_replace/mdl_overlay_glow_layer/mdl_attach_accessory for asset authoring, "
                    "and bsp_inspect_and_deps/bsp_edit_or_reskin/fastdl_audit_and_mirror/server_audit_cstrike for server & map workflows."
                ),
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {"tools": list_mcp_tools_public()},
        }

    if method == "tools/call":
        tool_name = str(params.get("name", ""))
        tool_args = params.get("arguments") or {}
        handler = _TOOL_MAP.get(tool_name)
        if handler is None:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": f"Unknown tool: {tool_name}"}],
                    "isError": True,
                },
            }
        try:
            with contextlib.redirect_stdout(sys.stderr):
                res = handler(tool_args)
            return {"jsonrpc": "2.0", "id": msg_id, "result": res}
        except Exception as exc:
            tb = traceback.format_exc(limit=6)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {
                                    "error": str(exc),
                                    "error_type": type(exc).__name__,
                                    "tool": tool_name,
                                    "traceback": tb,
                                },
                                ensure_ascii=False,
                                indent=2,
                            ),
                        }
                    ],
                    "isError": True,
                },
            }

    if msg_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def _read_next_message(stream: io.BufferedReader) -> tuple[dict[str, Any] | None, str]:
    """Read next JSON-RPC message supporting BOTH standard MCP newline-delimited JSON and optional Content-Length framing."""
    while True:
        line = stream.readline()
        if not line:
            return None, "jsonl"
        stripped = line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if low.startswith(b"content-length:"):
            try:
                length = int(stripped.split(b":", 1)[1].strip())
            except ValueError:
                continue
            # Consume remaining headers until blank line
            while True:
                hdr = stream.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            body = stream.read(length)
            if not body:
                return None, "lsp"
            return json.loads(body.decode("utf-8")), "lsp"
        return json.loads(stripped.decode("utf-8")), "jsonl"


def _write_message(stream: io.BufferedWriter, payload: dict[str, Any], framing: str = "jsonl") -> None:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if framing == "lsp":
        header = f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii")
        stream.write(header + raw)
    else:
        stream.write(raw + b"\n")
    stream.flush()


def _ensure_stdio_buffers() -> tuple[io.BufferedReader | None, io.BufferedWriter | None]:
    """Resolve binary stdin/stdout streams even inside Windows GUI-subsystem (--windowed) frozen EXEs."""
    in_buf = getattr(sys.stdin, "buffer", None) if sys.stdin is not None else None
    out_buf = getattr(sys.stdout, "buffer", None) if sys.stdout is not None else None
    if (in_buf is None or out_buf is None) and sys.platform == "win32":
        try:
            import ctypes
            import msvcrt
            import os

            k32 = ctypes.windll.kernel32
            if in_buf is None:
                h_in = k32.GetStdHandle(-10)  # STD_INPUT_HANDLE
                if h_in and h_in not in (-1, 0):
                    fd_in = msvcrt.open_osfhandle(int(h_in), os.O_RDONLY | os.O_BINARY)
                    in_buf = os.fdopen(fd_in, "rb", buffering=0)
                    in_buf = io.BufferedReader(in_buf)
            if out_buf is None:
                h_out = k32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
                if h_out and h_out not in (-1, 0):
                    fd_out = msvcrt.open_osfhandle(int(h_out), os.O_WRONLY | os.O_BINARY)
                    out_raw = os.fdopen(fd_out, "wb", buffering=0)
                    out_buf = io.BufferedWriter(out_raw)
        except Exception:
            pass
    return in_buf, out_buf


def run_stdio_server() -> int:
    """Run blocking MCP JSON-RPC 2.0 server over stdin/stdout pipes until EOF."""
    in_buf, out_buf = _ensure_stdio_buffers()
    if in_buf is None or out_buf is None:
        if sys.stderr is not None:
            sys.stderr.write("SPARTA MCP: stdin/stdout binary buffers are unavailable.\n")
        return 2

    while True:
        try:
            msg, framing = _read_next_message(in_buf)
        except json.JSONDecodeError as exc:
            _write_message(
                out_buf,
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}},
            )
            continue
        except (EOFError, BrokenPipeError, KeyboardInterrupt):
            break
        if msg is None:
            break
        if isinstance(msg, list):
            for item in msg:
                if isinstance(item, dict):
                    resp = handle_jsonrpc_message(item)
                    if resp is not None:
                        _write_message(out_buf, resp, framing=framing)
        elif isinstance(msg, dict):
            resp = handle_jsonrpc_message(msg)
            if resp is not None:
                _write_message(out_buf, resp, framing=framing)
    return 0


if __name__ == "__main__":
    raise SystemExit(run_stdio_server())
