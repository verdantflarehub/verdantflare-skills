"""A4 060 lighting, route and collision checks. Pass v4.5 and a fresh output directory.
Requires the Stage partition_scene module, numpy, opencv-python and embreex.
"""

import json
import math
import sys
from pathlib import Path

import cv2 as c
import numpy as np
from embreex import mesh_construction, rtcore_scene
from partition_scene import array, read_glb


def read(file):
    return json.loads(file.read_bytes())


def dump(file, data):
    file.write_text(json.dumps(data, indent=2))


base, o = map(Path, sys.argv[1:])
o.mkdir(exist_ok=False, parents=True)
col = read(base / "wall051/collision.json")
boxes = [(n, l, h) for n, l, h in col["static"] + col["doors_ready"] if h[1] > 0.06 and l[1] < 1.9]
r = read(base / "real059/c/rig.json")
for a in r["lights"]:
    k = a["light_id"]
    if k.startswith("panel"):
        i = int(k[5:])
        if i in (5, 6, 12, 21, 22):
            a["kelvin"] = 4175
        if i in (5, 6, 21):
            a["luminous_intensity_cd"] *= 1.26
        if 13 <= i <= 20:
            a.update(kelvin=4500, tint_rgb=[1, 1, 1])
            a["luminous_intensity_cd"] *= 1.95 if i >= 19 else 1.33 if i <= 15 else 1.14
    if k in ("anchor0", "anchor2"):
        a["kelvin"] = 4900
        a["luminous_intensity_cd"] *= 1.85 if k == "anchor0" else 1.48
    if k.startswith("strip"):
        a["kelvin"] = 3980
dump(o / "rig.json", r)
keys = [[4.7, 9.1, 20, -3]]
raw = [keys[0]] * 24
marks = {}


def go(x, z, yaw, pitch=-3, seconds=0):
    prev = keys[-1]
    v = [x, z, yaw, pitch]
    n = math.ceil(
        24
        * max(
            seconds,
            np.hypot(x - prev[0], z - prev[1]) / 0.83,
            abs(yaw - prev[2]) / 32,
            abs(pitch - prev[3]) / 6,
        )
    )
    if n:
        raw.extend(np.linspace(prev, v, n + 1)[1:])
    keys.append(v)


def rest(name, t=1.1):
    marks[name] = len(raw) - 1
    raw.extend([keys[-1]] * round(24 * t))


def turn(angle):
    go(*keys[-1][:2], angle)


go(4.58, 8.42, 42, -3.8)
rest("Kitchen")
go(4.58, 7.71, 60, -3.8)
rest("Island")
go(4.58, 6.5, 12)
go(4.61, 5.38, -24)
go(4.53, 4.94, -78)
go(3.4, 4.94, -83)
go(2.68, 4.94, -32)
go(2.66, 4.18, -12)
go(2.42, 3.12, -8)
rest("Bed A")
go(2.13, 2.28, -3)
rest("View A")
go(2.66, 4.15, -14)
go(2.68, 4.94, -67)
go(1.42, 4.94, -109)
go(1.37, 5.34, -154)
rest("Bath A", 0.8)
go(1.37, 5.95, -100, -3.8)
rest("Basin A", 1.5)
go(1.36, 6.63, -60)
turn(14)
go(1.43, 5.02, 78)
go(2.68, 4.94, 89)
go(4.62, 4.9, 70)
rest("Living", 0.6)
go(7.23, 4.91, 89)
go(8.03, 4.87, 34)
go(8.08, 3.79, 20)
go(8.64, 2.96, 12)
rest("Bed B")
go(9.05, 2.15, 6)
rest("View B")
go(8.85, 4.1, 12)
go(8.91, 4.73, 64)
go(9.95, 4.86, 116)
go(9.81, 5.34, 154)
rest("Bath B", 0.8)
go(9.68, 5.85, 100, -3.8)
rest("Basin B", 1.5)
go(9.78, 6.64, 57)
turn(-19)
go(9.89, 4.87, -83)
go(8.88, 4.71, -90)
go(8.42, 4.60, -90)
go(7.98, 4.93, -90)
go(6.52, 4.91, -86)
go(5.3, 4.91, -40)
go(5.16, 3.69, 2)
rest("Window")
go(4.6, 1.3, -6)
go(4.57, 0.16, 0)
go(4.62, -0.61, 21)
go(5.65, -0.61, 50, seconds=1.5)
go(6.6, -0.61, 55)
rest("Terrace", 2)
w = np.convolve(np.ones(21) / 21, np.ones(21) / 21)
P = np.stack([np.convolve(np.pad(t, 20, mode="edge"), w, "valid") for t in np.array(raw).T], 1)
x, z, ang, pitch = P.T
envelope = np.linalg.norm(np.gradient(P[:, :2], axis=0), axis=1) * 24 / 0.83
phase = np.arange(len(P)) * 2 * np.pi * 1.8 / 24
height = 1.55 + 0.006 * envelope * np.sin(phase)
pitch += 0.045 * envelope * np.cos(phase)
speed = np.linalg.norm(np.diff(P[:, :2], axis=0), axis=1) * 24
spin = np.diff(ang) * 24
acc = np.diff(spin) * 24
print(len(x), len(x) / 24, speed.max(), abs(spin).max(), abs(acc).max())
l = np.array([v[1] for v in boxes])[:, [0, 2]]
h = np.array([v[2] for v in boxes])[:, [0, 2]]
dist = []
which = []
for k in range(0, len(P), 32):
    pt = P[k : k + 32, None, :2]
    d = np.linalg.norm(np.maximum(0, np.maximum(l - pt, pt - h)), axis=-1)
    dist.extend(d.min(1))
    which.extend(d.argmin(1))
dist = np.array(dist)
for j in np.where((dist <= np.roll(dist, 1)) & (dist < np.roll(dist, -1)) & (dist < 0.27))[0][:24]:
    print(j, round(dist[j], 3), P[j, :2].round(3), boxes[which[j]][0])
print("min", dist.min())
poses = []
for i, (X, Z, y, r) in enumerate(P):
    y, r = np.radians([-(y + 0.013) / 2, r / 2])
    poses.append(
        {
            "position_m": [X, height[i], Z],
            "rotation_xyzw": [
                np.cos(y) * np.sin(r),
                np.sin(y) * np.cos(r),
                -np.sin(y) * np.sin(r),
                np.cos(y) * np.cos(r),
            ],
            "sensor_width_mm": 36,
            "sensor_height_mm": 20.25,
            "focal_length_mm": 16.681081193076363,
            "clip_near_m": 0.05,
            "clip_far_m": 200,
        }
    )
dump(o / "route.json", poses)
dump(
    o / "motion.json",
    {
        "marks": marks,
        "keys": keys,
        "count": len(P),
        "duration": len(P) / 24,
        "speed": speed.max(),
        "yaw": abs(spin).max(),
        "acc": abs(acc).max(),
        "clearance": dist.min(),
        "nearest": boxes[which[dist.argmin()]][0],
        "frame": int(dist.argmin()),
    },
)
im = np.full((1120, 1130, 3), 248, np.uint8)
for n, l, h in boxes:
    c.rectangle(
        im,
        (round(l[0] * 100), round(l[2] * 100 + 140)),
        (round(h[0] * 100), round(h[2] * 100 + 140)),
        (85, 85, 85),
        -1,
    )

for i in range(1, len(P)):
    c.line(
        im,
        (round(x[i - 1] * 100), round(z[i - 1] * 100 + 140)),
        (round(x[i] * 100), round(z[i] * 100 + 140)),
        (160, 117, 0),
        4,
        16,
    )
for i in range(24, len(P), 72):
    pt = (round(x[i] * 100), round(z[i] * 100 + 140))
    t = math.radians(ang[i])
    c.arrowedLine(
        im,
        pt,
        (pt[0] + round(27 * math.sin(t)), pt[1] - round(27 * math.cos(t))),
        (65, 147, 185),
        2,
        16,
        tipLength=0.35,
    )
for k, i in marks.items():
    pt = (round(x[i] * 100), round(z[i] * 100 + 140))
    c.circle(im, pt, 7, (30, 95, 230), -1, 16)
    label = f"{k} {i / 24:.1f}s"
    loc = (pt[0] + 10, pt[1] - 12)
    for ink, width in [((255, 255, 255), 5), ((38, 40, 44), 1)]:
        c.putText(im, label, loc, 0, 0.52, ink, width, 16)
c.imwrite(str(o / "plan.png"), im)
im = np.full((800, 1600, 3), 248, np.uint8)
for j, (ar, label, lim) in enumerate(
    [(speed, "Travel  m/s", 1.1), (abs(spin), "Pan  deg/s", 45), (abs(acc), "Acceleration  deg/s^2", 60)]
):
    b = 238 + j * 255
    c.putText(im, label, (70, b - 201), 0, 0.68, (30, 45, 50), 2, 16)
    for u in range(0, len(P) // 24 + 1, 5):
        X = int(75 + u * 24 * 1490 / len(P))
        c.line(im, (X, b - 180), (X, b), (210, 210, 210))
        c.putText(im, str(u), (X - 7, b + 19), 0, 0.46, (50, 55, 60), 1, 16)
    for t in (0, 0.5, 1):
        Y = int(b - t * 180)
        c.line(im, (75, Y), (1565, Y), (190, 190, 195))
        c.putText(im, "%g" % (lim * t), (20, Y), 0, 0.48, (45, 50, 60), 1, 16)
    c.polylines(
        im,
        [np.stack([np.linspace(75, 1565, len(ar)), b - ar * 180 / lim], 1).astype("i")],
        False,
        (142, 96, 0),
        2,
        16,
    )
c.imwrite(str(o / "motion.png"), im)


d, b = read_glb(base / "real059/c/scene-ue.glb")
pp = read(o / "route.json")
P = np.array([p["position_m"] for p in pp])[:, [0, 2]]
segs = []
names = []
for pr in d["meshes"][0]["primitives"]:
    if d["materials"][pr["material"]]["name"] == "A36_exterior":
        continue
    t = array(d, b, pr["attributes"]["POSITION"])[array(d, b, pr["indices"]).reshape(-1, 3)].astype(float)
    t = t[(t[:, :, 1].min(1) <= 1.55) & (t[:, :, 1].max(1) >= 1.55)]
    for tri in t:
        pts = []
        for a1, b1 in zip(tri, np.roll(tri, -1, axis=0)):
            if (a1[1] > 1.55) != (b1[1] > 1.55):
                pts.append((a1 + (b1 - a1) * (1.55 - a1[1]) / (b1[1] - a1[1]))[[0, 2]])
        if len(pts) == 2:
            segs.append(pts)
            names.append(d["materials"][pr["material"]]["name"])
A, B = np.array(segs).transpose(1, 0, 2)
D = B - A
m = np.maximum(1e-20, (D * D).sum(1))


def calc(pts):
    distances = []
    which = []
    for i in range(0, len(pts), 32):
        v = pts[i : i + 32, None, :] - A
        r = v - D * np.clip((v * D).sum(2) / m, 0, 1)[:, :, None]
        q = (r * r).sum(2)
        distances.extend(np.sqrt(q.min(1)))
        which.extend(q.argmin(1))
    return np.array(distances), np.array(which)


dense = np.vstack([P[:-1] + k * np.diff(P, axis=0) / 8 for k in range(8)])
dist, who = calc(dense)
i = dist.argmin()
report = {
    "segments": len(A),
    "min": float(dist[i]),
    "frame": int(i % (len(P) - 1)),
    "material": names[who[i]],
    "bound": float(dist[i] - np.linalg.norm(np.diff(P, axis=0), axis=1).max() / 16),
}
print(report)
dump(o / "geometry.json", report)

assert (
    report["bound"] >= 0.25
    and 70 <= len(P) / 24 <= 90
    and speed.max() <= 0.9
    and abs(spin).max() <= 35
    and abs(acc).max() <= 60
)
tris = []
labs = []
for p in d["meshes"][0]["primitives"]:
    m = d["materials"][p["material"]]["name"]
    if m in ["V4_glass", "A36_exterior"]:
        continue
    x = array(d, b, p["attributes"]["POSITION"])[array(d, b, p["indices"]).reshape(-1, 3)]
    tris.append(x)
    labs.extend(
        [
            {
                "V4_wall": 1,
                "V4_door": 2,
                "V4_trim": 3,
                "V4_ceiling": 4,
                "V4_mirror": 5,
                "V4_wood": 6,
                "V4_carpet": 7,
            }.get(m, 8)
        ]
        * len(x)
    )
tri = np.vstack(tris)
labs = np.array(labs + [0])
scene = rtcore_scene.EmbreeScene()
mesh = mesh_construction.TriangleMesh(scene, tri)
W, H = 64, 36
v = np.array(
    [[x + 0.5 - W / 2, H / 2 - y - 0.5, -W * 16.681081193076363 / 36] for y in range(H) for x in range(W)]
)
pp = read(o / "route.json")
rays = []
pts = []
for t in pp:
    x, y, z, w = t["rotation_xyzw"]
    a = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    rays.append(v @ (np.eye(3) + 2 * w * a + 2 * a @ a).T)
    pts.append(t["position_m"])
ids = []
for j in range(0, len(pp), 40):
    ids.append(
        scene.run(
            np.repeat(np.float32(pts[j : j + 40]), W * H, axis=0), np.float32(rays[j : j + 40]).reshape(-1, 3)
        )
    )
idx = np.concatenate(ids).reshape(-1, H, W)
labels = labs[idx]
ratios = np.array([np.mean(labels == k, axis=(1, 2)) for k in (1, 2)]).T
norm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
axis = np.argmax(abs(norm), 1)
planes = np.r_[np.rint(tri[np.arange(len(tri)), 0, axis] * 1000).astype(int) + axis * 40000 + 10000, 0]
ratios[:, 0] = [
    np.unique(planes[row[mask == 1]], return_counts=True)[1].max(initial=0) / (H * W)
    for row, mask in zip(idx, labels)
]

runs = {}
for k, key in enumerate(("wall", "doors")):
    edges = np.flatnonzero(np.diff(np.r_[0, ratios[:, k] > 0.5, 0])).reshape(-1, 2)
    runs[key] = {
        "peak": ratios[:, k].max(),
        "runs": edges.tolist(),
        "max_frames": int(np.diff(edges, axis=1).max(initial=0)),
    }
    assert runs[key]["max_frames"] <= 24
dump(o / "coverage.json", runs)
np.savetxt(o / "coverage.csv", ratios, delimiter=",", header="max_wall,all_doors", fmt="%.6f")
