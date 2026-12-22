"""Prepare full resolution A4 views with MediaPipe multiclass selfie masks on CPU."""

import json
import sys
import tarfile
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np

root, out, model = map(Path, sys.argv[1:4])
out.mkdir(exist_ok=True, parents=True)


def read(name):
    return json.loads((root / (name + ".json")).read_bytes())


cams = read("021/survey/cams")
poses = read("wet021/survey/poses")
fits = read("wet021/transforms")
regs = read("021/registration")
meta = {}
seg = mp.tasks.vision.ImageSegmenter.create_from_options(
    mp.tasks.vision.ImageSegmenterOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model)),
        output_confidence_masks=True,
    )
)
cv2.setNumThreads(3)


def process(group, i, im, c, t, key):
    name = f"{group}_{i}"
    assert im.shape[:2] in [(720, 1280), (1060, 1888)]
    fx, fy, cx, cy, *dist = c["K"]
    K = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1.0]])
    im = cv2.undistort(im, K, np.array(dist)) if dist else im
    row = {
        "key": key,
        "K": K.tolist(),
        "sharp": float(
            cv2.Laplacian(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), cv2.CV_32F).var()
        ),
    }
    meta[name] = row
    if t is not None:
        mat = np.array(t) @ c["pose"]
        mat[:3, :3] /= np.linalg.norm(mat[:3, 0])
        row["pose"] = mat.tolist()
    hold = group != "019" and i in (12, 227, 662, 452, 1890, 1405)
    if hold:
        row["exclude"] = "holdout"
    elif 438 <= i <= 446:
        row["exclude"] = "B lobby"
    elif t is None:
        row["exclude"] = "no global transform"
    if hold or "exclude" not in row:
        assert cv2.imwrite(
            str(out / (name + ".png")), im, [cv2.IMWRITE_PNG_COMPRESSION, 1]
        )
    if "exclude" not in row:
        res = seg.segment(
            mp.Image(
                image_format=mp.ImageFormat.SRGB,
                data=cv2.cvtColor(im, cv2.COLOR_BGR2RGB),
            )
        )
        mask = (res.confidence_masks[0].numpy_view() < 0.80).astype(np.uint8) * 255
        mask = cv2.dilate(mask, np.ones((17, 17), np.uint8))
        row["masked"] = float(mask.mean() / 255)
        assert cv2.imwrite(str(out / (name + "_mask.png")), mask)
    if len(meta) % 100 == 0:
        print(len(meta), name, flush=True)


def reference(source):
    # Radial map fitted to 2967 SIFT matches across the seven 019 rectified pairs.
    y, x = np.indices((1060, 1888), dtype=np.float32)
    u, v = (x - 944) / 944, (y - 530) / 944
    r = u * u + v * v
    scale = 945.97361715 - 7.78503381 * r + 7.21550659 * r * r
    t = read("019/whole-2b2/alignment")["scene_to_plan"]
    for c in read("019/reference/cameras_extrinsics")["cameras"]:
        im = cv2.imread(str(source / c["name"].split("_", 2)[2]))
        assert im.shape[:2] == (1080, 1920)
        im = cv2.remap(im, u * scale + 961.585, v * scale + 540.985, cv2.INTER_LINEAR)
        process(
            "019",
            int(c["name"][6:11]),
            im,
            {"K": c["params"], "pose": np.array(c["c2w_opencv"]).reshape(4, 4)},
            t,
            "reference",
        )
    (out / "reference.json").write_text(json.dumps(meta))


if len(sys.argv) > 4:
    reference(Path(sys.argv[4]))
    sys.exit()
candidate = read("021/survey/fits")
lookup = {c["name"].split("_", 2)[2]: int(i) for i, c in cams.items()}
for path in sorted((root / "020").glob("shard_*.tar")):
    with tarfile.open(path) as tar:
        for m in tar:
            if m.name not in lookup:
                continue
            i = lookup[m.name]
            c = cams[str(i)]
            r = next(
                (
                    r
                    for r in regs
                    if r["start"] <= i <= r["end"]
                    and int(r["path"].split("/")[-2]) == c["model"]
                ),
                {},
            )
            process(
                "021",
                i,
                cv2.imdecode(np.frombuffer(tar.extractfile(m).read(), np.uint8), 1),
                c,
                r.get("colmap_to_apartment")
                or candidate.get(r.get("key"), {}).get("candidate"),
                r.get("key"),
            )
for tick, c in poses.items():
    i = int(tick)
    keys = [k for k, f in fits.items() if f["id"] == [c["model"], c["segment"]]]
    key = min(
        keys, key=lambda k: min(abs(i - n) for n in fits[k]["controls"]), default=None
    )
    process(
        "wet021",
        i,
        cv2.imread(str(root / f"wet021/original/src_{i * 3:05d}.jpg")),
        c,
        fits[key]["matrix"] if key else None,
        key,
    )
(out / "views.json").write_text(json.dumps(meta))
print(len(meta))
