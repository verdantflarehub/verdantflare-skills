"""Local rhythm analysis and two-beat phrase planning, independent of Blender."""

import argparse
import hashlib
import json
import math
import re
import subprocess
from pathlib import Path

import numpy as np
from scipy.signal import butter, find_peaks, sosfilt


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_json(path, data):
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    with path.open("x", encoding="utf-8") as f:
        f.write(text + "\n")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def decode(path):
    if not path.is_file():
        raise ValueError("local audio file required")
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(path.resolve()),
        "-map",
        "0:a:0",
        "-t",
        "181",
        "-ac",
        "1",
        "-ar",
        "48000",
        "-f",
        "s16le",
        "pipe:1",
    ]
    run = subprocess.run(cmd, capture_output=True, timeout=90, check=False)
    if run.returncode or not run.stdout:
        raise ValueError("missing or undecodable audio track")
    signal = np.frombuffer(run.stdout, "<i2").astype(float) / 32768
    if len(signal) > 180 * 48000:
        raise ValueError("select an audio excerpt of at most 180 s")
    return signal


def analyze(signal, bpm=None, offset=0.0):
    duration = len(signal) / 48000
    if duration < 1 or np.max(np.abs(signal)) < 1e-4:
        raise ValueError("silent or too short")
    filtered = sosfilt(
        butter(4, [42, 96], fs=48000, btype="bandpass", output="sos"), signal
    )
    rms = np.sqrt(
        np.mean(filtered[: len(filtered) // 480 * 480].reshape(-1, 480) ** 2, axis=1)
    )
    if bpm is not None:
        if not 40 <= bpm <= 200 or not 0 <= offset < duration:
            raise ValueError("invalid tempo or first beat")
        times = np.arange(offset, duration - 1e-6, 60 / bpm)
    else:
        if offset:
            raise ValueError("offset requires an explicit tempo")
        peaks, _ = find_peaks(
            rms, distance=29, prominence=0.09 * rms.max(), height=0.18 * rms.max()
        )
        if len(peaks) < 5 or rms.max() < 1e-4:
            raise ValueError("no reliable pulse, provide a beat map")
        dt = np.diff(peaks)
        step = np.median(dt)
        if not 30 <= step <= 150 or np.max(abs(dt - step)) > max(4, 0.09 * step):
            raise ValueError("uneven pulse, split the excerpt or provide a beat map")
        # Preserve measured timing instead of quantizing a tempo change away.
        times = np.maximum(0, (peaks - 4) / 100)
    if len(times) < 2:
        raise ValueError("fewer than two beats")
    strength = np.array(
        [rms[max(0, round(t * 100) - 2) : round(t * 100) + 12].max() for t in times]
    )
    return {
        "seconds": duration,
        "times": times.tolist(),
        "bpm": round(float(60 / np.median(np.diff(times))), 3),
        "strength": (strength / max(strength.max(), 1e-8)).tolist(),
        "method": "manual-tempo" if bpm is not None else "bass-envelope",
    }


def valid_hash(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{64}", value))


def validate_grid(grid):
    if not valid_hash(grid.get("audio_sha256")):
        raise ValueError("missing audio checksum")
    ts = np.asarray(grid["times"], dtype=float)
    strength = np.asarray(grid["strength"], dtype=float)
    if (
        ts.ndim != 1
        or len(ts) < 2
        or ts.shape != strength.shape
        or not np.isfinite(ts).all()
        or not np.all((0 <= strength) & (strength <= 1))
        or not 0 < grid["seconds"] <= 180
        or ts[0] < 0
        or ts[-1] >= grid["seconds"]
        or np.any(np.diff(ts) < 0.25)
    ):
        raise ValueError("invalid beat map")
    return ts, strength


def clips(library):
    bank = {}
    seen = set()
    for item in library["phrases"]:
        ident = item["id"]
        if not isinstance(ident, str) or not ident.strip() or ident in seen:
            raise ValueError("missing or duplicate phrase id")
        seen.add(ident)
        if item.get("use") != "local-preview":
            continue
        rate = item.get("max_rate", 2.0)
        if (
            not math.isfinite(rate)
            or rate <= 0
            or not valid_hash(item.get("sha256"))
            or type(item.get("ending", False)) is not bool
        ):
            raise ValueError("invalid speed, ending or source checksum")
        track = Path(item["track"])
        if track.is_absolute() or ".." in track.parts or track.suffix != ".glb":
            raise ValueError("track must be a relative GLB path")
        start, peak, end = item["frames"]
        if (
            not all(type(x) is int for x in (start, peak, end))
            or not 0 <= start < peak < end
            or not 0 <= item["energy"] <= 1
            or not isinstance(item["track"], str)
        ):
            raise ValueError("invalid phrase")
        for key in ("entry", "exit"):
            if item.get(key) not in ("left", "right", "both"):
                raise ValueError("missing contact annotation")
        bank[ident] = item
    if not bank:
        raise ValueError("no eligible phrases")
    return bank


def arrange(grid, library, locks=None):
    ts, level = validate_grid(grid)
    bank = clips(library)
    if locks is None:
        locks = {}
    if not isinstance(locks, dict):
        raise TypeError("locks must be an object")
    count = len(ts) // 2
    valid_slots = {str(i + 1) for i in range(count)}
    if any(k not in valid_slots or v not in bank for k, v in locks.items()):
        raise ValueError("invalid phrase lock")
    slots = []
    beam = [(0.0, ())]
    for i in range(count):
        j = 2 * i
        stop = (
            ts[j + 2]
            if j + 2 < len(ts)
            else min(grid["seconds"], ts[j + 1] * 2 - ts[j])
        )
        frames = tuple(round(float(t) * 30) for t in (ts[j], ts[j + 1], stop))
        l, p, r = frames
        if min(p - l, r - p) < 3:
            raise ValueError("phrase would truncate the accent")
        slots.append({"target": list(frames), "accent": float(level[j + 1])})
        options = []
        for cost, seq in beam:
            for key, item in bank.items():
                if locks.get(str(i + 1), key) != key or (
                    item.get("ending") and i + 1 < count
                ):
                    continue
                a, b, c = item["frames"]
                if max((b - a) / (p - l), (c - b) / (r - p)) > item.get(
                    "max_rate", 2.0
                ):
                    continue
                penalty = 20 * (item["energy"] - level[j + 1]) ** 2
                if seq:
                    last = bank[seq[-1]]
                    if last["exit"] != item["entry"] and "both" not in (
                        last["exit"],
                        item["entry"],
                    ):
                        continue
                    penalty += 1.6 * (key in seq[-2:]) + 0.12 * seq.count(key)
                options.append((cost + penalty, seq + (key,)))
        if not options:
            raise ValueError(f"no compatible transition into phrase {i + 1}")
        # Keep at least one path for each final contact, even in a large library.
        options.sort()
        best = {}
        for row in options:
            best.setdefault(bank[row[1][-1]]["exit"], row)
        beam = sorted(set(options[:64] + list(best.values())))
    for s, k in zip(slots, beam[0][1]):
        s["id"] = k
    return {
        "fps": 30,
        "audio_sha256": grid["audio_sha256"],
        "frames": math.ceil(grid["seconds"] * 30 - 1e-7),
        "phrases": slots,
        "unused_beats": len(ts) % 2,
        "locks": locks,
        "status": "preview",
    }


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="command", required=True)
    audio = sub.add_parser("beats")
    audio.add_argument("audio", type=Path)
    audio.add_argument("--bpm", type=float)
    audio.add_argument("--offset", type=float, default=0)
    plan = sub.add_parser("plan")
    plan.add_argument("grid", type=Path)
    plan.add_argument("library", type=Path)
    plan.add_argument("--locks", type=Path)
    for parser in (audio, plan):
        parser.add_argument("output", type=Path)
    args = ap.parse_args()
    try:
        if args.command == "beats":
            result = analyze(decode(args.audio), args.bpm, args.offset)
            result["audio_sha256"] = digest(args.audio)
        else:
            result = arrange(
                read_json(args.grid),
                read_json(args.library),
                read_json(args.locks) if args.locks else {},
            )
            result.update(
                library_sha256=digest(args.library), grid_sha256=digest(args.grid)
            )
        write_json(args.output, result)
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        AttributeError,
        subprocess.TimeoutExpired,
    ) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    main()
