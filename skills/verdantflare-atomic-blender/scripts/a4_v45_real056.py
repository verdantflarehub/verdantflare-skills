"""Second A4 still study. Input is the real055/3b directory, output a new directory."""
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
    rig["environment"]["color"] = [1, 1, 1]
    for i, lamp in enumerate(lights):
        if i < 3 or lamp["light_id"] == "window_gloss":
            lamp["kelvin"] = 5300 if i in (0, 2) else 5650
        if i in (5, 6, 7, 21):
            lamp["luminous_intensity_cd"] *= 1.18
        if i in (8, 9, 10, 11):
            lamp["luminous_intensity_cd"] *= 1.42
            lamp["kelvin"] = 4050
        if 13 <= i <= 18:
            lamp["kelvin"] = 4350
            lamp["luminous_intensity_cd"] *= 2.15
        if i == 12:
            lamp["luminous_intensity_cd"] *= 3.1
        if lamp["light_id"] == "window_gloss":
            lamp.update(width_m=2.48, height_m=2.36)
            lamp["luminous_intensity_cd"] *= 1.86
    for i in (8, 9, 10, 11):
        panel = lights[i]
        cd = panel["luminous_intensity_cd"]
        panel["luminous_intensity_cd"] = .88*cd
        lights.append(dict(panel, light_id=f"glint{i}", width_m=.17, height_m=.17,
                           visible_glossy=True, luminous_intensity_cd=.12*cd))
    # Downward light below each shade, plus a small upward component at the ceiling.
    for i, z in enumerate((6.14, 7.16)):
        lights.append(dict(lights[8], light_id=f"pendant{i}", position_m=[5.58, 1.88, z],
                           kelvin=3300, width_m=.18, height_m=.18, visible_glossy=True, luminous_intensity_cd=48))
    for i in (5, 6, 7, 21, 12, 10, 11):
        x, y, z = lights[i]["position_m"]
        lights.append(dict(lights[i], light_id=f"bounce{i}", position_m=[x, y-.26, z],
                           rotation_xyzw=[2**-.5, 0, 0, 2**-.5], kelvin=3100,
                           luminous_intensity_cd=24 if i == 12 else 9))


def smooth_spout(doc, blob):
    """Blend only the island normals across bevels under 43 degrees."""
    part = next(p for p in doc["meshes"][0]["primitives"]
                if doc["materials"][p["material"]]["name"] == "055_island")
    pos = array(doc, blob, part["attributes"]["POSITION"])
    normals = array(doc, blob, part["attributes"]["NORMAL"])
    groups = {}
    for i in np.unique(array(doc, blob, part["indices"])):
        groups.setdefault(tuple(pos[i].round(5)), []).append(i)
    for indices in groups.values():
        n = normals[indices]
        summed = ((n @ n.T) > .73).astype(float) @ n
        normals[indices] = summed / np.linalg.norm(summed, axis=1, keepdims=True)


def grain(doc, blob, mats):
    """Horizontal fine steel grain in the 320 mm planar UV repeat."""
    rng = np.random.default_rng(5602)
    a = rng.standard_normal((768, 768)).astype(np.float32)
    streak = cv2.GaussianBlur(a, (55, 1), 10)
    value = np.clip(227 + 10 * streak / streak.std(), 180, 255).astype(np.uint8)
    encoded = cv2.imencode(".png", cv2.cvtColor(value, cv2.COLOR_GRAY2BGR))[1]
    blob.extend(bytes(-len(blob) % 4))
    doc["bufferViews"].append(dict(buffer=0, byteOffset=len(blob), byteLength=encoded.size))
    blob.extend(encoded.tobytes())
    doc["images"].append(dict(bufferView=len(doc["bufferViews"])-1, mimeType="image/png"))
    doc["textures"].append(dict(source=len(doc["images"])-1))
    for name in ("V4_sink", "V4_steel"):
        mats[name]["pbrMetallicRoughness"]["baseColorTexture"] = dict(index=len(doc["textures"])-1)



def build(src, dst):
    dst.mkdir(parents=True, exist_ok=False)
    rig = json.loads((src / "rig.json").read_bytes())
    doc, raw = read_glb(src / "scene-ue.glb")
    assert hashlib.sha256((src / "scene-ue.glb").read_bytes()).hexdigest() == rig["backdrop"]["scene_glb"]["sha256"]
    light(rig)
    blob = bytearray(raw)
    mats = {m["name"]: m for m in doc["materials"]}

    smooth_spout(doc, blob)
    grain(doc, blob, mats)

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

    def emission(name, color, strength):
        mats[name]["emissiveFactor"] = color
        mats[name]["extensions"]["KHR_materials_emissive_strength"]["emissiveStrength"] = strength

    emission("A36_exterior", [1, 1, 1], 470)
    emission("A32_light", [1, .69, .39], 1600)
    finish("V4_wall", [.445, .397, .320])
    finish("V4_carpet", [1, .85, .63])
    finish("V4_base", [.236, .225, .213])
    finish("A32_bell", [.045, .043, .041], .72, .27)
    finish("A32_brass", [.177, .165, .149], .82, .24)
    finish("V4_smoke", [.056, .050, .041], .01, .66)
    finish("055_island", [.455, .443, .409], .86, .285)
    # 055 multiplied a ~0.105 roughness map by .19. Avoid double scaling and
    # discontinuities at planar projection seams on the curved spout.
    mats["055_island"]["pbrMetallicRoughness"].pop("metallicRoughnessTexture")
    mats["055_island"].pop("normalTexture")
    wood = mats["V4_wood"]
    edit(wood["normalTexture"]["index"], scale=.13)
    edit(wood["pbrMetallicRoughness"]["metallicRoughnessTexture"]["index"], rough=.315)
    finish("V4_wood", [.96, .88, .81])
    for name in ("V4_steel", "V4_sink"):
        finish(name, [.56, .66, .79], .94)
        if name == "V4_sink":
            finish(name, [.63, .70, .78], .72)
        edit(mats[name]["pbrMetallicRoughness"]["metallicRoughnessTexture"]["index"], rough=.29 if name == "V4_sink" else .20)
    for name in ("V4_micro", "V4_stove"):
        finish(name, [.80, .93, 1], .83, .19)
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
