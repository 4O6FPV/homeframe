"""The ignore list — one record, read wherever a surface derives its contents."""

from __future__ import annotations

from homeframe.core.logging import get_logger
from homeframe.models.ignored import (
    IGNORED_RECORD_ID,
    IGNORED_SCHEMA_VERSION,
    IgnoredEntities,
)
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)


class IgnoredStore:
    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection

    def get(self) -> IgnoredEntities:
        try:
            return IgnoredEntities.model_validate(self._col.get(IGNORED_RECORD_ID))
        except (RecordNotFound, StorageError):
            return IgnoredEntities()

    def save(self, ignored: IgnoredEntities) -> IgnoredEntities:
        ignored.id = IGNORED_RECORD_ID
        ignored.schema_version = IGNORED_SCHEMA_VERSION
        # Sorted and de-duplicated on the way in, so the list stays readable in
        # the admin and two saves of the same set produce the same record.
        ignored.entity_ids = sorted(set(ignored.entity_ids))
        self._col.put(IGNORED_RECORD_ID, ignored.model_dump(mode="json"))
        log.info("ignored_entities_saved", count=len(ignored.entity_ids))
        return ignored
