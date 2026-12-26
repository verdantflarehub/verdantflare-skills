"""Offline H3 Ref2VA compilation and Studio admission receipts."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

SKILLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SKILLS / 'verdantflare-crew-shot/scripts'))
sys.path.insert(0, str(SKILLS / 'verdantflare-atomic-video/scripts'))
try:
    import production_gate as gate
    from shot_prompt import compile_request
finally:
    del sys.path[:2]


class SingularityTests(unittest.TestCase):
    def setUp(self):
        self.request = dict(route='h3-singularity', model='minimax-h3-ref2va', quality_profile='du-0',
                            image_guidance='first_frame', prompt='收笔后抬眼', title='05', idempotency_key='test')
        self.quote = dict(status='validated', input_digest='sha256:' + 'a' * 64,
                          resolved_output=dict(width=1344, height=768, frames=124, fps=24),
                          image_guidance='first_frame', prompt=self.request['prompt'],
                          operator_app_id='video-engine-cluster', runtime_readiness='operator_managed',
                          runtime_verified=False, gpu_verified=False, wake_on_task=True)

    def test_operator_receipt_needs_no_can_submit_or_gpu_verification(self):
        adapter = gate.MCPAdapter.__new__(gate.MCPAdapter)
        adapter.config = {}
        adapter.client = Mock()
        adapter.client.check_mcp_tools.return_value = dict(
            create_tool='video.create', tools=['video.preflight'], capabilities={})
        adapter.client.select_route.return_value = (None, None, {})
        adapter.client.call_mcp_tool.return_value = self.quote
        self.assertEqual(adapter.preflight(self.request), self.quote)
        adapter.client.call_mcp_tool.assert_called_once_with(
            {}, 'video.preflight', {k: v for k, v in self.request.items() if k not in ('title', 'idempotency_key')})
        self.assertEqual(adapter.admitted_digest, gate.refs.request_digest(self.request))
        for change in (dict(status='queued'), dict(input_digest='bad'), dict(can_submit=False),
                       dict(blocked_reason='stopped'), dict(error='rejected'), dict(wake_on_task=False),
                       dict(operator_app_id='other'), dict(runtime_readiness='stopped'),
                       dict(resolved_output=dict(self.quote['resolved_output'], width=True)),
                       dict(image_guidance='reference'), dict(prompt='旧版', can_submit=True)):
            with self.subTest(change=change), self.assertRaises(gate.GateError):
                adapter.client.call_mcp_tool.return_value = dict(self.quote, **change)
                adapter.preflight(self.request)
            self.assertIsNone(adapter.admitted_digest)

    def test_signed_compilation_and_frozen_receipt_must_both_match(self):
        binding = dict(camera_id='counter', space_sha256='b' * 64)
        refs = dict(light=dict(role='lighting', sha256='c' * 64, **binding),
                    view=dict(role='camera_frame', sha256='d' * 64, **binding))
        shot = dict(camera='counter', space_sha256='b' * 64, camera_frames=['view'], references=refs,
                    lighting_preview='light', opening_lighting='light', actors={}, offscreen_cast=[],
                    narrative_cast={}, direction=dict(purpose='收笔', camera='静止', performance='手停',
                                                      edit='停顿后切', events=[]))
        intent = dict(id='05', book_sha256='e' * 64, first_frame_sha256=refs['light']['sha256'],
                      summary='收笔', beats=['笔尖离纸'], sound='纸声', music='N/A')
        index = dict(version=3, book_sha256=intent['book_sha256'], shots={'05': shot})
        ids = {k: f'vfa1_01990000-0000-7000-8000-{n:012x}' for n, k in enumerate(refs, 1)}
        imports = [dict(key=k, artifact_id=ids[k], sha256=v['sha256']) for k, v in refs.items()]
        self.request['references'] = dict(images=[dict(artifact_id=ids[k], purpose=k) for k in refs])
        mapping = [dict(artifact_id=ids[k], role='images', tag=f'<Picture {i}>') for i, k in enumerate(refs, 1)]
        request = compile_request(intent, self.request, dict(reference_mapping=mapping), imports, index)
        for row, slot in zip(mapping, request['references']['images']):
            row['purpose'] = slot['purpose']
        quote = dict(self.quote, prompt=request['prompt'], reference_mapping=mapping)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'intent.json'
            path.write_text(json.dumps(intent), encoding='utf-8')
            unit = dict(shot_id='05', book_sha256=intent['book_sha256'],
                        prompt_intent=dict(path=path.name, sha256=gate.refs.digest(path)))

            def check(args, receipt):
                return gate.check_compiled_prompt(args, unit, path.parent, shot, imports, receipt)

            self.assertEqual(check(request, quote), gate.prompt_mapping(quote, request))
            for route, profile in [('h3-singularity', 'fasth3-nvfp4'), ('h3-fasth3', 'du-0')]:
                with self.subTest(route=route), self.assertRaisesRegex(gate.GateError, 'profile'):
                    check(dict(request, route=route, quality_profile=profile), quote)
            with self.assertRaisesRegex(gate.GateError, 'local_h3_model_required'):
                check(dict(request, model='other'), quote)
            with self.assertRaisesRegex(gate.GateError, 'prompt_differs_from_director_compilation'):
                check(dict(request, prompt='旧版'), dict(quote, prompt='旧版'))
            with self.assertRaisesRegex(gate.GateError, 'preflight_prompt_differs_from_request'):
                check(request, dict(quote, prompt='旧版'))
            with self.assertRaisesRegex(gate.GateError, 'prompt_service_mapping_required'):
                check(request, None)
            with self.assertRaisesRegex(gate.GateError, 'preflight tag'):
                check(request, dict(quote, reference_mapping=[dict(mapping[0], tag='<Picture 2>'), mapping[1]]))
