#!/usr/bin/env python3
"""Persist one review event through the installed Studio client; safe to resume."""
import argparse
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
import uuid

from project_review import file_id, locate_document, prepare, render_event


def new_commit_id():
    value = (int(time.time() * 1000) << 80) | (7 << 76) | (secrets.randbits(12) << 64)
    return str(uuid.UUID(int=value | (2 << 62) | secrets.randbits(62)))


def persist(path, request):
    # Publish a complete file without replacing another worker's winning request.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as draft:
        tmp = Path(draft.name)
        try:
            draft.write(json.dumps(request, ensure_ascii=False).encode())
            draft.flush()
            os.fsync(draft.fileno())
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
        finally:
            tmp.unlink(missing_ok=True)
    return json.loads(path.read_text(encoding="utf-8"))


def open_project(call, project_id, revision=None):
    args = {"project_id": project_id}
    if revision:
        args["revision_id"] = revision
    result = call("project.open", args)
    if result["project_id"] != project_id or (revision and result["revision_id"] != revision):
        raise ValueError("Studio opened a different project or revision")
    return result

def read_file(call, snapshot, entry, mode):
    ref = entry["content_ref"]
    result = call("artifact.read", {"content_ref": ref, "mode": mode,
        "access": {"project_id": snapshot["project_id"], "project_revision_id": snapshot["revision_id"]}})
    version = result["version"]
    if any(version.get(k) != v for k, v in ref.items()):
        raise ValueError("Studio returned a different content version")
    if mode == "text":
        data = result["text"].encode()
        if hashlib.sha256(data).hexdigest() != version["sha256"] or len(data) != version["size"]:
            raise ValueError("review document bytes differ from the fixed version")
    return result


def call_client(client, name, arguments):
    process = subprocess.run([client, "call", "--input", "-"],
        input=json.dumps({"name": name, "arguments": arguments}).encode(),
        capture_output=True, timeout=60)
    if process.returncode:
        raise RuntimeError(f"Studio {name} failed: " + process.stderr.decode(errors="replace").strip()[:256])
    return json.loads(process.stdout)


def sync(call, project_id, event, journal, initial=None, binding=None):
    file_id(project_id)
    render_event(event)
    journal = Path(journal) / project_id / event["id"]
    journal.mkdir(parents=True, exist_ok=True)
    identity = {"event": event, "binding": binding, "initial": initial}
    if persist(journal / "intent.json", identity) != identity:
        raise ValueError("event already has a different journaled intent")

    snapshots = {}
    for material in event["materials"]:
        revision = material["revision_id"]
        if revision not in snapshots:
            snapshots[revision] = open_project(call, project_id, revision)
        snap = snapshots[revision]
        entry = next((f for f in snap["manifest"]["files"] if f["file_id"] == material["file_id"]), None)
        if entry is None or read_file(call, snap, entry, "metadata")["version"]["sha256"] != material["sha256"]:
            raise ValueError("reviewed material differs from recorded project revision")

    def document(snapshot):
        target = locate_document(snapshot["manifest"]["files"], binding)
        if target is None:
            return None
        data = read_file(call, snapshot, target, "text")
        return {**target, "revision_id": snapshot["revision_id"], "text": data["text"],
                "sha256": data["version"]["sha256"]}

    def verify(revision):
        snapshot = open_project(call, project_id, revision)
        old = document(snapshot)
        check = prepare(snapshot, event, new_commit_id(), old, binding, initial)
        if check.get("state") != "already_recorded":
            raise ValueError("committed event not found at the returned revision")
        return {"project_id": project_id, "revision_id": revision,
                "file_id": old["file_id"], "sha256": old["sha256"], "state": "verified"}

    def submit(request):
        args = request["arguments"]
        try:
            result = call("project.commit", args)
        except (RuntimeError, OSError, subprocess.TimeoutExpired):
            status = call("project.commit_status", {"project_id": project_id, "commit_id": args["commit_id"]})
            if status["state"] == "conflict":
                return None
            if status["state"] != "committed":
                raise RuntimeError("review commit requires recovery: " + status["state"])
            result = status["result"]
        return verify(result["revision_id"])

    # Reconcile the last immutable request even when an unrelated writer moved head.
    for saved in sorted(journal.glob("*.json")):
        if saved.name == "intent.json":
            continue
        args = json.loads(saved.read_text(encoding="utf-8"))["arguments"]
        status_args = {"project_id": project_id, "commit_id": args["commit_id"]}
        try:
            status = call("project.commit_status", status_args)
        except RuntimeError as error:
            # If the service never accepted it, replay only the identical request.
            if "NOT_FOUND" not in str(error).upper():
                raise
            status = {"state": "not_found"}
        if status["state"] in {"not_found", "preparing"}:
            # Project resumes preparation on an identical commit, even if head moved.
            result = submit({"arguments": args})
            if result:
                return result
            continue
        if status["state"] == "committed":
            return verify(status["result"]["revision_id"])
        if status["state"] != "conflict":
            raise RuntimeError("review commit requires recovery: " + status["state"])

    for _ in range(3):
        snapshot = open_project(call, project_id)
        revision = snapshot["revision_id"]
        old = document(snapshot)
        request = prepare(snapshot, event, new_commit_id(), old, binding, initial)
        if request.get("state") == "already_recorded":
            return verify(revision)
        request = persist(journal / (file_id(revision) + ".json"), request)
        result = submit(request)
        if result:
            return result
    raise RuntimeError("review document changed on three successive baselines; journal retained")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_id")
    parser.add_argument("event", type=Path)
    parser.add_argument("--journal-dir", type=Path, required=True)
    parser.add_argument("--initial", type=Path)
    parser.add_argument("--binding")
    parser.add_argument("--client", default="studio-workspace")
    args = parser.parse_args()

    try:
        result = sync(partial(call_client, args.client), args.project_id, json.loads(args.event.read_text(encoding="utf-8")),
            args.journal_dir, args.initial.read_bytes().decode() if args.initial else None, args.binding)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
