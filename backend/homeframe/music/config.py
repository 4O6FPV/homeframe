"""Music Assistant connection config.

Same split as the Home Assistant and Frigate connections, and for the same
reason: the base URL is ordinary config in the JSON store, the token lives only
in the encrypted secret store, and `to_public()` is the one shape allowed to
cross the API boundary.

That split is what keeps a long-lived token out of everything that is easy to
leak. It is never in the repository, never in an environment variable baked
into an image, never in a config file somebody might paste into an issue, and
never in the JSON that `GET /api/music/config` returns — the API answers
`has_token: true` and nothing else. The only way it leaves the process is on
the wire to Music Assistant itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

MUSIC_RECORD_ID = "music"
MUSIC_SCHEMA_VERSION = 1

MUSIC_TOKEN = "music.token"  # noqa: S105 - key name, not a credential


@dataclass(frozen=True)
class MusicConnection:
    base_url: str
    verified: bool = False

    def to_record(self) -> dict[str, Any]:
        return {
            "id": MUSIC_RECORD_ID,
            "base_url": self.base_url,
            "verified": self.verified,
            "schema_version": MUSIC_SCHEMA_VERSION,
        }


class MusicConfigStore:
    def __init__(self, collection: JsonCollection, secrets: SecretStore) -> None:
        self._col = collection
        self._secrets = secrets

    def get(self) -> MusicConnection | None:
        try:
            record = self._col.get(MUSIC_RECORD_ID)
        except RecordNotFound:
            return None
        base_url = record.get("base_url")
        if not base_url:
            return None
        return MusicConnection(base_url=base_url, verified=bool(record.get("verified")))

    def get_token(self) -> str | None:
        return self._secrets.get(MUSIC_TOKEN)

    def credentials(self) -> tuple[str, str]:
        """`(base_url, token)`, either possibly empty.

        Shaped for the client, which takes a callable returning this pair so it
        picks up a reconfiguration without a restart. Returning empties rather
        than None means the client reports "not configured" instead of raising
        an attribute error at three in the morning.
        """
        connection = self.get()
        return (connection.base_url if connection else "", self.get_token() or "")

    @property
    def is_configured(self) -> bool:
        connection = self.get()
        return connection is not None and bool(self.get_token())

    def save(
        self,
        base_url: str,
        *,
        token: str | None = None,
        verified: bool = False,
    ) -> MusicConnection:
        """Store the connection. `token=None` keeps whatever is already there.

        Keeping it is deliberate: the admin form shows "token stored" rather
        than the token, so saving a changed URL sends no token — and treating
        that as "clear it" would log the panel out every time somebody fixed a
        port number.
        """
        if token:
            self._secrets.set(MUSIC_TOKEN, token)

        connection = MusicConnection(base_url=base_url.rstrip("/"), verified=verified)
        self._col.put(MUSIC_RECORD_ID, connection.to_record())
        return connection

    def clear(self) -> None:
        self._secrets.delete(MUSIC_TOKEN)
        try:
            self._col.delete(MUSIC_RECORD_ID)
        except RecordNotFound:
            pass

    def to_public(self) -> dict[str, Any]:
        """What the admin is allowed to see. Never the token itself."""
        connection = self.get()
        return {
            "configured": connection is not None,
            "base_url": connection.base_url if connection else "",
            "verified": connection.verified if connection else False,
            "has_token": bool(self.get_token()),
        }
