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

    def test_muse_attention_stops_wait_and_status(self):
        for phase in ("muse_acceptance_unknown", "muse_collection_failed"):
            for wait in (True, False):
                state = dict(task_id="original", project_id=PROJECT, engine="muse", phase=phase, status="running")
                with self.subTest(phase=phase, wait=wait), patch.object(
                        client, "call_mcp_tool", side_effect=[state, AssertionError("extra poll")]) as read, patch.object(
                        client.time, "sleep", side_effect=AssertionError("unexpected sleep")):
                    with self.assertRaisesRegex(client.ImageClientError, "original"):
                        client.poll_task_completion(URL, "token", "original", PROJECT, use_long_poll=wait)
                    self.assertEqual([c.args[2] for c in read.call_args_list],
                                     ["image.wait" if wait else "image.status"])

    def test_muse_poll_rechecks_task_project_and_engine(self):
        state = dict(task_id="original", project_id=PROJECT, engine="muse", phase="muse_running", status="running")
        for changed in (dict(engine="other"), dict(engine=None), dict(project_id="other"), dict(task_id="other")):
            with self.subTest(changed=changed), patch.object(
                    client, "call_mcp_tool", side_effect=[state, dict(state, **changed)]) as read:
                with self.assertRaisesRegex(client.ImageClientError, "不匹配"):
                    client.poll_task_completion(URL, "token", "original", PROJECT)
                self.assertEqual([c.args[2] for c in read.call_args_list], ["image.wait", "image.wait"])

    def test_muse_result_requires_same_project_and_channel(self):
        status = dict(task_id="original", status="completed", project_id=PROJECT, engine="muse")
        info = self.info()
        result = dict(task_id="original", status="completed", outputs=[dict(info, index=0)])
        for changed in (result, dict(result, project_id=PROJECT, engine="apimart")):
            with self.subTest(changed=changed), patch.object(client, "call_mcp_tool", return_value=changed), \
                    patch.object(client, "record_outputs") as record:
                with self.assertRaises(client.ImageClientError):
                    client._merge_completed_status_and_result(URL, "token", "original", status, PROJECT)
                record.assert_not_called()

    def test_muse_registered_image_recovery(self):
        info = self.info()
        slot = dict(index=0, artifact_id=ID, sha256=info["sha256"], size_bytes=info["size"],
                    station_receipt=info, media_type="image/png", delivery="validated")
        result = dict(slot, task_id="original", project_id=PROJECT, status="completed",
                      outputs=[slot], received_count=1, available_count=1)
        for changes in ({}, dict(task_id="other"), dict(project_id="other"), dict(available_count=2),
                        dict(station_receipt=dict(info, size=1)),
                        dict(outputs=[dict(slot, station_receipt=dict(info, sha256="a" * 64))]),
                        dict(outputs=[dict(slot, artifact_id="latest")])):
            with self.subTest(changes=changes), patch.object(
                    client, "call_mcp_tool", return_value=dict(result, **changes)) as read, patch.object(
                    client, "record_outputs") as record:
                args = (URL, "token", "original", dict(task_id="original", status="completed", engine="muse", project_id=PROJECT), PROJECT)
                if changes:
                    with self.assertRaises(client.ImageClientError):
                        client._merge_completed_status_and_result(*args)
                    record.assert_not_called()
                else:
                    recovered = client._merge_completed_status_and_result(*args)
                    self.assertEqual(recovered["outputs"], [dict(info, index=0)])
                    record.assert_called_once()
                read.assert_called_once_with(URL, "token", "image.result", {"task_id": "original"}, timeout=30.0)

    def test_muse_download_validates_before_publishing(self):
        target = (f"/v2/artifacts/{ID[5:]}/content?store_id={PROJECT}&artifact_id={PROJECT}"
                  f"&project_id={PROJECT}&project_revision_id={PROJECT}")
        for data, mime in [(b"not an image", "image/png"), (HEADER, "image/webp"),
                           (HEADER[:-4] + bytes(4), "image/png"), (b"\xff\xd8XX", "image/jpeg")]:
            self.path.write_bytes(data)
            hit = dict(self.info(), status="hit", content_path=target, mime=mime)
            for cached in (False, True):
                dest = Path(self.enterContext(tempfile.TemporaryDirectory())) / "download.png"
                if cached:
                    dest.write_bytes(data)
                before = set(dest.parent.iterdir())
                with self.subTest(mime=mime, cached=cached), patch.object(
                        client, "call_mcp_tool", return_value=hit), patch.object(
                        client.Studio, "__init__", return_value=None), patch.object(
                        client.Studio, "get", side_effect=lambda _, stream, size: stream.write(data)) as get:
                    with self.assertRaises(client.ImageClientError):
                        client.download_artifact(URL, "token", ID, dest, project_id=PROJECT, revision_id=PROJECT)
                    self.assertEqual(get.call_count, int(not cached))
                    self.assertEqual(set(dest.parent.iterdir()), before)
                    if cached:
                        self.assertEqual(dest.read_bytes(), data)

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
