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
  each time it is done.
- **Finishing unlocks.** When all of a person's chores and routines for the
  day are done, their `unlocks` turn something on in Home Assistant, through
  the service funnel (ha/service.py), and off again at a set time. Sends are
  repeated by the minute tick until Home Assistant has taken them.
- **Away means up for grabs.** A chore whose person is away and that needs
  doing soon is offered to everyone at home; whoever claims it gets the points.
- **Pets.** A pet has feedings: a tap, or a feeding chore ticked, with who and
  when, so nobody feeds the dog twice.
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
    Chore,
    ChoreSetup,
    LedgerEntry,
    Routine,
    clock_time,
)
from homeframe.chores.store import DAYS_KEEP, ChoreStore
from homeframe.core.logging import get_logger
from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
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
        # #145: what this service asked the state store to follow, the
        # listener's handle, and the unlock sends in flight.
        self._interest: set[str] = set()
        self._unlisten: Callable[[], None] | None = None
        self._sending: set[tuple[str, str, str]] = set()
        self._triggers: frozenset[str] = frozenset()

    @property
    def store(self) -> ChoreStore:
        return self._store

    # --- the calendar ------------------------------------------------------

    def _roll(self, days: dict[str, Any], setup: ChoreSetup, today: date) -> bool:
        """Mark what was missed on every day since the last roll. Whether it changed."""
        if days["rolled"] is None:
            days["rolled"] = today.isoformat()
            return True
        last = date.fromisoformat(days["rolled"])
        if last >= today:
            return False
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
                    record.setdefault("missed_by", {})[chore.id] = self._turn(chore, days)
            day += timedelta(days=1)
        days["rolled"] = today.isoformat()
        log.info("chores_rolled_over", to=days["rolled"])
        return True

    def _load(self) -> tuple[ChoreSetup, dict[str, Any], datetime]:
        now = self._clock()
        setup = self._store.setup()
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

    @staticmethod
    def _turn(chore: Chore, days: dict[str, Any]) -> str:
        """Whose turn a chore is: round its rotation, or its one assignee."""
        if not chore.rotation:
            return chore.assignee
        return chore.rotation[int(days["turns"].get(chore.id, 0)) % len(chore.rotation)]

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
        now: datetime,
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
        if chore.pet:
            pet = next((p for p in setup.pets if p.id == chore.pet), None)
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
        away = {m.id for m in members if house.is_away(self._ctx, m)}
        missed_by = yesterday.get("missed_by") or {}
        people = []
        for member in members:
            listed = [self._chore_row(c, setup, days, record, now)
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
                        {"text": text, "done": i in ticked.get(r.id, [])}
                        for i, text in enumerate(r.steps)
                    ],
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
        if setup.offer_away:
            self._offer(people, away, now, {c.id: c for c in chores})
        return {
            "date": today.isoformat(),
            "people": people,
            "rewards": [r.model_dump(mode="json") for r in setup.rewards if r.active],
            "pets": self._pet_rows(setup, record, names),
        }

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

    @staticmethod
    def _pet_rows(setup: ChoreSetup, record: dict[str, Any],
                  names: dict[str, str]) -> list[dict[str, Any]]:
        fed = record.get("fed") or {}
        return [{
            "id": pet.id, "name": pet.name, "species": pet.species,
            "fed": [{"at": f["at"], "by": f.get("by"),
                     "by_name": names.get(f.get("by") or "", None)}
                    for f in fed.get(pet.id) or []],
        } for pet in setup.pets]

    def _members(self, setup: ChoreSetup, balances: dict[str, int],
                 today: set[str] | None = None) -> list[Member]:
        """The people the chart is about: anyone with something to do, a balance, or a kid."""
        involved = ({c.assignee for c in setup.chores if c.active and not c.rotation}
                    | {p for c in setup.chores if c.active for p in c.rotation}
                    | {r.person for r in setup.routines if r.active}
                    | {u.person for u in setup.unlocks if u.active}
                    | {p for p, total in balances.items() if total}
                    | (today or set()))
        return [m for m in household(self._ctx) if m.id in involved or m.kid]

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
            people = list(chore.rotation) or [chore.assignee]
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
                elif not turn_taken:
                    person, turn_taken = self._turn(chore, held), True
                else:
                    person = None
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
                if person != owner:
                    mark["from"] = owner
                if chore.trigger is not None:
                    # Kept so that undoing it opens the same chore again.
                    mark["opened"] = days["open"].pop(chore.id, None)
                if chore.rotation:
                    days["turns"][chore.id] = int(days["turns"].get(chore.id, 0)) + 1
                    mark["turned"] = True
                if chore.feeds and chore.pet:
                    self._note_fed(record, chore.pet, person, now, chore=chore.id)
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
                days["closed"].pop(chore.id, None)
                if held.get("opened"):
                    days["open"][chore.id] = held["opened"]
                if held.get("turned"):
                    days["turns"][chore.id] = max(0, int(days["turns"].get(chore.id, 1)) - 1)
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
        """Somebody at home does an away person's chore, and gets its points."""
        with self._lock:
            setup, days, now = self._load()
            view = self._view(setup, days, now)
            offered = any(row["id"] == chore_id and row.get("offered")
                          for person in view["people"] for row in person["chores"])
            member = next((m for m in household(self._ctx) if m.id == person_id), None)
            if member is None:
                raise ChoreError("no_person", "Nobody here by that name", 404)
            if not offered or house.is_away(self._ctx, member):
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
            pet = next((p for p in setup.pets if p.id == pet_id), None)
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
            "chore_id": chore.id, "chore": chore.name, "person": person,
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
            completed_now = finished and not awarded
            if completed_now:
                entry = None
                if routine.points:
                    entry = self._entry(
                        now,
                        person=routine.person,
                        points=routine.points,
                        kind="routine",
                        ref=routine.id,
                        label=routine.name,
                        by=actor.by,
                        approved_by=actor.adult,
                    )
                    self._append(entry)
                record["routines_done"][routine.id] = entry.id if entry else None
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
            self._fire(publish.EVENT_ROUTINE, {"routine_id": routine.id, "routine": routine.name,
                                               "person": routine.person, "points": routine.points,
                                               "by": actor.by})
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
            before = {c.id: c.trigger for c in self._store.setup().chores}
            self._store.save_setup(setup)
            # A chore that is gone, or whose trigger changed, starts afresh:
            # no chore left open by the old one, and its entity seen anew.
            days = self._store.days()
            kept = {c.id: c for c in setup.chores}
            stale = {cid for cid in (*days["open"], *days["armed"], *days["turns"])
                     if cid not in kept}
            reset = {cid for cid, chore in kept.items()
                     if cid in days["armed"] and chore.trigger != before.get(cid)}
            if stale or reset:
                for name in ("open", "armed", "turns"):
                    for cid in stale:
                        days[name].pop(cid, None)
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

    def publish(self, view: dict[str, Any] | None = None) -> None:
        """The two sensors per person, sent only when they changed."""
        mqtt = getattr(self._ctx, "mqtt", None)
        if mqtt is None:
            return
        view = view or self.today()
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
