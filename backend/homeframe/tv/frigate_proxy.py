"""Frigate's snapshots and events for a TV, through this server.

A TV reads Frigate directly when it can (tv/defaults.py camera_addresses). A
Frigate that asks for a sign-in (its authenticated port, or a proxy in front)
cannot be: a TV holds no Frigate login, and handing it one would put the
household's NVR password on every television. Then the TV is sent the
relative base `/api/tv/frigate`, and these two routes answer it with the
server's own signed-in Frigate client, for a TV that presents its token.
The paths are the ones the TV builds on any base: `<camera>/latest.webp?h=`
and `events?limit=`.

Live video for a TV whose player takes only HLS (an Apple TV: no RTSP, which
is what the Android TV app plays straight from go2rtc) is here too, whatever
Frigate's sign-in: `<camera>/live.m3u8` and the segments it names
(frigate/hls.py repackages go2rtc's restream, video copied as it is). A TV
gets only the cameras it shows (config.effective_cameras), the ones its
config lists.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import Response

from homeframe.frigate.client import FrigateError
from homeframe.frigate.hls import INIT, PLAYLIST_TYPE, SEGMENT, HlsBusy, HlsUnavailable
from homeframe.tv import config, defaults, tv_api
from homeframe.tv.tv_api import tv_for_token

router = APIRouter(prefix=defaults.TV_FRIGATE_PATH)


def _frigate() -> Any:
    client = defaults._frigate  # noqa: SLF001 - bound at startup with the rest of defaults
    config = defaults._frigate_config  # noqa: SLF001
    if client is None or config is None or config.get() is None:
        raise HTTPException(404, "Cameras need Frigate")
    return client


def _refuse_without_cameras(tv: dict[str, Any], path: str) -> None:
    """403 for a TV whose profile does not include the cameras (a Guest TV)."""
    if not tv_api.cameras_allowed(tv, path):
        raise HTTPException(403, "This TV's profile does not include the cameras")


async def _shown(tv: dict[str, Any]) -> list[str]:
    """The cameras this TV shows (config.effective_cameras), as its bundle lists them."""
    try:
        cfg = json.loads(tv["config"] or "{}")
    except ValueError:
        return []
    return config.effective_cameras(cfg, await defaults.frigate_cameras())


@router.get("/events")
async def events(
    limit: int = Query(20, ge=1, le=100), x_device_token: str | None = Header(None)
) -> list[dict[str, Any]]:
    """Frigate's latest events, of the cameras this TV shows only (the Android TV app
    kept to those itself; now the server does)."""
    tv = tv_for_token(x_device_token)
    _refuse_without_cameras(tv, f"{defaults.TV_FRIGATE_PATH}/events")
    try:
        found = await _frigate().events(limit=limit)
    except FrigateError as exc:
        raise HTTPException(502, str(exc)) from exc
    shown = set(await _shown(tv))
    return [e for e in found if isinstance(e, dict) and e.get("camera") in shown]


@router.get("/{camera}/latest.webp")
async def latest(
    camera: str, h: int | None = Query(None, ge=1, le=4320),
    x_device_token: str | None = Header(None),
) -> Response:
    tv = tv_for_token(x_device_token)
    if not camera or len(camera) > 128 or "/" in camera or ".." in camera:
        raise HTTPException(404)
    _refuse_without_cameras(tv, f"{defaults.TV_FRIGATE_PATH}/{camera}/latest.webp")
    client = _frigate()
    # A camera Frigate has, not only the ones this TV lists: a doorbell's pop-up and
    # "show the … camera" (voice, automations) open cameras outside its grid, and
    # each of those is checked against the TV's profile where it is sent.
    try:
        known = await client.camera(camera)
    except FrigateError as exc:
        raise HTTPException(503, str(exc)) from exc
    if known is None:
        raise HTTPException(404, "Frigate has no such camera")
    try:
        body, content_type = await client.snapshot(camera, height=h)
    except FrigateError as exc:
        raise HTTPException(502, str(exc)) from exc
    # Fresh every time: the TV polls it as its camera's still.
    return Response(body, media_type=content_type, headers={"Cache-Control": "no-store"})


# --- live video as HLS ------------------------------------------------------


async def _live_stream(token: str | None, camera: str) -> tuple[Any, str]:
    """The Frigate client and the go2rtc stream of `camera` for this TV, or
    the refusal: 401 without its token, 403 for a profile without the
    cameras, 404 for a camera it does not show
    (or that Frigate does not have), 503 while Frigate is not answering."""
    tv = tv_for_token(token)
    if not camera or len(camera) > 128 or "/" in camera or ".." in camera:
        raise HTTPException(404)
    _refuse_without_cameras(tv, f"{defaults.TV_FRIGATE_PATH}/{camera}/live")
    client = _frigate()
    if camera not in await _shown(tv):
        raise HTTPException(404, "This TV does not show that camera")
    try:
        known = await client.camera(camera)
    except FrigateError as exc:
        raise HTTPException(503, str(exc)) from exc
    stream = known and known.default_stream
    if not stream:
        raise HTTPException(404, "That camera has no live stream")
    return client, stream


@router.get("/{camera}/live.m3u8")
async def live_playlist(camera: str, x_device_token: str | None = Header(None)) -> Response:
    """The camera's live HLS playlist. The first request starts the stream and
    waits for its first segments; a player keeps it going by asking again."""
    client, stream = await _live_stream(x_device_token, camera)
    try:
        text = await client.hls.playlist(stream)
    except HlsBusy as exc:
        raise HTTPException(429, str(exc)) from exc
    except HlsUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc
    return Response(text, media_type=PLAYLIST_TYPE, headers={"Cache-Control": "no-store"})


@router.get("/{camera}/live/{name}")
async def live_segment(camera: str, name: str,
                       x_device_token: str | None = Header(None)) -> Response:
    if not (name == INIT or SEGMENT.match(name)):
        raise HTTPException(404)
    client, stream = await _live_stream(x_device_token, camera)
    try:
        body, media_type = await client.hls.segment(stream, name)
    except HlsUnavailable as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(body, media_type=media_type, headers={"Cache-Control": "no-store"})
