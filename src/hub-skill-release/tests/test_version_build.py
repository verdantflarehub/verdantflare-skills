import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import zipfile

import test_build
import version_build as v


class VersionBuildTests(unittest.TestCase):
    def setUp(self):
        test_build.BuildTests.setUp(self)
        self.root = self.root.resolve()
        actual = test_build.MODULE.parent
        for name in ['version_build.py', 'public_projection.py', 'guides/v4/Install.md', 'guides/v4/USER-SKILLS.md']:
            target = self.root / 'src/hub-skill-release' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((actual / name).read_bytes())

    def build(self, sid='verdantflare-artifact', version='1.0.0', locks=None, **kwargs):
        with patch.object(v.common, 'git_state', return_value={'commit': 'c' * 40, 'dirty': False}):
            return v.build(self.root, 'recipe.json', sid, version, locks or [], **kwargs)

    def test_deterministic_single_target_and_independent_version(self):
        raw = self.build(version='1.2.3-rc.1+Build.4')
        self.assertEqual(raw, self.build(version='1.2.3-rc.1+Build.4'))
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            manifest = json.loads(z.read('candidate/release-manifest.json'))
            self.assertEqual(manifest['schema_version'], v.SCHEMA)
            self.assertEqual(manifest['release_id'], v.release_id('verdantflare-artifact', '1.2.3-rc.1+Build.4'))
            self.assertEqual(len(manifest['packages']), 1)
            self.assertEqual(manifest['packages'][0]['version'], '1.2.3-rc.1+Build.4')
            self.assertEqual(manifest['packages'][0]['dependency_locks'], [])
            self.assertIn(b'1.2.3-rc.1+Build.4', z.read('guides/Install.md'))
            self.assertNotIn(b'{{', z.read('guides/USER-SKILLS.md'))
            source = json.loads(z.read('candidate/source-lock.json'))
            self.assertEqual(source['schema_version'], v.SCHEMA)
            self.assertIn('src/hub-skill-release/version_build.py', source['files'])
        self.assertNotEqual(v.release_id('skill-one', '1.0.0'), v.release_id('skill-two', '1.0.0'))
        self.assertEqual(len(v.release_id('x' * 63, '1.0.0')), 64)

    def test_source_count_includes_build_tools_and_guides(self):
        with zipfile.ZipFile(io.BytesIO(self.build())) as archive:
            count = len(json.loads(archive.read('candidate/source-lock.json'))['files'])
        with patch.object(v.common, 'MAX_ENTRIES', count):
            self.build()
        with patch.object(v.common, 'MAX_ENTRIES', count - 1):
            with self.assertRaisesRegex(ValueError, 'source file count'):
                self.build()

    def test_only_target_linted_and_packaged(self):
        self.recipe['skills'].append({'id': 'unrelated-broken', 'requires': ['missing'], 'files': ['SKILL.md']})
        (self.root / 'recipe.json').write_text(json.dumps(self.recipe))
        raw = self.build()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual([p['id'] for p in json.loads(z.read('candidate/release-manifest.json'))['packages']], ['verdantflare-artifact'])

    def test_semver_and_json_identity_guards(self):
        for version in ['', '1.0', 'v1.0.0', '01.0.0', '1.0.0-01', '1.0.0+a..b', '1.0.0\n', '1.0.0-你好']:
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.build(version=version)
        for good in ['0.0.0', '1.2.3+001', '1.2.3-rc.0', '1.2.3-a-b']:
            self.assertTrue(v.valid_version(good))
        with self.assertRaises(ValueError):
            v.strict_json('{"x":{"version":"1","version":"2"}}')

    def test_dependency_identity_exact_and_legacy_payload_immutable(self):
        with patch.object(v.common, 'git_state', return_value={'commit': 'c' * 40, 'dirty': False}):
            legacy = v.common.build(self.root, 'recipe.json', 'old-batch.1')
        with zipfile.ZipFile(io.BytesIO(legacy)) as z:
            child = json.loads(z.read('candidate/release-manifest.json'))['packages'][0]
        dependencies = self.root / 'deps'
        dependencies.mkdir()
        (dependencies / 'vf-hub-skill-input-old-batch.1.zip').write_bytes(legacy)
        self.recipe['skills'].append({'id': 'vf-test', 'requires': ['verdantflare-artifact'], 'files': ['SKILL.md']})
        (self.root / 'recipe.json').write_text(json.dumps(self.recipe))
        source = self.root / 'skills/vf-test/SKILL.md'
        source.parent.mkdir()
        source.write_text('# Target\n[dependency](../verdantflare-artifact/references/use.md)\n')
        ref = {'skill_id': 'verdantflare-artifact', 'legacy_release_id': 'old-batch.1', 'sha256': child['artifact']['sha256']}
        before = self.build('vf-test', locks=[ref], dependency_directory=dependencies)
        # Changing the dependency worktree cannot change this target or its locked dependency.
        (self.root / 'skills/verdantflare-atomic-artifact/references/use.md').write_text('unpublished change')
        self.assertEqual(before, self.build('vf-test', locks=[ref], dependency_directory=dependencies))
        with zipfile.ZipFile(io.BytesIO(before)) as z:
            self.assertNotIn('candidate/packages/verdantflare-artifact.zip', z.namelist())
            self.assertIn(b'legacy:old-batch.1', z.read('guides/Install.md'))
        for bad in [[], [ref, ref], [{**ref, 'package_version': '1.0.0'}], [{**ref, 'sha256': 'f' * 64}]]:
            with self.subTest(locks=bad), self.assertRaises(ValueError):
                self.build('vf-test', locks=bad, dependency_directory=dependencies)

    def test_fixed_v4_dependency_and_no_implicit_latest(self):
        child_bytes = self.build(version='1.0.0')
        with zipfile.ZipFile(io.BytesIO(child_bytes)) as z:
            child = json.loads(z.read('candidate/release-manifest.json'))['packages'][0]
        dependencies = self.root / 'deps'
        dependencies.mkdir()
        (dependencies / ('vf-hub-skill-input-' + v.release_id('verdantflare-artifact', '1.0.0') + '.zip')).write_bytes(child_bytes)
        self.recipe['skills'].append({'id': 'vf-test', 'requires': ['verdantflare-artifact'], 'files': ['SKILL.md']})
        (self.root / 'recipe.json').write_text(json.dumps(self.recipe))
        target = self.root / 'skills/vf-test/SKILL.md'
        target.parent.mkdir()
        target.write_text('# Target\n')
        locked = {'skill_id': 'verdantflare-artifact', 'package_version': '1.0.0', 'sha256': child['artifact']['sha256']}
        raw = self.build('vf-test', locks=[locked], dependency_directory=dependencies)
        with zipfile.ZipFile(io.BytesIO(raw)) as outer:
            package = outer.read('candidate/packages/vf-test.zip')
            self.assertIn(v.common.sha(package).encode(), outer.read('guides/Install.md'))
            with zipfile.ZipFile(io.BytesIO(package)) as inner:
                plan = json.loads(inner.read('vf-test/offline-plan.json'))
                self.assertEqual(plan['dependencies'], [locked])
                self.assertEqual(plan['files'], {'vf-test/SKILL.md': v.common.record(target.read_bytes())})
                self.assertIn(locked['sha256'].encode(), inner.read('vf-test/Install.md'))
        with self.assertRaises(ValueError):
            self.build('vf-test', locks=[{**locked, 'package_version': '2.0.0'}], dependency_directory=dependencies)

    def test_dependency_fetch_requires_exact_release_workflow(self):
        ref = {'skill_id': 'vf-child', 'package_version': '1.0.0', 'sha256': 'a' * 64}
        with patch.dict('os.environ', {}, clear=True), self.assertRaisesRegex(ValueError, 'trusted release workflow'):
            v.fixed_dependency_payloads([ref], self.root / 'deps', fetch=True)


if __name__ == '__main__':
    unittest.main()
