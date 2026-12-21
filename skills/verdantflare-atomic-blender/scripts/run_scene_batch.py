"""Template for Blender instance MCP only. Use pack_scene_batch.py to populate."""
import base64
import json
import zlib
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

DATA = None


def run(data):
    if not data or bpy.data.filepath:
        raise ValueError("Expected a populated script and a factory-startup worker")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene["scale_basis"] = "common-object estimate, not surveyed"

    def collection(name, reference=False):
        group = bpy.data.collections.new(name)
        scene.collection.children.link(group)
        group.hide_render = reference
        group.hide_viewport = reference
        return group

    refs = collection("GLB reference", True)
    planes = collection("Audit planes - unclassified", True)
    cameras = collection("Original cameras")
    model = collection("Measured blockout")

    def mesh(name, vertices, faces, group):
        geom = bpy.data.meshes.new(name)
        geom.from_pydata(vertices, [], faces)
        geom.update()
        obj = bpy.data.objects.new(name, geom)
        group.objects.link(obj)
        return obj

    for name, count, encoded in data["parts"]:
        buf = zlib.decompress(base64.b64decode(encoded))
        verts = np.frombuffer(buf, "<f4", count * 3).reshape(-1, 3)
        faces = np.frombuffer(buf, "<i4", offset=count * 12).reshape(-1, 3)
        mesh(name, verts.tolist(), faces.tolist(), refs)
    for name, center, normal in data["planes"]:
        obj = mesh(name, [(-3,-3,0), (3,-3,0), (3,3,0), (-3,3,0)], [(0,1,2,3)], planes)
        obj.location = center
        obj.rotation_euler = Vector(normal).to_track_quat("Z", "Y").to_euler()
        obj.display_type = "WIRE"
    for name, bounds in data["model"]["boxes"].items():
        x, y, z, X, Y, Z = bounds
        if not (x < X and y < Y and z < Z):
            raise ValueError(name)
        mesh(name, [(x,y,z),(X,y,z),(X,Y,z),(x,Y,z),(x,y,Z),(X,y,Z),(X,Y,Z),(x,Y,Z)],
             [(3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)], model)

    views = []
    for name, w, h, (fx, fy, cx, cy), matrix, held in data["cameras"]:
        cam = bpy.data.cameras.new(name)
        cam.sensor_fit = "HORIZONTAL"
        cam.sensor_width = 36
        cam.lens = 36 * fx / w
        cam.shift_x = (w / 2 - cx) / w
        cam.shift_y = (cy - h / 2) * fx / fy / w
        cam.clip_start = 0.01
        cam.display_size = 0.08
        obj = bpy.data.objects.new(name, cam)
        cameras.objects.link(obj)
        obj.matrix_world = Matrix(matrix)
        obj["held_out"] = held
        if held:
            views.append((obj, w, h, fx, fy))
    render = scene.render
    render.engine = "CYCLES"
    scene.cycles.samples = 2
    scene.cycles.use_denoising = False
    scene.world = bpy.data.worlds.new("Diffuse sky")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes.get("Background").inputs["Strength"].default_value = 1.0
    render.resolution_percentage = 100
    render.image_settings.file_format = "PNG"
    render.film_transparent = True
    output = Path.cwd()
    for index, (obj, w, h, fx, fy) in enumerate(views):
        scene.camera = obj
        render.pixel_aspect_x, render.pixel_aspect_y = fy/min(fx,fy), fx/min(fx,fy)
        render.resolution_x, render.resolution_y = w, h
        render.filepath = "//" + Path(obj.name).stem + ".png"
        if index == 0:
            bpy.ops.wm.save_as_mainfile(filepath=str(output / "blockout.blend"))
        render.filepath = str(output / (Path(obj.name).stem + ".png"))
        bpy.ops.render.render(write_still=True)
    (output / "report.json").write_text(json.dumps(dict(cameras=len(cameras.objects),
        planes=len(planes.objects), boxes=len(model.objects), views=len(views))))


if __name__ == "__main__":
    run(DATA)
