"""2.B2 bathroom and closet variant. Dimensions use drawing coordinates (east, south, up)."""

import json
import sys
from pathlib import Path

import build_2b2 as b
import numpy as np
from composite_holdouts import overlay_gray
from PIL import Image


def build(spec):
    b.pieces.clear()
    b.windows.clear()
    b.doors.clear()
    b.shell(True)
    b.fixtures(True)
    omit = {
        "Vanity",
        "Vanity top",
        "Basin",
        "Basin bowl",
        "Tap",
        "Mirror",
        "WC tank",
        "WC",
        "Wardrobe back",
        "Wardrobe side",
        "Hanging rail",
        "Shower rail",
        "Shower frame",
        "Shower pan",
        "Bathtub",
        "Bath rim",
        "Riser",
        "Showerhead",
    }
    b.pieces[:] = [p for p in b.pieces if p[1] not in omit]
    f = b.fixture
    for side in "AB":
        v = spec[side]
        wall = 0.17 if side == "A" else 11.09
        sign = 1 if side == "A" else -1

        def x(d, wall=wall, sign=sign):
            return wall + sign * d

        def add(name, d, y, D, Y, z, Z):
            f(name, min(x(d), x(D)), y, max(x(d), x(D)), Y, z, Z)

        start, end, depth, height = v["top"]
        add("Vanity", 0.01, start, depth - 0.04, end, 0.105, height - 0.04)
        add("Plinth", 0.01, start, depth - 0.10, end, 0, 0.105)
        add("Vanity top", 0, start, depth, end, height - 0.04, height)
        add("Backsplash", 0, start, 0.023, end, height, height + 0.102)
        add("Linen tower", 0, v["tower_start"], depth - 0.02, start, 0, v["tower"])
        for h in [0.26, 0.51, 0.87, 1.83]:
            add(
                "Tower molding",
                depth - 0.02,
                v["tower_start"] + 0.01,
                depth - 0.009,
                start - 0.01,
                h,
                h + 0.015,
            )
        for y in [
            start + 0.018,
            (start + end) / 2 - 0.16,
            (start + end) / 2 + 0.16,
            end - 0.018,
        ]:
            add(
                "Cabinet trim",
                depth - 0.04,
                y,
                depth - 0.03,
                y + 0.012,
                0.12,
                height - 0.05,
            )
        for z in [0.31, 0.51, 0.71]:
            add(
                "Drawer",
                depth - 0.04,
                (start + end) / 2 - 0.16,
                depth - 0.03,
                (start + end) / 2 + 0.16,
                z,
                z + 0.009,
            )
        width, z, Z = v["mirror"]
        for y in v["centres"]:
            add("Mirror", 0.006, y - width / 2, 0.028, y + width / 2, z, Z)
            add("Basin", 0.15, y - 0.236, 0.46, y + 0.236, height, height + 0.004)
            b.post("Tap", x(0.095), y, 0.024, height, height + 0.166)
        y = v["wc"]
        add("WC tank", 0.026, y - 0.218, 0.205, y + 0.218, 0, 0.766)
        b.post("WC", x(0.456), y, 0.286, 0.27, 0.445, 0.19)
        b.post("Pedestal", x(0.38), y, 0.206, 0, 0.29, 0.136)
        left, right = v["door"]
        Y = v["jamb"]
        for a, c in [(left - 0.055, left), (right, right + 0.055)]:
            f("Door casing", a, Y - 0.026, c, Y, 0, 2.1)
        f("Door trim", left, Y - 0.026, right, Y, 2.05, 2.105)
        a, C, y, front, low, high = v["shelf"]
        for h in (low, high):
            f("Wardrobe back", a, front, C, y, h, h + 0.035)
            f(
                "Hanging rail",
                a + 0.03,
                front + 0.04,
                C - 0.03,
                front + 0.066,
                h - 0.076,
                h - 0.05,
            )
        side_x = a if side == "A" else C - 0.36
        f(
            "Wardrobe side",
            side_x,
            Y + 0.13,
            side_x + 0.36,
            front,
            high - 0.35,
            high - 0.315,
        )
        f(
            "Side rod",
            side_x + (0.30 if side == "A" else 0.045),
            Y + 0.16,
            side_x + (0.324 if side == "A" else 0.069),
            front,
            high - 0.424,
            high - 0.40,
        )
        if side == "A":
            f("Wardrobe return", C - 0.36, 8.39, C, front, high - 0.35, high - 0.315)
            f(
                "Return rail",
                C - 0.32,
                8.41,
                C - 0.294,
                front,
                high - 0.424,
                high - 0.40,
            )
    a, y, c, Y, h = spec["tub"]
    f("Bathtub", a, y, c, Y, 0, 0.18)
    for x0, y0, x1, y1 in [
        (a, y, a + 0.085, Y),
        (c - 0.085, y, c, Y),
        (a + 0.085, y, c - 0.085, y + 0.10),
        (a + 0.085, Y - 0.10, c - 0.085, Y),
    ]:
        f("Bath rim", x0, y0, x1, y1, 0.18, h)
    a, y, c, Y, h = spec["shower"]
    f("Shower pan", a, y, c, Y, 0, 0.042)
    f("Shower bench", a, Y - 0.295, c - 0.035, Y, 0.04, 0.40)
    for s in [y + 0.008, Y - 0.008]:
        f("Shower edge", c - 0.016, s - 0.008, c, s + 0.008, 0.04, h)
    f("Shower threshold", c - 0.052, y, c, Y, 0.04, 0.095)
    f("Shower handle", c, 6.386, c + 0.04, 6.416, 0.88, 1.12)
    f("Tub spout", 2.435, 6.11, 2.485, 6.28, 0.53, 0.57)
    for x, y in [(2.46, 6.135), (8.53, 5.565)]:
        b.post("Riser", x, y, 0.018, 0.61, 2.14)
        b.post("Showerhead", x, y + 0.1, 0.105, 2.09, 2.14)


def render(root, spec, poses, transforms, targets):
    build(spec)
    renderer = b.Renderer(False)
    out = root / "overlays"
    out.mkdir(exist_ok=True)
    if "--export" in sys.argv:
        from draw_2b2 import plan

        dst = root / "revised"
        dst.mkdir(exist_ok=True)
        b.export(dst, np.eye(4), "2B2.glb")
        plan(dst, Path("C:/Windows/Fonts/msyh.ttc"), None, dict(vars(b), wet=spec))
        b.views(dst)
        for key, eye, aim in [
            ("A", (1.68, 5.91, 1.39), (0.17, 5.91, 1.14)),
            ("B", (9.35, 5.91, 1.39), (11.09, 5.91, 1.14)),
        ]:
            renderer.perspective(eye, aim, 392 if key == "A" else 503).save(
                dst / ("vanity_" + key + ".png")
            )
    for key, ticks in targets.items():
        T = np.array(transforms[key]["matrix"])
        for t in ticks:
            c = poses[str(t)]
            assert [c["model"], c["segment"]] == transforms[key]["id"]
            P = T @ c["pose"]
            axes = P[:3, :3] / np.linalg.norm(P[:3, 0])
            gt = Image.open(root / f"survey/{t}.jpg").convert("RGB")
            layers = renderer.image(
                (1280, 720), P[:3, 3], axes, np.array(c["K"][:4]), True
            )
            overlay_gray(gt, *layers).save(out / f"{key}_{t}.png")


if __name__ == "__main__":
    root = Path(sys.argv[1])

    def doc(key):
        return json.loads((root / (key + ".json")).read_bytes())

    render(
        root, doc("geometry"), doc("survey/poses"), doc("transforms"), doc("targets")
    )
