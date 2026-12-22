"""Read-only A4 doorway survey. Usage: python a4_door_audit.py T1.5-root T1.6-root.

All measured marks are on the 640x360 review copies. Project onto the original
1280x720 calibration. Never install this diagnostic fit as an approved pose.
"""

import json
import sys
import tarfile
from pathlib import Path

import cv2
import numpy as np
from a4_structure import structure
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

# Coordinates manually picked on 640x360 survey JPEGs. Report native 1280x720.
W = {
    451: [(231, 35), (418, 39), (249, 219), (413, 208), (455, 208), (464, 17)],
    456: [(225, 56), (404, 70), (231, 239), (395, 236), (436, 236), (447, 55)],
    458: [(180, 42), (364, 61), (192, 233), (358, 222), (397, 222), (405, 46)],
}
FLOOR = {
    469: [(158, 252), (513, 277)],
    473: [(117, 236), (469, 243)],
    481: [(147, 202), (502, 224)],
}
# Strike-side line at y=180 and the middle hinge on bedroom B.
BED = {
    438: (231, 387, 172),
    439: (226, 415, 176),
    440: (215, 455, 183),
    441: (210, 505, 195),
    442: (192, 589, 198),
}
BATH = {
    440: (232, 152.5),
    441: (256, 155),
    442: (281, 149),
    443: (308.5, 156.5),
    444: (344, 158.5),
    445: (385, 158),
}
WINDOW = [[x, -0.12, z] for z in (2.38, 0.06) for x in (8.1, 10.44)]
ROOM = [[11.09, -0.17, 0], [11.09, -4.23, 0]]
VAL = {458, 481, 441, 443}
center = np.array([8.5, -4.0, 1.4])


def adjust(a):
    R = Rotation.from_rotvec(a[:3]).as_matrix() * np.exp(a[6])
    A = np.eye(4)
    A[:3, :3] = R
    A[:3, 3] = center + a[3:6] - R @ center
    return A @ T


def k(c):
    fx, fy, x, y = c["K"][:4]
    return np.array([[fx, 0, x], [0, fy, y], [0, 0, 1.0]])


def proj(i, q):
    p = q @ np.c_[np.atleast_2d(i), np.ones(len(np.atleast_2d(i)))].T
    return (p[:2] / p[2]).T


def line_x(Q, x, y, v):
    a, b = proj([[x, y, 0], [x, y, 2.05]], Q)
    return a[0] + (v - a[1]) * (b[0] - a[0]) / (b[1] - a[1])


def residuals(a):
    U = adjust(a)
    for i in sorted(set(W) | set(FLOOR) | set(BED) | set(BATH)):
        c = cams[str(i)]
        Q = k(c) @ np.linalg.inv(U @ c["pose"])[:3]
        if W.get(i):
            dif = proj(WINDOW + [ROOM[0], [11.09, -0.17, 2.66]], Q) - np.array(W[i]) * 2
            yield i, "window", dif[:4]
            yield i, "front", dif[4:]
        if i in FLOOR:
            dif = proj(ROOM, Q) - np.array(FLOOR[i]) * 2
            yield i, "front", dif[:1]
            yield i, "back", dif[1:]
        if i in BED:
            x, u, v = BED[i]
            yield i, "bed_strike", np.array([[line_x(Q, 7.69, -4.63, 360) - 2 * x]])
            yield i, "bed_hinge", proj([7.69, -5.45, a[7]], Q) - [2 * u, 2 * v]
        if i in BATH:
            yield i, "bath_hinge", proj([9.19, -4.46, a[8]], Q) - np.array(BATH[i]) * 2


def residual(a):
    return np.hstack([d.ravel() for i, key, d in residuals(a) if i not in VAL])


p0 = np.r_[np.zeros(7), 1.3, 1.3]


def solve(start, loss):
    return least_squares(
        residual,
        start,
        loss=loss,
        f_scale=10,
        bounds=([-1] * 6 + [-0.5, 0.8, 0.8], [1] * 6 + [0.5, 1.55, 1.55]),
        max_nfev=500,
    )


def intersect(obs, fn):
    rows = []
    for i, xy in obs.items():
        q = fn(i)
        rows.extend(
            [(q[j] - 2 * v * q[2]) / np.linalg.norm(q[2, :3]) for j, v in enumerate(xy)]
        )
    v = np.linalg.svd(rows)[2][-1]
    init = v[:3] / v[3]

    def err(p):
        return np.concatenate(
            [proj(p, fn(i))[0] - np.array(uv) * 2 for i, uv in obs.items()]
        )

    sol = least_squares(err, init)
    return sol.x, np.linalg.norm(sol.fun.reshape(-1, 2), axis=1)


def door(key):
    a, b, X, h, kind = {
        "entry": (4.23, 5.16, 9.54, 2.12, 0),
        "bedA": (2.29, 3.14, 4.295, 2.05, 0),
        "bathA": (0.83, 1.65, 4.295, 2.05, 0),
        "guest": (4.49, 5.33, 1.82, 2.05, 1),
        "closetA": (1.02, 1.84, 7.735, 2.05, 0),
        "closetB": (9.38, 10.20, 7.615, 2.05, 0),
        "mech": (5.60, 6.38, 4.05, 2.05, 1),
        "laundry": (6.63, 8.18, 4.05, 2.05, 1),
        "bedB": (4.63, 5.45, 7.69, 2.05, 1),
        "bathB": (4.46, 5.31, 9.19, 2.05, 1),
    }[key]
    return [[X, -y, z] if kind else [y, -X, z] for z in (h, 0) for y in (a, b)]


# Ordered by the low/high coordinate of each lintel then sill.
# None denotes an occluded end. No hinge estimates substituted for missing corners.
SURVEY = {
    "entry": (
        "entry",
        {
            407: [(423, 122), (390, 123), (422, 194), (390, 193)],
            408: [(435, 118), (400, 119), (433, 192), (399, 191)],
            420: [(490, 101), (450, 103), (485, 186), (447, 185)],
            424: [(519, 89), (473, 92), (514, 178), (471, 177)],
        },
    ),
    "bedA": (
        "A",
        {
            646: [(365, 67), (396, 27), (370, 289), None],
            647: [(361, 62), (398, 24), (365, 297), None],
            648: [(349, 57), None, (363, 315), None],
            649: [(347, 49), None, (353, 336), None],
        },
    ),
    "bathA": (
        "Areturn",
        {
            787: [(305, 83), None, (294, 286), None],
            788: [(314, 82), None, (304, 301), None],
            789: [(323, 77), None, (315, 314), None],
            790: [(311, 63), None, (307, 327), None],
            792: [(277, 33), None, None, None],
        },
    ),
    "closetA": (
        "bathA",
        {
            690: [(318, 43), (225, 46), (324, 265), (245, 267)],
            691: [(313, 46), (214, 46), (319, 266), (235, 268)],
            696: [(289, 49), (191, 49), (299, 274), (212, 278)],
            698: [(292, 49), (195, 50), (301, 277), (215, 278)],
        },
    ),
    "closetB": (
        "bathB",
        {
            563: [(566, 32), (444, 61), (554, 322), (444, 294)],
            565: [(443, 53), (344, 65), (434, 300), (343, 289)],
            566: [(402, 57), (304, 62), (393, 300), (304, 294)],
            568: [(285, 54), (170, 41), (278, 306), (174, 318)],
        },
    ),
    "laundry": (
        "A",
        {
            635: [(213, 89), (104, 90), None, None],
            636: [(190, 84), (71, 84), None, None],
            637: [(171, 78), (39, 78), None, None],
            638: [(166, 79), (24, 78), None, None],
        },
    ),
}
# Thermostat centre, confirmed by the two switches to either side.
SWITCH = {
    "A": {
        634: (262, 168),
        635: (258, 169),
        636: (242, 168),
        637: (227, 169),
        638: (225, 176),
        639: (220, 182),
        640: (206, 179),
        642: (157, 181),
    },
    "K": {208: (351, 31), 212: (287, 27)},
}


def pose(i, transform):
    c = cams[str(i)]
    return k(c) @ np.linalg.inv(transform @ c["pose"])[:3]


def source_images(ids):
    lookup = {cams[str(i)]["name"].split("_", 2)[2]: i for i in ids}
    for path in sorted((root / "020").glob("shard_*.tar")):
        with tarfile.open(path) as t:
            for m in t:
                if m.name not in lookup:
                    continue
                i = lookup[m.name]
                frame = cv2.imdecode(
                    np.frombuffer(t.extractfile(m).read(), np.uint8), 1
                )
                assert frame.shape[:2] == (720, 1280)
                c = cams[str(i)]
                yield i, cv2.undistort(frame, k(c), np.array(c["K"][4:]))


def describe(values):
    return {
        "count": len(values),
        "median": float(np.median(values)),
        "maximum": float(np.max(values)),
    }


def stats(a):
    values = {}
    for i, label, d in residuals(a):
        errors = np.linalg.norm(d, axis=1).tolist()
        values.setdefault(label, {})[i] = errors
    summary = {}
    for label, rows in values.items():
        summary[label] = {
            part: describe([x for i, row in rows.items() if select(i) for x in row])
            for part, select in [("all", lambda i: True), ("test", lambda i: i in VAL)]
        }
    return {
        "transform": adjust(a).tolist(),
        "adjustment": a.tolist(),
        "scale_ratio": float(np.exp(a[6])),
        "errors": values,
        "summary": summary,
    }


def outlines(image, Q, name, col):
    points = proj(door(name), Q)
    for a, b in [(0, 2), (0, 1), (1, 3)]:
        if min((Q @ np.r_[door(name)[j], 1])[2] for j in (a, b)) <= 0:
            continue
        cv2.line(
            image,
            tuple(np.rint(points[a]).astype(int)),
            tuple(np.rint(points[b]).astype(int)),
            col,
            3,
            cv2.LINE_AA,
        )


def overlay(frame, i, A, name):
    image = frame.copy()
    q = pose(i, A)
    if i in BED or i in BATH:
        outlines(image, q, "bathB", (0, 180, 255))
        if i in BED:
            outlines(image, q, "bedB", (255, 90, 230))
            x, u, v = BED[i]
            for mark in [(2 * x, 360), (2 * u, 2 * v)]:
                cv2.circle(image, mark, 7, (255, 255, 0), 3)
        if i in BATH:
            cv2.circle(
                image, tuple(np.int32(np.array(BATH[i]) * 2)), 7, (255, 255, 0), 3
            )
    elif i in W:
        p = proj(WINDOW, q).round().astype(int)
        cv2.polylines(image, [p[[0, 1, 3, 2]]], True, (0, 180, 255), 3)
        for x, y in W[i]:
            cv2.circle(image, (2 * x, 2 * y), 7, (255, 255, 0), 3)
    else:
        p = proj(ROOM, q).round().astype(int)
        cv2.line(image, tuple(p[0]), tuple(p[1]), (0, 180, 255), 3)
        for x, y in FLOOR[i]:
            cv2.circle(image, (2 * x, 2 * y), 7, (255, 255, 0), 3)
    cv2.putText(
        image, name, (15, 685), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2
    )
    return image


def door_stats():
    result = {}
    for name, (key, marks) in SURVEY.items():
        errors = {}
        for i, row in marks.items():
            p = proj(door(name), pose(i, transforms[key]))
            errors[i] = [
                float(np.linalg.norm(p[j] - np.array(pt) * 2))
                for j, pt in enumerate(row)
                if pt
            ]
        result[name] = dict(
            errors=errors, **describe([x for row in errors.values() for x in row])
        )
    for key, marks in SWITCH.items():
        matches = {}
        for i, (x, y) in marks.items():
            M = pose(i, transforms[key])
            d = np.linalg.solve(M[:, :3], [2 * x, 2 * y, 1])
            c = (transforms[key] @ cams[str(i)]["pose"])[:3, 3]
            q = c + d * (4.05 - c[0]) / d[0]
            matches[i] = {
                "xyz": q.tolist(),
                "in_opening": bool(-6.38 < q[1] < -5.60 and 0 < q[2] < 2.05),
            }
        result["Mech_" + key] = matches
    return result


def plan(a):
    board = np.full((680, 1280, 3), 249, np.uint8)
    for j, t in enumerate((T, adjust(a))):

        def xy(q, j=j):
            return (
                int(640 * j + 65 + (q[0] - 6.7) * 174),
                int(135 + (-q[1] - 3.32) * 174),
            )

        for name in ("071", "094", "097"):
            lo, hi = walls[name]
            cv2.rectangle(
                board,
                xy(np.maximum(lo, [6.68, -5.85, 0])),
                xy(np.minimum(hi, [9.84, -3.2, 3])),
                (138, 138, 138),
                -1,
            )
            cv2.putText(
                board,
                name,
                xy(np.maximum(lo, [6.68, -5.85, 0])),
                0,
                0.55,
                (35, 35, 35),
                1,
            )
        for x, y, Y in [(7.69, -4.63, -5.45), (9.19, -4.46, -5.31)]:
            cv2.line(board, xy([x, y]), xy([x, Y]), (0, 143, 232), 3)
        for i in range(438, 447):
            c = (t @ cams[str(i)]["pose"])[:3, 3]
            u, v = xy(c)
            cv2.circle(
                board,
                (u, v),
                5,
                (70, 55, 220) if j == 0 and i in (442, 443) else (140, 100, 0),
                -1,
            )
            cv2.putText(
                board,
                str(i),
                (u - 15, v + 23 if i % 2 else v - 12),
                0,
                0.47,
                (90, 70, 0),
                1,
            )
        cv2.putText(
            board,
            ["B / existing poses", "B / trial poses"][j],
            (32 + 640 * j, 43),
            0,
            0.78,
            (28, 28, 28),
            2,
        )
    cv2.putText(
        board,
        "Fixed A19 geometry  |  orange = openings, dots = camera centres  |  not a construction plan",
        (30, 630),
        0,
        0.68,
        (60, 60, 60),
        1,
    )
    return board


def check(obs, t, test):
    fn = lambda i: pose(i, t)
    train = {i: p for i, p in obs.items() if i not in test}
    if len(train) < 3:
        return None
    xyz, e = intersect(train, fn)
    rays = np.array([xyz - (t @ cams[str(i)]["pose"])[:3, 3] for i in train])
    rays /= np.linalg.norm(rays, axis=1)[:, None]
    angle = np.degrees(np.arccos(np.clip((rays @ rays.T).min(), -1, 1)))
    hold = {
        i: float(np.linalg.norm(proj(xyz, fn(i))[0] - np.array(p) * 2))
        for i, p in obs.items()
        if i in test
    }
    positive = all((fn(i) @ np.r_[xyz, 1])[2] > 0 for i in obs)
    return {
        "xyz": xyz.tolist(),
        "angle_deg": float(angle),
        "train": describe(e),
        "test": hold,
        "usable": bool(
            positive
            and angle >= 3
            and max(e) < 10
            and max(hold.values(), default=99) < 10
        ),
    }


def save(name, image):
    assert cv2.imwrite(str(out / (name + ".png")), image)


if __name__ == "__main__":
    root, output = map(Path, sys.argv[1:])
    out = output / "v2/door-audit"
    out.mkdir(parents=True, exist_ok=True)
    walls = structure(output / "final-2B2_A4.glb")
    print(walls)

    def read(name):
        return json.loads((root / "021/survey" / (name + ".json")).read_bytes())

    cams = read("cams")
    transforms = {
        key: np.array(f["candidate"])
        for key, f in read("fits").items()
        if "candidate" in f
    }
    transforms["K"] = np.array(read("kitchen"))
    T = transforms["B"]
    fit = solve(p0, "soft_l1")
    assert fit.success
    trial = adjust(fit.x)
    report = {
        "original": stats(p0),
        "trial": stats(fit.x),
        "linear": stats(solve(p0, "linear").x),
        "survey": door_stats(),
    }
    for tag, t in [("original", T), ("trial", trial)]:
        report[tag]["centres"] = {}
        for i in (442, 443):
            c = (t @ cams[str(i)]["pose"])[:3, 3]
            report[tag]["centres"][i] = {
                "xyz": c.tolist(),
                "inside": [
                    n
                    for n, (lo, hi) in walls.items()
                    if np.all(c > lo) and np.all(c < hi)
                ],
            }
    tri = {
        "bedB": check({i: p[1:] for i, p in BED.items()}, T, VAL),
        "bathB": check(BATH, T, VAL),
    }
    for name, (key, marks) in SURVEY.items():
        tri[name] = [
            check(
                {i: r[j] for i, r in marks.items() if r[j]},
                transforms[key],
                {max(marks)},
            )
            for j in range(4)
        ]
    tri["Mech_A"] = check(SWITCH["A"], transforms["A"], {642})
    report["triangulation"] = tri
    (out / "audit.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    save("plan", plan(fit.x))
    ids = set(VAL) | {440, 637, 642, 208, 212} | {max(m) for _, m in SURVEY.values()}
    for i, frame in source_images(ids.copy()):
        ids.remove(i)
        if i in VAL or i == 440:
            save(
                "B_" + str(i),
                np.hstack(
                    [
                        overlay(frame, i, t, str(i) + " / " + label)
                        for t, label in [(T, "original"), (trial, "trial")]
                    ]
                ),
            )
        else:
            for name, (key, marks) in SURVEY.items():
                if i in marks:
                    outlines(frame, pose(i, transforms[key]), name, (255, 100, 200))
                    for pt in marks[i]:
                        if pt:
                            cv2.circle(
                                frame, tuple(np.array(pt) * 2), 6, (255, 255, 0), 2
                            )
            for key, marks in SWITCH.items():
                if i in marks:
                    outlines(frame, pose(i, transforms[key]), "mech", (0, 180, 255))
                    cv2.circle(
                        frame, tuple(np.array(marks[i]) * 2), 10, (255, 255, 0), 2
                    )
            save("door_" + str(i), frame)
    assert not ids, ids
