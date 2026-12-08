"""House-wide appearance settings.

Things that are a property of the household rather than of one dashboard. A clock
format is the clearest example: it is a locale preference, not a design choice, so
having it per board would mean a panel in the kitchen could disagree with the one
in the office about what time it is.

Per-*dashboard* appearance already exists on `Dashboard` — `theme`, `night_mode`,
`background`, `dock_while_paused` — and belongs there because a bedroom panel and
a kitchen panel genuinely want different answers. This record is for the rest.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from homeframe.core.languages import validate_locale
from homeframe.ha.entity_ids import valid_entity_id
from homeframe.models.stay_open import STAY_OPEN_DEFAULT, StayOpen, unique

APPEARANCE_RECORD_ID = "appearance"
APPEARANCE_SCHEMA_VERSION = 1


class Appearance(BaseModel):
    """One record, read by every panel and by the admin."""

    id: str = APPEARANCE_RECORD_ID
    schema_version: int = APPEARANCE_SCHEMA_VERSION
    #: Moved on by each edit in the admin (storage/json_store.py `Edit`); an
    #: edit sent from an older one is refused rather than saved over this.
    revision: int = Field(default=0, ge=0)

    # 12-hour clocks, everywhere.
    #
    # Every clock in the runtime used `toLocaleTimeString([], …)` — an empty
    # locale, meaning "whatever the browser thinks". That is not a preference
    # anybody expressed; it is the Pi's system locale leaking into the design. The
    # desk panel showed 16:32 while a browser on the same page showed 3:17 PM, and
    # both were "correct" by that rule. Reported as "can we change time to normal
    # like 3:30 not 15:00".
    #
    # `None` means follow the house's language (`locale` below): 12-hour for
    # US English, 24-hour for British English and, where that is "auto", for
    # each device's own language. A new house starts there (12-hour, as US
    # English writes it); a house that saved a clock keeps it.
    hour12: bool | None = None

    # The house's language (docs/TRANSLATING.md): US English unless chosen.
    # It decides the spelling ("color", "colour"), the date's order ("Monday,
    # December 1" or "Monday 1 December"), and, where Homeframe picks rather
    # than Home Assistant, the units below and a clock left to the language.
    # "auto" is each device's own language: British English where a browser
    # asks for it, US English everywhere else. A person's own choice (their
    # account) wins on their phone and in their admin, and a person who chose
    # nothing gets British English in their admin when their browser asks.
    #
    # US English unless chosen, not "auto": a wall Pi's browser says en-GB out
    # of the box (Raspberry Pi OS's default locale), and nobody chose that.
    #
    # Any language with a catalog (homeframe.core.languages CATALOGS: "en-US",
    # "en-GB", "ar"…), with a region or a numbering system of its own
    # ("ar-EG", "ar-u-nu-arab"). A right-to-left language lays every screen
    # out right to left.
    locale: str = Field(default="en-US", max_length=35)
    # Temperatures Homeframe reports itself (its own weather, a device's
    # battery). Home Assistant's values keep Home Assistant's unit. "auto":
    # Fahrenheit for US English, Celsius for British English.
    temperature_unit: Literal["auto", "F", "C"] = "auto"
    # Distances Homeframe writes itself. "auto": miles for US English,
    # kilometers for British English.
    distance_unit: Literal["auto", "mi", "km"] = "auto"

    # Whether a clock shows seconds. Separate from the format because they are
    # separate questions, and a wall clock ticking every second is a different
    # decision from whether it says PM.
    show_seconds: bool = False

    # The accent the panels lean on, as a hex color.
    #
    # From the approved design language (DESIGN-LANGUAGE.md), which specifies
    # #c97a10 for light and #eda63f for dark. Overridable because it is the one
    # color choice a household is likely to have an opinion about.
    accent_light: str = Field(default="#c97a10", pattern=r"^#[0-9a-fA-F]{6}$")
    accent_dark: str = Field(default="#eda63f", pattern=r"^#[0-9a-fA-F]{6}$")

    # Night is a different screen, not a dark one.
    #
    # The design language: at night the panel becomes "a large soft clock, no
    # whites above about 70% luminance, no camera feeds, and only the handful of
    # controls anybody touches at 2am". `#b9ab95` is that rule made concrete — a
    # warm gray, not white.
    night_ink: str = Field(default="#b9ab95", pattern=r"^#[0-9a-fA-F]{6}$")
    night_hide_cameras: bool = True

    # Which face the house wears — the identity every panel shares, as against
    # the light/dark palette and the day/evening/night phases, which are the
    # same questions answered inside a face.
    #
    # `artifact` is the approved design language (DESIGN-LANGUAGE.md): cool
    # paper, amber signal, Plus Jakarta Sans. `bloom` (chosen 2026-08-19) is the
    # Hallmark atmospheric face: plum-black paper all day, one rose signal,
    # Geist. House-wide on purpose: "all the dashboards" is one decision, and a
    # kitchen in one face beside a bedroom in another is the drift this record
    # exists to prevent. The runtime writes it to the root as `data-face`; the
    # admin wears it too, so the builder's canvas shows the face the wall has.
    face: Literal["artifact", "bloom"] = "artifact"

    # A screen whose device asks for more contrast (`prefers-contrast: more`)
    # wears the high-contrast look, unless somebody chose a theme for it. On
    # unless the house turns it off.
    auto_high_contrast: bool = True

    # What stays open through a screen's quiet spell (models/stay_open.py),
    # for every screen that has not picked its own: recipes and music mode,
    # unless the house says otherwise.
    home_stay_open: list[StayOpen] = Field(
        default_factory=lambda: list(STAY_OPEN_DEFAULT), max_length=10
    )

    # Words that keep a calendar event off every screen (core/calendar_filter.py):
    # events the house reads but nobody wants on a wall, like a work-shift
    # pattern. Matched anywhere in the title, ignoring case. The TVs get the
    # same list on top of their own (tv/tv_api.py).
    calendar_hide: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        default_factory=list, max_length=50
    )

    # The house's own word on whether it is asleep: one Home Assistant entity
    # (an input_select reading awake / drowsy / asleep, say). A window board
    # made from a room starts with it as its night, an e-ink face and a TV's
    # bedtime dim follow it, and a window's morning brief waits while it reads
    # asleep. Unset, they all go by their clock windows.
    sleep_entity: str | None = Field(default=None, max_length=255)
    # Its words: the states that mean asleep and drowsy (the sleep helper's own
    # vocabulary; "asleep" and "drowsy" were written into every screen). Anything
    # else, unknown aside, is awake.
    asleep_states: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=lambda: ["asleep"], min_length=1, max_length=8
    )
    drowsy_states: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=lambda: ["drowsy"], max_length=8
    )

    # The trip countdown on every screen (trips/): the calendars the house's
    # travel is on, how far ahead a trip is worth counting down to, and the
    # names given to trips whose computed name is wrong, keyed by the trip's
    # first day ("2027-04-09"), which a rename survives the calendar's edits
    # by. No calendars, no countdown.
    trip_calendars: list[Annotated[str, Field(min_length=1, max_length=255)]] = Field(
        default_factory=list, max_length=10
    )
    trip_horizon_days: int = Field(default=120, ge=7, le=366)
    trip_names: dict[
        Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")],
        Annotated[str, Field(max_length=60)],
    ] = Field(default_factory=dict, max_length=50)

    @field_validator("home_stay_open")
    @classmethod
    def _stay_open_once_each(cls, value: list[str]) -> list[str]:
        return unique(value) or []

    @field_validator("locale")
    @classmethod
    def _known_language(cls, value: str) -> str:
        return value if value == "auto" else validate_locale(value)

    @field_validator("trip_calendars")
    @classmethod
    def _trip_calendars(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for entity_id in (v.strip() for v in value):
            if not valid_entity_id(entity_id) or not entity_id.startswith("calendar."):
                raise ValueError(f"{entity_id!r} is not a calendar entity id")
            if entity_id not in out:
                out.append(entity_id)
        return out

    @field_validator("trip_names")
    @classmethod
    def _trip_names(cls, value: dict[str, str]) -> dict[str, str]:
        # A cleared rename is no rename: the computed name comes back.
        return {day: name.strip() for day, name in value.items() if name.strip()}

    @field_validator("sleep_entity")
    @classmethod
    def _sleep_entity(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        if not valid_entity_id(value.strip()):
            raise ValueError(f"{value!r} is not a valid Home Assistant entity id")
        return value.strip()

    # The rose Bloom ships with, and the amber the artifact does — so a switch
    # of face can put the matching accent in place without the admin having to
    # know the stylesheet's defaults.
    @staticmethod
    def accent_defaults(face: str) -> tuple[str, str]:
        if face == "bloom":
            return ("#ee95d1", "#ee95d1")
        return ("#c97a10", "#eda63f")
