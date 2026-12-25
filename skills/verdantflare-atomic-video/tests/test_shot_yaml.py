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
from shot_yaml import bind_artifacts, compile_yaml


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
        self.art = "vfa1_" + self.project[:-1] + "2"
        self.info = dict(artifact_id=self.art, size=len(self.image.read_bytes()),
                         sha256=hashlib.sha256(self.image.read_bytes()).hexdigest())
        self.image.with_suffix(".jpeg.json").write_text(json.dumps(self.info))
        lookup = patch.object(cli, "verify_reference", side_effect=lambda c, i, *args: self.lookup(*args))
        self.verifier = lookup
        self.verify = lookup.start()
        self.addCleanup(lookup.stop)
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
        for key, value in [("model", "unknown"), ("duration", 10), ("mode", "unknown"),
                           ("size", [1000, 720]), ("fps", 0), ("generate_audio", False)]:
            with self.subTest(key=key), patch.dict(self.shot["generation"], {key: value}):
                with self.assertRaises(ValueError):
                    self.compile()
        self.shot["director"]["beats"][2]["time"][0] = 2
        with self.assertRaisesRegex(ValueError, "beat 3"):
            self.compile()

    def lookup(self, project, ident, kind):
        if project != self.project or ident != self.art or kind != "images":
            raise ValueError("invalid reference")
        return self.info

    def test_binding(self):
        assets = self.compile()["assets"]
        self.assertEqual(bind_artifacts(self.path, assets, self.project, self.lookup)["images"],
                         [self.art + "=first_frame"])
        with self.assertRaises(ValueError):
            bind_artifacts(self.path, assets, "other", self.lookup)
        self.image.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            bind_artifacts(self.path, assets, self.project, self.lookup)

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

    def test_single_frame_fl2va_submission(self):
        self.shot["generation"]["mode"] = "fl2va"
        self.compile()
        self.verifier.stop()
        inventory = {"capabilities": {}, "create_tool": "video.create", "tools": ["video.preflight", "artifact.lookup"]}
        with (patch.object(cli, "check_mcp_tools", return_value=inventory),
              patch.object(cli, "select_route", return_value=("jimeng", "seedance_2_6", {})),
              patch.object(cli, "tool_schema"), patch.object(cli, "validate_tool"),
              patch.object(cli, "validate_capability"), patch.object(cli, "_call_inventory_tool") as call):
            call.side_effect = [dict(self.info, status="hit", mime="image/jpeg"), {"can_submit": True}, {"task_id": "video_task_" + "d" * 32}]
            args = cli.make_parser().parse_args(["generate", "--shot", str(self.path),
                "--project-id", self.project, "--idempotency-key", "first-only"])
            cli.generate_mcp(SimpleNamespace(state_dir=self.root), args)
            self.assertEqual([c.args[2] for c in call.call_args_list], ["artifact.lookup", "video.preflight", "video.create"])
            self.assertEqual(call.call_args_list[0].args[3], dict(project_id=self.project, artifact_id=self.art))
            for c in call.call_args_list[1:]:
                self.assertEqual(c.args[3]["mode"], "first_last_frame_to_video")
                self.assertEqual(c.args[3]["references"]["images"],
                                 [dict(artifact_id=self.art, purpose="first_frame")])

            self.shot["references"]["images"].append(dict(asset="missing.jpg", role="last_frame"))
            self.compile()
            call.reset_mock()
            call.side_effect = [dict(self.info, status="hit", mime="image/jpeg")]
            args = cli.make_parser().parse_args(["generate", "--shot", str(self.path),
                "--project-id", self.project, "--idempotency-key", "explicit-end"])
            with self.assertRaisesRegex(cli.ClientError, "missing local original"):
                cli.generate_mcp(SimpleNamespace(state_dir=self.root), args)
            self.assertEqual([c.args[2] for c in call.call_args_list], ["artifact.lookup"])

    def test_fl2va_role_binding(self):
        self.shot["generation"]["mode"] = "fl2va"
        first = self.shot["references"]["images"][0]
        last = {"asset": "end.png", "role": "last_frame"}
        single = self.compile()
        self.assertEqual(single["mode"], "first_last_frame_to_video")
        self.assertNotIn("尾帧", single["prompt"])
        self.assertNotIn("warnings", single)
        self.shot["references"]["images"] = [last, first]
        both = self.compile()
        self.assertEqual([a["purpose"] for a in both["assets"]], ["first_frame", "last_frame"])
        self.assertEqual(yaml.safe_load(self.path.read_text(encoding="utf-8")), self.shot)
        self.assertNotIn("warnings", both)
        self.shot["references"]["images"] = [last]
        with self.assertRaisesRegex(ValueError, "first_frame"):
            self.compile()

    def test_warning_does_not_modify_request(self):
        self.shot["generation"]["mode"] = "ref2va"
        self.shot["references"]["images"][0]["id"] = "F01"
        self.shot["director"].update(scene="沿用 F01 的服装，保留字幕", sound="无背景音乐，保留对白。")
        self.shot["references"]["images"].append({"asset": self.art, "role": "last_frame"})
        preview = self.compile()
        self.assertEqual([w["field"] for w in preview["warnings"]],
                         ["references.images[0].role", "references.images[1].role"])
        for phrase in ("无人声对白", "无字幕", "无 Logo", "不保证锁定"):
            self.assertNotIn(phrase, preview["prompt"])
        self.assertIn("保留对白", preview["prompt"])
        self.assertNotIn("首帧", preview["prompt"])
        self.assertIn("F01", preview["prompt"])
        inventory = {"capabilities": {}, "create_tool": "video.create", "tools": ["video.preflight"]}
        with patch.object(cli, "check_mcp_tools", return_value=inventory), \
                patch.object(cli, "select_route", return_value=("jimeng", "seedance_2_6", {})), \
                patch.object(cli, "tool_schema"), patch.object(cli, "validate_tool"), \
                patch.object(cli, "validate_capability"), patch.object(cli, "_call_inventory_tool") as call, \
                patch.object(cli.sys, "stderr") as stderr:
            config = SimpleNamespace(state_dir=self.root)
            base = ["generate", "--shot", str(self.path), "--project-id", self.project]
            call.return_value = {"can_submit": True}
            result = cli.generate_mcp(config, cli.make_parser().parse_args(base + ["--preflight-only"]))
            self.assertEqual(result["shot_warnings"], preview["warnings"])
            self.assertIn("ref2va_frame_role", str(stderr.write.call_args_list))
            args = cli.make_parser().parse_args(base + ["--idempotency-key", "advisory-test"])
            call.return_value = {"can_submit": False}
            with self.assertRaises(cli.ClientError):
                cli.generate_mcp(config, args)
            self.assertEqual(call.call_count, 2)
            call.side_effect = [{"can_submit": True}, {"task_id": "video_task_" + "c" * 32}]
            created = cli.generate_mcp(config, cli.make_parser().parse_args(base + ["--idempotency-key", "advisory-test"]))
            self.assertEqual(created["shot_warnings"], preview["warnings"])
            self.assertEqual(call.call_args.args[2], "video.create")
            actual = dict(call.call_args.args[3])
            actual.pop("idempotency_key")
            self.assertEqual(actual, result["request"])
            self.assertEqual(actual["mode"], "reference_to_video")
            self.assertEqual([i["purpose"] for i in actual["references"]["images"]],
                             ["first_frame", "last_frame"])
            self.assertNotIn("shot_warnings", actual)
            self.assertNotIn("warnings", actual)

    def test_score_and_dialogue(self):
        self.shot["director"]["beats"][0]["sound"] = "重弹 A3。画外说「停」。"
        preview = self.compile()
        self.assertIn("画外说「停」", preview["prompt"])
        self.assertIn("重弹 A3", preview["prompt"])
        self.assertEqual(preview["edit_notes"][0]["notes"], ["重弹 A3"])

    def test_first_last_frame_and_custom_ref_ids(self):
        self.shot["generation"]["mode"] = "fl2va"
        self.shot["references"]["images"] = [
            {"id": "IMG_START", "asset": "../首帧.jpeg", "role": "first_frame"},
            {"id": "IMG_END", "asset": "end.png", "role": "last_frame"},
        ]
        self.shot["director"]["scene"] = (
            "第 0 帧沿用 IMG_START 原图构图，收尾到达 IMG_END。主体高度以桌面为准。"
        )
        preview = self.compile()
        self.assertIn("以首帧起幅，收尾衔接所给尾帧", preview["prompt"])
        self.assertNotIn("IMG_START", preview["prompt"])
        self.assertNotIn("IMG_END", preview["prompt"])
        self.assertNotIn("以桌面为准", preview["prompt"])
        self.assertTrue(any(n.get("scope") == "scene" and "以桌面为准" in n["notes"][0] for n in preview["edit_notes"]))

    def test_generic_scifi_floating_vfx_and_camera_order(self):
        scifi = {
            "generation": {
                "mode": "i2va",
                "model": "Seedance 2.6",
                "duration": 6,
                "fps": 24,
                "size": [1920, 1080],
                "generate_audio": True,
            },
            "references": {"images": [{"id": "K01", "asset": "../首帧.jpeg", "role": "first_frame"}]},
            "director": {
                "continuous_shot": False,
                "scene": "第 0 帧沿用 K01 原图，实验室内金属台面。B01 检查装置，B02 显露悬浮晶体，B03 面部特写。",
                "sound": "全程只听机械嗡鸣与玻璃轻响，无背景音乐。",
                "beats": [
                    {
                        "id": "B01",
                        "time": [0, 2],
                        "action": "研究员将右手从控制台上方收回，露出下方凹槽。",
                        "expression": "神情专注，不给眼睛叠任何特效。",
                        "sound": "0.5 秒 C3、G3 先后重落，随后一声机械锁扣声。",
                        "camera": {
                            "framing": "中景",
                            "angle": "右前 30° 到 15°，俯 10°",
                            "is_moving": True,
                            "movement": "以操作台为中心向左绕，从右前 30° 到右前 15°。",
                        },
                    },
                    {
                        "id": "B02",
                        "time": [2, 4],
                        "action": "2.0 秒手掌移开，三枚棱形晶体在凹槽上方三层悬停，彼此分离。",
                        "sound": "2.0 秒由 D4 扫过共振器，约 30 毫秒扫完。随后仅留低频余振。",
                        "camera": {
                            "framing": "手掌与晶体特写，避开下方金属台面。",
                            "angle": "与台面成 10°",
                            "is_moving": True,
                            "movement": "第 48–59 帧看清近处晶体。第 60–79 帧沿台面向右上滑约 5 厘米，焦点从近晶移到后排。第 80–95 帧稳住。",
                        },
                    },
                    {
                        "id": "B03",
                        "time": [4, 6],
                        "action": "研究员平视前方，最后一秒眼瞳外缘透出极细青光。",
                        "expression": "神态静止。第 96–119 帧双眼保持原色。第 120–131 帧沿瞳孔外缘淡入微青色。第 132–135 帧亮度最高，仍弱于室内顶光。第 136–143 帧渐退到峰值三成。中央瞳心保持黑色，眼白和眼皮不染红。",
                        "sound": "4.0 秒 A4 缓缓下滑。5 秒起不加新音。",
                        "camera": {
                            "framing": "面部特写",
                            "angle": "正面平视",
                            "is_moving": True,
                            "movement": "前 12 帧沿镜头光轴推近约 6 厘米。后 36 帧停稳，保持眼睛合焦。",
                        },
                    },
                ],
            },
        }
        other_path = self.root / "Assets" / "lab.Shot.yaml"
        other_path.write_text(yaml.safe_dump(scifi, allow_unicode=True), encoding="utf-8")
        r = compile_yaml(other_path)
        p = r["prompt"]
        self.assertEqual((r["resolution"], r["duration_seconds"]), ("1080p", 6))
        for expected in [
            "共3镜，按镜头顺序干脆硬切，无渐变、叠化或溶镜",
            "镜头 1（0–2秒）",
            "镜头 2（2–4秒，硬切）",
            "镜头 3（4–6秒，硬切）",
            "不给眼睛叠任何特效",
            "三枚棱形晶体在凹槽上方三层悬停",
            "焦点从近晶移到后排",
            "前 12 帧沿镜头光轴推近约 6 厘米",
            "后 36 帧停稳",
            "双眼保持原色",
            "仍弱于室内顶光",
            "峰值三成", "C3、G3", "30 毫秒",
            "声：<",
        ]:
            self.assertIn(expected, p)
        for forbidden in ["K01", "第 48", "第 96", "无外溢辉光", "空气间隙", "无字幕", "前半段"]:
            self.assertNotIn(forbidden, p)
        # Camera movement precedes action on standard beats (B01, B03).
        b1_line = [ln for ln in p.splitlines() if ln.startswith("镜头 1")][0]
        self.assertLess(b1_line.index("以操作台为中心向左绕"), b1_line.index("研究员将右手"))
        self.assertEqual(b1_line.count("右前 30°"), 1)
        b3_line = [ln for ln in p.splitlines() if ln.startswith("镜头 3")][0]
        self.assertLess(b3_line.index("前 12 帧沿镜头光轴推近约 6 厘米"), b3_line.index("研究员平视前方"))
        # Exact frame cues and musical score notation are preserved in edit_notes.
        joined_notes = "\n".join(n for item in r["edit_notes"] for n in item["notes"])
        for kept_note in ["C3、G3", "第 48–59 帧", "30 毫秒", "峰值三成", "前 12 帧"]:
            self.assertIn(kept_note, joined_notes)
