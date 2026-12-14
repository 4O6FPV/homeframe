"""The try-it demo (demo/, docs/DEMO.md): its house, and the read-only guard."""

from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from homeframe.core.demo import READ_ONLY_MESSAGE, DemoReadOnlyMiddleware
from tests.doubles.mock_ha import MockHA, ServiceCall

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from demo import clock, house, seed  # noqa: E402


def _app(seed_key: str = "") -> FastAPI:
    app = FastAPI()

    @app.get("/api/thing")
    def read() -> dict:
        return {"ok": True}

    @app.put("/api/thing")
    def write() -> dict:
        return {"written": True}

    @app.post("/api/auth/login")
    def login() -> dict:
        return {"signed_in": True}

    @app.post("/not-api")
    def other() -> dict:
        return {"ok": True}

    app.add_middleware(DemoReadOnlyMiddleware, seed_key=seed_key)
    return app


async def _call(app: FastAPI, method: str, path: str, **kw) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://demo") as c:
        return await c.request(method, path, **kw)


async def test_readonly_refuses_changes_and_says_why():
    app = _app()
    assert (await _call(app, "GET", "/api/thing")).json() == {"ok": True}
    refused = await _call(app, "PUT", "/api/thing")
    assert refused.status_code == 403
    assert refused.json()["detail"] == READ_ONLY_MESSAGE


async def test_readonly_lets_sign_in_and_non_api_through():
    app = _app()
    assert (await _call(app, "POST", "/api/auth/login")).json() == {"signed_in": True}
    assert (await _call(app, "POST", "/not-api")).status_code == 200


async def test_readonly_seeder_key_passes_and_a_wrong_one_does_not():
    app = _app(seed_key="s3cret-seed")
    ok = await _call(app, "PUT", "/api/thing", headers={"X-Homeframe-Demo-Key": "s3cret-seed"})
    assert ok.json() == {"written": True}
    wrong = await _call(app, "PUT", "/api/thing", headers={"X-Homeframe-Demo-Key": "guess"})
    assert wrong.status_code == 403
    # No key configured: no header opens it.
    assert (await _call(_app(), "PUT", "/api/thing",
                        headers={"X-Homeframe-Demo-Key": ""})).status_code == 403


def test_demo_house_shape():
    state = house.build_demo_state()
    areas = {a["area_id"] for a in state.area_registry}
    assert areas == {"living_room", "kitchen", "hall", "bedroom", "office"}
    assert {"person.alex", "person.sam", "person.jamie", "weather.forecast_home",
            "todo.shopping_list", "lock.front_door", "cover.garage_door"} <= set(state.states)
    # Every room has something to show, and the registry matches the states.
    for area in areas:
        assert any(e["area_id"] == area for e in state.entity_registry)
    assert {e["entity_id"] for e in state.entity_registry} == set(state.states)
    assert state.calendar_events["calendar.family"]
    assert len(state.forecasts[("weather.forecast_home", "daily")]) == 7
    items = state.todo_items["todo.shopping_list"]
    assert state.states["todo.shopping_list"]["state"] == str(len(items))


@pytest.mark.parametrize(
    ("entity", "service", "data", "want"),
    [
        ("light.hall", "turn_on", {}, "on"),
        ("light.kitchen_main", "toggle", {}, "off"),
        ("cover.bedroom_blinds", "open_cover", {}, "open"),
        ("cover.living_room_blinds", "set_cover_position", {"position": 0}, "closed"),
        ("lock.front_door", "unlock", {}, "unlocked"),
        ("media_player.living_room_speaker", "media_play_pause", {}, "paused"),
        ("switch.kitchen_kettle", "turn_on", {}, "on"),
    ],
)
def test_demo_house_answers_service_calls(entity, service, data, want):
    state = house.build_demo_state()
    call = ServiceCall(domain=entity.split(".")[0], service=service, service_data=data,
                       target={"entity_id": entity})
    assert house.next_state(call, state.states[entity])[0] == want


def test_demo_house_ignores_what_it_cannot_do():
    state = house.build_demo_state()
    call = ServiceCall(domain="sensor", service="turn_on", service_data={},
                       target={"entity_id": "sensor.office_temperature"})
    assert house.next_state(call, state.states["sensor.office_temperature"]) is None


async def test_demo_house_reacts_and_keeps_the_shopping_list():
    mock = MockHA(token=house.DEMO_HA_TOKEN, state=house.build_demo_state())
    react = house.react(mock)
    await react(ServiceCall("light", "turn_on", {"brightness_pct": 50},
                            {"entity_id": ["light.hall"]}))
    assert mock.state.states["light.hall"]["state"] == "on"
    assert mock.state.states["light.hall"]["attributes"]["brightness"] == 128
    await react(ServiceCall("todo", "add_item", {"item": "Bread"},
                            {"entity_id": "todo.shopping_list"}))
    assert mock.state.states["todo.shopping_list"]["state"] == "5"
    await react(ServiceCall("todo", "update_item", {"item": "Bread", "status": "completed"},
                            {"entity_id": "todo.shopping_list"}))
    assert mock.state.states["todo.shopping_list"]["state"] == "4"


def test_demo_screens_file_is_a_file_in_the_data_directory(tmp_path):
    from demo import run

    path = run.screens_file({"HOMEFRAME_DATA_DIR": str(tmp_path)})
    assert path == tmp_path / "demo-screens.json"
    path.write_text("{}")  # the data directory itself was written to, and died
    assert run.screens_file({}).name == "demo-screens.json"


async def test_demo_house_fires_the_screens_contract_events():
    """`script.house_alert` reaches the server as the event a real package fires."""
    mock = MockHA(token=house.DEMO_HA_TOKEN, state=house.build_demo_state())
    fired = []

    async def emit(event_type, data=None):
        fired.append((event_type, data))

    mock.emit_event = emit
    react = house.react(mock)
    await react(ServiceCall("script", "house_alert", {"key": "doorbell", "title": "Door"}, {}))
    assert fired == [("homeframe_alert", {"key": "doorbell", "title": "Door"})]


async def test_demo_house_timer_runs_out_like_home_assistants():
    import asyncio

    mock = MockHA(token=house.DEMO_HA_TOKEN, state=house.build_demo_state())
    fired = []

    async def emit(event_type, data=None):
        fired.append(event_type)

    mock.emit_event = emit
    react = house.react(mock)
    await react(ServiceCall("timer", "start", {"duration": "0:00:00"}, {"entity_id": "timer.oven"}))
    assert mock.state.states["timer.oven"]["state"] == "active"
    for _ in range(50):
        if "timer.finished" in fired:
            break
        await asyncio.sleep(0.01)
    assert fired == ["timer.started", "timer.finished"]
    assert mock.state.states["timer.oven"]["state"] == "idle"
    assert house._seconds("0:20:00") == 1200 and house._seconds(5) == 5


def test_demo_clock_runs_on_from_the_moment_set():
    """The capture's clock (demo/clock.py): HOMEFRAME_DEMO_NOW at _SINCE, then the
    real pace, so every process of the demo agrees on the time."""
    env = {clock.NOW: "2026-06-16T09:00:00-04:00", clock.SINCE: "1000"}
    start = 1_781_614_800  # 2026-06-16 13:00 UTC
    assert clock.moment(env, real=1000) == start
    assert clock.moment(env, real=1090.5) == start + 90.5
    # No SINCE yet: the clock reads the moment set now.
    assert clock.moment({clock.NOW: env[clock.NOW]}, real=5) == start
    assert clock.moment({}, real=5) is None
    with pytest.raises(ValueError, match="UTC offset"):
        clock.moment({clock.NOW: "2026-06-16T09:00:00"})


def test_demo_clock_is_the_real_one_when_unset(monkeypatch):
    monkeypatch.delenv(clock.NOW, raising=False)
    assert clock.freeze() is False


def test_demo_kiosk_tablet_keeps_the_start_url_it_is_given():
    """The stand-in Fully Kiosk (demo/kiosk.py) answers the bridge's commands:
    the start URL it is set comes back as the page it shows, or the server
    would set it again on every poll (fully/bridge.py)."""
    from demo.kiosk import FakeFully

    tablet = FakeFully()
    saved = tablet.answer({"cmd": ["setStringSetting"], "key": ["startURL"],
                           "value": ["http://127.0.0.1:8080/panel?token=t"]})
    assert saved["status"] == "OK"
    info = tablet.answer({"cmd": ["getDeviceInfo"]})
    assert info["startUrl"] == info["currentPageUrl"] == "http://127.0.0.1:8080/panel?token=t"
    assert info["screenOn"] is True and info["isInScreensaver"] is False
    assert tablet.answer({"cmd": ["screenOn"]})["status"] == "OK"


def test_demo_image_copies_the_kiosk_stand_in():
    from pathlib import Path

    dockerfile = (Path(__file__).resolve().parents[3] / "deploy" / "Dockerfile").read_text()
    assert "demo/kiosk.py" in dockerfile


async def test_demo_house_turns_into_a_us_home_assistant_once():
    """`demo.us_units` (the capture's last call, for the e-ink boards a US
    visitor is shown): the weather, its forecast, the thermostat and the
    temperature sensors in °F, and asking twice changes nothing more."""
    state = house.build_demo_state()
    mock = MockHA(token=house.DEMO_HA_TOKEN, state=state)
    hook = house.react(mock)
    for _ in range(2):
        await hook(ServiceCall("demo", "us_units", {}, {}))
    weather = state.states["weather.forecast_home"]["attributes"]
    assert weather["temperature"] == 54 and weather["temperature_unit"] == "°F"
    assert weather["wind_speed_unit"] == "mph" and weather["wind_speed"] == 9
    daily = state.forecasts[("weather.forecast_home", "daily")][0]
    assert (daily["temperature"], daily["templow"]) == (55, 41)
    kitchen = state.states["sensor.kitchen_temperature"]
    assert kitchen["state"] == "70" and kitchen["attributes"]["unit_of_measurement"] == "°F"
    thermostat = next(s for i, s in state.states.items() if i.startswith("climate."))
    assert thermostat["attributes"]["temperature"] == 70


def test_demo_house_events_are_at_the_house_s_own_hours():
    """Dinner with the neighbors is at 7 PM where the house is, not 7 PM UTC:
    the brief, the calendar and the e-ink board then say the same hour."""
    from datetime import UTC, datetime

    state = house.build_demo_state(datetime(2026, 12, 1, 14, 0, tzinfo=UTC))
    dinner = next(e for e in state.calendar_events["calendar.family"] if e["uid"] == "f2")
    assert dinner["start"] == "2026-12-01T19:00:00-05:00"


def test_demo_switches_every_feature_on_but_custom_tiles():
    """#269: custom tiles stay off in the demo, as in a new house; the rest go on."""
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"features": [
                {"id": "custom_tiles", "enabled": False},
                {"id": "chores", "enabled": False},
                {"id": "weather", "enabled": True},
            ]})
        asked.append(request.url.path)
        return httpx.Response(200, json={})

    with httpx.Client(transport=httpx.MockTransport(answer), base_url="http://demo") as client:
        seed._features(client)
    assert asked == ["/api/features/chores"]
    assert "custom_tiles" in seed.LEFT_OFF


def test_demo_rests_on_the_landscapes_and_jamies_drawings():
    """#240: an album of uploads marked as Jamie's drawings, among the
    landscapes of the screensaver every resting screen uses; and the image
    ships the module that draws them."""
    import io
    import json

    from demo import drawings
    from PIL import Image

    asked: list[tuple[str, str, bytes]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append((request.method, request.url.path, request.read()))
        if request.url.path == "/api/tv-hub/albums":
            return httpx.Response(200, json={"id": "jamie"})
        return httpx.Response(200, json={})

    with httpx.Client(transport=httpx.MockTransport(answer), base_url="http://demo") as client:
        seed._photos(client)
    assert [(method, path) for method, path, _ in asked] == [
        ("POST", "/api/tv-hub/albums"), ("POST", "/api/tv-hub/albums/jamie/images"),
        ("PUT", "/api/tv-hub/albums/jamie/drawings"), ("PUT", "/api/screensavers/default")]
    assert json.loads(asked[2][2]) == {"by": "Jamie"}
    assert json.loads(asked[3][2])["albums"] == ["bundled", "jamie"]
    assert asked[1][2].count(b'name="files"') == 3
    # Three sheets of paper, portrait, and the same every time.
    made = drawings.drawings()
    assert [name for name, _ in made] == ["house-in-the-sun.png", "our-cat.png", "rainbow.png"]
    assert all(Image.open(io.BytesIO(data)).size == drawings.SIZE for _, data in made)
    assert made == drawings.drawings()
    dockerfile = (Path(__file__).resolve().parents[3] / "deploy" / "Dockerfile").read_text()
    assert "demo/drawings.py" in dockerfile
