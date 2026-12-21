"""Plan complete dance prompts and an edit list. No generation or media access."""

import argparse
import json
from pathlib import Path

from dance_prompt import frame_at, native_prompt, render_shot, timestamp


def segment(score, limits):
    fps, limit, low, high, step = (
        limits[k] for k in ("fps", "limit", "min_seconds", "max_seconds", "step_seconds"))
    if any(type(n) is not int or n < 1 for n in (fps, limit, low, high, step)) or high < low:
        raise ValueError("请核对帧率、字数上限和渠道时长范围及步进")
    native_prompt(score, fps)  # Check the entire source clock before partitioning.
    shots, entries = score["shots"], limits["entries"]
    if not isinstance(entries, dict) or "1" not in entries:
        raise ValueError("首条也须提供第一镜的入场路径")
    for key, entry in entries.items():
        if key not in {str(i) for i in range(1, len(shots)+1)}:
            raise ValueError(f"开段镜号无效 {key}")
        if (type(entry["seconds"]) is not int or not 1 <= entry["seconds"] <= 3
                or not isinstance(entry["route"], str) or not entry["route"].strip()):
            raise ValueError(f"镜 {key} 须写一至三秒过渡与入场路径")

    bounds = [0] + [frame_at(s["end_ms"], fps) for s in shots]
    cast = "、".join(score["cast"])
    # Only use director-marked phrase boundaries. Prefer fewer clips, then longer first.
    best = {len(shots): []}
    for i in sorted((int(key)-1 for key in entries), reverse=True):
        entry = entries[str(i+1)]
        lead = fps * (1 + entry["seconds"])
        for j in sorted(best, reverse=True):
            end = lead + bounds[j] - bounds[i]
            steps = max(0, (end - low*fps + step*fps - 1) // (step*fps))
            duration = low + steps * step
            if duration > high:
                continue
            raw = duration * fps
            header = (
                f"母稿第{i+1:02}镜起，本条{duration}秒，每秒{fps}帧。以下秒点与帧号均为条内时间，镜间连续。\n"
                f"0.000–1.000 秒 F0–F{fps-1}　首帧起全员正脸全身同框定帧一秒。"
                f"全员为{cast}。沿用同一首图站序、人脸、发型、服装和场景。"
                "身体正对镜头，正脸无遮挡，头顶到鞋底完整留边。人物静止，正面固定全景，光位曝光不变，不切镜。\n"
                f"1.000–{timestamp(lead, fps)} 秒 F{fps}–F{lead-1}　过渡。{entry['route']}\n"
                f"正片 F{lead}–F{end-1}，从原曲 F{bounds[i]} 接拍，准备不占原曲拍数。")
            if end < raw:
                header += f"\nF{end}–F{raw-1} 仅延持末姿和光位，供剪辑裁去。"
            body = [render_shot(shots[k], k+1, fps, lead-bounds[i]) for k in range(i, j)]
            text = "\n\n".join([header, score["native_rules"], *body])
            if len(text) > limit or (i in best and len(best[i]) <= len(best[j])+1):
                continue
            part = dict(shots=[i+1, j], seconds=duration, chars=len(text), hold=[0, fps],
                        transition=[fps, lead], take=[lead, end], trim_tail=[end, raw],
                        master=[bounds[i], bounds[j]], prompt=text)
            best[i] = [part, *best[j]]
    if 0 not in best:
        raise ValueError("没有满足字数和时长的安全切分。保留全文，核对限制并补充可接续的乐句边界。")
    return best[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("score", "limits", "output"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    try:
        score = json.loads(args.score.read_text("utf-8"))
        limits = json.loads(args.limits.read_text("utf-8"))
        parts = segment(score, limits)
        args.output.mkdir()
        for n, part in enumerate(parts, 1):
            part["file"] = f"{n:02}.txt"
            (args.output / part["file"]).write_bytes(part.pop("prompt").encode("utf-8"))
        manifest = dict(fps=limits["fps"], frames="含首不含尾，镜号含首尾", parts=parts)
        (args.output / "edit.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                               encoding="utf-8")
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
