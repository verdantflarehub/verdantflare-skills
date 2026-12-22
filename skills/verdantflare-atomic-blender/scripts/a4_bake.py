"""A4 for the corrected Studio 2B2 workspace. Pack with a4_pack.py before running."""
import base64
import json
import math
import os
import struct
import tempfile
import zlib
from pathlib import Path
from collections import defaultdict
import bpy
from mathutils.bvhtree import BVHTree
import numpy as np

EXTRA = {}
FRAMES = {}
HOLD = []
OUT = Path.cwd()
PAD = 4
DENSITY = 256
W,H = 512,288
MIRRORS = {172,175,208,211}
GLASS = {134,136}  # Washer and dryer portholes. Window openings have no planes.
SWATCH = {'mirror':[136,150,155], 'glass':[79,101,115]}
ROOMS = defaultdict(list)
REPORT = {'rooms':{},'frames':list(FRAMES),'holdouts':HOLD,'density':DENSITY}

def png(path, image):
    """Write sRGB bytes, without a second Blender view transform."""
    def chunk(tag,data):
        return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))
    h,w = image.shape[:2]
    header = struct.pack('>IIBBBBB',w,h,8,2,0,0,0)
    raw = b''.join(b'\0'+row.tobytes() for row in image[::-1])
    path.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',header)+
                     chunk(b'IDAT',zlib.compress(raw,3))+chunk(b'IEND',b''))

def load_rgb(blob):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)/'source.jpg'
        p.write_bytes(base64.b64decode(blob))
        im = bpy.data.images.load(str(p),check_existing=False)
        im.colorspace_settings.name = 'Non-Color'
        pixels = np.empty(W*H*4,np.float32)
        im.pixels.foreach_get(pixels)
        bpy.data.images.remove(im)
    return (pixels.reshape(H,W,4)[::-1,:,:3]*255).round().astype(np.uint8)

class Patch:
    """One planar island; coplanar triangles retain common edges."""
    def __init__(self, obj, polygons, vertices):
        self.obj = obj
        self.faces = polygons
        self.area = sum(f.area for f in polygons)
        self.normal = np.array(polygons[0].normal)
        i = int(obj.name[:3])
        self.role = 'mirror' if i in MIRRORS else 'glass' if i in GLASS else 'photo'
        self.verts = vertices
        u = np.eye(3)[np.argmin(abs(self.normal))]
        u -= self.normal*np.dot(u,self.normal)
        u /= np.linalg.norm(u)
        self.axes = np.array([u,np.cross(self.normal,u)])
        points = vertices[[j for p in polygons for j in p.vertices]]
        local = points @ self.axes.T
        self.lo = local.min(0)
        self.extent = np.ptp(local,axis=0)
        self.origin = self.lo@self.axes + self.normal*np.dot(points[0],self.normal)
        self.size = np.maximum(2,np.ceil(self.extent*DENSITY).astype(int))
        assert np.min(self.extent)>1e-7 and np.max(self.size)+2*PAD<=4096
        self.views = []

    def apply_uv(self,x,y,w,h,slot):
        uv = self.obj.data.uv_layers.active.data
        for f in self.faces:
            f.material_index = slot
            for li,j in zip(f.loop_indices,f.vertices):
                st = (self.verts[j]@self.axes.T-self.lo)/self.extent
                uv[li].uv = (np.array([x,y])+PAD+st*self.size)/[w,h]

def layout(objects):
    vs, triangles, owners = [],[],[]
    for obj in objects:
        mesh = obj.data
        assert np.allclose(np.array(obj.matrix_world),np.eye(4),atol=1e-5)
        vertices = np.array([tuple(v.co) for v in mesh.vertices])
        groups = defaultdict(list)
        mesh.materials.clear()
        for layer in list(mesh.uv_layers):
            if layer.name.startswith('A4'):
                mesh.uv_layers.remove(layer)
        uv = mesh.uv_layers.new(name='A4')
        uv.active_render = True
        mesh.uv_layers.active = uv
        for f in mesh.polygons:
            normal = np.array(f.normal)
            key = tuple(np.round(np.r_[normal,np.dot(vertices[f.vertices[0]],normal)],5))
            groups[key].append(f)
        lookup = {}
        for faces in groups.values():
            patch = Patch(obj,faces,vertices)
            ROOMS[obj.users_collection[0].name].append(patch)
            for f in faces:
                lookup[f.index] = patch
        mesh.calc_loop_triangles()
        for tri in mesh.loop_triangles:
            triangles.append(tuple(j+len(vs) for j in tri.vertices))
            owners.append(lookup[tri.polygon_index])
        vs.extend(vertices.tolist())
    return BVHTree.FromPolygons(vs,triangles,all_triangles=True),owners

def visibility(tree,owners):
    # First-hit depth and identity, at the very same pixel centres used to project.
    yy,xx = np.mgrid[:H,:W]
    for name,(sharp,blob) in FRAMES.items():
        rgb = load_rgb(blob)
        if name in EXTRA:
            m = np.array(EXTRA[name][0])
            fx,fy,cx,cy = EXTRA[name][1]
            w,h = 1280,720
        else:
            cam = scene.objects[name]
            m = np.array(cam.matrix_basis)
            fx,fy,cx,cy = cam["intrinsics"]
            w,h = cam["size"]
        assert np.linalg.norm(m[:3,3])>.05
        fx,cx,fy,cy = fx*W/w,cx*W/w,fy*H/h,cy*H/h
        dirs = np.stack(((xx+.5-cx)/fx,(cy-yy-.5)/fy,-np.ones_like(xx)),2)@m[:3,:3].T
        origin = tuple(m[:3,3])
        valid = rgb.max(2)>22
        for _ in range(2):
            valid &= np.roll(valid,1,0)&np.roll(valid,-1,0)&np.roll(valid,1,1)&np.roll(valid,-1,1)
        ids = np.full((H,W),-1,np.int32)
        for y,x in zip(*np.nonzero(valid)):
            idx = tree.ray_cast(origin,tuple(dirs[y,x]),18.)[2]
            if idx is not None:
                ids[y,x] = idx
        # Remap triangles to islands. An occluder never contributes to a hidden face.
        labels = np.array([p.label for p in owners]+[-1],np.int32)[ids]
        counts = np.bincount(labels[labels>=0])
        # Erode within the first-hit labels to measure distance to any mask,
        # silhouette or frame edge. Smoothly taper all the way to the boundary.
        inner = labels.copy()
        inner[[0,-1],:] = -1
        inner[:,[0,-1]] = -1
        support = np.ones((H,W),np.float32)
        for step in range(48):
            interior = (inner[1:-1,1:-1]>=0)
            for neighbour in (inner[1:-1,:-2],inner[1:-1,2:],inner[:-2,1:-1],inner[2:,1:-1]):
                interior &= inner[1:-1,1:-1]==neighbour
            support[1:-1,1:-1] += interior
            inner[1:-1,1:-1][~interior] = -1
        for j in np.flatnonzero(counts>=4):
            patch = patches[j]
            if patch.role!='photo':
                continue
            offset = m[:3,3]-patch.origin
            incidence = offset@patch.normal
            if incidence<=.003:
                continue
            quality = max(5,sharp)**.6*counts[j]**.27
            # Prefer one clear anchor per surface, fall back around occlusions.
            i = int(patch.obj.name[:3])
            if (name=='wet021_bathB_1402' and 192<=i<=216 or
                name=='wet021_bathA_1866' and 156<=i<=180 or
                name=='021_kitchen_233' and i in (0,2,4,6,7,74,75) or
                name=='021_kitchen_002' and 133<=i<=149 or
                name=='021_kitchen_187' and 110<=i<=118 or
                name=='019_frame_00088_img_0088.jpg' and 119<=i<=132):
                quality *= 1.6 if i<8 else 9
            if 138<=i<=149 and name=='021_kitchen_002':
                quality *= 2
            if 192<=i<=216 and name=='wet021_bathB_1402':
                quality *= 2
            patch.views.append((quality,labels,rgb,support,m[:3,3],m[:3,:3],fx,fy,cx,cy))
        print(name, 'visible islands',np.count_nonzero(counts),flush=True)

def fallback(p):
    i = int(p.obj.name[:3])
    if p.role!='photo':
        return SWATCH[p.role]
    if 112<=i<=118 or 'Tap' in p.obj.name:
        return [126,119,110]
    if i in (0,2,4,42) and p.normal[2]>.9:
        return [127,105,89]
    if i in (110,120,123,126,131,132,156,192):
        return [135,124,111]
    if i in (111,121,124,127,158,194,173,176,209,212,226,231):
        return [205,200,191]
    return [183,179,171]

def blur(a):
    for axis in (0,1):
        b = a.swapaxes(0,axis)
        c = b.copy()
        c[1:-1] = .25*(b[:-2]+2*b[1:-1]+b[2:])
        a = c.swapaxes(0,axis)
    return a

def lowpass(a, passes):
    if passes==0 or min(a.shape[:2])<4:
        return blur(a)
    down = blur(a)[::2,::2]
    return blur(lowpass(down,passes-1).repeat(2,0).repeat(2,1)[:len(a),:a.shape[1]])

def texture(p):
    w,h = p.size
    # Bound working memory on large shell faces. Test area on a uniform UV grid.
    scale = min(1,1664/max(w,h))
    a,b = np.maximum(2,np.ceil(p.size*scale).astype(int))
    yy,xx = np.mgrid[:b,:a].astype(np.float32)
    st = np.stack(((xx+.5)/a,(yy+.5)/b),2)*p.extent.astype(np.float32)
    inside = np.ones((b,a),bool)
    if p.area < np.prod(p.extent)*.9999:
        inside[:] = False
        for f in p.faces:
            pts = p.verts[list(f.vertices)]@p.axes.T-p.lo
            sign = np.ones_like(inside)
            for start,end in zip(pts,np.roll(pts,-1,axis=0)):
                dx,dy = end-start
                sign &= dx*(st[:,:,1]-start[1])-dy*(st[:,:,0]-start[0])>=-1e-7
            inside |= sign
    xy = np.flatnonzero(inside)
    pos = st.reshape(-1,2)[xy]@p.axes.astype(np.float32)+p.origin.astype(np.float32)
    accum = np.zeros((len(xy),3),np.float32)
    total = np.zeros(len(xy),np.float32)
    # Prefer a single high-confidence observation; gently blend near occlusion edges.
    for q,labels,rgb,support,c,R,fx,fy,cx,cy in sorted(p.views,key=lambda v:-v[0])[:(len(FRAMES) if int(p.obj.name[:3])<8 else 17)]:
        d = pos-c.astype(np.float32)
        X,Y,Z = (d@R.astype(np.float32)).T
        z = np.maximum(-Z,.001)
        u,v = cx+fx*X/z-.5,cy-fy*Y/z-.5
        idx = np.flatnonzero((u>=1)&(u<W-2)&(v>=1)&(v<H-2)&(Z<-.01))
        x,y = u[idx].astype(int),v[idx].astype(int)
        accept = (labels[y,x]==p.label)&(labels[y+1,x]==p.label)&(labels[y,x+1]==p.label)&(labels[y+1,x+1]==p.label)
        idx,x,y = idx[accept],x[accept],y[accept]
        if not len(idx):
            continue
        du,dv = (u[idx]-x)[:,None],(v[idx]-y)[:,None]
        col = (rgb[y,x]*(1-du)+rgb[y,x+1]*du)*(1-dv)+(rgb[y+1,x]*(1-du)+rgb[y+1,x+1]*du)*dv
        dist = np.linalg.norm(d[idx],axis=1)
        cos = np.maximum(.001,(c-p.origin)@p.normal/dist)
        feather = np.minimum(1,np.minimum.reduce([x,W-1-x,y,H-1-y])/14.)
        if int(p.obj.name[:3])<8:
            weight = (q*.002*cos/(.8+dist))**1.3*(support[y,x]/49)**1.6*feather
        else:
            weight = (q*.002*cos**2/(.4+dist))**3*np.minimum(1,support[y,x]/12)**1.5*feather
        accum[idx] += col*weight[:,None]
        total[idx] += weight
    seen = total>0
    fraction = seen.sum()/max(1,len(seen))
    image = np.zeros((b*a,3),np.float32)
    image[xy[seen]] = accum[seen]/total[seen,None]
    image = image.reshape(b,a,3)
    if seen.any():
        # Multi-resolution normalized fill, keeping all directly observed samples.
        alpha = np.zeros(b*a,np.float32)
        alpha[xy[seen]] = 1
        levels = [(image,alpha.reshape(b,a))]
        while min(levels[-1][1].shape)>1 or max(levels[-1][1].shape)>1:
            im,mask = levels[-1]
            rows,cols = mask.shape
            weights = np.pad(mask,((0,rows%2),(0,cols%2))).reshape((rows+1)//2,2,(cols+1)//2,2).sum((1,3))
            data = np.pad(im*mask[:,:,None],((0,rows%2),(0,cols%2),(0,0))).reshape((rows+1)//2,2,(cols+1)//2,2,3).sum((1,3))
            levels.append((data/np.maximum(weights,1)[:,:,None],weights))
        filled = levels[-1][0]
        for im,mask in reversed(levels[:-1]):
            up = filled.repeat(2,0).repeat(2,1)[:len(im),:im.shape[1]]
            up = blur(up)
            filled = np.where(mask[:,:,None]>0,im,up)
            for _ in range(3):
                filled = np.where(mask[:,:,None]>0,im,blur(filled))
        image = filled
        if int(p.obj.name[:3])<8 and min(a,b)>90:
            # Diffuse the illumination discontinuities of the overlapping camera
            # footprints. Retain the residual grain on the directly seen patches.
            grain = filled-lowpass(filled,2)
            image = .43*filled+.57*lowpass(filled,4)+.55*grain
        # Cabinet fronts need one coherent exposure down to the frame margin.
        if int(p.obj.name[:3]) in (138,139,140,142,143,144,146,147,148,156,192,196):
            image = .68*image+.32*lowpass(image,2)
    else:
        image[:] = fallback(p)
    return image[(np.arange(h)*b//h)[:,None],np.arange(w)*a//w].clip(0,255).astype('uint8'),fraction

def shelves(items):
    shelves = []
    for p in sorted(items,key=lambda p:-p.size[1]):
        w,h = map(int,p.size+2*PAD)
        for page in shelves:
            for row in page:
                if row[2]>=h and row[0]+w<=4096:
                    break
            else:
                y = page[-1][1]+page[-1][2]
                if y+h>4096:
                    continue
                row = [0,y,h,[]]
                page.append(row)
            break
        else:
            row = [0,0,h,[]]
            shelves.append([row])
        row[3].append((p,row[0],row[1]))
        row[0] += w
    for page in shelves:
        yield max(r[0] for r in page),page[-1][1]+page[-1][2],sum((r[3] for r in page),[])

def bake_room(room, items, index):
    stats = {'sheets':[], 'area':0, 'direct':0, 'placeholder':0, 'islands':len(items)}
    REPORT['rooms'][room] = stats
    for j,(w,h,rects) in enumerate(shelves(items)):
        key = f"BaseColor_{index:02d}_{j}"
        path = OUT/(key+'.png')
        stats['sheets'].append([key,w,h])
        data = np.zeros((h,w,3),np.uint8)
        occupied = np.zeros((h,w),bool)
        materials = {}
        for p,x,y in rects:
            iw,ih = p.size+2*PAD
            region = np.s_[y:y+ih,x:x+iw]
            assert not occupied[region].any()
            occupied[region] = True
            image,ratio = texture(p)
            data[region] = np.pad(image,((PAD,PAD),(PAD,PAD),(0,0)),mode='edge')
            stats['area'] += p.area
            stats['direct'] += p.area*ratio
            if p.role!='photo':
                stats['placeholder'] += p.area
            if p.role not in materials:
                mat = bpy.data.materials.new(key+'_'+p.role)
                mat['role'] = p.role
                mat['room'] = room
                mat.use_nodes = True
                materials[p.role] = mat
            mat = materials[p.role]
            slots = p.obj.data.materials
            if mat.name not in slots:
                slots.append(mat)
            p.apply_uv(x,y,w,h,slots.find(mat.name))
        png(path,data)
        im = bpy.data.images.load(str(path))
        im.pack()
        for mat in materials.values():
            nodes = mat.node_tree.nodes
            tex = nodes.new('ShaderNodeTexImage')
            tex.image = im
            tex.location = (-470,280)
            mat.node_tree.links.new(tex.outputs['Color'],nodes.get('Principled BSDF').inputs['Base Color'])
    stats['fill'] = stats['area']-stats['direct']-stats['placeholder']
    print(room, stats,flush=True)

def render():
    # Render a diffuse-colour proof, preserving the lighting in the photograph.
    for mat in bpy.data.materials:
        if not mat.get('role'):
            continue
        nt = mat.node_tree
        tex = next(n for n in nt.nodes if n.type=='TEX_IMAGE')
        emit = nt.nodes.new('ShaderNodeEmission')
        nt.links.new(tex.outputs['Color'],emit.inputs[0])
        nt.links.new(emit.outputs[0],nt.nodes.get('Material Output').inputs[0])
    refs.hide_render = refs.hide_viewport = False
    scene.view_settings.view_transform = 'Standard'
    scene.render.film_transparent = False
    scene.world.use_nodes = False
    scene.world.color = (.22,.32,.39)
    scene.cycles.samples = 2
    for name in HOLD:
        scene.camera = scene.objects[name]
        fx,fy,_,_ = scene.camera["intrinsics"]
        scene.render.pixel_aspect_x = fy/min(fx,fy)
        scene.render.pixel_aspect_y = fx/min(fx,fy)
        scene.render.filepath = str(OUT/(name+'.png'))
        bpy.ops.render.render(write_still=True)

if __name__=='__main__':
    assert FRAMES and len(HOLD)>=6 and not set(FRAMES).intersection(HOLD)
    bpy.ops.wm.open_mainfile(filepath=str(OUT.parents[1]/'project/main.blend'))
    scene = bpy.context.scene
    refs = bpy.data.collections['配准相机']
    assert scene.get('a4_island') and refs.hide_render
    objects = sorted((o for o in scene.objects if o.type=='MESH'),key=lambda o:o.name)
    assert len(objects)==242
    tree,owners = layout(objects)
    patches = sum(ROOMS.values(),[])
    for j,p in enumerate(patches):
        p.label = j
    for mat in list(bpy.data.materials):
        if not mat.users and mat.get('role') and mat.name.startswith('BaseColor_'):
            bpy.data.materials.remove(mat)
    for im in list(bpy.data.images):
        if not im.users and im.name.startswith('BaseColor_'):
            bpy.data.images.remove(im)
    visibility(tree,owners)
    for index,(room,items) in enumerate(ROOMS.items()):
        bake_room(room,items,index)
    REPORT['mesh_count'] = sum(len(o.data.uv_layers.active.data)==len(o.data.loops) for o in objects)
    assert REPORT['mesh_count']==242
    (OUT/'coverage.json').write_text(json.dumps(REPORT,ensure_ascii=False,indent=2))
    scene['A4_glass'] = 'Window and shower openings unmeshed. No projected glass.'
    scene['A4'] = 'BaseColor with captured lighting'
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'A4.blend'))
    bpy.ops.export_scene.gltf(filepath=str(OUT/'2B2_A4.glb'),export_format='GLB',
                              export_extras=True,export_cameras=False,export_yup=True)
    render()
