"""Pack a Route D reference and measured cuboids into a Blender MCP batch script.

Run locally with numpy and trimesh. Submit only the generated .py to
script.run_project in an isolated factory-startup worker. No local bpy required.
"""
import argparse
import base64
import json
import zlib
from pathlib import Path


def pack(source, calibration, model, output):
    import numpy as np
    import trimesh

    def read(path):
        return json.loads(path.read_text(encoding="utf8"))

    data = read(source / "cameras_extrinsics.json")
    audit = read(source / "capture_audit.json")
    if (data.get("frame") != "scene" or data["convention"] != "opencv"
            or data["world_transform"] != audit["world_transform"]):
        raise ValueError("Expected matched scene-space camera and audit files")
    if any(c["model"] != "PINHOLE" for c in data["cameras"]):
        raise ValueError("Only undistorted PINHOLE cameras supported")
    cal = read(calibration)
    a, b, _ = np.array(cal["counter_points"])
    up = np.array(cal["up"])
    x = (b-a) / np.linalg.norm(b-a)
    rotation = np.array([x, np.cross(up, x), up])
    np.testing.assert_allclose(rotation @ rotation.T, np.eye(3), atol=1e-6)
    linear = rotation * cal["scale"]
    offset = np.array([0, 0, cal["scaled"][0]]) - linear @ a
    scene = trimesh.load_scene(source / "scene_raw.glb")
    payload = {"parts": [], "cameras": [], "planes": [], "model": read(model)}
    for node in scene.graph.nodes_geometry:
        transform, key = scene.graph[node]
        mesh = scene.geometry[key].copy().apply_transform(transform)
        vertices = (mesh.vertices @ linear.T + offset).astype("<f4")
        faces = np.asarray(mesh.faces, dtype="<i4")
        # Strip original vertex colours and materials. Retain triangle topology.
        blob = zlib.compress(vertices.tobytes() + faces.tobytes(), 9)
        payload["parts"].append([node, len(vertices), base64.b64encode(blob).decode()])
    for cam in data["cameras"]:
        pose = np.array(cam["c2w_opencv"]).reshape(4, 4)
        pose[:3, 3] = linear @ pose[:3, 3] + offset
        pose[:3, :3] = rotation @ pose[:3, :3] @ np.diag([1, -1, -1])
        payload["cameras"].append([cam["name"], cam["width"], cam["height"],
                                   cam["params"], pose.tolist(), cam["held_out"]])
    for plane in audit["mesh_draft"]["plane_fill"]["planes"]:
        normal = rotation @ np.array(plane["normal"])
        distance = cal["scale"] * plane["offset"] - normal @ offset
        center = -distance * normal / (normal @ normal)
        payload["planes"].append([plane["plane_id"], center.tolist(), normal.tolist()])
    template = Path(__file__).with_name("run_scene_batch.py").read_text(encoding="utf8")
    code = template.replace("DATA = None", "DATA = " + repr(payload), 1)
    if len(code.encode()) > 4 * 1024**2:
        raise ValueError("Worker 4 MiB script size limit exceeded")
    output.write_bytes(code.encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "calibration", "model", "output"):
        parser.add_argument(name, type=Path)
    pack(**vars(parser.parse_args()))
