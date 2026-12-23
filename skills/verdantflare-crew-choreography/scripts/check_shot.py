"""Validate a local choreography draft. Requires PyYAML. Never submits media."""

import argparse
import json
import math
from pathlib import Path

import yaml

FIELDS = ("人物与队形", "动作秒点", "动态运镜", "光束与肤质")


class UniqueKeys(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError(f"第 {node.start_mark.line+1} 行附近有重复字段")
        return result


def require_text(obj, keys, label):
    for key in keys:
        if not isinstance(obj.get(key), str) or not obj[key].strip():
            raise ValueError(f"{label} 缺少文字 {key}")


def span(values, start, label):
    a, b = values
    if type(a) is not int or type(b) is not int or a != start or b <= a:
        raise ValueError(f"{label} 帧段不连续或无效 {values}")
    return b


def validate(data, fps, total, baseline=None):
    if type(fps) is not int or fps <= 0 or type(total) is not int or total <= 0:
        raise ValueError("帧率与总帧数须为正整数")
    for field in ("project", "episode", "storyboard", "scene", "cast", "shots"):
        if not data.get(field):
            raise ValueError(f"缺少 {field}")
    shots = data["shots"]
    ids = [s["shot_id"] for s in shots]
    if len(set(ids)) != len(ids) or ids != data["shot_group"]["shot_ids"]:
        raise ValueError("镜号重复或与镜头组不符")
    if baseline is not None and not 0 < len(baseline) <= len(shots):
        raise ValueError("原稿对照范围错误")
    end, beats, flags = 0, set(), []
    for i, shot in enumerate(shots):
        label = shot["shot_id"]
        require_text(shot, ("shot_id", "title"), str(i+1))
        start = end
        end = span(shot["master_frames"], start, label)
        require_text(shot["prompt"], FIELDS, label)
        if baseline is not None and i < len(baseline):
            require_text(baseline[i], FIELDS, label)
            for key in FIELDS:
                if 3 * len(shot["prompt"][key]) <= 2 * len(baseline[i][key]):
                    flags.append(f"{label} {key} 较参考缩短至少三分之一")
        director = shot["director"]
        if type(director["continuous_shot"]) is not bool:
            raise ValueError(f"{label} 缺少连续镜头标记")
        for key in ("subject", "environment", "scene"):
            if not director.get(key):
                raise ValueError(f"{label} 缺少 {key}")
        local = 0
        for beat in director["beats"]:
            require_text(beat, ("beat_id", "action", "lighting"), label)
            bid = beat["beat_id"]
            if bid in beats:
                raise ValueError(f"节拍标识重复 {bid}")
            beats.add(bid)
            local = span(beat["frames"], local, bid)
            if len(beat["time"]) != 2 or any(
                type(t) not in (float, int) or not math.isfinite(t) or abs(t - f/fps) > .000501
                for t, f in zip(beat["time"], beat["frames"])
            ):
                raise ValueError(f"{bid} 镜内秒与帧不符")
            require_text(beat["camera"], ("framing", "angle", "movement"), bid)
            dance = beat["dance"]
            require_text(dance, ("formation", "support", "accent", "handoff"), bid)
            people = dance["performers"]
            if (not isinstance(people, list) or not people or len(set(people)) != len(people)
                    or not set(people).issubset(data["cast"])):
                raise ValueError(f"{bid} 舞者标识错误")
        if local != end - start:
            raise ValueError(f"{label} 节拍未覆盖整镜")
    if end != total:
        raise ValueError("正片总帧数不符")
    return len(beats), flags


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--fps", required=True, type=int)
    p.add_argument("--frames", required=True, type=int)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--baseline", type=Path, help="从首镜对应的详细原始拍表 JSON")
    source.add_argument("--original", action="store_true", help="仅限无可比旧段的新编作品")
    source.add_argument("--takes", type=Path, help="对照多镜舞台稿的原始分条文字目录，检查原曲与素材时钟")
    p.add_argument("--performance", action="store_true", help="与 --takes 同用，核全员表演及反应口令")
    args = p.parse_args()
    if args.performance and not args.takes:
        p.error("--performance 需要 --takes 对照独立正文")
    try:
        data = yaml.load(args.file.read_text("utf-8"), Loader=UniqueKeys)
        old = json.loads(args.baseline.read_text("utf-8"))["shots"] if args.baseline else None
        count, flags = validate(data, args.fps, args.frames, old)
        if args.takes:
            from stage_cues import verify_takes
            report = verify_takes(data, args.takes, args.fps, args.frames)
            if args.performance:
                from stage_cues import verify_performance
                report.update(verify_performance(data))
            print(json.dumps(report, ensure_ascii=False))
            print("已核对分条文字与设计时点。频谱起音不证明动作踩准重音。")
            return 0
    except (OSError, yaml.YAMLError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        p.error(str(exc))
    print(f"{len(data['shots'])} 镜，{count} 拍，{args.frames} 帧。"
          f"对照 {len(old or [])} 镜。仅核结构、时间和篇幅，语义与衔接仍需复核。")
    for item in flags:
        print(item)
    return int(bool(flags))


if __name__ == "__main__":
    raise SystemExit(main())
