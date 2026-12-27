"""Build independent A4 lighting, reflection and surface tests from wall051.
Run with world-stage-ue5 on PYTHONPATH and arguments wall051 output step.
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

import cv2
import numpy as np
from partition_scene import array, partition_scene, read_glb


def lighting(rig):
    # Indices refer to wall051, with west, living and east window lights first.
    rig["environment"].update(intensity=0.035, color=[0.78, 0.88, 1])
    rig["color_pipeline"]["manual_ev100"] = 7.05
    lights = rig["lights"]
    assert [lamp["light_id"] for lamp in lights] == [
        f"anchor{i}" if i < 3 else f"panel{i}" for i in range(23)
    ]
    for i, lamp in enumerate(lights):
        window = i < 3
        lamp["kelvin"] = 7200 if window else 3450
        scale = .32 if 8 <= i <= 12 else .23
        lamp["luminous_intensity_cd"] *= [.31, .66, .27][i] if window else scale
        if i in (3, 4):
            lamp["enabled"] = False
    for i, z in enumerate((6.25, 8.28)):
        lights.append(dict(lights[10], light_id=f"strip{i}", position_m=[7.60, 1.40, z],
                           width_m=0.055, height_m=1.16, kelvin=3500, luminous_intensity_cd=55))


def island(doc, blob):
    """Separate the island faucet from chrome bathroom fittings without new faces."""
    parts = doc["meshes"][0]["primitives"]
    tap = next(p for p in parts if doc["materials"][p["material"]]["name"] == "V4_tap")
    pos = array(doc, bytes(blob), tap["attributes"]["POSITION"])
    faces = array(doc, bytes(blob), tap["indices"]).reshape(-1, 3)
    mask = (pos[faces, 0] > 5) & (pos[faces, 0] < 6.4)
    assert np.array_equal(mask.any(1), mask.all(1)) and mask.any() and not mask.all()
    template = doc["accessors"][tap["indices"]]

    def indices(rows):
        blob.extend(bytes(-len(blob) % 4))
        doc["bufferViews"].append(dict(buffer=0, byteOffset=len(blob), byteLength=rows.nbytes))
        blob.extend(rows.tobytes())
        doc["accessors"].append(dict(template, bufferView=len(doc["bufferViews"])-1, count=rows.size,
                                     byteOffset=0, min=[int(rows.min())], max=[int(rows.max())]))
        return len(doc["accessors"])-1

    tap["indices"] = indices(faces[~mask[:, 0]])
    finish = dict(doc["materials"][tap["material"]])
    finish["name"] = "055_island"
    finish["pbrMetallicRoughness"] = dict(finish["pbrMetallicRoughness"],
                                         baseColorFactor=[.55, .34, .19, 1], roughnessFactor=.19)
    doc["materials"].append(finish)
    parts.append(dict(tap, indices=indices(faces[mask[:, 0]]), material=len(doc["materials"])-1))



def surfaces(doc, blob):
    """Use metre-based planar UVs on paint and brushed metal, retain textured UVs."""
    rng = np.random.default_rng(5503)
    paint = {"wall", "ceiling", "door", "upper", "trim", "base", "vanity", "frame"}
    metal = {"steel", "tap", "sink"}
    stone = {"tile", "floor_tile", "stone", "darkstone"}
    for prim in doc["meshes"][0]["primitives"]:
        name = doc["materials"][prim["material"]]["name"].removeprefix("V4_")
        if name not in paint | metal:
            continue
        x, n, uv = (array(doc, blob, prim["attributes"][key]) for key in ("POSITION", "NORMAL", "TEXCOORD_0"))
        axis = np.abs(n).argmax(1)
        span = .32 if name in metal else .68
        uv[:, 0] = np.where(axis == 0, x[:, 2], x[:, 0]) / span
        uv[:, 1] = np.where(axis == 1, x[:, 2], -x[:, 1]) / span
        del x, n, uv

    def texture(rgb):
        img = cv2.imencode(".png", np.clip(rgb[:, :, ::-1]*255+.5, 0, 255).astype(np.uint8))[1]
        blob.extend(bytes(-len(blob) % 4))
        doc["bufferViews"].append(dict(buffer=0, byteOffset=len(blob), byteLength=img.size))
        blob.extend(img.tobytes())
        doc["images"].append(dict(bufferView=len(doc["bufferViews"])-1, mimeType="image/png"))
        doc["textures"].append(dict(source=len(doc["images"])-1))
        return dict(index=len(doc["textures"])-1)

    for mat in doc["materials"]:
        name = mat["name"].removeprefix("V4_")
        if name == "A32_brass":
            mat["pbrMetallicRoughness"]["baseColorFactor"] = [.28, .19, .115, 1]
        if name not in paint | metal | stone | {"wood", "carpet"}:
            continue
        pbr = mat["pbrMetallicRoughness"]
        h, w = (1300, 780) if name == "wood" else (512, 512)
        noise = rng.standard_normal((h, w)).astype(np.float32)
        height = cv2.GaussianBlur(noise, (0, 0), .85)
        amp, spread = .022, .024
        if name in metal:
            height = cv2.GaussianBlur(noise, (31, 1), 7)
            amp, spread = .036, .041
        if name in stone or name in ("wood", "carpet"):
            view = doc["bufferViews"][doc["images"][doc["textures"][pbr["baseColorTexture"]["index"]]["source"]]["bufferView"]]
            start = view["byteOffset"]
            gray = cv2.imdecode(np.frombuffer(blob[start:start+view["byteLength"]], np.uint8), 0)
            detail = cv2.resize(gray, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)
            detail -= cv2.GaussianBlur(detail, (0, 0), 3)
            height += detail / max(detail.std(), 1)
            amp, spread = (.11, .043) if name == "carpet" else (.016, .018)
            if name == "wood":
                amp, spread = .043, .029
                pbr["baseColorFactor"] = [.84, .78, .74, 1]
        if name == "tile":
            pbr["baseColorFactor"] = [.60, .62, .64, 1]
        if name == "darkstone":
            pbr["baseColorFactor"] = [.59, .59, .59, 1]
        if name == "sink":
            pbr["baseColorFactor"] = [.39, .40, .41, 1]
        dy, dx = np.gradient(height)
        scale = amp / np.sqrt(np.mean(dx*dx+dy*dy))
        normals = np.dstack((-dx*scale, dy*scale, np.ones_like(dx)))
        normals /= np.linalg.norm(normals, axis=2, keepdims=True)
        mat["normalTexture"] = texture(normals*.5+.5)
        rough = np.clip(pbr["roughnessFactor"]+spread*height/height.std(), .08, 1)
        pbr["metallicRoughnessTexture"] = texture(np.dstack((np.ones_like(dx), rough, np.ones_like(dx))))
        pbr["roughnessFactor"] = 1



def build(src, out, step):
    if step not in (1, 2, 3):
        raise ValueError("step must be 1 (lighting), 2 (reflection) or 3 (surface)")
    out.mkdir(parents=True, exist_ok=False)
    rig = json.loads((src / "rig.json").read_bytes())
    lighting(rig)
    original = src / "scene-ue.glb"
    target = out / original.name
    if step >= 2:
        # Keep total candela fixed. A fully glossy area light creates a white rectangle.
        window = rig["lights"][1]
        intensity = window["luminous_intensity_cd"]
        window["luminous_intensity_cd"] = intensity * .84
        rig["lights"].append(dict(window, light_id="window_gloss", visible_glossy=True,
                                  luminous_intensity_cd=intensity * .16))
    doc, raw = read_glb(original)
    blob = bytearray(raw)
    sky = next(m for m in doc["materials"] if m["name"] == "A36_exterior")
    sky["extensions"]["KHR_materials_emissive_strength"]["emissiveStrength"] = 460
    sky["emissiveFactor"] = [.82, .93, 1]
    if step >= 2:
        rough = {"V4_wood": .255, "V4_steel": .15, "V4_stone": .20, "V4_sink": .14}
        for material in doc["materials"]:
            if material["name"] in rough:
                material["pbrMetallicRoughness"]["roughnessFactor"] = rough[material["name"]]
    if step == 3:
        surfaces(doc, blob)
        island(doc, blob)
    blob.extend(bytes(-len(blob) % 4))
    doc["buffers"][0]["byteLength"] = len(blob)
    head = json.dumps(doc, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 4)
    target.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 28+len(head)+len(blob), len(head), b"JSON")
                       + head + struct.pack("<I4s", len(blob), b"BIN\0") + blob)
    rig["backdrop"]["scene_glb"]["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    (out / "rig.json").write_text(json.dumps(rig, indent=2))
    report = partition_scene(target, out / "partition.glb", rig["room_rects_xz"])
    assert report["groups"] <= 384
    (out / "partition.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))
