"""One visible panel session per plan: reuse, queue when busy, create only when none exists."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from verdantflare_agent_claude import backend, engine as engine_mod
from verdantflare_agent_claude.backend import open_new_panel
from verdantflare_agent_claude.engine import Engine
from verdantflare_agent_claude.errors import BridgeError
from verdantflare_agent_claude.schema import validate
from verdantflare_agent_claude.store import canonical


def live(sid, cwd, status="idle", started=10_000_000_000_000):
    return {"session_id": sid, "pid": 1, "cwd": cwd, "name": sid, "status": status, "entrypoint": "claude-vscode",
            "pipe_path": "pipe", "peer_token": "t" * 32, "panel_reachable": True, "updated_at": 0,
            "started_at": started, "meta_path": "meta"}


class PlanSessionEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.work = root / "work"
        self.work.mkdir()
        self.cwd = canonical(self.work)
        self.engine = Engine({"database": str(root / "state.sqlite3"), "claude_dir": str(root / "claude"),
                              "allowed_roots": ["*"]})
        self.panels: dict[str, dict] = {}
        self.created = 0

        def fake_open(**_kwargs):
            self.created += 1
            sid = f"auto-{self.created}"
            self.panels[sid] = live(sid, self.cwd)
            return self.panels[sid]

        self.open_patch = patch.object(engine_mod, "open_new_panel", side_effect=fake_open)
        patches = [
            patch.object(engine_mod, "find_live_panel_sessions", lambda _d: dict(self.panels)),
            self.open_patch,
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.temp.cleanup()

    def start(self, request, plan="plan-a", **extra):
        args = {"request_id": request, "mode": "panel", "cwd": str(self.work), "prompt": "do it", "plan_key": plan, **extra}
        return asyncio.run(self.engine.call("claude_task_start", args))

    def session(self, task_id):
        return self.engine.store.task(task_id)["thread_id"]

    def events(self, task_id):
        return [e["kind"] for e in self.engine.store.events(task_id, 0, 100)["events"]]

    def finish(self, task_id):
        task = self.engine.store.task(task_id)
        self.engine.store.transition(task_id, task["owner"], "running", turn_id="turn-1")
        self.engine.store.transition(task_id, task["owner"], "completed", result={"answer": "ok"})

    def started(self, request, **extra):
        return self.start(request, **extra)

    def test_first_dispatch_creates_then_plan_reuses_and_queues(self):
        first = self.start("r1")
        self.assertEqual(("auto_created", "auto-1"), (first["panel_origin"], first["session_id"]))
        second = self.start("r2")
        self.assertEqual(("auto_reused", "auto-1"), (second["panel_origin"], second["session_id"]))
        self.assertIn("deferred", self.events(second["task_id"]))
        self.assertEqual([], self.engine.store.promote_deferred(lambda _sid: True))
        self.finish(first["task_id"])
        self.assertEqual([second["task_id"]], self.engine.store.promote_deferred(lambda _sid: True))
        self.assertEqual(1, self.created)

    def test_busy_panel_defers_even_without_lease(self):
        first = self.started("r1")
        self.finish(first["task_id"])
        self.panels["auto-1"]["status"] = "busy"
        second = self.start("r2")
        self.assertIn("deferred", self.events(second["task_id"]))
        self.assertEqual([], self.engine.store.promote_deferred(lambda _sid: False))
        self.assertEqual([second["task_id"]], self.engine.store.promote_deferred(lambda _sid: True))

    def test_other_plan_and_lane_get_their_own_session(self):
        self.started("r1")
        other = self.started("r2", plan="plan-b")
        lane = self.started("r3", lane="review-b")
        self.assertEqual({"auto-2", "auto-3"}, {self.session(other["task_id"]), self.session(lane["task_id"])})
        self.assertEqual(3, self.created)

    def test_only_closed_session_is_replaced(self):
        first = self.started("r1")
        self.finish(first["task_id"])
        del self.panels["auto-1"]
        second = self.started("r2")
        self.assertEqual("auto-2", self.session(second["task_id"]))
        states = {r["session_id"]: r["state"] for r in self.engine.store.all_plan_sessions()}
        self.assertEqual({"auto-1": "closed", "auto-2": "active"}, states)

    def test_user_talking_in_session_keeps_it_in_use(self):
        first = self.started("r1")
        self.finish(first["task_id"])
        self.panels["auto-1"]["status"] = "busy"  # the user is talking in the plan's panel
        second = self.start("r2")
        self.assertEqual(("auto-1", "auto_reused"), (second["session_id"], second["panel_origin"]))
        self.assertIn("deferred", self.events(second["task_id"]))
        self.assertEqual(1, self.created)

    def test_replay_does_not_open_another_panel(self):
        first = self.started("r1")
        again = self.start("r1")
        self.assertEqual(first["task_id"], again["task_id"])
        self.assertEqual(1, self.created)

    def test_create_failure_does_not_fall_back(self):
        self.open_patch.stop()
        with patch.object(engine_mod, "open_new_panel", side_effect=BridgeError("PANEL_CREATE_TIMEOUT", "x", retryable=True)):
            with self.assertRaises(BridgeError) as caught:
                self.start("r1")
        self.open_patch.start()
        self.assertEqual("PANEL_CREATE_TIMEOUT", caught.exception.code)
        self.assertEqual([], self.engine.store.all_plan_sessions())

    def test_designated_session_is_registered_for_the_plan(self):
        self.panels["mine"] = live("mine", self.cwd)
        first = self.start("r1", session_id="mine")
        self.assertEqual("designated", first["panel_origin"])
        self.finish(first["task_id"])
        second = self.start("r2")
        self.assertEqual(("mine", "auto_reused"), (second["session_id"], second["panel_origin"]))
        self.assertEqual(0, self.created)


class PlanSchemaTests(unittest.TestCase):
    def base(self, **extra):
        return {"request_id": "r", "mode": "panel", "cwd": "C:/w", "prompt": "p", **extra}

    def assert_invalid(self, args):
        with self.assertRaises(BridgeError) as caught:
            validate("claude_task_start", args)
        self.assertEqual("INVALID_ARGUMENT", caught.exception.code)

    def test_rules(self):
        self.assert_invalid(self.base())
        self.assert_invalid(self.base(lane="main", session_id="s"))
        self.assert_invalid(self.base(mode="managed", plan_key="p"))
        self.assert_invalid(self.base(plan_key="p", lane="Bad Lane"))
        self.assertEqual("p", validate("claude_task_start", self.base(plan_key="p"))["plan_key"])


class BackendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def transcript(self, *records):
        path = self.root / "s.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
        return path

    def test_open_new_panel_attribution(self):
        cwd = str(self.root)
        old = live("old", cwd, started=0)
        states = [{"old": old}, {"old": old, "new": live("new", cwd)}]
        with patch.object(backend, "find_live_panel_sessions", side_effect=lambda _d: states.pop(0) if len(states) > 1 else states[0]), \
                patch.object(backend, "_trigger_panel_uri"):
            self.assertEqual("new", open_new_panel(claude_dir=self.root, cwd=cwd, vscode_cli=None, timeout=5)["session_id"])
        elsewhere = [{"old": old}, {"old": old, "x": live("x", str(self.root / "other"))}]
        with patch.object(backend, "find_live_panel_sessions", side_effect=lambda _d: elsewhere.pop(0) if len(elsewhere) > 1 else elsewhere[0]), \
                patch.object(backend, "_trigger_panel_uri"):
            with self.assertRaises(BridgeError) as caught:
                open_new_panel(claude_dir=self.root, cwd=cwd, vscode_cli=None, timeout=5)
        self.assertEqual("PANEL_WINDOW_MISMATCH", caught.exception.code)
        with patch.object(backend, "find_live_panel_sessions", return_value={"old": old}), \
                patch.object(backend, "_trigger_panel_uri"):
            with self.assertRaises(BridgeError) as caught:
                open_new_panel(claude_dir=self.root, cwd=cwd, vscode_cli=None, timeout=1)
        self.assertEqual("PANEL_CREATE_TIMEOUT", caught.exception.code)


if __name__ == "__main__":
    unittest.main()
