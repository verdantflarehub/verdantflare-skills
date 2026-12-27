"""Fault injection exercises submission effects, not just validation booleans."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import production_gate as gate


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


class Adapter:
    def __init__(self):
        self.sent = []
        self.recovered = []
        self.on_preflight = lambda: None
        self.fail_create = False

    def preflight(self, request):
        self.on_preflight()

    def create(self, request):
        self.sent.append(request)
        if self.fail_create:
            raise TimeoutError('mock lost acknowledgement')
        return {'video_task_id': 'mock-one'}

    def recover(self, record):
        self.recovered.append(record)
        return {'recovered': record['state']}


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.adapter = Adapter()
        self.evidence = self.write('evidence.txt', b'synthetic test evidence; not actual viewing')
        approved = self.write('approved.json', {'decision': 'approved'})
        self.imports, self.audit = [], {'references': []}
        for key in ('face', 'look_back', 'camera', 'front', 'side', 'back', 'camera_mid', 'camera_end'):
            image = self.write(key + '.bin', key.encode())
            receipt = self.write(key + '-receipt.json', {'artifact': {'project_id': 'fixture-project',
                                 'artifact_id': 'art_' + key, 'sha256': image['sha256']}})
            self.imports.append({'key': key, 'artifact_id': 'art_' + key, 'sha256': image['sha256'], 'receipt': receipt})
            self.audit['references'].append({'key': key, 'role': 'camera' if key == 'camera' else key,
                'source_kind': 'blender_camera' if key == 'camera' else 'approved_image',
                'input': image, 'source': image, 'source_review': approved})
        self.request = {'project_id': 'fixture-project', 'idempotency_key': 'fixture-1',
            'route': 'h3-fasth3', 'model': 'minimax-h3-ref2va', 'quality_profile': 'fasth3-nvfp4',
            'prompt': 'Synthetic actor contacts, pushes, then releases. Not a real media request.',
            'references': {'images': [{'artifact_id': x['artifact_id'], 'purpose': x['key']} for x in self.imports]}}
        required = [{**x, 'basis': 'fixture-baseline'} for x in self.imports]
        self.unit = {'required_references': required,
            'model': {k: self.request[k] for k in ('route', 'model', 'quality_profile')},
            'provenance': {'camera': 'blender_camera'},
            'required_events': ['contact', 'push', 'release'],
            'event_order': [['contact', 'push'], ['push', 'release']],
            'final_state': {'contact': False},
            'camera': {'blend_sha256': 'a' * 64, 'parameters': {'lens': 35},
                'checkpoints': ['start', 'contact', 'end'], 'moving': True},
            'semantic_checks': {'listener': 'visual', 'action': 'visual', 'identity': 'visual'}}
        self.basis = {'project_id': 'fixture-project', 'units': {'u1': self.unit}}
        self.unit['review_requirements'] = {'contact_shot': False, 'join_required': False,
            'actors': {'A': {'original_identity': self.imports[0]['sha256'], 'approved_look': self.imports[1]['sha256']}}}
        camera_id = 'C1'
        self.unit['camera']['id'] = camera_id
        expected = {row['key']: {'sha256': row['sha256']} for row in self.imports}
        expected['face'].update(role='identity', character_id='A')
        expected['look_back'].update(role='wardrobe', character_id='A')
        self.views = {a: a for a in ('front', 'side', 'back')}
        for angle in self.views:
            expected[angle].update(role='body_view', character_id='A', look_id='look_back', angle=angle)
        frames = ['camera', 'camera_mid', 'camera_end']
        for key in frames:
            expected[key].update(role='camera_frame', camera_id=camera_id, space_sha256='a'*64)
        self.shot = {'actors': {'A': {'face': 'face', 'look': 'look_back', 'views': self.views}},
                     'camera': camera_id, 'space_sha256': 'a'*64, 'camera_frames': frames,
                     'props': [], 'references': expected}
        self.index = {'version': 2, 'book_sha256': 'b'*64, 'shots': {'S1': self.shot}}
        self.unit.update(shot_id='S1', book_sha256='b'*64, scene_index=self.write('index.json', self.index))
        self.camera = {'blend_sha256': 'a' * 64, 'parameters': {'lens': 35}, 'purpose': 'space_and_camera',
            'path_reviewed': True, 'preview': self.evidence,
            'checkpoints': {k: {'outcome': 'pass', 'observation': 'Synthetic unobstructed projection.',
                'evidence': [self.evidence]} for k in ('start', 'contact', 'end')}}
        self.action = {'initial': {'contact': False, 'hand': 'free'}, 'events': [
            {'id': 'contact', 'requires': {'hand': 'free'}, 'sets': {'contact': True}, 'description': 'Palm contacts sleeve.'},
            {'id': 'push', 'after': ['contact'], 'requires': {'contact': True}, 'sets': {'pushed': True}, 'description': 'Short impulse.'},
            {'id': 'release', 'after': ['push'], 'requires': {'pushed': True}, 'sets': {'contact': False}, 'description': 'Hands release.'}]}
        self.locks = {'project_id': 'fixture-project', 'required_references': required}
        self.packet = {'unit': 'u1'}
        self.freeze()

    def write(self, name, value):
        path = self.base / name
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode())
        return {'path': name, 'sha256': gate.refs.digest(path)}

    def freeze(self, semantics=True):
        self.basis_spec = self.write('basis.json', self.basis)
        self.basis_sha = self.basis_spec['sha256']
        self.packet['basis_sha256'] = self.basis_sha
        self.locks['request_sha256'] = gate.refs.request_digest(self.request)
        by_id = {x['artifact_id']: x for x in self.imports}
        slots, _ = gate.refs.input_slots(self.request)
        self.locks['input_bindings'] = [{**x, 'key': by_id[x['artifact_id']]['key'],
            'sha256': by_id[x['artifact_id']]['sha256']} for x in slots]
        for key in ('request', 'imports', 'audit', 'locks', 'action', 'camera'):
            self.packet[key] = self.write(key + '.json', getattr(self, key))
        if 'semantics' not in self.packet:
            self.packet['semantics'] = self.write('semantics.json', {'checks': {}})
        self.write('packet.json', self.packet)
        fingerprints = gate.load_inputs(self.base/'packet.json', self.base/'basis.json', self.basis_sha)[4]
        if semantics:
            self.semantics = {'checks': {k: {'fingerprint': fingerprints[d], 'outcome': 'pass',
                'observation': 'Synthetic fixture judgment; no real perception claimed.',
                'reviewer': 'test-fixture', 'evidence': [self.evidence]}
                for k, d in self.unit['semantic_checks'].items()}}
            self.packet['semantics'] = self.write('semantics.json', self.semantics)
            self.write('packet.json', self.packet)
        return fingerprints

    def submit(self):
        return gate.submit(self.base/'packet.json', self.base/'basis.json', self.basis_sha,
                           self.base/'journal.json', self.adapter)

    def rejects(self, code):
        with self.assertRaisesRegex(gate.GateError, code):
            self.submit()
        self.assertEqual(self.adapter.sent, [])
        self.assertFalse((self.base/'journal.json').exists())

    def test_legacy_mcp_accepts_recovery_only(self):
        for cls in (gate.MCPAdapter, gate.ImageMCPAdapter):
            with self.subTest(adapter=cls.__name__):
                self.adapter = cls.__new__(cls)
                with self.assertRaisesRegex(gate.GateError, 'new_shots_require_crew_shot_gate'):
                    self.submit()
                self.assertFalse((self.base/'journal.json').exists())
                self.adapter.recover = lambda old: old['task_id']
                self.write('journal.json', {'task_id': 'old'})
                self.assertEqual(self.submit(), 'old')
                (self.base/'journal.json').unlink()

    def test_missing_view_in_both_request_and_local_requirements(self):
        self.unit['required_references'] = [r for r in self.imports if r['key'] != 'back']
        self.unit['required_references'] = [{**r, 'basis': 'fixture'} for r in self.unit['required_references']]
        self.imports = [r for r in self.imports if r['key'] != 'back']
        self.request['references']['images'] = [r for r in self.request['references']['images'] if r['purpose'] != 'back']
        self.freeze()
        self.rejects('shot_image_missing_or_changed:back')

    def test_wrong_actor_camera_and_missing_index(self):
        for key, field, value in [('side', 'character_id', 'B'), ('camera', 'camera_id', 'C2')]:
            with self.subTest(key=key):
                index = copy.deepcopy(self.index)
                index['shots']['S1']['references'][key][field] = value
                self.unit['scene_index'] = self.write('index.json', index)
                self.freeze()
                self.rejects('shot_asset_binding')
        self.unit.pop('scene_index')
        self.freeze()
        self.rejects('scene_index_required')

    def test_image_fields_enforce_same_inputs_and_refuse_mask_as_body_view(self):
        ids = [x['artifact_id'] for x in self.imports]
        self.request.pop('references')
        self.request.update(source_artifact_id=ids[0], reference_artifact_ids=ids[1:])
        self.freeze()
        gate.check(self.base/'packet.json', self.base/'basis.json', self.basis_sha)
        self.request['reference_artifact_ids'].remove('art_back')
        self.request['mask_artifact_id'] = 'art_back'
        self.freeze()
        self.rejects('shot_image_missing_or_changed:back')

    def test_wrong_project_in_actual_import_receipt(self):
        self.imports[0]['receipt'] = self.write('other-project.json', {'artifact': {
            'project_id': 'other', 'artifact_id': 'art_face', 'sha256': self.imports[0]['sha256']}})
        self.freeze()
        self.rejects('shot_import_receipt_mismatch:face')

    def test_image_adapter_capacity_and_exact_create(self):
        adapter = gate.ImageMCPAdapter.__new__(gate.ImageMCPAdapter)
        calls = []
        caps = {'engine': 'studio-fixture', 'model': 'm', 'enabled': True, 'limits': {'max_reference_images': 1}}
        def call(tool, args):
            calls.append((tool, args))
            return {'engines': [caps]} if tool == 'image.capabilities' else {'task_id': 'fixture'}
        adapter.call = call
        saved = {'name': 'image.edit', 'arguments': {'engine': 'studio-fixture', 'model': 'm',
                 'source_artifact_id': 'base', 'reference_artifact_ids': ['back']}}
        with self.assertRaisesRegex(gate.GateError, 'capacity'):
            adapter.preflight(saved)
        self.assertEqual(len(calls), 1)
        caps['limits']['max_reference_images'] = 2
        adapter.preflight(saved)
        self.assertEqual(adapter.create(saved)['task_id'], 'fixture')
        self.assertEqual(calls[-1], ('image.edit', saved['arguments']))

    def test_candidate_wardrobe_requires_same_three_view_comparison(self):
        report = self.output_review()
        del report['visual_review']['checks']['A/wardrobe']['reference_views']['back']
        self.write('output.json', report)
        with self.assertRaisesRegex(gate.GateError, 'candidate_wardrobe_comparison_missing'):
            gate.adopt(self.base/'output.json', self.base/'selection.json', self.selection['sha256'])

    def test_positive_exact_request_submitted_once_and_recovered(self):
        self.submit()
        self.submit()
        self.assertEqual(self.adapter.sent, [self.request])
        self.assertEqual(len(self.adapter.recovered), 1)

    def prepare_quality_contact(self):
        self.request['image_guidance'] = 'first_frame'
        self.unit['preparation_requirements'] = {'contact_parts': ['near_palm', 'far_palm']}
        fp = self.freeze()['visual']
        common = {'fingerprint': fp, 'outcome': 'pass', 'reviewer': 'test-fixture',
                  'observation': 'Synthetic explicit judgment, not image perception.',
                  'remaining_defects': [], 'evidence': [self.evidence]}
        self.semantics['checks']['input_quality'] = {**common,
            'subject_sha256': self.imports[0]['sha256'], 'inspection_scale': 'native_pixels',
            'source_lineage': [self.audit['references'][0]['input']]}
        self.semantics['checks']['contact_visibility'] = {**common,
            'parts': {name: {'outcome': 'pass', 'evidence_kind': 'photographic_contact',
                'observation': 'Synthetic arm-to-palm chain visible.', 'region': [1, 2, 3, 4],
                'evidence': [self.evidence]} for name in ('near_palm', 'far_palm')}}
        self.save_semantics()

    def save_semantics(self):
        self.packet['semantics'] = self.write('semantics.json', self.semantics)
        self.write('packet.json', self.packet)

    def test_quality_missing_blocks_create_and_preflight(self):
        self.request['image_guidance'] = 'first_frame'
        self.freeze()
        self.adapter.on_preflight = lambda: self.fail('Must fail before remote preflight')
        self.rejects('preparation_stale:input_quality')

    def test_quality_known_defects_cannot_be_overridden_by_pass(self):
        self.prepare_quality_contact()
        self.semantics['checks']['input_quality']['remaining_defects'] = ['Muddy source fabric']
        self.save_semantics()
        self.rejects('preparation_defects:input_quality')

    def test_quality_observation_cannot_refer_to_another_input(self):
        self.prepare_quality_contact()
        self.semantics['checks']['input_quality']['subject_sha256'] = self.imports[1]['sha256']
        self.save_semantics()
        self.rejects('quality_wrong_input')

    def test_cylinder_cannot_prove_far_palm_even_with_pass(self):
        self.prepare_quality_contact()
        self.semantics['checks']['contact_visibility']['parts']['far_palm']['evidence_kind'] = 'cylinder_occupancy'
        self.save_semantics()
        self.rejects('contact_evidence_kind:far_palm')

    def test_occluded_required_palm_blocks_submission(self):
        self.prepare_quality_contact()
        self.semantics['checks']['contact_visibility']['parts']['far_palm']['outcome'] = 'unknown'
        self.save_semantics()
        self.rejects('contact_part_unverified:far_palm')

    def test_required_contact_scope_cannot_be_deleted_from_packet(self):
        self.prepare_quality_contact()
        del self.semantics['checks']['contact_visibility']['parts']['far_palm']
        self.save_semantics()
        self.rejects('contact_part_unverified:far_palm')

    def test_quality_contact_pass_and_existing_job_recovery(self):
        self.prepare_quality_contact()
        self.submit()
        self.semantics['checks'].clear()
        self.save_semantics()
        self.submit()  # A submitted job remains recoverable despite newer preparation failure.
        self.assertEqual(len(self.adapter.sent), 1)
        self.assertEqual(len(self.adapter.recovered), 1)

    def test_negative_01_remove_back_and_local_requirement(self):
        self.imports = [x for x in self.imports if x['key'] != 'look_back']
        self.audit['references'] = [x for x in self.audit['references'] if x['key'] != 'look_back']
        self.request['references']['images'].pop(1)
        self.locks['required_references'] = [x for x in self.locks['required_references'] if x['key'] != 'look_back']
        self.freeze()
        self.rejects('fixed reference missing')

    def test_negative_02_modify_prompt_model_or_image_after_check(self):
        for mode in ('prompt', 'model', 'pixels'):
            with self.subTest(mode=mode):
                original = (self.base/'request.json').read_bytes()
                image = (self.base/'face.bin').read_bytes()
                def mutate():
                    if mode == 'pixels':
                        (self.base/'face.bin').write_bytes(b'changed')
                    else:
                        request = copy.deepcopy(self.request)
                        request[mode] = 'changed'
                        self.write('request.json', request)
                self.adapter.on_preflight = mutate
                self.rejects('digest_mismatch|reference_provenance_check')
                (self.base/'request.json').write_bytes(original)
                (self.base/'face.bin').write_bytes(image)

    def test_negative_02_refrozen_request_does_not_reuse_old_semantics(self):
        self.request['prompt'] += ' changed movement'
        self.freeze(semantics=False)
        self.rejects('semantic_stale')

    def test_negative_03_proxy_relabel_and_positive_camera_only(self):
        self.submit()  # Pure camera preview is valid.
        (self.base/'journal.json').unlink()
        self.adapter.sent.clear()
        self.unit['provenance']['camera'] = 'blender_actor_proxy'
        self.audit['references'][2]['source_kind'] = 'blender_camera'
        self.freeze()
        self.rejects('provenance_relabel')
        self.audit['references'][2].update(source_kind='blender_actor_proxy', role='performance')
        self.freeze()
        self.rejects('proxy_not_performance')

    def test_negative_04_generic_listener_semantic_failure(self):
        # A content reviewer rejects the text; this tests enforcement, not NLP.
        self.semantics['checks']['listener'].update(outcome='fail', observation='Only says shocked; no listener action after line.')
        self.packet['semantics'] = self.write('semantics.json', self.semantics)
        self.write('packet.json', self.packet)
        self.rejects('semantic_not_passed:listener')

    def test_negative_07_same_defect_needs_method_change(self):
        self.unit['repeat_defect'] = 'stiff contact'
        self.request['seed'] = 2
        self.freeze()
        self.rejects('semantic_stale:method_change')

    def test_negative_08_unknown_submission_never_creates_again(self):
        self.adapter.fail_create = True
        with self.assertRaises(TimeoutError):
            self.submit()
        (self.base/'face.bin').unlink()  # Broken preparation must not block old-task recovery.
        self.submit()
        self.assertEqual(len(self.adapter.sent), 1)
        self.assertEqual(self.adapter.recovered[0]['state'], 'submission_unknown')

    def test_negative_09_camera_missing_contact_or_changed_lens(self):
        self.camera['checkpoints'].pop('contact')
        self.freeze()
        self.rejects('camera_checkpoint_missing')
        self.camera['checkpoints']['contact'] = self.camera['checkpoints']['start']
        self.camera['parameters']['lens'] = 50
        self.freeze()
        self.rejects('camera_parameters_changed')

    def action_fixture(self, initial, events, order):
        self.action = {'initial': initial, 'events': events}
        self.unit['required_events'] = [x['id'] for x in events]
        self.unit['event_order'] = order
        self.unit['final_state'] = {}

    def test_negative_10_rope_break_without_cut(self):
        self.unit['required_events'] += ['blade_contact', 'draw_cut', 'break']
        self.freeze()
        self.rejects('required_event_missing')

    def test_negative_11_takeoff_water_swim_and_hit(self):
        cases = [
            ('jump', {'support': 'deck'}, {'support': 'air'}),
            ('splash', {'water_contact': False}, {'water_contact': True}),
            ('swim', {'left_hand': 'seal'}, {'left_hand': 'free'}),
            ('hit_reaction', {'hit': False}, {'hit': True})]
        for key, initial, needs in cases:
            with self.subTest(action=key):
                self.action_fixture(initial, [{'id': key, 'requires': needs, 'sets': {}, 'description': key}], [])
                self.freeze()
                self.rejects('event_precondition_conflict')

    def test_positive_soundtrack_only_keeps_visual_fingerprint(self):
        visual = self.freeze()['visual']
        self.packet['soundtrack'] = self.write('sound.bin', b'new soundtrack')
        self.unit['semantic_checks']['sound'] = 'sound'
        # Adding a new requirement changes basis, so establish it before comparison.
        old = self.freeze()
        identity_review = copy.deepcopy(self.semantics['checks']['identity'])
        self.packet['soundtrack'] = self.write('sound.bin', b'different soundtrack')
        new = self.freeze()
        self.assertEqual(old['visual'], new['visual'])
        self.assertNotEqual(old['sound'], new['sound'])
        self.assertEqual(identity_review, self.semantics['checks']['identity'])
        self.submit()

    def output_review(self):
        candidate = self.write('candidate.bin', b'synthetic video')
        request = self.packet['request']
        current = self.write('current.json', {'status': 'approved_video', 'task_id': 'mock-one', 'candidate_sha256': candidate['sha256'],
                                             'request_sha256': request['sha256']})
        actor = {'original_identity': self.audit['references'][0]['source'],
                 'approved_look': self.audit['references'][1]['source']}
        checks = {}
        for key in ('space', 'props', 'action', 'A/identity', 'A/wardrobe'):
            checks[key] = {'outcome': 'pass', 'observation': 'Synthetic test observation',
                           'evidence': [self.evidence], 'source_frames': [0, 1, 2]}
        checks['A/identity']['comparison'] = {**actor, 'candidate': candidate}
        v = {'candidate': candidate, 'request': request, 'current_review': current, 'actors': {'A': actor},
             'contact_shot': False, 'join_required': False, 'media_kind': 'video', 'playback_reviewed': True, 'checks': checks}
        checks['A/wardrobe']['reference_views'] = {k: self.shot['references'][k]['sha256'] for k in self.views}
        checks['space']['camera_frames'] = [self.shot['references'][k]['sha256'] for k in self.shot['camera_frames']]
        origin = self.write('origin.json', {'state': 'submitted', 'shot_inputs_checked': True, 'task_id': 'mock-one', 'basis_sha256': self.basis_sha,
                                           'request_sha256': gate.refs.request_digest(self.request)})
        report = {'visual_review': v, 'request_sha256': request['sha256'], 'basis': self.basis_spec, 'origin_journal': origin,
            'image_quality': {'candidate_sha256': candidate['sha256'], 'outcome': 'pass', 'remaining_defects': [],
                'inspection_scale': 'native_and_delivery', 'reviewer': 'test-fixture',
                'observation': 'Synthetic fixture; no real quality claim.', 'evidence': [self.evidence]},
            'unit': 'u1', 'playback': {kind: {'kind': 'observed_' + kind, 'coverage': 'complete_original_speed',
                'candidate_sha256': candidate['sha256'], 'outcome': 'pass', 'reviewer': 'test-fixture',
                'observation': 'Synthetic fixture only', 'evidence': self.evidence} for kind in ('audio', 'video')},
            'observed_events': {key: {'frame': n, 'observation': key, 'evidence': self.evidence}
                                for n, key in enumerate(self.unit['required_events'])}}
        self.write('output.json', report)
        self.selection = self.write('selection.json', {'takes': {}, 'basis_sha256': self.basis_sha})
        return report

    def adopt(self):
        return gate.adopt(self.base/'output.json', self.base/'selection.json', self.selection['sha256'])

    def test_negative_05_static_approval_or_rejected_cannot_adopt(self):
        report = self.output_review()
        for status in ('approved_static_only', 'rejected', 'candidate'):
            current = gate.strict_load(self.base/'current.json')
            current['status'] = status
            report['visual_review']['current_review'] = self.write('current.json', current)
            self.write('output.json', report)
            with self.assertRaises(gate.GateError):
                self.adopt()
            self.assertEqual(gate.refs.digest(self.base/'selection.json'), self.selection['sha256'])

    def test_negative_06_player_log_is_not_observed_playback(self):
        report = self.output_review()
        report['playback']['video']['kind'] = 'player_started'
        self.write('output.json', report)
        with self.assertRaisesRegex(gate.GateError, 'playback_modality'):
            self.adopt()

    def test_output_motion_approval_does_not_clear_dirty_image(self):
        report = self.output_review()
        report['image_quality']['remaining_defects'] = ['Texture blotches remain']
        self.write('output.json', report)
        with self.assertRaisesRegex(gate.GateError, 'output_quality_not_passed'):
            self.adopt()
        self.assertEqual(gate.refs.digest(self.base/'selection.json'), self.selection['sha256'])

    def test_output_quality_requires_current_candidate(self):
        report = self.output_review()
        report['image_quality']['candidate_sha256'] = '0' * 64
        self.write('output.json', report)
        with self.assertRaisesRegex(gate.GateError, 'output_quality_wrong_candidate'):
            self.adopt()
        self.assertEqual(gate.refs.digest(self.base/'selection.json'), self.selection['sha256'])

    def test_workprint_cannot_overwrite_approved_take_and_must_keep_release(self):
        report = self.output_review()
        candidate = report['visual_review']['candidate']['sha256']
        report['cut_decision'] = {'source': candidate, 'source_frames': 25, 'source_fps': 24,
                                  'timeline_fps': 24, 'in': 0, 'out': 24, 'speed': 1}
        current = gate.strict_load(self.base/'current.json')
        current['status'] = 'candidate'
        report['visual_review']['current_review'] = self.write('current.json', current)
        self.selection = self.write('selection.json', {'takes': {'u1': 'previous'},
                                                       'basis_sha256': self.basis_sha})
        self.write('output.json', report)
        gate.adopt(self.base/'output.json', self.base/'selection.json', self.selection['sha256'],
                   purpose='workprint')
        selected = gate.strict_load(self.base/'selection.json')
        self.assertEqual(selected['takes']['u1'], 'previous')
        self.assertEqual(selected['working_takes']['u1']['status'], 'workprint')
        report['cut_decision']['out'] = report['observed_events']['release']['frame']
        self.write('output.json', report)
        baseline = gate.refs.digest(self.base/'selection.json')
        with self.assertRaisesRegex(gate.GateError, 'invalid_adopted_interval'):
            gate.adopt(self.base/'output.json', self.base/'selection.json', baseline,
                       purpose='workprint')
        self.assertEqual(gate.refs.digest(self.base/'selection.json'), baseline)

    def test_formal_cut_uses_versioned_human_decisions(self):
        report = self.output_review()
        source = report['visual_review']['candidate']['sha256']
        cut = {'source': source, 'source_frames': 25, 'source_fps': 24,
               'timeline_fps': 24, 'in': 0, 'out': 24, 'speed': 1}
        report['cut_decision'] = cut
        current = gate.strict_load(self.base/'current.json')
        uid = '10000000-0000-7000-8000-000000000001'
        event_refs, records = [], []
        for dim in ('wardrobe', 'video', 'audio', 'cut'):
            event = {'id': dim, 'dimension': dim, 'kind': 'human_decision', 'note': 'test only',
                     'decision': 'approved', 'quote': '同意这个维度', 'purpose': 'approved_video', 'scope': 'u1', 'source': 'fixture',
                     'adoption': {'unit': 'u1', 'basis_sha256': self.basis_sha,
                                  'decision_sha256': gate.refs.request_digest(cut)},
                     'materials': [{'file_id': uid, 'revision_id': uid, 'sha256': source}]}
            event_refs.append(self.write(dim + '.json', event))
            marker, body = gate.render_event(event)
            records.append(marker + '\n' + body + '\n<!-- vf-review-end:' + dim + ' -->')
        approval = {'review_document': self.write('book.md', '\n'.join(records).encode()),
                    'events': event_refs[:1]}
        current['cut_approval'] = approval
        report['visual_review']['current_review'] = self.write('current.json', current)
        self.write('output.json', report)
        with self.assertRaisesRegex(gate.GateError, 'dimension_missing'):
            self.adopt()
        approval['events'] = event_refs
        report['visual_review']['current_review'] = self.write('current.json', current)
        cut['out'] = 23
        self.write('output.json', report)
        with self.assertRaisesRegex(gate.GateError, 'cut_or_basis_changed'):
            self.adopt()
        cut['out'] = 24
        self.write('output.json', report)
        # A correction on another fixed take still withdraws the old cut decision.
        correction = dict(event, id='use-b', supersedes='cut', quote='剪点改用B',
                          materials=[dict(event['materials'][0], sha256='b' * 64)])
        marker, body = gate.render_event(correction)
        updated_book = records + [marker + '\n' + body + '\n<!-- vf-review-end:use-b -->']
        approval['review_document'] = self.write('book.md', '\n'.join(updated_book).encode())
        report['visual_review']['current_review'] = self.write('current.json', current)
        self.write('output.json', report)
        with self.assertRaisesRegex(gate.GateError, 'superseded'):
            self.adopt()
        self.assertEqual(gate.refs.digest(self.base/'selection.json'), self.selection['sha256'])

        # The correction changes only the cut. Keep the other three approvals
        # when the reviewer explicitly selects the original take again.
        restored = dict(event, id='use-a-again', supersedes='use-b', quote='剪点改回A')
        marker, body = gate.render_event(restored)
        updated_book.append(marker + '\n' + body + '\n<!-- vf-review-end:use-a-again -->')
        approval['review_document'] = self.write('book.md', '\n'.join(updated_book).encode())
        approval['events'] = event_refs[:-1] + [self.write('restored.json', restored)]
        report['visual_review']['current_review'] = self.write('current.json', current)
        self.write('output.json', report)
        self.assertTrue(self.adopt()['selection_updated'])

    def test_positive_adopt_retains_previous_manifest_and_no_render_claim(self):
        self.output_review()
        result = self.adopt()
        self.assertTrue(result['selection_updated'])
        self.assertFalse(result['film_rendered'])
        self.assertEqual(len(list(self.base.glob('selection.json.*.bak'))), 1)
        with self.assertRaisesRegex(gate.GateError, 'selection_changed'):
            self.adopt()

    def test_negative_observed_events_out_of_order(self):
        report = self.output_review()
        report['observed_events']['release']['frame'] = 0
        self.write('output.json', report)
        with self.assertRaisesRegex(gate.GateError, 'observed_event_order'):
            self.adopt()

    def test_strict_json_duplicate_key(self):
        (self.base/'packet.json').write_text('{"unit":"a","unit":"b"}')
        self.rejects('duplicate_json_key')

    def test_negative_seed_only_even_with_claimed_method_review(self):
        self.unit['repeat_defect'] = 'stiff contact'
        self.unit['previous_core_sha256'] = gate.refs.request_digest({k: v for k, v in self.request.items()
            if k not in {'seed', 'idempotency_key', 'title'}})
        self.request['seed'] = 88
        self.freeze()
        self.rejects('seed_only_retry')

    def test_negative_adoption_cannot_weaken_upstream_basis(self):
        report = self.output_review()
        self.basis['units']['u1']['required_events'] = []
        report['basis'] = self.write('basis.json', self.basis)
        self.write('output.json', report)
        with self.assertRaisesRegex(gate.GateError, 'selection_basis_mismatch'):
            self.adopt()

    def test_negative_candidate_wrong_task(self):
        report = self.output_review()
        current = gate.strict_load(self.base/'current.json')
        current['task_id'] = 'another-task'
        report['visual_review']['current_review'] = self.write('current.json', current)
        self.write('output.json', report)
        with self.assertRaisesRegex(gate.GateError, 'candidate_task_mismatch'):
            self.adopt()

    def mcp_adapter(self, quote):
        calls = []
        inventory = {'create_tool': 'video.create', 'tools': ['video.create', 'video.preflight'],
                     'capabilities': {'mock': True}}
        def call(config, tool, args):
            calls.append((tool, copy.deepcopy(args)))
            return quote if tool == 'video.preflight' else {'video_task_id': 'mock-one'}
        adapter = gate.MCPAdapter.__new__(gate.MCPAdapter)
        adapter.config = None
        adapter.inventory = None
        adapter.client = SimpleNamespace(check_mcp_tools=lambda config: inventory,
            select_route=lambda *args: ('h3-fasth3', 'minimax-h3-ref2va', {}),
            validate_capability=lambda request, selected: None,
            validate_tool=lambda inventory, tool, args: None, call_mcp_tool=call)
        return adapter, calls, inventory

    def test_adapter_sends_frozen_create_and_strips_creation_metadata(self):
        adapter, calls, inventory = self.mcp_adapter({'can_submit': True})
        self.request['title'] = '保护推送验证'
        def validate(inv, tool, args):
            if tool == 'video.preflight':
                self.assertNotIn('title', args)
                self.assertNotIn('idempotency_key', args)
            else:
                self.assertEqual(args['title'], '保护推送验证')
        adapter.client.validate_tool = validate
        adapter.preflight(self.request)
        adapter.create(self.request)
        self.assertEqual(calls, [('video.preflight', {k: v for k, v in self.request.items()
                               if k not in {'idempotency_key', 'title'}}), ('video.create', self.request)])

    def test_adapter_blocks_unknown_readiness_and_missing_tool(self):
        for quote in ({'can_submit': False}, {}):
            adapter, calls, inventory = self.mcp_adapter(quote)
            with self.assertRaisesRegex(gate.GateError, 'service_preflight_not_ready'):
                adapter.preflight(self.request)
            self.assertEqual([x[0] for x in calls], ['video.preflight'])
            with self.assertRaisesRegex(gate.GateError, 'preflight_required'):
                adapter.create(self.request)
        adapter, calls, inventory = self.mcp_adapter({'can_submit': True})
        inventory['tools'].remove('video.preflight')
        with self.assertRaisesRegex(gate.GateError, 'registered_preflight_missing'):
            adapter.preflight(self.request)
        self.assertEqual(calls, [])

    def test_adapter_accepts_local_h3_native_preflight_but_rejects_false_or_incomplete(self):
        self.request.update(route='h3-fasth3', model='minimax-h3-ref2va', image_guidance='first_frame')
        quote = {'status': 'validated', 'input_digest': 'sha256:' + 'a' * 64,
                 'resolved_output': {'frames': 107, 'width': 768, 'height': 1344},
                 'prompt': self.request['prompt'], 'image_guidance': 'first_frame'}
        adapter, calls, _ = self.mcp_adapter(quote)
        adapter.preflight(self.request)
        adapter.create(self.request)
        self.assertEqual(calls[-1][0], 'video.create')
        for invalid in ({**quote, 'can_submit': False}, {**quote, 'status': 'queued'},
                        {**quote, 'resolved_output': {}}, {**quote, 'prompt': 'different'},
                        {**quote, 'error': 'not ready'}):
            adapter, calls, _ = self.mcp_adapter(invalid)
            with self.assertRaisesRegex(gate.GateError, 'service_preflight_not_ready'):
                adapter.preflight(self.request)
            self.assertEqual(len(calls), 1)
        self.request['route'] = 'fal'
        adapter, _, _ = self.mcp_adapter(quote)
        with self.assertRaisesRegex(gate.GateError, 'service_preflight_not_ready'):
            adapter.preflight(self.request)

    def test_adapter_cannot_send_changed_request_or_reuse_admission(self):
        adapter, calls, inventory = self.mcp_adapter({'can_submit': True})
        adapter.preflight(self.request)
        changed = {**self.request, 'prompt': 'changed'}
        with self.assertRaisesRegex(gate.GateError, 'preflight_required'):
            adapter.create(changed)
        adapter.create(self.request)
        with self.assertRaisesRegex(gate.GateError, 'preflight_required'):
            adapter.create(self.request)
        self.assertEqual(len([x for x in calls if x[0] == 'video.create']), 1)

    def test_adoption_cannot_drop_actor_or_substitute_identity(self):
        report = self.output_review()
        report['visual_review']['actors']['A']['original_identity'] = self.audit['references'][1]['source']
        self.write('output.json', report)
        with self.assertRaisesRegex(gate.GateError, 'output_actor_baseline_changed'):
            self.adopt()


class RecoveryCommandTests(unittest.TestCase):
    def test_cli_reads_only_original_task(self):
        from contextlib import redirect_stdout
        from unittest.mock import Mock, patch
        import io
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'journal.json'
            argv = ['gate', 'submit-video', '--packet', 'unused', '--basis', 'unused',
                    '--basis-sha256', 'old', '--client', 'unused', '--journal', str(path)]
            adapter = gate.MCPAdapter.__new__(gate.MCPAdapter)
            adapter.config, adapter.client = {}, Mock()
            adapter.client.mcp_status.return_value = {'video_task_id': 'old', 'status': 'running'}
            for old, code in (({'task_id':'old'}, 0), ({}, 2)):
                path.write_text(json.dumps(old))
                output = io.StringIO()
                with patch.object(sys, 'argv', argv), patch.object(gate, 'MCPAdapter', return_value=adapter), redirect_stdout(output):
                    self.assertEqual(gate.main(), code)
                self.assertEqual(json.loads(output.getvalue())['state'], 'recovered' if old else 'reconciliation_required')
                self.assertEqual(json.loads(path.read_text()), old)
            adapter.client.mcp_status.assert_called_once_with({}, 'old')
            adapter.client.call_mcp_tool.assert_not_called()

    def test_wrong_or_unavailable_original(self):
        old = {'task_id':'old'}
        with self.assertRaises(gate.GateError):
            gate.recover_status(old, lambda _: {'task_id':'other','status':'done'}, 'task_id')
        def unavailable(task):
            raise OSError('private')
        self.assertEqual(gate.recover_status(old, unavailable, 'task_id')['state'], 'reconciliation_required')


if __name__ == '__main__':
    unittest.main()
