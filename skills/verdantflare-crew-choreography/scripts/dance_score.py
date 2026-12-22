"""Local, source-bound dance/2 score reader and audit. No media access."""
import argparse
import hashlib
import json
import re
from pathlib import Path

import yaml

from check_shot import UniqueKeys, validate as validate_legacy

STAMP = re.compile(r"(?<![\d.])(\d+)\.(\d{3})(?!\d)")
TEXT = ("side", "path", "drive", "brake", "pose", "exit")
FOLLOW = ("eyes", "head_shoulders", "hands", "feet", "hair", "cloth")


def require(condition, context, reason):
    if not condition:
        raise ValueError(f"{context} · {reason}")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def fingerprint(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def load(path):
    data = yaml.load(Path(path).read_text(encoding="utf8"), Loader=UniqueKeys)
    require(isinstance(data, dict) and data.get("schema_version", "legacy") in ("legacy", "dance/2"),
            "schema_version", "未知版本，禁止降级")
    return data


def frame(ms, fps):
    require(type(ms) is int and ms >= 0 and type(fps) is int and fps > 0, "时基", "毫秒与帧率错误")
    return (ms * fps + 500) // 1000


def source_rows(old):
    """Take timestamps only from the fixed source's action column, in reading order."""
    fps = old["storyboard"]["fps"]
    previous = -1
    for shot in old["shots"]:
        sid = shot["shot_id"]
        text = shot["prompt"]["动作秒点"]
        stamps = list(STAMP.finditer(text))
        require(stamps, sid, "基准动作原文没有三位小数秒点")
        for i, stamp in enumerate(stamps):
            ms = 1000 * int(stamp[1]) + int(stamp[2])
            f = frame(ms, fps)
            stop = stamps[i + 1].start() if i + 1 < len(stamps) else len(text)
            label = f"{old['project']['draft']}/{sid}/{i+1:02d}"
            require(ms >= previous and shot["master_frames"][0] <= f < shot["master_frames"][1],
                    label, "原始毫秒错序或跨界")
            previous = ms
            yield dict(source_key=label, source_ms=ms, master_frame=f,
                       shot_frame=f-shot["master_frames"][0], original=text[stamp.end():stop].strip())


def walk(score):
    for shot in score["shots"]:
        for beat in shot["director"]["beats"]:
            for event in beat["dance"]["events"]:
                yield shot, beat, event


def expanded(event):
    """Yield effective instructions, never mutate the shared score."""
    for m in event["motions"]:
        for person in m["performers"]:
            yield person, {**m, **m.get("overrides", {}).get(person, {})}


def check_motion(m, person, ctx, f, total):
    for key in TEXT:
        require(isinstance(m.get(key), str) and m[key].strip(), ctx, f"{person} 缺少 {key}")
    for key in ("in", "out"):
        foot = m["support"][key]
        require(isinstance(foot, str) and foot.strip(), ctx, f"{person} 缺进出承重")
        require(not ("腾空" in foot and "承重" in foot), ctx, "腾空与承重冲突")
    phase = m["phases"]
    start, hit, end = [phase[k] for k in ("start", "hit", "settle")]
    known = [t for t in (start, hit, end) if t is not None]
    require((len(known) == 3 or phase.get("reason")) and all(type(t) is int and 0 <= t < total for t in known) and known == sorted(known),
            ctx, f"{person} 起势到位收势越界或错序")
    require(m.get("phase") in ("start", "hit", "settle") and phase[m["phase"]] == f,
            ctx, f"{person} 命中帧与原始相位不符")
    for part in FOLLOW:
        t = m["follow"].get(part)
        require(type(t) is int and 0 <= t < total,
                ctx, f"{person} {part} 跟随帧缺失或越界")


def check_music(event, music, ctx):
    cue = event["music_cue"]
    if cue["status"] == "unverified":
        require(not cue.get("accent_id") and cue.get("offset_frames") is None, ctx, "未核重音混入实测值")
        return False
    require(cue["status"] == "verified" and music.get("revision") and music.get("evidence")
            and type(music.get("zero_ms")) is int, ctx, "音乐依据缺失")
    accent = music["accents"].get(cue["accent_id"])
    require(accent and accent.get("evidence") and cue.get("reason") and type(cue["offset_frames"]) is int,
            ctx, "缺少原曲位置或事先偏移依据")
    motion = next((m for m in event["motions"] if m["motion_id"] == cue["motion_id"]), None)
    phase = cue["phase"]
    require(motion and phase in ("start", "hit", "settle")
            and type(motion["phases"].get(phase)) is int, ctx, "重音未绑定已知动作相位")
    base = frame(accent["ms"] - music["zero_ms"], music["fps"])
    residual = motion["phases"][cue["phase"]] - base - cue["offset_frames"]
    require(abs(residual) <= 1, ctx, f"音乐落点超差 {residual} 帧")
    return True


def light_changes(cue, f, start, stop, fps, ctx):
    """Each change has its own clock. The cue offset identifies the principal change."""
    changes = cue.get("changes", [])
    times = []
    rows = []
    for change in changes:
        ms, offset = change["source_ms"], change["offset_frames"]
        lf = frame(ms, fps)
        require(type(offset) is int and type(change["master_frame"]) is int and
                lf == change["master_frame"] == f + offset and start <= lf < stop
                and change["action"].strip(), ctx, "光影时点偏移或动作缺失")
        times.append(ms)
        rows.append((ms, change["action"]))
    require(times == sorted(times) and (not changes or any(
        item["offset_frames"] == cue["offset_frames"] for item in changes
    )), ctx, "光影次序或主变化偏移错误")
    return rows


def check_groups(groups, events, cast):
    ids = set()
    for g in groups:
        key, anchor = g["group_id"], g["anchor_frame"]
        require(key not in ids and type(anchor) is int, key, "重复组或偏移锚点错误")
        ids.add(key)
        offsets = g["offset_frames"]
        require(set(offsets) == cast and set(g["members"]) == cast, key, "错拍缺人")
        require(all(type(v) is int for v in offsets.values()), key, "偏移须为整数帧")
        expected = [sorted(p for p in cast if offsets[p] == v) for v in sorted(set(offsets.values()))]
        require([sorted(part) for part in g["order"]] == expected, key, "错拍组次错误")
        rejoin = g["rejoin_frame"]
        require(type(rejoin) is int and rejoin >= anchor + max(offsets.values()), key, "回齐时刻无效")
        for p in cast:
            e = events[g["members"][p]]
            require(p in [a for a, _ in expanded(e)] and e["master_frame"] == anchor + offsets[p],
                    key, f"{p} 错拍落点不符")
        joint = events[g["rejoin_event"]]
        require(joint["master_frame"] == rejoin and set(joint["unison"]) == cast
                and all(v == rejoin for v in joint["unison"].values()), key, "未回齐")


def check_transition(intro, sid, minimum=1):
    stages = intro.get("stages", [])
    seconds = intro["seconds"]
    require(isinstance(stages, list) and type(seconds) is int and
            max(minimum, intro.get("min_seconds", 1), len(stages)) <= seconds <= 3,
            sid, "过渡时长不足或超过三秒")
    require((not stages or "".join(stages) == intro["blocking"]) and all(x.strip() for x in stages) and
            not any(re.search(r"U\d+", x) for x in [intro["blocking"], intro["approach"], *stages]),
            sid, "过渡必须由时长派生素材帧")


def advance(event, cast, feet, refs, follows, ctx, total):
    actors = set()
    for person, m in expanded(event):
        require(person not in actors, ctx, f"{person} 重复执行")
        actors.add(person)
        check_motion(m, person, ctx, event["master_frame"], total)
        require(person not in feet or feet[person] == m["support"]["in"], ctx, f"{person} 进入承重与前势不符")
        require(m["next"] == event["next"], ctx, f"{person} 动作出口指向错误")
        follow = m["follow"]
        require((follow.get("intent") or event.get("ensemble_note", "")).strip()
                and follow.get("basis", "").strip(), ctx, f"{person} 跟随依据缺失")
        for part in FOLLOW:
            value = follow[part]
            require(value >= follows.get((person, part), 0), ctx, f"{person} {part} 跟随缺帧或倒序")
            follows[person, part] = value
        feet[person], refs[person] = m["support"]["out"], m["motion_id"]
    resting = cast - actors
    require(set(event["remaining"]) == set(event["carry_from"]) == set(event["carry_support"]) == resting, ctx, "其余舞者或承重缺失")
    for person in resting:
        require(person in refs and event["carry_from"][person] == refs[person] and event["remaining"][person].strip()
                and event["carry_support"][person] == feet[person], ctx, f"{person} 延续动作或承重错误")
    return actors


def check_join(link, before, after, left, right, feet, refs, fps):
    sid = after["shot_id"]
    start, cut = link["start"], link["cut"]
    require(link["from"] == left["event_id"] and link["to"] == right["event_id"] and
            right["continues"] == left["motions"][0]["motion_id"], sid, "跨镜承接引用错误")
    require(link["support"] == feet and link["from_motions"] == refs, sid, "逐人承重或来源动作缺失")
    require(type(start) is int and left["master_frame"] <= start <= cut == right["master_frame"] ==
            before["master_frames"][1] == after["master_frames"][0] and
            cut-start <= fps*after["transition"]["seconds"] and
            all(m["phases"]["start"] == start for m in right["motions"]), sid, "跨镜起势或剪点错位")
    for side, key, shot in (("lead_in", "incoming", after), ("lead_out", "outgoing", before)):
        require(link[side].strip() and shot.get(key) == dict(start=start, cut=cut, action=link[side]),
                sid, f"{key} 与接点不符")


def check_requirements(score, events):
    """Compare authored constraints with the effective score, including individual overrides."""
    rules = score["requirements"]
    shots = {shot["shot_id"]: shot for shot in score["shots"]}
    by_frame = {}
    for e in events.values():
        by_frame.setdefault(e["master_frame"], []).append(e)

    def at(f):
        require(len(by_frame.get(f, [])) == 1, f"F{f}", "关键帧缺失或不能唯一定位")
        return by_frame[f][0]

    require([e["master_frame"] for e in events.values() if "unison" in e] == rules["unison"],
            "unison", "齐舞漏项或多项")
    require([g["group_id"] for g in score["groups"]] == rules["groups"], "groups", "错拍组缺失或错序")
    require(sorted(score["bridges"]) == rules["bridges"], "bridges", "过渡脚步漏帧")
    spans = [[g["type"], events[g["from"]]["master_frame"], events[g["to"]]["master_frame"]]
             for g in score["protected"]]
    require(spans == rules["protected"], "protected", "保护动作缺失或错位")
    touches = {events[g["touch"]]["master_frame"]: g["hands"] for g in score["protected"] if g["type"] == "contact"}
    require(touches == rules["contacts"], "contact", "触掌人或左右掌错误")
    for f, hands in touches.items():
        for p, m in expanded(at(f)):
            require((m["side"] == hands[p] and "触" in m["path"]) if p in hands else
                    not re.search("触掌|轻触|对掌|掌根先离|掌跟先离", "".join(m[k] for k in TEXT)),
                    f"F{f}", f"{p} 触掌分工错误")
    for f, expected in rules["actions"].items():
        motions = dict(expanded(at(f)))
        for p, token in expected.items():
            require(p in motions and token in "".join(motions[p][k] for k in TEXT), f"F{f}", f"{p} 路线错配")
    for f, (part, target, people) in rules["joint_parts"].items():
        motions = dict(expanded(at(f)))
        require(people and all(p in motions and motions[p]["follow"][part] == target for p in people),
                f"F{f}", f"{part} 未在 F{target} 回齐")
    for f, expected in rules["support"].items():
        motions = dict(expanded(at(f)))
        for p, foot in expected.items():
            require(p in motions and motions[p]["support"]["out"] == foot, f"F{f}", f"{p} 出口脚错位")
    for f, token in rules["cues"].items():
        cue = at(f)["camera_cue"]
        require(cue["offset_frames"] == 0 and token in cue["action"], f"F{f}", "摄影指令错位")
    for f, token in rules["footwork"].items():
        require(token in score["bridges"][f], f"F{f}", "过渡脚步错误")
    require(set(rules["timing"]) <= shots.keys(), "timing", "过渡镜号不存在")
    for sid, tokens in rules["openings"].items():
        require(all(x in shots[sid]["opening"]["pose"] for x in tokens), sid, "首姿错位")


def audit(score, original):
    old = load(original)
    require(old.get("schema_version", "legacy") == "legacy", "source", "请使用初稿作为独立基准")
    fps, total = old["storyboard"]["fps"], old["storyboard"]["master_frames"][1]
    validate_legacy(old, fps, total)
    require(score.get("schema_version") == "dance/2", "schema_version", "请提供 dance/2 新稿")
    require(score["source"]["sha256"] == digest(original) and
            score["source"]["draft"] == old["project"]["draft"], "source", "基准修订或摘要错误")
    require(score["source"]["path"] and score["project"]["draft"] != old["project"]["draft"]
            and score["project"]["id"] == old["project"]["id"], "source", "新修订或来源路径无效")
    for k in ("storyboard", "cast", "shot_group", "scene", "episode", "clip_plan"):
        require(old[k] == score[k], k, "基础时钟、镜序、人物或场景漂移")
    beats, _ = validate_legacy(score, fps, total)
    cast = set(score["cast"])
    music = score["music_basis"]
    require(music["fps"] == fps and music["rate"] == 1, "music_basis", "音乐时间基或原速不符")
    rows = list(source_rows(old))
    by_id, motion_ids, pending, index = {}, set(), [], 0
    feet, refs, follows = {}, {}, {}
    previous = None
    shots = score["shots"]
    require(len(shots) == len(old["shots"]) == len(score["connections"])+1, "connections", "缺镜或跨镜承接")
    require("incoming" not in shots[0] and "outgoing" not in shots[-1], "connections", "首尾多余承接")
    require("requirements" in score, "requirements", "缺少本版验收约束，请先对照初稿补录")
    for i, (shot, fixed) in enumerate(zip(shots, old["shots"])):
        sid = shot["shot_id"]
        start, stop = shot["master_frames"]
        require(shot["director"]["continuous_shot"] is True and shot["master_frames"] == fixed["master_frames"] and shot["title"] == fixed["title"],
                sid, "镜界或四行原文改变，请核对差异")
        require(("激光" in fixed["prompt"]) == ("激光" in shot["prompt"]), sid, "激光行增删")
        for col in fixed["prompt"]:
            require(shot["prompt"][col] == fixed["prompt"][col], sid, col+" 原文改变")
        require(all(shot["opening"][k].strip() for k in ("visible", "risk", "offscreen")) and
                all(shot["transition"][k].strip() for k in ("blocking", "approach")), sid, "缺入位或画外路线")
        require(shot["opening"]["frame"] == start and shot["opening"]["pose"].strip()
                and shot["opening"]["cut"].strip(), sid, "起幅或接点缺失")
        require(len(shot["director"]["beats"]) == len(fixed["director"]["beats"]), sid, "节拍被合并")
        check_transition(shot["transition"], sid, score["requirements"]["timing"].get(sid, 1))
        observed_lights = []
        for beat, ref in zip(shot["director"]["beats"], fixed["director"]["beats"]):
            for key in ("beat_id", "frames", "time", "action", "camera", "lighting"):
                require(beat[key] == ref[key], sid, f"拍内原稿 {key} 改变")
            dance = beat["dance"]
            for key in ("formation", "support", "accent", "handoff"):
                require(dance[key] == ref["dance"][key], sid, key+" 原文漂移")
            people = set()
            require(dance["events"], beat["beat_id"], "空拍")
            for e in dance["events"]:
                f, eid = e["master_frame"], e["event_id"]
                ctx = f"{sid} F{f} {eid}"
                require(isinstance(eid, str) and eid.strip() and eid not in by_id, ctx, "重复事件")
                by_id[eid] = e
                require(type(f) is int and beat["frames"][0] <= f-start < beat["frames"][1],
                        ctx, "事件不属于该拍")
                require(index < len(rows), ctx, "多余的原始时点")
                for k, v in rows[index].items():
                    require(type(e.get(k)) is type(v) and e[k] == v, ctx, f"{k} 漏项、重复或错序，预期 F{rows[index]['master_frame']} {v}")
                index += 1
                for cue in ("camera_cue", "light_cue"):
                    c = e[cue]
                    require(c["beat"] == beat["beat_id"] and type(c["offset_frames"]) is int and
                            start <= f+c["offset_frames"] < stop and c["action"].strip(), ctx, cue+" 无效")
                observed_lights.extend(light_changes(e["light_cue"], f, start, stop, fps, ctx))
                if not check_music(e, music, ctx):
                    pending.append(eid)
                require(e["motions"], ctx, "缺动作")
                for m in e["motions"]:
                    require(isinstance(m["motion_id"], str) and m["motion_id"].strip() and m["motion_id"] not in motion_ids, ctx, "动作标识重复")
                    motion_ids.add(m["motion_id"])
                    p = m["performers"]
                    require(isinstance(p, list) and p and len(set(p)) == len(p) and set(p) <= cast, ctx, "执行人无效")
                    for actor, override in m.get("overrides", {}).items():
                        require(actor in p and set(override) <= set(TEXT) | {"support", "follow"},
                                ctx, f"{actor} 个人覆盖越权")
                actors = advance(e, cast, feet, refs, follows, ctx, total)
                people |= actors
                if "unison" in e:
                    require(all(m["phases"]["hit"] == f for m in e["motions"]) and
                            actors == cast and set(e["unison"]) == cast and
                            all(type(t) is int and t == f for t in e["unison"].values()), ctx, "齐舞落点帧差非零")
                if previous:
                    require(previous["next"] == eid and e["prev"] == previous["event_id"], ctx, "前后动作引用断裂")
                else:
                    require(e["prev"] is None, ctx, "首动作引用错误")
                previous = e
            require(set(dance["performers"]) == people, beat["beat_id"], "旧主角列表漏掉执行人")
        if shot is not shots[-1]:
            after = shots[i+1]
            right = after["director"]["beats"][0]["dance"]["events"][0]
            check_join(score["connections"][i], shot, after, previous, right, feet, refs, fps)
        if "激光" in shot["prompt"]:
            laser = [int(m[1])*1000 + int(m[2]) for m in STAMP.finditer(shot["prompt"]["激光"])]
            require(laser and laser == sorted(laser) and all(start <= frame(t, fps) < stop for t in laser),
                    sid, "激光秒点缺失、越界或错序")
        lighting = fixed["prompt"]["光束与肤质"]
        stamps = list(STAMP.finditer(lighting))
        expected_lights = [(1000*int(m[1])+int(m[2]),
                            lighting[m.end():stamps[j+1].start() if j+1<len(stamps) else len(lighting)].strip())
                           for j,m in enumerate(stamps)]
        require(observed_lights == expected_lights, sid, "光影变化漏项或错序")
    require(index == len(rows) and previous and previous["next"] is None, "source", "尾部事件漏项或出口错误")
    check_groups(score["groups"], by_id, cast)
    require(all(type(f) is int and 0 <= f < total and msg.strip()
                for f, msg in score.get("bridges", {}).items()), "bridges", "过渡脚步越界")
    check_requirements(score, by_id)
    for span in score["protected"]:
        require(not any(span["start"] < cut < span["end"] for cut in score.get("new_cuts", [])),
                span["from"], "保护段内新增切点")
        left, right = by_id[span["from"]], by_id[span["to"]]
        require(0 <= span["start"] <= left["master_frame"] < right["master_frame"] < span["end"] <= total,
                span["from"], "保护段被截断")
        if span["type"] in ("flight", "contact"):
            require(left["source_key"].split("/")[-2] == right["source_key"].split("/")[-2],
                    span["from"], "腾空或接触跨切")
        if span["type"] == "flight":
            require(set(span["performers"]) == set(dict(expanded(left))) == set(dict(expanded(right))),
                    span["from"], "腾落人员不齐")
            for person in span["performers"]:
                a, b = dict(expanded(left))[person], dict(expanded(right))[person]
                require(a["support"]["out"] == b["support"]["in"] == "腾空", span["from"], "腾落状态冲突")
        if span["type"] == "contact":
            touch = by_id[span["touch"]]
            require(left["master_frame"] < touch["master_frame"] < right["master_frame"] and
                    len(span["hands"]) == 2 and set(span["hands"]) <= set(dict(expanded(touch))) and
                    all(v in ("左掌", "右掌") for v in span["hands"].values()), span["from"], "触掌双方或分离错误")
    times = [r["master_frame"] for r in rows]
    fast = [(a,b) for a,b in zip(rows,rows[1:]) if b["master_frame"]-a["master_frame"] <= 6]
    require(all(abs(r["source_ms"]*fps-1000*r["master_frame"]) <= 500 for r in rows), "时钟", "超过半帧")
    return dict(shots=len(score["shots"]), beats=beats, frames=total, sources=index, fast=len(fast),
                across=sum(a["source_key"].rsplit("/",1)[0] != b["source_key"].rsplit("/",1)[0] for a,b in fast),
                adjacent=sum(b-a == 1 for a,b in zip(times,times[1:])), unverified_music=len(pending),
                joins=len(score["connections"]), support_checks=len(score["connections"])*len(cast),
                unison=sum("unison" in e for e in by_id.values()), motions=len(motion_ids),
                performers=sum(1 for _,_,e in walk(score) for _ in expanded(e)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("score", type=Path)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--targets", type=Path, help="Write local previews to a new directory")
    parser.add_argument("--verify", type=Path, help="Rebuild and compare existing previews")
    args = parser.parse_args()
    try:
        score = load(args.score)
        report = audit(score, args.source)
        if args.targets or args.verify:
            from dance_targets import derive
            for path in (args.targets, args.verify):
                if path:
                    report["verify" if path == args.verify else "written"] = derive(score, path, path == args.verify)
        print(json.dumps(report, ensure_ascii=False))
    except (ValueError, TypeError, AttributeError, KeyError, IndexError, OSError, yaml.YAMLError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
