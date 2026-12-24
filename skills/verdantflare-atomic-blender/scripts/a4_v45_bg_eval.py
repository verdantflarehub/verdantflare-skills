import json
import sys
from pathlib import Path

import cv2
import numpy as np

root = Path(sys.argv[1])
d = root / "background"


def read(p):
    return cv2.imread(str(p))


def ps(a, b):
    return round(float(cv2.PSNR(a, b)), 3)


results = {}
for i in range(3):
    a, b, c, e, w = [
        read(d / f"{k}-{i}-{m}.png")
        for k, m in [
            ("cpu", "black"),
            ("cpu", "original"),
            ("viewer", "black"),
            ("viewer", "original"),
            ("viewer", "white"),
        ]
    ]
    h = read(root / f"indoor-test/held-{i}.png")
    g = read(root / f"hd/hd{i:02}.png")
    t = np.load(d / f"trans-{i}.npy")
    native = d.parent / "opaque" / f"reference-{i}.png"
    stats = {
        "held_cpu": ps(h, a),
        "held_cycles": ps(h, g),
        "black_match": ps(h, c),
        "light_match": ps(b, e),
        "black_cycles": ps(c, g),
        "light_cycles": ps(e, g),
        "cpu_light_cycles": ps(b, g),
        "alpha": np.quantile(1 - t, [0, 0.001, 0.01, 0.05, 0.5]).tolist(),
        "delta_corr": float(
            np.corrcoef((b * 1.0 - a).ravel(), (e * 1.0 - c).ravel())[0, 1]
        ),
        "white_black_corr": float(
            np.corrcoef(t.ravel(), (w * 1.0 - c).mean(2).ravel())[0, 1]
        ),
    }
    if native.exists():
        ref = read(native)
        stats.update(
            native_cpu=ps(ref, b),
            native_viewer=ps(ref, e),
            native_cycles=ps(ref, g),
            native_corr=float(
                np.corrcoef((ref * 1.0 - h).ravel(), (e * 1.0 - c).ravel())[0, 1]
            ),
        )
        b = ref
    print(i, stats)
    results[i] = stats
    for name, x, y, width, height in [("full", 0, 0, 1280, 720)] + (
        [
            ("floor", 444, 403, 340, 285),
            ("socket", 1080, 490, 200, 202),
            ("vent", 851, 54, 182, 134),
        ]
        if i == 0
        else []
    ):

        def roi(v, x=x, y=y, width=width, height=height):
            return v[y : y + height, x : x + width]

        im = np.vstack([np.hstack([roi(v) for v in row]) for row in [[h, c], [b, e]]])
        assert cv2.imwrite(
            str(root / f"review/background-{i}-{name}.jpg"),
            im,
            [cv2.IMWRITE_JPEG_QUALITY, 99],
        )
(d / "metrics.json").write_text(json.dumps(results, indent=2))
