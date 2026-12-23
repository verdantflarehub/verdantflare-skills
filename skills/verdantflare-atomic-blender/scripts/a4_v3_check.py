"""Verify the pulled GLB, holdouts and generate four-column A4 evidence."""

import hashlib
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import trimesh

root, cache = map(Path, sys.argv[1:])
out = root / "v3-final"
src = out / "A4v3.glb"
report = json.loads((out / "coverage.json").read_bytes())
inventory = {}
used = set(report["frames"])
for part in ("reference", "views"):
    for name, row in json.loads((cache / (part + ".json")).read_bytes()).items():
        reason = row.get("exclude")
        if name == "019_9":
            reason = "same source frame as 021_12"
        if reason is None:
            assert (cache / (name + "_mask.png")).is_file()
        else:
            assert name not in used
        inventory[name] = {
            "segment": row["key"],
            "excluded": reason,
            "used": name in used,
            "mask_fraction": row.get("masked"),
            "sharpness": row["sharp"],
        }
assert len(inventory) == 1356 and used <= inventory.keys()
assert sum(not row["excluded"] for row in inventory.values()) == 1205
(out / "views.json").write_text(json.dumps(inventory, indent=2))
assert not set(report["frames"]) & {
    "019_9",
    "021_12",
    "021_227",
    "021_452",
    "021_662",
    "wet021_1890",
    "wet021_1405",
    *(f"021_{i}" for i in range(438, 447)),
}
scene = trimesh.load_scene(src, process=False)
original = trimesh.load_scene(root / "wallv2-wall.glb", process=False)
assert set(scene.graph.nodes_geometry) == set(original.graph.nodes_geometry)
tex = {}
for node in scene.graph.nodes_geometry:
    m = scene.geometry[scene.graph[node][1]]
    ref = original.geometry[original.graph[node][1]]
    assert np.allclose(m.vertices, ref.vertices, atol=1e-5) and np.allclose(
        m.visual.uv, ref.visual.uv, atol=1e-5
    )
    mat = m.visual.material
    assert mat.normalTexture is not None and mat.metallicRoughnessTexture is not None
    k = mat.name.rsplit("_", 1)[0]
    if k in tex:
        continue
    im = np.asarray(mat.baseColorTexture.convert("RGB"))
    target = cv2.imread(str(out / f"bake/{k}.jpg"))[:, :, ::-1]
    assert im.shape == target.shape
    diff = np.abs(im.astype(np.int16) - target).mean()
    assert diff < 3
    tex[k] = [im.shape[:2], diff]
assert len(tex) == 16
records = {
    "sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
    "textures": tex,
    "objects": len({n[:3] for n in scene.graph.nodes_geometry}),
}
(out / "verification.json").write_text(json.dumps(records, indent=2))
print(records["objects"], records["sha256"])
sheet = []
for name in (
    "021_kitchen_012",
    "021_kitchen_227",
    "021_A_662",
    "021_B_452",
    "wet021_bathA_1890",
    "wet021_bathB_1405",
):
    group, _, tick = name.split("_")
    files = [
        cache / f"{group}_{int(tick)}.png",
        root / f"final-{name}.png",
        root / f"v2final-{name}.png",
        out / f"{name}.png",
    ]
    cols = []
    for title, path in zip(("Original", "A4 v1", "A4 v2", "A4 v3"), files, strict=True):
        image = cv2.imread(str(path))
        assert image is not None
        image = cv2.resize(image, (1280, 720), interpolation=cv2.INTER_LANCZOS4)
        panel = cv2.copyMakeBorder(
            image, 54, 0, 0, 0, cv2.BORDER_CONSTANT, value=(42, 34, 30)
        )
        cv2.putText(
            panel,
            title + "   /   " + name,
            (24, 37),
            0,
            0.88,
            (248, 242, 236),
            2,
            cv2.LINE_AA,
        )
        cols.append(panel)
    full = np.hstack(cols)
    cv2.imwrite(str(out / (name + "-quad.png")), full)
    sheet.append(cv2.resize(full, (1600, 242), interpolation=cv2.INTER_AREA))
cv2.imwrite(str(out / "quads.jpg"), np.vstack(sheet), [cv2.IMWRITE_JPEG_QUALITY, 96])


# Report area estimates separately from measured appearance.
def breakdown(values):
    detail, *_ = values
    direct, multi = values[10:12]
    assert 0 <= multi <= direct <= detail + 1e-7
    return {
        "total": sum(values[:10]),
        "pbr": sum(values[1:9]),
        "multiview": multi,
        "single": direct - multi,
        "fill": detail - direct,
        "placeholder": values[9],
    }


assert len(report["patches"]) == 2250
objects = {}
for obj, atlas, cell, areas in report["patches"]:
    objects.setdefault(obj.split("_")[0], np.zeros(12))
    objects[obj.split("_")[0]] += areas
assert len(objects) == 239
assert np.allclose(sum(objects.values()), report["areas"]["all"][:12])
records["area_m2"] = {key: breakdown(a) for key, a in report["areas"].items()}
records["object_m2"] = {key: breakdown(a) for key, a in objects.items()}
records["channels"] = [
    "detail",
    "wood",
    "carpet",
    "paint",
    "casework",
    "kitchen stone",
    "vanity stone",
    "skirting",
    "vanity",
    "placeholder",
    "detail observed",
    "detail multiview",
    "union visible",
]
if (out / "main.blend").is_file():
    blend = (out / "main.blend").read_bytes()
    maps = list((out / "bake").glob("*.jpg"))
    assert len(maps) == 48 and all(f.read_bytes() in blend for f in maps)
    assert b"Mech infill" in blend
    records["blend_sha256"] = hashlib.sha256(blend).hexdigest()
(out / "verification.json").write_text(json.dumps(records, indent=2))
