import json
import tempfile
import unittest
from pathlib import Path
from character import register, lookup, documents


class TestCharacter(unittest.TestCase):
    card = json.dumps(dict(identity_notes="小雨", appearance="圆脸", costume="蓝裙"))
    sheet = "## 1. 人物提示词\n圆脸\n## 2. 妆造 01\n蓝裙"

    def test_split(self):
        docs = documents(self.card, self.sheet)
        self.assertEqual(docs["prompts/identity.txt"], "圆脸")
        self.assertIn("蓝裙", docs["prompts/costume.txt"])
        with self.assertRaises(ValueError):
            documents(self.card, self.sheet.replace("蓝", "红"))

    def test_ambiguous_across_pages(self):
        def page(tool, args):
            self.assertEqual(tool, "world.list")
            key = args.get("cursor", "a")
            return dict(items=[dict(name="小雨", asset_id=key, head_asset_version_id="v")],
                        next_cursor="b" if key == "a" else "")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            lookup(page, ["小雨"])

    def test_duplicate_and_recovery(self):
        writes = []
        rows = []
        content = {}
        manifest = {}
        ids = dict(asset_id="a", asset_version_id="v")

        def call(tool, args):
            if tool == "world.list":
                return dict(items=rows, next_cursor="")
            if tool == "world.get":
                return dict(**ids, manifest=manifest)
            if tool == "artifact.read":
                return dict(text=content[args["content_ref"]["version_id"]])
            writes.append(args)
            if tool == "world.draft":
                if "manifest" in args:
                    manifest.update(args["manifest"], asset_type="character")
                return dict(draft_id="d", revision_id="r")
            if tool == "artifact.write":
                content[args["write_id"]] = args["text"]
                if len(writes) == 2:
                    raise TimeoutError()
                return dict(version=dict(store_id="s", artifact_id="a", version_id=args["write_id"]))
            self.assertEqual(tool, "world.register")
            rows.append(dict(name="小雨", asset_id="a", head_asset_version_id="v"))
            return ids

        with tempfile.TemporaryDirectory() as root:
            args = call, Path(root)/"state", "小雨", [], self.card, self.sheet
            with self.assertRaises(TimeoutError):
                register(*args)
            self.assertEqual(register(*args), ids)
            self.assertEqual(writes[:2], writes[2:4])
            count = len(writes)
            self.assertEqual(register(*args), ids)
            content.update(dict.fromkeys(content, "different"))
            with self.assertRaisesRegex(ValueError, "mismatch"):
                register(*args)
            self.assertEqual(len(writes), count)
