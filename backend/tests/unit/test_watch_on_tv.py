"""Watch on a Homeframe TV: the chain through the TV's own app (`play_plex`).

USER-REPORTED (2026-11-03): the bedroom panel's Watch offered only "Watch on
Living Room" — the only room with a Home Assistant Plex entity, and HA makes
those only for a client it has seen play. Every Homeframe TV can play a Plex
title itself, so every TV is a room to watch in.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from homeframe.ha.service import ServiceCallResult
from homeframe.media.watch import (
    WatchConfigError,
    WatchOrchestrator,
    WatchTarget,
    _validated,
    room_first,
    with_tvs,
)
from homeframe.seasons.plex import PlexLibrary

TVS = [
    {"id": "office", "name": "Office", "room": "office"},
    {"id": "living_room", "name": "Living Room", "room": "living_room"},
    {"id": "bedroom", "name": "Bedroom", "room": "bedroom"},
]
LIVING = WatchTarget(
    name="Living Room",
    power_remote="remote.shield",
    power_activity="com.plexapp.android",
    app_remote="remote.living_room_tv",
    app_activity="com.plexapp.android",
    plex_entity="media_player.plex_living_room",
)


class FakeTvs:
    def __init__(self, online=(), wakes_up=None, wake_error=None, takes=True) -> None:
        self.on = set(online)
        self.wakes_up = wakes_up or set()
        self.wake_error = wake_error
        self.takes = takes
        self.woken: list[str] = []
        self.played: list[tuple[str, dict]] = []

    def known(self):
        return TVS

    def online(self, tv_id):
        return tv_id in self.on

    async def wake(self, tv_id):
        self.woken.append(tv_id)
        if tv_id in self.wakes_up:
            self.on.add(tv_id)
        return self.wake_error

    async def play(self, tv_id, data):
        self.played.append((tv_id, data))
        return self.takes


class FakePlex:
    def __init__(self, item=None, error=None) -> None:
        self.item = item
        self.error = error
        self.asked: list[tuple] = []

    async def machine_id(self):
        return "machine-1"

    async def find_playable(self, media_type, title, year=None):
        self.asked.append((media_type, title, year))
        if self.error:
            raise self.error
        return self.item


class Services:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def call(self, domain, service, *, service_data=None, target=None, **_kwargs):
        self.calls.append((domain, service, service_data or {}, target or {}))
        return ServiceCallResult(ok=True)


class NoStates:
    async def acquire(self, *_a, **_k): ...
    async def release(self, *_a, **_k): ...
    def get(self, _entity_id):
        return None


def chain(tvs, plex, services=None):
    return WatchOrchestrator(NoStates(), services or Services(), tvs=tvs, plex=plex)


# --- the rooms ---------------------------------------------------------------


def test_every_tv_is_a_room_to_watch_in_and_the_admin_target_learns_its_tv() -> None:
    targets = with_tvs([LIVING], TVS)
    assert [t.name for t in targets] == ["Living Room", "Office", "Bedroom"]
    assert targets[0].tv_id == "living_room" and not targets[0].auto
    assert targets[0].plex_entity == "media_player.plex_living_room"
    assert [t.tv_id for t in targets[1:]] == ["office", "bedroom"]
    assert all(t.auto for t in targets[1:])


def test_a_panel_sees_its_own_room_first() -> None:
    targets = with_tvs([LIVING], TVS)
    assert [t.name for t in room_first(targets, TVS, "bedroom")][0] == "Bedroom"
    assert [t.name for t in room_first(targets, TVS, None)] == ["Living Room", "Office", "Bedroom"]
    assert [t.name for t in room_first(targets, TVS, "kitchen")] == [
        "Living Room",
        "Office",
        "Bedroom",
    ]


def test_a_tv_target_needs_no_plex_entity_but_power_comes_in_pairs() -> None:
    assert _validated({"name": "Bedroom", "tv_id": "bedroom"}).tv_id == "bedroom"
    harmony = _validated(
        {
            "name": "Bedroom",
            "tv_id": "bedroom",
            "power_remote": "remote.bedroom_harmony_hub",
            "power_activity": "Watch TV",
        }
    )
    assert harmony.power_activity == "Watch TV"
    with pytest.raises(WatchConfigError):
        _validated(
            {"name": "Bedroom", "tv_id": "bedroom", "power_remote": "remote.bedroom_harmony_hub"}
        )
    with pytest.raises(WatchConfigError):
        _validated(
            {
                "name": "Bedroom",
                "tv_id": "bedroom",
                "power_remote": "media_player.bedroom_tv",
                "power_activity": "On",
            }
        )
    with pytest.raises(WatchConfigError):
        _validated({"name": "Somewhere"})  # no TV and no HA chain


# --- the chain ---------------------------------------------------------------


def test_a_connected_tv_plays_the_found_title_through_its_app() -> None:
    tvs = FakeTvs(online={"bedroom"})
    plex = FakePlex(item={"rating_key": "42", "title": "Primetime"})
    target = WatchTarget(name="Bedroom", tv_id="bedroom")
    ok, steps = asyncio.run(
        chain(tvs, plex).watch(target, media_type="movie", title="Primetime", year=2026, caller="t")
    )
    assert ok, [s.to_public() for s in steps]
    assert [s.step for s in steps] == ["check", "find", "wake", "play"]
    assert plex.asked == [("movie", "Primetime", 2026)]
    assert tvs.played == [
        ("bedroom", {"rating_key": "42", "machine_id": "machine-1", "title": "Primetime"})
    ]


def test_a_title_plex_does_not_have_lights_nothing() -> None:
    tvs = FakeTvs()
    services = Services()
    target = WatchTarget(
        name="Bedroom",
        tv_id="bedroom",
        power_remote="remote.bedroom_harmony_hub",
        power_activity="Watch TV",
    )
    ok, steps = asyncio.run(
        chain(tvs, FakePlex(item=None), services).watch(
            target, media_type="movie", title="Nope", year=None, caller="t"
        )
    )
    assert not ok
    assert steps[-1].step == "find" and "isn't in the Plex library" in steps[-1].detail
    assert services.calls == [] and tvs.woken == [] and tvs.played == []


def test_harmony_powers_first_then_the_box_wakes_and_its_app_connects() -> None:
    tvs = FakeTvs(wakes_up={"bedroom"})
    services = Services()
    target = WatchTarget(
        name="Bedroom",
        tv_id="bedroom",
        wait_seconds=1,
        power_remote="remote.bedroom_harmony_hub",
        power_activity="Watch TV",
    )
    ok, steps = asyncio.run(
        chain(tvs, FakePlex(item={"rating_key": "7", "title": "Ep 3"}), services).watch(
            target, media_type="tv", title="The Show", year=None, caller="t"
        )
    )
    assert ok, [s.to_public() for s in steps]
    assert [s.step for s in steps] == ["check", "find", "power", "wake", "play"]
    # The only power service is the Harmony activity: never media_player.turn_on.
    assert services.calls == [
        ("remote", "turn_on", {"activity": "Watch TV"}, {"entity_id": "remote.bedroom_harmony_hub"})
    ]
    assert "next up" in steps[1].detail


def test_a_tv_whose_app_never_connects_says_so() -> None:
    tvs = FakeTvs(wake_error="Could not wake the TV: no route")
    target = WatchTarget(name="Office", tv_id="office", wait_seconds=1)
    ok, steps = asyncio.run(
        chain(tvs, FakePlex(item={"rating_key": "1"})).watch(
            target, media_type="movie", title="X", year=None, caller="t"
        )
    )
    assert not ok
    assert [(s.step, s.ok) for s in steps[-2:]] == [("wake", False), ("wait", False)]
    assert tvs.played == []


def test_an_admin_target_with_a_plex_entity_keeps_ha_while_the_tv_app_is_away() -> None:
    target = with_tvs([LIVING], TVS)[0]
    orchestrator = chain(FakeTvs(online=set()), FakePlex(item={"rating_key": "1"}))
    assert not orchestrator._through_tv(target)
    orchestrator = chain(FakeTvs(online={"living_room"}), FakePlex(item={"rating_key": "1"}))
    assert orchestrator._through_tv(target)


# --- finding the title in Plex -----------------------------------------------


def _plex(routes):
    def handler(request: httpx.Request) -> httpx.Response:
        body = routes.get(request.url.path)
        if body is None:
            return httpx.Response(404)
        return httpx.Response(200, json={"MediaContainer": body})

    return PlexLibrary(
        lambda: "http://plex.test:32400", lambda: "token", transport=httpx.MockTransport(handler)
    )


def test_plex_finds_a_movie_by_title_and_year() -> None:
    library = _plex(
        {
            "/search": {
                "Metadata": [
                    {"type": "movie", "title": "Halloween", "year": 1978, "ratingKey": "10"},
                    {"type": "movie", "title": "halloween ", "year": 2018, "ratingKey": "11"},
                    {"type": "show", "title": "Halloween", "ratingKey": "12"},
                ]
            },
            "/": {"machineIdentifier": "abc"},
        }
    )
    assert asyncio.run(library.find_playable("movie", "Halloween", 2018))["rating_key"] == "11"
    assert asyncio.run(library.find_playable("movie", "Halloween"))["rating_key"] == "10"
    assert asyncio.run(library.find_playable("movie", "Scream")) is None
    assert asyncio.run(library.machine_id()) == "abc"


def test_plex_plays_a_show_from_its_next_episode() -> None:
    show = {"type": "show", "title": "Youth", "ratingKey": "20"}
    on_deck = _plex(
        {
            "/search": {"Metadata": [show]},
            "/library/metadata/20": {
                "Metadata": [
                    {
                        "ratingKey": "20",
                        "OnDeck": {"Metadata": [{"ratingKey": "25", "title": "Ep 5"}]},
                    }
                ]
            },
        }
    )
    assert asyncio.run(on_deck.find_playable("tv", "Youth"))["rating_key"] == "25"
    fresh = _plex(
        {
            "/search": {"Metadata": [show]},
            "/library/metadata/20": {"Metadata": [{"ratingKey": "20"}]},
            "/library/metadata/20/allLeaves": {
                "Metadata": [{"ratingKey": "21", "viewCount": 1}, {"ratingKey": "22"}]
            },
        }
    )
    assert asyncio.run(fresh.find_playable("tv", "Youth"))["rating_key"] == "22"


# --- did it actually start ------------------------------------------------------


class AskingTvs(FakeTvs):
    """A TV that answers whether Plex is playing, in turn."""

    def __init__(self, answers, **kwargs) -> None:
        super().__init__(**kwargs)
        self.answers = list(answers)

    async def playback(self, tv_id):
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def _watch(tvs, monkeypatch):
    import homeframe.media.watch as watch

    monkeypatch.setattr(watch, "PLAY_CONFIRM_SECONDS", 0.05)

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(watch.asyncio, "sleep", no_wait)
    plex = FakePlex(item={"rating_key": "42", "title": "Primetime"})
    target = WatchTarget(name="Bedroom", tv_id="bedroom")
    return asyncio.run(
        chain(tvs, plex).watch(target, media_type="movie", title="Primetime", year=None, caller="t")
    )


def test_playing_is_confirmed_by_the_tv(monkeypatch) -> None:
    ok, steps = _watch(AskingTvs(["not_playing", "playing"], online={"bedroom"}), monkeypatch)
    assert ok and steps[-1].step == "started" and steps[-1].ok


def test_plex_stuck_on_who_is_watching_is_not_success(monkeypatch) -> None:
    """USER-REPORTED: the bedroom said it played while Plex sat on its PIN screen."""
    ok, steps = _watch(AskingTvs(["not_playing"], online={"bedroom"}), monkeypatch)
    assert not ok
    assert steps[-1].step == "started" and not steps[-1].ok
    assert "who's watching" in steps[-1].detail


def test_a_tv_that_cannot_be_asked_keeps_the_old_answer(monkeypatch) -> None:
    ok, steps = _watch(AskingTvs([None], online={"bedroom"}), monkeypatch)
    assert ok and steps[-1].step == "play"


def test_the_media_session_dump_is_read_for_plex_only() -> None:
    from homeframe.tv.watch_link import plex_playing

    plex = (
        "    package=com.plexapp.android\n"
        "      state=PlaybackState {state=PLAYING(3), position=3941}"
    )
    other = "    package=com.google.youtube\n      state=PlaybackState {state=PLAYING(3)}"
    stopped = "    package=com.plexapp.android\n      state=PlaybackState {state=STOPPED(1)}"
    assert plex_playing(plex) and not plex_playing(other) and not plex_playing(stopped)
