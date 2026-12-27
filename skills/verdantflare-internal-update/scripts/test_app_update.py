import ast
import contextlib
import inspect
import io
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app_update as A  # noqa: E402


DIGEST = 'sha256:' + '1' * 64


def command_view(card):
    bound = dict(card, helm={'manifestDigest': DIGEST})
    if card.get('installedVersion'):
        bound['installation'] = {'installationId': 'install-1', 'revision': 3}
    return {'scope': {'stationId': 'station-1', 'organizationId': 'org-1'}, 'items': [bound]}


def prepared(body, app, version):
    installing = body['actionId'] == 'install'
    return {'schemaVersion': 1,
            'command': {'request_id': body['requestId'], 'idempotency_key': body['idempotencyKey'],
                        'organization_id': 'org-1', 'station_id': 'station-1', 'app_id': app,
                        'app_version': version, 'action': 'install' if installing else 'upgrade'},
            'expected': {'appVersion': version, 'releaseDigest': DIGEST,
                         'installationId': None if installing else 'install-1',
                         'installationRevision': None if installing else 3}}


def responses(app, version, *results):
    rest = iter(results)
    def respond(method, path, body=None):
        if path.endswith('/prepare'):
            return 200, prepared(body, app, version)
        return next(rest)
    return respond


class AppUpdateTests(unittest.TestCase):
    def test_navigation_continuity(self):
        studio = mock.Mock()
        scope = dict(userId='member', stationId='station', organizationId='org')
        child = dict(entryId='storage', title='存储管理', route='/storage')
        entry = dict(appId='resources', entryId='main', title='资源管理', route='/', pinned=True, children=[child])
        studio.request.return_value = 200, dict(mode='preinstalled', projection=dict(scope=scope, entries=[entry]))
        def snapshot():
            return dict(category='system', navigationBaseline=A.navigation_baseline(studio))
        before = snapshot()
        entry['children'].append(dict(entryId='tasks', title='任务', route='/tasks'))
        self.assertTrue(A.compare(before, snapshot())['navigation_preserved'])
        child['route'] = '/wrong'
        self.assertFalse(A.compare(before, snapshot())['navigation_preserved'])
        entry['children'].clear()
        self.assertIsNone(A.compare(before, snapshot())['navigation_differences']['resources/main/storage']['after'])
        scope['userId'] = 'other'
        self.assertEqual(A.compare(before, snapshot())['navigation_evidence'], 'scope_or_mode_changed')
        self.assertIsNone(A.compare({'category': 'system'}, before)['navigation_preserved'])

    def test_specialist_uses_discovered_scope_and_surfaces_write_errors(self):
        candidate = {'expectedRevision': 7}
        args = ({}, 'app-a', 'app.release', candidate, 'request-a')
        with mock.patch.object(A, 'hub') as hub, contextlib.redirect_stdout(io.StringIO()):
            client = hub.return_value
            properties = {}
            client.call.return_value = {'result': {'tools': [
                {'name': 'app_publish.get'},
                {'name': 'update_specialist.run', 'inputSchema': {'properties': properties}},
            ]}}
            client.tool.return_value = ({'stage': 'verified'}, False)
            A.run_specialist(*args, True)
            self.assertNotIn('scope', client.tool.call_args.args[1])
            properties['scope'] = {'enum': ['app_publish', 'model_publish']}
            A.run_specialist(*args, True)
            self.assertEqual(client.tool.call_args.args[1]['scope'], 'app_publish')
            client.tool.reset_mock()
            A.run_specialist(*args, False)
            client.tool.assert_not_called()
            properties['scope']['enum'] = ['model_publish']
            with self.assertRaisesRegex(RuntimeError, 'app_publish'):
                A.run_specialist(*args, True)
            client.tool.assert_not_called()
            properties['scope']['enum'] = ['app_publish', 'model_publish']
            client.tool.return_value = ({'code': 'revision_changed'}, True)
            with self.assertRaisesRegex(RuntimeError, 'revision_changed'):
                A.run_specialist(*args, True)

    def test_pure_python_zero_kubectl_and_subprocess(self):
        source = inspect.getsource(A)
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        self.assertNotIn('subprocess', imported)
        self.assertNotIn('shlex', imported)
        self.assertFalse(hasattr(A, 'kubectl'))
        self.assertFalse(hasattr(A, 'kubectl_raw'))
        self.assertFalse(hasattr(A, 'etcd_read_kvs'))

    def test_legacy_snapshot_flags_rejected_nonzero(self):
        for flag in (
            '--kubectl-arg=--context=dev',
            '--namespace=verdantflare-app',
            '--workload=chatgpt-channel',
            '--category=channel',
            '--etcd-namespace=verdantflare-station',
            '--etcd-workload=etcd-persistent',
        ):
            with self.assertRaises(SystemExit) as ctx:
                A.main(['snapshot', 'chatgpt', '--out', 'x.json', flag])
            self.assertIn('已切换为受控 Studio 只读快照接口', str(ctx.exception))

    def test_env_file_and_studio_origin(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, '.env')
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write('# c\nSTUDIO_MCP_URL="https://studio.example/api/mcp"\nX=1\n')
            env = A.load_env_file(path)
        self.assertEqual(A.studio_origin(env), 'https://studio.example')
        self.assertEqual(A.studio_origin({'STUDIO_URL': 'https://s.example/'}), 'https://s.example')
        with self.assertRaises(SystemExit):
            A.setting({}, 'MISSING')

    def test_rpc_body_plain_and_sse(self):
        msg = {'jsonrpc': '2.0', 'id': 1, 'result': {'content': [{'type': 'text', 'text': '{"a": 1}'}]}}
        self.assertEqual(A.parse_rpc_body(json.dumps(msg)), msg)
        self.assertEqual(A.parse_rpc_body('event: message\ndata: ' + json.dumps(msg) + '\n\n'), msg)
        self.assertEqual(A.tool_payload(msg), ({'a': 1}, False))
        with self.assertRaises(RuntimeError):
            A.tool_payload({'error': {'code': -1}})

    def test_candidates(self):
        args = SimpleNamespace(version='0.1.18', chart_version='0.1.6', manifest_digest='sha256:' + 'a' * 64,
                               package_digest='sha256:' + 'b' * 64, notes='n', source_revision='c' * 40,
                               publisher='VerdantFlare', source_url=None, oci_base='oci://registry.example/charts/')
        cand = A.register_candidate(7, 'grok', args)
        self.assertEqual(cand['expectedRevision'], 7)
        self.assertEqual(cand['version']['chart']['ociRef'], 'oci://registry.example/charts/grok')
        self.assertTrue(cand['version']['sourceUrl'].endswith('c' * 40))
        registered = {'version': '0.1.18', 'chart': {'manifestDigest': 'm', 'packageDigest': 'p'}}
        self.assertEqual(A.release_candidate(8, registered),
                         {'expectedRevision': 8, 'version': '0.1.18', 'manifestDigest': 'm', 'packageDigest': 'p'})
        self.assertIsNone(A.find_version({'versions': [{'version': '0.1.17'}]}, '0.1.18'))

    def test_snapshot_error_code_parsing(self):
        self.assertIn('SNAPSHOT_UNSUPPORTED', A.format_snapshot_error('chatgpt', 501, 'SNAPSHOT_UNSUPPORTED'))
        self.assertIn('APP_NOT_INSTALLED', A.format_snapshot_error('chatgpt', 404, 'APP_NOT_INSTALLED'))
        self.assertIn('FORBIDDEN', A.format_snapshot_error('chatgpt', 403, 'FORBIDDEN'))
        self.assertIn('SNAPSHOT_BINDING_MISMATCH', A.format_snapshot_error('chatgpt', 409, 'SNAPSHOT_BINDING_MISMATCH'))

    def test_card_selection_and_prepare(self):
        card = {'appId': 'grok', 'cardKey': 'installation:x', 'bindingRevision': 'sha256:' + 'c' * 64,
                'installedVersion': '0.1.16', 'candidateVersion': '0.1.18', 'service': {'state': 'ready'},
                'actions': [{'id': 'upgrade', 'enabled': True, 'reasonCode': None}], 'operation': {'status': 'succeeded'}}
        view = {'items': [card, {'appId': 'fal'}]}
        self.assertIs(A.pick_card(view, 'grok'), card)
        with self.assertRaises(RuntimeError):
            A.pick_card({'items': [card, card]}, 'grok')
        summary = A.card_summary(card)
        self.assertEqual((summary['installed'], summary['candidate'], summary['upgrade_action'], summary['upgrade_blocker']),
                         ('0.1.16', '0.1.18', 'enabled', None))
        self.assertEqual(A.upgrade_blocker(card | {'candidateVersion': '0.1.16'}), 'NO_NEWER_CANDIDATE')
        self.assertEqual(A.upgrade_blocker(card | {'operation': {'status': 'running'}}), 'OPERATION_IN_PROGRESS')
        self.assertEqual(A.upgrade_blocker(card | {'actions': []}), 'UPGRADE_ACTION_ABSENT')
        self.assertEqual(A.upgrade_blocker(card | {'actions': [{'id': 'upgrade', 'enabled': False, 'reasonCode': 'X'}]}),
                         'UPGRADE_ACTION_DISABLED:X')
        body = A.prepare_body(card, 'rid-1')
        self.assertEqual((body['actionId'], body['expectedBindingRevision'], body['idempotencyKey']),
                         ('upgrade', card['bindingRevision'], 'upgrade-rid-1'))

    def test_force_blocker_and_prepare(self):
        base = {'cardKey': 'installation:x', 'bindingRevision': 'sha256:' + 'd' * 64, 'operation': {'status': 'failed'},
                'actions': [{'id': 'upgrade', 'enabled': True}]}
        self.assertEqual(A.force_blocker(base), 'FORCE_ACTION_ABSENT')
        forced = base | {'actions': base['actions'] + [{'id': 'force_upgrade', 'enabled': True}]}
        self.assertIsNone(A.force_blocker(forced))
        self.assertEqual(A.card_summary(forced)['force_action'], 'enabled')
        self.assertEqual(A.force_blocker(forced | {'operation': {'status': 'running'}}), 'OPERATION_IN_PROGRESS')
        self.assertEqual(A.force_blocker(base | {'actions': [{'id': 'force_upgrade', 'enabled': False, 'reasonCode': 'R'}]}),
                         'FORCE_ACTION_DISABLED:R')
        body = A.prepare_body(forced, 'rid', force=True)
        self.assertEqual((body['actionId'], body['idempotencyKey']), ('force_upgrade', 'force-upgrade-rid'))

    def test_pin_release_before_any_install_or_upgrade_submission(self):
        for action in ('install', 'upgrade'):
            card = {'appId': 'image-mcp', 'cardKey': 'image', 'bindingRevision': DIGEST,
                    'installedVersion': '0.2.130' if action == 'upgrade' else None,
                    'candidateVersion': '0.2.131', 'actions': [{'id': action, 'enabled': True}]}
            for section, key, value in (
                    ('command', 'app_version', '0.2.132'), ('command', 'station_id', 'other'),
                    ('command', 'organization_id', 'other'), ('command', 'app_id', 'other'),
                    ('command', 'request_id', 'stale'), ('expected', 'appVersion', '0.2.132'),
                    ('expected', 'releaseDigest', 'sha256:' + '2' * 64), ('expected', 'installationId', 'y'),
                    ('expected', 'installationRevision', 7), ('expected', 'releaseDigest', None),
                    ('expected', 'forceBasisOperationId', 'unrequested'), ('expected', 'forceBasisOperationId', ''),
                    ('command', 'idempotency_key', 'wrong'), ('command', 'action', 'delete'),
                    ('input', 'target_version', None), ('input', 'target_version', '0.2.132'),
                    ('input', 'manifest_digest', 'sha256:' + '3' * 64), ('ok', '', None)):
                with self.subTest(action=action, section=section, key=key), tempfile.TemporaryDirectory() as work, \
                        mock.patch.object(A, 'Studio') as client:
                    studio = client.return_value
                    studio.view.return_value = command_view(card)
                    pins = {'target_version': '0.2.131', 'manifest_digest': DIGEST}
                    if section == 'input':
                        pins[key] = value
                    sent = []
                    def respond(method, path, payload=None):
                        if path.endswith('/prepare'):
                            core = prepared(payload, 'image-mcp', '0.2.131')
                            if section != 'ok':
                                core[section][key] = value
                            return 200, core
                        if path.endswith('/commands'):
                            sent.append(payload)
                            return 202, {'operation_id': 'op-1'}
                        return 200, {'status': 'succeeded'}
                    studio.request.side_effect = respond
                    call = A.studio_install if action == 'install' else A.studio_upgrade
                    with contextlib.redirect_stdout(io.StringIO()):
                        rc = call({}, 'image-mcp', work, True, 10, **pins)
                    self.assertEqual(rc, 0 if section == 'ok' else 1)
                    self.assertEqual(len(sent), 1 if section == 'ok' else 0)

    def test_force_upgrade_requires_same_basis_and_candidate_digest(self):
        st = mock.Mock()
        view = command_view({'appId': 'image-mcp', 'installedVersion': '0.2.130',
                             'candidateVersion': '0.2.131', 'cardKey': 'card', 'bindingRevision': DIGEST,
                             'upgradeBlocked': {'appVersion': '0.2.131', 'forceBasisOperationId': 'op-a'}})
        card = view['items'][0]
        body = A.prepare_body(card, 'req', force=True)
        cmd = prepared(body, 'image-mcp', '0.2.131')
        st.request.return_value = 200, cmd
        for basis in (None, 'op-b', 'op-a'):
            with self.subTest(basis=basis), contextlib.redirect_stdout(io.StringIO()):
                cmd['expected']['forceBasisOperationId'] = basis
                result = A.checked_prepare(st, view, card, body, '0.2.131', DIGEST)
                self.assertEqual(result is not None, basis == 'op-a')
        card.pop('helm')
        st.reset_mock()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(A.checked_prepare(st, view, card, body, '0.2.131', DIGEST))
        st.request.assert_not_called()

    def test_wait_candidate_seconds_all_branches(self):
        env = {'STUDIO_URL': 'https://studio.example', 'STUDIO_USERNAME': 'u', 'STUDIO_PASSWORD': 'p'}
        no_cand = {'appId': 'chatgpt', 'cardKey': 'installation:x', 'bindingRevision': 'sha256:' + 'a' * 64,
                   'installedVersion': '0.1.23', 'candidateVersion': '0.1.23', 'service': {'state': 'ready'},
                   'actions': [], 'operation': {'status': 'succeeded'}}
        ready_cand = no_cand | {'candidateVersion': '0.1.24', 'actions': [{'id': 'upgrade', 'enabled': True}]}
        busy_cand = no_cand | {'operation': {'status': 'running'}}

        # 1. Default 0: immediate fail, 0 submits, 0 sleeps
        with tempfile.TemporaryDirectory() as d, mock.patch.object(A, 'Studio') as studio_cls, mock.patch.object(A.time, 'sleep') as sleep_mock:
            st = studio_cls.return_value
            st.view.return_value = {'items': [no_cand]}
            rc = A.studio_upgrade(env, 'chatgpt', d, apply=True, poll_seconds=30, wait_candidate_seconds=0)
            self.assertEqual(rc, 1)
            st.request.assert_not_called()
            sleep_mock.assert_not_called()

        # 2. Candidate appears during wait -> single submit
        with tempfile.TemporaryDirectory() as d, mock.patch.object(A, 'Studio') as studio_cls, mock.patch.object(A.time, 'sleep'):
            st = studio_cls.return_value
            st.view.side_effect = [{'items': [no_cand]}, command_view(ready_cand)]
            st.request.side_effect = responses('chatgpt', '0.1.24',
                (202, {'operation_id': 'op-1'}),
                (200, {'status': 'succeeded', 'phase': 'done'}),
            )
            rc = A.studio_upgrade(env, 'chatgpt', d, apply=True, poll_seconds=30, wait_candidate_seconds=15, target_version='0.1.24')
            self.assertEqual(rc, 0)
            submit_calls = [c for c in st.request.call_args_list if c.args[:2] == ('POST', '/studio/appcenter/v1/commands')]
            self.assertEqual(len(submit_calls), 1)

        # 3. Timeout waiting for candidate -> 0 submits, returns 1
        with tempfile.TemporaryDirectory() as d, mock.patch.object(A, 'Studio') as studio_cls, \
             mock.patch.object(A.time, 'sleep'), mock.patch.object(A.time, 'monotonic', side_effect=[0.0, 0.0, 11.0]):
            st = studio_cls.return_value
            st.view.return_value = {'items': [no_cand]}
            rc = A.studio_upgrade(env, 'chatgpt', d, apply=True, poll_seconds=30, wait_candidate_seconds=10)
            self.assertEqual(rc, 1)
            st.request.assert_not_called()

        # 4. Other blocker (OPERATION_IN_PROGRESS) -> fail fast, 0 sleeps, 0 submits
        with tempfile.TemporaryDirectory() as d, mock.patch.object(A, 'Studio') as studio_cls, mock.patch.object(A.time, 'sleep') as sleep_mock:
            st = studio_cls.return_value
            st.view.return_value = {'items': [busy_cand]}
            rc = A.studio_upgrade(env, 'chatgpt', d, apply=True, poll_seconds=30, wait_candidate_seconds=30)
            self.assertEqual(rc, 1)
            st.request.assert_not_called()
            sleep_mock.assert_not_called()

        # 5. Dry-run (apply=False) after candidate appears -> 0 submits, returns 0
        with tempfile.TemporaryDirectory() as d, mock.patch.object(A, 'Studio') as studio_cls, mock.patch.object(A.time, 'sleep'):
            st = studio_cls.return_value
            st.view.side_effect = [{'items': [no_cand]}, command_view(ready_cand)]
            rc = A.studio_upgrade(env, 'chatgpt', d, apply=False, poll_seconds=30, wait_candidate_seconds=15)
            self.assertEqual(rc, 0)
            st.request.assert_not_called()

        # 6. Existing state file -> resumes without calling view or submitting
        with tempfile.TemporaryDirectory() as d, mock.patch.object(A, 'Studio') as studio_cls, mock.patch.object(A.time, 'sleep'):
            with open(os.path.join(d, 'chatgpt.operation.json'), 'w', encoding='utf-8') as handle:
                json.dump({'operationId': 'op-existing', 'from': '0.1.23', 'to': '0.1.24'}, handle)
            st = studio_cls.return_value
            st.request.return_value = (200, {'status': 'succeeded', 'phase': 'done'})
            rc = A.studio_upgrade(env, 'chatgpt', d, apply=True, poll_seconds=30, wait_candidate_seconds=30)
            self.assertEqual(rc, 0)
            st.view.assert_not_called()

    def test_channel_history_requires_comparable_counts(self):
        base = {'app': 'apimart', 'category': 'channel', 'installationId': 'inst-1',
                'activity': {'scope': 'installation', 'submitted_count': 600}}
        def check(before, after, expected, counts):
            result = A.compare(before, after)
            self.assertIs(result['history_kept'], expected)
            self.assertEqual(result['submitted_counts'], counts)

        for n, expected in [(606, False), (600, True), (0, True)]:
            check(dict(base, activity={'submitted_count': n}), base, expected, [n, 600])
        for value in (None, -1, True, '600', 600.0):
            invalid = dict(base, activity={'submitted_count': value})
            check(invalid, base, False, [None, 600])
            check(base, invalid, False, [600, None])
        check(dict(base, activity={}), base, False, [None, 600])
        for key in ('app', 'installationId'):
            check(dict(base, **{key: 'other'}), base, False, [600, 600])
        check(dict(base, activity={'scope': 'account', 'submitted_count': 600}), base, False, [600, 600])
        for status in ('skipped', 'not_applicable'):
            skipped = dict(base, activity={'status': status})
            check(skipped, base, None, [None, 600])
            check(base, skipped, None, [600, None])
        error = dict(base, activity={'status': 'probe_unavailable', 'submitted_count': 600})
        check(error, base, False, [600, 600])
        check(skipped, error, False, [None, 600])

    def test_compare_old_to_new_and_four_categories(self):
        # Old-schema before (no schemaVersion/installationId) -> new-schema after
        before_ch = {
            'app': 'chatgpt', 'category': 'channel', 'replicas': 1,
            'activity': {'submitted_count': 10, 'active_count': 0},
            'registry': {'instances': [{'generation': 3, 'execution_url': 'http://chatgpt-channel:8000', 'capabilities': 2}],
                         'status': {'state': 'enabled'}},
            'consumers': {'image_engines': [['chatgpt', True, ['gpt-image-2.6']]], 'video_submittable': 0},
        }
        after_ch = {
            'schemaVersion': 1, 'app': 'chatgpt', 'installationId': 'inst-1', 'category': 'channel', 'replicas': 1,
            'studio': {'installed': '0.1.24', 'service': 'ready'},
            'hub': {'matchesHelm': True},
            'helm': {'appVersion': '0.1.24', 'activityDeclared': True, 'valuesSha256': 'f9d86028c6e0d64e225186f96acb69338b2c59764df79162107f5c4bb34d1310'},
            'pods': [{'image': 'chatgpt-channel-v0.1.24', 'ready': True, 'restarts': 0}],
            'consumerServices': {'image-mcp': 'ready', 'video-mcp': 'ready'},
            'activity': {'schema_version': 1, 'scope': 'installation', 'submitted_count': 10, 'active_count': 0},
            'registry': {'kind': 'channel', 'source': 'etcd_readonly',
                         'instances': [{'generation': 4, 'execution_url': 'http://chatgpt-channel:8000', 'capabilities': 2}],
                         'status': {'state': 'enabled'}},
            'consumers': {'image_engines': [['chatgpt', True, ['gpt-image-2.6']]], 'video_submittable': 0},
        }
        res = A.compare(before_ch, after_ch)
        self.assertTrue(all(v is not False for k, v in res.items() if k not in A.COMPARE_INFORMATIONAL))
        self.assertEqual(res['registry_generation'], [3, 4])

        # MCP app
        mcp_snap = {
            'schemaVersion': 1, 'app': 'image-mcp', 'category': 'mcp', 'replicas': 1,
            'deployment': {'name': 'image-mcp-server', 'replicas': 1, 'readyReplicas': 1, 'image': '0.2.86'},
            'hub': {'matchesHelm': True}, 'helm': {'appVersion': '0.2.86', 'activityDeclared': False},
            'pods': [{'name': 'p1', 'image': '0.2.86', 'ready': True, 'restarts': 0}],
            'activity': {'status': 'not_applicable', 'reason': 'activity_not_declared'},
            'registry': {'kind': 'mcp', 'source': 'etcd_readonly', 'endpoint': 'http://image-mcp-server:8080/mcp', 'version': '0.2.86', 'toolsCount': 5},
            'studio': {'installed': '0.2.86', 'service': 'ready'},
            'consumerServices': {'image-mcp': 'ready', 'video-mcp': 'ready'},
        }
        res_mcp = A.compare(mcp_snap, mcp_snap)
        self.assertTrue(res_mcp['mcp_registered'] and res_mcp['mcp_version_aligned'] and res_mcp['mcp_tools_nonempty'])

        # System app without MCP
        sys_snap = {
            'schemaVersion': 1, 'app': 'world', 'category': 'system', 'replicas': 1,
            'deployment': {'name': 'app-world', 'replicas': 1, 'readyReplicas': 1, 'image': '0.1.10'},
            'hub': {'matchesHelm': True}, 'helm': {'appVersion': '0.1.10', 'activityDeclared': False, 'studio': {'dashboard': True, 'navigation': True}},
            'pods': [{'name': 'p1', 'image': '0.1.10', 'ready': True, 'restarts': 0}],
            'activity': {'status': 'not_applicable', 'reason': 'activity_not_declared'},
            'registry': {'kind': 'system', 'status': 'not_applicable', 'reason': 'no_mcp_service_registration'},
            'studio': {'installed': '0.1.10', 'service': 'ready'},
        }
        res_sys = A.compare(sys_snap, sys_snap)
        self.assertTrue(res_sys['studio_service_ready'] and res_sys['navigation_declared'] and res_sys['dashboard_declared'])

        # Model app with 0 replicas
        model_snap = {
            'schemaVersion': 1, 'app': 'world-mirror', 'category': 'model', 'replicas': 0,
            'deployment': {'name': 'world-mirror', 'replicas': 0, 'readyReplicas': 0, 'image': 'v0.1.5'},
            'hub': {'matchesHelm': True}, 'helm': {'appVersion': '0.1.5', 'activityDeclared': False},
            'pods': [],
            'activity': {'status': 'not_applicable', 'reason': 'activity_not_declared'},
            'registry': {'kind': 'model', 'status': 'not_applicable', 'reason': 'model_app_no_direct_registry'},
            'studio': {'installed': '0.1.5', 'service': 'stopped'},
        }
        res_model = A.compare(model_snap, model_snap)
        self.assertTrue(res_model['zero_replicas'] and res_model['versions_aligned'])
        self.assertIsNone(res_model['pod_ready'])

    def test_studio_install_blocker_and_flow(self):
        env = {'STUDIO_URL': 'https://studio.example', 'STUDIO_USERNAME': 'u', 'STUDIO_PASSWORD': 'p'}
        card = {
            'appId': 'image-sr', 'cardKey': 'catalog:image-sr', 'bindingRevision': 'sha256:' + 'e' * 64,
            'installedVersion': None, 'candidateVersion': '0.1.1', 'service': None,
            'actions': [{'id': 'install', 'enabled': True, 'reasonCode': None}], 'operation': None,
        }
        self.assertIsNone(A.install_blocker(card))
        self.assertEqual(A.install_blocker(card | {'installedVersion': '0.1.1'}), 'ALREADY_INSTALLED')
        self.assertEqual(A.install_blocker(card | {'installedVersion': '0.1.1', 'operation': {'status': 'failed'}}), 'INSTALLATION_FAILED')
        self.assertEqual(A.install_blocker(card | {'installedVersion': '0.1.1', 'statusCode': 'install_failed'}), 'INSTALLATION_FAILED')
        self.assertEqual(A.install_blocker(card | {'actions': []}), 'INSTALL_ACTION_ABSENT')
        self.assertEqual(A.install_blocker(card | {'actions': [{'id': 'install', 'enabled': False, 'reasonCode': 'NO_ENTITLEMENT'}]}),
                         'INSTALL_ACTION_DISABLED:NO_ENTITLEMENT')
        body = A.prepare_body(card, 'rid-inst', action='install')
        self.assertEqual((body['actionId'], body['idempotencyKey']), ('install', 'install-rid-inst'))

        with tempfile.TemporaryDirectory() as d:
            # Duplicate cards must fail immediately without waiting
            with mock.patch.object(A.Studio, 'login'), mock.patch.object(A.Studio, 'view', return_value={'items': [card, card]}):
                self.assertEqual(A.studio_install(env, 'image-sr', d, apply=True, poll_seconds=10, wait_candidate_seconds=5), 1)
            # Card not visible timeout
            with mock.patch.object(A.Studio, 'login'), mock.patch.object(A.Studio, 'view', return_value={'items': []}), \
                 mock.patch.object(A.time, 'sleep'):
                self.assertEqual(A.studio_install(env, 'image-sr', d, apply=True, poll_seconds=10, wait_candidate_seconds=0), 1)

            with mock.patch.object(A.Studio, 'login'), mock.patch.object(A.Studio, 'view', return_value=command_view(card)):
                rc_dry = A.studio_install(env, 'image-sr', d, apply=False, poll_seconds=10)
            self.assertEqual(rc_dry, 0)
            self.assertFalse(os.path.exists(os.path.join(d, 'image-sr.install-operation.json')))

            calls = []

            def fake_request(self_studio, method, path, payload=None):
                calls.append((method, path, payload))
                if path == '/studio/appcenter/v1/commands/prepare':
                    return 200, prepared(payload, 'image-sr', '0.1.1')
                if path == '/studio/appcenter/v1/commands':
                    return 202, {'operation_id': 'op-install-1'}
                if path == '/api/operations/op-install-1':
                    return 200, {'status': 'succeeded', 'phase': 'completed'}
                raise AssertionError(path)

            with mock.patch.object(A.Studio, 'login'), \
                 mock.patch.object(A.Studio, 'view', return_value=command_view(card)), \
                 mock.patch.object(A.Studio, 'request', fake_request):
                rc_apply = A.studio_install(env, 'image-sr', d, apply=True, target_version='0.1.1', poll_seconds=30)
            self.assertEqual(rc_apply, 0)
            self.assertTrue(os.path.exists(os.path.join(d, 'image-sr.install-operation.json')))
            self.assertEqual(calls[0][2]['actionId'], 'install')

            # Terminal state file returns immediately without re-submitting; --new allows fresh submission
            with mock.patch.object(A.Studio, 'login'), mock.patch.object(A.Studio, 'request') as req_mock:
                self.assertEqual(A.studio_install(env, 'image-sr', d, apply=True, poll_seconds=10), 0)
                req_mock.assert_not_called()

            # Simulate failed terminal state file -> returns 1 without re-polling, --new overrides
            with open(os.path.join(d, 'image-sr.install-operation.json'), 'w', encoding='utf-8') as f:
                json.dump({'operationId': 'op-old-fail', 'final': {'status': 'failed', 'error': 'boom'}}, f)
            with mock.patch.object(A.Studio, 'login'), mock.patch.object(A.Studio, 'request') as req_mock:
                self.assertEqual(A.studio_install(env, 'image-sr', d, apply=True, poll_seconds=10), 1)
                req_mock.assert_not_called()
            with mock.patch.object(A.Studio, 'login'), \
                 mock.patch.object(A.Studio, 'view', return_value=command_view(card)), \
                 mock.patch.object(A.Studio, 'request', fake_request):
                self.assertEqual(A.studio_install(env, 'image-sr', d, apply=True, target_version='0.1.1', poll_seconds=30, new_operation=True), 0)

    def test_build_publish_payload(self):
        listing = {
            'name': 'Kandinsky ImageSR 2.0', 'groupId': 'image', 'category': '模型运行服务',
            'summary': '1x/2x/4x SR', 'description': 'desc', 'developer': 'VerdantFlare',
            'showcase': {'screenshots': ['https://example.com/1.png'], 'highlights': ['prompt-free']},
        }
        args = SimpleNamespace(
            version='0.1.1', chart_version='0.1.0', manifest_digest='sha256:' + 'a' * 64,
            package_digest='sha256:' + 'b' * 64, source_revision='c' * 40, notes='init',
            publisher='VerdantFlare', source_url=None, oci_base='oci://registry.verdantflare.ai/charts/',
            org=['org-1'], expected_revision=0, upstream_version=None, license_id=None, license_url=None,
        )
        payload = A.build_publish_payload('image-sr', listing, args)
        self.assertEqual(payload['appId'], 'image-sr')
        self.assertEqual(payload['expectedRevision'], 0)
        self.assertEqual(payload['organizationIds'], ['org-1'])
        self.assertEqual(payload['version']['chart']['ociRef'], 'oci://registry.verdantflare.ai/charts/image-sr')

    def test_hub_get_draft_without_published_version_and_baseline(self):
        draft_record = {
            'app': {'appId': 'photocraft', 'revision': 1, 'status': 'draft', 'groupId': 'desktop',
                    'visibility': 'hidden', 'enabled': False},
            'versions': [],
        }
        summary = A.format_hub_get('photocraft', draft_record)
        self.assertEqual(summary['appId'], 'photocraft')
        self.assertEqual(summary['revision'], 1)
        self.assertIsNone(summary['publishedVersion'])
        self.assertEqual(summary['status'], 'draft')
        self.assertEqual(summary['versions'], [])
        self.assertEqual((summary['visibility'], summary['enabled']), ('hidden', False))

        # Verify hub_get passes snake_case app_id to app_publish.get
        env = {'HUB_MCP_URL': 'https://hub.example/mcp', 'HUB_MCP_BEARER_TOKEN': 'tok'}
        mcp_instance = mock.Mock()
        mcp_instance.tool.return_value = (draft_record, False)
        with mock.patch.object(A, 'hub', return_value=mcp_instance):
            res = A.hub_get(env, 'photocraft')
        mcp_instance.tool.assert_called_once_with('app_publish.get', {'app_id': 'photocraft'})
        self.assertEqual(res['app']['revision'], 1)

        # Missing optional keys ('publishedVersion', 'status', 'versions', 'chart') must not raise KeyError
        minimal_record = {'app': {'revision': 2}, 'versions': [{'version': '0.1.0'}]}
        buf = io.StringIO()
        with mock.patch.object(A, 'hub_get', return_value=minimal_record), contextlib.redirect_stdout(buf):
            rc = A.main(['hub-get', 'photocraft'])
        self.assertEqual(rc, 0)
        cli_out = json.loads(buf.getvalue())
        self.assertEqual(cli_out['revision'], 2)
        self.assertIsNone(cli_out['publishedVersion'])
        self.assertIsNone(cli_out['status'])
        self.assertEqual(cli_out['versions'][0]['chartVersion'], None)

        # Published record keeps version details and status
        pub_record = {
            'app': {'appId': 'photocraft', 'revision': 3, 'publishedVersion': '0.1.1', 'status': '可用'},
            'versions': [{
                'version': '0.1.1',
                'chart': {'version': '0.1.3', 'appVersion': '0.1.1',
                          'manifestDigest': 'sha256:' + 'a' * 64, 'packageDigest': 'sha256:' + 'b' * 64},
                'images': [{'component': 'app', 'image': 'registry.example/photocraft:v0.1.1'}],
            }],
        }
        pub_out = A.format_hub_get('photocraft', pub_record)
        self.assertEqual((pub_out['revision'], pub_out['publishedVersion'], pub_out['status']), (3, '0.1.1', '可用'))
        self.assertEqual(pub_out['versions'][0]['images'], ['registry.example/photocraft:v0.1.1'])

        # hub_baseline must also tolerate draft apps without publishedVersion
        with mock.patch.object(A, 'hub_get', return_value=draft_record):
            base = A.hub_baseline(env, 'photocraft', {'packageDigest': 'sha256:' + 'b' * 64})
        self.assertIsNone(base['publishedVersion'])
        self.assertEqual(base['groupId'], 'desktop')
        self.assertIsNone(base['packageDigest'])
        self.assertFalse(base['matchesHelm'])

    def test_compare_mcp_registered_status_variants(self):
        base = {
            'schemaVersion': 1, 'app': 'photocraft', 'category': 'mcp', 'replicas': 1,
            'deployment': {'name': 'photocraft-mcp-server', 'replicas': 1, 'readyReplicas': 1, 'image': 'photocraft-v0.1.1'},
            'hub': {'matchesHelm': True}, 'helm': {'appVersion': '0.1.1', 'activityDeclared': False},
            'pods': [{'name': 'p1', 'image': 'photocraft-v0.1.1', 'ready': True, 'restarts': 0}],
            'activity': {'status': 'not_applicable', 'reason': 'activity_not_declared'},
            'studio': {'installed': '0.1.1', 'service': 'ready'},
            'consumerServices': {'image-mcp': 'ready', 'video-mcp': 'ready'},
        }
        registered = base | {
            'registry': {'kind': 'mcp', 'source': 'etcd_readonly', 'status': 'registered',
                         'key': '/verdantflare/mcp/services/photocraft',
                         'endpoint': 'http://photocraft-mcp-server.verdantflare-app.svc.cluster.local:8444/mcp',
                         'version': '0.1.1', 'toolsCount': 8},
        }
        res_ok = A.compare(registered, registered)
        self.assertTrue(res_ok['mcp_registered'] and res_ok['mcp_version_aligned'] and res_ok['mcp_tools_nonempty'])
        self.assertEqual(res_ok['registry_status'], 'ok')

        unregistered = base | {
            'registry': {'kind': 'mcp', 'source': 'etcd_readonly', 'status': 'not_found',
                         'key': '/verdantflare/mcp/services/photocraft'},
        }
        res_missing = A.compare(unregistered, unregistered)
        self.assertFalse(res_missing['mcp_registered'])
        self.assertFalse(res_missing['mcp_tools_nonempty'])
        self.assertEqual(res_missing['registry_status'], 'not_found')

    def test_google_world_analysis_consumer_and_compare(self):
        mcp_ok = mock.Mock()
        mcp_ok.tool.return_value = ({
            'enabled': True,
            'models': ['gemini-3-flash-preview'],
            'input_mime_types': ['audio/mpeg', 'audio/wav', 'video/mp4'],
            'max_media_bytes': 50331648,
        }, False)
        wa_ok = A.world_analysis_view(mcp_ok)
        mcp_ok.tool.assert_called_once_with('world.analyze', {'mode': 'capabilities'})
        self.assertEqual(wa_ok['status'], 'ok')
        self.assertTrue(wa_ok['enabled'])
        self.assertEqual(wa_ok['models'], ['gemini-3-flash-preview'])

        mcp_503 = mock.Mock()
        mcp_503.tool.return_value = ({'code': 'DEPENDENCY_UNAVAILABLE'}, True)
        wa_err = A.world_analysis_view(mcp_503)
        self.assertEqual(wa_err['status'], 'unavailable')
        self.assertFalse(wa_err['enabled'])

        base_google = {
            'schemaVersion': 1, 'app': 'google', 'installationId': 'inst-g', 'category': 'channel', 'replicas': 1,
            'studio': {'installed': '0.1.33', 'service': 'ready'},
            'hub': {'matchesHelm': True},
            'helm': {'appVersion': '0.1.33', 'activityDeclared': True},
            'pods': [{'image': 'google-channel-v0.1.33', 'ready': True, 'restarts': 0}],
            'consumerServices': {'image-mcp': 'ready', 'video-mcp': 'ready', 'world': 'ready'},
            'activity': {'schema_version': 1, 'scope': 'installation', 'submitted_count': 20, 'active_count': 0},
            'registry': {'kind': 'channel', 'source': 'etcd_readonly',
                         'instances': [{'generation': 39, 'execution_url': 'http://google-channel:8001', 'capabilities': 6}],
                         'status': {'state': 'enabled'}},
            'consumers': {'image_engines': [['gemini', True, ['nano-banana-2']]], 'video_submittable': 1,
                          'world_analysis': wa_ok},
        }
        res_ok = A.compare(base_google, base_google)
        self.assertTrue(res_ok['world_analysis_available'])
        self.assertTrue(res_ok['consumers_unchanged'])
        self.assertEqual(res_ok['world_analysis_models'], [['gemini-3-flash-preview'], ['gemini-3-flash-preview']])

        after_503 = json.loads(json.dumps(base_google))
        after_503['consumers']['world_analysis'] = wa_err
        res_503 = A.compare(base_google, after_503)
        self.assertFalse(res_503['world_analysis_available'])
        self.assertFalse(res_503['consumers_unchanged'])

        after_disabled = json.loads(json.dumps(base_google))
        after_disabled['consumers']['world_analysis'] = {'status': 'ok', 'enabled': False, 'models': [], 'input_mime_types': [], 'max_media_bytes': 50331648}
        res_disabled = A.compare(base_google, after_disabled)
        self.assertFalse(res_disabled['world_analysis_available'])

        both_disabled = json.loads(json.dumps(after_disabled))
        res_off = A.compare(both_disabled, both_disabled)
        self.assertIsNone(res_off['world_analysis_available'])
        self.assertTrue(res_off['consumers_unchanged'])

    def test_system_navigation_projection_and_missing_menu_failure(self):
        nav_payload = {
            'mode': 'preinstalled',
            'preferenceRevision': '1525',
            'projection': {
                'entries': [
                    {
                        'appId': 'resources',
                        'appVersion': '0.1.11',
                        'entryId': 'main',
                        'title': '资源管理',
                        'group': 'station',
                        'availability': 'ready',
                        'pinned': True,
                        'children': [
                            {'entryId': 'monitor', 'title': '资源监控', 'route': '/', 'order': 10},
                            {'entryId': 'storage', 'title': '存储管理', 'route': '/storage', 'order': 20},
                            {'entryId': 'tasks', 'title': '任务监控', 'route': '/tasks', 'order': 30},
                        ],
                    }
                ]
            },
            'diagnostics': [{'appId': 'broken-sys', 'code': 'NAVIGATION_DECLARATION_UNAVAILABLE'}],
        }
        summary_ok = A.navigation_app_summary(nav_payload, 'resources')
        self.assertTrue(summary_ok['present'])
        self.assertEqual(summary_ok['childrenCount'], 3)
        self.assertEqual([c['title'] for c in summary_ok['children']], ['资源监控', '存储管理', '任务监控'])
        self.assertIsNone(summary_ok['diagnostic'])

        summary_missing = A.navigation_app_summary(nav_payload, 'broken-sys')
        self.assertFalse(summary_missing['present'])
        self.assertEqual(summary_missing['diagnostic'], 'NAVIGATION_DECLARATION_UNAVAILABLE')

        formatted = A.format_studio_nav(nav_payload, ['resources', 'broken-sys'])
        self.assertEqual(formatted['missing'], ['broken-sys'])

        # Broken system app (no chart studio/ and missing from /studio/navigation) MUST fail compare
        broken_snap = {
            'schemaVersion': 1, 'app': 'resources', 'category': 'system', 'replicas': 1,
            'deployment': {'name': 'app-resources', 'replicas': 1, 'readyReplicas': 1, 'image': 'resources-v0.1.10'},
            'hub': {'matchesHelm': True},
            'helm': {'appVersion': '0.1.10', 'activityDeclared': False, 'studio': None},
            'pods': [{'name': 'p1', 'image': 'resources-v0.1.10', 'ready': True, 'restarts': 0}],
            'activity': {'status': 'not_applicable', 'reason': 'activity_not_declared'},
            'registry': {'kind': 'system', 'status': 'not_applicable', 'reason': 'no_mcp_service_registration'},
            'studio': {'installed': '0.1.10', 'service': 'ready'},
            'navigation': {'mode': 'preinstalled', 'present': False, 'appVersion': None, 'childrenCount': 0, 'children': [], 'diagnostic': None},
        }
        res_broken = A.compare(broken_snap, broken_snap)
        self.assertFalse(res_broken['navigation_declared'])
        self.assertFalse(res_broken['dashboard_declared'])
        self.assertFalse(res_broken['navigation_present'])
        self.assertFalse(all(v is not False for k, v in res_broken.items() if k not in A.COMPARE_INFORMATIONAL))

        # Repaired system app (0.1.10 broken -> 0.1.11 full studio/ + 3 child menus) MUST pass compare
        repaired_snap = json.loads(json.dumps(broken_snap))
        repaired_snap['deployment']['image'] = 'resources-v0.1.11'
        repaired_snap['helm'] = {'appVersion': '0.1.11', 'activityDeclared': False, 'studio': {'dashboard': True, 'navigation': True}}
        repaired_snap['pods'][0]['image'] = 'resources-v0.1.11'
        repaired_snap['studio']['installed'] = '0.1.11'
        repaired_snap['navigation'] = summary_ok
        res_repaired = A.compare(broken_snap, repaired_snap)
        self.assertTrue(res_repaired['navigation_declared'])
        self.assertTrue(res_repaired['dashboard_declared'])
        self.assertTrue(res_repaired['navigation_present'])
        self.assertTrue(res_repaired['navigation_version_aligned'])
        self.assertTrue(res_repaired['navigation_healthy'])
        self.assertEqual(res_repaired['navigation_children_count'], [0, 3])
        self.assertTrue(all(v is not False for k, v in res_repaired.items() if k not in A.COMPARE_INFORMATIONAL))

        # Regression from 3 child menus down to 0 child menus MUST fail navigation_children_kept
        regressed_snap = json.loads(json.dumps(repaired_snap))
        regressed_snap['navigation'] = dict(summary_ok, childrenCount=0, children=[])
        res_regressed = A.compare(repaired_snap, regressed_snap)
        self.assertFalse(res_regressed['navigation_children_kept'])

    def test_hub_studio_policy_validation_and_commands(self):
        self.assertEqual(A.hub_origin({'HUB_MCP_URL': 'https://hub.verdantflare.ai/mcp'}), 'https://hub.verdantflare.ai')
        self.assertEqual(A.login_origin({'HUB_MCP_URL': 'https://hub.verdantflare.ai/mcp'}), 'https://login.verdantflare.ai')
        valid = {
            'allowedGrants': ['app.request', 'navigation.request'],
            'allowedServices': ['app-resources'],
            'allowedMcpTools': [],
            'allowNavigation': True,
        }
        self.assertEqual(A.validate_studio_policy_payload(valid)['allowNavigation'], True)
        with self.assertRaises(ValueError):
            A.validate_studio_policy_payload({'allowedGrants': [], 'allowedServices': []})
        with self.assertRaises(ValueError):
            A.validate_studio_policy_payload(valid | {'extraField': 1})

        env = {'HUB_MCP_URL': 'https://hub.verdantflare.ai/mcp', 'HUB_ADMIN_USER': 'a@b.c', 'HUB_ADMIN_PASSWORD': 'pw'}
        with tempfile.TemporaryDirectory() as d:
            policy_path = os.path.join(d, 'resources.policy.json')
            with open(policy_path, 'w', encoding='utf-8') as f:
                json.dump(valid, f)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc_dry = A.hub_studio_policy_command(env, 'resources', put_file=policy_path, apply=False)
            self.assertEqual(rc_dry, 0)
            self.assertTrue(json.loads(buf.getvalue())['dry_run'])

            with mock.patch.object(A, 'HubAdmin') as admin_cls:
                adm = admin_cls.return_value
                adm.put_studio_policy.return_value = valid | {'appId': 'resources', 'revision': 1}
                adm.get_studio_policy.return_value = (200, {'exists': True, 'appId': 'resources', 'revision': 1} | valid)
                buf_apply = io.StringIO()
                with contextlib.redirect_stdout(buf_apply):
                    rc_apply = A.hub_studio_policy_command(env, 'resources', put_file=policy_path, apply=True)
                self.assertEqual(rc_apply, 0)
                self.assertTrue(json.loads(buf_apply.getvalue())['verified'])

    def test_cli_network_error_structured_and_redacted(self):
        home = os.path.expanduser('~')
        err = A.urllib.error.URLError(PermissionError(13, f'blocked from {home}/secret/path'))
        buf = io.StringIO()
        with mock.patch.object(A, 'hub_get', side_effect=err), contextlib.redirect_stdout(buf):
            rc = A.main(['hub-get', 'resources'])
        self.assertEqual(rc, 1)
        out = json.loads(buf.getvalue())
        self.assertEqual(out['code'], 'NETWORK_UNAVAILABLE')
        self.assertEqual(out['cause'], 'PermissionError')
        self.assertNotIn(home, out['detail'])
        self.assertIn('%USERPROFILE%', out['detail'])

    def test_studio_upgrade_recovers_502_submission_unknown(self):
        self._check_unknown_submission(502)

    def test_studio_upgrade_recovers_503_submission_unknown(self):
        self._check_unknown_submission(503)

    def _check_unknown_submission(self, status):
        env = {'STUDIO_URL': 'https://studio.example', 'STUDIO_USERNAME': 'u', 'STUDIO_PASSWORD': 'p'}
        before_card = {
            'appId': 'resources', 'cardKey': 'installation:r', 'bindingRevision': 'sha256:' + 'f' * 64,
            'installedVersion': '0.1.10', 'candidateVersion': '0.1.12', 'service': {'state': 'ready'},
            'actions': [{'id': 'upgrade', 'enabled': True}],
            'operation': {'operationId': 'op-old', 'status': 'succeeded'},
        }
        after_card = before_card | {'operation': {'operationId': 'op-recovered', 'status': 'running'}}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(A, 'Studio') as studio_cls, mock.patch.object(A.time, 'sleep'):
            st = studio_cls.return_value
            st.view.side_effect = [command_view(before_card), {'items': [after_card]}]
            def respond(method, path, body=None):
                if path.endswith('/prepare'):
                    return 200, prepared(body, 'resources', '0.1.12')
                if method == 'POST':
                    self.receipt = body['prepared']['command']
                    return status, {'code': 'APPCENTER_SUBMISSION_UNKNOWN'}
                return 200, {**self.receipt, 'operation_id': 'op-recovered',
                             'status': 'succeeded', 'phase': 'completed'}
            st.request.side_effect = respond
            rc = A.studio_upgrade(env, 'resources', d, apply=True, poll_seconds=30, target_version='0.1.12')
            self.assertEqual(rc, 0)
            with open(os.path.join(d, 'resources.operation.json'), encoding='utf-8') as f:
                saved = json.load(f)
            self.assertEqual(saved['operationId'], 'op-recovered')
            submits = [call for call in st.request.call_args_list
                       if call.args[:2] == ('POST', '/studio/appcenter/v1/commands')]
            self.assertEqual(len(submits), 1)

    def test_recovery_rejects_foreign_receipts(self):
        st = mock.Mock()
        st.view.return_value = {'items': [{'appId': 'image-mcp', 'operation': {'operationId': 'other'}}]}
        cmd = prepared({'actionId': 'upgrade', 'requestId': 'req', 'idempotencyKey': 'up'},
                       'image-mcp', '0.2.131')['command']
        for field in ('request_id', 'operation_id', 'app_version', 'app_id', 'action',
                      'organization_id', 'station_id'):
            with self.subTest(field=field):
                st.request.return_value = 200, {**cmd, 'operation_id': 'other', field: 'unexpected'}
                self.assertIsNone(A._recover_unknown_submission(st, cmd, 'old'))
        self.assertTrue(all(call.args[0] == 'GET' for call in st.request.call_args_list))

    def test_studio_upgrade_falls_back_to_v2_on_v1_binding_changed(self):
        digest = 'sha256:' + '2' * 64
        v1_card = {
            'appId': 'image-mcp',
            'cardKey': 'installation:inst-1',
            'bindingRevision': 'sha256:' + 'a' * 64,
            'installedVersion': '0.3.4',
            'candidateVersion': '0.3.6',
            'serviceState': 'ready',
            'status': 'READY',
            'installation': {'installationId': 'inst-1', 'revision': 56},
            'helm': {'manifestDigest': digest},
            'actions': [{'id': 'upgrade', 'enabled': True}],
            'lastOperation': {'operationId': 'op-prev', 'status': 'succeeded'},
        }
        v1_view = {'scope': {'organizationId': 'org-1', 'stationId': 'sta-1'}, 'items': [v1_card]}
        v2_view = {'items': [{
            'appId': 'image-mcp',
            'cardKey': 'image-mcp',
            'revision': 'sha256:' + 'b' * 64,
            'candidateVersion': '0.3.6',
            'actions': [{'kind': 'upgrade', 'enabled': True}],
        }]}
        st = mock.Mock()
        st.view.return_value = v1_view
        v2_payloads = []

        def fake_request(method, path, body=None):
            if method == 'POST' and path == '/studio/appcenter/v1/commands/prepare':
                return 200, {
                    'schemaVersion': 1,
                    'command': {
                        'app_id': 'image-mcp',
                        'app_version': '0.3.6',
                        'request_id': body['requestId'],
                        'idempotency_key': body['idempotencyKey'],
                        'action': 'upgrade',
                        'organization_id': 'org-1',
                        'station_id': 'sta-1',
                    },
                    'expected': {
                        'appVersion': '0.3.6',
                        'releaseDigest': digest,
                        'installationId': 'inst-1',
                        'installationRevision': 56,
                    },
                }
            if method == 'POST' and path == '/studio/appcenter/v1/commands':
                return 409, {'code': 'APPCENTER_BINDING_CHANGED', 'requestId': 'req-409'}
            if method == 'GET' and path == '/studio/appcenter/v2/view':
                return 200, v2_view
            if method == 'POST' and path == '/studio/appcenter/v2/commands':
                v2_payloads.append(body)
                return 202, {'schemaVersion': 2, 'status': 'accepted', 'operationId': 'op-v2-1'}
            if method == 'GET' and path == '/api/operations/op-v2-1':
                return 200, {'operation_id': 'op-v2-1', 'status': 'succeeded', 'phase': 'completed', 'error': None}
            raise AssertionError(f'unexpected {method} {path}')

        st.request.side_effect = fake_request
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(A, 'Studio', return_value=st):
            rc = A.studio_upgrade({}, 'image-mcp', tmp, apply=True, poll_seconds=5,
                                  target_version='0.3.6', manifest_digest=digest)
        self.assertEqual(rc, 0)
        self.assertEqual(len(v2_payloads), 1)
        self.assertEqual(v2_payloads[0]['schemaVersion'], 2)
        self.assertEqual(v2_payloads[0]['cardKey'], 'image-mcp')
        self.assertEqual(v2_payloads[0]['action'], 'upgrade')
        self.assertEqual(v2_payloads[0]['targetVersion'], '0.3.6')


if __name__ == '__main__':
    unittest.main()
