"""Verify A4 still poses, apply a fixed FFmpeg lens pass, and compare images.

Usage: python a4_v45_compare055.py real055 new-output [ffmpeg]
Inputs are the four reference PNGs, poses.json and UE captures under real055.
"""
import csv
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np


LENS = (
    "[0:v]format=gbrp,split[base][hi];"
    "[hi]lutrgb=r='max(val-186,0)':g='max(val-186,0)':b='max(val-186,0)',gblur=sigma=12[glow];"
    "[base][glow]blend=all_expr='min(255,A+0.14*B)',format=yuv444p,vignette=angle=PI/16:eval=init,"
    "noise=c0s=3:c0_seed=55:c0f=u,format=rgb24[out]"
)
LABELS = ["Reference", "0 Base", "1 Light", "2 Reflection", "3 Surface", "4 Lens", "Off", "Off Lens"]


def metrics(img):
    b, g, r = img.astype(np.float32).transpose(2, 0, 1)
    y = .2126*r + .7152*g + .0722*b
    hi = np.maximum(np.maximum(r, g), b)
    sat = (hi - np.minimum(np.minimum(r, g), b)) / np.maximum(hi, 1)
    values = [*np.percentile(y, [1, 5, 50, 95, 99]), (y < 64).mean()*100,
              *np.percentile(r-b, [0, 5, 95, 100]), sat.mean(), (y > 250).mean()*100]
    return [round(float(x), 3) for x in values]


def verify(path, pose, mode):
    meta = json.loads(path.read_bytes())
    for key, value in pose.items():
        np.testing.assert_allclose(meta["camera"][key], value, atol=1e-6)
    e = meta["enhancer"]
    assert e["active_mode"] == mode and not e["fallback_active"]
    if mode == "on":
        assert e["preset"] == "honest_tench" and e["passes"] == e["intensity"] == 1
        assert e["local_tone"] == e["local_structure"] == 0


def save(path, img):
    options = [cv2.IMWRITE_JPEG_QUALITY, 97] if path.suffix == ".jpg" else []
    if not cv2.imwrite(str(path), img, options):
        raise OSError(path)


def compare(root, output, ffmpeg="ffmpeg"):
    output.mkdir(parents=True, exist_ok=False)
    (output / "4/off").mkdir(parents=True)
    inputs = [root / key for key in ("0/take3", "1b/take", "2b/take", "3b/take", "3b/take/off")]
    rows, grid, dlss = [], [], []
    for key, pose in json.loads((root / "poses.json").read_bytes()).items():
        for path in inputs:
            verify(path / f"{key}.json", pose, "off" if path == inputs[-1] else "on")
        name = f"{key}.png"
        for src, dst in zip(inputs[-2:], (output / "4", output / "4/off")):
            subprocess.run([ffmpeg, "-loglevel", "error", "-nostdin", "-n", "-i", str(src / name),
                            "-filter_complex", LENS, "-map", "[out]", "-frames:v", "1",
                            "-update", "1", str(dst / name)], check=True)
        files = [root / f"ref{name}", *(path / name for path in inputs[:-1]),
                 output / "4" / name, inputs[-1] / name, output / "4/off" / name]
        images, tiles = [], []
        for label, file in zip(LABELS, files, strict=True):
            img = cv2.imread(str(file))
            if img is None or img.shape != (1080, 1920, 3):
                raise ValueError(file)
            images.append(img)
            rows.append([key, label, *metrics(img)])
            tile = np.full((320, 512, 3), 23, np.uint8)
            tile[32:] = cv2.resize(img, (512, 288), interpolation=cv2.INTER_AREA)
            cv2.putText(tile, f"{key}   {label}", (10, 22), 0, .57, (238, 238, 238), 1, cv2.LINE_AA)
            tiles.append(tile)
        grid.append(np.hstack(tiles[:6]))
        dlss.append(np.hstack([tiles[4], tiles[6]]))
        save(output / f"pair{name}", np.hstack([images[0], images[5]]))
        save(output / f"dlss{name}", np.hstack([images[4], images[6]]))
    save(output / "dlss.jpg", np.vstack(dlss))
    save(output / "steps.jpg", np.vstack(grid))
    with (output / "stats.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow("frame step Y01 Y05 Y50 Y95 Y99 darkPct RBmin RB05 RB95 RBmax meanSat Ygt250Pct".split())
        writer.writerows(rows)


if __name__ == "__main__":
    compare(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:])
