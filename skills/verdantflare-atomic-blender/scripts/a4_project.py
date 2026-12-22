"""A4 v2 CPU view selection. Arguments: wall.glb, frame cache, output folder."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
import trimesh
from numba import njit
from scipy.ndimage import distance_transform_edt

cv2.setNumThreads(3)


@njit(cache=True)
def raster(p, inv, h, w):
    depth = np.full((h, w), 100.0, np.float32)
    for i in range(len(p)):
        z = p[i, :, 2]
        if z.max() < 0.04:
            continue
        x0, y0, x1, y1 = 0, 0, w, h
        if z.min() > 0.01:
            x = p[i, :, 0] / z
            y = p[i, :, 1] / z
            x0 = max(0, int(np.ceil(x.min())))
            x1 = min(w, int(x.max()) + 1)
            y0 = max(0, int(np.ceil(y.min())))
            y1 = min(h, int(y.max()) + 1)
        if x0 >= x1 or y0 >= y1:
            continue
        m = inv[i]
        for y in range(y0, y1):
            a, b, c = (
                m[0, 1] * y + m[0, 2],
                m[1, 1] * y + m[1, 2],
                m[2, 1] * y + m[2, 2],
            )
            left, right = x0, x1
            for k, s in enumerate((a, b, c)):
                slope = m[k, 0]
                if slope > 0:
                    left = max(left, int(np.ceil(-s / slope)))
                elif slope < 0:
                    right = min(right, int(np.floor(-s / slope)) + 1)
                elif s < 0:
                    right = 0
            for x in range(left, right):
                u, v, t = a + x * m[0, 0], b + x * m[1, 0], c + x * m[2, 0]
                if min(u, v, t) >= 0 and u + v + t > 0:
                    d = 1 / (u + v + t)
                    if d > 0.04 and d < depth[y, x]:
                        depth[y, x] = d
    return depth


@njit(cache=True)
def consider(
    pos,
    norm,
    low,
    seen,
    score,
    views,
    colors,
    P,
    cam,
    D,
    rgb,
    mask,
    view,
    quality,
    block,
):
    h, w = D.shape
    for i in range(len(pos)):
        if low[i] and block:
            continue
        x, y, z = pos[i]
        d = P[2, 0] * x + P[2, 1] * y + P[2, 2] * z + P[2, 3]
        if d < 0.1:
            continue
        u = int((P[0, 0] * x + P[0, 1] * y + P[0, 2] * z + P[0, 3]) / d + 0.5)
        if u < 2 or u >= w - 2:
            continue
        v = int((P[1, 0] * x + P[1, 1] * y + P[1, 2] * z + P[1, 3]) / d + 0.5)
        if v < 2 or v >= h - 2:
            continue
        dx, dy, dz = cam[0] - x, cam[1] - y, cam[2] - z
        length = np.sqrt(dx * dx + dy * dy + dz * dz)
        cos = (norm[i, 0] * dx + norm[i, 1] * dy + norm[i, 2] * dz) / length
        if cos < 0.035 or abs(D[v, u] - d) > 0.006 + 0.002 * d / max(0.1, cos):
            continue
        seen[i] = True
        if quality == 0 or mask[v, u]:
            continue
        border = min(u, w - u, v, h - v)
        s = quality * cos**1.6 * min(1.0, border / 80) * min(1.0, 600 / length / 230)
        if (
            abs(D[v + 2, u] - d) > 0.06
            or abs(D[v - 2, u] - d) > 0.06
            or abs(D[v, u + 2] - d) > 0.06
            or abs(D[v, u - 2] - d) > 0.06
        ):
            s *= 0.15
        j = score[i].argmin()
        if s > score[i, j]:
            score[i, j] = s
            views[i, j] = view
            colors[i, j] = rgb[v, u]


def geometry(path):
    scene = trimesh.load_scene(path, process=False)
    patches = []
    tri = []
    sizes = {}
    samples = []
    n = 0
    for node in sorted(scene.graph.nodes_geometry):
        mat, key = scene.graph[node]
        mesh = scene.geometry[key].copy().apply_transform(mat)
        mesh.vertices = mesh.vertices[:, [0, 2, 1]] * [1, -1, 1]
        tri.extend(mesh.triangles)
        material = mesh.visual.material
        name = material.name.rsplit("_", 1)[0]
        sizes[name] = (
            material.baseColorTexture.size if material.baseColorTexture else (768, 1088)
        )
        uv = mesh.visual.uv * [1, -1] + [0, 1]
        uv *= sizes[name]
        groups = {}
        for i, f in enumerate(mesh.faces):
            normal = mesh.face_normals[i]
            key = tuple(np.round(np.r_[normal, mesh.vertices[f[0]] @ normal], 5))
            groups.setdefault(key, []).append(i)
        for ids in groups.values():
            area = mesh.area_faces[ids].sum()
            if area < 1e-9:
                continue
            ix = mesh.faces[ids]
            pts = uv[ix]
            lo = pts.min((0, 1)).round().astype(int)
            hi = pts.max((0, 1)).round().astype(int)
            w, h = hi - lo
            if min(w, h) <= 0:
                continue
            coeff = np.linalg.lstsq(
                np.c_[pts.reshape(-1, 2) - lo, np.ones(ix.size)],
                mesh.vertices[ix].reshape(-1, 3),
                rcond=None,
            )[0]
            sx, sy = np.maximum(
                1, np.ceil(np.linalg.norm(coeff[:2], axis=1) * [w, h] * 25)
            ).astype(int)
            y, x = np.mgrid[:sy, :sx]
            xyz = (
                coeff[2]
                + ((x + 0.5) * w / sx)[..., None] * coeff[0]
                + ((y + 0.5) * h / sy)[..., None] * coeff[1]
            )
            normal = mesh.face_normals[ids[0]]
            role = material.name.split("_")[-1]
            patches.append((name, node, role, n, sy, sx, lo, w, h, coeff, area, normal))
            samples.append(xyz.reshape(-1, 3))
            n += sx * sy
    return np.array(tri), patches, sizes, np.vstack(samples)


def select():
    score = np.zeros((len(pos), 6), np.float32)
    views = np.zeros_like(score, dtype=np.int16)
    colors = np.zeros((*score.shape, 3), np.uint8)
    seen = np.zeros(len(pos), bool)
    Ps = []
    med = []
    for j, (name, row) in enumerate(rows):
        cam = np.array(row["pose"])
        P = row["K"] @ np.linalg.inv(cam)[:3]
        Ps.append(P)
        rgb = cv2.imread(str(cache / (name + ".png")))
        h, w = rgb.shape[:2]
        hold = row.get("exclude") == "holdout"
        mask = (
            np.zeros((h, w), np.uint8)
            if hold
            else cv2.imread(str(cache / (name + "_mask.png")), 0)
        )
        med.append(cv2.mean(rgb, mask=255 - mask)[:3])
        p = tri @ P[:, :3].T + P[:, 3]
        inv = np.linalg.pinv(p.transpose(0, 2, 1))
        D = raster(p, inv, h, w)
        q = min(1.35, max(0.4, row["sharp"] / 90) ** 0.5)
        if row["key"] == "reference":
            q *= 0.65
        if row["key"] in ["B2", "bathA"] and name.startswith("021"):
            q *= 0.55
        consider(
            pos,
            norm,
            low,
            seen,
            score,
            views,
            colors,
            P,
            cam[:3, 3],
            D,
            rgb,
            mask,
            j,
            0 if hold else q,
            row["key"] in ("B", "B2"),
        )
        if j % 50 == 0:
            print("project", j, name, seen.sum(), flush=True)
    np.savez(
        cache / "views-v2.npz",
        score=score,
        views=views,
        colors=colors,
        seen=seen,
        Ps=Ps,
        med=med,
        keys=[n for n, _ in rows],
    )


@njit(cache=True)
def optimize(unary, views, colors, adj):
    labels = np.zeros(len(unary), np.int32)
    for i in range(len(unary)):
        labels[i] = unary[i].argmax()
    for step in range(6):
        for idx in range(len(labels)):
            i = idx if step % 2 == 0 else len(labels) - idx - 1
            best = -1e8
            for k in range(6):
                cost = unary[i, k]
                if cost < 0:
                    continue
                for j in adj[i]:
                    if j < 0:
                        continue
                    h = labels[j]
                    if unary[j, h] < 0 or views[i, k] == views[j, h]:
                        continue
                    cost -= 0.20 + min(
                        0.25,
                        (
                            abs(colors[i, k, 0] - colors[j, h, 0])
                            + abs(colors[i, k, 1] - colors[j, h, 1])
                            + abs(colors[i, k, 2] - colors[j, h, 2])
                        )
                        * 0.0016,
                    )
                if cost > best:
                    labels[i] = k
                    best = cost
    return labels


@njit(cache=True)
def sample(tex, labels, P, lo, coeff, raw, offset, shape, gain):
    h, w, _ = tex.shape
    for y in range(h):
        for x in range(w):
            j = labels[y, x]
            if j < 0:
                continue
            a, b, c = coeff[2] + (x + 0.5) * coeff[0] + (y + 0.5) * coeff[1]
            d = P[j, 2, 0] * a + P[j, 2, 1] * b + P[j, 2, 2] * c + P[j, 2, 3]
            if d <= 0.05:
                continue
            u = (P[j, 0, 0] * a + P[j, 0, 1] * b + P[j, 0, 2] * c + P[j, 0, 3]) / d
            v = (P[j, 1, 0] * a + P[j, 1, 1] * b + P[j, 1, 2] * c + P[j, 1, 3]) / d
            if u < 0 or v < 0 or u >= shape[j, 1] - 1 or v >= shape[j, 0] - 1:
                continue
            U, V = int(u), int(v)
            ix = offset[j] + V * shape[j, 1] + U
            if raw[ix, 3] != 0:
                continue
            r, t = u - U, v - V
            for k in range(3):
                m = ix + shape[j, 1]
                tex[y, x, k] = (
                    (raw[ix, k] * (1 - r) + raw[ix + 1, k] * r) * (1 - t)
                    + (raw[m, k] * (1 - r) + raw[m + 1, k] * r) * t
                ) + gain[j, k]
            tex[y, x, 3] = 1


def balance(src, ids):
    # Screened Poisson offsets. Suppress discontinuities across labels,
    # preserve gradients within each source and anchor the overall exposure.
    h, w = ids.shape
    if min(h, w) < 16 or ids.max() == ids.min():
        return src
    small = (max(2, w // 4), max(2, h // 4))
    light = cv2.resize(src, small, interpolation=cv2.INTER_AREA)
    label = cv2.resize(ids, small, interpolation=cv2.INTER_NEAREST)
    rhs = np.zeros_like(light)
    for axis in range(2):
        jump = (
            np.diff(light, axis=axis).clip(-85, 85)
            * (np.diff(label, axis=axis) != 0)[:, :, None]
        )
        if axis == 0:
            rhs[:-1] += jump
            rhs[1:] -= jump
        else:
            rhs[:, :-1] += jump
            rhs[:, 1:] -= jump
    # Reflective boundary Jacobi solve, plus a wider low-frequency pass.
    offset = np.zeros_like(light)
    kernel = np.float32([[0, 1, 0], [1, 0, 1], [0, 1, 0]])
    for _ in range(85):
        offset = (
            cv2.filter2D(offset, -1, kernel, borderType=cv2.BORDER_REPLICATE) + rhs
        ) / 4.006
    offset = offset.clip(-57, 57)
    return src + cv2.resize(offset, (w, h), interpolation=cv2.INTER_LINEAR)


def bake():
    s = np.load(cache / "views-v2.npz")
    assert list(s["keys"]) == [n for n, _ in rows]
    score, views, colors, seen, P = [
        s[k] for k in ("score", "views", "colors", "seen", "Ps")
    ]
    count = len(pos)
    good = score > 0
    direct = good.any(1)
    base = colors.astype(np.float32)
    adj = np.full((count, 4), -1, np.int32)
    area = np.zeros(count)
    photo = np.zeros(count, bool)
    for name, node, role, n, sy, sx, lo, w, h, coeff, size, normal in patches:
        ix = np.arange(n, n + sy * sx).reshape(sy, sx)
        area[ix] = size / (sy * sx)
        photo[ix] = role == "photo"
        adj[ix[1:], 0] = ix[:-1]
        adj[ix[:-1], 1] = ix[1:]
        adj[ix[:, 1:], 2] = ix[:, :-1]
        adj[ix[:, :-1], 3] = ix[:, 1:]
    # Estimate exposure and channel offsets only from shared projected surface samples.
    gain = np.zeros((len(rows), 3), np.float32)
    for _ in range(4):
        corrected = base + gain[views]
        target = (corrected * score[:, :, None]).sum(1) / np.maximum(
            0.0001, score.sum(1)
        )[:, None]
        wt = score * photo[:, None] * (good.sum(1) > 2)[:, None]
        total = np.bincount(views.ravel(), weights=wt.ravel(), minlength=len(rows))
        for k in range(3):
            diff = (target[:, k, None] - corrected[:, :, k]).clip(-24, 24)
            gain[:, k] += np.bincount(
                views.ravel(), weights=(diff * wt).ravel(), minlength=len(rows)
            ) / (total + 8)
        gain = gain.clip(-24, 24)
    delta = np.abs(corrected - target[:, None, :]).mean(2)
    unary = (
        score / np.maximum(0.00001, score.max(1, keepdims=True))
        + 0.3 * score
        - np.minimum(0.45, delta * 0.009)
    )
    unary[~good] = -10
    label = optimize(unary, views, corrected, adj)
    choice = views[np.arange(count), label].astype(np.int32)
    choice[~direct | ~photo] = -1
    selected = np.unique(choice[choice >= 0])
    print("selected", len(selected), flush=True)
    offset = np.zeros(len(rows), np.int64)
    shape = np.zeros((len(rows), 2), np.int32)
    rawpath = cache / "source.bgra"
    with rawpath.open("wb") as stream:
        for j in selected:
            name, r = rows[j]
            assert "exclude" not in r and name != "019_9"
            im = cv2.imread(str(cache / (name + ".png")))
            mask = cv2.imread(str(cache / (name + "_mask.png")), 0)
            offset[j] = stream.tell() // 4
            shape[j] = im.shape[:2]
            cv2.merge((*cv2.split(im), mask)).tofile(stream)
    raw = np.memmap(rawpath, dtype=np.uint8, mode="r").reshape(-1, 4)
    sheets = {}
    stats = {}
    for name, node, role, n, sy, sx, lo, w, h, coeff, size, normal in patches:
        if name not in sheets:
            W, H = sizes[name]
            sheets[name] = np.full((H, W, 3), 158, np.uint8)
        key = name.split("_")[1]
        if key == "13":
            key = "00"
        region = np.s_[n : n + sy * sx]
        valid = direct[region] & photo[region]
        for tag, m in [
            (key, np.ones(len(valid), bool)),
            ("all", np.ones(len(valid), bool)),
            ("lobby", low[region]),
        ]:
            active = seen[region] & m
            stats.setdefault(tag, np.zeros(5))
            stats[tag] += area[n] * np.array(
                [
                    m.sum(),
                    active.sum(),
                    (valid & m).sum(),
                    (active & photo[region]).sum(),
                    (m & ~photo[region]).sum(),
                ]
            )
        bg = (
            [166, 166, 166]
            if role == "photo"
            else [155, 150, 136]
            if role == "mirror"
            else [115, 101, 79]
        )
        if "Slab" in node:
            bg = [106, 123, 148]
        if "Lid" in node:
            bg = [205, 207, 211]
        if not valid.any():
            image = np.full((h, w, 3), bg, np.uint8)
        else:

            def expand(x, method=cv2.INTER_NEAREST, sy=sy, sx=sx, w=w, h=h):
                return cv2.resize(x.reshape(sy, sx, -1), (w, h), interpolation=method)

            ids = expand(choice[region])
            tex = np.zeros((h, w, 4), np.float32)
            sample(tex, ids, P, lo, coeff, raw, offset, shape, gain)
            mask = tex[:, :, 3] == 0
            src = tex[:, :, :3].copy()
            if mask.all():
                src[:] = bg
            elif mask.any():
                nearest = distance_transform_edt(
                    mask, return_distances=False, return_indices=True
                )
                filled = src[tuple(nearest)]
                src[mask] = cv2.blur(filled, (23, 23))[mask]
            # Correct low frequency residuals to the shared overlap estimate.
            ref = target[region].copy()
            if not valid.all():
                ix = distance_transform_edt(
                    ~valid.reshape(sy, sx), return_distances=False, return_indices=True
                )
                ref = ref.reshape(sy, sx, 3)[tuple(ix)]
            corr = expand(ref, cv2.INTER_LINEAR) - cv2.blur(src, (13, 13))
            src += cv2.blur(corr.clip(-28, 28), (17, 17)) * 0.72
            src = balance(src, ids)
            edge = (
                cv2.dilate(ids.astype(np.float32), np.ones((3, 3), np.uint8))
                != cv2.erode(ids.astype(np.float32), np.ones((3, 3), np.uint8))
            ).astype(np.float32)
            weight = cv2.GaussianBlur(edge, (9, 9), 1.8) * 1.9
            src += (cv2.GaussianBlur(src, (9, 9), 1.6) - src) * weight[:, :, None]
            image = np.clip(src, 0, 255).astype(np.uint8)
        x, y = lo
        sheets[name][y - 3 : y + h + 3, x - 3 : x + w + 3] = cv2.copyMakeBorder(
            image, 3, 3, 3, 3, cv2.BORDER_REPLICATE
        )
    for name, sheet in sheets.items():
        assert cv2.imwrite(
            str(out / (name + ".jpg")), sheet, [cv2.IMWRITE_JPEG_QUALITY, 94]
        )
    report = {
        "frames": [rows[j][0] for j in selected],
        "areas": {k: v.tolist() for k, v in stats.items()},
        "candidates": len(rows) - 6,
        "patches": len(patches),
        "samples": count,
    }
    print(report["areas"], flush=True)
    (out / "coverage.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    glb, cache, out = map(Path, sys.argv[1:4])
    out.mkdir(parents=True, exist_ok=True)
    data = {}
    for part in ["views", "reference"]:
        data.update(json.loads((cache / (part + ".json")).read_bytes()))
    rows = [
        (n, r)
        for n, r in sorted(data.items())
        if n != "019_9" and r.get("exclude") in (None, "holdout")
    ]
    tri, patches, sizes, pos = geometry(glb)
    norm = np.concatenate([np.tile(p[-1], (p[4] * p[5], 1)) for p in patches])
    low = (
        (pos[:, 0] > 7.2) & (pos[:, 0] < 9.5) & (pos[:, 1] < -3.8) & (pos[:, 1] > -5.65)
    )
    print(len(rows), len(pos), len(patches), flush=True)
    # The geometry or mask cache can change even when camera names do not.
    select()

    bake()
