"""The `homeframe-board/v1` format (ADMIN-UX-PLAN §8.3, §8.5): a board recipe
anybody can share, as strict JSON.

A board here is what a board template is (core/board_templates.py): which
*kinds* of tile lead, in what order, the scene words, and a few of the
window's own settings. Each tile is bound to a **role** ("the room's lights",
"a timer in the room"), never to an entity: the importer binds roles to their
own house's entities when they install it.

Everything is closed: every object forbids extra keys, nothing is coerced
(a "1" is not a 1), settings are enums, and every string is plain text with a
length cap — no markup, no URLs, no CSS, no control or direction characters.
The JSON Schema the models produce is published at
`GET /api/packages/schema/homeframe-board-v1.json`.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from homeframe.models.dashboard import MAX_TILES

KIND = "homeframe-board"
PACKAGE_KIND = "homeframe-package"
CURRENT_VERSION = 1
#: The first Homeframe that reads `homeframe-board/v1`.
FORMAT_FLOOR = "0.1.0"
#: The first Homeframe that reads a board's arrangement (`Layout.arrange`, #149).
#: A file that carries one asks for it, so an older install says "needs a newer
#: Homeframe" and not that the file can't be read. 0.3.1 and 0.3.2 wrote such
#: files with the format's floor; they read as before, a floor is never required.
ARRANGE_FLOOR = "0.3.1"
#: A tablet's own arrangement (`shapes.tablet`, #240) is read from the release
#: after 0.3.4. Such a file still asks for ARRANGE_FLOOR: stamp it with that
#: release's number once it has one (as #200 did for the arrangement itself),
#: or an install running this tree could not read back its own file.

#: Tile kinds a board can lead with: a candidate key's part before the colon
#: (core/window_plan.py). Anything else is a widget a newer Homeframe has.
WIDGETS: dict[str, str] = {
    "lights": "The room's lights",
    "blinds": "The room's blinds",
    "garage": "A garage door",
    "speaker": "The room's speaker",
    "tv": "The room's TV",
    "climate": "The heating",
    "fan": "A fan in the room",
    "timer": "A timer in the room",
    "camera": "A camera",
}

#: Scene words a board can offer (matched against a room's scene names on
#: install). A closed list: a scene the household named ("Emma's story time")
#: is theirs, not the board's.
SCENE_WORDS = (
    "bright",
    "energize",
    "concentrate",
    "focus",
    "relax",
    "read",
    "dimmed",
    "nightlight",
    "cooking",
    "dinner",
    "morning",
    "evening",
    "movie",
    "party",
    "sleep",
    "wake",
    "calm",
    "warm",
    "cool",
)

DEVICE_CLASSES = ("wall", "tablet", "phone", "tv", "eink")
MENU_ENTRIES = ("recipes", "meals", "shopping", "chores")

#: Tiles one shared board may show a second time (models/dashboard.py MAX_TILE_COPIES).
MAX_COPIES = 8
MAX_SCENES = 6
MAX_PREVIEWS = 3

_WORD = r"^[a-z][a-z0-9_]{0,23}$"
_HHMM = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"
_SEMVER = r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$"

# What plain text may not contain. Markup and style first, then anything that
# loads from elsewhere. Rendered as text it would be harmless, but a board
# named "<script>" is a board somebody meant to hurt somebody with.
_FORBIDDEN = re.compile(
    r"[<>]"
    r"|[a-z][a-z0-9+.-]*:\/\/"
    r"|\bwww\."
    r"|\b(?:javascript|vbscript|data|file|blob)\s*:"
    r"|\burl\s*\("
    r"|\bexpression\s*\("
    r"|@import",
    re.IGNORECASE,
)
# Bidirectional overrides and isolates: they make text read differently from
# what it is ("exe.txt" shown as "txt.exe").
_BIDI = re.compile("[‎‏‪-‮⁦-⁩]")


# Letters that draw nothing (Hangul fillers, the blank Braille cell).
_FILLERS = frozenset("\u115f\u1160\u3164\uffa0\u2800")


def clean_text(value: str) -> str:
    """Plain text or a ValueError saying why not."""
    value = unicodedata.normalize("NFC", value).strip()
    if any(
        unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co") and ch not in ("‍",) for ch in value
    ):
        raise ValueError("has control or invisible characters")
    if _BIDI.search(value):
        raise ValueError("has text-direction characters")
    if any(unicodedata.category(ch) in ("Zl", "Zp") or ch in _FILLERS for ch in value):
        raise ValueError("has line breaks or invisible characters")
    if value and not any(unicodedata.category(ch)[0] in ("L", "N") for ch in value):
        raise ValueError("has no letters or numbers")
    marks = sum(1 for ch in value if unicodedata.category(ch).startswith("M"))
    if marks > max(4, len(value) // 2):
        raise ValueError("has too many accent marks")
    if _FORBIDDEN.search(value):
        raise ValueError(
            "looks like markup, a style or a web address; only plain words are allowed"
        )
    return value


def _text(max_length: int, min_length: int = 0) -> Any:
    def check(value: str) -> str:
        value = clean_text(value)
        if len(value) < min_length:
            raise ValueError("is empty")
        if len(value) > max_length:
            raise ValueError(f"is longer than {max_length} characters")
        return value

    return Annotated[str, AfterValidator(check)]


Name = _text(60, 1)
Description = _text(300)
Author = _text(60)
Describe = _text(80, 1)
Word = Annotated[str, Field(pattern=_WORD)]


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Role(_Closed):
    describe: Describe  # type: ignore[valid-type]
    optional: bool = True


class Tile(_Closed):
    widget: Word
    bind: Word


class Window(_Closed):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, title="Window")
    start: Annotated[str, Field(pattern=_HHMM, alias="from")]
    until: Annotated[str, Field(pattern=_HHMM)]


class Settings(_Closed):
    """The window's own settings a board may carry (frontend pages/window.js)."""

    rest: Literal["dark", "photo", "clock"] | None = None
    glance: Literal["full"] | None = None
    face: Literal["bedside"] | None = None
    menu_hide: Annotated[
        list[Literal["recipes", "meals", "shopping", "chores"]], Field(max_length=4)
    ] = []
    morning: Window | None = None

    def as_window(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key in ("rest", "glance", "face"):
            if getattr(self, key) is not None:
                out[key] = getattr(self, key)
        if self.menu_hide:
            out["menu_hide"] = list(dict.fromkeys(self.menu_hide))
        if self.morning is not None:
            out["morning"] = {"from": self.morning.start, "until": self.morning.until}
        return out


class SharedTile(_Closed):
    """One tile's place in a shared arrangement (#149): how it sits, never what
    it watches. A rule here is a time of day; a rule that reads one of the
    sharer's own things (a light, a person) stays home."""

    size: Literal["s", "m", "l"] | None = None
    pinned: bool = False
    hidden: bool = False
    after: Annotated[str, Field(pattern=_HHMM)] | None = None
    before: Annotated[str, Field(pattern=_HHMM)] | None = None


class SharedLayer(_Closed):
    """One arrangement of a shared board's tiles, by role (`roles`), not by the
    sharer's tile keys. A copy (a tile shown twice) is a name of its own that
    points at a role; it has the place, size, pin and time of day of its own."""

    order: Annotated[list[Word], Field(max_length=2 * MAX_TILES)] = []
    tiles: Annotated[dict[Word, SharedTile], Field(max_length=2 * MAX_TILES)] = {}
    copies: Annotated[dict[Word, Word], Field(max_length=MAX_COPIES)] = {}

    def names(self) -> set[str]:
        return {*self.order, *self.tiles, *self.copies}


class SharedArrange(SharedLayer):
    """A shared board's arrangement: its own layer, and a phone's, a tablet's
    or a TV's own in place of it (core/arrange.py `resolve`)."""

    shapes: dict[Literal["phone", "tablet", "tv"], SharedLayer] = {}


class Layout(_Closed):
    tiles: Annotated[list[Tile], Field(min_length=1, max_length=MAX_TILES)]
    scenes: Annotated[list[Literal[SCENE_WORDS]], Field(max_length=MAX_SCENES)] = []  # type: ignore[valid-type]
    settings: Settings = Settings()
    #: The sleep entity's states that mean night here (a bedroom: from drowsy on).
    night_states: Annotated[list[Literal["drowsy", "asleep"]], Field(max_length=2)] = []
    #: How the tiles sit (#149): sizes, order, pins, hidden tiles, tiles shown
    #: twice, and times of day; one layer per screen shape, in place of the board's.
    arrange: SharedArrange | None = None


class BoardDoc(_Closed):
    """One shareable board (`homeframe-board`, format version 1)."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        title="homeframe-board/v1",
        json_schema_extra={"$id": "homeframe-board-v1.json"},
    )

    kind: Literal["homeframe-board"]
    version: Literal[1]
    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,31}$")]
    name: Name  # type: ignore[valid-type]
    description: Description = ""  # type: ignore[valid-type]
    author: Author = ""  # type: ignore[valid-type]
    license: Annotated[str, Field(pattern=r"^[A-Za-z0-9.+-]{1,40}$")] = "CC0-1.0"
    #: This board's own release, kept by an install (its origin and version).
    release: Annotated[str, Field(pattern=_SEMVER)] = "1.0.0"
    min_homeframe: Annotated[str, Field(pattern=_SEMVER)] = "0.1.0"
    device_classes: Annotated[list[Literal[DEVICE_CLASSES]], Field(max_length=5)] = []  # type: ignore[valid-type]
    roles: Annotated[dict[Word, Role], Field(min_length=1, max_length=MAX_TILES)]
    layout: Layout
    #: Preview pictures inside the package (`assets/<name>`), shown in the gallery.
    previews: Annotated[
        list[
            Annotated[str, Field(pattern=r"^assets/[a-z0-9][a-z0-9_-]{0,40}\.(png|jpg|jpeg|webp)$")]
        ],
        Field(max_length=MAX_PREVIEWS),
    ] = []

    @model_validator(mode="after")
    def _bound(self) -> BoardDoc:
        used: list[str] = []
        for tile in self.layout.tiles:
            if tile.bind not in self.roles:
                raise ValueError(
                    f"layout.tiles: a tile is bound to {tile.bind!r}, which is not one of its roles"
                )
            if tile.bind in used:
                raise ValueError(f"layout.tiles: two tiles are bound to {tile.bind!r}")
            used.append(tile.bind)
        spare = [role for role in self.roles if role not in used]
        if spare:
            raise ValueError(f"roles: {', '.join(spare)} is bound to no tile")
        shared = self.layout.arrange
        for layer in (shared, *(shared.shapes.values() if shared else ())):
            if layer is None:
                continue
            for copy, role in layer.copies.items():
                if role not in self.roles or copy in self.roles:
                    raise ValueError(f"layout.arrange: {copy!r} is not a copy of one of the roles")
            unknown = layer.names() - set(self.roles) - set(layer.copies)
            if unknown:
                raise ValueError(f"layout.arrange: {sorted(unknown)[0]!r} is not one of the roles")
        return self

    def unknown_widgets(self) -> list[str]:
        return [tile.widget for tile in self.layout.tiles if tile.widget not in WIDGETS]


class ManifestFile(_Closed):
    path: Annotated[str, Field(max_length=64)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    size: Annotated[int, Field(ge=0, le=5 * 1024 * 1024)]
    license: Annotated[str, Field(pattern=r"^[A-Za-z0-9.+-]{1,40}$")] | None = None
    credit: Author | None = None  # type: ignore[valid-type]


class Manifest(_Closed):
    """manifest.json in a zipped package: what is in it, with each file's sha256."""

    kind: Literal["homeframe-package"]
    version: Literal[1]
    contains: Literal["homeframe-board", "homeframe-theme"]
    files: Annotated[list[ManifestFile], Field(min_length=1, max_length=24)]


def json_schema() -> dict[str, Any]:
    """The published JSON Schema for `homeframe-board/v1`."""
    return BoardDoc.model_json_schema(by_alias=True)
