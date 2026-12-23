"""Audit a Route B pilot without cropping background points or regrading the screenshots."""

import gzip
import json
import struct
import sys
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image

out = Path(sys.argv[1])
root = out / "pilot"
raw = gzip.decompress((root / "scene.spz").read_bytes())
magic, version, n, sh, bits, flags, _ = struct.unpack_from("<III4B", raw)
assert magic == 0x5053474E and version == 2 and bits == 12
v = np.frombuffer(raw, dtype=np.uint8, count=n * 9, offset=16).reshape(n, 3, 3).astype(
    np.int32
) @ np.array([1, 256, 65536])
v = ((v + 8388608) % 16777216 - 8388608) / 2**bits
lo, hi = trimesh.load_scene(root / "scene.glb", process=False).bounds
r = np.linalg.norm(v - (lo + hi) / 2, axis=1)
radius = np.linalg.norm(hi - lo) * 0.85


def outside(e):
    return int(np.any((v < lo - e) | (v > hi + e), axis=1).sum())


report = {
    "glb": [lo.tolist(), hi.tolist()],
    "centers": [v.min(0).tolist(), v.max(0).tolist()],
    "count": n,
    "outside": outside(0),
    "outside_5cm": outside(0.05),
    "dome_radius_m": radius,
    "near_dome_10cm": int((abs(r - radius) < 0.1).sum()),
}


def read(path):
    return np.array(Image.open(path).convert("RGB"), dtype=float)


for j in (11, 12, 13):
    a = read(root / f"living{j}.png")
    b = read(out / "review" / f"pilot-{j}-realistic.jpg")
    report[str(j)] = {
        "cycles_avg": a.mean(),
        "viewer_avg": b.mean(),
        "jpg_psnr_db": 10 * np.log10(255**2 / np.mean((a - b) ** 2)),
    }
print(report)
(root / "bounds.json").write_text(json.dumps(report, indent=2))
light = {}
for path in sorted((out / "cal").glob("*.jpg")):
    if "_" in path.stem:
        continue
    a = read(path) @ np.array([0.2126, 0.7152, 0.0722])
    light[path.stem] = {
        "p01_med_p99": np.percentile(a, [1, 50, 99]).round(2).tolist(),
        "black": float((a <= 1).mean()),
        "white": float((a >= 254).mean()),
    }
    print(path.stem, light[path.stem])
(out / "cal/exposure.json").write_text(json.dumps(light, indent=2))
