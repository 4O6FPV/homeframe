"""Temporary grants (#126, docs/PERMISSIONS.md "Temporary access"): an admin
gives a person or a screen one more thing until a time. "The sitter can use
the front door until 21:00."

A grant only ever adds to the profile of the one it is given to (a person, or
one screen), and only until its time: the check (policy.py) reads the grants
that are live at the moment of each call, so one past its time, or revoked,
allows nothing from that moment, on every road. When a screen and a person
both apply, each keeps its own grants and the stricter still wins.

What a grant can be:

- a kind of thing (lights, climate, TV and music, ...), in the rooms its
  profile already has or in the rooms the grant names;
- the cameras, or full control of the music;
- particular things by name (`things`): a lamp, or a lock, a garage door or
  the alarm. Those are **sensitive**: given only with an explicit confirmation
  (`confirm` must repeat a token the first, refused, request handed back, so
  the admin confirms exactly what they saw), never to a Kid profile, never to
  the visitors on the Wi-Fi or a TV, for at most `SENSITIVE_MAX`, and never by
  voice. Scenes, scripts and automations are not grantable: a script can do
  anything (Approved scenes and scripts, #65, is their road).

Every grant, every revocation and every expiry is written to the audit trail.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from homeframe.permissions.model import FORBIDDEN_KINDS, KINDS

GRANTS_RECORD_ID = "permission_grants"
#: A grant reaches this far ahead at most.
GRANT_MAX = timedelta(days=31)
#: A grant to a lock, the alarm or a garage door reaches this far ahead at most.
SENSITIVE_MAX = timedelta(days=7)
#: Revoked and expired grants kept for the admin to see.
KEEP_ENDED = 50
#: Live grants at most.
MAX_LIVE = 100

#: Kinds of thing (KINDS, less scenes) plus the routes' own capabilities and
#: particular things by name.
GRANT_KINDS: tuple[str, ...] = tuple(kind for kind in KINDS if kind not in FORBIDDEN_KINDS)
GrantCapability = Literal[
    "lights", "switches", "fans", "covers", "climate", "media", "lists", "calendars", "vacuums",
    "cameras", "music", "things",
]
CAPABILITIES: tuple[str, ...] = (*GRANT_KINDS, "cameras", "music", "things")
#: Never grantable by name: they can do anything (#65 approves them instead).
UNGRANTABLE_DOMAINS: frozenset[str] = frozenset(
    {"scene", "script", "automation", "homeassistant", "shell_command", "rest_command",
     "python_script", "pyscript", "hassio"})

_TARGET = re.compile(
    r"^(panel|tv):[a-z0-9][a-z0-9_-]{0,63}$|^visitors$|^person:[a-z0-9][a-z0-9_-]{0,96}$")
_ROOM = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_ENTITY = re.compile(r"^[a-z_]+\.[a-z0-9_]{1,128}$")


class Grant(BaseModel):
    id: str = Field(default_factory=lambda: secrets.token_hex(6))
    #: `person:<id>`, `panel:<id>`, `tv:<id>` or `visitors`.
    to: str
    capability: GrantCapability
    #: For a kind: only in these rooms. Empty: the rooms the profile has.
    rooms: list[str] = Field(default_factory=list, max_length=32)
    #: For `things`: the entity ids.
    entities: list[str] = Field(default_factory=list, max_length=16)
    #: Until when (an instant; the admin's local time as it was given).
    until: datetime
    #: A lock, the alarm, a garage door or a door among `entities`, confirmed.
    sensitive: bool = False
    note: str = Field(default="", max_length=120)
    created_at: datetime | None = None
    created_by: str | None = None
    revoked_at: datetime | None = None
    revoked_by: str | None = None
    #: The expiry was written to the audit trail.
    expiry_noted: bool = False

    @field_validator("to")
    @classmethod
    def _to(cls, value: str) -> str:
        value = value.strip()
        if not _TARGET.match(value):
            raise ValueError(f"{value!r} is not a person or a screen")
        return value

    @field_validator("rooms")
    @classmethod
    def _rooms(cls, values: list[str]) -> list[str]:
        for value in values:
            if not _ROOM.match(value):
                raise ValueError(f"{value!r} is not a room id")
        return sorted(set(values))

    @field_validator("entities")
    @classmethod
    def _entities(cls, values: list[str]) -> list[str]:
        out: list[str] = []
        for value in values:
            value = value.strip().lower()
            if not _ENTITY.match(value):
                raise ValueError(f"{value!r} is not an entity id")
            if value.partition(".")[0] in UNGRANTABLE_DOMAINS:
                raise ValueError("Scenes, scripts and automations can't be granted: approve "
                                 "them under the profile's options instead")
            if value not in out:
                out.append(value)
        return out

    @field_validator("until")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("a grant's end needs a time zone")
        return value

    @model_validator(mode="after")
    def _shape(self) -> Grant:
        if self.capability == "things":
            if not self.entities:
                raise ValueError("Name at least one thing")
            if self.rooms:
                raise ValueError("Things by name have no rooms")
        else:
            if self.entities:
                raise ValueError("Only “things” names entities")
            if self.rooms and self.capability not in GRANT_KINDS:
                raise ValueError("Only a kind of thing has rooms")
        return self

    def live(self, now: datetime) -> bool:
        return self.revoked_at is None and now < self.until

    @property
    def person(self) -> str | None:
        return self.to.removeprefix("person:") if self.to.startswith("person:") else None


class GrantsRecord(BaseModel):
    id: str = GRANTS_RECORD_ID
    grants: list[Grant] = Field(default_factory=list)
    revision: int = Field(default=0, ge=0)


class GrantRefused(Exception):
    """A grant that may not be given, in the admin's words."""

    def __init__(self, message: str, *, code: str = "refused", **extra: object) -> None:
        super().__init__(message)
        self.code = code
        self.extra = extra


def validate_new(
    grant: Grant,
    *,
    now: datetime,
    profile: str,
    is_sensitive: Callable[[str], bool],
    confirm: str | None,
    secret: bytes,
) -> Grant:
    """The checks before a grant is kept; raises GrantRefused. Returns the
    grant with `sensitive` set from what it names (never from the request)."""
    if grant.until <= now:
        raise GrantRefused("That time has already passed")
    sensitive = [entity for entity in grant.entities if is_sensitive(entity)]
    limit = SENSITIVE_MAX if sensitive else GRANT_MAX
    if grant.until - now > limit:
        days = limit.days
        raise GrantRefused(
            f"A grant can last at most {days} days" if not sensitive else
            f"Access to a lock, the alarm or a garage door can last at most {days} days")
    if sensitive:
        if profile == "kid":
            raise GrantRefused("A Kid profile never gets locks, the alarm, garage doors, gates "
                               "or doors, not even for a while", code="hard_rule")
        if grant.to == "visitors" or grant.to.startswith("tv:"):
            raise GrantRefused("Locks, the alarm, garage doors, gates and doors can be given only "
                               "to a person or a wall screen, not to a TV or the visitors",
                               code="hard_rule")
        wanted = confirm_token(grant, secret)
        if not confirm or not hmac.compare_digest(str(confirm), wanted):
            raise GrantRefused("Confirm access to a lock, the alarm or a garage door",
                               code="confirm", confirm=wanted, sensitive=sensitive)
    return grant.model_copy(update={"sensitive": bool(sensitive)})


def confirm_token(grant: Grant, secret: bytes) -> str:
    """A token for exactly this grant (who, what, until): a confirmation of one
    grant does not confirm another."""
    said = "|".join([grant.to, grant.capability, ",".join(sorted(grant.entities)),
                     ",".join(grant.rooms), grant.until.astimezone(UTC).isoformat()])
    return hmac.new(secret, said.encode(), hashlib.sha256).hexdigest()[:32]


def tidy(grants: Iterable[Grant], now: datetime) -> list[Grant]:
    """The live grants, then the last KEEP_ENDED ended ones, newest first."""
    grants = list(grants)
    live = [g for g in grants if g.live(now)]
    ended = sorted((g for g in grants if not g.live(now)),
                   key=lambda g: g.revoked_at or g.until, reverse=True)[:KEEP_ENDED]
    return sorted(live, key=lambda g: g.until) + ended


@dataclass(frozen=True)
class GrantRule:
    """A grant made concrete for the check (policy.py)."""

    #: Domains it allows (a kind), in `rooms`.
    domains: frozenset[str] = frozenset()
    #: None: the rooms the policy already has.
    rooms: frozenset[str] | None = None
    #: Particular things by name.
    entities: frozenset[str] = frozenset()
    #: `entities` may include locks, the alarm, garage doors and doors.
    sensitive: bool = False
