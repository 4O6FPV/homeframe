"""Admin sessions — FR-SEC-1 ("session cookies").

Stateless signed cookies (itsdangerous, HMAC-SHA1 over a server-side key) rather
than a server-side session table. Two reasons: the backend restarts on every
publish/upgrade and we don't want that to log the admin out, and there is only
ever a handful of sessions so a table buys nothing.

Revocation, which stateless sessions normally make hard, comes from
`User.token_version`: the cookie carries the version it was minted against and
every request re-reads the user record, so bumping the version kills all
outstanding cookies (password change, explicit "sign out everywhere").

The signing key lives in the encrypted secret store, generated on first use. It
is deliberately *not* derived from the Fernet key — rotating one should not
force rotating the other.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Any

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from homeframe.core.logging import get_logger
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

SESSION_SIGNING_KEY = "session.signing_key"  # noqa: S105 - key name, not a credential
_SALT = "hadash.session.v1"
# Proxy sessions (auth/proxy_signin.py) are signed under their own salt, so a
# build that predates them — a rollback — cannot read one as an ordinary
# fourteen-day session: to it, the cookie simply fails its signature.
_PROXY_SALT = "hadash.session.proxy.v1"


@dataclass(frozen=True)
class Session:
    user_id: str
    token_version: int
    # The proxy identity this session was minted for (auth/proxy_signin.py),
    # or None for a password sign-in. A proxy session is good only while the
    # proxy keeps vouching for that same identity on every request.
    sso: str | None = None
    # When it was signed, so a proxy session can be refreshed before it lapses.
    issued_at: float = 0.0
    # Who this session is at the identity provider ("<issuer> <sub>") and the
    # provider's own session id, for a sign-in through OpenID Connect
    # (auth/oidc.py); None for every other kind. What signing out at the
    # provider, and the provider ending sessions here, go by.
    oidc: str | None = None
    oidc_sid: str | None = None


class SessionManager:
    def __init__(self, secret_store: SecretStore, max_age_seconds: int) -> None:
        self._max_age = max_age_seconds
        key = self._load_or_create_key(secret_store)
        self._serializer = URLSafeTimedSerializer(key, salt=_SALT)
        self._proxy_serializer = URLSafeTimedSerializer(key, salt=_PROXY_SALT)
        # What the identity provider has ended (auth/oidc_logout.py); set once
        # the store exists. Asked here so every reader of a session agrees.
        self.oidc_logouts: Any = None

    @staticmethod
    def _load_or_create_key(secret_store: SecretStore) -> str:
        key = secret_store.get(SESSION_SIGNING_KEY)
        if key is None:
            key = secrets.token_urlsafe(48)
            secret_store.set(SESSION_SIGNING_KEY, key)
            log.info("session_signing_key_created")
        return key

    def issue(
        self,
        user_id: str,
        token_version: int,
        *,
        sso: str | None = None,
        oidc: str | None = None,
        oidc_sid: str | None = None,
    ) -> str:
        if sso is None:
            payload: dict[str, Any] = {"uid": user_id, "tv": token_version}
            # Extra keys, same salt: a build from before them (a rollback)
            # reads the cookie as the ordinary session it also is.
            if oidc:
                payload["oi"] = oidc
                if oidc_sid:
                    payload["os"] = oidc_sid
            return self._serializer.dumps(payload)
        return self._proxy_serializer.dumps({"uid": user_id, "tv": token_version, "sso": sso})

    def verify(self, cookie_value: str) -> Session | None:
        """Return the session if the cookie is authentic and unexpired.

        Signature failures are indistinguishable from expiry to the caller on
        purpose — the client gets "log in again" either way.
        """
        if not cookie_value:
            return None
        payload: Any = None
        proxy = False
        for serializer, is_proxy in ((self._serializer, False), (self._proxy_serializer, True)):
            try:
                payload, signed_at = serializer.loads(
                    cookie_value, max_age=self._max_age, return_timestamp=True
                )
                proxy = is_proxy
                break
            except SignatureExpired:
                return None
            except BadSignature:
                continue
        else:
            log.warning("session_bad_signature")
            return None
        if not isinstance(payload, dict):
            return None
        user_id = payload.get("uid")
        token_version = payload.get("tv")
        if not isinstance(user_id, str) or not isinstance(token_version, int):
            return None
        # Only the proxy salt can carry a proxy identity, and it always does.
        sso = payload.get("sso") if proxy else None
        if proxy and not isinstance(sso, str):
            return None
        oidc = payload.get("oi") if not proxy else None
        if not isinstance(oidc, str) or not oidc:
            oidc = None
        oidc_sid = payload.get("os") if oidc else None
        if not isinstance(oidc_sid, str) or not oidc_sid:
            oidc_sid = None
        issued_at = signed_at.timestamp()
        if (
            oidc is not None
            and self.oidc_logouts is not None
            and self.oidc_logouts.ended(oidc, oidc_sid, issued_at)
        ):
            # The provider ended it (back-channel logout).
            log.info("session_ended_by_provider", user_id=user_id)
            return None
        # A proxy session's shorter life, and its binding to the proxy's word,
        # are enforced where the proxy's word is heard (auth/proxy_signin.py).
        return Session(
            user_id=user_id, token_version=token_version, sso=sso,
            issued_at=issued_at, oidc=oidc, oidc_sid=oidc_sid,
        )
