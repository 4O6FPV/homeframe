"""Device-token hashing — FR-SEC-2, and the lever security-4 found, closed.

A panel's device token used to be stored as an Argon2 hash, "reusing the
password hasher so there is one scheme to reason about". That reasoning was
right about passwords and wrong about tokens: a KDF exists to make guessing
a *low-entropy* secret expensive, and a token of 32 random urlsafe bytes
cannot be guessed. What the KDF bought here was a cost the *server* paid —
44 ms and 64 MiB per presented token per panel, on the event loop, for any
request from anyone who could reach the port. A junk-token storm was a
CPU/memory denial of service with no credential at all.

So a token is stored as a plain SHA-256 digest, prefixed so the two forms
are distinguishable on disk: `sha256$<hex>`. Legacy `$argon2` hashes keep
verifying (the three Pis and the tablet hold those tokens today, and
rotating them means re-provisioning each device by hand) and are rewritten
in the digest form on their next successful verify — the same
upgrade-on-success the user store does with `needs_rehash`.
"""

from __future__ import annotations

import hashlib
import hmac

from homeframe.auth.passwords import verify_password

TOKEN_HASH_PREFIX = "sha256$"  # noqa: S105 - a format marker, not a credential
# Long enough for any token this system mints, short enough that a flood of
# huge headers cannot buy hashing work.
MAX_TOKEN_LENGTH = 512


def hash_token(token: str) -> str:
    return TOKEN_HASH_PREFIX + hashlib.sha256(token.encode()).hexdigest()


def is_digest_hash(stored: str | None) -> bool:
    return isinstance(stored, str) and stored.startswith(TOKEN_HASH_PREFIX)


def verify_token(stored: str, token: str) -> bool:
    """Whether `token` is the one `stored` was made from, in either form.

    Digest form is a constant-time compare; anything else is handed to the
    Argon2 verifier for the legacy records. Never raises on a bad token.
    """
    if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_LENGTH:
        return False
    if is_digest_hash(stored):
        return hmac.compare_digest(hash_token(token), stored)
    return verify_password(stored, token)
