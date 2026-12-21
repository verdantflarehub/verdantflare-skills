"""Build metric and Route D blockouts plus camera proofs. Requires numpy, Pillow, scipy, trimesh.

Input folder contains blockout.json, scale.json and reference/ (Route D artifacts).
Training inputs are registered train_NNNNN.png frames in the same pinhole view.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image
from scipy.ndimage import gaussian_filter, maximum_filter

from composite_holdouts import overlay_gray


def coordinate_map(scale):
    a, b, _ = np.array(scale["counter_points"])
    up = np.array(scale["up"])
    x = (b-a) / np.linalg.norm(b-a)
    rotation = np.array([x, np.cross(up, x), up])
    np.testing.assert_allclose(rotation @ rotation.T, np.eye(3), atol=1e-6)
    transform = np.eye(4)
    transform[:3, :3] = rotation * scale["scale"]
    transform[:3, 3] = [0, 0, scale["scaled"][0]] - transform[:3, :3] @ a
    return transform


def build(boxes, transform, output):
    for label, matrix in (("metric_z_up", np.eye(4)), ("route_d", np.linalg.inv(transform))):
        scene = trimesh.Scene()
        for name, bounds in boxes.items():
            lo, hi = np.array(bounds).reshape(2, 3)
            if np.any(hi <= lo):
                raise ValueError(name)
            mesh = trimesh.creation.box(extents=hi-lo)
            mesh.apply_translation((hi+lo)/2)
            mesh.apply_transform(matrix)
            mesh.unmerge_vertices()
            mesh.visual.vertex_colors = [219, 220, 221, 255]
            scene.add_geometry(mesh, node_name=name, geom_name=name)
        scene.export(str(output / (label + ".glb")))
    # Trace the reloaded GLB in its orthogonal local frame. No per-view adjustment.
    scene = trimesh.load_scene(output / "route_d.glb", process=False)
    recovered = {}
    for node in scene.graph.nodes_geometry:
        pose, geom = scene.graph[node]
        mesh = scene.geometry[geom].copy().apply_transform(transform @ pose)
        assert len(mesh.faces) == 12
        np.testing.assert_allclose(mesh.bounds.ravel(), boxes[node], atol=1e-5)
        recovered[node] = np.round(mesh.bounds, 5)
    assert set(recovered) == set(boxes)
    return recovered


def trace(boxes, origin, axes, size, intrinsics, omit=()):
    """Nearest ray/box intersection, including near-plane crossings and occlusion."""
    w, h = size
    fx, fy, cx, cy = intrinsics
    x = (np.arange(w, dtype="f") + .5 - cx) / fx
    y = (np.arange(h, dtype="f")[:, None] + .5 - cy) / fy
    inv = []
    for a, b, c in axes.astype("f"):
        d = x*a + y*b + c
        inv.append(1 / np.where(abs(d) < 1e-8, 1e-8, d))
    z = np.full((h, w), 1000, dtype="f")
    surface = np.zeros((h, w), dtype="i")
    for idx, (name, bounds) in enumerate(boxes.items(), 1):
        if name in omit:
            continue
        lo, hi = (bounds - origin).astype("f")
        near = np.full_like(z, -np.inf)
        far = np.full_like(z, np.inf)
        face = np.zeros_like(surface)
        for k, ray in enumerate(inv):
            p, q = lo[k]*ray, hi[k]*ray
            start = np.minimum(p, q)
            face = np.where(start > near, 2*k+(ray < 0), face)
            np.maximum(near, start, out=near)
            np.minimum(far, np.maximum(p, q), out=far)
        hit = (near > .001) & (near < far) & (near < z)
        z[hit] = near[hit]
        surface[hit] = 6*idx + face[hit]
    mask = surface > 0
    # Directional clay shading and short-range contact shading from screen depth.
    gray = np.array([190, 206, 214, 180, 164, 233], dtype="f")[surface % 6]
    gray -= np.minimum(z, 10) * 1.8
    depth = np.minimum(z, 14)
    for sigma, strength in ((.004, 26), (.02, 18), (.05, 9)):
        blur = gaussian_filter(depth, w*sigma)
        gray -= np.clip((depth-blur)/(w*sigma*.012), 0, 1)*strength
    gray[~mask] = 248
    edge = np.zeros_like(mask)
    edge[:, 1:] |= surface[:, 1:] != surface[:, :-1]
    edge[1:] |= surface[1:] != surface[:-1]
    return Image.fromarray(np.uint8(gray)), Image.fromarray(mask), Image.fromarray(edge)


def view(boxes, eye, target, focal, omit):
    forward = np.subtract(target, eye)
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, [0., 0., 1.])
    right /= np.linalg.norm(right)
    axes = np.column_stack([right, np.cross(forward, right), forward])
    img, _, edge = trace(boxes, eye, axes, (1920, 1200), (focal, focal, 960, 600), omit)
    img.paste(125, mask=edge)
    return img.resize((1600, 1000), Image.Resampling.LANCZOS)


def main(source, output, training):
    def read(path):
        return json.loads(path.read_text(encoding="utf8"))

    output.mkdir(parents=True, exist_ok=True)
    transform = coordinate_map(read(source / "scale.json"))
    boxes = build(read(source / "blockout.json")["boxes"], transform, output)
    ref = source / "reference"
    data = read(ref / "cameras_extrinsics.json")
    if data["frame"] != "scene" or data["convention"] != "opencv":
        raise ValueError("Expected scene-frame OpenCV cameras")
    for cam in data["cameras"]:
        stem = Path(cam["name"]).stem
        frame = stem.split("_")[1]
        if cam["held_out"]:
            pair = Image.open(ref / "held_out_comparisons" / ("cmp_"+stem+".png"))
            gt = pair.crop((0, 0, pair.width//2, pair.height))
            kind = "held"
        elif training and (training / f"train_{frame}.png").exists():
            gt = Image.open(training / f"train_{frame}.png")
            kind = "train"
        else:
            continue
        if cam["model"] != "PINHOLE":
            raise ValueError(cam["model"])
        pose = transform @ np.array(cam["c2w_opencv"]).reshape(4, 4)
        axes = pose[:3, :3] / np.linalg.norm(pose[:3, 0])
        size = (gt.width*2, gt.height*2)
        K = np.array(cam["params"]) * np.tile(np.divide(size, [cam["width"], cam["height"]]), 2)
        gray, mask, edge = trace(boxes, pose[:3, 3], axes, size, K)
        edge = Image.fromarray(maximum_filter(np.asarray(edge), 3))
        overlay_gray(gt.convert("RGB"), gray, mask, edge).save(output / f"{kind}_{frame}.png")
    views = [
        ([6.7,-7.4,7.5], [-.65,.85,.85], 1690, ["Ceiling", "Hall wall"]),
        ([3.32,-.78,1.58], [.33,1.13,1.18], 900, []),
        ([-3.85,-.53,1.62], [1.75,1.32,1.20], 1460, []),
    ]
    for i, args in enumerate(views, 1):
        view(boxes, *args).save(output / f"view_{i}.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--training", type=Path)
    main(**vars(parser.parse_args()))
