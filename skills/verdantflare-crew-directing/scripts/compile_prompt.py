#!/usr/bin/env python3
"""Compile shot intent against actual request references. No generation or network calls."""
import argparse
import json
from pathlib import Path
import re

GROUPS = (("image", "images", "Image"), ("video", "videos", "Video"), ("audio", "audios", "Audio"))


def compile_prompt(shot, request, preflight, imports, scene_index=None):
    request = request.get("arguments", request)
    h3 = request["route"] in {"h3-fasth3", "h3-singularity"} and request["model"] == "minimax-h3-ref2va"
    if not h3 and (request["route"], request["model"]) != ("fal", "bytedance-seedance-2.0-reference-to-video"):
        raise ValueError("no verified dialect for this route/model")
    refs = shot["references"]
    if scene_index is not None or "book_sha256" in shot:
        if scene_index is None or scene_index["book_sha256"] != shot.get("book_sha256"):
            raise ValueError("review book version differs from this shot")
        entry = scene_index["shots"][shot["id"]]
        if scene_index.get("version") != 2 or "actors" not in entry:
            raise ValueError("rebuild the scene reference index before compiling a production shot")
        for name, actor in entry["actors"].items():
            if set(actor.get("views", {})) != {"front", "side", "back"}:
                raise ValueError(f"{name}: front, side and back views required")
        expected = entry["references"]
        bound = [r for r in refs if "asset_id" in r]
        if (len(bound) != len(expected) or {r["asset_id"] for r in bound} != set(expected)
                or any(r["kind"] != "image" for r in bound)):
            raise ValueError("missing or unexpected scene reference")
        for ref in bound:
            if ref["sha256"] != expected[ref["asset_id"]]["sha256"]:
                raise ValueError("scene reference differs from the reviewed shot")
    by_import = {row["artifact_id"]: row["sha256"] for row in imports}
    if len(by_import) != len(imports):
        raise ValueError("ambiguous import records")
    definitions = []
    retentions = []
    count = 0
    mapping = preflight.get("reference_mapping", [])
    used_tags = set()
    for kind, plural, native in GROUPS:
        expected = [r for r in refs if r["kind"] == kind]
        actual = request["references"].get(plural, [])
        if len(expected) != len(actual):
            raise ValueError(f"{kind}: missing or extra reference")
        for i, (spec, received) in enumerate(zip(expected, actual), 1):
            if not all(spec.get(k) and spec[k] == received.get(k) for k in ("artifact_id", "purpose")):
                raise ValueError(f"{kind} {i}: reference purpose or order changed")
            if not re.fullmatch(r"[a-f0-9]{64}", spec["sha256"]) or by_import.get(spec["artifact_id"]) != spec["sha256"]:
                raise ValueError(f"{kind} {i}: imported content digest changed")
            if h3:
                mapped = [row for row in mapping if row.get("artifact_id") == spec["artifact_id"]]
                tags = [row["tag"] for row in mapped]
                # A video may also supply its embedded audio, numbered by the service.
                media_type = "Picture" if kind == "image" else native
                primary = f"<{media_type} {i}>"
                if kind == "audio":
                    primary_ok = len(tags) == 1 and bool(re.fullmatch(r"<Audio [1-9][0-9]*>", tags[0]))
                elif kind == "video":
                    primary_ok = primary in tags and all(t == primary or re.fullmatch(r"<Audio [1-9][0-9]*>", t) for t in tags)
                else:
                    primary_ok = tags == [primary]
                if not primary_ok or len(set(tags)) != len(tags) or used_tags.intersection(tags):
                    raise ValueError(f"{kind} {i}: preflight tag does not match this reference")
                if any(row.get("purpose", spec["purpose"]) != spec["purpose"] for row in mapped):
                    raise ValueError(f"{kind} {i}: preflight purpose changed")
                used_tags.update(tags)
                tag = " / ".join(tags)
            else:
                tag = f"@{native}{i}"
            definitions.append(f"{tag} {spec['purpose']}")
            retentions.append(f"{tag} {spec['retain']}")
            count += 1
    if not count or count != len(refs):
        raise ValueError("reference missing or unsupported media kind")
    if h3 and {item["artifact_id"] for item in mapping} != {item["artifact_id"] for item in refs}:
        raise ValueError("preflight and request reference identities differ")
    if not isinstance(shot["beats"], list) or not shot["beats"]:
        raise ValueError("ordered shot beats required")
    detail = "\n".join(shot["beats"] + shot.get("styles", []))
    sections = [("subject_definitions", "\n".join(definitions)), ("summary", shot["summary"]),
                ("retention_analysis", "\n".join(retentions)), ("detailed_description", detail),
                ("overall_soundscape", shot["sound"]), ("non_diegetic_music", shot["music"])]
    if not all(isinstance(value, str) and value.strip() for _, value in sections):
        raise ValueError("incomplete shot intent")
    if h3:
        return "\n".join(f"{key}:\n{value}" for key, value in sections)
    return "\n".join([shot["summary"], *definitions, *retentions, detail, shot["sound"], shot["music"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("shot", "request", "preflight", "imports"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--scene-index", type=Path)
    args = parser.parse_args()
    try:
        records = [json.loads(p.read_text(encoding="utf-8")) for p in (args.shot, args.request, args.preflight, args.imports)]
        index = json.loads(args.scene_index.read_bytes()) if args.scene_index else None
        print(compile_prompt(*records, scene_index=index))
    except (ValueError, KeyError, OSError, TypeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
