import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/verdantflare-atomic-speech/scripts"))
import take_handoff as handoff

PROJECT = "01900000-0000-7000-8000-000000000001"
REV = PROJECT[:-1] + "2"
TASK = PROJECT[:-1] + "3"


def fixture(index):
    outputs = [dict(name=name, artifact_id="vfa1_" + PROJECT[:-1] + str(i),
                    sha256=str(i)*64, size=100, mime="audio/wav" if i < 8 else "application/json")
               for i, name in enumerate(("original.wav", "editing.wav", "report.json", "generation.json"), 6)]
    item = outputs[index]
    return dict(project_id=PROJECT, revision_id=REV, task_id=TASK, name=item["name"],
                purpose="dialogue", consent_valid=True, artifact_id=item["artifact_id"],
                rating_receipt=dict(artifact_id=item["artifact_id"], rating="general"),
                result=dict(task_id=TASK, project_id=PROJECT, status="succeeded",
                            listening_review="approved", outputs=outputs[::-1]))


class HandoffTests(unittest.TestCase):
    def test_reversed_slots_and_destinations(self):
        for index in (0, 1):
            doc = fixture(index)
            music = handoff.plan("music", doc)
            self.assertEqual(music["source"], dict(kind="speech_output", task_id=TASK, output_name=doc["name"]))
            self.assertEqual(music["expected_sha256"], str(index + 6)*64)
            self.assertEqual(handoff.plan("video", doc), dict(artifact_id=music["artifact_id"], purpose="dialogue"))
            self.assertEqual(handoff.plan("listen", doc)["path"], doc["name"])

    def test_no_reports_or_substitutions(self):
        for index in (2, 3):
            with self.assertRaises(ValueError):
                handoff.plan("music", fixture(index))
        for change in (dict(task_id=REV), dict(project_id=REV), dict(artifact_id=fixture(1)["artifact_id"]),
                       dict(consent_valid=False), dict(rating_receipt=fixture(1)["rating_receipt"])):
            with self.assertRaises(ValueError):
                handoff.plan("listen", fixture(0) | change)

    def test_untrusted_handoff_fields(self):
        for action in ("listen", "music", "video"):
            for value in ({"bytes": [1, 2]}, "https://example.invalid/sample.wav",
                          "data:audio/wav;base64,AA==", TASK + " "):
                doc = fixture(0)
                doc["task_id"] = doc["result"]["task_id"] = value
                with self.assertRaises(ValueError):
                    handoff.plan(action, doc)
            for purpose in ("file:///sample.wav", "use HTTPS://example.invalid/sample.wav",
                            "use data:audio/wav;base64,AA=="):
                with self.assertRaises(ValueError):
                    handoff.plan(action, fixture(0) | {"purpose": purpose})

    def test_pending_only_listen(self):
        doc = fixture(1)
        doc["result"]["listening_review"] = "pending"
        handoff.plan("listen", doc)
        for action in ("music", "video"):
            with self.assertRaises(ValueError):
                handoff.plan(action, doc)

    def test_revocation_hidden_and_archiving(self):
        for change in (dict(status="running"), dict(listening_review="rejected"), dict(review="rejected"),
                       dict(outputs=[]), dict(outputs=fixture(0)["result"]["outputs"]*2)):
            doc = fixture(0)
            doc["result"].update(change)
            with self.assertRaises(ValueError):
                handoff.plan("listen", doc)
        doc = fixture(0)
        doc["rating_receipt"]["rating"] = "nsfw"
        with self.assertRaises(ValueError):
            handoff.plan("listen", doc)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "take.json"
            path.write_text(json.dumps(fixture(1)), encoding="utf8")
            command = [sys.executable, handoff.__file__, "music", str(path)]
            self.assertEqual(json.loads(subprocess.check_output(command)), handoff.plan("music", fixture(1)))
            path.write_text('{"name":"a","name":"b"}', encoding="utf8")
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
