"""The phone app's quick add, its widgets' data and its offline queue (#127).

Someone's own Homeframe app (#90, panels/personal.py) adds things without
opening the board: an event, a list item or a meal from the app's **Quick add**
or a launcher shortcut, and a chore ticked from the home-screen widget. Each is
one *action*, and every action goes through the same doors a tap on the wall
does, as the app's own caller (`panel:<id>`):

- an event is `calendar.create_event` and a list item `todo.add_item`, through
  the service funnel (ha/service.py), so the person's permissions profile, and
  the device's own if it was given one, decide (a Kid's phone adds to the
  shopping list but not to a calendar: docs/PERMISSIONS.md);
- a meal is Mealie's meal plan, as the wall's planner adds one;
- a chore is the chart's `set_done`, as its person (the chores' own rule for
  someone's own app, api/chores.py `_actor`); a chore up for grabs (#136) is
  the chart's `claim`, for the person, who gets its points; a pet fed (or that
  feeding taken back) is the chart's `feed`, by the person, as the wall's "fed"
  button;
- a task is a list item with a due date, on a list that keeps them (a list
  that does not gets the item without one);
- a message is the messages service's `send` (messages/service.py), from the
  person, to someone in the household or a room, on the screens they chose
  (route.py "Chosen screens"). A Kid's phone messages a person, as a Kid's
  voice does (voice/message.py): never a room, and no screens chosen, since a
  room's screens are anybody's; a Guest's does not message at all.

**The offline queue.** The phone keeps what it could not send and sends it again
when it has a connection. A retry can follow an answer that never arrived, so
each action carries the phone's own id for it (`client_id`) and is done once:
the answer kept for that id is given again (`_Done`). The server's state is the
one truth; the phone shows what it queued until the next poll says otherwise,
so the wall and the phone come back to the same state.

**Smart defaults** (`choices`): today, the person's own calendar (the first of
theirs that takes new events), the shopping list (the list the meal plan
shops to), dinner. Nothing is offered that the person may not do.
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import date
from http import HTTPStatus
from typing import Any

from homeframe.core.errors import Invalid, ServiceError
from homeframe.core.logging import get_logger
from homeframe.storage.json_store import RecordNotFound

log = get_logger(__name__)

#: Kept per app: the answers to its last actions, for a queue's retry.
DONE_KEEP = 200
#: How long an action's answer is kept for a retry (a phone away for a week).
DONE_TTL_S = 14 * 24 * 3600
DONE_COLLECTION = "personal_actions"
#: A client id: what the phone makes up per action (a UUID, or hex).
CLIENT_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
#: The house's states, read at most this often for the household widget.
STATES_TTL_S = 60.0
#: Open things the household widget names at most (the rest are a count).
OPEN_NAMED = 3
TITLE_MAX = 200
LIST_MAX = 30
SCREENS_MAX = 40
DEFAULT_LIST = "todo.shopping_list"
DEFAULT_SLOT = "dinner"
#: What counts as "open" on the household widget: doors, windows, the garage.
OPEN_CLASSES = frozenset({"door", "garage_door", "window", "opening"})
OPEN_COVERS = frozenset({"garage", "door", "gate"})
#: Profiles that are not told what is open (a door or the garage is a
#: sensitive thing for them: permissions/model.py NEVER_SENSITIVE).
NOT_TOLD_OPEN = frozenset({"kid", "guest"})


class Refused(ServiceError):
    """The person's profile does not allow it (403), said in words."""

    status = HTTPStatus.FORBIDDEN


# --- whose, and what they may do ---------------------------------------------------


def _owner(ctx: Any, panel: Any) -> Any:
    from homeframe.panels.personal import owner

    account = owner(ctx, panel)
    if account is None:
        raise Invalid("This app is not someone's own. Choose whose it is in the admin.")
    return account


def caller(panel: Any) -> str:
    return f"panel:{panel.id}"


def _policies(ctx: Any, panel: Any) -> list[Any]:
    permissions = getattr(ctx, "permissions", None)
    if permissions is None:
        return []
    try:
        return list(permissions.policies_for(caller(panel)))
    except Exception:  # noqa: BLE001 - a profile that cannot be read restricts nothing new
        log.exception("quick_policies_failed", panel=panel.id)
        return []


def may(policies: list[Any], domain: str) -> bool:
    """Whether every policy that applies lets this caller use `domain` at all
    (the funnel still checks each call: rooms, hours, the entity itself)."""
    for policy in policies:
        if getattr(policy, "ended", False):
            return False
        domains = getattr(policy, "domains", None)
        if domains is not None and domain not in domains:
            return False
    return True


def _ended(policies: list[Any]) -> bool:
    return any(getattr(p, "ended", False) for p in policies)


def _profiles(policies: list[Any]) -> set[str]:
    return {str(getattr(p, "profile", "")) for p in policies}


# --- the house's states, for what the server does not hold -------------------------

async def states(ctx: Any) -> dict[str, dict[str, Any]]:
    """Every state Home Assistant has, by entity id, read at most once a
    minute: the doors a board never showed are not in the server's own cache."""
    held = getattr(ctx, "_quick_states", None)
    now = time.monotonic()
    if held and now - held[0] < STATES_TTL_S:
        return held[1]
    try:
        found = await ctx.ha.send_command("get_states")
    except Exception as exc:  # noqa: BLE001 - Home Assistant away is no states
        log.info("quick_states_unavailable", error=str(exc))
        return held[1] if held else {}
    out = {
        str(s.get("entity_id")): s
        for s in (found or [])
        if isinstance(s, dict) and s.get("entity_id")
    }
    ctx._quick_states = (now, out)
    return out


async def _state(ctx: Any, entity_id: str) -> dict[str, Any] | None:
    held = ctx.states.get(entity_id) if getattr(ctx, "states", None) is not None else None
    if held is not None:
        return held
    return (await states(ctx)).get(entity_id)


def _name(state: dict[str, Any] | None, entity_id: str, fallback: str = "") -> str:
    said = str(((state or {}).get("attributes") or {}).get("friendly_name") or "")
    return (said or fallback or entity_id.split(".", 1)[-1].replace("_", " ").capitalize())[:80]


def _entities(ctx: Any, domain: str) -> list[Any]:
    registry = getattr(ctx, "registry", None)
    if registry is None:
        return []
    try:
        found = registry.search("", domains=[domain], include_local=True)
    except Exception:  # noqa: BLE001 - no registry yet is nothing to offer
        return []
    return [e for e in found if not getattr(e, "disabled", False)]


# --- the choices: what Quick add and Share offer ------------------------------------


def _record(ctx: Any, account: Any) -> Any:
    from homeframe.models.person import person_id_for

    entity_id = getattr(account, "person_entity_id", None)
    if not entity_id:
        return None
    try:
        return ctx.people.get(person_id_for(entity_id))
    except Exception:  # noqa: BLE001 - no person record is no calendars of theirs
        return None


async def _calendars(ctx: Any, account: Any) -> tuple[list[dict[str, Any]], str | None]:
    """The calendars that take new events: theirs first, then the house's."""
    from homeframe.core import calendar_edit

    record = _record(ctx, account)
    theirs = list(record.own_calendars) if record is not None else []
    known = {e.entity_id: e for e in _entities(ctx, "calendar")}
    out: list[dict[str, Any]] = []
    for entity_id in dict.fromkeys([*theirs, *known]):
        state = await _state(ctx, entity_id)
        if "create" not in calendar_edit.supported(state):
            continue
        info = known.get(entity_id)
        out.append({
            "id": entity_id,
            "name": _name(state, entity_id, getattr(info, "name", "") or ""),
            "mine": entity_id in theirs,
        })
        if len(out) >= LIST_MAX:
            break
    default = next((c["id"] for c in out if c["mine"]), out[0]["id"] if out else None)
    return out, default


def _shopping_list(ctx: Any) -> str:
    config = getattr(ctx, "mealie_config", None)
    try:
        chosen = str((config.meal_settings() or {}).get("entity") or "") if config else ""
    except Exception:  # noqa: BLE001
        chosen = ""
    return chosen or DEFAULT_LIST


def _lists(ctx: Any) -> tuple[list[dict[str, Any]], str | None]:
    found = _entities(ctx, "todo")
    shopping = _shopping_list(ctx)
    out = [{"id": e.entity_id, "name": (e.name or e.entity_id)[:80]} for e in found][:LIST_MAX]
    out.sort(key=lambda item: (item["id"] != shopping, item["name"].casefold()))
    ids = [item["id"] for item in out]
    default = shopping if shopping in ids else (ids[0] if ids else None)
    return out, default


async def _task_lists(ctx: Any) -> tuple[list[dict[str, Any]], str | None]:
    """The lists a task can go to, those that keep due dates first; the default is
    the first that keeps them and is not the shopping list."""
    from homeframe.inbox.decide import _takes_due_dates

    found, _ = _lists(ctx)
    shopping = _shopping_list(ctx)
    out = []
    for item in found:
        out.append({**item, "due": await _takes_due_dates(ctx, item["id"])})
    out.sort(key=lambda item: (not item["due"], item["id"] == shopping, item["name"].casefold()))
    default = next((i["id"] for i in out if i["due"] and i["id"] != shopping), None)
    if default is None:
        default = next((i["id"] for i in out if i["id"] != shopping), out[0]["id"] if out else None)
    return out, default


def _message_choices(ctx: Any, account: Any, policies: list[Any]) -> dict[str, Any]:
    """Who and where a message from this phone can go, and what it may choose."""
    from homeframe.messages import world
    from homeframe.messages.service import messages_of

    rights = message_rights(policies)
    if not rights["send"]:
        return {**rights, "people": [], "rooms": [], "screens": []}
    try:
        service = messages_of(ctx)
        phones = world.phones_of(ctx)
        me = getattr(account, "person_entity_id", None)
        people = [
            {"id": e, "name": n, "phone": bool(phones.get(e)) or world.has_push(ctx, e),
             "me": e == me}
            for e, n in service.people()
        ]
        people.sort(key=lambda p: (p["me"], p["name"].casefold()))
        rooms = [
            {"id": i, "name": n}
            for i, n in sorted(service.rooms().items(), key=lambda pair: pair[1].casefold())
        ] if rights["to_rooms"] else []
        listed = service.screens() if rights["choose_screens"] else []
    except Exception:  # noqa: BLE001 - no messages service is nothing to offer
        log.exception("quick_message_choices_failed")
        return {**rights, "people": [], "rooms": [], "screens": []}
    screens_out = [
        {"id": s["id"], "name": s["name"], "room": s["room"] or "",
         "room_name": s["room_name"], "kind": s["kind"], "online": s["online"]}
        for s in listed
    ][:SCREENS_MAX]
    return {**rights, "people": people[:LIST_MAX], "rooms": rooms[:LIST_MAX],
            "screens": screens_out}


def _meals(ctx: Any) -> bool:
    config = getattr(ctx, "mealie_config", None)
    return bool(config is not None and getattr(config, "is_configured", False))


def screens(ctx: Any) -> list[dict[str, Any]]:
    """The screens a photo can be shown on now: walls, tablets, Frames and TVs,
    never somebody's own app (it is not a screen for a room)."""
    from homeframe.pictures import send

    try:
        listed = send.targets(ctx)
    except Exception:  # noqa: BLE001 - no screens to offer is no screens
        log.exception("quick_screens_failed")
        return []
    personal = {p.id for p in ctx.panels.list() if getattr(p, "use", "room") == "personal"}
    out = []
    for screen in listed.get("screens") or []:
        if screen["id"] in personal:
            continue
        frame = None
        if not str(screen["id"]).startswith(send.TV_SCREEN):
            try:
                frame = getattr(ctx.panels.get(screen["id"]), "frame", None)
            except Exception:  # noqa: BLE001
                frame = None
        out.append({
            "id": screen["id"],
            "name": screen["name"],
            "room": screen.get("room_name"),
            "kind": "frame" if frame is not None else screen["kind"],
            "online": bool(screen.get("online")),
            "night": bool(screen.get("night")),
        })
    out.sort(key=lambda s: (not s["online"], (s["room"] or "").casefold(), s["name"].casefold()))
    return out[:SCREENS_MAX]


async def choices(ctx: Any, panel: Any) -> dict[str, Any]:
    """What Quick add and Share offer this person, with the smart defaults."""
    account = _owner(ctx, panel)
    policies = _policies(ctx, panel)
    ended = _ended(policies)
    calendars, calendar = (
        await _calendars(ctx, account) if may(policies, "calendar") else ([], None)
    )
    lists, todo = _lists(ctx) if may(policies, "todo") else ([], None)
    task_lists, task_list = await _task_lists(ctx) if may(policies, "todo") else ([], None)
    meals = _meals(ctx) and not ended and "guest" not in _profiles(policies)
    from homeframe.mealie.mealplan import SLOTS

    return {
        "person": account.name,
        "calendars": calendars,
        "calendar": calendar,
        "lists": lists,
        "list": todo,
        "task_lists": task_lists,
        "task_list": task_list,
        "meals": meals,
        "slots": list(SLOTS[:4]),
        "slot": DEFAULT_SLOT,
        "screens": [] if ended else screens(ctx),
        "inbox": not ended,
        "show_seconds": {"short": 60, "long": _show_long()},
        "message": _message_choices(ctx, account, policies),
    }


def _show_long() -> int:
    from homeframe.pictures import send

    return send.SECONDS_MAX


# --- doing it once ------------------------------------------------------------------


class _Done:
    """The answers to an app's recent actions, by the phone's id for each."""

    def __init__(self, ctx: Any) -> None:
        self._col = ctx.store.collection(DONE_COLLECTION, revisions=False)
        self._lock = asyncio.Lock()

    def _read(self, panel_id: str) -> dict[str, Any]:
        try:
            return dict(self._col.get(panel_id).get("done") or {})
        except RecordNotFound:
            return {}
        except Exception:  # noqa: BLE001 - a broken record forgets, nothing more
            log.exception("quick_done_unreadable", panel=panel_id)
            return {}

    def get(self, panel_id: str, client_id: str) -> dict[str, Any] | None:
        held = self._read(panel_id).get(client_id)
        if not isinstance(held, dict) or time.time() - float(held.get("at") or 0) > DONE_TTL_S:
            return None
        answer = held.get("answer")
        return answer if isinstance(answer, dict) else None

    def put(self, panel_id: str, client_id: str, answer: dict[str, Any]) -> None:
        done = self._read(panel_id)
        now = time.time()
        done[client_id] = {"at": now, "answer": answer}
        kept = sorted(
            ((k, v) for k, v in done.items()
             if isinstance(v, dict) and now - float(v.get("at") or 0) <= DONE_TTL_S),
            key=lambda kv: float(kv[1].get("at") or 0), reverse=True,
        )[:DONE_KEEP]
        self._col.put(panel_id, {"done": dict(kept)})


def _done_of(ctx: Any) -> _Done:
    held = getattr(ctx, "_personal_done", None)
    if held is None:
        held = _Done(ctx)
        ctx._personal_done = held
    return held


async def perform(ctx: Any, panel: Any, action: dict[str, Any]) -> dict[str, Any]:
    """Do one action, once per `client_id`. The answer: `{"ok": True, ...}`.

    Raises Invalid (422: the action can never be done as sent), Refused (403:
    the profile says no) or ServiceError/RuntimeError (try again later)."""
    client_id = str(action.get("client_id") or "")
    if client_id and not CLIENT_ID.match(client_id):
        raise Invalid("That action's id is not one the app makes.")
    done = _done_of(ctx)
    if client_id:
        async with done._lock:
            again = done.get(panel.id, client_id)
        if again is not None:
            return {**again, "again": True}
    kind = str(action.get("kind") or "")
    doers = {"event": _event, "todo": _todo, "task": _task, "meal": _meal, "chore": _chore,
             "claim": _claim, "fed": _fed, "message": _message}
    doer = doers.get(kind)
    if doer is None:
        raise Invalid("Add an event, a task, a list item, a meal or a chore.")
    account = _owner(ctx, panel)
    answer = await doer(ctx, panel, account, action)
    if client_id:
        async with done._lock:
            done.put(panel.id, client_id, answer)
    ctx.audit.record(actor=caller(panel), action=f"personal.add.{kind}",
                     target=str(answer.get("target") or ""))
    return answer


def _title(action: dict[str, Any], what: str) -> str:
    title = str(action.get("title") or "").strip()
    if not title:
        raise Invalid(f"Write the {what} first.")
    return title[:TITLE_MAX]


async def _call(ctx: Any, panel: Any, domain: str, service: str, target: str,
                data: dict[str, Any], fallback: str) -> None:
    from homeframe.ha.service import NotPermitted, ServiceCallError

    try:
        result = await ctx.services.call(
            domain, service, target={"entity_id": target}, service_data=data,
            caller=caller(panel),
        )
    except ServiceCallError as exc:
        if getattr(exc, "code", "") == "rate_limited":
            raise RuntimeError(exc.message) from None
        if isinstance(exc, NotPermitted):
            raise Refused(exc.message) from None
        raise Invalid(exc.message) from None
    if not result.ok:
        raise RuntimeError(result.error or fallback)


async def _event(ctx: Any, panel: Any, account: Any, action: dict[str, Any]) -> dict[str, Any]:
    from homeframe.core import calendar_edit

    title = _title(action, "event")
    if not may(_policies(ctx, panel), "calendar"):
        raise Refused("Your profile does not add to calendars.")
    entity_id = str(action.get("calendar") or "")
    if not entity_id:
        entity_id = (await _calendars(ctx, account))[1] or ""
    if not entity_id.startswith("calendar.") or len(entity_id) > 255:
        raise Invalid("Choose a calendar that takes new events.")
    if "create" not in calendar_edit.supported(await _state(ctx, entity_id)):
        raise Invalid("That calendar does not take new events.")
    try:
        data = calendar_edit.create_data(
            summary=title, all_day=bool(action.get("all_day")),
            start=str(action.get("start") or ""), end=str(action.get("end") or ""),
            location=str(action.get("location") or "")[:255],
        )
    except calendar_edit.EventInvalid as exc:
        raise Invalid(str(exc)) from None
    await _call(ctx, panel, "calendar", "create_event", entity_id, data, "Could not add the event")
    return {"ok": True, "kind": "event", "target": entity_id, "title": title}


async def _todo(ctx: Any, panel: Any, account: Any, action: dict[str, Any]) -> dict[str, Any]:
    title = _title(action, "item")
    if not may(_policies(ctx, panel), "todo"):
        raise Refused("Your profile does not add to lists.")
    entity_id = str(action.get("list") or "") or (_lists(ctx)[1] or DEFAULT_LIST)
    if not re.match(r"^todo\.[a-z0-9_]{1,128}$", entity_id):
        raise Invalid("Choose a list.")
    await _call(
        ctx, panel, "todo", "add_item", entity_id, {"item": title}, "Could not add the item"
    )
    return {"ok": True, "kind": "todo", "target": entity_id, "title": title}


async def _task(ctx: Any, panel: Any, account: Any, action: dict[str, Any]) -> dict[str, Any]:
    """A to-do with a due date: on the list chosen, else the first that keeps due
    dates (`_task_lists`); the date is left off a list that does not keep it."""
    from homeframe.inbox.decide import _takes_due_dates

    title = _title(action, "task")
    if not may(_policies(ctx, panel), "todo"):
        raise Refused("Your profile does not add to lists.")
    entity_id = str(action.get("list") or "") or ((await _task_lists(ctx))[1] or "")
    if not re.match(r"^todo\.[a-z0-9_]{1,128}$", entity_id):
        raise Invalid("Choose a list for the task.")
    data: dict[str, Any] = {"item": title}
    due = str(action.get("due") or "")
    if due:
        try:
            due = date.fromisoformat(due).isoformat()
        except ValueError:
            raise Invalid("That due date is not a date.") from None
        if await _takes_due_dates(ctx, entity_id):
            data["due_date"] = due
    await _call(ctx, panel, "todo", "add_item", entity_id, data, "Could not add the task")
    return {"ok": True, "kind": "task", "target": entity_id, "title": title,
            "due": data.get("due_date", "")}


def message_rights(policies: list[Any]) -> dict[str, bool]:
    """What this person's phone may do with a message: send one at all, to a
    room, on screens of their choosing."""
    profiles = _profiles(policies)
    if _ended(policies) or "guest" in profiles:
        return {"send": False, "to_rooms": False, "choose_screens": False}
    kid = "kid" in profiles
    return {"send": True, "to_rooms": not kid, "choose_screens": not kid}


async def _message(ctx: Any, panel: Any, account: Any, action: dict[str, Any]) -> dict[str, Any]:
    from homeframe.messages.service import messages_of

    rights = message_rights(_policies(ctx, panel))
    if not rights["send"]:
        raise Refused("Your profile does not send messages.")
    text = str(action.get("text") or "").strip()
    if not text:
        raise Invalid("Write the message first.")
    person = str(action.get("person") or "") or None
    room = str(action.get("room") or "") or None
    screens = [str(s) for s in (action.get("screens") or []) if str(s)]
    if room and not rights["to_rooms"]:
        raise Refused("Your profile sends messages to people, not rooms.")
    if screens and not rights["choose_screens"]:
        raise Refused("Your profile does not choose the screens.")
    deliver = str(action.get("deliver") or "") or None
    message = messages_of(ctx).send(
        text=text, person=person, room=room, urgent=bool(action.get("urgent")),
        sender=account.name or "", deliver=deliver, screens=screens,
    )
    return {"ok": True, "kind": "message", "target": message.id, "title": message.to_name,
            "status": message.status, "reason": message.reason}


async def _meal(ctx: Any, panel: Any, account: Any, action: dict[str, Any]) -> dict[str, Any]:
    from homeframe.mealie.client import MealieError
    from homeframe.mealie.mealplan import SLOTS

    title = _title(action, "meal")
    policies = _policies(ctx, panel)
    if _ended(policies) or "guest" in _profiles(policies):
        raise Refused("Your profile does not plan meals.")
    if not _meals(ctx):
        raise Invalid("Meal planning is not set up (Mealie, under Connections).")
    slot = str(action.get("slot") or DEFAULT_SLOT)
    if slot not in SLOTS:
        raise Invalid("Choose breakfast, lunch, dinner or a side.")
    raw_day = str(action.get("date") or "") or date.today().isoformat()
    try:
        day = date.fromisoformat(raw_day).isoformat()
    except ValueError:
        raise Invalid("That is not a date.") from None
    try:
        await ctx.mealie.add_mealplan(day, slot, title=title)
    except MealieError as exc:
        raise RuntimeError(str(exc) or "Mealie did not answer") from None
    return {"ok": True, "kind": "meal", "target": f"{day}/{slot}", "title": title}


async def _chore(ctx: Any, panel: Any, account: Any, action: dict[str, Any]) -> dict[str, Any]:
    from homeframe.chores.service import ChoreError, chores_of

    chore_id = str(action.get("chore_id") or "")
    if not chore_id or len(chore_id) > 128:
        raise Invalid("Which chore?")
    actor = _chores_actor(ctx, panel, account)
    try:
        chores_of(ctx).set_done(chore_id, bool(action.get("done", True)), actor)
    except ChoreError as error:
        raise _chore_refused(error) from None
    return {"ok": True, "kind": "chore", "target": chore_id,
            "chores": my_chores(ctx, panel)}


def _member(ctx: Any, account: Any) -> str:
    """The household member this phone's account is: who claims, who fed."""
    from homeframe.chores.household import household
    from homeframe.models.person import person_id_for

    entity_id = getattr(account, "person_entity_id", None) if account else None
    member = person_id_for(entity_id) if entity_id else None
    if not member or not any(m.id == member for m in household(ctx)):
        raise Refused("This phone is not linked to anyone in the household.")
    return member


def _chores_actor(ctx: Any, panel: Any, account: Any) -> Any:
    from homeframe.chores.household import is_adult
    from homeframe.chores.service import Actor

    if _ended(_policies(ctx, panel)):
        raise Refused("Guest access has ended.")
    return Actor(by=f"user:{account.id}", adult=account.id if is_adult(ctx, account) else None)


def _chore_refused(error: Any) -> Exception:
    if error.status == HTTPStatus.FORBIDDEN:
        return Refused(error.message)
    return Invalid(error.message)


async def _claim(ctx: Any, panel: Any, account: Any, action: dict[str, Any]) -> dict[str, Any]:
    """A chore up for grabs (#136), done by this phone's person: theirs, with its points."""
    from homeframe.chores.service import ChoreError, chores_of

    chore_id = str(action.get("chore_id") or "")
    if not chore_id or len(chore_id) > 128:
        raise Invalid("Which chore?")
    actor = _chores_actor(ctx, panel, account)
    member = _member(ctx, account)
    try:
        chores_of(ctx).claim(chore_id, member, actor)
    except ChoreError as error:
        raise _chore_refused(error) from None
    return {"ok": True, "kind": "claim", "target": chore_id,
            "chores": my_chores(ctx, panel), "grabs": my_grabs(ctx, panel)}


async def _fed(ctx: Any, panel: Any, account: Any, action: dict[str, Any]) -> dict[str, Any]:
    """A pet fed from the widget (#136), by this phone's person; `undo` takes the
    last feeding back. A second feeding soon after the last needs `again`."""
    from homeframe.chores.service import ChoreError, chores_of

    pet_id = str(action.get("pet_id") or "")
    if not pet_id or len(pet_id) > 128:
        raise Invalid("Which pet?")
    actor = _chores_actor(ctx, panel, account)
    member = _member(ctx, account)
    try:
        chores_of(ctx).feed(pet_id, member, actor, again=bool(action.get("again")),
                            undo=bool(action.get("undo")))
    except ChoreError as error:
        raise _chore_refused(error) from None
    return {"ok": True, "kind": "fed", "target": pet_id, "pets": widget_pets(ctx)}


# --- the widgets ----------------------------------------------------------------------


def my_chores(ctx: Any, panel: Any) -> list[dict[str, Any]]:
    """Their chores today, done ones included (the widget shows them ticked)."""
    mine = _my_row(ctx, panel)
    return [
        {"id": c["id"], "name": c["name"], "points": c.get("points") or 0,
         "done": c.get("state") == "done", "state": c.get("state")}
        for c in (mine or {}).get("chores") or []
    ][:LIST_MAX]


def _my_row(ctx: Any, panel: Any) -> dict[str, Any] | None:
    """This phone's person's row on today's chart, or None."""
    from homeframe.chores.service import chores_of
    from homeframe.models.person import person_id_for
    from homeframe.panels.personal import owner

    account = owner(ctx, panel)
    entity_id = getattr(account, "person_entity_id", None) if account else None
    if not entity_id:
        return None
    member = person_id_for(entity_id)
    try:
        view = chores_of(ctx).today()
    except Exception:  # noqa: BLE001 - no chart is no chores
        log.info("quick_chores_unavailable")
        return None
    return next((p for p in view.get("people") or [] if p.get("id") == member), None)


def my_grabs(ctx: Any, panel: Any) -> list[dict[str, Any]]:
    """The chores up for grabs for them today (#136): an away person's, or one
    for anyone. A tap on the widget claims one: it is theirs, with its points."""
    mine = _my_row(ctx, panel)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for grab in (mine or {}).get("grabs") or []:
        if grab.get("id") in seen:
            continue
        seen.add(grab["id"])
        out.append({"id": grab["id"], "name": grab["name"], "points": grab.get("points") or 0,
                    "from_name": grab.get("from_name")})
    return out[:LIST_MAX]


def widget_pets(ctx: Any) -> list[dict[str, Any]]:
    """The pets and today's feedings, for the widget (#136): `{id, name, fed:
    [{at, by_name}], meals?}`, the chart's own rows without the photo. Nothing
    while the Pets fed feature is off."""
    from homeframe.chores.service import chores_of
    from homeframe.features.gates import feature_on

    if not feature_on(ctx, "pets_fed"):
        return []
    try:
        pets = chores_of(ctx).today().get("pets") or []
    except Exception:  # noqa: BLE001 - no chart is no pets
        log.info("quick_pets_unavailable")
        return []
    out = []
    for pet in pets[:LIST_MAX]:
        row: dict[str, Any] = {
            "id": pet["id"], "name": pet["name"],
            "fed": [{"at": f["at"], "by_name": f.get("by_name")} for f in pet.get("fed") or []],
        }
        if pet.get("meals"):
            row["meals"] = list(pet["meals"])
        out.append(row)
    return out


async def household(ctx: Any, panel: Any) -> dict[str, Any]:
    """Who is home, what is open (doors, windows, the garage) and the count."""
    everything = await states(ctx)
    home: list[str] = []
    away: list[str] = []
    for entity_id, state in everything.items():
        if not entity_id.startswith("person."):
            continue
        name = _name(state, entity_id)
        (home if state.get("state") == "home" else away).append(name)
    out: dict[str, Any] = {"home": sorted(home, key=str.casefold),
                           "away": sorted(away, key=str.casefold)}
    if _profiles(_policies(ctx, panel)) & NOT_TOLD_OPEN:
        return out
    opened: list[str] = []
    for entity_id, state in everything.items():
        domain = entity_id.split(".", 1)[0]
        attrs = state.get("attributes") or {}
        device_class = str(attrs.get("device_class") or "")
        now = state.get("state")
        sensor_open = domain == "binary_sensor" and device_class in OPEN_CLASSES and now == "on"
        cover_open = (
            domain == "cover" and device_class in OPEN_COVERS and now in ("open", "opening")
        )
        if sensor_open or cover_open:
            opened.append(_name(state, entity_id))
    opened.sort(key=str.casefold)
    out["open"] = opened[:OPEN_NAMED]
    out["open_count"] = len(opened)
    return out
