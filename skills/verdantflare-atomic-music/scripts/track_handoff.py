"""Offline Music handoff. No network, generation, media bytes or approval decisions."""
import argparse
import json
import math
from pathlib import Path
import re
import uuid


UUID7 = r"[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fixed(value):
    require(isinstance(value, str) and re.fullmatch("vfa1_" + UUID7, value), "fixed track required")
    return value


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate field")
        result[key] = value
    return result


def receipt(item):
    key = fixed(item["artifact_id"])
    require(type(item["size"]) is int and item["size"] > 0 and
            re.fullmatch("[0-9a-f]{64}", item["sha256"]), "invalid track receipt")
    require(item["media_type"] in ("audio/wav", "audio/mpeg"), "not an audio output")
    name = item["filename"]
    require(isinstance(name, str) and re.fullmatch(r"[^/\\:\x00-\x1f]+", name)
            and name.lower().endswith(".wav" if item["media_type"] == "audio/wav" else ".mp3"),
            "invalid track filename")
    return dict(artifact_id=key, size=item["size"], sha256=item["sha256"])


def find_track(project, row):
    response = row["receipt"]
    require(response["project_id"] == project and response["status"] == "completed", "track unavailable")
    source = response.get("source")
    if response.get("operation") == "music.audio.bind":
        require(response["artifact_id"] == row["artifact_id"] and len(response["artifacts"]) == 1,
                "binding mismatch")
        if source["kind"] == "speech_output":
            require(source["speech_review_at_import"]["listening_review"] == "approved"
                    and source["task_id"] and source["output_name"], "speech review unavailable")
        else:
            require(source["kind"] == "project_file" and source["revision_id"], "missing revision")
    else:
        require(response["task_id"] and response["delivery_status"] == "completed", "recover original task")
    items = [item for item in response["artifacts"] if item["artifact_id"] == row["artifact_id"]]
    require(len(items) == 1, "missing or ambiguous track")
    return receipt(items[0])


EFFECT_FIELDS = {
    "eq": {"highpass_hz", "frequency_hz", "gain_db", "q"},
    "compressor": {"threshold_db", "ratio", "attack_ms", "release_ms"},
    "delay": {"seconds", "feedback", "mix"},
    "reverb": {"room_size", "damping", "mix"},
    "doubler": {"cents", "delay_ms", "mix"},
    "formant": {"semitones", "mix"},
    "vocoder": {"bands", "attack_ms", "release_ms", "unvoiced_mix", "mix"},
}


def settings(values):
    allowed = {"gain_db", "pan", "offset_seconds", "source_start_seconds", "source_end_seconds",
               "gain_automation", "effects", "duck_from_track", "duck_db"}
    require(isinstance(values, dict) and values.keys() <= allowed, "unsupported mix field")
    for key, value in values.items():
        if key in ("gain_automation", "effects"):
            require(isinstance(value, list), "invalid controls")
            for control in value:
                require(isinstance(control, dict), "invalid control")
                if key == "effects":
                    kind = control.get("kind")
                    require(kind in EFFECT_FIELDS and control.keys() <= EFFECT_FIELDS[kind] | {"kind"},
                            "invalid effect")
                else:
                    require(control.keys() == {"seconds", "value"}, "invalid automation point")
                for field, param in control.items():
                    if field != "kind":
                        require(type(param) in (int, float) and math.isfinite(param), "invalid control parameter")
        else:
            require(type(value) in (int, float) and math.isfinite(value), "invalid track parameter")
    return values


def mix(doc):
    require(doc.keys() <= {"project_id", "request_id", "duration_seconds", "output_gain_db", "tracks"},
            "unknown timeline field")
    project, request = doc["project_id"], doc["request_id"]
    require(re.fullmatch(UUID7, project) and str(uuid.UUID(request)) == request, "invalid scope")
    rows, duration = doc["tracks"], doc["duration_seconds"]
    require(isinstance(rows, list) and 1 <= len(rows) <= 16 and type(duration) in (int, float)
            and 0 < duration <= 300, "invalid timeline")
    ids, controls, known = [], [], {}
    for row in rows:
        require(row.keys() == {"purpose", "artifact_id", "receipt", "settings"}, "invalid track fields")
        require(isinstance(row.get("purpose"), str) and row["purpose"].strip(), "missing purpose")
        info = find_track(project, row)
        key = info["artifact_id"]
        require(known.setdefault(key, info) == info, "conflicting track receipts")
        ids.append(key)
        controls.append(settings(row["settings"]))
    config = dict(duration_seconds=duration, tracks=controls)
    if "output_gain_db" in doc:
        gain = doc["output_gain_db"]
        require(type(gain) in (int, float) and -60 <= gain <= 12, "invalid output gain")
        config["output_gain_db"] = gain
    return dict(project_id=project, request_id=request, audio_asset_ids=ids, config=config)


def downloads(doc):
    project, revision = doc["project_id"], doc["revision_id"]
    require(re.fullmatch(UUID7, project) and re.fullmatch(UUID7, revision), "invalid scope")
    result = doc["result"]
    require(result["project_id"] == project and result["task_id"] == doc["task_id"] and doc["task_id"],
            "unexpected output task")
    if "request_id" in doc:
        require(result["request_id"] == doc["request_id"] and result["state"] == "completed",
                "recover music.production_status")
    else:
        require(result["status"] == result["delivery_status"] == "completed", "recover music.result")
    expected = doc["filenames"]
    require(isinstance(expected, list) and expected and len(set(expected)) == len(expected),
            "ambiguous output slots")
    items = {item["filename"]: item for item in result["artifacts"]}
    require(len(items) == len(result["artifacts"]) and set(items) == set(expected), "check hidden or missing tracks")
    jobs = []
    for index, name in enumerate(expected):
        info = receipt(items[name])
        jobs.append(dict(action="download", project_id=project, revision_id=revision, expected=info,
                         artifact_id=info["artifact_id"], path=f"{index+1:02d}-{name}"))
    return jobs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("mix", "downloads"))
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.manifest.read_bytes(), object_pairs_hook=unique)
        value = (mix if args.action == "mix" else downloads)(data)
        print(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2))
    except (ValueError, KeyError, TypeError, OSError, AttributeError, OverflowError):
        parser.error("Check track identity, review, settings and delivery. Keep the original task and request IDs.")


if __name__ == "__main__":
    main()
