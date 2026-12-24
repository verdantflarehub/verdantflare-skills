"""Reproject delivered GLB depth breaks on the same Cycles and default Viewer cameras."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
import trimesh
from trimesh.ray.ray_pyembree import RayMeshIntersector

root = Path(sys.argv[1])
d = root / "house"
scene = trimesh.load_scene(root / "neutral/scene.glb", process=False)
mesh = scene.to_geometry()
intersector = RayMeshIntersector(mesh)
eyes = json.loads((root / "neutral/eye.json").read_bytes())
frames = json.loads((d / "frames.json").read_bytes())
stats = {}
for j, key in enumerate(eyes):
    m = np.array(frames[j]["world_from_camera"]).reshape(4, 4)
    origin = m[:3, 3]
    assert np.linalg.norm(origin - eyes[key]["position_m"]) < 1e-5
    depth = np.full(1280 * 720, 30.0)
    for y0 in range(0, 720, 60):
        y, x = np.mgrid[y0 : y0 + 60, 0:1280]
        vec = (
            np.column_stack(
                [
                    (x.ravel() + 0.5 - 640) / 640,
                    (359.5 - y.ravel()) / 640,
                    -np.ones(x.size),
                ]
            )
            @ m[:3, :3].T
        )
        loc, idx, _ = intersector.intersects_location(
            np.tile(origin, (len(vec), 1)), vec, multiple_hits=False
        )
        depth[y0 * 1280 + idx] = (origin - loc) @ m[:3, 2]
    z = depth.reshape(720, 1280)
    edge = (cv2.dilate(z, np.ones((3, 3), np.uint8)) - z) > 0.12
    ims = []
    stats[key] = {}
    for label, p in [
        ("cycles", d / f"house{j:03d}.png"),
        ("viewer", d / f"off-{key}.png"),
    ]:
        im = cv2.resize(cv2.imread(str(p)), (1280, 720), interpolation=cv2.INTER_AREA)
        contrast = cv2.Canny(im, 25, 55)
        stats[key][label] = float(
            (cv2.dilate(contrast, np.ones((7, 7), np.uint8))[edge] > 0).mean()
        )
        im[edge] = [167, 243, 3]
        ims.append(im)
    assert cv2.imwrite(
        str(root / "review" / f"geometry-{key}.jpg"),
        np.hstack(ims),
        [cv2.IMWRITE_JPEG_QUALITY, 97],
    )
    print(key, stats[key], flush=True)
(d / "alignment.json").write_text(json.dumps(stats, indent=2))
