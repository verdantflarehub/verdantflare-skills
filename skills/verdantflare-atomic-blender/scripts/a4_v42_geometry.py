"""Check world-space triangles, including strict edge crossings across distinct nodes."""

import json
import sys
from pathlib import Path

import numpy as np
import trimesh

out = Path(sys.argv[1])
scene = trimesh.load_scene(
    Path(sys.argv[2]) if len(sys.argv) > 2 else out / "scene.glb", process=False
)
tri = []
labels = []
bounds = []
issues = {}
flipped = 0
for name in scene.graph.nodes_geometry:
    M, k = scene.graph[name]
    m = scene.geometry[k].copy()
    normals = m.vertex_normals.copy()
    m.apply_transform(M)
    dot = (m.face_normals * (normals[m.faces].mean(1) @ M[:3, :3].T)).sum(1)
    flipped += int((dot < -0.01).sum())
    tri.append(m.triangles)
    labels.append(name)
    bounds.append(m.bounds)
    m.merge_vertices(merge_tex=True, merge_norm=True)
    if m.is_watertight and m.volume < 0:
        issues[name] = "negative volume"
bounds = np.array(bounds)
pairs = []
cross = []


def hit(a, b):
    p = a
    e = np.roll(p, -1, axis=1) - p
    u, v = b[:, 1] - b[:, 0], b[:, 2] - b[:, 0]
    n = np.cross(u, v)
    off = p - b[:, :1, :]
    den = (e * n[:, None, :]).sum(2)
    t = -(off * n[:, None, :]).sum(2) / np.where(abs(den) > 1e-14, den, 1)
    ok = (t > 1e-5) & (t < 1 - 1e-5) & (abs(den) > 1e-14)
    idx, j = np.where(ok)
    r = off[idx, j] + e[idx, j] * t[idx, j, None]
    nn = n[idx]
    norm = (nn * nn).sum(1)
    f = (np.cross(r, v[idx]) * nn).sum(1)
    g = (np.cross(u[idx], r) * nn).sum(1)
    return np.any((f > 1e-6 * norm) & (g > 1e-6 * norm) & (f + g < 0.999999 * norm))


tb = [(t.min(1), t.max(1)) for t in tri]
for i, (mn, mx) in enumerate(bounds):
    for j in np.flatnonzero(
        (np.minimum(mx, bounds[:i, 1]) - np.maximum(mn, bounds[:i, 0]) > 1e-5).all(1)
    ):
        pair = [labels[i], labels[j]]
        pairs.append(pair)
        a, b = (i, j) if len(tri[i]) <= len(tri[j]) else (j, i)
        for start in range(0, len(tri[a]), 64):
            l, h = (p[start : start + 64, None, :] for p in tb[a])
            x, y = np.where(((h >= tb[b][0]) & (l <= tb[b][1])).all(2))
            if not len(x):
                continue
            A, B = tri[a][x + start], tri[b][y]
            if hit(A, B) or hit(B, A):
                cross.append(pair)
                break
t = np.concatenate(tri)
v = np.round(t, 6)
ids = np.unique(v.reshape(-1, 3), axis=0, return_inverse=True)[1].reshape(-1, 3)
dup = len(t) - len(np.unique(np.sort(ids, axis=1), axis=0))
summary = {
    "bounds": scene.bounds.tolist(),
    "triangles": len(t),
    "duplicate_triangles_1um": dup,
    "normal_disagreement": flipped,
    "negative": issues,
    "positive_aabb_pairs": len(pairs),
    "strict_crossings": len(cross),
    "soffit_candidates": [p for p in pairs if "Soffit" in str(p)],
}
print(summary, flush=True)
print(cross[:6])
summary["crossing_nodes"] = cross
(out / ("geometry-v41.json" if len(sys.argv) > 2 else "geometry.json")).write_text(
    json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf8"
)
