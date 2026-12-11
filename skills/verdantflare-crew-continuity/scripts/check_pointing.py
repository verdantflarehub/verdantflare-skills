#!/usr/bin/env python3
"""Compare observed screen-space pointing and speech timing in one continuous camera shot."""
import argparse
import hashlib
import json
import subprocess
from fractions import Fraction
from math import isclose, isfinite
from pathlib import Path


def reaches_target(wrist, tip, box):
    """Intersect the ray from wrist through index tip with the projected target rectangle."""
    if wrist == tip:
        return False
    near, far = 0.0, float('inf')
    for origin, end, low, high in zip(wrist, tip, box[:2], box[2:]):
        step = end - origin
        if step == 0:
            if not low <= origin <= high:
                return False
            continue
        a, b = sorted(((low - origin) / step, (high - origin) / step))
        near, far = max(near, a), min(far, b)
    return near <= far and far > 0


def frame_clock(video, frame_count, fps, ffprobe):
    command = [ffprobe, '-v', 'error', '-select_streams', 'v:0', '-show_entries',
               'stream=time_base,avg_frame_rate:frame=best_effort_timestamp',
               '-of', 'json', str(Path(video).resolve())]
    probe = subprocess.run(command, capture_output=True)
    if probe.returncode or probe.stderr.strip():
        raise ValueError('cannot decode the source video frame clock')
    media = json.loads(probe.stdout)
    frames = media.get('frames', [])
    if len(frames) != frame_count:
        raise ValueError(f'observed {frame_count} frames, source has {len(frames)}')
    stream = media['streams'][0]
    base = Fraction(stream['time_base'])
    rate = Fraction(stream['avg_frame_rate'])
    if not isclose(fps, float(rate), rel_tol=0.00001):
        raise ValueError(f'observation fps {fps} differs from source average {rate}')
    ticks = [int(frame['best_effort_timestamp']) for frame in frames]
    if base <= 0 or any(a >= b for a, b in zip(ticks, ticks[1:])):
        raise ValueError('source presentation timestamps are not increasing')
    return [(tick - ticks[0]) * base for tick in ticks]


def compare(plan, observation, video, ffprobe='ffprobe'):
    if hashlib.sha256(Path(video).read_bytes()).hexdigest() != observation['source_sha256']:
        raise ValueError('observations belong to another video')
    grid = plan['analysis_grid']
    if grid != observation['analysis_grid'] or len(grid) != 2 or min(grid) <= 0:
        raise ValueError('camera coordinate systems differ')
    def point(p):
        return len(p) == 2 and all(isfinite(x) and 0 <= x < cap for x,cap in zip(p, grid))
    box = plan['target_reference_box_xyxy']
    if len(box) != 4 or not point(box[:2]) or not point(box[2:]) or box[0] >= box[2] or box[1] >= box[3]:
        raise ValueError('invalid camera target')
    rows, fps = observation['frames'], observation['fps']
    if not isfinite(fps) or fps <= 0 or not rows or [r['f'] for r in rows] != list(range(len(rows))):
        raise ValueError('ordered frame observations and a valid frame rate required')
    times = frame_clock(video, len(rows), fps, ffprobe)
    onset = next((r['f'] for r in rows if r.get('phase') == 'onset'), None)
    extended = [r for r in rows if r.get('phase') == 'extended']
    missed, unclear = [], []
    for r in extended:
        wrist, tip = r.get('wrist', []), r.get('index_tip', [])
        if not point(wrist) or not point(tip) or wrist == tip:
            unclear.append(r['f'])
        elif not reaches_target(wrist, tip, box):
            missed.append(r['f'])
    start, end = plan['cue_interval_s']
    if not all(isfinite(t) for t in (start, end)) or not 0 <= start <= end:
        raise ValueError('invalid speech cue interval')
    onset_seconds = float(times[onset]) if onset is not None else None
    timely = onset_seconds is not None and start <= onset_seconds <= end
    return {'observation_frames': len(rows), 'onset_frame': onset, 'onset_within_cue': timely,
            'onset_seconds': onset_seconds,
            'extended_frames': len(extended), 'missed_target_frames': missed, 'unclear_frames': unclear,
            'outcome': 'matches_observations' if timely and extended and not missed and not unclear else 'needs_review'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('plan', 'observations', 'video'):
        parser.add_argument(field, type=Path)
    parser.add_argument('--ffprobe', default='ffprobe')
    args = parser.parse_args()
    try:
        report = compare(json.loads(args.plan.read_bytes()), json.loads(args.observations.read_bytes()),
                         args.video, args.ffprobe)
    except (OSError, ValueError, TypeError, KeyError, ZeroDivisionError) as exc:
        parser.exit(1, str(exc) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report['outcome'] == 'matches_observations' else 2)
