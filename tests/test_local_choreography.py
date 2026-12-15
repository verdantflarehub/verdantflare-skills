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
