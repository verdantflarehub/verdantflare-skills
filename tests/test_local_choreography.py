"""Offline regression tests. No model, video or network required."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

import numpy as np

source = (
    Path(__file__).resolve().parents[1]
    / "skills/x-verdantflare-motion-capture/scripts/choreograph.py"
)
spec = importlib.util.spec_from_file_location("choreograph", source)
ch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ch)


class LocalChoreography(unittest.TestCase):
    def test_gesture_retry_reassigns_sources_without_changing_input(self):
        trials = np.array([[[0, 1], [4, 2], [1, 1]], [[1, 3], [1, 0], [1, 5]]])
        original = trials.copy()
        choose = ch.arrange_gesture_windows
        self.assertEqual(choose(trials, [2, 2, 3]), [(0, 0), (2, 0)])
        self.assertEqual(choose(trials, [2, 2, 3], rejected=[(0, 0)]),
                         [(2, 0), (1, 1)])
        np.testing.assert_array_equal(trials, original)

    def test_gesture_retry_does_not_relax_failed_takes(self):
        for costs in ([], [[1]], [[[np.nan]]], [[[-1]]], [[[np.inf]]]):
            with self.assertRaises(ValueError):
                ch.arrange_gesture_windows(costs, [0])
        for pair in [(0, 0), (0, -1), (1, 0), (False, 0)]:
            with self.assertRaises(ValueError):
                ch.arrange_gesture_windows([[[1]]], [0], rejected=[pair])

    def test_choose_gesture_pair_searches_both_slots(self):
        rows = [(0, 1, 20, 0), (1, 1, 50, 1), (5, 4, 30, 1),
                (0, 5, 40, 0), (0, 5, 40, 0), (-1, 0, 100, 0)]
        self.assertEqual(ch.choose_gesture_pair(rows, first=1, min_gap=10), (1, 3))
        self.assertEqual(ch.choose_gesture_pair(rows, first=1, min_gap=9), (1, 3))

    def test_choose_gesture_pair_never_relaxes_constraints(self):
        for other in [(1, 1, 40, 1), (1, 2, 40, 0), (1, 2, 29, 1)]:
            with self.assertRaisesRegex(ValueError, "no compatible"):
                ch.choose_gesture_pair([(0, 1, 20, 0), other], first=1, min_gap=10)
        for row in [(np.nan, 1, 2, 0), (0, 1, -1, 0), (0, 1, 2, 3)]:
            with self.assertRaisesRegex(ValueError, "invalid"):
                ch.choose_gesture_pair([row], first=1, min_gap=1)

    def test_duet_switches_lead_and_preserves_accents(self):
        peaks = [33, 149, 294, 410, 526, 642, 817, 875]
        roles = [None, 0, 0, None, 1, 1, None, None]
        pair = ch.duet_cues(peaks, roles, frames=933, delay=15, guard=6)
        self.assertEqual(pair[0]["accents"], [33, 149, 294, 410, 541, 657, 817, 875])
        self.assertEqual(pair[1]["accents"], [33, 164, 309, 410, 526, 642, 817, 875])
        for row in pair:
            samples = row["samples"]
            self.assertEqual((samples[0], samples[-1]), (0, 932))
            for a, b in zip(peaks, row["accents"]):
                np.testing.assert_allclose(samples[b-6:b+7], np.arange(a-6, a+7))
        with self.assertRaisesRegex(ValueError, "speed"):
            ch.duet_cues(peaks, roles, frames=933, delay=29, guard=6)

    def test_duet_rejects_overlap_and_invalid_roles(self):
        roles = [None, 0, None]
        for order, delay, guard in [(roles, 26, 2), (roles, 1, 15), (roles, 0, 0),
                                    ([None, True, None], 1, 0), ([0, 1, None], 1, 0),
                                    (roles[:2], 1, 0), (roles, 1, -1)]:
            with self.assertRaises(ValueError):
                ch.duet_cues([20, 50, 80], order, frames=100, delay=delay, guard=guard)
        duo = ch.duet_cues([20, 50, 80], roles, frames=100, delay=4, guard=0)
        self.assertEqual(duo[1]["samples"][54], 50)

    def test_variable_phrase_cover_and_interior_accents(self):
        for size in (4, 5, 6):
            self.assertEqual(ch.phrase_beats([2, .1, 1] + [0] * (size - 4) + [3]),
                             [(0, 2, size)])
        self.assertEqual(ch.phrase_beats([1, .3, 1, 0, 0] * 3),
                         [(i, i + 2, 5) for i in (0, 5, 10)])
        for bad in ([], [1] * 7, [0] * 8, [1, -1, 1, 1], [1, np.nan, 1, 1], [[1]*4]):
            with self.assertRaises(ValueError):
                ch.phrase_beats(bad)

    def test_spaced_windows_group_casts_and_preserve_inputs(self):
        costs = np.zeros((5, 5))
        costs[0, 1:] = np.inf
        joins = np.zeros((5, 5))
        joins[0, 2] = np.inf
        original = costs.copy()
        self.assertEqual(ch.arrange_spaced_windows(costs, joins, [0, 0, 1, 2, 3]),
                         [0, 3, 2, 4, 1])
        np.testing.assert_array_equal(costs, original)

    def test_spaced_search_can_retry_wider(self):
        costs, joins = [[0, 1], [0, np.inf]], np.zeros((2, 2))
        with self.assertRaisesRegex(ValueError, "slot 1"):
            ch.arrange_spaced_windows(costs, joins, [0, 1], width=1)
        self.assertEqual(ch.arrange_spaced_windows(costs, joins, [0, 1], width=2), [1, 0])
        for kw in (dict(width=0), dict(spacing=False), dict(spacing=-1)):
            with self.assertRaises(ValueError):
                ch.arrange_spaced_windows(costs, joins, [0, 1], **kw)
        for bad in ([[0, -1]], [[np.nan, 0]], [[np.inf, np.inf]], [[1]], []):
            with self.assertRaises(ValueError):
                ch.arrange_spaced_windows(bad, joins, [0, 1])

    def test_rehearsal_classifies_directed_joins_at_both_edges(self):
        def classify(issues):
            return ch.rehearsal_exclusions([5, 2, 7], [0, 150, 290], issues,
                                           frames=410, before=35, after=11)
        self.assertEqual(classify([115, 149, 150, 160, 160]), (set(), {(5, 2)}))
        self.assertEqual(classify([114, 161, 255, 300, 409]), ({5, 2, 7}, {(2, 7)}))
        self.assertEqual(classify([]), (set(), set()))
        for issues in ([-1], [True], [410]):
            with self.assertRaises(ValueError):
                classify(issues)

    def test_rehearsal_rejects_invalid_or_overlapping_joins(self):
        for starts in ([1, 15, 33], [0, 0, 30], [0, 18, 12], [0, 3, 32],
                       [0, 20, 24], [0, 11, 39], [0, 11]):
            with self.assertRaises(ValueError):
                ch.rehearsal_exclusions([2, 4, 5], starts, [12],
                                         frames=40, before=6, after=3)

    def test_relay_schedule_uses_intersection_and_respects_holes(self):
        cues = [[4, 6, 7], [2, 3, 4], [3, 4], [6, 7, 10]]
        self.assertEqual(ch.schedule_relay([6, 4, 4, 6], [1, 0, 0, 1], cues,
                                           max_gap=4), [7, 3, 3, 7])
        self.assertEqual(ch.schedule_relay([3, 6, 10], [0, 1, 2],
                                           [[1, 3], [6], [9, 11]], max_gap=4),
                         [3, 6, 9])

    def test_relay_schedule_tie_uses_earlier_cue(self):
        self.assertEqual(ch.schedule_relay([3, 6], [0, 1], [[2, 4], [5, 7]],
                                           max_gap=3), [2, 5])

    def test_relay_schedule_rejects_unavailable_groups(self):
        for groups, frames in (([0, 2], [[1], [2]]), ([0, 1], [[2], [1]]),
                               ([0, 0, 1], [[2], [3], [4]]), ([0, 1], [[1], []]),
                               ([0, 1], [[1], [True]])):
            with self.assertRaises(ValueError):
                ch.schedule_relay([1] * len(groups), groups, frames, max_gap=3)

    def test_turn_relay_keeps_cue_speed_and_locked_poses(self):
        from scipy.spatial.transform import Rotation

        a = np.arange(101) - 50.5
        r = Rotation.from_euler("z", np.stack([a / 2, a], axis=1).reshape(-1, 1),
                                degrees=True).as_matrix().reshape(-1, 2, 3, 3)
        for target in (44, 51, 58):
            result, source = ch.turn_relay(r, start=10, stop=90, angle=0, target=target)
            self.assertEqual(source, 51)
            np.testing.assert_array_equal(result[target-2:target+3], r[49:54])
            np.testing.assert_array_equal(result[:11], r[:11])
            np.testing.assert_array_equal(result[90:], r[90:])
            np.testing.assert_allclose(np.linalg.det(result), 1)
            self.assertFalse(np.shares_memory(result, r))

    def test_turn_relay_rejects_ambiguous_cues_and_bad_rotations(self):
        from scipy.spatial.transform import Rotation

        r = np.tile(np.eye(3), (101, 2, 1, 1))
        r[:, 1] = Rotation.from_euler("z", np.arange(101)[:, None] - 50, degrees=True).as_matrix()
        repeated = r.copy()
        repeated[52] = r[48]
        vertical = r.copy()
        vertical[40, 1] = Rotation.from_euler("x", 90, degrees=True).as_matrix()
        for clip, angle, target in ((r, 180, 50), (r[::-1], 0, 50), (r, 0, 88),
                                    (vertical, 0, 50), (repeated, 0, 50),
                                    (-r, 0, 50), (r[:, :1], 0, 50)):
            with self.assertRaises(ValueError):
                ch.turn_relay(clip, angle=angle, start=10, stop=90, target=target)

    def test_reach_distinguishes_depth_from_straightness(self):
        xyz = np.array([[[0, 0, 0], [0, -1, 0], [0, -2, 0]],
                        [[0, 0, 0], [0, 1, 0], [1, 1, 0]]])
        result = ch.arm_reach(xyz + 10, [0, -3, 0])
        np.testing.assert_allclose(result["depth"], [2, -1])
        np.testing.assert_allclose(result["extension"], [1, np.sqrt(.5)])
        moving = ch.arm_reach(xyz, [[0, -1, 0], [1, 0, 0]])
        np.testing.assert_allclose(moving["depth"], [2, 1])
        for clip, axis in ((xyz, [0, 0, 0]), (xyz, [np.nan, 1, 1]),
                           (xyz * 0, [0, 0, 1]), (xyz[:, :2], [0, 1, 0])):
            with self.assertRaises(ValueError):
                ch.arm_reach(clip, axis)

    def test_leg_axes_ignore_finger_bones_flexion_and_stage_rotation(self):
        names = ["pelvis", "thigh1", "shin1", "hand", "boot1",
                 "Index.02.L", "boot-1", "shin-1", "thigh-1"]
        r = np.tile(np.eye(3), (2, len(names), 1, 1))
        r[0, 2] = [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
        turn = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
        r[1, 7] = turn
        for world in (r, turn @ r):
            result = ch.leg_axis_angles(world, names)
            np.testing.assert_allclose(result["hip"], 0)
            for joint in ("knee", "ankle"):
                np.testing.assert_allclose(result[joint], [[0, 0], [0, 90]])
        for bad, labels in ((r[:, :-1], names[:-1]), (-r, names),
                            (r, names[:-1] + ["pelvis"]), (r[:0], names)):
            with self.assertRaises(ValueError):
                ch.leg_axis_angles(bad, labels)

    def test_mirror_step_swaps_sides_and_reverses_yaw(self):
        r = np.tile(np.eye(3), (2, 17, 1, 1))
        r[0, 13] = [[0, -1, 0], [1, 0, 0], [0, 0, 1]]
        r[1, 5] = r[0, 13]
        mirrored = ch.mirror_step(r)
        np.testing.assert_array_equal(mirrored[0, 16], r[0, 13].T)
        np.testing.assert_array_equal(mirrored[1, 8], r[1, 5].T)
        np.testing.assert_array_equal(ch.mirror_step(mirrored), r)
        for invalid in (r[:, :16], r[:0], -r, r * 2):
            with self.assertRaises(ValueError):
                ch.mirror_step(invalid)

    def test_step_canon_reverses_groups_and_rejoins_without_retiming(self):
        event = dict(start=4, peak=7, end=9)
        cast = ch.step_canon(event, [(4, 3, [0, 1, 1]), (17, 3, [1, 0, 0]),
                                     (30, 0, [0, 0, 0])],
                             frames=34, source_frames=11, padding=1, transition=2)
        self.assertEqual([[c["peak"] for c in track] for track in cast],
                         [[4, 20, 30], [7, 17, 30], [7, 17, 30]])
        for track in cast:
            for cue in track:
                self.assertEqual((cue["source_start"], cue["source_end"]), (3, 10))
                self.assertEqual(cue["end"] - cue["start"], 7)
                self.assertEqual(cue["peak"] - cue["start"], 4)

    def test_step_canon_rejects_clipped_windows_and_conflicts_for_one_actor(self):
        event = dict(start=4, peak=7, end=9)
        for rounds in ([], [(3, 1, [0])], [(29, 2, [0, 1])], [(4, -1, [0])],
                       [(4, 2, [0, 2])], [(4, 2, [False])], [(4, 2, [])],
                       [(4, 3, [0, 1]), (16, 3, [1, 0])],
                       [(4, 3, [0, 1]), (17, 0, [0])]):
            with self.subTest(rounds=rounds), self.assertRaises(ValueError):
                ch.step_canon(event, rounds, frames=34, source_frames=11,
                              padding=1, transition=2)
        with self.assertRaises(ValueError):
            ch.step_canon(event, [(10, 1, [0])], frames=34, source_frames=10,
                          padding=1, transition=2)

    def test_crossed_ankles_is_invariant_to_yaw_scale_and_translation(self):
        hips = np.tile([[.5, 0., 1.], [-.5, 0., 1.]], (7, 1, 1))
        feet = hips.copy()
        feet[:, :, 2] = 0.
        feet[:, 0, 0] = [-.75, -1., -.75, .5, -.75, -.875, -1.]
        feet[:, 1, 1] = .75
        for angle in (0., np.pi / 2, np.pi):
            c, s = np.cos(angle), np.sin(angle)
            r = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])
            events = ch.crossed_ankles(2 * hips @ r + 3, 2 * feet @ r + 3,
                                        min_widths=.1, min_frames=3)
            self.assertEqual([(e["start"], e["end"], e["peak"]) for e in events],
                             [(0, 2, 1), (4, 6, 6)])
            np.testing.assert_allclose([e["widths"] for e in events], .5)

    def test_crossed_ankles_breaks_at_missing_axis_and_filters_blips(self):
        hips = np.tile([[1., 0., 1.], [0., 0., 1.]], (5, 1, 1))
        feet = hips[:, ::-1].copy()
        hips[2, 0] = [0., 0., 1.]
        self.assertEqual(ch.crossed_ankles(hips, feet, min_widths=.1, min_frames=3), [])
        for x, y, w, n in [(hips, feet[:-1], .1, 1), (hips, feet, .1, 0),
                            (hips, feet, 0, 2), (hips, feet * np.nan, .1, 2)]:
            with self.assertRaises(ValueError):
                ch.crossed_ankles(x, y, min_widths=w, min_frames=n)

    def test_smooth_gesture_locks_accents_and_respects_soft_guards(self):
        q = np.tile([1., 0., 0., 0.], (21, 2, 1))
        q[[6, 12], 0] = [.8, .6, 0., 0.]
        q[8] *= -1
        plain = ch.smooth_gesture(q, locked=[12])
        result = ch.smooth_gesture(q, locked=[12], guard=[6])
        np.testing.assert_array_equal(result[[0, 1, 2, 12, 18, 19, 20]], q[[0, 1, 2, 12, 18, 19, 20]])
        np.testing.assert_allclose(np.linalg.norm(result, axis=-1), 1.)
        np.testing.assert_allclose(result[:, 1], np.tile([1., 0., 0., 0.], (21, 1)))
        self.assertGreater(result[6, 0, 1], plain[6, 0, 1])
        self.assertLess(result[6, 0, 1], .6)
        self.assertLess(abs(np.diff(result, axis=0)).max(), .6)
        self.assertEqual(q[8, 1, 0], -1.)

    def test_smooth_gesture_rejects_missing_or_invalid_anchors(self):
        q = np.tile([1., 0., 0., 0.], (9, 1, 1))
        for a, locks, guard in [(q, [], []), (q, [9], []), (q, [5], [-1]),
                                (q[:6], [3], []), (q * 0., [5], [])]:
            with self.assertRaises(ValueError):
                ch.smooth_gesture(a, locked=locks, guard=guard)
        np.testing.assert_array_equal(ch.smooth_gesture(q, locked=[3, 4, 5]), q)

    def test_layer_moves_only_selected_joints_and_aligns_accent(self):
        base = np.tile([1., 0., 0., 0.], (21, 3, 1))
        clip = np.tile([.5, 0., np.sqrt(.75), 0.], (11, 3, 1))
        clip[::2] *= -1
        out, weights = ch.layer_gesture(base, clip, [0, 2], source=4, target=9, fade=4)
        np.testing.assert_array_equal(out[:, 1], base[:, 1])
        np.testing.assert_array_equal(out[:6], base[:6])
        np.testing.assert_array_equal(out[15:], base[15:])
        np.testing.assert_allclose(out[9:12, 0], abs(clip[4:7, 0]))
        np.testing.assert_allclose(weights[[5, 7, 9, 11, 13, 15]], [0, .5, 1, 1, .5, 0])
        np.testing.assert_allclose(out[7, 2], [np.sqrt(.75), 0, .5, 0])
        np.testing.assert_allclose(base[..., 0], 1.)

    def test_layer_unwraps_rotations_during_fades(self):
        base = np.tile([1., 0., 0., 0.], (41, 1, 1))
        clip = base.copy()
        half = np.deg2rad(170 + np.minimum(np.arange(41), np.arange(40, -1, -1))) / 2
        clip[:, 0, 0] = np.cos(half)
        clip[:, 0, 1] = np.sin(half)
        out, _ = ch.layer_gesture(base, clip, [0], source=20, target=20, fade=19)
        self.assertGreater(np.min((out[:-1] * out[1:]).sum(-1)), .98)

    def test_layer_rejects_clipping_bad_tracks_and_bad_masks(self):
        base = np.tile([1., 0., 0., 0.], (21, 3, 1))
        clip = base[:11]
        for joints, q, target, fade in [([], clip, 10, 3), ([0, 0], clip, 10, 3),
                                       ([3], clip, 10, 3), ([0], clip, 4, 3),
                                       ([1], clip, 16, 3), ([2], clip, 10, 6),
                                       ([2], clip * 0, 10, 3), ([2], clip[:, :2], 10, 3)]:
            with self.assertRaises(ValueError):
                ch.layer_gesture(base, q, joints, source=5, target=target, fade=fade)

    def test_protected_relay_keeps_contacts_and_exit(self):
        frames = ch.protected_relay(95, 88, frames=265, hold=32,
                                    before=3, after=17, rejoin=154)
        self.assertEqual(frames[:33], list(range(33)))
        self.assertEqual(frames[85:106], list(range(92, 113)))
        self.assertEqual(frames[154:], list(range(154, 265)))
        self.assertTrue(np.all((np.diff(frames) >= .5) & (np.diff(frames) <= 1.5)))

    def test_protected_relay_rejects_overlap_and_instantaneous_overspeed(self):
        for hold in (32, 70, -1, True):
            with self.assertRaises(ValueError):
                ch.protected_relay(85, 72, frames=265, hold=hold,
                                   before=3, after=3, rejoin=154)

    def test_transition_preserves_locks_and_cuts(self):
        q = np.zeros((31, 2, 4))
        q[..., 0] = 1
        q[7, 0] = [.8, .6, 0, 0]
        q[15, 1] = [.6, .8, 0, 0]
        q[::2] *= -1
        original = q.copy()
        result = ch.ease_transition(q, [7, 15], radius=5, sigma=2., locked=[15])
        np.testing.assert_array_equal(original, q)
        np.testing.assert_allclose(np.linalg.norm(result, axis=-1), 1)
        np.testing.assert_allclose(abs(result[[0, 15, 30]]), abs(q[[0, 15, 30]]))
        self.assertLess(abs(result[7, 0, 1]), .6)
        self.assertTrue((np.sum(result[1:] * result[:-1], axis=2) > 0).all())
        q[16:, 0] = [.8, .6, 0, 0]
        changed = ch.ease_transition(q, [7, 15], radius=5, sigma=2., locked=[15])
        np.testing.assert_allclose(changed[:16], result[:16])

    def test_transition_invalid_tracks(self):
        q = np.tile([1., 0., 0., 0.], (12, 2, 1))
        for track, centers, locks in [(q * 0, [2], []), (q, [12], []),
                                      (q, [2], [-1]), (q, [True], []),
                                      (q[..., :3], [2], [])]:
            with self.assertRaises(ValueError):
                ch.ease_transition(track, centers, radius=3, sigma=1., locked=locks)

    def test_echo_keeps_intermediate_footwork_at_unit_speed(self):
        peaks = [29, 209, 329, 509, 629, 809, 929, 1109]
        row = ch.echo_phrase(peaks, frames=1170, delay=30)
        samples = np.array(row["samples"])
        self.assertEqual(row["accents"], [29, 239, 359, 539, 659, 839, 959, 1109])
        np.testing.assert_equal(samples[row["accents"]], peaks)
        np.testing.assert_equal(samples[239:960], np.arange(209, 930))
        np.testing.assert_equal(samples[[0, -1]], [0, 1169])
        self.assertGreaterEqual(np.diff(samples).min(), .5)
        self.assertLessEqual(np.diff(samples).max(), 1.5)

    def test_echo_rejects_overlap_bad_peaks_and_fast_rejoin(self):
        for peaks, delay in [([3, 20], 2), ([0, 20, 44], 1),
                             ([2, 15, 15, 50], 1), ([2, 20, 25, 50], 5),
                             ([2, 20, 50], 9), ([2, 20, 50], True),
                             ([2, 20, 50], -1), ([2, 20, 59], 1)]:
            with self.assertRaises(ValueError):
                ch.echo_phrase(peaks, frames=60, delay=delay)

    def test_retime_preserves_beats_and_ends(self):
        for target, length in [([0, 35, 71], 108), ([0, 24, 49], 75)]:
            samples = ch.retime_beats([0, 29, 59], target, frames=90, output_frames=length)
            np.testing.assert_equal(samples[target], [0, 29, 59])
            self.assertEqual(samples[-1], 89)
            self.assertTrue((np.diff(samples) > 0).all())

    def test_retime_rejects_unpaired_or_impossible_beats(self):
        for target in ([0], [0, 10, 59], [0, 35, 35], [1, 35, 70], [0, 35, 109]):
            with self.assertRaises(ValueError):
                ch.retime_beats([0, 29, 59], target, frames=90, output_frames=108)

    def test_accent_can_shift_negative_peak_at_unit_speed(self):
        z = np.zeros((120, 2))
        z[54, 1] = -2
        z[8, 0] = 10
        cue = ch.fit_accent(z, 60, prominence=.1)
        self.assertEqual((cue["joint"], cue["sign"], cue["source"]), (1, -1, 54))
        frames = cue["samples"]
        self.assertEqual(frames[58:63], [52, 53, 54, 55, 56])
        self.assertTrue(np.all(np.diff(frames) > 0))
        self.assertEqual((frames[0], frames[-1]), (0, 119))

    def test_unreachable_accent_is_not_fabricated(self):
        z = np.zeros((120, 2))
        z[12, 0] = 1
        with self.assertRaisesRegex(ValueError, "no reachable"):
            ch.fit_accent(z, 60, prominence=.1)
        for target in (0, 118, 60.1):
            with self.assertRaises(ValueError):
                ch.fit_accent(z, target, prominence=.1)

    def test_cast_change_cannot_reuse_a_window(self):
        cost = [[0, 3, 5], [np.inf, 0, np.inf]]
        self.assertEqual(ch.arrange_distinct_windows(cost, np.zeros((3, 3)), [5, 5, 8]),
                         [2, 1])

    def test_distinct_matches_brute_force(self):
        import itertools

        windows = [0, 0, 1, 2, 3]
        rng = np.random.default_rng(81)
        for length in range(1, 5):
            costs = rng.random((length, 5))
            joins = rng.random((5, 5))
            joins[2, 3] = np.inf
            def score(seq):
                return (sum(costs[i, x] for i, x in enumerate(seq))
                        + sum(joins[a, b] for a, b in zip(seq, seq[1:])))
            expected = min((v for v in itertools.permutations(range(5), length)
                            if len({windows[j] for j in v}) == length), key=score)
            self.assertEqual(ch.arrange_distinct_windows(costs, joins, windows),
                             list(expected))

    def test_distinct_rejects_bad_or_unreachable_windows(self):
        for windows in ([1, 1], [1, True], [-1, 1], [0]):
            with self.assertRaises(ValueError):
                ch.arrange_distinct_windows(np.ones((2, 2)), np.zeros((2, 2)), windows)
        for val in [np.inf, np.nan, -1]:
            with self.assertRaises(ValueError):
                ch.arrange_distinct_windows([[1, 2], [2, 1]], np.full((2, 2), val), [0, 1])

    def test_whole_cast_looks_ahead_across_unequal_slots(self):
        costs = [[0, 1], [0, 2, 3], [0]]
        edges = [[[0, 10, 10], [9, 1, 2]], [[np.inf], [5], [0]]]
        self.assertEqual(ch.plan_transitions(costs, edges), [1, 2, 0])
        self.assertEqual(ch.plan_transitions(costs, edges, locks={1: 1}), [1, 1, 0])
        self.assertEqual(ch.plan_transitions([[1, 1]], []), [0])

    def test_rejected_transition_cannot_be_forced(self):
        costs = np.array([[0., 1.], [1., 0.]])
        joins = [np.diag([np.inf, np.inf])]
        with self.assertRaisesRegex(ValueError, "no compatible"):
            ch.plan_transitions(costs, joins, locks={0: 0, 1: 0})
        self.assertEqual(ch.plan_transitions(costs, joins), [0, 1])
        np.testing.assert_array_equal(costs, [[0, 1], [1, 0]])

    def test_join_cost_validation(self):
        for slots, joins in (([], []), ([[]], []), ([[1], [2]], []),
                             ([[1], [1]], [[[-1]]]), ([[1], [2]], [[[0, 0]]]),
                             ([[1], [1]], [[[np.nan]]]), ([[np.nan]], [])):
            with self.assertRaises(ValueError):
                ch.plan_transitions(slots, joins)
        for lock in ({0: True}, {False: 0}, {1: 0}, {0: -1}, []):
            with self.assertRaises(ValueError):
                ch.plan_transitions([[0]], [], locks=lock)

    def test_roles_preserve_only_feasible_join(self):
        self.assertEqual(ch.assign_roles([[0, 2, 3], [1, np.inf, np.inf]]), [1, 0])
        self.assertEqual(ch.assign_roles([[1, 2], [1, 20]]), [1, 0])

    def test_role_locks_do_not_change_input(self):
        costs = np.array([[0., 2.], [1., 0.]])
        self.assertEqual(ch.assign_roles(costs, locks={0: 1}), [1, 0])
        self.assertEqual(ch.assign_roles(costs), [0, 1])

    def test_roles_reject_invalid_or_infeasible_cast(self):
        for costs in ([], [[1], [1]], [[-1]], [[np.nan]], [[np.inf]]):
            with self.assertRaises(ValueError):
                ch.assign_roles(costs)
        for locks in ({0: 0, 1: 0}, {0: 1}, {0: -1}, {True: 1}, {0: 2}, []):
            with self.assertRaises(ValueError):
                ch.assign_roles([[0, np.inf], [1, 0]], locks=locks)

    def test_fixed_formation_matches_dense_solution(self):
        rng = np.random.default_rng(92)
        for size in (3, 4, 5, 335):
            root = rng.normal(size=(size, 2))
            shoes = np.zeros((size, 2, 1, 3))
            shoes[:, :, 0, :2] = rng.normal(size=(size, 1, 2))
            actual = ch.stabilize_steps(shoes, clearance=.02, root_xy=root,
                                        smoothing=.8, drift=.03)
            d = np.diff(np.eye(size), axis=0)[:, 1:-1]
            e = np.diff(d, axis=0)
            a = np.vstack([d, np.sqrt(.8) * e, np.sqrt(.03) * np.eye(size - 2)])
            b = np.vstack([-np.diff(shoes[:, 0, 0, :2], axis=0),
                           -np.sqrt(.8) * np.diff(root, n=2, axis=0),
                           np.zeros((size - 2, 2))])
            np.testing.assert_allclose(actual[1:-1], np.linalg.lstsq(a, b, rcond=None)[0],
                                       atol=1e-10)
            np.testing.assert_array_equal(actual[[0, -1]], 0.)

    def test_fixed_formation_rejects_bad_track(self):
        shoes = np.zeros((5, 2, 1, 3))
        for root, penalty in [(np.zeros((4, 2)), 0), (np.full((5, 2), np.nan), 1),
                              (np.zeros((5, 2)), -1), (np.zeros((5, 2)), np.inf)]:
            with self.assertRaises(ValueError):
                ch.stabilize_steps(shoes, clearance=.03, root_xy=root, drift=penalty)

    def test_steps_follow_grounded_foot_and_preserve_input(self):
        shoes = np.zeros((6, 2, 3, 3))
        shoes[:, 0, :, :2] = np.arange(6)[:, None, None] * [.03, -.01]
        shoes[:, 1, :, 2] = .2
        before = shoes.copy()
        offset = ch.stabilize_steps(shoes, clearance=.02)
        np.testing.assert_allclose(offset, -shoes[:, 0, 0, :2])
        np.testing.assert_array_equal(before, shoes)

    def test_steps_balance_double_support_and_smooth_switch(self):
        shoes = np.zeros((5, 2, 1, 3))
        shoes[:, :, 0, 0] = np.arange(5)[:, None] * [.1, -.1]
        np.testing.assert_allclose(ch.stabilize_steps(shoes, clearance=.03), 0.)
        shoes[:2, 1, :, 2] = shoes[3:, 0, :, 2] = .1
        raw = ch.stabilize_steps(shoes, clearance=.03, smoothing=0)
        np.testing.assert_allclose(raw[:, 0], [0, -.1, -.2, -.1, 0], atol=1e-12)
        smooth = ch.stabilize_steps(shoes, clearance=.03)
        self.assertLess(abs(np.diff(smooth, n=2, axis=0)).max(), .2)

    def test_steps_reject_airborne_switch_and_invalid_data(self):
        shoes = np.zeros((3, 2, 1, 3))
        for key, value in [('clearance', 0), ('smoothing', -1)]:
            with self.assertRaises(ValueError):
                ch.stabilize_steps(shoes, **{'clearance': .02, key: value})
        for bad in [shoes[:2], shoes[:, :1], shoes * np.nan, shoes - .1]:
            with self.assertRaises(ValueError):
                ch.stabilize_steps(bad, clearance=.02)
        shoes[0, 0, :, 2] = shoes[1, 1, :, 2] = .1
        with self.assertRaises(ValueError):
            ch.stabilize_steps(shoes, clearance=.02)

    def test_floor_lock_keeps_arm_lengths_and_supports(self):
        shift = np.linspace(-.05, .05, 7)[:, None] * np.array([1., 0., .1])
        arms = np.tile([[0., 0., .5], [.1, 0., .25], [0., 0., 0.]], (7, 2, 1, 1))
        arms[:, 1, :, 1] += .4
        arms += shift[:, None, None]
        source = arms.copy()
        delta, result = ch.lock_floor_support(shift, arms)
        np.testing.assert_array_equal(arms, source)
        np.testing.assert_allclose(shift + delta, 0, atol=1e-9)
        np.testing.assert_allclose(np.ptp(result[:, :, 2], axis=0), 0, atol=1e-9)
        np.testing.assert_allclose(result[:, :, 0], arms[:, :, 0] + delta[:, None])
        np.testing.assert_allclose(np.linalg.norm(np.diff(result, axis=2), axis=-1),
                                   np.linalg.norm(np.diff(arms, axis=2), axis=-1))

    def test_floor_lock_rejects_unreachable_and_degenerate_tracks(self):
        knee = np.zeros((4, 3))
        arms = np.tile([[0., 0., .5], [.1, 0., .25], [0., 0., 0.]], (4, 2, 1, 1))
        arms[0] += [2., 0., 0.]
        with self.assertRaisesRegex(ValueError, "reachable"):
            ch.lock_floor_support(knee, arms)
        arms[0] = arms[1]
        arms[0, 0, 0, 2] += .4
        with self.assertRaisesRegex(ValueError, "rigid"):
            ch.lock_floor_support(knee, arms)
        knee[0, 0] = np.nan
        with self.assertRaisesRegex(ValueError, "finite"):
            ch.lock_floor_support(knee, arms)

    def test_floor_relay_finds_free_leg_and_preserves_sources(self):
        legs = np.tile([1., 0., 0., 0.], (21, 2, 3, 1))
        legs[6:15, 0, 0] = [.8, .6, 0., 0.]
        legs[6:15, 1, 0] = [.8, 0., .6, 0.]
        original = legs.copy()
        lift = np.zeros((21, 2))
        lift[6:15, 0] = .4
        rows = {i: dict(group=i, lift=lift if i == 0 else lift[:, ::-1],
                        wrist=np.zeros_like(lift), knee=np.zeros_like(lift), legs=legs)
                for i in (0, 1)}
        result = ch.floor_relay(rows, .2, 6, 3, 15, tolerance=.01)
        for i, row in result.items():
            self.assertEqual(row["side"], i)
            self.assertEqual(row["cues"][1:3], [[6, 6 + 3*i], [15, 15]])
            np.testing.assert_allclose(row["leg"][6 + 3*i], original[6, i])
        np.testing.assert_array_equal(legs, original)

    def test_floor_relay_rejects_ambiguous_support_or_missing_data(self):
        lift = np.zeros((12, 2))
        lift[4:8, 0] = .4
        row = dict(group=0, lift=lift, wrist=np.zeros_like(lift), knee=lift,
                   legs=np.tile([1., 0., 0., 0.], (12, 2, 3, 1)))
        for bad in ({}, dict(row, knee=lift[:, ::-1]), dict(row, wrist=lift),
                    dict(row, lift=lift+lift[:, ::-1]), dict(row, lift=lift*0),
                    dict(row, lift=lift*np.nan), dict(row, legs=row["legs"][:-1])):
            with self.assertRaises(ValueError):
                ch.floor_relay({"A": bad}, .2, 4, 0, 8, tolerance=.01)

    def test_arm_relay_preserves_input_and_uses_short_arc(self):
        signal = [0] * 6 + [1] * 9 + [0] * 6
        arm = np.tile([1., 0., 0., 0.], (21, 3, 1))
        arm[6:15, 1] = [0.8, 0., 0.6, 0.]
        arm[1::2] *= -1
        original = arm.copy()
        rows = {k: dict(group=i, arm=arm, extension=signal) for i, k in enumerate("AB")}
        result = ch.arm_relay(rows, 1, 6, 3, 15)
        for name, start in (("A", 6), ("B", 9)):
            row = result[name]
            self.assertEqual(row["cues"], [[0, 0], [6, start], [15, 15], [20, 20]])
            np.testing.assert_allclose(row["arm"][start], original[6])
            np.testing.assert_allclose(row["arm"][15], -original[15])
            np.testing.assert_allclose(np.linalg.norm(row["arm"], axis=2), 1)
            self.assertTrue(np.all(row["arm"][:, :, 0] > 0))
        np.testing.assert_array_equal(arm, original)

    def test_arm_relay_rejects_invalid_tracks_and_unreachable_cues(self):
        arm = np.tile([1., 0., 0., 0.], (12, 3, 1))
        row = dict(group=0, arm=arm, extension=[0] * 4 + [1] * 4 + [0] * 4)
        for bad in ({}, dict(row, extension=[0, 1, 0] * 4),
                    dict(row, arm=arm[:-1]), dict(row, arm=arm[:, :2]),
                    dict(row, arm=arm * 0), dict(row, arm=arm * np.nan)):
            with self.assertRaises(ValueError):
                ch.arm_relay({"A": bad}, 1, 4, 0, 8)
        with self.assertRaises(ValueError):
            ch.arm_relay({"A": row}, 1, 1, 0, 8)

    def test_protected_wave_moves_the_entire_window_at_unit_speed(self):
        signal = [0] * 9 + [1, 3, 1] + [0] * 9
        rows = {k: {"x": i, "signal": signal} for i, k in enumerate("ABCD")}
        plans = ch.wave_plans(rows, 2, 2, 8, 4, protect=2)["candidates"]
        self.assertEqual(len(plans), 4)
        for plan in plans:
            self.assertEqual(plan["shift"], 8)
            for name, cues in plan["cues"].items():
                t = 8 + 4 * plan["groups"][name]
                frames = ch.canon_frames(cues, 20)
                self.assertEqual(frames[t-2:t+3], list(range(8, 13)))
                self.assertEqual((frames[0], frames[-1]), (0, 20))

    def test_protected_wave_rejects_cutoffs_ambiguity_and_mode_conflict(self):
        row = {"x": 0, "signal": [0] * 6 + [3] + [0] * 6}
        rows = {"a": row, "b": dict(row, x=1)}
        for guard in (0, True, 1.5, 5, 6):
            with self.assertRaises(ValueError):
                ch.wave_plans(rows, 2, 2, 5, 2, protect=guard)
        with self.assertRaises(ValueError):
            ch.wave_plans(rows, 2, 2, 5, 2, 10, protect=1)
        for signal in ([3] + [0] * 12, [3, 0, 3] + [0] * 10,
                       [0, 3, 0, 3] + [0] * 9):
            with self.assertRaises(ValueError):
                ch.wave_plans(dict(rows, b=dict(rows["b"], signal=signal)),
                              2, 2, 5, 2, protect=1)

    def test_wave_positions_and_ranking(self):
        early = [0, 1, 3, 1, 0, 0, 0, 1, 3, 1, 0]
        late = [0, 0, 0, 1, 3, 1, 0, 1, 3, 1, 0]
        rows = {str(i): {"x": i, "signal": early if abs(i) == 2 else late}
                for i in (1, -2, 2, -1)}
        plans = ch.wave_plans(rows, 2, 2, 2, 2, 8)["candidates"]
        self.assertEqual(plans[0]["style"], "edges")
        self.assertEqual(plans[0]["shift"], 0)
        self.assertEqual(plans[0]["max_speed_change"], 0)
        self.assertNotIn("group", rows["1"])
        self.assertEqual(plans[0]["groups"], {"-2": 0, "-1": 1, "1": 1, "2": 0})

    def test_wave_rejections(self):
        row = {"x": 0, "signal": [0, 1, 2, 3, 2, 1, 0, 1, 3, 1, 0]}
        rows = {"A": row, "B": dict(row, x=1)}
        out = ch.wave_plans(rows, 2, 2, 2, 2, 8)
        self.assertEqual(set(out["rejected"]), {"center", "edges"})
        with self.assertRaisesRegex(ValueError, "no feasible"):
            ch.wave_plans(rows, 2, 2, 2, 6, 8)
        for bad in (row, dict(row, group=1), dict(row, x=np.nan)):
            with self.assertRaises(ValueError):
                ch.wave_plans(dict(rows, B=bad), 2, 2, 2, 2, 8)

    def test_stagger_then_reunite(self):
        row = {"group": 0, "signal": [0, 1, 2, 3, 2, 1, 0, 1, 3, 1, 0]}
        tracks = {"A": row, "B": dict(row, group=1)}
        cues = ch.accent_cues(tracks, 2, 2, 2, 8)
        self.assertEqual(cues["A"], [[0, 0], [3, 2], [8, 8], [10, 10]])
        self.assertEqual(cues["B"], [[0, 0], [3, 4], [8, 8], [10, 10]])
        with self.assertRaises(ValueError):
            ch.accent_cues(tracks, 2, 2, 5, 8)

    def test_invalid_accents(self):
        for signal in (
            [], [0, 4, 0], [0, 4, 0, 4, 0, 4, 0], [3, 0, 4, 0, 4, 0],
            [0, 4, 0, 4, 0, 3], [0, 4, np.nan, 4, 0],
        ):
            with self.subTest(signal=signal), self.assertRaises(ValueError):
                ch.accent_cues({"A": {"group": 0, "signal": signal}}, 2, 1, 0, 3)

    def test_measured_reach_and_shared_release(self):
        tracks = {
            "A": {"group": 0, "z": [1] * 4 + [0.4] * 6 + [1] * 5},
            "B": {"group": 1, "z": [1] * 5 + [0.2] * 6 + [1] * 4},
        }
        cues = ch.reach_cues(tracks, 0.4, 4, 2, 10)
        self.assertEqual(cues["A"], [[0, 0], [4, 4], [10, 10], [14, 14]])
        self.assertEqual(cues["B"], [[0, 0], [5, 6], [11, 10], [14, 14]])
        with self.assertRaisesRegex(ValueError, "B:"):
            ch.reach_cues(tracks, 0.4, 4, 5, 10)
        with self.assertRaises(ValueError):
            ch.reach_cues({"B": tracks["B"]}, 0.4, 4, 2, 10)
        tracks["B"]["z"].pop()
        with self.assertRaisesRegex(ValueError, "equal-length"):
            ch.reach_cues(tracks, 0.4, 4, 2, 10)

    def test_incomplete_or_ambiguous_reach(self):
        for z in (
            [1, 0, 0, 1, 1, 1, 1],
            [1, 0, 0, 1, 0, 0, 1],
            [0, 0, 0, 1, 1, 1, 1],
            [1, 1, 1, 0, 0, 0, 0],
            [1, 0, float("nan"), 0, 1, 1, 1],
            [1, 0, None, 0, 1, 1, 1],
        ):
            with self.subTest(z=z), self.assertRaises(ValueError):
                ch.reach_cues({"A": {"group": 0, "z": z}}, 0.4, 1, 0, 4)

    def test_half_beat_and_return(self):
        cues = [[0, 0], [60, 60], [100, 110], [140, 150], [180, 180], [319, 319]]
        values = ch.canon_frames(cues, 319)
        self.assertEqual(len(values), 320)
        self.assertTrue(np.all(np.diff(values) > 0))
        self.assertEqual(values[:61], list(range(61)))
        self.assertEqual(values[110:151], list(range(100, 141)))
        self.assertEqual(values[180:], list(range(180, 320)))

    def test_canon_rejects_bad_cues(self):
        for middle in ([0, 3], [4, 0], [2, 8], [8, 2], [4.0, 4], [True, 2], [3]):
            with self.subTest(middle=middle), self.assertRaises(ValueError):
                ch.canon_frames([[0, 0], middle, [10, 10]], 10)
        for ends in (None, [], [[1, 1], [10, 10]], [[0, 0], [10, 11]]):
            with self.assertRaises(ValueError):
                ch.canon_frames(ends, 10)

    def setUp(self):
        self.grid = {
            "times": [0, 0.5, 1, 1.5],
            "strength": [0.4, 0.1, 0.5, 0.95],
            "seconds": 2,
            "audio_sha256": "f" * 64,
        }
        self.soft = {
            "id": "step",
            "energy": 0.1,
            "frames": [2, 17, 32],
            "track": "dance.glb",
            "sha256": "a" * 64,
            "use": "local-preview",
            "entry": "left",
            "exit": "left",
        }
        self.hard = dict(self.soft, id="reach", energy=0.95)
        self.lib = {"phrases": [self.soft, self.hard]}

    def test_decode_and_detect(self):
        from scipy.io.wavfile import write

        t = np.arange(24000) / 48000
        riff = np.sin(2 * np.pi * 65 * t) * np.exp(-15 * t)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "test.wav"
            write(path, 48000, np.int16(np.tile(riff, 12) * 22000))
            result = ch.analyze(ch.decode(path))
            self.assertEqual(len(result["times"]), 12)
            self.assertEqual(result["bpm"], 120)
            self.assertLess(
                np.max(abs(np.array(result["times"]) - np.arange(12) * 0.5)), 0.05
            )

    def test_fast_beats_are_not_rounded_to_one_analysis_bin(self):
        t = np.arange(20000) / 48000
        riff = np.sin(2 * np.pi * 65 * t) * np.exp(-15 * t)
        result = ch.analyze(np.tile(riff, 39))
        self.assertEqual(len(result["times"]), 39)
        self.assertEqual(result["bpm"], 144)

    def test_silence_and_short(self):
        for sig in [np.zeros(96000), np.ones(100)]:
            for tempo in [None, 120]:
                with self.assertRaises(ValueError):
                    ch.analyze(sig, tempo)

    def test_manual(self):
        sig = np.ones(96000)
        self.assertEqual(ch.analyze(sig, 120, 0.25)["times"], [0.25, 0.75, 1.25, 1.75])
        for bpm, offset in [(None, 0.2), (0, 0), (120, -1), (120, 1.7)]:
            with self.assertRaises(ValueError):
                ch.analyze(sig, bpm, offset)

    def test_reject_bad_grid(self):
        for patch in [
            {"times": [0, 0.5, 0.5, 1]},
            {"times": [0, 0.5, 1, 2]},
            {"times": [0, float("nan"), 1, 1.5]},
            {"strength": [1]},
            {"strength": [0, 1, 1, 2]},
            {"audio_sha256": ""},
        ]:
            with self.assertRaises(ValueError):
                ch.arrange(dict(self.grid, **patch), self.lib)

    def test_energy_and_lock(self):
        ids = lambda p: [i["id"] for i in p["phrases"]]
        self.assertEqual(ids(ch.arrange(self.grid, self.lib)), ["step", "reach"])
        self.assertEqual(
            ids(ch.arrange(self.grid, self.lib, {"1": "reach", "2": "step"})),
            ["reach", "step"],
        )
        for bad in [{"3": "step"}, {"1": "bad"}, [], {"0": "step"}]:
            with self.assertRaises((TypeError, ValueError)):
                ch.arrange(self.grid, self.lib, bad)

    def test_ending(self):
        self.soft["ending"] = True
        with self.assertRaises(ValueError):
            ch.arrange(self.grid, self.lib, {"1": "step"})
        self.assertEqual(
            ch.arrange(self.grid, self.lib, {"2": "step"})["phrases"][1]["id"], "step"
        )

    def test_contact(self):
        self.hard["entry"] = "right"
        with self.assertRaises(ValueError):
            ch.arrange(self.grid, self.lib, {"1": "step", "2": "reach"})
        self.soft["exit"] = "both"
        ch.arrange(self.grid, self.lib, {"1": "step", "2": "reach"})

    def test_rate(self):
        for rate in [float("nan"), float("inf"), 0, 0.75]:
            self.soft["max_rate"] = rate
            with self.assertRaises(ValueError):
                ch.arrange(self.grid, self.lib, {"1": "step"})

    def test_source(self):
        for patch in [
            {"use": "unknown"},
            {"sha256": "bad"},
            {"track": "../bad.glb"},
            {"frames": [1, 1, 2]},
            {"ending": "yes"},
        ]:
            with self.assertRaises(ValueError):
                ch.arrange(self.grid, {"phrases": [dict(self.soft, **patch)]})
        with self.assertRaises(ValueError):
            ch.clips({"phrases": [self.soft, self.soft]})

    def test_variable_odd(self):
        grid = dict(
            self.grid, times=[0, 0.6, 1.2, 1.7, 2.2], strength=[0.5] * 5, seconds=2.7
        )
        p = ch.arrange(grid, self.lib)
        self.assertEqual(
            [s["target"] for s in p["phrases"]], [[0, 18, 36], [36, 51, 66]]
        )
        self.assertEqual((p["unused_beats"], p["frames"]), (1, 81))

    def test_count_grid_and_leads(self):
        self.soft["lead"], self.hard["lead"] = "left", "right"
        grid = ch.count_grid(100, [0.95, 0.1], ["left", "right"])
        plan = ch.arrange(grid, self.lib)
        self.assertEqual(plan["frames"], 72)
        self.assertNotIn("audio_sha256", plan)
        self.assertEqual([s["id"] for s in plan["phrases"]], ["step", "reach"])
        with self.assertRaisesRegex(ValueError, "phrase 1"):
            ch.arrange(grid, self.lib, {"1": "reach"})
        del self.soft["lead"]
        with self.assertRaisesRegex(ValueError, "phrase 1"):
            ch.arrange(grid, self.lib)

    def test_count_validation(self):
        grid = ch.count_grid(120, [0.2, 0.5])
        for patch in [
            {"audio_sha256": "a" * 64}, {"seconds": 3}, {"bpm": 200},
            {"leads": ["any"]}, {"leads": ["x", "any"]},
        ]:
            with self.assertRaises(ValueError):
                ch.validate_grid(dict(grid, **patch))
        for bpm, accents in [(201, [1]), (40, []), (100, [1.1]), (40, [0.2] * 61)]:
            with self.assertRaises(ValueError):
                ch.count_grid(bpm, accents)

    def test_change_one_phrase(self):
        grid = ch.count_grid(120, [0.1, 0.1, 0.1])
        previous = dict(ch.arrange(grid, self.lib), library_sha256="b" * 64)
        changed = ch.count_grid(120, [0.1, 0.95, 0.1])
        locks = ch.keep_other_phrases(previous, [2], changed, "b" * 64)
        next_plan = ch.arrange(changed, self.lib, locks)
        for i in (0, 2):
            self.assertEqual(previous["phrases"][i], next_plan["phrases"][i])
        self.assertEqual(next_plan["phrases"][1]["id"], "reach")
        for slots in ([], [1], [0], [4]):
            with self.assertRaises(ValueError):
                ch.keep_other_phrases(previous, slots, changed, "b" * 64)
        with self.assertRaises(ValueError):
            ch.keep_other_phrases(previous, [2], changed, "a" * 64)

    def test_sync_repeated_clip(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            old, new = root / "old", root / "new"
            grid = ch.count_grid(100, [0.1, 0.95, 0.1])
            ch.write_json(root / "grid", grid)
            for folder in (old, new):
                folder.mkdir()
                items = []
                for row in (self.soft, self.hard):
                    track = folder / (row["id"] + ".glb")
                    track.write_bytes(folder.name.encode() if row is self.soft else b"same")
                    items.append(dict(row, track=track.name, sha256=ch.digest(track)))
                ch.write_json(folder / "lib", {"phrases": items})
            plan = ch.arrange(grid, ch.read_json(old / "lib"))
            plan.update(grid_sha256=ch.digest(root / "grid"), library_sha256=ch.digest(old / "lib"))
            ch.write_json(old / "plan", plan)
            args = root / "grid", old / "lib", new / "lib", old / "plan"
            result = ch.sync_tracks(*args, [1, 3])
            self.assertEqual(result, dict(plan, library_sha256=ch.digest(new / "lib")))
            for slots in ([1], [1, 2, 3], [1, 3, 3]):
                with self.assertRaisesRegex(ValueError, "affect phrases"):
                    ch.sync_tracks(*args, slots)
            items[0]["actor"] = "other"
            ch.write_json(new / "other", {"phrases": items})
            with self.assertRaisesRegex(ValueError, "changed actor"):
                ch.sync_tracks(args[0], args[1], new / "other", args[3], [1, 3])
            (new / "step.glb").write_bytes(b"untracked")
            with self.assertRaisesRegex(ValueError, "revision mismatch"):
                ch.sync_tracks(*args, [1, 3])

    def test_output_preserved(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "grid.json"
            ch.write_json(path, self.grid)
            old = ch.digest(path)
            with self.assertRaises(FileExistsError):
                ch.write_json(path, self.lib)
            self.assertEqual(old, ch.digest(path))
            self.assertEqual(self.grid, ch.read_json(path))


if __name__ == "__main__":
    unittest.main()
