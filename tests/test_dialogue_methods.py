"""Three-role trial. Verify retrievable inputs, not artistic quality."""
from pathlib import Path
import re
import unittest


SKILLS = Path(__file__).resolve().parents[1] / "skills"
ROLES = {
    "director-film": "director.film.reveal",
    "crew-acting": "crew.acting.reply",
    "craft-acting": "craft.acting.intent",
}
REQUIRED = {"编号", "状态", "触发", "来源", "判断", "做法", "代价与例外", "交给", "复核"}


def reply_doc(role):
    return "methods/06.dialogue/negotiation.md" if role == "crew-acting" else "negotiation.md"


def validate_method(text, expected):
    fields = {}
    for key, value in re.findall(r"^- ([^：\n]+)：([^\n]*)$", text, re.M):
        if key in fields or value.strip() in {"", "TODO", "待补"}:
            raise ValueError(key)
        fields[key] = value.strip()
    missing = REQUIRED - fields.keys()
    if missing:
        raise ValueError(",".join(sorted(missing)))
    if fields["编号"].strip(chr(96)) != expected:
        raise ValueError("岗位编号")
    if not re.search(r"《听见》\d\d:\d\d–\d\d:\d\d", fields["来源"]):
        raise ValueError("原片定位")
    if fields["状态"] not in {"待验证", "已试用", "限定范围复验", "停用"}:
        raise ValueError("状态")
    if fields["状态"] in {"已试用", "限定范围复验"} and "证据" not in fields:
        raise ValueError("缺复核证据")
    return fields


class DialogueMethods(unittest.TestCase):
    def test_selected_reference_and_entry(self):
        for role, expected in ROLES.items():
            with self.subTest(role=role):
                folder = SKILLS / ("verdantflare-" + role)
                skill = (folder / "SKILL.md").read_text(encoding="utf-8")
                entry = next((folder / "references").glob("01.*.entrypoint.md"))
                workflow = entry.read_text(encoding="utf-8")
                self.assertIn(f"(references/{reply_doc(role)})", skill)
                self.assertIn(f"({reply_doc(role)})", workflow)
                self.assertIn("(scene-examples.md)", workflow)
                self.assertNotIn("《", skill + workflow)
                selected = (folder / "references" / reply_doc(role)).read_text(encoding="utf-8")
                self.assertNotIn("](scene-examples.md", selected)
                self.assertEqual(set(re.findall("《([^》]+)》", selected)), {"听见"})
                fields = validate_method(selected, expected)
                self.assertNotEqual(fields["状态"], "停用")
                archive = (folder / "references/scene-examples.md").read_text(encoding="utf-8")
                for film in ("听见", "遗产", "演绎师"):
                    self.assertIn("《" + film + "》", archive)

    def test_different_delivery_requirements(self):
        for role, indication in (("director-film", "观众"), ("crew-acting", "单镜"),
                                 ("craft-acting", "对手")):
            p = SKILLS / ("verdantflare-" + role) / "references" / reply_doc(role)
            fields = validate_method(p.read_text(encoding="utf-8"), ROLES[role])
            self.assertIn(indication, fields["判断"] + fields["做法"])
        refs = SKILLS / "verdantflare-crew-acting/references"
        self.assertNotIn("《谢小娥》", (refs / "acting-guidance.md").read_text(encoding="utf-8"))
        self.assertIn("《谢小娥》", (refs / "scene-examples.md").read_text(encoding="utf-8"))

    def test_missing_fields_or_unsupported_upgrade(self):
        p = SKILLS / "verdantflare-director-film/references/negotiation.md"
        text = p.read_text(encoding="utf-8")
        for key in REQUIRED:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_method(re.sub("^" + "- " + key + "：.*$", "", text, flags=re.M),
                                ROLES["director-film"])
        no_evidence = re.sub(r"^- 证据：.*$", "", text, flags=re.M)
        with self.assertRaisesRegex(ValueError, "证据"):
            validate_method(re.sub(r"^- 状态：.*$", "- 状态：已试用", no_evidence, flags=re.M),
                            ROLES["director-film"])
        with self.assertRaisesRegex(ValueError, "岗位编号"):
            validate_method(text, ROLES["crew-acting"])


if __name__ == "__main__":
    unittest.main()
