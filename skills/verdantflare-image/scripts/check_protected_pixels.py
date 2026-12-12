#!/usr/bin/env python3
"""Verify a frozen binary edit mask; pixel preservation is not semantic approval.

Requires ffmpeg and ffprobe on PATH. Black protects, white allows editing.
No resizing, registration, tolerance, automatic mask expansion or generation.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def decode(path):
    metadata = subprocess.run(
        ['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
         'stream=width,height', '-of', 'json', str(path)],
        check=True, capture_output=True, timeout=30)
    stream = json.loads(metadata.stdout)['streams'][0]
    width, height = stream['width'], stream['height']
    if width <= 0 or height <= 0 or width * height > 50_000_000:
        raise ValueError('invalid_dimensions')
    raw = subprocess.run(
        ['ffmpeg', '-v', 'error', '-i', str(path), '-frames:v', '1',
         '-f', 'rawvideo', '-pix_fmt', 'rgba', '-'],
        check=True, capture_output=True, timeout=60).stdout
    if len(raw) != width * height * 4:
        raise ValueError('invalid_decoded_size')
    return width, height, raw


def inspect(source, candidate, mask, source_sha256, mask_sha256, regions=()):
    if digest(source) != source_sha256 or digest(mask) != mask_sha256:
        raise ValueError('frozen_input_digest_mismatch')
    width, height, before = decode(source)
    cw, ch, after = decode(candidate)
    mw, mh, masking = decode(mask)
    if (width, height) != (cw, ch) or (width, height) != (mw, mh):
        raise ValueError('dimension_mismatch_no_implicit_registration')
    allowed = []
    for p in range(0, len(masking), 4):
        r, g, b, a = masking[p:p + 4]
        if r not in (0, 255) or (g, b, a) != (r, r, 255):
            raise ValueError('mask_must_be_opaque_binary_rgb')
        allowed.append(r == 255)
    if not any(allowed) or all(allowed):
        raise ValueError('mask_requires_edit_and_protected_pixels')
    changed_protected = changed_allowed = 0
    for i, edit in enumerate(allowed):
        different = before[i * 4:i * 4 + 4] != after[i * 4:i * 4 + 4]
        if different and edit:
            changed_allowed += 1
        elif different:
            changed_protected += 1
    checks = []
    for name, x, y, w, h in regions:
        if not name or w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > width or y + h > height:
            raise ValueError('invalid_protected_region')
        indexes = [row * width + col for row in range(y, y + h) for col in range(x, x + w)]
        if any(allowed[i] for i in indexes):
            raise ValueError('protected_region_overlaps_edit_mask')
        count = sum(before[i * 4:i * 4 + 4] != after[i * 4:i * 4 + 4] for i in indexes)
        checks.append({'name': name, 'xywh': [x, y, w, h], 'changed_pixels': count})
    return {
        'scope': 'fixed-coordinate RGBA pixel preservation only; geometry, identity judgment and approval are separate',
        'source_sha256': source_sha256, 'candidate_sha256': digest(candidate),
        'mask_sha256': mask_sha256, 'size': [width, height],
        'allowed_pixels': sum(allowed), 'protected_pixels': len(allowed) - sum(allowed),
        'changed_protected_pixels': changed_protected, 'changed_allowed_pixels': changed_allowed,
        'protected_regions': checks, 'passed': changed_protected == 0,
    }


def region(value):
    try:
        name, numbers = value.split(':', 1)
        x, y, w, h = map(int, numbers.split(','))
        return name, x, y, w, h
    except ValueError as exc:
        raise argparse.ArgumentTypeError('expected name:x,y,w,h') from exc


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ['source', 'candidate', 'mask', 'source-sha256', 'mask-sha256', 'output']:
        p.add_argument('--' + key, required=True)
    p.add_argument('--region', action='append', type=region, default=[])
    args = p.parse_args()
    try:
        report = inspect(args.source, args.candidate, args.mask,
                         args.source_sha256, args.mask_sha256, args.region)
        code = 0 if report['passed'] else 1
    except (ValueError, OSError, KeyError, IndexError, subprocess.SubprocessError) as exc:
        report = {'passed': False, 'invalid_input': True,
                  'reason': str(exc) if isinstance(exc, ValueError) else type(exc).__name__}
        code = 2
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'exit_code': code}))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
