"""Exercise the documented score and cross-role routing without production assets."""

from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import unittest


SKILLS = Path(__file__).resolve().parents[1] / "skills"
DANCE = SKILLS / "verdantflare-director-dance"
SPEC = importlib.util.spec_from_file_location("dance_prompt", DANCE / "scripts/dance_prompt.py")
prompt = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prompt)
REVIEW_SPEC = importlib.util.spec_from_file_location("review_prompt", DANCE / "scripts/review_prompt.py")
review = importlib.util.module_from_spec(REVIEW_SPEC)
REVIEW_SPEC.loader.exec_module(review)


class DancePromptTest(unittest.TestCase):
    def setUp(self):
        guide = (DANCE / "references/01.dance-cut.workflow.md").read_text("utf-8")
        self.score = json.loads(guide.split("```json\n")[1]
                                .split("```")[0])
        shot = deepcopy(self.score["shots"][0])
        shot.update(start_ms=2000, end_ms=3000, 动作秒点="2.000 甲抬眼，乙屈膝。2.750 同停至 3.000。",
                    动态运镜="固定 1.500 米。", 光束与肤质="2.250 侧光。")
        self.score["shots"].append(shot)
        self.shot = shot

    def test_assemble_retime_and_unpack(self):
        self.score["fps"] = 24
        text, singles, warnings = prompt.assemble(self.score)
        self.assertFalse(warnings)
        self.assertEqual(prompt.unpack(text, 24, ["甲", "乙"]), self.score)
        self.assertIn("24 帧", singles[1])
        self.assertIn("0.750 同停至 1.000", singles[1])
        self.assertIn("0.250 侧光", singles[1])
        self.assertIn("固定 1.500 米", singles[1])
        self.assertIn("2.750 同停至 3.000", text)
        with self.assertRaises(ValueError):
            prompt.unpack(text.replace("24 帧", "25 帧"), 24, ["甲", "乙"])

    def test_review_budget_and_static_camera(self):
        self.score["native_rules"] = "固定光，固定机位。"
        video = prompt.native_prompt(self.score, 24)
        self.assertEqual(review.review(video, len(video))[0], 0)
        code, lines = review.review(video + "\n", len(video))
        self.assertEqual(code, 2)
        self.assertIn("切分视频时长", "".join(lines))
        self.assertIn("超出 1 字符", "".join(lines))

    def test_shortened_camera_is_flagged_under_limit(self):
        old = ("01 双人 0–1秒 24帧\n甲乙并排\n动作 0甲抬腕，乙回望。\n"
               "运镜 从左前向右横移，升到眉高，看清两人眼神后再回到手腕。\n光影 0手背进光。")
        new = ("01  双人　0.000–1.000 秒　24 帧　F0–F23\n人物与队形　甲乙并排\n"
               "动作秒点　0.000 甲抬腕，乙回望。\n动态运镜　横移。\n光束与肤质　0.000 手背进光。")
        code, lines = review.review(new, 1000, old, 1)
        self.assertEqual(code, 1)
        self.assertIn("显著缩短的镜号 1", next(x for x in lines if "动态运镜" in x))
        self.assertEqual(review.review(new, 10, old, 1)[0], 2)
        with self.assertRaises(ValueError):
            review.review(new, 1000, old, 2)

    def test_length_does_not_certify_direction(self):
        self.score["native_rules"] = "双人。"
        self.shot["动态运镜"] = "压膝时升高到眼平。"
        old = prompt.native_prompt(self.score, 24)
        code, lines = review.review(old.replace("升高", "降低"), 1000, old, 2)
        self.assertEqual(code, 0)
        self.assertIn("仍须逐镜核内容", "".join(lines))

    def test_warn_without_rewriting(self):
        self.shot["动作秒点"] = "2.000 甲。2.010 乙。2.985 收。"
        text, _, warnings = prompt.assemble(self.score)
        self.assertIn("2.985", text)
        self.assertEqual(len(warnings), 2)

    def test_global_clock_is_not_copied_into_independent_shot(self):
        self.score["rules"] = "整片三秒，按原曲计时。"
        self.score["single_rules"] = "同编号音轨，从零开始。"
        text, singles, _ = prompt.assemble(self.score)
        self.assertIn("整片三秒", text)
        self.assertNotIn("整片三秒", singles[1])
        self.assertIn("同编号音轨", singles[1])

    def test_continuous_prompt(self):
        self.score["native_rules"] = "按24帧设计，连续切镜。"
        self.shot["动作秒点"] = "2.000 甲起。2.310 乙落。"
        text = prompt.native_prompt(self.score, 24)
        self.assertIn("F0–F47", text)
        self.assertIn("F48–F71", text)
        self.assertIn("2.292 乙落", text)
        self.assertIn("固定 1.500 米", text)
        self.assertIn("2.310", self.shot["动作秒点"])
        self.assertNotIn("镜内计时", text)

    def test_target_frame_collisions(self):
        self.score["native_rules"] = "目标帧率较低"
        for line in ("2.000 甲。2.040 乙。", "2.000 甲。2.960 乙。"):
            self.shot["动作秒点"] = line
            with self.assertRaisesRegex(ValueError, "目标帧率下越界或重帧"):
                prompt.native_prompt(self.score, 10)

    def test_invalid_events(self):
        for line in ["2.000 甲", "甲乙", "2.00 甲乙", "2.000 甲。2.000 乙。",
                     "2.999 乙。2.300 甲。", "2.900 甲。3.000 乙。", "1.900 甲乙",
                     "2.300 甲。3.001 乙。", "-2.000 甲乙"]:
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.shot["动作秒点"] = line
                prompt.assemble(self.score)

    def test_invalid_cut(self):
        for key, value in [("start_ms", 1960), ("start_ms", 2040),
                           ("end_ms", 2000), ("end_ms", 3001)]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                score = deepcopy(self.score)
                score["shots"][1][key] = value
                prompt.assemble(score)

    def test_role_handoff(self):
        for role in ("movement", "lighting", "storyboard", "editing"):
            folder = SKILLS / ("verdantflare-crew-" + role) / "references"
            entry = next(folder.glob("01.*.entrypoint.md")).read_text("utf-8")
            self.assertIn("乐句编号", entry)
            self.assertTrue(any("群舞" in line and "scene-examples.md#" in line
                                for line in entry.splitlines()))
            self.assertIn("群舞", (folder / "scene-examples.md").read_text("utf-8"))

    def test_craft_choices(self):
        for role in ("camera", "lighting", "editing"):
            folder = SKILLS / ("verdantflare-craft-" + role) / "references"
            entry = next(folder.glob("01.*.entrypoint.md")).read_text("utf-8")
            self.assertTrue(any("群舞" in line and "scene-examples.md#" in line
                                for line in entry.splitlines()))
            self.assertIn("群舞", (folder / "scene-examples.md").read_text("utf-8"))
