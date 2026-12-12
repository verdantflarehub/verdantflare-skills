#!/usr/bin/env python3
"""Trace a master-frame range through same-rate nested rough cuts to source frames."""
import argparse
import json
from pathlib import Path

from check_edit import frame, rate


def trace(edit, sequence, first, end):
    fps = rate(edit["fps"], "fps")
    sequences = edit["edit"]
    sources = edit["source"]
    origin = frame(sequences[sequence]["master_first"], "master_first")
    first = frame(first, "first frame")
    end = frame(end, "end frame")
    if not origin <= first < end:
        raise ValueError("requested master interval is empty or precedes the sequence")
    rows = []

    def visit(name, start, stop, master, parents, ancestry):
        if name in ancestry:
            raise ValueError(f"nested edit cycle at {name}")
        if name not in sequences:
            if name not in sources:
                raise ValueError(f"missing source {name}")
            rows.append({"master": [master, master + stop - start], "path": parents,
                         "take": name, "source_frames": [start, stop]})
            return
        cursor = 0
        for child, offset, length, framing in sequences[name]["segments"]:
            frame(offset, "source start")
            if not frame(length, "segment length"):
                raise ValueError(f"empty segment in {name}")
            low, high = max(cursor, start), min(cursor + length, stop)
            if low < high:
                step = {"sequence": name, "frames": [low, high], "framing": framing}
                visit(child, offset + low - cursor, offset + high - cursor, master + low - start,
                      parents + [step], ancestry | {name})
            cursor += length
        if stop > cursor:
            raise ValueError(f"requested frames exceed the recorded sequence {name}")

    visit(sequence, first - origin, end - origin, first, [], set())
    return {"fps": str(fps), "sequence": sequence, "master": [first, end], "segments": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edl", type=Path)
    parser.add_argument("sequence")
    parser.add_argument("first", type=int)
    parser.add_argument("end", type=int)
    args = parser.parse_args()
    try:
        result = trace(json.loads(args.edl.read_bytes()), args.sequence, args.first, args.end)
    except (OSError, KeyError, ValueError, TypeError, ZeroDivisionError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
