"""Noticing that a panel has gone quiet — the reaper the fleet did not have.

The bedroom Pi froze on Aug 10 and the living-room tablet dropped off on
Aug 9, and the first anyone heard of either was a person looking at a dark
wall on Aug 15. Not because the evidence was missing — `last_seen` aged
exactly as it should — but because nothing ever *read* it: `Panel.is_online`
was computed lazily inside `public()`, an answer produced only when an admin
happened to open the panels page. Offline state that is only evaluated on
demand is an alarm that only rings while you are looking at it.

So this watcher asks on a timer, and does three things with the answer:

- **Says so, once.** A warning on the transition to offline and another when
  silence has stretched to hours, then quiet — the same once-per-transition
  discipline as `display_power_uncontrollable`, because a line per tick for a
  panel that is down for days is a log nobody can read.
- **Tells Home Assistant.** Agent panels publish retained availability
  `online` on every heartbeat and nothing ever published `offline`, so HA
  showed a frozen Pi as online forever. The transition publishes `offline`;
  the next real heartbeat's own publish flips it back. Fully tablets are
  skipped — their bridge already owns their availability topic.
- **Feeds the alert engine.** Each registered panel becomes a pseudo-entity
  (`panel.<id>`, state `online`/`offline`) that `AlertWatcher.current()`
  folds into the same evaluation as every Home Assistant rule, so "a panel
  has been offline ten minutes" is a real alert on the wall and in the admin,
  with the engine's delay as the flap filter.

Staleness is judged on `Panel.liveness_seen` — the keeper's report, never the
browser's — because a surviving browser socket is exactly what kept the dead
panels looking alive.
"""

from __future__ import annotations

import asyncio
import contextlib

from homeframe.core.logging import get_logger
from homeframe.models.panel import OFFLINE_AFTER_SECONDS

log = get_logger(__name__)

# How often the fleet is scanned. Half the offline threshold, so a panel is
# called offline within one scan of earning it, and cheap enough not to
# matter: the scan is a walk over a handful of records, no I/O to any device.
SCAN_INTERVAL_SECONDS = 30.0

# The escalation tier. "Offline" at 90 seconds is a fact; offline for hours
# is an incident, and it gets its own single line so an operator grepping the
# day's log meets the outage even if the transition warning scrolled away.
SILENT_AFTER_SECONDS = 4 * 3600.0

ONLINE = "online"
OFFLINE = "offline"
SILENT = "silent"


class PanelLivenessWatcher:
    def __init__(self, ctx) -> None:
        self._ctx = ctx
        # panel_id -> the tier last acted on, so every log line and MQTT
        # publish happens on a transition and never on a repeat.
        self._tiers: dict[str, str] = {}
        # The identity of the live alert set at the last look, so a push
        # happens when an alert crosses its delay — not just when a panel
        # crosses a tier — and never merely because durations aged.
        self._live: set[tuple[str, str]] | None = None
        self._task: asyncio.Task | None = None

    # --- running -----------------------------------------------------------

    async def start(self, *, interval: float = SCAN_INTERVAL_SECONDS) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._loop(interval))

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self, interval: float) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                self.tick()
            except Exception:  # noqa: BLE001 — one bad scan must not stop the watch
                log.exception("panel_liveness_tick_failed")

    # --- the scan ----------------------------------------------------------

    def tick(self) -> list[tuple[str, str]]:
        """Scan the fleet once. Returns the transitions acted on.

        The return value is the contract the tests hold: everything loud —
        log lines, availability publishes — happens for exactly the
        transitions returned, so "a second tick returns nothing" *is* the
        once-per-transition guarantee.
        """
        transitions: list[tuple[str, str]] = []
        seen_ids: set[str] = set()
        for panel in self._ctx.panels.list():
            seen_ids.add(panel.id)
            try:
                transition = self._scan(panel)
            except Exception:  # noqa: BLE001 - one bad panel must not stop the rest
                log.exception("panel_liveness_panel_failed", panel=panel.id)
                continue
            if transition is not None:
                transitions.append(transition)
        # A deleted panel must not keep a tier, or re-registering the same id
        # would inherit a transition state from a machine that no longer exists.
        for gone in set(self._tiers) - seen_ids:
            self._tiers.pop(gone, None)
        self._push_alerts(bool(transitions))
        return transitions

    def _scan(self, panel) -> tuple[str, str] | None:
        """One panel's tier, acted on if it moved. Returns the transition."""
        age = panel.liveness_age_seconds
        # Someone's own app (#90) is opened when they want it: a phone in a
        # pocket is not a screen gone dark.
        if age is None or getattr(panel, "use", "room") == "personal":
            # Never reported: a panel awaiting its install is not an
            # outage, and alerting on it would teach people to dismiss
            # the alert that matters.
            self._tiers.pop(panel.id, None)
            return None
        if age < OFFLINE_AFTER_SECONDS:
            tier = ONLINE
        elif age < SILENT_AFTER_SECONDS:
            tier = OFFLINE
        else:
            tier = SILENT
        was = self._tiers.get(panel.id)
        if tier == was:
            return None
        self._tiers[panel.id] = tier
        if tier == ONLINE and was is None:
            # First sight of a healthy panel — a baseline, not an event.
            return None
        self._act(panel, tier, was)
        return (panel.id, tier)

    def _act(self, panel, tier: str, was: str | None) -> None:
        if tier == ONLINE:
            # No availability publish: the heartbeat that made it online
            # already published `online` itself (api/agent.py, fully/bridge.py).
            log.info("panel_back_online", panel=panel.id)
            return
        if tier == SILENT:
            log.warning(
                "panel_silent",
                panel=panel.id,
                hours=round((panel.liveness_age_seconds or 0) / 3600, 1),
                last_seen=panel.liveness_seen,
            )
        else:
            log.warning(
                "panel_offline",
                panel=panel.id,
                last_seen=panel.liveness_seen,
                hint=(
                    "The panel's keeper has stopped reporting. A browser "
                    "socket may still look connected; it is not evidence."
                ),
            )
        if was in (None, ONLINE) and panel.kind == "agent":
            # The retained availability topic said `online` forever, because
            # only heartbeats ever published and a dead panel sends none.
            # Fully tablets are skipped: their bridge publishes `offline`
            # itself the moment a poll fails, and two writers on one retained
            # topic is how a topic starts lying.
            self._ctx.mqtt.publish_availability(panel.id, False)

    # --- the alert source --------------------------------------------------

    def alert_states(self) -> dict[str, dict]:
        """Every registered panel as a pseudo-entity for the alert engine.

        `panel.<id>` with state `online`/`offline`, shaped exactly like a Home
        Assistant state so `AlertRule.matches` and the engine's delay
        machinery apply unchanged. Panels that have never reported are left
        out, same reasoning as the scan. Recomputed from the store on every
        call rather than cached from the last tick — the engine drops timers
        for entities that vanish, so this view must never flicker.
        """
        states: dict[str, dict] = {}
        for panel in self._ctx.panels.list():
            if panel.liveness_seen is None or getattr(panel, "use", "room") == "personal":
                continue
            states[f"panel.{panel.id}"] = {
                "state": ONLINE if panel.is_online else OFFLINE,
                "attributes": {"friendly_name": panel.name},
            }
        return states

    def _push_alerts(self, transitioned: bool) -> None:
        """Push the alert set when this scan could have changed it.

        A panel pseudo-entity has no state-change event, so nothing else
        triggers the alert watcher's usual debounced push — neither when a
        panel crosses a tier nor, crucially, ten minutes later when its alert
        crosses the rule's delay. Comparing the *identity* of the live set
        (rule + entity, never the aging `seconds`) is what catches the delay
        expiring between transitions without re-sending an unchanged wall
        every scan.
        """
        watcher = getattr(self._ctx, "alert_watcher", None)
        if watcher is None:
            return
        live = {
            (alert.get("rule_id"), alert.get("entity_id"))
            for alert in watcher.current()
        }
        if transitioned or live != self._live:
            self._live = live
            watcher.push()
