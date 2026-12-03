#!/usr/bin/env python3
"""Check a zero-origin MV workprint against a pinned interval of its master."""
import argparse
from contextlib import ExitStack
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import subprocess


def probe(exe, path):
    output = subprocess.check_output([exe, '-v', 'error', '-show_streams', '-of', 'json', str(path)])
    return json.loads(output)['streams']


def duration(stream):
    return int(stream['duration_ts']) * Fraction(stream['time_base'])


def read_interval(stack, exe, path, start, end):
    cmd = [exe, '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:a:0']
    if end is not None:
        cmd += ['-af', f'atrim=start_sample={start}:end_sample={end}']
    cmd += ['-c:a', 'pcm_f64le', '-f', 'f64le', '-']
    return stack.enter_context(subprocess.Popen(cmd, stdout=subprocess.PIPE))


def check(args):
    with args.master.open('rb') as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    if digest.hexdigest() != args.master_sha256:
        raise ValueError('master file differs from the fixed version')
    master, = [s for s in probe(args.ffprobe, args.master) if s['codec_type'] == 'audio']
    streams = probe(args.ffprobe, args.cut)
    sound, = [s for s in streams if s['codec_type'] == 'audio']
    video, = [s for s in streams if s['codec_type'] == 'video' and not s['disposition']['attached_pic']]
    rate = int(master['sample_rate'])
    master_frames = duration(master) * rate
    start = args.start_sample
    end = args.end_sample if args.end_sample is not None else int(master_frames)
    if master_frames.denominator != 1 or not 0 <= start < end <= master_frames:
        raise ValueError('invalid master interval')
    if any(int(s.get('start_pts', 0)) != 0 for s in (master, video, sound)):
        raise ValueError('normalize presentation origins before comparison')
    fps = Fraction(args.fps)
    if fps <= 0:
        raise ValueError('positive timeline frame rate required')
    audio_end = duration(sound) * rate
    expected = end - start
    picture_end = duration(video)
    report = {'master_sha256': digest.hexdigest(), 'master_samples': [start, end],
              'sample_rate': rate, 'fps': str(fps), 'picture_end_seconds': str(picture_end),
              'audio_delta_samples': str(audio_end - expected),
              'picture_covers_interval': 0 <= picture_end - Fraction(expected, rate) < 1 / fps,
              'samples_match': None, 'changed_local_frames': []}
    lossless = sound['codec_name'].startswith('pcm_') or sound['codec_name'] in ('alac', 'flac')
    same_layout = all(master.get(k) == sound.get(k) for k in ('sample_rate', 'channels', 'channel_layout'))
    if lossless and same_layout and audio_end == expected:
        # f64 represents each integer sample through 32 bits without rounding.
        changed = report['changed_local_frames']
        with ExitStack() as stack:
            source = read_interval(stack, args.ffmpeg, args.master, start, end)
            target = read_interval(stack, args.ffmpeg, args.cut, 0, None)
            samples_per_frame = rate / fps
            stride = 8 * master['channels']
            for frame in range(math.ceil(Fraction(expected, rate) * fps)):
                lo = math.ceil(frame * samples_per_frame)
                hi = min(expected, math.ceil((frame + 1) * samples_per_frame))
                size = (hi - lo) * stride
                a, b = source.stdout.read(size), target.stdout.read(size)
                if len(a) != size or len(b) != size:
                    raise ValueError('decoded audio ends before its declared interval')
                if a != b:
                    if changed and changed[-1][1] == frame:
                        changed[-1][1] += 1
                    else:
                        changed.append([frame, frame + 1])
            if source.stdout.read(1) or target.stdout.read(1) or source.wait() or target.wait():
                raise ValueError('audio decode failed or interval length changed')
        report['samples_match'] = not changed
    report['status'] = 'needs_review'
    if not report['picture_covers_interval'] or audio_end != expected or report['samples_match'] is False:
        report['status'] = 'mismatch'
    elif report['samples_match'] is True:
        report['status'] = 'matched'
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('master', type=Path)
    parser.add_argument('cut', type=Path)
    parser.add_argument('--master-sha256', required=True)
    parser.add_argument('--fps', required=True, help='Edit timeline rate, e.g. 24000/1001')
    parser.add_argument('--start-sample', type=int, default=0)
    parser.add_argument('--end-sample', type=int)
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--ffprobe', default='ffprobe')
    args = parser.parse_args()
    try:
        report = check(args)
    except (ValueError, KeyError, OSError, ZeroDivisionError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f'Master check unavailable: {exc}\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return {'matched': 0, 'mismatch': 1, 'needs_review': 2}[report['status']]


if __name__ == '__main__':
    raise SystemExit(main())
