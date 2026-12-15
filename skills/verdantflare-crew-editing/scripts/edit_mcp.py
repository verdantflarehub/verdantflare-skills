"""Single-project stdio MCP server. Run one editor per trusted workspace."""

import argparse
import datetime
import json
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

import edit_engine as engine
from mcp.server.fastmcp import FastMCP


class Project:
    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        self.store = self.root / "edits"
        self.store.mkdir(exist_ok=True)
        engine.check(self.store.resolve() == self.store, "invalid store")
        self.assets = self.store / "media"
        self.assets.mkdir(exist_ok=True)
        engine.check(self.assets.resolve() == self.assets, "invalid cache")
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(
            self.store / "history.sqlite", check_same_thread=False
        )
        self.db.execute("PRAGMA locking_mode=EXCLUSIVE")
        self.db.execute("BEGIN EXCLUSIVE")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS records(kind TEXT, id TEXT, data TEXT, PRIMARY KEY(kind,id))"
        )
        self.db.commit()
        for j in self.list_records("job"):
            if j["state"] in ("queued", "running"):
                self.save("job", j["id"], dict(j, state="interrupted"), True)

    def save(self, kind, key, data, update=False):
        with self.lock, self.db:
            try:
                if update:
                    self.db.execute(
                        "UPDATE records SET data=? WHERE kind=? AND id=?",
                        (json.dumps(data), kind, key),
                    )
                else:
                    self.db.execute(
                        "INSERT INTO records VALUES(?,?,?)",
                        (kind, key, json.dumps(data)),
                    )
            except sqlite3.IntegrityError:
                raise ValueError("revision already exists") from None
        return data

    def get(self, kind, key):
        with self.lock:
            row = self.db.execute(
                "SELECT data FROM records WHERE kind=? AND id=?", (kind, key)
            ).fetchone()
            engine.check(row, "unknown " + kind)
            return json.loads(row[0])

    def list_records(self, kind):
        with self.lock:
            return [
                json.loads(r[0])
                for r in self.db.execute(
                    "SELECT data FROM records WHERE kind=? ORDER BY rowid", (kind,)
                )
            ]

    def commit(
        self,
        document: str,
        parent: str | None = None,
        note: str | None = None,
        reason: str = "",
    ):
        """Save immutable YAML/JSON as a revision. Supply parent and reason for edits."""
        edit = engine.parse(document)
        t = edit.timeline
        key = f"{t.id}@{t.revision}"
        media = engine.prepare(self.root, edit)
        for take, meta in media.items():
            target = self.assets / (meta["sha256"] + Path(take).suffix.lower())
            if not target.exists():
                with tempfile.TemporaryDirectory(dir=self.store) as tmp:
                    staging = Path(tmp) / target.name
                    shutil.copyfile(engine.source(self.root, take), staging)
                    engine.check(
                        engine.digest(staging) == meta["sha256"],
                        "source changed while saving",
                    )
                    staging.replace(target)
            engine.check(
                engine.digest(target) == meta["sha256"], "invalid asset snapshot"
            )
        locked = []
        if parent:
            old = self.get("cut", parent)
            prev = engine.Edit.model_validate(old["composition"]).timeline
            engine.check(
                prev.id == t.id and t.revision > prev.revision and reason.strip(),
                "invalid parent or missing reason",
            )
            locked = old["locked"]
            if note:
                review = self.get("review", note)
                engine.check(
                    review["cut"] == parent and review["kind"] == "note", "wrong note"
                )
                locked = sorted(set(locked + review["locked"]))
            for track in locked:
                a = next(x for x in prev.audio if x.id == track)
                engine.check(
                    a in t.audio
                    and media[a.take] == old["media"][a.take]
                    and t.total_frames == prev.total_frames,
                    "locked audio changed",
                )
        else:
            engine.check(
                not note
                and not any(
                    r["composition"]["timeline"]["id"] == t.id
                    for r in self.list_records("cut")
                ),
                "missing parent",
            )
        return self.save(
            "cut",
            key,
            dict(
                id=key,
                composition=edit.model_dump(by_alias=True),
                media=media,
                parent=parent,
                note=note,
                reason=reason,
                locked=locked,
            ),
        )

    def status(self, job: str):
        """Return persistent render status."""
        return self.get("job", job)

    def cancel(self, job: str):
        """Stop a pending or active render."""
        with self.lock:
            j = self.status(job)
            if j["state"] in ("queued", "running"):
                return self.save("job", job, dict(j, state="cancelled"), True)
            return j

    def result(self, job: str):
        """Verify the completed output against its recorded hash."""
        j = self.status(job)
        engine.check(j["state"] == "done", "render not complete")
        engine.check(
            engine.digest(self.root / j["output"]) == j["sha256"], "output changed"
        )
        return j

    def render(self, cut: str, window: list[int] | None = None):
        """Queue full output or a half-open preview range in master frames."""
        snap = self.get("cut", cut)
        total = snap["composition"]["timeline"]["total_frames"]
        if window is None:
            window = [0, total]
        engine.check(
            len(window) == 2 and 0 <= window[0] < window[1] <= total, "invalid window"
        )
        job = uuid.uuid4().hex
        j = self.save("job", job, dict(id=job, state="queued", cut=cut, window=window))
        self.pool.submit(self.worker, job, snap)
        return j

    def worker(self, job, snap):
        with self.lock:
            j = self.status(job)
            if j["state"] != "queued":
                return
            self.save("job", job, dict(j, state="running"), True)
        out = self.store / (job + ".mp4")
        try:
            paths = {
                k: m["sha256"] + Path(k).suffix.lower()
                for k, m in snap["media"].items()
            }

            def verify_inputs():
                for k, m in snap["media"].items():
                    engine.check(
                        engine.digest(engine.source(self.store, paths[k]))
                        == m["sha256"],
                        "source changed",
                    )

            verify_inputs()
            edit = engine.Edit.model_validate(snap["composition"])
            for s in edit.selections.values():
                if s.take in paths:
                    s.take = paths[s.take]
            for a in edit.timeline.audio:
                a.take = paths[a.take]
            args = engine.compile_render(
                self.store, edit, snap["media"], j["window"], out
            )
            with subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            ) as proc:
                while True:
                    try:
                        _, err = proc.communicate(timeout=0.2)
                        break
                    except subprocess.TimeoutExpired:
                        if self.status(job)["state"] == "cancelled":
                            proc.kill()
                            proc.communicate()
                            return
            engine.check(
                proc.returncode == 0,
                "ffmpeg failed: "
                + err.decode(errors="replace").replace(str(self.root), "<project>")[
                    -400:
                ],
            )
            verify_inputs()
            count = subprocess.check_output(
                [
                    engine.PROBE,
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-count_frames",
                    "-show_entries",
                    "stream=nb_read_frames",
                    "-of",
                    "csv=p=0",
                    str(out),
                ],
                timeout=180,
            )
            engine.check(
                int(count) == j["window"][1] - j["window"][0],
                "output frame count mismatch",
            )
            result = dict(
                j, state="done", output="edits/" + out.name, sha256=engine.digest(out)
            )
        except Exception as exc:
            result = dict(
                j,
                state="failed",
                error=str(exc) if isinstance(exc, ValueError) else type(exc).__name__,
            )
        with self.lock:
            if self.status(job)["state"] == "running":
                self.save("job", job, result, True)

    def review(
        self,
        job: str,
        comment: str,
        scope: list[int],
        author: str,
        locked: list[str] | None = None,
        kind: Literal["note", "accept", "revise"] = "note",
    ):
        """Append a local annotation for a verified render. Scope uses master frames."""
        j = self.result(job)
        engine.check(
            len(scope) == 2
            and j["window"][0] <= scope[0] < scope[1] <= j["window"][1]
            and author.strip()
            and comment.strip(),
            "invalid review",
        )
        tracks = self.get("cut", j["cut"])["composition"]["timeline"]["audio"]
        engine.check(set(locked or []) <= {a["id"] for a in tracks}, "unknown lock")
        key = uuid.uuid4().hex
        return self.save(
            "review",
            key,
            dict(
                id=key,
                cut=j["cut"],
                job=job,
                kind=kind,
                scope=scope,
                author=author,
                created=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                comment=comment,
                locked=locked or [],
            ),
        )


def server(project):
    app = FastMCP("VerdantFlare Local Edit")

    @app.tool(name="edit.capabilities")
    def capabilities():
        """Local input schema and constraints."""
        return dict(
            schema=engine.Edit.model_json_schema(),
            fps=24,
            sample_rate=48000,
            formats=["mov", "mp4", "mkv", "wav", "flac"],
            effects=["fade_in", "fade_out", "cross_dissolve", "black", "cut"],
        )

    @app.tool(name="edit.inspect")
    def inspect(take: str):
        """Probe one project media filename."""
        return engine.inspect(project.root, take)

    @app.tool(name="edit.validate")
    def validate(document: str):
        """Check a YAML or JSON edit without saving it."""
        return engine.prepare(project.root, engine.parse(document))

    @app.tool(name="edit.timeline.get")
    def snapshot(cut: str):
        """Reopen an immutable composition by id@revision."""
        return project.get("cut", cut)

    @app.tool(name="edit.trace")
    def trace(cut: str, frame: int):
        """Map a master frame to its contributing source frames."""
        return engine.trace(
            engine.Edit.model_validate(snapshot(cut)["composition"]), frame
        )

    @app.tool(name="edit.compare")
    def compare(jobs: list[str]):
        """Return same-window deliverables and the revision changes."""
        engine.check(2 <= len(jobs) <= 4, "compare two to four previews")
        outputs = [project.result(j) for j in jobs]
        cuts = [snapshot(o["cut"]) for o in outputs]
        engine.check(
            all(o["window"] == outputs[0]["window"] for o in outputs)
            and len({c["composition"]["timeline"]["id"] for c in cuts}) == 1,
            "different windows or timelines",
        )
        return [
            dict(
                render=o,
                reason=c["reason"],
                clips=c["composition"]["timeline"]["tracks"][0]["clips"],
                transitions=c["composition"]["timeline"]["transitions"],
            )
            for c, o in zip(cuts, outputs)
        ]

    @app.tool(name="edit.history")
    def history(kind: Literal["cut", "job", "review"]):
        """List project revisions, jobs or review notes."""
        return project.list_records(kind)

    for name, fn in [
        ("timeline.revise", project.commit),
        ("render", project.render),
        ("status", project.status),
        ("cancel", project.cancel),
        ("result", project.result),
        ("review", project.review),
    ]:
        app.tool(name="edit." + name)(fn)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    server(Project(parser.parse_args().project)).run(transport="stdio")
