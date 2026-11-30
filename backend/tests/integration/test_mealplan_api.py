"""The meal-plan endpoints.

What matters: a panel can read the week and plan it (panels are viewers); a
house with no Mealie reads as "no meal plan", not an error; replacing a dinner
never leaves the day with none; and the week's ingredients reach the right
list once — Home Assistant's by default, Mealie's own when the admin says so —
without repeating what is already on it. No real Mealie is called: the client
is replaced by a fake, and Home Assistant is the test double.
"""

from __future__ import annotations

import pytest

from homeframe.mealie.client import MealieError
from tests.conftest import AdminClient, without_session
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha

TOKEN = "eyJhbGciOi.not-a-real-one.signature"  # noqa: S105 - a fake, on purpose


def planned(entry_id, day, slot, slug, name):
    return {"id": entry_id, "date": day, "entryType": slot, "title": "",
            "recipe": {"id": f"id-{slug}", "slug": slug, "name": name}}


RECIPES = {
    "chili": {"recipeIngredient": [{"note": "2 onions, diced"}, {"note": "1 lb ground beef"},
                                   {"note": "Salt"}]},
    "tacos": {"recipeIngredient": [{"note": "1 onion"}, {"note": "8 tortillas"}]},
    "oats": {"recipeIngredient": [{"note": "1 cup oats"}]},
}


class FakeMealie:
    def __init__(self) -> None:
        self.entries = [
            planned("a", "2026-11-01", "dinner", "oats", "Oats"),
            planned("b", "2026-11-02", "dinner", "chili", "Chili"),
            planned("c", "2026-11-03", "dinner", "tacos", "Tacos"),
        ]
        self.asked: list[tuple[str, str]] = []
        self.added: list[tuple] = []
        self.removed: list[str] = []
        self.mealie_list: list[str] = ["Tortillas"]
        self.mealie_added: list[tuple[str, str]] = []
        self.raises: MealieError | None = None

    async def mealplans(self, start, end):
        if self.raises:
            raise self.raises
        self.asked.append((start, end))
        return {"items": [e for e in self.entries if start <= e["date"] <= end]}

    async def add_mealplan(self, day, slot, *, recipe_id="", title=""):
        if self.raises:
            raise self.raises
        self.added.append((day, slot, recipe_id, title))
        return {"id": "new"}

    async def remove_mealplan(self, entry_id):
        self.removed.append(entry_id)

    async def search(self, query="", *, limit=20):
        return [{"slug": "chili", "name": "Chili"}, {"slug": "soup", "name": "Soup"}]

    async def recipe_raw(self, slug):
        return RECIPES[slug]

    async def shopping_lists(self):
        return [{"id": "list-1", "name": "Groceries"}]

    async def shopping_items(self, list_id):
        return list(self.mealie_list)

    async def add_shopping_item(self, list_id, text):
        self.mealie_added.append((list_id, text))


@pytest.fixture
def mealie(app):
    fake = FakeMealie()
    app.state.ctx.mealie = fake
    return fake


def configure(client: AdminClient) -> None:
    client.put("/api/mealie/config", json={"base_url": "https://recipes.example", "token": TOKEN})


# --- reading ----------------------------------------------------------------------

def test_a_house_with_no_mealie_has_no_meal_plan(admin_client: AdminClient, mealie) -> None:
    assert admin_client.get("/api/mealie/mealplan").json() == {"available": False}
    assert admin_client.get("/api/mealie/tonight").json() == {"available": False, "dinner": None}
    assert mealie.asked == []


def test_the_week_has_every_day(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    body = admin_client.get("/api/mealie/mealplan", params={"start": "2026-11-02"}).json()
    assert body["available"] is True
    assert len(body["days"]) == 7
    assert body["days"][0]["meals"][0]["title"] == "Chili"
    assert body["days"][2]["meals"] == []
    assert body["slots"] == ["breakfast", "lunch", "dinner", "side"]
    assert mealie.asked == [("2026-11-02", "2026-11-08")]


def test_tonight_is_the_screens_tonight(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    body = admin_client.get("/api/mealie/tonight", params={"date": "2026-11-03"}).json()
    assert body["dinner"]["title"] == "Tacos"
    assert body["dinner"]["recipe"]["slug"] == "tacos"


def test_a_week_is_bounded(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    assert admin_client.get("/api/mealie/mealplan", params={"days": 90}).status_code == 422


def test_reading_the_plan_needs_a_session(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    with without_session(admin_client) as anon:
        assert anon.get("/api/mealie/mealplan").status_code in (401, 403)


def test_a_mealie_that_will_not_answer_is_a_502(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    mealie.raises = MealieError("Could not reach Mealie: connection refused")
    assert admin_client.get("/api/mealie/mealplan").status_code == 502


# --- planning ---------------------------------------------------------------------

def test_planning_a_dinner_writes_it_to_mealie(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    response = admin_client.post("/api/mealie/mealplan", json={
        "date": "2026-11-04", "slot": "dinner", "recipe_id": "id-soup"})
    assert response.status_code == 200
    assert mealie.added == [("2026-11-04", "dinner", "id-soup", "")]
    assert mealie.removed == []


def test_changing_a_dinner_adds_the_new_one_before_removing_the_old(
    admin_client: AdminClient, mealie,
) -> None:
    configure(admin_client)
    admin_client.post("/api/mealie/mealplan", json={
        "date": "2026-11-02", "slot": "dinner", "recipe_id": "id-soup", "replace": "b"})
    assert mealie.added and mealie.removed == ["b"]


def test_a_failed_change_keeps_the_old_dinner(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    mealie.raises = MealieError("Could not reach Mealie: timed out")
    response = admin_client.post("/api/mealie/mealplan", json={
        "date": "2026-11-02", "slot": "dinner", "recipe_id": "id-soup", "replace": "b"})
    assert response.status_code == 502
    assert mealie.removed == []


@pytest.mark.parametrize("body", [
    {"date": "2026-11-04", "slot": "midnight-feast", "recipe_id": "x"},
    {"date": "next tuesday", "slot": "dinner", "recipe_id": "x"},
    {"date": "2026-11-04", "slot": "dinner"},
])
def test_a_meal_that_is_not_a_meal_is_refused(admin_client: AdminClient, mealie, body) -> None:
    configure(admin_client)
    assert admin_client.post("/api/mealie/mealplan", json=body).status_code == 422
    assert mealie.added == []


def test_clearing_a_slot(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    assert admin_client.post("/api/mealie/mealplan/clear", json={"id": "c"}).status_code == 200
    assert mealie.removed == ["c"]


def test_a_suggestion_is_not_something_already_planned(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    for _ in range(10):
        body = admin_client.get("/api/mealie/suggest", params={"exclude": "chili"}).json()
        assert body["recipe"]["slug"] == "soup"


# --- shopping -----------------------------------------------------------------------

@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        # The lists the tests name, as Home Assistant's states have them.
        for list_id in ("todo.shopping_list", "todo.groceries", "todo.family"):
            runner.mock.state.states[list_id] = {"entity_id": list_id, "state": "0",
                                                 "attributes": {}}
        runner.mock.state.todo_items["todo.shopping_list"] = [
            {"summary": "Tortillas", "status": "needs_action"},
            {"summary": "Ground beef", "status": "completed"},
        ]
        yield runner.mock


@pytest.fixture
def connected(admin_client: AdminClient, ha: MockHA, mealie) -> AdminClient:
    assert admin_client.post(
        "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}
    ).status_code == 200
    configure(admin_client)
    return admin_client


def test_the_weeks_ingredients_go_to_home_assistants_list_once(
    connected: AdminClient, ha: MockHA,
) -> None:
    body = connected.post("/api/mealie/mealplan/shopping", json={
        "start": "2026-11-01", "days": 7, "today": "2026-11-02"}).json()
    # From today: Sunday's oats were eaten. Two recipes want onions, one line;
    # tortillas are already on the list; a bought (ticked) item does not count.
    assert body["target"] == "home_assistant"
    assert body["list"] == "todo.shopping_list"
    assert body["added"] == ["Onion", "1 lb ground beef"]
    assert body["already"] == ["8 tortillas"]
    added = [c.service_data["item"] for c in ha.service_calls if c.service == "add_item"]
    assert added == ["Onion", "1 lb ground beef"]


def test_the_admins_list_wins_over_the_screens(connected: AdminClient, ha: MockHA) -> None:
    assert connected.put("/api/mealie/meal-settings", json={
        "target": "home_assistant", "entity": "todo.groceries"}).status_code == 200
    body = connected.post("/api/mealie/mealplan/shopping", json={
        "start": "2026-11-02", "days": 1, "today": "2026-11-02",
        "entity_id": "todo.shopping_list"}).json()
    assert body["list"] == "todo.groceries"


def test_the_screens_board_list_is_used_when_the_admin_named_none(
    connected: AdminClient, ha: MockHA,
) -> None:
    body = connected.post("/api/mealie/mealplan/shopping", json={
        "start": "2026-11-02", "days": 1, "today": "2026-11-02",
        "entity_id": "todo.family"}).json()
    assert body["list"] == "todo.family"


def test_a_screen_cannot_name_something_that_is_not_a_list(
    connected: AdminClient, ha: MockHA,
) -> None:
    body = connected.post("/api/mealie/mealplan/shopping", json={
        "start": "2026-11-02", "days": 1, "today": "2026-11-02",
        "entity_id": "lock.front_door"}).json()
    assert body["list"] == "todo.shopping_list"


def test_mealies_own_list_when_the_house_shops_from_mealie(
    connected: AdminClient, ha: MockHA, mealie,
) -> None:
    connected.put("/api/mealie/meal-settings", json={"target": "mealie"})
    body = connected.post("/api/mealie/mealplan/shopping", json={
        "start": "2026-11-02", "days": 7, "today": "2026-11-02"}).json()
    assert body["target"] == "mealie"
    assert mealie.mealie_added == [("list-1", "Onion"), ("list-1", "1 lb ground beef")]
    assert not [c for c in ha.service_calls if c.service == "add_item"]


def test_a_week_already_past_adds_nothing(connected: AdminClient, ha: MockHA) -> None:
    body = connected.post("/api/mealie/mealplan/shopping", json={
        "start": "2026-10-01", "days": 7, "today": "2026-11-02"}).json()
    assert body["added"] == []


# --- settings ---------------------------------------------------------------------

def test_settings_default_to_home_assistant(admin_client: AdminClient, mealie) -> None:
    assert admin_client.get("/api/mealie/meal-settings").json() == {
        "target": "home_assistant", "entity": "", "list_id": "", "cook_stale_hours": 12}


def test_settings_survive_resaving_the_connection(admin_client: AdminClient, mealie) -> None:
    admin_client.put("/api/mealie/meal-settings", json={"target": "mealie", "list_id": "list-1"})
    configure(admin_client)
    assert admin_client.get("/api/mealie/meal-settings").json()["list_id"] == "list-1"


@pytest.mark.parametrize("body", [{"target": "fridge"}, {"entity": "light.kitchen"}])
def test_settings_refuse_nonsense(admin_client: AdminClient, mealie, body) -> None:
    assert admin_client.put("/api/mealie/meal-settings", json=body).status_code == 422


def test_settings_are_admin_only(admin_client: AdminClient, mealie) -> None:
    with without_session(admin_client) as anon:
        assert anon.get("/api/mealie/meal-settings").status_code in (401, 403)


def test_mealies_lists_for_the_admin(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    assert admin_client.get("/api/mealie/shopping-lists").json() == {
        "lists": [{"id": "list-1", "name": "Groceries"}]}


def test_a_house_without_the_default_list_uses_its_only_one(
    connected: AdminClient, ha: MockHA,
) -> None:
    # No todo.shopping_list in Home Assistant: the shopping went to a list that
    # did not exist and came back as a raw 502. Its one list (todo.shopping) is used.
    del ha.state.states["todo.shopping_list"]
    body = connected.post("/api/mealie/mealplan/shopping", json={
        "start": "2026-11-02", "days": 1, "today": "2026-11-02"}).json()
    assert body["list"] == "todo.shopping"
