#!/usr/bin/env python3
"""Deterministic 0Hz DC-tail artifact detector and lossless trimmer for TTS PCM/WAV clips.

Designed for natural TTS engines (such as gemini-3.8-flash-tts) that append a fixed-pattern
0Hz DC offset spike (~165ms) after the final syllable. Uses a 5ms sliding-window detector to
locate the exact DC onset to 1ms precision, trims only the DC spike, applies a gentle cosine
fade-out (default 25ms) immediately before onset to preserve 100% of the final syllable, and
optionally peak-normalizes each clip independently without dynaudnorm noise pumping.

Uses Python standard library only.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import wave
from pathlib import Path


def read_pcm16_mono(path: Path, sample_rate: int) -> tuple[list[float], int]:
    """Read 16-bit signed mono PCM from a .wav or raw .pcm file into [-1.0, 1.0] floats."""
    if path.suffix.lower() == ".wav":
        with wave.open(str(path), "rb") as wf:
            if wf.getsampwidth() != 2 or wf.getnchannels() != 1:
                raise ValueError(
                    f"{path}: expected 16-bit mono WAV, got "
                    f"{wf.getnchannels()}ch {wf.getsampwidth() * 8}-bit"
                )
            sr = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
    else:
        sr = sample_rate
        raw = path.read_bytes()
    count = len(raw) // 2
    samples = [v / 32768.0 for v in struct.unpack(f"<{count}h", raw[: count * 2])]
    return samples, sr


def write_wav16_mono(path: Path, samples: list[float], sample_rate: int) -> None:
    """Write [-1.0, 1.0] float samples to a 16-bit signed mono WAV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    clamped = [max(-32768, min(32767, int(round(s * 32767.0)))) for s in samples]
    raw = struct.pack(f"<{len(clamped)}h", *clamped)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(raw)


def detect_dc_tail_onset(
    samples: list[float],
    sample_rate: int,
    window_ms: float = 5.0,
    max_scan_ms: float = 400.0,
    mean_threshold: float = 0.10,
    rms_threshold: float = 0.28,
    rms_mean_threshold: float = 0.05,
) -> int:
    """Return the sample index where a trailing 0Hz DC spike begins, or len(samples) if none."""
    n = len(samples)
    win = max(1, int(round(sample_rate * window_ms / 1000.0)))
    max_scan = min(n, int(round(sample_rate * max_scan_ms / 1000.0)))
    if n < win:
        return n

    def is_dc_window(start: int, end: int) -> bool:
        seg = samples[start:end]
        if not seg:
            return False
        mean_val = sum(seg) / len(seg)
        rms_val = math.sqrt(sum(x * x for x in seg) / len(seg))
        return abs(mean_val) > mean_threshold or (
            rms_val > rms_threshold and abs(mean_val) > rms_mean_threshold
        )

    # Walk backward from the end in 1ms steps to find the contiguous DC tail region.
    step = max(1, int(round(sample_rate / 1000.0)))
    tail_end = n
    scan_floor = max(0, n - max_scan)

    # First check whether the trailing 20ms contains DC artifact.
    probe_start = max(scan_floor, n - max(win, int(round(sample_rate * 0.02))))
    found_dc = False
    pos = n - win
    while pos >= probe_start:
        if is_dc_window(pos, pos + win):
            found_dc = True
            break
        pos -= step

    if not found_dc:
        return n

    # Expand backward while windows remain DC-contaminated (allow up to 5ms gap).
    onset = pos
    gap_budget = int(round(sample_rate * 0.005))
    gap = 0
    cursor = pos - step
    while cursor >= scan_floor:
        if is_dc_window(cursor, cursor + win):
            onset = cursor
            gap = 0
        else:
            gap += step
            if gap > gap_budget:
                break
        cursor -= step

    # Refine onset within [onset, onset + win] using 1ms micro-windows for 1ms precision.
    micro_end = min(tail_end, onset + win)
    refined = onset
    cur = onset
    while cur + step <= micro_end:
        seg = samples[cur : cur + step]
        if abs(sum(seg) / len(seg)) > mean_threshold:
            refined = cur
            break
        cur += step

    return min(refined, tail_end)


def clean_clip(
    samples: list[float],
    sample_rate: int,
    fade_ms: float = 25.0,
    lead_fade_ms: float = 8.0,
    target_peak_db: float | None = -2.0,
    remove_global_dc: bool = True,
) -> tuple[list[float], dict]:
    """Trim trailing 0Hz DC spike, apply smooth cosine fades, and peak-normalize."""
    orig_n = len(samples)
    onset = detect_dc_tail_onset(samples, sample_rate)
    trimmed = list(samples[:onset])

    # Remove residual global DC offset across the speech body.
    if remove_global_dc and trimmed:
        mean_val = sum(trimmed) / len(trimmed)
        trimmed = [x - mean_val for x in trimmed]

    # Gentle lead-in cosine fade to avoid start click.
    lead_n = min(len(trimmed), int(round(sample_rate * lead_fade_ms / 1000.0)))
    for i in range(lead_n):
        gain = 0.5 * (1.0 - math.cos(math.pi * i / lead_n))
        trimmed[i] *= gain

    # Gentle tail cosine fade right before DC onset to preserve final syllable cleanly.
    fade_n = min(len(trimmed), int(round(sample_rate * fade_ms / 1000.0)))
    start_fade = len(trimmed) - fade_n
    for i in range(fade_n):
        gain = 0.5 * (1.0 + math.cos(math.pi * i / fade_n))
        trimmed[start_fade + i] *= gain

    # Independent peak normalization (never dynaudnorm).
    peak_before = max((abs(x) for x in trimmed), default=0.0)
    applied_gain_db = 0.0
    if target_peak_db is not None and peak_before > 1e-6:
        target_lin = 10.0 ** (target_peak_db / 20.0)
        scale = target_lin / peak_before
        trimmed = [x * scale for x in trimmed]
        applied_gain_db = 20.0 * math.log10(scale)

    peak_after = max((abs(x) for x in trimmed), default=0.0)
    peak_after_db = 20.0 * math.log10(peak_after) if peak_after > 1e-9 else -120.0

    report = {
        "sample_rate": sample_rate,
        "original_duration_ms": round(orig_n * 1000.0 / sample_rate, 2),
        "trimmed_duration_ms": round(len(trimmed) * 1000.0 / sample_rate, 2),
        "dc_tail_removed_ms": round((orig_n - onset) * 1000.0 / sample_rate, 2),
        "dc_tail_detected": onset < orig_n,
        "fade_out_ms": fade_ms,
        "applied_gain_db": round(applied_gain_db, 2),
        "peak_after_db": round(peak_after_db, 2),
    }
    return trimmed, report


def process_file(
    src: Path,
    dst: Path,
    sample_rate: int,
    fade_ms: float,
    target_peak_db: float | None,
) -> dict:
    samples, sr = read_pcm16_mono(src, sample_rate)
    cleaned, report = clean_clip(
        samples,
        sr,
        fade_ms=fade_ms,
        target_peak_db=target_peak_db,
    )
    write_wav16_mono(dst, cleaned, sr)
    report["input"] = str(src)
    report["output"] = str(dst)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Detect and cleanly trim trailing 0Hz DC spikes from TTS WAV/PCM clips."
    )
    parser.add_argument("input", type=Path, help="Input .wav/.pcm file or directory")
    parser.add_argument("-o", "--output", type=Path, required=True, help="Output .wav file or directory")
    parser.add_argument("--sample-rate", type=int, default=24000, help="Sample rate for raw .pcm (default: 24000)")
    parser.add_argument("--fade-ms", type=float, default=25.0, help="Cosine fade-out duration before onset (default: 25)")
    parser.add_argument(
        "--target-peak-db",
        type=float,
        default=-2.0,
        help="Independent peak normalization target in dBFS (default: -2.0; pass 999 to disable)",
    )
    args = parser.parse_args()

    target_peak = None if args.target_peak_db >= 100 else args.target_peak_db
    results: list[dict] = []

    if args.input.is_dir():
        args.output.mkdir(parents=True, exist_ok=True)
        files = sorted(
            p for p in args.input.iterdir() if p.is_file() and p.suffix.lower() in {".wav", ".pcm"}
        )
        if not files:
            print(f"No .wav/.pcm files found in {args.input}", file=sys.stderr)
            return 1
        for src in files:
            dst = args.output / (src.stem + ".wav")
            results.append(process_file(src, dst, args.sample_rate, args.fade_ms, target_peak))
    else:
        results.append(process_file(args.input, args.output, args.sample_rate, args.fade_ms, target_peak))

    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
