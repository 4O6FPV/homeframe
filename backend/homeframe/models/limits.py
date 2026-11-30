"""How far a cover is allowed to travel.

Your Big Main Window sits at 83% and calls itself open. Drive it to 100 and it
is not more open, it is wrong — and "open all" on a group did exactly that,
because `cover.open_cover` takes no argument and means *fully*.

So a cover can be given a range, and the panel never asks for a position outside
it. Two things make this worth doing properly rather than as a slider minimum:

**`open_cover` has to stop being used.** A service that means "all the way"
cannot honour a limit, so where a limit exists the panel sends
`set_cover_position` at the maximum instead. This is the part that would be
silently missed by clamping only the sliders — the buttons are how most people
open a blind.

**The range is also the scale.** A blind limited to 20–83 is not a blind showing
20–83% of a 0–100 track: dragging it to the top should mean *its* top. So the
panel maps the visible 0–100 onto the allowed range, which means the number on
the card is the number you set, and a card at 100% is a blind at 83.

A global default with per-cover overrides, because most houses have one answer
for every blind and one blind that disagrees.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

LIMITS_COLLECTION = "config"
LIMITS_RECORD_ID = "cover_limits"
LIMITS_SCHEMA_VERSION = 1


class PositionRange(BaseModel):
    """The travel a cover is allowed, as Home Assistant positions."""

    min: int = Field(default=0, ge=0, le=100)
    max: int = Field(default=100, ge=0, le=100)

    @model_validator(mode="after")
    def _ordered(self) -> PositionRange:
        # Swapped rather than refused. A range entered backwards is a typo with
        # an obvious intent, and rejecting it means an error message where a
        # working blind would do.
        if self.min > self.max:
            # Both reads before either write: assigning `min` first and then
            # reading it back for `max` collapses the range to a single value,
            # which is a pinned blind rather than a swapped one.
            low, high = self.max, self.min
            object.__setattr__(self, "min", low)
            object.__setattr__(self, "max", high)
        return self

    @property
    def limited(self) -> bool:
        return self.min > 0 or self.max < 100

    def clamp(self, position: float) -> int:
        return int(round(min(self.max, max(self.min, position))))

    def from_visible(self, percent: float) -> int:
        """0-100 as the panel shows it → a real Home Assistant position.

        The visible scale is the allowed range stretched over the whole track,
        so dragging a card to the top means *this* blind's top.
        """
        fraction = min(100.0, max(0.0, percent)) / 100.0
        return int(round(self.min + fraction * (self.max - self.min)))

    def to_visible(self, position: float | None) -> int | None:
        """A real position → what the card should show."""
        if position is None:
            return None
        span = self.max - self.min
        if span <= 0:
            return 100 if position >= self.max else 0
        fraction = (min(self.max, max(self.min, position)) - self.min) / span
        return int(round(fraction * 100))


class CoverLimits(BaseModel):
    """One default, and the covers that disagree with it."""

    id: str = LIMITS_RECORD_ID
    default: PositionRange = Field(default_factory=PositionRange)
    per_entity: dict[str, PositionRange] = Field(default_factory=dict)
    schema_version: int = LIMITS_SCHEMA_VERSION

    def for_entity(self, entity_id: str) -> PositionRange:
        return self.per_entity.get(entity_id, self.default)

    @property
    def any_limits(self) -> bool:
        return self.default.limited or any(r.limited for r in self.per_entity.values())
