#!/usr/bin/env python3
"""Local production handoff. Validates records, not perception or authorization."""
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile

from check_edit import check_edit
from project_review import prior_decision, recorded_events, render_event
import validate_reference_reuse as refs
import validate_visual_review as visual

VERSION = '1'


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
    return refs.request_digest({p.name: refs.digest(p) for p in
                               (Path(__file__), Path(refs.__file__), Path(visual.__file__))})


def load_inputs(packet_path, basis_path, basis_sha256):
    packet_path, basis_path = Path(packet_path), Path(basis_path)
    require(refs.digest(basis_path) == basis_sha256, 'upstream_basis_changed')
    basis, packet = strict_load(basis_path), strict_load(packet_path)
    require(packet.get('basis_sha256') == basis_sha256, 'packet_basis_mismatch')
    base = packet_path.parent
    unit = basis['units'][packet['unit']]
    data = {}
    for key in ('request', 'imports', 'audit', 'locks', 'action', 'camera', 'semantics'):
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


def check_events(action, unit):
    state = copy.deepcopy(action['initial'])
    seen = set()
    events = action['events']
    require(bool(events), 'action_events_missing')
    for event in events:
        key = event['id']
        require(key not in seen, 'duplicate_event')
        require(set(event.get('after', [])) <= seen, 'event_order_conflict:' + key)
        require(all(state.get(k) == v for k, v in event['requires'].items()),
                'event_precondition_conflict:' + key)
        require(bool(event.get('description')), 'event_description_missing')
        state.update(event['sets'])
        seen.add(key)
    require(set(unit['required_events']) <= seen, 'required_event_missing')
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
    require(index.get('version') == 2, 'scene_index_requires_current_views')
    shot = index['shots'][unit['shot_id']]
    require(index['book_sha256'] == unit['book_sha256'], 'scene_book_revision_changed')
    require(shot['space_sha256'] == unit['camera']['blend_sha256']
            and shot['camera'] == unit['camera'].get('id'), 'shot_camera_or_space_changed')
    actors = unit['review_requirements']['actors']
    require(set(shot['actors']) == set(actors), 'shot_roster_changed')
    expected = shot['references']

    def asset(key, role, **binding):
        item = expected.get(key, {})
        require(item.get('role') == role and all(item.get(k) == v for k, v in binding.items()),
                'shot_asset_binding:' + key)
        return item['sha256']

    for name, actor in shot['actors'].items():
        require(asset(actor['face'], 'identity', character_id=name) == actors[name]['original_identity']
                and asset(actor['look'], 'wardrobe', character_id=name) == actors[name]['approved_look'],
                'shot_actor_baseline:' + name)
        views = actor.get('views', {})
        require(set(views) == {'front', 'side', 'back'}, 'body_views_missing:' + name)
        binding = {'character_id': name, 'look_id': actor['look']}
        if 'board' in actor:
            asset(actor['board'], 'body_board', **binding)
            hashes = expected[actor['board']]['source_views']
            require(set(hashes) == set(views), 'board_source_views_missing:' + name)
        else:
            hashes = {angle: asset(key, 'body_view', angle=angle, **binding) for angle, key in views.items()}
        require(len(set(hashes.values())) == 3, 'body_views_repeated:' + name)
    frame_hashes = {asset(key, 'camera_frame', camera_id=shot['camera'], space_sha256=shot['space_sha256'])
                    for key in shot['camera_frames']}
    require(len(frame_hashes) >= (2 if unit['camera'].get('moving') else 1), 'shot_camera_frames_missing')
    for key in shot['props']:
        asset(key, 'prop')
    return shot


def check_shot_inputs(shot, request, imports, base):
    slots, _ = refs.input_slots(request)
    used_images = {slot['artifact_id'] for slot in slots if slot['slot'].startswith(
        ('references.images.', 'reference_artifact_ids.')) or slot['slot'] == 'source_artifact_id'}
    images = {r['key']: r for r in imports if r['artifact_id'] in used_images}
    for key, asset in shot['references'].items():
        record = images.get(key, {})
        require(record.get('sha256') == asset['sha256'], 'shot_image_missing_or_changed:' + key)
        receipt = strict_load(verified(record.get('receipt'), base))
        artifact = receipt.get('artifact', receipt)
        require(artifact.get('project_id') == request['project_id'] and
                artifact.get('artifact_id', artifact.get('video_artifact_id')) == record['artifact_id'] and
                artifact.get('sha256') == record['sha256'], 'shot_import_receipt_mismatch:' + key)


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

    if request.get('image_guidance') == 'first_frame':
        quality = observation('input_quality')
        images = request.get('references', {}).get('images', [])
        require(bool(images), 'quality_first_frame_missing')
        imported = [x for x in data['imports'] if x.get('artifact_id') == images[0]['artifact_id']]
        require(len(imported) == 1, 'quality_first_frame_ambiguous')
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
    check_shot_inputs(reviewed_shot(unit, Path(basis_path).parent), request, d['imports'], base)
    audit = refs.validate(d['imports'], d['audit'], base, target)
    require(not audit['errors'], 'reference_provenance_check:' + '|'.join(audit['errors']))
    provenance = {r['key']: r for r in d['audit']['references']}
    for key, kind in unit.get('provenance', {}).items():
        item = provenance[key]
        require(item.get('source_kind') == kind, 'reference_provenance_relabel:' + key)
        if kind == 'blender_actor_proxy':
            require(item.get('role') in {'space', 'camera'}, 'proxy_not_performance:' + key)
    check_events(d['action'], unit)
    check_camera(d['camera'], unit, base)
    check_preparation_evidence(request, unit, d, base, fingerprints)
    required = dict(unit['semantic_checks'])
    if unit.get('repeat_defect'):
        core = {k: v for k, v in request.items() if k not in {'seed', 'idempotency_key', 'title'}}
        require(refs.request_digest(core) != unit.get('previous_core_sha256'), 'seed_only_retry')
        required['method_change'] = 'visual'
    for key, domain in required.items():
        item = d['semantics']['checks'].get(key, {})
        require(item.get('fingerprint') == fingerprints.get(domain) and domain in fingerprints,
                'semantic_stale:' + key)
        require(item.get('outcome') == 'pass', 'semantic_not_passed:' + key)
        require(item.get('reviewer') and item.get('observation') and item.get('evidence'),
                'semantic_observation_missing:' + key)
        for evidence in item['evidence']:
            verified(evidence, base)
    return {'record_check_passed': True, 'visual_quality_verified': False,
            'request_sha256': refs.request_digest(d['request']), 'fingerprints': fingerprints,
            'request': d['request'], 'warnings': audit['warnings']}


def atomic_write(path, value):
    path = Path(path)
    fd, temp = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def submit(packet, basis, basis_sha256, journal, adapter):
    """Adapter.preflight/create take the exact request. Existing journals only recover."""
    journal = Path(journal)
    if journal.exists():
        old = strict_load(journal)
        return adapter.recover(old)  # Do not block recovery on obsolete input checks.
    # The legacy v2 adapter is retained for read-only recovery of historical shots.
    require(not isinstance(adapter, (ImageMCPAdapter, MCPAdapter)), 'new_shots_require_crew_shot_gate')
    checked = check(packet, basis, basis_sha256)
    frozen = json.loads(json.dumps(checked['request'], allow_nan=False))
    frozen_hash = refs.request_digest(frozen)
    adapter.preflight(copy.deepcopy(frozen))
    again = check(packet, basis, basis_sha256)
    require(again['fingerprints'] == checked['fingerprints'] and
            again['request_sha256'] == frozen_hash, 'input_changed_during_preflight')
    record = {'state': 'submission_unknown', 'request': frozen, 'request_sha256': frozen_hash,
              'shot_inputs_checked': True,
              'basis_sha256': basis_sha256, 'fingerprints': checked['fingerprints']}
    # Persist before any side effect; O_EXCL arbitrates concurrent submitters.
    try:
        fd = os.open(journal, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return adapter.recover(strict_load(journal))
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        json.dump(record, stream, ensure_ascii=False, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    response = adapter.create(copy.deepcopy(frozen))  # exception leaves unknown; never auto retry.
    record.update({'state': 'submitted', 'response': response})
    task_id = response.get('video_task_id', response.get('task_id'))
    if task_id:
        record['task_id'] = task_id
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


class ImageMCPAdapter:
    """Submit the already imported inputs of a reviewed shot through Studio Image."""
    def __init__(self, image_client_path):
        spec = importlib.util.spec_from_file_location('_film_image_client', image_client_path)
        self.client = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.client)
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
        if maximum is None:
            maximum = {'google-flow': 3, 'gemini': 6}.get(args['engine'])
        count = len(args.get('reference_artifact_ids', [])) + int(bool(args.get('source_artifact_id')))
        if maximum is not None:
            require(count <= maximum, 'image_reference_capacity_exceeded')
        self.admitted_digest = refs.request_digest(saved)

    def create(self, saved):
        require(self.admitted_digest == refs.request_digest(saved), 'preflight_required')
        self.admitted_digest = None
        return self.call(saved['name'], saved['arguments'])

    def recover(self, record):
        return recover_status(record, lambda task: self.call('image.status', {'task_id': task}), 'task_id')


def recover_status(record, lookup, field):
    task = record.get('task_id')
    pending = {'state': 'reconciliation_required', 'request_sha256': record.get('request_sha256')}
    if not task:
        return pending
    pending['task_id'] = task
    try:
        status = lookup(task)
    except Exception:
        return pending
    if not isinstance(status, dict) or not status.get('status'):
        return pending
    require((status.get(field) or status.get('task_id')) == task, 'recovery_task_mismatch')
    return {'state': 'recovered', 'task_id': task, 'status': status['status'], 'recovery': status}


class MCPAdapter:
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

    def preflight(self, saved):
        self.admitted_digest = None
        reject_submission_controls(saved)
        c = self.client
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
        # Local H3 returns validated+resolved_output; priced channels may return can_submit.
        local_validated = (args.get('route') == 'h3-fasth3'
            and args.get('model') == 'minimax-h3-ref2va'
            and quote.get('status') == 'validated'
            and isinstance(quote.get('input_digest'), str)
            and quote['input_digest'].startswith('sha256:')
            and len(quote['input_digest']) == 71
            and isinstance(quote.get('resolved_output'), dict)
            and all(type(quote['resolved_output'].get(k)) is int
                    and quote['resolved_output'][k] > 0 for k in ('frames', 'width', 'height'))
            and isinstance(quote.get('prompt'), str)
            and quote['prompt'].strip() == args.get('prompt', '').strip()
            and quote.get('image_guidance') == args.get('image_guidance')
            and quote.get('can_submit', True) is True)
        require(not quote.get('error') and not quote.get('blocked_reason')
                and (quote.get('can_submit') is True or local_validated),
                'service_preflight_not_ready')
        self.admitted_digest = refs.request_digest(saved)

    def create(self, saved):
        require(self.inventory is not None and
                getattr(self, 'admitted_digest', None) == refs.request_digest(saved), 'preflight_required')
        self.admitted_digest = None
        return self.client.call_mcp_tool(self.config, self.inventory['create_tool'], saved.get('arguments', saved))

    def recover(self, record):
        return recover_status(record, lambda task: self.client.mcp_status(self.config, task), 'video_task_id')


def adopted_interval(report, unit, observed, candidate_sha):
    """Check each observed event against the frames consumed by the edit."""
    decision = report['cut_decision']
    require(decision['source'] == candidate_sha, 'edit_candidate_mismatch')
    events = {}
    for key in unit['required_events']:
        item = observed[key]
        events[key] = [item['frame'], item.get('end_frame_exclusive', item['frame'] + 1)]
    cut = {**decision, 'events': events}
    try:
        mapping = check_edit({'timeline_fps': decision['timeline_fps'],
            'required_events': [], 'min_visible_frames': unit.get('min_visible_frames', {}), 'cuts': [cut]})
    except (ValueError, TypeError, KeyError, ZeroDivisionError) as exc:
        raise GateError('invalid_adopted_interval:' + str(exc)) from exc
    for before, after in unit.get('event_order', []):
        require(mapping['events'][before][0] < mapping['events'][after][0], 'edit_event_order_conflict')
    return {'decision': decision, 'mapping': mapping}


def approved_cut_events(report, unit, current, base):
    """Bind the explicit human decisions to this version, cut and required dimensions."""
    approval = current.get('cut_approval')
    require(isinstance(approval, dict), 'cut_approval_record_required')
    book = verified(approval['review_document'], base).read_bytes().decode('utf-8')
    entries, _ = recorded_events(book)
    superseded = {prior_decision(eid, body) for eid, body in entries.items()}
    decision = report['cut_decision']
    binding = {'unit': report['unit'], 'basis_sha256': report['basis']['sha256'],
               'decision_sha256': refs.request_digest(decision)}
    required = {'video', 'audio', 'cut'} | set(unit.get('approval_dimensions', []))
    accepted = set()
    ids = []
    for ref in approval['events']:
        event = strict_load(verified(ref, base))
        _, body = render_event(event)
        require(entries.get(event['id']) == body and event['kind'] == 'human_decision'
                and event['purpose'] == 'approved_video' and event.get('decision') == 'approved',
                'human_cut_decision_required')
        require(event['id'] not in superseded, 'human_cut_decision_superseded')
        require(event.get('adoption') == binding, 'approved_cut_or_basis_changed')
        require(any(item['sha256'] == decision['source'] for item in event['materials']),
                'approved_cut_source_changed')
        accepted.add(event['dimension'])
        ids.append(event['id'])
    require(required <= accepted, 'approved_cut_dimension_missing')
    return ids


def adopt(report_path, selection_path, expected_selection_sha256, *, purpose='approved_video'):
    """Atomically replace local edit selection, not an encoded film or approval."""
    report_path, selection_path = Path(report_path), Path(selection_path)
    base, report = report_path.parent, strict_load(report_path)
    verify_tree(report, base)
    basis_path = verified(report['basis'], base)
    unit = strict_load(basis_path)['units'][report['unit']]
    review_requirements = unit['review_requirements']
    v = copy.deepcopy(report['visual_review'])
    for key in ('contact_shot', 'join_required'):
        require(v.get(key) == review_requirements[key], 'output_scope_weakened:' + key)
    require(set(v['actors']) == set(review_requirements['actors']), 'output_actor_scope_changed')
    for actor, expected in review_requirements['actors'].items():
        for key in ('original_identity', 'approved_look'):
            require(v['actors'][actor][key]['sha256'] == expected[key], 'output_actor_baseline_changed')
    outcome = visual.validate(v, base, empty_cast_confirmed=unit['review_requirements']['actors'] == {})
    require(outcome['evidence_complete'], 'output_review_incomplete:' + '|'.join(outcome['errors']))
    require(v['media_kind'] == 'video', 'video_required')
    current = strict_load(verified(v['current_review'], base))
    # A candidate can be reviewed locally, but cannot become a selected take silently.
    require(purpose in ('approved_video', 'workprint'), 'unsupported_edit_purpose')
    if purpose == 'workprint':
        require(current.get('status') in ('candidate', 'in_review', 'pending_user_review', 'approved_video'),
                'candidate_unavailable_for_workprint')
    else:
        require(current.get('status') == 'approved_video', 'video_selection_not_approved')
    request_hash = refs.digest(verified(v['request'], base))
    require(report['request_sha256'] == request_hash, 'output_request_mismatch')
    origin = strict_load(verified(report['origin_journal'], base))
    require(origin.get('state') == 'submitted' and origin.get('task_id'), 'origin_task_unconfirmed')
    require(origin['request_sha256'] == refs.request_digest(strict_load(verified(v['request'], base))),
            'origin_request_mismatch')
    require(current.get('task_id') == origin['task_id'], 'candidate_task_mismatch')
    if 'scene_index' in unit:
        shot = reviewed_shot(unit, basis_path.parent)
        require(origin.get('shot_inputs_checked') is True, 'candidate_shot_inputs_unverified')
        checks = v['checks']
        for name, actor in shot['actors'].items():
            expected = shot['references']
            hashes = (expected[actor['board']]['source_views'] if 'board' in actor else
                      {angle: expected[key]['sha256'] for angle, key in actor['views'].items()})
            require(checks[name + '/wardrobe'].get('reference_views') == hashes,
                    'candidate_wardrobe_comparison_missing:' + name)
        require(checks['space'].get('camera_frames') ==
                [shot['references'][k]['sha256'] for k in shot['camera_frames']],
                'candidate_camera_comparison_missing')
    quality = report.get('image_quality', {})
    require(quality.get('candidate_sha256') == v['candidate']['sha256'], 'output_quality_wrong_candidate')
    require(quality.get('outcome') == 'pass' and quality.get('remaining_defects') == [],
            'output_quality_not_passed')
    require(quality.get('inspection_scale') == 'native_and_delivery' and
            quality.get('reviewer') and quality.get('observation') and quality.get('evidence'),
            'output_quality_evidence_missing')
    for evidence in quality['evidence']:
        verified(evidence, base)
    for kind in ('video', 'audio'):
        review = report['playback'][kind]
        require(review['kind'] == 'observed_' + kind and review['coverage'] == 'complete_original_speed',
                'playback_modality_mismatch:' + kind)
        require(review['candidate_sha256'] == v['candidate']['sha256'] and
                review['outcome'] == 'pass' and review['observation'] and review['reviewer'],
                'playback_observation_missing:' + kind)
        verified(review['evidence'], base)
    observed = report['observed_events']
    require(set(unit['required_events']) <= set(observed), 'observed_event_missing')
    for before, after in unit.get('event_order', []):
        require(observed[before]['frame'] < observed[after]['frame'], 'observed_event_order_conflict')
    for key in unit['required_events']:
        event = observed[key]
        require(type(event['frame']) is int and event['frame'] >= 0 and event['observation'], 'event_observation_missing')
        verified(event['evidence'], base)
    interval = None
    if purpose == 'workprint' or unit.get('require_cut_decision') or 'cut_decision' in report:
        require('cut_decision' in report, 'edit_decision_required')
        interval = adopted_interval(report, unit, observed, v['candidate']['sha256'])
        if purpose == 'approved_video':
            interval['approval_events'] = approved_cut_events(report, unit, current, base)
    lock_path = selection_path.with_suffix(selection_path.suffix + '.lock')
    try:
        lock = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise GateError('selection_locked') from exc
    try:
        os.close(lock)
        require(refs.digest(selection_path) == expected_selection_sha256, 'selection_changed')
        old = strict_load(selection_path)
        require(old.get('basis_sha256') == report['basis']['sha256'] == origin['basis_sha256'],
                'selection_basis_mismatch')
        new = copy.deepcopy(old)
        track = 'working_takes' if purpose == 'workprint' else 'takes'
        new.setdefault(track, {})[report['unit']] = {
            'candidate': {**v['candidate'], 'path': os.path.relpath(verified(v['candidate'], base), selection_path.parent)},
            'origin_report': os.path.relpath(report_path, selection_path.parent),
            'report_sha256': refs.digest(report_path), 'status': purpose}
        if interval is not None:
            new[track][report['unit']]['cut'] = interval
        backup = selection_path.with_name(selection_path.name + '.' + expected_selection_sha256 + '.bak')
        if not backup.exists():
            with backup.open('xb') as stream:
                stream.write(selection_path.read_bytes())
        require(refs.digest(backup) == expected_selection_sha256, 'selection_backup_mismatch')
        require(refs.digest(selection_path) == expected_selection_sha256, 'selection_changed')
        atomic_write(selection_path, new)
        return {'selection_updated': True, 'film_rendered': False, 'approval_granted': False}
    finally:
        lock_path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['check', 'submit-image', 'submit-video'])
    parser.add_argument('--packet', type=Path, required=True)
    parser.add_argument('--basis', type=Path, required=True)
    parser.add_argument('--basis-sha256', required=True)
    parser.add_argument('--client', type=Path, help='Installed Image or Video client script')
    parser.add_argument('--journal', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'check':
            result = check(args.packet, args.basis, args.basis_sha256)
            result.pop('request')
        else:
            if not args.client or not args.journal:
                parser.error('submission requires --client and --journal')
            require(args.journal.exists(), 'new_shots_require_crew_shot_gate')
            adapter = ImageMCPAdapter(args.client) if args.command == 'submit-image' else MCPAdapter(args.client)
            result = submit(args.packet, args.basis, args.basis_sha256, args.journal, adapter)
            result = {k: result[k] for k in ('state', 'task_id', 'request_sha256', 'recovery', 'status') if k in result}
    except (KeyError, TypeError, ValueError, OSError) as exc:
        result = {'record_check_passed': False, 'error': str(exc) if isinstance(exc, GateError) else type(exc).__name__}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get('state') == 'reconciliation_required':
        return 2
    return 1 if result.get('record_check_passed') is False else 0


if __name__ == '__main__':
    raise SystemExit(main())
