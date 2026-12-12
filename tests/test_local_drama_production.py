"""Local production protocol, recovery and multi-episode role handoffs over real stdio."""
import asyncio
from contextlib import AsyncExitStack
from functools import wraps
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/verdantflare-director-drama/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    from local_production_client import call, connect
except ImportError:
    connect = None

DIRECTOR = "verdantflare-director-drama"
STORY = "verdantflare-crew-story"
EDIT = "verdantflare-crew-editing"


def local_project(method):
    @wraps(method)
    async def run(self):
        with tempfile.TemporaryDirectory() as temporary:
            self.root = Path(temporary)
            async with AsyncExitStack() as self.stack:
                self.director = await self.client("director")
                await method(self)
    return run


@unittest.skipIf(connect is None, "Install the local production MCP requirements")
class Production(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ffmpeg = os.environ.get("VF_TEST_FFMPEG") or shutil.which("ffmpeg")
        self.probe = os.environ.get("VF_TEST_FFPROBE") or shutil.which("ffprobe")

    async def client(self, session):
        return await self.stack.enter_async_context(connect(self.root, session, self.probe))

    def video(self):
        if not self.ffmpeg or not self.probe:
            self.skipTest("ffmpeg/ffprobe needed for playable delivery tests")
        subprocess.run([self.ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                        "-s", "96x64", "-r", "12", "-i", "pipe:0", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        str(self.root / "clip.mp4")], input=bytes(96 * 64 * 3 * 6), check=True)

    async def initialize(self):
        params = dict(brief="  两集共用原始设定。\n各自观看。", team={DIRECTOR: "director", STORY: "writer", EDIT: "editor"},
                      steps=[dict(key="script", role=STORY, outcome="剧本", checkpoint="只确认这版剧本"),
                             dict(key="a", role=EDIT, outcome="第一集", episode="一", needs=["script"]),
                             dict(key="b", role=EDIT, outcome="独立第二集", episode="二")],
                      deliveries={"一": "a", "二": "b"}, viewing_batches=[["一"], ["二"]], attachments=["brief.txt"])
        (self.root / "brief.txt").write_text("原始材料", encoding="utf-8")
        await call(self.director, "production_open", params)
        return params

    async def candidate(self, client, key, files, body=None):
        claim = await call(client, "production_claim", {"step": key})
        submission = dict(step=key, ticket=claim["ticket"], body=body or {"outcome": key},
                          files=files, qc="检查本版成果与输入")
        result = await call(client, "production_submit", submission)
        self.assertEqual(result, await call(client, "production_submit", submission))
        return result["version"], claim

    async def select(self, step, version):
        return await call(self.director, "production_select", dict(step=step, version=version, reason="符合此步骤的验收样例"))

    @local_project
    async def test_checkpoint_restart_revision_and_episode_readback(self):
        self.video()
        params = await self.initialize()
        writer, editor = await self.client("writer"), await self.client("editor")
        first, claim = await self.candidate(writer, "script", [])
        self.assertEqual(claim["brief"], params["brief"])
        original = self.root / claim["attachments"][0]["path"]
        (self.root / "brief.txt").write_text("用户区文件改动")
        self.assertEqual(original.read_text(), "原始材料")
        self.assertFalse((await self.select("script", first))["released"])
        with self.assertRaisesRegex(ValueError, "Waiting for"):
            await call(editor, "production_claim", dict(step="a"))
        second, _ = await self.candidate(editor, "b", ["clip.mp4"])
        await self.select("b", second)
        state = await call(self.director, "production_state", {})
        self.assertFalse(state["complete"])
        self.assertEqual(state["ready_batches"], [["二"]])
        self.assertEqual(state["steps"]["script"]["state"], "awaiting_creator")
        # Synthetic creator reply exists only in this temporary test project.
        confirm = dict(step="script", version=first, creator_message="测试夹具：通过这一版")
        await call(self.director, "production_confirm", confirm)
        await call(self.director, "production_confirm", confirm)
        async with connect(self.root, "editor", self.probe) as restarted:
            c = await call(restarted, "production_claim", dict(step="a"))
            await call(restarted, "production_job", dict(step="a", ticket=c["ticket"], job="fixture-job-1"))
        restored = await call(editor, "production_claim", dict(step="a"))
        self.assertEqual((restored["ticket"], restored["job"]), (c["ticket"], "fixture-job-1"))
        self.assertEqual(restored["inputs"]["script"]["id"], first)
        third, _ = await self.candidate(editor, "a", ["clip.mp4"])
        await self.select("a", third)
        delivery = await call(self.director, "production_delivery", dict(episode="一"))
        self.assertEqual(set(delivery["results"]), {str(first), str(third)})
        self.assertTrue((await call(self.director, "production_state", {}))["complete"])
        reply = await call(self.director, "production_revise", dict(step="script", generation=1, feedback="仅修改第一集"))
        self.assertEqual(reply["affected"], ["a", "script"])
        with self.assertRaisesRegex(ValueError, "Stale"):
            await call(editor, "production_submit", dict(step="a", ticket=c["ticket"], body={"late": True}, qc="late", files=[]))
        revised, _ = await self.candidate(writer, "script", [], {"outcome": "新版"})
        await self.select("script", revised)
        with self.assertRaisesRegex(ValueError, "checkpoint"):
            await call(self.director, "production_confirm", confirm)
        await call(self.director, "production_confirm", dict(confirm, version=revised))
        new_export, _ = await self.candidate(editor, "a", ["clip.mp4"])
        await self.select("a", new_export)
        delivery = await call(self.director, "production_delivery", dict(episode="一"))
        self.assertEqual(set(delivery["results"]), {str(revised), str(new_export)})
        self.assertEqual((await call(self.director, "production_delivery", dict(episode="二")))["version"], second)
        self.assertEqual((await call(self.director, "production_read", dict(version=third)))["inputs"], {"script": first})
        file = self.root / delivery["results"][str(new_export)]["files"][0]["path"]
        file.write_bytes(b"corrupted")
        broken = await call(self.director, "production_state", {})
        self.assertFalse(broken["complete"])
        self.assertEqual(broken["steps"]["a"]["state"], "restore_media")
        with self.assertRaisesRegex(ValueError, "changed media"):
            await call(self.director, "production_delivery", dict(episode="一"))

    @local_project
    async def test_roster_plan_validation_and_payload_ownership(self):
        params = await self.initialize()
        writer = await self.client("writer")
        outsider = await self.client("unassigned")
        with self.assertRaisesRegex(ValueError, "outside"):
            await call(outsider, "production_state", {})
        with self.assertRaisesRegex(ValueError, "Wrong assigned"):
            await call(writer, "production_claim", dict(step="a"))
        update = {k: params[k] for k in ("team", "steps", "deliveries", "viewing_batches")}
        update.update(revision=1, reason="插入录音")
        await call(self.director, "production_plan", dict(update, steps=[*params["steps"],
                   dict(key="sound", role=EDIT, outcome="音轨", needs=["script"])]))
        with self.assertRaisesRegex(ValueError, "current plan"):
            await call(self.director, "production_plan", update)
        with self.assertRaisesRegex(ValueError, "cycle"):
            await call(self.director, "production_plan", dict(update, revision=2,
                       steps=[dict(params["steps"][0], needs=["a"]), *params["steps"][1:]]))
        await call(writer, "production_claim", dict(step="script"))
        with self.assertRaisesRegex(ValueError, "Reopen"):
            await call(self.director, "production_plan", dict(update, revision=2,
                       team={**params["team"], STORY: "replacement"}))
        one, two = await asyncio.gather(call(writer,"production_claim",dict(step="script")),
                                        call(writer,"production_claim",dict(step="script")))
        self.assertEqual(one["ticket"], two["ticket"])
        self.assertEqual((await call(self.director, "production_state", {}))["project"]["revision"], 2)

    @local_project
    async def test_full_roster_handoffs_over_mcp(self):
        self.video()
        roles = ["story","style","character","costume","set","props","storyboard","camera","lighting",
                 "movement","acting","shot","dialogue","sound","continuity","editing"]
        team = {DIRECTOR:"director", "verdantflare-director-episode":"episode",
                **{"verdantflare-crew-"+r:r for r in roles}}
        materials = {k:dict(kind=k,uses=["E1/cabin"]) for k in ("character","costume","set","props")}
        draft = await call(self.director,"production_draft",dict(team=team,scenes={"E1":["cabin"]},materials=materials))
        await call(self.director,"production_open",dict(brief="全组岗位交接协议回归",team=team,
                   viewing_batches=[["E1"]],**draft))
        clients = {"director":self.director}
        versions = {}
        for step in draft["steps"]:
            role = team[step["role"]]
            if role not in clients:
                clients[role] = await self.client(role)
            files = ["clip.mp4"] if step["key"] in draft["deliveries"].values() else []
            version, claim = await self.candidate(clients[role],step["key"],files,{"protocol_fixture":step["outcome"]})
            self.assertEqual({k:v["id"] for k,v in claim["inputs"].items()},
                             {k:versions[k] for k in step["needs"]})
            versions[step["key"]] = version
            await self.select(step["key"],version)
        self.assertEqual(set(clients),set(team.values()))
        opened = await call(self.director,"production_delivery",dict(episode="E1"))
        self.assertEqual({r["id"] for r in opened["results"].values()},set(versions.values()))

if __name__ == "__main__":
    unittest.main()
