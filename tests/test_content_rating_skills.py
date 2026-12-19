"""Validate K09 post-generation content rating steps, rubric v1.0 sync, and moss-image notes across media skills."""

import re
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
MEDIA_SKILLS = {
    "verdantflare-atomic-image": "image.rate_content",
    "verdantflare-atomic-speech": "speech.rate_content",
    "verdantflare-atomic-music": "music.rate_content",
    "verdantflare-atomic-video": "video.rate_content",
    "verdantflare-director-mv": ".rate_content",
    "verdantflare-director-shortdrama": ".rate_content",
}


def rating_step(skill_name):
    # Flat capability packs share the gate across their entrypoints.
    return {
        "verdantflare-atomic-video": "00.common.acceptance.md",
        "verdantflare-director-shortdrama": "content-rating-step.md",
    }.get(skill_name, "00.common.rules.md")


class ContentRatingSkillTests(unittest.TestCase):
    def test_media_skills_have_consistent_rubric_and_step_references(self):
        rubric_texts = {}
        for skill_name, rate_tool in MEDIA_SKILLS.items():
            with self.subTest(skill=skill_name):
                skill_dir = ROOT / "skills" / skill_name
                skill_md = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
                rubric_path = skill_dir / "references" / "content-rating-rubric.md"
                step_path = skill_dir / "references" / rating_step(skill_name)

                self.assertTrue(rubric_path.is_file(), f"Missing {rubric_path}")
                self.assertTrue(step_path.is_file(), f"Missing {step_path}")

                self.assertIn(f"](references/{step_path.name})", skill_md)

                rubric_text = rubric_path.read_text(encoding="utf-8")
                step_text = step_path.read_text(encoding="utf-8")
                self.assertIn("rubric v1.0", rubric_text.splitlines()[2])
                self.assertIn("S1 露骨性内容", rubric_text)
                self.assertIn("V1 极端血腥暴力", rubric_text)
                self.assertIn("不确定即标 nsfw", rubric_text)
                self.assertIn("rubric v1.0", step_text)
                self.assertIn(rate_tool, step_text)
                self.assertIn("](content-rating-rubric.md)", step_text)
                self.assertRegex(step_text, r"nsfw.*不(?:写入?|调用) `project\.commit`")
                self.assertRegex(step_text, r"nsfw.*不调用? `world\.register`")

                # Only the three local navigation links vary. Compare every other
                # character, including the category definitions and thresholds.
                link = r"\[[^\]]+\]\(" + re.escape(step_path.name) + r"(?:#[^)]+)?\)"
                normalized, count = re.subn(link, "[rating step]", rubric_text)
                self.assertEqual(count, 3)
                rubric_texts[skill_name] = normalized

                for doc_path in (rubric_path, step_path):
                    text = doc_path.read_text(encoding="utf-8")
                    for raw in re.findall(r"\]\(([^)]+)\)", text):
                        url = urlsplit(raw)
                        if url.scheme or not url.path:
                            continue
                        target = (doc_path.parent / unquote(url.path)).resolve()
                        self.assertTrue(target.exists(), f"Broken link {raw} in {doc_path}")

        self.assertEqual(len(set(rubric_texts.values())), 1, "All skill rubric copies must be identical")

    def test_video_and_audio_specific_k09_requirements(self):
        video = "verdantflare-atomic-video"
        video_step = (ROOT / "skills" / video / "references" / rating_step(video)).read_text(encoding="utf-8")
        self.assertRegex(video_step, r"至少每 2 秒 ?[一1] ?帧")
        self.assertIn("不少于 8 帧", video_step)
        self.assertRegex(video_step, r"镜头切换处的?关键帧")

        for audio_skill in ("verdantflare-atomic-speech", "verdantflare-atomic-music"):
            step_text = (ROOT / "skills" / audio_skill / "references" / rating_step(audio_skill)).read_text(
                encoding="utf-8"
            )
            self.assertIn("未转写音频", step_text)

    def test_image_skill_includes_moss_image_engine_notes(self):
        image_dir = ROOT / "skills" / "verdantflare-atomic-image"
        skill_md = (image_dir / "SKILL.md").read_text(encoding="utf-8")
        moss_ref = image_dir / "references" / "moss-image.md"
        self.assertTrue(moss_ref.is_file())
        self.assertIn("](references/channels.md)", skill_md)
        channels = (image_dir / "references/channels.md").read_text(encoding="utf-8")
        self.assertIn("moss-image", channels)
        self.assertIn("](moss-image.md)", channels)
        moss_text = moss_ref.read_text(encoding="utf-8")
        self.assertIn("reference_artifact_ids", moss_text)
        self.assertIn("1～3 张参考图", moss_text)
        self.assertIn("mask_artifact_id", moss_text)
        self.assertIn("gpu-task-moss-image", moss_text)
        self.assertIn("image.rate_content", moss_text)


if __name__ == "__main__":
    unittest.main()
