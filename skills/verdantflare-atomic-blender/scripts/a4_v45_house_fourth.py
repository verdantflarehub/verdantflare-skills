"""Score the selected A4 fourth pass against the same Cycles holds in both Spark modes."""

import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import trimesh
from a4_v45_color_audit import metrics
from spz_v2 import decode_for_evaluation

b = Path(sys.argv[1])
u = b / "fourth"
rev = b / "review"
read = lambda p: json.loads(p.read_bytes())
l = read(u / "ranking.json")["winner"]
d = u / l
h = b / "house4"
v = d / "rtx"
xyz, _, _, a, _ = decode_for_evaluation(d / "scene.spz")
lo, hi = trimesh.load_scene(b / "neutral/scene.glb", process=False).bounds
bounds = {
    "n": len(xyz),
    "outside": int(((xyz < lo - 0.05) | (xyz > hi + 0.05)).any(1).sum()),
    "min": xyz.min(0).tolist(),
    "max": xyz.max(0).tolist(),
    "package_bytes": sum(p.stat().st_size for p in (d / "draft").iterdir()),
}
(d / "bounds.json").write_text(json.dumps(bounds, indent=2))
print(bounds, flush=True)
rows = []
opts = []


def fit(x):
    return cv2.resize(x, (1280, 720), interpolation=cv2.INTER_AREA)


for i, c in enumerate(read(d / "cameras.json")[:42]):
    k = c["room"]
    x = read(d / "dual_layer_manifest.json")["held_out_metrics"][i]
    gt = cv2.imread(str(h / f"full{i:03}.png"))
    img = cv2.imread(str(v / (("route-" if i >= 13 else "") + "off-" + k + ".png")))
    on = cv2.imread(str(v / (("route-" if i >= 13 else "") + "on-" + k + ".png")))
    assert img.shape == gt.shape == on.shape
    metric = metrics(gt[:, :, ::-1].astype(float), on[:, :, ::-1].astype(float))
    opts.append(
        [i, k, x["psnr_db"], metric["psnr_db"], metric["ssim"], metric["mean_deltaE76"]]
    )

    q = metrics(gt[:, :, ::-1].astype(float), img[:, :, ::-1].astype(float))
    raw = x["psnr_db"]
    ps = q["psnr_db"]
    p = x["alpha"]["p01"]
    e = x["empty_pixel_ratio"]
    reasons = ",".join(
        n
        for n, z in [
            ("decoded", raw < 30),
            ("viewer", ps < 28),
            ("alpha", p < 0.9),
            ("empty", e > 0.02),
        ]
        if z
    )
    rows.append(
        [i, k, raw, ps, p, e, q["ssim"], q["mean_deltaE76"], not reasons, reasons]
    )
    if i < 11:
        prev = cv2.imread(str(rev / f"walk-{k}.jpg"))
        assert prev.shape == (720, 3840, 3)
        result = np.hstack([prev[:, :1280], fit(gt), fit(on)])
    else:
        prev = cv2.imread(
            str(
                b / "long/F/rtx" / (("route-" if i >= 13 else "") + "off-" + k + ".png")
            )
        )
        result = np.hstack([prev, img, gt])
    assert cv2.imwrite(str(rev / f"fourth-{l}-{k}.jpg"), result, [1, 96])
    assert cv2.imwrite(
        str(rev / f"fourth-options-{l}-{k}.jpg"),
        np.hstack([fit(img), fit(on), fit(gt)]),
        [1, 96],
    )
    print(i, k, round(ps, 2), reasons, flush=True)
with (u / "viewer.csv").open("w", newline="") as fp:
    w = csv.writer(fp)
    w.writerow(
        [
            "index",
            "room",
            "decoded",
            "viewer",
            "alpha_p01",
            "empty",
            "ssim",
            "deltaE76",
            "joint",
            "fail",
        ]
    )
    w.writerows(rows)
print(
    "viewer",
    sum(z[3] >= 28 for z in rows),
    sum(z[8] for z in rows),
    min((z[3], z[1]) for z in rows),
    np.mean([z[3] for z in rows]),
)
with (u / "options.csv").open("w", newline="") as fp:
    w = csv.writer(fp)
    w.writerow(["index", "room", "decoded", "viewer", "ssim", "deltaE76"])
    w.writerows(opts)
