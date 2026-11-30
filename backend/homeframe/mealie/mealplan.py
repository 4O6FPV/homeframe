"""The week's meals, shaped for a wall — and the shopping they imply.

Mealie's meal planner is a list of entries, each a date, a slot ("dinner") and
either a recipe or a bare title somebody typed ("Leftovers", "Out"). A wall
wants it the other way round: seven days, each with its meals in the order a
day eats them, and tonight's dinner pulled out because that is the one
question a kitchen asks at five o'clock.

Everything here is pure — raw Mealie dicts in, plain dicts out — so the two
API generations, the ingredient parsing and the de-duplication are tested
without a server.

**Two generations of the API.** Mealie 2 moved meal plans and shopping lists
from the group to the *household* (`/api/households/mealplans`); Mealie 1
kept them on the group (`/api/groups/mealplans`). The entry shape did not
change, only the prefix, so the client (`client.api_generation`) picks the
prefix from the version `/api/app/about` reports and nothing below has to know
which it was.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from homeframe.mealie.client import normalise_summary

#: The slots Mealie knows, in the order a day eats them. Mealie 1 and 2 have
#: the first four; later releases added the last three. A slot this list does
#: not know still shows — last, under its own name — rather than vanishing.
SLOTS = ("breakfast", "lunch", "dinner", "side", "snack", "dessert", "drink")

#: What nobody needs reminding to buy. A shopping list that gains "salt",
#: "water" and "pepper" every Sunday is a list people stop reading.
PANTRY = frozenset({
    "salt", "kosher salt", "sea salt", "pepper", "black pepper",
    "salt and pepper", "salt & pepper", "water", "ice", "cold water", "warm water",
    "hot water",
})

#: Measures that lead an ingredient line typed as prose ("2 cups stock"). Only
#: used to find the *thing* in a line for matching; the line itself is added
#: to the list as written.
_UNITS = frozenset({
    "cup", "cups", "c", "tbsp", "tbs", "tablespoon", "tablespoons", "tsp",
    "teaspoon", "teaspoons", "oz", "ounce", "ounces", "lb", "lbs", "pound",
    "pounds", "g", "gram", "grams", "kg", "kilogram", "kilograms", "ml",
    "millilitre", "milliliter", "millilitres", "milliliters", "l", "litre",
    "liter", "litres", "liters", "pinch", "dash", "clove", "cloves", "can",
    "cans", "jar", "jars", "package", "packages", "pkg", "bunch", "bunches",
    "slice", "slices", "piece", "pieces", "stick", "sticks", "handful", "quart",
    "quarts", "pint", "pints", "large", "medium", "small", "whole", "of",
    # Filler a typed line leads with ("a pinch of salt", "about 2 cups").
    "a", "an", "some", "about",
})

_QUANTITY = re.compile(r"^[\d\s.,/½⅓⅔¼¾⅛⅜⅝⅞-]+")


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _slot_rank(slot: str) -> int:
    return SLOTS.index(slot) if slot in SLOTS else len(SLOTS)


def normalise_entry(raw: dict) -> dict | None:
    """One planned meal: when, which slot, and the recipe or the words.

    An entry with neither a recipe nor a title is a slot somebody cleared in a
    way Mealie kept; it is dropped rather than drawn as an empty card.
    """
    day = _text(raw.get("date"))[:10]
    if not day:
        return None
    recipe = raw.get("recipe") if isinstance(raw.get("recipe"), dict) else None
    title = _text(raw.get("title"))
    if not recipe and not title:
        return None
    slot = _text(raw.get("entryType")).lower() or "dinner"
    return {
        "id": str(raw.get("id") or ""),
        "date": day,
        "slot": slot,
        "title": title or (_text(recipe.get("name")) if recipe else ""),
        "note": _text(raw.get("text")),
        "recipe": normalise_summary(recipe) if recipe else None,
    }


def entries_of(body: object) -> list[dict]:
    """The entries from either answer shape.

    Mealie 1 and 2 paginate (`{"items": [...]}`); very old releases returned a
    bare list. Both are read so a house on an old Mealie still gets its week.
    """
    items = body.get("items") if isinstance(body, dict) else body
    if not isinstance(items, list):
        return []
    entries = [normalise_entry(item) for item in items if isinstance(item, dict)]
    return [entry for entry in entries if entry]


def week(entries: list[dict], start: date, days: int = 7) -> dict:
    """Seven days from `start`, each with its meals in eating order.

    Every day is present even when nothing is planned for it, because an
    empty day on a meal plan is the thing a planner is looking for.
    """
    by_day: dict[str, list[dict]] = {}
    for entry in entries:
        by_day.setdefault(entry["date"], []).append(entry)
    out = []
    for offset in range(days):
        day = (start + timedelta(days=offset)).isoformat()
        meals = sorted(by_day.get(day, []), key=lambda e: (_slot_rank(e["slot"]), e["title"]))
        out.append({"date": day, "meals": meals})
    end = start + timedelta(days=days - 1)
    return {"start": start.isoformat(), "end": end.isoformat(), "days": out}


def dinner_on(entries: list[dict], day: date) -> dict | None:
    """The day's dinner, if one is planned — the line the evening screen shows."""
    iso = day.isoformat()
    for entry in entries:
        if entry["date"] == iso and entry["slot"] == "dinner":
            return entry
    return None


# --- the shopping it implies --------------------------------------------------


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("oes", "shes", "ches")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us")):
        return word[:-1]
    return word


def ingredient_key(text: str) -> str:
    """The thing a line is about, for matching — "2 cups onions, diced" → "onion".

    Only for comparison: two recipes that both want an onion, or a list that
    already says "Onions", should not produce a second line. The leading
    quantity and measure go, then anything after a comma or in brackets (how
    to cut it, which brand), then the case and a plural.
    """
    line = _text(text).lower()
    line = re.sub(r"\([^)]*\)", " ", line)
    line = line.split(",")[0]
    line = _QUANTITY.sub("", line).strip()
    words = line.split()
    while words and (words[0] in _UNITS or _QUANTITY.fullmatch(words[0])):
        words = words[1:]
    words = [re.sub(r"[^\w&'-]", "", word) for word in words]
    words = [word for word in words if word]
    if not words:
        return ""
    words[-1] = _singular(words[-1])
    return " ".join(words)


def ingredient_items(raw_recipe: dict) -> list[dict]:
    """A recipe's ingredients as shopping lines: `{key, name, text}`.

    `text` is the line as the recipe prints it ("2 cups chicken stock") —
    what goes on the list when only one recipe wants it. `name` is the thing
    alone ("Chicken stock"), used when several recipes want it and their
    quantities cannot honestly be added up. A structured ingredient's food
    name is the best key there is; a typed one is parsed for it.
    """
    out = []
    for item in raw_recipe.get("recipeIngredient") or []:
        if not isinstance(item, dict):
            continue
        food = item.get("food") if isinstance(item.get("food"), dict) else {}
        food_name = _text(food.get("name"))
        display = _text(item.get("display"))
        note = _text(item.get("note"))
        text = display or " ".join(
            part
            for part in (
                _text(str(item.get("quantity")))
                if item.get("quantity") not in (None, "", 0)
                else "",
                _text((item.get("unit") or {}).get("name"))
                if isinstance(item.get("unit"), dict)
                else "",
                food_name,
                note,
            )
            if part
        )
        # A section heading Mealie stores as an ingredient ("For the sauce")
        # has a title and nothing else.
        if not text:
            continue
        key = ingredient_key(food_name) if food_name else ingredient_key(note or text)
        if not key or key in PANTRY:
            continue
        name = food_name or key
        out.append({"key": key, "name": name[:1].upper() + name[1:], "text": text})
    return out


def shopping_lines(wanted: list[dict], existing: list[str]) -> dict:
    """What to add, and what is already there.

    `wanted` is every recipe's `ingredient_items`, concatenated; `existing`
    the unchecked items already on the list. A thing two recipes both want is
    one line (its name, since "1 onion" plus "2 onions, diced" is not a line
    anybody wants to read); a thing already on the list is not added again.
    Order is kept: the first recipe's ingredients first, as a cook reads them.
    """
    have = {ingredient_key(item) for item in existing}
    have.discard("")
    grouped: dict[str, list[dict]] = {}
    for item in wanted:
        grouped.setdefault(item["key"], []).append(item)
    add: list[str] = []
    already: list[str] = []
    for key, items in grouped.items():
        line = items[0]["text"] if len(items) == 1 else items[0]["name"]
        (already if key in have else add).append(line)
    return {"add": add, "already": already}
