"""Generate the v4.5 neutral-light Blender job from the approved walk geometry and wall samples."""

import json
import sys
from pathlib import Path

base, root, dest = map(Path, sys.argv[1:])
src = base.read_text(encoding="utf8")
spots = json.loads((root / "neutral/wall-yx.json").read_bytes())
eyes = json.loads((root / "cal/eye.json").read_bytes())
assert set(eyes) == set(spots) and all(len(v) >= 50 for v in spots.values())
head = src[: src.index("# Reference means")]
head = head.replace("(1,1,1) if sky else (1,0.807,0.648)", "(1,1,1)").replace(
    "6500 if sky else 4000", "5000"
)
meter = """
# Linear RGB is relative to the single 5000 K adaptation white.
rig.update(white_balance_k=5000,linear_rgb_reference="adapted_5000K",meter_target="painted wall sRGB Y prime")
def region(r):
    x,_,d=r['position_m']
    if r['name'].startswith('Warm white extra'):
        return 'hallA' if x<5 else 'hallB'
    if d<4.35:
        return 'bedA' if x<3.73 else ('bedB' if x>7.41 else 'living')
    if d>7.85 and (x<3 or x>8):return 'closetA' if x<3 else 'closetB'
    if x<3:return 'bathA'
    if x>8:return 'bathB'
    return 'kitchen'
lamps=list(zip(default.objects,rig['lights'],strict=True))
for lamp,r in lamps:
    r['region']=region(r)
    lamp.data.energy*=dict(bedA=1.55,bedB=1.75,living=1.15,kitchen=2.5,bathA=1.15,bathB=1.45,
                           closetA=2.25,closetB=2.5,hallA=3,hallB=3)[r['region']]
scene.render.engine='CYCLES'
scene.render.image_settings.file_format='PNG'
scene.render.resolution_x=480
scene.render.resolution_y=270
scene.render.resolution_percentage=100
scene.render.pixel_aspect_x=scene.render.pixel_aspect_y=1
scene.cycles.samples=8
cam=bpy.data.objects.new("Wall meter",bpy.data.cameras.new("Wall meter"))
scene.collection.objects.link(cam)
cam.data.lens=18
cam.data.sensor_width=36
cam.data.sensor_fit='HORIZONTAL'
original=scene.camera
scene.camera=cam
trace=[]
for iteration in range(5):
    means={}
    for name,view in eyes.items():
        if name=='balcony':continue
        x,h,z=view['position_m']
        tx,th,tz=view['target_m']
        cam.location=(x,-z,h)
        cam.rotation_euler=(Vector((tx,-tz,th))-cam.location).to_track_quat('-Z','Y').to_euler()
        bpy.context.view_layer.update()
        path=OUT/'meter-wall.png'
        scene.render.filepath=str(path)
        bpy.ops.render.render(write_still=True)
        im=bpy.data.images.load(str(path),check_existing=False)
        im.colorspace_settings.name='Non-Color'
        px=np.array(im.pixels[:]).reshape(270,480,4)[::-1,:,:3]
        bpy.data.images.remove(im)
        yy,xx=np.array(spots[name]).T
        means[name]=float(np.median(px[yy,xx] @ [.299,.587,.114])*255)
    trace.append(means)
    if iteration==4 or max(abs(m-177) for m in means.values())<=6:break
    for lamp,r in lamps:
        factor=(177/max(1,means[r['region']]))**3.15
        lamp.data.energy*=min(2.1,max(.45,factor))
scene.camera=original
bpy.data.objects.remove(cam,do_unlink=True)
scene.render.resolution_x=1280
scene.render.resolution_y=720
"""
body = src[
    src.index("for o,record in zip(default.objects") : src.index("import hashlib")
]
tail = src[
    src.index('cam=bpy.data.objects.new("Eye"') : src.index(
        "for mat in materials:\n    for node in mat.node_tree.nodes:"
    )
]
tail = tail.replace("resolution_x=960", "resolution_x=1280").replace(
    "resolution_y=540", "resolution_y=720"
)
job = (
    head
    + f"\nspots={spots!r}\neyes={eyes!r}\n"
    + meter
    + body.replace(
        'bpy.ops.wm.save_as_mainfile(filepath=str(OUT/"walk.blend"),copy=True,relative_remap=False)',
        "",
    )
    + tail
)
assert "6500 if sky" not in job and "177/max" in job and "bpy.ops.object.bake" in job
job += """
# Render the same white door finish on a removable card only after all deliverables.
for key in ('closetA','closetB'):
    v=table[key]
    x,h,d=v['position_m']
    tx,th,td=v['target_m']
    cam.location=(x,-d,h)
    cam.rotation_euler=(Vector((tx,-td,th))-cam.location).to_track_quat('-Z','Y').to_euler()
    bpy.context.view_layer.update()
    bpy.ops.mesh.primitive_plane_add(size=.18)
    card=bpy.context.object
    card.matrix_world=cam.matrix_world @ Matrix.Translation((0,0,-.55))
    card.data.materials.append(bpy.data.materials['V4_door'])
    scene.render.filepath=str(OUT/(key+'-white.jpg'))
    bpy.ops.render.render(write_still=True)
    card.hide_render=True
"""
assert "save_as_mainfile" not in job
compile(job, "neutral", "exec")
dest.parent.mkdir(exist_ok=True)
dest.write_text(job, encoding="utf8")
