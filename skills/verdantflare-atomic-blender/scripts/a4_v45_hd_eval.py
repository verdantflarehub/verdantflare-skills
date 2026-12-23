"""Compare 720p Viewer captures to the native held-out Cycles PNGs, without grading."""

import gzip
import hashlib
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from a4_v45_color_audit import metrics


def verify(d):
    src = (d / "scene.spz").read_bytes()
    if (
        hashlib.sha256(src).hexdigest()
        != "6d6b45f46a6158dce72537825d0d94cbb7ae8d64db7167b74b793fc77cd71c17"
    ):
        raise ValueError("Only the confirmed SH0 legacy pilot is supported")
    data = bytearray(gzip.decompress(src))
    n = int.from_bytes(data[8:12], "little")
    assert data[12] == 0 and len(data) == 16 + 19 * n
    c = np.frombuffer(data, np.uint8, 3 * n, 16 + 10 * n)
    c[:] = np.rint(
        (c.astype(float) - 127.5) * 0.15 / 0.28209479177387814 + 127.5
    ).astype(np.uint8)
    dest = d / "dc-test.spz"
    if dest.exists():
        assert gzip.decompress(dest.read_bytes()) == data
    else:
        dest.write_bytes(gzip.compress(data, mtime=0))
    x = np.frombuffer(data, dtype=np.uint8, count=n * 9, offset=16).reshape(
        n, 3, 3
    ).astype(np.int32) @ np.array([1, 256, 65536])
    xyz = ((x + 8388608) % 16777216 - 8388608) / 2 ** data[13]
    import trimesh

    a, b = trimesh.load_scene(d / "scene.glb", process=False).bounds
    out = {
        "min": xyz.min(0).tolist(),
        "max": xyz.max(0).tolist(),
        "points": n,
        "outside": int(np.any((xyz < a) | (xyz > b), axis=1).sum()),
        "outside_5cm": int(np.any((xyz < a - 0.05) | (xyz > b + 0.05), axis=1).sum()),
    }
    (d / "bounds.json").write_text(json.dumps(out, indent=2))
    print(out)


def compare(d, perceptual):
    dest = d.parent / "review"
    if perceptual:
        import lpips
        import torch

        torch.set_num_threads(4)
        net = lpips.LPIPS(net="alex", version="0.1", verbose=False).cpu().eval()

        def tensor(x):
            return (
                torch.from_numpy(x.astype(np.float32)).permute(2, 0, 1)[None] / 127.5
                - 1
            )

    table = {}
    for j in range(3):
        a = cv2.imread(str(d / f"hd{j:02}.png"))[:, :, ::-1].astype(float)
        row = {}
        for mode, prefix in [("original", "hd-original"), ("corrected", "hd")]:
            b = cv2.imread(str(dest / f"{prefix}-{j}-realistic.jpg"))[
                :, :, ::-1
            ].astype(float)
            assert a.shape == b.shape == (720, 1280, 3)
            score = metrics(a, b)
            if perceptual:
                with torch.no_grad():
                    score["lpips_alex_v01"] = net(tensor(a), tensor(b)).item()
            row[mode] = score
        table[j] = row
        print(j, row)
    filename = "scores.json" if perceptual else "pixel-scores.json"
    (d / filename).write_text(json.dumps(table, indent=2))


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    verify(folder)
    if "--verify-only" not in sys.argv:
        compare(folder, "--lpips" in sys.argv)
