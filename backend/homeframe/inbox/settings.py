"""The household inbox's settings: who reads it, how long originals stay, email.

**Who reads it** (`provider`), off on every new and upgraded Homeframe:

- `ha`: Home Assistant's AI Task (`ai_task.generate_data`), so Homeframe uses
  whatever AI the household already set up there, local or cloud, and needs no
  key of its own. `ha_entity` picks one AI Task entity; empty is the one Home
  Assistant's own settings name as the default.
- `openai`: an OpenAI-compatible endpoint (a local Ollama or llama.cpp server,
  or a cloud one), for a Homeframe without Home Assistant. Its key lives only
  in the encrypted secret store and never crosses the API.
- `off`: nothing is read, and the inbox is a to-do of things to file by hand.

**Retention**: the original photo, PDF or text is deleted `retention_days`
after it arrived (0 keeps it until someone deletes the item); what was
proposed and decided stays, so the history still says what happened.

**Email** (inbox/email.py): an IMAP mailbox the household forwards things to,
read every few minutes, off by default. Its password is a secret too.

**Telegram** (inbox/telegram.py): a bot the household makes itself, off by
default. Its token is a secret; who may send to it is linked one by one.

**Signal** (inbox/signal_bot.py): the household's own signal-cli-rest-api and
the number registered in it, off by default; linked like Telegram.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
from homeframe.storage.json_store import RecordNotFound

RECORD_ID = "household_inbox"
OPENAI_KEY = "inbox.openai_key"  # noqa: S105 - key name, not a credential
IMAP_PASSWORD = "inbox.imap_password"  # noqa: S105 - key name, not a credential
TELEGRAM_TOKEN = "inbox.telegram_token"  # noqa: S105 - key name, not a credential
#: What BotFather hands out: the bot's number, a colon, then the secret part.
TOKEN_PATTERN = r"^[0-9]{5,16}:[A-Za-z0-9_-]{30,64}$"  # noqa: S105 - a shape, not a credential
SENDERS_MAX = 20
#: The feature registry's entry for approving on a wall (features/registry.yaml).
WALL_FEATURE = "inbox_wall"


class EmailSettings(BaseModel):
    enabled: bool = False
    host: str = Field(default="", max_length=255)
    port: int = Field(default=993, ge=1, le=65535)
    username: str = Field(default="", max_length=255)
    folder: str = Field(default="INBOX", min_length=1, max_length=120)
    #: Only mail from these addresses is taken (empty: anyone who knows it).
    senders: list[str] = Field(default_factory=list, max_length=SENDERS_MAX)
    every_minutes: int = Field(default=10, ge=2, le=1440)

    @field_validator("senders")
    @classmethod
    def _senders(cls, values: list[str]) -> list[str]:
        out: list[str] = []
        for value in values:
            value = value.strip().casefold()
            if not value:
                continue
            if "@" not in value or len(value) > 255 or any(ch.isspace() for ch in value):
                raise ValueError(f"{value!r} is not an email address")
            if value not in out:
                out.append(value)
        return out

    @field_validator("host")
    @classmethod
    def _host(cls, value: str) -> str:
        value = value.strip()
        if any(ch.isspace() or ch in "/@" for ch in value):
            raise ValueError("The mail server is a host name, like imap.example.com")
        return value


class TelegramSettings(BaseModel):
    #: Read the bot's messages (long polling: no address on the internet needed).
    enabled: bool = False


class SignalSettings(BaseModel):
    """The household's own signal-cli-rest-api (inbox/signal_bot.py), off by default."""

    enabled: bool = False
    #: Where it listens, like http://signal.local:8080 (no secret: it has no sign-in).
    url: str = Field(default="", max_length=500)
    #: The number registered in it, in international form (+15551234567).
    number: str = Field(default="", max_length=20, pattern=r"^(|\+[1-9][0-9]{6,14})$")

    @field_validator("number", mode="before")
    @classmethod
    def _number(cls, value: Any) -> Any:
        return "".join(ch for ch in value if ch not in " -().") if isinstance(value, str) else value

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if value and not value.startswith(("http://", "https://")):
            raise ValueError("The address starts with http:// or https://")
        if value and any(ch.isspace() or ch in "@?#" for ch in value):
            raise ValueError("The address is like http://signal.local:8080")
        return value


class InboxSettings(BaseModel):
    provider: Literal["off", "ha", "openai"] = "off"
    ha_entity: str = Field(default="", max_length=255, pattern=r"^(|ai_task\.[a-z0-9_]+)$")
    openai_url: str = Field(default="", max_length=500)
    openai_model: str = Field(default="", max_length=200)
    #: Read a new item as it arrives; off, someone presses Read on it.
    auto_read: bool = True
    retention_days: int = Field(default=30, ge=0, le=3650)
    #: The calendar an event goes to when the reader cannot tell whose it is.
    default_calendar: str = Field(default="", max_length=255,
                                  pattern=r"^(|calendar\.[a-z0-9_]+)$")
    email: EmailSettings = Field(default_factory=EmailSettings)
    telegram: TelegramSettings = Field(default_factory=TelegramSettings)
    signal: SignalSettings = Field(default_factory=SignalSettings)
    #: Wall screens offer the waiting proposals, decided with an adult's PIN
    #: (api/inbox_wall.py). Off on every new and upgraded Homeframe.
    wall_approvals: bool = False

    @field_validator("openai_url")
    @classmethod
    def _url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if value and not value.startswith(("http://", "https://")):
            raise ValueError("The address starts with http:// or https://")
        return value


class InboxSettingsStore:
    def __init__(self, ctx: Any) -> None:
        self._col = ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        self._secrets = ctx.secrets

    def get(self) -> InboxSettings:
        try:
            record = self._col.get(RECORD_ID)
        except RecordNotFound:
            return InboxSettings()
        record = {k: v for k, v in record.items() if k in InboxSettings.model_fields}
        try:
            return InboxSettings.model_validate(record)
        except ValueError:
            return InboxSettings()

    def save(self, settings: InboxSettings, *, openai_key: str | None = None,
             imap_password: str | None = None,
             telegram_token: str | None = None) -> InboxSettings:
        """A key or password of None keeps the stored one; "" forgets it."""
        for name, value in ((OPENAI_KEY, openai_key), (IMAP_PASSWORD, imap_password),
                            (TELEGRAM_TOKEN, telegram_token)):
            if value is None:
                continue
            if value:
                self._secrets.set(name, value)
            elif self._secrets.has(name):
                self._secrets.delete(name)
        self._col.put(RECORD_ID, settings.model_dump())
        return settings

    def openai_key(self) -> str:
        return self._secrets.get(OPENAI_KEY) or ""

    def imap_password(self) -> str:
        return self._secrets.get(IMAP_PASSWORD) or ""

    def telegram_token(self) -> str:
        return self._secrets.get(TELEGRAM_TOKEN) or ""

    def to_public(self) -> dict[str, Any]:
        settings = self.get()
        return {
            **settings.model_dump(),
            "has_openai_key": bool(self.openai_key()),
            "has_imap_password": bool(self.imap_password()),
            "has_telegram_token": bool(self.telegram_token()),
        }


def settings_of(ctx: Any) -> InboxSettingsStore:
    held = getattr(ctx, "_inbox_settings", None)
    if held is None:
        held = InboxSettingsStore(ctx)
        ctx._inbox_settings = held  # noqa: SLF001
    return held
