"""Local rhythm analysis and two-beat phrase planning, independent of Blender."""

import argparse
import hashlib
import json
import math
import re
import subprocess
from pathlib import Path

import numpy as np
from scipy.signal import butter, find_peaks, sosfilt


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_json(path, data):
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    with path.open("x", encoding="utf-8") as f:
        f.write(text + "\n")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def decode(path):
    if not path.is_file():
        raise ValueError("local audio file required")
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(path.resolve()),
        "-map",
        "0:a:0",
        "-t",
        "181",
        "-ac",
        "1",
        "-ar",
        "48000",
        "-f",
        "s16le",
        "pipe:1",
    ]
    run = subprocess.run(cmd, capture_output=True, timeout=90, check=False)
    if run.returncode or not run.stdout:
        raise ValueError("missing or undecodable audio track")
    signal = np.frombuffer(run.stdout, "<i2").astype(float) / 32768
    if len(signal) > 180 * 48000:
        raise ValueError("select an audio excerpt of at most 180 s")
    return signal


def analyze(signal, bpm=None, offset=0.0):
    duration = len(signal) / 48000
    if duration < 1 or np.max(np.abs(signal)) < 1e-4:
        raise ValueError("silent or too short")
    filtered = sosfilt(
        butter(4, [42, 96], fs=48000, btype="bandpass", output="sos"), signal
    )
    rms = np.sqrt(
        np.mean(filtered[: len(filtered) // 480 * 480].reshape(-1, 480) ** 2, axis=1)
    )
    if bpm is not None:
        if not 40 <= bpm <= 200 or not 0 <= offset < duration:
            raise ValueError("invalid tempo or first beat")
        times = np.arange(offset, duration - 1e-6, 60 / bpm)
    else:
        if offset:
            raise ValueError("offset requires an explicit tempo")
        peaks, _ = find_peaks(
            rms, distance=29, prominence=0.09 * rms.max(), height=0.18 * rms.max()
        )
        if len(peaks) < 5 or rms.max() < 1e-4:
            raise ValueError("no reliable pulse, provide a beat map")
        dt = np.diff(peaks)
        step = np.median(dt)
        if not 30 <= step <= 150 or np.max(abs(dt - step)) > max(4, 0.09 * step):
            raise ValueError("uneven pulse, split the excerpt or provide a beat map")
        # Preserve measured timing instead of quantizing a tempo change away.
        times = np.maximum(0, (peaks - 4) / 100)
    if len(times) < 2:
        raise ValueError("fewer than two beats")
    strength = np.array(
        [rms[max(0, round(t * 100) - 2) : round(t * 100) + 12].max() for t in times]
    )
    # One 10 ms bin matters at fast tempos. Estimate the pulse over
    # multiple beats while keeping the measured beat positions intact.
    lag = min(12, len(times) // 2)
    period = np.median(times[lag:] - times[:-lag]) / lag
    return {
        "seconds": duration,
        "times": times.tolist(),
        "bpm": round(float(60 / period), 3),
        "strength": (strength / max(strength.max(), 1e-8)).tolist(),
        "method": "manual-tempo" if bpm is not None else "bass-envelope",
    }


def valid_hash(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{64}", value))


def canon_frames(anchors, end):
    """Map rehearsal frames to source frames. Keep unit speed at each cue."""
    if (
        not isinstance(anchors, list)
        or len(anchors) < 2
        or any(
            not isinstance(pair, list)
            or len(pair) != 2
            or any(type(x) is not int for x in pair)
            for pair in anchors
        )
        or anchors[0] != [0, 0]
        or anchors[-1] != [end, end]
    ):
        raise ValueError("expected integer [source, rehearsal] cues with fixed ends")
    frames = [0.0]
    for (a, u), (b, v) in zip(anchors, anchors[1:]):
        if v <= u or not 0.5 <= (b - a) / (v - u) <= 1.5:
            raise ValueError("cues must advance within 0.5 to 1.5 average speed")
        for f in range(u + 1, v + 1):
            t = (f - u) / (v - u)
            ease = t * t * (3 - 2 * t)
            frames.append(a + f - u + (b - a - v + u) * ease)
    return frames


def protected_relay(source, target, *, frames, hold, before, after, rejoin):
    """Shift one gesture at unit speed while preserving entry and exit frames."""
    if (any(type(v) is not int for v in
            (source, target, frames, hold, before, after, rejoin))
            or min(before, after) < 1
            or not 0 <= hold < min(source, target) - before
            or not max(source, target) + after < rejoin < frames):
        raise ValueError("protected gesture overlaps locked frames")
    knots = [[0, 0]]
    if hold:
        knots.append([hold, hold])
    knots.extend([[source - before, target - before], [source, target],
                  [source + after, target + after], [rejoin, rejoin]])
    samples = canon_frames(knots, rejoin) + list(range(rejoin + 1, frames))
    speed = np.diff(samples)
    if speed.min() < .5 - 1e-9 or speed.max() > 1.5 + 1e-9:
        raise ValueError("per-frame relay speed outside 0.5 to 1.5")
    return samples


def schedule_relay(sources, groups, available, *, max_gap):
    """Find equally spaced group cues among individually feasible frames.

    Prefer the widest allowed spacing, then least squared retiming and
    finally earliest start. Return targets in the original dancer order.
    """
    if (type(max_gap) is not int or max_gap < 1 or len(sources) < 2
            or not len(sources) == len(groups) == len(available)
            or any(type(x) is not int or x < 0 for x in (*sources, *groups))):
        raise ValueError("expected matching dancer cues and a positive gap")
    count = len(set(groups))
    if count < 2 or set(groups) != set(range(count)):
        raise ValueError("expected contiguous groups starting at zero")
    slots = [None] * count
    for group, frames in zip(groups, available):
        candidates = list(frames)
        if not candidates or any(type(f) is not int or f < 0 for f in candidates):
            raise ValueError("expected nonempty sets of valid frame numbers")
        if slots[group] is None:
            slots[group] = set(candidates)
        else:
            slots[group].intersection_update(candidates)
    if not all(slots):
        raise ValueError("no common cue within a group")
    gaps = {(b - a) // (count - 1) for a in slots[0] for b in slots[-1]
            if 0 < b - a <= max_gap * (count - 1) and (b - a) % (count - 1) == 0}
    for gap in sorted(gaps, reverse=True):
        starts = {a for a in slots[0] if all(
            a + i * gap in frames for i, frames in enumerate(slots))}
        if starts:
            offsets = [g * gap - s for g, s in zip(groups, sources)]
            start = min(starts, key=lambda a: (sum((a + d)**2 for d in offsets), a))
            return [start + g * gap for g in groups]
    raise ValueError("no equally spaced relay within the requested gap")


def turn_relay(world, *, angle, start, stop, target, radius=2):
    """Retime neck and head world rotations together, in that order.

    Frames are zero based and inclusive. Forward is -Y. Supply rest-corrected
    rotations and convert the result back against the unchanged chest.
    """
    from scipy.spatial.transform import Rotation, Slerp

    r = np.asarray(world, dtype=float)
    if (r.ndim != 4 or r.shape[1:] != (2, 3, 3)
            or not np.isfinite(r).all()
            or not np.allclose(r.swapaxes(-1, -2) @ r, np.eye(3), atol=1e-5)
            or not np.allclose(np.linalg.det(r), 1)):
        raise ValueError("expected neck and head world rotations")
    if (any(type(i) is not int for i in (start, stop, target, radius))
            or not 0 <= start < target < stop < len(r)
            or not isinstance(angle, (int, float)) or not -180 <= angle <= 180):
        raise ValueError("invalid turn window or angle")

    def crossing(track):
        x, y = track[start:stop + 1, 1, :2, 1].T
        offset = (np.degrees(np.arctan2(-x, y)) - angle + 180) % 360 - 180
        if np.min(np.hypot(x, y)) < .1 or np.any(abs(np.diff(offset)) >= 180):
            raise ValueError("ambiguous head direction")
        hits = np.flatnonzero((offset[:-1] < 0) & (offset[1:] >= 0))
        if len(hits) != 1:
            raise ValueError("expected one positive turn crossing")
        return start + int(hits[0]) + 1

    source = crossing(r)
    samples = np.array(protected_relay(
        source, target, frames=len(r), hold=start, before=radius,
        after=radius, rejoin=stop))
    result = r.copy()
    time = np.arange(len(r))
    changed = samples != time
    if changed.any():
        for joint in (0, 1):
            sample = Slerp(time, Rotation.from_matrix(r[:, joint]))
            result[changed, joint] = sample(samples[changed]).as_matrix()
        # Keep exact cue values, including angles at the crossing threshold.
        exact = samples == np.floor(samples)
        result[exact] = r[samples[exact].astype(int)]
    if crossing(result) != target:
        raise ValueError("resampling changed the requested crossing")
    return result, source


def ease_transition(rotations, centers, *, radius, sigma, locked=()):
    """Smooth local quaternions near selected joins, protecting keyed poses.

    Frames are zero based. Returns continuous quaternion signs. Refit
    the root from the resulting feet, then recheck contacts and accents.
    """
    from scipy.ndimage import gaussian_filter1d

    q = np.array(rotations, dtype=float, copy=True)
    if (q.ndim != 3 or q.shape[-1] != 4 or not q.size
            or not np.isfinite(q).all() or not np.isfinite(sigma) or sigma <= 0
            or type(radius) is not int or radius < 2):
        raise ValueError("expected quaternion tracks, radius >= 2 and positive sigma")
    length = np.linalg.norm(q, axis=-1, keepdims=True)
    if np.any(abs(length - 1) > .001):
        raise ValueError("expected unit quaternions")
    q /= length
    flips = (q[:-1] * q[1:]).sum(axis=-1) < 0
    q[1:] *= np.cumprod(np.where(flips, -1, 1), axis=0)[..., None]
    frames = np.arange(len(q))

    def weight(indices):
        mask = np.zeros(len(q))
        for index in indices:
            if type(index) is not int or not 0 <= index < len(q):
                raise ValueError("invalid frame")
            distance = np.abs(frames - index)
            u = np.clip(2 - 2 * distance / radius, 0, 1)
            mask = np.maximum(mask, u * u * (3 - 2 * u))
        return mask

    locks = tuple(locked)
    w = weight(centers) * (1 - weight(locks))
    w[0] = w[-1] = 0
    cuts = sorted(set((0, *locks, len(q) - 1)))
    for start, end in zip(cuts, cuts[1:]):
        block = q[start:end + 1]
        smooth = gaussian_filter1d(block, sigma, axis=0, mode="nearest")
        smooth[(block * smooth).sum(axis=-1) < 0] *= -1
        block += w[start:end + 1, None, None] * (smooth - block)
    return q / np.linalg.norm(q, axis=-1, keepdims=True)


def choose_gesture_pair(candidates, *, first, min_gap):
    """Return indices of the cheapest opposite-arm pair on a shared clock.

    Each prefiltered row is (cost, target_slot, source_peak, lead_side).
    The caller protects occupied joints and checks the final baked motion.
    """
    if type(first) is not int or first < 0 or type(min_gap) is not int or min_gap < 1:
        raise ValueError("expected a nonnegative first slot and positive peak gap")
    starts, replies = [], []
    for i, (cost, slot, peak, side) in enumerate(candidates):
        if (not all(type(v) is int and v >= 0 for v in (slot, peak, side))
                or side > 1 or isinstance(cost, bool)
                or not isinstance(cost, (int, float)) or not math.isfinite(cost)):
            raise ValueError("invalid gesture candidate")
        if slot >= first:
            group = starts if slot == first else replies
            group.append((i, cost, peak, side))

    best = min(((a + b, i, j) for i, a, x, left in starts
                for j, b, y, right in replies
                if left != right and abs(x - y) >= min_gap), default=None)
    if best is None:
        raise ValueError("no compatible gesture pair")
    return best[1:]


def layer_gesture(base, gesture, joints, *, source, target, fade):
    """Overlay matching local rotation tracks without retiming the base.

    Align zero-based source and target frames. Return wxyz rotations and
    the target timeline's blend weights for related channels such as hands.
    Both inputs must use the same rest axes, joint order and frame rate.
    """
    from scipy.spatial.transform import Rotation

    out = np.array(base, dtype=float, copy=True)
    clip = np.asarray(gesture, dtype=float)
    if (out.ndim != 3 or clip.ndim != 3 or out.shape[1:] != clip.shape[1:]
            or out.shape[2] != 4 or not out.size or not clip.size):
        raise ValueError("expected matching frame x joint x 4 tracks")
    ids = list(joints)
    if (not ids or any(type(i) is not int or not 0 <= i < out.shape[1] for i in ids)
            or len(ids) != len(set(ids))):
        raise ValueError("expected distinct valid joints")
    if any(type(i) is not int for i in (source, target, fade)):
        raise ValueError("expected integer frames")
    start = target - source
    end = start + len(clip)
    if start < 0 or end > len(out) or fade < 2 or not fade <= source < len(clip) - fade:
        raise ValueError("gesture must fit with both fades outside its accent")
    for q in (out, clip):
        if not np.isfinite(q).all() or np.any(abs(np.linalg.norm(q, axis=-1) - 1) > .001):
            raise ValueError("expected unit quaternions")

    t = np.arange(len(clip))
    u = np.minimum(1., np.minimum(t, t[::-1]) / fade)
    weights = np.zeros(len(out))
    weights[start:end] = u * u * (3 - 2 * u)

    def rotation(q):
        return Rotation.from_quat(np.roll(q.reshape(-1, 4), -1, axis=1))

    a = rotation(out[start:end, ids])
    b = rotation(clip[:, ids])
    delta = (a.inv() * b).as_rotvec().reshape(len(clip), len(ids), 3)
    # Across 180 degrees the per-frame shortest arc swaps direction. Unwrap
    # each fade independently, choosing the short arc at its midpoint.
    for block in (delta[:fade], delta[::-1][:fade]):
        quat = Rotation.from_rotvec(block.reshape(-1, 3)).as_quat().reshape(fade, len(ids), 4)
        flips = (quat[1:] * quat[:-1]).sum(axis=-1) < 0
        quat[1:] *= np.cumprod(np.where(flips, -1, 1), axis=0)[..., None]
        quat[:, quat[fade // 2, :, 3] < 0] *= -1
        length = np.linalg.norm(quat[:, :, :3], axis=-1)
        if np.any((length < 1e-9) & (quat[:, :, 3] < 0)):
            raise ValueError("ambiguous full turn in fade")
        angle = 2 * np.arctan2(length, quat[:, :, 3])
        block[:] = quat[:, :, :3] * (angle / np.maximum(length, 1e-15))[..., None]
    mix = a * Rotation.from_rotvec((delta * weights[start:end, None, None]).reshape(-1, 3))
    result = np.roll(mix.as_quat(), 1, axis=1).reshape(len(clip), len(ids), 4)
    out[start + 1:end - 1, ids] = result[1:-1]
    # Ensure continuous signs for Blender's component-wise interpolation.
    track = out[:, ids]
    flips = (track[1:] * track[:-1]).sum(axis=-1) < 0
    out[1:, ids] *= np.cumprod(np.where(flips, -1, 1), axis=0)[..., None]
    return out, weights


def smooth_gesture(rotations, *, locked, guard=()):
    """Smooth selected local joints. Include two context frames on each end.

    Indices are relative to the input window. Keep its first and last
    three poses, plus locked accents. Guarded poses are soft constraints.
    Recheck mesh contacts after applying the result.
    """
    from scipy.sparse import diags
    from scipy.sparse.linalg import spsolve

    q = np.array(rotations, dtype=float, copy=True)
    if (q.ndim != 3 or q.shape[-1] != 4 or not q.size or len(q) < 7
            or not np.isfinite(q).all()
            or np.any(abs(np.linalg.norm(q, axis=-1) - 1) > .001)):
        raise ValueError("expected at least seven frames of unit quaternions")
    n = len(q)
    anchors, protected = list(locked), list(guard)
    if not anchors or any(type(i) is not int or not 0 <= i < n for i in anchors + protected):
        raise ValueError("specify valid accent and guard frames")
    flips = (q[1:] * q[:-1]).sum(-1) < 0
    q[1:] *= np.cumprod(np.where(flips, -1, 1), axis=0)[..., None]
    free = np.ones(n, dtype=bool)
    free[:3] = free[-3:] = free[anchors] = False
    if not free.any():
        return q
    weights = np.ones(n)
    weights[protected] = 250.
    first = diags([-1., 1.], [0, 1], shape=(n - 1, n))
    second = diags([1., -2., 1.], [0, 1, 2], shape=(n - 2, n))
    system = (diags(weights) + 6 * (first.T @ first) + 85 * (second.T @ second)).tocsr()
    x = q.reshape(n, -1)
    rhs = weights[free, None] * x[free] - system[free][:, ~free] @ x[~free]
    x[free] = spsolve(system[free][:, free], rhs)
    length = np.linalg.norm(q[free], axis=-1, keepdims=True)
    if np.any(length < 1e-8):
        raise ValueError("ambiguous rotation in smoothing window")
    q[free] /= length
    return q


def crossed_ankles(hips, ankles, *, min_widths, min_frames):
    """Find reversed ankle order in a continuous upright, Z-up clip.

    Supply matching frame x side x xyz tracks with stable side identities.
    Times are zero-based and inclusive. Check support and depth separately.
    """
    hips, ankles = np.asarray(hips, dtype=float), np.asarray(ankles, dtype=float)
    if (hips.ndim != 3 or hips.shape[1:] != (2, 3) or not len(hips)
            or hips.shape != ankles.shape or not np.isfinite(hips).all()
            or not np.isfinite(ankles).all()):
        raise ValueError("expected finite paired 3D hip and ankle tracks")
    if (type(min_frames) is not int or min_frames < 1
            or type(min_widths) not in (int, float) or not math.isfinite(min_widths)
            or min_widths <= 0):
        raise ValueError("expected positive width and frame thresholds")
    axis = hips[:, 0] - hips[:, 1]
    feet = ankles[:, 0, :2] - ankles[:, 1, :2]
    width2 = (axis[:, :2] ** 2).sum(1)
    usable = (width2 > 0) & (width2 >= .25 * (axis ** 2).sum(1))
    amount = np.divide(-(feet * axis[:, :2]).sum(1), width2,
                       out=np.zeros(len(hips)), where=usable)
    changes = np.flatnonzero(np.diff(np.r_[False, amount >= min_widths, False]))
    events = []
    for start, stop in changes.reshape(-1, 2):
        if stop - start >= min_frames:
            peak = start + np.argmax(amount[start:stop])
            events.append(dict(start=int(start), end=int(stop - 1),
                               peak=int(peak), widths=float(amount[peak])))
    return events


def arm_reach(joints, toward_camera):
    """Return signed wrist depth from shoulder and extension for one arm."""
    xyz = np.asarray(joints, dtype=float)
    direction = np.asarray(toward_camera, dtype=float)
    if (xyz.ndim != 3 or xyz.shape[1:] != (3, 3) or not len(xyz)
            or direction.shape not in ((3,), (len(xyz), 3))
            or not np.isfinite(xyz).all() or not np.isfinite(direction).all()):
        raise ValueError("expected shoulder, elbow, wrist and a view direction")
    lengths = np.linalg.norm(np.diff(xyz, axis=1), axis=-1)
    magnitude = np.linalg.norm(direction, axis=-1, keepdims=True)
    if np.any(magnitude <= 0) or np.any(lengths <= 0):
        raise ValueError("zero arm segment or view direction")
    delta = xyz[:, 2] - xyz[:, 0]
    return dict(depth=(delta * (direction / magnitude)).sum(-1),
                extension=np.linalg.norm(delta, axis=-1) / lengths.sum(-1))


def leg_axis_angles(rotations, names):
    """Measure adjacent world X axes in degrees on K14 deformation frames.

    Return frame-by-side arrays ordered 1, -1. Extra bones are allowed.
    Factor out rest orientation before calling. This is a diagnostic,
    not a joint limit or a measure of agreement with the source video.
    """
    r = np.asarray(rotations, dtype=float)
    if (r.ndim != 4 or r.shape[2:] != (3, 3) or not len(r)
            or not isinstance(names, (list, tuple)) or len(names) != r.shape[1]
            or not all(isinstance(n, str) for n in names)
            or len(set(names)) != len(names)):
        raise ValueError("expected named world rotations")
    bones = ["pelvis", "thigh1", "shin1", "boot1", "thigh-1", "shin-1", "boot-1"]
    legs = r[:, [names.index(b) for b in bones]]
    if (not np.isfinite(legs).all()
            or not np.allclose(legs.swapaxes(-1, -2) @ legs, np.eye(3), atol=1e-5)
            or np.any(np.linalg.det(legs) <= 0)):
        raise ValueError("expected proper leg rotations")
    axes = legs[..., 0]
    pairs = axes[:, [0, 0, 1, 4, 2, 5]] * axes[:, [1, 4, 2, 5, 3, 6]]
    angles = np.degrees(np.arccos(np.clip(pairs.sum(-1), -1, 1)))
    return dict(zip(("hip", "knee", "ankle"), np.split(angles, 3, axis=1)))


def mirror_step(rotations):
    """Swap sides in K14's 17-joint, X-lateral world deformation rotations.

    Rebuild local rotations and foot support afterwards. The input must already
    be in the rehearsal frame, with rest-bone orientations factored out.
    """
    r = np.asarray(rotations, dtype=float)
    if (r.ndim != 4 or r.shape[1:] != (17, 3, 3) or not len(r)
            or not np.isfinite(r).all()
            or not np.allclose(r.swapaxes(-1, -2) @ r, np.eye(3), atol=1e-5)
            or np.any(np.linalg.det(r) <= 0)):
        raise ValueError("expected proper world rotations for the K14 body")
    sides = [0, 1, 2, 3, 4, 8, 9, 10, 5, 6, 7, 14, 15, 16, 11, 12, 13]
    reflection = np.diag([-1., 1., 1.])
    return reflection @ r[:, sides] @ reflection


def step_canon(event, rounds, *, frames, source_frames, padding, transition):
    """Schedule intact, inclusive step windows. Each round is (first peak, gap, ranks).

    Ranks are per performer in a stable cast order. Equal ranks share the cue.
    A zero gap brings everyone back together. Leave transition frames unassigned.
    """
    if (not isinstance(event, dict) or not isinstance(rounds, (tuple, list))
            or not rounds or any(type(v) is not int for v in
                                 (frames, source_frames, padding, transition,
                                  event.get("start"), event.get("peak"), event.get("end")))):
        raise ValueError("expected integer step bounds and nonempty rounds")
    start, peak, end = event["start"] - padding, event["peak"], event["end"] + padding
    if (min(padding, transition) < 0 or frames < 1
            or not 0 <= start <= event["start"] <= peak <= event["end"] <= end < source_frames):
        raise ValueError("step window exceeds the source")
    cast = []
    for spec in rounds:
        if not isinstance(spec, (tuple, list)) or len(spec) != 3:
            raise ValueError("expected first peak, gap and ranks")
        first, gap, ranks = spec
        if (type(first) is not int or type(gap) is not int or gap < 0
                or not isinstance(ranks, (list, tuple)) or not ranks
                or any(type(r) is not int for r in ranks)
                or set(ranks) != set(range(len(set(ranks))))
                or (cast and len(cast) != len(ranks))):
            raise ValueError("expected consistent cast and contiguous ranks from zero")
        if not cast:
            cast = [[] for _ in ranks]
        for track, rank in zip(cast, ranks):
            cue = first + gap * rank
            lo, hi = cue + start - peak, cue + end - peak
            if lo < 0 or hi >= frames or (track and lo <= track[-1]["end"] + transition):
                raise ValueError("step exceeds rehearsal or leaves too little transition time")
            track.append(dict(start=lo, peak=cue, end=hi, source_start=start, source_end=end))
    return cast


def echo_phrase(peaks, *, frames, delay):
    """Join on the first and last accent, echo interior accents after delay frames.

    Peaks and returned source samples use zero-based frames. Keep unit speed
    throughout the constant-delay interval to preserve fast contact changes.
    """
    if (type(frames) is not int or frames < 5 or type(delay) is not int
            or delay <= 0 or not isinstance(peaks, list) or len(peaks) < 3
            or any(type(t) is not int or not 0 < t < frames - 1 for t in peaks)
            or any(b <= a for a, b in zip(peaks, peaks[1:]))):
        raise ValueError("expected increasing interior accents and a positive delay")
    target = [peaks[0], *(t + delay for t in peaks[1:-1]), peaks[-1]]
    if any(b >= c for b, c in zip(target[1:-1], peaks[2:])):
        raise ValueError("echo must finish before the next lead accent")
    anchors = [[0, 0], *map(list, zip(peaks, target)), [frames - 1, frames - 1]]
    samples = canon_frames(anchors, frames - 1)
    speed = np.diff(samples)
    if speed.min() < .5 - 1e-8 or speed.max() > 1.5 + 1e-8:
        raise ValueError("echo requires unsafe resampling speed")
    return {"accents": target, "samples": samples}


def duet_cues(peaks, leaders, *, frames, delay, guard):
    """Schedule two dancers. A None lead means unison, 0 or 1 cues the other dancer."""
    if (type(frames) is not int or frames < 5 or type(delay) is not int or delay < 1
            or type(guard) is not int or guard < 0
            or not isinstance(peaks, list) or len(peaks) < 3
            or not isinstance(leaders, list) or len(leaders) != len(peaks)
            or any(type(t) is not int or not guard < t < frames - 1 - guard for t in peaks)
            or any(b - a <= 2 * guard for a, b in zip(peaks, peaks[1:]))
            or leaders[0] is not None or leaders[-1] is not None
            or any(j is not None and (type(j) is not int or j not in (0, 1)) for j in leaders)):
        raise ValueError("expected separated accents, two dancer IDs and unison at both ends")
    result = []
    for dancer in (0, 1):
        targets = [t + (delay if lead == 1 - dancer else 0)
                   for t, lead in zip(peaks, leaders)]
        if any(a + 2 * guard >= b for a, b in zip(targets, peaks[1:])):
            raise ValueError("response overlaps the next accent")
        anchors = [[0, 0]]
        for t, u in zip(peaks, targets):
            anchors.append([t - guard, u - guard])
            if guard:
                anchors.append([t + guard, u + guard])
        anchors.append([frames - 1, frames - 1])
        samples = canon_frames(anchors, frames - 1)
        speed = np.diff(samples)
        if speed.min() < .5 - 1e-8 or speed.max() > 1.5 + 1e-8:
            raise ValueError("duet requires unsafe resampling speed")
        result.append({"accents": targets, "samples": samples})
    return result


def retime_beats(source, target, *, frames, output_frames):
    """Map output frames to source samples for the same sequence of beats."""
    from scipy.interpolate import PchipInterpolator

    if (type(frames) is not int or type(output_frames) is not int
            or min(frames, output_frames) < 3):
        raise ValueError("expected positive frame counts")
    a, b = np.asarray(source), np.asarray(target)
    if (a.ndim != 1 or len(a) < 2 or a.shape != b.shape
            or a.dtype.kind not in "iu" or b.dtype.kind not in "iu"):
        raise ValueError("expected paired integer beat frames")
    a, b = a.astype(float), b.astype(float)
    if a[0] == b[0] == 0:
        a, b = a[1:], b[1:]
    if a[-1] == frames - 1 and b[-1] == output_frames - 1:
        a, b = a[:-1], b[:-1]
    x = np.r_[0, b, output_frames - 1]
    y = np.r_[0, a, frames - 1]
    if min(np.diff(x).min(), np.diff(y).min()) <= 0:
        raise ValueError("beat frames must advance and respect fixed ends")
    samples = PchipInterpolator(x, y)(np.arange(output_frames))
    samples[x.astype(int)] = y
    speed = np.diff(samples)
    if speed.min() < .5 - 1e-8 or speed.max() > 1.5 + 1e-8:
        raise ValueError("beat map requires unsafe resampling speed")
    return samples


def fit_accent(heights, target, *, prominence, radius=2):
    """Align a prominent joint extremum to a zero-based beat in a fixed phrase."""
    z = np.asarray(heights, dtype=float)
    if (z.ndim != 2 or not z.shape[1] or not np.isfinite(z).all()
            or type(radius) is not int or radius < 1 or type(target) is not int
            or not radius < target < len(z) - 1 - radius
            or not math.isfinite(prominence) or prominence <= 0):
        raise ValueError("expected joint heights and an interior beat")
    end = len(z) - 1
    best = None
    for joint, values in enumerate(z.T):
        for sign in (1, -1):
            peaks, info = find_peaks(sign * values, prominence=prominence)
            for k, gain in zip(peaks.tolist(), info["prominences"].tolist()):
                if not radius < k < end - radius:
                    continue
                anchors = [[0, 0], [k - radius, target - radius], [k, target],
                           [k + radius, target + radius], [end, end]]
                try:
                    samples = canon_frames(anchors, end)
                except ValueError:
                    continue
                score = gain / (1 + 4 * abs(k - target) / end)
                if best is None or score > best[0]:
                    best = score, dict(source=k, target=target, joint=joint,
                                       sign=sign, prominence=gain, samples=samples)
    if best is None:
        raise ValueError("no reachable accent in phrase")
    return best[1]


def reach_cues(tracks, height, first, gap, release):
    """Time a single down-and-up gesture per dancer using floor-relative heights."""
    return _sustained_cues(tracks, height, first, gap, release, "z")


def _sustained_cues(tracks, height, first, gap, release, field):
    if not isinstance(tracks, dict) or not tracks:
        raise ValueError("expected dancer tracks")
    if (
        type(height) not in (int, float)
        or not math.isfinite(height)
        or height <= 0
        or any(type(v) is not int for v in (first, gap, release))
        or gap < 0
        or not 0 < first < release
    ):
        raise ValueError("invalid reach timing or height")
    result = {}
    length = None
    for name, row in tracks.items():
        group, z = row["group"], row[field]
        if type(group) is not int or group < 0:
            raise ValueError(f"{name}: expected nonnegative group number")
        if (
            not isinstance(z, list)
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in z)
            or length not in (None, len(z))
        ):
            raise ValueError(f"{name}: expected equal-length finite height lists")
        length = len(z)
        values = np.asarray(z)
        low = np.flatnonzero(values >= height if field == "extension" else values <= height)
        if (
            len(low) < 3
            or low[0] == 0
            or low[-1] == length - 1
            or len(low) != low[-1] - low[0] + 1
        ):
            raise ValueError(f"{name}: expected one complete sustained reach")
        end = length - 1
        cues = [
            [0, 0],
            [int(low[0]), first + gap * group],
            [int(low[-1]) + 1, release],
            [end, end],
        ]
        try:
            canon_frames(cues, end)
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
        result[name] = cues
    if min(row["group"] for row in tracks.values()) != 0:
        raise ValueError("missing first group")
    return result


def arm_relay(tracks, threshold, first, gap, release):
    """Retime one arm. Shoulder in rig space, elbow and wrist in parent space."""
    return _limb_relay(tracks, threshold, first, gap, release, "arm")


def floor_relay(tracks, threshold, first, gap, release, *, tolerance):
    """Stagger one free leg. Wrist and knee heights only screen for likely support."""
    if not isinstance(tracks, dict) or not tracks:
        raise ValueError("expected floor tracks")
    for value in (threshold, tolerance):
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError("expected positive threshold and tolerance")
    selected, sides = {}, {}
    for name, row in tracks.items():
        if not isinstance(row, dict) or not {"group", "lift", "wrist", "knee", "legs"} <= row.keys():
            raise ValueError(f"{name}: missing floor data")
        lift, wrist, knee = (np.asarray(row[key], dtype=float) for key in ("lift", "wrist", "knee"))
        if (lift.ndim != 2 or lift.shape[1] != 2 or len(lift) < 5
                or any(x.shape != lift.shape or not np.isfinite(x).all()
                       for x in (lift, wrist, knee))):
            raise ValueError(f"{name}: expected paired finite heights")
        raised = np.flatnonzero((lift >= threshold).any(axis=0))
        if len(raised) != 1:
            raise ValueError(f"{name}: expected one raised leg")
        side = sides[name] = int(raised[0])
        if np.max(np.abs(wrist - knee[:, [1 - side]])) > tolerance:
            raise ValueError(f"{name}: check hand and knee support")
        legs = np.asarray(row["legs"], dtype=float)
        if legs.shape != (len(lift), 2, 3, 4):
            raise ValueError(f"{name}: expected two leg chains")
        selected[name] = dict(group=row["group"], extension=lift[:, side].tolist(),
                              leg=legs[:, side])
    result = _limb_relay(selected, threshold, first, gap, release, "leg")
    for name, row in result.items():
        row["side"] = sides[name]
    return result


def lock_floor_support(knee, arms):
    """Fit one planted interval in fixed-scale stage space (Z up, XYZ points).

    arms has shape (frames, 2, 3, 3), ordered shoulder, elbow, wrist.
    Returns root translation deltas and absolute arm targets after translation.
    """
    from scipy.optimize import minimize

    knee, arms = np.asarray(knee, dtype=float), np.asarray(arms, dtype=float)
    if (knee.ndim != 2 or knee.shape[1] != 3 or len(knee) < 3
            or arms.shape != (len(knee), 2, 3, 3)
            or not np.isfinite(knee).all() or not np.isfinite(arms).all()):
        raise ValueError("expected finite knee and paired arm tracks")
    delta = np.median(knee, axis=0) - knee
    targets = arms + delta[:, None, None, :]
    for chain in targets.transpose(1, 0, 2, 3):
        shoulder, elbow, wrist = chain.transpose(1, 0, 2)
        lengths = np.linalg.norm(np.diff(chain, axis=1), axis=-1)
        a, b = np.median(lengths, axis=0)
        scale = a + b
        if min(a, b) <= 0 or np.max(np.ptp(lengths, axis=0)) > scale * 1e-4:
            raise ValueError("expected rigid arm lengths")
        # Seek a stationary wrist on the observed support plane. Keep a
        # small bend reserve to avoid a singular elbow at full extension.
        anchor = np.median(wrist, axis=0)
        offset = (shoulder - anchor) / scale

        def reach(xy):
            d = np.linalg.norm(offset - np.r_[xy, 0.], axis=1)
            return np.r_[.999 - d, d - abs(a - b) / scale - .001]

        fit = minimize(lambda xy: xy @ xy, np.zeros(2), method="SLSQP",
                       constraints={"type": "ineq", "fun": reach}, tol=1e-10)
        if not fit.success or np.min(reach(fit.x)) < -1e-7:
            raise ValueError("no reachable stationary wrist")
        anchor[:2] += fit.x * scale
        distance = np.linalg.norm(anchor - shoulder, axis=1, keepdims=True)
        axis = (anchor - shoulder) / distance
        upper = elbow - shoulder
        bend = upper - (upper * axis).sum(axis=1, keepdims=True) * axis
        radius = np.linalg.norm(bend, axis=1, keepdims=True)
        if np.min(radius) < scale * 1e-6:
            raise ValueError("ambiguous elbow direction")
        along = (a*a - b*b + distance**2) / (2 * distance)
        elbow[:] = shoulder + along * axis + np.sqrt(a*a - along**2) * bend / radius
        wrist[:] = anchor
    return delta, targets


def assign_roles(costs, *, locks=None):
    """Match dancers to distinct next phrases. Positive infinity forbids a join.

    Rows are dancers and columns are candidate roles. Locks use zero-based
    row and column indices. Inter-dancer collisions still need a scene check.
    """
    from scipy.optimize import linear_sum_assignment

    matrix = np.array(costs, dtype=float, copy=True)
    if (matrix.ndim != 2 or not len(matrix) or matrix.shape[1] < len(matrix)
            or np.isnan(matrix).any() or (matrix < 0).any()):
        raise ValueError("expected nonnegative costs and enough candidate roles")
    if locks is not None:
        if not isinstance(locks, dict):
            raise ValueError("expected a dancer-to-role mapping")
        for dancer, role in locks.items():
            if (type(dancer) is not int or type(role) is not int
                    or not 0 <= dancer < len(matrix) or not 0 <= role < matrix.shape[1]):
                raise ValueError("invalid role lock")
            keep = matrix[dancer, role]
            matrix[dancer] = np.inf
            matrix[dancer, role] = keep
    try:
        _, roles = linear_sum_assignment(matrix)
    except ValueError as error:
        raise ValueError("no compatible role assignment") from error
    return roles.tolist()


def plan_transitions(phrases, joins, *, locks=None):
    """Pick a minimum-cost sequence of whole-cast takes across timed slots.

    Each slot has a vector of take costs. Each boundary has a matrix from
    previous to next takes. Use +inf for rejected takes or joins, including
    failed mesh checks. Slot and take indices start at zero.
    """
    slots = [np.array(row, dtype=float, copy=True) for row in phrases]
    edges = [np.asarray(row, dtype=float) for row in joins]
    if not slots or len(edges) != len(slots) - 1:
        raise ValueError("expected one join matrix per boundary")
    for i, row in enumerate(slots):
        if row.ndim != 1 or not row.size or not (row >= 0).all():
            raise ValueError("expected nonnegative take costs")
        if i:
            matrix = edges[i - 1]
            if matrix.shape != (slots[i - 1].size, row.size) or not (matrix >= 0).all():
                raise ValueError("invalid transition costs")
    if locks is None:
        locks = {}
    if not isinstance(locks, dict):
        raise ValueError("expected slot-to-take locks")
    for slot, take in locks.items():
        if (type(slot) is not int or type(take) is not int
                or not 0 <= slot < len(slots) or not 0 <= take < slots[slot].size):
            raise ValueError("invalid take lock")
        row = slots[slot]
        row[np.arange(row.size) != take] = np.inf
    cost = slots[0]
    parents = []
    for matrix, row in zip(edges, slots[1:]):
        paths = cost[:, None] + matrix
        parents.append(paths.argmin(axis=0))
        cost = paths.min(axis=0) + row
    if not np.isfinite(cost).any():
        raise ValueError("no compatible sequence")
    path = [int(cost.argmin())]
    for parent in reversed(parents):
        path.append(int(parent[path[-1]]))
    return path[::-1]


def rehearsal_exclusions(path, starts, issues, *, frames, before, after):
    """Attribute failed frames to takes or directed transitions in one rehearsal.

    The join at b covers [b-before, b+after). Only pass problems that
    warrant reselection, excluding intentional slides and aerial steps.
    """
    from bisect import bisect_right

    if (not len(path) or len(path) != len(starts)
            or any(type(i) is not int or i < 0 for i in (*path, *starts, frames, before, after))
            or starts[0] != 0 or starts[-1] >= frames
            or any(b <= a for a, b in zip(starts, starts[1:]))):
        raise ValueError("invalid rehearsal schedule")
    boundaries = starts[1:]
    if len(boundaries) and (boundaries[0] < before or boundaries[-1] + after > frames
                            or any(b - a < before + after
                                   for a, b in zip(boundaries, boundaries[1:]))):
        raise ValueError("transition windows overlap or exceed rehearsal")
    takes, joins = set(), set()
    for t in issues:
        if type(t) is not int or not 0 <= t < frames:
            raise ValueError("invalid rehearsal issue frame")
        i = bisect_right(starts, t) - 1
        if i and t < starts[i] + after:
            joins.add((path[i - 1], path[i]))
        elif i + 1 < len(path) and t >= starts[i + 1] - before:
            joins.add((path[i], path[i + 1]))
        else:
            takes.add(path[i])
    return takes, joins


def phrase_beats(strength):
    """Cover the beat grid with 4–6 beat phrases, returning (start, accent, size).

    Use strengths scaled to roughly one at the 95th percentile. Indices
    refer to the input beats so the caller can retain a variable tempo.
    """
    power = np.asarray(strength, dtype=float)
    if (power.ndim != 1 or not power.size or not np.isfinite(power).all()
            or np.any(power < 0) or not power.any()):
        raise ValueError("expected nonnegative beat strengths with at least one accent")
    best = {0: (0., None)}
    for end in range(4, len(power) + 1):
        choices = []
        for size in (4, 5, 6):
            start = end - size
            if start not in best:
                continue
            accent = start + 1 + int(power[start + 1:end - 1].argmax())
            gain = power[accent] + .54 * power[start] - .12 * abs(size - 5)
            # A per-phrase cost discourages splitting into the shortest blocks.
            choices.append((best[start][0] + gain - 1.26, (start, accent, size)))
        if choices:
            best[end] = max(choices)
    end = len(power)
    if end not in best:
        raise ValueError("beat grid cannot be covered with 4–6 beat phrases")
    phrases = []
    while end:
        phrases.append(best[end][1])
        end = phrases[-1][0]
    return phrases[::-1]


def arrange_spaced_windows(costs, joins, windows, *, width=32, spacing=3):
    """Beam search for long rehearsals. Block sources used in the last spacing slots.

    Positive infinity excludes a slot/take or a directed join. A bounded
    search can miss a feasible sequence. Retain the original costs for retries.
    """
    costs = np.asarray(costs, dtype=float)
    joins = np.asarray(joins, dtype=float)
    if (costs.ndim != 2 or not costs.size or not (costs >= 0).all()
            or joins.shape != (costs.shape[1],) * 2 or not (joins >= 0).all()
            or len(windows) != costs.shape[1]
            or any(type(w) is not int or w < 0 for w in windows)
            or type(width) is not int or width < 1
            or type(spacing) is not int or spacing < 1):
        raise ValueError("invalid costs, windows, width or spacing")
    beam = [(0., ())]
    for slot, row in enumerate(costs):
        pool = []
        for total, path in beam:
            scores = row + joins[path[-1]] if path else row
            blocked = {windows[j] for j in path[-spacing:]}
            recent = {windows[j] for j in path[-2 * spacing:]}
            for i in np.flatnonzero(np.isfinite(scores)).tolist():
                if windows[i] in blocked:
                    continue
                score = scores[i] + 1.2 * path.count(i) + (.43 if windows[i] in recent else 0.)
                pool.append((total + float(score), path + (i,)))
        if not pool:
            raise ValueError(f"no path found at slot {slot} with beam width {width}")
        beam = sorted(pool)[:width]
    return list(beam[0][1])


def arrange_distinct_windows(costs, joins, windows):
    """Select takes without reusing a source interval in a short rehearsal.

    Rows index slots. Columns share one cast library. Different casts of
    the same recorded phrase share a window id. Each edge costs joins[i,j].
    Track used windows as well as the last take so a locally favorable
    choice cannot consume the only viable ending.
    """
    costs = np.asarray(costs, dtype=float)
    joins = np.asarray(joins, dtype=float)
    if (costs.ndim != 2 or not costs.size or not (costs >= 0).all()
            or joins.shape != (costs.shape[1],) * 2 or not (joins >= 0).all()
            or len(windows) != costs.shape[1]
            or any(type(w) is not int or w < 0 for w in windows)):
        raise ValueError("invalid cast costs or source windows")
    groups = {}
    for i, w in enumerate(windows):
        groups.setdefault(w, []).append(i)
    if len(groups) < len(costs):
        raise ValueError("not enough distinct windows")
    columns = [np.array(g) for g in groups.values()]
    # Sparse subsets keep memory proportional to the reachable states.
    # Each subset stores just the best prefix for each possible last take.
    states = {0: (np.array([0.]), [()])}
    for slot, row in enumerate(costs):
        next_states = {}
        for mask, (prev, paths) in states.items():
            if slot:
                candidates = prev[:, None] + joins
                parents = candidates.argmin(axis=0)
                totals = candidates.min(axis=0) + row
            else:
                parents = np.zeros(len(row), dtype=int)
                totals = row
            for index, group in enumerate(columns):
                bit = 1 << index
                if mask & bit:
                    continue
                viable = group[np.isfinite(totals[group])]
                if not len(viable):
                    continue
                key = mask | bit
                if key not in next_states:
                    next_states[key] = (np.full_like(row, np.inf), [None] * len(row))
                values, prefixes = next_states[key]
                # The final take determines which bit was just added.
                values[viable] = totals[viable]
                for i in viable:
                    prefixes[i] = paths[parents[i]] + (int(i),)
        if not next_states:
            raise ValueError("no compatible sequence of distinct windows")
        states = next_states
    return list(min((v, p) for values, paths in states.values()
                    for v, p in zip(values, paths) if p is not None)[1])


def arrange_gesture_windows(costs, windows, *, rejected=()):
    """Select (take, alignment) per separated gesture slot on a fixed base.

    Costs index slot, take (including mirror), then alignment. Each overlay
    returns to the base before the next one. Group all takes of the same
    source interval under one window. Reject a failed (slot, take) locally.
    """
    trials = np.asarray(costs, dtype=float)
    if trials.ndim != 3 or not trials.size or not (trials >= 0).all():
        raise ValueError("expected nonnegative slot x take x alignment costs")
    best = trials.min(axis=2)
    slots, takes = best.shape
    for slot, take in rejected:
        if (type(slot) is not int or type(take) is not int
                or not 0 <= slot < slots or not 0 <= take < takes):
            raise ValueError("invalid rejected gesture")
        best[slot, take] = np.inf
    path = arrange_distinct_windows(best, np.zeros((takes, takes)), windows)
    return [(take, int(trials[i, take].argmin())) for i, take in enumerate(path)]


def stabilize_steps(shoes, *, clearance, smoothing=1.0, root_xy=None, drift=0.01):
    """Return XY root offsets for grounded steps, preserving the first frame.

    The input is (frames, 2, vertices, XYZ) with persistent vertex IDs
    and ground at Z=0. Only use on steps without deliberate sliding.
    With root_xy, pin both ends, smooth the resulting root path and
    penalize offsets by drift. Otherwise smooth correction velocity.
    """
    from scipy.linalg import solve_banded

    v = np.asarray(shoes, dtype=float)
    if (v.ndim != 4 or v.shape[1] != 2 or v.shape[3] != 3
            or len(v) < 3 or not v.shape[2] or not np.isfinite(v).all()
            or not math.isfinite(clearance) or clearance <= 0
            or not math.isfinite(smoothing) or smoothing < 0):
        raise ValueError("expected paired shoes, positive clearance and nonnegative smoothing")
    z = v[..., 2]
    if z.min() < -clearance * .05:
        raise ValueError("shoe penetrates stage")
    high = np.maximum(z[1:], z[:-1])
    weight = np.clip(1 - high / clearance, 0, 1) ** 2
    total = weight.sum(axis=(1, 2))
    if np.any(total <= 0):
        raise ValueError("no common near-ground vertex across a step")
    motion = np.diff(v[..., :2], axis=0)
    speed = -np.einsum("tfv,tfvc->tc", weight, motion) / total[:, None]
    if root_xy is not None:
        from scipy.sparse import diags
        from scipy.linalg import solveh_banded

        root = np.asarray(root_xy, dtype=float)
        n = len(v)
        if (root.shape != (n, 2) or not np.isfinite(root).all()
                or not math.isfinite(drift) or drift < 0):
            raise ValueError("expected finite per-frame XY roots and nonnegative drift")
        # Solve only interior offsets. D and E are first and second
        # differences with the fixed endpoint columns removed.
        d = diags([-1., 1.], [0, 1], shape=(n - 1, n), format="csr")[:, 1:-1]
        e = d[1:] - d[:-1]
        normal = d.T @ d + smoothing * (e.T @ e)
        rhs = d.T @ speed - smoothing * (e.T @ np.diff(root, n=2, axis=0))
        band = np.zeros((min(3, n - 2), n - 2))
        for i in range(len(band)):
            band[i, :n - 2 - i] = normal.diagonal(-i)
        band[0] += drift
        correction = np.zeros_like(root)
        correction[1:-1] = solveh_banded(band, rhs, lower=True)
        return correction
    # Minimize weighted residual slip and changes in correction velocity.
    band = np.full((3, len(speed)), -float(smoothing))
    band[1] = 1 + 2 * smoothing
    band[1, [0, -1]] = 1 + smoothing
    smooth = solve_banded((1, 1), band, speed)
    return np.vstack((np.zeros(2), smooth.cumsum(axis=0)))


def _limb_relay(tracks, threshold, first, gap, release, limb):
    if not isinstance(tracks, dict) or not tracks:
        raise ValueError(f"expected {limb} tracks")
    for name, row in tracks.items():
        if not isinstance(row, dict) or not {"group", "extension", limb} <= row.keys():
            raise ValueError(f"{name}: missing {limb} data")
    cues = _sustained_cues(tracks, threshold, first, gap, release, "extension")
    result = {}
    for name, anchors in cues.items():
        end = anchors[-1][0]
        q = np.array(tracks[name][limb], dtype=float, copy=True)
        if (q.shape != (end + 1, 3, 4) or not np.isfinite(q).all()
                or not np.allclose(np.linalg.norm(q, axis=2), 1, atol=1e-4)):
            raise ValueError(f"{name}: expected three unit quaternions per frame")
        signs = np.where(np.sum(q[1:] * q[:-1], axis=2) < 0, -1, 1)
        q[1:] *= np.cumprod(signs, axis=0)[:, :, None]
        frames = np.array(canon_frames(anchors, end))
        i = np.floor(frames).astype(int)
        chain = q[i] + (frames - i)[:, None, None] * (q[np.minimum(i + 1, end)] - q[i])
        chain /= np.linalg.norm(chain, axis=2, keepdims=True)
        result[name] = {"cues": anchors, limb: chain}
    return result


def accent_cues(tracks, prominence, first, gap, together, *, protect=None):
    """Stagger one protected extension or reunite on a second extension."""
    if (
        not isinstance(tracks, dict)
        or not tracks
        or type(prominence) not in (int, float)
        or not math.isfinite(prominence)
        or prominence <= 0
        or any(type(i) is not int for i in (first, gap))
        or gap < 0
        or first <= 0
        or (protect is None and (type(together) is not int or first >= together))
        or (protect is not None and (
            together is not None or type(protect) is not int or protect <= 0
        ))
    ):
        raise ValueError("invalid accent timing or prominence")
    result = {}
    length = None
    groups = set()
    for name, row in tracks.items():
        if not isinstance(row, dict):
            raise ValueError(f"{name}: expected a track")
        group, values = row.get("group"), row.get("signal")
        if (
            type(group) is not int
            or group < 0
            or not isinstance(values, list)
            or length not in (None, len(values))
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in values)
        ):
            raise ValueError(f"{name}: expected a group and equal-length finite signals")
        groups.add(group)
        length = len(values)
        peaks, _ = find_peaks(values, prominence=prominence)
        if protect is not None and len(peaks) != 1:
            raise ValueError(f"{name}: expected one distinct accent")
        if protect is None and len(peaks) != 2:
            raise ValueError(f"{name}: expected two distinct accents")
        a, b = int(peaks[0]), int(peaks[-1])
        if (
            values[a] - values[0] < prominence
            or values[b] - values[-1] < prominence
            or values[0] - min(values[:a]) >= prominence
            or values[-1] - min(values[b:]) >= prominence
        ):
            raise ValueError(f"{name}: incomplete gesture at boundary")
        end = length - 1
        target = first + group * gap
        if protect is None:
            cues = [[0, 0], [a, target], [b, together], [end, end]]
        else:
            cues = [[0, 0], [a - protect, target - protect], [a, target],
                    [a + protect, target + protect], [end, end]]
        try:
            canon_frames(cues, end)
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
        result[name] = cues
    if groups != set(range(len(groups))):
        raise ValueError("expected consecutive groups starting at zero")
    return result


def wave_plans(tracks, groups, prominence, first, gap, together=None, *, protect=None):
    """Rank single-row staggers by worst frame speed change, then cue travel."""
    if (
        not isinstance(tracks, dict)
        or type(groups) is not int
        or not 2 <= groups <= len(tracks)
        or type(gap) is not int
        or gap <= 0
    ):
        raise ValueError("expected 2..N groups and positive spacing")
    positions = {}
    for name, row in tracks.items():
        if not isinstance(row, dict) or "group" in row:
            raise ValueError(f"{name}: use accents for manual groups")
        x = row.get("x")
        if type(x) not in (int, float) or not math.isfinite(x) or x in positions:
            raise ValueError(f"{name}: expected distinct finite positions")
        positions[x] = name
    order = [positions[x] for x in sorted(positions)]
    n = len(order)
    pairs = (n + 1) // 2
    ranks = list(range(n))
    edges = [min(i, n - 1 - i) for i in ranks]
    plans = []
    rejected = {}
    for style, indices, size in (
        ("left", ranks, n),
        ("right", ranks[::-1], n),
        ("edges", edges, pairs),
        ("center", [pairs - 1 - i for i in edges], pairs),
    ):
        if size < groups:
            rejected[style] = "not enough symmetric pairs"
            continue
        assignment = {k: i * groups // size for k, i in zip(order, indices)}
        rows = {k: dict(v, group=assignment[k]) for k, v in tracks.items()}
        try:
            cues = accent_cues(rows, prominence, first, gap, together, protect=protect)
        except ValueError as exc:
            rejected[style] = str(exc)
            continue
        deviations = (
            np.abs(np.diff(canon_frames(c, c[-1][0])) - 1).max()
            for c in cues.values()
        )
        plans.append({
            "style": style,
            "groups": assignment,
            "cues": cues,
            "max_speed_change": round(float(max(deviations)), 9),
            "shift": sum(abs(a - b) for c in cues.values()
                         for a, b in (c if protect is None else c[2:3])),
        })
    if not plans:
        raise ValueError(f"no feasible wave: {rejected}")
    plans.sort(key=lambda p: (p["max_speed_change"], p["shift"], p["style"]))
    return {"candidates": plans, "rejected": rejected, "status": "preview"}


def count_grid(bpm, accents, leads=None):
    """Create a rehearsal clock from one accent per two-count phrase."""
    if not math.isfinite(bpm) or not 40 <= bpm <= 200:
        raise ValueError("expected 40–200 counts per minute")
    step = 60 / bpm
    grid = {
        "method": "counts",
        "bpm": bpm,
        "seconds": 2 * len(accents) * step,
        "times": [i * step for i in range(2 * len(accents))],
        "strength": [v for a in accents for v in (0.0, a)],
    }
    if leads is not None:
        grid["leads"] = leads
    validate_grid(grid)
    return grid


def validate_grid(grid):
    counts = grid.get("method") == "counts"
    if counts and "audio_sha256" in grid:
        raise ValueError("counts cannot claim a source recording")
    if not counts and not valid_hash(grid.get("audio_sha256")):
        raise ValueError("missing audio checksum")
    ts = np.asarray(grid["times"], dtype=float)
    strength = np.asarray(grid["strength"], dtype=float)
    if (
        ts.ndim != 1
        or len(ts) < 2
        or ts.shape != strength.shape
        or not np.isfinite(ts).all()
        or not np.all((0 <= strength) & (strength <= 1))
        or not 0 < grid["seconds"] <= 180
        or ts[0] < 0
        or ts[-1] >= grid["seconds"]
        or np.any(np.diff(ts) < 0.25)
    ):
        raise ValueError("invalid beat map")
    if counts:
        bpm = grid["bpm"]
        if (
            not 40 <= bpm <= 200
            or len(ts) % 2
            or not np.allclose(ts, np.arange(len(ts)) * (60 / bpm), rtol=0, atol=1e-7)
            or abs(grid["seconds"] - len(ts) * (60 / bpm)) > 1e-7
        ):
            raise ValueError("inconsistent count grid")
    leads = grid.get("leads", ["any"] * (len(ts) // 2))
    if (
        not isinstance(leads, list)
        or len(leads) != len(ts) // 2
        or any(v not in ("left", "right", "any") for v in leads)
    ):
        raise ValueError("expected one lead per phrase: left, right or any")
    return ts, strength


def clips(library):
    bank = {}
    seen = set()
    for item in library["phrases"]:
        ident = item["id"]
        if not isinstance(ident, str) or not ident.strip() or ident in seen:
            raise ValueError("missing or duplicate phrase id")
        seen.add(ident)
        if item.get("use") != "local-preview":
            continue
        rate = item.get("max_rate", 2.0)
        if (
            not math.isfinite(rate)
            or rate <= 0
            or not valid_hash(item.get("sha256"))
            or type(item.get("ending", False)) is not bool
        ):
            raise ValueError("invalid speed, ending or source checksum")
        track = Path(item["track"])
        if track.is_absolute() or ".." in track.parts or track.suffix != ".glb":
            raise ValueError("track must be a relative GLB path")
        start, peak, end = item["frames"]
        if (
            not all(type(x) is int for x in (start, peak, end))
            or not 0 <= start < peak < end
            or not 0 <= item["energy"] <= 1
            or not isinstance(item["track"], str)
        ):
            raise ValueError("invalid phrase")
        for key in ("entry", "exit"):
            if item.get(key) not in ("left", "right", "both"):
                raise ValueError("missing contact annotation")
        bank[ident] = item
    if not bank:
        raise ValueError("no eligible phrases")
    return bank


def arrange(grid, library, locks=None):
    ts, level = validate_grid(grid)
    bank = clips(library)
    if locks is None:
        locks = {}
    if not isinstance(locks, dict):
        raise TypeError("locks must be an object")
    count = len(ts) // 2
    valid_slots = {str(i + 1) for i in range(count)}
    if any(k not in valid_slots or v not in bank for k, v in locks.items()):
        raise ValueError("invalid phrase lock")
    slots = []
    beam = [(0.0, ())]
    for i in range(count):
        j = 2 * i
        stop = (
            ts[j + 2]
            if j + 2 < len(ts)
            else min(grid["seconds"], ts[j + 1] * 2 - ts[j])
        )
        frames = tuple(round(float(t) * 30) for t in (ts[j], ts[j + 1], stop))
        l, p, r = frames
        if min(p - l, r - p) < 3:
            raise ValueError("phrase would truncate the accent")
        slots.append({"target": list(frames), "accent": float(level[j + 1])})
        lead = grid["leads"][i] if "leads" in grid else "any"
        if lead != "any":
            slots[-1]["lead"] = lead
        options = []
        for cost, seq in beam:
            for key, item in bank.items():
                if lead != "any" and item.get("lead") != lead:
                    continue
                if locks.get(str(i + 1), key) != key or (
                    item.get("ending") and i + 1 < count
                ):
                    continue
                a, b, c = item["frames"]
                if max((b - a) / (p - l), (c - b) / (r - p)) > item.get(
                    "max_rate", 2.0
                ):
                    continue
                penalty = 20 * (item["energy"] - level[j + 1]) ** 2
                if seq:
                    last = bank[seq[-1]]
                    if last["exit"] != item["entry"] and "both" not in (
                        last["exit"],
                        item["entry"],
                    ):
                        continue
                    penalty += 1.6 * (key in seq[-2:]) + 0.12 * seq.count(key)
                options.append((cost + penalty, seq + (key,)))
        if not options:
            raise ValueError(f"no compatible transition into phrase {i + 1}")
        # Keep at least one path for each final contact, even in a large library.
        options.sort()
        best = {}
        for row in options:
            best.setdefault(bank[row[1][-1]]["exit"], row)
        beam = sorted(set(options[:64] + list(best.values())))
    for s, k in zip(slots, beam[0][1]):
        s["id"] = k
    return {
        "fps": 30,
        **(
            {"method": "counts"}
            if grid.get("method") == "counts"
            else {"audio_sha256": grid["audio_sha256"]}
        ),
        "frames": math.ceil(grid["seconds"] * 30 - 1e-7),
        "phrases": slots,
        "unused_beats": len(ts) % 2,
        "locks": locks,
        "status": "preview",
    }


def keep_other_phrases(previous, slots, grid, library_hash):
    """Freeze every unaffected slot, including its timing and accent."""
    times, levels = validate_grid(grid)
    phrases = previous["phrases"]
    if (
        previous["library_sha256"] != library_hash
        or previous["fps"] != 30
        or len(phrases) != len(times) // 2
        or previous["frames"] != math.ceil(grid["seconds"] * 30 - 1e-7)
        or previous.get("audio_sha256") != grid.get("audio_sha256")
    ):
        raise ValueError("revision needs the same library, clock and phrase count")
    if not slots or not set(slots) <= set(range(1, len(phrases) + 1)):
        raise ValueError("provide valid one-based phrase numbers to change")
    locks = {}
    for i, phrase in enumerate(phrases, 1):
        if i in slots:
            continue
        j = (i - 1) * 2
        end = (
            times[j + 2]
            if j + 2 < len(times)
            else min(grid["seconds"], times[j + 1] * 2 - times[j])
        )
        if (
            phrase["target"] != [round(float(t) * 30) for t in (*times[j:j+2], end)]
            or phrase["accent"] != levels[j + 1]
            or phrase.get("lead", "any") != grid.get("leads", ["any"] * len(phrases))[i-1]
        ):
            raise ValueError(f"protected phrase {i} changed")
        locks[str(i)] = phrase["id"]
    return locks


def sync_tracks(grid_path, before, after, plan_path, slots):
    """Refresh corrected tracks without changing the existing choreography."""
    grid, old, new, plan = map(read_json, (grid_path, before, after, plan_path))
    expected = arrange(grid, old, plan["locks"])
    if plan != dict(expected, grid_sha256=digest(grid_path), library_sha256=digest(before)):
        raise ValueError("previous plan, grid or library changed")
    if arrange(grid, new, plan["locks"]) != expected:
        raise ValueError("correction would change choreography")
    original, revised = clips(old), clips(new)
    affected = []
    verified = set()
    for i, phrase in enumerate(plan["phrases"], 1):
        key = phrase["id"]
        a, b = original[key], revised[key]
        if a["sha256"] != b["sha256"]:
            affected.append(i)
        if key in verified:
            continue
        verified.add(key)
        for field in a.keys() | b.keys():
            if field not in {"sha256", "correction"} and a.get(field) != b.get(field):
                raise ValueError(f"phrase {i} changed {field}")
        for base, item in ((before.parent, a), (after.parent, b)):
            path = (base / item["track"]).resolve()
            if not path.is_relative_to(base.resolve()) or digest(path) != item["sha256"]:
                raise ValueError(f"track revision mismatch for phrase {i}")
    if not affected or sorted(slots) != affected:
        raise ValueError(f"changed tracks affect phrases {affected}")
    return dict(plan, library_sha256=digest(after))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="command", required=True)
    audio = sub.add_parser("beats")
    audio.add_argument("audio", type=Path)
    audio.add_argument("--bpm", type=float)
    audio.add_argument("--offset", type=float, default=0)
    counts = sub.add_parser("counts")
    counts.add_argument("--bpm", type=float, required=True)
    counts.add_argument("--accents", type=float, nargs="+", required=True)
    counts.add_argument("--leads", nargs="+", choices=("left", "right", "any"))
    plan = sub.add_parser("plan")
    plan.add_argument("grid", type=Path)
    plan.add_argument("library", type=Path)
    source = plan.add_mutually_exclusive_group()
    source.add_argument("--locks", type=Path)
    source.add_argument("--revise", type=Path)
    plan.add_argument("--change", type=int, nargs="+")
    sync = sub.add_parser("sync")
    for field in ("grid", "before", "after", "plan"):
        sync.add_argument(field, type=Path)
    sync.add_argument("--change", type=int, nargs="+", required=True)
    reach = sub.add_parser("reach")
    reach.add_argument("tracks", type=Path)
    reach.add_argument("--height", type=float, required=True)
    for field in ("first", "gap", "release"):
        reach.add_argument("--" + field, type=int, required=True)
    accents = sub.add_parser("accents")
    wave = sub.add_parser("wave")
    wave.add_argument("--groups", type=int, required=True)
    accents.add_argument("--together", type=int, required=True)
    mode = wave.add_mutually_exclusive_group(required=True)
    mode.add_argument("--together", type=int)
    mode.add_argument("--protect", type=int)
    for parser in (accents, wave):
        parser.add_argument("tracks", type=Path)
        parser.add_argument("--prominence", type=float, required=True)
        for field in ("first", "gap"):
            parser.add_argument("--" + field, type=int, required=True)
    for parser in (audio, counts, plan, sync, reach, accents, wave):
        parser.add_argument("output", type=Path)
    args = ap.parse_args()
    try:
        if args.command == "wave":
            result = wave_plans(
                read_json(args.tracks), args.groups, args.prominence,
                args.first, args.gap, args.together, protect=args.protect,
            )
        elif args.command == "accents":
            result = accent_cues(
                read_json(args.tracks), args.prominence, args.first, args.gap, args.together
            )
        elif args.command == "reach":
            result = reach_cues(
                read_json(args.tracks), args.height, args.first, args.gap, args.release
            )
        elif args.command == "sync":
            result = sync_tracks(args.grid, args.before, args.after, args.plan, args.change)
        elif args.command == "counts":
            result = count_grid(args.bpm, args.accents, args.leads)
        elif args.command == "beats":
            result = analyze(decode(args.audio), args.bpm, args.offset)
            result["audio_sha256"] = digest(args.audio)
        else:
            grid = read_json(args.grid)
            locks = read_json(args.locks) if args.locks else {}
            if bool(args.revise) != bool(args.change):
                raise ValueError("pair --revise with --change")
            if args.revise:
                locks = keep_other_phrases(
                    read_json(args.revise), args.change, grid, digest(args.library)
                )
            result = arrange(grid, read_json(args.library), locks)
            result.update(
                library_sha256=digest(args.library), grid_sha256=digest(args.grid)
            )
        write_json(args.output, result)
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        AttributeError,
        subprocess.TimeoutExpired,
    ) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    main()
