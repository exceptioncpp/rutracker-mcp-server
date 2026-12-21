"""Smoke test over MCP STDIO. Headless by default, with no prompt or retry."""

import argparse
import asyncio
import os
import sys
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport


async def main(query: str, discovery_only: bool) -> int:
    root = Path(__file__).resolve().parent
    transport = StdioTransport(
        command=sys.executable,
        args=[str(root / "server.py"), "--transport", "stdio"],
        cwd=str(root),
        env={**os.environ, "RUTRACKER_HTTP_BACKEND": "browser"},
    )
    async with Client(transport) as client:
        tools = await client.list_tools()
        print("MCP tools:", ", ".join(tool.name for tool in tools), flush=True)
        if discovery_only:
            return 0
        result = await client.call_tool("search_torrents", {"query": query}, raise_on_error=False)
        if result.is_error:
            print(" ".join(p.text for p in result.content if p.type == "text"), flush=True)
            return 1
        print(result.structured_content or result.content)
        return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", default="Ubuntu")
    parser.add_argument("--discovery-only", action="store_true")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.query, args.discovery_only)))
