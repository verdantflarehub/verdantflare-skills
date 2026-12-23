"""Build a Blender MCP script for the v4.5 living-room pilot from the audited dual-UV exporter."""

import sys
from pathlib import Path

POSE = """
from mathutils import Matrix, Vector
angles = {"Bedroom A":101,"Bath A":87,"Guest":-175,"Bedroom B":10,
          "Bath B":161,"Closet A":-93,"Closet B":-77}
review = {}
for name, angle in angles.items():
    pivot = scene.objects["Pivot "+name]
    review[name] = math.degrees(pivot.rotation_euler.z)
    pivot.rotation_euler.z = math.radians(angle)
# The terrace assembly has no pivot. Rotate the two stiles, rails and lever together.
hinge = Vector((4.4195,-0.147,0))
turn = Matrix.Translation(hinge) @ Matrix.Rotation(math.radians(-90),4,'Z') @ Matrix.Translation(-hinge)
terrace = [o for o in scene.objects if o.name.startswith(("41 balcony door","41 door transom","41 terrace lever"))]
assert len(terrace)==5
for o in terrace:
    o.matrix_world = turn @ o.matrix_world
default = bpy.data.collections.new("A4.5 | Default")
scene.collection.children.link(default)
lights.hide_render = True
scene.view_settings.exposure = 0
bg = scene.world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (1,1,1,1)
bg.inputs[1].default_value = 0.32
rig = dict(review=review, angles=angles, terrace_z=-90, exposure=0, world_strength=0.32, lights=[])
for src in lights.objects:
    if src.type != "LIGHT" or src.name.startswith("Counter"):
        continue
    o=src.copy()
    o.data=src.data.copy()
    default.objects.link(o)
    sky=src.name.startswith("Sky")
    o.data.color=(1,1,1) if sky else (1,0.807,0.648)
    x,y,z=o.matrix_world.translation
    rig["lights"].append(dict(name=src.name,kind=o.data.type,position_m=[x,z,-y],
        power_w=o.data.energy,kelvin=6500 if sky else 4000,linear_rgb=list(o.data.color),
        matrix_blender=[list(r) for r in o.matrix_world],size_m=getattr(o.data,"size",None)))
(OUT/"default.json").write_text(json.dumps(rig))
"""
PILOT = """
import hashlib
for camera in list(scene.objects):
    if camera.name not in ('021_kitchen_012','021_A_662','021_B_452','wet021_bathA_1890','wet021_bathB_1405','Check_021_635','Check_021_402'):
        continue
    scene.camera=camera
    scene.render.image_settings.file_format='JPEG'
    scene.render.image_settings.quality=95
    scene.render.filepath=str(OUT/(camera.name+'.jpg'))
    bpy.ops.render.render(write_still=True)
for mat in materials:
    for node in mat.node_tree.nodes:
        if node.type=="BSDF_PRINCIPLED":
            for key,value in (("Roughness",0.65),("Metallic",0.05),("Specular IOR Level",0.15)):
                sock=node.inputs.get(key)
                if sock and not sock.is_linked:
                    sock.default_value=value
cam=bpy.data.objects.new("Pilot",bpy.data.cameras.new("Pilot"))
scene.collection.objects.link(cam)
scene.camera=cam
cam.data.lens=18
cam.data.sensor_width=36
cam.data.sensor_fit='HORIZONTAL'
scene.render.engine="CYCLES"
scene.render.resolution_x=640
scene.render.resolution_y=360
scene.render.resolution_percentage=100
scene.render.pixel_aspect_x=scene.render.pixel_aspect_y=1
scene.render.image_settings.file_format="PNG"
scene.render.image_settings.color_mode="RGB"
scene.cycles.samples=32
frames=[]
for j,(x,d,h) in enumerate([(4.4,1,1.2),(5.1,1,1.65),(6,1,1.45),(6.8,1.6,1.65),
    (6.8,2.5,1.2),(6.8,3.5,1.65),(6,3.8,1.45),(5,3.8,1.2),(4.2,3.4,1.65),
    (4.2,2.6,1.4),(4.2,1.7,1.65),(5.5,1,1.55),(6.8,2,1.55),(4.2,3,1.55)]):
    cam.location=(x,-d,h)
    cam.rotation_euler=(Vector((5.5,-2.3,1.35))-cam.location).to_track_quat('-Z','Y').to_euler()
    bpy.context.view_layer.update()
    path=OUT/("living%02d.png"%j)
    scene.render.filepath=str(path)
    bpy.ops.render.render(write_still=True)
    pose=Matrix.Rotation(-math.pi/2,4,'X') @ cam.matrix_world
    frames.append(dict(camera_id=path.stem,world_from_camera=[v for r in pose for v in r],
        intrinsics=[320,0,320,0,320,180,0,0,1],exposure_ev=0,route="route_b",
        source="cycles_native_path_traced",sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        path=path.name,held_out=j>=11))
(OUT/"frames.json").write_text(json.dumps(frames))
"""
src = Path(__file__).with_name("a4_v44_bake.py").read_text(encoding="utf8")
src = src.replace(
    'scene.objects["Pivot Bedroom B"].rotation_euler.z = math.radians(42)', POSE
)
src = (
    src[: src.index("scene.cycles.samples = 32")]
    + src[src.index("mesh.uv_layers.active_index = 1\nimg") :]
)
src += "\n" + PILOT
compile(src, "pilot", "exec")
Path(sys.argv[1]).write_text(src, encoding="utf8")
