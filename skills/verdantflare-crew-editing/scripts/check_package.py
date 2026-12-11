#!/usr/bin/env python3
"""Verify packaged CFR segment ranges and referenced stems against their media."""
import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import subprocess

from check_edit import check_edit, frame, rate


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def probe(path, stream, ffprobe):
    command = [ffprobe, '-v', 'error', '-select_streams', stream, '-show_streams',
               '-of', 'json', str(path)]
    streams = json.loads(subprocess.check_output(command))['streams']
    if len(streams) != 1:
        raise ValueError(f'{path.name}: expected one {stream} stream')
    return streams[0]


def source_clock(path, ffprobe):
    name = path.name
    stream = probe(path, 'v:0', ffprobe)
    source_fps = rate(stream['r_frame_rate'], 'source_fps')
    if rate(stream['avg_frame_rate'], 'average_fps') != source_fps:
        raise ValueError(f'{name}: variable frame rate needs a timestamp mapping')
    command = [ffprobe, '-v', 'error', '-select_streams', 'v:0', '-show_packets',
               '-show_entries', 'packet=pts', '-of', 'json', str(path)]
    packets = json.loads(subprocess.check_output(command))['packets']
    pts = sorted(int(packet['pts']) for packet in packets)
    if not pts or len(pts) != len(set(pts)):
        raise ValueError(f'{name}: ambiguous video presentation timestamps')
    tick = Fraction(stream['time_base'])
    for index, timestamp in enumerate(pts):
        if abs((timestamp - pts[0]) * tick - index / source_fps) >= tick:
            raise ValueError(f'{name}: variable frame timing needs a timestamp mapping')
    count = len(pts)
    if stream.get('nb_frames') not in (None, 'N/A') and int(stream['nb_frames']) != count:
        raise ValueError(f'{name}: packet and declared frame counts disagree')
    return source_fps, count


def check_package(timeline, ffprobe):
    root = timeline.resolve().parent
    edit = json.loads(timeline.read_text(encoding='utf-8'))
    fps = rate(edit['fps'], 'fps')
    frames = frame(edit['frames'], 'frames')
    sample_rate = rate(edit['sample_rate'], 'sample_rate')
    declared = {}
    for asset in edit['files']:
        name = asset['path']
        path = (root / name).resolve()
        if Path(name).is_absolute() or not path.is_relative_to(root) or name in declared:
            raise ValueError('invalid or duplicated package member path')
        if path.stat().st_size != asset['bytes'] or digest(path) != asset['sha256']:
            raise ValueError(f'{name}: file size or digest mismatch')
        declared[name] = asset['sha256']

    def member(name):
        if name not in declared:
            raise ValueError(f'{name}: asset missing from manifest')
        return root / name

    def audio(name):
        stream = probe(member(name), 'a:0', ffprobe)
        if int(stream['sample_rate']) != sample_rate:
            raise ValueError(f'{name}: sample rate mismatch')
        return int(stream['duration_ts']) * Fraction(stream['time_base']) * sample_rate

    cuts = []
    expected_ranges = []
    for segment in edit['segments']:
        name = segment['source']
        source_fps, count = source_clock(member(name), ffprobe)
        source_range = segment['source_frames']
        if not isinstance(source_range, list) or len(source_range) != 2:
            raise ValueError(f'{name}: expected source in/out pair')
        output_range = segment['output_frames']
        if not isinstance(output_range, list) or len(output_range) != 2:
            raise ValueError(f'{name}: expected output in/out pair')
        for value in output_range:
            frame(value, 'output_frames')
        cuts.append({'source': name, 'source_frames': int(count), 'in': source_range[0],
                     'out': source_range[1], 'source_fps': str(source_fps),
                     'speed': segment.get('speed', 1), 'events': segment.get('events', {})})
        expected_ranges.append(output_range)
        if segment.get('dialogue_source') and audio(segment['dialogue_source']) < source_range[1] * sample_rate / source_fps:
            raise ValueError(f'{name}: source dialogue ends before adopted interval')
    check = check_edit({'timeline_fps': str(fps), 'cuts': cuts,
                        'required_events': edit.get('required_events', []),
                        'min_visible_frames': edit.get('min_visible_frames', {})})
    if check['timeline_frames'] != frames or [c['timeline_range'] for c in check['cuts']] != expected_ranges:
        raise ValueError('declared output ranges disagree with sampled source frames')
    tracks = dict(edit['stems'])
    if not tracks or 'dialogue_master' in tracks:
        raise ValueError('expected named sound stems separate from dialogue_master')
    tracks['dialogue_master'] = edit['dialogue_master']
    for role, name in tracks.items():
        if audio(name) != frames * sample_rate / fps:
            raise ValueError(f'{role}: audio duration disagrees with sequence')
    return {'timeline_sha256': digest(timeline), 'verified_files': len(declared), 'fps': str(fps),
            'duration_seconds': str(frames / fps), 'sample_rate': str(sample_rate),
            'audio_tracks': tracks, **check}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('timeline', type=Path)
    cli.add_argument('--ffprobe', default='ffprobe')
    args = cli.parse_args()
    try:
        print(json.dumps(check_package(args.timeline, args.ffprobe), ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError, TypeError, ZeroDivisionError, subprocess.CalledProcessError) as exc:
        cli.exit(1, f'{exc}\n')
