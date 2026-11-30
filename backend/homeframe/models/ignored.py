"""Entities the panel should stop noticing on its own.

Home Assistant calls a great many things a `media_player`. A Tesla is one. So is
a TV that has been off since 2023. The now-playing dock finds whatever is
playing and puts it on the wall, which is exactly right until the thing playing
is a podcast in a car on the driveway.

The scope is deliberately narrow: this hides an entity from the surfaces that
*derive* their contents — the dock, the summary strip, the group suggestions.
It does not hide one you put on a dashboard yourself. Placing a tile is an
explicit statement that you want to see it, and a setting that overrode that
would be a mystery rather than a preference.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

IGNORED_COLLECTION = "config"
IGNORED_RECORD_ID = "ignored_entities"
IGNORED_SCHEMA_VERSION = 1


class IgnoredEntities(BaseModel):
    id: str = IGNORED_RECORD_ID
    entity_ids: list[str] = Field(default_factory=list, max_length=512)
    schema_version: int = IGNORED_SCHEMA_VERSION

    def hides(self, entity_id: str) -> bool:
        return entity_id in set(self.entity_ids)
