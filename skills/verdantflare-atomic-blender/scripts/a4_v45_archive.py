"""Generate a non-destructive Blender copy and eye-level lighting checks."""

import sys
from pathlib import Path

source = Path(sys.argv[1]).read_text(encoding="utf8")
source = (
    source[: source.index("report = {")]
    + """
scene["A45_review_angles"]=json.dumps(review)
scene["A45_door_angles"]=json.dumps(angles)
scene["A45_default"]=json.dumps(rig)
bpy.ops.wm.save_as_mainfile(filepath=str(OUT/"walk.blend"),copy=True,relative_remap=False)
cam=bpy.data.objects.new("Eye",bpy.data.cameras.new("Eye"))
scene.collection.objects.link(cam)
scene.camera=cam
cam.data.lens=18
cam.data.sensor_width=36
cam.data.sensor_fit='HORIZONTAL'
scene.render.engine="CYCLES"
scene.render.resolution_x=960
scene.render.resolution_y=540
scene.render.resolution_percentage=100
scene.render.pixel_aspect_x=scene.render.pixel_aspect_y=1
scene.render.image_settings.file_format="JPEG"
scene.render.image_settings.quality=96
scene.cycles.samples=32
table={}
for name,x,d,tx,td in [('living',4.8,3.8,6,1),('kitchen',4.62,5.15,6.7,8.8),
 ('bedA',2.6,3.7,1.8,.4),('bedB',8.1,4.45,9.7,1),
 ('bathA',1.35,4.95,1.45,7.6),('bathB',9.68,4.73,10.1,7.5),
 ('closetA',1.33,8.21,1.1,9.23),('closetB',9.79,8.22,9.4,9.27),
 ('hallA',4.43,4.87,1.77,4.87),('hallB',5.2,4.95,8,5),('balcony',4.9,-.6,9,-.6)]:
    cam.location=(x,-d,1.65)
    cam.rotation_euler=(Vector((tx,-td,1.24))-cam.location).to_track_quat('-Z','Y').to_euler()
    bpy.context.view_layer.update()
    scene.render.filepath=str(OUT/(name+'.jpg'))
    bpy.ops.render.render(write_still=True)
    table[name]=dict(position_m=[x,1.65,d],target_m=[tx,1.24,td],lens_mm=18)
(OUT/'eye.json').write_text(json.dumps(table))
"""
)
compile(source, "archive", "exec")
Path(sys.argv[2]).write_text(source, encoding="utf8")
