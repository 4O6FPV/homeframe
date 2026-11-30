"""Recipes — find one, read one.

`require_viewer`, because a panel on a wall has to be able to do both and
panels are viewers. Configuration is admin-only and the token never comes back
out: `GET /config` answers `has_token: true` and nothing more.

The image endpoint is a proxy rather than a redirect. A redirect would need the
Mealie token in a URL the browser can see, and a kitchen wall is the device in
the house most likely to be read over somebody's shoulder.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.mealie.client import MealieError
from homeframe.media import covers

log = get_logger(__name__)

router = APIRouter(prefix="/api/mealie", tags=["mealie"])


def _fail(error: MealieError) -> HTTPException:
    """One message, and it distinguishes the two failures that matter.

    "The token is wrong" sends somebody to the settings page; "Mealie is not
    answering" sends them to check a container. A single "recipes unavailable"
    would send them to the wrong one half the time.
    """
    text = str(error)
    code = (
        status.HTTP_503_SERVICE_UNAVAILABLE
        if "not configured" in text
        else status.HTTP_502_BAD_GATEWAY
    )
    return HTTPException(status_code=code, detail=text)


class MealieConfigIn(BaseModel):
    base_url: str = Field(min_length=1, max_length=512)
    token: str | None = Field(default=None, max_length=4096)


@router.get("/config")
def read_config(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    return ctx.mealie_config.to_public()


@router.put("/config")
def write_config(
    body: MealieConfigIn,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    ctx.mealie_config.save(body.base_url, token=body.token)
    return ctx.mealie_config.to_public()


@router.get("/status")
async def read_status(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """Whether the tab can work, and the version if it can.

    A panel asks this before it asks for anything else, so a Recipes tab on a
    house with no Mealie says so plainly rather than showing an empty list that
    looks like an empty library.
    """
    if not ctx.mealie_config.is_configured:
        return {"available": False, "version": ""}
    try:
        about = await ctx.mealie.about()
    except MealieError:
        return {"available": False, "version": ""}
    return {"available": True, "version": str(about.get("version", ""))}


@router.get("/recipes")
async def list_recipes(
    q: str = Query(default="", max_length=256),
    limit: int = Query(default=20, ge=1, le=60),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        return {"items": await ctx.mealie.search(q, limit=limit)}
    except MealieError as exc:
        raise _fail(exc) from exc


@router.get("/recipes/{slug}")
async def read_recipe(
    slug: str,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        return await ctx.mealie.recipe(slug)
    except MealieError as exc:
        raise _fail(exc) from exc


# Recipe pictures arrive at whatever size they were imported (1200x1800 seen)
# and a card draws them at about 400 px: forty full-size decodes held the
# kitchen wall's first frame of Recipes for 100 ms (traced 2026-11-02). Asked
# with `w`, the picture is shrunk once and kept (media/covers.py `shrunk`).
PICTURE_WIDTHS = (256, 512, 768, 1024, 1536)
KEEP_VERSIONED = "public, max-age=31536000, immutable"
KEEP_UNVERSIONED = "public, max-age=86400"


@router.get("/image/{recipe_id}")
async def read_image(
    recipe_id: str,
    w: int = Query(0, ge=0, le=4096),
    v: str = Query("", max_length=64),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> Response:
    try:
        if w:
            body = await covers.shrunk(
                f"mealie:{recipe_id}:{v}",
                w,
                ctx.settings.data_dir / "cache" / "mealie",
                lambda: _original(ctx, recipe_id),
                PICTURE_WIDTHS,
            )
            content_type = "image/jpeg"
        else:
            body, content_type = await ctx.mealie.image(recipe_id)
    except MealieError as exc:
        raise _fail(exc) from exc
    except covers.CoverError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    # `v` is Mealie's own tag for the picture, which changes when it does: a
    # versioned address never goes stale, so it is kept for a year. Without
    # it, a day still saves the Pi refetching thirty thumbnails per open.
    return Response(
        content=body,
        media_type=content_type,
        headers={"Cache-Control": KEEP_VERSIONED if v else KEEP_UNVERSIONED},
    )


async def _original(ctx: AppContext, recipe_id: str) -> bytes:
    body, _ = await ctx.mealie.image(recipe_id)
    return body
