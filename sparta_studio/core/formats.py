"""Content-based magic-byte format detection for all 14+ supported 3D, image, and project formats."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DetectedFormat:
    kind: str            # e.g. 'goldsrc_mdl', 'source_mdl', 'goldsrc_seqgroup', 'smd', 'qc', 'obj', 'fbx', 'gltf', 'glb', 'stl', 'dae', 'ply', 'png', 'bmp', 'tga', 'jpeg', 'webp', 's3dproj', 'unknown'
    category: str        # 'mdl' | 'mesh' | 'script' | 'image' | 'project' | 'unsupported'
    version: int | None
    description: str
    supported: bool
    warning: str = ""


def detect_file_format(path: str | Path) -> DetectedFormat:
    """
    Detect true file format from binary/text magic bytes first (never trusting extension alone).
    Explicitly separates GoldSrc MDL v10 from Source Engine MDL (v44-v49) and IDSQ sequence groups!
    """
    p = Path(path)
    if not p.is_file():
        return DetectedFormat("missing", "unsupported", None, "Файл не найден", False)

    size = p.stat().st_size
    if size == 0:
        return DetectedFormat("empty", "unsupported", None, "Пустой файл (0 байт)", False)

    with p.open("rb") as f:
        head = f.read(4096)

    ext = p.suffix.lower()

    # 1. GoldSrc / Source MDL & Sequence Groups
    if len(head) >= 8 and head[:4] == b"IDST":
        ver = struct.unpack_from("<i", head, 4)[0]
        if ver == 10:
            return DetectedFormat("goldsrc_mdl", "mdl", 10, "GoldSrc StudioMDL v10 (CS 1.6 / Half-Life)", True)
        if 44 <= ver <= 53:
            return DetectedFormat(
                "source_mdl",
                "unsupported",
                ver,
                f"Source Engine MDL v{ver} (CS:S / CS:GO / HL2 — НЕ GoldSrc v10!)",
                False,
                "Обнаружен формат Source Engine MDL, несовместимый с CS 1.6 / GoldSrc v10.",
            )
        return DetectedFormat(
            "unknown_mdl",
            "unsupported",
            ver,
            f"Неизвестная версия StudioMDL v{ver}",
            False,
            f"Версия MDL {ver} не является GoldSrc v10.",
        )

    if len(head) >= 8 and head[:4] == b"IDSQ":
        ver = struct.unpack_from("<i", head, 4)[0]
        return DetectedFormat(
            "goldsrc_seqgroup",
            "mdl",
            ver,
            f"GoldSrc Sequence Group (IDSQ v{ver}) — внешний файл анимаций",
            False,
            "Это вспомогательный файл группы анимаций (*01.mdl). Откройте основной файл модели.",
        )

    # 2. SPARTA Project (.s3dproj ZIP archive with manifest)
    if head[:4] == b"PK\x03\x04":
        if ext == ".s3dproj" or b"sparta_project.json" in head:
            return DetectedFormat("s3dproj", "project", 1, "Проект SPARTA 3D Model Studio PRO (.s3dproj)", True)

    # 3. Images by magic signature
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return DetectedFormat("png", "image", None, "PNG изображение", True)
    if head[:2] == b"BM" and len(head) >= 14:
        return DetectedFormat("bmp", "image", None, "BMP изображение", True)
    if head[:3] == b"\xff\xd8\xff":
        return DetectedFormat("jpeg", "image", None, "JPEG изображение", True)
    if head[:4] == b"RIFF" and len(head) >= 12 and head[8:12] == b"WEBP":
        return DetectedFormat("webp", "image", None, "WebP изображение", True)

    # 4. Binary 3D formats by magic
    if head[:4] == b"glTF":
        ver = struct.unpack_from("<I", head, 4)[0] if len(head) >= 8 else 2
        return DetectedFormat("glb", "mesh", ver, f"Binary glTF / GLB v{ver}", True)
    if head[:21] == b"Kaydara FBX Binary  \x00":
        return DetectedFormat("fbx", "mesh", None, "Autodesk FBX (Binary)", True)
    if head[:4] == b"ply\n" or head[:5] == b"ply\r\n":
        return DetectedFormat("ply", "mesh", None, "Stanford PLY", True)

    # 5. Text-based 3D & script formats
    try:
        txt = head.decode("utf-8", errors="ignore").lstrip("\ufeff \t\r\n")
    except Exception:
        txt = ""
    low = txt.lower()

    if txt.startswith("version 1") and ("nodes" in low or "skeleton" in low or "triangles" in low):
        return DetectedFormat("smd", "mesh", 1, "GoldSrc / Valve SMD v1", True)
    if "$modelname" in low or "$body" in low or "$bodygroup" in low or "$sequence" in low:
        return DetectedFormat("qc", "script", None, "GoldSrc QC скрипт компиляции", True)
    if low.startswith("{") and ('"asset"' in low and ('"scenes"' in low or '"meshes"' in low or '"gltf"' in low)):
        return DetectedFormat("gltf", "mesh", 2, "glTF 2.0 JSON", True)
    if "<collada" in low:
        return DetectedFormat("dae", "mesh", None, "COLLADA (.dae)", True)
    if "; fbx " in low or "fbxheaderextension" in low:
        return DetectedFormat("fbx", "mesh", None, "Autodesk FBX (ASCII)", True)
    if low.startswith("solid ") and ("facet normal" in low or "endsolid" in low):
        return DetectedFormat("stl", "mesh", None, "STL (ASCII)", True)

    # Binary STL check: 80-byte header + uint32 triangle count -> size == 84 + 50 * n_tris
    if len(head) >= 84:
        n_tris = struct.unpack_from("<I", head, 80)[0]
        if n_tris > 0 and (84 + n_tris * 50) == size:
            return DetectedFormat("stl", "mesh", None, f"STL (Binary, {n_tris} tris)", True)

    # Wavefront OBJ text check
    obj_markers = sum(
        1 for ln in txt.splitlines()[:80]
        if ln.lstrip().startswith(("v ", "vt ", "vn ", "f ", "mtllib ", "usemtl ", "o ", "g "))
    )
    if obj_markers >= 3 or (ext == ".obj" and obj_markers >= 1):
        return DetectedFormat("obj", "mesh", None, "Wavefront OBJ", True)

    # TGA header check (no fixed magic, validated via header fields + optional footer)
    if len(head) >= 18:
        id_len, cmap_type, img_type = head[0], head[1], head[2]
        w, h = struct.unpack_from("<HH", head, 12)
        bpp = head[16]
        if cmap_type in (0, 1) and img_type in (1, 2, 3, 9, 10, 11) and bpp in (8, 16, 24, 32) and 1 <= w <= 8192 and 1 <= h <= 8192:
            if ext == ".tga":
                return DetectedFormat("tga", "image", None, f"Truevision TGA ({w}x{h} {bpp}bpp)", True)
            with p.open("rb") as f:
                if size >= 26:
                    f.seek(-26, 2)
                    if b"TRUEVISION-XFILE." in f.read(26):
                        return DetectedFormat("tga", "image", None, f"Truevision TGA ({w}x{h} {bpp}bpp)", True)

    # Fallback on extension with warning
    ext_map = {
        ".smd": ("smd", "mesh", "SMD (по расширению)"),
        ".qc": ("qc", "script", "QC скрипт (по расширению)"),
        ".obj": ("obj", "mesh", "Wavefront OBJ (по расширению)"),
        ".fbx": ("fbx", "mesh", "FBX (по расширению)"),
        ".gltf": ("gltf", "mesh", "glTF (по расширению)"),
        ".glb": ("glb", "mesh", "GLB (по расширению)"),
        ".stl": ("stl", "mesh", "STL (по расширению)"),
        ".dae": ("dae", "mesh", "COLLADA DAE (по расширению)"),
        ".ply": ("ply", "mesh", "PLY (по расширению)"),
        ".s3dproj": ("s3dproj", "project", "SPARTA Project"),
    }
    if ext in ext_map:
        k, cat, desc = ext_map[ext]
        return DetectedFormat(k, cat, None, desc, True, "Определено по расширению файла.")

    return DetectedFormat("unknown", "unsupported", None, f"Неизвестный формат ({ext or 'без расширения'})", False)
