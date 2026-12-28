"""Run after a4_v45_film061. Inspect source and every decoded movie."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import cv2 as cv
import imageio_ffmpeg
import numpy as np
from a4_v45_film061 import COUNT, FPS, NAMES, digest, load, validate

# (first frame, crop left/top, width/height). Coordinates refer to full HD.
DETAIL = {
    "window": (410, 440, 140, 760, 560),
    "rail": (1918, 1020, 588, 888, 490),
    "fan": (305, 590, 0, 800, 420),
    "mirror": (600, 1050, 55, 570, 840),
    "floor": (1802, 520, 870, 900, 210),
}
PASSAGES = [(30, 36), (40, 43), (64, 68)]


def stamp(im, i, width):
    h = round(im.shape[0] * width / im.shape[1])
    img = cv.resize(im, (width, h), interpolation=cv.INTER_AREA)
    img = cv.copyMakeBorder(img, 26, 0, 0, 0, cv.BORDER_CONSTANT, value=(29, 29, 29))
    cv.putText(
        img,
        f"{i // 1440:02}:{i // 24 % 60:02}:{i % 24:02}   #{i}",
        (10, 19),
        0,
        0.51,
        (237, 237, 237),
        1,
        cv.LINE_AA,
    )
    return img


def sheet(path, tiles, n):
    images = list(tiles)
    images.extend([np.full_like(images[0], 29)] * ((-len(images)) % n))
    board = np.vstack([np.hstack(images[j : j + n]) for j in range(0, len(images), n)])
    assert cv.imwrite(str(path), board, [cv.IMWRITE_JPEG_QUALITY, 97])


def camera(row, pose):
    s = row["sample"]
    assert (
        row["seq"] == s["applied_command_seq"] and row["frame"] == s["frame_id"] == row["first_verified"] + 8
    )
    x, y, z = pose["position_m"]
    u, v, t, w = pose["rotation_xyzw"]
    np.testing.assert_allclose([-100 * z, 100 * x, 100 * y], s["location_cm"], atol=0.01)
    assert abs(np.dot(s["rotation_quat_xyzw"], [t, -u, -v, w])) > 0.999999
    for k in ("focal_length_mm", "sensor_width_mm", "sensor_height_mm"):
        assert abs(s[k] - pose[k]) < 0.001


def source(root):
    rows = load(root / "frames.json")
    poses = load(root / "route.json")
    for i, (row, pose) in enumerate(zip(rows, poses, strict=True)):
        camera(row, pose)
        if i:
            for k in ("seq", "frame", "enhanced"):
                assert rows[i - 1][k] < row[k]
        img = cv.imread(str(root / "frames" / f"{i:04}.png"))
        assert img.shape == (1080, 1920, 3)
        yield img


def probe(path):
    info = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
        check=False,
    ).stderr
    desc = next(x.strip() for x in info.splitlines() if "Video:" in x)
    assert "Audio:" not in info and "h264 (High)" in desc and "yuv420p" in desc
    small = "720p" in path.name
    assert ("1280x720" if small else "1920x1080") in desc
    data = path.read_bytes()
    assert data.index(b"moov") < data.index(b"mdat")
    if small:
        assert len(data) <= 20_000_000
    return {
        "description": desc,
        "bytes": len(data),
        "sha256": digest(path),
        "mbps": 8 * len(data) * FPS / COUNT / 1e6,
    }


def decode(path):
    movie = cv.VideoCapture(str(path))
    try:
        assert movie.isOpened() and movie.get(cv.CAP_PROP_FPS) == FPS
        for _ in range(COUNT):
            ok, im = movie.read()
            assert ok and im.shape[:2] == ((720, 1280) if "720p" in path.name else (1080, 1920))
            yield im
        assert not movie.read()[0]
    finally:
        movie.release()


def peaks(Y, D, skip):
    Y = np.array(Y)
    D = np.array(D)
    steps = np.abs(np.diff(Y))

    def top(a, n):
        return [[int(i), float(a[i])] for i in np.argsort(-a)[:n]]

    # A-B-A excursions have two large steps and a small two-frame difference.
    score = np.minimum(D[:-1], D[1:]) - 0.5 * np.array(skip)
    return {
        "brightness": [[i, i + 1, v] for i, v in top(steps, 5)],
        "adjacent": top(D, 5),
        "isolated": [[j + 1, v] for j, v in top(score, 5)],
        "low": float(Y.min()),
        "high": float(Y.max()),
        "p95": float(np.percentile(steps, 95)),
    }


def analyze(dest, name, images):
    hashes = []
    Y = []
    D = []
    skip = []
    recent = []
    overview = []
    passages = []
    detail = {k: [] for k in DETAIL}
    full = name in NAMES[:2]
    for i, im in enumerate(images):
        hashes.append(hashlib.sha256(im).hexdigest())
        small = cv.resize(im, (480, 270), interpolation=cv.INTER_AREA)
        Y.append(float(np.dot(cv.mean(im)[:3], [0.0722, 0.7152, 0.2126])))
        if recent:
            D.append(float(np.mean(cv.mean(cv.absdiff(small, recent[-1]))[:3])))
        if len(recent) == 2:
            skip.append(float(np.mean(cv.mean(cv.absdiff(small, recent.pop(0)))[:3])))
        recent.append(small)
        if full:
            if i % 72 == 0:
                overview.append(stamp(im, i, 448))
            if i % 6 == 0 and any(a * FPS <= i <= b * FPS for a, b in PASSAGES):
                passages.append(stamp(im, i, 352))
            for k, (first, x, y, w, h) in DETAIL.items():
                if first <= i < first + 6:
                    detail[k].append(im[y : y + h, x : x + w].copy())
    assert len(hashes) == COUNT
    result = peaks(Y, D, skip)
    result.update(
        frame_count=len(hashes),
        duplicates=COUNT - len(set(hashes)),
        consecutive=[i for i in range(1, COUNT) if hashes[i] == hashes[i - 1]],
    )
    if full:
        sheet(dest / (name + "-overview.jpg"), overview, 4)
        sheet(dest / (name + "-doors.jpg"), passages, 5)
        result["details"] = {}
        for k, crops in detail.items():
            assert len(crops) == 6
            start = DETAIL[k][0]
            sheet(
                dest / (name + "-" + k + ".jpg"), [stamp(im, start + j, 560) for j, im in enumerate(crops)], 3
            )
            result["details"][k] = {
                "first": start,
                "mean_abs": [float(cv.absdiff(crops[j], crops[j - 1]).mean()) for j in range(1, 6)],
            }
    (dest / (name + "-levels.json")).write_text(json.dumps({"Y": Y, "MAD": D, "skip": skip}))
    return result


def report(root, dest):
    validate(root)
    dest.mkdir(exist_ok=True)
    proof = {}
    for name in ["source", *NAMES]:
        path = root / (name + ".mp4")
        info = {} if name == "source" else probe(path)
        info.update(analyze(dest, name, source(root) if name == "source" else decode(path)))
        proof[name] = info
        print(name, info["duplicates"], info["brightness"][:1], flush=True)
        (dest / "audit.json").write_text(json.dumps(proof, indent=2))
    rows = load(root / "frames.json")
    seam = [r["index"] for r in rows if r["index"] and r["transition"] == "cut"]

    def raw(i):
        return cv.imread(str(root / "frames" / f"{i:04}.png"))

    for key in ("brightness", "isolated"):
        ids = [p[0] for p in proof["source"][key]]
        sheet(
            dest / (key + ".jpg"), [stamp(raw(j), j, 448) for i in ids for j in (max(0, i - 1), i, i + 1)], 3
        )
    if seam:
        sheet(
            dest / "seams.jpg",
            [stamp(raw(j), j, 288) for i in seam for j in range(i - 1, min(i + 11, COUNT))],
            6,
        )
    (dest / "seams.json").write_text(
        json.dumps(
            {"cuts": seam, "overlap": [[r["index"], r["retake_mae"]] for r in rows if "retake_mae" in r]},
            indent=2,
        )
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    report(root, root / "review")
