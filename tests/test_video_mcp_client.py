import base64
import hashlib
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/verdantflare-atomic-video/scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/verdantflare-atomic-video/tests"))
from mcp_fixture import schemas, fal_inventory
import video_client as client

REF = {key: f"01900000-0000-7000-8000-{index:012d}" for index, key in enumerate(
    ("store_id", "artifact_id", "version_id"), 1)}
PAYLOAD = b"\x89PNG\r\n\x1a\nfixture"
DIGEST = hashlib.sha256(PAYLOAD).hexdigest()
ARTIFACT = "vfa1_" + REF["version_id"]
TASK = "video_task_" + "b" * 32


class Gateway(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def send_json(self, body):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_POST(self):
        self.server.calls.append(("POST", self.path))
        if self.headers.get("Authorization") != "Bearer test-session":
            self.send_error(403)
            return
        rpc = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if rpc["method"] == "tools/list":
            tools = ["video.create", "video.status", "video.result", "video.capabilities", "artifact.read"]
            result = {"tools": [{"name": name, "inputSchema": schemas().get(name, {})} for name in tools]}
            result["tools"].append({"name": "artifact.lookup"})
        else:
            name, args = rpc["params"]["name"], rpc["params"]["arguments"]
            self.server.tool_calls.append((name, args))
            if name == "video.capabilities":
                data = {"default_route": "h3-sol", "default_model": "minimax-h3-ref2va", "routes": [{"route": "h3-sol", "model": "minimax-h3-ref2va", "configured": True,
                    "duration_seconds": {"minimum": 5, "maximum": 15}, "aspect_ratios": ["9:16"]}]}
            elif name == "artifact.lookup":
                data = dict(status="hit", mime="image/png", artifact_id=ARTIFACT, size=len(PAYLOAD), sha256=DIGEST)
            elif name == "video.create":
                data = {"task_id": TASK, "status": "queued"}
            else:
                data = {"task_id": TASK, "status": "succeeded"}
            result = {"structuredContent": data}
        self.send_json({"jsonrpc": "2.0", "id": rpc["id"], "result": result})

class VideoClientContractTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
        self.server.calls, self.server.tool_calls = [], []
        self.server.content_path = f"/v2/artifacts/{REF['version_id']}/content?store_id={REF['store_id']}&artifact_id={REF['artifact_id']}"
        self.server.payload, self.server.deny_download = PAYLOAD, False
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
        self.config = client.MCPConfig(f"http://127.0.0.1:{self.server.server_port}/mcp", "test-session", self.root)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def generate_args(self, *extra):
        return client.make_parser().parse_args(["generate", "--project-id", "demo", "--idempotency-key", "shot/v1",
            "--prompt", "A single shot", "--duration", "15", "--ratio", "9:16", "--image-ref", ARTIFACT + "=identity", *extra])

    def test_legacy_media_entrypoints_are_absent(self):
        with mock.patch.object(sys, "stderr"), self.assertRaises(SystemExit):
            client.make_parser().parse_args(["import", "--file", "legacy.mp4"])
        for method in ("_download_content_ref", "_chunk_import", "import_mcp_artifact", "_download_native_result"):
            self.assertFalse(hasattr(client, method))
        self.assertFalse(self.server.tool_calls)

    def test_unsupported_landscape_rejected_before_submission(self):
        with self.assertRaisesRegex(client.ClientError, "aspect_ratio is not supported"):
            client.generate_mcp(self.config, self.generate_args("--ratio", "16:9"))
        self.assertFalse(any(name == "video.create" for name, _ in self.server.tool_calls))
        self.assertFalse((self.root / "mcp-attempts").exists())

    def test_wan_mixed_refs_keep_order_and_run_quote_before_one_create(self):
        args = self.generate_args("--route", "higgsfield", "--model", "wan3_0", "--resolution", "480p",
            "--image-ref", "vfa1_01900000-0000-7000-8000-000000000004=wardrobe", "--video-ref", "vfa1_01900000-0000-7000-8000-000000000005=motion")
        inventory = {"tools": ["video.preflight"], "schemas": schemas(), "create_tool": "video.create", "capabilities": {"routes": [{
            "route": "higgsfield", "model": "wan3_0", "enabled": True, "configured": True,
            "duration_seconds": {"minimum": 2, "maximum": 30}, "aspect_ratios": ["9:16"],
            "modes": ["reference_to_video"], "resolutions": ["480p"],
            "reference_limits": {"images": 4, "videos": 1, "audios": 0}}]}}
        with mock.patch.object(client, "check_mcp_tools", return_value=inventory), mock.patch.object(
            client, "call_mcp_tool", side_effect=[{"quoted_credits": 15}, {"video_task_id": TASK}]) as call:
            client.generate_mcp(self.config, args)
            client.generate_mcp(self.config, args)
            self.assertEqual([c.args[1] for c in call.call_args_list], ["video.preflight", "video.create"])
            request = call.call_args_list[-1].args[2]
            self.assertEqual(request["mode"], "reference_to_video")
            self.assertEqual(request["resolution"], "480p")
            self.assertEqual([r["purpose"] for r in request["references"]["images"]], ["identity", "wardrobe"])
            self.assertEqual(len(request["references"]["videos"]), 1)

    def test_changed_and_unknown_attempts_do_not_resubmit(self):
        args = self.generate_args()
        inventory = client.check_mcp_tools(self.config)
        with mock.patch.object(client, "check_mcp_tools", return_value=inventory), mock.patch.object(
            client, "call_mcp_tool", side_effect=client.ClientError("connection lost")
        ) as call:
            with self.assertRaises(client.ClientError):
                client.generate_mcp(self.config, args)
            with self.assertRaisesRegex(client.ClientError, "unresolved"):
                client.generate_mcp(self.config, args)
            args.prompt = "Different shot"
            with self.assertRaisesRegex(client.ClientError, "different inputs"):
                client.generate_mcp(self.config, args)
            self.assertEqual(call.call_count, 1)

    def test_discovery_accepts_old_registered_generate_without_import(self):
        pages = [{"tools": [{"name": "video.status"}], "nextCursor": "page2"},
                 {"tools": [{"name": "video.result"}, {"name": "video.generate"}]}]
        with mock.patch.object(client, "_mcp_json_request", side_effect=pages):
            result = client.check_mcp_tools(self.config)
        self.assertEqual(result["create_tool"], "video.generate")
        self.assertIsNone(result["capabilities"])

    def test_default_generation_is_mcp_and_sd2_cannot_enter_legacy_s3(self):
        self.assertIsNone(self.generate_args().model)
        with mock.patch.object(sys, "argv", ["video_client.py", "generate", "--model", "verdantflare-sd2", "--prompt", "test"]), \
             mock.patch.object(client, "load_config", side_effect=AssertionError("legacy config accessed")), \
             mock.patch.object(sys, "stderr"):
            self.assertEqual(client.main(), 1)

    def test_grok_text_and_first_frame_use_host_model_without_h3_parameters(self):
        inventory={'create_tool':'video.create','schemas':schemas(),'tools':['video.preflight', 'video.create'], 'capabilities':{
            'default_route':'grok','default_model':'grok-imagine-video-1.5','routes':[{'route':'grok','model':'grok-imagine-video-1.5',
            'enabled':True,'configured':True,'duration_seconds':{'minimum':1,'maximum':15},
            'aspect_ratios':['16:9','9:16'],'modes':['text_to_video','image_to_video'],'resolutions':['480p','720p']}]}}
        for mode in ['text','image']:
            args=client.make_parser().parse_args(['generate','--project-id','demo','--idempotency-key',mode,
                '--prompt','Exact motion','--duration','1','--resolution','480p']+
                (['--image-ref',ARTIFACT+'=first_frame'] if mode=='image' else []))
            quote = {
                "can_submit": True,
                "resolved_output": {"mode": "image_to_video" if mode == "image" else "text_to_video",
                                    "duration_seconds": 1, "resolution": "480p", "aspect_ratio": "16:9"},
                "reference_mapping": {"images": [{"artifact_id": ARTIFACT, "purpose": "first_frame"}]},
            }
            with mock.patch.object(client,'check_mcp_tools',return_value=inventory), mock.patch.object(
                    client,'call_mcp_tool',side_effect=[quote, {'task_id':TASK,'status':'queued'}]) as submit:
                client.generate_mcp(self.config,args)
                self.assertEqual([c.args[1] for c in submit.call_args_list], ['video.preflight', 'video.create'])
                request=submit.call_args.args[2]
                self.assertEqual(request['model'],'grok-imagine-video-1.5')
                self.assertEqual(request['resolution'],'480p')
                self.assertNotIn('quality_profile',request)
                self.assertEqual(request['mode'],'image_to_video' if mode=='image' else 'text_to_video')
                if mode=='image': self.assertNotIn('aspect_ratio',request)

class VideoTitleCompatibilityTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = client.MCPConfig('https://studio.invalid/mcp', 'test-token', Path(self.temp.name))

    def inventory(self, title):
        inventory = fal_inventory()
        inventory['capabilities']['routes'][0]['route'] = 'h3-sol'
        inventory['create_supports_title'] = title
        return inventory

    def args(self, title):
        return client.make_parser().parse_args(['generate', '--project-id', 'demo', '--idempotency-key', 'shot/v1',
            '--route', 'h3-sol', '--prompt', 'Single shot', '--duration', '5', '--ratio', '9:16', '--image-ref', ARTIFACT+'=identity', '--title', title])

    def test_title_is_separate_and_replay_never_renames_or_resubmits(self):
        inventory = self.inventory(True)
        with mock.patch.object(client, 'check_mcp_tools', return_value=inventory), mock.patch.object(client, 'call_mcp_tool', return_value={'video_task_id':TASK, 'title':'纸船'}) as call:
            first = client.generate_mcp(self.config, self.args('纸船'))
            second = client.generate_mcp(self.config, self.args('另一个标题'))
            self.assertEqual(call.call_count, 1)
            self.assertEqual(call.call_args.args[2]['title'], '纸船')
            journal = json.loads(Path(first['attempt_path']).read_text(encoding='utf-8'))
            self.assertNotIn('title', journal['request'])
            self.assertEqual(journal['title_snapshot'], '纸船')
            self.assertEqual(second['title'], '纸船')

    def test_old_host_does_not_receive_unknown_title_and_reports_unsaved(self):
        inventory = self.inventory(False)
        with mock.patch.object(client, 'check_mcp_tools', return_value=inventory), mock.patch.object(client, 'call_mcp_tool', return_value={'video_task_id':TASK}) as call:
            result = client.generate_mcp(self.config, self.args('纸船'))
            self.assertNotIn('title', call.call_args.args[2])
            self.assertIn('not saved', result['title_warning'])

    def test_schema_discovery_follows_all_pages(self):
        pages = [{'tools':[{'name':'video.status'},{'name':'video.result'}], 'nextCursor':'next'},
                 {'tools':[{'name':'video.create','inputSchema':{'properties':{'title':{}}}}]}]
        with mock.patch.object(client, '_mcp_json_request', side_effect=pages):
            self.assertTrue(client.check_mcp_tools(self.config)['create_supports_title'])
