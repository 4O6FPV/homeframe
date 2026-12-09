"""Device profiles — FR-B-2.

A profile is a *named physical screen*. Because our panels are fixed, known
displays, layout is absolute placement on a device-sized grid rather than
responsive breakpoints (§6.1) — that is precisely what makes "1:1 preview =
what the panel shows" (FR-B-3) a true statement rather than an approximation.

`scale` is the readability lever, not a resolution change: a 5" 800×480 panel
and a 35" 4K panel both get sensible touch targets by stepping the typography
and spacing scale, while the canvas stays at the device's real pixels.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

PROFILE_COLLECTION = "profiles"
PROFILE_SCHEMA_VERSION = 1

Orientation = Literal["landscape", "portrait"]
DeviceClass = Literal["pi-hdmi", "phone", "tablet", "tv", "other"]


class GridSpec(BaseModel):
    """The grid widgets snap to. Gridstack serializes against these units."""

    columns: int = Field(default=24, ge=1, le=96)
    row_height: int = Field(default=40, ge=8, le=400)
    gap: int = Field(default=8, ge=0, le=64)


class SafeAreaInsets(BaseModel):
    """Notches and rounded corners on phones (§6.1)."""

    top: int = Field(default=0, ge=0, le=400)
    right: int = Field(default=0, ge=0, le=400)
    bottom: int = Field(default=0, ge=0, le=400)
    left: int = Field(default=0, ge=0, le=400)


PerformanceTier = Literal["auto", "max", "high", "standard", "low"]

# The smallest control anyone should be asked to hit, in millimeters of glass.
#
# The approved design language is explicit that this is the unit: "44px on a 15in
# 1080p panel and 44px on a 5in 800x480 are wildly different objects. The unit is
# millimeters of glass: ~9mm minimum, resolved per panel from its declared
# physical size." 9mm is also roughly where the platform guidelines land once
# their point sizes are converted at the densities they assume.
TOUCH_MIN_MM = 9.0

# What `scale` used to stand in for. A profile with no physical size keeps
# behaving exactly as before, so nothing regresses on a panel nobody has measured.
_ASSUMED_TOUCH_PX = 44.0

# Device classes where a finger is what arrives.
#
# The millimeter rule is about *touch*, and applying it to a screen nobody
# touches gets the wrong answer confidently: a 35in 4K television is about
# 126 PPI, so 9mm comes out at 45px — roughly half the size the same profile
# reaches through `scale`, on the one screen that is read from across a room. A
# television is operated by remote and by voice, and its sizes follow viewing
# distance rather than fingertips.
#
# `other` is excluded on purpose. It means nobody has said what this is, and
# shrinking an unknown screen's controls on the strength of an assumption is the
# wrong way to be wrong.
_TOUCH_CLASSES = frozenset({"pi-hdmi", "phone", "tablet"})

# Defaults by device class, used when a profile says `auto`. Deliberately
# conservative for anything unrecognized: an over-rich panel that stutters is a
# worse first impression than a plain one that does not.
_TIER_BY_CLASS: dict[str, str] = {
    "tv": "high",
    "pi-hdmi": "high",
    "tablet": "standard",
    "phone": "standard",
    "other": "standard",
}


class DeviceProfile(BaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
    name: str = Field(min_length=1, max_length=128)
    width: int = Field(ge=120, le=8192)
    height: int = Field(ge=120, le=8192)
    orientation: Orientation = "landscape"

    # The panel's diagonal, in inches, as printed on the product page.
    #
    # The one number that makes a touch target a physical size rather than a
    # count of pixels. Without it the 9mm minimum cannot be computed and `scale`
    # has to stand in for it — which on this house's desk panel meant a 2.2
    # picked by eye, giving 44 * 2.2 = 97px controls that happen to be 7.8mm on a
    # 315 PPI screen. Close, but arrived at by looking rather than by measuring,
    # and wrong by a different amount on every panel.
    #
    # Optional, because a profile nobody has measured must keep working.
    diagonal_inches: float | None = Field(default=None, gt=0, le=200)

    scale: float = Field(default=1.0, ge=0.25, le=4.0)
    grid: GridSpec = Field(default_factory=GridSpec)
    safe_area: SafeAreaInsets = Field(default_factory=SafeAreaInsets)
    device_class: DeviceClass = "other"
    # How much visual richness this hardware can afford (NFR-1).
    #
    # A Pi 5 renders frosted surfaces, ambient gradients and gauge animation at
    # 4.8% CPU and a locked 60fps — measured, not assumed. A Pi Zero on a 5"
    # screen cannot, and would drop frames on every state change. One design
    # that survives the weakest device wastes the strongest; the tier is how a
    # single dashboard renders well on both.
    #
    # `auto` resolves from `device_class` and then verifies itself at runtime:
    # the panel measures its own frame rate after mounting and steps down if
    # the hardware disagrees with the label, so a mislabelled profile degrades
    # rather than stutters.
    performance_tier: PerformanceTier = "auto"
    # The deepest priority band this screen renders — the ladder's cap, not a
    # hint (DESIGN-LANGUAGE.md: "a small panel renders band 1 only").
    #
    # Before this existed the packer simply ran out of room, so which cards a
    # small panel lost depended on packing order and card shapes — the desk lost
    # its sensors that way. A cap makes the cut a *decision*: band-3 cards on a
    # band-2 screen are dropped by rule, up front, and reported as such, instead
    # of whichever cards happened to pack last.
    max_band: int = Field(default=3, ge=1, le=3)
    schema_version: int = PROFILE_SCHEMA_VERSION

    @property
    def resolved_tier(self) -> str:
        """The starting tier, before the panel's own measurement adjusts it."""
        if self.performance_tier != "auto":
            return self.performance_tier
        return _TIER_BY_CLASS.get(self.device_class, "standard")

    @property
    def ppi(self) -> float | None:
        """Pixels per inch, or None where the panel's size is unknown.

        From the diagonal and the pixel dimensions, because those are the two
        things anyone can actually find out about a screen: the diagonal is on the
        box and the resolution is in the mode line.
        """
        if not self.diagonal_inches:
            return None
        pixel_diagonal = (self.width**2 + self.height**2) ** 0.5
        return pixel_diagonal / self.diagonal_inches

    @property
    def touch_min_px(self) -> float:
        """The smallest control this panel may draw, in its own pixels.

        Physical where the panel's size is known: 9mm of glass, whatever the
        density. A 7in 1080p panel is about 315 PPI, so 9mm is ~112px; a 15in
        1080p panel is about 147 PPI, so the same 9mm is ~52px. Those are the
        "wildly different objects" the design language is warning about, and a
        single 44px constant cannot be both.

        Falls back to the old `44px * scale` in the two cases where the physical
        answer is not the right one: a profile with no declared diagonal, and a
        screen nothing touches. See `_TOUCH_CLASSES`.
        """
        resolution = self.ppi
        if resolution is None or self.device_class not in _TOUCH_CLASSES:
            return _ASSUMED_TOUCH_PX * self.scale
        return TOUCH_MIN_MM / 25.4 * resolution

    @model_validator(mode="after")
    def _orientation_matches_dimensions(self) -> DeviceProfile:
        """Keep orientation honest.

        A profile claiming `portrait` while 1920×1080 would render a canvas
        that contradicts its own label, and the builder's device frame would
        disagree with the panel. Derive rather than trust.
        """
        implied: Orientation = "portrait" if self.height > self.width else "landscape"
        if self.orientation != implied:
            object.__setattr__(self, "orientation", implied)
        return self

    def to_record(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


# Presets required by FR-B-2. Ship-ready targets for the screens we actually
# run, plus the two phone/tablet cases for "open the dashboard on my phone".
#
# Columns follow the approved design language's ladder — wall 8, mid 5, small 3
# — not the finer 24/12-column grids these presets used to carry. The ladder's
# coarseness IS the design: at 8 columns a card can only be an eighth-multiple
# of the wall, so every seam on the board aligns with some other seam. A
# 24-column grid permits widths like 5/24 and 7/24, and the kitchen board used
# both — which is why its rows never quite read as rows.
#
# The one deliberate exception is the desk's 7in profile (in the store, not
# here): it keeps 12 columns. The ladder is keyed to viewing distance — its
# wall panels are read from meters away — and a desk panel at arm's length
# subtends the visual angle of a much larger screen, while its touch floor is
# already physical via `touch_min_px` (112px on that glass). Putting it at the
# ladder's `small` end because of its 7in diagonal would waste a 1080p panel
# the user sits next to. Recorded in DESIGN-LANGUAGE.md.
def default_profiles() -> list[DeviceProfile]:
    return [
        DeviceProfile(
            id="pi-15in-1080p",
            name='Pi 15" 1080p',
            width=1920,
            height=1080,
            scale=1.0,
            diagonal_inches=15.0,
            grid=GridSpec(columns=8, row_height=40, gap=8),
            device_class="pi-hdmi",
            max_band=3,
        ),
        DeviceProfile(
            id="small-5in",
            name='5" 800×480',
            width=800,
            height=480,
            # Bumped so 64px touch targets stay reachable on a tiny panel.
            scale=1.25,
            diagonal_inches=5.0,
            grid=GridSpec(columns=3, row_height=36, gap=6),
            device_class="pi-hdmi",
            # "A small panel renders band 1 only."
            max_band=1,
            # Explicit rather than auto: this profile exists for the small
            # panels driven by a Pi Zero, where `pi-hdmi` would otherwise
            # resolve to `high` on the strength of the display alone. The
            # display is not the thing rendering.
            performance_tier="low",
        ),
        DeviceProfile(
            id="tv-35in-4k",
            name='35" 4K',
            width=3840,
            height=2160,
            # Viewed from across the room: everything scales up.
            scale=2.0,
            diagonal_inches=35.0,
            # Not in the ladder by resolution, but squarely in it by angle: a
            # television across a room is the wall case writ large.
            grid=GridSpec(columns=8, row_height=56, gap=12),
            device_class="tv",
            max_band=3,
        ),
        DeviceProfile(
            id="iphone",
            name="iPhone",
            width=393,
            height=852,
            orientation="portrait",
            scale=1.0,
            # The ladder's portrait rung: 3 columns, bands 1-2. A phone scrolls,
            # so the cap is about focus rather than room — band 3 is wall
            # furniture, not something to thumb past.
            grid=GridSpec(columns=3, row_height=44, gap=8),
            safe_area=SafeAreaInsets(top=59, bottom=34),
            device_class="phone",
            max_band=2,
        ),
        DeviceProfile(
            id="ipad",
            name="iPad",
            width=1024,
            height=1366,
            orientation="portrait",
            scale=1.0,
            # The mid rung, held rather than hung.
            grid=GridSpec(columns=5, row_height=44, gap=8),
            device_class="tablet",
            max_band=2,
        ),
    ]
