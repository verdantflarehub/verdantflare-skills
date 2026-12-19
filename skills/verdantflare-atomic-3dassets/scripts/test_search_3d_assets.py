"""Offline unit tests for verdantflare-atomic-3dassets sourcing, CC0 download, and GLB intake auditor."""
from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import search_3d_assets as mod


def _make_glb(with_materials: bool = True, with_uv1: bool = True, span: float = 20.0) -> bytes:
    attrs = {"POSITION": 0, "TEXCOORD_0": 1}
    if with_uv1:
        attrs["TEXCOORD_1"] = 2
    doc = {
        "asset": {"version": "2.0"},
        "accessors": [{"min": [0.0, 0.0, 0.0], "max": [span, 4.0, span]}],
        "materials": [{"name": "asphalt"}] if with_materials else [],
        "images": [{"uri": "asphalt_diff.png"}] if with_materials else [],
        "meshes": [{"primitives": [{"attributes": attrs}]}],
    }
    jb = json.dumps(doc).encode("utf-8")
    while len(jb) % 4 != 0:
        jb += b" "
    total = 12 + 8 + len(jb)
    return struct.pack("<IIIII", 0x46546C67, 2, total, len(jb), 0x4E4F534A) + jb


class TestSearch3DAssets(unittest.TestCase):
    def test_sketchfab_filters_paid_and_non_whitelisted_licenses(self) -> None:
        fake_resp = {
            "results": [
                {"uid": "a1", "name": "Free CC0 Garage", "isDownloadable": True, "price": 0, "license": {"slug": "cc0"}, "vertexCount": 50000, "faceCount": 90000, "user": {"displayName": "Alice"}, "viewerUrl": "https://sketchfab.com/3d-models/a1"},
                {"uid": "a2", "name": "Paid Garage", "isDownloadable": True, "price": 1900, "license": {"slug": "cc0"}, "vertexCount": 50000, "faceCount": 90000},
                {"uid": "a3", "name": "Non-Commercial Only", "isDownloadable": True, "price": 0, "license": {"slug": "by-nc-nd"}, "vertexCount": 10000, "faceCount": 20000},
                {"uid": "a4", "name": "View Only", "isDownloadable": False, "price": 0, "license": {"slug": "by"}},
            ]
        }
        items = mod.search_sketchfab("parking garage", ["cc0", "by"], limit=10, fetcher=lambda _u: fake_resp)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["uid"], "a1")
        self.assertEqual(items[0]["license"], "cc0")

    def test_polyhaven_search_and_download_manifest(self) -> None:
        fake_index = {
            "asphalt_02": {"name": "Asphalt 02", "tags": ["road", "asphalt"], "categories": ["asphalt"], "download_count": 9000},
            "brick_wall": {"name": "Brick Wall", "tags": ["brick"], "categories": ["brick"], "download_count": 12000},
        }
        found = mod.search_polyhaven("textures", "asphalt", limit=5, fetcher=lambda _u: fake_index)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["id"], "asphalt_02")

        fake_files = {
            "Diffuse": {"4k": {"png": {"url": "https://dl.polyhaven.org/asphalt_02_diff_4k.png"}}},
            "Rough": {"4k": {"png": {"url": "https://dl.polyhaven.org/asphalt_02_rough_4k.png"}}},
        }
        with tempfile.TemporaryDirectory() as td:
            def fake_dl(url: str, dest: Path) -> dict:
                dest.write_bytes(b"FAKE_PNG_DATA")
                return {"file": dest.name, "size": 13, "sha256": "a" * 64, "url": url}

            manifest = mod.download_polyhaven_asset(
                "asphalt_02", "textures", "4k", Path(td),
                fetcher=lambda _u: fake_files,
                downloader=fake_dl,
            )
            self.assertEqual(manifest["license"], "CC0-1.0")
            self.assertEqual(len(manifest["files"]), 2)
            self.assertTrue((Path(td) / "asphalt_02" / "asset_manifest.json").is_file())

    def test_glb_intake_audit_pass_warn_fail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p_ok = Path(td) / "ok.glb"
            p_ok.write_bytes(_make_glb(with_materials=True, with_uv1=True, span=40.0))
            r_ok = mod.audit_gltf_file(p_ok)
            self.assertEqual(r_ok["status"], "PASS")
            self.assertTrue(r_ok["has_dual_uv"])
            self.assertEqual(r_ok["bbox_size_m"], [40.0, 4.0, 40.0])

            p_warn = Path(td) / "warn.glb"
            p_warn.write_bytes(_make_glb(with_materials=True, with_uv1=False, span=5000.0))
            r_warn = mod.audit_gltf_file(p_warn)
            self.assertEqual(r_warn["status"], "WARN")
            self.assertTrue(any("TEXCOORD_1" in w for w in r_warn["warnings"]))

            p_fail = Path(td) / "fail.glb"
            p_fail.write_bytes(_make_glb(with_materials=False))
            r_fail = mod.audit_gltf_file(p_fail)
            self.assertEqual(r_fail["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
