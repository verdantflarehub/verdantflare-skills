"""Freeze local MJ edit requests and reconcile their normalized receipts."""
import argparse
import hashlib
import json
import re
from pathlib import Path

import yaml

from check_recipe import checked_asset, verify


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def read(path):
    return yaml.safe_load(path.read_text(encoding="utf-8-sig"))


REMOVED_CONTROLS = {
    "budget_limit", "budget_unit", "price_ceiling", "total_budget", "budget_per_call",
    "points", "platform_points", "budget", "quote_id", "approval", "approved",
    "approval_id", "budget_approved",
}


def compile_batch(recipe, folder, assets):
    removed = REMOVED_CONTROLS.intersection(recipe["execution"])
    if removed:
        raise ValueError("unsupported_parameter: " + min(removed))
    return _build_jobs(recipe, folder, assets)


def _build_jobs(recipe, folder, assets):
    root = assets.resolve()
    style = read(folder / "Style.yaml")
    if "speed" in recipe["execution"]:
        raise ValueError("Remove speed from the recipe. Studio owns queue selection.")
    verify(recipe, root, style["recipe_version"])
    if (style["style_id"] != recipe["style_id"] or not isinstance(style["shots"], list)
            or not style["shots"] or not style["recipe_version"]):
        raise ValueError("Invalid style or empty batch")
    refs = [recipe["references"], *recipe.get("additional_references", [])]
    for ref in refs:
        source = checked_asset(root, ref["image"])
        info = read(checked_asset(root, ref["original_prompt"]))
        if (info["sources"]["url"] != ref["job_url"] or info["sources"]["file"] != source.name
                or not ref["job_url"].endswith("?index=" + str(ref["index"]))
                or not info["generation"]["midjourney"]["prompt"].strip()):
            raise ValueError("Source reference mismatch")
    seen = {r["image"]["sha256"] for r in refs}
    jobs = {}
    for key in style["shots"]:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", key) or key in jobs:
            raise ValueError("Invalid or duplicate shot")
        sub = folder / key
        shot, render = read(sub / "Shot.yaml"), read(sub / "Render.yaml")
        if (shot["id"] != key or render["shot_id"] != key or shot["style_id"] != style["style_id"]
                or render["source"] != "A" or render["region"] != "full"):
            raise ValueError("Shot or source mismatch")
        checked_asset(root, shot["source"])
        sha = shot["source"]["sha256"]
        if sha in seen or not shot["preserve"].strip() or not render["prompt"].strip():
            raise ValueError("Duplicate image or empty instructions")
        seen.add(sha)
        job = dict(shot=key, source=shot["source"], recipe_sha256=digest(recipe),
                   reference_sha256=[r["image"]["sha256"] for r in refs],
                   settings=recipe["execution"], prompt=" ".join(
                       [recipe["prompt_template"], shot["preserve"], render["prompt"]]))
        if re.search(r"(?<!\S)--(?:fast|relax(?:ed)?|turbo|speed)(?=\s|=|$)", job["prompt"], re.I):
            raise ValueError("Remove queue flags from the prompt. Studio owns queue selection.")
        job["request_key"] = "mjstyle-" + digest(job)[:32]
        jobs[key] = job
    return jobs


def reconcile(jobs, receipts, assets):
    remaining = jobs.copy()
    tasks = set()
    images = {j["source"]["sha256"] for j in jobs.values()}
    images.update(sha for j in jobs.values() for sha in j["reference_sha256"])
    for row in receipts:
        job = remaining.pop(row["shot"], None)
        if (not job or row["status"] != "completed" or not row["task_id"]
                or row["task_id"] in tasks or row["request_key"] != job["request_key"]
                or row["source_sha256"] != job["source"]["sha256"] or row["prompt"] != job["prompt"]):
            raise ValueError("Receipt mismatch")
        checked_asset(assets.resolve(), row["result"])
        if row["result"]["sha256"] in images:
            raise ValueError("Reused result")
        tasks.add(row["task_id"])
        images.add(row["result"]["sha256"])
    if remaining:
        raise ValueError("Missing shots: " + ", ".join(remaining))


def verify_receipts(recipe, folder, assets, receipts):
    # The original settings participate in both hashes. Never emit a legacy
    # batch as executable jobs or silently strip fields and change its keys.
    jobs = _build_jobs(recipe, folder, assets)
    reconcile(jobs, receipts, assets)
    if REMOVED_CONTROLS.intersection(recipe["execution"]):
        return {"verified_shots": list(jobs), "reconciliation_only": True}
    return jobs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("recipe", "folder", "assets"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--receipts", type=Path)
    args = parser.parse_args()
    recipe = json.loads(args.recipe.read_text(encoding="utf-8"))
    if args.receipts:
        result = verify_receipts(recipe, args.folder, args.assets, json.loads(args.receipts.read_text(encoding="utf-8")))
    else:
        result = compile_batch(recipe, args.folder, args.assets)
    print(json.dumps(result, ensure_ascii=False, indent=2))
