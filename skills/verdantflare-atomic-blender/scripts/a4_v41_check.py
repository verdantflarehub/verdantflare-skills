"""A4 v4.1 acceptance: compare structural vertices, inspect GLB and assemble holdout proofs."""

import hashlib
import json
import struct
import sys
from pathlib import Path

import cv2
import numpy as np
import trimesh
from scipy.spatial import cKDTree

root, cache = map(Path, sys.argv[1:])
v = root / "v4"
w = root / "v4.1"
out = w / "final"
src = out / "A41.glb"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def objects(path):
    scene = trimesh.load_scene(path, process=False)
    groups = {}
    for node in scene.graph.nodes_geometry:
        if not node[:3].isdigit():
            continue
        mat, key = scene.graph[node]
        mesh = scene.geometry[key]
        groups.setdefault(int(node[:3]), []).append(
            trimesh.transform_points(mesh.vertices, mat)
        )
    return {k: np.vstack(g) for k, g in groups.items()}


a, b = objects(v / "final" / "A4v4.glb"), objects(src)
removed = set(range(25, 31)) | {
    156,
    158,
    173,
    174,
    176,
    177,
    178,
    179,
    180,
    192,
    194,
    209,
    210,
    212,
    213,
    214,
    215,
    216,
}
assert len(a) == 239 and set(b) == set(a) - removed
distances = {}
for k in b:
    cloud = a[k]
    other = b[k]

    distances[k] = float(
        max(cKDTree(cloud).query(other)[0].max(), cKDTree(other).query(cloud)[0].max())
    )
assert max(distances.values()) < 1e-5, max(distances.items(), key=lambda pair: pair[1])
data = src.read_bytes()
d = json.loads(data[20 : 20 + struct.unpack_from("<I", data, 12)[0]])
assert not d.get("cameras") and "KHR_lights_punctual" not in d.get("extensionsUsed", [])
assert not any("Review" in n["name"] for n in d["nodes"])
mats = {m["name"]: m for m in d["materials"]}
assert mats["V4_mirror"]["pbrMetallicRoughness"].get("metallicFactor", 1) == 1
textures = {
    k for k, m in mats.items() if "baseColorTexture" in m["pbrMetallicRoughness"]
}
assert textures == {
    "V4_" + n
    for n in [
        "wood",
        "carpet",
        "tile",
        "floor_tile",
        "stone",
        "darkstone",
        "micro",
        "stove",
    ]
}, textures
samples = json.loads((v / "samples.json").read_bytes())
assert len(samples) == 24
hold = [
    "021_kitchen_012",
    "021_kitchen_227",
    "021_A_662",
    "021_B_452",
    "wet021_bathA_1890",
    "wet021_bathB_1405",
]
for k, row in samples.items():
    assert len({a["frame"] for a in row["samples"]}) >= 5
    assert all(not a["mask_pct"] and not a["clip_pct"] for a in row["samples"])
stats = json.loads((out / "v41.json").read_bytes())
assert len(stats["doors"]) == 7 and len(stats["times"]) == 21
groups = stats["parts"]
assert groups["basin"] == 4 and groups["cover"] == 2
report = {
    "sha256": digest(src),
    "structural_objects": len(b),
    "max_error_m": max(distances.values()),
    "replaced": sorted(removed),
    "meshes": len(d["meshes"]),
    "textures": sorted(textures),
    "groups": groups,
}
if (out / "main.blend").is_file():
    blend = (out / "main.blend").read_bytes()
    assert b"Mech infill" in blend and b"A4.4 | Review lights only" in blend
    for name in textures:
        k = name[3:]
        path = (w if k in ["wood", "tile", "floor_tile"] else v) / (
            k + (".png" if k in ("stove", "micro") else ".jpg")
        )
        assert path.read_bytes() in blend, k
    report["blend_sha256"] = digest(out / "main.blend")
(out / "audit.json").write_text(json.dumps(report, indent=2))
print(report["sha256"], report["max_error_m"])
rows = []
base = []
extra = ["Check_021_130", "Check_021_637", "Check_wet021_1866"]
new = []
for name in hold + extra:
    if name in extra:
        frame = name[6:]
        paths = [
            cache / (frame + ".png"),
            out / ("v4-" + name + ".png"),
            out / ("lit-" + name + ".png"),
        ]
        titles = ["Capture", "A4 v4", "A4 v4.1"]
    else:
        key, _, num = name.split("_")
        frame = key + "_" + str(int(num))
        assert not any(
            a["frame"] == frame for r in samples.values() for a in r["samples"]
        )
        paths = [
            cache / (frame + ".png"),
            root / "v3-final" / (name + ".png"),
            v / "final" / ("lit-" + name + ".png"),
            out / ("lit-" + name + ".png"),
        ]
        titles = ["Capture", "A4 v3", "A4 v4", "A4 v4.1"]
    cols = []
    for title, path in zip(titles, paths, strict=True):
        im = cv2.imread(str(path))
        assert im.shape == (720, 1280, 3)
        panel = cv2.copyMakeBorder(
            im, 57, 0, 0, 0, cv2.BORDER_CONSTANT, value=(38, 32, 28)
        )
        cv2.putText(
            panel,
            title + "    /    " + name,
            (25, 38),
            0,
            0.89,
            (245, 243, 233),
            2,
            cv2.LINE_AA,
        )
        cols.append(panel)
    row = np.hstack(cols)
    assert cv2.imwrite(
        str(out / (name + ("-quad.png" if name in hold else "-triple.png"))), row
    )
    (rows if name in hold else new).append(
        cv2.resize(row, (512 * len(cols), 311), interpolation=cv2.INTER_AREA)
    )
    im = cv2.imread(str(out / ("base-" + name + ".png")))
    assert im.shape == (720, 1280, 3)
    base.append(cv2.resize(im, (640, 360), interpolation=cv2.INTER_AREA))
assert cv2.imwrite(str(out / "quads.jpg"), np.vstack(rows), [1, 97])
assert cv2.imwrite(
    str(out / "base.jpg"),
    np.vstack([np.hstack(base[i : i + 3]) for i in (0, 3, 6)]),
    [1, 96],
)
assert cv2.imwrite(str(out / "checks.jpg"), np.vstack(new), [1, 97])
