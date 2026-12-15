"""The week's meals — read, planned and shopped for, from a wall or a phone.

A sibling of `api/mealie.py` under the same prefix and the same rules:
`require_viewer` for everything a panel does (panels are viewers, and a meal
plan that 403s on the kitchen wall looks exactly like an empty week), admin
for where the shopping goes, and the Mealie token never leaves the server.

Dates come from the screen. A panel's "today" is the house's today as the
panel's clock has it, and a server in a container on UTC would otherwise move
tonight's dinner to tomorrow at five in the afternoon on the American west
coast. The server's own date is only the fallback.

The shopping list is Home Assistant's by default — the `todo.*` list the
board's Shopping list shows — or one of Mealie's own lists when the house
shops from Mealie's app (Setup → Connections → Mealie). Either way the week's
ingredients are compared with what is already on the list first, so pressing
the button twice does not put the onions on twice.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from homeframe.api.mealie import _fail
from homeframe.auth.deps import caller_of, entity_scope, get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.ha import picked
from homeframe.ha.errors import HAError, HANotConnected
from homeframe.mealie.client import MealieError
from homeframe.mealie.config import SHOPPING_TARGETS
from homeframe.mealie.mealplan import (
    SLOTS,
    dinner_on,
    entries_of,
    ingredient_items,
    shopping_lines,
    week,
)
from homeframe.models.dashboard import ENTITY_ID_RE

log = get_logger(__name__)

router = APIRouter(prefix="/api/mealie", tags=["mealie"])

#: The slots a planner offers. Mealie's later slots (snack, dessert, drink)
#: still show when somebody planned one in Mealie; a wall offers the four
#: every Mealie version has.
PLANNED_SLOTS = SLOTS[:4]
DEFAULT_LIST = "todo.shopping_list"
#: A week is seven days; a fortnight is the most a screen asks for at once.
MAX_DAYS = 14
#: Recipes read to build one shopping run — a week of three meals a day.
MAX_RECIPES = 21

ISO_DATE = r"^\d{4}-\d{2}-\d{2}$"


def _day(value: str | None) -> date:
    if not value:
        return date.today()
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail=f"Not a date: {value!r}") from exc


async def _entries(ctx: AppContext, start: date, end: date) -> list[dict]:
    try:
        body = await ctx.mealie.mealplans(start.isoformat(), end.isoformat())
    except MealieError as exc:
        raise _fail(exc) from exc
    return entries_of(body)


# --- reading the week ---------------------------------------------------------


@router.get("/mealplan")
async def read_week(
    start: str | None = Query(default=None, max_length=10),
    days: int = Query(default=7, ge=1, le=MAX_DAYS),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """`days` days from `start`, every day present, tonight's dinner apart.

    `available: false` rather than a 503 for a house with no Mealie, the same
    answer `/status` gives: the house menu hides the entry instead of opening
    a sheet that says "not configured" to somebody who never wanted it.
    """
    if not ctx.mealie_config.is_configured:
        return {"available": False}
    first = _day(start)
    entries = await _entries(ctx, first, first + timedelta(days=days - 1))
    return {
        "available": True,
        "slots": list(PLANNED_SLOTS),
        **week(entries, first, days),
    }


async def dinner_tonight(ctx: AppContext, day: date | None = None) -> dict | None:
    """Tonight's planned dinner, or None — for the evening screen and the
    morning brief. Never raises: a brief with no dinner line is still a brief."""
    if not ctx.mealie_config.is_configured:
        return None
    day = day or date.today()
    try:
        body = await ctx.mealie.mealplans(day.isoformat(), day.isoformat())
    except MealieError:
        return None
    return dinner_on(entries_of(body), day)


@router.get("/tonight")
async def read_tonight(
    day: str | None = Query(default=None, alias="date", max_length=10),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    if not ctx.mealie_config.is_configured:
        return {"available": False, "dinner": None}
    return {"available": True, "dinner": await dinner_tonight(ctx, _day(day))}


# --- planning -----------------------------------------------------------------


class PlanIn(BaseModel):
    date: str = Field(pattern=ISO_DATE)
    slot: str = Field(default="dinner", max_length=32)
    recipe_id: str = Field(default="", max_length=128)
    title: str = Field(default="", max_length=200)
    #: The entry this one takes the place of — choosing a different dinner
    #: for a day that has one. Removed only once the new one is in, so a
    #: failure leaves the old dinner rather than none.
    replace: str = Field(default="", max_length=128)


class ClearIn(BaseModel):
    id: str = Field(min_length=1, max_length=128)


@router.post("/mealplan")
async def plan_meal(
    body: PlanIn,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    if body.slot not in SLOTS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail=f"Not a meal: {body.slot!r}")
    if not body.recipe_id and not body.title.strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail="A meal needs a recipe or a name")
    try:
        created = await ctx.mealie.add_mealplan(
            body.date, body.slot, recipe_id=body.recipe_id, title=body.title.strip(),
        )
        if body.replace:
            await ctx.mealie.remove_mealplan(body.replace)
    except MealieError as exc:
        raise _fail(exc) from exc
    return {"ok": True, "id": str(created.get("id") or "")}


@router.post("/mealplan/clear")
async def clear_meal(
    body: ClearIn,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        await ctx.mealie.remove_mealplan(body.id)
    except MealieError as exc:
        raise _fail(exc) from exc
    return {"ok": True}


@router.get("/suggest")
async def suggest(
    exclude: str = Query(default="", max_length=4096),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """One recipe at random from the book, not one already planned this week.

    A suggestion, not a decision: the planner shows it and somebody presses
    "Use this". Mealie's own random endpoint writes the entry straight into
    the plan by its rules, which is a decision a wall should not take alone.
    """
    try:
        library = await ctx.mealie.search("", limit=100)
    except MealieError as exc:
        raise _fail(exc) from exc
    skip = {item for item in exclude.split(",") if item}
    pool = [item for item in library if item.get("slug") not in skip] or library
    return {"recipe": random.choice(pool) if pool else None}  # noqa: S311 - not security


# --- the shopping it implies ------------------------------------------------------


class ShoppingIn(BaseModel):
    start: str = Field(pattern=ISO_DATE)
    days: int = Field(default=7, ge=1, le=MAX_DAYS)
    #: The screen's today: a meal already eaten is not shopped for.
    today: str | None = Field(default=None, pattern=ISO_DATE)
    #: The list the screen's board shows, used when the admin named none.
    entity_id: str | None = Field(default=None, max_length=255)


async def _ha_items(ctx: AppContext, entity_id: str) -> list[str]:
    """The items still to buy on a Home Assistant list."""
    return [str(item.get("summary") or "") for item in await _ha_open_items(ctx, entity_id)]


async def _ha_open_items(ctx: AppContext, entity_id: str) -> list[dict]:
    """The items still to buy on a Home Assistant list, as it sends them
    (`summary`, `uid`), in the list's order."""
    try:
        result = await ctx.ha.send_command(
            "call_service", domain="todo", service="get_items",
            target={"entity_id": entity_id}, service_data={}, return_response=True,
        )
    except HANotConnected as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Home Assistant is not connected") from exc
    except HAError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    response = (result or {}).get("response", {}) if isinstance(result, dict) else {}
    items = (response.get(entity_id) or {}).get("items", []) if response else []
    return [
        item for item in items
        if isinstance(item, dict) and item.get("status") != "completed"
    ]


def _which_list(settings: dict, requested: str | None, scope: set[str] | None) -> str:
    """The admin's choice, else the screen's board's list, else HA's default.

    The screen's choice is checked against what that screen may see: a panel
    names the list its own board shows, and a device token cannot be used to
    write to some other list in the house.
    """
    if settings["entity"]:
        return settings["entity"]
    if requested and ENTITY_ID_RE.match(requested) and requested.startswith("todo."):
        if scope is None or requested in scope:
            return requested
    return DEFAULT_LIST


def _only_list(ctx: AppContext) -> str:
    """Home Assistant's one to-do list, when it has exactly one: `todo.shopping_list`
    is the Shopping List integration's name, which a house that keeps its lists
    elsewhere (Google Tasks, Todoist) does not have."""
    registry = ctx.registry
    if not registry.is_synced:
        return ""
    lists = sorted(e.entity_id for e in registry.search(domains=["todo"]))
    return lists[0] if len(lists) == 1 else ""


@router.post("/mealplan/shopping")
async def shop_for_week(
    body: ShoppingIn,
    ctx: AppContext = Depends(get_context),
    user: User = Depends(require_viewer),
    scope: set[str] | None = Depends(entity_scope),
) -> dict:
    first = _day(body.start)
    last = first + timedelta(days=body.days - 1)
    # From today on: last Monday's dinner was cooked, and its onions bought.
    from_day = max(first, _day(body.today))
    if from_day > last:
        return {"target": "", "list": "", "added": [], "already": [], "recipes": 0}
    entries = await _entries(ctx, from_day, last)
    slugs: list[str] = []
    for entry in entries:
        slug = (entry.get("recipe") or {}).get("slug")
        if slug and slug not in slugs:
            slugs.append(slug)
    wanted: list[dict[str, Any]] = []
    try:
        for slug in slugs[:MAX_RECIPES]:
            wanted.extend(ingredient_items(await ctx.mealie.recipe_raw(slug)))
    except MealieError as exc:
        raise _fail(exc) from exc

    settings = ctx.mealie_config.meal_settings()
    if settings["target"] == "mealie":
        try:
            list_id = settings["list_id"]
            if not list_id:
                lists = await ctx.mealie.shopping_lists()
                if not lists:
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                        detail="Mealie has no shopping list to add to")
                list_id = lists[0]["id"]
            lines = shopping_lines(wanted, await ctx.mealie.shopping_items(list_id))
            for text in lines["add"]:
                await ctx.mealie.add_shopping_item(list_id, text)
        except MealieError as exc:
            raise _fail(exc) from exc
        return {"target": "mealie", "list": list_id, "recipes": len(slugs), **lines}

    entity_id = _which_list(settings, body.entity_id, scope)
    if entity_id == DEFAULT_LIST and await picked.missing(ctx, [entity_id]):
        entity_id = _only_list(ctx) or entity_id
    if await picked.missing(ctx, [entity_id]):
        # Home Assistant answered a list it does not have with an error that came
        # back to the screen as a raw 502.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="There is no shopping list to add to: choose one in the admin, under "
            "Meal plan, or add a to-do list in Home Assistant.")
    lines = shopping_lines(wanted, await _ha_items(ctx, entity_id))
    added: list[str] = []
    for text in lines["add"]:
        result = await ctx.services.call(
            "todo", "add_item", target={"entity_id": entity_id},
            service_data={"item": text}, caller=caller_of(user),
        )
        if not result.ok:
            log.warning("mealplan_shopping_add_failed", entity_id=entity_id, error=result.error)
            if not added:
                raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                                    detail=result.error or "Could not add to the list")
            break
        added.append(text)
    return {"target": "home_assistant", "list": entity_id, "recipes": len(slugs),
            "added": added, "already": lines["already"]}


# --- where the shopping goes (admin) ---------------------------------------------


class MealSettingsIn(BaseModel):
    target: str = Field(default="home_assistant", max_length=32)
    entity: str = Field(default="", max_length=255)
    list_id: str = Field(default="", max_length=128)
    # Cook mode's "start fresh after"; absent keeps what is stored.
    cook_stale_hours: int | None = Field(default=None, ge=1, le=168)


@router.get("/meal-settings")
def read_meal_settings(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    return ctx.mealie_config.meal_settings()


@router.put("/meal-settings")
async def write_meal_settings(
    body: MealSettingsIn,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    if body.target not in SHOPPING_TARGETS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail=f"Not a shopping list kind: {body.target!r}")
    entity = body.entity.strip()
    if entity and not (ENTITY_ID_RE.match(entity) and entity.startswith("todo.")):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail="The list must be a todo.* entity")
    try:
        await picked.require(ctx, [entity])
    except picked.Missing as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail=str(exc)) from exc
    return ctx.mealie_config.save_meal_settings(
        target=body.target, entity=entity, list_id=body.list_id,
        cook_stale_hours=body.cook_stale_hours,
    )


@router.get("/shopping-lists")
async def read_shopping_lists(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    """Mealie's own lists, for the admin's choice of one."""
    try:
        return {"lists": await ctx.mealie.shopping_lists()}
    except MealieError as exc:
        raise _fail(exc) from exc
