"""A Frame: a screen that is a photo frame and nothing else (docs/help/frames.md).

A Frame is a display with no touch: an old monitor, a TV in art mode, a lobby
screen, a Compute Module behind a picture mount. It shows the house's photos
full screen, one after another, with a few quiet extras in a corner if the
household wants them, and goes dark at night like any other screen.

Why a setting on the screen, not a kind of board. Everything a Frame shows is
about the device: which photos, how fast, which corner, when it dims. Boards
are made of tiles you press, built per room and shared between screens; a
Frame has nothing to press. So `Panel.frame` holds these settings, and a
screen with them set *is* a Frame: its board is always the built-in `frame`
board (core/frames.py), a vessel with one `frame` widget that the server fills
from these settings when the screen connects. Pairing, the agent, the photo
pipeline, night and presence all stay the ones every other screen uses.
"""

from __future__ import annotations

from datetime import time
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from homeframe.ha.entity_ids import validate_entity_ids
from homeframe.pictures.rotation import FrameOrder, person_ids
from homeframe.pictures.rules import PhotoRules
from homeframe.pictures.shape import FitToScreen

#: The board every Frame loads (core/frames.py makes and publishes it).
FRAME_BOARD_ID = "frame"

#: How a photo gives way to the next. `kenburns` is a fade with a slow pan
#: and zoom while it shows; `blur` dissolves through a soft blur; `stack`
#: lays the next photo over the last like a print on a pile. `shuffle` picks
#: one of the others at each change. With reduced motion (the screen's tier,
#: or the browser's own setting) every one of them is a plain fade.
Transition = Literal["crossfade", "kenburns", "slide", "blur", "stack", "shuffle"]
TRANSITIONS: tuple[str, ...] = ("crossfade", "kenburns", "slide", "blur", "stack")

#: A photo whose shape is not the screen's: `auto` crops when little would be
#: lost and fills the rest with a blurred copy when much would (a portrait
#: photo on a landscape screen); `blur` always fills, `crop` always crops.
#: Never black bars.
Fit = Literal["auto", "blur", "crop"]

Corner = Literal["bottom_left", "bottom_right", "top_left", "top_right"]

#: What the Frame does at night: `off` (the display powered down where the
#: device can, black where it cannot), `dim` (the photos stay, at the night
#: level), or `on` (nothing changes).
NightMode = Literal["off", "dim", "on"]

HHMM = r"^\d{2}:\d{2}$"
ALBUM_ID = r"^[a-z0-9][a-z0-9_-]{0,63}$"


class FrameExtras(BaseModel):
    """The quiet corner: each is off unless turned on, except the time."""

    time: bool = True
    date: bool = False
    weather: bool = False
    next_event: bool = False
    # When and where the photo was taken, from Immich. The place only with
    # `caption_place` as well: a Frame in a lobby or an office should not
    # say where the family was last summer unless somebody chose that.
    caption: bool = False
    caption_place: bool = False


class FrameSettings(BaseModel):
    # Library albums (pictures/library.py). Empty: the screen's screensaver
    # photos, the same ones the walls rest on.
    albums: list[str] = Field(default_factory=list, max_length=32)
    # Seconds a photo shows. None: the screensaver's pace.
    interval_seconds: int | None = Field(default=None, ge=5, le=86_400)
    transition: Transition = "crossfade"
    # `shuffle`: a fresh random order every round, so a long album does not
    # come back in the same sequence; `album`: the album's own order (#55);
    # `newest` / `oldest`: by when each photo was taken (#83).
    order: FrameOrder = "shuffle"
    # Short video clips from Immich among the photos, muted (#83). Off unless
    # chosen: a clip moves where a photo frame is still, and costs more.
    videos: bool = False
    # Immich people whose photos and clips this Frame never shows (#83).
    leave_out: list[str] = Field(default_factory=list, max_length=32)
    # Favorites only, a minimum rating, archived photos left out, no repeats,
    # recent photos and memories first (#122, pictures/rules.py).
    rules: PhotoRules = Field(default_factory=PhotoRules)
    # Two portrait photos side by side on a landscape screen, rather than one
    # over its blurred fill (#55).
    pair_portraits: bool = True
    fit: Fit = "auto"
    # "Fit to this screen" (pictures/shape.py, #83): `all` shows every photo;
    # `prefer` the photos whose shape fits this screen (others only when none
    # does); `only` those alone. `all` for a Frame saved before it existed; a
    # new Frame starts at `prefer` (NEW_FRAME).
    fit_to_screen: FitToScreen = "all"
    extras: FrameExtras = Field(default_factory=FrameExtras)
    corner: Corner = "bottom_left"
    # The weather entity the corner reads; None finds the first `weather.`.
    weather: str | None = Field(default=None, max_length=255)
    # The calendars "next event" reads. None of them: no next event.
    calendars: list[str] = Field(default_factory=list, max_length=8)

    # --- when it is lit ------------------------------------------------
    # Brightness by day, 1..100, where the device can set it.
    brightness: int = Field(default=100, ge=1, le=100)
    # A dimmer stretch of the day (the evening, say): the photos stay, at
    # `dim_level`. Done by the screen's backlight where it has one (a Pi's
    # agent keeps the window with its policy, api/agent.py `served_screen`;
    # a tablet is sent the level, rules/screen.py), and by the page over the
    # photos where it has not (an HDMI monitor).
    dim_start: str | None = Field(default=None, pattern=HHMM)
    dim_end: str | None = Field(default=None, pattern=HHMM)
    dim_level: int = Field(default=40, ge=5, le=100)
    # Night: the house's own night (the sleep entity under Design → Look)
    # when `follow_house_night`, and this window as well or instead.
    night: NightMode = "off"
    night_start: str | None = Field(default="23:00", pattern=HHMM)
    night_end: str | None = Field(default="07:00", pattern=HHMM)
    follow_house_night: bool = True
    # The Frame's own sleep signal, instead of the house's (#105): a bedroom
    # Frame can follow the bedroom's sleep state. None follows the house's
    # when `follow_house_night`.
    night_entity: str | None = Field(default=None, max_length=255)
    night_level: int = Field(default=15, ge=1, le=100)
    # Off when nobody is in the room for this many minutes, back when somebody
    # comes in (the room's presence sensors, or `wake_on`). 0: always on.
    presence_minutes: int = Field(default=0, ge=0, le=240)
    wake_on: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("albums")
    @classmethod
    def _album_ids(cls, albums: list[str]) -> list[str]:
        import re

        for album in albums:
            if not re.fullmatch(ALBUM_ID, album):
                raise ValueError(f"{album!r} is not an album id")
        return list(dict.fromkeys(albums))

    @field_validator("leave_out")
    @classmethod
    def _people(cls, ids: list[str]) -> list[str]:
        return person_ids(ids)

    @field_validator("calendars", "wake_on")
    @classmethod
    def _entities(cls, ids: list[str]) -> list[str]:
        return validate_entity_ids(ids)

    @field_validator("weather", "night_entity")
    @classmethod
    def _weather(cls, entity_id: str | None) -> str | None:
        if not entity_id:
            return None
        return validate_entity_ids([entity_id])[0]

    @model_validator(mode="after")
    def _windows_whole(self) -> FrameSettings:
        if bool(self.dim_start) != bool(self.dim_end):
            raise ValueError("The dim window needs both a start and an end")
        if bool(self.night_start) != bool(self.night_end):
            raise ValueError("The night window needs both a start and an end")
        return self

    def in_dimmer(self, now: time) -> bool:
        """Whether `now` is inside the dimmer window (it may wrap midnight)."""
        if not (self.dim_start and self.dim_end) or self.dim_start == self.dim_end:
            return False
        at = f"{now.hour:02d}:{now.minute:02d}"
        if self.dim_start < self.dim_end:
            return self.dim_start <= at < self.dim_end
        return at >= self.dim_start or at < self.dim_end

    def lit_level(self, now: time, day: int) -> int:
        """The backlight level a lit Frame wears at `now`: `day`, or the
        dimmer window's while it is open, whichever is lower (the agent's
        policy.py `lit_level` is the same rule)."""
        return min(day, self.dim_level) if self.in_dimmer(now) else day

    def served_dimmer(self) -> dict[str, str | int | None]:
        """The window as a screen's agent is served it, beside its policy."""
        whole = bool(self.dim_start and self.dim_end)
        return {
            "dimmer_start": self.dim_start if whole else None,
            "dimmer_end": self.dim_end if whole else None,
            "dimmer_brightness": self.dim_level if whole else None,
        }


def new_frame() -> FrameSettings:
    """A Frame's settings when a screen first becomes one: photos that fit it first."""
    return FrameSettings(fit_to_screen="prefer")
