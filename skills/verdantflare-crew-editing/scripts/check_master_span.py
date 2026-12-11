#!/usr/bin/env python3
"""Compare the presented audio and picture spans of an export to its requested music span."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import subprocess

from check_package import probe


def interval(stream, origin_allowed=False):
    tick = Fraction(stream["time_base"])
    start = stream.get("start_pts")
    if start is None and origin_allowed:
        start = 0
    if start is None or tick <= 0 or int(stream["duration_ts"]) <= 0:
        raise ValueError("stream needs a known presentation start and positive duration")
    first = int(start) * tick
    return first, first + int(stream["duration_ts"]) * tick


def measure(master, movie, start, end, ffprobe):
    source = probe(master, "a:0", ffprobe)
    audio = probe(movie, "a:0", ffprobe)
    video = probe(movie, "v:0", ffprobe)
    rate = int(source["sample_rate"])
    first, last = interval(source, origin_allowed=master.suffix.lower() == ".wav")
    samples = (last - first) * rate
    if samples.denominator != 1 or rate <= 0:
        raise ValueError("master duration does not resolve to a whole sample count")
    end = int(samples) if end is None else end
    if not 0 <= start < end <= samples:
        raise ValueError("requested master range is outside the source")
    picture_start, picture_end = interval(video)
    sound_start, sound_end = interval(audio)
    # Sample zero of a requested excerpt is placed at its first picture frame.
    expected_end = picture_start + Fraction(end - start, rate)
    late_start = max(0, sound_start - picture_start)
    missing_audio = max(0, expected_end - sound_end)
    missing_picture = max(0, expected_end - picture_end)
    return {
        "master_sample_rate": rate,
        "master_samples": int(samples),
        "requested_samples": [start, end],
        "audio_start_gap_seconds": str(late_start),
        "audio_tail_gap_seconds": str(missing_audio),
        "picture_tail_gap_seconds": str(missing_picture),
        "duration_coverage": not any((late_start, missing_audio, missing_picture)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("master", type=Path)
    parser.add_argument("movie", type=Path)
    parser.add_argument("--start-sample", type=int, default=0)
    parser.add_argument("--end-sample", type=int)
    parser.add_argument("--ffprobe", default="ffprobe")
    args = parser.parse_args()
    try:
        result = measure(args.master, args.movie, args.start_sample, args.end_sample, args.ffprobe)
    except (KeyError, ValueError, ZeroDivisionError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, indent=2))
    return 0 if result["duration_coverage"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
