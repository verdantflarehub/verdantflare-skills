"""Read one immutable Project shot. Only the H3 adapter emits prompt text."""
import hashlib
import json
import re

from vf import require


def parse(raw):
    def unique(items):
        obj = dict(items)
        require(len(obj) == len(items), "Shot.yaml 含重复字段")
        return obj
    require(isinstance(raw, str) and len(raw.encode()) <= 65536, "需要完整的单镜文字母稿")
    try:
        return json.loads(raw, object_pairs_hook=unique)
    except (json.JSONDecodeError, RecursionError) as err:
        raise ValueError("请用 JSON 形式的 Shot.yaml，旧稿仅作历史对照") from err


def fields(obj, required, optional=""):
    keys = set(required.split())
    require(isinstance(obj, dict) and keys <= obj.keys() <= keys | set(optional.split()),
            "母稿字段缺失或当前线路未支持，请核对 "+required)


def line(value):
    require(isinstance(value, str) and value.strip() == value and value and len(value.splitlines()) == 1
            and not re.search(r"(?i)<(?:picture|audio|video)\b|[\x00-\x1f]", value),
            "母稿须逐项写明内容，不可另带媒体占位或换行")
    return value


def render(draft, *, preview=False):
    fields(draft, "schema_version shot_id revision clock intent preserve cast first_frame director", "parent")
    require(draft["schema_version"] == "vf.shot.draft/1" and
            re.fullmatch(r"[\w-]{1,96}", line(draft["shot_id"])), "母稿版本或镜号不符")
    line(draft["revision"])
    if "parent" in draft:
        require(line(draft["parent"]) != draft["revision"], "修订不能指向自身")
    clock = draft["clock"]
    fields(clock, "fps_num fps_den frames")
    total = clock["frames"]
    require(all(type(x) is int for x in clock.values()) and (clock["fps_num"], clock["fps_den"]) == (24, 1)
            and 96 <= total <= 360 and total % 24 == 0, "本地单镜只支持 24fps、4 至 15 整秒的创作时间轴")
    frame = draft["first_frame"]
    fields(frame, "role approval version_id sha256")
    allowed = ("approved", "pending") if preview else ("approved",)
    require(frame["role"] == "start" and frame["approval"] in allowed
            and re.fullmatch("[0-9a-f]{64}", line(frame["sha256"])), "起幅未核准或缺少摘要")
    cast = draft["cast"]
    require(isinstance(cast, dict) and all(line(name) and ((preview and v is None)
            or (isinstance(v, str) and v.strip() == v and v)) for name, v in cast.items()),
            "有人物时须逐人绑定已选定脸版本，未定脸只能预览")
    require(line(frame["version_id"]) not in cast.values(), "定脸须独立于起幅")
    keep = draft["preserve"]
    require(isinstance(keep, list) and keep, "须明示整镜保留项")
    d = draft["director"]
    fields(d, "appearance scene beats sound music")
    require(isinstance(d["beats"], list) and d["beats"], "缺少节拍")
    prompt = ["subject_definitions: <Picture 1> "+line(d["appearance"]),
              "summary: "+line(draft["intent"]),
              "retention_analysis: <Picture 1> "+"；".join(map(line, keep)),
              "detailed_description: "+line(d["scene"])]
    end, seen = 0, set()
    optional = {"cue":"触发", "expression":"表情", "dialogue":"对白", "lighting":"光线", "sound":"声音"}
    for beat in d["beats"]:
        fields(beat, "id frames action camera", "after "+" ".join(optional))
        bid, span, camera = line(beat["id"]), beat["frames"], beat["camera"]
        require(bid not in seen and ("after" not in beat or line(beat["after"]) in seen)
                and isinstance(span, list) and len(span) == 2 and all(type(n) is int for n in span)
                and end == span[0] < span[1] <= total, "拍号、依赖或连续帧区间错误")
        seen.add(bid)
        end = span[1]
        fields(camera, "framing angle movement")
        prompt.append(f"{span[0]/24:.6g}–{end/24:.6g}秒　"+"，".join(
            line(camera[k]) for k in ("framing", "angle", "movement")))
        if "cue" in beat:
            prompt.append("触发　"+line(beat["cue"]))
        prompt.append("本镜节拍　"+line(beat["action"]))
        prompt.extend(label+"　"+line(beat[k]) for k, label in optional.items() if k != "cue" and k in beat)
    require(end == total, "缺尾拍")
    if not preview and not cast:
        # Catch obvious portrait omissions. Identity review still verifies the image.
        visible = "，".join([d["appearance"], *(b["action"] for b in d["beats"])])
        require(not hand_beats(draft) and not re.search(
            r"抬眼|眨眼|眼睑|眼神|五官|嘴唇|唇角|鬓发|人像|人脸|侧颜|女子|男子|人物面部|人物近景", visible),
            "人物镜须先绑定独立定脸版本")
    prompt.extend(["overall_soundscape: "+line(d["sound"]), "non_diegetic_music: "+line(d["music"])])
    return dict(duration_seconds=total//24, prompt="\n".join(prompt), sha256=frame["sha256"])


def resolve(spec, head, call):
    project, rev = spec["project_id"], spec["revision_id"]
    require(head.get("project_id") == project and head.get("revision_id") == rev and head.get("can_write") is True,
            "项目不可写或修订已改变")
    manifest = head.get("manifest") or {}
    files = manifest.get("files") or []
    def read_one(matches, mode):
        require(len(matches) == 1, "当前项目须唯一匹配母稿、定脸和起幅各自的文件版本")
        ref = matches[0]["content_ref"]
        fields(ref, "store_id artifact_id version_id")
        row = call("artifact.read", dict(content_ref=ref, mode=mode, access=dict(project_id=project, project_revision_id=rev)))
        version = row.get("version") or {}
        require(row.get("mode") == mode and all(version.get(k) == v for k, v in ref.items())
                and re.fullmatch("[0-9a-f]{64}", version.get("sha256", "")), "项目内容版本或摘要不符")
        if mode == "metadata":
            require(version.get("mime") in ("image/jpeg","image/png","image/webp"), "人物依据和起幅须为原图")
        return row
    path = "Shots/"+line(spec["shot_id"])+"/Shot.yaml"
    row = read_one([f for f in files if f["path"] == path], "text")
    raw = row.get("text")
    draft = parse(raw)
    meta = row["version"]
    require(hashlib.sha256(raw.encode()).hexdigest() == meta["sha256"], "母稿摘要不符")
    compiled = render(draft)
    require(draft["shot_id"] == spec["shot_id"], "镜号不符")
    start = draft["first_frame"]["version_id"]
    def image(vid, selection=None):
        return read_one([f for f in files if f["content_ref"]["version_id"] == vid and
                         (selection is None or f["file_id"] in selection)], "metadata")["version"]["sha256"]
    require(spec["artifact_id"] == "vfa1_" + start, "首帧固定编号不属于母稿起幅")
    require(image(start) == compiled["sha256"], "起幅版本与摘要不符")
    identities = {}
    for name, vid in draft["cast"].items():
        choices = [s["file_ids"] for s in manifest.get("selections") or [] if s["purpose"] == "identity:"+name]
        require(len(choices) == 1 and choices[0], "缺少唯一的定脸选用记录")
        identities[name] = image(vid, choices[0])
        require(identities[name] != compiled["sha256"], "定脸与首图同图")
    source = dict(version_id=meta["version_id"], sha256=meta["sha256"], revision=draft["revision"],
                  first_version_id=start, first_sha256=compiled["sha256"], cast=draft["cast"],
                  identity_sha256=identities)
    return dict(spec, **compiled), source, draft


def hand_beats(draft):
    # A global "keep the eyes clear" applies to gestures, not to every beat.
    import routing
    keep = "，".join(draft["preserve"])
    return {beat["id"] for beat in draft["director"]["beats"]
            if routing.has_hand_gesture(beat["action"]) and routing.hand_visibility(beat["action"] + "，" + keep)}


def verify_decisions(draft, unit, trace, lib):
    """A proposed method is not an adopted decision. Never render review prose."""
    import routing
    beats = {b["id"]: b for b in draft["director"]["beats"]}

    def target(note):
        beat = beats.get(note.get("beat_id"))
        field = note.get("field")
        require(beat and field in ("action", "cue", "dialogue", "expression", "lighting", "sound",
                                   "camera.framing", "camera.angle", "camera.movement"), "意见须指向有效拍号和生成字段")
        value = beat["camera"].get(field[7:]) if field.startswith("camera.") else beat.get(field)
        require(line(note.get("value")) == value, "意见与该拍实际值不符")
        return dict(beat_id=beat["id"], field=field, value=value)

    choice = unit["routing"]
    if choice["decision"] == "adopt":
        applied = target(choice)
        require(choice["cue"] in applied["value"], "采用依据不在所指拍")
        trace["applied"] = applied
    else:
        require(not {"field", "beat_id", "value"}.intersection(choice), "未采用的意见不能记作已落实")
    # Check the actual shot too. A shortened routing question may omit the conflict.
    overlap = hand_beats(draft)
    role = trace["expert"]
    if overlap:
        require(role == "craft-camera", "母稿存在手部遮挡风险，请带实际问题重新派单")
    note = unit.get("consultation")
    if not role:
        require(note is None, "不能把未派的专家计为已会诊")
        return trace
    require(isinstance(note, dict) and note.get("role") == role, "缺本次工艺取舍")
    reviewer = line(note.get("reviewer"))
    require(reviewer not in unit["sessions"].values(), "工艺建议须由独立会话提供")
    for key in ("advice", "tradeoff", "test", "reason"):
        line(note.get(key))
    decision = note.get("decision")
    require(decision in ("adopt", "decline"), "工艺建议需要明确采纳或弃用")
    lookup = line(note.get("method"))
    matches = [routing.digest(body) for title, _, body in routing.topics(lib, role)
               if lookup in (title, routing.digest(body))]
    require(len(matches) == 1, "专家依据未匹配本包原文")
    method = matches[0]
    if trace.get("consultation_method"):
        require(method == trace["consultation_method"], "工艺取文与所派题目不符")
    trace["consultation"] = dict(role=role, method=method, decision=decision, reviewer=reviewer,
                                  advice=note["advice"], tradeoff=note["tradeoff"],
                                  test=note["test"], reason=note["reason"])
    if decision == "adopt":
        applied = target(note)
        if overlap:
            require(applied["field"] in ("action","camera.framing","camera.angle","camera.movement")
                    and applied["beat_id"] in overlap,
                    "遮挡建议未指向发生风险的拍和字段")
        trace["consultation"]["applied"] = applied
    else:
        require(not {"value", "field", "beat_id"}.intersection(note), "弃用不能记作已落实")
    return trace
