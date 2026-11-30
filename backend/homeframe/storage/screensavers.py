"""Screensaver profiles on disk (models/screensaver.py). The default always exists."""

from __future__ import annotations

from homeframe.models.screensaver import (
    DEFAULT_SCREENSAVER,
    SCREENSAVER_COLLECTION,
    SCREENSAVER_SCHEMA_VERSION,
    Screensaver,
)
from homeframe.storage.json_store import JsonStore


class ScreensaverInUse(Exception):
    def __init__(self, used_by: list[str]) -> None:
        self.used_by = used_by
        super().__init__(f"Still used by: {', '.join(used_by)}")


class ScreensaverStore:
    def __init__(self, store: JsonStore) -> None:
        self._records = store.collection(
            SCREENSAVER_COLLECTION, current_version=SCREENSAVER_SCHEMA_VERSION
        )

    def list(self) -> list[Screensaver]:
        found = [Screensaver.model_validate(r) for r in self._records.list_all()]
        # The default first, then by name.
        return sorted(found, key=lambda s: (s.id != DEFAULT_SCREENSAVER, s.name.lower()))

    def get(self, screensaver_id: str | None) -> Screensaver | None:
        wanted = screensaver_id or DEFAULT_SCREENSAVER
        if not self._records.exists(wanted):
            return None
        return Screensaver.model_validate(self._records.get(wanted))

    def resolve(self, screensaver_id: str | None) -> Screensaver:
        """The profile a screen uses: its own, else the default, else a built-in default."""
        return (self.get(screensaver_id) or self.get(DEFAULT_SCREENSAVER)
                or Screensaver(id=DEFAULT_SCREENSAVER, name="Default"))

    def put(self, screensaver: Screensaver) -> Screensaver:
        self._records.put(screensaver.id, screensaver.model_dump(mode="json"))
        return screensaver

    def delete(self, screensaver_id: str, used_by: list[str]) -> None:
        if screensaver_id == DEFAULT_SCREENSAVER:
            raise ScreensaverInUse(["every screen without its own"])
        if used_by:
            raise ScreensaverInUse(used_by)
        self._records.delete(screensaver_id)
