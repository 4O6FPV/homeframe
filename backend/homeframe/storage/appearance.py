"""The appearance record — one document, read by every panel."""

from __future__ import annotations

from homeframe.core.logging import get_logger
from homeframe.models.appearance import (
    APPEARANCE_RECORD_ID,
    APPEARANCE_SCHEMA_VERSION,
    Appearance,
)
from homeframe.storage.json_store import Edit, JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)


class AppearanceStore:
    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection

    def get(self) -> Appearance:
        try:
            record = self._col.get(APPEARANCE_RECORD_ID)
        except (RecordNotFound, StorageError):
            record = None
        if record is not None:
            if "locale" not in record:
                # Saved before the house had a language: US English, the
                # default (models/appearance.py `locale`).
                record = {**record, "locale": "en-US"}
            return Appearance.model_validate(record)
        # Defaults, not an error. A house that has never opened the settings
        # page still needs a clock format.
        return Appearance()

    def save(self, appearance: Appearance, *, edit: Edit | None = None) -> Appearance:
        appearance.id = APPEARANCE_RECORD_ID
        appearance.schema_version = APPEARANCE_SCHEMA_VERSION
        record = self._col.put(APPEARANCE_RECORD_ID, appearance.model_dump(mode="json"), edit=edit)
        appearance.revision = record["revision"]
        log.info("appearance_saved", hour12=appearance.hour12, locale=appearance.locale)
        return appearance

    def adopt_calendar_hide(self, words: list[str]) -> bool:
        """Once: the words the TVs already hid become the house's list.

        Before the list was a house setting, the walls hid one hard-coded shift
        pattern and each TV kept its own `calendar_hide`. A record saved before
        the field existed has no such key, which is what makes this run once.
        """
        try:
            record = self._col.get(APPEARANCE_RECORD_ID)
        except (RecordNotFound, StorageError):
            record = None
        if record is not None and "calendar_hide" in record:
            return False
        appearance = self.get()
        appearance.calendar_hide = sorted({w.strip().casefold() for w in words if w.strip()})
        self.save(appearance)
        log.info("calendar_hide_adopted", words=len(appearance.calendar_hide))
        return True
