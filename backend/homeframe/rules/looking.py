"""Who's looking — a screen that knows who is in front of it.

Frigate's face recognition names the person a camera sees. A screen with a
**face camera** (`Panel.looking`: a tablet's own stream, or a room camera
facing a wall panel) takes a recognized household member as the one looking
at it:

1. **Heard** over the server's one MQTT connection (the broker Home Assistant
   uses; `MqttBridge.listen`), from `<frigate>/tracked_object_update` and
   `<frigate>/events` — the shapes are in `frigate/faces.py`.
2. **Mapped**: the camera to every screen whose face camera it is; the name to
   a household person (`person.*` in Home Assistant) by their Frigate face
   name (`Person.frigate_face`, default the entity's own name: `person.alex`
   is `alex`). An unknown name, a score under the screen's `min_score`, or a
   name that is no household member's is nobody.
3. **Greeted**, at most once per `cooldown_minutes` per person per screen: the
   screen wakes the way a touch wakes it (the screen scheduler's `force`
   "awake": screen on, out of rest) and gets a `greet` directive —
   "Hello Alex" and up to two lines chosen here: their next calendar event
   today or tomorrow (their own calendar, else the screen's house calendars),
   family notes addressed to them ("Alex: …"), else the weather. The window
   shows it as a gentle card, behind any sheet that is open.
4. **The viewer**, for `VIEWER_SECONDS`: board presence rules that name the
   person (`when.viewer`) apply to the screen (`PresenceResolver
   .note_panel_viewer`), Home Assistant reads `sensor.<panel>_viewer`, and the
   panel's history says who.

At night (the screen scheduler's `is_night` for that screen) nobody is woken
or greeted, and the view does not move: the viewer is only recorded.

A wall screen with a camera of its own needs no Frigate camera: its agent
sends one small still when something moves in front of it, Frigate's recognizer
is asked whose face it is, and the answer comes in here (`handle_own`;
panels/looking_camera.py has the path and what is kept: nothing).

A greeting whose person also moves the screen to another board would be lost
in the reload, so it waits for the new board's page to connect
(`deliver_pending`) for up to `PENDING_SECONDS`.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeframe.core.calendar_filter import shown
from homeframe.core.logging import get_logger
from homeframe.core.timezone import start_of_day as day_start
from homeframe.frigate.faces import FaceSighting, parse
from homeframe.models.panel import Panel, looking_of
from homeframe.models.person import Person, frigate_face_of, person_id_for

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

log = get_logger(__name__)

# How long a recognized person stays the screen's viewer.
VIEWER_SECONDS = 10 * 60
# How long the greeting card stays up on the glass.
GREET_SECONDS = 8
# How long a greeting waits for a screen that is moving to the person's board.
PENDING_SECONDS = 120.0
MAX_LINES = 2
LISTENER_KEY = "frigate-faces"
# What a screen's history says for a face seen by the screen's own camera.
OWN_CAMERA = "own"

CalendarFetch = Callable[[list[str], datetime, datetime], Awaitable[list[dict[str, Any]]]]


class WhoIsLooking:
    def __init__(
        self,
        ctx: AppContext,
        *,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] | None = None,
        calendar: CalendarFetch | None = None,
        notes: Callable[[str | None], list[dict[str, Any]]] | None = None,
    ) -> None:
        self._ctx = ctx
        self._clock = clock
        self._now = now or (lambda: datetime.now().astimezone())
        self._calendar = calendar or self._ha_calendar
        self._notes = notes or _room_notes
        self._prefix = "frigate"
        # (panel id, person entity) -> when they were last greeted there.
        self._greeted: dict[tuple[str, str], float] = {}
        # panel id -> the viewer Home Assistant was last told (a person entity).
        self._viewers: dict[str, str] = {}
        # panel id -> (greet directive, monotonic deadline), for a screen
        # that is moving to the person's board.
        self._pending: dict[str, tuple[dict[str, Any], float]] = {}
        self._timers: dict[str, asyncio.TimerHandle] = {}

    # --- wiring -----------------------------------------------------------

    def attach(self, bridge: Any, prefix: str = "frigate") -> None:
        """Listen for faces on the bridge's broker connection, under Frigate's prefix."""
        self._prefix = prefix or "frigate"
        bridge.listen(
            LISTENER_KEY,
            [f"{self._prefix}/tracked_object_update", f"{self._prefix}/events"],
            self.on_message,
        )

    def on_message(self, topic: str, payload: str) -> None:
        """The bridge's callback, on the event loop: parse, and act in a task."""
        sighting = parse(topic, payload, self._prefix)
        if sighting is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            log.debug("looking_no_loop", camera=sighting.camera)
            return
        loop.create_task(self._guarded(sighting))

    async def _guarded(self, sighting: FaceSighting) -> None:
        try:
            await self.handle(sighting)
        except Exception:  # noqa: BLE001 - a fire-and-forget task's raise is otherwise lost
            log.exception("looking_failed", camera=sighting.camera)

    # --- the decision -------------------------------------------------------

    def screens_for(self, camera: str) -> list[Panel]:
        """Every screen whose faces come from this Frigate camera."""
        return [
            panel
            for panel in self._ctx.panels.list()
            if looking_of(panel).active and looking_of(panel).face_camera == camera
        ]

    def person_for(self, name: str) -> tuple[str, Person | None, str] | None:
        """(person entity, stored record, display name) for a Frigate face name.

        Household members only: a face library can hold a visitor or a
        neighbor, and their name must not become a viewer.
        """
        wanted = name.strip().casefold()
        for entity_id, ha_name in self._household():
            record = self._ctx.people.get(person_id_for(entity_id))
            if frigate_face_of(entity_id, record) == wanted:
                display = (record.display_name if record else "") or ha_name
                return entity_id, record, display
        return None

    async def handle(self, sighting: FaceSighting) -> list[str]:
        """Act on one recognition; the panels it greeted (for the tests and the log)."""
        panels = self.screens_for(sighting.camera)
        if not panels:
            return []
        match = self.person_for(sighting.name)
        if match is None:
            log.debug("looking_unknown_face", camera=sighting.camera)
            return []
        entity_id, record, display = match
        greeted: list[str] = []
        for panel in panels:
            policy = looking_of(panel)
            if sighting.score < policy.min_score:
                continue
            if await self._seen(panel, policy, sighting, entity_id, record, display):
                greeted.append(panel.id)
        return greeted

    async def handle_own(self, panel: Panel, name: str, score: float) -> bool:
        """A face at a wall screen's own camera (panels/looking_camera.py),
        named by Frigate from one still: the same person rule, score, greeting
        and viewer as a face on a Frigate camera. True when it is a household
        member at or above the screen's score (greeted now or not)."""
        return await self.look_own(panel, name, score) in ("greeted", "seen")

    async def look_own(self, panel: Panel, name: str, score: float) -> str:
        """`handle_own`, saying how it went: `off` (the screen's own camera
        is not in use), `low_score` (under the screen's score),
        `not_household` (a name that is no household member's face),
        `greeted` (the hello card went out), or `seen` (a household member,
        not greeted: greeted a short while ago, or it is night)."""
        policy = looking_of(panel)
        if not policy.uses_own_camera:
            return "off"
        if score < policy.min_score:
            return "low_score"
        match = self.person_for(name)
        if match is None:
            log.debug("looking_unknown_face", camera=OWN_CAMERA)
            return "not_household"
        entity_id, record, display = match
        sighting = FaceSighting(OWN_CAMERA, name, score, None, "own_camera")
        greeted = await self._seen(panel, policy, sighting, entity_id, record, display)
        return "greeted" if greeted else "seen"

    async def _seen(
        self,
        panel: Panel,
        policy: Any,
        sighting: FaceSighting,
        entity_id: str,
        record: Person | None,
        display: str,
    ) -> bool:
        ctx = self._ctx
        now = self._clock()
        key = (panel.id, entity_id)
        last = self._greeted.get(key)
        fresh = last is None or now - last >= policy.cooldown_minutes * 60
        changed = self._viewers.get(panel.id) != entity_id
        ctx.presence.note_panel_viewer(panel.id, entity_id, VIEWER_SECONDS)
        self._schedule_sweep(panel.id)
        if not fresh and not changed:
            return False  # the same person, still here: the viewer runs on
        night = ctx.screens.is_night(panel)
        if fresh:
            self._greeted[key] = now
        self._viewers[panel.id] = entity_id
        at = self._now().isoformat(timespec="seconds")
        ctx.mqtt.publish_viewer(
            panel.id, display, person_id=entity_id, score=sighting.score, at=at
        )
        if ctx.events is not None:
            ctx.events.record(
                panel.id, "viewer", person=entity_id, score=round(sighting.score, 3),
                camera=sighting.camera, greeted=bool(fresh and not night),
            )
        log.info("looking_viewer", panel=panel.id, person=entity_id,
                 score=round(sighting.score, 3), night=night, greet=fresh and not night)
        if night:
            # Recorded, nothing more: no light, no card, and no board pushed
            # at 3am (a later re-resolution would still see the viewer).
            return False
        if not fresh:
            ctx.presence.push()
            return False
        ctx.screens.force(panel.id, "awake", source=f"face:{entity_id}")
        shown_now = ctx.presence.currently_shown().get(panel.id)
        board = ctx.presence.choose_for_panel(panel).board_id
        directive = await self.greeting(panel, entity_id, record, display, board)
        if shown_now is not None and board and board != shown_now:
            # The view follows the person: the page reloads onto their board,
            # and the card goes to that page when it connects.
            self._pending[panel.id] = (directive, now + PENDING_SECONDS)
            ctx.presence.push()
        else:
            ctx.directives.send(panel.id, directive)
        return True

    # --- the greeting -------------------------------------------------------

    async def greeting(
        self,
        panel: Panel,
        entity_id: str,
        record: Person | None,
        display: str,
        board_id: str | None,
    ) -> dict[str, Any]:
        first = (display.split() or [entity_id.split(".", 1)[-1]])[0]
        first = first[:1].upper() + first[1:]
        lines = await self.lines_for(panel, entity_id, record, first, board_id)
        directive: dict[str, Any] = {
            "type": "greet",
            "person_id": person_id_for(entity_id),
            "entity_id": entity_id,
            "name": first,
            "lines": lines,
            "seconds": GREET_SECONDS,
        }
        if record is not None and record.photo is not None:
            directive["photo_url"] = f"/api/people/{record.id}/photo?v={record.photo.revision}"
        return directive

    async def lines_for(
        self,
        panel: Panel,
        entity_id: str,
        record: Person | None,
        first: str,
        board_id: str | None,
    ) -> list[str]:
        """Up to two: their next event, notes for them; else the weather."""
        lines: list[str] = []
        calendars, weather = self._board_sources(board_id)
        if record is not None and record.own_calendars:
            calendars = record.own_calendars
        if calendars:
            try:
                event_line = await self._next_event(calendars)
            except Exception as exc:  # noqa: BLE001 - a greeting without its calendar is still a greeting
                log.info("looking_calendar_failed", error=str(exc))
                event_line = None
            if event_line:
                lines.append(event_line)
        lines.extend(self._notes_for(panel.room_id, first))
        if not lines and weather:
            line = weather_line(self._state(weather))
            if line:
                lines.append(line)
        return lines[:MAX_LINES]

    async def _next_event(self, calendars: list[str]) -> str | None:
        now = self._now()
        start_of_day = day_start(now)
        end = start_of_day + timedelta(days=2)
        events = await self._calendar(calendars, start_of_day, end)
        hide = _calendar_hide(self._ctx)
        return next_event_line([e for e in events if shown(e, hide)], now)

    def _notes_for(self, room_id: str | None, first: str) -> list[str]:
        try:
            notes = self._notes(room_id)
        except Exception as exc:  # noqa: BLE001 - no notes store is no notes
            log.debug("looking_notes_unavailable", error=str(exc))
            return []
        out = []
        for note in notes:
            text = addressed_to(str(note.get("text") or ""), first)
            if text:
                out.append(text)
        return out

    def _board_sources(self, board_id: str | None) -> tuple[list[str], str | None]:
        return board_sources(self._ctx.dashboards, board_id)

    def _state(self, entity_id: str) -> dict[str, Any] | None:
        try:
            return self._ctx.states.get(entity_id)
        except Exception:  # noqa: BLE001
            return None

    async def _ha_calendar(
        self, calendars: list[str], start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        result = await self._ctx.ha.send_command(
            "call_service",
            domain="calendar",
            service="get_events",
            target={"entity_id": calendars},
            service_data={"start_date_time": start.isoformat(), "end_date_time": end.isoformat()},
            return_response=True,
        )
        response = (result or {}).get("response", {}) if isinstance(result, dict) else {}
        events: list[dict[str, Any]] = []
        for payload in (response or {}).values():
            events.extend((payload or {}).get("events", []))
        return events

    def _household(self) -> list[tuple[str, str]]:
        """Every `person.*` Home Assistant knows, as (entity, name)."""
        found: list[tuple[str, str]] = []
        registry = getattr(self._ctx, "registry", None)
        if registry is not None:
            for entity_id, info in registry.snapshot.entities.items():
                if info.domain == "person" and not info.disabled:
                    found.append((entity_id, info.name or entity_id.split(".", 1)[-1]))
        return sorted(found)

    # --- the page connecting, and the viewer going ----------------------------

    def deliver_pending(self, panel_id: str) -> bool:
        """A screen's page connected: the greeting that waited for it, if any."""
        pending = self._pending.pop(panel_id, None)
        if pending is None:
            return False
        directive, deadline = pending
        if self._clock() > deadline:
            return False
        return self._ctx.directives.send(panel_id, directive) > 0

    def sweep(self) -> list[str]:
        """Viewers whose time is up: Home Assistant reads "none", the screen's
        view goes back. Run by a timer per screen; safe to run any time."""
        gone = []
        for panel_id in list(self._viewers):
            if self._ctx.presence.panel_viewer(panel_id) is not None:
                continue
            self._viewers.pop(panel_id, None)
            gone.append(panel_id)
            self._ctx.mqtt.publish_viewer(
                panel_id, None, at=self._now().isoformat(timespec="seconds")
            )
            if self._ctx.events is not None:
                self._ctx.events.record(panel_id, "viewer", person="none")
        if gone:
            self._ctx.presence.push()
        return gone

    def forget(self, panel_id: str) -> None:
        """A deleted panel."""
        self._viewers.pop(panel_id, None)
        self._pending.pop(panel_id, None)
        timer = self._timers.pop(panel_id, None)
        if timer is not None:
            timer.cancel()
        self._ctx.presence.forget_panel_viewer(panel_id)
        for key in [k for k in self._greeted if k[0] == panel_id]:
            self._greeted.pop(key, None)

    def _schedule_sweep(self, panel_id: str) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        timer = self._timers.pop(panel_id, None)
        if timer is not None:
            timer.cancel()
        # A second past the expiry, so the resolver's own clock agrees it is over.
        self._timers[panel_id] = loop.call_later(VIEWER_SECONDS + 1, self.sweep)


def board_sources(dashboards: Any, board_id: str | None) -> tuple[list[str], str | None]:
    """The house calendars and weather entity a screen's board reads: its
    window's config, else its resting screen's (the morning brief's too)."""
    if not board_id:
        return [], None
    board = dashboards.get_published(board_id)
    if board is None:
        return [], None
    calendars: list[str] = []
    weather: str | None = None
    for page in board.pages:
        for widget in page.widgets:
            if widget.type != "window":
                continue
            config = widget.config or {}
            calendars = calendars or [
                c for c in (config.get("calendars") or []) if isinstance(c, str)
            ]
            entity = config.get("weather")
            if isinstance(entity, dict):
                entity = entity.get("entity")
            weather = weather or (entity if isinstance(entity, str) else None)
    ambient = getattr(board, "ambient", None)
    if ambient is not None:
        calendars = calendars or list(ambient.calendars)
        weather = weather or ambient.weather
    return calendars, weather


# --- the lines, as text (pure) ------------------------------------------------


def _calendar_hide(ctx: Any) -> list[str]:
    try:
        return list(ctx.appearance.get().calendar_hide)
    except Exception:  # noqa: BLE001
        return []


def _room_notes(room_id: str | None) -> list[dict[str, Any]]:
    from homeframe.tv import notes

    return notes.for_room(room_id)


def addressed_to(text: str, first: str) -> str | None:
    """The note's text when it is addressed to `first`, else None.

    Family notes have rooms, not people; a note is someone's when it starts
    with their name: "Alex: dentist at 4", "Alex, call Grandma", "@alex …".
    The name is dropped, since the card already says it.
    """
    stripped = text.strip()
    name = first.casefold()
    lowered = stripped.casefold()
    for lead in (f"@{name}", name):
        if not lowered.startswith(lead):
            continue
        rest = stripped[len(lead):]
        if lead.startswith("@") and rest[:1] in (" ", ":", ","):
            return rest.lstrip(" :,") or None
        if rest[:1] in (":", ","):
            return rest[1:].strip() or None
    return None


def _clock_text(moment: datetime) -> str:
    hour = moment.hour % 12 or 12
    suffix = "am" if moment.hour < 12 else "pm"
    return f"{hour} {suffix}" if moment.minute == 0 else f"{hour}:{moment.minute:02d} {suffix}"


def _when(value: Any) -> tuple[datetime | date | None, bool]:
    """(start, all day?) from a calendar event's `start`."""
    if isinstance(value, dict):
        value = value.get("dateTime") or value.get("date")
    if not isinstance(value, str) or not value:
        return None, False
    if len(value) == 10:
        try:
            return date.fromisoformat(value), True
        except ValueError:
            return None, False
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None, False
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment, False


def next_event_line(events: list[dict[str, Any]], now: datetime) -> str | None:
    """The next thing today or tomorrow: "Dentist at 4:30 pm",
    "Tomorrow: Swim at 9 am", "Today: Bike to school" (all day)."""
    today = now.date()
    tomorrow = today + timedelta(days=1)
    candidates: list[tuple[tuple[date, int, float], str]] = []
    for event in events:
        title = str(event.get("summary") or "").strip()
        if not title:
            continue
        start, all_day = _when(event.get("start"))
        if start is None:
            continue
        if all_day:
            day = start if isinstance(start, date) and not isinstance(start, datetime) else None
            if day is None or day not in (today, tomorrow):
                continue
            text = f"{'Today' if day == today else 'Tomorrow'}: {title}"
            candidates.append(((day, 0, 0.0), text))
            continue
        if not isinstance(start, datetime):
            continue
        local = start.astimezone(now.tzinfo) if now.tzinfo else start
        if local < now:
            continue
        day = local.date()
        if day not in (today, tomorrow):
            continue
        text = f"{title} at {_clock_text(local)}"
        if day == tomorrow:
            text = f"Tomorrow: {text}"
        candidates.append(((day, 1, local.timestamp()), text))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1][:120]


_CONDITIONS = {
    "clear-night": "Clear",
    "partlycloudy": "Partly cloudy",
    "lightning": "Thunder",
    "lightning-rainy": "Thunderstorms",
    "snowy-rainy": "Sleet",
    "windy-variant": "Windy",
    "exceptional": "Unusual weather",
}


def weather_line(state: dict[str, Any] | None) -> str | None:
    """"Partly cloudy, 64°" from a `weather.*` state."""
    if not state:
        return None
    condition = str(state.get("state") or "")
    if condition in ("", "unknown", "unavailable"):
        return None
    words = _CONDITIONS.get(condition) or condition.replace("-", " ").replace("_", " ").capitalize()
    temperature = (state.get("attributes") or {}).get("temperature")
    if isinstance(temperature, (int, float)) and not isinstance(temperature, bool):
        return f"{words}, {round(temperature)}°"
    return words
