"""Every film crew role must enter through the same working agreement."""

from pathlib import Path
import re
import unittest


SKILLS = Path(__file__).resolve().parents[1] / "skills"
POLICY = "_shared/crew-task.md"
ANCHOR = "11-岗位分工与执行"


class CrewRoleEntrypoints(unittest.TestCase):
    def test_craft_symptoms_reach_the_same_section_from_home_and_consultation(self):
        # A working link can still send a question to the wrong diagnosis.
        for role in ("acting", "camera", "editing", "lighting", "sound"):
            root = SKILLS / f"verdantflare-craft-{role}"
            prefix = f"01.{role}-consult"
            bank = f"{prefix}.category.md"
            home = (root / "SKILL.md").read_text(encoding="utf-8")
            entry = (root / "references" / f"{prefix}.entrypoint.md").read_text(encoding="utf-8")
            source = (root / "references" / bank).read_text(encoding="utf-8")
            sections = re.findall(r"^### (5\.\d+) (.+)$", source, re.M)
            with self.subTest(role=role):
                self.assertTrue(sections)
                self.assertEqual(len({num for num, _ in sections}), len(sections))
                for num, title in sections:
                    label = f"[第 {num} 节「{title}」](references/{bank})"
                    questions = [line.split(label)[0] for line in home.splitlines() if label in line]
                    self.assertEqual(len(questions), 1, title)
                    self.assertTrue(questions[0].strip(), title)
                    anchor = num.replace(".", "") + "-" + title
                    link = f"[{title}]({bank}#{anchor})"
                    self.assertIn(questions[0] + link, entry)

    def test_crew_routes_every_deliverable_once(self):
        # The shared linter also accepts legacy 01.base-* packs without a routed entry.
        entries = sorted(SKILLS.glob("verdantflare-crew-*/SKILL.md"))
        self.assertTrue(entries)
        for entry in entries:
            with self.subTest(role=entry.parent.name):
                text = entry.read_text(encoding="utf-8")
                self.assertEqual(re.findall(r"^## (.+)$", text, re.M), [
                    "1. 范围与边界", "2. 能力清单与按任务读取", "3. 工具与命令",
                ])
                menu = text.split("## 2. ", 1)[1].split("## 3. ", 1)[0]
                routes = re.findall(
                    r"^\|\s*([^|]+?)\s*\|\s*\[[^\]]+\]\((references/[^)]+)\)\s*\|$", menu, re.M
                )
                docs = sorted((entry.parent / "references").glob("*.entrypoint.md"))
                self.assertTrue(docs)
                self.assertCountEqual([path for _, path in routes],
                                      [doc.relative_to(entry.parent).as_posix() for doc in docs])
                for label, _ in routes:
                    self.assertTrue(2 <= len(label) <= 8, label)
                # Existing documents may qualify a heading, e.g. 改稿与交接规范.
                for doc in docs:
                    headings = re.findall(r"^## (.+)$", doc.read_text(encoding="utf-8"), re.M)
                    sections = ["输入与输出", "分类", "工作流", "规范", "验收"]
                    self.assertEqual(len(headings), len(sections), doc.name)
                    for number, (heading, section) in enumerate(zip(headings, sections), 1):
                        self.assertTrue(heading.startswith(f"{number}. "), doc.name)
                        self.assertIn(section, heading, doc.name)

    def test_standalone_drills_select_the_right_deliverable_and_method(self):
        # These roles have no director-local projection. Walk their actual entry documents.
        for role in ("choreography", "directing", "screenwriting", "videoedit",
                     "happywanmotion", "magimotion"):
            root = SKILLS / ("verdantflare-crew-" + role)
            home = (root / "SKILL.md").read_text(encoding="utf-8")
            if role in {"happywanmotion", "magimotion"}:
                self.assertIn("仅在明确指定本实验或其原名时启用", home)
            refs = root / "references"
            paths = re.findall(r"^- \[([^\]]+)\]\(references/(methods/[^)]+)\)", home, re.M)
            self.assertTrue(paths, role)
            self.assertCountEqual([p for _, p in paths],
                                  [p.relative_to(refs).as_posix() for p in (refs / "methods").rglob("*.md")])
            self.assertEqual(len({name for name, _ in paths}), len(paths), role)
            owners = {}
            for entry in refs.glob("*.entrypoint.md"):
                for path in re.findall(r"\]\((methods/[^)]+)\)", entry.read_text(encoding="utf-8")):
                    self.assertNotIn(path, owners, role)
                    owners[path] = entry.name
            self.assertCountEqual(owners.keys(), [p for _, p in paths])
            for name, path in paths:
                with self.subTest(role=role, method=name):
                    text = (refs / path).read_text(encoding="utf-8")
                    self.assertTrue(text.startswith("# " + name + "｜"))
                    self.assertEqual(re.findall(r"^## (.*)$", text, re.M),
                                     ["1. 原子能力", "2. 工作流", "3. 规则", "4. 测试"])
                    examples = text.split("## 4. 测试", 1)[1]
                    for kind in ("原题", "反例", "换题"):
                        self.assertIn("**" + kind + "。**", examples)
                    if role == "magimotion":
                        entry = "02.live.entrypoint.md" if path.startswith("methods/03.live/") else "01.motion.entrypoint.md"
                        self.assertEqual(owners[path], entry)

    def test_first_submission_policy_is_shared(self):
        shared = SKILLS / "_shared"
        anchor = "首件取证与复练"
        guide = (shared / "crew-learning.md").read_text(encoding="utf-8")
        self.assertIn(f"## 7. {anchor}", guide)
        for name in ("crew-task", "crew-transfer", "director-project-workflow"):
            with self.subTest(name=name):
                text = (shared / f"{name}.md").read_text(encoding="utf-8")
                self.assertIn(f"(crew-learning.md#7-{anchor})", text)

    def test_learning_guide_reached_from_intake_and_practice(self):
        shared = SKILLS / "_shared"
        intake = (shared / "crew-task.md").read_text(encoding="utf-8")
        section = intake.split("### 1.1 岗位分工与执行", 1)[1].split("### 1.2", 1)[0]
        course = (shared / "crew-transfer.md").read_text(encoding="utf-8")
        for entry in (section, course):
            self.assertIn("(crew-learning.md)", entry)
        guide = (shared / "crew-learning.md").read_text(encoding="utf-8")
        self.assertIn("(crew-learning.md#5-原单回交示例)", course)
        self.assertIn("## 5. 原单回交示例", guide)
        for category in ("专业知识", "作品分析", "待验证方法"):
            self.assertIn(f"**{category}**", guide)

    def test_every_role_can_find_a_transfer_exercise(self):
        shared = SKILLS / "_shared"
        self.assertIn("(crew-transfer.md)", (shared / "crew-task.md").read_text(encoding="utf-8"))
        course = (shared / "crew-transfer.md").read_text(encoding="utf-8")
        for chapter, expected in ((2, "ABCDEFG"), (4, "HIJKLMNOP")):
            with self.subTest(chapter=chapter):
                cases = re.findall(rf"^### {chapter}\.\d+ ([A-Z]) ", course, re.M)
                self.assertCountEqual(cases, expected)
                exercise = course.split(f"## {chapter + 1}. ", 1)[1].split("\n## ", 1)[0]
                rows = re.findall(r"^- `([a-z-]+)`[^\S\n]+([A-Z]) · ", exercise, re.M)
                self.assertEqual(set(key for _, key in rows), set(cases))
                for family in ("director", "crew", "craft"):
                    for entry in SKILLS.glob(f"verdantflare-{family}-*/SKILL.md"):
                        role = entry.parent.name[len("verdantflare-"):]
                        self.assertEqual(sum(name == role for name, _ in rows), 1, role)

    def test_each_role_requires_the_shared_policy_at_intake(self):
        policy = (SKILLS / POLICY).read_text(encoding="utf-8")
        self.assertEqual(policy.splitlines().count("### 1.1 岗位分工与执行"), 1)
        for family in ("director", "crew", "craft"):
            roles = sorted(SKILLS.glob(f"verdantflare-{family}-*"))
            self.assertTrue(roles, family)
            for role in roles:
                if role.name == "verdantflare-crew-keyframe" and not (role / "SKILL.md").exists():
                    self.assertTrue((SKILLS / "verdantflare-crew-storyboard/references/02.keyframe.entrypoint.md").is_file())
                    continue
                with self.subTest(role=role.name):
                    entry = (role / "SKILL.md").read_text(encoding="utf-8")
                    first_section = re.split(r"^## ", entry, maxsplit=2, flags=re.M)[1]
                    target = re.escape(f"../{POLICY}")
                    anchored = rf"\[[^\]]+\]\({target}#{ANCHOR}\)"
                    labelled = rf"\[第 1\.1 节「岗位分工与执行」\]\({target}\)"
                    self.assertRegex(first_section, rf"须执行(?:{anchored}|{labelled})")

    def test_acting_home_links_each_single_design_to_its_own_method(self):
        role = SKILLS / "verdantflare-crew-acting"
        home = (role / "SKILL.md").read_text(encoding="utf-8")
        entry = (role / "references/01.performance.entrypoint.md").read_text(encoding="utf-8")
        self.assertRegex(home, r"\| 单项表演设计\s*\| .*?\(references/01\.performance\.entrypoint\.md\)")
        for text in (home, entry):
            self.assertIn("演员口令", text)
            self.assertIn("复核提示", text)
            self.assertNotIn("表演节拍单", text)
        expected = re.findall(r"^\| (\S+)\s*\|.*?\]\((methods/\d+\.[^/)]+/\d+\.[^)]+\.md)\)", entry, re.M)
        actual = re.findall(r"\[([^\]]+)\]\(references/(methods/\d+\.[^/)]+/\d+\.[^)]+\.md)\)", home)
        self.assertEqual(len(set(name for name, _ in expected)), 48)
        self.assertEqual(len(set(path for _, path in expected)), 48)
        self.assertCountEqual(actual, expected)
        for name, path in actual:
            with self.subTest(method=path):
                method = (role / "references" / path).read_text(encoding="utf-8")
                self.assertTrue(method.startswith(f"# {name}｜"))

    def test_acting_l1_limits_the_goal_not_the_number_of_reactions(self):
        refs = SKILLS / "verdantflare-crew-acting/references"
        cards = sorted((refs / "methods").glob("*/[0-9][0-9].*.md"))
        self.assertEqual(len(cards), 48)
        # Controlled contrasts in section 4 may deliberately vary just one detail.
        quota = re.compile(
            r"只[改转]一处|唯一变化|才改变一个可见动作|只选一个变化|"
            r"只(?:能|允许|许|准)?(?:做|演|保留|改变|安排)(?:一|1)(?:个|种)动作|"
            r"其余部位(?:必须|保持)?静止"
        )
        index = (refs / "scene-examples.md").read_text(encoding="utf-8")
        for card in cards:
            with self.subTest(card=card.name):
                link = f"]({card.relative_to(refs).as_posix()})"
                summaries = [line for line in index.splitlines() if link in line]
                self.assertEqual(len(summaries), 1)
                self.assertNotRegex(summaries[0], quota)
                text = card.read_text(encoding="utf-8")
                guidance, _, tests = text.partition("## 4. 测试")
                self.assertIn("- 做法：", guidance)
                self.assertIn("**换题。**", tests)
                self.assertNotRegex(guidance, quota)

    def test_role_home_links_resolve_as_files_and_name_real_sections(self):
        # VS Code treats '#...' as part of a SKILL.md filename. References
        # are regular Markdown and keep their working deep links.
        for family in ("director", "craft", "crew"):
            for entry in SKILLS.glob(f"verdantflare-{family}-*/SKILL.md"):
                text = entry.read_text(encoding="utf-8")
                for label, target in re.findall(r"\[([^\]]+)\]\((?![a-z]+://)([^)]+)\)", text):
                    with self.subTest(role=entry.parent.name, target=target, label=label):
                        dest = entry.parent / target
                        self.assertTrue(dest.is_file(), target)
                        section = re.fullmatch(r"第 ([\d.]+) 节「(.+)」", label)
                        if section:
                            number, title = map(re.escape, section.groups())
                            self.assertRegex(dest.read_text(encoding="utf-8"),
                                             rf"(?m)^#{{1,6}} {number}\.? {title}$")

    def test_acting_skill_links_are_files_with_explicit_section_labels(self):
        entry = SKILLS / "verdantflare-crew-acting" / "SKILL.md"
        text = entry.read_text(encoding="utf-8")
        for target, heading in (
            (f"../{POLICY}", "### 1.1 岗位分工与执行"),
            ("references/01.performance.category.md", "## 1. 按委托选方法"),
            ("references/01.performance.entrypoint.md", "## 2. 分类"),
        ):
            with self.subTest(heading=heading):
                self.assertIn(heading, (entry.parent / target).read_text(encoding="utf-8").splitlines())
                _, number, title = heading.split()
                self.assertIn(f"[第 {number.rstrip('.')} 节「{title}」]({target})", text)
