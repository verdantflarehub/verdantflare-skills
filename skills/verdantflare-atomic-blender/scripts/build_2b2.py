"""Carraway 2.B2 layout study. Inputs: 019 directory, output, video, Chinese font.
Drawing coordinates are east/right and down-page from the NW corner, in metres.
Model coordinates are (east, -down, height). No Blender or Station dependency.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image, ImageDraw, ImageFont

from build_blockout_glb import coordinate_map

AREA = 1170 * .3048**2
W = 11.26
NOTCH = .20
D = (AREA + .97 * NOTCH) / W
H = 2.66
# Four outside corners of the wall caps, 1920x1080 frame at 03:50.
CORNERS = [(412,363),(862,363),(910,774),(366,774)]
IW, IL = 1.07, 1.926
IX, IY = 5.17, 5.64
# Rigid horizontal registration: align island centre and its long axis.
OX = IX + IW/2 - 1.110/2
OY = IY + IL/2 - 1.958/2
LOCAL = np.array([[0,-1,0,-OY],[1,0,0,-OX],[0,0,1,0],[0,0,0,1.]])
pieces, doors, windows = [], [], []


def add(group, name, mesh, rect=None):
    mesh.visual.vertex_colors = [222,222,220,255]
    pieces.append((group, name, mesh, rect))


def box(name, x,y,X,Y, z=0.,Z=H, group="wall"):
    assert X>x and Y>y and Z>z, (name,x,y,X,Y,z,Z)
    m=trimesh.creation.box(extents=[X-x,Y-y,Z-z])
    m.apply_translation([(X+x)/2,-(y+Y)/2,(Z+z)/2])
    add(group,name,m,(x,y,X,Y,z,Z))


def fixture(name,x,y,X,Y,z,Z):
    box(name,x,y,X,Y,z,Z,"fit")


def post(name,x,y,r,z,Z,ry=None):
    m=trimesh.creation.cylinder(radius=r,height=Z-z,sections=24)
    if ry:
        m.apply_scale([1,ry/r,1])
    m.apply_translation([x,-y,(z+Z)/2])
    add("fit",name,m)


def opening(name, a,b,axis, fixed,thick, hinge, swing, h=2.05):
    # hinge chooses low/high jamb. swing is the sign of the other axis.
    doors.append((name,a,b,axis,fixed,hinge,swing))
    if axis=="x":
        box(name+" head",a,fixed-thick/2,b,fixed+thick/2,h,H,"head")
    else:
        box(name+" head",fixed-thick/2,a,fixed+thick/2,b,h,H,"head")


def shell(survey=False):
    for x,X,y in [(0,6.94,D),(6.94,7.91,D-NOTCH),(7.91,W,D)]:
        box("Slab",x,0,X,y,-.11,0,"floor")
        box("Lid",x,0,X,y,H,H+.10,"ceiling")
    box("West",0,0,.17,D)
    box("East",W-.17,0,W,D)
    box("Entry west",.17,D-.17,4.23,D)
    box("Entry east",5.16,D-.17,6.94,D)
    box("Service recess",6.94,D-.37,7.91,D-.2)
    box("Rear",7.91,D-.17,W-.17,D)
    box("Notch L",6.80,D-.37,6.94,D-.17)
    box("Notch R",7.91,D-.37,8.05,D-.17)
    opening("Entry",4.23,5.16,"x",D-.085,.17,0,-1,2.12)
    last=.17
    for key,a,b,sill,div in [("West bedroom",1.19,2.65,.06,[.68]),
                              ("Balcony",4.36,6.82,0,[.33,.69]),
                              ("East bedroom",8.10,10.44,.06,[.40,.81]) if survey else
                              ("East bedroom",9.03,10.48,.06,[.34])]:
        box("Facade",last,0,a,.17)
        box(key+" top",a,0,b,.17,2.38,H,"head")
        if sill: box("Sill",a,0,b,.17,0,sill,"frame")
        windows.append((a,b,div))
        for f in [0,*div,1]:
            u=a+f*(b-a)
            box(key+" vertical",u-.022,.07,u+.022,.133,sill,2.38,"frame")
        bar = .66 if survey and key.endswith("bedroom") else 2.04
        box(key+" transom",a,.07,b,.133,bar,bar+.04,"frame")
        box(key+" rail",a,.07,b,.133,sill,sill+.045,"frame")
        last=b
    box("Facade",last,0,W-.17,.17)
    box("Pier",3.73,.17,4.29,.59)
    box("Balcony slab",4.29,-1.30,11.02,0,-.14,-.025,"deck")
    for z in [.08,.29,.5,.71,.92,1.09]:
        box("Balcony rail",4.29,-1.30,11.02,-1.265,z,z+.032,"rail")
        for x in [4.29,10.98]:
            box("End rail",x,-1.265,x+.04,0,z,z+.032,"rail")
    for x in np.linspace(4.31,11.,9):
        box("Upright",x-.02,-1.30,x+.02,-1.26,-.025,1.11,"rail")
    box("West room",3.60,.17,3.73,4.23)
    box("East room",7.41,.17,7.54,4.23)
    for a,b in [(.17,.83),(1.65,2.29),(3.14,3.73)]:
        box("West suite",a,4.23,b,4.36)
    opening("West bedroom",2.29,3.14,"x",4.295,.13,1,-1)
    opening("West suite bath",.83,1.65,"x",4.295,.13,0,-1)
    box("West lobby",1.76,4.36,1.88,4.49)
    box("West lobby",1.76,5.33,1.88,5.55)
    opening("Guest bath",4.49,5.33,"y",1.82,.12,0,-1)
    box("Hall storage",1.88,5.42,4.05,5.55)
    box("Linen",1.76,5.55,1.88,6.11)
    box("Linen",1.88,5.99,2.84,6.11)
    box("Utility west",2.84,5.55,2.97,7.735)
    box("Mechanical divider",2.97,6.43,4.05,6.56)
    box("Service jamb",3.93,5.55,4.05,5.60)
    box("Service jamb",3.93,6.38,4.05,6.43)
    opening("Mech",5.60,6.38,"y",3.99,.12,0,1)
    box("Service jamb",3.93,6.56,4.05,6.63)
    box("Service jamb",3.93,8.18,4.05,8.34)
    opening("Laundry",6.63,8.18,"y",3.99,.12,0,1)
    box("Laundry back",2.22,8.26,3.93,8.39)
    box("West chase",2.22,7.87,2.97,8.26)
    box("Entry niche",3.32,8.39,3.45,D-.17)
    box("East portal",7.41,4.23,7.69,4.63)
    opening("East bedroom",4.63,5.45,"y",7.63,.12,1,1)
    box("East bath wall",9.19,4.23,W-.17,4.36)
    box("East bath jamb",9.19,4.36,9.31,4.46)
    box("East bath jamb",9.19,5.31,9.31,5.54)
    opening("East bath",4.46,5.31,"y",9.25,.12,0,-1)
    box("Shower head wall",7.95,5.42,9.19,5.54)
    box("Cabinet back",7.95,5.54,8.08,D-.37)
    box("Kitchen post",7.57,5.45,7.95,5.84)
    for name,a,b,c,d,y in [("West closet",.17,1.02,1.84,2.97,7.80),
                            ("East closet",9.22,9.38,10.20,W-.17,7.68)]:
        box(name,a,y-.065,b,y+.065)
        box(name,c,y-.065,d,y+.065)
        opening(name,b,c,"x",y,.13,0 if a<1 else 1,1)
    box("East chase",8.08,7.36,9.22,8.21)


def basin(name,x,y,w,d,z):
    t=.045
    for a,b,c,e in [(x,y,x+w,y+t),(x,y+d-t,x+w,y+d),
                    (x,y+t,x+t,y+d-t),(x+w-t,y+t,x+w,y+d-t)]:
        fixture(name,a,b,c,e,z,z+.045)
    fixture(name+" bowl",x+t,y+t,x+w-t,y+d-t,z,z+.009)


def fixtures(survey=False):
    fixture("Island",IX+.09,IY+.1,IX+IW-.07,IY+IL-.10,0,.85)
    fixture("Island stone",IX,IY,IX+IW,IY+IL,.85,.90)
    basin("Sink",5.74,6.65,.446,.66,.9)
    post("Kitchen tap",5.69,6.91,.024,.9,1.20)
    fixture("Spout",5.67,6.89,5.94,6.93,1.17,1.20)
    for j,(a,b) in enumerate([(5.84,6.23),(6.23,7.21),(7.21,7.97),(7.97,8.74)]):
        if not j:
            fixture("Pantry",7.36,a,7.95,b,0,2.59)
            continue
        fixture("Range" if j==2 else "Base",7.38,a,7.95,b,0,.855)
        fixture("Counter",7.35,a,7.95,b,.855,.90)
        fixture("Upper",7.62,a,7.95,b,1.42,2.59)
    fixture("Hood",7.51,7.21,7.62,7.97,1.42,1.84)
    fixture("Return",6.97,8.74,7.95,D-.37,0,.90)
    fixture("Fridge",6.04,8.68,6.97,D-.37,0,1.95)
    fixture("Fridge top",6.04,8.75,6.97,D-.37,1.98,2.59)
    for a in [6.68,7.45]:
        fixture("Laundry",3.13,a,3.85,a+.68,0,.91)
        m=trimesh.creation.cylinder(radius=.217,height=.04,sections=32)
        m.apply_transform(trimesh.transformations.rotation_matrix(np.pi/2,[0,1,0]))
        m.apply_translation([3.866,-a-.34,.455])
        add("fit","Drum",m)
    fixture("Laundry shelf",3.00,6.6,3.55,8.18,1.4,1.45)
    for a,b in [(5.60,6.38),(6.63,7.405),(7.405,8.18)]:
        box("Utility leaf",4.002,a+.004,4.04,b-.004,0,2.045,"panel")
        for z,Z in [(.12,.94),(1.04,1.95)]:
            box("Panel relief",4.04,a+.075,4.054,b-.075,z,Z,"panel")
        handle = a+.055 if a>7.41 or a<6 else b-.055
        box("Latch",4.04,handle-.03,4.10,handle+.03,.95,1.0,"panel")
    box("Front door",4.23,D-.12,5.16,D-.072,0,2.12,"panel")
    for z,Z in [(.11,.96),(1.08,2.01)]:
        box("Entry panel",4.32,D-.14,5.07,D-.12,z,Z,"panel")
    box("Entry lever",4.89,D-.21,5.08,D-.14,.965,1.0,"panel")
    fixture("Mech",3.05,5.62,3.80,6.36,0,2.16)
    fixture("Entry bench",3.45,8.41,3.89,9.42,0,.47)
    for west in [True,False]:
        x=.17 if west else W-.74
        fixture("Vanity",x,4.62,x+.57,6.97,.10,.86)
        fixture("Vanity top",x,4.60,x+.57,6.99,.86,.90)
        for y in [4.84,5.95]:
            basin("Basin",x+.065,y,.44,.64,.90)
            post("Tap",x+(.08 if west else .49),y+.32,.022,.945,1.10)
            mx=x+.018 if west else x+.54
            fixture("Mirror",mx,y-.10,mx+.025,y+.74,1.14,2.02)
        tx=.23 if west else 10.84
        fixture("WC tank",tx,7.085,tx+.19,7.525,0,.755)
        post("WC",.65 if west else 10.62,7.305,.315,0,.42,.194)
    fixture("Bathtub",2.05,6.11,2.84,7.735,0,.21)
    for x,y,X,Y in [(2.05,6.11,2.14,7.735),(2.75,6.11,2.84,7.735),
                    (2.14,6.11,2.75,6.21),(2.14,7.635,2.75,7.735)]:
        fixture("Bath rim",x,y,X,Y,.21,.54)
    fixture("Shower pan",8.08,5.54,9.10,7.36,0,.05)
    for y in (5.56,6.46,7.32):
        fixture("Shower frame",9.06,y,9.1,y+.03,0,2.08)
    for z in (.05,2.04):
        fixture("Shower rail",9.06,5.56,9.10,7.35,z,z+.04)
    for x,y in [(2.46,6.23),(8.53,5.65)]:
        post("Riser",x,y,.018,.61,2.14)
        post("Showerhead",x,y+.10,.105,2.09,2.14)
    for a,b,y in [(.17,3.32,7.87),(8.08,11.09,7.75)]:
        if survey:
            # Walkthrough shows open hanging shelves, with no cubby dividers.
            for z in (.96,1.85):
                fixture("Wardrobe back",a,y+1.14,b,y+1.54,z,z+.038)
                fixture("Hanging rail",a+.1,y+1.19,b-.08,y+1.22,z-.09,z-.06)
            if a < 1:
                fixture("Wardrobe side",b-.36,8.39,b,y+1.14,1.85,1.888)
                fixture("Hanging rail",b-.30,8.41,b-.27,y+1.14,1.76,1.79)
            else:
                fixture("Wardrobe side",b-.42,y,b,y+1.14,1.85,1.888)
            continue
        for z in (.13,.96,1.85,2.21):
            fixture("Wardrobe back",a,y+1.14,b,y+1.54,z,z+.038)
            side=a if a<1 else b-.42
            fixture("Wardrobe side",side,y,side+.42,y+1.14,z,z+.038)
        for x in (a+.05,(a+b)/2,b-.09):
            fixture("Wardrobe partition",x,D-.56,x+.04,D-.18,0,2.24)
        fixture("Hanging rail",a+.1,D-.48,b-.08,D-.45,1.73,1.76)


def export(out, matrix, file, groups=None):
    scene=trimesh.Scene()
    for j,(group,name,m,_) in enumerate(pieces):
        if groups and group not in groups:
            continue
        label=f"{j:03d} {name}"
        part=m.copy()
        part.unmerge_vertices()
        part.apply_transform(matrix)
        scene.add_geometry(part,geom_name=label,node_name=label)
    scene.export(str(out/file))
    return scene


def unit(v):
    return v/np.maximum(np.linalg.norm(v,axis=-1,keepdims=True),1e-10)


class Renderer:
    def __init__(self, cut, service=False):
        from embreex import rtcore_scene
        from embreex.mesh_construction import TriangleMesh
        self.scene=rtcore_scene.EmbreeScene()
        triangles=[]
        labels=[]
        for idx,(group,name,m,rect) in enumerate(pieces):
            if (cut and group=="ceiling") or ((cut or service) and group=="panel"):
                continue
            triangles.append(m.triangles)
            labels.extend([idx]*len(m.faces))
        self.labels=np.array(labels+[-1])
        self.soup=TriangleMesh(self.scene,np.concatenate(triangles).astype("f"))

    def image(self, size, eye, axes, intr, proof=False):
        from scipy.ndimage import gaussian_filter,maximum_filter
        w,h=size
        fx,fy,cx,cy=intr
        eye=np.asarray(eye,dtype="f")
        x=((np.arange(w,dtype="f")+.5-cx)/fx)[:,None]
        y=((np.arange(h,dtype="f")+.5-cy)/fy)[:,None,None]
        basis=axes.T.astype("f")
        rays=(x*basis[0]+y*basis[1]+basis[2]).reshape(-1,3).astype("f")
        result=self.scene.run(np.tile(eye,(len(rays),1)),rays,output=1)
        hit=result["primID"]>=0
        labels=self.labels[result["primID"]].reshape(h,w)
        n=unit(result["Ng"]).reshape(h,w,3)
        edge=np.zeros((h,w),bool)
        for ax in [0,1]:
            e=np.sum(np.diff(n,axis=ax)**2,axis=2)>.30
            if proof:
                e |= np.diff(labels,axis=ax)!=0
            else:
                e |= np.abs(np.diff(np.minimum(18,result["tfar"].reshape(h,w)),axis=ax))>.12
            if ax:
                edge[:,1:] |= e
            else:
                edge[1:] |= e
        norm=n.reshape(-1,3)[hit]
        t=result["tfar"][hit]
        pts=eye+rays[hit]*t[:,None]+norm*.001
        light=unit(np.array([-.32,.65,.87],"f"))
        val=177+47*np.maximum(0,norm@light)+12*norm[:,2]
        val+=8*np.clip(1+pts[:,1]/5,0,1)
        val+=np.minimum(1.,pts[:,2])*5
        if not proof:
            # Soft corner occlusion and a broad skylight from the balcony.
            occ=np.zeros(len(pts),dtype="f")
            for direction in [[1,.2,.4],[-1,.2,-.4],[.4,1,.2],[-.4,-1,.2],
                              [.2,-.4,1],[.2,.4,-1],[-.6,.7,.7],[.6,.7,-.7]]:
                d=unit(norm+unit(np.array(direction,"f"))*.965)
                dist=self.scene.run(pts,d,output=1)["tfar"]
                occ+=np.maximum(0,1-dist/1.25)**2
            val-=occ*12
            val+=np.clip(1.0-np.abs(pts[:,1])/3,0,1)*15
            val+=np.clip(1-np.abs(pts[:,2]-2.66)*100,0,1)*7
        surface=np.full((h,w),248,dtype="f")
        surface.ravel()[hit]=np.clip(val,78,245)
        if proof:
            mask=Image.fromarray(hit.reshape(h,w))
            return Image.fromarray(surface.astype("uint8")),mask,Image.fromarray(maximum_filter(edge,3))
        surface=.68*surface+.32*gaussian_filter(surface,1.25)
        surface[edge]*=.76
        rgb=np.stack([surface+1,surface+1,surface+.6],axis=-1)
        rgb[~hit.reshape(h,w)]=[242,245,246]
        return Image.fromarray(np.uint8(rgb))

    def perspective(self,eye,target,focal,wide=False):
        pos=np.array(eye)*[1.,-1.,1.]
        f=unit(np.array(target)*[1.,-1.,1.]-pos)
        r=unit(np.cross(f,[0.,0.,1.]))
        basis=np.column_stack((r,np.cross(f,r),f))
        w,h=(1728,1296) if wide else (1344,896)
        return self.image((w,h),pos,basis,(focal,focal,w/2,h/2))


def views(out):
    cut=Renderer(True)
    for key,eye,target,focal in [
        ("01_overview",(5.63,17,21),(5.63,4.63,.9),2000),
        ("02_from_balcony",(17,-10,17),(5.48,4.72,.8),1700),
        ("03_from_entry",(-7.5,16,15),(5.66,4.8,.92),1620)]:
        cut.perspective(eye,target,focal,True).save(out/(key+".png"))
        print(key,flush=True)
    room=Renderer(False)
    service=Renderer(False,True)
    for key,eye,target,focal in [
        ("04_living",(5.63,5.39,1.50),(5.75,0,1.32),808),
        ("05_kitchen",(4.24,8.76,1.57),(6.48,6.88,1.27),591),
        ("06_bed_west",(3.27,3.97,1.50),(1.50,1.1,1.24),675),
        ("07_bed_east",(7.84,4.09,1.49),(9.71,.88,1.25),680),
        ("08_bath_west",(1.39,4.53,1.56),(1.66,6.89,.97),502),
        ("09_bath_east",(10.04,4.53,1.49),(9.72,6.94,1.10),510),
        ("10_closet_west",(1.41,7.76,1.42),(1.27,9.27,1.16),544),
        ("11_closet_east",(9.77,7.69,1.43),(9.98,9.32,1.13),543),
        ("12_entry",(4.65,9.36,1.51),(5.08,5.8,1.22),580),
        ("13_balcony",(4.62,-.66,1.46),(10.72,-.37,1.15),686),
        ("14_laundry",(5.06,7.67,1.43),(3.72,7.37,1.11),525),
        ("15_mech",(5.05,6.08,1.43),(3.55,5.99,1.15),518),
        ("16_tub",(1.01,5.88,1.53),(2.54,6.98,.70),653),
        ("17_shower",(10.15,7.08,1.49),(8.72,6.14,1.18),572),
        ("18_hall",(5.39,1.22,1.52),(5.43,6.87,1.23),791)]:
        (service if key[:2] in ("14","15") else room).perspective(eye,target,focal).save(out/(key+".png"))
        print(key,flush=True)


def overlays(root,out,scene_to_plan):
    from composite_holdouts import overlay_gray
    render=Renderer(False)
    data=json.loads((root/"reference/cameras_extrinsics.json").read_text())
    if data["frame"]!="scene" or data["convention"]!="opencv":
        raise ValueError("Use 019 normalized camera poses")
    for camera in data["cameras"]:
        if not camera["held_out"]:
            continue
        stem=Path(camera["name"]).stem
        pair=Image.open(root/"reference/held_out_comparisons"/("cmp_"+stem+".png"))
        gt=pair.crop((0,0,pair.width//2,pair.height)).convert("RGB")
        pose=scene_to_plan@np.array(camera["c2w_opencv"]).reshape(4,4)
        axes=pose[:3,:3]/np.linalg.norm(pose[:3,0])
        size=(gt.width*2,gt.height*2)
        k=np.array(camera["params"])*np.tile(np.divide(size,[camera["width"],camera["height"]]),2)
        layers=render.image(size,pose[:3,3],axes,k,True)
        overlay_gray(gt,*layers).save(out/("match_"+stem.split("_")[1]+".png"))


def geometry(root,out,survey=False):
    pieces.clear()
    doors.clear()
    windows.clear()
    shell(survey)
    fixtures(survey)
    out.mkdir(parents=True,exist_ok=True)
    scale=json.loads((root/"scale.json").read_text())
    to_plan=np.linalg.inv(LOCAL)@coordinate_map(scale)
    export(out,np.eye(4),"2B2.glb")
    export(out,np.eye(4),"2B2_open.glb",{"wall","head","rail","frame","deck","floor","fit"})
    export(out,np.linalg.inv(to_plan),"2B2_route_d.glb")
    (out/"alignment.json").write_text(json.dumps(dict(scene_to_plan=to_plan.tolist(),
        plan_to_019_metric=LOCAL.tolist(),area=AREA,ceiling=H,units="estimated metres",
        outside=[W,D],doors=doors,windows=windows,components=len(pieces)),indent=2))
    return to_plan


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--video",type=Path)
    parser.add_argument("--font",type=Path)
    parser.add_argument("--only",choices=["views","overlays","plan"])
    parser.add_argument("--survey-021",action="store_true",help="Use full-tour bedroom window estimates")
    args=parser.parse_args()
    t=geometry(args.root,args.output,args.survey_021)
    if args.only in (None,"overlays"):
        overlays(args.root,args.output,t)
    if args.only in (None,"views"):
        views(args.output)
    if args.only in (None,"plan"):
        from draw_2b2 import plan
        plan(args.output,args.font,args.video,globals())
