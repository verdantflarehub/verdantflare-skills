"""Exercise the one-entry Hub path with actual role inputs, without network calls."""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'src/hub-skill-release'))
import version_build as v

SID = 'verdantflare-director-local'
RECIPE = 'src/hub-skill-release/recipes/public.json'
VERSION = '0.1.10'


class DirectorRelease(unittest.TestCase):
    def test_director_delivery(self):
        raw = v.build(ROOT, RECIPE, SID, VERSION, [], allow_dirty=True)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            sources = json.loads(archive.read('candidate/source-lock.json'))['files']
            data = archive.read('candidate/packages/' + SID + '.zip')
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            self.assertEqual([SID+'/SKILL.md'], [p for p in package.namelist() if p.endswith('/SKILL.md')])
            plan = json.loads(package.read(SID+'/offline-plan.json'))
            self.assertEqual([], plan['dependencies'])
            manifest = json.loads(package.read(SID+'/manifest.json'))
            self.assertEqual(28, len(manifest['roles']))
            self.assertGreaterEqual(manifest['examples'], 27)
            for name, entry in manifest['files'].items():
                self.assertEqual(sources[entry['source']]['sha256'], entry['source_sha256'])
                self.assertEqual(plan['files'][SID+'/'+name]['sha256'], entry['sha256'])
            self.assertIn('src/director-local/recipe.json', sources)
            self.assertIn('src/director-local/build.py', sources)
            self.assertIn('src/director-local/knowledge_coverage.py', sources)
            self.assertIn('src/desktop-skill-delivery/video_projection.py', sources)

    def test_wrong_version_rejected(self):
        with self.assertRaisesRegex(ValueError, 'director source version mismatch'):
            v.build(ROOT, RECIPE, SID, '0.0.0', [], allow_dirty=True)

    def test_final_zip_missing_knowledge_rejected(self):
        pack = v.common.zip_bytes
        name = SID + '/assets/roles/crew-movement/scene-examples.md'

        def lose_page(files):
            return pack({k: data for k, data in files.items() if k != name})

        with patch.object(v.common, 'zip_bytes', side_effect=lose_page):
            with self.assertRaisesRegex(ValueError, 'package inventory mismatch.*crew-movement/scene-examples'):
                v.build(ROOT, RECIPE, SID, VERSION, [], allow_dirty=True)
