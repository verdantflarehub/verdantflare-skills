import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import image_client as client

PROJECT = "019ac000-1111-7000-8000-000000000001"
ID = "vfa1_019ac000-1111-7000-8000-000000000006"
URL = "https://studio.test/mcp"
HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (64).to_bytes(4, "big") * 2


class BindTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "still.png"
        self.calls = []
        self.path.write_bytes(HEADER)
        self.ident = ID
        tool = patch.object(client, "call_mcp_tool", side_effect=self.call)
        tool.start()
        self.addCleanup(tool.stop)

    def info(self):
        data = self.path.read_bytes()
        return dict(artifact_id=self.ident, size=len(data), sha256=hashlib.sha256(data).hexdigest())

    def call(self, url, token, name, params, **kwargs):
        self.calls.append((name, params))
        info = self.info()
        if name == "artifact.lookup":
            return dict(status="hit", mime="image/png", **info)
        self.assertEqual(name, "image.import")
        self.assertEqual(set(params), {"artifact_id", "filename", "project_id", "expected_sha256"})
        self.assertEqual(params["artifact_id"], self.ident)
        return dict(project_id=PROJECT, artifact_id=self.ident, source_verification="station_artifact",
                    status="completed", artifact=dict(artifact_id="art-" + "a"*16, size_bytes=info["size"],
                                                     sha256=info["sha256"]))

    def test_small_and_large_bind_without_upload(self):
        for n in (0, 4 * 1024 * 1024):
            self.path.write_bytes(HEADER + bytes(n))
            if n:
                self.ident = ID[:-1] + "7"
                with self.assertRaises(client.ImageClientError):
                    client.upload_artifact_file(URL, "", PROJECT, self.path)
            client.upload_artifact_file(URL, "", PROJECT, self.path, confirmed_sha256=self.info()["sha256"] if n else None)
            self.assertIn("sha256", self.calls[-2][1])
            self.assertEqual(json.loads(self.path.with_suffix(".png.json").read_bytes()), self.info())
            client.upload_artifact_file(URL, "", PROJECT, self.path)
            self.assertEqual(self.calls[-2][1], dict(project_id=PROJECT, artifact_id=self.ident))
        self.assertEqual([n for n, _ in self.calls], ["artifact.lookup", "image.import"] * 4)

    def test_download_repair(self):
        info = self.info()
        self.path.unlink()
        with patch.object(client, "make_request", return_value=(200, HEADER)) as get:
            for _ in range(2):
                client.download_artifact(URL, "", "art-" + "a"*16, self.path, station_receipt=info)
                meta = self.path.with_suffix(".png.json")
                self.assertEqual(json.loads(meta.read_bytes()), info)
                meta.unlink()
            get.assert_called_once()

    def test_direct_reference_and_no_rest_fallback(self):
        native = client._native_image(URL, "", PROJECT, ID)
        self.assertEqual(native, "art-" + "a"*16)
        with self.assertRaises(client.ImageClientError):
            client.upload_artifact_file("https://old.test", "", PROJECT, self.path)
        with patch.object(client, "call_mcp_tool", return_value={"status": "ambiguous"}) as tool:
            with self.assertRaises(client.ImageClientError):
                client.upload_artifact_file(URL, "", PROJECT, self.path)
            tool.assert_called_once()
