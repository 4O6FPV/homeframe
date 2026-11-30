"""Giving a TV a new device token without ever locking it out.

A new token reaches the TV over ADB (`am start ... ProvisionActivity`), which
says nothing about whether the app ran and kept it: `am start` returns as soon
as the intent is queued, and on a Shield whose system restarted under the
install (2026-11-27: a force-stop with the key service bound took the system
down, and the provision sent during the restart never started the activity)
nothing ran at all. The server used to switch to the new token regardless, the
TV kept the old one, and it was refused (WebSocket 403) every minute for
40 minutes until a second deploy.

So the new token is *offered*, not swapped in: it is kept as the TV's
`pending_token_hash` next to the current `token_hash`, and either opens the TV.
The first request the TV makes with the new one (its socket reconnecting after
the provision) promotes it: it becomes `token_hash` and the old one stops
working. A provision that never took leaves the TV on its old token, still
accepted; the next offer replaces the pending one. There is no moment when the
server holds a token the TV doesn't.

`hand_over` is what a deploy runs: provision, wait for the TV to come back with
the new token, provision again (with a pause) if it doesn't, and say whether
the hand-over was confirmed.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.tv import store as db

log = get_logger(__name__)

#: How long each provision is given for the TV to reconnect with the new token,
#: and the pause before the next try (an app still starting after the install,
#: a system still restarting).
WAITS = (30.0, 20.0, 20.0)
PAUSES = (0.0, 3.0, 8.0)
POLL = 1.0

# What `am start` prints when the activity was not started (any of these, the
# intent went nowhere and the provision is retried at once).
_AM_ERRORS = ("Error", "Exception", "does not exist", "not started", "Can't find service")


def offer(tv_id: str, new_hash: str) -> None:
    """Accept `new_hash` for this TV beside its current token, until it is used."""
    db.x("update tvs set pending_token_hash = ? where id = ?", new_hash, tv_id)


def promote(row: dict[str, Any]) -> dict[str, Any]:
    """The TV used its pending token: that is its token now, the old one is dropped."""
    db.x(
        "update tvs set token_hash = pending_token_hash, pending_token_hash = null "
        "where id = ? and pending_token_hash = ?",
        row["id"],
        row["pending_token_hash"],
    )
    log.info("tv_token_promoted", tv=row["id"])
    return {**row, "token_hash": row["pending_token_hash"], "pending_token_hash": None}


def match(presented_hash: str) -> dict[str, Any] | None:
    """The TV holding this token (its current or its pending one); a pending one is
    promoted here, on first use."""
    rows = db.q(
        "select * from tvs where token_hash = ? or pending_token_hash = ?",
        presented_hash,
        presented_hash,
    )
    if not rows:
        return None
    row = rows[0]
    if row.get("pending_token_hash") == presented_hash:
        row = promote(row)
    return row


def confirmed(tv_id: str, new_hash: str) -> bool:
    """The TV has come back with `new_hash` (it was promoted)."""
    rows = db.q("select token_hash from tvs where id = ?", tv_id)
    return bool(rows) and rows[0]["token_hash"] == new_hash


def am_failed(out: str) -> bool:
    """`am start` says the activity was not started."""
    return any(marker in (out or "") for marker in _AM_ERRORS)


async def _wait(tv_id: str, new_hash: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while not confirmed(tv_id, new_hash):
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(POLL)
    return True


async def hand_over(tv_id: str, new_hash: str, provision: Any) -> dict[str, Any]:
    """Offer `new_hash`, then run `provision()` (an async call handing the token to the
    TV; it returns `am start`'s output) until the TV reconnects with it.

    {"confirmed": bool, "attempts": n}. Unconfirmed, the TV is still on its old
    token (still accepted) and the new one stays pending: a TV that picks it up
    later is promoted then."""
    offer(tv_id, new_hash)
    attempts = 0
    for wait, pause in zip(WAITS, PAUSES, strict=True):
        if pause:
            await asyncio.sleep(pause)
        attempts += 1
        try:
            out = await provision()
        except Exception as exc:  # noqa: BLE001 - adb hiccup: wait out the pause and retry
            log.info("tv_provision_failed", tv=tv_id, attempt=attempts, error=str(exc)[:200])
            continue
        if am_failed(out):
            log.info("tv_provision_not_started", tv=tv_id, attempt=attempts, out=out[-200:])
            continue
        if await _wait(tv_id, new_hash, wait):
            return {"confirmed": True, "attempts": attempts}
        log.info("tv_token_not_picked_up", tv=tv_id, attempt=attempts)
    return {"confirmed": confirmed(tv_id, new_hash), "attempts": attempts}
