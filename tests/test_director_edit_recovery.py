"""Exercise nested cut boundaries and fixed media ownership when reopening an edit."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/verdantflare-crew-editing/scripts"))
from reopen_edit import affected_picture_ranges, reopen
from project_review import render_event
from trace_sequence import trace


def uid(number):
    return f"10000000-0000-7000-8000-{number:012x}"


class EditRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.project, self.base, self.revision, self.book = map(uid, range(1, 5))
        self.edl = {"fps": 24, "source": {"shot": "shot.mp4"}, "edit": {
            "rough": {"master_first": 500, "segments": [["shot", 12, 4, "full"]]},
            "output": {"master_first": 100, "segments": [["rough", 2, 2, "center"], ["rough", 0, 2, "center"]]},
        }}
        self.handoff = {"project_id": self.project, "source_revision": self.base, "edl": self.edl,
                        "source_files": {}, "source_takes": {"shot": {
                            "source_task": "native", "delivery": "2k", "sha256": "a" * 64, "frames": 16}}}
        self.listed = ["native"]
        self.media = {}
        self.linked = "2k"
        self.output_digest = "a" * 64

    def call(self, name, args):
        if name == "project.open":
            return {"project_id": self.project, "revision_id": args["revision_id"], "manifest": {"files": [
                {"path": "project.review.md", "file_id": self.book, "role": "review", "content_ref": {"version_id": uid(5)}}]}}
        if name == "artifact.read":
            event = {"id": "edit", "kind": "implementation", "dimension": "framing", "scope": "chorus",
                     "purpose": "edit", "source": "two takes",
                     "note": "working cut\n供剪辑恢复的时间线与固定来源\n" + json.dumps(self.handoff),
                     "materials": [{"file_id": self.book, "revision_id": self.base, "sha256": "b" * 64}]}
            marker, body = render_event(event)
            text = marker + "\n" + body + "\n<!-- vf-review-end:edit -->\n"
            return {"text": text, "version": {"version_id": uid(5), "size": len(text.encode()),
                                              "sha256": sha256(text.encode()).hexdigest()}}
        if name == "video.list":
            self.assertEqual(args["project_id"], self.project)
            return {"tasks": [{"task_id": t} for t in self.listed]}
        self.assertEqual(name, "video.result")
        task = args["video_task_id"]
        return {"video_task_id": task, "status": "succeeded", "delivery": {"regenerate_2k_task_id": self.linked},
                "media": {"sha256": self.output_digest, **self.media}}

    def load(self):
        return reopen(self.call, self.project, self.revision, "edit", self.book)

    def test_source_correction_finds_each_nested_use_in_master_time(self):
        self.handoff["source_takes"]["alias"] = dict(self.handoff["source_takes"]["shot"])
        uses = affected_picture_ranges(self.handoff, "alias", 13, 15)["uses"]
        self.assertEqual([(row["master_frames"], row["source_frames"]) for row in uses
                          if row["sequence"] == "output"], [([100, 101], [14, 15]), ([103, 104], [13, 14])])
        self.assertEqual(affected_picture_ranges(self.handoff, "shot", 0, 12)["uses"], [])
        with self.assertRaisesRegex(ValueError, "exceed"):
            affected_picture_ranges(self.handoff, "shot", 15, 17)

    def test_same_file_bytes_under_different_project_identity_have_distinct_uses(self):
        fixed = {"file_id": uid(6), "content_ref": {"version_id": uid(7)}, "sha256": "a" * 64}
        self.handoff["source_takes"] = {}
        self.handoff["source_files"] = {"shot": fixed, "other": dict(fixed, file_id=uid(8))}
        self.assertEqual(affected_picture_ranges(self.handoff, "other", 12, 16)["uses"], [])
        self.assertEqual(len(affected_picture_ranges(self.handoff, "shot", 12, 16)["uses"]), 3)

    def test_reused_nested_sequence_preserves_source_offset_and_framing(self):
        segments = trace(self.load()["edl"], "output", 101, 103)["segments"]
        self.assertEqual([s["source_frames"] for s in segments], [[15, 16], [12, 13]])
        self.assertEqual([s["framing"] for s in segments[0]["path"]], ["center", "full"])

    def test_rejects_unlisted_original_unlinked_derivative_and_changed_digest(self):
        for attr, value, message in [("listed", [], "original task"), ("linked", "other", "not linked"),
                                     ("output_digest", "c" * 64, "digest differs")]:
            old = getattr(self, attr)
            with self.subTest(attr=attr), self.assertRaisesRegex(ValueError, message):
                setattr(self, attr, value)
                self.load()
            setattr(self, attr, old)

    def test_rejects_unbound_take_and_out_of_range(self):
        self.handoff["source_takes"]["shot"]["frames"] = 15
        with self.assertRaisesRegex(ValueError, "outside the recorded take"):
            self.load()
        self.handoff["source_takes"].clear()
        with self.assertRaisesRegex(ValueError, "source version missing"):
            self.load()

    def test_reopen_checks_reported_source_clock_before_using_frame_offsets(self):
        self.media = {"frames": 16, "frame_rate": "24/1"}
        self.assertEqual(self.load()["edl"], self.edl)
        self.media["frame_rate"] = "24000/1001"
        with self.assertRaisesRegex(ValueError, "frame rate"):
            self.load()
        self.media = {"frames": 15}
        with self.assertRaisesRegex(ValueError, "frame count"):
            self.load()

    def test_fixed_media_settles_missing_receipt_frame_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / "shot.mp4"
            media.write_bytes(b"test take")
            take = self.handoff["source_takes"]["shot"]
            take["sha256"] = self.output_digest = sha256(media.read_bytes()).hexdigest()
            args = (self.call, self.project, self.revision, "edit", self.book, root)
            with patch("reopen_edit.source_clock", return_value=(24, 16)) as clock:
                self.assertEqual(reopen(*args)["edl"], self.edl)
                clock.assert_called_once_with(media.resolve(), "ffprobe")
                take["frames"] = 18
                with self.assertRaisesRegex(ValueError, "actual frame count"):
                    reopen(*args)
                take["frames"] = 16
                media.write_bytes(b"other take")
                with self.assertRaisesRegex(ValueError, "differs from Studio version"):
                    reopen(*args)

    def test_rejects_cycle_and_interval_past_end(self):
        with self.assertRaisesRegex(ValueError, "exceed"):
            trace(self.edl, "output", 103, 105)
        self.edl["edit"]["rough"]["segments"] = [["output", 0, 4, "full"]]
        with self.assertRaisesRegex(ValueError, "cycle"):
            trace(self.edl, "output", 100, 101)
