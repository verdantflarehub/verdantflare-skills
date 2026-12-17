"""Check one crew dispatch or receipt against the original assignment. No side effects.

Read JSON from stdin. Example for a first dispatch:
{"order":{"project":"P1","title":"Film","task":"T1","skill":"verdantflare-crew-shot",
"purpose":"production","generation":1,"revision":"r1","reviewer":"director"}}

purpose: production, consultation, training or blind. Use the assigned role's
actual installed skill. generation is the positive execution number, not a take.
For a previous session include "previous": {all order fields plus session,
fork_turns, state}. Use the latest native status: running, interrupted, returned
or closed. Missing isolation evidence prevents reuse. Use "none" only when
confirmed by the Codex creation call. Only dispatch after checking original
task status. "new" requires an authorized clean spawn, "resume" targets the
returned session, "wait", "recover" and "review" never send another order.

For intake/return additionally include "host": {session, fork_turns} from
the actual delivery and "receipt": {all current order fields plus session,
loaded_skill, phase}. phase is intake or return. For return include output
(versioned reference) and evidence, and supply the original "intake" receipt
as a separate top-level field. Include previous when resuming or replacing.
Verify original evidence separately. A match never approves the deliverable.
"""

import argparse
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
SCOPE = ("project", "task", "skill", "purpose", "reviewer")


def require(record, *fields):
    if not isinstance(record, dict):
        raise ValueError("expected a JSON object")
    for key in fields:
        value = record.get(key)
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ValueError(f"missing or invalid {key}")


def validate(order):
    require(order, *SCOPE, "title", "revision")
    generation = order.get("generation")
    if type(generation) is not int or generation < 1:
        raise ValueError("invalid generation")
    if order["purpose"] not in ("production", "consultation", "training", "blind"):
        raise ValueError("invalid purpose")


def dispatch(order, previous):
    fresh = {"action": "new", "fork_turns": "none"}
    if previous is None:
        return fresh
    validate(previous)
    require(previous, "session", "state")
    if any(order[k] != previous[k] for k in ("project", "task")):
        return fresh
    state = previous["state"]
    if state not in ("running", "interrupted", "returned", "closed"):
        raise ValueError("unknown session state")
    if order["generation"] < previous["generation"]:
        raise ValueError("stale order")
    same = order["generation"] == previous["generation"]
    changed = any(order[k] != previous[k] for k in SCOPE)
    if same and (changed or order["revision"] != previous["revision"]):
        raise ValueError("changed assignment requires a new generation")
    if state in ("running", "interrupted"):
        return {"action": "wait" if state == "running" else "recover"}
    if same:
        if previous.get("fork_turns") != "none":
            raise ValueError("unverified history: recover original task before reissuing")
        return {"action": "review"}
    if changed or state == "closed" or order["purpose"] == "blind":
        return fresh
    if previous.get("fork_turns") != "none":
        return fresh
    return {"action": "resume", "session": previous["session"]}


def check(data):
    require(data)
    order = data.get("order")
    validate(order)
    skill = order["skill"]
    if not re.fullmatch(r"verdantflare-(crew|director|craft)-[a-z0-9-]+", skill):
        raise ValueError("expected one specific role skill")
    entry = ROOT / skill / "SKILL.md"
    bundled = ROOT.name == "assets" and ROOT.parent.name == "verdantflare-director-local"
    if bundled:
        import hashlib
        relative = "assets/roles/" + skill.removeprefix("verdantflare-") + "/role.md"
        entry = ROOT.parent / relative
        manifest = json.loads((ROOT.parent / "manifest.json").read_text(encoding="utf-8"))
        item = manifest["files"].get(relative, {})
        if (manifest.get("id") != ROOT.parent.name or
                item.get("source") != "skills/" + skill + "/SKILL.md" or
                not entry.resolve().is_relative_to(ROOT) or
                hashlib.sha256(entry.read_bytes()).hexdigest() != item.get("sha256")):
            raise ValueError("bundled role mismatch")
    if not entry.is_file():
        raise ValueError("role skill not installed")
    source = entry.read_text(encoding="utf-8")
    heading = re.search(r"^# (.+)$", source, re.M)
    if not heading or not bundled and not re.search(rf"^name: {re.escape(skill)}$", source, re.M):
        raise ValueError("role entry mismatch")
    label = heading[1].split("（verdantflare-")[0].strip() + "｜" + order["title"]
    previous = data.get("previous")
    decision = dispatch(order, previous)
    if not any(key in data for key in ("receipt", "host", "intake")):
        return dict(decision, label=label)
    host, receipt = data.get("host"), data.get("receipt")
    require(host, "session", "fork_turns")
    validate(receipt)
    require(receipt, "session", "loaded_skill", "phase")
    if host["fork_turns"] != "none" or host["session"] != receipt["session"]:
        raise ValueError("unverified session or isolation")
    if previous and host["session"] == previous["session"]:
        if decision["action"] not in ("resume", "wait", "review"):
            raise ValueError("session cannot be reused")
        if previous.get("fork_turns") != "none":
            raise ValueError("previous isolation not verified")
        if decision["action"] != "resume" and previous["generation"] != order["generation"]:
            raise ValueError("earlier generation still active")
    elif decision["action"] != "new":
        raise ValueError("unexpected replacement session")
    if any(receipt[k] != order[k] for k in (*SCOPE, "generation", "revision")):
        raise ValueError("receipt does not match assignment")
    if receipt["loaded_skill"] != skill:
        raise ValueError("wrong role loaded")
    if receipt["phase"] == "return":
        require(receipt, "output", "evidence")
        intake = data.get("intake")
        validate(intake)
        require(intake, "session", "loaded_skill", "phase")
        if intake["phase"] != "intake" or any(
            intake[k] != receipt[k] for k in (*SCOPE, "generation", "revision", "session", "loaded_skill")
        ):
            raise ValueError("return does not match signed intake")
    elif receipt["phase"] != "intake":
        raise ValueError("unknown receipt phase")
    return {"action": "verify_evidence", "phase": receipt["phase"], "label": label}


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    try:
        print(json.dumps(check(json.load(sys.stdin)), ensure_ascii=False))
    except (OSError, ValueError) as error:
        print(json.dumps({"action": "reject", "reason": str(error)}))
        sys.exit(1)
