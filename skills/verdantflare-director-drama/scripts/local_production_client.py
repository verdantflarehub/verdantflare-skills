"""Invoke the project's local MCP from a host with shell tools and no stdio registration."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


@asynccontextmanager
async def connect(workspace, session, ffprobe=None):
    server = Path(__file__).resolve().with_name("local_production.py")
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    probe_args = ["--ffprobe", str(Path(ffprobe).resolve())] if ffprobe else []
    parameters = StdioServerParameters(command=sys.executable, args=[
        str(server), "--workspace", str(workspace), "--session", session, *probe_args,
    ], cwd=workspace)
    async with stdio_client(parameters) as (reader, writer):
        async with ClientSession(reader, writer) as client:
            await client.initialize()
            yield client


async def call(client, name, arguments):
    result = await client.call_tool(name, arguments)
    if result.isError:
        raise ValueError(result.content[0].text)
    return json.loads(result.content[0].text)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--ffprobe", help="Path to ffprobe for validating episode exports")
    parser.add_argument("tool", help="list or production_*; JSON object on stdin for tool arguments")
    args = parser.parse_args()
    async with connect(args.workspace, args.session, args.ffprobe) as client:
        if args.tool == "list":
            value = [tool.name for tool in (await client.list_tools()).tools]
        else:
            value = await call(client, args.tool, json.load(sys.stdin))
        print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
