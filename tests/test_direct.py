"""Exercise the real MCP server and HTTP retry behavior against loopback only."""

import os
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web
from fastmcp import Client

import server
from client_access import DirectClient


def results(topic_id=None):
    row = ""
    if topic_id is not None:
        row = (
            '<tr><td></td><td title="ok"></td><td><a href="viewforum.php?f=1">OS</a></td>'
            f'<td><a href="viewtopic.php?t={topic_id}" data-topic_id="{topic_id}">Тест</a></td>'
            '<td><a href="profile.php?u=1">test</a></td>'
            f'<td data-ts_text="1024"><a href="dl.php?t={topic_id}">Download</a></td>'
            '<td>5</td><td>0</td><td>7</td><td data-ts_text="1700000000">date</td></tr>'
        )
    return f'<table id="tor-tbl"><tbody>{row}</tbody></table>'


def challenge():
    return web.Response(status=403, headers={"cf-mitigated": "challenge"})


class DirectTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.replies = []

        async def serve(request):
            self.calls.append((request.method, request.path, request.query.get("start")))
            if len(self.calls) > len(self.replies):
                return web.Response(status=400, text="unexpected extra request")
            return self.replies[len(self.calls) - 1]

        app = web.Application()
        app.router.add_route("*", "/{path:.*}", serve)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        port = runner.addresses[0][1]
        original = aiohttp.ClientSession._request

        async def local(session, method, url, **kw):
            target = f"http://127.0.0.1:{port}" + urlsplit(str(url)).path
            kw.update(proxy=None, allow_redirects=False)
            return await original(session, method, target, **kw)

        self.enterContext(patch.object(aiohttp.ClientSession, "_request", local))
        self.enterContext(patch.dict(os.environ, RUTRACKER_HTTP_BACKEND="direct",
                                    RUTRACKER_LOGIN="offline", RUTRACKER_PASSWORD="offline",
                                    RUTRACKER_PROXY=""))

    async def call(self, name="search_all_pages", login=False):
        if not login:
            self.enterContext(patch.object(DirectClient, "auth", AsyncMock()))
        params = {"query": "Тест"} if name.startswith("search") else {"topic_id": 12345}
        async with Client(server.mcp) as client:
            return await client.call_tool(name, params, raise_on_error=False)

    async def test_login_challenge_once(self):
        self.replies = [challenge()]
        result = await self.call(login=True)
        self.assertTrue(result.is_error)
        self.assertIn("cf-mitigated", str(result.content))
        self.assertEqual(self.calls, [("POST", "/forum/login.php", None)])

    async def test_login_captcha_once(self):
        self.replies = [web.Response(text='<input name="cap_sid">')]
        result = await self.call(login=True)
        self.assertTrue(result.is_error)
        self.assertIn("CAPTCHA", str(result.content))
        self.assertEqual(len(self.calls), 1)

    async def test_challenge_stops_all_ten_pages(self):
        self.replies = [challenge()]
        result = await self.call()
        self.assertTrue(result.is_error)
        self.assertIn("cf-mitigated", str(result.content))
        self.assertEqual(self.calls, [("GET", "/forum/tracker.php", "0")])

    async def test_forbidden_once(self):
        self.replies = [web.Response(status=403)]
        result = await self.call()
        self.assertTrue(result.is_error)
        self.assertIn("HTTP 403", str(result.content))
        self.assertEqual(len(self.calls), 1)

    async def test_session_expired_once(self):
        self.replies = [web.Response(text='<div class="top-login-box">Sign in</div>')]
        result = await self.call()
        self.assertTrue(result.is_error)
        self.assertIn("sign in", str(result.content))
        self.assertEqual(len(self.calls), 1)

    async def test_failure_on_second_page_is_not_partial_success(self):
        self.replies = [web.Response(text=results(7)), challenge()]
        result = await self.call()
        self.assertTrue(result.is_error)
        self.assertIn("cf-mitigated", str(result.content))
        self.assertEqual(len(self.calls), 2)

    async def test_order_and_stop_at_empty(self):
        self.replies = [web.Response(text=results(i)) for i in (9, 7, None)]
        result = await self.call()
        self.assertFalse(result.is_error, result.content)
        self.assertEqual([r["topic_id"] for r in result.data], [9, 7])
        self.assertEqual([r[2] for r in self.calls], ["0", "50", "100"])

    async def test_repeated_page_stops_without_duplicates(self):
        self.replies = [web.Response(text=results(9)), web.Response(text=results(9))]
        result = await self.call()
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(len(result.data), 1)
        self.assertEqual(len(self.calls), 2)

    async def test_service_page_is_not_empty_search(self):
        self.replies = [web.Response(text="<title>Service unavailable</title>")]
        result = await self.call("search_torrents")
        self.assertTrue(result.is_error)
        self.assertIn("Unexpected RuTracker search page", str(result.content))
        self.assertEqual(len(self.calls), 1)

    async def test_known_empty_search(self):
        self.replies = [web.Response(text=results())]
        result = await self.call()
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(result.data, [])
        self.assertEqual(len(self.calls), 1)

    async def test_topic_requires_post(self):
        self.replies = [web.Response(text="<title>Maintenance</title>")]
        result = await self.call("get_torrent_info")
        self.assertTrue(result.is_error)
        self.assertIn("missing first post", str(result.content))

    async def test_attachment_requires_metainfo(self):
        self.replies = [web.Response(body=b"dummy", headers={
            "Content-Disposition": "attachment; filename=test.torrent"
        })]
        result = await self.call("download_torrent")
        self.assertTrue(result.is_error)
        self.assertIn("metainfo", str(result.content))
        self.assertEqual(len(self.calls), 1)

    async def test_transient_error_still_retries_get(self):
        self.replies = [web.Response(status=503), web.Response(text=results(7))]
        result = await self.call("search_torrents")
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(len(self.calls), 2)
