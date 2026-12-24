"""Build a continuous metric walkthrough with 20 cm collision clearance."""

import collections
import json
import math
import sys
from pathlib import Path

import numpy as np

base = Path(sys.argv[1])
route = Path(sys.argv[2])
route.mkdir(exist_ok=True, parents=True)
c = json.loads((base / "neutral/collision.json").read_bytes())
walk = json.loads((base / "neutral/walk.json").read_bytes())["targets"]
grid = np.zeros((558, 565), bool)
grid[80:546, 11:553] = 1
grid[17:90, 226:540] = 1
for _, (x, _, z), (X, _, Z) in c["static"] + c["doors_ready"]:
    grid[
        max(0, round(50 * (z + 1.2))) : round(50 * (Z + 1.6)) + 1,
        max(0, round(50 * (x - 0.2))) : round(50 * (X + 0.2)) + 1,
    ] = 0
arr = np.argwhere(grid)[:, ::-1] / 50 - [0, 1.4]


def snap(x, z):
    return arr[np.argmin(np.sum((arr - [x, z]) ** 2, axis=1))]


def point(x, z):
    return tuple(np.rint((snap(x, z) + [0, 1.4]) * 50).astype(int))


def shortest(a, b):
    todo = collections.deque([a])
    parent = {a: None}
    while todo:
        x, z = u = todo.popleft()
        if u == b:
            break
        for dx, dz in [
            (1, 0),
            (-1, 0),
            (0, 1),
            (0, -1),
            (1, 1),
            (-1, 1),
            (1, -1),
            (-1, -1),
        ]:
            nx, nz = v = (x + dx, z + dz)
            if v not in parent and grid[nz, nx] and grid[z, nx] and grid[nz, x]:
                parent[v] = u
                todo.append(v)
    assert b in parent
    seq = []
    while b != a:
        seq.append(b)
        b = parent[b]
    return seq[::-1]


nodes = [
    (4.7, 9.1),
    (4.7, 6.85),
    (5.4, 6.9),
    (4.7, 5.04),
    (2.6, 4.9),
    (2, 2.5),
    (2.55, 4.84),
    (1.28, 6),
    (1.4, 8.6),
    (1.28, 6),
    (2.55, 4.84),
    (7, 5),
    (9, 2),
    (8.4, 4.87),
    (10, 6),
    (10, 8.6),
    (10, 6),
    (8.4, 4.87),
    (5, 5),
    (5, 2),
    (5, -0.6),
    (7.5, -0.6),
]
pts = [point(*nodes[0])]
for node in nodes[1:]:
    pts.extend(shortest(pts[-1], point(*node)))
q = np.array(pts) / 50 - [0, 1.4]
dist = np.r_[0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]


def at(t):
    return np.array([np.interp(t, dist, x) for x in q.T])


ts = np.linspace(0, dist[-1], 540)
ang = np.unwrap([math.atan2(*(at(t + 0.66) - at(t - 0.08))) for t in ts])
ang = np.convolve(np.pad(ang, (8, 8), mode="edge"), np.ones(17) / 17, mode="valid")
frames = []
for t, a in zip(ts, ang):
    x, z = at(t)
    frames.append(
        {"position": [x, 1.65, z], "target": [x + math.sin(a), 1.52, z + math.cos(a)]}
    )
(route / "route.json").write_text(json.dumps(frames))
print(len(frames), dist[-1])
