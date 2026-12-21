"""Check exported 2.B2 topology, similarity, footprint and image landmarks."""
import argparse
import json
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image


def verify(root,out):
    meta=json.loads((out/"alignment.json").read_text())
    t=np.array(meta["scene_to_plan"])
    glb=trimesh.load_scene(out/"2B2.glb",process=False)
    route=trimesh.load_scene(out/"2B2_route_d.glb",process=False)
    cut=trimesh.load_scene(out/"2B2_open.glb",process=False)
    assert len(glb.geometry)==meta["components"] and set(glb.geometry)==set(route.geometry)
    hidden={"Lid","Utility leaf","Panel relief","Latch","Front door","Entry panel","Entry lever"}
    assert set(cut.geometry)=={k for k in glb.geometry if k.split(" ",1)[1] not in hidden}
    assert all(not name.endswith(" Lid") for name in cut.geometry)
    diffs=[]
    area=0
    for k,g in glb.geometry.items():
        m=route.geometry[k].copy().apply_transform(t)
        diffs.append(np.abs(m.vertices-g.vertices).max())
        assert len(m.faces)==len(g.faces)
        if k.endswith(" Slab"):
            area+=np.prod(g.extents[:2])
    assert max(diffs)<1e-5 and abs(area-1170*.3048**2)<1e-4
    for file in out.glob("*.png"):
        with Image.open(file) as img:
            img.verify()
    assert len(list(out.glob("match_*.png")))==7
    assert len(list(out.glob("[01][0-9]_*.png")))==19

    marks=json.loads((root/"landmarks.json").read_text())
    cams=json.loads((root/"reference/cameras_extrinsics.json").read_text())["cameras"]
    island=next(g.bounds for k,g in glb.geometry.items() if k.endswith(" Island stone"))
    door=next(g.bounds for k,g in glb.geometry.items() if k.endswith(" East bedroom head"))
    (a,b,_),(c,d,z)=island
    (x,y,h),(_,Y,_)=door
    points=np.array([[a,d,z],[a,b,z],[c,b,z],[x,Y,h],[x,y,h]])
    errors={}
    for j,index in enumerate(marks["frames"]):
        cam=cams[index]
        assert int(cam["name"].split("_")[1])==index and cam["held_out"]
        pose=t@np.array(cam["c2w_opencv"]).reshape(4,4)
        q=trimesh.transform_points(points,np.linalg.inv(pose))
        assert q[:,2].min()>0
        uv=(q[:,:2]/q[:,2:]*cam["params"][:2]+cam["params"][2:])
        uv*=np.divide(marks["size"],[cam["width"],cam["height"]])
        target=np.array(marks["counter"]+marks["door"])[:,j]
        errors[index]=np.linalg.norm(uv-target,axis=1).round(3).tolist()
    report=dict(area_sqm=area,max_roundtrip_m=float(max(diffs)),parts=len(glb.geometry),
                faces=sum(len(g.faces) for g in glb.geometry.values()),
                image_size=marks["size"],counter3_door2_errors_px=errors,
                median_px=float(np.median(list(errors.values()))))
    print(report)
    (out/"checks.json").write_text(json.dumps(report,indent=2))


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root",type=Path)
    ap.add_argument("output",type=Path)
    args=ap.parse_args()
    verify(args.root,args.output)
