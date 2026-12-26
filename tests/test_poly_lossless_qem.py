"""Dedicated Verification Suite for SPARTA Attribute-Aware Perceptually Lossless QEM Engine & Direct Binary MDL Optimizer."""

from __future__ import annotations

import shutil
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sparta_studio.core.mdl_v10 import parse_mdl
from sparta_studio.core.poly_optimizer import OPTIMIZER_MODES, optimize_mdl_binary, optimize_mdl_file
from sparta_studio.core.qem_attribute_engine import decimate_submodel_attribute_qem, encode_goldsrc_tricmds_strips
from sparta_studio.ui.gl_viewport import compute_goldsrc_bone_matrices

CS_MODELS = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Half-Life\cstrike\models")
V_AK47 = CS_MODELS / "v_ak47.mdl"
SAS = CS_MODELS / "player" / "sas" / "sas.mdl"
DAENERYS = CS_MODELS / "player" / "sparta_daenerys_3" / "sparta_daenerys_3.mdl"


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_1_strip_winding_exact() -> None:
    tris = []
    for y in range(4):
        for x in range(4):
            v00 = (y * 5 + x, 0, x * 10, y * 10)
            v10 = (y * 5 + x + 1, 0, (x + 1) * 10, y * 10)
            v01 = ((y + 1) * 5 + x, 0, x * 10, (y + 1) * 10)
            v11 = ((y + 1) * 5 + x + 1, 0, (x + 1) * 10, (y + 1) * 10)
            tris.append((v00, v10, v11))
            tris.append((v00, v11, v01))

    data = encode_goldsrc_tricmds_strips(tris)
    cur = 0
    unpacked = []
    while cur < len(data):
        cnt = struct.unpack_from("<h", data, cur)[0]
        cur += 2
        if cnt == 0:
            break
        pts = [struct.unpack_from("<HHhh", data, cur + k * 8) for k in range(abs(cnt))]
        cur += abs(cnt) * 8
        for k in range(abs(cnt) - 2):
            trip = (pts[k], pts[k + 2], pts[k + 1]) if (k % 2 == 0) else (pts[k], pts[k + 1], pts[k + 2])
            unpacked.append(trip)

    def _canon(t):
        i = min(range(3), key=lambda k: t[k])
        return (t[i], t[(i + 1) % 3], t[(i + 2) % 3])

    orig_set = {_canon(t) for t in tris}
    unp_set = {_canon(t) for t in unpacked}
    _assert(len(unpacked) == len(tris) and orig_set == unp_set, f"Strip winding mismatch: {len(orig_set & unp_set)}/{len(orig_set)}")
    print(f"[PASS 1/4] GL_TRIANGLE_STRIP exact GoldSrc winding: {len(unpacked)}/{len(tris)} triangles match 100%!")


def test_2_flat_subdivided_grid_true_lossless() -> None:
    # A flat 8x8 subdivided quad (128 tris) with linear UVs must collapse dramatically with 0.000 geom & 0.00px UV error!
    pos, nrm, uv, bone, mat = [], [], [], [], []
    for y in range(8):
        for x in range(8):
            p00 = [x * 4.0, y * 4.0, 0.0]
            p10 = [(x + 1) * 4.0, y * 4.0, 0.0]
            p01 = [x * 4.0, (y + 1) * 4.0, 0.0]
            p11 = [(x + 1) * 4.0, (y + 1) * 4.0, 0.0]
            u00, u10, u01, u11 = [x / 8.0, y / 8.0], [(x + 1) / 8.0, y / 8.0], [x / 8.0, (y + 1) / 8.0], [(x + 1) / 8.0, (y + 1) / 8.0]
            n = [0.0, 0.0, 1.0]
            for tri_p, tri_u in (([p00, p10, p11], [u00, u10, u11]), ([p00, p11, p01], [u00, u11, u01])):
                pos.append(tri_p)
                nrm.append([n, n, n])
                uv.append(tri_u)
                bone.append([0, 0, 0])
                mat.append(0)

    r = decimate_submodel_attribute_qem(
        np.asarray(pos, dtype=np.float64),
        np.asarray(nrm, dtype=np.float64),
        np.asarray(uv, dtype=np.float64),
        np.asarray(bone, dtype=np.int32),
        np.asarray(mat, dtype=np.int32),
        mat_names=["wall.bmp"],
        mat_tex_sizes=[(256, 256)],
        lossless_only=True,
    )
    _assert(r["after_tris"] <= 36, f"Expected flat 128-tri grid to compress sharply, got {r['after_tris']}")
    _assert(r["max_deviation"] < 1e-4, f"Flat grid had non-zero geometric deviation: {r['max_deviation']}")
    _assert(r["max_normal_deg"] < 0.1, f"Flat grid had normal drift: {r['max_normal_deg']}")
    _assert(r["max_uv_px"] < 0.05, f"Flat grid had UV drift: {r['max_uv_px']}")
    _assert(r["quality_score"] == 100.0, f"Expected 100.0% quality score, got {r['quality_score']}")
    print(f"[PASS 2/4] True Lossless Coplanar Grid: 128 -> {r['after_tris']} tris, geom={r['max_deviation']}, UV={r['max_uv_px']}px, Q={r['quality_score']}%")


def test_3_real_highpoly_daenerys_smart_auto(tmp: Path) -> None:
    _assert(DAENERYS.is_file(), f"Missing {DAENERYS}")
    out_p = tmp / "daenerys_smart.mdl"
    r = optimize_mdl_binary(DAENERYS, out_p, mode="smart_auto")
    _assert(out_p.is_file(), "Output MDL missing")
    _assert(r["reduction_pct"] >= 18.0, f"Expected >=18% reduction on 13k high-poly model, got {r['reduction_pct']}%")
    _assert(r["quality_score"] >= 88.0, f"Quality score too low: {r['quality_score']}%")
    _assert(r["after_size"] <= r["before_size"], f"File size grew: {r['before_size']} -> {r['after_size']}")
    _assert(len(r["validation"].errors) == 0, f"Validation errors: {r['validation'].errors}")

    m = parse_mdl(out_p, decode_animations=True)
    _assert(len(m.sequences) == 111 and len(m.hitboxes) == 21 and len(m.textures) == 5, "Lost sequences/hitboxes/textures!")
    bm = compute_goldsrc_bone_matrices(m, 1, 0)
    max_e = 0.0
    for bp in m.bodyparts:
        for sm in bp.submodels:
            for ms in sm.meshes:
                if len(ms.positions) < 3:
                    continue
                vb = np.clip(ms.vert_bones, 0, len(bm) - 1)
                sp = np.einsum("nij,nj->ni", bm[vb, :, :3], ms.positions) + bm[vb, :, 3]
                tr = sp.reshape(-1, 3, 3)
                e = float(np.maximum.reduce([
                    np.linalg.norm(tr[:, 1] - tr[:, 0], axis=1),
                    np.linalg.norm(tr[:, 2] - tr[:, 1], axis=1),
                    np.linalg.norm(tr[:, 0] - tr[:, 2], axis=1),
                ]).max())
                max_e = max(max_e, e)
    _assert(max_e < 20.0, f"Animation spike detected on daenerys: max_edge={max_e:.2f}")
    print(
        f"[PASS 3/4] Real 13k Daenerys Smart Auto: {r['before_tris']}->{r['after_tris']} (-{r['reduction_pct']}%), "
        f"Q={r['quality_score']}%, UV={r['max_uv_px']}px, size={r['before_size']//1024}->{r['after_size']//1024}KB, animMaxE={max_e:.2f}"
    )


def test_4_lowpoly_protection_ak47_and_sas(tmp: Path) -> None:
    _assert(V_AK47.is_file() and SAS.is_file(), "Missing v_ak47 or sas")
    r_ak = optimize_mdl_file(V_AK47, tmp / "wak", tmp / "ak_smart.mdl", mode="smart_auto")
    r_sas = optimize_mdl_file(SAS, tmp / "wsas", tmp / "sas_smart.mdl", mode="smart_auto")
    _assert(r_ak["quality_score"] >= 93.0 and r_sas["quality_score"] >= 93.0, "Low-poly classics degraded!")
    _assert(len(r_ak["validation"].errors) == 0 and len(r_sas["validation"].errors) == 0, "Validation errors!")
    print(
        f"[PASS 4/4] Low-Poly Classic Protection: v_ak47 Q={r_ak['quality_score']}% (-{r_ak['reduction_pct']}%), "
        f"sas Q={r_sas['quality_score']}% (-{r_sas['reduction_pct']}%), 0 validation errors!"
    )


def main() -> int:
    _assert("smart_auto" in OPTIMIZER_MODES, "smart_auto mode missing!")
    tmp = Path(tempfile.mkdtemp(prefix="sparta_poly_qem_test_"))
    try:
        test_1_strip_winding_exact()
        test_2_flat_subdivided_grid_true_lossless()
        test_3_real_highpoly_daenerys_smart_auto(tmp)
        test_4_lowpoly_protection_ak47_and_sas(tmp)
        print("\nALL 4/4 ATTRIBUTE-AWARE LOSSLESS QEM TESTS PASSED!")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
