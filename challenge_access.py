"""Recognize challenge responses before the RuTracker HTML parser sees them."""

from collections.abc import Mapping
from typing import Any

CHALLENGE_MESSAGE = (
    "RuTracker requires Cloudflare verification (cf-mitigated: challenge). "
    "Complete the verification in a normal browser. If using the browser backend, "
    "navigate to RuTracker in its opened window and then retry the MCP call."
)


class VerificationRequired(RuntimeError):
    """The site requires the user's attention."""


def check_challenge(headers: Mapping[str, str]) -> None:
    if any(
        key.lower() == "cf-mitigated" and value.strip().lower() == "challenge"
        for key, value in headers.items()
    ):
        raise VerificationRequired(CHALLENGE_MESSAGE)


async def check_http_response(response: Any) -> None:
    """aiohttp response hook; leave unrelated HTTP status handling to the SDK."""
    try:
        check_challenge(response.headers)
    except VerificationRequired:
        response.release()
        raise
