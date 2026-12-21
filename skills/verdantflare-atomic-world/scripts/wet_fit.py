import json
import sys
from pathlib import Path

import numpy as np
from wet_geometry import fit

root = Path(sys.argv[1])


def doc(k):
    return json.loads((root / (k + ".json")).read_bytes())


c = doc("survey/poses")
g = {
    "A": {
        "top": [4.8, 6.85, 0.56, 0.88],
        "tower": 2.3,
        "mirror": [0.735, 1.086, 2.18],
        "centres": [5.23, 6.38],
        "wc": 7.3,
        "door": [1.02, 1.84],
        "jamb": 7.735,
        "shelf": [0.17, 3.32, 9.5, 9.14, 1.01, 2.14],
        "tower_start": 4.36,
    },
    "B": {
        "top": [4.8, 6.85, 0.56, 0.88],
        "tower": 2.3,
        "mirror": [0.735, 1.086, 2.18],
        "centres": [5.23, 6.38],
        "wc": 7.23,
        "door": [9.38, 10.2],
        "jamb": 7.615,
        "shelf": [8.08, 11.09, 9.5, 9.14, 1.01, 2.12],
        "tower_start": 4.48,
    },
    "tub": [2.05, 6.11, 2.84, 7.735, 0.46],
    "shower": [8.08, 5.54, 9.1, 7.36, 2.08],
}
(root / "geometry.json").write_text(json.dumps(g, indent=2))
trans = {}
targets = {}


def door(k):
    v = g[k]
    a, b = v["door"]
    return [[x, v["jamb"], z] for z in [2.05, 0] for x in [b, a]]


def van(k):
    v = g[k]
    wall = 0.17 if k == "A" else 11.09
    d = 1 if k == "A" else -1
    a, b, w, h = v["top"]
    W, l, H = v["mirror"]
    return (
        [
            [wall + d * 0.028, y + s * W / 2, z]
            for y in v["centres"]
            for z in [l, H]
            for s in [-1, 1]
        ]
        + [[wall + d * w, y, h] for y in [a, b]]
        + [[wall + d * 0.095, y, h] for y in v["centres"]]
        + [[wall, b, h], [wall + d * 0.52, b, 0.105]]
    )


def pair(pts, pix):
    return [list(p) + list(a) for p, a in zip(pts, pix) if a]


def run(k, ids, v, obs, weights=(0.32, 0.32, 0.17, 12, 8, 5, 0.55)):
    T, x, e = fit(c, next(iter(obs)), v, obs, weights)
    a = c[str(ids[0])]
    trans[k] = {
        "scope": {
            "closetB": "local window only",
            "closetA": "sparse only",
            "tubA": "diagnostic",
        }.get(k, "candidate"),
        "controls": list(obs),
        "matrix": T.tolist(),
        "id": [a["model"], a["segment"]],
        "errors_px": e.tolist(),
    }
    targets[k] = ids
    print(
        k,
        np.round(x, 3),
        round(np.exp(x[-1]), 3),
        np.round(np.percentile(abs(e), [50, 90, 100]), 1),
    )
    return T


def shelf(k, x):
    _a, _C, y, f, l, h = g[k]["shelf"]
    return [
        [x, f, h],
        [x, f, l],
        [x, y, l],
        [x, y, 0],
        [x + (0.36 if k == "A" else -0.36), f, h - 0.35],
    ]


B = van("B")
D = door("B")
TB = run(
    "bathB",
    [1390, 1396, 1402, 1405, 1410, 1418, 1422, 1425],
    [9.3, 4.78, 1.34, 113, -5, 0, 0.34],
    {
        1396: pair(
            B,
            [
                (214, 206),
                (335, 203),
                (214, 0),
                (338, 17),
                (396, 202),
                (482, 199),
                (401, 26),
                (491, 41),
                (197, 277),
                (560, 244),
                (280, 242),
                (446, 232),
                (487, 224),
            ],
        ),
        1390: pair(
            B,
            [
                (172, 188),
                (287, 183),
                None,
                (286, 11),
                (338, 179),
                (405, 177),
                (339, 26),
                (409, 44),
                (173, 249),
                (462, 205),
                (239, 218),
                (382, 202),
                (410, 196),
                (453, 287),
            ],
        ),
        1410: pair(
            B,
            [
                None,
                (187, 216),
                None,
                None,
                (263, 204),
                (341, 192),
                (255, 7),
                (339, 41),
                None,
                (407, 228),
                (99, 283),
                (312, 232),
                (346, 219),
            ],
        )
        + pair(D, [(472, 59), (606, 29), (470, 298), (589, 331)]),
        1418: pair(D, [(297, 62), (395, 62), (297, 295), (386, 301)])
        + pair(B, [None] * 9 + [(247, 238), None, (116, 258), (164, 233)]),
        1422: pair(D, [(184, 45), (293, 57), (185, 315), (286, 306)]),
    },
)
run(
    "closetB",
    [1486, 1493, 1495, 1500, 1508],
    [9.82, 7.43, 1.37, 165, 0, 0, 0.35],
    {
        1486: pair(
            shelf("B", 11.09),
            [(232, 64), (226, 222), (249, 214), (244, 329), (273, 111)],
        )
        + [[10.2, 7.745, 1.4, 82, None]],
        1500: pair(
            shelf("B", 11.09), [(287, 139), (284, 314), (313, 300), None, (330, 188)]
        ),
        1474: [[10.20, 7.745, 1.35, 45, None]],
    },
)
A = van("A")
E = door("A")
TA = run(
    "bathA",
    [1850, 1866, 1890, 1904],
    [1.48, 5.18, 1.34, 178, -7, 0, 0.22],
    {
        1866: pair(E, [(196, 44), (293, 44), (218, 274), (304, 269)])
        + pair(
            A,
            [None] * 4
            + [
                (533, 199),
                (432, 177),
                None,
                None,
                None,
                (346, 213),
                None,
                (455, 230),
                (426, 207),
            ],
        ),
        1850: pair(E, [(229, 52), (316, 50), (247, 258), (324, 256)])
        + pair(
            A,
            [None] * 4
            + [
                (519, 192),
                (440, 170),
                None,
                None,
                None,
                (359, 204),
                None,
                (455, 220),
                (434, 201),
            ],
        ),
        1904: pair(E, [(256, 8), (367, 3), (280, 258), (370, 260)])
        + pair(A, [None] * 9 + [(427, 210)]),
    },
)
TV = run(
    "vanityA",
    [1940, 1950, 1954],
    [1.28, 6.1, 1.35, 300, -6, 0, 0.35],
    {
        1940: pair(
            A,
            [
                (443, 198),
                (366, 219),
                (434, 19),
                None,
                (296, 237),
                (78, 291),
                None,
                None,
                (537, 240),
                None,
                (423, 245),
                (221, 326),
            ],
        ),
        1954: pair(
            A,
            [
                (397, 207),
                (323, 228),
                (387, 44),
                (310, 8),
                (254, 249),
                (5, 310),
                None,
                None,
                (481, 247),
                None,
                (377, 253),
                (173, 342),
            ],
        ),
    },
)
TD = run(
    "closetA",
    [2038, 2039, 2044, 2047],
    [1.14, 7.98, 1.36, 190, -2, 0, 0.065],
    {
        2039: pair(
            shelf("A", 0.17), [(447, 35), (451, 218), (415, 206), (422, 327), (401, 93)]
        ),
        2047: pair(
            shelf("A", 0.17), [(575, 0), (576, 234), (523, 216), None, (518, 68)]
        ),
    },
)
F = [
    [2.84, 6.11, 0.46],
    [2.84, 7.735, 0.46],
    [2.05, 6.11, 0.46],
    [2.46, 6.23, 0.55],
    [2.46, 6.14, 0.68],
]
TT = run(
    "tubA",
    [1997, 2001, 2007, 2012, 2018],
    [1.14, 6.4, 1.34, 90, -18, 0, 0.12],
    {
        1997: pair(F, [(250, 217), (513, 225), (148, 327), (225, 233), (203, 205)]),
        2012: pair(F, [(340, 239), None, (239, 339), (319, 257), (300, 214)]),
    },
    (0.2, 0.24, 0.13, 7, 7, 2, 0.6),
)
entry = [[x, 4.36, z] for z in (2.05, 0) for x in (0.83, 1.65)]
run(
    "entryA",
    [2108, 2112, 2116, 2126],
    [1.32, 7.52, 1.37, -5, -6, 0, 0.3],
    {
        2108: pair(entry, [(313, 96), (382, 96), (309, 270), (383, 272)])
        + pair(
            A,
            [
                (252, 187),
                (221, 194),
                (253, 75),
                (221, 51),
                (194, 202),
                (98, 221),
                (195, 24),
                None,
                (297, 209),
                (214, 283),
                (245, 216),
                (171, 247),
                (89, 274),
            ],
        ),
        2116: pair(entry, [(316, 82), (403, 82), (309, 308), (400, 311)])
        + pair(
            A,
            [
                (231, 198),
                (172, 212),
                (235, 53),
                (175, 3),
                (104, 225),
                None,
                None,
                None,
                (292, 230),
                None,
                (218, 236),
            ],
        ),
        2126: pair(entry, [(271, 16), (435, 12)])
        + pair(
            A,
            [
                (109, 226),
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                (235, 277),
                None,
                (40, 319),
            ],
        ),
    },
)
for k, v in trans.items():
    row = next(
        r
        for r in doc("reference/submodels/index")["segments"]
        if [r["model"], r["segment"]] == v["id"]
    )
    if row.get("world_transform") and k != "closetB":
        v["scene_to_apartment"] = (
            v["matrix"] @ np.linalg.inv(row["world_transform"]["colmap_to_scene"])
        ).tolist()
for k, value in [("transforms", trans), ("targets", targets)]:
    (root / (k + ".json")).write_text(json.dumps(value, indent=2))
