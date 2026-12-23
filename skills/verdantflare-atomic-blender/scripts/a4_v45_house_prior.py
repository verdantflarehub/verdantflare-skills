"""Create a training-only surface prior without changing the delivered mesh or its bounds."""

import json
import struct
import sys
from pathlib import Path

import numpy as np

d = Path(sys.argv[1])
raw = (d / "neutral/scene.glb").read_bytes()
n = struct.unpack_from("<I", raw, 12)[0]
g = json.loads(raw[20 : 20 + n])
buf = raw[28 + n :]
assert g["buffers"][0]["byteLength"] <= len(buf) and len(buf) % 4 == 0
# Training only. Give the exterior window planes a surface prior within unchanged AABB.
pts = []
for axis, val in [
    (2, -1.17),
    (2, -1.085),
    (0, 10.965),
    (0, 0.15),
    (1, 2.78),
    (1, 0.035),
]:
    a = np.array([0.0, -0.14, -1.30])
    b = np.array([11.26, 2.99, 1.25])
    if axis == 2:
        b[2] = 9.67
    if axis in (0, 1):
        b[2] = 0.04
    a[axis] = b[axis] = val
    i, j = [k for k in range(3) if k != axis]
    u = a.copy()
    u[i] = b[i]
    v = a.copy()
    v[j] = b[j]
    pts.extend([a, u, b, a, b, v])
pos = np.array(pts, dtype="<f4")
g["bufferViews"].append(
    {"buffer": 0, "byteOffset": len(buf), "byteLength": pos.nbytes, "target": 34962}
)
g["accessors"].append(
    {
        "bufferView": len(g["bufferViews"]) - 1,
        "componentType": 5126,
        "count": len(pts),
        "type": "VEC3",
        "min": pos.min(0).tolist(),
        "max": pos.max(0).tolist(),
    }
)
g["meshes"].append(
    {"primitives": [{"attributes": {"POSITION": len(g["accessors"]) - 1}, "mode": 4}]}
)
g["nodes"].append({"name": "Training window prior", "mesh": len(g["meshes"]) - 1})
g["scenes"][g.get("scene", 0)]["nodes"].append(len(g["nodes"]) - 1)
buf += pos.tobytes()
g["buffers"][0]["byteLength"] = len(buf)
j = json.dumps(g, separators=(",", ":")).encode()
j += b" " * (-len(j) % 4)
out = (
    struct.pack("<4sIII4s", b"glTF", 2, 28 + len(j) + len(buf), len(j), b"JSON")
    + j
    + struct.pack("<I4s", len(buf), b"BIN\x00")
    + buf
)

dest = Path(sys.argv[2])
if dest.exists() and dest.read_bytes() != out:
    raise FileExistsError(dest)
dest.write_bytes(out)
