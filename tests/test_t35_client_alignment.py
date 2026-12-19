from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

_SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "verdantflare-atomic-video" / "scripts" / "video_client.py"
if str(_SCRIPT.parent) not in sys.path:
    sys.path.insert(0, str(_SCRIPT.parent))
_SPEC = importlib.util.spec_from_file_location("video_client_t35", _SCRIPT)
video_client = importlib.util.module_from_spec(_SPEC)
sys.modules["video_client_t35"] = video_client
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(video_client)


class TestT35VideoClientAlignment(unittest.TestCase):
    def test_resume_default_poll_interval_is_2s(self) -> None:
        tid = "video_task_" + "a" * 32
        captured: dict[str, float] = {}

        def fake_resume(cfg, task_id, poll_interval, timeout):
            captured["poll_interval"] = poll_interval
            return {"task_id": task_id, "status": "succeeded"}

        with mock.patch.object(sys, "argv", ["video_client.py", "resume", tid]), \
             mock.patch.object(video_client, "load_mcp_config", return_value=mock.MagicMock()), \
             mock.patch.object(video_client, "resume_mcp", side_effect=fake_resume), \
             mock.patch("builtins.print"):
            video_client.main()

        self.assertEqual(captured.get("poll_interval"), 2)

    def test_resume_mcp_exits_immediately_on_needs_attention_without_resubmit(self) -> None:
        tid = "video_task_" + "b" * 32
        cfg = mock.MagicMock()
        status_calls = 0

        def fake_status(config, task_id):
            nonlocal status_calls
            status_calls += 1
            return {
                "task_id": task_id,
                "status": "running",
                "runtime_stage": "submission_unknown",
                "error": {"code": "submission_unknown", "message": "pending"},
            }

        with mock.patch.object(video_client, "mcp_status", side_effect=fake_status), \
             mock.patch.object(video_client.time, "sleep") as sleep_mock:
            out = video_client.resume_mcp(cfg, tid, poll_interval=2, timeout=30)

        self.assertEqual(status_calls, 1)
        sleep_mock.assert_not_called()
        self.assertTrue(out.get("needs_attention"))
        self.assertEqual(out.get("task_id"), tid)

    def test_resume_mcp_exits_immediately_on_auth_error_without_resubmit(self) -> None:
        tid = "video_task_" + "c" * 32
        cfg = mock.MagicMock()
        status_calls = 0

        def fake_auth_fail(config, task_id):
            nonlocal status_calls
            status_calls += 1
            raise video_client.ClientError("HTTP 401 Unauthorized: invalid token")

        with mock.patch.object(video_client, "mcp_status", side_effect=fake_auth_fail), \
             mock.patch.object(video_client.time, "sleep") as sleep_mock:
            with self.assertRaisesRegex(video_client.ClientError, "401 Unauthorized"):
                video_client.resume_mcp(cfg, tid, poll_interval=2, timeout=30)

        self.assertEqual(status_calls, 1)
        sleep_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
