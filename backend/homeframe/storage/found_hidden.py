"""Devices the admin hid from "Found on your network" — one record of keys.

A TV's own built-in Google TV, a smart display: things the list will find on
every look and the household will never make a screen. Hiding one is kept here,
in the config collection beside the other one-document settings, so it
survives a restart and travels in a backup (api/backup.py exports every config
record). Keyed by `Device.key()` (provision/scan.py).
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)

RECORD_ID = "found_hidden"
SCHEMA_VERSION = 1
MAX_HIDDEN = 256


class HiddenFound(BaseModel):
    id: str = RECORD_ID
    keys: list[str] = Field(default_factory=list, max_length=MAX_HIDDEN)
    schema_version: int = SCHEMA_VERSION


class HiddenFoundStore:
    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection

    def keys(self) -> set[str]:
        try:
            return set(HiddenFound.model_validate(self._col.get(RECORD_ID)).keys)
        except (RecordNotFound, StorageError, ValueError):
            return set()

    def hide(self, key: str) -> set[str]:
        return self._save(self.keys() | {key})

    def unhide(self, key: str) -> set[str]:
        return self._save(self.keys() - {key})

    def _save(self, keys: set[str]) -> set[str]:
        # Sorted, so two saves of the same set write the same record. Past
        # MAX_HIDDEN the model refuses it (api/provision_guide.py says so first).
        record = HiddenFound(keys=sorted(keys))
        self._col.put(RECORD_ID, record.model_dump(mode="json"))
        log.info("found_hidden_saved", count=len(record.keys))
        return set(record.keys)
