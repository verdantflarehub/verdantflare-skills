"""Compare A4 stills and verify the 24 Hz walk samples. Arguments: v4.5 variant."""
import csv
import hashlib
import json
import sys
from pathlib import Path

import cv2
import numpy as np

from a4_v45_compare055 import metrics, save, verify
from a4_v45_compare056 import read

DETAIL = {
    "bath": ("bathA", 837, 134, 354, 491),
    "bathB": ("bathB", 1430, 180, 385, 474),
    "closet": ("bathA", 534, 198, 311, 631),
    "stone": ("bathA", 1035, 712, 760, 364),
    "stoneB": ("bathB", 688, 608, 900, 282),
    "mirror": ("bathA", 1230, 120, 286, 420),
    "trim": ("2380", 1780, 650, 100, 430),
    "glass": ("780", 1100, 0, 666, 182),
    "steel": ("780", 1205, 106, 635, 745),
    "floor": ("2380", 610, 613, 645, 430),
    "window": ("2380", 517, 79, 778, 730),
    "paint": ("2380", 1272, 278, 240, 203),
    "entry": ("3180", 821, 128, 623, 536),
}


def tile(img, label, w=640):
    h = w*9//16
    a = np.full((h+32, w, 3), 29, np.uint8)
    a[32:] = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
    cv2.putText(a, label, (10, 23), 0, .59, (242, 242, 242), 1, cv2.LINE_AA)
    return a


def walk_metrics(take, route):
    """Use server frame-ready timestamps, not MCP round trips or rolling FPS."""
    run = json.loads((take / "walk.json").read_bytes())
    frames = run["samples"]
    assert np.all(np.diff([s["frame_id"] for s in frames]) == 1)
    seq = np.array([s["applied_command_seq"] for s in frames])
    assert np.all(np.diff(seq) >= 0)
    changes = np.r_[0, np.flatnonzero(np.diff(seq)) + 1]
    assert len(changes) == len(run["commands"])
    for at, (idx, _) in zip(changes, run["commands"], strict=True):
        pose = route[idx]
        x, y, z = pose["position_m"]
        i, j, k, w = pose["rotation_xyzw"]
        np.testing.assert_allclose(frames[at]["location_cm"], [-100*z, 100*x, 100*y], atol=.01)
        assert abs(np.dot(frames[at]["rotation_quat_xyzw"], [k, -i, -j, w])) > .999999
    timestamps = np.array([s["timestamp_us"] for s in frames], dtype=np.int64)
    dt = np.diff(timestamps) / 1000
    assert dt.min() > 0
    ms = (timestamps - timestamps[0]) / 1000
    starts = ms[ms + 1000 <= ms[-1]]
    counts = np.searchsorted(ms, starts + 1000, side="right") - np.searchsorted(ms, starts, side="right")
    return dict(poses=len(changes), frames=len(frames), duration_s=ms[-1]/1000,
                fps=1000/dt.mean(), mean_ms=dt.mean(), p95_ms=np.percentile(dt, 95),
                max_ms=dt.max(), minimum_frames_per_sliding_second=int(counts.min()))


def mirror_edge(img):
    """RMS lateral deviation from a straight line on the reflected left jamb."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(float)
    rows = np.arange(228, 545)
    center = np.rint(149-.045*(rows-190)).astype(int)+1200
    points = center[:, None]+np.arange(-6, 8)
    weight = np.maximum(0, np.diff(gray[rows[:, None], points], axis=1))
    x = (weight*points[:, :-1]).sum(1)/np.maximum(weight.sum(1), 1)
    residual = x - np.polyval(np.polyfit(rows, x, 1), rows)
    return float(np.std(residual))


def compare(root, variant):
    stage = root / "real059" / variant
    take = stage / "take"
    output = stage / "compare"
    output.mkdir(exist_ok=False)
    shots = json.loads((take / "receipt.json").read_bytes())["shots"]
    poses = json.loads((root / "real059/poses.json").read_bytes())
    route = json.loads((root / "video/walk052/route.json").read_bytes())
    walk = walk_metrics(take, route)
    (output / "walk-stats.json").write_text(json.dumps(walk, indent=2))
    rooms = dict(bathA=5700, bathB=4200, bedA=5160)
    stats, details, grid, extra = [], {}, [], []

    def check(key, pose):
        path = take / (key + ".png")
        assert hashlib.sha256(path.read_bytes()).hexdigest() == shots[key]["sha"]
        verify(path.with_suffix(".json"), pose, "off" if key.startswith("off") else "on")
        if key in rooms or key.removeprefix("off") in rooms:
            assert json.loads(path.with_suffix(".json").read_bytes())["camera"]["camera_id"] == key.removeprefix("off")
        return read(path)

    for key in [*poses, *rooms]:
        ref = (root / "wall051/refs" / f"{rooms[key]}.jpg" if key in rooms
               else root / "real055" / f"ref{key}.png")
        before = read(root / "real056/c/take" / (key + ".png"))
        current = check(key, poses.get(key, {}))
        images = [read(ref), before, current]
        save(output / (key + ".png"), np.hstack(images))
        tiles = []
        for label, img in zip(("Real", "056 C", "059 "+variant), images, strict=True):
            stats.append([key, label, *metrics(img)])
            tiles.append(tile(img, f"{key}   {label}"))
        (extra if key in rooms else grid).append(np.hstack(tiles))
        if key == "bedA":
            continue
        off = check("off"+key, poses.get(key, {}))
        if key == "bathA":
            details["mirror_edge_px"] = [mirror_edge(a) for a in (before, current, off)]
        for name, (camera, x, y, w, h) in DETAIL.items():
            if camera != key:
                continue
            crops = [a[y:y+h, x:x+w] for a in (before, current, off)]
            save(output / (name+"-detail.png"), np.hstack(crops))
            details[name] = []
            for a in crops:
                gray = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float32)
                details[name].append(dict(rgb=a.mean((0, 1))[::-1].tolist(),
                                          p=np.percentile(gray, [5, 50, 95]).tolist(),
                                          residual=float((gray-cv2.GaussianBlur(gray, (0, 0), 1.3)).std())))
    save(output / "main.jpg", np.vstack(grid))
    save(output / "rooms.jpg", np.vstack(extra))
    (output / "details.json").write_text(json.dumps(details, indent=2))
    tiles = []
    for i in range(0, len(route), 96):
        key = f"s{i//24:03}"
        img = check(key, route[i])
        stats.append([key, variant, *metrics(img)])
        tiles.append(tile(img, f"{i//24}s   #{i}", 480))
    save(output / "house.jpg", np.vstack([np.hstack(tiles[j:j+4]) for j in range(0, len(tiles), 4)]))
    with (output / "stats.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow("camera source p1 p5 p50 p95 p99 dark rb0 rb5 rb95 rb100 saturation hot".split())
        writer.writerows(stats)


if __name__ == "__main__":
    compare(Path(sys.argv[1]), sys.argv[2])
