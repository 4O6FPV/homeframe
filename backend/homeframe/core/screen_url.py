"""The address a screen, a phone or a Pi should use to reach this server.

Pages and install lines tell a device where the server is, and the natural
answer is the address the admin's browser used. Inside Home Assistant (the
add-on's ingress) that is Home Assistant's own address plus a prefix only a
signed-in Home Assistant browser can use, so the answer there is the server's
own address on the home network instead (auth/ingress.py).
"""

from __future__ import annotations

from typing import Any

from starlette.requests import Request

from homeframe.auth.ingress import ingress_path


def lan_origin(port: int) -> str | None:
    """http://<the host's first LAN address>:<port>, or None when it has none."""
    from homeframe.announce import lan_addresses

    addresses = lan_addresses()
    return f"http://{addresses[0]}:{port}" if addresses else None


def screen_base(request: Request, ctx: Any) -> str:
    """Like `str(request.base_url)` (with its trailing slash), but never Home
    Assistant's ingress address."""
    if ingress_path(request.scope):
        origin = lan_origin(ctx.settings.port)
        if origin:
            return origin + "/"
    return str(request.base_url)


def screen_host(request: Request, ctx: Any) -> str | None:
    """The host part of `screen_base`."""
    from urllib.parse import urlsplit

    return urlsplit(screen_base(request, ctx)).hostname
