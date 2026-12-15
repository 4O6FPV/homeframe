"""Meals to groceries: reading ingredient lines, adding them up, and aisles.

What is protected: an amount is read from a typed line or from Mealie's
structured ingredient; the same thing from several recipes is one line whose
amounts are summed only where that is exact (same unit, US volume with US
volume, ounces with pounds, metric with metric) and stand side by side
otherwise; the house's staples are recognized without catching "bell pepper";
each thing finds its aisle, in English and Arabic; a flat list is written in
the house's aisle order; and a list that never had a meal's ingredients reads
exactly as before.
"""

from __future__ import annotations

from fractions import Fraction

import pytest

from homeframe.groceries.aisles import (
    AISLES,
    aisle_for,
    aisle_of_label,
    in_aisle_order,
    item_key,
    normal_order,
)
from homeframe.groceries.parse import (
    DEFAULT_STAPLES,
    ingredient_lines,
    is_staple,
    merge,
    parse_line,
)
from homeframe.groceries.store import GroceryStore
from homeframe.storage.json_store import JsonStore

# --- reading a line -------------------------------------------------------------


@pytest.mark.parametrize(("text", "key", "quantity", "unit"), [
    ("1 1/2 cups flour, sifted", "flour", Fraction(3, 2), "cup"),
    ("200g flour", "flour", Fraction(200), "g"),
    ("½ cup sugar", "sugar", Fraction(1, 2), "cup"),
    ("1½ lb small potatoes, halved", "potato", Fraction(3, 2), "lb"),
    ("2-3 large onions, diced", "onion", Fraction(3), ""),
    ("a pinch of salt", "salt", Fraction(1), "pinch"),
    ("1 can (15 oz) black beans", "black bean", Fraction(1), "can"),
    ("4 cloves garlic", "garlic", Fraction(4), "clove"),
    ("about 2 Tbsp. olive oil", "olive oil", Fraction(2), "tbsp"),
    ("8 fl oz milk", "milk", Fraction(8), "fl oz"),
    ("0.5 l milk", "milk", Fraction(1, 2), "l"),
    ("Cilantro", "cilantro", None, ""),
    ("2 كوب طحين", "طحين", Fraction(2), "كوب"),
])
def test_a_typed_line_is_read(text, key, quantity, unit) -> None:
    line = parse_line(text)
    assert (line.key, line.quantity, line.unit) == (key, quantity, unit)
    assert line.text == text


def test_an_empty_line_is_nothing() -> None:
    assert parse_line("") is None
    assert parse_line("   ") is None


def test_structured_ingredients_use_mealies_fields() -> None:
    lines = ingredient_lines({"recipeIngredient": [
        {"quantity": 0.3333333, "unit": {"name": "cup"}, "food": {"name": "milk"},
         "display": "1/3 cup milk"},
        {"quantity": 2, "unit": {"name": "tablespoon", "abbreviation": "tbsp"},
         "food": {"name": "olive oil"}, "note": "extra virgin"},
        {"quantity": 0, "food": {"name": "parsley"}},
        {"title": "For the sauce"},
        {"note": "2 onions, diced"},
        "1 lb ground beef",
    ]})
    assert [(line.key, line.quantity, line.unit) for line in lines] == [
        ("milk", Fraction(1, 3), "cup"), ("olive oil", Fraction(2), "tbsp"),
        ("parsley", None, ""), ("onion", Fraction(2), ""), ("ground beef", Fraction(1), "lb"),
    ]
    assert lines[1].text == "2 tbsp olive oil extra virgin"


# --- adding up -------------------------------------------------------------------


def merged(*texts: str) -> list[str]:
    return [item["text"] for item in merge([parse_line(text) for text in texts])]


def test_one_recipes_line_is_kept_as_written() -> None:
    assert merged("1 can (15 oz) black beans") == ["1 can (15 oz) black beans"]


def test_the_same_unit_sums() -> None:
    assert merged("1 onion", "2 onions, diced") == ["Onion (3)"]
    assert merged("1 can beans", "2 cans beans") == ["Beans (3 cans)"]
    assert merged("1/3 cup milk", "1/3 cup milk", "1/3 cup milk") == ["Milk (1 cup)"]


def test_us_volumes_and_weights_convert_exactly() -> None:
    assert merged("1 cup stock", "8 tbsp stock") == ["Stock (1 1/2 cups)"]
    assert merged("2 tsp sugar", "1 tbsp sugar") == ["Sugar (1 2/3 tbsp)"]
    assert merged("8 oz beef", "1 lb beef") == ["Beef (1 1/2 lb)"]


def test_metric_converts_with_metric() -> None:
    assert merged("500 g rice", "1 kg rice") == ["Rice (1.5 kg)"]
    assert merged("250 ml cream", "0.5 l cream") == ["Cream (750 ml)"]


def test_what_cannot_be_added_stands_side_by_side() -> None:
    assert merged("2 cups flour", "200 g flour") == ["Flour (2 cups + 200 g)"]
    assert merged("1 cup milk", "250 ml milk") == ["Milk (1 cup + 250 ml)"]
    assert merged("1 onion", "onion") == ["Onion (1 + more)"]
    assert merged("Cilantro", "cilantro") == ["Cilantro"]


def test_first_seen_order_is_kept() -> None:
    assert [item["key"] for item in merge([
        parse_line("1 onion"), parse_line("2 eggs"), parse_line("1 onion")])] == ["onion", "egg"]


# --- staples ---------------------------------------------------------------------


@pytest.mark.parametrize(("key", "staple"), [
    ("salt", True), ("kosher salt", True), ("black pepper", True), ("olive oil", True),
    ("salt and pepper", True), ("water", True), ("cold water", True),
    ("bell pepper", False), ("sparkling water", False), ("onion", False),
])
def test_staples(key, staple) -> None:
    assert is_staple(key, DEFAULT_STAPLES) is staple


def test_the_house_edits_its_staples() -> None:
    assert is_staple("flour", ["Flour"]) is True
    assert is_staple("salt", ["flour"]) is False


# --- aisles ----------------------------------------------------------------------


@pytest.mark.parametrize(("key", "aisle"), [
    ("onion", "produce"), ("bell pepper", "produce"), ("pepper", "pantry"),
    ("chicken stock", "pantry"), ("bone-in chicken thigh", "meat_fish"),
    ("sour cream", "dairy"), ("peanut butter", "pantry"), ("butter", "dairy"),
    ("corn tortilla", "bakery"), ("frozen pea", "frozen"), ("ice cream", "frozen"),
    ("orange juice", "drinks"), ("paper towel", "household"), ("widget", "other"),
    ("حليب", "dairy"), ("طماطم", "produce"), ("بازلاء مجمدة", "frozen"),
])
def test_each_thing_finds_its_aisle(key, aisle) -> None:
    assert aisle_for(key) == aisle


@pytest.mark.parametrize(("label", "aisle"), [
    ("Produce", "produce"), ("Fruits", "produce"), ("Vegetables", "produce"),
    ("Meat & Seafood", "meat_fish"), ("Baked Goods", "bakery"), ("Canned Goods", "pantry"),
    ("Dairy Products", "dairy"), ("Frozen Foods", "frozen"), ("Beverages", "drinks"),
    ("Spices", "pantry"), ("Household", "household"), ("Other", "other"),
    ("Costco", None), ("Asian market", None), ("", None),
])
def test_a_mealie_label_names_its_aisle_or_is_the_houses_own(label, aisle) -> None:
    assert aisle_of_label(label) == aisle


def test_the_houses_choice_wins() -> None:
    assert aisle_for("tofu", {"tofu": "produce"}) == "produce"
    assert aisle_for("tofu", {"tofu": "nowhere"}) == "other"


def test_an_item_is_the_same_thing_however_it_is_written() -> None:
    assert item_key("2 cups flour") == item_key("Flour (2 cups + 200 g)") == "flour"
    assert item_key("Onions") == "onion"


def test_a_flat_list_is_written_in_the_houses_aisle_order() -> None:
    order = normal_order(["dairy", "nonsense", "produce"])
    assert order[:2] == ["dairy", "produce"]
    assert sorted(order) == sorted(AISLES)
    items = [{"text": "Onion", "aisle": "produce"}, {"text": "Soap", "aisle": "household"},
             {"text": "Milk", "aisle": "dairy"}, {"text": "Leek", "aisle": "produce"}]
    assert [item["text"] for item in in_aisle_order(items, order)] == [
        "Milk", "Onion", "Leek", "Soap"]


# --- the grouping kept beside a list --------------------------------------------------


@pytest.fixture
def store(tmp_path) -> GroceryStore:
    return GroceryStore(JsonStore(tmp_path).collection("config", current_version=1))


def test_a_new_house_has_the_defaults(store: GroceryStore) -> None:
    public = store.public()
    assert public["staples"] == ["salt", "pepper", "water", "oil"]
    assert public["aisle_order"] == list(AISLES)
    assert public["lists"] == {}


def test_a_list_reads_unchanged_until_it_is_fed(store: GroceryStore) -> None:
    items = [{"summary": "Milk", "status": "needs_action"}]
    assert store.annotate("todo.shopping_list", items) is None
    assert items == [{"summary": "Milk", "status": "needs_action"}]
    assert store.grouped("todo.shopping_list") is False


def test_a_fed_list_has_aisles_and_hand_added_items_get_one(store: GroceryStore) -> None:
    store.record_added("todo.shopping_list", [
        {"text": "Tofu (2)", "key": "tofu", "aisle": "produce"},
        {"text": "1 lb ground beef", "key": "ground beef", "aisle": "meat_fish"}])
    items = [{"summary": "Tofu (2)"}, {"summary": "1 lb ground beef"}, {"summary": "Milk"},
             {"summary": "Birthday candles"}]
    assert store.annotate("todo.shopping_list", items) == {"aisles": list(AISLES)}
    assert [item["aisle"] for item in items] == ["produce", "meat_fish", "dairy", "other"]
    # Another list is still as it was, and the choice of list is remembered.
    assert store.annotate("todo.family", [{"summary": "Milk"}]) is None
    assert store.read()["last_list"] == "todo.shopping_list"
    # Tofu was put in produce over the map's "other": remembered for next time.
    assert store.read()["overrides"] == {"tofu": "produce"}


def test_grouping_can_be_forced_on_or_off(store: GroceryStore) -> None:
    store.save_settings(grouping={"todo.family": "on"})
    assert store.grouped("todo.family") is True
    store.record_added("todo.shopping_list", [{"text": "Milk", "key": "milk", "aisle": "dairy"}])
    store.save_settings(grouping={"todo.shopping_list": "off"})
    assert store.annotate("todo.shopping_list", [{"summary": "Milk"}]) is None


def test_moving_an_item_is_remembered(store: GroceryStore) -> None:
    store.record_added("todo.shopping_list", [{"text": "Milk", "key": "milk", "aisle": "dairy"}])
    store.move("todo.shopping_list", "2 cups oat milk", "pantry")
    items = [{"summary": "Oat milk"}, {"summary": "Milk"}]
    store.annotate("todo.shopping_list", items)
    assert [item["aisle"] for item in items] == ["pantry", "dairy"]
    with pytest.raises(ValueError, match="Not an aisle"):
        store.move("todo.shopping_list", "Milk", "garage")


def test_settings_keep_what_is_not_sent(store: GroceryStore) -> None:
    store.save_settings(staples=["Salt", "salt", " Flour "])
    public = store.save_settings(aisle_order=["frozen", "produce"])
    assert public["staples"] == ["salt", "flour"]
    assert public["aisle_order"][:2] == ["frozen", "produce"]
    assert len(public["aisle_order"]) == len(AISLES)
