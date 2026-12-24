"""Build eight Studio Cycles batch scripts from an a4_v45_detail payload."""

import json
import math
import random
import sys
from pathlib import Path

import numpy as np

base = Path(sys.argv[1])
t = base / "house"
t.mkdir(exist_ok=True)
r = Path(sys.argv[3])
p = r / "payload"
p.mkdir(exist_ok=True, parents=True)
eye = json.loads((base / "neutral/eye.json").read_bytes())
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


cams = []


def put(k, x, z, h, a, b, y, kind):
    cams.append(
        {
            "room": k,
            "kind": kind,
            "pose": [round(float(v), 5) for v in (x, z, h, a, b, y)],
        }
    )


for k, u in eye.items():
    x, h, z = u["position_m"]
    a, y, b = u["target_m"]
    put(k, x, z, h, a, b, y, "held")
rng = random.Random(943)
for k, u in eye.items():
    x, h, z = u["position_m"]
    a, y, b = u["target_m"]
    for i in range(10):
        v = i * math.pi / 5
        dx = 0.085 if i % 2 else 0.19
        put(
            k,
            x + dx * math.cos(v),
            z + dx * math.sin(v),
            h + (0.06 if i % 2 else -0.09),
            a,
            b,
            y + 0.12 * math.cos(2 * v),
            "eye",
        )
    cx, cz = walk[k]
    n = {
        "living": 24,
        "kitchen": 23,
        "bedA": 17,
        "bedB": 17,
        "bathA": 10,
        "bathB": 10,
        "closetA": 6,
        "closetB": 6,
        "hallA": 9,
        "hallB": 9,
        "balcony": 12,
    }[k]
    for i in range(n):
        v = i * 2.4
        l = 0.35 if k.startswith(("closet", "bath")) else 0.97
        xx, zz = snap(cx + l * math.cos(v), cz + l * math.sin(v))
        put(
            k,
            xx,
            zz,
            [1.15, 1.55, 1.87][i % 3],
            xx - math.cos(v + 0.42),
            zz - math.sin(v + 0.42),
            [0.94, 1.49, 1.3][i % 3],
            "room",
        )
for k, x, z, a, b in [
    ("bedA", 3.5, 4.9, 2.5, 3.6),
    ("bedB", 6.9, 5, 8.35, 4.1),
    ("bathA", 2.4, 4.88, 1.28, 6),
    ("bathB", 8.7, 4.84, 9.9, 6),
    ("closetA", 1.26, 7, 1.38, 8.64),
    ("closetB", 9.9, 7, 9.85, 8.66),
    ("balcony", 5, 1, 5, -0.84),
    ("kitchen", 4.68, 9, 4.7, 5),
]:
    for i in range(5):
        f = i / 5
        xx, zz = snap(x + (a - x) * f, z + (b - z) * f)
        put(k, xx, zz, 1.59, xx + a - x, zz + b - z, 1.33, "door")
for k, x, z, h, dx, dz, kind in [
    ("living", 3.74, 2.79, 0.47, 1, 0, "socket"),
    ("hallA", 3.48, 5.39, 2.24, 0, -1, "vent"),
    ("kitchen", 6.56, 8.69, 1.38, 0, -1, "fridge"),
    ("kitchen", 5.82, 6.5, 0.94, -1, 0, "counter"),
    ("kitchen", 7.28, 7.82, 1.68, -1, 0, "cabinet"),
    ("hallA", 3.78, 4.1, 1.18, 1, 0, "switch"),
]:
    for i in range(10):
        u = 0.68 + 0.09 * (i % 5)
        v = (i - 4.5) * 0.082
        dh = 0.46 if kind == "counter" else 0.27 * math.sin(i)
        put(k, x + u * dx - v * dz, z + u * dz + v * dx, h + dh, x, z, h, kind)
i = 0
while len(cams) < 462:
    k = list(eye)[i % 11]
    i += 1
    x, z = walk[k]
    xx, zz = snap(x + rng.uniform(-1.25, 1.25), z + rng.uniform(-1.05, 1.05))
    put(
        k,
        xx,
        zz,
        rng.uniform(0.65, 0.98),
        xx + rng.uniform(-0.39, 0.39),
        zz + rng.uniform(-0.39, 0.39),
        0,
        "floor",
    )
print(len(cams), i, flush=True)
assert i + 60 >= 154 and len(cams) == 462
(t / "cameras.json").write_text(json.dumps(cams))
src = Path(sys.argv[2]).read_bytes().decode()
src = src[: src.index("cams=[")] + "\n" + src[src.index("# Keep real mirrors") :]
head = src[: src.index("for slot in range")]
body = src[src.index("            x,d,h,tx") : src.rindex("(OUT/(label+'frames")]
body = (
    body.replace("j<3", "j<11")
    .replace("W=1280 if j<11 else 1920", "W=1920")
    .replace("key=label+'%03d'%j", "key='house%03d'%j")
)
extra = []
for i in [4, 5, 10, 0, 3]:
    k = cams[i]["room"]
    x, z, h, a, b, y = cams[i]["pose"]
    for j in range(6 if i in (4, 5, 10) else 4):
        u = j * math.pi * 0.64
        radius = 0.055 if i in (4, 5) else 0.115
        xx = x + radius * math.cos(u)
        zz = z + radius * math.sin(u)
        hh = h + (0.03 if j % 2 else -0.04)
        extra.append(
            {
                "room": k,
                "kind": "oblique",
                "pose": [
                    xx,
                    zz,
                    hh,
                    a + 0.18 * math.sin(u),
                    b + 0.24 * math.cos(u),
                    y + 0.18 * math.cos(u),
                ],
            }
        )
for k, x, tx in [("bathA", 1.48, 2.22), ("bathB", 9.68, 8.98)]:
    for j in range(4):
        extra.append(
            {
                "room": k,
                "kind": "vanity",
                "pose": [x, 5.61 + 0.21 * j, 1.3 + 0.08 * j, tx, 5.96, 1.14],
            }
        )
for j in range(4):
    extra.append(
        {
            "room": "balcony",
            "kind": "rail",
            "pose": [
                5.35 + 0.86 * j,
                -0.51,
                1.31 + 0.09 * j,
                5.76 + 0.86 * j,
                -1.2,
                1.07,
            ],
        }
    )
assert len(extra) == 38
(t / "additional.json").write_text(json.dumps(extra))
cams.extend(extra)
for group in range(8):
    code = (
        head
        + f"""
import base64
cams={[a["pose"] for a in cams[group * 66 : group * 66 + 66]]!r}
startidx={group * 66}
bpy.ops.mesh.primitive_cube_add(location=(5.63,-4.18,1.425))
panel=bpy.context.object
panel.dimensions=(11.32,11.02,3.19)
panel.visible_shadow=panel.visible_diffuse=panel.visible_glossy=False
mat=bpy.data.materials.new('Training neutral shell')
mat.use_nodes=True
em=mat.node_tree.nodes.new('ShaderNodeEmission')
em.inputs[0].default_value=(.32,.32,.32,1)
mat.node_tree.links.new(em.outputs[0],mat.node_tree.nodes.get('Material Output').inputs['Surface'])
panel.data.materials.append(mat)
for part in range(20):
    stream=io.BytesIO()
    with tarfile.open(fileobj=stream,mode='w') as tar:
        while len(frames)<66:
            j=startidx+len(frames)
"""
        + body.replace("cams[j]", "cams[j-startidx]")
        + """
            if stream.tell()>14*1024**2:break
    raw=stream.getvalue()
    assert len(raw)<23*1024**2
    (OUT/('wf%02d.json'%part)).write_text(json.dumps(dict(batch=startidx,part=part,sha=hashlib.sha256(raw).hexdigest(),data=base64.b64encode(raw).decode())))
    if len(frames)==66:break
assert len(frames)==66
(OUT/'wfmeta.json').write_text(json.dumps(dict(batch=startidx,frames=frames,seconds=time.monotonic()-start,parts=part+1)))
"""
    )
    if group == 7:
        code = code.replace("len(frames)<66", "len(frames)<38").replace(
            "len(frames)==66", "len(frames)==38"
        )
    compile(code, "batch", "exec")
    (p / f"part{group}.py").write_bytes(code.encode())
