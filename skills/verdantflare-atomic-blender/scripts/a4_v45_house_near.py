"""Audit clearance of exported centers and scales around actual navigation samples."""

import json
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree
from spz_v2 import decode_for_evaluation

base = Path(sys.argv[1])
t = base / "house4"
cam = json.loads((t / "route.json").read_bytes())
p = np.array([c["position"] for c in cam])
for label in sys.argv[2:]:
    xyz, quat, scales, alpha, sh = decode_for_evaluation(base / label / "scene.spz")
    ds, i = cKDTree(p).query(xyz)
    radius = scales.max(1)
    out = {"total": len(ds)}
    for r in (0.1, 0.15, 0.18, 0.2, 0.25, 0.35, 0.5):
        mask = ds < r
        out[str(r)] = [
            int(mask.sum()),
            int((mask & (radius > 0.025)).sum()),
            int((mask & (radius > 0.05)).sum()),
        ]
    print(label, out)
    out["bad"] = {
        str(j): int((np.linalg.norm(xyz - p[j], axis=1) < 0.18).sum())
        for j in [0, 108, 162, 189, 324, 378, 405]
    }
    print(out["bad"])
    (t / (label + "-near.json")).write_text(json.dumps(out, indent=2))
