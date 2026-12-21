"""Map training frames to Route D holdout pixel coordinates (OpenCV, numpy).

For a fixed lens and fixed intrinsics, fit one low-order inverse image map
from two registered raw/GT pairs. An independent holdout check is required.
Do not use this approximation for moving zoom or varying crop.
"""
import argparse
import json
import tarfile
from pathlib import Path

import cv2 as cv
import numpy as np


def features(x, y, w, h):
    # Polynomial basis normalized near the focal length of the 960 px reference.
    unit = w * 455.0 / 960.0
    a = (x-w/2)/unit
    b = (y-h/2)/unit
    r = a*a+b*b
    return np.stack([a, b, a*r, b*r, a*r*r, b*r*r, a*b, a*a, b*b, np.ones_like(x)], -1)


def register(reference, archive, output, indices):
    cams = json.loads((reference / "cameras_extrinsics.json").read_text())["cameras"]
    held = [i for i, c in enumerate(cams) if c["held_out"]]
    if len(held) < 3 or any(cams[i]["held_out"] for i in indices):
        raise ValueError("Need three holdouts and distinct training images")
    if len({(c["width"], c["height"], tuple(c["params"])) for c in cams}) != 1:
        raise ValueError("Camera intrinsics vary")

    def raw(i):
        name = Path(cams[i]["name"]).stem.split("_", 2)[2]
        with archive.extractfile("frames/" + name + ".jpg") as file:
            return cv.imdecode(np.frombuffer(file.read(), np.uint8), cv.IMREAD_COLOR)

    rows = []
    shape = raw(held[0]).shape
    for i in held:
        panel = reference / "held_out_comparisons" / ("cmp_" + Path(cams[i]["name"]).stem + ".png")
        pair = cv.imread(str(panel), cv.IMREAD_GRAYSCALE)
        h, w = pair.shape[0], pair.shape[1]//2
        gt = pair[:, :w].copy()
        src = raw(i)
        if src.shape != shape or shape[1] != 2*w or shape[0] < 2*h:
            raise ValueError("Expected constant source dimensions and half-width GT")
        target = cv.resize(src, (w, shape[0]//2), interpolation=cv.INTER_AREA)
        target = cv.cvtColor(target, cv.COLOR_BGR2GRAY)[:h]
        p = cv.goodFeaturesToTrack(gt, 1200, .003, 7)
        q, ok, error = cv.calcOpticalFlowPyrLK(gt, target, p, None, winSize=(17, 17))
        valid = (ok.ravel() == 1) & (error.ravel() < 8)
        rows.append((features(*p[valid, 0].T, w, h), q[valid, 0]))

    a, b = map(np.vstack, zip(*rows[:2]))
    keep = np.ones(len(a), bool)
    for threshold in (4, 1, .6, .5, .5):
        if keep.sum() < 100:
            raise ValueError("Too few reliable matches")
        matrix = np.linalg.lstsq(a[keep], b[keep], rcond=None)[0]
        keep = np.linalg.norm(a @ matrix-b, axis=1) < threshold
    for i, (a, b) in zip(held[2:], rows[2:]):
        if len(a) < 50:
            raise ValueError("Insufficient validation features")
        median, p90 = np.percentile(np.linalg.norm(a @ matrix-b, axis=1), [50, 90])
        print(cams[i]["name"], len(a), median, p90)
        if not p90 < 1:
            raise ValueError("Independent 90th percentile residual exceeds pixel tolerance")
    y, x = np.mgrid[:h, :w]
    uv = ((features(x, y, w, h) @ matrix + .5)*2-.5).astype("f")
    output.mkdir(parents=True, exist_ok=True)
    for i in indices:
        image = raw(i)
        if image.shape != shape:
            raise ValueError("Training frame dimensions changed")
        corrected = cv.remap(image, uv, None, cv.INTER_CUBIC, borderMode=cv.BORDER_REPLICATE)
        number = cams[i]["name"].split("_")[1]
        if not cv.imwrite(str(output / f"train_{number}.png"), corrected):
            raise OSError("Failed to write registered image")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("shard", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("indices", type=int, nargs="+", help="zero-based camera indices")
    args = parser.parse_args()
    with tarfile.open(args.shard) as archive:
        register(args.reference, archive, args.output, args.indices)
