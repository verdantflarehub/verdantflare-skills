"""Measure green-minus-magenta residuals on matched clean wall pixels."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np

d = Path(sys.argv[1])
base = Path(sys.argv[2])
pts = json.loads((d / "neutral/wall-yx.json").read_bytes())
data = {}
for j, k in enumerate(json.loads((d / "neutral/eye.json").read_bytes())):
    if k not in ("bathA", "bathB", "closetA", "closetB", "hallA", "hallB"):
        continue
    ys, xs = np.array(pts[k]).T
    row = {}
    for p, truth in [
        ("pass2", d / "house" / f"house{j:03d}.png"),
        ("pass3", d / "house4" / f"full{j:03d}.png"),
    ]:

        def chroma(path, ys=ys, xs=xs):
            im = cv2.imread(str(path)).astype(np.float32)
            a = cv2.resize(im, (480, 270), interpolation=cv2.INTER_AREA)
            return (a[:, :, 1] - 0.5 * (a[:, :, 0] + a[:, :, 2]))[ys, xs]

        if not (base / p / f"dc-{k}.png").exists():
            continue
        gt = chroma(truth)
        for mode in ("off", "dc"):
            x = chroma(base / p / f"{mode}-{k}.png") - gt
            row[p + "-" + mode] = [
                round(float(np.std(x)), 3),
                round(float(np.mean(np.abs(x))), 3),
            ]
    data[k] = row
    print(k, row)
(d / "house4/wall-chroma.json").write_text(json.dumps(data, indent=2))
