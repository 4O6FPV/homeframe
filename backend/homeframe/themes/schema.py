"""`homeframe-theme/v1`: the theme file, strict (ADMIN-UX-PLAN §8.2, §16.4).

Every field is a token value or one choice from a closed set. Colors are
OKLCH strings only; there is no field that can carry CSS, a URL or markup.
`extra="forbid"` everywhere: an unknown key is an error, not ignored, so a
package cannot smuggle anything past the schema. The published JSON Schema is
generated from these models (`json_schema()`), and a test keeps the copy in
docs/schema/ in step.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from homeframe.themes.color import ColorError, parse

SCHEMA_URL = "https://homeframe.dev/schema/homeframe-theme/v1.json"
KIND = "homeframe-theme"
VERSION = 1

#: The bundled faces a theme may name (frontend/runtime/fonts). Closed: an
#: imported font would arrive as a licensed asset, which v1 does not take.
FONTS = (
    "plus-jakarta-sans",
    "geist",
    "geist-mono",
    "newsreader",
    "atkinson-hyperlegible-next",
    "fredoka",
    "cormorant-garamond",
)
FontId = Literal[
    "plus-jakarta-sans",
    "geist",
    "geist-mono",
    "newsreader",
    "atkinson-hyperlegible-next",
    "fredoka",
    "cormorant-garamond",
]

STAGES = ("day", "evening", "night", "resting")
SEASONS = ("winter", "spring", "summer", "autumn")
HUES = ("light", "cover", "presence", "camera", "climate", "media")

_CONTROL = re.compile(r"[\x00-\x1f\x7f<>]")


def _color(value: str) -> str:
    try:
        parse(value)
    except ColorError as exc:
        raise ValueError(str(exc)) from None
    return value.strip()


Color = Annotated[str, Field(max_length=48), AfterValidator(_color)]


def _text(value: str) -> str:
    if _CONTROL.search(value):
        raise ValueError("text may not contain control characters or angle brackets")
    if re.search(r"(?i)\b(?:https?|javascript|data):", value):
        raise ValueError("text may not contain a URL")
    return value.strip()


def Text(n: int):  # noqa: N802 - a type factory
    return Annotated[str, Field(max_length=n), AfterValidator(_text)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=False)


class Hues(_Strict):
    """The six domain colors (a light, a blind, a person, a camera, the
    climate, a speaker), told apart before any label is read."""

    light: Color
    cover: Color
    presence: Color
    camera: Color
    climate: Color
    media: Color


class Stage(_Strict):
    """One stage's palette. The first nine are required; the rest are derived
    from paper, card and ink when absent (derive.py), so a theme cannot break
    the scale by omission."""

    paper: Color
    card: Color
    ink: Color
    dim: Color
    accent: Color
    on_accent: Color
    accent_text: Color | None = None
    alert: Color
    ok: Color
    hues: Hues
    # optional, derived when absent
    on_alert: Color | None = None
    #: Ink drawn over a photograph or a camera frame, on the photo scrim (a
    #: recipe's title, a camera's name, the Frame's corner). Light in every
    #: stage: the scrim is dark whatever the theme. Derived when absent.
    on_photo: Color | None = None
    paper_2: Color | None = None
    card_2: Color | None = None
    card_raised: Color | None = None
    border: Color | None = None
    rule: Color | None = None
    # world-specific grounds (only read by the variant that uses them)
    band: Color | None = None
    band_ink: Color | None = None
    field_1: Color | None = None
    field_2: Color | None = None
    art_1: Color | None = None
    art_2: Color | None = None
    art_3: Color | None = None
    photo_tint: Color | None = None


class StagePatch(_Strict):
    """A season's change to a stage: any subset of a stage's colors."""

    paper: Color | None = None
    card: Color | None = None
    ink: Color | None = None
    dim: Color | None = None
    accent: Color | None = None
    on_accent: Color | None = None
    accent_text: Color | None = None
    alert: Color | None = None
    ok: Color | None = None
    on_photo: Color | None = None
    hues: Hues | None = None
    band: Color | None = None
    band_ink: Color | None = None
    field_1: Color | None = None
    field_2: Color | None = None
    art_1: Color | None = None
    art_2: Color | None = None
    art_3: Color | None = None


class Stages(_Strict):
    day: Stage
    evening: Stage
    night: Stage
    resting: Stage


class Season(_Strict):
    name: Text(40)  # type: ignore[valid-type]
    stages: dict[Literal["day", "evening", "night", "resting"], StagePatch] = Field(
        default_factory=dict
    )


class Seasons(_Strict):
    winter: Season
    spring: Season
    summer: Season
    autumn: Season


class TypeTokens(_Strict):
    body: FontId = "plus-jakarta-sans"
    display: FontId = "plus-jakarta-sans"
    display_weight: int = Field(default=600, ge=100, le=900)
    display_tracking: float = Field(default=-0.03, ge=-0.1, le=0.05)
    body_weight: int = Field(default=400, ge=300, le=600)


class Radius(_Strict):
    #: The tile radius in px at scale 1.
    tile: float = Field(default=16, ge=0, le=32)
    #: An explicit ladder [stage, tile, small, row, chip]; derived from `tile`
    #: when absent (1.125, 1, .875, .75, .625).
    ladder: list[Annotated[float, Field(ge=0, le=40)]] | None = Field(
        default=None, min_length=5, max_length=5
    )


class Switches(_Strict):
    """The five token switches (lead decision 2): small, numeric or binary
    choices that are not structural variants but change every tile."""

    #: How much of a tile's domain hue tints its ground, in percent.
    tile_tint: float = Field(default=0, ge=0, le=40)
    #: The width of an outline (outlined chrome, framed faces), in px.
    border_width: float = Field(default=1, ge=0, le=4)
    #: Multiplies the type ladder (Clear is 1.15).
    type_scale: float = Field(default=1, ge=0.85, le=1.5)
    #: What color a tile's value is set in: its hue, the dim ink, or the ink.
    value_text: Literal["hue", "dim", "ink"] = "ink"
    #: Whether an icon sits on a disc.
    icon_disc: bool = True


class Tokens(_Strict):
    type: TypeTokens = Field(default_factory=TypeTokens)
    density: Literal["compact", "comfortable", "spacious"] = "comfortable"
    radius: Radius = Field(default_factory=Radius)
    motion: Literal["calm", "snappy", "minimal"] = "calm"
    switches: Switches = Field(default_factory=Switches)
    stages: Stages
    #: The night face's ink (its clock and words) when it is not the night
    #: stage's text: a house's own night ink, kept from before themes.
    night_ink: Color | None = None
    seasons: Seasons | None = None


class Variants(_Strict):
    """One choice on each closed axis (§16.4). Each is implemented once in the
    runtime (runtime/css/themes/variants.css)."""

    chrome: Literal["flat", "outlined", "raised", "glass", "paper", "borderless"] = "outlined"
    surface: Literal["solid", "gradient", "texture", "photo", "ambient"] = "solid"
    art: Literal["none", "bloom", "horizon"] = "none"
    icons: Literal["line", "filled", "duotone"] = "line"
    icon_weight: Literal["light", "regular", "bold"] = "regular"
    clock: Literal["numeric", "editorial", "analog", "instrument", "minimal"] = "numeric"
    viz: Literal["bars", "rings", "numeric", "dials"] = "bars"
    sparklines: bool = False
    status: Literal["pill", "dot", "underline", "field"] = "pill"
    night_face: Literal["dimmed", "clock", "photo", "ambient"] = "dimmed"
    night_framed: bool = False
    rest_face: Literal["dimmed", "clock", "photo", "ambient"] = "clock"
    layout: Literal["grid", "hero", "dense", "shelf", "roomy"] = "grid"
    #: How a window board (the photo board the walls and phones run) is drawn:
    #: over its own pictures (frosted tiles, ink for photographs: today's
    #: window), or on the theme's own surface, chrome and layout.
    window: Literal["photos", "theme"] = "theme"
    #: The window board's sheets, menus and overlays: in the theme's palette,
    #: or in the window's own neutral glass (the look from before themes).
    sheets: Literal["theme", "window"] = "theme"
    #: What the TVs wear: the theme (its colors, faces, focus and motion), or
    #: the TV app's own look (the look from before themes: its own accent and
    #: focus ring, its own typeface and menus).
    tv_look: Literal["theme", "app"] = "theme"


class TvAdapt(_Strict):
    type_scale: float = Field(default=1.25, ge=1, le=1.6)
    density: Literal["compact", "comfortable", "spacious"] = "spacious"
    layout: Literal["grid", "hero", "dense", "shelf", "roomy"] | None = None
    focus_ring: float = Field(default=3, ge=2, le=6)


class PhoneAdapt(_Strict):
    columns: int = Field(default=2, ge=1, le=2)
    layout: Literal["grid", "hero", "dense", "shelf", "roomy"] | None = None


class EinkAdapt(_Strict):
    greys: Literal[2, 4, 16] = 4


class Devices(_Strict):
    tv: TvAdapt = Field(default_factory=TvAdapt)
    phone: PhoneAdapt = Field(default_factory=PhoneAdapt)
    eink: EinkAdapt = Field(default_factory=EinkAdapt)


class Notes(_Strict):
    """Words for the gallery, never shown on a screen."""

    line: Text(200) = ""  # type: ignore[valid-type]
    signature: Text(400) = ""  # type: ignore[valid-type]
    tv: Text(200) = ""  # type: ignore[valid-type]
    phone: Text(200) = ""  # type: ignore[valid-type]
    low: Text(200) = ""  # type: ignore[valid-type]


#: Bundled pictures a theme may lean on (frontend/runtime/themes/). Closed.
PHOTOS = ("cinema-dusk",)


class Theme(_Strict):
    schema_: str | None = Field(default=None, alias="$schema")
    kind: Literal["homeframe-theme"] = KIND
    version: Literal[1] = VERSION
    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,47}$")]
    name: Text(60)  # type: ignore[valid-type]
    description: Text(300) = ""  # type: ignore[valid-type]
    author: Text(80) = ""  # type: ignore[valid-type]
    license: Literal["CC0-1.0", "CC-BY-4.0", "CC-BY-SA-4.0", "MIT", "OFL-1.1", "proprietary"] = (
        "CC-BY-4.0"
    )
    min_homeframe: Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$")] = "1.0.0"
    tokens: Tokens
    variants: Variants = Field(default_factory=Variants)
    devices: Devices = Field(default_factory=Devices)
    photo: Literal["cinema-dusk"] | None = None
    notes: Notes = Field(default_factory=Notes)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @field_validator("schema_")
    @classmethod
    def _schema(cls, value: str | None) -> str | None:
        if value is not None and value != SCHEMA_URL:
            raise ValueError(f"$schema must be {SCHEMA_URL}")
        return value

    def dump(self) -> dict:
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)


def json_schema() -> dict:
    schema = Theme.model_json_schema(by_alias=True)
    schema["$id"] = SCHEMA_URL
    schema["title"] = "homeframe-theme/v1"
    return schema
