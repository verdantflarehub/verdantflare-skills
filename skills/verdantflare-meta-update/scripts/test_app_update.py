import base64
import gzip
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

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


if __name__ == '__main__':
    unittest.main()
