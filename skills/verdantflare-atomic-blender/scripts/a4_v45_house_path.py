"""Measure path coverage, reserve independent walk views, and generate neutral mirror Cycles batches."""

import csv
import json
import math
import sys
from pathlib import Path

import numpy as np

base = Path(sys.argv[1])
d = base / "house4"
d.mkdir(exist_ok=True)
route = json.loads(Path(sys.argv[2]).read_bytes())
(d / "route.json").write_text(json.dumps(route))


def norm(x):
    return x / np.linalg.norm(x, axis=-1, keepdims=True)


p = np.array([f["position"] for f in route])
v = norm(np.array([f["target"] for f in route]) - p)
old = json.loads((base / "house/cameras.json").read_bytes()) + json.loads(
    (base / "house/additional.json").read_bytes()
)
col = json.loads((base / "neutral/collision.json").read_bytes())
boxes = col["static"] + col["doors_ready"]
lo = np.array([b[1] for b in boxes])[:, [0, 2]]
hi = np.array([b[2] for b in boxes])[:, [0, 2]]


def clearance(pts):
    a = pts[:, None, [0, 2]]
    return np.linalg.norm(np.maximum(0, np.maximum(lo - a, a - hi)), axis=-1)


ds = clearance(p)
print("clip", ds.min(), (ds.min(1) < 0.2).sum())
path = np.vstack([p[:-1] * (1 - u) + p[1:] * u for u in np.arange(0, 1.01, 0.1)])
print("segments", clearance(path).min())
bad = [0, 108, 162, 189, 324, 378, 405]
held = sorted(set(np.linspace(0, 539, 23).round().astype(int).tolist() + bad))


def analyze(cams, tag):
    rows = [f for f in cams if f["kind"] != "held"]
    a = np.array([f["pose"] for f in rows])
    pos = a[:, [0, 2, 1]]
    vec = norm(a[:, [3, 5, 4]] - pos)
    dist = np.linalg.norm(p[:, None] - pos, axis=-1)
    angle = np.degrees(np.arccos(np.clip(v @ vec.T, -1, 1)))
    cost = np.maximum(dist / 0.26, angle / 20)
    nearest = dist.argmin(1)
    best = cost.argmin(1)
    with (d / (tag + ".csv")).open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "frame",
                "near_index",
                "near_m",
                "near_deg",
                "best_index",
                "best_m",
                "best_deg",
                "clearance_m",
                "obstacle",
                "held",
            ]
        )
        for i, (j, k) in enumerate(zip(nearest, best)):
            b = ds[i].argmin()
            w.writerow(
                [
                    i,
                    j,
                    dist[i, j],
                    angle[i, j],
                    k,
                    dist[i, k],
                    angle[i, k],
                    ds[i, b],
                    boxes[b][0],
                    int(i in held),
                ]
            )
            if i in bad:
                print(
                    i,
                    *np.round(
                        [dist[i, j], angle[i, j], dist[i, k], angle[i, k], ds[i, b]], 3
                    ),
                    boxes[b][0],
                )
    print(
        tag,
        len(rows),
        "gap",
        int((cost.min(1) > 1).sum()),
        "p50 p90 max",
        np.percentile(cost.min(1), [50, 90, 100]),
    )
    return cost.min(1)


score = analyze(old, "before")
print(held)


def cam(k, kind, xyz, t, **kw):
    return dict(
        room=k,
        kind=kind,
        pose=[float(xyz[q]) for q in (0, 2, 1)] + [float(t[q]) for q in (0, 2, 1)],
        **kw,
    )


cams = old[:11].copy()
mir = []
for k, x, wall in [("A", 1.42, 0.198), ("B", 9.87, 11.062)]:
    cams.append(cam("mirror" + k, "held", [x, 1.65, 5.58], [wall, 1.58, 5.86]))
    for j in range(24):
        z = 5.13 + 1.39 * (j % 8) / 7
        t = [wall, 1.42 + 0.16 * (j % 3), 5.77 + 0.47 * math.cos(j * 1.45)]
        q = [
            x + (0.15 if k == "A" else -0.15) * math.cos(j),
            [1.26, 1.55, 1.83][j // 8],
            z,
        ]
        if clearance(np.array([q])).min() < 0.15:
            q[0] = x
        mir.append(cam("mirror" + k, "mirror", q, t))
for i in held:
    cams.append(cam(f"walk{i:03d}", "held", p[i], p[i] + v[i], index=i))
assert len(cams) == 42
# Cover the exact unmodified trajectory, sampling both sides of turns at different heights.
idx = []
gap = score.copy()
while gap.max() > 0.56:
    i = int(gap.argmax())
    idx.append(i)
    a = np.degrees(np.arccos(np.clip(v @ v[i], -1, 1)))
    gap = np.minimum(gap, np.maximum(np.linalg.norm(p - p[i], axis=1) / 0.26, a / 20))
print("route planned", len(idx))
for i in sorted(idx):
    j = len(cams)
    pos = p[i] + [0, 0.064 if j % 2 else -0.067, 0]
    t = pos + v[i] + [0, 0.034 * math.cos(j * 0.81), 0]
    cams.append(cam("route", "pass", pos, t, index=i))
for i in bad:
    for side in [-1, 1]:
        j = max(0, min(539, i + side))
        q = p[j] + [0, 0.14 * side, 0]
        cams.append(cam("route", "turn", q, q + v[i] + [0, -0.105 * side, 0], index=i))
for j in range(18):
    z = -0.83 if j % 2 else -0.18
    q = [4.89 + (j % 9) * 0.64, [0.79, 1.22, 1.78][j % 3], z]
    cams.append(
        cam("balcony", "rail", q, [q[0] + 0.41 * math.sin(j * 1.6), 1.13, -1.31])
    )
cams += mir
print("new", len(cams))
# Retain room, detail and doorway views. Thin the redundant room orbits, not original held views.
rest = [f for j, f in enumerate(old[11:]) if not (f["kind"] == "room" and j % 3 == 1)]
cams += rest
gap = analyze(cams, "after")
print("total", len(cams), "max dist/angle ratio", gap.max())
(d / "cameras.json").write_text(json.dumps(cams))
d = Path(sys.argv[1]) / "house4"
cams = json.loads((d / "cameras.json").read_bytes())
r = Path(sys.argv[3])
p = r / "payload"
p.mkdir(parents=True, exist_ok=True)
s = Path(sys.argv[4]).read_bytes().decode()
s = s.replace(
    "# Keep real mirrors and transmission. Native RGB already includes cabinet contents and world.",
    """# Training-only neutral satin reflection, no sharp virtual image.
mirror=bpy.data.materials['V4_mirror']
mirror.use_nodes=True
tree=mirror.node_tree
pr=tree.nodes.new('ShaderNodeBsdfPrincipled')
pr.inputs['Base Color'].default_value=(.57,.57,.57,1)
pr.inputs['Metallic'].default_value=.68
pr.inputs['Roughness'].default_value=.48
tree.links.new(pr.outputs[0],next(n for n in tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output).inputs[0])
""",
)
s = (
    s.replace(
        "W=1920",
        """iswalk=j in range(13,287)
            W=1280 if iswalk else 1920
            focal=.5*W if not iswalk else .5*(W*9/16)/math.tan(math.radians(32.5))
            cam.data.lens=focal*36/W""",
    )
    .replace("intrinsics=[W//2,0,W//2,0,W//2,", "intrinsics=[focal,0,W//2,0,focal,")
    .replace("j<11", "j<42")
    .replace("key='house%03d'", "key='full%03d'")
)
for g in range(12):
    items = cams[g * 66 : g * 66 + 66]
    body = (
        s[: s.index("cams=[")]
        + "cams="
        + repr([f["pose"] for f in items])
        + "\n"
        + s[s.index("startidx=0") :]
    )
    body = (
        body.replace("startidx=0", f"startidx={g * 66}")
        .replace("len(frames)<66", f"len(frames)<{len(items)}")
        .replace("len(frames)==66", f"len(frames)=={len(items)}")
    )
    compile(body, "batch", "exec")
    (p / f"part{g}.py").write_bytes(body.encode())
