"""A4 059 still set, from the approved real056/c baseline."""
import hashlib
import json
import struct
import sys
from pathlib import Path

import cv2
import numpy as np
from partition_scene import array, partition_scene, read_glb


def light(rig):
    lights = rig["lights"]
    for i in range(13, 21):
        lights[i].update(kelvin=5500, tint_rgb=[.96, .99, 1])
        lights[i]["luminous_intensity_cd"] *= 1.2
    for i in (5, 6, 7):
        lights[i]["luminous_intensity_cd"] *= .64
    lights[1]["luminous_intensity_cd"] *= .51
    lights[25].update(width_m=2.88, height_m=2.6, luminous_intensity_cd=1140)
    for i in range(8, 12):
        lights[i]["luminous_intensity_cd"] /= .88
    # Retain shade downlights, merge four specular duplicates into the kitchen rig.
    del lights[32:]
    del lights[26:30]
    lights[6]["luminous_intensity_cd"] += lights[7]["luminous_intensity_cd"]
    del lights[7]
    lights.append(dict(lights[8], light_id="steel_return", visible_glossy=True,
                       position_m=[6.1, 1.30, 7.40], rotation_xyzw=[0, -2**-.5, 0, 2**-.5],
                       width_m=.115, height_m=1.75, luminous_intensity_cd=69, kelvin=5100))


def geometry(doc, blob):
    parts = doc["meshes"][0]["primitives"]

    def buffers(p):
        return (array(doc, blob, p["attributes"]["POSITION"]),
                array(doc, blob, p["indices"]).reshape(-1, 3))

    def named(name):
        return [p for p in parts if doc["materials"][p["material"]]["name"] == name]

    # Cabinet fronts have a separate thin blue transmission shell in front of
    # the smoked insert. Leave partitions, sliders and exterior panes intact.
    for p in named("V4_glass"):
        x, f = buffers(p)
        mid = x[f].mean(1)
        mask = (mid[:, 1] > 1.98) & (mid[:, 2] > 6.2) & (mid[:, 0] > 6) & (mid[:, 0] < 8)
        if mask.any():
            keep = f[~mask]
            assert len(keep)
            f[:len(keep)] = keep
            doc["accessors"][p["indices"]]["count"] = keep.size

    walls = np.vstack([x[f] for x, f in map(buffers, named("V4_wall"))])
    report = []
    for p in named("V4_trim"):
        x, f = buffers(p)
        if np.ptp(x[:, 1]) < 2 or x[:, 2].min() < 0:
            continue
        for axis in (0, 2):
            dims = [1, 2-axis]
            planes = walls[np.ptp(walls[:, :, axis], axis=1) < 1e-6]
            faces = x[f]
            flat = faces[np.ptp(faces[:, :, axis], axis=1) < 1e-6]
            for value in np.unique(flat[:, 0, axis]):
                same = planes[np.abs(planes[:, 0, axis]-value) < 1e-5]
                if not len(same):
                    continue
                for tri in flat[flat[:, 0, axis] == value]:
                    overlap = np.minimum(same.max(1), tri.max(0)) - np.maximum(same.min(1), tri.min(0))
                    if not (overlap[:, dims] > .0002).all(1).any():
                        continue
                    # Move the whole coincident edge, including bevel vertices.
                    if axis == 2 and value < 4:
                        continue
                    nearest = same[(overlap[:, dims] > .0002).all(1)][0]
                    n = np.cross(nearest[1]-nearest[0], nearest[2]-nearest[0])
                    delta = -.0008 if n[axis] > 0 else .0008
                    x[np.abs(x[:, axis]-value) < .00001, axis] += delta
                    report.append([p["indices"], axis, float(value), delta])
                    break
        acc = doc["accessors"][p["attributes"]["POSITION"]]
        acc.update(min=x.min(0).tolist(), max=x.max(0).tolist())
    return report


def build(src, dst):
    dst.mkdir(parents=True, exist_ok=False)
    rig = json.loads((src / "rig.json").read_bytes())
    doc, raw = read_glb(src / "scene-ue.glb")
    assert hashlib.sha256((src / "scene-ue.glb").read_bytes()).hexdigest() == rig["backdrop"]["scene_glb"]["sha256"]
    light(rig)
    blob = bytearray(raw)
    mats = {m["name"]: m for m in doc["materials"]}

    fixes = geometry(doc, blob)
    (dst / "trim.json").write_text(json.dumps(fixes, indent=2))

    def finish(name, rgb, metal=None, rough=None):
        pbr = mats[name]["pbrMetallicRoughness"]
        pbr["baseColorFactor"] = [*rgb, 1]
        if metal is not None:
            pbr["metallicFactor"] = metal
        if rough is not None:
            pbr["roughnessFactor"] = rough

    def edit(index, scale=None, rough=None):
        image = doc["images"][doc["textures"][index]["source"]]
        view = doc["bufferViews"][image["bufferView"]]
        pixels = cv2.imdecode(np.frombuffer(raw, np.uint8, view["byteLength"], view["byteOffset"]), 1)
        a = pixels.astype(np.float32)
        if scale is not None:
            xy = (a[:, :, 1:] / 127.5 - 1) * scale
            a[:, :, 1:] = (xy + 1)*127.5
            a[:, :, 0] = (1 + np.sqrt(1 - np.sum(xy*xy, axis=2)))*127.5
        if rough is not None:
            g = a[:, :, 1]
            g += rough*255 - g.mean()
        encoded = cv2.imencode(".png", np.clip(a+.5, 0, 255).astype(np.uint8))[1]
        blob.extend(bytes(-len(blob) % 4))
        doc["bufferViews"].append(dict(buffer=0, byteOffset=len(blob), byteLength=encoded.size))
        image["bufferView"] = len(doc["bufferViews"])-1
        blob.extend(encoded.tobytes())


    edit(mats["V4_wall"]["normalTexture"]["index"], scale=.48)
    mats["V4_mirror"]["pbrMetallicRoughness"]["roughnessFactor"] = 0
    stone = mats["V4_darkstone"]
    stone.pop("normalTexture")
    stone["pbrMetallicRoughness"].pop("metallicRoughnessTexture")
    finish("V4_darkstone", [.48, .48, .48], 0, .175)
    finish("V4_smoke", [.045, .056, .074], .06, .42)
    for name in ("V4_micro", "V4_stove"):
        finish(name, [.94, .97, 1], .88, .155)
    floor = mats["V4_wood"]["pbrMetallicRoughness"]
    edit(floor["metallicRoughnessTexture"]["index"], rough=.29)
    blob.extend(bytes(-len(blob) % 4))
    doc["buffers"][0]["byteLength"] = len(blob)
    head = json.dumps(doc, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 4)
    target = dst / "scene-ue.glb"
    target.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 28+len(head)+len(blob), len(head), b"JSON")
                       + head + struct.pack("<I4s", len(blob), b"BIN\0") + blob)
    rig["backdrop"]["scene_glb"]["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    (dst / "rig.json").write_text(json.dumps(rig, indent=2))
    report = partition_scene(target, dst / "partition.glb", rig["room_rects_xz"])
    assert report["groups"] <= 384
    (dst / "partition.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
