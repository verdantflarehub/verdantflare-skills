"""Offline motion checks, no user media or weights."""

import json
import struct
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
from articulation import detail_angles
from display_time import display_clock, retime_baked
from joint_flow import joint_flow
from partial_track import END, LENGTH, START, solve_partial
from refine_track import peak_pairs, refine_grounded
from solve_track import align_sides, clean, floor_shift, hand_directions, solve


class JointFlowTests(unittest.TestCase):
    def test_translation_missing_joints_and_cuts(self):
        before = np.random.default_rng(7).integers(0, 256, (128, 128), dtype=np.uint8)
        after = np.roll(before, (2, -3), axis=(0, 1))
        points = [[60, 64], [0, 1], [61, 70], [np.nan, 42]]
        mask = [True, True, False, True]
        motion = joint_flow(before, after, points, mask, same_shot=True)
        np.testing.assert_allclose(motion[0], [-3, 2], atol=0.1)
        self.assertTrue(np.isnan(motion[1:]).all())
        self.assertTrue(
            np.isnan(joint_flow(before, after, points, mask, same_shot=False)).all()
        )

    def test_blank_image_and_invalid_masks(self):
        blank = np.zeros((64, 64), np.uint8)
        self.assertTrue(
            np.isnan(joint_flow(blank, blank, [[32, 32]], [True], same_shot=True)).all()
        )
        with self.assertRaises(ValueError):
            joint_flow(blank, blank, [[32, 32]], [1], same_shot=True)


class DisplayTimeTests(unittest.TestCase):
    def test_skipped_reversed_and_ambiguous_timing_rejected(self):
        for times, poses in [
            ([0, 0.1, 0.2], [0, 2, 2]),
            ([0, 0.1, 0.1], [0, 1, 2]),
            ([0, 0.1, np.nan], [0, 1, 2]),
            ([0, 0.1, 0.1000000001], [0, 1, 2]),
            ([0, 0.1, 0.2, 0.3], [0, 1, 0, 2]),
        ]:
            with self.assertRaises(ValueError):
                display_clock(times, poses, 3)

    def test_retimed_animation_holds_repeated_pose(self):
        binary = np.array([0, 0.5, 1, *range(9)], "<f4").tobytes()
        doc = json.dumps(
            {
                "buffers": [{"byteLength": len(binary)}],
                "animations": [{"samplers": [{"input": 0, "output": 1}]}],
                "bufferViews": [
                    {"buffer": 0, "byteLength": 12},
                    {"buffer": 0, "byteLength": 36, "byteOffset": 12},
                ],
                "accessors": [
                    {
                        "type": "SCALAR",
                        "count": 3,
                        "componentType": 5126,
                        "bufferView": 0,
                    },
                    {
                        "type": "VEC3",
                        "count": 3,
                        "componentType": 5126,
                        "bufferView": 1,
                    },
                ],
            }
        ).encode()
        doc += b" " * (-len(doc) % 4)
        data = (
            struct.pack(
                "<4sIII4s", b"glTF", 2, 28 + len(doc) + len(binary), len(doc), b"JSON"
            )
            + doc
            + struct.pack("<I4s", len(binary), b"BIN\0")
            + binary
        )
        out = retime_baked(data, [0, 0.5, 1], [10, 10.25, 10.4, 11.2], [0, 1, 1, 2])
        length = struct.unpack_from("<I", out, 12)[0]
        meta = json.loads(out[20 : 20 + length])
        s = meta["animations"][0]["samplers"][0]

        def read(key, width):
            a = meta["accessors"][s[key]]
            offset = meta["bufferViews"][a["bufferView"]]["byteOffset"]
            return np.frombuffer(out, "<f4", width * a["count"], 28 + length + offset)

        np.testing.assert_allclose(read("input", 1), [0, 0.25, 0.4, 1.2])
        np.testing.assert_array_equal(
            read("output", 3).reshape(4, 3), np.arange(9).reshape(3, 3)[[0, 1, 1, 2]]
        )
        with self.assertRaises(ValueError):
            retime_baked(data, [0, 0.4, 1], [0, 0.25, 1], [0, 1, 2])

        # Only the requested middle hold is bridged. First and last remain.
        samples = [0, 0.5, 1]
        clock = [0, 0.1, 0.25, 0.4, 0.6, 1.2, 1.3]
        poses = [0, 0, 1, 1, 1, 2, 2]
        out = retime_baked(data, samples, clock, poses, bridge_repeats=[1])
        length = struct.unpack_from("<I", out, 12)[0]
        meta = json.loads(out[20 : 20 + length])
        s = meta["animations"][0]["samplers"][0]
        np.testing.assert_allclose(read("input", 1), [0, 0.1, 0.25, 1.2, 1.3])
        np.testing.assert_array_equal(
            read("output", 3).reshape(5, 3), np.arange(9).reshape(3, 3)[[0, 0, 1, 2, 2]]
        )
        for invalid in ([1, 1], [2], [-1], [3], [1.5], [True]):
            with self.assertRaisesRegex(ValueError, "distinct repeated"):
                retime_baked(data, samples, clock, poses, bridge_repeats=invalid)
        with self.assertRaisesRegex(ValueError, "distinct repeated"):
            retime_baked(data, samples, [0, 0.2, 1], [0, 1, 2], bridge_repeats=[1])
        step = json.loads(doc)
        step["animations"][0]["samplers"][0]["interpolation"] = "STEP"
        encoded = json.dumps(step).encode()
        encoded += b" " * (-len(encoded) % 4)
        prefix = (
            struct.pack("<4sIII4s", b"glTF", 2, 28 + len(encoded) + len(binary), len(encoded), b"JSON")
            + encoded
            + struct.pack("<I4s", len(binary), b"BIN\0")
        )
        with self.assertRaisesRegex(ValueError, "step animation"):
            retime_baked(prefix + binary, samples, clock, poses, bridge_repeats=[1])
        retime_baked(
            prefix + binary[:12] + bytes(36), samples, clock, poses, bridge_repeats=[1]
        )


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

    def test_partial_hides_missing_wrist_without_losing_legs(self):
        p = self.q.copy()
        p[6:12, 9] = np.nan
        p[15:, 16, 2] = 0
        a = solve_partial(p, np.zeros(p.shape[:2]), self.t)
        self.assertFalse(a["edges"][6:12, 3].any())
        self.assertTrue(a["edges"][6:12, 6:10].all())
        self.assertFalse(a["edges"][15:, 9].any())
        self.assertTrue(np.isnan(a["xyz"][6:12, 4]).all())
        lengths = np.linalg.norm(a["xyz"][:, END] - a["xyz"][:, START], axis=2)
        np.testing.assert_allclose((lengths - LENGTH)[a["edges"]], 0, atol=1e-6)

    def test_partial_leg_only_track_does_not_create_torso(self):
        p = self.q.copy()
        p[:, :11] = 0
        t = self.t.copy()
        t[5:] += 0.03
        a = solve_partial(p, np.zeros(p.shape[:2]), t)
        np.testing.assert_array_equal(a["time"], t)
        self.assertTrue(a["edges"][:, 6:10].all())
        self.assertFalse(a["edges"][:, :5].any())
        self.assertFalse(a["edges"][:, 10].any())
        with self.assertRaises(ValueError):
            solve_partial(p, np.zeros(p.shape[:2]), np.floor(t))
        with self.assertRaises(ValueError):
            solve_partial(np.zeros_like(p), np.zeros(p.shape[:2]), t)

    def test_partial_detached_shin_does_not_pull_shoulders(self):
        p = self.q.copy()
        p[:, 11:13] = np.nan
        depth = np.zeros(p.shape[:2])

        def project():
            a = solve_partial(p, depth, self.t)
            self.assertFalse(a["edges"][:, 10].any())
            self.assertTrue(a["edges"][:, 8:10].all())
            return a["origin"][:, None] + (
                a["xyz"][:, :6, :2] * [1, -1] * a["pixels_per_unit"][:, None, None]
            )

        before = project()
        p[5:10, 13:, 0] += 140
        np.testing.assert_allclose(before, project(), atol=1e-5)

    def test_moving_crop_has_no_implicit_floor(self):
        # Keep the 85th percentile of the ankles in the original camera frame.
        self.q[-2:, :, 1] += 37
        result = solve(self.q, self.t, camera_relative=True)
        self.assertTrue(result["camera_relative"])
        self.assertFalse(result["contact"].any())
        self.assertLess(result["points"][-1, 10, 1], 0)
        with self.assertRaises(ValueError):
            solve(self.q, self.t, grounded=True, camera_relative=True)
        with self.assertRaises(ValueError):
            solve(self.q, self.t, contacts=np.ones((24, 2)), camera_relative=True)

    def test_face_and_foot_visibility(self):
        body = solve(self.q, self.t, grounded=True)
        body["foot_yaw"] = np.zeros((24, 2))
        pts = np.zeros((24, 133, 3))
        pts[:, [23, 39, 53, 59, 68]] = [
            [90, 20, 1],
            [110, 20, 1],
            [105, 24, 1],
            [96, 20, 1],
            [104, 20, 1],
        ]
        pts[:, 15:17] = self.q[:, 15:17]
        pts[:, 17:20] = [[119, 172, 1], [118, 172, 1], [107, 172, 1]]
        ref = self.q[:, :, :2].copy()
        ref[:, 0] = [105, 24]
        h = detail_angles(body, pts, ref, 100)
        self.assertTrue((h["head_turn"] > 0.3).all())
        self.assertTrue((h["foot_yaw"][:, 0] > 0.3).all())
        np.testing.assert_array_equal(h["foot_yaw"][:, 1], 0)
        pts[:] = np.nan
        h = detail_angles(body, pts, ref, 100)
        np.testing.assert_array_equal(h["head_turn"], 0)
        np.testing.assert_array_equal(h["foot_yaw"], 0)
        with self.assertRaises(ValueError):
            detail_angles(body, pts[:, :17], ref, 100)

    def test_refine_static(self):
        base = solve(self.q, self.t, grounded=True)
        result = refine_grounded(base, self.q)
        np.testing.assert_array_equal(result["time"], self.t)
        self.assertTrue(np.isfinite(result["error_px"]).all())
        self.assertLess(np.ptp(result["points"][:, 10:], axis=0).max(), 0.001)
        with self.assertRaises(ValueError):
            refine_grounded(base, self.q, scale=np.zeros(len(self.t)))
        with self.assertRaises(ValueError):
            refine_grounded(dict(base, time=self.t**2), self.q)

    def test_visible_peak_only(self):
        xy = self.q[:, 5:, :2].copy()
        xy[9, 4, 1] -= 18
        seen = np.ones(xy.shape[:2], bool)
        pairs = peak_pairs(xy, seen)
        self.assertEqual(pairs.shape, (6, 6))
        np.testing.assert_array_equal(pairs[:, 0], 9)
        seen[10, 4] = False
        self.assertEqual(peak_pairs(xy, seen).shape, (0, 6))

    def test_long_stance_and_release(self):
        self.q[:, 15, 0] += np.linspace(0, 4, len(self.t))
        contacts = np.ones((len(self.t), 2), bool)
        contacts[:, 1] = False
        base = solve(self.q, self.t, contacts=contacts, grounded=True)
        foot = refine_grounded(base, self.q)["points"][:, 10]
        self.assertLess(np.linalg.norm(foot - foot[0], axis=1).max(), 0.005)
        base["contact"][:] = False
        self.assertTrue(np.isfinite(refine_grounded(base, self.q)["points"]).all())

    def test_refine_reversal_while_planted(self):
        self.q[:, 9, 1] -= 22 * np.exp(-((np.arange(24) - 10) ** 2) / 7)
        self.q[4, 10, 2] = 0
        base = solve(self.q, self.t, contacts=np.ones((24, 2)), grounded=True)
        original = base["points"].copy()
        result = refine_grounded(base, self.q)
        np.testing.assert_array_equal(base["points"], original)
        self.assertTrue(np.isnan(result["error_px"][4, 5]))
        p = result["points"]
        self.assertEqual(p[:, 4, 1].argmax(), 10)
        self.assertLess(np.linalg.norm(np.diff(p[:, 10:], axis=0), axis=2).max(), 0.002)
        np.testing.assert_allclose(np.linalg.norm(p[:, 8] - p[:, 6], axis=1), 0.405)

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
