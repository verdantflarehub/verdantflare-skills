"""A4 v4 small fixtures in metres, x east, y toward entrance, z up."""

import itertools
import json
import sys
from pathlib import Path

import cv2
import numpy as np

cache, out = map(Path, sys.argv[1:])
meta = json.loads((cache / "views.json").read_bytes())
parts = []


def box(tag, mat, x, y, z, w, d, h, turn=0):
    assert min(w, d, h) > 0
    parts.append([tag, mat, *[round(t, 5) for t in (x, y, z, w, d, h, turn)]])


def face(tag, x, sign, swap=False):
    def add(kind, col, u, z, w, h, depth=0.014, gap=0, turn=0):
        p = x + sign * (depth / 2 + gap)
        if swap:
            box(tag + "." + kind, col, u, p, z, w, depth, h, turn)
        else:
            box(tag + "." + kind, col, p, u, z, depth, w, h, turn)

    return add


def pull(f, u, z, horizontal=True, length=0.135, col="black", gap=0.03):
    for off in [-length * 0.36, length * 0.36]:
        f(
            "mount",
            col,
            u + off * horizontal,
            z + off * (not horizontal),
            0.012,
            0.012,
            0.025,
            gap,
        )
    f(
        "pull",
        col,
        u,
        z,
        length if horizontal else 0.013,
        0.013 if horizontal else length,
        0.014,
        gap + 0.024,
    )


def panel(f, m, a, b, z, Z, handle=None, glass=False):
    w = b - a - 0.006
    h = Z - z - 0.006
    u = (a + b) / 2
    v = (z + Z) / 2
    q = min(0.052, w * 0.15, h * 0.21)
    f("seam", "reveal", u, v, w + 0.005, h + 0.005, 0.003, 0.001)
    f("inset", "smoke" if glass else m, u, v, w, h, 0.009, 0.004)
    if glass:
        f("glass", "glass", u, v, w - 0.01, h - 0.01, 0.003, 0.014)
    for edge in [-1, 1]:
        f("stile", m, u + edge * (w - q) / 2, v, q, h, 0.014, 0.013)
        f("rail", m, u, v + edge * (h - q) / 2, w - 2 * q, q, 0.014, 0.013)
    if handle == "drawer":
        pull(f, u, v, True, min(w * 0.6, 0.17))
    if handle in ("left", "right"):
        pull(
            f,
            (a + 0.07 if handle == "left" else b - 0.07),
            min(Z - 0.14, z + 0.21) if z > 1 else Z - 0.16,
            False,
            min(0.15, h * 0.6),
        )


def pair(f, m, a, b, z, Z, glass=False):
    mid = (a + b) / 2
    panel(f, m, a, mid, z, Z, None if glass else "right", glass)
    panel(f, m, mid, b, z, Z, None if glass else "left", glass)


def drawers(f, m, a, b, levels):
    for z, Z in itertools.pairwise(levels):
        panel(f, m, a, b, z, Z, "drawer")


# Kitchen
f = face("pantry", 7.36, -1)
for z, Z in [(0.09, 0.89), (0.89, 2.16), (2.16, 2.58)]:
    panel(f, "upper", 5.84, 6.23, z, Z, "right")
f = face("upper", 7.62, -1)
for a, b in [(6.23, 6.56), (6.56, 7.21), (7.21, 7.97), (7.97, 8.74)]:
    if a == 6.23:
        panel(f, "upper", a, b, 2.2, 2.59, glass=True)
    else:
        pair(f, "upper", a, b, 2.2, 2.59, True)
    if a != 6.23:
        pair(f, "upper", a, b, 1.84 if a == 7.21 else 1.42, 2.2)
f = face("wine", 7.62, -1)
f("shadow", "wine", 6.395, 1.81, 0.329, 0.78)
for y in [6.24, 6.55]:
    f("side", "upper", y, 1.81, 0.02, 0.78, 0.055)
for z in [1.43, 2.19]:
    f("edge", "upper", 6.395, z, 0.305, 0.02, 0.055)
for z in [1.62, 2.0]:
    for t in (-1, 1):
        f("diagonal", "upper", 6.395, z, 0.46, 0.019, 0.045, 0.014, t * 0.89)
f = face("lower", 7.38, -1)
drawers(f, "base", 6.23, 6.60, [0.09, 0.28, 0.47, 0.66, 0.855])
for a, b in [(6.60, 7.21), (7.97, 8.74)]:
    pair(f, "base", a, b, 0.09, 0.66)
    panel(f, "base", a, b, 0.66, 0.855, "drawer")
for a, b in [(6.23, 7.21), (7.97, 8.74)]:
    f("toe", "reveal", (a + b) / 2, 0.042, b - a, 0.08)
f = face("island", 6.17, 1)
pair(f, "base", 6.44, 7.46, 0.085, 0.66)
panel(f, "base", 6.44, 7.46, 0.66, 0.845)
f("dishwasher", "steel", 6.08, 0.465, 0.61, 0.76, 0.025)
pull(f, 6.08, 0.77, True, 0.51, "steel")
for y in [5.74, 7.466]:
    f = face("island_end", y, 1 if y > 6 else -1, True)
    f("toe", "base", 5.715, 0.05, 0.91, 0.1, 0.024)
for x in (5.74,):
    face("island_end", 7.466, 1, True)("socket", "trim", x, 0.64, 0.075, 0.122)
f = face("micro", 7.51, -1)
f("oven", "micro", 7.59, 1.63, 0.758, 0.413, 0.011)
pull(f, 7.77, 1.63, False, 0.26, "steel")
f = face("stove", 7.38, -1)
f("controls", "stove", 7.59, 0.786, 0.754, 0.131, 0.025)
f("oven", "appliance", 7.59, 0.432, 0.698, 0.539, 0.027)
f("kick", "steel", 7.59, 0.077, 0.75, 0.141, 0.02)
pull(f, 7.59, 0.676, True, 0.66, "steel")
box("stove.hob", "appliance", 7.648, 7.59, 0.904, 0.592, 0.755, 0.008)
f = face("fridge", 8.68, -1, True)
f("split", "reveal", 6.505, 1.27, 0.009, 1.35)
f("freezer", "reveal", 6.505, 0.594, 0.927, 0.009)
for x in [6.456, 6.556]:
    pull(f, x, 1.19, False, 0.634, "steel")
pull(f, 6.505, 0.52, True, 0.673, "steel")
f("dispenser", "appliance", 6.25, 1.15, 0.243, 0.356)
f("tray", "steel", 6.25, 1.006, 0.21, 0.018, 0.037, 0.015)
pair(face("fridge_top", 8.75, -1, True), "upper", 6.04, 6.97, 1.98, 2.59)
pair(face("return", 8.74, -1, True), "base", 6.97, 7.35, 0.09, 0.848)
for y in (7.35, 7.457):
    box(
        "latch.handle",
        "black",
        4.11,
        y + (0.044 if y > 7.4 else -0.044),
        0.974,
        0.024,
        0.118,
        0.022,
    )
for y in (6.65, 8.166):
    for z in (0.29, 1.04, 1.79):
        box("latch.hinge", "black", 4.059, y, z, 0.024, 0.013, 0.092)
for y in (7.23, 7.30):
    box(
        "towel.mount",
        "steel",
        10.45 if y == 7.23 else 10.94,
        7.645,
        1.34,
        0.025,
        0.07,
        0.025,
    )
box("towel.bar", "steel", 10.695, 7.61, 1.34, 0.525, 0.019, 0.019)
# Bath cabinets
for west in [True, False]:
    label = "A" if west else "B"
    sgn = 1 if west else -1
    f = face("vanity" + label, 0.702 if west else 10.558, sgn)
    for a, b in [(4.81, 5.665), (5.997, 6.84)]:
        pair(f, "vanity", a, b, 0.112, 0.639)
        panel(f, "vanity", a, b, 0.639, 0.837)
    drawers(f, "vanity", 5.665, 5.997, [0.112, 0.313, 0.514, 0.714, 0.838])
    f = face("linen" + label, 0.722 if west else 10.538, sgn)
    a = 4.37 if west else 4.49
    drawers(f, "vanity", a, 4.79, [0.06, 0.27, 0.52, 0.87])
    for z, Z in [(0.87, 1.84), (1.84, 2.297)]:
        panel(f, "vanity", a, 4.79, z, Z, "right")
    f = face("mirror" + label, 0.198 if west else 11.062, sgn)
    for y in (5.23, 6.38):
        for side in [-1, 1]:
            f("frame", "mirrorframe", y + 0.36 * side, 1.633, 0.031, 1.113, 0.027)
            f("frame", "mirrorframe", y, 1.633 + side * 0.543, 0.69, 0.027, 0.027)
        box(
            "tap" + label + ".spout",
            "tap",
            0.327 if west else 10.933,
            y,
            1.033,
            0.151,
            0.028,
            0.026,
        )
        for side in (-1, 1):
            box(
                "tap" + label + ".knob",
                "tap",
                0.265 if west else 10.995,
                y + side * 0.083,
                0.925,
                0.03,
                0.036,
                0.087,
            )
    # Toe board, bath screen
box("bathB.screen", "glass", 9.095, 6.448, 1.081, 0.008, 1.77, 1.99)
# Painted baseboards stop at openings.
for x, s, a, b in [
    (0.17, 1, 0.17, 4.23),
    (3.6, -1, 0.17, 4.23),
    (3.73, 1, 0.17, 4.23),
    (7.41, -1, 0.17, 4.23),
    (7.54, 1, 0.17, 4.23),
    (11.09, -1, 0.17, 4.23),
    (4.05, 1, 5.55, 6.43),
    (4.05, 1, 8.18, 8.34),
]:
    face("skirt", x, s)("run", "skirt", (a + b) / 2, 0.049, b - a, 0.098, 0.016)
for y, a, b in [
    (0.17, 0.17, 1.19),
    (0.17, 2.65, 4.36),
    (0.17, 6.82, 8.1),
    (0.17, 10.44, 11.09),
    (4.23, 0.17, 0.83),
    (4.23, 1.65, 2.29),
    (4.23, 3.14, 3.6),
    (4.23, 9.19, 11.09),
]:
    face("skirt", y, 1 if y < 1 else -1, True)(
        "run", "skirt", (a + b) / 2, 0.049, b - a, 0.098, 0.016
    )
for x, y, z, w in [
    (4.054, 6.63, 2.05, 1.55),
    (9.19, 4.46, 2.05, 0.85),
    (1.76, 4.49, 2.05, 0.84),
]:
    f = face("casing", x, 1 if x == 4.054 else -1)
    for u in [y - 0.032, y + w + 0.032]:
        f("side", "trim", u, z / 2, 0.064, z, 0.026)
    f("top", "trim", y + w / 2, z + 0.032, w + 0.128, 0.064, 0.026)
# Surveyed surface points from 400x225 frames
refs = []


def plates(num, x, sgn, marks):
    row = meta[("wet021_" if num > 1000 else "021_") + str(num)]
    M = np.array(row["pose"])
    f = face("wallplate", x, sgn)
    for u, v, n in marks:
        ray = M[:3, :3] @ np.linalg.solve(row["K"], [u * 3.2, v * 3.2, 1])
        p = M[:3, 3] + ray * ((x - M[0, 3]) / ray[0])
        y, z = -p[1], p[2]
        if num == 240 and y > 4.23:
            y = 4.09
        if num == 637:
            y = min(6.3, max(5.61, y))
        if num == 660 and z < 0.14:
            z = 0.29
        if num in (661, 451) and z < 0.7:
            z = 0.36
        if num == 451 and y < 0:
            y = 0.94
        refs.append([num, u, v, x, round(y, 3), round(z, 3)])
        if not 0.15 < y < 9.4 or not 0.14 < z < 2.4:
            continue
        f("plate", "trim", y, z, 0.076 if n == 1 else 0.122, 0.118, 0.009)
        if n == 0:
            f("thermostat", "appliance", y, z, 0.071, 0.067, 0.008, 0.009)
        elif z > 0.75:
            for j in range(n):
                f(
                    "switch",
                    "skirt",
                    y + (j - (n - 1) / 2) * 0.045,
                    z,
                    0.031,
                    0.065,
                    0.007,
                    0.009,
                )
        else:
            for h in [-0.022, 0.022]:
                for off in [-0.007, 0.007]:
                    f("slot", "reveal", y + off, z + h, 0.003, 0.012, 0.003, 0.009)


plates(637, 4.05, 1, [(143, 105, 0), (119, 105, 1), (165, 105, 1)])
plates(240, 3.73, 1, [(29, 88, 2), (132, 64, 2), (84, 124, 1), (133, 113, 2)])
plates(270, 7.41, -1, [(331, 89, 1), (323, 145, 1)])
plates(470, 11.09, -1, [(119, 132, 1), (255, 132, 1)])
plates(661, 3.60, -1, [(319, 67, 2), (305, 157, 2)])
plates(661, 0.17, 1, [(106, 123, 1)])
plates(451, 7.54, 1, [(21, 147, 1), (127, 71, 2), (132, 157, 2)])
plates(700, 0.17, 1, [(368, 130, 1)])
plates(1400, 11.09, -1, [(234, 124, 1)])
plates(130, 7.95, -1, [(123, 136, 1), (227, 138, 1)])
(out / "parts.json").write_text(json.dumps(parts))
(out / "plates.json").write_text(json.dumps(refs))
print(len(parts), refs)
for n, prefix in [
    (130, ("upper", "wine", "pantry", "lower", "micro", "stove")),
    (1400, ("vanityB", "linenB", "mirrorB", "tapB")),
    (700, ("vanityA", "linenA", "mirrorA", "tapA")),
    (637, ("wallplate", "island_end")),
    (158, ("fridge",)),
    (221, ("island",)),
]:
    key = ("021_" if n < 1000 else "wet021_") + str(n)
    im = cv2.imread(str(cache / (key + ".png")))
    layer = im.copy()
    P = meta[key]["K"] @ np.linalg.inv(meta[key]["pose"])[:3]
    for name, m, x, y, z, w, d, h, t in parts:
        if not name.startswith(prefix) or name.endswith((".slot", ".mount")):
            continue
        if n == 637 and abs(x - 4.05) > 0.1 and "island" not in name:
            continue
        points = np.array(
            [
                [x + i * w / 2, -y + j * d / 2, z + k * h / 2, 1]
                for i in [-1, 1]
                for j in [-1, 1]
                for k in [-1, 1]
            ]
        )
        if t:
            c = np.cos(t)
            s = np.sin(t)
            points[:, 1:3] = (points[:, 1:3] - [-y, z]) @ [[c, -s], [s, c]] + [-y, z]
        a = points @ P.T
        if a[:, 2].min() < 0.15:
            continue
        hull = cv2.convexHull(np.int32(a[:, :2] / a[:, 2:]))
        cv2.polylines(
            layer,
            [hull],
            True,
            (36, 210, 255) if m in ("black", "steel", "mirrorframe") else (80, 237, 74),
            1,
            cv2.LINE_AA,
        )
    cv2.imwrite(
        str(out / f"overlay-{n}.jpg"), cv2.addWeighted(im, 0.38, layer, 0.62, 0)
    )
