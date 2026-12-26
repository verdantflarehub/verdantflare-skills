import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import video_client as client

class OperatorTaskIDs(unittest.TestCase):
    def test_status_and_result_recover_registered_operator_tasks(self):
        config=object()
        for prefix in ("vec","vls","hcs","hmt"):
            task=prefix+"-20261211083443-0111"
            with (self.subTest(prefix=prefix),
                  patch.object(client, "check_mcp_tools", return_value={"tools":["video.status","video.result"]}),
                  patch.object(client,"call_mcp_tool",return_value={"status":"succeeded","task_id":task,
                    "artifact_id":"vfa1_01900000-0000-7000-8000-000000000002"}) as call):
                client.mcp_status(config,task)
                call.assert_called_with(config,"video.status",{"video_task_id":task})
                client.mcp_result(config,task)
                call.assert_called_with(config,"video.result",{"video_task_id":task})
    def test_wrong_task_and_unarchived_output_stop(self):
        task = "video_task_" + "a"*32
        for result in (dict(task_id="other", status="succeeded"),
                       dict(task_id=task, status="succeeded", artifact_id="art_old")):
            with (patch.object(client, "check_mcp_tools", return_value={"tools": ["video.result"]}),
                  patch.object(client, "call_mcp_tool", return_value=result) as call,
                  self.assertRaises(client.ClientError)):
                client.mcp_result(object(), task)
            call.assert_called_once()

    def test_legacy_and_invalid_ids(self):
        self.assertEqual(client._validate_mcp_task_id("video_task_"+"a"*32),"video_task_"+"a"*32)
        for task in ("foreign-20261211083443-0111","vec-20261211083443-1","vec-20261211083443-0111/../x",""):
            with self.subTest(task=task), self.assertRaises(client.ClientError):client._validate_mcp_task_id(task)
