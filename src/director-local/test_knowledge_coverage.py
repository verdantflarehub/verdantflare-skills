"""Negative cases for the one-entry director package, offline."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import knowledge_coverage as coverage

director = coverage.director
PAGE = 'assets/roles/crew-movement/scene-examples.md'


class KnowledgeCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = director.assemble()

    def package(self, files):
        stream = io.BytesIO()
        with ZipFile(stream, 'w') as out:
            for name, data in files.items():
                out.writestr(director.NAME + '/' + name, data)
        return stream.getvalue()

    def test_all_titles_and_sections(self):
        result = coverage.inspect(self.package(self.files))
        self.assertTrue(all('entry' in t for r in result['roles'].values() for t in r['topics'].values()))
        self.assertIn('## 5. 群像、遮挡与出口', result['roles']['director-film']['sections'])
        self.assertEqual(result['pages'], len(list(director.SK.glob('*/references/scene-examples.md'))))
        movement = result['roles']['crew-movement']['topics']
        self.assertIn('沉默时该推到多近', movement)
        self.assertIn('先动作还是先身份', result['roles']['craft-stage']['topics'])
        self.assertIn('安静规则与听觉连接', result['roles']['craft-sound']['topics'])

    def test_outdated_source_and_rehashed_wrong_body(self):
        for change, message in [('source', 'outdated role source'), ('body', 'incorrect projection')]:
            files = self.files.copy()
            manifest = json.loads(files['manifest.json'])
            if change == 'source':
                manifest['files'][PAGE]['source_sha256'] = '0' * 64
            else:
                files[PAGE] = files[PAGE].splitlines()[0] + b'\n'
                manifest['files'][PAGE]['sha256'] = director.sha(files[PAGE])
            files['manifest.json'] = json.dumps(manifest).encode()
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                coverage.inspect(self.package(files))

    def test_missing_page_leaves_previous_pilot_intact(self):
        files = self.files.copy()
        del files[PAGE]
        with tempfile.TemporaryDirectory() as tmp, patch.object(director, 'assemble', return_value=files):
            dest = Path(tmp) / 'director.zip'
            dest.write_bytes(b'previous')
            with self.assertRaisesRegex(ValueError, 'package inventory mismatch.*crew-movement/scene-examples'):
                director.build(dest)
            self.assertEqual(dest.read_bytes(), b'previous')

    def test_reject_outdated_cli(self):
        files = {**self.files, 'scripts/vf.py': b'raise AssertionError()'}
        with self.assertRaisesRegex(ValueError, 'outdated director entry or script'):
            coverage.inspect(self.package(files))

    def test_change_scope_includes_removed_docs_but_not_scripts(self):
        base = 'skills/verdantflare-crew-movement/'
        old = base + 'references/removed.md'
        files = [base + 'SKILL.md', old, base + 'scripts/tool.py', base + 'references/clip-source.md']
        self.assertEqual([files[0], old], coverage.changed_inputs(files, 'crew-movement'))
        self.assertEqual([], coverage.changed_inputs(files, 'crew-shot'))

    def test_unregistered_role_with_examples(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(director, 'SK', Path(tmp)):
            extra = Path(tmp) / 'verdantflare-crew-new/references/scene-examples.md'
            extra.parent.mkdir(parents=True)
            extra.touch()
            with self.assertRaisesRegex(ValueError, 'crew-new'):
                list(coverage.role_sources())

    def test_wrong_first_hit_and_wrong_routes(self):
        role = 'crew-movement'
        text = '## 1. 起步\n\n**等谁。** 先见对手。\n'
        with tempfile.TemporaryDirectory() as tmp, patch.object(coverage.vf, 'LIB', Path(tmp).resolve()):
            page = Path(tmp) / 'roles' / role / coverage.PAGE
            page.parent.mkdir(parents=True)
            for body, routes, error in [
                ('等谁的索引\n' + text, [], 'must return'),
                (text, [], 'missing from entry'),
                (text, [('2-起步', '等谁', 'workflow.md')], 'expects #1-起步'),
                (text, [('1-起步', '已撤题', 'workflow.md')], 'advertised topic'),
                (text.replace('先见对手。', ''), [], 'empty example'),
            ]:
                page.write_text(body)
                with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                    coverage.check_page(role, body, routes, {'roles': [role]})


if __name__ == '__main__':
    unittest.main()
