"""Build a local world_empty draft; validators supplied by the sibling services."""

import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
from cook_runner import validate_stage_rig_for_cook
from scipy.spatial.transform import Rotation
from world_reconstruct import validate_set_package_v12

root, views = map(Path, sys.argv[1:3])
p = root / "ready"
dst = root / "draft"
dst.mkdir(exist_ok=True)


def read(f):
    return json.loads(f.read_bytes())


def write(f, d):
    f.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf8")


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


for f in [p / "scene.glb", p / "indirect.png", root / "collision.json"]:
    shutil.copyfile(f, dst / f.name)
audit = read(p / "audit.json")
poses = read(views)
C = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]])
cams = []
table = []
for label, key in zip(
    ["living", "kitchen", "bedA", "bathB"],
    ["021_402", "021_130", "021_662", "wet021_1405"],
    strict=True,
):
    v = poses[key]
    T = np.array(v["pose"])
    R = T[:3, :3] @ np.diag([1, -1, -1])
    loc = T[:3, 3]
    lens = 36 * v["K"][0][0] / 1280
    cams.append(
        {
            "camera_id": label,
            "position_m": (C @ loc).tolist(),
            "rotation_xyzw": Rotation.from_matrix(C @ R).as_quat().tolist(),
            "focal_length_mm": lens,
            "sensor_width_mm": 36,
            "sensor_height_mm": 20.25,
            "source_frame": key,
        }
    )
    table.append(
        {
            "id": label,
            "label": label,
            "object_name": "CAM_" + label,
            "category": "shot",
            "projection": "PERSP",
            "lens_mm": lens,
            "sensor_width_mm": 36,
            "sensor_height_mm": 20.25,
            "sensor_fit": "HORIZONTAL",
            "clip_start_m": 0.025,
            "clip_end_m": 100,
            "location_blender_m": loc.tolist(),
            "target_blender_m": (loc - R[:, 2]).tolist(),
            "rotation_euler_xyz_rad": Rotation.from_matrix(R).as_euler("xyz").tolist(),
            "keyframes": [],
            "hide_objects": [],
        }
    )
lights = [
    {
        "light_id": f"anchor{i}",
        "kind": "point",
        "position_m": (C @ pos).tolist(),
        "rotation_xyzw": [0, 0, 0, 1],
        "kelvin": 4000,
        "source_power_w": w,
        "luminous_intensity_cd": 80.0,  # Draft point light, not a photometric measurement.
    }
    for i, (_, pos, w) in enumerate(read(p / "prep.json")["lights"])
    if pos[1] < 0 and pos[2] > 1.9
]
rig = {
    "schema_version": "stage-rig/v1",
    "backdrop": {"scene_glb": {"path": "scene.glb", "sha256": sha(dst / "scene.glb")}},
    "color_pipeline": {"manual_ev100": 6},
    "lights": lights,
    "cameras": cams,
    "material_overrides": [
        {"material_name": n, "material_role": "architectural_thin_glass"}
        for n in audit["materials"]
        if "glass" in n.lower()
    ],
}
write(dst / "stage-rig.json", rig)
checked = validate_stage_rig_for_cook(dst, read(dst / "stage-rig.json"))
for camera in checked["converted_cameras"]:
    assert all(
        camera[k] > 0
        for k in ("sensor_width_mm", "sensor_height_mm", "focal_length_mm")
    )
for light in checked["converted_lights"]:
    assert light["kind"] == "point" and light["luminous_intensity_cd"] > 0
files = []
for n, role, mime in [
    ("scene.glb", "model", "model/gltf-binary"),
    ("indirect.png", "lightmap", "image/png"),
    ("collision.json", "collision", "application/json"),
    ("stage-rig.json", "stage_rig", "application/json"),
]:
    f = dst / n
    files.append(
        {
            "path": n,
            "role": role,
            "mime": mime,
            "size": f.stat().st_size,
            "sha256": sha(f),
        }
    )
a, b = np.array(audit["bounds"]) @ C
nav = {
    "orbit_target_blender_m": [5, -3, 1],
    "spawn_blender_m": {
        "position": [4.7, -9.1, 0],
        "eye_height_m": 1.65,
        "crouch_height_m": 0.95,
        "yaw_deg": 0,
        "pitch_deg": 0,
    },
    "walkable_boxes_blender_m": read(root / "walk.json")["walk"],
    "reach_anchors_blender_m": [],
}
manifest = {
    "schema_version": "1.2",
    "kind": "world_empty",
    "package_id": "a27-v44-draft",
    "title": "World Factory A27",
    "source": {
        "project_id": "01a297aa-1ed3-7ea9-8792-d4730ec35463",
        "blend_path": "blender/main.blend",
        "blender_version": "4.5.14",
        "render_engine": "CYCLES",
        "revision_id": "01a2a34d-0ec3-7a15-bbc4-a65ec4271d6a",
    },
    "units": {
        "system": "METRIC",
        "scale_length": 1,
        "blender_axes": {"right": "+X", "forward": "+Y", "up": "+Z"},
        "gltf_axes": {"right": "+X", "up": "+Y", "forward": "-Z"},
    },
    "room_bounds": {
        "size_m": abs(b - a).tolist(),
        "bbox_blender_m": {
            "min": np.minimum(a, b).tolist(),
            "max": np.maximum(a, b).tolist(),
        },
    },
    "navigation": nav,
    "render_defaults": {
        "resolution": [1280, 720],
        "aspect_ratio": 16 / 9,
        "fps": 24,
        "frame_range": [1, 120],
        "view_transform": "AgX",
        "exposure_ev": 0,
        "default_camera_id": "living",
        "default_lighting_preset": "neutral",
    },
    "cameras": table,
    "lighting_presets": [{"id": "neutral", "label": "Neutral", "exposure_ev": 0}],
    "object_groups": [],
    "files": files,
    "browser_indirect": {
        "path": "indirect.png",
        "texcoord": 1,
        "linear_scale": 4,
        "mipmaps": False,
    },
}
write(dst / "set.json", manifest)
res = validate_set_package_v12(read(dst / "set.json"))
for f in files:
    data = (dst / f["path"]).read_bytes()
    assert len(data) == f["size"] and hashlib.sha256(data).hexdigest() == f["sha256"]
res.update(
    sha256=checked["scene_glb_sha256"],
    anchors=len(lights),
    overrides=checked["mapped_overrides"],
    disk_bytes=sum(f.stat().st_size for f in dst.iterdir()),
)
print(res)
write(p / "validation.json", res)
