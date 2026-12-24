import tempfile
import unittest
from pathlib import Path

from preview_shot import preview

EXAMPLE = Path(__file__).resolve().parents[1] / "resources/examples/FH-001"


class ShotPreview(unittest.TestCase):
    def test_prompts(self):
        prompts = preview(EXAMPLE)["prompts"]
        for detail in ("85mm", "f/2.8", "3200K", "右手", "近眼"):
            self.assertIn(detail, prompts["A"])
        self.assertIn("玻璃反射", prompts["B"])
        self.assertIn("羊毛纤维", prompts["C"])
        self.assertTrue(all("{" not in text for text in prompts.values()))

    def test_light_and_focus(self):
        prompts = preview(EXAMPLE)["prompts"]
        for detail in ("惊喜", "第一眼", "门缝", "暗眼", "人群和灯牌", "伦勃朗"):
            self.assertIn(detail, prompts["A"])
        self.assertIn("虚影", prompts["B"])
        self.assertNotIn("眼窝", prompts["B"])
        self.assertIn("眼窝", prompts["C"])

    def test_wrong_source_or_shot(self):
        for before, after in (("source: A", "source: B"), ("FH-001", "FH-002"),
                              ("settings: null", "settings: {speed: fast}")):
            with tempfile.TemporaryDirectory() as temp:
                for src in EXAMPLE.glob("*.yaml"):
                    text = src.read_text(encoding="utf-8")
                    if src.name == "Render.yaml":
                        text = text.replace(before, after)
                    (Path(temp) / src.name).write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    preview(Path(temp))
