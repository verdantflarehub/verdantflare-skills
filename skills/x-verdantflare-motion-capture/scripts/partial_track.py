"""Recover visible K14 segments without assigning a standing pose to cropped limbs."""

import numpy as np
import torch
from scipy.ndimage import gaussian_filter1d

# Body rows are COCO 5..16, followed by shoulder and hip centres.
START = np.array([1, 0, 1, 2, 3, 7, 6, 7, 8, 9, 13])
END = np.array([0, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12])
LENGTH = np.array(
    [0.334, 0.287, 0.287, 0.247, 0.247, 0.196, 0.405, 0.405, 0.4, 0.4, 0.49]
)


def _centres(v):
    return np.concatenate(
        [v, v[:, :2].mean(1, keepdims=True), v[:, 6:8].mean(1, keepdims=True)], axis=1
    )


def solve_partial(points, depth, seconds, threshold=0.32):
    """Solve a single contiguous identity. Depth is relative to hips in template units.

    Output positions use screen right, up, towards camera. Edges are valid only
    where both endpoints have evidence. Scale and origin are camera parameters.
    """
    p = np.asarray(points, float)
    z = np.asarray(depth, float)
    t = np.asarray(seconds, float)
    n = len(p)
    if p.shape != (n, 17, 3) or z.shape != (n, 17) or t.shape != (n,) or n < 3:
        raise ValueError("Expected COCO points, relative depth and times for one track")
    dt = np.diff(t)
    if not np.isfinite(t).all() or (dt <= 0).any() or (dt > 0.2 + 1e-8).any():
        raise ValueError("Split the track at timestamp gaps")
    good = np.isfinite(p).all(-1) & np.isfinite(z) & (p[:, :, 2] > threshold)
    seen = good[:, 5:]
    visible = np.column_stack((seen, seen[:, :2].all(1), seen[:, 6:8].all(1)))
    usable = visible[:, START] & visible[:, END]
    xy = _centres(np.where(seen[:, :, None], p[:, 5:, :2], 0))
    dz = _centres(np.where(seen, z[:, 5:], 0))
    delta = xy[:, END] - xy[:, START]
    dist = np.linalg.norm(delta, axis=2)
    usable &= dist > 2
    estimates = np.where(usable, dist / LENGTH, 0)
    # The longest projected link gives a lower bound on camera scale.
    # A single mismatched wrist can be far from the rest of the body.
    ordered = np.sort(estimates, axis=1)
    peak = ordered[:, -1]
    second = ordered[:, -2]
    peak = np.where(second > 0, np.minimum(peak, second * 1.32), peak)
    use = peak > 20
    if use.sum() < 3:
        raise ValueError("Insufficient observed segments")
    med = np.median(peak[use])
    scale = gaussian_filter1d(
        np.clip(np.interp(t, t[use], peak[use]), med * 0.52, med * 1.85), 1.1
    )
    usable &= estimates < scale[:, None] * 1.5
    # Fit in local coordinates. A missing endpoint never contributes to the loss.
    center = xy[:, :12].sum(1) / np.maximum(1, seen.sum(1))[:, None]
    target = np.dstack(((xy - center[:, None]) * [1, -1] / scale[:, None, None], dz))
    initial = target[:, END] - target[:, START]
    initial[~usable] = [0, 1, 0]
    initial /= np.maximum(1e-8, np.linalg.norm(initial, axis=2, keepdims=True))
    tensor = lambda v: torch.as_tensor(np.ascontiguousarray(v), dtype=torch.float64)
    unit0 = tensor(initial)
    lengths = tensor(LENGTH[:, None])
    aim = tensor(target)
    correction = torch.zeros_like(unit0, requires_grad=True)
    zoom = torch.zeros(n, dtype=torch.float64, requires_grad=True)
    # Each disconnected component receives its own translation. Isolated
    # wrist or ankle points cannot constrain the otherwise visible torso.
    groups = np.zeros((n, 14, 14))
    for frame in range(n):
        groups_at_frame = np.arange(14)
        for first, last in zip(START[usable[frame]], END[usable[frame]]):
            groups_at_frame[groups_at_frame == groups_at_frame[last]] = groups_at_frame[
                first
            ]
        for j, u in [(12, 0), (13, 6)]:
            if visible[frame, j]:
                groups_at_frame[groups_at_frame == groups_at_frame[j]] = (
                    groups_at_frame[u]
                )
        groups[frame] = (
            groups_at_frame[:, None] == groups_at_frame[None, :]
        ) & visible[frame, None, :]
    weights = tensor(groups / np.maximum(1, groups.sum(2, keepdims=True)))
    active = tensor(usable)
    confidence = tensor(np.where(seen, np.clip(p[:, 5:, 2], 0, 1), 0))
    pair = active[1:] * active[:-1]
    time_step = tensor(np.clip(dt * 24, 0.55, 3))

    def forward():
        axis = torch.nn.functional.normalize(unit0 + correction, dim=-1)
        vec = axis * lengths
        hips = torch.stack((0.5 * vec[:, 5], -0.5 * vec[:, 5]), 1)
        shoulders = torch.stack((0.5 * vec[:, 0], -0.5 * vec[:, 0]), 1) + vec[:, 10:11]
        elbows = shoulders + vec[:, 1:3]
        knees = hips + vec[:, 6:8]
        xyz = torch.cat(
            (
                shoulders,
                elbows,
                elbows + vec[:, 3:5],
                hips,
                knees,
                knees + vec[:, 8:10],
                vec[:, 10:11],
                torch.zeros_like(vec[:, 10:11]),
            ),
            dim=1,
        )
        factor = (0.22 * zoom.tanh()).exp()
        goal = torch.cat((aim[:, :, :2] / factor[:, None, None], aim[:, :, 2:]), dim=2)
        xyz = xyz + torch.bmm(weights, goal - xyz)
        return xyz, axis, goal, factor

    opt = torch.optim.LBFGS(
        [correction, zoom], max_iter=65, line_search_fn="strong_wolfe"
    )

    def loss():
        opt.zero_grad()
        xyz, axis, goal, factor = forward()
        err = xyz - goal
        e = (err[:, END] - err[:, START]) * active[:, :, None]
        val = (
            0.002 * ((1 + (e[:, :, :2] / 0.032).square()).sqrt() - 1).sum()
            + 0.17 * e[:, :, 2].square().sum()
        )
        # Penalize cumulative elbow and wrist drift across several links.
        point = err[:, :12, :2] * confidence[:, :, None]
        val += 0.008 * ((1 + (point / 0.021).square()).sqrt() - 1).sum()
        speed = torch.diff(axis, dim=0) / time_step[:, None, None]
        val += 0.001 * (speed.square().sum(2) * pair).sum()
        val += (
            0.002
            * (torch.diff(speed, dim=0).square().sum(2) * pair[1:] * pair[:-1]).sum()
        )
        val += (
            0.0003 * zoom.square().sum()
            + 0.11 * torch.diff(factor).square().sum()
            + 0.0004 * correction.square().sum()
        )
        val.backward()
        return val

    opt.step(loss)
    xyz, _axis, goal, factor = [v.detach().numpy() for v in forward()]
    scale *= factor
    err = np.linalg.norm(xyz[:, :, :2] - goal[:, :, :2], axis=2) * scale[:, None]
    ok = visible & (err <= np.maximum(8, scale[:, None] * 0.065))
    mask = usable & ok[:, START] & ok[:, END]
    xyz[~visible] = np.nan
    err[~visible] = np.nan
    return {
        "time": t,
        "xyz": xyz,
        "origin": center,
        "pixels_per_unit": scale,
        "visible": visible,
        "edges": mask,
        "error_px": err,
        "observed": seen.copy(),
    }
