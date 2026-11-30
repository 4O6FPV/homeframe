"""A season: its name, its window, and how its titles are found.

    {
      "id": "halloween", "name": "Halloween", "title": "For Halloween",
      "enabled": true, "builtin": true,
      "window": {...},                    # calendar.py
      "collections": ["Halloween"],       # Plex collections named for it
      "labels": ["halloween"],            # Plex labels
      "genres": ["Horror"],               # whole genres, only for this season
      "keywords": ["Haunted"],            # whole words in a title
      "summary_keywords": ["Halloween"],  # whole words or phrases in a summary
      "avoid_genres": [],                 # a keyword match in one of these is dropped
      "include": [{"rating_key": "101", "title": "…", "year": 1993}],   # pinned
      "exclude": [{"rating_key": "202", "title": "…", "year": 2001}],   # never
      "min_count": 3,                     # fewer matches than this: no row
      "shows": false,                     # TV shows as well (after the movies)
      "suggest": [{"title": "…", "year": 1993}]   # classics to offer for request
    }

`suggest` is a season's classics, by title (and year, when a title has been
made more than once): one that isn't in Plex is offered on the TVs as a tile
to request through Overseerr/Seerr (requests.py). With no Overseerr set up it
does nothing. A built-in season comes with a few; a stored season from before
they existed (no `suggest` at all) gets the built-in ones.

The built-in seasons are a starting point any household can change: turn one
off, move its dates, or add their own. Independence Day and Thanksgiving are
the US ones; the windows are only defaults.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from homeframe.seasons.calendar import check_window

ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
MIN_COUNT_DEFAULT = 3
MAX_WORDS = 60
MAX_PICKS = 200
MAX_SUGGESTIONS = 40
WORD_LISTS = ("collections", "labels", "genres", "keywords", "summary_keywords", "avoid_genres")

# Not in a Christmas or Easter row because "Christmas" is in the summary.
SCARY = ["Horror"]


def _season(
    id: str, name: str, title: str, window: dict[str, Any], *,
    collections: list[str], labels: list[str], keywords: list[str], summary_keywords: list[str],
    genres: list[str] | None = None, avoid_genres: list[str] | None = None,
    suggest: list[tuple[str, int]] | None = None,
) -> dict[str, Any]:
    return {
        "id": id, "name": name, "title": title, "enabled": True, "builtin": True,
        "window": window, "collections": collections, "labels": labels,
        "genres": genres or [], "keywords": keywords, "summary_keywords": summary_keywords,
        "avoid_genres": SCARY if avoid_genres is None else avoid_genres,
        "include": [], "exclude": [], "min_count": MIN_COUNT_DEFAULT, "shows": False,
        "suggest": [{"title": t, "year": y} for t, y in suggest or []],
    }


BUILTIN: list[dict[str, Any]] = [
    _season(
        "halloween",
        "Halloween",
        "For Halloween",
        {"kind": "fixed", "start": "10-01", "end": "10-31"},
        # Spooky is part of Halloween: the scary genre counts here and only here.
        collections=["Halloween", "Spooky", "Scary"],
        labels=["Halloween", "Spooky"],
        genres=["Horror"],
        keywords=[
            "Halloween",
            "Haunted",
            "Haunting",
            "Ghost",
            "Ghosts",
            "Witch",
            "Witches",
            "Vampire",
            "Zombie",
            "Zombies",
            "Pumpkin",
            "Spooky",
            "Monster House",
        ],
        summary_keywords=[
            "Halloween",
            "trick-or-treat",
            "trick-or-treating",
            "haunted house",
            "jack-o'-lantern",
            "Halloween Town",
        ],
        avoid_genres=[],
        suggest=[("Hocus Pocus", 1993), ("Beetlejuice", 1988), ("Casper", 1995),
                 ("The Nightmare Before Christmas", 1993), ("Halloweentown", 1998),
                 ("The Addams Family", 1991), ("Ghostbusters", 1984)],
    ),
    _season(
        "thanksgiving",
        "Thanksgiving",
        "For Thanksgiving",
        {"kind": "nth_weekday", "month": 11, "weekday": 3, "nth": 4, "before": 7, "after": 1},
        collections=["Thanksgiving"],
        labels=["Thanksgiving"],
        keywords=["Thanksgiving", "Pilgrim", "Pilgrims"],
        summary_keywords=["Thanksgiving"],
        suggest=[("Planes, Trains and Automobiles", 1987), ("Home for the Holidays", 1995),
                 ("Pieces of April", 2003)],
    ),
    _season(
        "christmas",
        "Christmas",
        "Christmas movies",
        {"kind": "fixed", "start": "11-20", "end": "12-26"},
        collections=["Christmas", "Xmas", "Holiday"],
        labels=["Christmas", "Xmas", "Holiday"],
        # "Santa" alone would be Santa Fe and Santa Monica too.
        keywords=[
            "Christmas",
            "Xmas",
            "Santa Claus",
            "Santa Clause",
            "Santa's",
            "Claus",
            "Grinch",
            "Scrooge",
            "Nutcracker",
            "Noel",
            "Elf",
            "Jingle",
            "Mistletoe",
            "Reindeer",
            "Sleigh",
            "Polar Express",
            "Christmas Carol",
            "Hanukkah",
        ],
        summary_keywords=["Christmas", "Santa Claus", "North Pole", "Christmas Eve", "Hanukkah"],
        suggest=[("Home Alone", 1990), ("Elf", 2003), ("It's a Wonderful Life", 1946),
                 ("A Christmas Story", 1983), ("The Polar Express", 2004),
                 ("The Muppet Christmas Carol", 1992),
                 ("National Lampoon's Christmas Vacation", 1989),
                 ("Miracle on 34th Street", 1947)],
    ),
    _season(
        "new_year",
        "New Year",
        "For New Year's",
        {"kind": "fixed", "start": "12-26", "end": "01-02"},
        collections=["New Year", "New Year's"],
        labels=["New Year"],
        keywords=["New Year", "New Year's", "New Year's Eve"],
        summary_keywords=["New Year's Eve", "New Year's Day"],
    ),
    _season(
        "valentines",
        "Valentine's Day",
        "For Valentine's Day",
        {"kind": "fixed", "start": "02-07", "end": "02-14"},
        collections=["Valentine's", "Valentines", "Date Night"],
        labels=["Valentine's", "Valentines"],
        genres=["Romance"],
        keywords=["Valentine", "Valentine's"],
        summary_keywords=["Valentine's Day"],
        suggest=[("When Harry Met Sally...", 1989), ("Notting Hill", 1999),
                 ("The Princess Bride", 1987)],
    ),
    _season(
        "st_patricks",
        "St Patrick's Day",
        "For St Patrick's Day",
        {"kind": "fixed", "start": "03-10", "end": "03-17"},
        collections=["St Patrick's", "St. Patrick's"],
        labels=["St Patrick's", "Irish"],
        keywords=["Irish", "Ireland", "Dublin", "Leprechaun"],
        summary_keywords=["St. Patrick's Day", "St Patrick's Day"],
    ),
    _season(
        "easter",
        "Easter",
        "For Easter",
        {"kind": "easter", "before": 14, "after": 1},
        collections=["Easter"],
        labels=["Easter"],
        keywords=["Easter", "Bunny"],
        summary_keywords=["Easter", "Easter Bunny"],
    ),
    _season(
        "independence_day",
        "Independence Day",
        "For the Fourth of July",
        {"kind": "fixed", "start": "06-28", "end": "07-04"},
        collections=["Fourth of July", "Independence Day"],
        labels=["Fourth of July", "Independence Day"],
        keywords=["Independence Day", "Fourth of July", "4th of July", "Patriot"],
        summary_keywords=["Fourth of July", "Independence Day", "July 4th"],
        avoid_genres=[],
        suggest=[("Independence Day", 1996), ("Jaws", 1975)],
    ),
]
BUILTIN_IDS = [s["id"] for s in BUILTIN]

#: The built-in seasons that are one country's (ISO 3166 codes): offered only where
#: the house is (its `region`, else Home Assistant's country), or everywhere when
#: neither is known. The rest are kept widely enough to offer to every house.
REGIONS: dict[str, tuple[str, ...]] = {
    "thanksgiving": ("US",),
    "independence_day": ("US",),
}


def builtin(region: str = "") -> list[dict[str, Any]]:
    """The built-in seasons for a house in `region` (empty: all of them)."""
    region = (region or "").strip().upper()
    return [
        copy.deepcopy(s) for s in BUILTIN
        if not region or s["id"] not in REGIONS or region in REGIONS[s["id"]]
    ]


def _words(raw: Any, key: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(w, str) for w in raw):
        raise ValueError(f"{key} is a list of words")
    out: list[str] = []
    for word in (w.strip()[:80] for w in raw):
        if word and word.casefold() not in (o.casefold() for o in out):
            out.append(word)
    if len(out) > MAX_WORDS:
        raise ValueError(f"at most {MAX_WORDS} {key}")
    return out


def _picks(raw: Any, key: str) -> list[dict[str, Any]]:
    """Pinned or excluded titles, by Plex rating key (title and year kept for the admin)."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"{key} is a list of titles")
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict) or not str(item.get("rating_key") or "").strip():
            raise ValueError(f"each of {key} needs a rating_key")
        key_ = str(item["rating_key"]).strip()[:32]
        if any(o["rating_key"] == key_ for o in out):
            continue
        year = item.get("year")
        out.append({"rating_key": key_, "title": str(item.get("title") or "")[:200],
                    "year": year if isinstance(year, int) and not isinstance(year, bool) else None})
    if len(out) > MAX_PICKS:
        raise ValueError(f"at most {MAX_PICKS} {key}")
    return out


def _suggestions(raw: Any) -> list[dict[str, Any]]:
    """Titles to offer for request: a title, and a year when there is one."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("suggest is a list of titles")
    out: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, str):
            item = {"title": item}
        if not isinstance(item, dict) or not str(item.get("title") or "").strip():
            raise ValueError("each suggested title needs a title")
        title = str(item["title"]).strip()[:200]
        year = item.get("year")
        if not isinstance(year, int) or isinstance(year, bool) or not 1880 <= year <= 2100:
            year = None
        if any(o["title"].casefold() == title.casefold() and o["year"] == year for o in out):
            continue
        out.append({"title": title, "year": year})
    if len(out) > MAX_SUGGESTIONS:
        raise ValueError(f"at most {MAX_SUGGESTIONS} suggested titles")
    return out


def check_season(raw: Any) -> dict[str, Any]:
    """One season from an edit, in shape, or ValueError naming what is wrong."""
    if not isinstance(raw, dict):
        raise ValueError("a season is an object")
    sid = str(raw.get("id") or "")
    if not ID.match(sid):
        raise ValueError(f"season id {sid!r}: lowercase letters, digits, - and _")
    name = str(raw.get("name") or "").strip()[:60]
    if not name:
        raise ValueError(f"{sid}: a season needs a name")
    try:
        window = check_window(raw.get("window"))
        lists = {key: _words(raw.get(key), key) for key in WORD_LISTS}
        include, exclude = (
            _picks(raw.get("include"), "include"),
            _picks(raw.get("exclude"), "exclude"),
        )
        # Absent (a season stored before suggestions existed): a built-in's own.
        suggest = (
            _suggestions(raw["suggest"]) if "suggest" in raw
            else next((s["suggest"] for s in builtin() if s["id"] == sid), [])
        )
    except ValueError as exc:
        raise ValueError(f"{name}: {exc}") from exc
    min_count = raw.get("min_count", MIN_COUNT_DEFAULT)
    if not isinstance(min_count, int) or isinstance(min_count, bool) or not 1 <= min_count <= 50:
        raise ValueError(f"{name}: the fewest titles for a row is 1 to 50")
    return {
        "id": sid, "name": name,
        "title": str(raw.get("title") or "").strip()[:60] or name,
        "enabled": bool(raw.get("enabled", True)),
        "builtin": sid in BUILTIN_IDS,
        "window": window, **lists,
        "include": include,
        # A title is pinned or excluded, not both: the exclusion wins.
        "exclude": exclude,
        "min_count": min_count, "shows": bool(raw.get("shows", False)),
        "suggest": suggest,
    }


def check_seasons(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        raise ValueError("seasons is a list")
    if len(raw) > 40:
        raise ValueError("at most 40 seasons")
    out = [check_season(item) for item in raw]
    ids = [s["id"] for s in out]
    if len(set(ids)) != len(ids):
        raise ValueError("two seasons have the same id")
    return out
