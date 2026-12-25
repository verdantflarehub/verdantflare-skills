import argparse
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
        self.fail(name)

    def test_small_and_large_bind_without_upload(self):
        for n in (0, 4 * 1024 * 1024):
            self.path.write_bytes(HEADER + bytes(n))
            if n:
                self.ident = ID[:-1] + "7"
                with self.assertRaises(client.ImageClientError):
                    client.upload_artifact_file(URL, "", PROJECT, self.path)
            client.upload_artifact_file(URL, "", PROJECT, self.path, confirmed_sha256=self.info()["sha256"] if n else None)
            self.assertIn("sha256", self.calls[-1][1])
            self.assertEqual(json.loads(self.path.with_suffix(".png.json").read_bytes()), self.info())
            client.upload_artifact_file(URL, "", PROJECT, self.path)
            self.assertEqual(self.calls[-1][1], dict(project_id=PROJECT, artifact_id=self.ident))
        self.assertEqual([n for n, _ in self.calls], ["artifact.lookup"] * 4)

    def test_set_recovers_each_turn_once(self):
        args = argparse.Namespace(project_id=PROJECT, prompts=["a", "b"], aspect_ratio="1:1",
                                  idempotency_key="set-test", ref_artifact_ids=[ID])
        turns = [dict(index=n, task_id=str(n), status="completed") for n in (1, 2)]
        events = []

        def call(url, token, name, params, **kwargs):
            events.append((name, params))
            if name == "image.create_set":
                self.assertEqual(params["reference_artifact_ids"], [ID])
                return dict(items=turns)
            if name == "image.result":
                return dict(task_id=params["task_id"], project_id=PROJECT, outputs=[self.info()])
            return self.call(url, token, name, params)

        with patch.object(client, "load_config", return_value=(URL, "fixture")), \
                patch.object(client, "call_mcp_tool", side_effect=call), \
                patch.object(client, "record_outputs") as record:
            self.assertEqual(client.cmd_generate_set(args), 0)
            self.assertEqual([entry.args[1] for entry in record.call_args_list], ["1", "2"])
            self.assertEqual([name for name, _ in events],
                             ["artifact.lookup", "image.create_set", "image.result", "image.result"])
            turns[1]["task_id"] = "1"
            self.assertEqual(client.cmd_generate_set(args), 1)
            self.assertEqual(record.call_count, 3)

    def test_output_identity_and_completeness(self):
        one = dict(index=0, **self.info())
        two = dict(one, index=1, artifact_id=ID[:-1] + "8")
        valid = dict(project_id=PROJECT, task_id="t", received_count=2, outputs=[one, two])
        self.assertEqual(client.image_outputs(valid, PROJECT, "t"), [one, two])
        for mismatch in (dict(project_id="other"), dict(task_id="other"), dict(outputs=[one]),
                         dict(outputs=[one, one]), dict(outputs=[one, dict(two, sha256="")]),
                         dict(outputs=[one, dict(two, artifact_id="art-legacy")]),
                         dict(outputs=[one, dict(two, delivery="original_only")])):
            with self.subTest(mismatch=mismatch), self.assertRaises(client.ImageClientError):
                client.image_outputs({**valid, **mismatch}, PROJECT, "t")

    def test_direct_reference_and_no_rest_fallback(self):
        client.verify_images(URL, "", PROJECT, [ID, ID])
        self.assertEqual(self.calls, [("artifact.lookup", dict(project_id=PROJECT, artifact_id=ID))])
        for bad in ("art-legacy", ID[:-1] + "9"):
            with self.assertRaises(client.ImageClientError):
                client.verify_images(URL, "", PROJECT, [bad])
        with self.assertRaises(client.ImageClientError):
            client.upload_artifact_file("https://old.test", "", PROJECT, self.path)
        with patch.object(client, "call_mcp_tool", return_value={"status": "ambiguous"}) as tool:
            with self.assertRaises(client.ImageClientError):
                client.upload_artifact_file(URL, "", PROJECT, self.path)
            tool.assert_called_once()
