"""Battery care for wall tablets: a charge band, and saying when it goes wrong.

A tablet on a wall is plugged in for years, and a lithium battery held at
100% that long swells — sometimes enough to lift the glass off the frame.
`Panel.battery_care` says how it is kept off 100%:

- `builtin` (the default): the tablet's own charge limit, switched on over
  ADB (panels/charge_limit.py). Nothing to do here but the alerts — and to
  put a plug left off by smart plug mode back on, or the tablet would starve.
- `smart_plug`: with the panel's charger on a smart plug
  (`Panel.charger_switch`, a Home Assistant switch), this keeps the charge
  in a band: the plug off at `charge_high`, on again at `charge_low`. The
  band is the hysteresis, and a command is not repeated or reversed within
  `SETTLE_SECONDS`, so a plug that is slow to report its new state is never
  clicked back and forth.
- `off`: nothing is switched, and only heat and health are alerted on.

Three things are said through the alert engine, as a `panel_battery.<id>`
pseudo-entity beside the liveness watcher's `panel.<id>` (the seeded
`panel_battery` rule watches them):

- **hot**: the battery at `HOT_C` or above.
- **not charging**, for `NOT_CHARGING_SECONDS`. On a smart plug: the plug is
  on and the tablet says "not plugged" — a cable out, a dead charger, a plug
  that did not switch. With the tablet's own limit: plugged in, not
  charging, and well under the limit. Plugged and not charging near the
  limit is the limit holding the charge, which is the point of it.
- **poor health**: Android's own battery health is anything but `good`.

Only panels whose app reports a battery appear; everything is in memory and
re-learned from the next report after a restart.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from homeframe.core.logging import get_logger
from homeframe.models.panel import Panel
from homeframe.panels import charge_limit

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

log = get_logger(__name__)

HOT_C = 45.0
NOT_CHARGING_SECONDS = 10 * 60
# Long enough for a plug to switch and Home Assistant to say so, and for the
# tablet's next report or two to show the charge turning.
SETTLE_SECONDS = 5 * 60

DOMAIN = "panel_battery"
OK = "ok"
HOT = "hot"
NOT_CHARGING = "not_charging"
POOR_HEALTH = "poor_health"

_SAID = {
    HOT: "{name}: the tablet's battery is hot",
    NOT_CHARGING: "{name}: the tablet is not charging although its plug is on",
    POOR_HEALTH: "{name}: the tablet's battery health is poor",
}
# Not charging with the tablet's own limit: there is no plug to speak of.
_SAID_PLUGGED = "{name}: the tablet is plugged in but not charging"


def _said(panel: Panel, problem: str) -> str:
    if problem == NOT_CHARGING and panel.battery_care == "builtin":
        return _SAID_PLUGGED
    return _SAID.get(problem, "{name}")


class BatteryCare:
    def __init__(self, ctx: AppContext, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._ctx = ctx
        self._clock = clock
        # panel id -> (service, when) of the last plug command we sent.
        self._sent: dict[str, tuple[str, float]] = {}
        # panel id -> since when the tablet should have been charging and
        # was not (see `_track_not_charging`).
        self._stalled_since: dict[str, float] = {}
        # panel id -> the charger entity we hold interest in.
        self._watching: dict[str, str] = {}

    # --- the band ---------------------------------------------------------

    def wanted(self, panel: Panel) -> str | None:
        """`turn_off`, `turn_on`, or `None` inside the band (or nothing to go on)."""
        android = panel.android
        if not panel.charger_switch or android is None or android.battery is None:
            return None
        if panel.battery_care == "builtin":
            # From smart plug mode to the tablet's own limit with the plug
            # left off: on again, or the tablet runs flat. Only a plug known
            # to be off; an unknown one is not clicked every few minutes.
            return "turn_on" if self._switch_state(panel.charger_switch) == "off" else None
        if panel.battery_care != "smart_plug":
            return None
        if android.battery >= panel.charge_high:
            return "turn_off"
        if android.battery <= panel.charge_low:
            return "turn_on"
        return None

    def _switch_state(self, entity_id: str) -> str | None:
        states = getattr(self._ctx, "states", None)
        held = states.get(entity_id) if states is not None else None
        return (held or {}).get("state")

    async def _watch(self, panel: Panel) -> None:
        """Hold interest in the panel's plug, so its state streams here."""
        entity = panel.charger_switch
        was = self._watching.get(panel.id)
        if was == entity:
            return
        states = getattr(self._ctx, "states", None)
        if states is None:
            return
        try:
            if was:
                await states.release([was])
            if entity:
                await states.acquire([entity], wait_timeout=0.5)
        except Exception as exc:  # noqa: BLE001 - no HA yet: commands still go out
            log.debug("battery_watch_failed", panel=panel.id, error=str(exc))
            return
        if entity:
            self._watching[panel.id] = entity
        else:
            self._watching.pop(panel.id, None)

    async def on_report(self, panel: Panel) -> str | None:
        """After a report: switch the plug if the charge left the band. The
        service called, or `None`."""
        await self._watch(panel)
        now = self._clock()
        self._track_not_charging(panel, now)
        service = self.wanted(panel)
        if service is None:
            return None
        entity = panel.charger_switch
        if self._switch_state(entity) == ("off" if service == "turn_off" else "on"):
            return None
        last = self._sent.get(panel.id)
        if last is not None and now - last[1] < SETTLE_SECONDS:
            # Said already, or said the opposite a moment ago: let the plug
            # and the charge settle before saying anything more.
            return None
        self._sent[panel.id] = (service, now)
        try:
            await self._ctx.services.call(
                "switch", service, target={"entity_id": entity}, caller=f"battery:{panel.id}"
            )
        except Exception as exc:  # noqa: BLE001 - HA down: tried again after the settle time
            log.warning("battery_switch_failed", panel=panel.id, service=service, error=str(exc))
            return None
        self._ctx.events.record(
            panel.id, "charger", service=service, battery=panel.android.battery
        )
        log.info("battery_charger_switched", panel=panel.id, service=service,
                 battery=panel.android.battery)
        return service

    def _should_be_charging(self, panel: Panel) -> bool:
        """Whether, right now, this tablet not charging is a fault — by mode."""
        android = panel.android
        if android is None:
            return False
        if panel.battery_care == "smart_plug":
            if not panel.charger_switch:
                return False
            state = self._switch_state(panel.charger_switch)
            last = self._sent.get(panel.id)
            plug_on = state == "on" or (state is None and last is not None and last[0] == "turn_on")
            return plug_on and android.plugged is False
        if panel.battery_care == "builtin":
            # Plugged in and saying it is not charging: near the limit that
            # is the limit holding; well under it, the charger has stopped.
            # An app too old to say whether it is charging says nothing here.
            limit = charge_limit.limit_for(panel) or charge_limit.DEFAULT_LIMIT
            return (
                android.plugged is True
                and android.charging is False
                and android.battery is not None
                and android.battery < limit - charge_limit.HOLD_MARGIN
            )
        return False

    def _track_not_charging(self, panel: Panel, now: float) -> None:
        if self._should_be_charging(panel):
            self._stalled_since.setdefault(panel.id, now)
        else:
            self._stalled_since.pop(panel.id, None)

    # --- what is wrong ----------------------------------------------------

    def problem(self, panel: Panel) -> str:
        """The worst thing about this tablet's battery, or `ok`."""
        android = panel.android
        if android is None:
            return OK
        if android.battery_temp_c is not None and android.battery_temp_c >= HOT_C:
            return HOT
        since = self._stalled_since.get(panel.id)
        if (
            since is not None
            and self._clock() - since >= NOT_CHARGING_SECONDS
            # Still a fault under the mode it has now (it may have changed
            # since the last report).
            and self._should_be_charging(panel)
        ):
            return NOT_CHARGING
        health = (android.battery_health or "").lower()
        if health and health not in ("good", "unknown"):
            return POOR_HEALTH
        return OK

    def alert_states(self) -> dict[str, dict[str, Any]]:
        """Each reporting tablet as `panel_battery.<id>`, shaped like an HA state.

        The friendly name carries the sentence, so the seeded rule's `{name}`
        says which tablet and what is wrong with it.
        """
        states: dict[str, dict[str, Any]] = {}
        for panel in self._ctx.panels.list():
            if panel.android is None or panel.android.battery is None:
                continue
            problem = self.problem(panel)
            states[f"{DOMAIN}.{panel.id}"] = {
                "state": problem,
                "attributes": {
                    "friendly_name": _said(panel, problem).replace("{name}", panel.name)
                },
            }
        return states

    def forget(self, panel_id: str) -> None:
        self._sent.pop(panel_id, None)
        self._stalled_since.pop(panel_id, None)
