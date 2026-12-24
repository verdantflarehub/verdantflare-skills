"""Run with world-3dgs on PYTHONPATH and cached LPIPS weights."""

import json
import sys
from pathlib import Path

import cv2
import lpips
import numpy as np
import torch
import trimesh
from a4_v45_color_audit import metrics
from spz_v2 import decode_for_evaluation

d = Path(sys.argv[1])
label = sys.argv[2] if len(sys.argv) > 2 else "indoor-test"
neutral = label != "indoor-test"
if neutral and not (
    label.startswith("n") and label[1:].isdigit() and int(label[1:]) > 0
):
    raise ValueError("Expected a numbered neutral pilot")
t = d / label
source = t if neutral else d / "hd"
rig = d / ("neutral" if neutral else "hd")
prefix = label if neutral else "indoor"
x, _, _, alpha, _ = decode_for_evaluation(t / "scene.spz")
a, b = trimesh.load_scene(rig / "scene.glb", process=False).bounds
bounds = {
    "points": len(x),
    "min": x.min(0).tolist(),
    "max": x.max(0).tolist(),
    "glb": [a.tolist(), b.tolist()],
    "outside_5cm": int(((x < a - 0.05) | (x > b + 0.05)).any(1).sum()),
    "alpha_min": float(alpha.min()),
}
print(bounds)
(t / "bounds.json").write_text(json.dumps(bounds, indent=2))
torch.set_num_threads(4)
net = lpips.LPIPS(net="alex", version="0.1", verbose=False).cpu().eval()


def tensor(x):
    return torch.from_numpy(x.astype(np.float32)).permute(2, 0, 1)[None] / 127.5 - 1


table = {}
for j in range(3):
    imgs = [
        cv2.imread(str(p))[:, :, ::-1].astype(float)
        for p in (
            source / f"hd{j:02}.png",
            t / f"held-{j}.png",
            *(
                [t / f"viewer-{j}-original.png", t / f"viewer-{j}-matched.png"]
                if neutral
                else [d / f"review/indoor-test-{j}-realistic.jpg"]
            ),
        )
    ]
    row = {}
    for name, i, k in [
        ("offline", 0, 1),
        ("viewer", 0, 2),
        ("delta", 1, 2),
        *([("matched", 0, 3), ("matched_delta", 1, 3)] if neutral else []),
    ]:
        u, v = imgs[i], imgs[k]
        score = metrics(u, v)
        with torch.no_grad():
            score["lpips"] = net(tensor(u), tensor(v)).item()
        row[name] = score
    table[j] = row
    for name, x0, y, w, h in [("full", 0, 0, 1280, 720)] + (
        [
            ("floor", 444, 403, 340, 285),
            ("socket", 1080, 490, 200, 202),
            ("vent", 851, 54, 182, 134),
            ("fridge", 405, 109, 252, 252),
        ]
        if j == 0
        else []
    ):
        strip = np.hstack([im[y : y + h, x0 : x0 + w, ::-1] for im in imgs]).astype(
            "uint8"
        )
        assert cv2.imwrite(
            str(d / f"review/{prefix}-{j}-{name}.jpg"),
            strip,
            [cv2.IMWRITE_JPEG_QUALITY, 100],
        )
(t / "scores.json").write_text(json.dumps(table, indent=2))
