"""Read-only reconciliation for multi-shot dance takes, using integer frame clocks."""
import hashlib
import re
from pathlib import Path

STAMP = re.compile(r"(?<![^\s。，])(\d+)\.(\d{3})(?= )")


def require(ok, where, issue):
    if not ok:
        raise ValueError(f"{where} · {issue}")


def timed(text, fps, lo, hi, where):
    """Parse only leading cue stamps, never focal lengths or prose such as '到12.625秒'."""
    stamps = list(STAMP.finditer(text))
    require(stamps and stamps[0].start() == 0, where, "缺条内秒点")
    result = []
    previous = -1
    for i, stamp in enumerate(stamps):
        ms = 1000 * int(stamp[1]) + int(stamp[2])
        f = (ms * fps + 500) // 1000
        end = stamps[i+1].start() if i+1 < len(stamps) else len(text)
        action = text[stamp.end():end].strip(" ，。")
        require(previous < ms and lo <= f < hi and action, where, f"{stamp[0]} 空项、错序或越界")
        result.append((f, action))
        previous = ms
    return result


def check_onset(cue, music, f, fps, where):
    # A spectral onset is evidence of an audio change, not a verified dance accent.
    require(cue["basis"].strip(), where, "缺音乐或延展依据")
    if "sample" not in cue:
        require(not {"absolute_ms", "delta_ms", "band", "flux"}.intersection(cue)
                and cue.get("status") != "verified", where, "无采样依据却标注测量结果")
        return 0
    require(cue.get("status", "candidate") in ("candidate", "unverified"), where, "起音不能标作已核重音")
    first, end = music["samples"]
    rate, sample = music["rate"], cue["sample"]
    require(type(sample) is int and first <= sample < end and
            abs(sample * 1000 - cue["absolute_ms"] * rate) * 2 <= rate, where, "原曲采样与毫秒不符")
    shift = cue.get("offset_frames", 0)
    require(type(shift) is int and (not shift or cue.get("reason", "").strip()), where, "偏移缺少设计依据")
    raw = (sample - first) * fps
    require((2 * raw + rate) // (2 * rate) + shift == f, where, "原曲起音与动作帧不符")
    delta = 1000 * (f * rate - raw) / (fps * rate)
    require(abs(delta - cue["delta_ms"]) <= .000501, where, "起音差值不符")
    return 1


def camera_ticks(text, fps):
    for match in re.finditer(r"(?<![\d.])(\d+)\.(\d{3})秒", text):
        yield ((1000 * int(match[1]) + int(match[2])) * fps + 500) // 1000


def check_take_shot(shot, start, lead, music, fps, state):
    sid, prompt = shot["shot_id"], shot["prompt"]
    a, b = shot["master_frames"]
    lo, hi = a-start+lead, b-start+lead
    require(shot["clip"]["frames"] == [lo, hi], sid, "取用段与正片不符")
    rows = timed(prompt["动作秒点"], fps, lo, hi, sid)
    lights = timed(prompt["光束与肤质"], fps, lo, hi, sid)
    lasers = timed(prompt["激光"], fps, lo, hi, sid) if "激光" in prompt else []
    for tick in camera_ticks(prompt["动态运镜"], fps):
        require(lo <= tick < hi, sid, f"运镜素材帧 {tick} 越界")
    tracks = {"lighting": lights, "laser": lasers}
    recorded = {}
    actions = []
    for key, label in (("camera", "动态运镜"), ("lighting", "光束与肤质"), ("laser", "激光")):
        require(shot["director"].get(key, prompt.get(label)) == prompt.get(label), sid, f"{label} 与导演稿不符")
    for beat in shot["director"]["beats"]:
        dance, camera = beat["dance"], beat["camera"]
        require(dance["formation"] + "。" + dance["support"] + "。" == prompt["人物与队形"]
                and camera["angle"] + "。" + camera["movement"] == prompt["动态运镜"],
                sid, "队形、承重或运镜与正文不符")
        require(dance["events"], sid, "缺动作事件")
        for event in dance["events"]:
            f, eid = event["master_frame"], event["event_id"]
            where = f"{sid} F{f} {eid}"
            u = lead + f - start
            require(eid and eid not in state["ids"], where, "事件号缺失或重复")
            state["ids"].add(eid)
            require(type(f) is int and beat["frames"][0] <= f-a < beat["frames"][1]
                    and event["shot_frame"] == f-a and event["clip_frame"] == u
                    and abs(event["clip_seconds"]-u/fps) <= .000501, where, "拍内或素材帧错位")
            require(event["song_frame"] == f + state["song"], where, "原曲帧错位")
            state["onsets"] += check_onset(event["music_cue"], music, f, fps, where)
            actions.append((u, event["action"].strip(" ，。")))
            if len(dance["events"]) == 1:
                require(event["action"] == beat["action"] == dance["accent"], where, "动作与本拍不符")
            if "camera_cue" in event:
                cue = event["camera_cue"]
                markers = list(camera_ticks(cue["action"], fps))
                require(cue["beat"] == beat["beat_id"] and type(cue["offset_frames"]) is int
                        and lo <= u + cue["offset_frames"] < hi and cue["action"] in prompt["动态运镜"]
                        and cue["action"].strip() and (not markers or markers[0] == u + cue["offset_frames"]),
                        where, "摄影提示错位")
            for key, track in tracks.items():
                field = "light_cue" if key == "lighting" else "laser_cue"
                if not track:
                    require(not beat.get(key) and field not in event, where, "缺少对应光轨")
                    continue
                value = next((v for t, v in reversed(track) if t <= u), state.get(key))
                if event is dance["events"][0]:
                    require(value == beat[key], where, f"{key} 与该拍光位不符")
                if field not in event:
                    continue
                cue = event[field]
                recorded.setdefault(key, [])
                changes = cue["changes"]
                require(cue["beat"] == beat["beat_id"] and type(cue["offset_frames"]) is int, where, field+" 拍号或偏移错误")
                for change in changes:
                    tick = change["clip_frame"]
                    require(type(change["offset_frames"]) is int and tick == u + change["offset_frames"]
                            and change["master_frame"] == tick - lead + start
                            and (tick, change["action"]) in track, where, field+" 时点或光路不符")
                    recorded[key].append((tick, change["action"]))
                expected = {(c["offset_frames"], c["action"]) for c in changes} or {(0, value)}
                require((cue["offset_frames"], cue["action"]) in expected, where, field+" 主变化或持光不符")
    for key, track in tracks.items():
        if track:
            state[key] = track[-1][1]
        if key in recorded:
            require(recorded[key] == track, sid, f"{key} 光路变化缺漏或错序")
    for i, (actual, expected) in enumerate(zip(actions, rows)):
        require(actual == expected, sid, f"第{i+1}处动作秒点与事件不符，素材帧 {expected[0]}")
    require(len(actions) == len(rows), sid, "动作事件数量不符")
    state["lights"] += len(lights)
    state["lasers"] += len(lasers)


def verify_takes(score, folder, fps, total):
    """Compare independent files, embedded take copies, five shot rows and beat events."""
    music = score["music_basis"]
    rate, (first, end) = music["rate"], music["samples"]
    song = score["storyboard"]["song_frames"][0]
    require(type(rate) is int and rate > 0 and 0 <= first < end and first * fps == song * rate
            and (end-first) * fps == total * rate and score["storyboard"]["fps"] == fps
            and score["storyboard"]["song_frames"] == [song, song+total]
            and re.fullmatch(r"[0-9a-fA-F]{64}", music["sha256"]), "music_basis", "版本、原曲零点、帧率或采样区间不符")
    state = dict(song=song, ids=set(), onsets=0, lights=0, lasers=0)
    stop, index, cuts = 0, 0, 0
    shots = score["shots"]
    parts = set()
    spec = score.get("requirements", {})
    takes = score["clip_plan"]["takes"]
    for n, take in enumerate(takes):
        part, name = take["part"], take["file"]
        start, last = take["master_frames"]
        lead, tail = take["take_frames"]
        require(part not in parts and start == stop < last <= total and lead >= fps
                and tail-lead == last-start and tail <= take["duration_seconds"]*fps, name, "素材取用区间无效")
        require(all(type(f) is int for f in (start, last, lead, tail)), name, "帧号须为整数")
        if "song_seconds" in take:
            require(take["song_seconds"] == [(song+start)/fps, (song+last)/fps], name, "原曲区间错位")
        opening = spec.get("opening_frames", fps)
        require(opening == fps and ("lead_frames" not in spec or spec["lead_frames"][n] == lead)
                and ("transition_frames" not in spec or spec["transition_frames"][n] + opening == lead),
                name, "首秒、过渡和正片起点不符")
        state.pop("lighting", None)
        state.pop("laser", None)
        parts.add(part)
        require(Path(name).name == name and name.endswith(".txt"), name, "只核同目录提示词")
        raw = (folder / name).read_bytes()
        text = raw.decode("utf-8")
        require(hashlib.sha256(raw).hexdigest() == take["prompt_sha256"]
                and text == take["prompt"], name, "文件与镜头稿版本不同")
        for key in ("first_frame_prompt", "transition"):
            if key in take:
                require(take[key] and take[key] in text.splitlines(), name, "首图或过渡与正文不同")
        labels = {"站位", "接拍", "人物与队形", "舞步", "动作秒点", "运镜", "动态运镜", "光影", "光束与肤质", "激光"}
        lines = [line for line in text.splitlines() if line.partition("　")[0] in labels]
        pos, count = 0, 0
        while stop < last:
            shot = shots[index]
            sid, clip = shot["shot_id"], shot["clip"]
            require(shot["master_frames"][0] == stop and shot["song_frames"] ==
                    [song + f for f in shot["master_frames"]], sid, "镜段与原曲帧不符")
            stop = shot["master_frames"][1]
            require(stop <= last and clip["part"] == part, sid, "镜段跨素材")
            if not shot["director"]["continues_previous"]:
                cuts += 1
                count += 1
            require(count and clip["shot_number"] == cuts, sid, "镜号或连拍标志不符")
            check_take_shot(shot, start, lead, music, fps, state)
            for key, alias in (("人物与队形", "接拍" if shot["director"]["continues_previous"] else "站位"),
                               ("动作秒点", "舞步"), ("动态运镜", "运镜"), ("光束与肤质", "光影"), ("激光", "激光")):
                if key == "激光" and key not in shot["prompt"]:
                    continue
                label, _, value = lines[pos].partition("　") if pos < len(lines) else ("", "", "")
                if label == "接拍":
                    size, _, value = value.partition("，")
                    require(size == shot["director"]["beats"][0]["camera"]["framing"], sid, "接拍景别不符")
                require(label in (key, alias) and value == shot["prompt"][key], sid, f"{key} 与交付正文不符")
                pos += 1
            index += 1
        require(pos == len(lines), name, "交付正文有额外镜段或光轨")
        require(count == take["shot_count"], name, "分镜计数不符")
        if "handoff_pose" in take:
            # Only an explicitly locked match pose is shared across these three locations.
            pose = take["handoff_pose"]
            require(isinstance(pose, str) and pose.strip() and n + 1 < len(takes)
                    and index < len(shots), name, "接姿为空或缺少下一条")
            require(pose in shots[index-1]["prompt"]["人物与队形"]
                    and pose in takes[n+1].get("transition", "")
                    and pose in shots[index]["prompt"]["人物与队形"], name,
                    "锁定接姿未同时出现在本条末镜、下一条过渡和起镜")
    require(stop == total and index == len(shots), "takes", "未覆盖正片")
    return dict(takes=len(parts), cuts=cuts, sections=index, events=len(state["ids"]), onsets=state["onsets"],
                lights=state["lights"], lasers=state["lasers"])


def verify_performance(score):
    """Opt-in full-ensemble review. Call after verify_takes has matched every timed line."""
    cast = set(score["cast"])
    roles = reactions = 0
    for shot in score["shots"]:
        for beat in shot["director"]["beats"]:
            label = f"{shot['shot_id']} {beat['beat_id']}"
            parts = beat.get("performance")
            require(isinstance(parts, dict) and parts and set(parts) == cast, label, "逐人表演与名单不符")
            events = {event["event_id"]: event for event in beat["dance"]["events"]}
            delivered = False
            for actor, part in parts.items():
                where = f"{label} {actor}"
                require(isinstance(part, dict) and isinstance(part.get("expression"), str)
                        and part["expression"].strip(), where, "缺表情或画外承接")
                roles += 1
                span = part.get("frames", beat["frames"])
                require(isinstance(span, list) and len(span) == 2 and all(type(f) is int for f in span)
                        and beat["frames"][0] <= span[0] < span[1] <= beat["frames"][1],
                        where, "超出表演帧段或无效区间")
                if "action" not in part and "cue" not in part:
                    continue
                require(actor in beat["dance"]["performers"], where, "主反应未列入本拍表演者")
                cue = part.get("cue")
                require(isinstance(cue, str) and cue in events, where, "表演触发不在本拍")
                event = events[cue]
                require(span[0] <= event["shot_frame"] < span[1],
                        where, "反应时点超出表演帧段")
                line = part.get("action")
                require(isinstance(line, str) and line.strip() and line in event["action"],
                        where, "表演口令未写入对应动作秒点")
                delivered = True
                reactions += 1
            require(delivered, label, "缺可见表演口令")
    return dict(role_notes=roles, reactions=reactions)
