"""Calibrate fixed fixture groups to the seven registered reference images, then bake and save."""

import sys
from pathlib import Path

pilot, archive, destination = map(Path, sys.argv[1:])
source = pilot.read_text(encoding="utf8")
eye = archive.read_text(encoding="utf8")
calibration = """
# Reference means are measured on the 1280x720 undistorted sRGB stills.
refs={'021_A_662':119.6,'021_B_452':108.9,'Check_021_402':121.3,'Check_021_635':123.4,
      'wet021_bathA_1890':140.5,'wet021_bathB_1405':120.6,'021_kitchen_012':109.0}
def fixture_group(x,d):
    if d<4.35:
        return '021_A_662' if x<3.73 else ('021_B_452' if x>7.41 else 'Check_021_402')
    if d>7.85 and (x<3 or x>8):return None
    if x<3 and d>5:return 'wet021_bathA_1890'
    if x>8:return 'wet021_bathB_1405'
    return 'Check_021_635' if d<5.5 else '021_kitchen_012'
scene.render.engine='CYCLES'
scene.render.image_settings.file_format='PNG'
scene.render.resolution_percentage=25
scene.cycles.samples=8
trace=[]
for iteration in range(4):
    means={}
    for key,goal in refs.items():
        scene.camera=scene.objects[key]
        path=OUT/('meter-'+key+'.png')
        scene.render.filepath=str(path)
        bpy.ops.render.render(write_still=True)
        image=bpy.data.images.load(str(path),check_existing=False)
        image.colorspace_settings.name='Non-Color'
        px=np.array(image.pixels[:]).reshape(-1,4)[:,:3]
        means[key]=float(px.mean(axis=0) @ np.array([.299,.587,.114])*255)
        bpy.data.images.remove(image)
    trace.append(means)
    for o in default.objects:
        x,y,z=o.matrix_world.translation
        group=fixture_group(x,-y)
        if group:
            f=refs[group]/max(1,means[group])
            o.data.energy*=min(1.5,max(.18,f**2.6))
scene.render.resolution_percentage=100
scene.cycles.samples=32
for o,record in zip(default.objects,rig["lights"],strict=True):
    record["power_w"]=o.data.energy
rig['meter']=trace
(OUT/"default.json").write_text(json.dumps(rig))
"""
source = (
    source[: source.index("report = {")]
    + calibration
    + eye[
        eye.index('scene["A45_review_angles"]') : eye.index(
            'cam=bpy.data.objects.new("Eye"'
        )
    ]
    + source[source.index("report = {") :]
)
source += "\n" + eye[eye.index('cam=bpy.data.objects.new("Eye"') :]
# Run eye checks before the weak-reflection material pass, on the frozen mesh.
a = source.index("for mat in materials:\n    for node in mat.node_tree.nodes:")
b = source.index('cam=bpy.data.objects.new("Eye"')
source = source[:a] + source[b:] + "\n" + source[a:b]
compile(source, "calibration", "exec")
destination.write_text(source, encoding="utf8")
