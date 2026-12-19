"""Sample one person in a single shot from local video and an ONNX heatmap model."""

import argparse
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort


def samples(video, ticks):
    cap = cv2.VideoCapture(str(video))
    prev = current = None
    try:
        for t in ticks:
            while prev is None or current[0] < t:
                ok, image = cap.read()
                if not ok:
                    raise ValueError("Video ended before the last requested timestamp")
                stamp = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
                if prev is None:
                    prev = stamp, image
                else:
                    prev = current
                    if stamp <= prev[0]:
                        raise ValueError("Decoder lacks monotone timestamps")
                current = stamp, image
            chosen = min((prev, current), key=lambda pair: abs(pair[0] - t))
            if abs(chosen[0] - t) > 0.1:
                raise ValueError("Source gap; split this shot")
            yield chosen
    finally:
        cap.release()


def pose(session, frame, box):
    cx, cy, height = box
    scale = 256 / (height * 1.25)
    affine = np.float32([[scale, 0, 96 - cx * scale], [0, scale, 128 - cy * scale]])
    rgb = cv2.warpAffine(frame, affine, (192, 256))[:, :, ::-1]
    img = (rgb / 255.0 - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    tensor = np.ascontiguousarray(img.transpose(2, 0, 1)[None], np.float32)
    heat = session.run(None, {session.get_inputs()[0].name: tensor})[0][0]
    if len(heat) != 133:
        heat = heat[:17]
    if heat[:17].shape != (17, 64, 48) or not np.isfinite(heat).all():
        raise ValueError("Expected 17 COCO heatmaps at 64 by 48")
    peaks = []
    for h in heat:
        y, x = np.unravel_index(h.argmax(), h.shape)
        # Local subpixel centre of the positive peak.
        yy, xx = np.mgrid[max(0, y - 2) : y + 3, max(0, x - 2) : x + 3]
        yy, xx = np.minimum(yy, 63), np.minimum(xx, 47)
        weight = np.maximum(h[yy, xx], 0) ** 2 + 1e-12
        peaks.append(
            [
                cx + (np.average(xx, weights=weight) * 4 - 96) / scale,
                cy + (np.average(yy, weights=weight) * 4 - 128) / scale,
                h[y, x],
            ]
        )
    return np.array(peaks)


def capture(video, model, keys, fps):
    if (
        keys.ndim != 2
        or keys.shape[1] != 4
        or len(keys) < 2
        or not np.isfinite(keys).all()
        or (np.diff(keys[:, 0]) <= 0).any()
        or (keys[:, 3] < 12).any()
        or keys[0, 0] < 0
        or not 6 <= fps <= 120
    ):
        raise ValueError(
            "Supply ordered seconds,centre_x,centre_y,height in source pixels"
        )
    ticks = np.arange(keys[0, 0], keys[-1, 0], 1 / fps)
    boxes = np.stack([np.interp(ticks, keys[:, 0], v) for v in keys.T[1:]], axis=1)
    session = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
    source, points = [], []
    for (stamp, image), box in zip(samples(video, ticks), boxes, strict=True):
        source.append(stamp)
        points.append(pose(session, image, box))
    points = np.array(points)
    result = {
        "time": ticks,
        "source_seconds": np.array(source),
        "points": points[:, :17],
        "boxes": boxes,
    }
    if points.shape[1] == 133:
        result["hands"] = points[:, 91:].reshape(len(points), 2, 21, 3)
        result["wholebody"] = points
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("video", "model", "keys", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--fps", type=int, default=24)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output")
    result = capture(
        args.video, args.model, np.loadtxt(args.keys, delimiter=","), args.fps
    )
    with args.output.open("xb") as stream:
        np.savez_compressed(stream, **result)
