"""Patch the baked A4 single-mesh GLB. Supply Stage partition_scene on PYTHONPATH."""
import json, struct, sys
from pathlib import Path
import numpy as np
from partition_scene import read_glb, components, array

def patch(source, collision, dest):
    if (dest / 'scene-ue.glb').resolve() == source.resolve() or (dest / 'collision.json').resolve() == collision.resolve():
        raise ValueError('Use a separate output directory')
    doc, raw = read_glb(source)
    blob = bytearray(raw)
    prim = doc['meshes'][0]['primitives']
    mats = doc['materials']
    ids = {m['name']:i for i,m in enumerate(mats)}
    col = json.loads(collision.read_text())
    doors = col['doors_ready'] = [a for a in col['doors_ready'] if not a[0].startswith(('41 balcony door','41 door transom','41 terrace lever'))]
    def access(a, kind):
        blob.extend(bytes(-len(blob)%4))
        doc['bufferViews'].append(dict(buffer=0,byteOffset=len(blob),byteLength=a.nbytes))
        blob.extend(a.tobytes())
        doc['accessors'].append(dict(bufferView=len(doc['bufferViews'])-1,componentType=5125 if kind=='SCALAR' else 5126,count=len(a),type=kind,min=a.min(0).tolist(),max=a.max(0).tolist()))
        return len(doc['accessors'])-1
    def mesh(mat,v,n,f):
        uv=access(np.zeros((len(v),2),'<f4'),'VEC2')
        prim.append(dict(material=ids[mat],indices=access(np.array(f,'<u4').reshape(-1,1),'SCALAR'),attributes=dict(POSITION=access(np.array(v,'<f4'),'VEC3'),NORMAL=access(np.array(n,'<f4'),'VEC3'),TEXCOORD_0=uv,TEXCOORD_1=uv)))
    def box(mat,lo,hi,leaf=False):
        v=[];n=[];f=[]
        for i in range(3):
            for sign in (-1,1):
                a=np.eye(3)[i]*sign
                b=np.eye(3)[(i+1)%3]
                j=len(v)
                for u,w in [(-1,-1),(1,-1),(1,1),(-1,1)]:
                    v.append(np.where(a+b*u+np.cross(a,b)*w>0,hi,lo))
                    n.append(a)
                f.extend([j,j+1,j+2,j,j+2,j+3])
        if leaf:
            v=np.array(v)@rot.T+origin
            n=np.array(n)@rot.T
            doors.append(['050 leaf '+str(len(doors)),v.min(0).tolist(),v.max(0).tolist()])
        mesh(mat,v,n,f)
    removed=[]
    for p in list(prim):
        name=mats[p['material']]['name']
        if name not in ('V4_frame','V4_black','V4_floor_tile','V4_rail'):continue
        pos=array(doc,raw,p['attributes']['POSITION'])
        faces=array(doc,raw,p['indices']).reshape(-1,3)
        keep=np.ones(len(faces),bool)
        for g in components(pos,faces):
            pts=pos[faces[g].flatten()]
            x,y,z=pts.min(0);X,Y,Z=pts.max(0)
            if ((name in ('V4_frame','V4_black') and 4.34<x<4.4 and .14<z<.9 and Z<.95)
                or (name=='V4_floor_tile' and z<-1.29 and 4.28<x<4.30)
                or (name=='V4_rail' and X-x>6 and y<1)):
                keep[g]=False
                removed.append(name)
        if not keep.all():
            if keep.any():p['indices']=access(faces[keep].astype('<u4').reshape(-1,1),'SCALAR')
            else:prim.remove(p)
    assert len(removed)==11,removed
    ids['concrete']=len(mats)
    mats.append(dict(name='050_concrete',pbrMetallicRoughness=dict(baseColorFactor=[.49,.50,.51,1],metallicFactor=0,roughnessFactor=.92)))
    box('concrete',[4.29,-.14,-1.3],[11.02,-.025,0])
    for y in np.linspace(.08,.99,9):
        for a,b in zip(np.linspace(4.29,11.02,5)[:-1],np.linspace(4.29,11.02,5)[1:]):
            box('V4_rail',[a,y,-1.3],[b,y+.026,-1.265])
        for a in (4.29,10.985):box('V4_rail',[a,y,-1.265],[a+.035,y+.026,0])
    frame='V4_frame';glass='V4_glass'
    box(frame,[4.418,1.90,.068],[5.202,1.98,.14])
    box(glass,[4.418,1.98,.10],[5.202,2.33,.106])
    box(frame,[5.278,.57,.07],[6.774,.62,.14])
    for a,b in [(5.278,6.227),(6.263,6.774)]:
        for l,h in [(.056,.57),(.62,2.33)]:box(glass,[a,l,.10],[b,h,.106])
    t=np.deg2rad(82);c,s=np.cos(t),np.sin(t)
    rot=np.array([[c,0,s],[0,1,0],[-s,0,c]])
    origin=[4.436,0,.042]
    for a,b,l,h in [(0,.103,.056,1.895),(.68,.766,.056,1.895),(.103,.68,.056,.253),(.103,.68,1.8,1.895)]:
        box(frame,[a,l,-.025],[b,h,.025],True)
    box(glass,[.103,.253,-.003],[.68,1.8,.003],True)
    for k in (-1,1):
        box('V4_black',[.708,.965,min(.025*k,.075*k)],[.738,.995,max(.025*k,.075*k)],True)
        box('V4_black',[.60,.968,.075*k-.012],[.733,.992,.075*k+.012],True)
    for y in (.24,1.57):box(frame,[4.412,y,.042],[4.444,y+.10,.08])
    col['static']=[a for a in col['static'] if 'Balcony rail' not in a[0]]
    for y in np.linspace(.08,.99,9):
        col['static'].append(['050 rail',[4.29,y,-1.30],[11.02,y+.026,-1.265]])
        for a in (4.29,10.985):col['static'].append(['050 return',[a,y,-1.265],[a+.035,y+.026,0]])
    for name,a,b in col['static']+doors:
        assert b[0]<4.68 or a[0]>5.08 or b[2]<-.8 or a[2]>2.2 or a[1]>1.85 or b[1]<.06,name
    doc['buffers'][0]['byteLength']=len(blob)
    j=json.dumps(doc,separators=(',',':')).encode();j+=b' '*(-len(j)%4)
    dest.mkdir(exist_ok=True)
    (dest/'scene-ue.glb').write_bytes(struct.pack('<4sIII4s',b'glTF',2,28+len(j)+len(blob),len(j),b'JSON')+j+struct.pack('<I4s',len(blob),b'BIN\0')+blob)
    (dest/'collision.json').write_text(json.dumps(col,indent=2))
if __name__=='__main__':patch(*map(Path,sys.argv[1:]))
