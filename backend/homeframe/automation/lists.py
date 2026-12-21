"""Actions on the household's lists, notes, timers and countdowns (scope `lists`;
removing a countdown needs `delete`).

A list item goes through the same to-do services a screen's list tile calls
(`ctx.services`, rate limited per key), so a Homeframe list and a Home
Assistant to-do list are handled alike (standalone/hub.py answers its own).
The only Home Assistant services this layer ever calls are these, and only on
a `todo.` entity (automation/safety.py).
"""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, Field, model_validator

from homeframe.automation.core import ActionError, Caller, action
from homeframe.automation.scopes import DELETE, LISTS
from homeframe.automation.screens import rooms_field
from homeframe.automation.targets import rooms_or_all
from homeframe.core.logging import get_logger

log = get_logger(__name__)

TIMER_SLUG = "timer"  # what a timer with no recipe is filed under (pages/window-timers.js)


# --- lists ----------------------------------------------------------------------


def lists_of(ctx: Any) -> list[dict[str, Any]]:
    """Every list a screen can show: Homeframe's own, then Home Assistant's."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for local in ctx.local.config().lists:
        out.append({
            "id": local.entity_id, "name": local.name, "source": "homeframe",
            "open": sum(1 for i in local.items if i.status == "needs_action"),
        })
        seen.add(local.entity_id)
    try:
        entities = ctx.registry.search(domains=["todo"], include_local=False)
    except Exception:  # noqa: BLE001 - no registry yet is no Home Assistant lists
        entities = []
    for entity in entities:
        if entity.entity_id in seen:
            continue
        state = ctx.states.get(entity.entity_id) or {}
        name = getattr(entity, "name", None) or (state.get("attributes") or {}).get(
            "friendly_name") or entity.entity_id
        try:
            open_items = int(state.get("state"))
        except (TypeError, ValueError):
            open_items = None
        out.append({"id": entity.entity_id, "name": name, "source": "home_assistant",
                    "open": open_items})
    return out


#: What a task can carry beyond its words and state, when its list has it.
TASK_FIELDS = ("due", "priority", "parent")


def find_list(ctx: Any, wanted: str) -> dict[str, Any]:
    """A list by its id (`todo.shopping`), its Homeframe id or its name."""
    key = wanted.strip().lower()
    lists = lists_of(ctx)
    for candidate in lists:
        if key in (candidate["id"].lower(), candidate["id"].lower().removeprefix("todo.")):
            return candidate
    for candidate in lists:
        if str(candidate["name"]).strip().lower() == key:
            return candidate
    for candidate in lists:
        if candidate["id"].lower().endswith("_" + key):
            return candidate
    names = ", ".join(str(c["name"]) for c in lists) or "none"
    raise ActionError(f"There is no list called {wanted!r}. The lists: {names}.", status=404)


async def list_items(ctx: Any, entity_id: str) -> list[dict[str, Any]]:
    from homeframe.ha.errors import HAError, HANotConnected

    try:
        result = await ctx.ha.send_command(
            "call_service", domain="todo", service="get_items",
            target={"entity_id": entity_id}, service_data={}, return_response=True,
        )
    except HANotConnected as exc:
        raise ActionError("Home Assistant is not connected, so its lists cannot be read.",
                          status=503) from exc
    except HAError as exc:
        raise ActionError(f"The list could not be read: {exc}", status=502) from exc
    response = (result or {}).get("response", {}) if isinstance(result, dict) else {}
    items = (response.get(entity_id) or {}).get("items", []) if response else []
    return [
        {"uid": item.get("uid"), "summary": item.get("summary"), "status": item.get("status"),
         # A task manager's due date, priority and parent task, only when it has them (#239).
         **{k: item[k] for k in TASK_FIELDS if isinstance(item.get(k), str) and item[k]},
         # Changed here, not yet taken by its task manager (standalone/hub.py).
         **({"waiting": True} if item.get("waiting") is True else {})}
        for item in items if isinstance(item, dict)
    ]


async def _todo(ctx: Any, caller: Caller, service: str, entity_id: str, data: dict) -> None:
    from homeframe.ha.service import ServiceCallError

    if not entity_id.startswith("todo."):
        raise ActionError("That is not a list.")
    try:
        result = await ctx.services.call(
            "todo", service, target={"entity_id": entity_id}, service_data=data,
            caller=caller.actor,
        )
    except ServiceCallError as exc:
        raise ActionError(str(exc), status=429 if exc.code == "rate_limited" else 422) from exc
    if not result.ok:
        raise ActionError(result.error or "The list did not take the change.", status=502)


class ItemBody(BaseModel):
    list: str = Field(min_length=1, max_length=255,
                      description="The list: its id (todo.shopping) or its name (Shopping).")
    item: str = Field(min_length=1, max_length=255, description="The item's words.")


@action(
    "add_list_item", scope=LISTS, model=ItemBody, title="Add to a list",
    description="""Add one item to a list (shopping, to-do). Use the lists' names as the
    household sees them; read the lists first if unsure which exist.""",
    said="added to a list", target=lambda b: b.list,
)
async def add_list_item(ctx: Any, body: ItemBody, caller: Caller) -> dict[str, Any]:
    found = find_list(ctx, body.list)
    await _todo(ctx, caller, "add_item", found["id"], {"item": body.item.strip()})
    return {"ok": True, "list": found["id"], "item": body.item.strip()}


class TickBody(ItemBody):
    done: bool = Field(default=True, description="true ticks it off; false puts it back.")


@action(
    "complete_list_item", scope=LISTS, model=TickBody, title="Tick off a list item",
    description="""Tick an item off a list (or, with done false, put it back). Ticked items
    stay on the list for a while and can be put back, so prefer this to removing.""",
    idempotent=True, said="ticked off a list item", target=lambda b: b.list,
)
async def complete_list_item(ctx: Any, body: TickBody, caller: Caller) -> dict[str, Any]:
    found = find_list(ctx, body.list)
    status = "completed" if body.done else "needs_action"
    data = {"item": body.item.strip(), "status": status}
    await _todo(ctx, caller, "update_item", found["id"], data)
    return {"ok": True, "list": found["id"], "item": body.item.strip(), "status": status}


@action(
    "remove_list_item", scope=LISTS, model=ItemBody, title="Remove a list item",
    description="""Remove an item from a list for good. Only when asked to remove it;
    to mark it bought or done, tick it off instead.""",
    destructive=True, said="removed a list item", target=lambda b: b.list,
)
async def remove_list_item(ctx: Any, body: ItemBody, caller: Caller) -> dict[str, Any]:
    found = find_list(ctx, body.list)
    await _todo(ctx, caller, "remove_item", found["id"], {"item": body.item.strip()})
    return {"ok": True, "list": found["id"], "item": body.item.strip()}


# --- notes ---------------------------------------------------------------------------


class NoteBody(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    rooms: list[str] = rooms_field()
    hours: float = Field(default=24, ge=0, le=24 * 30,
                         description="How long it stays; 0 until removed.")


@action(
    "add_note", scope=LISTS, model=NoteBody, title="Leave a note",
    description="""A family note ("Pick up milk"), shown quietly by every screen in its rooms
    (all when none) until it expires.""",
    said="left a note",
)
async def add_note(ctx: Any, body: NoteBody, caller: Caller) -> dict[str, Any]:
    from homeframe.tv import notes

    note_id = notes.add(body.text.strip(), rooms_or_all(body.rooms), body.hours)
    await notes.changed(ctx)
    return {"ok": True, "id": note_id}


class NoteRef(BaseModel):
    id: str = Field(min_length=1, max_length=32, description="The note's id (see the notes).")


@action(
    "remove_note", scope=LISTS, model=NoteRef, title="Take a note down",
    description="Take a family note off the screens before it expires.",
    idempotent=True, said="took a note down", target=lambda b: b.id,
)
async def remove_note(ctx: Any, body: NoteRef, caller: Caller) -> dict[str, Any]:
    from homeframe.tv import notes

    if not any(note["id"] == body.id for note in notes.listing()):
        raise ActionError("There is no note with that id.", status=404)
    notes.remove(body.id)
    await notes.changed(ctx)
    return {"ok": True, "id": body.id}


# --- timers ----------------------------------------------------------------------------


class TimerBody(BaseModel):
    minutes: float | None = Field(default=None, gt=0, le=24 * 60)
    seconds: int | None = Field(default=None, ge=1, le=24 * 3600)
    label: str = Field(default="", max_length=80, description="Its name on the screens.")

    @model_validator(mode="after")
    def _one_length(self) -> TimerBody:
        if (self.minutes is None) == (self.seconds is None):
            raise ValueError("give minutes or seconds")
        return self

    @property
    def total(self) -> int:
        return int(round(self.minutes * 60)) if self.minutes is not None else int(self.seconds or 0)


def _length(seconds: int) -> str:
    if seconds % 60 == 0:
        return f"{seconds // 60} min"
    return f"{seconds} s"


@action(
    "start_timer", scope=LISTS, model=TimerBody, title="Start a timer",
    description="""A kitchen timer on every screen (the Timers sheet): it counts down on the
    server's clock and goes off as an alert on the screens when it ends.""",
    said="started a timer",
)
async def start_timer(ctx: Any, body: TimerBody, caller: Caller) -> dict[str, Any]:
    from homeframe.cook.service import CookError, cook_of

    seconds = body.total
    try:
        state = cook_of(ctx).start(
            slug=TIMER_SLUG, recipe="", step=0, key=_length(seconds)[:32],
            label=body.label.strip() or _length(seconds), seconds=seconds,
        )
    except CookError as exc:
        raise ActionError(str(exc), status=exc.status) from exc
    timers = state.get("timers") or []
    return {"ok": True, "timer": timers[-1] if timers else None}


class TimerRef(BaseModel):
    id: str = Field(min_length=1, max_length=32, description="The timer's id (see the timers).")


@action(
    "cancel_timer", scope=LISTS, model=TimerRef, title="Cancel a timer",
    description="Stop a running timer, or dismiss one that has gone off, on every screen.",
    said="canceled a timer", target=lambda b: b.id,
)
async def cancel_timer(ctx: Any, body: TimerRef, caller: Caller) -> dict[str, Any]:
    from homeframe.cook.service import CookError, cook_of

    try:
        await cook_of(ctx).cancel(body.id, caller=caller.actor)
    except CookError as exc:
        raise ActionError(str(exc), status=exc.status) from exc
    return {"ok": True, "id": body.id}


# --- countdowns ----------------------------------------------------------------------


class CountdownBody(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    date: str = Field(max_length=10, description="The day, as YYYY-MM-DD.")
    yearly: bool = Field(default=False, description="Every year on that day (a birthday).")
    show_days: int = Field(default=30, ge=1, le=366,
                           description="How many days ahead it starts showing.")
    emoji: str = Field(default="", max_length=8)


@action(
    "add_countdown", scope=LISTS, model=CountdownBody, title="Add a countdown",
    description="A day the household counts down to (a trip, a birthday), on the screens.",
    said="added a countdown", target=lambda b: b.title,
)
async def add_countdown(ctx: Any, body: CountdownBody, caller: Caller) -> dict[str, Any]:
    from homeframe.standalone.model import Countdown

    if len(ctx.local.config().countdowns) >= 100:
        raise ActionError("100 countdowns at most.")
    try:
        item = Countdown(id=uuid.uuid4().hex[:10], **body.model_dump())
    except ValueError as exc:
        raise ActionError("That date is not a real day.") from exc
    ctx.local.store.update(lambda config: config.countdowns.append(item))
    return {"ok": True, "countdown": item.model_dump(mode="json")}


class CountdownRef(BaseModel):
    id: str = Field(min_length=1, max_length=32, description="The countdown's id.")


@action(
    "remove_countdown", scope=DELETE, model=CountdownRef, title="Remove a countdown",
    description="Remove a countdown for good. Needs the delete scope.",
    destructive=True, said="removed a countdown", target=lambda b: b.id,
)
async def remove_countdown(ctx: Any, body: CountdownRef, caller: Caller) -> dict[str, Any]:
    if not any(c.id == body.id for c in ctx.local.config().countdowns):
        raise ActionError("There is no countdown with that id.", status=404)

    def drop(config: Any) -> None:
        config.countdowns = [c for c in config.countdowns if c.id != body.id]

    ctx.local.store.update(drop)
    return {"ok": True, "id": body.id}


# --- deleting a list: always to the trash ----------------------------------------


class DeleteListBody(BaseModel):
    list: str = Field(min_length=1, max_length=255,
                      description="The list: its id (todo.shopping) or its name (Shopping).")


@action(
    "delete_list", scope=DELETE, model=DeleteListBody, title="Delete a list",
    description="""Delete one of Homeframe's own shopping or to-do lists, with its items. It is
    kept in Settings → Activity for 30 days, where a person can put it back; say so. Lists
    that live in Home Assistant or a task manager cannot be deleted from here. Only when
    the household asked for exactly this list to go.""",
    destructive=True, said="deleted a list", target=lambda b: b.list,
)
async def delete_list(ctx: Any, body: DeleteListBody, caller: Caller) -> dict[str, Any]:
    from homeframe.storage.trash import trash_of

    found = find_list(ctx, body.list)
    local = next((c for c in ctx.local.config().lists if c.entity_id == found["id"]), None)
    if local is None:
        raise ActionError(
            f"{found['name']!r} lives in Home Assistant, not in Homeframe, so it cannot "
            "be deleted from here.", status=409)
    if local.source:
        raise ActionError(
            f"{found['name']!r} is kept in a task manager as well; delete it in the "
            "Homeframe admin so you do not lose the other copy by surprise.", status=409)
    # Kept before it goes, exactly as the admin's delete does (storage/trash.py).
    kept = trash_of(ctx).keep_list(local, by=caller.actor)

    def drop(config: Any) -> None:
        config.lists = [c for c in config.lists if c.id != local.id]

    ctx.local.store.update(drop)
    ctx.local.forget_list_sync(local.id)
    await ctx.local.sources_changed()
    return {"ok": True, "list": found["id"], "name": local.name, "undo": kept["id"],
            "kept_days": 30}
