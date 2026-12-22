"""No source footage, real approvals or remote calls."""
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]/"skills/verdantflare-crew-choreography/scripts"
sys.path.insert(0, str(SCRIPTS))
import dance_score as score
import dance_targets as target
sys.path.pop(0)


class ScoreTest(unittest.TestCase):
    def test_clock(self):
        self.assertEqual(score.frame(125, 4), 1)
        self.assertEqual([score.frame(v, 24) for v in [25360, 25435]], [609, 610])
        with self.assertRaises(ValueError):
            score.frame(-1, 24)

    def test_same_frame(self):
        old = dict(project=dict(draft="test"), storyboard=dict(fps=24),
                   shots=[dict(shot_id="J01", master_frames=[0,24],
                               prompt={"动作秒点": "0.010 甲。0.011 乙。"})])
        a,b = list(score.source_rows(old))
        self.assertEqual(a["master_frame"], b["master_frame"])
        self.assertNotEqual(a["source_key"], b["source_key"])
        old["shots"][0]["prompt"]["动作秒点"] = "0.011 乙。0.010 甲。"
        with self.assertRaises(ValueError):
            list(score.source_rows(old))

    def test_refuse_unknown_or_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"test.yaml"
            for text in ("schema_version: dance/9", "a: 1\na: 2"):
                p.write_text(text)
                with self.assertRaises(ValueError):
                    score.load(p)

    def test_music(self):
        event = dict(music_cue=dict(status="verified", motion_id="m", phase="hit", accent_id="a",
                                    offset_frames=1, reason="after accent"),
                     motions=[dict(motion_id="m", phases=dict(hit=610))])
        music = dict(revision="simulated", evidence="test", zero_ms=0, fps=24,
                     accents={"a": dict(ms=25333, evidence="fake")})
        self.assertTrue(score.check_music(event, music, "test"))
        music["accents"]["a"]["ms"] = 25292
        with self.assertRaisesRegex(ValueError, "超差 2"):
            score.check_music(event, music, "test")
        music["revision"] = ""
        with self.assertRaisesRegex(ValueError, "依据缺失"):
            score.check_music(event, music, "test")

    def test_unknown_phase_cannot_prove_timing(self):
        cue = dict(status="verified", motion_id="m", phase="hit", accent_id="a", offset_frames=0, reason="踩")
        music = dict(revision="test", evidence="test", zero_ms=0, fps=24,
                     accents={"a": dict(ms=250, evidence="test")})
        event = dict(music_cue=cue, motions=[dict(motion_id="m", phases=dict(hit=None))])
        with self.assertRaisesRegex(ValueError, "相位"):
            score.check_music(event, music, "test")

    def test_independent_light_changes(self):
        changes = [dict(master_frame=f, source_ms=ms, offset_frames=f-12, action=name)
                   for f, ms, name in [(6, 250, "预亮"), (12, 500, "踏实"), (15, 625, "退光")]]
        cue = dict(changes=changes, offset_frames=0)
        self.assertEqual(score.light_changes(cue, 12, 0, 24, 24, "test"),
                         [(250, "预亮"), (500, "踏实"), (625, "退光")])
        for bad, lo, hi in [(cue, 0, 15), (dict(cue, changes=changes[::-1]), 0, 24),
                            (dict(cue, offset_frames=1), 0, 24)]:
            with self.assertRaisesRegex(ValueError, "光影"):
                score.light_changes(bad, 12, lo, hi, 24, "test")

    def test_music_phase_lands_in_next_shot(self):
        cue = dict(status="verified", motion_id="m", phase="settle", reason="尾音收势")
        motion = dict(motion_id="m", performers=["甲"], phases=dict(settle=26),
                      follow={k: 23 for k in score.FOLLOW})
        event = dict(music_cue=cue, motions=[motion])
        first = dict(master_frames=[0, 24], director=dict(beats=[dict(dance=dict(events=[event]))]))
        second = dict(shot_id="J02", master_frames=[24, 48], director=dict(beats=[]), title="续镜",
                      transition=dict(blocking="入位", approach="柔光"), opening=dict(pose="稳", visible="脚"),
                      prompt=dict(激光="1.125 收束"))
        data = dict(shots=[first, second], cast=["甲"], performance_rules="排练")
        text = target.prompt_text(data, second, 48, 72, 72)
        self.assertIn("U50 音乐　甲收势，尾音收势", text)
        self.assertIn("激光　2.125 收束", text)
        cue["status"] = "unverified"
        self.assertNotIn("音乐　", target.prompt_text(data, second, 48, 72, 72))

    def test_group(self):
        events = dict(a=dict(master_frame=5, motions=[dict(performers=["p"])]),
                      b=dict(master_frame=7, motions=[dict(performers=["q"])]),
                      c=dict(master_frame=8, unison={"p":8, "q":8}))
        g = dict(group_id="g", anchor_frame=5, offset_frames={"p":0,"q":2},
                 order=[["p"],["q"]], rejoin_frame=8, rejoin_event="c", members={"p":"a","q":"b"})
        score.check_groups([g],events,{"p","q"})
        events["c"]["unison"].pop("q")
        with self.assertRaisesRegex(ValueError, "未回齐"):
            score.check_groups([g],events,{"p","q"})


    def test_carry_and_join(self):
        left = dict(event_id="a", master_frame=9, motions=[dict(motion_id="m")])
        right = dict(event_id="b", master_frame=12, continues="m", motions=[dict(phases=dict(start=10))])
        before = dict(master_frames=[0,12], outgoing=dict(start=10, cut=12, action="out"))
        after = dict(shot_id="B", master_frames=[12,18], incoming=dict(start=10, cut=12, action="in"),
                     transition=dict(seconds=1))
        feet, refs = dict(A="left", B="right"), dict(A="m", B="previous")
        link = {"from":"a", "to":"b", "support":feet, "from_motions":refs, "start":10,
                "cut":12, "lead_in":"in", "lead_out":"out"}
        args = before, after, left, right, feet, refs, 24
        score.check_join(link, *args)
        for change in (dict(support={"A":"left"}), dict(from_motions={"A":"m"}), dict(start=11),
                       dict(lead_in="old"), dict(support=dict(A="left", B="left"))):
            with self.assertRaises(ValueError):
                score.check_join(dict(link, **change), *args)

    def test_each_person(self):
        motion = dict.fromkeys(score.TEXT, "shared")
        motion.update(performers=["A"], motion_id="m", phases=dict(start=2, hit=3, settle=4), phase="hit",
                      support={"in":"left", "out":"right"}, next=None,
                      follow=dict(dict.fromkeys(score.FOLLOW, 3), intent="move", basis="plan"))
        e = dict(master_frame=3, motions=[motion], remaining={"B":"keep"}, carry_from={"B":"prior"},
                 carry_support={"B":"left"}, next=None)
        def advance(item, last=2):
            return score.advance(item, {"A","B"}, {"A":"left","B":"left"}, {"B":"prior"},
                                 {("A","eyes"):last}, "test", 10)
        self.assertEqual(advance(e), {"A"})
        for change in (dict(motions=[motion,motion]), dict(carry_support={}), dict(carry_from={"B":"m"}),
                       dict(motions=[dict(motion, follow=dict(motion["follow"], eyes=None))]),
                       dict(motions=[dict(motion, support={"in":"right","out":"right"})])):
            with self.assertRaises(ValueError):
                advance(dict(e, **change))
        with self.assertRaises(ValueError):
            advance(e, 4)

    def test_required_events(self):
        rules = dict(unison=[3], groups=["g"], protected=[["pass",3,7]], contacts={}, actions={}, support={},
                     cues={}, openings={}, timing={}, bridges=[], footwork={}, joint_parts={3:["feet",3,["p"]]})
        events = dict(a=dict(master_frame=3, unison={"p":3}, motions=[dict(performers=["p"],follow=dict(feet=3))]),
                      b=dict(master_frame=7))
        work = dict(requirements=rules, shots=[], groups=[dict(group_id="g")], bridges={},
                    protected=[{"type":"pass","from":"a","to":"b"}])
        score.check_requirements(work,events)
        for key in ("groups","protected"):
            with self.assertRaises(ValueError):
                score.check_requirements(dict(work, **{key:[]}), events)
        events["a"]["motions"][0]["follow"]["feet"] = 4
        with self.assertRaisesRegex(ValueError, "回齐"):
            score.check_requirements(work,events)
        del events["a"]["unison"]
        with self.assertRaisesRegex(ValueError, "齐舞"):
            score.check_requirements(work,events)


class TargetTest(unittest.TestCase):
    def test_preparation_stages(self):
        tr = dict(seconds=2, blocking="onetwo", approach="push", stages=["one","two"])
        score.check_transition(tr, "S")
        for seconds, second in [(2,48),(3,72)]:
            start = (seconds+1)*24
            self.assertEqual(target.transition_lines(dict(tr,seconds=seconds),start)[:2],
                             [f"U24–{second-1} one", f"U{second}–{start-1} two"])
        for change in (dict(seconds=1), dict(blocking="U24–71"), dict(stages=["",""])):
            with self.assertRaises(ValueError):
                score.check_transition(dict(tr, **change), "S")

    def test_leads(self):
        shot = dict(shot_id="S", incoming=dict(start=10,cut=12,action="prepare"),
                    outgoing=dict(start=26,cut=30,action="continue"))
        result = target.lead_windows(shot,48,66)
        self.assertEqual(result["incoming"]["unit_frames"],[46,48])
        self.assertEqual(result["outgoing"]["unit_frames"],[62,66])
        shot["incoming"]["start"] = 12
        self.assertIn("不提前", target.lead_line("incoming", target.lead_windows(shot,48,66)["incoming"]))
        shot["outgoing"]["start"] = 11
        with self.assertRaises(ValueError):
            target.lead_windows(shot,48,66)

    def test_override_replaces_shared(self):
        motion = dict(performers=["A","B"],path="stay",overrides={"B":dict(path="go")})
        self.assertEqual([(p,m["path"]) for p,m in target.versions(motion)], [("A","stay"),("B","go")])
    def test_limits(self):
        self.assertTrue(target.fits(target.KLING,45,10000))
        self.assertFalse(target.fits(target.KLING,45,10001))
        self.assertFalse(target.fits(target.H3,15,100))
        self.assertTrue(target.fits(target.H3,14,100))
        for route in (target.KLING, target.H3):
            self.assertFalse(target.fits(route,target.budget(route,1080,1)[0],100))

    def test_rehearsal(self):
        def measure(a,b):
            return 2, (b-a)*10+1
        result = target.split_phrases(target.KLING,[0,420,1000],measure)
        self.assertEqual(result,[(0,420,72,492,504),(420,1000,72,652,672)])
        with self.assertRaisesRegex(ValueError, "无安全"):
            target.split_phrases(target.KLING,[0,1000],measure)

    def test_group_image(self):
        cast = list("abcdef")
        size = [1344,768]
        img = dict(artifact_id="test", revision="1", sha256="a"*64,
                   approval=["test","1","a"*64,"first_frame"], purpose="first_frame", size=size,
                   cast=cast,front=True,unobscured=True,headroom=True,shoes_visible=True,footroom=True)
        self.assertFalse(target.check_image(img,cast,size))
        for change in [dict(revision="2"),dict(sha256="b"*64),dict(purpose="reference"),
                       dict(size=[1920,1080]),dict(cast=cast[:-1]),dict(front=False),
                       dict(shoes_visible=False),dict(footroom=False),dict(unobscured=False)]:
            self.assertTrue(target.check_image(dict(img,**change),cast,size))

    def test_modes(self):
        self.assertIn("audio_input_unavailable",
                      target.input_issues(target.KLING, [], [], [], [], 5, 300, True))
        self.assertIn("invalid_group_image",target.input_issues(
            target.H3, [], [dict(artifact_id="a",revision="1",sha256="b"*64,
                                 approval=["a","1","b"*64,"first_frame"],purpose="reference"),
                            dict(purpose="first_frame")], [], [], 5, 300, True))
        issues = target.input_issues(target.H3, [], [], [{}], [1], 15, 300, True)
        self.assertTrue({"over_limit","timeline_with_video","invalid_timeline"} <= set(issues))

    def test_hold(self):
        notes = [dict(frame=i, front_full_clear=["a","b"], still=True, locked_camera=True,
                      locked_light=True) for i in range(24)]
        target.check_hold(notes,"ab")
        for broken in (notes[:-1],notes[:-1]+[dict(notes[-1],locked_camera=False)],
                       notes[:-1]+[dict(notes[-1],still=False)],notes[:-1]+[dict(notes[-1],locked_light=False)]):
            with self.assertRaises(ValueError):
                target.check_hold(broken,"ab")

    def test_h3_audio(self):
        wav = dict(codec="PCM WAV", sample_rate=48000, samples_per_channel=248000)
        target.check_audio([wav],124,[])
        for audios,videos in (([wav],["v"]),([],[]),([wav,wav],[]),([dict(wav,samples_per_channel=247999)],[])):
            with self.assertRaises(ValueError):
                target.check_audio(audios,124,videos)

    def test_j21(self):
        self.assertEqual(target.budget(target.KLING,32,2),(5,72,104,120))
        self.assertEqual(target.budget(target.H3,32,2),(5,72,104,124))
        self.assertEqual(target.remap("27.840 起。28.320 停。28.580 收。28.820 接。",668,700,72),
                         "3.000 起。3.500 停。3.750 收。4.000 接。")
        with self.assertRaises(ValueError):
            target.remap("29.167 越界",668,700,72)
