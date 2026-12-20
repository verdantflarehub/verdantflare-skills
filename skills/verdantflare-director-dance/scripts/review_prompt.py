"""Read-only character budgets and compression warnings for dance video prompts."""

import argparse
import re
from pathlib import Path

HEADER = re.compile(r"^(\d+) +[^\n]+?\s+\d+(?:\.\d+)?–\d+(?:\.\d+)?\s*秒\s*\d+\s*帧"
                    r"(?:\s*F\d+–F\d+)?[ \t]*$", re.MULTILINE)
LABELS = ("动作秒点", "动态运镜", "光束与肤质")
ALIASES = ("动作", "运镜", "光影")


def shots(text):
    matches = list(HEADER.finditer(text))
    if not matches:
        raise ValueError("未找到镜头。请输入含镜号、起止秒点和帧数的视频正文")
    result = []
    for i, header in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[header.end():end].strip().splitlines()
        if int(header[1]) != i + 1 or len(body) != 4:
            raise ValueError(f"第 {i+1} 镜编号不连续或缺少四行正文")
        full = body[0].startswith("人物与队形")
        if full and not body[0].removeprefix("人物与队形").strip():
            raise ValueError(f"第 {i+1} 镜缺少人物与队形")
        lengths = []
        for row, label in zip(body[1:], LABELS if full else ALIASES):
            if not row.startswith(label) or not row[len(label):].strip():
                raise ValueError(f"第 {i+1} 镜缺少{label}")
            lengths.append(len(row))
        result.append(lengths)
    return result


def review(text, limit, baseline=None, pairs=None):
    if limit <= 0:
        raise ValueError("请提供当前渠道的正整数字符上限")
    if (baseline is None) != (pairs is None):
        raise ValueError("比较时须同时指定基准和已确认对应的开头镜数")
    lines = [f"实际 {len(text)} 字符，渠道上限 {limit} 字符"]
    code = 0
    if len(text) > limit:
        code = 2
        lines.append(f"超出 {len(text)-limit} 字符。暂停提交。先去重，仍放不下时向用户建议按乐句切分视频时长，确认前不拆单。")
    current = shots(text)
    lines.append(f"共 {len(current)} 镜。仍须逐镜核内容、逐句核节奏、全片核编排。")
    if baseline is not None:
        before = shots(baseline)
        if not 0 < pairs <= min(len(before), len(current)):
            raise ValueError("比较镜数超出有效范围")
        for j, label in enumerate(LABELS):
            old = [row[j] for row in before[:pairs]]
            new = [row[j] for row in current[:pairs]]
            flags = [str(i) for i, (a, b) in enumerate(zip(old, new), 1) if 3*b <= 2*a]
            lines.append(f"{label}每镜平均字符 {sum(old)/pairs:.1f} → {sum(new)/pairs:.1f}，"
                         f"显著缩短的镜号 {'、'.join(flags) or '无'}")
            if flags:
                code = max(code, 1)
        if code == 1:
            lines.append("复核缩短镜头。若靠删减必要信息才未超限，恢复完整稿再计数，必要时先向用户建议切分时长。")
    return code, lines


def read_text(path):
    # Keep CRLF and the last newline if they are part of the submitted string.
    return path.read_bytes().decode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--pairs", type=int)
    args = parser.parse_args()
    try:
        code, lines = review(read_text(args.video), args.limit,
                             read_text(args.baseline) if args.baseline else None, args.pairs)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(*lines, sep="\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
