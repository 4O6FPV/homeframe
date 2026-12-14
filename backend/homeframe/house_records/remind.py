"""A warranty about to end, told to the adults (house_records/store.py).

Once an hour this looks for an appliance whose warranty ends within its
reminder window and sends each adult with a phone a message for their phone
only (messages/, docs/MESSAGES.md): "seen once, gone everywhere" like any
other. Phone only, because a serial number's warranty is not the kitchen
wall's business, and an adult is a person not marked as a kid
(chores/household.py). Each end date is told once; a new end date (an
extended warranty) is told again. With no adult's phone to tell, nothing is
marked and the next look tries again, so pairing a phone later still hears
of it while the warranty lasts. The admin's list says how long is left
either way.
"""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

from homeframe.core.errors import ServiceError
from homeframe.core.logging import get_logger
from homeframe.house_records.store import Appliance, records_of

log = get_logger(__name__)

EVERY_S = 3600.0
FIRST_S = 120.0
SENDER = "Household records"


def _when(item: Appliance, today: date) -> str:
    end = date.fromisoformat(item.warranty_ends)
    left = (end - today).days
    on = f"{end:%B} {end.day}"
    if left == 0:
        return "ends today"
    if left == 1:
        return f"ends tomorrow, {on}"
    return f"ends in {left} days, on {on}"


def words(item: Appliance, today: date) -> str:
    """'The warranty on the dishwasher ends in 30 days, on January 13.'"""
    return f"The warranty on {item.name} {_when(item, today)}."


def adults_with_phones(ctx: Any) -> list[str]:
    """The `person.*` of every adult a phone message can reach."""
    from homeframe.chores.household import household
    from homeframe.messages.service import messages_of

    service = messages_of(ctx)
    return [m.entity_id for m in household(ctx)
            if m.entity_id and not m.kid and service.has_phone(m.entity_id)]


def look(ctx: Any, today: date | None = None) -> int:
    """One look: the reminders sent (one per appliance told about)."""
    from homeframe.messages.service import messages_of

    today = today or date.today()
    store = records_of(ctx)
    due = store.due(today)
    if not due:
        return 0
    adults = adults_with_phones(ctx)
    if not adults:
        log.info("house_records_reminder_waits", appliances=len(due))
        return 0
    told = 0
    for item in due:
        sent = False
        for person in adults:
            try:
                messages_of(ctx).send(text=words(item, today), person=person, deliver="phone",
                                      hours=72, sender=SENDER)
                sent = True
            except ServiceError as exc:
                log.warning("house_records_reminder_failed", person=person, error=exc.detail)
        if sent:
            store.mark_reminded(item.id, item.warranty_ends)
            told += 1
    return told


async def run(ctx: Any, every: float = EVERY_S, first: float = FIRST_S) -> None:
    # The first look waits for the messages service to be up.
    await asyncio.sleep(first)
    while True:
        try:
            look(ctx)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the next look tries again
            log.exception("house_records_reminder_look_failed")
        await asyncio.sleep(every)
