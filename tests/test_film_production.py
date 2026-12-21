"""1.0 creative handoffs: preserve review text, actual references and sampled events."""
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1] / "skills"
SOURCES = json.loads((ROOT.parent / "src/hub-skill-release/source_names.json").read_text(encoding="utf-8"))


def load(skill, script):
    path = ROOT / SOURCES["x-verdantflare-" + skill] / "scripts" / (script + ".py")
    spec = importlib.util.spec_from_file_location(script, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


review = load("short-drama", "project_review")
editing = load("video-edit", "check_edit")
channels = load("directing", "compile_prompt")


def uid(n):
    return f"10000000-0000-7000-8000-{n:012x}"


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = {"project_id": uid(1), "revision_id": uid(2), "manifest": {
            "project_id": uid(1), "files": [{"role": "review", "file_id": uid(3),
                "path": "README.md", "content_ref": {"version_id": uid(4)}}]}}
        self.event = {"kind": "proposal", "id": "R01", "scope": "SC01", "purpose": "分镜",
                      "source": "导演稿", "dimension": "景别", "note": "先见手",
                      "materials": [{"file_id": uid(3), "revision_id": uid(2), "sha256": "c"*64}]}
        self.original = "人工首段。\r\n\r\n尾部空行\r\n"

    def update(self, initial=None, old=None, binding=None):
        return review.prepare(self.snapshot, self.event, uid(5), old, binding, initial)

    def set_old(self, path, text):
        entry = {"role": "review", "file_id": uid(6), "path": path, "content_ref": {"version_id": uid(7)}}
        self.snapshot["manifest"]["files"].append(entry)
        return {**entry, "text": text, "sha256": hashlib.sha256(text.encode()).hexdigest(),
                "revision_id": self.snapshot["revision_id"]}

    def test_create_then_repeat_and_conflict(self):
        update = self.update(initial=self.original)["arguments"]["changes"]["upsert_files"][0]
        self.assertEqual(update["path"], "project.review.md")
        self.assertTrue(update["text"].startswith(self.original))
        self.assertNotIn("file_id", update)
        old = self.set_old(update["path"], update["text"])
        self.assertEqual(self.update(old=old)["state"], "already_recorded")
        self.event["note"] += "意见不同"
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.update(old=old)

    def test_marker_boundaries_and_fences(self):
        marker, body = review.render_event(self.event)
        end = "<!-- vf-review-end:R01 -->"
        record = marker + "\n" + body + "\n" + end
        self.assertEqual(review.recorded_events(record + "\n人工续写"), ({"R01": body}, {}))
        self.assertEqual(review.recorded_events("~~~md\n" + record + "\n~~~"), ({}, {}))
        self.assertEqual(review.recorded_events(marker + "\n" + body), ({}, {"R01": body}))
        with self.assertRaisesRegex(ValueError, "digest"):
            review.recorded_events(record.replace("先见手", "已修改"))
        with self.assertRaisesRegex(ValueError, "delimiters"):
            review.recorded_events(record.replace("end:R01", "end:R02"))
        self.assertEqual(review.recorded_events(marker + "\r\n" + body + "\r\n" + end), ({"R01": body}, {}))

    def test_plan_edits_preserve_manual_lines_and_history(self):
        first = self.update(initial="人工行\r\n原方案\r\n人工尾段")["arguments"]["changes"]["upsert_files"][0]
        old = self.set_old("project.review.md", first["text"])
        self.event.update(id="R02", plan_edit={"before": "原方案", "after": "修订机位"})
        second = self.update(old=old)["arguments"]["changes"]["upsert_files"][0]
        self.assertTrue(second["text"].startswith(old["text"].replace("原方案", "修订机位")))
        self.assertEqual(second["file_id"], old["file_id"])
        old.update(text=second["text"], sha256=review.digest(second["text"].encode()))
        self.assertEqual(self.update(old=old)["state"], "already_recorded")
        self.event["id"] = "R03"
        with self.assertRaisesRegex(ValueError, "changed or ambiguous"):
            self.update(old=old)
        self.event["plan_edit"]["before"] = "维度　景别"
        with self.assertRaisesRegex(ValueError, "changed or ambiguous"):
            self.update(old=old)

    def test_existing_binding_and_revision(self):
        old = self.set_old("review/plan.md", self.original)
        update = self.update(old=old, binding=uid(6))["arguments"]["changes"]["upsert_files"][0]
        self.assertEqual(update["file_id"], uid(6))
        self.assertTrue(update["text"].startswith(self.original))
        old["revision_id"] = uid(8)
        with self.assertRaisesRegex(ValueError, "revision"):
            self.update(old=old, binding=uid(6))

    def test_continue_legacy_book(self):
        old = self.set_old("notes/review.md", self.original)
        update = self.update(old=old, binding=old["file_id"])["arguments"]["changes"]["upsert_files"][0]
        self.assertEqual((update["path"], update["file_id"]), (old["path"], old["file_id"]))
        self.assertTrue(update["text"].startswith(self.original))
        with self.assertRaisesRegex(ValueError, "--binding"):
            self.update(initial=self.original)
        self.set_old("notes/camera.md", self.original)
        with self.assertRaisesRegex(ValueError, "--binding"):
            self.update(initial=self.original)

    def test_no_false_document(self):
        with self.assertRaisesRegex(ValueError, "binding"):
            self.update(binding=uid(8), initial=self.original)
        with self.assertRaisesRegex(ValueError, "Markdown"):
            self.set_old("review.png", self.original)
            self.update(binding=uid(6))


class CutTests(unittest.TestCase):
    def setUp(self):
        self.cut = {"source": "S01", "source_frames": 48, "source_fps": "24000/1001",
                    "in": 2, "out": 42, "speed": "5/4", "events": {"react": [8,11]}}
        self.plan = {"timeline_fps": "30000/1001", "required_events": ["react"], "cuts": [self.cut]}

    def test_exact_rate_mapping(self):
        self.assertEqual(editing.check_edit(self.plan)["events"]["react"], [6,9])

    def test_cropped_last_frame(self):
        self.cut["out"] = 10
        with self.assertRaisesRegex(ValueError, "outside"):
            editing.check_edit(self.plan)

    def test_missing_required_event(self):
        self.plan["required_events"].append("release")
        with self.assertRaisesRegex(ValueError, "missing"):
            editing.check_edit(self.plan)

    def test_skipped_frame_and_insufficient_window(self):
        self.cut.update(speed="5/2", events={"react":[3,4]})
        with self.assertRaisesRegex(ValueError, "insufficient"):
            editing.check_edit(self.plan)
        self.cut.update(speed="5/4", events={"react":[8,11]})
        self.plan["min_visible_frames"] = {"react":4}
        with self.assertRaisesRegex(ValueError, "insufficient"):
            editing.check_edit(self.plan)


class ChannelTests(unittest.TestCase):
    def setUp(self):
        self.refs = [{"kind": "image","artifact_id":"photo","sha256":"a"*64,"purpose":"面部","retain":"保留身份"}]
        self.shot = {"references":self.refs,"summary":"停手","beats":["抬眼"],"styles":["北窗光"],"sound":"室内声","music":"无"}
        self.request = {"route":"h3-fasth3","model":"minimax-h3-ref2va","references":{"images":[{"artifact_id":"photo","purpose":"面部"}]}}
        self.mapping = {"reference_mapping":[{"artifact_id":"photo","tag":"<Picture 1>"}]}

    def test_two_dialects(self):
        prompt = channels.compile_prompt(self.shot,self.request,self.mapping,self.refs)
        self.assertIn("retention_analysis:", prompt)
        self.assertIn("<Picture 1>", prompt)
        self.request.update(route="fal",model="bytedance-seedance-2.0-reference-to-video")
        result = channels.compile_prompt(self.shot,self.request,{},self.refs)
        self.assertIn("@Image1", result)
        self.assertNotIn("<Picture", result)

    def test_wrong_route_or_camera_reference_number(self):
        self.mapping['reference_mapping'][0]['tag'] = '<Picture 2>'
        with self.assertRaisesRegex(ValueError, 'preflight tag'):
            channels.compile_prompt(self.shot,self.request,self.mapping,self.refs)
        self.request['route'] = 'fal'
        with self.assertRaisesRegex(ValueError, 'dialect'):
            channels.compile_prompt(self.shot,self.request,self.mapping,self.refs)

    def test_changed_input_rejected(self):
        with self.assertRaisesRegex(ValueError, "digest"):
            channels.compile_prompt(self.shot,self.request,self.mapping,[{"artifact_id":"photo","sha256":"b"*64}])
        self.request["references"]["images"][0]["purpose"]="动作"
        with self.assertRaisesRegex(ValueError, "purpose"):
            channels.compile_prompt(self.shot,self.request,self.mapping,self.refs)


if __name__ == "__main__":
    unittest.main()
