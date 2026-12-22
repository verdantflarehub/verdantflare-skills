"""Studio A4 V2. Replace the unobserved mechanical door assembly with wall infill."""

import json
from pathlib import Path

import bpy
import numpy as np

out = Path.cwd()
bpy.ops.wm.open_mainfile(filepath=str(out.parents[1] / "project/main.blend"))
scene = bpy.context.scene
objects = {int(o.name[:3]): o for o in scene.objects if o.type == "MESH"}
assert len(objects) == 242 and scene.get("a4_island")
assert all(
    objects[i].name[4:] == n
    for i, n in enumerate(
        ["Utility leaf", "Panel relief", "Panel relief", "Latch"], 138
    )
)


def bounds(o):
    v = np.array(o.bound_box)
    return [v.min(0).tolist(), v.max(0).tolist()]


record = {o.name: bounds(o) for o in objects.values() if 138 <= int(o.name[:3]) <= 141}
for i in [139, 140, 141]:
    bpy.data.objects.remove(objects[i], do_unlink=True)
obj = objects[138]
obj.name = "138 Mech infill"
obj["entrance"] = "未见"
obj.data = bpy.data.meshes.new("Mech infill")
v = [[x, y, z] for x in [3.93, 4.05] for y in [-6.38, -5.60] for z in [0, 2.05]]
faces = [
    [0, 1, 3, 2],
    [4, 6, 7, 5],
    [0, 4, 5, 1],
    [2, 3, 7, 6],
    [0, 2, 6, 4],
    [1, 5, 7, 3],
]
obj.data.from_pydata(v, [], faces)
obj.data.update()
uv = obj.data.uv_layers.new(name="A4")
for j, p in enumerate(obj.data.polygons):
    for li, (u, w) in zip(
        p.loop_indices, [(0, 0), (1, 0), (1, 1), (0, 1)], strict=True
    ):
        uv.data[li].uv = (
            (j % 3 * 256 + 6 + 244 * u) / 768,
            (j // 3 * 544 + 6 + 532 * w) / 1088,
        )
mat = bpy.data.materials.new("BaseColor_13_0_photo")
mat.use_nodes = True
mat["role"] = "photo"
mat["room"] = objects[87].users_collection[0].name
mat.diffuse_color = (0.56, 0.53, 0.50, 1)
obj.data.materials.append(mat)
scene["Mech_entry"] = "未见"
(out / "wall.json").write_text(
    json.dumps({"before": record, "after": bounds(obj)}, indent=2)
)
bpy.ops.wm.save_as_mainfile(filepath=str(out / "wall.blend"))
bpy.ops.export_scene.gltf(
    filepath=str(out / "wall.glb"),
    export_format="GLB",
    export_extras=True,
    export_cameras=False,
    export_yup=True,
)
