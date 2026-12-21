"""Render undistorted raw-camera comparisons. Arguments: survey result root, GLB, target indices JSON."""

import json
import sys
from pathlib import Path

import build_2b2 as b
import numpy as np
import trimesh
from composite_holdouts import overlay_gray
from PIL import Image

root = Path(sys.argv[1])
out = root / "inspection"
out.mkdir(exist_ok=True)
survey = root / "survey"
cams = json.loads((survey / "cams.json").read_bytes())
d = json.loads((survey / "fits.json").read_bytes())
d["kitchen"] = {"candidate": json.loads((survey / "kitchen.json").read_bytes())}
scene = trimesh.load_scene(Path(sys.argv[2]), process=False)
for node in sorted(scene.graph.nodes_geometry):
    T, key = scene.graph[node]
    b.pieces.append(("glb", node, scene.geometry[key].copy().apply_transform(T), None))
renderer = b.Renderer(False)
targets = json.loads(Path(sys.argv[3]).read_bytes())
for key, ids in targets.items():
    T = np.array(d[key]["candidate"])
    for i in ids:
        v = cams[str(i)]
        P = T @ v["pose"]
        axes = P[:3, :3] / np.linalg.norm(P[:3, 0])
        gt = Image.open(survey / f"{i}.jpg").convert("RGB")
        layers = renderer.image((1280, 720), P[:3, 3], axes, np.array(v["K"][:4]), True)
        overlay_gray(gt, *layers).save(out / f"{key}_{i:03d}.png")
    print(key, flush=True)
