"""Split a 3x9 (27-angle) character reference sheet into individual crops + 4x Lanczos upscales.

Usage:
    python -X utf8 scripts/split_27grid.py <sheet_image> --out <output_dir> --prefix CH-A
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from PIL import Image


def find_cuts(n: int, total: int, var_arr: np.ndarray) -> list[int]:
    cuts = [0]
    for i in range(1, n):
        center = int(round(i * total / n))
        lo = max(0, center - 8)
        hi = min(total, center + 9)
        best = lo + int(np.argmin(var_arr[lo:hi]))
        cuts.append(best)
    cuts.append(total)
    return cuts


def main() -> int:
    parser = argparse.ArgumentParser(description="Split 3x9 character sheet into 27 crops and 4x upscales.")
    parser.add_argument("sheet", type=Path, help="Input 3x9 sheet image path")
    parser.add_argument("--out", type=Path, required=True, help="Output directory")
    parser.add_argument("--prefix", default="A", help="Tile code prefix (e.g. SN-A -> SN-A-01..27)")
    parser.add_argument("--inset", type=int, default=3, help="Inner trim pixels to strip grid lines")
    parser.add_argument("--scale", type=int, default=4, help="Lanczos upscale factor")
    args = parser.parse_args()

    im = Image.open(args.sheet).convert("RGB")
    w, h = im.size
    arr = np.array(im, dtype=np.float32)

    xs = find_cuts(9, w, arr.std(axis=(0, 2)))
    ys = find_cuts(3, h, arr.std(axis=(1, 2)))

    crops_dir = args.out / "crops"
    up_dir = args.out / "upscaled"
    crops_dir.mkdir(parents=True, exist_ok=True)
    up_dir.mkdir(parents=True, exist_ok=True)

    pitches = [30, 0, -30]
    yaws = [-60, -45, -30, -15, 0, 15, 30, 45, 60]
    manifest = []
    idx = 0
    for r in range(3):
        for c in range(9):
            idx += 1
            code = f"{args.prefix}-{idx:02d}"
            x0, x1 = xs[c] + args.inset, xs[c + 1] - args.inset
            y0, y1 = ys[r] + args.inset, ys[r + 1] - args.inset
            crop = im.crop((x0, y0, x1, y1))
            cw, ch = crop.size
            cp = crops_dir / f"{code}.png"
            crop.save(cp, "PNG")
            up = crop.resize((cw * args.scale, ch * args.scale), Image.Resampling.LANCZOS)
            up_p = up_dir / f"{code}_{args.scale}x.png"
            up.save(up_p, "PNG")
            manifest.append(
                {
                    "code": code,
                    "row": r + 1,
                    "col": c + 1,
                    "pitch": pitches[r],
                    "yaw": yaws[c],
                    "box": [x0, y0, x1, y1],
                    "native_size": [cw, ch],
                    "upscaled_size": [cw * args.scale, ch * args.scale],
                    "crop_sha256": hashlib.sha256(cp.read_bytes()).hexdigest(),
                    "upscaled_sha256": hashlib.sha256(up_p.read_bytes()).hexdigest(),
                }
            )

    manifest_path = args.out / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK: {len(manifest)} tiles -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
