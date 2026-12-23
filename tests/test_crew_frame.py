"""Exercise local evidence only. No generation or approval service."""

import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1] / "skills" / "verdantflare-crew-frame"
check = runpy.run_path(str(ROOT / "scripts/check_frame.py"))["check"]


class FrameTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "frame.json"
        self.data = json.loads((ROOT / "resources/frame.json").read_text(encoding="utf-8"))
        self.data["inputs"]["wardrobe"] = self.asset("look.png")
        self.master = self.data["master"]
        self.master.update(self.asset("A.png"))
        self.master["inputs"]["wardrobe"] = self.data["inputs"]["wardrobe"]["sha256"]
        self.edit = dict(self.asset("B.png"), source_sha256=self.master["sha256"])

    def asset(self, name):
        payload = name.encode()
        self.path.with_name(name).write_bytes(payload)
        return {"file": name, "sha256": hashlib.sha256(payload).hexdigest()}

    def validate(self):
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        return check(self.path)

    def approved(self):
        self.master["approval"] = dict(record="fixture", sha256=self.master["sha256"])

    def test_resume(self):
        self.assertIn("待审", self.validate())
        self.approved()
        self.data["edits"] = [self.edit, dict(self.asset("C.png"), source_sha256=self.master["sha256"])]
        self.assertIn("2 张", self.validate())
        self.data["edits"][1]["source_sha256"] = self.edit["sha256"]
        with self.assertRaisesRegex(ValueError, "精修来源"):
            self.validate()

    def test_approval_scope(self):
        self.data["edits"] = [self.edit]
        with self.assertRaisesRegex(ValueError, "未批准"):
            self.validate()
        self.approved()
        self.master.update(self.asset("other.png"))
        with self.assertRaisesRegex(ValueError, "审批依据"):
            self.validate()

    def test_missing_master(self):
        self.data["master"] = None
        self.assertIn("待制作", self.validate())
        self.data["edits"] = [self.edit]
        with self.assertRaisesRegex(ValueError, "缺少母图"):
            self.validate()

    def test_changed_costume(self):
        self.approved()
        self.path.with_name("look.png").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "文件已变化"):
            self.validate()
        self.data["inputs"]["wardrobe"] = self.asset("new.png")
        with self.assertRaisesRegex(ValueError, "母图依据已变化"):
            self.validate()
