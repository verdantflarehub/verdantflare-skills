import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from contextlib import redirect_stdout

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import production_gate as gate


class ShotBudgetTests(unittest.TestCase):
    def test_read_only_packet_quotes(self):
        for target in ('image.create', 'image.edit', 'video.create'):
            args = dict(project_id='project1', idempotency_key='take1', prompt='private')
            saved = dict(name=target, arguments=args)
            if target == 'video.create':
                args['title'] = 'private'
                saved = dict(tool=target, arguments=args)
            checked = dict(request=saved, request_sha256=gate.refs.request_digest(saved))
            receipt = dict(tool=target, status='unknown', items=[], basis={}, points=None,
                           reason='rate_unknown', estimated_at='2026-12-27T00:00:00Z')
            business = dict(project_id='project1', prompt='private')
            with patch.object(gate, 'ImageMCPAdapter') as image, patch.object(gate, 'MCPAdapter') as video:
                image.return_value.call.return_value = receipt
                image.return_value.client._muse_quote_arguments.side_effect = lambda values: values
                image.return_value.client.valid_budget_reply.return_value = True
                video.return_value.client.query_budget.return_value = receipt
                self.assertEqual(gate.shot_budget(checked, 'client'), receipt)
                if target == 'video.create':
                    image.assert_not_called()
                    video.return_value.client.query_budget.assert_called_once_with(
                        video.return_value.config, target, business)
                else:
                    video.assert_not_called()
                    image.return_value.call.assert_called_once_with(
                        'image.budget', {'tool': target, 'arguments': business})
                    image.return_value.client.valid_budget_reply.assert_called_once_with(receipt, target)
                for adapter in (image.return_value, video.return_value):
                    adapter.preflight.assert_not_called()
                    adapter.create.assert_not_called()
            self.assertEqual(gate.refs.request_digest(saved), checked['request_sha256'])

    def test_muse_receipts_match_reviewed_shot(self):
        path = Path(__file__).resolve().parents[2] / 'verdantflare-atomic-image/scripts/image_client.py'
        spec = gate.importlib.util.spec_from_file_location('_test_image_client', path)
        client = gate.importlib.util.module_from_spec(spec)
        with patch.object(sys, 'path', sys.path.copy()):
            spec.loader.exec_module(client)
        for target in ('image.create', 'image.edit'):
            args = dict(project_id='p', engine='muse', model='muse-image-2', count=2,
                        reference_artifact_ids=['ref'], resolution='2K', idempotency_key='take')
            if target == 'image.edit':
                args['source_artifact_id'] = 'source'
            saved = dict(name=target, arguments=args)
            checked = dict(request=saved, request_sha256=gate.refs.request_digest(saved))
            basis = dict(engine='muse', model='muse-image-2', count=2, reference_count=1, resolution='2K')
            receipt = dict(tool=target, status='free', items=[], basis=basis, points=None,
                           reason=None, estimated_at='2026-12-27T00:00:00Z')
            with patch.object(gate, 'ImageMCPAdapter') as image:
                adapter = image.return_value
                adapter.client = client
                adapter.call.return_value = receipt
                self.assertEqual(gate.shot_budget(checked, 'client'), receipt)
                for mismatch in (dict(engine='google'), dict(model='other'), dict(count=1),
                                 dict(reference_count=0), dict(resolution='4K')):
                    with self.subTest(target=target, mismatch=mismatch):
                        adapter.call.return_value = dict(receipt, basis={**basis, **mismatch})
                        with self.assertRaises(gate.GateError):
                            gate.shot_budget(checked, 'client')
                paid = dict(receipt, status='estimated',
                            items=[dict(source='muse', unit='credits', amount='2')])
                adapter.call.return_value = paid
                self.assertEqual(gate.shot_budget(checked, 'client'), paid)
                adapter.call.return_value = dict(paid, items=[dict(paid['items'][0], source='other')])
                with self.assertRaises(gate.GateError):
                    gate.shot_budget(checked, 'client')
                self.assertEqual(checked['request_sha256'], gate.refs.request_digest(saved))
                adapter.create.assert_not_called()
                args['engine'] = 'google'
                checked['request_sha256'] = gate.refs.request_digest(saved)
                adapter.call.reset_mock()
                with self.assertRaises(gate.GateError):
                    gate.shot_budget(checked, 'client')
                adapter.call.assert_not_called()

    def test_quote_rejects_stale_or_controlled_request_before_network(self):
        with patch.object(gate, 'MCPAdapter') as video:
            for saved in ({'project_id': 'p'}, {'project_id': 'p', 'points': None},
                          {'arguments': {'project_id': 'p', 'budget_limit': None}}):
                with self.assertRaises(gate.GateError):
                    gate.shot_budget(dict(request=saved, request_sha256='stale'), 'client')
            video.assert_not_called()


class SubmissionControlTests(unittest.TestCase):
    def test_controls_rejected_before_discovery(self):
        for cls in (gate.ImageMCPAdapter, gate.MCPAdapter):
            adapter = cls.__new__(cls)
            for field in ("budget_limit", "budget_unit", "price_ceiling", "total_budget", "budget_per_call", "points",
                          "platform_points", "budget", "quote_id", "approval",
                          "approved", "approval_id", "budget_approved"):
                for saved in ({field: None}, {"arguments": {field: None}}):
                    with self.assertRaisesRegex(gate.GateError, "unsupported_parameter: " + field):
                        adapter.preflight(saved)
                    self.assertIsNone(adapter.admitted_digest)


class SubmissionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.packet = self.root / 'packet.json'
        self.journal = self.root / 'journal.json'
        self.request = {'project_id': 'project1', 'idempotency_key': 'take1'}
        self.checked = {'unit': 'shot1', 'request': self.request, 'crew_binding': None, 'fingerprints': {'visual': 'a'},
                        'request_sha256': gate.refs.request_digest(self.request),
                        'core_sha256': gate.refs.request_digest({'project_id': 'project1'})}
        gate.atomic_write(self.packet, {'unit': 'shot1'})
        self.adapter = Mock()
        self.adapter.create.return_value = {'task_id': 'accepted'}
        self.adapter.recover.side_effect = lambda old: {'state': 'recovered', 'task_id': old.get('task_id')}

    def submit(self):
        return gate.submit(self.packet, self.root / 'basis.json', 'fixed', self.journal, self.adapter)

    def test_preflight_requires_echoed_primary_purposes_but_allows_embedded_sound(self):
        request = {"references": {"videos": [{"artifact_id": "clip", "purpose": "body movement"}]}}
        picture = {"artifact_id": "clip", "tag": "<Video 1>", "role": "videos", "purpose": "body movement"}
        soundtrack = {"artifact_id": "clip", "tag": "<Audio 1>", "role": "video_soundtrack"}
        def mapping(*rows):
            return gate.prompt_mapping({"reference_mapping": list(rows)}, request)
        self.assertEqual(mapping(picture, soundtrack), mapping(soundtrack, picture))
        for row in ({k: v for k, v in picture.items() if k != "purpose"},
                    dict(picture, purpose="previous angle"),
                    dict(picture, role="video_soundtrack"),
                    dict(soundtrack, role="audios")):
            with self.subTest(row=row), self.assertRaises(gate.GateError):
                mapping(row)

    def test_accepted_task_needs_the_same_references_and_reopen_never_resubmits(self):
        slots = [{'artifact_id': name, 'purpose': name} for name in ('father', 'daughter')]
        self.request['references'] = {'images': slots}
        mapping = [dict(slot, role='images', tag=f'<Picture {i}>') for i, slot in enumerate(slots, 1)]
        quote = {'reference_mapping': mapping}
        self.checked.update(request_sha256=gate.refs.request_digest(self.request),
                            prompt_mapping=gate.prompt_mapping(quote, self.request))
        self.adapter.preflight.return_value = quote
        for rows in (None, mapping[:1], mapping + mapping[:1],
                     [dict(mapping[0], purpose='other'), mapping[1]],
                     [dict(mapping[0], tag='<Picture 2>'), dict(mapping[1], tag='<Picture 1>')],
                     list(reversed(mapping))):
            receipt = {'task_id': 'accepted'}
            if rows is not None:
                receipt['reference_mapping'] = rows
            self.adapter.create.return_value = receipt
            self.adapter.create.reset_mock()
            with self.subTest(rows=rows), patch.object(gate, 'check', return_value=self.checked):
                record = self.submit()
                valid = rows == list(reversed(mapping))
                self.assertEqual(record['state'], 'submitted' if valid else 'reconciliation_required')
                self.assertEqual(record['task_id'], 'accepted')
                self.assertEqual(self.submit()['state'], 'recovered' if valid else 'reconciliation_required')
                if not valid:
                    self.assertIn('reference_receipt_error', record)
                    self.adapter.recover.side_effect = None
                    self.adapter.recover.return_value = {'state': 'recovered', 'task_id': 'accepted', 'recovery': quote}
                    self.assertEqual(self.submit()['state'], 'recovered')
                    self.adapter.recover.side_effect = lambda old: {'state': 'recovered', 'task_id': old['task_id']}
                if valid:
                    self.adapter.recover.side_effect = None
                    self.adapter.recover.return_value = {
                        'state': 'recovered', 'task_id': 'accepted',
                        'recovery': {'reference_mapping': mapping[:-1]},
                    }
                    self.assertEqual(self.submit()['state'], 'reconciliation_required')
                    self.adapter.recover.side_effect = lambda old: {'state': 'recovered', 'task_id': old['task_id']}
                self.adapter.create.assert_called_once()
                self.journal.unlink()

    def test_recovery_cannot_hide_lost_first_frame_guidance(self):
        slot = {'artifact_id': 'opening', 'purpose': 'opening'}
        self.request.update(image_guidance='first_frame', references={'images': [slot]})
        mapping = [dict(slot, role='images', tag='<Picture 1>')]
        quote = {'reference_mapping': mapping, 'image_guidance': 'first_frame'}
        self.checked.update(request_sha256=gate.refs.request_digest(self.request),
                            prompt_mapping=gate.prompt_mapping(quote, self.request))
        self.adapter.preflight.return_value = quote
        self.adapter.create.return_value = {'task_id': 'accepted', 'reference_mapping': mapping}
        with patch.object(gate, 'check', return_value=self.checked):
            self.assertEqual(self.submit()['state'], 'reconciliation_required')
            self.adapter.recover.side_effect = None
            for value in (None, 'reference', 'first_frame'):
                receipt = {'reference_mapping': mapping}
                if value is not None:
                    receipt['image_guidance'] = value
                self.adapter.recover.return_value = {'state': 'recovered', 'task_id': 'accepted', 'recovery': receipt}
                self.assertEqual(self.submit()['state'], 'recovered' if value == 'first_frame'
                                 else 'reconciliation_required')
            self.adapter.create.assert_called_once()

    def test_fast_h3_ready_flag_requires_the_current_prompt(self):
        adapter = gate.MCPAdapter.__new__(gate.MCPAdapter)
        adapter.client = Mock()
        adapter.config = {}
        adapter.client.check_mcp_tools.return_value = {
            'create_tool': 'video.create', 'capabilities': {}, 'tools': ['video.preflight']}
        adapter.client.select_route.return_value = (None, None, {})
        request = dict(route='h3-fasth3', model='minimax-h3-ref2va', prompt='走时用左掌压住腰前')
        quote = dict(status='validated', can_submit=True, input_digest='sha256:' + 'a' * 64,
                     resolved_output=dict(frames=158, width=768, height=1344), prompt=request['prompt'])
        adapter.client.call_mcp_tool.return_value = quote
        adapter.preflight(request)
        for stale in ('绕舱角', None):
            with self.subTest(stale=stale):
                adapter.client.call_mcp_tool.return_value = dict(quote, prompt=stale)
                with self.assertRaisesRegex(gate.GateError, 'preflight_prompt_differs_from_request'):
                    adapter.preflight(request)
                self.assertIsNone(adapter.admitted_digest)
        adapter.client.call_mcp_tool.return_value = {'can_submit': True}
        adapter.preflight(dict(route='fal', model='bytedance-seedance-2.0-reference-to-video'))

    def test_timeline_pcm_preflight_checks_sample_rounding_and_start(self):
        clock = dict(start_frame=0, target_frames=107, sample_count=214000, sample_rate=48000)
        quote = dict(audio_guidance='timeline', resolved_output={'fps': 24, 'frames': 107})
        for count in (213999, 214000, 214001):
            gate.check_timeline_audio(dict(quote, timeline_audio=dict(clock, sample_count=count)))
        for invalid in (None, dict(clock, start_frame=True), dict(clock, start_frame=1),
                        dict(clock, sample_count=213998), dict(clock, target_frames=108)):
            with self.subTest(clock=invalid), self.assertRaisesRegex(gate.GateError, 'timeline_audio_preflight_mismatch'):
                gate.check_timeline_audio(dict(quote, timeline_audio=invalid))

    def test_recovery_reader_blocks_receipt_without_repeating_submission(self):
        replace = gate.os.replace
        busy = PermissionError("journal open")
        busy.winerror = 5
        with patch.object(gate, 'check', return_value=self.checked), \
                patch.object(gate.os, 'replace') as write:
            def publish(src, dst):
                if write.call_count < 3:
                    raise busy
                replace(src, dst)
            write.side_effect = publish
            self.assertEqual(self.submit()['state'], 'submitted')
        self.assertEqual(write.call_count, 3)
        self.adapter.create.assert_called_once()
        self.assertEqual(json.loads(self.journal.read_text())['task_id'], 'accepted')

    def test_grok_approval_is_local_and_bound_to_the_business_request(self):
        import video_client as client
        adapter = gate.MCPAdapter.__new__(gate.MCPAdapter)
        adapter.client = client
        adapter.config = {}
        args = dict(self.request, route='grok', model='grok-imagine-video', prompt='original',
                    aspect_ratio='9:16', references={'images': [], 'videos': [], 'audios': []})
        inventory = dict(create_tool='video.create', capabilities={},
                         tools=['video.create', 'video.preflight', 'video.budget'])
        selected = {'aspect_ratios': ['9:16']}
        preflight = dict(can_submit=True, resolved_output={'aspect_ratio': '9:16'})
        receipt = dict(tool='video.create', estimated_at='2026-12-27T00:00:00Z',
                       basis={'count': 1}, status='estimated', points=None, reason=None,
                       items=[dict(source='grok', unit='USD', amount='0.01')])
        calls = []
        def call(config, name, params):
            calls.append((name, params))
            return {'video.preflight': preflight, 'video.budget': receipt, 'video.create': {}}[name]
        with patch.object(client, 'check_mcp_tools', return_value=inventory), \
                patch.object(client, 'select_route', return_value=(None, None, selected)), \
                patch.object(client, 'validate_tool'), patch.object(client, 'validate_capability'), \
                patch.object(client, 'call_mcp_tool', side_effect=call):
            stamp, _ = client.grok_preview_terms({}, inventory, args, preflight, selected)
            saved = dict(arguments=args, grok_approval=dict(attempt='take1', service_sha256=stamp))
            for stale in (dict(saved, arguments=dict(args, prompt='changed')),
                          dict(saved, arguments=dict(args, idempotency_key='take2')),
                          dict(arguments=args)):
                with self.assertRaises((client.ClientError, gate.GateError)):
                    adapter.preflight(stale)
                with self.assertRaisesRegex(gate.GateError, 'preflight_required'):
                    adapter.create(stale)
            adapter.preflight(saved)
            adapter.create(saved)
            with self.assertRaisesRegex(gate.GateError, 'preflight_required'):
                adapter.create(saved)
        self.assertEqual([p for n, p in calls if n == 'video.create'], [args])
        for name, params in calls:
            if name == 'video.budget':
                self.assertNotIn('idempotency_key', params['arguments'])

    def test_two_submitters_publish_one_complete_journal(self):
        barrier = threading.Barrier(2)
        self.adapter.preflight.side_effect = lambda _: barrier.wait(timeout=4)
        from concurrent.futures import ThreadPoolExecutor
        with patch.object(gate, 'check', return_value=self.checked), ThreadPoolExecutor(2) as pool:
            results = [f.result() for f in [pool.submit(self.submit), pool.submit(self.submit)]]
        self.assertEqual({'submitted', 'recovered'}, {r['state'] for r in results})
        self.assertEqual(self.adapter.create.call_count, 1)
        self.assertEqual(json.loads(self.journal.read_text())['core_sha256'], self.checked['core_sha256'])
        if sys.platform == 'win32':
            # Windows stat synthesizes permission bits and does not report ACLs.
            self.assertTrue(self.journal.is_file())
            self.assertFalse(self.journal.is_symlink())
        else:
            self.assertEqual(self.journal.stat().st_mode & 0o777, 0o600)

    def test_existing_receipt_cannot_recover_another_shot(self):
        with patch.object(gate, 'check', return_value=self.checked):
            self.submit()
        gate.atomic_write(self.packet, {'unit': 'shot2'})
        with self.assertRaisesRegex(gate.GateError, 'journal_unit_mismatch'):
            self.submit()
        self.adapter.recover.assert_not_called()

    def test_reopen_rejects_packet_from_another_basis_with_same_unit(self):
        with patch.object(gate, 'check', return_value=self.checked):
            self.submit()
        before = self.journal.read_bytes()
        gate.atomic_write(self.packet, {'unit': 'shot1', 'basis_sha256': 'other'})
        with self.assertRaisesRegex(gate.GateError, 'packet_basis_mismatch'):
            self.submit()
        self.adapter.recover.assert_not_called()
        self.assertEqual(self.journal.read_bytes(), before)

    def test_reopen_uses_the_acknowledged_task(self):
        for receipt in ({'video_task_id': 'original'}, {'task_id': 'original'}):
            with self.subTest(receipt=receipt):
                self.adapter.create.return_value = receipt
                with patch.object(gate, 'check', return_value=self.checked):
                    self.submit()
                record = gate.strict_load(self.journal)
                gate.atomic_write(self.journal, dict(record, task_id='other'))
                self.adapter.recover.reset_mock()
                with self.assertRaisesRegex(gate.GateError, 'journal_receipt_task_mismatch'):
                    self.submit()
                self.adapter.recover.assert_not_called()
                del record['task_id']
                gate.atomic_write(self.journal, record)
                self.assertEqual(self.submit()['task_id'], 'original')
                self.assertEqual(record, gate.strict_load(self.journal))
                self.journal.unlink()

    def test_image_recovery_requires_original_status_receipt(self):
        adapter = object.__new__(gate.ImageMCPAdapter)
        adapter.call = Mock()
        record = {'task_id': 'image-a', 'request_sha256': 'fixed'}
        adapter.client = Mock()
        adapter.client.ImageClientError = RuntimeError
        adapter.call.side_effect = RuntimeError('task_not_found')
        self.assertEqual(adapter.recover(record)['recovery']['error'], 'task_not_found')
        adapter.call.side_effect = None
        for status in ({'error': 'unavailable'}, {'raw_text': 'unavailable'}):
            adapter.call.return_value = status
            self.assertEqual(adapter.recover(record)['state'], 'reconciliation_required')
        for reply in ({'status': 'succeeded'}, {'status': 'succeeded', 'task_id': 'image-b'}):
            adapter.call.return_value = reply
            with self.assertRaisesRegex(gate.GateError, 'recovery_task_mismatch'):
                adapter.recover(record)
        adapter.call.return_value = {'status': 'failed', 'task_id': 'image-a', 'error': 'generation_failed'}
        self.assertEqual(adapter.recover(record)['recovery'], adapter.call.return_value)
        adapter.call.assert_called_with('image.status', {'task_id': 'image-a'})

    def test_video_recovery_keeps_status_failure_distinct_from_an_unavailable_task(self):
        class StatusError(RuntimeError):
            def __init__(self, error):
                self.error = error

        adapter = object.__new__(gate.MCPAdapter)
        adapter.config = object()
        adapter.client = Mock()
        adapter.client.MCPToolError = StatusError
        record = {'task_id': 'shot-a', 'request_sha256': 'fixed-request'}
        error = {'code': 'task_not_found', 'retryable': False}
        adapter.client.mcp_status.side_effect = StatusError(error)
        lookup = adapter.recover(record)
        self.assertEqual(lookup['state'], 'reconciliation_required')
        self.assertEqual(lookup['task_id'], 'shot-a')
        self.assertEqual(lookup['recovery']['error'], error)
        adapter.client.mcp_status.side_effect = None
        adapter.client.mcp_status.return_value = {'error': error}
        self.assertEqual(adapter.recover(record), lookup)
        adapter.client.mcp_status.return_value = {'video_task_id': 'shot-a', 'status': 'failed', 'error': error}
        self.assertEqual(adapter.recover(record)['recovery']['status'], 'failed')
        adapter.client.mcp_status.return_value = {'video_task_id': 'shot-b', 'status': 'succeeded'}
        with self.assertRaisesRegex(gate.GateError, 'recovery_task_mismatch'):
            adapter.recover(record)
        adapter.client.call_mcp_tool.assert_not_called()

    def test_cli_distinguishes_accepted_and_unknown_for_both_media(self):
        for command, client in [('submit-image', 'ImageMCPAdapter'), ('submit-video', 'MCPAdapter')]:
            for response, expected in [({'task_id': 'ok'}, 0), ({}, 2)]:
                with self.subTest(command=command, response=response):
                    self.journal.unlink(missing_ok=True)
                    self.adapter.create.return_value = response
                    argv = ['gate', command, '--packet', str(self.packet), '--basis', 'basis',
                            '--basis-sha256', 'fixed', '--journal', str(self.journal), '--client', 'client']
                    out = io.StringIO()
                    with patch.object(sys, 'argv', argv), patch.object(gate, 'check', return_value=self.checked), \
                            patch.object(gate, client, return_value=self.adapter), redirect_stdout(out):
                        code = gate.main()
                    self.assertEqual(code, expected)
                    self.assertIn(json.loads(out.getvalue())['state'], {'submitted', 'submission_unknown'})


if __name__ == '__main__':
    unittest.main()
