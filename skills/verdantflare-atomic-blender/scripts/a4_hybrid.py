"""A4 hybrid bake. Inputs: structural GLB, A4 v2 selection cache, CC0 library, fresh bake directory."""

import hashlib
import json
import sys
import warnings
from pathlib import Path

import cv2
import numpy as np
from a4_project import geometry, sample
from scipy.ndimage import distance_transform_edt

assets = [
    None,
    ("laminate_floor", 2, 0.65),
    ("dirty_carpet", 0.65, 0.29),
    ("white_plaster_02", 1, 0),
    ("ash_veneer", 1, 0.18),
    ("marble_01", 1.5, 0.25),
    ("marble_01", 1.5, 0.25),
    ("white_plaster_02", 1, 0),
    ("ash_veneer", 1, 0.15),
]


def classify(i, xyz, normal):
    x, y, z = xyz.T
    y = -y
    c = np.zeros(len(x), np.uint8)
    if i in (0, 2, 4):
        c[:] = 1
        c[
            ((x < 3.67) | (x > 7.47)) & (y < 4.3)
            | ((x < 2.25) | (x > 9.2)) & (y > 7.75)
        ] = 2
        c[
            (y >= 4.3)
            & (y <= 7.75)
            & ((x < 1.88) | (x < 2.94) & (y > 5.5) | (x > 9.24) | (x > 8) & (y > 5.48))
        ] = 0
    elif i in (111, 121, 124, 127):
        c[:] = 5
    elif i in (158, 194):
        c[:] = 6
    elif i in (157, 193):
        c[:] = 7
    elif i in (
        110,
        119,
        120,
        122,
        125,
        126,
        128,
        130,
        132,
        137,
        155,
        184,
        186,
        188,
        190,
        220,
        222,
        224,
    ):
        c[:] = 4
    elif i in (156, 192) or 160 <= i <= 171 or 196 <= i <= 207:
        c[:] = 8
    elif i <= 14 or i in (15, 23, 31, 40, 41, 138) or 70 <= i <= 109:
        c[:] = 3
        if abs(normal[2]) < 0.1:
            c[(z < 0.09) & (z >= 0)] = 7
            c[
                (
                    (x > 2.01) & (x < 2.96) & (y >= 6.09) & (y < 7.8)
                    | (x > 8.06) & (x < 9.13) & (y >= 5.53) & (y < 7.41)
                )
                & (z < 2.25)
            ] = 0
            c[
                (abs(x - 4.05) < 0.02)
                & (y > 5.72)
                & (y < 6.37)
                & (z > 0.86)
                & (z < 1.48)
            ] = 0
            if i in (85, 86, 88, 89, 97, 98) and abs(normal[1]) > 0.95:
                c[:] = 0
    # Model lacks separate pulls. Limit recovery to the expected hardware strips.
    if i in (156, 192) and abs(normal[0]) > 0.9:
        c[
            ((abs(y - 5.23) < 0.065) | (abs(y - 6.43) < 0.065))
            & (z > 0.40)
            & (z < 0.68)
            | (y > 5.68)
            & (y < 5.97)
            & (np.min(abs(z[:, None] - [0.40, 0.60, 0.79]), axis=1) < 0.042)
        ] = 0
    if i in (160, 196) and abs(normal[0]) > 0.9:
        c[(y > 4.65) & (y < 4.78) & (z > 1.10) & (z < 1.42)] = 0
    if i in (172, 175, 208, 211):
        c[:] = 9
        if abs(normal[0]) > 0.9:
            center = 5.23 if i in (172, 208) else 6.38
            c[(abs(y - center) > 0.345) | (z < 1.115) | (z > 2.155)] = 0
    return c


def linear(x):
    x = x.astype("f") / 255
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def encode(x):
    return np.clip(
        255
        * np.where(
            x < 0.0031308, x * 12.92, 1.055 * np.maximum(0, x) ** (1 / 2.4) - 0.055
        )
        + 0.5,
        0,
        255,
    ).astype("uint8")


glb, cache, lib, out = map(Path, sys.argv[1:])
assert (
    hashlib.sha256(glb.read_bytes()).hexdigest()
    == "b30620bfa16234120829c3a4bd39c00d992164c80c039119006cdca84d284f84"
)
out.mkdir(exist_ok=True, parents=True)
_, patches, sizes, pos = geometry(glb)
s = np.load(cache / "views-v2.npz")
score, v, col, seen, P, keys = [
    s[k] for k in ("score", "views", "colors", "seen", "Ps", "keys")
]
meta = json.loads((cache / "views.json").read_bytes())
meta.update(json.loads((cache / "reference.json").read_bytes()))
ok = score > 0
classes = np.zeros(len(pos), np.uint8)
for name, node, role, n, sy, sx, *_, normal in patches:
    r = slice(n, n + sy * sx)
    classes[r] = classify(int(node[:3]), pos[r], normal) if role != "glass" else 9
colors = {}
maps = {}
for j, (asset, scale, strength) in enumerate(assets[1:], 1):
    a = col[(classes == j)[:, None] & ok]
    a = a[(a.max(1) < 244) & (a.min(1) > 14) & (np.ptp(a, axis=1) < 85)]
    colors[j] = np.median(linear(a), axis=0)
    assert np.isfinite(colors[j]).all()
    print(j, len(a), encode(colors[j]), flush=True)
    folder = lib / asset
    for f in json.loads((folder / "asset_manifest.json").read_bytes())["files"]:
        assert (
            hashlib.sha256((folder / f["file"]).read_bytes()).hexdigest() == f["sha256"]
        )
    d, b, g = [
        cv2.imread(str(folder / (k + ".jpg"))) for k in ("Diffuse", "nor_gl", "Rough")
    ]
    ratio = linear(d) / np.maximum(0.002, np.median(linear(d), axis=(0, 1)))
    maps[j] = (encode(colors[j] * (1 + strength * (ratio.clip(0.48, 1.65) - 1))), b, g)
sel = np.unique(v[(classes == 0)[:, None] & ok])
offset = np.zeros(len(keys), np.int64)
shape = np.zeros((len(keys), 2), np.int32)
gain = np.zeros((len(keys), 3), np.float32)
with (out / "raw.bin").open("wb") as f:
    for k in sel:
        key = keys[k]
        assert key != "019_9" and "exclude" not in meta[key]
        im = cv2.imread(str(cache / (key + ".png")))
        mask = cv2.imread(str(cache / (key + "_mask.png")), 0)
        shape[k] = im.shape[:2]
        offset[k] = f.tell() // 4
        cv2.merge((*cv2.split(im), cv2.dilate(mask, np.ones((3, 3), np.uint8)))).tofile(
            f
        )
raw = np.memmap(out / "raw.bin", dtype="uint8", mode="r").reshape(-1, 4)
print("detail frames", len(sel), flush=True)


def project(r, sy, sx, h, w, coeff, lo):
    result = np.zeros((h, w, 3), "f")
    counts = np.zeros((h, w), "uint8")
    for y in range(0, h, 100):
        q = min(100, h - y)
        b = coeff.copy()
        b[2] += y * b[1]
        ix = (
            (np.arange(y, y + q) * sy // h)[:, None] * sx
            + np.arange(w) * sx // w
            + r.start
        )
        stack = []
        for j in range(6):
            ids = np.where(ok[ix, j] & (classes[ix] == 0), v[ix, j], -1).astype("i")
            if ids.max() < 0:
                continue
            tex = np.zeros((q, w, 4), "f")
            sample(tex, ids, P, lo, b, raw, offset, shape, gain)
            a = tex[:, :, :3]
            a[(tex[:, :, 3] == 0) | (a.max(2) > 248) | (a.min(2) < 6)] = np.nan
            stack.append(a)
        if not stack:
            continue
        a = np.stack(stack)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            med = np.nanmedian(a, axis=0)
            delta = np.max(abs(a - med), axis=3)
            a[delta > np.clip(2.8 * np.nanmedian(delta, axis=0), 16, 46)] = np.nan
            result[y : y + q] = np.nan_to_num(np.nanmedian(a, axis=0))
            counts[y : y + q] = np.isfinite(a[:, :, :, 0]).sum(0)
    missing = counts == 0
    if missing.all():
        result[:] = 154
    elif missing.any():
        nearest = distance_transform_edt(
            missing, return_distances=False, return_indices=True
        )
        result[missing] = cv2.blur(result[tuple(nearest)], (11, 11))[missing]
    return result.astype("uint8"), counts


stats = {}
log = []
for name, (W, H) in sizes.items():
    print(name, flush=True)
    sheets = [np.full((H, W, 3), val, "uint8") for val in (158, (255, 128, 128), 155)]
    for tag, node, role, n, sy, sx, lo, w, h, coeff, area, normal in patches:
        if tag != name:
            continue
        i = int(node[:3])
        r = slice(n, n + sy * sx)
        images = [
            np.full((h, w, 3), val, "uint8") for val in (158, (255, 128, 128), 155)
        ]
        counts = np.zeros((h, w), "uint8")
        coeff = np.asarray(coeff)
        if role != "photo":
            images[0][:] = [155, 150, 136] if role == "mirror" else [115, 101, 79]
        if 0 in classes[r]:
            images[0], counts = project(r, sy, sx, h, w, coeff, lo)
        total = np.zeros(12)
        for y in range(0, h, 256):
            q = min(256, h - y)
            xyz = (
                coeff[2]
                + (np.arange(w) + 0.5)[:, None] * coeff[0]
                + (np.arange(y, y + q) + 0.5)[:, None, None] * coeff[1]
            )
            c = (
                classify(i, xyz.reshape(-1, 3), normal).reshape(q, w)
                if role != "glass"
                else np.full((q, w), 9)
            )
            if role == "mirror":
                images[0][y : y + q][c == 9] = [155, 150, 136]
            total[:10] += np.bincount(c.ravel(), minlength=10)
            total[10] += np.sum((c == 0) & (counts[y : y + q] > 0))
            total[11] += np.sum((c == 0) & (counts[y : y + q] >= 2))
            u, t = [np.argmax(abs(a)) for a in coeff[:2]]
            for j in np.unique(c):
                if j in (0, 9):
                    continue
                m = c == j
                for k, src in enumerate(maps[j]):
                    a = xyz[m]
                    l = assets[j][1]
                    swap = j in (1, 2) and u == 0 and t == 1
                    if swap:
                        a = a[:, [1, 0, 2]]
                    val = src[
                        (-a[:, t] * src.shape[0] / l).astype(int) % src.shape[0],
                        (a[:, u] * src.shape[1] / l).astype(int) % src.shape[1],
                    ].copy()
                    if k == 1:
                        if swap:
                            val[:, 1:] = val[:, [2, 1]]
                        factor = [0, 0.38, 0.65, 0.07, 0.15, 0.12, 0.12, 0.07, 0.15][j]
                        val[:, 1:] = np.clip(
                            128
                            + (val[:, 1:].astype("f") - 128)
                            * factor
                            * np.sign([-coeff[1, t], coeff[0, u]]),
                            0,
                            255,
                        )
                        val[:, 0] = (
                            np.sqrt(
                                np.maximum(
                                    0,
                                    127**2
                                    - ((val[:, 1:].astype("f") - 128) ** 2).sum(1),
                                )
                            )
                            + 128
                        )
                    images[k][y : y + q][m] = val
        if i in (156, 192, 160, 196, 138):
            # Feather the edges of embedded details back into the measured base tone.
            j = 3 if i == 138 else 8
            mask = (counts >= 2).astype("uint8")
            alpha = np.minimum(1, cv2.distanceTransform(mask, cv2.DIST_L2, 3) / 4)
            pick = counts > 0
            images[0][pick] = (
                images[0][pick] * alpha[pick, None]
                + encode(colors[j]) * (1 - alpha[pick, None])
            ).astype("uint8")
        x, y = lo
        for sheet, im in zip(sheets, images):
            sheet[y - 3 : y + h + 3, x - 3 : x + w + 3] = cv2.copyMakeBorder(
                im, 3, 3, 3, 3, cv2.BORDER_REPLICATE
            )
        row = total * area / (w * h)
        log.append([node, name, int(n), row.tolist()])
        for key in ["all", name.split("_")[1]]:
            stats.setdefault(key, np.zeros(13))
            stats[key][:12] += row
            stats[key][12] += seen[r].mean() * area
    for prefix, sheet in zip(["BaseColor", "Normal", "Rough"], sheets):
        assert cv2.imwrite(
            str(out / (name.replace("BaseColor", prefix) + ".jpg")),
            sheet
            if prefix == "BaseColor"
            else cv2.resize(sheet, (W // 2, H // 2), interpolation=cv2.INTER_AREA),
            [1, 93 if prefix == "BaseColor" else 84],
        )
report = {
    "candidates": 1205,
    "assets": assets,
    "linearBGR": {j: a.tolist() for j, a in colors.items()},
    "areas": {k: a.tolist() for k, a in stats.items()},
    "patches": log,
    "frames": keys[sel].tolist(),
}
(out / "coverage.json").write_text(json.dumps(report))
print(report["areas"]["all"])
