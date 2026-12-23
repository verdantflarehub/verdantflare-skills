"""Studio-only A27 release derivative. Preserve the editable master."""

import json
import math
import time
from pathlib import Path

import bpy
import numpy as np

OUT = Path.cwd()
start = time.monotonic()
bpy.ops.wm.open_mainfile(filepath=str(OUT.parents[1] / "project/main.blend"))
scene = bpy.context.scene
assert scene["A4"].startswith("v4.4 |")
lights = bpy.data.collections["A4.4 | Review lights only"]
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
scene.objects["Pivot Bedroom B"].rotation_euler.z = math.radians(42)
scene.objects["42 return quartz"].location.y += 0.000075
scene.objects["42 return quartz"].scale.y *= 0.99973243
bpy.context.view_layer.update()
report = {
    "gpu": cards[0].name,
    "lights": [
        (o.name, list(o.matrix_world.translation), o.data.energy)
        for o in lights.objects
        if o.type == "LIGHT"
    ],
    "removed": {},
}
deps = bpy.context.evaluated_depsgraph_get()
materials = []
points = []
normals = []
uv = []
indices = []
seen = set()
for o in list(scene.objects):
    if o.type != "MESH" or lights in o.users_collection:
        continue
    ev = o.evaluated_get(deps)
    m = ev.to_mesh()
    m.transform(o.matrix_world)
    m.calc_loop_triangles()
    coords = np.array([v.co[:] for v in m.vertices])
    keys = np.rint(coords * 1e6).astype(np.int64)
    slots = []
    for mat in m.materials:
        if mat not in materials:
            materials.append(mat)
        slots.append(materials.index(mat))
    layer = m.uv_layers[0].data if m.uv_layers else None
    ns = [n.vector[:] for n in m.corner_normals]
    for tri in m.loop_triangles:
        ids = list(tri.vertices)
        key = tuple(sorted(map(tuple, keys[ids])))
        if len(set(key)) < 3 or tri.area < 1e-10:
            report["degenerate"] = report.get("degenerate", 0) + 1
            continue
        if key in seen:
            report["removed"][o.name] = report["removed"].get(o.name, 0) + 1
            continue
        seen.add(key)
        points.append(coords[ids])
        normals.extend(ns[j] for j in tri.loops)
        uv.extend(layer[j].uv[:] if layer is not None else (0, 0) for j in tri.loops)
        indices.append(slots[tri.material_index])
    ev.to_mesh_clear()
    o.hide_render = True
    o.hide_set(True)
p = np.array(points)
N = len(p)
area = np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1) / 2
# Aligned dyadic squares in Morton order. Two texels inset at each edge.
W = 4096
density = 128
while True:
    sizes = 2 ** np.clip(np.ceil(np.log2(np.sqrt(area) * density + 4)), 3, 10).astype(
        int
    )
    if np.sum(sizes**2) <= W * W:
        break
    density -= 2
    assert density > 0
order = np.argsort(-sizes)
offset = np.zeros(N, dtype=int)
offset[order] = np.cumsum(sizes[order] ** 2) - sizes[order] ** 2
xy = np.stack(
    [sum(((offset >> (2 * i + b)) & 1) << i for i in range(12)) for b in (0, 1)],
    axis=-1,
)
uv1 = (
    xy[:, None, :] + 2 + (sizes[:, None, None] - 4) * np.array([[0, 0], [1, 0], [0, 1]])
) / W
mesh = bpy.data.meshes.new("A27")
mesh.from_pydata(
    p.reshape(-1, 3).tolist(), [], np.arange(N * 3).reshape(-1, 3).tolist()
)
for mat in materials:
    mesh.materials.append(mat)
mesh.polygons.foreach_set("material_index", np.array(indices, dtype=np.int32))
mesh.polygons.foreach_set("use_smooth", np.ones(N, dtype=bool))
for name, data in [("UVMap", uv), ("GI", uv1)]:
    mesh.uv_layers.new(name=name).data.foreach_set(
        "uv", np.asarray(data, dtype=np.float32).ravel()
    )
mesh.uv_layers.active_index = 0
mesh.uv_layers[0].active_render = True
mesh.update()
mesh.normals_split_custom_set(normals)
obj = bpy.data.objects.new("A27", mesh)
scene.collection.objects.link(obj)
bpy.ops.object.select_all(action="DESELECT")
obj.select_set(True)
bpy.context.view_layer.objects.active = obj
bpy.ops.export_scene.gltf(
    use_selection=True,
    filepath=str(OUT / "prep.glb"),
    export_format="GLB",
    export_texcoords=True,
)
scene.cycles.samples = 32
scene.render.image_settings.file_format = "JPEG"
scene.render.image_settings.quality = 95
for cam in list(scene.objects):
    if (
        cam.type != "CAMERA"
        or cam.name
        not in [
            "021_kitchen_012",
            "021_kitchen_227",
            "021_A_662",
            "021_B_452",
            "wet021_bathA_1890",
            "wet021_bathB_1405",
            "Check_021_130",
            "Check_021_637",
            "Check_wet021_1866",
            "Check_021_402",
            "Check_021_809",
            "Check_021_635",
        ]
        or "intrinsics" not in cam
    ):
        continue
    scene.camera = cam
    fx, fy, *_ = cam["intrinsics"]
    scene.render.pixel_aspect_x = fy / min(fx, fy)
    scene.render.pixel_aspect_y = fx / min(fx, fy)
    scene.render.filepath = str(OUT / ("clean-" + cam.name + ".jpg"))
    bpy.ops.render.render(write_still=True)
mesh.uv_layers.active_index = 1
img = bpy.data.images.new(
    "Indirect", width=W, height=W, float_buffer=True, is_data=True
)
for mat in materials:
    node = mat.node_tree.nodes.new("ShaderNodeTexImage")
    node.image = img
    mat.node_tree.nodes.active = node
scene.cycles.samples = 12
scene.cycles.max_bounces = 5
t = time.monotonic()
bpy.ops.object.bake(
    type="DIFFUSE",
    pass_filter={"INDIRECT"},
    margin=1,
    margin_type="EXTEND",
    uv_layer="GI",
)
pixels = np.empty(W * W * 4, dtype=np.float32)
img.pixels.foreach_get(pixels)
pixels = pixels.reshape(-1, 4)
report.update(
    triangles=N,
    bake=time.monotonic() - t,
    density=density,
    percentiles=np.percentile(pixels[:, :3], [50, 90, 99, 100]).tolist(),
)
pixels[:, :3] = np.clip(pixels[:, :3] / 4, 0, 1)
pixels[:, 3] = 1
img.pixels.foreach_set(pixels.ravel())
img.filepath_raw = str(OUT / "indirect.png")
img.file_format = "PNG"
img.save()
report["elapsed"] = time.monotonic() - start
(OUT / "prep.json").write_text(json.dumps(report))
