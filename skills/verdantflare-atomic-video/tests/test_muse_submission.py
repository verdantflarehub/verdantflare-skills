import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import video_client as client


class MuseSubmission(unittest.TestCase):
    frame = "vfa1_00000000-0000-7000-8000-000000000012=first_frame"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = client.MCPConfig("https://studio.invalid", "fixture", Path(tmp.name))
        self.task = "video_task_" + "a" * 32
        self.reply = dict(service="muse", task_id=self.task, video_task_id=self.task,
                          project_id="project", status="queued")
        self.calls = []
        self.row = dict(route="muse", model="muse-video-2", configured=True, can_submit=True,
                        modes=["image_to_video", "text_to_video"], duration_seconds=[5], aspect_ratios=["16:9"])
        props = dict.fromkeys(["route", "model", "project_id", "idempotency_key", "prompt", "aspect_ratio",
                               "duration_seconds", "references"], {})
        self.inventory = dict(tools=["video.create", "video.status", "video.budget", "video.result"],
                              create_tool="video.create", capabilities={"routes": [self.row]},
                              schemas={"video.create": dict(properties=props)})
        self.unknown = self.lost = False
        for p in (patch.object(client, "check_mcp_tools", return_value=self.inventory),
                  patch.object(client, "_call_inventory_tool", side_effect=self.call)):
            p.start()
            self.addCleanup(p.stop)

    def call(self, config, inventory, tool, args):
        self.calls.append((tool, args))
        if tool == "video.budget":
            data = args["arguments"]
            basis = {k: data[k] for k in ("route", "model", "aspect_ratio", "duration_seconds")}
            basis.update(count=1, reference_count=int("references" in data))
            reply = dict(status="free", points=None, reason=None, items=[], basis=basis,
                         tool="video.create", estimated_at="2026-12-30T00:00:00Z")
            if self.unknown:
                reply.update(status="unknown", reason="rate_unknown",
                             items=[dict(source="muse", amount=None, unit=None)])
            return reply
        if tool == "video.create" and self.lost:
            raise TimeoutError()
        if tool == "video.status" and "idempotency_key" in args:
            return dict(self.reply, **args)
        return self.reply

    def generate(self, *extra):
        args = client.make_parser().parse_args(["generate", "--project-id", "project", "--prompt", "lake",
              "--route", "muse", "--ratio", "16:9", "--idempotency-key", "key", *extra])
        return client.generate_mcp(self.config, args)

    def test_fixed_frame_and_key_recovery(self):
        args = ("--image-ref", self.frame)
        self.assertEqual(self.generate(*args)["task_id"], self.task)
        quoted, created = self.calls
        self.assertEqual(quoted[1]["arguments"], {k:v for k,v in created[1].items() if k != "idempotency_key"})
        self.assertEqual(created[1]["references"], {"images": [
            dict(artifact_id=self.frame.split("=")[0], purpose="first_frame")]})
        self.assertTrue(self.generate(*args)["recovered"])
        with self.assertRaises(client.ClientError):
            self.generate()
        self.assertEqual([k for k, _ in self.calls], ["video.budget", "video.create", "video.status", "video.status"])

    def test_unknown_preview_and_read_only(self):
        self.unknown = True
        with self.assertRaisesRegex(client.ClientError, "unknown"):
            self.generate()
        self.unknown = False
        self.assertTrue(self.generate("--preflight-only")["can_submit"])
        self.row.update(can_submit=False)
        with self.assertRaises(client.ClientError):
            self.generate()
        self.assertEqual([k for k, _ in self.calls], ["video.budget", "video.budget"])
        self.assertFalse(list(self.config.state_dir.iterdir()))

    def test_charge_and_conflicting_capabilities(self):
        paid = dict(tool="video.create", estimated_at="2026-12-30T00:00:00Z", status="estimated",
                    basis=dict(count=1, route="muse", model="muse-video-2", duration_seconds=5,
                               aspect_ratio="16:9", reference_count=0), reason=None, points="7",
                    items=[dict(source="muse", unit="credit", amount="7")])
        with patch.object(client, "_call_inventory_tool", return_value=paid) as call:
            with self.assertRaisesRegex(client.ClientError, "积分 7"):
                self.generate()
            self.assertEqual([c.args[2] for c in call.call_args_list], ["video.budget"])
        self.row.update(state="catalog_only")
        with self.assertRaises(client.ClientError):
            self.generate()
        self.assertFalse(self.calls)

    def test_concurrent_attempt_cannot_replace_original(self):
        path = self.config.state_dir / "attempt.json"
        client._save_mcp_attempt(path, {"state": "original"}, exclusive=True)
        with self.assertRaises(client.ClientError):
            client._save_mcp_attempt(path, {"state": "second"}, exclusive=True)
        self.assertIn("original", path.read_text())

    def test_lost_text_receipt(self):
        self.lost = True
        with self.assertRaises(TimeoutError):
            self.generate()
        self.assertNotIn("references", self.calls[-1][1])
        self.reply["service"] = "apimart"
        with self.assertRaises(client.ProtocolError):
            self.generate()
        self.reply["service"] = "muse"
        self.assertTrue(self.generate()["recovered"])
        self.assertEqual(sum(k=="video.create" for k,_ in self.calls), 1)

    def test_recovered_task_is_pinned_across_restarts(self):
        self.lost = True
        with self.assertRaises(TimeoutError):
            self.generate("--image-ref", self.frame)
        result = self.generate("--image-ref", self.frame)
        original = Path(result["attempt_path"])
        saved = original.read_bytes()
        other = "video_task_" + "b" * 32
        self.reply.update(task_id=other, video_task_id=other)
        with self.assertRaises(client.ProtocolError):
            self.generate("--image-ref", self.frame)
        self.assertEqual(original.read_bytes(), saved)
        self.assertEqual(json.loads(saved)["video_task_id"], self.task)
        self.assertEqual([k for k, _ in self.calls],
                         ["video.budget", "video.create", "video.status", "video.status", "video.status"])

    def test_late_creation_cannot_replace_recovery(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        self.lost = True
        with self.assertRaises(TimeoutError):
            self.generate()
        path = client._mcp_attempt_path(self.config, "project", "key")
        old = json.loads(path.read_bytes())
        gate = Barrier(2)

        def finish(task):
            gate.wait(timeout=5)
            try:
                client._finish_muse_attempt(path, old, dict(self.reply, task_id=task, video_task_id=task,
                                                             private_detail="do not persist"))
            except client.ProtocolError:
                return None
            return task

        with ThreadPoolExecutor(max_workers=2) as executor:
            winners = list(filter(None, executor.map(finish, [self.task, "video_task_" + "b" * 32])))
        saved = path.read_bytes()
        self.assertEqual(winners, [json.loads(saved)["video_task_id"]])
        self.assertNotIn(b"private_detail", saved)
        client._finish_muse_attempt(path, old)
        self.assertEqual(path.read_bytes(), saved)

    def test_invalid_specs_do_not_quote(self):
        for flags in (("--image-ref", self.frame.replace("first_frame", "last_frame")),
                      ("--duration", "10"), ("--ratio", "1:1"), ("--model", "muse-video-2-ext"),
                      ("--image-ref", self.frame, "--image-ref", self.frame)):
            with self.subTest(flags=flags), self.assertRaises(client.ClientError):
                self.generate(*flags)
        self.assertFalse(self.calls)
