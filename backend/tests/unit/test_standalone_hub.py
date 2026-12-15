"""The local sources answering as Home Assistant entities (standalone/hub.py)."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from homeframe.ha.errors import HACommandError, HANotConnected
from homeframe.ha.local import NOT_LOCAL, is_local
from homeframe.models.appearance import Appearance
from homeframe.standalone import countdowns
from homeframe.standalone.hub import LocalSources
from homeframe.standalone.model import CalendarSource, Countdown, WeatherSource
from homeframe.standalone.store import StandaloneStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.secrets import SecretStore

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "standalone"
FEED = (FIXTURES / "family.ics").read_bytes()
FORECAST = json.loads((FIXTURES / "open_meteo_forecast_berlin.json").read_text())
NY = ZoneInfo("America/New_York")


class FakeClient:
    """Stands in for HAClient: configured or not, and what HA would answer."""

    def __init__(self, configured: bool, answers: dict[str, Any] | None = None) -> None:
        self.is_configured = configured
        self.answers = answers or {}
        self.sent: list[tuple[str, dict]] = []

    async def _send_remote(self, command_type: str, **payload: Any) -> Any:
        self.sent.append((command_type, payload))
        if not self.is_configured:
            raise HANotConnected("no HA")
        return self.answers.get(command_type)


@pytest.fixture
def sources(tmp_path: Path) -> LocalSources:
    store = StandaloneStore(
        JsonStore(tmp_path / "store").collection("config"),
        SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key"),
    )
    fetched: list[str] = []

    async def fetch_ics(url: str) -> bytes:
        fetched.append(url)
        return FEED

    async def fetch_forecast(lat: float, lon: float, *, units: str = "metric") -> dict:
        return FORECAST

    local = LocalSources(store, fetch_ics=fetch_ics, fetch_forecast=fetch_forecast)
    local.fetched = fetched  # type: ignore[attr-defined]
    store.set_calendar_url("family", "https://cal.example.test/family.ics")
    store.update(lambda c: c.calendars.append(CalendarSource(id="family", name="Family")))
    store.update(
        lambda c: setattr(
            c,
            "weather",
            WeatherSource(name="Berlin", latitude=52.5, longitude=13.4, timezone="Europe/Berlin"),
        )
    )
    local.rebuild_states()
    return local


def _get_events(targets: list[str]) -> dict[str, Any]:
    return {
        "domain": "calendar",
        "service": "get_events",
        "target": {"entity_id": targets},
        "service_data": {
            "start_date_time": datetime(2026, 12, 1, tzinfo=NY).isoformat(),
            "end_date_time": datetime(2026, 12, 8, tzinfo=NY).isoformat(),
        },
        "return_response": True,
    }


def test_local_ids_are_recognised() -> None:
    assert is_local("calendar.homeframe_family")
    assert is_local("todo.homeframe_shopping")
    assert is_local("weather.homeframe")
    assert not is_local("weather.home")
    assert not is_local("calendar.family")
    assert not is_local("sensor.homeframe_kitchen_room")


async def test_a_local_calendar_answers_without_home_assistant(sources: LocalSources) -> None:
    client = FakeClient(configured=False)
    answer = await sources.handle(
        client, "call_service", _get_events(["calendar.homeframe_family"])
    )
    events = answer["response"]["calendar.homeframe_family"]["events"]
    assert "Swim lessons" in [e["summary"] for e in events]
    assert client.sent == []
    # Cached: a second read inside the refresh interval does not fetch again.
    await sources.handle(client, "call_service", _get_events(["calendar.homeframe_family"]))
    assert len(sources.fetched) == 1  # type: ignore[attr-defined]


async def test_a_mixed_read_is_split_and_merged(sources: LocalSources) -> None:
    theirs = {
        "response": {
            "calendar.school": {"events": [{"summary": "Assembly", "start": "2026-12-02"}]}
        }
    }
    client = FakeClient(configured=True, answers={"call_service": theirs})
    answer = await sources.handle(
        client, "call_service", _get_events(["calendar.school", "calendar.homeframe_family"])
    )
    assert set(answer["response"]) == {"calendar.school", "calendar.homeframe_family"}
    assert client.sent[0][1]["target"]["entity_id"] == ["calendar.school"]


async def test_home_assistants_look_alike_is_still_home_assistants(
    sources: LocalSources,
) -> None:
    """Only ids Homeframe holds now are answered here: an HA entity that merely
    looks like ours (`todo.homeframe_garage`) goes to Home Assistant, and a
    mixed call sends it only Home Assistant's ids, in the target and the data."""
    client = FakeClient(configured=True, answers={"call_service": {"response": {}}})
    payload = {"domain": "todo", "service": "get_items",
               "target": {"entity_id": "todo.homeframe_garage"}, "return_response": True}
    assert await sources.handle(client, "call_service", payload) is NOT_LOCAL
    mixed = {"domain": "calendar", "service": "get_events", "return_response": True,
             "service_data": {**_get_events([])["service_data"],
                              "entity_id": ["calendar.school", "calendar.homeframe_family"]}}
    await sources.handle(client, "call_service", mixed)
    sent = client.sent[-1][1]
    assert sent["target"]["entity_id"] == ["calendar.school"]
    assert "entity_id" not in sent["service_data"]


async def test_home_assistants_own_calls_are_not_ours(sources: LocalSources) -> None:
    client = FakeClient(configured=True)
    payload = {"domain": "light", "service": "turn_on", "target": {"entity_id": "light.kitchen"}}
    assert await sources.handle(client, "call_service", payload) is NOT_LOCAL
    assert await sources.handle(client, "subscribe_events", {}) is NOT_LOCAL


async def test_states_and_registry_standalone_or_beside_home_assistant(
    sources: LocalSources,
) -> None:
    alone = FakeClient(configured=False)
    ids = {s["entity_id"] for s in await sources.handle(alone, "get_states", {})}
    assert ids == {
        "calendar.homeframe_family",
        "todo.homeframe_shopping",
        "todo.homeframe_todo",
        "weather.homeframe",
    }
    # The registry is Home Assistant's alone: ours reach the pickers through
    # Registry.set_local, so "synced" keeps meaning Home Assistant is known.
    assert await sources.handle(alone, "config/entity_registry/list", {}) is NOT_LOCAL
    assert await sources.handle(alone, "get_services", {}) is NOT_LOCAL
    assert {r["platform"] for r in sources.registry_entries()} == {"homeframe"}
    assert (await sources.handle(alone, "get_config", {}))["time_zone"] == "Europe/Berlin"

    beside = FakeClient(
        configured=True, answers={"get_states": [{"entity_id": "light.kitchen", "state": "on"}]}
    )
    merged = {s["entity_id"] for s in await sources.handle(beside, "get_states", {})}
    assert "light.kitchen" in merged and "weather.homeframe" in merged
    # Home Assistant's registry and config stay Home Assistant's.
    assert await sources.handle(beside, "config/entity_registry/list", {}) is NOT_LOCAL
    assert await sources.handle(beside, "get_config", {}) is NOT_LOCAL


async def test_weather_forecasts_and_state(sources: LocalSources) -> None:
    client = FakeClient(configured=False)
    seen: list[dict] = []
    sources.listen(seen.append)
    answer = await sources.handle(
        client,
        "call_service",
        {
            "domain": "weather",
            "service": "get_forecasts",
            "target": {"entity_id": "weather.homeframe"},
            "service_data": {"type": "daily"},
            "return_response": True,
        },
    )
    daily = answer["response"]["weather.homeframe"]["forecast"]
    assert len(daily) == 7 and "templow" in daily[0]
    state = sources.get("weather.homeframe")
    assert state["state"] == "cloudy"
    assert state["attributes"]["temperature"] == FORECAST["current"]["temperature_2m"]
    assert any("weather.homeframe" in change for change in seen)
    # Only the hours from now on (the recorded answer is from 2026-12-01 05:00 Berlin).
    hourly = await sources.forecast("hourly")
    now = datetime.now().astimezone()
    assert len(hourly) <= 48
    assert all(datetime.fromisoformat(h["datetime"]) > now - timedelta(hours=1) for h in hourly)


async def test_lists_add_tick_rename_and_remove(sources: LocalSources) -> None:
    client = FakeClient(configured=False)

    async def call(service: str, **data: Any) -> Any:
        return await sources.handle(
            client,
            "call_service",
            {
                "domain": "todo",
                "service": service,
                "target": {"entity_id": "todo.homeframe_shopping"},
                "service_data": data,
            },
        )

    await call("add_item", item="Milk")
    await call("add_item", item="Eggs")
    assert sources.get("todo.homeframe_shopping")["state"] == "2"
    await call("update_item", item="milk", status="completed")
    await call("update_item", item="Eggs", rename="Free-range eggs")
    items = (await call("get_items"))["response"]["todo.homeframe_shopping"]["items"]
    assert [(i["summary"], i["status"]) for i in items] == [
        ("Milk", "completed"),
        ("Free-range eggs", "needs_action"),
    ]
    assert sources.get("todo.homeframe_shopping")["state"] == "1"
    await call("remove_completed_items")
    await call("remove_item", item=items[1]["uid"])
    assert (await call("get_items"))["response"]["todo.homeframe_shopping"]["items"] == []
    with pytest.raises(HACommandError):
        await call("add_item", item="   ")
    with pytest.raises(HACommandError):
        await call("update_item", item="nothing like this", status="completed")


async def test_an_item_moves_as_home_assistants_move_command_does(sources: LocalSources) -> None:
    """Sort by aisle (api/groceries.py, #136) moves Homeframe's own list items
    with Home Assistant's `todo/item/move`: after `previous_uid`, or to the top."""
    client = FakeClient(configured=False)
    for name in ("Milk", "Eggs", "Bread"):
        await sources.handle(client, "call_service", {
            "domain": "todo", "service": "add_item",
            "target": {"entity_id": "todo.homeframe_shopping"}, "service_data": {"item": name}})

    def order() -> list[str]:
        found = sources.config().list_("shopping")
        assert found is not None
        return [item.summary for item in found.items]

    uids = {item.summary: item.uid for item in sources.config().list_("shopping").items}
    move = {"entity_id": "todo.homeframe_shopping"}
    await sources.handle(client, "todo/item/move", {**move, "uid": uids["Bread"]})
    assert order() == ["Bread", "Milk", "Eggs"]
    await sources.handle(client, "todo/item/move",
                         {**move, "uid": uids["Milk"], "previous_uid": uids["Eggs"]})
    assert order() == ["Bread", "Eggs", "Milk"]
    with pytest.raises(HACommandError):
        await sources.handle(client, "todo/item/move", {**move, "uid": "nothing"})
    # Home Assistant's own lists are not ours.
    assert await sources.handle(client, "todo/item/move",
                                {"entity_id": "todo.shopping_list", "uid": "x"}) is NOT_LOCAL


async def test_a_failing_feed_keeps_the_last_good_copy(sources: LocalSources) -> None:
    from homeframe.standalone import ics

    client = FakeClient(configured=False)
    await sources.handle(client, "call_service", _get_events(["calendar.homeframe_family"]))

    async def broken(url: str) -> bytes:
        raise ics.FeedError("down", code="unreachable")

    sources._fetch_ics = broken
    sources._feeds["family"].fetched_at = 0  # stale
    answer = await sources.handle(
        client, "call_service", _get_events(["calendar.homeframe_family"])
    )
    assert answer["response"]["calendar.homeframe_family"]["events"]
    assert sources.feed_status("family")["state"] == "stale"


async def test_the_calendar_state_is_its_next_event(sources: LocalSources) -> None:
    await sources.refresh_calendar(sources.config().calendar("family"))
    state = sources.get("calendar.homeframe_family")
    assert state["attributes"]["friendly_name"] == "Family"
    assert state["attributes"]["colour"].startswith("#")


def test_countdowns_show_inside_their_window() -> None:
    today = date(2026, 12, 1)
    items = [
        Countdown(id="a", title="Mia's birthday", date="2018-12-05", yearly=True, show_days=30),
        Countdown(id="b", title="Trip to Lisbon", date="2027-03-01", show_days=30),
        Countdown(id="c", title="Leap day", date="2024-02-29", yearly=True, show_days=366),
        Countdown(id="d", title="Over", date="2026-11-01"),
    ]
    shown = countdowns.showing(items, today)
    assert [(c["title"], c["days"]) for c in shown] == [("Mia's birthday", 4), ("Leap day", 89)]
    assert shown[0]["years"] == 8
    assert countdowns.next_day(items[2], today) == date(2027, 2, 28)
    assert countdowns.showing(items, today + timedelta(days=4))[0]["days"] == 0


def test_the_registry_finds_ours_for_pickers_without_being_synced() -> None:
    from homeframe.ha.registry import Registry

    registry = Registry(client=None)  # type: ignore[arg-type]
    registry.set_local(
        [{"entity_id": "calendar.homeframe_family", "name": "Family", "platform": "homeframe"}],
        [{"entity_id": "calendar.homeframe_family", "state": "off", "attributes": {}}],
    )
    assert not registry.is_synced
    assert registry.get_entity("calendar.homeframe_family").name == "Family"
    assert registry.search(domains=["calendar"]) == []
    assert [e.entity_id for e in registry.search(domains=["calendar"], include_local=True)] == [
        "calendar.homeframe_family"]


async def test_a_removed_calendar_reads_as_empty_not_as_an_error(sources: LocalSources) -> None:
    client = FakeClient(configured=False)
    answer = await sources.handle(client, "call_service", _get_events(["calendar.homeframe_gone"]))
    assert answer["response"]["calendar.homeframe_gone"]["events"] == []


async def test_a_link_that_never_worked_is_not_asked_again_at_once(sources: LocalSources) -> None:
    from homeframe.standalone import ics

    asked: list[str] = []

    async def broken(url: str) -> bytes:
        asked.append(url)
        raise ics.FeedError("down", code="unreachable")

    sources._fetch_ics = broken
    sources._feeds.clear()
    client = FakeClient(configured=False)
    for _ in range(3):
        await sources.handle(client, "call_service", _get_events(["calendar.homeframe_family"]))
    assert len(asked) == 1
    assert sources.feed_status("family")["state"] == "failed"


async def test_the_next_event_clears_when_nothing_is_coming(sources: LocalSources) -> None:
    source = sources.config().calendar("family")
    sources._put_calendar_state(source, {"summary": "Swim", "start": "2020-01-01T10:00:00+00:00",
                                         "end": "2099-01-01T10:00:00+00:00"})
    assert sources.get("calendar.homeframe_family")["state"] == "on"
    sources._put_calendar_state(source, None)
    state = sources.get("calendar.homeframe_family")
    assert state["state"] == "off" and "message" not in state["attributes"]


async def test_the_weather_units_follow_the_house_unless_chosen(tmp_path: Path) -> None:
    store = StandaloneStore(
        JsonStore(tmp_path / "store").collection("config"),
        SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key"),
    )
    asked: list[str] = []

    async def fetch_forecast(lat: float, lon: float, *, units: str) -> dict:
        asked.append(units)
        return FORECAST

    house = Appearance(locale="en-GB")
    local = LocalSources(store, fetch_forecast=fetch_forecast, house_appearance=lambda: house)
    place = WeatherSource(name="Leeds", latitude=53.8, longitude=-1.5, timezone="Europe/London")
    store.update(lambda c: setattr(c, "weather", place))
    assert store.get().weather.units is None
    await local.refresh_weather(force=True)
    assert asked == ["metric"]
    assert local.get("weather.homeframe")["attributes"]["temperature_unit"] == "°C"
    # Left to the language, so a screen in another language converts (#95).
    assert local.get("weather.homeframe")["attributes"]["units_follow_language"] is True

    # The house changes its language: the next fetch follows it.
    house = Appearance(locale="en-US")
    await local.refresh_weather(force=True)
    assert asked[-1] == "imperial"

    # A unit chosen for the place wins over the house's.
    store.update(lambda c: setattr(c.weather, "units", "metric"))
    await local.refresh_weather(force=True)
    assert asked[-1] == "metric"
    assert local.get("weather.homeframe")["attributes"]["units_follow_language"] is False


def test_with_nothing_wired_the_weather_is_a_new_houses_us_units(sources: LocalSources) -> None:
    assert sources.config().weather.units is None
    assert sources.weather_units(sources.config().weather) == "imperial"


async def test_a_school_feed_says_it_is_its_own_and_when_it_was_read(
    sources: LocalSources,
) -> None:
    """#129: the screens draw a feed nobody owns in its own name and color,
    and say how old its events are when it then stops answering."""
    from homeframe.standalone import ics

    sources.store.update(lambda c: setattr(c.calendars[0], "own_lane", True))
    await sources.refresh_calendar(sources.config().calendar("family"))
    attributes = sources.get("calendar.homeframe_family")["attributes"]
    assert attributes["own_lane"] is True
    read_at = attributes["read_at"]
    assert datetime.fromisoformat(read_at).tzinfo is not None

    async def broken(url: str) -> bytes:
        raise ics.FeedError("down", code="unreachable")

    sources._fetch_ics = broken
    sources._feeds["family"].fetched_at -= 3600 * 24  # a day old, so it is asked again
    sources._feeds["family"].error_at = 0
    await sources.refresh_calendar(sources.config().calendar("family"))
    attributes = sources.get("calendar.homeframe_family")["attributes"]
    assert attributes["error"] and attributes["read_at"] < read_at


async def test_a_persons_calendar_is_never_its_own_lane(sources: LocalSources) -> None:
    def mine(config) -> None:  # noqa: ANN001
        config.calendars[0].own_lane = True
        config.calendars[0].person = "local_alex"

    sources.store.update(mine)
    await sources.refresh_calendar(sources.config().calendar("family"))
    assert "own_lane" not in sources.get("calendar.homeframe_family")["attributes"]
