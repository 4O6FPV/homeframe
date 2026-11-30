"""Overseerr connection config — #111 (the media command center).

Same split as the Home Assistant, Frigate and Music Assistant connections, and
for the same reason: the base URL is ordinary config in the JSON store, the API
key lives only in the encrypted secret store, and `to_public()` is the one
shape allowed to cross the API boundary. The key is configured in the admin at
runtime; nothing is ever hardcoded, and `GET /api/media/config` answers
`has_api_key: true` and nothing more.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

OVERSEERR_RECORD_ID = "overseerr"
OVERSEERR_SCHEMA_VERSION = 1

OVERSEERR_API_KEY = "overseerr.api_key"  # noqa: S105 - key name, not a credential


@dataclass(frozen=True)
class OverseerrConnection:
    base_url: str
    verified: bool = False

    def to_record(self) -> dict[str, Any]:
        return {
            "id": OVERSEERR_RECORD_ID,
            "base_url": self.base_url,
            "verified": self.verified,
            "schema_version": OVERSEERR_SCHEMA_VERSION,
        }


class OverseerrConfigStore:
    def __init__(self, collection: JsonCollection, secrets: SecretStore) -> None:
        self._col = collection
        self._secrets = secrets

    def get(self) -> OverseerrConnection | None:
        try:
            record = self._col.get(OVERSEERR_RECORD_ID)
        except RecordNotFound:
            return None
        base_url = record.get("base_url")
        if not base_url:
            return None
        return OverseerrConnection(base_url=base_url, verified=bool(record.get("verified")))

    def get_api_key(self) -> str | None:
        return self._secrets.get(OVERSEERR_API_KEY)

    @property
    def is_configured(self) -> bool:
        return self.get() is not None and bool(self.get_api_key())

    def save(
        self,
        base_url: str,
        *,
        api_key: str | None = None,
        verified: bool = False,
    ) -> OverseerrConnection:
        """Store the connection. `api_key=None` keeps whatever is already there.

        Keeping it is deliberate — the same contract as the Music Assistant
        token: the admin form shows "key stored" rather than the key, so saving
        a changed URL sends no key, and treating that as "clear it" would break
        the panel every time somebody fixed a port number.
        """
        if api_key:
            self._secrets.set(OVERSEERR_API_KEY, api_key)

        connection = OverseerrConnection(base_url=base_url.rstrip("/"), verified=verified)
        self._col.put(OVERSEERR_RECORD_ID, connection.to_record())
        return connection

    def clear(self) -> None:
        self._secrets.delete(OVERSEERR_API_KEY)
        try:
            self._col.delete(OVERSEERR_RECORD_ID)
        except RecordNotFound:
            pass

    def to_public(self) -> dict[str, Any]:
        """What the admin is allowed to see. Never the key itself."""
        connection = self.get()
        return {
            "configured": connection is not None,
            "base_url": connection.base_url if connection else "",
            "verified": connection.verified if connection else False,
            "has_api_key": bool(self.get_api_key()),
        }
