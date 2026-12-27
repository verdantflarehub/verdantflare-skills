"""Check every skill source, including plugin skills and the director template."""
import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"


def load_checker(skill, name):
    script = SKILLS / skill / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lint = load_checker("verdantflare-meta-skill", "lint_skill")
markdown = load_checker("verdantflare-write-markdown", "check_md")


def entries():
    for directory in ("skills", "plugins", "src"):
        # Case-insensitive filesystems can also match references/skill.md.
        for path in sorted((ROOT / directory).rglob("*")):
            if path.name == "SKILL.md" and path.is_file():
                yield path


def parse(path):
    _, body, _ = lint.parse_frontmatter(path.read_text(encoding="utf-8-sig"))
    return lint.MD.parse(body)


def local_references(entry, references):
    """Only links from this skill may establish reachability for its appendices."""
    todo = [entry]
    seen = set()
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        for link in lint.linked_paths(parse(path)):
            target = (path.parent / link).resolve()
            if target in references and target not in seen:
                todo.append(target)
    return seen


class SkillCatalogTests(unittest.TestCase):
    def test_catalog(self):
        names = set()
        for entry in entries():
            folder = entry.parent
            with self.subTest(skill=entry.relative_to(ROOT)):
                self.assertNotIn(folder.name, names)
                names.add(folder.name)
                self.assertRegex(folder.name, r"^verdantflare-[a-z]+-[a-z0-9]+$")
                profile = folder.name.split("-")[1]
                self.assertIn(profile, lint.PROFILES[1:])
                self.assertEqual(lint.lint(folder, style="numbered", profile=profile), ([], []))
        self.assertTrue(names)

    def test_routes_and_appendices(self):
        # Legacy base files and links outside the table can pass the general linter.
        study_sections = ["1. 问题分类", "2. 输入与出处", "3. 研读流程", "4. 验证规则与例外", "5. 交付与验收"]
        for entry in entries():
            with self.subTest(skill=entry.relative_to(ROOT)):
                refs = entry.parent / "references"
                capabilities = sorted(refs.glob("*.entrypoint.md"))
                self.assertTrue(capabilities)
                routes = []
                for label, links in lint.route_table_rows(parse(entry)):
                    self.assertTrue(2 <= len(label) <= 8, label)
                    self.assertEqual(len(links), 1, label)
                    routes.append(unquote(links[0].path))
                self.assertCountEqual(routes, [p.relative_to(entry.parent).as_posix() for p in capabilities])
                for path in capabilities:
                    tokens = parse(path)
                    sections = [lint.plain_inline(tokens[i + 1]) for i, t in enumerate(tokens)
                                if t.type == "heading_open" and t.tag == "h2"]
                    if entry.parent.name.startswith("verdantflare-exam-"):
                        self.assertEqual(sections, study_sections, path.name)
                        continue
                    self.assertEqual(len(sections), len(lint.ENTRYPOINT_SECTIONS), path.name)
                    for title, (key, _) in zip(sections, lint.ENTRYPOINT_SECTIONS):
                        self.assertIn(key, title, path.name)
                references = set(refs.rglob("*.md"))
                unreachable = references - local_references(entry, references)
                self.assertFalse(unreachable, sorted(p.relative_to(refs) for p in unreachable))

    def test_study_archive_registry(self):
        paths = lint.linked_paths(parse(SKILLS / "EXAM.md"))
        registered = [p for p in paths if p.endswith("/SKILL.md")]
        actual = [p.relative_to(SKILLS).as_posix() for p in SKILLS.glob("verdantflare-exam-*/SKILL.md")]
        self.assertCountEqual(registered, actual)

    def test_global_media_skills_are_required(self):
        catalog = (SKILLS / "GLOBAL-SKILLS.md").read_text(encoding="utf-8")
        required, separator, _ = catalog.partition("\n## 2.")
        self.assertTrue(separator)
        paths = set(lint.linked_paths(lint.MD.parse(required)))
        for name in ("image", "video"):
            self.assertIn(f"verdantflare-atomic-{name}/SKILL.md", paths)
            self.assertNotIn(f"verdantflare-{name}/SKILL.md", paths)

    def test_standalone_skills(self):
        # A repository link that works here can still break on another machine.
        paths = lint.linked_paths(parse(SKILLS / "GLOBAL-SKILLS.md"))
        folders = {SKILLS / Path(link).parent for link in paths if link.endswith("/SKILL.md")}
        folders.add(SKILLS / "verdantflare-internal-update")
        for folder in sorted(folders):
            with self.subTest(skill=folder.name), tempfile.TemporaryDirectory() as tmp:
                copy = Path(tmp) / folder.name
                shutil.copytree(folder, copy, symlinks=True,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                self.assertEqual(lint.lint(copy, style="numbered"), ([], []))

    def test_markdown(self):
        parser = markdown.parser()
        paths = [SKILLS / "ENVIRONMENT.md", SKILLS / "GLOBAL-SKILLS.md", *(SKILLS / "_shared").glob("*.md")]
        for entry in entries():
            paths.append(entry)
            paths.extend((entry.parent / "references").rglob("*.md"))
        for path in paths:
            with self.subTest(document=path.relative_to(ROOT)):
                self.assertEqual(markdown.check_file(path, parser), [])


if __name__ == "__main__":
    unittest.main()
