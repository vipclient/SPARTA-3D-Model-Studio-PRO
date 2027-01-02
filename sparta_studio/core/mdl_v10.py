"""Hardened, bounds-checked GoldSrc StudioMDL v10 (IDST) binary parser, animation decoder, and atomic patcher."""

from __future__ import annotations

import io
import math
import re
import struct
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from sparta_studio.app_info import (
    STUDIO_NF_ADDITIVE,
    STUDIO_NF_ALPHA,
    STUDIO_NF_CHROME,
    STUDIO_NF_FLATSHADE,
    STUDIO_NF_FULLBRIGHT,
    STUDIO_NF_MASKED,
    STUDIO_NF_NOMIPS,
    atomic_write_bytes,
)

# Safety caps preventing malicious/corrupt MDL files from exhausting RAM or hanging
_MAX_SAFE_BONES = 512
_MAX_SAFE_HITBOXES = 512
_MAX_SAFE_ATTACHMENTS = 128
_MAX_SAFE_TEXTURES = 512
_MAX_SAFE_BODYPARTS = 128
_MAX_SAFE_SUBMODELS = 256
_MAX_SAFE_MESHES = 512
_MAX_SAFE_SEQUENCES = 1024
_MAX_SAFE_SEQGROUPS = 128
_MAX_SAFE_TEX_DIM = 4096
_MAX_SAFE_FILE_BYTES = 128 * 1024 * 1024  # 128 MB hard safety cap


def _cstr(raw: bytes) -> str:
    idx = raw.find(b"\x00")
    if idx != -1:
        raw = raw[:idx]
    return raw.decode("cp1251", errors="replace").strip()


def decode_texture_flags(flags: int) -> list[str]:
    names = []
    if flags & STUDIO_NF_FLATSHADE:
        names.append("Flatshade")
    if flags & STUDIO_NF_CHROME:
        names.append("Chrome")
    if flags & STUDIO_NF_FULLBRIGHT:
        names.append("Fullbright")
    if flags & STUDIO_NF_NOMIPS:
        names.append("NoMips")
    if flags & STUDIO_NF_ALPHA:
        names.append("Alpha")
    if flags & STUDIO_NF_ADDITIVE:
        names.append("Additive")
    if flags & STUDIO_NF_MASKED:
        names.append("Masked")
    return names


@dataclass
class MdlTexture:
    index: int
    name: str
    flags: int
    width: int
    height: int
    data_offset: int
    header_offset: int
    source_is_t_mdl: bool
    indices: bytes
    palette: bytes

    @property
    def is_masked(self) -> bool:
        return bool(self.flags & STUDIO_NF_MASKED) or self.name.startswith("{")

    def to_rgba_array(self) -> np.ndarray:
        w, h = self.width, self.height
        pal = np.frombuffer(self.palette, dtype=np.uint8).reshape(256, 3)
        idx = np.frombuffer(self.indices, dtype=np.uint8).reshape(h, w)
        rgb = pal[idx]
        alpha = np.full((h, w, 1), 255, dtype=np.uint8)
        if self.is_masked:
            alpha[idx == 255] = 0
        return np.concatenate([rgb, alpha], axis=2)

    def to_pil_rgba(self) -> Image.Image:
        return Image.fromarray(self.to_rgba_array(), mode="RGBA")

    def to_pil_indexed(self) -> Image.Image:
        img = Image.frombytes("P", (self.width, self.height), self.indices)
        img.putpalette(list(self.palette))
        return img


@dataclass
class MdlBone:
    index: int
    name: str
    parent: int
    flags: int
    bonecontroller: list[int]
    value: list[float]
    scale: list[float]


@dataclass
class MdlHitbox:
    index: int
    bone: int
    group: int
    bbmin: list[float]
    bbmax: list[float]
    file_offset: int = 0


@dataclass
class MdlAttachment:
    index: int
    name: str
    att_type: int
    bone: int
    org: list[float]
    file_offset: int = 0


@dataclass
class MdlEvent:
    frame: int
    event: int
    ev_type: int
    options: str


@dataclass
class MdlMesh:
    skinref: int
    numtris: int
    positions: np.ndarray   # (N*3, 3) float32
    normals: np.ndarray     # (N*3, 3) float32
    uvs: np.ndarray         # (N*3, 2) float32
    vert_bones: np.ndarray  # (N*3,) uint16
    norm_bones: np.ndarray  # (N*3,) uint16


@dataclass
class MdlSubmodel:
    index: int
    name: str
    numverts: int
    numnorms: int
    numtris: int
    meshes: list[MdlMesh] = field(default_factory=list)


@dataclass
class MdlBodypart:
    index: int
    name: str
    base: int
    submodels: list[MdlSubmodel] = field(default_factory=list)


@dataclass
class MdlSequence:
    index: int
    label: str
    fps: float
    flags: int
    activity: int
    numframes: int
    numblends: int
    seqgroup: int
    animindex: int
    bbmin: list[float]
    bbmax: list[float]
    events: list[MdlEvent] = field(default_factory=list)
    # Decoded per-frame bone local transforms: (F, numbones, 6) float32
    frames: np.ndarray | None = None
    file_offset: int = 0


def _lazy_frames_get(self: MdlSequence) -> np.ndarray | None:
    value = self.__dict__.get("_frames")
    if callable(value):
        value = self.__dict__["_frames"] = value()
    return value


def _lazy_frames_set(self: MdlSequence, value: Any) -> None:
    self.__dict__["_frames"] = value


# A player model has 111 sequences and a session shows one or two of them: decode on first access
MdlSequence.frames = property(_lazy_frames_get, _lazy_frames_set)  # type: ignore[assignment]


@dataclass
class MdlModel:
    path: Path
    t_mdl_path: Path | None
    name: str
    version: int
    file_size: int
    flags: int
    eyeposition: list[float]
    min_bounds: list[float]
    max_bounds: list[float]
    bbmin: list[float]
    bbmax: list[float]
    bones: list[MdlBone]
    hitboxes: list[MdlHitbox]
    attachments: list[MdlAttachment]
    textures: list[MdlTexture]
    numskinref: int
    numskinfamilies: int
    skinfamilies: list[list[int]]
    bodyparts: list[MdlBodypart]
    sequences: list[MdlSequence]
    seqgroups: list[dict[str, Any]]
    raw_bytes: bytes
    raw_t_bytes: bytes | None = None
    parse_issues: list[str] = field(default_factory=list)

    def total_triangles(self) -> int:
        return sum(sm.numtris for bp in self.bodyparts for sm in bp.submodels)

    def total_vertices(self) -> int:
        return sum(sm.numverts for bp in self.bodyparts for sm in bp.submodels)

    def max_submodel_vertices(self) -> tuple[int, str]:
        best_v, best_name = 0, ""
        for bp in self.bodyparts:
            for sm in bp.submodels:
                if sm.numverts > best_v:
                    best_v, best_name = sm.numverts, sm.name
        return best_v, best_name

    def texture_memory_bytes(self) -> int:
        return sum(t.width * t.height + 768 for t in self.textures)

    def model_role(self) -> str:
        low = self.path.name.lower()
        if low.startswith("v_"):
            return "v_ (вид от 1-го лица)"
        if low.startswith("p_"):
            return "p_ (в руках игрока)"
        if low.startswith("w_"):
            return "w_ (на земле)"
        if low.startswith("shield"):
            return "Щит"
        if len(self.hitboxes) >= 15 and any("bip01" in b.name.lower() for b in self.bones):
            return "Модель игрока"
        return "Объект / модель"

    def resolve_texture_index(self, skinref: int, skin_family: int = 0) -> int:
        n_tex = len(self.textures)
        if n_tex == 0:
            return 0
        if self.skinfamilies:
            fam = self.skinfamilies[min(max(0, skin_family), len(self.skinfamilies) - 1)]
            if 0 <= skinref < len(fam):
                idx = int(fam[skinref])
                if 0 <= idx < n_tex:
                    return idx
        return skinref if 0 <= skinref < n_tex else 0

    # ------------------------------------------------------------------
    # Exact GoldSrc pev->body (Body Value) & Linked Bodypart Sync math
    # ------------------------------------------------------------------

    def effective_bodypart_base(self, bp_idx: int) -> int:
        """Return GoldSrc mstudiobodyparts_t.base (falls back to cumulative product only if <= 0)."""
        if not (0 <= bp_idx < len(self.bodyparts)):
            return 1
        raw_base = int(self.bodyparts[bp_idx].base)
        if raw_base >= 1:
            return raw_base
        prod = 1
        for k in range(bp_idx):
            prod *= max(1, len(self.bodyparts[k].submodels))
        return max(1, prod)

    def max_body_value(self) -> int:
        """Maximum non-wrapping GoldSrc Body Value (handles shared bases like Trim0/Trim1/Trim2 base=1)."""
        base_max_n: dict[int, int] = {}
        for i, bp in enumerate(self.bodyparts):
            n = len(bp.submodels)
            if n <= 1:
                continue
            base = self.effective_bodypart_base(i)
            if n > base_max_n.get(base, 0):
                base_max_n[base] = n
        return sum((n - 1) * base for base, n in base_max_n.items())

    def decode_body_value(self, body_value: int) -> list[int]:
        """Exact GoldSrc R_StudioSetupModel(): submodel = (body_value // bp.base) % nummodels."""
        bv = max(0, int(body_value))
        sel: list[int] = []
        for i, bp in enumerate(self.bodyparts):
            n = len(bp.submodels)
            if n <= 1:
                sel.append(0)
            else:
                base = self.effective_bodypart_base(i)
                sel.append((bv // base) % n)
        return sel

    def encode_body_selection(self, selected_body: list[int] | tuple[int, ...] | dict[Any, int]) -> int:
        """Encode per-bodypart submodel indices into canonical GoldSrc Body Value (pev_body)."""
        bv = 0
        seen_bases: set[int] = set()
        for i, bp in enumerate(self.bodyparts):
            n = len(bp.submodels)
            if n <= 1:
                continue
            base = self.effective_bodypart_base(i)
            if base in seen_bases:
                continue
            seen_bases.add(base)
            if isinstance(selected_body, dict):
                sm = int(selected_body.get(i, selected_body.get(str(i), selected_body.get(bp.name, 0))))
            elif isinstance(selected_body, (list, tuple)) and i < len(selected_body):
                sm = int(selected_body[i])
            else:
                sm = 0
            sm = max(0, min(sm, n - 1))
            bv += sm * base
        return bv

    def find_linked_bodypart_groups(self) -> list[dict[str, Any]]:
        """Detect linked multi-part bodygroups:
        1) Shared GoldSrc base (e.g. Trim0/Trim1/Trim2 all having base=1 -> natively synced by pev_body).
        2) Matching numbered prefix + equal submodel count (e.g. Trim0/Trim1/Trim2 with separate bases).
        """
        n_bp = len(self.bodyparts)
        parent = list(range(n_bp))
        reasons: dict[int, set[str]] = {}

        def _find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def _union(a: int, b: int, why: str) -> None:
            ra, rb = _find(a), _find(b)
            if ra != rb:
                if ra > rb:
                    ra, rb = rb, ra
                parent[rb] = ra
            r = _find(a)
            reasons.setdefault(r, set()).add(why)

        # 1) Shared base among bodyparts with >1 submodels
        by_base: dict[int, list[int]] = {}
        for i, bp in enumerate(self.bodyparts):
            if len(bp.submodels) > 1:
                by_base.setdefault(self.effective_bodypart_base(i), []).append(i)
        for idxs in by_base.values():
            if len(idxs) >= 2:
                for k in idxs[1:]:
                    _union(idxs[0], k, "shared_base")

        # 2) Numbered name prefix + equal submodel count (e.g. Trim0, Trim1, Trim2)
        by_prefix: dict[tuple[str, int], list[int]] = {}
        for i, bp in enumerate(self.bodyparts):
            n = len(bp.submodels)
            if n <= 1:
                continue
            m = re.match(r"^(.+?)[_\-\s]*(\d+)$", bp.name.strip())
            if m:
                stem = m.group(1).strip().lower()
                if stem:
                    by_prefix.setdefault((stem, n), []).append(i)
        for idxs in by_prefix.values():
            if len(idxs) >= 2:
                for k in idxs[1:]:
                    _union(idxs[0], k, "name_prefix")

        comps: dict[int, list[int]] = {}
        for i in range(n_bp):
            if len(self.bodyparts[i].submodels) > 1:
                comps.setdefault(_find(i), []).append(i)

        groups: list[dict[str, Any]] = []
        for root, idxs in sorted(comps.items()):
            if len(idxs) < 2:
                continue
            idxs.sort()
            rset = set()
            for x in idxs:
                rset.update(reasons.get(x, ()))
            rset.update(reasons.get(root, ()))
            bases = [self.effective_bodypart_base(x) for x in idxs]
            names = [self.bodyparts[x].name for x in idxs]
            shared_all = len(set(bases)) == 1
            groups.append({
                "indices": idxs,
                "names": names,
                "bases": bases,
                "nummodels": max(len(self.bodyparts[x].submodels) for x in idxs),
                "shared_base": shared_all,
                "reasons": sorted(rset) if rset else ["shared_base"],
            })
        return groups

    def linked_siblings(self, bp_idx: int) -> tuple[list[int], bool]:
        """Return (sorted list of linked bodypart indices containing bp_idx, all_share_base)."""
        for g in self.find_linked_bodypart_groups():
            if bp_idx in g["indices"]:
                return list(g["indices"]), bool(g["shared_base"])
        return [bp_idx], True

    def set_bodygroup_value(
        self,
        current_body_value: int,
        bp_idx: int,
        sm_idx: int,
        *,
        sync_linked: bool = True,
    ) -> tuple[int, list[int]]:
        """Exact GoldSrc CBaseAnimating::SetBodygroup() with optional linked-part sync.

        Returns `(new_body_value, decoded_selected_body)`.
        """
        bv = max(0, int(current_body_value))
        if not (0 <= bp_idx < len(self.bodyparts)):
            return bv, self.decode_body_value(bv)

        targets = [bp_idx]
        if sync_linked:
            sibs, _ = self.linked_siblings(bp_idx)
            targets = sibs

        updated_bases: set[int] = set()
        for t_idx in targets:
            bp = self.bodyparts[t_idx]
            n = len(bp.submodels)
            if n <= 1:
                continue
            base = self.effective_bodypart_base(t_idx)
            if base in updated_bases:
                continue
            updated_bases.add(base)
            clamped = max(0, min(int(sm_idx), n - 1))
            cur = (bv // base) % n
            bv = bv - (cur * base) + (clamped * base)

        bv = max(0, bv)
        return bv, self.decode_body_value(bv)

    def enumerate_body_variants(self, max_items: int = 32) -> list[dict[str, Any]]:
        """Return clean list of representative Body Values (synced variants first for linked multi-part models)."""
        max_bv = self.max_body_value()
        candidate_bvs: list[int] = []
        groups = self.find_linked_bodypart_groups()
        # If there is a linked non-shared group (e.g. Trim0/1/2 with base 1,3,9), put synced variants first
        for g in groups:
            if not g["shared_base"]:
                for k in range(int(g["nummodels"])):
                    bv, _ = self.set_bodygroup_value(0, g["indices"][0], k, sync_linked=True)
                    if bv not in candidate_bvs:
                        candidate_bvs.append(bv)
        if max_bv <= max_items - 1:
            for bv in range(max_bv + 1):
                if bv not in candidate_bvs:
                    candidate_bvs.append(bv)
        else:
            if 0 not in candidate_bvs:
                candidate_bvs.insert(0, 0)
            for bv in range(1, max_bv + 1):
                if len(candidate_bvs) >= max_items:
                    break
                if bv not in candidate_bvs:
                    candidate_bvs.append(bv)

        out: list[dict[str, Any]] = []
        for bv in candidate_bvs[:max_items]:
            sel = self.decode_body_value(bv)
            parts = []
            tris = 0
            for bp, sm_i in zip(self.bodyparts, sel):
                if bp.submodels:
                    sm = bp.submodels[sm_i]
                    tris += sm.numtris
                    parts.append({"bodypart": bp.name, "submodel_index": sm_i, "submodel_name": sm.name})
            out.append({"body_value": bv, "active_triangles": tris, "parts": parts})
        return out


def _decode_anim_value(data: bytes, base_offset: int, frame: int) -> int:
    k = frame
    off = base_offset
    limit = len(data)
    guard = 0
    while 0 <= off and off + 2 <= limit and guard < 4096:
        guard += 1
        valid = data[off]
        total = data[off + 1]
        if total == 0:
            return 0
        if k < total:
            idx = k if k < valid else (valid - 1)
            if idx < 0:
                return 0
            val_off = off + 2 + idx * 2
            if val_off + 2 > limit:
                return 0
            return struct.unpack_from("<h", data, val_off)[0]
        k -= total
        off += (valid + 1) * 2
    return 0


def _decode_sequence_frames(
    anim_blob: bytes,
    animindex: int,
    numframes: int,
    bones: list[MdlBone],
    max_decoded_frames: int = 240,
) -> np.ndarray:
    numbones = len(bones)
    if numbones <= 0:
        return np.zeros((1, 1, 6), dtype=np.float32)

    default_pose = np.array([b.value for b in bones], dtype=np.float32)  # (B, 6)
    if numframes <= 0 or animindex <= 0 or animindex >= len(anim_blob):
        return default_pose[None, :, :]

    if max_decoded_frames <= 1:
        frame_indices = [0]
    elif numframes <= max_decoded_frames:
        frame_indices = list(range(numframes))
    else:
        step = (numframes - 1) / float(max_decoded_frames - 1)
        frame_indices = [min(numframes - 1, int(round(i * step))) for i in range(max_decoded_frames)]

    blob_len = len(anim_blob)
    bone_offs: list[tuple[int, tuple[int, ...]]] = []
    for b_idx in range(numbones):
        s_off = animindex + b_idx * 12
        if s_off < 0 or s_off + 12 > blob_len:
            bone_offs.append((s_off, (0, 0, 0, 0, 0, 0)))
        else:
            bone_offs.append((s_off, struct.unpack_from("<6H", anim_blob, s_off)))

    out = np.repeat(default_pose[None, :, :], len(frame_indices), axis=0)
    scales = np.array([b.scale for b in bones], dtype=np.float32)

    for fi, f in enumerate(frame_indices):
        for b_idx in range(numbones):
            s_off, offs = bone_offs[b_idx]
            for j in range(6):
                rel = offs[j]
                if rel != 0:
                    delta = _decode_anim_value(anim_blob, s_off + rel, f)
                    out[fi, b_idx, j] = default_pose[b_idx, j] + delta * scales[b_idx, j]
    return out


def parse_mdl(path: str | Path, decode_animations: bool = True) -> MdlModel:
    """Safely parse any GoldSrc v10 (.mdl) file with strict bounds checking against corruption."""
    mdl_path = Path(path).resolve()
    if not mdl_path.is_file():
        raise FileNotFoundError(f"Файл не найден: {mdl_path}")

    fsize = mdl_path.stat().st_size
    if fsize < 244:
        raise ValueError(f"Файл слишком мал ({fsize} байт < 244 байт заголовка studiohdr_t).")
    if fsize > _MAX_SAFE_FILE_BYTES:
        raise ValueError(f"Файл превышает безопасный предел {_MAX_SAFE_FILE_BYTES // (1024 * 1024)} МБ.")

    data = mdl_path.read_bytes()
    n_data = len(data)
    issues: list[str] = []

    ident, version, raw_name, hdr_length = struct.unpack_from("<4si64si", data, 0)
    if ident == b"IDSQ":
        raise ValueError("Это внешний файл группы анимаций (IDSQ, *01.mdl), а не основная модель (IDST).")
    if ident != b"IDST":
        raise ValueError(f"Неверная сигнатура '{ident.decode('latin-1', errors='replace')}' (требуется 'IDST').")
    if version != 10:
        if 44 <= version <= 53:
            raise ValueError(f"Обнаружен Source Engine MDL v{version} (CS:S/CS:GO). Для CS 1.6 нужен GoldSrc v10.")
        raise ValueError(f"Неподдерживаемая версия MDL: {version} (требуется GoldSrc v10).")

    if hdr_length != n_data:
        issues.append(f"Поле length в заголовке ({hdr_length}) не совпадает с размером файла ({n_data}).")

    eyepos = [float(v) if math.isfinite(v) else 0.0 for v in struct.unpack_from("<3f", data, 76)]
    min_b = [float(v) if math.isfinite(v) else 0.0 for v in struct.unpack_from("<3f", data, 88)]
    max_b = [float(v) if math.isfinite(v) else 0.0 for v in struct.unpack_from("<3f", data, 100)]
    bbmin = [float(v) if math.isfinite(v) else 0.0 for v in struct.unpack_from("<3f", data, 112)]
    bbmax = [float(v) if math.isfinite(v) else 0.0 for v in struct.unpack_from("<3f", data, 124)]
    flags = struct.unpack_from("<i", data, 136)[0]

    (
        numbones, boneindex,
        _numctrl, _ctrlindex,
        numhitboxes, hitboxindex,
        numseq, seqindex,
        numseqgroups, seqgroupindex,
        numtextures, textureindex, _texturedataindex,
        numskinref, numskinfamilies, skinindex,
        numbodyparts, bodypartindex,
        numattachments, attachmentindex,
    ) = struct.unpack_from("<20i", data, 140)

    # Check external *T.mdl textures (GoldSrc checks numtextures == 0 or textureindex == 0)
    tex_blob = data
    t_mdl_path: Path | None = None
    raw_t_bytes: bytes | None = None
    tex_source_is_t = False
    if numtextures == 0 or textureindex <= 0:
        for suffix_char in ("T", "t", "_T", "_t"):
            cand = mdl_path.with_name(mdl_path.stem + suffix_char + mdl_path.suffix)
            if cand.is_file() and 244 <= cand.stat().st_size <= _MAX_SAFE_FILE_BYTES:
                raw_t = cand.read_bytes()
                if raw_t[:4] == b"IDST" and struct.unpack_from("<i", raw_t, 4)[0] == 10:
                    (numtextures, textureindex, _td, numskinref, numskinfamilies, skinindex) = struct.unpack_from(
                        "<6i", raw_t, 180
                    )
                    tex_blob = raw_t
                    raw_t_bytes = raw_t
                    t_mdl_path = cand
                    tex_source_is_t = True
                    break
        if t_mdl_path is None:
            issues.append("Модель не содержит встроенных текстур, а внешний файл *T.mdl не найден рядом.")

    # Bones (capped & bounds-checked)
    bones: list[MdlBone] = []
    if numbones < 0 or numbones > _MAX_SAFE_BONES:
        issues.append(f"Некорректное количество костей: {numbones}.")
        numbones = max(0, min(numbones, _MAX_SAFE_BONES))
    for i in range(numbones):
        off = boneindex + i * 112
        if off < 0 or off + 112 > n_data:
            issues.append(f"Выход за границы файла при чтении кости #{i}.")
            break
        b_name = _cstr(data[off : off + 32]) or f"bone_{i}"
        parent, b_flags = struct.unpack_from("<2i", data, off + 32)
        b_ctrl = list(struct.unpack_from("<6i", data, off + 40))
        b_val = [float(v) if math.isfinite(v) else 0.0 for v in struct.unpack_from("<6f", data, off + 64)]
        b_scale = [float(v) if math.isfinite(v) else 0.0 for v in struct.unpack_from("<6f", data, off + 88)]
        bones.append(MdlBone(i, b_name, parent, b_flags, b_ctrl, b_val, b_scale))

    # Hitboxes
    hitboxes: list[MdlHitbox] = []
    if numhitboxes < 0 or numhitboxes > _MAX_SAFE_HITBOXES:
        issues.append(f"Некорректное число хитбоксов: {numhitboxes}.")
        numhitboxes = max(0, min(numhitboxes, _MAX_SAFE_HITBOXES))
    for i in range(numhitboxes):
        off = hitboxindex + i * 32
        if off < 0 or off + 32 > n_data:
            issues.append(f"Выход за границы файла при чтении хитбокса #{i}.")
            break
        h_bone, h_group = struct.unpack_from("<2i", data, off)
        h_min = [float(v) if math.isfinite(v) else 0.0 for v in struct.unpack_from("<3f", data, off + 8)]
        h_max = [float(v) if math.isfinite(v) else 0.0 for v in struct.unpack_from("<3f", data, off + 20)]
        hitboxes.append(MdlHitbox(i, h_bone, h_group, h_min, h_max, file_offset=off))

    # Attachments
    attachments: list[MdlAttachment] = []
    if numattachments < 0 or numattachments > _MAX_SAFE_ATTACHMENTS:
        issues.append(f"Некорректное число attachments: {numattachments}.")
        numattachments = max(0, min(numattachments, _MAX_SAFE_ATTACHMENTS))
    for i in range(numattachments):
        off = attachmentindex + i * 88
        if off < 0 or off + 88 > n_data:
            issues.append(f"Выход за границы файла при чтении attachment #{i}.")
            break
        a_name = _cstr(data[off : off + 32]) or f"att_{i}"
        a_type, a_bone = struct.unpack_from("<2i", data, off + 32)
        a_org = [float(v) if math.isfinite(v) else 0.0 for v in struct.unpack_from("<3f", data, off + 40)]
        attachments.append(MdlAttachment(i, a_name, a_type, a_bone, a_org, file_offset=off))

    # Textures
    textures: list[MdlTexture] = []
    n_tex_blob = len(tex_blob)
    if numtextures < 0 or numtextures > _MAX_SAFE_TEXTURES:
        issues.append(f"Некорректное число текстур: {numtextures}.")
        numtextures = max(0, min(numtextures, _MAX_SAFE_TEXTURES))
    for i in range(numtextures):
        off = textureindex + i * 80
        if off < 0 or off + 80 > n_tex_blob:
            issues.append(f"Выход за границы при чтении заголовка текстуры #{i}.")
            break
        t_name = _cstr(tex_blob[off : off + 64]) or f"tex_{i}.bmp"
        t_flags, t_w, t_h, t_idx = struct.unpack_from("<4i", tex_blob, off + 64)
        if not (1 <= t_w <= _MAX_SAFE_TEX_DIM and 1 <= t_h <= _MAX_SAFE_TEX_DIM):
            issues.append(f"Повреждённые размеры текстуры '{t_name}': {t_w}x{t_h}.")
            t_w, t_h = 8, 8
            indices = bytes(64)
            palette = bytes(768)
        else:
            pix_size = t_w * t_h
            if t_idx < 0 or t_idx + pix_size + 768 > n_tex_blob:
                issues.append(f"Данные пикселей/палитры текстуры '{t_name}' выходят за пределы файла.")
                indices = bytes(pix_size)
                palette = bytes(768)
            else:
                indices = tex_blob[t_idx : t_idx + pix_size]
                palette = tex_blob[t_idx + pix_size : t_idx + pix_size + 768]
        textures.append(
            MdlTexture(
                index=i, name=t_name, flags=t_flags, width=t_w, height=t_h,
                data_offset=t_idx, header_offset=off, source_is_t_mdl=tex_source_is_t,
                indices=indices, palette=palette,
            )
        )

    # Skin families
    skinfamilies: list[list[int]] = []
    if 0 < numskinfamilies <= 256 and 0 < numskinref <= 512 and skinindex > 0:
        for fam in range(numskinfamilies):
            row_off = skinindex + fam * numskinref * 2
            if row_off < 0 or row_off + numskinref * 2 > n_tex_blob:
                issues.append(f"Таблица SkinFamily #{fam} обрезана.")
                break
            skinfamilies.append(list(struct.unpack_from(f"<{numskinref}H", tex_blob, row_off)))
    if not skinfamilies and textures:
        skinfamilies = [list(range(len(textures)))]
        numskinref = len(textures)
        numskinfamilies = 1

    # Bodyparts -> Submodels -> Meshes
    bodyparts: list[MdlBodypart] = []
    if numbodyparts < 0 or numbodyparts > _MAX_SAFE_BODYPARTS:
        issues.append(f"Некорректное число bodyparts: {numbodyparts}.")
        numbodyparts = max(0, min(numbodyparts, _MAX_SAFE_BODYPARTS))

    for bp_i in range(numbodyparts):
        bp_off = bodypartindex + bp_i * 76
        if bp_off < 0 or bp_off + 76 > n_data:
            issues.append(f"Bodypart #{bp_i} выходит за границы файла.")
            break
        bp_name = _cstr(data[bp_off : bp_off + 64]) or f"bodypart_{bp_i}"
        bp_nummodels, bp_base, bp_modelindex = struct.unpack_from("<3i", data, bp_off + 64)
        if bp_nummodels < 0 or bp_nummodels > _MAX_SAFE_SUBMODELS:
            issues.append(f"Bodypart '{bp_name}' имеет некорректное число сабмоделей: {bp_nummodels}.")
            bp_nummodels = max(0, min(bp_nummodels, _MAX_SAFE_SUBMODELS))

        submodels: list[MdlSubmodel] = []
        for sm_i in range(bp_nummodels):
            sm_off = bp_modelindex + sm_i * 112
            if sm_off < 0 or sm_off + 112 > n_data:
                issues.append(f"Сабмодель #{sm_i} в '{bp_name}' выходит за границы файла.")
                break
            sm_name = _cstr(data[sm_off : sm_off + 64]) or f"submodel_{sm_i}"
            (
                _sm_type, _sm_radius,
                sm_nummesh, sm_meshindex,
                sm_numverts, sm_vertinfoindex, sm_vertindex,
                sm_numnorms, sm_norminfoindex, sm_normindex,
                _sm_numgroups, _sm_groupindex,
            ) = struct.unpack_from("<if10i", data, sm_off + 64)

            if sm_numverts < 0 or sm_numverts > 65535 or sm_numnorms < 0 or sm_numnorms > 65535:
                issues.append(f"Некорректные счётчики вершин/нормалей в '{sm_name}'.")
                continue

            if sm_numverts > 0 and sm_vertindex >= 0 and sm_vertindex + sm_numverts * 12 <= n_data:
                verts = np.frombuffer(data, dtype="<f4", count=sm_numverts * 3, offset=sm_vertindex).reshape(-1, 3)
                if not np.all(np.isfinite(verts)):
                    verts = np.nan_to_num(verts, nan=0.0, posinf=0.0, neginf=0.0)
                    issues.append(f"В сабмодели '{sm_name}' обнаружены NaN/Inf вершины — очищены.")
            else:
                verts = np.zeros((max(1, sm_numverts), 3), dtype=np.float32)

            if sm_numverts > 0 and sm_vertinfoindex >= 0 and sm_vertinfoindex + sm_numverts <= n_data:
                vbones = np.frombuffer(data, dtype=np.uint8, count=sm_numverts, offset=sm_vertinfoindex)
            else:
                vbones = np.zeros((max(1, sm_numverts),), dtype=np.uint8)

            if sm_numnorms > 0 and sm_normindex >= 0 and sm_normindex + sm_numnorms * 12 <= n_data:
                norms = np.frombuffer(data, dtype="<f4", count=sm_numnorms * 3, offset=sm_normindex).reshape(-1, 3)
                if not np.all(np.isfinite(norms)):
                    norms = np.nan_to_num(norms, nan=0.0, posinf=0.0, neginf=0.0)
            else:
                norms = np.tile(np.array([[0.0, 0.0, 1.0]], dtype=np.float32), (max(1, sm_numnorms), 1))

            if sm_numnorms > 0 and sm_norminfoindex >= 0 and sm_norminfoindex + sm_numnorms <= n_data:
                nbones = np.frombuffer(data, dtype=np.uint8, count=sm_numnorms, offset=sm_norminfoindex)
            else:
                nbones = np.zeros((max(1, sm_numnorms),), dtype=np.uint8)

            meshes: list[MdlMesh] = []
            sm_tris_total = 0
            safe_nummesh = max(0, min(sm_nummesh, _MAX_SAFE_MESHES))
            n_verts_len = len(verts)
            n_norms_len = len(norms)

            for m_i in range(safe_nummesh):
                m_off = sm_meshindex + m_i * 20
                if m_off < 0 or m_off + 20 > n_data:
                    issues.append(f"Меш #{m_i} в '{sm_name}' выходит за границы.")
                    break
                _m_numtris, m_triindex, m_skinref, _m_nn, _m_ni = struct.unpack_from("<5i", data, m_off)
                tex_w, tex_h = 256.0, 256.0
                t_id = skinfamilies[0][m_skinref] if (skinfamilies and 0 <= m_skinref < len(skinfamilies[0])) else m_skinref
                if 0 <= t_id < len(textures):
                    tex_w = float(max(1, textures[t_id].width))
                    tex_h = float(max(1, textures[t_id].height))

                tri_vi: list[int] = []
                tri_ni: list[int] = []
                tri_s: list[int] = []
                tri_t: list[int] = []

                cur = m_triindex
                guard_cmds = 0
                while 0 <= cur and cur + 2 <= n_data and guard_cmds < 200000:
                    guard_cmds += 1
                    cmd = struct.unpack_from("<h", data, cur)[0]
                    cur += 2
                    if cmd == 0:
                        break
                    is_fan = cmd < 0
                    count = -cmd if is_fan else cmd
                    if cur + count * 8 > n_data:
                        issues.append(f"Повреждённый поток tristrip/trifan в '{sm_name}' меш #{m_i}.")
                        break
                    if count < 3:
                        # Skip degenerate 1- or 2-vertex commands just like GoldSrc studio_render.cpp
                        cur += count * 8
                        continue
                    # Unpack vertindex & normindex as uint16 so HD models >32767 verts never wrap negative
                    pts = [
                        struct.unpack_from("<HHhh", data, cur + k * 8)
                        for k in range(count)
                    ]
                    cur += count * 8
                    if is_fan:
                        for k in range(1, count - 1):
                            for vi, ni, s, t in (pts[0], pts[k + 1], pts[k]):
                                tri_vi.append(vi); tri_ni.append(ni); tri_s.append(s); tri_t.append(t)
                    else:
                        for k in range(count - 2):
                            trip = (pts[k], pts[k + 2], pts[k + 1]) if (k % 2 == 0) else (pts[k], pts[k + 1], pts[k + 2])
                            for vi, ni, s, t in trip:
                                tri_vi.append(vi); tri_ni.append(ni); tri_s.append(s); tri_t.append(t)

                n_corners = len(tri_vi)
                tri_count = n_corners // 3
                if tri_count > 0:
                    vi_arr = np.clip(np.asarray(tri_vi, dtype=np.int32), 0, n_verts_len - 1)
                    ni_arr = np.clip(np.asarray(tri_ni, dtype=np.int32), 0, n_norms_len - 1)
                    pos_arr = np.ascontiguousarray(verts[vi_arr], dtype=np.float32)
                    norm_arr = np.ascontiguousarray(norms[ni_arr], dtype=np.float32)
                    uv_arr = np.stack([
                        np.asarray(tri_s, dtype=np.float32) / tex_w,
                        np.asarray(tri_t, dtype=np.float32) / tex_h,
                    ], axis=1)
                    vb_arr = np.ascontiguousarray(vbones[vi_arr], dtype=np.uint16)
                    nb_arr = np.ascontiguousarray(nbones[ni_arr], dtype=np.uint16)
                else:
                    pos_arr = np.zeros((0, 3), dtype=np.float32)
                    norm_arr = np.zeros((0, 3), dtype=np.float32)
                    uv_arr = np.zeros((0, 2), dtype=np.float32)
                    vb_arr = np.zeros((0,), dtype=np.uint16)
                    nb_arr = np.zeros((0,), dtype=np.uint16)

                sm_tris_total += tri_count
                meshes.append(MdlMesh(m_skinref, tri_count, pos_arr, norm_arr, uv_arr, vb_arr, nb_arr))

            submodels.append(MdlSubmodel(sm_i, sm_name, sm_numverts, sm_numnorms, sm_tris_total, meshes))
        bodyparts.append(MdlBodypart(bp_i, bp_name, bp_base, submodels))

    # Sequence groups
    seqgroups: list[dict[str, Any]] = []
    seqgroup_blobs: list[bytes | None] = []
    safe_sg = max(0, min(numseqgroups, _MAX_SAFE_SEQGROUPS))
    for sg_i in range(safe_sg):
        sg_off = seqgroupindex + sg_i * 104
        if sg_off < 0 or sg_off + 104 > n_data:
            break
        sg_label = _cstr(data[sg_off : sg_off + 32])
        sg_name = _cstr(data[sg_off + 32 : sg_off + 96])
        found_ext = sg_i == 0
        blob: bytes | None = data if sg_i == 0 else None
        if sg_i > 0:
            ext_p = mdl_path.with_name(f"{mdl_path.stem}{sg_i:02d}{mdl_path.suffix}")
            if not ext_p.is_file() and sg_name:
                ext_p = mdl_path.parent / Path(sg_name).name
            if ext_p.is_file() and ext_p.stat().st_size <= _MAX_SAFE_FILE_BYTES:
                blob = ext_p.read_bytes()
                found_ext = True
            else:
                issues.append(f"Отсутствует внешний файл группы анимаций #{sg_i}: {ext_p.name}")
        seqgroups.append({"index": sg_i, "label": sg_label, "name": sg_name, "found": found_ext})
        seqgroup_blobs.append(blob)

    # Sequences (verified exact studio.h offsets: bbmin=96, bbmax=108, numblends=120, animindex=124, seqgroup=156)
    sequences: list[MdlSequence] = []
    safe_seq = max(0, min(numseq, _MAX_SAFE_SEQUENCES))
    for s_i in range(safe_seq):
        s_off = seqindex + s_i * 176
        if s_off < 0 or s_off + 176 > n_data:
            issues.append(f"Sequence #{s_i} выходит за границы файла.")
            break
        s_label = _cstr(data[s_off : s_off + 32]) or f"seq_{s_i}"
        s_fps = struct.unpack_from("<f", data, s_off + 32)[0]
        s_flags, s_act, _s_actw, s_nev, s_evidx, s_numframes = struct.unpack_from("<6i", data, s_off + 36)
        s_bbmin = [float(v) if math.isfinite(v) else 0.0 for v in struct.unpack_from("<3f", data, s_off + 96)]
        s_bbmax = [float(v) if math.isfinite(v) else 0.0 for v in struct.unpack_from("<3f", data, s_off + 108)]
        s_numblends, s_animindex = struct.unpack_from("<2i", data, s_off + 120)
        s_seqgroup = struct.unpack_from("<i", data, s_off + 156)[0]

        events: list[MdlEvent] = []
        if 0 < s_nev <= 128 and s_evidx > 0:
            for ev_i in range(s_nev):
                ev_off = s_evidx + ev_i * 76
                if ev_off + 76 <= n_data:
                    ev_f, ev_id, ev_t = struct.unpack_from("<3i", data, ev_off)
                    ev_opt = _cstr(data[ev_off + 12 : ev_off + 76])
                    events.append(MdlEvent(ev_f, ev_id, ev_t, ev_opt))

        safe_nf = max(1, min(int(s_numframes), 10000))
        frames_arr = None
        if decode_animations:
            blob = seqgroup_blobs[s_seqgroup] if 0 <= s_seqgroup < len(seqgroup_blobs) else (data if s_seqgroup == 0 else None)
            if blob is not None:
                frames_arr = partial(_decode_sequence_frames, blob, s_animindex, safe_nf, bones)
            elif bones:
                frames_arr = np.array([b.value for b in bones], dtype=np.float32)[None, :, :]

        sequences.append(
            MdlSequence(
                index=s_i,
                label=s_label,
                fps=round(s_fps if math.isfinite(s_fps) and 0 < s_fps <= 500 else 30.0, 2),
                flags=s_flags,
                activity=s_act,
                numframes=max(1, min(s_numframes, 10000)),
                numblends=max(1, s_numblends),
                seqgroup=s_seqgroup,
                animindex=s_animindex,
                bbmin=s_bbmin,
                bbmax=s_bbmax,
                events=events,
                frames=frames_arr,
                file_offset=s_off,
            )
        )

    return MdlModel(
        path=mdl_path,
        t_mdl_path=t_mdl_path,
        name=_cstr(raw_name) or mdl_path.name,
        version=version,
        file_size=n_data,
        flags=flags,
        eyeposition=eyepos,
        min_bounds=min_b,
        max_bounds=max_b,
        bbmin=bbmin,
        bbmax=bbmax,
        bones=bones,
        hitboxes=hitboxes,
        attachments=attachments,
        textures=textures,
        numskinref=numskinref,
        numskinfamilies=numskinfamilies,
        skinfamilies=skinfamilies,
        bodyparts=bodyparts,
        sequences=sequences,
        seqgroups=seqgroups,
        raw_bytes=data,
        raw_t_bytes=raw_t_bytes,
        parse_issues=issues,
    )


def patch_mdl_binary(
    mdl: MdlModel,
    out_path: str | Path,
    texture_updates: dict[int, dict[str, Any]] | None = None,
    eyeposition: list[float] | None = None,
    studio_flags: int | None = None,
    hitbox_updates: dict[int, dict[str, Any]] | None = None,
    attachment_updates: dict[int, dict[str, Any]] | None = None,
    sequence_updates: dict[int, dict[str, Any]] | None = None,
    create_backup: bool = True,
) -> Path:
    """
    Direct safe lossless binary MDL patching (no recompile needed!).
    Updates textures (same dims), flags, eyeposition, hitboxes, attachments, and sequence FPS/flags atomically.
    """
    out = Path(out_path).resolve()
    main_buf = bytearray(mdl.raw_bytes)
    t_buf = bytearray(mdl.raw_t_bytes) if mdl.raw_t_bytes is not None else None

    if eyeposition is not None and len(eyeposition) == 3:
        struct.pack_into("<3f", main_buf, 76, *[float(v) for v in eyeposition])
    if studio_flags is not None:
        struct.pack_into("<i", main_buf, 136, int(studio_flags))

    if texture_updates:
        for tex_idx, upd in texture_updates.items():
            if not (0 <= tex_idx < len(mdl.textures)):
                continue
            tex = mdl.textures[tex_idx]
            target = t_buf if (tex.source_is_t_mdl and t_buf is not None) else main_buf
            if "flags" in upd and upd["flags"] is not None:
                if tex.header_offset < 0 or tex.header_offset + 68 > len(target):
                    raise ValueError(f"Повреждён заголовок текстуры '{tex.name}' (header_offset={tex.header_offset}).")
                struct.pack_into("<i", target, tex.header_offset + 64, int(upd["flags"]))
            pix_size = tex.width * tex.height
            if "indices" in upd and upd["indices"] is not None:
                idx_b = upd["indices"]
                if len(idx_b) != pix_size:
                    raise ValueError(f"Размер текстуры '{tex.name}' изменился — требуется перекомпиляция.")
                if tex.data_offset < 0 or tex.data_offset + pix_size > len(target):
                    raise ValueError(f"Повреждён диапазон пикселей текстуры '{tex.name}' (data_offset={tex.data_offset}).")
                target[tex.data_offset : tex.data_offset + pix_size] = idx_b
            if "palette" in upd and upd["palette"] is not None:
                pal_b = upd["palette"]
                if len(pal_b) != 768:
                    raise ValueError("Палитра GoldSrc должна быть ровно 768 байт.")
                if tex.data_offset < 0 or tex.data_offset + pix_size + 768 > len(target):
                    raise ValueError(f"Повреждён диапазон палитры текстуры '{tex.name}' (data_offset={tex.data_offset}).")
                target[tex.data_offset + pix_size : tex.data_offset + pix_size + 768] = pal_b

    if hitbox_updates:
        for hb_idx, upd in hitbox_updates.items():
            if 0 <= hb_idx < len(mdl.hitboxes):
                hb = mdl.hitboxes[hb_idx]
                off = hb.file_offset
                if off > 0 and off + 32 <= len(main_buf):
                    bone = int(upd.get("bone", hb.bone))
                    grp = int(upd.get("group", hb.group))
                    bmin = upd.get("bbmin", hb.bbmin)
                    bmax = upd.get("bbmax", hb.bbmax)
                    struct.pack_into("<2i6f", main_buf, off, bone, grp, *[float(x) for x in bmin], *[float(x) for x in bmax])

    if attachment_updates:
        for att_idx, upd in attachment_updates.items():
            if 0 <= att_idx < len(mdl.attachments):
                att = mdl.attachments[att_idx]
                off = att.file_offset
                if off > 0 and off + 88 <= len(main_buf):
                    bone = int(upd.get("bone", att.bone))
                    org = upd.get("org", att.org)
                    struct.pack_into("<i3f", main_buf, off + 36, bone, *[float(x) for x in org])

    if sequence_updates:
        for seq_idx, upd in sequence_updates.items():
            if 0 <= seq_idx < len(mdl.sequences):
                seq = mdl.sequences[seq_idx]
                off = seq.file_offset
                if off > 0 and off + 44 <= len(main_buf):
                    if "fps" in upd:
                        struct.pack_into("<f", main_buf, off + 32, max(1.0, float(upd["fps"])))
                    if "flags" in upd:
                        struct.pack_into("<i", main_buf, off + 36, int(upd["flags"]))

    atomic_write_bytes(out, bytes(main_buf), create_backup=create_backup)
    if t_buf is not None:
        out_t = out.with_name(out.stem + "T" + out.suffix)
        atomic_write_bytes(out_t, bytes(t_buf), create_backup=create_backup)
    return out
