import ast
import inspect
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app_update as A  # noqa: E402


class AppUpdateTests(unittest.TestCase):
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
            st.view.side_effect = [{'items': [no_cand]}, {'items': [ready_cand]}]
            st.request.side_effect = [
                (200, {'command': {'app_version': '0.1.24'}}),
                (202, {'operation_id': 'op-1'}),
                (200, {'status': 'succeeded', 'phase': 'done'}),
            ]
            rc = A.studio_upgrade(env, 'chatgpt', d, apply=True, poll_seconds=30, wait_candidate_seconds=15)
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
            st.view.side_effect = [{'items': [no_cand]}, {'items': [ready_cand]}]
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


if __name__ == '__main__':
    unittest.main()
