"""Frigate's snapshots and events for a TV, through this server.

A TV reads Frigate directly when it can (tv/defaults.py camera_addresses). A
Frigate that asks for a sign-in (its authenticated port, or a proxy in front)
cannot be: a TV holds no Frigate login, and handing it one would put the
household's NVR password on every television. Then the TV is sent the
relative base `/api/tv/frigate`, and these two routes answer it with the
server's own signed-in Frigate client, for a TV that presents its token.
The paths are the ones the TV builds on any base: `<camera>/latest.webp?h=`
and `events?limit=`.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import Response

from homeframe.frigate.client import FrigateError
from homeframe.tv import defaults
from homeframe.tv.tv_api import tv_for_token

router = APIRouter(prefix=defaults.TV_FRIGATE_PATH)


def _frigate() -> Any:
    client = defaults._frigate  # noqa: SLF001 - bound at startup with the rest of defaults
    config = defaults._frigate_config  # noqa: SLF001
    if client is None or config is None or config.get() is None:
        raise HTTPException(404, "Cameras need Frigate")
    return client


@router.get("/events")
async def events(
    limit: int = Query(20, ge=1, le=100), x_device_token: str | None = Header(None)
) -> list[dict[str, Any]]:
    tv_for_token(x_device_token)
    try:
        return await _frigate().events(limit=limit)
    except FrigateError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/{camera}/latest.webp")
async def latest(
    camera: str, h: int | None = Query(None, ge=1, le=4320),
    x_device_token: str | None = Header(None),
) -> Response:
    tv_for_token(x_device_token)
    if not camera or len(camera) > 128 or "/" in camera or ".." in camera:
        raise HTTPException(404)
    try:
        body, content_type = await _frigate().snapshot(camera, height=h)
    except FrigateError as exc:
        raise HTTPException(502, str(exc)) from exc
    # Fresh every time: the TV polls it as its camera's still.
    return Response(body, media_type=content_type, headers={"Cache-Control": "no-store"})
