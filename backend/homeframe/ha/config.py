"""Home Assistant connection config — FR-HA-1.

The split is the whole point of FR-SEC-3: the **URL** is ordinary config and
lives in the JSON store where it is diffable and backup-able; the **token** is a
credential and lives only in the encrypted secret store. Nothing ever writes the
token into a JSON record, and `to_public()` is the only shape that may cross the
API boundary — it reports *whether* a token is set, never its value.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from homeframe.ha import oauth
from homeframe.ha.urls import SUPERVISOR_URL, is_supervisor
from homeframe.storage.json_store import JsonCollection, RecordNotFound
from homeframe.storage.secrets import HA_TOKEN, SecretStore

CONFIG_COLLECTION = "config"
HA_RECORD_ID = "ha"
HA_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class HAConnection:
    base_url: str
    verified: bool = False

    def to_record(self) -> dict[str, Any]:
        return {
            "id": HA_RECORD_ID,
            "base_url": self.base_url,
            "verified": self.verified,
            "schema_version": HA_SCHEMA_VERSION,
        }


class HAConfigStore:
    def __init__(self, collection: JsonCollection, secrets: SecretStore) -> None:
        self._col = collection
        self._secrets = secrets

    def get(self) -> HAConnection | None:
        try:
            record = self._col.get(HA_RECORD_ID)
        except RecordNotFound:
            return None
        base_url = record.get("base_url")
        if not base_url:
            return None
        return HAConnection(base_url=base_url, verified=bool(record.get("verified")))

    def _record(self) -> dict[str, Any]:
        try:
            return dict(self._col.get(HA_RECORD_ID))
        except RecordNotFound:
            return {}

    @property
    def auth(self) -> str:
        """"oauth" when somebody signed in with Home Assistant, else "token"."""
        return "oauth" if self._record().get("auth") == "oauth" else "token"

    @property
    def oauth_client_id(self) -> str | None:
        return self._record().get("client_id") if self.auth == "oauth" else None

    def get_token(self) -> str | None:
        # As a Home Assistant add-on the token is the one the Supervisor hands
        # the add-on (it can change with an update), never a stored copy.
        connection = self.get()
        if connection is not None and is_supervisor(connection.base_url):
            return os.environ.get("SUPERVISOR_TOKEN") or None
        # Signed in with Home Assistant: the current access token, held in
        # memory and renewed from the refresh token (ha/oauth.py).
        if self.auth == "oauth":
            return oauth.ACCESS.token
        return self._secrets.get(HA_TOKEN)

    def _has_credential(self) -> bool:
        if self.auth == "oauth":
            return self._secrets.get(oauth.HA_REFRESH_TOKEN) is not None
        return self.get_token() is not None

    def adopt_supervisor(self) -> bool:
        """Running as an add-on with nothing set up: connect to this Home Assistant.

        The guided setup's Home Assistant step then has nothing to ask.
        """
        if self.get() is not None or not os.environ.get("SUPERVISOR_TOKEN"):
            return False
        self._col.put(
            HA_RECORD_ID, HAConnection(base_url=SUPERVISOR_URL, verified=True).to_record()
        )
        return True

    @property
    def via(self) -> str | None:
        """How this server reaches Home Assistant: "addon" (the Supervisor's own
        connection, nothing to set up or forget), "token" (an address and token
        somebody saved), or None (not set up)."""
        connection = self.get()
        if connection is None:
            return None
        return "addon" if is_supervisor(connection.base_url) else self.auth

    @property
    def is_configured(self) -> bool:
        return self.get() is not None and self._has_credential()

    def save(self, base_url: str, token: str, *, verified: bool) -> HAConnection:
        connection = HAConnection(base_url=base_url, verified=verified)
        # Secret first: if the process dies between the two writes we would
        # rather have an orphaned secret than a URL record with no token, which
        # would present as "configured" and then fail every connection.
        self._secrets.set(HA_TOKEN, token)
        self._col.put(HA_RECORD_ID, connection.to_record())
        # A long-lived token replaces a sign-in: the refresh token goes.
        self._secrets.delete(oauth.HA_REFRESH_TOKEN)
        oauth.ACCESS.clear()
        return connection

    def save_oauth(self, base_url: str, refresh_token: str, *, client_id: str) -> HAConnection:
        """Signed in with Home Assistant: keep the refresh token (encrypted) and
        which client id it was issued to; the long-lived token, if any, goes."""
        connection = HAConnection(base_url=base_url, verified=True)
        self._secrets.set(oauth.HA_REFRESH_TOKEN, refresh_token)
        record = {**connection.to_record(), "auth": "oauth", "client_id": client_id}
        self._col.put(HA_RECORD_ID, record)
        self._secrets.delete(HA_TOKEN)
        return connection

    def clear(self) -> None:
        self._secrets.delete(HA_TOKEN)
        self._secrets.delete(oauth.HA_REFRESH_TOKEN)
        oauth.ACCESS.clear()
        try:
            self._col.delete(HA_RECORD_ID)
        except RecordNotFound:
            pass

    def to_public(self) -> dict[str, Any]:
        """The only shape the API may return. Never contains the token."""
        connection = self.get()
        return {
            "configured": connection is not None and self._has_credential(),
            "base_url": connection.base_url if connection else None,
            "token_set": self._has_credential(),
            "verified": connection.verified if connection else False,
            "via": self.via,
        }
