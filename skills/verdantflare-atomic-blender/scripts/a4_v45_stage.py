"""Prepare six camera anchors, entry path and provisional UE point equivalents."""

import hashlib
import itertools
import json
import sys
from pathlib import Path

import numpy as np
from cook_runner import validate_stage_rig_for_cook
from scipy.spatial.transform import Rotation

d, views = map(Path, sys.argv[1:3])
out = Path(sys.argv[3]) if len(sys.argv) > 3 else d.parent / "v4.5" / "cal"
rig = json.loads((d / "draft/stage-rig.json").read_bytes())
rig["backdrop"]["scene_glb"]["sha256"] = hashlib.sha256(
    (out / "scene.glb").read_bytes()
).hexdigest()
if views.suffix == ".json" and views.name == "stage-rig.json":
    rig["cameras"] = json.loads(views.read_bytes())["cameras"]
else:
    poses = json.loads(views.read_bytes())
    C = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]])
    for name, key in [("bedB", "021_452"), ("bathA", "wet021_1890")]:
        v = poses[key]
        T = np.array(v["pose"])
        rig["cameras"].append(
            {
                "camera_id": name,
                "source_frame": key,
                "position_m": (C @ T[:3, 3]).tolist(),
                "rotation_xyzw": Rotation.from_matrix(
                    C @ T[:3, :3] @ np.diag([1, -1, -1])
                )
                .as_quat()
                .tolist(),
                "focal_length_mm": 36 * v["K"][0][0] / 1280,
                "sensor_width_mm": 36,
                "sensor_height_mm": 20.25,
            }
        )
data = json.loads((out / "default.json").read_bytes())
rig["lights"] = []
for i, l in enumerate(data["lights"]):
    rig["lights"].append(
        {
            "light_id": f"anchor{i}",
            "kind": "point",
            "position_m": l["position_m"],
            "rotation_xyzw": [0, 0, 0, 1],
            "kelvin": l["kelvin"],
            "source_power_w": l["power_w"],
            "luminous_intensity_cd": round(80 * l["power_w"] / 17.49, 3),
        }
    )
plan = validate_stage_rig_for_cook(out, rig)
assert len(plan["converted_lights"]) == 23 and len(plan["converted_cameras"]) == 6
plan["scene_glb_path"] = "scene.glb"
points = [
    [4.7, 1.65, 9.1],
    [4.7, 1.65, 7.9],
    [4.7, 1.65, 5.2],
    [4.84, 1.65, 3.5],
    [4.84, 1.65, 0.6],
    [4.84, 1.65, -0.6],
]
collision = out / "collision.json"
c = json.loads(
    (collision if collision.exists() else out.parent / "collision.json").read_bytes()
)
for a, b in itertools.pairwise(points):
    for x, y, z in np.linspace(a, b, 301):
        for n, l, h in c["static"] + c["doors_ready"]:
            assert not (
                l[0] - 0.2 <= x <= h[0] + 0.2 and l[2] - 0.2 <= z <= h[2] + 0.2
            ), (n, x, z)
for name, obj in [
    ("stage-rig", rig),
    ("stage-check", plan),
    (
        "entry-balcony",
        {
            "seconds": [0, 1.5, 4.5, 6.5, 10, 12],
            "position_m": points,
            "forward": [0, 0, -1],
            "focal_length_mm": 18,
        },
    ),
]:
    (out / (name + ".json")).write_text(json.dumps(obj, indent=2))
