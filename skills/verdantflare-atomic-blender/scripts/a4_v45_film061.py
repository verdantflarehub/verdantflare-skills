"""Encode the approved 060 walk in raw and light-lens versions, both sizes.

Usage: python a4_v45_film061.py <walk061 directory>
Input PNG sequence and hashes are retained. Existing movies are never overwritten.
"""

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import imageio_ffmpeg
from a4_v45_compare056 import FILTER

FPS = 24
COUNT = 2037
NAMES = ("walk", "walk-lens", "walk-720p", "walk-lens-720p")


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(root):
    rows = load(root / "frames.json")
    source = root.parents[1] / "real060"
    receipt = load(root / "receipt.json")
    assert receipt["state"] == "closed" and receipt["verified"]
    assert digest(root / "route.json") == digest(source / "route.json") == receipt["approved_route"]
    assert digest(source / "a/rig.json") == receipt["rig"]
    assert digest(source / "a/scene-ue.glb") == receipt["scene"]
    assert len(rows) == len(load(root / "route.json")) == COUNT
    for i, row in enumerate(rows):
        assert row["index"] == i and row["sha256"] == digest(root / "frames" / f"{i:04}.png"), i


def follow(root, args, count):
    # Keep the last frames out of the pipe until the seam has been checked.
    # Only consume complete checkpoints. Recheck every consumed digest before delivery.
    hashes = []
    deadline = time.monotonic() + 14400
    with subprocess.Popen(args, stdin=subprocess.PIPE) as process:
        while len(hashes) < count:
            if time.monotonic() > deadline:
                raise TimeoutError("capture incomplete")
            try:
                rows = load(root / "frames.json")
            except (OSError, ValueError):
                time.sleep(5)
                continue
            limit = count if len(rows) == count else len(rows) - 20
            if limit <= len(hashes):
                time.sleep(5)
                continue
            for i in range(len(hashes), limit):
                data = (root / "frames" / f"{i:04}.png").read_bytes()
                sha = hashlib.sha256(data).hexdigest()
                assert rows[i]["index"] == i and rows[i]["sha256"] == sha
                process.stdin.write(data)
                hashes.append(sha)
            print("encoded input", len(hashes), flush=True)
        process.stdin.close()
        assert process.wait() == 0
    assert hashes == [row["sha256"] for row in load(root / "frames.json")]
    while time.monotonic() < deadline:
        try:
            if load(root / "receipt.json").get("verified"):
                break
        except (OSError, ValueError):
            pass
        time.sleep(2)
    validate(root)


def encode(root, dest, count, stream=False):
    # One continuous noise stream. Temporal noise advances the fixed seed on each
    # frame, while the vignette and glow thresholds remain fixed for the whole take.
    lens = FILTER.replace("[0:v]", "[source]").replace("c0f=u", "c0f=u+t")
    graph = "[0:v]split[original][source];" + lens + ";"
    for branch, prefix in [("original", "raw"), ("out", "lens")]:
        graph += f"[{branch}]format=yuv420p,split[{prefix}HD][{prefix}down];[{prefix}down]scale=1280:720:flags=lanczos[{prefix}SD];"
    args = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-n",
        "-framerate",
        "24",
        "-threads",
        "4",
        "-i",
        str(root / "frames" / "%04d.png"),
        "-filter_complex_threads",
        "4",
        "-filter_complex",
        graph.rstrip(";"),
    ]
    for name, label in zip(NAMES, ("rawHD", "lensHD", "rawSD", "lensSD"), strict=True):
        small = label.endswith("SD")
        rate = "1680k" if small else "14M"
        args += [
            "-map",
            f"[{label}]",
            "-frames:v",
            str(count),
            "-an",
            "-c:v",
            "libx264",
            "-threads",
            "3",
            "-preset",
            "fast",
            "-profile:v",
            "high",
            "-level:v",
            "4.1",
            "-pix_fmt",
            "yuv420p",
            "-b:v",
            rate,
            "-minrate",
            rate,
            "-maxrate",
            rate,
            "-bufsize",
            "3360k" if small else "28M",
            "-x264-params",
            "nal-hrd=cbr:force-cfr=1",
            "-movflags",
            "+faststart",
            str(dest / (name + ".mp4")),
        ]
    if stream:
        i = args.index("-framerate")
        args[i:i] = ["-f", "image2pipe", "-c:v", "png"]
        args[args.index("-i") + 1] = "pipe:0"
        follow(root, args, count)
    else:
        subprocess.run(args, check=True)
    for name in NAMES:
        file = dest / (name + ".mp4")
        if "720p" in name:
            assert file.stat().st_size <= 20_000_000
        data = file.read_bytes()
        assert data.index(b"moov") < data.index(b"mdat")
    (dest / "lens-filter.txt").write_text(lens)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    stream = "--follow" in sys.argv
    if not stream:
        validate(root)
    encode(root, root, COUNT, stream)
