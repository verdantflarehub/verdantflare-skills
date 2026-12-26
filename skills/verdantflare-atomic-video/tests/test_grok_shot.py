import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import grok_shot as g


class GrokShotTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "Shot.yaml"
        self.data = dict(id="s", subject="A", frame="B", beat="C", camera={"aspect":"9:16"},
                         video=dict(target="Grok Video", duration_s=2, timeline=[
                             dict(span_s=[0,1], line="等我", acting="smile"),
                             dict(span_s=[1,2], line=None, acting="wait", sound="rain")]))

    def compile(self, **kwargs):
        self.path.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf8")
        return g.compile_yaml(self.path, root=self.root, project="p", model="grok-imagine-video", **kwargs)

    def test_repeat_and_sound(self):
        with patch("socket.socket.connect",side_effect=AssertionError):
            a = self.compile()
            self.assertEqual(a,self.compile())
            self.assertEqual(a["request"]["mode"],"text_to_video")
            self.data["video"]["timeline"][1]["sound"]="wind"
            b = self.compile()
            self.assertEqual(a["request"]["prompt"].replace("rain","wind"),b["request"]["prompt"])

    def test_yaml_limits(self):
        for bad in ("a: 1\na: 2", "a: &a 1\nb: *a", "!!python/object:object {}", "["*18+"]"*18, "x"*262145):
            self.path.write_text(bad,encoding="utf8")
            with self.assertRaises(ValueError):
                g.load_shot(self.path)

    def test_model_and_shape(self):
        for delta in [dict(schema_version=2),dict(generation={}),dict(video=None),
                      dict(identity_ref="unknown"),dict(subject="x"*16001)]:
            with self.assertRaises(ValueError):
                g.render({**self.data,**delta},"grok-imagine-video") if "identity_ref" not in delta else g.compile_yaml(
                    self.write_identity(),root=self.root,project="p",model="grok-imagine-video")
        for field in ["audio_track","images","force_frame","target"]:
            data=copy.deepcopy(self.data)
            data["video"][field]="unsupported"
            with self.assertRaises(ValueError):
                g.render(data,"grok-imagine-video")

    def write_identity(self):
        self.path.write_text(json.dumps(dict(self.data,identity_ref="unknown")),encoding="utf8")
        return self.path

    def test_spans(self):
        for span in [[1.1,2],[0.9,2],[1,3],[1,1],[1,1.8]]:
            self.data["video"]["timeline"][1]["span_s"]=span
            with self.assertRaises(ValueError):
                self.compile()

    def test_assets(self):
        from PIL import Image
        for path in ["../other","absent","C:/bad"]:
            with self.assertRaises(ValueError):
                self.compile(first_frame=path)
        Image.new("RGB",(9,16)).save(self.root/"a.png")
        result=self.compile(first_frame="a.png")
        self.assertFalse(result["ready"])
        receipt=dict(artifact_id="vfa1_01900000-0000-7000-8000-000000000002",
                     size=(self.root/"a.png").stat().st_size, sha256=result["image_sha256"])
        self.assertTrue(self.compile(first_frame="a.png",receipt=receipt)["ready"])
        receipt["project_id"]="other"
        with self.assertRaises(ValueError):
            self.compile(first_frame="a.png",receipt=receipt)

    def test_online_budget_approval_and_retry(self):
        import contextlib
        import io
        from types import SimpleNamespace
        import video_client as client

        request = self.compile()["request"]
        selected = {"aspect_ratios": ["9:16"], "modes": ["text_to_video"]}
        inventory = dict(create_tool="video.create", capabilities={},
                         tools=["video.budget", "video.preflight", "video.create"])
        config = SimpleNamespace(state_dir=self.root)
        budget = dict(tool="video.create", status="unknown", points=None,
                      basis={"count": 1}, reason="no_rate",
                      items=[dict(source="grok", unit="credits", amount=None)])
        calls = []
        change_at_submission = False

        def call(config, name, params):
            calls.append((name, params))
            if name == "video.preflight":
                self.assertEqual(params, request)
                return dict(can_submit=True, resolved_output=request)
            if name == "video.budget":
                self.assertEqual(params, {"tool": "video.create", "arguments": request})
                if change_at_submission and [n for n, _ in calls].count(name) == 2:
                    budget.update(status="estimated", reason=None,
                                  items=[dict(source="grok", unit="USD", amount="0.50")])
                return dict(budget, estimated_at=f"2026-12-26T00:00:{len(calls):02d}Z")
            self.assertEqual(name, "video.create")
            self.assertEqual(params, dict(request, idempotency_key="once"))
            return dict(video_task_id="video_task_" + "a"*32, status="queued")

        def run(*options):
            argv = ["client", "grok-shot", str(self.path), "--project", "p",
                    "--root", str(self.root), *options]
            with patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()) as out, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                try:
                    g.cli(client)
                except SystemExit:
                    raise ValueError(err.getvalue()) from None
                return json.loads(out.getvalue())

        with contextlib.ExitStack() as stack:
            for name, value in dict(load_mcp_config=config, check_mcp_tools=inventory,
                                    select_route=("grok", request["model"], selected),
                                    tool_schema={}, validate_capability=None, validate_tool=None).items():
                stack.enter_context(patch.object(client, name, return_value=value))
            stack.enter_context(patch.object(client, "call_mcp_tool", side_effect=call))
            preview = run("--online")
            self.assertEqual(preview["budget"]["reason"], "no_rate")
            self.assertEqual([name for name, _ in calls], ["video.preflight", "video.budget"])
            submit = ["--submit-preview", preview["preview_sha256"], "--attempt", "once"]
            with self.assertRaisesRegex(ValueError, "one authorized attempt"):
                run(*submit)
            submit.append("--allow-one-charge")
            budget["points"] = "5"
            with self.assertRaisesRegex(ValueError, "stale preview"):
                run(*submit)
            budget["points"] = None
            budget["items"][0]["source"] = "other"
            with self.assertRaisesRegex(ValueError, "stale preview"):
                run(*submit)
            budget["items"][0]["source"] = "grok"
            self.assertNotIn("video.create", [name for name, _ in calls])
            calls.clear()
            change_at_submission = True
            with self.assertRaisesRegex(ValueError, "Grok terms changed"):
                run(*submit)
            self.assertNotIn("video.create", [name for name, _ in calls])
            self.assertFalse((self.root / "mcp-attempts").exists())
            change_at_submission = False
            budget.update(status="unknown", reason="no_rate",
                          items=[dict(source="grok", unit="credits", amount=None)])
            first = run(*submit)
            self.assertEqual(first["submission"], run(*submit)["submission"])
            self.assertEqual(sum(name == "video.create" for name, _ in calls), 1)
