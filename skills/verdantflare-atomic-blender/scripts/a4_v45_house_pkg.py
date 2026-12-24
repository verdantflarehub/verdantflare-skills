"""Assemble an unpublished local A4 dual-layer draft."""

import hashlib
import json
import shutil
import sys
from pathlib import Path

root = Path(sys.argv[1])
third = len(sys.argv) > 2 and sys.argv[2] == "house4"
d = root / ("house4" if third else "house")
pkg = d / "draft"
pkg.mkdir(exist_ok=True, parents=True)

src = root.parent / "v4.4/draft/set.json"
m = json.loads(src.read_bytes())
m.update(package_id="a4-neutral-review", title="A4 neutral draft")
eye = json.loads((root / "neutral/eye.json").read_bytes())
if third:
    m["package_id"] = "a4-neutral-third-failed"
    m["title"] = "A4 pass 3 diagnostic - quality gate failed"
    for shot in json.loads((d / "cameras.json").read_bytes())[11:13]:
        x, z, h, a, b, y = shot["pose"]
        eye[shot["room"]] = {"position_m": [x, h, z], "target_m": [a, y, b]}
m["cameras"] = [
    {
        "id": k,
        "label": k,
        "position": u["position_m"],
        "target": u["target_m"],
        "up": [0, 1, 0],
        "focal_length_mm": 18,
        "sensor_width_mm": 36,
        "sensor_height_mm": 20.25,
        "sensor_fit": "HORIZONTAL",
        "aspect_ratio": 16 / 9,
        "fov_y_deg": 58.715507,
        "clip_near_m": 0.05,
        "clip_far_m": 200,
    }
    for k, u in eye.items()
]
m["default_camera_id"] = "living"
m["lighting_presets"] = [
    {
        "id": "neutral",
        "label": "Neutral",
        "ambient_intensity": 1,
        "key_light_intensity": 1,
        "exposure_ev": 0,
    }
]
m["files"] = [
    *m["files"],
    {"path": "poster.png", "role": "poster", "mime": "image/png"},
    {"path": "scene.spz", "role": "splat", "mime": "model/spz"},
]
for f in m["files"]:
    n = f["path"]
    p = root / "neutral" / n
    if n == "poster.png":
        p = d / ("full001.png" if third else "house001.png")
    if n == "scene.spz":
        p = d / n
        f["render_options"] = {
            "preBlurAmount": 0.3,
            "blurAmount": 0,
            "sortRadial": False,
            "maxStdDev": 3.33,
            "minAlpha": 1 / 255,
        }
    assert p.exists()
    shutil.copyfile(p, pkg / n)
    f.update(size=p.stat().st_size, sha256=hashlib.sha256(p.read_bytes()).hexdigest())
path = pkg / "set.json"
path.write_bytes(json.dumps(m, indent=2).encode())
print(sum(f["size"] for f in m["files"]) + path.stat().st_size)
