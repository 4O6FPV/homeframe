"""A tablet's address follows the tablet.

The server talks to Fully Kiosk at `Panel.fully_host` (screen on, screenshots,
settings), but a tablet's address comes from the router and changes with a new
lease — and nobody setting up a wall tablet should need to know what a static
IP is. The tablet's own page connects here every time it loads, so that
connection is where a new address shows up.

**A candidate is proved before it is kept.** Where the page appears to come
from is not always the tablet: behind Docker's published ports every LAN
device arrives as the bridge gateway (172.26.0.1 here — the first version of
this module stored exactly that, 2026-10-30, and the tablet went unreachable),
and behind a proxy as the proxy. So a new address is only stored once Fully
answers there with this tablet's admin password; one that does not is not
tried again for ten minutes. The check runs beside the page, never in its way.
"""

from __future__ import annotations

import asyncio
import ipaddress
import time
from typing import TYPE_CHECKING

from homeframe.core.logging import get_logger
from homeframe.fully.client import FullyError

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext
    from homeframe.models.panel import Panel

log = get_logger(__name__)

RETRY_SECONDS = 600
# (panel id, candidate) -> when it last failed to prove itself.
_refused: dict[tuple[str, str], float] = {}
# Held so a running check is not collected mid-flight.
_running: set[asyncio.Task] = set()


def _split(host_port: str) -> tuple[str, str]:
    host, _, port = host_port.rpartition(":") if host_port.count(":") == 1 else (host_port, "", "")
    return host, port


def candidate_for(ctx: AppContext, panel: Panel, seen_from: str | None) -> str | None:
    """The address worth checking, or None when there is nothing to follow."""
    if panel.kind != "fully" or not panel.fully_host or not seen_from:
        return None
    try:
        address = ipaddress.ip_address(seen_from)
    except ValueError:
        return None
    if not address.is_private or address.is_loopback:
        return None
    if seen_from in ctx.settings.trusted_proxy_ips_list:
        return None
    host, port = _split(panel.fully_host)
    if host == seen_from:
        return None
    # An IPv6 address is bracketed, so it reads as a host and not host:port.
    named = f"[{seen_from}]" if address.version == 6 else seen_from
    candidate = f"{named}:{port}" if port else named
    refused_at = _refused.get((panel.id, candidate))
    if refused_at is not None and time.monotonic() - refused_at < RETRY_SECONDS:
        return None
    return candidate


async def prove_and_follow(ctx: AppContext, panel: Panel, candidate: str) -> bool:
    """Store `candidate` if this tablet's Fully answers there; whether it did."""
    client = ctx.fully.client_for(panel.model_copy(update={"fully_host": candidate}))
    if client is None:
        return False
    try:
        await client.device_info()
    except (FullyError, OSError) as exc:
        _refused[(panel.id, candidate)] = time.monotonic()
        log.info("fully_address_not_followed", panel=panel.id, candidate=candidate, why=str(exc))
        return False
    ctx.panels.update(panel.id, {"fully_host": candidate})
    ctx.events.record(panel.id, "address_changed", was=panel.fully_host, now=candidate)
    log.info("fully_address_followed", panel=panel.id, was=panel.fully_host, now=candidate)
    return True


def follow_address(ctx: AppContext, panel: Panel, seen_from: str | None) -> None:
    """Check, beside the page's connection, whether the tablet has moved."""
    candidate = candidate_for(ctx, panel, seen_from)
    if candidate is None:
        return
    task = asyncio.get_running_loop().create_task(prove_and_follow(ctx, panel, candidate))
    _running.add(task)
    task.add_done_callback(_running.discard)
