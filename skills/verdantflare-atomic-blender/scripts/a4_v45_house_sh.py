"""Compare the original indoor SH2 model with a DC-only diagnostic copy."""

import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np

b = Path(sys.argv[1])
d = b / "fourth"
f = d / "F"
rev = b / "review"


def measure(a, z):
    x, y = [cv2.cvtColor(i.astype(np.float32) / 255, cv2.COLOR_BGR2Lab) for i in (a, z)]
    return [
        round(cv2.PSNR(a, z), 4),
        round(float(np.linalg.norm(x - y, axis=-1).mean()), 4),
        round(float(np.linalg.norm(x[:, :, 1:] - y[:, :, 1:], axis=-1).mean()), 4),
    ]


def save(name, items):
    assert cv2.imwrite(
        str(rev / name),
        np.hstack(
            [cv2.resize(x, (1280, 720), interpolation=cv2.INTER_AREA) for x in items]
        ),
        [1, 96],
    )


cams = json.loads((b / "house4/cameras.json").read_bytes())
rows = []
for i, c in enumerate(cams[:42]):
    k = c["room"]
    file = ("route-" if i >= 13 else "") + "off-" + k + ".png"
    gt = cv2.imread(str(b / "house4" / f"full{i:03}.png"))
    a = cv2.imread(str(b / "long/F/rtx" / file))
    z = cv2.imread(str(f / "dc" / file))
    rows.append([k, *measure(a, gt), *measure(z, gt)])
print(np.mean([r[1:] for r in rows], axis=0), flush=True)
for j in (162, 166, 378, 539):
    gt = (
        d / "aux000.png"
        if j == 166
        else b / "house4" / f"full{[c.get('index') for c in cams[:42]].index(j):03}.png"
    )
    if not gt.exists():
        raise FileNotFoundError(gt)
    gt = cv2.imread(str(gt))
    a, z = [cv2.imread(str(f / y / f"extra-{j}.png")) for y in ["base", "dc"]]
    rows.append(["options" + str(j), *measure(a, gt), *measure(z, gt)])
    print(rows[-1], flush=True)
    save(f"fourth-sh-{j}.jpg", [a, z, gt])
with (f / "sh.csv").open("w", newline="") as fp:
    w = csv.writer(fp)
    w.writerow(
        ["camera", "sh2_db", "sh2_deltaE76", "sh2_ab", "dc_db", "dc_deltaE76", "dc_ab"]
    )
    w.writerows(rows)
