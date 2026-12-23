"""Compare theoretical mirror rays to the delivery bounds and extrusion regions."""

import json
import sys
from pathlib import Path

import numpy as np
import trimesh
from trimesh.ray.ray_pyembree import RayMeshIntersector

base = Path(sys.argv[1])
dst = base / "house4"
dst.mkdir(exist_ok=True)
s = trimesh.load_scene(base / "neutral/scene.glb", process=False)
mesh = s.to_geometry()
it = RayMeshIntersector(mesh)
rows = {}
for i in [4, 5, 8, 9]:
    f = json.loads((base / "house/frames.json").read_bytes())[i]
    m = np.array(f["world_from_camera"]).reshape(4, 4)
    eye = m[:3, 3]
    y, x = np.mgrid[0:1080:4, 0:1920:4]
    v = (
        np.column_stack(
            [(x.ravel() + 0.5 - 960) / 960, (539.5 - y.ravel()) / 960, -np.ones(x.size)]
        )
        @ m[:3, :3].T
    )
    loc, idx, _ = it.intersects_location(
        np.tile(eye, (len(v), 1)), v, multiple_hits=False
    )
    for k, plane, sgn in [("A", 0.198, 1), ("B", 11.062, -1)]:
        test = (
            (np.abs(loc[:, 0] - plane) < 0.008)
            & (loc[:, 1] > 1.086)
            & (loc[:, 1] < 2.18)
            & (loc[:, 2] > 4.8625)
            & (loc[:, 2] < 6.748)
        )
        if not test.any():
            continue
        origin = loc[test]
        vv = v[idx[test]].copy()
        vv[:, 0] *= -1
        p, fi, _ = it.intersects_location(origin + 0.003 * vv, vv, multiple_hits=False)
        p[:, 0] = 2 * plane - p[:, 0]
        cut = ((p < mesh.bounds[0] - 0.05) | (p > mesh.bounds[1] + 0.05)).any(1)
        box = (
            ((p[:, 0] - plane) * sgn >= -2.5)
            & (p[:, 1] > 1.086)
            & (p[:, 1] < 2.18)
            & (p[:, 2] > 4.8625)
            & (p[:, 2] < 6.748)
        )
        back, bi, _ = it.intersects_location(
            origin - 0.006 * vv, v[idx[test]], multiple_hits=False
        )
        row = {
            "visible": int(test.sum()),
            "hits": len(p),
            "outside": float(cut.mean()),
            "inside_zone": float(box.mean()),
            "obstructed": float(
                (np.abs(back[:, 0] - plane) < 0.26).sum() / len(origin)
            ),
            "p50": np.median(p, axis=0).tolist(),
        }
        rows[str(i) + k] = row
        print(i, k, row)
(dst / "mirror-rays.json").write_text(json.dumps(rows, indent=2))
