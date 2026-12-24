"""Meter the existing corridor fixtures on scene 635, save the rig, rebake GI and inspect bath B."""

import json
import sys
from pathlib import Path

base, rig_path, destination = map(Path, sys.argv[1:])
src = base.read_text(encoding="utf8")
powers = {o["name"]: o["power_w"] for o in json.loads(rig_path.read_bytes())["lights"]}
src = (
    src[: src.index("# Reference means")]
    + """
powers=POWER
for lamp,rec in zip(default.objects,rig["lights"],strict=True):
    lamp.data.energy=powers[rec["name"]]
scene.render.engine='CYCLES'
scene.render.image_settings.file_format='PNG'
scene.render.resolution_percentage=25
scene.cycles.samples=12
scene.camera=scene.objects['Check_021_635']
trace=[]
refs={"021_A_662":119.6,"021_B_452":108.9,"Check_021_402":121.3,"Check_021_635":123.4,
      "wet021_bathA_1890":140.5,"wet021_bathB_1405":120.6,"021_kitchen_012":109.0}
def group(rec):
    if rec["name"].startswith("Warm white extra"):return "Check_021_635"
    x,z,d=rec["position_m"]
    if d<4.35:
        return "021_A_662" if x<3.73 else ("021_B_452" if x>7.41 else "Check_021_402")
    if d>7.85 and (x<3 or x>8):return None
    if x<3 and d>5:return "wet021_bathA_1890"
    if x>8:return "wet021_bathB_1405"
    return "021_kitchen_012"
def measure(key):
    scene.camera=scene.objects[key]
    path=OUT/'meter-Check_021_635.png'
    scene.render.filepath=str(path)
    bpy.ops.render.render(write_still=True)
    image=bpy.data.images.load(str(path),check_existing=False)
    image.colorspace_settings.name='Non-Color'
    px=np.array(image.pixels[:]).reshape(-1,4)[:,:3]
    mean=float(px.mean(axis=0) @ np.array([.299,.587,.114])*255)
    bpy.data.images.remove(image)
    return mean
for idx in range(9):
    means={key:measure(key) for key in refs}
    trace.append(means)
    if max(abs(means[k]-refs[k]) for k in refs)<5 or idx==8:break
    for lamp,rec in zip(default.objects,rig["lights"],strict=True):
        key=group(rec)
        if key:
            factor=(refs[key]/max(1,means[key]))**3.2
            lamp.data.energy*=min(1.8,max(.35,factor))
""".replace("POWER", repr(powers))
    + src[src.index("scene.render.resolution_percentage=100") :]
)
src = src[: src.index("for mat in materials:\n    for node in mat.node_tree.nodes:")]
src += """
scene.camera=scene.objects["wet021_bathB_1405"]
scene.render.resolution_x=1280
scene.render.resolution_y=720
scene.cycles.samples=48
mirror=bpy.data.materials["V4_mirror"]
for label,rough in [("mirror-real",.015),("mirror-neutral",.65)]:
    for node in mirror.node_tree.nodes:
        if node.type=="BSDF_PRINCIPLED":
            sock=node.inputs["Roughness"]
            if sock.is_linked:raise RuntimeError("mirror roughness linked")
            sock.default_value=rough
    scene.render.filepath=str(OUT/(label+".jpg"))
    bpy.ops.render.render(write_still=True)
"""
dest = src.replace('OUT/"walk.blend"', 'OUT/"balance.blend"')
compile(dest, "meter", "exec")
destination.write_text(dest, encoding="utf8")
