"""User records — FR-SEC-1.

The setup wizard creates the single admin; viewer accounts (#75) are created
by that admin through `/api/users` so each phone can sign in as its person.
The record carried `role` and `pin_hash` from the start because FR-SEC-5
(server-verified PIN for unlock/garage/alarm) and the viewer role were always
going to hang off this shape.

`token_version` is the session-revocation lever: sessions embed the version they
were issued against, so bumping it invalidates every outstanding cookie without
needing server-side session state (see auth.sessions).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, replace
from typing import Any, Literal

from homeframe.auth.passwords import (
    PasswordError,
    hash_password,
    hash_secret,
    needs_rehash,
    verify_password,
)
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

Role = Literal["admin", "viewer"]

USERS_COLLECTION = "users"
USERS_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class User:
    id: str
    name: str
    password_hash: str
    role: Role = "admin"
    pin_hash: str | None = None
    token_version: int = 1
    # Set when a password was issued by somebody other than its owner — the
    # first-run wizard, or the recovery command. The admin lets them in and
    # then asks for a new one before anything else, because a password that
    # was typed by the installer or printed to a terminal is a password
    # somebody else has seen.
    must_change_password: bool = False
    # WHO this account is, as Home Assistant knows them (#75): the `person.*`
    # entity presence rules test against when this user is the one asking.
    # None for the admin-as-operator and for accounts nobody has linked.
    person_entity_id: str | None = None
    # The entry board this user's phone gets from `/panel`, resolved through
    # that board's presence rules. None means `/panel` refuses them exactly as
    # it refused every session before this field existed.
    dashboard_id: str | None = None
    # The board this user's phone gets instead while their own person entity
    # says they are away (rules/presence.py, `choose_for_user`). None: the
    # home board everywhere — exactly the behavior before this field existed.
    # Only meaningful with a `dashboard_id`: a person with no home board is
    # refused, wherever they are.
    away_dashboard_id: str | None = None
    # Their own language ("en-US", "en-GB"), for their admin and their phone.
    # None: the house's (Appearance.locale).
    locale: str | None = None
    # Sign in with your own identity provider (#140, auth/oidc.py). The
    # provider's stable name for this person ("<issuer> <sub>"), or None for an
    # account nobody has linked. Never an email address: those change hands.
    oidc_subject: str | None = None
    # What the provider's groups said at the last sign-in through it: "admin",
    # "adult", "kid", or "none" once it listed them in no group at all. None
    # for an account the provider has never spoken for. "kid" holds the
    # account to the Kid profile (permissions/service.py).
    oidc_profile: str | None = None

    @property
    def has_password(self) -> bool:
        """Whether the password form can ever let this account in. An account
        the provider created has none until its owner is given an invite."""
        return bool(self.password_hash)

    @classmethod
    def from_record(cls, record: dict[str, Any]) -> User:
        return cls(
            id=record["id"],
            name=record.get("name", record["id"]),
            password_hash=record["password_hash"],
            role=record.get("role", "admin"),
            pin_hash=record.get("pin_hash"),
            token_version=record.get("token_version", 1),
            # Absent on every record written before this existed, and False is
            # the right reading of that: those passwords were chosen by their
            # owner at setup, not issued to them.
            must_change_password=record.get("must_change_password", False),
            person_entity_id=record.get("person_entity_id"),
            dashboard_id=record.get("dashboard_id"),
            away_dashboard_id=record.get("away_dashboard_id"),
            locale=record.get("locale"),
            oidc_subject=record.get("oidc_subject"),
            oidc_profile=record.get("oidc_profile"),
        )

    def to_record(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "password_hash": self.password_hash,
            "role": self.role,
            "pin_hash": self.pin_hash,
            "token_version": self.token_version,
            "must_change_password": self.must_change_password,
            "person_entity_id": self.person_entity_id,
            "dashboard_id": self.dashboard_id,
            "away_dashboard_id": self.away_dashboard_id,
            "locale": self.locale,
            "oidc_subject": self.oidc_subject,
            "oidc_profile": self.oidc_profile,
            "schema_version": USERS_SCHEMA_VERSION,
        }

    def public(self) -> dict[str, Any]:
        """The only shape that may cross the API boundary (FR-SEC-3)."""
        return {
            "id": self.id,
            "name": self.name,
            "role": self.role,
            # The admin reads this to decide whether to insist on a new
            # password before showing anything else.
            "must_change_password": self.must_change_password,
            "person_entity_id": self.person_entity_id,
            "dashboard_id": self.dashboard_id,
            "away_dashboard_id": self.away_dashboard_id,
            "locale": self.locale,
            # How this account signs in, for the admin's lists. The subject
            # itself stays on the server: it is nobody else's business.
            "has_password": self.has_password,
            "oidc_linked": self.oidc_subject is not None,
            "oidc_profile": self.oidc_profile,
        }


class UserExists(ValueError):
    """An account by that id is already there. A `ValueError`, as it always
    was, with a name of its own for the caller that asks again (auth/oidc.py)."""


class PinTaken(PasswordError):
    """Another account already has this PIN (#239). Says nothing about whose:
    the caller counts these, since each one tells that *some* account has it."""


class UserStore:
    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection
        #: "Is the name free?" and "write it" are one step: without it two
        #: requests could both find a name free and the second account would
        #: silently replace the first.
        self._creating = threading.Lock()
        #: "Is this PIN anybody else's?" and "write it" are one step too.
        self._pins = threading.Lock()
        #: Told of every saved or deleted account: `(user_id, user or None)`.
        #: What hangs off an account's role (an assistant it approved,
        #: automation/oauth.py) ends here, whichever route changed the account.
        self.listeners: list[Any] = []

    def _changed(self, user_id: str, user: User | None) -> None:
        for listener in self.listeners:
            listener(user_id, user)

    def list_ids(self) -> list[str]:
        """Every account id. For the recovery command, which has to be able to
        tell somebody what exists before they can reset the right one."""
        return sorted(self._col.list_ids())

    def any_exist(self) -> bool:
        """Drives first-run detection for the setup wizard (NFR-8)."""
        return bool(self._col.list_ids())

    def get(self, user_id: str) -> User | None:
        try:
            return User.from_record(self._col.get(user_id))
        except (StorageError, KeyError):
            # Not found, or not even a valid id (somebody typed an email
            # address at the sign-in box): either way, nobody by that name.
            return None

    def create(
        self,
        user_id: str,
        name: str,
        password: str,
        role: Role = "admin",
        *,
        person_entity_id: str | None = None,
        dashboard_id: str | None = None,
        away_dashboard_id: str | None = None,
        must_change_password: bool = False,
    ) -> User:
        user = User(
            id=user_id,
            name=name,
            password_hash=hash_password(password),
            role=role,
            person_entity_id=person_entity_id,
            dashboard_id=dashboard_id,
            away_dashboard_id=away_dashboard_id,
            # A viewer's first password is typed by the admin, not chosen by
            # its owner — the same "issued, not chosen" rule the wizard has.
            must_change_password=must_change_password,
        )
        self._put_new(user)
        return user

    def _put_new(self, user: User) -> None:
        with self._creating:
            if self._col.exists(user.id):
                raise UserExists(f"User {user.id!r} already exists")
            self._col.put(user.id, user.to_record())

    def create_external(
        self,
        user_id: str,
        name: str,
        *,
        oidc_subject: str,
        role: Role = "viewer",
        oidc_profile: str | None = None,
        dashboard_id: str | None = None,
    ) -> User:
        """An account made by a first sign-in through the identity provider
        (auth/oidc.py). It has no password: the empty hash verifies against
        nothing, so the password form refuses it like a wrong password until
        its owner is given an invite and chooses one."""
        user = User(
            id=user_id,
            name=name,
            password_hash="",
            role=role,
            dashboard_id=dashboard_id,
            oidc_subject=oidc_subject,
            oidc_profile=oidc_profile,
        )
        self._put_new(user)
        return user

    def delete(self, user_id: str) -> None:
        try:
            self._col.delete(user_id)
        except RecordNotFound:
            pass
        self._changed(user_id, None)

    def save(self, user: User) -> None:
        self._col.put(user.id, user.to_record())
        self._changed(user.id, user)

    def authenticate(self, user_id: str, password: str) -> User | None:
        """Return the user on a correct password, else None.

        Runs a dummy verify when the user does not exist so that a wrong
        username and a wrong password cost the same wall-clock time — otherwise
        the endpoint is a user-enumeration oracle.
        """
        user = self.get(user_id)
        if user is None:
            verify_password(_DUMMY_HASH, password)
            return None
        if not verify_password(user.password_hash, password):
            return None
        if needs_rehash(user.password_hash):
            # `replace`, not a field-by-field rebuild: a rebuild silently
            # drops any field it forgets, which is how a rehash used to erase
            # `must_change_password`.
            self.save(replace(user, password_hash=hash_password(password)))
        return user

    def set_password(self, user: User, password: str, *, must_change: bool = False) -> User:
        """Change a password and revoke every existing session for that user.

        Revoking is not incidental. A password change is usually somebody
        acting on a suspicion, and leaving the old cookies valid would make it
        a gesture — the session that worried them keeps working.

        `must_change` marks a password as *issued* rather than chosen, which
        the recovery command sets. The admin then insists on a new one before
        it will do anything else.
        """
        updated = replace(
            user,
            password_hash=hash_password(password),
            token_version=user.token_version + 1,
            must_change_password=must_change,
        )
        self.save(updated)
        return updated

    def rename(self, user: User, new_id: str, name: str | None = None) -> User:
        """Change the username, keeping everything else.

        A new id means a new record, so the old one is removed rather than
        left behind — two records for one person is how somebody ends up
        logging in as a ghost with an old password.
        """
        moved = replace(
            user,
            id=new_id,
            name=name or user.name,
            token_version=user.token_version + 1,
        )
        self.save(moved)
        if new_id != user.id:
            self.delete(user.id)
        return moved

    def set_pin(self, user: User, pin: str) -> User:
        """Set the PIN guarding sensitive actions (FR-SEC-5).

        Hashed with the same Argon2 hasher as passwords. A PIN is short and
        therefore weak against offline attack, which is precisely why it is
        never stored reversibly and why the *server* verifies it — a
        client-side check would be no check at all.
        """
        if not pin or not pin.isdigit() or not (4 <= len(pin) <= 12):
            raise PasswordError("PIN must be 4-12 digits")
        # A wall tells adults apart by their PIN (#239), so a PIN is one
        # account's. Checked and written under one lock, so two people
        # choosing the same PIN at the same moment cannot both have it.
        with self._pins:
            for other_id in self.list_ids():
                if other_id == user.id:
                    continue
                other = self.get(other_id)
                if other is not None and other.pin_hash and verify_password(
                    other.pin_hash, pin
                ):
                    # Never whose: the refusal says only "choose another".
                    raise PinTaken("Choose a different PIN")
            updated = replace(user, pin_hash=hash_secret(pin))
            self.save(updated)
        return updated

    def set_locale(self, user: User, locale: str | None) -> User:
        """Their own language, or None for the house's."""
        updated = replace(user, locale=locale)
        self.save(updated)
        return updated

    def clear_pin(self, user: User) -> User:
        updated = replace(user, pin_hash=None)
        self.save(updated)
        return updated

    def verify_pin(self, user: User, pin: str) -> bool:
        if not user.pin_hash:
            return False
        return verify_password(user.pin_hash, pin or "")

    def revoke_sessions(self, user: User) -> User:
        updated = replace(user, token_version=user.token_version + 1)
        self.save(updated)
        return updated


# A real Argon2 hash of a throwaway value, used only to equalize timing on the
# "no such user" path.
_DUMMY_HASH = hash_password("not-a-real-password-just-timing")
