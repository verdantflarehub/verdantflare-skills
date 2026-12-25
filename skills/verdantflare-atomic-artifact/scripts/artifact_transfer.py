"""Workspace-only Artifact media transport. No credentials or endpoints in job files."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

# The release recipe copies the shared client into this directory.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE if (HERE / "artifact_reuse.py").is_file() else HERE.parents[1] / "_shared"))
import artifact_reuse as media

LIMIT = 1 << 30
LOOKUP, WRITE, READ = "artifact.lookup", "artifact.write", "artifact.read"
DISCOVER, INVOKE = "studio.discover_tools", "studio.invoke_tool"


class TransferError(Exception):
    """Only fixed, non-sensitive codes are printed."""


def require(ok, code):
    if not ok:
        raise TransferError(code)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate_json_key")
    return result


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Studio:
    tools = (READ, WRITE, LOOKUP)

    def __init__(self, *, connection=None, timeout=120):
        self.timeout = timeout
        self.url, self.token = connection or (os.environ.get("STUDIO_MCP_URL", ""),
                                             os.environ.get("STUDIO_MCP_BEARER_TOKEN", ""))
        require(self.url and self.token, "studio_connection_missing")
        endpoint = urllib.parse.urlsplit(self.url)
        local = endpoint.hostname in {"127.0.0.1", "localhost", "::1"}
        require(endpoint.hostname and endpoint.username is None and endpoint.path == "/mcp"
                and not endpoint.query and not endpoint.fragment and self.url == endpoint.geturl()
                and "\\" not in self.url and not re.search(r"\s", self.url + self.token)
                and (endpoint.scheme == "https" or local and endpoint.scheme == "http"),
                "invalid_studio_connection")
        self.origin = endpoint.scheme + "://" + endpoint.netloc
        self.opener = urllib.request.build_opener(NoRedirect())
        self.schemas = {}
        self.direct = {}
        cursor = None
        for _ in range(100):
            page = self.rpc("tools/list", {"cursor": cursor} if cursor else {})
            require(isinstance(page.get("tools"), list), "invalid_tool_directory")
            for tool in page["tools"]:
                require(isinstance(tool, dict) and isinstance(tool.get("name"), str), "invalid_tool")
                name = tool["name"]
                if name in self.tools or name in (DISCOVER, INVOKE):
                    require(name not in self.direct, "ambiguous_tool")
                    self.direct[name] = tool
            cursor = page.get("nextCursor")
            if cursor is None:
                break
            require(isinstance(cursor, str) and cursor, "invalid_cursor")
        else:
            raise TransferError("incomplete_tool_directory")

    def _request(self, method, url, data=None, headers=None):
        request = urllib.request.Request(url, method=method, data=data, headers={
            "Authorization": "Bearer " + self.token, **(headers or {})})
        try:
            return self.opener.open(request, timeout=self.timeout)
        except urllib.error.HTTPError as error:
            error.close()
            raise TransferError("studio_http_" + str(error.code)) from None

    def rpc(self, method, params):
        ident = uuid.uuid4().hex
        body = json.dumps(dict(jsonrpc="2.0", id=ident, method=method, params=params)).encode()
        with self._request("POST", self.url, body, {"Content-Type": "application/json",
                                                  "Accept": "application/json, text/event-stream"}) as response:
            require(response.status == 200, "invalid_rpc_status")
            raw = response.read((8 << 20) + 1)
            require(len(raw) <= 8 << 20, "oversized_rpc")
        doc = json.loads(raw, object_pairs_hook=unique)
        require(isinstance(doc, dict) and doc.get("jsonrpc") == "2.0" and doc.get("id") == ident
                and "error" not in doc and isinstance(doc.get("result"), dict), "studio_rpc_error")
        return doc["result"]

    def _tool(self, name, args):
        result = self.rpc("tools/call", {"name": name, "arguments": args})
        data = result.get("structuredContent")
        require(result.get("isError", False) is False and isinstance(data, dict)
                and "error" not in data, "studio_tool_error")
        return data

    def schema(self, name):
        require(name in self.tools, "unsupported_operation")
        if name not in self.schemas:
            if name in self.direct:
                tool = self.direct[name]
            else:
                require(DISCOVER in self.direct and INVOKE in self.direct, "tool_unavailable")
                page = self._tool(DISCOVER, {"name": name, "include_schema": True})
                tools = page.get("tools")
                require(page.get("total") == 1 and "next_offset" not in page
                        and isinstance(tools, list) and len(tools) == 1
                        and isinstance(tools[0], dict) and tools[0].get("name") == name,
                        "exact_tool_unavailable")
                tool = tools[0]
            schema = tool.get("inputSchema")
            require(isinstance(schema, dict), "missing_schema")
            self.schemas[name] = schema
        return self.schemas[name]

    def check(self, name, keys, mode=None):
        schema = self.schema(name)
        for branch in schema.get("oneOf", [{}]):
            fields = {**schema.get("properties", {}), **branch.get("properties", {})}
            required = set(schema.get("required", [])) | set(branch.get("required", []))
            if not required <= keys <= set(fields):
                continue
            if mode:
                rule = fields["mode"]
                if rule.get("const") != mode and mode not in rule.get("enum", []):
                    continue
            return
        raise TransferError("unsupported_scope_or_mode")

    def call(self, name, args):
        self.check(name, set(args), args.get("mode"))
        if name in self.direct:
            data = self._tool(name, args)
        else:
            data = self._tool(INVOKE, {"name": name, "arguments": args})
        if data.get("status") == "hit":
            require(type(data.get("size")) is int and 0 < data["size"] <= LIMIT, "invalid_size")
        elif data.get("status") in ("ambiguous", "pending"):
            raise TransferError(data["status"])
        return data

    def put(self, target, stream, size):
        require(re.fullmatch(r"/v2/artifacts/uploads/" + media.UUID7 + "/content", target)
                and 0 < size <= LIMIT, "invalid_upload")
        with self._request("PUT", self.origin + target, stream, {
                "Content-Type": "application/octet-stream", "Content-Length": str(size)}) as response:
            require(response.status in (200, 201, 204), "upload_unknown")

    def get(self, target, stream, size):
        # media.download has already bound the exact version and query to this item.
        require(re.fullmatch(r"/v2/artifacts/" + media.UUID7 + r"/content\?[a-z0-9_=&-]+", target)
                and 0 < size <= LIMIT, "invalid_download")
        with self._request("GET", self.origin + target) as response:
            require(response.status == 200 and response.headers.get("Content-Length", str(size)) == str(size),
                    "invalid_download_response")
            remaining = size
            while remaining:
                block = response.read(min(remaining, 1 << 20))
                require(block, "incomplete_download")
                stream.write(block)
                remaining -= len(block)
            require(not response.read(1), "oversized_download")


def plan(job, workspace, allow_import):
    require(isinstance(job, dict), "invalid_item")
    action = job.get("action")
    require(action in ("resolve", "download"), "invalid_action")
    scope = media._scope(job.get("project_id"), job.get("world_draft_id"))
    allowed = {"action", "path", "artifact_id", *scope}
    ident = job.get("artifact_id")
    if "artifact_id" in job:
        require(isinstance(ident, str) and re.fullmatch("vfa1_" + media.UUID7, ident), "invalid_id")
    path = None
    if "path" in job:
        value = job["path"]
        require(isinstance(value, str) and value and not Path(value).anchor and ":" not in value
                and ".." not in Path(value).parts, "invalid_local_path")
        path = workspace / value
        require(not path.is_symlink() and path.resolve().is_relative_to(workspace)
                and not media.sidecar(path).is_symlink(), "unsafe_target")
    if action == "download":
        key = "revision_id" if "project_id" in scope else "world_draft_revision_id"
        allowed.update([key, "expected"])
        require(path and ident and media._id(job.get(key)), "fixed_revision_required")
        scope[key] = job[key]
        if "expected" in job:
            info = media.receipt(job["expected"])
            require(info["artifact_id"] == ident and info == job["expected"], "receipt_mismatch")
    else:
        allowed.update(["mime", "confirmed_sha256"])
        require(path or ident, "missing_input")
        if "mime" in job:
            media._mime(job["mime"])
        if path:
            require(path.is_file() and 0 < path.stat().st_size <= LIMIT, "invalid_input")
            require("mime" in job, "media_type_required")
        if "confirmed_sha256" in job:
            require(path and isinstance(job["confirmed_sha256"], str)
                    and re.fullmatch("[a-f0-9]{64}", job["confirmed_sha256"]), "invalid_confirmation")
    require(set(job) <= allowed, "unexpected_item_fields")
    return action, scope, path, ident, job, allow_import


def preflight(studio, task):
    action, scope, path, ident, job, allow_import = task
    if action == "download":
        studio.check(READ, {*scope, "mode", "artifact_id"}, "download")
        return
    local = media.read_sidecar(path) if path else None
    if local and ident:
        require(local["artifact_id"] == ident, "conflicting_id")
    if path and (local or "confirmed_sha256" in job):
        with path.open("rb") as stream:
            actual = media.fingerprint(stream)
        if "confirmed_sha256" in job:
            require(job["confirmed_sha256"] == actual["sha256"], "changed_after_confirmation")
        if local and not media.matches(local, actual):
            require(not ident and "confirmed_sha256" in job, "edited_media_needs_confirmation")
            local = None
    if ident or local:
        studio.check(LOOKUP, {*scope, "artifact_id"})
    else:
        studio.check(LOOKUP, {*scope, "size", "sha256"})
        if allow_import:
            studio.check(WRITE, {*scope, "mode", "write_id", "size", "sha256", "mime"}, "prepare_media")
            studio.check(WRITE, {*scope, "mode", "upload_id"}, "commit_media")


def execute(studio, task, workspace):
    action, scope, path, ident, job, allow_import = task
    if action == "download":
        result = media.download(studio.call, studio.get, path, ident, expected=job.get("expected"), **scope)
    else:
        def write_id(digest):
            state = workspace / ".tmp" / "artifact-imports" / hashlib.sha256(studio.origin.encode()).hexdigest()
            require(state.resolve().is_relative_to(workspace), "invalid_journal_path")
            return media.import_write_id(state, scope.get("project_id"), digest, job["mime"],
                                         world_draft_id=scope.get("world_draft_id"))

        result = media.resolve(studio.call, path=path, artifact_id=ident, mime=job.get("mime"),
                               confirmed_sha256=job.get("confirmed_sha256"), **scope,
                               write_id=write_id if allow_import else None,
                               put=studio.put if allow_import else None)
    out = media.receipt(result)
    if path:
        out.update(path=path.relative_to(workspace).as_posix(),
                   sidecar=media.sidecar(path).relative_to(workspace).as_posix())
    return out


def run(payload, allow_import=False):
    completed = []
    index = None
    try:
        workspace = Path.cwd().resolve()
        jobs = payload if isinstance(payload, list) else [payload]
        require(1 <= len(jobs) <= 256, "invalid_batch_size")
        tasks, reserved = [], set()
        for index, job in enumerate(jobs):
            task = plan(job, workspace, allow_import)
            path = task[2]
            if path:
                for dest in (path.resolve(), media.sidecar(path).resolve()):
                    require(not dest.is_dir() and all(
                        dest != prev and prev not in dest.parents and dest not in prev.parents
                        for prev in reserved), "conflicting_destination")
                    reserved.add(dest)
            tasks.append(task)
        index = None
        studio = Studio()
        for index, task in enumerate(tasks):
            preflight(studio, task)
        for index, task in enumerate(tasks):
            completed.append(execute(studio, task, workspace))
        return {"completed": completed}
    except TransferError as error:
        reason = str(error)
    except (TimeoutError, urllib.error.URLError, http.client.HTTPException):
        reason = "transport_interrupted"
    except media.ReuseError as error:
        reason = str(error)
    except (ValueError, OSError, TypeError, KeyError, AttributeError, RecursionError, RuntimeError):
        reason = "invalid_data_or_file"
    return {"completed": completed, "failed_index": index, "error": reason}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--allow-import", action="store_true")
    args = parser.parse_args()
    try:
        with args.input.open("rb") as source:
            raw = source.read((1 << 20) + 1)
        require(len(raw) <= 1 << 20, "job_too_large")
        result = run(json.loads(raw, object_pairs_hook=unique), args.allow_import)
    except (OSError, ValueError, TransferError, RecursionError):
        result = {"error": "invalid_job_file"}
    print(json.dumps(result))
    return int("error" in result)


if __name__ == "__main__":
    sys.exit(main())
