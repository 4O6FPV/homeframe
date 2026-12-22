"""Realtime voice's settings (#241): off on every new and upgraded Homeframe.

- `enabled`, `provider` (openai or gemini), `model` and `voice` (empty: the
  provider's first, catalog.py).
- `screens`: the screens that may use it, picked one by one. A screen not
  listed keeps the house's usual voice assistant (Home Assistant's pipeline).
- `follow_up`: after an answer, listen again without the wake word only when
  it asked something back (`asked`, the default), or after every answer
  (`always`). One setting for realtime voice and Home Assistant's pipeline
  on the wall screens (docs/REALTIME-VOICE.md "One way to talk").
- `sensitive`: an adult's explicit permission for the realtime assistant to
  reach a lock, the garage or the alarm. None (the default) means never;
  even with it, only a voice the house recognizes as a grown-up's gets it
  (gate.py). Who allowed it and when is kept, and the audit trail has it.

The keys live only in the encrypted secret store (`voice.openai_key`,
`voice.gemini_key`), never in a response, a log line or the record.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
from homeframe.storage.json_store import RecordNotFound
from homeframe.voice.realtime.catalog import provider as catalog_provider

RECORD_ID = "realtime_voice"
KEYS: dict[str, str] = {
    "openai": "voice.openai_key",  # noqa: S105 - key name, not a credential
    "gemini": "voice.gemini_key",  # noqa: S105 - key name, not a credential
}
SCREENS_MAX = 64


class SensitiveGrant(BaseModel):
    #: The account that allowed it, and when.
    by: str = Field(min_length=1, max_length=120)
    at: str = Field(min_length=1, max_length=40)


class RealtimeSettings(BaseModel):
    enabled: bool = False
    provider: Literal["openai", "gemini"] = "openai"
    model: str = Field(default="", max_length=80, pattern=r"^[A-Za-z0-9._-]*$")
    voice: str = Field(default="", max_length=40, pattern=r"^[A-Za-z0-9_-]*$")
    screens: list[str] = Field(default_factory=list, max_length=SCREENS_MAX)
    follow_up: Literal["asked", "always"] = "asked"
    sensitive: SensitiveGrant | None = None

    def chosen_model(self) -> str:
        found = catalog_provider(self.provider)
        return self.model or (found.models[0] if found and found.models else "")

    def chosen_voice(self) -> str:
        found = catalog_provider(self.provider)
        return self.voice or (found.voices[0] if found and found.voices else "")


class RealtimeSettingsStore:
    def __init__(self, ctx: Any) -> None:
        self._col = ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        self._secrets = ctx.secrets

    def get(self) -> RealtimeSettings:
        try:
            record = self._col.get(RECORD_ID)
        except RecordNotFound:
            return RealtimeSettings()
        record = {k: v for k, v in record.items() if k in RealtimeSettings.model_fields}
        try:
            return RealtimeSettings.model_validate(record)
        except ValueError:
            return RealtimeSettings()

    def save(self, settings: RealtimeSettings, *,
             keys: dict[str, str | None] | None = None) -> RealtimeSettings:
        """A key of None keeps the stored one; "" forgets it."""
        for name, value in (keys or {}).items():
            secret = KEYS.get(name)
            if secret is None or value is None:
                continue
            if value:
                self._secrets.set(secret, value)
            elif self._secrets.has(secret):
                self._secrets.delete(secret)
        self._col.put(RECORD_ID, settings.model_dump())
        return settings

    def key(self, provider_id: str) -> str:
        secret = KEYS.get(provider_id)
        return (self._secrets.get(secret) or "") if secret else ""

    def to_public(self) -> dict[str, Any]:
        settings = self.get()
        return {**settings.model_dump(),
                "has_key": {name: bool(self.key(name)) for name in KEYS}}


def grant(by: str, *, now: datetime | None = None) -> SensitiveGrant:
    at = (now or datetime.now().astimezone()).isoformat(timespec="seconds")
    return SensitiveGrant(by=by, at=at)


def settings_of(ctx: Any) -> RealtimeSettingsStore:
    held = getattr(ctx, "_realtime_settings", None)
    if held is None:
        held = RealtimeSettingsStore(ctx)
        ctx._realtime_settings = held  # noqa: SLF001
    return held
