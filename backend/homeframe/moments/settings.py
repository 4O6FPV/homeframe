"""The moments' settings (docs/MOMENTS.md): on out of the box, a few to shape them.

Kept in their own record (`moments` collection), read on every use, so a change
under Settings or `PUT /api/moments/settings` is in force at once.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field, field_validator

from homeframe.core.logging import get_logger
from homeframe.ha.entity_ids import validate_entity_ids
from homeframe.storage.json_store import RecordNotFound, StorageError

log = get_logger(__name__)

COLLECTION = "moments"
RECORD_ID = "settings"
SCHEMA_VERSION = 1
DINNER_TEXT = "Dinner's ready."
_CAMERA = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class MomentSettings(BaseModel):
    # --- the doorbell ---------------------------------------------------------
    #: The doorbell rings on the screens, the TVs and the phones of whoever is out.
    doorbell: bool = True
    #: The doorbells to listen to. Empty: every one Home Assistant has (an
    #: `event` entity of the doorbell class, or a `binary_sensor` named for one).
    doorbell_entities: list[str] = Field(default_factory=list, max_length=16)
    #: A doorbell's camera, by its entity id, when the one found is not it.
    doorbell_cameras: dict[str, str] = Field(default_factory=dict, max_length=16)
    #: The phones of whoever is out get "Someone is at the front door".
    doorbell_phones: bool = True
    # --- dinner's ready ---------------------------------------------------------
    #: "Dinner's ready" in each screen's menu.
    dinner: bool = True
    dinner_text: str = Field(default=DINNER_TEXT, min_length=1, max_length=120)

    @field_validator("doorbell_entities")
    @classmethod
    def _entities(cls, values: list[str]) -> list[str]:
        return validate_entity_ids(list(dict.fromkeys(v.strip() for v in values if v.strip())))

    @field_validator("doorbell_cameras")
    @classmethod
    def _cameras(cls, values: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for entity_id, camera in values.items():
            validate_entity_ids([entity_id])
            camera = str(camera).strip().removeprefix("camera.")
            if camera and not _CAMERA.match(camera):
                raise ValueError(f"{camera!r} is not a camera name")
            out[entity_id] = camera
        return out

    @field_validator("dinner_text")
    @classmethod
    def _words(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Write what to say.")
        return value


def _collection(ctx: Any) -> Any:
    return ctx.store.collection(COLLECTION, current_version=SCHEMA_VERSION)


def load(ctx: Any) -> MomentSettings:
    """The settings now; the defaults when none were saved or they cannot be read."""
    try:
        record = _collection(ctx).get(RECORD_ID)
    except RecordNotFound:
        return MomentSettings()
    except (StorageError, AttributeError) as exc:
        log.error("moments_settings_unreadable", error=str(exc)[:200])
        return MomentSettings()
    try:
        return MomentSettings.model_validate(record)
    except ValueError as exc:
        log.error("moments_settings_invalid", error=str(exc)[:200])
        return MomentSettings()


def save(ctx: Any, settings: MomentSettings) -> MomentSettings:
    _collection(ctx).put(RECORD_ID, settings.model_dump(mode="json"))
    log.info("moments_settings_saved", doorbell=settings.doorbell, dinner=settings.dinner)
    return settings


# --- what the doorbell learned about the house ---------------------------------------

LEARNED_ID = "learned"


def house_rings_doorbell(ctx: Any) -> float | None:
    """When the house's own automation was found ringing its screens for the
    doorbell (moments/doorbell.py), or None: from then on it is left to it."""
    try:
        value = _collection(ctx).get(LEARNED_ID).get("house_rings_doorbell")
    except (RecordNotFound, StorageError, AttributeError):
        return None
    return float(value) if isinstance(value, int | float) else None


def note_house_rings_doorbell(ctx: Any, when: float | None) -> None:
    """Remember (a time) or forget (None) that the house rings its own doorbell."""
    try:
        _collection(ctx).put(LEARNED_ID, {"house_rings_doorbell": when})
    except (StorageError, AttributeError) as exc:
        log.error("moments_learned_unsaved", error=str(exc)[:200])
