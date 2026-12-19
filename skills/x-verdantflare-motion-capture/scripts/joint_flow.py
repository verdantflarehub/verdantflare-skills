"""Bidirectional local motion checks for visible joints in consecutive frames."""

import cv2
import numpy as np


def joint_flow(before, after, xy, visible, *, same_shot):
    """Return displacement in pixels, NaN for rejected or unobserved points.

    The caller matches identities and intersects visibility across both frames.
    Optical flow follows local texture, so it cannot prove anatomical accuracy.
    """
    if (
        before.ndim != 2
        or before.shape != after.shape
        or any(image.dtype != np.uint8 for image in (before, after))
    ):
        raise ValueError("Expected two equally sized grayscale uint8 frames")
    xy = np.asarray(xy, dtype=np.float32)
    visible = np.asarray(visible)
    if xy.shape != (len(xy), 2) or visible.shape != (len(xy),) or visible.dtype != bool:
        raise ValueError("Expected Nx2 pixels and a boolean visibility mask")
    height, width = before.shape
    result = np.full_like(xy, np.nan)
    if not same_shot:
        return result
    active = np.flatnonzero(
        visible & (xy > 10).all(1) & (xy < [width - 10, height - 10]).all(1)
    )
    if not len(active):
        return result
    start = xy[active]
    options = {"winSize": (19, 19), "maxLevel": 3, "minEigThreshold": 0.0002}
    end, status, error = cv2.calcOpticalFlowPyrLK(before, after, start, None, **options)
    ok = (status.ravel() == 1) & (error.ravel() < 20)
    ok &= (end >= 0).all(1) & (end < [width, height]).all(1)
    if not ok.any():
        return result
    start, end, active = start[ok], end[ok], active[ok]
    back, status, error = cv2.calcOpticalFlowPyrLK(after, before, end, None, **options)
    keep = (status.ravel() == 1) & (error.ravel() < 20)
    keep &= np.linalg.norm(back - start, axis=1) < 1.4
    result[active[keep]] = end[keep] - start[keep]
    return result
