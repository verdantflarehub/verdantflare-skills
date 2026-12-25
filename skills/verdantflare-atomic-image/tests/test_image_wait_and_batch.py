import argparse
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import image_client  # noqa: E402


class TestImageClientWaitAndBatch(unittest.TestCase):
    def setUp(self):
        records = patch.object(image_client, "record_outputs")
        records.start()
        self.addCleanup(records.stop)

    def test_poll_uses_image_wait_and_skips_extra_result_call(self) -> None:
        calls: list[str] = []

        def fake_call(base_url, token, name, arguments, timeout=60.0):
            calls.append(name)
            if name == "image.wait":
                return {
                    "task_id": "imgtask-1",
                    "status": "completed",
                    "timed_out": False,
                    "duration_seconds": 12.3,
                    "artifact_id": "vfa1_01900000-0000-7000-8000-000000000001",
                    "result": {
                        "task_id": "imgtask-1",
                        "artifact_id": "vfa1_01900000-0000-7000-8000-000000000001",
                        "outputs": [dict(artifact_id="vfa1_01900000-0000-7000-8000-000000000001", sha256="a"*64, size_bytes=123)],
                        "sha256": "a"*64,
                        "size_bytes": 123,
                    },
                }
            raise AssertionError(f"Unexpected MCP tool call: {name}")

        with patch.object(image_client, "call_mcp_tool", side_effect=fake_call):
            res = image_client.poll_task_completion(
                base_url="https://studio.example.com/mcp",
                token="tok",
                task_id="imgtask-1",
                project_id="019a0000-0000-7000-8000-000000000001",
                timeout=30.0,
            )

        self.assertEqual(calls, ["image.wait"])
        self.assertEqual(res["artifact_id"], "vfa1_01900000-0000-7000-8000-000000000001")
        self.assertEqual(res["outputs"][0]["size"], 123)

    def test_poll_falls_back_to_status_when_wait_unregistered(self) -> None:
        calls: list[str] = []

        def fake_call(base_url, token, name, arguments, timeout=60.0):
            calls.append(name)
            if name == "image.wait":
                raise image_client.ImageClientError("MCP 工具 image.wait 调用失败 (HTTP 404): tool not registered")
            if name == "image.status":
                return {"task_id": "imgtask-2", "status": "completed", "artifact_id": "vfa1_01900000-0000-7000-8000-000000000002"}
            if name == "image.result":
                return {"task_id": "imgtask-2", "artifact_id": "vfa1_01900000-0000-7000-8000-000000000002", "sha256": "b"*64, "size_bytes": 42}
            raise AssertionError(f"Unexpected tool: {name}")

        with patch.object(image_client, "call_mcp_tool", side_effect=fake_call):
            res = image_client.poll_task_completion(
                base_url="https://studio.example.com/mcp",
                token="tok",
                task_id="imgtask-2",
                project_id="019a0000-0000-7000-8000-000000000001",
                timeout=30.0,
                poll_interval=0.01,
            )

        self.assertEqual(calls, ["image.wait", "image.status", "image.result"])
        self.assertEqual(res["artifact_id"], "vfa1_01900000-0000-7000-8000-000000000002")

    def test_generate_batch_runs_tasks_concurrently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "batch.json"
            manifest.write_text(
                json.dumps([{"prompt": f"p{i}", "filename": f"img_{i}.png"} for i in range(4)]),
                encoding="utf-8",
            )

            def fake_generate(item_args):
                time.sleep(0.15)
                return 0

            ns = argparse.Namespace(
                manifest=str(manifest),
                prompts=[],
                project_id="019a0000-0000-7000-8000-000000000001",
                engine=None,
                model="",
                aspect_ratio="16:9",
                resolution=None,
                upscale=None,
                quality=None,
                background="auto",
                budget_limit=None,
                channel_account_id="",
                image="",
                source_artifact_id="",
                ref_images=[],
                output_dir=tmp,
                concurrency=4,
                timeout=60.0,
                rate_rating=None,
                rate_reason="",
            )
            t0 = time.monotonic()
            with patch.object(image_client, "cmd_generate", side_effect=fake_generate):
                rc = image_client.cmd_generate_batch(ns)
            elapsed = time.monotonic() - t0

        self.assertEqual(rc, 0)
        self.assertLess(elapsed, 0.5, f"Expected concurrent execution, took {elapsed:.2f}s")


if __name__ == "__main__":
    unittest.main()
