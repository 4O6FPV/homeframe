"""Machine API token persistence and authentication (models/api_token.py).

The verification shape follows `storage/invites.py`: a presented token is
checked against every stored one with a constant-time digest compare, so
timing says nothing about which ids exist. There are a handful of tokens at
most (one per Home Assistant), so the scan is cheap.

The server's own identity for the integration lives here too: a random id
made once and kept, so Home Assistant can tell this Homeframe from another one
(its config entry's unique id) even after an address change.
"""

from __future__ import annotations

import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from homeframe.auth.tokens import MAX_TOKEN_LENGTH, hash_token, verify_token
from homeframe.core.logging import get_logger
from homeframe.core.ratelimit import RateLimiter
from homeframe.models.api_token import (
    API_TOKEN_COLLECTION,
    API_TOKEN_SCHEMA_VERSION,
    AUTOMATION_SCOPE,
    INTEGRATION_SCOPE,
    TOKEN_PREFIX,
    ApiToken,
)
from homeframe.storage.json_store import JsonStore, RecordNotFound, StorageError

log = get_logger(__name__)

TOKEN_BYTES = 32
# The server's integration identity, in the config collection.
IDENTITY_RECORD = "integration-identity"
# last_used_at is rewritten at most this often per token.
TOUCH_EVERY = timedelta(minutes=1)


class ApiTokenStore:
    def __init__(self, store: JsonStore, config_collection_name: str = "config") -> None:
        self._col = store.collection(API_TOKEN_COLLECTION, current_version=API_TOKEN_SCHEMA_VERSION)
        self._config = store.collection(config_collection_name)
        # Failed presentations per client address: past this a client is
        # refused without another audit line, so a junk-token storm cannot
        # roll the audit trail over.
        self.failures = RateLimiter(max_events=20, window_seconds=60.0)

    # --- the tokens -----------------------------------------------------------

    def list(self) -> list[ApiToken]:
        tokens = [ApiToken.model_validate(record) for record in self._col.list_all()]
        return sorted(tokens, key=lambda token: token.created_at)

    def get(self, token_id: str) -> ApiToken | None:
        try:
            return ApiToken.model_validate(self._col.get(token_id))
        except (RecordNotFound, StorageError):
            return None

    def list_of(self, scope: str) -> list[ApiToken]:
        """The tokens of one kind: the integration's, or the automation keys."""
        return [token for token in self.list() if token.scope == scope]

    def create(
        self,
        name: str,
        *,
        created_by: str | None = None,
        scope: str = INTEGRATION_SCOPE,
        scopes: list[str] | None = None,
    ) -> tuple[ApiToken, str]:
        """Make a token. Returns the record and the plaintext — the only moment
        the plaintext exists outside the person's clipboard."""
        plaintext = TOKEN_PREFIX + secrets.token_urlsafe(TOKEN_BYTES)
        token = ApiToken(
            id=uuid.uuid4().hex[:12],
            name=name.strip(),
            scope=scope,
            token_hash=hash_token(plaintext),
            created_at=datetime.now(UTC).isoformat(),
            created_by=created_by,
            scopes=list(scopes or []),
        )
        self._col.put(token.id, token.to_record())
        log.info("api_token_created", token_id=token.id, name=token.name)
        return token, plaintext

    def save(self, token: ApiToken) -> ApiToken:
        """Write a changed token back (its name, scopes or webhook)."""
        self._col.put(token.id, token.to_record())
        return token

    def set_webhook(self, token: ApiToken, *, signed: bool) -> tuple[ApiToken, str]:
        """Give `token` a new webhook id (any old one stops working). Returns
        the id: like the token, it is a credential and shown only once."""
        webhook_id = secrets.token_urlsafe(TOKEN_BYTES)
        token = token.model_copy(
            update={"webhook_hash": hash_token(webhook_id), "webhook_signed": signed}
        )
        self.save(token)
        log.info("api_token_webhook_set", token_id=token.id, signed=signed)
        return token, webhook_id

    def clear_webhook(self, token: ApiToken) -> ApiToken:
        token = token.model_copy(update={"webhook_hash": None, "webhook_signed": False})
        self.save(token)
        log.info("api_token_webhook_cleared", token_id=token.id)
        return token

    def by_webhook(self, presented: str | None) -> ApiToken | None:
        """The automation key whose webhook id `presented` is, or None. Same
        discipline as `authenticate`: every webhook is compared."""
        if not presented or len(presented) > MAX_TOKEN_LENGTH:
            return None
        digest = hash_token(presented)
        matched = None
        for token in self.list():
            stored = token.webhook_hash or ""
            if hmac.compare_digest(stored, digest) and matched is None:
                matched = token
        if matched is None or matched.scope != AUTOMATION_SCOPE:
            return None
        self._touch(matched)
        return matched

    def revoke(self, token_id: str) -> ApiToken | None:
        token = self.get(token_id)
        if token is None:
            return None
        self._col.delete(token_id)
        log.info("api_token_revoked", token_id=token_id, name=token.name)
        return token

    def authenticate(
        self, presented: str | None, *, scope: str = INTEGRATION_SCOPE
    ) -> ApiToken | None:
        """The live token `presented` is, for `scope`, or None."""
        if not presented or len(presented) > MAX_TOKEN_LENGTH:
            return None
        if not presented.startswith(TOKEN_PREFIX):
            return None
        matched = None
        for token in self.list():
            # Every token is compared, matched or not: constant work per call.
            if verify_token(token.token_hash, presented) and matched is None:
                matched = token
        if matched is None or matched.scope != scope:
            return None
        self._touch(matched)
        return matched

    def _touch(self, token: ApiToken) -> None:
        now = datetime.now(UTC)
        if token.last_used_at:
            try:
                if now - datetime.fromisoformat(token.last_used_at) < TOUCH_EVERY:
                    return
            except ValueError:
                pass
        try:
            self._col.put(token.id, {**token.to_record(), "last_used_at": now.isoformat()})
        except (OSError, StorageError) as exc:
            # A missed "last used" is not worth failing the call it describes.
            log.warning("api_token_touch_failed", token_id=token.id, error=str(exc))

    # --- the server's identity ----------------------------------------------

    def server_id(self) -> str:
        """A random id made once: Home Assistant's unique id for this server."""
        try:
            record = self._config.get(IDENTITY_RECORD)
            if isinstance(record.get("server_id"), str) and record["server_id"]:
                return record["server_id"]
        except (RecordNotFound, StorageError):
            pass
        server_id = uuid.uuid4().hex
        self._config.put(IDENTITY_RECORD, {"server_id": server_id})
        return server_id
