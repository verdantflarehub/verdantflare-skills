import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import sys
import tempfile
import threading
import shutil
import subprocess
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/verdantflare-atomic-video/scripts"))
import video_client as client

DATA = b"synthetic decoded video"
PROJECT = "01900000-0000-7000-8000-000000000001"
REV = PROJECT[:-1] + "2"
ARTIFACT = "vfa1_" + PROJECT[:-1] + "3"
PATH = (f"/v2/artifacts/{ARTIFACT[5:]}/content?store_id={PROJECT}&artifact_id={REV}"
        f"&project_id={PROJECT}&project_revision_id={REV}")


class NativeMediaGateway(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        rpc = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/mcp" or self.headers.get("Authorization") != "Bearer test-session":
            return self.send_error(403)
        if rpc["method"] == "tools/list":
            result = dict(tools=[dict(name="artifact.read")])
        else:
            self.server.tools.append(rpc["params"])
            if (rpc["params"] != dict(name="artifact.read", arguments=dict(mode="download",
                    project_id=PROJECT, revision_id=REV, artifact_id=ARTIFACT)) or self.server.status == 403):
                return self.send_error(403)
            result = dict(structuredContent=dict(status="hit", artifact_id=ARTIFACT, size=len(DATA),
                mime="video/mp4", sha256=hashlib.sha256(DATA).hexdigest(), content_path=self.server.target))
        raw = json.dumps(dict(id=rpc["id"], jsonrpc="2.0", result=result)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.server.calls.append((self.path, self.headers.get("Authorization")))
        if self.server.status != 200:
            self.send_response(self.server.status)
            if self.server.status == 302:
                self.send_header("Location", "/unexpected-redirect")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", self.server.mime)
        self.send_header("Content-Length", str(len(self.server.payload)))
        self.end_headers()
        self.wfile.write(self.server.payload)


class FrameWorkflowGateway(NativeMediaGateway):
    task = "video_task_" + "b" * 32
    mode = "first_last_frame_to_video"

    def do_POST(self):
        if self.path != "/mcp" or self.headers.get("Authorization") != "Bearer test-session":
            return self.send_error(403)
        rpc = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        fields = ("project_id", "idempotency_key", "model", "route", "mode", "prompt", "references")
        if rpc["method"] == "tools/list":
            result = dict(tools=[dict(name=name, inputSchema=dict(properties={k: {} for k in fields}))
                          for name in ("video.capabilities", "video.create", "video.preflight",
                                       "video.status", "video.result", "artifact.read")])
        else:
            name, args = rpc["params"]["name"], rpc["params"]["arguments"]
            self.server.tools.append((name, args))
            media = dict(sha256=hashlib.sha256(self.server.payload).hexdigest(), size=len(self.server.payload))
            if name == "video.capabilities":
                data = dict(routes=[dict(route="jimeng", model="seedance_2_6", configured=True, modes=[self.mode])])
            elif name == "video.preflight":
                data = dict(can_submit=True, reference_mapping=args["references"])
            elif name == "video.create":
                data = dict(task_id=self.task, status="queued")
            elif name == "video.result":
                data = dict(task_id=self.task, status="succeeded", project_id=PROJECT, artifact_id=ARTIFACT, media=media)
            elif name == "artifact.read" and args == dict(
                    mode="download", project_id=PROJECT, revision_id=REV, artifact_id=ARTIFACT):
                data = dict(status="hit", mime="video/mp4", artifact_id=ARTIFACT, **media, content_path=PATH)
            else:
                return self.send_error(403)
            result = dict(structuredContent=data)
        raw = json.dumps(dict(jsonrpc="2.0", id=rpc["id"], result=result)).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(raw)


class FrameWorkflowTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires media tools")
    def test_reverse_pair_to_fixed_video_without_business_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clip.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=s=96x64:d=1",
                            "-an", "-c:v", "mpeg4", str(path)], check=True, timeout=20)
            server = ThreadingHTTPServer(("127.0.0.1", 0), FrameWorkflowGateway)
            server.calls, server.tools, server.status, server.mime = [], [], 200, "video/mp4"
            server.payload = path.read_bytes()
            path.unlink()
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                env = dict(os.environ, VERDANTFLARE_VIDEO_TEST_MODE="1", VERDANTFLARE_VIDEO_STATE_DIR=tmp,
                           STUDIO_MCP_URL=f"http://127.0.0.1:{server.server_port}/mcp",
                           STUDIO_MCP_BEARER_TOKEN="test-session")
                script = os.environ.get("VIDEO_TEST_SCRIPT", client.__file__)
                def run(*args):
                    proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c",
                        "import sys,runpy,pathlib;sys.path.insert(0,str(pathlib.Path(sys.argv[1]).parent));"
                        "sys.argv.pop(0);runpy.run_path(sys.argv[0],run_name='__main__')",
                        script, *args], cwd=tmp, env=env, capture_output=True, timeout=20)
                    self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
                    return json.loads(proc.stdout)
                first, last = ("vfa1_" + PROJECT[:-1] + suffix for suffix in ("4", "5"))
                for _ in range(2):
                    created = run("generate", "--project-id", PROJECT, "--route", "jimeng",
                                  "--model", "seedance_2_6", "--prompt", "fixture",
                                  "--image-ref", last + "=last_frame", "--image-ref", first + "=first_frame",
                                  "--idempotency-key", "one-order")
                    self.assertEqual(created["task_id"], server.RequestHandlerClass.task)
                calls = [(n, a) for n, a in server.tools if n != "video.capabilities"]
                self.assertEqual([n for n, _ in calls], ["video.preflight", "video.create"])
                self.assertEqual(calls[1][1], dict(calls[0][1], idempotency_key="one-order"))
                self.assertEqual(calls[0][1]["references"]["images"], [
                    dict(artifact_id=first, purpose="first_frame"), dict(artifact_id=last, purpose="last_frame")])
                for _ in range(2):
                    result = run("result", created["task_id"], "--project-id", PROJECT, "--revision-id", REV,
                                 "--output", str(path))
                    self.assertTrue(result["download"]["verified"])
                    self.assertEqual(path.read_bytes(), server.payload)
                    meta = path.with_suffix(".mp4.json")
                    self.assertEqual(json.loads(meta.read_bytes()), dict(artifact_id=ARTIFACT,
                        sha256=hashlib.sha256(server.payload).hexdigest(), size=len(server.payload)))
                    meta.unlink()
                self.assertEqual(server.calls, [(PATH, "Bearer test-session")])
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


class NativeVideoDownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), NativeMediaGateway)
        self.server.tools, self.server.target = [], PATH
        self.server.calls, self.server.status = [], 200
        self.server.payload, self.server.mime = DATA, "video/mp4"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
        self.config = client.MCPConfig(f"http://127.0.0.1:{self.server.server_port}/mcp", "test-session", self.root)
        env = patch.dict(os.environ, {"VERDANTFLARE_VIDEO_TEST_MODE": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.result = {"status": "succeeded", "video_task_id": "video_task_" + "b" * 32,
            "project_id": PROJECT, "artifact_id": ARTIFACT,
            "media": {"sha256": hashlib.sha256(DATA).hexdigest(), "size": len(DATA)}}
        self.output = self.root / "output.mp4"

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def download(self):
        return client.download_mcp_result(self.config, self.result, str(self.output), revision_id=REV)

    def test_same_origin_auth_digest_decode_and_reauthorization_on_reuse(self):
        with patch.object(client, "_validate_downloaded_video") as decode:
            self.assertTrue(self.download()["download"]["verified"])
            self.output.with_suffix(".mp4.json").unlink()
            self.assertTrue(self.download()["download"]["verified"])
            self.assertEqual(decode.call_count, 2)
        self.assertEqual(self.output.read_bytes(), DATA)
        self.assertEqual(self.server.calls, [(PATH, "Bearer test-session")])
        self.assertEqual(len(self.server.tools), 2)
        self.assertEqual(json.loads(self.output.with_suffix(".mp4.json").read_bytes())["artifact_id"], ARTIFACT)
        self.server.status = 403
        with self.assertRaises(client.ClientError):
            self.download()
        self.assertEqual(self.output.read_bytes(), DATA)

    def test_result_cannot_select_external_or_mismatched_download_path(self):
        for path in ("https://other.invalid" + PATH, PATH + "?token=secret", "/other", "//other.invalid" + PATH):
            with self.subTest(path=path):
                self.server.target = path
                with self.assertRaises(client.ClientError):
                    self.download()
        self.assertEqual(self.server.calls, [])
        self.assertFalse(self.output.exists())

    def test_native_or_missing_revision_never_transfers(self):
        for result, rev in ((self.result, None), (dict(self.result, artifact_id="art_old"), REV),
                            (dict(self.result, download_path="/artifacts/old/content"), REV)):
            with self.assertRaises(client.ClientError):
                client.download_mcp_result(self.config, result, str(self.output), revision_id=rev)
        self.assertEqual(self.server.tools, [])
        self.assertEqual(self.server.calls, [])

    def test_redirect_never_receives_token(self):
        self.server.status = 302
        with self.assertRaisesRegex(client.ClientError, "refusing to forward credentials"):
            self.download()
        self.assertEqual(self.server.calls, [(PATH, "Bearer test-session")])
        self.assertFalse(self.output.exists())

    def test_integrity_and_media_failures_never_publish(self):
        for change in ("digest", "length", "mime", "decode"):
            with self.subTest(change=change):
                self.server.payload, self.server.mime = DATA, "video/mp4"
                self.result["media"]["sha256"] = hashlib.sha256(DATA).hexdigest()
                if change == "digest":
                    self.result["media"]["sha256"] = "f" * 64
                elif change == "length":
                    self.server.payload = DATA + b"extra"
                elif change == "mime":
                    self.server.mime = "text/html"
                with patch.object(client, "_validate_downloaded_video", side_effect=client.ClientError("invalid video")):
                    with self.assertRaises(client.ClientError):
                        self.download()
                self.assertFalse(self.output.exists())

    def test_existing_different_file_is_preserved(self):
        self.output.write_bytes(b"user original")
        with patch.object(client, "_validate_downloaded_video"):
            with self.assertRaises(client.ClientError):
                self.download()
        self.assertEqual(self.output.read_bytes(), b"user original")


class ErrorStatusTests(unittest.TestCase):
    def test_structured_error_retains_safe_status_and_acceptance(self):
        error = {"code": "account_unavailable", "message": "Account cannot accept requests",
                 "source": "google", "accepted": None, "retryable": False, "http_status": 503}
        self.assertEqual(client.MCPToolError(error).error, error)
        for value in (True, "503", 99, 600):
            self.assertNotIn("http_status", client.safe_mcp_error({**error, "http_status": value}))
