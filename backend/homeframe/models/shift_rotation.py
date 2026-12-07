"""A shift rotation (#129): a repeating work pattern a person keeps, shown on
the family calendar as a light band in their column ("Nights", "Off").

Nurses, firefighters, police and plant workers live by a pattern of days,
not by events: "4 on, 4 off", "2 days, 2 nights, 4 off". Putting each shift in
a calendar is hundreds of events a year that nobody keeps up to date; the
pattern is two numbers and a date. So a person holds the pattern, and each
screen works out the day's shift from it (frontend widgets/calendar-rotation.js).

Days are counted as calendar days from `start` (the first day of the first
step), never as 24-hour spans, so a daylight-saving change cannot move a shift
onto the wrong day.
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field, field_validator

#: Enough for any pattern a family has named; a longer cycle is a calendar.
MAX_STEPS = 8
MAX_STEP_DAYS = 28


class ShiftStep(BaseModel):
    """One part of the cycle: what it is called, and for how many days."""

    #: "Day shift", "Nights", "Off". Empty: those days show nothing.
    label: str = Field(default="", max_length=24)
    days: int = Field(ge=1, le=MAX_STEP_DAYS)

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        return " ".join(value.split())


class ShiftRotation(BaseModel):
    """The cycle, and the day its first step started on (any such day will do)."""

    start: str
    steps: list[ShiftStep] = Field(min_length=1, max_length=MAX_STEPS)

    @field_validator("start")
    @classmethod
    def _start(cls, value: str) -> str:
        return date.fromisoformat(value).isoformat()

    @property
    def length(self) -> int:
        return sum(step.days for step in self.steps)

    def on(self, day: date) -> str:
        """The label of the step `day` falls in (before `start` too: the cycle
        runs both ways)."""
        offset = (day - date.fromisoformat(self.start)).days % self.length
        for step in self.steps:
            if offset < step.days:
                return step.label
            offset -= step.days
        return ""  # unreachable: the offset is below the cycle's length
