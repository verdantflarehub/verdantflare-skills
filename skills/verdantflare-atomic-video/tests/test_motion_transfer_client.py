from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
from test_regenerate_2k_client import h3_local_inventory
import test_video_client_fal
from video_client import check_mcp_tools, make_parser, motion_transfer_mcp, resume_mcp, MCPToolError, ProtocolError


class MotionTransferClientTest(unittest.TestCase):
    def test_motion_only_inventory(self):
        tools = [{"name": name, "inputSchema": {}} for name in (
            "video.preflight", "video.motion_transfer", "video.status", "video.result",
        )]
        with patch("video_client._mcp_json_request", return_value={"tools": tools}):
            inventory = check_mcp_tools(None, motion_transfer=True)
        self.assertIsNone(inventory["create_tool"])
        self.assertIn("video.motion_transfer", inventory["tools"])

    def test_preflight_routes_submission_and_resume(self):
        inventory = h3_local_inventory()
        inventory["tools"].append("video.motion_transfer")
        properties = inventory["schemas"]["video.preflight"]["properties"]
        properties.update({key: {"type": "string"} for key in (
            "operation", "environment_mode", "audio_mode", "quality_preset",
        )})
        inventory["schemas"]["video.motion_transfer"] = {
            "type": "object",
            "properties": {**properties, "idempotency_key": {"type": "string"}},
        }
        args = make_parser().parse_args([
            "motion-transfer", "--project-id", "dev", "--idempotency-key", "motion-a",
            "--source-artifact-id", "vfa1_01900000-0000-7000-8000-000000000001", "--character-image-artifact-id", "vfa1_01900000-0000-7000-8000-000000000002",
            "--prompt", "Follow the reference motion", "--preflight-only",
        ])
        task_id = "hmt-20261211000000-0001"
        result = {"task_id": task_id, "status": "succeeded",
                  "artifact_id": "vfa1_01900000-0000-7000-8000-000000000003",
                  "comparison_artifact_id": "vfa1_01900000-0000-7000-8000-000000000004"}
        with tempfile.TemporaryDirectory() as temp, patch("video_client.check_mcp_tools", return_value=inventory), patch("video_client.call_mcp_tool") as call:
            config = test_video_client_fal.VideoClientFalTests().config(temp)
            call.side_effect = [{"can_submit": True}, {"can_submit": True}, {"task_id": task_id}]
            motion_transfer_mcp(config, args)
            args.preflight_only = False
            self.assertEqual(motion_transfer_mcp(config, args)["task_id"], task_id)
            for preflight in call.call_args_list[:2]:
                self.assertEqual(preflight.args[1], "video.preflight")
                self.assertEqual(preflight.args[2]["operation"], "motion_transfer")
            self.assertEqual(call.call_args.args[1], "video.motion_transfer")
            self.assertNotIn("operation", call.call_args.args[2])
            call.side_effect = [{"task_id": task_id, "status": "warming"}, {"task_id": task_id, "status": "succeeded"}, result]
            with patch("video_client.time.sleep"):
                self.assertEqual(resume_mcp(config, task_id, 1, 10), result)
            args.idempotency_key = "motion-b"
            for quote, expected in [
                ({"status": "failed", "error": {"code": "APP_STOPPED"}}, MCPToolError),
                ({"status": "unavailable"}, ProtocolError),
            ]:
                call.reset_mock()
                call.side_effect = [quote]
                with self.assertRaises(expected):
                    motion_transfer_mcp(config, args)
                call.assert_called_once()
                self.assertEqual(call.call_args.args[1], "video.preflight")
