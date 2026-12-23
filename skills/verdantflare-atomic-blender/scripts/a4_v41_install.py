"""A4.1. Run on the archived v4 working copy. No ceiling geometry is changed."""

import hashlib
import io
import json
import math
import tempfile
import time
import zipfile
from collections import defaultdict
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

MODE = "preview"
PARTS = []
OUT = Path.cwd()
clock = time.monotonic()
bpy.ops.wm.open_mainfile(filepath=str(OUT.parents[1] / "project/main.blend"))
scene = bpy.context.scene
assert scene["A4"].startswith("v4 |") and scene["Mech_entry"] == "未见"
source = {
    int(o.name[:3]): o
    for o in scene.objects
    if o.type == "MESH" and o.name[:3].isdigit()
}
assert len(source) == 239
mats = {m.name[3:]: m for m in bpy.data.materials if m.name.startswith("V4_")}
lights = bpy.data.collections["A4.4 | Review lights only"]
refs = bpy.data.collections["配准相机"]
refs.hide_render = refs.hide_viewport = False
raw = b""
for name, digest in PARTS:
    chunk = (OUT.parent / "a41data" / name).read_bytes()
    assert hashlib.sha256(chunk).hexdigest() == digest
    raw += chunk
archive = zipfile.ZipFile(io.BytesIO(raw))
cfg = json.loads(archive.read("calibration.json"))
hold = [
    "021_kitchen_012",
    "021_kitchen_227",
    "021_A_662",
    "021_B_452",
    "wet021_bathA_1890",
    "wet021_bathB_1405",
]
extra = []
for key, row in cfg["extra"].items():
    name = "Check_" + key
    extra.append(name)
    cam = bpy.data.cameras.new(name)
    obj = bpy.data.objects.new(name, cam)
    refs.objects.link(obj)
    obj.matrix_world = Matrix(row["pose"]) @ Matrix.Diagonal((1, -1, -1, 1))
    K = row["K"]
    fx, fy, cx, cy = K[0][0], K[1][1], K[0][2], K[1][2]
    cam.sensor_fit = "HORIZONTAL"
    cam.sensor_width = 36
    cam.lens = 36 * fx / 1280
    cam.shift_x = (640 - cx) / 1280
    cam.shift_y = (cy - 360) * fx / fy / 1280
    cam.clip_start = 0.025
    obj["intrinsics"] = [fx, fy, cx, cy]
prefs = bpy.context.preferences.addons["cycles"].preferences
for device in ["OPTIX", "CUDA"]:
    try:
        prefs.compute_device_type = device
        prefs.refresh_devices()
        cards = [d for d in prefs.devices if d.type == device and "5090" in d.name]
        if cards:
            for d in prefs.devices:
                d.use = d in cards
            break
    except (TypeError, RuntimeError):
        continue
else:
    raise RuntimeError("5090 required")
scene.cycles.device = "GPU"
scene.render.engine = "CYCLES"
scene.render.resolution_percentage = 50 if MODE == "preview" else 100
scene.cycles.samples = 6 if MODE == "preview" else 32
scene.cycles.use_denoising = True
stats = {
    "gpu": cards[0].name,
    "times": {},
    "mode": MODE,
    "parts": defaultdict(int),
    "doors": [],
    "pulls": [],
}


def render(prefix, names):
    for name in names:
        t = time.monotonic()
        scene.camera = scene.objects[name]
        fx, fy, _, _ = scene.camera["intrinsics"]
        scene.render.pixel_aspect_x = fy / min(fx, fy)
        scene.render.pixel_aspect_y = fx / min(fx, fy)
        scene.render.filepath = str(OUT / (prefix + name + ".png"))
        bpy.ops.render.render(write_still=True)
        stats["times"][prefix + name] = round(time.monotonic() - t, 3)


if MODE == "final":
    render("v4-", extra)
detail = bpy.data.collections.new("A4.1 | Measured fittings")
scene.collection.children.link(detail)


def drop(obj):
    bpy.data.objects.remove(obj, do_unlink=True)


def bs(k):
    return mats[k].node_tree.nodes.get("Principled BSDF")


def tint(k, col):
    val = [((c / 255 + 0.055) / 1.055) ** 2.4 for c in col] + [1]
    bs(k).inputs["Base Color"].default_value = val
    mats[k].diffuse_color = val


def assign(obj, k):
    obj.data.materials.append(mats[k])


def bevel(o, w=0.002):
    if w > 0:
        mod = o.modifiers.new("Edge radius", "BEVEL")
        mod.width = w
        mod.segments = 3
        mod.harden_normals = True


def mesh(label, vs, faces, k, rounding=0, smooth=False):
    data = bpy.data.meshes.new(label)
    data.from_pydata(vs, [], faces)
    data.update()
    o = bpy.data.objects.new("41 " + label, data)
    detail.objects.link(o)
    assign(o, k)
    if smooth:
        for f in data.polygons:
            f.use_smooth = True
    bevel(o, rounding)
    stats["parts"][label] += 1
    return o


def box(label, k, x, y, z, w, d, h, r=0.0015):
    vs = [
        (a * w / 2, b * d / 2, c * h / 2)
        for c in [-1, 1]
        for a, b in [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    ]
    o = mesh(
        label,
        vs,
        [
            (3, 2, 1, 0),
            (4, 5, 6, 7),
            (0, 1, 5, 4),
            (1, 2, 6, 5),
            (2, 3, 7, 6),
            (3, 0, 4, 7),
        ],
        k,
        min(r, min(w, h, d) * 0.45),
    )
    o.location = (x, -y, z)
    return o


def rounded(x, y, a, b, r, count=7):
    return [
        (
            x + sx * (a / 2 - r) + r * math.cos(t),
            -y + sy * (b / 2 - r) + r * math.sin(t),
        )
        for q, (sx, sy) in enumerate([(1, 1), (-1, 1), (-1, -1), (1, -1)])
        for t in [(q + j / count) * math.pi / 2 for j in range(count + 1)]
    ]


def loft(label, k, levels, seal=True, smooth=True):
    vs = []
    faces = []
    n = len(levels[0][0])
    for ring, z in levels:
        assert len(ring) == n
        vs.extend((x, y, z) for x, y in ring)
    for j in range(len(levels) - 1):
        for t in range(n):
            a = j * n + t
            b = j * n + (t + 1) % n
            faces.append((a, b, b + n, a + n))
    if seal:
        faces.extend([tuple(reversed(range(n))), tuple(range(len(vs) - n, len(vs)))])
    return mesh(label, vs, faces, k, 0, smooth)


def oval(x, y, a, b):
    return [
        (x + a * math.cos(i * math.pi / 32), -y + b * math.sin(i * math.pi / 32))
        for i in range(64)
    ]


def pipe(label, k, points, r):
    coords = [Vector((x, -y, z)) for x, y, z in points]
    n = 16
    vs = []
    faces = []
    for i, pt in enumerate(coords):
        axis = (
            coords[min(i + 1, len(coords) - 1)] - coords[max(i - 1, 0)]
        ).normalized()
        u = axis.cross(
            Vector((0, 1, 0)) if abs(axis.y) < 0.9 else Vector((1, 0, 0))
        ).normalized()
        v = axis.cross(u)
        for j in range(n):
            a = j * 2 * math.pi / n
            vs.append(pt + r * (u * math.cos(a) + v * math.sin(a)))
        if i:
            for j in range(n):
                a = (i - 1) * n + j
                b = (i - 1) * n + (j + 1) % n
                faces.append((a, b, b + n, a + n))
    faces.extend([tuple(reversed(range(n))), tuple(range(len(vs) - n, len(vs)))])
    return mesh(label, vs, faces, k, 0, True)


def front(tag, x, sgn, swap=False):
    def f(k, y, z, w, h, depth=0.014, gap=0, r=0.0015, part="panel"):
        t = x + sgn * (gap + depth / 2)
        if swap:
            return box(tag + " " + part, k, y, t, z, w, depth, h, r)
        return box(tag + " " + part, k, t, y, z, depth, w, h, r)

    return f


def handle(f, u, z, L=0.14, horiz=False, color="black", gap=0.026):
    for off in [-0.34 * L, 0.34 * L]:
        f(
            color,
            u + off * horiz,
            z + off * (not horiz),
            0.012,
            0.012,
            0.026,
            gap,
            part="bracket",
        )
    ob = f(
        color,
        u,
        z,
        L if horiz else 0.014,
        0.014 if horiz else L,
        0.014,
        gap + 0.025,
        0.004,
        "pull",
    )
    stats["pulls"].append([ob.name, u, z, L, horiz])


def panel(f, k, a, b, z, Z, glass=False):
    w = b - a - 0.005
    h = Z - z - 0.005
    u = (a + b) / 2
    v = (z + Z) / 2
    q = min(0.047, 0.16 * w, 0.22 * h)
    f("reveal", u, v, w + 0.004, h + 0.004, 0.003)
    f("smoke" if glass else k, u, v, w, h, 0.009, 0.003)
    if glass:
        f("glass", u, v, w - 0.01, h - 0.01, 0.003, 0.012)
    for s in [-1, 1]:
        f(k, u + s * (w - q) / 2, v, q, h, 0.014, 0.012)
        f(k, u, v + s * (h - q) / 2, w - 2 * q, q, 0.014, 0.012)


def surface_uv(o, k):
    a, b = cfg["repeat"][k]
    uv = o.data.uv_layers.active or o.data.uv_layers.new()
    for face in o.data.polygons:
        axis = max(range(3), key=lambda j: abs(face.normal[j]))
        for t in face.loop_indices:
            x, y, h = o.matrix_world @ o.data.vertices[o.data.loops[t].vertex_index].co
            u, v = [(-y, h), (x, h), (x, y)][axis]
            uv.data[t].uv = (u / a, v / b)


with tempfile.TemporaryDirectory() as tmp:
    for k in cfg["repeat"]:
        path = Path(tmp) / ("41_" + k + ".jpg")
        path.write_bytes(archive.read(k + ".jpg"))
        pic = bpy.data.images.load(str(path))
        pic.pack()
        bs(k).inputs["Base Color"].links[0].from_node.image = pic
        for o in list(scene.objects):
            if o.type == "MESH" and o.active_material == mats[k]:
                surface_uv(o, k)
# Fix the frame only. The opening stays 4.36 to 6.82 by 2.38.
for i in range(25, 31):
    drop(source[i])
for x, w in [(4.389, 0.058), (5.24, 0.076), (6.245, 0.036), (6.797, 0.046)]:
    box("balcony mullion", "frame", x, 0.105, 1.19, w, 0.069, 2.38)
for z, h in [(0.028, 0.056), (2.355, 0.05)]:
    box("window sill", "frame", 5.59, 0.1, z, 2.46, 0.069, h)
for x in (4.455, 5.171):
    box("balcony door", "frame", x, 0.147, 1.06, 0.071, 0.05, 2.04)
for z, h in [(0.111, 0.145), (2.042, 0.092)]:
    box("door transom", "frame", 4.81, 0.147, z, 0.78, 0.05, h)
pipe("terrace lever", "black", [(5.153, 0.21, 0.99), (5.042, 0.21, 0.99)], 0.012)
for o in list(scene.objects):
    if o.name.startswith(
        tuple(
            "Detail " + a + " "
            for a in [
                "pantry",
                "upper",
                "lower",
                "return",
                "fridge_top",
                "linenB",
                "vanityB",
                "tapA",
                "tapB",
                "island",
                "micro",
                "stove",
                "fridge",
            ]
        )
    ):
        drop(o)
    elif o.name.startswith("Detail skirt "):
        o.scale.z = 0.127 / 0.098
tint("tap", [225, 225, 223])
bs("tap").inputs["Roughness"].default_value = 0.12
bs("tap").inputs["Metallic"].default_value = 0.74
bs("tile").inputs["Roughness"].default_value = 0.37
# Rebuild drawer fronts and pulls, using the corrected adjacent-panel coordinates.
f = front("pantry", 7.36, -1)
for z, Z, h in [(0.09, 0.89, 0.78), (0.89, 2.16, 1.01), (2.16, 2.58, 2.45)]:
    panel(f, "upper", 5.84, 6.23, z, Z)
    handle(f, 6.172, h, 0.162)
f = front("upper", 7.62, -1)
for a, b, handle_y in [
    (6.23, 6.56, 6.505),
    (6.56, 6.884, 6.85),
    (6.884, 7.21, 6.917),
    (7.21, 7.59, 7.555),
    (7.59, 7.97, 7.625),
    (7.97, 8.29, 8.255),
    (8.29, 8.61, 8.325),
    (8.61, 8.85, 8.65),
]:
    panel(f, "upper", a, b, 2.19, 2.59, True)
    handle(f, handle_y, 2.31, 0.17)
    if a > 6.23:
        over = 7.21 <= a < 7.97
        panel(f, "upper", a, b, 1.84 if over else 1.42, 2.19)
        handle(f, handle_y, 1.96 if over else 1.545, 0.168)
box("narrow end", "upper", 7.785, 8.795, 2.005, 0.33, 0.11, 1.17)
f = front("lower", 7.38, -1)
for z, Z in [(0.09, 0.285), (0.285, 0.476), (0.476, 0.66), (0.66, 0.855)]:
    panel(f, "base", 6.23, 6.60, z, Z)
    handle(f, 6.4, (z + Z) / 2, 0.163, True)
for a, mid, b in [(6.60, 6.89, 7.21), (7.97, 8.31, 8.74)]:
    panel(f, "base", a, b, 0.66, 0.855)
    handle(f, mid, 0.755, 0.17, True)
    for l, r, offset in [(a, mid, -0.035), (mid, b, 0.035)]:
        panel(f, "base", l, r, 0.09, 0.66)
        handle(f, mid + offset, 0.548, 0.17)
for a, b in [(6.23, 7.21), (7.97, 8.74)]:
    f("reveal", (a + b) / 2, 0.043, b - a, 0.082)
f = front("return", 8.74, -1, True)
for a, b, h in [(6.97, 7.153, 7.124), (7.153, 7.35, 7.184)]:
    panel(f, "base", a, b, 0.10, 0.65)
    handle(f, h, 0.54, 0.157)
panel(f, "base", 6.97, 7.35, 0.65, 0.853)
handle(f, 7.16, 0.755, 0.18, True)
f = front("fridge glass", 8.75, -1, True)
for a, b, h in [(6.04, 6.505, 6.469), (6.505, 6.97, 6.541)]:
    panel(f, "upper", a, b, 1.98, 2.59, True)
    handle(f, h, 2.18, 0.175)
f = front("fridge", 8.68, -1, True)
f("reveal", 6.505, 1.27, 0.009, 1.35)
f("reveal", 6.505, 0.594, 0.927, 0.009)
for u in [6.447, 6.563]:
    handle(f, u, 1.22, 0.65, False, "steel")
handle(f, 6.505, 0.516, 0.68, True, "steel")
f("appliance", 6.743, 1.12, 0.235, 0.345)
f("steel", 6.743, 0.971, 0.213, 0.02, 0.042, 0.015)
f = front("micro", 7.51, -1)
f("micro", 7.59, 1.63, 0.758, 0.413, 0.011)
handle(f, 7.792, 1.63, 0.27, False, "steel")
f = front("stove", 7.38, -1)
f("stove", 7.59, 0.786, 0.754, 0.131, 0.025)
f("appliance", 7.59, 0.432, 0.698, 0.539, 0.027)
f("steel", 7.59, 0.077, 0.75, 0.141, 0.02)
handle(f, 7.59, 0.676, 0.66, True, "steel")
box("hob", "appliance", 7.648, 7.59, 0.904, 0.592, 0.755, 0.008)
f = front("island", 6.17, 1)
for a, b, h in [(6.44, 6.95, 6.91), (6.95, 7.46, 6.99)]:
    panel(f, "base", a, b, 0.086, 0.654)
    handle(f, h, 0.54, 0.156)
panel(f, "base", 6.44, 7.46, 0.654, 0.844)
f("reveal", 6.092, 0.46, 0.672, 0.772, 0.012)
f("steel", 6.092, 0.461, 0.646, 0.751, 0.022, 0.014, 0.006, "dishwasher")
f("appliance", 6.092, 0.802, 0.596, 0.032, 0.01, 0.036)
handle(f, 6.092, 0.75, 0.516, True, "steel", 0.036)
for row in range(5):
    for j in range(-1, 12):
        y = 6.23 + j * 0.26 + row % 2 * 0.13
        l, r = max(6.23, y), min(8.74, y + 0.26)
        if r - l > 0.01:
            box(
                "backsplash",
                "china",
                7.944,
                (l + r) / 2,
                0.952 + row * 0.104,
                0.012,
                r - l - 0.003,
                0.101,
                0.001,
            )
# Bath B tower and drawer elevations
f = front("linen B", 10.537, -1)
for z, Z in [(0.055, 0.265), (0.265, 0.49), (0.49, 0.714), (0.714, 0.935)]:
    panel(f, "vanity", 4.49, 4.79, z, Z)
    handle(f, 4.64, (z + Z) / 2, 0.153, True)
for z, Z, pz in [(0.935, 1.566, 1.045), (1.566, 2.297, 1.67)]:
    panel(f, "vanity", 4.49, 4.79, z, Z)
    handle(f, 4.744, pz, 0.144)
f = front("vanity B", 10.558, -1)
for a, b in [(4.81, 5.665), (5.997, 6.84)]:
    mid = (a + b) / 2
    for l, r, off in [(a, mid, -0.04), (mid, b, 0.04)]:
        panel(f, "vanity", l, r, 0.11, 0.657)
        handle(f, mid + off, 0.515, 0.158)
    panel(f, "vanity", a, b, 0.657, 0.836)
for z, Z in [(0.11, 0.32), (0.32, 0.52), (0.52, 0.68), (0.68, 0.837)]:
    panel(f, "vanity", 5.665, 5.997, z, Z)
    handle(f, 5.83, (z + Z) / 2, 0.17, True)
# Recessed bowls and open counters
for i in (
    156,
    158,
    173,
    174,
    176,
    177,
    178,
    179,
    180,
    192,
    194,
    209,
    210,
    212,
    213,
    214,
    215,
    216,
):
    drop(source[i])
for s, x in [(1, 0.17), (-1, 11.09)]:

    def at(a, x=x, s=s):
        return x + s * a

    box("basin cabinet", "vanity", at(0.265), 5.825, 0.3875, 0.51, 2.05, 0.565)
    box("apron", "vanity", at(0.513), 5.825, 0.755, 0.014, 2.05, 0.17)
    for y in [4.811, 6.839]:
        box("return cheek", "vanity", at(0.26), y, 0.755, 0.50, 0.022, 0.17)

    def slab(a, b, l, r):
        o = box(
            "slab",
            "darkstone",
            at((a + b) / 2),
            (l + r) / 2,
            0.86,
            b - a,
            r - l,
            0.04,
            0,
        )
        bpy.context.view_layer.update()
        # continuous coordinates across slab joints
        uv = o.data.uv_layers.new()
        for j, loop in enumerate(o.data.loops):
            X, Y, _Z = o.matrix_world @ o.data.vertices[loop.vertex_index].co
            uv.data[j].uv = (X, Y)

    for a, b in [(0, 0.15), (0.46, 0.56)]:
        slab(a, b, 4.8, 6.85)
    for a, b in [(4.8, 4.994), (5.466, 6.144), (6.616, 6.85)]:
        slab(0.15, 0.46, a, b)
    for y in [5.23, 6.38]:
        cx = at(0.305)
        loft(
            "basin",
            "china",
            [
                (rounded(cx, y, w, d, r), z)
                for z, w, d, r in [
                    (0.842, 0.326, 0.486, 0.004),
                    (0.835, 0.304, 0.466, 0.027),
                    (0.76, 0.276, 0.438, 0.06),
                    (0.72, 0.226, 0.373, 0.08),
                    (0.708, 0.145, 0.255, 0.065),
                    (0.705, 0.04, 0.04, 0.019),
                ]
            ],
            False,
        )
        pipe("drain", "steel", [(cx, y, 0.701), (cx, y, 0.708)], 0.022)
        pipe(
            "mixer",
            "tap",
            [(at(0.095), y, 0.879)]
            + [
                (at(0.167 - 0.072 * math.cos(t)), y, 1.002 + 0.072 * math.sin(t))
                for t in [j * math.pi / 20 for j in range(21)]
            ]
            + [(at(0.239), y, 0.984)],
            0.013,
        )
        for side in [-1, 1]:
            t = y + 0.091 * side
            pipe("valve", "tap", [(at(0.095), t, 0.88), (at(0.095), t, 0.953)], 0.019)
            pipe(
                "handle",
                "tap",
                [(at(0.095), t, 0.947), (at(0.095), t + 0.067 * side, 0.947)],
                0.009,
            )
    y = 7.30 if s == 1 else 7.23
    box("tank", "china", at(0.116), y, 0.545, 0.18, 0.419, 0.434, 0.044)
    box("flush lid", "china", at(0.116), y, 0.759, 0.19, 0.43, 0.039, 0.017)
    pipe("flush", "tap", [(at(0.116), y, 0.777), (at(0.116), y, 0.785)], 0.025)
    for label, profile in [
        (
            "pedestal",
            [
                (0.002, 0.37, 0.205, 0.143),
                (0.025, 0.37, 0.21, 0.145),
                (0.07, 0.37, 0.19, 0.131),
                (0.218, 0.38, 0.15, 0.104),
                (0.274, 0.424, 0.216, 0.148),
                (0.335, 0.46, 0.262, 0.185),
                (0.37, 0.46, 0.264, 0.19),
                (0.38, 0.46, 0.257, 0.184),
            ],
        ),
        (
            "seat",
            [
                (0.383, 0.46, 0.248, 0.177),
                (0.397, 0.46, 0.255, 0.18),
                (0.41, 0.46, 0.247, 0.175),
                (0.41, 0.46, 0.19, 0.12),
                (0.382, 0.46, 0.19, 0.12),
                (0.383, 0.46, 0.248, 0.177),
            ],
        ),
        (
            "cover",
            [
                (0.415, 0.46, 0.246, 0.174),
                (0.422, 0.46, 0.255, 0.181),
                (0.436, 0.46, 0.247, 0.175),
                (0.443, 0.46, 0.21, 0.15),
                (0.445, 0.46, 0.09, 0.05),
            ],
        ),
    ]:
        loft(
            label,
            "china",
            [(oval(at(a), y, w, d), z) for z, a, w, d in profile],
            label != "seat",
        )
# angle in plan from +X toward +D
for label, x, y, w, angle, axis in [
    ("Bedroom A", 3.115, 4.221, 0.80, -101, 0),
    ("Bath A", 0.855, 4.206, 0.77, -87, 0),
    ("Guest", 1.897, 5.305, 0.79, -1, 1),
    ("Bedroom B", 7.711, 5.425, 0.77, -8, 1),
    ("Bath B", 9.165, 5.285, 0.8, -172, 1),
    ("Closet A", 1.815, 7.89, 0.77, 93, 0),
    ("Closet B", 10.175, 7.767, 0.77, 94, 0),
]:
    stats["doors"].append([label, x, y, w, angle])
    hinge = bpy.data.objects.new("Pivot " + label, None)
    detail.objects.link(hinge)
    hinge.location = (x, -y, 0)
    hinge.rotation_euler.z = -math.radians(angle)

    def leaf(k, u, v, z, a, b, h, label=label, hinge=hinge):
        o = box(label, k, u, v, z, a, b, h)
        o.parent = hinge

    leaf("door", w / 2, 0, 1.024, w, 0.036, 2.026)
    for side in [-1, 1]:
        for z in [0.157, 0.963, 1.927]:
            leaf("door", w / 2, side * 0.021, z, w - 0.044, 0.007, 0.089)
        for u in [0.055, w - 0.055]:
            leaf("door", u, side * 0.021, 1.04, 0.078, 0.007, 1.94)
        leaf("black", w - 0.067, side * 0.047, 0.992, 0.043, 0.056, 0.046)
        leaf("black", w - 0.113, side * 0.074, 0.992, 0.133, 0.019, 0.019)
    if "Closet" not in label:
        start = {
            "Bedroom A": 2.29,
            "Bath A": 0.83,
            "Guest": 4.49,
            "Bedroom B": 4.63,
            "Bath B": 4.46,
        }[label]
        p = {
            "Bedroom A": 4.23,
            "Bath A": 4.23,
            "Guest": 1.76,
            "Bedroom B": 7.57,
            "Bath B": 9.19,
        }[label]
        for sign in [-1, 1]:
            if sign == -1 and label in ["Guest", "Bath B"]:
                continue
            f = front(
                label + " trim",
                p + (0.12 if label != "Bath A" and axis else 0.13) * (sign == 1),
                sign,
                not axis,
            )
            for t in [start - 0.032, start + w + 0.082]:
                f("trim", t, 1.025, 0.064, 2.05, 0.022)
            f("trim", start + (w + 0.05) / 2, 2.082, w + 0.178, 0.064, 0.022)
for y, a, b in [
    (4.23, 7.54, 9.19),
    (0.17, 1.19, 2.65),
    (0.17, 8.1, 10.44),
    (4.36, 1.88, 2.29),
    (4.36, 3.14, 3.60),
]:
    front("skirt extension", y, 1 if y in [0.17, 4.36] else -1, True)(
        "skirt", (a + b) / 2, 0.0635, b - a, 0.127, 0.015
    )
for a, b in [(5.45, 5.84), (4.23, 4.63)]:
    front("skirt extension", 7.57, -1)(
        "skirt", (a + b) / 2, 0.0635, b - a, 0.127, 0.015
    )
for x, s, u, z, swap in [(3.73, 1, t, 0.504, False) for t in [2.543, 2.824]] + [
    (7.466, 1, 5.74, 0.64, True),
    (0.17, 1, 5.906, 1.152, False),
    (11.09, -1, 5.789, 1.128, False),
]:
    f = front("duplex", x, s, swap)
    f("trim", u, z, 0.076, 0.123, 0.018)
    for h in [-0.023, 0.023]:
        for a in [-0.007, 0.007]:
            f("black", u + a, z + h, 0.004, 0.011, 0.002, 0.019)
for x, s, y in [(3.6, -1, 3.989), (7.54, 1, 4.01)]:
    f = front("switch", x, s)
    f("trim", y, 1.18, 0.078, 0.125)
    f("skirt", y, 1.18, 0.038, 0.075, 0.009, 0.014)
for o in lights.objects:
    if o.type != "LIGHT":
        continue
    if (
        o.name.startswith("Warm white")
        and 5.0 < o.location.x < 7.0
        and o.location.y < -5.8
    ):
        o.data.energy *= 1.45
    if o.name.startswith("Sky"):
        o.data.color = (0.92, 0.96, 1)
    if o.name.startswith("Warm white") and o.data.size > 1.15:
        o.data.energy *= 3.1
        o.data.color = (1, 0.97, 0.93)
tint("base", [105, 101, 100])
bpy.context.view_layer.update()
for ob in detail.objects:
    if ob.type == "MESH" and ob.active_material in [mats["micro"], mats["stove"]]:
        uv = ob.data.uv_layers.new()
        for j, loop in enumerate(ob.data.loops):
            _, Y, Z = ob.data.vertices[loop.vertex_index].co
            uv.data[j].uv = (0.5 - Y / ob.dimensions.y, 0.5 + Z / ob.dimensions.z)
scene["A4"] = "v4.1 | fittings, floor and marble"
scene.camera = scene.objects[hold[0]]
stats["meshes"] = sum(o.type == "MESH" for o in scene.objects)
fx0, fy0, _, _ = scene.camera["intrinsics"]
scene.render.pixel_aspect_x = fy0 / min(fx0, fy0)
scene.render.pixel_aspect_y = fx0 / min(fx0, fy0)
if MODE == "final":
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "A41.blend"))
    bpy.ops.object.select_all(action="DESELECT")
    for mesh in scene.objects:
        if mesh.type == "MESH" and lights not in list(mesh.users_collection):
            mesh.select_set(True)
    bpy.ops.export_scene.gltf(
        use_selection=True,
        filepath=str(OUT / "A41.glb"),
        export_format="GLB",
        export_cameras=False,
        export_lights=False,
        export_apply=True,
        export_extras=True,
    )
render("lit-", hold + extra)
if MODE == "final":
    lights.hide_render = True
    for k, mat in mats.items():
        nt = mat.node_tree
        pin = nt.nodes.get("Principled BSDF").inputs["Base Color"]
        e = nt.nodes.new("ShaderNodeEmission")
        if pin.is_linked:
            nt.links.new(pin.links[0].from_socket, e.inputs[0])
        else:
            e.inputs[0].default_value = pin.default_value
        nt.links.new(e.outputs[0], nt.nodes.get("Material Output").inputs[0])
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0

    scene.cycles.samples = 2
    scene.cycles.use_denoising = False
    scene.world.node_tree.nodes.get("Background").inputs[1].default_value = 0.32
    render("base-", hold + extra)
stats["elapsed"] = round(time.monotonic() - clock, 2)
(OUT / "v41.json").write_text(json.dumps(stats))
