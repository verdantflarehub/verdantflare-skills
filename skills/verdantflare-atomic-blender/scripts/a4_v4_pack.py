"""Register metric colour maps, pack a Studio batch. Args: v4 root, v3 CC0 library, payload folder, preview or final."""

import base64
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import cv2
import numpy as np

root, lib, out = map(Path, sys.argv[1:4])
mode = sys.argv[4]
assert mode in ["preview", "final"]
out.mkdir(parents=True, exist_ok=True)
palette = json.loads((root / "palette.json").read_bytes())
meta = {}
for name, asset, scale, strength in [
    ("wood", "laminate_floor", [3.9, 3.9], 0.94),
    ("carpet", "dirty_carpet", [0.84, 0.84], 0.47),
    ("stone", "marble_01", [1.3, 1.3], 0.09),
    ("darkstone", "marble_01", [1.3, 1.3], 0.15),
    ("tile", "marble_01", [1.2, 0.6], 0.95),
    ("floor_tile", "marble_01", [1.2, 0.6], 0.37),
]:
    f = lib / asset / "Diffuse.jpg"
    manifest = json.loads((f.parent / "asset_manifest.json").read_bytes())
    assert hashlib.sha256(f.read_bytes()).hexdigest() == next(
        v["sha256"] for v in manifest["files"] if v["file"] == f.name
    )
    x = cv2.imread(str(f))
    if asset == "marble_01":
        x = x[23:160, 63:381]
        x = cv2.resize(x, (384, 192), interpolation=cv2.INTER_CUBIC)
        x = np.hstack([x, x[:, ::-1]])
        x = np.vstack([x, x[::-1]])
    elif name == "wood":
        x = cv2.rotate(x, cv2.ROTATE_90_CLOCKWISE)
    v = x.astype("f") / 255
    v = np.where(v < 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    contrast = np.mean(v / np.median(v, axis=(0, 1)), axis=2)
    c = np.array(palette[name][::-1]) / 255
    value = ((c + 0.055) / 1.055) ** 2.4 * (
        1 + strength * (contrast.clip(0.42, 1.65) - 1)
    )[:, :, None]
    if name.endswith("tile"):
        value[::192] *= 0.48
        value[:, ::384] *= 0.48
    image = np.uint8(np.clip((1.055 * value ** (1 / 2.4) - 0.055) * 255 + 0.5, 0, 255))
    cv2.imwrite(str(root / (name + ".jpg")), image, [1, 96])
    meta[name] = {
        "asset": asset,
        "repeat_m": scale,
        "license": manifest["license"],
        "url": manifest["url"],
        "sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
    }
(root / "materials.json").write_text(json.dumps(meta, indent=2))
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
    for f in [
        "parts.json",
        "palette.json",
        "materials.json",
        "micro.png",
        "stove.png",
    ] + [n + ".jpg" for n in meta]:
        z.writestr(
            zipfile.ZipInfo(f),
            (root / f).read_bytes(),
            compress_type=zipfile.ZIP_DEFLATED,
        )
chunks = []
for j in range(0, len(buf.getvalue()), 735000):
    data = buf.getvalue()[j : j + 735000]
    key = f"a4v4_part{len(chunks):02d}"
    chunks.append((key, hashlib.sha256(data).hexdigest()))
    (out / (key + ".py")).write_text(
        "import pathlib,base64\npathlib.Path("
        + repr(key)
        + ").write_bytes(base64.b64decode("
        + repr(base64.b64encode(data))
        + "))\n"
    )
script = Path(__file__).with_name("a4_v4_install.py").read_text(encoding="utf8")
(out / "a4v4_install.py").write_bytes(
    script.replace("PARTS = []", "PARTS = " + repr(chunks))
    .replace('MODE = "preview"', "MODE = " + repr(mode))
    .encode()
)
print(mode, len(chunks), len(buf.getvalue()))
