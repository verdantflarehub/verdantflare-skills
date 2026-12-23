"""A4.2 calibration and deterministic colour atlas assembly. Args: cache, v4.1 root, result, payload, mode, managed CC0 root."""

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


samples = {}
for key, rects in {
    "021_227": [(66, 193, 54, 22), (227, 196, 50, 20)],
    "021_637": [(222, 191, 61, 23), (292, 197, 52, 18)],
    "wet021_1890": [(75, 82, 35, 39), (144, 198, 35, 18)],
    "wet021_1866": [(76, 69, 34, 35), (141, 198, 39, 18)],
}.items():
    im = cv2.resize(cv2.imread(str(cache / (key + ".png"))), (400, 225))[:, :, ::-1]
    samples[key] = [
        {
            "box400": [x, y, w, h],
            "rgb": np.median(im[y : y + h, x : x + w], axis=(0, 1)).tolist(),
        }
        for x, y, w, h in rects
    ]
print(samples)


def avg(keys, n):
    return np.median([samples[k][j]["rgb"] for k in keys for j in n], axis=0)


wood = avg(["021_227", "021_637"], [0, 1])
wood = np.clip(
    np.round(wood * 0.25 + np.array([95, 74, 62]) * 0.75), [94, 72, 60], [99, 77, 64]
)
tones = {"wood": wood.tolist()}
for k, j in [("tile", 0), ("floor_tile", 1)]:
    t = avg(["wet021_1890", "wet021_1866"], [j])
    tones[k] = np.round(
        np.array([200, 197, 194] if not j else [192, 189, 186]) + 0.15 * (t - t.mean())
    ).tolist()
    im = cv2.imread(str(Path(sys.argv[6]) / "marble_rock_02" / "Diffuse.jpg"), 0)
    im = cv2.warpAffine(
        im, cv2.getRotationMatrix2D((512, 512), -26, 1.75), (1024, 1024)
    )
    rows = []
    rng = np.random.default_rng(42 + j)
    for r in range(12):
        row = []
        for col in range(6):
            a, b = (
                rng.integers(0, im.shape[0] - 384),
                rng.integers(0, im.shape[1] - 640),
            )
            patch = cv2.resize(im[a : a + 384, b : b + 640], (384, 192)).astype(float)
            if col % 2:
                patch = patch[::-1, ::-1]
            patch = cv2.GaussianBlur(patch, (9, 9), 2.1)
            patch = 1 + np.clip(0.38 * (patch / np.median(patch) - 1), -0.11, 0.08)
            patch *= rng.uniform(0.982, 1.018)
            patch[:2] *= 0.84
            patch[:, :2] *= 0.84
            row.append(patch)
        rows.append(np.roll(np.hstack(row), r * 96, axis=1))
    cv2.imwrite(
        str(out / (k + ".jpg")),
        np.uint8(np.vstack(rows)[:, :, None] * np.array(tones[k][::-1])),
        [1, 94],
    )
im = cv2.imread(str(lib / "wood.jpg")).astype(float)
cv2.imwrite(
    str(out / "wood.jpg"),
    np.uint8(np.clip(im * wood[::-1] / [61, 72, 103], 0, 255)),
    [1, 94],
)
cfg = {
    "zones": json.loads((out / "zones.json").read_bytes()),
    "tones": tones,
    "samples": samples,
    "repeat": {"wood": [2.16, 3.60], "tile": [3.6, 3.6], "floor_tile": [3.6, 3.6]},
}
print(tones)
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
    k = f"a42_part{len(parts):02d}"
    parts.append((k, hashlib.sha256(data).hexdigest()))
    (payload / (k + ".py")).write_text(
        "import base64,pathlib\npathlib.Path("
        + repr(k)
        + ").write_bytes(base64.b64decode("
        + repr(base64.b64encode(data))
        + "))\n"
    )
code = Path(__file__).with_name("a4_v42_install.py").read_text(encoding="utf8")
(payload / "a42_install.py").write_bytes(
    code.replace("PARTS = []", "PARTS = " + repr(parts))
    .replace('MODE = "preview"', "MODE = " + repr(mode))
    .encode()
)
print(len(parts))
