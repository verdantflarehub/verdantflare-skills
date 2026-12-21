"""Join Route D segment membership to the immutable 2.B2 sampling log."""
import argparse
from collections import Counter
import json
from pathlib import Path


def coverage(samples, index=None):
    kept = [r for r in samples if "index" in r]
    if index is not None:
        ids = [f["frame_id"] for f in index["frames"]]
        if ids != [f"src_{r['frame']:05d}" for r in kept]:
            raise ValueError("Source frame order differs from the submitted revision")
        models = {}
        for row in index["segments"]:
            model = models.setdefault(row["model"], set())
            indices = set(row["indices"])
            if model & indices or len(indices) != len(row["indices"]) or not indices <= set(range(len(ids))):
                raise ValueError("Overlapping or invalid segment membership")
            model.update(indices)
        registered = Counter(i for model in models.values() for i in model)
        largest = models[index["largest_model"]]
        primary, = [set(r["indices"]) for r in index["segments"] if r["primary"]]
    result = {}
    for zone in ["living", "balcony", "A", "B", "all"]:
        group = [r for r in samples if zone == "all" or r["area"] == zone]
        sent = {r["index"] for r in group if "index" in r}
        row = dict(sampled=len(group), sent=len(sent),
                   excluded=[r["frame"] for r in group if "index" not in r],
                   union=None, largest_model=None, longest_in_largest=None,
                   duplicated=None, unregistered=None)
        if index is not None:
            row.update(union=len(sent & registered.keys()), largest_model=len(sent & largest),
                       longest_in_largest=len(sent & primary),
                       duplicated=[kept[i]["frame"] for i in sorted(sent) if registered[i] > 1],
                       unregistered=[kept[i]["frame"] for i in sorted(sent - registered.keys())])
        result[zone] = row
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("samples", type=Path)
    parser.add_argument("--index", type=Path)
    args = parser.parse_args()
    print(json.dumps(coverage(json.loads(args.samples.read_bytes()),
                              json.loads(args.index.read_bytes()) if args.index else None), indent=2))
