"""Manual neutral references on 400x225 contact sheets. Coordinates stored at native resolution."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

cache, out, font = map(Path, sys.argv[1:])
samples = {}


def group(first, ref, **patches):
    def box(r, i):
        if isinstance(r, list):
            r = r[i]
        x, y, w, h = r
        return [round(a * 3.2) for a in (x, y, x + w, y + h)]

    for name, r in patches.items():
        samples[name] = [
            {
                "frame": ("wet021_" if first >= 1000 else "021_") + str(first + i),
                "box": box(r, i),
                "white": box(ref, i),
            }
            for i in range(5)
        ]


skirt = [(202, y, 24, 4) for y in (154, 148, 146, 144, 146)]
group(
    470,
    skirt,
    wall=(148, 65, 63, 48),
    carpet=[
        (x, y, 42, 22)
        for x, y in [(215, 175), (210, 178), (186, 164), (194, 169), (195, 166)]
    ],
    skirt=skirt,
)
group(
    400,
    [(x, y, 10, 6) for x, y in [(205, 92), (219, 91), (222, 94), (219, 92), (225, 87)]],
    ceiling=(154, 9, 36, 16),
    wood=(146, 170, 60, 36),
)
group(
    635,
    [(x, y, 5, 40) for x, y in [(184, 72), (177, 67), (169, 70), (166, 69), (168, 69)]],
    door=[
        (x, y, 19, 30) for x, y in [(73, 70), (53, 64), (36, 69), (28, 69), (17, 68)]
    ],
)
group(
    130,
    (22, 55, 22, 32),
    upper=(225, 55, 17, 40),
    base=[(x, 193, 12, 20) for x in [237, 241, 242, 242, 241]],
    steel=[
        (x, y, 12, 5)
        for x, y in [(148, 171), (156, 168), (156, 167), (156, 170), (155, 172)]
    ],
    appliance=[
        (x, y, 10, 10)
        for x, y in [(161, 96), (166, 95), (166, 95), (166, 96), (166, 99)]
    ],
)
group(
    175,
    [(x, y, 7, 30) for x, y in [(41, 59), (78, 49), (102, 66), (131, 56), (138, 49)]],
    stone=(73, 116, 32, 17),
    tap=[
        (x, y, 4, 14)
        for x, y in [(152, 101), (163, 108), (179, 107), (185, 95), (186, 97)]
    ],
    sink=[
        (x, y, 17, 9)
        for x, y in [(197, 153), (208, 157), (218, 158), (167, 143), (170, 144)]
    ],
)
group(
    1398,
    [(x, 158, 22, 4) for x in (171, 173, 171, 169, 163)],
    vanity=(146, 184, 55, 7),
    darkstone=(217, 153, 45, 9),
    mirrorframe=[(x - 0.6, 70, 1.5, 35) for x in (214, 215.4, 214, 212, 209)],
    black=[(258, y, 8, 1) for y in (180.25, 181.5, 181.8, 180.9, 179)],
    china=[(x, 158, 22, 4) for x in (171, 173, 171, 169, 163)],
)
group(
    1909,
    [
        (x, y, 20, 6)
        for x, y in [(657 - 400, 154), (249, 157), (239, 163), (223, 171), (209, 181)]
    ],
    tub=[
        (x, y, 23, 18)
        for x, y in [(79, 159), (61, 171), (39, 174), (23, 183), (8, 186)]
    ],
    tile=[(x, 63, 42, 50) for x in (89, 70, 46, 32, 17)],
    floor_tile=[
        (x, y, 24, 16)
        for x, y in [(181, 192), (177, 198), (165, 199), (146, 201), (133, 204)]
    ],
)
for i, j in enumerate([338, 339, 341, 342, 343]):
    for name, x in [
        ("frame", [395, 379, 358, 348, 337][i]),
        ("rail", [206, 187, 159, 145, 124][i]),
    ]:

        def rect(x, y, w, h):
            return [round(v * 3.2) for v in (x, y, x + w, y + h)]

        samples.setdefault(name, []).append(
            {
                "frame": "021_" + str(j),
                "box": rect(x - 1, 150 if name == "rail" else 96, 2, 26),
                "white": rect([364, 345, 318, 310, 295][i], 76, 13, 41),
            }
        )
group(
    1419,
    [(x, y, 6, 37) for x, y in [(165, 54), (148, 54), (128, 54), (105, 54), (81, 54)]],
    trim=[
        (x, y, 6, 37) for x, y in [(165, 54), (148, 54), (128, 54), (105, 54), (81, 54)]
    ],
)
labels = [
    "墙漆",
    "地毯",
    "踢脚线",
    "天花白",
    "木地板",
    "门扇白漆",
    "厨房吊柜与高柜",
    "厨房地柜与岛台",
    "不锈钢家电",
    "家电面板",
    "厨房台面",
    "龙头金属",
    "水槽钢",
    "卫浴柜",
    "卫浴台面与挡水",
    "镜框黑",
    "黑色五金",
    "白瓷",
    "浴缸",
    "墙砖",
    "地砖",
    "窗框",
    "栏杆",
    "门套白",
]


def lin(a):
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)


def rgb(v):
    return tuple(
        int(k)
        for k in (
            np.clip(1.055 * np.maximum(v, 0) ** (1 / 2.4) - 0.055, 0, 1) * 255 + 0.5
        )
    )


def med(a):
    return np.median(lin(a.reshape(-1, 3) / 255), axis=0)


def crop(im, r):
    x, y, X, Y = r
    return im[y:Y, x:X]


meta = json.loads((cache / "views.json").read_bytes())
images = {}
colors = {}
for k, items in samples.items():
    for a in items:
        f = a["frame"]
        assert "exclude" not in meta[f]
        if f not in images:
            images[f] = cv2.imread(str(cache / (f + ".png")))[:, :, ::-1]
        im = images[f]
        ref = med(crop(im, a["white"]))
        patch = crop(im, a["box"])
        a["white_rgb"] = rgb(ref)
        a["raw_rgb"] = rgb(med(patch))
        a["wb_linear"] = (med(patch) * lin(0.89) / np.maximum(0.005, ref)).tolist()
        a["clip_pct"] = round((patch.max(2) > 249).mean() * 100, 2)
        mask = cv2.imread(str(cache / (f + "_mask.png")), 0)
        a["mask_pct"] = round((crop(mask, a["box"]) > 0).mean() * 100, 2)
    raw = np.median([a["wb_linear"] for a in items], axis=0)
    col = rgb(raw)
    print(
        k,
        col,
        [a["raw_rgb"] for a in items],
        [a["white_rgb"] for a in items]
        if k
        in ("wall", "wood", "door", "upper", "stone", "china", "tile", "frame", "trim")
        else "",
        max(a["mask_pct"] for a in items),
    )
    colors[k] = col
# Neutral finishes need exposure priors: a white ceiling in shadow is not grey paint.
limits = {
    "door": (220, 228),
    "upper": (216, 225),
    "vanity": (205, 217),
    "china": (225, 236),
    "tub": (221, 231),
    "ceiling": (232, 239),
    "stone": (204, 218),
    "steel": (166, 190),
    "sink": (152, 187),
    "tap": (181, 210),
    "black": (26, 43),
    "frame": (33, 47),
    "rail": (38, 53),
    "mirrorframe": (24, 35),
    "base": (71, 81),
}
board = Image.new("RGB", (1410, 1320), "#f2f1ed")
draw = ImageDraw.Draw(board)


def text(x, y, s, size=18, fill="#232c32"):
    draw.text((x, y), s, font=ImageFont.truetype(str(font), size), fill=fill)


text(32, 20, "2.B2    /    A4  V4     实拍取样与固有色", 31)
text(
    32,
    76,
    "每类五帧  ·  原片局部经放大  /  白平衡中位数  /  约束后的材质色  ·  sRGB",
    19,
)
report = {}
for idx, (k, label) in enumerate(zip(samples, labels, strict=True)):
    items = samples[k]
    raw = np.median([a["wb_linear"] for a in items], axis=0)
    v = np.array(rgb(raw), float)
    y0 = v @ [0.2126, 0.7152, 0.0722]
    sat = {
        "wood": 1,
        "carpet": 0.08,
        "wall": 0.45,
        "stone": 0.24,
        "tile": 0.65,
        "floor_tile": 0.5,
        "darkstone": 0.45,
        "base": 0.25,
    }.get(k, 0.07)
    lo, hi = limits.get(k, (0, 255))
    c = (
        np.clip(np.clip(y0, lo, hi) + (v - y0) * sat, 0, 255)
        .round()
        .astype(int)
        .tolist()
    )
    colors[k] = c
    report[k] = {
        "label": label,
        "samples": items,
        "median_linear": raw.tolist(),
        "rgb": c,
        "neutral_mix": 1 - sat,
        "luma_range": [lo, hi],
    }
    x = 32 + idx // 12 * 688
    y = 125 + idx % 12 * 98
    text(x, y, label, 20)
    text(x + 232, y, ", ".join(a["frame"].split("_")[1] for a in items), 15)
    for a_idx, a in enumerate(items):
        patch = crop(images[a["frame"]], a["box"])
        board.paste(Image.fromarray(patch).resize((66, 47)), (x + 68 * a_idx, y + 33))
    draw.rectangle((x + 362, y + 33, x + 427, y + 79), rgb(raw))
    draw.rectangle((x + 441, y + 33, x + 516, y + 79), tuple(c))
    text(x + 535, y + 43, "#{:02X}{:02X}{:02X}".format(*tuple(c)), 20)
board.save(out / "samples.png")
(out / "samples.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
)
(out / "palette.json").write_text(json.dumps(colors))
# Rectified appliance faces, excluding glass reflections above and the surrounding cabinetry.
for name, rects in {
    "micro": [
        (156, 82, 216, 116),
        (161, 80, 222, 115),
        (162, 81, 223, 116),
        (162, 82, 223, 117),
        (162, 84, 223, 119),
    ],
    "stove": [
        (147, 165, 218, 177),
        (153, 164, 224, 176),
        (154, 163, 225, 175),
        (154, 165, 225, 177),
        (154, 167, 225, 179),
    ],
}.items():
    stack = []
    for a, box in zip(samples["upper"], rects, strict=True):
        im = images[a["frame"]]
        ref = med(crop(im, a["white"]))
        p = crop(im, [round(z * 3.2) for z in box])
        p = cv2.resize(p, (256, 144 if name == "micro" else 44))
        stack.append(lin(p / 255) * lin(0.89) / ref)
    Image.fromarray(
        (
            np.clip(1.055 * np.median(stack, axis=0) ** (1 / 2.4) - 0.055, 0, 1) * 255
        ).astype("uint8")
    ).save(out / (name + ".png"))
