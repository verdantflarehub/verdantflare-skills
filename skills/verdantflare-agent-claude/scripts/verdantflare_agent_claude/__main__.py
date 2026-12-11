import argparse
import asyncio
import json
import os
from pathlib import Path
import sys

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent, CallToolResult
from .engine import Engine
from .errors import BridgeError
from .schema import SCHEMAS, tool_description


def load_config(path):
    config = json.loads(Path(path).read_text("utf-8"))
    required = {"database", "claude_dir", "allowed_roots"}
    if not required.issubset(set(config)) or not isinstance(config["allowed_roots"], list):
        raise ValueError("Configuration must contain database, claude_dir, and allowed_roots list")
    # "claude" and "extension" are optional explicit pins; when absent the newest installed extension is discovered at runtime.
    for k in ("database", "claude_dir", "claude", "extension"):
        if k not in config:
            continue
        val = config[k]
        if not isinstance(val, str) or not Path(val).is_absolute():
            raise ValueError(f"Configuration path {k} must be absolute")
    for root in config["allowed_roots"]:
        if not isinstance(root, str) or (root != "*" and not Path(root).is_absolute()):
            raise ValueError('allowed_roots entries must be "*" or absolute paths')
    return config


async def serve(engine):
    server = Server("verdantflare-agent-claude")

    @server.list_tools()
    async def list_tools():
        return [
            Tool(name=name, description=tool_description(name), inputSchema=schema)
            for name, schema in SCHEMAS.items()
        ]

    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        try:
            result = await engine.call(name, arguments)
            return CallToolResult(
                content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
                structuredContent=result,
            )
        except BridgeError as error:
            result = error.as_dict()
            return CallToolResult(
                content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
                structuredContent=result,
                isError=True,
            )
        except Exception as error:
            result = {"code": "INTERNAL_ERROR", "message": type(error).__name__, "retryable": False}
            return CallToolResult(
                content=[TextContent(type="text", text=json.dumps(result))],
                isError=True,
            )

    await engine.start()
    try:
        async with stdio_server() as (reader, writer):
            await server.run(reader, writer, server.create_initialization_options())
    finally:
        await engine.close()


async def run(args):
    if args.export_schemas:
        target = Path(args.export_schemas)
        target.mkdir(parents=True, exist_ok=True)
        for name, schema in SCHEMAS.items():
            (target / (name + ".json")).write_text(json.dumps(schema, indent=2) + "\n", "utf-8")
        return
    if not args.config:
        raise ValueError("--config is required")
    engine = Engine(load_config(args.config))
    if args.call:
        await engine.start()
        try:
            if not args.arguments:
                arguments = {}
            elif args.arguments.lstrip().startswith("{"):
                arguments = json.loads(args.arguments)
            else:
                arguments = json.loads(Path(args.arguments).read_text("utf-8"))
            result = await engine.call(args.call, arguments)
            print(json.dumps(result, ensure_ascii=False), flush=True)
            if args.wait and result.get("task_id"):
                while True:
                    state = engine.store.task(result["task_id"])["state"]
                    if state in {"completed", "failed", "cancelled", "timed_out", "interrupted_unknown"}:
                        print(json.dumps(engine.store.result(result["task_id"]), ensure_ascii=False), flush=True)
                        break
                    await asyncio.sleep(0.25)
        finally:
            await engine.close()
    else:
        await serve(engine)


def main():
    parser = argparse.ArgumentParser(description="Local Claude Code MCP service")
    parser.add_argument("--config", default=os.environ.get("VERDANTFLARE_AGENT_CLAUDE_CONFIG"))
    parser.add_argument("--call", choices=SCHEMAS)
    parser.add_argument("--arguments", help="UTF-8 JSON argument file")
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--export-schemas")
    args = parser.parse_args()
    if args.call in {"claude_task_start", "claude_task_continue"} and not args.wait:
        parser.error("CLI start/continue requires --wait; MCP calls remain asynchronous")
    try:
        asyncio.run(run(args))
    except (ValueError, BridgeError, OSError) as error:
        print(type(error).__name__ + ": " + str(error), file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
