"""Prepare a calibrated, non-destructive 720p living-room pilot using a4_v45_pilot output."""

import json
import sys
from pathlib import Path

pilot, lights, dest = map(Path, sys.argv[1:])
src = pilot.read_text(encoding="utf8")
rig = json.loads(lights.read_bytes())
power = {o["name"]: o["power_w"] for o in rig["lights"]}
src = (
    src[: src.index("report = {")]
    + """
powers=POWER
assert len(default.objects)==len(powers)
for src_light,light in zip([o for o in lights.objects if o.type=="LIGHT" and not o.name.startswith("Counter")],default.objects,strict=True):
    light.data.energy=powers[src_light.name]
import hashlib
# Keep metallic, base color, texture inputs, and transmission unchanged.
for mat in bpy.data.materials:
    if not mat.use_nodes or mat.name in ("V4_glass","V4_smoke"):
        continue
    for node in mat.node_tree.nodes:
        if node.type!="BSDF_PRINCIPLED":continue
        rough=node.inputs.get("Roughness")
        if rough and not rough.is_linked:
            rough.default_value=max(rough.default_value,0.45 if mat.name!="V4_mirror" else 0.68)
        spec=node.inputs.get("Specular IOR Level")
        if spec and not spec.is_linked:
            spec.default_value=min(spec.default_value,0.32)
""".replace("POWER", repr(power))
    + src[src.index('cam=bpy.data.objects.new("Pilot"') :]
)
src = src.replace("resolution_x=640", "resolution_x=1280").replace(
    "resolution_y=360", "resolution_y=720"
)
src = src.replace("[320,0,320,0,320,180,0,0,1]", "[640,0,640,0,640,360,0,0,1]")
a = src.index("for j,(x,d,h)")
b = src.index("    bpy.context.view_layer.update()", a)
src = (
    src[:a]
    + """
cams=[]
for x,d in [(5.5,1),(6.8,2),(4.2,3)]:
    cams.append((x,d,1.65,5.5,2.3,1.35))
for x,d in [(5.5,1),(6.8,2),(4.2,3)]:
    for dx,dd,h in [(-.26,-.17,1.45),(.24,.18,1.8),(.12,-.24,1.68),(-.14,.27,1.6)]:
        cams.append((x+dx,d+dd,h,5.5,2.3,1.35))
for x,d in [(4.15,1),(6.85,1.2),(6.88,3.7),(5.6,4.2),(4.2,3.8),(4.15,1.95)]:
    for h in (.85,1.82):
        cams.append((x,d,h,5.55,2.5,1.18))
cams.extend([(4.5,2,.46,5.4,3,.1),(6.4,3,.55,5.5,2,.15),(5.3,3.8,.6,5.5,5.7,.14),
 (5.65,2,1.22,3.75,2.3,.85),(5,2.9,1.4,3.75,2.2,1.05),(4.4,3.7,1.7,3.36,5.41,2.15),
 (5.1,4.45,1.48,6.46,8.73,1.37),(6.74,5.13,1.45,6.52,8.73,1.36),
 (6.8,6.72,1.61,6.6,8.7,1.26),(6.9,7.28,1.55,7.8,7.5,1.12),
 (6.8,6.5,1.53,5.7,6.6,.98),(4.64,6.28,1.63,5.72,6.5,1.04)])
assert len(cams)==39
for j,(x,d,h,tx,td,tz) in enumerate(cams):
    cam.location=(x,-d,h)
    cam.rotation_euler=(Vector((tx,-td,tz))-cam.location).to_track_quat('-Z','Y').to_euler()
"""
    + src[b:]
)
src = (
    src.replace("living%02d", "hd%02d")
    .replace("held_out=j>=11", "held_out=j<3")
    .replace('"frames.json"', '"hdframes.json"')
)
src += '\n(OUT/"hdtime.json").write_text(json.dumps({"seconds":time.monotonic()-start,"device":cards[0].name}))\n'
compile(src, "pilot_hd", "exec")
dest.write_text(src, encoding="utf8")
