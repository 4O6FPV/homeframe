"""The alarm endpoints, end to end through the app, and the tablet agent's side.

The service has its own tests (unit/test_alarms_*.py); these protect the
wiring: every route answers the whole state and refuses what it should, a
panel's new alarm rings on itself, the agent's config and heartbeat carry the
panel's next 48 hours, the device routes answer a ringing alarm, and a panel
that connects is sent the alarms at once.
"""

from __future__ import annotations

import time

import pytest

from homeframe.alarms import schedule
from homeframe.alarms.service import alarms_of
from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from homeframe.models.person import Person
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import lights, window_board

CSRF = "test-csrf-value"


class Clock:
    def __init__(self) -> None:
        self.t = time.time()

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def house(admin_client: AdminClient, app):
    """A bedroom panel with a token, a hall panel, a person, and the service on a fake clock."""
    admin_client.put("/api/dashboards/bedroom", json=window_board(
        "bedroom", name="Bedroom", tiles=lights("light.bed")))
    admin_client.post("/api/dashboards/bedroom/publish")
    created = admin_client.post("/api/panels", json={
        "id": "bedroom", "name": "Bedroom", "dashboard_id": "bedroom"})
    assert created.status_code == 201, created.text
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hall"})
    ctx = app.state.ctx
    ctx.people.save(Person(id="person_alex", entity_id="person.alex"))
    service = alarms_of(ctx)
    clock = Clock()
    service._clock = clock  # noqa: SLF001 - the background tick follows it too
    return admin_client, created.json()["token"], service, clock


def as_panel(raw, token: str) -> dict:
    raw.cookies.set(CSRF_COOKIE_NAME, CSRF)
    return {"X-Panel-Token": token, CSRF_HEADER_NAME: CSRF}


def a_minute_from_now(clock: Clock) -> str:
    zone = schedule.house_zone()
    return schedule.from_ms(int(clock.t * 1000) + 60_000, zone).strftime("%H:%M")


def ring(admin: AdminClient, service, clock: Clock, **fields) -> str:
    """An alarm, rung: set for the next minute, then the clock moved past it."""
    body = admin.post("/api/alarms", json={
        "time": a_minute_from_now(clock), "panels": ["bedroom"], **fields}).json()
    alarm_id = body["alarms"][-1]["id"]
    clock.t += 121
    for _ in range(40):
        rung = admin.get("/api/alarms").json()["ringing"]
        if any(r["alarm_id"] == alarm_id for r in rung):
            return alarm_id
        time.sleep(0.1)
    pytest.fail("the alarm never rang")


# --- the viewer routes ------------------------------------------------------------


def test_create_read_edit_delete(house) -> None:
    admin, _token, _service, _clock = house
    body = admin.post("/api/alarms", json={
        "label": "Work", "time": "06:30", "days": [0, 1, 2, 3, 4], "person": "person_alex",
        "panels": ["bedroom"], "wake": {"lights": ["light.bed"], "lead_minutes": 15}})
    assert body.status_code == 200, body.text
    state = body.json()
    assert state["type"] == "alarms" and isinstance(state["now"], int)
    alarm = state["alarms"][0]
    assert alarm["snooze_minutes"] == 9 and alarm["sound"] == "gentle"
    assert alarm["skip_when_away"] is True and alarm["wake"]["brightness"] == 80
    assert state["upcoming"][0]["alarm_id"] == alarm["id"]
    assert admin.get("/api/alarms").json()["alarms"] == state["alarms"]

    patched = admin.patch(f"/api/alarms/{alarm['id']}", json={
        "sound": "classic", "wake": {"brightness": 40}}).json()
    assert patched["alarms"][0]["sound"] == "classic"
    assert patched["alarms"][0]["wake"]["lights"] == ["light.bed"]
    assert patched["revision"] > state["revision"]

    skipped = admin.post(f"/api/alarms/{alarm['id']}/skip-next").json()
    assert skipped["alarms"][0]["skip_next"] is True

    assert admin.delete(f"/api/alarms/{alarm['id']}").json()["alarms"] == []
    assert admin.delete(f"/api/alarms/{alarm['id']}").status_code == 404
    assert admin.patch(f"/api/alarms/{alarm['id']}", json={"label": "x"}).status_code == 404
    assert admin.post(f"/api/alarms/{alarm['id']}/skip-next").status_code == 404


def test_nonsense_is_refused(house) -> None:
    admin, *_ = house
    ok = {"time": "06:30", "panels": ["bedroom"]}
    for bad in ({"time": "6:30"}, {"days": [9]}, {"snooze_minutes": 31},
                {"sound": "siren"}, {"wake": {"lights": ["switch.fan"]}},
                {"panels": ["nowhere"]}, {"person": "person_nobody"}, {"panels": []}):
        response = admin.post("/api/alarms", json={**ok, **bad})
        assert response.status_code == 422, (bad, response.text)
    alarm_id = admin.post("/api/alarms", json=ok).json()["alarms"][0]["id"]
    assert admin.patch(f"/api/alarms/{alarm_id}", json={"time": "99:00"}).status_code == 422
    assert admin.patch(f"/api/alarms/{alarm_id}", json={"panels": []}).status_code == 422
    assert admin.post(f"/api/alarms/{alarm_id}/explode").status_code == 404


def test_alarms_need_a_screen_or_a_person(house) -> None:
    admin, *_ = house
    with without_session(admin) as anon:
        assert anon.get("/api/alarms").status_code == 401
        assert anon.post("/api/alarms", json={"time": "06:30"}).status_code in (401, 403)


def test_a_panels_new_alarm_rings_on_itself(house) -> None:
    admin, token, _service, _clock = house
    with without_session(admin) as anon:
        body = anon.post("/api/alarms", json={"time": "07:15"}, headers=as_panel(anon, token))
        assert body.status_code == 200, body.text
        assert body.json()["alarms"][0]["panels"] == ["bedroom"]
        assert anon.get("/api/alarms", headers={"X-Panel-Token": token}).status_code == 200


def test_snooze_and_dismiss_only_while_ringing(house) -> None:
    admin, _token, service, clock = house
    quiet = admin.post("/api/alarms", json={"time": "03:00", "panels": ["hall"]}).json()
    quiet_id = quiet["alarms"][0]["id"]
    assert admin.post(f"/api/alarms/{quiet_id}/snooze").status_code == 409
    assert admin.post(f"/api/alarms/{quiet_id}/dismiss").status_code == 409
    assert admin.post("/api/alarms/nope/snooze").status_code == 404

    alarm_id = ring(admin, service, clock, snooze_minutes=5)
    snoozed = admin.post(f"/api/alarms/{alarm_id}/snooze").json()
    entry = next(r for r in snoozed["ringing"] if r["alarm_id"] == alarm_id)
    assert entry["snoozed_until"] == int(clock.t * 1000) + 5 * 60_000
    assert admin.post(f"/api/alarms/{alarm_id}/snooze").status_code == 409
    dismissed = admin.post(f"/api/alarms/{alarm_id}/dismiss").json()
    assert admin.post(f"/api/alarms/{alarm_id}/snooze", json={"at": -5}).status_code == 422
    assert dismissed["ringing"] == []
    # A one-off, answered, is off.
    assert next(a for a in dismissed["alarms"] if a["id"] == alarm_id)["enabled"] is False


def test_the_hooks_are_offered_in_the_admin(admin_client: AdminClient) -> None:
    hooks = {h["id"] for h in admin_client.get("/api/setup/ha-hooks").json()["hooks"]}
    assert {"alarm_ringing", "alarm_dismissed", "wake_routine_started"} <= hooks


# --- the tablet agent ----------------------------------------------------------------


def test_config_and_heartbeat_carry_this_panels_alarms(house) -> None:
    admin, token, _service, _clock = house
    admin.post("/api/alarms", json={"label": "Work", "time": "06:30",
                                    "days": [0, 1, 2, 3, 4, 5, 6], "panels": ["bedroom"]})
    admin.post("/api/alarms", json={"time": "07:00", "panels": ["hall"]})
    with without_session(admin) as anon:
        config = anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()
        report = anon.post("/api/agent/report", json={},
                           headers={"X-Panel-Token": token}).json()
    for block in (config["alarms"], report["alarms"]):
        # The first three are all an app from before #151 reads; the rest is additive.
        assert set(block) == {"revision", "upcoming", "ringing", "zone", "covered_ms", "rules"}
        assert block["covered_ms"] == 48 * schedule.HOUR_MS
        (rule,) = block["rules"]  # the hall's alarm is not this panel's
        assert set(rule) == {"id", "label", "enabled", "time", "days", "once_at", "skip_at",
                             "snooze_minutes", "sound", "sounds", "rise_seconds", "volume"}
        assert (rule["time"], rule["enabled"]) == ("06:30", True)
        assert rule["days"] == [0, 1, 2, 3, 4, 5, 6]
        assert block["ringing"] == []
        assert len(block["upcoming"]) == 2  # a daily alarm, twice in 48 hours
        entry = block["upcoming"][0]
        assert set(entry) == {"id", "at", "label", "snooze_minutes", "sound", "rise_seconds",
                              "volume"}
        assert entry["label"] == "Work" and entry["sound"] == "gentle"
        assert block["upcoming"][1]["at"] - entry["at"] in {
            h * schedule.HOUR_MS for h in (23, 24, 25)}
    assert config["alarms"] == report["alarms"]


def _replies(admin, token) -> tuple[dict, dict]:
    with without_session(admin) as anon:
        config = anon.get("/api/agent/config", headers={"X-Panel-Token": token})
        report = anon.post("/api/agent/report", json={}, headers={"X-Panel-Token": token})
    assert config.status_code == 200 and report.status_code == 200
    return config.json(), report.json()


def test_an_error_building_the_alarms_leaves_the_devices_alarms_alone(house, monkeypatch) -> None:
    """#186: the reply used to carry an empty block then, which a tablet took for
    "you have no alarms". A device keeps what it has for a key that is not there."""
    admin, token, service, _clock = house
    admin.post("/api/alarms", json={"time": "06:30", "days": [0, 1, 2, 3, 4, 5, 6],
                                    "panels": ["bedroom"]})

    def broken(_panel_id):
        raise RuntimeError("no alarms today")

    monkeypatch.setattr(service, "agent_block", broken)
    for reply in _replies(admin, token):
        assert "alarms" not in reply
        assert "sleep_sound" in reply  # the rest of the reply is as ever
    # Mended, the same alarms are served again.
    monkeypatch.undo()
    for reply in _replies(admin, token):
        assert len(reply["alarms"]["upcoming"]) == 2


def test_an_error_reading_the_sleep_sound_does_not_stop_it(house, monkeypatch) -> None:
    admin, token, service, _clock = house

    def broken(_panel_id):
        raise RuntimeError("no rain today")

    monkeypatch.setattr(service.sleep, "device_block", broken)
    for reply in _replies(admin, token):
        assert "sleep_sound" not in reply and "alarms" in reply


def test_a_house_with_no_alarms_still_says_so(house) -> None:
    """Deleting every alarm must clear them on the device: an empty block, not no block."""
    admin, token, _service, _clock = house
    created = admin.post("/api/alarms", json={"time": "06:30", "panels": ["bedroom"]}).json()
    assert len(_replies(admin, token)[0]["alarms"]["upcoming"]) == 1
    assert admin.delete(f"/api/alarms/{created['alarms'][0]['id']}").status_code == 200
    for reply in _replies(admin, token):
        assert (reply["alarms"]["upcoming"], reply["alarms"]["ringing"]) == ([], [])
        assert reply["alarms"]["rules"] == []
        assert reply["sleep_sound"]["playing"] is False


def test_the_device_routes_answer_a_ringing_alarm(house) -> None:
    admin, token, service, clock = house
    alarm_id = ring(admin, service, clock)
    hall = admin.post("/api/alarms", json={"time": "03:00", "panels": ["hall"]}).json()
    hall_id = next(a["id"] for a in hall["alarms"] if a["panels"] == ["hall"])
    headers = {"X-Panel-Token": token}
    with without_session(admin) as anon:
        assert anon.post(f"/api/agent/alarms/{alarm_id}/snooze").status_code == 401
        # Not this panel's alarm: as if it did not exist.
        assert anon.post(f"/api/agent/alarms/{hall_id}/dismiss", headers=headers).status_code == 404
        assert anon.post("/api/agent/alarms/nope/dismiss", headers=headers).status_code == 404
        assert anon.post(f"/api/agent/alarms/{alarm_id}/explode",
                         headers=headers).status_code == 404
        config = anon.get("/api/agent/config", headers=headers).json()
        assert config["alarms"]["ringing"] == [alarm_id]
        # Pressed offline a minute ago, sent now: the snooze runs from the press (#86).
        pressed = int(clock.t * 1000) - 60_000
        snoozed = anon.post(f"/api/agent/alarms/{alarm_id}/snooze", json={"at": pressed},
                            headers=headers)
        assert snoozed.status_code == 200, snoozed.text
        since = next(r for r in service.state()["ringing"] if r["alarm_id"] == alarm_id)["since"]
        assert snoozed.json()["ringing"][0]["snoozed_until"] == max(pressed, since) + 9 * 60_000
        # The snoozed ring is in the tablet's list, at its new time.
        block = anon.post("/api/agent/report", json={}, headers=headers).json()["alarms"]
        assert block["upcoming"][0]["id"] == alarm_id
        assert block["ringing"] == []  # snoozed: the tablet's alarm stops
        assert block["upcoming"][0]["at"] == snoozed.json()["ringing"][0]["snoozed_until"]
        assert anon.post(f"/api/agent/alarms/{alarm_id}/dismiss", headers=headers).json()[
            "ringing"] == []
        again = anon.post(f"/api/agent/alarms/{alarm_id}/dismiss", headers=headers)
        assert again.status_code == 409


def test_a_connecting_panel_is_sent_the_alarms(house) -> None:
    admin, token, _service, _clock = house
    admin.post("/api/alarms", json={"time": "06:30", "panels": ["bedroom"]})
    with without_session(admin) as panel:
        panel.cookies.set("hadash_panel", token)
        with panel.websocket_connect("/ws/panel?dashboard_id=bedroom") as ws:
            for _ in range(10):
                message = ws.receive_json()
                if message.get("type") == "alarms":
                    assert len(message["alarms"]) == 1
                    assert message["upcoming"][0]["panels"] == ["bedroom"]
                    break
            else:
                pytest.fail("no alarms directive on connect")


def test_the_sound_library_lists_serves_and_takes_uploads(house) -> None:
    admin, token, _service, _clock = house
    sounds = admin.get("/api/alarms/sounds").json()["sounds"]
    shipped = {s["id"]: s for s in sounds}
    assert {"birdsong", "gentle", "classic"} <= set(shipped)
    assert shipped["birdsong"]["url"] == "/api/alarms/sounds/birdsong/file"
    # Served to anyone on the network: a Home Assistant speaker fetches it too.
    with without_session(admin) as anon:
        played = anon.get("/api/alarms/sounds/birdsong/file")
        assert played.status_code == 200 and played.content.startswith(b"OggS")
        upload = anon.post("/api/alarms/sounds", files={"file": ("a.mp3", b"ID3....")})
        assert upload.status_code in (401, 403)

    ogg = shipped["chimes"]
    data = admin.get(ogg["url"]).content
    added = admin.post("/api/alarms/sounds", data={"name": "Rain", "kind": "sleep"},
                       files={"file": ("rain.ogg", data, "audio/ogg")})
    assert added.status_code == 200, added.text
    sound = added.json()
    assert sound["id"].startswith("u-") and sound["kind"] == "sleep" and sound["source"] == "upload"
    assert admin.get(sound["url"]).content == data
    # Not what its name says: refused.
    bad = admin.post("/api/alarms/sounds", files={"file": ("x.mp3", b"<html>", "audio/mpeg")})
    assert bad.status_code == 422

    # An alarm that rings with it keeps it from being removed.
    made = admin.post(
        "/api/alarms", json={"time": "06:00", "panels": ["bedroom"], "sound": sound["id"]}
    )
    assert made.status_code == 200, made.text
    assert admin.delete(f"/api/alarms/sounds/{sound['id']}").status_code == 409
    alarm_id = made.json()["alarms"][-1]["id"]
    admin.delete(f"/api/alarms/{alarm_id}")
    assert admin.delete(f"/api/alarms/sounds/{sound['id']}").status_code == 200
    assert admin.get(sound["url"]).status_code == 404


def test_a_screens_new_alarm_starts_from_the_defaults(house) -> None:
    admin, token, _service, _clock = house
    put = admin.put(
        "/api/alarms/defaults", json={"sound": "piano", "rise_seconds": 240, "volume": 55}
    )
    assert put.status_code == 200, put.text
    assert admin.get("/api/alarms/defaults").json()["sound"] == "piano"
    with without_session(admin) as anon:
        made = anon.post("/api/alarms", json={"time": "06:45", "days": [0, 1, 2, 3, 4]},
                         headers=as_panel(anon, token))
        assert made.status_code == 200, made.text
        alarm = made.json()["alarms"][-1]
        assert (alarm["sound"], alarm["rise_seconds"], alarm["volume"]) == ("piano", 240, 55)
        # The defaults are the admin's to set.
        assert anon.put("/api/alarms/defaults", json={"volume": 100},
                        headers=as_panel(anon, token)).status_code in (401, 403)


def test_a_screen_plays_and_stops_its_own_sleep_sound(house) -> None:
    admin, token, _service, _clock = house
    with without_session(admin) as anon:
        headers = as_panel(anon, token)
        played = anon.put(
            "/api/alarms/sleep/bedroom",
            json={"sound": "chimes", "volume": 30, "minutes": 20},
            headers=headers,
        )
        assert played.status_code == 200, played.text
        assert played.json()["playing"] is True and played.json()["volume"] == 30
        # Carried to the tablet in its config.
        config = anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()
        assert config["sleep_sound"]["sound"] == "chimes"
        # Louder while it plays, the sound and its timer kept.
        louder = anon.patch("/api/alarms/sleep/bedroom", json={"volume": 70}, headers=headers)
        assert louder.status_code == 200, louder.text
        assert (louder.json()["volume"], louder.json()["sound"]) == (70, "chimes")
        # Not another screen's.
        other = anon.put("/api/alarms/sleep/hall", json={"sound": "chimes"}, headers=headers)
        assert other.status_code == 403
        assert anon.delete("/api/alarms/sleep/bedroom", headers=headers).json()["playing"] is False
        # Nothing playing: nothing to turn up.
        assert anon.patch(
            "/api/alarms/sleep/bedroom", json={"volume": 50}, headers=headers
        ).status_code == 422
    assert admin.put("/api/alarms/sleep/hall", json={"sound": "chimes"}).status_code == 200
    assert admin.put("/api/alarms/sleep/hall", json={"sound": "kazoo"}).status_code == 422
