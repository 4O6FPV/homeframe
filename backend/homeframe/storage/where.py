"""Where is everyone's house-wide settings — one record (models/where.py)."""

from __future__ import annotations

from homeframe.core.logging import get_logger
from homeframe.models.where import WHERE_RECORD_ID, WHERE_SCHEMA_VERSION, WhereSettings
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)


class WhereStore:
    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection

    def get(self) -> WhereSettings:
        """Always a value: never set up is the defaults."""
        try:
            return WhereSettings.model_validate(self._col.get(WHERE_RECORD_ID))
        except (RecordNotFound, StorageError):
            return WhereSettings()

    def save(self, settings: WhereSettings) -> WhereSettings:
        settings.id = WHERE_RECORD_ID
        settings.schema_version = WHERE_SCHEMA_VERSION
        self._col.put(WHERE_RECORD_ID, settings.model_dump(mode="json"))
        log.info("where_settings_saved", transition=len(settings.transition_sources))
        return settings
