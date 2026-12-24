import json
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import ConvexHull

out = Path(sys.argv[1])
report = {}
for name in ("pilot", "hd"):
    fs = json.loads((out / name / "frames.json").read_bytes())

    def split(f):
        a = np.array(f["world_from_camera"]).reshape(4, 4)
        return a[:3, 3], -a[:3, 2]

    t = [f for f in fs if not f["held_out"]]
    p, u = map(np.array, zip(*(split(f) for f in t)))
    for f in fs:
        if not f["held_out"]:
            continue
        x, w = split(f)
        dist = np.linalg.norm(x - p, axis=1)
        angle = np.rad2deg(np.arccos(np.clip(u @ w, -1, 1)))

        def gap(sel, p=p, x=x):
            e = ConvexHull(p[:, sel]).equations
            return float(np.max(e[:, :-1] @ x[sel] + e[:, -1]))

        data = {
            "center": x.tolist(),
            "hull_xyz_m": gap([0, 1, 2]),
            "hull_xz_m": gap([0, 2]),
            "neighbors": [
                [t[i]["camera_id"], round(float(dist[i]), 3), round(float(angle[i]), 2)]
                for i in dist.argsort()[:4]
            ],
        }
        report[f["camera_id"]] = data
        print(
            f["camera_id"],
            round(data["hull_xyz_m"], 3),
            round(data["hull_xz_m"], 3),
            data["neighbors"][:2],
        )
(out / "color-audit/coverage.json").write_text(json.dumps(report, indent=2))
