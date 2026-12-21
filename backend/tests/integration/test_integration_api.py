"""The Home Assistant integration's API and its machine tokens (api/integration.py).

What it must hold to: a token is made and revoked by an admin, shown once,
stored only as a digest, good for the integration API and nothing else; and
every call lands in the code path the Home Assistant events already use.
"""

from __future__ import annotations

import json

import pytest

from homeframe.tv import pubsub
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


@pytest.fixture
def tv_sent(monkeypatch):
    sent: list[tuple[dict, list[str] | None]] = []

    async def broadcast(message, rooms=None):
        sent.append((message, rooms))
        return []

    monkeypatch.setattr(pubsub.hub, "broadcast", broadcast)
    return sent


def _token(admin: AdminClient, name: str = "Home Assistant") -> tuple[str, str]:
    made = admin.post("/api/integration/tokens", json={"name": name})
    assert made.status_code == 201, made.text
    body = made.json()
    return body["id"], body["token"]


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _wall(admin: AdminClient, app, panel_id: str, room: str) -> list[dict]:
    if not admin.get("/api/dashboards").json()["dashboards"]:
        admin.put("/api/dashboards/kitchen-window", json=window_board("kitchen-window"))
        admin.post("/api/dashboards/kitchen-window/publish", params={"force": True})
    created = admin.post("/api/panels", json={
        "id": panel_id, "name": panel_id.title(), "room_id": room, "dashboard_id": "kitchen-window",
    })
    assert created.status_code == 201, created.text
    seen: list[dict] = []
    app.state.ctx.directives.subscribe(panel_id, seen.append, kind="browser")
    return seen


# --- tokens -----------------------------------------------------------------------


def test_a_token_is_shown_once_and_stored_only_as_a_digest(admin_client, app, settings) -> None:
    token_id, token = _token(admin_client)
    assert token.startswith("hfm_") and len(token) > 40

    listed = admin_client.get("/api/integration/tokens").json()["tokens"]
    assert [t["name"] for t in listed] == ["Home Assistant"]
    assert "token" not in listed[0] and "token_hash" not in listed[0]

    on_disk = (settings.store_dir / "api_tokens" / f"{token_id}.json").read_text()
    assert token not in on_disk
    assert json.loads(on_disk)["token_hash"].startswith("sha256$")


def test_making_and_revoking_are_audited_and_a_revoked_token_stops_working(
    admin_client, app
) -> None:
    token_id, token = _token(admin_client)
    info = admin_client.raw.get("/api/integration/v1/info", headers=_bearer(token))
    assert info.status_code == 200

    assert admin_client.delete(f"/api/integration/tokens/{token_id}").status_code == 200
    assert admin_client.delete(f"/api/integration/tokens/{token_id}").status_code == 404
    with without_session(admin_client) as anon:
        assert anon.get("/api/integration/v1/info", headers=_bearer(token)).status_code == 401

    actions = [entry["action"] for entry in app.state.ctx.audit.tail(20)]
    assert "api_token.create" in actions and "api_token.revoke" in actions
    assert "api_token.refused" in actions
    # The trail says a token was made, never what it was.
    assert token not in json.dumps(app.state.ctx.audit.tail(20))


def test_only_an_admin_manages_tokens(admin_client) -> None:
    with without_session(admin_client) as anon:
        assert anon.get("/api/integration/tokens").status_code in (401, 403)
        assert anon.post("/api/integration/tokens", json={"name": "x"}).status_code in (401, 403)


def test_a_token_opens_the_integration_api_and_nothing_else(admin_client) -> None:
    _, token = _token(admin_client)
    with without_session(admin_client) as anon:
        assert anon.get("/api/integration/v1/screens", headers=_bearer(token)).status_code == 200
        # Not the admin, not the token list, not the alert rules.
        assert anon.get("/api/integration/tokens", headers=_bearer(token)).status_code in (401, 403)
        assert anon.get("/api/alerts", headers=_bearer(token)).status_code in (401, 403)
        assert anon.get("/api/panels", headers=_bearer(token)).status_code in (401, 403)


def test_no_token_a_wrong_token_or_another_scheme_is_refused(admin_client) -> None:
    _, token = _token(admin_client)
    with without_session(admin_client) as anon:
        assert anon.get("/api/integration/v1/info").status_code == 401
        assert anon.get("/api/integration/v1/info", headers=_bearer("hfm_nope")).status_code == 401
        assert anon.get(
            "/api/integration/v1/info", headers={"Authorization": f"Basic {token}"}
        ).status_code == 401


def test_a_storm_of_bad_tokens_is_slowed_not_logged_forever(admin_client, app) -> None:
    with without_session(admin_client) as anon:
        codes = [
            anon.get("/api/integration/v1/info", headers=_bearer("hfm_junk")).status_code
            for _ in range(25)
        ]
    assert codes[:20] == [401] * 20 and set(codes[20:]) == {429}
    refused = [e for e in app.state.ctx.audit.tail(100) if e["action"] == "api_token.refused"]
    assert len(refused) == 20


# --- info and screens -----------------------------------------------------------


def test_info_names_the_server_with_an_id_that_lasts(admin_client) -> None:
    _, token = _token(admin_client)
    first = admin_client.raw.get("/api/integration/v1/info", headers=_bearer(token)).json()
    again = admin_client.raw.get("/api/integration/v1/info", headers=_bearer(token)).json()
    assert first["name"] == "Homeframe" and first["api"] == 1 and first["version"]
    assert first["unique_id"] == again["unique_id"] and len(first["unique_id"]) == 32
    assert first["mqtt_entities"] is False


def test_screens_lists_walls_and_tvs_with_their_rooms(admin_client, app, tv_sent) -> None:
    _wall(admin_client, app, "kitchen", "kitchen")
    from homeframe.tv import store as tv_store

    tv_store.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "lounge-tv", "living_room", "Living Room TV", "x", "{}", 0,
    )
    _, token = _token(admin_client)
    body = admin_client.raw.get("/api/integration/v1/screens", headers=_bearer(token)).json()
    by_id = {s["id"]: s for s in body["screens"]}
    assert by_id["kitchen"]["kind"] == "wall" and by_id["kitchen"]["room"] == "kitchen"
    assert by_id["tv:lounge-tv"]["kind"] == "tv" and by_id["tv:lounge-tv"]["online"] is False
    assert by_id["tv:lounge-tv"]["mqtt"] is False
    assert {"online", "screen", "name", "room_name"} <= set(by_id["kitchen"])
    # The official warnings Homeframe reads itself, for the integration's sensors (#240).
    assert body["weather_alerts"] == []


def test_screens_carries_a_tablets_own_sensors(admin_client, app, tv_sent) -> None:
    """Battery, charging, the room's light and motion, as the app reported
    them (#85): only for a tablet running the app, only what it has said."""
    _wall(admin_client, app, "kitchen", "kitchen")
    assert admin_client.post("/api/panels", json={"id": "hall", "name": "Hall"}).status_code == 201
    panel_token = admin_client.post("/api/panels/hall/token").json()["token"]
    _, token = _token(admin_client)

    def report(**body) -> None:
        with without_session(admin_client) as anon:
            sent = anon.post(
                "/api/agent/report", headers={"X-Panel-Token": panel_token},
                json={"platform": "android", "screen_state": "on",
                      "agent_version": "0.3.0", **body},
            )
        assert sent.status_code == 200, sent.text

    def sensors(screen_id: str):
        body = admin_client.raw.get("/api/integration/v1/screens", headers=_bearer(token)).json()
        return {s["id"]: s for s in body["screens"]}[screen_id]["sensors"]

    report(battery=83, plugged=True)
    assert sensors("hall") == {"battery": 83, "plugged": True}
    assert sensors("kitchen") is None

    report(battery=82, plugged=True, charging=False, battery_temp_c=31.5, light_lux=141.6,
           motion=True, motion_source="face_wake")
    assert sensors("hall") == {
        "battery": 82, "plugged": True, "charging": False, "battery_temperature": 31.5,
        "illuminance": 142, "motion": True,
    }
    # The app's own word on motion, between reports, is the newer one.
    with without_session(admin_client) as anon:
        anon.post("/api/agent/motion", headers={"X-Panel-Token": panel_token},
                  json={"motion": False, "source": "face_wake"})
    assert sensors("hall")["motion"] is False
    # The proximity sensor, once the app has said what it reads (#112).
    assert "proximity" not in sensors("hall")
    with without_session(admin_client) as anon:
        response = anon.post("/api/agent/proximity", headers={"X-Panel-Token": panel_token},
                             json={"near": True})
    assert response.status_code == 200
    assert sensors("hall")["proximity"] is True
    # When motion last began, for the integration's motion event (#247): not
    # for motion that was already on when the server first heard of it.
    assert "motion_started" not in sensors("hall")
    with without_session(admin_client) as anon:
        anon.post("/api/agent/motion", headers={"X-Panel-Token": panel_token},
                  json={"motion": True, "source": "face_wake"})
    first = sensors("hall")["motion_started"]
    assert first.startswith("20") and sensors("hall")["motion"] is True
    # Said again while it goes on: the same motion, the same time.
    with without_session(admin_client) as anon:
        anon.post("/api/agent/motion", headers={"X-Panel-Token": panel_token},
                  json={"motion": True, "source": "face_wake"})
    assert sensors("hall")["motion_started"] == first
    # Chatter from the proximity sensor is taken without complaint (#247).
    with without_session(admin_client) as anon:
        for index in range(20):
            response = anon.post("/api/agent/proximity", headers={"X-Panel-Token": panel_token},
                                 json={"near": index % 2 == 0})
            assert response.status_code == 200
    assert sensors("hall")["proximity"] is False


# --- alert --------------------------------------------------------------------------


def test_an_alert_is_the_house_alert_event_on_the_walls_and_a_chip_on_the_tvs(
    admin_client, app, tv_sent
) -> None:
    _, token = _token(admin_client)
    ctx = app.state.ctx
    raised = admin_client.raw.post("/api/integration/v1/alert", headers=_bearer(token), json={
        "key": "washer", "title": "Washer is done", "message": "Move it", "severity": "info",
        "kind": "laundry", "rooms": ["kitchen"], "seconds": 600,
        "actions": [{"label": "Snooze", "service": "script.snooze", "data": {"room": "tv"}}],
    })
    assert raised.status_code == 200, raised.text
    assert raised.json()["active"] is True

    wire = ctx.house.wire()
    assert wire[0]["rule_id"] == "house:washer" and wire[0]["rooms"] == ["kitchen"]
    assert wire[0]["text"] == "Washer is done — Move it"
    message, rooms = tv_sent[-1]
    assert message["action"] == "show_alert" and rooms == ["kitchen"]
    assert message["data"]["key"] == "washer" and message["data"]["seconds"] == 600
    assert message["data"]["actions"][0]["service"] == "script.snooze"

    cleared = admin_client.raw.post("/api/integration/v1/alert", headers=_bearer(token),
                                    json={"key": "washer", "clear": True})
    assert cleared.json()["active"] is False
    assert ctx.house.wire() == []
    assert tv_sent[-1][0]["action"] == "clear_alert"


def test_an_alert_with_a_bad_severity_is_refused(admin_client, tv_sent) -> None:
    _, token = _token(admin_client)
    bad = admin_client.raw.post("/api/integration/v1/alert", headers=_bearer(token),
                                json={"key": "x", "severity": "loud"})
    assert bad.status_code == 422


# --- display ----------------------------------------------------------------------


def test_show_camera_reaches_the_walls_in_the_room_and_the_tvs(admin_client, app, tv_sent) -> None:
    kitchen = _wall(admin_client, app, "kitchen", "kitchen")
    office = _wall(admin_client, app, "desk", "office")
    _, token = _token(admin_client)
    out = admin_client.raw.post("/api/integration/v1/display", headers=_bearer(token), json={
        "what": "camera", "camera": "front_door", "rooms": ["kitchen"], "seconds": 30,
    })
    assert out.status_code == 200, out.text
    assert out.json()["walls"] == ["kitchen"]
    assert [d for d in kitchen if d.get("type") == "popup_widget"]
    assert not [d for d in office if d.get("type") == "popup_widget"]
    message, rooms = tv_sent[-1]
    assert message["action"] == "show_camera" and message["data"]["camera"] == "front_door"
    assert rooms == ["kitchen"]


def test_display_can_name_one_screen_and_switch_its_page(admin_client, app, tv_sent) -> None:
    kitchen = _wall(admin_client, app, "kitchen", "kitchen")
    other = _wall(admin_client, app, "kitchen-2", "kitchen")
    _, token = _token(admin_client)
    out = admin_client.raw.post("/api/integration/v1/display", headers=_bearer(token), json={
        "what": "page", "page": "cameras", "screens": ["kitchen"],
    })
    assert out.json()["walls"] == ["kitchen"]
    assert [d for d in kitchen if d.get("type") == "switch_page"][-1]["page_id"] == "cameras"
    assert not [d for d in other if d.get("type") == "switch_page"]
    # A wall's id named no TV: the TVs were not told anything.
    assert tv_sent == []


def test_a_wall_and_a_tv_named_alike_are_told_apart(admin_client, app, tv_sent) -> None:
    bedroom = _wall(admin_client, app, "bedroom", "bedroom")
    from homeframe.tv import store as tv_store

    tv_store.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "bedroom", "bedroom", "Bedroom", "x", "{}", 0,
    )
    _, token = _token(admin_client)
    listed = admin_client.raw.get("/api/integration/v1/screens", headers=_bearer(token)).json()
    ids = [s["id"] for s in listed["screens"]]
    assert ids.count("bedroom") == 1 and "tv:bedroom" in ids

    to_tv = admin_client.raw.post("/api/integration/v1/display", headers=_bearer(token), json={
        "what": "camera", "camera": "front_door", "screens": ["tv:bedroom"],
    }).json()
    assert to_tv["walls"] == [] and not [d for d in bedroom if d.get("type") == "popup_widget"]
    assert tv_sent[-1][1] == ["bedroom"]

    tv_sent.clear()
    to_wall = admin_client.raw.post("/api/integration/v1/display", headers=_bearer(token), json={
        "what": "camera", "camera": "front_door", "screens": ["bedroom"],
    }).json()
    assert to_wall["walls"] == ["bedroom"] and tv_sent == []


def test_a_camera_display_without_a_camera_is_refused(admin_client, tv_sent) -> None:
    _, token = _token(admin_client)
    out = admin_client.raw.post("/api/integration/v1/display", headers=_bearer(token),
                                json={"what": "camera"})
    assert out.status_code == 422


# --- announce and note ------------------------------------------------------------


def test_announce_is_the_same_card_the_admin_sends(admin_client, app, tv_sent) -> None:
    kitchen = _wall(admin_client, app, "kitchen", "kitchen")
    _, token = _token(admin_client)
    out = admin_client.raw.post("/api/integration/v1/announce", headers=_bearer(token), json={
        "message": "Dinner is ready", "seconds": 45,
    })
    assert out.status_code == 200, out.text
    assert out.json()["walls"] == ["kitchen"]
    toast = [d for d in kitchen if d.get("type") == "toast"][-1]
    assert (toast["message"], toast["seconds"]) == ("Dinner is ready", 45)
    assert tv_sent[-1][0]["action"] == "announce"


def test_a_note_reaches_the_walls_in_its_rooms(admin_client, app, tv_sent) -> None:
    kitchen = _wall(admin_client, app, "kitchen", "kitchen")
    _, token = _token(admin_client)
    out = admin_client.raw.post("/api/integration/v1/note", headers=_bearer(token), json={
        "text": "Pick up milk", "rooms": ["kitchen"], "hours": 2,
    })
    assert out.status_code == 200, out.text
    notes = [d for d in kitchen if d.get("type") == "notes"][-1]["notes"]
    assert [n["text"] for n in notes] == ["Pick up milk"]


# --- TV commands and activity --------------------------------------------------------


def test_a_tv_command_reaches_the_tvs_named_and_others_are_refused(admin_client, tv_sent) -> None:
    from homeframe.tv import store as tv_store

    tv_store.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "den-tv", "den", "Den TV", "x", "{}", 0,
    )
    _, token = _token(admin_client)
    sent = admin_client.raw.post("/api/integration/v1/tv_command", headers=_bearer(token), json={
        "command": "show_night", "data": {"minutes": 30}, "rooms": ["den"],
    })
    assert sent.status_code == 200, sent.text
    message, targets = tv_sent[-1]
    assert (message["action"], message["data"], targets) == ("show_night", {"minutes": 30}, ["den"])

    by_screen = admin_client.raw.post("/api/integration/v1/tv_command", headers=_bearer(token),
                                      json={"command": "next_wallpaper", "screens": ["tv:den-tv"]})
    assert by_screen.status_code == 200 and tv_sent[-1][1] == ["den-tv"]

    refused = admin_client.raw.post("/api/integration/v1/tv_command", headers=_bearer(token),
                                    json={"command": "restart_app"})
    assert refused.status_code == 422


def test_screens_carries_each_tvs_activity(admin_client, tv_sent, monkeypatch) -> None:
    from homeframe.tv import activity
    from homeframe.tv import store as tv_store

    tv_store.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "den-tv", "den", "Den TV", "x", "{}", 0,
    )
    monkeypatch.setattr(activity, "latest", {"den-tv": {"state": "playing", "title": "Dune",
                                                        "updated": 1.0}})
    _, token = _token(admin_client)
    body = admin_client.raw.get("/api/integration/v1/screens", headers=_bearer(token)).json()
    tv = {s["id"]: s for s in body["screens"]}["tv:den-tv"]
    assert tv["activity"] == {"state": "playing", "title": "Dune"}


# --- the house's hooks (ha/hooks.py) -----------------------------------------------------


def test_the_houses_hooks_are_set_by_an_admin_and_reach_the_tvs(admin_client, tv_sent) -> None:
    got = admin_client.get("/api/setup/ha-hooks")
    assert got.status_code == 200
    assert got.json()["scripts"] == {}
    assert {"tv_action", "alert_dismissed"} <= {h["id"] for h in got.json()["hooks"]}

    saved = admin_client.put("/api/setup/ha-hooks", json={"scripts": {"tv_listen": "script.ask"}})
    assert saved.status_code == 200, saved.text
    assert saved.json()["scripts"] == {"tv_listen": "script.ask"}

    bad = admin_client.put("/api/setup/ha-hooks", json={"scripts": {"tv_listen": "light.x"}})
    assert bad.status_code == 422


def test_music_volume_steps_the_session_and_is_a_no_op_when_it_is_off(admin_client, app) -> None:
    calls: list[tuple] = []

    class Mode:
        active = False

        def state(self):
            return {"active": self.active, "volume": 30, "rooms": [
                {"id": "den", "in": True, "volume": 20},
                {"id": "study", "in": False, "volume": 50},
            ]}

        async def volume(self, level, room=None):
            calls.append((level, room))

    mode = Mode()
    app.state.ctx._music_mode = mode
    _, token = _token(admin_client)

    def post(body):
        return admin_client.raw.post(
            "/api/integration/v1/music_volume", headers=_bearer(token), json=body
        )

    off = post({"direction": "up"})
    assert off.status_code == 200 and off.json()["changed"] is False and calls == []
    mode.active = True
    home = post({"direction": "up"})
    assert home.json() == {"ok": True, "changed": True, "scope": "home", "level": 33}
    room = post({"scope": "room", "room": "den", "direction": "down", "step": 2})
    assert room.json()["level"] == 18
    assert calls == [(33, None), (18, "den")]
    out = post({"scope": "room", "room": "study", "direction": "up"})
    assert out.json()["changed"] is False and len(calls) == 2
    assert post({"scope": "room", "direction": "up"}).status_code == 422
    anon = admin_client.raw.post("/api/integration/v1/music_volume", json={"direction": "up"})
    assert anon.status_code == 401


def test_music_volume_shows_its_chip_on_the_pressing_rooms_tv(admin_client, app, tv_sent) -> None:
    class Mode:
        def state(self):
            return {"active": True, "volume": 30, "rooms": []}

        async def volume(self, level, room=None):
            pass

    app.state.ctx._music_mode = Mode()
    _, token = _token(admin_client)
    reply = admin_client.raw.post("/api/integration/v1/music_volume", headers=_bearer(token),
                                  json={"direction": "up", "from_room": "living_room"})
    assert reply.json()["level"] == 33
    message, targets = tv_sent[-1]
    assert message["action"] == "show_alert" and targets == ["living_room"]
    assert message["data"]["title"] == "Whole home · music  33%"
    assert message["data"]["key"] == "volume" and message["data"]["kind"] == "music"


def test_music_transport_skips_in_music_mode_only(admin_client, app) -> None:
    calls: list[str] = []

    class Mode:
        active = False

        def state(self):
            return {"active": self.active}

        async def transport(self, action, position=None):
            calls.append(action)

    mode = Mode()
    app.state.ctx._music_mode = mode
    _, token = _token(admin_client)

    def post(body):
        return admin_client.raw.post(
            "/api/integration/v1/music_transport", headers=_bearer(token), json=body
        )

    assert post({"action": "next"}).json()["changed"] is False and calls == []
    mode.active = True
    assert post({"action": "next"}).json()["changed"] is True
    assert post({"action": "previous"}).status_code == 200
    assert calls == ["next", "previous"]
    assert post({"action": "seek"}).status_code == 422
