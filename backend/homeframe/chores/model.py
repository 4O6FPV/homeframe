"""The records: chores, routines, rewards, and the ledger's entries.

A chore and a routine share their schedule, so "is it due today" has one
answer for both. Days are local dates (`datetime.date`): the server's time
zone, which is Home Assistant's unless TZ says otherwise (core/timezone.py),
so "daily" turns over at the family's midnight rather than UTC's.
"""

from __future__ import annotations

import re
from datetime import date, time, timedelta
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# Ids become keys in the stored records and segments in URLs.
ITEM_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,47}$"
PERSON_REF_PATTERN = r"^[a-z0-9][a-z0-9_]{0,96}$"

ScheduleKind = Literal["daily", "weekdays", "weekly", "once"]


def slug(text: str, fallback: str = "item") -> str:
    """'Feed the cat!' → 'feed-the-cat': an id from a name."""
    cleaned = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48].strip("-")
    return cleaned or fallback


def _clock(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError("a time of day is HH:MM, 00:00 to 23:59")
    return value


def clock_time(value: str | None) -> time | None:
    return time.fromisoformat(value) if value else None


class Schedule(BaseModel):
    """When something is due.

    `weekly` names its days (0 Monday … 6 Sunday); `once` names its date and
    stays due after it until it is done — a one-off that slips a day is late,
    not forgotten.

    A weekly schedule can skip weeks: `every` 2 is every other week (bin day,
    changing the sheets). `starts` is a day in the first week it runs, and
    the weeks count from that week's Monday; nothing falls before it.
    """

    kind: ScheduleKind = "daily"
    days: list[int] = Field(default_factory=list, max_length=7)
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    every: int = Field(default=1, ge=1, le=8)
    starts: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

    @field_validator("days")
    @classmethod
    def _days(cls, value: list[int]) -> list[int]:
        if any(day < 0 or day > 6 for day in value):
            raise ValueError("days are 0 (Monday) to 6 (Sunday)")
        return sorted(set(value))

    @model_validator(mode="after")
    def _complete(self) -> Schedule:
        if self.kind == "weekly" and not self.days:
            raise ValueError("a weekly schedule needs at least one day")
        if self.every > 1:
            if self.kind != "weekly":
                raise ValueError("only a weekly schedule can skip weeks")
            if not self.starts:
                raise ValueError("every few weeks needs the week it starts")
            date.fromisoformat(self.starts)
        if self.kind == "once":
            if not self.date:
                raise ValueError("a one-off needs its date")
            date.fromisoformat(self.date)
        return self

    def scheduled_on(self, day: date) -> bool:
        """Whether this falls on `day` itself (a one-off: only its own date)."""
        if self.kind == "daily":
            return True
        if self.kind == "weekdays":
            return day.weekday() < 5
        if self.kind == "weekly":
            return day.weekday() in self.days and self._week_on(day)
        return self.date == day.isoformat()

    def _week_on(self, day: date) -> bool:
        if self.every == 1 or not self.starts:
            return True
        first = date.fromisoformat(self.starts)
        first_monday = first - timedelta(days=first.weekday())
        weeks = ((day - timedelta(days=day.weekday())) - first_monday).days // 7
        return weeks >= 0 and weeks % self.every == 0

    def first_day(self) -> date | None:
        return date.fromisoformat(self.date) if self.kind == "once" and self.date else None


class Window(BaseModel):
    """The part of the day it belongs to: 'after school, by 18:00'.

    Both ends optional. Before `start` it is not yet due (shown, quietly);
    after `end` it is late, and still worth doing until midnight.
    """

    start: str | None = None
    end: str | None = None

    @field_validator("start", "end")
    @classmethod
    def _times(cls, value: str | None) -> str | None:
        return _clock(value)

    @model_validator(mode="after")
    def _order(self) -> Window:
        if self.start and self.end and self.start >= self.end:
            raise ValueError("the window has to start before it ends")
        return self


class Chore(BaseModel):
    id: str = Field(pattern=ITEM_ID_PATTERN)
    name: str = Field(min_length=1, max_length=60)
    # A person id from People (an HA person's `person_<name>`, or a kid
    # profile's own id).
    assignee: str = Field(pattern=PERSON_REF_PATTERN)
    schedule: Schedule = Field(default_factory=Schedule)
    window: Window = Field(default_factory=Window)
    points: int = Field(default=1, ge=0, le=1000)
    # Paused rather than deleted: the history keeps its name.
    active: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("a chore needs a name")
        return value


class Routine(BaseModel):
    """An ordered checklist for one person: getting ready, going to bed."""

    id: str = Field(pattern=ITEM_ID_PATTERN)
    name: str = Field(min_length=1, max_length=60)
    person: str = Field(pattern=PERSON_REF_PATTERN)
    steps: list[str] = Field(min_length=1, max_length=20)
    schedule: Schedule = Field(default_factory=Schedule)
    window: Window = Field(default_factory=Window)
    # Earned once a day, when the last step is ticked.
    points: int = Field(default=0, ge=0, le=1000)
    active: bool = True

    @field_validator("steps")
    @classmethod
    def _steps(cls, value: list[str]) -> list[str]:
        steps = [step.strip() for step in value]
        if any(not step or len(step) > 60 for step in steps):
            raise ValueError("each step is 1-60 characters")
        return steps


class Reward(BaseModel):
    id: str = Field(pattern=ITEM_ID_PATTERN)
    name: str = Field(min_length=1, max_length=60)
    cost: int = Field(ge=1, le=100_000)
    # Who may spend on it; empty is anybody with points.
    people: list[str] = Field(default_factory=list, max_length=32)
    active: bool = True


class ChoreSetup(BaseModel):
    """Everything an admin writes, as one record."""

    chores: list[Chore] = Field(default_factory=list, max_length=500)
    routines: list[Routine] = Field(default_factory=list, max_length=100)
    rewards: list[Reward] = Field(default_factory=list, max_length=100)


EntryKind = Literal["chore", "routine", "reward", "undo", "adjust"]


class LedgerEntry(BaseModel):
    """One movement of points. Never edited: a mistake is answered by another
    entry (an undo, an adjustment), so the history explains every total."""

    id: str
    at: str
    day: str
    person: str
    points: int
    kind: EntryKind
    # The chore, routine or reward it was for; an undo names the entry it reverses.
    ref: str | None = None
    label: str = ""
    # Who did it: "panel:<id>", "user:<id>", "server".
    by: str = ""
    # The adult who approved it (a user id): every spend, every adjustment.
    approved_by: str | None = None
