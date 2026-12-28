"""The shipping skill may collect Studio receipts but never shuttle media."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import build

sys.path.insert(0, str(Path(__file__).parent / build.NAME / "scripts"))
import delivery as d
sys.path.pop(0)


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def test_first_frame_is_du0(self):
        start = dict(state="ready",can_write=True,project_id="p")
        for ratio, dims in [("16:9",(1344,768)),("9:16",(768,1344)),("1:1",(768,768)),
                            ("4:3",(1024,768)),("3:4",(768,1024)),("21:9",(1536,672))]:
            req = d.image_request(start, "glass", ratio, "S01")
            self.assertEqual((req["width"],req["height"]), dims)
            self.assertEqual(req,d.image_request(start,"glass",ratio,"S01"))
        with self.assertRaises(ValueError):
            d.image_request(start,"glass","adaptive","S01")

    def test_original_task_is_metadata_only(self):
        result = dict(status="succeeded",project_id="p",route="h3-singularity",task_id="v",
                      video_task_id="v",artifact_id="vfa1_01900000-0000-7000-8000-000000000001",download_path="https://example.invalid/forbidden",
                      thumbnail="data:image/png;base64,FAKE")
        journal = dict(task_id="v",request=dict(project_id="p"))
        (self.base/"journal.json").write_text(json.dumps(journal))
        (self.base/"start.json").write_text(json.dumps({"project_id":"p"}))
        with self.assertRaises(ValueError):
            d.movie(dict(result,project_id="other"),journal)
        with self.assertRaises(ValueError):
            d.movie(dict(result,video_task_id="other"),journal)
        for change in (dict(artifact_id="art_1"), dict(output_artifact_id="art_2"), dict(task_id="wrong")):
            with self.assertRaises(ValueError):
                d.movie(dict(result, **change), journal)
        calls=[]
        def call(name, args):
            calls.append(name)
            self.assertEqual(args, {"video_task_id":"v"})
            return result
        receipt=d.collect(call,self.base,"video")
        self.assertEqual(calls,["video.status","video.result"])
        self.assertFalse(receipt["delivered"] or receipt["playback_verified"])
        self.assertEqual(receipt["artifact_id"], "vfa1_01900000-0000-7000-8000-000000000001")
        self.assertFalse({"download_path","thumbnail","local_sha256"} & receipt.keys())
        self.assertFalse(list(self.base.glob("*.mp4")))
        self.assertFalse(hasattr(d,"request") or hasattr(d,"deliver"))

    def test_interrupted_commit_reuses_original_key_and_rejects_changed_payload(self):
        sent = []
        def call(tool, params):
            self.assertEqual(tool,"project.commit")
            sent.append(params)
            if len(sent)==1:
                raise TimeoutError
            return {"revision_id":"rev2"}
        sync = d.Sync(self.base,"p",call)
        with self.assertRaises(TimeoutError):
            sync.commit("media","rev1",set_run_refs=[])
        for _ in range(2):
            self.assertEqual("rev2",sync.commit("media","rev1",set_run_refs=[]))
        with self.assertRaises(ValueError):
            sync.commit("media","rev-new",set_run_refs=[])
        self.assertEqual(len(sent),2)
        self.assertEqual(sent[0],sent[1])

    def test_refuse_changed_head_and_no_binary_upload(self):
        sync = d.Sync(self.base,"p",lambda *a: {"project_id":"p","revision_id":"other"})
        with self.assertRaises(ValueError):
            sync.open("old")
        self.assertFalse(hasattr(sync,"upload"))

    def test_bundled_crew_dispatch(self):
        root = self.base/build.NAME
        for f, data in build.assemble().items():
            (root/f).parent.mkdir(parents=True,exist_ok=True)
            (root/f).write_bytes(data)
        order = dict(project="P",task="S01",title="test",generation=1,reviewer="director",
                     purpose="production",revision="r",skill="verdantflare-crew-shot")
        def dispatch():
            p=subprocess.run([sys.executable,"-X","utf8","-B",root/"assets/shared/crew_session.py"],
                             input=json.dumps(dict(order=order)),encoding="utf-8",capture_output=True)
            return json.loads(p.stdout)["action"]
        self.assertEqual(dispatch(),"new")
        (root/"assets/roles/crew-shot/role.md").write_text("# replaced")
        self.assertEqual(dispatch(),"reject")
