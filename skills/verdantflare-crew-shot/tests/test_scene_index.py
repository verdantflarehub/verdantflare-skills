import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import production_gate as gate


class SceneIndexTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.binding = {'camera_id': 'aft', 'space_sha256': 'a' * 64}
        self.biography = {'biography_sha256': 'b' * 64, 'revision': 'v1', 'scene_intent': 'warn crew'}
        self.shot = {'camera': 'aft', 'space_sha256': 'a' * 64, 'camera_frames': ['view'],
                     'actors': {}, 'props': [], 'offscreen_cast': ['caller'],
                     'narrative_cast': {'caller': self.biography}, 'lighting_preview': 'light',
                     'references': {'view': dict(role='camera_frame', sha256='c' * 64, **self.binding),
                                    'light': dict(role='lighting', sha256='d' * 64, **self.binding)}}
        self.index = {'version': 3, 'book_sha256': 'e' * 64, 'shots': {'deck': self.shot}}
        self.unit = {'book_sha256': 'e' * 64, 'shot_id': 'deck', 'review_requirements': {'actors': {}},
                     'camera': {'blend_sha256': 'a' * 64, 'id': 'aft'}}

    def review(self):
        path = self.root / 'index.json'
        path.write_text(json.dumps(self.index))
        self.unit['scene_index'] = {'path': path.name, 'sha256': gate.refs.digest(path)}
        return gate.reviewed_shot(self.unit, self.root)

    def test_offscreen_voice_and_empty_space(self):
        self.assertEqual(self.review(), self.shot)
        self.shot.update(offscreen_cast=[], narrative_cast={})
        self.assertEqual(self.review(), self.shot)

    def test_signed_line_cannot_be_dropped_without_changing_images(self):
        self.shot['direction'] = {'purpose': '报信', 'camera': '近景', 'performance': '指向门外',
                                  'edit': '切至听者', 'events': []}
        intent = {'id': 'deck', 'book_sha256': self.unit['book_sha256'], 'summary': '报信',
                  'beats': ['呼喊时抬手'], 'sound': '雨', 'music': 'N/A'}
        path = self.root / 'intent.json'
        path.write_text(json.dumps(intent))
        self.unit['prompt_intent'] = {'path': path.name, 'sha256': gate.refs.digest(path)}
        ids = {k: f'vfa1_01990000-0000-7000-8000-{n:012x}' for n, k in enumerate(self.shot['references'], 1)}
        slots = [{'artifact_id': ids[k], 'purpose': k} for k in self.shot['references']]
        imports = [dict(key=k, artifact_id=ids[k], sha256=v['sha256']) for k,v in self.shot['references'].items()]
        request = dict(route='fal', model='bytedance-seedance-2.0-reference-to-video',
                       references={'images': slots})
        video_scripts = Path(gate.__file__).resolve().parents[2] / 'verdantflare-atomic-video/scripts'
        sys.path.insert(0, str(video_scripts))
        try:
            from shot_prompt import compile_request
            request = compile_request(intent, request, {}, imports, self.index)
        finally:
            sys.path.pop(0)
        gate.check_compiled_prompt(request, self.unit, self.root, self.shot, imports, None)
        request['prompt'] = request['prompt'].replace('指向门外', '')
        with self.assertRaisesRegex(gate.GateError, 'prompt_differs_from_director_compilation'):
            gate.check_compiled_prompt(request, self.unit, self.root, self.shot, imports, None)
        request['route'] = 'independent-channel'
        gate.check_compiled_prompt(request, self.unit, self.root, self.shot, imports, None)

    def test_reaction_requires_its_own_signed_cue(self):
        action = {
            'initial': {'call': 'heard', 'partner': 'stopped'},
            'events': [{'id': 'look', 'description': 'glances at partner',
                        'requires': {'call': 'heard'}, 'sets': {}}],
        }
        unit = {'required_events': ['look']}
        gate.check_events(action, unit)
        unit['reaction_cues'] = {'look': {'partner': 'stopped'}}
        with self.assertRaisesRegex(gate.GateError, 'reaction_cue_mismatch:look:partner'):
            gate.check_events(action, unit)
        action['events'][0]['requires']['partner'] = 'stopped'
        gate.check_events(action, unit)
        action['initial']['partner'] = 'walking'
        with self.assertRaisesRegex(gate.GateError, 'event_precondition_conflict:look'):
            gate.check_events(action, unit)
        unit['reaction_cues'] = {'missing': {'partner': 'stopped'}}
        with self.assertRaisesRegex(gate.GateError, 'reaction_event_missing'):
            gate.check_events(action, unit)

    def test_action_sheet_covers_signed_reactions_in_order(self):
        signed = [dict(id='scene/father', description='父亲停手'), dict(id='scene/girl', description='女儿抬眼')]
        father = dict(id='father', description='父亲停手')
        girl = dict(id='eyes', description='看向门口', scene_event='scene/girl')
        extra = dict(id='pause', description='短暂停顿')
        gate.check_director_events([father, extra, girl], signed)
        with self.assertRaisesRegex(gate.GateError, 'missing_director_event:scene/girl'):
            gate.check_director_events([father, extra], signed)
        with self.assertRaisesRegex(gate.GateError, 'director_event_out_of_order:scene/girl'):
            gate.check_director_events([girl, father], signed)
        with self.assertRaisesRegex(gate.GateError, 'unknown_director_event'):
            gate.check_director_events([father, dict(girl, scene_event='other')], signed)
        with self.assertRaisesRegex(gate.GateError, 'ambiguous_director_event:father'):
            gate.check_director_events([father], [*signed, dict(id='again', description='父亲停手')])

    def test_fingerprint_report_lists_each_binding_problem_without_approving_content(self):
        unit = {'semantic_checks': {'face': 'visual', 'look': 'visual', 'line': 'sound'}, 'repeat_defect': True}
        checks = {'face': {'fingerprint': 'old'}, 'look': {'fingerprint': 'v', 'outcome': 'reject'}}
        result = gate.fingerprint_report(unit, checks, {'visual': 'v'})
        self.assertEqual(result['fingerprints'], {'visual': 'v'})
        self.assertEqual(result['observation_binding_issues'], {
            'face': 'stale_observation', 'line': 'missing_input_domain', 'method_change': 'missing_observation'})

    def test_v2_new_shot_requires_upgrade(self):
        self.index['version'] = 2
        with self.assertRaisesRegex(gate.GateError, 'v2_upgrade_required'):
            self.review()

    def test_reports_director_material_gaps_for_the_requested_shot(self):
        self.index.update(shots={}, blocked_shots={'deck': ['caller biography missing', 'light missing']})
        with self.assertRaisesRegex(gate.GateError, 'deck:caller biography missing.*light missing'):
            self.review()

    def test_offscreen_must_match_biography(self):
        for roster in [[], ['caller', 'caller'], None]:
            with self.subTest(roster=roster):
                self.shot['offscreen_cast'] = roster
                with self.assertRaisesRegex(gate.GateError, 'roster'):
                    self.review()
        self.shot['offscreen_cast'] = ['caller']
        for key, value in [('revision', ' '), ('biography_sha256', 'invalid'), ('scene_intent', None)]:
            with self.subTest(key=key):
                self.shot['narrative_cast']['caller'] = {**self.biography, key: value}
                with self.assertRaisesRegex(gate.GateError, 'shot_narrative_missing:caller'):
                    self.review()

    def test_light_must_match_camera_and_space(self):
        for key, value in [('role', 'camera_frame'), ('camera_id', 'bow'), ('space_sha256', 'f' * 64)]:
            with self.subTest(key=key):
                self.shot['references']['light'] = dict(role='lighting', sha256='d' * 64, **self.binding)
                self.shot['references']['light'][key] = value
                with self.assertRaisesRegex(gate.GateError, 'shot_asset_binding:light'):
                    self.review()
        self.shot.pop('lighting_preview')
        with self.assertRaisesRegex(gate.GateError, 'shot_lighting_preview_required'):
            self.review()

    def test_light_cannot_be_omitted_from_service_images(self):
        self.review()
        request = {'project_id': 'project', 'source_artifact_id': 'view'}
        imports = []
        for key, ref in self.shot['references'].items():
            path = self.root / (key + '.json')
            receipt = {'artifact': {'project_id': 'project', 'artifact_id': key, 'sha256': ref['sha256']}}
            path.write_text(json.dumps(receipt))
            imports.append(dict(receipt={'path': path.name, 'sha256': gate.refs.digest(path)},
                                key=key, **receipt['artifact']))
        with self.assertRaisesRegex(gate.GateError, 'shot_image_missing_or_changed:light'):
            gate.check_shot_inputs(self.shot, request, imports, self.root)
        request['reference_artifact_ids'] = ['light']
        gate.check_shot_inputs(self.shot, request, imports, self.root)

    def test_video_channel_binding_allows_image_preparation(self):
        channel = {"route": "channel", "model": "model"}
        shot = {"references": {}, "video_capability": channel}
        gate.check_shot_inputs(shot, {"source_artifact_id": "sample"}, [], self.root)
        gate.check_shot_inputs(shot, dict(channel, references={"images": [{"artifact_id": "sample", "purpose": "pose"}]}), [], self.root)
        for key in ("route", "model"):
            with self.subTest(key=key), self.assertRaisesRegex(gate.GateError, "shot_channel_differs"):
                gate.check_shot_inputs(shot, {**channel, key: "other", "references": {}}, [], self.root)

    def test_turnaround_cannot_be_opening_even_with_new_artifact_id(self):
        imports = []
        slots = []
        for key, digest in [('pose', 'a' * 64), ('board', 'b' * 64), ('copy', 'b' * 64)]:
            artifact = dict(project_id='project', artifact_id=key, sha256=digest, media_type='image/png')
            path = self.root / (key + '.json')
            path.write_text(json.dumps({'artifact': artifact}))
            imports.append(dict(key=key, receipt={'path': path.name, 'sha256': gate.refs.digest(path)}, **artifact))
            slots.append(dict(artifact_id=key, purpose=key))
        shot = {'references': {'board': {'role': 'body_board', 'sha256': 'b' * 64}}}
        request = dict(project_id='project', image_guidance='first_frame', references={'images': slots})
        gate.check_shot_inputs(shot, request, imports, self.root)
        for opening in slots[1:]:
            request['references']['images'] = [opening] + [slot for slot in slots if slot != opening]
            with self.subTest(opening=opening), self.assertRaisesRegex(gate.GateError, 'body_board_used_as_opening_frame'):
                gate.check_shot_inputs(shot, request, imports, self.root)
        request['image_guidance'] = 'reference'
        gate.check_shot_inputs(shot, request, imports, self.root)

    def test_valid_receipts_in_swapped_media_slots(self):
        imports = []
        slots = {}
        for kind in ('image', 'audio', 'video'):
            artifact = dict(project_id='project', artifact_id=kind, sha256=gate.refs.request_digest(kind),
                            media_type={'image': 'image/png', 'audio': 'audio/wav', 'video': 'video/mp4'}[kind])
            path = self.root / (kind + '.json')
            path.write_text(json.dumps({'artifact': artifact}))
            imports.append(dict(key=kind, receipt={'path': path.name, 'sha256': gate.refs.digest(path)}, **artifact))
            slots[kind + 's'] = [dict(artifact_id=kind, purpose=kind)]
        request = dict(project_id='project', references=slots)
        gate.check_shot_inputs({'references': {}}, request, imports, self.root)
        for other in ('video', 'image'):
            with self.subTest(other=other):
                swapped = dict(slots, audios=slots[other + 's'])
                swapped[other + 's'] = slots['audios']
                with self.assertRaisesRegex(gate.GateError, 'shot_import_media_slot_mismatch'):
                    gate.check_shot_inputs({'references': {}}, dict(request, references=swapped), imports, self.root)

    def test_supplemental_opening_motion_and_dialogue_use_their_own_receipts(self):
        imports = []
        for key in ['first-frame', 'motion', 'dialogue']:
            artifact = {'project_id': 'project', 'artifact_id': key, 'sha256': gate.refs.request_digest(key)}
            path = self.root / (key + '.json')
            path.write_text(json.dumps({'artifact': artifact}))
            imports.append(dict(key=key, receipt={'path': path.name, 'sha256': gate.refs.digest(path)}, **artifact))
        slots = {group: [{'artifact_id': row['artifact_id'], 'purpose': row['key']}]
                 for group, row in zip(('images', 'videos', 'audios'), imports)}
        request = {'project_id': 'project', 'references': slots}
        shot = {'references': {}}
        gate.check_shot_inputs(shot, request, imports, self.root)
        for index, row in enumerate(imports):
            others = list(imports)
            others[index] = dict(row, receipt=imports[(index + 1) % len(imports)]['receipt'])
            with self.subTest(key=row['key']), self.assertRaisesRegex(
                    gate.GateError, 'shot_import_receipt_mismatch:' + row['key']):
                gate.check_shot_inputs(shot, request, others, self.root)
            del others[index]['receipt']
            with self.assertRaisesRegex(gate.GateError, 'shot_import_receipt_missing:' + row['key']):
                gate.check_shot_inputs(shot, request, others, self.root)


if __name__ == '__main__':
    unittest.main()
