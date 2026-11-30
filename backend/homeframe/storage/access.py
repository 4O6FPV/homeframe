"""The anonymous-access record — one document, same shape as appearance."""

from __future__ import annotations

from homeframe.core.logging import get_logger
from homeframe.models.access import ACCESS_RECORD_ID, ACCESS_SCHEMA_VERSION, ViewerAccess
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)


class AccessStore:
    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection

    def get(self) -> ViewerAccess:
        try:
            return ViewerAccess.model_validate(self._col.get(ACCESS_RECORD_ID))
        except (RecordNotFound, StorageError):
            # Defaults, not an error: no record means no guest board, which is
            # the refuse-anonymous behaviour the system always had.
            return ViewerAccess()

    def save(self, access: ViewerAccess) -> ViewerAccess:
        access.id = ACCESS_RECORD_ID
        access.schema_version = ACCESS_SCHEMA_VERSION
        self._col.put(ACCESS_RECORD_ID, access.model_dump(mode="json"))
        log.info("access_saved", guest_dashboard=access.guest_dashboard_id)
        return access
