"""Read the actual crew examples. These are handoffs, not a video API schema."""

from collections import defaultdict
from fractions import Fraction
from pathlib import Path
import re
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1] / "skills"
# Keys that may change in each exercise. A whole list is one replacement.
# Separate deliveries from one role must preserve each other's fields.
CASES = {
    "rain_door": {
        "story": "intent note.knowledge cue",
        "directing": "note.coverage.viewpoint note.coverage.evidence",
        "storyboard.01": "id frames entry action exit",
        "storyboard.02": "first_frame",
        "character.07": "director.subject cast.lead.ref",
        "character.04": "cast.lead.views cast.lead.anchors",
        "set.01": "director.environment space.layout space.path",
        "set.02": "space.reveal",
        "style": "look.palette look.contrast look.surface",
        "lighting": "lighting.change",
        "props": "props.handle.contact",
        "costume": "costume.lead.ref costume.lead.entry costume.lead.change costume.lead.exit",
        "sound": "sound",
        "shot": "references.images note.start_check note.preview note.missing",
    },
    "door_reply": {
        "screenwriting": "note.script.revision note.script.event lines",
        "dialogue": "delivery.L07",
    },
    "duet": {"choreography": "dance.support dance.handoff"},
    "cup_cut": {
        "continuity.02": "take.source take.entry take.exit",
        "continuity.01": "take.break_at",
        "editing": "note.cut.source note.cut.range note.cut.cue note.cut.transition",
        "videoedit": "timeline.clips",
    },
    "changeover": {"happywanmotion": "trial.happywan.source trial.happywan.proxy trial.happywan.join"},
    "four_dance": {
        "magimotion.01": "trial.magi.members trial.magi.support trial.magi.interval",
        "magimotion.02": "trial.magi.inputs",
    },
}


def read_entry(key):
    role, _, number = key.partition(".")
    root = ROOT / ("verdantflare-crew-" + role)
    entry, = (root / "references").glob((number or "01") + ".*.entrypoint.md")
    home = (root / "SKILL.md").read_text(encoding="utf-8")
    text = entry.read_text(encoding="utf-8")
    first = text.split("## 2. ", 1)[0]
    summary = re.search(r"^\*\*镜头交接。\*\* (.+)", first, re.M)
    if "references/" + entry.name not in home or not summary:
        raise ValueError(f"Unreachable handoff: {entry}")
    if role in {"lighting", "shot"}:
        workflow = entry.with_suffix("").with_suffix(".workflow.md")
        if workflow.name not in text:
            raise ValueError(f"Missing workflow link: {entry}")
        text = workflow.read_text(encoding="utf-8")
    return summary[1], text


def example(key, shot):
    _, text = read_entry(key)
    blocks = re.findall(r"^```yaml\n(target: .*?)^```", text, re.M | re.S)
    rows = [yaml.safe_load(b) for b in blocks]
    row, = [r for r in rows if r["target"]["shot_id"] == shot]
    return row


def paths_of(row, expected, prefix=""):
    for key, value in row.items():
        name = prefix + key
        if not value:
            raise ValueError(f"Empty replacement: {name}")
        if isinstance(value, dict) and name not in expected:
            yield from paths_of(value, expected, name + ".")
        else:
            yield name


class CrewDeliveryExamples(unittest.TestCase):
    def test_fields_are_named_even_when_only_the_first_handoff_is_loaded(self):
        # A short answer can mention the generic key, never the sample actor or line.
        for jobs in CASES.values():
            for job, fields in jobs.items():
                with self.subTest(job=job):
                    summary, _ = read_entry(job)
                    keys = [path.rsplit(".", 1)[-1] for path in fields.split()]
                    if job == "dialogue":
                        keys = ["delivery.<line>", "listener", "position", "stress", "pause"]
                    for key in keys:
                        self.assertRegex(summary, r"(?<![a-z_])" + re.escape(key) + r"(?![a-z_])")

    def test_six_exercises_keep_one_target_and_distinct_owners(self):
        for shot, jobs in CASES.items():
            owners = defaultdict(list)
            targets = set()
            for job, fields in jobs.items():
                with self.subTest(shot=shot, job=job):
                    row = example(job, shot)
                    target = row.pop("target")
                    self.assertEqual(set(target), {"revision", "beat_id", "shot_id"})
                    targets.add((target["revision"], target["beat_id"]))
                    expected = fields.split()
                    keys = list(paths_of(row, expected))
                    self.assertCountEqual(keys, expected)
                    for key in keys:
                        owners[key].append(job)
            self.assertEqual(len(targets), 1, shot)
            self.assertFalse({k: v for k, v in owners.items() if len(v) > 1})

    def test_first_frame_and_reference_roles_are_independent(self):
        def get(job):
            return example(job, "rain_door")

        board = get("storyboard.01")
        self.assertEqual(board["target"]["beat_id"], board["id"])
        self.assertEqual(board["frames"], [0, 5 * 24])
        self.assertEqual(get("storyboard.02")["first_frame"]["approval"], "pending")
        shot = get("shot")
        subject = get("character.07")["director"]["subject"]
        room = get("set.01")["director"]["environment"]
        identity, environment = shot["references"]["images"]
        self.assertEqual((identity["id"], identity["role"]), (subject, "identity"))
        self.assertEqual((environment["id"], environment["role"]), (room, "environment"))
        self.assertEqual(identity["asset"], get("character.07")["cast"][subject]["ref"])
        for image in (identity, environment):
            self.assertIn(image["asset"], shot["note"]["missing"])
        event, = get("sound")["sound"]
        self.assertEqual(set(event), {"source", "event", "sync"})

    def test_delivery_keeps_dialogue_verbatim(self):
        line, = example("screenwriting", "door_reply")["lines"]
        notes = example("dialogue", "door_reply")["delivery"]
        self.assertEqual(line["text"], "谁在外面？")
        self.assertEqual(set(notes), {line["id"]})
        delivery = notes[line["id"]]
        self.assertEqual(set(delivery), {"listener", "position", "stress", "pause"})
        self.assertIn(delivery["stress"], line["text"])

    def test_selected_source_and_edit_agree_on_exclusive_out(self):
        cut = example("editing", "cup_cut")["note"]["cut"]
        clip, = example("videoedit", "cup_cut")["timeline"]["clips"]
        source = example("continuity.02", "cup_cut")["take"]
        self.assertEqual(cut["source"], clip["source"])
        self.assertIn(clip["source"], source["source"])
        self.assertEqual(cut["range"], clip["source_range"])
        first, out = cut["range"]
        self.assertIn(f"源帧 {first}", source["entry"])
        self.assertIn(f"源帧 {out - 1}", source["exit"])
        left, right = clip["target_range"]
        self.assertEqual(Fraction(right - left, 24) * clip["speed"], Fraction(out - first, 24))
        self.assertEqual(Fraction(out - first, 24) * 30, 45)

    def test_special_trials_respect_frame_origin_and_earliest_unusable_frame(self):
        trial = example("happywanmotion", "changeover")["trial"]["happywan"]
        start, stop = map(int, re.search(r"源帧(\d+)至(\d+)前", trial["source"]).groups())
        self.assertIn(f"首格对源帧{start}", trial["proxy"])
        source, proxy = map(int, re.search(r"源帧(\d+)对P1帧(\d+)", trial["join"]).groups())
        self.assertTrue(start <= source < stop)
        self.assertEqual(source - start, proxy)
        proxy_trial = example("magimotion.01", "four_dance")["trial"]["magi"]
        live = example("magimotion.02", "four_dance")["trial"]["magi"]
        failures = [int(n) for n in re.findall(r"帧(\d+)", proxy_trial["support"])]
        self.assertIn(f"至{min(failures)}前", proxy_trial["interval"])
        self.assertIn("M2", proxy_trial["members"])
        self.assertIn("M2", live["inputs"])
