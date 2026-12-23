"""Pack the A4 atlas files in the active Studio project and render fixed holdouts."""

import hashlib
import io
import tempfile
import zipfile
from pathlib import Path

import bpy

OUT = Path.cwd()
HOLD = [
    "021_kitchen_012",
    "021_kitchen_227",
    "021_A_662",
    "021_B_452",
    "wet021_bathA_1890",
    "wet021_bathB_1405",
]
PARTS = []


def apply():
    bpy.ops.wm.open_mainfile(filepath=str(OUT.parents[1] / "project/main.blend"))
    scene = bpy.context.scene
    assert (
        scene["Mech_entry"] == "未见"
        and len([o for o in scene.objects if o.type == "MESH"]) == 239
    )
    data = b""
    for name, digest in PARTS:
        piece = (OUT.parent / "a4v3data" / name).read_bytes()
        assert hashlib.sha256(piece).hexdigest() == digest
        data += piece
    installed = {}
    extra = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z, tempfile.TemporaryDirectory() as tmp:
        for mat in bpy.data.materials:
            if not mat.users or not mat.get("role"):
                continue
            key = mat.name.rsplit("_", 1)[0]
            if key not in installed:
                path = Path(tmp) / (key + ".jpg")
                path.write_bytes(z.read(path.name))
                im = bpy.data.images.load(str(path), check_existing=False)
                im.pack()
                installed[key] = im
            nodes = mat.node_tree.nodes
            tex = next((n for n in nodes if n.type == "TEX_IMAGE"), None)
            if tex is None:
                tex = nodes.new("ShaderNodeTexImage")
                mat.node_tree.links.new(
                    tex.outputs["Color"],
                    nodes.get("Principled BSDF").inputs["Base Color"],
                )
            tex.image = installed[key]
            bsdf = nodes.get("Principled BSDF")
            links = mat.node_tree.links
            for kind in ("Normal", "Rough"):
                filename = key.replace("BaseColor", kind) + ".jpg"
                if filename not in extra:
                    path = Path(tmp) / filename
                    path.write_bytes(z.read(filename))
                    im = bpy.data.images.load(str(path), check_existing=False)
                    im.colorspace_settings.name = "Non-Color"
                    im.pack()
                    extra[filename] = im
                channel = nodes.new("ShaderNodeTexImage")
                channel.image = extra[filename]
                if kind == "Normal":
                    normal = nodes.new("ShaderNodeNormalMap")
                    links.new(channel.outputs["Color"], normal.inputs["Color"])
                    links.new(normal.outputs["Normal"], bsdf.inputs["Normal"])
                else:
                    links.new(channel.outputs["Color"], bsdf.inputs["Roughness"])
        assert len(installed) == 16, len(installed)
        (OUT / "coverage.json").write_bytes(z.read("coverage.json"))
    for im in list(bpy.data.images):
        if not im.users and im.name.startswith("BaseColor_"):
            bpy.data.images.remove(im)
    scene["A4"] = "v3 | metric PBR + median detail"
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "A4v3.blend"))
    bpy.ops.export_scene.gltf(
        filepath=str(OUT / "A4v3.glb"),
        export_format="GLB",
        export_extras=True,
        export_cameras=False,
        export_yup=True,
    )
    return scene


def render():
    # Render a diffuse-colour proof, preserving the lighting in the photograph.
    for mat in bpy.data.materials:
        if not mat.get("role"):
            continue
        nt = mat.node_tree
        tex = nt.nodes.get("Principled BSDF").inputs["Base Color"].links[0].from_node
        emit = nt.nodes.new("ShaderNodeEmission")
        nt.links.new(tex.outputs["Color"], emit.inputs[0])
        nt.links.new(emit.outputs[0], nt.nodes.get("Material Output").inputs[0])
    refs.hide_render = refs.hide_viewport = False
    scene.view_settings.view_transform = "Standard"
    scene.render.film_transparent = False
    scene.world.use_nodes = False
    scene.world.color = (0.22, 0.32, 0.39)
    scene.cycles.samples = 2
    for name in HOLD:
        scene.camera = scene.objects[name]
        fx, fy, _, _ = scene.camera["intrinsics"]
        scene.render.pixel_aspect_x = fy / min(fx, fy)
        scene.render.pixel_aspect_y = fx / min(fx, fy)
        scene.render.filepath = str(OUT / (name + ".png"))
        bpy.ops.render.render(write_still=True)


scene = apply()
refs = bpy.data.collections["配准相机"]
scene.render.resolution_x = 1280
scene.render.resolution_y = 720
scene.render.resolution_percentage = 100
render()
