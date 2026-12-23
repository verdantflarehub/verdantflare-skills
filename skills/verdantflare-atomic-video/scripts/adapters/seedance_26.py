"""Translate a timed shot into one ordered Seedance 2.6 prompt."""
import re

_CN_NUM = "零一二三四五六七八九十两"
_PITCH = r"(?:[升降]\s*)?[A-G][#b]?[0-8]"
_PITCH_LIST = rf"(?<![A-Za-z0-9]){_PITCH}(?:[、，,与和]\s*{_PITCH})*(?![A-Za-z0-9])"
_EXACT_FRAME_RE = re.compile(
    rf"(?:第\s*\d+(?:[–—-]\d+)?\s*帧|(?:先稳|先停|前|后|末|余下)\s*(?:\d+|[{_CN_NUM}]+)\s*帧|(?:\d+|[{_CN_NUM}]+)\s*帧内|(?<!第)\d+\s*帧)"
)
_CALIBRATION_RE = re.compile(r"以[^，。；]{2,12}为准")
_FLOAT_RE = re.compile(r"悬停|悬浮|悬空|漂浮")
_OCCLUDE_RE = re.compile(r"手|指|掌|遮挡|收回|移开|避开|分离")
_NO_CONTACT_RE = re.compile(r"不被.{0,4}(?:握|触)|互不接触|空气间隙|不接触")
_EYE_NO_VFX_RE = re.compile(r"不给眼睛叠.{0,8}特效|瞳孔不变色|眼部无特效")
_EYE_GLOW_RE = re.compile(r"(?:瞳|眼).{0,16}(?:微光|淡入|暗绯|泛红|光)")
_AUDIO_EXCLUSIVE_RE = re.compile(r"全程只听|仅听|只保留.{0,10}声|无背景音乐|无\s*BGM|无配乐|无对白")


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


def _frame_words_to_phases(text, fps, *, offload_numeric_ranges=True):
    """Replace exact frame cues with readable temporal phases or seconds."""
    text = re.sub(r"第\s*(\d+)\s*帧\s*(?=\d+(?:\.\d+)?\s*秒)", "", text)
    text = re.sub(rf"先停\s*(?:\d+|[{_CN_NUM}]+)\s*帧", "略停", text)
    text = re.sub(rf"先稳\s*(?:\d+|[{_CN_NUM}]+)\s*帧", "起幅略稳", text)
    text = re.sub(rf"余下\s*(?:\d+|[{_CN_NUM}]+)\s*帧", "随后", text)
    text = re.sub(rf"[{_CN_NUM}]+帧内", "迅速", text)
    text = re.sub(r"(\d+)\s*帧内", lambda m: "迅速" if int(m[1]) <= 8 else "平稳", text)
    text = re.sub(r"前\s*\d+\s*帧", "前半段", text)
    text = re.sub(r"后\s*\d+\s*帧", "后半段", text)
    text = re.sub(r"末\s*\d+\s*帧", "末尾", text)
    if offload_numeric_ranges:
        text = re.sub(r"第\s*\d+\s*帧开始", "随后开始", text)
        text = re.sub(r"第\s*\d+\s*帧", "随后", text)
        matches = list(re.finditer(r"第\s*\d+[–—-]\d+\s*帧", text))
        if matches:
            count = len(matches)
            idx = 0

            def _phase(_m):
                nonlocal idx
                label = "起初" if idx == 0 else ("最后" if count >= 3 and idx == count - 1 else "随后")
                idx += 1
                return label

            text = re.sub(r"第\s*\d+[–—-]\d+\s*帧", _phase, text)
        text = re.sub(r"(?<!第)\d+\s*帧", "片刻", text)
    else:
        text = re.sub(
            r"第\s*(\d+)(?:[–—-](\d+))?\s*帧",
            lambda m: f"{int(m[1])/fps:.2f}" + (f"–{(int(m[2])+1)/fps:.2f}" if m[2] else "") + "秒",
            text,
        )
        text = re.sub(r"(?<!第)(\d+)\s*帧", lambda m: f"{int(m[1])/fps:.2f}秒", text)
    return _clean_spacing(text)


def _naturalize_movement(move, fps, notes):
    if not move:
        return ""
    raw = move.strip()
    move = _frame_words_to_phases(move, fps, offload_numeric_ranges=True)
    # Naturalize small linear / angular engineering measurements into film language.
    move = re.sub(
        r"沿镜头光轴推近(?:约?\s*(\d+(?:\.\d+)?)\s*厘米)?",
        lambda m: "镜头正面平稳推近少许" if (not m[1] or float(m[1]) <= 25) else f"镜头正面平稳推近{m[1]}厘米",
        move,
    )
    move = re.sub(
        r"(平移|滑|推近|拉远)约?\s*(\d+(?:\.\d+)?)\s*厘米",
        lambda m: m[1] + "少许" if float(m[2]) <= 25 else m[0],
        move,
    )
    move = re.sub(
        r"(向上|向下|向左|向右)摇约?\s*(\d+)°",
        lambda m: m[1] + "轻摇" if int(m[2]) <= 15 else m[0],
        move,
    )
    move = re.sub(
        r"焦点从([^，。；]+)移到([^，。；]+)",
        r"移焦，焦点从\1平滑移至\2",
        move,
    )
    move = re.sub(r"开始([^。]+?)，前半段", r"开始\1，起初", move)
    cleaned = _clean_spacing(move)
    if _has_exact_frames(raw) or cleaned != _clean_spacing(raw):
        notes.append(raw)
    return cleaned


def _camera(camera, fps, notes):
    """Compile framing, angle, and movement without duplicating angular spans."""
    framing = _frame_words_to_phases(camera.get("framing", ""), fps, offload_numeric_ranges=False)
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
        move = _naturalize_movement(raw_move, fps, notes)

    # Deduplicate angle sweep if movement already states the exact start-to-end orbit/pan span.
    if angle and move:
        span_match = re.search(r"([左右]前)\s*(\d+)°\s*到\s*(?:[左右]前\s*)?(\d+)°", angle)
        if span_match and re.search(rf"从\s*{span_match[1]}\s*{span_match[2]}°\s*到", move):
            angle = re.sub(r"[左右]前\s*\d+°\s*到\s*(?:[左右]前\s*)?\d+°[，、。]?\s*", "", angle)

    angle = re.sub(r"([俯仰])\s*(\d+)°", lambda m: "轻微" + m[1] + "拍" if int(m[2]) <= 15 else m[0], angle)
    angle = re.sub(r"([左右]前)约?\s*(\d+)°(?=，|。|$)", lambda m: m[1] + "方" if int(m[2]) <= 45 else m[0], angle)
    shot = _join(framing, _clean_spacing(angle))
    return shot, move


def _reference_ids(references):
    first_ids, last_ids = [], []
    if isinstance(references, dict):
        for item in references.get("images") or []:
            if not isinstance(item, dict):
                continue
            ref_id = item.get("id")
            role = item.get("role")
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

    # Normalize compound internal asset IDs (e.g. C03-F01) BEFORE standalone IDs (e.g. F01).
    text = re.sub(r"沿用\s*[A-Za-z]\d+-[A-Za-z]\d+\s*的", "保留首帧的", text)
    text = re.sub(r"第\s*0\s*帧沿用\s*[A-Za-z]\d+\s*原图", "沿用首帧原图", text)

    first_ids, last_ids = _reference_ids(references)
    for ref_id in first_ids:
        esc = re.escape(ref_id)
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
    return _frame_words_to_phases("。".join(kept), fps, offload_numeric_ranges=False)


def _expression_and_vfx(beat, prev_expr, fps, notes):
    """Preserve visual boundary constraints while offloading frame-exact grading curves."""
    raw_expr = beat.get("expression") or ""
    if prev_expr is not None and raw_expr == prev_expr:
        raw_expr = ""
    raw_vfx = beat.get("vfx") or ""

    expr_out = ""
    if raw_expr:
        has_curve = bool(re.search(r"峰值|亮度|不透明度|渐退到.{0,4}成|\d+%", raw_expr))
        has_frames = _has_exact_frames(raw_expr)
        if has_curve or has_frames:
            notes.append(raw_expr.strip())
            kept = []
            frame_idx = 0
            for sentence in _split_sentences(raw_expr):
                if re.search(r"峰值|不透明度|渐退到.{0,4}成|\d+%", sentence):
                    continue
                if re.match(r"^\s*第\s*\d+[–—-]\d+\s*帧", sentence):
                    body = re.sub(r"^\s*第\s*\d+[–—-]\d+\s*帧\s*", "", sentence)
                    if re.search(r"保持原色", body):
                        kept.append(f"前半段{body}、不发光" if frame_idx == 0 else f"{body}、不发光")
                    elif re.search(r"亮度最高", body):
                        kept.append(re.sub(r"亮度最高[，,]?\s*", "最亮时", body))
                    else:
                        prefix = "前半段" if frame_idx == 0 else "随后"
                        kept.append(f"{prefix}{body}")
                    frame_idx += 1
                else:
                    kept.append(sentence)
            expr_out = _join(*kept)
        else:
            expr_out = _clean_spacing(raw_expr)

    vfx_out = ""
    if raw_vfx:
        if _has_exact_frames(raw_vfx):
            notes.append(raw_vfx.strip())
        vfx_out = _frame_words_to_phases(raw_vfx, fps, offload_numeric_ranges=False)

    combined = _join(expr_out, vfx_out)
    # Official Seedance 2.5/2.6 guidance: explicitly guard against unintended eye-glow over-response.
    if combined and _EYE_NO_VFX_RE.search(combined) and "正常人眼" not in combined:
        combined = _join(combined, "保持正常人眼、不发光")
    elif _EYE_GLOW_RE.search(_join(beat.get("action", ""), combined)):
        if re.search(r"不染红|保持黑色|弱于", combined) and "无外溢" not in combined:
            combined = _join(combined, "无外溢辉光，眼周皮肤不变色")
    return combined


def _action_text(beat, shot_text, fps, notes):
    raw_action = beat["action"]
    if _has_exact_frames(raw_action):
        notes.append(raw_action.strip())
    action = _frame_words_to_phases(raw_action, fps, offload_numeric_ranges=True)
    # Clarify retract-then-reveal causality when an occluding hand moves away.
    action = re.sub(r"收回，露出", "收回移开，露出", action)
    # Generic spatial separation guardrail for floating/levitating objects near hands or foreground props.
    context = f"{shot_text}。{action}"
    if _FLOAT_RE.search(context) and _OCCLUDE_RE.search(context) and not _NO_CONTACT_RE.search(context):
        action = _join(action, "悬停物凌空静止，与手部及前景物体完全分离、保留清晰空气间隙，不被握持或触碰")
    return action


def _descore_sentence(sentence):
    """Strip exact musical pitch/ms/Hz notation while preserving physical sound-action sync."""
    s = sentence.strip()
    # Replace pitch-to-pitch glide first (e.g. "降 B3 向 A3 下滑" -> "音高下滑").
    s = re.sub(rf"{_PITCH}\s*向\s*{_PITCH}\s*([上下]滑)", r"音高\1", s)
    # Replace single pitch slow glide (e.g. "降 B3 缓缓下滑" -> "乐音缓缓下滑").
    s = re.sub(rf"{_PITCH}\s*(缓缓[上下]滑)", r"乐音\1", s)
    # Replace sequential two-note plucks (e.g. "A2 重弹，紧接 E3" -> "连续重弹两音").
    s = re.sub(rf"{_PITCH}\s*(重弹|重落|拨|挑|弹)，紧接\s*{_PITCH}", r"连续\1两音", s)
    # Replace multi-pitch list (e.g. "A2、E3" -> "两音").
    s = re.sub(rf"(?<![A-Za-z0-9]){_PITCH}(?:[、，,与和]\s*{_PITCH})+(?![A-Za-z0-9])\s*", "两音", s)
    # Strip remaining single pitch tokens and dangling prepositions ("由 A2" / "起降 B3").
    s = re.sub(rf"(?:由\s*)?{_PITCH_LIST}\s*", "", s)
    # Replace sub-second micro-timestamps pair (e.g. "0.87 与 0.98 秒" -> "随后").
    s = re.sub(r"\d+\.\d+\s*[与和]\s*\d+\.\d+\s*秒", "随后", s)
    s = re.sub(r"约?\s*\d+\s*毫秒扫完", "迅速扫完", s)
    s = re.sub(r"约?\s*从?\s*每秒\s*\d+\s*次加至\s*\d+\s*次", "由疏到密", s)
    # Drop redundant leading onset timestamp right before de-scored pitch glide / tremolo.
    s = re.sub(r"^\d+(?:\.\d+)?\s*秒(?:起)?\s*(?=(?:音高|同音轮指))", "", s)
    s = re.sub(r"[，,]{2,}", "，", s)
    s = _clean_spacing(s)
    # Suppress tiny residual fragments with no independent sync meaning (e.g. "重弹 A3" -> "重弹").
    cjk_only = re.sub(r"[^\u4e00-\u9fff]", "", s)
    if len(cjk_only) <= 3:
        return ""
    return s


def _sound_cue(text, summary, fps, notes):
    """Keep action-synced audio cues per beat; offload exact musical score notation to edit_notes."""
    if not text or text == summary:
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
            descore = _descore_sentence(sentence)
            if descore:
                cues.append(descore)
        else:
            if is_dialogue:
                has_dialogue = True
            cues.append(_frame_words_to_phases(sentence, fps, offload_numeric_ranges=False))
    joined = _join(*cues)
    if not joined:
        return ""
    if has_dialogue:
        return joined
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
    scene_text = _scene(d, fps, continuous, references, scene_notes)

    cut_rule = (
        "一镜到底，机位连续，无切镜"
        if continuous
        else f"共{len(beats)}镜，按镜头顺序干脆硬切，无渐变、叠化或溶镜，各镜仅呈现指定景别"
    )

    if mode == "fl2va":
        if scene_text.startswith("沿用首帧原图"):
            scene_text = re.sub(r"^沿用首帧原图", "以首帧起幅，收尾衔接所给尾帧，沿用原图", scene_text)
            opening = _join(cut_rule, scene_text)
        else:
            opening = _join("以首帧起幅，收尾衔接所给尾帧", cut_rule, scene_text)
    elif mode == "i2va":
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
        lines.append("同期声：" + _frame_words_to_phases(global_sound, fps, offload_numeric_ranges=False) + "。")

    edit_notes = []
    expressions = [b.get("expression") for b in beats]
    for i, beat in enumerate(beats):
        start, end = beat["time"]
        if continuous:
            header = f"{start}–{end}秒"
        else:
            header = f"镜头 {i + 1}（{start}–{end}秒{'，硬切' if i else ''}）"
        camera = beat.get("camera", {})
        notes = []
        shot, move = _camera(camera, fps, notes)
        action = _action_text(beat, shot, fps, notes)
        prev_expr = expressions[i - 1] if i else None
        expr_vfx = _expression_and_vfx(beat, prev_expr, fps, notes)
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

    if global_sound and _AUDIO_EXCLUSIVE_RE.search(global_sound):
        lines.append(
            "全局约束：音频严格遵守上述声源边界，无背景音乐、无 BGM、无额外配乐、无合成器铺底、无人声对白或旁白，片尾余韵自然收敛；画面全程无字幕、无水印、无 Logo。"
        )

    if scene_notes:
        edit_notes.append({"time": [beats[0]["time"][0], beats[-1]["time"][1]], "scope": "scene", "notes": scene_notes})

    return "\n".join(lines), edit_notes
