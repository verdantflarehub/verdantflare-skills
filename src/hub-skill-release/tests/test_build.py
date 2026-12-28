import importlib.util
import io
import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch
import zipfile

MODULE = Path(__file__).resolve().parents[1] / 'build.py'
REPOSITORY = MODULE.parents[2]
# Stand-in for the repository linter: fails a skill that carries a LINT_FAIL marker.
FAKE_LINTER = '''import pathlib, sys
assert sys.argv[1] == 'lint' and sys.argv[3:] == ['--style', 'numbered'], sys.argv
if (pathlib.Path(sys.argv[2]) / 'LINT_FAIL').exists():
    print('FAIL: 1 errors'); sys.exit(1)
print('PASS')
'''
sys.path.insert(0, str(MODULE.parent))
spec = importlib.util.spec_from_file_location('hub_skill_build', MODULE)
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


class ArchiveIdentityTests(unittest.TestCase):
    def test_archive_entry_limit(self):
        files = {f'input/{i}.md': b'x' for i in range(1024)}
        with zipfile.ZipFile(io.BytesIO(b.zip_bytes(files))) as archive:
            self.assertEqual(len(archive.infolist()), 1024)
        files['extra.md'] = b'x'
        with self.assertRaisesRegex(ValueError, 'archive entry'):
            b.zip_bytes(files)

    def test_release_zip_is_independent_of_host(self):
        class WindowsInfo(zipfile.ZipInfo):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.create_system = 0

        files = {'skill/example.txt': b'content'}
        expected = b.zip_bytes(files)
        with patch.object(zipfile, 'ZipInfo', WindowsInfo):
            self.assertEqual(b.zip_bytes(files), expected)
        with zipfile.ZipFile(io.BytesIO(expected)) as archive:
            self.assertEqual(archive.getinfo('skill/example.txt').create_system, 3)


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.recipe = {'skills': [{'id': 'verdantflare-artifact', 'requires': [],
                                   'files': ['SKILL.md', 'references/use.md']}]}
        sources = {
            'recipe.json': json.dumps(self.recipe),
            'skills/verdantflare-atomic-artifact/SKILL.md': '---\nname: verdantflare-atomic-artifact\n---\n# Artifact\n\n## 1. Scope\n',
            'skills/verdantflare-atomic-artifact/references/use.md': 'Reference\n',
            'src/hub-skill-release/build.py': MODULE.read_text(),
            b.LINTER: FAKE_LINTER,
            'src/hub-skill-release/source_names.json': MODULE.with_name('source_names.json').read_text(),
            'src/hub-skill-release/guides/Install.md': '# Install {{release_id}}\n\n{{skills}}\n',
            'src/hub-skill-release/guides/USER-SKILLS.md': '# Skills {{release_id}}\n\n{{skills}}\n',
        }
        for name, content in sources.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, newline="\n")

    def build(self, dirty=False, allow_dirty=False):
        with patch.object(b, 'git_state', return_value={'commit': 'c' * 40, 'dirty': dirty}):
            return b.build(self.root, 'recipe.json', '0.1.0-test.1', allow_dirty=allow_dirty)

    def test_deterministic_and_bound(self):
        data = self.build()
        self.assertEqual(data, self.build())
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            release_raw = archive.read('candidate/release-manifest.json')
            release = json.loads(release_raw)
            self.assertEqual(release['schema_version'], b.SCHEMA)
            self.assertEqual(len(release['packages']), 1)
            lock_raw = archive.read('candidate/source-lock.json')
            self.assertEqual(b.sha(lock_raw), release['source_lock_sha256'])
            self.assertFalse(json.loads(lock_raw)['source_repository']['dirty'])
            guides = json.loads(archive.read('guides/guide-manifest.json'))
            self.assertEqual(guides['candidate_manifest_sha256'], b.sha(release_raw))
            for name, expected in guides['files'].items():
                self.assertEqual(b.record(archive.read('guides/' + name)), expected)
            package = release['packages'][0]
            raw = archive.read('candidate/' + package['artifact']['path'])
            self.assertEqual(package['artifact']['sha256'], b.sha(raw))
            with zipfile.ZipFile(io.BytesIO(raw)) as inner:
                self.assertEqual(set(inner.namelist()), {'verdantflare-artifact/SKILL.md',
                                                        'verdantflare-artifact/references/use.md'})

    @patch.object(b, 'git_state', return_value={'commit': 'd' * 40, 'dirty': False})
    def test_replace_retained_skill_only(self, _git_state):
        original = self.build()
        archive_path = self.root / 'retained.zip'
        archive_path.write_bytes(original)
        sid = 'verdantflare-artifact'
        (self.root / 'skills' / b.public_projection.source_id(sid) / 'SKILL.md').write_text('# Updated Artifact\n\n## 1. Scope\n<!-- image-routing:start -->\nHonor explicit route.\n<!-- image-routing:end -->\n')
        (self.root / 'skills' / b.public_projection.source_id(sid) / 'references/use.md').write_text('Unrelated pending change\n')
        with patch.object(b, 'git_state', return_value={'commit': 'd' * 40, 'dirty': False}):
            kept = b.build(self.root, 'recipe.json', '0.1.1-test.1',
                           retained_archive=archive_path, retained_digest=b.sha(original))
            changed = b.build(self.root, 'recipe.json', '0.1.1-test.2',
                              retained_archive=archive_path, retained_digest=b.sha(original),
                              replace_skill_ids=[sid])
        def package(data):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                return archive.read('candidate/packages/' + sid + '.zip')
        self.assertEqual(package(original), package(kept))
        self.assertNotEqual(package(original), package(changed))
        with zipfile.ZipFile(io.BytesIO(changed)) as archive:
            lock = json.loads(archive.read('candidate/source-lock.json'))
            self.assertEqual(lock['retained_snapshot']['skill_ids'], [])
            self.assertEqual(lock['retained_snapshot']['entrypoint_patched_skill_ids'], [sid])
        with zipfile.ZipFile(io.BytesIO(package(changed))) as patched:
            self.assertEqual(patched.read(sid + '/references/use.md'), b'Reference\n')
            self.assertIn(b'Honor explicit route.', patched.read(sid + '/SKILL.md'))
            self.assertIn(b'# Artifact\n', patched.read(sid + '/SKILL.md'))
        for replacements in ([sid, sid], ['missing']):
            with self.subTest(replacements=replacements), self.assertRaises(ValueError):
                b.build(self.root, 'recipe.json', '0.1.1-test.3',
                        retained_archive=archive_path, retained_digest=b.sha(original),
                        replace_skill_ids=replacements)
        with self.assertRaises(ValueError):
            b.build(self.root, 'recipe.json', '0.1.1-test.3', replace_skill_ids=[sid])

    def test_dirty_never_becomes_clean(self):
        with self.assertRaisesRegex(ValueError, 'dirty'):
            self.build(dirty=True)
        raw = self.build(dirty=True, allow_dirty=True)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.assertTrue(json.loads(archive.read('candidate/source-lock.json'))['source_repository']['dirty'])

    @patch.object(b, 'git_state', return_value={'commit': 'd' * 40, 'dirty': False})
    def test_explicit_removal_preserves_other_verified_packages(self, _git_state):
        old_id = 'verdantflare-crew-skillupdate'
        new_id = 'verdantflare-meta-skillupdate'
        for sid in (old_id, new_id):
            path = self.root / 'skills' / b.public_projection.source_id(sid) / 'SKILL.md'
            path.parent.mkdir(parents=True)
            path.write_text(f'# {sid}\n')
        self.recipe['skills'].append({'id': old_id, 'requires': [], 'files': ['SKILL.md']})
        recipe_path = self.root / 'recipe.json'
        recipe_path.write_text(json.dumps(self.recipe))
        original = self.build()
        archive_path = self.root / 'retained.zip'
        archive_path.write_bytes(original)
        self.recipe['skills'][-1]['id'] = new_id
        recipe_path.write_text(json.dumps(self.recipe))
        # The selected recipe now includes a local edit to an unrelated skill source.
        (self.root / 'skills/verdantflare-atomic-artifact/references/use.md').write_text('Unreleased edit\n')
        candidate = b.build(self.root, 'recipe.json', '0.1.1-test.1',
                            retained_archive=archive_path, retained_digest=b.sha(original),
                            remove_skill_ids=[old_id])
        with zipfile.ZipFile(io.BytesIO(candidate)) as new, zipfile.ZipFile(io.BytesIO(original)) as old:
            release = json.loads(new.read('candidate/release-manifest.json'))
            self.assertEqual({item['id'] for item in release['packages']}, {'verdantflare-artifact', new_id})
            for path in ('candidate/packages/verdantflare-artifact.zip',
                         'candidate/manifests/verdantflare-artifact.json'):
                self.assertEqual(new.read(path), old.read(path))
            lock = json.loads(new.read('candidate/source-lock.json'))
            self.assertEqual(lock['retained_snapshot']['removed_skill_ids'], [old_id])
            self.assertEqual(lock['retained_snapshot']['skill_ids'], ['verdantflare-artifact'])
        for removals in ([], [new_id], [old_id, 'verdantflare-artifact'], [old_id, old_id]):
            with self.subTest(removals=removals), self.assertRaises(ValueError):
                b.build(self.root, 'recipe.json', '0.1.1-test.2', retained_archive=archive_path,
                        retained_digest=b.sha(original), remove_skill_ids=removals)
        with self.assertRaisesRegex(ValueError, 'require a retained snapshot'):
            b.build(self.root, 'recipe.json', '0.1.1-test.2', remove_skill_ids=[old_id])

    def test_recipe_rejections(self):
        for mutate in (
            lambda r: r['skills'].clear(),
            lambda r: r['skills'].append(r['skills'][0].copy()),
            lambda r: r['skills'][0].update(id='../bad'),
            lambda r: r['skills'][0].update(files=['../SKILL.md', 'SKILL.md']),
            lambda r: r['skills'][0].update(files=['SKILL.md', '.env']),
            lambda r: r['skills'][0].update(files=['references/use.md']),
            lambda r: r['skills'][0].update(requires=['missing-skill']),
            lambda r: r['skills'][0].update(requires=['verdantflare-artifact']),
            lambda r: r['skills'][0].update(requires=['missing-skill', 'missing-skill']),
        ):
            recipe = json.loads(json.dumps(self.recipe))
            mutate(recipe)
            with self.subTest(recipe=recipe), self.assertRaises(ValueError):
                b.validate_recipe(recipe)

    def test_dependency_closure(self):
        recipe = json.loads(json.dumps(self.recipe))
        recipe['skills'].append({'id': 'verdantflare-project', 'requires': ['verdantflare-artifact'], 'files': ['SKILL.md']})
        self.assertEqual(len(b.validate_recipe(recipe)), 2)
        recipe['skills'][0]['requires'] = ['verdantflare-project']
        with self.assertRaisesRegex(ValueError, 'cycle'):
            b.validate_recipe(recipe)

    def test_source_symlink(self):
        original = self.root / 'skills/verdantflare-atomic-artifact/SKILL.md'
        original.unlink()
        original.symlink_to(self.root / 'recipe.json')
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.build()

    def test_invalid_release(self):
        with self.assertRaisesRegex(ValueError, 'release id'):
            b.build(self.root, 'recipe.json', '../bad')

    def test_archive_limits(self):
        with patch.object(b, 'MAX_ENTRIES', 1), self.assertRaisesRegex(ValueError, 'limit'):
            b.zip_bytes({'a.md': b'a', 'b.md': b'b'})
        with patch.object(b, 'MAX_EXPANDED', 1), self.assertRaisesRegex(ValueError, 'limit'):
            b.zip_bytes({'a.md': b'ab'})

    def test_missing_or_empty_skill(self):
        leaf = self.root / 'skills/verdantflare-atomic-artifact/SKILL.md'
        leaf.write_text(' \n')
        with self.assertRaisesRegex(ValueError, 'empty SKILL'):
            self.build()

    def test_source_changes_are_not_hidden(self):
        with patch.object(b, 'git_state', side_effect=[{'commit': 'c'*40, 'dirty': False},
                                                     {'commit': 'd'*40, 'dirty': False}]), \
                self.assertRaisesRegex(ValueError, 'source changed'):
            b.build(self.root, 'recipe.json', '0.1.0')

    def test_utf8_names_do_not_relax_traversal_rejection(self):
        b.safe_path('references/歌词-R&B-审核规范.md')
        b.safe_path('references/编曲-City Pop-审核规范.md')
        for name in ('../private', 'references/../private', '/absolute', 'ref\\private',
                     'references/.. /private', 'references/a\nsecret', 'references/／private'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                b.safe_path(name)

    def test_lint_failure_blocks_release(self):
        (self.root / 'skills/verdantflare-atomic-artifact/LINT_FAIL').write_text('')
        with self.assertRaisesRegex(ValueError, r'skill lint failed:\nverdantflare-artifact:\nFAIL'):
            self.build()

    def test_linter_is_source_locked(self):
        with zipfile.ZipFile(io.BytesIO(self.build())) as archive:
            lock = json.loads(archive.read('candidate/source-lock.json'))
        self.assertEqual(lock['files'][b.LINTER], b.record(FAKE_LINTER.encode()))

    def test_missing_linter_blocks_release(self):
        (self.root / b.LINTER).unlink()
        with self.assertRaises((ValueError, FileNotFoundError)):
            self.build()


class RepositoryLintTests(unittest.TestCase):
    """Every skill the shipped recipes select must already pass the real repository lint."""

    def test_recipe_skills_pass_repository_lint(self):
        try:
            import markdown_it, yaml  # noqa: F401  (the linter's own dependencies)
        except ImportError:
            self.skipTest('linter dependencies not installed')
        for recipe in sorted((MODULE.parent / 'recipes').glob('*.json')):
            skills = b.validate_recipe(json.loads(recipe.read_text()))
            with self.subTest(recipe=recipe.name):
                b.lint_skills(REPOSITORY, skills)


if __name__ == '__main__':
    unittest.main()
