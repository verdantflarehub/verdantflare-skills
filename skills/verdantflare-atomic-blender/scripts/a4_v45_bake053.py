"""Build a World MCP job from the trusted 042 script and 051 patched web GLB.
Requires partition_scene on PYTHONPATH. Never launches Blender.
"""
import base64, json, lzma, struct
from pathlib import Path
import numpy as np
from partition_scene import read_glb, array

def atlas(doc, blob):
    parts = doc['meshes'][0]['primitives']
    def attr(p,k):
        return array(doc,blob,p['attributes'][k])
    assert len(parts)==414 and max(attr(p,'TEXCOORD_1')[:,1].max() for p in parts[:41]) < 7910/8192
    faces=[]
    for p in parts[41:]:
        v=attr(p,'POSITION').reshape(6,4,3)
        uv=attr(p,'TEXCOORD_1').reshape(6,4,2)
        for q,u in zip(v,uv):
            a,b=np.linalg.norm(q[[1,3]]-q[0],axis=1)
            faces.append((max(a,b),min(a,b),a<b,u))
    faces.sort(key=lambda t:(-t[1],-t[0]))
    for density in range(128,0,-1):
        x,y,row=0,7910,0
        for a,b,swap,u in faces:
            w,h=max(2,round(a*density)),max(2,round(b*density))
            if x+w+11>8192:
                x,y,row=0,y+row,0
            if y+h+11>8192:break
            rect=np.array([[0,0],[w,0],[w,h],[0,h]])
            u[:]=(rect[[0,3,2,1] if swap else [0,1,2,3]]+[x+5.5,y+5.5])/8192
            x+=w+11
            row=max(row,h+11)
        else:break
    else:raise ValueError('UV capacity')
    print('texels/m',density)
    for p in parts[41:]:
        u=attr(p,'TEXCOORD_1')
        doc['accessors'][p['attributes']['TEXCOORD_1']].update(min=u.min(0).tolist(),max=u.max(0).tolist())
    groups=[]
    for p in parts:
        idx=array(doc,blob,p['indices']).flatten()
        groups.append((doc['materials'][p['material']]['name'],attr(p,'POSITION')[idx],attr(p,'TEXCOORD_1')[idx]))
    return groups

def build(source,template,model,job):
    if source.resolve()==model.resolve() or template.resolve()==job.resolve():
        raise ValueError("Use separate destinations")
    import hashlib
    if hashlib.sha256(template.read_bytes()).hexdigest()!="df671ed44287aaf728441aaba191da85669f39ebc921280ac28f164ad3a588e5":
        raise ValueError("Expected the verified q042refs/part43.py template")
    d,b=read_glb(source)
    b=bytearray(b)
    groups=atlas(d,b)
    j=json.dumps(d,separators=(',',':')).encode()
    j+=b' '*(-len(j)%4)
    model.write_bytes(struct.pack('<4sIII4s',b'glTF',2,28+len(j)+len(b),len(j),b'JSON')+j+struct.pack('<I4s',len(b),b'BIN\0')+b)
    s=template.read_text(encoding='utf8').splitlines(True)
    assert s[357].startswith('X=decode') and 'bake(' in s[396]
    def enc(a):
        return base64.b64encode(lzma.compress(a.T.tobytes())).decode()
    X=np.concatenate([x for _,x,_ in groups])
    uv=np.concatenate([u for _,_,u in groups])
    uv[uv<0]=0
    meta=[(m,len(x)//3) for m,x,_ in groups]
    pre=''.join(s[:303]+s[340:345]+s[355:357]).replace('qp42','h053')
    pre+=f"X=decode('{enc(X)}','<f4',3).reshape(-1,3,3)\nuv=decode('{enc(np.rint(uv*65536).astype('<u2'))}','<u2',2).astype('f')/65536.\ngroups={meta!r}\n"
    pre+="""
for ob in list(scene.objects):
 if ob.type=='MESH' and fixture not in ob.users_collection:
  ob.hide_render=True
start_face=0
for mat,count in groups:
 v=X[start_face:start_face+count,:,[0,2,1]]
 start_face+=count
 if mat.startswith('A32_'):continue
 v=v.reshape(-1,3)*[1,-1,1]
 mesh=bpy.data.meshes.new(mat)
 mesh.from_pydata(v.tolist(),[],np.arange(len(v)).reshape(-1,3).tolist())
 mesh.materials.append(bpy.data.materials['V4_wall' if mat=='050_concrete' else mat])
 obj=bpy.data.objects.new(mat,mesh)
 scene.collection.objects.link(obj)
"""
    job.write_text(pre+''.join(s[360:]),encoding='utf8')
    compile(job.read_text(encoding='utf8'),str(job),'exec')


def probe_job(bake, panorama, manifest, destination):
    """Create a second script for the two six-face captures."""
    import io
    from PIL import Image
    buf=io.BytesIO()
    Image.open(panorama).resize((896,448)).save(buf,format='JPEG',quality=87)
    pre=bake.read_text(encoding='utf8').split('bpy.ops.object.select_all(action=')[0]
    centers=[i['center'] for i in json.loads(manifest.read_text(encoding='utf8'))['probes']]
    text=pre+f'sky_data={base64.b64encode(buf.getvalue())!r}\ncenters={centers!r}\n'+PROBE
    compile(text,str(destination),'exec')
    destination.write_text(text,encoding='utf8')

PROBE="""# Appended to the remote Cycles scene, before receiver creation.
from mathutils import Matrix, Vector
import io
sky=OUT/'h053sky.jpg'
sky.write_bytes(base64.b64decode(sky_data))
img=bpy.data.images.load(str(sky))
vs=[];faces=[];uvs=[]
for j in range(65):
 lat=(j/64-.5)*math.pi
 for i in range(129):
  lon=(i/128-.5)*math.tau
  vs.append((4.9+60*math.cos(lat)*math.sin(lon),.6+60*math.cos(lat)*math.cos(lon),1.65+60*math.sin(lat)))
  uvs.append((i/128,j/64))
  if i and j:
   k=len(vs)-1;faces.append([k-130,k-129,k,k-1])
me=bpy.data.meshes.new('Sky')
me.from_pydata(vs,[],faces)
me.uv_layers.new().data.foreach_set('uv',np.asarray(uvs,'f')[faces].ravel())
ob=bpy.data.objects.new('Sky',me);scene.collection.objects.link(ob)
ob.visible_shadow=ob.visible_diffuse=ob.visible_volume_scatter=False
m=bpy.data.materials.new('Panorama');me.materials.append(m);m.use_nodes=True
nodes=m.node_tree.nodes;links=m.node_tree.links
tex=nodes.new('ShaderNodeTexImage');tex.image=img
em=nodes.new('ShaderNodeEmission')
links.new(tex.outputs[0],em.inputs[0]);links.new(em.outputs[0],nodes.get('Material Output').inputs[0])
m.cycles.emission_sampling='NONE'
camera=bpy.data.cameras.new('Probe')
camera.lens=18;camera.sensor_width=36;camera.clip_start=.01;camera.clip_end=100
cam=bpy.data.objects.new('Capture',camera);scene.collection.objects.link(cam);scene.camera=cam
scene.render.resolution_x=scene.render.resolution_y=256
scene.render.resolution_percentage=100
scene.render.image_settings.file_format='OPEN_EXR'
scene.render.image_settings.color_depth='16'
scene.render.film_transparent=False
scene.cycles.samples=128
scene.cycles.use_denoising=True
scene.render.filepath=str(OUT/'h053p.exr')
def cv(v):return Vector((-v[0],-v[2],v[1]))
for i,(x,y,z) in enumerate(centers):
 frames=[]
 for d,up in [((1,0,0),(0,-1,0)),((-1,0,0),(0,-1,0)),((0,1,0),(0,0,1)),((0,-1,0),(0,0,-1)),((0,0,1),(0,-1,0)),((0,0,-1),(0,-1,0))]:
  front=cv(d);top=cv(up)
  M=Matrix([front.cross(top),top,-front]).transposed().to_4x4()
  M.translation=(x,-z,y);cam.matrix_world=M
  bpy.ops.render.render(write_still=True)
  a=bpy.data.images.load(scene.render.filepath,check_existing=False)
  pixels=np.empty((256,256,4),'f');a.pixels.foreach_get(pixels.ravel())
  bpy.data.images.remove(a)
  assert np.isfinite(pixels).all() and pixels[:,:,:3].max()>.01
  frames.append(pixels[:,::-1])
 put('probe'+str(i),zlib.compress(np.array(frames,dtype='<f2').tobytes()))
"""

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('patched_glb','template','panorama','manifest','output_dir'):
        parser.add_argument(arg,type=Path)
    args=parser.parse_args()
    dst=args.output_dir
    dst.mkdir(parents=True,exist_ok=False)
    build(args.patched_glb,args.template,dst/'scene.glb',dst/'bake.py')
    probe_job(dst/'bake.py',args.panorama,args.manifest,dst/'probe.py')
