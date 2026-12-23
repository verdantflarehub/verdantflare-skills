"""A4.2 on the v4.1 archive. Preserve the structural shell."""

import hashlib
import io
import json
import tempfile
import time
import zipfile
from collections import defaultdict
from pathlib import Path

import bpy

MODE = "preview"
PARTS = []
OUT = Path.cwd()
clock = time.monotonic()
bpy.ops.wm.open_mainfile(filepath=str(OUT.parents[1] / "project/main.blend"))
scene = bpy.context.scene
assert scene["A4"].startswith("v4.1 |") and scene["Mech_entry"] == "未见"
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
extra = ["Check_021_130", "Check_021_637", "Check_wet021_1866"]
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


detail = bpy.data.collections.new("A4.2 | A26")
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
    o = bpy.data.objects.new("42 " + label, data)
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
        path = Path(tmp) / ("42_" + k + ".jpg")
        path.write_bytes(archive.read(k + ".jpg"))
        pic = bpy.data.images.load(str(path))
        pic.pack()
        bs(k).inputs["Base Color"].links[0].from_node.image = pic
        for o in list(scene.objects):
            if o.type == "MESH" and o.active_material == mats[k]:
                surface_uv(o, k)

scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1
stats["zones"] = cfg["zones"]
stats["adjusted"] = []
# Lower edge profile extruded along -Y. No internal faces between steps.
for j, (label, x, y, X, Y, h) in enumerate(cfg["zones"]):
    top = 2.6595
    profile = [(x, 2.66 - h), (X, 2.66 - h)]
    if j == 2:
        profile = [(x, 2.46), (3.915, 2.46), (3.915, 2.53), (X, 2.53)]
    profile.extend([(X, top), (x, top)])
    n = len(profile)
    faces = [tuple(reversed(range(n))), tuple(range(n, n * 2))]
    for i in range(n):
        k = (i + 1) % n
        faces.append((i, k, n + k, n + i))
    ob = mesh(
        "Soffit " + label + " 推定",
        [(u, -v, z) for v in [y, Y] for u, z in profile],
        faces,
        "ceiling",
    )
    ob["extent"] = "未见后端推定"
    ob["drop_m"] = h if j != 2 else 0.20
    if j == 2:
        ob["steps_m"] = [0.20, 0.13]
    if j in [0, 1, 2, 3, 4]:
        ob.data.materials.append(mats["wall"])
        for face in ob.data.polygons:
            if abs(face.normal.z) < 0.1:
                face.material_index = 1
    for o in lights.objects:
        u, v, z = o.location
        if x <= u <= X and y <= -v <= Y and z > 2.49:
            o.location.z -= h
            stats["adjusted"].append([o.name, z, o.location.z])
# Grille in the visible entry fascia. Openings suggested by shallow slats.
box("entry grille", "trim", 4.053, 7.46, 2.225, 0.006, 0.36, 0.18)
for j in range(12):
    box("vent slot", "reveal", 4.057, 7.32 + 0.025 * j, 2.225, 0.002, 0.008, 0.14, 0)


# Counter over the existing return carcass
def clip_height(o, z):
    for v in o.data.vertices:
        p = o.matrix_world @ v.co
        if p.z > z:
            p.z = z
            v.co = o.matrix_world.inverted() @ p
    o.data.update()


clip_height(source[130], 0.855)
slab = box("return quartz", "stone", 7.46, 9.0203, 0.8775, 0.98, 0.5606, 0.045, 0)
bpy.context.view_layer.update()
uv = slab.data.uv_layers.new()
for j, l in enumerate(slab.data.loops):
    x, y, z = slab.matrix_world @ slab.data.vertices[l.vertex_index].co
    uv.data[j].uv = (x / 1.3, y / 1.3)
for row in range(5):
    for j in range(-1, 6):
        u = j * 0.26 + 0.13 * (row % 2)
        for side, length in [(0, 0.548), (1, 0.968)]:
            a, b = max(0, u), min(length, u + 0.26)
            if b - a < 0.005:
                continue
            z = 0.952 + row * 0.104
            if side:
                box(
                    "fridge splash",
                    "china",
                    6.97 + (a + b) / 2,
                    9.294,
                    z,
                    b - a - 0.003,
                    0.012,
                    0.101,
                )
            else:
                box(
                    "corner splash",
                    "china",
                    7.944,
                    8.74 + (a + b) / 2,
                    z,
                    0.012,
                    b - a - 0.003,
                    0.101,
                )
removed = []
for o in list(scene.objects):
    if o.name.startswith("41 skirt extension") and abs(o.location.y + 0.1775) < 0.001:
        removed.append(o.name)
        drop(o)
assert len(removed) == 2, removed
stats["removed"] = removed
# Keep the structural sills intact. Front frame covers sill down to the floor.
for x, X in [(1.19, 2.65), (8.1, 10.44)]:
    box("floor rail", "frame", (x + X) / 2, 0.172, 0.0525, X - x, 0.004, 0.105, 0)
bs("darkstone").inputs["Roughness"].default_value = 0.085
for k, col in [
    ("steel", [212, 213, 214]),
    ("sink", [204, 206, 208]),
    ("tap", [235, 236, 237]),
]:
    tint(k, col)
    bs(k).inputs["Metallic"].default_value = 0.78
    bs(k).inputs["Roughness"].default_value = 0.18 if k != "tap" else 0.105
scene["A4"] = "v4.2 | A26"
scene.camera = scene.objects[hold[0]]
stats["meshes"] = sum(o.type == "MESH" for o in scene.objects)
fx0, fy0, _, _ = scene.camera["intrinsics"]
scene.render.pixel_aspect_x = fy0 / min(fx0, fy0)
scene.render.pixel_aspect_y = fx0 / min(fx0, fy0)
if MODE == "final":
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "A42.blend"))
    bpy.ops.object.select_all(action="DESELECT")
    for mesh in scene.objects:
        if mesh.type == "MESH" and lights not in list(mesh.users_collection):
            mesh.select_set(True)
    bpy.ops.export_scene.gltf(
        use_selection=True,
        filepath=str(OUT / "scene.glb"),
        export_format="GLB",
        export_cameras=False,
        export_lights=False,
        export_apply=True,
        export_extras=True,
    )
render("lit42-", hold + extra)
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
    render("base42-", hold + extra)
stats["elapsed"] = round(time.monotonic() - clock, 2)
(OUT / "v42.json").write_text(json.dumps(stats))
