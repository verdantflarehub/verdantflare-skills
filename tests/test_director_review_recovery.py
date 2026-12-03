"""Resume an interrupted Studio review through the short-drama director entry point."""
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/verdantflare-director-drama/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    from sync_review import sync
finally:
    sys.path.remove(str(SCRIPTS))


def uid(number):
    return f"10000000-0000-7000-8000-{number:012x}"


class ReviewRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.project, self.base, self.final, self.image, self.book = map(uid, range(1, 6))
        self.event = {"id": "I08", "kind": "implementation", "scope": "shot",
                      "dimension": "framing", "purpose": "review", "note": "adjusted",
                      "source": "camera-sheet", "materials": [{"file_id": self.image,
                      "revision_id": self.base, "sha256": "a" * 64}]}
        self.requests = []
        self.state = "preparing"
        self.interrupt = True
        self.journal = tempfile.TemporaryDirectory()
        self.addCleanup(self.journal.cleanup)

    def call(self, name, args):
        if name == "project.commit_status":
            self.assertEqual(args["commit_id"], self.requests[0]["commit_id"])
            if self.state == "committed":
                return {"state": self.state, "result": {"revision_id": self.final}}
            return {"state": self.state}
        if name == "project.commit":
            self.requests.append(args)
            if self.interrupt:
                raise TimeoutError("connection lost during preparation")
            self.state = "committed"
            return {"revision_id": self.final}
        if name == "project.open":
            revision = args.get("revision_id", self.base)
            files = [{"file_id": self.image, "path": "frame.png", "role": "frame",
                      "content_ref": {"version_id": uid(6)}}]
            if revision == self.final:
                files.append({"file_id": self.book, "path": "project.review.md", "role": "review",
                              "content_ref": {"version_id": uid(7)}})
            return {"project_id": self.project, "revision_id": revision,
                    "manifest": {"project_id": self.project, "files": files}}
        self.assertEqual(name, "artifact.read")
        if args["mode"] == "metadata":
            return {"version": {**args["content_ref"], "sha256": "a" * 64}}
        body = self.requests[0]["changes"]["upsert_files"][0]["text"]
        return {"text": body, "version": {**args["content_ref"], "size": len(body.encode()),
                "sha256": sha256(body.encode()).hexdigest()}}

    def deliver(self):
        return sync(self.call, self.project, self.event, self.journal.name, initial="# Plan")

    def test_resume_preparing_replays_the_saved_commit_then_reads_it_back(self):
        with self.assertRaisesRegex(RuntimeError, "preparing"):
            self.deliver()
        previous_attempts = len(self.requests)
        self.interrupt = False
        self.assertEqual(self.deliver()["file_id"], self.book)
        self.assertEqual(len(self.requests), previous_attempts + 1)
        self.assertTrue(all(request == self.requests[0] for request in self.requests))
        self.assertEqual(self.deliver()["revision_id"], self.final)
        self.assertEqual(len(self.requests), previous_attempts + 1)

    def test_failed_commit_is_reported_without_resubmitting(self):
        self.state = "failed"
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "failed"):
                self.deliver()
        self.assertEqual(len(self.requests), 1)
