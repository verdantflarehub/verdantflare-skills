import importlib.util
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "skills/verdantflare-crew-choreography/scripts/practice.py"
spec = importlib.util.spec_from_file_location("practice", SCRIPT)
practice = importlib.util.module_from_spec(spec)
spec.loader.exec_module(practice)


class PracticeTest(unittest.TestCase):
    def test_catalog(self):
        moves, sources, phrases = practice.load()
        self.assertEqual(Counter(k[2] for k in moves), dict(H=30, K=40, J=25, W=20, F=20, I=20, T=15, G=30))
        self.assertEqual(set(sources), {m["source"] for m in moves.values()})
        self.assertTrue(all(s["url"].startswith("https://") for s in sources.values()))
        self.assertEqual(Counter(p["counts"] for p in phrases.values()), {"16": 8, "32": 8})
        self.assertEqual(len({m["name"] for m in moves.values()}), len(moves))
        self.assertTrue(all("未实跳、未生成" in v["status"] for v in [*moves.values(), *phrases.values()]))

    def test_filter(self):
        moves, _, _ = practice.load()
        hits = list(practice.select(moves, "K", 124, "左", "右"))
        self.assertIn("P-K02", hits)
        self.assertNotIn("P-K27", hits)
        self.assertTrue(all(k.startswith("P-K") and moves[k]["start"] == "左"
                            and moves[k]["end"] == "右" for k in hits))

    def test_broken_links(self):
        for table, mid, field, value, problem in [
            ("moves", "P-H01", "source", "unknown", "来源"),
            ("moves", "P-H01", "end", "左", "承重不接"),
            ("phrases", "Q01", "steps", "P-H01 P-H03 P-F02 P-F99", "缺少"),
            ("phrases", "Q01", "counts", "16", "拍数"),
            ("phrases", "D01", "bpm", "168", "超出"),
            ("phrases", "Q01", "links", "只有一处", "接续"),
        ]:
            with self.subTest(field=field):
                data = {name: practice.read(practice.ROOT, name) for name in practice.HEADERS}
                data[table][mid][field] = value
                with patch.object(practice, "read", side_effect=lambda root, name: data[name]):
                    with self.assertRaisesRegex(ValueError, problem):
                        practice.load()

    def test_empty_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "moves.tsv"
            shutil.copy(practice.ROOT / path.name, path)
            cells = path.read_text(encoding="utf8").splitlines()[1].split("\t")
            path.write_text(path.read_text(encoding="utf8").replace(cells[6], ""), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "空值"):
                practice.read(path.parent, "moves")
