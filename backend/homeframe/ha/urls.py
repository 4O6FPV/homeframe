"""Home Assistant URL normalisation.

The operator types something like `homeassistant.local:8123` or
`https://ha.example.com/` into the setup wizard; the client needs
`wss://ha.example.com/api/websocket`. This module is the single place that
translation happens, so the wizard's "test connection" and the long-lived
client can never disagree about what they are connecting to.

Scheme handling is strict: only http/https/ws/wss are accepted. A `file://` or
`javascript:` URL reaching a connection attempt would be a fault, and the URL
is operator-supplied through an authenticated endpoint but still worth
constraining (malformed data).
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit

from homeframe.ha.errors import HAInvalidURL

WEBSOCKET_PATH = "/api/websocket"

# Hostnames, IPv4 literals, and the hex/colon form of an IPv6 literal that
# `urlsplit().hostname` returns with the brackets already stripped.
_HOST_PATTERN = re.compile(r"^[A-Za-z0-9._~-]+$|^[0-9A-Fa-f:.]+$")

_SCHEME_TO_WS = {
    "http": "ws",
    "https": "wss",
    "ws": "ws",
    "wss": "wss",
}


def normalize_base_url(raw: str) -> str:
    """Return a clean `scheme://host[:port]` base URL with no trailing slash.

    A bare `host:port` is assumed to be http — that is what a LAN HA install
    almost always is, and requiring the operator to type the scheme is a
    pointless failure mode.
    """
    if not isinstance(raw, str) or not raw.strip():
        raise HAInvalidURL("Home Assistant URL must not be empty")

    candidate = raw.strip()
    if "://" not in candidate:
        candidate = f"http://{candidate}"

    parts = urlsplit(candidate)
    scheme = parts.scheme.lower()
    if scheme not in _SCHEME_TO_WS:
        raise HAInvalidURL(
            f"Unsupported URL scheme {parts.scheme!r}; use http, https, ws, or wss"
        )
    if not parts.hostname:
        raise HAInvalidURL(f"Could not parse a hostname from {raw!r}")

    # A hostname is letters, digits, dots and hyphens (or an IPv6 literal in
    # brackets, which `hostname` has already unwrapped). Without this check
    # "not a url" becomes "http://not a url" and is stored happily — the scheme
    # prefix makes it look parsed, and the operator only finds out when every
    # request fails with something that does not mention the address at all.
    if not _HOST_PATTERN.fullmatch(parts.hostname):
        raise HAInvalidURL(f"{parts.hostname!r} is not a valid hostname")

    # Credentials embedded in the URL would end up in logs and config records.
    if parts.username or parts.password:
        raise HAInvalidURL(
            "Credentials in the URL are not supported; use a long-lived access token"
        )

    http_scheme = "https" if scheme in ("https", "wss") else "http"
    return urlunsplit((http_scheme, parts.netloc, "", "", "")).rstrip("/")


# Inside Home Assistant as an add-on, Home Assistant is reached through the
# Supervisor's proxy: REST under http://supervisor/core/api/..., the websocket
# at ws://supervisor/core/websocket, with the add-on's SUPERVISOR_TOKEN.
SUPERVISOR_URL = "http://supervisor"


def is_supervisor(base_url: str) -> bool:
    return urlsplit(base_url).hostname == "supervisor"


def websocket_url(base_url: str) -> str:
    """`http://ha:8123` → `ws://ha:8123/api/websocket` (add-on: the Supervisor's proxy)."""
    if is_supervisor(base_url):
        return "ws://supervisor/core/websocket"
    parts = urlsplit(normalize_base_url(base_url))
    ws_scheme = _SCHEME_TO_WS[parts.scheme.lower()]
    return urlunsplit((ws_scheme, parts.netloc, WEBSOCKET_PATH, "", ""))


def rest_url(base_url: str, path: str) -> str:
    """A Home Assistant REST path (`/api/...`) on this connection."""
    root = "http://supervisor/core" if is_supervisor(base_url) else base_url.rstrip("/")
    return root + path
