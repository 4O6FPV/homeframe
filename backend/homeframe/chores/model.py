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

from homeframe.models.person import PetSpecies

# Ids become keys in the stored records and segments in URLs.
ITEM_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,47}$"
PERSON_REF_PATTERN = r"^[a-z0-9][a-z0-9_]{0,96}$"
# A routine step's picture: a built-in drawing by name, or a picture-library
# photo by its ref (pictures/send.py PICK_REF: an upload or one of Immich's).
STEP_PICTURE_PATTERN = r"^(icon:[a-z][A-Za-z0-9]{0,31}|photo:[iubr]/[A-Za-z0-9._-]{1,128})$"

# A chore nobody owns (#157): "anyone" where a person's id would be. It is on
# everybody's chart under "Up for grabs", and whoever does it gets the points.
# No person has this id: a Home Assistant person's starts `person_`, a
# profile's `local_`.
ANYONE = "anyone"

ScheduleKind = Literal["daily", "weekdays", "weekly", "once"]
# When a chore that goes round its people moves on (#136): each time it is
# done, each day it is scheduled, or each week (on Monday).
RotateKind = Literal["done", "daily", "weekly"]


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


ENTITY_ID_PATTERN = r"^[a-z][a-z0-9_]{0,63}\.[a-z0-9_]{1,200}$"
# What finishing chores may switch: a plug or a helper. Never a cover, a lock
# or a button, whatever it is called (service.py checks the name as well).
UNLOCK_ENTITY_PATTERN = r"^(switch|input_boolean)\.[a-z0-9_]{1,200}$"

# Nobody empties a dishwasher at midnight: a sensor's chore that would fall due
# in the night is due in the morning instead.
NIGHT_FROM = time(21, 0)
MORNING = time(8, 0)


class Trigger(BaseModel):
    """The house makes the chore (#145): the dishwasher reports `clean`, the
    washer `finished`, the trash calendar turns `on`.

    The chore appears when `entity_id` changes *to* one of `to` (compared
    without regard to case), for whoever's turn it is, due `due_minutes`
    later. While one is open the sensor cannot make another.
    """

    entity_id: str = Field(pattern=ENTITY_ID_PATTERN)
    to: list[str] = Field(min_length=1, max_length=6)
    due_minutes: int = Field(default=120, ge=5, le=1440)

    @field_validator("to")
    @classmethod
    def _states(cls, value: list[str]) -> list[str]:
        states = sorted({state.strip().lower() for state in value if state.strip()})
        if not states or any(len(state) > 40 for state in states):
            raise ValueError("a trigger needs one to six states of at most 40 characters")
        if set(states) & {"unavailable", "unknown"}:
            raise ValueError("unavailable and unknown are not states a chore can wait for")
        return states

    def matches(self, state: str) -> bool:
        return state.strip().lower() in self.to


class Chore(BaseModel):
    id: str = Field(pattern=ITEM_ID_PATTERN)
    name: str = Field(min_length=1, max_length=60)
    # A person id from People (an HA person's `person_<name>`, or a kid
    # profile's own id), or `ANYONE`: up for grabs, nobody's until it is done.
    assignee: str = Field(pattern=PERSON_REF_PATTERN)
    # Whose turn it is (#145): with two or more people here the chore goes
    # round them, moving on each time it is done; `assignee` is then only who
    # it falls back to. A missed turn is still that person's turn.
    rotation: list[str] = Field(default_factory=list, max_length=16)
    # When the turn moves on (#136). "done" is what a rotation always did, so
    # a chore written before this reads as it behaved.
    rotate: RotateKind = "done"
    # Pass over a person Home Assistant says is away. They keep their place in
    # the order: the turn after theirs is still the next person's.
    skip_away: bool = False
    schedule: Schedule = Field(default_factory=Schedule)
    window: Window = Field(default_factory=Window)
    # Made by a sensor instead of the calendar; the schedule is then unused.
    trigger: Trigger | None = None
    # The pet it is for ("feed the dog" belongs to the dog), and whether doing
    # it is a feeding: the board then says "Fed at 7:12 by Sam".
    pet: str | None = Field(default=None, pattern=ITEM_ID_PATTERN)
    feeds: bool = False
    points: int = Field(default=1, ge=0, le=1000)
    # Paused rather than deleted: the history keeps its name.
    active: bool = True

    @field_validator("rotation")
    @classmethod
    def _rotation(cls, value: list[str]) -> list[str]:
        seen: list[str] = []
        for person in value:
            if not re.fullmatch(PERSON_REF_PATTERN, person):
                raise ValueError("a rotation lists people by their id")
            if person not in seen:
                seen.append(person)
        return seen

    @model_validator(mode="after")
    def _pet(self) -> Chore:
        if self.feeds and not self.pet:
            raise ValueError("a feeding needs the pet it feeds")
        if self.assignee == ANYONE:
            # Nobody's turn: a chore for anyone does not go round. Cleared
            # rather than refused, so a stored record always reads.
            self.rotation = []
            self.skip_away = False
        return self

    @property
    def open(self) -> bool:
        """Up for grabs: no owner, anyone can do it."""
        return self.assignee == ANYONE

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("a chore needs a name")
        return value


RoutineKind = Literal["routine", "homework"]


class Routine(BaseModel):
    """An ordered checklist for one person: getting ready, going to bed.

    Homework (#136) is a routine too: its steps are the subjects, its schedule
    the days homework is due, its window the afternoon and evening it is done
    in, and usually `check`: a grown-up looks it over before it counts.
    """

    id: str = Field(pattern=ITEM_ID_PATTERN)
    name: str = Field(min_length=1, max_length=60)
    person: str = Field(pattern=PERSON_REF_PATTERN)
    steps: list[str] = Field(min_length=1, max_length=20)
    schedule: Schedule = Field(default_factory=Schedule)
    window: Window = Field(default_factory=Window)
    # Earned once a day, when the last step is ticked.
    points: int = Field(default=0, ge=0, le=1000)
    active: bool = True
    # A picture for a step (#136), by the step's place in `steps`: "" for none,
    # "icon:<name>" for one of the built-in drawings (frontend
    # core/routine-icons.js; a name this build does not draw shows nothing), or
    # "photo:<ref>" for a photo already in the picture library. Shorter than
    # `steps` is fine: the rest have none. Empty on every routine made before.
    pictures: list[str] = Field(default_factory=list, max_length=20)
    # The chart offers the routine one step at a time: a big picture, the
    # step's words and one Done button. Off unless chosen.
    one_at_a_time: bool = False
    # What the admin and the chart call it; homework's steps are subjects.
    kind: RoutineKind = "routine"
    # A grown-up checks it (#136): ticking the last step leaves it waiting, and
    # it is done (and pays) once an adult says so, on their phone or with their
    # PIN on a wall. An adult ticking the last step themselves is the check.
    check: bool = False

    @field_validator("steps")
    @classmethod
    def _steps(cls, value: list[str]) -> list[str]:
        steps = [step.strip() for step in value]
        if any(not step or len(step) > 60 for step in steps):
            raise ValueError("each step is 1-60 characters")
        return steps

    @field_validator("pictures")
    @classmethod
    def _pictures(cls, value: list[str]) -> list[str]:
        pictures = [picture.strip() for picture in value]
        for picture in pictures:
            if picture and not re.fullmatch(STEP_PICTURE_PATTERN, picture):
                raise ValueError("a step's picture is a built-in icon or a library photo")
        return pictures

    @model_validator(mode="after")
    def _pictures_fit(self) -> Routine:
        # Never more pictures than steps, and no tail of empty ones: cut rather
        # than refused, so a routine whose steps were shortened still saves.
        pictures = self.pictures[: len(self.steps)]
        while pictures and not pictures[-1]:
            pictures.pop()
        self.pictures = pictures
        return self

    def picture(self, index: int) -> dict[str, str] | None:
        """What the chart draws for step `index`: `{"icon": name}`, or
        `{"url": where the screen fetches the photo}`; None for no picture."""
        said = self.pictures[index] if index < len(self.pictures) else ""
        kind, _, ref = said.partition(":")
        if kind == "icon" and ref:
            return {"icon": ref}
        if kind == "photo" and ref:
            from homeframe.pictures.library import picture_url

            return {"url": picture_url(ref, "sd")}
        return None


class Reward(BaseModel):
    id: str = Field(pattern=ITEM_ID_PATTERN)
    name: str = Field(min_length=1, max_length=60)
    cost: int = Field(ge=1, le=100_000)
    # Who may spend on it; empty is anybody with points.
    people: list[str] = Field(default_factory=list, max_length=32)
    active: bool = True


class Unlock(BaseModel):
    """Finishing chores unlocks something (#145): when all of `person`'s
    chores and routines for the day are done, `entity_id` is turned on, and
    off again at `off_at` when one is set."""

    id: str = Field(pattern=ITEM_ID_PATTERN)
    person: str = Field(pattern=PERSON_REF_PATTERN)
    entity_id: str = Field(pattern=UNLOCK_ENTITY_PATTERN)
    off_at: str | None = None
    active: bool = True

    @field_validator("off_at")
    @classmethod
    def _off_at(cls, value: str | None) -> str | None:
        return _clock(value)


class Pet(BaseModel):
    """A member of the household who does no chores and has some done for them.

    Kept as a People record (#157, models/person.py `PetInfo`); this is its
    shape in the chores API, and in a setup written before pets moved there.
    """

    id: str = Field(pattern=ITEM_ID_PATTERN)
    name: str = Field(min_length=1, max_length=40)
    species: PetSpecies = "other"
    # Meal times (HH:MM): the "fed" mark starts again at each. None: it lasts the day.
    meals: list[str] = Field(default_factory=list, max_length=6)

    @field_validator("meals")
    @classmethod
    def _meals(cls, values: list[str]) -> list[str]:
        return sorted({value for value in values if _clock(value)})

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("a pet needs a name")
        return value


class StreakBonus(BaseModel):
    """Bonus points when a streak reaches `days` in a row (#136). None by default."""

    days: int = Field(ge=2, le=365)
    points: int = Field(ge=1, le=1000)


class Wallet(BaseModel):
    """An allowance wallet for one person (#136). Off until a parent makes one.

    A record of what a child is owed, and nothing more: no money moves, and
    nothing here talks to a bank or a payment service. Amounts are whole
    numbers of the currency's smallest unit (cents), so no sum ever rounds.
    """

    person: str = Field(pattern=PERSON_REF_PATTERN)
    active: bool = True
    # What one point is worth when a parent trades points for money. 0: never traded.
    point_value: int = Field(default=0, ge=0, le=100_000)
    # The allowance that lands by itself. 0: none.
    allowance: int = Field(default=0, ge=0, le=100_000_000)
    every: Literal["weekly", "monthly"] = "weekly"
    # Weekly: the day it lands, 0 Monday to 6 Sunday. Monthly: the day of the
    # month, 1 to 28 (every month has one).
    day: int = Field(default=5, ge=0, le=28)
    # It lands only if at least this share of what was due since the last one
    # was done, in percent. 0: it always lands.
    needs_share: int = Field(default=0, ge=0, le=100)

    @model_validator(mode="after")
    def _day(self) -> Wallet:
        if self.every == "weekly" and self.day > 6:
            raise ValueError("a weekly allowance lands on a day 0 (Monday) to 6 (Sunday)")
        if self.every == "monthly" and self.day < 1:
            raise ValueError("a monthly allowance lands on a day 1 to 28")
        return self

    def lands_on(self, day: date) -> bool:
        return day.weekday() == self.day if self.every == "weekly" else day.day == self.day


class ChoreSetup(BaseModel):
    """Everything an admin writes, as one record."""

    chores: list[Chore] = Field(default_factory=list, max_length=500)
    routines: list[Routine] = Field(default_factory=list, max_length=100)
    rewards: list[Reward] = Field(default_factory=list, max_length=100)
    unlocks: list[Unlock] = Field(default_factory=list, max_length=50)
    # Where pets were kept before they became People records (#157). Read once
    # more by the service, which moves them; empty from then on.
    pets: list[Pet] = Field(default_factory=list, max_length=20)
    # Away means up for grabs: an away person's chore is offered to those at home.
    offer_away: bool = True
    # What each person is saving for (#136): their id to a reward's. One at a
    # time; the chart draws how far along they are.
    goals: dict[str, str] = Field(default_factory=dict)
    # Whether the chart offers "Choose a goal" to someone who has none. Off
    # until a parent turns it on or gives anybody a goal, so a chart nobody
    # set goals up for looks as it did.
    pick_goals: bool = False
    # Streaks (#136): days in a row a person finished everything due. Shown
    # small beside them from the second day; a missed day is a quiet reset.
    streaks: bool = False
    streak_bonuses: list[StreakBonus] = Field(default_factory=list, max_length=6)
    # Allowance wallets (#136), one a person at most; none until a parent adds one.
    wallets: list[Wallet] = Field(default_factory=list, max_length=32)
    # The money wallets count in (ISO 4217). None: the house's language says.
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    # A wall cannot tell who is looking at it, so it shows no balance unless
    # the parents say it may. A grown-up's phone shows them all; a child's
    # own phone shows their own.
    wallets_on_walls: bool = False

    @field_validator("wallets")
    @classmethod
    def _wallets(cls, value: list[Wallet]) -> list[Wallet]:
        if len({wallet.person for wallet in value}) != len(value):
            raise ValueError("one wallet for each person")
        return value

    @field_validator("streak_bonuses")
    @classmethod
    def _bonuses(cls, value: list[StreakBonus]) -> list[StreakBonus]:
        if len({bonus.days for bonus in value}) != len(value):
            raise ValueError("one bonus for each length of streak")
        return sorted(value, key=lambda bonus: bonus.days)

    @field_validator("goals")
    @classmethod
    def _goals(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 64:
            raise ValueError("at most 64 goals")
        for person, reward in value.items():
            if not re.fullmatch(PERSON_REF_PATTERN, person):
                raise ValueError("a goal is kept by its person's id")
            if not re.fullmatch(ITEM_ID_PATTERN, reward):
                raise ValueError("a goal names a reward by its id")
        return value


EntryKind = Literal["chore", "routine", "reward", "undo", "adjust", "streak", "convert"]

WalletKind = Literal["earned", "allowance", "payout", "adjust"]


class WalletEntry(BaseModel):
    """One line of a wallet's ledger (#136). Never edited, like a point's:
    `earned` is points traded for money, `allowance` landed by itself (an
    amount of 0 records one that was not earned), `payout` is money handed
    over, `adjust` is a parent's correction, with its note."""

    id: str
    at: str
    day: str
    person: str
    # In the currency's smallest unit; a payout is negative.
    amount: int
    kind: WalletKind
    note: str = ""
    # The points traded for it, for `earned`.
    points: int | None = None
    # Who did it: "user:<id>", or "server" for an allowance.
    by: str = ""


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
