"""The guided setup's progress, and the one setting it owns.

Progress is server-side so the wizard resumes where it was left — after a
reload, a crash, or on another browser. It is a record of *what the person
chose* (this step done, that one skipped), never of what is connected: the
connections have their own records, and the wizard asks those for the truth.
That split is what lets "start setup over" clear this record without touching
a single saved connection.

The one setting here is the list of Home Assistant areas the person chose not
to have as rooms. Rooms follow HA's areas automatically (core/rooms.py), so an
unticked area would come straight back on the next connect unless the sync
knows to leave it out. It is its own record so starting over keeps it: it is
a decision about the house, not progress through a form.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)

PROGRESS_RECORD_ID = "setup_progress"
ROOM_IMPORT_RECORD_ID = "room_import"

# The wizard's steps, in order. The six connections are steps of their own so
# each can be skipped on its own; the admin groups them under one heading.
STEP_IDS: tuple[str, ...] = (
    "welcome",
    "ha",
    "rooms",
    "people",
    "have",
    # Without Home Assistant: the weather town and the calendar links (standalone/).
    "sources",
    "frigate",
    "immich",
    "media",
    "music",
    "mqtt",
    "mealie",
    "pictures",
    "screen",
    "done",
)

StepState = Literal["done", "skipped"]


class StepMark(BaseModel):
    state: StepState
    at: str


class SetupProgress(BaseModel):
    current_step: str = "welcome"
    steps: dict[str, StepMark] = Field(default_factory=dict)
    started_at: str | None = None
    updated_at: str | None = None
    finished_at: str | None = None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class SetupProgressStore:
    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection

    # --- progress ----------------------------------------------------------

    def get(self) -> SetupProgress:
        try:
            record = self._col.get(PROGRESS_RECORD_ID)
        except (RecordNotFound, StorageError):
            # Never started is the default, not an error.
            return SetupProgress()
        try:
            progress = SetupProgress.model_validate(record)
        except ValueError:
            log.warning("setup_progress_unreadable")
            return SetupProgress()
        # A step this build no longer has is dropped rather than refused.
        progress.steps = {key: mark for key, mark in progress.steps.items() if key in STEP_IDS}
        if progress.current_step not in STEP_IDS:
            progress.current_step = "welcome"
        return progress

    def update(
        self,
        *,
        current_step: str | None = None,
        marks: dict[str, StepState | None] | None = None,
        finished: bool | None = None,
    ) -> SetupProgress:
        """Merge a change in. The server stamps every time, so two browsers
        agree on when a step was done. `None` for a mark clears it."""
        progress = self.get()
        now = _now()
        if current_step is not None:
            progress.current_step = current_step
        for step, state in (marks or {}).items():
            if state is None:
                progress.steps.pop(step, None)
            else:
                existing = progress.steps.get(step)
                # Re-marking the same state keeps its first time: "done at" is
                # when it was done, not when it was last looked at.
                if existing is None or existing.state != state:
                    progress.steps[step] = StepMark(state=state, at=now)
        if finished is True and progress.finished_at is None:
            progress.finished_at = now
        elif finished is False:
            progress.finished_at = None
        progress.started_at = progress.started_at or now
        progress.updated_at = now
        self._col.put(PROGRESS_RECORD_ID, progress.model_dump(mode="json"))
        return progress

    def reset(self) -> SetupProgress:
        """Start over: progress only. Connections, rooms, people are untouched."""
        try:
            self._col.delete(PROGRESS_RECORD_ID)
        except RecordNotFound:
            pass
        log.info("setup_progress_reset")
        return SetupProgress()

    # --- areas left out of the rooms ---------------------------------------

    def skipped_areas(self) -> frozenset[str]:
        try:
            record: dict[str, Any] = self._col.get(ROOM_IMPORT_RECORD_ID)
        except (RecordNotFound, StorageError):
            return frozenset()
        areas = record.get("skip_areas")
        return (
            frozenset(a for a in areas if isinstance(a, str))
            if isinstance(areas, list)
            else frozenset()
        )

    def set_skipped_areas(self, areas: set[str] | frozenset[str]) -> None:
        self._col.put(ROOM_IMPORT_RECORD_ID, {"skip_areas": sorted(areas)})
