#!/usr/bin/env python3
"""Map observed source events into the sampled frames of a constant-speed edit."""
import argparse
from fractions import Fraction
import json
from math import ceil
from pathlib import Path


def frame(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(f"{name}: expected a nonnegative integer frame")
    return value


def rate(value, name):
    if type(value) not in (str, int):
        raise ValueError(f"{name}: supply an integer or rational string")
    result = Fraction(value)
    if result <= 0:
        raise ValueError(f"{name}: expected positive rate")
    return result


def check_edit(edit):
    """Intervals are half-open. Sample source at the left edge of each output frame."""
    timeline_fps = rate(edit["timeline_fps"], "timeline_fps")
    required = edit["required_events"]
    if not isinstance(required, list) or len(required) != len(set(required)):
        raise ValueError("required_events: expected unique IDs in story order")
    visible = {}
    cuts = []
    cursor = 0
    for shot in edit["cuts"]:
        name = shot["source"]
        start = frame(shot["in"], "in")
        end = frame(shot["out"], "out")
        if not start < end <= frame(shot["source_frames"], "source_frames"):
            raise ValueError(f"{name}: source interval out of bounds")
        step = rate(shot["source_fps"], "source_fps") * rate(shot["speed"], "speed") / timeline_fps
        count = ceil((end - start) / step)
        for event_id, interval in shot["events"].items():
            first, last = (frame(n, event_id) for n in interval)
            if not start <= first < last <= end:
                raise ValueError(f"{name}/{event_id}: event outside adopted range")
            lo, hi = ceil((first - start) / step), ceil((last - start) / step)
            minimum = edit.get("min_visible_frames", {}).get(event_id, 1)
            if type(minimum) is not int or minimum < 1:
                raise ValueError(f"{event_id}: invalid minimum visible frames")
            if hi - lo < minimum:
                raise ValueError(f"{name}/{event_id}: insufficient sampled output frames")
            if event_id in visible:
                raise ValueError(f"{event_id}: duplicate event; identify separate occurrences")
            visible[event_id] = [cursor + lo, cursor + hi]
        cuts.append({"source": name, "source_range": [start, end],
                     "timeline_range": [cursor, cursor + count]})
        cursor += count
    if not cuts:
        raise ValueError("empty timeline")
    for index, event_id in enumerate(required):
        if event_id not in visible:
            raise ValueError(f"{event_id}: required event missing from edit")
        if index and visible[required[index - 1]][0] > visible[event_id][0]:
            raise ValueError(f"{event_id}: story order reversed")
    return {"cuts": cuts, "events": visible, "timeline_frames": cursor}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edit", type=Path)
    args = parser.parse_args()
    try:
        result = check_edit(json.loads(args.edit.read_text(encoding="utf-8")))
    except (ValueError, KeyError, TypeError, ZeroDivisionError, OSError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
