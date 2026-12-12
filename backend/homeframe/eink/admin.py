"""The admin's E-ink page (Screens → E-ink): add, set up, preview, remove.

  GET    /api/eink/displays                 every display, the models, the sizes
  POST   /api/eink/claim                    add a waiting TRMNL by the code it shows
  POST   /api/eink/esphome                  add an ESPHome display: its key (once) and config
  POST   /api/eink/reader                   add a Kindle or Kobo running a TRMNL client: its
                                            key (once) and what to put in the client's config
  PATCH  /api/eink/displays/{id}            name, room, board, size, grays, refresh, notes
  DELETE /api/eink/displays/{id}
  POST   /api/eink/displays/{id}/key        a new key (ESPHome, an e-reader), shown once
  GET    /api/eink/displays/{id}/config.yaml?server=   its ESPHome config (key as !secret)
  GET    /api/eink/displays/{id}/preview.png           what it would show now
  GET    /api/eink/displays/{id}/log        what its firmware last logged (TRMNL)
  GET    /api/eink/preview.png?width&height&levels&dither&room_id&board_id&sample&locale
                                            a preview before a display exists
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.languages import validate_screen_locale
from homeframe.eink import esphome, readers
from homeframe.eink.dither import LEVELS
from homeframe.eink.models import (
    ID_PATTERN,
    MAX_NOTE_LENGTH,
    MAX_NOTES,
    MODELS,
    SIZES,
    EinkDisplay,
    RefreshSettings,
)
from homeframe.eink.render import MAX_SIZE, MIN_SIZE, Spec
from homeframe.eink.service import EinkService

router = APIRouter(prefix="/api/eink", tags=["eink-admin"])

ROOM = Field(default=None, max_length=64, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")


def service(request: Request) -> EinkService:
    return request.app.state.eink


def _display(eink: EinkService, display_id: str) -> EinkDisplay:
    display = eink.store.get(display_id)
    if display is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such display")
    return display


def _check_room_board(ctx: AppContext, room_id: str | None, board_id: str | None) -> None:
    if room_id and ctx.panels.get_room(room_id) is None and ctx.registry.get_area(room_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown room")
    if board_id and ctx.dashboards.get_published(board_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That board is not published")


@router.get("/displays")
def list_displays(
    request: Request, _admin: User = Depends(require_admin)
) -> dict:
    eink = service(request)
    return {
        "displays": [d.public() for d in eink.store.list()],
        "models": [
            {"id": m.id, "name": m.name, "protocol": m.protocol, "width": m.width,
             "height": m.height, "levels": m.levels, "note": m.note, "reader": m.reader}
            for m in MODELS.values()
        ],
        "esphome_models": sorted(esphome.BOARDS),
        # The e-reader clients (eink/readers.py): what each needs, and where it is.
        "reader_clients": readers.CLIENTS,
        "sizes": [{"width": w, "height": h} for w, h in SIZES],
        "defaults": RefreshSettings().model_dump(),
    }


class Placement(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    room_id: str | None = ROOM
    board_id: str | None = Field(default=None, max_length=64, pattern=ID_PATTERN)


class Claim(Placement):
    code: str = Field(min_length=4, max_length=12)
    levels: Literal[2, 4, 16] | None = None


@router.post("/claim")
def claim(
    body: Claim,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    eink = service(request)
    _check_room_board(ctx, body.room_id, body.board_id)
    settings = body.model_dump(exclude={"code"}, exclude_none=True)
    display = eink.store.claim(body.code, **settings)
    if display is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "No display is waiting with that code. Is it showing one?")
    ctx.audit.record(actor=admin.id, action="eink.add", target=display.id, request=request,
                     detail={"protocol": "trmnl"})
    return {"display": display.public()}


class AddEsphome(Placement):
    name: str = Field(min_length=1, max_length=128)
    model: Literal["reterminal_e1001", "waveshare_75_esp32"]
    server: str = Field(min_length=8, max_length=200)


@router.post("/esphome", status_code=status.HTTP_201_CREATED)
def add_esphome(
    body: AddEsphome,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    eink = service(request)
    _check_room_board(ctx, body.room_id, body.board_id)
    try:
        server = esphome.valid_server(body.server)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    display, key = eink.store.create_esphome(
        name=body.name, model=body.model,
        **body.model_dump(include={"room_id", "board_id"}, exclude_none=True),
    )
    ctx.audit.record(actor=admin.id, action="eink.add", target=display.id, request=request,
                     detail={"protocol": "esphome", "model": body.model})
    return {
        "display": display.public(),
        # The key, this once; the YAML names it as a secret.
        "key": key,
        "secrets": esphome.secrets_lines(display, key),
        "yaml": esphome.config_yaml(display, server),
    }


class AddReader(Placement):
    name: str = Field(min_length=1, max_length=128)
    model: str = Field(min_length=1, max_length=64)
    server: str = Field(min_length=8, max_length=200)


def _reader(model: str) -> readers.Reader:
    found = next((r for r in readers.READERS if r.id == model), None)
    if found is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown e-reader model")
    return found


@router.post("/reader", status_code=status.HTTP_201_CREATED)
def add_reader(
    body: AddReader,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """A Kindle or Kobo running a TRMNL client (eink/readers.py). Nothing is
    sent to it: the answer is what to put in the client's own config."""
    eink = service(request)
    reader = _reader(body.model)
    _check_room_board(ctx, body.room_id, body.board_id)
    try:
        server = esphome.valid_server(body.server)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    display, key = eink.store.create_reader(
        name=body.name, model=reader.id,
        **body.model_dump(include={"room_id", "board_id"}, exclude_none=True),
    )
    ctx.audit.record(actor=admin.id, action="eink.add", target=display.id, request=request,
                     detail={"protocol": "trmnl", "model": reader.id})
    return {
        "display": display.public(),
        # The key, this once, in the files the client reads.
        "key": key,
        "client": readers.CLIENTS[reader.client],
        "setup": readers.setup_for(reader, server=server, key=key, mac=display.mac or ""),
    }


class DisplayPatch(Placement):
    width: int | None = Field(default=None, ge=MIN_SIZE, le=MAX_SIZE)
    height: int | None = Field(default=None, ge=MIN_SIZE, le=MAX_SIZE)
    levels: Literal[2, 4, 16] | None = None
    dither: Literal["ordered", "floyd"] | None = None
    image_format: Literal["png", "bmp", "png8"] | None = None
    # The picture turned clockwise, for a reader on its side (EinkDisplay.rotation).
    rotation: Literal[0, 90, 180, 270] | None = None
    refresh: RefreshSettings | None = None
    # The band along the bottom (EinkDisplay checks the sizes). An empty
    # override clears it.
    notes: list[str] | None = Field(default=None, max_length=MAX_NOTES)
    note_override: str | None = Field(default=None, max_length=MAX_NOTE_LENGTH)
    # Its own language; "" goes back to the house's.
    locale: str | None = Field(default=None, max_length=35)
    large_text: bool | None = None
    # Explicit nulls clear these.
    clear_room: bool = False
    clear_board: bool = False


@router.patch("/displays/{display_id}")
def patch_display(
    display_id: str,
    body: DisplayPatch,
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    eink = service(request)
    display = _display(eink, display_id)
    _check_room_board(ctx, body.room_id, body.board_id)
    update = body.model_dump(exclude={"clear_room", "clear_board"}, exclude_none=True)
    if body.clear_room:
        update["room_id"] = None
    if body.clear_board:
        update["board_id"] = None
    try:
        changed = EinkDisplay.model_validate({**display.to_record(), **update})
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    eink.store.save(changed)
    return {"display": changed.public()}


@router.delete("/displays/{display_id}")
def delete_display(
    display_id: str, request: Request, _admin: User = Depends(require_admin)
) -> dict:
    eink = service(request)
    _display(eink, display_id)
    eink.store.delete(display_id)
    eink.forget(display_id)
    return {"deleted": display_id}


@router.post("/displays/{display_id}/key")
def new_key(
    display_id: str,
    request: Request,
    server: str = Query(..., min_length=8, max_length=200),
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    eink = service(request)
    display = _display(eink, display_id)
    model = MODELS.get(display.model)
    reader = _reader(display.model) if model is not None and model.reader else None
    if display.protocol != "esphome" and reader is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A TRMNL display gets its key at setup: reset it and add it again",
        )
    try:
        server = esphome.valid_server(server)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    display, key = eink.store.rotate_key(display)
    ctx.audit.record(actor=admin.id, action="eink.key", target=display.id, request=request)
    if reader is not None:
        return {
            "display": display.public(),
            "key": key,
            "client": readers.CLIENTS[reader.client],
            "setup": readers.setup_for(reader, server=server, key=key, mac=display.mac or ""),
        }
    return {
        "display": display.public(),
        "key": key,
        "secrets": esphome.secrets_lines(display, key),
        "yaml": esphome.config_yaml(display, server),
    }


@router.get("/displays/{display_id}/config.yaml")
def config_yaml(
    display_id: str,
    request: Request,
    server: str = Query(..., min_length=8, max_length=200),
    _admin: User = Depends(require_admin),
) -> Response:
    display = _display(service(request), display_id)
    if display.protocol != "esphome":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only ESPHome displays have a config")
    try:
        text = esphome.config_yaml(display, server)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return Response(text, media_type="text/yaml; charset=utf-8")


@router.get("/displays/{display_id}/preview.png")
async def preview_display(
    display_id: str,
    request: Request,
    sample: bool = False,
    _admin: User = Depends(require_admin),
) -> Response:
    eink = service(request)
    display = _display(eink, display_id)
    if sample:
        data, media_type = await eink.sample_image(
            Spec(display.width, display.height, display.levels, display.dither)
        )
    elif display.status == "pending":
        data, media_type = await eink.pairing_image(display)
    else:
        data, media_type, _ = await eink.face_image(display, fmt="png")
    return Response(data, media_type=media_type, headers={"Cache-Control": "no-store"})


@router.get("/displays/{display_id}/log")
def display_log(
    display_id: str, request: Request, _admin: User = Depends(require_admin)
) -> dict:
    eink = service(request)
    _display(eink, display_id)
    return {"log": eink.logs(display_id)}


@router.get("/preview.png")
async def preview(
    request: Request,
    width: int = Query(800, ge=MIN_SIZE, le=MAX_SIZE),
    height: int = Query(480, ge=MIN_SIZE, le=MAX_SIZE),
    levels: int = Query(2, description="2, 4 or 16"),
    dither: Literal["ordered", "floyd"] = "ordered",
    room_id: str | None = Query(None, max_length=64, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$"),
    board_id: str | None = Query(None, max_length=64, pattern=ID_PATTERN),
    sample: bool = False,
    locale: str | None = Query(None, max_length=35,
                               description="The display's own language (#95); unset: the house's"),
    large_text: bool = False,
    _admin: User = Depends(require_admin),
) -> Response:
    """A picture for a display not added yet: the house now, or the made-up one,
    in the language it would be given (`locale`: its words, dates and units)."""
    eink = service(request)
    if levels not in LEVELS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "levels is 2, 4 or 16")
    try:
        locale = validate_screen_locale(locale)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    spec = Spec(width, height, levels, dither)
    if sample:
        data, media_type = await eink.sample_image(spec, large_text=large_text)
    else:
        draft = EinkDisplay(
            id="preview", name="Preview", protocol="esphome", model="preview",
            width=width, height=height, levels=levels, dither=dither,
            room_id=room_id, board_id=board_id, locale=locale, large_text=large_text,
        )
        data, media_type, _ = await eink.face_image(draft, fmt="png")
    return Response(data, media_type=media_type, headers={"Cache-Control": "no-store"})
