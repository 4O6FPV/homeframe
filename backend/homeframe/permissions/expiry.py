"""A grant that runs out is noticed on the clock, not at the next tap (#150).

The check needs nothing for a grant to end: one past its time is not read
(policy.py). But two things wait on somebody asking: the expiry's line in the
audit trail, and a TV that still draws what it was given (tv/access.py). This
looks every few seconds, writes the expiries down, and sends each TV whose
grant ended its config again so the control leaves the screen. A TV that
can't be reached is refused by the server all the same, and gets its config
as it connects.
"""

from __future__ import annotations

import asyncio
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: How often expired grants are looked for.
EVERY_S = 15.0


async def push_tvs(tv_ids: list[str]) -> None:
    """Send these TVs their config again."""
    if not tv_ids:
        return
    from homeframe.tv import tvs

    for tv_id in tv_ids:
        try:
            await tvs.push_config(tv_id)
        except Exception as exc:  # noqa: BLE001 - one TV's push must not stop the rest
            log.warning("permissions: TV %s config push failed: %s", tv_id, exc)


async def look(ctx: Any) -> list[str]:
    """One look: write down what ran out, push the TVs it ran out for (their ids)."""
    permissions = getattr(ctx, "permissions", None)
    if permissions is None:
        return []
    await asyncio.to_thread(permissions.note_expired, force=True)
    ended = permissions.take_ended_tvs()
    await push_tvs(ended)
    return ended


async def run(ctx: Any, every: float = EVERY_S) -> None:
    while True:
        await asyncio.sleep(every)
        try:
            await look(ctx)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the next look tries again
            log.exception("permission_grants_expiry_look_failed")
