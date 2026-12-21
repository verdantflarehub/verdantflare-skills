"""Check Route D GLB against GT panels (numpy, trimesh>=4.5, Pillow).

Pass an artifact directory and output directory. Default tests direct projection.
Optional --transform is a JSON 4x4 similarity mapping COLMAP to GLB coordinates.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image, ImageDraw


def project(mesh, camera, transform, size):
    if camera["model"] != "PINHOLE":
        raise ValueError("Requires undistorted PINHOLE frames")
    w, h = size
    pose = np.array(camera["c2w_opencv"]).reshape(4, 4)
    # Inverse similarity maps GLB into the original camera's world frame.
    view = np.linalg.inv(transform @ pose)
    xyz = mesh.vertices @ view[:3, :3].T + view[:3, 3]
    fx, fy, cx, cy = camera["params"]
    uv = (xyz[:, :2] / xyz[:, 2:].clip(1e-6) * [fx, fy] + [cx, cy])
    uv *= [w / camera["width"], h / camera["height"]]
    faces = mesh.faces
    tri = uv[faces]
    valid = ((xyz[faces, 2].min(1) > 1e-4)
             & (tri.max(1) >= 0).all(1) & (tri.min(1) < size).all(1))
    order = np.flatnonzero(valid)
    order = order[np.argsort(xyz[faces[order], 2].mean(1))[::-1]]
    # Painter's algorithm for diagnostic shading, not a depth measurement.
    layer = Image.new("RGBA", size)
    draw = ImageDraw.Draw(layer)
    for i in order:
        n = mesh.face_normals[i]
        light = abs(n @ np.array([0.36, 0.48, 0.8]))
        draw.polygon(tri[i].ravel().tolist(), (0, int(65+185*light), 255, 150),
                     outline=(0, 255, 245, 105))
    return layer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--transform", type=Path)
    args = parser.parse_args()
    src = args.source
    data = json.loads((src / "cameras_extrinsics.json").read_text())
    if data["convention"] != "opencv":
        raise ValueError("Expected OpenCV convention")
    cameras = {Path(c["name"]).stem: c for c in data["cameras"]}
    transform = np.eye(4)
    if args.transform:
        transform = np.array(json.loads(args.transform.read_text())).reshape(4, 4)
    mesh = trimesh.load_scene(src / "scene_raw.glb").to_geometry()
    panels = sorted((src / "mesh_shaded_comparisons").glob("mesh_cmp_*.png"))
    if not panels:
        raise FileNotFoundError("No Route D mesh comparison panels")
    args.output.mkdir(parents=True, exist_ok=True)
    for path in panels:
        key = path.stem.removeprefix("mesh_cmp_")
        panel = Image.open(path).convert("RGB")
        w, h = panel.width // 3, panel.height - 26
        gt = panel.crop((0, 26, w, panel.height))
        layer = project(mesh, cameras[key], transform, gt.size)
        result = Image.new("RGB", (3*w, h+26), "#111827")
        result.paste(gt, (0, 26))
        result.paste(gt, (w, 26))
        result.paste(layer, (w, 26), layer)
        result.paste(panel.crop((2*w, 26, 3*w, panel.height)), (2*w, 26))
        labels = [key + "  |  GT", "GLB + GT  |  " + ("transformed" if args.transform else "direct"),
                  "Route D  |  reference render"]
        for j, label in enumerate(labels):
            ImageDraw.Draw(result).text((j*w+8, 6), label, fill="white")
        result.save(args.output / f"c1_{key}.png")
        print(key, "mask coverage %.2f%%" % (100*np.mean(np.asarray(layer)[:, :, 3] > 0)))


if __name__ == "__main__":
    main()
