"""Meals to groceries: a recipe's or a week's ingredients, reviewed and sent
to the shopping list, grouped by aisle.

Two steps, because a list nobody checked is a list with a second bag of
flour on it. `POST /review` reads the recipes and answers what would be
added: the same thing from several recipes as one line with its amounts
summed (groceries/parse.py), each with its aisle, ticked unless the house
always has it or it is on the list already. `POST /add` then writes what the
screen kept ticked, in the house's aisle order.

None of the list kinds has sections (a Home Assistant to-do list, one of
Homeframe's own, one kept in a task manager, a Mealie list), so the list
stays flat and other apps read it as before; each item's aisle is kept beside
the list (groceries/store.py) and `/api/ha/todo` hands it to Homeframe's own
list views.

`GET /share` is the list as it is shopped, to hand to somebody else or a
delivery app as text: what is still to buy, under its aisles in the house's
order (the screens and the admin write the words, in their language).

`require_viewer` for what a screen does, admin for the house's settings, the
same split as the meal plan (api/mealplan.py), whose choice of list this
follows.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from homeframe.api.mealie import _fail
from homeframe.api.mealplan import (
    DEFAULT_LIST,
    ISO_DATE,
    MAX_DAYS,
    MAX_RECIPES,
    _day,
    _entries,
    _ha_items,
    _only_list,
)
from homeframe.auth.deps import caller_of, entity_scope, get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.groceries.aisles import AISLES, aisle_for, in_aisle_order, item_key
from homeframe.groceries.parse import Line, ingredient_lines, is_staple, merge
from homeframe.ha import picked
from homeframe.mealie.client import MealieError
from homeframe.models.dashboard import ENTITY_ID_RE

log = get_logger(__name__)

router = APIRouter(prefix="/api/groceries", tags=["groceries"])

MAX_ITEMS = 200
#: A list longer than this is shared up to here (nobody shops 500 lines).
MAX_SHARED = 400


def _is_list(entity_id: str | None) -> bool:
    return bool(entity_id and ENTITY_ID_RE.match(entity_id) and entity_id.startswith("todo."))


def _list_name(ctx: AppContext, entity_id: str) -> str:
    state = ctx.states.get(entity_id)
    attributes = state.get("attributes") if isinstance(state, dict) else None
    name = (attributes or {}).get("friendly_name")
    return str(name or entity_id.removeprefix("todo.").replace("_", " ").capitalize())


async def _lists(
    ctx: AppContext, requested: str | None, scope: set[str] | None, board: str | None = None,
) -> tuple[str, list[dict[str, str]], str]:
    """`(target, lists, chosen)`: the lists this caller may send to, and the one
    to offer first.

    A screen may send to the lists its boards show, the admin's list and the
    house's default; a person's session to any list. The first offered is the
    one picked on the sheet (`requested`), then the one used last time, the
    admin's, the screen's own (`board`), the default.
    """
    settings = ctx.mealie_config.meal_settings()
    remembered = ctx.groceries.read()["last_list"]
    if settings["target"] == "mealie":
        try:
            lists = [{"id": str(item["id"]), "name": str(item.get("name") or "Mealie")}
                     for item in await ctx.mealie.shopping_lists()]
        except MealieError as exc:
            raise _fail(exc) from exc
        ids = [item["id"] for item in lists]
        chosen = next((c for c in (requested, remembered, settings["list_id"]) if c in ids),
                      ids[0] if ids else "")
        return "mealie", lists, chosen

    registry = ctx.registry
    known = (
        sorted(e.entity_id for e in registry.search(domains=["todo"], include_local=True))
        if registry.is_synced else []
    )
    allowed = [e for e in known if scope is None or e in scope]
    fallback = settings["entity"] or DEFAULT_LIST
    if fallback == DEFAULT_LIST and await picked.missing(ctx, [fallback]):
        fallback = _only_list(ctx) or fallback
    # A list the registry does not hold (a YAML one) still counts when Home
    # Assistant has it; a screen may only name one of its own.
    named = [c for c in (requested, remembered, board)
             if _is_list(c) and (scope is None or c in scope)]
    extra = [c for c in dict.fromkeys([*named, fallback]) if c not in allowed]
    gone = set(await picked.missing(ctx, extra)) if extra else set()
    allowed += [c for c in extra if c not in gone]
    chosen = next(
        (c for c in (requested, remembered, settings["entity"], board) if c and c in allowed),
        "",
    ) or (fallback if fallback in allowed else (allowed[0] if allowed else ""))
    return "home_assistant", [{"id": e, "name": _list_name(ctx, e)} for e in allowed], chosen


async def _on_list(ctx: AppContext, target: str, list_id: str) -> set[str]:
    """What the unticked items already on the list are."""
    if not list_id:
        return set()
    if target == "mealie":
        try:
            existing = await ctx.mealie.shopping_items(list_id)
        except MealieError as exc:
            raise _fail(exc) from exc
    else:
        existing = await _ha_items(ctx, list_id)
    keys = {item_key(text) for text in existing}
    keys.discard("")
    return keys


# --- review -------------------------------------------------------------------


class ReviewIn(BaseModel):
    #: One recipe (its slug), or the planned meals of `days` days from `start`.
    recipe: str = Field(default="", max_length=255)
    start: str | None = Field(default=None, pattern=ISO_DATE)
    days: int = Field(default=7, ge=1, le=MAX_DAYS)
    #: The screen's today: a meal already eaten is not shopped for.
    today: str | None = Field(default=None, pattern=ISO_DATE)
    #: The list somebody picked on the sheet; else the one offered first.
    list_id: str = Field(default="", max_length=255, alias="list")
    #: The list the screen's board shows.
    entity_id: str | None = Field(default=None, max_length=255)


async def _wanted(ctx: AppContext, body: ReviewIn) -> tuple[list[Line], int]:
    slugs: list[str] = []
    if body.recipe:
        slugs = [body.recipe]
    elif body.start:
        first = _day(body.start)
        last = first + timedelta(days=body.days - 1)
        from_day = max(first, _day(body.today))
        if from_day <= last:
            for entry in await _entries(ctx, from_day, last):
                slug = (entry.get("recipe") or {}).get("slug")
                if slug and slug not in slugs:
                    slugs.append(slug)
    else:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail="Name a recipe or a week")
    lines: list[Line] = []
    try:
        for slug in slugs[:MAX_RECIPES]:
            lines.extend(ingredient_lines(await ctx.mealie.recipe_raw(slug)))
    except MealieError as exc:
        raise _fail(exc) from exc
    return lines, len(slugs)


@router.post("/review")
async def review(
    body: ReviewIn,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
    scope: set[str] | None = Depends(entity_scope),
) -> dict:
    """What "Add ingredients to the list" would add. Nothing is written."""
    if not ctx.mealie_config.is_configured:
        return {"available": False}
    lines, recipes = await _wanted(ctx, body)
    target, lists, chosen = await _lists(ctx, body.list_id, scope, body.entity_id)
    have = await _on_list(ctx, target, chosen)
    state = ctx.groceries.read()
    items = []
    for item in merge(lines):
        staple = is_staple(item["key"], state["staples"])
        already = item["key"] in have
        items.append({
            "key": item["key"], "name": item["name"], "text": item["text"],
            "amount": item["amount"],
            "aisle": aisle_for(item["key"], state["overrides"]),
            "staple": staple, "already": already,
            "checked": not staple and not already,
        })
    return {
        "available": True, "target": target, "lists": lists, "list": chosen,
        "recipes": recipes, "aisles": state["aisle_order"],
        "items": in_aisle_order(items, state["aisle_order"]),
    }


# --- add ----------------------------------------------------------------------


class ItemIn(BaseModel):
    text: str = Field(min_length=1, max_length=255)
    key: str = Field(default="", max_length=255)
    aisle: str = Field(default="other", max_length=32)


class AddIn(BaseModel):
    list_id: str = Field(min_length=1, max_length=255, alias="list")
    items: list[ItemIn] = Field(max_length=MAX_ITEMS)
    entity_id: str | None = Field(default=None, max_length=255)


@router.post("/add")
async def add(
    body: AddIn,
    ctx: AppContext = Depends(get_context),
    user: User = Depends(require_viewer),
    scope: set[str] | None = Depends(entity_scope),
) -> dict:
    """The reviewed items onto the list, in the house's aisle order."""
    target, lists, _chosen = await _lists(ctx, body.list_id, scope)
    if body.list_id not in {item["id"] for item in lists}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="There is no shopping list to add to: choose one in the admin, under "
            "Meal plan, or add a to-do list in Home Assistant.")
    state = ctx.groceries.read()
    items: list[dict[str, Any]] = [
        {"text": " ".join(item.text.split()), "key": item.key,
         "aisle": item.aisle if item.aisle in AISLES else "other"}
        for item in body.items if item.text.strip()
    ]
    items = in_aisle_order(items, state["aisle_order"])
    added: list[dict[str, Any]] = []
    if target == "mealie":
        try:
            for item in items:
                await ctx.mealie.add_shopping_item(body.list_id, item["text"])
                added.append(item)
        except MealieError as exc:
            if not added:
                raise _fail(exc) from exc
            log.warning("groceries_add_failed", target=target, error=str(exc))
    else:
        for item in items:
            result = await ctx.services.call(
                "todo", "add_item", target={"entity_id": body.list_id},
                service_data={"item": item["text"]}, caller=caller_of(user),
            )
            if not result.ok:
                log.warning("groceries_add_failed", entity_id=body.list_id, error=result.error)
                if not added:
                    raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                                        detail=result.error or "Could not add to the list")
                break
            added.append(item)
    if added:
        ctx.groceries.record_added(body.list_id, added)
    return {"target": target, "list": body.list_id, "added": [item["text"] for item in added],
            "failed": len(items) - len(added)}


# --- share -------------------------------------------------------------------


@router.get("/share")
async def share(
    list_id: str = Query(default="", max_length=255, alias="list"),
    entity_id: str = Query(default="", max_length=255),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
    scope: set[str] | None = Depends(entity_scope),
) -> dict:
    """What is still to buy on a list, by aisle, for "Share the list".

    `entity_id`: the Home Assistant list a screen's sheet shows. Without it,
    the shopping list meals go to (`list` picks another of those), the same
    choice as "Add ingredients to the list". Nothing is written.
    """
    if entity_id:
        if not _is_list(entity_id) or (scope is not None and entity_id not in scope):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="There is no such list here")
        target, chosen = "home_assistant", entity_id
        lists = [{"id": entity_id, "name": _list_name(ctx, entity_id)}]
    else:
        target, lists, chosen = await _lists(ctx, list_id or None, scope)
    name = next((item["name"] for item in lists if item["id"] == chosen), "")
    texts: list[str] = []
    if chosen:
        if target == "mealie":
            try:
                texts = await ctx.mealie.shopping_items(chosen)
            except MealieError as exc:
                raise _fail(exc) from exc
        else:
            texts = await _ha_items(ctx, chosen)
    groups = ctx.groceries.by_aisle(chosen, texts[:MAX_SHARED])
    return {
        "target": target, "lists": lists, "list": chosen, "name": name,
        "count": sum(len(group["items"]) for group in groups), "groups": groups,
    }


# --- a list's aisles, and the house's settings -------------------------------------


class MoveIn(BaseModel):
    entity_id: str = Field(max_length=255)
    item: str = Field(min_length=1, max_length=512)
    aisle: str = Field(max_length=32)


@router.post("/aisle")
def move_item(
    body: MoveIn,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """An item moved to another aisle on a screen, remembered for next time."""
    if body.aisle not in AISLES or not _is_list(body.entity_id):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail=f"Not an aisle: {body.aisle!r}")
    ctx.groceries.move(body.entity_id, body.item, body.aisle)
    return {"ok": True}


class SettingsIn(BaseModel):
    staples: list[str] | None = Field(default=None, max_length=100)
    aisle_order: list[str] | None = Field(default=None, max_length=32)
    #: Per list: "auto" (aisles once it has had a meal's ingredients), "on", "off".
    grouping: dict[str, str] | None = None


@router.get("/settings")
def read_settings(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    return ctx.groceries.public()


@router.put("/settings")
def write_settings(
    body: SettingsIn,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    for list_id, mode in (body.grouping or {}).items():
        if not _is_list(list_id) or mode not in ("auto", "on", "off"):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                                detail=f"Not a list setting: {list_id!r}")
    if body.aisle_order is not None and any(a not in AISLES for a in body.aisle_order):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail="Not an aisle")
    return ctx.groceries.save_settings(
        staples=body.staples, aisle_order=body.aisle_order, grouping=body.grouping)
