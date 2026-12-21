"""E-ink displays end to end: TRMNL's device API, ESPHome's endpoints, the admin.

The TRMNL requests carry the headers TRMNL firmware v1.8.18 sends
(lib/trmnl/src/api-client/request_headers.cpp).
"""

from __future__ import annotations

import io
import json
import re
from datetime import datetime, timedelta
from typing import Any

import pytest
from PIL import Image

from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board
from tests.doubles.recording_log import RecordingLog

MAC = "AA:BB:CC:DD:EE:01"
# Midday, so the night window never decides a test's answer.
NOON = datetime(2026, 10, 31, 12, 0)


@pytest.fixture(autouse=True)
def midday(app) -> None:
    app.state.eink.now = lambda: NOON


def setup_headers(mac: str = MAC, model: str = "og") -> dict[str, str]:
    return {"ID": mac, "Content-Type": "application/json", "FW-Version": "1.8.18",
            "Model": model, "Width": "800", "Height": "480", "RSSI": "-61"}


def display_headers(key: str, mac: str = MAC, **extra: str) -> dict[str, str]:
    return {"ID": mac, "Content-Type": "application/json", "Update-Source": "timer",
            "Access-Token": key, "Refresh-Rate": "900", "Battery-Voltage": "3.95",
            "FW-Version": "1.8.18", "Model": "og", "Image-Cached": "false",
            "Wake-Time": "1200", "RSSI": "-61", "Temperature-Profile": "true",
            "Width": "800", "Height": "480", **extra}


@pytest.fixture
def recorded(monkeypatch) -> RecordingLog:
    recorder = RecordingLog()
    for module in ("trmnl", "esphome", "store", "service", "data"):
        monkeypatch.setattr(f"homeframe.eink.{module}.log", recorder)
    return recorder


@pytest.fixture
def house(app, monkeypatch) -> dict[str, Any]:
    """A Home Assistant that answers the face's questions."""
    now = NOON
    states = [
        {"entity_id": "weather.home", "state": "rainy",
         "attributes": {"temperature": 11.0, "friendly_name": "Home"}},
        {"entity_id": "person.alex", "state": "home", "attributes": {"friendly_name": "Alex"}},
        {"entity_id": "person.sam", "state": "not_home", "attributes": {"friendly_name": "Sam"}},
        {"entity_id": "lock.front_door", "state": "unlocked",
         "attributes": {"friendly_name": "Front door"}},
        {"entity_id": "light.kitchen", "state": "on", "attributes": {"friendly_name": "Kitchen"}},
        {"entity_id": "binary_sensor.kitchen_motion", "state": "on", "attributes": {}},
        {"entity_id": "calendar.family", "state": "off", "attributes": {}},
    ]
    events = [{"summary": "Swimming", "start": (now + timedelta(hours=2)).isoformat(),
               "end": (now + timedelta(hours=3)).isoformat()}]
    calls: list[tuple[str, dict]] = []

    async def send_command(command: str, **payload: Any):
        calls.append((command, payload))
        if command == "get_states":
            return states
        if command == "call_service" and payload["domain"] == "calendar":
            return {"response": {"calendar.family": {"events": events}}}
        if command == "call_service" and payload["domain"] == "weather":
            return {"response": {"weather.home": {"forecast": [
                {"temperature": 14.0, "templow": 6.0}]}}}
        raise AssertionError(command)

    monkeypatch.setattr(app.state.ctx.ha, "send_command", send_command)
    return {"states": states, "calls": calls}


def _png(response) -> Image.Image:
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/png"
    return Image.open(io.BytesIO(response.content))


def _kitchen(admin: AdminClient, occupancy: list[str] | None = None) -> None:
    board = window_board(
        "kitchen-window",
        tiles=[{"kind": "light", "entity": "light.kitchen", "label": "Lights"}],
        config={"weather": {"entity": "weather.home"}, "calendars": ["calendar.family"],
                "people": {"entities": ["person.alex", "person.sam"]},
                "locks": {"entities": ["lock.front_door"]}},
    )
    assert admin.put("/api/dashboards/kitchen-window", json=board).status_code == 200
    assert admin.post("/api/dashboards/kitchen-window/publish",
                      params={"force": True}).status_code == 200
    saved = admin.put("/api/rooms/kitchen", json={
        "id": "kitchen", "name": "Kitchen", "occupancy_sources": occupancy or [],
        "board_id": "kitchen-window",
    })
    assert saved.status_code == 200, saved.text


def _register(client, mac: str = MAC) -> dict:
    response = client.get("/api/setup", headers=setup_headers(mac))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == 200
    return body


# --- TRMNL -------------------------------------------------------------------


def test_a_trmnl_registers_waits_with_a_code_and_is_added(admin_client, house) -> None:
    _kitchen(admin_client, occupancy=["binary_sensor.kitchen_motion"])
    with without_session(admin_client) as device:
        setup = _register(device)
        key, code = setup["api_key"], setup["friendly_id"]
        assert key.startswith("hfe_") and len(code) == 6
        _png(device.get(setup["image_url"]))

        # Waiting: the pairing picture, asked for again in a minute.
        waiting = device.get("/api/display", headers=display_headers(key)).json()
        assert waiting["status"] == 0
        assert waiting["refresh_rate"] == 60
        assert waiting["filename"].startswith("pair-")
        assert len(waiting["filename"]) <= 31
        assert _png(device.get(waiting["image_url"])).size == (800, 480)

    listed = admin_client.get("/api/eink/displays").json()["displays"]
    assert listed[0]["status"] == "pending" and listed[0]["code"] == code
    assert "token_hash" not in listed[0] and listed[0]["has_key"] is True

    added = admin_client.post("/api/eink/claim", json={
        "code": code.lower(), "name": "Kitchen fridge", "room_id": "kitchen"})
    assert added.status_code == 200, added.text
    assert added.json()["display"]["status"] == "active"

    with without_session(admin_client) as device:
        shown = device.get("/api/display", headers=display_headers(key)).json()
        # Someone is in the kitchen (its motion sensor): the short interval.
        assert isinstance(shown["refresh_rate"], int)
        assert shown["refresh_rate"] == 300
        assert shown["reset_firmware"] is False and shown["update_firmware"] is False
        image = _png(device.get(shown["image_url"]))
        assert image.size == (800, 480)
        assert image.mode == "1"
        # The picture is one-off: a made-up token finds nothing.
        assert device.get(shown["image_url"].rsplit("/", 1)[0] + "/nope.png").status_code == 404

    record = admin_client.get("/api/eink/displays").json()["displays"][0]
    assert record["battery_voltage"] == 3.95
    assert record["battery_percent"] == 81
    assert record["rssi"] == -61
    assert record["last_refresh_reason"] == "someone is in the room"
    # The face was drawn from the kitchen's board: its calendar and weather.
    asked = {(c, p.get("domain")) for c, p in house["calls"]}
    assert ("call_service", "calendar") in asked and ("call_service", "weather") in asked


def test_a_wrong_or_missing_key_is_refused_and_never_logged(admin_client, recorded,
                                                             capfd) -> None:
    with without_session(admin_client) as device:
        key = _register(device)["api_key"]
        assert device.get("/api/display", headers=display_headers("hfe_wrong")).status_code == 401
        no_key = display_headers(key)
        del no_key["Access-Token"]
        assert device.get("/api/display", headers=no_key).status_code == 401
        other = display_headers(key, mac="AA:BB:CC:DD:EE:99")
        assert device.get("/api/display", headers=other).status_code == 401
        assert device.get("/api/display", headers=display_headers(key)).status_code == 200
    printed = capfd.readouterr()
    everything = repr(recorded.lines) + printed.out + printed.err
    assert key not in everything
    assert "hfe_wrong" not in everything
    assert any(event == "eink_trmnl_refused" for _, event, _ in recorded.lines)


def test_setup_needs_a_mac(admin_client) -> None:
    with without_session(admin_client) as device:
        assert device.get("/api/setup").status_code == 400
        assert device.get("/api/setup", headers={"ID": "not-a-mac"}).status_code == 400


def test_a_reset_display_sets_up_again_and_waits_for_a_new_code(admin_client) -> None:
    with without_session(admin_client) as device:
        first = _register(device)
    admin_client.post("/api/eink/claim", json={"code": first["friendly_id"], "name": "Hall"})
    with without_session(admin_client) as device:
        again = _register(device)
        assert again["friendly_id"] != first["friendly_id"]
        # The old key is gone with the reset.
        old = device.get("/api/display", headers=display_headers(first["api_key"]))
        assert old.status_code == 401
        waiting = device.get("/api/display", headers=display_headers(again["api_key"])).json()
        assert waiting["refresh_rate"] == 60
    displays = admin_client.get("/api/eink/displays").json()["displays"]
    assert len(displays) == 1
    # Its name survives; only the admin's say-so is needed again.
    assert displays[0]["name"] == "Hall" and displays[0]["status"] == "pending"


def test_strangers_cannot_fill_the_list(admin_client, app) -> None:
    app.state.eink.setups = type(app.state.eink.setups)(max_events=1000, window_seconds=60)
    with without_session(admin_client) as device:
        for n in range(10):
            _register(device, mac=f"AA:BB:CC:DD:EE:{n:02X}")
        refused = device.get("/api/setup", headers=setup_headers("AA:BB:CC:DD:EE:F0"))
        assert refused.status_code == 503


def test_setup_is_rate_limited(admin_client) -> None:
    with without_session(admin_client) as device:
        codes = [device.get("/api/setup", headers=setup_headers(f"AA:BB:CC:DD:EF:{n:02X}"))
                 .status_code for n in range(12)]
    assert codes[:10] == [200] * 10
    assert 429 in codes[10:]


def test_an_unknown_code_is_refused(admin_client) -> None:
    response = admin_client.post("/api/eink/claim", json={"code": "ZZZZZZ"})
    assert response.status_code == 404


def test_the_firmware_log_is_kept_for_the_admin(admin_client) -> None:
    with without_session(admin_client) as device:
        key = _register(device)["api_key"]
        sent = device.post("/api/log", headers={"ID": MAC, "Access-Token": key},
                           json={"logs": [{"message": "wifi connect failed", "level": "error",
                                           "battery_voltage": 3.9}]})
        assert sent.status_code == 204
        # Without the ID header, the key alone finds the display.
        sent = device.post("/api/log", headers={"Access-Token": key},
                           json={"logs": [{"message": "second"}]})
        assert sent.status_code == 204
        assert device.post("/api/log", headers={"ID": MAC, "Access-Token": "hfe_x"},
                           json={"logs": []}).status_code == 401
    display_id = admin_client.get("/api/eink/displays").json()["displays"][0]["id"]
    log = admin_client.get(f"/api/eink/displays/{display_id}/log").json()["log"]
    assert [line["message"] for line in log] == ["wifi connect failed", "second"]


def test_the_face_draws_without_home_assistant(admin_client) -> None:
    with without_session(admin_client) as device:
        setup = _register(device)
    admin_client.post("/api/eink/claim", json={"code": setup["friendly_id"]})
    with without_session(admin_client) as device:
        shown = device.get("/api/display", headers=display_headers(setup["api_key"])).json()
        assert shown["refresh_rate"] == 900
        assert _png(device.get(shown["image_url"])).size == (800, 480)


def test_a_trmnl_x_gets_sixteen_greys_at_its_size(admin_client) -> None:
    headers = {**setup_headers("AA:BB:CC:00:00:01", model="x"),
               "Width": "1872", "Height": "1404"}
    with without_session(admin_client) as device:
        setup = device.get("/api/setup", headers=headers).json()
    admin_client.post("/api/eink/claim", json={"code": setup["friendly_id"]})
    display = admin_client.get("/api/eink/displays").json()["displays"][0]
    assert (display["model"], display["width"], display["height"], display["levels"]) == (
        "trmnl_x", 1872, 1404, 16)
    with without_session(admin_client) as device:
        shown = device.get("/api/display", headers=display_headers(
            setup["api_key"], mac="AA:BB:CC:00:00:01", Model="x", Width="1872",
            Height="1404")).json()
        image = _png(device.get(shown["image_url"]))
        assert image.size == (1872, 1404) and image.mode == "P"


# --- ESPHome -----------------------------------------------------------------------


def _add_esphome(admin: AdminClient, **extra) -> dict:
    response = admin.post("/api/eink/esphome", json={
        "name": "Kitchen e-ink", "model": "reterminal_e1001",
        "server": "http://192.0.2.10:8080", **extra})
    assert response.status_code == 201, response.text
    return response.json()


def test_an_esphome_display_is_added_with_its_config_and_key(admin_client, house) -> None:
    _kitchen(admin_client, occupancy=["binary_sensor.kitchen_motion"])
    added = _add_esphome(admin_client, room_id="kitchen")
    key, display = added["key"], added["display"]
    assert display["kind"] == "eink" and display["protocol"] == "esphome"
    assert key in added["secrets"]
    assert key not in added["yaml"]
    assert "!secret homeframe_eink_key_kitchen-e-ink".replace("-", "_") in added["yaml"]

    with without_session(admin_client) as device:
        headers = {"X-Homeframe-Key": key, "X-Battery-Voltage": "3.5", "X-RSSI": "-70"}
        nxt = device.get(f"/api/eink/device/{display['id']}/next", headers=headers)
        assert nxt.status_code == 200
        assert nxt.json() == {"sleep_seconds": 300, "reason": "someone is in the room"}
        image = _png(device.get(f"/api/eink/device/{display['id']}/image.png", headers=headers))
        assert image.size == (800, 480)
        bmp = device.get(f"/api/eink/device/{display['id']}/image.bmp", headers=headers)
        assert bmp.status_code == 200 and bmp.headers["content-type"] == "image/bmp"
        # No key, a wrong key, another display's id.
        assert device.get(f"/api/eink/device/{display['id']}/image.png").status_code == 401
        assert device.get(f"/api/eink/device/{display['id']}/next",
                          headers={"X-Homeframe-Key": "hfe_no"}).status_code == 401
        assert device.get("/api/eink/device/other/next", headers=headers).status_code == 401

    record = admin_client.get("/api/eink/displays").json()["displays"][0]
    assert record["battery_voltage"] == 3.5 and record["battery_percent"] == 25
    assert record["rssi"] == -70


def test_a_new_key_retires_the_old_one(admin_client) -> None:
    added = _add_esphome(admin_client)
    display_id = added["display"]["id"]
    rotated = admin_client.post(f"/api/eink/displays/{display_id}/key",
                                params={"server": "http://192.0.2.10:8080"})
    assert rotated.status_code == 200
    with without_session(admin_client) as device:
        url = f"/api/eink/device/{display_id}/next"
        assert device.get(url, headers={"X-Homeframe-Key": added["key"]}).status_code == 401
        assert (
            device.get(url, headers={"X-Homeframe-Key": rotated.json()["key"]}).status_code == 200
        )


def test_the_config_can_be_read_again_without_its_key(admin_client) -> None:
    added = _add_esphome(admin_client)
    display_id = added["display"]["id"]
    response = admin_client.get(f"/api/eink/displays/{display_id}/config.yaml",
                                params={"server": "http://homeframe.local:8080"})
    assert response.status_code == 200
    assert "homeframe_url: http://homeframe.local:8080" in response.text
    assert added["key"] not in response.text
    bad = admin_client.get(f"/api/eink/displays/{display_id}/config.yaml",
                           params={"server": "http://homeframe.local:8080/x"})
    assert bad.status_code == 422


def test_bad_esphome_requests_are_refused(admin_client) -> None:
    base = {"name": "X", "model": "reterminal_e1001", "server": "http://192.0.2.10:8080"}
    assert (
        admin_client.post("/api/eink/esphome", json={**base, "model": "trmnl_og"}).status_code
        == 422
    )
    assert (
        admin_client.post("/api/eink/esphome", json={**base, "server": "ftp://x/y"}).status_code
        == 422
    )
    assert (
        admin_client.post("/api/eink/esphome", json={**base, "room_id": "nowhere"}).status_code
        == 422
    )
    assert (
        admin_client.post("/api/eink/esphome", json={**base, "board_id": "nope"}).status_code == 422
    )


# --- the admin -------------------------------------------------------------------


def test_the_admin_pages_need_an_admin(admin_client) -> None:
    added = _add_esphome(admin_client)
    display_id = added["display"]["id"]
    with without_session(admin_client) as anon:
        assert anon.get("/api/eink/displays").status_code == 401
        assert anon.get("/api/eink/preview.png", params={"sample": True}).status_code == 401
        assert anon.get(f"/api/eink/displays/{display_id}/preview.png").status_code == 401
        assert anon.post("/api/eink/claim", json={"code": "ABCDEF"}).status_code in (401, 403)


def test_previews(admin_client, house) -> None:
    sample = _png(admin_client.get("/api/eink/preview.png",
                                   params={"sample": True, "width": 296, "height": 128}))
    assert sample.size == (296, 128)
    live = _png(admin_client.get("/api/eink/preview.png",
                                 params={"width": 1872, "height": 1404, "levels": 16}))
    assert live.size == (1872, 1404)
    added = _add_esphome(admin_client)
    own = _png(admin_client.get(f"/api/eink/displays/{added['display']['id']}/preview.png"))
    assert own.size == (800, 480)
    assert admin_client.get("/api/eink/preview.png", params={"width": 10}).status_code == 422
    assert admin_client.get("/api/eink/preview.png", params={"levels": 3}).status_code == 422


def test_a_preview_for_a_display_not_added_yet_takes_its_language(
    admin_client, house, monkeypatch
) -> None:
    """#95: the language a display would be given (its words, dates and units)."""
    from homeframe.eink import service as eink_service

    seen: list[str | None] = []
    real = eink_service.gather

    async def gather(ctx, display, now=None):
        seen.append(display.locale)
        return await real(ctx, display, now)

    monkeypatch.setattr(eink_service, "gather", gather)
    assert _png(admin_client.get("/api/eink/preview.png", params={"locale": "en-GB"})).size == (
        800, 480)
    assert _png(admin_client.get("/api/eink/preview.png")).size == (800, 480)
    assert seen == ["en-GB", None]
    assert admin_client.get("/api/eink/preview.png", params={"locale": "xx-YY"}).status_code == 422


class _Alerts:
    """The house's alerts as the face reads them (alerts/watcher.py)."""

    def __init__(self) -> None:
        self.live: list[dict] = []

    def current(self) -> list[dict]:
        return list(self.live)

    def upcoming(self) -> list[dict]:
        return []


def test_a_critical_alert_wakes_an_esphome_display_early_within_its_budget(
    admin_client, house, app, monkeypatch
) -> None:
    alerts = _Alerts()
    monkeypatch.setattr(app.state.ctx, "alert_watcher", alerts)
    added = _add_esphome(admin_client)
    display_id, headers = added["display"]["id"], {"X-Homeframe-Key": added["key"]}

    def wake() -> dict:
        with without_session(admin_client) as device:
            response = device.get(f"/api/eink/device/{display_id}/next", headers=headers)
            assert response.status_code == 200, response.text
            assert _png(device.get(f"/api/eink/device/{display_id}/image.png",
                                   headers=headers)).size == (800, 480)
            return response.json()

    alerts.live = [{"rule_id": "house:leak", "entity_id": "", "text": "Water under the sink",
                    "severity": "critical"}]
    answers = [wake() for _ in range(4)]
    assert [a["sleep_seconds"] for a in answers] == [300, 300, 300, 900]
    assert answers[0]["reason"] == "urgent: Water under the sink"
    assert answers[3]["reason"] == "daytime; early wakes for this alert used up"
    record = admin_client.get("/api/eink/displays").json()["displays"][0]
    assert record["urgent"]["today"] == 3
    assert record["last_refresh_reason"].endswith("used up")

    # Cleared: the next wake is at the usual pace and the alert forgotten.
    alerts.live = [{"rule_id": "house:leak2", "entity_id": "", "text": "Leak again",
                    "severity": "critical"}]
    assert wake()["reason"] == "urgent: Leak again"
    alerts.live = []
    assert wake() == {"sleep_seconds": 900, "reason": "all clear; daytime"}
    record = admin_client.get("/api/eink/displays").json()["displays"][0]
    assert record["urgent"]["alerts"] == {} and record["urgent"]["today"] == 4

    # A warning never shortens the sleep by default; it is still on the face.
    alerts.live = [{"rule_id": "doors_unlocked", "entity_id": "lock.front_door",
                    "text": "Front door is unlocked", "severity": "warning"}]
    assert wake() == {"sleep_seconds": 900, "reason": "daytime"}


def test_a_display_in_a_child_s_room_wakes_for_the_sun(admin_client, house, app) -> None:
    """#136: asleep through the night window, the display still wakes just
    after the sun comes up on the child's clock, ESPHome and TRMNL alike."""
    from homeframe.eink.refresh import DUE_MARGIN
    from homeframe.models.person import Person, PersonWake

    assert admin_client.put("/api/rooms/robin", json={
        "id": "robin", "name": "Robin's room"}).status_code == 200
    app.state.ctx.people.save(Person(id="local_robin", entity_id="", kid=True, wake=PersonWake(
        room_id="robin", weekday_time="06:00", almost_minutes=30)))
    # Monday 2 November 2026, 03:00, inside the default night window.
    app.state.eink.now = lambda: datetime(2026, 11, 2, 3, 0)
    added = _add_esphome(admin_client, room_id="robin")
    with without_session(admin_client) as device:
        nxt = device.get(f"/api/eink/device/{added['display']['id']}/next",
                         headers={"X-Homeframe-Key": added["key"]}).json()
    # The night window alone would sleep until 06:00, half an hour too late.
    assert nxt == {"sleep_seconds": 2 * 3600 + 30 * 60 + DUE_MARGIN,
                   "reason": "ok-to-wake: the sun coming up at 05:30"}

    with without_session(admin_client) as device:
        setup = _register(device)
    assert admin_client.post("/api/eink/claim", json={
        "code": setup["friendly_id"], "name": "Robin's TRMNL",
        "room_id": "robin"}).status_code == 200
    with without_session(admin_client) as device:
        shown = device.get("/api/display", headers=display_headers(setup["api_key"])).json()
    assert shown["refresh_rate"] == 2 * 3600 + 30 * 60 + DUE_MARGIN


def test_the_notes_along_the_bottom_are_set_in_the_admin(admin_client) -> None:
    display_id = _add_esphome(admin_client)["display"]["id"]
    url = f"/api/eink/displays/{display_id}"
    saved = admin_client.patch(url, json={"notes": ["  first ", "", "second"],
                                          "note_override": "today only"})
    assert saved.status_code == 200, saved.text
    body = saved.json()["display"]
    assert (body["notes"], body["note_override"]) == (["first", "second"], "today only")
    cleared = admin_client.patch(url, json={"note_override": ""}).json()["display"]
    assert cleared["note_override"] is None and cleared["notes"] == ["first", "second"]
    assert admin_client.patch(url, json={"notes": ["x" * 121]}).status_code == 422
    assert admin_client.patch(url, json={"notes": ["x"] * 101}).status_code == 422
    assert admin_client.get(f"{url}/preview.png").status_code == 200


def test_editing_and_removing(admin_client) -> None:
    display_id = _add_esphome(admin_client)["display"]["id"]
    patched = admin_client.patch(f"/api/eink/displays/{display_id}", json={
        "name": "Hall", "levels": 4, "refresh": {"day_seconds": 1200, "night_start": "22:00",
                                                 "night_end": "07:00"}})
    assert patched.status_code == 200, patched.text
    body = patched.json()["display"]
    assert (body["name"], body["levels"], body["refresh"]["day_seconds"]) == ("Hall", 4, 1200)
    # BMP is 1-bit only.
    bad = admin_client.patch(f"/api/eink/displays/{display_id}", json={"image_format": "bmp"})
    assert bad.status_code == 422
    assert admin_client.delete(f"/api/eink/displays/{display_id}").status_code == 200
    assert admin_client.get("/api/eink/displays").json()["displays"] == []
    assert admin_client.delete(f"/api/eink/displays/{display_id}").status_code == 404


# --- e-readers: Kindle and Kobo through TRMNL-compatible clients (#148) -------
#
# The requests are the clients' own, from their source as read on 2026-12-12
# (eink/readers.py): header names and cases as each script writes them.


def kindle_headers(key: str, mac: str = "F0:27:2D:AA:BB:CC") -> dict[str, str]:
    """usetrmnl/trmnl-kindle, zip_example/TRMNL.sh: the long side as png-width."""
    return {"access-token": key, "percent-charged": "83", "png-width": "1448",
            "png-height": "1072", "rssi": "0", "ID": mac, "User-Agent": "trmnl-kindle/0.1.1"}


def kobo_headers(key: str, mac: str) -> dict[str, str]:
    """usetrmnl/trmnl-kobo v1.1.0, src/TRMNL/trmnlloop.sh."""
    return {"ID": mac, "Access-Token": key, "Percent-Charged": "41", "Battery-Voltage": "3.49",
            "Battery-Charging": "1", "RSSI": "-58", "FW-Version": "1.1.0",
            "User-Agent": "curl/7.88.1"}


def koreader_headers(key: str, mac: str, width: int, height: int) -> dict[str, str]:
    """usetrmnl/trmnl-koreader, trmnl.koplugin/main.lua."""
    return {"access-token": key, "percent-charged": "67", "png-width": str(width),
            "png-height": str(height), "battery-charging": "0", "rssi": "-70", "ID": mac,
            "User-Agent": "trmnl-display/0.2.0-koreader"}


def _add_reader(admin: AdminClient, model: str, name: str = "Hall Kindle") -> dict:
    added = admin.post("/api/eink/reader", json={
        "name": name, "model": model, "room_id": "kitchen", "server": "http://192.0.2.20:8080"})
    assert added.status_code == 201, added.text
    return added.json()


def test_a_kindle_is_added_by_hand_and_known_by_its_key(admin_client, house) -> None:
    _kitchen(admin_client)
    added = _add_reader(admin_client, "kindle_300")
    key = added["key"]
    assert key.startswith("hfe_")
    assert added["display"]["status"] == "active" and added["display"]["reader"] == "kindle"
    assert (added["display"]["width"], added["display"]["height"]) == (1072, 1448)
    # What goes on the Kindle: its key and this server, in the client's own files.
    assert added["setup"] == [
        {"file": "apikey.txt", "text": key},
        {"file": "TRMNL_config.sh", "text": 'BASE_URL="http://192.0.2.20:8080"'},
    ]
    assert "token_hash" not in added["display"]

    with without_session(admin_client) as device:
        # The Kindle says its own address, which nobody typed: its key is what is known.
        response = device.get("/api/display", headers=kindle_headers(key))
        assert response.status_code == 200, response.text
        # The client finds the address with sed: no space after the colon.
        assert '"image_url":"http' in response.text
        assert re.search(r'"refresh_rate":\d+', response.text)
        shown = response.json()
        assert shown["refresh_rate"] >= 60 and shown["filename"]
        picture = _png(device.get(shown["image_url"]))
        # eips draws at 0,0 without scaling: the panel's own pixels, upright,
        # whatever the client said as png-width, as 8-bit grays without a palette.
        assert picture.size == (1072, 1448)
        assert picture.mode == "L"
        assert len(set(picture.getdata())) <= 16
        # Known by the address it gave from now on; another key under it is refused.
        assert device.get("/api/display", headers=kindle_headers("hfe_wrong")).status_code == 401

    row = admin_client.get("/api/eink/displays").json()["displays"][0]
    assert row["mac"] == "F0:27:2D:AA:BB:CC"
    assert row["battery_percent"] == 83


def test_a_kobo_says_the_address_it_was_given_and_posts_its_log(admin_client, house) -> None:
    _kitchen(admin_client)
    added = _add_reader(admin_client, "kobo_libra", "Kobo")
    key, mac = added["key"], added["display"]["mac"]
    assert mac.startswith("02:")
    config = json.loads(added["setup"][0]["text"])
    assert added["setup"][0]["file"] == "config.json"
    assert config == {"TrmnlId": mac, "TrmnlToken": key,
                      "TrmnlApiUrl": "http://192.0.2.20:8080", "ImageFormat": "png"}
    with without_session(admin_client) as device:
        shown = device.get("/api/display", headers=kobo_headers(key, mac)).json()
        assert _png(device.get(shown["image_url"])).size == (1264, 1680)
        logged = device.post("/api/log", headers={"ID": mac, "Access-Token": key}, json={
            "logs": [{"message": "woke", "creation_timestamp": 1765500000}]})
        assert logged.status_code == 204
    row = admin_client.get("/api/eink/displays").json()["displays"][0]
    # Percent-Charged wins over the voltage the client makes up from it.
    assert row["battery_percent"] == 41 and row["charging"] is True
    assert admin_client.get(f"/api/eink/displays/{row['id']}/log").json()["log"]


def test_koreader_is_drawn_at_the_size_it_says(admin_client, house) -> None:
    _kitchen(admin_client)
    added = _add_reader(admin_client, "koreader", "KOReader")
    key, mac = added["key"], added["display"]["mac"]
    with without_session(admin_client) as device:
        first = device.get("/api/display", headers=koreader_headers(key, mac, 1680, 1264)).json()
        assert _png(device.get(first["image_url"])).size == (1680, 1264)
        # Turned in KOReader: the next picture follows.
        again = device.get("/api/display", headers=koreader_headers(key, mac, 1264, 1680)).json()
        assert _png(device.get(again["image_url"])).size == (1264, 1680)
        # The plugin skips the download when the name has not changed.
        assert first["filename"] and again["filename"]


def test_a_reader_on_its_side_gets_its_picture_turned(admin_client, house) -> None:
    _kitchen(admin_client)
    added = _add_reader(admin_client, "kindle_basic")
    display_id, key = added["display"]["id"], added["key"]
    upright = _png(admin_client.get(f"/api/eink/displays/{display_id}/preview.png"))
    assert upright.size == (600, 800)
    patched = admin_client.patch(f"/api/eink/displays/{display_id}", json={"rotation": 90})
    assert patched.status_code == 200, patched.text
    assert patched.json()["display"]["rotation"] == 90
    with without_session(admin_client) as device:
        shown = device.get("/api/display", headers=kindle_headers(key)).json()
        turned = _png(device.get(shown["image_url"]))
    # Still the panel's own pixels; the face was drawn 800 wide and turned.
    assert turned.size == (600, 800)
    assert turned.tobytes() != upright.convert("L").tobytes()


def test_a_readers_key_can_be_made_again_and_only_readers_are_found_by_key(
    admin_client, house
) -> None:
    _kitchen(admin_client)
    added = _add_reader(admin_client, "kindle_300")
    display_id, old = added["display"]["id"], added["key"]
    again = admin_client.post(f"/api/eink/displays/{display_id}/key",
                              params={"server": "http://192.0.2.20:8080"})
    assert again.status_code == 200, again.text
    new = again.json()["key"]
    assert new != old and again.json()["setup"][0] == {"file": "apikey.txt", "text": new}
    with without_session(admin_client) as device:
        assert device.get("/api/display", headers=kindle_headers(old)).status_code == 401
        assert device.get("/api/display", headers=kindle_headers(new)).status_code == 200
        # A TRMNL's key is for the address it registered with: not found by key alone.
        setup = _register(device)
        stranger = display_headers(setup["api_key"], mac="AA:BB:CC:DD:EE:99")
        assert device.get("/api/display", headers=stranger).status_code == 401
    assert admin_client.post("/api/eink/reader", json={
        "name": "X", "model": "trmnl_og", "server": "http://192.0.2.20:8080"}).status_code == 422
