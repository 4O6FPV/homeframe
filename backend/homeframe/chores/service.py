"""The day: what is due, done, late or missed — and the points that follow.

Every operation starts by rolling the calendar forward, so the answer never
depends on a timer having fired: a server that was off over midnight (or
over a week's holiday) marks the days it missed when it next answers
anything. The minute tick only exists to tell Home Assistant promptly.

Missed is recorded, never punished. A recurring chore not done by midnight
is written into that day as missed and does not follow anyone into the next
day; a one-off stays on the list, late, until it is done or removed. No
points are taken away — a chart a child stops looking at helps nobody.
"""

from __future__ import annotations

import asyncio
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from homeframe.chores import publish
from homeframe.chores.household import Member, household
from homeframe.chores.model import Chore, ChoreSetup, LedgerEntry, Routine, clock_time
from homeframe.chores.store import DAYS_KEEP, ChoreStore
from homeframe.core.logging import get_logger
from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
from homeframe.mqtt.bridge import AGENT_VERSION

log = get_logger(__name__)

TICK_SECONDS = 60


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
                    and chore.schedule.kind != "once"
                    and chore.schedule.scheduled_on(day)
                    and chore.id not in record["done"]
                    and chore.id not in record["missed"]
                ):
                    record["missed"].append(chore.id)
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
        for chore in setup.chores:
            if not chore.active:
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

    def _chore_state(self, chore: Chore, record: dict[str, Any], now: datetime) -> str:
        if chore.id in record["done"]:
            return "done"
        first = chore.schedule.first_day()
        if first is not None and first < now.date():
            return "late"
        end, start = clock_time(chore.window.end), clock_time(chore.window.start)
        if end is not None and now.time() > end:
            return "late"
        if start is not None and now.time() < start:
            return "later"
        return "open"

    def _view(self, setup: ChoreSetup, days: dict[str, Any], now: datetime) -> dict[str, Any]:
        today = now.date()
        record = self._today(days, now)
        balances = self.balances()
        chores = self._chores_today(setup, days, today)
        routines = self._routines_today(setup, today)
        yesterday = days["days"].get((today - timedelta(days=1)).isoformat(), _blank_day())
        people = []
        for member in self._members(setup, balances):
            mine = [c for c in chores if c.assignee == member.id]
            listed = [{
                "id": c.id, "name": c.name, "points": c.points,
                "window": c.window.model_dump(), "state": self._chore_state(c, record, now),
                "once": c.schedule.kind == "once",
            } for c in mine]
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
                        if any(c.id == cid and c.assignee == member.id for c in setup.chores)
                    ),
                }
            )
        return {
            "date": today.isoformat(),
            "people": people,
            "rewards": [r.model_dump(mode="json") for r in setup.rewards if r.active],
        }

    def _members(self, setup: ChoreSetup, balances: dict[str, int]) -> list[Member]:
        """The people the chart is about: anyone with something to do, a balance, or a kid."""
        involved = ({c.assignee for c in setup.chores if c.active}
                    | {r.person for r in setup.routines if r.active}
                    | {p for p, total in balances.items() if total})
        return [m for m in household(self._ctx) if m.id in involved or m.kid]

    def today(self) -> dict[str, Any]:
        with self._lock:
            setup, days, now = self._load()
            return self._view(setup, days, now)

    # --- doing things -------------------------------------------------------

    def set_done(self, chore_id: str, done: bool, actor: Actor) -> dict[str, Any]:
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
            if done and held is None:
                entry = None
                if chore.points:
                    entry = self._entry(
                        now,
                        person=chore.assignee,
                        points=chore.points,
                        kind="chore",
                        ref=chore.id,
                        label=chore.name,
                        by=actor.by,
                        approved_by=actor.adult,
                    )
                    self._append(entry)
                record["done"][chore.id] = {"at": now.isoformat(timespec="seconds"), "by": actor.by,
                                            "entry": entry.id if entry else None}
                if chore.schedule.kind == "once":
                    days["closed"][chore.id] = now.date().isoformat()
                event = (publish.EVENT_CHORE, chore)
            elif not done and held is not None:
                if held.get("entry"):
                    self._append(
                        self._entry(
                            now,
                            person=chore.assignee,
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
            self._store.save_days(days)
            view = self._view(setup, days, now)
        if event is not None:
            self._announce_chore(chore, actor, view)
        self.publish(view)
        return view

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
            self._store.save_days(days)
            view = self._view(setup, days, now)
        if completed_now:
            self._fire(publish.EVENT_ROUTINE, {"routine_id": routine.id, "routine": routine.name,
                                               "person": routine.person, "points": routine.points,
                                               "by": actor.by})
        self.publish(view)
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
            self._store.save_setup(setup)
        self.refresh()
        return setup

    # --- telling Home Assistant ----------------------------------------------

    def _announce_chore(self, chore: Chore, actor: Actor, view: dict[str, Any]) -> None:
        person = next((p for p in view["people"] if p["id"] == chore.assignee), None)
        self._fire(publish.EVENT_CHORE, {
            "chore_id": chore.id, "chore": chore.name, "person": chore.assignee,
            "person_name": person["name"] if person else chore.assignee,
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
        if self._task is None:
            self._task = asyncio.create_task(self._tick())

    async def stop(self) -> None:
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
            await asyncio.sleep(TICK_SECONDS)


def chores_of(ctx) -> ChoreService:
    """The one service per context, made on first use (no wiring in AppContext)."""
    service = getattr(ctx, "_chores", None)
    if service is None:
        service = ChoreService(ctx)
        ctx._chores = service  # noqa: SLF001
    return service
