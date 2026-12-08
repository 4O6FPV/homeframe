"""Bedroom presence and the sleep guess over the API (sleep/, api/sleep.py).

Pinned:

- a tablet's person/dog counting is a per-panel setting, off by default,
  told to the tablet as `presence` in its agent config and every heartbeat
  reply, changed by the admin, and only for a tablet running the app;
- the tablet's `presence` report is kept with when it came, shown to the
  admin, published as the panel's people and dogs sensors, "unknown" once
  stale; a bad one is refused, an absent one is fine (older apps);
- a room's sleep settings round-trip through GET/PUT/DELETE, are checked,
  and a tablet in the room seeing people occupies it (the room's sensors);
- Frigate's person events on a leave camera reach the room.

Made-up rooms, panels, cameras and entities throughout.
"""

from __future__ import annotations

import json

from homeframe.sleep.service import parse_person_event, sleep_of
from tests.conftest import AdminClient, without_session

ANDROID = {"platform": "android", "screen_state": "on", "agent_version": "0.1.0", "plugged": True}
BEDROOM = {
    "occupancy_entities": ["binary_sensor.den_radar_occupancy"],
    "bed_entities": ["binary_sensor.den_radar_zone_1_occupancy"],
    "presence_entities": ["binary_sensor.den_radar_occupancy"],
    "movement_entities": ["sensor.den_radar_target_1_speed"],
    "light_entities": ["light.den_lamp"],
    "charging_entities": ["sensor.alex_phone_battery_state"],
    "panel_ids": ["nightstand"],
    "night_window": {"start": "21:30", "end": "08:30"},
    "leave_cameras": ["hall_cam"],
}


def _panel(admin: AdminClient, panel_id: str = "nightstand", *, android: bool = True) -> str:
    created = admin.post("/api/panels", json={"id": panel_id, "name": "Nightstand"})
    assert created.status_code == 201, created.text
    token = admin.post(f"/api/panels/{panel_id}/token").json()["token"]
    if android:
        _report(admin, token, **ANDROID)
    return token


def _report(admin: AdminClient, token: str, expect: int = 200, **body) -> dict:
    with without_session(admin) as anon:
        response = anon.post("/api/agent/report", json=body, headers={"X-Panel-Token": token})
    assert response.status_code == expect, response.text
    return response.json()


def _config(admin: AdminClient, token: str) -> dict:
    with without_session(admin) as anon:
        response = anon.get("/api/agent/config", headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def _room(admin: AdminClient, room_id: str = "den") -> None:
    saved = admin.put(f"/api/rooms/{room_id}", json={
        "id": room_id, "name": "Den", "occupancy_sources": [],
    })
    assert saved.status_code == 200, saved.text


def _retained(admin: AdminClient, key: str) -> dict[str, str]:
    build = admin.raw.app.state.ctx.mqtt._retained.get(key)  # noqa: SLF001
    return dict(build("homeframe")) if build else {}


# --- the tablet's setting ------------------------------------------------------------


def test_counting_is_off_until_the_admin_turns_it_on(admin_client: AdminClient) -> None:
    token = _panel(admin_client)
    assert _config(admin_client, token)["presence"] == {"enabled": False, "fps": 1.0}
    assert _report(admin_client, token, **ANDROID)["presence"] == {"enabled": False, "fps": 1.0}

    response = admin_client.put("/api/panels/nightstand/android/presence",
                                json={"enabled": True, "fps": 2})
    assert response.status_code == 200, response.text
    assert (response.json()["enabled"], response.json()["fps"]) == (True, 2.0)
    assert response.json()["sensors"] == {"people": "sensor.homeframe_nightstand_people",
                                          "dogs": "sensor.homeframe_nightstand_dogs"}
    assert _config(admin_client, token)["presence"] == {"enabled": True, "fps": 2.0}
    assert _report(admin_client, token, **ANDROID)["presence"] == {"enabled": True, "fps": 2.0}

    # Either field alone keeps the other.
    admin_client.put("/api/panels/nightstand/android/presence", json={"fps": 0.5})
    assert admin_client.get("/api/panels/nightstand/android/presence").json()["enabled"] is True


def test_an_error_working_out_the_setting_leaves_it_out(admin_client, monkeypatch) -> None:
    """#194: the reply used to say "off" then, so a tablet stopped counting for a
    heartbeat. A tablet keeps what it has for a key that is not there."""
    token = _panel(admin_client)
    admin_client.put("/api/panels/nightstand/android/presence", json={"enabled": True, "fps": 2})

    def broken(_self, _panel):
        raise RuntimeError("no counting today")

    monkeypatch.setattr(type(sleep_of(admin_client.raw.app.state.ctx)), "agent_block", broken)
    assert "presence" not in _config(admin_client, token)
    assert "presence" not in _report(admin_client, token, **ANDROID)
    monkeypatch.undo()
    assert _report(admin_client, token, **ANDROID)["presence"] == {"enabled": True, "fps": 2.0}


def test_counting_is_for_tablets_and_checked(admin_client: AdminClient) -> None:
    token = _panel(admin_client, "kitchen", android=False)
    assert "presence" not in _config(admin_client, token)
    response = admin_client.put("/api/panels/kitchen/android/presence", json={"enabled": True})
    assert response.status_code == 422
    assert admin_client.put("/api/panels/ghost/android/presence",
                            json={"enabled": True}).status_code == 404
    _panel(admin_client)
    assert admin_client.put("/api/panels/nightstand/android/presence",
                            json={"fps": 99}).status_code == 422


def test_the_setting_is_for_the_admin(admin_client: AdminClient) -> None:
    _panel(admin_client)
    with without_session(admin_client) as anon:
        assert anon.get("/api/panels/nightstand/android/presence").status_code in (401, 403)
        assert anon.get("/api/sleep").status_code in (401, 403)
        assert anon.put("/api/sleep/rooms/den", json=BEDROOM).status_code in (401, 403)


# --- the tablet's report ---------------------------------------------------------------


def test_a_report_is_kept_and_published_and_goes_unknown_when_stale(
    admin_client: AdminClient,
) -> None:
    token = _panel(admin_client)
    admin_client.put("/api/panels/nightstand/android/presence", json={"enabled": True})
    _report(admin_client, token, **ANDROID,
            presence={"people": 1, "dogs": 2, "light": 0.4, "at": 1_700_000_000_000, "fps": 1.0})
    last = admin_client.get("/api/panels/nightstand/android/presence").json()["last"]
    assert (last["people"], last["dogs"], last["light"], last["fresh"]) == (1, 2, 0.4, True)

    people = _retained(admin_client, "presence:nightstand:people")
    dogs = _retained(admin_client, "presence:nightstand:dogs")
    assert people["homeframe/presence/nightstand/people/state"] == "1"
    assert dogs["homeframe/presence/nightstand/dogs/state"] == "2"
    config = json.loads(people["homeassistant/sensor/hadash_presence_nightstand/people/config"])
    assert config["default_entity_id"] == "sensor.homeframe_nightstand_people"

    service = sleep_of(admin_client.raw.app.state.ctx)
    real = service._clock  # noqa: SLF001
    service._clock = lambda: real() + 121  # noqa: SLF001
    service.tick()
    people = _retained(admin_client, "presence:nightstand:people")
    assert people["homeframe/presence/nightstand/people/state"] == "unknown"
    assert admin_client.get(
        "/api/panels/nightstand/android/presence").json()["last"]["fresh"] is False


def test_paused_in_the_dark_is_unknown_at_once_never_zero(admin_client: AdminClient) -> None:
    """A tablet resting in the dark (app 0.12.0) says `presence_paused`: its counts go
    unknown now, not after two minutes, and are never published as 0."""
    token = _panel(admin_client)
    admin_client.put("/api/panels/nightstand/android/presence", json={"enabled": True})
    _report(admin_client, token, **ANDROID, presence={"people": 1, "dogs": 0, "light": 0.3})
    assert _retained(admin_client, "presence:nightstand:people")[
        "homeframe/presence/nightstand/people/state"] == "1"

    _report(admin_client, token, **ANDROID, presence_paused="dark")
    view = admin_client.get("/api/panels/nightstand/android/presence").json()
    assert view["paused"] == "dark"
    assert view["last"] is None
    for what in ("people", "dogs"):
        state = _retained(admin_client, f"presence:nightstand:{what}")[
            f"homeframe/presence/nightstand/{what}/state"]
        assert state == "unknown"

    # Counting again: the pause is over and the counts are the counts, 0 included.
    _report(admin_client, token, **ANDROID, presence={"people": 0, "dogs": 0, "light": 0.5})
    view = admin_client.get("/api/panels/nightstand/android/presence").json()
    assert view["paused"] is None
    assert _retained(admin_client, "presence:nightstand:people")[
        "homeframe/presence/nightstand/people/state"] == "0"

    # Resumed but no frame yet (neither field): not shown as paused any more,
    # and the sensors are not touched.
    _report(admin_client, token, **ANDROID, presence_paused="dark")
    _report(admin_client, token, **ANDROID)
    assert admin_client.get("/api/panels/nightstand/android/presence").json()["paused"] is None
    assert _retained(admin_client, "presence:nightstand:people")[
        "homeframe/presence/nightstand/people/state"] == "unknown"


def test_a_pause_while_counting_is_off_or_beside_counts_is_ignored(
    admin_client: AdminClient,
) -> None:
    token = _panel(admin_client)
    _report(admin_client, token, **ANDROID, presence_paused="dark")
    assert admin_client.get("/api/panels/nightstand/android/presence").json()["paused"] is None
    admin_client.put("/api/panels/nightstand/android/presence", json={"enabled": True})
    # Counts win over a pause sent beside them.
    _report(admin_client, token, **ANDROID, presence={"people": 2, "dogs": 0},
            presence_paused="dark")
    view = admin_client.get("/api/panels/nightstand/android/presence").json()
    assert view["paused"] is None and view["last"]["people"] == 2
    # A reason too long is cut, not a refused heartbeat.
    _report(admin_client, token, **ANDROID, presence_paused="x" * 40)
    assert admin_client.get(
        "/api/panels/nightstand/android/presence").json()["paused"] == "x" * 32


def test_a_paused_tablet_neither_occupies_nor_clears_the_room(admin_client: AdminClient) -> None:
    """Unknown is not empty: a pause drops the tablet's people from the evidence, and
    the room stays as the other evidence leaves it (sticky occupancy)."""
    _room(admin_client)
    token = _panel(admin_client)
    admin_client.put("/api/panels/nightstand/android/presence", json={"enabled": True})
    admin_client.put("/api/sleep/rooms/den", json=BEDROOM)
    _report(admin_client, token, **ANDROID, presence={"people": 1, "dogs": 0, "light": 0.02})
    assert _retained(admin_client, "sleep:den")["homeframe/sleep/den/occupied/state"] == "ON"
    _report(admin_client, token, **ANDROID, presence_paused="dark")
    room = _retained(admin_client, "sleep:den")
    assert room["homeframe/sleep/den/occupied/state"] == "ON"
    service = sleep_of(admin_client.raw.app.state.ctx)
    real = service._clock  # noqa: SLF001
    service._clock = lambda: real() + 3600  # noqa: SLF001
    service.tick()
    assert _retained(admin_client, "sleep:den")["homeframe/sleep/den/occupied/state"] == "ON"


def test_a_report_while_counting_is_off_is_not_kept(admin_client: AdminClient) -> None:
    token = _panel(admin_client)
    _report(admin_client, token, **ANDROID, presence={"people": 1, "dogs": 0})
    assert admin_client.get("/api/panels/nightstand/android/presence").json()["last"] is None
    assert _retained(admin_client, "presence:nightstand:people") == {}


def test_a_bad_presence_report_is_refused_and_none_is_fine(admin_client: AdminClient) -> None:
    token = _panel(admin_client)
    _report(admin_client, token, 422, **ANDROID, presence={"people": -1, "dogs": 0})
    _report(admin_client, token, 422, **ANDROID, presence={"people": 1, "light": 3})
    _report(admin_client, token, **ANDROID)


# --- a room's settings -------------------------------------------------------------------


def test_a_rooms_settings_round_trip(admin_client: AdminClient) -> None:
    _room(admin_client)
    empty = admin_client.get("/api/sleep/rooms/den").json()
    assert empty["config"] is None
    saved = admin_client.put("/api/sleep/rooms/den", json=BEDROOM)
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["config"]["night_window"] == {"start": "21:30", "end": "08:30"}
    assert body["config"]["charging_entities"] == ["sensor.alex_phone_battery_state"]
    assert body["sensors"] == {"occupied": "binary_sensor.homeframe_den_occupied",
                               "sleep": "sensor.homeframe_den_sleep"}
    assert body["sleep"]["state"] == "empty"
    assert admin_client.get("/api/sleep/rooms/den").json()["config"] == body["config"]
    assert [r["room_id"] for r in admin_client.get("/api/sleep").json()["rooms"]] == ["den"]

    assert admin_client.delete("/api/sleep/rooms/den").status_code == 200
    assert admin_client.get("/api/sleep/rooms/den").json()["config"] is None
    assert admin_client.delete("/api/sleep/rooms/den").status_code == 404


def test_a_rooms_settings_are_checked(admin_client: AdminClient) -> None:
    _room(admin_client)
    assert admin_client.put("/api/sleep/rooms/nowhere", json=BEDROOM).status_code == 404
    assert admin_client.get("/api/sleep/rooms/nowhere").status_code == 404
    bad_entity = {**BEDROOM, "light_entities": ["den lamp"]}
    assert admin_client.put("/api/sleep/rooms/den", json=bad_entity).status_code == 422
    bad_time = {**BEDROOM, "night_window": {"start": "9pm", "end": "08:00"}}
    assert admin_client.put("/api/sleep/rooms/den", json=bad_time).status_code == 422


def test_leave_cameras_default_to_the_other_rooms_cameras(admin_client: AdminClient) -> None:
    _room(admin_client)
    admin_client.put("/api/rooms/hall", json={"id": "hall", "name": "Hall",
                                              "occupancy_sources": [], "cameras": ["hall_cam"]})
    admin_client.put("/api/rooms/den", json={"id": "den", "name": "Den", "occupancy_sources": [],
                                             "cameras": ["den_cam"]})
    body = admin_client.put("/api/sleep/rooms/den", json={**BEDROOM, "leave_cameras": []}).json()
    assert body["leave_cameras"] == ["hall_cam"]


def test_the_tablet_seeing_someone_occupies_the_room_and_the_hall_camera_clears_it(
    admin_client: AdminClient,
) -> None:
    _room(admin_client)
    token = _panel(admin_client)
    admin_client.put("/api/panels/nightstand/android/presence", json={"enabled": True})
    admin_client.put("/api/sleep/rooms/den", json=BEDROOM)
    _report(admin_client, token, **ANDROID, presence={"people": 1, "dogs": 1, "light": 0.02})
    room = _retained(admin_client, "sleep:den")
    assert room["homeframe/sleep/den/occupied/state"] == "ON"
    attributes = json.loads(room["homeframe/sleep/den/occupied/attributes"])
    assert attributes["reason"] == "Tablet sees 1 person"
    assert room["homeframe/sleep/den/sleep/state"] in ("awake", "in_bed")
    sleep_attributes = json.loads(room["homeframe/sleep/den/sleep/attributes"])
    assert set(sleep_attributes) == {"reasons", "since", "confidence"}

    _report(admin_client, token, **ANDROID, presence={"people": 0, "dogs": 1, "light": 0.02})
    sleep_of(admin_client.raw.app.state.ctx).on_message("frigate/events", json.dumps({
        "type": "new", "after": {"label": "person", "camera": "hall_cam", "id": "1.0-a"},
    }))
    room = _retained(admin_client, "sleep:den")
    assert room["homeframe/sleep/den/occupied/state"] == "OFF"
    assert room["homeframe/sleep/den/sleep/state"] == "empty"

    # Gone from Home Assistant with its settings.
    admin_client.delete("/api/sleep/rooms/den")
    assert _retained(admin_client, "sleep:den") == {}


def test_only_a_person_appearing_is_a_leave_event() -> None:
    def event(kind="new", label="person", **after) -> str:
        return json.dumps({"type": kind, "after": {"label": label, "camera": "hall_cam", **after}})

    assert parse_person_event("frigate/events", event(), "frigate") == "hall_cam"
    assert parse_person_event("frigate/events", event(kind="update"), "frigate") is None
    assert parse_person_event("frigate/events", event(label="dog"), "frigate") is None
    assert parse_person_event("frigate/events", event(false_positive=True), "frigate") is None
    assert parse_person_event("other/events", event(), "frigate") is None
    assert parse_person_event("frigate/events", "not json", "frigate") is None
