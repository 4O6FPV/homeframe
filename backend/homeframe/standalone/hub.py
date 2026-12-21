"""The local sources, answering as if they were Home Assistant entities.

Every reader of calendars, weather and lists in Homeframe (the screens' window,
the morning brief, the trip countdown, e-ink, the TVs, the admin's pickers)
asks Home Assistant through one client (`ha/client.py`). Rather than teach each
of them a second source, the household's own calendars, weather and lists are
*entities* of their own, answered here before anything reaches Home
Assistant:

    calendar.homeframe_<id>    an ICS feed or CalDAV calendar (standalone/ics.py), or a
                               Google or Microsoft 365 calendar (standalone/accounts.py).
                               A CalDAV calendar the household let Homeframe write to
                               (iCloud, Nextcloud: standalone/caldav.py), or a Google or
                               Microsoft one signed in with changes allowed
                               (standalone/calendar_writes.py), takes new events,
                               changes and deletes the way Home Assistant's calendars do:
                               the `calendar.create_event` service and the
                               `calendar/event/create`, `/update` and `/delete` commands
    weather.homeframe          the household's town, from Open-Meteo (standalone/weather.py)
                               or the service it chose (standalone/weather_providers.py)
    todo.homeframe_<id>        a shopping or to-do list kept by Homeframe

`handle()` is called by the client for every command:

- a service call whose targets are all local is answered here, with or without
  Home Assistant; one that mixes local and Home Assistant targets is split,
  and the two answers merged;
- `get_states` gets the local entities added (or, with no Home Assistant
  configured at all, is answered with only them, as `get_config` is, so the
  admin's pickers and the window's planner work standalone); the registry
  learns them through `Registry.set_local`;
- anything else is not ours (`NOT_MINE`) and goes to Home Assistant as before.

Local entities (`owns`: the prefix and one of ours now) never reach Home
Assistant's subscription, and
their state changes are pushed into the state store as Home Assistant's are,
so a screen's tile updates the same way.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any

from homeframe.core import calendar_edit
from homeframe.core.locale import weather_units, weather_units_follow_language
from homeframe.core.logging import get_logger
from homeframe.ha.errors import HACommandError
from homeframe.ha.local import NOT_LOCAL, is_local
from homeframe.models.appearance import Appearance
from homeframe.standalone import (
    accounts,
    caldav,
    calendar_writes,
    eu_alerts,
    ics,
    tasks,
    weather,
    weather_alerts,
    weather_providers,
)
from homeframe.standalone.model import (
    PREFIX,
    WEATHER_ENTITY,
    CalendarAccount,
    CalendarSource,
    DavAccount,
    ListItem,
    LocalList,
    QueuedChange,
    StandaloneConfig,
    Units,
    WeatherSource,
)
from homeframe.standalone.store import StandaloneStore
from homeframe.storage.json_store import StorageError

log = get_logger(__name__)

NOT_MINE: Any = NOT_LOCAL

#: HA's TodoListEntityFeature: create, delete, update.
TODO_FEATURES = 1 | 2 | 4
#: Home Assistant's "a due date / a due time can be set on an item" (#239).
TODO_DUE_DATE, TODO_DUE_DATETIME = 16, 32
#: How far ahead a calendar is read when its next event is worked out.
STATE_WINDOW_DAYS = 14
#: A failed weather read is tried again after this, not at the full interval.
WEATHER_RETRY_SECONDS = 120.0
#: A calendar link that failed is not asked again for this long.
FEED_RETRY_SECONDS = 60.0
#: An account's list of calendars is asked for again after this.
DAV_FOUND_SECONDS = 300.0
#: How often the loop looks at what needs refreshing.
TICK_SECONDS = 60.0
#: A list keeps ticked-off items this long before tidying them away.
DONE_KEEP_SECONDS = 7 * 24 * 3600

#: Create, delete and update: a CalDAV calendar the household lets Homeframe write to.
WRITE_FEATURES = (
    calendar_edit.CREATE_EVENT | calendar_edit.DELETE_EVENT | calendar_edit.UPDATE_EVENT
)
EVENT_COMMANDS = ("calendar/event/create", "calendar/event/update", "calendar/event/delete")

StateListener = Callable[[dict[str, dict[str, Any] | None]], None]


def _targets(payload: dict[str, Any]) -> list[str]:
    target = payload.get("target") or {}
    ids = target.get("entity_id") if isinstance(target, dict) else None
    if ids is None:
        ids = (payload.get("service_data") or {}).get("entity_id")
    if isinstance(ids, str):
        return [ids]
    if isinstance(ids, list):
        return [str(i) for i in ids]
    return []


def _writes(source: CalendarSource) -> bool:
    """A CalDAV calendar Homeframe may change (an account's: `LocalSources.writes`)."""
    return source.kind == "caldav" and source.writable


def _bound(value: Any, *, end: bool) -> datetime | None:
    """An event's start or end as an instant: an all-day date is local midnight
    (an all-day end is exclusive, so that is when it is over)."""
    text = str(value or "")
    if len(text) == 10:
        try:
            day = date.fromisoformat(text)
        except ValueError:
            return None
        return datetime(day.year, day.month, day.day, tzinfo=_local_zone())
    try:
        return _parse_dt(text, datetime.now(UTC)) if text else None
    except (TypeError, ValueError):
        return None


def _ended(event: dict[str, Any]) -> bool:
    end = _bound(event.get("end"), end=True)
    return end is not None and end <= datetime.now(UTC)


def _started(event: dict[str, Any]) -> bool:
    start = _bound(event.get("start"), end=False)
    return start is not None and start <= datetime.now(UTC) and not _ended(event)


def _local_zone() -> tzinfo:
    return datetime.now().astimezone().tzinfo or UTC


def _parse_dt(value: Any, fallback: datetime) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=_local_zone())
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return fallback
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=_local_zone())


class LocalSources:
    def __init__(
        self,
        store: StandaloneStore,
        *,
        fetch_ics: Callable[..., Any] | None = None,
        fetch_caldav: Callable[..., Any] | None = None,
        fetch_forecast: Callable[..., Any] | None = None,
        now: Callable[[], float] | None = None,
        house_appearance: Callable[[], Appearance] | None = None,
        providers: dict[str, weather_providers.Provider] | None = None,
        transport: Any = None,
    ) -> None:
        self.store = store
        # The house's language and units: the weather's units when its place has
        # none of its own (core/locale.py weather_units). A new house's defaults
        # when nothing is wired (US English: imperial).
        self._appearance = house_appearance or Appearance
        # None: the module's own, looked up at call time (so a test can patch it).
        self._fetch_ics = fetch_ics
        self._fetch_caldav = fetch_caldav
        self._fetch_forecast = fetch_forecast
        self._now = now or time.time
        self._feeds: dict[str, ics.FeedCache] = {}
        self._weather: dict[str, Any] | None = None
        self._weather_at = 0.0
        self._weather_tried = 0.0
        self.weather_error = ""
        # The chosen service when it is not Open-Meteo: its instance (and caches),
        # and why it failed when Open-Meteo stood in for it.
        self._providers: dict[str, weather_providers.Provider] = dict(providers or {})
        self.provider_error = ""
        self.provider_error_code = ""
        #: Which service the forecast now showing came from.
        self.weather_from = ""
        #: The official alerts for the place (standalone/weather_alerts.py).
        self.alerts = weather_alerts.Feed()
        #: Warnings read directly in Europe, and DWD's UV and heat levels
        #: (standalone/eu_alerts.py), when the household turned them on.
        self.europe = eu_alerts.Europe()
        #: Official alerts read from Home Assistant's entities (standalone/ha_alerts.py),
        #: whether every chosen entity has answered, and those that cannot be read now.
        self.ha_alerts: list[dict[str, Any]] = []
        self.ha_alerts_read = True
        self.ha_alerts_unread: list[str] = []
        # The accounts' access tokens (memory only) and the sign-ins under way.
        self._transport = transport
        self.tokens = accounts.AccessTokens()
        self.signins: dict[str, dict[str, Any]] = {}
        self._account_locks: dict[str, asyncio.Lock] = {}
        #: One lock per account calendar for its writes and their queue
        #: (standalone/calendar_writes.py), and why a waiting change was dropped.
        self._calendar_locks: dict[str, asyncio.Lock] = {}
        self.calendar_dropped: dict[str, str] = {}
        #: Why an account's last token renewal failed ("" when it did not).
        self.account_errors: dict[str, str] = {}
        #: Why a CalDAV account's calendars could not be listed last time.
        self.dav_errors: dict[str, str] = {}
        self._dav_found: dict[str, tuple[float, list[caldav.Collection]]] = {}
        #: Why a connected service (Todoist, Paperless-ngx) last failed, and
        #: when it last answered (standalone/health.py).
        self.service_errors: dict[str, str] = {}
        self.service_checked: dict[str, float] = {}
        #: When a service was last looked at for new things (Paperless's inbox tag).
        self.service_pulled: dict[str, float] = {}
        self._on_tick: list[Callable[[], Any]] = []
        #: Each linked list's last sync: {"at", "error", "code", "error_at"}.
        self._list_sync: dict[str, dict[str, Any]] = {}
        self._list_locks: dict[str, asyncio.Lock] = {}
        self._states: dict[str, dict[str, Any]] = {}
        self._listeners: list[StateListener] = []
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._on_change: list[Callable[[], Any]] = []

    # --- wiring ------------------------------------------------------------

    def listen(self, listener: StateListener) -> None:
        self._listeners.append(listener)

    def on_sources_changed(self, callback: Callable[[], Any]) -> None:
        """Run after a calendar, list or the weather place is added or removed
        (the registry rebuilds, so the pickers see it)."""
        self._on_change.append(callback)

    def on_tick(self, callback: Callable[[], Any]) -> None:
        """Run at every look of the refresh loop (a service that needs more
        than the hub has: Paperless-ngx fills the household inbox)."""
        self._on_tick.append(callback)

    def config(self) -> StandaloneConfig:
        return self.store.get()

    def weather_units(self, place: WeatherSource | None = None) -> Units:
        """The weather's units: the place's choice, else the house's language and units."""
        chosen = place.units if place is not None else None
        return weather_units(self._appearance(), chosen)

    def units_follow_language(self, place: WeatherSource | None = None) -> bool:
        """Whether a screen's own language picks the weather's units (#95)."""
        chosen = place.units if place is not None else None
        return weather_units_follow_language(self._appearance(), chosen)

    def mode(self) -> str:
        return self.config().mode

    # --- states ------------------------------------------------------------

    def get(self, entity_id: str) -> dict[str, Any] | None:
        return self._states.get(entity_id)

    def states(self) -> list[dict[str, Any]]:
        return [dict(s) for s in self._states.values()]

    def owns(self, entity_id: object) -> bool:
        """One of Homeframe's own entities now: the prefix alone is not enough,
        so Home Assistant's own `calendar.homeframe_x` still reaches it."""
        return is_local(entity_id) and entity_id in self._states

    def _put(self, entity_id: str, state: str, attributes: dict[str, Any]) -> None:
        now = datetime.now(UTC).isoformat()
        previous = self._states.get(entity_id)
        new = {
            "entity_id": entity_id,
            "state": state,
            "attributes": attributes,
            "last_changed": now
            if not previous or previous.get("state") != state
            else previous["last_changed"],
            "last_updated": now,
            "context": {"id": uuid.uuid4().hex, "parent_id": None, "user_id": None},
        }
        if (
            previous
            and previous.get("state") == new["state"]
            and previous.get("attributes") == attributes
        ):
            return
        self._states[entity_id] = new
        self._emit({entity_id: new})

    def _drop(self, entity_id: str) -> None:
        if self._states.pop(entity_id, None) is not None:
            self._emit({entity_id: None})

    def _emit(self, changes: dict[str, dict[str, Any] | None]) -> None:
        for listener in list(self._listeners):
            try:
                listener(changes)
            except Exception:  # noqa: BLE001
                log.exception("local_state_listener_failed")

    def rebuild_states(self) -> None:
        """The entity set from the record: one per calendar and list, the weather."""
        config = self.config()
        wanted: set[str] = set()
        for source in config.calendars:
            wanted.add(source.entity_id)
            self._put_calendar_state(source)
        for local_list in config.lists:
            wanted.add(local_list.entity_id)
            self._put_list_state(local_list)
        if config.weather is not None:
            wanted.add(WEATHER_ENTITY)
            if self._weather is not None:
                self._put(
                    WEATHER_ENTITY,
                    self._weather["state"]["state"],
                    self._weather["state"]["attributes"],
                )
            else:
                self._put(
                    WEATHER_ENTITY,
                    "unavailable",
                    {
                        "friendly_name": config.weather.name or "Weather",
                        "source": config.weather.provider,
                    },
                )
        for entity_id in list(self._states):
            if entity_id not in wanted:
                self._drop(entity_id)

    def _put_calendar_state(
        self, source: CalendarSource, upcoming: dict[str, Any] | None = None
    ) -> None:
        feed = self._feeds.get(source.id)
        attributes: dict[str, Any] = {
            "friendly_name": source.name,
            "colour": source.colour,
            "source": source.kind,
            "person": source.person,
            "on_screens": source.on_screens,
            # Home Assistant's CalendarEntityFeature bits: what the calendar
            # sheet offers is read from here (core/calendar_edit.py).
            "supported_features": WRITE_FEATURES if self.writes(source) else 0,
        }
        if source.queue:
            # Changes waiting for Google or Microsoft to answer again.
            attributes["waiting"] = len(source.queue)
        if attributes["supported_features"]:
            # What the calendar cannot do with a repeating event, so the event
            # sheet does not offer it (pages/window-event.js): no "this and
            # following" anywhere here; no new repeat on Microsoft or CalDAV.
            attributes["edit_limits"] = (
                ["following"] if source.kind == "google" else ["following", "repeat"]
            )
        if source.own_lane and not source.person:
            attributes["own_lane"] = True
        if feed is not None and feed.fetched_at:
            # When it was last read well (a screen says how old what it shows is
            # when the feed then fails: a school feed down for a day, #129).
            attributes["read_at"] = datetime.fromtimestamp(feed.fetched_at, UTC).isoformat()
        if feed is not None and feed.error:
            attributes["error"] = feed.error
        state = "off"
        if upcoming:
            attributes.update(
                {
                    "message": upcoming.get("summary", ""),
                    "start_time": upcoming.get("start", ""),
                    "end_time": upcoming.get("end", ""),
                    "location": upcoming.get("location", ""),
                    "all_day": len(str(upcoming.get("start", ""))) == 10,
                }
            )
            # As Home Assistant's calendars: "on" while the event is under way.
            if _started(upcoming):
                state = "on"
        elif feed is not None and feed.error:
            # The feed failed: keep saying what was next rather than "nothing".
            existing = self._states.get(source.entity_id)
            if existing:
                attributes.update(
                    {
                        k: existing["attributes"][k]
                        for k in ("message", "start_time", "end_time", "location", "all_day")
                        if k in existing["attributes"]
                    }
                )
        self._put(source.entity_id, state, attributes)

    def _put_list_state(self, local_list: LocalList) -> None:
        open_items = sum(1 for item in local_list.items if item.status == "needs_action")
        source = local_list.source
        features = TODO_FEATURES | TODO_DUE_DATE
        if source != "microsoft_todo":  # To Do keeps the day only
            features |= TODO_DUE_DATETIME
        self._put(
            local_list.entity_id,
            str(open_items),
            {
                "friendly_name": local_list.name,
                "supported_features": features,
                "kind": local_list.kind,
                # Which details a task can be given here, and which priorities (#239).
                "task_fields": sorted(tasks.FIELDS.get(source, tasks.FIELDS[""])),
                "priorities": list(tasks.priorities(source)),
                # Also kept in a task manager (standalone/tasks.py): which one,
                # and how many changes are waiting for it to answer again.
                **({"source": source, "waiting": len(local_list.queue)} if source else {}),
            },
        )

    # --- the registry and services Home Assistant would give -----------------

    def registry_entries(self) -> list[dict[str, Any]]:
        out = []
        for state in self._states.values():
            entity_id = state["entity_id"]
            out.append(
                {
                    "entity_id": entity_id,
                    "name": state["attributes"].get("friendly_name"),
                    "original_name": state["attributes"].get("friendly_name"),
                    "platform": "homeframe",
                    "unique_id": f"homeframe_local_{entity_id}",
                    "device_id": None,
                    "area_id": None,
                    "disabled_by": None,
                    "hidden_by": None,
                    "entity_category": None,
                }
            )
        return out

    @staticmethod
    def services() -> dict[str, dict[str, Any]]:
        return {
            "calendar": {"get_events": {}, "create_event": {}},
            "weather": {"get_forecasts": {}},
            "todo": {
                name: {}
                for name in (
                    "get_items",
                    "add_item",
                    "update_item",
                    "remove_item",
                    "remove_completed_items",
                )
            },
        }

    # --- the client's hook ---------------------------------------------------

    async def handle(self, client: Any, command_type: str, payload: dict[str, Any]) -> Any:
        """Answer `command_type` if it is ours, else NOT_MINE (see module doc)."""
        if command_type == "call_service":
            targets = _targets(payload)
            # Ours: one of our entities now; with no Home Assistant at all, any
            # id in our shape (a removed calendar reads empty, not as an error).
            def mine(entity_id: str) -> bool:
                return self.owns(entity_id) or (
                    is_local(entity_id) and not client.is_configured
                )

            local = [t for t in targets if mine(t)]
            if not local:
                return NOT_MINE
            remote = [t for t in targets if not mine(t)]
            try:
                answer = await self._call_service(payload, local)
            except HACommandError:
                raise
            except (StorageError, ValueError) as exc:
                # A record that would not read or a value that would not do: an
                # answer the caller shows, as Home Assistant's own refusals are.
                raise HACommandError(
                    "invalid_request", str(exc), command="call_service"
                ) from exc
            if not remote:
                return answer
            # A mix: Home Assistant answers for its own, and the two merge.
            forwarded = dict(payload)
            target = dict(forwarded.get("target") or {})
            target["entity_id"] = remote
            forwarded["target"] = target
            if isinstance(forwarded.get("service_data"), dict):
                # The ids named in the data too: only Home Assistant's go to it.
                data = dict(forwarded["service_data"])
                data.pop("entity_id", None)
                forwarded["service_data"] = data
            try:
                theirs = await client._send_remote("call_service", **forwarded)
            except Exception as exc:  # noqa: BLE001 - our half still stands
                log.info("local_mixed_remote_failed", error=str(exc))
                return answer
            if isinstance(theirs, dict) and isinstance(theirs.get("response"), dict):
                merged = dict(theirs)
                merged["response"] = {**theirs["response"], **(answer or {}).get("response", {})}
                return merged
            return answer

        standalone = not client.is_configured
        if command_type in EVENT_COMMANDS:
            entity_id = str(payload.get("entity_id") or "")
            if not (self.owns(entity_id) or (is_local(entity_id) and standalone)):
                return NOT_MINE
            try:
                await self.write_event(command_type, payload)
            except (StorageError, ValueError) as exc:
                raise HACommandError("invalid_request", str(exc), command=command_type) from exc
            return None
        if command_type == "todo/item/move":
            # Sort by aisle (api/groceries.py, #136): Home Assistant's own move command.
            entity_id = str(payload.get("entity_id") or "")
            if not (self.owns(entity_id) or (is_local(entity_id) and standalone)):
                return NOT_MINE
            try:
                self.move_item(entity_id.removeprefix(f"todo.{PREFIX}"),
                               str(payload.get("uid") or ""), payload.get("previous_uid"))
            except (StorageError, ValueError) as exc:
                raise HACommandError("invalid_request", str(exc), command=command_type) from exc
            return None
        if command_type == "get_states":
            if standalone:
                return self.states()
            theirs = await client._send_remote(command_type, **payload)
            return [*(theirs or []), *self.states()]
        if command_type == "get_config" and standalone:
            config = self.config()
            return {
                "time_zone": config.weather.timezone if config.weather else "",
                "country": config.weather.country_code if config.weather else "",
            }
        return NOT_MINE

    async def _call_service(self, payload: dict[str, Any], targets: list[str]) -> dict[str, Any]:
        domain = payload.get("domain")
        service = payload.get("service")
        data = payload.get("service_data") or {}
        if domain == "calendar" and service == "get_events":
            start = _parse_dt(data.get("start_date_time"), datetime.now(UTC))
            end = _parse_dt(data.get("end_date_time"), start + timedelta(days=7))
            response: dict[str, Any] = {}
            for entity_id in targets:
                response[entity_id] = {"events": await self.events(entity_id, start, end)}
            return {"response": response}
        if domain == "calendar" and service == "create_event":
            for entity_id in targets:
                await self.write_event("create", {"entity_id": entity_id, "event": data})
            return {"response": {}}
        if domain == "weather" and service == "get_forecasts":
            kind = str(data.get("type") or "daily")
            return {
                "response": {
                    entity_id: {"forecast": await self.forecast(kind)}
                    for entity_id in targets
                    if entity_id == WEATHER_ENTITY
                }
            }
        if domain == "todo":
            return await self._todo(str(service), data, targets)
        raise HACommandError(
            "not_supported",
            f"{domain}.{service} is not something Homeframe's own "
            "calendars, weather or lists can do",
            command="call_service",
        )

    # --- calendars ---------------------------------------------------------

    async def _feed_data(
        self, source: CalendarSource, start: datetime, end: datetime
    ) -> list[bytes]:
        feed = self._feeds.setdefault(source.id, ics.FeedCache())
        max_age = source.refresh_minutes * 60
        async with feed.lock:
            covered = feed.window is not None and feed.window[0] <= start and feed.window[1] >= end
            if source.kind == "ics":
                covered = True  # one feed holds every date
            if feed.fresh(max_age, self._now()) and covered:
                return feed.data
            # A feed that just failed is not asked again for a minute, data or
            # not: screens reading it in turn must not wait on it each time.
            if feed.error_at and self._now() - feed.error_at < FEED_RETRY_SECONDS:
                return feed.data
            try:
                if source.by_account:
                    wide_start = min(start, datetime.now(UTC) - timedelta(days=31))
                    wide_end = max(end, datetime.now(UTC) + timedelta(days=62))
                    found = await self.account_events(source, wide_start, wide_end)
                    data = [json.dumps(found).encode()]
                    feed.window = (wide_start, wide_end)
                elif source.kind == "caldav":
                    # Read a generous window, so a screen paging a week ahead
                    # does not refetch for every page.
                    wide_start = min(start, datetime.now(UTC) - timedelta(days=31))
                    wide_end = max(end, datetime.now(UTC) + timedelta(days=62))
                    url, username, password = self.dav_credentials(source)
                    if self._fetch_caldav is not None:
                        data = await self._fetch_caldav(
                            url, username, password, wide_start, wide_end
                        )
                    else:
                        data = await ics.fetch_caldav(
                            url, username, password, wide_start, wide_end,
                            transport=self._transport,
                        )
                    feed.window = (wide_start, wide_end)
                else:
                    data = [
                        await (self._fetch_ics or ics.fetch_ics)(self.store.calendar_url(source.id))
                    ]
                feed.data = data
                feed.fetched_at = self._now()
                feed.error = ""
                feed.error_code = ""
                feed.error_at = 0.0
            except ics.FeedError as exc:
                feed.error = str(exc)
                feed.error_code = exc.code
                feed.error_at = self._now()
                log.info("calendar_feed_failed", calendar=source.id, code=exc.code)
            return feed.data

    async def events(self, entity_id: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
        if not entity_id.startswith(f"calendar.{PREFIX}"):
            return []
        source = self.config().calendar(entity_id[len(f"calendar.{PREFIX}") :])
        if source is None:
            # Removed since a board named it: no events, as Home Assistant does
            # for a calendar it no longer has, never an error for the others.
            return []
        chunks = await self._feed_data(source, start, end)
        zone = _local_zone()
        out: list[dict[str, Any]] = []
        if source.by_account:
            # Read already as events (a wide window): those overlapping this one.
            for chunk in chunks:
                try:
                    found = json.loads(chunk)
                except ValueError:
                    continue
                out.extend(found)
            # What waits for the service is shown as it will be (marked waiting).
            out = calendar_writes.overlay(out, source.queue, zone)
            return [event for event in out if _overlaps(event, start, end)]
        for chunk in chunks:
            try:
                out.extend(
                    await asyncio.to_thread(
                        # A calendar that can be changed says which occurrence
                        # each event is: a change needs it.
                        lambda chunk=chunk: ics.parse_calendar(
                            chunk, start, end, zone, repeats=_writes(source)
                        )
                    )
                )
            except ics.FeedError as exc:
                feed = self._feeds.setdefault(source.id, ics.FeedCache())
                feed.error, feed.error_code = str(exc), exc.code
                log.info("calendar_feed_unreadable", calendar=source.id, code=exc.code)
        return out

    async def refresh_calendar(self, source: CalendarSource) -> None:
        """Read now and set the entity's state to the next event."""
        now = datetime.now(UTC)
        try:
            upcoming = await self.events(
                source.entity_id, now - timedelta(hours=12), now + timedelta(days=STATE_WINDOW_DAYS)
            )
        except HACommandError:
            return
        nxt = next((event for event in upcoming if not _ended(event)), None)
        self._put_calendar_state(source, nxt)

    def feed_status(self, calendar_id: str) -> dict[str, Any]:
        """How the calendar's last read went, with how many changes wait for
        Google or Microsoft (`waiting`) and when they are tried next (`retry_at`)."""
        source = self.config().calendar(calendar_id)
        queue = source.queue if source is not None else []
        waiting: dict[str, Any] = {
            "waiting": len(queue), "retry_at": queue[0].next_at if queue else None,
        }
        dropped = self.calendar_dropped.get(calendar_id, "")
        feed = self._feeds.get(calendar_id)
        if feed is None:
            return {"state": "pending", "fetched_at": None, "error": dropped, **waiting}
        if feed.error and not feed.data:
            state = "failed"
        elif feed.error:
            state = "stale"
        else:
            state = "ok" if feed.fetched_at else "pending"
        return {
            "state": state,
            "fetched_at": feed.fetched_at or None,
            "error": feed.error or dropped,
            "code": feed.error_code,
            **waiting,
        }

    def list_status(self, list_id: str) -> dict[str, Any]:
        """A linked list's sync, in a calendar feed's shape (`feed_status`),
        with how many changes are waiting for the service (`waiting`) and when
        they are tried next (`retry_at`)."""
        local_list = self.config().list_(list_id)
        queue = local_list.queue if local_list is not None else []
        waiting: dict[str, Any] = {
            "waiting": len(queue), "retry_at": queue[0].next_at if queue else None,
        }
        sync = self._list_sync.get(list_id)
        if sync is None:
            return {"state": "pending", "fetched_at": None, "error": "", "code": "", **waiting}
        if sync.get("error"):
            state = "stale" if sync.get("at") else "failed"
        else:
            state = "ok" if sync.get("at") else "pending"
        return {
            "state": state,
            "fetched_at": sync.get("at") or None,
            "error": sync.get("error", ""),
            "code": sync.get("code", ""),
            **waiting,
        }

    def forget_list_sync(self, list_id: str) -> None:
        self._list_sync.pop(list_id, None)

    def forget_feed(self, calendar_id: str) -> None:
        self._feeds.pop(calendar_id, None)
        self.calendar_dropped.pop(calendar_id, None)

    def read_again(self, calendar_id: str) -> None:
        """Read now, not when it is due, keeping the last good copy (and its
        lock) should this read fail: Read now never empties the screens."""
        feed = self._feeds.get(calendar_id)
        if feed is not None:
            feed.fetched_at = 0.0
            feed.error_at = 0.0

    # --- writing to a CalDAV calendar ----------------------------------------

    def dav_credentials(self, source: CalendarSource) -> tuple[str, str, str]:
        """(collection address, user name, app password) for a CalDAV calendar:
        its account's when it was found through one, else its own."""
        url = self.store.calendar_url(source.id)
        account = self.config().dav_account(source.account) if source.account else None
        if account is not None:
            return url, account.username, self.store.dav_password(account.id)
        return url, source.username, self.store.calendar_password(source.id)

    async def dav_collections(
        self, account: DavAccount, *, fresh: bool = False
    ) -> list[caldav.Collection]:
        """The account's calendars and task lists, asked for at most every few
        minutes (the admin lists them, then adds one: one discovery, not two)."""
        kept = self._dav_found.get(account.id)
        if kept is not None and not fresh and self._now() - kept[0] < DAV_FOUND_SECONDS:
            return kept[1]
        try:
            found = await caldav.discover(
                account.server, account.username, self.store.dav_password(account.id),
                transport=self._transport,
            )
        except ics.FeedError as exc:
            self.dav_errors[account.id] = str(exc)
            raise
        self.dav_errors.pop(account.id, None)
        self._dav_found[account.id] = (self._now(), found)
        return found

    def forget_dav(self, account_id: str) -> None:
        self.dav_errors.pop(account_id, None)
        self._dav_found.pop(account_id, None)

    def writes(self, source: CalendarSource) -> bool:
        """Whether Homeframe may change this calendar: a writable CalDAV one, or
        a writable one of an account signed in with changes allowed."""
        if source.by_account:
            return calendar_writes.writes(self, source)
        return _writes(source)

    async def write_event(self, what: str, payload: dict[str, Any]) -> None:
        """A new event ("create", or `calendar/event/create` with a repeat), or
        `calendar/event/update` / `.../delete`, on one of Homeframe's own
        calendars (standalone/caldav.py, standalone/calendar_writes.py)."""
        entity_id = str(payload.get("entity_id") or "")
        source = self.config().calendar(entity_id[len(f"calendar.{PREFIX}") :])
        if source is None:
            raise HACommandError("not_found", "That calendar is gone", command=what)
        if not self.writes(source):
            raise HACommandError(
                "not_supported", "That calendar is read-only in Homeframe", command=what
            )
        if source.by_account:
            await calendar_writes.write(self, source, what, payload, _local_zone())
            self.read_again(source.id)
            # As it is now: a change kept waiting is on it.
            await self.refresh_calendar(self.config().calendar(source.id) or source)
            return
        if what == "calendar/event/create":
            raise HACommandError(
                "not_supported",
                "This calendar takes repeating events in its own app: add it there, "
                "or add it here without repeating",
                command=what,
            )
        url, username, password = self.dav_credentials(source)
        uid = str(payload.get("uid") or "")
        occurrence = str(payload.get("recurrence_id") or "") or None
        zone = _local_zone()
        try:
            if what == "create":
                await caldav.create_event(
                    url, username, password, caldav.fields_from(payload.get("event") or {}),
                    transport=self._transport,
                )
            elif what == "calendar/event/update":
                await caldav.change_event(
                    url, username, password, uid, occurrence,
                    caldav.fields_from(payload.get("event") or {}),
                    zone=zone, transport=self._transport,
                )
            else:
                await caldav.delete_event(
                    url, username, password, uid, occurrence,
                    zone=zone, transport=self._transport,
                )
        except ics.FeedError as exc:
            log.info("calendar_write_failed", calendar=source.id, code=exc.code)
            raise HACommandError(exc.code, str(exc), command=what) from exc
        # Read again now: the screen that made the change shows it at once.
        self.read_again(source.id)
        await self.refresh_calendar(source)

    # --- calendars through a signed-in account ------------------------------

    async def access_token(self, account: CalendarAccount) -> str:
        """The account's access token, renewed from its refresh token when due."""
        kept = self.tokens.get(account.id)
        if kept:
            return kept
        lock = self._account_locks.setdefault(account.id, asyncio.Lock())
        async with lock:
            kept = self.tokens.get(account.id)
            if kept:
                return kept
            try:
                tokens = await accounts.refresh(
                    account.provider,
                    account.client_id,
                    self.store.account_secret(account.id, "refresh_token"),
                    client_secret=self.store.account_secret(account.id, "client_secret"),
                    tenant=account.tenant,
                    transport=self._transport,
                    # Only what the account signed in for: its to-do lists, changes.
                    **({"tasks": True} if account.tasks else {}),
                    **({"writes": True} if account.writes else {}),
                )
            except accounts.AccountError as exc:
                self.account_errors[account.id] = exc.code
                raise
            self.account_errors.pop(account.id, None)
            if tokens.refresh_token:
                # Microsoft hands out a new one each time; the old one stops working.
                self.store.set_account_secret(account.id, "refresh_token", tokens.refresh_token)
            self.tokens.put(account.id, tokens)
            return tokens.access_token

    async def account_events(
        self, source: CalendarSource, start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        account = self.config().account(source.account)
        if account is None:
            raise accounts.AccountError(
                "The account this calendar was read through is gone.", code="signed_out"
            )
        # A calendar that can be changed names each event by the provider's ids.
        ids = self.writes(source)
        token = await self.access_token(account)
        try:
            return await accounts.fetch_events(
                account.provider, token, source.remote_id, start, end, _local_zone(),
                ids=ids, transport=self._transport,
            )
        except accounts.AccountError as exc:
            if exc.code == "signed_out":
                # The access token was refused early: renew once and try again.
                self.tokens.forget(account.id)
                token = await self.access_token(account)
                return await accounts.fetch_events(
                    account.provider, token, source.remote_id, start, end, _local_zone(),
                    ids=ids, transport=self._transport,
                )
            raise

    def forget_account(self, account_id: str) -> None:
        self.tokens.forget(account_id)
        self.account_errors.pop(account_id, None)
        self._account_locks.pop(account_id, None)

    # --- weather ----------------------------------------------------------

    async def refresh_weather(self, *, force: bool = False) -> dict[str, Any] | None:
        place = self.config().weather
        if place is None:
            self._weather = None
            return None
        now = self._now()
        interval = max(
            place.refresh_minutes * 60,
            weather_providers.MIN_REFRESH.get(place.provider, 15 * 60),
        )
        if not force and self._weather is not None and now - self._weather_at < interval:
            return self._weather
        if (
            not force
            and now - self._weather_tried < WEATHER_RETRY_SECONDS
            and self._weather_tried > self._weather_at
        ):
            return self._weather
        self._weather_tried = now
        units = self.weather_units(place)
        chosen = await self._chosen_provider(place, units)
        try:
            if chosen is not None:
                self._weather = chosen
                self.weather_from = place.provider
            else:
                # Open-Meteo: the default, and what stands in for a chosen
                # service that failed (the admin says so: provider_error).
                raw = await (self._fetch_forecast or weather.fetch_forecast)(
                    place.latitude, place.longitude, units=units
                )
                self._weather = weather.build(raw, units=units, place=place.name)
                self.weather_from = "open_meteo"
            self._weather_at = now
            self.weather_error = ""
        except weather.WeatherError as exc:
            self.weather_error = str(exc)
            log.info("weather_failed", code=exc.code)
            return self._weather
        self._put_weather(place)
        return self._weather

    def _put_weather(self, place: WeatherSource) -> None:
        if self._weather is None:
            return
        attributes = dict(self._weather["state"]["attributes"])
        # Left to the language (#95): a screen in another language converts.
        attributes["units_follow_language"] = self.units_follow_language(place)
        attributes["rain_soon"] = self._weather.get("rain_soon")
        attributes["notices"] = self._weather.get("notices")
        # Official alerts in effect, most severe first; left out when there is none.
        attributes.pop("alerts", None)
        alerts = self.official_alerts()
        if alerts:
            attributes["alerts"] = alerts
        # DWD's UV index and heat stress for the place, when DWD is on (eu_alerts.py).
        attributes.pop("health_levels", None)
        levels = self.europe.levels.wire()
        if levels:
            attributes["health_levels"] = levels
        self._weather["state"]["attributes"] = attributes
        self._put(WEATHER_ENTITY, self._weather["state"]["state"], attributes)

    def official_alerts(self) -> list[dict[str, Any]]:
        """Every official alert in effect, as the screens get them, most severe
        first: those read directly (NWS, DWD, MeteoAlarm) and those read from
        Home Assistant. One that two sources give (the same id, or the same
        event ending at the same time) is shown once, as read directly."""
        from homeframe.standalone import ha_alerts

        if not self.ha_alerts and not self.europe.items:
            return self.alerts.wire()
        return ha_alerts.wire(ha_alerts.in_order(
            [*self.alerts.items, *self.europe.items, *self.ha_alerts],
            now=datetime.fromtimestamp(self._now(), UTC),
        ))

    def direct_alerts(self) -> list[dict[str, Any]]:
        """The official alerts Homeframe reads itself (NWS, DWD, MeteoAlarm), in
        effect, once each, most severe first: what the Home Assistant
        integration shows as its weather warnings sensors (#240). Never those
        read from Home Assistant, which has them already."""
        from homeframe.standalone import ha_alerts

        return ha_alerts.wire(ha_alerts.in_order(
            [*self.alerts.items, *self.europe.items],
            now=datetime.fromtimestamp(self._now(), UTC),
        ))

    def set_ha_alerts(
        self, items: list[dict[str, Any]], *, read: bool = True, unread: list[str] | None = None
    ) -> None:
        """What Home Assistant's alert entities say now (standalone/ha_alerts.py `Watch`)."""
        changed = items != self.ha_alerts
        self.ha_alerts = items
        self.ha_alerts_read = read
        self.ha_alerts_unread = list(unread or [])
        place = self.config().weather
        if changed and place is not None:
            self._put_weather(place)

    async def refresh_alerts(self) -> list[dict[str, Any]]:
        """The official alerts for the place (standalone/weather_alerts.py): read
        only with the National Weather Service chosen, alerts wanted, and a
        place it has answered for; else none, and nothing is asked. Then
        Europe's (standalone/eu_alerts.py), each only when turned on."""
        place = self.config().weather
        nws = self._providers.get("nws")
        wanted = (
            place is not None
            and place.provider == "nws"
            and place.alerts
            and bool(getattr(nws, "covers", lambda *_: False)(place.latitude, place.longitude))
        )
        before = (self.alerts.wire(), self.europe.dwd.wire(), self.europe.meteoalarm.wire(),
                  self.europe.levels.wire())
        if wanted:
            await self.alerts.refresh(
                place.latitude, place.longitude, now=self._now(), transport=self._transport
            )
        else:
            self.alerts.clear()
        # Europe's own (eu_alerts.py): each source only when turned on and covering the place.
        try:
            await self.europe.refresh(
                place, now=self._now(), language=str(getattr(self._appearance(), "locale", "en")),
                transport=self._transport,
            )
        except Exception:  # noqa: BLE001 - one source's odd answer must not stop the loop
            log.exception("eu_weather_alerts_broken")
        after = (self.alerts.wire(), self.europe.dwd.wire(), self.europe.meteoalarm.wire(),
                 self.europe.levels.wire())
        if place is not None and after != before:
            self._put_weather(place)
        return [*self.alerts.items, *self.europe.items]

    def provider(self, provider_id: str) -> weather_providers.Provider | None:
        if provider_id not in self._providers:
            made = weather_providers.make(provider_id)
            if made is None:
                return None
            self._providers[provider_id] = made
        return self._providers[provider_id]

    async def _chosen_provider(self, place: WeatherSource, units: str) -> dict[str, Any] | None:
        """The chosen service's forecast; None for Open-Meteo, or when it failed."""
        provider = self.provider(place.provider) if place.provider != "open_meteo" else None
        if provider is None:
            self.provider_error = self.provider_error_code = ""
            return None
        try:
            built = await provider.fetch(
                place.latitude,
                place.longitude,
                units=units,
                place=place.name,
                timezone=place.timezone,
                key=self.store.weather_key(place.provider),
                transport=self._transport,
            )
        except weather.WeatherError as exc:
            self.provider_error = str(exc)
            self.provider_error_code = exc.code
            log.info("weather_provider_failed", provider=place.provider, code=exc.code)
            return None
        except Exception:  # noqa: BLE001 - a service's odd answer: Open-Meteo stands in
            self.provider_error = f"{provider.name}'s answer could not be read."
            self.provider_error_code = "unreadable"
            log.exception("weather_provider_broken", provider=place.provider)
            return None
        self.provider_error = self.provider_error_code = ""
        return built

    async def forecast(self, kind: str) -> list[dict[str, Any]]:
        data = await self.refresh_weather()
        if data is None:
            return []
        if kind != "hourly":
            return list(data.get("daily") or [])
        # The cached hours from now on (the last read may be half an hour old).
        cutoff = datetime.now(UTC) - timedelta(hours=1)
        hours = data.get("hourly") or []
        return [h for h in hours if _parse_dt(h.get("datetime"), cutoff) > cutoff]

    def weather_now(self) -> dict[str, Any] | None:
        return self._weather

    def forget_weather(self) -> None:
        self.provider_error = self.provider_error_code = ""
        self.weather_from = ""
        self._weather = None
        self._weather_at = 0.0
        self._weather_tried = 0.0
        self.alerts.clear()

    # --- lists ------------------------------------------------------------

    async def _todo(self, service: str, data: dict[str, Any], targets: list[str]) -> dict[str, Any]:
        list_ids = [t[len(f"todo.{PREFIX}") :] for t in targets if t.startswith(f"todo.{PREFIX}")]
        if service == "get_items":
            config = self.config()
            response = {}
            for list_id in list_ids:
                local_list = config.list_(list_id)
                if local_list is None:
                    raise HACommandError("not_found", f"No list {list_id}", command="call_service")
                wanted = data.get("status")
                wanted = [wanted] if isinstance(wanted, str) else wanted
                # A sub-task names its parent by the parent's uid here (#239).
                uid_of = {item.remote_id: item.uid for item in local_list.items
                          if item.remote_id}
                uid_of.update({item.uid: item.uid for item in local_list.items})
                # Changed here, not yet in its task manager: "waiting to sync".
                waiting = {q.uid for q in local_list.queue if q.op != "delete"}
                response[local_list.entity_id] = {
                    "items": [
                        {"uid": item.uid, "summary": item.summary, "status": item.status,
                         **item.extras(),
                         **({"parent": uid_of[item.parent]}
                            if item.parent in uid_of and item.parent != item.uid else {}),
                         **({"waiting": True} if item.uid in waiting else {})}
                        for item in local_list.items
                        if not wanted or item.status in wanted
                    ]
                }
            return {"response": response}
        for list_id in list_ids:
            linked = self.config().list_(list_id)
            try:
                if linked is not None and linked.source:
                    # Kept in a task manager too: changed there first (standalone/tasks.py).
                    await tasks.change(self, linked, service, data, zone=_local_zone())
                elif linked is not None:
                    details = tasks.asked(linked, service, data, _local_zone())
                    self.change_list(list_id, service, data, details=details)
                else:
                    self.change_list(list_id, service, data)
            except ics.FeedError as exc:
                raise HACommandError(exc.code, str(exc), command="call_service") from exc
        return {"response": {}}

    def change_list(
        self, list_id: str, service: str, data: dict[str, Any], *, by: str = "",
        remote_ids: dict[str, str] | None = None, details: dict[str, str] | None = None,
        new_uid: str = "", queue: list[QueuedChange] | None = None,
        cancel: set[str] | None = None,
    ) -> LocalList:
        """One `todo.*` change to Homeframe's copy of a list. `remote_ids`: for
        a linked list, the ids its service gave ("new" for an added item, an
        item's uid for one sent up just now); `details`: the due date,
        priority and parent asked for (`tasks.asked`); `queue` / `cancel`: what
        waits for the service, written with the change (standalone/tasks.py)."""
        changed: dict[str, LocalList] = {}
        remote_ids = remote_ids or {}
        details = details or {}

        def put_details(local_list: LocalList, item: ListItem) -> None:
            for key in ("due", "priority"):
                if key in details:
                    setattr(item, key, details[key])
            if "parent" in details:
                # A linked list keeps the service's id of the parent once it has one.
                parent = next((i for i in local_list.items if i.uid == details["parent"]),
                              None)
                item.parent = (parent.remote_id or parent.uid) if (
                    parent is not None and local_list.source) else details["parent"]

        def apply(config: StandaloneConfig) -> None:
            local_list = config.list_(list_id)
            if local_list is None:
                raise HACommandError("not_found", f"No list {list_id}", command="call_service")
            now = self._now()
            # Tidy: ticked-off items older than a week go.
            local_list.items = [
                i
                for i in local_list.items
                if i.status != "completed" or not i.done_at or now - i.done_at < DONE_KEEP_SECONDS
            ]
            if service == "add_item":
                summary = str(data.get("item") or "").strip()[:255]
                if not summary:
                    raise HACommandError(
                        "invalid_format", "An item needs some words", command="call_service"
                    )
                if len(local_list.items) >= 500:
                    raise HACommandError(
                        "invalid_format", "That list is full", command="call_service"
                    )
                item = ListItem(
                    uid=new_uid or uuid.uuid4().hex[:12], summary=summary, by=by, added=now,
                    remote_id=remote_ids.get("new", ""),
                )
                put_details(local_list, item)
                local_list.items.append(item)
            elif service == "update_item":
                item = _find(local_list, data.get("item"))
                if item.uid in remote_ids:
                    item.remote_id = remote_ids[item.uid]
                put_details(local_list, item)
                if data.get("rename"):
                    item.summary = str(data["rename"]).strip()[:255] or item.summary
                status = data.get("status")
                if status in ("needs_action", "completed"):
                    item.status = status
                    item.done_at = now if status == "completed" else 0.0
            elif service == "remove_item":
                names = data.get("item")
                names = names if isinstance(names, list) else [names]
                drop = {_find(local_list, name).uid for name in names}
                local_list.items = [i for i in local_list.items if i.uid not in drop]
            elif service == "remove_completed_items":
                local_list.items = [i for i in local_list.items if i.status != "completed"]
            else:
                raise HACommandError(
                    "not_supported", f"todo.{service} is not supported", command="call_service"
                )
            if queue or cancel:
                tasks.enqueue(local_list, queue or [], cancel or set())
            changed["list"] = local_list

        self.store.update(apply)
        self._put_list_state(changed["list"])
        return changed["list"]

    def move_item(self, list_id: str, uid: str, previous_uid: object = None) -> LocalList:
        """An item moved to just after `previous_uid` (to the top without one),
        as Home Assistant's `todo/item/move`. A list kept in a task manager
        keeps that app's order: refused."""
        changed: dict[str, LocalList] = {}

        def apply(config: StandaloneConfig) -> None:
            local_list = config.list_(list_id)
            if local_list is None:
                raise HACommandError("not_found", f"No list {list_id}", command="todo/item/move")
            if local_list.source:
                raise HACommandError("not_supported", "This list keeps its own order",
                                     command="todo/item/move")
            item = next((i for i in local_list.items if i.uid == uid), None)
            if item is None:
                raise HACommandError("not_found", "No such item", command="todo/item/move")
            rest = [i for i in local_list.items if i.uid != uid]
            place = 0
            if previous_uid:
                place = next((n + 1 for n, i in enumerate(rest) if i.uid == previous_uid), -1)
                if place < 0:
                    raise HACommandError("not_found", "No such item", command="todo/item/move")
            rest.insert(place, item)
            local_list.items = rest
            changed["list"] = local_list

        self.store.update(apply)
        self._put_list_state(changed["list"])
        return changed["list"]

    # --- the refresh loop ---------------------------------------------------

    async def start(self) -> None:
        self.rebuild_states()
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="standalone-sources")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    def poke(self) -> None:
        """Something changed: refresh now rather than at the next tick."""
        self._wake.set()

    async def sources_changed(self) -> None:
        self.rebuild_states()
        self.poke()
        for callback in list(self._on_change):
            try:
                result = callback()
                if asyncio.iscoroutine(result):
                    await result
            except Exception:  # noqa: BLE001
                log.exception("standalone_change_callback_failed")

    async def tick(self) -> None:
        config = self.config()
        if config.weather is not None:
            await self.refresh_weather()
        await self.refresh_alerts()
        for source in config.calendars:
            if source.by_account and calendar_writes.due(self, source):
                if await calendar_writes.flush(self, source.id, _local_zone()):
                    source = self.config().calendar(source.id) or source
                    await self.refresh_calendar(source)
            feed = self._feeds.get(source.id)
            if feed is None or not feed.fresh(source.refresh_minutes * 60, self._now()):
                await self.refresh_calendar(source)
        for local_list in config.lists:
            if tasks.due(self, local_list):
                await tasks.sync(self, local_list.id)
        for callback in list(self._on_tick):
            try:
                result = callback()
                if asyncio.iscoroutine(result):
                    await result
            except Exception:  # noqa: BLE001 - one service must not stop the loop
                log.exception("standalone_tick_callback_failed")

    async def _run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the loop must outlive one bad feed
                log.exception("standalone_tick_failed")
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), TICK_SECONDS)


def _overlaps(event: dict[str, Any], start: datetime, end: datetime) -> bool:
    first = _bound(event.get("start"), end=False)
    last = _bound(event.get("end"), end=True) or first
    if first is None:
        return False
    return first < end and (last > start or (last == first and first >= start))


def _find(local_list: LocalList, name: Any) -> ListItem:
    """An item by uid, else by its words (Home Assistant's todo services take either)."""
    key = str(name or "").strip()
    for item in local_list.items:
        if item.uid == key:
            return item
    for item in local_list.items:
        if item.summary.strip().lower() == key.lower():
            return item
    raise HACommandError(
        "not_found", f"No item {key!r} on {local_list.name}", command="call_service"
    )
