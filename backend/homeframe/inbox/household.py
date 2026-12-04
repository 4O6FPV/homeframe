"""What the inbox's reader is told about the house, and how its answers are
mapped back: the people, their calendars, the lists, the meal plan, the zone.

The reader gets names only (never an entity id, an email or a room), enough to
say who an event is for. The mapping back to a person and a calendar is done
here, in code, with a confidence of its own: "Mia's recital" is Mia's when the
house has exactly one Mia.
"""

from __future__ import annotations

import os
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from homeframe.core.logging import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class Member:
    id: str
    name: str
    kid: bool
    calendars: tuple[str, ...] = ()


@dataclass(frozen=True)
class Household:
    members: tuple[Member, ...]
    #: Calendars that take new events: (entity id, name), the house's first.
    calendars: tuple[tuple[str, str], ...]
    lists: tuple[tuple[str, str], ...]
    shopping_list: str | None
    meals: bool
    zone: str
    today: date
    default_calendar: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def tz(self) -> tzinfo:
        return zone_info(self.zone)

    def describe(self) -> str:
        """The household, in words for the reader's instructions."""
        people = ", ".join(
            f"{m.name}{' (a child)' if m.kid else ''}" for m in self.members
        ) or "not listed"
        lists = ", ".join(name for _, name in self.lists) or "a shopping list"
        return (
            f"Today is {self.today.strftime('%A')} {self.today.isoformat()}, "
            f"time zone {self.zone}. The household: {people}. "
            f"Their lists: {lists}. "
            + ("They plan meals. " if self.meals else "")
        )


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in text if not unicodedata.combining(ch)).casefold().strip()


def zone_name() -> str:
    zone = os.environ.get("TZ") or ""
    try:
        ZoneInfo(zone)
        return zone
    except (ZoneInfoNotFoundError, ValueError):
        return "UTC"


def zone_info(zone: str) -> tzinfo:
    try:
        return ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


async def gather(ctx: Any, default_calendar: str = "") -> Household:
    """The house as the reader and the mapping need it, now."""
    from homeframe.chores.household import household
    from homeframe.core import calendar_edit
    from homeframe.panels import quick

    members: list[Member] = []
    try:
        for member in household(ctx):
            record = ctx.people.get(member.id)
            own = tuple(record.own_calendars) if record is not None else ()
            members.append(Member(member.id, member.name, member.kid, own))
    except Exception:  # noqa: BLE001 - no people yet is a house of nobody
        log.info("inbox_household_unavailable")
    calendars: list[tuple[str, str]] = []
    owned = {c for m in members for c in m.calendars}
    for info in quick._entities(ctx, "calendar"):  # noqa: SLF001
        state = await quick._state(ctx, info.entity_id)  # noqa: SLF001
        if "create" not in calendar_edit.supported(state):
            continue
        calendars.append((info.entity_id, quick._name(state, info.entity_id, info.name or "")))  # noqa: SLF001
    # The house's own calendars (nobody's) first: what an event for everyone goes to.
    calendars.sort(key=lambda c: (c[0] in owned, c[1].casefold()))
    lists, shopping = quick._lists(ctx)  # noqa: SLF001
    ids = [c[0] for c in calendars]
    default = default_calendar if default_calendar in ids else (ids[0] if ids else None)
    zone = zone_name()
    return Household(
        members=tuple(members),
        calendars=tuple(calendars),
        lists=tuple((entry["id"], entry["name"]) for entry in lists),
        shopping_list=shopping,
        meals=quick._meals(ctx),  # noqa: SLF001
        zone=zone,
        today=datetime.now(zone_info(zone)).date(),
        default_calendar=default,
    )


def match_people(names: list[str], members: tuple[Member, ...]) -> tuple[list[Member], float]:
    """The household members `names` mean, and how sure that is (0..1).

    A full name or a first name that only one member has is sure; a name two
    members share, or that nobody has, lowers it. "Everyone" and "family" are
    everybody, sure.
    """
    if not names:
        return [], 1.0
    found: list[Member] = []
    sure = 1.0
    for raw in names:
        name = _fold(raw)
        if not name:
            continue
        if name in {"everyone", "everybody", "family", "the family", "all", "household"}:
            return list(members), 1.0
        exact = [m for m in members if _fold(m.name) == name]
        first = [m for m in members if _fold(m.name).split(" ")[0] == name.split(" ")[0]]
        if len(exact) == 1:
            hit = exact
        elif len(first) == 1:
            hit, sure = first, min(sure, 0.85)
        elif first:
            hit, sure = [], min(sure, 0.4)
        else:
            hit, sure = [], min(sure, 0.5)
        for member in hit:
            if member not in found:
                found.append(member)
    return found, sure


def calendar_for(people: list[Member], house: Household) -> str | None:
    """One person with a calendar of their own that takes events: theirs.
    Anyone else, or several people: the house's calendar."""
    takes = {c[0] for c in house.calendars}
    if len(people) == 1:
        for entity_id in people[0].calendars:
            if entity_id in takes:
                return entity_id
    return house.default_calendar


def list_for(hint: str, house: Household) -> str | None:
    """The list a task goes to: shopping for something to buy, else the first
    other list whose name the hint mentions, else the first other list."""
    ids = [entry[0] for entry in house.lists]
    if not ids:
        return house.shopping_list
    hint = _fold(hint)
    if hint in {"shopping", "groceries", "buy", "shop"} and house.shopping_list in ids:
        return house.shopping_list
    for entity_id, name in house.lists:
        if hint and (hint in _fold(name) or _fold(name) in hint):
            return entity_id
    others = [i for i in ids if i != house.shopping_list]
    return others[0] if others else ids[0]
