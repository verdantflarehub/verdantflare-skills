#!/usr/bin/env python3
"""Read the original Studio review entries attached to a fixed Project file."""
import argparse
from functools import partial
import json
import re
import subprocess

from project_review import file_id, locate_document, prior_decision, recorded_events
from sync_review import call_client, open_project, read_file


def history(call, project, material_id, material_revision, review_revision=None, binding=None):
    file_id(project)
    file_id(material_id)
    file_id(material_revision)
    material_at = open_project(call, project, material_revision)
    book_at = open_project(call, project, review_revision)
    material = next((f for f in material_at["manifest"]["files"] if f["file_id"] == material_id), None)
    if material is None:
        raise ValueError("material absent from its specified project revision")
    version = read_file(call, material_at, material, "metadata")["version"]
    book = locate_document(book_at["manifest"]["files"], binding)
    if book is None:
        raise ValueError("project review document missing")
    document = read_file(call, book_at, book, "text")
    events, incomplete = recorded_events(document["text"])
    snapshots = {s["revision_id"]: s for s in (material_at, book_at)}
    matches = {}
    predecessors = {}
    corrections = {}

    def binds_material(body):
        for line in body.splitlines():
            match = re.fullmatch(r"- ([a-f0-9-]{36}) / ([a-f0-9-]{36}) / ([a-f0-9]{64})", line)
            if not match or (match[2], match[3]) != (material_id, version["sha256"]):
                continue
            revision = file_id(match[1])
            if revision not in snapshots:
                snapshots[revision] = open_project(call, project, revision)
            files = snapshots[revision]["manifest"]["files"]
            if any(f["file_id"] == material_id and f["content_ref"] == material["content_ref"] for f in files):
                return True
        return False

    for event_id, body in events.items():
        bound = binds_material(body)
        prior = prior_decision(event_id, body)
        if prior:
            predecessors[event_id] = prior
            corrections.setdefault(prior, []).append(event_id)
        if bound or prior in matches:
            matches[event_id] = {"event_id": event_id, "fixed_material": bound, "record": body}
    # Corrections refer to earlier entries in this immutable review revision.
    # Trace their sources without following sibling corrections on other takes.
    ancestors = set()
    for event_id, prior in reversed(predecessors.items()):
        if event_id in matches or event_id in ancestors:
            ancestors.add(prior)
    prior_records = [{"event_id": key, "record": body} for key, body in events.items()
                     if key in ancestors and key not in matches]
    for row in [*matches.values(), *prior_records]:
        heading = row["record"].partition("\n")[0]
        row["kind"] = heading.removeprefix(f"### {row['event_id']} · ")
        row["superseded_by"] = [key for key in corrections.get(row["event_id"], [])
                                if key in matches or key in ancestors]
    legacy_notes = [
        {"event_id": key, "kind": "implementation", "record": body}
        for key, body in incomplete.items()
        if body and body.startswith(f"### {key} · implementation\n") and binds_material(body)
    ]
    return {"project_id": project, "material_file_id": material_id, "material_revision_id": material_revision,
            "content_ref": material["content_ref"], "material_sha256": version["sha256"],
            "review_file_id": book["file_id"], "review_revision_id": book_at["revision_id"],
            "review_sha256": document["version"]["sha256"], "records": list(matches.values()),
            "prior_records": prior_records,
            "incomplete_events": list(incomplete), "legacy_implementation_notes": legacy_notes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_id")
    parser.add_argument("material_id")
    parser.add_argument("material_revision")
    parser.add_argument("--review-revision")
    parser.add_argument("--binding")
    parser.add_argument("--client", default="studio-workspace")
    args = parser.parse_args()
    try:
        result = history(partial(call_client, args.client), args.project_id, args.material_id,
                         args.material_revision, args.review_revision, args.binding)
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
