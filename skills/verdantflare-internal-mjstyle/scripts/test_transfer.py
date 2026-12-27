"""Local request and receipt checks. No network access."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import yaml

from transfer import compile_batch, digest, reconcile, verify_receipts


class Transfer(unittest.TestCase):
    def write(self, key, value):
        data = yaml.safe_dump(value).encode()
        (self.root / key).write_bytes(data)
        return dict(key=key, sha256=hashlib.sha256(data).hexdigest())

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.recipe = json.loads((Path(__file__).parents[1] /
                                  "resources/styles/cold-rain-firelight/style.json").read_bytes())
        self.keys = ["F01", "F05"]
        for i, ref in enumerate([self.recipe["references"], *self.recipe["additional_references"]]):
            ref["image"] = self.write(f"ref{i}", i)
            ref["original_prompt"] = self.write(f"meta{i}", dict(
                sources=dict(file=f"ref{i}", url=ref["job_url"]),
                generation=dict(midjourney=dict(prompt="night"))))
        style = self.recipe["style_id"]
        self.write("Style.yaml", dict(style_id=style, recipe_version=self.recipe["recipe_version"], shots=self.keys))
        for key in self.keys:
            (self.root / key).mkdir()
            self.write(key + "/Shot.yaml", dict(id=key, style_id=style,
                       source=self.write(key + ".png", key), preserve="face"))
            self.write(key + "/Render.yaml", dict(shot_id=key, source="A", region="full", prompt="rain"))
        self.jobs = self.compile()
        self.rows = [dict(shot=k, task_id=k, status="completed", request_key=j["request_key"],
                          source_sha256=j["source"]["sha256"], prompt=j["prompt"],
                          result=self.write(k + ".out", "out" + k)) for k, j in self.jobs.items()]

    def compile(self):
        return compile_batch(self.recipe, self.root, self.root)

    def test_stable_pair_and_reordered_results(self):
        self.assertEqual(self.jobs, self.compile())
        self.assertEqual(len(set(j["request_key"] for j in self.jobs.values())), 2)
        reconcile(self.jobs, self.rows[::-1], self.root)
        self.assertEqual(verify_receipts(self.recipe, self.root, self.root, self.rows), self.jobs)

    def test_reject_execution_controls_before_freezing_jobs(self):
        for field in ("budget_limit", "budget_unit", "price_ceiling", "total_budget", "budget_per_call",
                      "points", "platform_points", "budget", "quote_id", "approval", "approved",
                      "approval_id", "budget_approved"):
            with self.subTest(field=field):
                recipe = dict(self.recipe, execution={**self.recipe["execution"], field: None})
                with self.assertRaisesRegex(ValueError, "^unsupported_parameter: " + field + "$"):
                    compile_batch(recipe, self.root, self.root)

    def test_legacy_receipts_keep_original_keys_without_exporting_jobs(self):
        recipe = dict(self.recipe, execution=dict(self.recipe["execution"], budget_limit="0.5"))
        rows = []
        for row in self.rows:
            job = dict(self.jobs[row["shot"]], settings=recipe["execution"], recipe_sha256=digest(recipe))
            del job["request_key"]
            rows.append(dict(row, request_key="mjstyle-" + digest(job)[:32]))
        self.assertEqual(verify_receipts(recipe, self.root, self.root, rows[::-1]),
                         {"verified_shots": self.keys, "reconciliation_only": True})
        with self.assertRaisesRegex(ValueError, "Receipt mismatch"):
            verify_receipts(recipe, self.root, self.root, self.rows)

    def test_missing_or_wrong_receipts(self):
        for row in [dict(status="pending"), dict(prompt="other"), dict(request_key="other"),
                    dict(source_sha256="other"), dict(result=self.rows[0]["result"]),
                    dict(task_id="F01"), dict(result=self.jobs["F01"]["source"])]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                reconcile(self.jobs, [self.rows[0], {**self.rows[1], **row}], self.root)
        with self.assertRaises(ValueError):
            reconcile(self.jobs, self.rows[:1], self.root)

    def test_version_and_secondary_reference(self):
        version = self.recipe["recipe_version"]
        self.recipe["recipe_version"] = "0.0.0"
        with self.assertRaises(ValueError):
            self.compile()
        self.recipe["recipe_version"] = version
        self.write("ref1", "changed")
        with self.assertRaises(ValueError):
            self.compile()

    def test_wrong_shot_or_chained_edit(self):
        for field, value in [("source", "C"), ("region", "mask"), ("shot_id", "F05")]:
            render = dict(shot_id="F01", source="A", region="full", prompt="rain")
            render[field] = value
            self.write("F01/Render.yaml", render)
            with self.assertRaises(ValueError):
                self.compile()

    def test_single_and_duplicate(self):
        for keys in [[], ["F01", "F01"], ["../F01"], ["F01"]]:
            self.write("Style.yaml", dict(style_id=self.recipe["style_id"],
                                         recipe_version=self.recipe["recipe_version"], shots=keys))
            if keys == ["F01"]:
                self.assertEqual(self.compile()["F01"], self.jobs["F01"])
            else:
                with self.assertRaises(ValueError):
                    self.compile()

    def test_source_changed(self):
        self.write("F05.png", "changed")
        with self.assertRaises(ValueError):
            self.compile()

    def test_studio_owns_queue(self):
        for job in self.jobs.values():
            self.assertNotIn("speed", job["settings"])
        for value in ("fast", "relax", "turbo", None):
            self.recipe["execution"]["speed"] = value
            with self.assertRaisesRegex(ValueError, "Studio"):
                self.compile()
        del self.recipe["execution"]["speed"]
        self.recipe["prompt_template"] += " --relax"
        with self.assertRaisesRegex(ValueError, "Studio"):
            self.compile()
