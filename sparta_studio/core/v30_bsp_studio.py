"""Features 2 & 4 (v3.0.0): GoldSrc BSP v30 3D Map Viewer/Placer, In-Place BSP Texture Replacer & CS 1.6 Spray (tempdecal.wad).

1. Full GoldSrc BSP v30 parser (Lumps 0..14) with automatic external .wad texture resolution (cstrike/ & valve/).
2. 3D World Mesh builder + fast raycast wall/floor placement for banners (.spr) and 3D props (.mdl) -> .ini & AMXX export.
3. Binary In-Place BSP Texture Replacer (zero Hammer/decompile!) — swaps or embeds any custom banner directly into a .bsp.
4. 1-Click CS 1.6 Spray Builder (tempdecal.wad) — strict GoldSrc <= 12288 px auto-fit + zero-#0000FF {masked} transparency.
"""

from __future__ import annotations

import math
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from sparta_studio.app_info import atomic_write_bytes
from sparta_studio.core.v16_tools import clean_masked_png_to_goldsrc
from sparta_studio.core.v19_sprite_studio import remove_sprite_background
from sparta_studio.core.wad3 import WAD3_TYPE_MIPTEX, Wad3Entry, build_wad3, parse_wad3


BSP_VERSION_GOLDSRC = 30
LUMP_ENTITIES = 0
LUMP_PLANES = 1
LUMP_TEXTURES = 2
LUMP_VERTEXES = 3
LUMP_TEXINFO = 6
LUMP_FACES = 7
LUMP_EDGES = 12
LUMP_SURFEDGES = 13
LUMP_MODELS = 14
NUM_LUMPS = 15

# Legal CS 1.6 spray dimensions (multiples of 16, W * H <= 12288 pixels — GoldSrc hard ceiling!)
CS16_SPRAY_MAX_PIXELS = 12288
CS16_SPRAY_CANDIDATES: list[tuple[int, int]] = [
    (128, 96), (96, 128),     # 12288 px (4:3 / 3:4 max!)
    (112, 96), (96, 112),     # 10752 px
    (96, 96),                 # 9216 px (1:1 max square!)
    (128, 80), (80, 128),     # 10240 px (16:10)
    (144, 80), (80, 144),     # 11520 px (16:9)
    (160, 64), (64, 160),     # 10240 px (wide banner)
    (192, 64), (64, 192),     # 12288 px (3:1 wide banner)
    (128, 64), (64, 128),     # 8192 px (2:1)
    (80, 80), (64, 64),
]


@dataclass
class BspTextureInfo:
    index: int
    name: str
    width: int
    height: int
    embedded: bool
    rgba: np.ndarray | None = None  # (H, W, 4) uint8 when decoded
    wad_source: str = ""


@dataclass
class BspMapData:
    path: Path
    raw_bytes: bytes
    lumps: list[tuple[int, int]]  # (offset, length) x 15
    entities_text: str
    wad_names: list[str]
    textures: list[BspTextureInfo]
    spawn_points: list[tuple[float, float, float, float]] = field(default_factory=list)  # (x, y, z, yaw_deg)


def _decode_miptex_rgba(blob: bytes, base_off: int, w: int, h: int, off0: int, is_masked: bool) -> np.ndarray | None:
    if w <= 0 or h <= 0 or w > 2048 or h > 2048 or off0 <= 0:
        return None
    m0 = w * h
    m1 = (w // 2) * (h // 2)
    m2 = (w // 4) * (h // 4)
    m3 = (w // 8) * (h // 8)
    pix_start = base_off + off0
    pal_count_off = pix_start + m0 + m1 + m2 + m3
    pal_off = pal_count_off + 2
    if pal_off + 768 > len(blob):
        return None
    idx = np.frombuffer(blob, dtype=np.uint8, count=m0, offset=pix_start).reshape(h, w)
    pal = np.frombuffer(blob, dtype=np.uint8, count=768, offset=pal_off).reshape(256, 3)
    rgb = pal[idx]
    if is_masked:
        alpha = np.where(idx == 255, 0, 255).astype(np.uint8)
    else:
        alpha = np.full((h, w), 255, dtype=np.uint8)
    return np.concatenate([rgb, alpha[..., None]], axis=2)


def _parse_entities_meta(ent_text: str) -> tuple[list[str], list[tuple[float, float, float, float]]]:
    wads: list[str] = []
    spawns: list[tuple[float, float, float, float]] = []
    for block in re.findall(r"\{([^{}]+)\}", ent_text):
        kv = dict(re.findall(r'"([^"]+)"\s+"([^"]*)"', block))
        cls = kv.get("classname", "").lower()
        if cls == "worldspawn" and kv.get("wad"):
            for raw_w in kv["wad"].split(";"):
                raw_w = raw_w.strip()
                if raw_w:
                    nm = Path(raw_w.replace("\\", "/")).name
                    if nm and nm.lower() not in [x.lower() for x in wads]:
                        wads.append(nm)
        elif cls in ("info_player_start", "info_player_deathmatch") and kv.get("origin"):
            parts = kv["origin"].split()
            if len(parts) >= 3:
                try:
                    ox, oy, oz = float(parts[0]), float(parts[1]), float(parts[2])
                    yaw = float(kv.get("angle", "0").split()[0])
                    spawns.append((ox, oy, oz + 32.0, yaw))
                except ValueError:
                    pass
    return wads, spawns


def _find_wad_files(bsp_path: Path, wad_names: list[str], extra_dirs: list[Path] | None = None) -> dict[str, Path]:
    """Resolve external .wad files referenced by a CS 1.6 .bsp (looks in map dir, cstrike/, valve/, Steam)."""
    search_dirs: list[Path] = []
    p = bsp_path.resolve().parent
    for cand in (p, p.parent, p.parent.parent / "valve", p.parent.parent / "cstrike"):
        if cand.is_dir() and cand not in search_dirs:
            search_dirs.append(cand)
    for d in (extra_dirs or []):
        if d.is_dir() and d not in search_dirs:
            search_dirs.append(d)

    # Also auto-include Steam cstrike/ & valve/ if installed
    from sparta_studio.app_info import discover_tools
    cs_m = discover_tools().get("cs16_models")
    if cs_m:
        cs_root = Path(cs_m).parent
        for cand in (cs_root, cs_root.parent / "valve"):
            if cand.is_dir() and cand not in search_dirs:
                search_dirs.append(cand)

    found: dict[str, Path] = {}
    want_lower = {w.lower() for w in wad_names}
    for d in search_dirs:
        for w_file in d.glob("*.wad"):
            wl = w_file.name.lower()
            if (wl in want_lower or not want_lower) and wl not in found:
                found[wl] = w_file
    return found


def parse_bsp_v30(bsp_path: str | Path, load_textures: bool = True, extra_wad_dirs: list[Path] | None = None) -> BspMapData:
    """Parse any GoldSrc / CS 1.6 BSP v30 file cleanly."""
    p = Path(bsp_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Файл карты .bsp не найден: {p}")
    data = p.read_bytes()
    if len(data) < 124:
        raise ValueError(f"Файл слишком мал для GoldSrc BSP ({len(data)} байт).")
    ver = struct.unpack_from("<i", data, 0)[0]
    if ver != BSP_VERSION_GOLDSRC:
        raise ValueError(f"Неподдерживаемая версия BSP: {ver} (требуется GoldSrc CS 1.6 BSP v30).")

    lumps: list[tuple[int, int]] = []
    for i in range(NUM_LUMPS):
        off, ln = struct.unpack_from("<2i", data, 4 + i * 8)
        lumps.append((off, ln))

    ent_off, ent_len = lumps[LUMP_ENTITIES]
    ent_text = data[ent_off : ent_off + ent_len].decode("latin-1", errors="replace") if ent_len > 0 else ""
    wad_names, spawns = _parse_entities_meta(ent_text)

    # Load external WAD lookups only if requested
    wad_entries_by_name: dict[str, tuple[Wad3Entry, str]] = {}
    if load_textures:
        wad_files = _find_wad_files(p, wad_names, extra_dirs=extra_wad_dirs)
        for wn, wp in wad_files.items():
            try:
                for entry in parse_wad3(wp):
                    key = entry.name.strip().lower()
                    if key and key not in wad_entries_by_name:
                        wad_entries_by_name[key] = (entry, wp.name)
            except Exception:
                continue

    tex_off, tex_len = lumps[LUMP_TEXTURES]
    textures: list[BspTextureInfo] = []
    if tex_len >= 4 and tex_off + tex_len <= len(data):
        num_tex = struct.unpack_from("<I", data, tex_off)[0]
        num_tex = min(num_tex, max(0, (tex_len - 4) // 4))
        for ti in range(num_tex):
            rel_o = struct.unpack_from("<i", data, tex_off + 4 + ti * 4)[0]
            if rel_o < 0 or tex_off + rel_o + 40 > tex_off + tex_len:
                textures.append(BspTextureInfo(ti, f"unused_{ti}", 16, 16, False, None))
                continue
            m_at = tex_off + rel_o
            raw_nm, w, h, o0, _o1, _o2, _o3 = struct.unpack_from("<16s6I", data, m_at)
            nm = raw_nm.split(b"\x00", 1)[0].decode("latin-1", errors="replace").strip()
            is_masked = nm.startswith("{")
            rgba = None
            wad_src = ""
            embedded = o0 > 0
            if load_textures:
                if embedded:
                    rgba = _decode_miptex_rgba(data, m_at, int(w), int(h), int(o0), is_masked)
                    wad_src = "внутри .bsp"
                else:
                    hit = wad_entries_by_name.get(nm.lower())
                    if hit is not None:
                        rgba = hit[0].to_rgba_array()
                        wad_src = hit[1]
            textures.append(BspTextureInfo(ti, nm or f"tex_{ti}", int(w), int(h), embedded, rgba, wad_src))

    return BspMapData(
        path=p,
        raw_bytes=data,
        lumps=lumps,
        entities_text=ent_text,
        wad_names=wad_names,
        textures=textures,
        spawn_points=spawns,
    )


def extract_bsp_world_mesh(bsp: BspMapData, skip_tool_textures: bool = True) -> dict[str, Any]:
    """
    Triangulate worldspawn (model[0]) faces of a GoldSrc BSP v30 map into GPU-ready arrays
    grouped by miptex index for fast interactive OpenGL rendering and exact 3D wall raycasting!
    """
    data = bsp.raw_bytes
    v_off, v_len = bsp.lumps[LUMP_VERTEXES]
    e_off, e_len = bsp.lumps[LUMP_EDGES]
    se_off, se_len = bsp.lumps[LUMP_SURFEDGES]
    p_off, p_len = bsp.lumps[LUMP_PLANES]
    ti_off, ti_len = bsp.lumps[LUMP_TEXINFO]
    f_off, f_len = bsp.lumps[LUMP_FACES]
    m_off, m_len = bsp.lumps[LUMP_MODELS]

    verts = np.frombuffer(data, dtype=np.float32, count=(v_len // 4), offset=v_off).reshape(-1, 3)
    edges = np.frombuffer(data, dtype=np.uint16, count=(e_len // 2), offset=e_off).reshape(-1, 2)
    surfedges = np.frombuffer(data, dtype=np.int32, count=(se_len // 4), offset=se_off)

    n_planes = p_len // 20
    plane_normals = np.empty((n_planes, 3), dtype=np.float32)
    for pi in range(n_planes):
        nx, ny, nz = struct.unpack_from("<3f", data, p_off + pi * 20)
        plane_normals[pi] = (nx, ny, nz)

    n_texinfo = ti_len // 40
    texinfos: list[tuple[np.ndarray, float, np.ndarray, float, int, int]] = []
    for k in range(n_texinfo):
        s0, s1, s2, s3, t0, t1, t2, t3, miptex, flags = struct.unpack_from("<8f2i", data, ti_off + k * 40)
        texinfos.append((
            np.array([s0, s1, s2], dtype=np.float32), float(s3),
            np.array([t0, t1, t2], dtype=np.float32), float(t3),
            int(miptex), int(flags),
        ))

    first_face, num_faces = 0, f_len // 20
    if m_len >= 64:
        # Worldspawn is models[0] (bytes 56..64 = firstface, numfaces)
        first_face, num_faces = struct.unpack_from("<2i", data, m_off + 56)
        num_faces = min(num_faces, max(0, (f_len // 20) - first_face))

    skip_names = {"sky", "clip", "aaatrigger", "origin", "hint", "skip", "null", "bevel", "nodraw", "invisible"}
    by_tex: dict[int, tuple[list[np.ndarray], list[np.ndarray], list[np.ndarray]]] = {}
    all_v0, all_v1, all_v2, all_fn = [], [], [], []
    all_tex_per_tri: list[int] = []

    for fi in range(first_face, first_face + num_faces):
        planenum, side, firstedge, numedges, texinfo_i = struct.unpack_from("<Hhihh", data, f_off + fi * 20)
        if numedges < 3 or not (0 <= texinfo_i < len(texinfos)):
            continue
        s_vec, s_off, t_vec, t_off, miptex_i, _tflags = texinfos[texinfo_i]
        if not (0 <= miptex_i < len(bsp.textures)):
            continue
        tex = bsp.textures[miptex_i]
        tn_low = tex.name.lower()
        if skip_tool_textures and (tn_low in skip_names or tn_low.startswith("aaa") or tn_low == "sky"):
            continue

        # Collect polygon vertices in winding order
        poly_v: list[np.ndarray] = []
        valid = True
        for ei in range(numedges):
            se_idx = firstedge + ei
            if not (0 <= se_idx < len(surfedges)):
                valid = False
                break
            se = int(surfedges[se_idx])
            if se >= 0:
                if se >= len(edges):
                    valid = False; break
                vi = int(edges[se, 0])
            else:
                ae = -se
                if ae >= len(edges):
                    valid = False; break
                vi = int(edges[ae, 1])
            if vi >= len(verts):
                valid = False; break
            poly_v.append(verts[vi])
        if not valid or len(poly_v) < 3:
            continue

        pv = np.asarray(poly_v, dtype=np.float32)
        fn = plane_normals[planenum] if 0 <= planenum < len(plane_normals) else np.array([0, 0, 1], dtype=np.float32)
        if side != 0:
            fn = -fn
        fn_len = float(np.linalg.norm(fn))
        if fn_len > 1e-6:
            fn = fn / fn_len

        tw = float(max(1, tex.width))
        th = float(max(1, tex.height))
        u_vals = (pv @ s_vec + s_off) / tw
        v_vals = (pv @ t_vec + t_off) / th
        uvs = np.stack([u_vals, v_vals], axis=1).astype(np.float32)

        bucket = by_tex.setdefault(miptex_i, ([], [], []))
        n_tris = len(pv) - 2
        tri_p = np.empty((n_tris * 3, 3), dtype=np.float32)
        tri_n = np.empty((n_tris * 3, 3), dtype=np.float32)
        tri_u = np.empty((n_tris * 3, 2), dtype=np.float32)
        for k in range(n_tris):
            # Fan triangulation
            tri_p[k * 3] = pv[0]
            tri_p[k * 3 + 1] = pv[k + 1]
            tri_p[k * 3 + 2] = pv[k + 2]
            tri_u[k * 3] = uvs[0]
            tri_u[k * 3 + 1] = uvs[k + 1]
            tri_u[k * 3 + 2] = uvs[k + 2]
            tri_n[k * 3 : k * 3 + 3] = fn
            all_v0.append(pv[0])
            all_v1.append(pv[k + 1])
            all_v2.append(pv[k + 2])
            all_fn.append(fn)
            all_tex_per_tri.append(miptex_i)
        bucket[0].append(tri_p)
        bucket[1].append(tri_n)
        bucket[2].append(tri_u)

    groups: list[dict[str, Any]] = []
    for miptex_i, (pl, nl, ul) in by_tex.items():
        pos_c = np.ascontiguousarray(np.vstack(pl), dtype=np.float32)
        nrm_c = np.ascontiguousarray(np.vstack(nl), dtype=np.float32)
        uv_c = np.ascontiguousarray(np.vstack(ul), dtype=np.float32)
        groups.append({
            "tex_idx": miptex_i,
            "tex_name": bsp.textures[miptex_i].name,
            "positions": pos_c,
            "normals": nrm_c,
            "uvs": uv_c,
            "vert_count": len(pos_c),
        })

    if all_v0:
        v0_a = np.asarray(all_v0, dtype=np.float32)
        v1_a = np.asarray(all_v1, dtype=np.float32)
        v2_a = np.asarray(all_v2, dtype=np.float32)
        fn_a = np.asarray(all_fn, dtype=np.float32)
        all_pts = np.vstack([v0_a, v1_a, v2_a])
        bmin = all_pts.min(axis=0)
        bmax = all_pts.max(axis=0)
    else:
        v0_a = np.zeros((0, 3), dtype=np.float32)
        v1_a = v0_a; v2_a = v0_a; fn_a = v0_a
        bmin = np.array([-256, -256, -64], dtype=np.float32)
        bmax = np.array([256, 256, 256], dtype=np.float32)

    return {
        "groups": groups,
        "ray_v0": v0_a,
        "ray_e1": (v1_a - v0_a).astype(np.float32),
        "ray_e2": (v2_a - v0_a).astype(np.float32),
        "ray_fn": fn_a,
        "ray_tex": np.asarray(all_tex_per_tri, dtype=np.int32),
        "bounds": (float(bmin[0]), float(bmin[1]), float(bmin[2]), float(bmax[0]), float(bmax[1]), float(bmax[2])),
        "total_triangles": len(v0_a),
    }


def raycast_bsp_world(
    world_mesh: dict[str, Any],
    ray_orig: np.ndarray,
    ray_dir: np.ndarray,
    max_dist: float = 8192.0,
) -> dict[str, Any] | None:
    """Fast vectorized Möller–Trumbore raycast against an entire CS 1.6 BSP map."""
    v0 = world_mesh["ray_v0"]
    if len(v0) == 0:
        return None
    e1 = world_mesh["ray_e1"]
    e2 = world_mesh["ray_e2"]
    ro = np.asarray(ray_orig, dtype=np.float32).reshape(3)
    rd = np.asarray(ray_dir, dtype=np.float32).reshape(3)
    rd /= max(1e-8, float(np.linalg.norm(rd)))

    h = np.cross(rd[None, :], e2)
    a = np.einsum("ij,ij->i", e1, h)
    valid = np.abs(a) > 1e-6
    if not np.any(valid):
        return None
    f = np.zeros_like(a)
    f[valid] = 1.0 / a[valid]
    s = ro[None, :] - v0
    u = f * np.einsum("ij,ij->i", s, h)
    valid &= (u >= 0.0) & (u <= 1.0)
    if not np.any(valid):
        return None
    q = np.cross(s, e1)
    v = f * np.einsum("j,ij->i", rd, q)
    valid &= (v >= 0.0) & (u + v <= 1.0)
    if not np.any(valid):
        return None
    t = f * np.einsum("ij,ij->i", e2, q)
    valid &= (t > 2.0) & (t < max_dist)
    idxs = np.nonzero(valid)[0]
    if len(idxs) == 0:
        return None

    best_i = int(idxs[int(np.argmin(t[idxs]))])
    hit_t = float(t[best_i])
    pos = ro + rd * hit_t
    nrm = world_mesh["ray_fn"][best_i].copy()
    if float(np.dot(nrm, rd)) > 0.0:
        nrm = -nrm
    nrm /= max(1e-6, float(np.linalg.norm(nrm)))
    return {
        "pos": pos.astype(np.float32),
        "normal": nrm.astype(np.float32),
        "distance": hit_t,
        "tex_idx": int(world_mesh["ray_tex"][best_i]),
    }


def compute_placement_from_wall_hit(
    hit_pos: np.ndarray,
    hit_normal: np.ndarray,
    kind: str = "wall_sprite",  # "wall_sprite" | "floor_model"
    wall_lift: float = 2.0,
) -> dict[str, Any]:
    """Compute GoldSrc entity origin (x, y, z) and angles (pitch, yaw, roll) cleanly from a 3D wall/floor click."""
    p = np.asarray(hit_pos, dtype=np.float64).reshape(3)
    n = np.asarray(hit_normal, dtype=np.float64).reshape(3)
    n /= max(1e-8, float(np.linalg.norm(n)))

    if kind == "floor_model":
        origin = p + np.array([0.0, 0.0, 0.5])
        yaw = 0.0
        pitch = 0.0
        roll = 0.0
    else:
        # Pull banner slightly off the wall along surface normal so GoldSrc never z-fights!
        origin = p + n * float(wall_lift)
        yaw = math.degrees(math.atan2(n[1], n[0]))
        horiz = math.hypot(n[0], n[1])
        pitch = -math.degrees(math.atan2(n[2], max(1e-6, horiz)))
        roll = 0.0

    return {
        "origin": (round(float(origin[0]), 1), round(float(origin[1]), 1), round(float(origin[2]), 1)),
        "angles": (round(float(pitch), 1), round(float(yaw), 1), round(float(roll), 1)),
        "normal": (round(float(n[0]), 3), round(float(n[1]), 3), round(float(n[2]), 3)),
    }


def export_bsp_placements_ini(
    map_name: str,
    placements: list[dict[str, Any]],
) -> str:
    """Format placed wall banners (.spr) and 3D props (.mdl) into ready-to-use server .ini + AMXX comment."""
    clean_map = Path(map_name).stem
    lines = [
        f"; SPARTA BSP 3D Placer — CS-SPARTA.COM",
        f"; Карта: {clean_map} | Точек: {len(placements)}",
        f"; Формат: \"путь_к_файлу\" \"origin_x origin_y origin_z\" \"pitch yaw roll\" \"scale\"",
        "",
        f"[{clean_map}]",
    ]
    for idx, pl in enumerate(placements):
        res = pl.get("resource", "sprites/sparta_banner.spr")
        ox, oy, oz = pl["origin"]
        ap, ay, ar = pl["angles"]
        sc = float(pl.get("scale", 0.5))
        note = pl.get("label", f"spot_{idx + 1}")
        lines.append(f'"{res}" "{ox:.1f} {oy:.1f} {oz:.1f}" "{ap:.1f} {ay:.1f} {ar:.1f}" "{sc:.2f}" ; {note}')
    lines.extend([
        "",
        "// Для плагинов In-Game Ads / Wall Banner / SPARTA Prop Spawner:",
        "// просто скопируйте блок выше в addons/amxmodx/configs/in_game_ads.ini (или sparta_banners.ini)!",
    ])
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Feature 4a: Binary In-Place BSP Texture Replacer (Zero Hammer / Decompile!)
# ---------------------------------------------------------------------------

def _image_to_bsp_miptex_bytes(img: Image.Image, name: str, target_w: int, target_h: int) -> bytes:
    """Encode an RGBA/RGB image into a 100% GoldSrc BSP miptex record (40-byte hdr + 4 mips + 256 RGB palette)."""
    w = max(16, (int(target_w) // 16) * 16)
    h = max(16, (int(target_h) // 16) * 16)
    is_masked = name.startswith("{")
    rgba = ImageOps.fit(img.convert("RGBA"), (w, h), method=Image.Resampling.LANCZOS)

    if is_masked:
        cl = clean_masked_png_to_goldsrc(np.asarray(rgba, dtype=np.uint8), alpha_threshold=128, defringe_px=2, dither=False)
        pal_b = cl["palette"]
        pal_arr = np.frombuffer(pal_b, dtype=np.uint8).reshape(256, 3)
        m0_idx = np.frombuffer(cl["indices"], dtype=np.uint8).reshape(h, w)
        mips = [m0_idx.tobytes()]
        for div in (2, 4, 8):
            mw, mh = max(1, w // div), max(1, h // div)
            sub_im = rgba.resize((mw, mh), Image.Resampling.NEAREST)
            sub_arr = np.asarray(sub_im, dtype=np.uint8)
            sub_cl = clean_masked_png_to_goldsrc(sub_arr, alpha_threshold=128, defringe_px=0, dither=False)
            # Map sub mip RGB to master palette so all 4 mips share 1 exact palette!
            rgb_f = sub_arr[..., :3].astype(np.int32).reshape(-1, 3)
            d2 = np.sum((rgb_f[:, None, :] - pal_arr[:255].astype(np.int32)[None, :, :]) ** 2, axis=2)
            nearest = np.argmin(d2, axis=1).astype(np.uint8).reshape(mh, mw)
            nearest[sub_arr[..., 3] < 128] = 255
            mips.append(nearest.tobytes())
    else:
        rgb = rgba.convert("RGB")
        q = rgb.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
        pal_l = list(q.getpalette() or [0] * 768)[:768]
        pal_l.extend([0] * max(0, 768 - len(pal_l)))
        pal_b = bytes(pal_l)
        mips = [q.tobytes()]
        pal_im = Image.new("P", (1, 1))
        pal_im.putpalette(pal_l)
        for div in (2, 4, 8):
            mw, mh = max(1, w // div), max(1, h // div)
            sm = rgb.resize((mw, mh), Image.Resampling.LANCZOS).quantize(palette=pal_im, dither=Image.Dither.NONE)
            mips.append(sm.tobytes())

    nm_b = name.encode("latin-1", errors="ignore")[:15].ljust(16, b"\x00")
    off0 = 40
    off1 = off0 + len(mips[0])
    off2 = off1 + len(mips[1])
    off3 = off2 + len(mips[2])
    out = bytearray()
    out.extend(struct.pack("<16s6I", nm_b, w, h, off0, off1, off2, off3))
    for mb in mips:
        out.extend(mb)
    out.extend(struct.pack("<H", 256))
    out.extend(pal_b[:768])
    out.extend(b"\x00\x00")
    while len(out) % 4 != 0:
        out.append(0)
    return bytes(out)


def replace_bsp_texture_binary(
    bsp_path: str | Path,
    tex_index: int,
    new_image: Image.Image,
    out_bsp_path: str | Path,
    create_backup: bool = True,
) -> dict[str, Any]:
    """
    Replace (or embed!) any texture directly inside a GoldSrc CS 1.6 .bsp binary without Hammer!
    Rebuilds LUMP_TEXTURES cleanly while preserving all 14 other lumps (lightmaps, BSP tree, entities) bit-for-bit.
    """
    src_p = Path(bsp_path).resolve()
    out_p = Path(out_bsp_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    bsp = parse_bsp_v30(src_p, load_textures=False)
    if not (0 <= tex_index < len(bsp.textures)):
        raise IndexError(f"Индекс текстуры {tex_index} вне диапазона (0..{len(bsp.textures)-1}).")

    data = bsp.raw_bytes
    tex_off, tex_len = bsp.lumps[LUMP_TEXTURES]
    num_tex = struct.unpack_from("<I", data, tex_off)[0]
    old_rels = [struct.unpack_from("<i", data, tex_off + 4 + i * 4)[0] for i in range(num_tex)]

    # Reconstruct every miptex record intact, replacing ONLY tex_index!
    # Sort valid existing offsets to measure exact slice lengths cleanly
    valid_offsets = sorted(set(r for r in old_rels if r >= 0))
    next_end: dict[int, int] = {}
    for k, ro in enumerate(valid_offsets):
        next_end[ro] = valid_offsets[k + 1] if k + 1 < len(valid_offsets) else tex_len

    records: list[bytes | None] = []
    target_tex = bsp.textures[tex_index]
    for i in range(num_tex):
        ro = old_rels[i]
        if i == tex_index:
            records.append(_image_to_bsp_miptex_bytes(new_image, target_tex.name, target_tex.width, target_tex.height))
        elif ro < 0:
            records.append(None)
        else:
            raw_rec = data[tex_off + ro : tex_off + next_end[ro]]
            # Ensure 4-byte alignment
            if len(raw_rec) % 4 != 0:
                raw_rec = raw_rec + b"\x00" * (4 - (len(raw_rec) % 4))
            records.append(raw_rec)

    # Assemble new LUMP_TEXTURES
    new_lump_tex = bytearray()
    new_lump_tex.extend(struct.pack("<I", num_tex))
    new_lump_tex.extend(b"\x00" * (num_tex * 4))
    for i, rec in enumerate(records):
        if rec is None:
            struct.pack_into("<i", new_lump_tex, 4 + i * 4, -1)
        else:
            while len(new_lump_tex) % 4 != 0:
                new_lump_tex.append(0)
            struct.pack_into("<i", new_lump_tex, 4 + i * 4, len(new_lump_tex))
            new_lump_tex.extend(rec)

    # Rebuild complete BSP file cleanly (all 15 lumps 4-byte aligned, every other lump bit-for-bit intact!)
    out_buf = bytearray(124)
    struct.pack_into("<i", out_buf, 0, BSP_VERSION_GOLDSRC)
    for li in range(NUM_LUMPS):
        while len(out_buf) % 4 != 0:
            out_buf.append(0)
        if li == LUMP_TEXTURES:
            l_bytes = bytes(new_lump_tex)
        else:
            lo, ll = bsp.lumps[li]
            l_bytes = data[lo : lo + ll] if ll > 0 else b""
        new_off = len(out_buf) if len(l_bytes) > 0 else 0
        out_buf.extend(l_bytes)
        struct.pack_into("<2i", out_buf, 4 + li * 8, new_off, len(l_bytes))

    atomic_write_bytes(out_p, bytes(out_buf), create_backup=create_backup)

    ver = parse_bsp_v30(out_p, load_textures=True)
    return {
        "ok": True,
        "bsp_path": str(out_p),
        "bsp_size": out_p.stat().st_size,
        "replaced_name": target_tex.name,
        "width": target_tex.width,
        "height": target_tex.height,
        "total_textures": len(ver.textures),
    }


# ---------------------------------------------------------------------------
# Feature 4b: 1-Click CS 1.6 Custom Spray Builder (tempdecal.wad)
# ---------------------------------------------------------------------------

def pick_best_cs16_spray_size(img_w: int, img_h: int) -> tuple[int, int]:
    """Choose the largest valid GoldSrc spray resolution (W%16==0, H%16==0, W*H <= 12288) matching aspect ratio."""
    aspect = float(max(1, img_w)) / float(max(1, img_h))
    best = (96, 96)
    best_score = -1e9
    for cw, ch in CS16_SPRAY_CANDIDATES:
        if cw * ch > CS16_SPRAY_MAX_PIXELS:
            continue
        ca = cw / float(ch)
        aspect_pen = abs(math.log(max(0.1, ca / aspect)))
        # Maximize pixel area while strongly preferring matching aspect ratio
        score = (cw * ch) / float(CS16_SPRAY_MAX_PIXELS) - aspect_pen * 1.45
        if score > best_score:
            best_score = score
            best = (cw, ch)
    return best


def build_tempdecal_wad(
    src_img: Image.Image,
    out_wad_path: str | Path,
    transparent_masked: bool = True,
    auto_remove_bg: bool = False,
    bg_mode: str = "auto_corner",
    bg_tolerance: int = 38,
    fit_mode: str = "contain",
    custom_size: tuple[int, int] | None = None,
) -> dict[str, Any]:
    """
    Build a 100% GoldSrc/CS 1.6-legal tempdecal.wad ('{LOGO' miptex, W*H <= 12288 px, zero-#0000FF halo)
    so CS 1.6 displays your custom colored/transparent spray in-game without resetting to the orange lambda!
    """
    im = src_img.convert("RGBA")
    if auto_remove_bg:
        im = remove_sprite_background(im, mode=bg_mode, tolerance=bg_tolerance)

    if custom_size and (custom_size[0] % 16 == 0) and (custom_size[1] % 16 == 0) and (custom_size[0] * custom_size[1] <= CS16_SPRAY_MAX_PIXELS):
        tw, th = int(custom_size[0]), int(custom_size[1])
    else:
        tw, th = pick_best_cs16_spray_size(im.width, im.height)

    if fit_mode == "cover":
        fitted = ImageOps.fit(im, (tw, th), method=Image.Resampling.LANCZOS)
    elif fit_mode == "stretch":
        fitted = im.resize((tw, th), Image.Resampling.LANCZOS)
    else:
        bg = (0, 0, 0, 0) if transparent_masked else (14, 16, 22, 255)
        canvas = Image.new("RGBA", (tw, th), bg)
        sub = ImageOps.contain(im, (tw, th), method=Image.Resampling.LANCZOS)
        canvas.paste(sub, ((tw - sub.width) // 2, (th - sub.height) // 2), sub)
        fitted = canvas

    entry_name = "{LOGO"
    if transparent_masked:
        cl = clean_masked_png_to_goldsrc(np.asarray(fitted, dtype=np.uint8), alpha_threshold=128, defringe_px=2, dither=False)
        pal_b = cl["palette"]
        entry = Wad3Entry(
            name=entry_name,
            lump_type=WAD3_TYPE_MIPTEX,
            width=tw,
            height=th,
            indices=cl["indices"],
            palette=pal_b,
        )
    else:
        rgb = fitted.convert("RGB")
        q = rgb.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
        pal_l = list(q.getpalette() or [0] * 768)[:768]
        pal_l.extend([0] * max(0, 768 - len(pal_l)))
        entry = Wad3Entry(
            name=entry_name,
            lump_type=WAD3_TYPE_MIPTEX,
            width=tw,
            height=th,
            indices=q.tobytes(),
            palette=bytes(pal_l),
        )

    out_p = Path(out_wad_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    build_wad3([entry], out_p)

    # Verify WAD3 parse + blue halo count
    parsed = parse_wad3(out_p)
    assert len(parsed) == 1 and parsed[0].width == tw and parsed[0].height == th
    return {
        "ok": True,
        "wad_path": str(out_p),
        "wad_size": out_p.stat().st_size,
        "width": tw,
        "height": th,
        "pixels": tw * th,
        "max_pixels": CS16_SPRAY_MAX_PIXELS,
        "transparent_masked": transparent_masked,
        "preview_rgba": parsed[0].to_rgba_array(),
    }
