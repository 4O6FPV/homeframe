"""One-time enrollment invites — QR onboarding for the household's phones.

An invite is a URL the admin turns into a QR code. The phone scans it, the
page greets its owner by name, they choose their own password, and they land
signed in. It exists to retire the issued-password problem: a viewer's first
password used to be typed by the admin and printed to a terminal, which means
somebody other than its owner has seen it. Re-minting an invite for an
existing account is therefore also the clean password reset — the enroll flow
sets a *chosen* password and revokes every prior session.

Same token discipline as the panel device token (models/panel.py): 32 bytes of
urlsafe randomness, Argon2-hashed at rest, plaintext shown exactly once at
mint. A leaked `invites/` directory yields no working codes, and a code cannot
be re-displayed later — re-minting is cheap and replaces the old one anyway.

One record per user, keyed by user id: minting *replaces* any prior invite for
that user rather than accumulating them, so there is never more than one code
that can enroll a given account and the old QR on somebody's screenshot goes
dead the moment a new one is made.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from homeframe.models.panel import utcnow_iso  # noqa: F401  (re-exported for the store)

INVITE_COLLECTION = "invites"
INVITE_SCHEMA_VERSION = 1

# A day. Long enough that "scan this when you get home" works, short enough
# that a code on an old screenshot is not a standing credential.
INVITE_TTL_SECONDS = 24 * 60 * 60

ID_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$"


class Invite(BaseModel):
    # The account this code enrolls — and the record's id, which is what makes
    # mint-replaces-prior a plain overwrite instead of a sweep.
    user_id: str = Field(pattern=ID_PATTERN)
    # Only the hash is persisted; the code itself exists in the mint response
    # and the QR, nowhere on disk.
    token_hash: str
    created_at: str
    expires_at: str
    # Set at redeem, never cleared: a used invite stays on disk as its own
    # audit fact until the next mint replaces it.
    used_at: str | None = None
    schema_version: int = INVITE_SCHEMA_VERSION

    def to_record(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    @property
    def is_expired(self) -> bool:
        try:
            expires = datetime.fromisoformat(self.expires_at)
        except ValueError:
            # An unreadable expiry fails toward "dead", never toward "open".
            return True
        return datetime.now(UTC) >= expires

    @property
    def is_live(self) -> bool:
        """Redeemable right now: never used, not yet expired."""
        return self.used_at is None and not self.is_expired
