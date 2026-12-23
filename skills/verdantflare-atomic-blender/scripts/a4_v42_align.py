"""Diagnostic only: fit local camera similarities, never publish or apply to an SPZ."""

import gzip
import hashlib
import json
import struct
import sys
from pathlib import Path

import numpy as np

cache, refs, out = map(Path, sys.argv[1:])
views = json.loads((cache / "views.json").read_bytes())
report = {}
for group in ["021", "wet021"]:
    p = refs / group / "reference"
    data = (p / "scene.spz").read_bytes()
    raw = gzip.decompress(data)
    magic, version, count, degree, bits, flags, pad = struct.unpack_from("<III4B", raw)
    assert (
        magic == 0x5053474E
        and version == 2
        and degree == 0
        and len(raw) == 16 + 19 * count
    )
    d = json.loads((p / "cameras_extrinsics.json").read_bytes())
    packed = np.frombuffer(raw, offset=16, dtype=np.uint8, count=count * 9).reshape(
        -1, 3, 3
    )
    values = packed.astype(np.int32) @ np.array([1, 256, 65536])
    centers = np.where(values >= 2**23, values - 2**24, values) / 2**bits
    pairs = {}
    for c in d["cameras"]:
        no = (
            int(c["name"].split("_")[1])
            if group == "021"
            else int(c["name"].split("_")[3].split(".")[0]) // 3
        )
        v = views.get(group + "_" + str(no))
        if not v or v["key"] is None:
            continue
        pairs.setdefault(v["key"], []).append(
            [np.reshape(c["c2w_opencv"], (4, 4)), np.array(v["pose"])]
        )
    rec = {
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "gaussians": count,
        "transform_keys": list(d["world_transform"]),
        "diagnostic_fits": {},
    }
    for k, rows in pairs.items():
        if len(rows) < 5:
            continue
        a, b = np.array(rows).transpose(1, 0, 2, 3)
        x = a[:, :3, 3]
        y = b[:, :3, 3] @ np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]])
        test = np.arange(len(x)) % 5 == 0
        u = x[~test]
        v = y[~test]
        U, S, V = np.linalg.svd((u - u.mean(0)).T @ (v - v.mean(0)))
        R = V.T @ np.diag([1, 1, np.linalg.det(V.T @ U.T)]) @ U.T
        scale = S.sum() / np.sum((u - u.mean(0)) ** 2)
        T = np.eye(4)
        T[:3, :3] = scale * R
        T[:3, 3] = v.mean(0) - scale * R @ u.mean(0)
        error = np.linalg.norm(x @ T[:3, :3].T + T[:3, 3] - y, axis=1)
        rec["diagnostic_fits"][k] = {
            "n": len(x),
            "heldout_median_p90_m": np.percentile(error[test], [50, 90]).tolist(),
            "scale": scale,
            "candidate_row_major": T.tolist(),
            "diagnostic_raw_xyz_percentile_1_99": np.percentile(
                centers @ T[:3, :3].T + T[:3, 3], [1, 99], axis=0
            ).tolist(),
        }
        print(group, k, len(x), scale, np.percentile(error[test], [50, 90]))
    report[group] = rec
(out / "alignment.json").write_text(json.dumps(report, indent=2))

size = (out / "final" / "scene.glb").stat().st_size
subtotal = size + sum(row["bytes"] for row in report.values())
result = {
    "published": False,
    "manifest_present": (out / "final" / "set.json").exists(),
    "inventory_only": True,
    "candidate_files": 3,
    "max_files": 32,
    "spz_limit": 128 * 2**20,
    "individual_spz_ok": all(row["bytes"] <= 128 * 2**20 for row in report.values()),
    "bytes_without_manifest": subtotal,
    "package_limit": 160 * 2**20,
    "remaining_bytes": 160 * 2**20 - subtotal,
    "registration_verified": False,
}
(out / "package-check.json").write_text(json.dumps(result, indent=2))
