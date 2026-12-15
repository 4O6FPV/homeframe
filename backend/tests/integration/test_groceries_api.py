"""Meals to groceries, through the API.

What matters: the review writes nothing and answers one line per thing with
its aisle, staples and what is already on the list unticked; adding writes the
kept items once, in the house's aisle order, to the chosen list, and the choice
is remembered; a list that received ingredients reads with aisles from
`/api/ha/todo` while any other list reads exactly as before; and the house's
settings are the admin's to change. No real Mealie or Home Assistant: the
client is a fake and Home Assistant the test double.
"""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha

TOKEN = "eyJhbGciOi.not-a-real-one.signature"  # noqa: S105 - a fake, on purpose

RECIPES = {
    "chili": {"recipeIngredient": [{"note": "2 onions, diced"}, {"note": "1 lb ground beef"},
                                   {"note": "1 cup stock"}, {"note": "Salt"}]},
    "tacos": {"recipeIngredient": [{"note": "1 onion"}, {"note": "8 tortillas"},
                                   {"note": "8 tbsp stock"}, {"note": "1 cup sour cream"}]},
}


def planned(entry_id, day, slug):
    return {"id": entry_id, "date": day, "entryType": "dinner", "title": "",
            "recipe": {"id": f"id-{slug}", "slug": slug, "name": slug.title()}}


class FakeMealie:
    def __init__(self) -> None:
        self.entries = [planned("a", "2026-11-02", "chili"), planned("b", "2026-11-03", "tacos")]
        self.mealie_added: list[tuple[str, str]] = []
        self.labeled: list[str] = []
        self.updated: list[list[dict]] = []
        self.items = [{"id": "i-1", "note": "Tortillas", "position": 0, "checked": False}]

    async def mealplans(self, start, end):
        return {"items": [e for e in self.entries if start <= e["date"] <= end]}

    async def recipe_raw(self, slug):
        return RECIPES[slug]

    async def shopping_lists(self):
        return [{"id": "list-1", "name": "Groceries"}]

    async def shopping_entries(self, list_id):
        out = []
        for raw in sorted(self.items, key=lambda item: item["position"]):
            if raw["checked"]:
                continue
            label = (raw.get("label") or {}).get("name", "")
            out.append({"text": raw["note"], "label": label, "raw": raw})
        return out

    async def shopping_items(self, list_id):
        return [entry["text"] for entry in await self.shopping_entries(list_id)]

    async def labels(self):
        return [{"id": "lab-costco", "name": "Costco"}, {"id": "lab-veg", "name": "Fruits"},
                {"id": "lab-produce", "name": "Produce"}]

    async def add_shopping_item(self, list_id, text, label_id=""):
        self.mealie_added.append((list_id, text))
        self.labeled.append(label_id)

    async def update_shopping_items(self, items):
        self.updated.append(items)
        for item in items:
            next(i for i in self.items if i["id"] == item["id"])["position"] = item["position"]


@pytest.fixture
def mealie(app):
    fake = FakeMealie()
    app.state.ctx.mealie = fake
    return fake


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        for list_id in ("todo.shopping_list", "todo.family"):
            runner.mock.state.states[list_id] = {"entity_id": list_id, "state": "0",
                                                 "attributes": {}}
        runner.mock.state.todo_items["todo.shopping_list"] = [
            {"summary": "Tortillas", "status": "needs_action"},
            {"summary": "Birthday candles", "status": "needs_action"},
        ]
        yield runner.mock


@pytest.fixture
def connected(admin_client: AdminClient, ha: MockHA, mealie) -> AdminClient:
    assert admin_client.post(
        "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}
    ).status_code == 200
    admin_client.put("/api/mealie/config",
                     json={"base_url": "https://recipes.example", "token": TOKEN})
    return admin_client


WEEK = {"start": "2026-11-02", "days": 7, "today": "2026-11-02"}


def added_to(ha: MockHA) -> list[tuple[str, str]]:
    return [(c.target["entity_id"], c.service_data["item"])
            for c in ha.service_calls if c.service == "add_item"]


def test_a_house_with_no_mealie_has_nothing_to_review(admin_client: AdminClient, mealie) -> None:
    assert admin_client.post("/api/groceries/review", json=WEEK).json() == {"available": False}


def test_the_weeks_review_merges_and_writes_nothing(connected: AdminClient, ha: MockHA) -> None:
    body = connected.post("/api/groceries/review", json=WEEK).json()
    assert body["available"] is True
    assert body["recipes"] == 2
    assert body["list"] == "todo.shopping_list"
    rows = {item["key"]: item for item in body["items"]}
    assert rows["onion"]["text"] == "Onions (3)"
    assert rows["onion"]["aisle"] == "produce"
    assert rows["stock"]["text"] == "Stock (1 1/2 cups)"
    assert rows["ground beef"]["text"] == "1 lb ground beef"
    # A staple and what is on the list already are shown, unticked.
    assert (rows["salt"]["staple"], rows["salt"]["checked"]) == (True, False)
    assert (rows["tortilla"]["already"], rows["tortilla"]["checked"]) == (True, False)
    assert rows["onion"]["checked"] is True
    # In the house's aisle order.
    aisles = [item["aisle"] for item in body["items"]]
    assert aisles == sorted(aisles, key=body["aisles"].index)
    assert added_to(ha) == []


def test_one_recipes_review(connected: AdminClient) -> None:
    body = connected.post("/api/groceries/review", json={"recipe": "tacos"}).json()
    assert [item["key"] for item in body["items"]] == ["onion", "tortilla", "sour cream", "stock"]
    assert connected.post("/api/groceries/review", json={}).status_code == 422


def test_adding_writes_in_aisle_order_and_the_list_gains_aisles(
    connected: AdminClient, ha: MockHA,
) -> None:
    before = connected.get("/api/ha/todo", params={"entity_id": "todo.shopping_list"}).json()
    assert set(before) == {"entity_id", "items"}
    assert "aisle" not in before["items"][0]

    connected.put("/api/groceries/settings", json={"aisle_order": ["dairy", "produce"]})
    body = connected.post("/api/groceries/add", json={"list": "todo.shopping_list", "items": [
        {"text": "Stock (1 1/2 cups)", "key": "stock", "aisle": "pantry"},
        {"text": "Onion (3)", "key": "onion", "aisle": "produce"},
        {"text": "1 cup sour cream", "key": "sour cream", "aisle": "dairy"},
    ]}).json()
    assert body["added"] == ["1 cup sour cream", "Onion (3)", "Stock (1 1/2 cups)"]
    assert added_to(ha) == [("todo.shopping_list", text) for text in body["added"]]

    after = connected.get("/api/ha/todo", params={"entity_id": "todo.shopping_list"}).json()
    assert after["aisles"][:2] == ["dairy", "produce"]
    # Items added by hand get an aisle from the same map.
    assert [item["aisle"] for item in after["items"]] == ["bakery", "other"]
    # Another list is untouched.
    other = connected.get("/api/ha/todo", params={"entity_id": "todo.family"}).json()
    assert set(other) == {"entity_id", "items"}


def test_the_chosen_list_is_remembered(connected: AdminClient, ha: MockHA) -> None:
    body = connected.post("/api/groceries/review", json={**WEEK, "list": "todo.family"}).json()
    assert body["list"] == "todo.family"
    assert {item["id"] for item in body["lists"]} >= {"todo.shopping_list", "todo.family"}
    connected.post("/api/groceries/add", json={"list": "todo.family", "items": [
        {"text": "Onion", "key": "onion", "aisle": "produce"}]})
    assert connected.post("/api/groceries/review", json=WEEK).json()["list"] == "todo.family"


def test_the_screens_board_list_is_offered_first_until_one_is_chosen(
    connected: AdminClient, ha: MockHA,
) -> None:
    body = connected.post("/api/groceries/review",
                          json={**WEEK, "entity_id": "todo.family"}).json()
    assert body["list"] == "todo.family"
    connected.post("/api/groceries/add", json={"list": "todo.shopping_list", "items": [
        {"text": "Onion", "key": "onion", "aisle": "produce"}]})
    body = connected.post("/api/groceries/review",
                          json={**WEEK, "entity_id": "todo.family"}).json()
    assert body["list"] == "todo.shopping_list"


def test_a_list_that_is_not_one_is_refused(connected: AdminClient, ha: MockHA) -> None:
    response = connected.post("/api/groceries/add", json={"list": "lock.front_door", "items": [
        {"text": "Onion", "key": "onion", "aisle": "produce"}]})
    assert response.status_code == 409
    assert added_to(ha) == []


def test_a_moved_item_is_remembered_for_the_next_review(connected: AdminClient) -> None:
    assert connected.post("/api/groceries/aisle", json={
        "entity_id": "todo.shopping_list", "item": "Stock (1 1/2 cups)",
        "aisle": "drinks"}).status_code == 200
    body = connected.post("/api/groceries/review", json=WEEK).json()
    assert {item["key"]: item["aisle"] for item in body["items"]}["stock"] == "drinks"
    assert connected.post("/api/groceries/aisle", json={
        "entity_id": "todo.shopping_list", "item": "Stock", "aisle": "garage"}).status_code == 422


def test_mealies_own_list_when_the_house_shops_from_mealie(
    connected: AdminClient, ha: MockHA, mealie,
) -> None:
    connected.put("/api/mealie/meal-settings", json={"target": "mealie"})
    body = connected.post("/api/groceries/review", json=WEEK).json()
    assert (body["target"], body["list"]) == ("mealie", "list-1")
    assert {item["key"]: item["already"] for item in body["items"]}["tortilla"] is True
    connected.post("/api/groceries/add", json={"list": "list-1", "items": [
        {"text": "Onion (3)", "key": "onion", "aisle": "produce"}]})
    assert mealie.mealie_added == [("list-1", "Onion (3)")]
    # Mealie's own label for the aisle goes with it (the first that names it).
    assert mealie.labeled == ["lab-veg"]
    assert added_to(ha) == []


def test_a_foods_mealie_label_decides_its_aisle_on_the_review(
    connected: AdminClient, mealie,
) -> None:
    RECIPES["soup"] = {"recipeIngredient": [
        {"quantity": 1, "food": {"name": "Gochujang", "label": {"name": "Condiments"}}},
        {"quantity": 2, "food": {"name": "Tofu", "label": {"name": "Asian market"}}},
    ]}
    try:
        body = connected.post("/api/groceries/review", json={"recipe": "soup"}).json()
    finally:
        del RECIPES["soup"]
    # A label that names an aisle wins over the map; the house's own does not.
    assert {item["key"]: item["aisle"] for item in body["items"]} == {
        "gochujang": "pantry", "tofu": "other"}


def test_settings_are_the_admins(connected: AdminClient) -> None:
    saved = connected.put("/api/groceries/settings", json={
        "staples": ["salt", "flour"], "grouping": {"todo.family": "on"}}).json()
    assert saved["staples"] == ["salt", "flour"]
    assert saved["lists"]["todo.family"]["grouping"] == "on"
    assert connected.get("/api/groceries/settings").json()["staples"] == ["salt", "flour"]
    assert connected.put("/api/groceries/settings",
                         json={"aisle_order": ["garage"]}).status_code == 422
    assert connected.put("/api/groceries/settings",
                         json={"grouping": {"lock.front_door": "on"}}).status_code == 422
    with without_session(connected) as anon:
        assert anon.get("/api/groceries/settings").status_code in (401, 403)
        assert anon.post("/api/groceries/review", json=WEEK).status_code in (401, 403)


def test_sharing_reads_whats_left_by_aisle_and_writes_nothing(
    connected: AdminClient, ha: MockHA,
) -> None:
    ha.state.todo_items["todo.shopping_list"] += [
        {"summary": "2 onions", "status": "needs_action"},
        {"summary": "Milk", "status": "completed"},
        {"summary": "Sour cream", "status": "needs_action"},
    ]
    connected.put("/api/groceries/settings", json={"aisle_order": ["dairy", "produce"]})
    connected.post("/api/groceries/aisle", json={
        "entity_id": "todo.shopping_list", "item": "Birthday candles", "aisle": "household"})
    body = connected.get("/api/groceries/share",
                         params={"entity_id": "todo.shopping_list"}).json()
    # A list nobody grouped is still shared by aisle; a ticked item is left off.
    assert body["list"] == "todo.shopping_list"
    assert body["count"] == 4
    assert body["groups"] == [
        {"aisle": "dairy", "items": ["Sour cream"]},
        {"aisle": "produce", "items": ["2 onions"]},
        {"aisle": "bakery", "items": ["Tortillas"]},
        {"aisle": "household", "items": ["Birthday candles"]},
    ]
    assert added_to(ha) == []
    # Without a list it is the one meals go to, with the lists to pick from.
    house = connected.get("/api/groceries/share").json()
    assert house["list"] == "todo.shopping_list"
    assert "todo.shopping_list" in {item["id"] for item in house["lists"]}
    assert connected.get("/api/groceries/share", params={"list": "todo.family"}).json()[
        "groups"] == []


def test_sharing_refuses_what_is_not_a_list(connected: AdminClient, ha: MockHA) -> None:
    assert connected.get("/api/groceries/share",
                         params={"entity_id": "lock.front_door"}).status_code == 404
    with without_session(connected) as anon:
        assert anon.get("/api/groceries/share").status_code in (401, 403)


def test_sharing_mealies_own_list(connected: AdminClient, ha: MockHA, mealie) -> None:
    connected.put("/api/mealie/meal-settings", json={"target": "mealie"})
    body = connected.get("/api/groceries/share").json()
    assert (body["target"], body["list"], body["name"]) == ("mealie", "list-1", "Groceries")
    assert body["groups"] == [{"aisle": "bakery", "items": ["Tortillas"]}]


def test_sharing_mealies_list_by_its_labels(connected: AdminClient, ha: MockHA, mealie) -> None:
    connected.put("/api/mealie/meal-settings", json={"target": "mealie"})
    mealie.items += [
        {"id": "i-2", "note": "Napa cabbage", "position": 1, "checked": False,
         "label": {"name": "Asian market"}},
        {"id": "i-3", "note": "Paper plates", "position": 2, "checked": False,
         "label": {"name": "Frozen Foods"}},
        {"id": "i-4", "note": "Milk", "position": 3, "checked": True},
        {"id": "i-5", "note": "Mystery", "position": 4, "checked": False},
    ]
    body = connected.get("/api/groceries/share").json()
    assert body["groups"] == [
        {"aisle": "bakery", "items": ["Tortillas"]},
        {"aisle": "frozen", "items": ["Paper plates"]},
        {"aisle": "other", "label": "Asian market", "items": ["Napa cabbage"]},
        {"aisle": "other", "items": ["Mystery"]},
    ]


def test_sorting_a_mealie_list_writes_new_positions(
    connected: AdminClient, ha: MockHA, mealie,
) -> None:
    connected.put("/api/mealie/meal-settings", json={"target": "mealie"})
    mealie.items = [
        {"id": "i-1", "note": "Ice cream", "position": 0, "checked": False},
        {"id": "i-2", "note": "Bread", "position": 1, "checked": False},
        {"id": "i-3", "note": "Milk", "position": 2, "checked": True},
    ]
    body = connected.post("/api/groceries/sort", json={}).json()
    assert (body["count"], body["moved"]) == (2, 2)
    assert [(i["id"], i["position"]) for i in mealie.updated[0]] == [("i-2", 0), ("i-1", 1)]
    # Already in order: nothing written.
    again = connected.post("/api/groceries/sort", json={}).json()
    assert again["moved"] == 0
    assert mealie.updated[1:] in ([], [[]])


def test_sorting_a_home_assistant_list_moves_only_whats_out_of_place(
    connected: AdminClient, ha: MockHA,
) -> None:
    ha.state.todo_items["todo.shopping_list"] = [
        {"uid": "a", "summary": "Paper towels", "status": "needs_action"},
        {"uid": "b", "summary": "Onions", "status": "needs_action"},
        {"uid": "c", "summary": "Milk", "status": "completed"},
        {"uid": "d", "summary": "Bread", "status": "needs_action"},
    ]
    body = connected.post("/api/groceries/sort",
                          json={"entity_id": "todo.shopping_list"}).json()
    assert body["count"] == 3
    open_items = [i["summary"] for i in ha.state.todo_items["todo.shopping_list"]
                  if i["status"] != "completed"]
    assert open_items == ["Onions", "Bread", "Paper towels"]
    moves = [c for c in ha.commands if c.get("type") == "todo/item/move"]
    assert len(moves) == body["moved"] == 2
    assert moves[0] == {"type": "todo/item/move", "entity_id": "todo.shopping_list", "uid": "b"}
    assert connected.post("/api/groceries/sort",
                          json={"entity_id": "todo.shopping_list"}).json()["moved"] == 0
    # Nothing was added or taken off.
    assert added_to(ha) == []


def test_a_list_that_cannot_move_items_says_so(connected: AdminClient, ha: MockHA) -> None:
    ha.state.todo_items["todo.family"] = [
        {"uid": "a", "summary": "Paper towels", "status": "needs_action"},
        {"uid": "b", "summary": "Onions", "status": "needs_action"},
    ]
    ha.state.todo_unmovable.add("todo.family")
    response = connected.post("/api/groceries/sort", json={"entity_id": "todo.family"})
    assert response.status_code == 409
    assert "keeps its own order" in response.json()["detail"]
    assert connected.post("/api/groceries/sort",
                          json={"entity_id": "lock.front_door"}).status_code == 404
    with without_session(connected) as anon:
        assert anon.post("/api/groceries/sort", json={}).status_code in (401, 403)
