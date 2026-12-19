"""Estimate head and foot headings from COCO WholeBody observations, one shot at a time."""

import numpy as np
from scipy.ndimage import gaussian_filter1d


def _smooth_angle(delta, weight, width):
    def smooth(a):
        return gaussian_filter1d(a, width, axis=0, mode="nearest")

    return smooth(delta * weight) / np.maximum(0.35, smooth(weight))


def detail_angles(track, observations, reference, scale):
    """Use image landmarks with a heading prior, keeping a separate gate per foot.

    All image coordinates must be in the same upright view. Scale is pixels per
    skeleton unit. Inputs use COCO WholeBody and anatomical left then right.
    """
    n = len(track["time"])
    q = np.array(observations, float, copy=True)
    ref = np.asarray(reference, float)
    scale = np.broadcast_to(np.asarray(scale, float), (n,))
    if (
        q.shape != (n, 133, 3)
        or ref.shape != (n, 17, 2)
        or not np.isfinite(scale).all()
        or np.min(scale) <= 0
    ):
        raise ValueError("Expected WholeBody, COCO reference and positive camera scale")
    q[~np.isfinite(q).all(-1)] = 0
    dt = np.diff(track["time"])
    if not len(dt) or not np.isfinite(dt).all() or np.min(dt) <= 0:
        raise ValueError("Expected increasing timestamps for one shot")
    w = max(0.5, 0.042 / np.median(dt))
    side = track["axes"][:, 1]
    yaw = np.unwrap(np.arctan2(-side[:, 2], side[:, 0]))
    # Facial outline asymmetry estimates the turn even when shoulders stay still.
    face = q[:, 23:91]
    left, right, nose, eye1, eye2 = [face[:, i, :2] for i in (0, 16, 30, 36, 45)]
    line = right - left
    width = np.linalg.norm(line, axis=1)
    along = ((nose - 0.5 * (right + left)) * line).sum(1) / np.maximum(width, 1)
    eye_distance = np.linalg.norm(eye1 - eye2, axis=1)
    evidence = np.clip((face[:, [0, 16, 30, 36, 45], 2].min(1) - 0.4) / 0.42, 0, 1)
    evidence *= (
        (width > 0.064 * scale)
        & (width < 0.24 * scale)
        & (line[:, 0] > 0)
        & (eye_distance > 0.022 * scale)
    )
    evidence *= np.linalg.norm(nose - ref[:, 0], axis=1) < 0.11 * scale
    # Profile views hide the far cheek. Use the chest prior when the face is lost.
    observed = np.arctan2(along, 0.77 * eye_distance + 0.01)
    delta = np.arctan2(np.sin(observed - yaw), np.cos(observed - yaw))
    evidence *= np.abs(delta) < 1.48
    turn = _smooth_angle(np.clip(delta, -1.13, 1.13), evidence, w)
    hip = track["axes"][:, 0]
    base = gaussian_filter1d(np.unwrap(np.arctan2(-hip[:, 2], hip[:, 0])), 2)
    foot = np.array(
        track.get("foot_yaw", base[:, None] * 0.84 + [0.115, -0.115]), float
    )
    if foot.shape != (n, 2) or not np.isfinite(foot).all():
        raise ValueError("Expected two foot angles per sample")
    dst = ref[:, 15:17]
    anchor = q[:, 15:17, :2]
    toes = q[:, 17:23].reshape(n, 2, 3, 3)
    direct = np.linalg.norm(anchor - dst, axis=2)
    flipped = np.linalg.norm(anchor[:, ::-1] - dst, axis=2)
    swap = direct.sum(1) > flipped.sum(1)
    toes[swap] = toes[swap, ::-1]
    err = np.where(swap[:, None], flipped, direct)
    vec = toes[:, :, :2, :2].mean(2) - toes[:, :, 2, :2]
    length = np.linalg.norm(vec, axis=2) / scale[:, None]
    confidence = np.clip((toes[:, :, :, 2].min(2) - 0.32) / 0.36, 0, 1)
    confidence *= np.clip(1 - err / (scale[:, None] * 0.09), 0, 1)
    confidence *= (length < 0.32) & (length > 0.022) & np.isfinite(err)
    heading = np.arcsin(np.clip(vec[:, :, 0] / (0.186 * scale[:, None]), -0.997, 0.997))
    # Resolve the front/back ambiguity by the existing turn direction.
    other = np.pi - heading
    diff = np.arctan2(np.sin(heading - foot), np.cos(heading - foot))
    alt = np.arctan2(np.sin(other - foot), np.cos(other - foot))
    diff = np.where(abs(diff) < abs(alt), diff, alt)
    offset = _smooth_angle(np.clip(diff, -0.88, 0.88), confidence, w * 1.4)
    # A planted boot should not spin because one toe was misidentified.
    for side in (0, 1):
        edges = np.diff(np.r_[0, track["contact"][:, side], 0])
        for a, b in zip(np.where(edges == 1)[0], np.where(edges == -1)[0]):
            if b - a < 3:
                continue
            segment = offset[a:b, side]
            segment[:] = np.median(segment)
    return {
        "head_turn": turn,
        "foot_yaw": gaussian_filter1d(
            np.unwrap(foot, axis=0) + offset, 0.95 * w, axis=0
        ),
        "face_evidence": evidence,
        "toe_evidence": confidence,
    }
