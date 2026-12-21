"""Official weather alerts from the National Weather Service (#62,
standalone/weather_alerts.py) and their place on weather.homeframe
(standalone/hub.py). No network.

The answers are written in the documented shape of `/alerts/active`
(api.weather.gov's OpenAPI description: a GeoJSON FeatureCollection of CAP
alerts). Every alert here is made up: the office, the ids and the storms.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from homeframe.alerts.house import HouseContracts
from homeframe.models.panel import ScreenPolicy
from homeframe.standalone import weather
from homeframe.standalone import weather_alerts as wa
from homeframe.standalone import weather_providers as wp
from homeframe.standalone.hub import LocalSources
from homeframe.standalone.model import WeatherSource
from homeframe.standalone.store import StandaloneStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.secrets import SecretStore
from tests.unit.test_standalone_weather_providers import (
    NWS_DAILY,
    NWS_HOURLY,
    NWS_POINTS,
    OPEN_METEO,
    Recorder,
)

NOW = datetime.now(UTC).replace(microsecond=0)
POINT = (38.8977, -77.0365)

WRAPPED = (
    "* WHAT...Heavy snow expected. Total snow accumulations of 6 to 10\n"
    "inches. Winds gusting as high as 35 mph.\n"
    "\n"
    "* WHERE...Example County.\n"
    "\n"
    "* WHEN...From 6 PM this evening to noon Friday."
)


def _iso(hours: float) -> str:
    return (NOW + timedelta(hours=hours)).astimezone(
        datetime.now().astimezone().tzinfo
    ).isoformat()


def alert(  # noqa: PLR0913 - one CAP alert, field by field
    number: int,
    *,
    event: str = "Winter Storm Warning",
    severity: str = "Severe",
    urgency: str = "Expected",
    sent: float = -1,
    ends: float | None = 6,
    expires: float = 3,
    status: str = "Actual",
    message_type: str = "Alert",
    references: tuple[int, ...] = (),
    description: str = WRAPPED,
    instruction: str | None = "Travel only in an emergency.",
) -> dict[str, Any]:
    """One alert as `/alerts/active` gives it (the Alert schema, as GeoJSON)."""
    alert_id = _id(number)
    return {
        "id": f"https://api.weather.gov/alerts/{alert_id}",
        "type": "Feature",
        "geometry": None,
        "properties": {
            "@id": f"https://api.weather.gov/alerts/{alert_id}",
            "@type": "wx:Alert",
            "id": alert_id,
            "areaDesc": "Example County",
            "geocode": {"SAME": ["000000"], "UGC": ["XXZ000"]},
            "affectedZones": ["https://api.weather.gov/zones/forecast/XXZ000"],
            "references": [
                {
                    "@id": f"https://api.weather.gov/alerts/{_id(old)}",
                    "identifier": _id(old),
                    "sender": "w-nws.webmaster@noaa.gov",
                    "sent": _iso(-5),
                }
                for old in references
            ],
            "sent": _iso(sent),
            "effective": _iso(sent),
            "onset": _iso(0.5),
            "expires": _iso(expires),
            "ends": None if ends is None else _iso(ends),
            "status": status,
            "messageType": message_type,
            "category": "Met",
            "severity": severity,
            "certainty": "Likely",
            "urgency": urgency,
            "event": event,
            "sender": "w-nws.webmaster@noaa.gov",
            "senderName": "NWS Example Office",
            "headline": f"{event} issued by NWS Example Office",
            "description": description,
            "instruction": instruction,
            "response": "Prepare",
            "parameters": {"NWSheadline": [f"{event.upper()} IN EFFECT"]},
            "scope": "Public",
            "code": "IPAWSv1.0",
            "language": "en-US",
            "web": "http://www.weather.gov",
            "eventCode": {"SAME": ["WSW"], "NationalWeatherService": ["WSW"]},
        },
    }


def _id(number: int) -> str:
    return f"urn:oid:2.49.0.1.840.0.example{number:04d}.001.1"


def collection(*features: dict[str, Any]) -> dict[str, Any]:
    return {
        "@context": {"@version": "1.1"},
        "type": "FeatureCollection",
        "features": list(features),
        "title": "Current watches, warnings, and advisories for 38.8977 N, 77.0365 W",
        "updated": _iso(0),
    }


def answer(*features: dict[str, Any], max_age: int = 5) -> httpx.Response:
    return httpx.Response(
        200, json=collection(*features),
        headers={"content-type": "application/geo+json",
                 "cache-control": f"public, max-age={max_age}, s-maxage={max_age}"},
    )


# --- reading an answer ----------------------------------------------------------------


def test_alerts_are_read_most_severe_first_with_their_words_and_until() -> None:
    alerts = wa.parse(collection(
        alert(1, event="Wind Advisory", severity="Minor"),
        alert(2, severity="Severe", urgency="Expected", sent=-2),
        alert(3, event="Tornado Warning", severity="Extreme", urgency="Immediate", ends=None,
              expires=1),
        alert(4, event="Flood Watch", severity="Severe", urgency="Future"),
        alert(5, event="Winter Storm Warning", severity="Severe", urgency="Expected", sent=-1),
        alert(6, event="Special Statement", severity="Unheard-of"),
    ), now=NOW)
    assert [a["id"] for a in alerts] == [_id(3), _id(5), _id(2), _id(4), _id(1), _id(6)]
    assert [a["severity"] for a in alerts] == ["extreme", "severe", "severe", "severe", "minor",
                                               "unknown"]
    first, storm = alerts[0], alerts[1]
    # Until: when the event ends, else when the message stops being valid.
    assert datetime.fromisoformat(first["until"]) == NOW + timedelta(hours=1)
    assert datetime.fromisoformat(storm["until"]) == NOW + timedelta(hours=6)
    assert (storm["event"], storm["headline"], storm["sender"], storm["area"]) == (
        "Winter Storm Warning", "Winter Storm Warning issued by NWS Example Office",
        "NWS Example Office", "Example County")
    assert storm["instruction"] == "Travel only in an emergency."
    # The service's words, with a wrapped paragraph's lines joined.
    assert storm["description"] == (
        "* WHAT...Heavy snow expected. Total snow accumulations of 6 to 10 inches. "
        "Winds gusting as high as 35 mph.\n\n* WHERE...Example County.\n\n"
        "* WHEN...From 6 PM this evening to noon Friday."
    )


def test_a_test_a_cancellation_an_ended_and_a_replaced_alert_are_left_out() -> None:
    alerts = wa.parse(collection(
        alert(1, status="Test"),
        alert(2, status="Exercise"),
        alert(3, message_type="Cancel"),
        alert(4, ends=-0.5),
        alert(5, sent=-4),
        alert(6, message_type="Update", references=(5,)),
        alert(6, message_type="Update", references=(5,)),  # the same one twice
        {"type": "Feature", "properties": None},
    ), now=NOW)
    assert [a["id"] for a in alerts] == [_id(6)]
    assert alerts[0]["references"] == [_id(5)]


def test_no_alerts_is_an_empty_list_and_an_odd_answer_is_an_error() -> None:
    assert wa.parse(collection(), now=NOW) == []
    for odd in ({"title": "Not Found"}, [], None, {"features": "none"}):
        with pytest.raises(weather.WeatherError):
            wa.parse(odd, now=NOW)


def test_short_lines_and_list_items_keep_their_line_breaks() -> None:
    text = "Stage readings:\nRiver A 12.1 ft\nRiver B 9.4 ft\n\n" + "x" * 60 + "\n* next item"
    assert wa.unwrap(text, 500) == text
    assert wa.unwrap("  one  ", 2) == "on"
    assert wa.unwrap(None, 10) == ""


def test_the_next_read_keeps_to_the_cache_headers_and_never_under_five_minutes() -> None:
    now = 1_000_000.0
    assert wa.next_read(answer(max_age=5), now) == now + wa.MIN_SECONDS
    assert wa.next_read(answer(max_age=900), now) == now + 900
    later = httpx.Response(200, headers={
        "expires": wp.http_date(now + 1200), "cache-control": "public, max-age=30"})
    assert wa.next_read(later, now) == now + 1200
    assert wa.next_read(httpx.Response(200), now) == now + wa.MIN_SECONDS


# --- the feed: caching and failures ------------------------------------------------------


async def test_the_feed_names_no_one_and_is_asked_no_more_than_every_five_minutes() -> None:
    answers = Recorder({"/alerts/active": lambda _request: answer(alert(1))})
    feed = wa.Feed()
    now = NOW.timestamp()  # the alerts' times count from NOW, not from when this test runs
    await feed.refresh(38.89771, -77.03651, now=now, transport=answers.transport)
    assert [a["id"] for a in feed.items] == [_id(1)]
    request = answers.seen[0]
    assert str(request.url).startswith("https://api.weather.gov/alerts/active?")
    assert request.url.params["point"] == "38.8977,-77.0365"
    agent = request.headers["user-agent"]
    assert agent == wp.USER_AGENT and wp.CONTACT in agent and "@" not in agent
    # Its cache headers allow five seconds; Homeframe waits five minutes.
    await feed.refresh(*POINT, now=now + 60, transport=answers.transport)
    await feed.refresh(*POINT, now=now + wa.MIN_SECONDS - 1, transport=answers.transport)
    assert len(answers.seen) == 1
    await feed.refresh(*POINT, now=now + wa.MIN_SECONDS, transport=answers.transport)
    assert len(answers.seen) == 2
    # The screens get the alert without the working fields.
    assert "references" not in feed.wire()[0] and feed.wire()[0]["event"] == "Winter Storm Warning"


async def test_a_failed_read_keeps_the_alerts_until_they_end_and_tries_again_soon() -> None:
    replies = [answer(alert(1, ends=1), alert(2, event="Flood Warning", ends=None, expires=0.2)),
               httpx.Response(503), httpx.Response(200, text="<html>"), httpx.Response(429),
               answer()]
    answers = Recorder({"/alerts/active": lambda _request: replies.pop(0)})
    feed = wa.Feed()
    now = NOW.timestamp()  # the alerts' times count from NOW, not from when this test runs
    await feed.refresh(*POINT, now=now, transport=answers.transport)
    assert len(feed.items) == 2 and feed.error == ""
    await feed.refresh(*POINT, now=now + 300, transport=answers.transport)
    assert "503" in feed.error and len(feed.items) == 2
    # Not asked again for two minutes; then an answer that cannot be read.
    await feed.refresh(*POINT, now=now + 360, transport=answers.transport)
    assert len(answers.seen) == 2
    await feed.refresh(*POINT, now=now + 420, transport=answers.transport)
    assert "could not be read" in feed.error
    # Still failing an hour on: each alert went when it ended, with no new answer.
    await feed.refresh(*POINT, now=now + 1800, transport=answers.transport)
    assert "slow down" in feed.error
    assert [a["id"] for a in feed.items] == [_id(1)]
    feed._next = now + 3700  # noqa: SLF001 - no read at this look
    await feed.refresh(*POINT, now=now + 3660, transport=answers.transport)
    assert feed.items == []
    await feed.refresh(*POINT, now=now + 3700, transport=answers.transport)
    assert feed.error == "" and feed.items == []


async def test_an_alert_with_no_end_goes_after_an_hour_without_an_answer() -> None:
    forever = alert(1, ends=None)
    forever["properties"]["expires"] = None
    replies = [answer(forever)]
    answers = Recorder({
        "/alerts/active": lambda _request: replies.pop(0) if replies else httpx.Response(500)})
    feed = wa.Feed()
    now = NOW.timestamp()  # the alerts' times count from NOW, not from when this test runs
    await feed.refresh(*POINT, now=now, transport=answers.transport)
    assert feed.items[0]["until"] is None
    await feed.refresh(*POINT, now=now + 3000, transport=answers.transport)
    assert len(feed.items) == 1
    await feed.refresh(*POINT, now=now + 3700, transport=answers.transport)
    assert feed.items == []


async def test_a_place_outside_the_service_is_asked_once_and_never_again() -> None:
    answers = Recorder({"/alerts/active": lambda _request: httpx.Response(400, json={
        "title": "Invalid Parameter", "status": 400,
        "detail": 'Parameter "point" is invalid: out of bounds'})})
    feed = wa.Feed()
    now = NOW.timestamp()  # the alerts' times count from NOW, not from when this test runs
    await feed.refresh(52.52, 13.405, now=now, transport=answers.transport)
    await feed.refresh(52.52, 13.405, now=now + 3600, transport=answers.transport)
    assert len(answers.seen) == 1 and feed.items == [] and feed.error == ""
    # Another place is another question.
    await feed.refresh(*POINT, now=now + 3601, transport=answers.transport)
    assert len(answers.seen) == 2


# --- on weather.homeframe ---------------------------------------------------------------


def _hub(tmp_path: Path, replies: list[httpx.Response], *, provider: str = "nws",
         alerts: bool = True) -> tuple[LocalSources, Recorder, list[float]]:
    answers = Recorder({
        "/points/38.8977,-77.0365": NWS_POINTS,
        "/forecast/hourly": NWS_HOURLY,
        "/forecast": NWS_DAILY,
        "/alerts/active": lambda _request: replies.pop(0) if len(replies) > 1 else replies[0],
    })
    tmp_path.mkdir(parents=True, exist_ok=True)
    store = StandaloneStore(
        JsonStore(tmp_path / "store").collection("config"),
        SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key"),
    )

    async def fetch_forecast(lat: float, lon: float, *, units: str = "metric") -> dict:
        return OPEN_METEO

    local = LocalSources(store, fetch_forecast=fetch_forecast, transport=answers.transport)
    clock = [NOW.timestamp()]
    local._now = lambda: clock[0]  # noqa: SLF001

    def place(config) -> None:  # noqa: ANN001
        config.weather = WeatherSource(name="Washington", latitude=POINT[0], longitude=POINT[1],
                                       timezone="America/New_York", provider=provider,
                                       alerts=alerts)

    store.update(place)
    return local, answers, clock


async def _look(local: LocalSources) -> None:
    """What the refresh loop does for the weather at each look (hub.py `tick`)."""
    await local.refresh_weather()
    await local.refresh_alerts()


def _asked(answers: Recorder) -> int:
    return sum(r.url.path.endswith("/alerts/active") for r in answers.seen)


async def test_with_nws_chosen_the_alerts_ride_the_weather_and_go_when_they_end(
    tmp_path: Path,
) -> None:
    local, answers, clock = _hub(tmp_path, [
        answer(alert(1, event="Wind Advisory", severity="Minor"), alert(2)), answer()])
    await _look(local)
    attributes = local.get("weather.homeframe")["attributes"]
    assert attributes["source"] == "nws"
    assert [a["event"] for a in attributes["alerts"]] == ["Winter Storm Warning", "Wind Advisory"]
    assert set(attributes["alerts"][0]) == {
        "id", "event", "headline", "severity", "urgency", "certainty", "onset", "until", "sent",
        "area", "sender", "description", "instruction"}
    assert _asked(answers) == 1
    # A minute later: the forecast and the alerts are both still fresh.
    clock[0] += 60
    await _look(local)
    assert _asked(answers) == 1
    # Five minutes on, between two forecasts, the alerts were lifted.
    clock[0] += 300
    await _look(local)
    assert _asked(answers) == 2
    assert "alerts" not in local.get("weather.homeframe")["attributes"]
    assert sum("/forecast" in r.url.path for r in answers.seen) == 2  # one read: hourly, daily


async def test_another_service_or_alerts_turned_off_asks_and_shows_nothing(
    tmp_path: Path,
) -> None:
    local, answers, _ = _hub(tmp_path, [answer(alert(1))], provider="open_meteo")
    await _look(local)
    assert answers.seen == []
    assert "alerts" not in local.get("weather.homeframe")["attributes"]

    off, off_answers, clock = _hub(tmp_path / "off", [answer(alert(1))], alerts=False)
    await _look(off)
    assert _asked(off_answers) == 0
    assert "alerts" not in off.get("weather.homeframe")["attributes"]
    # Turned on: read at the next look. Turned off again: gone at once.
    off.store.update(lambda c: setattr(c.weather, "alerts", True))
    await _look(off)
    assert len(off.get("weather.homeframe")["attributes"]["alerts"]) == 1
    off.store.update(lambda c: setattr(c.weather, "alerts", False))
    clock[0] += 1
    await off.refresh_alerts()
    assert "alerts" not in off.get("weather.homeframe")["attributes"]
    assert _asked(off_answers) == 1


async def test_a_place_nws_has_no_forecast_for_is_never_asked_for_alerts(tmp_path: Path) -> None:
    local, answers, _ = _hub(tmp_path, [answer(alert(1))])
    answers.answers["/points/38.8977,-77.0365"] = httpx.Response(404, json={"title": "Not Found"})
    await _look(local)
    # Open-Meteo stands in for the forecast; no alerts are asked for.
    assert local.weather_from == "open_meteo" and _asked(answers) == 0
    assert "alerts" not in local.get("weather.homeframe")["attributes"]


# --- the attention card --------------------------------------------------------------------


class World:
    """A house: its screens, its house alerts, and what the feed holds."""

    def __init__(self, *, announce: bool = True, alerts: bool = True,
                 store: Any = None, wake: dict[str, tuple[bool, bool]] | None = None) -> None:
        self.night: set[str] = set()
        self.woke: list[tuple[str, str]] = []
        self.pushes: list[int] = []
        self.tv: list[tuple[str, str, list[str] | None]] = []
        self.feed = wa.Feed()
        place = WeatherSource(name="Washington", latitude=POINT[0], longitude=POINT[1],
                              provider="nws", alerts=alerts, alerts_announce=announce)
        self.place = place
        panels = [
            SimpleNamespace(id=name, room_id=name, screen=ScreenPolicy(
                wake_for_weather=(wake or {}).get(name, (False, False))[0],
                wake_for_weather_at_night=(wake or {}).get(name, (False, False))[1]))
            for name in ("kitchen", "bedroom")
        ]
        self.ctx = SimpleNamespace(
            panels=SimpleNamespace(list=lambda: panels),
            screens=SimpleNamespace(
                is_night=lambda panel: panel.id in self.night,
                force=lambda panel_id, target, source: self.woke.append((panel_id, source)),
            ),
            alert_watcher=SimpleNamespace(push=lambda: self.pushes.append(1)),
            local=SimpleNamespace(alerts=self.feed,
                                  config=lambda: SimpleNamespace(weather=place)),
        )
        self.house = HouseContracts(self.ctx)

        async def tv_send(message: dict[str, Any], rooms: list[str] | None) -> None:
            self.tv.append((message["action"], message["data"]["key"], rooms))

        self.house.tv_send = tv_send
        self.ctx.house = self.house
        if store is not None:
            self.ctx.store = store
        self.announcer = wa.Announcer(self.ctx)

    async def look(self, *features: dict[str, Any]) -> list[dict[str, Any]]:
        self.feed.items = wa.parse(collection(*features), now=NOW)
        await self.announcer.tick()
        return self.house.wire()


async def test_the_attention_card_is_off_until_the_household_turns_it_on() -> None:
    world = World(announce=False)
    assert await world.look(alert(1, severity="Extreme")) == []
    world.place.alerts_announce = True
    assert len(await world.look(alert(1, severity="Extreme"))) == 1
    # Turned off again (or alerts as a whole): the card goes.
    world.place.alerts = False
    assert await world.look(alert(1, severity="Extreme")) == []


async def test_a_severe_alert_is_told_once_and_an_update_does_not_tell_it_again() -> None:
    world = World()
    quiet = alert(9, event="Wind Advisory", severity="Moderate")
    cards = await world.look(alert(1), quiet)
    assert len(cards) == 1
    card = cards[0]
    assert (card["name"], card["severity"], card["kind"], card["rooms"]) == (
        "Winter Storm Warning", "warning", "weather", [])
    assert "issued by NWS Example Office" in card["text"]
    held = world.house.alerts[card["key"]]
    assert held.local and held.expires is not None
    pushes = len(world.pushes)
    # The same alert again, then an update that replaces it (a new id), then
    # the same kind of event under an unrelated id: one card, never raised again.
    await world.look(alert(1), quiet)
    await world.look(alert(2, message_type="Update", references=(1,)), quiet)
    cards = await world.look(alert(3), quiet)
    assert [c["key"] for c in cards] == [card["key"]] and len(world.pushes) == pushes
    # Dismissed on a screen: it stays away while the alert stands.
    assert await world.house.dismiss(card["key"], caller="kitchen")
    assert await world.look(alert(3), quiet) == []
    assert await world.look(alert(4, message_type="Update", references=(3,)), quiet) == []


async def test_a_rise_to_extreme_is_told_again_and_the_end_clears_the_card() -> None:
    world = World()
    first = (await world.look(alert(1)))[0]
    cards = await world.look(alert(2, message_type="Update", references=(1,), severity="Extreme"))
    assert len(cards) == 1 and cards[0]["key"] != first["key"]
    assert cards[0]["severity"] == "critical"
    # Easing back to Severe is not news; ending, or easing below Severe, clears it.
    again = await world.look(alert(3, message_type="Update", references=(2,)))
    assert [c["key"] for c in again] == [cards[0]["key"]]
    assert await world.look(alert(4, references=(3,), severity="Moderate")) == []
    # A new storm later is a new event.
    assert len(await world.look(alert(5))) == 1
    assert await world.look() == []


async def test_quiet_hours_hold_a_severe_alert_back_but_never_an_extreme_one() -> None:
    world = World()
    world.night = {"kitchen", "bedroom"}
    assert await world.look(alert(1)) == []
    # The kitchen wakes: told there only. Then the bedroom: there too, once.
    world.night = {"bedroom"}
    cards = await world.look(alert(1))
    assert [c["rooms"] for c in cards] == [["kitchen"]]
    world.night = set()
    cards = await world.look(alert(1))
    assert len(cards) == 1 and cards[0]["rooms"] == []
    pushes = len(world.pushes)
    await world.look(alert(1))
    assert len(world.pushes) == pushes
    # An Extreme alert does not wait for the morning.
    world.night = {"kitchen", "bedroom"}
    cards = await world.look(alert(7, event="Tornado Warning", severity="Extreme",
                                   urgency="Immediate"), alert(1))
    assert [(c["name"], c["severity"], c["rooms"]) for c in cards if c["severity"] == "critical"
            ] == [("Tornado Warning", "critical", [])]


async def test_a_card_dismissed_in_the_kitchen_is_not_raised_when_the_bedroom_wakes() -> None:
    world = World()
    world.night = {"bedroom"}
    card = (await world.look(alert(1)))[0]
    await world.house.dismiss(card["key"], caller="kitchen")
    world.night = set()
    assert await world.look(alert(1)) == []


# --- told once, across a restart ------------------------------------------------------------


async def _settle() -> None:
    """Let the TV chips' tasks run."""
    import asyncio

    for _ in range(3):
        await asyncio.sleep(0)


async def test_after_a_restart_a_standing_alert_is_not_told_again(tmp_path: Path) -> None:
    store = JsonStore(tmp_path / "store")
    first = World(store=store, wake={"kitchen": (True, False)})
    card = (await first.look(alert(1)))[0]
    await _settle()
    assert [t[0] for t in first.tv] == ["show_alert"] and first.woke == [("kitchen", "weather")]

    # The server restarts: a new house, a new announcer, the same store.
    again = World(store=JsonStore(tmp_path / "store"), wake={"kitchen": (True, False)})
    # Before the service has answered, nothing is told and nothing forgotten.
    await again.announcer.tick()
    assert again.house.wire() == []
    again.feed._read_at = time.time()  # noqa: SLF001 - the service answered
    # The alert still stands (here as an update): its card is back on the
    # walls, with no TV chip and no screen woken.
    cards = await again.look(alert(2, message_type="Update", references=(1,)))
    await _settle()
    assert [c["key"] for c in cards] == [card["key"]]
    assert again.tv == [] and again.woke == []
    # It ends: the card goes, and the store forgets it.
    assert await again.look() == []
    assert JsonStore(tmp_path / "store").collection(
        wa.TOLD_COLLECTION, revisions=False).get(wa.TOLD_ID)["told"] == []
    # The same kind of alert another day is news again.
    assert len(await again.look(alert(5))) == 1


async def test_a_card_dismissed_before_a_restart_stays_away_after_it(tmp_path: Path) -> None:
    first = World(store=JsonStore(tmp_path / "store"))
    card = (await first.look(alert(1)))[0]
    await first.house.dismiss(card["key"], caller="kitchen")
    await first.look(alert(1))

    again = World(store=JsonStore(tmp_path / "store"))
    again.feed._read_at = time.time()  # noqa: SLF001
    assert await again.look(alert(1)) == []
    await _settle()
    assert again.tv == []
    # Risen to Extreme: that is news, restart or not.
    cards = await again.look(alert(2, message_type="Update", references=(1,), severity="Extreme"))
    assert [c["severity"] for c in cards] == ["critical"]


async def test_what_was_told_is_forgotten_once_the_alert_has_ended(tmp_path: Path) -> None:
    first = World(store=JsonStore(tmp_path / "store"))
    await first.look(alert(1))
    record = JsonStore(tmp_path / "store").collection(
        wa.TOLD_COLLECTION, revisions=False).get(wa.TOLD_ID)
    (told,) = record["told"]
    assert told["until"] > time.time() and told["event"] == "winter storm warning"
    # Read back long after the alert's end: nothing is remembered.
    ctx = SimpleNamespace(store=JsonStore(tmp_path / "store"))
    later = wa.Announcer(ctx, clock=lambda: told["until"] + 1)
    assert later._told == []  # noqa: SLF001


# --- waking a screen --------------------------------------------------------------------------


async def test_no_screen_is_woken_unless_it_asked() -> None:
    world = World()
    await world.look(alert(1), alert(7, event="Tornado Warning", severity="Extreme"))
    assert world.woke == []


async def test_a_screen_that_asked_is_woken_once_per_alert_and_not_for_a_lesser_one() -> None:
    world = World(wake={"kitchen": (True, False)})
    await world.look(alert(9, event="Wind Advisory", severity="Moderate"))
    assert world.woke == []
    await world.look(alert(1))
    assert world.woke == [("kitchen", "weather")]
    # The same alert, and an update to it: not again. Its rise to Extreme: once more.
    await world.look(alert(1))
    await world.look(alert(2, message_type="Update", references=(1,)))
    assert len(world.woke) == 1
    await world.look(alert(3, message_type="Update", references=(2,), severity="Extreme"))
    assert world.woke == [("kitchen", "weather")] * 2


async def test_the_tvs_are_asked_to_wake_once_per_alert_when_its_card_is_raised() -> None:
    """#240: the TVs that asked are woken by the same rule (tv/weather_alerts.py
    decides which, and their quiet hours)."""
    world = World()
    calls: list[tuple[str, set[str]]] = []

    class Tvs:
        async def wake(self, told: dict[str, Any], rooms: set[str]) -> list[str]:
            calls.append((told["severity"], set(rooms)))
            return []

    world.ctx.tv_weather = Tvs()
    await world.look(alert(9, event="Wind Advisory", severity="Moderate"))
    await asyncio.sleep(0)
    assert calls == []
    await world.look(alert(1))
    await world.look(alert(1))
    await asyncio.sleep(0)
    assert calls == [("severe", {"all"})]


async def test_at_night_a_screen_stays_dark_unless_it_asked_for_extreme_alerts() -> None:
    world = World(wake={"kitchen": (True, False), "bedroom": (True, True)})
    world.night = {"kitchen", "bedroom"}
    # Severe at night: nobody is told, nobody is woken, whatever they chose.
    await world.look(alert(1))
    assert world.woke == []
    # Extreme at night: only the screen that asked for that.
    await world.look(alert(7, event="Tornado Warning", severity="Extreme"), alert(1))
    assert world.woke == [("bedroom", "weather")]
    # Morning: the Severe alert that waited is told now, by day, to both.
    world.night = set()
    await world.look(alert(7, event="Tornado Warning", severity="Extreme"), alert(1))
    assert world.woke[1:] == [("kitchen", "weather"), ("bedroom", "weather")]
