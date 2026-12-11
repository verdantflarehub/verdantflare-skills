"""Local, single-workstation short-drama production MCP (one database per project)."""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from graphlib import TopologicalSorter
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field

from local_production_workflow import draft_workflow

DIRECTOR = "verdantflare-director-drama"


class Step(BaseModel):
    key: str = Field(min_length=1)
    role: str
    outcome: str = Field(min_length=1)
    needs: list[str] = Field(default_factory=list)
    checkpoint: str = ""
    episode: str = ""
    scene: str = ""


class Material(BaseModel):
    kind: str
    uses: list[str]


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


SCHEMA = """
CREATE TABLE IF NOT EXISTS project (id INTEGER PRIMARY KEY CHECK(id=1), spec TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS step (
    key TEXT PRIMARY KEY, generation INTEGER NOT NULL DEFAULT 1, ticket TEXT UNIQUE,
    candidate INTEGER, selected INTEGER, released INTEGER NOT NULL DEFAULT 0, note TEXT DEFAULT '',
    job TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS result (
    id INTEGER PRIMARY KEY, step TEXT NOT NULL REFERENCES step(key), generation INTEGER NOT NULL,
    inputs TEXT NOT NULL, body TEXT NOT NULL, files TEXT NOT NULL, qc TEXT NOT NULL,
    UNIQUE(step,generation)
);
CREATE TABLE IF NOT EXISTS decision (
    id INTEGER PRIMARY KEY, step TEXT, version INTEGER, action TEXT, message TEXT
);
"""


def create_server(workspace, session, ffprobe="ffprobe"):
    root = Path(workspace).resolve()
    root.mkdir(parents=True, exist_ok=True)
    db_path = root / "production.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
    db.close()
    server = FastMCP("vf-local-production")

    @contextmanager
    def transaction(*, write=True):
        db = sqlite3.connect(db_path, timeout=20)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        finally:
            db.close()

    def project(db, director=False):
        row = db.execute("SELECT spec FROM project").fetchone()
        require(row, "Initialize this project first")
        spec = json.loads(row[0])
        require(session in spec["team"].values(), "Session outside this project")
        if director:
            require(session == spec["team"][DIRECTOR], "Director session required")
        return spec

    def details(db, spec, key):
        require(key in spec["steps"], "Unknown workflow step")
        return spec["steps"][key], db.execute("SELECT * FROM step WHERE key=?", (key,)).fetchone()

    def dependencies(db, definition):
        refs = {}
        missing = []
        for key in definition["needs"]:
            row = db.execute("SELECT selected,released FROM step WHERE key=?", (key,)).fetchone()
            if row["released"]:
                refs[key] = row["selected"]
            else:
                missing.append(key)
        return refs, missing

    def get_result(db, version):
        row = db.execute("SELECT * FROM result WHERE id=?", (version,)).fetchone()
        require(row, "Unknown result version")
        result = dict(row)
        for field in ("body", "inputs", "files"):
            result[field] = json.loads(result[field])
        verify_files(result["files"])
        return result

    def verify_files(files):
        for file in files:
            path = root / file["path"]
            require(path.is_file() and digest(path) == file["sha256"], "Missing or changed media: " + file["path"])

    def snapshot(path_string):
        path = (root / path_string).resolve()
        require(not Path(path_string).is_absolute() and path.is_relative_to(root), "Use a project-relative media path")
        require(path.is_file() and path.stat().st_size > 0 and path != db_path, "Expected a nonempty media file")
        folder = root / "objects"
        folder.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as out:
            tmp = Path(out.name)
        try:
            shutil.copyfile(path, tmp)
            checksum = digest(tmp)
            dest = folder / (checksum + path.suffix.lower())
            if not dest.exists() or digest(dest) != checksum:
                os.replace(tmp, dest)
            return {"path": dest.relative_to(root).as_posix(), "sha256": checksum}
        finally:
            tmp.unlink(missing_ok=True)

    def make_spec(brief, team, steps, deliveries, viewing_batches):
        require(brief.strip() and team.get(DIRECTOR) == session, "Director and original brief required")
        require(all(team.values()) and len(set(team.values())) == len(team), "Each role needs its own session")
        mapping = {s.key: s.model_dump() for s in steps}
        require(len(mapping) == len(steps) and deliveries, "Unique step keys and at least one delivery required")
        for s in steps:
            require(s.role in team and set(s.needs) <= mapping.keys(), "Unknown role or prerequisite: " + s.key)
        tuple(TopologicalSorter({s.key: s.needs for s in steps}).static_order())
        for episode, key in deliveries.items():
            require(episode and key in mapping and mapping[key]["episode"] == episode, "Delivery episode mismatch")
        episodes = [ep for batch in viewing_batches for ep in batch]
        require(all(viewing_batches) and sorted(episodes) == sorted(deliveries), "Each commissioned episode needs a viewing batch")
        return dict(brief=brief, team=team, steps=mapping, deliveries=deliveries, viewing_batches=viewing_batches)

    @server.tool()
    def production_draft(team: dict[str, str], scenes: dict[str, list[str]],
                         materials: dict[str, Material]) -> dict:
        """Draft a shoot plan from recruited sessions, episode/scene IDs and actual material uses. Edit before open or plan."""
        require(team.get(DIRECTOR) == session, "Director session required")
        draft = draft_workflow(team, scenes, materials)
        make_spec("draft", team, [Step(**row) for row in draft["steps"]],
                  draft["deliveries"], [list(scenes)])
        return draft

    @server.tool()
    def production_open(brief: str, team: dict[str, str], steps: list[Step],
                        deliveries: dict[str, str], viewing_batches: list[list[str]],
                        attachments: list[str] | None = None) -> dict:
        """Director creates an immutable brief, role/session roster and dependency graph. Deliveries map episode to its final media step."""
        spec = make_spec(brief, team, steps, deliveries, viewing_batches)
        mapping = spec["steps"]
        with transaction() as db:
            if attachments:
                spec["attachments"] = [dict(name=path, **snapshot(path)) for path in attachments]
            existing = db.execute("SELECT spec FROM project").fetchone()
            if existing:
                require(json.loads(existing[0]) == spec, "Project already exists; recover original with production_state")
            else:
                db.execute("INSERT INTO project VALUES(1,?)", (encode(spec),))
                db.executemany("INSERT INTO step(key) VALUES(?)", [(key,) for key in mapping])
        return {"episodes": list(deliveries), "steps": len(mapping)}

    @server.tool()
    def production_plan(revision: int, team: dict[str, str], steps: list[Step], deliveries: dict[str, str],
                        viewing_batches: list[list[str]], reason: str) -> dict:
        """Revise the roster and actual workflow after script breakdown. Reopen affected active work before changing it."""
        with transaction() as db:
            old = project(db, director=True)
            require(revision == old.get("revision", 1) and reason.strip(), "Read the current plan before editing")
            spec = make_spec(old["brief"], team, steps, deliveries, viewing_batches)
            if "attachments" in old:
                spec["attachments"] = old["attachments"]
            for key, prev in old["steps"].items():
                _, row = details(db, old, key)
                current = spec["steps"].get(key)
                if row["ticket"]:
                    require((key in old["deliveries"].values()) == (key in deliveries.values()),
                            "Reopen the step before changing its delivery purpose: " + key)
                    require(prev == current and team.get(prev["role"]) == old["team"][prev["role"]],
                            "Reopen active or selected step before changing its assignment: " + key)
                if current is None:
                    require(not db.execute("SELECT 1 FROM result WHERE step=?", (key,)).fetchone(),
                            "Retain steps with recorded versions: " + key)
                    db.execute("DELETE FROM step WHERE key=?", (key,))
            for key in spec["steps"].keys() - old["steps"].keys():
                db.execute("INSERT INTO step(key) VALUES(?)", (key,))
            spec["revision"] = revision + 1
            db.execute("UPDATE project SET spec=?", (encode(spec),))
            db.execute("INSERT INTO decision(action,message) VALUES('plan',?)", (reason,))
            return {"revision": revision + 1}

    @server.tool()
    def production_state() -> dict:
        """Recover original brief, workflow, ready work, blockers and current deliveries."""
        with transaction(write=False) as db:
            spec = project(db)
            rows = {}
            for key, definition in spec["steps"].items():
                _, row = details(db, spec, key)
                _, missing = dependencies(db, definition)
                state = "ready"
                if row["released"]:
                    state = "released"
                elif row["selected"]:
                    state = "awaiting_creator"
                elif row["candidate"]:
                    state = "awaiting_director"
                elif row["ticket"]:
                    state = "working"
                elif missing:
                    state = "waiting_inputs"
                rows[key] = dict(state=state, generation=row["generation"], missing=missing, selected=row["selected"],
                                 candidate=row["candidate"], feedback=row["note"], job=row["job"])
            ready = []
            for episode, key in spec["deliveries"].items():
                row = rows[key]
                if row["state"] == "released":
                    try:
                        get_result(db, row["selected"])
                    except (ValueError, OSError) as error:
                        row.update(state="restore_media", feedback=str(error))
                    else:
                        ready.append(episode)
            return dict(project=spec, steps=rows, ready_episodes=ready,
                        ready_batches=[batch for batch in spec["viewing_batches"] if set(batch) <= set(ready)],
                        complete=len(ready) == len(spec["deliveries"]))

    @server.tool()
    def production_claim(step: str) -> dict:
        """Owning session starts or resumes work and reads verified selected inputs."""
        with transaction() as db:
            spec = project(db)
            definition, row = details(db, spec, step)
            require(spec["team"][definition["role"]] == session, "Wrong assigned session")
            require(not row["candidate"], "Candidate already submitted")
            inputs, missing = dependencies(db, definition)
            require(not missing, "Waiting for: " + ", ".join(missing))
            materials = {key: get_result(db, version) for key, version in inputs.items()}
            ticket = row["ticket"] or uuid.uuid4().hex
            db.execute("UPDATE step SET ticket=? WHERE key=?", (ticket, step))
            verify_files(spec.get("attachments", []))
            return dict(ticket=ticket, inputs=materials, brief=spec["brief"], attachments=spec.get("attachments", []),
                        assignment=definition,
                        feedback=row["note"], job=row["job"])

    def owner(db, step, ticket):
        spec = project(db)
        definition, row = details(db, spec, step)
        require(spec["team"][definition["role"]] == session, "Wrong assigned session")
        require(ticket and row["ticket"] == ticket, "Stale or unknown claim")
        return spec, definition, row

    @server.tool()
    def production_job(step: str, ticket: str, job: str) -> dict:
        """Persist the original external job handle for reconciliation after interruption."""
        with transaction() as db:
            _, _, row = owner(db, step, ticket)
            require(job.strip() and (not row["job"] or row["job"] == job), "Recover the existing job")
            db.execute("UPDATE step SET job=? WHERE key=?", (job, step))
            return {"job": job}

    @server.tool()
    def production_submit(step: str, ticket: str, body: dict, qc: str, files: list[str]) -> dict:
        """Submit a concrete outcome, QC observation and project-relative files, pinning inputs and file bytes."""
        with transaction() as db:
            spec, definition, row = owner(db, step, ticket)
            require(body and qc.strip(), "Outcome and observable QC required")
            refs, missing = dependencies(db, definition)
            require(not missing, "Inputs no longer ready")
            fixed = [snapshot(path) for path in files]
            if step in spec["deliveries"].values():
                videos = [root / f["path"] for f in fixed if Path(f["path"]).suffix in {".mp4", ".mov", ".mkv", ".webm"}]
                require(len(videos) == 1, "Deliver one episode export, with optional non-video supporting files")
                probe = subprocess.run([ffprobe, "-v", "error", "-select_streams", "V:0",
                                        "-show_entries", "stream=width,height:format=duration", "-of", "json",
                                        str(videos[0])], capture_output=True, text=True, check=True, timeout=60)
                info = json.loads(probe.stdout)
                require(info["streams"] and float(info["format"].get("duration", 0)) > 0, "Expected playable video")
            if row["candidate"]:
                old = get_result(db, row["candidate"])
                require((old["body"], old["qc"], old["files"]) == (body, qc, fixed), "Different candidate; request revision")
                return {"version": old["id"]}
            result = db.execute("INSERT INTO result(step,generation,inputs,body,files,qc) VALUES(?,?,?,?,?,?)",
                                (step, row["generation"], encode(refs), encode(body), encode(fixed), qc))
            db.execute("UPDATE step SET candidate=? WHERE key=?", (result.lastrowid, step))
            return {"version": result.lastrowid}

    @server.tool()
    def production_read(version: int) -> dict:
        """Read a fixed version including concrete upstream versions and verified immutable file paths."""
        with transaction(write=False) as db:
            project(db)
            return get_result(db, version)

    @server.tool()
    def production_select(step: str, version: int, reason: str) -> dict:
        """Director chooses the current candidate on its merits. Optional creator checkpoint applies only to this step."""
        with transaction() as db:
            spec = project(db, director=True)
            definition, row = details(db, spec, step)
            require(version == row["candidate"] and reason.strip(), "Current candidate and reason required")
            get_result(db, version)
            if not row["selected"]:
                db.execute("UPDATE step SET selected=?, released=? WHERE key=?", (version, not definition["checkpoint"], step))
                db.execute("INSERT INTO decision(step,version,action,message) VALUES(?,?,'select',?)", (step, version, reason))
            return {"version": version, "released": bool(row["released"] or not definition["checkpoint"])}

    @server.tool()
    def production_delivery(episode: str) -> dict:
        """Open an exact released episode and its pinned dependencies, verifying the file contents after restart."""
        with transaction(write=False) as db:
            spec = project(db)
            require(episode in spec["deliveries"], "Unknown episode")
            key = spec["deliveries"][episode]
            _, row = details(db, spec, key)
            require(row["released"], "Episode not released")
            versions = {}
            pending = [row["selected"]]
            while pending:
                version = pending.pop()
                if str(version) in versions:
                    continue
                result = get_result(db, version)
                versions[str(version)] = result
                pending.extend(result["inputs"].values())
            return dict(episode=episode, version=row["selected"], results=versions)

    @server.tool()
    def production_confirm(step: str, version: int, creator_message: str) -> dict:
        """Record a real creator reply against the exact selected checkpoint version."""
        with transaction() as db:
            spec = project(db, director=True)
            definition, row = details(db, spec, step)
            require(definition["checkpoint"] and version == row["selected"] and creator_message.strip(), "Selected checkpoint and actual reply required")
            if not row["released"]:
                db.execute("UPDATE step SET released=1 WHERE key=?", (step,))
                db.execute("INSERT INTO decision(step,version,action,message) VALUES(?,?,'confirm',?)", (step, version, creator_message))
            return {"version": version, "released": True}

    @server.tool()
    def production_revise(step: str, generation: int, feedback: str) -> dict:
        """Director returns this generation and its dependents; retains all earlier results and independent work."""
        with transaction() as db:
            spec = project(db, director=True)
            _, row = details(db, spec, step)
            require(feedback.strip() and row["generation"] == generation, "Feedback and current generation required")
            affected = {step}
            order = TopologicalSorter({k: v["needs"] for k, v in spec["steps"].items()}).static_order()
            for key in order:
                if affected.intersection(spec["steps"][key]["needs"]):
                    affected.add(key)
            for key in affected:
                note = feedback if key == step else "上游返修 " + step + "：" + feedback
                db.execute("""UPDATE step SET generation=generation+1,ticket=NULL,candidate=NULL,
                              selected=NULL,released=0,job='',note=? WHERE key=?""", (note, key))
            db.execute("INSERT INTO decision(step,version,action,message) VALUES(?,?,'revise',?)", (step, row["candidate"], feedback))
            return {"affected": sorted(affected)}

    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--ffprobe", default="ffprobe")
    args = parser.parse_args()
    create_server(args.workspace, args.session, args.ffprobe).run(transport="stdio")
