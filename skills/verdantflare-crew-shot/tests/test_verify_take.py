"""Boundary replay with synthetic, fixed references. No project or media access."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import production_gate as gate
from verify_take import verify


def fixed(n):
    return f'vfa1_01990000-0000-7000-8000-{n:012x}'


class TakeTest(unittest.TestCase):
    def setUp(self):
        task = 'vec-20261228075351-0371'
        self.request = dict(project_id='project', route='h3-singularity', model='minimax-h3-ref2va',
                            duration_seconds=8, aspect_ratio='9:16', quality_profile='du-0',
                            idempotency_key='attempt', prompt='测试', image_guidance='first_frame',
                            references={'images': [dict(artifact_id=fixed(2), purpose='first_frame')]})
        mapping = [dict(artifact_id=fixed(2), purpose='first_frame', role='images', tag='<Picture 1>')]
        ids = dict(project_id='project', task_id=task, video_task_id=task)
        reply = dict(ids, route='h3-singularity', image_guidance='first_frame', request_id='attempt')
        digest = 'sha256:' + '1' * 64
        output = dict(width=768, height=1344, frames=192, fps=24, requested_seconds=8, video_duration_seconds=8, requested_aspect_ratio='9:16')
        self.data = dict(journal=dict(request=self.request, task_id=task, input_digest=digest),
            preflight=dict(resolved_output=output, reference_mapping=mapping, status='validated', prompt='测试',
                           input_digest=digest, image_guidance='first_frame',
                           reference_media={'images': [dict(width=768, height=1344)]}),
            ack=dict(reply, reference_mapping=mapping, status='queued'), status=dict(reply, status='succeeded'),
            result=dict(ids, status='succeeded', route='h3-singularity', artifact_id=fixed(3)),
            lookup=dict(status='hit', artifact_id=fixed(3), mime='video/mp4', sha256='a'*64, size=800),
            project=dict(project_id='project', revision_id='head', head_revision_id='head',
                         manifest=dict(project_id='project', files=[], run_refs=[dict(service_id='video', run_id=task)])))
        self.inspect = dict(ids, artifact_id=fixed(3), status='inspected', scope='technical_only',
            media=dict(width=768, height=1344, frames=192, fps=24, duration_seconds=8, mime='video/mp4',
                       sha256='a'*64, size=800, decoded=True, complete_decode_verified=True, has_audio=True, audio_streams=[dict(decoded_frames=375)]))

    def test_partial_link_and_no_evidence_not_success(self):
        report = verify(**self.data)
        self.assertEqual(report['project_run'], 'present')
        self.assertEqual(report['project_file'], 'missing')
        self.assertEqual(report['technical'], 'unverified')
        self.assertEqual(report['next_action'], 'reconcile_original_attachment')
        self.data['project']['manifest']['files'].append(dict(content_ref=dict(version_id=fixed(3)[5:])))
        report = verify(**self.data, inspection=self.inspect)
        self.assertEqual(report['next_action'], 'check_shot_binding')
        self.assertEqual(report['technical'], 'decoded')
        self.assertEqual(report['selected'], 'unknown')
        self.assertEqual(report['listening'], 'unverified')
        self.assertEqual(report['creative_review'], 'unverified')
        self.inspect['media']['frames'] -= 1
        self.assertEqual(verify(**self.data, inspection=self.inspect)['differences_from_preflight'], ['frames'])
        self.inspect['media']['video_duration_seconds'] = 7
        self.assertIn('duration_seconds', verify(**self.data, inspection=self.inspect)['differences_from_preflight'])

    def test_stop_on_wrong_task_version_first_frame_or_stale_head(self):
        self.data['inspection'] = self.inspect
        for row, changes in [('status', dict(task_id='other')), ('ack', dict(request_id='other')),
                             ('preflight', dict(reference_media={'images':[dict(width=941, height=1672)]})),
                             ('ack', dict(reference_mapping=[])), ('result', dict(artifact_id=fixed(4))),
                             ('project', dict(revision_id='old')), ('inspection', dict(task_id='other')),
                             ('inspection', dict(media=dict(self.inspect['media'], sha256='b'*64))),
                             ('inspection', dict(media=dict(self.inspect['media'], complete_decode_verified=False))),
                             ('inspection', dict(media=dict(self.inspect['media'], audio_streams=[])))]:
            with self.subTest(row=row), self.assertRaises(gate.GateError):
                verify(**{**self.data, row: dict(self.data[row], **changes)})

    def test_preparation_chain(self):
        self.data['original'] = dict(project_id='project', artifact_id=fixed(1), sha256='a'*64)
        prep = dict(project_id='project', source_artifact_id=fixed(1), source_sha256='a'*64,
                    fit='pad', plan_digest='b'*64, decision_ref='approved-r2', derivation_id='fit', artifact_id=fixed(2),
                    status='ready', sha256='b'*64, resolved_output=self.data['preflight']['resolved_output'],
                    **{k:self.request[k] for k in ('route', 'model', 'quality_profile', 'image_guidance')})
        self.assertEqual(verify(**self.data, preparation=prep)['frame_receipt'], 'pad')
        for changes in (dict(decision_ref=''), dict(source_sha256='c'*64), dict(artifact_id=fixed(4)),
                        dict(status='decision_required'), dict(fit='reuse')):
            with self.assertRaises(gate.GateError):
                verify(**self.data, preparation=dict(prep, **changes))

    def test_missing_result_running_or_failed_can_only_recover(self):
        for key in ('project', 'result', 'lookup'):
            del self.data[key]
        for state in ('running', 'failed', 'succeeded'):
            self.data['status']['status'] = state
            self.assertEqual(verify(**self.data)['next_action'], 'check_original_task')

    def test_recovery_only_command_never_creates(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            packet, journal = path/'packet', path/'journal'
            packet.write_text(json.dumps(dict(unit='01')))
            client = Mock()
            client.recover.return_value = dict(state='recovered', task_id='original')
            argv = ['gate', 'recover-video', '--packet', str(packet), '--journal', str(journal),
                    '--basis', str(path/'missing'), '--basis-sha256', 'frozen', '--client', 'video']
            with patch.object(sys, 'argv', argv), patch.object(gate, 'MCPAdapter', return_value=client), \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(gate.main(), 1)
                self.assertFalse(journal.exists())
                gate.atomic_write(journal, dict(unit='01', request=self.request, basis_sha256='frozen',
                    task_id='original', request_sha256=gate.refs.request_digest(self.request)))
                self.assertEqual(gate.main(), 0)
            client.recover.assert_called_once()
            client.preflight.assert_not_called()
            client.create.assert_not_called()
