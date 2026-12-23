"""Read-only comparison of MJ candidates against a fixed camera frame."""
import argparse
import json
from PIL import Image, ImageChops, ImageStat


def compare(source, mask, candidate):
    if mask.mode != "L" or mask.size != source.size or "transparency" in mask.info:
        raise ValueError("expected same-size grayscale mask without transparency")
    hist = mask.histogram()
    if not hist[0] or not hist[255] or sum(hist[1:255]):
        raise ValueError("expected both black and white only")
    report = {"source_size": source.size, "candidate_size": candidate.size}
    if source.size != candidate.size:
        return dict(report, status="size_mismatch")
    if any(im.getexif().get(274, 1) != 1 for im in (source, mask, candidate)):
        return dict(report, status="orientation_mismatch")
    diff = ImageChops.difference(source.convert("RGB"), candidate.convert("RGB"))
    r, g, b = diff.split()
    peak = ImageChops.lighter(r, ImageChops.lighter(g, b))
    report["status"] = "review_required"
    for name, area, count in (("outside", ImageChops.invert(mask), hist[0]),
                              ("inside", mask, hist[255])):
        changed = count - peak.histogram(mask=area)[0]
        report[name] = dict(pixels=count, changed=changed, fraction=changed / count,
                            rgb_mae=sum(ImageStat.Stat(diff, area).mean) / 3)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("mask")
    parser.add_argument("candidates", nargs="+")
    args = parser.parse_args()
    failed = False
    with Image.open(args.source) as source, Image.open(args.mask) as mask:
        for path in args.candidates:
            with Image.open(path) as candidate:
                result = compare(source, mask, candidate)
            print(json.dumps(dict(result, candidate=path)))
            failed |= result["status"] != "review_required"
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
