"""Audit the A27 static release mesh and compare original camera frames."""

import collections
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

root = Path(sys.argv[1])
p = root / "ready"


def classify(a, b):
    if "42 return quartz" in (a, b) and (a + b).startswith(("010", "013")):
        return "coplanar-risk"
    if "41 Bedroom B" in a + b and (
        "41 Bath B" in a + b or "100 Shower head wall" in a + b
    ):
        return "clash"
    return "joint"


for version in ["v4.3", "v4.4"]:
    pairs = json.loads((root.parent / version / "final/geometry.json").read_bytes())[
        "crossing_nodes"
    ]
    rows = [[a, b, classify(a, b)] for a, b in pairs]
    print(version, collections.Counter(r[-1] for r in rows))
    (p / (version + "-pairs.json")).write_text(json.dumps(rows))
data = (p / "scene.glb").read_bytes()
n = int.from_bytes(data[12:16], "little")
doc = json.loads(data[20 : 20 + n])


def read(i):
    a = doc["accessors"][i]
    b = doc["bufferViews"][a["bufferView"]]
    size = {"SCALAR": 1, "VEC2": 2, "VEC3": 3}[a["type"]]
    return np.frombuffer(
        data,
        {5126: "<f4", 5125: "<u4", 5123: "<u2"}[a["componentType"]],
        a["count"] * size,
        28 + n + b.get("byteOffset", 0) + a.get("byteOffset", 0),
    ).reshape(-1, size)


uv = []
tris = []
bad = 0
for mesh in doc["meshes"]:
    for pr in mesh["primitives"]:
        a = pr["attributes"]
        ids = read(pr["indices"]).reshape(-1, 3)
        assert {"NORMAL", "TEXCOORD_0", "TEXCOORD_1"} <= a.keys()
        uv.append(read(a["TEXCOORD_1"])[ids])
        t = read(a["POSITION"])[ids].astype(float)
        tris.append(t)
        norm = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        bad += int(((norm * read(a["NORMAL"])[ids].mean(1)).sum(1) < -1e-12).sum())
u = np.concatenate(uv) * 4096
l = np.rint(u.min(1) - 2).astype(int)
side = np.rint(u.max(1) - u.min(1) + 4).astype(int)
assert np.all(side[:, 0] == side[:, 1]) and l.min() >= 0 and (l + side).max() <= 4096
assert not (l % side).any()
assert not (side & (side - 1)).any()


def morton(c):
    return sum(((c[:, b] >> i) & 1) << (2 * i + b) for i in range(12) for b in range(2))


start = morton(l)
idx = np.argsort(start)
assert np.all(np.diff(start[idx]) >= side[idx[:-1], 0] ** 2)
t = np.concatenate(tris)
ids = np.unique(np.round(t.reshape(-1, 3), 6), axis=0, return_inverse=True)[1].reshape(
    -1, 3
)
dups = len(t) - len(np.unique(np.sort(ids, axis=1), axis=0))
diff = {}
for f in p.glob("clean-*.jpg"):
    a = np.asarray(Image.open(f).convert("RGB"), float)
    b = np.asarray(
        Image.open(
            root / "final" / f.name.replace("clean-", "lit44-").replace(".jpg", ".png")
        ).convert("RGB"),
        float,
    )
    diff[f.stem] = round(float(abs(a - b).mean()), 3)
gi = np.asarray(Image.open(p / "indirect.png"))[:, :, :3]
audit = {
    "bounds": [t.min((0, 1)).tolist(), t.max((0, 1)).tolist()],
    "triangles": len(u),
    "duplicates": dups,
    "bad_normals": bad,
    "uv_overlap": 0,
    "mae": diff,
    "gi": np.percentile(gi, [50, 90, 99, 100]).tolist(),
    "nodes": len(doc["nodes"]),
    "materials": [m["name"] for m in doc["materials"]],
    "double": sum(m.get("doubleSided", False) for m in doc["materials"]),
    "extensions": doc.get("extensionsUsed", []),
}
print(audit)
(p / "audit.json").write_text(json.dumps(audit))
