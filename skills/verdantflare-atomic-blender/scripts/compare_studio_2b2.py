"""Compare downloaded Blender passes to original T1.5 survey frames and offline overlays."""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from composite_holdouts import overlay_gray
from studio_2b2 import VIEWS


def boundaries(gray, ids):
    # Use the colour discontinuity between objects and the normal shading within objects.
    values = np.dstack([np.asarray(ids), np.asarray(gray)[:, :, 0]]).astype(float)
    edges = np.zeros(values.shape[:2], bool)
    for axis in (0, 1):
        change = np.linalg.norm(np.diff(values, axis=axis), axis=-1) > 38
        if axis:
            edges[:, 1:] |= change
        else:
            edges[1:] |= change
    return Image.fromarray(edges.astype("uint8") * 255).filter(ImageFilter.MaxFilter(3))


def coverage(source, target):
    """Fraction of solid ivory outline pixels within four pixels of another outline."""
    def line(img):
        return np.all(np.array(img) == [255, 252, 235], axis=2)

    nearby = Image.fromarray(line(target).astype("uint8")).filter(ImageFilter.MaxFilter(9))
    sampled = np.array(nearby)[line(source)]
    if not sampled.size:
        raise ValueError("No solid edge pixels; check resolution and input images")
    return round(float(sampled.mean()), 4)


def compare(root):
    out = root / "blender"
    results = {}
    sheet = Image.new("RGB", (960, 270 * len(VIEWS)))
    for row, name in enumerate(VIEWS):
        src, key, num = name.split("_")
        folder = "inspection" if src == "021" else "overlays"
        gt = Image.open(root / src / "survey" / f"{int(num)}.jpg").convert("RGB")
        offline = Image.open(root / src / folder / f"{key}_{num}.png").convert("RGB")
        gray = Image.open(out / (name + ".png")).convert("RGBA")
        ids = Image.open(out / (name + "_id.png")).convert("RGB")
        assert gray.size == ids.size == (1280, 720) and offline.size == gt.size
        result = overlay_gray(gt, gray.convert("RGB"), gray.getchannel("A"), boundaries(gray, ids))
        result.save(out / (name + "_overlay.png"))
        results[name] = dict(offline_to_blender=coverage(offline, result),
                             blender_to_offline=coverage(result, offline))
        for col, img in enumerate([offline, result]):
            sheet.paste(img.resize((480, 270)), (col * 480, row * 270))
    sheet.save(out / "compare.jpg", quality=95)
    (out / "edge_coverage.json").write_text(json.dumps(results, indent=2))
    return results


if __name__ == "__main__":
    print(compare(Path(sys.argv[1])))
