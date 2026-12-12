"""The TVs, folded in from the Homeframe hub (homeframe/tv).

The hub's own suite, ported: the TV port never exposes admin routes, tokens
gate everything, and what a TV sees on the wire is what the hub sent. Plus
what the move added: the admin side sits behind Homeframe's login, the main
listener carries no TV routes, and the morning check-in reads the panels from
the registry.
"""

from __future__ import annotations

import asyncio
import io
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from homeframe.tv import health, server, tv_api
from homeframe.tv import store as tv_store
from tests.conftest import without_session


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()
    return tmp_path / "tv"


@pytest.fixture
def tv() -> TestClient:
    return TestClient(server.create_tv_app())


def _png(w=4000, h=2250) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (w, h), (30, 60, 90)).save(b, "PNG")
    return b.getvalue()


def _new_tv(admin_client, tv_id: str, room: str | None = None) -> str:
    r = admin_client.post(
        "/api/tv-hub/tvs", json={"id": tv_id, "room": room or tv_id, "name": tv_id.title()}
    )
    assert r.status_code == 200, r.text
    return r.json()["token"]


# --- the two listeners --------------------------------------------------------


def test_tv_port_has_no_admin_routes(tv) -> None:
    assert tv.get("/api/tv-hub/tvs").status_code == 404
    assert tv.post("/api/tv-hub/tvs", json={"id": "x", "room": "x", "name": "x"}).status_code == 404
    assert tv.get("/api/panels").status_code == 404


def test_the_main_listener_carries_no_tv_routes(admin_client) -> None:
    """The TVs' surface lives on their port only."""
    assert admin_client.get("/api/tv/config").status_code == 404
    assert admin_client.post("/api/bridge/command", json={"action": "go_home"}).status_code in (
        404,
        405,
    )


def test_the_tv_admin_needs_a_homeframe_admin(admin_client) -> None:
    with without_session(admin_client) as anonymous:
        assert anonymous.get("/api/tv-hub/tvs").status_code == 401
    assert admin_client.get("/api/tv-hub/tvs").status_code == 200


def test_tv_endpoints_need_token(tv) -> None:
    assert tv.get("/api/tv/config").status_code == 401
    assert tv.get("/api/tv/config", headers={"x-device-token": "nope"}).status_code == 401


# --- the hub's behavior, unchanged ----------------------------------------------


def test_create_tv_config_and_socket(admin_client, tv) -> None:
    token = _new_tv(admin_client, "office")
    cfg = tv.get("/api/tv/config", headers={"x-device-token": token}).json()
    assert cfg["config"]["layout"] == "frame" and cfg["tv"]["room"] == "office"
    # No Home Assistant in this test: the room's bits start empty for the editor.
    assert cfg["config"]["quick_controls"] == []
    with tv.websocket_connect(f"/api/tv/ws?token={token}") as ws:
        first = ws.receive_json()
        assert first["type"] == "config"
        ws.send_json(
            {"type": "heartbeat", "ip": "192.0.2.189", "version": "0.1", "home_visible": True,
             "awake": False}
        )
        r = admin_client.put(
            "/api/tv-hub/tvs/office/config", json={"layout": "panel", "theme": "warm"}
        )
        assert r.json()["pushed"] is True
        pushed = ws.receive_json()
        assert pushed["config"]["layout"] == "panel"
        r = admin_client.post(
            "/api/tv-hub/tvs/office/command",
            json={"action": "show_message", "data": {"title": "Hi"}},
        )
        assert r.json()["sent"] == ["office"]
        assert ws.receive_json()["action"] == "show_message"
    t = admin_client.get("/api/tv-hub/tvs/office").json()
    assert t["last_ip"] == "192.0.2.189" and t["state"]["home_visible"] is True
    assert t["state"]["awake"] is False, "the box's own screen state is kept"


def test_a_tv_heartbeat_keeps_its_restarts(admin_client, tv) -> None:
    """#213: the totals and the last restart are kept in the panels' shape, and a
    total that grew is one `restart` in the TV's history."""
    from homeframe.tv import health

    token = _new_tv(admin_client, "office")
    beat = {"type": "heartbeat", "version": "0.1", "restarts": {"app": 4, "nonsense": 9},
            "last_restart": {"kind": "app", "reason": "after updated", "at": 1_780_000_000}}
    with tv.websocket_connect(f"/api/tv/ws?token={token}") as ws:
        ws.receive_json()
        ws.send_json(beat)
        ws.send_json(beat)
        again = {"kind": "app", "reason": "after crash", "at": 1_780_000_900}
        ws.send_json({**beat, "restarts": {"app": 5}, "last_restart": again})
    state = admin_client.get("/api/tv-hub/tvs/office").json()["state"]
    assert state["restarts"] == {"app": 5}
    assert state["last_restart"] == {"kind": "app", "reason": "after crash", "at": 1_780_000_900}
    said = [e["detail"] for e in health.events("office", 0) if e["kind"] == "restart"]
    assert said == ["after crash"], "the first totals are not news; the one that grew is"


def test_a_tv_that_was_updated_or_asked_to_restart_did_not_restart_itself(admin_client, tv) -> None:
    """#213: the app counts every start of its process. One after an update (its
    own reason, or a version that changed) or after Homeframe asked is kept apart:
    `asked_restart` in the history, never `restart`."""
    from homeframe.core import asked_restarts
    from homeframe.tv import health

    token = _new_tv(admin_client, "office")
    beat = {"type": "heartbeat", "version": "0.1", "restarts": {"app": 1}}

    def last(reason: str) -> dict:
        return {"kind": "app", "reason": reason, "at": 1_780_000_000}

    with tv.websocket_connect(f"/api/tv/ws?token={token}") as ws:
        ws.receive_json()
        ws.send_json(beat)
        # Its own reason says so.
        ws.send_json({**beat, "restarts": {"app": 2}, "last_restart": last("after updated")})
        # Another version: updated, whatever the reason reads.
        ws.send_json({**beat, "version": "0.2", "restarts": {"app": 3},
                      "last_restart": last("after signaled")})
        ws.send_json({**beat, "version": "0.2", "restarts": {"app": 3}})
    state = admin_client.get("/api/tv-hub/tvs/office").json()["state"]
    assert state["restarts"] == {"app": 3}
    assert state["restarts_asked"] == {"app": 2} and state["last_restart_asked"] is True
    kinds = [e["kind"] for e in health.events("office", 0)]
    assert kinds.count("asked_restart") == 2 and "restart" not in kinds

    # Device health's Restart leaves the marker; the app coming back is that.
    asked_restarts.reset()
    asked_restarts.ask("tv", "office", "restart")
    with tv.websocket_connect(f"/api/tv/ws?token={token}") as ws:
        ws.receive_json()
        ws.send_json({**beat, "version": "0.2", "restarts": {"app": 4},
                      "last_restart": last("after signaled")})
    # The window over (the connection closed first, so the beat above was read).
    asked_restarts.reset()
    with tv.websocket_connect(f"/api/tv/ws?token={token}") as ws:
        ws.receive_json()
        ws.send_json({**beat, "version": "0.2", "restarts": {"app": 5},
                      "last_restart": last("after crash")})
    state = admin_client.get("/api/tv-hub/tvs/office").json()["state"]
    assert state["restarts_asked"] == {"app": 3} and state["last_restart_asked"] is False
    said = [e["detail"] for e in health.events("office", 0) if e["kind"] == "restart"]
    assert said == ["after crash"]


def test_a_tv_follows_its_screens_language(admin_client, tv) -> None:
    """#95: a TV's own language ("Language on this screen"), else the house's,
    with the units that language gives, is sent with its config."""
    token = _new_tv(admin_client, "office")
    headers = {"x-device-token": token}
    house = tv.get("/api/tv/config", headers=headers).json()["language"]
    assert house["locale"] == "en-US" and house["own"] is None and house["direction"] == "ltr"
    assert house["weather_units"] == "imperial" and house["hour12"] is True

    r = admin_client.put("/api/tv-hub/tvs/office/config", json={"locale": "ar"})
    assert r.status_code == 200, r.text
    assert r.json()["config"]["locale"] == "ar"
    arabic = tv.get("/api/tv/config", headers=headers).json()["language"]
    assert arabic["locale"] == "ar" and arabic["own"] == "ar" and arabic["direction"] == "rtl"
    assert arabic["weather_units"] == "metric" and arabic["temperature_unit"] == "C"

    admin_client.put("/api/tv-hub/tvs/office/config", json={"locale": "en-gb"})
    british = tv.get("/api/tv/config", headers=headers).json()
    assert british["config"]["locale"] == "en-GB", "kept canonical"
    assert british["language"]["weather_units"] == "metric"
    assert british["language"]["hour12"] is False

    # No catalog: refused, and the TV keeps what it had.
    refused = admin_client.put("/api/tv-hub/tvs/office/config", json={"locale": "xx"})
    assert refused.status_code == 422
    assert tv.get("/api/tv/config", headers=headers).json()["config"]["locale"] == "en-GB"

    # Empty: the house's again.
    admin_client.put("/api/tv-hub/tvs/office/config", json={"locale": ""})
    again = tv.get("/api/tv/config", headers=headers).json()
    assert again["config"]["locale"] is None and again["language"]["locale"] == "en-US"


def test_a_tv_is_sent_the_houses_new_language_and_units(app, admin_client, tv, monkeypatch) -> None:
    """A TV with no language of its own follows the house's at once, and a unit
    the house chose wins over the one its language gives."""
    # the house the admin saves is the one the TVs read (two apps in this test)
    monkeypatch.setattr(tv_api, "appearance", app.state.ctx.appearance)
    token = _new_tv(admin_client, "office")
    admin_client.put("/api/tv-hub/tvs/office/config", json={"locale": "en-GB"})
    with tv.websocket_connect(f"/api/tv/ws?token={token}") as ws:
        assert ws.receive_json()["type"] == "config"
        look = admin_client.get("/api/appearance").json()
        look.pop("revision", None)
        look["temperature_unit"] = "F"
        r = admin_client.put("/api/appearance", json=look)
        assert r.status_code == 200, r.text
        pushed = ws.receive_json()
        assert pushed["type"] == "config"
        language = pushed["language"]
        assert language["locale"] == "en-GB"
        assert language["weather_units"] == "imperial"
        assert language["units_follow_language"] is False


def test_upload_resizes_and_serves(admin_client, tv) -> None:
    token = _new_tv(admin_client, "garage")
    aid = admin_client.post("/api/tv-hub/albums", json={"name": "Trips"}).json()["id"]
    r = admin_client.post(
        f"/api/tv-hub/albums/{aid}/images", files=[("files", ("a.png", _png(), "image/png"))]
    )
    img = r.json()["saved"][0]
    hd = tv.get(f"/img/u/{img['id']}?size=hd", headers={"x-device-token": token})
    assert hd.status_code == 200 and Image.open(io.BytesIO(hd.content)).width == 1920
    assert tv.get(f"/img/u/{img['id']}").status_code == 401
    admin_client.put(
        "/api/tv-hub/tvs/garage/config", json={"wallpaper": {"albums": [aid], "rotate_minutes": 30}}
    )
    cfg = tv.get("/api/tv/config", headers={"x-device-token": token}).json()
    assert cfg["wallpapers"] == [f"u/{img['id']}"]


def test_bad_command_rejected(admin_client) -> None:
    _new_tv(admin_client, "office")
    assert (
        admin_client.post("/api/tv-hub/tvs/office/command", json={"action": "rm -rf"}).status_code
        == 400
    )


def test_bridge_needs_its_own_token(admin_client, tv) -> None:
    assert tv.post("/api/bridge/command", json={"action": "go_home"}).status_code == 401
    tv_store.db()  # the data dir exists once the store has opened (the move writes this file)
    with open(tv_api.bridge_token_file(), "w") as fh:
        fh.write("bridge-secret")
    ok = tv.post(
        "/api/bridge/command",
        json={"action": "go_home", "room": "office"},
        headers={"x-bridge-token": "bridge-secret"},
    )
    assert ok.status_code == 200
    assert (
        tv.post(
            "/api/bridge/command",
            json={"action": "rm"},
            headers={"x-bridge-token": "bridge-secret"},
        ).status_code
        == 400
    )
    assert tv.post(
        "/api/bridge/note",
        json={"text": "Dinner at 7"},
        headers={"x-bridge-token": "bridge-secret"},
    ).json()["ok"]
    assert admin_client.get("/api/tv-hub/notes").json()[0]["text"] == "Dinner at 7"


def test_tv_can_edit_its_own_layout_and_favorites_only(admin_client, tv) -> None:
    token = _new_tv(admin_client, "bedroom")
    with tv.websocket_connect(f"/api/tv/ws?token={token}") as ws:
        ws.receive_json()
        ws.send_json(
            {
                "type": "config_patch",
                "patch": {
                    "layout": "minimal",
                    "favorites": [{"package": "a.b", "icon": "glyph"}],
                    "screensaver": {"timeout_minutes": 5},
                    "camera_stream_base": "rtsp://evil",
                },
            }
        )
        cfg = ws.receive_json()["config"]
    assert cfg["layout"] == "minimal" and cfg["favorites"][0]["package"] == "a.b"
    # The screensaver is the TV's profile, set in the admin; the TV's own edit is ignored.
    assert (
        cfg["screensaver"]["timeout_minutes"] == 10 and cfg["screensaver"]["interval_seconds"] == 20
    )
    # Server-owned keys are not the TV's to change.
    assert cfg["camera_stream_base"] != "rtsp://evil"


def test_the_store_lives_under_the_tv_data_dir(admin_client, tv_data) -> None:
    """Resolved at call time, so importing the app never pins /data."""
    _new_tv(admin_client, "office")
    assert (tv_data / "hub.db").exists()
    assert tv_store.data_dir() == str(tv_data)


# --- the check-in, through Homeframe ------------------------------------------


def _panel(pid, name, *, online=True):
    return SimpleNamespace(id=pid, name=name, is_online=online)


def test_the_morning_report_names_unwell_panels_from_the_registry(monkeypatch) -> None:
    """Panels ride the TVs' check-in, read from the registry itself rather than
    back out of Home Assistant."""
    said = {"desk": "ok", "bedroom": "safe mode"}
    monkeypatch.setattr(server, "status_text", lambda panel, browser_attached: said[panel.id])
    ctx = SimpleNamespace(
        panels=SimpleNamespace(
            list=lambda: [
                _panel("desk", "Desk panel"),
                _panel("kitchen", "Kitchen panel", online=False),
                _panel("bedroom", "Bedroom panel"),
            ]
        ),
        directives=SimpleNamespace(has_browser=lambda pid: True),
    )
    assert server.panel_problems(ctx) == ["Kitchen panel: offline", "Bedroom panel: safe mode"]


def test_the_checkin_notifies_through_the_bound_home_assistant(admin_client) -> None:
    sent: list[tuple[str, str, str]] = []

    async def state(_entity):
        return None

    async def notify(title, message, notification_id):
        sent.append((title, message, notification_id))

    health.bind(state=state, notify=notify, panels=lambda: ["Kitchen panel: offline"])
    try:
        report = asyncio.run(health.checkin())
        asyncio.run(health.notify(report))
    finally:
        health.bind(state=health._no_state, notify=health._no_notify, panels=list)
    assert report["problems"] == ["Kitchen panel: offline"]
    assert sent and sent[0][0] == "Screens overnight" and sent[0][2] == "homeframe_checkin"
    assert "Kitchen panel: offline" in sent[0][1]


# --- one display bus ------------------------------------------------------------


def test_the_voice_bridge_reaches_panels_in_the_same_room(tv, monkeypatch) -> None:
    """Phase 3: "show the front door" from the voice brain lands on the room's
    panel as well as its TV; TV-only commands stay on the TVs."""
    seen: list[dict] = []
    monkeypatch.setattr(tv_api, "panel_display", lambda request: seen.append(request) or ["desk"])
    tv_store.db()
    with open(tv_api.bridge_token_file(), "w") as fh:
        fh.write("bridge-secret")
    headers = {"x-bridge-token": "bridge-secret"}

    r = tv.post(
        "/api/bridge/command",
        headers=headers,
        json={
            "action": "show_camera",
            "room": "office",
            "data": {"camera": "front_porch", "seconds": 60},
        },
    )
    assert r.json() == {"sent": [], "panels": ["desk"]}
    assert seen[-1] == {"what": "camera", "camera": "front_porch", "seconds": 60, "rooms": "office"}

    tv.post(
        "/api/bridge/command",
        headers=headers,
        json={"action": "announce", "data": {"text": "Dinner", "title": "Kitchen"}},
    )
    assert seen[-1]["what"] == "message" and seen[-1]["message"] == "Dinner"
    assert seen[-1]["rooms"] == "all"

    count = len(seen)
    r = tv.post(
        "/api/bridge/command", headers=headers, json={"action": "go_home", "room": "office"}
    )
    assert r.json()["panels"] == [] and len(seen) == count


def test_adb_presents_the_trusted_key_and_never_a_default_one(tv_data) -> None:
    """2026-10-28: ANDROID_USER_HOME did not steer adb's key; it minted a new
    one under $HOME/.android and two TVs asked to trust a stranger."""
    from homeframe.tv import adb

    env = adb._env()
    assert env["ADB_VENDOR_KEYS"] == str(tv_data / "android" / "adbkey")
    assert env["HOME"] == str(tv_data / "adbhome")
    assert "ANDROID_USER_HOME" not in env or env["ANDROID_USER_HOME"] != str(tv_data / "android")


def test_immich_album_photos_come_from_search_on_immich_3(monkeypatch) -> None:
    """Immich 3 returns an album without its assets; the photos are a search."""
    import httpx

    from homeframe.pictures import library as images

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/albums/alb":
            return httpx.Response(200, json={"id": "alb", "assetCount": 3})
        if request.url.path == "/api/search/metadata":
            page = __import__("json").loads(request.content)["page"]
            items = [{"id": "a1"}, {"id": "a2"}] if page == 1 else [{"id": "a3"}]
            return httpx.Response(
                200, json={"assets": {"items": items, "nextPage": "2" if page == 1 else None}}
            )
        return httpx.Response(404)

    real = httpx.AsyncClient
    monkeypatch.setattr(
        images.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    monkeypatch.setattr(images, "immich_url", lambda: "http://immich")
    monkeypatch.setattr(images, "_immich_key", lambda: "k")
    assert asyncio.run(images.immich_assets("alb")) == ["a1", "a2", "a3"]


# --- a room's TV, from that room's screens (api/tv_remote.py) ------------------


def test_a_screen_reads_its_rooms_tv_and_can_only_press_keys_and_open_its_apps(
    admin_client, monkeypatch
) -> None:
    import json
    import time

    from homeframe.api import tv_remote

    _new_tv(admin_client, "lr", "living_room")
    tv_store.x(
        "update tvs set last_seen = ?, last_ip = '10.0.0.5', state = ?, apps = ? where id = 'lr'",
        time.time(),
        json.dumps({"foreground": "com.plexapp.android", "home_visible": False}),
        json.dumps([{"package": "com.plexapp.android", "label": "Plex"},
                    {"package": "bad;rm -rf /", "label": "Evil"}]),
    )
    shells: list[str] = []

    async def connect(ip, port=5555):
        return f"{ip}:{port}"

    async def shell(target, cmd, timeout=30):
        shells.append(cmd)
        return ""

    monkeypatch.setattr(tv_remote.adb, "connect", connect)
    monkeypatch.setattr(tv_remote.adb, "shell", shell)

    status = admin_client.get("/api/rooms/living_room/tv").json()
    assert status["online"] is True
    assert status["foreground_label"] == "Plex"
    assert [a["package"] for a in status["apps"]] == ["com.plexapp.android"], "unsafe names dropped"
    # Connected is not on: a box asleep keeps its socket.
    assert status["asleep"] is False
    from homeframe.tv import health

    health.log_event("lr", "screen_off")
    assert admin_client.get("/api/rooms/living_room/tv").json()["asleep"] is True
    health.log_event("lr", "screen_on")
    assert admin_client.get("/api/rooms/living_room/tv").json()["asleep"] is False
    # The box's own word wins over the events, which can be lost across an update.
    tv_store.x("update tvs set state = ? where id = 'lr'", json.dumps({"awake": False}))
    assert admin_client.get("/api/rooms/living_room/tv").json()["asleep"] is True

    base = "/api/rooms/living_room/tv"
    assert admin_client.post(f"{base}/key", json={"key": "back"}).status_code == 200
    assert admin_client.post(f"{base}/key", json={"key": "reboot"}).status_code == 400
    plex = "com.plexapp.android"
    assert admin_client.post(f"{base}/launch", json={"package": plex}).status_code == 200
    bad = admin_client.post(f"{base}/launch", json={"package": "bad;rm -rf /"})
    assert bad.status_code == 400
    assert shells == [
        "input keyevent KEYCODE_WAKEUP && input keyevent KEYCODE_BACK",
        f"monkey -p {plex} -c android.intent.category.LEANBACK_LAUNCHER 1",
    ]
    assert admin_client.get("/api/rooms/garage/tv").status_code == 404
    with without_session(admin_client):
        assert admin_client.get("/api/rooms/living_room/tv").status_code == 401


def test_a_tv_is_renamed_and_moved_to_a_room_from_the_house_list(admin_client, app) -> None:
    from homeframe.models.panel import Room
    from homeframe.tv import admin as tv_admin
    from homeframe.tv import tvs

    _new_tv(admin_client, "spare", room="office")
    rooms = app.state.ctx.panels
    rooms.save_room(Room(id="office", name="Office"))
    tv_admin.bind(states=tvs._ha_states, rooms=rooms)
    try:
        assert admin_client.patch("/api/tv-hub/tvs/spare", json={"room": "den"}).status_code == 422
        moved = admin_client.patch(
            "/api/tv-hub/tvs/spare", json={"name": "Spare TV", "room": "office"}
        )
        assert (
            moved.status_code == 200
            and moved.json()["name"] == "Spare TV"
            and moved.json()["room"] == "office"
        )
        assert (
            admin_client.post(
                "/api/tv-hub/tvs", json={"id": "x", "room": "den", "name": "X"}
            ).status_code
            == 422
        )
    finally:
        tv_admin.bind(states=tvs._ha_states, rooms=None)


def test_a_new_tv_can_start_as_a_copy_of_another(admin_client, tv) -> None:
    _new_tv(admin_client, "office")
    assert (
        admin_client.put("/api/tv-hub/tvs/office/config", json={"theme": "warm"}).status_code == 200
    )

    made = admin_client.post(
        "/api/tv-hub/tvs",
        json={"id": "garage", "room": "garage", "name": "Garage", "copy_from": "office"},
    )

    assert made.status_code == 200, made.text
    cfg = admin_client.get("/api/tv-hub/tvs/garage").json()["config"]
    assert cfg["theme"] == "warm"
    assert (
        admin_client.post(
            "/api/tv-hub/tvs",
            json={"id": "attic", "room": "garage", "name": "Attic", "copy_from": "nope"},
        ).status_code
        == 404
    )


def test_a_tv_learns_where_the_server_is_and_how_to_check_a_new_one(
    admin_client, tv, app, monkeypatch
) -> None:
    """A moved server: the TV is told the address while it can still connect,
    and a server it finds on the network must prove the install's secret."""
    import hashlib
    import hmac

    from homeframe.core.discovery import discovery_secret
    from homeframe.tv import tv_api

    # What TvRuntime binds at startup (tv/server.py).
    monkeypatch.setattr(tv_api, "connection", app.state.ctx.tv_connection)
    monkeypatch.setattr(tv_api, "secret_store", app.state.ctx.secrets)
    admin_client.put("/api/tv-hub/connection", json={"lan_url": "http://screens.lan:8520"})
    token = _new_tv(admin_client, "office")
    bundle = tv.get("/api/tv/config", headers={"x-device-token": token}).json()
    secret = discovery_secret(app.state.ctx.secrets)

    assert bundle["hub_url"] == "http://screens.lan:8520"
    assert bundle["discovery_secret"] == secret

    nonce = "ab" * 16
    answer = tv.get(f"/api/tv/identity?nonce={nonce}", headers={"host": "192.0.2.10:8520"}).json()
    expected = hmac.new(
        secret.encode(), f"{nonce}\n192.0.2.10:8520".encode(), hashlib.sha256
    ).hexdigest()
    assert answer == {"proof": expected}
    assert tv.get("/api/tv/identity?nonce=not-hex").status_code == 422


def test_the_house_entities_reach_the_tv_and_unset_roles_come_from_home_assistant(
    admin_client, tv, monkeypatch
) -> None:
    """What the info lines read is config (entities), with HA filling what a TV has not set."""
    from homeframe.tv import defaults

    monkeypatch.setattr(defaults, "_registry", None)
    token = _new_tv(admin_client, "office")
    stored_before = tv_store.q("select config from tvs where id = 'office'")[0]["config"]
    # HA arrives later (or the TV predates the roles): the bundle fills in what it finds
    found = {"people": ["person.ann"], "front_lock": "lock.porch"}
    monkeypatch.setattr(defaults, "found_entities", lambda: found)

    sent = tv.get("/api/tv/config", headers={"x-device-token": token}).json()["config"]["entities"]
    assert (sent["people"], sent["front_lock"], sent["garage_door"]) == (
        ["person.ann"],
        "lock.porch",
        "",
    )
    assert tv_store.q("select config from tvs where id = 'office'")[0]["config"] == stored_before, (
        "sending a config does not rewrite it"
    )

    r = admin_client.put(
        "/api/tv-hub/tvs/office/config",
        json={
            "entities": {
                "people": ["person.bo"],
                "front_lock": "",
            }
        },
    )
    assert r.status_code == 200
    assert r.json()["config"]["entities"]["front_lock"] == "", "cleared stays cleared"
    sent = tv.get("/api/tv/config", headers={"x-device-token": token}).json()["config"]["entities"]
    assert (sent["people"], sent["front_lock"]) == (["person.bo"], "")
    assert admin_client.get("/api/tv-hub/tvs/office").json()["config"]["entities"]["people"] == [
        "person.bo"
    ]
    # the house's hook scripts are the TVs' to run through the server
    monkeypatch.setattr(tv_api, "ha_hooks", lambda: {"tv_action": "script.tv_do"})
    assert tv_api.hook_scripts() == {"tv_do"}


def test_every_tv_is_sent_frigates_addresses_unless_it_has_its_own(
    admin_client, tv, app, monkeypatch
) -> None:
    """The camera grid's snapshots and the alert pop-ups' pictures load from the
    address the TV is sent: worked out from the Frigate connection for every TV,
    not only one made after Frigate was set up."""
    from homeframe.tv import defaults

    # What tv/server.py binds on the server that opens the TVs' port.
    monkeypatch.setattr(defaults, "_frigate_config", app.state.ctx.frigate_config)
    token = _new_tv(admin_client, "office")  # no Frigate yet
    cfg = tv.get("/api/tv/config", headers={"x-device-token": token}).json()["config"]
    assert (cfg["camera_snapshot_base"], cfg["camera_stream_base"]) == ("", "")

    app.state.ctx.frigate_config.save("http://nvr.example:5000")
    cfg = tv.get("/api/tv/config", headers={"x-device-token": token}).json()["config"]
    assert cfg["camera_snapshot_base"] == "http://nvr.example:5000/api"
    assert cfg["camera_stream_base"] == "rtsp://nvr.example:8554"

    r = admin_client.put("/api/tv-hub/tvs/office/config",
                         json={"camera_snapshot_base": "http://cams.example/api"})
    assert r.status_code == 200
    cfg = tv.get("/api/tv/config", headers={"x-device-token": token}).json()["config"]
    assert cfg["camera_snapshot_base"] == "http://cams.example/api", "the TV's own wins"
    assert cfg["camera_stream_base"] == "rtsp://nvr.example:8554"


def test_the_tv_is_sent_the_houses_words_and_what_home_assistant_has(
    admin_client, tv, app, monkeypatch
) -> None:
    """The house's sleep entity and camera names, and the music card's speakers and the room's
    voice assistant from HA until the TV sets its own: none of it is in the TV app."""
    from homeframe.tv import defaults

    monkeypatch.setattr(tv_api, "appearance", app.state.ctx.appearance)
    monkeypatch.setattr(tv_api, "camera_names", lambda: {"porch": "Front door"})
    found = {"music_players": ["media_player.den"], "ma_entry": "ma1", "voice_search": True}
    monkeypatch.setattr(defaults, "found_settings", lambda room: found)
    look = admin_client.get("/api/appearance").json()
    admin_client.put("/api/appearance", json={**look, "sleep_entity": "input_select.house_sleep"})
    token = _new_tv(admin_client, "office")

    cfg = tv.get("/api/tv/config", headers={"x-device-token": token}).json()["config"]
    assert cfg["sleep_entity"] == "input_select.house_sleep"
    assert cfg["camera_names"] == {"porch": "Front door"}
    assert (cfg["music_players"], cfg["ma_entry"], cfg["voice_search"]) == (
        ["media_player.den"], "ma1", True,
    ), "Ask the speaker needs only a voice assistant (the TV asks /api/voice/listen)"
    assert cfg["hooks"] == {}
    monkeypatch.setattr(tv_api, "ha_hooks", lambda: {"tv_listen": "script.ask",
                                                     "alert_dismissed": "script.x"})
    cfg = tv.get("/api/tv/config", headers={"x-device-token": token}).json()["config"]
    assert cfg["voice_search"] is True
    assert cfg["hooks"] == {"tv_listen": "script.ask"}, "only the TVs' own hooks"
    assert cfg["morning_check"] == {"expected": "", "off_after": False}

    r = admin_client.put(
        "/api/tv-hub/tvs/office/config",
        json={"music_players": [], "voice_search": False,
              "morning_check": {"expected": "binary_sensor.school_day", "off_after": True}},
    )
    assert r.status_code == 200
    cfg = tv.get("/api/tv/config", headers={"x-device-token": token}).json()["config"]
    assert (cfg["music_players"], cfg["voice_search"]) == ([], False), "set here: kept"
    assert cfg["morning_check"] == {"expected": "binary_sensor.school_day", "off_after": True}
    editor = admin_client.get("/api/tv-hub/tvs/office").json()["config"]
    assert (editor["music_players"], editor["ma_entry"]) == ([], "ma1")


# --- an alert popup answered from the remote ----------------------------------


def test_a_tv_hears_the_rule_chips_on_hello_and_its_ok_runs_the_remedy_here(
    admin_client, tv, monkeypatch
) -> None:
    """The household's ask: "the front door has been left unlocked" on the TV
    locks from the remote. The hub runs the remedy it sent (never one the TV
    names), and a TV that was away gets the chips it missed."""
    from homeframe.ha.service import ServiceCallResult
    from homeframe.tv.alert_actions import AlertActions

    calls: list[tuple] = []

    async def call(domain, service, *, service_data=None, target=None, caller="", **_):
        calls.append((domain, service, service_data, caller))
        return ServiceCallResult(ok=True)

    chip = {"key": "screens-doors-lock.front_door", "kind": "lock", "title": "Front door",
            "message": "Front door is unlocked", "seconds": 0,
            "actions": [{"label": "Lock", "service": "lock.lock",
                         "data": {"entity_id": "lock.front_door"}, "resolves": True}]}
    ctx = SimpleNamespace(
        services=SimpleNamespace(call=call), house=SimpleNamespace(alerts={}),
        alert_watcher=SimpleNamespace(tv_chips=lambda: [{"action": "show_alert", "data": chip}],
                                      dismissed_on_tv=lambda key, tv_id: True),
    )
    monkeypatch.setattr(tv_api, "alert_actions", AlertActions(ctx))
    token = _new_tv(admin_client, "den")
    with tv.websocket_connect(f"/api/tv/ws?token={token}") as ws:
        assert ws.receive_json()["type"] == "config"
        ws.send_json({"type": "hello", "ip": "192.0.2.10", "version": "0.1"})
        shown = ws.receive_json()
        assert (shown["type"], shown["action"]) == ("command", "show_alert")
        assert shown["data"]["key"] == chip["key"] and shown["data"]["resend"] is True
        ws.send_json(
            {"type": "alert_action", "key": chip["key"], "index": 0, "service": "lock.lock"}
        )
        result = ws.receive_json()
        assert (result["type"], result["key"], result["ok"]) == ("alert_result", chip["key"], True)
        # A button it was never offered is refused, and nothing runs.
        ws.send_json({"type": "alert_action", "key": "made-up", "index": 0})
        assert ws.receive_json()["ok"] is False
        ws.send_json({"type": "alert_dismiss", "key": chip["key"]})
    assert calls == [("lock", "lock", {"entity_id": "lock.front_door"}, "tv:den")]


def test_an_apple_tv_says_what_it_is_in_its_hello(admin_client, tv) -> None:
    """Kept in its state (tv/platform.py), with its system; a TV that says
    nothing is an Android TV."""
    from homeframe.tv import platform as tv_platform

    token = _new_tv(admin_client, "den")
    with tv.websocket_connect(f"/api/tv/ws?token={token}") as ws:
        assert ws.receive_json()["type"] == "config"
        ws.send_json({"type": "hello", "version": "0.1"})
        ws.send_json({"type": "get_config"})
        ws.receive_json()
        row = tv_store.q("select * from tvs where room = ?", "den")[0]
        assert tv_platform.of(row) == "android"
        ws.send_json({"type": "heartbeat", "version": "0.1", "platform": "tvos",
                      "os": "tvOS 26.2", "distribution": "appstore"})
        ws.send_json({"type": "get_config"})
        ws.receive_json()
        row = tv_store.q("select * from tvs where room = ?", "den")[0]
        assert tv_platform.is_apple(row)
        assert json.loads(row["state"])["os"] == "tvOS 26.2"
