#!/usr/bin/env python3
"""Read saved H3 receipts only. No service access, generation, project writes or approval."""
import argparse
import json
import re

from production_gate import (GateError, check_h3_preflight, local_h3, prompt_mapping,
                             receipt_task_id, refs, require, strict_load)


def _fixed(value):
    return isinstance(value, str) and re.fullmatch(
        r'vfa1_[a-f0-9]{8}-[a-f0-9]{4}-7[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}', value)


def _matches(row, project, task):
    return (row.get('project_id') == project and receipt_task_id(row) == task and
            all(row.get(k, task) == task for k in ('task_id', 'video_task_id')))


def _facts(report, project, task, fixed, expected):
    require(_matches(report, project, task) and report.get('artifact_id') == fixed and
            report.get('status') == 'inspected' and report.get('scope') == 'technical_only',
            'inspection_identity_mismatch')
    media = report['media']
    tracks = media['audio_streams']
    require(media.get('decoded') is True and media.get('complete_decode_verified') is True
            and isinstance(tracks, list)
            and media.get('has_audio') is bool(tracks)
            and all(type(t.get('decoded_frames')) is int and t['decoded_frames'] > 0 for t in tracks)
            and all(type(media.get(k)) is int and media[k] > 0 for k in ('width', 'height', 'frames', 'size'))
            and all(type(media.get(k)) in (int, float) and media[k] > 0 for k in ('fps', 'duration_seconds'))
            and media.get('mime') == 'video/mp4' and re.fullmatch('[0-9a-f]{64}', media['sha256']),
            'inspection_incomplete')
    require(all(media[k] == expected[k] for k in ('sha256', 'size', 'mime') if k in expected),
            'inspection_file_mismatch')
    return {k: media[k] for k in ('width', 'height', 'frames', 'fps', 'duration_seconds',
                                  'sha256', 'size', 'has_audio', 'decoded')}


def _check_preparation(request, preflight, original, preparation):
    if preparation is None and original is None:
        return 'unverified'
    require(request.get('image_guidance') == 'first_frame' and original and preparation
            and original['project_id'] == preparation['project_id'] == request['project_id']
            and preparation['status'] == 'ready'
            and all(request[k] == preparation[k] for k in ('model', 'route', 'quality_profile', 'image_guidance'))
            and original['artifact_id'] == preparation['source_artifact_id']
            and _fixed(original['artifact_id']) and re.fullmatch('[a-f0-9]{64}', original['sha256'])
            and original['sha256'] == preparation['source_sha256'], 'frame_source_mismatch')
    first = request['references']['images'][0]
    output = preparation['resolved_output']
    require(first['purpose'] == 'first_frame' and first['artifact_id'] == preparation['artifact_id']
            and _fixed(first['artifact_id']) and output == preflight['resolved_output']
            and re.fullmatch('[a-f0-9]{64}', preparation['plan_digest'])
            and output['requested_seconds'] == request['duration_seconds']
            and output['requested_aspect_ratio'] == request['aspect_ratio']
            and re.fullmatch('[a-f0-9]{64}', preparation['sha256']), 'prepared_input_mismatch')
    fit = preparation['fit']
    if fit == 'reuse':
        require(first['artifact_id'] == original['artifact_id'] and preparation['sha256'] == original['sha256'],
                'frame_reuse_mismatch')
    else:
        require(fit in ('resize', 'center_crop', 'pad') and preparation.get('derivation_id')
                and first['artifact_id'] != original['artifact_id']
                and (fit == 'resize' or preparation.get('decision_ref')), 'frame_decision_missing')
    return fit


def verify(journal, preflight, ack, status, result=None, lookup=None, inspection=None, project=None,
           original=None, preparation=None):
    saved = journal['request']
    request = saved.get('arguments', saved)
    require(local_h3(request), 'h3_receipts_required')
    if 'request_sha256' in journal:
        require(refs.request_digest(saved) == journal['request_sha256'], 'journal_request_changed')
    check_h3_preflight(request, preflight)
    fit = _check_preparation(request, preflight, original, preparation)
    digest = preflight['input_digest']
    require(journal.get('preflight_input_digest', journal.get('input_digest')) == digest, 'preflight_changed')
    pid, key, task = request['project_id'], request['idempotency_key'], journal.get('task_id')
    require(pid and key and task and _matches(ack, pid, task) and _matches(status, pid, task), 'task_mismatch')
    if 'response' in journal and receipt_task_id(journal['response']):
        require(receipt_task_id(journal['response']) == task and
                all(journal['response'].get(k, task) == task for k in ('task_id', 'video_task_id')),
                'journal_receipt_task_mismatch')
    for row in (ack, status):
        require(row.get('request_id') == key and row.get('idempotency_key', key) == key
                and row.get('route') == request['route'] and row.get('input_digest', digest) == digest
                and row.get('image_guidance') == request.get('image_guidance'), 'submission_mismatch')
    mapping = prompt_mapping(preflight, request)
    require(mapping == prompt_mapping(ack, request), 'accepted_mapping_changed')
    if 'reference_mapping_sha256' in journal:
        require(refs.request_digest(mapping) == journal['reference_mapping_sha256'], 'journal_mapping_changed')
    if 'reference_mapping' in status:
        require(mapping == prompt_mapping(status, request), 'status_mapping_changed')
    report = dict(project_id=pid, frame_receipt=fit, task_id=task, status=status['status'], technical='unverified',
                  project_run='unknown', project_file='unknown', selected='unknown',
                  listening='unverified', creative_review='unverified', next_action='check_original_task')
    if status['status'] != 'succeeded' or result is None:
        require(result is None and inspection is None and lookup is None, 'result_without_success')
        return report
    fixed = result['artifact_id']
    require(_matches(result, pid, task) and result.get('status') == 'succeeded'
            and result.get('route') == request['route'] and _fixed(fixed)
            and result.get('output_artifact_id', fixed) == fixed, 'result_mismatch')
    report.update(artifact_id=fixed, next_action='check_original_delivery')
    expected = dict(result.get('media') or {})
    if lookup is not None:
        require(lookup.get('status') == 'hit' and lookup.get('artifact_id') == fixed
                and lookup.get('mime') == 'video/mp4' and type(lookup['size']) is int and lookup['size'] > 0
                and re.fullmatch('[0-9a-f]{64}', lookup['sha256'])
                and all(expected.get(k, lookup[k]) == lookup[k] for k in ('sha256', 'size', 'mime')),
                'fixed_lookup_mismatch')
        expected.update(lookup)
    if inspection is not None:
        facts = _facts(inspection, pid, task, fixed, expected)
        report.update(technical='decoded', media=facts)
        # A mismatch may be intentional postprocessing. Do not approve or reject art here.
        report['differences_from_preflight'] = [k for k in ('width', 'height', 'frames', 'fps')
                                               if facts[k] != preflight['resolved_output'].get(k)]
        intended = preflight['resolved_output']
        seconds = intended.get('video_duration_seconds')
        if seconds is not None and intended.get('fps'):
            actual = inspection['media'].get('video_duration_seconds', facts['duration_seconds'])
            if abs(actual - seconds) > 1 / intended['fps']:
                report['differences_from_preflight'].append('duration_seconds')
    if project is not None:
        manifest = project['manifest']
        require(project.get('project_id') == manifest.get('project_id') == pid
                and project.get('revision_id') and project['revision_id'] == project.get('head_revision_id'),
                'project_snapshot_mismatch')
        has_run = any(r.get('service_id') in ('video', 'video-mcp', 'video-engine-cluster')
                      and r.get('run_id') == task for r in manifest['run_refs'])
        has_file = any((f.get('content_ref') or {}).get('version_id') == fixed[5:] for f in manifest['files'])
        report.update(project_revision=project['revision_id'], project_run='present' if has_run else 'missing',
                      project_file='present' if has_file else 'missing',
                      next_action='check_shot_binding' if has_run and has_file else 'reconcile_original_attachment')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('journal', 'preflight', 'ack', 'status', 'result', 'lookup', 'inspection', 'project',
                 'original', 'preparation'):
        parser.add_argument('--' + name, required=name in ('journal', 'preflight', 'ack', 'status'))
    args = vars(parser.parse_args())
    try:
        print(json.dumps(verify(**{k: strict_load(v) for k, v in args.items() if v}), indent=2))
    except (OSError, AttributeError, TypeError, KeyError, ValueError) as exc:
        print(json.dumps({'error': str(exc).split(':')[0] if isinstance(exc, GateError) else 'invalid_receipt'}))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
