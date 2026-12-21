"""Offline MCP integration test using the real SDK and FastMCP server."""

import base64
import os
import unittest
from unittest.mock import AsyncMock, patch

from fastmcp import Client

import server
from browser_access import BrowserSession
from challenge_access import VerificationRequired


class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_and_download_with_browser_backend(self):
        content = b"d4:infod6:lengthi1e4:name4:test12:piece lengthi16384e6:pieces20:" + b"a" * 20 + b"ee"
        expected_tools = {
            "search_torrents", "search_all_pages", "get_torrent_info",
            "download_torrent", "get_topic_url",
        }
        with patch.dict(os.environ, {"RUTRACKER_HTTP_BACKEND": "browser", "RUTRACKER_PROXY": ""}), patch.object(
            BrowserSession, "request", new=AsyncMock(return_value=content)
        ) as request:
            async with Client(server.mcp) as client:
                tools = await client.list_tools()
                self.assertEqual({tool.name for tool in tools}, expected_tools)
                request.assert_not_awaited()
                result = await client.call_tool("download_torrent", {"topic_id": 12345})
                self.assertFalse(result.is_error)
                self.assertEqual(result.structured_content["size_bytes"], len(content))
                resource = next(part for part in result.content if part.type == "resource")
                self.assertEqual(base64.b64decode(resource.resource.blob), content)
                request.assert_awaited_once()
                self.assertTrue(request.call_args.kwargs["binary"])

    async def test_multipage_challenge_is_not_empty_results(self):
        with patch.dict(os.environ, {"RUTRACKER_HTTP_BACKEND": "browser", "RUTRACKER_PROXY": ""}), patch.object(
            BrowserSession, "request", new=AsyncMock(side_effect=VerificationRequired("Cloudflare verification required"))
        ) as request:
            async with Client(server.mcp) as client:
                result = await client.call_tool(
                    "search_all_pages", {"query": "Ubuntu", "max_pages": 3}, raise_on_error=False
                )
                self.assertTrue(result.is_error)
                self.assertIn("Cloudflare verification required", str(result.content))
                self.assertEqual(request.await_count, 1)
