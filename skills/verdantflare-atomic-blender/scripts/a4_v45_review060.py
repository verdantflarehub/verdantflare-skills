"""060 comparisons and three two-second QC excerpts only. Arguments: v4.5 variant mode."""

import csv
import hashlib
import itertools
import json
import subprocess
import sys
from pathlib import Path

import cv2 as c
import imageio_ffmpeg
import numpy as np
from a4_v45_compare055 import metrics, save
from a4_v45_compare056 import read
from a4_v45_compare059 import mirror_edge, tile

root = Path(sys.argv[1])
stage = root / "real060" / sys.argv[2]
take = stage / "take"
out = stage / "review"
out.mkdir(exist_ok=True)
prior = root / "real059/c/take"
# Centres in a 320 x 180 preview, half widths in original pixels.
REGIONS = {
    "Entry": ("s092", (49, 82, 30), (120, 71, 24)),
    "Kitchen": ("780", (176, 39, 16), (112, 62, 24)),
    "Living": ("2380", (70, 111, 6), (86, 58, 35)),
    "Hall": ("s048", (232, 89, 29), (129, 81, 24)),
    "Bedroom A": ("s020", (96, 92, 28), (210, 85, 45)),
    "Bath A": ("bathA", (102, 67, 12), (174, 60, 35)),
    "Closet A": ("s032", (132, 150, 18), (175, 86, 40)),
    "Bedroom B": ("s056", (251, 144, 6), (270, 70, 45)),
    "Bath B": ("bathB", (42, 111, 18), (276, 61, 32)),
    "Closet B": ("s080", (174, 150, 14), (186, 91, 35)),
}


def sheet(tiles, n):
    tiles = list(tiles)
    tiles.extend([np.full_like(tiles[0], 26)] * ((-len(tiles)) % n))
    return np.vstack([np.hstack(tiles[i : i + n]) for i in range(0, len(tiles), n)])


def compare():
    rows = []
    tiles = []
    samples = []
    stats = []
    for room, (key, white, wall) in REGIONS.items():
        for label, path in [("059", prior), ("060", take)]:
            im = read(path / (key + ".png"))
            vals = []
            for x, y, r in [white, wall]:
                x *= 6
                y *= 6
                roi = im[y - r : y + r, x - r : x + r]
                vals.extend(np.rint(roi.mean((0, 1))[::-1]).astype(int))
                c.rectangle(im, (x - r, y - r), (x + r, y + r), (10, 220, 250), 3)
            rows.append([room, key, label, *vals])
            samples.append(tile(im, room + "   " + label, 416))
    save(out / "regions.jpg", sheet(samples, 4))
    with (out / "rgb.csv").open("w", newline="") as stream:
        w = csv.writer(stream)
        w.writerow(
            ["room", "camera", "version", "white_r", "white_g", "white_b", "wall_r", "wall_g", "wall_b"]
        )
        w.writerows(rows)
    for key in [
        "780",
        "2380",
        "3553",
        "3180",
        "bathA",
        "bathB",
        "bedA",
        *[f"s{i:03d}" for i in [0, 16, 20, 24, 28, 32, 48, 52, 56, 60, 64, 80, 88, 92]],
    ]:
        pair = [read(path / (key + ".png")) for path in (prior, take)]
        for label, im in zip(("059", "060"), pair):
            tiles.append(tile(im, key + "   " + label, 480))
            stats.append([key, label, *metrics(im)])
        if key in ("bathA", "bathB"):
            k = 5700 if key == "bathA" else 4200
            ref = read(root / f"wall051/refs/{k}.jpg")
            stats.append([key, "ref", *metrics(ref)])
            save(out / (key + ".png"), np.hstack([ref, *pair]))
        if key == "bathA":
            save(out / "mirror.png", np.hstack([im[102:576, 1260:1500] for im in pair]))
            (out / "mirror.json").write_text(json.dumps([mirror_edge(im) for im in pair]))
    save(out / "rooms.jpg", sheet(tiles, 4))
    with (out / "stats.csv").open("w", newline="") as stream:
        w = csv.writer(stream)
        w.writerow(
            [
                "camera",
                "source",
                "p1",
                "p5",
                "p50",
                "p95",
                "p99",
                "dark",
                "rb0",
                "rb5",
                "rb95",
                "rb100",
                "saturation",
                "hot",
            ]
        )
        w.writerows(stats)
    refs = []
    for k in [4440, 4500, 4560, 4620, 4680, 5940, 6000, 6060, 6120]:
        refs.append(tile(read(root / f"wall051/refs/{k}.jpg"), str(k), 480))
    save(out / "closet-refs.jpg", sheet(refs, 3))


if sys.argv[3] == "color":
    compare()


def frames(name):
    path = take / name
    records = json.loads((path / "frames.json").read_bytes())
    poses = json.loads((stage.parent / "route.json").read_bytes())
    indices = (
        list(range(0, len(poses), 24))
        if name == "sample"
        else list(range(records[0]["index"], records[0]["index"] + 48))
    )
    assert [r["index"] for r in records] == indices
    assert all(a["frame"] < b["frame"] and a["seq"] < b["seq"] for a, b in itertools.pairwise(records))
    for j, row in enumerate(records):
        file = path / f"{j:03}.png"
        assert hashlib.sha256(file.read_bytes()).hexdigest() == row["sha256"]
        sample = row["sample"]
        assert sample["applied_command_seq"] == row["seq"] and row["first_verified"] == row["frame"] - 8
        i = row["index"]
        pose = poses[i]
        x, y, z = pose["position_m"]
        u, v, t, w = pose["rotation_xyzw"]
        np.testing.assert_allclose([-100 * z, 100 * x, 100 * y], sample["location_cm"], atol=0.01)
        assert abs(np.dot(sample["rotation_quat_xyzw"], [t, -u, -v, w])) > 0.999999
        assert abs(sample["focal_length_mm"] - pose["focal_length_mm"]) < 0.001
        yield i, read(file)


def label(i):
    return f"{i // 1440:02}:{i // 24 % 60:02}:{i % 24:02}   #{i}"


def overview():
    tiles = [tile(img, label(i), 384) for i, img in frames("sample")]
    save(out / "overview.jpg", sheet(tiles, 5))
    for i in range(0, len(tiles), 25):
        save(out / f"overview-{i:02}.jpg", sheet(tiles[i : i + 25], 5))


def clip(name):
    assert name in ("turn", "gate", "walk")
    dest = out / (name + ".mp4")
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-nostdin",
        "-loglevel",
        "error",
        "-n",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        "1920x1080",
        "-r",
        "24",
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-threads",
        "4",
        "-preset",
        "fast",
        "-crf",
        "16",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(dest),
    ]
    tiles = []
    prev = None
    luma = []
    diff = []
    noise = []
    indices = []
    yy, xx = np.mgrid[:270, :480].astype(np.float32)
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        for i, img in frames(name):
            proc.stdin.write(img.tobytes())
            indices.append(i)
            tiles.append(tile(img, label(i), 256))
            a = c.cvtColor(c.resize(img, (480, 270), interpolation=c.INTER_AREA), c.COLOR_BGR2GRAY)
            luma.append(float(a.mean()))
            if prev is not None:
                diff.append(float(c.absdiff(a, prev).mean()))
                flow = c.calcOpticalFlowFarneback(a, prev, None, 0.5, 3, 21, 3, 5, 1.2, 0)
                predicted = c.remap(
                    prev,
                    xx + flow[:, :, 0],
                    yy + flow[:, :, 1],
                    c.INTER_LINEAR,
                    borderMode=c.BORDER_REPLICATE,
                )
                noise.append(float(c.absdiff(a, predicted)[12:-12, 12:-12].mean()))
            prev = a
        proc.stdin.close()
        assert proc.wait() == 0
    save(out / (name + ".jpg"), sheet(tiles, 6))
    decoded = imageio_ffmpeg.read_frames(str(dest), pix_fmt="rgb24")
    meta = next(decoded)
    assert tuple(meta["size"]) == (1920, 1080) and meta["fps"] == 24
    assert sum(1 for _ in decoded) == 48
    data = {
        "start": indices[0],
        "end": indices[-1],
        "decoded": 48,
        "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
        "luma": luma,
        "diff": diff,
        "flow_residual": noise,
        "max_step": float(abs(np.diff(luma)).max()),
    }
    (out / (name + ".json")).write_text(json.dumps(data, indent=2))
    print(name, data["max_step"], max(noise))


if sys.argv[3] == "overview":
    overview()
if sys.argv[3] == "clips":
    for key in ("turn", "gate", "walk"):
        clip(key)
