"""The shipping skill must complete a shot without a sibling skill or manual REST calls."""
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

    def test_project_binding_and_original_content_path(self):
        result = dict(status="succeeded",project_id="p",route="h3-singularity",video_task_id="v",
                      artifact_id="art_1",download_path="https://example.invalid/forbidden")
        journal = dict(task_id="v",request=dict(project_id="p"))
        out = self.base/"test.mp4"
        with patch.object(d,"request",return_value=b"0000ftyp0000moov0000mdat") as read:
            with self.assertRaises(ValueError):
                d.movie(None,None,dict(result,project_id="other"),journal,out)
            read.assert_not_called()
            receipt = d.movie(None,None,result,journal,out)
            read.assert_called_once_with(None,None,"/artifacts/art_1/content")
            self.assertEqual(receipt["local_sha256"],d.digest(out.read_bytes()))
            with self.assertRaises(ValueError):
                d.movie(None,None,dict(result,media=dict(size=5)),journal,out)

    def test_interrupted_commit_reuses_original_key_and_rejects_changed_payload(self):
        sent = []
        def call(tool, params):
            self.assertEqual(tool,"project.commit")
            sent.append(params)
            if len(sent)==1:
                raise TimeoutError
            return {"revision_id":"rev2"}
        sync = d.Sync(self.base,"p",call,None)
        with self.assertRaises(TimeoutError):
            sync.commit("media","rev1",set_run_refs=[])
        for _ in range(2):
            self.assertEqual("rev2",sync.commit("media","rev1",set_run_refs=[]))
        with self.assertRaises(ValueError):
            sync.commit("media","rev-new",set_run_refs=[])
        self.assertEqual(len(sent),2)
        self.assertEqual(sent[0],sent[1])

    def test_refuse_changed_head_and_bad_upload_target(self):
        def call(tool, params):
            if tool=="project.open":
                return {"project_id":"p","revision_id":"other"}
            return {"upload":{"upload_id":"abc","content_path":"https://example.invalid/abc"}}
        sync = d.Sync(self.base,"p",call,lambda *args:self.fail("must not PUT"))
        with self.assertRaises(ValueError):
            sync.open("old")
        with self.assertRaises(ValueError):
            sync.upload("test",b"frame","image/png")

    def test_bundled_crew_dispatch(self):
        root = self.base/build.NAME
        for f, data in build.assemble().items():
            (root/f).parent.mkdir(parents=True,exist_ok=True)
            (root/f).write_bytes(data)
        order = dict(project="P",task="S01",title="test",generation=1,reviewer="director",
                     purpose="production",revision="r",skill="verdantflare-crew-shot")
        def dispatch():
            p=subprocess.run([sys.executable,"-B",root/"assets/shared/crew_session.py"],
                             input=json.dumps(dict(order=order)),text=True,capture_output=True)
            return json.loads(p.stdout)["action"]
        self.assertEqual(dispatch(),"new")
        (root/"assets/roles/crew-shot/role.md").write_text("# replaced")
        self.assertEqual(dispatch(),"reject")
