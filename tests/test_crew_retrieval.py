"""Audit search data against delivery links, independently of Project's scoring."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest

SKILLS = Path(__file__).resolve().parents[1] / "skills"
spec = importlib.util.spec_from_file_location(
    "evolve_audit", SKILLS / "verdantflare-meta-evolve/scripts/audit.py"
)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class CrewRetrievalTests(unittest.TestCase):
    def copy(self, role="continuity"):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        source = SKILLS / f"verdantflare-crew-{role}"
        self.root = Path(temp.name) / source.name
        shutil.copytree(source, self.root)
        self.file = self.root / audit.RETRIEVAL
        self.data = json.loads(self.file.read_text(encoding="utf-8"))
        self.rows = self.data["methods"]

    def save(self):
        self.file.write_text(json.dumps(self.data), encoding="utf-8")
        return audit.inventory(self.root)

    def test_pilot_and_legacy_dialogue(self):
        for role in ("acting", "lighting", "set", "continuity", "videoedit"):
            with self.subTest(role=role):
                data = audit.inventory(SKILLS / f"verdantflare-crew-{role}")
                self.assertEqual(data["issues"], [])
                self.assertTrue(data["retrieval"])
                self.assertLessEqual(data["methods"].keys(), data["retrieval"].keys())
                if role == "acting":
                    self.assertIn("crew.acting.reply", data["retrieval"])
                    self.assertNotIn("crew.acting.reply", data["methods"])

    def test_real_but_wrong_delivery_and_dedicated_stage(self):
        self.copy("set")
        regular = next(r for r in self.rows if r["stage"] == "frame")
        other = next(r for r in self.rows if r["stage"] is None)
        regular["entry"], other["entry"] = other["entry"], regular["entry"]
        self.assertIn("入口与交付不符", str(self.save()["issues"]))
        regular["entry"], other["entry"] = other["entry"], regular["entry"]
        regular["stage"], other["stage"] = other["stage"], regular["stage"]
        self.assertEqual(sum("阶段不符" in issue for issue in self.save()["issues"]), 2)

    def test_role_and_full_coverage(self):
        self.copy()
        self.data["role"] = "crew-acting"
        self.assertIn("岗位不符", str(self.save()["issues"]))
        self.data["role"] = "crew-continuity"
        self.rows[-1] = self.rows[0]
        issues = str(self.save()["issues"])
        self.assertIn("漏项", issues)
        self.assertIn("重复", issues)

    def test_wrong_terms_and_duplicate_keys(self):
        self.copy()
        row = self.rows[0]
        row["exclude"] = ["只改配音"]
        for bad in [[], [None], [" "], ["原词", "原词"], ["只改配音"], ["换\n行"]]:
            with self.subTest(value=bad):
                row["aliases"] = bad
                self.assertTrue(self.save()["issues"])
        self.file.write_text('{"methods": [], "methods": []}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "键重复"):
            audit.inventory(self.root)

    def test_focus_and_unlinked_removal(self):
        self.copy()
        before = audit.inventory(self.root)
        mid = self.rows[0]["id"]
        self.rows[0]["aliases"].append("测试专用说法")
        only = self.save()
        audit.compare(only, before, mid)
        self.assertEqual(only["issues"], [])
        self.assertEqual(only["delta"]["retrieval"], [mid])
        self.rows[1]["exclude"].append("另一条排除")
        more = self.save()
        audit.compare(more, before, mid)
        self.assertIn("范围外检索变化", str(more["issues"]))
        self.file.unlink()
        self.assertIn("首页链接不一致", str(audit.inventory(self.root)["issues"]))
        index = self.root / "SKILL.md"
        index.write_text(index.read_text(encoding="utf-8").replace(
            "(references/retrieval.json)", ""), encoding="utf-8")
        legacy = audit.inventory(self.root)
        self.assertEqual(legacy["issues"], [])
        audit.compare(legacy, before)
        self.assertIn("检索编号减少", str(legacy["issues"]))


if __name__ == "__main__":
    unittest.main()
