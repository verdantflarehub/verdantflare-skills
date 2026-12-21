"""Composite instance-rendered PNGs with the GT half of Route D holdouts."""
import argparse
from pathlib import Path

from PIL import Image, ImageOps


def overlay_gray(gt, gray, mask, edge):
    """Mix visible geometry only. Keep source colours and a two-tone outline."""
    from PIL import ImageFilter

    def alpha(layer):
        return layer.convert("L").resize(gt.size, Image.Resampling.LANCZOS)

    tone = gray.resize(gt.size, Image.Resampling.LANCZOS).convert("RGB")
    result = Image.blend(gt, Image.composite(tone, gt, alpha(mask)), .32)
    result.paste((39, 50, 58), mask=alpha(edge.filter(ImageFilter.MaxFilter(5))))
    result.paste((255, 252, 235), mask=alpha(edge))
    return result


def composite(source, renders, output):
    panels = sorted((source / "held_out_comparisons").glob("cmp_frame_*.png"))
    if not panels:
        raise FileNotFoundError("No held-out comparisons")
    output.mkdir(parents=True, exist_ok=True)
    for panel in panels:
        name = panel.name.removeprefix("cmp_")
        with Image.open(panel) as pair, Image.open(renders / name) as render:
            gt = pair.crop((0, 0, pair.width // 2, pair.height)).convert("RGB")
            if abs(render.width/render.height - gt.width/gt.height) > 0.005:
                raise ValueError(f"Aspect mismatch: {name}")
            gray = render.convert("RGBA").resize(gt.size, Image.Resampling.LANCZOS)
            shade = ImageOps.autocontrast(gray.convert("L")).convert("RGB")
            blend = Image.composite(shade, gt, gray.getchannel("A"))
            sheet = Image.new("RGB", (3 * gt.width, gt.height))
            for i, img in enumerate((gt, Image.blend(gt, blend, 0.5), shade)):
                sheet.paste(img, (i * gt.width, 0))
            sheet.save(output / ("overlay_" + name))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("source", "renders", "output"):
        parser.add_argument(arg, type=Path)
    composite(**vars(parser.parse_args()))
