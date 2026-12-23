"""Studio Blender 4.5. Load the approved immutable structural source, add v4 finishes and fixtures."""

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
from mathutils import Vector

MODE = "preview"
PARTS = []
OUT = Path.cwd()
HOLD = [
    "021_kitchen_012",
    "021_kitchen_227",
    "021_A_662",
    "021_B_452",
    "wet021_bathA_1890",
    "wet021_bathB_1405",
]
start = time.monotonic()
bpy.ops.wm.open_mainfile(filepath=str(OUT.parents[1] / "project/main.blend"))
scene = bpy.context.scene
source = [o for o in scene.objects if o.type == "MESH"]
assert len(source) == 239 and scene["Mech_entry"] == "未见"
raw = b""
for name, digest in PARTS:
    chunk = (OUT.parent / "a4v4data" / name).read_bytes()
    assert hashlib.sha256(chunk).hexdigest() == digest
    raw += chunk
z = zipfile.ZipFile(io.BytesIO(raw))
colors = json.loads(z.read("palette.json"))
meta = json.loads(z.read("materials.json"))
parts = json.loads(z.read("parts.json"))
colors.update(
    reveal=[55, 53, 51],
    wine=[86, 77, 68],
    glass=[233, 239, 240],
    smoke=[59, 64, 66],
    mirror=[251, 251, 251],
    micro=[100] * 3,
    stove=[100] * 3,
)


def collection(label):
    obj = bpy.data.collections.new(label)
    scene.collection.children.link(obj)
    return obj


fixtures = collection("A4.4 | Fixed details")
finishes = collection("A4.4 | Finishes")
lights = collection("A4.4 | Review lights only")
materials = {}
params = {}
with tempfile.TemporaryDirectory() as temp:
    for k, col in colors.items():
        mat = bpy.data.materials.new("V4_" + k)
        materials[k] = mat
        mat.use_nodes = True
        nt = mat.node_tree
        bs = nt.nodes.get("Principled BSDF")
        val = [((v / 255 + 0.055) / 1.055) ** 2.4 for v in col] + [1]
        mat.diffuse_color = val
        bs.inputs["Base Color"].default_value = val
        metal, rough = {
            "mirror": (1, 0.016),
            "glass": (0, 0.085),
            "smoke": (0.16, 0.23),
            "frame": (0.75, 0.32),
            "rail": (0.68, 0.37),
            "mirrorframe": (0.6, 0.29),
            "steel": (0.88, 0.32),
            "sink": (0.88, 0.25),
            "tap": (0.86, 0.135),
            "black": (0.55, 0.30),
            "appliance": (0.25, 0.22),
            "micro": (0.32, 0.28),
            "stove": (0.4, 0.28),
            "wood": (0, 0.29),
            "carpet": (0, 0.96),
            "tile": (0, 0.4),
            "floor_tile": (0, 0.5),
            "china": (0, 0.21),
            "tub": (0, 0.25),
            "stone": (0, 0.28),
            "darkstone": (0, 0.29),
            "wall": (0, 0.82),
            "ceiling": (0, 0.88),
        }.get(k, (0, 0.47))
        bs.inputs["Metallic"].default_value = metal
        bs.inputs["Roughness"].default_value = rough
        params[k] = [col, metal, rough]
        if k == "glass":
            bs.inputs["Transmission Weight"].default_value = 0.93
            bs.inputs["IOR"].default_value = 1.49
        if k in meta or k in ("micro", "stove"):
            path = Path(temp) / (k + (".jpg" if k in meta else ".png"))
            path.write_bytes(z.read(path.name))
            img = bpy.data.images.load(str(path), check_existing=False)
            img.pack()
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = img
            tex.location = (-480, 220)
            nt.links.new(tex.outputs[0], bs.inputs["Base Color"])


def assign(i):
    if i in [0, 2, 4]:
        return "wood"
    if i in [1, 3, 5]:
        return "ceiling"
    if i in [17, 33] or 18 <= i <= 22 or 25 <= i <= 30 or 34 <= i <= 39:
        return "frame"
    if i == 42:
        return "floor_tile"
    if 43 <= i <= 69:
        return "rail"
    if i in (110, 120, 126, 130):
        return "base"
    if i in (119, 122, 125, 128, 132, 137, 155, 184, 186, 188, 190, 220, 222, 224):
        return "upper"
    if i in (111, 121, 127):
        return "stone"
    if i == 124:
        return "appliance"
    if 112 <= i <= 116:
        return "sink"
    if i in (117, 118, 174, 177, 210, 213, 237, 238, 239, 240, 241):
        return "tap"
    if i in (123, 129, 131, 133, 135, 154, 185, 187, 189, 191, 221, 223, 225, 233, 234):
        return "steel"
    if i in (134, 136):
        return "smoke"
    if i in (142, 143, 144, 146, 147, 148, 150, 151, 152):
        return "door"
    if i in (145, 149, 153, 236):
        return "black"
    if i in (158, 159, 194, 195):
        return "darkstone"
    if i in (172, 175, 208, 211):
        return "mirror"
    if i in (173, 176, 178, 179, 180, 209, 212, 214, 215, 216):
        return "china"
    if 156 <= i <= 171 or 192 <= i <= 207:
        return "vanity"
    if 226 <= i <= 230:
        return "tub"
    if 231 <= i <= 235:
        return "tile"
    if i in (181, 182, 183, 217, 218, 219):
        return "trim"
    return "wall"


def shade(obj, mat):
    mesh = obj.data
    mesh.materials.clear()
    mesh.materials.append(materials[mat])
    if mat not in meta and mat not in ("micro", "stove"):
        return
    uv = mesh.uv_layers.active or mesh.uv_layers.new()
    for poly in mesh.polygons:
        axis = max(range(3), key=lambda j: abs(poly.normal[j]))
        for loop in poly.loop_indices:
            x, y, h = obj.matrix_world @ mesh.vertices[mesh.loops[loop].vertex_index].co
            u, v = [(-y, h), (x, h), (x, y)][axis]
            if mat in meta:
                a, b = meta[mat]["repeat_m"]
                uv.data[loop].uv = (u / a, v / b)
            elif mat == "micro":
                uv.data[loop].uv = ((-y - 7.211) / 0.758, (h - 1.4235) / 0.413)
            else:
                uv.data[loop].uv = ((-y - 7.213) / 0.754, (h - 0.7205) / 0.131)


for obj in source:
    i = int(obj.name[:3])
    if i == 149:
        # Pair the black latches across the meeting stile; leave both leaves unchanged.
        obj.location.y += 0.668
    shade(obj, assign(i))


# Group disjoint boxes by component and finish, avoiding hundreds of draw calls.
def skin(name, m, x, y, z, w, d, h):
    parts.append([name, m, x, y, z, w, d, h, 0])


for x, X in [(0.17, 3.6), (7.54, 11.09)]:
    skin("bedroom", "carpet", (x + X) / 2, 2.20, 0.0015, X - x, 4.06, 0.003)
for x, X, y, Y in [
    (0.17, 1.76, 4.36, 7.80),
    (1.76, 2.84, 6.11, 7.80),
    (9.31, 11.09, 4.36, 7.68),
    (8.08, 9.31, 5.54, 7.68),
]:
    skin(
        "bath floor",
        "floor_tile",
        (x + X) / 2,
        (y + Y) / 2,
        0.0015,
        X - x,
        Y - y,
        0.003,
    )
for x, X, y, Y in [(0.17, 2.22, 7.8, 9.5), (8.08, 11.09, 7.68, 9.5)]:
    skin("closet", "carpet", (x + X) / 2, (y + Y) / 2, 0.0015, X - x, Y - y, 0.003)
for x, y, w, d in [
    (2.836, 6.924, 0.008, 1.626),
    (2.445, 6.114, 0.79, 0.008),
    (2.445, 7.731, 0.79, 0.008),
    (8.084, 6.45, 0.008, 1.82),
    (8.59, 5.544, 1.02, 0.008),
    (8.59, 7.356, 1.02, 0.008),
]:
    skin("tile lining", "tile", x, y, 1.2, w, d, 2.4)
groups = defaultdict(list)
for tag, k, *spec in parts:
    groups[tag.split(".")[0], k].append(spec)
for (tag, k), boxes in groups.items():
    vs = []
    faces = []
    for x, y, h, w, d, H, angle in boxes:
        offset = len(vs)
        for a, b, c in [
            (-1, -1, -1),
            (1, -1, -1),
            (1, 1, -1),
            (-1, 1, -1),
            (-1, -1, 1),
            (1, -1, 1),
            (1, 1, 1),
            (-1, 1, 1),
        ]:
            u = b * d / 2
            v = c * H / 2
            vs.append(
                (
                    x + a * w / 2,
                    -y + u * math.cos(angle) + v * math.sin(angle),
                    h - u * math.sin(angle) + v * math.cos(angle),
                )
            )
        for face in [
            (3, 2, 1, 0),
            (4, 5, 6, 7),
            (0, 1, 5, 4),
            (1, 2, 6, 5),
            (2, 3, 7, 6),
            (3, 0, 4, 7),
        ]:
            faces.append([offset + j for j in face])
    mesh = bpy.data.meshes.new(tag + "_" + k)
    mesh.from_pydata(vs, [], faces)
    mesh.update()
    obj = bpy.data.objects.new("Detail " + tag + " " + k, mesh)
    (
        finishes
        if tag in ["tile lining", "bath floor", "bedroom", "closet"]
        else fixtures
    ).objects.link(obj)
    shade(obj, k)
    if k not in meta and k not in ("micro", "stove", "glass"):
        mod = obj.modifiers.new("Machined edge", "BEVEL")
        mod.width = 0.0018
        mod.segments = 2
        mod.harden_normals = True
for m in list(bpy.data.materials):
    if not m.users:
        bpy.data.materials.remove(m)
for img in list(bpy.data.images):
    if not img.users and img.name.startswith("BaseColor"):
        bpy.data.images.remove(img)
for obj in scene.objects:
    if obj.type == "LIGHT":
        obj.hide_render = True


def light(n, x, y, z, p, sz, color, side=False):
    data = bpy.data.lights.new(n, "AREA")
    data.energy = p * (
        0.34 if side else ((0.51 if y > 4 else 0.091) if x < 3 or x > 8 else 0.233)
    )
    data.shape = "DISK"
    data.size = sz
    data.color = color
    lamp = bpy.data.objects.new(n, data)
    lights.objects.link(lamp)
    lamp.visible_glossy = not side and z < 2.5
    lamp.location = (x, -y, z)
    if side:
        lamp.rotation_euler = Vector((0, -1, -0.23)).to_track_quat("-Z", "Y").to_euler()


for x, width in [(1.92, 1.46), (5.59, 2.46), (9.27, 2.34)]:
    light("Sky", x, -0.38, 1.64, 340 * width, width, (0.54, 0.81, 1), True)
for x, y, p, w in [
    (1.92, 2.64, 62, 1.2),
    (9.22, 2.65, 64, 1.2),
    (4.47, 1.12, 49, 0.40),
    (6.76, 1.12, 49, 0.4),
    (5.65, 3.85, 61, 1.1),
    (5.58, 6.14, 64, 0.52),
    (5.58, 7.16, 64, 0.52),
    (6.86, 6.63, 45, 0.52),
    (6.86, 7.95, 45, 0.52),
    (4.75, 8.64, 48, 0.55),
    (1.12, 5.37, 54, 0.58),
    (1.1, 6.72, 56, 0.58),
    (2.36, 6.94, 27, 0.55),
    (10.04, 5.35, 55, 0.6),
    (10.02, 6.62, 55, 0.6),
    (8.58, 6.37, 33, 0.55),
    (1.36, 8.5, 34, 0.7),
    (9.46, 8.57, 34, 0.7),
]:
    light("Warm white", x, y, 2.57, p, w, (1, 0.92, 0.82))
for y in [6.77, 8.33]:
    light("Counter", 7.72, y, 1.405, 8, 0.35, (1, 0.95, 0.89))
# Review-only hanging fixtures and small luminous discs; created before saving, excluded from GLB.
diffuser = bpy.data.materials.new("Review lamp diffuser")
diffuser.use_nodes = True
db = diffuser.node_tree.nodes.get("Principled BSDF")
db.inputs["Emission Color"].default_value = (1, 0.91, 0.79, 1)
db.inputs["Emission Strength"].default_value = 4.7


def disk(x, y, z, r1, r2, h, material):
    bpy.ops.mesh.primitive_cone_add(
        vertices=40, radius1=r1, radius2=r2, depth=h, location=(x, -y, z)
    )
    ob = bpy.context.object
    for old in list(ob.users_collection):
        old.objects.unlink(ob)
    lights.objects.link(ob)
    ob.data.materials.append(material)
    ob.visible_shadow = False
    ob.name = "Review fixture"


for y in (6.14, 7.16):
    disk(5.58, y, 2.396, 0.006, 0.006, 0.526, materials["black"])
    disk(5.58, y, 2.115, 0.118, 0.049, 0.15, materials["black"])
    disk(5.58, y, 2.038, 0.113, 0.113, 0.005, diffuser)
for lamp in list(lights.objects):
    if (
        lamp.type == "LIGHT"
        and lamp.name.startswith("Warm white")
        and lamp.data.size < 0.9
    ):
        x, y, z = lamp.location
        if abs(x - 5.58) > 0.01:
            disk(x, -y, 2.655, 0.063, 0.063, 0.007, diffuser)
scene.world = bpy.data.worlds.new("Overcast daylight")
scene.world.use_nodes = True
bg = scene.world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.95, 0.965, 1, 1)
world = scene.world.node_tree
path = world.nodes.new("ShaderNodeLightPath")
mix = world.nodes.new("ShaderNodeMixRGB")
mix.inputs[1].default_value = (0.16, 0.23, 0.30, 1)
mix.inputs[2].default_value = (2.55, 2.64, 2.75, 1)
world.links.new(path.outputs["Is Camera Ray"], mix.inputs[0])
world.links.new(mix.outputs[0], bg.inputs[0])
bg.inputs[1].default_value = 1
scene.render.engine = "CYCLES"
scene.render.film_transparent = False
scene.render.resolution_x = 1280
scene.render.resolution_y = 720
scene.render.resolution_percentage = 50 if MODE == "preview" else 100
scene.render.image_settings.file_format = "PNG"
scene.view_settings.view_transform = "AgX"
scene.view_settings.exposure = -0.85
scene.view_settings.look = "AgX - Medium High Contrast"
scene.cycles.samples = 6 if MODE == "preview" else 32
scene.cycles.use_denoising = True
scene.cycles.max_bounces = 7
scene.cycles.diffuse_bounces = 4
scene.cycles.sample_clamp_indirect = 6
scene["A4"] = "v4 | neutral surface calibration and fixed details"
stats = {
    "mode": MODE,
    "params": params,
    "boxes": len(parts),
    "lights": len(lights.objects),
    "timings": {},
}
scene.cycles.device = "CPU"
prefs = bpy.context.preferences.addons["cycles"].preferences
for device in ["OPTIX", "CUDA"]:
    try:
        prefs.compute_device_type = device
        prefs.refresh_devices()
        gpu = [d for d in prefs.devices if d.type == device and "5090" in d.name]
        if gpu:
            for d in prefs.devices:
                d.use = d in gpu
            scene.cycles.device = "GPU"
            stats["gpu"] = [d.name for d in gpu]
            break
    except (TypeError, RuntimeError):
        pass
assert scene.cycles.device == "GPU"
stats["device"] = scene.cycles.device
scene.camera = scene.objects[HOLD[0]]
fx0, fy0, _, _ = scene.camera["intrinsics"]
scene.render.pixel_aspect_x = fy0 / min(fx0, fy0)
scene.render.pixel_aspect_y = fx0 / min(fx0, fy0)
if MODE == "final":
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "A4v4.blend"))
    bpy.ops.object.select_all(action="DESELECT")
    for mesh in scene.objects:
        if mesh.type == "MESH" and lights not in list(mesh.users_collection):
            mesh.select_set(True)
    bpy.ops.export_scene.gltf(
        use_selection=True,
        filepath=str(OUT / "A4v4.glb"),
        export_format="GLB",
        export_cameras=False,
        export_lights=False,
        export_apply=True,
        export_extras=True,
    )
refs = bpy.data.collections["配准相机"]
refs.hide_render = refs.hide_viewport = False


def render(prefix):
    for name in HOLD:
        t = time.monotonic()
        scene.camera = scene.objects[name]
        fx, fy, _, _ = scene.camera["intrinsics"]
        scene.render.pixel_aspect_x = fy / min(fx, fy)
        scene.render.pixel_aspect_y = fx / min(fx, fy)
        scene.render.filepath = str(OUT / (prefix + name + ".png"))
        bpy.ops.render.render(write_still=True)
        stats["timings"][prefix + name] = round(time.monotonic() - t, 2)


render("lit-")
if MODE == "final":
    lights.hide_render = True
    for k, mat in materials.items():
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
    bg.inputs[1].default_value = 0.32
    render("base-")
stats["elapsed"] = round(time.monotonic() - start, 2)
(OUT / "v4.json").write_text(json.dumps(stats))
