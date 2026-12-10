"""Compile observed take ranges into a scene report for the director and editor."""
import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected a nonempty label")
    return value


def source_digest(root, relative):
    path = (root / text(relative)).resolve()
    if Path(relative).is_absolute() or root.resolve() not in path.parents:
        raise ValueError("source must be inside the material folder")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def report(book, root):
    scene = text(book["scene"])
    revision = text(book["script_revision"])
    beats = book["beats"]
    if not isinstance(beats, dict) or not beats:
        raise ValueError("list the required script beats")
    coverage = {text(key): {"required": text(description), "seen": [], "notes": []}
                for key, description in beats.items()}
    clips = {}
    reviewed = set()
    digests = {}
    for take in book["takes"]:
        shot, number = text(take["shot"]), text(take["take"])
        identity = (shot, number)
        if identity in reviewed:
            raise ValueError(f"duplicate shot and take: {identity}")
        reviewed.add(identity)
        path = text(take["source"])
        if path not in digests:
            digests[path] = source_digest(root, path)
        if digests[path] != take["sha256"]:
            raise ValueError(f"{shot}/{number}: source revision changed; review the new take")
        count = take["frames"]
        fps = Fraction(str(take["fps"]))
        if type(count) is not int or count <= 0 or fps <= 0:
            raise ValueError("positive source frame count and frame rate required")
        for item in take["observations"]:
            key, beat = text(item["id"]), item["beat"]
            if key in clips or beat not in coverage:
                raise ValueError("duplicate observation or unknown beat")
            start, end = item["range"]
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= count:
                raise ValueError(f"{key}: invalid source frame range")
            status = item["status"]
            if status not in {"seen", "missed", "unclear"}:
                raise ValueError(f"{key}: unknown observation status")
            clip = {"id": key, "shot": shot, "take": number, "source": path, "sha256": digests[path],
                    "fps": str(fps), "range": [start, end], "status": status, "note": text(item["note"])}
            for side in ("entry", "exit"):
                states = item.get(side, {})
                if not isinstance(states, dict):
                    raise ValueError(f"{key}: invalid {side} state")
                clip[side] = {text(k): text(v) for k, v in states.items()}
            clips[key] = clip
            coverage[beat]["seen" if status == "seen" else "notes"].append(key)
    joins = []
    for cut in book.get("joins", []):
        left = clips[cut["from"]]
        right = clips[cut["to"]] if cut.get("to") is not None else None
        fields = cut["match"]
        if not isinstance(fields, list) or not fields or len(set(fields)) != len(fields):
            raise ValueError("name distinct continuity dimensions for the cut")
        conflicts, unknown = [], []
        for field in fields:
            text(field)
            if right is None or field not in left["exit"] or field not in right["entry"]:
                unknown.append(field)
            elif left["exit"][field] != right["entry"][field]:
                conflicts.append(field)
        usable = right is not None and left["status"] == right["status"] == "seen" and not (unknown or conflicts)
        joins.append({"from": left["id"], "to": right["id"] if right else None, "trial_cut": usable,
                      "conflicts": conflicts, "unknown": unknown,
                      "pickup": {"observation": left["id"], "source_frame": left["range"][1] - 1,
                                 "state": left["exit"]} if left["status"] == "seen" else None})
    return {"scene": scene, "script_revision": revision, "coverage": coverage, "observations": clips,
            "missing_beats": [k for k, evidence in coverage.items() if not evidence["seen"]], "joins": joins}


def markdown(result):
    lines = [f"# {result['scene']} · 场记交接", "", f"剧本修订　{result['script_revision']}", "", "## 1. 必拍覆盖", ""]
    for beat in result["coverage"].values():
        status = "有覆盖" if beat["seen"] else "待补"
        lines.append(f"- {status} · {beat['required']}")
        for key in beat["seen"] + beat["notes"]:
            clip = result["observations"][key]
            start, end = clip["range"]
            lines.append(f"  - {clip['shot']} / {clip['take']} · {clip['source']} "
                         f"[{start}, {end}) @ {clip['fps']} fps · {clip['note']}（{key}）")
    lines.extend(["", "## 2. 试接与补拍", ""])
    for cut in result["joins"]:
        state = "可交剪辑试接" if cut["trial_cut"] else "接点待核"
        lines.append(f"- {cut['from']} → {cut['to'] or '待补条次'} · {state}")
        if cut["conflicts"]:
            lines.append("  - 状态冲突　" + "、".join(cut["conflicts"]))
        if cut["unknown"]:
            lines.append("  - 待核维度　" + "、".join(cut["unknown"]))
        pickup = cut["pickup"]
        if pickup:
            known = "、".join(f"{key}={value}" for key, value in pickup["state"].items())
            lines.append(f"  - 补拍依据　{pickup['observation']} 源帧 {pickup['source_frame']} · {known or '状态待核'}")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("book", type=Path)
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    args = parser.parse_args()
    try:
        result = report(json.loads(args.book.read_text(encoding="utf-8")), args.book.parent)
    except (OSError, ValueError, ZeroDivisionError, KeyError, TypeError) as exc:
        parser.exit(1, f"场记输入有误：{exc}\n")
    if args.format == "markdown":
        print(markdown(result))
    else:
        json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
        print()


if __name__ == "__main__":
    main()
