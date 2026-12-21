"""Estimate a common scene scale from registered pinhole images (requires numpy).

Inputs: cameras_extrinsics.json, manually picked landmarks.json (pixel units).
Rows of drops are frame, counter x/y, floor x/y on the same vertical.
Ceiling picks are directly above the first door jamb. Never use a fitted patch
as floor without checking its semantic label against the photographs.
"""
import argparse
import json
from pathlib import Path

import numpy as np


def measure(data, picks):
    projections = {}
    for camera in data["cameras"]:
        if camera["model"] != "PINHOLE":
            raise ValueError("Expected undistorted PINHOLE")
        fx, fy, cx, cy = camera["params"]
        K = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1.0]])
        K[:2] *= (np.array(picks["size"]) / [camera["width"], camera["height"]])[:, None]
        pose = np.array(camera["c2w_opencv"]).reshape(4, 4)
        projections[int(camera["name"].split("_")[1])] = K @ np.linalg.inv(pose)[:3]

    def triangulate(points):
        rows = []
        for frame, uv in zip(picks["frames"], points, strict=True):
            p = projections[frame]
            rows.extend(p[:2] - np.outer(uv, p[2]))
        mat = np.array(rows)
        point, _, rank, _ = np.linalg.lstsq(mat[:, :3], -mat[:, 3], rcond=None)
        if rank < 3:
            raise ValueError("Landmark needs non-degenerate parallax")
        return point

    def ray(frame, x, y):
        p = projections[frame]
        return np.linalg.solve(p[:, :3], -p[:, 3]), np.linalg.solve(p[:, :3], [x, y, 1])

    a, b, c = map(triangulate, picks["counter"])
    left, right = map(triangulate, picks["door"])
    up = np.cross(b - a, c - b)
    up /= np.linalg.norm(up)
    if up @ (left - a) < 0:
        up *= -1

    def along_vertical(anchor, frame, x, y):
        origin, direction = ray(frame, x, y)
        return np.linalg.lstsq(np.column_stack((up, -direction)), origin - anchor, rcond=None)[0][0]

    drops = []
    for frame, x, y, u, v in picks["drops"]:
        origin, direction = ray(frame, x, y)
        top = origin + direction * ((a - origin) @ up / (direction @ up))
        drops.append(-along_vertical(top, frame, u, v))
    counter = np.median(drops)
    height = counter + ((left + right) / 2 - a) @ up
    width = np.linalg.norm(right - left)
    lengths = np.array([counter, height, width])
    if not np.isfinite(lengths).all() or np.min(lengths) <= 0:
        raise ValueError("Check picks and vertical orientation")
    ratios = np.asarray(picks["priors"]) / lengths
    median = np.median(ratios)
    deviations = ratios / median - 1
    keep = np.abs(deviations) <= 0.1
    if keep.sum() < 2:
        raise ValueError("Fewer than two agreeing references")
    scale = np.median(ratios[keep])
    ceiling = [counter + (left-a) @ up + along_vertical(left, *pick) for pick in picks["ceiling"]]
    return dict(order=["counter", "door_height", "door_width"], raw=lengths.tolist(),
                ratios=ratios.tolist(), median=float(median), deviations=deviations.tolist(),
                retained=keep.tolist(), scale=float(scale), scaled=(scale * lengths).tolist(),
                ceiling_checks=(scale * np.array(ceiling)).tolist(), drops=drops,
                counter_points=[p.tolist() for p in (a, b, c)],
                door_points=[left.tolist(), right.tolist()], up=up.tolist(),
                island_edges=(scale * np.array([np.linalg.norm(b-a), np.linalg.norm(c-b)])).tolist())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cameras", type=Path)
    parser.add_argument("landmarks", type=Path)
    args = parser.parse_args()
    print(json.dumps(measure(json.loads(args.cameras.read_text(encoding="utf8")),
                             json.loads(args.landmarks.read_text(encoding="utf8"))),
                     indent=2, allow_nan=False))
