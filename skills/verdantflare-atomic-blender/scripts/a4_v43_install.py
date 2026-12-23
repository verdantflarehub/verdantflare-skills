"""A4.3. Replace the two ceiling panels above the living area and entrance."""

import json
import time
from collections import defaultdict
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix

MODE = "preview"
VIEW = {}
OUT = Path.cwd()
clock = time.monotonic()
bpy.ops.wm.open_mainfile(filepath=str(OUT.parents[1] / "project/main.blend"))
scene = bpy.context.scene
assert scene["A4"].startswith("v4.2 |") and scene["Mech_entry"] == "未见"
source = {
    int(o.name[:3]): o
    for o in scene.objects
    if o.type == "MESH" and o.name[:3].isdigit()
}
assert len(source) == 215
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


def camera(name):
    cam = bpy.data.cameras.new(name)
    o = bpy.data.objects.new(name, cam)
    refs.objects.link(o)
    o.matrix_world = Matrix(VIEW["pose"]) @ Matrix.Diagonal((1, -1, -1, 1))
    K = VIEW["K"]
    fx, fy, cx, cy = K[0][0], K[1][1], K[0][2], K[1][2]
    cam.sensor_fit = "HORIZONTAL"
    cam.sensor_width = 36
    cam.lens = fx * 36 / 1280
    cam.shift_x = (640 - cx) / 1280
    cam.shift_y = (cy - 360) * fx / fy / 1280
    cam.clip_start = 0.025
    o["intrinsics"] = [fx, fy, cx, cy]


extra.append("Check_021_402")
camera(extra[-1])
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


detail = bpy.data.collections.new("A4.3 | Ceiling")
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
    o = bpy.data.objects.new("43 " + label, data)
    detail.objects.link(o)
    assign(o, k)
    if smooth:
        for f in data.polygons:
            f.use_smooth = True
    bevel(o, rounding)
    stats["parts"][label] += 1
    return o


if MODE == "final":
    render("prior43-", extra[-1:])
removed = [
    o for o in scene.objects if o.name.startswith(("42 Soffit 入户", "42 Soffit 客厅"))
]
assert len(removed) == 3
for o in removed + [source[1], source[3]]:
    drop(o)
# A single closed roof. The vertical returns also extend the facade above the window.
X = [0, 4.05, 4.10, 4.29, 5.04, 6.94, 7.41, 7.91]
Y = sorted([-d for d in [0, 0.17, 0.59, 4.4, 5.84, 9.47056465, 9.50056465, 9.67056465]])
Z = [2.66, 2.755, 2.89, 2.99]


def height(x, d):
    if 4.05 < x < 5.04 and 5.84 < d < 9.50056465:
        return 2.89
    if 4.1 < x < 7.41 and 0.17 < d < 4.4 and not (x < 4.29 and d < 0.59):
        return 2.89
    return 2.66


filled = set()
for i in range(len(X) - 1):
    for j in range(len(Y) - 1):
        x, d = (X[i] + X[i + 1]) / 2, -(Y[j] + Y[j + 1]) / 2
        if x > 6.94 and d > 9.47056465:
            continue
        for k, h in enumerate(Z[:-1]):
            if h >= height(x, d):
                filled.add((i, j, k))
points = {}
faces = []
colors = []
for index in sorted(filled):
    for axis in range(3):
        for direction in [-1, 1]:
            adjacent = list(index)
            adjacent[axis] += direction
            if tuple(adjacent) in filled:
                continue
            poly = []
            for u, v in [(0, 0), (1, 0), (1, 1), (0, 1)]:
                node = list(index)
                node[axis] += int(direction > 0)
                node[(axis + 1) % 3] += u
                node[(axis + 2) % 3] += v
                pt = tuple(arr[t] for arr, t in zip((X, Y, Z), node, strict=True))
                poly.append(points.setdefault(pt, len(points)))
            faces.append(poly if direction > 0 else poly[::-1])
            # White lower trim on the west return, full-height wall colour at the step.
            colors.append(
                int(axis != 2 and not (axis == 0 and pt[0] == 4.10 and index[2] == 0))
            )
roof = mesh("Continuous stepped ceiling", list(points), faces, "ceiling")
roof.data.materials.append(mats["wall"])
for face, c in zip(roof.data.polygons, colors, strict=True):
    face.material_index = c


bm = bmesh.new()
bm.from_mesh(roof.data)
assert (
    all(e.is_manifold and e.is_contiguous for e in bm.edges)
    and bm.calc_volume(signed=True) > 0
)
stats["roof_volume"] = bm.calc_volume()
bm.free()
roof["low_m"] = 2.66
roof["high_m"] = 2.89
roof["boundary_D"] = [4.4, 5.84]
stats["adjusted"] = []
for o in lights.objects:
    x, y, z = o.location
    if z < 2.25 or -y < 0:
        continue
    target = height(x, -y)
    if target == 2.66:
        continue
    old = z
    o.location.z = target - (0.09 if o.type == "LIGHT" else 0.005)
    stats["adjusted"].append([o.name, old, o.location.z])


# Paired lights identified from opposite views. All fittings stay in review collection.
def light_copy(template, name, x, d, z):
    obj = template.copy()
    obj.data = template.data.copy()
    obj.name = name
    lights.objects.link(obj)
    obj.location = (x, -d, z)
    return obj


left = scene.objects["Warm white.004"]
disk = scene.objects["Review fixture.006"]
for j, (x, d) in enumerate([(4.687, 3.693), (6.497, 3.644), (2.72, 4.92)]):
    z = height(x, d)
    lamp = left if j == 0 else light_copy(left, "Warm white extra", x, d, z - 0.09)
    lamp.location = (x, -d, z - 0.09)
    lamp.data.energy = 4.2 if j < 2 else 3.6
    lamp.data.size = 0.48
    light_copy(disk, "Review fixture extra", x, d, z - 0.005)
stats["paired_lights"] = [[4.687, 3.693], [6.497, 3.644]]
scene["A4"] = "v4.3 | raised pockets"
scene.camera = scene.objects[hold[0]]
stats["meshes"] = sum(o.type == "MESH" for o in scene.objects)
fx0, fy0, _, _ = scene.camera["intrinsics"]
scene.render.pixel_aspect_x = fy0 / min(fx0, fy0)
scene.render.pixel_aspect_y = fx0 / min(fx0, fy0)
if MODE == "final":
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "A43.blend"))
    bpy.ops.object.select_all(action="DESELECT")
    for mesh in scene.objects:
        if mesh.type == "MESH" and lights not in list(mesh.users_collection):
            mesh.select_set(True)
    bpy.ops.export_scene.gltf(
        use_selection=True,
        filepath=str(OUT / "A43.glb"),
        export_format="GLB",
        export_cameras=False,
        export_lights=False,
        export_apply=True,
        export_extras=True,
    )
render("lit43-", hold + extra)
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
    render("base43-", hold + extra)
stats["elapsed"] = round(time.monotonic() - clock, 2)
(OUT / "v43.json").write_text(json.dumps(stats))
