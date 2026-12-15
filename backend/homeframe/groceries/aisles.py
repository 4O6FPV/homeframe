"""Which aisle a thing is in.

A small built-in map from what an item is called to where a store keeps it,
in the languages Homeframe's screens speak (English and Arabic). It is a
starting point, not a catalog: an item it gets wrong is moved once on a
screen and remembered (groceries/store.py), and an item it does not know is
"other", at the end.

The aisles themselves are fixed; their order is the house's (stores differ).
The aisles' names are the screens' words (frontend i18n, `aisle.<id>`).
"""

from __future__ import annotations

from homeframe.groceries.parse import parse_line
from homeframe.mealie.mealplan import _singular, ingredient_key

AISLES: tuple[str, ...] = (
    "produce", "bakery", "meat_fish", "dairy", "pantry", "frozen", "drinks", "household",
    "other",
)

_TERMS: dict[str, str] = {
    "produce": """
        apple, apricot, arugula, asparagus, avocado, banana, basil, bean sprout, beet,
        bell pepper, berry, blueberry, bok choy, broccoli, brussels sprout, cabbage,
        cantaloupe, carrot, cauliflower, celery, chard, cherry, cherry tomato, chili pepper,
        chive, cilantro, clementine, collard, corn on the cob, cucumber, dill, eggplant,
        fennel, fruit, garlic, ginger, grape, grapefruit, green bean, green onion, herb,
        jalapeno, jalapeño, kale, kiwi, leek, lemon, lettuce, lime, mango, melon, mint,
        mushroom, nectarine, onion, orange, parsley, parsnip, peach, pear, pineapple, plum,
        potato, pumpkin, radish, raspberry, romaine, rosemary, sage, salad, scallion,
        shallot, spinach, squash, strawberry, sweet potato, thyme, tomato, turnip,
        vegetable, watermelon, zucchini,
        تفاح, موز, برتقال, ليمون, طماطم, بندورة, خيار, بصل, ثوم, بطاطس, بطاطا, جزر, خس,
        بقدونس, كزبرة, نعناع, فلفل رومي, فلفل حلو, باذنجان, كوسا, سبانخ, ملفوف, فطر,
        زنجبيل, عنب, فراولة, بطيخ, خضار, فواكه, ريحان, شبت
    """,
    "bakery": """
        bagel, baguette, bread, brioche, bun, cake, croissant, dinner roll, english muffin,
        muffin, naan, pita, roll, sourdough, tortilla, wrap,
        خبز, خبز عربي, كعك, توست, صمون, تورتيلا
    """,
    "meat_fish": """
        anchovy, bacon, beef, brisket, chicken, chicken breast, chicken thigh, chorizo, cod,
        crab, drumstick, duck, fillet, fish, ground beef, ground turkey, halibut, ham, lamb,
        meat, meatball, mince, mussel, pancetta, pork, pork chop, prawn, prosciutto, rib,
        salami, salmon, sausage, scallop, shrimp, steak, tilapia, trout, tuna steak, turkey,
        veal, wing,
        دجاج, لحم, لحم مفروم, لحم بقري, لحم غنم, سمك, روبيان, جمبري, ديك رومي, نقانق, سلمون
    """,
    "dairy": """
        butter, buttermilk, cheddar, cheese, cottage cheese, cream, cream cheese, creme fraiche,
        egg, feta, ghee, goat cheese, gouda, half and half, heavy cream, kefir, margarine,
        mascarpone, milk, mozzarella, parmesan, ricotta, sour cream, whipping cream, yogurt,
        yoghurt,
        حليب, لبن, زبادي, جبن, جبنة, زبدة, بيض, قشطة, كريمة, لبنة, سمن
    """,
    "pantry": """
        almond, baking powder, baking soda, barley, bay leaf, bean, black bean, bouillon,
        breadcrumb, broth, brown sugar, canned tomato, cereal, chickpea, chili powder,
        chocolate, cinnamon, clove, cocoa, coconut milk, cornstarch, couscous, cracker,
        crushed tomato, cumin, curry powder, extract, flour, granola, honey, hot sauce, jam,
        ketchup, kidney bean, lemon juice, lentil, lime juice, maple syrup, mayonnaise,
        mustard, noodle, nut, nutmeg,
        oat, oil, olive, olive oil, oregano, paprika, pasta, peanut butter, pecan, pepper,
        pickle, quinoa, raisin, rice, salsa, salt, sauce, seasoning, seed, sesame seed,
        soy sauce, spaghetti, spice, stock, sugar, syrup, taco shell, tahini, tomato paste,
        tomato sauce, tuna, turmeric, vanilla, vinegar, walnut, yeast,
        أرز, رز, سكر, ملح, طحين, دقيق, زيت, زيت زيتون, معكرونة, عدس, حمص, فاصوليا, عسل,
        خل, صلصة, معجون طماطم, كمون, قرفة, فلفل أسود, بهارات, طحينة, شوفان, مرق, خميرة,
        مكسرات, زيتون, تمر
    """,
    "frozen": """
        frozen, ice cream, ice, popsicle, sorbet, frozen pea, frozen pizza, frozen corn,
        frozen berry,
        مجمد, مثلج, آيس كريم, بوظة, ثلج
    """,
    "drinks": """
        beer, coffee, cider, cola, juice, kombucha, lemonade, seltzer, soda, sparkling water,
        tea, water, wine,
        ماء, مياه, عصير, قهوة, شاي, مشروب
    """,
    "household": """
        aluminum foil, battery, bleach, detergent, diaper, dish soap, foil, laundry,
        light bulb, napkin, paper towel, parchment paper, plastic wrap, shampoo, soap, sponge,
        tissue, toilet paper, toothpaste, trash bag, wipe,
        صابون, منظف, مناديل, ورق تواليت, شامبو, معجون أسنان, أكياس قمامة, إسفنج
    """,
}


def _built() -> dict[str, str]:
    table: dict[str, str] = {}
    for aisle, block in _TERMS.items():
        for term in block.replace("\n", " ").split(","):
            words = term.split()
            if words:
                words[-1] = _singular(words[-1])
                table[" ".join(words)] = aisle
    return table


AISLE_OF: dict[str, str] = _built()
_FROZEN = frozenset({"frozen", "مجمد", "مجمدة", "مثلج", "مثلجة"})
_LONGEST = max(len(term.split()) for term in AISLE_OF)


def item_key(summary: str) -> str:
    """What a list item is about, however it was written: "2 cups flour",
    "Flour (2 cups + 200 g)" and "flour" are all "flour"."""
    line = parse_line(summary)
    return line.key if line else ingredient_key(summary)


def aisle_for(key: str, overrides: dict[str, str] | None = None) -> str:
    """The aisle of a thing by its key: the house's own choice, then the
    longest name in the map the key holds (so "chicken stock" is the pantry's
    stock, not the butcher's chicken), reading from the end where English
    keeps its noun, then "other"."""
    if overrides and overrides.get(key) in AISLES:
        return overrides[key]
    words = key.split()
    # Anything frozen is in the freezers, whatever it is.
    if _FROZEN.intersection(words):
        return "frozen"
    for size in range(min(len(words), _LONGEST), 0, -1):
        for start in range(len(words) - size, -1, -1):
            found = AISLE_OF.get(" ".join(words[start:start + size]))
            if found:
                return found
    return "other"


#: What Mealie's labels are commonly called (its own starter set among them),
#: by word, where the map above would not find the aisle by itself.
_LABEL_WORDS: dict[str, str] = {
    "produce": "produce", "fruit": "produce", "vegetable": "produce", "veg": "produce",
    "veggie": "produce", "bakery": "bakery", "baked": "bakery", "meat": "meat_fish",
    "seafood": "meat_fish", "butcher": "meat_fish", "deli": "meat_fish", "poultry": "meat_fish",
    "dairy": "dairy", "refrigerated": "dairy", "chilled": "dairy", "pantry": "pantry",
    "grain": "pantry", "canned": "pantry", "condiment": "pantry", "baking": "pantry",
    "snack": "pantry", "sweet": "pantry", "confectionary": "pantry", "confectionery": "pantry",
    "dry": "pantry", "health": "household", "frozen": "frozen", "freezer": "frozen",
    "beverage": "drinks", "drink": "drinks", "alcohol": "drinks", "household": "household",
    "cleaning": "household", "personal": "household", "toiletry": "household",
    "baby": "household", "pet": "household", "other": "other", "misc": "other",
    "miscellaneous": "other",
}


def aisle_of_label(name: str) -> str | None:
    """The aisle a Mealie label stands for ("Produce", "Meat & Seafood",
    "Frozen Foods"), or None for one that is the house's own ("Costco", "Asian
    market"): that one is kept as a heading of its own."""
    words = [_singular(word) for word in
             "".join(c if c.isalnum() else " " for c in str(name).lower()).split()]
    for word in words:
        if word in _LABEL_WORDS:
            return _LABEL_WORDS[word]
    found = aisle_for(" ".join(words)) if words else "other"
    return None if found == "other" else found


def normal_order(order: object) -> list[str]:
    """A house's aisle order made whole: its known aisles first as it gave
    them, any it left out after, in the built-in order."""
    given = [a for a in order if a in AISLES] if isinstance(order, list) else []
    given = list(dict.fromkeys(given))
    return given + [aisle for aisle in AISLES if aisle not in given]


def in_aisle_order(items: list[dict], order: list[str]) -> list[dict]:
    """Items sorted by aisle (stable, so a recipe's own order holds within one):
    the order a flat list is written in."""
    rank = {aisle: index for index, aisle in enumerate(normal_order(order))}
    return sorted(items, key=lambda item: rank.get(item.get("aisle") or "other", len(rank)))
