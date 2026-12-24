"""Check a known Route B SH0-only pilot against its original Viewer images."""

import gzip
import hashlib
import json
import struct
import sys
from pathlib import Path

import cv2
import numpy as np


def metrics(a, b):
    def smooth(x):
        return cv2.GaussianBlur(x, (11, 11), 1.5)[5:-5, 5:-5]

    x, y = smooth(a), smooth(b)
    cov = smooth(a * b) - x * y
    var = smooth(a * a + b * b) - x * x - y * y
    ssim = (
        (2 * x * y + 2.55**2)
        * (2 * cov + 7.65**2)
        / ((x * x + y * y + 2.55**2) * (var + 7.65**2))
    ).mean()

    def lab(x):
        return cv2.cvtColor(x.astype(np.float32) / 255, cv2.COLOR_RGB2Lab)

    return {
        "mean_deltaE76": float(np.linalg.norm(lab(a) - lab(b), axis=2).mean()),
        "rgb_mae": np.abs(a - b).mean(),
        "ssim": ssim,
        "psnr_db": 10 * np.log10(255**2 / np.mean((a - b) ** 2)),
    }


def audit(root):
    folder = root / "color-audit"
    folder.mkdir(exist_ok=True)
    data = (root / "pilot/scene.spz").read_bytes()
    if (
        hashlib.sha256(data).hexdigest()
        != "3ff626c6da9646661659d389945cdd9b59caa45bcd2abfce3e7f17856554165c"
    ):
        raise ValueError("Only the confirmed legacy pilot may be re-encoded")
    raw = bytearray(gzip.decompress(data))
    n = struct.unpack_from("<I", raw, 8)[0]
    assert len(raw) == 16 + 19 * n and raw[12] == 0
    rgb = np.frombuffer(raw, dtype=np.uint8, count=3 * n, offset=16 + 10 * n)
    rgb[:] = np.rint(
        (rgb.astype(float) - 127.5) * 0.15 / 0.28209479177387814 + 127.5
    ).astype(np.uint8)
    dst = folder / "dc-test.spz"
    if dst.exists():
        assert gzip.decompress(dst.read_bytes()) == raw
    else:
        dst.write_bytes(gzip.compress(raw, mtime=0))
    results = {}
    for j in (11, 12, 13):
        ref = cv2.imread(str(root / f"pilot/living{j}.png"))[:, :, ::-1].astype(float)
        results[j] = {}
        for mode in ("original", "test"):
            path = root / f"review/dc-{mode}-{j}-realistic.jpg"
            if not path.is_file():
                print("Capture both Viewer versions before measuring")
                return
            img = cv2.imread(str(path))
            assert img.shape == (720, 1280, 3)
            img = cv2.resize(
                img.astype(float), (640, 360), interpolation=cv2.INTER_AREA
            )
            results[j][mode] = metrics(ref, img[:, :, ::-1])
    (folder / "scores.json").write_text(json.dumps(results, indent=2))
    print(results)


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
