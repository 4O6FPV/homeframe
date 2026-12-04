"""What a Kid or Guest TV is offered (#66, docs/PERMISSIONS.md "What the
screen shows").

The server refuses whatever a TV's profile does not allow (permissions/), and
the TV says the refusal's words. This is so the TV does not offer it in the
first place, the way a wall's board is served (`Permissions.board_for`):

- its config's quick controls and one-press buttons that the profile could
  never use are left out (a Kid TV gets no "Lock up", no Goodnight countdown
  its kinds don't cover, no button for a scene nobody approved);
- the alert chips it is sent keep only the buttons it may press (a Kid TV is
  told the front door is unlocked, without "Lock it");
- `access` says the rest, for the app to draw: `doors` "status" (locks, the
  garage and doors as status only), `blocked` (the things in its config and
  its room it may never switch), `ask` (the words a refusal uses) and `ended`.

Hours are left out, as on the walls: TV time comes and goes, and a button
that vanished at 19:30 would be stranger than one that says so when pressed.
"""

from __future__ import annotations

import copy
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.ha.service import entity_refs
from homeframe.permissions.policy import Policy, blocked, check_call
from homeframe.tv import actions as tv_actions

log = get_logger(__name__)

#: An unrestricted TV's `access` beyond its music: draws everything, as before #66.
OPEN: dict[str, Any] = {"profile": None, "doors": "full", "blocked": [], "ask": "",
                        "ended": False}


def _policies(permissions: Any, tv_id: str) -> list[Policy]:
    if permissions is None:
        return []
    try:
        return permissions.policies_for(f"tv:{tv_id}")
    except Exception:  # noqa: BLE001 - a TV without its profile still gets its config
        log.exception("tv_access_policies_failed", tv=tv_id)
        return []


def _ids(value: Any) -> list[str]:
    """Every entity id in a config value (roles nest: a car, the bedtime, leave-by)."""
    out: list[str] = []
    if isinstance(value, str):
        if "." in value and " " not in value:
            out.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            out.extend(_ids(item))
    elif isinstance(value, list):
        for item in value:
            out.extend(_ids(item))
    return out


def _room_lights(ctx: Any, cfg: dict[str, Any], room: str) -> list[str]:
    """The lights the TV's Lights button and menu may list: its own, the house's
    room-lights map's for its room (read by the app at runtime), and the room's."""
    out = list(cfg.get("room_lights") or [])
    states = getattr(ctx, "states", None)
    sensor = str(((cfg.get("entities") or {}).get("room_lights_map")) or "")
    if states is not None and sensor:
        rooms = (((states.get(sensor) or {}).get("attributes") or {}).get("rooms") or {})
        mine = rooms.get(room) if isinstance(rooms, dict) else None
        if isinstance(mine, dict):
            out += _ids(mine.get("main")) + _ids(mine.get("all"))
    registry = getattr(ctx, "registry", None)
    if registry is not None and room:
        try:
            out += [e.entity_id for e in registry.entities_in_area(room) if e.domain == "light"]
        except Exception:  # noqa: BLE001 - a registry not synced yet lists nothing
            log.debug("tv_access_room_lights_unread", room=room)
    return out


def candidates(ctx: Any, cfg: dict[str, Any], room: str) -> list[str]:
    """Every entity a TV could offer to switch."""
    ids = [*(cfg.get("quick_controls") or []), *_room_lights(ctx, cfg, room),
           *(cfg.get("music_players") or []), cfg.get("music_player") or "",
           cfg.get("climate_entity") or "", *(cfg.get("sensor_chips") or []),
           *_ids(cfg.get("entities"))]
    return list(dict.fromkeys(i for i in ids if isinstance(i, str) and "." in i))


def button_call(cfg: dict[str, Any], room: str, button: str) -> tuple[str, str, set[str]] | None:
    """The Home Assistant call a one-press button makes (tv/actions.py `button`),
    as the check reads it; None for one that calls nothing there (TV off)."""
    e = cfg.get("entities") or {}
    bedtime = e.get("bedtime") or {}
    for prefix in tv_actions.PREFIXED:
        if button.startswith(prefix):
            return prefix[:-1], "turn_on", {prefix[:-1] + "." + button[len(prefix):]}
    music = {str(p) for p in tv_actions.speakers(cfg)}
    calls: dict[str, tuple[str, str, Any]] = {
        "lights_toggle": ("light", "turn_on", cfg.get("room_lights")),
        "timer_10": ("timer", "start", tv_actions.room_timer(
            list(e.get("timers") or []), room, str(e.get("quick_timer") or ""))),
        "music_resume": ("media_player", "media_play", cfg.get("music_player")),
        "music_pause_all": ("media_player", "media_pause", sorted(music)),
        "dogs_fed": ("input_datetime", "set_datetime", e.get("pets_fed")),
        "lock_up": ("lock", "lock", e.get("front_lock")),
        "garage_close": ("cover", "close_cover", e.get("garage_door")),
        "laundry_ack": ("input_boolean", "turn_off", e.get("laundry")),
        "bedtime": ("timer", "start", bedtime.get("timer")),
        "bedtime_cancel": ("timer", "cancel", bedtime.get("timer")),
        "bedroom_lights_off_30": ("timer", "start", bedtime.get("lights_off_timer")),
        "lights_off_cancel": ("timer", "cancel", bedtime.get("lights_off_timer")),
    }
    if button not in calls:
        return None
    domain, service, refs = calls[button]
    return domain, service, set(_ids(refs))


def _button_ok(policies: list[Policy], facts: Any, cfg: dict[str, Any], room: str,
               button: str) -> bool:
    call = button_call(cfg, room, button)
    if call is None:
        return True
    domain, service, refs = call
    if not refs:
        return True  # needs a role the TV has not set: the TV hides it itself
    return check_call(policies, domain, service, refs, facts=facts, now=None) is None


def access_for(
    permissions: Any, ctx: Any, tv: dict[str, Any], cfg: dict[str, Any]
) -> dict[str, Any]:
    """`access` beyond the music: what the TV may switch (see the module)."""
    policies = _policies(permissions, tv["id"])
    if not policies:
        return dict(OPEN)
    room = str(tv.get("room") or "")
    facts = permissions.facts
    return {
        "profile": policies[0].profile,
        "doors": "status" if any(not p.sensitive for p in policies) else "full",
        "blocked": sorted(e for e in candidates(ctx, cfg, room)
                          if blocked(policies, e, facts)),
        "ask": "ask_adult" if any(p.profile == "kid" for p in policies) else "not_here",
        "ended": any(p.ended for p in policies),
    }


def shape_config(permissions: Any, tv: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """The TV's config without the quick controls and buttons it may never use."""
    policies = _policies(permissions, tv["id"])
    if not policies:
        return cfg
    room = str(tv.get("room") or "")
    facts = permissions.facts
    out = copy.copy(cfg)
    out["quick_controls"] = [i for i in cfg.get("quick_controls") or []
                             if not blocked(policies, str(i), facts)]
    out["quick_actions"] = [qa for qa in cfg.get("quick_actions") or []
                            if isinstance(qa, dict) and _button_ok(
                                policies, facts, cfg, room, str(qa.get("action") or ""))]
    return out


def shape_command(permissions: Any, tv_id: str, message: dict[str, Any]) -> dict[str, Any]:
    """A command as this TV may use it: an alert chip without the buttons its
    profile could not press. The chip the server keeps for the TV is this one
    (pubsub `chips`), so a button left off is one the TV cannot run either."""
    if message.get("type") != "command" or message.get("action") != "show_alert":
        return message
    data = message.get("data")
    if not isinstance(data, dict) or not data.get("actions"):
        return message
    policies = _policies(permissions, tv_id)
    if not policies:
        return message
    kept = [act for act in data["actions"] if _action_ok(policies, permissions.facts, act)]
    if len(kept) == len(data["actions"]):
        return message
    return {**message, "data": {**data, "actions": kept}}


def _action_ok(policies: list[Policy], facts: Any, act: Any) -> bool:
    if not isinstance(act, dict):
        return False
    service = str(act.get("service") or "")
    if act.get("house_action"):
        # A house alert's button runs its script (alerts/house.py run_action).
        return check_call(policies, "script", "turn_on", {service}, facts=facts,
                          now=None) is None
    domain, _, verb = service.partition(".")
    if not domain or not verb:
        return False
    refs = entity_refs(act.get("data") or {}, {})
    return check_call(policies, domain, verb, refs, facts=facts, now=None) is None


# --- How a restricted TV reaches Home Assistant (#113) ------------------------
#
# A TV on "direct" calls Home Assistant with its own token, so nothing of the
# above would be enforced: the server's check (permissions/) only sees the calls
# that come through it. A TV whose profile restricts anything (Kid, Guest,
# Simple, or an Adult one with its music narrowed) therefore always goes
# through the server: its config says `ha_transport` "proxy" whatever the admin
# chose, and `ha_direct` false, which tells the app to erase any Home Assistant
# token it holds and never fall back to a direct connection. It is handed no
# token either (pairing, the ADB deploy: `ha_token_for`).


def restricted(permissions: Any, tv_id: str) -> bool:
    """Whether this TV's profile restricts anything. A record that cannot be
    read counts as restricted: the TV then only loses its direct fallback."""
    if permissions is None:
        return False
    try:
        return bool(permissions.policies_for(f"tv:{tv_id}"))
    except Exception:  # noqa: BLE001 - fail closed: through the server
        log.exception("tv_transport_policies_failed", tv=tv_id)
        return True


def guard_transport(permissions: Any, tv: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """The config as sent: a restricted TV through the server, with no token."""
    if not restricted(permissions, str(tv.get("id") or "")):
        return {**cfg, "ha_direct": True}
    return {**cfg, "ha_transport": "proxy", "ha_direct": False}


def ha_token_for(permissions: Any, tv_id: str, token: str) -> str:
    """The Home Assistant token to hand this TV: none for a restricted one."""
    return "" if restricted(permissions, tv_id) else token
