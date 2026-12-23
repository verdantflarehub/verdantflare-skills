"""Build binary Midjourney selections locally. No image leaves this module."""
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

OVAL = (10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397,
        365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136, 172, 58,
        132, 93, 234, 127, 162, 21, 54, 103, 67, 109)
FEATURES = (70, 63, 105, 66, 107, 336, 296, 334, 293, 300, 263, 346,
            352, 280, 291, 405, 17, 181, 61, 50, 123, 117, 33)


def detect(source, model):
    import mediapipe as mp
    import numpy as np

    options = mp.tasks.vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model)), num_faces=10,
        min_face_detection_confidence=0.7, min_face_presence_confidence=0.7)
    frame = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.asarray(source.convert("RGB")))
    with mp.tasks.vision.FaceLandmarker.create_from_options(options) as detector:
        faces = detector.detect(frame).face_landmarks
    return sorted(faces, key=lambda face: face[1].x)


def region(size, faces, mode, index=None):
    if not faces or (len(faces) != 1 and index is None):
        raise ValueError("未检测到唯一人脸，请指定从左至右的 --face-index 或提供遮罩")
    index = 1 if index is None else index
    if not 1 <= index <= len(faces):
        raise ValueError("人脸序号超出范围")
    face = faces[index - 1]
    w, h = size
    points = [(round(p.x * (w - 1)), round(p.y * (h - 1))) for p in face]
    if any(not (0 <= points[i][0] < w and 0 <= points[i][1] < h) for i in OVAL):
        raise ValueError("人脸超出画面，请提供修正遮罩")
    span = abs(points[454][0] - points[234][0])
    eyes = [abs(points[a][0] - points[b][0]) for a, b in ((33, 133), (362, 263))]
    if span < 32 or min(eyes) < max(3, max(eyes) * 0.35):
        raise ValueError("人脸过小或侧转过大，请提供修正遮罩")
    mask = Image.new("L", size, 0)
    polygon = OVAL if mode == "face" else FEATURES
    ImageDraw.Draw(mask).polygon([points[i] for i in polygon], fill=255)
    if mode == "features":
        mask = mask.filter(ImageFilter.MaxFilter(2 * min(8, max(1, span // 60)) + 1))
        mask = ImageChops.darker(mask, region(size, faces, "face", index))
    return mask


def build(source_path, destination, mode, model=None, index=None, custom=None):
    with Image.open(source_path) as src:
        if src.getexif().get(274, 1) != 1 or src.format not in ("PNG", "JPEG"):
            raise ValueError("请使用方向已校正的 PNG 或 JPEG 底图")
        if custom:
            with Image.open(custom) as raw:
                if raw.format != "PNG" or raw.mode != "L" or "transparency" in raw.info:
                    raise ValueError("遮罩须为不含透明色的 8 位灰度 PNG")
                mask = raw.copy()
        else:
            if not model or not Path(model).is_file():
                raise ValueError("缺少本地人脸关键点模型，请设置 --face-model")
            mask = region(src.size, detect(src, model), mode, index)
        hist = mask.histogram()
        if mask.size != src.size or not hist[0] or not hist[255] or sum(hist[1:255]):
            raise ValueError("遮罩须同尺寸，仅含黑白且不能全黑或全白")
        with Path(destination).open("xb") as stream:
            mask.save(stream, "PNG")
