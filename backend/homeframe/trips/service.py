"""The trip countdown's one provider: every screen asks here.

The household's travel calendars (`Appearance.trip_calendars`) are read from
Home Assistant every half hour, and again at local midnight (when every
countdown's words change) and whenever the settings do (`invalidate`). The
trips are worked out from the last read each time they are asked for, so a
rename or a calendar taken off the list shows at once.

- `next()`: the line every screen shows, as `trips.model.summary` shapes it,
  or None. The wall's glance (`GET /api/trips/next`), the TVs' bundle
  (tv/tv_api.py), the morning brief and the e-ink face all read it.
- `upcoming()`: the trips within the horizon, for the admin's list.
- `on_change(listener)`: called after a read or a new day changes the line,
  so a TV is pushed its new config rather than waiting for one.

A calendar that will not answer keeps the last good read: a countdown that
was right half an hour ago still is.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

from homeframe.core.calendar_filter import shown
from homeframe.core.calendar_read import get_events
from homeframe.core.logging import get_logger
from homeframe.core.timezone import start_of_day
from homeframe.ha.errors import HAError, HANotConnected
from homeframe.trips import model

log = get_logger(__name__)


def _why_unread(exc: BaseException) -> str:
    """A sentence for the admin on why the trip calendars were not read."""
    if isinstance(exc, TimeoutError):
        return "Home Assistant took too long to answer"
    if isinstance(exc, HANotConnected):
        return "Home Assistant is not connected"
    if isinstance(exc, HAError):
        return "Home Assistant could not read the trip calendars"
    return "The trip calendars could not be read"

#: How often the calendars are read again.
REFRESH_SECONDS = 30 * 60
#: After a read fails, how long a screen's ask waits before trying again.
RETRY_SECONDS = 60.0
#: How far back a read reaches, so a trip under way is seen whole ("day 9 of 15").
LOOKBACK_DAYS = 45
#: How far past the horizon a read reaches, so a trip starting near it is seen whole.
OVERRUN_DAYS = 45
#: How long a screen waits for a read before going without the countdown.
READ_TIMEOUT = 10.0

Fetch = Callable[[list[str], datetime, datetime], Awaitable[list[dict[str, Any]]]]
Listener = Callable[[], Awaitable[None]]


class TripService:
    def __init__(
        self,
        ctx: Any,
        *,
        fetch: Fetch | None = None,
        now: Callable[[], datetime] | None = None,
        zone: tzinfo | None = None,
    ) -> None:
        self._ctx = ctx
        self._fetch = fetch or (lambda cals, start, end: get_events(ctx.ha, cals, start, end))
        self._now = now or (lambda: datetime.now().astimezone())
        # None: the server's local time, daylight saving included.
        self._zone = zone
        self._events: list[dict[str, Any]] = []
        # What the last read covered: (calendars, horizon) and when.
        self._read_for: tuple[tuple[str, ...], int] | None = None
        self._read_at = 0.0
        self._tried_at = 0.0
        self.error: str | None = None
        self._lock = asyncio.Lock()
        self._listeners: list[Listener] = []
        self._said: str | None = None
        self._task: asyncio.Task | None = None
        self._wake: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    # --- settings ----------------------------------------------------------------

    def _settings(self) -> tuple[list[str], int, dict[str, str], list[str]]:
        try:
            a = self._ctx.appearance.get()
            return (list(a.trip_calendars), int(a.trip_horizon_days), dict(a.trip_names),
                    list(a.calendar_hide))
        except Exception:  # noqa: BLE001 - no settings is no countdown
            return [], 120, {}, []

    # --- reading -------------------------------------------------------------------

    def _fresh(self) -> bool:
        calendars, horizon, _, _ = self._settings()
        if self._read_for != (tuple(calendars), horizon):
            return False
        return time.monotonic() - self._read_at < REFRESH_SECONDS

    async def refresh(self) -> None:
        """Read the travel calendars now."""
        async with self._lock:
            calendars, horizon, _, _ = self._settings()
            self._tried_at = time.monotonic()
            if not calendars:
                self._events, self.error = [], None
                self._read_for, self._read_at = ((), horizon), time.monotonic()
                return
            today = start_of_day(self._now())
            try:
                events = await asyncio.wait_for(
                    self._fetch(
                        calendars,
                        today - timedelta(days=LOOKBACK_DAYS),
                        today + timedelta(days=horizon + OVERRUN_DAYS),
                    ),
                    READ_TIMEOUT,
                )
            except Exception as exc:  # noqa: BLE001 - keep the last good read
                # The admin reads `error`; the exception's own text (a library's,
                # with addresses in it) goes to the log only.
                self.error = _why_unread(exc)
                log.info("trips_read_failed", error=str(exc) or type(exc).__name__)
                return
            self._events, self.error = list(events), None
            self._read_for, self._read_at = (tuple(calendars), horizon), time.monotonic()
            log.debug("trips_read", calendars=calendars, events=len(self._events))

    async def ensure_fresh(self) -> None:
        if self._fresh() or time.monotonic() - self._tried_at < RETRY_SECONDS and self._read_for:
            return
        await self.refresh()

    # --- the trips -------------------------------------------------------------------

    def _today(self) -> date:
        now = self._now()
        return (now.astimezone(self._zone) if self._zone is not None else now.astimezone()).date()

    def trips(self) -> list[model.Trip]:
        """Every trip in the last read, named, soonest first."""
        calendars, _, names, hide = self._settings()
        events = [
            e for e in self._events
            if e.get("calendar") in calendars and shown(e, hide)
        ]
        return model.group(model.events_of(events, self._zone), names=names)

    def upcoming(self) -> list[model.Trip]:
        _, horizon, _, _ = self._settings()
        return model.upcoming(self.trips(), self._today(), horizon)

    def current(self) -> dict[str, Any] | None:
        """The countdown from the last read, without reading: `next()` for a caller
        that cannot wait (and the listeners' check)."""
        _, horizon, _, _ = self._settings()
        today = self._today()
        trip = model.next_trip(self.trips(), today, horizon)
        return model.summary(trip, today) if trip else None

    async def next(self) -> dict[str, Any] | None:
        """The countdown every screen shows: `{"text": "Vietnam in 4 days", ...}` or None."""
        try:
            await self.ensure_fresh()
        except Exception as exc:  # noqa: BLE001 - the last read still answers
            log.info("trips_refresh_failed", error=str(exc))
        return self.current()

    # --- telling the screens -----------------------------------------------------------

    def on_change(self, listener: Listener) -> None:
        self._listeners.append(listener)

    async def _tell_if_changed(self) -> None:
        said = (self.current() or {}).get("text")
        if said == self._said:
            return
        self._said = said
        for listener in list(self._listeners):
            try:
                await listener()
            except Exception as exc:  # noqa: BLE001 - one screen's failure is not the rest's
                log.info("trips_listener_failed", error=str(exc))

    def invalidate(self) -> None:
        """The settings changed: read again now. Safe from any thread."""
        self._read_for = None
        if self._loop is not None and self._wake is not None:
            self._loop.call_soon_threadsafe(self._wake.set)

    # --- the loop ------------------------------------------------------------------------

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._wake = asyncio.Event()
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def _seconds_to_wait(self) -> float:
        now = self._now()
        midnight = (start_of_day(now, 1) - now).total_seconds() + 5
        return max(5.0, min(float(REFRESH_SECONDS), midnight))

    async def _run(self) -> None:
        assert self._wake is not None
        while True:
            try:
                await self.refresh()
                await self._tell_if_changed()
            except Exception:  # noqa: BLE001 - the loop must not die
                log.exception("trips_tick_failed")
            try:
                await asyncio.wait_for(self._wake.wait(), self._seconds_to_wait())
            except TimeoutError:
                pass
            self._wake.clear()


def trips_of(ctx: Any) -> TripService:
    """The one provider per context, made on first use (no wiring in AppContext)."""
    service = getattr(ctx, "_trips", None)
    if service is None:
        service = TripService(ctx)
        ctx._trips = service  # noqa: SLF001
    return service
