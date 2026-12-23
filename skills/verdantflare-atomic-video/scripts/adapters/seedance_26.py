"""Translate a timed shot into one ordered Seedance 2.6 prompt."""
import re

_CN_NUM = "零一二三四五六七八九十两"
_PITCH = r"(?:[升降]\s*)?[A-G][#b]?[0-8]"
_PITCH_LIST = rf"(?<![A-Za-z0-9]){_PITCH}(?:[、，,与和]\s*{_PITCH})*(?![A-Za-z0-9])"
_EXACT_FRAME_RE = re.compile(
    rf"(?:第\s*\d+(?:[–—-]\d+)?\s*帧|(?:先稳|先停|前|后|末|余下)\s*(?:\d+|[{_CN_NUM}]+)\s*帧|(?:\d+|[{_CN_NUM}]+)\s*帧内|(?<!第)\d+\s*帧)"
)
_CALIBRATION_RE = re.compile(r"以[^，。；]{2,12}为准")


def _clean_spacing(text):
    text = re.sub(r"([。，；：！？])\s+", r"\1", text)
    text = re.sub(r"\s+([。，；：！？])", r"\1", text)
    text = re.sub(r"([秒镜）])\s+(?=[\u4e00-\u9fff])", r"\1", text)
    text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip(" 。、，")


def _join(*parts):
    items = []
    for part in parts:
        cleaned = _clean_spacing(part) if part else ""
        if cleaned and cleaned not in items:
            items.append(cleaned)
    return "。".join(items)


def _split_sentences(text):
    return [s.strip() for s in text.split("。") if s.strip()]


def _has_exact_frames(text):
    return bool(text and _EXACT_FRAME_RE.search(text))


def _frame_seconds(text, fps):
    """Convert explicit frame coordinates, never infer relative phase lengths."""
    return re.sub(
        r"第\s*(\d+)(?:[–—-](\d+))?\s*帧",
        lambda m: f"{int(m[1])/fps:.2f}" + (f"–{(int(m[2])+1)/fps:.2f}" if m[2] else "") + "秒",
        text,
    )


def _camera(camera, fps, notes):
    """Compile framing, angle, and movement without duplicating angular spans."""
    framing = _frame_seconds(camera.get("framing", ""), fps)
    angle = camera.get("angle", "")
    raw_move = camera.get("movement", "")
    is_moving = camera.get("is_moving", True)
    if is_moving is False:
        if raw_move and "固定机位" in raw_move:
            move = _clean_spacing(raw_move)
        elif raw_move:
            move = _join("固定机位", _clean_spacing(raw_move))
        else:
            move = "固定机位，保持构图稳定"
    else:
        if _has_exact_frames(raw_move):
            notes.append(raw_move)
        move = _frame_seconds(raw_move, fps)

    # Deduplicate angle sweep if movement already states the exact start-to-end orbit/pan span.
    if angle and move:
        span_match = re.search(r"([左右]前)\s*(\d+)°\s*到\s*(?:[左右]前\s*)?(\d+)°", angle)
        if span_match and re.search(rf"从\s*{span_match[1]}\s*{span_match[2]}°\s*到", move):
            angle = re.sub(r"[左右]前\s*\d+°\s*到\s*(?:[左右]前\s*)?\d+°[，、。]?\s*", "", angle)

    shot = _join(framing, _clean_spacing(angle))
    return shot, move


def _reference_ids(references):
    first_ids, last_ids = [], []
    if isinstance(references, dict):
        for item in references.get("images") or []:
            if not isinstance(item, dict):
                continue
            ref_id = item.get("id")
            role = (item.get("role") or "").strip()
            if isinstance(ref_id, str) and ref_id.strip():
                if role == "first_frame":
                    first_ids.append(ref_id.strip())
                elif role == "last_frame":
                    last_ids.append(ref_id.strip())
    return first_ids, last_ids


def _scene(d, fps, continuous, references, scene_notes):
    """Resolve beat labels and reference IDs; offload coordinate-system calibration notes."""
    labels = {b["id"]: (idx + 1, b["time"]) for idx, b in enumerate(d["beats"]) if b.get("id")}
    text = d["scene"]
    # Strip editorial timeline header already represented by the rendered structure.
    text = re.sub(r"全片\s*[\d.]+\s*秒，按\s*B\d+\s*至\s*B\d+\s*硬切。", "", text)

    first_ids, last_ids = _reference_ids(references)
    for ref_id in first_ids:
        esc = re.escape(ref_id)
        text = re.sub(rf"沿用\s*[A-Za-z]\d+-{esc}\s*的", "保留首帧的", text)
        text = re.sub(rf"第\s*0\s*帧沿用\s*{esc}\s*原图", "沿用首帧原图", text)
        text = re.sub(rf"沿用\s*{esc}\s*的", "保留首帧的", text)
        text = re.sub(rf"(?<![A-Za-z0-9-]){esc}(?![A-Za-z0-9-])", "首帧", text)
    for ref_id in last_ids:
        esc = re.escape(ref_id)
        text = re.sub(rf"(?<![A-Za-z0-9-]){esc}(?![A-Za-z0-9-])", "尾帧", text)

    def resolve(match):
        first, last, onwards = match.groups()
        if first not in labels or (last and last not in labels):
            return match[0]
        first_num, first_span = labels[first]
        start = first_span[0]
        if onwards:
            return f"{start}秒起（镜头 {first_num}起）" if not continuous else f"{start}秒起"
        if last:
            last_num, last_span = labels[last]
            rng = f"{start}–{last_span[1]}秒"
            return f"{rng}（镜头 {first_num}–{last_num}）" if not continuous else rng
        rng = f"{start}–{first_span[1]}秒"
        return f"{rng}（镜头 {first_num}）" if not continuous else rng

    text = re.sub(r"\b(B\d+)\b(?:\s*至\s*(B\d+)\b)?(\s*起)?", resolve, text)

    kept = []
    for sentence in _split_sentences(text):
        if _CALIBRATION_RE.search(sentence):
            scene_notes.append(sentence)
        else:
            kept.append(sentence)
    return _frame_seconds("。".join(kept), fps)


def _timed_text(text, fps, notes):
    if _has_exact_frames(text):
        notes.append(text)
    return _frame_seconds(text, fps)


def _sound_cue(text, summary, fps, notes):
    """Keep action-synced audio cues per beat; offload exact musical score notation to edit_notes."""
    if not text:
        return ""
    cues = []
    has_dialogue = False
    for sentence in _split_sentences(text):
        is_dialogue = bool(re.search("对白|旁白|说|唱|喊|「|“|\\{", sentence))
        has_score = bool(
            summary
            and not is_dialogue
            and (
                (re.search(_PITCH_LIST, sentence) and re.search("弹|弦|挑|音|滑|轮|重落|扫", sentence))
                or re.search(r"\d+\s*毫秒|每秒\s*\d+\s*次", sentence)
            )
        )
        if has_score:
            notes.append(sentence)
        if is_dialogue:
            has_dialogue = True
        cues.append(_frame_seconds(sentence, fps))
    joined = _join(*cues)
    if not joined:
        return ""
    if has_dialogue or any(c in text for c in "<>{}()【】"):
        return text
    return f"<{joined}>"


def _movement_follows_action(beat, raw_move):
    """Keep multi-stage camera responses after action triggers for strict causal linearity."""
    if not raw_move or beat.get("camera", {}).get("is_moving", True) is False:
        return False
    has_action_trigger = bool(re.search(r"\d+(?:\.\d+)?\s*秒", beat.get("action", "")))
    frame_stages = len(_EXACT_FRAME_RE.findall(raw_move))
    return has_action_trigger and frame_stages >= 2


def render(d, fps, mode, references=None):
    continuous = d.get("continuous_shot", True)
    beats = d["beats"]
    scene_notes = []
    has_tail = mode == "fl2va" and any(
        (item.get("role") or "").strip() == "last_frame" for item in (references or {}).get("images", [])
    )
    frame_refs = references if mode in ("i2va", "fl2va") else None
    scene_text = _scene(d, fps, continuous, frame_refs, scene_notes)

    cut_rule = (
        "一镜到底，机位连续，无切镜"
        if continuous
        else f"共{len(beats)}镜，按镜头顺序干脆硬切，无渐变、叠化或溶镜，各镜仅呈现指定景别"
    )

    if has_tail:
        if scene_text.startswith("沿用首帧原图"):
            scene_text = re.sub(r"^沿用首帧原图", "以首帧起幅，收尾衔接所给尾帧，沿用原图", scene_text)
            opening = _join(cut_rule, scene_text)
        else:
            opening = _join("以首帧起幅，收尾衔接所给尾帧", cut_rule, scene_text)
    elif mode in ("i2va", "fl2va"):
        if scene_text.startswith("沿用首帧原图"):
            lead, rest = (scene_text.split("。", 1) + [""])[:2]
            lead = re.sub(r"^沿用首帧原图", "以首帧起幅，沿用原图", lead)
            opening = _join(lead, cut_rule, rest)
        elif scene_text.startswith("沿用首帧"):
            lead, rest = (scene_text.split("。", 1) + [""])[:2]
            lead = re.sub(r"^沿用首帧", "以首帧起幅，沿用", lead)
            opening = _join(lead, cut_rule, rest)
        else:
            opening = _join("以首帧起幅", cut_rule, scene_text)
    else:
        opening = _join(cut_rule, scene_text)

    lines = [opening + "。"]

    global_sound = d.get("sound") or ""
    if global_sound:
        lines.append("同期声：" + _frame_seconds(global_sound, fps) + "。")

    edit_notes = []
    for i, beat in enumerate(beats):
        start, end = beat["time"]
        if continuous:
            header = f"{start}–{end}秒"
        else:
            header = f"镜头 {i + 1}（{start}–{end}秒{'，硬切' if i else ''}）"
        camera = beat.get("camera", {})
        notes = []
        shot, move = _camera(camera, fps, notes)
        action = _timed_text(beat["action"], fps, notes)
        expr_vfx = _join(*(_timed_text(beat.get(field, ""), fps, notes)
                           for field in ("expression", "vfx")))
        cue = _sound_cue(beat.get("sound"), global_sound, fps, notes)

        if _movement_follows_action(beat, camera.get("movement", "")):
            body_parts = [shot, action, expr_vfx, move]
        else:
            body_parts = [shot, move, action, expr_vfx]
        if cue:
            body_parts.append("声：" + cue)
        if notes:
            edit_notes.append({"time": beat["time"], "notes": notes})
        lines.append(f"{header}：" + _join(*body_parts) + "。")

    if scene_notes:
        edit_notes.append({"time": [beats[0]["time"][0], beats[-1]["time"][1]], "scope": "scene", "notes": scene_notes})

    return "\n".join(lines), edit_notes
