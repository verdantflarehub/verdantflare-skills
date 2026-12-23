"""Compare room-facing steps with the archived dropped volumes. Measurements in undistorted pixels."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np

cache, out = map(Path, sys.argv[1:])
meta = json.loads((cache / "views.json").read_bytes())
marks = {
    "entry": [
        (0, 563, 36),
        (12, 665, 52),
        (20, 870, 59),
        (402, 690, 173),
        (407, 782, 139),
        (412, 839, 106),
    ],
    "living": [(402, 369, 138), (407, 444, 118), (412, 470, 91)],
    "west": [(637, 753, 66), (634, 778, 113)],
    "bedA": [(662, 504, 51)],
    "bedB": [(452, 567, 64)],
    "bathW": [(1890, 599, 66)],
    "bathE": [(1890, 365, 51)],
}
# low edge reference points under each hypothesis. D positive towards entrance
corners = {
    "entry": [(5, 6.55, 2.36), (5.04, 5.84, 2.66)],
    "living": [(7.25, 4.21, 2.46), (7.33, 4.4, 2.66)],
    "west": [(4.10, 4.21, 2.53), (4.1, 4.24, 2.66)],
    "bedA": [(1.07, 0.99, 2.32), (1.07, 0.99, 3)],
    "bedB": [(8.56, 0.17, 2.41), (8.56, 0.17, 2.91)],
    "bathW": [(0.82, 7.734, 2.35), (0.82, 7.734, 2.97)],
    "bathE": [(1.81, 7.726, 2.35), (1.81, 7.726, 2.97)],
}


def key(i):
    return ("021_" if i < 1000 else "wet021_") + str(i)


def P(i):
    m = meta[key(i)]
    return np.array(m["K"]) @ np.linalg.inv(m["pose"])[:3]


def pix(i, x, y, z):
    p = P(i) @ [x, -y, z, 1]
    return p[:2] / p[2]


def fit(rows):
    A = []
    for i, x, y in rows:
        p = P(i)
        A.extend([p[0] - x * p[2], p[1] - y * p[2]])
    A = np.array(A)
    return np.linalg.lstsq(A[:, :3], -A[:, 3], rcond=None)[0].tolist()


record = {
    "entry_fit": fit(marks["entry"]),
    "living_top": fit([(402, 369, 105), (407, 444, 84), (412, 470, 55)]),
    "living_bottom": fit(marks["living"]),
}
for k, rows in marks.items():
    e = np.array(
        [[np.linalg.norm(pix(i, *p) - [x, y]) for p in corners[k]] for i, x, y in rows]
    )
    record[k] = {
        "marks": rows,
        "points": corners[k],
        "errors_px": e.tolist(),
        "median_px": np.median(e, axis=0).tolist(),
    }
    print(k, record[k]["median_px"])


def height(i, x, y, D):
    p = P(i)
    return (p[1] - y * p[2]) @ [x, -D, 0, 1] / (y * p[2, 2] - p[1, 2])


record["entry_top_z"] = [
    height(i, 5.04, y, 5.84) for i, y in [(12, 6), (16, 2), (20, 14)]
]
record["living_top_z"] = [
    height(i, 7.33, y, 4.4) for i, y in [(402, 105), (407, 84), (412, 55)]
]
record["lamp_pair_xyz"] = [
    fit([(12, 604, 131), (402, 741, 31)]),
    fit([(12, 805, 127), (402, 422, 48)]),
]
# Separate the direction test from the final roof endpoints. The end of a
# trim line can be obscured even when its projected height is well constrained.
for zone, point in [("west", (4.1, 4.4, 2.66)), ("living", (7.41, 4.4, 2.66))]:
    errors = [pix(i, *point) - [x, y] for i, x, y in marks[zone]]
    record[zone]["model_endpoint"] = point
    record[zone]["endpoint_xy_error_px"] = np.asarray(errors).tolist()
    record[zone]["endpoint_vertical_median_px"] = np.median(
        np.abs(np.array(errors)[:, 1])
    )
for zone, x, d, observed in [
    ("entry", 5.04, 5.84, [(12, 6), (16, 2), (20, 14)]),
    ("living", 7.33, 4.4, [(402, 105), (407, 84), (412, 55)]),
]:
    estimates = [
        height(i, x, y + dy, d + dd)
        for i, y in observed
        for dy in (-3, 3)
        for dd in (-0.08, 0.08)
    ]
    record[zone]["height_sensitivity_m"] = [min(estimates), max(estimates)]
record["visibility"] = {}
ims = []
for i in [12, 20, 402, 407, 412, 634, 637, 662, 452, 1890]:
    row = []
    for m in [0, 1]:
        im = cv2.imread(str(cache / (key(i) + ".png")))
        eye = np.array(meta[key(i)]["pose"])[:3, 3] * [1, -1, 1]
        visible = []

        def face(label, a, b, lo, hi, axis, sign, i=i, eye=eye, im=im, visible=visible):
            pts = [(u, v, h) for (u, v), h in [(a, lo), (b, lo), (b, hi), (a, hi)]]
            q = np.array([P(i) @ [x, -y, z, 1] for x, y, z in pts])
            if q[:, 2].max() < 0.02:
                return
            vs = []
            for p, r in zip(q, np.roll(q, -1, axis=0)):
                if p[2] >= 0.02:
                    vs.append(p)
                if (p[2] - 0.02) * (r[2] - 0.02) < 0:
                    vs.append(p + (r - p) * (0.02 - p[2]) / (r[2] - p[2]))
            poly = np.int32([p[:2] / p[2] for p in vs])
            if (eye[axis] - a[axis]) * sign > 0:
                mask = np.zeros(im.shape[:2], np.uint8)
                cv2.fillPoly(mask, [poly], 1)
                if mask.any():
                    visible.append(label)
                im[mask > 0] = im[mask > 0] * 0.64 + np.array([35, 185, 255]) * 0.36
                cv2.polylines(im, [poly], True, (0, 180, 255), 2)
            elif label not in ["rear", "front"]:
                cv2.line(im, tuple(poly[0]), tuple(poly[1]), (240, 175, 16), 2)

        if i < 650:
            if m:
                face("pocket", (4.05, 5.84), (5.04, 5.84), 2.66, 2.89, 1, 1)
                face("lounge", (4.1, 4.4), (7.41, 4.4), 2.66, 2.89, 1, -1)
                face("west", (4.1, 0.59), (4.1, 4.4), 2.66, 2.89, 0, 1)
            else:
                face("pocket", (4.05, 6.55), (5, 6.55), 2.36, 2.66, 1, -1)
                face("front", (4.12, 4.63), (7.25, 4.63), 2.46, 2.66, 1, 1)
                face("rear", (4.12, 4.21), (7.25, 4.21), 2.46, 2.66, 1, -1)
                face("west", (4.1, 0.59), (4.1, 4.21), 2.53, 2.66, 0, 1)
        for k, rows in marks.items():
            for n, x, y in rows:
                if i == n:
                    u, v = np.int32(pix(i, *corners[k][m]))
                    cv2.circle(im, (x, y), 6, (40, 255, 60), 2)
                    cv2.drawMarker(im, (u, v), (25, 25, 255), 0, 17, 2)
        record["visibility"][str(i) + "_" + str(m)] = visible
        cv2.putText(
            im,
            str(i) + ("  raised" if m else "  v4.2"),
            (18, 275),
            0,
            1,
            (255, 255, 255),
            2,
        )
        row.append(im[:300])
    panel = np.hstack(row)
    cv2.imwrite(str(out / f"edge-{i}.jpg"), panel, [1, 97])
    ims.append(cv2.resize(panel, (1280, 150)))
cv2.imwrite(str(out / "hypotheses.jpg"), np.vstack(ims), [1, 97])
(out / "hypotheses.json").write_text(json.dumps(record, indent=2))
print(record["entry_fit"], record["entry_top_z"], record["living_top_z"])
