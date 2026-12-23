"""A4.1 plane intersections, soffit observations and measured layout. Args: v2 frame cache, output, CJK font."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

cache, out, font = map(Path, sys.argv[1:])
out.mkdir(parents=True, exist_ok=True)
meta = json.loads((cache / "views.json").read_bytes())


def key(n):
    return ("021_" if n < 1000 else "wet021_") + str(n)


def proj(n):
    r = meta[key(n)]
    return np.array(r["K"]) @ np.linalg.inv(r["pose"])[:3]


def ray(n, u, v, axis, value, width=600):
    r = meta[key(n)]
    m = np.array(r["pose"])
    vec = m[:3, :3] @ np.linalg.solve(r["K"], [1280 * u / width, 1280 * v / width, 1])
    return m[:3, 3] + (value - m[axis, 3]) * vec / vec[axis]


def tri(marks):
    rows = []
    for i, u, v in marks:
        p = proj(i)
        rows.extend([p[0] - u * 1280 / 600 * p[2], p[1] - v * 1280 / 600 * p[2]])
    a = np.array(rows)
    x = np.linalg.lstsq(a[:, :3], -a[:, 3], rcond=None)[0]
    e = []
    for i, u, v in marks:
        r = proj(i) @ np.r_[x, 1]
        e.append(np.linalg.norm(r[:2] / r[2] * 600 / 1280 - [u, v]))
    return {"points600": marks, "xyz": x.tolist(), "residual600": e}


marks = {
    "entry_out": [(0, 264, 17), (12, 312, 24), (20, 408, 29)],
    "entry_in": [(402, 326, 105), (407, 368, 92), (412, 393, 82)],
    "cross_top": [(402, 173, 49), (407, 209, 39), (412, 220, 26)],
    "cross_bottom": [(402, 173, 64), (407, 209, 55), (412, 220, 43)],
    "cross_west": [(402, 386, 57), (407, 441, 34), (412, 485, 8)],
    "bed_A": [(654, 399, 68), (2140, 211, 49), (2130, 308, 78)],
}
record = {k: tri(v) for k, v in marks.items()}
for k, axis, value, xy in [
    ("living", 0, 3.73, [(637, 353, 19), (637, 353, 30), (637, 353, 41)]),
    (
        "bath_A",
        1,
        -7.735,
        [(1890, 89, 23), (1890, 171, 24), (1890, 281, 31), (1890, 340, 32)],
    ),
    ("bath_A_front", 1, -4.36, [(2110, 295, 66)]),
    ("bed_B", 1, -0.17, [(450, 230, 20), (452, 266, 30), (458, 210, 38)]),
    (
        "skirting",
        0,
        3.73,
        [(637, 430, 232), (637, 430, 241), (227, 105, 175), (227, 105, 185)],
    ),
    (
        "window",
        1,
        -0.1,
        [
            (12, 268, 117),
            (12, 298, 117),
            (12, 332, 117),
            (12, 348, 117),
            (227, 235, 5),
            (227, 289, 5),
            (227, 340, 5),
            (227, 371, 5),
        ],
    ),
]:
    record[k] = {
        "axis": axis,
        "plane": value,
        "points600": xy,
        "xyz": [ray(i, x, y, axis, value).tolist() for i, x, y in xy],
    }
record["tile"] = [
    ray(1890, 280, y, 1, -7.73, 1280).tolist() for y in [170, 244, 313, 386, 451]
]
record["tile_offset"] = [ray(1866, u, 300, 1, -7.73, 1280).tolist() for u in [292, 330]]
# Rectify floors in the registered coordinate system. Only continuous spans are measurable.
panels = []
for i, x, y, w, lines, span in [
    (227, 3.8, 1.0, 3.6, [120, 165, 201, 230, 259, 286, 313], (165, 313, 584)),
    (637, 4.12, 2.7, 3.1, [65, 88, 113, 140, 167, 195], (113, 76, 345)),
    (410, 3.78, 1.0, 3.58, [151, 193, 243, 292, 317, 347], (193, 341, 577)),
]:
    im = cv2.imread(str(cache / (key(i) + ".png")), 0)
    p = proj(i)[:, [0, 1, 3]] @ np.array(
        [[1 / 160, 0, x], [0, -1 / 160, -y], [0, 0, 1]]
    )
    a = cv2.warpPerspective(
        im, p, (round(w * 160), 640), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
    )
    r = np.clip(
        128 + (a.astype("f") - cv2.GaussianBlur(a, (0, 0), 4)) * 14, 0, 255
    ).astype("uint8")
    r = cv2.cvtColor(r, cv2.COLOR_GRAY2BGR)
    for u in lines:
        cv2.line(r, (u, 365), (u, 381), (0, 225, 255), 2)
    cv2.line(r, (span[0], span[1]), (span[0], span[2]), (218, 223, 29), 1)
    cv2.putText(r, str(i) + " / 160 px per m", (12, 33), 0, 0.8, (240, 255, 50), 2)
    panels.append(r)
    record[str(i)] = {
        "origin": [x, y],
        "across_px": lines,
        "span_px": span,
        "visible_run_m": (span[2] - span[1]) / 160,
    }
cv2.imwrite(str(out / "plank-survey.jpg"), np.hstack(panels))
# Extents in positive plan depth; dashed lines are inferred returns.
zones = [
    ("入户", 4.05, 6.55, 5.0, 9.5, 0.33, "0.29–0.38", "两侧视线交会，后端按墙截断"),
    ("客厅横向", 4.12, 4.21, 7.25, 4.63, 0.26, "0.20–0.30", "取上下棱高差，厚度待核"),
    ("客厅西侧", 3.73, 0.17, 4.1, 4.21, 0.22, "0.13–0.26", "双阶，边宽与纵深为估计"),
    ("卫浴 A 西侧", 0.17, 4.36, 0.82, 7.735, 0.31, "0.26–0.34", "门楣墙与镜柜顶交线"),
    ("卫浴 A 东侧", 1.81, 6.11, 2.84, 7.735, 0.31, "0.26–0.34", "浴缸侧，东端推至墙"),
    ("卧室 A", 0.17, 0.99, 1.07, 4.23, 0.27, "0.20–0.34", "端点交会，后端沿墙推定"),
    ("卧室 B", 7.54, 0.17, 8.56, 4.23, 0.25, "0.23–0.27", "窗墙落点，后端未见"),
]
record["zones"] = zones
(out / "survey.json").write_text(
    json.dumps(record, indent=2, ensure_ascii=False), encoding="utf8"
)
im = Image.new("RGB", (1630, 1080), "#f6f5ef")
draw = ImageDraw.Draw(im)


def txt(x, y, s, sz=22, color="#21363e"):
    draw.text((x, y), s, font=ImageFont.truetype(str(font), sz), fill=color)


txt(46, 28, "2.B2   /   吊顶降板测量草图", 38)
txt(
    48,
    92,
    "模型平顶 Z = 2.66 m    ·    窗侧在上，入口在下    ·    阴影为估计包络，非施工尺寸",
    23,
)


def xy(x, y):
    return (round(64 + x * 82), round(165 + y * 82))


for n, (label, x, y, X, Y, h, interval, note) in enumerate(zones, 1):
    a, b = xy(x, y)
    c, d = xy(X, Y)
    color = "#e4bf87" if n in (1, 2, 6) else "#aed4ce"
    draw.rectangle((a, b, c, d), fill=color)
    for l in range(a, c, 12):
        draw.line((l, d, min(c, l + 6), d), fill="#395961", width=2)
    mx, my = (a + c) // 2, (b + d) // 2
    draw.ellipse((mx - 14, my - 14, mx + 14, my + 14), fill="#173e48")
    txt(mx - 7, my - 13, str(n), 18, "white")
    top = 160 + (n - 1) * 105
    txt(1035, top, f"{n}   {label}", 25)
    txt(1330, top, interval + " m", 24, "#19665d")
    txt(1035, top + 40, note, 20)
for x, y, X, Y in [(0, 0, 11.26, 9.67), (0.17, 0.17, 11.09, 9.50)]:
    draw.rectangle((*xy(x, y), *xy(X, Y)), outline="#21363e", width=3)
for x, y, X, Y in [
    (3.66, 0.17, 3.66, 4.3),
    (7.47, 0.17, 7.47, 4.3),
    (0.17, 4.3, 3.7, 4.3),
    (9.2, 4.3, 11.09, 4.3),
    (1.82, 4.3, 1.82, 5.55),
    (1.82, 5.55, 4.05, 5.55),
    (4.05, 5.55, 4.05, 8.34),
    (0.17, 7.8, 2.97, 7.8),
    (9.25, 4.3, 9.25, 5.5),
    (8, 5.5, 9.25, 5.5),
    (8, 5.5, 8, 9.45),
    (9.25, 7.68, 11.09, 7.68),
]:
    draw.line((*xy(x, y), *xy(X, Y)), fill="#42565c", width=6)
for x, y, t in [
    (1.7, 2, "卧室 A"),
    (5, 2, "客厅"),
    (9.4, 2, "卧室 B"),
    (1, 6.2, "卫浴 A"),
    (9.4, 6.2, "卫浴 B"),
    (5.7, 7.2, "厨房"),
]:
    txt(*xy(x, y), t, 20)
txt(1035, 924, "橙色为交会约束，青色为平面约束。", 19)
txt(1035, 957, "范围表示观测与推定差异，未经实测。", 19)
txt(
    64,
    998,
    "只测未改  /  墙线作定位示意，未画门洞。  X 向右，D = −Y 向下，单位 m。",
    21,
)
im.save(out / "soffits.png")
