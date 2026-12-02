"""Webhook signatures (docs/AUTOMATION-API.md, "Webhooks").

A webhook's URL is a credential on its own (a long random id, stored as a
digest). A key can also hold an HMAC secret; then every call must carry

    X-Homeframe-Timestamp: <unix seconds>
    X-Homeframe-Signature: sha256=<hex of HMAC-SHA256(secret, "<timestamp>." + body)>

and is refused when the signature is wrong, the timestamp is more than five
minutes from the server's clock, or the same signature was already used
(a replay of a captured call). The secret lives in the encrypted secret store
and is shown once, when it is made.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import OrderedDict

SIGNATURE_HEADER = "x-homeframe-signature"
TIMESTAMP_HEADER = "x-homeframe-timestamp"
#: How far a signed call's timestamp may be from the server's clock.
SKEW_SECONDS = 300
#: Signatures remembered against a replay; past this the oldest go.
_SEEN_CAP = 2048
SECRET_PREFIX = "hfs_"  # noqa: S105 - a format marker, not a credential


def secret_key(token_id: str) -> str:
    """Where a key's webhook secret is kept in the secret store."""
    return f"automation.webhook.{token_id}"


def new_secret() -> str:
    return SECRET_PREFIX + secrets.token_urlsafe(32)


def sign(secret: str, timestamp: str, body: bytes) -> str:
    digest = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    return "sha256=" + digest.hexdigest()


class Verifier:
    def __init__(self) -> None:
        self._seen: OrderedDict[str, float] = OrderedDict()

    def check(
        self, secret: str, timestamp: str | None, signature: str | None, body: bytes,
        *, now: float | None = None,
    ) -> str | None:
        """None when the call is signed and fresh; otherwise what is wrong."""
        now = time.time() if now is None else now
        if not timestamp or not signature:
            return (
                "This webhook needs a signed call "
                "(X-Homeframe-Timestamp and X-Homeframe-Signature)."
            )
        try:
            at = float(timestamp)
        except ValueError:
            return "X-Homeframe-Timestamp is not a number of seconds."
        if abs(now - at) > SKEW_SECONDS:
            return "X-Homeframe-Timestamp is more than five minutes off the server's clock."
        if not hmac.compare_digest(sign(secret, timestamp, body), signature.strip()):
            return "The signature does not match."
        self._forget(now)
        if signature in self._seen:
            return "This call was already received."
        self._seen[signature] = at + SKEW_SECONDS
        while len(self._seen) > _SEEN_CAP:
            self._seen.popitem(last=False)
        return None

    def _forget(self, now: float) -> None:
        for sig, until in list(self._seen.items()):
            if until < now - SKEW_SECONDS:
                del self._seen[sig]


verifier = Verifier()
