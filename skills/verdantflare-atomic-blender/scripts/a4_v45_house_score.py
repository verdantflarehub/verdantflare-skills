"""Compare same-camera native Cycles and Viewer frames. Survey frames are visual references only."""

import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import trimesh
from a4_v45_color_audit import metrics
from spz_v2 import decode_for_evaluation

base = Path(sys.argv[1])
d = base / "house"
refs = Path(sys.argv[2])
photos = {
    "living": 227,
    "kitchen": 130,
    "bedA": 662,
    "bedB": 452,
    "bathA": 698,
    "bathB": 568,
    "closetA": 774,
    "closetB": 615,
    "hallA": 645,
    "hallB": 635,
    "balcony": 350,
}
m = json.loads((d / "dual_layer_manifest.json").read_bytes())
eyes = json.loads((base / "neutral/eye.json").read_bytes())
assert len(eyes) == len(m["held_out_metrics"]) == 11
with (d / "convergence.csv").open("w", newline="") as f:
    curve = m["training"]["curve"]
    w = csv.DictWriter(f, fieldnames=list(curve[0]))
    w.writeheader()
    w.writerows(curve)
xyz, _, _, alpha, _ = decode_for_evaluation(d / "scene.spz")
lo, hi = trimesh.load_scene(base / "neutral/scene.glb", process=False).bounds
bounds = {
    "count": len(xyz),
    "min": xyz.min(0).tolist(),
    "max": xyz.max(0).tolist(),
    "outside_5cm": int(((xyz < lo - 0.05) | (xyz > hi + 0.05)).any(1).sum()),
    "glb": [lo.tolist(), hi.tolist()],
    "alpha_min": float(alpha.min()),
}
(d / "bounds.json").write_text(json.dumps(bounds))
print(bounds)
records = {}
for i, key in enumerate(eyes):
    row = next(x for x in m["held_out_metrics"] if x["camera_id"] == f"house{i:03d}")
    records[key] = r = {"decoded": row, "photo": photos[key]}
    print(
        key, row["psnr_db"], row["empty_pixel_ratio"], row["alpha"]["p01"], flush=True
    )
    cy = cv2.imread(str(d / f"house{i:03d}.png"))
    photo = cv2.imread(str(refs / f"{photos[key]}.jpg"))
    views = []

    def fit(x):
        return cv2.resize(x, (1280, 720), interpolation=cv2.INTER_AREA)

    for mode in ["off", "on"]:
        path = d / f"{mode}-{key}.png"
        if not path.exists():
            continue
        v = cv2.imread(str(path))
        assert v.shape == cy.shape
        r[mode] = metrics(cy[:, :, ::-1].astype(float), v[:, :, ::-1].astype(float))
        print(mode, r[mode], flush=True)
        views.append(v)
        if mode == "off":
            assert cv2.imwrite(
                str(base / "review" / f"walk-{key}.jpg"),
                np.hstack([fit(photo), fit(cy), fit(v)]),
                [cv2.IMWRITE_JPEG_QUALITY, 97],
            )
    if len(views) == 2:
        assert cv2.imwrite(
            str(base / "review" / f"spark-{key}.jpg"),
            np.hstack(views),
            [cv2.IMWRITE_JPEG_QUALITY, 98],
        )
(d / "scores.json").write_text(json.dumps(records, indent=2))
