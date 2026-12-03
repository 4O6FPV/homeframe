"""Asking Seerr for a title (homeframe/overseerr/requesting.py): by voice and from
a TV's search, with who may ask. Seerr is a stand-in behind httpx.MockTransport
(tests/doubles/fake_seerr.py): nothing is ever requested for real."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

from homeframe.overseerr.client import OverseerrError
from homeframe.overseerr.requesting import MediaRequests, refusal_for_person, season_states
from tests.doubles.fake_seerr import (
    FakeSeerr,
    StubConfig,
    client_for,
    movie,
    show,
    show_details,
)

DUNE_TWO = movie(693134, "Dune: Part Two", 2024, popularity=400.0)
DUNE_2021 = movie(438631, "Dune", 2021, popularity=180.0)
DUNE_1984 = movie(841, "Dune", 1984, popularity=40.0)
DUNE_SHOW = show(2000, "Dune", 2000, popularity=12.0)
OPPENHEIMER = movie(872585, "Oppenheimer", 2023, status=5, popularity=300.0, rating_key="4242")
SEVERANCE = show(95396, "Severance", 2022, status=4, popularity=150.0)
THE_BEAR = show(136315, "The Bear", 2022, popularity=200.0)
PIXAR_UP = movie(14160, "Up", 2009, popularity=120.0, genres=(16, 35))
UP_63 = movie(600001, "63 Up", 2019, popularity=6.0, genres=(99,))
UP_56 = movie(600002, "56 Up", 2012, popularity=5.0, genres=(99,))


@dataclass
class Policy:
    profile: str
    ended: bool = False


@dataclass
class Assignment:
    profile: str = "adult"
    expires: date | None = None


@dataclass
class StubPermissions:
    """The permissions service's two calls this module makes (docs/PERMISSIONS.md)."""

    screens: dict[str, str] = field(default_factory=dict)
    people: dict[str, Assignment] = field(default_factory=dict)

    def policies_for(self, caller: str) -> list[Policy]:
        profile = self.screens.get(caller)
        return [Policy(profile)] if profile and profile != "adult" else []

    def person_assignment(self, person_id: str | None) -> Assignment:
        return self.people.get(person_id or "", Assignment())


class StubAudit:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    def record(self, **entry: Any) -> None:
        self.entries.append(entry)


class StubPeople:
    def __init__(self, *people: Any) -> None:
        self._people = {p.id: p for p in people}

    def get(self, person_id: str) -> Any:
        return self._people.get(person_id)

    def list(self) -> list[Any]:
        return list(self._people.values())


def kid(pid: str, name: str) -> Any:
    return SimpleNamespace(id=pid, entity_id="", display_name=name, kid=True)


@pytest.fixture
def seerr() -> FakeSeerr:
    fake = FakeSeerr()
    fake.searches.update({
        "dune part two": [DUNE_TWO, DUNE_2021],
        "dune": [DUNE_2021, DUNE_1984, DUNE_SHOW, DUNE_TWO],
        "oppenheimer": [OPPENHEIMER],
        "severance": [SEVERANCE],
        "the bear": [THE_BEAR],
        "up": [PIXAR_UP],
        "the up series": [PIXAR_UP],
        "up series": [UP_63, UP_56, PIXAR_UP],
    })
    fake.details[("tv", 95396)] = show_details(SEVERANCE, {1: 5, 2: 5, 3: None},
                                                episodes={3: 10})
    fake.details[("tv", 136315)] = show_details(THE_BEAR, {1: None, 2: None, 3: None})
    return fake


def requests_for(seerr: FakeSeerr, **ctx: Any) -> MediaRequests:
    context = SimpleNamespace(overseerr_config=StubConfig(), audit=StubAudit(),
                              people=ctx.pop("people", StubPeople()), **ctx)
    return MediaRequests(context, client_for(seerr))


def voice(service: MediaRequests, text: str, **kw: Any) -> dict[str, Any]:
    return asyncio.run(service.by_voice(text, **kw))


def test_a_clear_title_is_requested_and_said(seerr) -> None:
    out = voice(requests_for(seerr), "Dune Part Two")
    assert out["outcome"] == "requested" and out["ok"] is True
    assert out["speech"] == "Requested Dune: Part Two (2024)."
    assert out["match"]["tmdb_id"] == 693134
    assert seerr.requested == [{"mediaType": "movie", "mediaId": 693134}]


def test_an_unclear_title_is_a_question_and_nothing_is_requested(seerr) -> None:
    out = voice(requests_for(seerr), "Dune")
    assert out["outcome"] == "ambiguous" and out["ok"] is False
    assert out["speech"].startswith("I found 3 matches for Dune; which year?")
    assert [c["year"] for c in out["candidates"]] == [2021, 1984, 2000]
    assert seerr.requested == []
    # The assistant follows up with the year: now it is clear.
    again = voice(requests_for(seerr), "Dune", year=1984)
    assert again["outcome"] == "requested" and seerr.requested[-1]["mediaId"] == 841


def test_the_up_series_searches_again_and_asks(seerr) -> None:
    out = voice(requests_for(seerr), "request the Up series")
    assert "up series" in seerr.queries  # the reworded search
    assert out["outcome"] == "ambiguous" and seerr.requested == []
    assert "63 Up, the 2019 documentary" in out["speech"]
    assert "Up, the 2009 animated movie" in out["speech"]
    assert {c["tmdb_id"] for c in out["candidates"]} >= {600001, 14160}


def test_already_in_plex_is_said_not_requested(seerr) -> None:
    out = voice(requests_for(seerr), "Oppenheimer")
    assert out["outcome"] == "in_plex" and out["speech"] == "Oppenheimer is already in Plex."
    assert seerr.requested == []


def test_the_new_season_requests_only_that_season(seerr) -> None:
    out = voice(requests_for(seerr), "download the new season of Severance")
    assert out["outcome"] == "requested"
    assert out["speech"] == "Requested season 3 of Severance."
    assert seerr.requested == [{"mediaType": "tv", "mediaId": 95396, "seasons": [3]}]


def test_a_season_in_plex_already_is_said(seerr) -> None:
    out = voice(requests_for(seerr), "Severance season 2")
    assert out["outcome"] == "in_plex"
    assert out["speech"] == "Season 2 of Severance is already in Plex."
    assert seerr.requested == []


def test_a_whole_show_asks_for_every_season(seerr) -> None:
    out = voice(requests_for(seerr), "add The Bear to the download queue")
    assert out["speech"] == "Requested The Bear (2022)."
    assert seerr.requested == [{"mediaType": "tv", "mediaId": 136315, "seasons": [1, 2, 3]}]
    # Asked again: Seerr says it exists already.
    again = voice(requests_for(seerr), "The Bear")
    assert again["outcome"] == "already_requested"


def test_a_kid_or_guest_speaker_is_never_requested_for(seerr) -> None:
    people = StubPeople(kid("sam", "Sam"))
    out = voice(requests_for(seerr, people=people), "Dune Part Two", person="Sam")
    assert out["outcome"] == "not_permitted"
    assert out["speech"].startswith("Requests need an adult")
    assert seerr.requested == [] and seerr.queries == []

    permissions = StubPermissions(people={"person_robin": Assignment("guest")})
    out = voice(requests_for(seerr, permissions=permissions), "Dune Part Two",
                person="person.robin")
    assert out["outcome"] == "not_permitted" and seerr.requested == []

    ended = StubPermissions(people={"person_robin": Assignment("guest", date(2020, 1, 1))})
    assert refusal_for_person(SimpleNamespace(permissions=ended, people=None),
                              "person.robin").reason == "ended"
    # An adult, or nobody known: requested.
    adult = voice(requests_for(seerr, permissions=permissions), "Dune Part Two",
                  person="person.alex")
    assert adult["outcome"] == "requested"


def house_with_satellites(screens: dict[str, str]) -> dict[str, Any]:
    """A playroom with a satellite (by entity) and a tablet, a den whose satellite
    is known by its device, and a kitchen satellite with no room."""
    entities = {
        "assist_satellite.playroom": SimpleNamespace(area_id="playroom", device_id="dev-p"),
        "assist_satellite.den": SimpleNamespace(area_id=None, device_id="dev-den"),
        "assist_satellite.kitchen": SimpleNamespace(area_id=None, device_id=None),
    }
    devices = {"dev-p": SimpleNamespace(area_id="playroom"),
               "dev-den": SimpleNamespace(area_id="den")}
    registry = SimpleNamespace(snapshot=SimpleNamespace(entities=entities, devices=devices))
    panels = SimpleNamespace(list=lambda: [SimpleNamespace(id="playroom_tab", room_id="playroom"),
                                           SimpleNamespace(id="hall", room_id=None)])
    watch = SimpleNamespace(tv_list=lambda: [{"id": "den_tv", "room": "den"}])
    return {"permissions": StubPermissions(screens=screens), "registry": registry,
            "panels": panels, "watch": watch}


def test_a_satellite_in_a_kid_room_is_never_requested_for(seerr) -> None:
    """#103: a satellite doesn't say who is speaking, but it says where."""
    house = house_with_satellites({"panel:playroom_tab": "kid", "tv:den_tv": "guest"})
    out = voice(requests_for(seerr, **house), "Dune Part Two",
                satellite="assist_satellite.playroom")
    assert out["outcome"] == "not_permitted" and out["why"] == "Ask an adult"
    assert out["speech"].startswith("Requests need an adult")
    assert seerr.requested == [] and seerr.queries == []
    # By its device id; and a Guest TV holds its room too.
    by_device = voice(requests_for(seerr, **house), "Dune Part Two", satellite="dev-p")
    assert by_device["outcome"] == "not_permitted"
    den = voice(requests_for(seerr, **house), "Dune Part Two", satellite="assist_satellite.den")
    assert den["outcome"] == "not_permitted"
    # Nothing changes for an unknown voice: no satellite, one Homeframe can't
    # place, or one in a room without a Kid or Guest screen.
    for satellite in (None, "assist_satellite.kitchen", "assist_satellite.nowhere"):
        out = voice(requests_for(seerr, **house), "Dune Part Two", satellite=satellite)
        assert out["outcome"] in ("requested", "already_requested"), satellite
    adult = house_with_satellites({"panel:playroom_tab": "adult"})
    out = voice(requests_for(seerr, **adult), "The Bear", satellite="assist_satellite.playroom")
    assert out["outcome"] == "requested"


def test_not_set_up_says_so(seerr) -> None:
    service = MediaRequests(SimpleNamespace(overseerr_config=StubConfig(False)),
                            client_for(seerr, StubConfig(False)))
    assert voice(service, "Dune")["outcome"] == "not_configured"
    assert service.for_tv("den") == {"search": False, "request": False, "why": ""}


def test_seasons_read_requests_as_well_as_availability() -> None:
    details = show_details(THE_BEAR, {1: 5, 2: None, 3: None})
    details["mediaInfo"]["requests"] = [{"status": 1, "seasons": [{"seasonNumber": 2}]}]
    assert [(s["number"], s["state"]) for s in season_states(details)] == [
        (1, "available"), (2, "requested"), (3, "requestable")]


# --- a TV's search -------------------------------------------------------------------


def test_a_tv_search_shows_status_and_only_shown_titles_can_be_requested(seerr) -> None:
    service = requests_for(seerr)
    with pytest.raises(OverseerrError) as refused:
        asyncio.run(service.tv_request("den", "movie", 693134, None))
    assert refused.value.code == "not_offered"

    tiles = asyncio.run(service.tv_search("oppenheimer"))
    assert tiles == [{"media_type": "movie", "type": "movie", "tmdb_id": 872585,
                      "title": "Oppenheimer", "year": 2023, "poster": "/seerr/poster/m872585.jpg",
                      "status": "available", "plex_key": "4242"}]
    asyncio.run(service.tv_search("dune part two"))
    out = asyncio.run(service.tv_request("den", "movie", 693134, None))
    assert out["ok"] is True and out["request"] == "requested"
    assert seerr.requested == [{"mediaType": "movie", "mediaId": 693134}]
    assert service._ctx.audit.entries[-1]["outcome"] == "requested"  # noqa: SLF001


def test_a_tv_picks_seasons(seerr) -> None:
    service = requests_for(seerr)
    asyncio.run(service.tv_search("the bear"))
    seasons = asyncio.run(service.tv_seasons(136315))
    assert [s["number"] for s in seasons] == [1, 2, 3]  # no specials
    asyncio.run(service.tv_request("den", "tv", 136315, [2]))
    assert seerr.requested == [{"mediaType": "tv", "mediaId": 136315, "seasons": [2]}]


def test_a_kid_or_guest_tv_sees_but_cannot_request(seerr) -> None:
    permissions = StubPermissions(screens={"tv:playroom": "kid", "tv:guest": "guest"})
    service = requests_for(seerr, permissions=permissions)
    assert service.for_tv("playroom") == {"search": True, "request": False,
                                          "why": "Ask an adult"}
    assert service.for_tv("guest")["why"] == "Not available on this screen"
    assert service.for_tv("den") == {"search": True, "request": True, "why": ""}
    asyncio.run(service.tv_search("dune part two"))
    out = asyncio.run(service.tv_request("playroom", "movie", 693134, None))
    assert out == {"ok": False, "refused": True, "why": "Ask an adult"}
    assert seerr.requested == []
    assert service._ctx.audit.entries[-1]["outcome"] == "refused"  # noqa: SLF001
