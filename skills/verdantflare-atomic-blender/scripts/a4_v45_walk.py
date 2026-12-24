"""Rebuild door collision proxies, test contact and flood-fill the 2 cm grid."""

import collections
import json
import math
import pathlib
import re
import sys

import numpy as np
import trimesh
from scipy.spatial import ConvexHull, cKDTree

d = pathlib.Path(sys.argv[1])
out = d.parent / "v4.5"
c = json.loads((d / "draft/collision.json").read_bytes())
targets = json.loads((d / "walk.json").read_bytes())["targets_xz"]
targets.update(hallA=[2.6, 4.9], hallB=[7, 5])


def run(items):
    a = [bytearray(565) for _ in range(558)]
    for r in range(80, 546):
        a[r][11:553] = bytes([1]) * 542
    for r in range(17, 90):
        a[r][226:540] = bytes([1]) * 314

    def cell(x, z):
        return round(x * 50), round((z + 1.4) * 50)

    for name, (x, _, z), (X, _, Z) in items:
        l, t = cell(x - 0.2, z - 0.2)
        r, b = cell(X + 0.2, Z + 0.2)
        for j in range(max(t, 0), min(b + 1, 558)):
            for i in range(max(l, 0), min(r + 1, 565)):
                a[j][i] = 0
    p = cell(4.7, 9.1)
    q = collections.deque([p])
    seen = {p}
    while q:
        x, y = q.popleft()
        for k in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if a[k[1]][k[0]] and k not in seen:
                seen.add(k)
                q.append(k)
    return {k: cell(*v) in seen for k, v in targets.items()}


m = trimesh.load_scene(sys.argv[1] + "/final/scene.glb", process=False)

angles = {
    "Guest": (1.748, 4.517, -146, -175),
    "Bedroom B": (7.711, 5.425, 8, 10),
    "Bath B": (9.165, 5.285, 172, 161),
    "Closet B": (10.175, 7.767, -94, -77),
}
boxes = {}
for n in m.graph.nodes_geometry:
    T, k = m.graph[n]
    v = m.geometry[k].copy().apply_transform(T).vertices
    for h, (x, z, old, new) in angles.items():
        if n.split(".")[0] == "41 " + h:
            v = trimesh.transform_points(
                v,
                trimesh.transformations.rotation_matrix(
                    np.deg2rad(new - old), [0, 1, 0], [x, 0, z]
                ),
            )
    if n.startswith(("41 balcony door", "41 door transom", "41 terrace lever")):
        v = trimesh.transform_points(
            v,
            trimesh.transformations.rotation_matrix(
                -np.pi / 2, [0, 1, 0], [4.4195, 0, 0.147]
            ),
        )
    boxes[n] = np.array(v)

target = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else out / "cal"
scene = trimesh.load_scene(target / "scene.glb", process=False)
tree = cKDTree(scene.to_geometry().vertices)


def group(n):
    if re.fullmatch(r"41 ((Bedroom|Bath|Closet) [AB]|Guest)", n.split(".")[0]):
        return n.split(".")[0]
    if n.startswith(("41 balcony door", "41 door transom", "41 terrace lever")):
        return "balcony"


def hit(v, q, k):
    # Test every candidate triangle against the oriented door part.
    tri = q[m.geometry[m.graph[k][1]].faces]
    a, b = extent(v)
    tri = tri[np.all((tri.max(1) > a + 0.00001) & (tri.min(1) < b - 0.00001), axis=1)]
    if not len(tri):
        return False
    u = axes(v)[0]
    R = np.array([[u[0], 0, -u[1]], [0, 1, 0], [u[1], 0, u[0]]])
    l, h = extent(v @ R)
    t = tri @ R - (l + h) / 2
    e = t - np.roll(t, 1, axis=1)
    dirs = np.concatenate(
        [
            np.broadcast_to(np.eye(3), e.shape),
            np.cross(e[:, 0], e[:, 1])[:, None, :],
            np.cross(e[:, :, None, :], np.eye(3)).reshape(len(e), 9, 3),
        ],
        axis=1,
    )
    size = np.linalg.norm(dirs, axis=2)
    p = t @ dirs.transpose(0, 2, 1)
    radius = np.abs(dirs) @ ((h - l) / 2 - 0.00001)
    return np.any(
        np.all((size < 1e-10) | ((p.min(1) < radius) & (p.max(1) > -radius)), axis=1)
    )


def axes(a):
    return ConvexHull(a[:, [0, 2]]).equations[:, :2]


def extent(a):
    return np.array([a.min(0), a.max(0)])


bounds = {n: extent(v) for n, v in boxes.items()}
issues = []
errors = {}
doors = [
    r for r in c["doors_ready"] if not r[0].startswith("41 ") and r[0] != "balcony"
]
for n, v in boxes.items():
    if not group(n):
        continue
    errors[n] = float(tree.query(v)[0].max())
    for k, q in boxes.items():
        if group(k) == group(n):
            continue
        a, b = bounds[n]
        l, h = bounds[k]
        if np.any(b <= l + 0.00001) or np.any(h <= a + 0.00001):
            continue
        r = np.vstack((axes(v), axes(q))).T
        A = v[:, [0, 2]] @ r
        B = q[:, [0, 2]] @ r
        if np.minimum(A.max(0) - B.min(0), B.max(0) - A.min(0)).min() > 0.00001 and hit(
            v, q, k
        ):
            issues.append([n, k])
    if v[:, 1].max() < 0.15 or v[:, 1].min() > 1.85:
        continue
    a, b = extent(v)
    axis = 0 if b[0] - a[0] > b[2] - a[2] else 2
    count = max(1, math.ceil((b[axis] - a[axis]) / 0.025))
    left = v[v[:, axis] <= (a[axis] + b[axis]) / 2]
    right = v[v[:, axis] > (a[axis] + b[axis]) / 2]
    if "terrace lever" in n or count < 3:
        count = 1
    for j in range(count):
        lo, hi = a.copy(), b.copy()
        if count > 1:
            lo = np.minimum(
                *[
                    left.min(0) * (1 - t) + right.min(0) * t
                    for t in (j / count, (j + 1) / count)
                ]
            )
            hi = np.maximum(
                *[
                    left.max(0) * (1 - t) + right.max(0) * t
                    for t in (j / count, (j + 1) / count)
                ]
            )
        doors.append([n + "#" + str(j), lo.tolist(), hi.tolist()])
c["doors_ready"] = doors
report = {
    "reach": run(c["static"] + doors),
    "issues": issues,
    "max_error_m": max(errors.values()),
    "targets": targets,
}
print(
    report["reach"],
    len(issues),
    issues[:6],
    sorted(errors.items(), key=lambda r: -r[1])[:3],
)
for path, data in [("collision", c), ("walk", report)]:
    ((target if len(sys.argv) > 2 else out) / (path + ".json")).write_text(
        json.dumps(data)
    )
