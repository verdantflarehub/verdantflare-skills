#!/usr/bin/env python3
"""verdantflare-atomic-image 技能与客户端自动化测试套件。"""

import subprocess
import struct
import zlib
import hashlib
import json
import os
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import unittest

ROOT_DIR = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT_DIR / "skills" / "verdantflare-atomic-image"
SCRIPTS_DIR = SKILL_DIR / "scripts"
TEST_PROJECT_ID = "0199c6d3-6d00-7a21-8b4c-123456789abc"
sys.path.insert(0, str(SCRIPTS_DIR))

import image_client


REV = TEST_PROJECT_ID[:-1] + "d"
IDS = ["vfa1_" + TEST_PROJECT_ID[:-1] + n for n in "12"]


def png(color):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    return (bytes.fromhex("89504e470d0a1a0a") +
            chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress((bytes(1) + bytes([color]) * 192) * 64)) + chunk(b"IEND", b""))


FILES = {key: png(n) for n, key in enumerate(IDS)}


def info(key):
    return dict(artifact_id=key, size=len(FILES[key]), sha256=hashlib.sha256(FILES[key]).hexdigest())


def target(key):
    return (f"/v2/artifacts/{key[5:]}/content?store_id={REV}&artifact_id={TEST_PROJECT_ID}"
            f"&project_id={TEST_PROJECT_ID}&project_revision_id={REV}")


class MockImageServerHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data):
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.server.gets.append(self.path)
        for key in IDS:
            if self.path == target(key):
                return self.reply(FILES[key])
        self.send_error(403)

    def do_POST(self):
        if self.path != "/mcp" or self.headers.get("Authorization") != "Bearer fixture":
            self.server.denied.append(self.path)
            return self.send_error(403)
        rpc = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if rpc["method"] == "tools/list":
            schema = dict(properties=dict(project_id={}, revision_id={}, artifact_id={}, mode=dict(const="download")))
            result = dict(tools=[dict(name=name, inputSchema=schema) for name in (
                "image.create", "image.edit", "image.wait", "image.result", "artifact.read", "artifact.lookup")])
        else:
            name, args = rpc["params"]["name"], rpc["params"]["arguments"]
            self.server.calls.append((name, args))
            if name in ("image.create", "image.edit"):
                data = dict(status="queued", task_id=name)
            elif name in ("image.wait", "image.result"):
                data = dict(status="completed", task_id=args["task_id"], project_id=TEST_PROJECT_ID)
                if name == "image.result":
                    data["outputs"] = [info(IDS[int(args["task_id"] == "image.edit")])]
            else:
                key = args["artifact_id"]
                data = dict(status="hit", mime="image/png", **info(key))
                if name == "artifact.read":
                    data["content_path"] = target(key)
            result = dict(structuredContent=data)
        self.reply(json.dumps(dict(jsonrpc="2.0", id=rpc["id"], result=result)).encode())


class TestVerdantflareImage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockImageServerHandler)
        cls.port = cls.server.server_port
        cls.server_thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join()

    def setUp(self):
        self.server.calls, self.server.gets, self.server.denied = [], [], []

    def test_skill_structure(self):
        """测试 Skill 目录与规范文件完整性。"""
        self.assertTrue(SKILL_DIR.is_dir(), f"Skill 目录不存在: {SKILL_DIR}")
        self.assertTrue((SKILL_DIR / "SKILL.md").is_file())
        self.assertTrue((SKILL_DIR / "agents" / "openai.yaml").is_file())
        self.assertTrue((SKILL_DIR / "references" / "00.common.rules.md").is_file())
        self.assertTrue((SKILL_DIR / "references" / "google.md").is_file())
        self.assertTrue((SKILL_DIR / "references" / "grok.md").is_file())
        self.assertTrue((SKILL_DIR / "references" / "moss-image.md").is_file())
        self.assertTrue((SKILL_DIR / "references" / "surface-quality.md").is_file())
        for entrypoint in ("01.t2i.entrypoint.md", "02.i2i-edit.entrypoint.md", "03.inpaint.entrypoint.md"):
            self.assertTrue((SKILL_DIR / "references" / entrypoint).is_file(), entrypoint)
        self.assertTrue((SKILL_DIR / "scripts" / "image_client.py").is_file())

        google_ref = (SKILL_DIR / "references" / "google.md").read_text(encoding="utf-8")
        for model_id in ("gemini-nano-banana-3", "nano3"):
            self.assertIn(model_id, google_ref)

        # 确保旧废弃技能已彻底删除
        old_skill = ROOT_DIR / "skills" / "verdantflare-image-codex"
        self.assertFalse(old_skill.exists(), "已废弃的 verdantflare-image-codex 目录不应存在")

    def test_skill_frontmatter(self):
        """检查 SKILL.md Frontmatter 名称与默认模型标记正确性。"""
        content = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: verdantflare-atomic-image", content)
        self.assertNotIn("name: verdantflare-image-codex", content)
        self.assertIn("GPT Image 2.6", content)
        self.assertIn("gpt-image-2.6-sunburst", content)
        ui_meta = (SKILL_DIR / "agents" / "openai.yaml").read_text(encoding="utf-8")
        self.assertIn("GPT Image 2.6", ui_meta)
        self.assertIn("gpt-image-2.6-sunburst", ui_meta)

    def test_env_parsing(self):
        """测试 .env 文件解析与哈希计算工具。"""
        with tempfile.NamedTemporaryFile("w+", delete=False) as f:
            f.write("# comment\nIMAGE_MCP_URL=https://example.com/image\nIMAGE_MCP_BEARER_TOKEN=\"secret123\"\n")
            f_path = Path(f.name)

        try:
            parsed = image_client.parse_env_file(f_path)
            self.assertEqual(parsed.get("IMAGE_MCP_URL"), "https://example.com/image")
            self.assertEqual(parsed.get("IMAGE_MCP_BEARER_TOKEN"), "secret123")
        finally:
            f_path.unlink()

        # 测试已知哈希
        data = b""
        self.assertEqual(
            image_client.calculate_sha256(data),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        )

    def test_end_to_end_mock_workflow(self):
        script = Path(os.environ.get("IMAGE_TEST_SCRIPT", SCRIPTS_DIR / "image_client.py")).resolve()
        env = dict(os.environ, STUDIO_MCP_URL=f"http://127.0.0.1:{self.port}/mcp",
                   STUDIO_MCP_BEARER_TOKEN="fixture", PYTHONUTF8="1")
        with tempfile.TemporaryDirectory() as work:
            def run(*args):
                result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-B", str(script), *args],
                                        cwd=work, env=env, capture_output=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

            for n, role in enumerate(("first_frame", "last_frame")):
                dest = Path(work) / (role + ".png")
                run("generate", "--prompt", role, "--project-id", TEST_PROJECT_ID,
                    "--idempotency-key", "unit-" + role, "--engine", ("codex", "gemini")[n],
                    "--aspect-ratio", "3:2", "--output", str(dest), "--revision-id", REV,
                    *(["--source-artifact-id", IDS[0]] if n else []))
                self.assertEqual(dest.read_bytes(), FILES[IDS[n]])
                self.assertEqual(json.loads(dest.with_suffix(".png.json").read_bytes()), info(IDS[n]))
            self.assertEqual(len(list(Path(work, ".tmp/image-receipts").glob("*.json"))), 2)
            self.assertEqual(self.server.denied, [])
            self.assertEqual(self.server.gets, list(map(target, IDS)))
            self.assertEqual([name for name, _ in self.server.calls],
                             ["image.create", "image.wait", "image.result", "artifact.read",
                              "artifact.lookup", "image.edit", "image.wait", "image.result", "artifact.read"])
            create, edit = (self.server.calls[i][1] for i in (0, 5))
            self.assertEqual((create["engine"], create["model"]), ("codex", "gpt-image-2.6-sunburst"))
            self.assertEqual((edit["engine"], edit["model"]), ("gemini", "gemini-nano-banana-3"))
            self.assertEqual(edit["source_artifact_id"], IDS[0])
            self.assertEqual(edit["aspect_ratio"], "3:2")
            for name, args in self.server.calls:
                if name == "artifact.read":
                    self.assertEqual(args["revision_id"], REV)
            dest.with_suffix(".png.json").unlink()
            run("download", "--artifact-id", IDS[1], "--project-id", TEST_PROJECT_ID,
                "--revision-id", REV, "-o", str(dest))
            self.assertEqual(json.loads(dest.with_suffix(".png.json").read_bytes()), info(IDS[1]))
            self.assertEqual(self.server.gets, list(map(target, IDS)))

    def test_inspect_image_bytes_and_resolution_checks(self):
        """测试 PNG/JPEG 头部宽高解析与 9:16 2K 规格偏差检测。"""
        png_1024x1536 = (
            b"\x89PNG\r\n\x1a\n"
            + (13).to_bytes(4, "big")
            + b"IHDR"
            + (1024).to_bytes(4, "big")
            + (1536).to_bytes(4, "big")
            + b"\x08\x02\x00\x00\x00"
        )
        info_png = image_client.inspect_image_bytes(png_1024x1536)
        self.assertEqual(info_png["mime_type"], "image/png")
        self.assertEqual(info_png["width"], 1024)
        self.assertEqual(info_png["height"], 1536)

        # ChatGPT 9:16 2k 实测退化为 1024x1536 (2:3)：应同时报画幅偏差与分辨率偏差
        warnings_chatgpt = image_client.check_resolution_and_aspect_ratio(
            1024, 1536, requested_aspect_ratio="9:16", requested_resolution="2k"
        )
        self.assertEqual(len(warnings_chatgpt), 2)
        self.assertTrue(any("画幅偏差" in w for w in warnings_chatgpt))
        self.assertTrue(any("分辨率偏差" in w for w in warnings_chatgpt))

        # Google 9:16 2k 实测退化为 768x1376 JPEG (1K)：应报分辨率偏差
        jpeg_768x1376 = (
            b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
            b"\xff\xc0\x00\x0b\x08"
            + (1376).to_bytes(2, "big")
            + (768).to_bytes(2, "big")
            + b"\x01\x01\x11\x00\xff\xd9"
        )
        info_jpg = image_client.inspect_image_bytes(jpeg_768x1376)
        self.assertEqual(info_jpg["mime_type"], "image/jpeg")
        self.assertEqual(info_jpg["width"], 768)
        self.assertEqual(info_jpg["height"], 1376)
        warnings_google = image_client.check_resolution_and_aspect_ratio(
            768, 1376, requested_aspect_ratio="9:16", requested_resolution="2k"
        )
        self.assertEqual(len(warnings_google), 1)
        self.assertIn("分辨率偏差", warnings_google[0])

        # Grok 9:16 2k 返回 1584x2816、Google 修复后返回 1536x2752、ChatGPT 修复后返回 941x1672：均无偏差告警
        for w_px, h_px, ar in ((1584, 2816, "9:16"), (1536, 2752, "9:16"), (941, 1672, "9:16"), (1254, 1254, "1:1")):
            self.assertEqual(
                image_client.check_resolution_and_aspect_ratio(
                    w_px, h_px, requested_aspect_ratio=ar, requested_resolution="2k"
                ),
                [],
            )


if __name__ == "__main__":
    unittest.main()
