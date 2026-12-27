import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from shot_prompt import compile_request
from validate_h3_prompt import validate


def fixed(key):
    import hashlib
    return "vfa1_01900000-0000-7000-8000-" + hashlib.sha256(key.encode()).hexdigest()[:12]


class ShotPromptTests(unittest.TestCase):
    def setUp(self):
        binding = {"camera_id": "C2", "space_sha256": "a" * 64}
        self.refs = {k: dict(role=role, sha256=sha * 64, **binding) for k, role, sha in
                     [("view", "camera_frame", "b"), ("light", "lighting", "c")]}
        bio = dict(biography_sha256="d" * 64, revision="R2", scene_intent="听见呼喊，伸手接印。")
        self.entry = dict(actors={"女儿": {}}, offscreen_cast=["父亲"], camera="C2", space_sha256="a" * 64,
                          narrative_cast={"女儿": bio, "父亲": dict(bio, scene_intent="急声催促。")},
                          lighting_preview="light", camera_frames=["view"], references=self.refs)
        self.entry["direction"] = dict(purpose="收到船靠岸的消息", camera="舱门低机位看肩膀与手",
                                       performance="报信者猛指船头，听者立刻抬眼", edit="手指落点切反应",
                                       events=[dict(id="E1", description="食指伸出越过门框")])
        self.index = dict(version=3, shots={"S01": self.entry}, book_sha256="e" * 64)
        self.shot = dict(book_sha256="e" * 64, id="S01", beats=["手停在袖边。"],
                         summary="船舱双人对话", sound="雨水声", music="N/A")
        self.rows = [dict(key=k, artifact_id=fixed(k), sha256=v["sha256"]) for k, v in self.refs.items()]
        self.request = dict(route="h3-fasth3", model="minimax-h3-ref2va", quality_profile="fasth3-nvfp4",
                            references={"images": [{"artifact_id": fixed(k), "purpose": k} for k in self.refs]})
        self.quote = {"reference_mapping": [{"artifact_id": fixed(k), "tag": f"<Picture {i}>"}
                                            for i, k in enumerate(self.refs, 1)]}

    def compile(self):
        return compile_request(self.shot, self.request, self.quote, self.rows, self.index)

    def test_reject_native_input(self):
        self.rows[0]["artifact_id"] = "art_old"
        with self.assertRaisesRegex(ValueError, "fixed Artifact"):
            self.compile()

    def fal(self):
        self.request.update(route="fal", model="bytedance-seedance-2.0-reference-to-video")
        self.request.pop("quality_profile")

    def test_prop_state_enters_correct_slot_on_both_routes(self):
        self.refs["seal"] = dict(role="prop", sha256="f" * 64)
        self.rows.append(dict(key="seal", artifact_id=fixed("seal"), sha256="f" * 64))
        self.request["references"]["images"].append(dict(artifact_id=fixed("seal"), purpose="prop"))
        self.quote["reference_mapping"].append(dict(artifact_id=fixed("seal"), tag="<Picture 3>"))
        self.entry["prop_continuity"] = {"seal": "左掌托住印，右手空着"}
        for route in ("h3", "fal"):
            if route == "fal":
                self.fal()
            compiled = self.compile()
            images = compiled["references"]["images"]
            self.assertEqual(images[-1]["purpose"].count("左掌托住印"), 1)
            self.assertNotIn("左掌托住印", images[0]["purpose"])
            self.assertIn("左掌托住印", compiled["prompt"])
        self.entry["prop_continuity"] = {"other": "空手"}
        with self.assertRaisesRegex(ValueError, "prop continuity"):
            self.compile()

    def test_lighting_direction_is_bound_only_to_its_own_channel_tag(self):
        self.entry["direction"]["lighting"] = "粗木地板的暗哑湿纹"
        for tag in ("<Picture 2>", "@Image2"):
            if tag == "@Image2":
                self.fal()
            prompt = self.compile()["prompt"]
            lines = [line for line in prompt.splitlines() if "暗哑湿纹" in line]
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].startswith(tag + " "))
        self.entry["direction"]["lighting"] = None
        with self.assertRaisesRegex(ValueError, "lighting direction"):
            self.compile()

    def test_reading_follows_its_beat_on_both_channels(self):
        self.entry["reading_reviews"] = {"E1": {"observation": "手指落在窗框外，听者仍朝门口。"}}
        for route in ("h3", "fal"):
            if route == "fal":
                self.fal()
            prompt = self.compile()["prompt"]
            self.assertIn("食指伸出越过门框\n本拍须看清　手指落在窗框外", prompt)
        self.entry["reading_reviews"]["elsewhere"] = self.entry["reading_reviews"]["E1"]
        with self.assertRaisesRegex(ValueError, "outside signed events"):
            self.compile()

    def test_scene_change_reaches_both_channels(self):
        self.entry["direction"]["dramatic_change"] = "教学被门外的报信打断"
        self.assertIn("教学被门外的报信打断", self.compile()["prompt"])
        self.fal()
        self.assertIn("教学被门外的报信打断", self.compile()["prompt"])
        self.entry["direction"]["dramatic_change"] = " "
        with self.assertRaisesRegex(ValueError, "scene change"):
            self.compile()

    def test_h3_fal_share_direction_and_bind_different_tags(self):
        template = copy.deepcopy(self.request)
        h3 = self.compile()
        self.assertEqual(template, self.request)
        self.assertTrue(validate(h3, dict(self.quote, prompt=h3["prompt"]))["passed"])
        self.fal()
        sd2 = self.compile()
        for prompt in (h3["prompt"], sd2["prompt"]):
            for phrase in ("急声催促", "仅画外参与", "听见呼喊", "机位 C2 的照明预览", "机位 C2 的空间画框",
                           "猛指船头", "食指伸出越过门框", "手指落点切反应", "低机位"):
                self.assertIn(phrase, prompt)
        self.assertNotIn("budget_limit", sd2)
        self.assertIn("@Image2", sd2["prompt"])
        self.assertNotIn("<Picture", sd2["prompt"])

    def test_costume_turnaround_is_bound_to_one_character_on_both_routes(self):
        self.refs["board"] = dict(role="body_board", character_id="女儿", sha256="f" * 64)
        self.rows.append(dict(key="board", artifact_id=fixed("board"), sha256="f" * 64))
        self.request["references"]["images"].append(dict(artifact_id=fixed("board"), purpose="body_board"))
        self.quote["reference_mapping"].append(dict(artifact_id=fixed("board"), tag="<Picture 3>"))
        for tag in ("<Picture 3>", "@Image3"):
            if tag == "@Image3":
                self.fal()
            with self.subTest(tag=tag):
                prompt = self.compile()["prompt"]
                self.assertIn(tag + " 参考用途　女儿的全身造型三视图（正面、侧面、背面）。各格展示同一角色", prompt)
                self.assertIn("按本镜机位和分镜构图", prompt)

    def test_reverse_angle_does_not_inherit_previous_subject_or_prop_state(self):
        stale = "the visible actor stays offscreen; seal stays on the ledger"
        self.refs["face"] = dict(role="identity", character_id="女儿", sha256="f" * 64)
        self.refs["seal"] = dict(role="prop", sha256="0" * 64)
        for index, key in enumerate(("face", "seal"), 3):
            self.rows.append(dict(key=key, artifact_id=fixed(key), sha256=self.refs[key]["sha256"]))
            self.request["references"]["images"].append(dict(artifact_id=fixed(key), purpose=stale))
            self.quote["reference_mapping"].append(dict(artifact_id=fixed(key), tag=f"<Picture {index}>", purpose=stale))
        self.shot["reference_notes"] = {"seal": "交印由插入镜覆盖，本镜印在下框外。"}
        for route in ("h3", "fal"):
            with self.subTest(route=route):
                if route == "fal":
                    self.fal()
                compiled = self.compile()
                face, seal = compiled["references"]["images"][-2:]
                self.assertIn("女儿的面部身份（本镜画内）", face["purpose"])
                self.assertIn("本镜印在下框外", seal["purpose"])
                self.assertNotIn(stale, str(compiled))
                self.assertEqual(self.request["references"]["images"][-1]["purpose"], stale)

    def test_reference_note_follows_reviewed_input_across_channels(self):
        self.refs["board"] = dict(role="body_board", character_id="女儿", sha256="f" * 64)
        self.rows.append(dict(key="board", artifact_id=fixed("board"), sha256="f" * 64))
        self.request["references"]["images"].append(dict(artifact_id=fixed("board"), purpose="body_board"))
        self.quote["reference_mapping"].append(dict(artifact_id=fixed("board"), tag="<Picture 3>"))
        note = "上排锁脸，下排人台只取衣层与袖口。"
        self.shot["reference_notes"] = {"board": note}
        for tag in ("<Picture 3>", "@Image3"):
            if tag == "@Image3":
                self.fal()
            line, = [line for line in self.compile()["prompt"].splitlines() if note in line]
            self.assertTrue(line.startswith(tag + " "))
            self.assertIn("同一角色", line)

    def test_unbound_reference_note_identifies_missing_input(self):
        self.shot["reference_notes"] = {"old-board": "只取袖口。"}
        with self.assertRaisesRegex(ValueError, "old-board"):
            self.compile()

    def test_first_frame_must_be_a_separate_matching_photographic_input(self):
        self.request["image_guidance"] = "first_frame"
        self.shot["first_frame_sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "opening frame"):
            self.compile()
        ident = "opening"
        self.request["references"]["images"].insert(0, {"artifact_id": fixed(ident), "purpose": "first_frame"})
        self.rows.append(dict(key=ident, artifact_id=fixed(ident), sha256="f" * 64))
        self.shot["first_frame_sha256"] = "f" * 64
        self.quote["reference_mapping"] = [dict(artifact_id=slot["artifact_id"], tag=f"<Picture {i}>")
                                           for i, slot in enumerate(self.request["references"]["images"], 1)]
        compiled = self.compile()
        self.assertIn("第零帧", compiled["prompt"])
        self.assertEqual(compiled["image_guidance"], "first_frame")
        self.assertEqual(compiled["references"]["images"][0],
                         {"artifact_id": fixed(ident), "purpose": "写实起幅参考"})
        from channel_contract import validate_capability
        compiled["mode"] = "reference_to_video"
        compiled["references"].setdefault("videos", [])
        compiled["references"].setdefault("audios", [])
        with self.assertRaisesRegex(ValueError, "one first_frame image"):
            validate_capability(compiled, {"modes": ["reference_to_video"]})
        self.request.update(route="h3-singularity", quality_profile="du-0", mode="reference_to_video")
        self.request["references"] = dict(images=self.request["references"]["images"][:1], videos=[], audios=[])
        self.shot["review_only"] = self.refs
        self.quote["reference_mapping"] = self.quote["reference_mapping"][:1]
        single = self.compile()
        self.assertEqual(single["references"], self.request["references"])
        self.assertIn("第零帧", single["prompt"])
        validate_capability(single, {"modes": ["reference_to_video"]})
        self.fal()
        with self.assertRaisesRegex(ValueError, "parameters"):
            self.compile()
        self.request.pop("image_guidance")
        with self.assertRaisesRegex(ValueError, "route guidance differ"):
            self.compile()

    def test_missing_light_unmapped_slot_and_stale_book(self):
        self.quote["reference_mapping"].reverse()
        self.quote["reference_mapping"][0]["tag"] = "<Picture 1>"
        with self.assertRaisesRegex(ValueError, "preflight tag"):
            self.compile()
        self.fal()
        self.request["references"]["images"].pop()
        with self.assertRaisesRegex(ValueError, "missing scene inputs: light"):
            self.compile()
        self.shot["book_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "matching review book"):
            self.compile()

    def test_acting_order_preserved_without_duplicate_instructions(self):
        direction = self.entry["direction"]
        direction["performance"] = "对方先抽走合同，她才扣上笔帽。"
        first, last = "合同离开笔尖。", "她扣上笔帽。"
        direction["events"] = [dict(id="E1", description=first), dict(id="E2", description=last)]
        for channel in ("h3", "fal"):
            if channel == "fal":
                self.fal()
            self.shot.update(beats=[first, last], acting_event_id="E2")
            prompt = self.compile()["prompt"]
            self.assertLess(prompt.index(first), prompt.index(last))
            self.assertEqual(prompt.count(last), 1)
            for beats in ([last, first], [first], [first, "他扣上笔帽。"], [first, last, "她又放开笔帽。"]):
                self.shot["beats"] = beats
                with self.assertRaisesRegex(ValueError, "acting handoff"):
                    self.compile()
            self.shot.update(beats=[first, last], acting_event_id="missing")
            with self.assertRaisesRegex(ValueError, "acting handoff"):
                self.compile()
            del self.shot["acting_event_id"]
            for beats in ([last, first], ["她先扣上笔帽，对方随后才把合同抽走。"]):
                self.shot["beats"] = beats
                with self.assertRaisesRegex(ValueError, "beat order"):
                    self.compile()
            self.shot["beats"] = ["对方把合同抽走后，她才扣上笔帽。"]
            self.assertIn(self.shot["beats"][0], self.compile()["prompt"])

    def test_acting_order_separates_a_conflict_from_a_deliberate_second_event(self):
        direction = self.entry["direction"]
        first, last = "她先低头，他才抬眼。", "他先抬眼，她才低头。"
        direction["events"] = [dict(id="E1", description=first), dict(id="E2", description=last)]
        self.shot.update(beats=[first, last], acting_event_id="E2")
        direction["performance"] = "两次见面，彼此态度已变。"
        self.assertIn(last, self.compile()["prompt"])
        direction["performance"] = first
        direction["events"] = direction["events"][1:]
        self.shot["beats"] = [last]
        with self.assertRaisesRegex(ValueError, "beat order"):
            self.compile()

    def test_packet_beats_cannot_drop_or_replace_signed_action(self):
        self.shot["beats"] = ["话音刚落。"]
        for key in ("performance", "camera", "edit", "purpose"):
            old = self.entry["direction"][key]
            self.entry["direction"][key] = " "
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "missing signed shot direction"):
                self.compile()
            self.entry["direction"][key] = old
        self.entry["direction"]["events"][0]["description"] = ""
        with self.assertRaisesRegex(ValueError, "signed shot event"):
            self.compile()

    def test_seedance_spoken_lines_and_action_survive_switch(self):
        beat = '父喊 <d>[Mandarin Chinese] 前面有人！</d> 女儿回头 <d>[English] Wait < 3!</d>'
        self.shot['beats'] = [beat, '放下手。']
        self.assertIn(beat, self.compile()['prompt'])
        self.fal()
        self.assertIn('父喊 用Mandarin Chinese说“前面有人！” 女儿回头 用English说“Wait < 3!”', self.compile()['prompt'])
        for bad in ('<d>[English] missing close', 'no opening</d>', '<d>[ ] text</d>', '<d>[English] </d>'):
            self.shot['beats'] = [bad]
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'dialogue'):
                self.compile()

    def test_seedance_rejects_h3_controls_even_with_clean_profile(self):
        self.fal()
        for key, value in [('audio_guidance', 'timeline'), ('image_guides', [])]:
            self.request[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                self.compile()
            del self.request[key]

    def test_timed_audio_requirement_follows_intent(self):
        self.shot['requires_audio_timeline'] = True
        self.request['audio_guidance'] = 'timeline'
        with self.assertRaisesRegex(ValueError, 'original audio timeline'):
            self.compile()
        self.rows.append(dict(key='line', artifact_id=fixed('line'), sha256='a' * 64))
        self.request['references']['audios'] = [dict(artifact_id=fixed('line'), purpose='同期报信')]
        self.shot['reference_notes'] = dict(line='同期报信')
        self.quote['reference_mapping'].append(dict(artifact_id=fixed('line'), tag='<Audio 1>'))
        self.assertIn('同期报信', self.compile()['prompt'])
        self.fal()
        del self.request['audio_guidance']
        with self.assertRaisesRegex(ValueError, 'original audio timeline'):
            self.compile()

    def test_reject_approval_fields_in_envelope_and_request(self):
        self.fal()
        for key in ("approval_id", "approval", "approved", "budget_approved", "budget", "quote_id"):
            for template in ({"arguments": self.request, key: None},
                             {"arguments": {**self.request, key: None}}):
                with self.assertRaisesRegex(ValueError, "unsupported_parameter: " + key):
                    compile_request(self.shot, template, self.quote, self.rows, self.index)

    def test_fal_rejects_execution_limits(self):
        self.fal()
        for budget in [None, "0", "0.10", "NaN"]:
            self.request["budget_limit"] = budget
            with self.subTest(budget=budget), self.assertRaisesRegex(ValueError, "unsupported_parameter"):
                self.compile()

    def test_wrong_light_camera_and_unknown_channel(self):
        self.refs["light"]["camera_id"] = "wrong"
        with self.assertRaisesRegex(ValueError, "camera or space revision changed"):
            self.compile()
        self.request["route"] = "other"
        with self.assertRaisesRegex(ValueError, "no verified prompt dialect"):
            self.compile()
