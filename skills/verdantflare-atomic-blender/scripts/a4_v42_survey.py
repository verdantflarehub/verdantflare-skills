import json
import sys
from pathlib import Path

import cv2
import numpy as np

cache, prev, out = map(Path, sys.argv[1:4])
meta = json.loads((cache / "views.json").read_bytes())
zones = json.loads((prev / "survey.json").read_bytes())["zones"]
boxes = []
for n, (label, x, y, X, Y, h, r, note) in enumerate(zones):
    h = round(sum(map(float, r.split("–"))) / 2, 3)
    if len(sys.argv) == 4:
        h = [0.300, 0.200, 0.165, 0.31, 0.31, 0.34, 0.25][n]
    if n == 2:
        y = 0.591
    if n == 3:
        Y = 7.734
    if n == 4:
        X = 2.831
        Y = 7.726
        y = 6.119
    boxes.append([label, x, y, X, Y, h])
(out / "zones.json").write_text(json.dumps(boxes, ensure_ascii=False), encoding="utf8")
ims = []
for name, ids in [
    ("021_12", [0, 1, 2]),
    ("021_637", [1, 2]),
    ("021_662", [5]),
    ("021_452", [6]),
    ("wet021_1890", [3, 4]),
]:
    im = cv2.imread(str(cache / (name + ".png")))
    m = meta[name]
    P = np.array(m["K"]) @ np.linalg.inv(m["pose"])[:3]
    for i in ids:
        label, x, y, X, Y, h = boxes[i]
        for a, b, d in (
            [(x, 3.915, 0.20 if len(sys.argv) == 4 else 0.26), (3.915, X, 0.13)]
            if i == 2
            else [(x, X, h)]
        ):
            pts = [(a, y), (b, y), (b, Y), (a, Y)]
            for (u, v), (U, V) in zip(pts, pts[1:] + pts[:1]):
                p, q = [P @ [xx, -yy, 2.66 - d, 1] for xx, yy in [(u, v), (U, V)]]
                if max(p[2], q[2]) < 0.05:
                    continue
                if p[2] < q[2]:
                    p, q = q, p
                if q[2] < 0.05:
                    q = p + (q - p) * ((p[2] - 0.05) / (p[2] - q[2]))
                cv2.line(
                    im,
                    tuple(np.int32(p[:2] / p[2])),
                    tuple(np.int32(q[:2] / q[2])),
                    (25, 158, 255) if i % 2 == 0 else (65, 238, 72),
                    2,
                    cv2.LINE_AA,
                )
    cv2.imwrite(str(out / ("edge-" + name + ".jpg")), im, [1, 97])
    ims.append(cv2.resize(im[:238], (720, 134)))
cv2.imwrite(str(out / "edges.jpg"), np.vstack(ims), [1, 97])
