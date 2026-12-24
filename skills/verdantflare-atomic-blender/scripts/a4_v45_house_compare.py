"""Score native holds and prepare review sheets from the same RTX 4070 browser path."""

import csv
import hashlib
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import trimesh
from a4_v45_color_audit import metrics
from spz_v2 import decode_for_evaluation

base = Path(sys.argv[1])
r = Path(sys.argv[2])
d = base / "house4"
rev = base / "review"
read = lambda p: json.loads(p.read_bytes())
manifest = read(d / "dual_layer_manifest.json")
frames = read(d / "frames.json")
assert (
    manifest["frozen_camera_table_sha256"]
    == hashlib.sha256((d / "frames.json").read_bytes()).hexdigest()
)
cams = read(d / "cameras.json")
scores = {}


def save(name, images):
    def fit(im):
        return cv2.resize(im, (1280, 720), interpolation=cv2.INTER_AREA)

    assert cv2.imwrite(
        str(rev / (name + ".jpg")),
        np.hstack([fit(x) for x in images]),
        [cv2.IMWRITE_JPEG_QUALITY, 97],
    )


for i in range(42):
    k = cams[i]["room"]
    raw = next(
        x
        for x in manifest["held_out_metrics"]
        if x["camera_id"] == frames[i]["camera_id"]
    )
    gt = cv2.imread(str(d / frames[i]["path"].split("/")[-1]))
    filename = ("route-off-" if i >= 13 else "off-") + k + ".png"
    a = cv2.imread(str(r / "pass2" / filename))
    b = cv2.imread(str(r / "pass3" / filename))
    assert a.shape == b.shape == gt.shape

    def metric(x, gt=gt):
        return metrics(gt[:, :, ::-1].astype(float), x[:, :, ::-1].astype(float))

    first = metric(a)
    second = metric(b)
    row = {"decoded": raw, "prior": first, "viewer": second}
    if i < 13:
        c = cv2.imread(str(r / "pass3" / ("on-" + k + ".png")))
        row["options"] = metric(c)
        save("third-options-" + k, [b, c])
    save("third-" + k, [a, b, gt])
    row["pass"] = bool(
        raw["psnr_db"] >= 30
        and second["psnr_db"] >= 28
        and raw["empty_pixel_ratio"] <= 0.02
        and raw["alpha"]["p01"] >= 0.9
    )
    scores[k] = row
    print(
        k,
        raw["psnr_db"],
        round(second["psnr_db"], 2),
        round(raw["alpha"]["p01"], 4),
        row["pass"],
        flush=True,
    )
(d / "scores.json").write_text(json.dumps(scores, indent=2))
with (d / "gate.csv").open("w", newline="") as f:
    w = csv.writer(f)
    w.writerow(
        [
            "view",
            "decoded_db",
            "pass2_viewer_vs_current_gt_db",
            "pass3_default_db",
            "alpha_p01",
            "alpha_min",
            "empty",
            "ssim",
            "deltaE76",
            "passed",
        ]
    )
    for k, row in scores.items():
        u = row["decoded"]
        w.writerow(
            [
                k,
                u["psnr_db"],
                row["prior"]["psnr_db"],
                row["viewer"]["psnr_db"],
                u["alpha"]["p01"],
                u["alpha"]["min"],
                u["empty_pixel_ratio"],
                row["viewer"]["ssim"],
                row["viewer"]["mean_deltaE76"],
                row["pass"],
            ]
        )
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
(d / "bounds.json").write_text(json.dumps(bounds, indent=2))
print(bounds)
