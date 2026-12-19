"""Run offline checks with unittest. Set MJ_STYLE_ASSETS to include real project evidence."""

import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from check_recipe import verify, preflight, build_manifest
from mj_source import extract

STYLES = Path(__file__).resolve().parents[1] / "resources/styles"
JOB = "11111111-1111-4111-8111-111111111111"


def chunk(tag, value):
    return struct.pack(">I", len(value)) + tag + value + struct.pack(">I", zlib.crc32(tag + value))


class Metadata(unittest.TestCase):
    def test_png_text(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "src.png"
            desc = f"金色 --ar 9:16 --v 8.2 Job ID: {JOB}".encode()
            for tag, value in [(b"tEXt", desc), (b"iTXt", b"\0\0\0\0" + desc),
                               (b"zTXt", b"\0" + zlib.compress(desc))]:
                data = chunk(tag, b"Description\0" + value)
                prefix = b"\x89PNG\r\n\x1a\n" + chunk(b"tEXt", b"Author\0private")
                file.write_bytes(prefix + data + chunk(b"IEND", b""))
                self.assertEqual(extract(file), dict(index=None, prompt="金色", parameters="--ar 9:16 --v 8.2",
                                                     job_url="https://www.midjourney.com/jobs/" + JOB))
                file.write_bytes(prefix + data[:-1] + bytes([data[-1] ^ 1]) + chunk(b"IEND", b""))
                with self.assertRaisesRegex(ValueError, "CRC"):
                    extract(file)


@unittest.skipUnless(os.getenv("MJ_STYLE_ASSETS"), "Set MJ_STYLE_ASSETS for full evidence verification")
class PublishedStyle(unittest.TestCase):
    def setUp(self):
        self.root = Path(os.environ["MJ_STYLE_ASSETS"]).resolve()
        self.recipe = json.loads((STYLES / "jinbo-zhaoying/style.json").read_bytes())
        self.shots = self.recipe["evidence"]

    def export(self):
        verify(self.recipe, self.root)
        return build_manifest(self.recipe, self.root, preflight(self.recipe, self.root))

    def test_legacy_archive(self):
        recipe = json.loads((STYLES / "qingwu-liuguang/style.json").read_bytes())
        verify(recipe, self.root, "0.1.0")

    def test_normal(self):
        result = self.export()
        self.assertEqual(result["media"][0]["sha256"], self.shots[5]["result"]["sha256"])
        self.assertEqual(len(result["media"]), 14)
        self.assertEqual(result["prompt"].count("## "), 13)
        self.assertEqual(result["definition"]["shots"][0]["base"], self.shots[0]["result"]["sha256"])

    def test_selected_shots(self):
        for indices in ([5], [1, 3, 5]):
            with self.subTest(indices=indices):
                selected = [self.shots[i] for i in indices]
                self.recipe["evidence"] = selected
                result = self.export()
                self.assertEqual(len(result["media"]), 2 * len(selected) + 2)
                self.assertEqual(result["prompt"].count("## "), 2 * len(selected) + 1)
                self.assertEqual([s["title"].split(" / ")[0] for s in result["definition"]["shots"]],
                                 [s["shot"] for s in selected])

    def test_invalid_shot_order(self):
        for indices in ([], [0, 0, 5], [5, 0]):
            with self.subTest(indices=indices), self.assertRaisesRegex(ValueError, "shot"):
                self.recipe["evidence"] = [self.shots[i] for i in indices]
                preflight(self.recipe, self.root)

    def test_wrong_source(self):
        self.recipe["references"]["job_url"] = f"https://www.midjourney.com/jobs/{JOB}?index=0"
        with self.assertRaisesRegex(ValueError, "job_url"):
            self.export()

    def test_missing_prompt(self):
        self.shots[0]["mj_edit"]["submitted_prompt"] = self.shots[1]["submitted_prompt"]
        with self.assertRaisesRegex(ValueError, "prompt"):
            self.export()

    def test_no_edit(self):
        self.shots[0].pop("mj_edit")
        with self.assertRaisesRegex(ValueError, "Missing MJ Edit"):
            self.export()

    def test_crossed_edit(self):
        self.shots[0]["mj_edit"] = self.shots[1]["mj_edit"]
        with self.assertRaisesRegex(ValueError, "Wrong MJ input"):
            self.export()

    def test_cover_is_not_edit(self):
        self.recipe["cover"].update(self.shots[5]["mj_edit"]["result"])
        with self.assertRaisesRegex(ValueError, "selected result"):
            self.export()
