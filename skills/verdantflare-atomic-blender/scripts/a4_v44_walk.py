"""A27 floor clearance in glTF metres; run on editable-export geometry."""

import json
import re
import sys
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image
from scipy import ndimage

root = Path(sys.argv[1])
m = trimesh.load_scene(root / "final/scene.glb", process=False)
boxes = []
doors = []
for n in m.graph.nodes_geometry:
    T, k = m.graph[n]
    if n == "41 Bedroom B":
        T = (
            trimesh.transformations.rotation_matrix(
                np.deg2rad(34), [0, 1, 0], [7.711, 0, 5.425]
            )
            @ T
        )
    if n == "42 return quartz":
        T = T.copy()
        T[2, 3] -= 0.000075
        T[2, 2] *= 0.99973243
    a, b = m.geometry[k].copy().apply_transform(T).bounds
    if b[1] <= 0.15 or a[1] >= 1.85:
        continue
    i = int(n[:3]) if n[:3].isdigit() else -1
    entry = [n, a.round(5).tolist(), b.round(5).tolist()]
    if i in (142, 146, 150) or re.fullmatch(
        r"41 (Bedroom|Closet|Bath) [AB]|41 Guest|44 (Hall linen|Mech) leaf", n
    ):
        doors.append(entry)
    elif (
        6 <= i <= 15
        or i
        in (
            23,
            31,
            40,
            41,
            46,
            47,
            48,
            110,
            111,
            130,
            131,
            133,
            135,
            138,
            154,
            155,
            156,
            160,
            192,
            196,
            226,
            231,
        )
        or 70 <= i <= 109
        or 119 <= i <= 129
        or n.startswith(
            (
                "44 hall pier",
                "44 west window",
                "41 pedestal",
                "41 tank",
                "41 basin cabinet",
                "Detail bathB glass",
                "41 balcony mullion",
                "42 return quartz",
            )
        )
    ):
        boxes.append(entry)
for x, X in [(0.17, 4.49), (5.14, 11.09)]:
    boxes.append(["fixed facade", [x, 0, 0], [X, 2.3, 0.17]])
doors.append(["balcony", [4.49, 0, 0.12], [5.14, 2, 0.17]])
targets = {
    "living": (5, 2),
    "kitchen": (6.8, 7),
    "bedA": (2, 2),
    "bedB": (9, 2),
    "bathA": (1.28, 6),
    "bathB": (10, 6),
    "closetA": (1.4, 8.6),
    "closetB": (10, 8.6),
    "balcony": (5, -0.6),
    "Mech": (3.4, 5.87),
    "storage": (2.3, 5.75),
    "laundry": (3.75, 7.1),
    "MechAccess": (3.42, 5.1),
    "storageAccess": (2.3, 5.1),
    "laundryAccess": (4.45, 7.1),
}


def cell(x, z):
    return round((z + 1.4) * 50), round(x * 50)


out = {}
for mode, items in [("open", boxes), ("posed", boxes + doors)]:
    mask = np.zeros((558, 565), bool)
    mask[80:546, 11:553] = True
    mask[17:90, 226:540] = True
    for _, (x, _, z), (X, _, Z) in items:
        r, c = cell(x - 0.2, z - 0.2)
        R, C = cell(X + 0.2, Z + 0.2)
        mask[max(r, 0) : R + 1, max(c, 0) : C + 1] = False
    labels, _ = ndimage.label(mask)
    s = labels[cell(4.7, 9.1)]
    assert s
    reach = labels == s
    out[mode] = {k: bool(reach[cell(*v)]) for k, v in targets.items()}
    Image.fromarray((reach.astype("uint8") * 155 + mask * 90).astype("uint8")).save(
        root / f"walk-{mode}.png"
    )
    if mode == "open":
        runs = {}
        for r, row in enumerate(reach):
            for a, b in np.flatnonzero(np.diff(np.r_[False, row, False])).reshape(
                -1, 2
            ):
                if (a, b) not in runs or runs[a, b][-1][1] != r:
                    runs.setdefault((a, b), []).append([r, r])
                runs[a, b][-1][1] += 1
        walk = [
            {
                "min": [(a - 0.5) / 50, 1.4 - (j - 0.5) / 50, 0],
                "max": [(b - 0.5) / 50, 1.4 - (i - 0.5) / 50, 1.85],
            }
            for (a, b), pairs in runs.items()
            for i, j in pairs
        ]
        for i, w in enumerate(walk):
            w.update(id=f"zone{i}", name=f"Walk {i}")
print(out, len(boxes), len(doors))
(root / "walk.json").write_text(
    json.dumps({"targets_xz": targets, "result": out, "walk": walk})
)
(root / "collision.json").write_text(
    json.dumps(
        {
            "axes": "glTF Y up m",
            "half_width": 0.2,
            "eye": 1.65,
            "height": 1.85,
            "static": boxes,
            "doors_ready": doors,
        }
    )
)
