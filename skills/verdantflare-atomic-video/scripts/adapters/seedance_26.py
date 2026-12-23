"""Translate a timed shot into one ordered Seedance prompt."""
import re


def _visual(text, fps):
    # Absolute frame numbers start at zero. Ranges include the last frame.
    text = re.sub(r"第\s*(\d+)\s*帧\s*(?=\d+(?:\.\d+)?\s*秒)", "", text)
    text = re.sub(r"第\s*(\d+)(?:[–—-](\d+))?\s*帧", lambda m:
                  f"{int(m[1])/fps:.2f}" + (f"–{(int(m[2])+1)/fps:.2f}" if m[2] else "") + "秒", text)
    text = re.sub(r"先停[一二三四五六七八九两]+帧", "略停", text)
    text = re.sub(r"余下[一二三四五六七八九十两]+帧", "随后", text)
    text = re.sub(r"[零一二三四五六七八九十两]+帧内", "迅速", text)
    text = re.sub(r"(?<!第)(\d+)\s*帧", lambda m: f"{int(m[1])/fps:.2f}秒", text)
    return text.strip(" 。、，")


def _camera(camera):
    """Describe direction and scale; do not turn a large move into a small one."""
    angle = camera.get("angle", "")
    move = camera.get("movement", "")
    if camera.get("is_moving") is False:
        move = "固定机位"
    move = re.sub(r"(平移|滑|推近|拉远)约?\s*(\d+(?:\.\d+)?)\s*厘米",
                  lambda m: m[1] + "少许" if float(m[2]) <= 25 else m[0], move)
    angle = re.sub(r"([俯仰])\s*(\d+)°", lambda m:
                   "轻微" + m[1] + "拍" if int(m[2]) <= 15 else m[0], angle)
    angle = re.sub(r"([左右]前)约?\s*(\d+)°(?=，|。|$)",
                   lambda m: m[1] + "方" if int(m[2]) <= 45 else m[0], angle)
    return _join(camera.get("framing"), angle), move


def _join(*parts):
    return "。".join(dict.fromkeys(p.strip(" 。") for p in parts if p and p.strip(" 。")))


def _scene(d, fps):
    # Resolve local beat labels into seconds, never send an internal shot ID as a cue.
    labels = {b["id"]: b["time"] for b in d["beats"] if b.get("id")}
    text = d["scene"]
    # Editorial metadata is already represented by the rendered timeline.
    text = re.sub(r"全片\s*[\d.]+\s*秒，按\s*B\d+\s*至\s*B\d+\s*硬切。", "", text)
    text = re.sub(r"第\s*0\s*帧沿用\s*F\d+\s*原图", "沿用首帧", text)
    text = re.sub(r"沿用\s*C\d+-F\d+\s*的", "保留首帧的", text)

    def resolve(match):
        first, last, onwards = match.groups()
        if first not in labels or last and last not in labels:
            return match[0]
        start = labels[first][0]
        if onwards:
            return f"{start}秒起"
        return f"{start}–{labels[last or first][1]}秒"

    text = re.sub(r"\b(B\d+)\b(?:\s*至\s*(B\d+)\b)?(\s*起)?", resolve, text)
    return _visual(text, fps)


def _sound_cue(text, summary, fps, notes):
    # Note-by-note performance instructions stay in the score if a mix is supplied.
    if not text or text == summary:
        return ""
    if summary:
        cues = []
        for sentence in text.split("。"):
            if (re.search(r"(?<![A-Za-z0-9])[A-G][#b]?[0-8](?![A-Za-z0-9])", sentence)
                    and re.search("弹|弦|挑|音|滑|轮|重落", sentence)
                    and not re.search("对白|旁白|说|唱|喊|「|“", sentence)):
                notes.append(sentence)
            else:
                cues.append(sentence)
        text = "。".join(cues)
        text = re.sub(r"约?\s*\d+\s*毫秒扫完", "迅速扫完", text)
        text = re.sub(r"每秒\s*\d+\s*次加至\s*\d+\s*次", "疏到密", text)
    return _visual(text, fps)


def render(d, fps, mode):
    continuous = d.get("continuous_shot", True)
    lines = [_join("沿用所给首帧" if mode in ("i2va", "fl2va") else "",
                   "一镜到底，机位连续" if continuous else "按时间硬切，各段只呈现指定景别",
                   _scene(d, fps)) + "。"]
    if d.get("sound"):
        lines.append("同期声：" + _visual(d["sound"], fps) + "。")
    # Suppress repeated expression notes on adjacent cuts.
    edit_notes = []
    expressions = [b.get("expression") for b in d["beats"]]
    for i, beat in enumerate(d["beats"]):
        start, end = beat["time"]
        cut = "硬切" if i and not continuous else ""
        camera = beat.get("camera", {})
        shot, move = _camera(camera)
        notes = []
        expression = beat.get("expression")
        if i and expression == expressions[i - 1]:
            expression = ""
        # Stage the subject before the camera reveals it. Preserve non-timing
        # expression notes; detailed grading curves belong in the edit sheet.
        if expression and re.search(r"峰值|亮度|不透明度", expression) and re.search("光|亮", beat["action"]):
            notes.append(expression)
            expression = "。".join(part for part in expression.split("。")
                                  if not re.match(r"\s*第\s*\d+[–—-]\d+\s*帧", part))
        action = _join(beat["action"], expression, beat.get("vfx"))
        parts = [f"{start}–{end}秒 {cut}{_visual(shot, fps)}", _visual(action, fps), _visual(move, fps)]
        cue = _sound_cue(beat.get("sound"), d.get("sound"), fps, notes)
        if cue:
            parts.append("声：" + cue)
        if notes:
            edit_notes.append({"time": beat["time"], "notes": notes})
        lines.append(_join(*parts) + "。")
    return "\n".join(lines), edit_notes
