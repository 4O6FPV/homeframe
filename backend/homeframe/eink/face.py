"""What an e-ink display shows, as plain data (no Pillow, no Home Assistant).

`eink/data.py` fills a `Face` from the house — the same window board, states,
calendars, alerts and notes the wall screens read — and `eink/render.py` draws
it. Keeping the two apart is what makes the drawing testable to the pixel: a
test builds a `Face` by hand and checks the image, with no server around it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime


@dataclass(frozen=True)
class Weather:
    # "12°", already in the house's unit: the face never converts.
    temperature: str
    # "Partly cloudy": Home Assistant's condition, said in words.
    condition: str
    # Home Assistant's condition id ("partlycloudy"), which picks the icon.
    icon: str = ""
    high: str | None = None
    low: str | None = None


@dataclass(frozen=True)
class Event:
    # "Today 18:30", "Tomorrow", "Sat 09:00": worked out by data.py.
    when: str
    title: str


@dataclass(frozen=True)
class Person:
    name: str
    home: bool


@dataclass(frozen=True)
class State:
    """One line of the house: "Front door  Open", "Lights  2 on"."""

    label: str
    value: str
    # Wants a look: drawn inverted (white on black), so it reads across a room.
    attention: bool = False


@dataclass(frozen=True)
class Face:
    # The room's name, or "Home" for a display with no room.
    title: str
    # When this image was drawn: the face says "Updated 14:05", because an
    # e-ink clock that only changes every quarter of an hour would lie.
    drawn_at: datetime
    hour12: bool = True
    # The house's language (core/locale.py): "December 1" or "1 December".
    locale: str = "en-US"
    weather: Weather | None = None
    events: list[Event] = field(default_factory=list)
    people: list[Person] = field(default_factory=list)
    states: list[State] = field(default_factory=list)
    alerts: list[str] = field(default_factory=list)
    note: str | None = None
    # The display's own line along the bottom: one of its notes for the day
    # (`note_of_the_day`), centered in italics above the footer.
    daily_note: str | None = None
    # The house's next trip, as every screen says it (trips/): "Vietnam in 4
    # days", "Vietnam · day 3 of 15". Under the date in the header.
    trip: str | None = None
    # The display's own battery, when it said (TRMNL's headers, ESPHome's ADC).
    battery: int | None = None
    # Why the face is thin: "Home Assistant is not reachable".
    problem: str | None = None


def note_of_the_day(notes: Sequence[str], override: str | None, day: date) -> str | None:
    """The display's note for `day`: the override while one is set, else the
    notes in turn, one a local day — the same all day, on every wake, and the
    next one tomorrow. None when there are none."""
    if override and override.strip():
        return override.strip()
    usable = [note for note in notes if note.strip()]
    if not usable:
        return None
    return usable[day.toordinal() % len(usable)].strip()


def clock(moment: datetime, hour12: bool) -> str:
    """"2:05 pm", "6 pm" or "18:00": how the face says a time."""
    if not hour12:
        return f"{moment.hour:02d}:{moment.minute:02d}"
    hour = moment.hour % 12 or 12
    suffix = "am" if moment.hour < 12 else "pm"
    return f"{hour} {suffix}" if moment.minute == 0 else f"{hour}:{moment.minute:02d} {suffix}"


def sample_face(drawn_at: datetime) -> Face:
    """A made-up household for previews before Home Assistant is connected,
    the docs' sample images and the renderer's tests. Neutral names only."""
    return Face(
        title="Kitchen",
        drawn_at=drawn_at,
        weather=Weather("12°", "Partly cloudy", "partlycloudy", high="14°", low="6°"),
        events=[
            Event("Today 3:30 pm", "Swimming lesson"),
            Event("Today 6:30 pm", "Dinner with the neighbors"),
            Event("Tomorrow", "Trash out"),
            Event("Mon 8:15 am", "Dentist — Sam"),
            Event("Tue 7 pm", "Book club at the library, bring the long novel"),
        ],
        people=[Person("Alex", True), Person("Sam", False), Person("Robin", True)],
        states=[
            State("Front door", "Locked"),
            State("Garage", "Open", attention=True),
            State("Kitchen lights", "2 on"),
            State("Heating", "20.5°"),
        ],
        alerts=["Freezer door open — 12 min"],
        note="Pick up milk and bread on the way home",
        trip="Lisbon in 12 days",
        battery=82,
    )
