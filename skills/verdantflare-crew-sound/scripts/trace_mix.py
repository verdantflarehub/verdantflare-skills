#!/usr/bin/env python3
"""Locate the dry sources placed in a sample interval of a Studio Music mix."""
import argparse
from bisect import bisect_left, bisect_right
from fractions import Fraction
from hashlib import sha256
import json
from math import ceil, isfinite
from pathlib import Path
from struct import Struct
import subprocess


def inspect_audio(path, expected, ffprobe):
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f"{path.name}: audio differs from the render report")
    data = subprocess.check_output([ffprobe, "-v", "error", "-show_streams",
                                    "-select_streams", "a", "-of", "json", str(path)])
    stream, = json.loads(data)["streams"]
    rate = int(stream["sample_rate"])
    length = Fraction(stream["time_base"]) * int(stream["duration_ts"]) * rate
    if rate <= 0 or length <= 0 or length.denominator != 1:
        raise ValueError(f"{path.name}: invalid sample clock")
    return rate, int(length), int(stream["channels"])


def active_gain_points(points, start, end, rate):
    """Include the neighbours used by the mixer's linear interpolation."""
    times = [p["seconds"] for p in points]
    first = max(0, bisect_right(times, start / rate) - 1)
    stop = bisect_left(times, (end - 1) / rate) + 1
    return points[first:stop]


def measure_window(path, start, end, channels, ffmpeg):
    frame = Struct("<" + "d" * channels)
    cmd = [ffmpeg, "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0",
           "-af", f"atrim=start_sample={start}:end_sample={end}",
           "-c:a", "pcm_f64le", "-f", "f64le", "-"]
    peaks = [0.0] * channels
    count = 0
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as process:
        try:
            while block := process.stdout.read(4096 * frame.size):
                if len(block) % frame.size:
                    raise ValueError("incomplete decoded audio frame")
                for values in frame.iter_unpack(block):
                    for ch, value in enumerate(values):
                        if not isfinite(value):
                            raise ValueError("non-finite decoded audio sample")
                        peaks[ch] = max(peaks[ch], abs(value))
                count += len(block) // frame.size
        finally:
            process.stdout.close()
        if process.wait() or count != end - start:
            raise ValueError("decoded interval differs from requested sample count")
    return {"sample_frames": count, "channel_peaks_linear": peaks,
            "all_channels_zero": not any(peaks)}


def trace(report, render, inputs, start, end, ffprobe, measure_ffmpeg=None):
    if report["operation"] != "mix.render" or report["engine"] != "vf-production-1":
        raise ValueError("expected a Studio Music vf-production-1 mix.render report")
    rate, length, channels = inspect_audio(render, report["outputs_sha256"]["render.wav"], ffprobe)
    config = report["config"]
    if rate != report["sample_rate"] or length != round(config["duration_seconds"] * rate):
        raise ValueError("output clock differs from report")
    if not 0 <= start < end <= length:
        raise ValueError("requested sample interval outside mix")
    tracks, hashes = config["tracks"], report["inputs_sha256"]
    if len(inputs) != len(tracks) or len(tracks) != len(hashes):
        raise ValueError("supply one fixed input per track in render order")
    placements = []
    sources = {}
    for slot, (track, path, digest) in enumerate(zip(tracks, inputs, hashes)):
        key = (path, digest)
        if key not in sources:
            sources[key] = inspect_audio(path, digest, ffprobe)
        original_rate, frames, _ = sources[key]
        # Mixer resamples first, then trims. Use the same clock and end rounding.
        available = ceil(Fraction(frames * rate, original_rate))
        first = round(track.get("source_start_seconds", 0) * rate)
        stop = track.get("source_end_seconds")
        last = available if stop is None else round(stop * rate)
        offset = round(track.get("offset_seconds", 0) * rate)
        if not 0 <= first < last <= available or not 0 <= offset < length or offset + last - first > length + 1:
            raise ValueError(f"track {slot}: placement outside input or output")
        lo, hi = max(start, offset), min(end, offset + last - first)
        if lo < hi:
            placements.append({"track_index": slot, "input_name": path.name, "input_sha256": digest,
                               "mix_samples": [lo, hi], "source_samples_at_mix_rate":
                               [first + lo - offset, first + hi - offset], "native_sample_rate": original_rate,
                               "gain_db": track.get("gain_db", 0),
                               "gain_automation": active_gain_points(track.get("gain_automation", []), lo, hi, rate),
                               "duck_from_track": track.get("duck_from_track")})
    result = {"sample_rate": rate, "mix_samples": [start, end],
              "output_gain_db": config.get("output_gain_db", 0), "placements": placements}
    if measure_ffmpeg:
        result["render_signal"] = measure_window(render, start, end, channels, measure_ffmpeg)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("render", type=Path)
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--samples", nargs=2, type=int, required=True, metavar=("START", "END"))
    parser.add_argument("--report-sha256", help="expected SHA-256 from the saved render receipt")
    parser.add_argument("--ffprobe", default="ffprobe")
    parser.add_argument("--measure-render", action="store_true",
                        help="decode this output interval and check each channel for digital silence")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    try:
        report_bytes = args.report.read_bytes()
        if args.report_sha256 is not None and sha256(report_bytes).hexdigest() != args.report_sha256:
            raise ValueError("render report differs from the saved receipt")
        result = trace(json.loads(report_bytes), args.render, args.inputs,
                       *args.samples, args.ffprobe, args.ffmpeg if args.measure_render else None)
    except (ValueError, TypeError, KeyError, OverflowError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
