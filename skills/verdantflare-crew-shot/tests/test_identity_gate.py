"""Exercise the entire local gate against synthetic files, including prompt compilation."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import os

SKILLS = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(SKILLS / 'verdantflare-crew-shot/scripts'), str(SKILLS / 'verdantflare-atomic-video/scripts')]
try:
    import production_gate as gate
    from shot_prompt import compile_request
finally:
    del sys.path[:2]


class IdentityGateTests(unittest.TestCase):
    def write(self, name, data):
        target = self.root / name
        target.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        return dict(path=name, sha256=gate.refs.digest(target))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.adapter = Mock()
        self.packet = self.root / 'packet.json'
        self.basis = self.root / 'basis.json'
        self.journal = self.root / 'journal.json'
        self.build()

    def build(self, opening='K01', cast=('A', 'B'), drift=False, turn=False, add_faces=False, beat='stop'):
        binding = dict(camera_id='side', space_sha256='a'*64)
        review = {}
        assets = {}

        def asset(key, role, **extra):
            review[key] = self.write(key, key.encode())
            assets[key] = dict(role=role, sha256=review[key]['sha256'], **extra)
            return key

        light = asset('light', 'lighting', **binding)
        frame = asset('view', 'camera_frame', **binding)
        actors, people = {}, {}
        for name in cast:
            face = asset(name+'Face', 'identity', character_id=name)
            look = asset(name+'Look', 'wardrobe', character_id=name)
            views = {a: asset(name+a, 'body_view', angle=a, character_id=name, look_id=look)
                     for a in ('front', 'side', 'back')}
            actors[name] = dict(face=face, look=look, views=views)
            people[name] = dict(original_identity=assets[face]['sha256'], approved_look=assets[look]['sha256'])
        shot = dict(camera='side', space_sha256='a'*64, camera_frames=[frame], actors=actors,
                    lighting_preview=light, props=[], references=assets, offscreen_cast=[],
                    narrative_cast={k: dict(biography_sha256='b'*64, revision='1', scene_intent='watch') for k in cast},
                    direction=dict(purpose='listen', camera='fixed', performance='stop', edit='hold', events=[]))
        index = dict(version=3, book_sha256='d'*64, shots={'S': shot})
        evidence = self.write('review.txt', b'synthetic observations only')
        approved = self.write('approval.json', dict(decision='approved'))
        inputs = {opening: self.write(opening, opening.encode())}
        if add_faces:
            for actor in actors.values():
                inputs[actor['face']] = review.pop(actor['face'])
        imports, mapping, audit, slots = [], [], [], []
        for n, (key, image) in enumerate(inputs.items(), 1):
            record = dict(artifact_id=f'vfa1_01990000-0000-7000-8000-{n:012x}', sha256=image['sha256'])
            receipt = self.write(key+'.json', dict(artifact=dict(record, project_id='P', media_type='image/png')))
            imports.append(dict(record, key=key, receipt=receipt))
            audit.append(dict(key=key, role='reference', source_kind='approved_image', input=image,
                              source=image, source_review=approved))
            slots.append(dict(artifact_id=record['artifact_id'], purpose=key))
            mapping.append(dict(artifact_id=record['artifact_id'], role='images', tag=f'<Picture {n}>'))
        intent = dict(id='S', book_sha256=index['book_sha256'], summary='listen', beats=[beat],
                      sound='shop', music='none', first_frame_sha256=imports[0]['sha256'], review_only=review)
        model = dict(route='h3-singularity', model='minimax-h3-ref2va', quality_profile='du-0')
        req = dict(model, project_id='P', idempotency_key='take', image_guidance='first_frame',
                   references=dict(images=slots), mode='reference_to_video', duration_seconds=5, aspect_ratio='16:9')
        quote = dict(status='validated', input_digest='sha256:'+'a'*64, reference_mapping=mapping,
                     image_guidance='first_frame', resolved_output=dict(width=1344, height=768, frames=124, fps=24),
                     runtime_readiness='operator_managed', operator_app_id='video-engine-cluster',
                     runtime_verified=False, gpu_verified=False, wake_on_task=True)
        request = compile_request(intent, req, quote, imports, index)
        quote['prompt'] = request['prompt']
        for row, slot in zip(mapping, request['references']['images']):
            row['purpose'] = slot['purpose']
        self.adapter.preflight.return_value = quote
        self.adapter.create.return_value = dict(quote, video_task_id='offline-only')
        unit = dict(shot_id='S', scene_index=self.write('index.json', index), book_sha256=index['book_sha256'],
                    prompt_intent=self.write('intent.json', intent), model=model, semantic_checks={},
                    sessions=dict(director='dir', submitter='shot', identity='reviewer'), after_compaction=True,
                    required_events=['stop'], required_references=[dict(x, basis='signed') for x in imports],
                    camera=dict(id='side', blend_sha256='a'*64, parameters={'lens':35}, checkpoints=['start']),
                    review_requirements=dict(actors=people, identity_drift=drift, turn_or_gaze=turn))
        unit['execution'] = dict(opening='listen', changes=['stop'], ending='hold')
        self.sha = self.write('basis.json', dict(project_id='P', units={'S':unit}))['sha256']
        actual, _ = gate.refs.input_slots(request)
        locks = dict(project_id='P', request_sha256=gate.refs.request_digest(request),
                     input_bindings=[dict(s, key=i['key'], sha256=i['sha256']) for s,i in zip(actual, imports)])
        docs = dict(request=request, imports=imports, audit=dict(references=audit), locks=locks,
                    prompt_preflight=quote, action=dict(initial={}, events=[dict(id='stop', requires={}, sets={}, description='stop')]),
                    camera=dict(blend_sha256='a'*64, parameters={'lens':35}, purpose='space_and_camera',
                                checkpoints=dict(start=dict(outcome='pass', observation='visible', evidence=[evidence]))))
        self.data = dict(unit='S', basis_sha256=self.sha, **{k:self.write(k+'.json',v) for k,v in docs.items()})
        self.semantics = dict(checks={}, rule_reads=[
            dict(shot_id='S', session='shot', idempotency_key='take', phase=phase, rule=gate.EXECUTION_RULE,
                 decision='stop', field='prompt', value=request['prompt'])
            for phase in ('after_compaction','before_submit')])
        self.save()
        fp = gate.load_inputs(self.packet, self.basis, self.sha)[4]['visual']
        self.semantics['execution'] = dict(reviewer='dir', fingerprint=fp, first_frame_sha256=imports[0]['sha256'],
                                           opening_ready=True, prompt_consistent=True, single_change=True, conflicts=[])
        common = dict(outcome='pass', remaining_defects=[], observation='synthetic review',
                      subject_sha256=imports[0]['sha256'], fingerprint=fp, evidence=[evidence])
        self.semantics['checks']['input_quality'] = dict(common, reviewer='dir', source_lineage=[inputs[opening]],
                                                         inspection_scale='native_pixels')
        self.semantics['checks']['identity'] = dict(common, reviewer='reviewer', artifact_id=imports[0]['artifact_id'],
            actors={k:dict(original_identity=v['original_identity'], observation='synthetic jaw',outcome='pass')
                    for k,v in people.items()})
        self.save()

    def save(self):
        self.data['semantics'] = self.write('semantics.json', self.semantics)
        self.write('packet.json', self.data)

    def submit(self):
        self.save()
        with patch.dict(os.environ, VF_CREW_LEASE_TOKEN=''):
            del os.environ['VF_CREW_LEASE_TOKEN']
            return gate.submit(self.packet, self.basis, self.sha, self.journal, self.adapter)

    def reject(self, reason):
        with self.assertRaisesRegex(gate.GateError, '^'+reason+'$'):
            self.submit()
        self.adapter.create.assert_not_called()
        self.assertFalse(self.journal.exists())

    def test_01_complete_material_reaches_offline_adapter(self):
        self.assertEqual(self.submit()['state'], 'submitted')
        self.adapter.create.assert_called_once()
        self.assertIn('rule_reads', gate.strict_load(self.journal)['review_record'])

    def test_02_only_identity_outcome_changes(self):
        gate.check(self.packet, self.basis, self.sha)
        self.semantics['checks']['identity']['outcome'] = 'fail'
        self.reject('preparation_not_passed:identity')

    def test_03_missing_identity_record(self):
        del self.semantics['checks']['identity']
        self.reject('identity_review_missing')

    def test_04_review_does_not_follow_replaced_frame(self):
        old = self.semantics['checks']['identity']
        self.build(opening='K01-replaced')
        gate.check(self.packet, self.basis, self.sha)
        self.semantics['checks']['identity'] = old
        self.reject('identity_first_frame_changed')

    def test_submitter_cannot_review(self):
        self.semantics['checks']['identity']['reviewer'] = 'shot'
        self.reject('identity_reviewer_not_independent')

    def test_single_actor_drift_needs_identity(self):
        self.build(cast=('A',), drift=True)
        del self.semantics['checks']['identity']
        self.reject('identity_review_missing')

    def test_turn_requires_reviewed_opening(self):
        self.build(cast=('A',), turn=True)
        del self.semantics['checks']['input_quality']
        self.reject('preparation_stale:input_quality')

    def test_opening_with_two_faces(self):
        self.build(add_faces=True)
        self.assertEqual(self.submit()['state'], 'submitted')

    def test_missing_person(self):
        del self.semantics['checks']['identity']['actors']['B']
        self.reject('identity_roster_mismatch')

    def test_wrong_recorded_field(self):
        self.semantics['rule_reads'][0]['value'] = 'other'
        self.reject('shot_rule_value_mismatch')

    def test_digest_is_not_reading(self):
        self.semantics['rule_reads'][0]['rule'] = 'f'*64
        self.reject('shot_rule_decision_missing')

    def test_read_again_after_compaction(self):
        self.semantics['rule_reads'].pop(0)
        self.reject('after_compaction_read_missing')

    def test_preflight_changed(self):
        self.adapter.preflight.return_value['input_digest'] = 'sha256:'+'b'*64
        self.reject('preflight_input_digest_changed')

    def test_review_only_files_required(self):
        (self.root/'light').unlink()
        self.reject('evidence_file_missing')

    def test_unapproved_keyframe(self):
        # Re-freeze the packet to isolate the approval decision from other checks.
        doc = gate.strict_load(self.root/'audit.json')
        doc['references'][0]['source_review'] = self.write('pending.json', dict(decision='candidate'))
        self.data['audit'] = self.write('audit.json', doc)
        self.save()
        fresh = gate.load_inputs(self.packet, self.basis, self.sha)[4]['visual']
        for record in self.semantics['checks'].values():
            record['fingerprint'] = fresh
        self.reject('keyframe_not_approved')

    def test_director_must_review_keyframe(self):
        self.semantics['checks']['input_quality']['reviewer'] = 'shot'
        self.reject('director_keyframe_review_missing')

    def test_different_artifact_even_when_bytes_are_same(self):
        self.semantics['checks']['identity']['artifact_id'] = 'other'
        self.reject('identity_first_frame_changed')

    def test_duplicate_sessions(self):
        basis = gate.strict_load(self.basis)
        basis['units']['S']['sessions']['submitter'] = 'reviewer'
        self.sha = self.write('basis.json', basis)['sha256']
        self.data['basis_sha256'] = self.sha
        self.reject('production_sessions_not_independent')

    def test_no_pre_submit_rule_read(self):
        self.semantics['rule_reads'].pop()
        self.reject('before_submit_read_missing')

    def test_other_shot_cannot_lend_readback(self):
        self.semantics['rule_reads'][1]['shot_id'] = 'other'
        self.reject('shot_rule_read_wrong_take')

    def test_risks_visible_before_submit(self):
        _, _, unit, docs, fp = gate.load_inputs(self.packet, self.basis, self.sha)
        result = gate.fingerprint_report(unit, {}, fp, docs['request'])
        self.assertEqual(result['observation_binding_issues'],
                         dict(input_quality='missing_observation', identity='missing_observation'))

    def test_execution_each_failure_blocks_creation(self):
        for field in ('opening_ready', 'prompt_consistent', 'single_change'):
            with self.subTest(field=field):
                self.semantics['execution'][field] = False
                self.reject('execution_failed:' + field)
                self.semantics['execution'][field] = True

    def test_execution_unresolved_despite_pass(self):
        self.semantics['execution']['conflicts'] = ['已提前完成']
        self.reject('execution_unresolved')

    def test_execution_missing_rule_after_compaction(self):
        self.semantics['rule_reads'][0]['rule'] = '只读了创作方法'
        self.reject('execution_rule_missing')

    def test_conflict_still_blocks_despite_three_positive_answers(self):
        for prompt in ('唇保持合拢，吸气准备接话', '先有眼球向右下的运动，头微低。核对完毕才抬眼'):
            with self.subTest(prompt=prompt):
                self.build(beat=prompt)
                self.reject('execution_conflict:' + next(gate.execution_conflicts(prompt)))

    def test_execution_hides_no_open_defects(self):
        self.semantics['checks']['acting'] = dict(outcome='pass', remaining_defects=['仍有抢话风险'])
        self.reject('execution_unresolved')

    def test_execution_conflict_patterns(self):
        for prompt in ('双唇轻合，吸气准备接话', '先低头，再抬眼', '手指滑动，停住，向前探'):
            self.assertTrue(list(gate.execution_conflicts(prompt)))
        self.assertFalse(list(gate.execution_conflicts('低头起幅，闭口，只抬眼一次')))
