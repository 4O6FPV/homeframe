"""The day: what is due, done, late or missed — and the points that follow.

Every operation starts by rolling the calendar forward, so the answer never
depends on a timer having fired: a server that was off over midnight (or
over a week's holiday) marks the days it missed when it next answers
anything. The minute tick only exists to tell Home Assistant promptly.

Missed is recorded, never punished. A recurring chore not done by midnight
is written into that day as missed and does not follow anyone into the next
day; a one-off stays on the list, late, until it is done or removed. No
points are taken away — a chart a child stops looking at helps nobody.

What the house adds (#145, chores/house.py):

- **A sensor makes a chore.** A chore with a `trigger` is not on the calendar:
  it opens when its entity changes into one of its states, for whoever's turn
  it is, and stays open (late, once past its due time) until somebody does
  it. One open at a time, so a dishwasher that reports `clean` twice makes
  one chore.
- **Whose turn.** A chore with a `rotation` goes round its people, moving on
  each time it is done, or (#136) each day or each week. A parent can give
  one turn to somebody else, and a person who is away can be passed over
  without losing their place. A parent can also mark days a person will be
  away (a trip): on those days every rotation passes them over, whatever Home
  Assistant says, and two people can swap a turn from a wall once a grown-up
  approves it, as a spend is approved. The history says when a turn was
  swapped or somebody was away.
- **Finishing unlocks.** When all of a person's chores and routines for the
  day are done, their `unlocks` turn something on in Home Assistant, through
  the service funnel (ha/service.py), and off again at a set time. Sends are
  repeated by the minute tick until Home Assistant has taken them.
- **Away means up for grabs.** A chore whose person is away and that needs
  doing soon is offered to everyone at home; whoever claims it gets the points.
- **For anyone (#157).** A chore with no owner (`assignee` "anyone") is on
  everybody's chart under "Up for grabs" all day; whoever says they did it
  gets the points, and it then shows as theirs. Not done by midnight it is
  missed by nobody: no streak is touched.
- **Pets.** A pet has feedings: a tap, or a feeding chore ticked, with who and
  when, so nobody feeds the dog twice. A pet is a People record (#157,
  `PeopleStore.pets()`); one written into the chores setup before that is
  moved there, under the id it had, the first time anything asks.
"""

from __future__ import annotations

import asyncio
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from homeframe.chores import house, publish
from homeframe.chores.household import Member, household
from homeframe.chores.model import (
    ANYONE,
    Chore,
    ChoreSetup,
    LedgerEntry,
    Pet,
    Routine,
    Wallet,
    WalletEntry,
    clock_time,
)
from homeframe.chores.store import DAYS_KEEP, ChoreStore
from homeframe.core.locale import currency as house_currency
from homeframe.core.logging import get_logger
from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
from homeframe.models.person import Person, PetInfo
from homeframe.mqtt.bridge import AGENT_VERSION

log = get_logger(__name__)

TICK_SECONDS = 60
#: A chore with no deadline is offered to the others from this hour.
OFFER_FROM_HOUR = 17
#: A chore with a deadline is offered this long before it.
OFFER_BEFORE = timedelta(hours=2)
#: A second feeding inside this long needs saying twice.
FED_RECENTLY = timedelta(hours=2)
#: Feedings kept per pet per day.
FED_KEEP = 12
#: Pets a house can keep (what the chores setup allowed before #157).
MAX_PETS = 20


class ChoreError(Exception):
    """A refusal a person can read: `code` for the client, `message` for the glass."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class Actor:
    """Who pressed it: `by` is "panel:<id>" or "user:<id>"; `adult` is the
    approving user's id when an adult did it themselves."""

    by: str
    adult: str | None = None


def _blank_day() -> dict[str, Any]:
    return {"done": {}, "steps": {}, "routines_done": {}, "missed": []}


def _parse(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp)


class ChoreService:
    def __init__(self, ctx, *, clock: Callable[[], datetime] | None = None) -> None:
        self._ctx = ctx
        self._store = ChoreStore(
            ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        )
        self._clock = clock or (lambda: datetime.now().astimezone())
        self._lock = threading.RLock()
        self._task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._sent: dict[str, tuple] = {}
        #: person -> the goal reward they have reached, as last published; None
        #: until the first publish, which only takes note (`_goals_reached`).
        self._reached: dict[str, str] | None = None
        # #145: what this service asked the state store to follow, the
        # listener's handle, and the unlock sends in flight.
        self._interest: set[str] = set()
        self._unlisten: Callable[[], None] | None = None
        self._sending: set[tuple[str, str, str]] = set()
        self._triggers: frozenset[str] = frozenset()
        # #136: who is away, worked out at most once for each operation.
        self._away: set[str] | None = None

    @property
    def store(self) -> ChoreStore:
        return self._store

    # --- the calendar ------------------------------------------------------

    def _roll(self, days: dict[str, Any], setup: ChoreSetup, today: date) -> bool:
        """Mark what was missed on every day since the last roll. Whether it changed."""
        counted = self._count_stored_streaks(setup, days)
        if days["rolled"] is None:
            days["rolled"] = today.isoformat()
            return True
        last = date.fromisoformat(days["rolled"])
        if last >= today:
            return counted
        day = max(last, today - timedelta(days=DAYS_KEEP))
        while day < today:
            record = days["days"].setdefault(day.isoformat(), _blank_day())
            for chore in setup.chores:
                if (
                    chore.active
                    and chore.trigger is None
                    and chore.schedule.kind != "once"
                    and chore.schedule.scheduled_on(day)
                    and chore.id not in record["done"]
                    and chore.id not in record["missed"]
                ):
                    record["missed"].append(chore.id)
                    record.setdefault("missed_by", {})[chore.id] = self._turn(chore, days, day)
            self._close_streaks(setup, days, day, award=True)
            self._close_turns(setup, days, day)
            self._close_wallets(setup, days, day)
            day += timedelta(days=1)
        keep_from = (today - timedelta(days=DAYS_KEEP)).isoformat()
        days["skips"] = {person: kept for person, stamps in days["skips"].items()
                         if (kept := [stamp for stamp in stamps if stamp >= keep_from])}
        days["away"] = {person: kept for person, stamps in days["away"].items()
                        if (kept := [stamp for stamp in stamps if stamp >= keep_from])}
        days["rolled"] = today.isoformat()
        log.info("chores_rolled_over", to=days["rolled"])
        return True

    def _load(self) -> tuple[ChoreSetup, dict[str, Any], datetime]:
        now = self._clock()
        self._away = None
        setup = self._store.setup()
        if setup.pets:
            self._adopt_pets(setup)
        days = self._store.days()
        if self._roll(days, setup, now.date()):
            self._store.save_days(days)
        return setup, days, now

    @staticmethod
    def _today(days: dict[str, Any], now: datetime) -> dict[str, Any]:
        return days["days"].setdefault(now.date().isoformat(), _blank_day())

    @staticmethod
    def _chores_today(setup: ChoreSetup, days: dict[str, Any], today: date) -> list[Chore]:
        out = []
        record = days["days"].get(today.isoformat()) or {}
        for chore in setup.chores:
            if not chore.active:
                continue
            if chore.trigger is not None:
                # A sensor's chore: while it is open, and the day it was done.
                if chore.id in days["open"] or chore.id in (record.get("done") or {}):
                    out.append(chore)
                continue
            first = chore.schedule.first_day()
            if first is not None:
                closed = days["closed"].get(chore.id)
                # A one-off: from its date until done; done today still shows, as done.
                if first <= today and (closed is None or closed == today.isoformat()):
                    out.append(chore)
            elif chore.schedule.scheduled_on(today):
                out.append(chore)
        return out

    @staticmethod
    def _routines_today(setup: ChoreSetup, today: date) -> list[Routine]:
        return [r for r in setup.routines if r.active and r.schedule.scheduled_on(today)]

    # --- whose it is (#145) ------------------------------------------------

    def _live_away(self) -> set[str]:
        """Who Home Assistant says is away right now."""
        if self._away is None:
            self._away = {m.id for m in household(self._ctx) if house.is_away(self._ctx, m)}
        return self._away

    @staticmethod
    def _marked_away(days: dict[str, Any], day: date) -> set[str]:
        """Who a parent marked away on `day` (#136)."""
        stamp = day.isoformat()
        return {person for person, stamps in days["away"].items() if stamp in stamps}

    def _away_ids(self, days: dict[str, Any]) -> set[str]:
        """Who is away today: Home Assistant says so, or a parent marked the day."""
        return self._live_away() | self._marked_away(days, self._clock().date())

    def _passed_over(self, chore: Chore, days: dict[str, Any], day: date) -> set[str]:
        """Whose turn on `day` goes to the next person: anybody a parent marked
        away that day, and, for a chore that passes over the away, whoever Home
        Assistant says is away (now: it knows nothing of another day, so a day
        ahead counts only the marked)."""
        away = self._marked_away(days, day)
        if chore.skip_away and day <= self._clock().date():
            away |= self._live_away()
        return away

    def _slot_from(self, chore: Chore, at: int, away: set[str]) -> int:
        """The first place from `at` on whose person is not in `away` (all of
        them away: nobody is passed over)."""
        size = len(chore.rotation)
        for step in range(size):
            if chore.rotation[(at + step) % size] not in away:
                return (at + step) % size
        return at % size

    def _step(self, chore: Chore, at: int, away: set[str]) -> tuple[int, int]:
        """One turn used: (the place whose turn it was, the count after it)."""
        size = len(chore.rotation)
        if chore.rotate == "weekly":
            return at % size, at + 1
        slot = self._slot_from(chore, at, away)
        return slot, at + ((slot - at) % size) + 1

    def _slot(self, chore: Chore, days: dict[str, Any], day: date | None = None) -> int:
        """The place in the rotation whose turn it is on `day` (today by
        default): where the chore has got to, moved past anybody away."""
        at = int(days["turns"].get(chore.id, 0))
        return self._slot_from(chore, at, self._passed_over(chore, days,
                                                            day or self._clock().date()))

    def _turn(self, chore: Chore, days: dict[str, Any], day: date | None = None) -> str:
        """Whose turn a chore is: round its rotation (or whoever a parent gave
        this turn to), or its one assignee."""
        if not chore.rotation:
            return chore.assignee
        slot = self._slot(chore, days, day)
        swapped = (days["swaps"].get(chore.id) or {}).get(str(slot))
        return swapped or chore.rotation[slot]

    def _turn_note(self, chore: Chore, days: dict[str, Any], owner: str) -> dict[str, str]:
        """Why `owner` has this turn when it is not the next in the order:
        it was swapped to them, or the person it would be is away. For
        the history; empty for the usual turn."""
        if len(chore.rotation) < 2:
            return {}
        size = len(chore.rotation)
        slot = self._slot(chore, days)
        usual = chore.rotation[slot]
        at = chore.rotation[int(days["turns"].get(chore.id, 0)) % size]
        if owner != usual and str(slot) in (days["swaps"].get(chore.id) or {}):
            return {"turn_of": usual, "turn_why": "swap"}
        if owner != at and at != usual:
            return {"turn_of": at, "turn_why": "away"}
        return {}

    def _advance(self, chore: Chore, days: dict[str, Any],
                 day: date | None = None) -> dict[str, Any]:
        """Move a rotation on one turn. Returns what an undo needs to put it back.

        The count goes up by one, and by one more for each person passed over
        because they were away: their place is kept, so after the stand-in it
        is the next person's turn, not the stand-in's again. A turn a parent
        gave away is used up by it.

        A chore that goes round by the week moves one place, whoever stood in
        on a day of it: the week is its holder's, and somebody covering the
        day they were away does not lose their own week by it.
        """
        was = int(days["turns"].get(chore.id, 0))
        slot, days["turns"][chore.id] = self._step(
            chore, was, self._passed_over(chore, days, day or self._clock().date()))
        undo: dict[str, Any] = {"turned": True, "turn_was": was}
        swaps = days["swaps"].get(chore.id) or {}
        if str(slot) in swaps:
            undo["swap_was"] = [str(slot), swaps.pop(str(slot))]
            if not swaps:
                days["swaps"].pop(chore.id, None)
        return undo

    def _close_turns(self, setup: ChoreSetup, days: dict[str, Any], day: date) -> None:
        """A day is over: a chore that goes round by the day moves on if it
        was on that day (done or not: a missed turn is not owed), and one that
        goes round by the week moves on as Sunday ends."""
        for chore in setup.chores:
            if not chore.active or len(chore.rotation) < 2:
                continue
            if self._moves_on(chore, day):
                self._advance(chore, days, day)

    @staticmethod
    def _moves_on(chore: Chore, day: date) -> bool:
        """Whether a chore that goes round by the day or the week moves on as `day` ends."""
        if chore.rotate == "daily":
            return chore.trigger is not None or chore.schedule.scheduled_on(day)
        return chore.rotate == "weekly" and day.weekday() == 6

    def _turn_row(self, chore: Chore, days: dict[str, Any],
                  names: dict[str, str]) -> dict[str, Any]:
        """Whose turn, as the chart and the admin say it: who has it, who is
        next, and whether this one was given to them or they are standing in."""
        size = len(chore.rotation)
        slot = self._slot(chore, days)
        person = self._turn(chore, days)
        usual = chore.rotation[slot]
        following = chore.rotation[(slot + 1) % size]
        following = (days["swaps"].get(chore.id) or {}).get(str((slot + 1) % size)) or following
        row: dict[str, Any] = {"person": person, "next": following,
                               "next_name": names.get(following, following)}
        if person != usual:
            row["swapped"] = True
        at = chore.rotation[int(days["turns"].get(chore.id, 0)) % size]
        if at != usual:
            # The person whose turn it would be is away, and keeps their place.
            row["away_name"] = names.get(at, at)
        return row

    def turns(self) -> dict[str, dict[str, Any]]:
        """Whose turn each chore that goes round is, for the admin."""
        with self._lock:
            setup, days, _now = self._load()
            names = {m.id: m.name for m in household(self._ctx)}
            return {c.id: self._turn_row(c, days, names)
                    for c in setup.chores if len(c.rotation) > 1}

    def set_turn(self, chore_id: str, person_id: str | None, *,
                 trade: bool = True) -> dict[str, Any]:
        """A parent gives this turn to somebody else in the rotation. With
        `trade` they swap: the person relieved takes the other's next turn,
        once. `person_id` None puts the usual order back."""
        with self._lock:
            setup, days, _now = self._load()
            chore = next((c for c in setup.chores if c.id == chore_id), None)
            if chore is None:
                raise ChoreError("no_chore", "No chore by that name", 404)
            if len(chore.rotation) < 2:
                raise ChoreError("no_rotation", "That chore does not take turns")
            if person_id is None:
                days["swaps"].pop(chore.id, None)
            else:
                if person_id not in chore.rotation:
                    raise ChoreError("not_in_rotation",
                                     "They are not one of the people it goes round")
                slot = self._slot(chore, days)
                usual = chore.rotation[slot]
                swaps: dict[str, str] = {}
                if person_id != usual:
                    swaps[str(slot)] = person_id
                    if trade:
                        swaps[str(chore.rotation.index(person_id))] = usual
                if swaps:
                    days["swaps"][chore.id] = swaps
                else:
                    days["swaps"].pop(chore.id, None)
            opened = days["open"].get(chore.id)
            if opened is not None:
                # A sensor's chore already on the chart moves with the turn.
                opened["person"] = self._turn(chore, days)
            self._store.save_days(days)
            names = {m.id: m.name for m in household(self._ctx)}
            row = self._turn_row(chore, days, names)
        self.refresh()
        return row

    # --- away days (#136) ----------------------------------------------------

    #: How far ahead a day can be marked away.
    AWAY_AHEAD = timedelta(days=366)

    def away_days(self) -> dict[str, list[str]]:
        """The days each person is marked away, from today on, for the admin."""
        with self._lock:
            _setup, days, now = self._load()
        today = now.date().isoformat()
        return {person: ahead for person, stamps in sorted(days["away"].items())
                if (ahead := sorted(stamp for stamp in stamps if stamp >= today))}

    def set_away(self, person_id: str, stamps: list[str]) -> list[str]:
        """A parent marks the days a person will be away (a trip, a weekend at
        the other parent's): from today on, these and no others. On those days
        every chore that goes round passes them over to the next person, an
        away person's pressing chores are offered to the others as Home
        Assistant's away does, and their streak neither breaks nor grows.
        Days already over are kept as they were: they are counted."""
        with self._lock:
            setup, days, now = self._load()
            if not any(m.id == person_id for m in household(self._ctx)):
                raise ChoreError("no_person", "Nobody here by that name", 404)
            today = now.date()
            wanted: set[str] = set()
            for stamp in stamps:
                try:
                    day = date.fromisoformat(stamp)
                except ValueError as exc:
                    raise ChoreError("bad_day", "A day is written YYYY-MM-DD", 422) from exc
                if day < today:
                    raise ChoreError("past_day", "Days already over cannot be marked away", 422)
                if day > today + self.AWAY_AHEAD:
                    raise ChoreError("far_day", "Mark away days up to a year ahead", 422)
                wanted.add(day.isoformat())
            past = [stamp for stamp in days["away"].get(person_id) or []
                    if stamp < today.isoformat()]
            kept = sorted(set(past) | wanted)
            if kept:
                days["away"][person_id] = kept
            else:
                days["away"].pop(person_id, None)
            self._away = None
            for chore in setup.chores:
                opened = days["open"].get(chore.id)
                if opened is not None and len(chore.rotation) > 1:
                    # A sensor's chore already on the chart moves with the turn.
                    opened["person"] = self._turn(chore, days)
            self._store.save_days(days)
            view = self._view(setup, days, now)
        self.publish(view)
        return sorted(wanted)

    def _turn_ahead(self, chore: Chore, days: dict[str, Any], today: date, day: date) -> str:
        """Whose turn a chore that goes round by the day or the week will be
        on a later day, as things stand: the days are walked as the rollover
        will walk them, passing over whoever is marked away on each, and a
        swapped turn is used up when its place comes round."""
        at = int(days["turns"].get(chore.id, 0))
        swaps = dict(days["swaps"].get(chore.id) or {})
        walk = today
        while walk < day:
            if self._moves_on(chore, walk):
                slot, at = self._step(chore, at, self._passed_over(chore, days, walk))
                swaps.pop(str(slot), None)
            walk += timedelta(days=1)
        slot = self._slot_from(chore, at, self._passed_over(chore, days, day))
        return swaps.get(str(slot)) or chore.rotation[slot]

    def _whose(self, chore: Chore, days: dict[str, Any], record: dict[str, Any]) -> str:
        """Who a chore is under today: who did it, who it was opened for, or
        whose turn it is."""
        held = record["done"].get(chore.id)
        if held is not None:
            return held.get("person") or chore.assignee
        opened = days["open"].get(chore.id) if chore.trigger is not None else None
        if opened is not None:
            return opened.get("person") or chore.assignee
        return self._turn(chore, days)

    def _offered(self, chore: Chore, state: str, now: datetime) -> bool:
        """Whether an away person's chore needs doing soon enough to offer round."""
        if state == "done" or state == "later":
            return False
        if state == "late" or chore.trigger is not None:
            return True
        end = clock_time(chore.window.end)
        if end is not None:
            return now >= datetime.combine(now.date(), end, now.tzinfo) - OFFER_BEFORE
        return now.hour >= OFFER_FROM_HOUR

    # --- the ledger --------------------------------------------------------

    def balances(self) -> dict[str, int]:
        entries, carried = self._store.ledger()
        totals = dict(carried)
        for entry in entries:
            totals[entry.person] = totals.get(entry.person, 0) + entry.points
        return totals

    def _append(self, entry: LedgerEntry) -> None:
        entries, carried = self._store.ledger()
        entries.append(entry)
        self._store.save_ledger(entries, carried)

    def _entry(self, now: datetime, **fields) -> LedgerEntry:
        return LedgerEntry(id=secrets.token_hex(6), at=now.isoformat(timespec="seconds"),
                           day=now.date().isoformat(), **fields)

    def ledger(self, person: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        entries, _carried = self._store.ledger()
        picked = [e for e in entries if person is None or e.person == person]
        return [e.model_dump(mode="json") for e in reversed(picked[-limit:])]

    # --- who did what when (#136) --------------------------------------------

    @staticmethod
    def _history_line(chore_id: str, name: str, day: str, mark: dict[str, Any]) -> dict[str, Any]:
        line = {"id": secrets.token_hex(6), "chore": chore_id, "name": name, "day": day,
                "at": mark.get("at") or "", "person": mark.get("person") or "",
                "by": mark.get("by") or ""}
        if mark.get("from"):
            # A stand-in: whose turn or chore it was.
            line["for"] = mark["from"]
        elif mark.get("turn_of"):
            # Their turn by a swap, or because whoever it would be was away.
            line["for"] = mark["turn_of"]
            line["why"] = mark.get("turn_why") or "away"
        return line

    def _history(self) -> list[dict[str, Any]]:
        """The lines, oldest first. The first time, filled from the days still
        held, so a house that had chores before this has a fortnight already."""
        entries = self._store.history()
        if entries is not None:
            return entries
        setup, days = self._store.setup(), self._store.days()
        names = {c.id: c.name for c in setup.chores}
        entries = [
            self._history_line(chore_id, names.get(chore_id, chore_id), day, mark)
            for day in sorted(days["days"])
            for chore_id, mark in (days["days"][day].get("done") or {}).items()
            if isinstance(mark, dict) and mark.get("person")
        ]
        entries.sort(key=lambda line: line["at"])
        self._store.save_history(entries)
        return entries

    def _note_history(self, chore: Chore, mark: dict[str, Any], now: datetime) -> str:
        entries = self._history()
        line = self._history_line(chore.id, chore.name, now.date().isoformat(), mark)
        entries.append(line)
        self._store.save_history(entries)
        return line["id"]

    def _forget_history(self, line_id: str | None) -> None:
        if not line_id:
            return
        entries = self._history()
        kept = [line for line in entries if line.get("id") != line_id]
        if len(kept) != len(entries):
            self._store.save_history(kept)

    def history(self, *, chore: str | None = None, person: str | None = None,
                limit: int = 100) -> list[dict[str, Any]]:
        """Who did what when, newest first: for one chore, one person, or all.
        A person's lines are the ones they did, stand-ins included."""
        with self._lock:
            entries = self._history()
        names = {m.id: m.name for m in household(self._ctx)}
        out = []
        for line in reversed(entries):
            if chore is not None and line.get("chore") != chore:
                continue
            if person is not None and line.get("person") != person:
                continue
            row = dict(line)
            row["person_name"] = names.get(row["person"], "")
            if row.get("for"):
                row["for_name"] = names.get(row["for"], "")
            out.append(row)
            if len(out) >= limit:
                break
        return out

    # --- what the walls draw ---------------------------------------------------

    def _chore_state(
        self, chore: Chore, days: dict[str, Any], record: dict[str, Any], now: datetime
    ) -> str:
        if chore.id in record["done"]:
            return "done"
        if chore.trigger is not None:
            due = self._due(chore, days)
            return "late" if due is not None and now > due else "open"
        first = chore.schedule.first_day()
        if first is not None and first < now.date():
            return "late"
        end, start = clock_time(chore.window.end), clock_time(chore.window.start)
        if end is not None and now.time() > end:
            return "late"
        if start is not None and now.time() < start:
            return "later"
        return "open"

    @staticmethod
    def _due(chore: Chore, days: dict[str, Any]) -> datetime | None:
        opened = days["open"].get(chore.id)
        try:
            return _parse(opened["due"]) if opened else None
        except (KeyError, TypeError, ValueError):
            return None

    def _chore_row(
        self, chore: Chore, setup: ChoreSetup, days: dict[str, Any], record: dict[str, Any],
        now: datetime, names: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        row: dict[str, Any] = {
            "id": chore.id, "name": chore.name, "points": chore.points,
            "window": chore.window.model_dump(),
            "state": self._chore_state(chore, days, record, now),
            "once": chore.schedule.kind == "once" and chore.trigger is None,
        }
        if chore.trigger is not None:
            # Due by the clock on its row, as a scheduled chore's window is.
            due = self._due(chore, days)
            today = due is not None and due.date() == now.date()
            row["window"] = {"start": None, "end": due.strftime("%H:%M") if today else None}
            row["sensor"] = True
            row["due_at"] = due.isoformat(timespec="seconds") if due is not None else None
        if chore.rotation:
            row["rotation"] = True
        if len(chore.rotation) > 1:
            turn = self._turn_row(chore, days, names or {})
            if chore.id in record["done"]:
                # Done: the turn has moved on, or will; who is next is said tomorrow.
                turn = {}
            else:
                # Who this turn can be swapped with: a wall asks a grown-up (#136).
                row["swap_with"] = [{"id": p, "name": (names or {}).get(p, p)}
                                    for p in chore.rotation if p != turn["person"]]
            row["turn"] = {k: v for k, v in turn.items() if k not in ("person", "next")}
        if chore.pet:
            pet = next((p for p in self._pets() if p.id == chore.pet), None)
            if pet is not None:
                row["pet"] = pet.name
        held = record["done"].get(chore.id)
        if held is not None and held.get("from"):
            row["for"] = held["from"]
        return row

    def _view(self, setup: ChoreSetup, days: dict[str, Any], now: datetime) -> dict[str, Any]:
        today = now.date()
        record = self._today(days, now)
        balances = self.balances()
        chores = self._chores_today(setup, days, today)
        routines = self._routines_today(setup, today)
        yesterday = days["days"].get((today - timedelta(days=1)).isoformat(), _blank_day())
        whose = {c.id: self._whose(c, days, record) for c in chores}
        members = self._members(setup, balances, set(whose.values()))
        names = {m.id: m.name for m in household(self._ctx)}
        away = ({m.id for m in members if house.is_away(self._ctx, m)}
                | self._marked_away(days, today))
        missed_by = yesterday.get("missed_by") or {}
        people = []
        for member in members:
            listed = [self._chore_row(c, setup, days, record, now, names)
                      for c in chores if whose[c.id] == member.id]
            for row in listed:
                if row.get("for"):
                    row["for_name"] = names.get(row["for"], row["for"])
            ticked = record["steps"]
            routine_rows = [
                {
                    "id": r.id,
                    "name": r.name,
                    "points": r.points,
                    "window": r.window.model_dump(),
                    "steps": [
                        {"text": text, "done": i in ticked.get(r.id, []),
                         **({"picture": r.picture(i)} if r.picture(i) else {})}
                        for i, text in enumerate(r.steps)
                    ],
                    **({"one_at_a_time": True} if r.one_at_a_time else {}),
                    **({"kind": r.kind} if r.kind != "routine" else {}),
                    **({"check": True, "waiting": r.id not in record["routines_done"]
                        and len(ticked.get(r.id, [])) == len(r.steps)} if r.check else {}),
                    "done": r.id in record["routines_done"],
                }
                for r in routines
                if r.person == member.id
            ]
            people.append(
                {
                    **member.public(),
                    "sensor": publish.PersonChoreTopics(member.slug, "hadash").points_entity,
                    "points": balances.get(member.id, 0),
                    "chores": listed,
                    "routines": routine_rows,
                    "due": sum(1 for c in listed if c.get("state") != "done"),
                    "missed_yesterday": sum(
                        1
                        for cid in yesterday["missed"]
                        if (missed_by.get(cid) or next(
                            (c.assignee for c in setup.chores if c.id == cid), None
                        )) == member.id
                    ),
                    "away": member.id in away,
                    "grabs": [],
                    "unlocks": self._unlock_rows(setup, record, member.id),
                }
            )
            rate = next((w.point_value for w in setup.wallets
                         if w.person == member.id and w.active), 0)
            if rate:
                # What a point is worth, so a wall can offer to trade (#136).
                # A rate, never a balance: what a wallet holds is asked for apart.
                people[-1]["point_value"] = rate
            goal = self._goal_row(setup, member.id, balances.get(member.id, 0))
            if goal is not None:
                people[-1]["goal"] = goal
            streak = self._streak_row(setup, days, now, member.id) if setup.streaks else None
            # One day is not a streak yet: it shows from the second.
            if streak is not None and streak["days"] >= 2:
                people[-1]["streak"] = {k: v for k, v in streak.items() if k != "restorable"}
        if setup.offer_away:
            self._offer(people, away, now, {c.id: c for c in chores})
        self._offer_open(people, [c for c in chores if c.open], setup, days, record, now)
        view = {
            "date": today.isoformat(),
            "people": people,
            "rewards": [r.model_dump(mode="json") for r in setup.rewards if r.active],
            "pets": self._pet_rows(setup, record, names),
        }
        if any(wallet.active for wallet in setup.wallets):
            # Only that there are wallets: what is in them is asked for apart
            # (`wallets`), by a screen that may see it.
            view["wallets"] = True
            view["currency"] = self.currency(setup)
        if setup.pick_goals or any("goal" in person for person in people):
            # The chart offers "Choose a goal" only in a house that uses goals.
            view["pick_goals"] = True
        return view

    # --- allowance wallets (#136) --------------------------------------------
    #
    # Record keeping, and only that: what a child is owed, why, and when it
    # was handed over. Nothing here moves money or talks to anything that does.

    def currency(self, setup: ChoreSetup | None = None) -> str:
        setup = setup or self._store.setup()
        appearance = getattr(self._ctx, "appearance", None)
        return house_currency(appearance.get() if appearance is not None else None,
                              setup.currency)

    @staticmethod
    def _owed(book: dict[str, Any]) -> dict[str, int]:
        totals = dict(book["carried"])
        for entry in book["entries"]:
            totals[entry.person] = totals.get(entry.person, 0) + entry.amount
        return totals

    def wallets(self, *, only: str | None = None) -> dict[str, Any]:
        """Each active wallet's balance, by person: `{currency, wallets: {id:
        {balance, point_value}}}`. `only` keeps one person's (a child's own
        phone). Who may ask at all is the caller's to decide (api/chores.py)."""
        with self._lock:
            setup = self._store.setup()
            owed = self._owed(self._store.wallets())
            return {
                "currency": self.currency(setup),
                "wallets": {
                    w.person: {"balance": owed.get(w.person, 0), "point_value": w.point_value}
                    for w in setup.wallets
                    if w.active and (only is None or w.person == only)
                },
            }

    def wallet_ledger(self, person: str | None = None, limit: int = 200) -> dict[str, Any]:
        """The wallets' ledger, newest first, and what everybody is owed: the admin's."""
        with self._lock:
            setup = self._store.setup()
            book = self._store.wallets()
            picked = [e for e in book["entries"] if person is None or e.person == person]
            appearance = getattr(self._ctx, "appearance", None)
            return {
                "currency": self.currency(setup),
                # What "follow the house's language" would give: the admin's picker says it.
                "house_currency": house_currency(
                    appearance.get() if appearance is not None else None),
                "owed": self._owed(book),
                "entries": [e.model_dump(mode="json") for e in reversed(picked[-limit:])],
            }

    def _wallet_entry(self, now: datetime, **fields) -> WalletEntry:
        return WalletEntry(id=secrets.token_hex(6), at=now.isoformat(timespec="seconds"),
                           day=now.date().isoformat(), **fields)

    def _wallet_append(self, entry: WalletEntry) -> None:
        book = self._store.wallets()
        book["entries"].append(entry)
        self._store.save_wallets(book)

    def _known(self, person_id: str) -> None:
        if not any(m.id == person_id for m in household(self._ctx)):
            raise ChoreError("no_person", "Nobody here by that name", 404)

    def wallet_payout(self, person_id: str, note: str, approver: str) -> WalletEntry:
        """The parent handed the money over: what was owed is owed no more,
        with a line that says so. Homeframe pays nobody; this writes it down."""
        with self._lock:
            self._known(person_id)
            owed = self._owed(self._store.wallets()).get(person_id, 0)
            if owed <= 0:
                raise ChoreError("nothing_owed", "Nothing is owed to pay out")
            entry = self._wallet_entry(self._clock(), person=person_id, amount=-owed,
                                       kind="payout", note=note or "Paid out",
                                       by=f"user:{approver}")
            self._wallet_append(entry)
        return entry

    def wallet_adjust(self, person_id: str, amount: int, note: str,
                      approver: str) -> WalletEntry:
        """A parent's correction, up or down, with the note that explains it."""
        with self._lock:
            self._known(person_id)
            entry = self._wallet_entry(self._clock(), person=person_id, amount=amount,
                                       kind="adjust", note=note, by=f"user:{approver}")
            self._wallet_append(entry)
        return entry

    def wallet_convert(self, person_id: str, points: int, approver: str, *,
                       by: str | None = None) -> WalletEntry:
        """Trade points for money at the wallet's rate: the points leave the
        points ledger and their worth is owed in the wallet. Never past zero.
        `by` is the screen it was done on ("panel:<id>" for a wall), when that
        is not the approver's own."""
        with self._lock:
            setup = self._store.setup()
            now = self._clock()
            wallet = next((w for w in setup.wallets if w.person == person_id and w.active), None)
            if wallet is None:
                raise ChoreError("no_wallet", "They have no wallet", 404)
            if not wallet.point_value:
                raise ChoreError("no_rate", "Their points are not worth money: set a rate first")
            have = self.balances().get(person_id, 0)
            if have < points:
                raise ChoreError("not_enough", f"They have {have} points")
            done_by = by or f"user:{approver}"
            self._append(self._entry(now, person=person_id, points=-points, kind="convert",
                                     label="Traded for money", by=done_by,
                                     approved_by=approver))
            entry = self._wallet_entry(now, person=person_id, amount=points * wallet.point_value,
                                       kind="earned", note="Points traded", points=points,
                                       by=done_by)
            self._wallet_append(entry)
        self.refresh()
        return entry

    def _close_wallets(self, setup: ChoreSetup, days: dict[str, Any], day: date) -> None:
        """A day is over: count it toward each wallet's next allowance, and
        land the allowance of a wallet whose pay day the next day is.

        With a share to reach, it lands only if that share of what was due
        since the last one was done (nothing due: it lands). One that was not
        earned is written down too, as an amount of nothing with the count,
        for the parents: the child's chart says nothing of it. Each pay day is
        settled once, however often the server restarts.
        """
        paying = [w for w in setup.wallets if w.active and w.allowance]
        if not paying:
            return
        book = self._store.wallets()
        pay_day = day + timedelta(days=1)
        stamp = pay_day.isoformat()
        for wallet in paying:
            tally = book["tally"].setdefault(wallet.person, {"due": 0, "done": 0})
            due, done = self._score(setup, days, day, wallet.person, closed=True)
            tally["due"] += due
            tally["done"] += done
            if not wallet.lands_on(pay_day) or book["paid"].get(wallet.person, "") >= stamp:
                continue
            earned = (not wallet.needs_share or not tally["due"]
                      or tally["done"] * 100 >= wallet.needs_share * tally["due"])
            words = "Weekly allowance" if wallet.every == "weekly" else "Monthly allowance"
            if not earned:
                words = (f"Allowance not added: {tally['done']} of {tally['due']} done, "
                         f"{wallet.needs_share}% needed")
            at = datetime.combine(pay_day, datetime.min.time(), self._clock().tzinfo)
            book["entries"].append(self._wallet_entry(
                at, person=wallet.person, amount=wallet.allowance if earned else 0,
                kind="allowance", note=words, by="server"))
            book["paid"][wallet.person] = stamp
            book["tally"][wallet.person] = {"due": 0, "done": 0}
        self._store.save_wallets(book)

    def save_wallet(self, wallet: Wallet | None, person_id: str) -> ChoreSetup:
        """Make or change a person's wallet; None takes it away (what is owed
        stays in the ledger, and can still be paid out)."""
        with self._lock:
            setup = self._store.setup()
            setup.wallets = [w for w in setup.wallets if w.person != person_id]
            if wallet is not None:
                setup.wallets.append(wallet)
                book = self._store.wallets()
                if person_id not in book["paid"]:
                    # A new wallet starts counting today: no allowance for a
                    # pay day that came before it.
                    book["paid"][person_id] = self._clock().date().isoformat()
                    self._store.save_wallets(book)
            self._store.save_setup(setup)
        self.refresh()
        return setup

    # --- streaks (#136) -----------------------------------------------------

    def _score(self, setup: ChoreSetup, days: dict[str, Any], day: date, person_id: str, *,
               closed: bool) -> tuple[int, int]:
        """(due, done) for one person on one day: what a streak counts.

        A closed day reads what the rollover wrote: the chores they ticked and
        the chores they missed. Today reads the chart as it stands. A one-off
        or a sensor's chore that is still open is neither: those are late,
        never missed. A chore somebody else claimed counts for whoever did it.
        """
        record = days["days"].get(day.isoformat()) or {}
        by_id = {c.id: c for c in setup.chores}
        due = done = 0
        for chore_id, mark in (record.get("done") or {}).items():
            chore = by_id.get(chore_id)
            if (mark.get("person") or (chore.assignee if chore else None)) == person_id:
                due, done = due + 1, done + 1
        if closed:
            missed_by = record.get("missed_by") or {}
            for chore_id in record.get("missed") or []:
                chore = by_id.get(chore_id)
                if (missed_by.get(chore_id) or (chore.assignee if chore else None)) == person_id:
                    due += 1
        else:
            full = {**_blank_day(), **record}
            for chore in self._chores_today(setup, days, day):
                if (chore.id not in full["done"] and chore.trigger is None
                        and chore.schedule.kind != "once"
                        and self._whose(chore, days, full) == person_id):
                    due += 1
        ticked = record.get("routines_done") or {}
        for routine in self._routines_today(setup, day):
            if routine.person == person_id:
                due += 1
                done += 1 if routine.id in ticked else 0
        return due, done

    def _count_stored_streaks(self, setup: ChoreSetup, days: dict[str, Any]) -> bool:
        """A record written before streaks: count the closed days it still
        holds, once, so a family's streak starts from what they already did.
        No bonus is paid for those days. Whether it changed anything."""
        if days["streaks"] is not None:
            return False
        days["streaks"] = {}
        for stamp in sorted(days["days"]):
            if days["rolled"] is not None and stamp < days["rolled"]:
                self._close_streaks(setup, days, date.fromisoformat(stamp), award=False)
        return True

    def _close_streaks(self, setup: ChoreSetup, days: dict[str, Any], day: date, *,
                       award: bool) -> None:
        """A day is over: move each person's streak on, or quietly back to nothing.

        Everything due was done: one more day. Nothing was due: neither
        (a weekend with no chores does not break it). Something was left and a
        parent gave the day off: neither. Otherwise it starts again, with no
        entry in the ledger, no event and nothing said.
        """
        record = days["days"].get(day.isoformat()) or {}
        missed = record.get("missed") or []
        people = ({mark.get("person") for mark in (record.get("done") or {}).values()}
                  | set((record.get("missed_by") or {}).values())
                  | {c.assignee for c in setup.chores if c.id in missed}
                  | {r.person for r in self._routines_today(setup, day)})
        for person_id in sorted(p for p in people if p and p != ANYONE):
            due, done = self._score(setup, days, day, person_id, closed=True)
            if not due:
                continue
            state = days["streaks"].setdefault(person_id, {"count": 0, "best": 0})
            if done >= due:
                state["count"] = int(state.get("count", 0)) + 1
                state["best"] = max(int(state.get("best", 0)), state["count"])
                state.pop("was", None)
                if award:
                    self._streak_bonus(setup, state, person_id)
            elif self._day_off(days, person_id, day):
                continue
            elif state.get("count"):
                # What it was is kept, so a day off granted the morning after
                # (they were ill, nobody said) puts it back.
                state["was"] = {"count": state["count"], "paid": state.get("paid") or [],
                                "day": day.isoformat()}
                state["count"] = 0
                state.pop("paid", None)

    @staticmethod
    def _day_off(days: dict[str, Any], person_id: str, day: date) -> bool:
        """A day that neither breaks a streak nor adds to it: a day off a
        parent granted, or a day they marked the person away."""
        stamp = day.isoformat()
        return (stamp in (days["skips"].get(person_id) or [])
                or stamp in (days["away"].get(person_id) or []))

    def _streak_bonus(self, setup: ChoreSetup, state: dict[str, Any], person_id: str) -> None:
        """Bonus points at a parent's milestone, once each time a streak gets there."""
        for bonus in setup.streak_bonuses:
            if bonus.days == state["count"] and bonus.days not in (state.get("paid") or []):
                state.setdefault("paid", []).append(bonus.days)
                self._append(self._entry(self._clock(), person=person_id, points=bonus.points,
                                         kind="streak", label=f"{bonus.days} days in a row",
                                         by="server"))

    def _streak_row(self, setup: ChoreSetup, days: dict[str, Any], now: datetime,
                    person_id: str) -> dict[str, Any]:
        """A person's streak as it stands: the closed days, and today once
        everything of theirs is done (taking a tick back takes today back)."""
        state = (days["streaks"] or {}).get(person_id) or {}
        today = now.date()
        due, done = self._score(setup, days, today, person_id, closed=False)
        count = int(state.get("count", 0)) + (1 if due and done >= due else 0)
        row: dict[str, Any] = {"days": count, "best": max(int(state.get("best", 0)), count)}
        if self._day_off(days, person_id, today):
            row["day_off"] = True
        ahead = next((b for b in setup.streak_bonuses if b.days > count), None)
        if ahead is not None:
            row["next"] = {"days": ahead.days, "points": ahead.points}
        was = state.get("was") or {}
        if not state.get("count") and was.get("day") == (today - timedelta(days=1)).isoformat():
            # It broke yesterday: a day off for yesterday would put this back.
            row["restorable"] = int(was.get("count", 0))
        return row

    def streaks(self) -> dict[str, dict[str, Any]]:
        """Every person's streak, for the admin: shorter than two days included."""
        with self._lock:
            setup, days, now = self._load()
            ids = {m.id for m in household(self._ctx)} | set(days["streaks"] or {})
            return {pid: self._streak_row(setup, days, now, pid) for pid in sorted(ids)}

    def grant_skip(self, person_id: str, when: str, on: bool = True) -> dict[str, Any]:
        """A parent gives a day off (illness, travel): that day neither breaks
        the streak nor adds to it. Yesterday's, granted today, puts back a
        streak that broke yesterday. `on` False takes today's or tomorrow's back."""
        with self._lock:
            setup, days, now = self._load()
            if not any(m.id == person_id for m in household(self._ctx)):
                raise ChoreError("no_person", "Nobody here by that name", 404)
            offset = {"yesterday": -1, "today": 0, "tomorrow": 1}[when]
            stamp = (now.date() + timedelta(days=offset)).isoformat()
            stamps = days["skips"].setdefault(person_id, [])
            if on and stamp not in stamps:
                stamps.append(stamp)
                state = days["streaks"].get(person_id) or {}
                was = state.get("was") or {}
                if offset < 0 and was.get("day") == stamp and not state.get("count"):
                    state["count"] = int(was.get("count", 0))
                    if was.get("paid"):
                        state["paid"] = list(was["paid"])
                    state.pop("was", None)
            elif not on and stamp in stamps:
                if offset < 0:
                    raise ChoreError("too_late", "Yesterday is already counted")
                stamps.remove(stamp)
            if not stamps:
                del days["skips"][person_id]
            self._store.save_days(days)
            view = self._view(setup, days, now)
        self.publish(view)
        return self.streaks()[person_id]

    def set_streak(self, person_id: str, count: int) -> dict[str, Any]:
        """A parent sets the count (a family moving over from a paper chart).
        Milestones at or under it count as paid, so none pays out late."""
        with self._lock:
            setup, days, now = self._load()
            if not any(m.id == person_id for m in household(self._ctx)):
                raise ChoreError("no_person", "Nobody here by that name", 404)
            state = days["streaks"].setdefault(person_id, {"count": 0, "best": 0})
            state["count"] = count
            state["best"] = max(int(state.get("best", 0)), count)
            state["paid"] = [b.days for b in setup.streak_bonuses if b.days <= count]
            state.pop("was", None)
            self._store.save_days(days)
            view = self._view(setup, days, now)
        self.publish(view)
        return self.streaks()[person_id]

    # --- goals (#136) -------------------------------------------------------

    @staticmethod
    def _goal_row(setup: ChoreSetup, person_id: str, points: int) -> dict[str, Any] | None:
        """What a person is saving for and how far along they are; None with
        no goal, or one whose reward is paused, gone or no longer theirs."""
        reward_id = setup.goals.get(person_id)
        reward = next((r for r in setup.rewards if r.id == reward_id and r.active), None)
        if reward is None or (reward.people and person_id not in reward.people):
            return None
        have = max(0, min(points, reward.cost))
        return {"reward": reward.id, "name": reward.name, "cost": reward.cost, "have": have,
                "to_go": reward.cost - have, "reached": have >= reward.cost}

    def set_goal(self, person_id: str, reward_id: str | None) -> dict[str, Any]:
        """Pick the reward a person is saving for, change it, or (None) drop it.
        Picking spends nothing: a reached goal waits for the usual redeem."""
        with self._lock:
            setup, days, now = self._load()
            if not any(m.id == person_id for m in household(self._ctx)):
                raise ChoreError("no_person", "Nobody here by that name", 404)
            if reward_id is None:
                setup.goals.pop(person_id, None)
            else:
                reward = next((r for r in setup.rewards if r.id == reward_id and r.active), None)
                if reward is None:
                    raise ChoreError("no_reward", "That reward is not offered any more", 404)
                if reward.people and person_id not in reward.people:
                    raise ChoreError("not_theirs", "That reward is not one of theirs")
                setup.goals[person_id] = reward.id
            self._store.save_setup(setup)
            view = self._view(setup, days, now)
        self.publish(view)
        return view

    def _offer(self, people: list[dict[str, Any]], away: set[str], now: datetime,
               chores: dict[str, Chore]) -> None:
        """Away means up for grabs: an away person's pressing chores, on the
        chart of everyone at home."""
        at_home = [p for p in people if p["id"] not in away]
        for person in people:
            if person["id"] not in away:
                continue
            for row in person["chores"]:
                if not self._offered(chores[row["id"]], row["state"], now):
                    continue
                row["offered"] = True
                for other in at_home:
                    other["grabs"].append({
                        "id": row["id"], "name": row["name"], "points": row["points"],
                        "state": row["state"], "window": row["window"],
                        "from": person["id"], "from_name": person["name"],
                    })

    def _offer_open(self, people: list[dict[str, Any]], chores: list[Chore], setup: ChoreSetup,
                    days: dict[str, Any], record: dict[str, Any], now: datetime) -> None:
        """A chore for anyone (#157): on everybody's chart until somebody does
        it. Done, it is a row of whoever did it, like any chore of theirs."""
        for chore in chores:
            if chore.id in record["done"]:
                continue
            row = self._chore_row(chore, setup, days, record, now)
            for person in people:
                person["grabs"].append({
                    "id": row["id"], "name": row["name"], "points": row["points"],
                    "state": row["state"], "window": row["window"],
                    "from": None, "from_name": None, "open": True,
                })

    def _unlock_rows(self, setup: ChoreSetup, record: dict[str, Any],
                     person_id: str) -> list[dict[str, Any]]:
        rows = []
        held = record.get("unlocked") or {}
        for unlock in setup.unlocks:
            if not unlock.active or unlock.person != person_id:
                continue
            mark = held.get(unlock.id)
            if mark is None or mark.get("revoked"):
                state = "locked"
            elif mark.get("off") or mark.get("late"):
                state = "ended"
            else:
                state = "unlocked"
            rows.append({"id": unlock.id, "name": house.entity_name(self._ctx, unlock.entity_id),
                         "state": state, "off_at": unlock.off_at})
        return rows

    def _pet_rows(self, setup: ChoreSetup, record: dict[str, Any],
                  names: dict[str, str]) -> list[dict[str, Any]]:
        fed = record.get("fed") or {}
        rows = []
        for person in self._pet_records():
            pet = person.pet
            row: dict[str, Any] = {
                "id": person.id, "name": person.display_name or person.id,
                "species": pet.species,
                "fed": [{"at": f["at"], "by": f.get("by"),
                         "by_name": names.get(f.get("by") or "", None)}
                        for f in fed.get(person.id) or []],
            }
            # Only when the house set them: a pet with neither reads as it always did.
            if pet.meals:
                row["meals"] = list(pet.meals)
            if person.photo is not None:
                row["photo_url"] = f"/api/people/{person.id}/photo?v={person.photo.revision}"
                row["crop"] = person.crop.model_dump()
            rows.append(row)
        return rows

    # --- pets are People records (#157) ---------------------------------------

    def _adopt_pets(self, setup: ChoreSetup | None = None) -> None:
        """Pets written into the chores setup before they were People records
        become People records, once, under the ids they had: the chores that
        name them and the day's feedings still find them. Nothing a screen
        shows changes. A record already there under that id is left alone."""
        setup = setup or self._store.setup()
        if not setup.pets:
            return
        people = self._ctx.people
        for pet in setup.pets:
            if people.get(pet.id) is None:
                people.save(Person(id=pet.id, entity_id="", display_name=pet.name,
                                   pet=PetInfo(species=pet.species, meals=pet.meals)))
        log.info("chores_pets_moved_to_people", pets=[pet.id for pet in setup.pets])
        setup.pets = []
        self._store.save_setup(setup)

    def _pet_records(self) -> list[Person]:
        with self._lock:
            self._adopt_pets()
            return self._ctx.people.pets()

    def _pets(self) -> list[Pet]:
        return [Pet(id=p.id, name=p.display_name or p.id, species=p.pet.species,
                    meals=p.pet.meals) for p in self._pet_records()]

    def pets(self) -> list[dict[str, Any]]:
        """The pets, for the admin: `{id, name, species, meals, photo_url}`."""
        return [{
            **Pet(id=p.id, name=p.display_name or p.id, species=p.pet.species,
                  meals=p.pet.meals).model_dump(mode="json"),
            "photo_url": (f"/api/people/{p.id}/photo?v={p.photo.revision}"
                          if p.photo is not None else None),
        } for p in self._pet_records()]

    def save_pet(self, pet: Pet, *, meals: bool = True) -> dict[str, Any]:
        """Add a pet or change one. `meals` False keeps the meal times it has
        (a form that does not show them must not clear them)."""
        with self._lock:
            self._adopt_pets()
            people = self._ctx.people
            person = people.get(pet.id)
            if person is not None and person.pet is None:
                raise ChoreError("taken", "Somebody already has that id")
            if person is None:
                if len(people.pets()) >= MAX_PETS:
                    raise ChoreError("too_many", f"At most {MAX_PETS} pets")
                person = Person(id=pet.id, entity_id="", pet=PetInfo())
            person.display_name = pet.name
            person.pet = PetInfo(species=pet.species,
                                 meals=pet.meals if meals else person.pet.meals)
            people.save(person)
        self.refresh()
        return next(row for row in self.pets() if row["id"] == pet.id)

    def remove_pet(self, pet_id: str) -> bool:
        """Forget a pet: its record and photo. A chore that was for it is an
        ordinary chore again. False when there is no such pet."""
        with self._lock:
            self._adopt_pets()
            person = self._ctx.people.get(pet_id)
            if person is None or person.pet is None:
                return False
            setup = self._store.setup()
            if any(chore.pet == pet_id for chore in setup.chores):
                for chore in setup.chores:
                    if chore.pet == pet_id:
                        chore.pet, chore.feeds = None, False
                self._store.save_setup(setup)
            self._ctx.people.delete(pet_id)
        self.refresh()
        return True

    def _members(self, setup: ChoreSetup, balances: dict[str, int],
                 today: set[str] | None = None) -> list[Member]:
        """The people the chart is about: anyone with something to do, a balance, or a kid."""
        involved = ({c.assignee for c in setup.chores if c.active and not c.rotation}
                    | {p for c in setup.chores if c.active for p in c.rotation}
                    | {r.person for r in setup.routines if r.active}
                    | {u.person for u in setup.unlocks if u.active}
                    | {p for p, total in balances.items() if total}
                    | (today or set()))
        # A chore for anyone (#157) is offered to the whole household.
        everyone = any(c.active and c.open for c in setup.chores)
        return [m for m in household(self._ctx) if everyone or m.id in involved or m.kid]

    def today(self) -> dict[str, Any]:
        with self._lock:
            setup, days, now = self._load()
            return self._view(setup, days, now)

    def upcoming(self, days: int) -> list[dict[str, Any]]:
        """What the schedule puts on today and the days after it, `days` in
        all, for the calendar feed (#171): `{day, id, name, person, people}`.

        `person` is who it is under that day, as the chart has it; for a chore
        that goes round, only its next turn is anyone's yet (the turn moves on
        when it is done), so later days have `person` None and `people` says
        who it may fall to. A one-off not yet done is on today once its date
        has passed, as on the chart. A sensor's chore has no day until the
        sensor makes it, so none is here.
        """
        with self._lock:
            setup, held, now = self._load()
        today = now.date()
        record = {**_blank_day(), **(held["days"].get(today.isoformat()) or {})}
        out: list[dict[str, Any]] = []
        for chore in setup.chores:
            if not chore.active or chore.trigger is not None:
                continue
            # A chore for anyone (#157) is nobody's until it is done.
            people = [] if chore.open else list(chore.rotation) or [chore.assignee]
            person: str | None
            first = chore.schedule.first_day()
            if first is not None:
                closed = held["closed"].get(chore.id)
                due = max(first, today) if closed is None else date.fromisoformat(closed)
                if today <= due < today + timedelta(days=days):
                    person = (
                        self._whose(chore, held, record) if due == today
                        else self._turn(chore, held)
                    )
                    person = None if person == ANYONE else person
                    out.append({"day": due.isoformat(), "id": chore.id, "name": chore.name,
                                "person": person, "people": people})
                continue
            turn_taken = False
            for offset in range(days):
                day = today + timedelta(days=offset)
                if not chore.schedule.scheduled_on(day):
                    continue
                if offset == 0:
                    person = self._whose(chore, held, record)
                    turn_taken = chore.id not in record["done"]
                elif not chore.rotation:
                    person = chore.assignee
                elif chore.rotate != "done":
                    person = self._turn_ahead(chore, held, today, day)
                elif not turn_taken:
                    person, turn_taken = self._turn(chore, held), True
                else:
                    person = None
                person = None if person == ANYONE else person
                out.append({"day": day.isoformat(), "id": chore.id, "name": chore.name,
                            "person": person, "people": people})
        return out

    # --- doing things -------------------------------------------------------

    def set_done(self, chore_id: str, done: bool, actor: Actor, *,
                 credit: str | None = None) -> dict[str, Any]:
        """Tick a chore, or take the tick back. `credit` is who gets the points
        when it is not whose chore it was (a claim, #145)."""
        with self._lock:
            setup, days, now = self._load()
            chore = next(
                (c for c in self._chores_today(setup, days, now.date()) if c.id == chore_id), None
            )
            if chore is None:
                raise ChoreError("not_today", "That chore is not on today's list", 404)
            record = self._today(days, now)
            held = record["done"].get(chore.id)
            event = None
            undone: str | None = None
            if done and held is None:
                owner = self._whose(chore, days, record)
                person = credit or owner
                if person == ANYONE:
                    # Nobody's chore: the tick has to say who did it (`claim`).
                    raise ChoreError("needs_person", "Choose who did it first", 422)
                entry = None
                if chore.points:
                    entry = self._entry(
                        now,
                        person=person,
                        points=chore.points,
                        kind="chore",
                        ref=chore.id,
                        label=chore.name,
                        by=actor.by,
                        approved_by=actor.adult,
                    )
                    self._append(entry)
                mark = {"at": now.isoformat(timespec="seconds"), "by": actor.by,
                        "entry": entry.id if entry else None, "person": person}
                if person != owner and owner != ANYONE:
                    mark["from"] = owner
                elif chore.rotation:
                    mark.update(self._turn_note(chore, days, owner))
                if chore.trigger is not None:
                    # Kept so that undoing it opens the same chore again.
                    mark["opened"] = days["open"].pop(chore.id, None)
                if chore.rotation and chore.rotate == "done":
                    mark.update(self._advance(chore, days))
                if chore.feeds and chore.pet:
                    self._note_fed(record, chore.pet, person, now, chore=chore.id)
                mark["hist"] = self._note_history(chore, mark, now)
                record["done"][chore.id] = mark
                if chore.schedule.kind == "once" and chore.trigger is None:
                    days["closed"][chore.id] = now.date().isoformat()
                event = (publish.EVENT_CHORE, chore, person)
            elif not done and held is not None:
                person = held.get("person") or chore.assignee
                if held.get("entry"):
                    self._append(
                        self._entry(
                            now,
                            person=person,
                            points=-chore.points,
                            kind="undo",
                            ref=held["entry"],
                            label=f"Undone: {chore.name}",
                            by=actor.by,
                            approved_by=actor.adult,
                        )
                    )
                del record["done"][chore.id]
                self._forget_history(held.get("hist"))
                days["closed"].pop(chore.id, None)
                if held.get("opened"):
                    days["open"][chore.id] = held["opened"]
                if held.get("turned"):
                    # A tick from before #136 has no `turn_was`: one step back.
                    days["turns"][chore.id] = held.get(
                        "turn_was", max(0, int(days["turns"].get(chore.id, 1)) - 1))
                    if held.get("swap_was"):
                        slot, swapped = held["swap_was"]
                        days["swaps"].setdefault(chore.id, {})[slot] = swapped
                if chore.feeds and chore.pet:
                    fed = (record.get("fed") or {}).get(chore.pet) or []
                    fed[:] = [f for f in fed if f.get("chore") != chore.id]
                undone = person
            self._settle(setup, days, now, undone=undone)
            self._store.save_days(days)
            view = self._view(setup, days, now)
        if event is not None:
            self._announce_chore(chore, actor, view, event[2])
        self.publish(view)
        self._send_unlocks()
        return view

    def claim(self, chore_id: str, person_id: str, actor: Actor) -> dict[str, Any]:
        """Somebody at home does an away person's chore, or anybody does a
        chore that is for anyone (#157), and gets its points."""
        with self._lock:
            setup, days, now = self._load()
            view = self._view(setup, days, now)
            offered = any(row["id"] == chore_id and row.get("offered")
                          for person in view["people"] for row in person["chores"])
            member = next((m for m in household(self._ctx) if m.id == person_id), None)
            if member is None:
                raise ChoreError("no_person", "Nobody here by that name", 404)
            anyones = any(grab["id"] == chore_id and grab.get("open")
                          for person in view["people"] for grab in person["grabs"])
            if not anyones and (not offered or member.id in self._away_ids(days)):
                raise ChoreError("not_offered", "That chore is not up for grabs")
        # Outside the lock, as every tick is: it tells Home Assistant.
        return self.set_done(chore_id, True, actor, credit=person_id)

    # --- pets (#145) --------------------------------------------------------

    @staticmethod
    def _note_fed(record: dict[str, Any], pet_id: str, person: str | None, now: datetime, *,
                  chore: str | None = None) -> None:
        fed = record.setdefault("fed", {}).setdefault(pet_id, [])
        fed.append({"at": now.isoformat(timespec="seconds"), "by": person,
                    **({"chore": chore} if chore else {})})
        del fed[:-FED_KEEP]

    def feed(self, pet_id: str, person_id: str | None, actor: Actor, *, again: bool = False,
             undo: bool = False) -> dict[str, Any]:
        """The "fed" button: who and when. A feeding chore for that pet that is
        still open is ticked by it, for whoever pressed."""
        with self._lock:
            setup, days, now = self._load()
            pet = next((p for p in self._pets() if p.id == pet_id), None)
            if pet is None:
                raise ChoreError("no_pet", "No pet by that name", 404)
            if person_id is not None and not any(
                m.id == person_id for m in household(self._ctx)
            ):
                raise ChoreError("no_person", "Nobody here by that name", 404)
            record = self._today(days, now)
            fed = (record.get("fed") or {}).get(pet.id) or []
            # A feeding that is a chore's is that chore's tick, made (or taken
            # back) below, outside the lock, as every tick is.
            tick: tuple[str, bool, str | None] | None = None
            view = None
            if undo:
                last = fed[-1] if fed else None
                if last is not None and last.get("chore"):
                    tick = (last["chore"], False, None)
                else:
                    if last is not None:
                        fed.pop()
                        self._store.save_days(days)
                    return self._view(setup, days, now)
            else:
                if fed and not again and now - _parse(fed[-1]["at"]) < FED_RECENTLY:
                    raise ChoreError(
                        "already_fed",
                        f"{pet.name} was fed at {_parse(fed[-1]['at']).strftime('%H:%M')}",
                    )
                chore = next(
                    (c for c in self._chores_today(setup, days, now.date())
                     if c.pet == pet.id and c.feeds and c.id not in record["done"]
                     and self._chore_state(c, days, record, now) != "later"),
                    None,
                )
                if chore is not None and chore.open and person_id is None:
                    # A feeding chore for anyone, and nobody said who: the
                    # feeding is written down, and the chore waits for a name.
                    chore = None
                if chore is not None:
                    owner = self._whose(chore, days, record)
                    tick = (chore.id, True, person_id if person_id != owner else None)
                else:
                    self._note_fed(record, pet.id, person_id, now)
                    self._store.save_days(days)
                    view = self._view(setup, days, now)
        if tick is not None:
            return self.set_done(tick[0], tick[1], actor, credit=tick[2])
        self._fire(publish.EVENT_FED, {"pet_id": pet.id, "pet": pet.name, "person": person_id,
                                       "by": actor.by})
        return view

    # --- a sensor makes a chore (#145) ---------------------------------------

    def open_from_sensor(self, chore_id: str) -> bool:
        """The trigger fired: open the chore for whoever's turn it is. False
        when one is already open (never two), or the chore is gone or paused."""
        with self._lock:
            setup, days, now = self._load()
            chore = next((c for c in setup.chores if c.id == chore_id and c.active), None)
            if chore is None or chore.trigger is None or chore.id in days["open"]:
                return False
            record = self._today(days, now)
            earlier = record["done"].pop(chore.id, None)
            if earlier is not None:
                # Done once already today (a second load of washing): that
                # one keeps its points and leaves the list for the new one.
                record.setdefault("earlier", []).append({**earlier, "id": chore.id})
            person = self._turn(chore, days)
            days["open"][chore.id] = {
                "at": now.isoformat(timespec="seconds"),
                "person": person,
                "due": house.due_at(chore.trigger, now).isoformat(timespec="seconds"),
            }
            self._store.save_days(days)
            view = self._view(setup, days, now)
        log.info("chore_opened_by_sensor", chore=chore.id, entity=chore.trigger.entity_id,
                 person=person)
        self._fire(publish.EVENT_OPENED, {
            "chore_id": chore.id, "chore": chore.name,
            "person": None if person == ANYONE else person,
            "entity_id": chore.trigger.entity_id, "due": days["open"][chore.id]["due"],
        })
        self.publish(view)
        return True

    def _on_states(self, changes: dict[str, Any]) -> None:
        """The state store's listener: a trigger's entity changed."""
        if self._triggers.isdisjoint(changes):
            return
        try:
            self.note_states({entity_id: str(state.get("state") or "")
                              for entity_id, state in changes.items()
                              if state and entity_id in self._triggers})
        except Exception:  # noqa: BLE001 - a listener must not take the store down
            log.exception("chores_trigger_failed")

    def note_states(self, states: dict[str, str]) -> list[str]:
        """Entities and what they say now; returns the chores this opened.

        Only a change *into* a trigger's state makes a chore: the first sight
        of an entity arms it and makes nothing, and `unavailable` in between
        (a restart, a dropped connection) is not a change at all. What each
        was last seen as is stored, so a server that was off while the
        dishwasher finished still notices when it is back.
        """
        with self._lock:
            setup = self._store.setup()
            watched = [c for c in setup.chores
                       if c.active and c.trigger is not None and c.trigger.entity_id in states]
            if not watched:
                return []
            days = self._store.days()
            fire, changed = [], False
            for chore in watched:
                value = states[chore.trigger.entity_id].strip().lower()
                if value in ("unavailable", "unknown", ""):
                    continue
                now_in = chore.trigger.matches(value)
                before = days["armed"].get(chore.id)
                if before != now_in:
                    days["armed"][chore.id] = now_in
                    changed = True
                    if now_in and before is not None:
                        fire.append(chore.id)
            if changed:
                self._store.save_days(days)
        return [chore_id for chore_id in fire if self.open_from_sensor(chore_id)]

    # --- finishing unlocks (#145) ---------------------------------------------

    def _all_done(self, setup: ChoreSetup, days: dict[str, Any], now: datetime,
                  person_id: str) -> bool:
        """Everything of theirs today is done, and there was something to do."""
        record = self._today(days, now)
        chores = [c for c in self._chores_today(setup, days, now.date())
                  if self._whose(c, days, record) == person_id]
        routines = [r for r in self._routines_today(setup, now.date()) if r.person == person_id]
        if not chores and not routines:
            return False
        return (all(c.id in record["done"] for c in chores)
                and all(r.id in record["routines_done"] for r in routines))

    def _settle(self, setup: ChoreSetup, days: dict[str, Any], now: datetime, *,
                undone: str | None = None) -> bool:
        """Bring the day's unlock marks up to date; whether anything changed.

        A mark is made when everything is done (before the off time: after it
        there is nothing left to unlock today), taken back when a tick is
        undone, and closed at the off time. A new chore arriving later (the
        dishwasher finishing at seven) takes nothing back: what was earned
        stays earned. The sends themselves are `_send_unlocks`.
        """
        record = self._today(days, now)
        marks = record.setdefault("unlocked", {})
        changed = False
        for unlock in setup.unlocks:
            if not unlock.active:
                continue
            mark = marks.get(unlock.id)
            done = self._all_done(setup, days, now, unlock.person)
            off_at = clock_time(unlock.off_at)
            if done and (mark is None or mark.get("revoked")):
                late = off_at is not None and now.time() >= off_at
                marks[unlock.id] = {"at": now.isoformat(timespec="seconds"),
                                    "entity": unlock.entity_id, "person": unlock.person,
                                    "on": late, "off": late, "late": late}
                changed = True
            elif (not done and undone == unlock.person and mark is not None
                  and not mark.get("off") and not mark.get("revoked")):
                mark["revoked"] = True
                changed = True
        if not record["unlocked"]:
            del record["unlocked"]
        return changed

    def _unlock_jobs(self, days: dict[str, Any], setup: ChoreSetup,
                     now: datetime) -> list[tuple[str, str, str, str, str]]:
        """What Home Assistant still has to be told: (day, unlock, entity, person, on|off)."""
        rules = {u.id: u for u in setup.unlocks if u.active}
        today = now.date().isoformat()
        jobs = []
        for day, record in days["days"].items():
            for unlock_id, mark in (record.get("unlocked") or {}).items():
                entity, person = mark.get("entity"), mark.get("person") or ""
                rule = rules.get(unlock_id)
                # A rule since deleted or paused sends nothing more.
                if not entity or mark.get("off") or rule is None:
                    continue
                off_at = clock_time(rule.off_at)
                if mark.get("revoked"):
                    jobs.append((day, unlock_id, entity, person, "off"))
                elif off_at is not None and (day < today or now.time() >= off_at):
                    jobs.append((day, unlock_id, entity, person, "off"))
                elif day == today and not mark.get("on"):
                    jobs.append((day, unlock_id, entity, person, "on"))
        return jobs

    def _send_unlocks(self) -> None:
        """Send what is due, off the caller's thread; each is marked once Home
        Assistant has taken it, and tried again by the next tick until then."""
        with self._lock:
            setup, days, now = self._load()
            if self._settle(setup, days, now):
                self._store.save_days(days)
            jobs = [job for job in self._unlock_jobs(days, setup, now)
                    if (job[0], job[1], job[4]) not in self._sending]
        for job in jobs:
            self._sending.add((job[0], job[1], job[4]))
            self._spawn(self._switch(*job))

    async def _switch(self, day: str, unlock_id: str, entity_id: str, person: str,
                      verb: str) -> None:
        key = (day, unlock_id, verb)
        try:
            refusal = house.unlock_refusal(self._ctx, entity_id)
            if refusal is not None:
                # Checked when it was saved; checked again here because an
                # entity can be renamed "Garage door" afterwards.
                log.warning("chores_unlock_refused", entity=entity_id, reason=refusal)
                self._mark_sent(day, unlock_id, verb, refused=True)
                return
            services = getattr(self._ctx, "services", None)
            if services is None:
                return
            result = await services.call(
                entity_id.partition(".")[0], f"turn_{verb}",
                target={"entity_id": entity_id}, caller=f"chores:{unlock_id}",
            )
            if not result.ok:
                log.info("chores_unlock_not_sent", entity=entity_id, verb=verb, error=result.error)
                return
            self._mark_sent(day, unlock_id, verb)
            audit = getattr(self._ctx, "audit", None)
            if audit is not None:
                audit.record(actor="chores", action=f"chores.unlock.{verb}", target=entity_id,
                             detail={"person": person, "unlock": unlock_id})
            self._fire(publish.EVENT_UNLOCK, {"unlock_id": unlock_id, "entity_id": entity_id,
                                              "person": person, "on": verb == "on"})
        except Exception as exc:  # noqa: BLE001 - tried again by the tick
            log.warning("chores_unlock_failed", entity=entity_id, verb=verb, error=str(exc))
        finally:
            self._sending.discard(key)

    def _mark_sent(self, day: str, unlock_id: str, verb: str, *, refused: bool = False) -> None:
        with self._lock:
            days = self._store.days()
            mark = ((days["days"].get(day) or {}).get("unlocked") or {}).get(unlock_id)
            if mark is None:
                return
            if refused:
                mark.update(on=True, off=True, late=True)
            elif verb == "on":
                mark["on"] = True
            else:
                mark["off"] = True
            self._store.save_days(days)

    def _spawn(self, coro) -> None:
        """Run a coroutine on the server's loop, from the loop or a worker thread."""
        try:
            asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            if self._loop is not None and self._loop.is_running():
                asyncio.run_coroutine_threadsafe(coro, self._loop)
            else:
                coro.close()
                # Nothing to run it on (a test, or a server shutting down):
                # the tick sends it when there is.
                self._sending.clear()

    def set_step(self, routine_id: str, index: int, done: bool, actor: Actor) -> dict[str, Any]:
        with self._lock:
            setup, days, now = self._load()
            routine = next(
                (r for r in self._routines_today(setup, now.date()) if r.id == routine_id), None
            )
            if routine is None:
                raise ChoreError("not_today", "That routine is not on today's list", 404)
            if not 0 <= index < len(routine.steps):
                raise ChoreError("no_step", "That routine has no such step", 404)
            record = self._today(days, now)
            ticked = set(record["steps"].get(routine.id, []))
            (ticked.add if done else ticked.discard)(index)
            record["steps"][routine.id] = sorted(ticked)
            finished = len(ticked) == len(routine.steps)
            awarded = routine.id in record["routines_done"]
            # One a grown-up checks waits for them, unless a grown-up ticked it.
            completed_now = (finished and not awarded
                             and (not routine.check or actor.adult is not None))
            if completed_now:
                self._complete_routine(routine, record, now, actor.by, actor.adult)
            elif not finished and awarded:
                entry_id = record["routines_done"].pop(routine.id)
                if entry_id:
                    self._append(
                        self._entry(
                            now,
                            person=routine.person,
                            points=-routine.points,
                            kind="undo",
                            ref=entry_id,
                            label=f"Undone: {routine.name}",
                            by=actor.by,
                        )
                    )
            self._settle(setup, days, now,
                         undone=routine.person if not finished and awarded else None)
            self._store.save_days(days)
            view = self._view(setup, days, now)
        if completed_now:
            self._routine_done(routine, actor.by)
        self.publish(view)
        self._send_unlocks()
        return view

    def _complete_routine(self, routine: Routine, record: dict[str, Any], now: datetime,
                          by: str, adult: str | None) -> None:
        entry = None
        if routine.points:
            entry = self._entry(now, person=routine.person, points=routine.points,
                                kind="routine", ref=routine.id, label=routine.name,
                                by=by, approved_by=adult)
            self._append(entry)
        record["routines_done"][routine.id] = entry.id if entry else None

    def _routine_done(self, routine: Routine, by: str) -> None:
        self._fire(publish.EVENT_ROUTINE, {"routine_id": routine.id, "routine": routine.name,
                                           "person": routine.person, "points": routine.points,
                                           "by": by})

    def check_routine(self, routine_id: str, approver: str, by: str) -> dict[str, Any]:
        """A grown-up checked it (#136): homework every subject of which is ticked."""
        with self._lock:
            setup, days, now = self._load()
            routine = next(
                (r for r in self._routines_today(setup, now.date()) if r.id == routine_id), None
            )
            if routine is None:
                raise ChoreError("not_today", "That routine is not on today's list", 404)
            record = self._today(days, now)
            if routine.id in record["routines_done"]:
                raise ChoreError("already_done", f"{routine.name} is already checked")
            if len(record["steps"].get(routine.id, [])) != len(routine.steps):
                raise ChoreError("not_finished", f"{routine.name} isn't finished yet")
            self._complete_routine(routine, record, now, by, approver)
            self._settle(setup, days, now)
            self._store.save_days(days)
            view = self._view(setup, days, now)
        self._routine_done(routine, by)
        self.publish(view)
        self._send_unlocks()
        return view

    def redeem(self, reward_id: str, person_id: str, approver: str, by: str) -> dict[str, Any]:
        with self._lock:
            setup, days, now = self._load()
            reward = next((r for r in setup.rewards if r.id == reward_id and r.active), None)
            if reward is None:
                raise ChoreError("no_reward", "That reward is not offered any more", 404)
            if reward.people and person_id not in reward.people:
                raise ChoreError("not_theirs", "That reward is not one of theirs")
            balance = self.balances().get(person_id, 0)
            if balance < reward.cost:
                raise ChoreError("not_enough", f"{reward.cost - balance} more points to go")
            self._append(self._entry(now, person=person_id, points=-reward.cost, kind="reward",
                                     ref=reward.id, label=reward.name, by=by, approved_by=approver))
            if setup.goals.get(person_id) == reward.id:
                # The goal is had: the next one is theirs to pick.
                del setup.goals[person_id]
                self._store.save_setup(setup)
            view = self._view(setup, days, now)
        self._fire(
            publish.EVENT_REWARD,
            {
                "reward_id": reward.id,
                "reward": reward.name,
                "person": person_id,
                "cost": reward.cost,
                "approved_by": approver,
                "points": balance - reward.cost,
            },
        )
        self.publish(view)
        return view

    def adjust(self, person_id: str, points: int, note: str, approver: str) -> LedgerEntry:
        with self._lock:
            now = self._clock()
            entry = self._entry(now, person=person_id, points=points, kind="adjust",
                                label=note or ("Bonus" if points > 0 else "Correction"),
                                by=f"user:{approver}", approved_by=approver)
            self._append(entry)
        self.refresh()
        return entry

    def save_setup(self, setup: ChoreSetup) -> ChoreSetup:
        with self._lock:
            earlier = self._store.setup().chores
            before = {c.id: c.trigger for c in earlier}
            went_round = {c.id: c.rotation for c in earlier}
            # A goal whose reward was deleted is no goal (a paused one waits).
            offered = {r.id for r in setup.rewards}
            setup.goals = {p: r for p, r in setup.goals.items() if r in offered}
            self._store.save_setup(setup)
            # A chore that is gone, or whose trigger changed, starts afresh:
            # no chore left open by the old one, and its entity seen anew.
            days = self._store.days()
            kept = {c.id: c for c in setup.chores}
            stale = {cid for cid in (*days["open"], *days["armed"], *days["turns"],
                                     *days["swaps"])
                     if cid not in kept}
            # A turn given away belongs to the order it was given in.
            unswap = {cid for cid in days["swaps"]
                      if cid in kept and kept[cid].rotation != went_round.get(cid)}
            reset = {cid for cid, chore in kept.items()
                     if cid in days["armed"] and chore.trigger != before.get(cid)}
            if stale or reset or unswap:
                for name in ("open", "armed", "turns", "swaps"):
                    for cid in stale:
                        days[name].pop(cid, None)
                for cid in unswap:
                    days["swaps"].pop(cid, None)
                for cid in reset:
                    days["armed"].pop(cid, None)
                    if kept[cid].trigger is None:
                        days["open"].pop(cid, None)
                self._store.save_days(days)
        self._spawn(self._follow())
        self.refresh()
        return setup

    async def _follow(self) -> None:
        """Have the state store follow what the chart reads: each trigger's
        entity, and the people (who is away). Then look at the triggers as
        they are now, which arms a new one and catches up after a restart."""
        states = getattr(self._ctx, "states", None)
        if states is None or not hasattr(states, "acquire"):
            return
        setup = self._store.setup()
        triggers = {c.trigger.entity_id for c in setup.chores
                    if c.active and c.trigger is not None}
        people = {m.entity_id for m in household(self._ctx)
                  if m.entity_id.startswith("person.")} if setup.offer_away else set()
        wanted = triggers | people
        add, drop = wanted - self._interest, self._interest - wanted
        self._interest = wanted
        self._triggers = frozenset(triggers)
        try:
            if add:
                await states.acquire(add)
            if drop:
                await states.release(drop)
            seen = {e: str((states.get(e) or {}).get("state") or "") for e in triggers}
            self.note_states({e: value for e, value in seen.items() if value})
        except Exception as exc:  # noqa: BLE001 - the chart works without it
            log.warning("chores_follow_failed", error=str(exc))

    # --- telling Home Assistant ----------------------------------------------

    def _announce_chore(self, chore: Chore, actor: Actor, view: dict[str, Any],
                        person_id: str) -> None:
        person = next((p for p in view["people"] if p["id"] == person_id), None)
        self._fire(publish.EVENT_CHORE, {
            "chore_id": chore.id, "chore": chore.name, "person": person_id,
            "person_name": person["name"] if person else person_id,
            "points": chore.points, "balance": person["points"] if person else None,
            "due": person["due"] if person else None, "by": actor.by,
        })

    def _fire(self, event_type: str, data: dict[str, Any]) -> None:
        """An event on Home Assistant's bus. Best effort: HA being away loses
        the event, never the chore."""
        ha = self._ctx.ha
        if not getattr(ha, "is_connected", False):
            return

        async def send() -> None:
            try:
                await ha.send_command("fire_event", event_type=event_type, event_data=data)
            except Exception as exc:  # noqa: BLE001 - advisory
                log.info("chores_event_not_sent", event_type=event_type, error=str(exc))

        try:
            asyncio.get_running_loop().create_task(send())
        except RuntimeError:
            if self._loop is not None and self._loop.is_running():
                asyncio.run_coroutine_threadsafe(send(), self._loop)

    def _goals_reached(self, view: dict[str, Any]) -> None:
        """`homeframe_goal_reached` (#136) when a person's points first reach
        the reward they are saving for: a new goal picked already reached
        counts, and so does reaching it again after an undo took it away.
        What was reached before a restart is noted, never fired again."""
        reached = {p["id"]: p for p in view["people"] if (p.get("goal") or {}).get("reached")}
        before, self._reached = self._reached, {
            pid: p["goal"]["reward"] for pid, p in reached.items()}
        if before is None:
            return
        for pid, person in reached.items():
            goal = person["goal"]
            if before.get(pid) == goal["reward"]:
                continue
            self._fire(publish.EVENT_GOAL, {
                "person": pid, "person_name": person["name"], "reward_id": goal["reward"],
                "reward": goal["name"], "cost": goal["cost"], "points": person["points"],
            })

    def publish(self, view: dict[str, Any] | None = None) -> None:
        """The two sensors per person, sent only when they changed."""
        mqtt = getattr(self._ctx, "mqtt", None)
        view = view or self.today()
        self._goals_reached(view)
        if mqtt is None:
            return
        live: set[str] = set()
        for person in view["people"]:
            slug = person["sensor"].removeprefix("sensor.homeframe_").removesuffix("_points")
            live.add(slug)
            open_names = [c["name"] for c in person["chores"] if c["state"] != "done"]
            attributes = {
                "person": person["id"],
                "chores": open_names,
                "late": sum(1 for c in person["chores"] if c["state"] == "late"),
                "done": len(person["chores"]) - len(open_names),
                "missed_yesterday": person["missed_yesterday"],
                "date": view["date"],
            }
            if person.get("streak"):
                attributes["streak"] = person["streak"]["days"]
            goal = person.get("goal")
            if goal is not None:
                attributes.update(goal=goal["name"], goal_cost=goal["cost"],
                                  goal_to_go=goal["to_go"])
            key = (
                person["name"],
                person["points"],
                person["due"],
                tuple(sorted(attributes.items(), key=str)),
            )
            if self._sent.get(slug) == key:
                continue
            self._sent[slug] = key
            mqtt.publish_retained(
                f"chores:{slug}",
                lambda prefix, s=slug, p=person, a=attributes: (
                    publish.person_messages(
                        prefix,
                        slug=s,
                        name=p["name"],
                        points=p["points"],
                        due=p["due"],
                        attributes=a,
                        version=AGENT_VERSION,
                    )
                ),
            )
        for gone in set(self._sent) - live:
            self._sent.pop(gone, None)
            mqtt.retire_retained(
                f"chores:{gone}", lambda prefix, s=gone: publish.retire_messages(prefix, s)
            )

    def refresh(self) -> None:
        try:
            self.publish(self.today())
        except Exception as exc:  # noqa: BLE001 - a tick must not die
            log.warning("chores_refresh_failed", error=str(exc))

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        listen = getattr(getattr(self._ctx, "states", None), "listen", None)
        if listen is not None and self._unlisten is None:
            self._unlisten = listen(self._on_states)
        await self._follow()
        if self._task is None:
            self._task = asyncio.create_task(self._tick())

    async def stop(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _tick(self) -> None:
        while True:
            self.refresh()
            try:
                # The triggers and the people followed, and looked at as they
                # are now: a change the listener never heard is caught here.
                await self._follow()
                self._send_unlocks()
            except Exception as exc:  # noqa: BLE001 - a tick must not die
                log.warning("chores_house_tick_failed", error=str(exc))
            await asyncio.sleep(TICK_SECONDS)


def chores_of(ctx) -> ChoreService:
    """The one service per context, made on first use (no wiring in AppContext)."""
    service = getattr(ctx, "_chores", None)
    if service is None:
        service = ChoreService(ctx)
        ctx._chores = service  # noqa: SLF001
    return service
