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

And, in either mode (#241: Homeframe's own lists are the server's, so a TV
with its own token asks here too), its lists page:

  tv_lists {id}                        -> tv_answer {id, ok, lists: [{id, name,
                                           may_check, read, items: [{uid,
                                           summary, done}]}]}
  tv_list_check {id, list, uid, done}  -> tv_answer {id, ok, error?}
  tv_list_update {id, list, uid,       -> tv_answer {id, ok, error?}
                  due_date?, due_datetime?, priority?, parent?}

A list the TV may change also says which details its tasks can be given
(`fields`: due, due_time, priorities, parent; #239, the same reading as the
screens' todo-details.js), and an item changed here that its task manager has
not taken yet says so (`waiting`).

A list is shown only where the TV's profile may read it (`todo.get_items`),
and an item is ticked only where it may change it (`todo.update_item`), the
same check every screen's list goes through (docs/PERMISSIONS.md).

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
#: The most lists, and items in each, a TV's lists page is sent.
MAX_LISTS = 20
MAX_ITEMS = 200
#: Home Assistant's todo features: change an item, a due date, a due time.
TODO_UPDATE, TODO_DUE_DATE, TODO_DUE_DATETIME = 4, 16, 32
PRIORITIES = ("high", "medium", "low")
#: A task's details a TV may send, with Home Assistant's and Homeframe's names (api/ha_data.py).
DETAILS = ("due_date", "due_datetime", "priority", "parent")


def task_fields(state: dict[str, Any] | None) -> dict[str, Any]:
    """Which details a task on this list can be given (frontend todo-details.js
    `taskFields`): a due date and time from `supported_features`, priorities and
    a parent task from a Homeframe list's `task_fields` and `priorities`."""
    attributes = (state or {}).get("attributes") or {}
    try:
        features = int(attributes.get("supported_features") or 0)
    except (TypeError, ValueError):
        features = 0
    writable = bool(features & TODO_UPDATE)
    fields = attributes.get("task_fields")
    fields = fields if isinstance(fields, list) else []
    kept = attributes.get("priorities")
    kept = kept if isinstance(kept, list) else PRIORITIES
    priorities = [p for p in PRIORITIES if p in kept] if writable and "priority" in fields else []
    return {
        "due": writable and bool(features & TODO_DUE_DATE),
        "due_time": writable and bool(features & TODO_DUE_DATETIME),
        "priorities": priorities,
        "parent": writable and "parent" in fields,
    }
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

    # --- lists (#241) -------------------------------------------------------

    def _may(self, service: str, entity_id: str) -> bool:
        """May this TV's profile make this `todo.` call?"""
        check = getattr(getattr(_ctx, "services", None), "check", None)
        if check is None:
            return True
        try:
            check(f"tv:{self.tv_id}", "todo", service, {"entity_id": entity_id}, {})
        except ServiceCallError:
            return False
        return True

    async def lists(self, msg: dict[str, Any]) -> dict[str, Any]:
        """Every list the TV may read, with its items: Homeframe's own first,
        then Home Assistant's (automation/lists.py `lists_of`)."""
        from homeframe.automation.core import ActionError
        from homeframe.automation.lists import TASK_FIELDS, list_items, lists_of

        out: list[dict[str, Any]] = []
        for candidate in lists_of(_ctx):
            entity_id = str(candidate["id"])
            if not entity_id.startswith("todo.") or not self._may("get_items", entity_id):
                continue
            try:
                items = await list_items(_ctx, entity_id)
            except ActionError:
                items = None
            may_change = self._may("update_item", entity_id)
            states = getattr(_ctx, "states", None)
            out.append({
                "id": entity_id, "name": str(candidate["name"]),
                "may_check": may_change,
                **({"fields": task_fields(states.get(entity_id) if states else None)}
                   if may_change else {}),
                # Not read (Home Assistant away): the page says so, not "empty".
                "read": items is not None,
                "items": [
                    {"uid": str(item.get("uid") or ""), "summary": str(item.get("summary") or ""),
                     "done": item.get("status") == "completed",
                     # Due date, priority, parent task: only where the list has them (#239).
                     **{k: item[k] for k in TASK_FIELDS if item.get(k)},
                     # Changed here, not yet taken by its task manager: "waiting to sync".
                     **({"waiting": True} if item.get("waiting") is True else {})}
                    for item in (items or []) if item.get("uid")
                ][:MAX_ITEMS],
            })
            if len(out) >= MAX_LISTS:
                break
        return {"ok": True, "lists": out}

    async def list_check(self, msg: dict[str, Any]) -> dict[str, Any]:
        """Tick an item off (or back on), as the TV's profile allows."""
        from homeframe.automation.lists import lists_of

        entity_id = str(msg.get("list") or "")
        uid = str(msg.get("uid") or "")[:64]
        if not entity_id.startswith("todo.") or not valid_entity_id(entity_id) or not uid:
            return {"ok": False, "error": "bad list or item"}
        if entity_id not in {str(c["id"]) for c in lists_of(_ctx)}:
            return {"ok": False, "error": "no such list"}
        status = "needs_action" if msg.get("done") is False else "completed"
        try:
            result = await _ctx.services.call(
                "todo", "update_item", service_data={"item": uid, "status": status},
                target={"entity_id": entity_id}, caller=f"tv:{self.tv_id}",
            )
        except ServiceCallError as exc:
            return {"ok": False, "error": exc.message, "code": exc.code,
                    **({"reason": exc.reason} if getattr(exc, "reason", None) else {})}
        return {"ok": result.ok, **({"error": result.error} if result.error else {})}

    async def list_update(self, msg: dict[str, Any]) -> dict[str, Any]:
        """A task's due date, priority or parent task (#239), as the TV's profile
        allows; the service turns down what it cannot keep, in its own words."""
        from homeframe.automation.lists import lists_of

        entity_id = str(msg.get("list") or "")
        uid = str(msg.get("uid") or "")[:512]
        if not entity_id.startswith("todo.") or not valid_entity_id(entity_id) or not uid:
            return {"ok": False, "error": "bad list or item"}
        if entity_id not in {str(c["id"]) for c in lists_of(_ctx)}:
            return {"ok": False, "error": "no such list"}
        details: dict[str, Any] = {}
        for key in DETAILS:
            if key not in msg:
                continue
            value = msg[key]
            if value is not None and not isinstance(value, str):
                return {"ok": False, "error": f"bad {key}"}
            if key == "priority" and value not in (None, "", *PRIORITIES):
                return {"ok": False, "error": "bad priority"}
            limit = {"due_date": 10, "due_datetime": 40}.get(key, 512)
            if isinstance(value, str) and len(value) > limit:
                return {"ok": False, "error": f"bad {key}"}
            details[key] = value
        if not details:
            return {"ok": False, "error": "nothing to change"}
        try:
            result = await _ctx.services.call(
                "todo", "update_item", service_data={"item": uid, **details},
                target={"entity_id": entity_id}, caller=f"tv:{self.tv_id}",
            )
        except ServiceCallError as exc:
            return {"ok": False, "error": exc.message, "code": exc.code,
                    **({"reason": exc.reason} if getattr(exc, "reason", None) else {})}
        return {"ok": result.ok, **({"error": result.error} if result.error else {})}

    async def handle_tv(self, msg: dict[str, Any]) -> None:
        """`tv_lists`, `tv_list_check`, `tv_list_update`: answered as `tv_answer`."""
        handlers = {"tv_lists": self.lists, "tv_list_check": self.list_check,
                    "tv_list_update": self.list_update}
        handler = handlers.get(str(msg.get("type")))
        if handler is None:
            return
        try:
            out = await handler(msg)
        except Exception as exc:  # noqa: BLE001 - HA down or a bad request: say so to the TV
            log.info("tv_lists_failed", tv=self.tv_id, error=str(exc)[:200])
            out = {"ok": False, "error": str(exc)[:200]}
        await self._send({"type": "tv_answer", "id": msg.get("id"), **out})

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
