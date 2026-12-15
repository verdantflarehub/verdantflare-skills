"""Real FFmpeg integration using disposable synthetic fixtures."""

import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import edit_engine as e
from edit_mcp import Project, server


def doc(rev=1, enter=96, leave=120):
    return json.dumps(
        dict(
            timeline=dict(
                id="test",
                revision=rev,
                fps=[24, 1],
                total_frames=216,
                sample_rate=48000,
                tracks=[
                    dict(
                        id="V1",
                        clips=[
                            dict(id="a", selection="a", range=[0, leave]),
                            dict(id="b", selection="b", range=[enter, 216]),
                        ],
                    )
                ],
                transitions=[
                    {
                        "id": "t",
                        "type": "cross_dissolve",
                        "from": "a",
                        "to": "b",
                        "duration_frames": leave - enter,
                    }
                ]
                if leave > enter
                else [],
                audio=[
                    dict(id="A2", role="music", take="tone.wav", source=[0, 432000])
                ],
            ),
            selections=dict(
                a=dict(take="first.mp4", source=[8, leave + 8]),
                b=dict(take="second.mp4", source=[enter - 96, 120]),
            ),
        )
    )


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        media = root / "media"
        media.mkdir()
        for name, src in [
            ("first.mp4", "color=white:s=96x64:r=24:d=7"),
            ("second.mp4", "color=black:s=96x64:r=24:d=5"),
            ("tone.wav", "sine=frequency=500:sample_rate=48000:duration=9"),
        ]:
            subprocess.run(
                [e.FF, "-v", "error", "-f", "lavfi", "-i", src, str(media / name)],
                check=True,
            )
        cls.p = Project(root)
        cls.p.commit(doc())

    @classmethod
    def tearDownClass(cls):
        cls.p.pool.shutdown()
        cls.p.db.close()
        cls.tmp.cleanup()

    def run_job(self, key, window=None):
        j = self.p.render(key, window)
        for _ in range(200):
            j = self.p.status(j["id"])
            if j["state"] not in ("queued", "running"):
                break
            time.sleep(0.05)
        self.assertEqual(j["state"], "done", j)
        return self.p.result(j["id"])

    def decode(self, j, args):
        return subprocess.check_output(
            [e.FF, "-v", "error", "-i", str(self.p.root / j["output"]), *args, "pipe:1"]
        )

    def test_candidates(self):
        j = self.run_job("test@1")
        pixels = self.decode(
            j, ["-vf", "scale=1:1", "-pix_fmt", "gray", "-f", "rawvideo"]
        )
        self.assertEqual(len(pixels), 216)
        self.assertAlmostEqual(pixels[108], 128, delta=4)
        self.assertEqual([x["frame"] for x in e.trace(e.parse(doc()), 108)], [116, 12])

        def audio(j):
            return self.decode(j, ["-vn", "-f", "s16le"])

        note = self.p.review(j["id"], "hold half a second", [84, 144], "tester", ["A2"])
        for rev, leave in [(2, 132), (3, 138)]:
            c = self.p.commit(doc(rev, 108, leave), "test@1", note["id"], "hold")
            self.assertEqual(audio(j), audio(self.run_job(c["id"])))
        self.run_job("test@3", [84, 144])
        with self.assertRaisesRegex(ValueError, "locked"):
            self.p.commit(doc(4).replace("432000", "400000"), "test@2", reason="trim")

    def test_black(self):
        d = json.loads(doc(5, 120, 120))
        clips = d["timeline"]["tracks"][0]["clips"]
        clips[0]["effects"] = [dict(type="fade_out", range=[96, 120])]
        clips[1]["effects"] = [dict(type="fade_in", range=[0, 24])]
        self.run_job(self.p.commit(json.dumps(d), "test@1", reason="cut")["id"])
        d["timeline"]["revision"] = 6
        clips[1]["range"][0] += 6
        d["selections"]["b"]["source"][0] += 6
        clips.insert(1, dict(id="gap", black=True, range=[120, 126]))
        self.run_job(self.p.commit(json.dumps(d), "test@1", reason="black")["id"])

    def test_errors(self):
        for bad in [
            doc().replace("first.mp4", "../first.mp4"),
            doc().replace("cross_dissolve", "invalid"),
            doc().replace('duration_frames": 24', 'duration_frames": 9'),
            doc(7, 108, 166),
        ]:
            with self.assertRaises(ValueError):
                e.prepare(self.p.root, e.parse(bad))
        self.assertIsNotNone(server(self.p))
        j = self.p.render("test@1")
        self.assertEqual(self.p.cancel(j["id"])["state"], "cancelled")

    def test_snapshot_and_range(self):
        path = self.p.root / "media" / "first.mp4"
        backup = path.read_bytes()
        try:
            path.write_bytes(b"replacement")
            j = self.run_job("test@1", [84, 144])
            with self.assertRaises(ValueError):
                self.p.review(j["id"], "invalid", [80, 120], "tester")
            self.assertEqual(
                self.p.review(j["id"], "local", [90, 120], "tester", kind="accept")[
                    "cut"
                ],
                "test@1",
            )
        finally:
            path.write_bytes(backup)

    def test_stdio(self):
        import asyncio
        import os
        import sys

        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def run():
            with tempfile.TemporaryDirectory() as root:
                import shutil

                shutil.copytree(self.p.root / "media", Path(root) / "media")
                params = StdioServerParameters(
                    command=sys.executable,
                    args=[str(Path(__file__).with_name("edit_mcp.py")), root],
                    env={
                        k: os.environ[k]
                        for k in ("FFMPEG", "FFPROBE", "PYTHONPATH")
                        if k in os.environ
                    },
                )
                for attempt in range(2):
                    async with (
                        stdio_client(params) as streams,
                        ClientSession(*streams) as c,
                    ):
                        await c.initialize()

                        async def call(name, **kw):
                            r = await c.call_tool("edit." + name, kw)
                            self.assertFalse(r.isError, r.content)
                            return [json.loads(v.text) for v in r.content]

                        if not attempt:
                            self.assertEqual(len((await c.list_tools()).tools), 13)
                            await call("timeline.revise", document=doc())
                            (j,) = await call("render", cut="test@1", window=[84, 144])
                            for _ in range(100):
                                (status,) = await call("status", job=j["id"])
                                if status["state"] == "done":
                                    break
                                await asyncio.sleep(0.05)
                            await call(
                                "review",
                                job=j["id"],
                                author="tester",
                                comment="hold",
                                scope=[96, 120],
                            )
                        else:
                            (note,) = await call("history", kind="review")
                            self.assertEqual(note["job"], j["id"])
                            await call("result", job=j["id"])
                            await call(
                                "timeline.revise",
                                document=doc(2, 108, 132),
                                parent="test@1",
                                note=note["id"],
                                reason="hold",
                            )
                            (candidate,) = await call(
                                "render", cut="test@2", window=[84, 144]
                            )
                            for _ in range(100):
                                (status,) = await call("status", job=candidate["id"])
                                if status["state"] == "done":
                                    break
                                await asyncio.sleep(0.05)
                            comparison = await call(
                                "compare", jobs=[j["id"], candidate["id"]]
                            )
                            self.assertEqual(
                                [x["clips"][1]["range"][0] for x in comparison],
                                [96, 108],
                            )

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
