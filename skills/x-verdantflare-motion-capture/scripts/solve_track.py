"""Offline, single-shot kinematic fit. Axes: right, up, toward camera."""

import argparse
from pathlib import Path

import numpy as np
import torch
from scipy.ndimage import gaussian_filter1d


def unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-8)


def clean(points, seconds, max_gap=0.20):
    """Fill only short gaps for initialization, never promote their confidence."""
    q = np.array(points, dtype=float, copy=True)
    t = np.asarray(seconds, dtype=float)
    if q.shape != (len(t), 17, 3) or len(t) < 4 or not np.isfinite(t).all():
        raise ValueError("Expected time and COCO [frames,17,3] for one shot")
    if np.any(np.diff(t) <= 0) or np.max(np.diff(t)) > max_gap:
        raise ValueError("Nonmonotonic or discontinuous time; split the track")
    ok = np.isfinite(q).all(2) & (q[:, :, 2] >= 0.25)
    for j in range(17):
        ids = np.flatnonzero(ok[:, j])
        if not len(ids) and j < 5:
            q[:, j] = 0
            continue
        if not len(ids) or (
            j >= 5
            and max(
                t[ids[0]] - t[0],
                t[-1] - t[ids[-1]],
                np.max(np.diff(t[ids]), initial=0) - np.median(np.diff(t)),
            )
            > max_gap + 1e-8
        ):
            raise ValueError(f"Split track or correct missing joint {j}")
        for k in range(2):
            q[:, j, k] = np.interp(t, t[ids], q[ids, j, k])
    q[~ok, 2] = 0
    return q, ok


def align_sides(points, facing):
    """Choose the cheaper left/right assignment for each chain over a whole shot.

    facing is the expected screen projection of the body's left axis, e.g.
    +1 for frontal, 0 in profile and -1 for back. Preserve crossing wrists.
    """
    q = np.array(points, dtype=float, copy=True)
    facing = np.broadcast_to(np.asarray(facing, float), (len(q),))
    if not np.isfinite(facing).all() or (np.abs(facing) > 1).any():
        raise ValueError("Expected signed facing in [-1,1]")
    size = np.nanmedian(np.linalg.norm(q[:, 5, :2] - q[:, 11, :2], axis=1))
    if not np.isfinite(size) or size < 8:
        raise ValueError("Missing scale reference")
    swaps = np.zeros((len(q), 2), bool)
    for group, start in enumerate((5, 11)):
        x = q[:, start : start + 6]
        paths = np.stack((x, x[:, [1, 0, 3, 2, 5, 4]]), axis=1)
        valid = np.isfinite(paths).all(-1) & (paths[..., 2] >= 0.25)
        xy = np.nan_to_num(paths[..., :2]) / size
        width = xy[:, :, 0, 0] - xy[:, :, 1, 0]
        cost = 4 * np.maximum(0, -width * facing[:, None]) * valid[:, :, :2].all(-1)
        cost[:, 1] += 0.012
        back = np.zeros_like(cost, dtype=int)
        for k in range(1, len(q)):
            e = np.linalg.norm(xy[k - 1, :, None] - xy[k, None], axis=-1)
            keep = valid[k - 1, :, None] & valid[k, None]
            trans = (np.minimum(e, 0.85) ** 2 * keep).sum(-1) + 0.035 * (1 - np.eye(2))
            total = cost[k - 1, :, None] + trans
            back[k] = total.argmin(0)
            cost[k] += total.min(0)
        state = int(cost[-1].argmin())
        for k in range(len(q) - 1, -1, -1):
            swaps[k, group] = state
            x[k] = paths[k, state]
            state = back[k, state]
    return q, swaps


def floor_shift(points, seconds):
    """Grounded shots only. Return a reversible vertical camera correction."""
    q, seen = clean(points, seconds)
    y = np.where(seen[:, 15:17], q[:, 15:17, 1], -np.inf).max(1)
    ids = np.flatnonzero(np.isfinite(y))
    if not len(ids):
        raise ValueError("No foot observations")
    y = np.interp(seconds, np.asarray(seconds)[ids], y[ids])
    floor = gaussian_filter1d(y, 0.84, mode="nearest")
    return floor - np.median(floor)


def solve(
    points,
    seconds,
    depth=None,
    contacts=None,
    yaw=None,
    grounded=False,
    *,
    camera_relative=False,
):
    """Fit a single persistent identity. Depth hints in proxy pixels, relative to hips."""
    if camera_relative and (grounded or (contacts is not None and np.any(contacts))):
        raise ValueError("Support constraints require a stable ground reference")
    q, seen = clean(points, seconds)
    t = np.asarray(seconds, dtype=float)
    n = len(t)
    shift = floor_shift(points, t) if grounded else np.zeros(n)
    q[:, :, 1] -= shift[:, None]
    xy = q[:, :, :2]
    hip = xy[:, 11:13].mean(1)
    trunk = xy[:, 5:7].mean(1) - hip
    body = np.linalg.norm(trunk, axis=1)
    if np.median(body) < 8:
        raise ValueError("Insufficient trunk resolution")
    leg = np.linalg.norm(xy[:, 13:17] - xy[:, 11:15], axis=-1)
    # Stable camera scale, no frame-by-frame stretching of limbs.
    scale = max(
        np.percentile(body, 70) / 0.49,
        np.percentile(leg[:, :2] + leg[:, 2:], 85) / 0.815,
    )
    origin = np.array(
        [np.median(hip[:, 0]), np.percentile(xy[:, 15:17, 1], 85) + 0.077 * scale]
    )
    screen = (xy - origin) * [1.0, -1.0] / scale
    z = np.zeros((n, 17))
    if depth is not None:
        z = np.array(depth, dtype=float, copy=True)
        if z.shape != (n, 17) or not np.isfinite(z).all():
            raise ValueError("Bad depth hints")
        z -= z[:, 11:13].mean(1)[:, None]
        z = gaussian_filter1d(z / scale, 1.1, axis=0)
    ref = np.dstack((screen, z))

    def smooth(x):
        return gaussian_filter1d(x, 0.8, axis=0, mode="nearest")

    unit_side = []
    for l in [11, 5]:
        side = smooth(ref[:, l] - ref[:, l + 1])
        side[:, 2] = np.clip(side[:, 2], -0.36, 0.36)
        unit_side.append(unit(side))
    side = np.stack(unit_side, axis=1)
    if yaw is not None:
        yaw = np.asarray(yaw, float)
        if yaw.shape != (n,) or not np.isfinite(yaw).all():
            raise ValueError("Expected one heading in radians per sample")
        heading = np.column_stack((np.cos(yaw), np.zeros(n), -np.sin(yaw)))
        side = unit(0.3 * side + 0.7 * heading[:, None])
    spine = unit(smooth(ref[:, 5:7].mean(1) - ref[:, 11:13].mean(1)))
    directions = smooth(
        ref[:, [13, 14, 15, 16, 7, 8, 9, 10]] - ref[:, [11, 12, 13, 14, 5, 6, 7, 8]]
    )
    directions[:, :2, 2] += 0.11
    directions[:, 2:4, 2] -= 0.10
    directions[:, 6:, 2] += 0.10
    root = smooth(ref[:, 11:13].mean(1))
    if camera_relative:
        contact = np.zeros((n, 2), dtype=bool)
    elif contacts is None:
        feet = screen[:, 15:17]
        speed = np.linalg.norm(np.gradient(smooth(feet), t, axis=0), axis=2)
        contact = (speed < 0.58) & (feet[:, :, 1] < 0.16) & seen[:, 15:17]
    else:
        if np.shape(contacts) != (n, 2) or not np.isin(contacts, [0, 1]).all():
            raise ValueError("Expected left and right contact flags")
        contact = np.asarray(contacts, dtype=bool)
    tensor = lambda x: torch.as_tensor(x, dtype=torch.float64)
    variables = [
        tensor(v).clone().requires_grad_()
        for v in (root, side, spine, unit(directions))
    ]
    norm = lambda x: torch.nn.functional.normalize(x, dim=-1)
    target = tensor(ref[:, 5:])
    weight = tensor(np.clip(q[:, 5:, 2] / 0.62, 0, 1))[:, :, None]
    planted = tensor(contact)
    pair = planted[1:] * planted[:-1]
    holds = []
    for foot in range(2):
        changes = np.diff(np.r_[0, contact[:, foot], 0])
        holds.extend(
            (foot, a, b)
            for a, b in zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1))
            if b - a > 2
        )
    dt = tensor(np.diff(t) * 24)
    sign = tensor([1.0, -1.0])[None, :, None]
    reliability = tensor(np.clip((q[:, 5:, 2] - 0.35) / 0.45, 0, 1))[:, :, None]
    pair_weight = torch.minimum(reliability[1:], reliability[:-1])
    steps = torch.diff(target[:, :, :2], dim=0)
    sign_change = steps[:-1] * steps[1:] < 0
    turn = torch.zeros_like(target[:, :, :2])
    turn[1:-1] = sign_change * torch.minimum(pair_weight[1:], pair_weight[:-1])
    # A local reversal should remain an extremum relative to its neighbours.
    turns = []
    for k in range(1, min(4, n)):
        movement = target[k:, :, :2] - target[:-k, :, :2]
        valid = torch.minimum(reliability[k:], reliability[:-k])
        emphasis = torch.maximum(turn[:-k], turn[k:]) * valid
        # A planted shoe can have detector jitter without any actual reversal.
        emphasis[:, 10:12] *= (1 - torch.maximum(planted[k:], planted[:-k]))[:, :, None]
        turns.append((k, movement.sign(), movement.abs().clamp(max=0.026), emphasis))

    def project_up(x, y):
        return norm(y - (x * y).sum(-1, keepdim=True) * x)

    def forward():
        r, transverse, up, limb = variables
        transverse, up, limb = map(norm, (transverse, up, limb))
        pelvis = r[:, None] + 0.098 * sign * transverse[:, 0:1]
        # Same FK as the neutral template: pelvis, core and chest have separate axes.
        pelvis_up = project_up(transverse[:, 0], 0.35 * up + tensor([0.0, 0.65, 0.0]))
        chest_up = project_up(transverse[:, 1], up)
        neck = r + 0.115 * pelvis_up + 0.175 * up + 0.2 * chest_up
        shoulder = neck[:, None] + 0.167 * sign * transverse[:, 1:2]
        elbow = shoulder + 0.287 * limb[:, 4:6]
        wrist = elbow + 0.247 * limb[:, 6:]
        knee = pelvis + 0.405 * limb[:, :2]
        ankle = knee + 0.400 * limb[:, 2:4]
        return (
            torch.cat([shoulder, elbow, wrist, pelvis, knee, ankle], 1),
            transverse,
            up,
            limb,
        )

    def diff(a):
        return torch.diff(a, dim=0) / dt.reshape((-1,) + (1,) * (a.ndim - 1))

    def sq(a):
        return a.square().sum()

    optimizer = torch.optim.LBFGS(
        variables, max_iter=410, line_search_fn="strong_wolfe"
    )

    def closure():
        optimizer.zero_grad()
        p, transverse, up, limb = forward()
        delta = (p - target) * weight
        # Robust reprojection. Keep valid velocity peaks, damp sudden reversals.
        e = delta[:, :, :2]
        loss = (
            (10 + 21 * reliability) * (0.12**2) * (torch.sqrt(1 + (e / 0.12) ** 2) - 1)
        ).sum()
        # Match signed displacements at source time. A low-confidence endpoint
        # disables this term so a gap cannot pull the next reliable frame.
        dv = diff((p - target)[:, :, :2]) * pair_weight
        loss += 15 * 0.05**2 * (torch.sqrt(1 + (dv / 0.05) ** 2) - 1).sum()
        # Avoid rounding off a change of direction across a short accent.
        # Preserve signed two-frame motion on either side of a reliable sample.
        span = (p - target)[2:, :, :2] - (p - target)[:-2, :, :2]
        span *= torch.minimum(pair_weight[1:], pair_weight[:-1])
        loss += 8 * 0.06**2 * (torch.sqrt(1 + (span / 0.06) ** 2) - 1).sum()
        for k, sense, margin, emphasis in turns:
            progress = (p[k:, :, :2] - p[:-k, :, :2]) * sense
            loss += 24 * sq(torch.relu(margin - progress) * emphasis)
        loss += (0.13 if depth is not None else 0.025) * sq(delta[:, :, 2])
        for seq, w in [(p, 0.59), (limb, 0.095), (up, 0.17), (transverse, 0.14)]:
            velocity = diff(seq)
            loss += w * sq(torch.diff(velocity, dim=0)) + 0.085 * w * sq(velocity)
        loss += 1.8 * sq(
            torch.relu(torch.linalg.vector_norm(diff(limb), dim=-1) - 0.51)
        )
        ankle = p[:, 10:12]
        loss += 510 * sq(diff(ankle) * pair[:, :, None])
        for foot, a, b in holds:
            support = ankle[a:b, foot]
            loss += 100 * sq(support - support.mean(0))
        loss += 96 * sq((ankle[:, :, 1] - 0.080) * planted)
        if not camera_relative:
            loss += 100 * sq(torch.relu(0.080 - ankle[:, :, 1]))
        if yaw is not None:
            loss += 0.14 * sq(transverse - tensor(heading[:, None]))
        loss += 5 * sq(
            torch.relu(0.115 - torch.linalg.vector_norm(p[:, 8] - p[:, 9], dim=1))
        )
        loss += 4 * sq(
            torch.relu(
                0.12 - torch.linalg.vector_norm(ankle[:, 0] - ankle[:, 1], dim=1)
            )
        )
        loss += 0.38 * sq((transverse * up[:, None]).sum(2))
        loss += 0.055 * sq(transverse[:, 0] - transverse[:, 1])
        front = norm(torch.linalg.cross(transverse[:, 0], up))
        # Protect proximal thigh clearance even when projected knee centres cross.
        mid = 0.5 * (p[:, 6] - p[:, 7] + p[:, 8] - p[:, 9])
        loss += 48 * sq(torch.relu(0.194 - torch.linalg.vector_norm(mid, dim=-1)))
        loss += 4 * sq(
            torch.relu(0.11 - ((p[:, 8] - p[:, 9]) * transverse[:, 0]).sum(-1))
        )
        bend = (limb[:, :2] - limb[:, 2:4]) * front[:, None]
        loss += 1.2 * sq(torch.relu(-bend.sum(-1)))
        loss += 0.5 * sq(torch.relu(-0.86 - (limb[:, :2] * limb[:, 2:4]).sum(-1)))
        loss += 0.15 * sq(variables[0][:, 2])
        loss.backward()
        return loss

    optimizer.step(closure)
    p, axes, up, limb = [x.detach().numpy() for x in forward()]
    if not np.isfinite(p).all() or any(
        np.min(np.linalg.norm(a, axis=-1)) < 0.99 for a in (axes, up, limb)
    ):
        raise ValueError("Nonfinite fit")
    err = np.linalg.norm(p[:, :, :2] - screen[:, 5:], axis=2) * scale
    err[~seen[:, 5:]] = np.nan
    return {
        "time": t,
        "points": p,
        "root": variables[0].detach().numpy(),
        "axes": axes,
        "spine": up,
        "directions": limb,
        "contact": contact,
        "camera_relative": np.array(camera_relative),
        "observed": seen,
        "origin": origin,
        "pixels_per_unit": np.array(scale),
        "floor_shift": shift,
        "error_px": err,
    }


def hand_directions(hands, wrists, result):
    """Match palm landmarks by wrist position, fading to forearm in occlusions."""
    n = len(wrists)
    if np.shape(hands) != (n, 2, 21, 3):
        raise ValueError("Expected left and right 21-point hands")
    h = np.array(hands, float, copy=True)
    h[~np.isfinite(h).all(-1)] = 0
    scale = float(result["pixels_per_unit"])
    dist = np.linalg.norm(wrists[:, :, :2] - h[:, :, 0, :2], axis=2)
    rev = np.linalg.norm(wrists[:, :, :2] - h[:, ::-1, 0, :2], axis=2)
    change = np.minimum(rev, 0.22 * scale).sum(1) < np.minimum(dist, 0.22 * scale).sum(
        1
    )
    h[change] = h[change, ::-1]
    base = h[:, :, 0]
    palm = np.median(h[:, :, [5, 9, 13, 17]], axis=2)
    error = np.linalg.norm(base[:, :, :2] - wrists[:, :, :2], axis=2)
    length = np.linalg.norm(palm[:, :, :2] - base[:, :, :2], axis=2)
    weight = np.clip((np.minimum(base[:, :, 2], palm[:, :, 2]) - 0.42) / 0.38, 0, 1)
    weight *= np.clip(1 - error / (0.115 * scale), 0, 1)
    weight *= (
        (length > 0.022 * scale)
        & (length < 0.135 * scale)
        & (wrists[:, :, 2] > 0.3)
        & np.isfinite(error)
    )
    weight = np.nan_to_num(weight)
    fore = result["directions"][:, 6:8]
    xy = (palm[:, :, :2] - base[:, :, :2]) * [1, -1] / (0.072 * scale)
    desired = unit(np.dstack([xy, fore[:, :, 2]]))
    # Limit wrist deflection to avoid flipping the hand on noisy measurements.
    correction = gaussian_filter1d((desired - fore) * weight[:, :, None], 0.8, axis=0)
    correction /= np.maximum(
        1, np.linalg.norm(correction, axis=2, keepdims=True) / 0.72
    )
    axis = unit(fore + correction)
    # Symmetric filtering of fast hand changes, preserving wrist joint positions.
    blend = np.clip(
        (np.linalg.norm(np.gradient(axis, axis=0), axis=2) - 0.28) * 2, 0, 0.85
    )
    blend *= gaussian_filter1d(weight, 0.8, axis=0) > 0.05
    return unit(
        axis + blend[:, :, None] * (gaussian_filter1d(axis, 0.93, axis=0) - axis)
    ), weight


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--refine",
        action="store_true",
        help="Refine visible reversals and planted feet in a grounded shot",
    )
    parser.add_argument(
        "--grounded",
        action="store_true",
        help="Compensate vertical framing in a verified grounded shot",
    )
    parser.add_argument(
        "--camera-relative",
        action="store_true",
        help="Disable floor and contact priors for moving crops",
    )
    args = parser.parse_args()
    if args.refine and not args.grounded:
        parser.error("--refine requires --grounded (no airborne frames)")
    torch.set_num_threads(1)
    with np.load(args.input, allow_pickle=False) as src:
        q = src["points"]
        yaw = src.get("yaw")
        if yaw is not None:
            q, swaps = align_sides(q, np.cos(yaw))
        result = solve(
            q,
            src["time"],
            src.get("depth"),
            src.get("contact"),
            yaw,
            args.grounded,
            camera_relative=args.camera_relative,
        )
        if "hands" in src:
            result["hand_axis"], result["hand_weight"] = hand_directions(
                src["hands"], q[:, 9:11], result
            )
        if args.refine:
            from refine_track import refine_grounded

            result = refine_grounded(result, q)
        if yaw is not None:
            result["swaps"] = swaps
        if args.refine and "wholebody" in src:
            from articulation import detail_angles

            if "foot_yaw" in src:
                result["foot_yaw"] = src["foot_yaw"]
            result.update(
                detail_angles(
                    result, src["wholebody"], q[:, :, :2], result["pixels_per_unit"]
                )
            )
        for name in ("head_pitch", "head_roll", "foot_yaw", "head_turn", "foot_pitch"):
            if name in src:
                result[name] = src[name]
    with args.output.open("xb") as out:
        np.savez_compressed(out, **result)
