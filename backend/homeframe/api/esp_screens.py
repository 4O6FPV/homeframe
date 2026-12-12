"""Small ESP32 touchscreens as room screens (#58; homeframe/esp).

The admin (Screens → Add a screen → Small touchscreen):

  GET    /api/esp/screens                    every screen, and the boards with a config
  POST   /api/esp/screens                    add one: its keys (once) and its ESPHome config
  PATCH  /api/esp/screens/{id}               name, room, board, language
  DELETE /api/esp/screens/{id}
  POST   /api/esp/screens/{id}/key?server=   a new key, shown once
  GET    /api/esp/screens/{id}/config.yaml?server=   its config again (keys as !secret)

The screen itself, once a minute, with its key in `X-Homeframe-Key`:

  GET    /api/esp/device/{id}/state          the date, the weather line, the alert, night

Nothing here sends anything to a device: the config is pasted into ESPHome.
"""

from __future__ import annotations

import asyncio
import base64
import re
import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from homeframe import __version__
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.locale import hour12 as clock_hour12
from homeframe.core.logging import get_logger
from homeframe.core.ratelimit import RateLimiter
from homeframe.core.timezone import house_zone_name
from homeframe.eink.data import room_name
from homeframe.eink.words import is_rtl
from homeframe.esp import config as esp_config
from homeframe.esp.boards import BOARDS, ESPHOME_VERSION
from homeframe.esp.config import Controls, Palette, Spec, tiles_of
from homeframe.esp.controls import controls_for
from homeframe.esp.models import ID_PATTERN, EspScreen
from homeframe.esp.state import screen_locale, state_for
from homeframe.esp.store import EspStore
from homeframe.themes import color as theme_color

log = get_logger(__name__)

router = APIRouter(tags=["esp-screens"])

ROOM = Field(default=None, max_length=64, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
HA_TIMEOUT = 8.0
# Wrong keys per client address.
_failures = RateLimiter(max_events=20, window_seconds=60.0)


def store_of(ctx: AppContext) -> EspStore:
    return EspStore(ctx.store)


def with_home_assistant(ctx: AppContext) -> bool:
    """Whether a screen here gets controls: only Home Assistant can be called
    from an ESPHome device."""
    return bool(ctx.ha_config.is_configured)


def _screen(ctx: AppContext, screen_id: str) -> EspScreen:
    screen = store_of(ctx).get(screen_id)
    if screen is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such screen")
    return screen


def _check_room_board(ctx: AppContext, room_id: str | None, board_id: str | None) -> None:
    if room_id and ctx.panels.get_room(room_id) is None and ctx.registry.get_area(room_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown room")
    if board_id and ctx.dashboards.get_published(board_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That board is not published")


def _server(url: str) -> str:
    try:
        return esp_config.valid_server(url)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


# --- the theme, as six colors --------------------------------------------------------


def _hex(value: Any, fallback: int) -> int:
    """A theme's color (`oklch(...)`, as themes say them, or `#rrggbb`) as 0xRRGGBB."""
    text = str(value or "").strip()
    if not text:
        return fallback
    try:
        if not text.startswith("#"):
            text = theme_color.hex_of(text)
        m = re.fullmatch(r"#([0-9a-fA-F]{6})(?:[0-9a-fA-F]{2})?", text)
    except Exception:  # noqa: BLE001 - a color nobody can read keeps the house's
        return fallback
    return int(m.group(1), 16) if m else fallback


def palette_of(theme: dict | None) -> Palette:
    """A compiled theme (themes/derive.py) as the screen wears it: its day
    stage's paper, card, ink and accent, and its corner. Anything the theme
    does not say as a plain color keeps the house's."""
    house = Palette()
    if not isinstance(theme, dict):
        return house
    day = (theme.get("stages") or {}).get("day") or {}
    radius = re.search(r"(\d+(?:\.\d+)?)px", str((theme.get("base") or {}).get("--hd-radius")))
    return Palette(
        bg=_hex(day.get("--hd-bg"), house.bg),
        surface=_hex(day.get("--hd-surface"), house.surface),
        text=_hex(day.get("--hd-text"), house.text),
        dim=_hex(day.get("--hd-text-dim"), house.dim),
        accent=_hex(day.get("--hd-accent"), house.accent),
        accent_ink=_hex(day.get("--hd-accent-ink"), house.accent_ink),
        alert=_hex(day.get("--hd-alert"), house.alert),
        alert_ink=_hex(day.get("--hd-alert-ink"), house.alert_ink),
        warn=house.warn,
        radius=min(24, round(float(radius.group(1)))) if radius else house.radius,
    )


def palette_for(ctx: AppContext, screen: EspScreen) -> Palette:
    themes = getattr(ctx, "themes", None)
    if themes is None:
        return Palette()
    try:
        return palette_of(themes.for_panel(panel_id=screen.id, room_id=screen.room_id))
    except Exception:  # noqa: BLE001 - a theme problem must never cost a config
        log.exception("esp: theme for %s could not be resolved", screen.id)
        return Palette()


# --- the config ----------------------------------------------------------------------


async def spec_for(ctx: AppContext, screen: EspScreen, server: str) -> Spec:
    """The screen's config, from the house as it is now."""
    with_ha = with_home_assistant(ctx)
    controls = Controls()
    if with_ha and screen.room_id:
        try:
            raw = await asyncio.wait_for(ctx.ha.send_command("get_states"), HA_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - the room's controls need Home Assistant
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Home Assistant is not reachable, and the config is written from the room's "
                "lights and scenes there. Try again when it is back.",
            ) from exc
        states = {s["entity_id"]: s for s in raw or [] if isinstance(s, dict) and "entity_id" in s}
        controls = controls_for(ctx, screen.room_id, screen.board_id, states)
    locale = screen_locale(ctx, screen)
    return Spec(
        id=screen.id, name=screen.name, model=screen.model, server=server,
        room=room_name(ctx, screen.room_id), hour12=clock_hour12(ctx.appearance.get(), locale),
        home_assistant=with_ha, controls=controls, palette=palette_for(ctx, screen),
        version=__version__, timezone=house_zone_name(),
    )


def summary(ctx: AppContext, screen: EspScreen, spec: Spec) -> dict[str, Any]:
    """What the config puts on the screen, for the admin to say in words."""
    controls = spec.controls if spec.home_assistant else Controls()
    lights, scenes, media = tiles_of(controls)
    house = str(ctx.appearance.get().locale or "")
    return {
        "home_assistant": spec.home_assistant,
        "lights": len(controls.lights),
        "light_tiles": [x.label for x in lights],
        "scenes": [x.label for x in scenes],
        "climate": controls.climate.label if controls.climate else None,
        "media": media.label if media else None,
        "controls": bool(controls),
        # A right-to-left house: this screen's few words are in English.
        "english_words": is_rtl(screen.locale or house),
    }


async def _config(ctx: AppContext, screen: EspScreen, server: str) -> tuple[str, dict[str, Any]]:
    spec = await spec_for(ctx, screen, server)
    return esp_config.config_yaml(spec), summary(ctx, screen, spec)


def _listing(ctx: AppContext) -> dict[str, Any]:
    return {
        "screens": [s.public() for s in store_of(ctx).list()],
        "boards": [
            {"id": b.id, "name": b.name, "width": b.width, "height": b.height, "note": b.note,
             "sources": [{"title": s.title, "url": s.url} for s in b.sources]}
            for b in BOARDS.values()
        ],
        "home_assistant": with_home_assistant(ctx),
        "esphome_version": ESPHOME_VERSION,
    }


@router.get("/api/esp/screens")
def list_screens(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict:
    return _listing(ctx)


class Placement(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    room_id: str | None = ROOM
    board_id: str | None = Field(default=None, max_length=64, pattern=ID_PATTERN)
    locale: str | None = Field(default=None, max_length=35)


class AddScreen(Placement):
    name: str = Field(min_length=1, max_length=128)
    model: str = Field(max_length=64)
    server: str = Field(min_length=8, max_length=200)


@router.post("/api/esp/screens", status_code=status.HTTP_201_CREATED)
async def add_screen(
    body: AddScreen,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    if body.model not in BOARDS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown board")
    _check_room_board(ctx, body.room_id, body.board_id)
    server = _server(body.server)
    try:
        draft = EspScreen(id="draft", **body.model_dump(exclude={"server"}, exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    # The config first: a house whose Home Assistant is down adds nothing.
    await spec_for(ctx, draft, server)
    screen, key = store_of(ctx).create(
        **body.model_dump(exclude={"server"}, exclude_none=True),
    )
    text, said = await _config(ctx, screen, server)
    ctx.audit.record(actor=admin.id, action="esp.add", target=screen.id, request=request,
                     detail={"model": body.model})
    # ESPHome's API key (32 random bytes): made here, shown once, never kept.
    api_key = base64.b64encode(secrets.token_bytes(32)).decode() if said["home_assistant"] else None
    return {
        "screen": screen.public(),
        "key": key,
        "secrets": esp_config.secrets_lines(screen.id, key, api_key),
        "yaml": text,
        "summary": said,
    }


class ScreenPatch(Placement):
    clear_room: bool = False
    clear_board: bool = False


@router.patch("/api/esp/screens/{screen_id}")
def patch_screen(
    screen_id: str,
    body: ScreenPatch,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    screen = _screen(ctx, screen_id)
    _check_room_board(ctx, body.room_id, body.board_id)
    update = body.model_dump(exclude={"clear_room", "clear_board"}, exclude_none=True)
    if body.clear_room:
        update["room_id"] = None
    if body.clear_board:
        update["board_id"] = None
    try:
        changed = EspScreen.model_validate({**screen.to_record(), **update})
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    store_of(ctx).save(changed)
    return {"screen": changed.public()}


@router.delete("/api/esp/screens/{screen_id}")
def delete_screen(
    screen_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    _screen(ctx, screen_id)
    store_of(ctx).delete(screen_id)
    ctx.audit.record(actor=admin.id, action="esp.remove", target=screen_id, request=request)
    return {"deleted": screen_id}


@router.post("/api/esp/screens/{screen_id}/key")
async def new_key(
    screen_id: str,
    request: Request,
    server: str = Query(..., min_length=8, max_length=200),
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    screen = _screen(ctx, screen_id)
    server = _server(server)
    text, said = await _config(ctx, screen, server)
    screen, key = store_of(ctx).rotate_key(screen)
    ctx.audit.record(actor=admin.id, action="esp.key", target=screen.id, request=request)
    return {
        "screen": screen.public(),
        "key": key,
        # Its Home Assistant API key is ESPHome's and stays as it is.
        "secrets": esp_config.secrets_lines(screen.id, key, None),
        "yaml": text,
        "summary": said,
    }


@router.get("/api/esp/screens/{screen_id}/config.yaml")
async def config_yaml(
    screen_id: str,
    server: str = Query(..., min_length=8, max_length=200),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> Response:
    screen = _screen(ctx, screen_id)
    text, _said = await _config(ctx, screen, _server(server))
    return Response(text, media_type="text/yaml; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{esp_config.device_name(screen.id)}.yaml"',
        "Cache-Control": "no-store",
    })


# --- the screen's own endpoint -------------------------------------------------------


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _rssi(value: str | None) -> int | None:
    try:
        number = int(float(value)) if value else None
    except ValueError:
        return None
    return number if number is not None and -127 <= number <= 0 else None


@router.get("/api/esp/device/{screen_id}/state")
async def device_state(screen_id: str, request: Request,
                       ctx: AppContext = Depends(get_context)) -> Response:
    store = store_of(ctx)
    screen = store.get(screen_id) if re.fullmatch(ID_PATTERN, screen_id) else None
    if not store.check_key(screen, request.headers.get(esp_config.KEY_HEADER)):
        if not _failures.check(_client(request)):
            return JSONResponse({"detail": "Too many attempts"}, status_code=429)
        log.warning("esp_screen_refused", screen_id=screen_id[:64], client=_client(request))
        return JSONResponse({"detail": "Unknown screen or wrong key"}, status_code=401)
    assert screen is not None
    firmware = (request.headers.get("x-firmware") or "").strip()[:64] or None
    screen = store.touch(screen, rssi=_rssi(request.headers.get("x-rssi")), firmware=firmware)
    return JSONResponse(await state_for(ctx, screen), headers={"Cache-Control": "no-store"})
