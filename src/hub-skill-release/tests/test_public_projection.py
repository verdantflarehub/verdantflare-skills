import importlib.util
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import public_projection as p


class PublicProjectionTests(unittest.TestCase):
    def test_frame_scouting_is_self_contained(self):
        root = Path(__file__).resolve().parents[3]
        sid = 'verdantflare-crew-frame'
        recipe = json.loads((root / 'src/hub-skill-release/recipes/public.json').read_text(encoding='utf-8'))
        item, = (row for row in recipe['skills'] if row['id'] == sid)
        payload = {}
        for name in item['files']:
            raw = (root / p.source_path(sid, name)).read_bytes()
            if name.endswith('.md'):
                raw = p.document(sid, name, raw, source_commit='a' * 40)
            payload[sid + '/' + name] = raw
        p.verify_links(payload)
        scout = 'references/02.mj-scout.entrypoint.md'
        self.assertIn(scout.encode(), payload[sid + '/SKILL.md'])
        self.assertIn(b'/blob/' + b'a' * 40 + b'/skills/verdantflare-crew-midjourney/references/01.scout.entrypoint.md', payload[sid + '/' + scout])
        self.assertIn(b'/blob/' + b'a' * 40 + b'/skills/verdantflare-crew-midjourney/references/02.features.entrypoint.md', payload[sid + '/references/01.film-frame.entrypoint.md'])

    def test_public_catalog_keeps_all_local_document_links(self):
        root = Path(__file__).resolve().parents[3]
        recipe = json.loads((root / 'src/hub-skill-release/recipes/public.json').read_text(encoding='utf-8'))
        payload = {}
        for item in recipe['skills']:
            sid = item['id']
            for name in item['files']:
                raw = (root / p.source_path(sid, name)).read_bytes()
                if name.endswith('.md'):
                    raw = p.document(sid, name, raw, source_commit='a' * 40)
                payload[sid + '/' + name] = raw
        p.verify_links(payload)

    def test_shot_gate_uses_pinned_source_and_keeps_section(self):
        gate = 'verdantflare-crew-shot/references/01.produce-shot.entrypoint.md'
        doc = 'references/production/execution-gate.md'
        raw = f'[gate](../../../{gate}#section)'.encode()
        sid = 'verdantflare-director-shortdrama'
        with self.assertRaisesRegex(ValueError, 'requires a source commit'):
            p.document(sid, doc, raw)
        commit = 'b' * 40
        projected = p.document(sid, doc, raw, source_commit=commit)
        self.assertIn(f'/blob/{commit}/skills/{gate}#section)'.encode(), projected)

    def test_crew_deliverables_survive_public_packaging(self):
        root = Path(__file__).resolve().parents[3]
        recipe = json.loads((root / 'src/hub-skill-release/recipes/public.json').read_text(encoding='utf-8'))
        for skill in recipe['skills']:
            sid = skill['id']
            if not p.source_id(sid).startswith('verdantflare-crew-'):
                continue
            with self.subTest(skill=sid):
                refs = root / 'skills' / p.source_id(sid) / 'references'
                expected = {'references/' + f.name for f in refs.glob('*.entrypoint.md')}
                self.assertTrue(expected)
                self.assertEqual(expected, {f for f in skill['files'] if f.endswith('.entrypoint.md')})
                # An entrypoint alone still opens when the exercise it links was omitted.
                methods = {f.relative_to(refs.parent).as_posix()
                           for f in (refs / 'methods').rglob('*.md')}
                self.assertEqual(methods, {f for f in skill['files'] if f.startswith('references/methods/')})
                for path in expected | methods:
                    self.assertTrue((root / p.source_path(sid, path)).is_file(), path)

    def test_source_names_preserve_installed_ids(self):
        root = Path(__file__).resolve().parents[3]
        self.assertEqual(len(p.SOURCE_NAMES), len(set(p.SOURCE_NAMES.values())))
        for sid, slug in p.SOURCE_NAMES.items():
            with self.subTest(sid=sid):
                entry = root / p.source_path(sid, 'SKILL.md')
                self.assertEqual(entry.parent.name, slug)
                self.assertRegex(slug, r'^verdantflare-(atomic|internal|crew|director)-[a-z0-9]+$')
                raw = entry.read_bytes()
                self.assertIn('name: ' + slug, raw.decode().splitlines())
                self.assertIn('name: ' + sid, p.release_names('SKILL.md', raw).decode().splitlines())

    def test_every_crew_agreement_ships_the_same_casebook(self):
        root = Path(__file__).resolve().parents[1]
        recipes = json.loads((root / "recipes/public.json").read_text(encoding="utf-8"))
        agreement = 'references/common-crew-task.md'
        course = 'references/common-crew-transfer.md'
        learning = 'references/common-crew-learning.md'
        roles = [s for s in recipes['skills'] if agreement in s['files']]
        self.assertTrue(roles)
        for role in roles:
            self.assertIn(learning, role['files'], role['id'])
            self.assertTrue((root.parents[1] / p.source_path(role['id'], learning)).is_file())
            for name in (agreement, course):
                raw = (root.parents[1] / p.source_path(role['id'], name)).read_bytes()
                projected = p.document(role['id'], name, raw)
                self.assertIn(b'(common-crew-learning.md)', projected)
                self.assertNotIn(b'(crew-learning.md', projected)
            self.assertIn(course, role['files'], role['id'])
            source = root.parents[1] / p.source_path(role['id'], agreement)
            self.assertIn(b'(common-crew-transfer.md)', p.document(role['id'], agreement, source.read_bytes()))
            self.assertTrue((root.parents[1] / p.source_path(role['id'], course)).is_file())

    def test_published_study_references_resolve_inside_the_package(self):
        root = Path(__file__).resolve().parents[3]
        recipe = json.loads((root / 'src/hub-skill-release/recipes/public.json').read_text(encoding='utf-8'))
        targets = {
            'verdantflare-crew-character': {
                'references/10.casting.entrypoint.md': '(scene-examples.md#',
                'SKILL.md': '(references/common-cross-shot-identity.md#',
                'references/04.multi-angle-lib.entrypoint.md': '(common-cross-shot-identity.md#',
            },
            'verdantflare-crew-story': {
                'references/01.design-story.entrypoint.md': '(scene-examples.md#',
            },
        }
        for sid, expected in targets.items():
            files, = (item['files'] for item in recipe['skills'] if item['id'] == sid)
            payload = {}
            for name in files:
                raw = (root / p.source_path(sid, name)).read_bytes()
                if name.endswith('.md'):
                    raw = p.document(sid, name, raw, source_commit='a' * 40)
                payload[sid + '/' + name] = raw
            for name, link in expected.items():
                with self.subTest(skill=sid, name=name):
                    self.assertIn(link, payload[sid + '/' + name].decode())
            p.verify_links(payload)

    def test_shared_reference_is_local_and_preserves_anchor(self):
        data = b'[connect](../../ENVIRONMENT.md#auth)'
        out = p.document('verdantflare-image', 'references/use.md', data)
        self.assertEqual(out, b'[connect](common-connection.md#auth)')

    def test_shared_resources_keep_references_valid(self):
        raw = b'[project](project-world.md)'
        self.assertEqual(p.document('verdantflare-image', 'references/common-crew-task.md', raw),
                         b'[project](common-project-world.md)')

    def test_missing_and_escaped_references_reject(self):
        for target in ('../not-published/SKILL.md', '../../outside.md', '%2e%2e/escape.md'):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, 'missing published'):
                p.verify_links({'skill/SKILL.md': ('[read](' + target + ')').encode()})

    def test_utf8_reference_and_optional_external_navigation(self):
        payload = {'skill/SKILL.md': '[审阅](references/审核.md)\n[docs](https://example.org)'.encode(),
                   'skill/references/审核.md': b'# Review'}
        p.verify_links(payload)

    def test_examples_are_not_file_dependencies(self):
        p.verify_links({'skill/SKILL.md': b'```md\n[example](not-a-file)\n```\n`[sample](placeholder)`\n[external](<https://example.org/a_(b)>)'})

    def test_admin_section_is_removed_not_runtime_exported(self):
        raw = '# Vendor\n\n## 3. 管理员私有 CLI\n\nsecret-export-command\n\n## 4. 验证边界\n\nUnverified\n'.encode()
        result = p.document('verdantflare-video', 'references/higgsfield.md', raw).decode()
        self.assertNotIn('secret-export-command', result)
        self.assertIn('Unverified', result)
        with self.assertRaisesRegex(ValueError, 'review projection'):
            p.document('verdantflare-video', 'references/higgsfield.md', b'# Changed')


if __name__ == '__main__':
    unittest.main()
