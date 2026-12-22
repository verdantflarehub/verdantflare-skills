"""Assemble a director's text score. No media, network, or third-party packages."""

import argparse
import json
import re
import sys
from pathlib import Path

FIELDS = ("人物与队形", "动作秒点", "动态运镜", "光束与肤质")
TIMED = ("动作秒点", "光束与肤质", "激光")


def fields(shot):
    return (*FIELDS, "激光") if "激光" in shot else FIELDS


STAMP = re.compile(r"(?<![\d.])[-+]?\d+\.\d+(?![\d.])")
HEADER = re.compile(r"(\d+)  (.+)　(\d+\.\d{3})–(\d+\.\d{3}) 秒　(\d+) 帧")
FIRST = "\n\n一　首帧生图　·　0.000 秒\n\n"
LAST = "\n\n二　尾帧生图　·　最后一拍\n\n"
VIDEO = "\n\n三　视频生成　·　完整 {} 镜\n\n"


def seconds(ms):
    return f"{ms // 1000}.{ms % 1000:03}"


def milliseconds(value):
    if not re.fullmatch(r"\d+\.\d{3}", value):
        raise ValueError(f"秒点须为非负三位小数，收到 {value}")
    return int(value.replace(".", ""))


def localize(line, a, b, fps, label, warnings):
    """Treat decimals only in timed rows as timestamps."""
    previous = -1
    last_frame = -1

    def shift(match):
        nonlocal previous, last_frame
        t = milliseconds(match[0])
        if not a <= t <= b or t <= previous:
            raise ValueError(f"{label} {match[0]} 越界、重复或逆序，同拍请合写")
        if t == b:
            if not line[:match.start()].endswith("至 ") or previous < 0:
                raise ValueError(f"{label} 镜尾仅允许写延续至 {seconds(b)}")
        else:
            frame = frame_at(t, fps)
            if frame >= b * fps // 1000:
                warnings.append(f"{label} {match[0]} 最近帧已到镜尾 {seconds(b)}")
            elif frame == last_frame:
                warnings.append(f"{label} {match[0]} 与上一秒点落在同一帧")
            last_frame = frame
        previous = t
        return seconds(t - a)

    result = STAMP.sub(shift, line)
    if previous < 0 or not STAMP.match(line):
        raise ValueError(f"{label} 须以动作或光影秒点开头")
    return result


def frame_at(ms, fps):
    """Quantize an absolute time once. Half-frame ties go to the later frame."""
    return (ms * fps + 500) // 1000


def native_prompt(score, fps):
    """One continuous prompt, snapping both boundaries and events to the requested grid."""
    if type(fps) is not int or fps < 1:
        raise ValueError("目标帧率须为正整数")
    _, _, warnings = assemble(score)
    if warnings:
        raise ValueError("请先复核设计帧界：" + "，".join(warnings))
    total_ms = score["shots"][-1]["end_ms"]
    if total_ms * fps % 1000:
        raise ValueError("总时长在目标帧率下须为整数帧")
    lines = [score["native_rules"].strip()]
    if not lines[0]:
        raise ValueError("请单独提供匹配目标帧率的全局规则")

    for i, shot in enumerate(score["shots"], 1):
        lines.append(render_shot(shot, i, fps))
    return "\n\n".join(lines)


def timestamp(frame, fps):
    return seconds((frame * 1000 + fps // 2) // fps)


def render_shot(shot, i, fps, offset=0):
    """Shift from absolute frames only after quantizing source events."""
    rows = []
    a, b = (frame_at(shot[k], fps) for k in ("start_ms", "end_ms"))
    if b <= a:
        raise ValueError(f"镜 {i} 在目标帧率下没有可用画格")
    for key in fields(shot):
        if key not in TIMED:
            rows.append(key + "　" + shot[key])
            continue
        previous = -1
        for match in STAMP.finditer(shot[key]):
            ms = milliseconds(match[0])
            if ms == shot["end_ms"]:
                continue
            frame = frame_at(ms, fps)
            if not a <= frame < b or frame == previous:
                raise ValueError(f"镜 {i} {key} {match[0]} 在目标帧率下越界或重帧")
            previous = frame
        line = STAMP.sub(lambda m: timestamp(frame_at(milliseconds(m[0]), fps) + offset, fps), shot[key])
        rows.append(key + "　" + line)
    a, b = a + offset, b + offset
    start, end = timestamp(a, fps), timestamp(b, fps)
    title = f"{i:02}  {shot['title']}　{start}–{end} 秒　{b-a} 帧　F{a}–F{b-1}"
    return "\n".join([title, *rows])


def assemble(score):
    fps, cast, shots = score["fps"], score["cast"], score["shots"]
    if type(fps) is not int or fps <= 0 or not isinstance(shots, list) or not shots:
        raise ValueError("须提供正整数帧率与非空镜头表")
    if (not isinstance(cast, list) or not cast or
            any(not isinstance(c, str) or not c.strip() for c in cast) or
            len(set(cast)) != len(cast)):
        raise ValueError("须提供互异的舞者标识")
    intro, first, last, rules = (score[k] for k in ("intro", "first", "last", "rules"))
    single_rules = score.get("single_rules", rules)
    if not all(isinstance(s, str) and s.strip() for s in (intro, first, last, rules, single_rules)):
        raise ValueError("缺少说明、首尾画面或全局规则")
    parts, singles, warnings = [rules], [], []
    end = 0
    for i, shot in enumerate(shots, 1):
        a, b = shot["start_ms"], shot["end_ms"]
        if (type(a) is not int or type(b) is not int or
                a != end or b <= a or b * fps % 1000):
            raise ValueError(f"镜 {i} 起止不连续、非正时长或切点不在整帧")
        end = b
        frames = (b - a) * fps // 1000
        if not all(isinstance(shot[k], str) and shot[k].strip()
                   and "\n" not in shot[k] for k in ("title", *fields(shot))):
            raise ValueError(f"镜 {i} 题名和四行内容须非空且各占一行")
        title = f"{i:02}  {shot['title']}"
        for name in cast:
            if not re.search(r"(?<![A-Za-z0-9_])" + re.escape(name) +
                             r"(?![A-Za-z0-9_])", shot["动作秒点"]):
                raise ValueError(f"{title} 动作缺少 {name}")
        full_rows, rows = [], []
        for key in fields(shot):
            value = shot[key]
            full_rows.append(key + "　" + value)
            if key in TIMED:
                value = localize(value, a, b, fps, f"{i:02} {key}", warnings)
            rows.append(key + "　" + value)
        parts.append("\n".join([f"{title}　{seconds(a)}–{seconds(b)} 秒　{frames} 帧",
                                *full_rows]))
        singles.append(f"{title}　时长 {seconds(b-a)} 秒，{frames} 帧。镜内计时。\n\n"
                       + single_rules + "\n\n" + "\n".join(rows))
    video = "\n\n".join(parts)
    return (intro + FIRST + first + LAST + last + VIDEO.format(len(shots)) + video,
            singles, warnings)


def unpack(text, fps, cast):
    """Read the three-part text format, including its original frame counts."""
    intro, body = text.split(FIRST, 1)
    first, body = body.split(LAST, 1)
    last, body = re.split(VIDEO.format(r"\d+"), body, maxsplit=1)
    rules, *blocks = re.split(r"\n\n(?=\d+  [^\n]+　\d+\.\d{3}–)", body)
    shots = []
    for block in blocks:
        header, *rows = block.splitlines()
        match = HEADER.fullmatch(header)
        if not match or len(rows) not in (4, 5):
            raise ValueError("请检查镜头标题、四行正文与可选激光行")
        _, title, start, end, _ = match.groups()
        shot = dict(title=title, start_ms=milliseconds(start), end_ms=milliseconds(end))
        for key, row in zip((*FIELDS, "激光"), rows):
            shot[key] = row.removeprefix(key + "　")
        shots.append(shot)
    score = dict(intro=intro, first=first, last=last, rules=rules,
                 fps=fps, cast=cast, shots=shots)
    if assemble(score)[0] != text:
        raise ValueError("请检查镜数、编号、字段、帧数与原稿格式")
    return score


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--unpack", action="store_true", help="从三段稿还原拍表")
    parser.add_argument("--fps", type=int)
    parser.add_argument("--cast", nargs="+")
    parser.add_argument("--shot", type=int, help="仅输出指定镜的相对时间稿，从 1 开始")
    parser.add_argument("--native-fps", type=int, help="输出正片母稿供帧率复核，未加准备帧")
    args = parser.parse_args()
    try:
        source = args.file.read_text(encoding="utf-8")
        if args.native_fps is not None:
            if args.unpack or args.shot is not None or args.cast is not None or args.fps is not None:
                parser.error("--native-fps 只能配合整条 JSON 拍表使用")
            sys.stdout.write(native_prompt(json.loads(source), args.native_fps))
        elif args.unpack:
            if args.shot is not None or not args.fps or not args.cast:
                parser.error("--unpack 需指定 --fps 和 --cast，不接受 --shot")
            score = unpack(source.rstrip("\n"), args.fps, args.cast)
            sys.stdout.write(json.dumps(score, ensure_ascii=False, indent=2))
        else:
            if args.fps is not None or args.cast is not None:
                parser.error("组稿时使用拍表内的 fps 与 cast")
            text, singles, warnings = assemble(json.loads(source))
            for item in warnings:
                print("复核", item, file=sys.stderr)
            if args.shot is not None:
                if not 1 <= args.shot <= len(singles):
                    raise ValueError("镜号越界")
                text = singles[args.shot - 1]
            sys.stdout.write(text)
    except (ValueError, TypeError, KeyError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
