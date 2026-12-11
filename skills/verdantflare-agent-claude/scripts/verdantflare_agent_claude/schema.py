"""Strict public tool schemas for verdantflare-agent-claude."""
from copy import deepcopy
from jsonschema import Draft202012Validator
from .errors import BridgeError

TEXT = {"type": "string", "minLength": 1, "maxLength": 65536}
ID = {"type": "string", "minLength": 1, "maxLength": 256}
CURSOR = {"type": "string", "pattern": r"^[0-9]+$", "maxLength": 20}


def obj(properties, required=()):
    return {
        "type": "object",
        "properties": deepcopy(properties),
        "required": list(required),
        "additionalProperties": False,
    }


SCHEMAS = {
    "claude_session_rename": obj({
        "session_id": {"type": "string", "pattern": "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"},
        "cwd": TEXT, "name": {"type": "string", "minLength": 1, "maxLength": 256}},
        ("session_id", "cwd", "name")),
    "claude_capabilities": obj(
        {
            "cwd": TEXT,
            "cursor": {"type": "string", "minLength": 1, "maxLength": 8192},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
        }
    ),
    "claude_task_start": obj(
        {
            "request_id": ID,
            "mode": {"type": "string", "enum": ["panel", "managed"]},
            "cwd": TEXT,
            "prompt": TEXT,
            "session_id": ID,
            "thread_id": ID,
            "plan_key": ID,
            "lane": {"type": "string", "pattern": "^[a-z0-9][a-z0-9-]{0,31}$"},
            "timeout_seconds": {"type": "integer", "minimum": 30, "maximum": 86400, "default": 3600},
        },
        ("request_id", "mode", "cwd", "prompt"),
    ),
    "claude_task_status": obj(
        {
            "task_id": ID,
            "after_event": {"type": "integer", "minimum": 0, "default": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
        },
        ("task_id",),
    ),
    "claude_task_result": obj(
        {"task_id": ID, "turn_id": ID, "cursor": CURSOR},
        ("task_id",),
    ),
    "claude_task_continue": obj(
        {
            "task_id": ID,
            "request_id": ID,
            "prompt": TEXT,
            "expected_turn_id": ID,
        },
        ("task_id", "request_id", "prompt", "expected_turn_id"),
    ),
    "claude_task_cancel": obj(
        {"task_id": ID, "expected_turn_id": ID},
        ("task_id", "expected_turn_id"),
    ),
    "claude_task_respond": obj(
        {
            "task_id": ID,
            "request_id": ID,
            "pending_request_id": ID,
            "expected_turn_id": ID,
            "response": {"type": "object"},
        },
        ("task_id", "request_id", "pending_request_id", "expected_turn_id", "response"),
    ),
}

SCHEMAS["claude_task_start"]["properties"]["request_id"]["description"] = (
    "Required for both panel and managed modes. Client-generated idempotency key unique within this service."
)
SCHEMAS["claude_task_start"]["properties"]["mode"]["description"] = (
    "Execution mode: 'panel' (default; visible VS Code Claude Code panel session chosen by plan_key) or 'managed' "
    "(spawn claude -p stream-json; hidden from the panel list, only on explicit user request)."
)
SCHEMAS["claude_task_start"]["properties"]["cwd"]["description"] = (
    "Required absolute workspace directory path."
)
SCHEMAS["claude_task_start"]["properties"]["prompt"]["description"] = (
    "Required non-empty task instruction (max 64 KiB UTF-8)."
)
SCHEMAS["claude_task_start"]["properties"]["plan_key"]["description"] = (
    "Plan ID. In panel mode the service reuses this plan's registered panel session, queues behind it when busy, "
    "and opens one new visible panel only when the plan has none. Required in panel mode unless session_id is designated."
)
SCHEMAS["claude_task_start"]["properties"]["lane"]["description"] = (
    "Concurrency slot within a plan, default 'main'. Use another lane only when the plan explicitly requires parallel sessions."
)
SCHEMAS["claude_task_start"]["properties"]["session_id"]["description"] = (
    "Explicitly designated conversation session_id. In panel mode with plan_key it is registered as the plan's session; "
    "optional when mode='managed' to resume an existing session (do not confuse with request_id)."
)
SCHEMAS["claude_task_start"]["properties"]["thread_id"]["description"] = (
    "Optional compatibility alias for session_id."
)


def validate(name, arguments):
    if name not in SCHEMAS:
        raise BridgeError("INVALID_ARGUMENT", "Unknown tool")
    schema = SCHEMAS[name]
    errors = list(Draft202012Validator(schema).iter_errors(arguments))
    if errors:
        raise BridgeError("INVALID_ARGUMENT", "Arguments do not match the tool schema")
    result = deepcopy(arguments)
    for key, value in result.items():
        if isinstance(value, str) and (not value.strip() or "\x00" in value):
            raise BridgeError("INVALID_ARGUMENT", f"Invalid {key}")
    if "prompt" in result and len(result["prompt"].encode("utf-8")) > 65536:
        raise BridgeError("INVALID_ARGUMENT", "Prompt exceeds 64 KiB")
    if name == "claude_task_start":
        sid = result.get("session_id") or result.get("thread_id")
        if result.get("session_id") and result.get("thread_id") and result["session_id"] != result["thread_id"]:
            raise BridgeError("INVALID_ARGUMENT", "session_id and thread_id must match when both are provided")
        if result["mode"] == "panel" and not sid and not result.get("plan_key"):
            raise BridgeError("INVALID_ARGUMENT", "panel mode needs plan_key (one session per plan) or an explicitly designated session_id")
        if result.get("lane") and not result.get("plan_key"):
            raise BridgeError("INVALID_ARGUMENT", "lane requires plan_key")
        if result["mode"] == "managed" and (result.get("plan_key") or result.get("lane")):
            raise BridgeError("INVALID_ARGUMENT", "plan_key and lane apply to panel mode only")
        result.pop("thread_id", None)
        if sid:
            result["session_id"] = sid
            result["thread_id"] = sid
    for key, spec in schema["properties"].items():
        if key not in result and "default" in spec:
            result[key] = spec["default"]
    return result


DISPATCH_RULE = (
    "Dispatch rule (verdantflare-meta-agent): one visible session per plan per agent. Before calling, read the plan header '协作会话' for this agent's session; if registered, reuse it (queue and wait if busy); only when none exists create one panel-visible session and register it in the plan. Never open a new session per task, subtask or role; multiple sessions for one plan only when the plan explicitly requires concurrency."
)
TOOL_DESCRIPTIONS = {
    "claude_task_start": (
        "Start a Claude Code task. Pass plan_key in panel mode and the service applies the rule itself: it reuses the plan's "
        "registered panel session, queues the task while that session is busy, and opens one new visible panel only when the "
        "plan has none. " + DISPATCH_RULE
        + " Use mode='panel' by default; mode='managed' is hidden from the VS Code panel list and only for explicit user requests."
    ),
    "claude_task_continue": "Continue the same task on its original session. " + DISPATCH_RULE,
}


def tool_description(name: str) -> str:
    return TOOL_DESCRIPTIONS.get(name, name.replace("_", " "))
