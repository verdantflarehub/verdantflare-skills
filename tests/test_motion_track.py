"""Offline motion checks, no user media or weights."""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(
    0,
    str(
        Path(__file__).resolve().parents[1]
        / "skills/x-verdantflare-motion-capture/scripts"
    ),
)
from solve_track import align_sides, clean, floor_shift, hand_directions, solve


class TrackTests(unittest.TestCase):
    def setUp(self):
        self.t = np.arange(24) / 24
        self.q = np.ones((24, 17, 3))
        self.q[:, 5:, :2] = [
            [116, 40],
            [84, 40],
            [136, 60],
            [64, 60],
            [149, 79],
            [51, 79],
            [110, 89],
            [90, 89],
            [110, 129],
            [90, 129],
            [110, 169],
            [90, 169],
        ]

    def test_missing(self):
        self.q[3:5, 13, 2] = 0
        q, ok = clean(self.q, self.t)
        self.assertFalse(ok[3, 13])
        self.assertEqual(q[3, 13, 2], 0)
        self.q[3:11, 13, 2] = 0
        with self.assertRaises(ValueError):
            clean(self.q, self.t)

    def test_time(self):
        self.t[4] = self.t[3]
        with self.assertRaises(ValueError):
            clean(self.q, self.t)

    def test_flip(self):
        q = self.q.copy()
        q[5:8, 11:] = q[5:8, [12, 11, 14, 13, 16, 15]]
        fixed, swaps = align_sides(q, 1)
        np.testing.assert_equal(fixed, self.q)
        self.assertEqual(swaps.sum(), 3)

    def test_fit(self):
        result = solve(self.q, self.t)
        p = result["points"]
        self.assertTrue(np.isfinite(p).all())
        for j, length in ((0, 0.287), (2, 0.247), (6, 0.405), (8, 0.400)):
            np.testing.assert_allclose(
                np.linalg.norm(p[:, j : j + 2] - p[:, j + 2 : j + 4], axis=2), length
            )
        self.assertLess(result["error_px"].max(), 3)

    def test_reject(self):
        with self.assertRaises(ValueError):
            solve(self.q, self.t, contacts=np.full((24, 2), np.nan))
        with self.assertRaises(ValueError):
            solve(self.q, self.t, depth=np.zeros((24, 12)))

    def test_wrist_peak(self):
        self.q[:, 9, 1] -= 18 * np.exp(-0.5 * ((np.arange(24) - 11) / 1.35) ** 2)
        result = solve(self.q, self.t)
        wrist = result["points"][:, 4, 1] * result["pixels_per_unit"]
        self.assertEqual(wrist.argmax(), 11)
        self.assertGreater(np.ptp(wrist), 15.0)

    def test_stationary_floor(self):
        q = self.q.copy()
        q[:, :, 1] += np.arange(len(q))[:, None]
        q[7:11, 15, 1] -= 25
        delta = floor_shift(q, self.t)
        np.testing.assert_allclose(delta[4:-4], np.arange(4, 20) - 11.5, atol=0.02)
        self.assertEqual(q[7, 15, 1], 151)

    def test_hand_fallback(self):
        r = solve(self.q, self.t)
        h = np.zeros((24, 2, 21, 3))
        h[0, 0, 0, 0] = np.nan
        axis, w = hand_directions(h, self.q[:, 9:11], r)
        np.testing.assert_allclose(axis, r["directions"][:, 6:8])
        self.assertEqual(w.max(), 0)

    def test_match_palms(self):
        r = solve(self.q, self.t)
        h = np.repeat(self.q[:, 9:11, None, :], 21, axis=2)
        h[:, :, 1:, 1] -= 7
        expected, w = hand_directions(h, self.q[:, 9:11], r)
        axis, _ = hand_directions(h[:, ::-1], self.q[:, 9:11], r)
        self.assertGreater(w.min(), 0.9)
        np.testing.assert_allclose(axis, expected)
        np.testing.assert_allclose(np.linalg.norm(axis, axis=-1), 1)

    def test_shoulder_chain(self):
        self.q[:, 5:11, 0] += 12
        result = solve(self.q, self.t)
        hips, chest = result["axes"].transpose(1, 0, 2)
        up = result["spine"]

        def perpendicular(x, y):
            z = np.cross(np.cross(x, y), x)
            return z / np.linalg.norm(z, axis=1, keepdims=True)

        center = (
            result["root"]
            + 0.115 * perpendicular(hips, 0.35 * up + [0, 0.65, 0])
            + 0.175 * up
            + 0.20 * perpendicular(chest, up)
        )
        np.testing.assert_allclose(result["points"][:, :2].mean(1), center, atol=1e-7)
