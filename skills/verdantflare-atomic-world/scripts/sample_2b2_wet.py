import hashlib
import io
import json
import sys
import tarfile
from contextlib import ExitStack
from pathlib import Path

import cv2
import numpy as np

# Pixel envelopes measured on 200 x 112 frames. Each group tracks a visible mirror.
MIRRORS = [
    [
        (1373, 159, 200, 67),
        (1375, 180, 200, 62),
        (1380, 58, 72, 61),
        (1385, 29, 66, 58),
        (1390, 52, 91, 60),
        (1395, 65, 105, 64),
        (1400, 68, 109, 67),
        (1405, 54, 98, 66),
        (1410, 0, 59, 76),
        (1413, 0, 24, 85),
        (1416, 0, 3, 88),
    ],
    [
        (1376, 196, 200, 72),
        (1380, 89, 103, 55),
        (1385, 76, 100, 56),
        (1390, 105, 129, 59),
        (1395, 121, 153, 64),
        (1400, 127, 159, 65),
        (1405, 115, 145, 64),
        (1410, 79, 108, 68),
        (1415, 37, 75, 69),
        (1419, 0, 18, 74),
        (1421, 0, 1, 75),
    ],
    [
        (1823, 108, 122, 72),
        (1825, 108, 125, 73),
        (1830, 86, 102, 63),
        (1835, 84, 104, 67),
        (1840, 94, 114, 60),
        (1845, 115, 138, 59),
        (1850, 139, 166, 60),
        (1855, 141, 175, 62),
        (1860, 137, 178, 64),
        (1865, 134, 173, 63),
        (1870, 133, 171, 64),
        (1875, 130, 168, 65),
        (1880, 133, 168, 60),
        (1885, 127, 165, 62),
        (1890, 129, 162, 63),
        (1895, 125, 159, 63),
        (1900, 139, 178, 61),
        (1905, 183, 200, 62),
        (1910, 196, 200, 60),
        (1915, 160, 200, 78),
        (1920, 110, 200, 91),
        (1925, 20, 111, 79),
        (1930, 0, 81, 88),
        (1935, 0, 89, 89),
        (1940, 0, 94, 87),
        (1945, 0, 94, 90),
        (1950, 0, 89, 91),
        (1955, 0, 78, 100),
        (1960, 0, 62, 105),
        (1965, 0, 53, 110),
        (1970, 0, 61, 108),
        (1975, 0, 80, 96),
        (1980, 93, 180, 81),
        (1983, 175, 200, 89),
    ],
    [
        (1824, 117, 132, 70),
        (1825, 119, 133, 74),
        (1830, 113, 134, 68),
        (1835, 115, 140, 70),
        (1840, 125, 161, 67),
        (1845, 155, 195, 71),
        (1850, 183, 200, 77),
        (1855, 190, 200, 75),
        (1860, 199, 200, 81),
    ],
    [
        (1921, 188, 200, 72),
        (1925, 141, 182, 64),
        (1930, 101, 136, 60),
        (1935, 106, 138, 62),
        (1940, 112, 142, 66),
        (1945, 111, 143, 68),
        (1950, 108, 136, 71),
        (1955, 95, 126, 72),
        (1960, 75, 110, 75),
        (1965, 61, 95, 79),
        (1970, 70, 104, 79),
        (1975, 89, 119, 73),
        (1980, 192, 200, 80),
    ],
    [
        (2099, 0, 40, 50),
        (2100, 0, 43, 50),
        (2105, 0, 49, 65),
        (2110, 0, 61, 68),
        (2115, 0, 51, 77),
        (2120, 0, 1, 82),
    ],
    [
        (2100, 42, 57, 50),
        (2105, 55, 72, 59),
        (2110, 68, 88, 62),
        (2115, 59, 84, 66),
        (2120, 35, 56, 60),
        (2125, 0, 25, 60),
        (2130, 0, 3, 65),
    ],
]


def mask(img, tenth):
    boxes = []
    for track in MIRRORS:
        if track[0][0] <= tenth <= track[-1][0]:
            ts, *axes = zip(*track)
            x, X, Y = [np.interp(tenth, ts, a) for a in axes]
            pad = (
                18
                if 1374 <= tenth < 1385 or 1916 <= tenth <= 1925 or 1976 <= tenth < 1985
                else 5
            )
            left, right, bottom = (
                max(0, int((x - pad) * 6.4)),
                min(1280, int((X + pad) * 6.4)),
                min(720, int((Y + 5) * 720 / 112)),
            )
            boxes.append([left, right, bottom])
            img[:bottom, left:right] = 120
    return boxes


def sample(video, out):
    cap = cv2.VideoCapture(video)
    if cap.get(cv2.CAP_PROP_FPS) != 30:
        raise ValueError("Expected 30 fps constant frame rate")
    out.mkdir(parents=True, exist_ok=False)
    rows, frames = [], []
    last = None
    pos = -1
    shard = None
    count = 0
    (out / "original").mkdir()
    with ExitStack() as stack:
        for k, tick in enumerate([*range(1350, 1540), *range(1820, 2150)]):
            n = tick * 3
            while pos < n:
                if not cap.grab():
                    raise EOFError(n)
                pos += 1
            ok, img = cap.retrieve()
            if not ok:
                raise OSError(n)
            gray = cv2.cvtColor(
                cv2.resize(img, (960, 540), interpolation=cv2.INTER_AREA),
                cv2.COLOR_BGR2GRAY,
            )
            sharp = cv2.Laplacian(gray, cv2.CV_64F).var()
            diff = 255 if last is None else cv2.absdiff(gray, last).mean()
            reason = (
                "duplicate"
                if diff < 0.8
                else "exposure_or_fade"
                if max((gray >= 250).mean(), (gray <= 5).mean()) > 0.75
                else "blur"
                if sharp < 15
                else ""
            )
            t = n / 30
            zone = "B" if t < 166 else "A"
            rows.append(
                {
                    "k": k,
                    "frame": n,
                    "time": t,
                    "pts_ms": cap.get(cv2.CAP_PROP_POS_MSEC),
                    "area": zone,
                    "sharpness": round(sharp, 2),
                    "reason": reason,
                }
            )
            if reason:
                continue
            last = gray
            fid = f"src_{n:05d}"
            name = fid + ".jpg"
            rgb = cv2.resize(img, (1280, 720), interpolation=cv2.INTER_AREA)
            cv2.imwrite(str(out / "original" / name), rgb, [1, 97])
            rows[-1]["masks"] = mask(rgb, tick)
            data = cv2.imencode(".jpg", rgb, [cv2.IMWRITE_JPEG_QUALITY, 94])[
                1
            ].tobytes()
            if shard is None or shard.offset + len(data) + 16384 > 23 * 1024**2:
                if shard:
                    shard.close()
                shard = stack.enter_context(
                    tarfile.open(out / f"shard_{count:02d}.tar", "w")
                )
                count += 1
            info = tarfile.TarInfo(name)
            info.size = len(data)
            shard.addfile(info, io.BytesIO(data))
            rows[-1]["index"] = len(frames)
            frames.append(
                {
                    "frame_id": fid,
                    "source": "real_capture",
                    "path": "world-factory/wet021/" + name,
                    "timestamp_sec": t,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "held_out": len(frames) % 4 == 2,
                }
            )
        if shard:
            shard.close()
    cap.release()
    (out / "samples.json").write_text(json.dumps(rows, indent=2))
    manifest = {
        "frames": frames,
        "all_submodels": True,
        "train_steps": 1500,
        "mvs_max_image_size": 640,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(len(rows), len(frames), count)


if __name__ == "__main__":
    sample(sys.argv[1], Path(sys.argv[2]))
