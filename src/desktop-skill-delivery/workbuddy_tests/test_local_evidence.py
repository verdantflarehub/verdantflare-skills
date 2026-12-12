"""Real isolated installation bytes, not an asserted installer exit status."""
import copy
import json
import os
from pathlib import Path
import sys
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from workbuddy_tests import test_workbuddy_operation as fixtures
import install_transaction as tx
import host_workbuddy as workbuddy
from runtime_tools.runtime_lifecycle import RuntimeLifecycle

CONNECTION = '019b0000-0000-7000-8000-000000000001'
URL = 'https://studio.example.invalid/mcp/desktop/' + CONNECTION


@unittest.skipUnless(os.name == 'posix', 'Windows is a separate plan')
class LocalInstallationMaterialTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.WorkBuddyOperationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.engine = self.f.create(URL)
        self.f.manager = RuntimeLifecycle(self.f.engine.runtime_store, [self.f.engine])
        self.f.manager.initialize()
        self.f.key = next(iter(self.f.manager.scopes))

    def apply(self, version='1', **extra):
        e, f = self.f.engine, self.f
        observed = e.config.observe()
        f.manager.apply(f.key, 'skills.' + version,
            {'example/SKILL.md': ('fixture-' + version).encode()},
            workbuddy.desired_connection(URL, admitted_url=URL),
            expected_skill_revision=e.skills.snapshot()[1],
            expected_config_revision=observed['ledger_revision'], expected_config_file=observed['file'],
            runtime_digest=f.trees[version], expected_runtime_revision=e.runtime.snapshot()[1], **extra)
        f.settle()

    def binding(self):
        return {'observation_id': '019b0000-0000-7000-8000-000000000002',
                'connection_id': CONNECTION,
                'verification_id': '019b0000-0000-7000-8000-000000000003',
                'connection_revision': 1, 'authorization_epoch': 1,
                'device_id': 'fixture-device', 'host_product_id': 'workbuddy',
                'scope_id': 'workbuddy-b01-v1', 'environment_ref': 'fixture-dev',
                'release_id': 'skills.1', 'manifest_sha256': 'a' * 64,
                'config_sha256': tx.sha(self.f.engine.config.path.read_bytes())}

    def material(self, value=None):
        return self.f.manager.local_installation_material(self.f.key, self.binding() if value is None else value)

    def files(self):
        return {p.relative_to(self.f.root).as_posix(): (p.read_bytes(), p.stat().st_mode & 0o777)
                for p in self.f.root.rglob('*') if p.is_file()}

    def test_installed_bytes_closed_material_repeated_without_mutation(self):
        self.apply()
        before = self.files()
        value = self.binding()
        original = copy.deepcopy(value)
        raw = self.material(value)
        self.assertEqual(raw, self.material(value))
        self.assertEqual(value, original)
        self.assertEqual(self.files(), before)
        material = json.loads(raw)
        self.assertEqual(material, {'schema_version': 1, 'kind': 'installed', **value})
        self.assertEqual(len(material), 14)
        self.assertLess(len(raw), 64 * 1024)
        reports = set()
        for scope in ('workbuddy-b01-v1', 'workbuddy-b02-v1', 'workbuddy-b03-v1'):
            with self.subTest(scope=scope):
                bound = {**value, 'scope_id': scope}
                observed = self.material(bound)
                self.assertEqual(json.loads(observed), {'schema_version': 1, 'kind': 'installed', **bound})
                self.assertEqual(observed, self.material(bound))
                self.assertEqual(self.files(), before)
                reports.add(observed)
        self.assertEqual(len(reports), 3)
        for forbidden in (b'source', b'verdict', b'pass', b'foreign', b'theme', b'https:', b'fixture-1'):
            self.assertNotIn(forbidden, raw)

    def test_current_config_digest_includes_foreign_keys_without_exporting_them(self):
        self.apply()
        previous = self.binding()
        path = self.f.engine.config.path
        path.write_bytes(path.read_bytes().replace(b'dark', b'private-marker'))
        before = self.files()
        with self.assertRaisesRegex(tx.Conflict, 'LOCAL_MATERIAL_CONFIG_CHANGED'):
            self.material(previous)
        fresh = self.material()
        self.assertNotIn(b'private-marker', fresh)
        self.assertEqual(json.loads(fresh)['config_sha256'], tx.sha(path.read_bytes()))
        self.assertEqual(self.files(), before)

    def test_file_and_mode_tampering_never_report_installed(self):
        self.apply()
        skill = self.f.engine.skills.root / 'example/SKILL.md'
        original = skill.read_bytes()
        skill.write_bytes(b'tampered')
        with self.assertRaises(ValueError):
            self.material()
        skill.write_bytes(original)
        skill.chmod(0o600)
        with self.assertRaises(ValueError):
            self.material()

    def test_runtime_tree_and_owned_config_tampering_refused(self):
        self.apply()
        runtime_file = self.f.engine.runtime_store._folder(self.f.trees['1']) / 'tree/fixture.dat'
        original = runtime_file.read_bytes()
        runtime_file.write_bytes(b'tampered')
        with self.assertRaises(ValueError):
            self.material()
        runtime_file.write_bytes(original)
        path = self.f.engine.config.path
        path.write_bytes(path.read_bytes().replace(b'30000', b'30001'))
        with self.assertRaises(ValueError):
            self.material()

    def test_binding_fields_types_and_cross_connection_refused(self):
        self.apply()
        good = self.binding()
        for key, bad in [('source', 'host_verified'), ('kind', 'loaded'), ('schema_version', 1),
                         ('connection_revision', True), ('authorization_epoch', 0),
                         ('manifest_sha256', 'A' * 64), ('config_sha256', None),
                         ('release_id', 'other'), ('host_product_id', 'codex'),
                         ('scope_id', 'other'), ('scope_id', 'workbuddy-b04-v1'),
                         ('scope_id', 'workbuddy-b03-v2'), ('scope_id', 'workbuddy-b03-v1\n'),
                         ('scope_id', 'WORKBUDDY-B03-V1'), ('device_id', 'credential\n'),
                         ('observation_id', 'not-an-id'), ('environment_ref', '../other'),
                         ('connection_id', '019b0000-0000-7000-8000-000000000009')]:
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    self.material({**good, key: bad})
        for key in good:
            invalid = dict(good)
            del invalid[key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                self.material(invalid)

    def test_uninstalled_and_interrupted_transactions_are_not_repaired(self):
        with self.assertRaisesRegex(tx.Conflict, 'LOCAL_MATERIAL_COMMITTED_INSTALL_REQUIRED'):
            self.material()
        self.apply()
        with self.assertRaises(fixtures.Crash):
            self.apply('2', checkpoint=self.f.fail('config'))
        before = self.files()
        with self.assertRaisesRegex(tx.Conflict, 'LOCAL_MATERIAL_COMMITTED_INSTALL_REQUIRED'):
            self.material()
        self.assertEqual(before, self.files())

    def test_update_old_release_refused_and_uninstall_not_installed(self):
        self.apply()
        old = self.binding()
        self.apply('2')
        with self.assertRaisesRegex(tx.Conflict, 'LOCAL_MATERIAL_RELEASE_CHANGED'):
            self.material(old)
        fresh = self.binding()
        fresh['release_id'] = 'skills.2'
        self.assertEqual(json.loads(self.material(fresh))['release_id'], 'skills.2')
        e, f = self.f.engine, self.f
        observed = e.config.observe()
        f.manager.uninstall(f.key, expected_skill_revision=e.skills.snapshot()[1],
            expected_config_revision=observed['ledger_revision'], expected_config_file=observed['file'],
            expected_runtime_revision=e.runtime.snapshot()[1])
        f.settle()
        with self.assertRaisesRegex(tx.Conflict, 'LOCAL_MATERIAL_COMMITTED_INSTALL_REQUIRED'):
            self.material(fresh)

    def test_unknown_scope_and_active_lease_refused(self):
        self.apply()
        with self.assertRaisesRegex(tx.Conflict, 'UNKNOWN_LIFECYCLE_SCOPE'):
            self.f.manager.local_installation_material('unknown', self.binding())
        with self.f.manager.lease(self.f.trees['1']):
            with self.assertRaisesRegex(tx.Conflict, 'RUNTIME_ACTIVITY_BUSY'):
                self.material()

    def test_missing_registration_and_requested_compensation_not_repaired(self):
        self.apply()
        resource = self.f.engine.config
        active = self.f.engine._child_active('config')
        resource._compensation(active).save('requested')
        before = self.files()
        with self.assertRaisesRegex(tx.Conflict, 'LOCAL_MATERIAL_COMPENSATION_REQUIRED'):
            self.material()
        self.assertEqual(before, self.files())
        resource._compensation(active).save('completed')
        seal = self.f.manager.meta / 'seal.json'
        seal.unlink()
        with self.assertRaisesRegex(tx.Conflict, 'LIFECYCLE_SCOPE_CHANGED'):
            self.material()
        self.assertFalse(seal.exists())

    def test_generic_profile_cannot_generate_workbuddy_material(self):
        self.apply()
        from install_operation import InstallOperation
        generic = InstallOperation(*(self.f.root / n for n in ('state', 'skills', 'config')),
                                   'mcp.json', runtime_root=self.f.root / 'runtime')
        manager = RuntimeLifecycle(generic.runtime_store, [generic])
        with self.assertRaisesRegex(tx.Conflict, 'LOCAL_MATERIAL_WORKBUDDY_REQUIRED'):
            manager.local_installation_material(next(iter(manager.scopes)), self.binding())

    def test_null_and_nonprimitive_bindings_rejected_without_config_output(self):
        self.apply()
        class Alias(str):
            pass
        good = self.binding()
        for key, original in good.items():
            for value in (None, [], {}, Alias(original) if type(original) is str else True):
                with self.subTest(key=key, value_type=type(value).__name__):
                    with self.assertRaisesRegex(tx.Conflict, 'LOCAL_MATERIAL_BINDING_INVALID'):
                        self.material({**good, key: value})
