"""The week's meals and the shopping they imply.

Three things are protected here. The two API generations: Mealie 2 moved
meal plans to `/api/households/…` and Mealie 1 kept them on `/api/groups/…`,
and a house on either must get its week. The shape: seven days, every day
present, meals in eating order, tonight's dinner findable. And the shopping:
two recipes wanting an onion is one line, and an onion already on the list is
not added again.
"""

from __future__ import annotations

from datetime import date

import httpx
import pytest

from homeframe.mealie.client import Mealie, MealieNotFound, api_generation
from homeframe.mealie.mealplan import (
    dinner_on,
    entries_of,
    ingredient_items,
    ingredient_key,
    normalise_entry,
    shopping_lines,
    week,
)

REAL_ASYNC_CLIENT = httpx.AsyncClient


class Conn:
    base_url = "https://recipes.example"
    token = "tok"  # noqa: S105 - a fake


def answered_by(monkeypatch, handler):
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        "homeframe.mealie.client.httpx.AsyncClient",
        lambda **kwargs: REAL_ASYNC_CLIENT(**{**kwargs, "transport": transport}),
    )


def entry(day, slot="dinner", name="Soup", slug="soup", entry_id="e1", **extra):
    return {"id": entry_id, "date": day, "entryType": slot, "title": "", "text": "",
            "recipeId": f"id-{slug}",
            "recipe": {"id": f"id-{slug}", "slug": slug, "name": name}, **extra}


# --- which API ------------------------------------------------------------------

@pytest.mark.parametrize(("version", "generation"), [
    ("v1.12.0", "groups"),
    ("v1.0.0beta-5", "groups"),
    ("v2.0.0", "households"),
    ("3.7.0", "households"),
    ("nightly", "households"),
    ("", "households"),
])
def test_the_generation_follows_the_version(version, generation):
    assert api_generation(version) == generation


async def test_mealie_1_is_asked_on_the_group(monkeypatch):
    seen = []

    async def handler(request):
        seen.append(request.url.path)
        if request.url.path == "/api/app/about":
            return httpx.Response(200, json={"version": "v1.12.0"})
        return httpx.Response(200, json={"items": [entry("2026-11-02")]})

    answered_by(monkeypatch, handler)
    body = await Mealie(lambda: Conn()).mealplans("2026-11-02", "2026-11-08")
    assert seen[-1] == "/api/groups/mealplans"
    assert len(entries_of(body)) == 1


async def test_mealie_2_and_later_are_asked_on_the_household(monkeypatch):
    seen = []

    async def handler(request):
        seen.append((request.url.path, dict(request.url.params)))
        if request.url.path == "/api/app/about":
            return httpx.Response(200, json={"version": "3.7.0"})
        return httpx.Response(200, json={"items": []})

    answered_by(monkeypatch, handler)
    await Mealie(lambda: Conn()).mealplans("2026-11-02", "2026-11-08")
    path, params = seen[-1]
    assert path == "/api/households/mealplans"
    assert params["start_date"] == "2026-11-02"
    assert params["end_date"] == "2026-11-08"


async def test_the_version_is_asked_once(monkeypatch):
    abouts = []

    async def handler(request):
        if request.url.path == "/api/app/about":
            abouts.append(1)
            return httpx.Response(200, json={"version": "3.7.0"})
        return httpx.Response(200, json={"items": []})

    answered_by(monkeypatch, handler)
    client = Mealie(lambda: Conn())
    await client.mealplans("2026-11-02", "2026-11-08")
    await client.mealplans("2026-11-09", "2026-11-15")
    assert len(abouts) == 1


async def test_an_old_mealie_with_an_odd_version_falls_back_to_the_group(monkeypatch):
    seen = []

    async def handler(request):
        seen.append(request.url.path)
        if request.url.path == "/api/app/about":
            return httpx.Response(200, json={"version": "develop"})
        if request.url.path.startswith("/api/households"):
            return httpx.Response(404, json={"detail": "Not Found"})
        return httpx.Response(200, json={"items": []})

    answered_by(monkeypatch, handler)
    client = Mealie(lambda: Conn())
    await client.mealplans("2026-11-02", "2026-11-08")
    assert seen[-1] == "/api/groups/mealplans"
    # Remembered: the next call goes straight to the group.
    seen.clear()
    await client.remove_mealplan("e1")
    assert seen == ["/api/groups/mealplans/e1"]


async def test_a_missing_entry_does_not_flip_a_current_mealie_to_the_old_api(monkeypatch):
    async def handler(request):
        if request.url.path == "/api/app/about":
            return httpx.Response(200, json={"version": "3.7.0"})
        if request.url.path == "/api/households/mealplans/gone":
            return httpx.Response(404, json={"detail": "Not Found"})
        if request.url.path.startswith("/api/groups"):
            return httpx.Response(404, json={"detail": "Not Found"})
        return httpx.Response(200, json={"items": []})

    answered_by(monkeypatch, handler)
    with pytest.raises(MealieNotFound):
        await Mealie(lambda: Conn()).remove_mealplan("gone")


async def test_planning_a_dinner_sends_the_entry_mealie_expects(monkeypatch):
    sent = []

    async def handler(request):
        if request.url.path == "/api/app/about":
            return httpx.Response(200, json={"version": "v2.8.0"})
        sent.append((request.method, request.url.path, request.content))
        return httpx.Response(201, json={"id": "new-1"})

    answered_by(monkeypatch, handler)
    created = await Mealie(lambda: Conn()).add_mealplan("2026-11-03", "dinner", recipe_id="r-9")
    method, path, content = sent[0]
    assert (method, path) == ("POST", "/api/households/mealplans")
    assert b'"recipeId":"r-9"' in content.replace(b" ", b"")
    assert b'"entryType":"dinner"' in content.replace(b" ", b"")
    assert created["id"] == "new-1"


async def test_a_delete_with_no_body_is_not_an_error(monkeypatch):
    async def handler(request):
        if request.url.path == "/api/app/about":
            return httpx.Response(200, json={"version": "3.0.0"})
        return httpx.Response(204)

    answered_by(monkeypatch, handler)
    await Mealie(lambda: Conn()).remove_mealplan("e1")


async def test_mealies_own_list_reads_only_what_is_still_to_buy(monkeypatch):
    async def handler(request):
        if request.url.path == "/api/app/about":
            return httpx.Response(200, json={"version": "3.0.0"})
        return httpx.Response(200, json={"id": "l1", "listItems": [
            {"display": "2 Onions", "checked": False},
            {"note": "Milk", "checked": True},
            {"food": {"name": "Garlic"}, "checked": False},
        ]})

    answered_by(monkeypatch, handler)
    assert await Mealie(lambda: Conn()).shopping_items("l1") == ["2 Onions", "Garlic"]


# --- the week's shape -----------------------------------------------------------

def test_both_answer_shapes_are_read():
    assert len(entries_of({"items": [entry("2026-11-02")]})) == 1
    assert len(entries_of([entry("2026-11-02")])) == 1
    assert entries_of({"detail": "nope"}) == []


def test_an_entry_carries_its_recipe_as_a_card_would():
    shaped = normalise_entry(entry("2026-11-02T00:00:00", name="Chili", slug="chili"))
    assert shaped["date"] == "2026-11-02"
    assert shaped["slot"] == "dinner"
    assert shaped["title"] == "Chili"
    assert shaped["recipe"]["slug"] == "chili"
    assert shaped["recipe"]["image"] == "/api/mealie/image/id-chili"


def test_a_meal_with_only_words_is_kept_and_an_empty_one_is_not():
    words = normalise_entry({"id": "x", "date": "2026-11-02", "entryType": "dinner",
                             "title": "Leftovers", "recipe": None})
    assert words["title"] == "Leftovers"
    assert words["recipe"] is None
    assert normalise_entry({"id": "y", "date": "2026-11-02", "entryType": "lunch"}) is None


def test_every_day_is_there_and_meals_are_in_eating_order():
    entries = entries_of([
        entry("2026-11-02", "dinner", "Chili", "chili", "a"),
        entry("2026-11-02", "breakfast", "Oats", "oats", "b"),
        entry("2026-11-04", "side", "Salad", "salad", "c"),
        entry("2026-11-04", "lunch", "Wraps", "wraps", "d"),
    ])
    shaped = week(entries, date(2026, 11, 2))
    assert [day["date"] for day in shaped["days"]] == [
        "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05",
        "2026-11-06", "2026-11-07", "2026-11-08",
    ]
    assert [m["slot"] for m in shaped["days"][0]["meals"]] == ["breakfast", "dinner"]
    assert shaped["days"][1]["meals"] == []
    assert [m["slot"] for m in shaped["days"][2]["meals"]] == ["lunch", "side"]
    assert shaped["end"] == "2026-11-08"


def test_tonights_dinner_is_the_dinner_not_the_lunch():
    entries = entries_of([
        entry("2026-11-02", "lunch", "Wraps", "wraps", "a"),
        entry("2026-11-02", "dinner", "Chili", "chili", "b"),
        entry("2026-11-03", "dinner", "Soup", "soup", "c"),
    ])
    assert dinner_on(entries, date(2026, 11, 2))["title"] == "Chili"
    assert dinner_on(entries, date(2026, 11, 4)) is None


# --- the shopping ---------------------------------------------------------------

@pytest.mark.parametrize(("line", "key"), [
    ("2 cups onions, diced", "onion"),
    ("1 Onion", "onion"),
    ("½ tsp ground cumin", "ground cumin"),
    ("3 cloves garlic (minced)", "garlic"),
    ("1 (14 oz) can tomatoes", "tomato"),
    ("2 large potatoes", "potato"),
    ("Berries", "berry"),
    ("1 lb ground beef", "ground beef"),
    ("Hummus", "hummus"),
    ("", ""),
])
def test_the_thing_a_line_is_about(line, key):
    assert ingredient_key(line) == key


def test_a_structured_ingredient_is_matched_by_its_food():
    items = ingredient_items({"recipeIngredient": [
        {"quantity": 2, "unit": {"name": "cups"}, "food": {"name": "chicken stock"}, "note": ""},
        {"display": "1 onion, diced", "food": {"name": "onion"}},
        {"note": "a pinch of salt"},
        {"note": "Salt"},
        {"title": "For the sauce"},
    ]})
    assert [(i["key"], i["text"]) for i in items] == [
        ("chicken stock", "2 cups chicken stock"),
        ("onion", "1 onion, diced"),
    ]


def test_the_pantry_is_not_shopped_for():
    items = ingredient_items({"recipeIngredient": [
        {"note": "Salt"}, {"note": "1 cup water"}, {"food": {"name": "Black pepper"}},
    ]})
    assert items == []


def test_two_recipes_wanting_onions_is_one_line_by_name():
    wanted = (
        ingredient_items({"recipeIngredient": [{"note": "1 onion"}, {"note": "2 cups rice"}]})
        + ingredient_items({"recipeIngredient": [{"note": "2 onions, sliced"}]})
    )
    lines = shopping_lines(wanted, [])
    assert lines["add"] == ["Onion", "2 cups rice"]
    assert lines["already"] == []


def test_what_is_already_on_the_list_is_not_added_again():
    wanted = ingredient_items({"recipeIngredient": [
        {"note": "2 onions"}, {"note": "1 lb ground beef"}, {"note": "Tortillas"},
    ]})
    lines = shopping_lines(wanted, ["Onion", "tortillas", ""])
    assert lines["add"] == ["1 lb ground beef"]
    assert lines["already"] == ["2 onions", "Tortillas"]


def test_nothing_wanted_is_nothing_added():
    assert shopping_lines([], ["Milk"]) == {"add": [], "already": []}
