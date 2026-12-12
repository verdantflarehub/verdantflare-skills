"""Validate a local style recipe and recover its evidence from the asset root."""

import argparse
import hashlib
import json
import re
from pathlib import Path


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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipe", type=Path)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--version")
    args = parser.parse_args()
    try:
        data = json.loads(args.recipe.read_text(encoding="utf-8"))
        verify(data, args.assets, args.version)
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(1, f"Recipe check failed: {error}\n")
    print(f"{data['style_id']} {data['recipe_version']}: {len(data['evidence'])} verified examples")
