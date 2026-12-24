"""CPU cross-check of indoor SPZ compositing, not the CUDA trainer."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
from main import world_from_camera_to_opencv_w2c
from numba import njit
from scipy.spatial.transform import Rotation
from spz_v2 import decode_for_evaluation

root = Path(sys.argv[1])
d = root / "background"
bg = np.array(list(bytes.fromhex((d / "bg.txt").read_text().strip())), float) / 255
xyz, q, scale, opacity, sh = decode_for_evaluation(root / "indoor-test/scene.spz")
R = Rotation.from_quat(q[:, [1, 2, 3, 0]]).as_matrix()
M = R * scale[:, None, :]


@njit
def composite(uv, cov, conic, colors, opa, order):
    out = np.zeros((720, 1280, 3), np.float32)
    trans = np.ones((720, 1280), np.float32)
    done = np.zeros((720, 1280), np.bool_)
    for i in order:
        a, b, c = conic[i, 0, 0], conic[i, 0, 1], conic[i, 1, 1]
        u, v = uv[i]
        lim = min(3.33, np.sqrt(2 * np.log(255 * opa[i])))
        rx, ry = (
            np.ceil(lim * np.sqrt(cov[i, 0, 0])),
            np.ceil(lim * np.sqrt(cov[i, 1, 1])),
        )
        for y in range(
            max(0, int(np.floor((v - ry) / 16)) * 16),
            min(720, int(np.ceil((v + ry) / 16)) * 16),
        ):
            dy = y + 0.5 - v
            for x in range(
                max(0, int(np.floor((u - rx) / 16)) * 16),
                min(1280, int(np.ceil((u + rx) / 16)) * 16),
            ):
                if done[y, x]:
                    continue
                dx = x + 0.5 - u
                power = 0.5 * (a * dx * dx + c * dy * dy) + b * dx * dy
                if power < 0 or power > 5.55:
                    continue
                alpha = min(0.999, opa[i] * np.exp(-power))
                if alpha < 1 / 255:
                    continue
                T = trans[y, x]
                if T * (1 - alpha) < 1e-4:
                    done[y, x] = True
                    continue
                for ch in range(3):
                    out[y, x, ch] += T * alpha * colors[i, ch]
                trans[y, x] = T * (1 - alpha)
    return out, trans


def save(name, im):
    assert cv2.imwrite(
        str(d / name), np.rint(np.clip(im, 0, 1) * 255).astype("uint8")[:, :, ::-1]
    )


for j, f in enumerate(json.loads((root / "hd/frames.json").read_bytes())[:3]):
    pose = np.array(f["world_from_camera"]).reshape(4, 4)
    V = world_from_camera_to_opencv_w2c(f["world_from_camera"], "opengl")
    cam = xyz @ V[:3, :3].T + V[:3, 3]
    Z = cam[:, 2]
    ids = np.flatnonzero(Z > 0.01)
    z = Z[ids]
    uv = cam[ids, :2] / z[:, None] * 640 + [640, 360]
    J = np.zeros((len(z), 2, 3))
    J[:, 0, 0] = J[:, 1, 1] = 640 / z
    J[:, :, 2] = (
        -np.clip(cam[ids, :2] / z[:, None], [-1.3, -0.73125], [1.3, 0.73125])
        * 640
        / z[:, None]
    )
    A = J @ V[:3, :3] @ M[ids]
    cov = A @ A.transpose(0, 2, 1) + 0.3 * np.eye(2)
    conic = np.linalg.inv(cov)
    vec = xyz[ids] - pose[:3, 3]
    x, y, t = (vec / np.linalg.norm(vec, axis=1)[:, None]).T
    basis = np.stack(
        [
            np.full_like(x, 0.2820947918),
            -0.488602512 * y,
            0.488602512 * t,
            -0.488602512 * x,
            1.092548431 * x * y,
            -1.092548431 * y * t,
            0.315391565 * (3 * t * t - 1),
            -1.092548431 * x * t,
            0.546274215 * (x * x - y * y),
        ],
        1,
    )
    col = np.maximum(0, 0.5 + np.einsum("ni,nic->nc", basis, sh[ids]))
    rgb, T = composite(uv, cov, conic, col, opacity[ids], np.argsort(z, kind="stable"))
    save(f"cpu-{j}-black.png", rgb)
    save(f"cpu-{j}-original.png", rgb + T[:, :, None] * bg)
    np.save(d / f"trans-{j}.npy", T)
    held = cv2.imread(str(root / f"indoor-test/held-{j}.png"))
    print(
        j,
        cv2.PSNR(held, cv2.imread(str(d / f"cpu-{j}-black.png"))),
        np.quantile(1 - T, [0, 0.001, 0.01, 0.05, 0.5]),
        (1 - T < 0.05).mean(),
        flush=True,
    )
