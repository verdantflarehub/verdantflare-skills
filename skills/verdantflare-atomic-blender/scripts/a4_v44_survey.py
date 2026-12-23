"""A27 measured features, projection of actual exported bounds, x, D, z in m."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
import trimesh

cache, root = map(Path, sys.argv[1:])
out = root / "survey"
out.mkdir(exist_ok=True)
meta = json.loads((cache / "views.json").read_bytes())


def key(i):
    return ("021_" if i < 1000 else "wet021_") + str(i)


def ray(i, u, v, axis, value, width=1280):
    m = meta[key(i)]
    M = np.array(m["pose"])
    a = M[:3, 3]
    r = M[:3, :3] @ np.linalg.solve(m["K"], [u * 1280 / width, v * 1280 / width, 1])
    return ((a + r * (value - a[axis]) / r[axis]) * [1, -1, 1]).tolist()


record = {
    "hinge_return": [
        (i, u, v, ray(i, u, v, 1, -5.42), ray(i, x, y, 1, -5.42))
        for i, u, v, x, y in [
            (402, 834, 229, 843, 179),
            (407, 946, 190, 956, 134),
            (412, 1029, 163, 1045, 96),
        ]
    ],
    "door_edges800": [
        (i, xx, [ray(i, x, 280, 1, -5.42, 800) for x in xx])
        for i, xx in [
            (810, [291, 329, 490, 613]),
            (811, [228, 273, 447, 576]),
            (812, [125, 181, 384, 520, 768]),
        ]
    ],
    "hall_step": [
        (i, u, v, w, ray(i, u, v, 0, 3.73)[2] - ray(i, u, w, 0, 3.73)[2])
        for i, u, v, w in [
            (634, 619, 119, 101),
            (635, 613, 111, 92),
            (636, 585, 90, 70),
            (637, 562, 70, 48),
        ]
    ],
    "laundry": [
        (i, u, v, ray(i, u, v, 0, 4.05))
        for i, u, v in [(634, 340, 144), (635, 320, 142), (637, 211, 107)]
    ],
    "bedroom_pier": [
        (i, x, y, ray(i, x, y, 2, 0))
        for i, x, y in [
            (661, 436, 446),
            (665, 488, 470),
            (669, 844, 518),
            (670, 894, 530),
            (671, 982, 576),
        ]
    ],
}
scene = trimesh.load_scene(root / "final" / "scene.glb", process=False)
bounds = {}
for n in scene.graph.nodes_geometry:
    M, k = scene.graph[n]
    v = trimesh.transform_points(scene.geometry[k].vertices, M)[:, [0, 2, 1]]
    bounds[n] = [v.min(0), v.max(0)]
areas = {
    "Mech": (
        [402, 407, 412, 809, 810, 811, 812],
        ["44 Mech leaf", "44 Mech return", "44 Hall linen leaf"],
    ),
    "hall": ([634, 635, 636, 637], ["44 hall lid", "42 entry grille", "142 ", "146 "]),
    "guest": ([650, 651, 652], ["41 Guest", "079 "]),
    "west-pier": (
        [661, 665, 669, 670, 671],
        [
            "44 west window pier",
            "44 pier crown",
            "018 ",
            "042 Soffit 卧室 A",
            "42 Soffit 卧室 A",
        ],
    ),
    "entry": ([402, 407, 412], ["150 ", "153 ", "131 "]),
    "A-door": ([655, 658, 662], ["075 ", "076 ", "41 Bedroom A", "41 Bath A"]),
    "B": ([450, 452, 458, 465], ["034 ", "037 ", "42 Soffit 卧室 B"]),
    "east-doors": (
        [548, 550, 552, 560, 563],
        ["099 ", "108 ", "41 Bath B", "41 Closet B"],
    ),
    "closet-A": ([1866, 1889, 1890], ["105 ", "41 Closet A"]),
    "terrace": (
        [275, 314, 330, 340, 345],
        ["042 ", "058 ", "059 ", "060 ", "41 balcony mullion", "041 "],
    ),
    "kitchen": ([110, 130, 145, 165], ["131 ", "132 ", "119 ", "122 ", "128 "]),
    "B-door": ([447, 448, 449, 452], ["095 ", "41 Bedroom B"]),
    "window": ([227, 240, 260], ["041 ", "41 balcony mullion", "41 door transom"]),
}
for label, (frames, prefix) in areas.items():
    rows = []
    for i in frames:
        if key(i) not in meta or not (cache / (key(i) + ".png")).exists():
            continue
        m = meta[key(i)]
        P = np.array(m["K"]) @ np.linalg.inv(m["pose"])[:3]
        im = cv2.imread(str(cache / (key(i) + ".png")))
        ref = im.copy()
        for name, (a, b) in bounds.items():
            if not name.startswith(tuple(prefix)):
                continue
            for j in range(8):
                for t in [1, 2, 4]:
                    if j & t:
                        continue
                    p, q = [
                        P
                        @ [
                            a[0] if k & 1 else b[0],
                            -a[1] if k & 2 else -b[1],
                            a[2] if k & 4 else b[2],
                            1,
                        ]
                        for k in [j, j + t]
                    ]
                    if max(p[2], q[2]) < 0.05:
                        continue
                    if p[2] < q[2]:
                        p, q = q, p
                    if q[2] < 0.05:
                        q = p + (q - p) * ((p[2] - 0.05) / (p[2] - q[2]))
                    cv2.line(
                        im,
                        tuple(np.int32(p[:2] / p[2])),
                        tuple(np.int32(q[:2] / q[2])),
                        (15, 216, 255),
                        2,
                        cv2.LINE_AA,
                    )
        cv2.putText(ref, str(i), (22, 53), 0, 1.45, (80, 255, 240), 3)
        rows.append(
            cv2.resize(np.hstack([ref, im]), (1536, 432), interpolation=cv2.INTER_AREA)
        )
    assert rows, label
    cv2.imwrite(str(out / (label + ".jpg")), np.vstack(rows), [1, 95])
(out / "measurements.json").write_text(json.dumps(record, indent=2))
