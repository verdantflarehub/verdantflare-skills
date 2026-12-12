"""Every film crew role must enter through the same working agreement."""

from pathlib import Path
import re
import unittest


SKILLS = Path(__file__).resolve().parents[1] / "skills"
POLICY = "_shared/crew-task.md"
ANCHOR = "11-岗位分工与执行"


class CrewRoleEntrypoints(unittest.TestCase):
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
                    self.assertRegex(first_section, rf"须执行\[[^\]]+\]\(\.\./{re.escape(POLICY)}#{ANCHOR}\)")
