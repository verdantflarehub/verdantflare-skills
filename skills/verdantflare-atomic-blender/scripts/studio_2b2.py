"""Pack approved 2B2 geometry and registered views for Studio script.run_project.

Run with the T1.5 output root and a destination Python file. No local Blender needed.
"""
import base64
import hashlib
import json
import sys
import zlib
from pathlib import Path

import numpy as np

SHA = "52d038e08a22ac7e694ea2d6b16cbb11b4cf1bf1f72f639a7bbf38fa9179c017"
VIEWS = ("021_kitchen_097", "021_B_452", "wet021_bathB_1405")
# Inclusive component IDs in this specific GLB. Never reuse on a different digest.
ROOMS = {
    "公共结构": "0-7 10-13",
    "入户": "8-9 14 80 93 150-153 155",
    "卧室A": "15-23 70 72-75 77-78",
    "客厅": "24-31 41",
    "卧室B": "32-40 71 94-95",
    "阳台": "42-69",
    "卫浴A": "76 79 81-82 156-179 226-230 237-239",
    "Mech": "83-87 138-141 154",
    "洗衣": "88-92 133-137 142-149",
    "卫浴B": "96-100 192-215 231-236 240-241",
    "厨房": "101-102 110-132",
    "衣帽间A": "103-105 180-191",
    "衣帽间B": "106-109 216-225",
}


def pack(root):
    import trimesh

    def read(path):
        return json.loads((root / (path + ".json")).read_bytes())

    path = root / "wet021/revised/2B2.glb"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == SHA
    rooms = {}
    for room, ranges in ROOMS.items():
        for span in ranges.split():
            ids = list(map(int, span.split("-")))
            for i in range(ids[0], ids[-1] + 1):
                assert i not in rooms
                rooms[i] = room
    scene = trimesh.load_scene(path, process=False)
    parts = []
    for name in sorted(scene.graph.nodes_geometry):
        transform, key = scene.graph[name]
        mesh = scene.geometry[key].copy().apply_transform(transform)
        assert int(name[:3]) == len(parts)
        parts.append((name, rooms[len(parts)], mesh.vertices.tolist(), mesh.faces.tolist()))
    assert len(parts) == len(rooms) == 242
    cams = {}

    def add(name, transform, pose, k, w=1280, h=720):
        mat = np.array(transform) @ np.reshape(pose, (4, 4)) @ np.diag([1, -1, -1, 1])
        mat[:3, :3] /= np.linalg.norm(mat[:3, 0])
        np.testing.assert_allclose(np.linalg.det(mat[:3, :3]), 1, atol=1e-5)
        cams[name] = (mat.tolist(), k[:4], w, h)

    t = read("019/whole-2b2/alignment")["scene_to_plan"]
    for c in read("019/reference/cameras_extrinsics")["cameras"]:
        add("019_" + c["name"], t, c["c2w_opencv"], c["params"], c["width"], c["height"])
    fits = read("021/survey/fits")
    fits["kitchen"] = {"candidate": read("021/survey/kitchen")}
    poses = read("021/survey/cams")
    for file in sorted((root / "021/inspection").glob("*.png")):
        key, tick = file.stem.split("_")
        c = poses[str(int(tick))]
        add("021_" + file.stem, fits[key]["candidate"], c["pose"], c["K"])
    poses = read("wet021/survey/poses")
    fits = read("wet021/transforms")
    for key, ticks in read("wet021/targets").items():
        for tick in ticks:
            c = poses[str(tick)]
            assert [c["model"], c["segment"]] == fits[key]["id"]
            add(f"wet021_{key}_{tick}", fits[key]["matrix"], c["pose"], c["K"])
    assert set(VIEWS) <= cams.keys()
    print(len(parts), len(cams))
    return base64.b64encode(zlib.compress(json.dumps([parts, cams]).encode(), 9)).decode()


def build(payload):
    import bpy
    from mathutils import Matrix

    parts, cams = json.loads(zlib.decompress(base64.b64decode(payload)))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene["source_sha256"] = SHA
    scene["scale_basis"] = "Common-object estimate, metres, Z up"
    groups = {}
    for name in [*ROOMS, "配准相机"]:
        groups[name] = bpy.data.collections.new(name)
        scene.collection.children.link(groups[name])
    for name, room, verts, faces in parts:
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        groups[room].objects.link(obj)
        obj.color = [((int(name[:3]) * k) % 251) / 251 for k in (43, 83, 137)] + [1]
    refs = groups["配准相机"]
    for name, (pose, k, w, h) in cams.items():
        fx, fy, cx, cy = k
        cam = bpy.data.cameras.new(name)
        cam.sensor_fit = "HORIZONTAL"
        cam.sensor_width = 36
        cam.lens = 36 * fx / w
        cam.shift_x = (w / 2 - cx) / w
        cam.shift_y = (cy - h / 2) * fx / fy / w
        cam.clip_start = .01
        cam.display_size = .07
        obj = bpy.data.objects.new(name, cam)
        refs.objects.link(obj)
        obj.matrix_world = Matrix(pose)
        obj["intrinsics"] = list(map(float, k))
        obj["size"] = [w, h]
    r = scene.render
    r.engine = "CYCLES"
    scene.cycles.samples = 4
    scene.cycles.use_denoising = False
    scene.world = bpy.data.worlds.new("Sky")
    scene.world.color = (.8, .8, .8)
    r.resolution_percentage = 100
    r.image_settings.file_format = "PNG"
    r.film_transparent = True
    out = Path.cwd()

    def view(name):
        scene.camera = refs.objects[name]
        _, (fx, fy, _, _), w, h = cams[name]
        r.resolution_x, r.resolution_y = w, h
        r.pixel_aspect_x, r.pixel_aspect_y = fy/min(fx, fy), fx/min(fx, fy)

    view(VIEWS[0])
    refs.hide_viewport = refs.hide_render = True
    r.filepath = "//renders/"
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "2B2.blend"))
    refs.hide_viewport = refs.hide_render = False
    # A second unlit object-ID pass makes boundaries visible even on coplanar walls.
    mat = bpy.data.materials.new("Audit")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    emit = nodes.new("ShaderNodeEmission")
    links.new(emit.outputs[0], next(n for n in nodes if n.type == "OUTPUT_MATERIAL").inputs[0])
    normal = nodes.new("ShaderNodeNewGeometry").outputs["Normal"]
    dot = nodes.new("ShaderNodeVectorMath")
    dot.operation = "DOT_PRODUCT"
    dot.inputs[1].default_value = (.18, .32, .39)
    links.new(normal, dot.inputs[0])
    bias = nodes.new("ShaderNodeMath")
    bias.operation = "ADD"
    bias.inputs[1].default_value = .55
    links.new(dot.outputs["Value"], bias.inputs[0])
    for mesh in bpy.data.meshes:
        mesh.materials.append(mat)
    scene.view_settings.view_transform = "Standard"
    for suffix, socket in [("", bias.outputs[0]), ("_id", nodes.new("ShaderNodeObjectInfo").outputs["Color"])]:
        links.new(socket, emit.inputs[0])
        for name in VIEWS:
            view(name)
            r.filepath = str(out / (name + suffix + ".png"))
            bpy.ops.render.render(write_still=True)
    (out / "counts.json").write_text(json.dumps({k: len(v.objects) for k, v in groups.items()}))


PAYLOAD = None
if __name__ == "__main__":
    if PAYLOAD:
        build(PAYLOAD)
    else:
        encoded = pack(Path(sys.argv[1]))
        src = Path(__file__).read_text(encoding="utf8")
        Path(sys.argv[2]).write_text(src.replace("PAYLOAD = None", f"PAYLOAD = {encoded!r}", 1), encoding="utf8")
