"""Plan one Speech handoff from fresh receipts. No network or authorization."""
import argparse
import json
import re
from pathlib import Path

from prepare_voice_profile import UUID7, media_receipts, read_json, require

media = media_receipts()
AUDIO = {"original.wav", "editing.wav"}


def plan(action, doc):
    result = doc["result"]
    project, revision, task = doc["project_id"], doc["revision_id"], doc["task_id"]
    require(all(isinstance(key, str) and UUID7.fullmatch(key) for key in (project, revision, task))
            and result["project_id"] == project and result["task_id"] == task
            and result["status"] == "succeeded", "recover original task")
    name = doc["name"]
    require(name in AUDIO and doc["consent_valid"] is True, "check consent and audio slot")
    purpose = doc["purpose"]
    require(isinstance(purpose, str) and purpose.strip() and len(purpose) <= 256
            and not re.search(r"[\x00-\x1f\x7f]", purpose)
            and not re.search(r"(?i)(?:https?|file)://|data:\s*(?:audio/|image/|video/|[^,\s]*;base64,)", purpose),
            "invalid purpose")
    matches = [item for item in result["outputs"] if item["name"] == name]
    require(len(matches) == 1 and matches[0]["mime"] in ("audio/wav", "audio/x-wav"),
            "missing or ambiguous audio")
    info = media.receipt(matches[0])
    fixed = info["artifact_id"]
    require(fixed == doc["artifact_id"], "unexpected version")
    rating = doc["rating_receipt"]
    require(rating["artifact_id"] == fixed and rating["rating"] == "general", "check rating")
    require(result.get("review") != "rejected" and result["listening_review"] in ("pending", "approved"),
            "review withdrawn")
    if action == "listen":
        return dict(action="download", project_id=project, revision_id=revision,
                    expected=info, artifact_id=fixed, path=name)
    require(result["listening_review"] == "approved", "listening review required")
    if action == "music":
        return dict(project_id=project, filename=name, expected_sha256=info["sha256"],
                    artifact_id=fixed, source=dict(kind="speech_output", task_id=task, output_name=name))
    require(action == "video", "invalid destination")
    return dict(artifact_id=fixed, purpose=purpose.strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("listen", "music", "video"))
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(plan(args.action, read_json(args.manifest)), indent=2))
    except (KeyError, TypeError, ValueError, OSError):
        parser.error("Verify original Speech task, audio version, consent, purpose and review.")


if __name__ == "__main__":
    main()
