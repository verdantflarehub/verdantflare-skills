"""Fit a segment similarity from measured scene landmarks or shared camera centres."""
import argparse
import json
from pathlib import Path

import numpy as np


def similarity(src, dst):
    x = src - src.mean(axis=0)
    y = dst - dst.mean(axis=0)
    if min(np.linalg.matrix_rank(x), np.linalg.matrix_rank(y)) < 2:
        raise ValueError("At least three non-collinear correspondences are required")
    u, singular, vt = np.linalg.svd(y.T @ x)
    sign = np.sign(np.linalg.det(u @ vt))
    rotation = u @ np.diag([1, 1, sign]) @ vt
    scale = singular @ [1, 1, sign] / np.sum(x*x)
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError("Invalid scale")
    matrix = np.eye(4)
    matrix[:3, :3] = scale * rotation
    matrix[:3, 3] = dst.mean(axis=0) - scale * rotation @ src.mean(axis=0)
    return matrix


def project(matrix, cameras, observations):
    by_name = {c["name"]: c for c in cameras}
    errors = []
    for name, xyz, uv in observations:
        c = by_name[name]
        if c["model"] != "PINHOLE" or not c["held_out"]:
            raise ValueError("Independent undistorted holdout required")
        pose = matrix @ np.reshape(c["c2w_opencv"], (4, 4))
        x, y, z, _ = np.linalg.solve(pose, [*xyz, 1])
        if z <= 0:
            raise ValueError("Landmark behind camera")
        fx, fy, cx, cy = c["params"]
        pred = [fx*x/z + cx, fy*y/z + cy]
        errors.append(dict(name=name, predicted=pred, observed=uv,
                           error_px=float(np.linalg.norm(np.subtract(pred, uv)))))
    return errors


def fit(data, cameras):
    pairs = np.asarray(data["pairs"], dtype=float)
    if pairs.ndim != 3 or pairs.shape[1:] != (2, 3) or not np.isfinite(pairs).all():
        raise ValueError("Expected finite scene/apartment XYZ pairs")
    src, dst = pairs[:, 0], pairs[:, 1]
    matrix = similarity(src, dst)
    errors = np.linalg.norm(src @ matrix[:3, :3].T + matrix[:3, 3] - dst, axis=1)
    checks = project(matrix, cameras, data.get("checks", []))
    return dict(registration="unregistered", scene_to_apartment=None,
                candidate=matrix.tolist(), fit_error_m=errors.tolist(), checks=checks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("points", type=Path)
    parser.add_argument("cameras", type=Path)
    args = parser.parse_args()
    doc = json.loads(args.cameras.read_bytes())
    if doc["frame"] != "scene" or doc["convention"] != "opencv":
        raise ValueError("Expected scene-frame OpenCV cameras")
    print(json.dumps(fit(json.loads(args.points.read_bytes()), doc["cameras"]), indent=2))
