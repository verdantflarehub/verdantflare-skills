"""Check whether an MP4 file is strictly compatible with iOS (AVFoundation / WeChat / Safari) audio & video playback.

Usage:
    python -X utf8 scripts/check_ios_mp4.py /path/to/video.mp4 [--max-mb 18]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path


def resolve_bin(binary_name: str) -> str:
    """Resolve ffmpeg/ffprobe across PATH, env overrides, and common local install dirs."""
    env_override = os.environ.get(f"{binary_name.upper()}_BIN", "").strip()
    if env_override and Path(env_override).is_file():
        return env_override
    found = shutil.which(binary_name)
    if found:
        return found
    exe_name = f"{binary_name}.exe" if os.name == "nt" and not binary_name.lower().endswith(".exe") else binary_name
    cand_dirs = [
        Path(r"C:\Softs\Installs\ffmpeg\bin"),
        Path(r"C:\ffmpeg\bin"),
        Path(r"C:\Program Files\ffmpeg\bin"),
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
    ]
    # Also scan C:\Softs\Installs\* and WinGet links on Windows
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            cand_dirs.append(Path(local_app) / "Microsoft" / "WinGet" / "Links")
        for root_dir in (Path(r"C:\Softs\Installs"), Path(r"C:\Softs\Greens")):
            if not root_dir.is_dir():
                continue
            for pat in (f"*/{exe_name}", f"*/*/{exe_name}", f"*/*/*/{exe_name}"):
                for p in root_dir.glob(pat):
                    if p.is_file():
                        return str(p)
    for d in cand_dirs:
        p = d / exe_name
        if p.is_file():
            return str(p)
    raise FileNotFoundError(
        f"Cannot find {binary_name}. Add it to PATH or set {binary_name.upper()}_BIN."
    )


def check_moov_before_mdat(path: Path) -> tuple[bool, str]:
    """Parse top-level MP4 boxes to verify moov precedes mdat (faststart)."""
    moov_pos = None
    mdat_pos = None
    size = path.stat().st_size
    with path.open("rb") as f:
        pos = 0
        while pos + 8 <= size:
            f.seek(pos)
            header = f.read(8)
            if len(header) < 8:
                break
            box_size, box_type = struct.unpack(">I4s", header)
            btype = box_type.decode("latin1", errors="replace")
            if btype == "moov" and moov_pos is None:
                moov_pos = pos
            elif btype == "mdat" and mdat_pos is None:
                mdat_pos = pos
            if box_size == 1:
                ext = f.read(8)
                if len(ext) < 8:
                    break
                box_size = struct.unpack(">Q", ext)[0]
            elif box_size == 0:
                break
            if box_size < 8:
                break
            pos += box_size
    if moov_pos is None:
        return False, "missing moov atom"
    if mdat_pos is None:
        return False, "missing mdat atom"
    if moov_pos < mdat_pos:
        return True, f"moov@{moov_pos} < mdat@{mdat_pos}"
    return False, f"moov@{moov_pos} is AFTER mdat@{mdat_pos} (missing -movflags +faststart)"


def probe_streams(path: Path) -> dict:
    cmd = [
        resolve_bin("ffprobe"),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def detect_max_volume_db(path: Path) -> float | None:
    cmd = [
        resolve_bin("ffmpeg"),
        "-v",
        "info",
        "-i",
        str(path),
        "-vn",
        "-af",
        "volumedetect",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.search(r"max_volume:\s*([-\d.]+)\s*dB", proc.stderr)
    return float(m.group(1)) if m else None


def parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str in ("0/0", "N/A"):
        return 0.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        d = float(den)
        return float(num) / d if d > 0 else 0.0
    return float(rate_str)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify MP4 iOS audio/video compatibility (6 gates).")
    parser.add_argument("mp4", type=Path, help="Target MP4 file")
    parser.add_argument("--max-mb", type=float, default=18.0, help="Preview size limit in MB (0 to skip)")
    args = parser.parse_args()

    if not args.mp4.exists():
        print(f"FAIL: file not found: {args.mp4}", file=sys.stderr)
        return 2

    errors: list[str] = []
    try:
        info = probe_streams(args.mp4)
    except (FileNotFoundError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    streams = info.get("streams", [])
    v_streams = [s for s in streams if s.get("codec_type") == "video"]
    a_streams = [s for s in streams if s.get("codec_type") == "audio"]

    # Gate 1: Video H.264 + yuv420p + CFR (constant frame rate to prevent 24fps lip-sync drift)
    if not v_streams:
        errors.append("Gate 1 [video]: no video stream")
    else:
        v = v_streams[0]
        if v.get("codec_name") != "h264":
            errors.append(f"Gate 1 [video]: codec={v.get('codec_name')} (expected h264)")
        if v.get("pix_fmt") != "yuv420p":
            errors.append(f"Gate 1 [video]: pix_fmt={v.get('pix_fmt')} (expected yuv420p)")
        r_fps = parse_fps(v.get("r_frame_rate"))
        avg_fps = parse_fps(v.get("avg_frame_rate"))
        if r_fps > 0 and avg_fps > 0 and abs(r_fps - avg_fps) / r_fps > 0.01:
            errors.append(
                f"Gate 1 [cfr]: variable frame rate detected (r_fps={r_fps:.3f}, avg_fps={avg_fps:.3f}; lip-sync drift risk)"
            )

    # Gate 2 & 3: Audio AAC-LC + 48000/44100 Hz + 2ch stereo
    if not a_streams:
        errors.append("Gate 2 [audio]: no audio stream")
    else:
        a = a_streams[0]
        if a.get("codec_name") != "aac":
            errors.append(f"Gate 2 [audio]: codec={a.get('codec_name')} (expected aac)")
        prof = str(a.get("profile") or "")
        if "LC" not in prof.upper():
            errors.append(f"Gate 2 [audio]: profile={prof!r} (expected AAC-LC)")
        sr = int(a.get("sample_rate") or 0)
        if sr not in (44100, 48000):
            errors.append(f"Gate 3 [audio]: sample_rate={sr} (expected 44100 or 48000)")
        ch = int(a.get("channels") or 0)
        if ch != 2:
            errors.append(f"Gate 3 [audio]: channels={ch} (expected 2 stereo)")

    # Gate 4: faststart (moov before mdat)
    ok_moov, moov_msg = check_moov_before_mdat(args.mp4)
    if not ok_moov:
        errors.append(f"Gate 4 [faststart]: {moov_msg}")

    # Gate 5: A/V sync & start_time
    if v_streams and a_streams:
        vd = float(v_streams[0].get("duration") or info.get("format", {}).get("duration") or 0)
        ad = float(a_streams[0].get("duration") or vd)
        if abs(vd - ad) > 0.15:
            errors.append(f"Gate 5 [sync]: |v_dur({vd:.2f}s) - a_dur({ad:.2f}s)| > 0.15s")
        ast = float(a_streams[0].get("start_time") or 0)
        if ast < -0.05:
            errors.append(f"Gate 5 [sync]: audio start_time={ast:.3f}s < -0.05s (negative PTS)")

    # Gate 6: Non-silent audio + size cap
    if a_streams:
        max_db = detect_max_volume_db(args.mp4)
        if max_db is None or max_db <= -60.0:
            errors.append(f"Gate 6 [volume]: max_volume={max_db} dB (silent or unreadable)")
    size_mb = args.mp4.stat().st_size / (1024 * 1024)
    if args.max_mb > 0 and size_mb >= args.max_mb:
        errors.append(f"Gate 6 [size]: {size_mb:.2f} MB >= {args.max_mb:.2f} MB preview limit")

    if errors:
        print(f"FAIL ({len(errors)} gate(s) failed) for {args.mp4.name}:")
        for e in errors:
            print(f"  - {e}")
        return 1

    print(f"PASS: all 6 iOS MP4 gates passed ({args.mp4.name}, {size_mb:.2f} MB, {moov_msg})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
