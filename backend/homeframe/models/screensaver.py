"""Screensaver profiles: one place for what every resting screen shows.

A profile is the photos (library albums), how long a screen sits idle before it
starts, how often the photo changes and what is drawn over it. Every wall,
tablet and TV points at one (`default` unless chosen otherwise), so the same
photos and timings serve every kind of screen and differ only where someone
made a second profile for it.

Night is not here: a bedroom and a kitchen need different nights, so night
(dim, off, sleep-state) stays on each screen.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from homeframe.pictures.rotation import ScreensaverOrder, person_ids
from homeframe.pictures.rules import PhotoRules
from homeframe.pictures.shape import FitToScreen

SCREENSAVER_COLLECTION = "screensavers"
SCREENSAVER_SCHEMA_VERSION = 1
DEFAULT_SCREENSAVER = "default"

# How a wall draws it. `window`: the photo behind the glass with the clock and
# the day's lines (the window boards' rest). `frame`: the photo full-bleed with
# a small clock (a picture frame). TVs draw their own slideshow either way.
Style = Literal["window", "frame"]
Effect = Literal["crossfade", "crossfade_pan", "slide"]


class Screensaver(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    name: str = Field(min_length=1, max_length=64)
    enabled: bool = True
    # Library album ids (pictures/library.py), "bundled" for the built-in scenes.
    albums: list[str] = Field(default_factory=list, max_length=32)
    # Immich's "on this day" memories mixed in (TVs).
    memories: bool = False
    start_after_minutes: int = Field(default=10, ge=1, le=240)
    interval_seconds: int = Field(default=30, ge=5, le=3600)
    effect: Effect = "crossfade_pan"
    # "Fit to this screen" (pictures/shape.py): the walls resting on these
    # photos show every one (`all`), the ones whose shape fits each wall first
    # (`prefer`), or only those (`only`). TVs draw their own slideshow.
    fit_to_screen: FitToScreen = "all"
    # The walls' order (#83): a fixed shuffle, or by when each was taken.
    order: ScreensaverOrder = "shuffle"
    # Short Immich clips among the photos on the walls (muted; TVs show photos).
    videos: bool = False
    # Immich people whose photos never show on a screen resting on this (TVs too).
    leave_out: list[str] = Field(default_factory=list, max_length=32)
    # Favorites only, a minimum rating, archived photos left out, no repeats,
    # recent photos and memories first, on the walls (#122, pictures/rules.py);
    # a TV gets the filters, and draws its own slideshow.
    rules: PhotoRules = Field(default_factory=PhotoRules)
    # When the photo was taken under the clock of a resting wall, and where
    # with `caption_place` as well (Immich's photos; #122).
    caption: bool = False
    caption_place: bool = False
    style: Style = "window"
    show_clock: bool = True
    show_weather: bool = True
    show_next_event: bool = True
    schema_version: int = SCREENSAVER_SCHEMA_VERSION

    @field_validator("leave_out")
    @classmethod
    def _people(cls, ids: list[str]) -> list[str]:
        return person_ids(ids)
