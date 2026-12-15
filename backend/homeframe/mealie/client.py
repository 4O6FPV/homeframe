"""Mealie's REST API, reduced to the two questions a kitchen wall asks.

The Recipes tab used to be an `iframe` pointing at Mealie's own web interface.
That fails on a wall panel for a reason no amount of styling fixes: the frame
is cross-origin, so the runtime cannot see what has focus inside it and cannot
deliver a keystroke to it. Typing therefore had to be smuggled in through the
panel's screen agent over DevTools, and when the agent was not running — which
is how this surfaced — the keyboard simply did not come up.

Reading the API instead removes the whole class of problem. The input is ours,
so our own on-screen keyboard works; the type is ours, so the page matches the
rest of the house; and nobody has to log into a website on a wall.

Two calls were all a kitchen needed at first: *find me something* and *show
me that one*. The week's meal plan came next (`mealplan.py` shapes it): what
is for dinner tonight, a recipe put in a day's slot or taken out of it, and
the week's ingredients sent to the shopping list. Browsing categories and
editing recipes are still things you do sitting down, on a phone or a laptop.
"""

from __future__ import annotations

import re
from urllib.parse import quote

import httpx
import structlog

log = structlog.get_logger(__name__)

#: Mealie paginates, and a wall is not a place to page through 32 results.
DEFAULT_PER_PAGE = 20


class MealieError(RuntimeError):
    """Mealie could not answer. Carries something a person could act on."""


class MealieNotFound(MealieError):
    """A 404: the path is not there — on Mealie 1, every household path."""


def api_generation(version: str) -> str:
    """`households` for Mealie 2 and later, `groups` for Mealie 1.

    Mealie 2 moved meal plans and shopping lists from the group to the
    household (`/api/households/mealplans`, was `/api/groups/mealplans`); the
    shapes did not change, only the prefix. `/api/app/about` says "v1.12.0" on
    one and "3.7.0" on another. Anything that will not parse (a nightly, a
    fork) is taken to be current, and the client falls back to the group
    prefix by itself if the household one answers 404.
    """
    match = re.match(r"^\s*v?(\d+)", str(version or ""))
    if match and int(match.group(1)) < 2:
        return "groups"
    return "households"


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _servings(raw: dict) -> str:
    """How much this makes, from whichever of the two fields has it.

    Mealie carries both: `recipeYield` is free text a person typed ("4-6",
    "one 9-inch tart") and `recipeServings` is a number a scraper found. This
    kitchen's library has the second and an empty first, so preferring the
    prose alone silently printed nothing on every card.

    The number arrives as a float, and "serves 10.0" is a machine talking.
    """
    prose = _text(raw.get("recipeYield"))
    # A yield has to carry a quantity to be a yield. This library has a recipe
    # whose `recipeYield` is the bare word "pieces", and the card read "serves
    # pieces" — a unit with nothing in front of it says less than nothing.
    if prose and any(char.isdigit() for char in prose):
        return prose
    count = raw.get("recipeServings")
    if isinstance(count, (int, float)) and count > 0:
        return str(int(count)) if float(count).is_integer() else str(count)
    return ""


def _picture(recipe_id: str, tag: str) -> str:
    if not recipe_id:
        return ""
    return f"/api/mealie/image/{recipe_id}" + (f"?v={quote(tag)}" if tag else "")


def normalise_summary(raw: dict) -> dict:
    """A search hit, reduced to what a row shows.

    Mealie returns a great deal per recipe — nutrition, tools, settings, the
    original URL, timestamps. A row shows a name, a line under it and a
    thumbnail, so that is what crosses the wire. The panel is on a Pi and the
    kitchen's library is 32 recipes today and may be 300 later.
    """
    slug = _text(raw.get("slug"))
    recipe_id = _text(raw.get("id"))
    minutes = _text(raw.get("totalTime")) or _text(raw.get("performTime"))
    return {
        "id": recipe_id or slug,
        "slug": slug,
        "name": _text(raw.get("name")) or "Untitled",
        "description": _text(raw.get("description")),
        # Keyed by id, not slug: Mealie files a recipe's picture under its UUID
        # (`/api/media/recipes/<uuid>/images/…`), and the slug 404s. A recipe
        # with no id gets no picture rather than a broken one.
        # `v` is Mealie's tag for the picture (it changes when the picture
        # does), so the address can be cached for good (api/mealie.py).
        "image": _picture(recipe_id, _text(raw.get("image"))),
        "time": minutes,
        "servings": _servings(raw),
    }


def normalise_recipe(raw: dict) -> dict:
    """A whole recipe: what it is, what goes in, and what to do.

    Ingredients arrive either as a structured quantity/unit/food triple or as a
    free-text `note`, depending on how the recipe was imported — a scraped site
    gives one, somebody typing gives the other. Both have to render as a line,
    so the display string is built here rather than in the widget, where it
    would have to be built twice (once for the list, once for the step view).
    """
    ingredients = []
    for item in raw.get("recipeIngredient") or []:
        if not isinstance(item, dict):
            continue
        note = _text(item.get("note"))
        display = _text(item.get("display"))
        if display:
            ingredients.append(display)
            continue
        quantity = item.get("quantity")
        unit = item.get("unit") or {}
        food = item.get("food") or {}
        parts = [
            _text(str(quantity)) if quantity not in (None, "", 0) else "",
            _text(unit.get("name") if isinstance(unit, dict) else ""),
            _text(food.get("name") if isinstance(food, dict) else ""),
            note,
        ]
        line = " ".join(part for part in parts if part)
        if line:
            ingredients.append(line)

    steps = []
    for step in raw.get("recipeInstructions") or []:
        if not isinstance(step, dict):
            continue
        body = _text(step.get("text"))
        if body:
            steps.append({"title": _text(step.get("title")), "text": body})

    summary = normalise_summary(raw)
    summary.update({
        "ingredients": ingredients,
        "steps": steps,
        # Mealie's own words for how long and how much, printed as given: a
        # recipe that says "about 40 minutes" should not be rounded into "40".
        "prep": _text(raw.get("prepTime")),
        "cook": _text(raw.get("cookTime")),
        "total": _text(raw.get("totalTime")),
    })
    return summary


class Mealie:
    """A thin, honest reader.

    Credentials are read per call rather than captured, so re-pointing Mealie
    in the admin takes effect without a restart — the same contract the Music
    Assistant and Frigate clients follow.
    """

    def __init__(self, credentials) -> None:
        self._credentials = credentials
        # Which API generation each address speaks, learned once: the version
        # does not change under a running server often enough to ask per call.
        self._generations: dict[str, str] = {}

    def _conn(self) -> tuple[str, str]:
        conn = self._credentials()
        base = (getattr(conn, "base_url", "") or "").rstrip("/")
        token = getattr(conn, "token", "") or ""
        if not base or not token:
            raise MealieError("Mealie is not configured")
        return base, token

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        body: dict | list | None = None,
    ) -> dict | list:
        base, token = self._conn()
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.request(
                    method,
                    f"{base}{path}",
                    params=params or {},
                    json=body,
                    headers={"Authorization": f"Bearer {token}"},
                )
        except httpx.HTTPError as error:
            raise MealieError(f"Could not reach Mealie: {error}") from error
        if response.status_code == 401:
            raise MealieError("Mealie rejected the API token")
        if response.status_code == 404:
            raise MealieNotFound("Mealie does not have that")
        if response.status_code >= 400:
            raise MealieError(f"Mealie returned {response.status_code}")
        # A delete answers with nothing, or with the thing it deleted.
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError as error:
            raise MealieError("Mealie sent something that was not JSON") from error

    async def _get(self, path: str, params: dict | None = None) -> dict:
        return await self._request("GET", path, params=params)

    async def about(self) -> dict:
        """Version and reachability, for the status endpoint."""
        return await self._get("/api/app/about")

    async def search(self, query: str = "", *, limit: int = DEFAULT_PER_PAGE) -> list[dict]:
        """Recipes matching a query — or the library itself when there is none.

        An empty query returning the library is the same call the music tab
        makes and for the same reason: a screen that opens on an empty box and
        a prompt to type is a surface asking a question instead of offering an
        answer. On a wall you want to see what you have.
        """
        params: dict[str, object] = {"page": 1, "perPage": limit}
        if query.strip():
            params["search"] = query.strip()
        else:
            # Newest first when nobody has asked for anything: the thing you
            # just saved is overwhelmingly the thing you are walking over to
            # cook.
            params["orderBy"] = "created_at"
            params["orderDirection"] = "desc"
        body = await self._get("/api/recipes", params)
        items = body.get("items") if isinstance(body, dict) else None
        if not isinstance(items, list):
            return []
        return [normalise_summary(item) for item in items if isinstance(item, dict)]

    async def recipe(self, slug: str) -> dict:
        """One recipe, whole."""
        if not slug.strip():
            raise MealieError("No recipe asked for")
        return normalise_recipe(await self._get(f"/api/recipes/{slug.strip()}"))

    async def image(self, recipe_id: str) -> tuple[bytes, str]:
        """A recipe's picture, fetched server-side.

        Proxied rather than linked because the panel must not hold a Mealie
        token: an <img> pointing straight at Mealie would need the credential
        in a URL the browser can see, and a wall panel is the one device in the
        house most likely to be looked at by somebody who does not live here.
        """
        base, token = self._conn()
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                response = await client.get(
                    f"{base}/api/media/recipes/{recipe_id}/images/min-original.webp",
                    headers={"Authorization": f"Bearer {token}"},
                )
        except httpx.HTTPError as error:
            raise MealieError(f"Could not reach Mealie: {error}") from error
        if response.status_code >= 400:
            raise MealieError("No picture for that recipe")
        return response.content, response.headers.get("content-type", "image/webp")

    # --- the meal plan and the shopping list (`mealplan.py` shapes these) ----

    async def _scoped(
        self, method: str, path: str, *, params: dict | None = None,
        body: dict | list | None = None,
    ) -> dict | list:
        """A household-or-group call: `path` is what follows the prefix.

        The generation comes from the version Mealie reports; a household path
        that 404s is retried on the group and the answer remembered, so a
        Mealie 1 whose version string did not parse still works.
        """
        base, _token = self._conn()
        generation = self._generations.get(base)
        if generation is None:
            about = await self.about()
            version = str(about.get("version", "")) if isinstance(about, dict) else ""
            generation = api_generation(version)
            self._generations[base] = generation
        try:
            return await self._request(method, f"/api/{generation}{path}", params=params, body=body)
        except MealieNotFound:
            # Only fall back when the *collection* is missing on this
            # generation and present on the other; a 404 on one entry is just
            # that entry, and must not flip the house to the old API.
            if generation != "households" or not await self._has_collection("groups", path):
                raise
            self._generations[base] = "groups"
            return await self._request(method, f"/api/groups{path}", params=params, body=body)

    async def _has_collection(self, generation: str, path: str) -> bool:
        root = "/" + path.strip("/").split("/")[0]
        if root == "/shopping":
            root = "/shopping/lists"
        try:
            await self._request("GET", f"/api/{generation}{root}", params={"perPage": 1})
        except MealieError:
            return False
        return True

    async def mealplans(self, start: str, end: str) -> dict | list:
        """Every planned meal from `start` to `end` (ISO dates), raw."""
        return await self._scoped("GET", "/mealplans", params={
            "start_date": start, "end_date": end, "page": 1, "perPage": -1,
        })

    async def add_mealplan(
        self, day: str, slot: str, *, recipe_id: str = "", title: str = "",
    ) -> dict:
        """A recipe (or a bare title) in one day's slot."""
        body: dict[str, object] = {"date": day, "entryType": slot, "title": title, "text": ""}
        if recipe_id:
            body["recipeId"] = recipe_id
        result = await self._scoped("POST", "/mealplans", body=body)
        return result if isinstance(result, dict) else {}

    async def remove_mealplan(self, entry_id: str) -> None:
        await self._scoped("DELETE", f"/mealplans/{entry_id}")

    async def recipe_raw(self, slug: str) -> dict:
        """One recipe as Mealie has it, for its structured ingredients."""
        result = await self._get(f"/api/recipes/{slug}")
        return result if isinstance(result, dict) else {}

    async def shopping_lists(self) -> list[dict]:
        """The house's own shopping lists in Mealie, by id and name."""
        body = await self._scoped("GET", "/shopping/lists", params={"page": 1, "perPage": -1})
        items = body.get("items") if isinstance(body, dict) else body
        return [
            {"id": str(item.get("id")), "name": _text(item.get("name")) or "Shopping list"}
            for item in items or []
            if isinstance(item, dict) and item.get("id")
        ]

    async def shopping_entries(self, list_id: str) -> list[dict]:
        """What is still to buy on one Mealie list (a checked item is bought),
        in Mealie's own order: `{text, label, raw}`, `label` the name of the
        item's Mealie label (or its food's), `raw` the item as Mealie sent it."""
        body = await self._scoped("GET", f"/shopping/lists/{list_id}")
        items = body.get("listItems") if isinstance(body, dict) else None
        out = []
        rows = [item for item in items or [] if isinstance(item, dict)]
        for item in sorted(rows, key=_position):
            if item.get("checked"):
                continue
            food = item.get("food") if isinstance(item.get("food"), dict) else {}
            text = _text(item.get("display")) or _text(item.get("note")) or _text(food.get("name"))
            if text:
                out.append({"text": text, "label": _label_name(item) or _label_name(food),
                            "raw": item})
        return out

    async def shopping_items(self, list_id: str) -> list[str]:
        """What is still to buy on one Mealie list, as text."""
        return [entry["text"] for entry in await self.shopping_entries(list_id)]

    async def labels(self) -> list[dict]:
        """The house's Mealie labels (what Mealie groups a shopping list by):
        `{id, name}`. Kept for the whole group on Mealie 1 and 2 alike."""
        body = await self._get("/api/groups/labels", {"page": 1, "perPage": -1})
        items = body.get("items") if isinstance(body, dict) else body
        return [
            {"id": str(item.get("id")), "name": _text(item.get("name"))}
            for item in items or []
            if isinstance(item, dict) and item.get("id") and _text(item.get("name"))
        ]

    async def add_shopping_item(self, list_id: str, text: str, label_id: str = "") -> None:
        body: dict[str, object] = {
            "shoppingListId": list_id, "note": text, "quantity": 0, "checked": False,
            "isFood": False,
        }
        if label_id:
            body["labelId"] = label_id
        await self._scoped("POST", "/shopping/items", body=body)

    async def update_shopping_items(self, items: list[dict]) -> None:
        """Items already on a list, written back whole with what changed (their
        `position`, a `labelId`): Mealie's bulk update."""
        if items:
            await self._scoped("PUT", "/shopping/items", body=items)


def _position(item: dict) -> float:
    value = item.get("position")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def _label_name(holder: dict) -> str:
    label = holder.get("label") if isinstance(holder, dict) else None
    return _text(label.get("name")) if isinstance(label, dict) else ""
