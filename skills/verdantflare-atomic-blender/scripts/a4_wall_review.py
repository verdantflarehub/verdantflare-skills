"""Compare the unchanged laundry and the Mech infill. Reuse audited native camera calibration."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np

root, out = map(Path, sys.argv[1:])
out.mkdir(exist_ok=True, parents=True)
read = lambda f: json.loads((root / ("021/survey/" + f + ".json")).read_bytes())
cams = read("cams")
T = np.array(read("fits")["A"]["candidate"])
corners = {
    634: [(219, 94)],
    635: [(213, 89), (104, 90)],
    636: [(190, 84), (71, 84)],
    637: [(171, 78), (39, 78)],
    638: [(166, 79), (24, 78)],
}
foot = {
    634: (302, 245),
    635: (300, 250),
    636: (288, 255),
    637: (277, 260),
    638: (280, 275),
}
result = {}
for i, pairs in corners.items():
    c = cams[str(i)]
    P = T @ c["pose"]
    fx, fy, x, y = c["K"][:4]
    o = P[:3, 3]

    def ray(u, v, P=P, o=o, fx=fx, fy=fy, x=x, y=y):
        d = P[:3, :3] @ [(2 * u - x) / fx, (2 * v - y) / fy, 1]
        return o + d * (4.05 - o[0]) / d[0]

    a = np.array([ray(*p) for p in pairs])
    z = ray(*foot[i])[2]
    result[i] = {"raw": a.tolist(), "floor": z, "height": (a[:, 2] - z).tolist()}
print(result)
(out / "laundry.json").write_text(json.dumps(result, indent=2))
board = np.full((620, 1260, 3), 248, np.uint8)
for j in range(2):

    def xy(x, y, j=j):
        return (int(j * 630 + 60 + (x - 2.7) * 255), int(100 + (y - 5.35) * 255))

    def rect(x, y, X, Y, col=(101, 100, 95), xy=xy):
        cv2.rectangle(board, xy(x, y), xy(X, Y), col, -1)

    rect(2.84, 5.42, 4.05, 5.55)
    rect(2.84, 5.55, 2.97, 7.1)
    rect(2.97, 6.43, 4.05, 6.56)
    rect(3.93, 5.55, 4.05, 5.60)
    rect(3.93, 6.38, 4.05, 6.63)
    rect(3.05, 5.62, 3.80, 6.36, (226, 216, 199))
    rect(4, 6.63, 4.04, 7.1, (171, 150, 133))
    if j:
        rect(3.93, 5.60, 4.05, 6.38, (100, 150, 30))
    else:
        rect(4, 5.60, 4.04, 6.38, (40, 135, 245))
        rect(4.04, 5.62, 4.1, 5.68, (40, 135, 245))
    cv2.putText(
        board,
        ["A19 / door 0.78m", "A4 v2 / continuous wall"][j],
        (j * 630 + 50, 65),
        0,
        0.8,
        (40, 40, 40),
        2,
    )
    cv2.putText(board, "MECH", xy(3.22, 6.04), 0, 0.7, (40, 40, 40), 2)
    cv2.putText(board, "Laundry", xy(3.2, 6.87), 0, 0.65, (40, 40, 40), 1)
cv2.putText(
    board,
    "Same equipment volume   |   wall x 3.93 - 4.05 m   |   access not observed",
    (65, 588),
    0,
    0.81,
    (50, 50, 50),
    2,
)
cv2.imwrite(str(out / "plan.png"), board)
for i in (637, 208, 212):
    c = cams[str(i)]
    A = T if i == 637 else np.array(read("kitchen"))
    fx, fy, x, y = c["K"][:4]
    Q = (
        np.array([[fx, 0, x], [0, fy, y], [0, 0, 1.0]])
        @ np.linalg.inv(A @ c["pose"])[:3]
    )
    panels = []
    for j in range(2):
        frame = cv2.imread(str(root / f"021/survey/{i}.jpg"))

        def point(y, z, Q=Q):
            a = Q @ [4.05, -y, z, 1]
            return tuple(np.int32(a[:2] / a[2] / 2))

        if j == 0:
            for a, b in [
                ((5.6, 0), (5.6, 2.05)),
                ((6.38, 0), (6.38, 2.05)),
                ((5.6, 2.05), (6.38, 2.05)),
            ]:
                cv2.line(frame, point(*a), point(*b), (0, 160, 255), 2)
        else:
            overlay = frame.copy()
            cv2.fillConvexPoly(
                overlay,
                np.array(
                    [
                        point(a, b)
                        for a, b in [(5.6, 0), (5.6, 2.05), (6.38, 2.05), (6.38, 0)]
                    ]
                ),
                (100, 230, 50),
            )
            frame = cv2.addWeighted(frame, 0.82, overlay, 0.18, 0)
        cv2.putText(
            frame,
            str(i) + [" / original opening", " / wall infill footprint"][j],
            (15, 337),
            0,
            0.73,
            (255, 255, 255),
            2,
        )
        panels.append(frame)
    cv2.imwrite(str(out / f"mech_{i}.png"), np.hstack(panels))
