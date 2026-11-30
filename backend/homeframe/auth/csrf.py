"""CSRF protection — FR-SEC-1 ("CSRF on mutations"), auth-bypass.

Double-submit cookie: a random token is set in a readable (non-HttpOnly) cookie
at login, and every mutating request must echo it in the `X-CSRF-Token` header.
An attacker's page can cause the browser to *send* our cookies but cannot read
them cross-origin, so it cannot produce the matching header.

The session cookie is additionally `SameSite=Lax`, which alone stops
cross-site form POSTs in current browsers. Double-submit is kept as the
belt-and-braces layer because Lax does not cover same-site-but-untrusted
origins (another service on the same LAN hostname) and we serve a runtime that
panels load in a kiosk browser of uncertain vintage.
"""

from __future__ import annotations

import secrets

CSRF_COOKIE_NAME = "hadash_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"

# Methods that may change state; everything else is exempt.
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})

_TOKEN_BYTES = 32


def generate_token() -> str:
    return secrets.token_urlsafe(_TOKEN_BYTES)


def tokens_match(cookie_token: str | None, header_token: str | None) -> bool:
    """Compare in constant time; reject empties rather than treating them equal."""
    if not cookie_token or not header_token:
        return False
    return secrets.compare_digest(cookie_token, header_token)
