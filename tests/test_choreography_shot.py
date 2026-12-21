"""Check local creative scores independently of any video provider."""
import importlib.util
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1] / "skills" / "verdantflare-crew-choreography"
SPEC = importlib.util.spec_from_file_location("check_shot", ROOT / "scripts/check_shot.py")
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)


class ChoreographyCheck(unittest.TestCase):
    def setUp(self):
        self.beat = dict(beat_id="b1", frames=[0, 12], time=[0, 0.5], action="左脚踏实。",
                         camera=dict(framing="全景", angle="正面", movement="固定"),
                         lighting="脚跟归入侧光。",
                         dance=dict(performers=["a"], formation="中线", accent="下压",
                                    support="左脚", handoff="右脚可抬"))
        self.prompt = dict(人物与队形="甲在中线", 动作秒点="0.000 甲左脚踏实",
                           动态运镜="固定", 光束与肤质="0.000 侧光")
        director = dict(subject="a", environment="hall", scene="台口", continuous_shot=True,
                        beats=[self.beat])
        shot = dict(shot_id="s1", title="踏实", master_frames=[0, 12],
                    director=director, prompt=self.prompt)
        self.data = dict(project="p", episode="e", storyboard="v", scene="hall", cast={"a": "甲"},
                         shots=[shot], shot_group=dict(shot_ids=["s1"]))

    def test_valid_and_compare_all_four_rows(self):
        self.assertEqual(check.validate(self.data, 24, 12, [self.prompt]), (1, []))
        baseline = {k: v*2 for k, v in self.prompt.items()}
        self.assertEqual(len(check.validate(self.data, 24, 12, [baseline])[1]), 4)

    def test_bad_frames_time_and_cast(self):
        for key, bad in (("frames", [1, 12]), ("time", [0, 0.48]), ("frames", [0, 11])):
            saved = self.beat[key]
            self.beat[key] = bad
            with self.assertRaises(ValueError):
                check.validate(self.data, 24, 12)
            self.beat[key] = saved
        self.beat["dance"]["performers"] = ["unknown"]
        with self.assertRaisesRegex(ValueError, "舞者"):
            check.validate(self.data, 24, 12)

    def test_duplicate_key_and_missing_handoff(self):
        with self.assertRaisesRegex(ValueError, "重复"):
            yaml.load("dance: x\ndance: y", Loader=check.UniqueKeys)
        del self.beat["dance"]["handoff"]
        with self.assertRaisesRegex(ValueError, "handoff"):
            check.validate(self.data, 24, 12)

    def test_wrong_shot_group_and_camera(self):
        self.beat["camera"]["angle"] = ""
        with self.assertRaisesRegex(ValueError, "angle"):
            check.validate(self.data, 24, 12)
        self.data["shot_group"]["shot_ids"] = ["s2"]
        with self.assertRaisesRegex(ValueError, "镜头组"):
            check.validate(self.data, 24, 12)
