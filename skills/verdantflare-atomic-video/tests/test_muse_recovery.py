import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
os.environ["VERDANTFLARE_VIDEO_TEST_MODE"] = "1"

from video_client import resume_mcp


class MuseRecoveryTests(unittest.TestCase):
    def test_muse_resume_stops_on_attention_stage(self):
        task = "video_task_" + "b" * 32
        for stage in ("muse_acceptance_unknown", "muse_collection_failed"):
            status = dict(video_task_id=task, task_id=task, status="running",
                          service="muse", project_id="project", stage=stage)
            with self.subTest(stage=stage), mock.patch(
                    "video_client.check_mcp_tools", return_value={"tools": ["video.status"]}), mock.patch(
                    "video_client._call_inventory_tool", return_value=status) as read, mock.patch(
                    "video_client.time.sleep", side_effect=AssertionError("unexpected polling")):
                self.assertEqual(resume_mcp(None, task, 1, 10), dict(status, needs_attention=True))
                self.assertEqual([c.args[2:] for c in read.call_args_list],
                                 [("video.status", {"video_task_id": task})])

    def test_explicit_muse_resume_rejects_wrong_initial_service(self):
        import video_client as client
        task = "video_task_" + "b" * 32
        for service in ("apimart", None):
            with self.subTest(service=service), mock.patch(
                    "video_client.mcp_status", return_value=dict(status="succeeded", service=service)), mock.patch(
                    "video_client.mcp_result") as result:
                with self.assertRaises(client.ProtocolError):
                    resume_mcp(None, task, 1, 10, route="muse")
                result.assert_not_called()

    def test_muse_resume_keeps_project_across_status_reads(self):
        import video_client as client
        task = "video_task_" + "b" * 32
        first = dict(video_task_id=task, status="running", service="muse", project_id="original")
        for project in (None, "", "other"):
            changed = dict(first, project_id=project, stage="muse_collection_failed")
            with self.subTest(project=project), mock.patch(
                    "video_client.mcp_status", side_effect=[first, changed]), mock.patch(
                    "video_client.time.sleep"), mock.patch("video_client.mcp_result") as result:
                with self.assertRaises(client.ProtocolError):
                    resume_mcp(None, task, 1, 10, route="muse")
                result.assert_not_called()

    def test_muse_resume_rechecks_channel_after_poll(self):
        import video_client as client
        task = "video_task_" + "b" * 32
        first = dict(video_task_id=task, status="running", stage="muse_running", service="muse", project_id="project")
        for service in ("apimart", None):
            with self.subTest(service=service), mock.patch(
                    "video_client.mcp_status", side_effect=[first, dict(first, status="succeeded", service=service)]), mock.patch(
                    "video_client.time.sleep"), mock.patch("video_client.mcp_result") as result:
                with self.assertRaises(client.ProtocolError):
                    resume_mcp(None, task, 1, 10)
                result.assert_not_called()

    def test_muse_resume_reads_only_same_task_and_fixed_version(self):
        import video_client as client
        task = "video_task_" + "b" * 32
        status = dict(video_task_id=task, status="succeeded", project_id="project", service="muse")
        result = dict(status, task_id=task, artifact_id="vfa1_01934567-1234-7123-8123-123456789abc",
                      media=dict(sha256="a" * 64, size=128, mime="video/mp4"))
        inventory = {"tools": ["video.status", "video.result"]}
        for change in ({}, dict(task_id="other"), dict(project_id="other"), dict(artifact_id="latest"),
                       dict(service="apimart"), dict(service=None),
                       dict(download_url="https://example.invalid/file")):
            with self.subTest(change=change), mock.patch(
                    "video_client.check_mcp_tools", return_value=inventory), mock.patch(
                    "video_client._call_inventory_tool", side_effect=[status, dict(result, **change)]) as read:
                if change:
                    with self.assertRaises((client.ClientError, client.ProtocolError)):
                        resume_mcp(None, task, 1, 10)
                else:
                    self.assertEqual(resume_mcp(None, task, 1, 10), result)
                self.assertEqual([call.args[2:] for call in read.call_args_list],
                                 [(name, {"video_task_id": task}) for name in inventory["tools"]])
