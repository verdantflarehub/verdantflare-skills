#!/usr/bin/env python3
"""Compare the production evidence of two Studio Speech takes before listening."""
import argparse
import hashlib
import json
import re
from pathlib import Path


def fixed_output(outputs, name, data):
    matches = [entry for entry in outputs if entry["name"] == name]
    if len(matches) != 1:
        raise ValueError(f"expected one Studio output named {name}")
    record = matches[0]
    if len(data) != record["size"] or hashlib.sha256(data).hexdigest() != record["sha256"]:
        raise ValueError(f"{name} differs from the recorded Studio output")
    return record


def request_checks(request, runtime, compute):
    """Compare a workstation request separately with the capability list and worker receipt."""
    engine = request.get("engine")
    language = request.get("language")
    supported = runtime.get("languages")

    def matches(expected, reported):
        if not expected or not reported:
            return None
        return expected == reported

    return {
        "capabilities_engine_matches_request": matches(engine, runtime.get("engine")),
        "capabilities_list_requested_language": (
            language in supported if language and isinstance(supported, list) else None
        ),
        "worker_engine_matches_request": matches(engine, compute.get("engine")),
        "worker_language_matches_request": matches(language, compute.get("language")),
    }


def voice_reference_checks(generation, report):
    """Trace the requested voice version and the worker's input recording separately."""
    request = generation["request"]
    source = generation.get("voice_source") or {}
    field = "world_voice" if request.get("world_voice") else "voice_profile"
    identifiers = ("asset_id", "version_id") if field == "world_voice" else ("store_id", "artifact_id", "version_id")
    versions = [item.get(field) or {} for item in (request, source)]
    version_match = None
    if all(all(version.get(key) for key in identifiers) for version in versions):
        version_match = all(versions[0][key] == versions[1][key] for key in identifiers)
    reference = (generation.get("voice_profile") or {}).get("reference") or {}
    expected, observed = reference.get("sha256"), report.get("reference_sha256")
    audio_match = None
    if all(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) for digest in (expected, observed)):
        audio_match = expected == observed
    return {"requested_voice_matches_record": version_match, "reported_reference_matches_profile": audio_match}


def normalized_text(source):
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    lines = [" ".join(line.split()) for line in source.split("\n")]
    return "\n".join(line for line in lines if line)


def check_lexicon(reference, readback, text):
    """Replay Speech's ordered whole-term substitutions on the exact Studio dictionary."""
    if not reference:
        raise ValueError("this take has no requested lexicon")
    if readback.get("mode") != "text" or not isinstance(readback.get("text"), str):
        raise ValueError("expected a Studio text-mode dictionary readback")
    version = readback["version"]
    if any(not reference.get(k) or reference[k] != version.get(k)
           for k in ("store_id", "version_id", "artifact_id")):
        raise ValueError("lexicon readback belongs to another version")
    data = readback["text"].encode("utf-8")
    if len(data) != version["size"] or hashlib.sha256(data).hexdigest() != version["sha256"]:
        raise ValueError("lexicon readback bytes differ from Studio revision")
    entries = json.loads(data)["entries"]
    if not isinstance(entries, list) or not all(isinstance(e, dict) and isinstance(e.get("term"), str)
                                                and isinstance(e.get("replacement"), str) for e in entries):
        raise ValueError("invalid Studio dictionary entries")
    sent = normalized_text(text["source"])
    hits = []
    for entry in sorted(entries, key=lambda item: len(item["term"]), reverse=True):
        term, replacement = entry["term"], entry["replacement"]
        if term and term in sent:
            hits.append({"term": term, "replacement": replacement})
            sent = sent.replace(term, replacement)
    if hits != text.get("lexicon_hits") or sent != text.get("sent"):
        raise ValueError("recorded hits or sent text differ from the fixed lexicon")
    return {"status": "verified", "version_id": version["version_id"], "sha256": version["sha256"],
            "hits": hits, "sent": sent}


def read_take(generation_path, report_path, audio_path, result_path=None, lexicon_path=None, original_path=None):
    generation_bytes = generation_path.read_bytes()
    generation = json.loads(generation_bytes)
    report_bytes = report_path.read_bytes()
    report = json.loads(report_bytes)
    audio_bytes = audio_path.read_bytes()
    runtime_outputs = generation["runtime_outputs"]
    fixed_output(runtime_outputs, "report.json", report_bytes)
    editing = fixed_output(runtime_outputs, "editing.wav", audio_bytes)
    if not generation["runtime_task_id"] or generation["runtime_task_id"] != report["task_id"]:
        raise ValueError("generation and report refer to different runtime tasks")
    if report["editing"]["sha256"] != editing["sha256"]:
        raise ValueError("the report refers to a different listening file")

    outputs_to_verify = {"generation.json": generation_bytes, "report.json": report_bytes, "editing.wav": audio_bytes}
    original = None
    if original_path is not None:
        data = original_path.read_bytes()
        original = fixed_output(runtime_outputs, "original.wav", data)
        if original["sha256"] != report["original"]["sha256"]:
            raise ValueError("the report refers to a different original recording")
        outputs_to_verify["original.wav"] = data

    request = generation["request"]
    studio_result = None
    if result_path is None and generation_path.name.endswith("generation.json"):
        sibling = generation_path.with_name(generation_path.name[:-len("generation.json")] + "result.json")
        if sibling.is_file():
            result_path = sibling
    if result_path is not None:
        result = json.loads(result_path.read_bytes())
        if (result["status"] != "succeeded" or result["task_id"] != generation["task_id"]
                or result["project_id"] != request["project_id"]
                or result["runtime_task_id"] != generation["runtime_task_id"]):
            raise ValueError("result refers to a different or unfinished Studio task")
        references = {}
        for name, data in outputs_to_verify.items():
            ref = fixed_output(result["outputs"], name, data)["content_ref"]
            if not isinstance(ref, dict) or not all(isinstance(ref.get(k), str) and ref[k]
                    for k in ("store_id", "artifact_id", "version_id")):
                raise ValueError(f"{name} lacks a fixed Studio reference")
            references[name] = ref
        studio_result = {
            "outputs": references,
            "candidate_state": result.get("candidate_state"),
            "listening_review": result.get("listening_review"),
        }
    runtime = generation.get("runtime_capabilities") or {}
    compute = report.get("compute") or {}
    guidance = request.get("emotion_text")
    applied_digest = compute.get("emotion_text_sha256")
    guidance_match = None
    if guidance and applied_digest:
        guidance_match = hashlib.sha256(guidance.strip().encode()).hexdigest() == applied_digest
    worker_vector = report.get("resolved_emotion_vector")
    generation_vector = generation.get("resolved_emotion_vector")
    vector_match = None
    if worker_vector is not None and generation_vector is not None:
        vector_match = worker_vector == generation_vector
    worker_model = report.get("model_manifest_sha256")
    model_match = None
    if worker_model and generation.get("model_manifest_sha256"):
        model_match = worker_model == generation["model_manifest_sha256"]
    text = generation["text"]
    reference = request.get("lexicon_ref")
    if "text" in request and text["source"] != request["text"]:
        raise ValueError("recorded source text differs from the requested line")
    if not reference and (text["sent"] != normalized_text(text["source"]) or text.get("lexicon_hits")):
        raise ValueError("sent text or dictionary hits differ from the line without a lexicon")
    lexicon_check = {"status": "not_requested"}
    if reference:
        lexicon_check = {"status": "readback_required", "reference": reference}
        if lexicon_path is None:
            sibling = generation_path.with_name("lexicon-readback.json")
            if sibling.is_file():
                lexicon_path = sibling
    if lexicon_path is not None:
        lexicon_check = check_lexicon(reference, json.loads(lexicon_path.read_bytes()), text)
    return {
        "task_id": generation["task_id"],
        "utterance_id": request.get("utterance_id"),
        "project_id": request.get("project_id"),
        "revision_id": request.get("revision_id"),
        "script_ref": request.get("script_ref"),
        "studio_result": studio_result,
        "editing_sha256": editing["sha256"],
        "original_sha256": original["sha256"] if original is not None else None,
        "editing_gain_db": report["editing"].get("applied_gain_db"),
        "asr": report.get("transcript_check"),
        "request_checks": request_checks(request, runtime, compute),
        "voice_reference_checks": voice_reference_checks(generation, report),
        "fixed_lexicon_check": lexicon_check,
        "worker_report": {
            "model_manifest_sha256": worker_model,
            "model_digest_matches_generation": model_match,
            "engine": compute.get("engine"),
            "language": compute.get("language"),
            "inference_method": compute.get("inference_method"),
            "emotion_text_digest_matches_request": guidance_match,
            "resolved_emotion_vector": worker_vector,
            "emotion_vector_matches_generation": vector_match,
        },
        "controls": {
            "original_text": text["source"],
            "sent_text": text["sent"],
            "lexicon_hits": text.get("lexicon_hits"),
            "requested_language": request["language"],
            "requested_engine": request.get("engine"),
            "emotion_vector_order": runtime.get("emotion_vector_order"),
            "reported_engine": runtime.get("engine"),
            "reported_languages": runtime.get("languages"),
            "service_version": generation.get("service_version"),
            "model_sha256": generation["model_manifest_sha256"],
            "voice_profile_sha256": generation["profile_sha256"],
            "reference_sha256": report.get("reference_sha256"),
            "requested_emotion": {
                name: request[name]
                for name in ("emotion_text", "emotion_vector", "emotion_reference")
                if name in request
            },
            "resolved_emotion_vector": generation.get("resolved_emotion_vector"),
        },
    }


def bind_review_history(take, history, output="editing.wav"):
    """Attach a director's fixed-material history to its matching Speech output."""
    result = take["studio_result"]
    if not result:
        raise ValueError("review history requires the Studio speech.result receipt")
    if output == "original.wav" and not take.get("original_sha256"):
        raise ValueError("original recording history requires the verified original.wav")
    digest = take["original_sha256"] if output == "original.wav" else take["editing_sha256"]
    if (history["project_id"] != take["project_id"]
            or history["material_sha256"] != digest
            or history["content_ref"] != result["outputs"][output]):
        raise ValueError(f"review history does not belong to this project's fixed {output}")
    # Keep later corrections, including those directed at other material. Their
    # scope and the original words are needed to interpret a human decision.
    return {key: history[key] for key in (
        "review_file_id", "review_revision_id", "material_file_id", "material_revision_id",
        "records", "prior_records", "incomplete_events", "legacy_implementation_notes",
    )}


def comparison_scope(base, revision):
    """State which Studio evidence permits a same-line listening comparison."""
    if (base["project_id"] and base["task_id"] and base["project_id"] == revision["project_id"]
            and base["task_id"] == revision["task_id"]):
        return "same_take"

    pairs = [
        (base["project_id"], revision["project_id"]),
        (base["utterance_id"], revision["utterance_id"]),
        (base["controls"]["original_text"], revision["controls"]["original_text"]),
        (base["controls"]["requested_language"], revision["controls"]["requested_language"]),
    ]
    if any(left and right and left != right for left, right in pairs):
        return "different_line_or_context"
    if all(left and right for left, right in pairs):
        return "same_line"
    return "unverified"


def compare_script_refs(base, revision):
    """Compare the fixed scripts named by the recordings, independently of line identity."""
    refs = [take["script_ref"] for take in (base, revision)]
    for ref in refs:
        if not isinstance(ref, dict) or not all(
            isinstance(ref.get(key), str) and ref[key].strip()
            for key in ("store_id", "artifact_id", "version_id")
        ):
            return "unverified"
    return "same_version" if refs[0] == refs[1] else "different_version"


def compare_text_guidance(base, revision, scope):
    """Compare reported IndexTTS2 vectors for different instructions on the same line."""
    if scope != "same_line":
        return "not_applicable"
    left, right = base["controls"], revision["controls"]
    for control in (left, right):
        if (control["requested_engine"] != "indextts2"
                or set(control["requested_emotion"]) != {"emotion_text"}):
            return "not_applicable"
    if left["requested_emotion"] == right["requested_emotion"]:
        return "unchanged_instruction"
    fixed = ("sent_text", "model_sha256", "voice_profile_sha256", "reference_sha256",
             "emotion_vector_order")
    if any(not left[key] or left[key] != right[key] for key in fixed):
        return "unverified"
    order = left["emotion_vector_order"]
    if not isinstance(order, list) or len(order) != 8 or not all(isinstance(k, str) for k in order) or len(set(order)) != 8:
        return "unverified"
    vectors = []
    for take in (base, revision):
        worker = take["worker_report"]
        vector = worker["resolved_emotion_vector"]
        if (worker["emotion_vector_matches_generation"] is not True
                or worker["model_digest_matches_generation"] is not True
                or False in take["request_checks"].values()
                or not all(value is True for value in take["voice_reference_checks"].values())
                or worker["emotion_text_digest_matches_request"] is False
                or not isinstance(vector, list) or len(vector) != len(order)
                or not all(type(x) in (int, float) and 0 <= x <= 1 for x in vector)):
            return "unverified"
        vectors.append(vector)
    return "same_reported_vector" if vectors[0] == vectors[1] else "different_reported_vector"


def catalog_evidence(take, engines):
    digest = take["worker_report"]["model_manifest_sha256"]
    matches = sorted({engine["engine"] for engine in engines
                      if digest and engine.get("model_manifest_sha256") == digest})
    return {
        "matching_engines": matches,
        "unique_match_equals_requested": (
            matches[0] == take["controls"]["requested_engine"]
            if len(matches) == 1 and take["controls"]["requested_engine"] else None
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capabilities", type=Path,
                        help="saved Studio speech.capabilities structured content for model lookup")
    for option in ("--baseline", "--revision"):
        parser.add_argument(option, nargs=3, required=True, type=Path,
                            metavar=("GENERATION_JSON", "REPORT_JSON", "EDITING_WAV"))
        parser.add_argument(option + "-original", type=Path,
                            help="verify the original.wav supplied for a source-recording audition")
        parser.add_argument(option + "-result", type=Path,
                            help="speech.result structured content for this take")
        parser.add_argument(option + "-lexicon", type=Path, help="Studio artifact.read text response for the requested dictionary")
        parser.add_argument(option + "-original-history", type=Path,
                            help="director review_history.py output for the verified original.wav")
        parser.add_argument(option + "-history", type=Path,
                            help="director review_history.py output for this take's fixed editing.wav")
    args = parser.parse_args()
    try:
        base = read_take(*args.baseline, result_path=args.baseline_result, lexicon_path=args.baseline_lexicon,
                         original_path=args.baseline_original)
        revision = read_take(*args.revision, result_path=args.revision_result, lexicon_path=args.revision_lexicon,
                             original_path=args.revision_original)
        for take, editing_history, original_history in (
            (base, args.baseline_history, args.baseline_original_history),
            (revision, args.revision_history, args.revision_original_history),
        ):
            if editing_history is not None:
                take["review_history"] = bind_review_history(take, json.loads(editing_history.read_bytes()))
            if original_history is not None:
                take["original_review_history"] = bind_review_history(
                    take, json.loads(original_history.read_bytes()), "original.wav")
        if args.capabilities is not None:
            raw = args.capabilities.read_bytes()
            catalog = json.loads(raw)
            engines = catalog["engines"]
            if not isinstance(engines, list) or not all(
                isinstance(entry, dict) and isinstance(entry.get("engine"), str) and entry["engine"]
                for entry in engines
            ):
                raise ValueError("invalid Studio speech.capabilities engine list")
            for take in (base, revision):
                take["catalog_lookup"] = {
                    "catalog_sha256": hashlib.sha256(raw).hexdigest(),
                    "service_version": catalog.get("service_version"),
                    **catalog_evidence(take, engines),
                }
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(1, f"Cannot compare takes: {error}\n")
    changed = [key for key, value in base["controls"].items() if revision["controls"][key] != value]
    scope = comparison_scope(base, revision)
    print(json.dumps({"comparison_scope": scope,
                      "script_reference_comparison": compare_script_refs(base, revision),
                      "text_guidance_comparison": compare_text_guidance(base, revision, scope),
                      "baseline": base, "revision": revision, "changed_controls": changed},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
