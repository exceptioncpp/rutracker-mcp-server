"""Selectable client backend; keep the existing SDK's parsers and MCP tool schemas."""

import asyncio
import os
from pathlib import Path

import aiohttp
from bs4 import BeautifulSoup
from py_rutracker import AsyncRuTrackerClient
from py_rutracker.exceptions import RuTrackerRequestError
from py_rutracker.utils.retry import async_retry_on_network_error

from browser_access import BrowserSession
from challenge_access import VerificationRequired, check_http_response, check_login
from torrent_validation import MAX_RESPONSE_BYTES, validate_torrent


class TrackerClient(AsyncRuTrackerClient):
    def _parse_search_results(self, html_content, return_search_dict=False):
        # The SDK returns [] for any page without its results table. Validate
        # the page before parsing, including the site's no-results notice.
        soup = BeautifulSoup(html_content, "lxml")
        body = soup.select_one("table#tor-tbl tbody")
        if body is not None and body.select_one("a[data-topic_id]"):
            return super()._parse_search_results(html_content, return_search_dict)
        if body is not None and not body.find("tr") and not body.get_text(strip=True):
            return []
        empty_messages = {
            "по вашему запросу ничего не найдено", "ничего не найдено", "раздачи не найдены",
        }
        for notice in soup.select("#tor-tbl, .mrg_16, .msg, .warning, .gen, .row1, .tCenter"):
            message = " ".join(notice.stripped_strings).casefold().strip(" .!")
            if message in empty_messages:
                return []
        raise ValueError("Unexpected RuTracker search page: results could not be confirmed.")


def _require_ok(response: aiohttp.ClientResponse):
    if response.status != 200:
        raise RuTrackerRequestError(
            f"RuTracker returned HTTP {response.status}.", status_code=response.status
        )


class DirectClient(TrackerClient):
    # Keep the SDK's auth data, validation, search and parsing, but own HTTP
    # errors here. Its default handlers erase status codes before retrying.
    async def init(self):
        self.session = aiohttp.ClientSession(
            headers={"User-Agent": self.user_agent},
            raise_for_status=check_http_response,
            timeout=aiohttp.ClientTimeout(total=30),
        )
        try:
            await self.auth()
        except BaseException:
            await self.close()
            raise
        return self.session

    async def _send_auth_request(self, url, data):
        # A login POST must not be replayed by the SDK retry decorator.
        async with self.session.post(url, data=data, ssl=self._ssl_context, proxy=self.proxy) as response:
            _require_ok(response)
            html = await response.text()
            check_login(html)
            self._validate_auth_response(html, response.status, bool(self.session.cookie_jar))

    @async_retry_on_network_error(max_attempts=3, min_wait=2.0, max_wait=10.0)
    async def _get(self, url, params, *, binary=False):
        async with self.session.get(url, params=params, ssl=self._ssl_context, proxy=self.proxy) as response:
            _require_ok(response)
            if not binary:
                html = await response.text()
                check_login(html)
                return html
            if "filename" not in response.headers.get("Content-Disposition", "").lower():
                raise VerificationRequired("No torrent attachment. Check the RuTracker session.")
            content = bytearray()
            async for chunk in response.content.iter_chunked(64 * 1024):
                if len(content) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise ValueError("Torrent attachment exceeds the size limit.")
                content.extend(chunk)
            return validate_torrent(bytes(content))

    async def _send_get_request(self, url, params=None):
        return await self._get(url, params)

    async def _send_get_request_for_download(self, url, params=None, topic_id_or_url=None):
        return await self._get(url, params, binary=True)


class BrowserClient(TrackerClient):
    """Only the SDK's read operations use the dedicated browser session."""

    def __init__(self, profile: Path):
        # The SDK constructor expects non-empty credentials. Browser mode never
        # calls its password-based auth method, and no password is sent or stored.
        super().__init__(login="browser-session", password="browser-session")
        self.browser = BrowserSession(profile)

    async def init(self):
        # No browser is needed for MCP discovery.
        return None

    async def auth(self):
        raise RuntimeError("Browser mode requires an authorized profile.")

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
