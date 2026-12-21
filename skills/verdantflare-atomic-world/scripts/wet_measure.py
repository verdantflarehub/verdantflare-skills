import json
import sys
from pathlib import Path

import numpy as np
from wet_geometry import backproject, triangulate
from wet_survey import read

q = Path(sys.argv[1])
c = json.loads((q / "survey/poses.json").read_bytes())
t = json.loads((q / "transforms.json").read_bytes())
r = {}


def probe(name, k, i, ax, h, pts):
    T = np.array(t[k]["matrix"])
    p = backproject(c[str(i)], T, pts, ax, h) * [1, -1, 1]
    r[name] = {
        "tick": i,
        "axis": ax,
        "plane": h,
        "pixels": pts,
        "xyz": p.round(3).tolist(),
    }


probe(
    "A_mirror",
    "vanityA",
    1950,
    0,
    0.198,
    [(426, 208), (351, 225), (421, 38), (284, 240), (63, 287)],
)
probe("A_top", "vanityA", 1950, 2, 0.88, [(518, 251), (430, 237)])
probe("A_end", "bathA", 1890, 2, 0.88, [(332, 228), (408, 222)])
probe("A_height", "bathA", 1890, 0, 0.73, [(332, 228)])
probe("A_tub", "bathA", 1890, 1, -7.735, [(120, 249), (180, 249)])
probe(
    "A_door", "entryA", 2112, 1, -4.36, [(307, 87), (387, 87), (299, 282), (378, 285)]
)
probe(
    "A_closet", "bathA", 1890, 1, -7.735, [(182, 63), (280, 64), (201, 292), (289, 284)]
)
probe(
    "B_mirror",
    "bathB",
    1402,
    0,
    11.062,
    [(212, 210), (335, 207), (336, 16), (399, 204), (488, 201), (403, 25), (496, 40)],
)
probe("B_top", "bathB", 1402, 2, 0.88, [(191, 284), (569, 248), (494, 228)])
probe("B_height", "bathB", 1402, 0, 10.53, [(191, 284), (569, 248), (78, 285)])
probe(
    "B_closet", "bathB", 1425, 1, -7.615, [(51, 14), (199, 44), (54, 350), (195, 316)]
)
probe("B_handle", "bathB", 1425, 0, 9.10, [(341, 192), (338, 240)])
probe("B_bench", "bathB", 1425, 1, -7.065, [(290, 277), (383, 259)])
probe("A_shelf", "closetA", 2044, 0, 0.17, [(484, 40), (482, 238), (440, 223)])
probe("B_shelf", "closetB", 1495, 0, 11.09, [(310, 135), (305, 308), (335, 294)])
cams, pts = read(q / "reference/submodels/glomap/0001")
T = np.array(t["bathA"]["matrix"])
o = cams[c["1866"]["index"]]["obs"]
x, y = o["xy"].T / 2
p = np.array([pts[i][:3] for i in o["id"][(x > 205) & (x < 330) & (y > 278)]])
r["floor1866"] = {
    "n": len(p),
    "z": np.percentile((p @ T[:3, :3].T + T[:3, 3])[:, 2], [10, 50, 90]).tolist(),
}
for frame, u, v in [
    (1866, 331, 242),
    (1890, 315, 262),
    (1410, 428, 262),
    (1418, 265, 273),
]:
    probe(
        f"seat{frame}", "bathA" if frame > 1800 else "bathB", frame, 2, 0.445, [(u, v)]
    )
latch = {
    1377: [[261, 199]],
    1381: [[334, 200]],
    1384: [[390, 207]],
    1387: [[464, 238]],
    1390: [[580, 280]],
}
T = np.array(t["bathB"]["matrix"])
r["B_latch"] = {
    "pixels": latch,
    "xyz": ((triangulate(c, latch) @ T[:3, :3].T + T[:3, 3]) * [1, -1, 1]).tolist(),
}
(q / "probes.json").write_text(json.dumps(r, indent=2))
for k, v in r.items():
    print(k, v.get("xyz", v))
