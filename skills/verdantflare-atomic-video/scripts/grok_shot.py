"""Offline Grok Shot.yaml preview and explicit Studio submission."""
import argparse
import artifact_reuse
import hashlib
import json
import math

from pathlib import Path, PureWindowsPath


def digest(data):
    return hashlib.sha256(data).hexdigest()


def stamp(obj):
    return digest(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_shot(path):
    import yaml

    class Loader(yaml.SafeLoader):
        depth = 0

        def compose_node(self, parent, index):
            self.depth += 1
            require(self.depth <= 16 and not self.check_event(yaml.AliasEvent), "YAML depth or alias")
            node = super().compose_node(parent, index)
            self.depth -= 1
            return node

        def construct_mapping(self, node, deep=False):
            result = {}
            for k, v in node.value:
                key = self.construct_object(k)
                require(isinstance(key, str) and key not in result, f"invalid or duplicate key at {k.start_mark}")
                result[key] = self.construct_object(v)
            return result

    with Path(path).open("rb") as f:
        raw = f.read(262145)
    require(len(raw) <= 262144, "Shot.yaml exceeds 256 KiB")
    try:
        data = yaml.load(raw.decode("utf-8-sig"), Loader=Loader)
    except yaml.YAMLError as exc:
        raise ValueError(str(exc)) from exc
    return data, digest(raw)


def fields(obj, name, allowed):
    require(isinstance(obj, dict), name + " must be a mapping")
    extra = set(obj) - set(allowed.split())
    require(not extra, f"{name} unsupported fields: {sorted(extra)}")


def string(value, name):
    require(isinstance(value, str) and value.strip(), name + " requires text")
    return value


def render(data, model):
    require(isinstance(data, dict), "Shot.yaml must be a mapping")
    if "generation" in data:
        raise ValueError("H3 generation/references/director: use H3 compiler; Grok cannot honor H3 controls")
    fields(data, "shot", "schema_version revision id title style_id identity_ref subject beat frame narrative camera lighting video")
    version = data.get("schema_version", 1)
    require(type(version) is int and version == 1, "schema_version")
    string(data.get("id"), "id")
    video = data.get("video")
    fields(video, "video", "target status duration_s audio timeline review first_frame")
    require(video.get("target") in ("Grok Video", model), "video.target conflict")
    duration = video.get("duration_s")
    require(type(duration) is int and 1 <= duration <= 15, "video.duration_s")
    parts = [string(data.get(k), k) for k in ("subject", "frame", "beat")]
    for section, keys in [
        ("narrative", "emotion first_read motivation reveal_hide focus_falloff"),
        ("camera", "aspect perspective focus full_frame_mm f_number distance_m eye_offset_cm pitch_deg roll_deg"),
        ("lighting", "key background key_kelvin azimuth_deg elevation_deg effect"),
    ]:
        obj = data.get(section, {})
        fields(obj, section, keys)
        for name, value in obj.items():
            if name != "aspect":
                if type(value) in (int, float) and math.isfinite(value):
                    parts.append(f"{name}={value}")
                else:
                    parts.append(string(value, section + "." + name))
    aspect = data.get("camera", {}).get("aspect")
    require(aspect in ("9:16", "16:9", "4:3", "3:4", "1:1"), "camera.aspect")
    if video.get("audio"):
        parts.append(string(video["audio"], "video.audio"))
    parts.append("依次表演以下动作。仅说引号内对白。画面保持干净，无字幕、数字或界面。")
    beats = video.get("timeline")
    require(isinstance(beats, list) and beats, "video.timeline")
    end = 0
    for i, beat in enumerate(beats):
        name = f"video.timeline[{i}]"
        fields(beat, name, "span_s acting line sound")
        span = beat.get("span_s")
        require(isinstance(span, list) and len(span) == 2 and
                all(type(t) in (float, int) and 0 <= t <= duration for t in span)
                and span[0] == end and span[1] > end, name + ".span_s")
        start, end = span
        line = beat.get("line")
        voice = "无对白。" if line is None else "说「" + string(line, name + ".line") + "」"
        sound = string(beat["sound"], name + ".sound") if "sound" in beat else ""
        parts.append(f"约{round(end-start, 4):g}秒，" + string(beat.get("acting"), name + ".acting") + voice + sound)
    require(end == duration, "video.timeline must cover duration")
    prompt = "\n".join(parts)
    require(len(prompt) <= 16000, "prompt exceeds 16000")
    return dict(route="grok", model=model, duration_seconds=duration, aspect_ratio=aspect, prompt=prompt)


def picture(root, ref):
    from PIL import Image
    root = Path(root).resolve(strict=True)
    rel = PureWindowsPath(string(ref, "first_frame"))
    require(not rel.anchor and ".." not in rel.parts and ":" not in ref, "first_frame path")
    path = (root / ref).resolve()
    require(path.is_relative_to(root) and path.is_file(), "first_frame missing or outside root")
    with Image.open(path) as im:
        w, h = im.size
        im.verify()
    return path, digest(path.read_bytes()), f"{w//math.gcd(w,h)}:{h//math.gcd(w,h)}"


def compile_yaml(path, *, root, project, model, first_frame=None, receipt=None, resolution="720p"):
    data, sha = load_shot(path)
    req = render(data, model)
    require(model in ("grok-imagine-video", "grok-imagine-video-1.5", "grok-imagine-video-1.5-lite"), "model")
    require(resolution in ("480p", "720p"), "resolution")
    declared = data["video"].get("first_frame")
    require(not declared or not first_frame or declared == first_frame, "video.first_frame conflict")
    frame = declared or first_frame
    identity = data.get("identity_ref")
    require(not identity or frame, "identity_ref requires explicit first_frame")
    req.update(project_id=string(project,"project_id"), resolution=resolution,
               mode="image_to_video" if frame else "text_to_video",
               references={"images": [], "videos": [], "audios": []})
    report = dict(shot_id=data["id"], revision=data.get("revision",sha), source_sha256=sha,
                  compiler_sha256=digest(Path(__file__).read_bytes()), request=req,
                  timeline=data["video"]["timeline"], ready=True,
                  mapping={"parameters":["camera.aspect","video.duration_s","video.target"],
                           "binding":["video.first_frame","identity_ref"],
                           "prompt":["subject","frame","beat","narrative","camera optics","lighting","video.audio","video.timeline"],
                           "local":["id","title","revision","style_id","video.status","video.review","schema_version"]})
    if frame:
        path, checksum, ratio = picture(root, frame)
        report.update(image_sha256=checksum, actual_ratio=ratio)
        if identity:
            original, original_sha, original_ratio = picture(root, identity)
            report.update(original_sha256=original_sha, original_ratio=original_ratio)
            if original_sha != checksum:
                from PIL import Image
                with Image.open(original) as before, Image.open(path) as after:
                    x, y = (before.width-after.width)//2, (before.height-after.height)//2
                    box = (x,y,x+after.width,y+after.height)
                    require(min(x,y)>=0 and before.crop(box).convert("RGBA").tobytes()==after.convert("RGBA").tobytes(),
                            "first_frame is not a verified centered crop")
                    report["crop_box"] = box
        if receipt:
            art = artifact_reuse.receipt(receipt)
            require(art["sha256"] == checksum and art["size"] == path.stat().st_size
                    and receipt.get("project_id", project) == project
                    and receipt.get("purpose", "first_frame") == "first_frame", "first_frame receipt mismatch")
            req["references"]["images"].append(dict(artifact_id=art["artifact_id"],purpose="first_frame"))
        if ratio != req["aspect_ratio"] or not receipt:
            report.update(ready=False, blocked="adapt first_frame or supply matching fixed Artifact receipt")
    else:
        require(receipt is None, "unexpected image receipt")
    report["preview_sha256"] = stamp(report)
    return report


def service_stamp(selected, quote, business, receipt):
    # A fresh estimate timestamp alone does not change the approved terms.
    charges = {k: v for k, v in receipt.items() if k != "estimated_at"}
    terms = {k: v for k, v in quote.items() if any(t in k for t in ("cost","price","billing","currency","quote","credit"))}
    return stamp({"capability":selected, "terms":terms, "output":quote.get("resolved_output"),
                  "input":quote.get("input_digest"), "business": business, "budget": charges})


def check_quote(request, quote, selected):
    out = quote.get("resolved_output") or {}
    ratio = out.get("aspect_ratio")
    require(ratio and ratio in selected.get("aspect_ratios", []) and
            (not request.get("aspect_ratio") or ratio == request["aspect_ratio"]), "Grok first-frame aspect ratio conflict")
    require(quote.get("can_submit") is True and not quote.get("error") and not quote.get("blocked_reason"), "Grok preflight blocked")
    for k in ("duration_seconds", "resolution", "mode"):
        if k in request and out.get(k) != request[k]:
            raise ValueError("Grok preflight conflict: "+k)
    for k, v in (("model_id","model"),("channel_id","route"),("project_id","project_id")):
        if k in quote:
            require(quote[k] == request[v], "Grok preflight conflict: "+k)
    for kind, items in request["references"].items():
        if items:
            require((quote.get("reference_mapping") or {}).get(kind) == items, "Grok preflight reference mismatch")

def cli(client):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("shot", type=Path)
    p.add_argument("--root", default=".gdrive")
    p.add_argument("--project", required=True)
    p.add_argument("--model", default="grok-imagine-video")
    p.add_argument("--resolution", default="720p")
    p.add_argument("--first-frame")
    p.add_argument("--receipt", type=Path)
    p.add_argument("--submit-preview", help="exact preview SHA256")
    p.add_argument("--attempt", help="authorized one-shot idempotency key")
    p.add_argument("--allow-one-charge", action="store_true")
    p.add_argument("--online", action="store_true", help="verify capabilities and quote without creation")
    import sys
    a = p.parse_args(sys.argv[2:])
    try:
        report = compile_yaml(a.shot, root=a.root, project=a.project, model=a.model, resolution=a.resolution,
                              first_frame=a.first_frame, receipt=json.loads(a.receipt.read_bytes()) if a.receipt else None)
        if a.online or a.submit_preview:
            require(report["ready"], "blocked preview")
            config = client.load_mcp_config()
            inventory = client.check_mcp_tools(config)
            _, _, selected = client.select_route(inventory["capabilities"], "grok", a.model)
            quote = client._call_inventory_tool(config, inventory, "video.preflight", report["request"])
            report["service_sha256"], receipt = client.grok_preview_terms(
                config, inventory, report["request"], quote, selected)
            report["preview_sha256"] = stamp(report)
            report["budget"] = receipt
        if a.submit_preview:
            require(report["ready"] and report["preview_sha256"] == a.submit_preview, "blocked or stale preview")
            require(a.allow_one_charge and a.attempt, "one authorized attempt required")
            r = report["request"]
            argv = ["generate","--project-id",a.project,"--route","grok","--model",a.model,
                    "--prompt",r["prompt"],"--idempotency-key",a.attempt,"--ratio",r["aspect_ratio"],
                    "--resolution",a.resolution,"--duration",str(r["duration_seconds"]),"--mode",r["mode"]]
            for image in r["references"]["images"]:
                argv.extend(["--image-ref", image["artifact_id"]+"=first_frame"])
            args = client.make_parser().parse_args(argv)
            args.grok_terms = report["service_sha256"]
            result = client.generate_mcp(config, args)
            report["submission"] = {k:result.get(k) for k in ("video_task_id","status","error")}
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, KeyError, OSError, client.ClientError) as exc:
        p.error(client.redact_message(str(exc)))
