"""Export or repair MP4 files for strict iOS (AVFoundation / WeChat / Safari) playback and 24fps A/V sync.

Modes:
  fix    : Re-encode a single broken MP4 (e.g. MP3/Opus audio, VFR, duration mismatch) to iOS-safe H.264 + AAC-LC.
  mux    : Mux a video track with a master audio file (drops video's embedded audio) at CFR + AAC-LC + faststart.
  concat : Concatenate multiple clips in uncompressed frame/PCM domain at unified CFR (default 24fps) to prevent lip-sync drift.

Automatically runs sibling check_ios_mp4.py after export to verify all 6 gates.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from check_ios_mp4 import resolve_bin


def run_cmd(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed (exit {proc.returncode}):\n{proc.stderr[-1500:]}")


def export_fix(ffmpeg: str, inp: Path, out: Path, fps: float | None, crf: int) -> None:
    cmd = [ffmpeg, "-y", "-fflags", "+genpts", "-i", str(inp), "-map", "0:v:0", "-map", "0:a:0"]
    if fps:
        cmd.extend(["-vf", f"fps={fps},format=yuv420p"])
    else:
        cmd.extend(["-pix_fmt", "yuv420p"])
    cmd.extend(
        [
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-profile:v", "high",
            "-level", "4.1",
            "-tag:v", "avc1",
            "-crf", str(crf),
            "-vsync", "cfr",
            "-c:a", "aac",
            "-profile:a", "aac_low",
            "-ar", "48000",
            "-ac", "2",
            "-b:a", "192k",
            "-af", "aresample=async=1:first_pts=0",
            "-movflags", "+faststart",
            "-shortest",
            str(out),
        ]
    )
    run_cmd(cmd)


def export_mux(ffmpeg: str, video: Path, audio: Path, out: Path, fps: float | None, crf: int) -> None:
    cmd = [
        ffmpeg, "-y", "-fflags", "+genpts",
        "-i", str(video), "-i", str(audio),
        "-map", "0:v:0", "-map", "1:a:0",
    ]
    if fps:
        cmd.extend(["-vf", f"fps={fps},format=yuv420p"])
    cmd.extend(
        [
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-profile:v", "high",
            "-level", "4.1",
            "-tag:v", "avc1",
            "-crf", str(crf),
            "-vsync", "cfr",
            "-c:a", "aac",
            "-profile:a", "aac_low",
            "-ar", "48000",
            "-ac", "2",
            "-b:a", "192k",
            "-af", "aresample=async=1:first_pts=0",
            "-movflags", "+faststart",
            "-shortest",
            str(out),
        ]
    )
    run_cmd(cmd)


def export_concat(
    ffmpeg: str,
    inputs: list[Path],
    out: Path,
    fps: float,
    crf: int,
    master_audio: Path | None,
) -> None:
    cmd = [ffmpeg, "-y"]
    for p in inputs:
        cmd.extend(["-i", str(p)])
    if master_audio:
        cmd.extend(["-i", str(master_audio)])

    n = len(inputs)
    filters = []
    if master_audio:
        v_refs = []
        for i in range(n):
            filters.append(f"[{i}:v]fps={fps},format=yuv420p,setpts=PTS-STARTPTS[v{i}]")
            v_refs.append(f"[v{i}]")
        filters.append(f"{''.join(v_refs)}concat=n={n}:v=1:a=0[v]")
        filters.append(
            f"[{n}:a]aresample=48000:async=1:first_pts=0,"
            f"aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS[a]"
        )
    else:
        pair_refs = []
        for i in range(n):
            filters.append(f"[{i}:v]fps={fps},format=yuv420p,setpts=PTS-STARTPTS[v{i}]")
            filters.append(
                f"[{i}:a]aresample=48000:async=1:first_pts=0,"
                f"aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS[a{i}]"
            )
            pair_refs.append(f"[v{i}][a{i}]")
        filters.append(f"{''.join(pair_refs)}concat=n={n}:v=1:a=1[v][a]")

    cmd.extend(
        [
            "-filter_complex", ";".join(filters),
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-profile:v", "high",
            "-level", "4.1",
            "-tag:v", "avc1",
            "-crf", str(crf),
            "-vsync", "cfr",
            "-c:a", "aac",
            "-profile:a", "aac_low",
            "-ar", "48000",
            "-ac", "2",
            "-b:a", "192k",
            "-movflags", "+faststart",
            "-shortest",
            str(out),
        ]
    )
    run_cmd(cmd)


def main() -> int:
    parser = argparse.ArgumentParser(description="iOS-safe MP4 exporter & 24fps anti-drift concat tool.")
    sub = parser.add_subparsers(dest="mode", required=True)

    p_fix = sub.add_parser("fix", help="Re-encode single MP4 for iOS compatibility")
    p_fix.add_argument("input", type=Path)
    p_fix.add_argument("-o", "--output", type=Path, required=True)
    p_fix.add_argument("--fps", type=float, default=None, help="Optional target CFR fps")
    p_fix.add_argument("--crf", type=int, default=20)
    p_fix.add_argument("--max-mb", type=float, default=18.0, help="Preview size limit (0 to skip)")

    p_mux = sub.add_parser("mux", help="Mux video with master audio for iOS")
    p_mux.add_argument("--video", type=Path, required=True)
    p_mux.add_argument("--audio", type=Path, required=True)
    p_mux.add_argument("-o", "--output", type=Path, required=True)
    p_mux.add_argument("--fps", type=float, default=None)
    p_mux.add_argument("--crf", type=int, default=20)
    p_mux.add_argument("--max-mb", type=float, default=18.0)

    p_cat = sub.add_parser("concat", help="Concatenate multiple clips at CFR + PCM domain")
    p_cat.add_argument("--inputs", type=Path, nargs="+", required=True)
    p_cat.add_argument("--master-audio", type=Path, default=None)
    p_cat.add_argument("-o", "--output", type=Path, required=True)
    p_cat.add_argument("--fps", type=float, default=24.0)
    p_cat.add_argument("--crf", type=int, default=20)
    p_cat.add_argument("--max-mb", type=float, default=18.0)

    args = parser.parse_args()
    try:
        ffmpeg = resolve_bin("ffmpeg")
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.mode == "fix":
        export_fix(ffmpeg, args.input, args.output, args.fps, args.crf)
    elif args.mode == "mux":
        export_mux(ffmpeg, args.video, args.audio, args.output, args.fps, args.crf)
    elif args.mode == "concat":
        export_concat(ffmpeg, args.inputs, args.output, args.fps, args.crf, args.master_audio)

    # Automatically run 6-gate iOS compatibility check
    checker = Path(__file__).with_name("check_ios_mp4.py")
    chk = subprocess.run(
        [sys.executable, "-X", "utf8", str(checker), str(args.output), "--max-mb", str(args.max_mb)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if chk.stdout:
        print(chk.stdout.strip())
    if chk.stderr:
        print(chk.stderr.strip(), file=sys.stderr)
    return chk.returncode


if __name__ == "__main__":
    raise SystemExit(main())
