"""Optional refinement for grounded shots using the K14 neutral skeleton."""

import numpy as np
import torch
from scipy.signal import find_peaks


def tensor(value):
    return torch.as_tensor(value, dtype=torch.float64)


def norm(value):
    return torch.nn.functional.normalize(value, dim=-1)


def sq(x):
    return x.square().sum()


def up(x, y):
    return norm(y - (x * y).sum(-1, keepdim=True) * x)


def fk(root, ax, spine, limb):
    a, c = ax.unbind(1)
    s = tensor([1, -1])[None, :, None]
    neck = (
        root
        + 0.115 * up(a, 0.35 * spine + tensor([0, 0.65, 0]))
        + 0.175 * spine
        + 0.2 * up(c, spine)
    )
    hip = root[:, None] + 0.098 * s * a[:, None]
    shoulder = neck[:, None] + 0.167 * s * c[:, None]
    elbow = shoulder + 0.287 * limb[:, 4:6]
    wrist = elbow + 0.247 * limb[:, 6:8]
    knee = hip + 0.405 * limb[:, :2]
    ankle = knee + 0.400 * limb[:, 2:4]
    p = torch.cat((shoulder, elbow, wrist, hip, knee, ankle), dim=1)
    return p


def peak_pairs(x, ok):
    """Compare only complete windows and ignore stronger adjacent peaks."""
    acc = []
    for k in range(12):
        for y in [0, 1]:
            for sign in [-1, 1]:
                v = sign * x[:, k, y]
                peaks, _ = find_peaks(v, prominence=2)
                for i in peaks:
                    if i < 3 or i + 3 >= len(x) or not ok[i - 3 : i + 4, k].all():
                        continue
                    if v[i] + 0.01 < v[i - 3 : i + 4].max():
                        continue
                    for off in [-3, -2, -1, 1, 2, 3]:
                        gap = v[i] - v[i + off]
                        acc.append([i, k, y, sign, i + off, min(0.4, gap * 0.55)])
    return np.array(acc).reshape(-1, 6)


def refine_grounded(track, observations, center=None, scale=None):
    """Refit a solved regular track. Observations and camera must share a pixel frame.

    By default use the original observation frame and invert floor compensation.
    Return a new mapping, preserving the time grid, source data and visibility mask.
    """
    r = dict(track)
    n = len(r["time"])
    dt = np.diff(r["time"])
    if (
        n < 4
        or not np.allclose(dt, dt[0], atol=1e-6)
        or not 1 / 120 - 1e-6 <= dt[0] <= 1 / 6 + 1e-6
    ):
        raise ValueError("Refinement requires regular samples at 6 to 120 fps")
    rate = round(1 / (24 * dt[0]), 6)
    if center is None:
        center = r["origin"] + np.stack((np.zeros(n), r["floor_shift"]), axis=1)
    if scale is None:
        scale = np.full(n, r["pixels_per_unit"])
    if (
        np.shape(center) != (n, 2)
        or np.shape(scale) != (n,)
        or not np.isfinite(center).all()
        or not np.isfinite(scale).all()
        or np.min(scale) <= 0
    ):
        raise ValueError("Expected finite camera centres and positive scales")
    if np.shape(observations) != (n, 17, 3):
        raise ValueError("Expected COCO observations")
    data = np.asarray(observations, float)[:, 5:]
    valid = r["observed"][:, 5:] & np.isfinite(data).all(-1) & (data[:, :, 2] >= 0.25)
    if not valid.any():
        raise ValueError("No visible joints")
    # Keep loss weights independent of video resolution.
    ratio = 110.0 / np.median(scale)
    scale = tensor(scale * ratio)[:, None, None]
    center = tensor(center * ratio)[:, None]
    q = np.where(valid[:, :, None], data[:, :, :2], 0) * ratio
    target = tensor(q)
    axis = tensor([1, -1])
    weights = tensor(np.where(valid, np.clip(data[:, :, 2] / 0.52, 0, 1), 0))[
        :, :, None
    ]
    keys = ("root", "axes", "spine", "directions")
    base = [tensor(r[k]) for k in keys]
    lobs = peak_pairs(q, valid)
    fr, k, y, sign, to = lobs[:, :5].astype(int).T
    sign = tensor(sign)
    margin = tensor(lobs[:, 5])
    contact = tensor(r["contact"])
    hold = (contact[1:] * contact[:-1])[:, :, None]
    # Adjacent steps alone allow slow skating over long planted intervals.
    active = contact.bool()
    starts = active.clone()
    starts[1:] &= ~active[:-1]
    groups = starts.T.flatten().cumsum(0)[active.T.flatten()] - 1
    counts = torch.bincount(groups)[:, None]
    peak_weight = tensor(
        np.where((k >= 10) & r["contact"][fr, k % 2] & r["contact"][to, k % 2], 0.14, 1)
    )
    offsets = [torch.zeros_like(x, requires_grad=True) for x in base]
    hand_offset = tensor(r.get("hand_axis", r["directions"][:, 6:])) - base[3][:, 6:]

    def forward():
        root = base[0] + offsets[0] * 0.24
        ax, sp, limb = [norm(a + b) for a, b in zip(base[1:], offsets[1:])]
        pts = fk(root, ax, sp, limb)
        height = pts[:, 10:, 1].amin(1) - 0.08
        root = root - height[:, None] * tensor([0, 1, 0])
        pts = pts - height[:, None, None] * tensor([0, 1, 0])
        return root, ax, sp, limb, pts

    basepts = forward()[-1].detach()

    def objective():
        opt.zero_grad()
        root, ax, sp, limb, p = forward()
        loc = p[:, :, :2] * scale * axis + center
        feet = p[:, 10:, [0, 2]].transpose(0, 1)[active.T]
        totals = feet.new_zeros((len(counts), 2)).index_add(0, groups, feet)
        drift = feet - (totals / counts)[groups]
        e = (loc - target) * weights
        loss = 0.8 * sq(e) + 34 * (torch.sqrt(1 + e.square() / 9) - 1).sum()
        loss += sq(drift * 570)
        loss += sq(torch.relu(torch.linalg.vector_norm(drift, dim=1) - 0.002) * 3200)
        dp = p - basepts
        loss += sq(dp * 52) + sq(dp[:, :, 2] * 90)
        loss += 0.65 * sq(torch.diff(dp, n=2, dim=0) * 100)
        loss += sq(torch.diff(e, dim=0)) * 0.23
        loss += (
            sq((limb - base[3]) * 8)
            + sq((ax - base[1]) * 14)
            + sq(torch.diff(ax, n=2, dim=0) * 14)
            + sq((ax[[0, -1]] - base[1][[0, -1]]) * 52)
        )
        loss += sq(torch.diff(limb, n=2, dim=0) * 3.1)
        loss += sq(
            torch.relu(
                torch.linalg.vector_norm(torch.diff(limb, dim=0), dim=2) - 0.55 / rate
            )
            * 92
        )
        loss += sq(torch.diff(p[:, 10:], dim=0) * hold * 100) * 430
        loss += sq((p[:, 10:, 1] - 0.08) * contact * 100) * 15
        # Limit convergence near the hip as well as at the mid-thigh.
        loss += sq(torch.relu(0.18 - ((p[:, 8] - p[:, 9]) * ax[:, 0]).sum(-1)) * 780)
        loss += sq(
            torch.relu(
                0.192
                - torch.linalg.vector_norm(
                    0.75 * (p[:, 6] - p[:, 7]) + 0.25 * (p[:, 8] - p[:, 9]), dim=1
                )
            )
            * 3650
        )
        loss += sq(
            torch.relu(
                0.19
                - torch.linalg.vector_norm(
                    0.5 * (p[:, 6] - p[:, 7] + p[:, 8] - p[:, 9]), dim=1
                )
            )
            * 1050
        )
        loss += sq(
            torch.relu(0.12 - torch.linalg.vector_norm(p[:, 10] - p[:, 11], dim=1))
            * 400
        )
        front = norm(torch.linalg.cross(ax[:, 0], sp))
        loss += sq(
            torch.relu(-((limb[:, :2] - limb[:, 2:4]) * front[:, None]).sum(2)) * 78
        )
        # Avoid folding the wrist into the torso when the image is ambiguous.
        neck = p[:, :2].mean(1)
        wrist = p[:, 4:6]
        palm = norm(limb[:, 6:] + hand_offset)
        samples = torch.cat(
            (
                p[:, 2:4, None]
                + tensor([0, 0.05, 0.10, 0.15, 0.20, 0.247])[None, None, :, None]
                * limb[:, 6:, None],
                wrist[:, :, None]
                + tensor([0.05, 0.105, 0.14])[None, None, :, None] * palm[:, :, None],
            ),
            2,
        )
        trunk = (
            root[:, None]
            + (neck - root)[:, None] * tensor([0, 0.23, 0.5, 0.75, 0.94])[None, :, None]
        )
        head = neck + 0.192 * up(ax[:, 1], sp * 0.65 + tensor([0, 0.35, 0]))
        centers = torch.cat((trunk, head[:, None]), 1)
        radius = tensor([0.153, 0.137, 0.134, 0.16, 0.155, 0.135])
        gap = torch.linalg.vector_norm(
            samples[:, :, :, None] - centers[:, None, None], dim=-1
        )
        loss += sq(torch.relu(radius - gap) * 295)
        loss += sq(torch.relu(-0.92 - (limb[:, 4:6] * limb[:, 6:]).sum(2)) * 100)
        loss += sq(
            torch.relu(
                torch.linalg.vector_norm(torch.diff(palm, dim=0), dim=-1) - 0.65 / rate
            )
            * 90
        )
        delta = sign * (loc[fr, k, y] - loc[to, k, y])
        loss += factor * sq(torch.relu(margin - delta) * peak_weight)
        loss += sq(
            torch.relu(
                torch.linalg.vector_norm(
                    torch.diff(p[:, 10:, [0, 2]], dim=0) * hold, dim=-1
                )
                - 0.0012 / rate
            )
            * 8200
        )
        loss.backward()
        return loss

    for factor, steps in [(5, 120), (70, 130), (700, 190)]:
        opt = torch.optim.LBFGS(offsets, max_iter=steps, line_search_fn="strong_wolfe")
        opt.step(objective)
    root, ax, sp, limb, p = [x.detach().numpy() for x in forward()]
    hand = hand_offset.numpy() + limb[:, 6:]
    r.update(
        root=root,
        axes=ax,
        spine=sp,
        directions=limb,
        points=p,
        hand_axis=hand / np.linalg.norm(hand, axis=2, keepdims=True),
    )
    pred = p[:, :, :2] * scale.numpy() * [1, -1] + center.numpy()
    r["error_px"] = np.where(valid, np.linalg.norm(pred - q, axis=-1) / ratio, np.nan)
    if not np.isfinite(pred).all() or any(
        not np.allclose(np.linalg.norm(x, axis=-1), 1)
        for x in (ax, sp, limb, r["hand_axis"])
    ):
        raise ValueError("Invalid refined pose")
    return r
