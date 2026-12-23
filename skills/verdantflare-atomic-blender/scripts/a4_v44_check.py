"""A4 v4.4 acceptance: compare structural vertices, inspect GLB and assemble holdout proofs."""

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
w = root / "v4.3"
z = root / "v4.4"
out = z / "final"
src = out / "scene.glb"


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


a, b = objects(w / "final" / "scene.glb"), objects(src)
assert len(a) == 213 and set(a) - {80} == set(b)
removed = {80}
distances = {}
for k in set(b) - removed:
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
hold = [
    "021_kitchen_012",
    "021_kitchen_227",
    "021_A_662",
    "021_B_452",
    "wet021_bathA_1890",
    "wet021_bathB_1405",
]
stats = json.loads((out / "v44.json").read_bytes())
assert len(stats["times"]) == 14
assert (
    len([n for n in d["nodes"] if "Soffit" in n["name"] and "推定" in n["name"]]) == 4
)
assert all("bufferView" in i and "uri" not in i for i in d["images"])
prims = [p for m in d["meshes"] for p in m["primitives"]]
counts = {
    attr: sum(attr in p["attributes"] for p in prims)
    for attr in ["NORMAL", "TEXCOORD_0", "TEXCOORD_1"]
}
assert all(
    "TEXCOORD_0" in p["attributes"]
    for p in prims
    if d["materials"][p["material"]]["name"] in textures
)
report = {
    "bytes": len(data),
    "sha256": digest(src),
    "max_error_m": max(distances.values()),
    "unchanged": len(distances),
    "primitives": len(prims),
    "attributes": counts,
    "materials": list(mats),
    "textures": sorted(textures),
    "extensions": d.get("extensionsUsed", []),
    "images": len(d["images"]),
}
for file in ["project-save.blend", "main.blend"]:
    if not (out / file).exists():
        continue
    blend = (out / file).read_bytes()
    assert (
        b"Mech infill" in blend
        and b"A4.4 | Review lights only" in blend
        and b"v4.4 | A27" in blend
    )
    for name in textures:
        k = name[3:]
        path = (root / "v4.2" if k in ["wood", "tile", "floor_tile"] else v) / (
            k + (".png" if k in ["stove", "micro"] else ".jpg")
        )
        assert path.read_bytes() in blend, k
    report[file] = digest(out / file)
(out / "audit.json").write_text(json.dumps(report, indent=2))
print(report)
review = z / "review"
review.mkdir(exist_ok=True)
rows = []
for name in hold + [
    "Check_021_130",
    "Check_021_637",
    "Check_wet021_1866",
    "Check_021_402",
    "Check_021_809",
    "Check_021_635",
]:
    key = name.replace("Check_", "").split("_")
    paths = [
        cache / (key[0] + "_" + str(int(key[-1])) + ".png"),
        (
            out / ("prior44-" + name + ".png")
            if name.endswith(("809", "635"))
            else w / "final" / ("lit43-" + name + ".png")
        ),
        out / ("lit44-" + name + ".png"),
    ]
    panels = []
    for title, p in zip(["Capture", "v4.3", "v4.4"], paths, strict=True):
        im = cv2.imread(str(p))
        assert im.shape == (720, 1280, 3)
        panel = cv2.copyMakeBorder(
            im, 54, 0, 0, 0, cv2.BORDER_CONSTANT, value=(35, 31, 28)
        )
        cv2.putText(
            panel,
            title + "    /    " + name,
            (18, 37),
            0,
            0.9,
            (245, 245, 245),
            2,
            cv2.LINE_AA,
        )
        panels.append(panel)
    assert cv2.imwrite(str(review / (name + ".jpg")), im, [1, 97])
    row = np.hstack(panels)
    assert cv2.imwrite(str(out / (name + "-triple.jpg")), row, [1, 97])
    rows.append(cv2.resize(row, (1536, 310), interpolation=cv2.INTER_AREA))
assert cv2.imwrite(str(out / "triples.jpg"), np.vstack(rows), [1, 97])
