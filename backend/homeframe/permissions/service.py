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
import secrets
import threading
import time
from dataclasses import replace
from datetime import date, datetime
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.models.person import person_id_for
from homeframe.permissions.grants import (
    GRANTS_RECORD_ID,
    MAX_LIVE,
    Grant,
    GrantRefused,
    GrantsRecord,
    tidy,
    validate_new,
)
from homeframe.permissions.model import (
    OVERRIDE_CAPABILITIES,
    PERMISSIONS_RECORD_ID,
    PERMISSIONS_SCHEMA_VERSION,
    RESTRICTED,
    VOICE_PROFILES,
    Assignment,
    PermissionsConfig,
)
from homeframe.permissions.policy import (
    SENSITIVE_DOMAINS,
    Fact,
    Policy,
    Refusal,
    blocked,
    check_call,
    check_category,
    is_sensitive,
    may_play_next,
    music_level,
    policy_for,
    with_allows,
    with_denials,
    with_grants,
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
#: The audit trail's actions for temporary grants (#126).
GRANTED = "permissions.grant"
REVOKED = "permissions.grant_revoke"
EXPIRED = "permissions.grant_expired"
#: The audit trail's action for one person's override set or cleared (#150).
OVERRIDE = "permissions.override"
#: The audit trail's action for a guarded control used from a screen (#150):
#: a lock, the alarm, a garage door, a gate or a door, or anything the board
#: asks a PIN for. `outcome` "refused" is a wrong PIN.
GUARDED = "control.guarded"
#: Expired grants are looked for (and written down) at most this often.
EXPIRY_SWEEP_S = 30.0


class Conflict(Exception):
    """The record was saved by somebody else since it was read."""


class Permissions:
    def __init__(self, ctx: Any, collection: JsonCollection) -> None:
        self._ctx = ctx
        self._col = collection
        self._lock = threading.Lock()
        self._cached: PermissionsConfig | None = None
        self._quiet: dict[tuple[str, str, str], float] = {}
        self._grants: GrantsRecord | None = None
        self._swept = 0.0
        #: TVs whose grant ran out since anyone asked (permissions/expiry.py).
        self._ended_tvs: set[str] = set()
        #: Signs a sensitive grant's confirmation (grants.py `confirm_token`).
        self._confirm_secret = secrets.token_bytes(32)
        from homeframe.permissions.scenes import SceneGuard

        #: The approved scenes and scripts, each checked against Home Assistant (#65).
        self.scenes = SceneGuard(ctx)
        from homeframe.permissions.sentences import SentenceGuard

        #: Sentence automations a Kid or Guest tablet's voice would still run (#109).
        self.sentences = SentenceGuard(ctx)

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

    # --- temporary grants (#126) ---------------------------------------------

    def grants_record(self) -> GrantsRecord:
        cached = self._grants
        if cached is not None:
            return cached
        try:
            raw = self._col.get(GRANTS_RECORD_ID)
        except (RecordNotFound, StorageError):
            raw = None
        record = GrantsRecord()
        if raw is not None:
            try:
                record = GrantsRecord.model_validate(raw)
            except ValueError:
                # A record edited by hand that no longer reads grants nothing:
                # a grant only ever opens things up.
                log.exception("permission_grants_invalid")
        self._grants = record
        return record

    def _put_grants(self, grants: list[Grant]) -> GrantsRecord:
        current = self.grants_record()
        record = GrantsRecord(grants=tidy(grants, _now()), revision=current.revision + 1)
        self._col.put(GRANTS_RECORD_ID, record.model_dump(mode="json"))
        self._grants = record
        return record

    def grants(self) -> list[Grant]:
        """Every grant kept: the live ones first, then the recently ended."""
        self.note_expired(force=True)
        return list(self.grants_record().grants)

    def live_grants(self, to: str, now: datetime | None = None) -> list[Grant]:
        """The grants that hold for `to` (`person:<id>` or a screen key) right now."""
        now = now or _now()
        return [g for g in self.grants_record().grants if g.to == to and g.live(now)]

    def grant(self, grant: Grant, *, actor: str, confirm: str | None = None,
              request: Any = None) -> Grant:
        """Keep a new grant (grants.py `validate_new`), written down. Raises
        GrantRefused in the admin's words."""
        now = _now()
        grant = validate_new(
            grant, now=now, profile=self._profile_of(grant.to),
            is_sensitive=lambda entity: is_sensitive(entity, self.facts(entity)),
            confirm=confirm, secret=self._confirm_secret)
        with self._lock:
            current = list(self.grants_record().grants)
            if sum(1 for g in current if g.live(now)) >= MAX_LIVE:
                raise GrantRefused("There are too many grants; revoke some first")
            grant = grant.model_copy(update={"created_at": now, "created_by": actor,
                                             "revoked_at": None, "revoked_by": None,
                                             "expiry_noted": False})
            self._put_grants([*current, grant])
        self._audit(GRANTED, actor, grant, request=request)
        log.info("permission_granted", to=grant.to, capability=grant.capability,
                 sensitive=grant.sensitive, until=grant.until.isoformat())
        return grant

    def revoke(self, grant_id: str, *, actor: str, request: Any = None) -> Grant | None:
        """End a grant now; None when there is no such live grant."""
        now = _now()
        with self._lock:
            current = list(self.grants_record().grants)
            found = next((g for g in current if g.id == grant_id and g.live(now)), None)
            if found is None:
                return None
            ended = found.model_copy(update={"revoked_at": now, "revoked_by": actor,
                                             "expiry_noted": True})
            self._put_grants([ended if g.id == grant_id else g for g in current])
        self._audit(REVOKED, actor, ended, request=request)
        return ended

    def note_expired(self, *, force: bool = False) -> None:
        """Write each grant that ran out to the audit trail, once. Expiry
        itself needs nothing: a grant past its time is not read by the check."""
        clock = time.monotonic()
        if not force and clock - self._swept < EXPIRY_SWEEP_S:
            return
        self._swept = clock
        now = _now()
        record = self.grants_record()
        due = [g for g in record.grants
               if g.revoked_at is None and not g.live(now) and not g.expiry_noted]
        if not due:
            return
        with self._lock:
            ids = {g.id for g in due}
            self._put_grants([g.model_copy(update={"expiry_noted": True}) if g.id in ids else g
                              for g in self.grants_record().grants])
        for grant in due:
            self._audit(EXPIRED, "homeframe", grant)
        # A TV still draws what it was given until it is told (#150).
        tvs = {grant.to.removeprefix("tv:") for grant in due if grant.to.startswith("tv:")}
        if tvs:
            with self._lock:
                self._ended_tvs |= tvs

    def take_ended_tvs(self) -> list[str]:
        """The TVs whose grant ran out since this was last asked, once each."""
        with self._lock:
            ended, self._ended_tvs = sorted(self._ended_tvs), set()
        return ended

    def confirm_token(self, grant: Grant) -> str:
        from homeframe.permissions.grants import confirm_token

        return confirm_token(grant, self._confirm_secret)

    def _profile_of(self, to: str) -> str:
        if to.startswith("person:"):
            return self.person_assignment(to.removeprefix("person:")).profile
        return self.screen_assignment(to).profile

    def _audit(self, action: str, actor: str, grant: Grant, *, request: Any = None) -> None:
        audit = getattr(self._ctx, "audit", None)
        if audit is None:
            return
        audit.record(
            actor=actor, action=action, target=grant.to,
            detail={"grant": grant.id, "to": grant.to, "capability": grant.capability,
                    "entities": grant.entities, "rooms": grant.rooms,
                    "until": grant.until.isoformat(), "sensitive": grant.sensitive,
                    "note": grant.note},
            request=request,
        )

    def grant_sentence(self, entry: dict[str, Any]) -> str:
        """A grant's audit entry in the admin's words (Activity)."""
        detail = entry.get("detail") or {}
        to = str(detail.get("to") or entry.get("target") or "")
        who = self._grantee(to)
        what = self._grant_words(detail)
        until = str(detail.get("until") or "")
        try:
            when = datetime.fromisoformat(until).astimezone().strftime("%b %-d, %-I:%M %p")
        except ValueError:
            when = until
        action = entry.get("action")
        actor = str(entry.get("actor") or "")
        by = self.who(actor if ":" in actor else f"user:{actor}")
        if action == GRANTED:
            return f"{by} let {who} {what} until {when}."
        if action == REVOKED:
            return f"{by} ended {who}’s permission to {what}."
        return f"{who}’s permission to {what} ran out at {when}."

    def override_sentence(self, entry: dict[str, Any]) -> str:
        """An override's audit entry in the admin's words (Activity, #150)."""
        detail = entry.get("detail") or {}
        who = self._grantee(f"person:{detail.get('person') or ''}")
        what = self._grant_words({"capability": detail.get("capability")})
        actor = str(entry.get("actor") or "")
        by = self.who(actor if ":" in actor else f"user:{actor}")
        effect = detail.get("effect")
        if effect == "allow":
            return f"{by} set an override: {who} may always {what}."
        if effect == "deny":
            return f"{by} set an override: {who} may never {what}."
        return f"{by} cleared an override: {who} goes by their profile to {what}."

    def _grantee(self, to: str) -> str:
        if to.startswith("person:"):
            ident = to.removeprefix("person:")
            people = getattr(self._ctx, "people", None)
            try:
                record = people.get(ident) if people is not None else None
            except Exception:  # noqa: BLE001 - a name is never worth a failed page
                record = None
            name = getattr(record, "display_name", None) if record is not None else None
            if not name:
                # Not in Homeframe's people yet: the account they sign in with.
                users = getattr(self._ctx, "users", None)
                for user_id in (users.list_ids() if users is not None else []):
                    account = users.get(user_id)
                    entity = getattr(account, "person_entity_id", None)
                    if entity and person_id_for(entity) == ident:
                        name = account.name
                        break
            return name or ident
        return self.who(to if to != VISITORS else "guest")

    def grant_words(self, detail: dict[str, Any]) -> str:
        """What a grant lets one do, in words ("use the TV and music")."""
        return self._grant_words(detail)

    def _grant_words(self, detail: dict[str, Any]) -> str:
        capability = str(detail.get("capability") or "")
        if capability == "things":
            names = []
            for entity in detail.get("entities") or []:
                fact = self.facts(str(entity))
                names.append(fact.name if fact is not None and fact.name else str(entity))
            return ("use " + ", ".join(names)) if names else "use some things"
        return {"cameras": "see the cameras", "music": "control the music",
                "media": "use the TV and music", "climate": "change the heating and cooling",
                "lists": "change the lists", "calendars": "change the calendars",
                }.get(capability, f"switch the {capability}")

    def shadow(self, config: PermissionsConfig) -> Permissions:
        """This service reading `config` instead of the stored record, for the
        matrix's preview of an unsaved change (#126). It writes nothing: no
        expiry sweep, no audit, no save."""
        other = copy.copy(self)
        other._cached = PermissionsConfig.model_validate(config.model_dump(mode="json"))
        other._lock = threading.Lock()
        other._swept = float("inf")
        other._ended_tvs = set()
        other._ctx = _NoAudit(self._ctx)
        return other

    def matrix(self, people: list[dict[str, Any]], screens: list[dict[str, Any]]) -> list[dict]:
        """Who can do what (#126, permissions/matrix.py): a row per person and
        per screen, each cell the check's own answer now."""
        from homeframe.permissions.matrix import cells

        rows: list[dict[str, Any]] = []
        for person in people:
            pid = str(person["id"])
            admin = bool(person.get("admin"))
            assignment = self.person_assignment(pid, admin=admin)
            policies = self.person_policies(pid, admin=admin)
            rows.append({
                "key": f"person:{pid}", "kind": "person", "name": person.get("name") or pid,
                "profile": assignment.profile, "rooms": list(assignment.rooms),
                "ended": any(p.ended for p in policies),
                # This person's overrides (#150), as stored.
                "overrides": self.get().overrides_of(pid),
                "cells": cells(policies, admin=admin, facts=self.facts,
                               grants=self.live_grants(f"person:{pid}"),
                               overrides=self.get().overrides_of(pid)),
            })
        for screen in screens:
            key = str(screen["key"])
            assignment = self.screen_assignment(key)
            policies = self.screen_policies(key)
            rows.append({
                "key": key, "kind": screen.get("kind") or key.partition(":")[0],
                "name": screen.get("name") or key, "profile": assignment.profile,
                "room": screen.get("room"), "unknown_voice": assignment.unknown_voice,
                "ended": any(p.ended for p in policies),
                "cells": cells(policies, admin=False, facts=self.facts,
                               grants=self.live_grants(key)),
            })
        return rows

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

    def _policy(self, assignment: Assignment, here: str | None, *,
                grants_of: str | None = None) -> Policy | None:
        """One profile made concrete: the assignment's profile and options,
        a person's own rooms (#126), and the live grants of `grants_of`
        (`person:<id>` or a screen key, #126)."""
        config = self.get()
        ended = assignment.expires is not None and assignment.expires < _today()
        options = config.options.get(assignment.profile)
        policy = policy_for(
            assignment.profile,
            options,
            here=here,
            ended=ended,
            simple_locks=config.simple_locks,
            music=assignment.music,
            play_next=assignment.play_next,
            scenes=self.scenes.allowed(options.scenes) if options is not None else (),
            own_rooms=assignment.rooms,
        )
        # One person's overrides (#150): the allows first, then the grants,
        # then the denials, so a deny wins over both. People only.
        overrides = (config.overrides_of(grants_of.removeprefix("person:"))
                     if grants_of and grants_of.startswith("person:") else {})
        if overrides:
            policy = with_allows(policy, overrides)
        if policy is not None and grants_of:
            self.note_expired()
            live = self.live_grants(grants_of)
            if not grants_of.startswith(("person:", "panel:")):
                # The hard rule, asked again at the check: a TV and the
                # visitors are never given a lock, whatever is stored (#150).
                live = [grant for grant in live if not grant.sensitive]
            if live:
                policy = with_grants(policy, live)
        if overrides:
            policy = with_denials(policy, assignment.profile, overrides, ended=ended)
        if policy is not None and policy.never:
            # ... held inside the scenes and scripts they run, too (#150).
            policy = replace(policy, inside=self.scenes.inside)
        return policy

    def screen_assignment(self, key: str) -> Assignment:
        return self.get().screens.get(key) or Assignment()

    def person_assignment(self, person_id: str | None, *, admin: bool = False) -> Assignment:
        if person_id:
            stored = self.get().people.get(person_id)
            if stored is not None:
                return stored
        return Assignment(profile="admin" if admin else "adult")

    def screen_policies(self, key: str) -> list[Policy]:
        policy = self._policy(self.screen_assignment(key), self.screen_room(key), grants_of=key)
        return [policy] if policy is not None else []

    def person_policies(self, person_id: str | None, *, admin: bool = False,
                        here: str | None = None) -> list[Policy]:
        """A person's policy (#126): their profile, their own rooms and their
        live grants. `here` is the room of the shared screen Homeframe knows
        them at (their voice); None on their own phone."""
        assignment = self.person_assignment(person_id, admin=admin)
        policy = self._policy(assignment, here,
                              grants_of=f"person:{person_id}" if person_id else None)
        if policy is not None and here and policy.rooms is not None:
            # At a shared screen a person also has the room it is in, as a
            # guest does: their own rooms are in addition to it (#126).
            policy = replace(policy, rooms=policy.rooms | {here})
        return [policy] if policy is not None else []

    def user_policies(self, user_id: str) -> list[Policy]:
        account = self._ctx.users.get(user_id)
        if account is None:
            return []
        person = person_id_for(account.person_entity_id) if account.person_entity_id else None
        if account.role != "admin" and account.oidc_profile == "kid":
            # The identity provider's groups say this account is a kid's
            # (#140, auth/oidc.py). It is held to the Kid profile unless the
            # house already gave its person a restricted one, which stands.
            stored = self.person_assignment(person)
            if stored.profile not in ("kid", "guest", "simple"):
                policy = self._policy(
                    Assignment(profile="kid", rooms=stored.rooms), None,
                    grants_of=f"person:{person}" if person else None,
                )
                return [policy] if policy is not None else []
        return self.person_policies(person, admin=account.role == "admin")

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
        if refusal is not None and refusal.via:
            # A scene or script refused for what is inside it (#150): which.
            refusal = replace(refusal, said=self.inside_words(refusal))
            self._write_down(caller, refusal, f"{domain}.{service}", [refusal.via],
                             extra={"touches": refusal.touches, "via": refusal.via})
            return refusal
        if refusal is not None:
            self._write_down(caller, refusal, f"{domain}.{service}", sorted(refs))
        return refusal

    def inside_words(self, refusal: Refusal) -> str:
        """Why a scene or script was refused for what is inside it (#150), in
        words: "Movie Night turns on Living Room TV, which you may never use"."""
        via = self._name_of(refusal.via or "")
        if refusal.touches is None:
            return f"{via} can’t be checked for what you may never use, so it can’t run for you"
        return f"{via} uses {self._name_of(refusal.touches)}, which you may never use"

    def _name_of(self, entity_id: str) -> str:
        fact = self.facts(entity_id) if entity_id else None
        return fact.name if fact is not None and fact.name else entity_id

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

    # --- who used a guarded control (#150) -----------------------------------

    def note_guarded(self, caller: str, domain: str, service: str, refs: set[str], *,
                     pin_checked: bool, pin_user: str | None, ok: bool) -> None:
        """`ServiceCaller`'s witness: write down a guarded control used from a
        screen, with who it was as far as Homeframe knows.

        Guarded is a call the board asked a PIN for, or one on a lock, the
        alarm, a garage door, a gate or a door. Who is one of three things,
        and never a guess from who is home or in the room:

        - `pin`: a PIN was typed and was right; `account` is whose PIN it is.
          That is the PIN's owner, which is all a PIN can say.
        - `account`: the screen is somebody's own app (#90); `account` is them.
        - `nobody`: a shared screen and no PIN. "Someone at <screen>".

        The PIN itself is never passed here, kept or written.
        """
        kind, _, ident = (caller or "").partition(":")
        if kind != "panel" or not ident:
            return
        if not pin_checked and not (
            domain in SENSITIVE_DOMAINS or "garage" in f"{domain}.{service}"
            or any(is_sensitive(ref, self.facts(ref)) for ref in refs)
        ):
            return
        from homeframe.chores.household import HOUSEHOLD_PIN

        by, account = "nobody", None
        if pin_checked and ok and pin_user == HOUSEHOLD_PIN:
            # The household PIN from before each adult had their own (#239):
            # a shared PIN names nobody.
            by = "household_pin"
        elif pin_checked and ok and pin_user:
            by, account = "pin", pin_user
        else:
            from homeframe.panels.personal import owner

            mine = owner(self._ctx, self._ctx.panels.get(ident))
            if mine is not None:
                by, account = "account", mine.id
        targets = sorted(refs)[:8]
        what = f"{domain}.{service}"
        key = (caller, f"guarded:{what}:{by}:{account}:{ok}", ",".join(targets))
        now = time.monotonic()
        with self._lock:
            last = self._quiet.get(key)
            # The same tap again within a few seconds is one line, not ten.
            if last is not None and now - last < GUARDED_QUIET_S:
                return
            self._quiet[key] = now
        audit = getattr(self._ctx, "audit", None)
        if audit is None:
            return
        audit.record(
            actor=caller, action=GUARDED, target=targets[0] if targets else what,
            detail={"what": what, "targets": targets, "by": by, "account": account,
                    "screen": ident, "asked": pin_checked},
            outcome="ok" if ok else "refused",
        )

    def guarded_sentence(self, entry: dict[str, Any]) -> str:
        """A guarded control's audit entry in the admin's words (Activity)."""
        detail = entry.get("detail") or {}
        target = str(entry.get("target") or "")
        fact = self.facts(target) if "." in target else None
        thing = f"“{(fact.name if fact is not None and fact.name else target)}”"
        more = len(detail.get("targets") or []) - 1
        if more > 0:
            thing += f" and {more} more"
        panel = self._ctx.panels.get(str(detail.get("screen") or ""))
        screen = f"the screen “{panel.name}”" if panel is not None else "a screen since removed"
        account = self._ctx.users.get(str(detail.get("account") or "")) \
            if detail.get("account") else None
        name = account.name if account is not None else "an account since removed"
        verb = _GUARDED_VERBS.get(str(detail.get("what") or "").partition(".")[2], "used")
        if entry.get("outcome") == "refused":
            return f"Someone at {screen} typed a wrong PIN for {thing}."
        by = detail.get("by")
        if by == "pin":
            return f"Someone at {screen} {verb} {thing} with {name}’s PIN."
        if by == "household_pin":
            return (f"Someone at {screen} {verb} {thing} with the household PIN. "
                    "Set each adult's own PIN to know who.")
        if by == "account":
            return f"{name} {verb} {thing} from their own app, “{panel.name if panel else '?'}”."
        return f"Someone at {screen} {verb} {thing}. No PIN was asked for, so there is no name."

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
        if kind == "person" and ident:
            # A grown-up the voice ID knew, giving access by voice (#239).
            return self._grantee(caller)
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
        why = ""
        if detail.get("via"):
            # A scene or script refused for what is inside it (#150).
            touches = str(detail.get("touches") or "")
            why = (f": it uses “{self._name_of(touches)}”, which they may never use" if touches
                   else ": what it does can’t be read, and they have a “Never allowed”")
        who = self.who(str(entry.get("actor") or ""))
        return f"{who} ({profile}) was not allowed {thing}{why}."

    # --- what a screen is served ---------------------------------------------

    def board_for(self, policies: list[Policy], record: dict[str, Any]) -> dict[str, Any]:
        """The board as this screen may use it: doors as status only, and a
        tile for a single thing it may never switch left off (the server
        refuses it anyway; this is so the glass does not offer it)."""
        if not policies:
            return record
        out = copy.deepcopy(record)
        # A live, confirmed grant to a door (#126) shows the Doors sheet's
        # controls; the server still refuses every door it does not name.
        no_doors = any(not policy.sensitive and not policy.granted_doors for policy in policies)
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
        policies = self.screen_policies(key)
        for policy in policies:
            if policy.profile in VOICE_PROFILES:
                return self._voice_policy(policy, self.screen_room(key))
        if policies:
            # Simple, or an Adult screen given less of the music: the house's own.
            return None
        # An Adult tablet that holds voices it does not know to a cautious
        # profile (#126): only with the house's voice ID to tell who spoke.
        config = self.get()
        cautious = self.screen_assignment(key).unknown_voice
        if cautious is None or not config.voice_speaker_entity or not key.startswith("panel:"):
            return None
        policy = self._policy(Assignment(profile=cautious), self.screen_room(key))
        if policy is None:
            return None
        return replace(self._voice_policy(policy, self.screen_room(key)), unknown=True)

    def person_voice_policy(self, person_id: str, room: str | None) -> VoicePolicy | None:
        """A person the voice ID knows, at a screen in `room` (#126): None
        when their voice is the house's own (Adult, Admin, Simple), else their
        Kid or Guest profile's voice in this room and their own rooms."""
        assignment = self.person_assignment(person_id)
        if assignment.profile not in VOICE_PROFILES:
            return None
        policy = self._policy(assignment, room)
        if policy is None:
            return None
        voice = replace(self._voice_policy(policy, room), rooms=frozenset(assignment.rooms))
        # What an admin denied this person (#150) their voice loses too. An
        # allow adds nothing by voice, as a temporary grant adds nothing.
        gone = {_VOICE_OF.get(capability, capability)
                for capability, effect in self.get().overrides_of(person_id).items()
                if effect == "deny"}
        return replace(voice, allow=voice.allow - gone) if gone else voice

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
            # A person's "Never allowed", inside an approved scene too (#150).
            never=policy.never,
            inside=policy.inside,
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


#: An override's capability as the scoped voice's category (model.py
#: VOICE_CATEGORIES), where the two differ: TV and music is the voice's music.
_VOICE_OF: dict[str, str] = {"media": "music"}

#: The same guarded tap again within this many seconds is not written again.
GUARDED_QUIET_S = 3.0
#: A guarded call's service in a word (Activity); anything else is "used".
_GUARDED_VERBS: dict[str, str] = {
    "unlock": "opened", "lock": "locked", "open": "opened",
    "open_cover": "opened", "close_cover": "closed", "stop_cover": "stopped",
    "alarm_disarm": "disarmed", "alarm_arm_home": "armed", "alarm_arm_away": "armed",
    "alarm_arm_night": "armed", "alarm_arm_vacation": "armed",
    "alarm_arm_custom_bypass": "armed",
}

#: The screens' other routes, as a refusal names them.
_ROUTE_WORDS: dict[str, str] = {
    "media": "to use the TV and music",
    "music": "to change the music",
    "music_add": "to add to the music queue",
    "destructive": "to delete something",
    "settings": "to change the screen's settings",
    "cameras": "to see the cameras",
}


class _NoAudit:
    """A context that writes nothing to the audit trail (a shadow's)."""

    def __init__(self, ctx: Any) -> None:
        self._inner = ctx
        self.audit = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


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
    # A deny only ever closes things, so each one that still reads is kept;
    # an allow opens things, so none is.
    denies: dict[str, dict[str, str]] = {}
    stored = (raw or {}).get("overrides")
    for person, mine in (stored.items() if isinstance(stored, dict) else ()):
        if not isinstance(mine, dict):
            continue
        kept = {str(capability): "deny" for capability, effect in mine.items()
                if effect == "deny" and capability in OVERRIDE_CAPABILITIES}
        if kept:
            denies[str(person)] = kept
    try:
        revision = (raw or {}).get("revision", 0)
        try:
            return PermissionsConfig.model_validate(
                {**keep, "overrides": denies, "revision": revision})
        except ValueError:
            log.exception("permissions_overrides_unreadable")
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
