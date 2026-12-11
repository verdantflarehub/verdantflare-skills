"""Integrity observations preserve edits and never repair missing registration."""
import json
import stat
import unittest

import test_offline_workbuddy as fixtures

op = fixtures.op


class VerificationTests(unittest.TestCase):
    setUp = fixtures.WorkBuddyOfflineTests.setUp
    write = fixtures.WorkBuddyOfflineTests.write
    process = fixtures.WorkBuddyOfflineTests.process
    run_action = fixtures.WorkBuddyOfflineTests.run_action
    engine = fixtures.WorkBuddyOfflineTests.engine
    assert_pending_refresh = fixtures.WorkBuddyOfflineTests.assert_pending_refresh

    def tree(self):
        return {p.relative_to(self.scope).as_posix():
                (op.tx.sha(p.read_bytes()), p.stat().st_mode, p.stat().st_mtime_ns)
                for p in self.scope.rglob('*') if p.is_file()}

    def verify(self):
        before = self.tree()
        result = self.run_action('verify')
        self.assertEqual(before, self.tree())
        self.assert_pending_refresh(result)
        self.assertFalse(result['repair_performed'])
        return result

    def test_install_update_and_foreign_edits_verify_without_writes(self):
        self.process(0)
        config = self.scope / 'workbuddy/mcp.json'
        config.write_bytes(b'{"foreign":{"headers":{"secret":"DO_NOT_EXPORT"}},' + config.read_bytes()[1:])
        config.chmod(0o640)
        user = self.scope / 'workbuddy/skills/user/SKILL.md'
        user.parent.mkdir();user.write_bytes(b'# USER BYTES\n')
        result = self.verify()
        self.assertEqual(result['status'], 'offline_resources_verified')
        self.assertEqual({v['status'] for v in result['checks'].values()}, {'verified'})
        self.assertNotIn('DO_NOT_EXPORT', json.dumps(result))
        self.sample.write_bytes(fixtures.sample_bytes(release='engineering.2', changed=True))
        self.value['sample_sha256'] = op.tx.sha(self.sample.read_bytes())
        self.process(0)
        self.assertEqual(self.verify()['status'], 'offline_resources_verified')
        self.assertEqual(user.read_bytes(), b'# USER BYTES\n')
        self.assertEqual(stat.S_IMODE(config.stat().st_mode), 0o640)

    def test_each_resource_drift_reported_and_preserved(self):
        self.process(0)
        cases = [('skills', self.scope / 'workbuddy/skills/verdantflare-project/SKILL.md', b'USER EDIT\n'),
                 ('config', self.scope / 'workbuddy/mcp.json', b'{"mcpServers":{"vf-studio":{"url":"https://changed.invalid"}}}'),
                 ('runtime', self.scope / 'runtime/versions' / self.tree_sha / 'tree/fixture.dat', b'CORRUPTED\n')]
        for kind, path, data in cases:
            original = path.read_bytes();path.write_bytes(data)
            with self.subTest(kind=kind):
                result = self.verify()
                self.assertEqual(result['status'], 'offline_resources_degraded')
                self.assertEqual(result['checks'][kind]['status'], 'conflict')
                self.assertEqual({v['status'] for k, v in result['checks'].items() if k != kind}, {'verified'})
                self.assertEqual(path.read_bytes(), data)
            path.write_bytes(original)

    def test_skill_missing_and_mode_change_fail_without_repair(self):
        self.process(0)
        path = self.scope / 'workbuddy/skills/verdantflare-project/SKILL.md'
        original = path.read_bytes();path.unlink()
        self.assertEqual(self.verify()['checks']['skills']['status'], 'conflict')
        self.assertFalse(path.exists())
        path.write_bytes(original);path.chmod(0o600)
        self.assertEqual(self.verify()['checks']['skills']['error'], 'LOCAL_MODE_CONFLICT')
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_missing_ledger_cannot_make_owned_files_appear_uninstalled(self):
        self.process(0)
        ledger = self.scope / 'state/.vf-workbuddy-skill-files/ledger.json'
        ledger.unlink()
        result = self.verify()
        self.assertEqual(result['status'], 'offline_resources_degraded')
        self.assertEqual(result['checks']['skills']['error'], 'OFFLINE_VERIFICATION_LEDGER_CHANGED')
        self.assertFalse(ledger.exists())

    def test_uninstall_and_aborted_first_install_are_absent(self):
        self.value['interrupt_after'] = 'config';self.process(73)
        with self.assertRaisesRegex(op.tx.Conflict, 'OFFLINE_VERIFICATION_RECOVERY_REQUIRED'):
            self.run_action('verify')
        self.run_action('recover')
        self.assertEqual(self.verify()['status'], 'offline_resources_absent')
        self.value['interrupt_after'] = None;self.process(0)
        self.run_action('uninstall', interrupt_after=None)
        self.assertEqual(self.verify()['status'], 'offline_resources_absent')

    def test_missing_registration_not_recreated(self):
        self.process(0)
        for name in ('state/.vf-workbuddy-skill-files/binding.json',
                     'state/.vf-workbuddy-skill-files/scope.lock', 'runtime/lifecycle/seal.json'):
            path = self.scope / name;saved = path.read_bytes();mode = stat.S_IMODE(path.stat().st_mode)
            path.unlink();before = self.tree()
            with self.subTest(name=name), self.assertRaises(op.tx.Conflict):
                self.run_action('verify')
            self.assertEqual(before, self.tree());self.assertFalse(path.exists())
            path.write_bytes(saved);path.chmod(mode)

    def test_runtime_lease_blocks_verification_and_keeps_state(self):
        self.process(0)
        engine = self.engine();manager = op.RuntimeLifecycle(engine.runtime_store, [engine])
        with manager.lease(self.tree_sha):
            before = self.tree()
            with self.assertRaisesRegex(op.tx.Conflict, 'RUNTIME_ACTIVITY_BUSY'):
                self.run_action('verify')
            self.assertEqual(before, self.tree())
        self.assertEqual(self.verify()['status'], 'offline_resources_verified')

    def test_generic_json_and_toml_use_same_observation_contract(self):
        for fmt in ('json', 'toml'):
            self.scope = self.root / ('generic-' + fmt)
            self.value.update(schema=op.SCHEMA, config_format=fmt, scope=str(self.scope))
            self.value.pop('host_profile', None)
            self.process(0)
            before = self.tree();result = self.run_action('verify')
            self.assertEqual(before, self.tree())
            self.assertEqual(result['status'], 'offline_resources_verified')
            self.assertNotIn('host_profile', result)

    def test_pending_children_and_compensation_never_appear_healthy(self):
        class Interrupted(BaseException):
            pass
        def stop(phase):
            if phase == 'staged':
                raise Interrupted()
        for kind in ('skills', 'config', 'runtime'):
            self.scope = self.root / ('child-' + kind)
            self.value['scope'] = str(self.scope)
            self.process(0)
            engine = self.engine();resource = getattr(engine, kind)
            active = engine._child_active(kind)
            compensation = resource._compensation(active)
            self.assertIsNone(compensation.state())
            compensation.save('requested')
            with self.subTest(kind=kind, case='compensation'):
                result = self.verify()
                self.assertEqual(result['status'], 'offline_resources_degraded')
                self.assertEqual(result['checks'][kind]['error'], 'OFFLINE_VERIFICATION_COMPENSATION_REQUIRED')
            compensation.path.unlink()
            if kind == 'config':
                observed = resource.observe()
                call = lambda: resource.apply(None, expected_revision=observed['ledger_revision'],
                                              expected_file=observed['file'], checkpoint=stop)
            else:
                call = lambda: resource.remove(resource.snapshot()[1], checkpoint=stop)
            with self.assertRaises(Interrupted):
                call()
            with self.subTest(kind=kind, case='pending'):
                result = self.verify()
                self.assertEqual(result['status'], 'offline_resources_degraded')
                self.assertEqual(result['checks'][kind]['error'], 'OFFLINE_VERIFICATION_CHILD_RECOVERY_REQUIRED')
                self.assertEqual(engine._active()['state'], 'cleaned')
                self.assertEqual(engine._child_active(kind)['state'], 'staged')


if __name__ == '__main__':
    unittest.main()
