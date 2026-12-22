"""Check the three role examples as partial handoffs, without a service or a model."""

from pathlib import Path
import re
import unittest

import yaml


SKILLS = Path(__file__).resolve().parents[1] / "skills"
# Only the three repairs to the shared rain_door beat. These are not required
# fields for every assignment, nor a second implementation of the shot format.
REPAIRS = {
    "camera": ("01.coverage", "entrypoint", {"camera.framing"}),
    "movement": ("01.motion-path", "entrypoint", {"camera.movement"}),
    "acting": ("01.performance", "workflow", {"performance.lead.shown", "performance.lead.expression"}),
}


def fields(mapping, prefix=""):
    for key, value in mapping.items():
        name = prefix + key
        if isinstance(value, dict) and value:
            yield from fields(value, name + ".")
        else:
            yield name, value


class ShotHandoffs(unittest.TestCase):
    def test_first_section_carries_the_decision_when_only_one_line_is_loaded(self):
        # The host reads the first handoff line. A heading elsewhere or a link
        # to an unindexed rules file alone will not reach the caller.
        required = {
            "camera": ("camera.framing", "camera.angle"),
            "movement": ("camera.movement",),
            "acting": ("performance.<actor>", "emotion", "felt", "shown", "cue",
                       "frames", "start", "action", "expression", "end"),
        }
        for role, (name, _, _) in REPAIRS.items():
            with self.subTest(role=role):
                root = SKILLS / f"verdantflare-crew-{role}"
                home = (root / "SKILL.md").read_text(encoding="utf-8")
                path = f"references/{name}.entrypoint.md"
                self.assertIn(f"]({path})", home)
                entry = (root / path).read_text(encoding="utf-8")
                self.assertEqual(len(re.findall(r"^\*\*镜头交接。\*\* .+$", home, re.M)), 1)
                matches = re.findall(r"^\*\*镜头交接。\*\* (.+)$", entry, re.M)
                self.assertEqual(len(matches), 1)
                inputs = entry.split("## 1. 输入与输出", 1)[1].split("## 2. ", 1)[0]
                self.assertIn(matches[0], inputs)
                for field in required[role]:
                    self.assertIn(f"`{field}`", matches[0])

    def test_rain_door_repairs_preserve_siblings_and_share_a_target(self):
        # Blank values and unrelated keys (even with identical values) would
        # let one role erase another's choices in a later revision.
        for role, (name, part, expected) in REPAIRS.items():
            with self.subTest(role=role):
                path = SKILLS / f"verdantflare-crew-{role}/references/{name}.{part}.md"
                blocks = re.findall(r"^```yaml\n(.*?)^```", path.read_text(encoding="utf-8"), re.M | re.S)
                patches = [yaml.safe_load(block) for block in blocks]
                matches = [
                    p for p in patches
                    if isinstance(p, dict) and isinstance(p.get("target"), dict)
                    and p["target"].get("shot_id") == "rain_door"
                ]
                self.assertEqual(len(matches), 1, path)
                patch = matches[0]
                self.assertEqual(patch.pop("target"), {
                    "shot_id": "rain_door", "revision": "r01", "beat_id": "B1",
                })
                changes = dict(fields(patch))
                self.assertEqual(set(changes), expected)
                for value in changes.values():
                    self.assertIsInstance(value, str)
                    self.assertTrue(value.strip())
