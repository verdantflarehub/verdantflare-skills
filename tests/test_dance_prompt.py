"""Exercise the documented score and cross-role routing without production assets."""

from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch


SKILLS = Path(__file__).resolve().parents[1] / "skills"
DANCE = SKILLS / "verdantflare-director-dance"
SPEC = importlib.util.spec_from_file_location("dance_prompt", DANCE / "scripts/dance_prompt.py")
prompt = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prompt)
REVIEW_SPEC = importlib.util.spec_from_file_location("review_prompt", DANCE / "scripts/review_prompt.py")
review = importlib.util.module_from_spec(REVIEW_SPEC)
REVIEW_SPEC.loader.exec_module(review)
SEG_SPEC = importlib.util.spec_from_file_location("segment_prompt", DANCE / "scripts/segment_prompt.py")
segments = importlib.util.module_from_spec(SEG_SPEC)
with patch.dict("sys.modules", dance_prompt=prompt):
    SEG_SPEC.loader.exec_module(segments)


class DancePromptTest(unittest.TestCase):
    def setUp(self):
        legacy = (DANCE / "references/01.dance-cut.workflow.md").read_text("utf-8")
        workflow = "verdantflare-crew-choreography/references/01.choreography.workflow.md"
        self.assertIn("../../" + workflow, legacy)
        self.assertNotIn("```json", legacy)
        guide = (SKILLS / workflow).read_text("utf-8")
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

    def setup_segments(self):
        self.score["native_rules"] = "甲左乙右，服装与场景不变。"
        return dict(fps=24, limit=10000, min_seconds=3, max_seconds=6, step_seconds=1,
                    entries={"1": dict(seconds=1, route="原位吸气。"),
                             "2": dict(seconds=2, route="两人收肘屈膝，重心回正。")})

    def test_laser_round_trip_segment_and_missing_row(self):
        self.score["fps"] = 24
        self.shot["激光"] = "2.000 细束灭。2.500 从中轴向两翼开扇。"
        text, singles, warnings = prompt.assemble(self.score)
        self.assertFalse(warnings)
        self.assertEqual(prompt.unpack(text, 24, ["甲", "乙"]), self.score)
        self.assertIn("激光　0.000 细束灭。0.500 从中轴", singles[1])
        limits = self.setup_segments()
        limits["max_seconds"] = 4
        baseline = prompt.native_prompt(self.score, 24)
        _, part = segments.segment(self.score, limits)
        self.assertIn("激光　3.000 细束灭。3.500 从中轴", part["prompt"])
        bad = part["prompt"].split("激光　")[0].rstrip()
        self.assertEqual(review.review(bad, 10000, baseline, 1)[0], 1)

    def test_segment_even_single_includes_prep(self):
        limits = self.setup_segments()
        part, = segments.segment(self.score, limits)
        self.assertEqual(part["seconds"], 5)
        self.assertEqual(part["hold"], [0, 24])
        self.assertEqual(part["transition"], [24, 48])
        self.assertEqual(part["take"], [48, 120])
        self.assertEqual(part["master"], [0, 72])
        self.assertIn("F0–F23", part["prompt"])
        self.assertIn("全员正脸全身同框定帧一秒", part["prompt"])
        self.assertIn("2.000 双脚压地", part["prompt"])
        self.assertIn("固定 1.500 米", part["prompt"])
        limits["limit"] = part["chars"]
        self.assertEqual(len(segments.segment(self.score, limits)), 1)

    def test_split_on_one_extra_character_or_duration(self):
        for trigger in ("chars", "seconds"):
            limits = self.setup_segments()
            master, = segments.segment(self.score, limits)
            if trigger == "chars":
                limits["limit"] = master["chars"] - 1
            else:
                limits["max_seconds"] = 4
            a, b = segments.segment(self.score, limits)
            self.assertEqual([a["master"], b["master"]], [[0, 48], [48, 72]])
            self.assertEqual(b["take"], [72, 96])
            self.assertIn("两人收肘屈膝", b["prompt"])
            self.assertIn("3.000 甲抬眼，乙屈膝。3.750 同停至 4.000", b["prompt"])
            self.assertIn("3.250 侧光", b["prompt"])
            self.assertIn("固定 1.500 米", b["prompt"])
            for part in (a, b):
                self.assertEqual(part["chars"], len(part["prompt"]))
                self.assertEqual(review.review(part["prompt"], limits["limit"])[0], 0)
                self.assertIn(self.score["native_rules"], part["prompt"])
                self.assertIn("全员正脸全身同框定帧一秒", part["prompt"])

    def test_review_uses_master_shot_number_after_cut(self):
        limits = self.setup_segments()
        limits["max_seconds"] = 4
        baseline = prompt.native_prompt(self.score, 24)
        _, part = segments.segment(self.score, limits)
        bad = part["prompt"].replace("固定 1.500 米。", "停")
        code, lines = review.review(bad, 10000, baseline, 1)
        self.assertEqual(code, 1)
        self.assertIn("显著缩短的镜号 2", next(x for x in lines if "动态运镜" in x))

    def test_no_unsafe_split_or_missing_route(self):
        limits = self.setup_segments()
        limits["max_seconds"] = 4
        del limits["entries"]["2"]
        with self.assertRaisesRegex(ValueError, "安全切分"):
            segments.segment(self.score, limits)
        limits["entries"] = {}
        with self.assertRaisesRegex(ValueError, "首条"):
            segments.segment(self.score, limits)
        for value in (0, 4, True):
            limits["entries"] = {"1": dict(seconds=value, route="转身。")}
            with self.assertRaisesRegex(ValueError, "一至三秒"):
                segments.segment(self.score, limits)

    def test_padding_is_excluded_from_edit(self):
        limits = self.setup_segments()
        limits.update(step_seconds=2, max_seconds=7)
        limits["entries"]["1"]["seconds"] = 3
        self.score["fps"] = 24
        self.shot.update(end_ms=2750, 动作秒点="2.000 甲抬眼，乙屈膝。")
        part, = segments.segment(self.score, limits)
        self.assertEqual(part["seconds"], 7)
        self.assertEqual(part["trim_tail"], [162, 168])
        self.assertEqual(part["master"], [0, 66])
        self.assertEqual(part["take"], [96, 162])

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
