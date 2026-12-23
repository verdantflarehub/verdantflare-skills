import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import video_client as cli
from shot_yaml import bind_imports, compile_yaml


class ShotYamlTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "Assets" / "试戏.Shot.yaml"
        self.path.parent.mkdir()
        self.image = self.root / "首帧.jpeg"
        self.image.write_bytes(b"fixture")
        self.project = "01900000-0000-7000-8000-000000000001"
        self.art = "art_" + "a" * 32
        receipts = self.root / "mcp-imports"
        receipts.mkdir()
        (receipts / (self.art + ".json")).write_text(json.dumps({
            "video_artifact_id": self.art, "project_id": self.project,
            "sha256": hashlib.sha256(self.image.read_bytes()).hexdigest()
        }))
        times = [0, 1.25, 2.25, 3.125, 4.25, 5.25, 6.5, 8]
        self.shot = {
            "generation": {"mode": "i2va", "model": "Seedance 2.6", "duration": 8,
                           "fps": 24, "size": [1280, 720], "generate_audio": True},
            "references": {"images": [{"asset": "../首帧.jpeg", "role": "first_frame"}]},
            "director": {"scene": "B01 至 B03 演奏。B04 起，绣线收紧。", "sound": "琵琶独奏",
                         "continuous_shot": False,
                         "beats": [{"id": f"B{i+1:02}", "time": [a, b], "action": "抬眼",
                                    "camera": {"angle": "与琴面成 10°", "is_moving": False}}
                                   for i, (a, b) in enumerate(zip(times, times[1:]))]}}
        beats = self.shot["director"]["beats"]
        beats[4]["sound"] = "止弦"
        beats[5]["action"] = "三层银针悬停"
        beats[6]["vfx"] = "第 168–175 帧瞳边暗红"

    def compile(self):
        self.path.write_text(yaml.safe_dump(self.shot, allow_unicode=True), encoding="utf-8")
        return compile_yaml(self.path)

    def test_timing_and_direction(self):
        r = self.compile()
        self.assertEqual((r["route"], r["model"], r["mode"]), ("jimeng", "seedance_2_6", "image_to_video"))
        self.assertEqual(r["prompt"].count("硬切"), 7)
        for word in ["0–3.125秒", "3.125秒起", "与琴面成 10°", "固定机位", "止弦",
                     "5.25–6.5秒", "三层银针悬停", "7.00–7.33秒瞳边暗红"]:
            self.assertIn(word, r["prompt"])
        self.assertEqual(r, compile_yaml(self.path))

    def test_continuous_and_flash(self):
        self.shot["director"]["continuous_shot"] = True
        self.shot["generation"].update(mode="t2va", model="seedance_2_6_flash")
        self.shot["references"] = {}
        r = self.compile()
        self.assertNotIn("硬切", r["prompt"])
        self.assertIn("一镜到底", r["prompt"])

    def test_reject_invalid(self):
        for key, value in [("model", "unknown"), ("duration", 10), ("mode", "fl2va"),
                           ("size", [1000, 720]), ("fps", 0), ("generate_audio", False)]:
            with self.subTest(key=key), patch.dict(self.shot["generation"], {key: value}):
                with self.assertRaises(ValueError):
                    self.compile()
        self.shot["director"]["beats"][2]["time"][0] = 2
        with self.assertRaisesRegex(ValueError, "beat 3"):
            self.compile()

    def test_binding(self):
        assets = self.compile()["assets"]
        self.assertEqual(bind_imports(self.path, assets, self.project, self.root)["images"],
                         [self.art + "=first_frame"])
        with self.assertRaises(ValueError):
            bind_imports(self.path, assets, "other", self.root)
        self.image.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            bind_imports(self.path, assets, self.project, self.root)

    def test_preflight_only(self):
        self.compile()
        args = cli.make_parser().parse_args(["generate", "--shot", str(self.path), "--preflight-only",
                                             "--project-id", self.project])
        inventory = {"capabilities": {}, "create_tool": "video.create", "tools": ["video.preflight"]}
        with patch.object(cli, "check_mcp_tools", return_value=inventory), \
                patch.object(cli, "select_route", return_value=("jimeng", "seedance_2_6", {})), \
                patch.object(cli, "tool_schema"), patch.object(cli, "validate_tool"), \
                patch.object(cli, "validate_capability"), patch.object(cli, "_save_mcp_attempt") as save, \
                patch.object(cli, "_call_inventory_tool", return_value={"can_submit": True}) as call:
            result = cli.generate_mcp(SimpleNamespace(state_dir=self.root), args)
            self.assertEqual(call.call_count, 1)
            self.assertEqual(call.call_args.args[2], "video.preflight")
            self.assertEqual(result["request"]["prompt"], compile_yaml(self.path)["prompt"])
            self.assertNotIn("idempotency_key", result["request"])
            save.assert_not_called()

    def test_submit_uses_same_prompt_only_after_admission(self):
        expected = self.compile()
        config = SimpleNamespace(state_dir=self.root)
        inventory = {"capabilities": {}, "create_tool": "video.create", "tools": ["video.preflight"]}

        def submit():
            args = cli.make_parser().parse_args(["generate", "--shot", str(self.path),
                                                 "--project-id", self.project, "--idempotency-key", "shot-test"])
            return cli.generate_mcp(config, args)

        with patch.object(cli, "check_mcp_tools", return_value=inventory), \
                patch.object(cli, "select_route", return_value=("jimeng", "seedance_2_6", {})), \
                patch.object(cli, "tool_schema"), patch.object(cli, "validate_tool"), \
                patch.object(cli, "validate_capability"), patch.object(cli, "_call_inventory_tool") as call:
            call.return_value = {"can_submit": False}
            with self.assertRaises(cli.ClientError):
                submit()
            self.assertEqual(call.call_count, 1)
            call.reset_mock()
            call.side_effect = [{"can_submit": True}, {"task_id": "video_task_" + "b" * 32, "status": "running"}]
            submit()
            submit()
            self.assertEqual([x.args[2] for x in call.call_args_list], ["video.preflight", "video.create"])
            self.assertEqual(call.call_args.args[3]["prompt"], expected["prompt"])

    def test_reference_modes(self):
        self.shot["generation"]["mode"] = "fl2va"
        self.shot["references"]["images"].append({"asset": "end.png", "role": "last_frame"})
        self.assertEqual(self.compile()["mode"], "first_last_frame_to_video")
        self.shot["generation"]["mode"] = "ref2va"
        self.shot["references"] = {"images": [{"asset": "look.png", "role": "identity"}]}
        self.assertEqual(self.compile()["mode"], "reference_to_video")

    def test_score_and_dialogue(self):
        self.shot["director"]["beats"][0]["sound"] = "重弹 A3。画外说「停」。"
        preview = self.compile()
        self.assertIn("画外说「停」", preview["prompt"])
        self.assertNotIn("重弹 A3", preview["prompt"])
        self.assertEqual(preview["edit_notes"][0]["notes"], ["重弹 A3"])
