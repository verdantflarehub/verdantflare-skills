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
        self.assertEqual((summary['installed'], summary['candidate'], summary['upgrade_enabled']), ('0.1.16', '0.1.18', True))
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

    def test_writes_are_dry_run_without_apply(self):
        out = A.run_specialist({}, 'grok', 'app.release', {'expectedRevision': 1}, 'rid', apply=False)
        self.assertIsNone(out)


if __name__ == '__main__':
    unittest.main()
