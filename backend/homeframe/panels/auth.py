"""Panel device-token authentication, and the URL a token is handed out in."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from homeframe.core.logging import get_logger
from homeframe.models.panel import Panel

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

log = get_logger(__name__)


def authenticate(ctx: AppContext, presented: Iterable[str | None], ip: str) -> Panel | None:
    """The panel the first *authenticating* token belongs to, or None.

    `presented` is every token the request carried, in the order they are
    tried. The first that *authenticates*, not the first that exists. That
    distinction is the whole of a bug that stranded the Living Room tablet,
    and it could not recover on its own:

      - the panel's token was rotated while the tablet was parked on another
        page, so it still held a cookie carrying the old one;
      - the kiosk URL carries the new token, correctly;
      - `header or cookie or query` picked the *cookie*, which no longer
        authenticates, so the request was anonymous;
      - `/panel` then refused it — "A panel device token is required" — and
        every reload did exactly the same thing, because the stale cookie went
        along every time.

    A token in the URL is somebody deliberately pointing this device at this
    panel. It must be able to overrule a cookie the device happens to be
    carrying, or a rotation is a one-way trip to a screen nobody can fix
    without clearing browser data on the wall.

    Two passes. The first is the digest compare, for every presented token,
    and it is all a fully migrated fleet ever runs. The second — the Argon2
    verify against whichever panels still hold a legacy hash — is entered
    only while such panels exist, and under a per-client limiter, so a junk
    storm cannot buy unbounded KDF work off the residue. Tokens are
    de-duplicated first: a stale cookie repeating the header used to cost a
    second full scan of the same string.
    """
    tokens: list[str] = []
    for token in presented:
        if token and token not in tokens:
            tokens.append(token)
    if not tokens:
        return None

    for token in tokens:
        panel = ctx.panels.authenticate(token, allow_legacy=False)
        if panel is not None:
            return panel

    if not ctx.panels.has_legacy_tokens():
        return None
    if not ctx.panel_auth_limiter.check(ip):
        log.debug("panel_auth_legacy_rate_limited", ip=ip)
        return None
    for token in tokens:
        panel = ctx.panels.authenticate(token, allow_legacy=True)
        if panel is not None:
            return panel
    return None


def kiosk_url(base_url: str, token: str) -> str:
    """The URL to point a kiosk browser at — what a provisioning QR encodes.

    `/panel`, not `/dashboards/<id>`. Naming the dashboard here writes a decision
    onto the device: reassigning from the admin switches a running panel live, but
    the URL the browser boots to sits in `~/.xinitrc` or a unit file, so a reboot
    returns it to whatever was provisioned and the admin's change turns out not to
    have been durable. `/panel` asks the server every time, so the only place that
    decides is the only place that should. See ENDPOINT-CONTRACT.md.
    """
    base = base_url.rstrip("/")
    return f"{base}/panel?token={token}"
