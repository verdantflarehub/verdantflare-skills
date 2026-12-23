"""Generate 74 close and room views plus three held-out views as native PNG shards."""

import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
name = sys.argv[2]
work = Path(sys.argv[5])
payload = work / "payload"
payload.mkdir(parents=True, exist_ok=True)
assert name.isalnum()
rig = json.loads((root / "neutral/default.json").read_bytes())
src = Path(sys.argv[3]).read_text()
head = src[: src.index("spots=")]
src = Path(sys.argv[4]).read_text()
pilot = src[src.index('cam=bpy.data.objects.new("Pilot"') : src.index("for j,(x,d,h)")]
cams = []
for f in json.loads((root / "hd/frames.json").read_bytes()):
    m = f["world_from_camera"]
    cams.append([m[3], m[11], m[7], m[3] - m[2], m[11] - m[10], m[7] - m[6]])
for k in range(3):
    x, d, h, tx, td, tz = cams[k]
    for dx, dd, dh in [
        (-0.16, 0.07, -0.06),
        (0.15, -0.07, 0.06),
        (0.05, 0.18, 0.09),
        (-0.07, -0.19, -0.07),
    ]:
        cams.append((x + dx, d + dd, h + dh, tx, td, tz))
for x, d, h in [
    (4.25, 2.35, 0.49),
    (4.45, 2.84, 0.65),
    (4.22, 3.15, 0.44),
    (4.62, 2.55, 0.95),
    (4.88, 2.26, 1.2),
    (4.75, 3.3, 1.15),
]:
    cams.append((x, d, h, 3.74, 2.79, 0.47))
for x, d, h in [
    (4.18, 4.72, 2.15),
    (4.3, 4.37, 1.9),
    (3.62, 4.55, 2.27),
    (3.4, 4.62, 2.1),
    (4.5, 4.75, 1.78),
    (4.12, 4.2, 2.33),
]:
    cams.append((x, d, h, 3.48, 5.39, 2.24))
for x, d, h in [
    (5.3, 3.8, 0.8),
    (5.8, 3.3, 0.64),
    (5.45, 4.4, 0.71),
    (5.83, 4.95, 0.8),
    (5.6, 2.4, 0.65),
    (5.45, 2, 0.72),
    (5.4, 3.1, 1.42),
    (5.7, 4.7, 1.45),
]:
    cams.append((x, d, h, 5.73, d + 0.55, 0.01))
for x, d, h in [
    (6.2, 7.15, 1.58),
    (6.7, 7.06, 1.26),
    (6.8, 7.52, 1.63),
    (6.3, 6.55, 1.27),
    (6.6, 7.5, 0.9),
    (7, 6.87, 1.61),
]:
    cams.append((x, d, h, 6.56, 8.69, 1.35))
assert len(cams) == 77
code = (
    head
    + f"""
powers={ {r["name"]: r["power_w"] for r in rig["lights"]}!r}
for lamp,r in zip(default.objects,rig['lights'],strict=True):
    lamp.data.energy=powers[r['name']]
    assert r['kelvin']==5000 and list(lamp.data.color)==[1.,1.,1.]
import hashlib,tarfile,io
cams={cams!r}
label={name!r}
# Keep real mirrors and transmission. Native RGB already includes cabinet contents and world.
scene.render.film_transparent=False
for mat in bpy.data.materials:
    if not mat.use_nodes or mat.name in ('V4_glass','V4_smoke','V4_mirror'):continue
    for node in mat.node_tree.nodes:
        if node.type!='BSDF_PRINCIPLED':continue
        rough=node.inputs.get('Roughness')
        if rough and not rough.is_linked:rough.default_value=max(.45,rough.default_value)
        spec=node.inputs.get('Specular IOR Level')
        if spec and not spec.is_linked:spec.default_value=min(.32,spec.default_value)
"""
    + pilot
    + """
scene.render.image_settings.color_depth='8'
path=OUT/'meter-train.png'
for slot in range(0,len(cams),26):
    with tarfile.open(OUT/(label+'-%02d.tar'%(slot//26)),'w') as tar:
        for j in range(slot,min(slot+26,len(cams))):
            x,d,h,tx,td,tz=cams[j]
            cam.location=(x,-d,h)
            cam.rotation_euler=(Vector((tx,-td,tz))-cam.location).to_track_quat('-Z','Y').to_euler()
            bpy.context.view_layer.update()
            W=1280 if j<3 else 1920
            H=W*9//16
            scene.render.resolution_x=W
            scene.render.resolution_y=H
            scene.render.filepath=str(path)
            bpy.ops.render.render(write_still=True)
            pose=Matrix.Rotation(-math.pi/2,4,'X') @ cam.matrix_world
            key=label+'%03d'%j
            data=path.read_bytes()
            info=tarfile.TarInfo(key+'.png')
            info.size=len(data)
            tar.addfile(info,io.BytesIO(data))
            frames.append(dict(camera_id=key,world_from_camera=[v for r in pose for v in r],
                intrinsics=[W//2,0,W//2,0,W//2,H//2,0,0,1],exposure_ev=0,route='route_b',
                source='cycles_native_path_traced',sha256=hashlib.sha256(data).hexdigest(),
                path=key+'.png',held_out=j<3))
(OUT/(label+'frames.json')).write_text(json.dumps(frames))
(OUT/(label+'time.json')).write_text(json.dumps(dict(seconds=time.monotonic()-start,gpu=cards[0].name)))
"""
)
assert "save_as_mainfile" not in code
compile(code, name, "exec")
(payload / "a44_install.py").write_bytes(code.encode())
(work / "cams.json").write_text(json.dumps(cams))
