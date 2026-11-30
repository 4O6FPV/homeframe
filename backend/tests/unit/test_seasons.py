"""The seasonal movie rows (homeframe/seasons): windows, matching, the row.

Never touches a real Plex: the library is made-up items, and the Plex client is
driven through httpx's mock transport.
"""

from __future__ import annotations

import asyncio
from datetime import date

import httpx
import pytest

from homeframe.seasons import calendar, matching
from homeframe.seasons.model import BUILTIN_IDS, builtin, check_season, check_seasons
from homeframe.seasons.plex import PlexError, PlexLibrary, library_item
from homeframe.seasons.service import SeasonalRows, SeasonStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.secrets import SecretStore


def season(sid: str) -> dict:
    return next(s for s in builtin() if s["id"] == sid)


def movie(key: str, title: str, *, summary: str = "", genres=(), labels=(), collections=(),
          watched: bool = False, kind: str = "movie") -> dict:
    return {"rating_key": key, "type": kind, "title": title, "year": 2000, "summary": summary,
            "genres": list(genres), "labels": list(labels), "collections": list(collections),
            "watched": watched, "thumb": f"/library/metadata/{key}/thumb/1"}


# --- windows ------------------------------------------------------------------


@pytest.mark.parametrize(("year", "expected"), [
    (2024, date(2024, 3, 31)), (2025, date(2025, 4, 20)), (2026, date(2026, 4, 5)),
    (2027, date(2027, 3, 28)), (2038, date(2038, 4, 25)), (2285, date(2285, 3, 22)),
])
def test_easter_is_western_easter_sunday(year, expected) -> None:
    assert calendar.easter(year) == expected


def test_an_easter_window_is_days_around_it() -> None:
    window = {"kind": "easter", "before": 14, "after": 1}

    assert calendar.occurrence(window, 2026) == (date(2026, 3, 22), date(2026, 4, 6))
    assert calendar.is_active(window, date(2026, 3, 22))
    assert calendar.is_active(window, date(2026, 4, 6))
    assert not calendar.is_active(window, date(2026, 4, 7))
    assert not calendar.is_active(window, date(2026, 3, 21))


def test_thanksgiving_is_the_fourth_thursday_of_november() -> None:
    assert calendar.nth_weekday(2026, 11, 3, 4) == date(2026, 11, 26)
    assert calendar.nth_weekday(2027, 11, 3, 4) == date(2027, 11, 25)
    # The last Monday of May, and a 5th that the month doesn't have is its last.
    assert calendar.nth_weekday(2026, 5, 0, -1) == date(2026, 5, 25)
    assert calendar.nth_weekday(2026, 2, 0, 5) == date(2026, 2, 23)
    window = season("thanksgiving")["window"]
    assert calendar.is_active(window, date(2026, 11, 19))
    assert calendar.is_active(window, date(2026, 11, 27))
    assert not calendar.is_active(window, date(2026, 11, 28))


def test_a_fixed_window_wraps_the_new_year() -> None:
    window = {"kind": "fixed", "start": "12-26", "end": "01-02"}

    for day in (date(2026, 12, 26), date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 2)):
        assert calendar.is_active(window, day), day
    for day in (date(2026, 12, 25), date(2027, 1, 3), date(2026, 7, 1)):
        assert not calendar.is_active(window, day), day
    # Seen from January, the window it is in started last year.
    assert calendar.current(window, date(2027, 1, 1)) == (date(2026, 12, 26), date(2027, 1, 2))
    assert calendar.upcoming(window, date(2027, 1, 5)) == (date(2027, 12, 26), date(2028, 1, 2))


def test_a_plain_fixed_window_and_leap_day() -> None:
    halloween = season("halloween")["window"]
    assert calendar.is_active(halloween, date(2026, 10, 1))
    assert calendar.is_active(halloween, date(2026, 10, 31))
    assert not calendar.is_active(halloween, date(2026, 11, 1))
    assert calendar.upcoming(halloween, date(2026, 11, 1)) == (
        date(2027, 10, 1),
        date(2027, 10, 31),
    )

    leap = {"kind": "fixed", "start": "02-20", "end": "02-29"}
    assert calendar.occurrence(leap, 2027) == (date(2027, 2, 20), date(2027, 2, 28))
    assert calendar.occurrence(leap, 2028) == (date(2028, 2, 20), date(2028, 2, 29))


@pytest.mark.parametrize("window", [
    {"kind": "fixed", "start": "13-01", "end": "01-02"},
    {"kind": "fixed", "start": "02-30", "end": "03-01"},
    {"kind": "fixed", "start": "1-1", "end": "01-02"},
    {"kind": "easter", "before": -1, "after": 1},
    {"kind": "easter", "before": 400, "after": 1},
    {"kind": "nth_weekday", "month": 11, "weekday": 7, "nth": 4},
    {"kind": "nth_weekday", "month": 11, "weekday": 3, "nth": 0},
    {"kind": "lunar"},
    None,
])
def test_a_bad_window_is_refused(window) -> None:
    with pytest.raises(ValueError):
        calendar.check_window(window)


def test_the_builtin_seasons_are_valid_and_cover_the_year() -> None:
    assert check_seasons(builtin()) == builtin()
    assert set(BUILTIN_IDS) >= {"halloween", "christmas", "new_year", "valentines", "st_patricks",
                                "easter", "independence_day", "thanksgiving"}
    assert all(s["min_count"] == 3 for s in builtin())


def test_an_edit_keeps_its_shape() -> None:
    raw = {
        "id": "diwali",
        "name": "Diwali",
        "window": {"kind": "fixed", "start": "10-20", "end": "11-05"},
        "keywords": ["Diwali", " diwali ", ""],
        "include": [{"rating_key": 7, "title": "A Film"}],
    }
    out = check_season(raw)

    assert out["title"] == "Diwali" and out["builtin"] is False and out["enabled"] is True
    assert out["keywords"] == ["Diwali"]
    assert out["include"] == [{"rating_key": "7", "title": "A Film", "year": None}]
    with pytest.raises(ValueError):
        check_season({**raw, "id": "Not An Id"})
    with pytest.raises(ValueError):
        check_season({**raw, "min_count": 0})
    with pytest.raises(ValueError):
        check_seasons([raw, raw])


# --- matching -----------------------------------------------------------------


LIBRARY = [
    movie(
        "1",
        "The Nightmare Before Christmas",
        summary="The Pumpkin King of Halloween Town stumbles into Christmas Town.",
        genres=["Animation", "Family"],
    ),
    movie("2", "A Haunted Weekend", genres=["Comedy"]),
    movie("3", "Slasher Night", genres=["Horror"]),
    movie(
        "4", "Silent Night, Deadly Christmas", summary="A Christmas Eve killer.", genres=["Horror"]
    ),
    movie("5", "Elf on the Run", genres=["Comedy", "Family"]),
    movie("6", "Shelf Life", genres=["Drama"]),
    movie("7", "Snow Day", summary="Santa Claus is stuck at the North Pole.", genres=["Family"]),
    movie("8", "Santa Fe Trail", summary="A western set in Santa Fe.", genres=["Western"]),
    movie("9", "Office Party", genres=["Comedy"], collections=["Christmas Movies"]),
    movie("10", "Quiet Winter", genres=["Drama"], labels=["xmas"]),
]


def keys(found) -> list[str]:
    return sorted((m.item["rating_key"] for m in found), key=int)


def test_halloween_takes_horror_keywords_and_summaries() -> None:
    assert keys(matching.matches(season("halloween"), LIBRARY)) == ["1", "2", "3", "4"]


def test_horror_is_never_a_christmas_movie_by_keyword() -> None:
    found = matching.matches(season("christmas"), LIBRARY)

    # 4 says Christmas but is a horror film; 6 and 8 only contain the letters.
    assert keys(found) == ["1", "5", "7", "9", "10"]
    reasons = {m.item["rating_key"]: m.why for m in found}
    assert reasons["9"] == "collection: Christmas Movies"
    assert reasons["10"] == "label: xmas"
    assert reasons["5"] == "title: Elf"


def test_a_curated_horror_film_still_counts() -> None:
    curated = [*LIBRARY[:3], movie("4", "Silent Night, Deadly Christmas", genres=["Horror"],
                                   collections=["Christmas"])]
    assert "4" in keys(matching.matches(season("christmas"), curated))


def test_pins_and_exclusions() -> None:
    xmas = {**season("christmas"),
            "include": [{"rating_key": "6", "title": "Shelf Life", "year": None}],
            "exclude": [{"rating_key": "5", "title": "", "year": None},
                        {"rating_key": "6", "title": "", "year": None}]}
    found = matching.matches(xmas, LIBRARY)
    # Excluded wins over pinned and over a keyword.
    assert "5" not in keys(found) and "6" not in keys(found)

    pinned = {**season("christmas"), "include": [{"rating_key": "8", "title": "", "year": None}]}
    assert {m.item["rating_key"]: m.tier for m in matching.matches(pinned, LIBRARY)}[
        "8"
    ] == matching.PINNED


def test_curated_titles_win_when_there_are_enough() -> None:
    curated = [movie(str(k), f"Film {k}", collections=["Christmas"]) for k in range(20, 23)]
    found, curated_only = matching.chosen(season("christmas"), LIBRARY + curated)

    assert curated_only is True
    # The two curated in LIBRARY plus the three: the keyword guesses are left out.
    assert keys(found) == ["9", "10", "20", "21", "22"]

    found, curated_only = matching.chosen(season("christmas"), LIBRARY)
    assert curated_only is False and keys(found) == ["1", "5", "7", "9", "10"]


def test_too_few_titles_is_no_row() -> None:
    few = [
        movie("1", "A Christmas Wish"),
        movie("2", "Santa's Workshop"),
        movie("3", "Something Else"),
    ]
    assert matching.row(season("christmas"), few, date(2026, 12, 1)) == []
    assert len(matching.row({**season("christmas"), "min_count": 2}, few, date(2026, 12, 1))) == 2


def test_the_order_is_the_same_all_day_and_new_tomorrow() -> None:
    films = [movie(str(k), f"Christmas Film {k}") for k in range(30)]
    xmas = season("christmas")
    today = [m.item["rating_key"] for m in matching.row(xmas, films, date(2026, 12, 1))]
    again = [
        m.item["rating_key"] for m in matching.row(xmas, list(reversed(films)), date(2026, 12, 1))
    ]
    tomorrow = [m.item["rating_key"] for m in matching.row(xmas, films, date(2026, 12, 2))]

    assert today == again
    assert today != tomorrow
    assert sorted(today) == sorted(tomorrow)


def test_watched_go_last_pins_first_and_shows_after_movies() -> None:
    films = [movie(str(k), f"Christmas Film {k}", watched=k < 5) for k in range(10)]
    shows = [movie(str(k), f"Christmas Show {k}", kind="show") for k in range(10, 12)]
    xmas = {**season("christmas"), "include": [{"rating_key": "3", "title": "", "year": None}]}

    picked = matching.row(xmas, films + shows, date(2026, 12, 1))
    order = [m.item["rating_key"] for m in picked]
    assert order[0] == "3"  # pinned, though watched
    assert {m.item["rating_key"] for m in picked} == {str(k) for k in range(10)}  # shows are off
    assert [m.item["watched"] for m in picked[1:]] == [False] * 5 + [True] * 4

    with_shows = matching.row({**xmas, "shows": True}, films + shows, date(2026, 12, 1))
    assert [m.item["type"] for m in with_shows][-2:] == ["show", "show"]


# --- the Plex library ---------------------------------------------------------


def test_a_listing_item() -> None:
    item = library_item({"type": "movie", "ratingKey": 42, "title": "A Film", "year": 1999,
                         "viewCount": 2, "Genre": [{"tag": "Horror"}], "Label": [{"tag": "spooky"}],
                         "thumb": "/library/metadata/42/thumb/9"})
    assert item is not None
    assert (item["rating_key"], item["genres"], item["labels"], item["watched"]) == (
        "42",
        ["Horror"],
        ["spooky"],
        True,
    )
    show = library_item({"type": "show", "ratingKey": "5", "leafCount": 10, "viewedLeafCount": 4})
    assert show is not None and show["watched"] is False
    assert library_item({"type": "episode", "ratingKey": "6"}) is None


def fake_plex(token: str = "secret-token"):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(
            request.url.path + ("?" + request.url.query.decode() if request.url.query else "")
        )
        if request.headers.get("X-Plex-Token") != token:
            return httpx.Response(401)
        path, params = request.url.path, request.url.params
        mc = {
            "/": {"friendlyName": "Example Plex", "version": "1.40.0"},
            "/library/sections": {
                "Directory": [{"key": "1", "type": "movie"}, {"key": "2", "type": "artist"}]
            },
            "/library/sections/1/collections": {
                "Metadata": [
                    {"ratingKey": "900", "title": "Christmas Classics"},
                    {"ratingKey": "901", "title": "Best of 1999"},
                ]
            },
            "/library/collections/900/children": {"Metadata": [{"ratingKey": "11"}]},
            "/library/sections/1/label": {"Directory": [{"key": "77", "title": "Halloween"}]},
        }.get(path)
        if path == "/library/sections/1/all":
            if params.get("label") == "77":
                mc = {"Metadata": [{"ratingKey": "12"}]}
            else:
                mc = {"Metadata": [
                    {"type": "movie", "ratingKey": "11", "title": "Quiet Snow", "thumb": "/t/11"},
                    {"type": "movie", "ratingKey": "12", "title": "Night Walk", "thumb": "/t/12"},
                ]}
        if path == "/photo/:/transcode":
            return httpx.Response(200, content=b"jpeg", headers={"content-type": "image/jpeg"})
        if mc is None:
            return httpx.Response(404)
        return httpx.Response(200, json={"MediaContainer": mc})

    return handler, calls


def test_a_scan_reads_only_the_collections_and_labels_a_season_names() -> None:
    handler, calls = fake_plex()
    lib = PlexLibrary(lambda: "http://plex.example:32400", lambda: "secret-token",
                      transport=httpx.MockTransport(handler))

    items = {
        i["rating_key"]: i
        for i in asyncio.run(lib.scan(collections=["Christmas"], labels=["Halloween"]))
    }

    assert items["11"]["collections"] == ["Christmas Classics"]
    assert items["12"]["labels"] == ["Halloween"]
    assert "/library/collections/901/children" not in calls  # not named for a season
    assert not any(c.startswith("/library/sections/2") for c in calls)  # music is skipped
    assert asyncio.run(lib.identity()) == {"name": "Example Plex", "version": "1.40.0"}


def test_a_wrong_token_or_no_setup_says_so() -> None:
    handler, _ = fake_plex()
    wrong = PlexLibrary(
        lambda: "http://plex.example:32400", lambda: "nope", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(PlexError) as exc:
        asyncio.run(wrong.identity())
    assert exc.value.code == "invalid_token"

    unset = PlexLibrary(lambda: "", lambda: "")
    with pytest.raises(PlexError) as exc:
        asyncio.run(unset.identity())
    assert exc.value.code == "not_configured"


# --- the service --------------------------------------------------------------


class FakeLibrary:
    def __init__(self, items: list[dict]) -> None:
        self.items = items
        self.scans = 0
        self.posters = 0
        self.fail = False

    async def scan(self, *, collections, labels):
        if self.fail:
            raise PlexError("Could not reach Plex", code="unreachable")
        self.scans += 1
        return [dict(i) for i in self.items]

    async def poster(self, thumb):
        self.posters += 1
        return b"jpeg", "image/jpeg"


@pytest.fixture
def make_rows(tmp_path):
    def make(items: list[dict], day: date) -> tuple[SeasonalRows, FakeLibrary, list]:
        secrets = SecretStore(tmp_path / "secrets.json", tmp_path / "secret.key")
        store = SeasonStore(JsonStore(tmp_path / "store").collection("config"), secrets)
        store.save_plex("http://plex.example:32400", token="secret-token")
        lib = FakeLibrary(items)
        clock = [day]
        rows = SeasonalRows(store, tmp_path / "cache", library=lib, clock=lambda: clock[0])
        return rows, lib, clock
    return make


HALLOWEEN_FILMS = [movie(str(k), f"Haunted House {k}") for k in range(1, 6)]


def test_rows_only_in_season_and_cached(make_rows) -> None:
    rows, lib, clock = make_rows(HALLOWEEN_FILMS, date(2026, 10, 15))
    assert rows.rows() == []  # nothing scanned yet

    asyncio.run(rows.refresh())
    today = rows.rows()
    assert [r["title"] for r in today] == ["For Halloween"]
    assert today[0]["items"][0]["poster"].startswith("/plex/poster/")
    assert rows.rows() is today  # memoised: a TV's config costs nothing

    clock[0] = date(2026, 11, 2)
    assert rows.rows() == []


def test_an_edit_turning_a_season_off_hides_its_row(make_rows) -> None:
    rows, _, _ = make_rows(HALLOWEEN_FILMS, date(2026, 10, 15))
    asyncio.run(rows.refresh())
    seasons = rows.store.seasons()
    for s in seasons:
        if s["id"] == "halloween":
            s["enabled"] = False
    rows.store.save_seasons(seasons)

    assert rows.rows() == []
    assert next(p for p in rows.preview() if p["id"] == "halloween")["shown"] is False


def test_the_library_survives_a_restart_and_a_failed_scan(make_rows, tmp_path) -> None:
    rows, lib, _ = make_rows(HALLOWEEN_FILMS, date(2026, 10, 15))
    asyncio.run(rows.refresh())
    lib.fail = True
    out = asyncio.run(rows.refresh())

    assert out["ok"] is False and "reach Plex" in out["error"]
    again = SeasonalRows(
        rows.store, tmp_path / "cache", library=lib, clock=lambda: date(2026, 10, 15)
    )
    assert again.library_public()["items"] == 5
    assert again.rows()[0]["id"] == "halloween"


def test_a_season_starting_rescans_and_pushes(make_rows) -> None:
    rows, lib, clock = make_rows(HALLOWEEN_FILMS, date(2026, 9, 30))
    pushed: list[int] = []

    async def push() -> None:
        pushed.append(1)

    assert asyncio.run(rows.tick(push)) is False  # first round: stale library is read
    assert lib.scans == 1 and rows.rows() == []

    assert asyncio.run(rows.tick(push)) is False and lib.scans == 1  # nothing new

    clock[0] = date(2026, 10, 1)  # Halloween starts
    assert asyncio.run(rows.tick(push)) is True
    assert lib.scans == 2 and pushed == [1]


def test_posters_are_fetched_once(make_rows) -> None:
    rows, lib, _ = make_rows(HALLOWEEN_FILMS, date(2026, 10, 15))
    asyncio.run(rows.refresh())

    first = asyncio.run(rows.poster("1"))
    second = asyncio.run(rows.poster("1"))
    assert first is not None and first == second and lib.posters == 1
    assert asyncio.run(rows.poster("999")) is None
    assert asyncio.run(rows.poster("../1")) is None


def test_search_and_the_token_never_shown(make_rows) -> None:
    rows, _, _ = make_rows(HALLOWEEN_FILMS, date(2026, 10, 15))
    asyncio.run(rows.refresh())

    assert [h["rating_key"] for h in rows.search("house 3")] == ["3"]
    assert rows.store.plex_public() == {"base_url": "http://plex.example:32400", "has_token": True,
                                        "configured": True}


def test_one_countrys_seasons_are_offered_only_where_the_house_is():
    everywhere = {s["id"] for s in builtin()}
    assert {"thanksgiving", "independence_day", "christmas"} <= everywhere
    uk = {s["id"] for s in builtin("gb")}
    assert "christmas" in uk and "thanksgiving" not in uk and "independence_day" not in uk
    assert {s["id"] for s in builtin("US")} == everywhere
