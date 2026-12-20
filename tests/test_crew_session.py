"""Crew dispatch decisions are independent of display names and host nicknames."""

import importlib.util
from pathlib import Path
import unittest


SKILLS = Path(__file__).resolve().parents[1] / "skills"
SPEC = importlib.util.spec_from_file_location("crew_session", SKILLS / "_shared/crew_session.py")
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


class CrewSessionTests(unittest.TestCase):
    def setUp(self):
        self.order = dict(project="p", title="小店", task="one", purpose="production",
                          reviewer="director", generation=2, revision="r2",
                          skill="verdantflare-crew-shot")
        self.previous = dict(self.order, session="A", state="returned",
                             generation=1, revision="r1", fork_turns="none")
        self.host = dict(session="A", fork_turns="none")
        self.receipt = dict(self.order, phase="intake", session="A",
                            loaded_skill=self.order["skill"])

    def check(self, **changes):
        return guard.check(dict({"order": self.order, "previous": self.previous}, **changes))

    def test_installed_roles(self):
        for family in ("director", "crew", "craft"):
            entries = sorted(guard.ROOT.glob(f"verdantflare-{family}-*/SKILL.md"))
            self.assertTrue(entries)
            for path in entries:
                with self.subTest(role=path.parent.name):
                    order = dict(self.order, skill=path.parent.name)
                    result = guard.check({"order": order})
                    self.assertEqual(result["fork_turns"], "none")
                    self.assertTrue(result["label"].endswith("｜小店"))
                    entry = path.read_text(encoding="utf-8")
                    self.assertTrue(
                        "](../_shared/crew-task.md#11-岗位分工与执行)" in entry
                        or "[第 1.1 节「岗位分工与执行」](../_shared/crew-task.md)" in entry,
                        f"{path.parent.name} must reference crew-task.md section 1.1",
                    )

    def test_unknown_or_wrong_type(self):
        for skill in ("Production", "verdantflare-crew-production", "verdantflare-atomic-video", "../story"):
            with self.assertRaises(ValueError):
                self.check(order=dict(self.order, skill=skill))

    def test_resume_only_original(self):
        self.assertEqual(self.check()["session"], "A")
        for key, value in (("project", "p2"), ("task", "other"), ("purpose", "training"),
                           ("reviewer", "other"), ("skill", "verdantflare-crew-story"),
                           ("state", "closed"), ("fork_turns", "all")):
            self.assertEqual(self.check(previous=dict(self.previous, **{key: value}))["action"], "new")
        del self.previous["fork_turns"]
        self.assertEqual(self.check()["action"], "new")

    def test_blind_retest_is_fresh(self):
        self.order["purpose"] = self.previous["purpose"] = "blind"
        self.assertEqual(self.check()["action"], "new")

    def test_no_duplicate(self):
        for state, action in (("running", "wait"), ("interrupted", "recover")):
            self.assertEqual(self.check(previous=dict(self.previous, state=state))["action"], action)
        self.previous.update(self.order)
        self.assertEqual(self.check()["action"], "review")
        for updates in ({"generation": 1}, {"revision": "changed"}, {"purpose": "blind"}):
            with self.assertRaises(ValueError):
                self.check(order=dict(self.order, **updates))

    def test_intake_and_return(self):
        for phase in ("intake", "return"):
            receipt = dict(self.receipt, phase=phase, output="clip-r2", evidence="frames")
            result = self.check(host=self.host, receipt=receipt, intake=self.receipt)
            self.assertEqual(result["action"], "verify_evidence")
        for changes in ({"phase": "return"}, {"session": "B"}, {"revision": "old"},
                        {"generation": 1}, {"loaded_skill": "verdantflare-atomic-video"},
                        {"purpose": "training"}, {"reviewer": "other"}):
            with self.assertRaises(ValueError):
                self.check(host=self.host, receipt=dict(self.receipt, **changes))

    def test_unverified_history_is_not_a_completed_review(self):
        self.previous.update(self.order, fork_turns="all")
        with self.assertRaises(ValueError):
            self.check()

    def test_unmatched_return(self):
        receipt = dict(self.receipt, phase="return", output="clip", evidence="check")
        for intake in (None, dict(self.receipt, session="other"), dict(self.receipt, revision="r1")):
            with self.assertRaises(ValueError):
                self.check(receipt=receipt, host=self.host, intake=intake)

    def test_no_reuse_by_matching_nickname(self):
        for override in ({"project": "other"}, {"fork_turns": "all"}, {"state": "running"}):
            with self.assertRaises(ValueError):
                self.check(previous=dict(self.previous, **override), host=self.host, receipt=self.receipt)
        for host in ({"session": "A"}, dict(self.host, fork_turns="all"), None):
            with self.assertRaises(ValueError):
                self.check(host=host, receipt=self.receipt)
