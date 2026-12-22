"""Offline, single-shot text previews. No service calls or asset handling."""
import re
from pathlib import Path

import yaml

from dance_score import FOLLOW, STAMP, check_transition, fingerprint, frame, require, walk

KLING = ("higgsfield", "kling_4_5_preview", "image_to_video")
H3 = ("h3-singularity", "minimax-h3-ref2va", "reference_to_video")
FPS = 24


def budget(route, frames, seconds):
    require(route in (KLING, H3), "route", "未核能力")
    require(type(seconds) is int and 1 <= seconds <= 3 and type(frames) is int and frames > 0,
            "准备", "过渡须为一至三整秒且取用非空")
    start = FPS * (1 + seconds)
    stop = start + frames
    duration = max(3 if route == KLING else 4, (stop + FPS - 1)//FPS)
    n = duration * FPS
    if route == H3:
        n += (5-n) % 17
    return duration, start, stop, n


def fits(route, duration, chars):
    return ((3 <= duration <= 45 and chars <= 10000) if route == KLING else
            (route == H3 and 4 <= duration <= 14))


def split_phrases(route, boundaries, measure):
    """Rehearsal only. measure(a,b) includes each new lead, full text and markers."""
    choices = {boundaries[-1]: []}
    for i in range(len(boundaries)-2, -1, -1):
        a = boundaries[i]
        for b in reversed(boundaries[i+1:]):
            if b not in choices:
                continue
            seconds, chars = measure(a, b)
            duration, start, stop, n = budget(route, b-a, seconds)
            if fits(route, duration, chars):
                choices[a] = [(a, b, start, stop, n)] + choices[b]
                break
    require(boundaries[0] in choices, route[1], "无安全句界可分，保留全文退导演")
    return choices[boundaries[0]]


def check_image(image, cast, canvas):
    if image is None:
        return ["missing_group_image"]
    if (not image.get("artifact_id") or not image.get("revision") or not image.get("sha256") or
            image.get("approval") != [image["artifact_id"], image["revision"], image["sha256"], "first_frame"]):
        return ["unreviewed_image"]
    if (image.get("purpose") != "first_frame" or image.get("size") != canvas or
            image.get("cast") != list(cast) or not all(image.get(k) is True for k in
            ("front", "unobscured", "headroom", "shoes_visible", "footroom"))):
        return ["invalid_group_image"]
    if canvas == [1920, 1080] and not 0 < image.get("bytes", 0) <= 10*1024*1024:
        return ["image_size"]
    return []


def input_issues(route, cast, images, audio, videos, duration, chars, needs_audio):
    """Offline capability checks. Inputs are reviewed metadata, never media or credentials."""
    require(route in (KLING, H3), "route", "未核能力")
    canvas = [1920,1080] if route == KLING else [1344,768]
    issues = check_image(images[0] if images else None, cast, canvas)
    if len(images) > 1:
        issues.append("unexpected_reference")
    if type(duration) is not int or not fits(route, duration, chars):
        issues.append("over_limit")
    if route == KLING:
        if audio or needs_audio:
            issues.append("audio_input_unavailable")
        if videos:
            issues.append("video_input_unavailable")
        issues.append("unknown_output_timestamps")
    else:
        if not audio:
            issues.append("missing_timeline_wav")
        if videos:
            issues.append("timeline_with_video")
        if audio and type(duration) is int:
            try:
                frames = duration*FPS
                check_audio(audio, frames+(5-frames)%17, videos)
            except (KeyError, ValueError, TypeError):
                issues.append("invalid_timeline")
        issues.append("experimental_guidance")
    return issues


def check_hold(observations, cast):
    """For externally supplied frame notes only. Missing notes never prove a hold."""
    require(len(observations) == FPS, "首秒", "缺观察帧")
    for i, item in enumerate(observations):
        require(item["frame"] == i and item["front_full_clear"] == list(cast) and
                all(item[k] is True for k in ("still", "locked_camera", "locked_light")),
                f"首秒 U{i}", "全员正脸全身或静止机光不合格")


def check_audio(wav, frames, videos):
    require(not videos and len(wav) == 1, "timeline", "仅允许一条音频且不能混入视频")
    audio = wav[0]
    require(audio["codec"] == "PCM WAV" and audio["sample_rate"] == 48000 and
            audio["samples_per_channel"] == frames*2000, "timeline", "音频格式或长度不符")


def remap(text, a, b, take):
    def replace(match):
        f = frame(int(match[1])*1000 + int(match[2]), FPS)
        require(a <= f < b, match[0], "秒点越镜")
        return f"{(take + f-a)/FPS:.3f}"
    return STAMP.sub(replace, text)


def lead_windows(shot, start, stop):
    windows = {}
    for key, end in (("incoming", start), ("outgoing", stop)):
        if key in shot:
            link = shot[key]
            first, cut = link["start"], link["cut"]
            begin = end - (cut-first)
            require((FPS if key == "incoming" else start) <= begin <= end, shot["shot_id"], "起势越界")
            windows[key] = dict(master_frames=[first, cut], unit_frames=[begin, end], action=link["action"])
    return windows


def transition_lines(intro, start):
    stages = intro.get("stages") or [intro["blocking"]]
    first = FPS
    lines = []
    for i, stage in enumerate(stages):
        end = start - (len(stages)-i-1)*FPS
        require(end > first, "过渡", "分段时长不足")
        lines.append(f"U{first}–{end-1} {stage}")
        first = end
    return lines + ["过渡机光　" + intro["approach"]]


def lead_line(key, window):
    first, end = window["unit_frames"]
    label = "入镜复现" if key == "incoming" else "切前接势"
    timing = f"U{first}–{end-1}" if first < end else f"保持至U{end-1}，不提前起势"
    return f"{label} {timing}　{window['action']}"


def prompt_text(score, shot, start, stop, n):
    a, b = shot["master_frames"]
    intro, op = shot["transition"], shot["opening"]
    windows = lead_windows(shot, start, stop)

    def local_frame(f):
        require(f is not None, shot["shot_id"], "待核相位不能派生排练稿")
        return f"U{start+f-a}" if f < b else "续下镜"

    lines = [score["performance_rules"],
             "下列 U 为素材设计帧，按每秒24帧排演。秒点从素材零点算，数字不入画。全程单镜。",
             f"U0–23 同一群像，{'、'.join(score['cast'])} 全员正脸无遮挡、全身入画，头顶鞋底留边，静止满一秒，机位和光线固定。",
             *transition_lines(intro, start)]
    if "incoming" in windows:
        lines.append(lead_line("incoming", windows["incoming"]))
    lines.extend([f"U{start} 起幅 {op['pose']}。全镜取景要求　{op['visible']}",
                  f"正片 U{start}–{stop-1} {shot['title']}"])
    for key, value in shot["prompt"].items():
        lines.append(key + "　" + (remap(value, a, b, start) if key in ("动作秒点", "光束与肤质", "激光") else value))
    lines.append("起、到、收及眼／头肩／手／脚／发／衣依次标素材帧。已稳的部位维持支点。")
    for prior, _, e in walk(score):
        music = e["music_cue"]
        if music["status"] == "verified":
            motion = next(m for m in e["motions"] if m["motion_id"] == music["motion_id"])
            phase = music["phase"]
            label = {"start": "起势", "hit": "命中", "settle": "收势"}[phase]
            at = motion["phases"][phase]
            if a <= at < b:
                names = "、".join(motion["performers"])
                lines.append(f"{local_frame(at)} 音乐　{names}{label}，{music['reason']}。")
        if prior["master_frames"][0] >= a:
            continue
        for m in e["motions"]:
            for names, move in versions(m):
                late = [label+"U"+str(start+move["follow"][k]-a) for label, k in zip(PARTS, FOLLOW)
                        if a <= move["follow"][k] < b]
                if late:
                    lines.append(f"前势余动　{names} " + "、".join(late))
    for beat in shot["director"]["beats"]:
        for e in beat["dance"]["events"]:
            u = start + e["shot_frame"]
            if e.get("ensemble_note"):
                lines.append(f"U{u} 合拍提示　{e['ensemble_note']}。")
            for m in e["motions"]:
                for names, move in versions(m):
                    pose = "" if move["pose"] in (move["brake"], move["path"]) else move["pose"]+"。"
                    phases = "／".join(local_frame(move["phases"][k]) for k in ("start", "hit", "settle"))
                    follow = "／".join(local_frame(move["follow"][k]) for k in FOLLOW)
                    if move["follow"].get("intent"):
                        follow += "，" + move["follow"]["intent"]
                    lines.append(f"U{u} {names} {move['side']}，{move['path']}，"
                                 f"{move['support']['in']}转{move['support']['out']}，{move['drive']}，"
                                 f"{move['brake']}。{pose}{move['exit']}。起到收 {phases}。"
                                 f"跟随 {follow}。")
            if e["remaining"]:
                lines.append(f"U{u} 续前势　" + "、".join(p+foot for p, foot in e["carry_support"].items()))
            camera = e["camera_cue"]
            lines.append(f"U{u+camera['offset_frames']} 摄影　{camera['action']}")
            for change in e["light_cue"].get("changes", []):
                lines.append(f"U{u+change['offset_frames']} 光影　{change['action']}")
    if "outgoing" in windows:
        lines.append(lead_line("outgoing", windows["outgoing"]))
    for f, instruction in score.get("bridges", {}).items():
        if windows.get("incoming", {}).get("master_frames", [a])[0] <= f < b:
            lines.append(f"U{start+f-a} {instruction}")
    if n > stop:
        lines.append(f"U{stop} 起延持末姿，允许发梢衣料自然回落，不提前做下一镜。")
    def local(match):
        f = int(match[1])
        return "U"+str(start+f-a) if a <= f < b else "正片F"+str(f)
    return re.sub(r"F(\d+)", local, "\n".join(lines))


PARTS = ("眼", "头肩", "手", "脚", "发", "衣")


def versions(motion):
    """Emit common movement only for people without their own directions."""
    overrides = motion.get("overrides", {})
    common = [p for p in motion["performers"] if p not in overrides]
    if common:
        yield "、".join(common), motion
    for person, change in overrides.items():
        yield person, {**motion, **change}



def preview(score, shot, route):
    sid = shot["shot_id"]
    require(sid.startswith("J") and sid[1:].isdecimal(), sid, "预览需要数字镜号 Jnn")
    require(score["storyboard"]["fps"] == FPS, sid, "异帧率须另核时间戳，不能按24帧套用")
    a, b = shot["master_frames"]
    check_transition(shot["transition"], sid, score["requirements"]["timing"].get(sid, 1))
    duration, start, stop, n = budget(route, b-a, shot["transition"]["seconds"])
    prompt = prompt_text(score, shot, start, stop, n)
    require(fits(route, duration, len(prompt)), sid, "含准备超限，按安全句界重排，禁止截字")
    kling = route == KLING
    canvas = [1920, 1080] if kling else [1344, 768]
    blockers = input_issues(route, score["cast"], [], [], [], duration, len(prompt), True)
    refs = {"images": [{"artifact_id": None, "purpose": "first_frame"}]}
    events = [start+e["shot_frame"] for beat in shot["director"]["beats"] for e in beat["dance"]["events"]]
    plan = dict(edit_fps=FPS, canvas=canvas, hold_frames=[0,FPS], transition_frames=[FPS,start],
                take_frames=[start, stop], event_frames=events, blockers=blockers,
                leads=lead_windows(shot, start, stop),
                protected=[g for g in score["protected"] if g["start"] < b and g["end"] > a],
                cut=shot["opening"]["cut"], risk=shot["opening"]["risk"])
    if any(g["start"] < a or g["end"] > b for g in plan["protected"]):
        blockers.append("protected_join_requires_continuity_review")
    data = dict(schema_version="dance-target/1", unit_id="U"+sid[1:], shot_id=sid,
                source=score["project"]["draft"], shot_sha256=fingerprint(shot),
                master_frames=[a,b], route=route[0], model=route[1], mode=route[2],
                duration_seconds=duration, aspect_ratio="16:9", references=refs, prompt=prompt,
                edit_plan=plan, request_preview=None)
    if kling:
        data.update(resolution="1080p")
        plan.update(nominal_tail=[stop,n], audio="仅据排练时点，外部音频不可输入，帧率待解码核实")
    else:
        data.update(quality_profile="du-0", image_guidance="first_frame", audio_guidance="timeline")
        refs.update(audios=[dict(artifact_id=None, purpose="timeline")], videos=[])
        plan.update(tail_frames=[stop,n], audio=dict(codec="PCM WAV", sample_rate=48000,
                    samples_per_channel=n*2000, silence_in=[0,start*2000], original_speed=[start*2000,stop*2000],
                    master_samples=[a*2000,b*2000], silence_out=[stop*2000,n*2000]))
    plan["mapping"] = dict(direct="单镜身份、构图与原文", converted="动作光影秒点、准备与裁尾",
                           review_only="承重、首姿、接点及实际回片",
                           unsupported="外部音视频、另绑起幅" if kling else "时间轴混用视频、另绑起幅")
    return data


class PreviewDumper(yaml.SafeDumper):
    """Keep the four prompt lines readable in a text editor."""


PreviewDumper.add_representer(str, lambda d, v: d.represent_scalar(
    "tag:yaml.org,2002:str", v, style="|" if "\n" in v else None))


def derive(score, path, verify=False):
    path = Path(path)
    expected = {}
    source_hash = fingerprint(score)
    for route in (KLING, H3):
        for shot in score["shots"]:
            data = preview(score, shot, route)
            data["source_sha256"] = source_hash
            target = path.joinpath(*route, data["unit_id"], "shot.yaml")
            require(target not in expected and target.resolve().is_relative_to(path.resolve()),
                    shot["shot_id"], "单元路径冲突")
            expected[target] = data
    if verify:
        require(set(path.rglob("shot.yaml")) == set(expected), "targets", "渠道缺稿或残留旧稿")
    else:
        path.mkdir(parents=True, exist_ok=False)
    for target, data in expected.items():
        content = yaml.dump(data, Dumper=PreviewDumper, sort_keys=False, allow_unicode=True, width=9999)
        if verify:
            require(target.read_text(encoding="utf8") == content, str(target), "内容不符，重核母稿、图版与模式")
        else:
            target.parent.mkdir(parents=True)
            target.write_text(content, encoding="utf8")
    return len(expected)
