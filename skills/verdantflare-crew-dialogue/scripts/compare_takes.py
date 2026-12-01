#!/usr/bin/env python3
"""Compare the production evidence of two Studio Speech takes before listening."""
import argparse
import hashlib
import json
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


def read_take(generation_path, report_path, audio_path, result_path=None):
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
        for name, data in (("generation.json", generation_bytes), ("report.json", report_bytes),
                           ("editing.wav", audio_bytes)):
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
    return {
        "task_id": generation["task_id"],
        "utterance_id": request.get("utterance_id"),
        "project_id": request.get("project_id"),
        "studio_result": studio_result,
        "editing_sha256": editing["sha256"],
        "asr": report.get("transcript_check"),
        "request_checks": request_checks(request, runtime, compute),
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
            "reported_engine": runtime.get("engine"),
            "reported_languages": runtime.get("languages"),
            "service_version": generation.get("service_version"),
            "model_sha256": generation["model_manifest_sha256"],
            "voice_profile_sha256": generation["profile_sha256"],
            "reference_sha256": report["reference_sha256"],
            "requested_emotion": {
                name: request[name]
                for name in ("emotion_text", "emotion_vector", "emotion_reference")
                if name in request
            },
            "resolved_emotion_vector": generation.get("resolved_emotion_vector"),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("--baseline", "--revision"):
        parser.add_argument(option, nargs=3, required=True, type=Path,
                            metavar=("GENERATION_JSON", "REPORT_JSON", "EDITING_WAV"))
        parser.add_argument(option + "-result", type=Path,
                            help="speech.result structured content for this take")
    args = parser.parse_args()
    try:
        base = read_take(*args.baseline, result_path=args.baseline_result)
        revision = read_take(*args.revision, result_path=args.revision_result)
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(1, f"Cannot compare takes: {error}\n")
    changed = [key for key, value in base["controls"].items() if revision["controls"][key] != value]
    print(json.dumps({"baseline": base, "revision": revision, "changed_controls": changed},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
