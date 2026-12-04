"""The house as the message router sees it (route.py `World`), from the context.

Gathered on every tick: the walls and tablets with their page open (a Pi whose
agent is alive and whose browser is not shows nothing), whether each is in its
night or its room asleep, the TVs online, the household with Where is
everyone's answer and their `person.*` state, and the phones of the accounts
linked to each of them.
"""

from __future__ import annotations

from typing import Any

from homeframe.messages import route as router

_HOME = frozenset({"home", "on"})
_UNKNOWN = frozenset({"", "unknown", "unavailable"})


def household(ctx: Any) -> list[tuple[str, str]]:
    """(`person.*` entity id, name), by name: the registry's people, else the
    stored records before it has synced; a name set in Homeframe wins."""
    from homeframe.models.person import person_id_for

    found: dict[str, str] = {}
    snapshot = getattr(getattr(ctx, "registry", None), "snapshot", None)
    for entity_id, info in (getattr(snapshot, "entities", None) or {}).items():
        if info.domain == "person" and not info.disabled:
            found[entity_id] = info.name or entity_id.split(".", 1)[-1]
    if not found:
        for person in ctx.people.list():
            if person.entity_id.startswith("person."):
                found[person.entity_id] = person.display_name or person.entity_id.split(".", 1)[-1]
    named = {}
    for entity_id, ha_name in found.items():
        record = ctx.people.get(person_id_for(entity_id))
        named[entity_id] = (getattr(record, "display_name", "") or "") or ha_name
    return sorted(named.items(), key=lambda pair: pair[1].casefold())


def rooms(ctx: Any) -> dict[str, str]:
    return {room.id: room.name for room in ctx.panels.list_rooms()}


def gather(
    ctx: Any, *, people: list[tuple[str, str]], rooms: dict[str, str], privacy: router.Privacy
) -> router.World:
    screens = tuple(
        router.Screen(panel.id, panel.name, panel.room_id, _panel_quiet(ctx, panel))
        for panel in ctx.panels.list()
        # Someone's own app (#90) is their phone below, never a house screen.
        if ctx.directives.has_browser(panel.id) and getattr(panel, "use", "room") != "personal"
    )
    hub = _hub()
    tvs = tuple(
        router.Tv(
            row["id"],
            row.get("name") or row["id"],
            row.get("room"),
            room_asleep(ctx, row.get("room")),
        )
        for row in tv_rows()
        if hub is not None and hub.online(row["id"])
    )
    phones = phones_of(ctx)
    where = getattr(ctx, "where", None)
    placed = {
        entity_id: router.PersonView(
            entity_id,
            name,
            where.placement(entity_id).room if where is not None else None,
            _home(ctx, entity_id),
            tuple(sorted(phones.get(entity_id, []))),
            deliver_of(ctx, entity_id),
            tuple(
                sorted(k for k in phones.get(entity_id, []) if ctx.directives.has_browser(k))
            ),
            has_push(ctx, entity_id),
            push_when_of(ctx, entity_id),
        )
        for entity_id, name in people
    }
    return router.World(screens, tvs, rooms, placed, privacy)


def phones_of(ctx: Any) -> dict[str, list[str]]:
    """`person.*` -> the directive keys of their phones: each account linked to
    them (a signed-in phone, its viewer key) and each Homeframe app paired as
    their personal app (#90, panels/personal.py), open or not: its inbox is
    polled for notifications."""
    from homeframe.rules.presence import viewer_key

    phones: dict[str, list[str]] = {}
    for user_id in ctx.users.list_ids():
        user = ctx.users.get(user_id)
        entity = getattr(user, "person_entity_id", None) if user is not None else None
        if entity:
            phones.setdefault(entity, []).append(viewer_key(user.id))
    for panel in ctx.panels.list():
        if getattr(panel, "use", "room") != "personal" or not getattr(panel, "user_id", None):
            continue
        user = ctx.users.get(panel.user_id)
        entity = getattr(user, "person_entity_id", None) if user is not None else None
        if entity:
            phones.setdefault(entity, []).append(panel.id)
    return phones


def record_of(ctx: Any, entity_id: str) -> Any | None:
    """Their stored record (models/person.py), or None."""
    from homeframe.models.person import person_id_for

    people = getattr(ctx, "people", None)
    try:
        return people.get(person_id_for(entity_id)) if people is not None else None
    except Exception:  # noqa: BLE001 - an unreadable record is the default
        return None


def has_push(ctx: Any, entity_id: str) -> bool:
    """A notification service of their own is set (messages/push.py)."""
    push = getattr(record_of(ctx, entity_id), "push", None)
    return bool(getattr(push, "any", False))


def push_when_of(ctx: Any, entity_id: str) -> router.PushWhen:
    """When their notification service is used ("Send to the phone")."""
    value = getattr(getattr(record_of(ctx, entity_id), "push", None), "when", None)
    return value if value in router.PUSH_WHEN_CHOICES else "always"


def deliver_of(ctx: Any, entity_id: str) -> router.Deliver:
    """Their default for a message that does not say (People → the person)."""
    value = getattr(record_of(ctx, entity_id), "deliver", None)
    return value if value in router.DELIVER_CHOICES else "auto"


def _home(ctx: Any, entity_id: str) -> bool | None:
    states = getattr(ctx, "states", None)
    state = states.get(entity_id) if states is not None else None
    value = str((state or {}).get("state") or "").casefold()
    if value in _UNKNOWN:
        return None
    return value in _HOME


def _panel_quiet(ctx: Any, panel: Any) -> bool:
    if room_asleep(ctx, panel.room_id):
        return True
    screens = getattr(ctx, "screens", None)
    try:
        return bool(screens.is_night(panel)) if screens is not None else False
    except Exception:  # noqa: BLE001 - a night we cannot read is a day
        return False


def room_asleep(ctx: Any, room_id: str | None) -> bool:
    if not room_id:
        return False
    try:
        from homeframe.sleep.service import sleep_of

        view = sleep_of(ctx).room_view(room_id)
        return (view.get("sleep") or {}).get("state") == "asleep"
    except Exception:  # noqa: BLE001 - no sleep model says nothing
        return False


def _hub() -> Any:
    try:
        from homeframe.tv.pubsub import hub
    except Exception:  # noqa: BLE001 - no TV runtime on this server
        return None
    return hub


def tv_rows() -> list[dict[str, Any]]:
    try:
        from homeframe.tv import store as tv_store

        return tv_store.q("select id, room, name from tvs")
    except Exception:  # noqa: BLE001 - no TV store is no TVs
        return []
