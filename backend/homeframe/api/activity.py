"""Activity: what changed in the admin lately, in plain sentences, and Undo for
what was deleted (ADMIN-UX-PLAN §9.3). Admin only.

  GET  /api/activity                  newest first: deletions that can still be
                                      put back, and the admin's recent changes
  POST /api/activity/restore/{id}     put a deleted screen, room, rule or board back

The sentences come from the audit trail (core/audit.py) for the changes it
knows how to say, and from the trash (storage/trash.py) for deletions. A change
it has no sentence for is left out rather than shown as an internal name.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.storage.json_store import RecordNotFound
from homeframe.storage.trash import NOUN, AlreadyThere, trash_of

log = get_logger(__name__)

router = APIRouter(prefix="/api/activity", tags=["activity"])

AUDIT_READ = 200
SHOWN = 60

# action -> sentence, with {target} for the thing's name.
_SAID: dict[str, str] = {
    "panel.create": "added the screen “{target}”",
    "panel.fully.create": "added the tablet “{target}”",
    "panel.update": "changed the screen “{target}”",
    "panel.token.rotate": "gave the screen “{target}” a new sign-in key",
    "panel.token.revoke": "signed the screen “{target}” out",
    "panel.home_icon.forget": "signed the Home Screen icon of the screen “{target}” out",
    "pair.claim": "added a screen by its code",
    "panel.install": "installed the screen software on “{target}”",
    "screens.update": "asked the screen “{target}” to update",
    "screens.update_all": "asked every Raspberry Pi screen to update to {target}",
    "screens.os_updates": "turned system updates on the screens {state}{at}",
    "screens.relay": "turned screens announcing Homeframe on their networks {state}",
    "screens.test_builds": "turned test builds for screens {state}{for_an_hour}",
    "screens.test_build": "sent the test build {version} to the screen “{target}”",
    # A wall's microphone, speaker and camera (panels/av.py): every test is said.
    "panel.av.test.microphone": "tested the microphone of the screen “{target}” (levels only)",
    "panel.av.test.speaker": "played the test sound on the screen “{target}”",
    "panel.av.test.camera": "took one picture with the camera of the screen “{target}”",
    "panel.av.settings": "changed the microphone, speaker or camera of the screen “{target}”",
    "panel.av.setup": "set up sound on the screen “{target}”",
    # Look inside a screen (panels/support.py): who asked for what, and when.
    "panel.support.report": "asked the screen “{target}” for a device report",
    "panel.support.ssh.on.key":
        "turned on remote access (SSH) to the screen “{target}”, with a key",
    "panel.support.ssh.on.password":
        "turned on remote access (SSH) to the screen “{target}”, with a one-time password",
    "panel.support.ssh.off": "turned off remote access (SSH) to the screen “{target}”",
    "eink.add": "added an e-ink display",
    "rule.save": "saved the rule “{target}”",
    "feature.switched": "switched {target} {state}",
    "permissions.update": "changed who may do what on the screens",
    "user.create": "added an account",
    "user.delete": "removed an account",
    "user.invite": "invited somebody to sign in",
    "backup.export": "downloaded a backup",
    "backup.restore": "restored a backup",
    "screensaver.create": "added a screensaver",
    "screensaver.delete": "deleted a screensaver",
    "window.publish": "published a board",
    "dashboard.proposal.publish": "published an assistant’s changes to the board “{target}”",
    "dashboard.proposal.discard": "discarded an assistant’s changes to the board “{target}”",
    "package.install": "added the template “{target}” {source}",
    "package.replace": "replaced the template “{target}” {source}",
    "package.install_theme": "added the theme “{target}” {source}",
    "package.replace_theme": "replaced the theme “{target}” {source}",
    "package.export": "shared “{target}” as a file",
    "trash.restore": "put back the {noun} “{target}”",
    "brief.create": "started the morning brief “{target}”",
    "brief.save": "changed the morning brief “{target}”",
    "brief.delete": "deleted the morning brief “{target}”",
    "brief.import": "brought the morning brief in from Home Assistant",
    "where.settings": "changed where everyone is",
    "mqtt.configure": "connected the message broker",
    "auth.password_change": "changed a password",
    "server.update": "asked the updater to install Homeframe {version}",
    "server.rollback": "asked the updater to go back to the version before",
    "server.update_policy": "set how Homeframe updates to “{policy}”",
    "automation_key.create": "made the API key “{target}”",
    "automation_key.change": "changed the API key “{target}”",
    "automation_key.webhook": "gave the API key “{target}” a new webhook",
    "automation_key.webhook_remove": "took the webhook off the API key “{target}”",
    "automation_key.revoke": "revoked the API key “{target}”",
    "assistant.connect": "connected the assistant “{target}”",
    "assistant.revoke": "disconnected the assistant “{target}”",
    "assistant.change": "changed what the assistant “{target}” may do",
    "access.take_back": "took a permission back from “{target}”",
    "access.approve": "gave “{target}” the access it asked for{for_hours}",
    "assistant_request.rule": "approved a rule proposed by “{target}”",
    "assistant_request.board_copy": "approved a copy of a board proposed by “{target}”",
    "assistant_request.deny": "turned down a request from “{target}”",
    "assistant.signed_out_everywhere":
        "signed out everywhere, which disconnected the assistant “{target}”",
}


# Things the house did by itself: whole sentences, no actor.
_HAPPENED: dict[str, str] = {
    "screens.update_done": "The screen “{target}” updated to {version}.",
    "screens.update_failed": "The screen “{target}” did not update. {message}",
    "screens.test_build_done": "The screen “{target}” installed the test build {version}.",
    "screens.test_build_failed": "The screen “{target}” did not install the test build. {message}",
    "server.auto_update": "Homeframe started installing {version}, a security fix, by itself.",
    "device.crash": "The {kind} “{name}” crashed.",
    "assistant.approver_gone":
        "The assistant “{name}” was disconnected: the admin who approved it is no longer one.",
    "assistant.provider_logout":
        "The assistant “{name}” was disconnected: the person who approved it was signed "
        "out at the sign-in provider.",
    "assistant.reuse":
        "The assistant “{name}” was disconnected: one of its sign-in tokens was used twice.",
    "panel.support.ssh.ended":
        "Remote access (SSH) to the screen “{target}” ended at its time limit.",
    "panel.support.ssh.failed":
        "Remote access (SSH) could not be turned on for the screen “{target}”.",
}

#: How a crash names the device's kind (system/crashes.py).
_CRASH_KIND = {"tv": "TV app on", "tablet": "tablet app on", "screen": "screen"}


def _actor(ctx: AppContext, actor: str | None) -> str:
    if not actor:
        return "Somebody"
    if actor.startswith("apikey:"):
        key_id = actor.removeprefix("apikey:")
        token = ctx.api_tokens.get(key_id)
        if token is not None:
            return f"The API key “{token.name}”"
        # An assistant that signed in with OAuth acts as a key of its own (api/oauth.py).
        oauth = getattr(ctx, "oauth", None)
        grant = oauth.grants.get(key_id) if oauth is not None else None
        return f"The assistant “{grant.name}”" if grant is not None else "An API key since revoked"
    try:
        user = ctx.users.get(actor)
    except Exception:  # noqa: BLE001
        user = None
    name = getattr(user, "name", None)
    return name or "Somebody"


def _target_name(ctx: AppContext, action: str, target: str | None) -> str:
    if not target:
        return ""
    if action.startswith(("panel.", "screens.update", "screens.test_build")) and action not in (
        "screens.update_all",
        "screens.test_builds",
    ):
        panel = ctx.panels.get(target)
        return panel.name if panel else target
    if action == "rule.save":
        rule = ctx.rules.get(target)
        return getattr(rule, "name", None) or target
    if action == "feature.switched":
        try:
            from homeframe.features import registry

            feature = registry.load().features.get(target)
            return feature.name if feature else target
        except Exception:  # noqa: BLE001
            return target
    return target


def _theme_name(ctx: AppContext, theme_id: str | None, fallback: str = "a theme") -> str:
    theme = ctx.themes.get(theme_id) if theme_id else None
    return f"the theme “{theme.name}”" if theme is not None else fallback


def _where(ctx: AppContext, scope: str | None, target: str | None) -> str:
    """The house, a room or a screen, by name (never its id)."""
    if scope == "room":
        room = next((r for r in ctx.panels.list_rooms() if r.id == target), None)
        return f"the room “{room.name}”" if room else "a room"
    if scope == "screen":
        panel = ctx.panels.get(target) if target else None
        return f"the screen “{panel.name}”" if panel else "a screen"
    return "the house"


def _theme_sentence(ctx: AppContext, action: str, detail: dict[str, Any]) -> str | None:
    """Themes (api/themes.py): who wears what, and the custom themes' changes.
    A theme is named as it was then (the record's `name`) when it says one, so
    a theme since renamed or deleted still reads as itself."""
    named = f"the theme “{detail['name']}”" if detail.get("name") else None
    if action == "themes.assign":
        where = _where(ctx, detail.get("scope"), detail.get("target"))
        if detail.get("theme"):
            return f"chose {_theme_name(ctx, detail['theme'])} for {where}"
        follow = "the house" if detail.get("scope") == "room" else "its room or the house"
        return f"set {where} to follow {follow}"
    if action == "themes.revert":
        where = _where(ctx, detail.get("scope"), detail.get("target"))
        return f"put back the theme {where} wore before"
    if action == "themes.fork":
        made = f" as “{detail['name']}”" if detail.get("name") else ""
        return f"customized {_theme_name(ctx, detail.get('from'))}{made}"
    if action == "themes.save":
        return f"changed {named or _theme_name(ctx, detail.get('id'))}"
    if action == "themes.revert_original":
        return f"put {named or _theme_name(ctx, detail.get('id'))} back to its original"
    if action == "themes.delete":
        return f"deleted {named or 'a theme'}"
    return None


def _automation_sentence(ctx: AppContext, entry: dict[str, Any]) -> str | None:
    """A key's change (automation/core.py): which key, which way, what. Home
    Assistant's own calls are the house's automations, kept in the trail but
    not said here, where they would drown the people's changes."""
    from homeframe.automation import catalog  # noqa: F401 - registers every action
    from homeframe.automation.core import ACTIONS

    detail = entry.get("detail") or {}
    act = ACTIONS.get(str(entry.get("action"))[len("automation."):])
    if act is None or not act.said or detail.get("via") == "integration":
        return None
    if entry.get("outcome", "ok") != "ok":
        return None
    key = f"“{detail['key']}”" if detail.get("key") else ""
    who = {
        "mcp": f"An AI assistant with the key {key}",
        "webhook": f"The webhook of the key {key}",
    }.get(str(detail.get("via")), f"The API key {key}")
    return f"{' '.join(who.split())} {act.said}."


def _sentence(ctx: AppContext, entry: dict[str, Any]) -> str | None:
    action = str(entry.get("action") or "")
    if action.startswith("automation."):
        return _automation_sentence(ctx, entry)
    if action == "permissions.refused" and getattr(ctx, "permissions", None) is not None:
        # A kid's or a guest's screen refused something (docs/PERMISSIONS.md).
        return ctx.permissions.sentence(entry)
    if action == "control.guarded" and getattr(ctx, "permissions", None) is not None:
        # A lock, the alarm, the garage or a PIN-guarded control used from a
        # screen, and who it was as far as a PIN or a sign-in says (#150).
        try:
            return ctx.permissions.guarded_sentence(entry)
        except Exception:  # noqa: BLE001 - a sentence is never worth a failed page
            return None
    if action == "permissions.override" and getattr(ctx, "permissions", None) is not None:
        # One person allowed or denied a thing over their profile (#150).
        try:
            return ctx.permissions.override_sentence(entry)
        except Exception:  # noqa: BLE001 - a sentence is never worth a failed page
            return None
    if action.startswith("permissions.grant") and getattr(ctx, "permissions", None) is not None:
        # A temporary grant given, taken back or run out (#126).
        try:
            return ctx.permissions.grant_sentence(entry)
        except Exception:  # noqa: BLE001 - a sentence is never worth a failed page
            return None
    if action.startswith("themes.") and entry.get("outcome", "ok") == "ok":
        try:
            text = _theme_sentence(ctx, action, entry.get("detail") or {})
        except Exception:  # noqa: BLE001 - a sentence is never worth a failed page
            text = None
        return f"{_actor(ctx, entry.get('actor'))} {text}." if text else None
    happened = _HAPPENED.get(action)
    if happened is not None:
        detail = entry.get("detail") or {}
        return happened.format(
            target=_target_name(ctx, action, entry.get("target")),
            version=detail.get("version") or "the new version",
            message=detail.get("message") or "",
            kind=_CRASH_KIND.get(str(detail.get("kind")), "screen"),
            name=detail.get("name") or "a screen",
        ).strip()
    said = _SAID.get(action)
    if said is None or entry.get("outcome", "ok") != "ok":
        return None
    detail = entry.get("detail") or {}
    text = said.format(
        target=detail.get("name") or _target_name(ctx, action, entry.get("target")),
        state="on" if detail.get("enabled") else "off",
        noun=NOUN.get(str(detail.get("kind") or ""), "thing"),
        at=f", at {detail['at']}" if detail.get("enabled") and detail.get("at") else "",
        version=detail.get("version") or "",
        for_an_hour=" for an hour" if detail.get("enabled") else "",
        for_hours=f" for {detail['hours']} hours" if detail.get("hours") else "",
        source="from the community gallery" if detail.get("source") == "gallery" else "from a file",
        policy={"notify": "tell me", "security": "install security fixes", "off": "off"}.get(
            str(detail.get("policy")), str(detail.get("policy"))
        ),
    )
    return f"{_actor(ctx, entry.get('actor'))} {text}."


@router.get("")
def activity(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    trash = trash_of(ctx)
    items: list[dict[str, Any]] = []
    for entry in trash.list():
        noun = NOUN.get(entry["kind"], "thing")
        items.append(
            {
                "id": entry["id"],
                "at": entry["deleted_at"],
                "sentence": f"{_actor(ctx, entry.get('by'))} deleted the {noun} “{entry['name']}”.",
                "undo": {"restore": entry["id"], "until": entry["expires_at"]},
            }
        )
    for index, entry in enumerate(ctx.audit.tail(AUDIT_READ)):
        sentence = _sentence(ctx, entry)
        if sentence:
            items.append(
                {
                    "id": f"audit-{index}-{entry.get('at')}",
                    "at": entry.get("at"),
                    "sentence": sentence,
                    "undo": None,
                }
            )
    items.sort(key=lambda item: str(item.get("at") or ""), reverse=True)
    return {"items": items[:SHOWN]}


@router.post("/restore/{entry_id}")
async def restore(
    entry_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    trash = trash_of(ctx)
    try:
        kept = trash.get(entry_id)
        if kept is not None and kept.get("kind") == "list":
            entry = await asyncio.to_thread(trash.put_back_list, ctx, entry_id)
            await ctx.local.sources_changed()
        else:
            entry = await asyncio.to_thread(trash.restore, entry_id)
    except RecordNotFound as error:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That is no longer kept, so it cannot be put back."
        ) from error
    except AlreadyThere as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A new one has taken its place. Remove that one first, then put this back.",
        ) from error
    kind = entry["kind"]
    if kind == "rule":
        await ctx.reload_rules()
    elif kind == "screen":
        _screen_back(ctx, entry["object_id"])
    ctx.audit.record(
        actor=admin.id,
        action="trash.restore",
        target=entry["object_id"],
        detail={"kind": kind, "name": entry["name"]},
        request=request,
    )
    noun = NOUN.get(kind, "thing")
    sentence = f"Put back the {noun} “{entry['name']}”."
    if kind == "screen":
        sentence += " Pair it again to bring it back on."
    return {"restored": trash.public(entry), "sentence": sentence}


def _screen_back(ctx: AppContext, panel_id: str) -> None:
    """A screen put back keeps its name, room and settings, but never its old
    key: the delete said the key stops working, and a screen deleted because
    the tablet went missing must not come back signed in. It pairs again.
    A room or board deleted since is let go, and Home Assistant hears of it."""
    panel = ctx.panels.revoke_token(panel_id)
    patch: dict[str, Any] = {}
    if panel.room_id and ctx.panels.get_room(panel.room_id) is None:
        patch["room_id"] = None
    if panel.dashboard_id and not ctx.dashboards.exists(panel.dashboard_id):
        patch["dashboard_id"] = None
    if patch:
        panel = ctx.panels.update(panel_id, patch)
    try:
        ctx.mqtt.announce(panel)
    except Exception:  # noqa: BLE001 - announced again on the next broker connect
        log.info("restore_announce_failed", panel=panel_id)
    ctx.screens.refresh_watched_soon()
