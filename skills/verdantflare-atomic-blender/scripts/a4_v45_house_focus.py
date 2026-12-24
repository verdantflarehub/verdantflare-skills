"""Plan door and closet views against the original A4 collision mesh and frozen route."""

import csv
import json
import sys
from pathlib import Path

import numpy as np

b = Path(sys.argv[1])
d = b / "fourth"
orig = b / "house4"
read = lambda p: json.loads(p.read_bytes())
route = read(orig / "route.json")
p = np.array([f["position"] for f in route])
norm = lambda a: a / np.linalg.norm(a, axis=-1, keepdims=True)
v = norm(np.array([f["target"] for f in route]) - p)
frames = np.array([f["world_from_camera"] for f in read(orig / "frames.json")]).reshape(
    -1, 4, 4
)
t = frames[42:, :3, 3]
u = -frames[42:, :3, 2]
col = read(b / "neutral/collision.json")
boxes = col["static"] + col["doors_ready"]
lo = np.array([z[1] for z in boxes])[:, [0, 2]]
hi = np.array([z[2] for z in boxes])[:, [0, 2]]


def safe(q):
    a = q[[0, 2]]
    return (
        np.linalg.norm(np.maximum(0, np.maximum(lo - a, a - hi)), axis=1).min() >= 0.18
    )


def inc(q, w):
    return (np.linalg.norm(p[:, None] - q, axis=-1) < 0.22) & (
        (v @ w.T) > np.cos(np.deg2rad(16))
    )


before = inc(t, u).sum(axis=1)
coverage = before.copy()
focus = np.r_[114:133, 150:181]
need = np.zeros(len(p), int)
need[focus] = 4
need[[122, 162, 172]] = 7
candidates = []
for i in focus:
    right = norm(np.cross(v[i], [0, 1, 0]))
    for j, (h, lat, yaw, pitch) in enumerate(
        [
            (0.13, 0, -0.06, -0.08),
            (-0.14, 0, 0.065, 0.1),
            (0.045, 0.096, -0.115, 0.04),
            (-0.04, -0.093, 0.115, -0.04),
            (0.08, 0.058, 0.072, 0.077),
            (-0.085, -0.046, -0.065, -0.08),
            (0.155, -0.055, 0.035, -0.09),
            (-0.15, 0.055, -0.025, 0.075),
        ]
    ):
        pos = p[i] + right * lat + [0, h, 0]
        view = norm(v[i] + yaw * right + [0, pitch, 0])
        if safe(pos):
            candidates.append((pos, view, i))
hits = inc(np.stack([c[0] for c in candidates]), np.stack([c[1] for c in candidates]))
new = []
while np.any(need > coverage):
    votes = hits.T @ np.maximum(0, need - coverage)
    j = int(votes.argmax())
    if votes[j] == 0:
        break
    new.append(candidates[j])
    coverage += hits[:, j]
    hits[:, j] = False
for i in [122, 162, 172]:
    print(i, p[i], before[i], coverage[i])
print(
    "target",
    len(focus),
    "min",
    min(before[focus]),
    min(coverage[focus]),
    "below",
    sum(before < need),
    sum(coverage < need),
    "added",
    len(new),
)


def pose(q, w):
    return q[[0, 2, 1]].tolist() + (q + w)[[0, 2, 1]].tolist()


x = [{"index": i, "pose": pose(p[i], v[i]), "diagnostic": True} for i in [166, 274]]
for q, w, i in new:
    assert np.linalg.norm(frames[:42, :3, 3] - q, axis=1).min() > 0.005
    x.append({"index": int(i), "pose": pose(q, w), "diagnostic": False})
(d / "extra-poses.json").write_text(json.dumps(x, indent=2))
with (d / "coverage.csv").open("w", newline="") as fp:
    writer = csv.writer(fp)
    writer.writerow(["index", "before", "after", "target"])
    for i in focus:
        writer.writerow([i, before[i], coverage[i], need[i]])
