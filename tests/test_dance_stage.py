"""Minimal original recording clock and independent text, with no real assets."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]/"skills/verdantflare-crew-choreography/scripts"
sys.path.insert(0, str(SCRIPTS))
import stage_cues
sys.path.pop(0)


class StageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.prompt = dict(人物与队形="斜线。右脚承重。", 动作秒点="2.250 踏实。",
                           动态运镜="低位。2.250秒刹车。", 光束与肤质="2.000 预亮，2.250 鞋影合拢。",
                           激光="2.000 熄灭。")
        text = "\n".join(f"{k}　{v}" for k, v in self.prompt.items())
        (self.folder/"01.txt").write_bytes(text.encode())
        self.take = dict(part=1, master_frames=[0, 24], take_frames=[48, 72],
                         duration_seconds=3, song_seconds=[10, 11], shot_count=1,
                         prompt=text, file="01.txt", prompt_sha256=hashlib.sha256(text.encode()).hexdigest())
        self.event = dict(event_id="E", master_frame=6, song_frame=246, shot_frame=6,
                          clip_frame=54, clip_seconds=2.25, action="踏实",
                          music_cue=dict(basis="起音", sample=492000, absolute_ms=10250, delta_ms=0),
                          light_cue=dict(beat="B", offset_frames=0, action="鞋影合拢", changes=[
                              dict(master_frame=0, clip_frame=48, offset_frames=-6, action="预亮"),
                              dict(master_frame=6, clip_frame=54, offset_frames=0, action="鞋影合拢")]))
        self.beat = dict(beat_id="B", frames=[0, 24], action="踏实", lighting="鞋影合拢", laser="熄灭",
                         camera=dict(angle="低位", movement="2.250秒刹车。"),
                         dance=dict(formation="斜线", support="右脚承重", accent="踏实", events=[self.event]))
        shot = dict(shot_id="J01", master_frames=[0, 24], song_frames=[240, 264],
                    clip=dict(part=1, frames=[48, 72], shot_number=1), prompt=self.prompt,
                    director=dict(continues_previous=False, beats=[self.beat]))
        self.data = dict(storyboard=dict(fps=24, song_frames=[240, 264]),
                         requirements=dict(opening_frames=24, transition_frames=[24]),
                         music_basis=dict(rate=48000, samples=[480000, 528000], sha256="a"*64),
                         clip_plan=dict(takes=[self.take]), shots=[shot])

    def verify(self):
        return stage_cues.verify_takes(self.data, self.folder, 24, 24)

    def test_read_all_clocks(self):
        self.assertEqual(self.verify(), dict(takes=1, cuts=1, sections=1, events=1, onsets=1, lights=2, lasers=1))
        self.assertEqual(stage_cues.timed("2.000 沉。2.250 踏到2.500秒。", 24, 48, 72, "J"),
                         [(48, "沉"), (54, "踏到2.500秒")])

    def test_mismatch(self):
        for obj, key, value, reason in (
            (self.event, "clip_frame", 53, "素材帧错位"),
            (self.event, "song_frame", 245, "原曲帧错位"),
            (self.take, "song_seconds", [0, 1], "原曲区间"),
            (self.event["music_cue"], "sample", 491000, "采样"),
            (self.event["music_cue"], "status", "verified", "已核重音"),
            (self.data["requirements"], "transition_frames", [48], "过渡"),
            (self.event["light_cue"]["changes"][0], "offset_frames", -5, "光路"),
            (self.beat, "laser", "扫开", "laser"),
            (self.prompt, "动作秒点", "2.250 推掌。", "动作秒点"),
            (self.prompt, "光束与肤质", "2.250 鞋影合拢。", "光路"),
            (self.prompt, "激光", "2.000 熄灭", "交付正文"),
            (self.prompt, "动态运镜", "低位。3.000秒刹车。", "运镜"),
        ):
            with self.subTest(key=key):
                old = obj.get(key)
                obj[key] = value
                with self.assertRaisesRegex(ValueError, reason):
                    self.verify()
                if old is None:
                    del obj[key]
                else:
                    obj[key] = old

    def test_camera_offset_disagrees_with_printed_stamp(self):
        self.event["camera_cue"] = dict(beat="B", offset_frames=-1, action="2.250秒刹车")
        with self.assertRaisesRegex(ValueError, "摄影提示错位"):
            self.verify()

    def test_missing_prelight(self):
        self.event["light_cue"]["changes"].pop(0)
        with self.assertRaisesRegex(ValueError, "光路变化"):
            self.verify()

    def test_stale_file(self):
        (self.folder/"01.txt").write_text("旧稿")
        with self.assertRaisesRegex(ValueError, "版本不同"):
            self.verify()
