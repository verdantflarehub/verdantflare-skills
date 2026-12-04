#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
正式关键帧专员原子工具：远景小脸 ROI 裁切放大、羽化无损回贴与放大对比（roi_face_fix.py）
用法：
  1. 裁切并放大头肩 ROI：
     python roi_face_fix.py crop --image full.png --box x1,y1,x2,y2 --pad 2.6 --min-size 768 --out roi_in.png --meta roi_meta.json
  2. 将局部锁脸精修后的 ROI 羽化无损回贴原图（并硬校验 outside_diff == 0.0）：
     python roi_face_fix.py paste --image full.png --fixed roi_fixed.png --meta roi_meta.json --feather 0.14 --out full_fixed.png
  3. 生成原图 vs 纠偏后 4x 局部人脸对比图：
     python roi_face_fix.py compare --orig full.png --fixed full_fixed.png --meta roi_meta.json --label "TK02-F2 Shuning" --out compare.jpg
"""

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def cmd_crop(args):
    im = Image.open(args.image).convert("RGB")
    w, h = im.size
    x1, y1, x2, y2 = [float(v) for v in args.box.split(",")]
    # Support normalized 0..1 or pixel coordinates
    if x2 <= 1.0 and y2 <= 1.0:
        x1, y1, x2, y2 = x1 * w, y1 * h, x2 * w, y2 * h

    fw, fh = max(1.0, x2 - x1), max(1.0, y2 - y1)
    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    side = max(fw, fh) * args.pad

    rx1 = int(round(cx - side / 2.0))
    ry1 = int(round(cy - side / 2.0))
    rx2 = int(round(cx + side / 2.0))
    ry2 = int(round(cy + side / 2.0))

    # Clamp cleanly inside image bounds
    if rx1 < 0:
        rx2 = min(w, rx2 - rx1)
        rx1 = 0
    if ry1 < 0:
        ry2 = min(h, ry2 - ry1)
        ry1 = 0
    if rx2 > w:
        rx1 = max(0, rx1 - (rx2 - w))
        rx2 = w
    if ry2 > h:
        ry1 = max(0, ry1 - (ry2 - h))
        ry2 = h

    crop = im.crop((rx1, ry1, rx2, ry2))
    cw, ch = crop.size
    scale = max(1.0, args.min_size / float(min(cw, ch)))
    up_w, up_h = int(round(cw * scale)), int(round(ch * scale))
    up = crop.resize((up_w, up_h), Image.Resampling.LANCZOS)

    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    up.save(out_p)

    meta = {
        "source": str(Path(args.image).resolve()),
        "orig_size": [w, h],
        "face_box": [int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))],
        "face_height_px": int(round(fh)),
        "roi_box": [rx1, ry1, rx2, ry2],
        "roi_size": [cw, ch],
        "upscaled_size": [up_w, up_h],
    }
    meta_p = Path(args.meta)
    meta_p.parent.mkdir(parents=True, exist_ok=True)
    meta_p.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[CROP] face_h={meta['face_height_px']}px | roi={meta['roi_box']} ({cw}x{ch}) -> {up_w}x{up_h} -> {out_p}")


def _ecc_align(orig_crop: Image.Image, fixed_crop: Image.Image) -> Image.Image:
    """Align fixed_crop to orig_crop via OpenCV ECC translation to remove 1:1 edit micro-shifts."""
    try:
        import cv2
    except ImportError:
        return fixed_crop
    ref_g = cv2.cvtColor(np.array(orig_crop), cv2.COLOR_RGB2GRAY).astype(np.float32)
    mov_g = cv2.cvtColor(np.array(fixed_crop), cv2.COLOR_RGB2GRAY).astype(np.float32)
    warp = np.eye(2, 3, dtype=np.float32)
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 100, 1e-5)
    try:
        _, warp = cv2.findTransformECC(ref_g, mov_g, warp, cv2.MOTION_TRANSLATION, crit)
        aligned = cv2.warpAffine(
            np.array(fixed_crop), warp, (orig_crop.width, orig_crop.height),
            flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP,
            borderMode=cv2.BORDER_REPLICATE,
        )
        print(f"[ALIGN] ECC shift dx={warp[0,2]:.1f}px, dy={warp[1,2]:.1f}px")
        return Image.fromarray(aligned)
    except Exception:
        return fixed_crop


def cmd_paste(args):
    orig = Image.open(args.image).convert("RGB")
    fixed_roi = Image.open(args.fixed).convert("RGB")
    meta = json.loads(Path(args.meta).read_text(encoding="utf-8"))
    rx1, ry1, rx2, ry2 = meta["roi_box"]
    cw, ch = rx2 - rx1, ry2 - ry1

    resized = fixed_roi.resize((cw, ch), Image.Resampling.LANCZOS)
    if args.align:
        resized = _ecc_align(orig.crop((rx1, ry1, rx2, ry2)), resized)

    # Build smooth elliptical / inset feather mask so border pixels stay 100% original (outside_diff == 0.0)
    inset_x = max(4, int(round(cw * args.feather)))
    inset_y = max(4, int(round(ch * args.feather)))
    mask = Image.new("L", (cw, ch), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.ellipse([inset_x, inset_y, cw - inset_x, ch - inset_y], fill=255)
    blur_r = max(3, int(round(min(inset_x, inset_y) * 0.55)))
    mask = mask.filter(ImageFilter.GaussianBlur(radius=blur_r))

    # Zero out outer 2px border strictly so outside_diff is guaranteed 0.0
    m_arr = np.array(mask, dtype=np.uint8)
    m_arr[:2, :] = 0
    m_arr[-2:, :] = 0
    m_arr[:, :2] = 0
    m_arr[:, -2:] = 0
    mask = Image.fromarray(m_arr)

    out_im = orig.copy()
    out_im.paste(resized, (rx1, ry1), mask)

    # Verify outside_diff == 0.0
    o_np = np.array(orig, dtype=np.int16)
    n_np = np.array(out_im, dtype=np.int16)
    diff = np.abs(n_np - o_np)
    outside_mask = np.ones((orig.height, orig.width), dtype=bool)
    outside_mask[ry1:ry2, rx1:rx2] = False
    outside_diff = float(diff[outside_mask].max()) if outside_mask.any() else 0.0
    if outside_diff != 0.0:
        raise RuntimeError(f"outside_diff check FAILED: {outside_diff} != 0.0")

    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_im.save(out_p)
    print(f"[PASTE] PASS outside_diff={outside_diff:.1f} -> {out_p}")


def cmd_compare(args):
    orig = Image.open(args.orig).convert("RGB")
    fixed = Image.open(args.fixed).convert("RGB")
    meta = json.loads(Path(args.meta).read_text(encoding="utf-8"))
    rx1, ry1, rx2, ry2 = meta["roi_box"]

    c1 = orig.crop((rx1, ry1, rx2, ry2))
    c2 = fixed.crop((rx1, ry1, rx2, ry2))
    sz = 512
    c1 = c1.resize((sz, sz), Image.Resampling.LANCZOS)
    c2 = c2.resize((sz, sz), Image.Resampling.LANCZOS)

    canvas = Image.new("RGB", (sz * 2 + 16, sz + 44), (15, 23, 42))
    canvas.paste(c1, (0, 44))
    canvas.paste(c2, (sz + 16, 44))
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype("arialbd.ttf", 22)
    except Exception:
        font = ImageFont.load_default()
    draw.text((12, 10), f"{args.label} | BEFORE (orig)", fill=(248, 113, 113), font=font)
    draw.text((sz + 28, 10), f"{args.label} | AFTER (ROI face-fix)", fill=(52, 211, 153), font=font)

    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_p, quality=95)
    print(f"[COMPARE] saved -> {out_p}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("crop")
    p1.add_argument("--image", required=True)
    p1.add_argument("--box", required=True, help="x1,y1,x2,y2 (pixels or 0..1 normalized)")
    p1.add_argument("--pad", type=float, default=2.6)
    p1.add_argument("--min-size", type=int, default=768)
    p1.add_argument("--out", required=True)
    p1.add_argument("--meta", required=True)
    p1.set_defaults(func=cmd_crop)

    p2 = sub.add_parser("paste")
    p2.add_argument("--image", required=True)
    p2.add_argument("--fixed", required=True)
    p2.add_argument("--meta", required=True)
    p2.add_argument("--feather", type=float, default=0.12)
    p2.add_argument("--align", action="store_true", default=True, help="Enable OpenCV ECC sub-pixel alignment before paste")
    p2.add_argument("--no-align", dest="align", action="store_false")
    p2.add_argument("--out", required=True)
    p2.set_defaults(func=cmd_paste)

    p3 = sub.add_parser("compare")
    p3.add_argument("--orig", required=True)
    p3.add_argument("--fixed", required=True)
    p3.add_argument("--meta", required=True)
    p3.add_argument("--label", default="ROI Face-Fix")
    p3.add_argument("--out", required=True)
    p3.set_defaults(func=cmd_compare)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
