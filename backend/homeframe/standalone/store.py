"""The standalone record and its secrets (feed links, CalDAV app passwords)."""

from __future__ import annotations

import threading

from homeframe.core.logging import get_logger
from homeframe.standalone.model import (
    STANDALONE_RECORD_ID,
    STANDALONE_SCHEMA_VERSION,
    StandaloneConfig,
    default_lists,
)
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)


def _url_key(calendar_id: str) -> str:
    return f"standalone.calendar.{calendar_id}.url"


def _password_key(calendar_id: str) -> str:
    return f"standalone.calendar.{calendar_id}.password"


class StandaloneStore:
    def __init__(self, collection: JsonCollection, secrets: SecretStore) -> None:
        self._col = collection
        self._secrets = secrets
        self._lock = threading.RLock()

    def get(self) -> StandaloneConfig:
        """Always a value: never set up is the defaults, with the two lists."""
        config, _readable = self._read()
        return config

    def _read(self) -> tuple[StandaloneConfig, bool]:
        try:
            raw = self._col.get(STANDALONE_RECORD_ID)
        except RecordNotFound:
            # A new install: the shopping list and the to-do list, ready.
            return StandaloneConfig(lists=default_lists()), True
        except StorageError:
            log.warning("standalone_record_unreadable")
            return StandaloneConfig(), False
        try:
            return StandaloneConfig.model_validate(raw), True
        except ValueError:
            log.warning("standalone_record_unreadable")
            return StandaloneConfig(), False

    def save(self, config: StandaloneConfig) -> StandaloneConfig:
        with self._lock:
            config.id = STANDALONE_RECORD_ID
            config.schema_version = STANDALONE_SCHEMA_VERSION
            self._col.put(STANDALONE_RECORD_ID, config.model_dump(mode="json"))
        return config

    def update(self, change) -> StandaloneConfig:  # noqa: ANN001 - a callable on the config
        """Read, change and write under one lock (two phones ticking one list)."""
        with self._lock:
            config, readable = self._read()
            if not readable:
                # Never save the defaults over a record that would not read: that
                # would wipe every calendar, list and countdown for one tick.
                raise StorageError("The calendars and lists record could not be read")
            change(config)
            return self.save(config)

    # --- secrets -----------------------------------------------------------

    def calendar_url(self, calendar_id: str) -> str:
        return self._secrets.get(_url_key(calendar_id)) or ""

    def set_calendar_url(self, calendar_id: str, url: str) -> None:
        self._secrets.set(_url_key(calendar_id), url)

    def calendar_password(self, calendar_id: str) -> str:
        return self._secrets.get(_password_key(calendar_id)) or ""

    def set_calendar_password(self, calendar_id: str, password: str) -> None:
        self._secrets.set(_password_key(calendar_id), password)

    def forget_calendar(self, calendar_id: str) -> None:
        for key in (_url_key(calendar_id), _password_key(calendar_id)):
            if self._secrets.has(key):
                self._secrets.delete(key)
