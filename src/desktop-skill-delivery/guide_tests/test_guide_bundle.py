"""Release binding tests; require an explicitly pinned real candidate."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
WORKSPACE = TOOLS.parents[2]
sys.path.insert(0, str(TOOLS))
import guide_bundle as g


class GuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.candidate = Path(os.environ['VF_GUIDE_TEST_CANDIDATE']).absolute()
        cls.pin = os.environ['VF_GUIDE_TEST_MANIFEST_SHA256']
        g.pinned_candidate(cls.candidate, cls.pin)

    def setUp(self):
        root = WORKSPACE / '.tmp' / 'workbuddy-guide-tests'
        root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.base = Path(self.temp.name)
        self.source = self.base / 'source'
        for name in g.SOURCES:
            dest = self.source / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(WORKSPACE / name, dest)
        self.state = patch.object(g.d, 'source_state', return_value={'commit': 'a' * 40, 'dirty': True})
        self.state.start()
        self.output = self.base / 'guide'

    def tearDown(self):
        self.state.stop()
        self.temp.cleanup()

    def build(self):
        return g.build(self.source, self.candidate, self.pin, self.output)

    def test_deterministic_and_source_free_readback(self):
        first = self.build()
        second = self.base / 'second'
        g.build(self.source, self.candidate, self.pin, second)
        self.assertEqual({p.name: p.read_bytes() for p in self.output.iterdir()},
                         {p.name: p.read_bytes() for p in second.iterdir()})
        shutil.rmtree(self.source)
        self.assertEqual(g.verify(self.candidate, self.pin, self.output, first['guide_manifest_sha256']), first)
        body = (self.output / 'Install.md').read_text()
        self.assertEqual(body.count('> 请从 VF Center'), 11)
        self.assertNotIn('{{', body)
        self.assertIn('不可用于正式安装', body)
        self.assertFalse(first['desktop_acceptance'])
        self.assertFalse(first['installable'])

    def test_candidate_pin_precedes_output_creation(self):
        with self.assertRaisesRegex(g.d.Invalid, 'CANDIDATE_PIN_MISMATCH'):
            g.build(self.source, self.candidate, '0' * 64, self.output)
        self.assertFalse(self.output.exists())

    def test_guide_pin_is_required_even_with_self_consistent_hashes(self):
        receipt = self.build()
        path = self.output / 'guide-manifest.json'
        record = g.d.decode(path.read_bytes())
        record['guide_source_repository']['commit'] = 'b' * 40
        path.write_bytes(g.d.encoded(record))
        with self.assertRaisesRegex(g.d.Invalid, 'GUIDE_PIN_MISMATCH'):
            g.verify(self.candidate, self.pin, self.output, receipt['guide_manifest_sha256'])

    def test_package_or_dependency_relabel_rejected_with_new_guide_pin(self):
        self.build()
        path = self.output / 'guide-manifest.json'
        original = g.d.decode(path.read_bytes())
        for key, value in [('release_id', 'different'), ('packages', {})]:
            with self.subTest(key=key):
                changed = dict(original, **{key: value})
                path.write_bytes(g.d.encoded(changed))
                with self.assertRaisesRegex(g.d.Invalid, 'GUIDE_RELEASE_MISMATCH'):
                    g.verify(self.candidate, self.pin, self.output, g.d.digest(path.read_bytes()))

    def test_document_corruption_rejected(self):
        receipt = self.build()
        path = self.output / 'Install.md'
        path.write_bytes(path.read_bytes() + b'changed\n')
        with self.assertRaisesRegex(g.d.Invalid, 'GUIDE_FILE_HASH_MISMATCH'):
            g.verify(self.candidate, self.pin, self.output, receipt['guide_manifest_sha256'])

    def test_extra_file_and_symlink_rejected(self):
        receipt = self.build()
        extra = self.output / 'extra'
        extra.write_text('not admitted')
        with self.assertRaisesRegex(g.d.Invalid, 'GUIDE_UNEXPECTED_FILE'):
            g.verify(self.candidate, self.pin, self.output, receipt['guide_manifest_sha256'])
        extra.unlink()
        path = self.output / 'Install.md'
        saved = self.base / 'saved'
        path.rename(saved)
        path.symlink_to(saved)
        with self.assertRaises(g.d.Invalid):
            g.verify(self.candidate, self.pin, self.output, receipt['guide_manifest_sha256'])

    def test_existing_output_is_preserved(self):
        self.build()
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        with self.assertRaisesRegex(g.d.Invalid, 'GUIDE_OUTPUT_EXISTS'):
            self.build()
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_missing_prompt_or_unknown_template_cannot_ship(self):
        source = self.source / next(iter(g.SOURCES))
        original = source.read_text()
        source.write_text(original.replace('的 verdantflare-image，', '的 wrong-skill，'))
        with self.assertRaisesRegex(g.d.Invalid, 'GUIDE_SKILL_SET_MISMATCH'):
            self.build()
        self.assertFalse(self.output.exists())
        source.write_text(original + '\n{{unknown}}\n')
        with self.assertRaisesRegex(g.d.Invalid, 'GUIDE_TEMPLATE_UNRESOLVED'):
            self.build()
        self.assertFalse(self.output.exists())


if __name__ == '__main__':
    unittest.main()
