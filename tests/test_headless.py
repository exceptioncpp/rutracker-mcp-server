"""Opt-in Playwright test using synthetic pages in a fresh offline context."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from challenge_access import VerificationRequired
from client_access import BrowserClient


@unittest.skipUnless(os.getenv("TEST_HEADLESS") == "1", "requires Playwright Chromium")
class HeadlessTests(unittest.IsolatedAsyncioTestCase):
    async def test_navigation_and_search(self):
        from playwright.async_api import BrowserType

        launch = BrowserType.launch_persistent_context
        urls = []

        async def fixture(route):
            path = urlsplit(route.request.url).path
            urls.append(path)
            status, headers = 200, {"Content-Type": "text/html; charset=utf-8"}
            if path == "/forum/index.php":
                if scenario == "challenge":
                    status, headers["cf-mitigated"] = 403, "challenge"
                    html = "<title>Verification</title>"
                elif scenario == "login":
                    html = '<div id="top-login-box">Sign in</div>'
                else:
                    html = '<span id="logged-in-username">Test</span>'
            elif path == "/forum/tracker.php":
                html = '<table id="tor-tbl"><tbody></tbody></table>'
            else:
                return await route.abort()
            await route.fulfill(status=status, headers=headers, body=html)

        async def offline(engine, user_data_dir, **options):
            self.assertTrue(options["headless"])
            ctx = await launch(engine, user_data_dir, offline=True, service_workers="block", **options)
            await ctx.route("**/*", fixture)
            return ctx

        with tempfile.TemporaryDirectory() as directory, patch.object(
            BrowserType, "launch_persistent_context", offline
        ), patch.dict(os.environ, RUTRACKER_BROWSER_HEADLESS="true"):
            for scenario, reason in (("challenge", "cf-mitigated"), ("login", "sign in"), ("ready", None)):
                with self.subTest(scenario=scenario):
                    urls.clear()
                    client = BrowserClient(Path(directory) / scenario)
                    try:
                        await client.init()
                        if reason:
                            with self.assertRaisesRegex(VerificationRequired, reason):
                                await client.search("Ubuntu")
                            self.assertNotIn("/forum/tracker.php", urls)
                        else:
                            self.assertEqual(await client.search("Ubuntu"), [])
                            self.assertEqual(urls.count("/forum/tracker.php"), 1)
                    finally:
                        await client.close()
