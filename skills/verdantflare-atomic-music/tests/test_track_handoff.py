import copy
import json
from pathlib import Path
import subprocess
import tempfile
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import track_handoff as handoff

PROJECT = "01900000-0000-7000-8000-000000000001"
REV = PROJECT[:-1] + "2"
REQUEST = PROJECT[:-1] + "3"


def item(number):
    return dict(filename=f"track-{number}.wav", artifact_id="vfa1_" + PROJECT[:-1] + str(number),
                size=1800, sha256=str(number)*64, media_type="audio/wav")


def row(number, purpose, gain):
    track = item(number)
    result = dict(project_id=PROJECT, status="completed", delivery_status="completed",
                  task_id="source", artifacts=[track])
    return dict(artifact_id=track["artifact_id"], purpose=purpose, receipt=result, settings=dict(gain_db=gain))


def timeline():
    return dict(project_id=PROJECT, request_id=REQUEST, duration_seconds=1,
                tracks=[row(5, "voice", -3), row(4, "ambient", -8), row(5, "repeat", -6)])


class TrackHandoffTests(unittest.TestCase):
    def test_cli_controls(self):
        doc = timeline()
        settings = doc["tracks"][0]["settings"]
        settings.update(effects=[dict(kind="eq", q=1)], gain_automation=[dict(seconds=0, value=1)])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "timeline.json"
            path.write_text(json.dumps(doc), encoding="utf8")
            output = subprocess.check_output([sys.executable, "-I", handoff.__file__, "mix", str(path)])
            self.assertEqual(json.loads(output), handoff.mix(doc))
        for obj in (doc, doc["tracks"][0], settings["effects"][0], settings["gain_automation"][0]):
            obj["legacy_id"] = 3
            with self.assertRaises(ValueError):
                handoff.mix(doc)
            del obj["legacy_id"]

    def test_order_and_repetitions(self):
        doc = timeline()
        original = copy.deepcopy(doc)
        request = handoff.mix(doc)
        self.assertEqual(request["audio_asset_ids"], [item(i)["artifact_id"] for i in (5, 4, 5)])
        self.assertEqual(request["config"]["tracks"], [dict(gain_db=i) for i in (-3, -8, -6)])
        self.assertEqual(set(request), {"project_id", "request_id", "config", "audio_asset_ids"})
        self.assertEqual(doc, original)
        self.assertEqual(handoff.mix(doc), request)

    def test_speech_review_revoked(self):
        doc = timeline()
        track = doc["tracks"][0]
        review = dict(listening_review="approved")
        track["receipt"].update(operation="music.audio.bind", artifact_id=track["artifact_id"],
            source=dict(kind="speech_output", task_id="speech", output_name="track-5.wav",
                        speech_review_at_import=review))
        handoff.mix(doc)
        for state in ("returned", "pending", None):
            review["listening_review"] = state
            with self.assertRaises(ValueError):
                handoff.mix(doc)

    def test_project_binding_and_wrong_version(self):
        doc = timeline()
        track = doc["tracks"][1]
        track["receipt"].update(operation="music.audio.bind", artifact_id=track["artifact_id"],
                                source=dict(kind="project_file", revision_id=REV))
        handoff.mix(doc)
        track["receipt"]["artifact_id"] = item(5)["artifact_id"]
        with self.assertRaises(ValueError):
            handoff.mix(doc)

    def test_no_bytes_or_native_ids(self):
        for change in (dict(settings=dict(content_base64="x")), dict(artifact_id="art_old"),
                       dict(settings=dict(effects=[dict(kind="eq", url="https://invalid")]))):
            doc = timeline()
            doc["tracks"][0].update(change)
            with self.assertRaises(ValueError):
                handoff.mix(doc)
        doc = timeline()
        doc["tracks"][0]["receipt"]["artifacts"][0]["size"] += 1
        with self.assertRaises(ValueError):
            handoff.mix(doc)
        with self.assertRaises(ValueError):
            json.loads('{"a":1,"a":2}', object_pairs_hook=handoff.unique)

    def test_recover_and_recheck_visible_slots(self):
        result = dict(project_id=PROJECT, task_id="t", status="completed", delivery_status="archiving",
                      artifacts=[item(5), item(4)])
        doc = dict(project_id=PROJECT, revision_id=REV, task_id="t", result=result,
                   filenames=["track-4.wav", "track-5.wav"])
        with self.assertRaises(ValueError):
            handoff.downloads(doc)
        result["delivery_status"] = "completed"
        jobs = handoff.downloads(doc)
        self.assertEqual([j["artifact_id"] for j in jobs], [item(i)["artifact_id"] for i in (4, 5)])
        result.pop("status")
        result.pop("delivery_status")
        result.update(request_id=REQUEST, state="completed")
        doc["request_id"] = REQUEST
        self.assertEqual(handoff.downloads(doc), jobs)
        result["artifacts"].pop()
        with self.assertRaises(ValueError):
            handoff.downloads(doc)
