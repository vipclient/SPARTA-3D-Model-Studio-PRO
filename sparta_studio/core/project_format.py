"""Editable SPARTA Project Format (.s3dproj), Autosave, and Crash Recovery (Section 24)."""

from __future__ import annotations

import io
import json
import shutil
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

from sparta_studio.app_info import APP_VERSION, atomic_write_bytes, autosave_dir


PROJECT_SCHEMA_VERSION = 1


@dataclass
class PaintLayerData:
    layer_id: str
    name: str
    tex_idx: int
    visible: bool = True
    opacity: float = 1.0
    blend_mode: str = "normal"  # normal | multiply | overlay | screen
    image_rgba: Image.Image | None = None


@dataclass
class SpartaProject:
    project_path: Path | None = None
    source_mdl_path: str = ""
    current_mdl_path: str = ""
    profile_key: str = "steam_cs16"
    paint_layers: list[PaintLayerData] = field(default_factory=list)
    decals: list[dict[str, Any]] = field(default_factory=list)
    optimization_settings: dict[str, Any] = field(default_factory=dict)
    export_settings: dict[str, Any] = field(default_factory=dict)
    operation_history: list[dict[str, Any]] = field(default_factory=list)
    notes: str = ""
    created_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M:%S"))
    updated_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M:%S"))


def save_project(project: SpartaProject, out_path: str | Path, thumbnail: Image.Image | None = None) -> Path:
    """Save full editable .s3dproj ZIP archive atomically with geometry, textures, layers, decals, and history."""
    dst = Path(out_path).resolve()
    if dst.suffix.lower() != ".s3dproj":
        dst = dst.with_suffix(".s3dproj")
    project.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        layers_meta = []
        for idx, layer in enumerate(project.paint_layers):
            png_name = f"layers/layer_{idx:03d}_{layer.layer_id}.png"
            if layer.image_rgba is not None:
                ib = io.BytesIO()
                layer.image_rgba.convert("RGBA").save(ib, format="PNG")
                zf.writestr(png_name, ib.getvalue())
            layers_meta.append({
                "layer_id": layer.layer_id,
                "name": layer.name,
                "tex_idx": layer.tex_idx,
                "visible": layer.visible,
                "opacity": layer.opacity,
                "blend_mode": layer.blend_mode,
                "png_file": png_name if layer.image_rgba is not None else None,
            })

        has_source = bool(project.source_mdl_path and Path(project.source_mdl_path).is_file())
        has_current = bool(project.current_mdl_path and Path(project.current_mdl_path).is_file())
        src_name = Path(project.source_mdl_path).name if has_source else "source.mdl"
        cur_name = Path(project.current_mdl_path).name if has_current else src_name

        if has_source:
            zf.write(project.source_mdl_path, f"models/source_{src_name}")
            src_t = Path(project.source_mdl_path).with_name(Path(project.source_mdl_path).stem + "T.mdl")
            if src_t.is_file():
                zf.write(src_t, f"models/source_{src_t.name}")
        if has_current:
            zf.write(project.current_mdl_path, f"models/current_{cur_name}")
            cur_t = Path(project.current_mdl_path).with_name(Path(project.current_mdl_path).stem + "T.mdl")
            if cur_t.is_file():
                zf.write(cur_t, f"models/current_{cur_t.name}")

        if thumbnail is not None:
            tb = io.BytesIO()
            thumbnail.convert("RGBA").resize((320, 240), Image.Resampling.LANCZOS).save(tb, format="PNG")
            zf.writestr("thumbnail.png", tb.getvalue())

        manifest = {
            "schema_version": PROJECT_SCHEMA_VERSION,
            "app_version": APP_VERSION,
            "created_at": project.created_at,
            "updated_at": project.updated_at,
            "profile_key": project.profile_key,
            "source_mdl_entry": f"models/source_{src_name}" if has_source else None,
            "current_mdl_entry": f"models/current_{cur_name}" if has_current else None,
            "original_source_path": project.source_mdl_path,
            "paint_layers": layers_meta,
            "decals": project.decals,
            "optimization_settings": project.optimization_settings,
            "export_settings": project.export_settings,
            "operation_history": project.operation_history,
            "notes": project.notes,
        }
        zf.writestr("sparta_project.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    atomic_write_bytes(dst, buf.getvalue(), create_backup=True)
    project.project_path = dst
    return dst


def load_project(proj_path: str | Path, extract_dir: str | Path) -> SpartaProject:
    """Open an editable .s3dproj file without losing paint layers, decals, or history."""
    src = Path(proj_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Файл проекта не найден: {src}")
    if not zipfile.is_zipfile(src):
        raise ValueError(f"«{src.name}» — не проект SPARTA (.s3dproj), или файл повреждён.")
    ext_dir = Path(extract_dir).resolve()
    if ext_dir.exists():
        shutil.rmtree(ext_dir, ignore_errors=True)
    ext_dir.mkdir(parents=True, exist_ok=True)

    def _safe_under(base_dir: Path, rel_entry: str, *, allow_dir_root: bool = False) -> Path:
        raw = str(rel_entry or "").replace("\\", "/")
        if not raw or "\x00" in raw or raw.startswith("/"):
            raise ValueError(f"Небезопасный путь в архиве проекта: {rel_entry}")
        parts = [p for p in raw.split("/") if p]
        if any(p == ".." or ":" in p for p in parts):
            raise ValueError(f"Небезопасный путь в архиве проекта: {rel_entry}")
        target = (base_dir / raw).resolve()
        if allow_dir_root and target == base_dir:
            return target
        if base_dir not in target.parents:
            raise ValueError(f"Небезопасный путь в архиве проекта: {rel_entry}")
        return target

    with zipfile.ZipFile(src, "r") as zf:
        if "sparta_project.json" not in zf.namelist():
            raise ValueError("Файл не является корректным проектом SPARTA (.s3dproj).")
        manifest = json.loads(zf.read("sparta_project.json").decode("utf-8"))

        # Safe extraction preventing Zip Slip path traversal (directory-boundary checked)
        for member in zf.namelist():
            is_dir = member.endswith("/")
            target = _safe_under(ext_dir, member, allow_dir_root=is_dir)
            if is_dir:
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(member))

        layers: list[PaintLayerData] = []
        for lm in manifest.get("paint_layers", []):
            img = None
            pf = lm.get("png_file")
            if pf:
                pf_path = _safe_under(ext_dir, str(pf))
                if pf_path.is_file():
                    img = Image.open(pf_path).convert("RGBA")
            layers.append(
                PaintLayerData(
                    layer_id=lm["layer_id"],
                    name=lm["name"],
                    tex_idx=int(lm["tex_idx"]),
                    visible=bool(lm.get("visible", True)),
                    opacity=float(lm.get("opacity", 1.0)),
                    blend_mode=lm.get("blend_mode", "normal"),
                    image_rgba=img,
                )
            )

    src_entry = manifest.get("source_mdl_entry")
    cur_entry = manifest.get("current_mdl_entry")
    src_mdl = ""
    if src_entry:
        sp = _safe_under(ext_dir, str(src_entry))
        if sp.is_file():
            src_mdl = str(sp)
    cur_mdl = src_mdl
    if cur_entry:
        cp = _safe_under(ext_dir, str(cur_entry))
        if cp.is_file():
            cur_mdl = str(cp)

    return SpartaProject(
        project_path=src,
        source_mdl_path=src_mdl,
        current_mdl_path=cur_mdl,
        profile_key=manifest.get("profile_key", "steam_cs16"),
        paint_layers=layers,
        decals=manifest.get("decals", []),
        optimization_settings=manifest.get("optimization_settings", {}),
        export_settings=manifest.get("export_settings", {}),
        operation_history=manifest.get("operation_history", []),
        notes=manifest.get("notes", ""),
        created_at=manifest.get("created_at", ""),
        updated_at=manifest.get("updated_at", ""),
    )


def write_autosave(project: SpartaProject) -> Path:
    dst = autosave_dir() / "recovery.s3dproj"
    return save_project(project, dst)


def find_crash_recovery() -> Path | None:
    cand = autosave_dir() / "recovery.s3dproj"
    return cand if cand.is_file() else None


def clear_crash_recovery() -> None:
    cand = autosave_dir() / "recovery.s3dproj"
    if cand.is_file():
        try:
            cand.unlink()
        except OSError:
            pass
