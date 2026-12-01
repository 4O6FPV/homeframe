"""The Mealie reader.

What matters here is not the HTTP — it is one GET with a bearer token — but
the shape of what comes back. Mealie stores an ingredient two different ways
depending on how the recipe arrived: a site that was scraped gives a structured
quantity/unit/food triple, and a person typing gives a free-text note. A kitchen
wall has to print a line either way, and it must never print a line that is
half a line ("2 " because the food name was missing).

The other thing protected here is that a misconfiguration reads as a
misconfiguration. "Mealie is not configured" and "Mealie rejected the API
token" are different sentences because they need different actions, and a wall
panel is the worst possible place to guess which one happened.
"""

from __future__ import annotations

import httpx
import pytest

from homeframe.mealie.client import Mealie, MealieError, normalise_recipe, normalise_summary


class Conn:
    def __init__(self, base_url="https://recipes.example", token="tok"):
        self.base_url = base_url
        self.token = token


#: The real class, captured before anything patches it. `client.py` does
#: `import httpx` and reaches through the module, so patching
#: `homeframe.mealie.client.httpx.AsyncClient` patches httpx itself — and a
#: replacement that constructs an `httpx.AsyncClient` then constructs itself.
REAL_ASYNC_CLIENT = httpx.AsyncClient


def answered_by(monkeypatch, handler):
    """Make every httpx call in the client come back from `handler`."""
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        "homeframe.mealie.client.httpx.AsyncClient",
        lambda **kwargs: REAL_ASYNC_CLIENT(**{**kwargs, "transport": transport}),
    )


# --- what a line says -------------------------------------------------------

def test_a_scraped_ingredient_becomes_one_readable_line():
    recipe = normalise_recipe({
        "slug": "soup",
        "name": "Soup",
        "recipeIngredient": [
            {"quantity": 2, "unit": {"name": "cups"}, "food": {"name": "stock"}, "note": ""},
        ],
    })
    assert recipe["ingredients"] == ["2 cups stock"]


def test_a_typed_ingredient_is_printed_as_typed():
    recipe = normalise_recipe({
        "slug": "soup", "name": "Soup",
        "recipeIngredient": [{"note": "a good glug of olive oil"}],
    })
    assert recipe["ingredients"] == ["a good glug of olive oil"]


def test_mealies_own_display_string_wins_when_it_has_one():
    recipe = normalise_recipe({
        "slug": "soup", "name": "Soup",
        "recipeIngredient": [
            {"display": "1 lb Italian sausage", "quantity": 1, "food": {"name": "sausage"}},
        ],
    })
    assert recipe["ingredients"] == ["1 lb Italian sausage"]


def test_an_ingredient_with_nothing_in_it_is_dropped_not_printed_blank():
    recipe = normalise_recipe({
        "slug": "soup", "name": "Soup",
        "recipeIngredient": [{"quantity": None, "unit": None, "food": None, "note": ""}, "junk"],
    })
    assert recipe["ingredients"] == []


def test_a_step_with_no_text_is_not_a_step():
    """An empty instruction still renders as a numbered <li>, so a recipe with
    a trailing blank step reads as "and then step 5: (nothing)"."""
    recipe = normalise_recipe({
        "slug": "s", "name": "S",
        "recipeInstructions": [{"title": "", "text": "Chop."}, {"title": "Rest", "text": "  "}],
    })
    assert recipe["steps"] == [{"title": "", "text": "Chop."}]


def test_time_and_servings_are_printed_as_mealie_has_them():
    """Both are free text in Mealie. A recipe that hedges keeps hedging —
    rounding "about 40 minutes" to 40 invents a precision nobody claimed."""
    summary = normalise_summary({
        "slug": "s", "name": "S", "totalTime": "about 40 minutes", "recipeYield": "4-6",
    })
    assert summary["time"] == "about 40 minutes"
    assert summary["servings"] == "4-6"


def test_servings_fall_back_to_the_number_when_nobody_typed_the_prose():
    """Every recipe in this house has an empty `recipeYield` and a numeric
    `recipeServings`, so reading only the prose printed nothing on every card
    in the library — a whole field silently missing, and no test could see it
    because the field was legitimately empty."""
    assert normalise_summary({"slug": "s", "recipeServings": 10.0})["servings"] == "10"


def test_a_serving_count_is_not_read_out_as_a_float():
    """"serves 10.0" is a machine talking."""
    assert "." not in normalise_summary({"slug": "s", "recipeServings": 4.0})["servings"]


def test_a_recipe_that_makes_nothing_says_nothing():
    assert normalise_summary({"slug": "s", "recipeServings": 0.0})["servings"] == ""
    assert normalise_summary({"slug": "s"})["servings"] == ""


def test_a_yield_with_no_quantity_in_it_is_not_a_yield():
    """This library has a recipe whose `recipeYield` is the bare word "pieces".
    The card read "serves pieces" — a unit with nothing in front of it."""
    assert normalise_summary({"slug": "s", "recipeYield": "pieces"})["servings"] == ""
    assert normalise_summary(
        {"slug": "s", "recipeYield": "pieces", "recipeServings": 8.0},
    )["servings"] == "8"


def test_the_prose_wins_when_there_is_prose():
    assert normalise_summary(
        {"slug": "s", "recipeYield": "one 9-inch tart", "recipeServings": 8.0},
    )["servings"] == "one 9-inch tart"


def test_a_nameless_recipe_still_has_something_to_click():
    assert normalise_summary({"slug": "x"})["name"] == "Untitled"


def test_the_picture_is_our_url_not_mealies():
    """The panel must never hold a Mealie token, so the image is proxied by us
    and the recipe's own media URL never reaches the browser."""
    summary = normalise_summary({"slug": "zuppa", "id": "e8fc6941-ede0"})
    assert summary["image"] == "/api/mealie/image/e8fc6941-ede0"


def test_the_picture_is_keyed_by_id_because_the_slug_404s():
    """Mealie files a picture under the recipe's UUID, not its slug. Keying on
    the slug returned 404 for every recipe in the house — and a card with a
    gray rectangle where a photograph should be looks like a slow network."""
    assert "zuppa" not in normalise_summary({"slug": "zuppa", "id": "abc"})["image"]


def test_a_recipe_with_no_id_gets_no_picture_rather_than_a_broken_one():
    assert normalise_summary({"name": "S"})["image"] == ""


# --- failure modes a wall can act on ---------------------------------------

@pytest.mark.asyncio
async def test_an_unconfigured_mealie_says_so_before_making_a_request():
    made = Mealie(lambda: Conn(base_url="", token=""))
    with pytest.raises(MealieError, match="not configured"):
        await made.search("soup")


@pytest.mark.asyncio
async def test_a_base_url_with_no_token_is_also_unconfigured():
    made = Mealie(lambda: Conn(token=""))
    with pytest.raises(MealieError, match="not configured"):
        await made.search("soup")


@pytest.mark.asyncio
async def test_a_rejected_token_is_distinguishable_from_a_server_that_is_down(monkeypatch):
    calls = []

    async def handler(request):
        calls.append(request)
        return httpx.Response(401, json={"detail": "nope"})

    answered_by(monkeypatch, handler)
    with pytest.raises(MealieError, match="rejected the API token"):
        await Mealie(lambda: Conn()).search("soup")
    assert calls, "the call was made — a 401 is Mealie's answer, not ours"


@pytest.mark.asyncio
async def test_a_server_that_cannot_be_reached_names_the_network(monkeypatch):
    async def handler(request):
        raise httpx.ConnectError("no route to host")

    answered_by(monkeypatch, handler)
    with pytest.raises(MealieError, match="Could not reach Mealie"):
        await Mealie(lambda: Conn()).search("")


@pytest.mark.asyncio
async def test_a_login_page_instead_of_json_is_reported_as_such(monkeypatch):
    """Point the base URL at a reverse proxy that wants a session and you get
    200 OK and HTML. A JSON parse error deep in a stack trace is not something
    somebody standing in a kitchen can act on."""
    async def handler(request):
        return httpx.Response(200, text="<html>Sign in</html>")

    answered_by(monkeypatch, handler)
    with pytest.raises(MealieError, match="not JSON"):
        await Mealie(lambda: Conn()).search("")


# --- the two calls ----------------------------------------------------------

@pytest.mark.asyncio
async def test_an_empty_query_asks_for_the_library_newest_first(monkeypatch):
    seen = {}

    async def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"items": [{"slug": "a", "name": "A"}]})

    answered_by(monkeypatch, handler)
    out = await Mealie(lambda: Conn()).search("")
    assert [item["name"] for item in out] == ["A"]
    # No `search` term at all: a screen that opens on an empty box asks a
    # question instead of offering an answer.
    assert "search=" not in seen["url"]
    assert "orderBy=created_at" in seen["url"]
    assert seen["auth"] == "Bearer tok"


@pytest.mark.asyncio
async def test_a_query_is_passed_through_trimmed(monkeypatch):
    seen = {}

    async def handler(request):
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"items": []})

    answered_by(monkeypatch, handler)
    await Mealie(lambda: Conn()).search("  zuppa  ")
    assert "search=zuppa" in seen["url"]


@pytest.mark.asyncio
async def test_a_body_that_is_not_a_page_of_items_is_no_recipes_not_a_crash(monkeypatch):
    async def handler(request):
        return httpx.Response(200, json={"detail": "something else entirely"})

    answered_by(monkeypatch, handler)
    assert await Mealie(lambda: Conn()).search("") == []


@pytest.mark.asyncio
async def test_asking_for_no_recipe_is_refused_rather_than_fetching_the_index():
    with pytest.raises(MealieError, match="No recipe"):
        await Mealie(lambda: Conn()).recipe("   ")


def test_the_picture_address_carries_mealies_version_tag():
    """Mealie's `image` tag changes when the picture does, so a versioned
    address can be cached for good and still never shows an old picture."""
    summary = normalise_summary({"slug": "zuppa", "id": "e8fc", "image": "Kp3x"})
    assert summary["image"] == "/api/mealie/image/e8fc?v=Kp3x"
