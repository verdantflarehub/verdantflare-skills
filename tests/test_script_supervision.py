from copy import deepcopy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/verdantflare-crew-continuity/scripts'))
from script_supervision import report
sys.path.pop(0)


class ScriptSupervisionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "source").write_bytes(b"fixture")
        self.left = dict(id="a", beat="give", range=[1, 9], status="seen", note="seal visible",
                         exit={"holder": "father"})
        self.right = dict(id="b", beat="receive", range=[10, 18], status="unclear", note="sleeve occludes")
        self.take = dict(shot="S1", take="T1", source="source", fps="24000/1001", frames=20,
                         sha256=hashlib.sha256(b"fixture").hexdigest(), observations=[self.left, self.right])
        self.book = dict(scene="cabin", script_revision="r1", beats={"give": "offer", "receive": "receive"},
                         takes=[self.take], joins=[{"from": "a", "to": "b", "match": ["holder"]}])

    def check(self):
        return report(self.book, self.root)

    def test_unclear_action_cannot_cover_beat(self):
        out = self.check()
        self.assertEqual(out["missing_beats"], ["receive"])
        self.assertEqual(out["joins"][0]["pickup"]["source_frame"], 8)
        self.assertFalse(out["joins"][0]["trial_cut"])

    def test_pickup_new_take_preserves_first_result(self):
        take = deepcopy(self.take)
        take.update(shot="S2", take="T2", observations=[dict(self.right, id="c", status="seen",
                                                       entry={"holder":"father"}, note="visible")])
        self.book["takes"].append(take)
        self.book["joins"].append({"from":"a", "to":"c", "match":["holder"]})
        out = self.check()
        self.assertEqual(out["missing_beats"], [])
        self.assertEqual([item["trial_cut"] for item in out["joins"]], [False, True])
        self.assertEqual(out["observations"]["c"]["fps"], "24000/1001")

    def test_wrong_holder_or_unknown_dimension(self):
        self.right.update(status="seen", entry={"holder":"daughter"})
        self.book["joins"][0]["match"].append("wetness")
        cut = self.check()["joins"][0]
        self.assertEqual((cut["trial_cut"],cut["conflicts"],cut["unknown"]), (False,["holder"],["wetness"]))

    def test_missing_next_take_and_unseen_previous(self):
        self.book["joins"][0]["to"] = None
        self.assertEqual(self.check()["joins"][0]["pickup"]["state"], {"holder":"father"})
        self.left["status"] = "missed"
        self.assertIsNone(self.check()["joins"][0]["pickup"])

    def test_changed_source_duplicate_take_and_out_of_bounds(self):
        for change in ("digest","duplicate","range"):
            with self.subTest(change=change):
                book = deepcopy(self.book)
                if change == "digest":
                    book["takes"][0]["sha256"] = "a"*64
                if change == "duplicate":
                    book["takes"].append(self.take)
                if change == "range":
                    book["takes"][0]["observations"][0]["range"] = [19,21]
                with self.assertRaises(ValueError):
                    report(book,self.root)
