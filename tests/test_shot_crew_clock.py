import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

scripts = Path(__file__).resolve().parents[1] / 'skills/verdantflare-crew-shot/scripts'
sys.path.insert(0, str(scripts))
import production_gate as gate


class ShotCrewClockTests(unittest.TestCase):
    def setUp(self):
        self.binding = {'task_id': 'task', 'generation': 'round', 'input_revision_id': 'revision'}
        self.request = {'project_id': 'project', 'idempotency_key': 'shot'}
        self.checked = {'unit': 'shot', 'crew_binding': self.binding, 'fingerprints': {},
                        'core_sha256': 'c' * 64, 'request': self.request,
                        'request_sha256': gate.refs.request_digest(self.request)}
        self.ready = {'state': {'phase': 'working', 'generation': 'round', 'assignment': {
            'kind': 'crew', 'input_revision_id': 'revision'}}, 'remaining_ms': 200, 'timed_out': False}
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.journal = Path(folder.name) / 'journal'
        self.adapter = Mock()
        self.adapter.create.return_value = {'task_id': 'accepted'}
        self.adapter.call.return_value = self.ready
        for change in (patch.dict(os.environ, {'VF_CREW_LEASE_TOKEN': 'a' * 64}),
                       patch.object(gate, 'check', return_value=self.checked)):
            change.start()
            self.addCleanup(change.stop)

    def submit(self):
        return gate.submit('packet', 'basis', 'b' * 64, self.journal, self.adapter)

    def test_valid_worker_creates_once_and_keeps_lease_private(self):
        self.assertEqual(self.submit()['task_id'], 'accepted')
        self.assertEqual(self.adapter.call.call_count, 2)
        self.adapter.create.assert_called_once_with(self.request)
        self.assertNotIn('a' * 64, self.journal.read_text())

    def test_expiry_during_preflight_leaves_submission_available_for_reassignment(self):
        self.adapter.call.side_effect = [self.ready, {**self.ready, 'remaining_ms': 0, 'timed_out': True}]
        with self.assertRaisesRegex(gate.GateError, 'crew_budget_unavailable'):
            self.submit()
        self.adapter.create.assert_not_called()
        self.assertFalse(self.journal.exists())

    def test_pause_reassignment_and_changed_input_stop_before_preflight(self):
        for delta, error in [({'phase': 'waiting_human'}, 'not_working'),
                             ({'generation': 'later'}, 'generation_changed'),
                             ({'assignment': {'kind': 'crew', 'input_revision_id': 'later'}}, 'assignment_changed')]:
            with self.subTest(delta=delta):
                self.adapter.call.return_value = {**self.ready, 'state': {**self.ready['state'], **delta}}
                with self.assertRaisesRegex(gate.GateError, error):
                    self.submit()
        self.adapter.preflight.assert_not_called()
        self.assertFalse(self.journal.exists())

    def test_partial_host_binding_stops_new_work(self):
        del os.environ['VF_CREW_LEASE_TOKEN']
        with self.assertRaisesRegex(gate.GateError, 'crew_lease_unavailable'):
            self.submit()
        os.environ['VF_CREW_LEASE_TOKEN'] = 'a' * 64
        self.checked['crew_binding'] = None
        with self.assertRaisesRegex(gate.GateError, 'crew_binding_incomplete'):
            self.submit()
        self.adapter.call.assert_not_called()

    def test_unbound_job_keeps_prior_submission_path(self):
        del os.environ['VF_CREW_LEASE_TOKEN']
        self.checked['crew_binding'] = None
        self.assertEqual(self.submit()['task_id'], 'accepted')
        self.adapter.call.assert_not_called()

    def test_lost_reply_keeps_service_digest_for_read_only_recovery(self):
        digest = 'sha256:' + 'c' * 64
        self.adapter.preflight.return_value = {'input_digest': digest}
        self.adapter.create.side_effect = TimeoutError('response lost')
        with self.assertRaises(TimeoutError):
            self.submit()
        record = json.loads(self.journal.read_bytes())
        self.assertEqual(record['state'], 'submission_unknown')
        self.assertEqual(record['preflight_input_digest'], digest)

        client = object.__new__(gate.MCPAdapter)
        row = {**self.request, 'input_digest': digest, 'video_task_id': 'original'}
        client.call = Mock(side_effect=[
            {'tasks': [dict(row, project_id='other')], 'total': 2},
            {'tasks': [row], 'total': 2},
        ])
        self.assertEqual(client.find_recorded_attempt(record), 'original')
        self.assertEqual(client.call.call_args.args, ('video.list', {'project_id': 'project', 'limit': 100, 'offset': 1}))

    def test_delayed_receipt_and_legacy_replay_keep_original_assignment(self):
        self.assertEqual(self.submit()['crew_binding'], self.binding)
        base = self.journal.parent / 'basis.json'
        packet = self.journal.parent / 'packet.json'
        base.write_text(json.dumps({'project_id': 'project', 'units': {'shot': {'crew_task': self.binding}}}))
        digest = gate.refs.digest(base)
        packet.write_text(json.dumps({'unit': 'shot', 'basis_sha256': digest}))
        row = json.loads(self.journal.read_bytes())
        row['basis_sha256'] = digest
        self.adapter.recover.side_effect = lambda _: {'state': 'recovered', 'task_id': 'accepted'}
        for old_format in (False, True):
            if old_format:
                row.pop('crew_binding')
            self.journal.write_text(json.dumps(row))
            result = gate.submit(packet, base, digest, self.journal, self.adapter)
            self.assertEqual(result['crew_binding'], self.binding)
        row['crew_binding'] = dict(self.binding, generation='new round')
        self.journal.write_text(json.dumps(row))
        with self.assertRaisesRegex(gate.GateError, 'journal_crew_round_mismatch'):
            gate.submit(packet, base, digest, self.journal, self.adapter)
        self.assertEqual(self.adapter.recover.call_count, 2)
        self.adapter.create.assert_called_once()

    def test_historical_unacknowledged_attempt_without_digest_stays_pending(self):
        client = object.__new__(gate.MCPAdapter)
        client.call = Mock()
        pending = client.recover({'request': self.request})
        self.assertEqual(pending['state'], 'reconciliation_required')
        client.call.assert_not_called()
