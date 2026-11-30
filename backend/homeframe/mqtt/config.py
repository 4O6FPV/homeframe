"""MQTT connection config — FR-SEC-3.

The password lives in the encrypted secret store, never in the JSON record and
never in an API response, for the same reason the HA token does: dashboards and
config are meant to be exportable and git-backupable, and a
credential in one of them would quietly make that advice dangerous.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from homeframe.storage.json_store import JsonCollection, RecordNotFound
from homeframe.storage.secrets import SecretStore

MQTT_RECORD_ID = "mqtt"
# The *name* of the secret, not a secret. S105 flags the string literal.
MQTT_SECRET_KEY = "mqtt.password"  # noqa: S105


class MqttConnection(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=1883, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=128)
    prefix: str = Field(default="hadash", max_length=64)
    tls: bool = False
    # Frigate's own `mqtt.topic_prefix` on the same broker, for who's looking
    # (rules/looking.py): faces arrive on `<frigate_prefix>/tracked_object_update`
    # and `<frigate_prefix>/events`. Frigate's default is "frigate".
    frigate_prefix: str = Field(default="frigate", min_length=1, max_length=64)

    @field_validator("prefix", "frigate_prefix")
    @classmethod
    def _no_wildcards(cls, value: str) -> str:
        # `+` and `#` are MQTT wildcards. A prefix containing one would make
        # every panel's command topic overlap with every other panel's.
        if "+" in value or "#" in value:
            raise ValueError("prefix must not contain MQTT wildcards")
        return value

    def public(self) -> dict[str, Any]:
        """What the admin UI may see — never the password."""
        return {
            "host": self.host,
            "port": self.port,
            "username": self.username,
            "prefix": self.prefix,
            "tls": self.tls,
            "frigate_prefix": self.frigate_prefix,
        }


class MqttConfigStore:
    def __init__(self, collection: JsonCollection, secrets: SecretStore) -> None:
        self._col = collection
        self._secrets = secrets

    def get(self) -> MqttConnection | None:
        try:
            record = self._col.get(MQTT_RECORD_ID)
        except RecordNotFound:
            return None
        record = {k: v for k, v in record.items() if k != "schema_version"}
        try:
            return MqttConnection.model_validate(record)
        except Exception:  # noqa: BLE001
            return None

    def save(self, connection: MqttConnection, password: str | None) -> None:
        self._col.put(MQTT_RECORD_ID, connection.model_dump(mode="json"))
        if password is not None:
            self._secrets.set(MQTT_SECRET_KEY, password)

    def get_password(self) -> str | None:
        return self._secrets.get(MQTT_SECRET_KEY)

    def clear(self) -> None:
        try:
            self._col.delete(MQTT_RECORD_ID)
        except RecordNotFound:
            pass
        self._secrets.set(MQTT_SECRET_KEY, "")

    @property
    def is_configured(self) -> bool:
        return self.get() is not None
