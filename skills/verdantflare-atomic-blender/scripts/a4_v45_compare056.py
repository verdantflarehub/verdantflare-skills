"""Compare registered A4 camera outputs with reference and earlier stages.

Arguments: v4.5 capture-directory new-output ffmpeg-executable
"""
import csv
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

from a4_v45_compare055 import LENS, metrics, save, verify

FILTER = LENS.replace("0.14", "0.09").replace("PI/16", "PI/25").replace("c0s=3", "c0s=2")
LABELS = ("Reference", "051", "055", "056", "Lens", "Off", "Off Lens")
# Coordinates are UE pixels in the corresponding 1920 x 1080 output.
DETAIL = {
    "tap": ("780", 636, 322, 350, 366),
    "lamps": ("780", 425, 0, 642, 269),
    "glass": ("780", 1100, 0, 666, 182),
    "steel": ("780", 1205, 106, 635, 745),
    "sink": ("780", 721, 477, 442, 195),
    "base": ("780", 627, 726, 654, 310),
    "floor": ("2380", 710, 607, 509, 358),
    "wall": ("3553", 955, 214, 678, 721),
    "entry": ("3180", 821, 128, 623, 536),
    "fridge": ("3180", 912, 362, 185, 189),
}


def read(path):
    img = cv2.imread(str(path))
    if img is None or img.shape != (1080, 1920, 3):
        raise ValueError(path)
    return img


def compare(root, capture, output, ffmpeg):
    prior = root / "real055"
    output.mkdir(parents=True, exist_ok=False)
    for sub in ("lens", "off-lens", "detail"):
        (output / sub).mkdir()
    grid, ab, stats, details = [], [], [], {}
    for k, pose in json.loads((prior / "poses.json").read_bytes()).items():
        name = k + ".png"
        sources = [prior / "0/take3", prior / "3b/take", capture, capture / "off"]
        for path in sources:
            verify(path / (k + ".json"), pose, "off" if path == capture / "off" else "on")
        for path, dest in zip(sources[2:], ("lens", "off-lens")):
            subprocess.run([ffmpeg, "-nostdin", "-loglevel", "error", "-n", "-i", str(path / name),
                            "-filter_complex", FILTER, "-map", "[out]", "-frames:v", "1", "-update", "1",
                            str(output / dest / name)], check=True)
        images = [read(prior / ("ref" + name)), *(read(src / name) for src in sources[:3]),
                  read(output / "lens" / name), read(sources[3] / name), read(output / "off-lens" / name)]
        tiles = []
        for label, img in zip(LABELS, images, strict=True):
            stats.append([k, label, *metrics(img)])
            thumb = np.full((396, 640, 3), 26, np.uint8)
            thumb[36:] = cv2.resize(img, (640, 360), interpolation=cv2.INTER_AREA)
            cv2.putText(thumb, f"{k}   {label}", (12, 25), 0, .63, (240, 240, 240), 1, cv2.LINE_AA)
            tiles.append(thumb)
        grid.append(np.hstack(tiles[:4]))
        ab.append(np.hstack([tiles[3], tiles[5]]))
        save(output / ("pair" + name), np.hstack([images[0], images[3]]))
        for key, (frame, x, y, w, h) in DETAIL.items():
            if frame != k:
                continue
            crops = [images[i][y:y+h, x:x+w] for i in (2, 3, 5)]
            save(output / "detail" / (key + ".png"), np.hstack(crops))
            details[key] = []
            for crop in crops:
                a = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
                details[key].append(dict(rgb=crop.mean((0, 1))[::-1].tolist(),
                                         p=np.percentile(a, [5, 50, 95]).tolist(),
                                         residual=float((a-cv2.GaussianBlur(a, (0, 0), 1.3)).std())))
    for room, frame in (("bedA", 5160), ("bathA", 5700), ("bathB", 4200)):
        ref = read(root / "wall051/refs" / f"{frame}.jpg")
        save(output / f"{room}.png", np.hstack([ref, read(capture / f"{room}.png")]))
    save(output / "steps.jpg", np.vstack(grid))
    save(output / "dlss.jpg", np.vstack(ab))
    (output / "details.json").write_text(json.dumps(details, indent=2))
    with (output / "stats.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow("frame step Y01 Y05 Y50 Y95 Y99 darkPct RBmin RB05 RB95 RBmax meanSat Ygt250Pct".split())
        writer.writerows(stats)


if __name__ == "__main__":
    compare(*map(Path, sys.argv[1:4]), sys.argv[4])
