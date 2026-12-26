"""Move the A4 window and pier on a baked, single-mesh 050 input.

Supply partition_scene on PYTHONPATH. Pass the 050 GLB, its collision file
and a separate output directory. For UE only, optionally pass the 050 rig
and a scratch path for the partitioned GLB. No network or scene mutation.
"""
import json, struct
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
    if "050_concrete" not in ids or not any(x[0]=="041 Pier" and x[1][0]==3.73 for x in col["static"]):
        raise ValueError("Expected an unmodified A4 050 mesh and collision map")

    def access(a, kind):
        blob.extend(bytes(-len(blob)%4))
        doc['bufferViews'].append(dict(buffer=0,byteOffset=len(blob),byteLength=a.nbytes))
        blob.extend(a.tobytes())
        doc['accessors'].append(dict(bufferView=len(doc['bufferViews'])-1,componentType=5125 if kind=='SCALAR' else 5126,count=len(a),type=kind,min=a.min(0).tolist(),max=a.max(0).tolist()))
        return len(doc['accessors'])-1
    def mesh(mat,v,n,f):
        uv=access(np.zeros((len(v),2),'<f4'),'VEC2')
        prim.append(dict(material=ids[mat],indices=access(np.array(f,'<u4').reshape(-1,1),'SCALAR'),attributes=dict(POSITION=access(np.array(v,'<f4'),'VEC3'),NORMAL=access(np.array(n,'<f4'),'VEC3'),TEXCOORD_0=uv,TEXCOORD_1=uv)))
    def box(mat,lo,hi):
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
        mesh(mat,v,n,f)
    def frame(x):
        return np.interp(x,[4.355,4.36,4.418,5.202,5.278,6.227,6.263,6.82,6.825],
                         [4.035,4.04,4.098,5.032,5.108,6.082,6.118,6.62,6.625])

    def leaf(v):
        t=np.deg2rad(82)
        axis=np.array([np.cos(t),0,-np.sin(t)])
        u=(v-[4.436,0,.042])@axis
        return v+np.clip((u-.103)/.497,0,1)[:,None]*.15*axis- [.32,0,0]

    # Preserve mesh attributes, including both UV sets. Move only matched components.
    count=0
    for p in list(prim):
        m=mats[p['material']]['name']
        if m not in ('V4_wall','V4_ceiling','V4_frame','V4_glass','V4_black','V4_skirt','V4_rail','050_concrete','A32_trim','A32_pearl','A32_slot'):continue
        idx=p['attributes']['POSITION']
        pos=array(doc,raw,idx)
        f=array(doc,raw,p['indices']).reshape(-1,3)
        v=pos.copy()
        x,y,z=pos.T
        if m in ('V4_wall','V4_ceiling'):
            for a,b in [(4.36,4.04),(6.82,6.62)]:
                v[np.isclose(x,a)&(z<.171),0]=b
            tri=pos[f]
            keep=np.ones(len(f),bool)
            if m=='V4_wall':
                pier=((tri[:,:,0]>=3.729)&(tri[:,:,0]<=4.291)&(tri[:,:,2]>=.169)&(tri[:,:,2]<.591)&(tri[:,:,1]<2.661)).all(1)
                assert pier.sum()==12
                keep &= ~pier
                count+=1
            # Collapse the short ceiling return onto the continuous soffit edge.
            moved=np.isclose(x,4.29)&(y>2.659)&(z<.591)
            v[moved,0]=4.1
            A,B,C=v[f].transpose(1,0,2)
            keep &= ~(moved[f].any(1)&(np.linalg.norm(np.cross(B-A,C-A),axis=1)<1e-8))
            if not keep.all():
                p['indices']=access(f[keep].astype('<u4').reshape(-1,1),'SCALAR')
        elif m in ('V4_rail','050_concrete'):
            v[(x<4.34)&(z<.01),0]-=.32
        elif m=='V4_skirt':
            v[(x>4.34)&(x<4.37)&(z<.2),0]-=.32
            v[(x>6.81)&(x<6.84)&(z<.2),0]-=.20
        else:
            for g in components(pos,f):
                ix=np.unique(f[g])
                a,h,c=pos[ix].min(0);b,H,C=pos[ix].max(0)
                if m in ('A32_trim','A32_pearl','A32_slot'):
                    if 4.35<a<4.36 and C<.25:v[ix,0]=frame(x[ix])
                    elif 6.93<a<6.96 and C<.01:v[ix,0]-=.2
                elif 4.35<a<6.82 and C<.15:
                    if c<0:v[ix]=leaf(pos[ix])
                    elif 4.41<a<4.414 and C<.081:v[ix,0]-=.32
                    else:v[ix,0]=frame(x[ix])
        if not np.array_equal(v,pos):
            array(doc,blob,idx)[:]=v
            doc['accessors'][idx].update(min=v.min(0).tolist(),max=v.max(0).tolist())
    assert count==1
    wall='V4_wall'
    box(wall,[6.9,0,.171],[7.409,2.89,.59])
    box('V4_skirt',[6.884,0,.186],[6.90,.127,.59])
    box('V4_skirt',[6.884,0,.59],[7.394,.127,.606])
    # Continue the soffit to the facade and retain its original vent.
    box(wall,[3.731,2.661,.17],[4.10,2.89,.59])
    # White masonry return with running bond, 215 x 70 mm face and 7 mm recessed joints.
    box(wall,[3.72,-.16,-1.19],[3.997,2.76,0])
    for row in range(38):
        y=-.16+row*.077
        for i in range(-1,6):
            a=-1.19+.222*i+.111*(row%2)
            lo=max(a,-1.19);hi=min(a+.215,0)
            if hi>lo:box('V4_trim',[3.997,y,lo],[4.004,y+.07,hi])
        box('V4_trim',[3.72,y,-1.197],[4.004,y+.07,-1.19])
    def plate(x,y,z,side=0):
        dx,dz=(.037,.005) if not side else (.005,.037)
        box('V4_trim',[x-dx,y-.058,z-dz],[x+dx,y+.058,z+dz])
        if y<.8:
            for h in [-.022,.022]:
                for u in [-.008,.008]:
                    a=x+side*.006+(0 if side else u)
                    b=z+(.006 if not side else u)
                    box('V4_black',[a-.0015,y+h-.005,b-.0015],[a+.0015,y+h+.005,b+.0015])
    plate(3.922,1.04,.175)
    plate(6.766,.41,.175)
    plate(3.735,.40,.79,1)
    for z in (1.76,2.0,3.32):plate(7.405,.37,z,-1)
    plate(7.405,1.49,2.26,-1)
    plate(7.405,1.13,3.68,-1)
    box('V4_trim',[7.377,2.16,3.604],[7.41,2.31,3.746])
    for n,l,h in col['static']+col['doors_ready']:
        if n.startswith('41 balcony mullion'):
            l[0],h[0]=map(float,frame([l[0],h[0]]))
        elif n.startswith('050 leaf'):
            ix=np.array([[x,y,z] for x in (l[0],h[0]) for y in (l[1],h[1]) for z in (l[2],h[2])])
            a=leaf(ix);l[:]=a.min(0).tolist();h[:]=a.max(0).tolist()
        elif n=='041 Pier':l[:]=[6.9,0,.17];h[:]=[7.41,2.89,.59]
        elif n=='023 Facade':h[0]=4.04
        elif n=='031 Facade':l[0]=6.62
        elif n=='fixed facade':
            if l[0]<1:h[0]=4.17
            else:l[0]=4.97
        elif n.startswith('A32 Balcony weather'):l[0]-=.2;h[0]-=.2
        elif n in ('047 End rail','050 rail','050 return') and l[0]<4.34:
            l[0]-=.32
            if h[0]<4.34:h[0]-=.32
    col['static'].append(['051 brick return',[3.72,-.16,-1.197],[4.004,2.76,0]])
    doc['buffers'][0]['byteLength']=len(blob)
    j=json.dumps(doc,separators=(',',':')).encode();j+=b' '*(-len(j)%4)
    dest.mkdir(exist_ok=True)
    (dest/'scene-ue.glb').write_bytes(struct.pack('<4sIII4s',b'glTF',2,28+len(j)+len(blob),len(j),b'JSON')+j+struct.pack('<I4s',len(blob),b'BIN\0')+blob)
    (dest/'collision.json').write_text(json.dumps(col,indent=2))

if __name__ == "__main__":
    import argparse
    import hashlib

    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "collision", "dest"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--stage", nargs=2, type=Path, metavar=("RIG", "SCRATCH"))
    args = parser.parse_args()
    if args.stage:
        rig_path, scratch = args.stage
        if scratch.exists() or scratch.resolve() in {(args.dest / k).resolve() for k in ("scene-ue.glb", "collision.json", "rig.json", "partition.json")}:
            parser.error("Supply a new scratch file")
        rig = json.loads(rig_path.read_bytes())
        if rig["backdrop"]["scene_glb"]["sha256"] != hashlib.sha256(args.source.read_bytes()).hexdigest():
            parser.error("Wrong source rig")
        if rig_path.resolve() == (args.dest / "rig.json").resolve():
            parser.error("Use a separate output directory")
    patch(args.source, args.collision, args.dest)
    if args.stage:
        from partition_scene import partition_scene
        scene = args.dest / "scene-ue.glb"
        rig["backdrop"]["scene_glb"]["sha256"] = hashlib.sha256(scene.read_bytes()).hexdigest()
        rig["room_rects_xz"] = rig["room_rects_xz"][-1:]
        report = partition_scene(scene, scratch, rig["room_rects_xz"])
        for key, data in (("rig", rig), ("partition", report)):
            (args.dest / (key+".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
