"""A4.1 calibration and deterministic colour atlas assembly. Args: cache, CC0 root, result, payload, mode."""

import base64
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import cv2
import numpy as np

cache, lib, out, payload = map(Path, sys.argv[1:5])
mode = sys.argv[5]
assert mode in ("preview", "final")
payload.mkdir(exist_ok=True, parents=True)


def linear(v):
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def rgb(a):
    return np.uint8(
        np.clip((1.055 * np.maximum(0, a) ** (1 / 2.4) - 0.055) * 255 + 0.5, 0, 255)
    )


def patch(im, r):
    x, y, w, h = r
    x, y, X, Y = [round(v * 3.2) for v in [x, y, x + w, y + h]]
    return np.median(linear(im[y:Y, x:X].reshape(-1, 3) / 255), axis=0)


regions = [
    (228, 72, 153, 56, 31),
    (232, 84, 182, 48, 25),
    (240, 91, 175, 69, 34),
    (250, 57, 191, 43, 26),
    (405, 100, 193, 32, 21),
    (412, 143, 195, 32, 20),
    (421, 145, 187, 37, 24),
    (634, 245, 181, 55, 26),
    (637, 236, 180, 60, 32),
    (640, 225, 199, 49, 19),
]
samples = []
for i, *r in regions:
    im = cv2.imread(str(cache / f"021_{i}.png"))[:, :, ::-1]
    a = patch(im, r)
    samples.append(
        {"frame": i, "rect400": r, "linear": a.tolist(), "rgb": rgb(a).tolist()}
    )
# Bound exposure variation without pulling the finish toward blue window light.
raw = np.median([a["linear"] for a in samples], axis=0)
target = rgb(raw * 1.13).astype(float)
wood = np.round(0.79 * target + 0.21 * target.mean()).astype(int).tolist()
print("floor", rgb(raw), wood)


def read(k):
    p = lib / k
    m = json.loads((p / "asset_manifest.json").read_bytes())
    data = (p / "Diffuse.jpg").read_bytes()
    assert hashlib.sha256(data).hexdigest() == next(
        f["sha256"] for f in m["files"] if f["file"] == "Diffuse.jpg"
    )
    return cv2.imread(str(p / "Diffuse.jpg")).mean(2).astype("f")


rng = np.random.default_rng(41)
planks = read("oak_veneer_01")
marble = read("marble_rock_02")
marble = cv2.warpAffine(
    marble, cv2.getRotationMatrix2D((512, 512), -28, 2.4), (1024, 1024)
)
marble = cv2.GaussianBlur(marble, (11, 11), 3)


def texture(source, base, count, w, h, stone=False):
    rows = []
    for j in range(count):
        row = []
        for _ in range(2):
            x = rng.integers(0, 600)
            a = source[:, x : x + 310] if not stone else source[x : x + 400, :]
            if not stone:
                a = a.T
            if stone and j % 2:
                a = a[::-1, ::-1]
            a = cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA)
            a = a / np.median(a)
            a = 1 + np.clip((a - 1) * (0.54 if stone else 0.83), -0.35, 0.24)
            a *= rng.uniform(0.968, 1.032) if stone else rng.uniform(0.90, 1.095)
            a[:2] *= 0.69 if stone else 0.64
            a[:, :2] *= 0.69 if stone else 0.74
            row.append(a)
        rows.append(
            np.roll(
                np.hstack(row),
                int(j * w * 0.25 if stone else rng.uniform(0, w)),
                axis=1,
            )
        )
    a = np.vstack(rows)
    if not stone:
        a = np.rot90(a)
    return np.uint8(np.clip(a[:, :, None] * np.array(base[::-1]), 0, 255))


for name, im in [
    ("wood", texture(planks, wood, 12, 1300, 130)),
    ("tile", texture(marble, [203, 195, 188], 8, 512, 256, True)),
    ("floor_tile", texture(marble, [195, 186, 178], 8, 512, 256, True)),
]:
    assert cv2.imwrite(str(out / (name + ".jpg")), im, [1, 93])
meta = json.loads((cache / "views.json").read_bytes())
cfg = {
    "wood": wood,
    "samples": samples,
    "repeat": {"wood": [2.16, 3.60], "tile": [1.20, 2.4], "floor_tile": [1.20, 2.4]},
    "extra": {k: meta[k] for k in ["021_130", "021_637", "wet021_1866"]},
}
(out / "calibration.json").write_text(json.dumps(cfg, indent=2))
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    for n in ["calibration.json", "wood.jpg", "tile.jpg", "floor_tile.jpg"]:
        z.writestr(
            zipfile.ZipInfo(n),
            (out / n).read_bytes(),
            compress_type=zipfile.ZIP_DEFLATED,
        )
parts = []
for offset in range(0, len(buf.getvalue()), 735000):
    data = buf.getvalue()[offset : offset + 735000]
    k = f"a41_part{len(parts):02d}"
    parts.append((k, hashlib.sha256(data).hexdigest()))
    (payload / (k + ".py")).write_text(
        "import base64,pathlib\npathlib.Path("
        + repr(k)
        + ").write_bytes(base64.b64decode("
        + repr(base64.b64encode(data))
        + "))\n"
    )
code = Path(__file__).with_name("a4_v41_install.py").read_text(encoding="utf8")
(payload / "a41_install.py").write_bytes(
    code.replace("PARTS = []", "PARTS = " + repr(parts))
    .replace('MODE = "preview"', "MODE = " + repr(mode))
    .encode()
)
print(len(parts))
