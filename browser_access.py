"""Use a dedicated, visible browser with an interactively authorized RuTracker session.

This backend neither exports cookies nor attempts to solve interactive verification.
It asks the user to complete checks in the browser window.
"""

import asyncio
import base64
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl

from challenge_access import VerificationRequired, check_challenge

SITE = "https://rutracker.org"
FORUM = SITE + "/forum/index.php"
LOGIN_SELECTOR = "#logged-in-username"
MAX_RESPONSE_BYTES = 10 * 1024 * 1024

# Keep the request in the visible browser's ordinary, same-origin context.
_FETCH = """
async ({url, binary, limit}) => {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 30000);
    try {
        const response = await fetch(url, {
            method: 'GET', credentials: 'same-origin', mode: 'same-origin',
            redirect: 'follow', signal: controller.signal
        });
        const headers = Object.fromEntries(response.headers.entries());
        if (headers['cf-mitigated'] === 'challenge' || !response.ok) {
            return {status: response.status, url: response.url, headers};
        }
        const reader = response.body.getReader();
        const parts = [];
        let length = 0;
        while (true) {
            const {done, value} = await reader.read();
            if (done) break;
            length += value.length;
            if (length > limit) {
                await reader.cancel();
                throw new Error('Response exceeds configured size limit');
            }
            parts.push(value);
        }
        const bytes = new Uint8Array(length);
        let offset = 0;
        for (const part of parts) {
            bytes.set(part, offset);
            offset += part.length;
        }
        if (binary) {
            let encoded = '';
            for (let i = 0; i < bytes.length; i += 0x4000) {
                encoded += String.fromCharCode(...bytes.subarray(i, i + 0x4000));
            }
            return {status: response.status, url: response.url, headers, base64: btoa(encoded)};
        }
        const prefix = new TextDecoder('ascii').decode(bytes.subarray(0, 4096));
        const charset = (headers['content-type'] || '').match(/charset\\s*=\\s*["']?([\\w-]+)/i)?.[1]
            || prefix.match(/charset\\s*=\\s*["']?([\\w-]+)/i)?.[1]
            || 'utf-8';
        return {
            status: response.status, url: response.url, headers,
            text: new TextDecoder(charset).decode(bytes)
        };
    } finally {
        clearTimeout(timeout);
    }
}
"""


def is_site(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https"
            and parsed.hostname == "rutracker.org"
            and parsed.port in (None, 443)
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        return False


def with_params(url: str, params=None) -> str:
    if not is_site(url):
        raise ValueError("Browser backend only accepts https://rutracker.org URLs.")
    if not params:
        return url
    parts = urlsplit(url)
    query = urlencode(parse_qsl(parts.query, keep_blank_values=True) + list(
        params.items() if hasattr(params, "items") else params
    ), doseq=True)
    return urlunsplit(parts._replace(query=query))


def validate_result(result: dict, binary: bool):
    if not is_site(result.get("url", "")):
        raise ValueError("RuTracker redirected outside its expected origin.")
    headers = result["headers"]
    check_challenge(headers)
    if result["status"] != 200:
        raise RuntimeError(f"RuTracker returned HTTP {result['status']}.")
    if binary:
        if "filename" not in headers.get("content-disposition", "").lower():
            raise VerificationRequired("No torrent attachment. Check the RuTracker browser session.")
        content = base64.b64decode(result["base64"], validate=True)
        if len(content) > MAX_RESPONSE_BYTES or not content.startswith(b"d"):
            raise ValueError("Response is not a valid-looking torrent file.")
        return content
    html = result["text"]
    if 'id="logged-in-username"' not in html and "top-login-box" in html:
        raise VerificationRequired("RuTracker session expired. Sign in again in the browser.")
    return html


class BrowserSession:
    def __init__(self, profile: Path):
        self.profile = profile.expanduser().resolve()
        self._playwright = None
        self._context = None
        self._page = None
        # One interactive profile, one request at a time.
        self._lock = asyncio.Lock()

    async def _open(self):
        if self._context is not None:
            if self._page is None or self._page.is_closed():
                self._page = await self._context.new_page()
                await self._page.goto(FORUM, wait_until="domcontentloaded", timeout=30000)
            return
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RuntimeError("Install requirements-browser.txt and Chromium first.") from exc
        self.profile.mkdir(parents=True, exist_ok=True)
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None
        self._playwright = await async_playwright().start()
        try:
            self._context = await self._playwright.chromium.launch_persistent_context(
                str(self.profile), headless=False
            )
            self._context.on("close", self._on_closed)
            self._page = self._context.pages[0] if self._context.pages else await self._context.new_page()
            await self._page.goto(FORUM, wait_until="domcontentloaded", timeout=30000)
        except BaseException:
            await self.close()
            raise

    def _on_closed(self, _context):
        self._context = None
        self._page = None

    async def request(self, url: str, params=None, *, binary=False):
        target = with_params(url, params)
        async with self._lock:
            await self._open()
            if not is_site(self._page.url) or not await self._page.locator(LOGIN_SELECTOR).count():
                raise VerificationRequired(
                    "In the opened Chromium window, complete any site verification "
                    "and sign in to your RuTracker account. Then retry this MCP call. "
                    "Keep the browser window open."
                )
            result = await self._page.evaluate(
                _FETCH, {"url": target, "binary": binary, "limit": MAX_RESPONSE_BYTES}
            )
            return validate_result(result, binary)

    async def close(self):
        try:
            if self._context is not None:
                await self._context.close()
        finally:
            self._context = None
            self._page = None
            if self._playwright is not None:
                await self._playwright.stop()
                self._playwright = None
