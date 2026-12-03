"""Which title a spoken request means (docs/help/seerr.md, "Ask for it by voice").

"Request Dune Part Two", "add the Up series to the download queue", "download
the new season of Severance", "request the one with Keanu Reeves about a
hitman": the words are a title with hints around it. `parse` takes the hints
off (a kind: series, show, movie, documentary, animated; a year; a season; an
actor), `rank` scores Overseerr's search results against what is left, and
`decide` says whether one result is clearly it or the caller must be asked.

Asking is the safe answer. A request starts a download nobody may want, so a
title is picked on its own only when it stands out: the same title and nothing
else that fits as well ("the Up series" once matched Pixar's Up, 2009,
not the documentary series, 2026-12-02). Otherwise the two or three best are
described in a spoken question, and returned as data for an assistant to
follow up with a year or a kind.

Pure functions over Overseerr's raw search results (`OverseerrClient.search_raw`):
no I/O here, so the ranking is tested on its own.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

# TMDB's genre ids that a hint names.
DOCUMENTARY = 99
ANIMATION = 16

#: A clear winner leads the next result by at least this many points.
CLEAR_LEAD = 25
#: A result whose title matches less than this is not a candidate at all.
MIN_TITLE = 30
#: Candidates described when asking.
ASK_TOP = 3

_SPACES = re.compile(r"\s+")
_NOT_WORD = re.compile(r"[^\w]+")
_YEAR = re.compile(r"\b(?:from |in |\()?((?:19|20)\d\d)\)?\s*$")
_SEASON_N = re.compile(r"^(?:season|series) (\d{1,2}) of (.+)$")
_SEASON_N_AFTER = re.compile(r"^(.+?) season (\d{1,2})$")
_LATEST = re.compile(
    r"^(?:the )?(?:new|newest|latest|last|next|current|most recent) (?:season|series) of (.+)$"
)
_LATEST_AFTER = re.compile(r"^(.+?)(?:'s)? (?:new|newest|latest) season$")
_ALL_SEASONS = re.compile(r"^(?:all|every|each) (?:the )?(?:seasons|series) of (.+)$")
_WITH = re.compile(r"^(.*?)\s*\b(?:the one |the movie |the show |one )?"
                   r"(?:with|starring|featuring)\s+(.+)$")
_ONE_WITH = re.compile(r"^(?:the )?(?:one|movie|film|show|series) (?:with|starring) (.+)$")
_ABOUT = re.compile(r"\s+about\s+.+$")

# Words around a title that are hints, not part of it. Order matters: longer first.
_KIND_WORDS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("documentary series", {"media_type": "tv", "documentary": True}),
    ("docuseries", {"media_type": "tv", "documentary": True}),
    ("tv series", {"media_type": "tv"}),
    ("tv show", {"media_type": "tv"}),
    ("mini series", {"media_type": "tv"}),
    ("miniseries", {"media_type": "tv"}),
    ("series", {"media_type": "tv", "series_word": True}),
    ("show", {"media_type": "tv"}),
    ("documentary", {"documentary": True}),
    ("docs", {"documentary": True}),
    ("animated movie", {"media_type": "movie", "animated": True}),
    ("animated film", {"media_type": "movie", "animated": True}),
    ("cartoon", {"animated": True}),
    ("animated", {"animated": True}),
    ("movie", {"media_type": "movie"}),
    ("film", {"media_type": "movie"}),
)
_FILLER_LEAD = re.compile(r"^(?:please |can you |could you |go |and |request |download )*")
_FILLER_TAIL = re.compile(
    r"\s+(?:to (?:the |my )?(?:download|downloads|request|requests)(?: queue| list)?"
    r"|on plex|for me|please|in plex)$"
)


def norm(text: str) -> str:
    """Comparable: "Dune: Part Two" and "dune part 2" are both "dune part two"."""
    text = (text or "").casefold().replace("&", " and ")
    words = _NOT_WORD.sub(" ", text).split()
    numbers = {"1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "ii": "two",
               "iii": "three", "iv": "four"}
    words = [numbers.get(w, w) for w in words]
    return " ".join(words)


def _bare(text: str) -> str:
    """Normalized without a leading "the" / "a"."""
    words = norm(text).split()
    if len(words) > 1 and words[0] in ("the", "a", "an"):
        words = words[1:]
    return " ".join(words)


@dataclass
class Hints:
    """What the words asked for, beside the title."""

    title: str
    media_type: str | None = None  # "movie" | "tv"
    year: int | None = None
    documentary: bool = False
    animated: bool = False
    #: An actor or other person named ("the one with Keanu Reeves").
    person: str | None = None
    #: "latest", "all", or season numbers. None: the caller's own choice.
    seasons: str | list[int] | None = None
    #: The word "series" was said: TV, or a run of documentary films ("the Up series").
    series_word: bool = False
    #: The title before kind words were taken off it ("the truman show"): a title
    #: matching it exactly keeps its own word ("The Truman Show" is not a show).
    whole: str = ""
    #: The kind came from the words (not the caller's field), so `whole` may undo it.
    kind_from_words: bool = False
    said: str = ""

    def public(self) -> dict[str, Any]:
        return {
            "title": self.title, "media_type": self.media_type, "year": self.year,
            "documentary": self.documentary, "animated": self.animated,
            "person": self.person, "seasons": self.seasons,
        }


def parse(
    text: str,
    *,
    media_type: str | None = None,
    year: int | None = None,
    seasons: str | list[int] | None = None,
) -> Hints:
    """Take the hints off the words; the caller's own fields win over the words."""
    said = _SPACES.sub(" ", (text or "").strip())
    words = said.casefold().strip(" .?!")
    words = _FILLER_LEAD.sub("", words)
    queued = False
    while True:
        cut = _FILLER_TAIL.sub("", words)
        if cut == words:
            break
        queued = queued or " to " in words[len(cut):] + " "
        words = cut
    # "add The Bear to the download queue": "add" went with "to the queue".
    if queued and words.startswith("add "):
        words = words[4:]
    hints = Hints(title="", said=said)

    # Seasons first: "the new season of Severance", "season 2 of The Bear".
    if m := _LATEST.match(words):
        hints.seasons, hints.media_type, words = "latest", "tv", m.group(1)
    elif m := _LATEST_AFTER.match(words):
        hints.seasons, hints.media_type, words = "latest", "tv", m.group(1)
    elif m := _ALL_SEASONS.match(words):
        hints.seasons, hints.media_type, words = "all", "tv", m.group(1)
    elif m := _SEASON_N.match(words):
        hints.seasons, hints.media_type, words = [int(m.group(1))], "tv", m.group(2)
    elif m := _SEASON_N_AFTER.match(words):
        hints.seasons, hints.media_type, words = [int(m.group(2))], "tv", m.group(1)

    # "… about a hitman" describes, it isn't the title.
    words = _ABOUT.sub("", words)
    # An actor: "the one with Keanu Reeves", "John Wick with Keanu Reeves".
    if m := _ONE_WITH.match(words):
        hints.person, words = m.group(1).strip(), ""
    elif (m := _WITH.match(words)) and m.group(1).strip():
        before = m.group(1).strip()
        # "With" inside a title ("Gone with the Wind") stays: only a name-like tail
        # of two or three words after "with"/"starring" is taken as a person.
        person = m.group(2).strip()
        if 1 <= len(person.split()) <= 3 and not person.startswith(("the ", "a ")):
            hints.person, words = person, before

    # A year at the end: "Dune 1984", "Dune from 1984", "Dune (1984)".
    if m := _YEAR.search(words):
        rest = words[: m.start()].strip()
        if rest:
            hints.year, words = int(m.group(1)), rest

    # Kind words anywhere around the title ("the Up series", "Up documentary").
    hints.whole = words.strip()
    for phrase, says in _KIND_WORDS:
        pattern = re.compile(rf"(?:^|\s){re.escape(phrase)}(?:$|\s)")
        if pattern.search(words):
            rest = pattern.sub(" ", words).strip()
            if not rest:
                continue  # the title is the word itself ("The Show", "Series")
            words = rest
            hints.kind_from_words = True
            for key, value in says.items():
                if key == "media_type" and hints.media_type is not None:
                    continue
                setattr(hints, key, value)
    # A year said before the kind word ("Dune 1984 movie").
    if hints.year is None and (m := _YEAR.search(words)):
        rest = words[: m.start()].strip()
        if rest:
            hints.year, words = int(m.group(1)), rest
    words = re.sub(r"^(?:the )?(?:one )?(?:called|named|titled) ", "", words)
    words = re.sub(r"\s+(?:one|the)$", "", words).strip(" ,.")
    # "the Up series": a leading "the" that went with the kind word is not the title's.
    if hints.kind_from_words:
        if words.startswith("the ") and len(words.split()) == 2:
            words = words[4:]
    hints.title = words.strip()

    if hints.whole == hints.title:
        hints.whole = ""
    if media_type in ("movie", "tv"):
        hints.media_type = media_type
        hints.kind_from_words = False
    if year:
        hints.year = year
    if seasons is not None:
        hints.seasons = seasons
        hints.media_type = hints.media_type or "tv"
    return hints


# --- ranking ---------------------------------------------------------------------


def _year_of(item: dict[str, Any]) -> int | None:
    date = str(item.get("releaseDate") or item.get("firstAirDate") or "")
    return int(date[:4]) if len(date) >= 4 and date[:4].isdigit() else None


def title_of(item: dict[str, Any]) -> str:
    return str(item.get("title") or item.get("name") or "")


def _title_score(want: str, item: dict[str, Any]) -> int:
    if not want:
        return MIN_TITLE  # an actor alone: every result of theirs is a candidate
    best = 0
    for name in (title_of(item), item.get("originalTitle"), item.get("originalName")):
        if not name:
            continue
        got, got_bare, want_bare = norm(name), _bare(name), _bare(want)
        if got == norm(want) or got_bare == want_bare:
            score = 100
        elif got_bare.startswith(want_bare + " ") or want_bare.startswith(got_bare + " "):
            score = 45
        elif set(want_bare.split()) <= set(got_bare.split()):
            score = 35
        elif want_bare in got_bare:
            score = 30
        else:
            score = 0
        best = max(best, score)
    return best


@dataclass
class Scored:
    item: dict[str, Any]
    score: float
    title: int
    fits: bool  # every hint said is met
    why: list[str] = field(default_factory=list)


def score(item: dict[str, Any], hints: Hints, *, known_for: set[int] | None = None) -> Scored:
    kind = item.get("mediaType")
    genres = set(item.get("genreIds") or [])
    title = _title_score(hints.title, item)
    if hints.whole and hints.kind_from_words and _title_score(hints.whole, item) == 100:
        # "The Truman Show": the kind word was the title's own.
        hints = Hints(title=hints.whole, year=hints.year, person=hints.person,
                      seasons=hints.seasons)
        title = 100
    points = float(title)
    fits = title >= MIN_TITLE
    why: list[str] = []
    if hints.media_type:
        if kind == hints.media_type:
            points += 40
        elif hints.series_word and kind == "movie" and DOCUMENTARY in genres:
            # "The Up series" is a run of documentary films on TMDB: a documentary
            # film fits "series" well enough to be offered, not to be chosen alone.
            points += 10
            why.append("series_of_films")
        else:
            points -= 60
            fits = False
            why.append("kind")
    if hints.documentary:
        if DOCUMENTARY in genres:
            points += 45
        else:
            points -= 30
            fits = False
            why.append("not_documentary")
    if hints.animated:
        if ANIMATION in genres:
            points += 30
        else:
            points -= 20
            fits = False
            why.append("not_animated")
    if hints.year is not None:
        year = _year_of(item)
        if year == hints.year:
            points += 50
        elif year is not None and abs(year - hints.year) == 1:
            points += 30
        else:
            points -= 40
            fits = False
            why.append("year")
    if known_for is not None:
        if item.get("id") in known_for:
            points += 60
        else:
            points -= 25
            fits = False
            why.append("person")
    popularity = float(item.get("popularity") or 0.0)
    points += min(20.0, 4.0 * math.log10(1.0 + max(popularity, 0.0)))
    return Scored(item=item, score=points, title=title, fits=fits, why=why)


def rank(
    results: list[dict[str, Any]], hints: Hints, *, known_for: set[int] | None = None
) -> list[Scored]:
    """Movies and shows that could be it, best first."""
    seen: set[tuple[str, Any]] = set()
    out: list[Scored] = []
    for item in results:
        kind = item.get("mediaType")
        if kind not in ("movie", "tv") or not item.get("id"):
            continue
        key = (kind, item.get("id"))
        if key in seen:
            continue
        seen.add(key)
        scored = score(item, hints, known_for=known_for)
        if scored.title >= MIN_TITLE or (known_for and item.get("id") in known_for):
            out.append(scored)
    out.sort(key=lambda s: s.score, reverse=True)
    return out


def known_for(results: list[dict[str, Any]], person: str) -> set[int]:
    """The titles a person is known for, from a search for their name."""
    want = norm(person)
    ids: set[int] = set()
    for item in results:
        if item.get("mediaType") != "person":
            continue
        if want not in norm(str(item.get("name") or "")):
            continue
        for title in item.get("knownFor") or []:
            if isinstance(title, dict) and title.get("id"):
                ids.add(int(title["id"]))
    return ids


def needs_another_search(ranked: list[Scored]) -> bool:
    """Whether the results don't fit what was said, so another wording is worth a try."""
    return not any(s.fits for s in ranked[:5])


def rewordings(hints: Hints) -> list[str]:
    """Other searches for the same thing, when the first found nothing that fits."""
    t = hints.title
    out: list[str] = []
    if hints.series_word or hints.media_type == "tv":
        out += [f"{t} series", f"the {t} series"]
    if hints.documentary:
        out.append(f"{t} documentary")
    if hints.series_word:
        out.append(f"{t} collection")
    if hints.person and t:
        out.append(hints.person)
    if t.startswith("the "):
        out.append(t[4:])
    return [q for q in dict.fromkeys(out) if q.strip() and q != t]


@dataclass
class Decision:
    pick: dict[str, Any] | None
    candidates: list[dict[str, Any]]
    ambiguous: bool


def decide(ranked: list[Scored]) -> Decision:
    """One clear winner, or the few to ask about. A winner must fit every hint said
    and lead the next candidate by CLEAR_LEAD."""
    if not ranked:
        return Decision(pick=None, candidates=[], ambiguous=False)
    top = ranked[0]
    rest = ranked[1:]
    clear = top.fits and top.title >= MIN_TITLE and not top.why and (
        not rest or top.score - rest[0].score >= CLEAR_LEAD
    )
    # Several with exactly the title said ("Dune" 2021 and 1984): those are the question,
    # not a longer title that only starts the same ("Dune: Part Two").
    exact = [s for s in ranked if s.title == 100]
    pool = exact if len(exact) >= 2 else ranked
    candidates = [s.item for s in pool[:ASK_TOP]]
    if clear:
        return Decision(pick=top.item, candidates=candidates, ambiguous=False)
    return Decision(pick=None, candidates=candidates, ambiguous=True)


# --- words -------------------------------------------------------------------------


def kind_words(item: dict[str, Any]) -> str:
    genres = set(item.get("genreIds") or [])
    tv = item.get("mediaType") == "tv"
    if DOCUMENTARY in genres:
        return "documentary series" if tv else "documentary"
    if ANIMATION in genres:
        return "animated show" if tv else "animated movie"
    return "show" if tv else "movie"


def label(item: dict[str, Any]) -> str:
    """"Dune: Part Two (2024)"."""
    year = _year_of(item)
    return f"{title_of(item)} ({year})" if year else title_of(item)


def describe(item: dict[str, Any]) -> str:
    """How a candidate is said in a question: "Up, the 2009 animated movie"."""
    year = _year_of(item)
    kind = kind_words(item)
    return f"{title_of(item)}, the {year} {kind}" if year else f"{title_of(item)}, the {kind}"


def _or_list(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    if len(parts) == 2:
        return f"{parts[0]} or {parts[1]}"
    return ", ".join(parts[:-1]) + f", or {parts[-1]}"


def question(said_title: str, candidates: list[dict[str, Any]]) -> str:
    """The spoken question for an unclear request."""
    if not candidates:
        return ""
    titles = {norm(title_of(c)) for c in candidates}
    years = [_year_of(c) for c in candidates]
    if len(titles) == 1 and all(years) and len(set(years)) == len(years):
        name = title_of(candidates[0]) or said_title
        options = []
        for c, y in zip(candidates, years, strict=True):
            kinds = {kind_words(o) for o in candidates}
            options.append(str(y) if len(kinds) == 1 else f"the {y} {kind_words(c)}")
        return (f"I found {len(candidates)} matches for {name}; which year? "
                f"{_or_list(options)}?")
    return f"Did you mean {_or_list([describe(c) for c in candidates])}?"


def candidate_public(item: dict[str, Any]) -> dict[str, Any]:
    """A candidate as data, for an assistant to follow up with."""
    return {
        "media_type": item.get("mediaType"),
        "tmdb_id": item.get("id"),
        "title": title_of(item),
        "year": _year_of(item),
        "kind": kind_words(item),
        "description": describe(item),
        "popularity": item.get("popularity"),
    }
