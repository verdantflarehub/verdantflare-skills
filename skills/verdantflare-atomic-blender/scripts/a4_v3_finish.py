"""Suppress photographed light bands on joinery. Input: structure GLB, fresh hybrid bake, destination."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
from a4_project import geometry

glb, src, out = map(Path, sys.argv[1:])
out.mkdir(exist_ok=False, parents=True)
_, patches, sizes, _ = geometry(glb)
report = json.loads((src / "coverage.json").read_bytes())
assert len(report["patches"]) == len(patches)
doors = {142, 143, 144, 146, 147, 148}
insets = {138, 156, 192, 160, 196}
china = {178, 179, 214, 215}
for item in src.glob("*.jpg"):
    name = item.stem
    selected = [
        p for p in patches if p[0] == name and int(p[1][:3]) in doors | insets | china
    ]
    if not selected:
        (out / item.name).write_bytes(item.read_bytes())
        continue
    sheet = cv2.imread(str(item))
    for _, node, _, _, _, _, (x, y), w, h, coeff, _, normal in selected:
        i = int(node[:3])
        a = sheet[y : y + h, x : x + w].astype("f")
        lum = a.mean(2)
        if i in doors:
            # Use a common palette estimated from all six front surfaces.
            if "palette" not in locals():
                values = np.concatenate(
                    [
                        sheet[b : b + H, d : d + W].reshape(-1, 3)
                        for _, obj, _, _, _, _, (d, b), W, H, _, _, N in selected
                        if int(obj[:3]) in doors and N[0] > 0.9
                    ]
                )
                palette = np.median(values, axis=0)
            relief = i in (143, 144, 147, 148)
            base = palette + (4 if relief else -4)
            # Retain dark latch and groove observations, suppress broad warm/cool reflections.
            residual = lum - cv2.GaussianBlur(lum, (0, 0), 6)
            v = (
                np.clip(residual, -40, 16) * 0.62
                + np.clip(lum - np.median(lum), -16, 16) * 0.3
            )
            v += np.minimum(0, lum - 80) * 0.55
            if abs(normal[0]) < 0.9:
                v = v * 0.12 - 21
            a = base + v[:, :, None]
        elif i in china:
            tone = np.median(a.reshape(-1, 3), axis=0)
            a = tone + np.clip(a - tone, -35, 35) * 0.52
        elif abs(normal[0]) > 0.9:
            Y, Z = np.indices((h, w))
            xyz = (
                coeff[2]
                + (Z + 0.5)[:, :, None] * coeff[0]
                + (Y + 0.5)[:, :, None] * coeff[1]
            )
            d, z = -xyz[:, :, 1], xyz[:, :, 2]
            if i == 138:
                mask = (
                    (d > 5.72)
                    & (d < 6.37)
                    & (z > 0.86)
                    & (z < 1.48)
                    & (xyz[:, :, 0] > 4.04)
                )
            elif i in (160, 196):
                mask = (d > 4.65) & (d < 4.78) & (z > 1.10) & (z < 1.42)
            else:
                mask = ((abs(d - 5.23) < 0.065) | (abs(d - 6.43) < 0.065)) & (
                    z > 0.40
                ) & (z < 0.68) | (d > 5.68) & (d < 5.97) & (
                    np.min(abs(z[:, :, None] - [0.40, 0.60, 0.79]), axis=2) < 0.042
                )
            if not mask.any() or mask.all():
                continue
            weight = np.minimum(
                1, cv2.distanceTransform(mask.astype("uint8"), cv2.DIST_L2, 3) / 9
            )
            base = np.median(a[~mask], axis=0)
            high = lum - cv2.GaussianBlur(lum, (0, 0), 4)
            detail = high.clip(-70, 35) + 0.18 * (lum - np.median(lum[mask]))
            a[mask] = base + (weight * detail)[mask, None]
        else:
            continue
        sheet[y - 3 : y + h + 3, x - 3 : x + w + 3] = cv2.copyMakeBorder(
            a.clip(0, 255).astype("uint8"), 3, 3, 3, 3, cv2.BORDER_REPLICATE
        )
    assert cv2.imwrite(str(out / item.name), sheet, [1, 95])
report["finish"] = (
    "joinery median palette, local detail feather and WC reflection suppression"
)
(out / "coverage.json").write_text(json.dumps(report))
