import json
import sys
from pathlib import Path

import numpy as np
from wet_geometry import triangulate
from wet_survey import read

root = Path(sys.argv[1])
c = json.loads((root / "survey/cams.json").read_bytes())
T = np.array(json.loads((root / "survey/fits.json").read_bytes())["bathA"]["candidate"])
cams, pts = read(root / "reference/submodels/glomap/0004")
controls = {
    689: [[239, 47], [327, 45], [257, 257], [334, 253]],
    694: [[196, 44], [293, 44], [216, 275], [302, 265]],
    707: [[158, 55], [261, 55], [182, 291], [273, 281]],
    711: [[227, 10], [334, 5], [253, 254], [345, 254]],
}
door = triangulate(c, controls) @ T[:3, :3].T + T[:3, 3]
heights = np.linalg.norm(door[:2] - door[2:], axis=1)
scale = 2.05 / np.mean(heights)
obs = cams[694]["obs"]
xy = obs["xy"] / 2
a = np.array([pts[j] for j in obs["id"]])[:, :3] @ T[:3, :3].T + T[:3, 3]
report = {"heights": heights.tolist(), "ratio": scale, "feet": door[2:, 2].tolist()}
for k, mask in [
    ("floor", (xy[:, 0] > 194) & (xy[:, 0] < 350) & (xy[:, 1] > 275)),
    ("mirror", (xy[:, 0] > 450) & (xy[:, 0] < 525) & (xy[:, 1] < 155)),
    ("tap", (xy[:, 0] > 415) & (xy[:, 0] < 481) & (xy[:, 1] > 182) & (xy[:, 1] < 235)),
]:
    b = a[mask]
    report[k] = {
        "n": len(b),
        "world_median": np.median(b, axis=0).tolist(),
        "corrected_z": (np.median(b[:, 2]) - door[2:, 2].mean()) * scale,
    }
print(json.dumps(report))
