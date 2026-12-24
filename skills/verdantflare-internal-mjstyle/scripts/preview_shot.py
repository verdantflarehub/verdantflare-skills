"""Preview trusted local YAML shot templates without invoking image services."""
import json
import sys
from pathlib import Path

import yaml


def preview(folder):
    style, shot, render = (
        yaml.safe_load((folder / f"{name}.yaml").read_text(encoding="utf-8"))
        for name in ("Style", "Shot", "Render")
    )
    if style["id"] != shot["style_id"] or shot["id"] != render["shot_id"]:
        raise ValueError("Style or shot mismatch")
    camera = shot["camera"]
    for key in ("full_frame_mm", "f_number", "distance_m"):
        if not camera[key] > 0:
            raise ValueError(key)
    context = dict(style=style, shot=shot, camera=camera, light=shot["lighting"])
    prompts = {"A": render["A"]["prompt"].format_map(context)}
    mj = render["mj"]
    if "speed" in (mj["settings"] or {}):
        raise ValueError("Remove speed from render settings. Studio owns queue selection.")
    for variant in ("B", "C"):
        edit = mj[variant]
        if edit["source"] != "A":
            raise ValueError("Each edit must start from A")
        prompts[variant] = mj["preserve"] + edit["prompt"].format_map(context)
    return dict(shot=shot["id"], identity_ref=shot["identity_ref"], prompts=prompts,
                regions={v: mj[v]["region"] for v in ("B", "C")},
                style_reference=mj["style_reference"], settings=mj["settings"])


if __name__ == "__main__":
    print(json.dumps(preview(Path(sys.argv[1])), ensure_ascii=False, indent=2))
