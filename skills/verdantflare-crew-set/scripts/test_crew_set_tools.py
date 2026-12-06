#!/usr/bin/env python3
"""Offline unit tests for verdantflare-crew-set deterministic scripts."""
from __future__ import annotations

import gzip
import json
import struct
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import audit_set_package as audit
import generate_capture_rig as rig_gen


def _write_minimal_glb(path: Path, dual_uv: bool = True) -> None:
    attrs = {"POSITION": 0, "TEXCOORD_0": 0}
    if dual_uv:
        attrs["TEXCOORD_1"] = 0
    doc = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": 16}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 16}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 1, "type": "VEC3"}],
        "meshes": [{"primitives": [{"attributes": attrs}]}],
    }
    jb = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4 != 0:
        jb += b" "
    bb = b"\x00" * 16
    total = 12 + 8 + len(jb) + 8 + len(bb)
    data = (
        struct.pack("<III", 0x46546C67, 2, total)
        + struct.pack("<II", len(jb), 0x4E4F534A)
        + jb
        + struct.pack("<II", len(bb), 0x004E4942)
        + bb
    )
    path.write_bytes(data)


def _write_test_png(path: Path, solid_black: bool = False) -> None:
    im = Image.new("RGB", (64, 64), (0, 0, 0))
    if not solid_black:
        for y in range(64):
            for x in range(64):
                im.putpixel((x, y), ((x * 4) % 256, (y * 4) % 256, 128))
    im.save(path)


class CrewSetToolsTest(unittest.TestCase):
    def test_audit_passes_valid_package_and_catches_black_thumb(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            _write_minimal_glb(d / "scene.glb", dual_uv=True)
            _write_test_png(d / "poster.png", solid_black=False)
            (d / "cam_thumbs").mkdir()
            _write_test_png(d / "cam_thumbs" / "CAM_FRONT.png", solid_black=False)
            _write_test_png(d / "cam_thumbs" / "CAM_BEV_TOP.png", solid_black=True)

            res = audit.audit_package(d)
            self.assertEqual(res["status"], "FAIL")
            self.assertTrue(any("CAM_BEV_TOP.png" in e for e in res["errors"]))

            # Fix black thumbnail -> PASS
            _write_test_png(d / "cam_thumbs" / "CAM_BEV_TOP.png", solid_black=False)
            res2 = audit.audit_package(d)
            self.assertEqual(res2["status"], "PASS")
            self.assertTrue(res2["glb"]["has_dual_uv"])

    def test_strict_package_gates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            _write_minimal_glb(d / "scene.glb")
            _write_test_png(d / "poster.png")
            (d / "cam_thumbs").mkdir()
            _write_test_png(d / "cam_thumbs" / "FRONT.png")
            camera = {"id": "FRONT", "position": [0, 1, 0], "target": [0, 0, 0]}
            manifests = [d / "set.json", d / "cameras_extrinsics.json"]
            valid = json.dumps({"cameras": [camera]})
            for path in manifests:
                path.write_text(valid)
            spz = d / "scene.spz"
            spz.write_bytes(b"")
            self.assertIn("Empty .spz file", audit.audit_package(d, True)["errors"])
            # Fake non-SPZ bytes must fail strict SPZ v2 decode check
            spz.write_bytes(b"candidate")
            self.assertEqual(audit.audit_package(d, True)["status"], "FAIL")
            # Write valid gzipped Niantic SPZ v2 (16 + 19*4 bytes)
            valid_spz = gzip.compress(struct.pack("<IIIBBBB", 0x5053474E, 2, 4, 0, 12, 0, 0) + b"\x00" * (19 * 4))
            spz.write_bytes(valid_spz)
            extra = d / "extra.spz"
            extra.write_bytes(valid_spz)
            self.assertIn("Expected exactly one .spz file", audit.audit_package(d, True)["errors"])
            extra.unlink()
            self.assertEqual(audit.audit_package(d, True)["status"], "PASS")
            for path in manifests:
                for cameras in ([camera, camera], [dict(camera, id="BACK")], []):
                    with self.subTest(manifest=path.name, cameras=cameras):
                        path.write_text(json.dumps({"cameras": cameras}))
                        self.assertEqual(audit.audit_package(d, True)["status"], "FAIL")
                path.unlink()
                self.assertEqual(audit.audit_package(d, True)["status"], "FAIL")
                path.write_text(valid)

    def test_capture_rig_orthonormal_and_heldout_count(self) -> None:
        rig = rig_gen.generate_rig(center=(1.0, 0.0, -2.0), radius=10.0, low_count=60, mid_count=50, high_count=40, heldout_count=6)
        self.assertEqual(rig["train_count"], 150)
        self.assertEqual(rig["heldout_count"], 6)
        for v in rig["train_views"] + rig["heldout_views"]:
            self.assertTrue(rig_gen.check_orthonormal(v["c2w"]))


if __name__ == "__main__":
    unittest.main()
