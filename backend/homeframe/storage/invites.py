"""Enrollment-invite persistence and code authentication.

The verification shape follows `storage/panels.py`: a presented code is
checked against every stored invite, so timing does not reveal which user ids
have an invite outstanding. Codes are minted by `issue_token`, so they are
digest-hashed like device tokens (`auth/tokens.py`); invites minted before
that change still verify through the legacy path. No success cache — an
invite is redeemed once in its life, not polled once a second like a panel
token.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from homeframe.auth.tokens import verify_token
from homeframe.core.logging import get_logger
from homeframe.models.invite import (
    INVITE_COLLECTION,
    INVITE_SCHEMA_VERSION,
    INVITE_TTL_SECONDS,
    Invite,
    utcnow_iso,
)
from homeframe.models.panel import issue_token
from homeframe.storage.json_store import JsonStore, RecordNotFound, StorageError

log = get_logger(__name__)


class InviteStore:
    def __init__(self, store: JsonStore) -> None:
        self._col = store.collection(
            INVITE_COLLECTION, current_version=INVITE_SCHEMA_VERSION
        )

    def list(self) -> list[Invite]:
        return [Invite.model_validate(record) for record in self._col.list_all()]

    def get(self, user_id: str) -> Invite | None:
        try:
            return Invite.model_validate(self._col.get(user_id))
        except (RecordNotFound, StorageError):
            return None

    def save(self, invite: Invite) -> Invite:
        self._col.put(invite.user_id, invite.to_record())
        return invite

    def mint(
        self, user_id: str, *, ttl_seconds: int = INVITE_TTL_SECONDS
    ) -> tuple[Invite, str]:
        """Issue a fresh invite, replacing any prior one for this user.

        Returns the plaintext code alongside the record — the only moment it
        exists outside the QR (same contract as `PanelStore.create`).
        Replacement is the point, not a convenience: it is what makes a
        re-mint a clean reset, because the code on last week's screenshot
        stops working the moment this one is made.
        """
        issued = issue_token()
        now = datetime.now(UTC)
        invite = Invite(
            user_id=user_id,
            token_hash=issued.hash,
            created_at=now.isoformat(),
            expires_at=(now + timedelta(seconds=ttl_seconds)).isoformat(),
        )
        self.save(invite)
        log.info("invite_minted", user_id=user_id, expires_at=invite.expires_at)
        return invite, issued.token

    def authenticate(self, code: str) -> Invite | None:
        """Resolve a code to its *live* invite, or None.

        Unknown, already-used and expired all return the same None, so the
        caller cannot help but give the no-enumeration answer. The full scan
        is the same constant-work shape as `PanelStore.authenticate`; with
        digest hashes there is no KDF cost to disguise, so no dummy verify.
        """
        if not code or len(code) > 512:
            return None

        matched = None
        for invite in self.list():
            if verify_token(invite.token_hash, code) and matched is None:
                matched = invite
        if matched is None or not matched.is_live:
            return None
        return matched

    def mark_used(self, user_id: str) -> Invite | None:
        invite = self.get(user_id)
        if invite is None:
            return None
        used = invite.model_copy(update={"used_at": utcnow_iso()})
        self.save(used)
        log.info("invite_used", user_id=user_id)
        return used
