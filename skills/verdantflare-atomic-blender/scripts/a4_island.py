"""Studio script.run_project. Open the T1.5 workspace, change only the sink cut and tap."""
import json
import math
from pathlib import Path
import bpy
import numpy as np

out = Path.cwd()
bpy.ops.wm.open_mainfile(filepath=str(out.parents[1] / "project/main.blend"))
scene = bpy.context.scene
assert scene["source_sha256"].lower().startswith("52d038e08a22")
objs = {int(o.name[:3]): o for o in scene.objects if o.type == 'MESH'}
assert len(objs) == 242
refs = bpy.data.collections["配准相机"]
assert refs.hide_render and len(refs.objects) == 215

def xyz(i):
    return np.array([tuple(objs[i].matrix_world @ v.co) for v in objs[i].data.vertices])

def bounds():
    return {objs[i].name: [xyz(i).min(0).tolist(), xyz(i).max(0).tolist()] for i in range(110,119)}

def install(i, verts, faces):
    mesh = objs[i].data
    mesh.clear_geometry()
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    assert not mesh.validate()

def rect(x0,y0,x1,y1,z):
    return [(x0,y0,z),(x1,y0,z),(x1,y1,z),(x0,y1,z)]

def band(a,b,n=4):
    return [(a+j,a+(j+1)%n,b+(j+1)%n,b+j) for j in range(n)]

def tube(i, path, radius):
    pts = np.array(path)
    verts = []
    for p,t in zip(pts,np.gradient(pts,axis=0)):
        t /= np.linalg.norm(t)
        r = np.array([0.,1.,0.])
        s = np.cross(t,r)
        for a in np.arange(16)*math.pi/8:
            verts.append(tuple(p+radius*(math.cos(a)*r+math.sin(a)*s)))
    end = len(verts)-16
    faces = [tuple(reversed(range(16))),tuple(range(end,end+16))]
    for a in range(0,end,16):
        faces.extend(band(a,a+16,16))
    install(i,verts,faces)

before = bounds()
# Intersect both viewing rays with the surveyed countertop, constraining the
# triangulation because these cameras are only about 18 mm apart.
samples = {187:[(257,209),(429,174),(534,212),(310,286),(346,184)],
           192:[(246,198),(417,165),(519,202),(298,275),(336,175)]}
hits = []
for tick, pixels in samples.items():
    cam = scene.objects[f"021_kitchen_{tick}"]
    m = np.array(cam.matrix_basis)
    fx,fy,cx,cy = cam["intrinsics"]
    rays = np.array([[(2*u-cx)/fx,(cy-2*v)/fy,-1] for u,v in pixels]) @ m[:3,:3].T
    hits.append(m[:3,3]+rays*((.9-m[2,3])/rays[:,2:]))
p = np.mean(hits,0)
x0,x1 = p[:2,0].mean(),p[2:4,0].mean()
y0,y1 = p[[0,3],1].mean(),p[1:3,1].mean()
tx,ty = p[4,:2]
hole = (x0,y0,x1,y1)
# Keep the slab and cabinet exterior intact. Recess the solid cabinet interior
# only to the underside of the bowl. Wall and bottom lining face inward.
for i in (110,111):
    a,b,c = xyz(i).min(0)
    d,e,f = xyz(i).max(0)
    assert a<x0<x1<d and b<y0<y1<e, (i,a,b,d,e,hole,m,fx,fy,cx,cy)
    v = rect(a,b,d,e,c)+rect(a,b,d,e,f)+rect(*hole,f)
    faces = band(0,4)+band(4,8)
    if i == 110:
        faces.append((3,2,1,0))
    else:
        v += rect(*hole,c)
        faces += band(12,0)
    install(i,v,faces)
rim = rect(*hole,.9)
base = rect(x0+.012,y0+.012,x1-.012,y1-.012,.71)
for i,j in enumerate([1,3,0,2],112):
    k = (j+1)%4
    install(i,[rim[j],rim[k],base[k],base[j]],[(0,1,2,3)])
install(116,base,[(0,1,2,3)])
tube(117,[(tx,ty,.9),(tx,ty,1.185)],.018)
arc = [(tx+.105*(1-math.cos(a)),ty,1.185+.105*math.sin(a)) for a in np.linspace(0,math.pi,17)]
tube(118,arc+[(tx+.21,ty,1.12)],.014)
scene["a4_island"] = True
(out/"island.json").write_text(json.dumps(dict(before=before,after=bounds(),hits=np.array(hits).tolist(),hole=hole,tap=[tx,ty,.9]),indent=2))
bpy.ops.wm.save_as_mainfile(filepath=str(out/"island.blend"))
# Render diagnostic IDs after saving, so diagnostic materials never enter the project.
refs.hide_render = refs.hide_viewport = False
mat = bpy.data.materials.new("IDs")
mat.use_nodes = True
nt = mat.node_tree
nt.nodes.clear()
emit = nt.nodes.new("ShaderNodeEmission")
nt.links.new(nt.nodes.new("ShaderNodeObjectInfo").outputs["Color"],emit.inputs[0])
nt.links.new(emit.outputs[0],nt.nodes.new("ShaderNodeOutputMaterial").inputs[0])
for obj in objs.values():
    obj.data.materials.clear()
    obj.data.materials.append(mat)
scene.view_settings.view_transform = "Standard"
for tick in samples:
    scene.camera = scene.objects[f"021_kitchen_{tick}"]
    scene.render.filepath = str(out/f"island_{tick}.png")
    bpy.ops.render.render(write_still=True)
