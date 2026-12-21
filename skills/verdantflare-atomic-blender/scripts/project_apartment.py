"""Project the approved apartment GLB into undistorted Route D holdouts."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
import trimesh

import build_2b2
from composite_holdouts import overlay_gray


def render(glb, segment, matrix, output, indices):
    scene = trimesh.load_scene(glb, process=False)
    build_2b2.pieces.clear()
    for node in sorted(scene.graph.nodes_geometry):
        transform, key = scene.graph[node]
        mesh = scene.geometry[key].copy().apply_transform(transform)
        build_2b2.pieces.append(("glb", node, mesh, None))
    renderer = build_2b2.Renderer(False)
    doc = json.loads((segment / "cameras_extrinsics.json").read_bytes())
    if doc["frame"] != "scene" or doc["convention"] != "opencv":
        raise ValueError("Expected scene-frame OpenCV cameras")
    matrix = np.asarray(matrix, dtype=float).reshape(4, 4)
    rot = matrix[:3, :3] / np.linalg.norm(matrix[:3, 0])
    if (not np.isfinite(matrix).all() or not np.allclose(matrix[3], [0, 0, 0, 1])
            or not np.allclose(rot.T @ rot, np.eye(3), atol=1e-6) or np.linalg.det(rot) < 0):
        raise ValueError("Expected a proper similarity")
    output.mkdir(parents=True, exist_ok=True)
    for camera in doc["cameras"]:
        stem = Path(camera["name"]).stem
        if not camera["held_out"] or indices and int(stem.split("_")[1]) not in indices:
            continue
        if camera["model"] != "PINHOLE":
            raise ValueError("Expected undistorted PINHOLE intrinsics")
        pair = Image.open(segment / "held_out_comparisons" / f"cmp_{stem}.png")
        gt = pair.crop((0, 0, pair.width // 2, pair.height)).convert("RGB")
        pose = matrix @ np.reshape(camera["c2w_opencv"], (4, 4))
        axes = pose[:3, :3] / np.linalg.norm(pose[:3, 0])
        size = (gt.width * 2, gt.height * 2)
        k = np.array(camera["params"]) * np.tile(np.divide(size, [camera["width"], camera["height"]]), 2)
        layers = renderer.image(size, pose[:3, 3], axes, k, True)
        overlay_gray(gt, *layers).save(output / f"{stem}.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("glb", "segment", "alignment", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--indices", type=int, nargs="+")
    args = parser.parse_args()
    alignment = json.loads(args.alignment.read_bytes())
    transform = alignment.get("scene_to_apartment", alignment.get("scene_to_plan"))
    if transform is None:
        raise ValueError("Segment is unregistered")
    render(args.glb, args.segment, transform, args.output, args.indices)
