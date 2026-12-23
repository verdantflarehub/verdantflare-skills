"""Sample the same visible painted surfaces on the 18 mm eye cameras."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
import trimesh
from trimesh.ray.ray_pyembree import RayMeshIntersector

root = Path(sys.argv[1])
out = root / "neutral"
out.mkdir(exist_ok=True)
base = root / "cal"
geos = list(trimesh.load_scene(base / "scene.glb", process=False).dump())
ids = np.repeat([g.visual.material.name for g in geos], [len(g.faces) for g in geos])
mesh = trimesh.util.concatenate(
    [trimesh.Trimesh(g.vertices, g.faces, process=False) for g in geos]
)
cast = RayMeshIntersector(mesh)


def norm(x):
    return x / np.linalg.norm(x)


def measure(im, masks):
    rgb = im[:, :, ::-1].astype(float)
    y = rgb @ np.array([0.299, 0.587, 0.114])
    result = {
        "white_pct": 100 * float((y >= 254).mean()),
        "black_pct": 100 * float((y <= 1).mean()),
        "channel_clip_pct": 100 * float((rgb.max(2) >= 254).mean()),
    }
    for name, mask in masks.items():
        a = (
            cv2.resize(
                mask.astype("uint8"), im.shape[1::-1], interpolation=cv2.INTER_NEAREST
            )
            > 0
        )
        if not a.any():
            continue
        px = rgb[a]
        result[name] = {
            "samples": len(px),
            "median": float(np.median(y[a])),
            "rgb": np.median(px, 0).tolist(),
            "rb": float(np.median(px[:, 0] - px[:, 2])),
        }
    return result


scores = {}
spots = {}
for key, cam in json.loads((base / "eye.json").read_bytes()).items():
    pos = np.array(cam["position_m"])
    f = norm(np.array(cam["target_m"]) - pos)
    right = norm(np.cross(f, [0, 1, 0]))
    up = np.cross(right, f)
    y, x = np.mgrid[:270, :480]
    rays = (
        f + ((x - 239.5) / 240)[..., None] * right - ((y - 134.5) / 240)[..., None] * up
    ).reshape(-1, 3)
    hit = cast.intersects_first(np.tile(pos, (len(rays), 1)), rays)
    labels = np.where(hit >= 0, ids[hit], "").reshape(y.shape)
    masks = {}
    for name in ["wall", "door", "skirt"]:
        m = cv2.erode(
            (labels == "V4_" + name).astype("uint8"), np.ones((3, 3), np.uint8)
        )
        if name == "wall":
            hit_y = pos[1]
            faces = mesh.triangles[hit]
            normals = mesh.face_normals[hit]
            depth = np.sum((faces[:, 0] - pos) * normals, 1) / np.where(
                abs((rays * normals).sum(1)) > 1e-6, (rays * normals).sum(1), 1
            )
            h = (hit_y + depth * rays[:, 1]).reshape(m.shape)
            m *= (h > 0.85) & (h < 2.1) & (depth.reshape(m.shape) < 5)
        masks[name] = m
    points = np.argwhere(masks["wall"] > 0)
    spots[key] = (points[:: max(1, len(points) // 100)][:100]).tolist()
    scores[key] = {}
    pair = []
    for mode, path in [
        ("old", root / "review" / f"cycles-{key}.jpg"),
        ("new", out / f"{key}.jpg"),
    ]:
        if not path.exists():
            continue
        im = cv2.imread(str(path))
        assert im.shape[1] * 9 == im.shape[0] * 16
        pair.append(im)
        res = measure(im, masks)
        scores[key][mode] = res
        print(
            key,
            mode,
            [
                res.get(k, {}).get(v)
                for k, v in [("wall", "median"), ("door", "rb"), ("skirt", "rb")]
            ],
            round(res["white_pct"], 2),
            round(res["black_pct"], 2),
        )
    if len(pair) == 2:
        size = pair[1].shape[1::-1]
        preview = np.hstack(
            [cv2.resize(pair[0], size, interpolation=cv2.INTER_CUBIC), pair[1]]
        )
        assert cv2.imwrite(
            str(root / "review" / f"neutral-{key}.jpg"),
            preview,
            [cv2.IMWRITE_JPEG_QUALITY, 97],
        )
(out / "surface-scores.json").write_text(json.dumps(scores, indent=2))

(out / "wall-yx.json").write_text(json.dumps(spots))

references = {}
for room in ("closetA", "closetB"):
    path = out / (room + "-white.jpg")
    if not path.exists():
        continue
    raw = cv2.imread(str(path))
    assert raw.shape[:2] == (720, 1280)
    px = raw[315:405, 595:685, ::-1].astype(float)
    references[room] = {
        "material": "V4_door",
        "ROI": [595, 315, 685, 405],
        "mean_rgb": px.mean((0, 1)).tolist(),
        "median_R_minus_B": float(np.median(px[:, :, 0] - px[:, :, 2])),
    }
if references:
    (out / "white-check.json").write_text(json.dumps(references, indent=2))
