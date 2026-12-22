"""Small ESP32 touchscreens end to end (#58): the admin adds one and gets its
config, the screen asks for its state with its key, and it shows up in the
house's status with the other screens."""

from __future__ import annotations

from typing import Any

import pytest
import yaml

from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board
from tests.unit.test_esp_config import Loader

SERVER = "http://192.0.2.10:8080"


@pytest.fixture
def house(app, monkeypatch) -> dict[str, Any]:
    """A Home Assistant with a kitchen: two lights, a scene, a thermostat, the weather."""
    states = [
        {"entity_id": "weather.home", "state": "rainy",
         "attributes": {"temperature": 11.0, "friendly_name": "Home"}},
        {"entity_id": "light.kitchen_ceiling", "state": "on",
         "attributes": {"friendly_name": "Kitchen ceiling", "brightness": 200}},
        {"entity_id": "light.kitchen_counter", "state": "off",
         "attributes": {"friendly_name": "Kitchen counter"}},
        {"entity_id": "scene.kitchen_cooking", "state": "unknown",
         "attributes": {"friendly_name": "Kitchen cooking"}},
        {"entity_id": "climate.kitchen", "state": "heat",
         "attributes": {"friendly_name": "Kitchen", "temperature": 20.5, "min_temp": 7,
                        "max_temp": 30, "target_temp_step": 0.5}},
    ]
    down = {"is": False}

    async def send_command(command: str, **payload: Any):
        if down["is"]:
            raise ConnectionError("Home Assistant is away")
        if command == "get_states":
            return states
        if command == "call_service" and payload["domain"] == "weather":
            return {"response": {"weather.home": {"forecast": [
                {"temperature": 14.0, "templow": 6.0}]}}}
        if command == "call_service":
            return {"response": {}}
        raise AssertionError(command)

    monkeypatch.setattr(app.state.ctx.ha, "send_command", send_command)
    monkeypatch.setattr("homeframe.api.esp_screens.with_home_assistant", lambda ctx: True)
    return {"states": states, "down": down}


@pytest.fixture
def standalone(monkeypatch) -> None:
    monkeypatch.setattr("homeframe.api.esp_screens.with_home_assistant", lambda ctx: False)


def _kitchen(admin: AdminClient) -> None:
    board = window_board(
        "kitchen-window",
        tiles=[
            {"kind": "light", "entity": "light.kitchen_ceiling", "label": "Lights",
             "entities": ["light.kitchen_ceiling", "light.kitchen_counter"]},
            {"kind": "climate", "entity": "climate.kitchen", "label": "Heat"},
        ],
        config={"weather": {"entity": "weather.home"},
                "scenes": [{"entity": "scene.kitchen_cooking", "label": "Cooking"}]},
    )
    assert admin.put("/api/dashboards/kitchen-window", json=board).status_code == 200
    assert admin.post("/api/dashboards/kitchen-window/publish",
                      params={"force": True}).status_code == 200
    saved = admin.put("/api/rooms/kitchen", json={
        "id": "kitchen", "name": "Kitchen", "occupancy_sources": [], "board_id": "kitchen-window",
    })
    assert saved.status_code == 200, saved.text


def _add(admin: AdminClient, **over) -> dict:
    body = {"name": "Kitchen remote", "model": "guition_4848s040", "server": SERVER, **over}
    response = admin.post("/api/esp/screens", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_a_screen_is_added_with_its_rooms_controls_and_its_keys(admin_client, house) -> None:
    _kitchen(admin_client)
    listing = admin_client.get("/api/esp/screens").json()
    assert {b["id"] for b in listing["boards"]} == {
        "guition_4848s040", "sunton_8048s043c", "cyd_2432s028r", "cyd_2432s028r_st7789",
        "cyd_2432s028r_ili9342", "m5stack_tab5", "lcdwiki_es3c28p"}
    assert all(b["sources"] for b in listing["boards"])
    assert listing["home_assistant"] is True and listing["screens"] == []

    added = _add(admin_client, room_id="kitchen")
    screen, key = added["screen"], added["key"]
    assert screen["id"] == "kitchen-remote" and screen["kind"] == "esp"
    assert (screen["width"], screen["height"]) == (480, 480)
    assert "token_hash" not in screen and screen["has_key"] is True
    # The keys are in the secrets lines, once, and never in the config.
    assert key.startswith("hfs_") and key in added["secrets"]
    assert "homeframe_screen_api_kitchen_remote" in added["secrets"]
    assert key not in added["yaml"]
    assert added["summary"] == {
        "home_assistant": True, "controls": True, "lights": 2,
        "light_tiles": ["Ceiling", "Counter"], "scenes": ["Cooking"], "climate": "Heat",
        "media": None,
    }
    config = yaml.load(added["yaml"], Loader=Loader)  # noqa: S506 - a SafeLoader subclass
    assert config["substitutions"]["homeframe_url"] == SERVER
    watched = [sensor["entity_id"] for sensor in config["text_sensor"]]
    assert watched == ["light.kitchen_ceiling", "light.kitchen_counter"]
    assert "scene.kitchen_cooking" in added["yaml"] and "climate.kitchen" in added["yaml"]

    # The config again later: the same, its keys still secrets.
    again = admin_client.get(f"/api/esp/screens/{screen['id']}/config.yaml",
                             params={"server": SERVER})
    assert again.status_code == 200 and again.text == added["yaml"]
    assert "homeframe-kitchen-remote.yaml" in again.headers["content-disposition"]


def test_the_screen_asks_for_its_state_and_shows_up_with_its_health(admin_client, house) -> None:
    _kitchen(admin_client)
    added = _add(admin_client, room_id="kitchen")
    screen_id, key = added["screen"]["id"], added["key"]

    def status() -> dict:
        screens = admin_client.get("/api/status").json()["screens"]
        return next(s for s in screens if s["source"] == "esp")

    waiting = status()
    assert (waiting["id"], waiting["kind"], waiting["room_id"]) == (screen_id, "touch", "kitchen")
    assert waiting["href"] == f"#/screens/esp/{screen_id}"
    assert waiting["status"]["state"] == "setup"

    with without_session(admin_client) as device:
        url = f"/api/esp/device/{screen_id}/state"
        headers = {"X-Homeframe-Key": key, "X-RSSI": "-58", "X-Firmware": "ESPHome 2026.12.2"}
        answer = device.get(url, headers=headers)
        assert answer.status_code == 200, answer.text
        state = answer.json()
        assert set(state) == {"date", "weather", "alert", "critical", "night", "poll"}
        assert state["weather"] == "Rain 11° • 14° / 6°"
        assert state["date"] and state["alert"] == "" and state["critical"] is False
        assert state["poll"] == 60 and isinstance(state["night"], bool)
        # No key, a wrong key, another screen's id, an id that is not one.
        assert device.get(url).status_code == 401
        assert device.get(url, headers={"X-Homeframe-Key": "hfs_no"}).status_code == 401
        assert device.get("/api/esp/device/other/state", headers=headers).status_code == 401
        assert device.get("/api/esp/device/..%2Fx/state", headers=headers).status_code in (401, 404)
        # The admin's pages are not the screen's.
        assert device.get("/api/esp/screens").status_code in (401, 403)

    record = admin_client.get("/api/esp/screens").json()["screens"][0]
    assert record["rssi"] == -58 and record["firmware"] == "ESPHome 2026.12.2"
    assert record["last_seen"]
    assert status()["status"]["state"] == "working"
    health = admin_client.get("/api/device-health").json()["screens"]
    mine = next(s for s in health if s["source"] == "esp")
    assert mine["vitals"]["wifi_rssi_dbm"] == -58
    assert mine["software"]["version"] == "ESPHome 2026.12.2"


def test_home_assistant_away_still_answers_the_screen_but_writes_no_config(
        admin_client, house) -> None:
    _kitchen(admin_client)
    added = _add(admin_client, room_id="kitchen")
    house["down"]["is"] = True
    with without_session(admin_client) as device:
        answer = device.get(f"/api/esp/device/{added['screen']['id']}/state",
                            headers={"X-Homeframe-Key": added["key"]})
    assert answer.status_code == 200
    assert answer.json()["weather"] == "" and answer.json()["date"]
    # A config without the room's lights would be a wrong config: say so instead.
    refused = admin_client.post("/api/esp/screens", json={
        "name": "Second", "model": "sunton_8048s043c", "server": SERVER, "room_id": "kitchen"})
    assert refused.status_code == 503 and "Home Assistant" in refused.json()["detail"]
    assert len(admin_client.get("/api/esp/screens").json()["screens"]) == 1


def test_a_house_without_home_assistant_gets_a_clock_with_weather(
        admin_client, standalone) -> None:
    added = _add(admin_client, model="sunton_8048s043c")
    assert added["summary"]["home_assistant"] is False and added["summary"]["controls"] is False
    assert "homeframe_screen_api" not in added["secrets"]
    config = yaml.load(added["yaml"], Loader=Loader)  # noqa: S506 - a SafeLoader subclass
    assert "api" not in config and config["time"][0]["platform"] == "sntp"
    with without_session(admin_client) as device:
        answer = device.get(f"/api/esp/device/{added['screen']['id']}/state",
                            headers={"X-Homeframe-Key": added["key"]})
    assert answer.status_code == 200 and answer.json()["date"]


def test_an_arabic_house_gets_the_screens_words_in_arabic(admin_client, house) -> None:
    _kitchen(admin_client)
    added = _add(admin_client, room_id="kitchen", locale="ar-EG")
    config = yaml.load(added["yaml"], Loader=Loader)  # noqa: S506 - a SafeLoader subclass
    assert config["lvgl"]["pages"][0]["base_dir"] == "RTL"
    assert "-DLV_USE_BIDI=1" in config["esphome"]["build_flags"]
    labels = str(config["lvgl"])
    assert "الأضواء" in labels and "Lights" not in labels
    with without_session(admin_client) as device:
        state = device.get(f"/api/esp/device/{added['screen']['id']}/state",
                           headers={"X-Homeframe-Key": added["key"]}).json()
    # Egypt writes Arabic-Indic digits (#270): the screen gets them, each
    # number back to front for LVGL's bidi, and the high and the low in words.
    from homeframe.esp.text import lv_order

    weather = lv_order(state["weather"])
    assert weather.startswith("مطر ١١")
    assert "العظمى ١٤" in weather and "الصغرى ٦" in weather
    assert "،" in state["date"]
    assert not any("0" <= ch <= "9" for ch in state["date"] + state["weather"])


def test_a_new_key_retires_the_old_one_and_removing_ends_it(admin_client, house) -> None:
    added = _add(admin_client)
    screen_id = added["screen"]["id"]
    rotated = admin_client.post(f"/api/esp/screens/{screen_id}/key", params={"server": SERVER})
    assert rotated.status_code == 200
    assert "homeframe_screen_api" not in rotated.json()["secrets"]
    with without_session(admin_client) as device:
        url = f"/api/esp/device/{screen_id}/state"
        assert device.get(url, headers={"X-Homeframe-Key": added["key"]}).status_code == 401
        new = {"X-Homeframe-Key": rotated.json()["key"]}
        assert device.get(url, headers=new).status_code == 200
    assert admin_client.delete(f"/api/esp/screens/{screen_id}").status_code == 200
    with without_session(admin_client) as device:
        assert device.get(url, headers=new).status_code == 401
    assert admin_client.get("/api/esp/screens").json()["screens"] == []
    assert admin_client.delete(f"/api/esp/screens/{screen_id}").status_code == 404


def test_bad_requests_are_refused(admin_client, house) -> None:
    def post(**over):
        return admin_client.post("/api/esp/screens", json={
            "name": "Den", "model": "guition_4848s040", "server": SERVER, **over})

    assert post(model="cheap_yellow_display").status_code == 422
    assert post(server="http://192.0.2.10:8080/path").status_code == 422
    assert post(room_id="nowhere").status_code == 422
    assert post(name="").status_code == 422
    added = _add(admin_client, name="Den")
    patched = admin_client.patch(f"/api/esp/screens/{added['screen']['id']}",
                                 json={"name": "Study"})
    assert patched.status_code == 200 and patched.json()["screen"]["name"] == "Study"
    assert admin_client.patch(f"/api/esp/screens/{added['screen']['id']}",
                              json={"room_id": "nowhere"}).status_code == 422
    # A second screen of the same name gets its own id.
    assert _add(admin_client, name="Den")["screen"]["id"] == "den-2"


def test_its_room_and_language_change_afterwards(admin_client, house) -> None:
    _kitchen(admin_client)
    added = _add(admin_client)
    url = f"/api/esp/screens/{added['screen']['id']}"
    assert "Ceiling" not in added["yaml"]
    moved = admin_client.patch(url, json={"room_id": "kitchen", "locale": "en-GB"})
    assert moved.status_code == 200, moved.text
    screen = moved.json()["screen"]
    assert (screen["room_id"], screen["locale"]) == ("kitchen", "en-GB")
    # The buttons are the room's: the config written now has them.
    config = admin_client.get(f"{url}/config.yaml", params={"server": SERVER})
    assert config.status_code == 200 and "Ceiling" in config.text
    # Back to no room and the house's language, as the admin sends it.
    back = admin_client.patch(url, json={"clear_room": True, "locale": ""}).json()["screen"]
    assert (back["room_id"], back["locale"]) == (None, None)
    assert admin_client.patch(url, json={"room_id": "no-such-room"}).status_code == 422
