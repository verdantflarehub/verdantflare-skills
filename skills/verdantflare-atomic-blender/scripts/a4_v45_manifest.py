"""Freeze and hash native Cycles inputs under their Studio project paths."""

import hashlib
import json
import sys
from pathlib import Path


def digest(data):
    return hashlib.sha256(data).hexdigest()


def freeze(root, prefix):
    frames = json.loads((root / "frames.json").read_bytes())
    assert len({f["camera_id"] for f in frames}) == len(frames)
    assert sum(f["held_out"] for f in frames) >= 3
    assert sum(not f["held_out"] for f in frames) >= 2
    for f in frames:
        assert f["source"] == "cycles_native_path_traced" and f["route"] == "route_b"
        assert Path(f["path"]).name == f["path"]
        assert digest((root / f["path"]).read_bytes()) == f["sha256"]
        f["path"] = prefix + f["path"]
    table = json.dumps(frames, sort_keys=True, separators=(",", ":")).encode()
    (root / "frozen-cameras.json").write_bytes(table)
    manifest = {
        "route": "route_b",
        "scene_sha256": digest((root / "scene.glb").read_bytes()),
        "frozen_camera_table_sha256": digest(table),
        "units": "meters",
        "camera_convention": "opengl",
        "scene_glb_path": prefix + "scene.glb",
        "train_steps": 7000,
        "frames": frames,
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")


if __name__ == "__main__":
    freeze(Path(sys.argv[1]), sys.argv[2])
