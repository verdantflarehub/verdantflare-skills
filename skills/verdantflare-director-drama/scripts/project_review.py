#!/usr/bin/env python3
"""Prepare an append-only Markdown review update for the existing Project MCP contract."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from uuid import UUID


def file_id(value):
    identity = UUID(value)
    if identity.version != 7 or str(identity) != value:
        raise ValueError("expected canonical Project UUIDv7")
    return value


def needed(record, name):
    value = record[name]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"missing {name}")
    return value


def digest(data):
    return sha256(data).hexdigest()


def render_event(event):
    event_id = needed(event, "id")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", event_id):
        raise ValueError("invalid review event id")
    kind = event["kind"]
    if kind not in {"human_decision", "working_selection", "implementation", "proposal"}:
        raise ValueError("invalid review event kind")
    for key in ("scope", "purpose", "source", "note", "dimension"):
        needed(event, key)
    materials = event["materials"]
    if not isinstance(materials, list) or not materials:
        raise ValueError("reviewed materials required")
    lines = [f"### {event_id} · {kind}", ""]
    for label, key in (("范围", "scope"), ("维度", "dimension"), ("用途", "purpose"),
                       ("依据", "source"), ("记录", "note")):
        # Keep user text human-readable, including its internal line breaks.
        lines.append(f"{label}　" + event[key].replace("\n", "\n> "))
        lines.append("")
    for item in materials:
        for key in ("file_id", "revision_id"):
            file_id(item[key])
        if not re.fullmatch(r"[a-f0-9]{64}", item["sha256"]):
            raise ValueError("material sha256 required")
        lines.append(f"- {item['revision_id']} / {item['file_id']} / {item['sha256']}")
    if "supersedes" in event:
        prior = needed(event, "supersedes")
        if kind != "human_decision" or not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", prior) or prior == event_id:
            raise ValueError("invalid prior human decision")
        lines.extend(["", "更正记录　" + prior])
    if "quote" in event:
        if kind != "human_decision":
            raise ValueError("a user quote requires a human decision event")
        quote = needed(event, "quote").replace("\n", "\n> ")
        lines.extend(["", "用户原话　" + quote])
    if "decision" in event or "adoption" in event:
        if event.get("decision") not in {"approved", "rejected", "changes_requested"}:
            raise ValueError("explicit review decision required")
        if "adoption" not in event and kind != "human_decision":
            raise ValueError("a partial decision requires a human decision event")
        lines.extend(["", "审核结论　" + event["decision"]])
    if "adoption" in event:
        adoption = event["adoption"]
        for key in ("unit", "basis_sha256", "decision_sha256"):
            needed(adoption, key)
        if any(not re.fullmatch(r"[a-f0-9]{64}", adoption[key])
               for key in ("basis_sha256", "decision_sha256")):
            raise ValueError("invalid adoption digest")
        lines.extend(["采用单元　" + adoption["unit"],
                      "制作依据　" + adoption["basis_sha256"], "剪辑决定　" + adoption["decision_sha256"]])
    if "plan_edit" in event:
        if kind not in {"proposal", "implementation"}:
            raise ValueError("plan edits require a proposal or implementation event")
        edit = event["plan_edit"]
        before, after = needed(edit, "before"), needed(edit, "after")
        if before == after or any("<!-- vf-review" in text for text in (before, after)):
            raise ValueError("invalid plan edit")
        lines.extend(["", "原计划段落　" + digest(before.encode()),
                      "新计划段落　" + digest(after.encode())])
    body = "\n".join(lines)
    if "<!-- vf-review" in body:
        raise ValueError("reserved event delimiter in review")
    marker = f"<!-- vf-review:{event_id} {digest(body.encode())} -->"
    return marker, body


def prior_decision(event_id, body):
    """Only a human correction directly after the bound material rows changes a decision."""
    if not body.startswith(f"### {event_id} · human_decision\n"):
        return None
    match = re.search(r"^- [a-f0-9-]{36} / [a-f0-9-]{36} / [a-f0-9]{64}\n\n更正记录　([A-Za-z0-9_.-]{1,96})$", body, re.MULTILINE)
    return match[1] if match else None


def recorded_events(content):
    """Read complete records without treating Markdown examples as decisions."""
    start = re.compile(r"<!-- vf-review:([A-Za-z0-9_.-]{1,96}) ([a-f0-9]{64}) -->")
    end = re.compile(r"<!-- vf-review-end:([A-Za-z0-9_.-]{1,96}) -->")
    fence = None
    active = None
    body = []
    events = {}
    incomplete = {}

    def remember_unclosed():
        # Start-only development records can be replayed but never authorize adoption.
        pieces = "".join(body).splitlines(keepends=True)
        for index, line in enumerate(pieces):
            if re.fullmatch(r"- [a-f0-9-]{36} / [a-f0-9-]{36} / [a-f0-9]{64}", line.rstrip("\r\n")):
                candidate = "".join(pieces[:index + 1]).rstrip("\r\n")
                if digest(candidate.encode()) == active[2]:
                    incomplete[active[1]] = candidate
                    return
        incomplete[active[1]] = None

    for line in content.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", bare)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = None
        elif match:
            fence = match[1]
        else:
            opening, closing = start.fullmatch(bare), end.fullmatch(bare)
            if opening:
                if active:
                    remember_unclosed()
                if opening[1] in events or opening[1] in incomplete:
                    raise ValueError("conflicting nested or duplicate review event: " + opening[1])
                active = opening
                body = []
                continue
            if closing:
                if not active or closing[1] != active[1]:
                    raise ValueError("conflicting review event delimiters: " + closing[1])
                payload = "".join(body).removesuffix("\n").removesuffix("\r")
                if digest(payload.encode()) != active[2]:
                    raise ValueError("review event conflicts with original digest: " + active[1])
                events[active[1]] = payload
                active = None
                continue
        if active:
            body.append(line)
    if active:
        remember_unclosed()
    if fence:
        raise ValueError("close the Markdown fence before appending a review event")
    return events, incomplete


def locate_document(files, binding=None):
    canonical = [entry for entry in files if entry["path"] == "project.review.md"]
    if binding:
        matches = [entry for entry in files if entry["file_id"] == binding]
        if len(matches) != 1:
            raise ValueError("missing or ambiguous review document binding")
        if canonical and canonical != matches:
            raise ValueError("explicit binding conflicts with canonical review document")
        if not matches[0]["path"].lower().endswith(".md"):
            raise ValueError("bound review document must be Markdown")
        return matches[0]
    if len(canonical) > 1:
        raise ValueError("ambiguous canonical review document")
    if canonical:
        return canonical[0]
    legacy = [entry for entry in files if entry["role"] == "review"
              and entry["path"].lower().endswith(".md")
              and Path(entry["path"]).name.lower() != "readme.md"]
    if legacy:
        choices = ", ".join(f"{entry['path']} ({entry['file_id']})" for entry in legacy)
        raise ValueError("select the existing review document with --binding: " + choices)
    return None


def prepare(snapshot, event, commit_id, old=None, binding=None, initial=None):
    manifest = snapshot["manifest"]
    project = file_id(snapshot["project_id"])
    if manifest["project_id"] != project:
        raise ValueError("project identity differs from manifest")
    revision = file_id(snapshot["revision_id"])
    path = "project.review.md"
    entry = locate_document(manifest["files"], binding)
    if entry:
        path = entry["path"]
        if old is None or old["file_id"] != entry["file_id"] or old["content_ref"] != entry["content_ref"]:
            raise ValueError("read the bound document at this revision")
        if old["revision_id"] != revision or digest(old["text"].encode()) != old["sha256"]:
            raise ValueError("review input revision or digest mismatch")
        content = old["text"]
    else:
        if old is not None:
            raise ValueError("unexpected document supplied for first creation")
        if not initial or not initial.strip():
            raise ValueError("provide the complete project plan for first creation")
        content = initial
    marker, body = render_event(event)
    events, incomplete = recorded_events(content)
    if event["id"] in incomplete:
        if incomplete[event["id"]] == body and event["kind"] != "human_decision":
            return {"state": "already_recorded", "revision_id": revision}
        raise ValueError("review event missing end delimiter: " + event["id"])
    if event["id"] in events:
        if events[event["id"]] != body:
            if event["kind"] == "human_decision" and "decision" in event and "adoption" not in event:
                # Old writers discarded partial decisions. Recover by appending a
                # correction linked to the original, never by changing its digest.
                legacy = {k: v for k, v in event.items() if k not in {"decision", "quote", "supersedes"}}
                if render_event(legacy)[1] == events[event["id"]]:
                    raise ValueError("original event has no recorded decision; append a new human decision "
                                     "with supersedes pointing to " + event["id"])
            raise ValueError("review event conflicts with existing content")
        return {"state": "already_recorded", "revision_id": revision}
    # Existing entries keep their original bytes when reopened. A new human
    # decision needs the creator's words even if the reply is open-ended.
    if event["kind"] == "human_decision" and "quote" not in event:
        raise ValueError("new human decision requires the original quote")
    if "adoption" in event and event["kind"] != "human_decision":
        raise ValueError("new adoption requires a human decision")
    if "supersedes" in event:
        prior = event["supersedes"]
        if not events.get(prior, "").startswith(f"### {prior} · human_decision\n"):
            raise ValueError("prior human decision missing from review book")
    if "plan_edit" in event:
        if entry is None:
            raise ValueError("plan edits require an existing review book")
        before, after = (event["plan_edit"][key] for key in ("before", "after"))
        history = re.search(r"^<!-- vf-review:", content, re.MULTILINE)
        boundary = history.start() if history else len(content)
        # Match whole lines within the plan, never the appended decision history.
        matches = list(re.finditer(r"(?m)^" + re.escape(before) + r"(?=\r?$)",
                                   content[:boundary]))
        if len(matches) != 1:
            raise ValueError("original plan section changed or ambiguous; compare latest text")
        match = matches[0]
        content = content[:match.start()] + after + content[match.end():]
        recorded_events(content)
    update = {"path": path, "role": entry["role"] if entry else "review",
              "mime": "text/markdown", "text": content + "\n\n" + marker + "\n" + body + f"\n<!-- vf-review-end:{event['id']} -->\n"}
    if entry:
        update["file_id"] = entry["file_id"]
    if len(update["text"].encode()) > 1048576:
        raise ValueError("use Artifact and submit its content_ref for this document")
    return {"name": "project.commit", "arguments": {"project_id": project,
            "expected_revision_id": revision, "commit_id": file_id(commit_id),
            "changes": {"upsert_files": [update]}}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("snapshot", "event"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--commit-id", required=True)
    parser.add_argument("--binding")
    parser.add_argument("--old", type=Path)
    parser.add_argument("--initial", type=Path)
    args = parser.parse_args()

    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))

    try:
        result = prepare(read(args.snapshot), read(args.event), args.commit_id,
                         read(args.old) if args.old else None, args.binding,
                         args.initial.read_bytes().decode("utf-8") if args.initial else None)
    except (KeyError, ValueError, OSError, TypeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
