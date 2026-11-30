"""Cover travel limits — one record, read on every panel connect."""

from __future__ import annotations

from homeframe.core.logging import get_logger
from homeframe.models.limits import (
    LIMITS_RECORD_ID,
    LIMITS_SCHEMA_VERSION,
    CoverLimits,
    PositionRange,
)
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)


class CoverLimitStore:
    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection

    def get(self) -> CoverLimits:
        """Always a value. An unconfigured install means "no limits", which is
        the same shape as "limits of 0-100" and saves every caller a null check."""
        try:
            return CoverLimits.model_validate(self._col.get(LIMITS_RECORD_ID))
        except (RecordNotFound, StorageError):
            return CoverLimits()

    def save(self, limits: CoverLimits) -> CoverLimits:
        limits.id = LIMITS_RECORD_ID
        limits.schema_version = LIMITS_SCHEMA_VERSION
        self._col.put(LIMITS_RECORD_ID, limits.model_dump(mode="json"))
        log.info(
            "cover_limits_saved",
            default=f"{limits.default.min}-{limits.default.max}",
            overrides=len(limits.per_entity),
        )
        return limits

    def set_entity(self, entity_id: str, span: PositionRange | None) -> CoverLimits:
        """Set or clear one cover's override."""
        limits = self.get()
        if span is None:
            limits.per_entity.pop(entity_id, None)
        else:
            limits.per_entity[entity_id] = span
        return self.save(limits)
