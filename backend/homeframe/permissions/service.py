"""Profiles at work: who is asking, which policies apply, and the refusals
written down (docs/PERMISSIONS.md).

Every path a person's tap takes through Homeframe names its caller the same
way (`panel:<id>`, `tv:<id>`, `user:<id>`, `guest`), so the check keys on that
string in one place: the service-call funnel (`ServiceCaller.gate`), the TV's
proxy, the screens' other HTTP routes (permissions/http.py) and the board a
screen is served (`board_for`). A caller that is none of these (a rule, Home
Assistant, the automation API) is the house's own configuration and has no
profile.
"""

from __future__ import annotations

import copy
import threading
import time
from datetime import date, datetime
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.models.person import person_id_for
from homeframe.permissions.model import (
    PERMISSIONS_RECORD_ID,
    PERMISSIONS_SCHEMA_VERSION,
    RESTRICTED,
    VOICE_PROFILES,
    Assignment,
    PermissionsConfig,
)
from homeframe.permissions.policy import (
    Fact,
    Policy,
    Refusal,
    blocked,
    check_call,
    check_category,
    may_play_next,
    music_level,
    policy_for,
)
from homeframe.permissions.voice import VoicePolicy
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)

#: The guest board on the trusted Wi-Fi, for anyone not signed in (#75).
VISITORS = "visitors"
#: A refusal repeated within this many seconds is counted, not written again.
AUDIT_QUIET_S = 30.0
#: The audit trail's action for a refusal (api/activity.py says it in words).
REFUSED = "permissions.refused"
#: An admin's preview: `as:<profile or screen>/user:<id>` (api/panel_ws).
PREVIEW_PREFIX = "as:"


class Conflict(Exception):
    """The record was saved by somebody else since it was read."""


class Permissions:
    def __init__(self, ctx: Any, collection: JsonCollection) -> None:
        self._ctx = ctx
        self._col = collection
        self._lock = threading.Lock()
        self._cached: PermissionsConfig | None = None
        self._quiet: dict[tuple[str, str, str], float] = {}
        from homeframe.permissions.scenes import SceneGuard

        #: The approved scenes and scripts, each checked against Home Assistant (#65).
        self.scenes = SceneGuard(ctx)

    @property
    def ctx(self) -> Any:
        return self._ctx

    # --- the record --------------------------------------------------------

    def get(self) -> PermissionsConfig:
        cached = self._cached
        if cached is not None:
            return cached
        try:
            raw = self._col.get(PERMISSIONS_RECORD_ID)
        except (RecordNotFound, StorageError):
            # No record: every screen and person Adult, as before profiles.
            raw = None
        if raw is None:
            config = PermissionsConfig()
        else:
            try:
                config = PermissionsConfig.model_validate(raw)
            except ValueError:
                log.exception("permissions_record_invalid")
                config = _salvaged(raw)
        self._cached = config
        return config

    def save(self, config: PermissionsConfig, *, revision: int | None = None) -> PermissionsConfig:
        with self._lock:
            current = self.get()
            if revision is not None and revision != current.revision:
                raise Conflict()
            config = config.model_copy(update={
                "id": PERMISSIONS_RECORD_ID,
                "schema_version": PERMISSIONS_SCHEMA_VERSION,
                "revision": current.revision + 1,
            })
            # Validated again as a whole: model_copy does not run validators.
            config = PermissionsConfig.model_validate(config.model_dump(mode="json"))
            self._col.put(PERMISSIONS_RECORD_ID, config.model_dump(mode="json"))
            self._cached = config
        log.info("permissions_saved", screens=len(config.screens), people=len(config.people))
        return config

    # --- what the check knows about the house --------------------------------

    def facts(self, entity_id: str) -> Fact | None:
        """An entity's domain, room, device class and name: the registry's, with
        the live state's attributes where the registry has nothing."""
        info = None
        registry = getattr(self._ctx, "registry", None)
        if registry is not None:
            info = registry.snapshot.entities.get(entity_id)
        state = None
        states = getattr(self._ctx, "states", None)
        if states is not None:
            state = states.get(entity_id)
        if info is None and state is None:
            return None
        attributes = (state or {}).get("attributes") or {}
        return Fact(
            domain=info.domain if info is not None else entity_id.partition(".")[0],
            area_id=info.area_id if info is not None else None,
            device_class=(info.device_class if info is not None and info.device_class
                          else attributes.get("device_class")),
            name=(info.name if info is not None and info.name
                  else str(attributes.get("friendly_name") or "")),
        )

    def screen_room(self, key: str) -> str | None:
        kind, _, ident = key.partition(":")
        if kind == "panel":
            panel = self._ctx.panels.get(ident)
            return panel.room_id if panel is not None else None
        if kind == "tv":
            try:
                from homeframe.tv import tvs

                return tvs.get(ident).get("room")
            except Exception:  # noqa: BLE001 - an unknown TV has no room
                return None
        return None

    # --- who is asking -------------------------------------------------------

    def _policy(self, assignment: Assignment, here: str | None) -> Policy | None:
        config = self.get()
        ended = assignment.expires is not None and assignment.expires < _today()
        options = config.options.get(assignment.profile)
        return policy_for(
            assignment.profile,
            options,
            here=here,
            ended=ended,
            simple_locks=config.simple_locks,
            music=assignment.music,
            play_next=assignment.play_next,
            scenes=self.scenes.allowed(options.scenes) if options is not None else (),
        )

    def screen_assignment(self, key: str) -> Assignment:
        return self.get().screens.get(key) or Assignment()

    def person_assignment(self, person_id: str | None, *, admin: bool = False) -> Assignment:
        if person_id:
            stored = self.get().people.get(person_id)
            if stored is not None:
                return stored
        return Assignment(profile="admin" if admin else "adult")

    def screen_policies(self, key: str) -> list[Policy]:
        policy = self._policy(self.screen_assignment(key), self.screen_room(key))
        return [policy] if policy is not None else []

    def user_policies(self, user_id: str) -> list[Policy]:
        account = self._ctx.users.get(user_id)
        if account is None:
            return []
        person = person_id_for(account.person_entity_id) if account.person_entity_id else None
        assignment = self.person_assignment(person, admin=account.role == "admin")
        policy = self._policy(assignment, None)
        return [policy] if policy is not None else []

    def preview_policies(self, value: str) -> list[Policy]:
        """An admin's Preview as: a profile (`kid`) or a screen (`panel:kitchen`)."""
        if value in RESTRICTED:
            policy = self._policy(Assignment(profile=value), None)
            return [policy] if policy is not None else []
        if value.startswith(("panel:", "tv:")) or value == VISITORS:
            return self.screen_policies(value)
        return []

    def policies_for(self, caller: str) -> list[Policy]:
        """The policies that apply to a caller; [] for one with no profile."""
        caller = caller or ""
        if caller.startswith(PREVIEW_PREFIX):
            return self.preview_policies(caller[len(PREVIEW_PREFIX):].split("/", 1)[0])
        config = self.get()
        if not config.restricts_anything:
            return []
        kind, _, ident = caller.partition(":")
        if kind == "panel" and ident:
            # Someone's own app (#90, panels/personal.py) is theirs: their
            # profile applies (a Kid's phone is a Kid's), and the screen's
            # own, if it was given one, as well.
            from homeframe.panels.personal import owner

            account = owner(self._ctx, self._ctx.panels.get(ident))
            if account is not None:
                return self.user_policies(account.id) + self.screen_policies(caller)
        if kind in ("panel", "tv") and ident:
            return self.screen_policies(caller)
        if kind == "user" and ident:
            return self.user_policies(ident)
        if caller == "guest":
            return self.screen_policies(VISITORS)
        return []

    # --- the checks ----------------------------------------------------------

    def gate(
        self, caller: str, domain: str, service: str, refs: set[str], other_targets: bool
    ) -> Refusal | None:
        """`ServiceCaller`'s check: None to go ahead, else why not (written down)."""
        policies = self.policies_for(caller)
        if not policies:
            return None
        refusal = check_call(
            policies, domain, service, refs, facts=self.facts, now=_now(),
            other_targets=other_targets,
        )
        if refusal is not None:
            self._write_down(caller, refusal, f"{domain}.{service}", sorted(refs))
        return refusal

    def check_route(self, caller: str, categories: list[str], path: str) -> Refusal | None:
        """The screens' other routes (permissions/http.py)."""
        policies = self.policies_for(caller)
        if not policies:
            return None
        for category in categories:
            refusal = check_category(policies, category, now=_now())
            if refusal is not None:
                self._write_down(caller, refusal, category, [path])
                return refusal
        return None

    def music_access(self, caller: str | None) -> dict[str, Any]:
        """What this caller may do with the music (#67): `level` full, queue
        or none; `play_next` (queue only); the house's guest `limit`; and
        `who`, the short name a "Guest added" badge shows."""
        policies = self.policies_for(caller) if caller else []
        return {
            "level": music_level(policies),
            "play_next": may_play_next(policies),
            "limit": self.get().guest_queue_limit,
            "who": self.short_name(caller or ""),
        }

    def refuse_music(self, caller: str, why: str, what: str) -> Refusal:
        """A music command a "queue only" caller may not send (#67), written
        down like every other refusal."""
        policies = self.policies_for(caller)
        profile = policies[0].profile if policies else "adult"
        refusal = Refusal(profile=profile, reason="guest_music", why=why)
        self._write_down(caller, refusal, "music", [what])
        return refusal

    def short_name(self, caller: str) -> str:
        """A caller in a few words, for a queue badge: the screen's name, the
        TV's, the person's, or "A guest"."""
        kind, _, ident = (caller or "").partition(":")
        try:
            if kind == "panel":
                panel = self._ctx.panels.get(ident)
                if panel is not None:
                    return panel.name
            elif kind == "tv":
                from homeframe.tv import tvs

                return str(tvs.get(ident).get("name") or ident)
            elif kind == "user":
                account = self._ctx.users.get(ident)
                if account is not None:
                    return account.name
        except Exception:  # noqa: BLE001 - a badge without a name is still a badge
            log.debug("permissions_short_name_failed", caller=caller)
        return "A guest"

    def write_down(self, caller: str, refusal: Refusal, what: str, targets: list[str],
                   *, extra: dict[str, Any] | None = None) -> None:
        """A refusal from elsewhere (the scoped voice, #68), written down like
        the screens' own."""
        self._write_down(caller, refusal, what, targets, extra=extra)

    def _write_down(self, caller: str, refusal: Refusal, what: str, targets: list[str],
                    *, extra: dict[str, Any] | None = None) -> None:
        log.info("permission_refused", caller=caller, profile=refusal.profile,
                 why=refusal.why, what=what, targets=targets[:8])
        key = (caller, what, ",".join(targets[:8]))
        now = time.monotonic()
        with self._lock:
            last = self._quiet.get(key)
            if last is not None and now - last < AUDIT_QUIET_S:
                return
            if len(self._quiet) > 512:
                self._quiet = {k: v for k, v in self._quiet.items() if now - v < AUDIT_QUIET_S}
            self._quiet[key] = now
        audit = getattr(self._ctx, "audit", None)
        if audit is None:
            return
        audit.record(
            actor=caller,
            action=REFUSED,
            target=targets[0] if targets else what,
            detail={"profile": refusal.profile, "why": refusal.why, "what": what,
                    "targets": targets[:8], **(extra or {})},
            outcome="refused",
        )

    def refusals(self, limit: int = 30) -> list[dict[str, Any]]:
        """The last refusals from the audit trail, newest first."""
        audit = getattr(self._ctx, "audit", None)
        if audit is None:
            return []
        try:
            entries = audit.tail(2000)
        except Exception:  # noqa: BLE001 - a missing trail is no refusals
            return []
        out = [entry for entry in entries if entry.get("action") == REFUSED][:limit]
        return [{**entry, "sentence": self.sentence(entry)} for entry in out]

    def who(self, caller: str) -> str:
        """A caller in the admin's words: the screen's or the person's name."""
        kind, _, ident = (caller or "").partition(":")
        if caller == "guest":
            return "A visitor on the Wi-Fi"
        if kind == "panel":
            panel = self._ctx.panels.get(ident)
            return f"The screen “{panel.name}”" if panel is not None else "A screen since removed"
        if kind == "tv":
            try:
                from homeframe.tv import tvs

                return f"The TV “{tvs.get(ident).get('name') or ident}”"
            except Exception:  # noqa: BLE001
                return "A TV since removed"
        if kind == "user":
            account = self._ctx.users.get(ident)
            return account.name if account is not None else "An account since removed"
        if caller.startswith(PREVIEW_PREFIX):
            return "Preview as"
        return "Somebody"

    def sentence(self, entry: dict[str, Any]) -> str:
        """A refusal in the admin's words (Activity and the Permissions page)."""
        detail = entry.get("detail") or {}
        what = str(detail.get("what") or "")
        target = str(entry.get("target") or "")
        if what == "voice":
            said = str(detail.get("text") or "").strip()
            thing = f"to ask by voice: “{said}”" if said else "to ask that by voice"
        elif what in _ROUTE_WORDS:
            thing = _ROUTE_WORDS[what]
        else:
            fact = self.facts(target) if "." in target else None
            thing = f"to use “{(fact.name if fact is not None and fact.name else target) or what}”"
        profile = str(detail.get("profile") or "").title()
        return f"{self.who(str(entry.get('actor') or ''))} ({profile}) was not allowed {thing}."

    # --- what a screen is served ---------------------------------------------

    def board_for(self, policies: list[Policy], record: dict[str, Any]) -> dict[str, Any]:
        """The board as this screen may use it: doors as status only, and a
        tile for a single thing it may never switch left off (the server
        refuses it anyway; this is so the glass does not offer it)."""
        if not policies:
            return record
        out = copy.deepcopy(record)
        no_doors = any(not policy.sensitive for policy in policies)
        # What the Doors sheet says under the doors (the runtime's `access.<ask>`).
        ask = "ask_adult" if any(p.profile == "kid" for p in policies) else "not_here"
        no_cameras = any(not policy.cameras for policy in policies)

        def gone(entity_id: Any) -> bool:
            return isinstance(entity_id, str) and blocked(policies, entity_id, self.facts)

        for page in out.get("pages") or []:
            for widget in page.get("widgets") or []:
                config = widget.get("config")
                if not isinstance(config, dict):
                    continue
                if widget.get("type") == "window" and no_doors:
                    locks = config.get("locks")
                    if isinstance(locks, list):
                        config["locks"] = {"entities": locks, "read_only": True, "ask": ask}
                    elif isinstance(locks, dict):
                        locks.update({"read_only": True, "ask": ask})
                if no_cameras:
                    for key in ("cameras", "camera", "doorbell"):
                        config.pop(key, None)
                for key, value in list(config.items()):
                    if key != "locks":
                        config[key] = _without(value, gone)
        for key in ("ambient", "chrome"):
            if isinstance(out.get(key), dict):
                out[key] = _without(out[key], gone)
        return out

    def hello(self, policies: list[Policy]) -> dict[str, Any] | None:
        """What the screen is told about its profile (None: unrestricted)."""
        if not policies:
            return None
        first = policies[0]
        return {
            "profile": first.profile,
            "profiles": [policy.profile for policy in policies],
            "settings": all(policy.settings for policy in policies),
            "ended": any(policy.ended for policy in policies),
            # The music this screen may use (#67): what music mode and the
            # music sheet draw. `play_next` is "queue only"'s one option.
            "music": music_level(policies),
            "play_next": may_play_next(policies),
        }

    def voice_policy(self, key: str) -> VoicePolicy | None:
        """A Kid or Guest screen's voice assistant, made concrete (#68); None for
        any other screen, whose voice is the house's own."""
        for policy in self.screen_policies(key):
            if policy.profile in VOICE_PROFILES:
                return self._voice_policy(policy, self.screen_room(key))
        return None

    def default_voice_policy(self, profile: str) -> VoicePolicy | None:
        """A profile's voice with no screen: a satellite Homeframe can't place."""
        policy = self._policy(Assignment(profile=profile), None)  # type: ignore[arg-type]
        return self._voice_policy(policy, None) if policy is not None else None

    def _voice_policy(self, policy: Policy, room: str | None) -> VoicePolicy:
        voice = self.get().voice(policy.profile)
        return VoicePolicy(
            profile=policy.profile,
            allow=frozenset(voice.categories(policy.profile)),
            room=room,
            # The profile's approved list, as far as its checks allow (#65).
            scenes=policy.scenes,
            enabled=voice.enabled,
            ended=policy.ended,
            music=policy.music,
            media_hours=policy.media_hours,
        )

    def voice_held_by(self, panel_id: str) -> str | None:
        """The profile that keeps this tablet's voice assistant off, or None.

        A tablet's wake word talks to Home Assistant's Assist, which acts as
        Home Assistant's own user, past every check here. On a Kid or Guest
        screen it runs only through the Homeframe integration's scoped agent
        (#68, voice/scoped.py): off while that profile's voice is off, the
        guest's stay has ended, or the integration has not routed this tablet
        through the scoped pipeline (docs/PERMISSIONS.md, "Voice").
        """
        state = self.voice_state(panel_id)
        return state["profile"] if state["mode"] == "off" else None

    def voice_state(self, panel_id: str) -> dict[str, Any]:
        """`ScopedVoice.state`: mode full, scoped or off, the profile, and why."""
        from homeframe.voice.scoped import scoped_voice_of

        return scoped_voice_of(self._ctx).state(panel_id)

    @staticmethod
    def simple(policies: list[Policy]) -> bool:
        """A Simple screen wears the Clear theme with the largest text."""
        return any(policy.profile == "simple" for policy in policies)


#: The screens' other routes, as a refusal names them.
_ROUTE_WORDS: dict[str, str] = {
    "media": "to use the TV and music",
    "music": "to change the music",
    "music_add": "to add to the music queue",
    "destructive": "to delete something",
    "settings": "to change the screen's settings",
    "cameras": "to see the cameras",
}


def _without(value: Any, gone: Any, depth: int = 0) -> Any:
    """`value` with every list item that is (or names only) a blocked entity
    removed. Dicts and lists are walked; anything else is kept as it is."""
    if depth > 10:
        return value
    if isinstance(value, dict):
        return {key: _without(item, gone, depth + 1) for key, item in value.items()}
    if isinstance(value, list):
        kept = []
        for item in value:
            if isinstance(item, str) and gone(item):
                continue
            if isinstance(item, dict):
                named = item.get("entity") or item.get("entity_id")
                if isinstance(named, str) and gone(named):
                    continue
            kept.append(_without(item, gone, depth + 1))
        return kept
    return value


def _salvaged(raw: Any) -> PermissionsConfig:
    """A record that no longer validates (edited by hand) must not open anything
    up: every assignment that still reads is kept, the options are dropped (the
    profiles' own are stricter than any option), and nothing becomes Adult that
    was not."""
    keep: dict[str, dict[str, Assignment]] = {"screens": {}, "people": {}}
    for part in keep:
        for key, value in ((raw or {}).get(part) or {}).items():
            try:
                keep[part][str(key)] = Assignment.model_validate(value)
            except ValueError:
                # Unreadable: the strictest profile, rather than none at all.
                keep[part][str(key)] = Assignment(profile="guest", expires=date(2000, 1, 1))
    try:
        revision = (raw or {}).get("revision", 0)
        return PermissionsConfig.model_validate({**keep, "revision": revision})
    except ValueError:
        return PermissionsConfig()


def _now() -> datetime:
    """The house's local time (core/timezone.py sets the process's zone)."""
    return datetime.now().astimezone()


def _today() -> date:
    return _now().date()


def permissions_of(ctx: Any) -> Permissions | None:
    return getattr(ctx, "permissions", None)


def voice_held_by(ctx: Any, panel_id: str) -> str | None:
    """`Permissions.voice_held_by`, for a context that may have no permissions."""
    permissions = permissions_of(ctx)
    return permissions.voice_held_by(panel_id) if permissions is not None else None
