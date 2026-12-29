import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import image_client as client


class MuseImageSubmission(unittest.TestCase):
    project = "019ac000-1111-7000-8000-000000000001"
    source = "vfa1_019ac000-1111-7000-8000-000000000002"
    ref = "vfa1_019ac000-1111-7000-8000-000000000003"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.calls = []
        self.model = dict(model_id="muse-image-2", available=True,
                          operations=["image.generate", "image.edit"])
        self.engine = dict(engine="muse", enabled=True, aspect_ratios=["16:9"],
                           max_reference_images=2, model_catalog=[self.model])
        self.reply = dict(task_id="imgtask-0123456789abcdef", project_id=self.project,
                          engine="muse", status="queued")
        self.quote = {}
        self.lost = False
        for stub in (patch.object(Path, "home", return_value=self.root),
                     patch.object(client, "load_config", return_value=("https://studio.invalid/mcp", "token")),
                     patch.object(client, "call_mcp_tool", side_effect=self.call)):
            stub.start()
            self.addCleanup(stub.stop)

    def call(self, base, token, tool, args, **kwargs):
        self.calls.append((tool, args))
        if tool == "image.capabilities":
            return dict(engines=[self.engine])
        if tool == "artifact.lookup":
            return dict(status="hit", artifact_id=args["artifact_id"], size=100, mime="image/webp", sha256="a"*64)
        if tool == "image.budget":
            data = args["arguments"]
            basis = dict(engine="muse", model="muse-image-2", count=1, aspect_ratio="16:9",
                         action="edit" if "source_artifact_id" in data else "generate",
                         reference_count=len(data.get("reference_artifact_ids", [])))
            result = dict(tool=args["tool"], status="free", estimated_at="2026-12-30T00:00:00Z",
                          items=[], basis=basis, points=None, reason=None)
            result.update(self.quote)
            return result
        if tool == "image.status" and "idempotency_key" in args:
            return dict(args, task_id=self.reply["task_id"], status="queued")
        if tool in ("image.create", "image.edit") and self.lost:
            raise client.ImageClientError("lost")
        return self.reply.copy()

    def run_cli(self, *args):
        argv = ["image_client", "generate", "--engine", "muse", "--project-id", self.project,
                "--idempotency-key", "original", "--prompt", "private lake", *args]
        with patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
            return client.main()

    def test_text_omits_other_engine_defaults_and_rechecks_original(self):
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(self.calls[-1][0], "image.create")
        self.assertEqual(self.calls[-1][1], dict(engine="muse", model="muse-image-2", project_id=self.project,
                         prompt="private lake", aspect_ratio="16:9", idempotency_key="original"))
        self.assertNotIn("private lake", next(self.root.rglob("*.json")).read_text())
        self.engine["enabled"] = False
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual([name for name, _ in self.calls][-2:], ["image.status", "image.status"])
        self.reply["task_id"] = "imgtask-1234567890abcdef"
        with self.assertRaises(client.ImageClientError):
            self.run_cli()

    def test_edit_and_reference_order(self):
        flags = ("--source-artifact-id", self.source, "--ref-artifact-id", self.ref)
        self.assertEqual(self.run_cli(*flags), 0)
        self.assertEqual([k for k, _ in self.calls], ["image.capabilities", "artifact.lookup",
                          "artifact.lookup", "image.budget", "image.edit"])
        self.assertEqual(self.calls[-1][1], dict(self.calls[-2][1]["arguments"], idempotency_key="original"))
        with self.assertRaises(client.ImageClientError):
            self.run_cli("--source-artifact-id", self.ref, "--ref-artifact-id", self.source)
        self.assertEqual(len(self.calls), 5)

    def test_lost_reference_receipt(self):
        flags = ("--ref-artifact-id", self.ref, "--ref-artifact-id", self.source)
        self.lost = True
        with self.assertRaises(client.ImageClientError):
            self.run_cli(*flags)
        self.assertEqual(self.calls[-1][1]["reference_artifact_ids"], [self.ref, self.source])
        self.reply["engine"] = "apimart"
        with self.assertRaises(client.ImageClientError):
            self.run_cli(*flags)
        self.reply["engine"] = "muse"
        self.assertEqual(self.run_cli(*flags), 0)
        self.assertEqual(sum(k == "image.create" for k, _ in self.calls), 1)
        with self.assertRaises(client.ImageClientError):
            self.run_cli("--ref-artifact-id", self.source, "--ref-artifact-id", self.ref)

    def test_late_edit_reply_cannot_replace_recovered_task(self):
        flags = ("--source-artifact-id", self.source)
        recovered = self.reply["task_id"]

        def respond(base, token, tool, args, **kwargs):
            result = self.call(base, token, tool, args, **kwargs)
            if tool == "image.edit":
                # A second process recovered the same key before create returned.
                self.assertEqual(self.run_cli(*flags), 0)
                result["task_id"] = "imgtask-ffffffffffffffff"
            return result

        with patch.object(client, "call_mcp_tool", side_effect=respond):
            with self.assertRaises(client.ImageClientError):
                self.run_cli(*flags)
        record = json.loads(next(self.root.rglob("*.json")).read_bytes())
        self.assertEqual(record["task"], recovered)
        self.assertEqual(set(record), {"digest", "task"})
        self.assertEqual(self.run_cli(*flags), 0)
        self.assertEqual(sum(k == "image.edit" for k, _ in self.calls), 1)

    def test_parallel_recoveries_only_accept_one_task(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        path = self.root / "original.json"
        path.write_text(json.dumps(dict(digest="fixture", task=None)))
        gate = Barrier(2)

        def pin(task):
            temporary = self.root / task
            temporary.write_text(json.dumps(dict(digest="fixture", task=task)))
            gate.wait(timeout=5)
            try:
                client._pin_muse_image_task(path, temporary, "fixture", task)
            except client.ImageClientError:
                return None
            return task

        with ThreadPoolExecutor(max_workers=2) as pool:
            winners = list(filter(None, pool.map(pin, [self.reply["task_id"], "imgtask-ffffffffffffffff"])))
        self.assertEqual(winners, [json.loads(path.read_bytes())["task"]])

    def test_unavailable_and_invalid_input(self):
        for flags in (("--resolution", "2k"), ("--seed", "0"), ("--source-artifact-id", "latest"),
                      ("--image", "lake.webp"), ("--model", "muse-image-2-ext")):
            with self.subTest(flags=flags), self.assertRaises(client.ImageClientError):
                self.run_cli(*flags)
        self.assertFalse(self.calls)
        self.model["available"] = False
        with self.assertRaises(client.ImageClientError):
            self.run_cli()
        self.model["available"] = True
        self.engine.pop("max_reference_images")
        with self.assertRaises(client.ImageClientError):
            self.run_cli("--ref-artifact-id", self.ref)
        self.assertTrue(all(name == "image.capabilities" for name, _ in self.calls))

    def test_nonfree_and_changed_quote(self):
        for change in (dict(status="estimated", points="7", items=[dict(source="muse", amount="7", unit="credit")]),
                       dict(status="unknown", reason="rate_unknown", items=[dict(source="muse", amount=None, unit=None)]),
                       dict(basis=dict(count=1, engine="muse", model="muse-image-2", aspect_ratio="16:9",
                                       action="edit", reference_count=0))):
            self.quote = change
            with self.assertRaises(client.ImageClientError):
                self.run_cli()
        self.assertFalse(list(self.root.rglob("*.json")))
        self.assertNotIn("image.create", [k for k, _ in self.calls])

    def test_first_poll_rejects_wrong_engine(self):
        self.reply.update(engine="apimart", status="completed")
        with self.assertRaisesRegex(client.ImageClientError, "渠道"):
            client.poll_task_completion("https://studio.invalid/mcp", "token", self.reply["task_id"],
                                        self.project, expected_engine="muse")
        self.assertEqual(len(self.calls), 1)
