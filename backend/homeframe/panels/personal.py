"""The Homeframe app as one person's own (#90, docs/TABLET-APP.md, "Phone mode").

The Android app has two uses. As a **screen for a room** it is what it always
was: the room's board on the wall, kiosk lock, night mode, alarms, wake word.
As **someone's personal app** it pairs to a person instead of a room: it shows
that person's board (their home board, their away board while they are out:
`rules/presence.py`, `choose_for_user`), opens on demand, holds no kiosk and
uses no camera or microphone. Either way it is the same panel record and the
same revocable device token, so switching between the two, from the app or the
admin, never pairs again.

What a personal app is, server side:

- its board is its person's, through the same rule a signed-in phone follows;
- it is their phone for messages (messages/world.py): a message to them that
  reaches no room they are in goes to it, never masked, and the app polls for
  those to show an Android notification (`inbox`);
- it is never a wall: no offline alert, and a message for "every screen" or
  for a room does not land on it;
- away from home it reaches the server through the house's public address
  (`public_url`, core/public_url.py), with the same device token;
- its quick-settings tile runs one scene or script the person picked, and
  never a lock, the garage or the alarm (`tile_refusal`).

Nothing here is a second credential: the token is the panel's own.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: What a tile may run: a scene or a script, nothing that turns a key.
TILE_DOMAINS = ("scene", "script")
#: Never through a tile, whatever a scene holds or a script is called.
_REFUSED_DOMAINS = ("lock", "alarm_control_panel")
_REFUSED_WORDS = re.compile(
    r"(^|[^a-z])((un)?lock|garage|gate|alarm|disarm|arm(ed|ing)?($|[^a-z]))"
)
#: How many tile choices the app is offered.
TILE_CHOICES_MAX = 60
#: Messages in one inbox answer, newest first.
INBOX_MAX = 10
#: Messages on the messages widget (#241), newest first, and how far back.
RECENT_MAX = 5
RECENT_DAYS = 7.0


def owner(ctx: Any, panel: Any) -> Any | None:
    """The account whose personal app this is, or None (a room screen, or a
    person since removed)."""
    if panel is None or getattr(panel, "use", "room") != "personal":
        return None
    user_id = getattr(panel, "user_id", None)
    users = getattr(ctx, "users", None)
    if not user_id or users is None:
        return None
    return users.get(user_id)


def devices_of(ctx: Any, user_id: str) -> list[Any]:
    """The personal apps paired to this account."""
    return [p for p in ctx.panels.list() if p.use == "personal" and p.user_id == user_id]


def summary(ctx: Any, panel: Any) -> dict[str, Any]:
    """What the app is told about its use: in the agent's config and the inbox."""
    from homeframe.core.public_url import public_url

    account = owner(ctx, panel)
    return {
        "use": getattr(panel, "use", "room"),
        "person": (
            {"name": account.name, "user_id": account.id} if account is not None else None
        ),
        # The house's address away from home (the first domain name under
        # Settings → Network), or None: the app falls back to it when the LAN
        # address does not answer.
        "public_url": public_url(getattr(ctx, "settings", None)),
    }


# --- the inbox: what the app polls for while it is closed -----------------------


def inbox(ctx: Any, panel: Any) -> list[dict[str, Any]]:
    """The messages routed to this phone now (messages/route.py), newest first.

    Only what its person would see on it with the app open: a message to them
    that is on the screens of the room they are in is not here, exactly as it
    would not be on their signed-in phone. One already sent to the phone by
    its notification service (messages/push.py) is not here either.
    """
    try:
        from homeframe.messages.service import messages_of

        service = messages_of(ctx)
        live = service.for_key(panel.id)
    except Exception as exc:  # noqa: BLE001 - no message service is no messages
        log.info("personal_inbox_unavailable", error=str(exc))
        return []
    # Already on the phone through Home Assistant's app or ntfy (messages/push.py):
    # not notified a second time by the app.
    live = [m for m in live if not getattr(service.message(m["id"]), "pushed", None)]
    # Or through Apple's push service, to this very phone (messages/apns.py).
    apns = getattr(service, "apns", None)
    if apns is not None:
        live = [m for m in live if not apns.sent_to(panel.id, m["id"])]
    return [
        {
            "id": m["id"],
            "text": m.get("text") or "",
            "from": m.get("from") or "",
            "urgent": bool(m.get("urgent")),
            "sent_at": m.get("sent_at"),
        }
        for m in live[:INBOX_MAX]
        if not m.get("masked")
    ]


def recent_messages(ctx: Any, panel: Any) -> list[dict[str, Any]]:
    """The messages widget (#241): the latest messages to this app's person,
    wherever they went (a screen, this phone, both) and whether seen or not,
    newest first: `{id, text, from, urgent, sent_at, live}`. The phone is
    theirs, so a message masked on a shared screen has its words here, as it
    would on their signed-in phone."""
    account = owner(ctx, panel)
    entity_id = getattr(account, "person_entity_id", None) if account is not None else None
    if not entity_id:
        return []
    try:
        from homeframe.messages.service import messages_of

        found = messages_of(ctx).for_person(entity_id, limit=RECENT_MAX, days=RECENT_DAYS)
    except Exception as exc:  # noqa: BLE001 - no message service is no messages
        log.info("personal_recent_messages_unavailable", error=str(exc))
        return []
    return [
        {"id": m.id, "text": m.text, "from": m.sender, "urgent": m.urgent,
         "sent_at": m.sent_at, "live": m.live}
        for m in found
    ]


async def next_event(ctx: Any, panel: Any) -> dict[str, Any] | None:
    """Their next event today, from their own calendars (brief/), for the
    home-screen widget: `{title, start, start_ms, all_day, location?}`."""
    account = owner(ctx, panel)
    if account is None or not getattr(account, "person_entity_id", None):
        return None
    try:
        from homeframe.brief.service import BriefService

        brief = await BriefService(ctx).for_user(account)
    except Exception as exc:  # noqa: BLE001 - a widget without its event says so
        log.info("personal_next_event_failed", error=str(exc))
        return None
    now_ms = int(datetime.now(UTC).timestamp() * 1000)
    events = [e for e in brief.get("events") or [] if isinstance(e, dict)]
    timed = [e for e in events if not e.get("all_day") and int(e.get("start_ms") or 0) >= now_ms]
    pick = timed[0] if timed else (events[0] if events else None)
    if pick is None:
        return None
    return {k: pick[k] for k in ("title", "start", "start_ms", "all_day", "location") if k in pick}


# --- the quick-settings tile ------------------------------------------------------


async def _states(ctx: Any) -> dict[str, dict[str, Any]]:
    """Every state Home Assistant has, by entity id: the scenes and scripts a
    board never held are not in the server's own cache."""
    found = await ctx.ha.send_command("get_states")
    return {
        str(s.get("entity_id")): s
        for s in (found or [])
        if isinstance(s, dict) and s.get("entity_id")
    }


def _words(state: dict[str, Any] | None, entity_id: str) -> str:
    name = str(((state or {}).get("attributes") or {}).get("friendly_name") or "")
    return f"{entity_id} {name}".casefold().replace(".", " ").replace("_", " ")


def tile_refusal(states: dict[str, dict[str, Any]], entity_id: str) -> str | None:
    """Why this cannot be the tile's, or None when it can (`states`: `_states`).

    A scene or a script only. A scene that sets a lock, an alarm panel or the
    garage is refused by what it holds; a script cannot be read from here, so
    one whose name says it locks, opens the garage or sets the alarm is
    refused by its name. The house's own confirms stay the only way to those.
    """
    domain = entity_id.split(".", 1)[0]
    if domain not in TILE_DOMAINS:
        return "Only a scene or a script can be the tile's."
    state = states.get(entity_id)
    if state is None:
        return "Home Assistant does not know that scene or script."
    if _REFUSED_WORDS.search(_words(state, entity_id)):
        return "Not one that locks, opens the garage or sets the alarm."
    if domain == "scene":
        members = (state.get("attributes") or {}).get("entity_id") or []
        for member in members if isinstance(members, list) else []:
            member = str(member)
            member_state = states.get(member)
            device_class = ((member_state or {}).get("attributes") or {}).get("device_class")
            if member.split(".", 1)[0] in _REFUSED_DOMAINS or (
                member.startswith("cover.")
                and (device_class in ("garage", "gate") or "garage" in _words(member_state, member))
            ):
                return "That scene sets a lock, the garage or the alarm."
    return None


async def tile_choices(ctx: Any) -> list[dict[str, str]]:
    """The scenes and scripts a tile may run, by name."""
    try:
        states = await _states(ctx)
    except Exception as exc:  # noqa: BLE001 - Home Assistant away is no choices
        log.info("personal_tile_choices_failed", error=str(exc))
        return []
    out = []
    for entity_id, state in states.items():
        if entity_id.split(".", 1)[0] not in TILE_DOMAINS:
            continue
        if tile_refusal(states, entity_id) is not None:
            continue
        name = str((state.get("attributes") or {}).get("friendly_name") or entity_id)
        out.append({"entity_id": entity_id, "name": name[:80]})
    out.sort(key=lambda c: c["name"].casefold())
    return out[:TILE_CHOICES_MAX]


async def run_tile(ctx: Any, entity_id: str, caller: str) -> str | None:
    """Run the tile's scene or script; why not, in words, when it may not.

    Through the service funnel (ha/service.py `ServiceCaller`) as the app's
    own caller, so its person's profile applies as to any tap (a Kid's tile
    runs only what a Kid may: permissions/)."""
    from homeframe.ha.service import ServiceCallError

    states = await _states(ctx)
    refused = tile_refusal(states, entity_id)
    if refused is not None:
        return refused
    domain = entity_id.split(".", 1)[0]
    try:
        result = await ctx.services.call(
            domain, "turn_on", target={"entity_id": entity_id}, caller=caller
        )
    except ServiceCallError as exc:
        return exc.message
    if not result.ok:
        raise RuntimeError(result.error or "Home Assistant did not answer.")
    return None
