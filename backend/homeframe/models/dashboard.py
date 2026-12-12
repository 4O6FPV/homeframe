"""Dashboards, pages, and widget instances — FR-B-5/6, FR-W-5/6.

Draft/publish is modeled as *two separate stored documents* rather than a flag
on one (FR-B-6: "editing a draft does not change what panels show until
Publish"). The runtime reads only from the published collection and has no code
path to a draft, so a half-finished layout physically cannot reach a panel —
that guarantee is structural rather than a condition someone must remember to
check. Publishing copies draft → published and appends a version snapshot,
which is what makes rollback a copy rather than an undo log.

`collect_entity_ids` is the other load-bearing piece here: it is what lets the
panel WebSocket subscribe to exactly the dashboard's entities and never all
2,199 (FR-HA-6). It walks config, actions, and visibility rules, so an entity
referenced only by a tap action still gets subscribed.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

DASHBOARD_COLLECTION = "dashboards"
PUBLISHED_COLLECTION = "dashboards_published"
VERSIONS_COLLECTION = "dashboard_versions"
DASHBOARD_SCHEMA_VERSION = 1

ID_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$"

# HA entity ids are `domain.object_id`, both lowercase snake. Validating this
# means a malformed reference is rejected at save time rather than becoming a
# mystery blank widget on a panel.
ENTITY_ID_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z0-9_]+$")

DashboardType = Literal["standard", "screensaver", "floorplan"]
ActionType = Literal["toggle", "more-info", "call-service", "navigate", "url", "none"]
BackgroundKind = Literal["solid", "gradient", "image", "camera", "album"]
NightMode = Literal["auto", "day", "night"]

# Presence rules match `person.*` entities only. Anything else — a
# device_tracker, a group — is refused at save time, because a selector that
# silently never matches is a board that silently never switches.
PERSON_ENTITY_PATTERN = r"^person\.[a-z0-9_]+$"
CALENDAR_ENTITY_PATTERN = r"^calendar\.[a-z0-9_]+$"

# The household shapes a rule can name without naming people. "one home, both
# home, both away" from the task, generalized to any household size.
HouseholdShape = Literal["anyone_home", "nobody_home", "everyone_home"]
# The coarse network signal for a phone that is not signed in (and available to
# any rule): inside the trusted LAN CIDR, or not.
NetworkSide = Literal["local", "remote"]

# The three the design language names. "evening" is the dark, full-content one —
# the palette people call "dark mode"; "night" is the different, limited screen.
Phase = Literal["day", "evening", "night"]

# Bounds exist so a malformed or hostile document cannot produce a
# multi-gigabyte render pass ("huge values", "deep nesting").
MAX_WIDGETS_PER_PAGE = 500
MAX_PAGES = 50


def utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


class ActionConfig(BaseModel):
    """One of tap / hold / double_tap (§5.3, FR-W-5)."""

    action: ActionType = "none"
    entity_id: str | None = None
    service: str | None = Field(default=None, max_length=128)
    service_data: dict[str, Any] = Field(default_factory=dict)
    target: dict[str, Any] = Field(default_factory=dict)
    navigation_path: str | None = Field(default=None, max_length=512)
    url: str | None = Field(default=None, max_length=2048)
    # Risky actions (unlock, garage, alarm) — FR-W-5, FR-SEC-5.
    confirm: bool = False
    confirm_text: str | None = Field(default=None, max_length=256)
    # Server-verified PIN (FR-SEC-5). The PIN itself is never stored here.
    require_pin: bool = False

    @field_validator("entity_id")
    @classmethod
    def _valid_entity(cls, value: str | None) -> str | None:
        if value is not None and not ENTITY_ID_RE.match(value):
            raise ValueError(f"Invalid entity_id: {value!r}")
        return value


class WidgetActions(BaseModel):
    """Explicit gesture overrides — `None` means "the widget decides".

    These used to default to toggle / more-info / none, which looks harmless
    and quietly removed a distinction the runtime depends on: a widget cannot
    tell an operator who *chose* more-info-on-hold from one who said nothing.
    The light tile wants hold to open its dimmer, and could never do it,
    because every dashboard that reached a panel carried an explicit
    more-info it had never been asked for.

    The runtime still falls back to the same three defaults when an action is
    absent — see `wireActions` — so nothing behaves differently except the
    widgets that have an opinion.
    """

    tap: ActionConfig | None = None
    hold: ActionConfig | None = None
    double_tap: ActionConfig | None = None


class VisibilityCondition(BaseModel):
    """Conditional visibility by entity state — FR-W-6."""

    entity_id: str
    # `state` matches exactly; `state_not` is the negation. Both optional so a
    # condition can also just mean "entity exists and is not unavailable".
    state: str | None = Field(default=None, max_length=256)
    state_not: str | None = Field(default=None, max_length=256)
    attribute: str | None = Field(default=None, max_length=128)

    @field_validator("entity_id")
    @classmethod
    def _valid_entity(cls, value: str) -> str:
        if not ENTITY_ID_RE.match(value):
            raise ValueError(f"Invalid entity_id: {value!r}")
        return value


class GridPlacement(BaseModel):
    """One card's cell on a grid page, for a phase that rearranges."""

    x: int = Field(ge=0, le=1000)
    y: int = Field(ge=0, le=10000)
    w: int = Field(ge=1, le=1000)
    h: int = Field(ge=1, le=1000)


class GridSize(BaseModel):
    """The grid a phase is authored against, when it differs from the page's."""

    columns: int = Field(ge=1, le=64)
    rows: int = Field(ge=1, le=64)


class WidgetInstance(BaseModel):
    """A placed widget (`WidgetInstance`).

    `config` is intentionally free-form: each widget type validates its own
    shape against its `configSchema` (§5.3), and hard-coding every widget's
    fields here would mean core changes for every new widget, which FR-W-16
    (the plugin SDK) explicitly forbids.
    """

    id: str = Field(pattern=ID_PATTERN)
    type: str = Field(min_length=1, max_length=64)
    # Position, for a page laid out by hand. On an `auto` page these are what
    # the engine computed last, kept so a dashboard can be switched back to
    # `fixed` without losing its arrangement.
    x: int = Field(ge=0, le=1000)
    y: int = Field(ge=0, le=10000)
    w: int = Field(ge=1, le=1000)
    h: int = Field(ge=1, le=1000)
    z: int = Field(default=0, ge=-1000, le=1000)
    # --- what an `auto` page uses instead ---------------------------------
    #
    # How much this card matters, and the smallest shape it still works in.
    # Together they are the entire input to the layout engine: the panel packs
    # by band into whatever grid its own profile gives it, so one definition
    # renders on a 5-inch panel and a 15-inch one without being re-authored.
    #
    # Band 2 by default — "normal". A dashboard where everything is band 1 has
    # said nothing, and the first thing an author does is demote, not promote.
    priority: int = Field(default=2, ge=1, le=3)
    # Below this the card cannot do its job: a camera in one cell is not a
    # small camera, it is a gray square. Defaults to the widget's own minimum
    # when the author has not said.
    min_w: int | None = Field(default=None, ge=1, le=1000)
    min_h: int | None = Field(default=None, ge=1, le=1000)
    # Which of the board's phases this card appears in.
    #
    # This is what makes the 2am screen configurable rather than a second layout
    # somebody has to keep in step. The design language asks for "only the handful
    # of controls anybody touches at 2am — plus whatever is wrong", and the user
    # added the part that matters: it has to be *actionable*. Somebody who wakes at
    # 2am wants the volume, the TV and a way to reach a camera, not a read-only
    # summary.
    #
    # So the night screen is the same board with almost everything hidden. Mark the
    # three or four cards that earn their place at 2am and they *are* the night
    # screen; everything else stands down. One layout, no drift, and the choice is
    # per card in the builder rather than a special page type.
    #
    # `None` means "every phase except night" — a card nobody has thought about
    # should not appear on a screen whose whole point is that it is nearly empty. A
    # board that never enables `night` is unaffected either way.
    phases: list[Phase] | None = None
    # Where this card sits in a phase that rearranges rather than merely hides.
    #
    # Hiding is enough on an `auto` page: the packer closes the gaps and the
    # night screen is what is left. On a `grid` page it is not, because a grid
    # page places exactly what it was authored with — so a night screen built by
    # hiding nine of twelve cards would be three cards marooned in their daytime
    # cells with holes where the others were.
    #
    # The night face is authored as its own small arrangement (the
    # bedroom's is four columns by five rows), which is the honest description:
    # at 2am this is a different screen that happens to be made of the same
    # cards. Keyed by phase, so `{"night": {"x": 0, "y": 2, "w": 2, "h": 2}}`
    # says where this card goes when the room is dark and nothing else changes.
    phase_layout: dict[str, GridPlacement] | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    actions: WidgetActions = Field(default_factory=WidgetActions)
    visibility: list[VisibilityCondition] = Field(default_factory=list)


class Page(BaseModel):
    """A tab within a dashboard — FR-W-15 (Tab/Page)."""

    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    # `fixed` places widgets where the author put them; `auto` ranks them and
    # lets each panel pack what fits.
    #
    # Opt-in, and defaulting to `fixed`, because every dashboard that exists
    # was authored by hand against one screen. Flipping the default would
    # silently rearrange somebody's wall overnight, which is a worse first
    # impression than a feature they have to switch on.
    #
    # `grid` is the third, and it is what the v2 boards are authored in.
    # It places widgets exactly where the author put
    # them, like `fixed` — but against a grid the *page* declares rather than the
    # profile's pixel row height, and its rows divide the screen instead of
    # measuring it.
    #
    # The distinction is not cosmetic. `fixed` means "these cards sit at these
    # pixel offsets"; the legacy kitchen board had section headers at rows 1, 7
    # and 13 and reinterpreting those rows as fractions once tore the headings
    # away from their cards on a live wall. `grid` means "this tab is 8 columns
    # by 8 rows and the cards fill it" — the proportion is the authored thing, so
    # the same board is correct on any panel of that shape and the fit is a
    # property of the layout rather than arithmetic somebody did once.
    layout: Literal["fixed", "auto", "grid"] = "fixed"
    # The grid a `grid` page is authored against. `None` falls back to the
    # profile's own column count, which is right whenever the tab agrees with
    # the device (the kitchen's 8-column Home page on an 8-column panel) and
    # wrong for the tabs that deliberately differ — the same board's Cameras
    # tab wants six columns of camera, not eight.
    #
    # Rows are declared for the same reason and matter more: they are what
    # "cells used == cells available, no holes" is measured against, and they
    # are what lets a six-row House tab and an eight-row Home tab both fill the
    # same screen exactly.
    grid_columns: int | None = Field(default=None, ge=1, le=64)
    grid_rows: int | None = Field(default=None, ge=1, le=64)
    # The grid a rearranging phase uses instead. The bedroom's night screen is
    # four columns by five rows where its day board is eight by seven — not a
    # subset of the same grid but a smaller one, because at 2am the handful of
    # controls that earn their place should be large enough to hit in the dark.
    phase_grid: dict[str, GridSize] | None = None
    icon: str | None = Field(default=None, max_length=128)
    widgets: list[WidgetInstance] = Field(default_factory=list, max_length=MAX_WIDGETS_PER_PAGE)

    @model_validator(mode="after")
    def _grid_pages_declare_their_grid(self) -> Page:
        # A `grid` page with no row count cannot be checked for holes and cannot
        # size its rows, so it would silently fall back to behaving like `fixed`
        # — the failure mode this whole layout exists to remove. Refuse it at
        # the door rather than rendering something nobody authored.
        if self.layout == "grid" and self.grid_rows is None:
            raise ValueError("a 'grid' page must declare grid_rows")
        return self

    @field_validator("widgets")
    @classmethod
    def _unique_widget_ids(cls, widgets: list[WidgetInstance]) -> list[WidgetInstance]:
        # Duplicate ids would make the entity→widget registry ambiguous, so a
        # state change would update the wrong element (duplicate ids).
        seen = set()
        for widget in widgets:
            if widget.id in seen:
                raise ValueError(f"Duplicate widget id: {widget.id!r}")
            seen.add(widget.id)
        return widgets


class Background(BaseModel):
    """Per-dashboard background — FR-B-7."""

    kind: BackgroundKind = "solid"
    value: str = Field(default="", max_length=2048)
    blur: int = Field(default=0, ge=0, le=100)
    dim: int = Field(default=0, ge=0, le=100)
    # `album` only: how often the photo changes, in minutes; 0 keeps one photo.
    # None follows the screen's screensaver pace (core/screensavers.board_for_wall),
    # else a quarter hour (runtime/backgrounds.js) — what every board did before.
    rotate_minutes: int | None = Field(default=None, ge=0, le=1440)
    night_variant: Background | None = None


class NightButton(BaseModel):
    """One outlined control on the night face.

    Carries a full action rather than just an entity, so the confirmation and
    PIN that guard a lock still apply — a shortcut here would be a way to
    unlock a door from a screensaver without one.
    """

    label: str = Field(min_length=1, max_length=24)
    entity_id: str = Field(default="", max_length=255)
    action: dict[str, Any] = Field(default_factory=dict)


class Chrome(BaseModel):
    """The band across the top of every board — the panel's furniture.

    Chrome used to be a set of widgets a human placed. That worked exactly as
    long as a human placed them: a page added in the builder came up with
    `widgets: []` and therefore no clock, no exception strip and no way back to
    another tab, and a generated board came up the same way. The three boards on
    the wall here have chrome because somebody dragged it onto each page, one
    page at a time — which is not a guarantee, it is a habit.

    So chrome moved from something a board *has* to something a board *is*
    given. This record is the configuration for it, and the layout resolver
    supplies the band whether or not the page authored one. A board that did
    author its own strip keeps it exactly as authored — the guarantee only ever
    adds what is missing, so nothing on the wall today moves.

    `scenes` is the other half. Scenes were a full-width five-row card competing
    with the room's real controls; the artifact puts them in the chrome as a row
    of compact chips, one touch from rest and costing the board nothing.
    """

    # A board may say no. A floorplan or a photo wall is a single composed
    # image, and a strip across the top of it is vandalism.
    enabled: bool = True
    # Scene entities offered as chips in the band. Capped low deliberately:
    # this is the "one touch from rest" row, and a row of twelve is a menu.
    scenes: list[str] = Field(default_factory=list, max_length=8)
    # Where "78° clear" beside the clock comes from. Absent, the strip finds the
    # first `weather.` entity — the same rule the resting screen uses, so the
    # two surfaces cannot disagree about what "outside" means.
    weather_entity: str | None = Field(default=None, max_length=255)


class Ambient(BaseModel):
    """What the panel shows at rest.

    Per *dashboard* rather than per panel, because it is content: the kitchen
    panel and the bedroom panel want different weather entities and different
    people in the same way they want different tiles. When to enter ambient is
    a panel setting; what it says is this.

    Every field is optional and every one auto-detects: an unconfigured
    dashboard finds the first `weather.` entity and every `person.`, which is
    right often enough that most people will never open this.
    """

    weather: str | None = Field(default=None, max_length=255)
    # The room's own thermometer, beside the outdoor one.
    #
    # The artifact's resting face reads outside and inside side by side, because
    # those are two answers to the same question and comparing them is the point
    # — "64 out, 71 in" is why you do or do not open a window.
    #
    # Unlike `weather` this does NOT auto-detect, and for the same reason the
    # calendars do not: this house has dozens of temperature sensors and the
    # first one found is as likely to be a freezer as a room. A panel that
    # guesses shows the wrong number confidently, which is worse than showing
    # one number.
    inside: str | None = Field(default=None, max_length=255)
    people: list[str] = Field(default_factory=list, max_length=16)
    # "What is next" on the resting screen — asked for directly: "on the timeout
    # dark screen maybe add weather / forecast / calendar maybe some useful info".
    #
    # These do NOT auto-detect, unlike weather and people, and that is a decision:
    # this house has sixteen `calendar.` entities and fourteen of them are sports
    # fixtures, moon phases and public holidays. The first alphabetically is
    # `calendar.birthdays`. A resting screen that guesses shows the wrong thing on
    # every unconfigured dashboard, which is worse than showing nothing.
    calendars: list[str] = Field(default_factory=list, max_length=8)
    # Doors, locks and garages that are open. Off for a panel where that would
    # be noise rather than news — a workshop, a guest room.
    alerts: bool = True
    # *Which* alerts, when not all of them. The bedroom wants the garage and
    # the front door promptly; the workshop wants neither.
    #
    # Empty means every rule, and that is stated here rather than left to be
    # inferred because the same shape on `people` was read the other way — as
    # "these zero people" — and the resting screen said nothing about who was
    # home on every dashboard nobody had configured. An empty list is the
    # unconfigured default, not a selection of nothing.
    alert_rules: list[str] = Field(default_factory=list, max_length=64)
    # What the night face offers. Four at most, because it is pressed in the
    # dark by somebody half awake and a fifth is one nobody finds.
    night_buttons: list[NightButton] = Field(default_factory=list, max_length=4)


class PresenceWhen(BaseModel):
    """The selectors of one presence rule, AND-combined (#75).

    Rhymes with `homeframe.models.rules.Condition` rather than inventing a third
    shape: every field is an optional gate, an absent field does not constrain,
    and a rule whose `when` is empty always matches — that is how an explicit
    "default" row is written.

    Two axes, because the task needs both: WHO is asking (`viewer`,
    `viewer_home`) and WHAT the house looks like (`persons_home`,
    `persons_away`, `household`). `network` is the coarser third signal for a
    phone that is not signed in.
    """

    # WHO — the person entity of the signed-in viewer this rule is for. A wall
    # panel has no viewer, so a rule with this set never matches a wall panel.
    viewer: str | None = Field(default=None, pattern=PERSON_ENTITY_PATTERN)
    # Whether the person asking is themselves home — the task's `person_asking`
    # selector. Needs a resolved viewer to mean anything.
    viewer_home: bool | None = None
    # WHAT — all of these must be home / away. Both may be set: "Alex home
    # and Sam away" is exactly the one-of-two case.
    persons_home: list[str] = Field(default_factory=list, max_length=16)
    persons_away: list[str] = Field(default_factory=list, max_length=16)
    # Or the household's shape without naming anyone.
    household: HouseholdShape | None = None
    # Where the request came from, when the trusted CIDR is configured.
    network: NetworkSide | None = None

    @field_validator("persons_home", "persons_away")
    @classmethod
    def _persons_only(cls, value: list[str]) -> list[str]:
        for entity_id in value:
            if not re.match(PERSON_ENTITY_PATTERN, entity_id):
                raise ValueError(f"Not a person entity: {entity_id!r}")
        return value

    @property
    def is_empty(self) -> bool:
        return (
            self.viewer is None
            and self.viewer_home is None
            and not self.persons_home
            and not self.persons_away
            and self.household is None
            and self.network is None
        )


class PresenceRule(BaseModel):
    """One row of a dashboard's audience table: when this, serve that (#75).

    Lives on the dashboard record — the entry board carries the rules that say
    which variant each viewer/household state gets — so the rules publish,
    version and roll back with the board, and a draft edit cannot move a wall
    (FR-B-6's guarantee extends to them structurally).

    Precedence is document order: the resolver takes the first enabled rule
    whose every stated selector matches. See
    `homeframe.rules.presence.PresenceResolver.resolve` for the full contract.
    """

    enabled: bool = True
    when: PresenceWhen = Field(default_factory=PresenceWhen)
    dashboard_id: str = Field(pattern=ID_PATTERN)


TIME_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"
#: A tile's key in an arrangement (core/arrange.py `tile_keys`): `light`,
#: `camera:front_door`, `media:media_player.kitchen#2`; a tile known only by
#: its label (`page:Café`) keeps the label's letters. No control characters.
TILE_KEY_PATTERN = r"^[^\x00-\x1f\x7f]{1,160}$"
#: How many tiles a room's board holds, and so how many its row draws on a
#: wall or a TV. The one place the server says it (#200): the room window's
#: pick, the templates, a proposal and a shared file all read this, and the
#: screens and the admin read frontend/src/core/arrange.js `WALL_ROW`
#: (tests/unit/test_arrange.py keeps the two the same).
MAX_TILES = 6
#: How many tiles one board may show a second time (#149). The room's row
#: holds six tiles, so this is already more than a wall can show at once.
MAX_TILE_COPIES = 8
#: The screen shapes that can have an arrangement of their own (#149,
#: core/arrange.py `SHAPES`, frontend/src/core/arrange.js `SHAPES`).
ArrangeShape = Literal["phone", "tablet", "tv"]


class TileWhen(BaseModel):
    """"Only show when..." for one tile (#121). Every gate set must hold; an
    absent gate does not constrain. Evaluated the same way on the screens
    (frontend/src/core/arrange.js) and the server (core/arrange.py)."""

    # A time window in the screen's own time, HH:MM. `after` past `before`
    # runs through midnight (22:00 to 06:00).
    after: str | None = Field(default=None, pattern=TIME_PATTERN)
    before: str | None = Field(default=None, pattern=TIME_PATTERN)
    # home: one of `people` is home. room: one of `sensors` says someone is in
    # `room` (an occupancy binary_sensor on, or a person's room sensor naming it).
    presence: Literal["home", "room"] | None = None
    people: list[str] = Field(default_factory=list, max_length=16)
    sensors: list[str] = Field(default_factory=list, max_length=16)
    room: str | None = Field(default=None, max_length=64)
    # An entity's state: `state` (any case) or, with `invert`, anything else.
    entity: str | None = Field(default=None, max_length=255)
    state: str | None = Field(default=None, max_length=255)
    invert: bool = False

    @field_validator("people")
    @classmethod
    def _people(cls, value: list[str]) -> list[str]:
        for entity_id in value:
            if not re.match(PERSON_ENTITY_PATTERN, entity_id):
                raise ValueError(f"Not a person: {entity_id!r}")
        return value

    @field_validator("sensors")
    @classmethod
    def _sensors(cls, value: list[str]) -> list[str]:
        for entity_id in value:
            if not ENTITY_ID_RE.match(entity_id):
                raise ValueError(f"Not an entity id: {entity_id!r}")
        return value

    @field_validator("entity")
    @classmethod
    def _entity(cls, value: str | None) -> str | None:
        if value and not ENTITY_ID_RE.match(value):
            raise ValueError(f"Not an entity id: {value!r}")
        return value or None


class TileArrange(BaseModel):
    """One tile's place in an arrangement: its size, whether it leads, whether
    it shows at all, and when."""

    size: Literal["s", "m", "l"] | None = None
    pinned: bool = False
    hidden: bool = False
    when: TileWhen | None = None


class ArrangeLayer(BaseModel):
    """One arrangement of a board's generated tiles: their order, each tile's
    place, and the tiles shown twice. The board's own (`Arrange`), or one
    screen shape's in place of it (`Arrange.shapes`)."""

    # Tile keys in the household's order; a tile not listed follows, in the
    # generated order.
    order: list[str] = Field(default_factory=list, max_length=64)
    tiles: dict[str, TileArrange] = Field(default_factory=dict, max_length=64)
    # Tiles shown a second time (#149): a copy's own key -> the key of the
    # generated tile it shows again. The copy is placed, sized, pinned, hidden
    # and ruled under its own key, like any tile; it has no content of its own,
    # so it goes when its tile leaves the board and comes back with it. Left out
    # of the record while empty: a board without copies is stored as it was.
    copies: dict[str, str] = Field(default_factory=dict, max_length=MAX_TILE_COPIES)

    @field_validator("order")
    @classmethod
    def _order(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for key in value:
            if not re.fullmatch(TILE_KEY_PATTERN, key):
                raise ValueError(f"Not a tile key: {key!r}")
            if key not in out:
                out.append(key)
        return out

    @field_validator("tiles")
    @classmethod
    def _keys(cls, value: dict[str, TileArrange]) -> dict[str, TileArrange]:
        for key in value:
            if not re.fullmatch(TILE_KEY_PATTERN, key):
                raise ValueError(f"Not a tile key: {key!r}")
        return value

    @field_validator("copies")
    @classmethod
    def _copies(cls, value: dict[str, str]) -> dict[str, str]:
        for copy, source in value.items():
            for key in (copy, source):
                if not re.fullmatch(TILE_KEY_PATTERN, key):
                    raise ValueError(f"Not a tile key: {key!r}")
            if copy == source:
                raise ValueError(f"A copy cannot be its own tile: {copy!r}")
            if source in value:
                raise ValueError(f"A copy of a copy: {copy!r} (copy the tile itself)")
        return value


class Arrange(ArrangeLayer):
    """A board's own arrangement of its generated tiles (#121, core/arrange.py).
    Kept beside the tiles, so regenerating them never wipes it."""

    # One screen shape's own arrangement (#149): a phone or a TV draws this
    # layer in place of the board's, whole (core/arrange.py `resolve`). A shape
    # not named here draws the board's, as every screen did before. Left out of
    # the record while empty: a board without one is stored as it was.
    shapes: dict[ArrangeShape, ArrangeLayer] = Field(default_factory=dict)


#: How many custom tiles one board holds (#42). A room's row draws six tiles;
#: each custom tile is a frame of its own, the heaviest thing a tile can be.
MAX_CUSTOM_TILES = 3


class CustomTilePlacement(BaseModel):
    """One custom tile on a board (#42, tiles/grants.py): which installed
    package, pinned by its content hash, and what an admin gave it. The tile
    reads the entities bound here and nothing else, and may call only the
    actions listed here; code with another hash is never run under this
    approval."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,31}$")
    tile: str = Field(pattern=r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$", min_length=3, max_length=40)
    hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    label: str = Field(default="", max_length=40)
    # The manifest's slot -> the entity an admin bound to it.
    entities: dict[str, str] = Field(default_factory=dict, max_length=8)
    # The manifest's slot -> the `domain.service` actions an admin approved.
    actions: dict[str, list[str]] = Field(default_factory=dict, max_length=8)

    @field_validator("entities")
    @classmethod
    def _entities(cls, value: dict[str, str]) -> dict[str, str]:
        for slot, entity_id in value.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", slot):
                raise ValueError(f"Not a tile's entity name: {slot!r}")
            if not ENTITY_ID_RE.match(entity_id):
                raise ValueError(f"Not an entity: {entity_id!r}")
        return value

    @field_validator("actions")
    @classmethod
    def _actions(cls, value: dict[str, list[str]]) -> dict[str, list[str]]:
        for slot, actions in value.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", slot):
                raise ValueError(f"Not a tile's entity name: {slot!r}")
            if len(actions) > 6 or any(
                not re.fullmatch(r"[a-z_]{1,40}\.[a-z_]{1,40}", action) for action in actions
            ):
                raise ValueError(f"Not a list of actions: {actions!r}")
        return value


class Dashboard(BaseModel):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    profile_id: str = Field(pattern=ID_PATTERN)
    type: DashboardType = "standard"
    theme: str | None = Field(default=None, max_length=64)
    # When this dashboard considers it night — the palette and the background's
    # night variant both follow it.
    #
    # `auto` asks the house's own `sun.sun`, falling back to a clock. `day` and
    # `night` pin it, and they exist because auto is wrong for real rooms: a
    # windowless hallway is dark at noon, and a panel above a desk used only in
    # the evening should not dim while somebody is working at it.
    night_mode: NightMode = "auto"

    # Which phases this board actually uses.
    #
    # The approved design language calls for three, not two: "During the day the
    # panel is at full contrast and full content. In the evening it warms and dims
    # but keeps everything. At night it becomes a different screen."
    #
    # But which of the three a room wants differs, and that is the user's own
    # framing: "we should be able to enable which modes per endpoint — maybe some
    # we always want dark or light or only night. Or some we want all 3 (bedroom)
    # but only 2 dark and light (office)."
    #
    # So this is a *set*, and its size is the mechanism:
    #   ["day"]                    always light. A bright kitchen.
    #   ["evening"]                always dark. A cinema room.
    #   ["night"]                  always the limited screen. A nursery.
    #   ["day", "evening"]         light by day, dark after dark. An office.
    #   ["day", "evening", "night"] all three. A bedroom.
    #
    # One entry pins it, which removes the need for a separate "pinned" flag and
    # for `night_mode: day|night` to mean two different things. Several entries and
    # the schedule picks among *those*, never a phase this board has turned off —
    # so a room that has said it never wants the 2am screen cannot be given it by a
    # clock, an ambient sensor, or a future scheduling change.
    #
    # Default is the two most rooms want, and matches how every existing board
    # already behaves, so nothing changes by upgrading.
    phases: list[Phase] = Field(default_factory=lambda: ["day", "evening"])

    # The room's own light, as a second opinion on the phase.
    #
    # The design language: phase comes from the clock *and* the ambient light
    # sensor together, "because a dark kitchen at 4pm in December is still
    # daytime." An illuminance sensor (lux) in the room this board hangs in.
    # The sensor can only *hold* a board in day — a bright room keeps the light
    # palette after sunset until its lights go out — never push it into
    # evening while the clock says day, and never touch the deep-night window,
    # which is the room's explicit schedule. Optional: without it the clock
    # decides alone, exactly as before.
    ambient_light_entity: str | None = Field(default=None, max_length=255)

    @field_validator("phases")
    @classmethod
    def _at_least_one_phase(cls, value: list[str]) -> list[str]:
        """An empty set would be a board with no appearance at all.

        Silently defaulting would hide the mistake; refusing says which field is
        wrong while somebody is still looking at it.
        """
        if not value:
            raise ValueError("A dashboard needs at least one phase enabled")
        # De-duplicated and put in the order they occur in a day, so a board that
        # lists them backwards still behaves and the admin renders them sensibly.
        order = ("day", "evening", "night")
        return [phase for phase in order if phase in set(value)]
    background: Background = Field(default_factory=Background)
    # The band every page wears. See `Chrome` — this is configuration for
    # something the renderer guarantees, not a thing the board opts into.
    chrome: Chrome = Field(default_factory=Chrome)
    ambient: Ambient = Field(default_factory=Ambient)

    # Whether the now-playing bar stays up while a speaker is merely paused.
    #
    # Asked directly — "is there a good way where the media thing at the bottom
    # only shows if media is playing?" — and both answers are defensible, which
    # is why this is a setting rather than a judgment in the runtime. A kitchen
    # panel that pauses music to answer the door wants the bar to still be there
    # to press play; a desk panel does not want a bar held up by a speaker
    # somebody paused in another room yesterday.
    #
    # Default keeps the existing behavior, so no board changes by upgrading.
    dock_while_paused: bool = True
    # The bar is on by default (direct ask); a board opts out, not in.
    dock_enabled: bool = True
    # Whether the walls showing this board may add, change and delete events
    # on its calendars (core/calendar_edit.py). Off by default: a wall is a
    # device token in a shared room, and every other thing it may change is
    # one the board named on purpose. A signed-in phone is a person with an
    # account and needs no switch — it may already call any service — so this
    # gates the walls only, and only calendars Home Assistant lets change.
    calendar_edits: bool = False
    # Calendars this board's screens hide at first (#57): a parent's work
    # calendar on the kitchen wall, say. A tap on the calendar's legend shows
    # it again on that screen for a while (frontend core/calendar-owners.js);
    # the board is not changed by it. Empty: every calendar is shown.
    calendar_hidden: list[str] = Field(default_factory=list, max_length=32)
    # Which players this board is about. Its speakers, not the house's.
    #
    # Asked directly: "per dashboard can we pick what media players show up?
    # Kitchen gets kitchen and living room, office gets office, bedroom gets
    # bedroom." Ordered, and the order matters: the FIRST entry is the room the
    # panel hangs in, so it is the first chip on the music face and the room a
    # play tap targets by default.
    #
    # It is one field because it was always one question. The now-playing dock
    # asked it first ("how do we pick which speakers or group of speakers") and
    # got `dock_players`; the music face asks exactly the same thing, and a
    # second field would be two lists to keep in step and one to forget. So the
    # field is `media_players` and `dock_players` is its old name, still
    # accepted on read so no stored board changes meaning by upgrading. What
    # the scope does NOT do is limit grouping: from any board you can group,
    # ungroup, or play to the whole house — the scope decides what stands, not
    # what is reachable.
    #
    # An empty list means the whole house, which is the unconfigured default,
    # correct for a one-zone house, and what every board did before this field.
    media_players: list[str] = Field(default_factory=list, max_length=16)

    @model_validator(mode="before")
    @classmethod
    def _accept_the_old_scope_name(cls, data: Any) -> Any:
        """`dock_players` is `media_players` under the name it was born with.

        Renaming a field in a stored record is a migration, and a migration
        that runs on read is the one kind that cannot half-happen: every board
        on disk keeps working, an admin writing either name is understood, and
        nothing has to be rewritten before the next publish.
        """
        if not isinstance(data, dict):
            return data
        if data.get("dock_players") and not data.get("media_players"):
            data = {**data, "media_players": data["dock_players"]}
        return data
    # Who sees this board instead of what (#75). Ordered; empty means the board
    # serves as itself for everyone, which is every board that existed before
    # this field did — the backward-compatibility contract is the default.
    presence_rules: list[PresenceRule] = Field(default_factory=list, max_length=32)
    # The household's arrangement of the window's generated tiles (#121,
    # core/arrange.py): order, pins, hidden tiles, sizes and "only show when".
    # Beside the pages, never in them, so regenerating the tiles keeps it; a
    # record from before it (None) is drawn exactly as it always was.
    arrange: Arrange | None = None
    # Custom tiles placed on this board (#42, docs/CUSTOM-TILES.md): beside the
    # pages like the arrangement, so regenerating the room's tiles keeps them.
    # Left out of the record while empty: a board without one is stored as it was.
    custom_tiles: list[CustomTilePlacement] = Field(
        default_factory=list, max_length=MAX_CUSTOM_TILES
    )
    pages: list[Page] = Field(default_factory=list, max_length=MAX_PAGES)
    version: int = Field(default=1, ge=1)
    # Increments on every write, where `version` increments only on publish.
    # Optimistic concurrency is about writes: without a separate counter, a
    # publish between two edits would hide the conflict.
    revision: int = Field(default=0, ge=0)
    updated_at: str = Field(default_factory=utcnow_iso)
    schema_version: int = DASHBOARD_SCHEMA_VERSION

    @field_validator("calendar_hidden")
    @classmethod
    def _calendars_only(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for entity_id in value:
            entity_id = entity_id.strip()
            if not re.match(CALENDAR_ENTITY_PATTERN, entity_id):
                raise ValueError(f"Not a calendar entity: {entity_id!r}")
            if entity_id not in out:
                out.append(entity_id)
        return out

    @field_validator("custom_tiles")
    @classmethod
    def _unique_custom_tiles(
        cls, value: list[CustomTilePlacement]
    ) -> list[CustomTilePlacement]:
        seen: set[str] = set()
        for placement in value:
            if placement.id in seen:
                raise ValueError(f"Two custom tiles are called {placement.id!r}")
            seen.add(placement.id)
        return value

    @field_validator("pages")
    @classmethod
    def _unique_page_ids(cls, pages: list[Page]) -> list[Page]:
        seen = set()
        for page in pages:
            if page.id in seen:
                raise ValueError(f"Duplicate page id: {page.id!r}")
            seen.add(page.id)
        return pages

    def to_record(self) -> dict[str, Any]:
        record = self.model_dump(mode="json")
        # No copies, no shape of its own (#149): the arrangement is stored as
        # it was before them.
        layer = record.get("arrange")
        if layer is not None:
            for one in (layer, *(layer.get("shapes") or {}).values()):
                if not one.get("copies"):
                    one.pop("copies", None)
            if not layer.get("shapes"):
                layer.pop("shapes", None)
        if not record.get("custom_tiles"):
            record.pop("custom_tiles", None)
        return record

    @property
    def widget_count(self) -> int:
        return sum(len(page.widgets) for page in self.pages)

    @property
    def kind(self) -> BoardKind:
        return "window" if is_window_board(self) else "grid"


Background.model_rebuild()


# --- board kinds -----------------------------------------------------------

# Every panel, the tablet and the phones run window boards (pages/window.js):
# one page, one `window` widget, built from a room in the admin (api/window.py).
# The grid boards before them — pages of tiles laid out on the panel — are
# retired: nothing may create, publish or assign one, and the runtime no longer
# lays one out. Records still on disk are kept and listed as retired rather
# than deleted behind anybody's back.
BoardKind = Literal["window", "grid"]

GRID_RETIRED = (
    "Grid boards are retired: every screen shows a window board. "
    "Build one for a room under Rooms → Window."
)


def is_window_board(dashboard: Dashboard) -> bool:
    """A board whose every page is the window alone."""
    return bool(dashboard.pages) and all(
        len(page.widgets) == 1 and page.widgets[0].type == "window" for page in dashboard.pages
    )


# --- entity extraction (FR-HA-6) ------------------------------------------

# Config keys that carry entity references. Walking by key name rather than
# requiring every widget to declare its entities keeps the plugin SDK
# (FR-W-16) free of core changes.
# secondary_entity and inside_entity: companion readings a card shows beside
# its own (#113's dynamics). In the subscription or they never update — the
# resting-screen lesson, again.
_ENTITY_KEYS = frozenset({
    "entity_id", "entity", "entities", "entity_ids", "camera_entity",
    "secondary_entity", "inside_entity", "status_entity",
    # Camera activity companions (#112): the tile glows on these, so their
    # state must stream to the panel like any other subscribed entity.
    "motion_entity", "person_entity", "sound_entities",
    # The media center's "play on…" targets (#111): the picker shows each
    # TV's live state, so they must be in the subscription like anything else.
    "cast_targets",
    # The scene chips a group card and the status strip offer: a plain list of
    # `scene.*` ids under `scenes` (entity-group.js, status.js). Never collected
    # before, so the chips had no state subscription — and once a panel's
    # service calls are scoped to its board (security-1), a chip whose scene
    # was not in the walk would be a control the server refuses.
    "scenes",
    # The media tile's Harmony route (tier1.js): a TV that must never be
    # powered directly names the hub as `power_entity` and the ADB bridge as
    # `app_entity`, and the tile aims `remote.turn_on` at them. `remote` is
    # not a chrome domain, so unless the two are walked here a panel's own
    # "Turn on" is refused by the very scope that protects it.
    "power_entity", "app_entity",
    # The window's car (People sheet): `{name, battery, range, lock, charging,
    # location}`, each value an entity but the name. Not walked, the rows read
    # "—" on every wall: their states never reached a panel (2026-10-29).
    "car",
    # A house-menu room (window `rooms`): `{label, lights, covers, fans, sensors,
    # scenes, media}`, the phone's old room pages. Plain lists of entity ids.
    "lights", "covers", "fans", "sensors",
})


def collect_entity_ids(dashboard: Dashboard, page_id: str | None = None) -> set[str]:
    """Every entity the dashboard (or one page) references.

    This is the subscription scope for FR-HA-6: a dashboard with 12 entities
    must produce a subscription of exactly those 12. Includes entities reached
    only through an action target or a visibility condition, because those
    still need live state to work.
    """
    entity_ids: set[str] = set()

    pages = dashboard.pages
    if page_id is not None:
        pages = [page for page in dashboard.pages if page.id == page_id]

    for page in pages:
        for widget in page.widgets:
            _collect_from_value(widget.config, entity_ids)

            actions = (widget.actions.tap, widget.actions.hold, widget.actions.double_tap)
            for action in (action for action in actions if action is not None):
                if action.entity_id:
                    entity_ids.add(action.entity_id)
                _collect_from_value(action.target, entity_ids)

            for condition in widget.visibility:
                entity_ids.add(condition.entity_id)

    # What the arrangement's "only show when" rules read (#121): a rule whose
    # entity the panel never hears about would decide on nothing.
    arrange = getattr(dashboard, "arrange", None)
    if arrange is not None:
        from homeframe.core.arrange import rule_entities

        for entity_id in rule_entities(arrange.model_dump(mode="json")):
            if ENTITY_ID_RE.match(entity_id):
                entity_ids.add(entity_id)

    # What the board's custom tiles were given to read (#42): the screen holds
    # these states and hands each tile only its own (tiles/grants.py).
    for placement in getattr(dashboard, "custom_tiles", None) or []:
        entity_ids.update(placement.entities.values())

    # A camera background is a live stream and needs its entity too (§6¾).
    for background in (dashboard.background, dashboard.background.night_variant):
        if background and background.kind == "camera" and ENTITY_ID_RE.match(background.value):
            entity_ids.add(background.value)

    # The resting screen's own entities. They were never collected, so ambient
    # lived off whatever the board's widgets happened to subscribe: a dashboard
    # with no weather *widget* had a resting screen whose weather never updated,
    # and nothing said why. The calendars make the gap load-bearing — no board
    # is obliged to carry a calendar card just to feed its idle screen.
    ambient = getattr(dashboard, "ambient", None)
    if ambient is not None:
        for single in (ambient.weather, ambient.inside):
            if single and ENTITY_ID_RE.match(single):
                entity_ids.add(single)
        for entity_id in (*ambient.people, *ambient.calendars):
            if ENTITY_ID_RE.match(entity_id):
                entity_ids.add(entity_id)
        # The night face's own buttons. Sharper than the rest of this block: at
        # 2am the board is a clock and these three or four controls, so there is
        # by construction no widget on screen whose subscription they could have
        # been borrowing. A lamp button that could not see the lamp's state
        # would be a control that renders and never updates, on the one screen
        # where it is the only control there is.
        for button in ambient.night_buttons:
            if button.entity_id and ENTITY_ID_RE.match(button.entity_id):
                entity_ids.add(button.entity_id)
            _collect_from_value(button.action, entity_ids)

    # The chrome band's own entities. Same lesson again, and sharper: the strip
    # is on every page of the board, so a scene chip whose entity nobody
    # subscribed would be a control that renders and never updates.
    chrome = getattr(dashboard, "chrome", None)
    if chrome is not None:
        if chrome.weather_entity and ENTITY_ID_RE.match(chrome.weather_entity):
            entity_ids.add(chrome.weather_entity)
        for entity_id in chrome.scenes:
            if ENTITY_ID_RE.match(entity_id):
                entity_ids.add(entity_id)

    # The phase's light sensor. Same lesson as the resting screen above: an
    # entity the *board* depends on must be in the board's subscription, not
    # borrowed from whichever widget happens to also want it.
    light = getattr(dashboard, "ambient_light_entity", None)
    if light and ENTITY_ID_RE.match(light):
        entity_ids.add(light)

    return entity_ids


def control_scope(dashboard: Dashboard) -> tuple[set[str], set[str]]:
    """What a panel showing this board may command, and which of it needs a PIN.

    Returns ``(allowed, pin_required)``, both sets of entity ids.

    ``allowed`` is every entity the board references on any page — the same
    walk as the subscription, because the two questions have the same answer:
    a control the panel can see is a control it may drive, and nothing else is
    (security-1). The panel navigates between its pages without reconnecting,
    so the scope is the whole board, not the page the socket opened on.

    ``pin_required`` is keyed on the *entity*, not on ``(service, entity)``.
    The commonest guarded control is a lock tile whose tap is ``toggle``, and
    the runtime resolves that to ``lock.lock`` or ``lock.unlock`` from the
    entity's state at tap time — the dashboard carries no service name for it.
    Keying on the entity also closes the obvious sidestep: a client that sends
    a bare ``lock.unlock`` for an entity the board guards is asked for the PIN
    exactly as the tile would be (security-2). Each guarded action contributes
    its own ``entity_id``, else the widget's config entity (the runtime's own
    fallback in ``runAction``), plus every entity in its ``target``; the night
    face's buttons carry a raw action dict and are walked the same way.
    """
    allowed = collect_entity_ids(dashboard, None)
    pin_required: set[str] = set()

    for page in dashboard.pages:
        for widget in page.widgets:
            fallback = widget.config.get("entity_id") or widget.config.get("entity")
            actions = (widget.actions.tap, widget.actions.hold, widget.actions.double_tap)
            for action in actions:
                if action is None or not action.require_pin:
                    continue
                _add_pin_targets(action.entity_id, fallback, action.target, pin_required)

    ambient = getattr(dashboard, "ambient", None)
    if ambient is not None:
        for button in ambient.night_buttons:
            action = button.action if isinstance(button.action, dict) else {}
            if not action.get("require_pin"):
                continue
            _add_pin_targets(
                action.get("entity_id"), button.entity_id, action.get("target"), pin_required
            )

    return allowed - _read_only(dashboard) - _custom_read_only(dashboard), pin_required


def _custom_read_only(dashboard: Dashboard) -> set[str]:
    """What a custom tile (#42) only reads: an entity bound to a slot with no
    approved action, that nothing else on the board names, is seen and never
    commanded from this board. Placing a tile that shows the porch light's
    state must not make the porch light switchable from that wall."""
    placements = getattr(dashboard, "custom_tiles", None) or []
    if not placements:
        return set()
    reads: set[str] = set()
    acts: set[str] = set()
    for placement in placements:
        for slot, entity_id in placement.entities.items():
            (acts if placement.actions.get(slot) else reads).add(entity_id)
    if not reads - acts:
        return set()
    without = dashboard.model_copy(update={"custom_tiles": []})
    return reads - acts - collect_entity_ids(without, None)


def custom_tile_only(dashboard: Dashboard) -> set[str]:
    """What this board commands only through a custom tile (#42): an entity
    bound to a slot with an approved action that nothing else on the board
    names. It is in `control_scope` so the tile's approved calls pass the
    board's scope; a call that is not that tile's is refused for it
    (api/panel_ws/services.py), so the screen's token is worth what the tile
    was given and no more, and nothing at all while the feature is off."""
    placements = getattr(dashboard, "custom_tiles", None) or []
    acts = {
        entity_id
        for placement in placements
        for slot, entity_id in placement.entities.items()
        if placement.actions.get(slot)
    }
    if not acts:
        return set()
    without = dashboard.model_copy(update={"custom_tiles": []})
    return acts - collect_entity_ids(without, None)


def _read_only(dashboard: Dashboard) -> set[str]:
    """The doors a window shows as status only (`locks.read_only`, a starter
    board's): seen, never commanded from this board. A door some tile of the
    board names is that tile's to command.

    This is the scope of a *screen's* socket (a panel token, a guest): the
    commands a wall or tablet may send. A signed-in household member is not
    scoped by the board they look at: they may add a lock tile, or unlock from
    their phone, and that is the household's choice to make, not the starter
    board's (api/panel_ws/connection.py scopes only panel and guest callers).
    Read-only here keeps a starter board from being a way to unlock a door from
    a wall; it is not an account permission."""
    out: set[str] = set()
    for page in dashboard.pages:
        for widget in page.widgets:
            if widget.type != "window":
                continue
            locks = widget.config.get("locks")
            if not isinstance(locks, dict) or not locks.get("read_only"):
                continue
            shown: set[str] = set()
            _collect_from_value(locks, shown)
            on_tiles: set[str] = set()
            _collect_from_value(widget.config.get("tiles") or [], on_tiles)
            out |= shown - on_tiles
    return out


def _add_pin_targets(explicit: Any, fallback: Any, target: Any, into: set[str]) -> None:
    primary = explicit or fallback
    if isinstance(primary, str) and ENTITY_ID_RE.match(primary):
        into.add(primary)
    _add_entity_refs(target, into)


def _collect_from_value(value: Any, into: set[str], depth: int = 0) -> None:
    if depth > 12:  # bounded against pathological nesting
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if key in _ENTITY_KEYS:
                _add_entity_refs(item, into)
            else:
                _collect_from_value(item, into, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _collect_from_value(item, into, depth + 1)


def _add_entity_refs(value: Any, into: set[str]) -> None:
    if isinstance(value, str):
        if ENTITY_ID_RE.match(value):
            into.add(value)
    elif isinstance(value, list):
        for item in value:
            _add_entity_refs(item, into)
    elif isinstance(value, dict):
        # e.g. `{"entity_id": [...]}` inside a service target
        for item in value.values():
            _add_entity_refs(item, into)
