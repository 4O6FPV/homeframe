"""The Homeframe app's own updates, and its first download (#111, panels/app_update.py).

The app, with its device key (`X-Panel-Token`), as someone's personal app or
on any device the server has no ADB to:

  GET /api/agent/app-update        the newest build for this device's app, or none
  GET /api/agent/app-update/apk    that build

Anyone on the house's own network, or signed in (the admin's "Download the
app" on Add a screen, for a first install):

  GET /app/homeframe.apk           the same build

Only the tablet app's build (`app.homeframe.tablet`, the direct one) is ever
served: a device of another kind (a Pi, a browser, a TV) has none, and an app
from Google Play or the Amazon Appstore is updated by its store.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse

from homeframe.api.agent import _require_panel
from homeframe.auth.deps import _client_ip, current_user, get_context
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.models.panel import Panel
from homeframe.panels import android, app_update
from homeframe.rules.presence import classify_network

log = get_logger(__name__)

router = APIRouter(tags=["app-update"])

DOWNLOAD = "/api/agent/app-update/apk"


def _app_panel(request: Request, ctx: AppContext) -> Panel:
    """The asking device, when it is the Homeframe tablet app from outside a store."""
    panel = _require_panel(request, ctx)
    if panel.platform != "android":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There is no app build for this device.")
    if android.from_store(panel):
        raise HTTPException(status.HTTP_409_CONFLICT, android.store_says(panel))
    return panel


def _file(build: app_update.Build) -> FileResponse:
    return FileResponse(
        build.path,
        media_type=app_update.MEDIA_TYPE,
        filename=f"homeframe-{build.version_name}.apk",
        headers={"Cache-Control": "no-store", "X-Content-SHA256": build.sha256},
    )


@router.get("/api/agent/app-update")
def check(request: Request, ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    """`build`: the newest build of this device's app (its version, size and
    SHA-256, and where to download it), or null when the store holds none.
    Whether it is newer than what is installed is the app's to say."""
    _app_panel(request, ctx)
    build = app_update.newest()
    if build is None:
        return {"kind": "tablet", "build": None}
    return {"kind": "tablet", "build": {**build.offer(), "download": DOWNLOAD}}


@router.get(DOWNLOAD)
def download(request: Request, ctx: AppContext = Depends(get_context)) -> FileResponse:
    panel = _app_panel(request, ctx)
    build = app_update.newest()
    if build is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No app build is uploaded.")
    log.info("app_update_download", panel=panel.id, version=build.version_name)
    return _file(build)


@router.get("/app/homeframe.apk")
def public_download(
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
) -> FileResponse:
    """The app for a first install. Holds nothing secret (the same APK is a
    GitHub release's), but it is the house's server's to hand out: on its own
    network, as a pairing code is, or to someone signed in."""
    remote = classify_network(_client_ip(request), ctx.settings.trusted_local_networks) == "remote"
    if remote and user is None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Download the app on the home network, or sign in to Homeframe first.",
        )
    build = app_update.newest()
    if build is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No app build is uploaded.")
    return _file(build)
