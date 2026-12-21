"""Refit 2.B2 candidates from observed points (320x180), mesh planes and prior cameras. Arguments: result root, 019 root. Positive drawing depth maps to negative world Y. Candidates require independent review."""

import json
import sys
from pathlib import Path

import numpy as np
from fit_apartment import similarity
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

p = Path(sys.argv[1])
cams = json.loads((p / "survey/cams.json").read_bytes())


def pose(i):
    return np.array(cams[str(i)]["pose"])


def intr(i):
    return np.array(cams[str(i)]["K"][:4]) / 4


data = {}
controls = json.loads((p / "survey/observations.json").read_bytes())
surfaces = controls["surfaces"]


def fit(key, ref, start, obs, check, variable=False):
    def transform(v):
        x, y, z, yaw, pitch, roll, s = v[:7]
        P = np.eye(4)
        P[:3, :3] = (
            Rotation.from_euler("ZXY", [-yaw, pitch, roll], degrees=True).as_matrix()
            @ np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]])
            * np.exp(s)
        )
        P[:3, 3] = [x, -y, z]
        return P @ np.linalg.inv(pose(ref))

    def err(v, obs):
        T = transform(v)
        e = []
        for i, rows in obs.items():
            fx, fy, cx, cy = intr(i)
            inv = np.linalg.inv(T @ pose(i))
            for x, y, z, u, w in rows:
                if type(x) == str:
                    x = v[7 if x == "L" else 8]
                a, b, c, _ = inv @ [x, -y, z, 1]
                e.extend(
                    [fx * a / max(c, 0.02) + cx - u, fy * b / max(c, 0.02) + cy - w]
                )
        return e

    init = np.array(start[:6] + [np.log(start[6])] + ([7.9, 10.45] if variable else []))

    def fun(v):
        return err(v, obs) + list(
            (v - init)
            / np.array(
                [0.7, 0.7, 0.14, 17, 9, 4, 0.6] + ([0.4, 0.35] if variable else [])
            )
            * 5
        )

    base = least_squares(fun, init, loss="soft_l1", f_scale=4, max_nfev=600)
    seed = transform(base.x)
    planes = []
    if key in surfaces:
        import trimesh

        m, j, axes = surfaces[key]
        path = p / f"reference/submodels/glomap/{m:04d}/{j:04d}"
        mesh = trimesh.load_scene(path / "scene_raw.glb").to_geometry()
        norm = json.loads((path / "cameras_extrinsics.json").read_bytes())[
            "world_transform"
        ]["colmap_to_scene"]
        mesh.apply_transform(seed @ np.linalg.inv(norm))
        for axis, h, hgoal in axes:
            take = (abs(mesh.vertices[:, axis] - h) < 0.075) & (
                abs(mesh.vertex_normals[:, axis]) > 0.93
            )
            pts = mesh.vertices[take]
            if len(pts) > 50:
                pts = pts[np.linspace(0, len(pts) - 1, 32).astype(int)]
                planes.append(
                    (
                        axis,
                        hgoal,
                        np.linalg.inv(seed) @ np.vstack([pts.T, np.ones(len(pts))]),
                    )
                )

    def refine(v):
        e = fun(v)
        for a, h, q in planes:
            r = (transform(v) @ q)[a] - h
            e.extend((np.percentile(r, [25, 50, 75]) * 30).tolist())
        return e

    sol = least_squares(refine, base.x, loss="soft_l1", f_scale=4, max_nfev=600)
    v = sol.x
    T = transform(v)

    def stats(o):
        return np.linalg.norm(np.reshape(err(v, o), (-1, 2)), axis=1).round(2).tolist()

    data[key] = {
        "ref": ref,
        "initial": start,
        "train": obs,
        "check": check,
        "parameters": v.tolist(),
        "candidate": T.tolist(),
        "fit_px": stats(obs),
        "check_px": stats(check),
    }
    data[key]["plane_checks"] = [
        [a, h, float(np.median((T @ q)[a] - h))] for a, h, q in planes
    ]
    print(
        key, v.round(2), "fit", round(np.median(stats(obs)), 1), "check", stats(check)
    )


for name, obs in controls["fits"].items():
    fit(name, obs["ref"], obs["initial"], obs["train"], obs["check"], name == "B")
(p / "survey/fits.json").write_text(json.dumps(data, indent=2))
d = json.loads((p.parent / "019/whole-2b2/alignment.json").read_bytes())
c = json.loads((p.parent / "019/reference/cameras_extrinsics.json").read_bytes())[
    "cameras"
]
T = np.array(d["scene_to_plan"])
t = controls["anchor_times"]
a = []
b = []
for v in c:
    i = int(v["name"].split("_")[-1].split(".")[0])
    f = round(30 * t[i])
    j = min(range(309), key=lambda j: abs(f - int(cams[str(j)]["name"][-9:-4])))
    if abs(f - int(cams[str(j)]["name"][-9:-4])) > 2 or j % 5 == 2:
        continue
    a.append(np.array(cams[str(j)]["pose"])[:3, 3])
    b.append((T @ np.reshape(v["c2w_opencv"], (4, 4)))[:3, 3])
M = similarity(np.array(a), np.array(b))
print(
    len(a),
    np.percentile(
        np.linalg.norm(np.array(a) @ M[:3, :3].T + M[:3, 3] - b, axis=1), [50, 90]
    ),
    M,
)
(p / "survey/kitchen.json").write_text(json.dumps(M.tolist()))
