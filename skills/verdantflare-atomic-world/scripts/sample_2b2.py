import cv2, sys, json, hashlib, io, tarfile
from pathlib import Path
import numpy as np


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
    for k in range(968):
        n = 360 + round(k * 20 / 3)
        while pos < n:
            if not cap.grab():
                raise EOFError(n)
            pos += 1
        ok, img = cap.retrieve()
        if not ok:
            raise IOError(n)
        gray = cv2.cvtColor(cv2.resize(img, (960, 540), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        sharp = cv2.Laplacian(gray, cv2.CV_64F).var()
        diff = 255 if last is None else cv2.absdiff(gray, last).mean()
        reason = ("duplicate" if diff < 0.8 else "exposure_or_fade" if
                  max((gray >= 250).mean(), (gray <= 5).mean()) > .75 else
                  "blur" if sharp < 15 else "")
        t = n / 30
        zone = "B" if 112 <= t < 166 else "A" if t >= 166 else "balcony" if 82 <= t < 101 else "living"
        rows.append(dict(k=k, frame=n, time=t, pts_ms=cap.get(cv2.CAP_PROP_POS_MSEC),
                         area=zone, sharpness=round(sharp, 2), reason=reason))
        if reason:
            continue
        last = gray
        fid = f"src_{n:05d}"
        name = fid + ".jpg"
        data = cv2.imencode(".jpg", cv2.resize(img, (1280, 720), interpolation=cv2.INTER_AREA),
                            [cv2.IMWRITE_JPEG_QUALITY, 94])[1].tobytes()
        if shard is None or shard.offset + len(data) + 16384 > 23 * 1024**2:
            if shard:
                shard.close()
            shard = tarfile.open(out / f"shard_{count:02d}.tar", "w")
            count += 1
        info = tarfile.TarInfo(name)
        info.size = len(data)
        shard.addfile(info, io.BytesIO(data))
        rows[-1]["index"] = len(frames)
        frames.append(dict(frame_id=fid, source="real_capture", path="world-factory/020/full/" + name, timestamp_sec=t,
                           sha256=hashlib.sha256(data).hexdigest(), held_out=len(frames) % 5 == 2))
    if shard:
        shard.close()
    cap.release()
    (out / "samples.json").write_text(json.dumps(rows, indent=2))
    manifest = dict(frames=frames, all_submodels=True, train_steps=1500, mvs_max_image_size=640)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(len(rows), len(frames), count)


if __name__ == "__main__":
    sample(sys.argv[1], Path(sys.argv[2]))
