"""Recognize challenge responses before the RuTracker HTML parser sees them."""

from collections.abc import Mapping
from typing import Any

from bs4 import BeautifulSoup

CHALLENGE_MESSAGE = (
    "RuTracker requires Cloudflare verification (cf-mitigated: challenge). "
    "Request stopped. Do not retry automatically."
)
LOGIN_MESSAGE = "RuTracker sign in required or session expired. Request stopped."


class VerificationRequired(RuntimeError):
    """The site requires the user's attention."""


def check_challenge(headers: Mapping[str, str]) -> None:
    if any(
        key.lower() == "cf-mitigated" and value.strip().lower() == "challenge"
        for key, value in headers.items()
    ):
        raise VerificationRequired(CHALLENGE_MESSAGE)


def check_login(html: str) -> None:
    """Distinguish the site's own login form and CAPTCHA from Cloudflare."""
    if not any(marker in html for marker in ("top-login-box", "login_password", "cap_sid")):
        return
    soup = BeautifulSoup(html, "html.parser")
    if soup.select_one('input[name="cap_sid"]'):
        raise VerificationRequired("RuTracker CAPTCHA required. Request stopped.")
    if not soup.select_one("#logged-in-username") and soup.select_one(
        '#top-login-box, .top-login-box, input[name="login_password"]'
    ):
        raise VerificationRequired(LOGIN_MESSAGE)


async def check_http_response(response: Any) -> None:
    """aiohttp response hook; reject challenges before reading the body."""
    try:
        check_challenge(response.headers)
    except VerificationRequired:
        response.release()
        raise
