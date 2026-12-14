#!/usr/bin/env python3
"""Recover a recorded edit handoff and verify its source versions through Studio."""
import argparse
from functools import partial
import json
from pathlib import Path
import sys
import subprocess

# Use the same fixed-revision reader and review format as the recording director.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "verdantflare-director-drama/scripts"))
from trace_sequence import trace
from check_edit import frame, rate
from check_package import digest, source_clock
from project_review import file_id, locate_document, recorded_events
from sync_review import open_project, read_file

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "verdantflare-atomic-video/scripts"))
from video_client import call_mcp_tool, load_mcp_config


def listed_source_tasks(call, project, wanted):
    found = set()
    offset = 0
    while wanted - found:
        page = call("video.list", {"project_id": project, "offset": offset, "limit": 100})["tasks"]
        ids = {item["task_id"] for item in page}
        if not ids - found:
            break
        found.update(ids)
        if len(page) < 100:
            break
        offset += len(page)
    return found


def reopen(call, project, revision, event_id, binding=None, media_dir=None, ffprobe="ffprobe"):
    book_at = open_project(call, file_id(project), file_id(revision))
    book = locate_document(book_at["manifest"]["files"], binding)
    if not book:
        raise ValueError("review document missing")
    document = read_file(call, book_at, book, "text")
    events, _ = recorded_events(document["text"])
    record = events[event_id]
    lines = record.splitlines()
    if lines[0] != f"### {event_id} · implementation":
        raise ValueError("expected an edit handoff implementation record")
    label = "> 供剪辑恢复的时间线与固定来源"
    if lines.count(label) != 1:
        raise ValueError("expected one edit handoff in the selected record")
    packed = lines[lines.index(label) + 1]
    if not packed.startswith("> {"):
        raise ValueError("missing edit handoff JSON")
    handoff = json.loads(packed[2:])
    if handoff["project_id"] != project:
        raise ValueError("edit handoff belongs to a different project")
    base = open_project(call, project, file_id(handoff["source_revision"]))
    files = {f["file_id"]: f for f in base["manifest"]["files"]}
    for item in handoff["source_files"].values():
        actual = files[item["file_id"]]
        version = read_file(call, base, actual, "metadata")["version"]
        if actual["content_ref"] != item["content_ref"] or (version["sha256"], version["size"]) != (item["sha256"], item["size"]):
            raise ValueError(f"fixed project file differs: {item['file_id']}")
    takes = handoff["source_takes"]
    listed = None
    for name, item in takes.items():
        original = call("video.result", {"video_task_id": item["source_task"]})
        # Older provider receipts omit project_id. In that case establish
        # ownership from the project's filtered task list before following delivery.
        if original.get("project_id") is None:
            if listed is None:
                listed = listed_source_tasks(call, project, {t["source_task"] for t in takes.values()})
            owned = item["source_task"] in listed
        else:
            owned = original["project_id"] == project
        if not owned or original["video_task_id"] != item["source_task"]:
            raise ValueError(f"{name}: original task differs from the handoff")
        delivery = item["delivery"]
        if delivery == item["source_task"]:
            result = original
        else:
            if (original.get("delivery") or {}).get("regenerate_2k_task_id") != delivery:
                raise ValueError(f"{name}: delivery is not linked to the original task")
            result = call("video.result", {"video_task_id": delivery})
        if (result.get("project_id") not in (None, project) or result["video_task_id"] != delivery or
                result["status"] != "succeeded" or result["media"]["sha256"] != item["sha256"]):
            raise ValueError(f"{name}: delivery project, task, status or digest differs")
        media = result["media"]
        if "frames" in media and frame(media["frames"], "delivery frames") != frame(item["frames"], "take length"):
            raise ValueError(f"{name}: delivery frame count differs from the recorded take")
        if "frame_rate" in media and rate(str(media["frame_rate"]), "source fps") != rate(handoff["edl"]["fps"], "edit fps"):
            raise ValueError(f"{name}: source frame rate differs from the same-rate edit")
    edit = handoff["edl"]
    authorities = set(handoff["source_files"]) | set(takes)
    if set(handoff["source_files"]) & set(takes):
        raise ValueError("a source name resolves to both a project file and a take")
    if set(edit["edit"]) & authorities:
        raise ValueError("a source name is also used as a sequence")
    used_ends = {}
    for name, seq in edit["edit"].items():
        start = frame(seq["master_first"], "master_first")
        length = sum(frame(part[2], "segment length") for part in seq["segments"])
        for span in trace(edit, name, start, start + length)["segments"]:
            take = span["take"]
            if take not in authorities:
                raise ValueError(f"{take}: source version missing from the edit handoff")
            used_ends[take] = max(used_ends.get(take, 0), span["source_frames"][1])
            if take in takes and span["source_frames"][1] > frame(takes[take]["frames"], "take length"):
                raise ValueError(f"{take}: source frames outside the recorded take")
    if media_dir is not None:
        root = Path(media_dir).resolve()
        for take, end in used_ends.items():
            member = Path(edit["source"][take])
            path = (root / member).resolve()
            if member.is_absolute() or not path.is_relative_to(root):
                raise ValueError(f"{take}: invalid media path")
            fixed = takes[take] if take in takes else handoff["source_files"][take]
            if digest(path) != fixed["sha256"]:
                raise ValueError(f"{take}: local media differs from Studio version")
            fps, count = source_clock(path, ffprobe)
            if fps != rate(edit["fps"], "edit fps"):
                raise ValueError(f"{take}: source frame rate differs from the same-rate edit")
            if take in takes and count != frame(fixed["frames"], "take length"):
                raise ValueError(f"{take}: actual frame count differs from the recorded take")
            if end > count:
                raise ValueError(f"{take}: source frames outside the fixed media")
    return handoff


def affected_picture_ranges(handoff, source, first, end):
    """Find every use of a fixed source interval in the verified same-rate picture edit."""
    takes = handoff["source_takes"]
    files = handoff["source_files"]
    first, end = frame(first, "source first"), frame(end, "source end")
    if first >= end:
        raise ValueError("empty source interval")
    if source in takes:
        fixed = takes[source]
        if end > frame(fixed["frames"], "take length"):
            raise ValueError("requested frames exceed the recorded take")
        matches = {name for name, item in takes.items() if item["delivery"] == fixed["delivery"]}
    elif source in files:
        fixed = files[source]
        matches = {name for name, item in files.items() if item["file_id"] == fixed["file_id"]
                   and item["content_ref"] == fixed["content_ref"]}
    else:
        raise ValueError(f"{source}: unknown fixed source")
    edit = handoff["edl"]
    uses = []
    for name, seq in edit["edit"].items():
        origin = seq["master_first"]
        stop = origin + sum(part[2] for part in seq["segments"])
        for span in trace(edit, name, origin, stop)["segments"]:
            if span["take"] not in matches:
                continue
            start, finish = span["source_frames"]
            lo, hi = max(first, start), min(end, finish)
            if lo < hi:
                master = span["master"][0] + lo - start
                uses.append({"sequence": name, "take": span["take"], "source_frames": [lo, hi],
                             "master_frames": [master, master + hi - lo],
                             "path": [step["sequence"] for step in span["path"]]})
    return {"scope": "picture_segments", "project_id": handoff["project_id"],
            "source_revision": handoff["source_revision"], "fps": edit["fps"],
            "source": source, "fixed_source": fixed, "source_frames": [first, end], "uses": uses}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    parser.add_argument("revision")
    parser.add_argument("event")
    parser.add_argument("--binding")
    parser.add_argument("--media-dir", type=Path, help="Verify downloaded video sources against Studio and their presentation frames")
    parser.add_argument("--ffprobe", default="ffprobe")
    parser.add_argument("--affected-source", metavar="SOURCE", help="Find uses of this fixed picture source")
    parser.add_argument("--source-range", nargs=2, type=int, metavar=("FIRST", "END"),
                        help="Source frames [FIRST, END) to locate in every sequence")
    args = parser.parse_args()
    if (args.affected_source is None) != (args.source_range is None):
        parser.error("--affected-source and --source-range must be used together")
    try:
        handoff = reopen(partial(call_mcp_tool, load_mcp_config()), args.project, args.revision, args.event, args.binding, args.media_dir, args.ffprobe)
        if args.affected_source is not None:
            handoff = affected_picture_ranges(handoff, args.affected_source, *args.source_range)
            handoff["review_revision"] = args.revision
            handoff["handoff_event"] = args.event
    except (ValueError, KeyError, IndexError, TypeError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(handoff, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
