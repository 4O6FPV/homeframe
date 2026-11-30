"""Network and sign-in settings, set in Setup rather than the environment.

Which addresses count as home, which names this server answers to, which proxy
is believed, which hosts a board may embed, secure cookies and how long a
sign-in lasts. Each was an environment variable (HOMEFRAME_*, once HADASH_*);
the environment still supplies the starting value, and a value saved in Setup replaces it (`apply`).

Some take effect at once because they are read per request (home networks,
embed hosts, secure cookies). The rest are fixed when the server starts — the
Host allow-list is middleware, the proxy is uvicorn's, the session length is
the signer's — and `needs_restart` says so, so the page can tell the admin.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from homeframe.core.logging import get_logger
from homeframe.core.settings import Settings
from homeframe.storage.json_store import (
    Edit,
    JsonCollection,
    JsonStore,
    RecordNotFound,
    StorageError,
)

log = get_logger(__name__)

RECORD_ID = "network"
COLLECTION = "config"

# Read per request: a saved value is live as soon as it is applied.
LIVE = ("trusted_local_cidrs", "allowed_embed_hosts", "cookie_secure", "scan_cidrs")
# Bound when the server starts.
AT_START = ("allowed_hosts", "trusted_proxy_ips", "session_max_age_seconds")


class NetworkSettings(BaseModel):
    trusted_local_cidrs: str = Field(default="", max_length=1024)
    allowed_embed_hosts: str = Field(default="", max_length=1024)
    cookie_secure: bool = False
    allowed_hosts: str = Field(default="", max_length=1024)
    trusted_proxy_ips: str = Field(default="", max_length=1024)
    session_max_age_seconds: int = Field(default=60 * 60 * 24 * 14, ge=3600, le=60 * 60 * 24 * 365)
    #: More networks "Found on your network" knocks on (provision/sweep.py).
    scan_cidrs: str = Field(default="", max_length=256)


def _fields() -> tuple[str, ...]:
    return LIVE + AT_START


def apply(settings: Settings, saved: dict[str, Any]) -> None:
    """Lay the saved values over the environment's."""
    for name in _fields():
        if name in saved:
            setattr(settings, name, saved[name])


def load_saved(store_dir) -> dict[str, Any]:
    """The saved record, read before the app exists (the proxy is uvicorn's, set in __main__)."""
    try:
        return JsonStore(store_dir).collection(COLLECTION).get(RECORD_ID)
    except (RecordNotFound, StorageError, OSError):
        return {}


class NetworkStore:
    def __init__(self, collection: JsonCollection, settings: Settings) -> None:
        self._col = collection
        self._settings = settings
        apply(settings, self.saved())
        # What the running server was started with, to tell "saved" from "in force".
        self._started = {name: getattr(settings, name) for name in AT_START}

    def saved(self) -> dict[str, Any]:
        try:
            return self._col.get(RECORD_ID)
        except (RecordNotFound, StorageError):
            return {}

    def current(self) -> NetworkSettings:
        """Live values as in force; start-time ones as they will be after a restart."""
        saved = self.saved()
        return NetworkSettings(
            **{name: getattr(self._settings, name) for name in LIVE},
            **{name: saved.get(name, self._started[name]) for name in AT_START},
        )

    def needs_restart(self) -> list[str]:
        saved = self.saved()
        return [name for name in AT_START if name in saved and saved[name] != self._started[name]]

    def revision(self) -> int:
        """The saved record's edit count, for the admin's next save to send back."""
        return int(self.saved().get("revision", 0))

    def save(self, values: NetworkSettings, *, edit: Edit | None = None) -> NetworkSettings:
        record = {"id": RECORD_ID, **values.model_dump()}
        self._col.put(RECORD_ID, record, edit=edit)
        # Only the live ones now; the rest wait for the restart that reads them.
        for name in LIVE:
            setattr(self._settings, name, getattr(values, name))
        log.info("network_settings_saved", restart=self.needs_restart())
        return self.current()
