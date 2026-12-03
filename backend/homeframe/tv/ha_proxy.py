"""Home Assistant for a TV, through the screens server (plan Phase 4).

A TV used to hold its own HA token and talk to HA directly. In `proxy` mode it asks
over its screens socket instead, and this is the other end:

  ha_subscribe {entity_ids}            -> ha_states {a: {id: {s, a, lc}}}, then changes (a | r)
  ha_call {id, domain, service,        -> ha_result {id, ok, error?, response?}
           service_data, target?,
           return_response?}
  ha_forecast {id, entity_id, kind}    -> ha_result {id, ok, forecast}
  ha_calendar {id, entity_ids,         -> ha_result {id, ok, events}
               start, end}

States go out in HA's own compressed `subscribe_entities` shape (`a` = full state as
`{s, a, lc}`, `r` = removed ids), so the TV's existing parser takes them unchanged.

A TV may only act on what it watches (the entities it subscribed), run its own scripts
(`homeframe_*`, and the reminder buttons on its alert chips) and read the music library:
a leaked TV token is a remote for one TV's controls, not a key to the house. Reads are
its subscription, its weather and its calendars.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from homeframe.core.calendar_filter import shown
from homeframe.core.logging import get_logger
from homeframe.ha.entity_ids import valid_entity_id
from homeframe.ha.service import ServiceCallError

log = get_logger(__name__)

MAX_ENTITIES = 400
# What a TV may call, by domain: these act on an entity it watches...
ENTITY_DOMAINS = {
    "light", "switch", "fan", "cover", "climate", "media_player", "scene", "button",
    "input_boolean", "input_button", "lock", "timer", "remote", "vacuum", "homeassistant",
    "music_assistant", "weather",
}
# ...and these on nothing in particular, only under these names.
SCRIPT_PREFIXES = ("homeframe_", "reminder_act_")
FREE_SERVICES = {("music_assistant", "search"), ("music_assistant", "get_library")}

_ctx: Any = None


def bind(ctx: Any) -> None:
    global _ctx
    _ctx = ctx


def _compressed(state: dict[str, Any] | None) -> dict[str, Any]:
    state = state or {}
    lc = state.get("last_changed")
    if isinstance(lc, str):
        try:
            lc = datetime.fromisoformat(lc.replace("Z", "+00:00")).timestamp()
        except ValueError:
            lc = 0
    return {"s": state.get("state"), "a": state.get("attributes") or {}, "lc": lc or 0}


class TvHaSession:
    """One TV's view of Home Assistant through the server, for the life of its socket."""

    def __init__(
        self,
        tv_id: str,
        send: Callable[[dict[str, Any]], Awaitable[None]],
        renamed_scripts: Callable[[], set[str]] = set,
    ) -> None:
        self.tv_id = tv_id
        self._send = send
        # The house's scripts for the TVs' actions (ha/hooks.py).
        self._renamed_scripts = renamed_scripts
        self._ids: set[str] = set()
        self._unlisten: Callable[[], None] | None = None

    # --- states ------------------------------------------------------------

    async def subscribe(self, entity_ids: list[Any]) -> None:
        if _ctx is None or _ctx.states is None:
            return
        wanted = {str(e) for e in entity_ids if isinstance(e, str) and valid_entity_id(e)}
        wanted = set(sorted(wanted)[:MAX_ENTITIES])
        old = self._ids
        self._ids = wanted
        await _ctx.states.acquire(wanted - old)
        await _ctx.states.release(old - wanted)
        if self._unlisten is None:
            self._unlisten = _ctx.states.listen(self._on_changes)
        held = _ctx.states.get_many(wanted)
        await self._send({"type": "ha_states", "a": {k: _compressed(v) for k, v in held.items()}})

    def _on_changes(self, changes: dict[str, Any]) -> None:
        mine = {k: v for k, v in changes.items() if k in self._ids}
        if not mine:
            return
        added = {k: _compressed(v) for k, v in mine.items() if v is not None}
        removed = [k for k, v in mine.items() if v is None]
        msg: dict[str, Any] = {"type": "ha_states"}
        if added:
            msg["a"] = added
        if removed:
            msg["r"] = removed
        asyncio.get_running_loop().create_task(self._safe_send(msg))

    async def _safe_send(self, msg: dict[str, Any]) -> None:
        try:
            await self._send(msg)
        except Exception as exc:  # noqa: BLE001 - the socket is going; close() tidies up
            log.debug("tv_ha_send_failed", tv=self.tv_id, error=str(exc))

    # --- calls -------------------------------------------------------------

    def allowed(self, domain: str, service: str, data: dict[str, Any]) -> str | None:
        """None if this TV may make the call, else why not."""
        if domain == "script":
            name = service if service not in ("turn_on", "toggle") else str(
                data.get("entity_id", "")).removeprefix("script.")
            if name.startswith(SCRIPT_PREFIXES) or name in self._renamed_scripts():
                return None
            return f"script {name!r} is not a TV script"
        if (domain, service) in FREE_SERVICES:
            return None
        if domain not in ENTITY_DOMAINS:
            return f"domain {domain!r} is not for a TV"
        targets = data.get("entity_id")
        ids = [targets] if isinstance(targets, str) else list(targets or [])
        if not ids:
            return "a TV call must name its entity"
        outside = [e for e in ids if e not in self._ids]
        if outside:
            return f"not this TV's: {', '.join(map(str, outside[:3]))}"
        return None

    async def call(self, msg: dict[str, Any]) -> dict[str, Any]:
        domain, service = str(msg.get("domain") or ""), str(msg.get("service") or "")
        data = dict(msg.get("service_data") or {})
        target = dict(msg.get("target") or {})
        if target.get("entity_id") and "entity_id" not in data:
            data["entity_id"] = target.pop("entity_id")
        why = self.allowed(domain, service, data)
        if why:
            log.warning("tv_ha_call_refused", tv=self.tv_id, call=f"{domain}.{service}", why=why)
            return {"ok": False, "error": why}
        # The TV's profile (docs/PERMISSIONS.md), here too: the calls that wait
        # for an answer go straight to Home Assistant, past the funnel's own check.
        try:
            check = getattr(_ctx.services, "check", None)
            if check is not None:
                check(f"tv:{self.tv_id}", domain, service, data, target)
        except ServiceCallError as exc:
            return {"ok": False, "error": exc.message, "code": exc.code,
                    **({"reason": exc.reason} if getattr(exc, "reason", None) else {})}
        if msg.get("return_response"):
            response = await _ctx.ha.send_command(
                "call_service", domain=domain, service=service, service_data=data,
                **({"target": target} if target else {}), return_response=True,
            )
            return {"ok": True, "response": (response or {}).get("response")}
        result = await _ctx.services.call(
            domain, service, service_data=data, target=target or None, caller=f"tv:{self.tv_id}"
        )
        return {"ok": result.ok, **({"error": result.error} if result.error else {})}

    async def forecast(self, msg: dict[str, Any]) -> dict[str, Any]:
        entity = str(msg.get("entity_id") or "")
        if not entity.startswith("weather.") or not valid_entity_id(entity):
            return {"ok": False, "error": "not a weather entity"}
        kind = msg.get("kind") if msg.get("kind") in ("daily", "hourly", "twice_daily") else "daily"
        response = await _ctx.ha.send_command(
            "call_service", domain="weather", service="get_forecasts",
            target={"entity_id": entity}, service_data={"type": kind}, return_response=True,
        )
        forecast = (((response or {}).get("response") or {}).get(entity) or {}).get("forecast")
        return {"ok": True, "forecast": forecast or []}

    async def calendar(self, msg: dict[str, Any]) -> dict[str, Any]:
        ids = [e for e in (msg.get("entity_ids") or []) if isinstance(e, str)
               and e.startswith("calendar.") and valid_entity_id(e)][:12]
        if not ids:
            return {"ok": True, "events": []}
        now = datetime.now(UTC)
        try:
            start = datetime.fromisoformat(str(msg.get("start"))) if msg.get("start") else now
            end = (
                datetime.fromisoformat(str(msg.get("end")))
                if msg.get("end")
                else start + timedelta(days=2)
            )
        except ValueError:
            return {"ok": False, "error": "bad start or end"}
        end = min(end, start + timedelta(days=14))
        response = await _ctx.ha.send_command(
            "call_service", domain="calendar", service="get_events",
            target={"entity_id": ids},
            service_data={"start_date_time": start.isoformat(), "end_date_time": end.isoformat()},
            return_response=True,
        )
        events = []
        hide = _ctx.appearance.get().calendar_hide
        for entity_id, payload in (((response or {}).get("response")) or {}).items():
            for event in (payload or {}).get("events", []):
                if shown(event, hide):
                    events.append({**event, "entity_id": entity_id})
        return {"ok": True, "events": events}

    async def handle(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "ha_subscribe":
            await self.subscribe(list(msg.get("entity_ids") or []))
            return
        handlers = {
            "ha_call": self.call, "ha_forecast": self.forecast, "ha_calendar": self.calendar,
        }
        if kind not in handlers:
            return
        try:
            out = await handlers[kind](msg)
        except Exception as exc:  # noqa: BLE001 - HA down or a bad request: say so to the TV
            out = {"ok": False, "error": str(exc)[:200]}
        await self._send({"type": "ha_result", "id": msg.get("id"), **out})

    async def close(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        if _ctx is not None and _ctx.states is not None and self._ids:
            await _ctx.states.release(self._ids)
        self._ids = set()
