"""The Fully bridge — what the screen agent is for a Pi, run from this side.

A Pi panel has an agent that reports in and executes directives. An Android
tablet running Fully Kiosk has neither, so this bridge stands in for the agent
*on the server*:

- **Directives.** It subscribes to the directive bus as the `agent` kind for
  every Fully panel, so everything that already drives a Pi's screen — the
  screen scheduler's transitions, MQTT commands from Home Assistant, context
  rules — drives a tablet identically, translated into Fully REST calls. No
  caller changes, no second policy path.
- **Heartbeat.** It polls `getDeviceInfo` on the agents' heartbeat cadence and
  records `last_seen`/health through the same `record_heartbeat` the agents
  use, so `is_online`, the admin pill, and MQTT availability all mean the same
  thing for both kinds.
- **Health, in the device's own words.** The same poll records what the tablet
  said about itself — name, Fully version, battery, screen, whether our page is
  on the glass — as `Panel.fully_health`. A tablet cannot report frames, memory
  or a DevTools port, and leaving the agent's fields null made every healthy
  tablet look dead in the admin. What a device can be asked, it is asked; what
  it cannot say stays `None`, which is a third answer.
- **Reconciliation.** Directives are fire-and-forget (a directive is never
  required to be delivered), and a tablet that was rebooting when one passed
  would stay wrong until the next transition. So each poll also re-derives the
  panel's desired screen state from `ScreenScheduler.desired_state` — the one
  decision function — and fixes only what the device reports differently.
- **Start-URL durability.** The kiosk URL (`/panel?token=…`) is pushed as
  Fully's startURL setting and re-asserted if the device reports having
  wandered — the ENDPOINT-CONTRACT.md rule that the boot URL must not decide
  anything, enforced from the only side that can reach an Android tablet.

The admin password and the kiosk URL live in the encrypted secret store (the
URL embeds the device token, which the panel record deliberately only hashes).
Neither ever appears in a log line or an API response.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

from homeframe.core.logging import get_logger
from homeframe.fully.client import (
    FullyClient,
    FullyError,
    app_in_foreground,
    app_version,
    battery_level,
    fully_to_percent,
    is_plugged_in,
    page_matches,
    percent_to_fully,
    screen_is_on,
)
from homeframe.models.panel import (
    HEARTBEAT_INTERVAL_SECONDS,
    FullyDeviceHealth,
    Panel,
    utcnow_iso,
)

log = get_logger(__name__)

# How far an unreachable device's polls back off, in poll intervals: 1, 2, 4 …
# capped. Twenty intervals is ten minutes at the 30s heartbeat cadence — long
# enough to stop a tablet in a drawer dominating the log, short enough that a
# tablet plugged back in is found within minutes.
UNREACHABLE_BACKOFF_CAP_INTERVALS = 20
# Even a dead device's record moves occasionally: every Nth failed poll still
# bumps `reported_at`, so the admin's "as of" timestamp does not freeze at the
# moment the tablet died.
UNREACHABLE_RECORD_EVERY = 10


def password_key(panel_id: str) -> str:
    return f"fully.{panel_id}.password"


def start_url_key(panel_id: str) -> str:
    return f"fully.{panel_id}.start_url"


def _same_origin(a: str, b: str) -> bool:
    """Same scheme and host:port. Path and query are deliberately ignored —
    our runtime moves between `/panel?token=…` and `/dashboards/<id>` by
    design, and the token must never end up in a comparison that gets logged."""
    left, right = urlsplit(a), urlsplit(b)
    return (left.scheme, left.netloc) == (right.scheme, right.netloc)


class FullyBridge:
    def __init__(
        self,
        panels,
        secrets,
        directives,
        screens,
        mqtt,
        *,
        client_factory: Callable[[str, str], FullyClient] = FullyClient,
    ) -> None:
        self._panels = panels
        self._secrets = secrets
        self._directives = directives
        self._screens = screens
        self._mqtt = mqtt
        self._client_factory = client_factory
        # Directive handlers put work here; one worker performs the HTTP calls.
        # The bus is synchronous and the calls are not, and a slow tablet must
        # not stall the request handler that emitted the directive.
        self._queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue(maxsize=256)
        self._unsubscribes: dict[str, Callable[[], None]] = {}
        # Panels we dimmed, so leaving `dim` restores a readable backlight
        # instead of stranding the tablet at 12% forever.
        self._dimmed: set[str] = set()
        # panel id → the backlight percent the device wore before `dim` took
        # it, so the restore returns to the level a person (or an HA
        # automation) chose rather than a hardcoded 100.
        self._day_brightness: dict[str, int] = {}
        # panel id → consecutive failed polls, and how many ticks it sits out
        # before the next attempt. The Living Room tablet went in a drawer and
        # was polled — and warned about — every 33s for seven days, 18,282
        # lines that were 74% of the entire log; a device that has stopped
        # answering backs off instead.
        self._failures: dict[str, int] = {}
        self._skip_ticks: dict[str, int] = {}
        # Panels whose last *directive* failed, so the worker's first failure
        # in an outage is a warning and the rest are debug — the poll has its
        # own counter above, but a screen transition can land before the
        # next poll has noticed the tablet is gone.
        self._directive_failed: set[str] = set()
        # Panels whose OS-level sleep has been turned off this process.
        self._sleep_disabled: set[str] = set()
        # Tablets being switched to the Homeframe app (panels/android.py):
        # the app is on the glass, and the poll's "bring Fully back to the
        # front" would fight it until its first report makes the panel an
        # agent. In memory: a restart mid-switch polls Fully again, which is
        # the safe direction if the app never came up.
        self._paused: set[str] = set()
        self._poll_task: asyncio.Task | None = None
        self._worker_task: asyncio.Task | None = None

    # --- lifecycle ----------------------------------------------------------

    async def start(self, *, interval: float = HEARTBEAT_INTERVAL_SECONDS) -> None:
        """Watch every registered Fully panel and start the poll loop.

        With no Fully devices registered this is a subscription pass over an
        empty list and a timer that finds nothing to do — a household with only
        Pi panels pays nothing for this feature existing.
        """
        for panel in self._panels.list():
            if panel.kind == "fully":
                self.watch(panel.id)
        loop = asyncio.get_running_loop()
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = loop.create_task(self._worker())
        if self._poll_task is None or self._poll_task.done():
            self._poll_task = loop.create_task(self._poll_loop(interval))

    async def stop(self) -> None:
        for task in (self._poll_task, self._worker_task):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        self._poll_task = None
        self._worker_task = None
        for unsubscribe in list(self._unsubscribes.values()):
            unsubscribe()
        self._unsubscribes.clear()

    def watch(self, panel_id: str) -> None:
        """Stand in as this panel's `agent` on the directive bus."""
        if panel_id in self._unsubscribes:
            return

        def on_directive(directive: dict[str, Any]) -> None:
            try:
                self._queue.put_nowait((panel_id, directive))
            except asyncio.QueueFull:
                # Same call as the agent socket: the newest command is the
                # truth, replaying a backlog would flicker the tablet.
                with contextlib.suppress(asyncio.QueueEmpty, asyncio.QueueFull):
                    self._queue.get_nowait()
                    self._queue.put_nowait((panel_id, directive))

        self._unsubscribes[panel_id] = self._directives.subscribe(
            panel_id, on_directive, kind="agent"
        )

    def unwatch(self, panel_id: str) -> None:
        """Stop standing in as this panel's agent, keeping its secrets.

        For a tablet that now runs the Homeframe app (`kind` became `agent`):
        the app is its agent, and two subscribers of the agent kind would
        each take every directive. The password and start URL stay, so
        switching back to Fully needs nothing re-typed.
        """
        unsubscribe = self._unsubscribes.pop(panel_id, None)
        if unsubscribe is not None:
            unsubscribe()
        self._paused.discard(panel_id)
        self._failures.pop(panel_id, None)
        self._skip_ticks.pop(panel_id, None)
        self._directive_failed.discard(panel_id)

    def pause(self, panel_id: str) -> None:
        """Leave this tablet alone while it is switched to the Homeframe app."""
        self._paused.add(panel_id)

    def resume(self, panel_id: str) -> None:
        self._paused.discard(panel_id)

    def remove(self, panel_id: str) -> None:
        """Forget a deleted device: unsubscribe and shred its secrets."""
        unsubscribe = self._unsubscribes.pop(panel_id, None)
        if unsubscribe is not None:
            unsubscribe()
        self._dimmed.discard(panel_id)
        self._day_brightness.pop(panel_id, None)
        self._failures.pop(panel_id, None)
        self._skip_ticks.pop(panel_id, None)
        self._directive_failed.discard(panel_id)
        self._secrets.delete(password_key(panel_id))
        self._secrets.delete(start_url_key(panel_id))

    # --- plumbing -----------------------------------------------------------

    def client_for(self, panel: Panel) -> FullyClient | None:
        if panel.kind != "fully" or not panel.fully_host:
            return None
        password = self._secrets.get(password_key(panel.id))
        if password is None:
            # A record without its secret is a half-registered device; say so
            # once per poll rather than failing silently forever.
            log.warning("fully_password_missing", panel=panel.id)
            return None
        try:
            return self._client_factory(panel.fully_host, password)
        except FullyError:
            # A stored address from before addresses were checked, that is not
            # only a host and port: never asked; re-adding the tablet fixes it.
            log.warning("fully_address_refused", panel=panel.id)
            return None

    def store_credentials(self, panel_id: str, *, password: str, start_url: str) -> None:
        self._secrets.set(password_key(panel_id), password)
        self._secrets.set(start_url_key(panel_id), start_url)

    def store_start_url(self, panel_id: str, start_url: str) -> None:
        """Token rotation: the kiosk URL changed, the password did not."""
        self._secrets.set(start_url_key(panel_id), start_url)

    def store_password(self, panel_id: str, password: str) -> None:
        """The tablet's admin password changed; the record did not."""
        self._secrets.set(password_key(panel_id), password)

    def start_url_for(self, panel_id: str) -> str | None:
        return self._secrets.get(start_url_key(panel_id))

    async def configure_device(self, panel: Panel) -> None:
        """Point a device at its kiosk URL — registration and token rotation.

        Raises FullyError so the caller can tell the operator the record exists
        but the tablet was not reached; the poll loop keeps retrying the URL
        assertion afterwards, so a tablet that was off during registration
        converges once it answers.
        """
        client = self.client_for(panel)
        url = self.start_url_for(panel.id)
        if client is None or url is None:
            raise FullyError("Device is not fully registered (no host or password stored)")
        await client.set_start_url(url)
        await client.load_start_url()
        await client.to_foreground()

    # --- directives → REST --------------------------------------------------

    async def _worker(self) -> None:
        while True:
            panel_id, directive = await self._queue.get()
            try:
                reached = await self._execute(panel_id, directive)
            except FullyError as exc:
                # Every directive is still attempted — `navigate` and `reload`
                # are never reconciled by the poll, so skipping them while the
                # tablet is "known dead" would lose a publish for good. Only
                # the *log* has episode discipline: the tablet in the drawer
                # was one warning per scheduled transition for six days.
                known_dead = bool(self._failures.get(panel_id)) or (
                    panel_id in self._directive_failed
                )
                say = log.debug if known_dead else log.warning
                say(
                    "fully_directive_failed",
                    panel=panel_id,
                    directive=directive.get("type"),
                    error=str(exc),
                )
                self._directive_failed.add(panel_id)
                continue
            except Exception:  # noqa: BLE001 — one bad call must not kill the worker
                log.exception("fully_directive_crashed", panel=panel_id)
                continue
            if not reached:
                continue
            self._directive_failed.discard(panel_id)
            failed = self._failures.pop(panel_id, 0)
            if failed:
                # A directive answered: the tablet is back, and the poll need
                # not sit out the rest of its backoff to learn so.
                self._skip_ticks.pop(panel_id, None)
                log.warning(
                    "fully_reachable_again",
                    panel=panel_id,
                    failed_polls=failed,
                    via="directive",
                )

    async def _execute(self, panel_id: str, directive: dict[str, Any]) -> bool:
        """Perform one directive. True only when the tablet answered a call."""
        panel = self._panels.get(panel_id)
        if panel is None or panel_id in self._paused:
            return False
        client = self.client_for(panel)
        if client is None:
            return False

        kind = directive.get("type")
        if kind == "screen_power":
            if directive.get("on"):
                await client.screen_on()
            else:
                await client.screen_off()
        elif kind == "brightness":
            await client.set_screen_brightness(
                percent_to_fully(int(directive.get("percent", 100)))
            )
        elif kind == "navigate":
            await client.load_url(str(directive.get("url", "")))
        elif kind == "reload":
            await client.load_start_url()
        else:
            # `screensaver` is deliberately not mapped to Fully's own
            # screensaver: the directive addresses the *page*, and the page —
            # our runtime, loaded in Fully's browser — already receives it
            # over the panel WebSocket and paints the ambient/clock/night
            # face itself. Starting Fully's native screensaver on top would
            # cover our face with theirs. No call was made, so nothing was
            # learned about reachability.
            return False
        return True

    # --- poll: heartbeat, health, reconciliation ---------------------------

    async def _poll_loop(self, interval: float) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                await self.poll_once()
            except Exception:  # noqa: BLE001 — one bad tick must not stop the loop
                log.exception("fully_poll_failed")

    async def poll_once(self) -> None:
        for panel in self._panels.list():
            if panel.kind != "fully" or panel.id in self._paused:
                continue
            if self._skip_ticks.get(panel.id, 0) > 0:
                # Backing off: an unreachable device sits out a growing number
                # of ticks rather than being re-dialled every 33s forever.
                self._skip_ticks[panel.id] -= 1
                continue
            try:
                await self._poll_panel(panel)
            except FullyError as exc:
                # One dark tablet must not hide the others' health.
                log.warning("fully_poll_panel_failed", panel=panel.id, error=str(exc))

    async def _poll_panel(self, panel: Panel) -> None:
        client = self.client_for(panel)
        if client is None:
            return
        try:
            info = await client.device_info()
        except FullyError as exc:
            # No heartbeat recorded: `last_seen` ages and `is_online` goes
            # false on the same 90s clock as a silent Pi agent.
            failures = self._failures.get(panel.id, 0) + 1
            self._failures[panel.id] = failures
            if failures == 1:
                # One warning per state change, mirroring the transition-only
                # pattern the HA client uses for `ha_connection_lost`. Every
                # failed poll at warning was the log storm above.
                log.warning("fully_unreachable", panel=panel.id, error=str(exc))
            else:
                log.debug(
                    "fully_unreachable", panel=panel.id, error=str(exc),
                    failures=failures,
                )
            # Exponential backoff, counted in poll intervals so the loop's
            # own cadence stays the only clock: sit out 0, 1, 3, 7 … ticks.
            self._skip_ticks[panel.id] = (
                min(2 ** (failures - 1), UNREACHABLE_BACKOFF_CAP_INTERVALS) - 1
            )
            self._mqtt.publish_availability(panel.id, False)
            # And the *reason* is kept, because "unhealthy" sends nobody
            # anywhere: the admin can now say whether the tablet refused the
            # password, answered HTML because remote admin is off, or did not
            # answer at all — three different errands, all of them previously
            # a grey pill. The message is the client's, which never contains
            # the password or a request URL.
            self._record_device_health(panel, unreachable=str(exc))
            return

        failures = self._failures.pop(panel.id, 0)
        self._skip_ticks.pop(panel.id, None)
        if failures:
            # The other half of the state change: the recovery is said at the
            # same level as the loss, or the log shows a tablet dying and
            # never coming back.
            log.warning("fully_reachable_again", panel=panel.id, failed_polls=failures)

        screen_on = screen_is_on(info)
        version = app_version(info)
        updated = (
            self._panels.record_heartbeat(
                panel.id,
                # The keeper's subject: the bridge is this tablet's agent, and
                # its poll is what `is_online` believes. The page's own hello
                # is recorded separately and proves nothing about the device.
                source="agent",
                screen_state=None if screen_on is None else ("on" if screen_on else "off"),
                agent_version=f"fully {version}" if version else "fully",
            )
            or panel
        )
        # Written after the heartbeat, which rebuilds `health` from the agent's
        # vocabulary; this is the tablet's, and it is what the admin reads
        # instead of a row of nulls that a Pi would have filled in.
        self._record_device_health(panel, info=info)

        self._mqtt.publish_availability(panel.id, True)
        self._mqtt.publish_state(
            updated, brightness=fully_to_percent(info.get("screenBrightness"))
        )

        await self._assert_start_url(client, panel, info)
        await self._assert_no_native_screensaver(client, panel, info)

        if app_in_foreground(info) is False:
            # Someone left the tablet in another app; a wall panel's job is to
            # come back on its own.
            await client.to_foreground()

        await self._reconcile(client, updated, info, screen_on)

    def _record_device_health(
        self,
        panel: Panel,
        *,
        info: dict[str, Any] | None = None,
        unreachable: str | None = None,
    ) -> None:
        """Write what the tablet just said about itself, or why it said nothing.

        Re-read before saving rather than copying the `panel` this poll started
        with: `record_heartbeat` has already written `last_seen` by now, and
        writing a copy from before it would undo the heartbeat we just took.

        On the failure path only the identity survives — the device's name and
        the Fully version, which do not change between polls. Battery, screen
        and page all go back to `None`, because a reading from a tablet that has
        since stopped answering is not evidence about the tablet now; keeping it
        would let the admin show "screen on" for a device that has been in a
        drawer since Tuesday.
        """
        current = self._panels.get(panel.id)
        if current is None:
            return
        previous = current.fully_health or FullyDeviceHealth()
        if info is None:
            # A repeat of the same silence is not news: rewriting the record
            # every failed poll kept livingroomtab.json churning on disk every
            # 33s for a tablet that had been off for days. Every Nth failure
            # still writes, so `reported_at` keeps saying how recently the
            # device was last *asked* rather than freezing at the moment it
            # died.
            failures = self._failures.get(panel.id, 0)
            if (
                previous.unreachable == unreachable
                and failures % UNREACHABLE_RECORD_EVERY != 1
            ):
                return
            health = FullyDeviceHealth(
                reported_at=utcnow_iso(),
                device_name=previous.device_name,
                app_version=previous.app_version,
                unreachable=unreachable,
            )
        else:
            version = app_version(info)
            health = FullyDeviceHealth(
                reported_at=utcnow_iso(),
                device_name=info.get("deviceName") or previous.device_name,
                app_version=version or previous.app_version,
                battery_level=battery_level(info),
                plugged_in=is_plugged_in(info),
                screen_on=screen_is_on(info),
                foreground=app_in_foreground(info),
                page_ok=page_matches(info, self.start_url_for(panel.id)),
                # Reached, so nothing is wrong with reaching it.
                unreachable=None,
            )
        self._panels.save(current.model_copy(update={"fully_health": health}))

    async def _assert_start_url(
        self, client: FullyClient, panel: Panel, info: dict[str, Any]
    ) -> None:
        """The start URL *and* the page the browser is actually on.

        Only the setting was checked, and the Living Room tablet is what that
        cost: `startUrl` was our panel and correct, while `currentPageUrl` was
        `…/local/slideshow.html` — an old Home Assistant slideshow it had been
        sitting on for who knows how long, cycling photographs. Reported as
        "the tablet is doing the old photo cycling"; diagnosed twice wrongly
        (Fully's screensaver, then our own photo frame) because both of those
        are plausible and neither required looking at where the browser was.

        A page that has wandered never comes back on its own: nothing here
        navigated, `loadStartUrl` was only called when the *setting* drifted,
        and the setting never did.

        Compared by origin rather than exactly, because our own runtime
        navigates within itself — `/panel?token=…` becomes `/dashboards/x` the
        moment it resolves which board this panel gets, and that is not
        wandering. Anything off our server is.
        """
        expected = self.start_url_for(panel.id)
        if not expected:
            return

        reported = info.get("startUrl")
        if isinstance(reported, str) and reported != expected:
            # The URLs are never logged — both carry the device token.
            log.warning("fully_start_url_restored", panel=panel.id)
            await client.set_start_url(expected)
            await client.load_start_url()
            return

        current = info.get("currentPageUrl") or info.get("currentPage")
        if isinstance(current, str) and current and not _same_origin(current, expected):
            # The host, not the URL: the path may carry a token.
            log.warning(
                "fully_page_wandered",
                panel=panel.id,
                host=urlsplit(current).netloc or "unknown",
            )
            await client.load_start_url()

    async def _assert_no_native_screensaver(
        self, client: FullyClient, panel: Panel, info: dict[str, Any]
    ) -> None:
        """Fully's own screensaver must never run. Ours is the page.

        USER-REPORTED: "our tablet isn't doing the screensaver we agreed to,
        it's doing the old photo cycling in fullykiosk."

        The directive handler above already declines to map `screensaver` onto
        Fully's native one, and gives the right reason — the directive addresses
        the page, and starting Fully's would cover our face with theirs. What it
        never did was turn *theirs* off. So the tablet sat in its own photo
        daydream on its own timer and our ambient face never got the glass. Live
        on the Living Room tablet: `isInScreensaver: true`, `isInDaydream: true`.

        Diffed against what the device reports, like the start URL beside it, so
        a tablet somebody re-enabled it on through Fully's menus converges within
        one poll rather than needing a reprovision.

        `getDeviceInfo` reports the screensaver as *state* and not as a setting,
        so this cannot check the setting directly — it acts when it sees the
        saver actually up. That is the right trigger anyway: it means the fix
        fires exactly when the symptom exists, and stays quiet otherwise.

        Our own "screen off" is `screenOff`, a dark backlight — never Fully's
        saver — so there is no state in which theirs is the wanted behaviour and
        this needs no exception for the idle policy.
        """
        caught_asleep = bool(info.get("isInScreensaver") or info.get("isInDaydream"))
        # Asserted once per panel per process, then only again if the device is
        # ever seen asleep. Reacting alone is what happened in testing: the
        # photo face, then black for a while, then the photo face again, because
        # this only ran *after* the daydream had already taken the screen and
        # the next poll was up to a minute away. Preventing costs three calls
        # once; reacting costs a black screen every time.
        if not caught_asleep and panel.id in self._sleep_disabled:
            return
        self._sleep_disabled.add(panel.id)
        if caught_asleep:
            log.warning("fully_native_screensaver_disabled", panel=panel.id)
        # Off, and off across reboots. The timers go to zero *before* the stop:
        # `screensaverEnabled=false` and a single `stopScreensaver` was the first
        # attempt on the real tablet and it did not hold — the saver came back
        # between one poll and the next, because the countdown was still running
        # under a key this build spells differently.
        #
        # All three spellings, because Fully has renamed this setting across
        # versions and accepts every one of them without complaint on the tablet
        # in this house; a wrong key is not an error here, it is silence, which
        # is the failure that cost the first attempt.
        #
        # Each write stands alone. 1.61-beta refuses `setBooleanSetting
        # screensaverEnabled` outright ("Wrong/protected value dismissed"), and
        # when that exception aborted the pass, the timer zeros and the stop
        # below never ran — while the once-per-process latch above meant no
        # retry either. One protected key silently neutered the whole guard,
        # and the galaxy tablet kept its photo daydream.
        await self._best_effort(
            panel.id,
            "screensaverEnabled",
            client.set_boolean_setting("screensaverEnabled", False),
        )
        for key in ("timeToScreensaverV2", "timeToScreensaver", "screensaverTimer"):
            await self._best_effort(panel.id, key, client.set_string_setting(key, "0"))

        # Android's own daydream is NOT touched from here, deliberately.
        #
        # `screensaverEnabled` governs *Fully's* screensaver. `isInDaydream` is
        # the system one, out of Android's display settings, and an ordinary app
        # cannot write that without WRITE_SECURE_SETTINGS. I shipped a
        # `keepScreenOn` + zeroed-screen-off-timer attempt at it and then
        # measured the tablet blanking 22 seconds after being cleared, which is
        # the proof it did nothing — and Fully answers "OK" to setting keys it
        # does not recognise, so the call succeeding had told me nothing either
        # (all three spellings of the screensaver timer "succeeded" and at most
        # one can be real).
        #
        # Worse, `0` for a screen-off timer is a value whose meaning I never
        # established on this build. Writing settings whose semantics cannot be
        # read back, to fix a fault whose cause was not confirmed, is how a
        # panel ends up worse than it started. The device's own Display settings
        # are the place for this. See #163.
        # Only when there is actually something to stop — on the preventive
        # pass there is not, and a `stopScreensaver` into a running kiosk is a
        # command with nothing to do.
        if caught_asleep:
            await self._best_effort(panel.id, "stopScreensaver", client.screensaver_stop())
            # The saver held the screen off on its way out often enough to be
            # worth saying so here rather than waiting a poll for `_reconcile`.
            if screen_is_on(info) is False:
                await self._best_effort(panel.id, "screenOn", client.screen_on())

    async def _best_effort(self, panel_id: str, what: str, call: Awaitable[Any]) -> None:
        """Perform one device write, refusing to let its failure end the pass.

        For sequences where every step matters on its own: a device that
        refuses one setting as protected has said nothing about the next one,
        and aborting on the first refusal is how a single spelling Fully no
        longer accepts turned off the entire screensaver guard.
        """
        try:
            await call
        except FullyError as exc:
            log.warning("fully_write_refused", panel=panel_id, write=what, error=str(exc))

    async def _reconcile(
        self,
        client: FullyClient,
        panel: Panel,
        info: dict[str, Any],
        screen_on: bool | None,
    ) -> None:
        """Fix only what the device reports differently from the policy.

        Diffing against the device's own report rather than tracking what we
        last sent means a tablet that rebooted, or that someone poked through
        Fully's own menus, converges within one poll — the same recompute-from-
        scratch stance as the scheduler itself.

        Brightness included. This used to lean on `_dimmed` alone — process
        memory — so a backend restarted overnight forgot it had dimmed the
        tablet and left it at night brightness all day. The device's own
        `screenBrightness` is the durable copy: a backlight still wearing the
        dim level while the policy says otherwise gets corrected whichever
        process put it there. Any *other* level is somebody's choice — MQTT's
        brightness number, or a hand on the tablet's own slider — remembered
        as the level to restore to, and never fought.
        """
        desired = self._screens.desired_state(panel)
        if desired == "off":
            if screen_on is not False:
                await client.screen_off()
            return

        if screen_on is False:
            await client.screen_on()
        reported = fully_to_percent(info.get("screenBrightness"))
        if desired == "dim":
            if (
                panel.id not in self._dimmed
                and reported is not None
                and reported != panel.screen.night_brightness
            ):
                # What the backlight held before dim takes it: the restore
                # target, so leaving dim returns to the level that was chosen
                # rather than a hardcoded 100.
                self._day_brightness[panel.id] = reported
            if reported != panel.screen.night_brightness:
                await client.set_screen_brightness(
                    percent_to_fully(panel.screen.night_brightness)
                )
            self._dimmed.add(panel.id)
        elif panel.id in self._dimmed or (
            reported is not None and reported == panel.screen.night_brightness
        ):
            await client.set_screen_brightness(
                # Learned level first; the policy's configured day level covers
                # the restart-mid-dim blind spot where nothing was learned.
                percent_to_fully(
                    self._day_brightness.get(
                        panel.id, panel.screen.day_brightness or 100
                    )
                )
            )
            # Only after the restore call succeeded: discarding first meant a
            # single failed HTTP call forgot the debt and left the tablet dim.
            self._dimmed.discard(panel.id)
        elif reported is not None:
            # Not dim and not wearing the dim level: this is the day
            # brightness in force right now, whoever set it.
            self._day_brightness[panel.id] = reported
        # Every other mode (ambient/clock/black/night faces) is the page's job;
        # the runtime in Fully's browser gets those over its own WebSocket.
