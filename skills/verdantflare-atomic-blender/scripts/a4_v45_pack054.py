"""Reconstruct and verify the 054 light atlas without starting Blender.
Requires numpy, OpenCV and partition_scene on PYTHONPATH. Inputs are package-roam,
house053 and the verified MCP returns rgb.z (zlib RGB16F) and info.z (JSON).
Only writes to a new directory. Generated data.json points to local data files.
"""

import argparse
import hashlib
import json
import shutil
import zlib
from pathlib import Path

import cv2
import numpy as np
from partition_scene import array, read_glb


def read(p):
    return json.loads(p.read_text(encoding="utf8"))


def dump(p, a):
    p.write_text(json.dumps(a, indent=2), encoding="utf8")


def h(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def package(src, prev, root, o):
    pkg = o / "data"
    if (
        h(prev / "data/scene.glb")
        != "341aac6a361b732e5473e40d0810f5c5aa84c9823703ff8d893a121579d5fef2"
    ):
        raise ValueError("Requires 053 geometry and UV layout")
    o.mkdir(parents=True, exist_ok=False)
    shutil.copytree(prev / "data", pkg)

    def decode(folder, i):
        a = (
            np.frombuffer(zlib.decompress((folder / f"light{i}.z").read_bytes()), "<u2")
            .reshape(2048, 8192, 3)
            .copy()
        )
        a[:, :, 0] += a[:, :, 1]
        a[:, :, 2] += a[:, :, 1]
        np.cumsum(a, axis=1, out=a)
        return a.view("<f2")

    def data():
        d, b = read_glb(prev / "data/scene.glb")
        for i, p in enumerate(d["meshes"][0]["primitives"]):
            yield [
                array(d, b, p["attributes"][k])[array(d, b, p["indices"]).flatten()]
                for k in ("POSITION", "TEXCOORD_1", "NORMAL")
            ]

    parts = list(data())
    x, u, n = map(np.concatenate, zip(*parts))
    mat = np.repeat(np.arange(len(parts)), [len(p[0]) for p in parts])

    uv = u * 8192
    print(x.shape, uv.min(0), uv.max(0), np.sum(u < 0))
    mask = np.zeros((8192, 8192), "uint8")
    for t in np.rint(uv.reshape(-1, 3, 2)).astype("i"):
        cv2.fillConvexPoly(mask, t, 1)
    num, labels, stats, _cent = cv2.connectedComponentsWithStats(mask, 8)
    print(num, stats[1:, 2:4].max(0))
    a, b = np.rint(uv).astype("i").T
    ids = labels[b, a]
    print("disjoint", np.sum(np.ptp(ids.reshape(-1, 3), axis=1) > 0), np.sum(ids == 0))

    assert num == 158733 and not np.any(np.ptp(ids.reshape(-1, 3), axis=1))
    boxes = stats
    del labels, mask
    k, first = np.unique(ids, return_index=True)
    cm = np.r_[0, mat[first]]

    def mm(x, ids=ids):
        a = np.full((len(boxes), x.shape[1]), np.inf)
        b = -a.copy()
        np.minimum.at(a, ids, x)
        np.maximum.at(b, ids, x)
        return a, b

    lo, hi = mm(x)
    import csv

    def region(a, j, p=0):
        l, t, w, h = boxes[j, :4]
        return a[t - p : t + h + p, l - p : l + w + p]

    def means(m):
        # Prefix sums in double precision preserve dim values in tiny charts.
        s = cv2.integral(m, sdepth=cv2.CV_64F)
        l, t, w, h = boxes.T[:4]
        return (s[t + h, l + w] - s[t + h, l] - s[t, l + w] + s[t, l]) / (w * h)

    def smooth(a, sigma):
        return cv2.GaussianBlur(a, (0, 0), sigma, borderType=cv2.BORDER_REFLECT)

    def denoise(a, r, mat):
        # Reject self-occluded pixels only where the homologous surface is lit.
        mask = a[:, :, 1] > 1.0e-6
        ref = r[:, :, 1]
        if mat in (3, 30, 7, 16, 12):
            mask &= (a[:, :, 1] > 0.39 * ref) | (ref < 0.025)
        if not mask.any():
            return None
        good = mask.astype("f")
        med = cv2.medianBlur(a, 3)
        reject = (abs(a[:, :, 1] - med[:, :, 1]) > 0.38 * med[:, :, 1] + 0.045) & (
            med[:, :, 1] > 0.02
        )
        good[reject] = 0
        if not good.any():
            good = mask.astype("f")

        def weighted(b, s):
            return (
                smooth(b * good[:, :, None], s)
                / np.maximum(smooth(good, s), 1e-7)[:, :, None]
            )

        # On stable surfaces use the old clean result as a guide to the new irradiance ratio.
        if mat in (3, 30, 7, 16, 12, 1, 2, 0) and np.any(ref > 0.02):
            sigma = 7 if mat in (1, 2) else 4
            base = weighted(r, sigma)
            change = weighted(a, sigma)
            ratio = np.where(base > 0.025, change / np.maximum(base, 0.025), 1)
            guide = r * np.clip(ratio, 0.72, 2.3)
            flat = smooth(
                (
                    (ref > 0.025) & (np.abs(med[:, :, 1] - ref) < 0.4 * ref + 0.09)
                ).astype("f"),
                4,
            )
            if mat in (3, 30):
                flat = ref > 0.005
            alpha = (flat * 0.86)[:, :, None]
            if mat in (3, 30):
                alpha[(good == 0) & (ref > 0.005)] = 1
        else:
            guide = 0
            alpha = 0
        # Preserve genuine boundaries; only low-contrast regions receive a wider kernel.
        local = weighted(a, 1.35)
        if mat in (1, 2, 0, 7, 16):
            wide = weighted(a, 5)
            keep = np.clip(
                abs(local[:, :, 1] - wide[:, :, 1]) / (0.09 * wide[:, :, 1] + 0.025),
                0,
                1,
            )[:, :, None]
            keep = smooth(keep[:, :, 0], 1.6)[:, :, None]
            local = local * keep + wide * (1 - keep)
        result = local * (1 - alpha) + guide * alpha
        if mat in (1, 2) and min(a.shape[:2]) >= 18:
            # Guided regression for the smooth indirect component on walls and ceilings.
            # High local contrast retains corner shadow edges and luminaire gradients.
            y = result[:, :, 1]

            def mean(v):
                return cv2.boxFilter(v, -1, (31, 31), borderType=cv2.BORDER_REFLECT)

            mu = mean(y)
            variance = np.maximum(0, mean(y * y) - mu * mu)
            slope = variance / (variance + (0.14 * mu + 0.018) ** 2)
            weight = mean(slope)[:, :, None]
            result = weight * result + mean((1 - slope[:, :, None]) * result)
        return result

    def finish():
        raw = np.frombuffer(
            zlib.decompress((root / "rgb.z").read_bytes()), "<f2"
        ).reshape(8192, 8192, 3)
        ref = np.concatenate([decode(src / "roam", i) for i in range(4)])
        out = np.zeros(raw.shape, "f")
        old = means(ref[:, :, 1].astype("f"))
        new = means(raw[:, :, 1].astype("f"))
        print("empty", sum(new == 0), flush=True)
        empty = []
        bad = (old > 0.03) & (new < old * 0.4)
        for j in range(1, len(boxes)):
            a = region(raw, j).astype("f")
            r = region(ref, j).astype("f")
            if new[j] < 1e-7 or (bad[j] and cm[j] in (3, 30, 7, 16)):
                empty.append(j)
                continue
            if a.size <= 96:
                ok = a[:, :, 1] > 1e-6
                if ok.any():
                    v = a[ok].mean(0)
                else:
                    empty.append(j)
                    continue
                if bad[j]:
                    v = r.mean((0, 1))
            else:
                v = denoise(a, r, cm[j])
                if v is None:
                    empty.append(j)
                    continue
            region(out, j)[:] = v
        print("fill", len(empty), flush=True)
        normal = np.vstack(([0, 0, 0], n[first]))
        centers = np.zeros_like(lo)
        centers[1:] = (lo[1:] + hi[1:]) * 0.5
        features = np.c_[centers, 0.55 * normal].astype("f")
        valid = means(out[:, :, 1])
        for matid in np.unique(cm[empty]):
            dst = np.asarray(empty)[cm[empty] == matid]
            pool = np.where((cm == matid) & (valid > 0.001))[0]
            if not len(pool):
                pool = np.where(valid > 0.001)[0]
            idx = cv2.flann_Index(features[pool], {"algorithm": 1, "trees": 2})
            match, _dist = idx.knnSearch(
                features[dst], min(3, len(pool)), params={"checks": 32}
            )
            for j, neighbors in zip(dst, pool[match]):
                r = region(ref, j).astype("f")
                if old[j] > 0.002:
                    ratio = np.median(
                        valid[neighbors] / np.maximum(old[neighbors], 0.02)
                    )
                    v = r * np.clip(ratio, 0.85, 1.25)
                else:
                    v = np.median(
                        [region(out, k).mean((0, 1)) for k in neighbors], axis=0
                    )
                region(out, j)[:] = v
        # Handle dark trim and hardware outliers using the same UV chart as the guide.
        after = means(out[:, :, 1])
        for j in np.flatnonzero(
            ((old > 0.03) | ((cm == 3) & (old > 0.001))) & (after < old * 0.4)
        ):
            if not j:
                continue
            r = region(ref, j).astype("f")
            a = region(out, j)
            valid_ratio = (a[:, :, 1] > 0.4 * r[:, :, 1]) & (r[:, :, 1] > 0.025)
            scale = (
                np.clip(
                    np.median(a[:, :, 1][valid_ratio] / r[:, :, 1][valid_ratio]),
                    0.65,
                    1.4,
                )
                if valid_ratio.any()
                else 1.0
            )
            a[:] = np.where((a[:, :, 1] < 0.4 * r[:, :, 1])[:, :, None], r * scale, a)
        # Bath A wall, x=1.88, z=6.11. Extend the shared edge by eight texels.
        a = region(out, 1303)
        b = region(out, 91)
        assert a.shape[1] == b.shape[1] == 254
        before = float(np.abs(a[-1] - b[0]).mean())
        target = (a[-1] + b[0]) * 0.5
        for edge in (a[::-1], b):
            edge[:8] += (target - edge[0])[None, :, :] * np.linspace(1, 0, 8)[
                :, None, None
            ]
            edge[0] = target
        # Pad only within a chart's own gutter, including subpixel triangles.
        for j in range(1, len(boxes)):
            a = region(out, j)
            if a[:, :, 1].min() < 3.0e-8:
                ok = (a[:, :, 1] >= 3.0e-8).astype("uint8")
                if ok.any():
                    _, lbl = cv2.distanceTransformWithLabels(
                        1 - ok, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
                    )
                    a[:] = a[ok > 0][lbl - 1]
                else:
                    raise ValueError(j)
            region(out, j, 2)[:] = cv2.copyMakeBorder(
                a, 2, 2, 2, 2, cv2.BORDER_REPLICATE
            )
        final = means(out[:, :, 1])
        print("min", final[1:].min(), flush=True)
        assert np.isfinite(out).all() and final[1:].min() > 0
        with (o / "audit.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(
                [
                    "chart",
                    "primitive",
                    "x",
                    "y",
                    "width",
                    "height",
                    "042G",
                    "rawG",
                    "054G",
                    "dark",
                    "reconstructed",
                ]
            )
            missing = set(empty)
            for j in range(1, len(boxes)):
                w.writerow(
                    [
                        j,
                        cm[j],
                        *boxes[j, :4],
                        *np.round([old[j], new[j], final[j]], 6),
                        int(bad[j]),
                        int(j in missing),
                    ]
                )
        dump(
            o / "audit.json",
            {
                "charts": len(boxes) - 1,
                "faces": len(ids) // 3,
                "empty": int(sum(new[1:] == 0)),
                "reconstructed": len(empty),
                "dark": int(bad.sum()),
                "remaining": int(sum((old[1:] > 0.03) & (final[1:] < 0.4 * old[1:]))),
                "seam": [
                    before,
                    float(np.abs(region(out, 1303)[-1] - region(out, 91)[0]).mean()),
                ],
            },
        )
        for i in range(4):
            words = out[i * 2048 : i * 2048 + 2048].astype("<f2").view("<u2")
            words[:, 1:] -= words[:, :-1]
            words[:, :, 0] -= words[:, :, 1]
            words[:, :, 2] -= words[:, :, 1]
            p = pkg / "roam" / f"light{i}.z"
            p.write_bytes(zlib.compress(words.tobytes(), 3))
            print(i, p.stat().st_size, flush=True)

    finish()

    a = read(o / "audit.json")
    l, t, w, hg = boxes[1:, :4].T
    v = np.zeros((8193, 8193), "i")
    for i, j in [(0, 0), (1, 0), (0, 1), (1, 1)]:
        np.add.at(v, (t - 2 + j * (hg + 4), l - 2 + i * (w + 4)), 1 if i == j else -1)
    np.cumsum(v, axis=0, out=v)
    np.cumsum(v, axis=1, out=v)
    a["overlapPixelsWithPadding"] = int((v > 1).sum())
    print("overlap", a["overlapPixelsWithPadding"])
    del v
    final = np.concatenate([decode(pkg / "roam", i) for i in range(4)])
    assert np.isfinite(final).all()
    m = means((final[:, :, 1] <= 0).astype("uint8"))
    a["chartsWithNonpositivePixels"] = int(sum(m[1:] > 0))
    idx = (u * 8192).reshape(-1, 3, 2).mean(1).astype("i")
    a["invalidCentroids"] = int(sum(final[idx[:, 1], idx[:, 0], 1] <= 0))
    pr = np.frombuffer(
        zlib.decompress((pkg / "roam/profiles.z").read_bytes()), "<f4"
    ).reshape(-1, 8)
    door = parts[3][0]
    mid = (pr[:, 7] > 0) & (abs(door[:, 1] - 0.92) < 0.006)
    a["middleVertices"] = int(sum(mid))
    for key, uv in [("base", pr[:, :2]), ("detail", parts[3][1])]:
        p, q = (uv[mid] * 8192).astype("i").T
        vals = {}
        for k, folder in [("042", src), ("053", prev / "data"), ("054", pkg)]:
            z = np.zeros(len(p))
            for i in np.unique(q // 2048):
                mask = q // 2048 == i
                z[mask] = (
                    decode(folder / "roam", int(i))[q[mask] % 2048, p[mask], 1]
                    if k != "054"
                    else final[q[mask], p[mask], 1]
                )
            vals[k] = z
        a[key] = {
            k: int(np.sum((vals["042"] > 0.08) & (z < vals["042"] * 0.35)))
            for k, z in vals.items()
        }
    a["bake"] = read(root / "info.z")

    assert not any(
        a[k]
        for k in (
            "overlapPixelsWithPadding",
            "chartsWithNonpositivePixels",
            "invalidCentroids",
            "remaining",
        )
    )
    a["hashes"] = {p.name: h(p) for p in (pkg / "roam").glob("light*.z")}
    dump(o / "verified.json", a)
    index = read(prev / "data.json")
    for entry in index["files"]:
        p = o / entry["url"]
        if not p.resolve().is_relative_to(pkg.resolve()):
            raise ValueError("Unexpected index URL")
        entry.update(size=p.stat().st_size, sha256=h(p))
    dump(o / "data.json", index)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("reference", "house053", "raw", "dest"):
        parser.add_argument(arg, type=Path)
    package(*vars(parser.parse_args()).values())
