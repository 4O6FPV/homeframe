"""The basic face: what a very old browser shows instead of a board (#77).

An iPad that stops at iOS 12 (iPad Air, iPad mini 2 and 3), or one still on
iOS 15.3 or older, cannot run the screens' runtime. Paired, it gets a small
page of its own (homeframe/pages/basic.*): the time and date, the weather, the
next few events, the tiles of its board that have a plain representation, and
its board's scenes as buttons.
This module makes that page's model; api/basic.py serves it. docs/BASIC-FACE.md
is the design.

Everything is read from where the full screen reads it, and nothing more:

  board     the screen's own board (rules/presence.py `choose_for_panel`), its
            window's tiles as arranged (core/arrange.py) and shown now
  states    the state store, for exactly the entities the page shows
  weather   the board's weather entity, `weather.get_forecasts` for today
  calendar  the board's calendars, less the ones it hides
  night     the screen's own night (rules/screen.py `is_night`), or the
            board's sleep entity reading asleep
  colors    the screen's theme at this stage, as five plain hex colors
  okwake    the screen's ok-to-wake clock in words (#136, rules/okwake.py): its
            own, or that of the child whose room it is in
  trash     trash day, from the evening before and on the day (#157)
  control   a tile is a button only when the board's own scope allows every
            entity of it (models/dashboard.py `control_scope`) and the
            screen's profile permits the call (docs/PERMISSIONS.md): what
            the full screen's socket checks (api/panel_ws/services.py), in
            the same order
  PIN       a tile or a scene the board guards asks for the house's PIN on
            the page's own pad; it is checked here, against the stored hash,
            by the service funnel (ha/service.py), as the socket has it
            checked. Wrong PINs are counted for each screen (`PIN_TRIES`)

The words are said here (eink/words.py), in the screen's language, so the page
carries no catalog. A tile with no plain representation (a camera, a speaker,
a TV, a timer) is left out and counted for the admin, never shown as a gap.
"""

from __future__ import annotations

import contextlib
import hashlib
import re
import time
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from homeframe.core import arrange
from homeframe.core.calendar_filter import shown
from homeframe.core.languages import direction
from homeframe.core.locale import hour12 as clock_hour12
from homeframe.core.locale import house_locale
from homeframe.core.logging import get_logger
from homeframe.core.ratelimit import RateLimiter
from homeframe.eink.data import (
    UNAVAILABLE,
    _degrees,
    _id_of,
    _name,
    _number,
    _service,
    events_from,
    in_screen_units,
    room_name,
    trash_for,
    weather_from,
)
from homeframe.eink.face import clock
from homeframe.eink.words import day_and_date, digits, numbering, word
from homeframe.ha.local import is_local
from homeframe.ha.service import PinRequired, ServiceCallError
from homeframe.models.dashboard import ENTITY_ID_RE, control_scope
from homeframe.themes.derive import stage_vars, with_season
from homeframe.themes.tv import season_of

if TYPE_CHECKING:
    from homeframe.core.context import AppContext
    from homeframe.models.panel import Panel

log = get_logger(__name__)

VERSION = 1
#: How often the page asks again, and how long the page may go quiet before
#: the entities held for it are let go and the admin stops calling it attached.
POLL_SECONDS = 20
IDLE_SECONDS = 120
FORECAST_SECONDS = 15 * 60
CALENDAR_SECONDS = 5 * 60
MAX_EVENTS = 3
MAX_SHOWN_TILES = 8
MAX_SCENES = 6
#: Wrong PINs a screen may send before its pad is refused: (how many, within
#: how many seconds). Five in ten minutes, and twenty in a day, so a four-digit
#: PIN is not guessed from a paired iPad in any time that matters. A right PIN
#: clears both. Each try is also one of the screen's service calls (the
#: funnel's own limit).
PIN_TRIES = ((5, 600.0), (20, 86400.0))
#: What names a scene to the page: the prefix, then the scene's entity id. What
#: it reaches is still decided here, from the board (`scenes_of`).
SCENE_KEY = "scene:"

#: What a tap may switch: a thing that is on or off, and nothing else.
TOGGLE_DOMAINS = frozenset({"light", "switch", "fan", "input_boolean"})
#: Shown as a reading, never a button: a door or a blind moving unseen, a setpoint.
READ_KINDS = {"cover": "cover", "blinds": "cover", "garage": "cover", "climate": "climate"}
#: The sensors a tile can show as a reading (#264), by Home Assistant's device
#: class: a number with its sign, or a contact that is open or closed.
NUMBER_CLASSES = frozenset({"temperature", "humidity", "battery"})
OPENING_CLASSES = frozenset({"door", "window", "garage_door", "opening"})
SUN = "sun.sun"
HEX = re.compile(r"^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$")

PAGES_DIR = Path(__file__).resolve().parent.parent / "pages"
PAGE_FILES = ("basic.html", "basic.css", "basic.js")


@lru_cache
def build() -> str:
    """The page's own build: its three files. A page that hears another one
    reloads itself, so a deploy reaches an iPad nobody is standing at."""
    digest = hashlib.sha256()
    for name in PAGE_FILES:
        with contextlib.suppress(OSError):
            digest.update((PAGES_DIR / name).read_bytes())
    return digest.hexdigest()[:12]


# --- tiles --------------------------------------------------------------------


def tile_entities(tile: dict[str, Any]) -> list[str]:
    raw = tile.get("entities") or [tile.get("entity")]
    return [e for e in raw if isinstance(e, str) and ENTITY_ID_RE.match(e)]


def tile_shape(tile: dict[str, Any]) -> str | None:
    """`toggle`, `cover`, `climate` or `sensor`: how the page can show this
    tile; None when it cannot (a camera, a speaker, a TV, a timer). A `sensor`
    is shown only when its state says it is one the page can read
    (`sensor_class`)."""
    entities = tile_entities(tile)
    if not entities:
        return None
    domains = {e.partition(".")[0] for e in entities}
    kind = str(tile.get("kind") or "")
    if kind in READ_KINDS:
        return READ_KINDS[kind]
    if domains == {"cover"}:
        return "cover"
    if domains == {"climate"}:
        return "climate"
    if domains <= TOGGLE_DOMAINS and kind in ("light", "fan", "switch", "entity", ""):
        return "toggle"
    reads = len(entities) == 1 and domains <= {"sensor", "binary_sensor"}
    if reads and kind in ("entity", "sensor", ""):
        return "sensor"
    return None


def sensor_class(entity: str, state: dict[str, Any] | None) -> str | None:
    """What a sensor tile reads, from its device class: `temperature`,
    `humidity`, `battery`, `opening` (a door or a window's contact) or
    `battery_low` (a contact that says so). None for any other sensor, and
    for one Home Assistant has not described: it is left out, not guessed at."""
    cls = ((state or {}).get("attributes") or {}).get("device_class")
    if entity.startswith("binary_sensor."):
        if cls in OPENING_CLASSES:
            return "opening"
        return "battery_low" if cls == "battery" else None
    return cls if cls in NUMBER_CLASSES else None


def sensor_reading(entity: str, state: dict[str, Any], locale: str) -> str | None:
    """The reading as the page says it: `68.4°`, `45%`, Open or Closed, Low or
    Normal. None when the state is not one (a sensor still starting)."""
    what = sensor_class(entity, state)
    value = state.get("state")
    if what in ("opening", "battery_low"):
        if value not in ("on", "off"):
            return None
        if what == "opening":
            return word(locale, "open" if value == "on" else "closed")
        return word(locale, "basic_battery_low" if value == "on" else "basic_battery_ok")
    number = _number(value)
    if what is None or number is None or number != number or abs(number) > 1e6:
        return None
    if what == "temperature":
        return digits(_degrees(number, tenths=True) or "", locale)
    return digits(f"{int(round(number))}%", locale)


def scene_of(tile: dict[str, Any]) -> str | None:
    """The scene a tile runs (a `scene` tile, or any tile of one scene), else None."""
    entities = tile_entities(tile)
    if len(entities) == 1 and entities[0].startswith("scene."):
        return entities[0]
    return None


def scenes_of(config: dict[str, Any], tiles: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """The board's scenes as (entity, label): its scene tiles (the ones shown
    now, as given), then the room's own (`scenes`, the room sheet's row). Each
    scene once; the label "" where the board gave none."""
    found: dict[str, str] = {}
    for tile in tiles:
        entity = scene_of(tile)
        if entity and entity not in found:
            found[entity] = str(tile.get("label") or "").strip()
    for entry in config.get("scenes") or []:
        entity = _id_of(entry) or ""
        if entity.startswith("scene.") and ENTITY_ID_RE.match(entity) and entity not in found:
            label = entry.get("label") if isinstance(entry, dict) else ""
            found[entity] = str(label or "").strip()
    return list(found.items())


def keyed(tiles: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Each tile with its key: the arrangement's where the board has one
    (core/arrange.py `apply`), else the generated one."""
    generated = arrange.tile_keys(tiles)
    return [(str(t.get("key") or g), t) for g, t in zip(generated, tiles, strict=True)]


def toggle_call(entities: list[str], on: bool) -> tuple[str, str]:
    """The service that turns these on or off: their own domain's when they
    share one, `homeassistant.*` otherwise (as the runtime's `toggleEntity`)."""
    domains = {e.partition(".")[0] for e in entities}
    domain = next(iter(domains)) if len(domains) == 1 else "homeassistant"
    return domain, "turn_on" if on else "turn_off"


def _tile_line(
    states: dict[str, Any], tile: dict[str, Any], shape: str, locale: str
) -> dict[str, Any]:
    entities = tile_entities(tile)
    known = [
        states[e] for e in entities if e in states and states[e].get("state") not in UNAVAILABLE
    ]
    label = str(tile.get("label") or "").strip() or _name(states, entities[0])
    line: dict[str, Any] = {"label": label, "on": None, "state": word(locale, "basic_unavailable")}
    if not known:
        return line
    if shape == "toggle":
        on = sum(1 for s in known if s.get("state") == "on")
        line["on"] = on > 0
        if on and len(entities) > 1:
            line["state"] = word(locale, "lights_on", count=on)
        else:
            line["state"] = word(locale, "on" if on else "off")
    elif shape == "cover":
        is_open = any(s.get("state") in ("open", "opening") for s in known)
        line["state"] = word(locale, "open" if is_open else "closed")
    elif shape == "sensor":
        line["state"] = sensor_reading(entities[0], known[0], locale) or line["state"]
    else:
        attrs = known[0].get("attributes") or {}
        current = _degrees(attrs.get("current_temperature"), tenths=True)
        line["state"] = (
            digits(current, locale) if current else str(known[0].get("state")).capitalize()
        )
    return line


# --- the board ----------------------------------------------------------------


def board_of(ctx: AppContext, panel: Panel):
    """The screen's published board, its groups resolved; None when it has none."""
    board_id = ctx.presence.choose_for_panel(panel).board_id
    if not board_id:
        return None
    return ctx.groups.expand_dashboard(ctx.dashboards.get_published(board_id))


def policies_of(ctx: AppContext, panel: Panel) -> list:
    """The screen's profile (docs/PERMISSIONS.md); [] when the house chose none."""
    permissions = getattr(ctx, "permissions", None)
    if permissions is None:
        return []
    try:
        return permissions.policies_for(f"panel:{panel.id}")
    except Exception:  # noqa: BLE001 - logged; the gate still refuses on the call
        log.exception("basic_face_permissions_failed", panel_id=panel.id)
        return []


def window_of(ctx: AppContext, panel: Panel, board) -> dict[str, Any]:
    """The window's config as this screen is served it by the full runtime
    (api/panel_ws/hello.py `_board`): what its profile may not switch left
    off, its tiles in the arrangement its shape draws."""
    record = board.to_record()
    policies = policies_of(ctx, panel)
    if policies:
        record = ctx.permissions.board_for(policies, record)
    layer = None
    if record.get("arrange"):
        profile = None
        with contextlib.suppress(Exception):
            profile = ctx.profiles.get(board.profile_id)
        shape = arrange.shape_of(
            form=getattr(panel, "form", None),
            device_class=getattr(profile, "device_class", None),
        )
        layer = arrange.resolve(record["arrange"], shape)
    for page in record.get("pages") or []:
        for widget in page.get("widgets") or []:
            if widget.get("type") != "window":
                continue
            config = dict(widget.get("config") or {})
            tiles = [t for t in config.get("tiles") or [] if isinstance(t, dict)]
            config["tiles"] = arrange.apply(tiles, layer) if layer else tiles
            config["_rules"] = layer
            return config
    return {}


def _calendars(board, config: dict[str, Any]) -> list[str]:
    hidden = set(board.calendar_hidden or [])
    return [
        c for c in (config.get("calendars") or [])
        if isinstance(c, str) and c.startswith("calendar.") and c not in hidden
    ][:10]


def _weather_id(ctx: AppContext, config: dict[str, Any]) -> str | None:
    named = _id_of(config.get("weather"))
    if named:
        return named
    # The house's own first, Homeframe's (`weather.homeframe`) as the fallback:
    # the resting screen's rule (eink/data.py). Any screen may read the weather.
    found = sorted(
        (e for e, info in ctx.registry.snapshot.entities.items()
         if info.domain == "weather" and not info.disabled),
        key=lambda e: (is_local(e), e),
    )
    return found[0] if found else None


def _night_entity(ctx: AppContext, config: dict[str, Any]) -> tuple[str | None, list[str]]:
    night = config.get("night") if isinstance(config.get("night"), dict) else {}
    appearance = ctx.appearance.get()
    entity = _id_of(night) or appearance.sleep_entity
    return entity, list(night.get("states") or appearance.asleep_states)


def colors_for(ctx: AppContext, panel: Panel, stage: str, today: date) -> dict[str, str]:
    """The screen's theme at this stage, as plain hex: ground, ink and accent,
    with the two the page cannot derive without `color-mix()`."""
    if any(policy.profile == "simple" for policy in policies_of(ctx, panel)):
        # High contrast, whatever the room wears (docs/PERMISSIONS.md).
        theme = ctx.themes.get("clear")
    else:
        theme = ctx.themes.get(ctx.themes.resolve(panel_id=panel.id, room_id=panel.room_id))
    if theme is None:
        return {}
    if theme.tokens.seasons:
        theme = with_season(theme, season_of(today))
    values = stage_vars(getattr(theme.tokens.stages, stage))
    out = {}
    for key, var in (
        ("ground", "--hd-bg"),
        ("surface", "--hd-surface"),
        ("ink", "--hd-text"),
        ("dim", "--hd-text-dim"),
        ("accent", "--hd-accent"),
        ("accent_ink", "--hd-accent-ink"),
    ):
        # stage_vars answers in hex. Opaque, six digits: a derived color may
        # carry alpha, which an old WebKit reads as an invalid color in the
        # eight-digit form.
        value = str(values.get(var) or "")
        if HEX.match(value):
            out[key] = value[:7].lower()
    return out


# --- the service ----------------------------------------------------------------


class BasicFaces:
    """Holds what the pages need between two polls: the entities subscribed
    for each, the forecast and the calendar read a little while ago, and what
    each page last showed (for the admin)."""

    def __init__(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._held: dict[str, set[str]] = {}
        self._seen: dict[str, float] = {}
        self._reports: dict[str, dict[str, Any]] = {}
        self._cache: dict[tuple[str, str], tuple[float, Any]] = {}
        self._heartbeat: dict[str, float] = {}
        self._pin_tries = [RateLimiter(count, seconds) for count, seconds in PIN_TRIES]

    # --- the PIN (FR-SEC-5) -------------------------------------------------------

    def _pin_owner(self) -> Any | None:
        ctx = self._ctx
        try:
            return next((ctx.users.get(user_id) for user_id in ctx.users_with_pin()), None)
        except Exception:  # noqa: BLE001 - no PIN known is "cannot be switched"
            log.exception("basic_face_pin_unread")
            return None

    def _pin_hash(self) -> str | None:
        """The house's PIN as stored, as the socket finds it; None when none is set."""
        return getattr(self._pin_owner(), "pin_hash", None) or None

    async def _guarded(
        self, panel: Panel, locale: str, pin: str | None, call
    ) -> dict[str, Any]:
        """Make a PIN-guarded call for this screen: `call(pin, pin_hash)` is the
        funnel's (`services.call`), which checks the PIN against the hash. The
        PIN is never kept, logged or sent back."""
        pin_hash = self._pin_hash()
        if pin_hash is None:
            # No PIN is set in the house: guarded means not from here.
            return {"ok": False, "error": word(locale, "basic_not_allowed"), "code": "not_allowed"}
        if not all(tries.allows(panel.id) for tries in self._pin_tries):
            return {"ok": False, "error": word(locale, "basic_pin_locked"), "code": "pin_locked"}
        if not pin:
            return {"ok": False, "error": word(locale, "basic_pin_title"), "code": "pin_required"}
        try:
            result = await call(pin, pin_hash)
        except PinRequired:
            for tries in self._pin_tries:
                tries.check(panel.id)
            if not all(tries.allows(panel.id) for tries in self._pin_tries):
                log.warning("basic_face_pin_locked", panel_id=panel.id)
                return {"ok": False, "error": word(locale, "basic_pin_locked"),
                        "code": "pin_locked"}
            return {"ok": False, "error": word(locale, "basic_pin_wrong"), "code": "pin_required"}
        for tries in self._pin_tries:
            tries.reset(panel.id)
        return result

    # --- what the admin reads -------------------------------------------------

    def report(self, panel_id: str) -> dict[str, Any] | None:
        """What this screen's basic page last showed; None when it shows the
        full screens (or nothing has asked since the server started)."""
        return self._reports.get(panel_id)

    def attached(self, panel_id: str) -> bool:
        seen = self._seen.get(panel_id)
        return seen is not None and time.monotonic() - seen < IDLE_SECONDS

    def forget(self, panel_id: str) -> None:
        """The screen opened the full runtime (it was updated): no basic note."""
        self._reports.pop(panel_id, None)
        self._seen.pop(panel_id, None)

    # --- entities ----------------------------------------------------------------

    async def _hold(self, panel_id: str, wanted: set[str]) -> None:
        held = self._held.get(panel_id, set())
        if wanted - held:
            await self._ctx.states.acquire(wanted - held)
        if held - wanted:
            await self._ctx.states.release(held - wanted)
        self._held[panel_id] = set(wanted)
        self._seen[panel_id] = time.monotonic()

    async def sweep(self) -> None:
        """Let go of the entities of pages that stopped asking."""
        now = time.monotonic()
        for panel_id in [p for p, seen in self._seen.items() if now - seen >= IDLE_SECONDS]:
            held = self._held.pop(panel_id, set())
            self._seen.pop(panel_id, None)
            if held:
                await self._ctx.states.release(held)

    async def _cached(self, panel_id: str, what: str, seconds: float, read) -> Any:
        key = (panel_id, what)
        hit = self._cache.get(key)
        if hit is not None and time.monotonic() - hit[0] < seconds:
            return hit[1]
        try:
            value = await read()
        except Exception as exc:  # noqa: BLE001 - a face without it is still a face
            log.info("basic_face_unread", panel_id=panel_id, what=what, error=str(exc))
            # The last good answer, when there is one: a blip is not a blank.
            return hit[1] if hit is not None else []
        self._cache[key] = (time.monotonic(), value)
        return value

    # --- the model ----------------------------------------------------------------

    async def model(self, panel: Panel, now: datetime | None = None) -> dict[str, Any]:
        ctx = self._ctx
        now = now or datetime.now()
        await self.sweep()
        appearance = ctx.appearance.get()
        locale = house_locale(appearance, screen=panel.locale)
        twelve = clock_hour12(appearance, locale)
        local = now.astimezone() if now.tzinfo is None else now
        offset = local.utcoffset() or timedelta(0)
        day, month = day_and_date(now, locale)
        out: dict[str, Any] = {
            "v": VERSION,
            "build": build(),
            "poll_s": POLL_SECONDS,
            "lang": locale,
            "dir": direction(locale),
            # The house's clock, not the iPad's: its own may be years out.
            "now_ms": int(time.time() * 1000),
            "offset_min": int(offset.total_seconds() // 60),
            "hour12": twelve,
            "am": word(locale, "am"),
            "pm": word(locale, "pm"),
            "digits": "٠١٢٣٤٥٦٧٨٩" if numbering(locale) == "arab" else None,
            "date": f"{day}، {month}" if direction(locale) == "rtl" else f"{day}, {month}",
            "title": "",
            "night": False,
            "colors": {},
            "weather": None,
            "events": [],
            "okwake": None,
            "trash": None,
            "tiles": [],
            "scenes": [],
            "problem": None,
            "words": {
                "pin_title": word(locale, "basic_pin_title"),
                "pin_ok": word(locale, "basic_pin_ok"),
                "pin_cancel": word(locale, "basic_pin_cancel"),
                "pin_delete": word(locale, "basic_pin_delete"),
                "title": word(locale, "basic_title"),
                "reconnecting": word(locale, "basic_reconnecting"),
                "unpaired": word(locale, "basic_unpaired"),
                "failed": word(locale, "basic_failed"),
            },
        }

        board = board_of(ctx, panel)
        config = window_of(ctx, panel, board) if board is not None else {}
        tiles = config.get("tiles") or []
        weather_id = _weather_id(ctx, config)
        night_entity, night_states = _night_entity(ctx, config)

        wanted = {e for tile in tiles for e in tile_entities(tile)}
        wanted |= {e for e, _label in scenes_of(config, [])}
        wanted |= arrange.rule_entities(config.get("_rules"))
        wanted |= {e for e in (weather_id, night_entity, SUN) if e}
        wanted = {e for e in wanted if ENTITY_ID_RE.match(e)}
        await self._hold(panel.id, wanted)
        states = ctx.states.get_many(wanted)

        # Night first: it picks the colors.
        asleep = bool(
            night_entity and (states.get(night_entity) or {}).get("state") in night_states
        )
        try:
            night = asleep or ctx.screens.is_night(panel)
        except Exception:  # noqa: BLE001 - the page must still be drawn
            log.exception("basic_face_night_unread", panel_id=panel.id)
            night = asleep
        sun_down = (states.get(SUN) or {}).get("state") == "below_horizon"
        stage = "night" if night else "evening" if sun_down else "day"
        out["night"] = night
        try:
            out["colors"] = colors_for(ctx, panel, stage, now.date())
        except Exception:  # noqa: BLE001 - the page has its own colors
            log.exception("basic_face_theme_unread", panel_id=panel.id)

        out["okwake"] = self._okwake(panel, now, locale, twelve)
        out["trash"] = trash_for(ctx, now, locale)

        if board is None:
            out["problem"] = word(locale, "basic_no_board")
            self._note(panel.id, shown=0, skipped={})
            return out
        out["title"] = room_name(ctx, panel.room_id) if panel.room_id else board.name

        out["tiles"], skipped = self._tiles(panel, board, tiles, states, locale, now)
        out["scenes"] = self._scenes(panel, board, config, tiles, states, now)

        if weather_id:
            async def forecast() -> list[dict]:
                response = await _service(
                    ctx, "weather", "get_forecasts", {"entity_id": weather_id}, {"type": "daily"}
                )
                return list((response.get(weather_id) or {}).get("forecast") or [])

            daily = await self._cached(
                panel.id, f"forecast:{weather_id}", FORECAST_SECONDS, forecast
            )
            in_units, daily = in_screen_units(states, weather_id, daily, appearance, locale)
            weather = weather_from(in_units, weather_id, daily, locale)
            if weather is not None:
                out["weather"] = {
                    "temperature": weather.temperature,
                    "condition": weather.condition,
                    "high": word(locale, "high", value=weather.high) if weather.high else None,
                    "low": word(locale, "low", value=weather.low) if weather.low else None,
                }

        calendars = _calendars(board, config)
        if calendars:
            async def events() -> list[dict]:
                response = await _service(
                    ctx, "calendar", "get_events", {"entity_id": calendars},
                    {"start_date_time": (now - timedelta(hours=1)).astimezone().isoformat(),
                     "end_date_time": (now + timedelta(days=2)).astimezone().isoformat()},
                )
                hide = appearance.calendar_hide
                return [
                    event
                    for payload in (response or {}).values()
                    for event in (payload or {}).get("events", [])
                    if shown(event, hide)
                ]

            raw = await self._cached(panel.id, "calendar", CALENDAR_SECONDS, events)
            out["events"] = [
                {"when": e.when, "title": e.title}
                for e in events_from(raw, now, twelve, locale)[:MAX_EVENTS]
            ]

        if not ctx.ha.is_connected and not states:
            out["problem"] = word(locale, "ha_unreachable")
        self._note(panel.id, shown=len(out["tiles"]), skipped=skipped)
        self._beat(panel.id)
        return out

    def _okwake(self, panel: Panel, now: datetime, locale: str,
                twelve: bool) -> dict[str, Any] | None:
        """The clock in words and its stage, for the page's moon or sun (#136)."""
        try:
            from homeframe.rules import okwake

            screens = getattr(self._ctx, "screens", None)
            policy = (screens.okwake_policy(panel) if hasattr(screens, "okwake_policy")
                      else panel.screen)

            def say(stage: str, at: datetime | None) -> str:
                return word(locale, f"okwake_{stage}",
                            time=clock(at, twelve, locale) if at is not None else "")

            found = okwake.line(policy, now, say)
        except Exception:  # noqa: BLE001 - the page must still be drawn
            log.exception("basic_face_okwake_unread", panel_id=panel.id)
            return None
        return {"stage": found["stage"], "text": found["text"]} if found else None

    def _tiles(
        self, panel: Panel, board, tiles: list[dict], states: dict, locale: str, now: datetime
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        allowed, needs_pin = control_scope(board)
        if needs_pin and self._pin_hash() is None:
            allowed = allowed - needs_pin  # no PIN set: guarded is not switchable
        caller = f"panel:{panel.id}"
        visible = {id(t) for t in arrange.visible(tiles, states, now)}
        out: list[dict[str, Any]] = []
        skipped: dict[str, int] = {}
        for key, tile in keyed(tiles):
            if id(tile) not in visible:
                continue
            if scene_of(tile):
                continue  # a button of its own (`_scenes`), not a tile left out
            shape = tile_shape(tile)
            if shape == "sensor":
                entity = tile_entities(tile)[0]
                if sensor_class(entity, states.get(entity)) is None:
                    shape = None
            if shape is None or len(out) >= MAX_SHOWN_TILES:
                kind = str(tile.get("kind") or "other")[:24]
                skipped[kind] = skipped.get(kind, 0) + 1
                continue
            line = _tile_line(states, tile, shape, locale)
            line["key"] = key
            line["can"] = (
                shape == "toggle"
                and line["on"] is not None
                and self.may_switch(caller, tile_entities(tile), allowed)
            )
            if line["can"] and needs_pin & set(tile_entities(tile)):
                line["pin"] = True  # the page asks on its pad first
            out.append(line)
        return out, skipped

    def _scenes(
        self, panel: Panel, board, config: dict, tiles: list[dict], states: dict, now: datetime
    ) -> list[dict[str, Any]]:
        """The scenes this screen may run now, as buttons: on its board, there
        in Home Assistant, and its profile says yes; `pin` on one the board
        guards. A scene it may not run is left out: a scene has nothing to read."""
        allowed, needs_pin = control_scope(board)
        if needs_pin and self._pin_hash() is None:
            allowed = allowed - needs_pin
        caller = f"panel:{panel.id}"
        out: list[dict[str, Any]] = []
        for entity, label in scenes_of(config, arrange.visible(tiles, states, now)):
            if len(out) >= MAX_SCENES:
                break
            state = states.get(entity)
            if state is None or state.get("state") in UNAVAILABLE:
                continue
            if not self.may_run(caller, entity, allowed):
                continue
            button = {"key": f"{SCENE_KEY}{entity}", "label": label or _name(states, entity)}
            if entity in needs_pin:
                button["pin"] = True
            out.append(button)
        return out

    def may_run(self, caller: str, entity: str, allowed: set[str]) -> bool:
        """Whether this screen may run this scene: a tile tap's own checks."""
        if entity not in allowed:
            return False
        try:
            self._ctx.services.check(caller, "scene", "turn_on", {}, {"entity_id": [entity]})
        except ServiceCallError:
            return False
        return True

    def may_switch(self, caller: str, entities: list[str], allowed: set[str]) -> bool:
        """Whether this screen may switch these: on its board, and its profile
        says yes to both verbs. (Whether a PIN is asked is the caller's.)"""
        if not entities or any(e not in allowed for e in entities):
            return False
        try:
            for on in (True, False):
                domain, service = toggle_call(entities, on)
                self._ctx.services.check(caller, domain, service, {}, {"entity_id": entities})
        except ServiceCallError:
            return False
        return True

    def _note(self, panel_id: str, *, shown: int, skipped: dict[str, int]) -> None:
        self._reports[panel_id] = {
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "shown": shown,
            "skipped": sum(skipped.values()),
            "skipped_kinds": dict(sorted(skipped.items())),
        }

    def _beat(self, panel_id: str) -> None:
        """The page's hello, once a minute: the admin's "browser seen" stamp."""
        last = self._heartbeat.get(panel_id)
        if last is not None and time.monotonic() - last < 60:
            return
        self._heartbeat[panel_id] = time.monotonic()
        try:
            self._ctx.panels.record_heartbeat(panel_id, source="browser")
        except Exception:  # noqa: BLE001 - a stamp is not worth a failed poll
            log.exception("basic_face_heartbeat_failed", panel_id=panel_id)

    # --- a tap ----------------------------------------------------------------------

    async def switch(
        self, panel: Panel, key: str, on: bool, pin: str | None = None
    ) -> dict[str, Any]:
        """Turn one of the page's own tiles on or off. The page names a tile
        of its board, never an entity: what it reaches is decided here. `pin`:
        what was typed on the page's pad, for a tile the board guards."""
        ctx = self._ctx
        locale = house_locale(ctx.appearance.get(), screen=panel.locale)
        refused = {"ok": False, "error": word(locale, "basic_not_allowed"), "code": "not_allowed"}
        board = board_of(ctx, panel)
        if board is None:
            return refused
        config = window_of(ctx, panel, board)
        tiles = config.get("tiles") or []
        states = ctx.states.get_many(
            {e for tile in tiles for e in tile_entities(tile)}
            | arrange.rule_entities(config.get("_rules"))
        )
        visible = {id(t) for t in arrange.visible(tiles, states, datetime.now())}
        tile = next((t for k, t in keyed(tiles) if k == key and id(t) in visible), None)
        if tile is None or tile_shape(tile) != "toggle":
            return refused
        entities = tile_entities(tile)
        allowed, needs_pin = control_scope(board)
        caller = f"panel:{panel.id}"
        if any(e not in allowed for e in entities):
            log.warning("basic_face_switch_not_allowed", caller=caller, entities=sorted(entities))
            return refused
        # A tap is proof of a person, as on the full screen (panel_ws/services.py).
        ctx.screens.note_activity(panel.id, source="service_call")
        domain, service = toggle_call(entities, on)

        async def call(pin: str | None = None, pin_hash: str | None = None) -> dict[str, Any]:
            return await self._call(
                locale, domain, service, entities, caller, pin=pin, pin_hash=pin_hash)

        if needs_pin & set(entities):
            # The profile before the PIN, as on the socket: a kid's screen is
            # told no, not asked for a PIN.
            try:
                ctx.services.check(caller, domain, service, {}, {"entity_id": entities})
            except ServiceCallError as exc:
                return {"ok": False, "error": exc.message, "code": exc.code}
            return await self._guarded(panel, locale, pin, call)
        return await call()

    async def _call(
        self, locale: str, domain: str, service: str, entities: list[str], caller: str,
        *, pin: str | None, pin_hash: str | None,
    ) -> dict[str, Any]:
        """One call through the funnel, answered in the page's words. A wrong
        PIN is raised (`PinRequired`) for `_guarded` to count."""
        # Whose PIN it is, for the audit trail once it was typed (#150).
        pin_user = getattr(self._pin_owner(), "id", None) if pin_hash is not None else None
        try:
            result = await self._ctx.services.call(
                domain, service, target={"entity_id": entities}, caller=caller,
                pin=pin, pin_hash=pin_hash, pin_user=pin_user,
            )
        except PinRequired:
            raise
        except ServiceCallError as exc:
            return {"ok": False, "error": exc.message, "code": exc.code}
        if not result.ok:
            return {"ok": False, "error": result.error or word(locale, "basic_failed"),
                    "code": result.code}
        return {"ok": True}


    async def run_scene(
        self, panel: Panel, key: str, pin: str | None = None
    ) -> dict[str, Any]:
        """Run one of the page's own scenes (#264): a tile tap's path. The
        key names a scene of the screen's board; anything else is refused."""
        ctx = self._ctx
        locale = house_locale(ctx.appearance.get(), screen=panel.locale)
        refused = {"ok": False, "error": word(locale, "basic_not_allowed"), "code": "not_allowed"}
        board = board_of(ctx, panel)
        if board is None or not key.startswith(SCENE_KEY):
            return refused
        entity = key[len(SCENE_KEY):]
        config = window_of(ctx, panel, board)
        tiles = config.get("tiles") or []
        states = ctx.states.get_many(
            {e for tile in tiles for e in tile_entities(tile)}
            | arrange.rule_entities(config.get("_rules"))
        )
        offered = {e for e, _label in scenes_of(
            config, arrange.visible(tiles, states, datetime.now()))}
        allowed, needs_pin = control_scope(board)
        caller = f"panel:{panel.id}"
        if entity not in offered or entity not in allowed:
            log.warning("basic_face_scene_not_allowed", caller=caller, entity=entity[:255])
            return refused
        ctx.screens.note_activity(panel.id, source="service_call")

        async def call(pin: str | None = None, pin_hash: str | None = None) -> dict[str, Any]:
            return await self._call(
                locale, "scene", "turn_on", [entity], caller, pin=pin, pin_hash=pin_hash)

        if entity in needs_pin:
            try:
                ctx.services.check(caller, "scene", "turn_on", {}, {"entity_id": [entity]})
            except ServiceCallError as exc:
                return {"ok": False, "error": exc.message, "code": exc.code}
            return await self._guarded(panel, locale, pin, call)
        return await call()


def faces_of(ctx: Any) -> BasicFaces:
    held = getattr(ctx, "_basic_faces", None)
    if held is None:
        held = BasicFaces(ctx)
        ctx._basic_faces = held  # noqa: SLF001
    return held


def is_attached(ctx: Any, panel_id: str) -> bool:
    """Whether this screen's basic page asked in the last two minutes."""
    faces = getattr(ctx, "_basic_faces", None)
    return faces is not None and faces.attached(panel_id)


def public(ctx: Any, panel: Any) -> dict[str, Any]:
    """What the admin's screen list adds for a screen on the basic page; nothing
    for every other screen (so their rows are as they were)."""
    faces = getattr(ctx, "_basic_faces", None)
    report = faces.report(panel.id) if faces is not None else None
    if report is None:
        return {}
    if ctx.directives.has_browser(panel.id):
        # The full screens run on it now (the iPad was updated, or replaced).
        faces.forget(panel.id)
        return {}
    return {"basic_face": {**report, "attached": faces.attached(panel.id)}}

