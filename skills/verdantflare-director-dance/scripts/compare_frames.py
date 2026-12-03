#!/usr/bin/env python3
"""Find the displayed reference and take frames at the same elapsed cue times."""
import argparse
from bisect import bisect_right
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def seconds(value):
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError) as error:
        raise argparse.ArgumentTypeError("expected seconds or a fraction") from error


def sample(video, times, start, ffprobe):
    command = [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_frames",
               "-show_streams", "-show_entries",
               "stream=time_base:frame=best_effort_timestamp,duration,pkt_duration",
               "-of", "json", str(video.resolve())]
    result = subprocess.run(command, check=True, capture_output=True)
    info = json.loads(result.stdout)
    frames = info.get("frames", [])
    if not frames:
        raise ValueError(f"{video.name}: no video frames")
    base = Fraction(info["streams"][0]["time_base"])
    timestamps = [int(f["best_effort_timestamp"]) * base for f in frames]
    if any(left >= right for left, right in zip(timestamps, timestamps[1:])):
        raise ValueError(f"{video.name}: frame presentation order cannot be resolved")

    samples = []
    for elapsed in times:
        t = timestamps[0] + start + elapsed
        i = bisect_right(timestamps, t) - 1
        frame = frames[i]
        duration = int(frame.get("duration") or frame.get("pkt_duration") or 0)
        end = timestamps[i] + duration * base if duration > 0 else None
        if i + 1 < len(timestamps):
            end = min(end, timestamps[i + 1]) if end is not None else timestamps[i + 1]
        if end is None and t > timestamps[i]:
            samples.append({"status": "end_unknown"})
        elif end is not None and t >= end:
            samples.append({"status": "outside_coverage"})
        else:
            samples.append({"status": "visible", "frame": i,
                            "presentation_seconds": str(timestamps[i] - timestamps[0])})

    digest = hashlib.sha256()
    with video.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"sha256": digest.hexdigest(), "source_in_seconds": str(start), "samples": samples}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("take", type=Path)
    parser.add_argument("seconds", nargs="+", type=seconds)
    parser.add_argument("--reference-in", type=seconds, default=Fraction(0))
    parser.add_argument("--take-in", type=seconds, default=Fraction(0))
    parser.add_argument("--duration", type=seconds, help="assigned duration; excludes the end time")
    parser.add_argument("--ffprobe", default="ffprobe")
    args = parser.parse_args()
    if min(*args.seconds, args.reference_in, args.take_in) < 0:
        parser.error("source in-points and elapsed times must be nonnegative")
    if args.duration is not None and args.duration <= 0:
        parser.error("assigned duration must be positive")
    try:
        report = {"elapsed_seconds": [str(t) for t in args.seconds]}
        if args.duration is not None:
            report["assigned_duration_seconds"] = str(args.duration)
            report["in_assignment"] = [t < args.duration for t in args.seconds]
        for name, video, start in [("reference", args.reference, args.reference_in),
                                   ("take", args.take, args.take_in)]:
            report[name] = sample(video, args.seconds, start, args.ffprobe)
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")
    json.dump(report, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
