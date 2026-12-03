"""The driver for adopted kiosk screens: what the agent is for a Pi, run from here.

The same stance as the Fully bridge (fully/bridge.py), for every other app,
through the common adapter (kiosk/adapter.py):

- **Directives.** It subscribes as the `agent` of every adopted screen, so the
  screen scheduler (night, rest, presence wake), Home Assistant's MQTT
  commands and the rules drive an adopted screen with no caller changing. A
  directive for something the app cannot do is dropped, quietly: the catalog
  already told the admin.
- **Heartbeat and health.** Each tick asks the adapter for its status and
  records it as the screen's heartbeat (`source="agent"`, the same liveness
  subject the agents and the Fully bridge use) and as `Panel.kiosk_health`.
- **Reconciliation.** The scheduler's decision (`desired_state`) is compared
  with what the app reports, and only a difference is sent. An app that does
  not report a reading gets the decision once per change, never every tick.
- **The page.** The screen's kiosk URL (`/panel?token=…`, in the encrypted
  store) is sent when the screen is adopted, again when the app reports a page
  on another server, and again when an app whose page does not survive a
  restart (TouchKio, WallPanel, Kiosk Satellite) comes back online.

Nothing here logs a URL: every one of them carries the screen's token.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.kiosk.adapter import (
    KioskAdapter,
    KioskError,
    KioskStatus,
    KioskUnsupported,
    same_origin,
)
from homeframe.models.panel import (
    HEARTBEAT_INTERVAL_SECONDS,
    KioskDeviceHealth,
    Panel,
    utcnow_iso,
)

log = get_logger(__name__)

#: A screen that keeps not answering is asked less often: 1, 2, 4 … ticks, capped.
BACKOFF_CAP_TICKS = 10


def url_key(panel_id: str) -> str:
    return f"kiosk.{panel_id}.url"


def remote_key(panel_id: str) -> str:
    """An app's own admin credentials, where it has them (Kiosk Satellite's
    remote admin address and token, kiosk/kiosk_satellite.py)."""
    return f"kiosk.{panel_id}.remote"


def _is_panel_page(current: str, expected: str) -> bool:
    """Whether the page the app reports is one of ours (any face of this server)."""
    return same_origin(current, expected)


class KioskBridge:
    def __init__(
        self,
        panels,
        secrets,
        directives,
        screens,
        mqtt,
        *,
        adapter_for: Callable[[Panel], KioskAdapter | None],
        follow: Callable[[Panel], None] | None = None,
        unfollow: Callable[[Panel], None] | None = None,
    ) -> None:
        self._panels = panels
        self._secrets = secrets
        self._directives = directives
        self._screens = screens
        self._mqtt = mqtt
        self._adapter_for = adapter_for
        self._follow = follow or (lambda _panel: None)
        self._unfollow = unfollow or (lambda _panel: None)
        self._queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue(maxsize=256)
        self._unsubscribes: dict[str, Callable[[], None]] = {}
        #: panel id -> whether the last look found it online (absent: not looked yet).
        self._online: dict[str, bool] = {}
        self._failures: dict[str, int] = {}
        self._skip: dict[str, int] = {}
        #: panel id -> the screen decision last sent where the app does not report it.
        self._applied: dict[str, str] = {}
        #: panel id -> the brightness a person chose, restored when dim ends.
        self._day_brightness: dict[str, int] = {}
        self._dimmed: set[str] = set()
        self._poll_task: asyncio.Task | None = None
        self._worker_task: asyncio.Task | None = None

    # --- lifecycle ----------------------------------------------------------

    async def start(self, *, interval: float = HEARTBEAT_INTERVAL_SECONDS) -> None:
        for panel in self._panels.list():
            if panel.kind == "kiosk":
                self.watch(panel)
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

    def watch(self, panel: Panel) -> None:
        """Stand in as this screen's agent on the directive bus."""
        self._follow(panel)
        if panel.id in self._unsubscribes:
            return

        def on_directive(directive: dict[str, Any]) -> None:
            try:
                self._queue.put_nowait((panel.id, directive))
            except asyncio.QueueFull:
                with contextlib.suppress(asyncio.QueueEmpty, asyncio.QueueFull):
                    self._queue.get_nowait()
                    self._queue.put_nowait((panel.id, directive))

        self._unsubscribes[panel.id] = self._directives.subscribe(
            panel.id, on_directive, kind="agent"
        )

    def release(self, panel: Panel) -> None:
        """Stop driving this screen (it now runs the Homeframe app, or is gone)."""
        unsubscribe = self._unsubscribes.pop(panel.id, None)
        if unsubscribe is not None:
            unsubscribe()
        self._unfollow(panel)
        for memory in (self._online, self._failures, self._skip, self._applied,
                       self._day_brightness):
            memory.pop(panel.id, None)
        self._dimmed.discard(panel.id)

    def remove(self, panel: Panel) -> None:
        """Forget a deleted screen, and shred its stored kiosk URL and any
        credentials for its app's own admin."""
        self.release(panel)
        self._secrets.delete(url_key(panel.id))
        self._secrets.delete(remote_key(panel.id))

    def store_url(self, panel_id: str, url: str) -> None:
        self._secrets.set(url_key(panel_id), url)

    def url_for(self, panel_id: str) -> str | None:
        return self._secrets.get(url_key(panel_id))

    def adapter(self, panel: Panel) -> KioskAdapter | None:
        if panel.kind != "kiosk":
            return None
        return self._adapter_for(panel)

    async def point(self, panel: Panel) -> None:
        """Send the screen its kiosk URL: adoption and token rotation. Raises
        KioskError for the admin; the poll sends it again later either way."""
        adapter = self.adapter(panel)
        url = self.url_for(panel.id)
        if adapter is None or url is None:
            raise KioskError("This screen is not fully adopted (no app or address stored).")
        await adapter.set_url(url, durable=True)

    # --- directives -> adapter ----------------------------------------------

    async def _worker(self) -> None:
        while True:
            panel_id, directive = await self._queue.get()
            try:
                await self._execute(panel_id, directive)
            except KioskUnsupported:
                continue
            except KioskError as exc:
                say = log.debug if self._failures.get(panel_id) else log.warning
                say("kiosk_directive_failed", panel=panel_id,
                    directive=directive.get("type"), error=str(exc))
            except Exception:  # noqa: BLE001 - one bad call must not stop the worker
                log.exception("kiosk_directive_crashed", panel=panel_id)

    async def _execute(self, panel_id: str, directive: dict[str, Any]) -> None:
        panel = self._panels.get(panel_id)
        if panel is None:
            return
        adapter = self.adapter(panel)
        if adapter is None:
            return
        kind = directive.get("type")
        if kind == "screen_power":
            on = bool(directive.get("on"))
            if adapter.can("screen_on" if on else "screen_off"):
                await adapter.screen(on)
        elif kind == "brightness":
            if adapter.can("brightness"):
                await adapter.brightness(int(directive.get("percent", 100)))
        elif kind == "navigate":
            url = str(directive.get("url", ""))
            if adapter.can("set_url") and url:
                await adapter.set_url(url, durable=False)
        elif kind == "reload":
            # A connected page reloads itself on the same directive (a board
            # was published). Through the app only when the page is not there
            # to hear it: TouchKio's refresh also lights its display, which a
            # publish at night must not do.
            if adapter.can("reload") and not self._directives.has_browser(panel_id):
                await adapter.reload()
        # Everything else (the resting faces, screenshots, taps) is the page's
        # job, or something an adopted app has no way to do.

    # --- the poll -----------------------------------------------------------

    async def _poll_loop(self, interval: float) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                await self.poll_once()
            except Exception:  # noqa: BLE001 - one bad tick must not stop the loop
                log.exception("kiosk_poll_failed")

    async def poll_once(self) -> None:
        for panel in self._panels.list():
            if panel.kind != "kiosk":
                continue
            if self._skip.get(panel.id, 0) > 0:
                self._skip[panel.id] -= 1
                continue
            try:
                await self._poll_panel(panel)
            except KioskError as exc:
                log.warning("kiosk_poll_panel_failed", panel=panel.id, error=str(exc))

    async def _poll_panel(self, panel: Panel) -> None:
        adapter = self.adapter(panel)
        if adapter is None:
            return
        status = await adapter.status()
        was_online = self._online.get(panel.id)
        self._online[panel.id] = status.online
        if not status.online:
            failures = self._failures.get(panel.id, 0) + 1
            self._failures[panel.id] = failures
            if failures == 1:
                log.warning("kiosk_unreachable", panel=panel.id, app=panel.kiosk_app,
                            error=status.reason)
            self._skip[panel.id] = min(2 ** (failures - 1), BACKOFF_CAP_TICKS) - 1
            self._mqtt.publish_availability(panel.id, False)
            self._record_health(panel, status)
            # Whatever was sent before it went away may not have landed.
            self._applied.pop(panel.id, None)
            return

        if self._failures.pop(panel.id, 0):
            log.warning("kiosk_reachable_again", panel=panel.id, app=panel.kiosk_app)
        self._skip.pop(panel.id, None)

        screen_on = status.screen_on
        version = status.app_version
        name = adapter.app.name
        updated = (
            self._panels.record_heartbeat(
                panel.id,
                source="agent",
                screen_state=None if screen_on is None else ("on" if screen_on else "off"),
                agent_version=f"{name} {version}" if version else name,
            )
            or panel
        )
        self._record_health(panel, status)
        # Re-read: the battery Home Assistant is told about is in the health
        # record just written, not in the heartbeat's copy.
        updated = self._panels.get(panel.id) or updated
        self._mqtt.publish_availability(panel.id, True)
        self._mqtt.publish_state(updated, brightness=status.brightness)

        await self._assert_page(adapter, panel, status, came_back=was_online is not True)
        await self._reconcile(adapter, updated, status)

    def _record_health(self, panel: Panel, status: KioskStatus) -> None:
        current = self._panels.get(panel.id)
        if current is None:
            return
        previous = current.kiosk_health or KioskDeviceHealth()
        if status.online:
            expected = self.url_for(panel.id)
            health = KioskDeviceHealth(
                reported_at=utcnow_iso(),
                app_version=status.app_version or previous.app_version,
                battery_level=status.battery_level,
                charging=status.charging,
                screen_on=status.screen_on,
                brightness=status.brightness,
                page_ok=(
                    None
                    if not status.current_url or not expected
                    else _is_panel_page(status.current_url, expected)
                ),
                voice_entity=status.voice_entity,
                speaker_entity=status.speaker_entity,
                sets_page=status.sets_page,
            )
        else:
            reason = (status.reason or "It did not answer.")[:300]
            if previous.unreachable == reason and previous.reported_at:
                return  # The same silence again is not news.
            health = KioskDeviceHealth(
                reported_at=utcnow_iso(), app_version=previous.app_version, unreachable=reason,
                voice_entity=previous.voice_entity, speaker_entity=previous.speaker_entity,
                sets_page=previous.sets_page,
            )
        self._panels.save(current.model_copy(update={"kiosk_health": health}))

    async def _assert_page(
        self, adapter: KioskAdapter, panel: Panel, status: KioskStatus, *, came_back: bool
    ) -> None:
        if not adapter.can("set_url"):
            return
        expected = self.url_for(panel.id)
        if not expected:
            return
        if status.current_url:
            if _is_panel_page(status.current_url, expected):
                return
            log.warning("kiosk_page_wandered", panel=panel.id, app=panel.kiosk_app)
            await adapter.set_url(expected, durable=True)
        elif came_back and not adapter.app.durable_url:
            # It cannot say where it is, and its page does not survive a
            # restart: back from away, it may be on its own start page.
            await adapter.set_url(expected, durable=True)

    async def _reconcile(self, adapter: KioskAdapter, panel: Panel, status: KioskStatus) -> None:
        desired = self._screens.desired_state(panel)
        screen_on = status.screen_on
        known = screen_on is not None
        if not known and self._applied.get(panel.id) == desired:
            return
        if desired == "off":
            if adapter.can("screen_off") and screen_on is not False:
                await adapter.screen(False)
            self._applied[panel.id] = desired
            return
        if screen_on is False or (not known and adapter.can("screen_on")):
            if adapter.can("screen_on"):
                await adapter.screen(True)
        if adapter.can("brightness"):
            await self._reconcile_brightness(adapter, panel, desired, status.brightness)
        self._applied[panel.id] = desired

    async def _reconcile_brightness(
        self, adapter: KioskAdapter, panel: Panel, desired: str, reported: int | None
    ) -> None:
        night = panel.screen.night_brightness
        if desired == "dim":
            if panel.id not in self._dimmed and reported is not None and reported != night:
                self._day_brightness[panel.id] = reported
            if reported != night:
                await adapter.brightness(night)
            self._dimmed.add(panel.id)
        elif panel.id in self._dimmed or (reported is not None and reported == night):
            await adapter.brightness(
                self._day_brightness.get(panel.id, panel.screen.day_brightness or 100)
            )
            self._dimmed.discard(panel.id)
        elif reported is not None:
            self._day_brightness[panel.id] = reported

