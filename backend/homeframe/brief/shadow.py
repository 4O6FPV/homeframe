"""The morning brief in shadow mode (ADMIN-UX-PLAN §16.1, migration step 2).

For a week Homeframe decides, beside Home Assistant, and only writes down
what it would have done: "Would brief Alex in the Kitchen at 6:42." Home
Assistant keeps speaking. This module holds no way to speak, show, call a
service or send a directive: it reads states and writes its own log, and
nothing else. When the two logs match, a later change switches over.

- It watches only the entities its briefs read (their triggers, guards,
  workday signal, the switch each follows and Home Assistant's own "last
  briefed" helper), with the same scoped acquisition the alert watcher uses.
- A trigger is a state change (from, to, held for a while) or a time of day.
  The decision is brief/decide.py's, so the admin's "right now" line and this
  log agree about why.
- Home Assistant's own briefs are logged beside them when its "last briefed"
  helper moves, which is what the comparison reads.
- The log is kept per brief (the last few hundred entries) in its own
  collection, so a restart neither loses the week nor briefs anybody twice.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeframe.brief import decide, import_ha
from homeframe.brief.briefs import Brief, BriefStore, Trigger, briefs_of
from homeframe.core.logging import get_logger
from homeframe.models.person import person_id_for

log = get_logger(__name__)

SHADOW_COLLECTION = "brief_shadow"
KEEP = 300
TICK_SECONDS = 15
# A time trigger missed by more than this (a restart at 06:20) is not run late.
TIME_GRACE = timedelta(minutes=5)
# Skips not worth a line: outside the morning, or already done.
_QUIET = ("it is before", "it is after", "already briefed today", "the brief is off")
_UNKNOWN = {"", "unknown", "unavailable", "none"}


def _value(state: dict[str, Any] | None) -> str:
    return str((state or {}).get("state") or "").strip()


class ShadowRunner:
    def __init__(self, ctx: Any, *, now: Callable[[], datetime] | None = None) -> None:
        self._ctx = ctx
        self._now = now or (lambda: datetime.now().astimezone())
        self._store: BriefStore = briefs_of(ctx)
        self._col = ctx.store.collection(SHADOW_COLLECTION)
        self._briefs: list[Brief] = []
        self._watched: set[str] = set()
        self._last: dict[str, str] = {}
        # (brief id, trigger index, person) -> (due, entity, value)
        self._pending: dict[tuple[str, int, str], tuple[datetime, str, str]] = {}
        self._fired: set[tuple[str, int, str]] = set()
        self._shapes: dict[str, list[str]] = {}
        # Log writes happen off the event loop, one flush at a time.
        self._dirty: set[str] = set()
        self._flusher: asyncio.Task | None = None
        self._logs: dict[str, list[dict[str, Any]]] = {}
        self._unlisten: Callable[[], None] | None = None
        self._ticker: asyncio.Task | None = None

    # --- running ----------------------------------------------------------------

    async def start(self) -> None:
        self._unlisten = self._ctx.states.listen(self._on_change)
        on_connect = getattr(self._ctx.ha, "on_connect", None)
        if callable(on_connect):
            on_connect(self.refresh)
        await self.refresh()
        self._ticker = asyncio.get_running_loop().create_task(self._tick_forever())

    async def stop(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        if self._ticker is not None:
            self._ticker.cancel()
            self._ticker = None
        if self._watched:
            await self._ctx.states.release(self._watched)
        self._watched = set()
        await self.flush()

    async def _tick_forever(self) -> None:
        while True:
            await asyncio.sleep(TICK_SECONDS)
            try:
                self.tick(self._now())
            except Exception:  # noqa: BLE001 - a bad tick must not end the runner
                log.exception("brief_shadow_tick_failed")

    def _feature_on(self) -> bool:
        try:
            from homeframe.features import registry
            from homeframe.features.gates import FeatureGates
            from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION

            gates = FeatureGates(
                self._ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
            )
            return gates.enabled(registry.load().features["morning_brief"])
        except Exception:  # noqa: BLE001 - no gates yet: nothing is switched off
            return True

    async def refresh(self) -> None:
        """Re-read the briefs and re-resolve what is watched (an edit, a reconnect)."""
        on = self._feature_on()
        self._briefs = [b for b in self._store.list() if b.on and b.mode == "shadow"] if on else []
        wanted = set().union(*(self._entities(b) for b in self._briefs)) if self._briefs else set()
        if wanted - self._watched:
            await self._ctx.states.acquire(wanted - self._watched)
        if self._watched - wanted:
            await self._ctx.states.release(self._watched - wanted)
        self._watched = wanted
        # What Home Assistant says now, not what was seen before a reconnect:
        # a value that arrives with the first snapshot is not a change.
        for entity in wanted:
            self._last[entity] = _value(self._ctx.states.get(entity))
        # A brief whose triggers changed starts its timers afresh: they are
        # keyed by the trigger's place in the list.
        shapes = {b.id: [t.model_dump_json() for t in b.when.triggers] for b in self._briefs}
        changed = {
            i for i in set(shapes) | set(self._shapes) if shapes.get(i) != self._shapes.get(i)
        }
        self._pending = {k: v for k, v in self._pending.items() if k[0] not in changed}
        self._fired = {k for k in self._fired if k[0] not in changed}
        self._shapes = shapes
        for brief in self._briefs:
            self._load(brief.id)
        if wanted:
            log.info(
                "brief_shadow_watching", briefs=[b.id for b in self._briefs], entities=len(wanted)
            )

    @staticmethod
    def _entities(brief: Brief) -> set[str]:
        when = brief.when
        out = {t.entity for t in when.triggers if t.entity}
        for guard in when.never_when:
            if guard.entity:
                out.add(guard.entity)
            elif guard.kind == "away":
                out |= set(brief.people)
        out |= {e for e in (when.workday_entity, when.follow_entity) if e}
        if brief.source and brief.source.done_entity:
            out.add(brief.source.done_entity)
        for sensor in brief.where.room_from:
            out |= {e for e in (sensor.entity, sensor.unless) if e}
        return out

    # --- hearing ------------------------------------------------------------------

    def _on_change(self, changes: dict[str, Any]) -> None:
        """Called from the Home Assistant read loop: must not block."""
        if any(entity in self._watched for entity in changes):
            try:
                self.handle(changes, self._now())
            except Exception:  # noqa: BLE001
                log.exception("brief_shadow_handle_failed")

    def handle(self, changes: dict[str, Any], now: datetime) -> None:
        for entity, state in changes.items():
            if entity not in self._watched:
                continue
            old, new = self._last.get(entity, ""), _value(state)
            self._last[entity] = new
            if old == new:
                continue
            for brief in self._briefs:
                if brief.source and brief.source.done_entity == entity:
                    self._home_assistant_briefed(brief, entity, old, new, now)
                for index, trigger in enumerate(brief.when.triggers):
                    if trigger.entity != entity:
                        continue
                    for person in self._whose(brief, trigger):
                        key = (brief.id, index, person)
                        held = self._pending.get(key)
                        if held and held[2] != new:
                            del self._pending[key]
                        if not decide.trigger_matches(trigger, old, new):
                            continue
                        if trigger.hold_s:
                            self._pending[key] = (
                                now + timedelta(seconds=trigger.hold_s),
                                entity,
                                new,
                            )
                        else:
                            self._fire(brief, trigger, person, now)

    def tick(self, now: datetime) -> None:
        for key, (due, entity, value) in list(self._pending.items()):
            if due > now:
                continue
            del self._pending[key]
            brief = next((b for b in self._briefs if b.id == key[0]), None)
            if (
                brief is None
                or key[1] >= len(brief.when.triggers)
                or self._last.get(entity) != value
            ):
                continue
            # At the moment the hold ran out, not at the tick that noticed.
            self._fire(brief, brief.when.triggers[key[1]], key[2], due)
        today = now.date().isoformat()
        self._fired = {k for k in self._fired if k[2] == today}
        hhmm = now.strftime("%H:%M")
        for brief in self._briefs:
            for index, trigger in enumerate(brief.when.triggers):
                if trigger.kind != "time" or not trigger.at or hhmm < trigger.at:
                    continue
                at = now.replace(
                    hour=int(trigger.at[:2]), minute=int(trigger.at[3:]), second=0, microsecond=0
                )
                key = (brief.id, index, today)
                if key in self._fired or now - at > TIME_GRACE:
                    continue
                self._fired.add(key)
                for person in self._whose(brief, trigger):
                    self._fire(brief, trigger, person, now)

    @staticmethod
    def _whose(brief: Brief, trigger: Trigger) -> list[str]:
        """Whose morning a trigger starts: its person, else everyone the brief is
        for, else whoever is up ("")."""
        if trigger.person:
            return [trigger.person]
        return list(brief.people) or [""]

    # --- deciding -------------------------------------------------------------------

    def _read(self, entity: str) -> dict[str, Any] | None:
        return self._ctx.states.get(entity)

    def _fire(self, brief: Brief, trigger: Trigger, person: str, now: datetime) -> None:
        if trigger.on_days != "any":
            workday = decide.is_workday(brief, now, self._read)
            if workday != (trigger.on_days == "workdays"):
                return
        name = self.name_of(person) if person else "whoever is up"
        done = self.done_today(brief.id, person, now)
        ok, reason = decide.decide(
            brief, person or "person.whoever", now, self._read, done_today=done, name=name
        )
        if not ok and (
            reason.startswith(_QUIET) or self._skipped_today(brief.id, person, reason, now)
        ):
            return
        room = self._room(brief, person)
        speak = self._speaking_room(brief, room) if person else None
        if ok:
            sentence = decide.sentence(name, self._room_name(room), now)
            if brief.where.tv_minutes and not person:
                sentence = f"{sentence[:-1]}, with the TV on for {brief.where.tv_minutes} minutes."
            elif speak and speak != room:
                sentence = f"{sentence[:-1]}, speaking in the {self._room_name(speak)}."
        else:
            sentence = f"Would not brief {name} at {decide.clock(now)}: {reason}."
        self._append(
            brief.id,
            {
                "kind": "homeframe",
                "at": now.isoformat(timespec="seconds"),
                "at_ms": int(now.timestamp() * 1000),
                "date": now.date().isoformat(),
                "person": person or None,
                "name": name,
                "would": ok,
                "reason": reason,
                "trigger": trigger.kind,
                "room": room,
                "speak_room": speak,
                "sentence": sentence,
            },
        )
        log.info(
            "brief_shadow_decision",
            brief=brief.id,
            person=person or None,
            would=ok,
            reason=reason or None,
            room=room,
            speak_room=speak,
            trigger=trigger.kind,
        )

    def _home_assistant_briefed(
        self, brief: Brief, entity: str, old: str, value: str, now: datetime
    ) -> None:
        # Back from unavailable (a restart) is not a brief; nor is switching off.
        if old.lower() in _UNKNOWN or value.lower() in _UNKNOWN or value.lower() == "off":
            return
        # Whose: the person the helper is named for (`..._alex_last`), the
        # brief's only person, else everyone it is for (None).
        slug = lambda p: p.split(".", 1)[-1]  # noqa: E731
        mine = [p for p in brief.people if slug(p) in entity]
        person = (
            mine[0] if len(mine) == 1 else (brief.people[0] if len(brief.people) == 1 else None)
        )
        who = (
            self.name_of(person)
            if person
            else " and ".join(self.name_of(p) for p in brief.people) or "whoever is up"
        )
        room = (
            self._room_name(brief.where.screen_rooms[0])
            if brief.where.screen_rooms and not brief.people
            else None
        )
        where = f" in the {room}" if room else ""
        self._append(
            brief.id,
            {
                "kind": "home_assistant",
                "at": now.isoformat(timespec="seconds"),
                "at_ms": int(now.timestamp() * 1000),
                "date": now.date().isoformat(),
                "person": person,
                "name": who,
                "sentence": f"Home Assistant briefed {who}{where} at {decide.clock(now)}.",
            },
        )
        log.info("brief_shadow_home_assistant", brief=brief.id)

    def done_today(self, brief_id: str, person: str, now: datetime) -> bool:
        """Briefed today: by Homeframe's decision, or by Home Assistant (its
        voice "good morning" marks the brief done too)."""
        today = now.date().isoformat()
        return any(
            e.get("date") == today
            and (
                (
                    e.get("kind") == "homeframe"
                    and e.get("would")
                    and (e.get("person") or "") == person
                )
                or (e.get("kind") == "home_assistant" and (e.get("person") or person) == person)
            )
            for e in self._logs.get(brief_id, [])
        )

    def _skipped_today(self, brief_id: str, person: str, reason: str, now: datetime) -> bool:
        today = now.date().isoformat()
        return any(
            e.get("kind") == "homeframe"
            and not e.get("would")
            and e.get("date") == today
            and (e.get("person") or "") == person
            and e.get("reason") == reason
            for e in self._logs.get(brief_id, [])
        )

    # --- naming ---------------------------------------------------------------------

    def name_of(self, person: str) -> str:
        try:
            record = self._ctx.people.get(person_id_for(person))
        except Exception:  # noqa: BLE001
            record = None
        name = getattr(record, "display_name", "") if record else ""
        if not name:
            registry = getattr(self._ctx, "registry", None)
            info = registry.snapshot.entities.get(person) if registry is not None else None
            name = getattr(info, "name", "") or ""
        return decide.first_name(name or None, person)

    def _room(self, brief: Brief, person: str) -> str | None:
        if not person:
            return brief.where.screen_rooms[0] if brief.where.screen_rooms else None
        try:
            room = self._ctx.where.room_of(person)
        except Exception:  # noqa: BLE001
            room = None
        return None if room in (None, "away") else room

    def _speaking_room(self, brief: Brief, room: str | None) -> str | None:
        """As Home Assistant's rule picks it: the brief's room sensors in order
        when it has them, else the room Homeframe places them in."""
        sensors = brief.where.room_from
        if not sensors:
            return decide.speaking_room(brief, room)
        rooms = self._rooms_by_name()
        known = set(rooms.values()) | set(brief.where.speak_for)
        read: list[str | None] = []
        for sensor in sensors:
            # As the template reads them: `is_state(unless, 'on')`, `| lower | replace(' ', '_')`.
            if sensor.unless and decide.state_of(self._read, sensor.unless) == "on":
                read.append(None)
                continue
            value = decide.state_of(self._read, sensor.entity)
            slug = value.replace(" ", "_") if value else ""
            room = rooms.get(slug, slug)
            # Only a room it knows: "bedroom" with no speaker list, or `not_home`, is nowhere.
            read.append(room if room in known or not rooms else None)
        return decide.speaking_room(brief, read[0], read[1:])

    def _rooms_by_name(self) -> dict[str, str]:
        try:
            return import_ha.people_and_rooms(self._ctx)[1]
        except Exception:  # noqa: BLE001 - no rooms: sensors are read as room ids
            return {}

    def _room_name(self, room: str | None) -> str | None:
        if not room:
            return None
        try:
            found = self._ctx.panels.get_room(room)
        except Exception:  # noqa: BLE001
            found = None
        return found.name if found is not None else room.replace("_", " ").title()

    # --- the log ----------------------------------------------------------------------

    def _load(self, brief_id: str) -> None:
        if brief_id in self._logs:
            return
        try:
            self._logs[brief_id] = list(self._col.get(brief_id).get("entries") or [])
        except Exception:  # noqa: BLE001 - no log yet
            self._logs[brief_id] = []

    def _append(self, brief_id: str, entry: dict[str, Any]) -> None:
        """Into memory now; onto disk off the event loop (the HA read loop
        calls here, and a write fsyncs)."""
        self._load(brief_id)
        self._logs[brief_id] = (self._logs[brief_id] + [entry])[-KEEP:]
        self._dirty.add(brief_id)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._write_dirty()
            return
        if self._flusher is None or self._flusher.done():
            self._flusher = loop.create_task(self._flush_loop())

    async def _flush_loop(self) -> None:
        while self._dirty:
            await asyncio.to_thread(self._write_dirty)

    def _write_dirty(self) -> None:
        while self._dirty:
            brief_id = self._dirty.pop()
            entries = list(self._logs.get(brief_id, []))
            try:
                self._col.put(brief_id, {"id": brief_id, "entries": entries})
            except Exception:  # noqa: BLE001 - the log in memory still answers
                log.exception("brief_shadow_save_failed", brief=brief_id)

    async def flush(self) -> None:
        """Every entry on disk (a stop, a test)."""
        if self._flusher is not None and not self._flusher.done():
            await self._flusher
        if self._dirty:
            await asyncio.to_thread(self._write_dirty)

    def log(self, brief_id: str) -> list[dict[str, Any]]:
        self._load(brief_id)
        return list(self._logs.get(brief_id, []))

    def forget(self, brief_id: str) -> None:
        self._logs.pop(brief_id, None)
        self._dirty.discard(brief_id)
        with contextlib.suppress(Exception):
            self._col.delete(brief_id)


def shadow_of(ctx: Any) -> ShadowRunner:
    """The one runner per context, made on first use (as sleep_of)."""
    runner = getattr(ctx, "_brief_shadow", None)
    if runner is None:
        runner = ShadowRunner(ctx)
        ctx._brief_shadow = runner  # noqa: SLF001
    return runner
