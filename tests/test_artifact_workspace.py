"""Black-box workspace transfers through an isolated Studio protocol fixture."""
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid

SCRIPT = Path(__file__).resolve().parents[1] / "skills/verdantflare-atomic-artifact/scripts/artifact_transfer.py"
PROJECT, REV, UP, PNG, MP4, WAV = (f"01900000-0000-7000-8000-{i:012d}" for i in range(6))
BODIES = {PNG: b"image fixture", MP4: b"video fixture", WAV: b"audio fixture"}
TYPES = {PNG: "image/png", MP4: "video/mp4", WAV: "audio/wav"}
UPLOAD = "/v2/artifacts/uploads/" + UP + "/content"
IMPORT = dict(action="resolve", project_id=PROJECT, path="still.png", mime="image/png")


def download(version, name):
    return dict(action="download", project_id=PROJECT, revision_id=REV,
                artifact_id="vfa1_" + version, path=name)


def hit(version):
    return dict(status="hit", mime=TYPES[version], size=len(BODIES[version]),
                sha256=hashlib.sha256(BODIES[version]).hexdigest(), artifact_id="vfa1_" + version)


def tool(name, *branches):
    schemas = []
    for mode, names in branches:
        fields = {key: {} for key in names.split()}
        if mode:
            fields["mode"] = {"const": mode}
        schemas.append(dict(properties=fields, required=list(fields)))
    return {"name": name, "inputSchema": {"oneOf": schemas}}


TOOLS = [
    tool("artifact.lookup", (None, "project_id artifact_id"), (None, "project_id sha256 size")),
    tool("artifact.read", ("download", "project_id revision_id artifact_id")),
    tool("artifact.write", ("prepare_media", "project_id write_id mime size sha256"),
         ("commit_media", "project_id upload_id")),
]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, data=b""):
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        s = self.server
        if (self.path != "/mcp" or self.headers.get("Authorization") != "Bearer " + s.token
                or "X-User-Id" in self.headers or "X-Organization-Id" in self.headers):
            return self.reply(403)
        rpc = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if rpc["method"] == "tools/list":
            entries = [{"name": n} for n in ("studio.discover_tools", "studio.invoke_tool")] if s.lite else s.tools
            result = {"tools": entries}
        else:
            name, args = rpc["params"]["name"], rpc["params"]["arguments"]
            s.routes.append(name)
            if name == "studio.discover_tools":
                tools = [t for t in s.tools if t["name"] == args["name"]]
                data = dict(total=len(tools), tools=tools)
            else:
                if s.lite:
                    if name != "studio.invoke_tool":
                        return self.reply(400)
                    name, args = args["name"], args["arguments"]
                s.calls.append((name, args))
                if args.get("project_id") != PROJECT:
                    return self.reply(403)
                if name == "artifact.lookup":
                    data = hit(PNG) if s.done else {"status": "miss"}
                elif name == "artifact.write" and args["mode"] == "prepare_media":
                    data = dict(status="prepared", upload_id=UP, content_path=UPLOAD)
                elif name == "artifact.write" and args["mode"] == "commit_media":
                    s.done = True
                    data = hit(PNG)
                    if s.lost:
                        s.lost = False
                        return self.reply(503)
                elif name == "artifact.read":
                    ver = args["artifact_id"][5:]
                    target = (f"/v2/artifacts/{ver}/content?store_id={UP}&artifact_id={REV}"
                              f"&project_id={PROJECT}&project_revision_id={REV}")
                    data = dict(hit(ver), content_path=target)
                else:
                    return self.reply(400)
            result = dict(structuredContent=data, isError=s.failed)
        payload = dict(jsonrpc="2.0", result=result, id=rpc["id"] if not s.wrong_id else "other")
        self.reply(200, json.dumps(payload).encode())

    def do_PUT(self):
        if self.path != UPLOAD or self.headers.get("Authorization") != "Bearer " + self.server.token:
            return self.reply(403)
        self.server.puts.append(self.rfile.read(int(self.headers["Content-Length"])))
        self.reply(200)

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer " + self.server.token:
            return self.reply(403)
        version = self.path.split("/")[3]
        self.server.gets.append(version)
        if version == self.server.redirect:
            self.send_response(302)
            self.send_header("Location", "/forbidden")
            self.end_headers()
            return
        self.reply(200, BODIES[version])


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "still.png").write_bytes(BODIES[PNG])
        self.s = s = HTTPServer(("127.0.0.1", 0), Handler)
        s.lite = s.done = s.lost = s.failed = s.wrong_id = False
        s.redirect = None
        s.tools = list(TOOLS)
        s.gets, s.puts, s.routes, s.calls = [], [], [], []
        s.token = uuid.uuid4().hex
        thread = threading.Thread(target=s.serve_forever, args=(.03,), daemon=True)
        thread.start()
        self.addCleanup(s.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(s.shutdown)

    def invoke(self, jobs, *, approve=False, ok=True):
        (self.root / "job.json").write_text(json.dumps(jobs))
        env = dict(os.environ, STUDIO_MCP_URL=f"http://127.0.0.1:{self.s.server_port}/mcp",
                   STUDIO_MCP_BEARER_TOKEN=self.s.token)
        cmd = [sys.executable, "-I", "-B", str(SCRIPT), "--input", "job.json"]
        proc = subprocess.run(cmd + (["--allow-import"] if approve else []), env=env, cwd=self.root,
                              capture_output=True, text=True, timeout=20)
        self.assertNotIn(self.s.token, proc.stdout + proc.stderr)
        self.assertEqual(proc.returncode, 0 if ok else 1, proc.stderr + proc.stdout)
        return json.loads(proc.stdout)

    def test_discovery_import_lost_commit_rename(self):
        self.s.lite = self.s.lost = True
        self.invoke(IMPORT, approve=True, ok=False)
        (self.root / "still.png").rename(self.root / "other.png")
        again = dict(IMPORT, path="other.png")
        first = self.invoke(again, approve=True)
        self.assertEqual(first["completed"][0]["artifact_id"], "vfa1_" + PNG)
        self.assertEqual(self.invoke(again), first)
        self.assertEqual(self.s.puts, [BODIES[PNG]])
        self.assertEqual(set(self.s.routes), {"studio.discover_tools", "studio.invoke_tool"})
        self.assertEqual(self.s.calls[-1][1], dict(project_id=PROJECT, artifact_id="vfa1_" + PNG))

    def test_direct_batch_partial_replay_and_repair(self):
        self.s.redirect = WAV
        jobs = [download(MP4, "clip.mp4"), download(WAV, "voice.wav")]
        partial = self.invoke(jobs, ok=False)
        self.assertEqual((partial["failed_index"], len(partial["completed"])), (1, 1))
        self.assertFalse((self.root / "voice.wav").exists())
        self.s.redirect = None
        (self.root / "clip.mp4.json").unlink()
        result = self.invoke(jobs)
        self.assertEqual(self.s.gets, [MP4, WAV, WAV])
        self.assertEqual(set(self.s.routes), {"artifact.read"})
        for item, version in zip(result["completed"], (MP4, WAV)):
            self.assertEqual((self.root / item["path"]).read_bytes(), BODIES[version])
            meta = json.loads((self.root / item["sidecar"]).read_bytes())
            self.assertEqual(meta, {k: hit(version)[k] for k in ("sha256", "size", "artifact_id")})

    def test_denied_and_missing_capabilities(self):
        self.invoke(IMPORT, ok=False)
        self.assertEqual(len(self.s.calls), 1)
        self.s.calls.clear()
        self.s.tools = [t for t in self.s.tools if t["name"] != "artifact.write"]
        self.invoke([download(MP4, "a.mp4"), IMPORT], approve=True, ok=False)
        self.assertFalse(self.s.calls)
        denied = self.invoke(dict(download(WAV, "b.wav"), project_id=REV), ok=False)
        self.assertEqual(denied["error"], "studio_http_403")
        self.assertFalse(self.s.gets or self.s.puts)

    def test_reject_mixed_scope_paths_and_hidden_arguments(self):
        a = download(MP4, "a.mp4")
        for job in (dict(a, world_draft_id=REV), dict(a, path="../escape"), dict(a, url="bad"),
                    [a, dict(a, path="a.mp4.json")], dict(a, artifact_id="old")):
            self.invoke(job, ok=False)
        self.assertFalse(self.s.calls)

    def test_batch_preflight_rejects_changed_source_before_writes(self):
        bad = dict(IMPORT, confirmed_sha256="0" * 64)
        result = self.invoke([download(WAV, "voice.wav"), bad], approve=True, ok=False)
        self.assertEqual(result["failed_index"], 1)
        self.assertFalse(self.s.calls or self.s.puts or self.s.gets)
        self.invoke([download(WAV, "dir"), download(MP4, "dir/clip.mp4")], ok=False)
        self.assertFalse(self.s.calls)

    def test_rpc_errors_stop(self):
        self.s.wrong_id = True
        self.invoke(IMPORT, approve=True, ok=False)
        self.s.wrong_id, self.s.failed = False, True
        self.invoke(IMPORT, approve=True, ok=False)
        self.assertFalse(self.s.puts)
        self.assertFalse((self.root / "still.png.json").exists())
