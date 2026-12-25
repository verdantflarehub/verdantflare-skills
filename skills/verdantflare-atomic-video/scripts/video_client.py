#!/usr/bin/env python3
"""Use one CLI for VerdantFlare Video generation, recovery, and Artifact workflows."""

from __future__ import annotations

import argparse
import base64
import datetime as dt
from decimal import Decimal, InvalidOperation
import email.utils
import hashlib
import hmac
import ipaddress
import json
import math
import os
import random
import re
import shutil
import signal
import sys
import grok_shot
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from config import Config, ConfigError, ensure_mc, load_config
from channel_contract import declared_default, select_route, tool_schema, validate_capability, validate_tool
import artifact_reuse
from shot_yaml import bind_artifacts, compile_yaml
from load_env import load_env
from task_store import (
    BusyTaskError,
    list_submissions,
    list_tasks,
    load_submission,
    load_task,
    save_submission,
    save_task,
    submission_lock,
    task_lock,
    task_path,
)


MAX_IMAGE_COUNT = 9
MAX_AUDIO_COUNT = 1
MAX_VIDEO_COUNT = 3
MAX_IMAGE_BYTES = 3 * 1024 * 1024
MAX_AUDIO_BYTES = 6 * 1024 * 1024
MAX_VIDEO_BYTES = 12 * 1024 * 1024
MAX_LOCAL_TOTAL_BYTES = 48 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 1024 * 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 10 * 60
MEDIA_READINESS_DELAYS_SECONDS = (0, 1, 2, 4)
UPLOAD_HARD_TTL_SECONDS = 7 * 24 * 60 * 60
ALLOWED_RATIOS = {"16:9", "9:16", "1:1", "4:3", "3:4"}
STUDIO_VIDEO_CLIENT_CONTRACT = "channel-capabilities-v1"
PROJECT_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
MCP_TASK_ID_PATTERN = re.compile(r"(?:video_task_[0-9a-f]{32}|(?:vec|vls|hcs|hmt)-[0-9]{14}-[0-9]{4,})")
SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
EXTENSIONS = {
    "image": {".jpg", ".jpeg", ".png", ".webp"},
    "audio": {".mp3", ".wav", ".m4a"},
    "video": {".mp4", ".mov", ".webm"},
}
MIME_TYPES = {
    "image": {"image/jpeg", "image/png", "image/webp"},
    "audio": {"audio/mpeg", "audio/wav", "audio/x-wav", "audio/mp4"},
    "video": {"video/mp4", "video/quicktime", "video/webm"},
}


class ClientError(RuntimeError):
    """A user-safe client error."""


class MCPToolError(ClientError):
    """A structured service error; retryable never means repeat create."""

    def __init__(self, error: dict[str, Any]):
        self.error = safe_mcp_error(error)
        super().__init__(f"{self.error['code']}: {self.error['message']}")


def safe_mcp_error(error: dict[str, Any]) -> dict[str, Any]:
    def identifier(key, fallback):
        value = error.get(key)
        return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", value) else fallback
    message = error.get("message")
    result = {"code": identifier("code", "mcp_tool_error"),
              "message": redact_message(message) if isinstance(message, str) else "Video MCP rejected the request",
              "source": identifier("source", "video"), "retryable": error.get("retryable") is True}
    if "accepted" in error and (error["accepted"] is None or type(error["accepted"]) is bool):
        result["accepted"] = error["accepted"]
    if type(error.get("http_status")) is int and 100 <= error["http_status"] <= 599:
        result["http_status"] = error["http_status"]
    task_id = error.get("task_id") or error.get("video_task_id")
    if isinstance(task_id, str) and MCP_TASK_ID_PATTERN.fullmatch(task_id):
        result["task_id"] = task_id
    return result


def _rpc_error(body: Any) -> dict[str, Any] | None:
    if not isinstance(body, dict):
        return None
    error = body.get("error")
    if isinstance(error, dict):
        data = error.get("data")
        if isinstance(data, dict):
            return _rpc_error(data) or (data if isinstance(data.get("code"), str) else None)
        if isinstance(error.get("code"), str):
            return error
    diagnostic = body.get("diagnostic")
    return diagnostic if isinstance(diagnostic, dict) else None


class PollInterrupted(Exception):
    """Raised by a signal handler so the task can be persisted as paused."""


class ProtocolError(ClientError):
    """Raised when the API violates the documented response contract."""


class ApiError(ClientError):
    def __init__(self, status: int, message: str, body: Any = None, retry_after: float | None = None):
        super().__init__(message)
        self.status = status
        self.body = body
        self.retry_after = retry_after


@dataclass(frozen=True)
class MCPConfig:
    url: str
    token: str
    state_dir: Path


@dataclass
class Media:
    kind: str
    source: str
    url: str | None = None
    size: int = 0
    fingerprint: tuple[int, int, int, int] | None = None
    object_key: str | None = None


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class _MCPNoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ClientError("Video MCP redirected a request; refusing to forward credentials")


def _validate_mcp_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value.strip())
    local_test = os.environ.get("VERDANTFLARE_VIDEO_TEST_MODE") == "1" and parsed.hostname in {
        "127.0.0.1",
        "localhost",
        "::1",
    }
    if (
        parsed.scheme not in ({"http", "https"} if local_test else {"https"})
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ClientError("MCP endpoint (STUDIO_MCP_URL / VIDEO_MCP_URL) must be an absolute trusted HTTPS endpoint")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ClientError("MCP endpoint has an invalid port") from exc
    if not local_test and port not in {None, 443}:
        raise ClientError("MCP endpoint must use HTTPS port 443")
    return value.strip().rstrip("/")


def load_mcp_config() -> MCPConfig:
    values = load_env()
    url = _validate_mcp_url(values.get("STUDIO_MCP_URL", "") or values.get("VIDEO_MCP_URL", ""))
    token = (values.get("STUDIO_MCP_BEARER_TOKEN", "") or values.get("VIDEO_MCP_BEARER_TOKEN", "")).strip()
    if not token or any(ord(char) < 0x20 or ord(char) == 0x7F for char in token):
        raise ClientError("STUDIO_MCP_BEARER_TOKEN or VIDEO_MCP_BEARER_TOKEN is missing or invalid")
    configured_state = values.get("VERDANTFLARE_VIDEO_STATE_DIR", "").strip()
    state_dir = Path(os.path.expanduser(configured_state or "~/.local/state/verdantflare/video"))
    if not state_dir.is_absolute():
        raise ClientError("VERDANTFLARE_VIDEO_STATE_DIR must be absolute")
    return MCPConfig(url=url, token=token, state_dir=state_dir)


def _mcp_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_MCPNoRedirectHandler())


def _mcp_json_request(config: MCPConfig, method: str, params: dict[str, Any]) -> dict[str, Any]:
    request_id = hashlib.sha256(os.urandom(32)).hexdigest()[:24]
    payload = json.dumps(
        {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    request = urllib.request.Request(
        config.url,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {config.token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "VerdantFlare-VideoClient/1.0",
        },
    )
    try:
        with _mcp_opener().open(request, timeout=60) as response:
            if response.status != 200:
                raise ClientError(f"Video MCP returned HTTP {response.status}")
            raw = response.read(2 * 1024 * 1024 + 1)
    except ClientError:
        raise
    except urllib.error.HTTPError as exc:
        try:
            error = _rpc_error(json.loads(exc.read(2 * 1024 * 1024).decode("utf-8")))
        except (ValueError, OSError):
            error = None
        if error:
            raise MCPToolError(error) from exc
        raise ClientError(f"Video MCP returned HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ClientError("Video MCP is unavailable") from exc
    if len(raw) > 2 * 1024 * 1024:
        raise ClientError("Video MCP response exceeds 2 MiB")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ClientError("Video MCP returned invalid JSON") from exc
    if not isinstance(body, dict) or body.get("id") != request_id:
        raise ClientError("Video MCP returned a mismatched response")
    if body.get("error") is not None:
        if error := _rpc_error(body):
            raise MCPToolError(error)
        raise ClientError("Video MCP rejected the JSON-RPC request")
    result = body.get("result")
    if not isinstance(result, dict):
        raise ClientError("Video MCP response is missing a result")
    return result


def call_mcp_tool(config: MCPConfig, name: str, arguments: dict[str, Any], *, via_gateway: bool = False) -> dict[str, Any]:
    params = (
        {"name": "studio.invoke_tool", "arguments": {"name": name, "arguments": arguments}}
        if via_gateway
        else {"name": name, "arguments": arguments}
    )
    result = _mcp_json_request(config, "tools/call", params)
    structured = result.get("structuredContent")
    content = result.get("content")
    textual = None
    if isinstance(content, list):
        for block in content:
            if not isinstance(block, dict) or not isinstance(block.get("text"), str):
                continue
            try:
                textual = json.loads(block["text"])
            except json.JSONDecodeError:
                continue
            if isinstance(textual, dict):
                break
    value = structured if isinstance(structured, dict) else textual
    if not isinstance(value, dict):
        raise ClientError(f"Video MCP tool {name} returned no structured content")
    error = _rpc_error(value)
    if error:
        if isinstance(structured, dict) and isinstance(textual, dict) and _rpc_error(textual) != error:
            raise ProtocolError("Video MCP structured and text errors disagree")
        if result.get("isError"):
            raise MCPToolError(error)
        return {**value, "error": safe_mcp_error(error)}
    if result.get("isError"):
        raise ProtocolError(f"Video MCP tool {name} returned an error without a diagnostic")
    return value


def _discover_mcp_tool(config: MCPConfig, tool_name: str) -> dict[str, Any] | None:
    response = call_mcp_tool(config, "studio.discover_tools", {"name": tool_name, "include_schema": True})
    tools = response.get("tools")
    if not isinstance(tools, list):
        raise ProtocolError(f"studio.discover_tools returned an invalid response for {tool_name}")
    for entry in tools:
        if isinstance(entry, dict) and entry.get("name") == tool_name:
            return entry
    return None


def _call_inventory_tool(config: MCPConfig, inventory: dict[str, Any], name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if inventory.get("invoke_via_gateway") and name in set(inventory.get("discovered_tools") or ()):
        return call_mcp_tool(config, name, arguments, via_gateway=True)
    return call_mcp_tool(config, name, arguments)


def check_mcp_tools(config: MCPConfig, *, motion_transfer: bool = False) -> dict[str, Any]:
    names = set()
    schemas = {}
    params = {}
    cursors = set()
    while True:
        result = _mcp_json_request(config, "tools/list", params)
        tools = result.get("tools")
        if not isinstance(tools, list):
            raise ClientError("Video MCP tool inventory is invalid")
        names.update(tool["name"] for tool in tools if isinstance(tool, dict) and isinstance(tool.get("name"), str))
        schemas.update({tool['name']: tool.get('inputSchema', {}) for tool in tools if isinstance(tool, dict) and isinstance(tool.get('name'), str)})
        cursor = result.get("nextCursor")
        if not cursor:
            break
        if not isinstance(cursor, str) or cursor in cursors or len(cursors) >= 100:
            raise ClientError("Video MCP tool pagination is invalid")
        cursors.add(cursor)
        params = {"cursor": cursor}
    listed_names = set(names)
    can_discover = "studio.discover_tools" in listed_names
    invoke_via_gateway = "studio.invoke_tool" in listed_names
    discovered_tools: set[str] = set()
    if can_discover:
        candidates = ["video.status", "video.result", "video.preflight"]
        if motion_transfer:
            candidates.append("video.motion_transfer")
        else:
            candidates.extend([
                "video.create",
                "video.capabilities",
                "video.regenerate_2k",
                "video.character_swap",
                "video.import",
                "video.import_prepare",
                "video.import_chunk",
                "video.import_status",
                "video.import_commit",
                "artifact.read",
                "artifact.lookup",
                "artifact.write",
            ])
        for tool_name in candidates:
            if tool_name in names and isinstance(schemas.get(tool_name), dict) and schemas[tool_name].get("properties"):
                continue
            entry = _discover_mcp_tool(config, tool_name)
            if entry is not None:
                names.add(tool_name)
                if isinstance(entry.get("inputSchema"), dict):
                    schemas[tool_name] = entry["inputSchema"]
                if tool_name not in listed_names:
                    discovered_tools.add(tool_name)
        if not motion_transfer and "video.create" not in names and "video.generate" not in names:
            entry = _discover_mcp_tool(config, "video.generate")
            if entry is not None:
                names.add("video.generate")
                if isinstance(entry.get("inputSchema"), dict):
                    schemas["video.generate"] = entry["inputSchema"]
                if "video.generate" not in listed_names:
                    discovered_tools.add("video.generate")
    required = {"video.status", "video.result"}
    if motion_transfer:
        required.update({"video.preflight", "video.motion_transfer"})
    missing = sorted(required - names)
    create_tool = "video.create" if "video.create" in names else "video.generate" if "video.generate" in names else None
    if not motion_transfer and not create_tool:
        missing.append("video.create (or registered video.generate)")
    if missing:
        raise ClientError("Video MCP is missing required tools: " + ", ".join(missing))
    inventory_meta = {
        "invoke_via_gateway": invoke_via_gateway,
        "discovered_tools": sorted(discovered_tools),
    }
    capabilities = (
        _call_inventory_tool(config, inventory_meta, "video.capabilities", {})
        if not motion_transfer and "video.capabilities" in names
        else None
    )
    return {
        "status": "ok",
        "create_tool": create_tool,
        "tools": sorted(names),
        "schemas": schemas,
        "capabilities": capabilities,
        "create_supports_title": 'title' in schemas.get(create_tool, {}).get('properties', {}),
        "discovery_mode": "lite" if can_discover and discovered_tools else "full",
        "discovered_tools": sorted(discovered_tools),
        "invoke_via_gateway": invoke_via_gateway,
    }


def _mcp_reference(value: str) -> dict[str, str]:
    artifact_id, separator, purpose = value.partition("=")
    artifact_id = artifact_id.strip()
    purpose = purpose.strip()
    if not separator or not artifact_id or not purpose or len(artifact_id) > 128 or len(purpose) > 256:
        raise ClientError("references must use ARTIFACT_ID=PURPOSE")
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
        raise ClientError("reference contains control characters")
    return {"artifact_id": artifact_id, "purpose": purpose}


def _mcp_references(args: argparse.Namespace) -> dict[str, list[dict[str, str]]]:
    references = {
        "images": [_mcp_reference(value) for value in args.image_ref],
        "videos": [_mcp_reference(value) for value in args.video_ref],
        "audios": [_mcp_reference(value) for value in args.audio_ref],
    }
    return references


def _validate_project_id(value: str | None) -> str:
    if not isinstance(value, str) or not PROJECT_ID_PATTERN.fullmatch(value):
        raise ClientError("project_id is invalid")
    return value


def _validate_mcp_task_id(value: str) -> str:
    if not MCP_TASK_ID_PATTERN.fullmatch(value):
        raise ClientError("video_task_id is invalid")
    return value


def _mcp_attempt_path(config: MCPConfig, project_id: str, idempotency_key: str) -> Path:
    digest = hashlib.sha256(f"{project_id}\0{idempotency_key}".encode("utf-8")).hexdigest()
    return config.state_dir / "mcp-attempts" / f"{digest}.json"


def _save_mcp_attempt(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    encoded = (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    finally:
        temporary.unlink(missing_ok=True)


def verify_reference(config, inventory, project_id, ident, kind):
    def lookup(name, params):
        if name not in inventory["tools"]:
            raise ValueError("Artifact lookup unavailable")
        hit = _call_inventory_tool(config, inventory, name, params)
        if not isinstance(hit, dict) or not str(hit.get("mime")).startswith(kind[:-1] + "/"):
            raise ValueError("Artifact unavailable or wrong media type")
        return hit

    return artifact_reuse.resolve(lookup, project_id, artifact_id=ident)


def generate_mcp(config: MCPConfig, args: argparse.Namespace) -> dict[str, Any]:
    if any((args.image, args.image_url, args.video, args.video_url, args.audio, args.audio_url)):
        raise ClientError("MCP generation accepts Video project Artifacts only; import inputs first and use --*-ref")
    if args.output or args.watermark or not args.generate_audio:
        raise ClientError(
            "MCP generation returns a project Artifact; --output, --watermark, and --no-generate-audio are not supported"
        )
    project_id = _validate_project_id(args.project_id)
    preview = getattr(args, "preflight_only", False)
    idempotency_key = (args.idempotency_key or ("preview" if preview else "")).strip()
    if (
        not idempotency_key
        or len(idempotency_key) > 128
        or any(ord(char) < 0x20 or ord(char) == 0x7F for char in idempotency_key)
    ):
        raise ClientError("idempotency_key is invalid")
    shot_diagnostics = {}
    if getattr(args, "shot", None):
        try:
            compiled = compile_yaml(args.shot)
            if compiled.get("warnings"):
                shot_diagnostics["shot_warnings"] = compiled["warnings"]
                for warning in compiled["warnings"]:
                    print(f"WARNING [{warning['code']}] {warning['field']}: {warning['message']}", file=sys.stderr)
            for field, key in (("route", "route"), ("model", "model"), ("duration", "duration_seconds"),
                               ("ratio", "aspect_ratio"), ("mode", "mode"), ("resolution", "resolution")):
                if getattr(args, field, None) not in (None, compiled[key]):
                    raise ValueError(f"--{field} conflicts with Shot.yaml")
                setattr(args, field, compiled[key])
            if args.image_ref or args.video_ref or args.audio_ref:
                raise ValueError("Shot.yaml owns all reference bindings")
            args.prompt = compiled["prompt"]
        except (ValueError, TypeError, AttributeError, OverflowError) as exc:
            raise ClientError(str(exc)) from exc
    prompt = args.prompt.strip()
    if not prompt:
        raise ClientError("prompt must not be empty")
    inventory = check_mcp_tools(config)
    capabilities = inventory["capabilities"] or {}
    try:
        route, model, selected = select_route(capabilities, args.route, args.model)
        schema = tool_schema(inventory, inventory["create_tool"])
        if getattr(args, "shot", None):
            refs = bind_artifacts(args.shot, compiled["assets"], project_id,
                                  lambda project, ident, kind: verify_reference(
                                      config, inventory, project, ident, kind))
            args.image_ref, args.video_ref, args.audio_ref = refs["images"], refs["videos"], refs["audios"]
    except (ValueError, OSError) as exc:
        raise ClientError(str(exc)) from exc
    references = _mcp_references(args)
    request = {
        "project_id": project_id,
        "idempotency_key": idempotency_key,
        "model": model,
        "route": route,
        "prompt": prompt,
        "references": references,
    }
    mode = getattr(args, "mode", None)
    if mode is None and selected.get("modes"):
        if not any(references.values()):
            mode = "text_to_video"
        elif (references["videos"] and not references["audios"] and "video_editing" in selected["modes"]
              and "reference_to_video" not in selected["modes"] or (
                  references["videos"] and route == "google-flow" and "video_editing" in selected["modes"])):
            mode = "video_editing"
        elif (len(references["images"]) == 1 and references["images"][0]["purpose"] == "first_frame"
              and not references["videos"] and not references["audios"] and "image_to_video" in selected["modes"]):
            mode = "image_to_video"
        else:
            mode = "reference_to_video"
    if mode is None:
        mode = selected.get('defaults', {}).get('mode')
    if mode is not None:
        request["mode"] = mode
    for field, argument, limit in (("duration_seconds", "duration", "duration_seconds"),
                                    ("aspect_ratio", "ratio", "aspect_ratios"),
                                    ("resolution", "resolution", "resolutions")):
        value = getattr(args, argument, None)
        if value is None and not (field == "aspect_ratio" and mode == "image_to_video"):
            value = declared_default(selected, schema, field, limit, mode)
        if value is not None:
            request[field] = value
    upscale = getattr(args, "upscale", None)
    if upscale is not None:
        if route != "google-flow" or upscale != "1080p":
            raise ClientError("--upscale is only supported as 1080p on route=google-flow")
        request["upscale"] = upscale
    budget = getattr(args, "budget_limit", None)
    if budget is not None:
        try:
            amount = Decimal(budget)
        except InvalidOperation:
            amount = Decimal("NaN")
        if not amount.is_finite() or amount <= 0:
            raise ClientError("--budget-limit must be a positive finite decimal amount")
        request["budget_limit"] = format(amount, "f")
    account = getattr(args, "channel_account_id", None)
    if account is not None:
        if not account or len(account) > 128 or any(ord(char) < 0x20 or ord(char) == 127 for char in account):
            raise ClientError("--channel-account-id is invalid")
        request["channel_account_id"] = account
    ceiling = getattr(args, "price_ceiling", None)
    if ceiling is not None:
        if route != "higgsfield" or not math.isfinite(ceiling) or ceiling < 0:
            raise ClientError("--price-ceiling is a finite nonnegative Higgsfield Credits ceiling; other channels use --budget-limit")
        request["price_ceiling"] = ceiling
    quality_profile = getattr(args, "quality_profile", None)
    if quality_profile is not None:
        expected_profile = {"h3-fasth3": "fasth3-nvfp4", "h3-singularity": "du-0"}.get(route)
        if expected_profile is None or quality_profile != expected_profile:
            raise ClientError(
                "quality_profile_not_available: route=h3-fasth3 only accepts fasth3-nvfp4 and route=h3-singularity only accepts du-0"
            )
        request["quality_profile"] = quality_profile
    regenerate_2k = bool(getattr(args, "regenerate_2k", False))
    grid_mode = getattr(args, "grid_mode", None)
    interpolate = bool(getattr(args, "interpolate", False))
    if grid_mode is not None and not regenerate_2k:
        raise ClientError("--grid-mode requires --regenerate-2k")
    if regenerate_2k:
        regen_cap = capabilities.get("postprocess", {}).get("regenerate_2k", {})
        if route not in {"h3-fasth3", "h3-singularity"} or not regen_cap.get("configured") or regen_cap.get("readiness") not in {"ready", "scaled_to_zero"}:
            raise ClientError("--regenerate-2k requires a ready local H3 open_h3_2k_ic capability")
        regen_payload: dict[str, Any] = {"profile": "open_h3_2k_ic"}
        if grid_mode is not None:
            if grid_mode not in {"budget_1440p", "exact_2x"}:
                raise ClientError("--grid-mode must be budget_1440p or exact_2x")
            regen_payload["grid_mode"] = grid_mode
        postprocess_payload: dict[str, Any] = {"regenerate_2k": regen_payload}
        if interpolate:
            interpolation = capabilities.get("postprocess", {}).get("interpolate", {})
            if not interpolation.get("configured") or interpolation.get("readiness") != "ready":
                raise ClientError("--interpolate requires a ready local H3 rife_2x capability")
            postprocess_payload["interpolate"] = {"profile": "rife_2x"}
        request["postprocess"] = postprocess_payload
    elif interpolate:
        interpolation = capabilities.get("postprocess", {}).get("interpolate", {})
        if route not in {"h3-fasth3", "h3-singularity"} or not interpolation.get("configured") or interpolation.get("readiness") != "ready":
            raise ClientError("--interpolate requires a ready local H3 rife_2x capability")
        request["postprocess"] = {"interpolate": {"profile": "rife_2x"}}
    naming = {'title': args.title} if getattr(args, 'title', None) is not None and inventory.get('create_supports_title') else {}
    try:
        validate_capability(request, selected)
        validate_tool(inventory, inventory["create_tool"], {**request, **naming})
    except ValueError as exc:
        raise ClientError(str(exc)) from exc
    attempt = {
        "schema_version": 1,
        "state": "submitting",
        "created_at": utc_now(),
        "request": request,
        "title_snapshot": getattr(args, 'title', None),
    }
    path = _mcp_attempt_path(config, project_id, idempotency_key)
    if not preview and path.exists():
        previous = json.loads(path.read_text(encoding="utf-8"))
        if previous.get("request") != request:
            raise ClientError("idempotency key already belongs to different inputs")
        if previous.get("video_task_id"):
            return {**previous["response"], "attempt_path": str(path), **shot_diagnostics}
        raise ClientError("Submission is unresolved; retain the original attempt and reconcile it before retrying")
    if "video.preflight" not in inventory["tools"] and route in {"grok", "h3-fasth3", "h3-singularity", "higgsfield", "google-flow", "jimeng"}:
        raise ClientError("Selected route requires the deployed video.preflight adapter")
    if "video.preflight" in inventory["tools"]:
        preflight = {k: v for k, v in request.items() if k != "idempotency_key"}
        try:
            validate_tool(inventory, "video.preflight", preflight)
        except ValueError as exc:
            raise ClientError(str(exc)) from exc
        attempt["preflight"] = _call_inventory_tool(config, inventory, "video.preflight", preflight)
        quote = attempt["preflight"]
        if quote.get("can_submit") is False:
            reason = quote.get("blocked_reason") or quote.get("reason_code") or "preflight_blocked"
            error = quote.get("error") or {"code": reason, "message": quote.get("message") or str(reason),
                                            "source": route, "retryable": False, "accepted": False}
            raise MCPToolError(error if isinstance(error, dict) else {"code": "preflight_blocked", "message": str(error), "accepted": False})
        if route == "grok":
            try:
                grok_shot.check_quote(request, quote, selected, getattr(args, "grok_terms", None))
            except ValueError as exc:
                raise ClientError(str(exc)) from exc
    if preview:
        if "preflight" not in attempt:
            raise ClientError("Host has no video.preflight adapter")
        return {"request": preflight, "preflight": attempt["preflight"], **shot_diagnostics}
    if getattr(args, "shot", None) and attempt["preflight"].get("can_submit") is not True:
        raise ClientError("Shot.yaml requires positive preflight admission")
    _save_mcp_attempt(path, attempt)
    try:
        result = _call_inventory_tool(config, inventory, inventory["create_tool"], {**request, **naming})
        if getattr(args, 'title', None) is not None and not inventory.get('create_supports_title'):
            result = {**result, 'title_warning': 'host_does_not_support_title; requested title was not saved'}
    except Exception as exc:
        attempt["state"] = "rejected" if isinstance(exc, MCPToolError) and exc.error.get("accepted") is False else "submission_unknown"
        if isinstance(exc, MCPToolError):
            attempt["error"] = exc.error
        attempt["updated_at"] = utc_now()
        _save_mcp_attempt(path, attempt)
        raise
    task_id = result.get("video_task_id") or result.get("task_id")
    if not isinstance(task_id, str) or not MCP_TASK_ID_PATTERN.fullmatch(task_id):
        attempt["state"] = "submission_unknown"
        attempt["updated_at"] = utc_now()
        _save_mcp_attempt(path, attempt)
        raise ClientError("Video creation returned an invalid task id")
    attempt.update(state="confirmed", updated_at=utc_now(), video_task_id=task_id, response=result)
    _save_mcp_attempt(path, attempt)
    return {**result, "attempt_path": str(path), **shot_diagnostics}


def regenerate_2k_mcp(config: MCPConfig, args: argparse.Namespace) -> dict[str, Any]:
    project_id = _validate_project_id(args.project_id)
    idempotency_key = (args.idempotency_key or "").strip()
    if (
        not idempotency_key
        or len(idempotency_key) > 128
        or any(ord(char) < 0x20 or ord(char) == 0x7F for char in idempotency_key)
    ):
        raise ClientError("idempotency_key is invalid")
    source_artifact_id = (args.source_artifact_id or "").strip()
    if not re.fullmatch(r"art_[0-9a-f]{32}", source_artifact_id):
        raise ClientError("source_artifact_id must be a fixed project Artifact ID (art_<32hex>)")
    inventory = check_mcp_tools(config)
    if "video.regenerate_2k" not in inventory["tools"]:
        raise ClientError("Host has no registered video.regenerate_2k tool")
    capabilities = inventory.get("capabilities") or {}
    regen_cap = capabilities.get("postprocess", {}).get("regenerate_2k", {})
    if not regen_cap.get("configured") or regen_cap.get("readiness") not in {"ready", "scaled_to_zero"}:
        raise ClientError("regenerate-2k requires a ready open_h3_2k_ic capability")
    request: dict[str, Any] = {
        "project_id": project_id,
        "idempotency_key": idempotency_key,
        "source_artifact_id": source_artifact_id,
        "profile": "open_h3_2k_ic",
    }
    grid_mode = getattr(args, "grid_mode", None)
    if grid_mode is not None:
        if grid_mode not in {"budget_1440p", "exact_2x"}:
            raise ClientError("--grid-mode must be budget_1440p or exact_2x")
        request["grid_mode"] = grid_mode
    prompt = getattr(args, "prompt", None)
    if prompt is not None:
        cleaned_prompt = prompt.strip()
        if not cleaned_prompt:
            raise ClientError("--prompt must not be empty when provided")
        request["prompt"] = cleaned_prompt
    seed = getattr(args, "seed", None)
    if seed is not None:
        if type(seed) is not int or not 0 <= seed <= 4294967295:
            raise ClientError("--seed must be an integer in [0, 4294967295]")
        request["seed"] = seed
    if getattr(args, "interpolate", False):
        interpolation = capabilities.get("postprocess", {}).get("interpolate", {})
        if not interpolation.get("configured") or interpolation.get("readiness") != "ready":
            raise ClientError("--interpolate requires a ready H3-Sing rife_2x capability")
        request["postprocess"] = {"interpolate": {"profile": "rife_2x"}}
    return _submit_artifact_edit(config, args, inventory, request, "video.regenerate_2k")


def character_swap_mcp(config, args):
    project_id = _validate_project_id(args.project_id)
    request = {key: getattr(args, key) for key in (
        "source_artifact_id", "character_image_artifact_id", "idempotency_key", "prompt",
        "character_lora_version", "turbo_variant", "lora_strength", "resolution_preset", "seed")}
    request["project_id"] = project_id
    inventory = check_mcp_tools(config)
    if args.preflight_only:
        payload = {k: v for k, v in request.items() if k != "idempotency_key"}
        validate_tool(inventory, "video.preflight", payload)
        return _call_inventory_tool(config, inventory, "video.preflight", payload)
    return _submit_artifact_edit(config, args, inventory, request, "video.character_swap")


def motion_transfer_mcp(config, args):
    request = {"project_id": _validate_project_id(args.project_id)}
    for key in ("source_artifact_id", "character_image_artifact_id", "environment_mode",
                "environment_image_artifact_id", "prompt", "audio_mode", "quality_preset", "seed"):
        value = getattr(args, key)
        if value is not None:
            request[key] = value
    outfit = getattr(args, "outfit_image_artifact_id", None)
    if outfit is not None:
        request["outfit_image_artifact_id"] = outfit
    inventory = check_mcp_tools(config, motion_transfer=True)
    if args.preflight_only:
        payload = {**request, "operation": "motion_transfer"}
        validate_tool(inventory, "video.preflight", payload)
        return _call_inventory_tool(config, inventory, "video.preflight", payload)
    request["idempotency_key"] = args.idempotency_key
    return _submit_artifact_edit(config, args, inventory, request, "video.motion_transfer")


def _submit_artifact_edit(config, args, inventory, request, tool):
    project_id = request["project_id"]
    idempotency_key = request["idempotency_key"]
    supports_title = "title" in inventory.get("schemas", {}).get(tool, {}).get("properties", {})
    naming = {"title": args.title} if getattr(args, "title", None) is not None and supports_title else {}
    try:
        validate_tool(inventory, tool, {**request, **naming})
    except ValueError as exc:
        raise ClientError(str(exc)) from exc
    attempt = {
        "schema_version": 1,
        "state": "submitting",
        "created_at": utc_now(),
        "request": request,
        "title_snapshot": getattr(args, "title", None),
    }
    path = _mcp_attempt_path(config, project_id, idempotency_key)
    if path.exists():
        previous = json.loads(path.read_text(encoding="utf-8"))
        if previous.get("request") != request:
            raise ClientError("idempotency key already belongs to different inputs")
        if previous.get("video_task_id"):
            return {**previous["response"], "attempt_path": str(path)}
        raise ClientError("Submission is unresolved; retain the original attempt and reconcile it before retrying")
    preflight_props = inventory.get("schemas", {}).get("video.preflight", {}).get("properties", {})
    if tool == "video.motion_transfer" and ("video.preflight" not in inventory["tools"] or "operation" not in preflight_props or "source_artifact_id" not in preflight_props):
        raise ClientError("Host does not advertise motion-transfer preflight")
    if "video.preflight" in inventory["tools"] and "source_artifact_id" in preflight_props:
        preflight = {k: v for k, v in request.items() if k != "idempotency_key"}
        if tool == "video.motion_transfer":
            preflight["operation"] = "motion_transfer"
        try:
            validate_tool(inventory, "video.preflight", preflight)
        except ValueError as exc:
            raise ClientError(str(exc)) from exc
        attempt["preflight"] = _call_inventory_tool(config, inventory, "video.preflight", preflight)
        quote = attempt["preflight"]
        if tool == "video.motion_transfer" and isinstance(quote.get("error"), dict):
            raise MCPToolError({**quote["error"], "accepted": False})
        if tool == "video.motion_transfer" and not isinstance(quote.get("can_submit"), bool):
            raise ProtocolError("Motion-transfer preflight returned no submission decision")
        if quote.get("can_submit") is False:
            reason = quote.get("blocked_reason") or quote.get("reason_code") or "preflight_blocked"
            error = quote.get("error") or {
                "code": reason,
                "message": quote.get("message") or str(reason),
                "source": tool.removeprefix("video."),
                "retryable": False,
                "accepted": False,
            }
            raise MCPToolError(error if isinstance(error, dict) else {"code": "preflight_blocked", "message": str(error), "accepted": False})
    _save_mcp_attempt(path, attempt)
    try:
        result = _call_inventory_tool(config, inventory, tool, {**request, **naming})
        if getattr(args, "title", None) is not None and not supports_title:
            result = {**result, "title_warning": "host_does_not_support_title; requested title was not saved"}
    except Exception as exc:
        attempt["state"] = "rejected" if isinstance(exc, MCPToolError) and exc.error.get("accepted") is False else "submission_unknown"
        if isinstance(exc, MCPToolError):
            attempt["error"] = exc.error
        attempt["updated_at"] = utc_now()
        _save_mcp_attempt(path, attempt)
        raise
    task_id = result.get("video_task_id") or result.get("task_id")
    if not isinstance(task_id, str) or not MCP_TASK_ID_PATTERN.fullmatch(task_id):
        attempt["state"] = "submission_unknown"
        attempt["updated_at"] = utc_now()
        _save_mcp_attempt(path, attempt)
        raise ClientError(f"{tool} returned an invalid task id")
    attempt.update(state="confirmed", updated_at=utc_now(), video_task_id=task_id, response=result)
    _save_mcp_attempt(path, attempt)
    return {**result, "attempt_path": str(path)}


def _delivery_recovery_guidance(delivery: dict[str, Any]) -> dict[str, Any] | None:
    if delivery.get("status") != "failed":
        return None
    m1 = delivery.get("source_artifact_id")
    m2 = delivery.get("regenerate_2k_artifact_id")
    stage = delivery.get("stage")
    if not (m1 or m2 or stage in {"regenerate_2k", "interpolation"}):
        return None
    if stage == "interpolation" and m2:
        return {
            "failed_stage": "interpolation",
            "retained_artifacts": {"source_artifact_id": m1, "regenerate_2k_artifact_id": m2},
            "recommended_tool": "video.interpolate",
            "recommended_source_artifact_id": m2,
            "do_not_rerun_generation": True,
            "message": (
                f"P3 interpolation failed; M1 ({m1}) and M2 2K 24FPS ({m2}) are preserved. "
                f"Retry video.interpolate directly on source_artifact_id={m2}; do NOT re-run P1 generation or P2 2K regeneration."
            ),
        }
    if stage == "regenerate_2k" and m1:
        return {
            "failed_stage": "regenerate_2k",
            "retained_artifacts": {"source_artifact_id": m1, "regenerate_2k_artifact_id": None},
            "recommended_tool": "video.regenerate_2k",
            "recommended_source_artifact_id": m1,
            "do_not_rerun_generation": True,
            "message": (
                f"P2 2K regeneration failed; M1 ({m1}) is preserved. "
                f"Retry video.regenerate_2k directly on source_artifact_id={m1}; do NOT re-run P1 generation."
            ),
        }
    if stage == "interpolation" and m1:
        return {
            "failed_stage": "interpolation",
            "retained_artifacts": {"source_artifact_id": m1, "regenerate_2k_artifact_id": None},
            "recommended_tool": "video.interpolate",
            "recommended_source_artifact_id": m1,
            "do_not_rerun_generation": True,
            "message": (
                f"Interpolation failed; M1 ({m1}) is preserved. "
                f"Retry video.interpolate directly on source_artifact_id={m1}; do NOT re-run P1 generation."
            ),
        }
    return None


def mcp_status(config: MCPConfig, task_id: str) -> dict[str, Any]:
    return call_mcp_tool(config, "video.status", {"video_task_id": _validate_mcp_task_id(task_id)})


def mcp_result(config: MCPConfig, task_id: str) -> dict[str, Any]:
    return call_mcp_tool(config, "video.result", {"video_task_id": _validate_mcp_task_id(task_id)})


def _file_sha256(path: Path) -> str:
    """Hash bounded chunks on every supported Python version (including 3.10)."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(512 * 1024):
            digest.update(block)
    return digest.hexdigest()


def download_mcp_result(config: MCPConfig, result: dict[str, Any], output: str) -> dict[str, Any]:
    """Download a native fixed Artifact without overwriting a different local file."""
    delivery = result.get("delivery")
    download_doc = result
    if isinstance(delivery, dict):
        d_status = delivery.get("status")
        if d_status in {"queued", "running"}:
            raise ClientError("Postprocess delivery is still in progress; wait for delivery.status=succeeded")
        if d_status == "failed":
            guidance = _delivery_recovery_guidance(delivery)
            detail = guidance["message"] if guidance else "Postprocess delivery failed; final_artifact_id is unavailable"
            raise ClientError(detail)
        if d_status == "succeeded" and isinstance(delivery.get("result"), dict) and delivery.get("final_artifact_id"):
            d_res = delivery["result"]
            # A postprocessed result must never inherit the source version.
            result_source = {k: v for k, v in result.items() if k not in ("content_ref", "access", "station_receipt")}
            download_doc = {
                **result_source,
                **d_res,
                "artifact_id": delivery["final_artifact_id"],
                "project_id": d_res.get("project_id") or result.get("project_id"),
                "video_task_id": d_res.get("video_task_id") or result.get("video_task_id") or result.get("task_id"),
            }
    media = download_doc.get("media", {})
    digest, size = media.get("sha256"), media.get("size")
    if (download_doc.get("status") != "succeeded" or
            not isinstance(digest, str) or not SHA256_PATTERN.fullmatch(digest) or
            type(size) is not int or not 0 < size <= MAX_DOWNLOAD_BYTES):
        raise ClientError("A completed native Artifact with verified media is required")
    destination = Path(output).expanduser()
    if destination.is_symlink():
        raise ClientError("Output is a symlink")
    destination.parent.mkdir(parents=True, exist_ok=True)
    def matches(path):
        if not path.is_file() or path.stat().st_size != size:
            return False
        return _file_sha256(path) == digest
    if download_doc.get("content_ref") and matches(destination):
        request = _fixed_request(download_doc, "metadata")
        version = call_mcp_tool(config, "artifact.read", request).get("version")
        if (not isinstance(version, dict) or version.get("sha256") != digest or version.get("size") != size
                or any(version.get(k) != v for k, v in request["content_ref"].items())):
            raise ClientError("Different fixed download version")
        _validate_downloaded_video(destination)
        return {**result, "download": _video_receipt(destination, download_doc, digest, size)}
    # Authorize even when reusing an existing matching download.
    with tempfile.TemporaryDirectory(prefix=".video-download-", dir=destination.parent) as directory:
        staged = Path(directory) / "video.mp4"
        if download_doc.get("content_ref"):
            _download_content_ref(config, download_doc, staged)
        else:
            _download_native_result(config, download_doc, staged)
        if not matches(staged):
            raise ClientError("Downloaded Artifact does not match Video media")
        _validate_downloaded_video(staged)
        try:
            # Link is atomic and fails if the destination already exists.
            os.link(staged, destination)
        except FileExistsError:
            if destination.is_symlink() or not matches(destination):
                raise ClientError("Output exists with different content") from None
    return {**result, "download": _video_receipt(destination, download_doc, digest, size)}


def _video_receipt(destination, document, digest, size):
    identity = document.get("station_receipt")
    if document.get("content_ref"):
        ref = _fixed_request(document, "metadata")["content_ref"]
        identity = dict(artifact_id="vfa1_" + ref["version_id"], sha256=digest, size=size)
    if not identity:
        if Path(str(destination) + ".json").exists():
            raise ClientError("Unregistered result has a conflicting receipt")
        return dict(verified=True, artifact_id=document.get("artifact_id"), sha256=digest,
                    size=size, registration="not_archived", path=str(destination))
    try:
        info = artifact_reuse.receipt(identity)
        if info["sha256"] != digest or info["size"] != size:
            raise ClientError("Receipt does not describe the selected video")
        path, meta = artifact_reuse.save_receipt(destination, info)
        return dict(verified=True, path=str(path), sidecar=str(meta), **info)
    except (ValueError, OSError) as error:
        raise ClientError("Incomplete video delivery. Recover receipt before reuse") from error


def _download_native_result(config: MCPConfig, result: dict[str, Any], destination: Path) -> None:
    """Use the existing Studio native-media proxy without inventing a ContentRef."""
    artifact_id = result.get("artifact_id")
    task_id = result.get("video_task_id") or result.get("task_id")
    if (not isinstance(artifact_id, str) or not re.fullmatch(r"art_[0-9a-f]{32}", artifact_id)
            or not isinstance(task_id, str) or not MCP_TASK_ID_PATTERN.fullmatch(task_id)
            or not isinstance(result.get("project_id"), str) or not PROJECT_ID_PATTERN.fullmatch(result["project_id"])):
        raise ClientError("Native video result is missing its fixed task, project or Artifact identity")
    path = "/artifacts/" + artifact_id + "/content"
    if result.get("download_path") != path:
        raise ClientError("Native video download path does not match its Artifact")
    endpoint = urllib.parse.urlsplit(_validate_mcp_url(config.url))
    url = urllib.parse.urlunsplit((endpoint.scheme, endpoint.netloc, path, "", ""))
    expected = result["media"]["size"]
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + config.token,
        "Accept": "video/mp4", "User-Agent": "VerdantFlare-VideoClient/1.0"})
    started = time.monotonic()
    try:
        with _mcp_opener().open(request, timeout=120) as response:
            if (response.status != 200 or response.headers.get("Content-Encoding")
                    or response.headers.get("Content-Type", "").split(";", 1)[0] != "video/mp4"
                    or response.headers.get("Content-Length") != str(expected)):
                raise ClientError("Native video response metadata does not match the result")
            count = 0
            with destination.open("xb") as stream:
                while chunk := response.read(min(1024 * 1024, expected - count + 1)):
                    count += len(chunk)
                    if count > expected or time.monotonic() - started > DOWNLOAD_TIMEOUT_SECONDS:
                        raise ClientError("Native video download exceeds its declared bounds")
                    stream.write(chunk)
            if count != expected:
                raise ClientError("Native video download is incomplete")
    except urllib.error.HTTPError as exc:
        raise ClientError(f"Studio native video download returned HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ClientError("Studio native video download is unavailable") from None


def resume_mcp(config: MCPConfig, task_id: str, poll_interval: float, timeout: float) -> dict[str, Any]:
    task_id = _validate_mcp_task_id(task_id)
    if poll_interval < 1 or timeout < poll_interval:
        raise ClientError("poll interval and timeout are invalid")
    deadline = time.monotonic() + timeout
    while True:
        current = mcp_status(config, task_id)
        state = current.get("status")
        delivery = current.get("delivery")
        if delivery:
            delivery_state = delivery.get("status")
            if delivery_state in {"succeeded", "failed"}:
                resolved = mcp_result(config, task_id) if state == "succeeded" else current
                if isinstance(resolved.get("delivery"), dict):
                    guidance = _delivery_recovery_guidance(resolved["delivery"])
                    if guidance is not None:
                        return {**resolved, "recovery_guidance": guidance}
                return resolved
            if delivery_state not in {"queued", "running"}:
                raise ClientError("video.status returned an unknown delivery state")
        elif state == "succeeded":
            return mcp_result(config, task_id)
        if state in {"failed", "cancelled"}:
            return current
        err_code = current.get("error", {}).get("code") if isinstance(current.get("error"), dict) else None
        if (
            current.get("needs_attention") is True
            or current.get("runtime_stage") == "submission_unknown"
            or err_code in {"submission_unknown", "provider_auth_failed", "higgsfield_binding_changed"}
        ):
            return {**current, "needs_attention": True, "task_id": task_id}
        if state not in {"queued", "warming", "running", "succeeded"}:
            raise ClientError("video.status returned an unknown state")
        if time.monotonic() >= deadline:
            raise ClientError("task polling timed out; resume the same task id later")
        time.sleep(poll_interval)


def _fixed_request(document, mode):
    ref = document.get("content_ref")
    uuid7 = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
    if not isinstance(ref, dict) or set(ref) != {"store_id", "artifact_id", "version_id"} or any(
        not isinstance(v, str) or not uuid7.fullmatch(v) for v in ref.values()
    ):
        raise ClientError("content_ref must contain fixed store_id, artifact_id and version_id UUIDv7 values")
    request = {"mode": mode, "content_ref": ref}
    access = document.get("access")
    if access is not None:
        if not isinstance(access, dict) or set(access) not in (
            {"project_id", "project_revision_id"}, {"asset_id", "asset_version_id"}
        ) or any(not isinstance(v, str) or not uuid7.fullmatch(v) for v in access.values()):
            raise ClientError("access must identify a fixed project revision or asset version")
        request["access"] = access
    return request


def _download_content_ref(config: MCPConfig, document: dict[str, Any], destination: Path | None = None) -> tuple[bytes, dict[str, str]]:
    """Read a fixed version through Studio; larger media streams to a private file."""
    request = _fixed_request(document, "download")
    ref, access = request["content_ref"], request.get("access")
    result = call_mcp_tool(config, "artifact.read", request)
    version = result.get("version", {})
    if not isinstance(version, dict) or any(version.get(k) != v for k, v in ref.items()):
        raise ClientError("Artifact returned a different fixed version")
    size, digest = version.get("size"), version.get("sha256")
    limit = MAX_DOWNLOAD_BYTES if destination is not None else MAX_IMAGE_BYTES
    allowed_mimes = {"image/png", "image/jpeg", "image/webp", "video/mp4", "audio/wav", "audio/x-wav", "audio/mpeg"} if destination else MIME_TYPES["image"]
    if (type(size) is not int or not 0 < size <= limit or
        not isinstance(digest, str) or not SHA256_PATTERN.fullmatch(digest) or
        version.get("mime") not in allowed_mimes):
        raise ClientError("Controlled media format or size exceeds the selected import adapter")
    path = result.get("content_path")
    if not isinstance(path, str):
        raise ClientError("Artifact returned no controlled content path")
    parsed = urllib.parse.urlsplit(path)
    expected_query = {"store_id": [ref["store_id"]], "artifact_id": [ref["artifact_id"]]}
    expected_query.update({k: [v] for k, v in (access or {}).items()})
    if (parsed.scheme or parsed.netloc or parsed.fragment or
        parsed.path != f"/v2/artifacts/{ref['version_id']}/content" or
        urllib.parse.parse_qs(parsed.query, keep_blank_values=True) != expected_query):
        raise ClientError("Artifact returned an unexpected controlled content path")
    origin = urllib.parse.urlsplit(config.url)
    url = urllib.parse.urlunsplit((origin.scheme, origin.netloc, parsed.path, parsed.query, ""))
    download = urllib.request.Request(url, headers={"Authorization": f"Bearer {config.token}", "Accept": "application/octet-stream"})
    try:
        with _mcp_opener().open(download, timeout=60) as response:
            if response.status != 200:
                raise ClientError("Controlled image download failed")
            if destination is None:
                content = response.read(limit + 1)
                downloaded, actual_digest = len(content), hashlib.sha256(content).hexdigest()
            else:
                content, downloaded, checksum = b"", 0, hashlib.sha256()
                with destination.open("xb") as target:
                    os.chmod(destination, 0o600)
                    while block := response.read(512 * 1024):
                        downloaded += len(block)
                        if downloaded > size:
                            raise ClientError("Controlled media exceeds its declared size")
                        checksum.update(block)
                        target.write(block)
                actual_digest = checksum.hexdigest()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ClientError("Controlled image download failed; retain the fixed ContentRef") from exc
    if downloaded != size or actual_digest != digest:
        raise ClientError("Controlled image download size or SHA-256 mismatch")
    return content, ref


def _chunk_import(config: MCPConfig, *, project_id: str, filename: str, digest: str,
                  path: Path, purpose: str, source_ref=None, limits=None) -> dict[str, Any]:
    limits = limits or {}
    file_max = limits.get("max_file_bytes", MAX_DOWNLOAD_BYTES)
    chunk_max = limits.get("max_chunk_bytes", 512 * 1024)
    if type(file_max) is not int or file_max <= 0 or type(chunk_max) is not int or chunk_max <= 0:
        raise ClientError("Host import limits are invalid")
    file_max = min(file_max, MAX_DOWNLOAD_BYTES)
    chunk_max = min(chunk_max, 512 * 1024)
    size = path.stat().st_size
    if not 0 < size <= file_max:
        raise ClientError(f"Import size exceeds the host/client transport limit of {file_max} bytes")
    checksum = _file_sha256(path)
    if checksum != digest:
        raise ClientError("Local media does not match expected sha256")
    metadata = dict(project_id=project_id, filename=filename, size=size, sha256=digest,
                    purpose=purpose, source_content_ref=source_ref)
    key = hashlib.sha256(json.dumps(metadata, sort_keys=True).encode()).hexdigest()
    state_path = config.state_dir / "mcp-imports" / ("upload-" + key + ".json")
    # prepare reuses its durable identity and offset, including a lost response.
    status = call_mcp_tool(config, "video.import_prepare", {**metadata, "idempotency_key": "import-" + key})
    identity = status.get("import_id")
    if not isinstance(identity, str) or not re.fullmatch(r"imp_[0-9a-f]{32}", identity):
        raise ClientError("Import returned an invalid identity")
    args = {"project_id": project_id, "import_id": identity}
    _save_mcp_attempt(state_path, {**metadata, **args, "status": status.get("status"), "project_archive_status": "not_archived"})
    with path.open("rb") as stream:
        while status.get("status") != "committed":
            offset, block_size = status.get("offset"), status.get("chunk_max_bytes")
            if type(offset) is not int or not 0 <= offset <= size or type(block_size) is not int or block_size <= 0:
                raise ClientError("Import returned invalid upload bounds")
            if offset == size:
                break
            stream.seek(offset)
            content = stream.read(min(block_size, chunk_max, size - offset))
            if not content:
                raise ClientError("Import source changed during upload")
            status = call_mcp_tool(config, "video.import_chunk", {**args, "offset": offset,
                "content_base64": base64.b64encode(content).decode(), "sha256": hashlib.sha256(content).hexdigest()})
            if status.get("offset") != offset + len(content):
                raise ClientError("Import returned an unexpected offset; resume using the same source")
    result = call_mcp_tool(config, "video.import_commit", args)
    artifact = result.get("artifact", {})
    if (result.get("status") != "committed" or artifact.get("size") != size
        or artifact.get("sha256") != digest or artifact.get("project_id") != project_id):
        raise ClientError("Committed import does not match the fixed source")
    _save_mcp_attempt(state_path, {**metadata, **args, "status": "committed", "artifact": artifact,
                                   "project_archive_status": "not_archived"})
    return result


def _station_put(config, path, stream, size):
    origin = urllib.parse.urlsplit(config.url)
    url = urllib.parse.urlunsplit((origin.scheme, origin.netloc, path, "", ""))
    request = urllib.request.Request(url, data=stream, method="PUT", headers={
        "Authorization": "Bearer " + config.token, "Content-Length": str(size),
        "Content-Type": "application/octet-stream"})
    try:
        with _mcp_opener().open(request, timeout=120) as response:
            if response.status not in (200, 201, 202, 204):
                raise ClientError("Resume the original Station import")
    except OSError as error:
        raise ClientError("Resume the original Station import") from error


def _station_reference(config, inventory, args, project_id, digest, document):
    properties = inventory.get("schemas", {}).get("video.import_prepare", {}).get("properties", {})
    if "artifact_id" not in properties or "artifact.lookup" not in inventory["tools"]:
        raise ClientError("Station reference binding unavailable. Do not resend media bytes")

    def call(name, params):
        if name not in inventory["tools"]:
            raise ClientError("Required Station tool unavailable")
        return _call_inventory_tool(config, inventory, name, params)

    local = {}
    expected = None
    ident = getattr(args, "artifact_id", None)
    if args.content_ref_file:
        if "content_ref" in document:
            request = _fixed_request(document, "metadata")
            version = call("artifact.read", request).get("version")
            ref = request["content_ref"]
            if not isinstance(version, dict) or any(version.get(k) != v for k, v in ref.items()):
                raise ClientError("Wrong fixed version")
            expected = artifact_reuse.receipt({**version, "artifact_id": "vfa1_" + ref["version_id"]})
        else:
            expected = artifact_reuse.receipt(document)
        ident = expected["artifact_id"]
    elif args.file:
        path = Path(args.file)
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
                ".mp4": "video/mp4", ".wav": "audio/wav", ".mp3": "audio/mpeg"}.get(Path(args.filename).suffix.lower())
        limits = (inventory.get("capabilities") or {}).get("chunk_import") or {}
        limit = limits.get("max_file_bytes", MAX_DOWNLOAD_BYTES)
        if type(limit) is not int or not 0 < path.stat().st_size <= min(limit, MAX_DOWNLOAD_BYTES):
            raise ClientError("File exceeds the host/client transport limit")
        if not mime or _file_sha256(path) != digest:
            raise ClientError("Invalid file or digest")
        local = dict(path=path, mime=mime, confirmed_sha256=digest,
                     write_id=lambda sha: artifact_reuse.import_write_id(config.state_dir / "mcp-imports", project_id, sha, mime),
                     put=lambda target, stream, size: _station_put(config, target, stream, size))
    info = artifact_reuse.resolve(call, project_id, artifact_id=ident, **local)
    if not info or (digest and info["sha256"] != digest) or (expected and expected != info):
        raise ClientError("Station reference mismatch")
    params = dict(project_id=project_id, filename=args.filename, purpose=args.purpose, **info)
    key = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()
    result = call("video.import_prepare", {**params, "idempotency_key": "station-" + key})
    if (result.get("status") != "committed" or result.get("source_verification") != "station_artifact"
            or any(result.get(k) != v for k, v in info.items()) or result.get("project_id") != project_id
            or not isinstance(result.get("artifact"), dict)
            or result["artifact"].get("size") != info["size"]):
        raise ClientError("Station binding was not verified")
    return result, info


def import_mcp_artifact(config: MCPConfig, args: argparse.Namespace) -> dict[str, Any]:
    project_id = _validate_project_id(args.project_id)
    digest = args.sha256.strip().lower()
    if (digest or args.file or args.source_url) and not SHA256_PATTERN.fullmatch(digest):
        raise ClientError("sha256 must contain exactly 64 hexadecimal characters")
    inventory = check_mcp_tools(config)
    ref, result, info = None, None, None
    document = {}
    if not args.source_url:
        try:
            if args.content_ref_file:
                document = json.loads(Path(args.content_ref_file).read_text(encoding="utf-8"))
                if not isinstance(document, dict) or ("artifact_id" in document and "content_ref" in document):
                    raise ClientError("Choose one reference format")
                ref = document.get("content_ref")
            result, info = _station_reference(config, inventory, args, project_id, digest, document)
            digest = info["sha256"]
        except (OSError, ValueError, KeyError) as error:
            raise ClientError("Station reference unavailable. Recover before retrying") from error
    else:
        if "video.import" not in inventory["tools"]:
            raise ClientError("Video URL import unavailable")
        request = {"project_id": project_id, "filename": args.filename, "expected_sha256": digest}
        source = urllib.parse.urlsplit(args.source_url)
        if source.scheme != "https" or not source.hostname or source.username or source.password or source.fragment:
            raise ClientError("source_url must be an absolute HTTPS URL")
        request["source_url"] = args.source_url
    if result is None:
        result = call_mcp_tool(config, "video.import", request)
    artifact = result.get("artifact", {})
    if (not isinstance(artifact, dict) or artifact.get("sha256") != digest or
        artifact.get("project_id") != project_id or
        not re.fullmatch(r"art_[0-9a-f]{32}", str(artifact.get("artifact_id", "")))):
        raise ClientError("Video import returned an invalid artifact mapping")
    mapping = {"project_id": project_id, "source_content_ref": ref,
               "source_access": document.get("access") if ref else None,
               "video_artifact_id": artifact["artifact_id"], "sha256": digest, "size": artifact.get("size"),
               "import_id": result.get("import_id"), "media": result.get("media"), "project_archive_status": "not_archived"}
    if info:
        mapping.update(info, project_archive_status="referenced")
    path = config.state_dir / "mcp-imports" / f"{artifact['artifact_id']}.json"
    _save_mcp_attempt(path, mapping)
    return {**result, "mapping": mapping, "mapping_path": str(path)}


def _utc_after(seconds: int) -> str:
    value = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=seconds)
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_utc(value: Any) -> dt.datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(dt.timezone.utc)


def redact_message(message: str) -> str:
    message = re.sub(r"(?i)https?://[^\s<>\"']+", "[redacted URL]", message)
    message = re.sub(r"Bearer\s+\S+", "Bearer [redacted]", message, flags=re.IGNORECASE)
    message = re.sub(r'''(?i)(["']?(?:api[_-]?key|access[_-]?key|secret[_-]?key|authorization|token|password|cookie|secret)["']?\s*[:=]\s*)["']?[^\s,;"']+["']?''', r"\1[redacted]", message)
    message = re.sub(r"(?i)(api[_-]?key|access[_-]?key|secret[_-]?key|authorization)=?\s*[^\s,;]+", r"\1=[redacted]", message)
    message = re.sub(r"(?i)(token|password|cookie|secret)\s*[:=]\s*[^\s,;]+", r"\1=[redacted]", message)
    message = re.sub(r"(?:[A-Za-z]:[\\/]|/(?:home|root|tmp|var|srv|app|run|etc|Users)/)[^\s,;]+", "[redacted path]", message)
    message = re.sub(r"[\x00-\x1f\x7f]", " ", message)
    return message[:500]


def _public_host(host: str) -> bool:
    if os.environ.get("VERDANTFLARE_VIDEO_TEST_MODE") == "1" and host in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise ClientError(f"cannot resolve media host {host}") from exc
    for address in addresses:
        parsed = ipaddress.ip_address(address)
        if not parsed.is_global:
            raise ClientError(f"media host resolves to a private address: {host}")
    return True


def validate_external_url(value: str, *, result=False) -> str:
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
        raise ClientError("media URL contains control characters")
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.fragment:
        if not (os.environ.get("VERDANTFLARE_VIDEO_TEST_MODE") == "1" and parsed.hostname in {"localhost", "127.0.0.1"}):
            raise ClientError("media URL must be HTTPS without credentials or fragment")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ClientError("media URL has an invalid port") from exc
    if port not in (None, 443) and os.environ.get("VERDANTFLARE_VIDEO_TEST_MODE") != "1":
        raise ClientError("media URL must use HTTPS port 443")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise ClientError("media URL host is required")
    _public_host(host)
    return value


def _media_magic(kind: str, header: bytes) -> bool:
    if kind == "image":
        return header.startswith(b"\xff\xd8\xff") or header.startswith(b"\x89PNG\r\n\x1a\n") or header.startswith(b"RIFF") and header[8:12] == b"WEBP"
    if kind == "audio":
        return header.startswith(b"ID3") or header.startswith(b"RIFF") and header[8:12] == b"WAVE" or header.startswith(b"\xff\xfb")
    if kind == "video":
        return len(header) >= 12 and header[4:8] == b"ftyp" or header.startswith(b"\x1aE\xdf\xa3")
    return False


def validate_local_media(kind: str, source: str) -> Media:
    path = Path(source).expanduser()
    if not path.exists() or not path.is_file():
        raise ClientError(f"media file does not exist or is not a regular file: {source}")
    if path.is_symlink():
        raise ClientError(f"media symlinks are not accepted: {source}")
    extension = path.suffix.lower()
    if extension not in EXTENSIONS[kind]:
        raise ClientError(f"unsupported {kind} extension: {source}")
    initial_stat = path.stat()
    size = initial_stat.st_size
    limits = {"image": MAX_IMAGE_BYTES, "audio": MAX_AUDIO_BYTES, "video": MAX_VIDEO_BYTES}
    if size <= 0 or size > limits[kind]:
        raise ClientError(f"{kind} file size is outside the v1 limit: {source}")
    with path.open("rb") as stream:
        header = stream.read(512)
    if not _media_magic(kind, header):
        raise ClientError(f"{kind} file content does not match its extension: {source}")
    final_stat = path.stat()
    fingerprint = (initial_stat.st_dev, initial_stat.st_ino, initial_stat.st_size, initial_stat.st_mtime_ns)
    final_fingerprint = (final_stat.st_dev, final_stat.st_ino, final_stat.st_size, final_stat.st_mtime_ns)
    if final_fingerprint != fingerprint:
        raise ClientError(f"media file changed during validation: {source}")
    return Media(kind=kind, source=str(path.resolve()), size=size, fingerprint=fingerprint)


def collect_media(args: argparse.Namespace) -> list[Media]:
    media: list[Media] = []
    for kind in ("image", "video", "audio"):
        local_values = getattr(args, kind, []) or []
        url_values = getattr(args, f"{kind}_url", []) or []
        for source in local_values:
            media.append(validate_local_media(kind, source))
        for url in url_values:
            media.append(Media(kind=kind, source=validate_external_url(url), url=url))
    counts = {kind: sum(item.kind == kind for item in media) for kind in EXTENSIONS}
    if counts["image"] > MAX_IMAGE_COUNT:
        raise ClientError("at most 9 image references are supported")
    if counts["audio"] > MAX_AUDIO_COUNT:
        raise ClientError("v1 supports at most 1 audio reference")
    if counts["video"] > MAX_VIDEO_COUNT:
        raise ClientError("v1 supports at most 3 video references")
    if sum(item.size for item in media) > MAX_LOCAL_TOTAL_BYTES:
        raise ClientError("local media exceeds the 48 MiB request limit")
    return media


def build_payload(prompt: str, media_urls: Iterable[Media], *, duration: int, ratio: str, generate_audio: bool, watermark: bool) -> dict[str, Any]:
    prompt = prompt.strip()
    if not prompt:
        raise ClientError("prompt must not be empty")
    if not 1 <= duration <= 15:
        raise ClientError("duration must be between 1 and 15 seconds")
    if ratio not in ALLOWED_RATIOS:
        raise ClientError(f"unsupported ratio: {ratio}")
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for media in media_urls:
        if not media.url:
            raise ClientError("media must be uploaded before request construction")
        key = f"{media.kind}_url"
        content.append({"type": key, key: {"url": media.url}})
    return {
        "model": "verdantflare-sd2",
        "messages": [{"role": "user", "content": content}],
        "duration": duration,
        "ratio": ratio,
        "generate_audio": generate_audio,
        "watermark": watermark,
    }


def _object_url(config: Config, key: str) -> str:
    return config.s3_public_base_url.rstrip("/") + "/" + "/".join(urllib.parse.quote(part, safe="") for part in key.split("/"))


def _ownership_proof(config: Config, bucket: str, key: str) -> str:
    message = f"verdantflare-video-owned\0{bucket}\0{key}".encode("utf-8")
    return hmac.new(config.s3_secret_key.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _owned_object_record(config: Config, key: str) -> dict[str, Any]:
    return {
        "bucket": config.s3_bucket,
        "key": key,
        "ownership_proof": _ownership_proof(config, config.s3_bucket, key),
        "planned_at": utc_now(),
        "uploaded_at": None,
        "delete_after": _utc_after(UPLOAD_HARD_TTL_SECONDS),
        "upload_state": "PENDING",
        "cleanup_state": "PENDING",
        "cleaned_at": None,
    }


def _is_owned_object(config: Config, item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    bucket = item.get("bucket")
    key = item.get("key")
    proof = item.get("ownership_proof")
    if bucket != config.s3_bucket or not isinstance(key, str) or not isinstance(proof, str):
        return False
    prefix = re.escape(config.object_prefix.rstrip("/"))
    if not re.fullmatch(prefix + r"/\d{4}-\d{2}-\d{2}/[0-9a-f]{32}\.[a-z0-9]+", key):
        return False
    expected = _ownership_proof(config, bucket, key)
    return hmac.compare_digest(proof, expected)


def _lifecycle_rule_values(rule: Any) -> tuple[str, int | None, str]:
    if not isinstance(rule, dict):
        return "", None, ""
    status = str(rule.get("Status", rule.get("status", ""))).lower()
    expiration = rule.get("Expiration", rule.get("expiration"))
    days: Any = None
    if isinstance(expiration, dict):
        days = expiration.get("Days", expiration.get("days"))
    if days is None:
        days = rule.get("ExpirationDays", rule.get("expiration_days"))
    if isinstance(days, bool) or not isinstance(days, int):
        days = None
    prefix = rule.get("Prefix", rule.get("prefix", ""))
    filter_value = rule.get("Filter", rule.get("filter"))
    if not prefix and isinstance(filter_value, dict):
        prefix = filter_value.get("Prefix", filter_value.get("prefix", ""))
    return status, days, str(prefix or "")


def _iter_lifecycle_rules(value: Any):
    if isinstance(value, list):
        for item in value:
            yield from _iter_lifecycle_rules(item)
        return
    if not isinstance(value, dict):
        return
    status, days, _prefix = _lifecycle_rule_values(value)
    if status and days is not None:
        yield value
    for key, nested in value.items():
        if str(key).lower() in {"rule", "rules", "lifecycle", "config", "configuration"}:
            yield from _iter_lifecycle_rules(nested)


def _lifecycle_documents(stdout: str) -> list[Any]:
    try:
        return [json.loads(stdout)]
    except json.JSONDecodeError:
        pass
    documents: list[Any] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            documents.append(json.loads(line))
        except json.JSONDecodeError:
            return []
    return documents


def verify_bucket_lifecycle(config: Config) -> int:
    """Read and verify an existing per-installation hard-TTL rule; never mutate it."""
    mc = ensure_mc(config)
    endpoint = urllib.parse.urlparse(config.s3_endpoint)
    credentials = f"{urllib.parse.quote(config.s3_access_key, safe='')}:{urllib.parse.quote(config.s3_secret_key, safe='')}"
    host_url = urllib.parse.urlunparse(endpoint._replace(netloc=f"{credentials}@{endpoint.netloc}"))
    with tempfile.TemporaryDirectory(prefix="vf-mc-") as mc_config:
        env = os.environ.copy()
        env["MC_CONFIG_DIR"] = mc_config
        env["MC_HOST_vfvideo"] = host_url
        try:
            result = subprocess.run(
                [str(mc), "ilm", "rule", "ls", f"vfvideo/{config.s3_bucket}", "--expiry", "--json"],
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ClientError("temporary input lifecycle could not be verified; no media was uploaded or submitted") from exc
    expected_prefix = config.object_prefix.rstrip("/")
    if result.returncode == 0:
        for document in _lifecycle_documents(result.stdout):
            for rule in _iter_lifecycle_rules(document):
                status, days, prefix = _lifecycle_rule_values(rule)
                if status == "enabled" and days == 7 and prefix.rstrip("/") == expected_prefix:
                    return days
    raise ClientError(
        "temporary input bucket requires an enabled lifecycle rule for this installation's upload prefix "
        "with expiration of exactly 7 days; ask the administrator to configure it; no media was uploaded or submitted"
    )


def _verify_uploaded_media(media: Media) -> None:
    if not media.url:
        raise ClientError("uploaded media URL is missing")
    url = validate_external_url(media.url)
    opener = urllib.request.build_opener(_ResultRedirectHandler())
    last_status = 0
    for delay in MEDIA_READINESS_DELAYS_SECONDS:
        if delay:
            time.sleep(delay)
        request = urllib.request.Request(url, headers={"Accept": "*/*", "Range": "bytes=0-511"})
        try:
            with opener.open(request, timeout=30) as response:
                last_status = response.status
                if last_status not in (200, 206):
                    continue
                content_type = (response.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if content_type and content_type not in MIME_TYPES[media.kind] and content_type != "application/octet-stream":
                    raise ClientError(f"uploaded {media.kind} response has an unexpected content type")
                header = response.read(512)
                if not _media_magic(media.kind, header):
                    raise ClientError(f"uploaded {media.kind} is not readable as the expected media type")
                return
        except urllib.error.HTTPError as exc:
            last_status = exc.code
            if exc.code not in (403, 404, 408, 409, 425, 429, 500, 502, 503, 504):
                break
        except (urllib.error.URLError, TimeoutError, OSError):
            last_status = 0
    detail = f" (HTTP {last_status})" if last_status else ""
    raise ClientError(f"uploaded media is not publicly readable before video submission{detail}; no video task was submitted")


def _media_upload_error(config: Config, stderr: str) -> str:
    detail = stderr.lower()
    if "nosuchbucket" in detail or "bucket does not exist" in detail or "specified bucket" in detail:
        return (
            f"media upload failed before video submission: bucket '{config.s3_bucket}' does not exist "
            "or has not been provisioned; ask the administrator to update the bootstrap configuration"
        )
    if "accessdenied" in detail or "access denied" in detail or "forbidden" in detail:
        return (
            f"media upload failed before video submission: access to bucket '{config.s3_bucket}' was denied; "
            "ask the administrator to provision access for this installation"
        )
    return f"media upload failed before video submission: {redact_message(stderr or 'object storage request failed')}"


def upload_media(config: Config, media: Media, *, record_upload=None) -> Media:
    if media.url:
        return media
    if Path(media.source).is_symlink():
        raise ClientError(f"media symlinks are not accepted: {media.source}")
    current = Path(media.source).stat()
    current_fingerprint = (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns)
    if media.fingerprint and current_fingerprint != media.fingerprint:
        raise ClientError(f"media file changed before upload: {media.source}")
    mc = ensure_mc(config)
    date = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    extension = Path(media.source).suffix.lower().lstrip(".")
    key = f"{config.object_prefix}/{date}/{uuid.uuid4().hex}.{extension}"
    endpoint = urllib.parse.urlparse(config.s3_endpoint)
    credentials = f"{urllib.parse.quote(config.s3_access_key, safe='')}:{urllib.parse.quote(config.s3_secret_key, safe='')}"
    host_url = urllib.parse.urlunparse(endpoint._replace(netloc=f"{credentials}@{endpoint.netloc}"))
    owned_object = _owned_object_record(config, key)
    if record_upload is None:
        raise ClientError("media upload requires a durable ownership manifest")
    record_upload(owned_object)
    with tempfile.TemporaryDirectory(prefix="vf-mc-") as mc_config:
        env = os.environ.copy()
        env["MC_CONFIG_DIR"] = mc_config
        env["MC_HOST_vfvideo"] = host_url
        try:
            result = subprocess.run(
                [str(mc), "cp", "--quiet", media.source, f"vfvideo/{config.s3_bucket}/{key}"],
                env=env,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ClientError("media upload failed") from exc
    if result.returncode != 0:
        raise ClientError(_media_upload_error(config, result.stderr or "mc failed"))
    owned_object["upload_state"] = "UPLOADED"
    owned_object["uploaded_at"] = utc_now()
    record_upload(owned_object)
    uploaded = Media(kind=media.kind, source=media.source, url=_object_url(config, key), size=media.size, object_key=key)
    _verify_uploaded_media(uploaded)
    return uploaded


def _delete_owned_object(config: Config, item: dict[str, Any]) -> bool:
    if not _is_owned_object(config, item):
        return False
    try:
        mc = ensure_mc(config)
    except (ConfigError, OSError):
        return False
    endpoint = urllib.parse.urlparse(config.s3_endpoint)
    credentials = f"{urllib.parse.quote(config.s3_access_key, safe='')}:{urllib.parse.quote(config.s3_secret_key, safe='')}"
    host_url = urllib.parse.urlunparse(endpoint._replace(netloc=f"{credentials}@{endpoint.netloc}"))
    target = f"vfvideo/{item['bucket']}/{item['key']}"
    try:
        with tempfile.TemporaryDirectory(prefix="vf-mc-") as mc_config:
            env = os.environ.copy()
            env["MC_CONFIG_DIR"] = mc_config
            env["MC_HOST_vfvideo"] = host_url
            result = subprocess.run(
                [str(mc), "rm", "--quiet", "--force", target],
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def cleanup_record_uploads(config: Config, record: dict[str, Any], *, force: bool = False) -> bool:
    cleanup = record.get("cleanup")
    if not isinstance(cleanup, dict) or not isinstance(cleanup.get("objects"), list):
        return False
    now = dt.datetime.now(dt.timezone.utc)
    changed = False
    for item in cleanup["objects"]:
        if not isinstance(item, dict) or item.get("cleanup_state") == "CLEANED":
            continue
        deadline = _parse_utc(item.get("delete_after"))
        if not force and (deadline is None or now < deadline):
            continue
        item["last_cleanup_at"] = utc_now()
        if _delete_owned_object(config, item):
            identity = item.get("ownership_proof")
            item.clear()
            item.update({"object_identity": identity, "cleanup_state": "CLEANED", "cleaned_at": utc_now()})
        else:
            item["cleanup_state"] = "PENDING"
            item["last_cleanup_error"] = "object_cleanup_failed"
        changed = True
    if changed:
        cleanup["updated_at"] = utc_now()
        record["updated_at"] = utc_now()
    return changed


def cleanup_expired_uploads(config: Config) -> None:
    for submission in list_submissions(config):
        request_id = submission["client_request_id"]
        try:
            with submission_lock(config, request_id):
                current = load_submission(config, request_id)
                force = current.get("submission_state") == "REJECTED"
                if cleanup_record_uploads(config, current, force=force):
                    save_submission(config, current)
        except (BusyTaskError, OSError, ValueError):
            continue
    for task in list_tasks(config):
        task_id = task["task_id"]
        try:
            with task_lock(config, task_id):
                current = load_task(config, task_id)
                force = current.get("status") in {"completed", "failed", "failure"}
                if cleanup_record_uploads(config, current, force=force):
                    save_task(config, current)
        except (BusyTaskError, OSError, ValueError):
            continue


def _json_body(data: bytes) -> Any:
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


class _ApiRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Allow same-origin read redirects; mutation redirects require recovery."""

    def __init__(self, host: str):
        super().__init__()
        self.host = host.lower().rstrip(".")
        self.max_redirections = 2

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.get_method().upper() not in {"GET", "HEAD"}:
            raise ClientError("API mutation redirected; recover the submission by client request id")
        parsed = urllib.parse.urlparse(newurl)
        host = (parsed.hostname or "").lower().rstrip(".")
        is_test = os.environ.get("VERDANTFLARE_VIDEO_TEST_MODE") == "1" and host in {"localhost", "127.0.0.1", "::1"}
        try:
            port = parsed.port
        except ValueError as exc:
            raise ClientError("API redirected to an invalid URL") from exc
        if host != self.host or (parsed.scheme != "https" and not is_test) or (port not in (None, 443) and not is_test) or parsed.username or parsed.password or parsed.fragment:
            raise ClientError("API redirected to an untrusted host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _ResultRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject redirects from the stable VerdantFlare result proxy."""

    def __init__(self, config: Config | None = None, task_id: str | None = None):
        super().__init__()
        self.max_redirections = 3
        self.config = config
        self.task_id = task_id

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ClientError("result download redirected; the stable API content proxy must respond directly")


def _api_opener(config: Config) -> urllib.request.OpenerDirector:
    host = urllib.parse.urlparse(config.api_base_url).hostname or ""
    return urllib.request.build_opener(_ApiRedirectHandler(host))


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        seconds = float(value)
        return max(0.0, min(120.0, seconds))
    except ValueError:
        pass
    try:
        date = email.utils.parsedate_to_datetime(value)
        if date is None:
            return None
        if date.tzinfo is None:
            date = date.replace(tzinfo=dt.timezone.utc)
        return max(0.0, min(120.0, (date - dt.datetime.now(dt.timezone.utc)).total_seconds()))
    except (TypeError, ValueError, OverflowError):
        return None


def api_request(config: Config, method: str, path: str, *, payload: dict[str, Any] | None = None, request_id: str | None = None) -> Any:
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Authorization": f"Bearer {config.api_key}", "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if request_id:
        headers["Idempotency-Key"] = request_id
        headers["X-Request-ID"] = request_id
    request = urllib.request.Request(config.api_base_url.rstrip("/") + path, data=body, headers=headers, method=method)
    try:
        with _api_opener(config).open(request, timeout=60) as response:
            return _json_body(response.read(4 * 1024 * 1024))
    except urllib.error.HTTPError as exc:
        response_body = exc.read(1024 * 1024)
        raise ApiError(exc.code, f"API returned HTTP {exc.code}", _json_body(response_body), _retry_after(exc.headers.get("Retry-After"))) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ApiError(0, "API request failed") from exc


def _error_summary(body: Any) -> str:
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            code = str(error.get("code", "api_error"))
            message = str(error.get("message", "request failed"))
            return redact_message(f"{code}: {message}")
        for key in ("message", "msg", "error"):
            if body.get(key):
                return redact_message(str(body[key]))
    return "request failed"


def _task_id_from_create(body: Any) -> str:
    if not isinstance(body, dict):
        raise ClientError("create response is not JSON object")
    task_id = body.get("id")
    if not isinstance(task_id, str) or not task_id:
        raise ClientError("create response does not contain a public task id")
    alternate = body.get("task_id")
    if alternate is not None and alternate != task_id:
        raise ClientError("create response id and task_id do not match")
    return task_id


def _api_error_code(body: Any) -> str:
    if not isinstance(body, dict):
        return ""
    error = body.get("error")
    if isinstance(error, dict):
        return str(error.get("code", ""))
    return str(body.get("code", ""))


def _query_submission_with_retries(config: Config, client_request_id: str, *, retry_limit: int | None = None) -> dict[str, Any]:
    failures = 0
    allowed_retries = config.retry_limit if retry_limit is None else retry_limit
    path = f"/video-submissions/{urllib.parse.quote(client_request_id, safe='')}"
    while True:
        try:
            body = api_request(config, "GET", path)
            if not isinstance(body, dict):
                raise ProtocolError("submission query response is not a JSON object")
            return body
        except ApiError as exc:
            if exc.status in (401, 403):
                raise ClientError("API authorization failed; reinstall configuration") from exc
            if exc.status == 404:
                raise ClientError("video submission was not found") from exc
            if exc.status not in (0, 408, 429) and not 500 <= exc.status < 600:
                raise ClientError(_error_summary(exc.body)) from exc
            failures += 1
            if failures > allowed_retries:
                raise ClientError("temporary submission query failures exceeded retry limit") from exc
            delay = exc.retry_after
            if delay is None:
                delay = min(120, max(1, config.poll_interval * (2 ** min(failures - 1, 5))) + random.random())
            time.sleep(delay)


def _apply_submission_view(submission: dict[str, Any], response: dict[str, Any]) -> str:
    request_id = response.get("client_request_id")
    if request_id != submission["client_request_id"]:
        raise ProtocolError("submission query returned a different client request id")
    state = str(response.get("submission_state", "")).upper()
    if state not in {"PREPARED", "SENDING", "CONFIRMED", "REJECTED", "UNKNOWN"}:
        raise ProtocolError("submission query returned an unknown state")
    public_task_id = response.get("public_task_id")
    if state == "CONFIRMED" and (not isinstance(public_task_id, str) or not public_task_id):
        raise ProtocolError("confirmed submission did not contain a public task id")
    submission["submission_state"] = state
    submission["updated_at"] = utc_now()
    submission["remote"] = {
        "billing_state": response.get("billing_state"),
        "created_at": response.get("created_at"),
        "updated_at": response.get("updated_at"),
    }
    if state == "CONFIRMED":
        submission["task_id"] = public_task_id
        submission["last_error"] = None
    else:
        submission.pop("task_id", None)
        code = response.get("error_code")
        message = response.get("error_message")
        submission["last_error"] = (
            {"code": str(code or "submission_unresolved"), "message": redact_message(str(message or "submission requires recovery"))}
            if state in {"REJECTED", "UNKNOWN"}
            else None
        )
    return state


def _planned_path(output: Path, task_id: str, explicit_file: bool) -> Path:
    if explicit_file:
        return output
    safe_id = task_id if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", task_id) else hashlib.sha256(task_id.encode()).hexdigest()
    candidate = output / f"{safe_id}.mp4"
    index = 0
    while candidate.exists():
        index += 1
        candidate = output / f"{safe_id}-{index}.mp4"
    return candidate


def _prepare_output(config: Config, requested: str | None) -> tuple[Path, bool]:
    value = Path(requested).expanduser() if requested else (config.default_output_dir or Path.cwd())
    explicit_file = requested is not None and value.suffix.lower() == ".mp4"
    directory = value.parent if explicit_file else value
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not directory.is_dir() or not os.access(directory, os.W_OK):
        raise ClientError(f"output directory is not writable: {directory}")
    output = value.resolve() if explicit_file else directory.resolve()
    if explicit_file and output.exists():
        raise ClientError(f"refusing to overwrite existing output: {output}")
    return output, explicit_file


def _new_task(task_id: str, request_id: str, payload: dict[str, Any], output: Path, explicit_file: bool, response: dict[str, Any]) -> dict[str, Any]:
    output_dir = output.parent if explicit_file else output
    planned = output if explicit_file else _planned_path(output, task_id, False)
    return {
        "schema_version": 1,
        "task_id": task_id,
        "client_request_id": request_id,
        "model": "verdantflare-sd2",
        "status": str(response.get("status", "queued")).lower(),
        "progress": response.get("progress") if isinstance(response.get("progress"), int) and not isinstance(response.get("progress"), bool) else None,
        "tracking_state": "ACTIVE",
        "created_at": utc_now(),
        "updated_at": utc_now(),
        "last_checked_at": None,
        "request": {
            "prompt_preview": payload["messages"][0]["content"][0]["text"][:120],
            "ratio": payload["ratio"],
            "duration": payload["duration"],
            "generate_audio": payload["generate_audio"],
            "watermark": payload["watermark"],
            "media_counts": {kind: sum(item.get("type") == f"{kind}_url" for item in payload["messages"][0]["content"]) for kind in ("image", "audio", "video")},
        },
        "output": {"directory": str(output_dir), "planned_path": str(planned), "overwrite": False},
        "result": {"url": None, "url_redacted": None, "local_path": None, "download_state": "PENDING", "metadata": None},
        "last_error": None,
    }


def _promote_confirmed_submission(config: Config, submission: dict[str, Any], response: dict[str, Any]) -> dict[str, Any]:
    task_id = str(submission.get("task_id", ""))
    if not task_id:
        raise ProtocolError("confirmed submission does not contain a task id")
    try:
        existing = load_task(config, task_id)
        if existing.get("client_request_id") != submission["client_request_id"]:
            raise ProtocolError("task id belongs to another local submission")
        return existing
    except ValueError:
        pass
    output_spec = submission.get("output") if isinstance(submission.get("output"), dict) else {}
    requested = output_spec.get("requested") or submission.get("output_directory") or config.default_output_dir or Path.cwd()
    output = Path(requested).expanduser().resolve()
    explicit_file = bool(output_spec.get("explicit_file"))
    request_summary = submission.get("request") if isinstance(submission.get("request"), dict) else {}
    payload = {
        "messages": [{"content": [{"type": "text", "text": "[recovered submission]"}]}],
        "ratio": request_summary.get("ratio", "16:9"),
        "duration": request_summary.get("duration", 10),
        "generate_audio": bool(request_summary.get("generate_audio", True)),
        "watermark": bool(request_summary.get("watermark", False)),
    }
    task_response = {"status": str(response.get("task_status", "queued")).lower()}
    task = _new_task(task_id, submission["client_request_id"], payload, output, explicit_file, task_response)
    task["request"] = dict(request_summary)
    task["cleanup"] = submission.get("cleanup", {"objects": []})
    record_path = save_task(config, task)
    task["record_path"] = str(record_path)
    save_task(config, task)
    submission["cleanup"] = {"objects": [], "transferred_to_task_id": task_id, "updated_at": utc_now()}
    submission["updated_at"] = utc_now()
    save_submission(config, submission)
    return task


def recover_submission_record(
    config: Config, submission: dict[str, Any], *, retry_limit: int | None = None
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    try:
        response = _query_submission_with_retries(config, submission["client_request_id"], retry_limit=retry_limit)
        state = _apply_submission_view(submission, response)
    except ClientError as exc:
        submission["submission_state"] = "UNKNOWN"
        submission["updated_at"] = utc_now()
        submission["last_error"] = {"code": "recovery_failed", "message": redact_message(str(exc))}
        save_submission(config, submission)
        return submission, None
    save_submission(config, submission)
    if state == "REJECTED":
        if cleanup_record_uploads(config, submission, force=True):
            save_submission(config, submission)
        return submission, None
    if state != "CONFIRMED":
        return submission, None
    task = _promote_confirmed_submission(config, submission, response)
    return submission, task


def _save_error(task: dict[str, Any], code: str, message: str) -> None:
    task["last_error"] = {"code": code, "message": redact_message(message)}
    task["updated_at"] = utc_now()


def _is_api_content_url(config: Config, task_id: str, url: str) -> bool:
    api = urllib.parse.urlparse(config.api_base_url)
    candidate = urllib.parse.urlparse(url)
    if (candidate.scheme.lower(), candidate.hostname, candidate.port) != (api.scheme.lower(), api.hostname, api.port):
        return False
    expected_path = api.path.rstrip("/") + f"/videos/{urllib.parse.quote(task_id, safe='')}/content"
    return candidate.path == expected_path and not candidate.params and not candidate.query and not candidate.fragment


def _result_request_headers(config: Config, task_id: str, url: str) -> dict[str, str]:
    headers = {"Accept": "video/mp4,application/octet-stream"}
    if _is_api_content_url(config, task_id, url):
        headers["Authorization"] = f"Bearer {config.api_key}"
    return headers


def _download_result(config: Config, task: dict[str, Any], url: str) -> str:
    planned = Path(task["output"]["planned_path"])
    if planned.is_symlink():
        raise ClientError("planned output is a symlink")
    planned.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    receipt = (task.get("result") or {}).get("station_receipt")
    if receipt and planned.exists():
        _validate_downloaded_video(planned)
        delivery = _video_receipt(planned, {"station_receipt": receipt}, _file_sha256(planned), planned.stat().st_size)
        task["result"]["sidecar"] = delivery["sidecar"]
        return str(planned)
    temp_path = planned.parent / f".{planned.name}.part.{os.getpid()}"
    parsed = urllib.parse.urlparse(validate_external_url(url, result=True))
    headers = _result_request_headers(config, task["task_id"], url)
    request = urllib.request.Request(urllib.parse.urlunparse(parsed), headers=headers)
    opener = urllib.request.build_opener(_ResultRedirectHandler(config, task["task_id"]))
    deadline = time.monotonic() + DOWNLOAD_TIMEOUT_SECONDS
    try:
        with opener.open(request, timeout=60) as response:
            content_type = (response.headers.get("Content-Type") or "").lower()
            if content_type and not (content_type.startswith("video/") or content_type in {"application/octet-stream", "application/mp4"}):
                raise ClientError("result response is not a video")
            length = response.headers.get("Content-Length")
            if length:
                try:
                    if int(length) > MAX_DOWNLOAD_BYTES:
                        raise ClientError("result exceeds 1 GiB limit")
                except ValueError as exc:
                    raise ClientError("result Content-Length is invalid") from exc
            total = 0
            with temp_path.open("wb") as output:
                os.chmod(temp_path, 0o600)
                while True:
                    if time.monotonic() >= deadline:
                        raise ClientError("result download timed out")
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_DOWNLOAD_BYTES:
                        raise ClientError("result exceeds 1 GiB limit")
                    output.write(chunk)
                if total == 0:
                    raise ClientError("result file is empty")
                output.flush()
                os.fsync(output.fileno())
        _validate_downloaded_video(temp_path)
        if planned.exists() or planned.is_symlink():
            raise ClientError("refusing to overwrite existing output")
        os.replace(temp_path, planned)
        os.chmod(planned, 0o600)
        if receipt:
            delivery = _video_receipt(planned, {"station_receipt": receipt}, _file_sha256(planned), planned.stat().st_size)
            task["result"]["sidecar"] = delivery["sidecar"]
        return str(planned)
    except urllib.error.HTTPError as exc:
        raise ApiError(exc.code, f"result download returned HTTP {exc.code}") from exc
    finally:
        temp_path.unlink(missing_ok=True)


def _validate_downloaded_video(path: Path) -> None:
    """Reject empty/non-video payloads and use ffprobe when available."""
    try:
        with path.open("rb") as stream:
            header = stream.read(512)
    except OSError as exc:
        raise ClientError("downloaded result cannot be read") from exc
    if not _media_magic("video", header):
        raise ClientError("downloaded result is not a recognized video")
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return
    try:
        probe = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ClientError("downloaded result video validation failed") from exc
    if probe.returncode != 0 or not probe.stdout.strip():
        raise ClientError("downloaded result does not contain a video stream")


def _query_with_retries(config: Config, task_id: str) -> dict[str, Any]:
    failures = 0
    not_found_failures = 0
    while True:
        try:
            body = api_request(config, "GET", f"/videos/{urllib.parse.quote(task_id, safe='')}")
            if not isinstance(body, dict):
                raise ProtocolError("query response is not a JSON object")
            return body
        except ApiError as exc:
            if exc.status in (401, 403):
                raise ClientError("API authorization failed; reinstall configuration") from exc
            if exc.status == 404:
                if not_found_failures >= 3:
                    raise ProtocolError("task was not found after repeated queries") from exc
                not_found_failures += 1
            elif exc.status in (0, 408, 429) or 500 <= exc.status < 600:
                failures += 1
            else:
                raise ClientError(_error_summary(exc.body)) from exc
            if exc.status != 404 and failures > config.retry_limit:
                raise ClientError("temporary query failures exceeded retry limit") from exc
            delay = exc.retry_after if exc.status != 404 else None
            if delay is None:
                attempts = not_found_failures if exc.status == 404 else failures
                delay = min(10 if exc.status == 404 else 120, max(1, config.poll_interval * (2 ** min(attempts - 1, 5))) + random.random())
            time.sleep(delay)


def poll_task(config: Config, task: dict[str, Any]) -> dict[str, Any]:
    task_id = task["task_id"]
    started = time.monotonic()
    previous_handlers: dict[int, Any] = {}

    def handle_signal(signum, _frame):
        raise PollInterrupted(signum)

    can_install_handlers = threading.current_thread() is threading.main_thread()
    if can_install_handlers:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous_handlers[signum] = signal.getsignal(signum)
            signal.signal(signum, handle_signal)
    try:
      while True:
        try:
            response = _query_with_retries(config, task_id)
        except ClientError as exc:
            is_protocol_error = isinstance(exc, ProtocolError)
            task["tracking_state"] = "ERROR" if is_protocol_error else "PAUSED"
            _save_error(task, "protocol_error" if is_protocol_error else "query_failed", str(exc))
            save_task(config, task)
            return task
        status = str(response.get("status", "")).lower()
        task["status"] = status
        task["last_checked_at"] = utc_now()
        task["updated_at"] = utc_now()
        progress = response.get("progress")
        if progress is not None and (isinstance(progress, bool) or not isinstance(progress, int) or not 0 <= progress <= 100):
            _save_error(task, "protocol_error", "progress must be an integer between 0 and 100")
            task["tracking_state"] = "ERROR"
            save_task(config, task)
            return task
        if progress is not None:
            task["progress"] = progress
        task["result"]["metadata"] = {
            key: response.get("metadata", {}).get(key)
            for key in ("duration", "ratio", "resolution", "framespersecond", "generate_audio")
            if isinstance(response.get("metadata"), dict) and key in response["metadata"]
        }
        if status in {"queued", "in_progress"}:
            task["tracking_state"] = "ACTIVE"
        elif status in {"failed", "failure"}:
            error = response.get("error") if isinstance(response.get("error"), dict) else {}
            _save_error(task, str(error.get("code", "task_failed")), str(error.get("message", "task failed")))
            task["tracking_state"] = "FINISHED"
            cleanup_record_uploads(config, task, force=True)
            save_task(config, task)
            return task
        elif status == "completed":
            cleanup_record_uploads(config, task, force=True)
            save_task(config, task)
            existing = task.get("result", {}).get("local_path")
            if task.get("result", {}).get("download_state") == "SUCCEEDED" and existing and Path(existing).is_file():
                task["tracking_state"] = "FINISHED"
                task["updated_at"] = utc_now()
                save_task(config, task)
                return task
            metadata = response.get("metadata") if isinstance(response.get("metadata"), dict) else {}
            url = metadata.get("url")
            if not isinstance(url, str) or not url:
                _save_error(task, "protocol_error", "completed response did not contain metadata.url")
                task["tracking_state"] = "ERROR"
                save_task(config, task)
                return task
            task["result"]["url"] = url
            task["result"]["download_state"] = "DOWNLOADING"
            save_task(config, task)
            try:
                local_path = _download_result(config, task, url)
            except ApiError as exc:
                _save_error(task, "download_failed", str(exc))
                task["result"]["download_state"] = "FAILED"
                task["tracking_state"] = "PAUSED"
                save_task(config, task)
                return task
            except (ClientError, OSError) as exc:
                _save_error(task, "download_failed", str(exc))
                task["result"]["download_state"] = "FAILED"
                task["tracking_state"] = "PAUSED"
                save_task(config, task)
                return task
            task["result"]["local_path"] = local_path
            task["result"]["download_state"] = "SUCCEEDED"
            task["result"]["url_redacted"] = urllib.parse.urlunparse(urllib.parse.urlparse(url)._replace(query="", fragment=""))
            task["result"]["url"] = None
            task["tracking_state"] = "FINISHED"
            task["updated_at"] = utc_now()
            save_task(config, task)
            return task
        else:
            _save_error(task, "protocol_error", f"unknown remote status: {status or '<empty>'}")
            task["tracking_state"] = "ERROR"
            save_task(config, task)
            return task
        save_task(config, task)
        if time.monotonic() - started >= config.task_timeout:
            task["tracking_state"] = "PAUSED"
            _save_error(task, "local_timeout", "local polling timeout reached")
            save_task(config, task)
            return task
        time.sleep(config.poll_interval)
    except (PollInterrupted, KeyboardInterrupt):
        task["tracking_state"] = "PAUSED"
        _save_error(task, "interrupted", "polling interrupted; resume with the same Task ID")
        save_task(config, task)
        return task
    finally:
        if can_install_handlers:
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)


def summary(task: dict[str, Any]) -> dict[str, Any]:
    result_url = task.get("result", {}).get("url") or task.get("result", {}).get("url_redacted")
    if result_url:
        parsed = urllib.parse.urlparse(result_url)
        result_url = urllib.parse.urlunparse(parsed._replace(query="", fragment=""))
    return {
        "task_id": task["task_id"],
        "status": task.get("status"),
        "progress": task.get("progress"),
        "tracking_state": task.get("tracking_state"),
        "local_path": task.get("result", {}).get("local_path"),
        "result_url": result_url,
        "task_record": task.get("record_path"),
        "metadata": task.get("result", {}).get("metadata"),
        "last_error": task.get("last_error"),
    }


def generate(config: Config, args: argparse.Namespace) -> int:
    if getattr(args, "model", "verdantflare-sd2") != "verdantflare-sd2" or getattr(args, "route", None) is not None:
        raise ClientError("public API generation requires --model verdantflare-sd2 without --route")
    if getattr(args, "project_id", None) or getattr(args, "idempotency_key", None) or any(
        (getattr(args, "image_ref", []), getattr(args, "video_ref", []), getattr(args, "audio_ref", []))
    ):
        raise ClientError("project_id, idempotency_key, and Artifact references are only accepted with route=fal")
    if args.duration is None:
        args.duration = 10
    if args.ratio is None:
        args.ratio = "16:9"
    config.ensure_dirs()
    media = collect_media(args)
    output, explicit_file = _prepare_output(config, args.output)
    request_id = str(uuid.uuid4())
    submission = {
        "schema_version": 1,
        "client_request_id": request_id,
        "submission_state": "PREPARED",
        "created_at": utc_now(),
        "updated_at": utc_now(),
        "request": {
            "ratio": args.ratio,
            "duration": args.duration,
            "generate_audio": args.generate_audio,
            "watermark": args.watermark,
            "media_counts": {kind: sum(item.kind == kind for item in media) for kind in EXTENSIONS},
        },
        "output": {"requested": str(output), "explicit_file": explicit_file},
        "cleanup": {"objects": [], "updated_at": utc_now()},
        "last_error": None,
    }
    save_submission(config, submission)
    task: dict[str, Any] | None = None
    with submission_lock(config, request_id):
        def record_upload(item: dict[str, Any]) -> None:
            objects = submission["cleanup"]["objects"]
            existing = next(
                (
                    value
                    for value in objects
                    if isinstance(value, dict) and value.get("ownership_proof") == item.get("ownership_proof")
                ),
                None,
            )
            if existing is None:
                objects.append(item)
            elif existing is not item:
                existing.clear()
                existing.update(item)
            submission["updated_at"] = utc_now()
            save_submission(config, submission)

        try:
            if any(item.url is None for item in media):
                lifecycle_days = verify_bucket_lifecycle(config)
                submission["lifecycle"] = {"verified_at": utc_now(), "expiration_days": lifecycle_days}
                submission["updated_at"] = utc_now()
                save_submission(config, submission)
            uploaded = [upload_media(config, item, record_upload=record_upload) for item in media]
            payload = build_payload(
                args.prompt,
                uploaded,
                duration=args.duration,
                ratio=args.ratio,
                generate_audio=args.generate_audio,
                watermark=args.watermark,
            )
        except (ClientError, ConfigError, OSError):
            submission["submission_state"] = "REJECTED"
            submission["last_error"] = {"code": "pre_submission_failed", "message": "request failed before video submission"}
            cleanup_record_uploads(config, submission, force=True)
            save_submission(config, submission)
            raise
        submission["submission_state"] = "PENDING"
        submission["updated_at"] = utc_now()
        save_submission(config, submission)
        try:
            response = api_request(config, "POST", "/videos", payload=payload, request_id=request_id)
            task_id = _task_id_from_create(response)
        except ApiError as exc:
            code = _api_error_code(exc.body)
            should_query = exc.status in (0, 408, 429) or 500 <= exc.status < 600 or (
                exc.status == 409 and code == "submission_in_progress"
            )
            if should_query:
                submission, task = recover_submission_record(config, submission, retry_limit=0)
                if task is None:
                    state = submission["submission_state"]
                    raise ClientError(f"submission {state}; recover with client request id {request_id}") from exc
            else:
                submission["submission_state"] = "UNKNOWN" if code == "submission_unknown" else "REJECTED"
                submission["last_error"] = {
                    "code": code or (f"http_{exc.status}" if exc.status else "network_error"),
                    "message": _error_summary(exc.body),
                }
                submission["updated_at"] = utc_now()
                if submission["submission_state"] == "REJECTED":
                    cleanup_record_uploads(config, submission, force=True)
                save_submission(config, submission)
                raise ClientError(f"submission {submission['submission_state']}; client request id {request_id}") from exc
        except (ClientError, OSError) as exc:
            submission, task = recover_submission_record(config, submission, retry_limit=0)
            if task is None:
                raise ClientError(
                    f"submission {submission['submission_state']}; recover with client request id {request_id}"
                ) from exc
        if task is None:
            task = _new_task(task_id, request_id, payload, output, explicit_file, response if isinstance(response, dict) else {})
            task["cleanup"] = submission["cleanup"]
            record_path = save_task(config, task)
            task["record_path"] = str(record_path)
            save_task(config, task)
            submission["submission_state"] = "CONFIRMED"
            submission["task_id"] = task_id
            submission["last_error"] = None
            submission["cleanup"] = {"objects": [], "transferred_to_task_id": task_id, "updated_at": utc_now()}
            submission["updated_at"] = utc_now()
            save_submission(config, submission)
    if task is None:
        raise ClientError(f"submission UNKNOWN; recover with client request id {request_id}")
    with task_lock(config, task["task_id"]):
        task = poll_task(config, task)
    print(json.dumps(summary(task), ensure_ascii=False, indent=2))
    return 0 if task.get("tracking_state") == "FINISHED" and task.get("result", {}).get("download_state") == "SUCCEEDED" else 1


def submission_summary(submission: dict[str, Any]) -> dict[str, Any]:
    return {
        "client_request_id": submission["client_request_id"],
        "submission_state": submission.get("submission_state"),
        "task_id": submission.get("task_id"),
        "billing_state": submission.get("remote", {}).get("billing_state") if isinstance(submission.get("remote"), dict) else None,
        "created_at": submission.get("created_at"),
        "updated_at": submission.get("updated_at"),
        "last_error": submission.get("last_error"),
    }


def recover(config: Config, client_request_id: str) -> int:
    try:
        request_id = str(uuid.UUID(client_request_id))
    except ValueError as exc:
        raise ClientError("client request id must be a UUID") from exc
    if request_id != client_request_id:
        raise ClientError("client request id must be a canonical UUID")
    try:
        submission = load_submission(config, request_id)
    except ValueError:
        output, explicit_file = _prepare_output(config, None)
        submission = {
            "schema_version": 1,
            "client_request_id": request_id,
            "submission_state": "UNKNOWN",
            "created_at": utc_now(),
            "updated_at": utc_now(),
            "request": {},
            "output": {"requested": str(output), "explicit_file": explicit_file},
            "cleanup": {"objects": [], "updated_at": utc_now()},
            "last_error": None,
        }
        save_submission(config, submission)
    try:
        with submission_lock(config, request_id):
            submission, task = recover_submission_record(config, submission)
    except BusyTaskError:
        raise ClientError("submission is already being recovered by another process")
    if task is None:
        print(json.dumps(submission_summary(submission), ensure_ascii=False, indent=2))
        return 1
    with task_lock(config, task["task_id"]):
        task["record_path"] = str(task_path(config, task["task_id"]))
        task = poll_task(config, task)
    print(json.dumps(summary(task), ensure_ascii=False, indent=2))
    return 0 if task.get("tracking_state") == "FINISHED" and task.get("status") == "completed" and task.get("result", {}).get("download_state") == "SUCCEEDED" else 1


def resume(config: Config, task_id: str) -> int:
    task = load_task(config, task_id)
    task["record_path"] = str(task_path(config, task_id))
    try:
        with task_lock(config, task_id):
            task = poll_task(config, task)
    except BusyTaskError:
        raise ClientError("task is already being tracked by another process")
    print(json.dumps(summary(task), ensure_ascii=False, indent=2))
    return 0 if task.get("tracking_state") == "FINISHED" and task.get("status") == "completed" and task.get("result", {}).get("download_state") == "SUCCEEDED" else 1


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="discover Video tools, host defaults and route limits without generation")
    artifact_parser = sub.add_parser("import", help="import authorized image/video/audio into Video with resumable chunks")
    artifact_parser.add_argument("--project-id", required=True)
    source = artifact_parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--source-url")
    source.add_argument("--file", help="local PNG/JPEG/WebP, MP4, WAV or MP3; query host import limits")
    source.add_argument("--content-ref-file", help="Station sidecar or legacy fixed content_ref and access")
    source.add_argument("--artifact-id", help="Station fixed artifact_id")
    artifact_parser.add_argument("--filename", required=True)
    artifact_parser.add_argument("--sha256", default="", help="Expected digest, required for files or URL")
    artifact_parser.add_argument("--purpose", default="reference")
    compiler = sub.add_parser("compile-shot", help="compile a reviewed production shot to a Video request")
    compiler.add_argument("--shot", type=Path, required=True)
    for field in ("scene-index", "request", "imports"):
        compiler.add_argument("--" + field, type=Path)
    compiler.add_argument("--scene-index-sha256")
    compiler.add_argument("--preflight", type=Path, help="actual H3 preflight with reference_mapping")
    generate_parser = sub.add_parser("generate")
    generate_parser.add_argument(
        "--model",
        default=None,
        help="Video via Studio MCP; omitted resolves from the selected host route",
    )
    generate_parser.add_argument("--route", help="explicit configured route, e.g. google-flow for Google Flow membership; otherwise use the host default")
    generate_parser.add_argument(
        "--quality-profile",
        choices=["fasth3-nvfp4", "du-0"],
        help="Route-matched quality profile (fasth3-nvfp4 for h3-fasth3; du-0 for h3-singularity cold standby)",
    )
    generate_parser.add_argument(
        "--regenerate-2k",
        action="store_true",
        help="Local H3 (h3-fasth3 / h3-singularity): chain Open-H3-Regenerate-2K-IC strict aspect-preserving 2K regeneration",
    )
    generate_parser.add_argument(
        "--grid-mode",
        choices=["budget_1440p", "exact_2x"],
        help="2K grid mode (budget_1440p default or exact_2x); requires --regenerate-2k",
    )
    generate_parser.add_argument("--interpolate", action="store_true", help="Local H3: retain native/2K video and deliver RIFE 2x FPS")
    generate_parser.add_argument("--project-id")
    generate_parser.add_argument("--idempotency-key")
    source = generate_parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--prompt")
    source.add_argument("--shot", type=Path, help="compile standalone Shot.yaml and bind project imports")
    generate_parser.add_argument("--preflight-only", action="store_true", help="validate without creating a task")
    generate_parser.add_argument("--title", help="Readable task title; separate from immutable generation inputs")
    generate_parser.add_argument("--output")
    generate_parser.add_argument("--duration", type=int)
    generate_parser.add_argument("--resolution", help="must match the selected route/model capabilities and tool schema")
    generate_parser.add_argument("--upscale", choices=["1080p"], default=None, help="Google Flow optional 1080p upscale export (0 credits; supported on omni-1.2-flash, veo-fast, veo-quality)")
    generate_parser.add_argument("--ratio", help="must match the selected route/model aspect ratios")
    generate_parser.add_argument("--mode", help="registered operation, otherwise inferred from reference purpose")
    generate_parser.add_argument("--budget-limit", help="explicit positive budget ceiling in the channel's declared currency")
    generate_parser.add_argument("--channel-account-id", help="authorized channel account; omitted uses service selection")
    generate_parser.add_argument("--price-ceiling", type=float, help="Higgsfield Credits ceiling only; do not convert from currency budgets")
    generate_parser.add_argument("--image", action="append", default=[])
    generate_parser.add_argument("--image-url", action="append", default=[])
    generate_parser.add_argument("--audio", action="append", default=[])
    generate_parser.add_argument("--audio-url", action="append", default=[])
    generate_parser.add_argument("--video", action="append", default=[])
    generate_parser.add_argument("--video-url", action="append", default=[])
    generate_parser.add_argument("--image-ref", action="append", default=[], metavar="ARTIFACT_ID=PURPOSE")
    generate_parser.add_argument("--video-ref", action="append", default=[], metavar="ARTIFACT_ID=PURPOSE")
    generate_parser.add_argument("--audio-ref", action="append", default=[], metavar="ARTIFACT_ID=PURPOSE")
    generate_parser.add_argument("--generate-audio", dest="generate_audio", action="store_true", default=True)
    generate_parser.add_argument("--no-generate-audio", dest="generate_audio", action="store_false")
    generate_parser.add_argument("--watermark", action="store_true", default=False)
    swap = sub.add_parser("character-swap", help="replace a person using two project Artifacts")
    for name in ("project-id", "idempotency-key", "source-artifact-id", "character-image-artifact-id", "prompt"):
        swap.add_argument("--" + name, required=True)
    swap.add_argument("--character-lora-version", choices=["v1", "v1.5"], default="v1.5")
    swap.add_argument("--turbo-variant", choices=["fl2v_turbo_8step", "pika_h3_flex_turbo_8step_hd_ref2va"], default="fl2v_turbo_8step")
    swap.add_argument("--resolution-preset", choices=["480p", "768p"], default="768p")
    swap.add_argument("--lora-strength", type=float, default=1.0)
    swap.add_argument("--seed", type=int, default=7)
    swap.add_argument("--preflight-only", action="store_true")
    motion = sub.add_parser("motion-transfer", help="transfer source video motion to a project character")
    for name in ("project-id", "idempotency-key", "source-artifact-id", "character-image-artifact-id"):
        motion.add_argument("--" + name, required=True)
    motion.add_argument("--environment-mode", default="model_default")
    motion.add_argument("--outfit-image-artifact-id")
    motion.add_argument("--environment-image-artifact-id")
    motion.add_argument("--audio-mode", default="preserve_source")
    motion.add_argument("--quality-preset", default="standard")
    motion.add_argument("--prompt", default="")
    motion.add_argument("--seed", type=int, default=7)
    motion.add_argument("--preflight-only", action="store_true")
    regen_parser = sub.add_parser(
        "regenerate-2k",
        help="regenerate an existing 24 FPS H3 project video into strict aspect-preserving 2K via video.regenerate_2k",
    )
    regen_parser.add_argument("--project-id", required=True)
    regen_parser.add_argument("--idempotency-key", required=True)
    regen_parser.add_argument("--source-artifact-id", required=True)
    regen_parser.add_argument(
        "--grid-mode",
        choices=["budget_1440p", "exact_2x"],
        default=None,
        help="2K target grid mode (defaults to host budget_1440p)",
    )
    regen_parser.add_argument("--prompt", help="optional conditioning prompt; auto-resolved from same-project H3 parent task when omitted")
    regen_parser.add_argument("--seed", type=int, default=None, help="optional deterministic seed in [0, 4294967295]")
    regen_parser.add_argument("--title", help="Readable task title; separate from immutable request inputs")
    regen_parser.add_argument("--interpolate", action="store_true", help="chain RIFE 2x 48 FPS interpolation after 2K regeneration")
    sub.add_parser("list")
    resume_parser = sub.add_parser("resume")
    resume_parser.add_argument("task_id")
    resume_parser.add_argument("--route", help="original MCP task route; never changes the task")
    resume_parser.add_argument("--poll-interval", type=float, default=2)
    resume_parser.add_argument("--timeout", type=float, default=900)
    for command in ("status", "result"):
        command_parser = sub.add_parser(command, help=f"read a Video MCP task {command}")
        command_parser.add_argument("video_task_id")
        if command == "result":
            command_parser.add_argument("--output", help="download and verify a native fixed Artifact; preserve existing files")
    recover_parser = sub.add_parser("recover")
    recover_parser.add_argument("client_request_id")
    return parser


def main() -> int:
    if sys.argv[1:2] == ["grok-shot"]:
        return grok_shot.cli(sys.modules[__name__])
    parser = make_parser()
    args = parser.parse_args()
    try:
        if args.command == "compile-shot":
            indexed = (args.scene_index, args.request, args.imports, args.scene_index_sha256)
            if args.shot.suffix.lower() in (".yaml", ".yml"):
                if any(indexed) or args.preflight:
                    raise ClientError("indexed JSON options cannot be mixed with standalone Shot.yaml")
                from shot_yaml import compile_yaml
                try:
                    value = compile_yaml(args.shot)
                except (ValueError, TypeError, AttributeError, OverflowError) as exc:
                    raise ClientError(str(exc)) from exc
                print(json.dumps(value, ensure_ascii=False, indent=2))
                return 0
            if not all(indexed):
                raise ClientError("JSON requires --scene-index, --scene-index-sha256, --request and --imports")
            from shot_prompt import compile_request
            try:
                index = args.scene_index.read_bytes()
                if hashlib.sha256(index).hexdigest() != args.scene_index_sha256:
                    raise ValueError("director scene index digest changed")
                value = compile_request(json.loads(args.shot.read_bytes()), json.loads(args.request.read_bytes()),
                                        json.loads(args.preflight.read_bytes()) if args.preflight else {},
                                        json.loads(args.imports.read_bytes()), json.loads(index))
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise ClientError(str(exc)) from exc
            print(json.dumps(value, ensure_ascii=False, indent=2))
            return 0
        if args.command in {"check", "import", "status", "result"}:
            mcp_config = load_mcp_config()
            if args.command == "check":
                value = check_mcp_tools(mcp_config)
            elif args.command == "import":
                value = import_mcp_artifact(mcp_config, args)
            elif args.command == "status":
                value = mcp_status(mcp_config, args.video_task_id)
            else:
                value = mcp_result(mcp_config, args.video_task_id)
                if args.output:
                    value = download_mcp_result(mcp_config, value, args.output)
            print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.command == "generate":
            value = generate_mcp(load_mcp_config(), args)
            print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.command == "motion-transfer":
            value = motion_transfer_mcp(load_mcp_config(), args)
            print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.command == "character-swap":
            value = character_swap_mcp(load_mcp_config(), args)
            print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.command == "regenerate-2k":
            value = regenerate_2k_mcp(load_mcp_config(), args)
            print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.command == "resume" and (args.route or MCP_TASK_ID_PATTERN.fullmatch(args.task_id)):
            value = resume_mcp(load_mcp_config(), args.task_id, args.poll_interval, args.timeout)
            print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        config = load_config()
        config.ensure_dirs()
        cleanup_expired_uploads(config)
        if args.command == "list":
            for task in list_tasks(config):
                task["record_path"] = str(task_path(config, task["task_id"]))
                print(json.dumps(summary(task), ensure_ascii=False))
            for submission in list_submissions(config):
                print(json.dumps(submission_summary(submission), ensure_ascii=False))
            return 0
        if args.command == "resume":
            return resume(config, args.task_id)
        if args.command == "recover":
            return recover(config, args.client_request_id)
        return generate(config, args)
    except (BusyTaskError, ConfigError, ClientError, OSError) as exc:
        print(json.dumps({"error": exc.error}, ensure_ascii=False) if isinstance(exc, MCPToolError)
              else f"VerdantFlare Video failed: {redact_message(str(exc))}", file=os.sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
