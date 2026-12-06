import base64
import gzip
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app_update as A  # noqa: E402

CHANNEL_YAML = """schema_version: 1
channel_id: grok
capabilities:
- capability_id: image.generate
  type: image
activity:
  service: grok-channel
  port: 8000
  path: /v1/activity
"""


def helm_secret(release):
    inner = base64.b64encode(gzip.compress(json.dumps(release).encode())).decode()
    return {'data': {'release': base64.b64encode(inner.encode()).decode()}}


class AppUpdateTests(unittest.TestCase):
    def test_env_file_and_studio_origin(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, '.env')
            open(path, 'w', encoding='utf-8').write('# c\nSTUDIO_MCP_URL="https://studio.example/api/mcp"\nX=1\n')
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

    def test_helm_release_and_activity_declaration(self):
        files = [{'name': 'logo.png', 'data': base64.b64encode(b'\x89PNG').decode()},
                 {'name': 'channel.yaml', 'data': base64.b64encode(CHANNEL_YAML.encode()).decode()}]
        release = A.decode_helm_release(helm_secret({'chart': {'metadata': {'version': '0.1.6'}, 'files': files}}))
        self.assertEqual(A.activity_declaration(A.chart_file(release, 'channel.yaml')),
                         {'service': 'grok-channel', 'port': 8000, 'path': '/v1/activity'})
        self.assertIsNone(A.activity_declaration('schema_version: 1\ncapabilities: []\n'))
        self.assertIsNone(A.chart_file(release, 'missing.yaml'))

    def test_management_token_and_probe_code(self):
        self.assertEqual(A.management_token_env('google-flow'), 'GOOGLE_FLOW_MANAGEMENT_TOKEN')
        code = A.activity_probe_code(8001, 'GOOGLE_FLOW_MANAGEMENT_TOKEN')
        self.assertIn('127.0.0.1:8001/v1/activity', code)
        compile(code, 'probe', 'exec')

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

    def test_consumer_view_and_compare(self):
        image = {'engines': [{'engine': 'grok', 'enabled': True, 'channel': 'grok', 'supported_models': ['b', 'a']},
                             {'engine': 'other', 'enabled': True, 'channel': 'fal'}]}
        video = {'catalog': {'channel_capabilities': {'grok': {'capabilities': [
            {'capability_id': 'v1', 'execution_state': 'enabled'}, {'capability_id': 'v2', 'execution_state': 'catalog_only'}]}}}}
        view = A.consumer_view(image, video, 'grok')
        self.assertEqual(view['image_engines'], [['grok', True, ['a', 'b']]])
        self.assertEqual((view['video_capabilities'], view['video_enabled']), (2, 1))
        before = {'activity': {'submitted_count': 10, 'active_count': 0}, 'consumers': view}
        after = {'studio': {'installed': '0.1.18'}, 'helm': {'appVersion': '0.1.18', 'activityDeclared': True},
                 'pods': [{'image': 'grok-channel-v0.1.18', 'ready': True, 'restarts': 0}],
                 'activity': {'submitted_count': 10, 'active_count': 0}, 'consumers': view}
        result = A.compare(before, after)
        self.assertTrue(result['versions_aligned'] and result['history_kept'] and result['consumers_unchanged'])
        after['pods'][0]['image'] = 'grok-channel-v0.1.17'
        self.assertFalse(A.compare(before, after)['versions_aligned'])

    def test_registry_probe_and_compare(self):
        code = A.registry_probe_code('google-flow')
        compile(code, 'registry', 'exec')
        self.assertIn("/google-flow/", code)
        self.assertNotIn('print(t', code)
        inst = lambda g: {'instances': [{'generation': g, 'execution_url': 'http://x:8001'}], 'status': {'state': 'enabled'}}
        base = {'studio': {'installed': '0.1.18'}, 'helm': {'appVersion': '0.1.18', 'activityDeclared': True},
                'pods': [{'image': 'grok-channel-v0.1.18', 'ready': True}], 'activity': {'submitted_count': 1}}
        result = A.compare(base | {'registry': inst(3)}, base | {'registry': inst(4)})
        self.assertEqual((result['registry_enabled'], result['registry_single_instance'], result['registry_generation'],
                          result['execution_url_unchanged']), (True, True, [3, 4], True))
        self.assertIsNone(A.compare(base, base)['registry_enabled'])

    def test_revision_station_binding_and_video_execution(self):
        def secret(rev, station):
            rel = {'chart': {'metadata': {'version': '0.1.3', 'appVersion': '0.3.14'}}, 'info': {'last_deployed': 't'},
                   'config': {'station': station} if station is not None else {}}
            return helm_secret(rel) | {'metadata': {'labels': {'version': str(rev), 'status': 'deployed'}}}
        _, bound = A.revision_summary(secret(36, {'installationId': 'i', 'packageDigest': 'sha256:p'}))
        _, cli = A.revision_summary(secret(35, None))
        self.assertEqual((bound['stationBound'], bound['packageDigest'], cli['stationBound']), (True, 'sha256:p', False))
        video = {'catalog': {'state': 'ready', 'registry_state': 'available', 'conflicts': [],
                             'execution': {'gf': {'a': {'can_submit': True}, 'b': {'can_submit': False, 'reason_code': 'X'}}}}}
        view = A.consumer_view({'engines': []}, video, 'gf')
        self.assertEqual((view['video_submittable'], view['video_blocked_reasons'], view['video_catalog']['state']), (1, ['X'], 'ready'))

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

    def test_writes_are_dry_run_without_apply(self):
        out = A.run_specialist({}, 'grok', 'app.release', {'expectedRevision': 1}, 'rid', apply=False)
        self.assertIsNone(out)

    def test_rendered_deployments_category_and_default_workload(self):
        manifest = """---
apiVersion: v1
kind: Service
metadata:
  name: world-mcp-server
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: "world-mcp-server"
  labels:
    app: world-mcp
"""
        self.assertEqual(A.rendered_deployments({'manifest': manifest}), ['world-mcp-server'])
        self.assertEqual(A.default_workload('world-mcp', 'mcp', {'deployment': 'world-mcp-server'}), 'world-mcp-server')
        self.assertEqual(A.default_workload('grok', 'channel', None), 'grok-channel')
        self.assertEqual(A.default_workload('world-mcp', 'mcp', None), 'world-mcp-server')
        self.assertEqual(A.default_workload('tryon', 'mcp', None), 'tryon-mcp-server')
        self.assertEqual(A.default_workload('project', 'system', None), 'app-project')
        self.assertEqual(A.default_workload('world-mirror', 'model', None), 'world-mirror')

        self.assertEqual(A.infer_category('grok', {'declaredCapabilities': 2, 'deployment': 'grok-channel'}, {'groupId': 'channel'}), 'channel')
        self.assertEqual(A.infer_category('world-mcp', {'deployment': 'world-mcp-server', 'studio': {'dashboard': True, 'navigation': False}}, {'groupId': 'system'}), 'mcp')
        self.assertEqual(A.infer_category('tryon', {'deployment': 'tryon-mcp-server'}, {'groupId': 'image'}), 'mcp')
        self.assertEqual(A.infer_category('project', {'deployment': 'app-project', 'studio': {'dashboard': True, 'navigation': True}}, {'groupId': 'system'}), 'system')
        self.assertEqual(A.infer_category('world-mirror', {'deployment': 'world-mirror', 'studio': None}, {'groupId': 'system'}), 'model')

    def test_activity_probe_not_applicable_zero_replicas_and_unavailable(self):
        # Undeclared activity -> not_applicable without calling kubectl
        with mock.patch.object(A, 'kubectl_raw') as k_raw:
            res = A.activity_state([], 'verdantflare-app', 'world-mcp-server', 'world-mcp', declaration=None, replicas=1, pods=[{'name': 'p1'}])
            self.assertEqual(res, {'status': 'not_applicable', 'reason': 'activity_not_declared'})
            k_raw.assert_not_called()

        # Zero replicas -> skipped without calling kubectl
        with mock.patch.object(A, 'kubectl_raw') as k_raw:
            res = A.activity_state([], 'verdantflare-app', 'grok-channel', 'grok', declaration={'port': 8000, 'path': '/v1/activity'}, replicas=0, pods=[])
            self.assertEqual(res, {'status': 'skipped', 'reason': 'zero_replicas', 'replicas': 0})
            k_raw.assert_not_called()

        # Missing sh/curl/python inside container -> probe_unavailable
        with mock.patch.object(A, 'kubectl_raw', return_value=(127, '', 'exec: "sh": executable file not found in $PATH')):
            res = A.activity_state([], 'verdantflare-app', 'go-app', 'go-app', declaration={'port': 8000}, replicas=1, pods=[{'name': 'p1'}])
            self.assertEqual(res['status'], 'probe_unavailable')

        # Healthy container probe returning JSON
        with mock.patch.object(A, 'kubectl_raw', return_value=(0, '{"active_count": 0, "submitted_count": 12}\n', '')):
            res = A.activity_state([], 'verdantflare-app', 'grok-channel', 'grok', declaration={'port': 8000, 'path': '/v1/activity'}, replicas=1, pods=[{'name': 'p1'}])
            self.assertEqual(res, {'active_count': 0, 'submitted_count': 12})

        shell_script = A.activity_shell_probe(8001, '/v1/activity', 'GOOGLE_FLOW_MANAGEMENT_TOKEN')
        self.assertIn('command -v curl', shell_script)
        self.assertIn('command -v wget', shell_script)
        self.assertIn('__PROBE_UNAVAILABLE__', shell_script)

    def test_registry_four_categories_and_secret_redaction(self):
        # Model app -> not_applicable without calling kubectl
        with mock.patch.object(A, 'etcd_read_kvs') as etcd_mock:
            res = A.registry_state([], 'verdantflare-app', 'world-mirror', 'world-mirror', category='model', replicas=0, pods=[])
            self.assertEqual(res, {'kind': 'model', 'status': 'not_applicable', 'reason': 'model_app_no_direct_registry'})
            etcd_mock.assert_not_called()

        # MCP app -> exact /verdantflare/mcp/services/<appId>
        mcp_payload = {
            'domain': 'world-mcp', 'app_id': 'world-mcp', 'installation_id': 'inst-1',
            'endpoint': 'https://world-mcp-server.verdantflare-app.svc.cluster.local:8444/mcp',
            'health_endpoint': 'https://world-mcp-server.verdantflare-app.svc.cluster.local:8444/healthz',
            'version': '0.1.7', 'updated_at': '2026-12-06T00:00:00Z',
            'tools': [{'name': 'world.reconstruct'}, {'name': 'world.status'}],
        }
        with mock.patch.object(A, 'etcd_read_kvs', return_value=([('/verdantflare/mcp/services/world-mcp', mcp_payload)], None)):
            res = A.registry_state([], 'verdantflare-app', 'world-mcp-server', 'world-mcp', category='mcp')
            self.assertEqual(res['kind'], 'mcp')
            self.assertEqual(res['source'], 'etcd_readonly')
            self.assertEqual(res['version'], '0.1.7')
            self.assertEqual(res['toolsCount'], 2)
            self.assertEqual(res['endpoint'], mcp_payload['endpoint'])

        # MCP app with legacy domain key fallback (image-mcp -> image)
        def fake_etcd(args, key, **kwargs):
            if key == '/verdantflare/mcp/services/image-mcp':
                return [], None
            if key == '/verdantflare/mcp/services/image':
                return [('/verdantflare/mcp/services/image', {'domain': 'image', 'endpoint': 'http://image-mcp-server:8000/mcp', 'version': 'v0.2.85', 'tools': [{'name': 'image.create'}]})], None
            return [], None
        with mock.patch.object(A, 'etcd_read_kvs', side_effect=fake_etcd):
            res = A.registry_state([], 'verdantflare-app', 'image-mcp-server', 'image-mcp', category='mcp')
            self.assertEqual((res['key'], res['version'], res['toolsCount']), ('/verdantflare/mcp/services/image', 'v0.2.85', 1))

        # System app without MCP registration -> not_applicable (not error)
        with mock.patch.object(A, 'etcd_read_kvs', return_value=([], None)):
            res = A.registry_state([], 'verdantflare-app', 'app-resources', 'resources', category='system', helm={'studio': {'dashboard': True, 'navigation': True}})
            self.assertEqual(res['status'], 'not_applicable')
            self.assertTrue(res['studio']['navigation'])

        # System app with MCP registration (e.g. project)
        with mock.patch.object(A, 'etcd_read_kvs', return_value=([('/verdantflare/mcp/services/project', {'domain': 'project', 'endpoint': 'https://app-project:8444/mcp', 'version': '0.1.71', 'tools': [{'name': 'project.open'}]})], None)):
            res = A.registry_state([], 'verdantflare-app', 'app-project', 'project', category='system', helm={'studio': {'dashboard': True, 'navigation': True}})
            self.assertEqual((res['kind'], res['toolsCount'], res['studio']['navigation']), ('mcp', 1, True))

        # Channel app reads outside container via etcd-client-channel-reader
        ch_kvs = [
            ('/verdantflare/channels/v1/scope-1/grok/instances/i1',
             {'generation': 4, 'execution_url': 'http://grok-channel:8000', 'version': '0.1.19', 'schema_version': 1, 'capabilities': [{'id': 'a'}, {'id': 'b'}]}),
            ('/verdantflare/channels/v1/scope-1/grok/status',
             {'state': 'enabled', 'reason_code': None, 'revision': 99}),
        ]
        with mock.patch.object(A, 'etcd_read_kvs', return_value=(ch_kvs, None)):
            res = A.registry_state([], 'verdantflare-app', 'grok-channel', 'grok', category='channel')
            self.assertEqual((res['source'], res['status']['state'], len(res['instances']), res['instances'][0]['capabilities']),
                             ('etcd_readonly', 'enabled', 1, 2))

        # Credential redaction in etcd_read_kvs error path + empty output never misclassified as not_found
        secret_json = json.dumps({'data': {
            'ETCD_USERNAME': base64.b64encode(b'secret-user').decode(),
            'ETCD_PASSWORD': base64.b64encode(b'super-secret-pass').decode(),
        }})
        with mock.patch.object(A.time, 'sleep'), mock.patch.object(
            A, 'kubectl_raw',
            side_effect=[(0, secret_json, ''), (1, '', 'auth failed for secret-user with super-secret-pass'),
                         (1, '', 'auth failed for secret-user with super-secret-pass')],
        ):
            kvs, err = A.etcd_read_kvs([], '/verdantflare/mcp/services/world-mcp')
            self.assertIsNone(kvs)
            self.assertNotIn('super-secret-pass', err)
            self.assertNotIn('secret-user', err)

        with mock.patch.object(A.time, 'sleep'), mock.patch.object(
            A, 'kubectl_raw',
            side_effect=[(0, secret_json, ''), (0, '', ''), (0, '', '')],
        ):
            kvs, err = A.etcd_read_kvs([], '/verdantflare/channels/v1/', prefix=True)
            self.assertIsNone(kvs)
            self.assertEqual(err, 'etcd_empty_output')

    def test_compare_four_categories_and_zero_replicas(self):
        # 1. MCP app
        mcp_snap = {
            'app': 'world-mcp', 'category': 'mcp', 'replicas': 1,
            'deployment': {'name': 'world-mcp-server', 'replicas': 1, 'readyReplicas': 1, 'image': 'world-mcp-v0.1.6'},
            'hub': {'matchesHelm': True},
            'helm': {'appVersion': '0.1.6', 'activityDeclared': False},
            'pods': [{'name': 'world-mcp-server-1', 'image': 'world-mcp-v0.1.6', 'ready': True, 'restarts': 0}],
            'consumerServices': {'image-mcp': 'ready', 'video-mcp': 'ready'},
            'activity': {'status': 'not_applicable', 'reason': 'activity_not_declared'},
            'registry': {'kind': 'mcp', 'source': 'etcd_readonly', 'endpoint': 'https://world-mcp-server:8444/mcp', 'version': '0.1.6', 'toolsCount': 5},
            'studio': {'installed': '0.1.6', 'service': 'ready'},
        }
        mcp_cmp = A.compare(mcp_snap, mcp_snap)
        self.assertTrue(all(v is not False for k, v in mcp_cmp.items() if k not in A.COMPARE_INFORMATIONAL))
        self.assertEqual((mcp_cmp['category'], mcp_cmp['mcp_registered'], mcp_cmp['mcp_version_aligned'],
                          mcp_cmp['mcp_endpoint_unchanged'], mcp_cmp['mcp_tools_count'], mcp_cmp['mcp_tools_nonempty']),
                         ('mcp', True, True, True, [5, 5], True))

        # 2. Model app with zero replicas
        model_snap = {
            'app': 'world-mirror', 'category': 'model', 'replicas': 0,
            'deployment': {'name': 'world-mirror', 'replicas': 0, 'readyReplicas': 0, 'image': 'world-mirror-v0.1.4'},
            'hub': {'matchesHelm': True},
            'helm': {'appVersion': '0.1.4', 'activityDeclared': False},
            'pods': [],
            'consumerServices': {'image-mcp': 'ready', 'video-mcp': 'ready'},
            'activity': {'status': 'not_applicable', 'reason': 'activity_not_declared'},
            'registry': {'kind': 'model', 'status': 'not_applicable', 'reason': 'model_app_no_direct_registry'},
            'studio': {'installed': '0.1.4', 'service': 'stopped'},
        }
        model_cmp = A.compare(model_snap, model_snap)
        self.assertTrue(all(v is not False for k, v in model_cmp.items() if k not in A.COMPARE_INFORMATIONAL))
        self.assertEqual((model_cmp['category'], model_cmp['zero_replicas'], model_cmp['pod_ready'],
                          model_cmp['versions_aligned'], model_cmp['studio_service_state'],
                          model_cmp['activity_status'], model_cmp['registry_status']),
                         ('model', True, None, True, 'stopped', 'not_applicable', 'not_applicable'))

        # 3. System app (project with MCP + studio declarations)
        sys_snap = {
            'app': 'project', 'category': 'system', 'replicas': 1,
            'deployment': {'name': 'app-project', 'replicas': 1, 'readyReplicas': 1, 'image': 'app-project-v0.1.71'},
            'hub': {'matchesHelm': True},
            'helm': {'appVersion': '0.1.71', 'activityDeclared': False, 'studio': {'dashboard': True, 'navigation': True}},
            'pods': [{'name': 'app-project-1', 'image': 'app-project-v0.1.71', 'ready': True, 'restarts': 0}],
            'consumerServices': {'image-mcp': 'ready', 'video-mcp': 'ready'},
            'activity': {'status': 'not_applicable', 'reason': 'activity_not_declared'},
            'registry': {'kind': 'mcp', 'source': 'etcd_readonly', 'endpoint': 'https://app-project:8444/mcp', 'version': '0.1.71', 'toolsCount': 17},
            'studio': {'installed': '0.1.71', 'service': 'ready'},
        }
        sys_cmp = A.compare(sys_snap, sys_snap)
        self.assertTrue(all(v is not False for k, v in sys_cmp.items() if k not in A.COMPARE_INFORMATIONAL))
        self.assertEqual((sys_cmp['category'], sys_cmp['studio_service_ready'], sys_cmp['navigation_declared'],
                          sys_cmp['mcp_registered'], sys_cmp['mcp_tools_count']),
                         ('system', True, True, True, [17, 17]))

        # 4. Channel app without declared activity still passes compare cleanly
        ch_snap = {
            'app': 'grok', 'category': 'channel', 'replicas': 1,
            'deployment': {'name': 'grok-channel', 'replicas': 1, 'readyReplicas': 1, 'image': 'grok-channel-v0.1.19'},
            'hub': {'matchesHelm': True},
            'helm': {'appVersion': '0.1.19', 'activityDeclared': False},
            'pods': [{'name': 'grok-channel-1', 'image': 'grok-channel-v0.1.19', 'ready': True, 'restarts': 0}],
            'consumerServices': {'image-mcp': 'ready', 'video-mcp': 'ready'},
            'activity': {'status': 'not_applicable', 'reason': 'activity_not_declared'},
            'registry': {'kind': 'channel', 'source': 'etcd_readonly',
                         'instances': [{'generation': 5, 'execution_url': 'http://grok-channel:8000', 'capabilities': 2}],
                         'status': {'state': 'enabled'}},
            'studio': {'installed': '0.1.19', 'service': 'ready'},
            'consumers': {'image_engines': [['grok', True, ['grok-imagine']]], 'video_submittable': 0},
        }
        ch_cmp = A.compare(ch_snap, ch_snap)
        self.assertTrue(all(v is not False for k, v in ch_cmp.items() if k not in A.COMPARE_INFORMATIONAL))
        self.assertIsNone(ch_cmp['history_kept'])
        self.assertTrue(ch_cmp['registry_enabled'] and ch_cmp['registry_single_instance'])


if __name__ == '__main__':
    unittest.main()
