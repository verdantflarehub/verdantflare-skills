"""Offline Shot.yaml compiler and binding to fixed Artifact versions."""
import hashlib
import math
import re

import artifact_reuse

from adapters.seedance_26 import render

ADAPTERS = {
    "seedance_2_6": ("jimeng", render),
    "seedance_2_6_flash": ("jimeng", render),
}
MODES = {"i2va": "image_to_video", "t2va": "text_to_video",
         "fl2va": "first_last_frame_to_video", "ref2va": "reference_to_video"}


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"missing or invalid {name}")
    return value.strip()


def _media(shot, mode):
    refs = shot.get("references", {})
    if not isinstance(refs, dict) or set(refs) - {"images", "videos", "audios"}:
        raise ValueError("invalid references")
    media = []
    for kind in ("images", "videos", "audios"):
        items = refs.get(kind, [])
        if not isinstance(items, list):
            raise ValueError(f"references.{kind} must be a list")
        for item in items:
            if not isinstance(item, dict):
                raise ValueError(f"invalid {kind} item")
            media.append({"kind": kind, "asset": _text(item.get("asset"), "asset"),
                          "purpose": _text(item.get("role"), "role")})
    roles = [(m["kind"], m["purpose"]) for m in media]
    first = ("images", "first_frame")
    last = ("images", "last_frame")
    warnings = []
    if mode == "ref2va":
        if not roles:
            raise ValueError("ref2va requires references")
        for kind in ("images", "videos", "audios"):
            for index, item in enumerate(refs.get(kind, [])):
                purpose = item["role"].strip()
                if purpose in ("first_frame", "last_frame"):
                    warnings.append({
                        "code": "ref2va_frame_role",
                        "field": f"references.{kind}[{index}].role",
                        "message": f"REF2VA 保留 {purpose} 用途并继续执行，多参考模式不保证锁定首尾帧。",
                    })
    elif mode == "fl2va":
        if first not in roles:
            raise ValueError("fl2va requires references.images with role first_frame")
        if roles not in ([first], [first, last], [last, first]):
            raise ValueError("fl2va accepts one first_frame image and an optional last_frame image")
        # Jimeng consumes positional refs. Bind the declared roles, never infer them from the scene.
        media.sort(key=lambda item: item["purpose"] == "last_frame")
    elif roles != {"i2va": [first], "t2va": []}[mode]:
        raise ValueError(f"references do not match {mode}")
    return media, warnings


def compile_yaml(path):
    try:
        import yaml
    except ImportError as exc:
        raise ValueError("Shot.yaml requires PyYAML") from exc
    try:
        shot = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid Shot.yaml: {exc}") from exc
    if not isinstance(shot, dict) or "book_sha256" in shot:
        raise ValueError("expected standalone Shot.yaml, use indexed JSON for director books")
    g, d = shot.get("generation"), shot.get("director")
    if not isinstance(g, dict) or not isinstance(d, dict):
        raise ValueError("generation and director mappings required")
    model = re.sub(r"[\s.-]+", "_", _text(g.get("model"), "model").lower())
    if model not in ADAPTERS:
        raise ValueError(f"no Shot.yaml adapter for {model}")
    route, adapter = ADAPTERS[model]
    if g.get("route", route) != route:
        raise ValueError("generation.route conflicts with model")
    mode = _text(g.get("mode"), "mode").lower()
    if mode not in MODES or g.get("generate_audio", True) is not True:
        raise ValueError("unsupported mode or generate_audio for Jimeng")
    size, duration = g.get("size"), g.get("duration")
    if not isinstance(size, list) or len(size) != 2 or not all(type(n) is int and n > 0 for n in size):
        raise ValueError("generation.size must be [width, height]")
    w, h = size
    divisor = math.gcd(w, h)
    resolution = {720: "720p", 1080: "1080p", 2160: "4k"}.get(min(size))
    if f"{w // divisor}:{h // divisor}" not in {"16:9", "9:16", "4:3", "3:4", "1:1", "21:9"}:
        raise ValueError("unsupported aspect ratio for Seedance 2.6")
    if not resolution or type(duration) is not int or not 4 <= duration <= 30:
        raise ValueError("unsupported size or duration for Seedance 2.6")
    fps = g.get("fps", 24)
    if not _number(fps) or fps <= 0:
        raise ValueError("invalid fps")
    if "sound" in d and not isinstance(d["sound"], str):
        raise ValueError("director.sound must be text")
    beats = d.get("beats")
    if not isinstance(beats, list) or not beats or type(d.get("continuous_shot", True)) is not bool:
        raise ValueError("director.beats must be nonempty and continuous_shot boolean")
    _text(d.get("scene"), "director.scene")
    labels = set()
    end = 0
    for i, beat in enumerate(beats, 1):
        span = beat.get("time") if isinstance(beat, dict) else None
        if not (isinstance(span, list) and len(span) == 2 and all(map(_number, span))
                and span[0] == end and span[1] > end):
            raise ValueError(f"beat {i}: time must start at {end} and advance")
        end = span[1]
        _text(beat.get("action"), f"beat {i} action")
        for field in ("id", "expression", "sound", "vfx"):
            if field in beat and not isinstance(beat[field], str):
                raise ValueError(f"beat {i}: invalid {field}")
        if "id" in beat:
            label = _text(beat["id"], f"beat {i} id")
            if label in labels:
                raise ValueError(f"duplicate beat id: {label}")
            labels.add(label)
        camera = beat.get("camera", {})
        if not isinstance(camera, dict) or type(camera.get("is_moving", True)) is not bool:
            raise ValueError(f"beat {i}: invalid camera")
        for field in ("movement", "framing", "angle"):
            if field in camera and not isinstance(camera[field], str):
                raise ValueError(f"beat {i}: invalid camera.{field}")
    if end != duration:
        raise ValueError("beat timeline does not match duration")
    media, warnings = _media(shot, mode)
    prompt, edit_notes = adapter(d, fps, mode, shot.get("references"))
    if len(prompt) > 20000:
        raise ValueError("compiled prompt exceeds 20000 characters")
    return {"route": route, "model": model, "mode": MODES[mode],
            "aspect_ratio": f"{w // divisor}:{h // divisor}", "duration_seconds": duration,
            "resolution": resolution, "prompt": prompt, "assets": media, "edit_notes": edit_notes,
            **({"warnings": warnings} if warnings else {})}


def bind_artifacts(path, assets, project_id, lookup):
    """Use explicit versions or paired local originals. A shot never authorizes uploads."""
    result = {"images": [], "videos": [], "audios": []}
    for asset in assets:
        value, kind = asset["asset"], asset["kind"]
        expected = None
        if value.startswith("vfa1_"):
            ident = value
        else:
            file = path.parent / value
            if not file.is_file() or file.is_symlink():
                raise ValueError("missing local original or fixed artifact_id")
            expected = artifact_reuse.read_sidecar(file)
            if not expected:
                raise ValueError("Use Artifact to register this original before submitting a shot")
            digest = hashlib.sha256()
            with file.open("rb") as stream:
                for block in iter(lambda: stream.read(1048576), b""):
                    digest.update(block)
            if digest.hexdigest() != expected["sha256"] or file.stat().st_size != expected["size"]:
                raise ValueError("Local original changed. Confirm its new version through Artifact")
            ident = expected["artifact_id"]
        info = lookup(project_id, ident, kind)
        if expected is not None and info != expected:
            raise ValueError("Local receipt differs from the authorized version")
        result[kind].append(f"{info['artifact_id']}={asset['purpose']}")
    return result
