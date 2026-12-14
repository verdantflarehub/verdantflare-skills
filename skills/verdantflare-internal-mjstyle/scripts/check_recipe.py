"""Validate a local style recipe and recover its evidence from the asset root."""

import argparse
import hashlib
import json
import re
import zlib
from pathlib import Path

from mj_source import extract


def checked_asset(root, record):
    key = Path(record["key"])
    if key.is_absolute() or key.drive or ".." in key.parts:
        raise ValueError(f"Invalid asset key: {key}")
    path = (root / key).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Asset outside root: {key}")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != record["sha256"]:
        raise ValueError(f"Asset digest mismatch: {key}")
    return path


def verify(recipe, assets, expected_version=None):
    required = {
        "schema_version", "style_id", "display_name", "recipe_version", "status",
        "summary", "tags", "visual_traits", "applicability", "preserve", "adjust",
        "avoid", "prompt_template", "execution", "references", "evidence",
        "limitations", "research_ref",
    }
    missing = required.difference(recipe)
    if missing:
        raise ValueError(f"Missing fields: {', '.join(sorted(missing))}")
    version = recipe["recipe_version"]
    if recipe["schema_version"] != 1 or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Unsupported schema or invalid recipe version")
    if expected_version is not None and version != expected_version:
        raise ValueError(f"Expected {expected_version}, found {version}")
    root = assets.resolve()
    references = recipe["references"]
    checked_asset(root, references["image"])
    if references.get("original_prompt") is not None:
        checked_asset(root, references["original_prompt"])
    elif not references.get("original_prompt_missing_reason"):
        raise ValueError("Record why the original prompt is unavailable")
    if recipe["status"] not in {"仅分析", "有实测", "用户选用"}:
        raise ValueError("Unknown evidence status")
    if not recipe["evidence"] and recipe["status"] != "仅分析":
        raise ValueError("Measured styles require evidence")
    cover = recipe.get("cover")
    if cover is not None:
        checked_asset(root, cover)
        matches = [e for e in recipe["evidence"] if e["selection"] == "封面"]
        if len(matches) != 1 or any(matches[0][k] != cover[k] for k in ("shot", "task_id")):
            raise ValueError("Cover must match the selected shot")
        if any(matches[0]["result"][k] != cover[k] for k in ("key", "sha256")):
            raise ValueError("Cover must reference the selected result")
    for example in recipe["evidence"]:
        checked_asset(root, example["base"])
        checked_asset(root, example["submitted_prompt"])
        checked_asset(root, example["result"])
        receipt = json.loads(checked_asset(root, example["receipt"]).read_text(encoding="utf-8"))
        if receipt["status"] != "completed" or receipt["task_id"] != example["task_id"]:
            raise ValueError(f"Task mismatch: {example['task_id']}")
        result = receipt["result"]
        if cover and example["task_id"] == cover["task_id"] and result["artifact_id"] != cover["artifact_id"]:
            raise ValueError("Cover artifact mismatch")
        if result["sha256"] != example["result"]["sha256"]:
            raise ValueError(f"Receipt digest mismatch: {example['task_id']}")
        dimensions = [result["metadata"][key] for key in ("width", "height")]
        if dimensions != example["dimensions"]:
            raise ValueError(f"Dimension mismatch: {example['task_id']}")


def prompt_text(root, record):
    text = checked_asset(root, record).read_text(encoding="utf-8-sig").strip()
    if not text or re.search(r"^## ", text, re.M):
        raise ValueError("Missing prompt or ambiguous heading")
    return text


def preflight(recipe, root):
    refs = recipe["references"]
    source = extract(checked_asset(root, refs["image"]))
    index = refs.get("index")
    if type(index) is not int or index < 0:
        raise ValueError("Require the verified source index")
    source["index"] = index
    source["job_url"] += f"?index={index}"
    for field in ("job_url", "parameters"):
        if refs.get(field) != source[field]:
            raise ValueError(f"Source {field} does not match PNG")
    if prompt_text(root, refs["original_prompt"]) != source["prompt"]:
        raise ValueError("Source prompt does not match PNG")
    evidence = recipe["evidence"]
    count = len(evidence)
    numbers = [e["shot"] for e in evidence]
    if not numbers or any(not re.fullmatch(r"(?:0[1-9]|[1-9][0-9]+)", s) for s in numbers):
        raise ValueError("Require at least one numbered shot (01, 02, ...)")
    if numbers != sorted(set(numbers), key=int):
        raise ValueError("Require unique shots in ascending order")
    if len({e["base"]["sha256"] for e in evidence}) != 1:
        raise ValueError("Expected one common identity reference")
    if len({e["task_id"] for e in evidence}) != count or len({e["result"]["sha256"] for e in evidence}) != count:
        raise ValueError("Expected distinct base tasks and images for each shot")
    for e in evidence:
        prompt_text(root, e["submitted_prompt"])
        result = json.loads(checked_asset(root, e["receipt"]).read_bytes())["result"]
        meta = result["metadata"]
        if (meta["engine"], meta["channel"], meta["task_id"]) != ("codex", "chatgpt", e["task_id"]):
            raise ValueError(f"Invalid ChatGPT receipt for {e['shot']}")
    if not recipe.get("cover"):
        raise ValueError("Missing selected cover")
    return source


def checked_edit(root, shot, execution, source):
    """Check the actual input/output receipt, not just the declared provider."""
    edit = shot["mj_edit"]
    base = json.loads(checked_asset(root, shot["receipt"]).read_bytes())["result"]
    receipt = json.loads(checked_asset(root, edit["receipt"]).read_bytes())
    request, result = receipt["request"], receipt["result"]
    meta = result["metadata"]
    task = edit["task_id"]
    if not task or receipt["status"] != "completed" or receipt["task_id"] != task:
        raise ValueError(f"Missing completed MJ edit for {shot['shot']}")
    if meta["task_id"] != task or result["task_id"] != task:
        raise ValueError("MJ response belongs to another task")
    if request["source_artifact_id"] != base["artifact_id"] or request["source_sha256"] != base["sha256"]:
        raise ValueError(f"Wrong MJ input for {shot['shot']}")
    if request["tool"] != "image.edit" or not request["model"].startswith("midjourney-"):
        raise ValueError("Expected Midjourney Edit")
    if request["engine"] not in ("apimart", "midjourney") or meta["engine"] != request["engine"] or meta["channel"] != request["engine"]:
        raise ValueError("Unexpected MJ channel")
    if not execution or any(request[k] != v for k, v in execution.items()):
        raise ValueError("Edit settings differ from recipe")
    job = source["job_url"].split("?")[0].rsplit("/", 1)[1]
    if request["sref"] != f"https://cdn.midjourney.com/{job}/0_{source['index']}.png":
        raise ValueError("Style reference differs from the source Job")
    text = prompt_text(root, edit["submitted_prompt"])
    if request["prompt_sha256"] != edit["submitted_prompt"]["sha256"] or request["prompt"].strip() != text:
        raise ValueError("MJ submitted prompt mismatch")
    checked_asset(root, edit["result"])
    if receipt["selected"]["artifact_id"] != result["artifact_id"] or not result["artifact_id"]:
        raise ValueError("Expected the primary MJ image")
    if receipt["selected"]["sha256"] != result["sha256"] or result["sha256"] != edit["result"]["sha256"]:
        raise ValueError("MJ result digest mismatch")
    if edit["dimensions"] != [meta["width"], meta["height"]]:
        raise ValueError("MJ dimensions mismatch")
    rating = json.loads(checked_asset(root, edit["rating"]).read_bytes())
    if (rating["task_id"], rating["version_id"], rating["status"], rating["rating"]) != (task, result["artifact_id"], "ok", "general"):
        raise ValueError("MJ output lacks a matching general rating")
    return text


def build_manifest(recipe, root, source):
    shots, media = [], []
    refs = recipe["references"]
    prompts = {"MJ · 来源原词": source["prompt"] + " " + source["parameters"]}
    tasks = {e["task_id"] for e in recipe["evidence"]}

    def add(record, label, step):
        media.append(dict(key=record["key"], sha256=record["sha256"], label=label,
                          stepLabel=step, mediaRole="image_item"))

    for e in recipe["evidence"]:
        if not e.get("mj_edit"):
            raise ValueError("Missing MJ Edit evidence. ChatGPT shots alone cannot be published")
        edit = e["mj_edit"]
        title = f"{e['shot']} / {e['title']}"
        prompts["ChatGPT · " + title] = prompt_text(root, e["submitted_prompt"])
        prompts["MJ Edit · " + title] = checked_edit(root, e, recipe["mj_execution"], source)
        tasks.add(edit["task_id"])
        shots.append(dict(title=title, story=recipe["display_name"], base=e["result"]["sha256"],
                          result=edit["result"]["sha256"]))
        add(e["result"], title + " 底图", "base")
        add(edit["result"], title + " 效果图", "result")
    identity = recipe["evidence"][0]["base"]
    add(identity, "角色定妆照", "identity")
    add(refs["image"], "Style 来源图", "source")
    if len(tasks) != 2 * len(shots) or len({m["sha256"] for m in media}) != 2 * len(shots) + 2:
        raise ValueError("Require distinct tasks and images across all comparisons and references")
    cover = recipe["cover"]["sha256"]
    media.sort(key=lambda m: m["sha256"] != cover)
    if media[0]["sha256"] != cover:
        raise ValueError("Cover absent from publication")
    media[0]["mediaRole"] = "cover"
    definition = dict(id=recipe["style_id"], name=recipe["display_name"], tags=recipe["tags"],
                      summary=recipe["summary"], source=source["job_url"], cover=cover, shots=shots,
                      references=[dict(title="Style 来源图", sha256=refs["image"]["sha256"]),
                                  dict(title="角色定妆照", sha256=identity["sha256"])])
    prompt = "\n\n".join(f"## {name}\n{text}" for name, text in prompts.items())
    return dict(definition=definition, prompt=prompt, media=media, source=source["job_url"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipe", type=Path)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--version")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--preflight", action="store_true", help="Check sources and ChatGPT inputs before MJ Edit")
    mode.add_argument("--manifest", type=Path, help="Export only verified complete Hub comparisons")
    args = parser.parse_args()
    try:
        data = json.loads(args.recipe.read_text(encoding="utf-8"))
        verify(data, args.assets, args.version)
        if args.preflight or args.manifest:
            root = args.assets.resolve()
            source = preflight(data, root)
            if args.manifest:
                manifest = build_manifest(data, root, source)
                with args.manifest.open("x", encoding="utf-8") as output:
                    json.dump(manifest, output, indent=2, ensure_ascii=False)
    except (ValueError, OSError, KeyError, TypeError, zlib.error) as error:
        parser.exit(1, f"Recipe check failed: {error}\n")
    scope = "preflight only" if args.preflight else "archive only"
    if args.manifest:
        scope = f"{len(manifest['media'])} images, {2 * len(data['evidence']) + 1} prompts"
    print(f"{data['style_id']} {data['recipe_version']}: {len(data['evidence'])} verified examples ({scope})")
