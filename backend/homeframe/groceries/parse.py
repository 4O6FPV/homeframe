"""Ingredient lines read as amounts, so a week of recipes can be added up.

A recipe's ingredient is either structured (Mealie's quantity, unit and food)
or a line somebody typed ("1 1/2 cups flour, sifted"). Both become a `Line`:
what it is (`key` for matching, `name` for showing), how much, and in what
unit. `merge` then adds the same thing from several recipes into one line.

The arithmetic is deliberately small. The same unit sums. US volumes convert
among themselves, ounces with pounds, grams with kilograms, milliliters with
liters: all exact. Nothing converts between volume and weight, or between US
and metric: "2 cups + 200 g" is the honest answer, and a shopper can read it.

Everything here is pure, and exact (`Fraction`), so a third of a cup three
times is one cup.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction

from homeframe.mealie.mealplan import ingredient_key

#: Unit families that convert exactly: canonical unit -> how many of the
#: family's smallest unit it holds.
FAMILIES: dict[str, dict[str, int]] = {
    "us_volume": {"tsp": 1, "tbsp": 3, "fl oz": 6, "cup": 48, "pint": 96, "quart": 192,
                  "gallon": 768},
    "us_weight": {"oz": 1, "lb": 16},
    "metric_weight": {"g": 1, "kg": 1000},
    "metric_volume": {"ml": 1, "l": 1000},
}
_FAMILY_OF = {unit: family for family, units in FAMILIES.items() for unit in units}
_METRIC = {"metric_weight", "metric_volume"}

#: Measures counted but never converted ("2 cans" plus "1 can" is "3 cans").
_COUNTED = ("clove", "can", "jar", "package", "bunch", "slice", "piece", "stick", "pinch",
            "dash", "handful", "sprig", "stalk", "head", "bag", "bottle", "box")
#: Arabic measures: counted as written (the same word sums), never converted.
_AS_WRITTEN = ("كوب", "أكواب", "ملعقة", "ملاعق", "غرام", "جرام", "كيلو", "لتر", "مل", "حبة",
               "حبات", "علبة", "علب", "رشة")
_PLURALS = {"bunch": "bunches", "pinch": "pinches", "dash": "dashes", "box": "boxes",
            "cup": "cups", "pint": "pints", "quart": "quarts", "gallon": "gallons"}

_ALIASES: dict[str, str] = {
    "teaspoon": "tsp", "teaspoons": "tsp", "tsp": "tsp", "tsps": "tsp",
    "tablespoon": "tbsp", "tablespoons": "tbsp", "tbsp": "tbsp", "tbsps": "tbsp",
    "tbs": "tbsp", "tbl": "tbsp",
    "cup": "cup", "cups": "cup", "c": "cup",
    "pint": "pint", "pints": "pint", "pt": "pint",
    "quart": "quart", "quarts": "quart", "qt": "quart",
    "gallon": "gallon", "gallons": "gallon", "gal": "gallon",
    "ounce": "oz", "ounces": "oz", "oz": "oz",
    "pound": "lb", "pounds": "lb", "lb": "lb", "lbs": "lb",
    "g": "g", "gram": "g", "grams": "g", "gramme": "g", "grammes": "g",
    "kg": "kg", "kilogram": "kg", "kilograms": "kg", "kilo": "kg", "kilos": "kg",
    "ml": "ml", "milliliter": "ml", "milliliters": "ml", "millilitre": "ml",
    "millilitres": "ml",
    "l": "l", "liter": "l", "liters": "l", "litre": "l", "litres": "l",
    "pkg": "package", "packages": "package", "packet": "package", "packets": "package",
    **{unit: unit for unit in (*_COUNTED, *_AS_WRITTEN)},
    **{_PLURALS.get(unit, unit + "s"): unit for unit in _COUNTED},
}

_VULGAR = {"½": "1/2", "⅓": "1/3", "⅔": "2/3", "¼": "1/4", "¾": "3/4", "⅛": "1/8",
           "⅜": "3/8", "⅝": "5/8", "⅞": "7/8"}
_NUMBER = r"(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)"
_AMOUNT = re.compile(rf"^({_NUMBER})(?:\s*(?:-|–|to)\s*({_NUMBER}))?(?![\d/])\s*")
_WORD = re.compile(r"^([^\W\d_]+)\.?(?=\s|$)\s*", re.UNICODE)
_LEADERS = frozenset({"about", "approximately", "approx", "roughly", "around"})
#: How it is cut or sized, not what it is: "2 large eggs" and "3 eggs" are eggs.
_DESCRIPTORS = frozenset({
    "fresh", "freshly", "chopped", "diced", "minced", "sliced", "grated", "shredded",
    "melted", "softened", "finely", "roughly", "thinly", "peeled", "ripe", "large",
    "medium", "small", "of",
})


@dataclass(frozen=True)
class Line:
    """One ingredient: `quantity` None when the recipe gives no amount."""

    key: str
    name: str
    quantity: Fraction | None
    unit: str
    text: str


def _number(text: str) -> Fraction:
    parts = text.split()
    return sum((Fraction(part) for part in parts), Fraction(0))


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def canonical_unit(word: str) -> str:
    """"Tablespoons" -> "tbsp"; a measure this does not know, as written."""
    word = word.strip().rstrip(".").lower()
    return _ALIASES.get(word, word)


def _named(rest: str) -> str:
    """The thing in what follows the amount: no brackets, nothing after a
    comma, no words about how it is cut."""
    rest = re.sub(r"\([^)]*\)", " ", rest).split(",")[0]
    words = rest.split()
    while len(words) > 1 and words[0].lower().strip(".") in _DESCRIPTORS:
        words = words[1:]
    return " ".join(words).strip(" .;:-")


def parse_line(text: str) -> Line | None:
    """A typed ingredient line. None for an empty one."""
    original = " ".join(str(text or "").split())
    if not original:
        return None
    line = original
    for glyph, plain in _VULGAR.items():
        line = line.replace(glyph, f" {plain}")
    line = line.strip()
    words = line.split(" ", 1)
    if words[0].lower() in _LEADERS and len(words) > 1:
        line = words[1]
    quantity: Fraction | None = None
    unit = ""
    match = _AMOUNT.match(line)
    if match:
        # "2-3 onions": the larger, so the shop is not a second trip.
        quantity = _number(match.group(2) or match.group(1))
        line = line[match.end():]
    elif re.match(r"^an?\s+\S", line, re.IGNORECASE) and (
        canonical_unit(line.split()[1]) in _ALIASES.values()
    ):
        quantity = Fraction(1)
        line = line.split(" ", 1)[1]
    if quantity is not None:
        fluid = re.match(r"^(?:fl\.?|fluid)\s*(?:oz|ounces?)\.?(?=\s|$)\s*", line, re.IGNORECASE)
        word = _WORD.match(line)
        if fluid:
            unit, line = "fl oz", line[fluid.end():]
        elif word and word.group(1).lower() in _ALIASES and line[word.end():].strip():
            unit, line = _ALIASES[word.group(1).lower()], line[word.end():]
    name = _named(line)
    key = ingredient_key(name)
    if not key:
        return None
    return Line(key=key, name=_capital(name), quantity=quantity, unit=unit, text=original)


def ingredient_lines(raw_recipe: dict) -> list[Line]:
    """A recipe's ingredients, structured ones as Mealie has them and typed
    ones parsed. A section heading stored as an ingredient is skipped."""
    out: list[Line] = []
    for item in raw_recipe.get("recipeIngredient") or []:
        if isinstance(item, str):
            item = {"note": item}
        if not isinstance(item, dict):
            continue
        food = item.get("food") if isinstance(item.get("food"), dict) else {}
        food_name = str(food.get("name") or "").strip()
        note = str(item.get("note") or "").strip()
        display = str(item.get("display") or "").strip()
        if not food_name:
            line = parse_line(note or display or str(item.get("originalText") or ""))
            if line:
                out.append(line)
            continue
        key = ingredient_key(food_name)
        if not key:
            continue
        raw_unit = item.get("unit") if isinstance(item.get("unit"), dict) else {}
        unit = canonical_unit(str(raw_unit.get("abbreviation") or raw_unit.get("name") or ""))
        try:
            amount = float(item.get("quantity") or 0)
        except (TypeError, ValueError):
            amount = 0.0
        # Mealie keeps a third as 0.333…: read back as the fraction it was.
        quantity = Fraction(amount).limit_denominator(48) if amount > 0 else None
        text = display or " ".join(
            part for part in (format_amount(quantity, unit) if quantity else "", food_name, note)
            if part
        )
        out.append(Line(key=key, name=_capital(food_name), quantity=quantity,
                        unit=unit if quantity else "", text=text))
    return out


# --- adding up ----------------------------------------------------------------


def _figure(value: Fraction, *, decimal: bool = False) -> str:
    if value.denominator == 1:
        return str(value.numerator)
    if decimal or value.denominator not in (2, 3, 4, 8):
        return f"{float(value):.2f}".rstrip("0").rstrip(".")
    whole, part = divmod(value, 1)
    return f"{whole} {part}" if whole else str(part)


def format_amount(quantity: Fraction, unit: str) -> str:
    """"1 1/2 cups", "250 g", "3" (a bare count)."""
    figure = _figure(quantity, decimal=_FAMILY_OF.get(unit) in _METRIC)
    if not unit:
        return figure
    if quantity > 1 and (unit in _COUNTED or unit in _PLURALS):
        unit = _PLURALS.get(unit, unit + "s")
    return f"{figure} {unit}"


def _family_amount(family: str, total: Fraction, seen: list[str]) -> str:
    """A family's total in the largest unit the recipes used that reads well,
    else the smallest they used."""
    units = FAMILIES[family]
    by_size = sorted(set(seen), key=lambda unit: units[unit])
    for unit in reversed(by_size):
        value = total / units[unit]
        if family in _METRIC:
            if value >= 1:
                return format_amount(value, unit)
        elif value.denominator in (1, 2, 3, 4, 8) and value >= Fraction(1, 8):
            return format_amount(value, unit)
    return format_amount(total / units[by_size[0]], by_size[0])


def merge(lines: list[Line]) -> list[dict]:
    """The same thing from several recipes as one line: `{key, name, text,
    amount, count}`, in first-seen order.

    One recipe's line goes on the list as the recipe wrote it. Several become
    "Flour (2 cups + 200 g)": amounts that convert exactly are summed, the rest
    stand side by side.
    """
    groups: dict[str, list[Line]] = {}
    for line in lines:
        groups.setdefault(line.key, []).append(line)
    out = []
    for key, group in groups.items():
        totals: dict[str, Fraction] = {}
        seen: dict[str, list[str]] = {}
        unmeasured = False
        for line in group:
            if line.quantity is None:
                unmeasured = True
                continue
            bucket = _FAMILY_OF.get(line.unit) or f"={line.unit}"
            scale = FAMILIES[bucket][line.unit] if bucket in FAMILIES else 1
            totals[bucket] = totals.get(bucket, Fraction(0)) + line.quantity * scale
            seen.setdefault(bucket, []).append(line.unit)
        parts = [
            _family_amount(bucket, total, seen[bucket]) if bucket in FAMILIES
            else format_amount(total, bucket[1:])
            for bucket, total in totals.items()
        ]
        if parts and unmeasured:
            parts.append("more")
        amount = " + ".join(parts)
        name = group[0].name
        if len(group) == 1:
            text = group[0].text
        else:
            text = f"{name} ({amount})" if amount else name
        out.append({"key": key, "name": name, "text": text[:255], "amount": amount,
                    "count": len(group)})
    return out


# --- what the house always has ------------------------------------------------

DEFAULT_STAPLES = ("salt", "pepper", "water", "oil")
#: Kinds of a staple that are still the staple ("kosher salt", "olive oil").
_STAPLE_KINDS = frozenset({
    "kosher", "sea", "table", "black", "white", "ground", "cold", "warm", "hot", "olive",
    "vegetable", "canola", "cooking", "freshly", "tap",
})


def is_staple(key: str, staples: list[str] | tuple[str, ...]) -> bool:
    """Whether the house always has it. "Salt and pepper" is; "bell pepper" is not."""
    known = {ingredient_key(item) for item in staples}
    known.discard("")

    def one(part: str) -> bool:
        words = part.split()
        while len(words) > 1 and words[0] in _STAPLE_KINDS and " ".join(words) not in known:
            words = words[1:]
        return ingredient_key(" ".join(words)) in known

    parts = [part.strip() for part in re.split(r"\s+(?:and|&)\s+", key) if part.strip()]
    return bool(parts) and all(one(part) for part in parts)
