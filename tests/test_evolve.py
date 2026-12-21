"""Exercise the portable maintainer tool with synthetic skills and mixed legacy material."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SKILLS = Path(__file__).resolve().parents[1] / "skills"
TOOL = SKILLS / "verdantflare-meta-evolve"
spec = importlib.util.spec_from_file_location("evolve_audit", TOOL / "scripts/audit.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class MethodAuditTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "example"
        self.index = self.root / "SKILL.md"
        self.entry = self.root / "references/01.demo.entrypoint.md"
        self.folder = self.root / "references/methods/01.group"
        self.folder.mkdir(parents=True)
        self.index.write_text("[index](references/01.demo.entrypoint.md)\n", encoding="utf-8")
        self.entry.write_text("# sample\n", encoding="utf-8")

    def card(self, name, num="01"):
        file = self.folder / f"{num}.{name}.md"
        file.write_text(
            f"## 1. 原子能力\n\n- 编号：`demo.{name}`\n\n"
            "## 2. 工作流\n\n过程\n\n## 3. 规则\n\n规则\n\n## 4. 测试\n\n用例\n", encoding="utf-8"
        )
        for index in (self.entry, self.index):
            with index.open("a", encoding="utf-8") as out:
                out.write(f"- [{name}]({file.relative_to(index.parent).as_posix()})\n")
        return file

    def test_standalone_cli_and_historical_examples(self):
        copy = self.root.parent / TOOL.name
        shutil.copytree(TOOL, copy)
        self.card("check")
        (self.folder / "example.md").write_text("- 编号：`demo.check`\n", encoding="utf-8")
        current = audit.inventory(self.root)
        self.assertEqual((current["count"], current["issues"]), (1, []))
        result = subprocess.run([sys.executable, "-I", "-B", "scripts/audit.py", self.root],
                                cwd=copy, capture_output=True, check=True)
        self.assertIn(b'"count": 1', result.stdout)
        self.assertEqual(current, audit.inventory(self.root))

    def test_add_change_delete_and_other_edits(self):
        old = audit.inventory(self.root)
        a = self.card("one")
        mid = audit.inventory(self.root)
        audit.compare(mid, old, "demo.one")
        self.assertEqual(mid["delta"]["added"], ["demo.one"])
        self.assertFalse(mid["issues"])
        self.card("two", "02")
        with a.open("a", encoding="utf-8") as out:
            out.write("more")
        final = audit.inventory(self.root)
        audit.compare(final, mid, "demo.one")
        self.assertEqual(final["delta"]["changed"], ["demo.one"])
        self.assertIn("demo.two", str(final["issues"]))
        a.unlink()
        lost = audit.inventory(self.root)
        audit.compare(lost, final)
        self.assertEqual(lost["delta"]["removed"], ["demo.one"])
        self.assertIn("目标不存在", str(lost["issues"]))

    def test_stale_links_fenced_links_and_missing_section(self):
        file = self.card("one")
        self.index.write_text("[index](references/01.demo.entrypoint.md)\n```\n"
                              "[one](references/methods/01.group/01.one.md)\n```\n", encoding="utf-8")
        self.entry.write_text("no links", encoding="utf-8")
        file.write_text(file.read_text(encoding="utf-8").replace("用例", ""), encoding="utf-8")
        reasons = audit.inventory(self.root)["issues"]
        self.assertEqual(len(reasons), 3)
        self.assertIn("四节不完整 demo.one", reasons)
        self.assertIn("无法直达 demo.one", reasons)
        self.assertIn("入口未收录 demo.one", reasons)

    def test_explicit_matching_category_only(self):
        card = self.card("one")
        category = self.entry.with_name("01.demo.category.md")
        key = "references/" + category.name
        category.write_bytes(self.entry.read_bytes())
        self.entry.write_text(f"[group](./{category.name}#list)\n", encoding="utf-8")
        first = audit.inventory(self.root)
        self.assertFalse(first["issues"])
        self.assertIn(key, first["indexes"])
        card.write_text("# one｜sample\n" + card.read_text(encoding="utf-8"), encoding="utf-8")
        category.write_text("- two见 [one](methods/01.group/01.one.md)\n", encoding="utf-8")
        current = audit.inventory(self.root)
        self.assertNotEqual(first["indexes"][key], current["indexes"][key])
        self.assertIn("题名与方法不符 demo.one", current["issues"])
        other = category.with_name("02.other.category.md")
        other.write_bytes(category.read_bytes())
        for link in [other.name, "../" + category.name, "./" + category.name + ".bak"]:
            with self.subTest(link=link):
                self.entry.write_text(f"[group]({link})\n", encoding="utf-8")
                data = audit.inventory(self.root)
                self.assertNotIn(key, data["indexes"])
                self.assertIn("入口未收录 demo.one", data["issues"])
        self.entry.write_text(f"[group]({category.name})\n", encoding="utf-8")
        category.unlink()
        self.assertIn(f"分类页不存在 {key}", audit.inventory(self.root)["issues"])
        try:
            category.symlink_to(self.index)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaises(ValueError):
            audit.inventory(self.root)

    def test_duplicate_method_and_incompatible_baseline(self):
        file = self.card("one")
        shutil.copyfile(file, self.folder / "02.two.md")
        data = audit.inventory(self.root)
        self.assertIn("编号缺失或重复", str(data["issues"]))
        for old in ([], {"skill": "different"}, {"skill": "example"}, {"skill": "example", "methods": {}}):
            with self.assertRaises(ValueError):
                audit.compare(data, old)

    def test_valid_paths_swapped_between_named_methods(self):
        for index, title in enumerate(("wide", "tight"), 1):
            file = self.card(title, f"{index:02d}")
            file.write_text("# " + title + "｜example\n" + file.read_text(encoding="utf-8"),
                            encoding="utf-8")
        self.assertFalse(audit.inventory(self.root)["issues"])
        old = self.index.read_text(encoding="utf-8")
        self.index.write_text(old.replace("[wide]", "[tight]").replace("[tight](references/methods/01.group/02.",
                              "[wide](references/methods/01.group/02."), encoding="utf-8")
        issues = audit.inventory(self.root)["issues"]
        self.assertCountEqual(issues, ["题名与方法不符 demo.wide", "题名与方法不符 demo.tight"])

    def test_no_linked_external_method(self):
        sample = self.card("one")
        (self.folder / "02.alias.md").symlink_to(sample)
        with self.assertRaises(ValueError):
            audit.inventory(self.root)


if __name__ == "__main__":
    unittest.main()
