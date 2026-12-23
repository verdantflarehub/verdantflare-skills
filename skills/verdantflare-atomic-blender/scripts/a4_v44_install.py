"""A4.4. Measured hallway, access doors and bedroom pier."""

import json
import math
import time
from collections import defaultdict
from pathlib import Path

import bpy
from mathutils import Matrix

MODE = "preview"
VIEW = {}
OUT = Path.cwd()
clock = time.monotonic()
bpy.ops.wm.open_mainfile(filepath=str(OUT.parents[1] / "project/main.blend"))
scene = bpy.context.scene
assert scene["A4"].startswith("v4.3 |") and scene["Mech_entry"] == "未见"
source = {
    int(o.name[:3]): o
    for o in scene.objects
    if o.type == "MESH" and o.name[:3].isdigit()
}
assert len(source) == 213
mats = {m.name[3:]: m for m in bpy.data.materials if m.name.startswith("V4_")}
lights = bpy.data.collections["A4.4 | Review lights only"]
refs = bpy.data.collections["配准相机"]
refs.hide_render = refs.hide_viewport = False
hold = [
    "021_kitchen_012",
    "021_kitchen_227",
    "021_A_662",
    "021_B_452",
    "wet021_bathA_1890",
    "wet021_bathB_1405",
]
extra = ["Check_021_130", "Check_021_637", "Check_wet021_1866"]


def camera(name, view):
    cam = bpy.data.cameras.new(name)
    o = bpy.data.objects.new(name, cam)
    refs.objects.link(o)
    o.matrix_world = Matrix(view["pose"]) @ Matrix.Diagonal((1, -1, -1, 1))
    K = view["K"]
    fx, fy, cx, cy = K[0][0], K[1][1], K[0][2], K[1][2]
    cam.sensor_fit = "HORIZONTAL"
    cam.sensor_width = 36
    cam.lens = fx * 36 / 1280
    cam.shift_x = (640 - cx) / 1280
    cam.shift_y = (cy - 360) * fx / fy / 1280
    cam.clip_start = 0.025
    o["intrinsics"] = [fx, fy, cx, cy]


extra.append("Check_021_402")
for key, row in VIEW.items():
    extra.append("Check_" + key)
    camera(extra[-1], row)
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


detail = bpy.data.collections.new("A4.4 | Hall")
scene.collection.children.link(detail)


def drop(obj):
    bpy.data.objects.remove(obj, do_unlink=True)


def bs(k):
    return mats[k].node_tree.nodes.get("Principled BSDF")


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
    o = bpy.data.objects.new("44 " + label, data)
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


if MODE == "final":
    render("prior44-", extra[-2:])
drop(source[80])


def segment(label, x, X, z, Z):
    return box(label, "wall", (x + X) / 2, 5.485, (z + Z) / 2, X - x, 0.13, Z - z, 0)


for x, X in [(1.88, 1.96), (2.69, 3.005), (3.85, 4.05)]:
    segment("hall pier", x, X, 0, 2.05)
segment("hall lintel", 1.88, 4.05, 2.05, 2.66)


def door(label, x, X, sign):
    w = X - x
    u = (x + X) / 2
    pivot = bpy.data.objects.new("Pivot " + label, None)
    detail.objects.link(pivot)
    pivot.location = (X if sign < 0 else x, -5.437, 0)
    pivot["opens_into"] = "hall"

    def leaf(name, k, u, d, z, a, b, h):
        obj = box(label + " " + name, k, u - pivot.location.x, d - 5.437, z, a, b, h)
        obj.parent = pivot

    for t in [x - 0.03, X + 0.03]:
        box(label + " casing", "trim", t, 5.407, 1.025, 0.06, 0.026, 2.05)
    box(label + " head", "trim", u, 5.407, 2.08, w + 0.12, 0.026, 0.06)
    leaf("leaf", "door", u, 5.437, 1.025, w - 0.012, 0.038, 2.03)
    for z in [0.109, 1.003, 1.969]:
        leaf("rail", "door", u, 5.411, z, w - 0.018, 0.014, 0.097)
    for t in [x + 0.059, X - 0.059]:
        for z, h in [(0.556, 0.797), (1.486, 0.869)]:
            leaf("stile", "door", t, 5.411, z, 0.10, 0.014, h)
    for z in [0.21, 1.04, 1.86]:
        leaf(
            "hinge", "black", u - sign * (w / 2 - 0.008), 5.394, z, 0.018, 0.018, 0.088
        )
    t = u + sign * (w / 2 - 0.086)
    leaf("rose", "black", t, 5.391, 0.982, 0.052, 0.026, 0.052)
    leaf("spindle", "black", t, 5.364, 0.982, 0.022, 0.028, 0.022)
    leaf("lever", "black", t - sign * 0.054, 5.34, 0.982, 0.129, 0.02, 0.019)
    stats["doors"].append([label, x, X, sign])


door("Mech", 3.005, 3.85, -1)
door("Hall linen", 1.96, 2.69, 1)
scene["Mech_entry"] = "A27 hall south; thermostat wall retained"
# Two grilles on perpendicular walls.
for o in list(scene.objects):
    if o.name.startswith(("42 entry grille", "42 vent slot")):
        o.location.y += 0.22
        o.location.z += 0.135
box("Mech return", "trim", 3.435, 5.413, 2.30, 0.67, 0.014, 0.292)
for t in [3.28, 3.59]:
    box("Mech vent", "reveal", t, 5.405, 2.30, 0.28, 0.002, 0.248, 0)
    for j in range(18):
        box("Mech slat", "skirt", t, 5.402, 2.185 + 0.0135 * j, 0.28, 0.004, 0.007, 0)
box("hall lid", "ceiling", 2.965, 4.89, 2.6, 2.17, 1.06, 0.12, 0)
for o in lights.objects:
    if (
        1.88 < o.location.x < 4.05
        and 4.36 < -o.location.y < 5.42
        and o.location.z > 2.5
    ):
        o.location.z -= 0.12
        stats.setdefault("adjusted", []).append(o.name)
# Open guest leaf seen through the hall, hinge on the viewer's right.
guest = scene.objects["Pivot Guest"]
guest.location = (1.748, -4.517, 0)
guest.rotation_euler.z = -math.radians(146)
# New pier abuts bedroom window wall and the existing side soffit.
box("west window pier", "wall", 0.365, 0.60, 1.16, 0.39, 0.86, 2.32, 0)
box("pier crown", "wall", 0.365, 0.58, 2.49, 0.39, 0.82, 0.34, 0)
box("pier skirt", "skirt", 0.568, 0.60, 0.0635, 0.016, 0.86, 0.127)
box("pier skirt end", "skirt", 0.365, 1.038, 0.0635, 0.39, 0.016, 0.127)
# Trim the original skirt runs inside the new pier.
sk = scene.objects["Detail skirt skirt"]
sk.data = sk.data.copy()
for j in range(0, len(sk.data.vertices), 8):
    verts = [sk.data.vertices[j + i] for i in range(8)]
    coords = [sk.matrix_world @ v.co for v in verts]
    if max(p.x for p in coords) < 0.21 and max(p.y for p in coords) > -0.19:
        for v, p in zip(verts, coords, strict=True):
            p.y = min(p.y, -1.03)
            v.co = sk.matrix_world.inverted() @ p
    elif max(p.x for p in coords) < 1.21 and min(p.y for p in coords) > -0.2:
        for v, p in zip(verts, coords, strict=True):
            p.x = max(p.x, 0.56)
            v.co = sk.matrix_world.inverted() @ p
sk.data.update()
scene["A4"] = "v4.4 | A27"
scene.camera = scene.objects[hold[0]]
stats["meshes"] = sum(o.type == "MESH" for o in scene.objects)
fx0, fy0, _, _ = scene.camera["intrinsics"]
scene.render.pixel_aspect_x = fy0 / min(fx0, fy0)
scene.render.pixel_aspect_y = fx0 / min(fx0, fy0)
if MODE == "final":
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "A44.blend"))
    bpy.ops.object.select_all(action="DESELECT")
    for mesh in scene.objects:
        if mesh.type == "MESH" and lights not in list(mesh.users_collection):
            mesh.select_set(True)
    bpy.ops.export_scene.gltf(
        use_selection=True,
        filepath=str(OUT / "A44.glb"),
        export_format="GLB",
        export_cameras=False,
        export_lights=False,
        export_apply=True,
        export_extras=True,
    )
render("lit44-", hold + extra)
stats["elapsed"] = round(time.monotonic() - clock, 2)
(OUT / "v44.json").write_text(json.dumps(stats))
