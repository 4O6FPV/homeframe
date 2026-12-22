"""Connected assistants: the grants on disk, and the short-lived things in
memory that lead to one (models/oauth_grant.py, automation/oauth.py).

On disk: one record per approved assistant, tokens as digests only, compared
the way API keys are (storage/api_tokens.py): every grant is checked, in
constant time, so timing says nothing about which exist.

In memory only (a restart forgets them, and whoever was mid-sign-in starts
over): the authorization requests waiting for an admin's answer, and the
authorization codes, which live a minute and work once. A code presented a
second time ends the grant it made: one of the two presenters stole it.
"""

from __future__ import annotations

import hmac
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from homeframe.auth.tokens import MAX_TOKEN_LENGTH, hash_token
from homeframe.automation import scopes as scope_catalog
from homeframe.core.logging import get_logger
from homeframe.models.oauth_grant import (
    ACCESS_PREFIX,
    OAUTH_GRANT_COLLECTION,
    OAUTH_GRANT_SCHEMA_VERSION,
    REFRESH_PREFIX,
    OAuthGrant,
)
from homeframe.storage.json_store import JsonStore, RecordNotFound, StorageError

log = get_logger(__name__)

TOKEN_BYTES = 32
#: An access token's life. Short: a leaked one is soon worth nothing, and the
#: client renews it by itself with its refresh token.
ACCESS_SECONDS = 3600
#: A refresh token unused this long is dead, and the grant with it.
REFRESH_SECONDS = 90 * 24 * 3600
#: An authorization code's life, and it works once.
CODE_SECONDS = 60
#: A request waiting on the consent page.
PENDING_SECONDS = 600
#: Assistants connected at once: one per assistant and device, not one per call.
MAX_GRANTS = 50
MAX_SPENT = 16
MAX_PENDING = 256
#: Requests one address may have parked before sign-in: its oldest goes first.
MAX_PARKED_PER_ADDRESS = 8
MAX_CODES = 256
TOUCH_EVERY = timedelta(minutes=1)


def _now() -> float:
    """The clock every expiry here reads (a test moves it)."""
    return time.time()


def same_text(a: str, b: str) -> bool:
    """Constant-time equality for any two strings (`hmac.compare_digest` takes
    only ASCII ones, and these come from a request)."""
    return hmac.compare_digest(
        a.encode("utf-8", "surrogatepass"), b.encode("utf-8", "surrogatepass")
    )


@dataclass(frozen=True)
class Tokens:
    access: str
    refresh: str
    expires_in: int
    scopes: tuple[str, ...]


@dataclass(frozen=True)
class Approved:
    """What a code stands for: everything the consent page settled."""

    client_id: str
    client_kind: str
    client_name: str
    name: str
    redirect_uri: str
    user_id: str
    scopes: tuple[str, ...]
    resource: str
    code_challenge: str
    #: The approving session's provider identity and session digest, when the
    #: provider made that session (OAuthGrant.oidc, .oidc_session).
    oidc: str | None = None
    oidc_session: str | None = None
    #: Incremental consent: the grant this approval adds `scopes` to (all it
    #: should hold afterwards), instead of making a new one.
    extend: str | None = None


@dataclass
class _Timed:
    value: Any
    expires: float
    extra: dict[str, Any] = field(default_factory=dict)


class _Shelf:
    """A small, bounded, expiring map keyed by a secret's digest."""

    def __init__(self, seconds: int, limit: int) -> None:
        self._seconds = seconds
        self._limit = limit
        self._items: dict[str, _Timed] = {}
        self._lock = threading.Lock()

    def _sweep(self, now: float) -> None:
        for key in [k for k, item in self._items.items() if item.expires <= now]:
            del self._items[key]
        while len(self._items) >= self._limit:
            # Oldest first: a flood of sign-ins nobody finishes pushes out
            # itself, never grows.
            del self._items[next(iter(self._items))]

    def put(self, secret: str, value: Any, *, owner: str | None = None, per_owner: int = 0) -> None:
        """Keep `value` under `secret`. With `per_owner`, one owner holds at
        most that many: its own oldest makes room, nobody else's."""
        now = _now()
        with self._lock:
            self._sweep(now)
            if owner is not None and per_owner:
                mine = [k for k, item in self._items.items() if item.extra.get("owner") == owner]
                for key in mine[: max(0, len(mine) - per_owner + 1)]:
                    del self._items[key]
            self._items[hash_token(secret)] = _Timed(
                value, now + self._seconds, {"owner": owner}
            )

    def get(self, secret: str) -> _Timed | None:
        return self._find(secret, take=False)

    def take(self, secret: str) -> _Timed | None:
        return self._find(secret, take=True)

    def _find(self, secret: str, *, take: bool) -> _Timed | None:
        if not secret or len(secret) > MAX_TOKEN_LENGTH:
            return None
        digest = hash_token(secret)
        now = _now()
        with self._lock:
            found = None
            for key, item in self._items.items():
                if hmac.compare_digest(key, digest) and found is None:
                    found = item
            if found is None or found.expires <= now:
                return None
            if take:
                del self._items[digest]
            return found


class OAuthGrantStore:
    def __init__(self, store: JsonStore) -> None:
        self._col = store.collection(
            OAUTH_GRANT_COLLECTION, current_version=OAUTH_GRANT_SCHEMA_VERSION
        )
        self._lock = threading.Lock()
        # Two shelves, so that nothing somebody not signed in can do pushes out
        # what an admin is looking at: requests parked before sign-in (anybody
        # can make one), and the consent pages' one-time tickets (only a
        # signed-in admin's page makes one).
        self.parked = _Shelf(PENDING_SECONDS, MAX_PENDING)
        self.tickets = _Shelf(PENDING_SECONDS, MAX_PENDING)
        self._codes = _Shelf(CODE_SECONDS, MAX_CODES)
        # Codes already exchanged, for as long as they could still be replayed:
        # digest -> the grant the first exchange made.
        self._used_codes = _Shelf(CODE_SECONDS, MAX_CODES)

    # --- the grants -----------------------------------------------------------------

    def list(self) -> list[OAuthGrant]:
        """The live grants, oldest first. One whose refresh token has lapsed is
        gone: dropped here, so the admin's list never shows a dead one."""
        now = _now()
        grants = []
        for record in self._col.list_all():
            try:
                grant = OAuthGrant.model_validate(record)
            except ValueError:
                continue
            if grant.refresh_expires_at <= now:
                self._delete(grant.id)
                continue
            grants.append(grant)
        return sorted(grants, key=lambda grant: grant.created_at)

    def get(self, grant_id: str) -> OAuthGrant | None:
        try:
            return OAuthGrant.model_validate(self._col.get(grant_id))
        except (RecordNotFound, StorageError, ValueError):
            return None

    def find(self, client_id: str, user_id: str, resource: str) -> OAuthGrant | None:
        """The live grant this client already holds from this admin for this
        address, newest first (incremental consent adds to it)."""
        for grant in reversed(self.list()):
            if (
                same_text(grant.client_id, client_id)
                and same_text(grant.user_id, user_id)
                and same_text(grant.resource, resource)
            ):
                return grant
        return None

    def change(
        self,
        grant_id: str,
        *,
        name: str | None = None,
        scopes: list[str] | None = None,
        temporary: dict[str, float] | None = None,
    ) -> OAuthGrant | None:
        """An admin changed what a connected assistant may do, in place: no
        new sign-in. Its current access token follows at once. A scope taken
        away is gone from it now; one added is in it now, unless the client
        itself had asked a refresh for fewer (then it is left as the client
        chose). `temporary` replaces the timed scopes whole."""
        with self._lock:
            grant = self.get(grant_id)
            if grant is None:
                return None
            update: dict[str, Any] = {}
            if name is not None:
                update["name"] = name
            if scopes is not None:
                old = set(grant.scopes)
                held = set(grant.access_scopes)
                update["scopes"] = list(scopes)
                update["access_scopes"] = [
                    scope for scope in scopes if scope in held or scope not in old
                ]
            if temporary is not None:
                now = _now()
                update["temporary"] = {s: u for s, u in temporary.items() if u > now}
            grant = grant.model_copy(update=update)
            self._col.put(grant.id, grant.to_record())
            log.info("oauth_grant_changed", grant_id=grant.id, name=grant.name)
            return grant

    def revoke(self, grant_id: str) -> OAuthGrant | None:
        grant = self.get(grant_id)
        if grant is None:
            return None
        self._delete(grant_id)
        log.info("oauth_grant_revoked", grant_id=grant_id, name=grant.name)
        return grant

    def revoke_for_user(self, user_id: str) -> list[OAuthGrant]:
        """End every grant `user_id` approved (the account is gone, or is no
        longer an admin). Becoming an admin again brings none back."""
        gone = [grant for grant in self.list() if grant.user_id == user_id]
        for grant in gone:
            self._delete(grant.id)
            log.info("oauth_grant_revoked", grant_id=grant.id, name=grant.name,
                     reason="approver")
        return gone

    def _delete(self, grant_id: str) -> None:
        try:
            self._col.delete(grant_id)
        except (RecordNotFound, StorageError):
            pass

    def full(self) -> bool:
        return len(self.list()) >= MAX_GRANTS

    # --- codes ----------------------------------------------------------------------

    def new_code(self, approved: Approved) -> str:
        code = secrets.token_urlsafe(TOKEN_BYTES)
        self._codes.put(code, approved)
        return code

    def peek_code(self, code: str) -> Approved | None:
        """What `code` stands for, without spending it: the token endpoint
        checks the client, the address and the PKCE proof first, so a wrong
        guess at those never burns the real client's code."""
        found = self._codes.get(code)
        return found.value if found is not None else None

    def redeem(self, code: str) -> tuple[OAuthGrant, Tokens] | None:
        """Spend `code`: make the grant and its first tokens. None when the
        code is unknown, expired, already spent, or there is no room. A code
        seen twice revokes the grant its first use made."""
        with self._lock:
            found = self._codes.take(code)
            if found is None:
                replay = self._used_codes.get(code)
                if replay is not None:
                    self._delete(replay.value)
                    log.warning("oauth_code_replayed", grant_id=replay.value)
                return None
            approved: Approved = found.value
            if approved.extend is not None:
                # More access for a grant that exists, approved by the admin who
                # made it, for the same client: tokens with the larger set, the
                # old refresh token spent. If it is gone, the code is worth
                # nothing: the earlier approval must not come back with it.
                current = self.get(approved.extend)
                if (
                    current is None
                    or not same_text(current.client_id, approved.client_id)
                    or not same_text(current.user_id, approved.user_id)
                    or not same_text(current.resource, approved.resource)
                ):
                    return None
                both = {*current.scopes, *approved.scopes}
                widened = [sc.id for sc in scope_catalog.SCOPES if sc.id in both]
                current = current.model_copy(update={"scopes": widened})
                grant, tokens = self._issue(current, tuple(widened))
                self._used_codes.put(code, grant.id)
                log.info("oauth_grant_widened", grant_id=grant.id, name=grant.name)
                return grant, tokens
            if self.full():
                return None
            now = datetime.now(UTC)
            grant = OAuthGrant(
                id=uuid.uuid4().hex[:12],
                name=approved.name,
                client_id=approved.client_id,
                client_kind=approved.client_kind,
                client_name=approved.client_name,
                redirect_uri=approved.redirect_uri,
                user_id=approved.user_id,
                scopes=list(approved.scopes),
                resource=approved.resource,
                oidc=approved.oidc,
                oidc_session=approved.oidc_session,
                created_at=now.isoformat(),
            )
            grant, tokens = self._issue(grant, approved.scopes)
            self._used_codes.put(code, grant.id)
            log.info("oauth_grant_created", grant_id=grant.id, name=grant.name)
            return grant, tokens

    # --- tokens ---------------------------------------------------------------------

    def _issue(self, grant: OAuthGrant, scopes: tuple[str, ...]) -> tuple[OAuthGrant, Tokens]:
        access = ACCESS_PREFIX + secrets.token_urlsafe(TOKEN_BYTES)
        refresh = REFRESH_PREFIX + secrets.token_urlsafe(TOKEN_BYTES)
        now = _now()
        spent = list(grant.spent_refresh_hashes)
        if grant.refresh_hash:
            spent = (spent + [grant.refresh_hash])[-MAX_SPENT:]
        grant = grant.model_copy(update={
            "access_hash": hash_token(access),
            "access_expires_at": now + ACCESS_SECONDS,
            "access_scopes": list(scopes),
            "refresh_hash": hash_token(refresh),
            "refresh_expires_at": now + REFRESH_SECONDS,
            "spent_refresh_hashes": spent,
        })
        self._col.put(grant.id, grant.to_record())
        return grant, Tokens(access, refresh, ACCESS_SECONDS, tuple(scopes))

    def authenticate(self, presented: str | None, resource: str) -> OAuthGrant | None:
        """The live grant whose access token `presented` is, when it was issued
        for `resource`; else None."""
        if not presented or len(presented) > MAX_TOKEN_LENGTH:
            return None
        if not presented.startswith(ACCESS_PREFIX):
            return None
        digest = hash_token(presented)
        matched = None
        for grant in self.list():
            # Every grant is compared, matched or not: constant work per call.
            if hmac.compare_digest(grant.access_hash or "", digest) and matched is None:
                matched = grant
        if matched is None or matched.access_expires_at <= _now():
            return None
        if not same_text(matched.resource, resource):
            return None
        self._touch(matched)
        return matched

    def refresh(
        self,
        presented: str | None,
        client_id: str,
        resource: str,
        scopes: list[str] | None = None,
    ) -> tuple[str, OAuthGrant | None, Tokens | None]:
        """Trade a refresh token for new tokens (the old one is spent).

        Answers ("ok", grant, tokens); ("invalid", None, None) for a token
        nobody holds; ("scope", grant, None) when more is asked than was
        granted, or an empty list; ("reused", grant, None) when the token was already spent: the
        grant is revoked, because either the client or a thief is replaying it.
        """
        if not presented or len(presented) > MAX_TOKEN_LENGTH:
            return "invalid", None, None
        if not presented.startswith(REFRESH_PREFIX):
            return "invalid", None, None
        digest = hash_token(presented)
        with self._lock:
            current = None
            reused = None
            for grant in self.list():
                if hmac.compare_digest(grant.refresh_hash or "", digest) and current is None:
                    current = grant
                for spent in grant.spent_refresh_hashes:
                    if hmac.compare_digest(spent, digest) and reused is None:
                        reused = grant
            if current is None and reused is not None:
                self._delete(reused.id)
                log.warning("oauth_refresh_reused", grant_id=reused.id, name=reused.name)
                return "reused", reused, None
            if current is None:
                return "invalid", None, None
            # A refresh token is bound to the client it was issued to, and to
            # the address its tokens are for.
            if not same_text(current.client_id, client_id) or not same_text(
                current.resource, resource
            ):
                return "invalid", None, None
            wanted = tuple(current.scopes)
            if scopes is not None:
                # Asking for no scope at all is refused like asking for more.
                if not scopes or not set(scopes) <= set(current.scopes):
                    return "scope", current, None
                wanted = tuple(scope for scope in current.scopes if scope in set(scopes))
            grant, tokens = self._issue(current, wanted)
            return "ok", grant, tokens

    def _touch(self, grant: OAuthGrant) -> None:
        now = datetime.now(UTC)
        if grant.last_used_at:
            try:
                if now - datetime.fromisoformat(grant.last_used_at) < TOUCH_EVERY:
                    return
            except ValueError:
                pass
        try:
            with self._lock:
                fresh = self.get(grant.id)
                if fresh is not None:
                    self._col.put(
                        grant.id, {**fresh.to_record(), "last_used_at": now.isoformat()}
                    )
        except (OSError, StorageError) as exc:
            log.warning("oauth_grant_touch_failed", grant_id=grant.id, error=str(exc))
