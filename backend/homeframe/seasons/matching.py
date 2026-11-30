"""Which titles belong to a season, and the row a TV shows today.

A library item (plex.py) is matched by, strongest first:

    pinned      the admin put it in the season
    curated     in a Plex collection or under a Plex label named for the season
                (the household chose it)
    suggested   one of the season's suggested classics (model.py `suggest`),
                only with Overseerr set up (requests.py; service.py passes them
                as `suggested_keys`)
    genre       a whole genre this season takes (Horror, only for Halloween)
    title       a keyword as a whole word in the title
    summary     a keyword or phrase in the summary

Excluded titles never match. A title or summary match in one of the season's
`avoid_genres` is dropped (a horror film whose summary says "Christmas" is not
a Christmas movie), a curated or pinned one is not.

Where the household has curated enough titles for the row (pins, collections,
labels: at least `min_count`), only those are used and the guesses are left
out. Otherwise everything that matched is. With fewer than `min_count` titles
in the end there is no row at all.

The order changes once a day and is the same all day on every TV: a shuffle
seeded by the season and the date. Pinned titles lead, watched ones go last,
and TV shows (when a season takes them) come after the movies.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Any

PINNED, CURATED, SUGGESTED, GENRE, TITLE, SUMMARY = range(6)
KIND = {PINNED: "pinned", CURATED: "curated", SUGGESTED: "suggested", GENRE: "genre",
        TITLE: "title", SUMMARY: "summary"}
ROW_LIMIT = 30


@lru_cache(maxsize=1024)
def _word(term: str) -> re.Pattern[str]:
    # Whole words: "Elf" is not in "Shelf", "Santa" is in "Santa Claus".
    return re.compile(r"(?<!\w)" + re.escape(term.casefold()) + r"(?![\w])")


def has_word(text: str, terms: list[str]) -> str | None:
    folded = (text or "").casefold()
    for term in terms:
        if term and _word(term).search(folded):
            return term
    return None


def _tagged(tags: list[str], names: list[str]) -> str | None:
    """A collection or label named for the season: "Christmas" finds "Christmas Movies"."""
    for tag in tags or []:
        if has_word(tag, names):
            return tag
    return None


@dataclass(frozen=True)
class Match:
    item: dict[str, Any]
    tier: int
    why: str


def why(season: dict[str, Any], item: dict[str, Any]) -> Match | None:
    """How `item` belongs to `season`, or None. Exclusions are applied by `matches`."""
    key = str(item.get("rating_key") or "")
    if any(p["rating_key"] == key for p in season.get("include") or []):
        return Match(item, PINNED, "pinned")
    if item.get("type") == "show" and not season.get("shows"):
        return None
    if tag := _tagged(item.get("collections") or [], season.get("collections") or []):
        return Match(item, CURATED, f"collection: {tag}")
    if tag := _tagged(item.get("labels") or [], season.get("labels") or []):
        return Match(item, CURATED, f"label: {tag}")
    if key in (season.get("suggested_keys") or ()):
        return Match(item, SUGGESTED, "suggested")
    genres = item.get("genres") or []
    if genre := next(
        (g for g in genres if g.casefold() in {x.casefold() for x in season.get("genres") or []}),
        None,
    ):
        return Match(item, GENRE, f"genre: {genre}")
    avoid = {x.casefold() for x in season.get("avoid_genres") or []}
    if any(g.casefold() in avoid for g in genres):
        return None
    if term := has_word(item.get("title") or "", season.get("keywords") or []):
        return Match(item, TITLE, f"title: {term}")
    if term := has_word(item.get("summary") or "", season.get("summary_keywords") or []):
        return Match(item, SUMMARY, f"summary: {term}")
    return None


def matches(season: dict[str, Any], items: list[dict[str, Any]]) -> list[Match]:
    """Every title the season would take, before the curated-first rule and the count."""
    excluded = {p["rating_key"] for p in season.get("exclude") or []}
    out = []
    for item in items:
        if str(item.get("rating_key") or "") in excluded:
            continue
        found = why(season, item)
        if found is not None:
            out.append(found)
    return out


def chosen(season: dict[str, Any], items: list[dict[str, Any]]) -> tuple[list[Match], bool]:
    """The titles the row is made from, and whether only curated ones were used."""
    found = matches(season, items)
    curated = [m for m in found if m.tier <= CURATED]
    if len(curated) >= season.get("min_count", 3):
        return curated, True
    return found, False


def order(season_id: str, found: list[Match], day: date) -> list[Match]:
    """Today's order: the same all day, a different one tomorrow."""
    # From a fixed starting order, so the library's listing order doesn't matter.
    shuffled = sorted(found, key=lambda m: str(m.item.get("rating_key")))
    # Seeded by text: the same order in every process (str seeds don't use hash()).
    random.Random(f"{season_id}:{day.isoformat()}").shuffle(shuffled)  # noqa: S311 - an order, not a secret
    return sorted(shuffled, key=lambda m: (
        m.tier != PINNED,
        m.item.get("type") == "show",
        bool(m.item.get("watched")),
    ))


def row(
    season: dict[str, Any], items: list[dict[str, Any]], day: date, limit: int = ROW_LIMIT
) -> list[Match]:
    """The season's row for `day`, or [] when there are too few titles for one."""
    found, _curated = chosen(season, items)
    if len(found) < season.get("min_count", 3):
        return []
    return order(season["id"], found, day)[:limit]
