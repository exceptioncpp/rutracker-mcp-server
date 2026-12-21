"""Interactive Windows smoke test through the actual MCP STDIO transport."""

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
        for attempt in range(2):
            result = await client.call_tool(
                "search_torrents", {"query": query}, raise_on_error=False
            )
            if not result.is_error:
                print("Search succeeded.", flush=True)
                print(result.structured_content or result.content)
                return 0
            message = " ".join(
                part.text for part in result.content if part.type == "text"
            )
            print(message, flush=True)
            if attempt or not any(
                marker in message.lower()
                for marker in ("verification", "sign in", "session expired")
            ):
                break
            await asyncio.to_thread(
                input,
                "Complete verification and sign-in in the browser, then press Enter "
                "(Ctrl+C to stop): ",
            )
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", default="Ubuntu")
    parser.add_argument("--discovery-only", action="store_true")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.query, args.discovery_only)))
