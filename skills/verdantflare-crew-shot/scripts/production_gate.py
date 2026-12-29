#!/usr/bin/env python3
"""Local production handoff. Validates records, not perception or authorization."""
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

import validate_reference_reuse as refs
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'verdantflare-atomic-video/scripts'))



class GateError(ValueError):
    pass


def require(ok, code):
    if not ok:
        raise GateError(code)


def strict_load(path):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, 'duplicate_json_key')
            result[key] = value
        return result
    def invalid(value):
        raise GateError('nonfinite_json_number')
    value = json.loads(Path(path).read_text(encoding='utf-8'),
                       object_pairs_hook=pairs, parse_constant=invalid)
    refs.request_digest(value)  # Also rejects overflow such as 1e999.
    return value


def verified(spec, base):
    require(isinstance(spec, dict) and isinstance(spec.get('path'), str), 'file_spec_missing')
    require(not Path(spec['path']).is_absolute(), 'relative_path_required')
    path = base / spec['path']
    require(path.is_file(), 'evidence_file_missing')
    require(refs.digest(path) == spec.get('sha256'), 'file_digest_mismatch')
    return path


def verify_tree(value, base):
    if isinstance(value, dict):
        if 'path' in value and 'sha256' in value:
            verified(value, base)
        for child in value.values():
            verify_tree(child, base)
    elif isinstance(value, list):
        for child in value:
            verify_tree(child, base)


def code_digest():
    script = Path(__file__)
    current = refs.digest(script)
    # An exact execution-only revision can reuse an identical visual inspection.
    aliases = json.loads(script.with_name('visual-check-equivalence.json').read_text())
    return refs.request_digest({script.name: aliases.get(current, current),
                                Path(refs.__file__).name: refs.digest(Path(refs.__file__))})


def load_inputs(packet_path, basis_path, basis_sha256):
    packet_path, basis_path = Path(packet_path), Path(basis_path)
    require(refs.digest(basis_path) == basis_sha256, 'upstream_basis_changed')
    basis, packet = strict_load(basis_path), strict_load(packet_path)
    require(packet.get('basis_sha256') == basis_sha256, 'packet_basis_mismatch')
    base = packet_path.parent
    unit = basis['units'][packet['unit']]
    data = {}
    documents = ['request', 'imports', 'audit', 'locks', 'action', 'camera', 'semantics']
    if 'prompt_preflight' in packet:
        documents.append('prompt_preflight')
    for key in documents:
        p = verified(packet[key], base)
        data[key] = strict_load(p)
        verify_tree(data[key], p.parent)
    require(all((base / packet[k]['path']).parent.resolve() == base.resolve()
                for k in data), 'packet_documents_must_share_directory')
    if 'soundtrack' in packet:
        verified(packet['soundtrack'], base)
    visual_hash = refs.request_digest({'code': code_digest(), 'basis': basis_sha256,
        'unit': packet['unit'], 'inputs': {k: packet[k]['sha256'] for k in data if k != 'semantics'}})
    fingerprints = {'visual': visual_hash}
    if 'soundtrack' in packet:
        fingerprints['sound'] = refs.request_digest({'visual': visual_hash, 'soundtrack': packet['soundtrack']})
    return packet, basis, unit, data, fingerprints


def check_director_events(events, signed):
    """Locate each signed storyboard beat in execution order, including expanded beats."""
    ids = [beat['id'] for beat in signed]
    require(len(set(ids)) == len(ids), 'duplicate_director_event')
    descriptions = {}
    for beat in signed:
        descriptions.setdefault(beat['description'], []).append(beat['id'])
    first_seen = {}
    for position, event in enumerate(events):
        if 'scene_event' in event:
            key = event['scene_event']
            require(isinstance(key, str) and key in ids, 'unknown_director_event:' + str(key))
        elif event['id'] in ids:
            key = event['id']
        else:
            matches = descriptions.get(event['description'], [])
            require(len(matches) <= 1, 'ambiguous_director_event:' + event['id'])
            if not matches:
                continue
            key = matches[0]
        first_seen.setdefault(key, position)
    for index, key in enumerate(ids):
        require(key in first_seen, 'missing_director_event:' + key)
        if index:
            require(first_seen[ids[index - 1]] < first_seen[key], 'director_event_out_of_order:' + key)


def check_events(action, unit, signed=()):
    state = copy.deepcopy(action['initial'])
    seen = set()
    events = action['events']
    require(bool(events), 'action_events_missing')
    cues = unit.get('reaction_cues', {})
    require(isinstance(cues, dict), 'invalid_reaction_cues')
    require(set(cues) <= {event['id'] for event in events}, 'reaction_event_missing')
    for event in events:
        key = event['id']
        require(key not in seen, 'duplicate_event')
        require(set(event.get('after', [])) <= seen, 'event_order_conflict:' + key)
        if key in cues:
            expected = cues[key]
            require(isinstance(expected, dict) and bool(expected), 'invalid_reaction_cue:' + key)
            for fact, value in expected.items():
                require(fact in event['requires'] and event['requires'][fact] == value,
                        'reaction_cue_mismatch:' + key + ':' + fact)
        require(all(state.get(k) == v for k, v in event['requires'].items()),
                'event_precondition_conflict:' + key)
        require(bool(event.get('description')), 'event_description_missing')
        state.update(event['sets'])
        seen.add(key)
    require(set(unit['required_events']) <= seen, 'required_event_missing')
    if signed:
        check_director_events(events, signed)
    require(all(state.get(k) == v for k, v in unit.get('final_state', {}).items()), 'final_state_conflict')
    for before, after in unit.get('event_order', []):
        order = [e['id'] for e in events]
        require(order.index(before) < order.index(after), 'required_event_order_conflict')


def check_camera(camera, unit, base):
    expected = unit['camera']
    require(camera['blend_sha256'] == expected['blend_sha256'], 'camera_engineering_version')
    require(camera['parameters'] == expected['parameters'], 'camera_parameters_changed')
    require(camera['purpose'] == 'space_and_camera', 'camera_purpose_invalid')
    checkpoints = camera['checkpoints']
    require(set(expected['checkpoints']) <= set(checkpoints), 'camera_checkpoint_missing')
    for key in expected['checkpoints']:
        item = checkpoints[key]
        require(item['outcome'] == 'pass' and bool(item['observation']), 'camera_observation_missing:' + key)
        require(bool(item['evidence']), 'camera_evidence_missing')
        for evidence in item['evidence']:
            verified(evidence, base)
    if expected.get('moving'):
        require(camera.get('path_reviewed') is True, 'camera_path_unchecked')
        verified(camera['preview'], base)


def reviewed_shot(unit, basis_root):
    """The source of requirements is the pinned scene index, outside the request packet."""
    require('scene_index' in unit, 'scene_index_required_for_new_shot')
    index = strict_load(verified(unit['scene_index'], basis_root))
    require(index.get('version') != 2, 'scene_index_v2_upgrade_required_for_new_shot')
    require(index.get('version') == 3, 'scene_index_requires_v3')
    require(index['book_sha256'] == unit['book_sha256'], 'scene_book_revision_changed')
    shot_id = unit['shot_id']
    issues = index.get('blocked_shots', {}).get(shot_id)
    if issues:
        raise GateError('shot_inputs_incomplete:' + shot_id + ':' + ' | '.join(issues))
    require(shot_id in index['shots'], 'shot_missing_from_scene_index:' + shot_id)
    shot = index['shots'][shot_id]
    require(shot['space_sha256'] == unit['camera']['blend_sha256']
            and shot['camera'] == unit['camera'].get('id'), 'shot_camera_or_space_changed')
    actors = unit['review_requirements']['actors']
    require(set(shot['actors']) == set(actors), 'shot_roster_changed')
    offscreen = shot.get('offscreen_cast')
    require(isinstance(offscreen, list) and all(isinstance(name, str) and name.strip() for name in offscreen)
            and len(set(offscreen)) == len(offscreen) and not set(offscreen).intersection(actors),
            'shot_offscreen_roster_invalid')
    narrative = shot.get('narrative_cast')
    require(isinstance(narrative, dict) and set(narrative) == set(actors).union(offscreen),
            'shot_narrative_roster_changed')
    for name, bio in narrative.items():
        require(isinstance(bio, dict) and isinstance(bio.get('biography_sha256'), str)
                and re.fullmatch(r'[a-f0-9]{64}', bio['biography_sha256'])
                and all(isinstance(bio.get(k), str) and bio[k].strip() for k in ('revision', 'scene_intent')),
                'shot_narrative_missing:' + name)
    expected = shot['references']

    def asset(key, role, **binding):
        item = expected.get(key, {})
        require(item.get('role') == role and all(item.get(k) == v for k, v in binding.items()),
                'shot_asset_binding:' + key)
        return item['sha256']

    light = shot.get('lighting_preview')
    require(isinstance(light, str) and light.strip(), 'shot_lighting_preview_required')
    asset(light, 'lighting', camera_id=shot['camera'], space_sha256=shot['space_sha256'])
    view_owners = {}
    for name, actor in shot['actors'].items():
        views = actor.get('views', {})
        require(set(views) == {'front', 'side', 'back'}, 'body_views_missing:' + name)
        binding = {'character_id': name, 'look_id': actor['look']}
        if 'cast_sheet' in actor:
            asset(actor['cast_sheet'], 'cast_sheet', **binding)
            panels = expected[actor['cast_sheet']]['panels']
            sources = {'face': actor['face'], 'costume': actor['look'], **views}
            require(set(panels) == set(sources) and all(panels[k]['asset'] == v for k, v in sources.items()),
                    'cast_sheet_sources_changed:' + name)
            require(panels['face']['source_sha256'] == actors[name]['original_identity'] and
                    panels['costume']['source_sha256'] == actors[name]['approved_look'],
                    'shot_actor_baseline:' + name)
            if actor['face'] in expected:
                require(asset(actor['face'], 'identity', character_id=name) == actors[name]['original_identity'],
                        'shot_actor_baseline:' + name)
            hashes = {angle: panels[angle]['source_sha256'] for angle in views}
        else:
            require(asset(actor['face'], 'identity', character_id=name) == actors[name]['original_identity']
                    and asset(actor['look'], 'wardrobe', character_id=name) == actors[name]['approved_look'],
                    'shot_actor_baseline:' + name)
            if 'board' in actor:
                asset(actor['board'], 'body_board', **binding)
                hashes = expected[actor['board']]['source_views']
                require(set(hashes) == set(views), 'board_source_views_missing:' + name)
            else:
                hashes = {angle: asset(key, 'body_view', angle=angle, **binding) for angle, key in views.items()}
        require(len(set(hashes.values())) == 3, 'body_views_repeated:' + name)
        triplet = tuple(hashes[angle] for angle in ('front', 'side', 'back'))
        if triplet in view_owners:
            raise GateError(f"body_views_shared:{view_owners[triplet]}:{name}")
        view_owners[triplet] = name
    frame_hashes = {asset(key, 'camera_frame', camera_id=shot['camera'], space_sha256=shot['space_sha256'])
                    for key in shot['camera_frames']}
    require(len(frame_hashes) >= (2 if unit['camera'].get('moving') else 1), 'shot_camera_frames_missing')
    for key in shot['props']:
        asset(key, 'prop')
    return shot


def check_shot_inputs(shot, request, imports, base, review_only=None):
    if "references" in request and "video_capability" in shot:
        channel = shot["video_capability"]
        require((request.get("route"), request.get("model")) == (channel["route"], channel["model"]),
                "shot_channel_differs_from_reviewed_capacity")
    sound = shot.get("sound", {})
    if "timeline_source" in sound and "references" in request:
        source = sound["sources"][sound["timeline_source"]]
        audio = request["references"].get("audios", [])
        require(request.get("route") == "h3-fasth3" and request.get("audio_guidance") == "timeline"
                and len(audio) == 1 and not request["references"].get("videos")
                and any(row["artifact_id"] == audio[0]["artifact_id"] and row["sha256"] == source["sha256"]
                        for row in imports), "signed_audio_timeline_changed")
    slots, _ = refs.input_slots(request)
    used_images = {slot['artifact_id'] for slot in slots if slot['slot'].startswith(
        ('references.images.', 'reference_artifact_ids.')) or slot['slot'] == 'source_artifact_id'}
    images = {r['key']: r for r in imports if r['artifact_id'] in used_images}
    if 'opening_lighting' in shot and "references" in request:
        key = shot['opening_lighting']
        images_in_order = request['references'].get('images', [])
        require(key == shot['lighting_preview'] and request.get('image_guidance') == 'first_frame'
                and images_in_order and images.get(key, {}).get('artifact_id') == images_in_order[0]['artifact_id'],
                'signed_opening_lighting_changed')
    if request.get('image_guidance') == 'first_frame':
        frames = request.get('references', {}).get('images', [])
        require(bool(frames), 'quality_first_frame_missing')
        opening_id = frames[0]['artifact_id']
        boards = {ref['sha256'] for ref in shot['references'].values() if ref['role'] in ('body_board', 'cast_sheet')}
        for record in imports:
            if record['artifact_id'] == opening_id:
                require(record['sha256'] not in boards, 'body_board_used_as_opening_frame')
    for key, asset in shot['references'].items():
        if review_only and key in review_only:
            require(key not in images and review_only[key]['sha256'] == asset['sha256'],
                    'review_source_changed:' + key)
            continue
        record = images.get(key, {})
        require(record.get('sha256') == asset['sha256'], 'shot_image_missing_or_changed:' + key)
    # Studio Video separates media by kind. A valid file receipt alone cannot
    # distinguish a dialogue recording from the intended opening-frame slot.
    video_slots = {}
    for group, entries in request.get('references', {}).items():
        for entry in entries:
            video_slots.setdefault(entry['artifact_id'], set()).add(group)
    # The import list already matches the request slots. Opening frames, dialogue
    # and motion references also need the service receipt for their actual bytes.
    versions = []
    for record in imports:
        key = record['key']
        if 'receipt' in record:
            receipt = strict_load(verified(record['receipt'], base))
            if isinstance(receipt, dict) and set(receipt) == {'artifact_id', 'sha256', 'size'}:
                ident = receipt['artifact_id']
                require(isinstance(ident, str) and ident == record['artifact_id']
                        and re.fullmatch(r'vfa1_[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}', ident)
                        and isinstance(receipt['sha256'], str) and re.fullmatch('[0-9a-f]{64}', receipt['sha256'])
                        and receipt['sha256'] == record['sha256']
                        and type(receipt['size']) is int and receipt['size'] > 0,
                        'shot_fixed_receipt_mismatch:' + key)
                kinds = video_slots.get(ident, set()) if 'references' in request else {'images'}
                require(len(kinds) == 1 and kinds <= {'images', 'videos', 'audios'},
                        'shot_media_slot_mismatch:' + key)
                versions.append((next(iter(kinds)), receipt))
                continue
            if 'import_id' in receipt:
                require(receipt.get('status') == 'committed', 'shot_import_not_committed:' + key)
            candidates = [receipt.get('artifact', receipt)]
        else:
            # Earlier shot packets kept completed Studio imports alongside the
            # request under <key>-<upload suffix>.import.json.
            candidates = []
            for path in base.glob('*.import.json'):
                if not path.name.startswith(key + '-'):
                    continue
                receipt = strict_load(path)
                candidate = receipt.get('artifact')
                if (receipt.get('status') == 'committed' and isinstance(candidate, dict)
                        and candidate.get('artifact_id') == record['artifact_id']):
                    candidates.append(candidate)
            require(candidates, 'shot_import_receipt_missing:' + key)
        for artifact in candidates:
            require(isinstance(artifact, dict) and artifact.get('project_id') == request['project_id'] and
                    artifact.get('artifact_id', artifact.get('video_artifact_id')) == record['artifact_id'] and
                    artifact.get('sha256') == record['sha256'], 'shot_import_receipt_mismatch:' + key)
            media_type = artifact.get('media_type')
            if video_slots and media_type:
                kind = media_type.partition('/')[0]
                require(video_slots.get(record['artifact_id']) == {kind + 's'},
                        'shot_import_media_slot_mismatch:' + key)
    # Old evidence remains readable offline, but cannot authorize a new submission.
    return versions if len(versions) == len(imports) else None


def verify_shot_versions(adapter, project, versions):
    require(versions is not None, 'shot_fixed_receipts_required')
    for group, receipt in versions:
        def lookup(name, params):
            hit = adapter.call(name, params)
            require(isinstance(hit, dict) and isinstance(hit.get('mime'), str)
                    and hit['mime'].startswith(group[:-1] + '/'), 'shot_media_slot_mismatch')
            return hit

        current = adapter.client.artifact_reuse.resolve(
            lookup, project, artifact_id=receipt['artifact_id'])
        require(current == receipt, 'shot_fixed_version_changed')


def check_rule_reads(request, unit, semantics):
    """Verify recorded decisions against actual slots, not claims of comprehension."""
    sessions = unit.get('sessions', {})
    roles = ('director', 'submitter', 'identity')
    require(isinstance(sessions, dict) and all(isinstance(sessions.get(k), str)
            and sessions[k].strip() == sessions[k] and sessions[k] for k in roles),
            'production_sessions_missing')
    require(len({sessions[k] for k in roles}) == 3, 'production_sessions_not_independent')
    reads = semantics.get('rule_reads')
    require(isinstance(reads, list) and reads, 'shot_rule_reads_missing')
    phases = set()
    for entry in reads:
        require(entry.get('session') == sessions['submitter'] and entry.get('shot_id') == unit['shot_id']
                and entry.get('idempotency_key') == request['idempotency_key'], 'shot_rule_read_wrong_take')
        require(all(isinstance(entry.get(k), str) and entry[k].strip()
                    for k in ('rule', 'decision', 'field'))
                and not re.fullmatch(r'(sha256:)?[a-fA-F0-9]{64}', entry['rule'].strip()),
                'shot_rule_decision_missing')
        parts = entry['field'].split('.')
        require(parts[0] not in ('title', 'idempotency_key', 'project_id'), 'shot_rule_field_invalid')
        value = request
        for part in parts:
            if isinstance(value, list) and part.isdecimal() and int(part) < len(value):
                value = value[int(part)]
            else:
                require(isinstance(value, dict) and part in value, 'shot_rule_field_invalid')
                value = value[part]
        require('value' in entry and entry['value'] is not None and
                refs.request_digest(entry['value']) == refs.request_digest(value), 'shot_rule_value_mismatch')
        phases.add(entry.get('phase'))
    require('before_submit' in phases, 'before_submit_read_missing')
    require(isinstance(unit.get('after_compaction'), bool), 'context_state_missing')
    if unit['after_compaction']:
        require('after_compaction' in phases, 'after_compaction_read_missing')


EXECUTION_RULE = '一个镜头只写当下能发生的变化'


def execution_conflicts(prompt):
    """Conservative tripwires supplement the signed visual review."""
    text = re.sub(r'\s+', '', prompt)
    if (re.search(r'闭口|闭嘴|唇.{0,4}(?:合拢|轻合|紧闭)|不(?:开口|说话)|全程无言', text)
            and re.search(r'(?<!不)(?<!禁止)(?<!不要)(?:准备|即将|将要|正要)(?:开口|接话|回答|回应|说话)', text)):
        yield 'closed_lips_and_reply'
    down = (r'(?:先.{0,8}(?:低头|垂眼|看向?右下|视线下移|眼球向右下)|'
            r'(?:眼神|视线|目光)从.{1,12}(?:落到|落向|移向).{0,6}(?:下方|桌面|账本|登记簿))')
    if re.search(down + r'.{0,100}(?:再|随后|才|然后|之后|抬眼看回).{0,8}(?:抬眼|抬头|回视|看回|抬起下巴)', text):
        yield 'down_then_up'
    if re.search(r'(?:滑动|移动).{0,40}(?:停住|停下).{0,50}(?:前探|探身|前倾)', text):
        yield 'hand_then_lean'


def check_execution(request, unit, data, fingerprints):
    direction = unit.get('execution')
    require(isinstance(direction, dict), 'execution_missing')
    sem = data['semantics']
    review = sem.get('execution')
    require(isinstance(review, dict) and review.get('reviewer') == unit['sessions']['director']
            and review.get('fingerprint') == fingerprints['visual'], 'execution_review_stale')
    images = request['references'].get('images', [])
    if request.get('image_guidance') == 'first_frame':
        require(images, 'execution_opening_missing')
    if images:
        first = [r for r in data['imports'] if r['artifact_id'] == images[0]['artifact_id']]
        require(len(first) == 1 and review.get('first_frame_sha256') == first[0]['sha256'],
                'execution_wrong_opening')
    for field in ('opening_ready', 'prompt_consistent', 'single_change'):
        require(review.get(field) is True, 'execution_failed:' + field)
    require(review.get('conflicts') == [] and set(review) <= {
        'reviewer', 'fingerprint', 'first_frame_sha256', 'opening_ready',
        'prompt_consistent', 'single_change', 'conflicts'}, 'execution_unresolved')
    for item in sem.get('checks', {}).values():
        require(not item.get('remaining_defects') and not item.get('conflicts'), 'execution_unresolved')
    changes = direction.get('changes')
    require(isinstance(changes, list) and len(changes) == 1, 'execution_change_count')
    prompt = request.get('prompt', '')
    pieces = [direction.get('opening'), changes[0], direction.get('ending')]
    require(all(isinstance(p, str) and len(p.strip()) >= 2 and p in prompt for p in pieces),
            'execution_prompt_mismatch')
    require(pieces[0].strip() != pieces[2].strip(), 'execution_already_finished')
    require(len(set(piece.strip() for piece in pieces)) == 3, 'execution_indistinct_steps')
    for conflict in execution_conflicts(prompt):
        raise GateError('execution_conflict:' + conflict)
    phases = {'before_submit', 'after_compaction'} if unit['after_compaction'] else {'before_submit'}
    observed = {e['phase'] for e in sem['rule_reads'] if e['field'] == 'prompt'
                and e['value'] == prompt and e['rule'] == EXECUTION_RULE and changes[0] in e['decision']}
    require(phases <= observed, 'execution_rule_missing')


def check_preparation_evidence(request, unit, data, base, fingerprints):
    """Check scope and binding of observations; never infer visual truth from files."""
    checks = data['semantics']['checks']

    def observation(name):
        item = checks.get(name, {})
        require(item.get('fingerprint') == fingerprints['visual'], 'preparation_stale:' + name)
        require(item.get('outcome') == 'pass', 'preparation_not_passed:' + name)
        require(item.get('reviewer') and item.get('observation'), 'preparation_observation_missing:' + name)
        require(item.get('remaining_defects') == [], 'preparation_defects:' + name)
        require(bool(item.get('evidence')), 'preparation_evidence_missing:' + name)
        for evidence in item['evidence']:
            verified(evidence, base)
        return item

    review = unit.get('review_requirements', {})
    video = 'references' in request
    if video:
        require(all(isinstance(review.get(k), bool) for k in ('identity_drift', 'turn_or_gaze')),
                'shot_risk_declaration_missing')
    actors = review.get('actors', {})
    identity = video and (len(actors) >= 2 or review['identity_drift'])
    keyframe = identity or (video and review['turn_or_gaze'])
    if keyframe and local_h3(request):
        require(request.get('image_guidance') == 'first_frame', 'h3_keyframe_guidance_required')
    if keyframe or request.get('image_guidance') == 'first_frame':
        images = request.get('references', {}).get('images', [])
        require(bool(images), 'quality_first_frame_missing')
        imported = [x for x in data['imports'] if x.get('artifact_id') == images[0]['artifact_id']]
        require(len(imported) == 1, 'quality_first_frame_ambiguous')
        if identity:
            require(bool(actors), 'identity_cast_missing')
            item = checks.get('identity')
            require(isinstance(item, dict), 'identity_review_missing')
            require(item.get('subject_sha256') == imported[0]['sha256']
                    and item.get('artifact_id') == images[0]['artifact_id'], 'identity_first_frame_changed')
            require(item.get('reviewer') == unit['sessions']['identity'], 'identity_reviewer_not_independent')
            observation('identity')
            people = item.get('actors')
            require(isinstance(people, dict) and people.keys() == actors.keys(), 'identity_roster_mismatch')
            for name, actor in actors.items():
                person = people[name]
                require(person.get('original_identity') == actor['original_identity']
                        and person.get('outcome') == 'pass' and isinstance(person.get('observation'), str)
                        and person['observation'].strip(), 'identity_actor_unverified:' + name)
        quality = observation('input_quality')
        if keyframe:
            require(quality['reviewer'] == unit['sessions']['director'], 'director_keyframe_review_missing')
            source = next(r for r in data['audit']['references'] if r['key'] == imported[0]['key'])
            approval = strict_load(verified(source['source_review'], base))
            require(approval.get('decision') == 'approved', 'keyframe_not_approved')
        require(quality.get('subject_sha256') == imported[0]['sha256'], 'quality_wrong_input')
        require(quality.get('inspection_scale') == 'native_pixels', 'quality_native_review_missing')
        require(bool(quality.get('source_lineage')), 'quality_lineage_missing')
        for source in quality['source_lineage']:
            verified(source, base)

    required_parts = unit.get('preparation_requirements', {}).get('contact_parts', [])
    contact = (bool(required_parts) or unit.get('review_requirements', {}).get('contact_shot')
               or 'action_readability' in unit.get('semantic_checks', {}))
    if contact:
        require(bool(required_parts) and len(set(required_parts)) == len(required_parts),
                'contact_requirements_missing')
        visibility = observation('contact_visibility')
        parts = visibility.get('parts', {})
        for name in required_parts:
            part = parts.get(name, {})
            require(part.get('outcome') == 'pass', 'contact_part_unverified:' + name)
            require(part.get('evidence_kind') in {'photographic_contact', 'static_contact_projection'},
                    'contact_evidence_kind:' + name)
            require(part.get('observation') and part.get('region'), 'contact_region_missing:' + name)
            require(bool(part.get('evidence')), 'contact_part_evidence_missing:' + name)
            for evidence in part['evidence']:
                verified(evidence, base)


def prompt_mapping(preflight, request):
    mapping = preflight.get('reference_mapping') if isinstance(preflight, dict) else None
    require(isinstance(mapping, list) and mapping, 'prompt_service_mapping_required')
    slots = {slot['artifact_id']: (kind, slot['purpose'])
             for kind, group in request['references'].items() for slot in group}
    result = []
    primary = set()
    for item in mapping:
        require(isinstance(item, dict), 'prompt_service_mapping_invalid')
        artifact, tag = item.get('artifact_id'), item.get('tag')
        require(isinstance(artifact, str) and artifact in slots and isinstance(tag, str),
                'prompt_service_mapping_invalid')
        kind, expected = slots[artifact]
        role = item.get('role', kind)
        purpose = item.get('purpose')
        if role == 'video_soundtrack':
            # H3 adds a tag for the embedded audio without a separate purpose.
            require(kind == 'videos' and re.fullmatch(r'<Audio [1-9][0-9]*>', tag),
                    'prompt_service_mapping_invalid')
            require(purpose is None or purpose == expected, 'prompt_service_purpose_mismatch')
        else:
            require(role == kind and purpose == expected, 'prompt_service_purpose_mismatch:' + tag)
            require(artifact not in primary, 'prompt_service_mapping_duplicate:' + tag)
            primary.add(artifact)
        result.append((artifact, tag, role, purpose))
    missing = sorted(slots.keys() - primary)
    require(not missing, 'prompt_service_mapping_incomplete:' + ','.join(missing))
    return sorted(result, key=lambda row: row[:3])


def local_h3(request):
    if request.get('route') not in ('h3-fasth3', 'h3-singularity'):
        return False
    require(request.get('model') == 'minimax-h3-ref2va', 'local_h3_model_required')
    return True


def check_h3_preflight(request, quote):
    # Both H3 routes validate inputs without starting a GPU or issuing a price quote.
    error = 'service_preflight_not_ready'
    require(isinstance(quote, dict) and quote.get('status') == 'validated'
            and quote.get('can_submit', True) is True
            and not quote.get('error') and not quote.get('blocked_reason'), error)
    require(isinstance(quote.get('prompt'), str) and isinstance(request.get('prompt'), str)
            and quote['prompt'].strip() and quote['prompt'].strip() == request['prompt'].strip(),
            'preflight_prompt_differs_from_request')
    output = quote.get('resolved_output')
    require(isinstance(quote.get('input_digest'), str)
            and re.fullmatch(r'sha256:[0-9a-f]{64}', quote['input_digest'])
            and isinstance(output, dict)
            and all(type(output.get(k)) is int and output[k] > 0 for k in ('frames', 'width', 'height'))
            and quote.get('image_guidance') == request.get('image_guidance'), error)
    if request.get('image_guidance') == 'first_frame' and 'reference_media' in quote:
        images = quote['reference_media'].get('images') if isinstance(quote['reference_media'], dict) else None
        require(isinstance(images, list) and images and isinstance(images[0], dict)
                and all(images[0].get(k) == output[k] for k in ('width', 'height')),
                'first_frame_canvas_mismatch')
    if 'runtime_readiness' in quote:
        require(quote['runtime_readiness'] == 'operator_managed'
                and quote.get('operator_app_id') == 'video-engine-cluster'
                and quote.get('wake_on_task') is True, error)
    if request.get('audio_guidance') == 'timeline':
        check_timeline_audio(quote)


def check_compiled_prompt(request, unit, basis_root, shot, imports, preflight):
    dialect = (request.get('route'), request.get('model'))
    if dialect[0] == 'grok':
        import grok_shot
        require('prompt_intent' in unit, 'director_prompt_intent_required')
        data, _ = grok_shot.load_shot(verified(unit['prompt_intent'], basis_root))
        require(data.get('id') == unit['shot_id'], 'shot_id_changed')
        compiled = grok_shot.render(data, dialect[1])
        require(all(request.get(k) == val for k, val in compiled.items()), 'grok_request_changed')
        return None
    h3 = local_h3(request)
    if not h3 and dialect != ('fal', 'bytedance-seedance-2.0-reference-to-video'):
        return None
    require('prompt_intent' in unit, 'director_prompt_intent_required')
    intent = strict_load(verified(unit['prompt_intent'], basis_root))
    require(intent.get('id') == unit['shot_id'] and intent.get('book_sha256') == unit['book_sha256'],
            'prompt_intent_shot_or_revision_changed')
    index = {'version': 3, 'book_sha256': unit['book_sha256'], 'shots': {unit['shot_id']: shot}}
    mapping = prompt_mapping(preflight, request) if h3 else None
    path = Path(__file__).resolve().parents[2] / 'verdantflare-atomic-video/scripts/shot_prompt.py'
    require(path.is_file(), 'video_prompt_compiler_not_installed')
    spec = importlib.util.spec_from_file_location('_shot_prompt', path)
    compiler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(compiler)
    try:
        actual = compiler.compile_request(intent, request, preflight or {}, imports, index)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise GateError('shot_prompt_compile_failed:' + str(exc)) from exc
    require(actual['references'] == request.get('references'), 'reference_purposes_differ_from_director_compilation')
    require(actual['prompt'] == request.get('prompt'), 'prompt_differs_from_director_compilation')
    if h3:
        check_h3_preflight(request, preflight)
    return mapping


def required_semantic_checks(unit):
    required = dict(unit['semantic_checks'])
    if unit.get('repeat_defect'):
        required['method_change'] = 'visual'
    return required


def fingerprint_report(unit, checks, fingerprints, request=None):
    """List recorded input binding gaps only. Full review still runs through check."""
    pending = {}
    required = required_semantic_checks(unit)
    if request and 'references' in request:
        review = unit['review_requirements']
        if len(review['actors']) >= 2 or review.get('identity_drift'):
            required['identity'] = 'visual'
        if ('identity' in required or review.get('turn_or_gaze')
                or request.get('image_guidance') == 'first_frame'):
            required['input_quality'] = 'visual'
    for key, domain in required.items():
        if domain not in fingerprints:
            pending[key] = 'missing_input_domain'
        elif key not in checks:
            pending[key] = 'missing_observation'
        elif checks[key].get('fingerprint') != fingerprints[domain]:
            pending[key] = 'stale_observation'
    return {'fingerprints': fingerprints, 'observation_binding_issues': pending}


def check(packet_path, basis_path, basis_sha256):
    packet, basis, unit, d, fingerprints = load_inputs(packet_path, basis_path, basis_sha256)
    base = Path(packet_path).parent
    request = d['request'].get('arguments', d['request'])
    require(request['project_id'] == basis['project_id'], 'project_mismatch')
    for key, value in unit['model'].items():
        require(request.get(key) == value, 'model_constraint:' + key)
    require(bool(request.get('idempotency_key')), 'idempotency_key_missing')
    # Upstream requirements cannot be weakened by editing packet-local locks.
    locks = copy.deepcopy(d['locks'])
    locks['required_references'] = unit['required_references']
    errors, target = refs.validate_request(d['imports'], d['request'], locks, require_bindings=True)
    require(not errors, 'request_reference_check:' + '|'.join(errors))
    basis_root = Path(basis_path).parent
    shot = reviewed_shot(unit, basis_root)
    check_rule_reads(request, unit, d['semantics'])
    review_only = None
    if local_h3(request):
        require('references' in request, 'h3_reference_request_required')
        require('prompt_intent' in unit, 'director_prompt_intent_required')
        intent = strict_load(verified(unit['prompt_intent'], basis_root))
        if 'review_only' in intent:
            review_only = intent['review_only']
            require(request.get('image_guidance') == 'first_frame' and isinstance(review_only, dict)
                    and review_only.keys() <= shot['references'].keys(), 'review_only_requires_first_frame')
            for source in review_only.values():
                verified(source, basis_root)
            require({row['key'] for row in d['imports']} ==
                    {row['key'] for row in unit['required_references']}, 'unsigned_first_frame_input')
    versions = check_shot_inputs(shot, request, d['imports'], base, review_only)
    audit = refs.validate(d['imports'], d['audit'], base, target)
    require(not audit['errors'], 'reference_provenance_check:' + '|'.join(audit['errors']))
    provenance = {r['key']: r for r in d['audit']['references']}
    for key, kind in unit.get('provenance', {}).items():
        item = provenance[key]
        require(item.get('source_kind') == kind, 'reference_provenance_relabel:' + key)
        if kind == 'blender_actor_proxy':
            require(item.get('role') in {'space', 'camera'}, 'proxy_not_performance:' + key)
    signed_events = shot.get('direction', {}).get('events', []) if 'references' in request else []
    check_events(d['action'], unit, signed_events)
    check_camera(d['camera'], unit, base)
    check_preparation_evidence(request, unit, d, base, fingerprints)
    if 'references' in request:
        check_execution(request, unit, d, fingerprints)
    core = {k: v for k, v in request.items() if k not in {'seed', 'idempotency_key', 'title'}}
    core_sha256 = refs.request_digest(core)
    if unit.get('repeat_defect'):
        previous = unit.get('previous_core_sha256')
        require(core_sha256 != previous, 'seed_only_retry')
    for key, domain in required_semantic_checks(unit).items():
        item = d['semantics']['checks'].get(key, {})
        require(item.get('fingerprint') == fingerprints.get(domain) and domain in fingerprints,
                'semantic_stale:' + key)
        require(item.get('outcome') == 'pass', 'semantic_not_passed:' + key)
        require(item.get('reviewer') and item.get('observation') and item.get('evidence'),
                'semantic_observation_missing:' + key)
        for evidence in item['evidence']:
            verified(evidence, base)
    if unit.get('repeat_defect'):
        require(isinstance(previous, str) and re.fullmatch(r'[a-f0-9]{64}', previous),
                'previous_core_sha256_required')
    mapping = check_compiled_prompt(request, unit, basis_root, shot, d['imports'], d.get('prompt_preflight'))
    return {'unit': packet['unit'], 'crew_binding': unit.get('crew_task'), 'prompt_mapping': mapping, 'record_check_passed': True, 'visual_quality_verified': False,
            'expected_digest': d['prompt_preflight']['input_digest'] if mapping is not None else None,
            'fixed_versions': versions,
            'review_record': {'sessions': unit['sessions'], 'semantics_sha256': packet['semantics']['sha256'],
                              'rule_reads': d['semantics']['rule_reads'],
                              'execution': d['semantics'].get('execution')},
            'request_sha256': refs.request_digest(d['request']), 'core_sha256': core_sha256, 'fingerprints': fingerprints,
            'request': d['request'], 'warnings': audit['warnings']}


def atomic_write(path, value):
    path = Path(path)
    fd, temp = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        # On Windows a concurrent recovery reader can briefly block replacement.
        # Only retry the same flushed file, never the provider request.
        for attempt in range(5):
            try:
                os.replace(temp, path)
                break
            except PermissionError as exc:
                if getattr(exc, 'winerror', None) not in (5, 32) or attempt == 4:
                    raise
                time.sleep(0.01 * 2**attempt)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def receipt_task_id(response):
    task_id = response.get('video_task_id') or response.get('task_id')
    return task_id if isinstance(task_id, str) and task_id.strip() else None


def reference_receipt_error(record, response):
    """Check the accepted task against the preflight for this exact submission."""
    try:
        request = record['request'].get('arguments', record['request'])
        if 'image_guidance' in request:
            require(response.get('image_guidance') == request['image_guidance'],
                    'accepted_image_guidance_changed_or_missing')
        rows = prompt_mapping(response, request)
        require(refs.request_digest(rows) == record['reference_mapping_sha256'],
                'accepted_reference_mapping_changed')
    except GateError as exc:
        return str(exc)
    return None


def recover_existing(packet, basis_sha256, journal, adapter, basis=None):
    old = strict_load(journal)
    require(old.get('basis_sha256') == basis_sha256, 'journal_basis_mismatch')
    require(refs.request_digest(old['request']) == old.get('request_sha256'), 'journal_request_changed')
    stored = strict_load(packet)
    if 'basis_sha256' in stored:
        require(stored['basis_sha256'] == basis_sha256, 'packet_basis_mismatch')
    if 'unit' in old:
        require(stored.get('unit') == old['unit'], 'journal_unit_mismatch')
    else:
        # Historical journals did not save the unit. Use its bound request
        # to disambiguate two shots in the same frozen multi-unit basis.
        path = verified(stored['request'], Path(packet).parent)
        require(refs.request_digest(strict_load(path)) == old['request_sha256'], 'journal_unit_mismatch')
    binding = None
    if basis is not None and Path(basis).is_file():
        require(refs.digest(basis) == basis_sha256, 'upstream_basis_changed')
        original = strict_load(basis)
        unit = original.get('units', {}).get(stored.get('unit'), {})
        binding = unit.get('crew_task')
        if binding is not None:
            validate_crew_binding(binding)
            request = old['request'].get('arguments', old['request'])
            require(request.get('project_id') == original['project_id'], 'project_mismatch')
    if 'crew_binding' in old:
        require(binding == old['crew_binding'], 'journal_crew_round_mismatch')
    acknowledged = receipt_task_id(old.get('response', {}))
    if acknowledged:
        require(old.get('task_id') in (None, acknowledged)
                and all(old['response'].get(k, acknowledged) == acknowledged
                        for k in ('task_id', 'video_task_id')), 'journal_receipt_task_mismatch')
        old['task_id'] = acknowledged
    result = adapter.recover(old)
    if binding is not None:
        result['crew_binding'] = binding
    if old.get('reference_mapping_sha256') and result.get('state') == 'recovered':
        receipt = old.get('response', {})
        current = result.get('recovery')
        if isinstance(current, dict) and 'reference_mapping' in current:
            receipt = current
        error = (reference_receipt_error(old, receipt) if receipt
                 else 'accepted_reference_mapping_unconfirmed')
        if error:
            result.update(state='reconciliation_required', reference_receipt_error=error)
    return result


def validate_crew_binding(binding):
    require(isinstance(binding, dict) and set(binding) == {'task_id', 'generation', 'input_revision_id'} and all(
        isinstance(binding.get(key), str) and binding[key].strip()
        for key in ('task_id', 'generation', 'input_revision_id')), 'crew_binding_incomplete')


def check_crew_clock(binding, project, adapter):
    lease = os.environ.get('VF_CREW_LEASE_TOKEN')
    if binding is None and lease is None:
        return
    validate_crew_binding(binding)
    require(isinstance(lease, str) and re.fullmatch(r'[0-9a-f]{64}', lease),
            'crew_lease_unavailable')
    status = adapter.call('project.crew_task', {
        'action': 'status', 'project_id': project, 'task_id': binding['task_id'],
        'generation': binding['generation'], 'lease_token': lease})
    state = status.get('state', {})
    require(state.get('generation') == binding['generation'], 'crew_generation_changed')
    assignment = state.get('assignment', {})
    require(assignment.get('input_revision_id') == binding['input_revision_id']
            and assignment.get('kind') == 'crew', 'crew_assignment_changed')
    require(state.get('phase') == 'working', 'crew_task_not_working')
    require(status.get('timed_out') is False and type(status.get('remaining_ms')) is int
            and status['remaining_ms'] > 0, 'crew_budget_unavailable')


def submit(packet, basis, basis_sha256, journal, adapter):
    """Adapter.preflight/create take the exact request. Existing journals only recover."""
    journal = Path(journal)
    if journal.exists():
        return recover_existing(packet, basis_sha256, journal, adapter, basis)
    checked = check(packet, basis, basis_sha256)
    frozen = json.loads(json.dumps(checked['request'], allow_nan=False))
    frozen_hash = refs.request_digest(frozen)
    project = frozen.get('arguments', frozen)['project_id']
    check_crew_clock(checked['crew_binding'], project, adapter)
    if isinstance(adapter, _StationMediaAdapter):
        verify_shot_versions(adapter, project, checked['fixed_versions'])
    service = adapter.preflight(copy.deepcopy(frozen))
    if checked.get('expected_digest'):
        require(service.get('input_digest') == checked['expected_digest'], 'preflight_input_digest_changed')
    if checked.get('prompt_mapping') is not None:
        require(prompt_mapping(service, frozen.get('arguments', frozen)) == checked['prompt_mapping'],
                'prompt_service_mapping_changed')
    again = check(packet, basis, basis_sha256)
    require(again['fingerprints'] == checked['fingerprints'] and
            again.get('fixed_versions') == checked.get('fixed_versions') and
            again.get('review_record') == checked.get('review_record') and
            again['request_sha256'] == frozen_hash, 'input_changed_during_preflight')
    record = {'state': 'submission_unknown', 'request': frozen, 'request_sha256': frozen_hash,
              'shot_inputs_checked': True, 'unit': again['unit'],
              'basis_sha256': basis_sha256, 'fingerprints': checked['fingerprints'],
              'core_sha256': checked['core_sha256']}
    if again['crew_binding'] is not None:
        record['crew_binding'] = again['crew_binding']
    if 'review_record' in again:
        record['review_record'] = again['review_record']
    input_digest = service.get('input_digest') if isinstance(service, dict) else None
    if isinstance(input_digest, str) and re.fullmatch(r'sha256:[0-9a-f]{64}', input_digest):
        record['preflight_input_digest'] = input_digest
    if checked.get('prompt_mapping') is not None:
        record['reference_mapping_sha256'] = refs.request_digest(checked['prompt_mapping'])
    # Publish a fully written reservation before any network side effect.
    fd, temp = tempfile.mkstemp(prefix='.' + journal.name, dir=journal.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(record, stream, ensure_ascii=False, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        # Recheck after service preflight, full input validation and staging.
        if isinstance(adapter, _StationMediaAdapter):
            verify_shot_versions(adapter, project, again['fixed_versions'])
        check_crew_clock(again['crew_binding'], project, adapter)
        try:
            os.link(temp, journal)
        except (FileExistsError, PermissionError):
            # Windows may report access denied when a competing writer won.
            if not journal.is_file():
                raise
            return recover_existing(packet, basis_sha256, journal, adapter, basis)
    finally:
        os.unlink(temp)
    # A failed response may follow successful creation; the reservation survives.
    response = adapter.create(copy.deepcopy(frozen))
    record.update({'state': 'submitted', 'response': response})
    task_id = receipt_task_id(response)
    if task_id:
        record['task_id'] = task_id
        if any(response.get(k, task_id) != task_id for k in ('task_id', 'video_task_id')):
            record.update(state='reconciliation_required', reference_receipt_error='journal_receipt_task_mismatch')
        elif 'reference_mapping_sha256' in record:
            error = reference_receipt_error(record, response)
            if error:
                record.update(state='reconciliation_required', reference_receipt_error=error)
    else:
        record['state'] = 'submission_unknown'
    atomic_write(journal, record)
    return record


def reject_submission_controls(saved):
    fields = set(saved)
    if isinstance(saved.get('arguments'), dict):
        fields.update(saved['arguments'])
    removed = fields & {"budget_limit", "budget_unit", "price_ceiling", "total_budget", "budget_per_call",
                "points", "platform_points", "budget", "quote_id", "approval", "approved",
                "approval_id", "budget_approved"}
    if removed:
        raise GateError('unsupported_parameter: ' + sorted(removed)[0])


class _StationMediaAdapter:
    """Both Station clients must re-resolve fixed versions before admission and before dispatch."""


class ImageMCPAdapter(_StationMediaAdapter):
    """Submit the already imported inputs of a reviewed shot through Studio Image."""
    def __init__(self, image_client_path):
        spec = importlib.util.spec_from_file_location('_film_image_client', image_client_path)
        self.client = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(Path(image_client_path).resolve().parent))
        try:
            spec.loader.exec_module(self.client)
        finally:
            sys.path.pop(0)
        self.url, self.token = self.client.load_config()
        require(self.client.is_mcp_endpoint(self.url), 'studio_image_mcp_required')
        self.admitted_digest = None

    def call(self, tool, args):
        return self.client.call_mcp_tool(self.url, self.token, tool, args)

    def preflight(self, saved):
        self.admitted_digest = None
        reject_submission_controls(saved)
        args = saved['arguments']
        require(saved.get('name') in {'image.create', 'image.edit'} and 'references' not in args,
                'image_tool_required')
        if saved['name'] == 'image.edit':
            require(bool(args.get('source_artifact_id')), 'image_edit_source_required')
        engines = self.call('image.capabilities', {})['engines']
        choices = [e for e in engines if e['engine'] == args['engine'] and e.get('enabled') is True
                   and args['model'] in [e.get('model'), *e.get('supported_models', [])]]
        require(len(choices) == 1, 'image_engine_or_model_unavailable')
        caps = choices[0]
        limits = caps.get('limits', {})
        maximum = limits.get('max_reference_images', caps.get('max_reference_images'))
        count = len(args.get('reference_artifact_ids', [])) + int(bool(args.get('source_artifact_id')))
        if maximum is None and count:
            maximum = {'google-flow': 3, 'gemini': 6}.get(args['engine'])
        if maximum is not None:
            require(count <= maximum, 'image_reference_capacity_exceeded')
        self.admitted_digest = refs.request_digest(saved)

    def create(self, saved):
        require(self.admitted_digest == refs.request_digest(saved), 'preflight_required')
        self.admitted_digest = None
        return self.call(saved['name'], saved['arguments'])

    def recover(self, record):
        pending = {'state': 'reconciliation_required', 'request_sha256': record.get('request_sha256')}
        task_id = record.get('task_id')
        if not task_id:
            return pending
        try:
            status = self.call('image.status', {'task_id': task_id})
        except self.client.ImageClientError as exc:
            status = {'error': str(exc)}
        if not status.get('status'):
            return {**pending, 'task_id': task_id, 'recovery': status}
        require(status.get('task_id') == task_id, 'recovery_task_mismatch')
        return {'state': 'recovered', 'task_id': task_id, 'recovery': status}


def check_timeline_audio(quote):
    """Match the H3 preflight clock to the PCM duration accepted by Studio."""
    clock = quote.get('timeline_audio')
    output = quote.get('resolved_output')
    error = 'timeline_audio_preflight_mismatch'
    require(quote.get('audio_guidance') == 'timeline' and isinstance(clock, dict)
            and isinstance(output, dict), error)
    require(all(type(clock.get(key)) is int for key in
                ('sample_rate', 'sample_count', 'start_frame', 'target_frames')), error)
    rate, samples, frames = clock['sample_rate'], clock['sample_count'], clock['target_frames']
    require(clock['start_frame'] == 0 and rate > 0 and samples > 0 and frames > 0
            and frames == output.get('frames') and output.get('fps') == 24, error)
    # The Studio WAV validator permits one sample of rounding at 24 fps.
    require(abs(samples * 24 - frames * rate) <= 24, error)


class MCPAdapter(_StationMediaAdapter):
    """Load the installed Video client explicitly; no copy of its service API."""
    def __init__(self, video_client_path):
        path = Path(video_client_path).resolve()
        sys.path.insert(0, str(path.parent))
        try:
            spec = importlib.util.spec_from_file_location('_production_video_client', path)
            self.client = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = self.client
            spec.loader.exec_module(self.client)
        finally:
            sys.path.pop(0)
        self.config = self.client.load_mcp_config()
        self.inventory = None
        self.admitted_digest = None

    def call(self, tool, args):
        return self.client.call_mcp_tool(self.config, tool, args)

    def preflight(self, saved):
        self.admitted_digest = None
        reject_submission_controls(saved)
        c = self.client
        require(not str(saved.get('name', '')).startswith('image.'), 'video_tool_required')
        self.inventory = c.check_mcp_tools(self.config)
        args = saved.get('arguments', saved)
        tool = saved.get('tool', self.inventory['create_tool'])
        require(tool == self.inventory['create_tool'], 'create_tool_changed')
        _, _, selected = c.select_route(self.inventory['capabilities'], args.get('route'), args.get('model'))
        c.validate_capability(args, selected)
        c.validate_tool(self.inventory, tool, args)
        require('video.preflight' in self.inventory['tools'], 'registered_preflight_missing')
        # Creation metadata is not accepted by the registered preflight protocol.
        preflight = {k: v for k, v in args.items() if k not in {'idempotency_key', 'title'}}
        c.validate_tool(self.inventory, 'video.preflight', preflight)
        quote = c.call_mcp_tool(self.config, 'video.preflight', preflight)
        if args.get('route') == 'grok':
            approval = saved.get('grok_approval') if 'arguments' in saved else None
            require(isinstance(approval, dict) and approval.get('attempt') == args.get('idempotency_key')
                    and args.get('idempotency_key') and approval.get('service_sha256'),
                    'grok_authorized_attempt_required')
            require(callable(getattr(c, 'grok_preview_terms', None)), 'video_budget_client_required')
            c.grok_preview_terms(self.config, self.inventory, args, quote, selected, approval['service_sha256'])
        if local_h3(args):
            check_h3_preflight(args, quote)
        else:
            require(isinstance(quote, dict) and quote.get('can_submit') is True
                    and not quote.get('error') and not quote.get('blocked_reason'),
                    'service_preflight_not_ready')
        self.admitted_digest = refs.request_digest(saved)
        return quote

    def create(self, saved):
        require(self.inventory is not None and
                getattr(self, 'admitted_digest', None) == refs.request_digest(saved), 'preflight_required')
        self.admitted_digest = None
        return self.client.call_mcp_tool(self.config, self.inventory['create_tool'], saved.get('arguments', saved))

    def find_recorded_attempt(self, record):
        """Locate a lost receipt without replaying the frozen request."""
        digest = record.get('preflight_input_digest')
        if not isinstance(digest, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
            return None
        request = record['request'].get('arguments', record['request'])
        scope = {'project_id': request['project_id']}
        if request.get('route'):
            scope['route'] = request['route']
        key = request.get('idempotency_key')
        if not scope['project_id'] or not key:
            return None
        if local_h3(request):
            # Operator tasks do not necessarily appear in the local Video list.
            lookup = {'project_id': scope['project_id'], 'idempotency_key': key}
            inventory = self.client.check_mcp_tools(self.config, read_only=True)
            if 'video.status' not in inventory['tools']:
                return None
            hit = self.client._call_inventory_tool(self.config, inventory, 'video.status', lookup)
            task = receipt_task_id(hit)
            if (not task or hit.get('error') or not hit.get('status')
                    or hit.get('task_id') != task or hit.get('video_task_id') != task
                    or any(hit.get(k) != v for k, v in lookup.items())
                    or hit.get('request_id', key) != key
                    or hit.get('input_digest', digest) != digest):
                return None
            return task
        offset = 0
        while True:
            page = self.call('video.list', {**scope, 'limit': 100, 'offset': offset})
            rows = page['tasks']
            for row in rows:
                if row.get('idempotency_key') != key or any(row.get(k) != v for k, v in scope.items()):
                    continue
                # The service reserves this key per project. Never infer identity
                # from a similar prompt, title, or a result from a different edit.
                return receipt_task_id(row) if row.get('input_digest') == digest else None
            offset += len(rows)
            if not rows or offset >= page['total']:
                return None

    def recover(self, record):
        pending = {'state': 'reconciliation_required', 'request_sha256': record.get('request_sha256')}
        task_id = record.get('task_id')
        try:
            if not task_id:
                task_id = self.find_recorded_attempt(record)
            if not task_id:
                return pending
            status = self.client.mcp_status(self.config, task_id)
        except self.client.MCPToolError as exc:
            status = {'error': exc.error}
        except self.client.ClientError:
            return {**pending, 'task_id': record.get('task_id')}
        if not status.get('status'):
            return {**pending, 'task_id': task_id, 'recovery': status}
        returned_id = status.get('video_task_id') or status.get('task_id')
        require(returned_id == task_id and all(status.get(k, task_id) == task_id
                for k in ('task_id', 'video_task_id')), 'recovery_task_mismatch')
        saved = record.get('request', {})
        request = saved.get('arguments', saved)
        if local_h3(request):
            expected = {'project_id': request['project_id'], 'request_id': request['idempotency_key'],
                        'route': request['route']}
            if 'image_guidance' in request:
                expected['image_guidance'] = request['image_guidance']
            if (any(status.get(k) != v for k, v in expected.items())
                    or status.get('idempotency_key', expected['request_id']) != expected['request_id']
                    or 'input_digest' in status and status['input_digest'] != record.get('preflight_input_digest')):
                return {**pending, 'task_id': record.get('task_id'),
                        'reference_receipt_error': 'recovery_submission_mismatch'}
            if not record.get('task_id') and not record.get('reference_mapping_sha256'):
                return {**pending, 'task_id': task_id, 'recovery': status,
                        'reference_receipt_error': 'accepted_reference_mapping_unconfirmed'}
        return {'state': 'recovered', 'task_id': task_id, 'recovery': status}


def shot_budget(checked, client):
    """Quote the checked business request without preflight, admission or a journal."""
    saved = checked['request']
    reject_submission_controls(saved)
    args = saved.get('arguments', saved)
    require(isinstance(args, dict) and args.get('project_id'), 'project_required')
    require(refs.request_digest(saved) == checked['request_sha256'], 'request_changed')
    target = saved.get('name', saved.get('tool', 'video.create'))
    require(saved.get('tool', target) == target, 'create_tool_changed')
    values = {k: v for k, v in args.items() if k != 'idempotency_key'}
    if target in {'image.create', 'image.edit'}:
        require(saved.get('name') == target and 'arguments' in saved, 'image_tool_required')
        adapter = ImageMCPAdapter(client)
        c = adapter.client
        require(callable(getattr(c, '_muse_quote_arguments', None))
                and callable(getattr(c, '_check_muse_quote', None)), 'image_budget_client_required')
        try:
            business = c._muse_quote_arguments(values)
        except c.ImageClientError:
            raise GateError('image_channel_model_mismatch') from None
        receipt = adapter.call('image.budget', {'tool': target, 'arguments': business})
        require(c.valid_budget_reply(receipt, target), 'invalid_budget_reply')
        try:
            c._check_muse_quote(business, receipt)
        except c.ImageClientError:
            raise GateError('invalid_budget_reply') from None
    else:
        require(target == 'video.create', 'video_tool_required')
        values.pop('title', None)
        adapter = MCPAdapter(client)
        receipt = adapter.client.query_budget(adapter.config, target, values)
    return receipt


def main():
    if sys.argv[1:2] == ['grok-shot']:
        import video_client
        return video_client.grok_shot.cli(video_client)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['fingerprints', 'check', 'budget', 'submit-image', 'submit-video', 'recover-video'])
    parser.add_argument('--packet', type=Path, required=True)
    parser.add_argument('--basis', type=Path, required=True)
    parser.add_argument('--basis-sha256', required=True)
    parser.add_argument('--client', type=Path, help='Installed Image or Video client script')
    parser.add_argument('--journal', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'fingerprints':
            _, _, unit, inputs, fingerprints = load_inputs(args.packet, args.basis, args.basis_sha256)
            request = inputs['request'].get('arguments', inputs['request'])
            result = fingerprint_report(unit, inputs['semantics'].get('checks', {}), fingerprints, request)
        elif args.command == 'budget':
            if not args.client or args.journal:
                parser.error('budget requires --client and does not use --journal')
            checked = check(args.packet, args.basis, args.basis_sha256)
            try:
                result = shot_budget(checked, args.client)
            except GateError:
                raise
            except Exception:
                raise GateError('budget_query_failed') from None
        elif args.command == 'check':
            result = check(args.packet, args.basis, args.basis_sha256)
            result.pop('request')
            result.pop('crew_binding')
        else:
            if not args.client or not args.journal:
                parser.error('submission requires --client and --journal')
            adapter = ImageMCPAdapter(args.client) if args.command == 'submit-image' else MCPAdapter(args.client)
            if args.command == 'recover-video':
                # No fall-through to submit, even if the journal is absent or disappears.
                require(args.journal.is_file(), 'original_journal_required')
                result = recover_existing(args.packet, args.basis_sha256, args.journal, adapter, args.basis)
            else:
                result = submit(args.packet, args.basis, args.basis_sha256, args.journal, adapter)
            result = {k: result[k] for k in ('state', 'task_id', 'crew_binding', 'request_sha256', 'recovery', 'status', 'reference_receipt_error') if k in result}
            if result.get('state') in {'reconciliation_required', 'submission_unknown'}:
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 2
    except (KeyError, IndexError, AttributeError, TypeError, ValueError, RuntimeError, OSError) as exc:
        result = {'record_check_passed': False, 'error': str(exc) if isinstance(exc, GateError) else type(exc).__name__}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result.get('record_check_passed') is False else 0


if __name__ == '__main__':
    raise SystemExit(main())
