"""The local sources, answering as if they were Home Assistant entities.

Every reader of calendars, weather and lists in Homeframe (the screens' window,
the morning brief, the trip countdown, e-ink, the TVs, the admin's pickers)
asks Home Assistant through one client (`ha/client.py`). Rather than teach each
of them a second source, the household's own calendars, weather and lists are
*entities* of their own, answered here before anything reaches Home
Assistant:

    calendar.homeframe_<id>    an ICS feed or CalDAV calendar (standalone/ics.py), or a
                               Google or Microsoft 365 calendar (standalone/accounts.py)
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

from homeframe.core.locale import weather_units, weather_units_follow_language
from homeframe.core.logging import get_logger
from homeframe.ha.errors import HACommandError
from homeframe.ha.local import NOT_LOCAL, is_local
from homeframe.models.appearance import Appearance
from homeframe.standalone import accounts, ics, weather, weather_providers
from homeframe.standalone.model import (
    PREFIX,
    WEATHER_ENTITY,
    CalendarAccount,
    CalendarSource,
    ListItem,
    LocalList,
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
#: How far ahead a calendar is read when its next event is worked out.
STATE_WINDOW_DAYS = 14
#: A failed weather read is tried again after this, not at the full interval.
WEATHER_RETRY_SECONDS = 120.0
#: A calendar link that failed is not asked again for this long.
FEED_RETRY_SECONDS = 60.0
#: How often the loop looks at what needs refreshing.
TICK_SECONDS = 60.0
#: A list keeps ticked-off items this long before tidying them away.
DONE_KEEP_SECONDS = 7 * 24 * 3600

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
        # The accounts' access tokens (memory only) and the sign-ins under way.
        self._transport = transport
        self.tokens = accounts.AccessTokens()
        self.signins: dict[str, dict[str, Any]] = {}
        self._account_locks: dict[str, asyncio.Lock] = {}
        #: Why an account's last token renewal failed ("" when it did not).
        self.account_errors: dict[str, str] = {}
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
            "supported_features": 0,
        }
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
        self._put(
            local_list.entity_id,
            str(open_items),
            {
                "friendly_name": local_list.name,
                "supported_features": TODO_FEATURES,
                "kind": local_list.kind,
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
            "calendar": {"get_events": {}},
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
                    data = await (self._fetch_caldav or ics.fetch_caldav)(
                        self.store.calendar_url(source.id),
                        source.username,
                        self.store.calendar_password(source.id),
                        wide_start,
                        wide_end,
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
                out.extend(
                    event
                    for event in found
                    if _overlaps(event, start, end)
                )
            return out
        for chunk in chunks:
            try:
                out.extend(await asyncio.to_thread(ics.parse_calendar, chunk, start, end, zone))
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
        feed = self._feeds.get(calendar_id)
        if feed is None:
            return {"state": "pending", "fetched_at": None, "error": ""}
        if feed.error and not feed.data:
            state = "failed"
        elif feed.error:
            state = "stale"
        else:
            state = "ok" if feed.fetched_at else "pending"
        return {
            "state": state,
            "fetched_at": feed.fetched_at or None,
            "error": feed.error,
            "code": feed.error_code,
        }

    def forget_feed(self, calendar_id: str) -> None:
        self._feeds.pop(calendar_id, None)

    def read_again(self, calendar_id: str) -> None:
        """Read now, not when it is due, keeping the last good copy (and its
        lock) should this read fail: Read now never empties the screens."""
        feed = self._feeds.get(calendar_id)
        if feed is not None:
            feed.fetched_at = 0.0
            feed.error_at = 0.0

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
        token = await self.access_token(account)
        try:
            return await accounts.fetch_events(
                account.provider, token, source.remote_id, start, end, _local_zone(),
                transport=self._transport,
            )
        except accounts.AccountError as exc:
            if exc.code == "signed_out":
                # The access token was refused early: renew once and try again.
                self.tokens.forget(account.id)
                token = await self.access_token(account)
                return await accounts.fetch_events(
                    account.provider, token, source.remote_id, start, end, _local_zone(),
                    transport=self._transport,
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
        attributes = dict(self._weather["state"]["attributes"])
        # Left to the language (#95): a screen in another language converts.
        attributes["units_follow_language"] = self.units_follow_language(place)
        attributes["rain_soon"] = self._weather.get("rain_soon")
        attributes["notices"] = self._weather.get("notices")
        self._weather["state"]["attributes"] = attributes
        self._put(WEATHER_ENTITY, self._weather["state"]["state"], attributes)
        return self._weather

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
                response[local_list.entity_id] = {
                    "items": [
                        {"uid": item.uid, "summary": item.summary, "status": item.status}
                        for item in local_list.items
                        if not wanted or item.status in wanted
                    ]
                }
            return {"response": response}
        for list_id in list_ids:
            self.change_list(list_id, service, data)
        return {"response": {}}

    def change_list(
        self, list_id: str, service: str, data: dict[str, Any], *, by: str = ""
    ) -> LocalList:
        changed: dict[str, LocalList] = {}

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
                local_list.items.append(
                    ListItem(uid=uuid.uuid4().hex[:12], summary=summary, by=by, added=now)
                )
            elif service == "update_item":
                item = _find(local_list, data.get("item"))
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
        for source in config.calendars:
            feed = self._feeds.get(source.id)
            if feed is None or not feed.fresh(source.refresh_minutes * 60, self._now()):
                await self.refresh_calendar(source)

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
