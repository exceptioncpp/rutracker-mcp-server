import base64
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import aiohttp
from aiohttp import web

from browser_access import BrowserSession, is_site, validate_result, with_params
from challenge_access import VerificationRequired, check_challenge, check_http_response

SITE = "https://rutracker.org/forum/tracker.php"


class ResponseTests(unittest.TestCase):
    def test_challenge_identified_case_insensitively(self):
        with self.assertRaisesRegex(VerificationRequired, "cf-mitigated"):
            check_challenge({"CF-Mitigated": " challenge "})

    def test_unrelated_status_and_headers_ignored(self):
        check_challenge({"server": "cloudflare", "content-type": "text/html"})

    def test_scope(self):
        self.assertTrue(is_site(SITE))
        for url in [
            "http://rutracker.org",
            "https://rutracker.org.evil.example",
            "https://rutracker.org:444/",
            "https://user:password@rutracker.org/",
            "https://other.example/",
        ]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                with_params(url)

    def test_query_encoding(self):
        self.assertEqual(with_params(SITE + "?a=1", {"nm": "hello world"}), SITE + "?a=1&nm=hello+world")

    def test_browser_challenge_does_not_reach_parser(self):
        with self.assertRaises(VerificationRequired):
            validate_result({"url": SITE, "status": 403, "headers": {"cf-mitigated": "challenge"}}, False)

    def test_http_error_is_not_empty_result(self):
        with self.assertRaisesRegex(RuntimeError, "HTTP 403"):
            validate_result({"url": SITE, "status": 403, "headers": {}}, False)

    def test_login_page(self):
        with self.assertRaises(VerificationRequired):
            validate_result({"url": SITE, "status": 200, "headers": {}, "text": '<div id="top-login-box">Sign in</div>'}, False)

    def test_html(self):
        html = '<div id="logged-in-username">account</div><h1>Тест</h1>'
        self.assertEqual(validate_result({"url": SITE, "status": 200, "headers": {}, "text": html}, False), html)

    def test_binary_attachment(self):
        content = b"d4:infod6:lengthi1e4:name4:test12:piece lengthi16384e6:pieces20:" + b"a" * 20 + b"ee"
        result = {"url": SITE, "status": 200, "headers": {"content-disposition": 'attachment; filename="test.torrent"'}, "base64": base64.b64encode(content).decode()}
        self.assertEqual(validate_result(result, True), content)
        with self.assertRaises(VerificationRequired):
            validate_result({**result, "headers": {}}, True)

    def test_browser_rejects_fake_attachment(self):
        with self.assertRaisesRegex(ValueError, "metainfo"):
            validate_result({
                "url": SITE, "status": 200,
                "headers": {"content-disposition": "attachment; filename=test.torrent"},
                "base64": base64.b64encode(b"dummy").decode(),
            }, True)

    def test_reject_alternate_origin(self):
        with self.assertRaises(ValueError):
            validate_result({"url": "https://other.example", "status": 200, "headers": {}, "text": "ok"}, False)


class AsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_aiohttp_hook_detects_real_response(self):
        async def challenge(_request):
            return web.Response(status=403, headers={"cf-mitigated": "challenge"}, text="challenge")
        async def ordinary(_request):
            return web.Response(status=403, text="ordinary")
        app = web.Application()
        app.router.add_get("/challenge", challenge)
        app.router.add_get("/ordinary", ordinary)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        try:
            async with aiohttp.ClientSession(raise_for_status=check_http_response) as client:
                with self.assertRaises(VerificationRequired):
                    async with client.get(f"http://127.0.0.1:{port}/challenge"):
                        self.fail("Challenge must not reach caller")
                async with client.get(f"http://127.0.0.1:{port}/ordinary") as response:
                    self.assertEqual(response.status, 403)
        finally:
            await runner.cleanup()

    async def test_navigation_distinguishes_challenge_and_plain_forbidden(self):
        session = BrowserSession(Path(".rutracker-browser"))
        for headers, error, pattern in [
            ({"cf-mitigated": "challenge"}, VerificationRequired, "cf-mitigated"),
            ({}, RuntimeError, "HTTP 403"),
        ]:
            response = Mock(url=SITE, status=403, headers=headers)
            session._page = Mock(goto=AsyncMock(return_value=response))
            with self.assertRaisesRegex(error, pattern):
                await session._navigate()
            session._page.goto.assert_awaited_once()

    async def test_browser_reports_missing_login(self):
        session = BrowserSession(Path(".rutracker-browser"))
        page = Mock(url=SITE)
        page.locator.return_value.count = AsyncMock(return_value=0)
        page.evaluate = AsyncMock()
        session._page = page
        with patch.object(session, "_open", new=AsyncMock()):
            with self.assertRaisesRegex(VerificationRequired, "sign in"):
                await session.request(SITE)
        page.evaluate.assert_not_awaited()

    async def test_browser_uses_authorized_page(self):
        session = BrowserSession(Path(".rutracker-browser"))
        page = Mock(url=SITE)
        page.locator.return_value.count = AsyncMock(return_value=1)
        page.evaluate = AsyncMock(return_value={"url": SITE, "status": 200, "headers": {}, "text": "results"})
        session._page = page
        with patch.object(session, "_open", new=AsyncMock()):
            self.assertEqual(await session.request(SITE), "results")
        page.evaluate.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
