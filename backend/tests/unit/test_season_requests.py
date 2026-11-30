"""Request tiles in the seasonal rows and the TVs' Coming soon (homeframe/seasons/requests.py).

Never touches a real Overseerr: a stand-in answers the client's calls in
process, with payloads in the shapes overseerr/client.py hands back.
"""

from __future__ import annotations

import asyncio
from datetime import date

import pytest

from homeframe.overseerr.client import OverseerrError
from homeframe.seasons.model import builtin, check_season
from homeframe.seasons.requests import SeasonRequests, best_match, in_plex, norm, state_of
from homeframe.seasons.service import SeasonalRows, SeasonStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.secrets import SecretStore


def movie(key: str, title: str, year: int = 2000) -> dict:
    return {"rating_key": key, "type": "movie", "title": title, "year": year, "summary": "",
            "genres": [], "labels": [], "collections": [], "watched": False,
            "thumb": f"/library/metadata/{key}/thumb/1"}


def result(tmdb_id: int, title: str, year: int, poster: str = "") -> dict:
    """A search result as `OverseerrClient.search` returns it (public_result)."""
    return {"media_type": "movie", "tmdb_id": tmdb_id, "title": title, "year": str(year),
            "overview": "", "poster": poster or f"/p{tmdb_id}.jpg", "status": "not_requested"}


def request(tmdb_id: int, kind: str = "movie", media_status: int = 3) -> dict:
    return {"id": tmdb_id, "status": 2, "type": kind,
            "media": {"tmdbId": tmdb_id, "mediaType": kind, "status": media_status}}


class FakeSeerr:
    """The OverseerrClient calls requests.py makes, answered from dicts."""

    def __init__(self) -> None:
        self.catalogue: dict[str, list[dict]] = {}
        self.status: dict[int, int | None] = {}  # tmdb id -> media status (None: never asked)
        self.lists: dict[str, list[dict]] = {"pending": [], "processing": []}
        self.titles: dict[tuple[str, int], dict] = {}
        self.calls: list[tuple] = []
        self.down = False
        self.taken: set[int] = set()

    def _check(self) -> None:
        if self.down:
            raise OverseerrError("Could not reach Overseerr: refused", code="unreachable")

    async def search(self, query: str, *, page: int = 1) -> dict:
        self._check()
        self.calls.append(("search", query))
        return {"results": self.catalogue.get(query, []), "page": 1, "total_results": 0}

    async def details(self, media_type: str, tmdb_id: int) -> dict:
        self._check()
        self.calls.append(("details", media_type, tmdb_id))
        body = dict(self.titles.get((media_type, tmdb_id), {"id": tmdb_id}))
        status = self.status.get(tmdb_id)
        if status is not None:
            body["mediaInfo"] = {"tmdbId": tmdb_id, "status": status}
        return body

    async def requests(self, which: str, *, take: int = 20) -> list[dict]:
        self._check()
        self.calls.append(("requests", which))
        return self.lists.get(which, [])[:take]

    async def request_media(self, media_type: str, media_id: int, *, seasons=None) -> dict:
        self._check()
        self.calls.append(("request", media_type, media_id))
        if media_id in self.taken:
            raise OverseerrError("Already requested", code="duplicate")
        self.taken.add(media_id)
        self.status[media_id] = 2
        return {"id": 1, "status": "requested"}

    async def poster(self, path: str) -> tuple[bytes, str]:
        return b"\xff\xd8jpeg", "image/jpeg"


class FakeLibrary:
    def __init__(self, items: list[dict]) -> None:
        self.items = items

    async def scan(self, *, collections, labels):
        return [dict(i) for i in self.items]

    async def poster(self, thumb):
        return b"jpeg", "image/jpeg"


HALLOWEEN = [movie(str(k), f"Haunted House {k}") for k in range(1, 6)] + [
    movie("9", "Beetlejuice", 1988)
]


@pytest.fixture
def make_rows(tmp_path):
    def make(items: list[dict], day: date, *, configured: bool = True, seerr=None):
        secrets = SecretStore(tmp_path / "secrets.json", tmp_path / "secret.key")
        store = SeasonStore(JsonStore(tmp_path / "store").collection("config"), secrets)
        store.save_plex("http://plex.example:32400", token="secret-token")
        seerr = seerr or FakeSeerr()
        flag = [configured]
        requests = SeasonRequests(seerr, lambda: flag[0])
        rows = SeasonalRows(store, tmp_path / "cache", library=FakeLibrary(items),
                            clock=lambda: day, requests=requests)
        asyncio.run(rows.refresh())
        return rows, seerr, flag
    return make


def stock(seerr: FakeSeerr) -> FakeSeerr:
    """Halloween's suggestions as Overseerr knows them."""
    seerr.catalogue = {
        "Hocus Pocus": [result(10, "Hocus Pocus", 1993), result(11, "Hocus Pocus 2", 2022)],
        "Casper": [result(20, "Casper", 1995)],
        "The Nightmare Before Christmas": [result(30, "The Nightmare Before Christmas", 1993)],
        "Halloweentown": [result(40, "Halloweentown", 1998)],
        "The Addams Family": [result(50, "The Addams Family", 2019),
                              result(51, "The Addams Family", 1991)],
        "Ghostbusters": [result(60, "Ghostbusters", 1984)],
        "Beetlejuice": [result(70, "Beetlejuice", 1988)],
    }
    seerr.status = {10: None, 20: 2, 30: 3, 40: 5, 51: 1, 60: None, 70: 5}
    return seerr


# --- the pieces -------------------------------------------------------------------


def test_titles_compare_without_punctuation_or_case() -> None:
    assert norm("When Harry Met Sally...") == "when harry met sally"
    assert in_plex("Planes, Trains and Automobiles", 1987,
                   [movie("1", "Planes Trains and Automobiles", 1987)])
    assert not in_plex("Elf", 2003, [movie("1", "Elf", 1950)])  # another Elf
    assert in_plex("Elf", None, [movie("1", "Elf", 1950)])  # no year given: any Elf


def test_a_search_result_must_be_the_title_not_the_first_hit() -> None:
    hits = [result(1, "Hocus Pocus 2", 2022), result(2, "Hocus Pocus", 1993)]
    assert best_match("Hocus Pocus", 1993, hits)["tmdb_id"] == 2
    assert best_match("Hocus Pocus", None, hits)["tmdb_id"] == 2
    remakes = [result(3, "The Addams Family", 2019), result(4, "The Addams Family", 1991)]
    assert best_match("The Addams Family", 1991, remakes)["tmdb_id"] == 4
    assert best_match("Ghostbusters", 1984, hits) is None
    tv = {**result(5, "Hocus Pocus", 1993), "media_type": "tv"}
    assert best_match("Hocus Pocus", 1993, [tv]) is None


def test_a_status_is_a_tile_state() -> None:
    assert state_of(None) == "requestable"
    assert state_of({"status": 1}) == "requestable"
    assert state_of({"status": 2}) == "requested"
    assert state_of({"status": 3}) == "coming_soon"
    assert state_of({"status": 4}) == state_of({"status": 5}) == "available"


def test_suggested_titles_are_part_of_a_season() -> None:
    halloween = next(s for s in builtin() if s["id"] == "halloween")
    assert {"title": "Hocus Pocus", "year": 1993} in halloween["suggest"]

    # Stored before suggestions existed: the built-in ones. Cleared: none.
    old = {k: v for k, v in halloween.items() if k != "suggest"}
    assert check_season(old)["suggest"] == halloween["suggest"]
    assert check_season({**halloween, "suggest": []})["suggest"] == []
    custom = check_season({"id": "harvest", "name": "Harvest",
                           "window": {"kind": "fixed", "start": "09-01", "end": "09-30"},
                           "suggest": ["Babe", {"title": "babe", "year": None},
                                       {"title": "Fly Away Home", "year": 1996}]})
    assert custom["suggest"] == [{"title": "Babe", "year": None},
                                 {"title": "Fly Away Home", "year": 1996}]
    with pytest.raises(ValueError, match="suggested title"):
        check_season({**halloween, "suggest": [{"year": 1990}]})


# --- the rows ---------------------------------------------------------------------


def test_without_overseerr_the_rows_are_the_plex_rows_exactly(make_rows, tmp_path) -> None:
    rows, seerr, _ = make_rows(HALLOWEEN, date(2026, 10, 15), configured=False)
    asyncio.run(rows.refresh_requests())

    plain = SeasonalRows(rows.store, tmp_path / "cache", library=FakeLibrary(HALLOWEEN),
                         clock=lambda: date(2026, 10, 15))
    assert rows.rows() == plain.rows()
    assert "9" not in {i["rating_key"] for r in rows.rows() for i in r["items"]}
    assert all(set(i) == {"rating_key", "title", "year", "type", "poster"}
               for r in rows.rows() for i in r["items"])
    assert rows.coming_soon() == [] and seerr.calls == []


def test_a_row_ends_with_the_classics_not_in_plex(make_rows) -> None:
    rows, seerr, _ = make_rows(HALLOWEEN, date(2026, 10, 15), seerr=stock(FakeSeerr()))
    assert asyncio.run(rows.refresh_requests()) is True

    row = rows.rows()[0]
    plex = [i for i in row["items"] if i["rating_key"]]
    tiles = [i for i in row["items"] if not i["rating_key"]]
    # Beetlejuice matches no Halloween rule, but it is a suggested title in Plex.
    assert len(plex) == 6 and "9" in {i["rating_key"] for i in plex}
    # In the list's order; Beetlejuice is in Plex, Halloweentown available already.
    assert [(t["title"], t["request"]) for t in tiles] == [
        ("Hocus Pocus", "requestable"),
        ("Casper", "requested"),
        ("The Nightmare Before Christmas", "coming_soon"),
        ("The Addams Family", "requestable"),
        ("Ghostbusters", "requestable"),
    ]
    assert tiles[0] == {"rating_key": "", "title": "Hocus Pocus", "year": 1993, "type": "movie",
                        "poster": "/seerr/poster/p10.jpg", "tmdb_id": 10,
                        "request": "requestable"}
    assert tiles[3]["tmdb_id"] == 51  # the 1991 one, not the remake
    assert ("search", "Beetlejuice") not in seerr.calls  # in Plex: never looked up

    states = {s["title"]: s["state"] for s in next(
        p for p in rows.preview() if p["id"] == "halloween")["suggested"]}
    assert states["Beetlejuice"] == "in_plex" and states["Halloweentown"] == "available"
    beetlejuice = next(i for i in next(p for p in rows.preview() if p["id"] == "halloween")
                       ["items"] if i["rating_key"] == "9")
    assert beetlejuice["match"] == "suggested"


def test_requests_fill_out_a_short_row_but_never_make_one_alone(make_rows) -> None:
    few = HALLOWEEN[:1]  # one Plex title: too few for a row of its own
    seerr = stock(FakeSeerr())
    rows, _, _ = make_rows(few, date(2026, 10, 15), seerr=seerr)
    asyncio.run(rows.refresh_requests())
    items = rows.rows()[0]["items"]
    assert items[0]["rating_key"] == "1" and len(items) == 6

    # Nothing left to request (only requested / on their way): no row, as before.
    for tmdb_id in (10, 51, 60):
        seerr.status[tmdb_id] = 2
    asyncio.run(rows.refresh_requests())
    assert rows.rows() == []
    assert next(p for p in rows.preview() if p["id"] == "halloween")["shown"] is False


def test_out_of_season_nothing_is_looked_up(make_rows) -> None:
    rows, seerr, _ = make_rows(HALLOWEEN, date(2026, 8, 1), seerr=stock(FakeSeerr()))
    asyncio.run(rows.refresh_requests())
    assert rows.rows() == []
    assert not [c for c in seerr.calls if c[0] in ("search", "details")]


def test_a_title_is_searched_once_and_its_status_each_round(make_rows) -> None:
    rows, seerr, _ = make_rows(HALLOWEEN, date(2026, 10, 15), seerr=stock(FakeSeerr()))
    asyncio.run(rows.refresh_requests())
    asyncio.run(rows.refresh_requests())
    assert seerr.calls.count(("search", "Hocus Pocus")) == 1
    assert seerr.calls.count(("details", "movie", 10)) == 2


def test_requesting_a_tile(make_rows) -> None:
    rows, seerr, _ = make_rows(HALLOWEEN, date(2026, 10, 15), seerr=stock(FakeSeerr()))
    asyncio.run(rows.refresh_requests())
    before = rows.rows()

    assert asyncio.run(rows.request(10)) == "requested"
    assert ("request", "movie", 10) in seerr.calls
    tile = next(i for i in rows.rows()[0]["items"] if i.get("tmdb_id") == 10)
    assert tile["request"] == "requested" and rows.rows() is not before

    # Already requested (here, or by somebody else first): said, not sent again.
    assert asyncio.run(rows.request(10)) == "requested"
    assert seerr.calls.count(("request", "movie", 10)) == 1
    seerr.taken.add(60)
    assert asyncio.run(rows.request(60)) == "requested"
    # Not a title the TVs were offered: nothing is requested.
    assert asyncio.run(rows.request(999)) == ""
    assert ("request", "movie", 999) not in seerr.calls


def test_coming_soon_lists_open_requests_with_titles(make_rows) -> None:
    seerr = FakeSeerr()
    seerr.lists = {
        "processing": [request(100), request(200, "tv"), request(300, media_status=5)],
        "pending": [request(400, media_status=2), request(100)],
    }
    seerr.titles = {
        ("movie", 100): {"title": "Arrival", "releaseDate": "2016-11-11", "posterPath": "/a.jpg"},
        ("tv", 200): {"name": "Severance", "firstAirDate": "2022-02-18", "posterPath": "/s.jpg"},
        ("movie", 400): {"title": "Paddington 2", "releaseDate": "2017-11-10"},
    }
    rows, _, flag = make_rows(HALLOWEEN, date(2026, 8, 1), seerr=seerr)
    asyncio.run(rows.refresh_requests())

    assert rows.coming_soon() == [
        {"rating_key": "", "title": "Arrival", "year": 2016, "type": "movie",
         "poster": "/seerr/poster/a.jpg", "tmdb_id": 100, "request": "coming_soon"},
        {"rating_key": "", "title": "Severance", "year": 2022, "type": "show",
         "poster": "/seerr/poster/s.jpg", "tmdb_id": 200, "request": "coming_soon"},
        {"rating_key": "", "title": "Paddington 2", "year": 2017, "type": "movie",
         "poster": "", "tmdb_id": 400, "request": "requested"},
    ]
    asyncio.run(rows.refresh_requests())
    assert seerr.calls.count(("details", "movie", 100)) == 1  # titles are kept

    flag[0] = False  # Overseerr forgotten in the admin
    assert rows.coming_soon() == []


def test_coming_soon_leaves_out_what_plex_has(make_rows) -> None:
    """Overseerr's status lags the library: a requested film already in Plex is
    not coming soon, whatever its request record says."""
    seerr = FakeSeerr()
    seerr.lists = {
        "processing": [request(500), request(600, media_status=4),
                       request(700, "tv", media_status=4), request(800, "tv")],
        "pending": [request(900, media_status=2)],
    }
    seerr.titles = {
        ("movie", 500): {"title": "The Fifth Element", "releaseDate": "1997-05-07"},
        ("movie", 600): {"title": "Arrival", "releaseDate": "2016-11-11"},
        ("tv", 700): {"name": "Severance", "firstAirDate": "2022-02-18"},
        ("tv", 800): {"name": "Fifth Element", "firstAirDate": "1997-01-01"},
        ("movie", 900): {"title": "Platoon", "releaseDate": "1986-12-19"},
    }
    library = HALLOWEEN + [movie("20", "The Fifth Element", 1997), movie("21", "Platoon", 1986)]
    rows, _, _ = make_rows(library, date(2026, 8, 1), seerr=seerr)
    asyncio.run(rows.refresh_requests())

    # 500 and 900 are in Plex; 600 is a movie Overseerr calls partly available
    # (it has it); the show with some seasons in (4) has more on the way.
    assert [(t["title"], t["request"]) for t in rows.coming_soon()] == [
        ("Severance", "coming_soon"), ("Fifth Element", "coming_soon"),
    ]


def test_coming_soon_fills_up_past_titles_already_in_plex(make_rows) -> None:
    seerr = FakeSeerr()
    seerr.lists = {"processing": [request(i) for i in range(1000, 1030)], "pending": []}
    seerr.titles = {("movie", i): {"title": f"Film {i}", "releaseDate": "2001-01-01"}
                    for i in range(1000, 1030)}
    library = HALLOWEEN + [movie(str(i), f"Film {i}", 2001) for i in range(1000, 1010)]
    rows, _, _ = make_rows(library, date(2026, 8, 1), seerr=seerr)
    asyncio.run(rows.refresh_requests())

    assert [t["tmdb_id"] for t in rows.coming_soon()] == list(range(1010, 1030))


def test_overseerr_away_keeps_the_last_good_answers(make_rows) -> None:
    rows, seerr, _ = make_rows(HALLOWEEN, date(2026, 10, 15), seerr=stock(FakeSeerr()))
    asyncio.run(rows.refresh_requests())
    good = rows.rows()

    seerr.down = True
    assert asyncio.run(rows.refresh_requests()) is False
    assert rows.requests.error.startswith("Could not reach")
    assert rows.rows() == good
    with pytest.raises(OverseerrError):
        asyncio.run(rows.requests.request(10))


def test_a_request_elsewhere_reaches_the_tvs_on_the_next_round(make_rows) -> None:
    rows, seerr, _ = make_rows(HALLOWEEN, date(2026, 10, 15), seerr=stock(FakeSeerr()))
    pushed: list[int] = []

    async def push() -> None:
        pushed.append(1)

    assert asyncio.run(rows.tick(push)) is False  # the TVs got these with their config
    assert asyncio.run(rows.tick(push)) is False
    seerr.status[10] = 3  # approved in Overseerr's own app
    assert asyncio.run(rows.tick(push)) is True and pushed == [1]
