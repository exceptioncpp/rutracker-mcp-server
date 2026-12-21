"""Selectable client backend; keep the existing SDK's parsers and MCP tool schemas."""

import asyncio
import os
from pathlib import Path

import aiohttp
from py_rutracker import AsyncRuTrackerClient

from browser_access import BrowserSession
from challenge_access import check_http_response


class DirectClient(AsyncRuTrackerClient):
    async def init(self):
        self.session = aiohttp.ClientSession(
            headers={"User-Agent": self.user_agent},
            raise_for_status=check_http_response,
        )
        try:
            await self.auth()
        except BaseException:
            await self.close()
            raise
        return self.session


class BrowserClient(AsyncRuTrackerClient):
    """Only the SDK's read operations use the dedicated browser session."""

    def __init__(self, profile: Path):
        # The SDK constructor expects non-empty credentials. Browser mode never
        # calls its password-based auth method, and no password is sent or stored.
        super().__init__(login="browser-session", password="browser-session")
        self.browser = BrowserSession(profile)

    async def init(self):
        # The first tool call opens the visible browser, allowing MCP discovery
        # to succeed even if the site requires interactive sign-in.
        return None

    async def auth(self):
        raise RuntimeError("Sign in interactively in the dedicated browser window.")

    async def _send_get_request(self, url, params=None):
        return await self.browser.request(url, params)

    async def _send_get_request_for_download(self, url, params=None, topic_id_or_url=None):
        return await self.browser.request(url, params, binary=True)

    async def _send_post_request(self, url, data):
        raise RuntimeError("Browser prototype only supports the existing MCP read tools.")

    async def close(self):
        await self.browser.close()


class ClientManager:
    """Create the client lazily, without contacting the tracker during tools/list."""

    def __init__(self):
        self.backend = os.environ.get("RUTRACKER_HTTP_BACKEND", "direct").strip().lower()
        self._client = None
        self._lock = asyncio.Lock()
        if self.backend not in {"direct", "browser"}:
            raise ValueError("RUTRACKER_HTTP_BACKEND must be 'direct' or 'browser'.")

    async def get(self):
        async with self._lock:
            if self._client is not None:
                return self._client

            proxy = os.environ.get("RUTRACKER_PROXY")
            if self.backend == "browser":
                if proxy:
                    raise ValueError(
                        "RUTRACKER_PROXY is only supported by the direct backend. "
                        "Clear it or use your normal browser network route."
                    )
                client = BrowserClient(Path(os.environ.get(
                    "RUTRACKER_BROWSER_PROFILE", ".rutracker-browser"
                )))
            else:
                login = os.environ.get("RUTRACKER_LOGIN")
                password = os.environ.get("RUTRACKER_PASSWORD")
                if not login or not password:
                    raise ValueError("Set RUTRACKER_LOGIN and RUTRACKER_PASSWORD for direct mode.")
                client = DirectClient(login=login, password=password, proxy=proxy or None)

            try:
                await client.init()
            except BaseException:
                await client.close()
                raise
            self._client = client
            return client

    async def close(self):
        async with self._lock:
            if self._client is not None:
                try:
                    await self._client.close()
                finally:
                    self._client = None
