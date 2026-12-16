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
from solve_track import align_sides, clean, solve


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
