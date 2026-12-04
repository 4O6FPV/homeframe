"""The morning brief, read for a wall, a phone or a TV (brief/assemble.py says what is in it).

- **A wall or the tablet** (`for_panel`): the person the screen recognized
  (its viewer), else everyone where is everyone puts in its room (one: their
  brief; several, like two people in bed in the bedroom: `for_people`, all
  of theirs together), else the house's brief, with the screen's board's
  calendars and weather.
- **A phone** (`for_user`): the signed-in person's own brief; an account with
  no person, the house's.
- **A TV** (`for_room`): everyone in its room the same way, else the house's,
  with its own calendars and weather entity.

Nothing here raises for a missing source: Home Assistant down, a calendar that
will not answer, a sensor that is unavailable, each leaves its piece out.
"""

from __future__ import annotations

import weakref
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime, timedelta
from typing import Any

from homeframe.brief import assemble
from homeframe.core.calendar_read import get_events
from homeframe.core.logging import get_logger
from homeframe.core.timezone import start_of_day
from homeframe.ha.local import LOCAL_WEATHER
from homeframe.models.person import Person, person_id_for

log = get_logger(__name__)

CalendarFetch = Callable[[list[str], datetime, datetime], Awaitable[list[dict[str, Any]]]]
ForecastFetch = Callable[[str], Awaitable[list[dict[str, Any]]]]
TripFetch = Callable[[], Awaitable[dict[str, Any] | None]]


# The person sensors a brief reads (drive times, sleep) that this process has
# asked Home Assistant for, per state store. A brief is read now and then, not
# watched, so its sensors are held for the process's life rather than acquired
# and released on every read (which would resubscribe each time).
_HELD: weakref.WeakKeyDictionary[Any, set[str]] = weakref.WeakKeyDictionary()


def _live_notes() -> list[dict[str, Any]]:
    from homeframe.tv import notes

    return notes.live()


class BriefService:
    def __init__(
        self,
        ctx: Any,
        *,
        now: Callable[[], datetime] | None = None,
        calendar: CalendarFetch | None = None,
        forecast: ForecastFetch | None = None,
        notes: Callable[[], list[dict[str, Any]]] | None = None,
        trip: TripFetch | None = None,
    ) -> None:
        self._ctx = ctx
        self._now = now or (lambda: datetime.now().astimezone())
        self._calendar = calendar or self._ha_calendar
        self._forecast = forecast or self._ha_forecast
        self._notes = notes or _live_notes
        self._trip = trip or self._house_trip

    # --- for a screen -----------------------------------------------------------

    async def for_panel(self, panel: Any) -> dict[str, Any]:
        from homeframe.panels.personal import owner
        from homeframe.rules.looking import board_sources

        # Someone's own app (#90): their brief, as their signed-in phone's.
        account = owner(self._ctx, panel)
        if account is not None:
            return await self.for_user(account)

        board_id = None
        presence = getattr(self._ctx, "presence", None)
        viewer = None
        if presence is not None:
            viewer = presence.panel_viewer(panel.id)
            try:
                board_id = presence.choose_for_panel(panel).board_id
            except Exception:  # noqa: BLE001 - no board is the house calendars unknown
                board_id = None
        board_id = board_id or getattr(panel, "dashboard_id", None)
        calendars, weather = board_sources(self._ctx.dashboards, board_id)
        return await self._for_screen(
            panel.room_id, viewer=viewer, calendars=calendars, weather=weather
        )

    async def for_room(
        self, room: str | None, *, calendars: list[str] | None = None, weather: str | None = None
    ) -> dict[str, Any]:
        """A TV's: its room, its own calendars and weather entity."""
        return await self._for_screen(room, viewer=None, calendars=calendars or [], weather=weather)

    async def for_user(self, user: Any) -> dict[str, Any]:
        """A phone's: the signed-in person's own."""
        entity_id = getattr(user, "person_entity_id", None)
        if entity_id:
            return await self.for_person(entity_id)
        return await self.for_house()

    async def _for_screen(
        self, room: str | None, *, viewer: str | None, calendars: list[str], weather: str | None
    ) -> dict[str, Any]:
        rooms = self._rooms()
        subjects = []
        shared = self._everyone_here(room, viewer)
        if shared is not None:
            # The kitchen in the morning: everyone at home's (moments/, #142).
            subjects = shared
        for subject in ([] if shared is not None else
                        assemble.subjects_for_screen(room, viewer=viewer, rooms=rooms)):
            record = self._record(subject)
            if assemble.may_show(
                subject,
                everywhere=bool(record and record.brief.everywhere),
                screen_room=room,
                person_room=rooms.get(subject),
                viewer=viewer,
            ):
                subjects.append(subject)
        if len(subjects) == 1:
            return await self.for_person(subjects[0], weather=weather)
        if subjects:
            return await self.for_people(subjects, calendars=calendars, weather=weather)
        return await self.for_house(calendars=calendars, weather=weather)

    def _everyone_here(self, room: str | None, viewer: str | None) -> list[str] | None:
        """The kitchen's screen in the morning shows everyone at home's brief
        (docs/MOMENTS.md, "Morning"): the household's shared room, chosen
        under the moments' settings. None anywhere else, or when it is off."""
        if not room or viewer:
            return None
        try:
            from homeframe.messages import world
            from homeframe.moments import house
            from homeframe.moments import settings as moment_settings
            from homeframe.moments.morning import is_morning

            settings = moment_settings.load(self._ctx)
            if not settings.morning_kitchen or not is_morning(self._now()):
                return None
            if room != house.kitchen(self._ctx, settings.kitchen_room):
                return None
            home = [entity for entity, _name in world.household(self._ctx)
                    if world._home(self._ctx, entity) is not False]  # noqa: SLF001
        except Exception:  # noqa: BLE001 - the room's own rule, as before
            log.debug("brief_kitchen_unknown")
            return None
        return home or None

    # --- the briefs ---------------------------------------------------------------

    async def for_person(self, entity_id: str, *, weather: str | None = None) -> dict[str, Any]:
        """`entity_id`'s brief. The caller has decided they may see it."""
        now = self._now()
        record = self._record(entity_id)
        calendars = record.own_calendars if record else []
        await self._hold([record])
        return await self._with_trip(self._person(
            entity_id, record, now,
            weather=await self._weather(weather, now),
            events=await self._events(calendars, now),
            notes=self._read_notes(),
        ))

    async def for_people(
        self,
        entity_ids: list[str],
        *,
        calendars: list[str] | None = None,
        weather: str | None = None,
    ) -> dict[str, Any]:
        """Everyone in a screen's room, together (the bedroom, both in bed): each
        one's brief, the weather and the screen's calendars once. The caller has
        decided they may all see it."""
        now = self._now()
        records = {entity_id: self._record(entity_id) for entity_id in entity_ids}
        await self._hold(records.values())
        theirs = {
            entity_id: record.own_calendars if record else []
            for entity_id, record in records.items()
        }
        wanted = list(dict.fromkeys([
            *(calendars or []), *(c for own in theirs.values() for c in own),
        ]))
        events = await self._events(wanted, now)
        notes = self._read_notes()
        people = [
            self._person(
                entity_id, records[entity_id], now,
                events=[e for e in events if e.get("calendar") in theirs[entity_id]],
                notes=notes,
            )
            for entity_id in entity_ids
        ]
        return await self._with_trip(assemble.room_brief(
            now=now,
            people=people,
            weather=await self._weather(weather, now),
            events=[e for e in events if e.get("calendar") in (calendars or [])],
            hide=self._hide(),
        ))

    def _person(
        self,
        entity_id: str,
        record: Person | None,
        now: datetime,
        *,
        weather: dict[str, Any] | None = None,
        events: list[dict[str, Any]],
        notes: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return assemble.person_brief(
            now=now,
            entity_id=entity_id,
            person_id=record.id if record else person_id_for(entity_id),
            name=self._name(entity_id, record),
            weather=weather,
            events=events,
            hide=self._hide(),
            travel=self._state(record.brief.travel_time if record else None),
            places=self._places(record),
            sleep=self._state(record.brief.sleep_duration if record else None),
            notes=notes,
        )

    async def _hold(self, records: Iterable[Person | None]) -> None:
        """Ask Home Assistant for these people's brief sensors, once each."""
        states = getattr(self._ctx, "states", None)
        acquire = getattr(states, "acquire", None)
        if acquire is None:
            return
        wanted = set()
        for record in records:
            if record is None:
                continue
            brief = record.brief
            wanted |= {brief.travel_time, brief.sleep_duration, *(c.sensor for c in brief.commutes)}
        wanted.discard(None)
        try:
            held = _HELD.setdefault(states, set())
        except TypeError:  # a store that cannot be weakly referenced
            return
        new = sorted(wanted - held)
        if not new:
            return
        held.update(new)
        try:
            await acquire(new, wait_timeout=0.5)
        except Exception as exc:  # noqa: BLE001 - a brief without a sensor is still a brief
            held.difference_update(new)
            log.info("brief_sensors_unavailable", error=str(exc))

    def _places(self, record: Person | None) -> list[tuple[str, list[str], dict[str, Any] | None]]:
        """Their commutes as `assemble.commutes` reads them: name, words, sensor state."""
        if record is None:
            return []
        return [(c.name, list(c.keywords), self._state(c.sensor)) for c in record.brief.commutes]

    def _read_notes(self) -> list[dict[str, Any]]:
        try:
            return self._notes()
        except Exception as exc:  # noqa: BLE001 - no notes store is no notes
            log.debug("brief_notes_unavailable", error=str(exc))
            return []

    async def for_house(
        self, *, calendars: list[str] | None = None, weather: str | None = None
    ) -> dict[str, Any]:
        """The house's: the screen's calendars and the people who share theirs everywhere."""
        now = self._now()
        sharing = [p for p in self._people() if p.brief.everywhere]
        await self._hold(sharing)
        shared = [c for p in sharing for c in p.own_calendars]
        wanted = list(dict.fromkeys([*(calendars or []), *shared]))
        events = await self._events(wanted, now)
        hide = self._hide()
        leaves = []
        for person in sharing:
            if not (person.brief.travel_time or person.brief.commutes):
                continue
            theirs = [e for e in events if e.get("calendar") in person.own_calendars]
            leaves.append(assemble.leave_by(
                assemble.todays_events(theirs, now, hide),
                self._state(person.brief.travel_time),
                now,
                places=self._places(person),
                name=assemble.first_name(self._name(person.entity_id, person), person.entity_id),
            ))
        return await self._with_trip(assemble.house_brief(
            now=now,
            weather=await self._weather(weather, now),
            events=events,
            hide=hide,
            leaves=leaves,
        ))

    async def _with_trip(self, brief: dict[str, Any]) -> dict[str, Any]:
        """The house's trip countdown as one more line: `"trip": "Vietnam in 4 days"`.
        Everyone's brief has it, the way everyone's screens do (trips/)."""
        try:
            trip = await self._trip()
        except Exception as exc:  # noqa: BLE001 - a brief without the trip is still a brief
            log.info("brief_trip_failed", error=str(exc))
            trip = None
        if trip and trip.get("text"):
            brief["trip"] = trip["text"]
        # The household's countdowns (standalone/countdowns.py): birthdays and big days.
        local = getattr(self._ctx, "local", None)
        if local is not None:
            try:
                from homeframe.standalone.countdowns import showing

                shown = showing(local.config().countdowns, self._now().date())
            except Exception as exc:  # noqa: BLE001 - a brief without them is still a brief
                log.info("brief_countdowns_failed", error=str(exc))
                shown = []
            if shown:
                brief["countdowns"] = shown
        return brief

    async def _house_trip(self) -> dict[str, Any] | None:
        from homeframe.trips.service import trips_of

        return await trips_of(self._ctx).next()

    # --- reading -----------------------------------------------------------------

    def _people(self) -> list[Person]:
        try:
            return [p for p in self._ctx.people.list() if p.entity_id.startswith("person.")]
        except Exception:  # noqa: BLE001
            return []

    def _record(self, entity_id: str) -> Person | None:
        try:
            return self._ctx.people.get(person_id_for(entity_id))
        except Exception:  # noqa: BLE001
            return None

    def _name(self, entity_id: str, record: Person | None) -> str:
        if record is not None and record.display_name:
            return record.display_name
        registry = getattr(self._ctx, "registry", None)
        info = registry.snapshot.entities.get(entity_id) if registry is not None else None
        if info is not None and info.name:
            return info.name
        state = self._state(entity_id)
        friendly = ((state or {}).get("attributes") or {}).get("friendly_name")
        return friendly or entity_id.split(".", 1)[-1].replace("_", " ").title()

    def _rooms(self) -> dict[str, str | None]:
        """Each household person's room (where is everyone); away is no room."""
        where = getattr(self._ctx, "where", None)
        if where is None:
            return {}
        out: dict[str, str | None] = {}
        entities = {p.entity_id for p in self._people()}
        registry = getattr(self._ctx, "registry", None)
        if registry is not None:
            entities |= {e for e, info in registry.snapshot.entities.items()
                         if info.domain == "person" and not info.disabled}
        for entity_id in sorted(entities):
            try:
                room = where.room_of(entity_id)
            except Exception:  # noqa: BLE001
                room = None
            out[entity_id] = None if room in (None, "away") else room
        return out

    def _state(self, entity_id: str | None) -> dict[str, Any] | None:
        if not entity_id:
            return None
        try:
            return self._ctx.states.get(entity_id)
        except Exception:  # noqa: BLE001
            return None

    def _hide(self) -> list[str]:
        try:
            return list(self._ctx.appearance.get().calendar_hide)
        except Exception:  # noqa: BLE001
            return []

    def _weather_entity(self, wanted: str | None) -> str | None:
        if wanted:
            return wanted
        try:
            subscribed = self._ctx.states.subscribed_entities
            found = sorted(e for e in subscribed if e.startswith("weather."))
        except Exception:  # noqa: BLE001
            found = []
        if found:
            return found[0]
        # Homeframe's own weather (standalone/), which is never subscribed upstream.
        local = getattr(self._ctx, "local", None)
        try:
            has_own = local is not None and local.config().weather is not None
            return LOCAL_WEATHER if has_own else None
        except Exception:  # noqa: BLE001
            return None

    async def _weather(self, wanted: str | None, now: datetime) -> dict[str, Any] | None:
        entity = self._weather_entity(wanted)
        if not entity:
            return None
        try:
            daily = await self._forecast(entity)
        except Exception as exc:  # noqa: BLE001 - the weather now is still the weather
            log.info("brief_forecast_failed", error=str(exc))
            daily = []
        return assemble.weather_of(self._state(entity), daily, now)

    async def _events(self, calendars: list[str], now: datetime) -> list[dict[str, Any]]:
        if not calendars:
            return []
        start = start_of_day(now)
        try:
            return await self._calendar(calendars, start, start + timedelta(days=1))
        except Exception as exc:  # noqa: BLE001 - a brief without its calendar is still a brief
            log.info("brief_calendar_failed", error=str(exc))
            return []

    async def _ha_calendar(
        self, calendars: list[str], start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        return await get_events(self._ctx.ha, calendars, start, end)

    async def _ha_forecast(self, entity: str) -> list[dict[str, Any]]:
        result = await self._ctx.ha.send_command(
            "call_service",
            domain="weather",
            service="get_forecasts",
            target={"entity_id": entity},
            service_data={"type": "daily"},
            return_response=True,
        )
        response = (result or {}).get("response", {}) if isinstance(result, dict) else {}
        return list(((response or {}).get(entity) or {}).get("forecast") or [])
