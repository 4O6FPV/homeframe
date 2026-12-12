"""One connected panel: subscribe, batch state out, read frames in.

The connection's lifecycle, the batched flush with its backpressure resync
(NFR-4) and the inbound dispatch live here; the `hello` frame, template
subscriptions and service calls are mixed in from their own modules.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import time
from typing import Any

from anyio import to_thread
from fastapi import WebSocket, WebSocketDisconnect

from homeframe.api.panel_ws._package import package
from homeframe.api.panel_ws.hello import HelloMixin
from homeframe.api.panel_ws.report import browser_report
from homeframe.api.panel_ws.scope import _chrome_ids
from homeframe.api.panel_ws.services import ServiceCallMixin
from homeframe.api.panel_ws.templates import TemplateMixin
from homeframe.core.context import AppContext
from homeframe.models.dashboard import (
    ENTITY_ID_RE,
    Dashboard,
    collect_entity_ids,
    control_scope,
    custom_tile_only,
)

# One flush per 50 ms: well inside NFR-4's 500 ms budget, and it collapses a
# burst of changes into a single frame.
FLUSH_INTERVAL_SECONDS = 0.05

# A panel that stops draining its socket must not grow our memory without
# bound; past this we drop it and let it reconnect.
MAX_PENDING_FRAMES = 256

# A screen whose clock is this far from the server's is logged: past a minute a
# wall clock is visibly wrong, and under it is the page's own measuring noise
# (half a round trip at most; the house's five screens measured 0 s,
# 2026-11-30). The admin's CLOCK_QUIET_S (frontend/admin/lib/screenHealth.ts),
# where a screen's row starts to say "Clock is N min off": keep the two equal,
# so the log and the admin speak up at the same offset.
CLOCK_SKEW_WARN_S = 60
# How many entities Arrange mode's preview may ask for beyond its draft's own:
# a board holds 64 tile settings, each rule a handful of entities.
PREVIEW_WATCH_MAX = 256


def _clock_skew(value: Any) -> int | None:
    """The page's `clock_skew_s`, when it said a sane number (a year either way)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or abs(value) > 366 * 86400:  # NaN, or nonsense
        return None
    return int(round(value))


class PanelConnection(HelloMixin, TemplateMixin, ServiceCallMixin):
    """Serves one connected panel for the lifetime of its socket."""

    def __init__(
        self,
        websocket: WebSocket,
        ctx: AppContext,
        dashboard: Dashboard | None,
        page_id: str | None,
        caller: str,
        panel_id: str | None = None,
        viewer_key: str | None = None,
        viewer_user: str | None = None,
        previewing: bool = False,
        glass: str | None = None,
    ) -> None:
        self._ws = websocket
        # What a browser said of its own glass (`?glass=phone`, #240): a wall's
        # board opened in a phone's browser draws the phones' arrangement
        # (core/arrange.py `shape_of`). Never a paired screen's: its form and
        # its board's screen size say what it is.
        self._glass = glass
        # The board editor's draft preview (an admin's session, `?draft=1`):
        # the one socket that may ask for more entities (`preview_watch`).
        self._previewing = previewing
        self._ctx = ctx
        self._dashboard = dashboard
        self._page_id = page_id
        self._caller = caller
        self._panel_id = panel_id
        # A signed-in phone's directive address (#75): no panel id, but it
        # still has to receive the reassign a presence change pushes.
        self._viewer_key = viewer_key
        # The signed-in account on a screen that is not a panel (a phone, a
        # browser): whose own text size it draws at (hello `text_size`).
        self._viewer_user = viewer_user
        self._unsubscribe_directives = None
        # The dashboard's own entities, plus every speaker in the house.
        #
        # FR-HA-6 is about the *dashboard*: twelve entities on a page must
        # produce a subscription of exactly those twelve, and `collect_entity_ids`
        # still answers that question exactly. The addition here is chrome.
        #
        # The dock and the resting screen are not widgets — they appear on
        # every page and are what the room looks at all day. Scoped to the
        # dashboard, the dock would only ever notice a speaker somebody had
        # already put a tile on, and the resting screen could not say who is
        # home unless the author happened to add a person tile. See
        # `CHROME_DOMAINS` for what that costs, which is under two per cent.
        self._entity_ids = set()
        # What this socket may *command* — security-1/2. One walk of the board
        # at connect time answers both questions: the entities a panel may aim
        # a service at (every page, plus the chrome's speakers), and the ones
        # the board guards with a PIN. Derived here from the published board,
        # never from the frame, so a client that omits `require_pin` — or
        # names a lock from another room — is refused by what the board says,
        # not by what it chose to send.
        self._chrome: set[str] = set()
        self._allowed: set[str] = set()
        self._pin_entities: set[str] = set()
        # On the board only for a custom tile's own calls (#42, services.py `_permits`).
        self._tile_only: set[str] = set()
        if dashboard is not None:
            # The board's own speakers ride along by name. The chrome set is
            # read off the registry, so a scoped player that the registry does
            # not list — one HA reports state for but never enrolled, or a
            # test double seeded with state alone — never reached the panel,
            # and the dock stayed down while the board's status strip counted
            # the room as playing.
            self._chrome = _chrome_ids(ctx) | set(dashboard.media_players or [])
            self._allowed, self._pin_entities = control_scope(dashboard)
            self._tile_only = custom_tile_only(dashboard)
            self._entity_ids = collect_entity_ids(dashboard, page_id) | self._chrome
        # Device tokens and the anonymous guest board are scoped to the board
        # they were handed; a signed-in session keeps the wide path (an admin
        # checking a board must be able to drive the house from it).
        self._scoped = caller.startswith("panel:") or caller == "guest"
        self._pending: dict[str, Any] = {}
        self._pending_directives: list[dict[str, Any]] = []
        # Owed a full snapshot instead of a batch: see `_on_state_changes`.
        self._resync = False
        # template key → the widget ids waiting on it, so one subscription can
        # serve several tiles showing the same template.
        self._templates: dict[str, set[str]] = {}
        self._unlisten_templates = None
        self._wake = asyncio.Event()
        self._unlisten = None
        self._closed = False
        # Consecutive heartbeats whose `shown` echo disagreed with the applied
        # screen target, and whether this divergence episode already got its
        # one re-send. Per-connection on purpose: a fresh socket is a fresh
        # page, whose first heartbeat starts the count over.
        self._shown_misses = 0
        self._shown_flagged = False
        # Service calls in flight (_handle): held so they are not collected.
        self._calls: set[asyncio.Task] = set()

    # --- lifecycle ---------------------------------------------------------

    async def run(self) -> None:
        await self._ctx.states.acquire(self._entity_ids)
        self._unlisten = self._ctx.states.listen(self._on_state_changes)
        # A provisioned panel also receives reactive directives — context
        # switches, popups, reassignments (§6½, FR-P-6). A signed-in viewer
        # subscribes under its own key for the same reason: a presence change
        # must reach the phone the way a manual reassignment reaches a wall.
        directive_key = self._panel_id or self._viewer_key
        if directive_key:
            # Marked as the browser, so the server can tell "the screen is
            # showing nothing" from "the Pi is off". The board rides along so
            # the live-presence watcher can compare what a viewer's socket is
            # actually showing against what resolution now says, without
            # trusting any push it may itself have sent.
            self._unsubscribe_directives = self._ctx.directives.subscribe(
                directive_key,
                self._on_directive,
                kind="browser",
                dashboard_id=self._dashboard.id if self._dashboard else None,
            )
            # Music mode's state, whole (music/mode.py): a screen that connects
            # mid-session draws it at once instead of at the next change.
            from homeframe.music.mode_link import music_mode_of

            try:
                music_mode_of(self._ctx).resend(directive_key)
            except Exception:  # noqa: BLE001 - a connect must not fail on music
                package().log.exception("panel_music_mode_resend_failed")
        if self._panel_id:
            # Tell it what the screen is supposed to be doing. Without this a
            # browser that connects after the last transition shows the day
            # dashboard all night.
            self._ctx.screens.resend(self._panel_id)
            # Its board, when this page is not on it: a reassignment sent while
            # the page was reloading (onto the board before) reached no socket,
            # and directives are never queued (2026-11-02, the bedside tablet).
            self._resend_reassign()
            # A greeting that waited for this page: the person's board, which
            # the screen just moved to (rules/looking.py).
            looking = getattr(self._ctx, "looking", None)
            if looking is not None:
                looking.deliver_pending(self._panel_id)
            # The alarms, whole (alarms/service.py): a bedside page that was
            # offline when one was set or snoozed missed that push, and
            # directives are never queued for a panel that is not there.
            self._resend_alarms()
        self._unlisten_templates = self._ctx.templates.listen(self._on_template_result)
        try:
            await self._send_hello()
            flusher = asyncio.create_task(self._flush_loop(), name="panel-flush")
            try:
                await self._read_loop()
            finally:
                flusher.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await flusher
        finally:
            self._closed = True
            if self._unlisten is not None:
                self._unlisten()
            if self._unsubscribe_directives is not None:
                self._unsubscribe_directives()
            if self._unlisten_templates is not None:
                self._unlisten_templates()
            for key in list(self._templates):
                await self._ctx.templates.release(key)
            self._templates.clear()
            await self._ctx.states.release(self._entity_ids)

    def _resend_reassign(self) -> None:
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        if panel is None or self._dashboard is None:
            return
        wanted = self._ctx.presence.resolve_for_panel(panel)
        if wanted and wanted != self._dashboard.id:
            self._ctx.presence.note_shown(panel.id, wanted)
            self._ctx.directives.reassign(panel.id, wanted)

    def _resend_alarms(self) -> None:
        from homeframe.alarms.service import alarms_of

        try:
            alarms_of(self._ctx).resend(self._panel_id)
        except Exception:  # noqa: BLE001 - a connect must not fail on alarms
            package().log.exception("panel_alarms_resend_failed", panel=self._panel_id)

    async def _handle_preview_watch(self, message: dict[str, Any]) -> None:
        """Arrange mode's preview (#149): the entities an unsaved rule reads.

        The draft the preview loaded does not name them yet, so the rule would
        decide on nothing until the draft is saved. Only the editor's draft
        preview may ask (an admin's session); a wall's subscription stays
        exactly its published board's. Their states go back as a change."""
        if not self._previewing:
            return
        asked = message.get("entity_ids")
        if not isinstance(asked, list):
            return
        wanted = {
            entity_id
            for entity_id in asked[:PREVIEW_WATCH_MAX]
            if isinstance(entity_id, str) and ENTITY_ID_RE.match(entity_id)
        } - self._entity_ids
        if not wanted:
            return
        await self._ctx.states.acquire(wanted)
        self._entity_ids |= wanted
        await self._send({"type": "state_changed", "states": self._ctx.states.get_many(wanted)})

    async def _call_service_task(self, message: dict[str, Any]) -> None:
        # A call outlives the socket it came on (it is the house acting); its
        # answer then has nowhere to go.
        try:
            await self._handle_call_service(message)
        except (WebSocketDisconnect, RuntimeError):
            return
        except Exception:  # noqa: BLE001 - one call must not take the socket's loop with it
            package().log.exception("panel_call_service_failed")

    async def _send(self, message: dict[str, Any]) -> None:
        if self._closed:
            return
        await self._ws.send_json(message)

    # --- outbound: batched state changes ----------------------------------

    def _on_state_changes(self, changes: dict[str, Any]) -> None:
        """Called from the HA read loop; must not block or await."""
        relevant = {
            entity_id: state
            for entity_id, state in changes.items()
            if entity_id in self._entity_ids
        }
        if not relevant:
            return
        if self._resync:
            # A snapshot is already owed and will carry these too.
            self._wake.set()
            return
        if len(self._pending) > package().MAX_PENDING_FRAMES:
            # Too far behind to batch. Clearing the batch used to be the end of
            # it — those changes were simply lost, and the panel showed them
            # stale until each entity happened to change again (the light that
            # reads on while it is off). Now the panel is owed a full snapshot
            # of its entities, which also makes the backlog free to drop.
            package().log.warning("panel_backpressure_resync", caller=self._caller)
            self._pending.clear()
            self._resync = True
            self._wake.set()
            return
        self._pending.update(relevant)
        self._wake.set()

    def _on_directive(self, directive: dict[str, Any]) -> None:
        """Queue a directive for the panel.

        Directives ride the same batched flush as state changes rather than
        being written directly: writing from the caller's context would mean a
        rule firing on the HA read loop could block on a slow panel's socket.
        """
        self._pending_directives.append(directive)
        if directive.get("type") == "ha_status" and directive.get("connected"):
            # Home Assistant is back. Anything removed or renamed while it was
            # away never produced a change to forward, so the panel would keep
            # it forever; a snapshot replaces the panel's whole state map.
            self._resync = True
            self._pending.clear()
        self._wake.set()

    async def _flush_loop(self) -> None:
        while not self._closed:
            await self._wake.wait()
            self._wake.clear()
            await asyncio.sleep(FLUSH_INTERVAL_SECONDS)

            directives, self._pending_directives = self._pending_directives, []
            for directive in directives:
                try:
                    await self._send(directive)
                except (WebSocketDisconnect, RuntimeError):
                    return

            if self._resync:
                self._resync = False
                self._pending = {}
                try:
                    await self._send({
                        "type": "states",
                        "states": self._ctx.states.get_many(self._entity_ids),
                    })
                except (WebSocketDisconnect, RuntimeError):
                    return
                continue

            if not self._pending:
                continue
            batch, self._pending = self._pending, {}
            try:
                await self._send({"type": "state_changed", "states": batch})
            except (WebSocketDisconnect, RuntimeError):
                return

    # --- inbound ----------------------------------------------------------

    async def _read_loop(self) -> None:
        while True:
            try:
                message = await self._ws.receive_json()
            except (WebSocketDisconnect, RuntimeError):
                return
            except ValueError:
                # Malformed frame: ignore it rather than dropping the panel.
                continue
            if not isinstance(message, dict):
                continue
            await self._handle(message)

    async def _handle(self, message: dict[str, Any]) -> None:
        message_type = message.get("type")

        # Optional on any inbound frame, sent by newer runtimes on their
        # heartbeat: what the glass is actually showing. Older runtimes omit
        # it and nothing changes.
        shown = message.get("shown")
        if self._panel_id and isinstance(shown, dict):
            report = browser_report(shown)
            # First, so a server that has just restarted learns what this
            # panel is showing before it compares or re-sends anything: the
            # restart must not wake a resting panel (rules/screen.py).
            self._ctx.screens.note_shown(self._panel_id, report)
            self._check_shown(shown)
            before = self._ctx.browser_reports.get(self._panel_id) or {}
            self._ctx.browser_reports[self._panel_id] = report
            if (report["render_errors"] or 0) > (before.get("render_errors") or 0) and (
                report["dashboard_version"] == before.get("dashboard_version")
            ):
                self._ctx.events.record(
                    self._panel_id, "render_errors", count=report["render_errors"],
                    dashboard_id=report["dashboard_id"], version=report["dashboard_version"],
                    error=report["render_error"],
                )
                package().log.error(
                    "panel_render_error", panel=self._panel_id,
                    dashboard_id=report["dashboard_id"], version=report["dashboard_version"],
                    error=report["render_error"],
                )
            # In use, by the page's own account (core/activity.js: a touch in
            # the last 90 s, a finger down, a detail screen or the keyboard
            # open). Somebody reading a detail screen sends no taps, and the
            # idle clock must not run out on them.
            if report["active"]:
                self._ctx.screens.note_activity(self._panel_id, source="page_in_use")

        if message_type == "ping":
            skew = _clock_skew(message.get("clock_skew_s"))
            if self._panel_id:
                if skew is not None and abs(skew) >= CLOCK_SKEW_WARN_S:
                    package().log.warning("panel_clock_skew", panel=self._panel_id, skew_s=skew,
                                hint="the screen's clock is off: is NTP reaching it?")
                # The page saying hello, recorded under the *browser's*
                # subject. It must not touch `last_seen`/`is_online` — a
                # surviving browser socket kept the dead bedroom Pi looking
                # alive for five days — but it is real evidence about the
                # page, and the admin shows it beside the agent's timestamp.
                # On the threadpool: it is an fsync'd write, and this is the
                # HA read-loop's thread of execution.
                await to_thread.run_sync(
                    functools.partial(
                        self._ctx.panels.record_heartbeat, self._panel_id, source="browser",
                        browser_ua=ua if isinstance(ua := message.get("ua"), str) else None,
                        browser_clock_skew_s=skew,
                    )
                )
            # `now`: the server's clock, which the page measures its own against.
            await self._send(
                {"type": "pong", "id": message.get("id"), "now": round(time.time(), 3)}
            )
        elif message_type == "call_service":
            # Its own task, never awaited here: Home Assistant answers a call
            # when it is done (a script, a slow speaker: up to its 10 s
            # timeout), and every frame behind it waited, the heartbeat's
            # ping too. The page closes a socket whose pong is 5 s late
            # (core/connection.js PONG_TIMEOUT_MS), so a tap that worked was
            # reported failed and the panel reconnected. Calls still reach HA
            # in the order they came: each task runs up to its send in order.
            task = asyncio.create_task(self._call_service_task(message), name="panel-call-service")
            self._calls.add(task)
            task.add_done_callback(self._calls.discard)
        elif message_type == "subscribe_template":
            await self._handle_subscribe_template(message)
        elif message_type == "unsubscribe_template":
            await self._handle_unsubscribe_template(message)
        elif message_type == "preview_watch":
            await self._handle_preview_watch(message)
        elif message_type == "activity":
            # Somebody touched this panel, said by the panel itself.
            #
            # The only other path is the agent's report, which is up to thirty
            # seconds behind. With a short idle window that is long enough for
            # the scheduler to tick, still believe the panel is idle, and put it
            # straight back to sleep — so the panel reads as refusing to wake,
            # which is the worst possible failure for the one control a wall
            # panel has. The socket is already open; there is no reason to wait
            # for a poll.
            if self._panel_id:
                self._ctx.screens.note_activity(self._panel_id, source="browser_activity")
        elif message_type == "refresh":
            await self._send(
                {"type": "states", "states": self._ctx.states.get_many(self._entity_ids)}
            )
        else:
            await self._send(
                {
                    "type": "result",
                    "id": message.get("id"),
                    "success": False,
                    "error": f"Unknown message type: {message_type!r}",
                }
            )

    def _check_shown(self, shown: dict[str, Any]) -> None:
        """Compare the runtime's `shown` echo against the applied target.

        The desk panel sat on its near-black night face all day: the 07:00
        ambient directive was queued to a socket whose page had stopped
        executing, and "websocket connected" proves nothing about the glass.
        The heartbeat now says what the screensaver module is actually
        showing; a disagreement that persists across two consecutive
        heartbeats gets one warning and one re-send per episode — once, so a
        runtime that genuinely cannot comply is not hammered every 30s.
        """
        mode = shown.get("screensaver")
        if not isinstance(mode, str):
            return
        match = self._ctx.screens.shown_matches(self._panel_id, mode)
        if match is not False:
            # Agreement — or nothing applied yet to disagree with — ends the
            # episode, so the next divergence earns a fresh re-send.
            self._shown_misses = 0
            self._shown_flagged = False
            return
        self._shown_misses += 1
        if self._shown_misses < 2 or self._shown_flagged:
            return
        self._shown_flagged = True
        package().log.warning(
            "screen_target_diverged",
            panel=self._panel_id,
            expected=self._ctx.screens.applied(self._panel_id),
            shown=mode,
            dashboard_id=shown.get("dashboard_id"),
        )
        self._ctx.screens.resend(self._panel_id)
