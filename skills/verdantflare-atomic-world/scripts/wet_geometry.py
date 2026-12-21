import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation


def triangulate(cams, obs):
    rows = []
    for i, xy in obs.items():
        cam = cams[str(i)]
        inv = np.linalg.inv(cam["pose"])
        f, g, u, v = np.array(cam["K"][:4]) / 2
        rows.extend([(x - u) / f * inv[2] - inv[0] for x, y in xy])
        rows.extend([(y - v) / g * inv[2] - inv[1] for x, y in xy])
    n = len(xy)
    a = np.array(rows).reshape(-1, n, 4).transpose(1, 0, 2)
    pts = np.linalg.svd(a, full_matrices=False)[2][:, -1]
    return pts[:, :3] / pts[:, 3:]


def fit(cams, ref, init, obs, weights=(0.28, 0.32, 0.12, 12, 7, 4, 0.5)):
    pose = np.linalg.inv(cams[str(ref)]["pose"])
    initial = np.array([*init[:6], np.log(init[6])])

    def matrix(v):
        x, y, z, yaw, pitch, roll, log_s = v
        m = np.eye(4)
        m[:3, :3] = (
            Rotation.from_euler("ZXY", [-yaw, pitch, roll], degrees=True).as_matrix()
            @ np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]])
            * np.exp(log_s)
        )
        m[:3, 3] = [x, -y, z]
        return m @ pose

    def fun(v):
        T = matrix(v)
        e = []
        for i, points in obs.items():
            c = cams[str(i)]
            f, g, u, w = np.array(c["K"][:4]) / 2
            inv = np.linalg.inv(T @ c["pose"])
            for X, Y, Z, a, b in points:
                x, y, z, _ = inv @ [X, -Y, Z, 1]
                if a is not None:
                    e.append(x * f / max(z, 0.001) + u - a)
                if b is not None:
                    e.append(y * g / max(z, 0.001) + w - b)
        return e + list((v - initial) / weights * 7)

    sol = least_squares(fun, initial, loss="soft_l1", f_scale=5)
    return matrix(sol.x), sol.x, np.array(fun(sol.x)[:-7])


def backproject(c, T, pixels, axis, h):
    m = T @ c["pose"]
    f, g, u, w = np.array(c["K"][:4]) / 2
    directions = (
        np.array([[(a - u) / f, (b - w) / g, 1] for a, b in pixels]) @ m[:3, :3].T
    )
    return m[:3, 3] + directions * ((h - m[axis, 3]) / directions[:, axis, None])
