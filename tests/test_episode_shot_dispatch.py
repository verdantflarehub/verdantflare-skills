import copy
import hashlib
import importlib.util
import json
from io import BytesIO
from PIL import Image
from pathlib import Path
import tempfile
import unittest
import wave

module_path = Path(__file__).resolve().parents[1] / "skills/verdantflare-director-episode/scripts/scene_book.py"
spec = importlib.util.spec_from_file_location("episode_scene_book", module_path)
episode = importlib.util.module_from_spec(spec)
spec.loader.exec_module(episode)


class EpisodeDispatchTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        assets = {}

        def source(key, suffix):
            filename = key + suffix
            data = key.encode()
            if suffix == ".png":
                buffer = BytesIO()
                colour = tuple(hashlib.sha256(data).digest()[:3])
                Image.new("RGB", (8, 8), colour).save(buffer, format="PNG")
                data = buffer.getvalue()
            (self.root / filename).write_bytes(data)
            return {"path": filename, "sha256": hashlib.sha256(data).hexdigest()}

        def image(key, role, **binding):
            assets[key] = {**source(key, ".png"), "label": key, "role": role, **binding}
            return key

        space = {**source("room", ".blend"), "purpose": "scale"}
        space_binding = {"space_sha256": space["sha256"]}
        actor = {"id": "A", "presence": "in", "continuity": "dry", "scene_intent": "warn B",
                 "biography": {**source("bio", ".md"), "revision": "r1", "character_id": "A"},
                 "face": image("face", "identity", character_id="A"),
                 "look": image("coat", "wardrobe", character_id="A")}
        actor["body_views"] = {angle: image(angle, "body_view", character_id="A", look_id="coat", angle=angle)
                               for angle in ("front", "side", "back")}
        shots = []
        for camera in ["C1", "C2"]:
            camera_binding = {"camera_id": camera, **space_binding}
            shots.append({"id": camera, "camera_id": camera, "cast": ["A"], "offscreen_cast": [],
                          "camera": "mid", "edit": "cut", "purpose": "reaction", "performance": "looks up",
                          "board": image("board" + camera, "frame"), "events": ["e"], "props": [],
                          "camera_frame": image(camera, "camera_frame", **camera_binding),
                          "lighting_preview": image("light" + camera, "lighting", **camera_binding)})
        self.scene = {"id": "S", "title": "test", "entry": "in", "exit": "out", "dramatic_change": "warn",
                      "lighting": "window", "sound": "voice", "events": {"e": "heard"}, "cast": [actor],
                      "reading_goals": {}, "props": [], "floorplan": image("floor", "space"), "light_plot": image("plot", "lighting"),
                      "camera_plot": image("cameras", "cameras", **space_binding),
                      "elevation": image("sideplot", "elevation", **space_binding), "space_source": space,
                      "shots": shots}
        self.plan = {"title": "demo", "direction": "urgent", "scene_order": ["S"], "scenes": [self.scene],
                     "assets": assets, "bind_references": True}

    def compile(self):
        book, media = episode.scene_book(self.plan, self.root)
        index = json.loads(media["shot-references.json"])
        self.assertEqual(index["book_sha256"], hashlib.sha256(book.encode()).hexdigest())
        for shot in index["shots"].values():
            self.assertEqual(shot["direction"]["dramatic_change"], self.scene["dramatic_change"])
        return index

    def test_revision_hold_scopes_dispatch_and_can_resume_original_shot(self):
        note = self.root / "review.md"
        note.write_text("C1 退修：听到喊声后应立即抬眼")
        hold = {"task": "original-task", "owner": "acting", "reason": "late reaction",
                "resume": "verify cut against shout",
                "review": {"path": note.name, "sha256": hashlib.sha256(note.read_bytes()).hexdigest()}}
        baseline = self.compile()["shots"]
        self.scene["revision_holds"] = {"C1": hold}
        held = self.compile()
        self.assertEqual(held["shots"], {"C2": baseline["C2"]})
        self.assertIn("original-task", str(held["blocked_shots"]["C1"]))
        note.write_text("new revision")
        self.assertIn("changed reference bytes", str(self.compile()["blocked_shots"]["C1"]))
        self.scene["revision_holds"] = {"typo": hold}
        with self.assertRaisesRegex(ValueError, "本场镜号"):
            self.compile()
        self.scene["revision_holds"].clear()
        self.assertEqual(self.compile()["shots"], baseline)

    def test_reviewed_beat_controls_only_the_assigned_shot(self):
        del self.scene["reading_goals"]
        with self.assertRaisesRegex(ValueError, "缺执行导演"):
            episode.scene_book(self.plan, self.root)
        question = "Can we see the receiving palm before release?"
        self.scene["reading_goals"] = {"C1": {"e": question}}
        self.assertIn("C1", self.compile()["blocked_shots"])
        image = dict(self.plan["assets"]["C1"], role="coverage")
        self.plan["assets"]["contact"] = image
        shot = self.scene["shots"][0]
        review = {"question": question, "evidence": "contact", "evidence_sha256": image["sha256"],
                  "board_sha256": self.plan["assets"]["boardC1"]["sha256"],
                  "camera_frame_sha256": image["sha256"], "observation": "Thumb meets the book edge",
                  "outcome": "unreadable"}
        shot["reading_reviews"] = {"e": review}
        self.assertIn("C1", self.compile()["blocked_shots"])
        review["outcome"] = "readable"
        index = self.compile()
        self.assertEqual(index["shots"]["C1"]["reading_reviews"]["e"]["sha256"], image["sha256"])
        for key in ("board_sha256", "camera_frame_sha256", "evidence_sha256", "question"):
            with self.subTest(key=key):
                old = review[key]
                review[key] = "stale"
                index = self.compile()
                self.assertNotIn("C1", index["shots"])
                self.assertIn("C2", index["shots"])
                review[key] = old
        image["camera_id"] = "C2"
        self.assertIn("C1", self.compile()["blocked_shots"])
        self.scene["reading_goals"] = {}
        self.assertIn("C1", self.compile()["blocked_shots"])

    def test_sound_handoff_inherits_room_and_retains_per_shot_issues(self):
        with wave.open(str(self.root / "room.wav"), "wb") as sound:
            sound.setparams((1, 2, 48000, 0, "NONE", ""))
            sound.writeframes(bytes(2048))
        data = (self.root / "room.wav").read_bytes()
        self.plan["assets"]["bed"] = {"path": "room.wav", "role": "sound", "label": "room tone",
                                      "sha256": hashlib.sha256(data).hexdigest()}
        self.scene["sound_sources"] = ["bed"]
        second = self.scene["shots"][1]
        second["sound"] = "The door opens on the platform."
        second["sound_sources"] = ["bed", "missing"]
        book, media = episode.scene_book(self.plan, self.root)
        shots = json.loads(media["shot-references.json"])["shots"]
        self.assertEqual(media["room.wav"], data)
        self.assertEqual(shots["C1"]["sound"]["issues"], [])
        self.assertEqual(shots["C1"]["sound"]["sources"], shots["C2"]["sound"]["sources"])
        self.assertEqual(shots["C2"]["sound"]["shot"], second["sound"])
        self.assertIn("missing", shots["C2"]["sound"]["issues"][0])
        self.assertIn(second["sound"], book)
        self.assertNotIn("bed", shots["C2"]["references"])

        for bad in (data[:-128], data[:44], b"named as audio"):
            with self.subTest(size=len(bad)):
                (self.root / "room.wav").write_bytes(bad)
                self.plan["assets"]["bed"]["sha256"] = hashlib.sha256(bad).hexdigest()
                _, media = episode.scene_book(self.plan, self.root)
                sound = json.loads(media["shot-references.json"])["shots"]["C1"]["sound"]
                self.assertNotIn("room.wav", media)
                self.assertEqual(sound["sources"], {})
                self.assertIn("audio", sound["issues"][0])

    def test_cast_sheet_is_scoped_to_its_shot_and_pins_each_source(self):
        before = self.compile()["shots"]["C2"]
        shot = self.scene["shots"][0]
        shot["cast_sheets"] = {"A": "sheet_and_face"}
        index = self.compile()
        self.assertEqual(before, index["shots"]["C2"])
        entry = index["shots"]["C1"]
        sheet = entry["references"][entry["actors"]["A"]["cast_sheet"]]
        self.assertEqual(set(entry["references"]), {"face", "C1", "lightC1", entry["actors"]["A"]["cast_sheet"]})
        self.assertEqual(sheet["character_id"], "A")
        sources = {"face": "face", "costume": "coat", "front": "front", "side": "side", "back": "back"}
        for field, key in sources.items():
            self.assertEqual(sheet["panels"][field]["source_sha256"], self.plan["assets"][key]["sha256"])
        shot["opening_lighting"] = "lightC1"
        self.assertIn("C1", self.compile()["blocked_shots"])
        shot["cast_sheets"] = {"absent": "sheet"}
        self.assertIn("画内人物", " ".join(self.compile()["blocked_shots"]["C1"]))

    def test_shot_intent_replaces_only_this_cameras_direction(self):
        before = self.compile()["shots"]
        shot = self.scene["shots"][0]
        shot["cast_intent"] = {"A": "Faces B and stops the lesson as the warning starts."}
        after = self.compile()["shots"]
        old = before["C1"]["narrative_cast"]["A"]
        self.assertEqual(after["C1"]["narrative_cast"]["A"], {**old, "scene_intent": shot["cast_intent"]["A"]})
        self.assertEqual(before["C2"], after["C2"])
        for overrides in ({"absent": "warn"}, {"A": " "}, []):
            shot["cast_intent"] = overrides
            invalid = self.compile()
            self.assertIn("C1", invalid["blocked_shots"])
            self.assertEqual(before["C2"], invalid["shots"]["C2"])

    def test_bound_channel_capacity_is_local_to_one_shot(self):
        scope = {"route": "local", "model": "video"}
        path = self.root / "channel.json"
        shot = self.scene["shots"][0]
        count = len(self.compile()["shots"]["C1"]["references"])
        for limits, expected in (({"images": count, "total": count}, None),
                                 ({"images": count - 1}, "图像上限"),
                                 ({"images": count + 1, "total": count - 1}, "总参考上限"),
                                 ({"images": True}, "上限无效"),
                                 ({}, "缺少")):
            with self.subTest(limits=limits):
                path.write_text(json.dumps({**scope, "reference_limits": limits}))
                shot["video_capability"] = {**scope, "path": path.name,
                                            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                index = self.compile()
                self.assertIn("C2", index["shots"])
                if expected is None:
                    self.assertEqual(index["shots"]["C1"]["video_capability"], shot["video_capability"])
                else:
                    self.assertNotIn("C1", index["shots"])
                    self.assertIn(expected, " ".join(index["blocked_shots"]["C1"]))
        shot["video_capability"]["model"] = "other-model"
        self.assertIn("模型", " ".join(self.compile()["blocked_shots"]["C1"]))

    def test_same_packed_views_do_not_erase_a_co_star(self):
        first = self.scene["cast"][0]
        first["pack_views"] = True
        other = copy.deepcopy(first)
        other["id"] = "B"
        other["biography"]["character_id"] = "B"
        self.scene["cast"].append(other)
        self.scene["shots"][0]["cast"].append("B")
        assets = self.plan["assets"]
        for field in ("face", "look"):
            key = first[field]
            other[field] = "B-" + key
            assets[other[field]] = dict(assets[key], character_id="B")
        for angle, key in first["body_views"].items():
            other_key = "B-" + key
            other["body_views"][angle] = other_key
            assets[other_key] = dict(assets[key], character_id="B", look_id=other["look"])
        index = self.compile()
        self.assertEqual(set(index["shots"]), {"C2"})
        self.assertIn("C1 A 与 B 的三视图合图相同", str(index["blocked_shots"]["C1"]))
        board = index["shots"]["C2"]["actors"]["A"]["board"]
        self.assertEqual(index["shots"]["C2"]["references"][board]["character_id"], "A")

        for actor in self.scene["cast"]:
            actor["pack_views"] = False
        separate = self.compile()
        self.assertEqual(set(separate["shots"]), {"C2"})
        self.assertIn("A 与 B 的三视图相同", str(separate["blocked_shots"]["C1"]))

    def test_each_shot_carries_its_own_light(self):
        index = self.compile()
        self.assertFalse(index["blocked_shots"])
        self.assertEqual(index["version"], 3)
        for camera, shot in index["shots"].items():
            self.assertEqual(shot["lighting_preview"], "light" + camera)
            self.assertIn("light" + camera, shot["references"])
            self.assertEqual(shot["narrative_cast"]["A"]["scene_intent"], "warn B")
            self.assertEqual(shot["direction"]["performance"], "looks up")
            self.assertEqual(shot["direction"]["events"], [{"id": "e", "description": "heard"}])
            self.assertEqual(set(shot["actors"]["A"]["views"]), {"front", "side", "back"})

    def test_unusable_biography_blocks_participating_shots(self):
        actor = self.scene["cast"][0]
        self.scene["shots"][1]["cast"] = []
        for data in (b"", "　\n".encode(), b"\x89PNG", b"\x00bio"):
            with self.subTest(data=data):
                (self.root / actor["biography"]["path"]).write_bytes(data)
                actor["biography"]["sha256"] = hashlib.sha256(data).hexdigest()
                index = self.compile()
                self.assertEqual(set(index["shots"]), {"C2"})
                self.assertIn("bio.md", str(index["blocked_shots"]["C1"]))

    def test_unreadable_light_with_correct_digest_is_excluded(self):
        item = self.plan["assets"]["lightC1"]
        path = self.root / item["path"]
        data = path.read_bytes()[:50]
        path.write_bytes(data)
        item["sha256"] = hashlib.sha256(data).hexdigest()
        _, media = episode.scene_book(self.plan, self.root)
        index = json.loads(media["shot-references.json"])
        self.assertEqual(set(index["shots"]), {"C2"})
        self.assertIn("lightC1.png: image cannot be decoded", str(index["blocked_shots"]["C1"]))
        self.assertNotIn(item["path"], media)

    def test_scene_light_is_shared_and_shot_light_stays_local(self):
        self.scene["lighting"] = "门后暖灯"
        self.scene["shots"][0]["lighting"] = "回身后暖光只照到肩背"
        book, media = episode.scene_book(self.plan, self.root)
        shots = json.loads(media["shot-references.json"])["shots"]
        self.assertIn("回身后暖光只照到肩背", book)
        self.assertIn("回身后暖光只照到肩背", shots["C1"]["direction"]["lighting"])
        self.assertIn("门后暖灯", shots["C2"]["direction"]["lighting"])
        self.assertNotIn("只照到肩背", shots["C2"]["direction"]["lighting"])
        self.scene["shots"][0]["lighting"] = " "
        self.assertEqual(set(self.compile()["blocked_shots"]), {"C1"})

    def test_wrong_light_blocks_only_one_shot(self):
        self.scene["shots"][0]["lighting_preview"] = "lightC2"
        index = self.compile()
        self.assertEqual(set(index["shots"]), {"C2"})
        self.assertIn("camera_id", str(index["blocked_shots"]["C1"]))

    def test_missing_camera_blocks_only_one_shot(self):
        del self.scene["shots"][0]["camera_frame"]
        index = self.compile()
        self.assertEqual(set(index["shots"]), {"C2"})
        self.assertIn("C1", index["blocked_shots"])

    def test_old_proposal_is_readable_but_not_dispatched(self):
        del self.scene["cast"][0]["biography"]
        del self.scene["cast"][0]["body_views"]
        self.assertEqual(set(self.compile()["blocked_shots"]), {"C1", "C2"})

    def test_missing_shot_board_stops_only_that_camera(self):
        (self.root / "boardC1.png").unlink()
        index = self.compile()
        self.assertEqual(set(index["shots"]), {"C2"})
        issues = " ".join(index["blocked_shots"]["C1"])
        self.assertIn("boardC1.png", issues)
        self.assertNotIn(str(self.root), issues)

    def test_missing_room_only_blocks_its_own_scene(self):
        other = copy.deepcopy(self.scene)
        other["id"] = "S2"
        for shot in other["shots"]:
            shot["id"] += "-other"
        self.plan["scenes"].append(other)
        self.plan["scene_order"].append("S2")
        del self.scene["space_source"]
        index = self.compile()
        self.assertEqual(set(index["shots"]), {"C1-other", "C2-other"})
        self.assertEqual(set(index["blocked_shots"]), {"C1", "C2"})
        self.assertIn("固定空间参考", str(index["blocked_shots"]["C1"]))

    def test_prop_state_follows_only_its_shot(self):
        self.plan["assets"]["seal"] = {**self.plan["assets"]["boardC1"], "role": "prop"}
        self.scene["props"] = [{"asset": "seal", "continuity": "on ledger"}]
        first, second = self.scene["shots"]
        first["props"] = second["props"] = ["seal"]
        second["prop_continuity"] = {"seal": "father lifts seal with left hand"}
        book, media = episode.scene_book(self.plan, self.root)
        index = json.loads(media["shot-references.json"])
        self.assertEqual(index["shots"]["C1"]["prop_continuity"], {"seal": "on ledger"})
        self.assertEqual(index["shots"]["C2"]["prop_continuity"], second["prop_continuity"])
        self.assertIn("father lifts seal with left hand", book)
        for invalid in ({"seal": ""}, {"other": "on ledger"}, []):
            second["prop_continuity"] = invalid
            failed = self.compile()
            self.assertEqual(set(failed["blocked_shots"]), {"C2"})
            self.assertIn("C1", failed["shots"])

    def test_absent_prop_stops_only_the_shot_using_it(self):
        self.scene["props"] = [{"asset": "seal", "continuity": "A holds seal"}]
        self.scene["shots"][1]["props"] = ["seal"]
        index = self.compile()
        self.assertEqual(set(index["shots"]), {"C1"})
        self.assertIn("seal", str(index["blocked_shots"]["C2"]))

    def test_missing_one_body_view_keeps_other_shots_available(self):
        del self.scene["cast"][0]["body_views"]["back"]
        self.scene["shots"][1]["cast"] = []
        index = self.compile()
        self.assertEqual(set(index["shots"]), {"C2"})
        self.assertIn("三视图", str(index["blocked_shots"]["C1"]))

    def test_voice_only_person_needs_no_visual_views(self):
        speaker = copy.deepcopy(self.scene["cast"][0])
        speaker.update(id="B", voice_only=True)
        speaker["biography"]["character_id"] = "B"
        del speaker["body_views"]
        self.scene["cast"].append(speaker)
        self.scene["shots"][0]["offscreen_cast"] = ["B"]
        self.assertEqual(set(self.compile()["shots"]), {"C1", "C2"})

    def test_wrong_face_does_not_block_that_actors_offscreen_line(self):
        self.plan["assets"]["face"]["character_id"] = "other"
        self.scene["shots"][1].update(cast=[], offscreen_cast=["A"])
        index = self.compile()
        self.assertNotIn("缺少当场含头全身正侧背", str(index["blocked_shots"]))
        self.assertEqual(set(index["blocked_shots"]), {"C1"})
        self.assertEqual(set(index["shots"]["C2"]["narrative_cast"]), {"A"})
        self.assertNotIn("face", index["shots"]["C2"]["references"])
