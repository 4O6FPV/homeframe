"""Frames: display-only photo screens (core/frames.py, api/frames.py).

What a Frame must hold to: a screen becomes one from the admin or by its
pairing code; it then always shows the built-in frame board, filled from its
own settings; its photos are its own albums or its screensaver's; its night,
dim and presence become the screen policy every screen already obeys; and its
commands reach the page, from the admin and from Home Assistant.
"""

from __future__ import annotations

import pytest

from homeframe.core import frames
from homeframe.models.frame import FRAME_BOARD_ID
from tests.conftest import without_session


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


@pytest.fixture(autouse=True)
def _no_pauses():
    frames._paused.clear()
    yield
    frames._paused.clear()


def _frame(admin_client, app, panel_id="hall", **settings):
    app.state.ctx.panels.create(panel_id, panel_id.title())
    seen: list[dict] = []
    app.state.ctx.directives.subscribe(panel_id, seen.append, kind="browser")
    made = admin_client.put(f"/api/panels/{panel_id}/frame", json=settings)
    assert made.status_code == 200, made.text
    return made.json(), seen


def test_a_screen_becomes_a_frame_and_shows_the_frame_board(admin_client, app):
    body, seen = _frame(admin_client, app)
    ctx = app.state.ctx
    assert body["frame"]["transition"] == "crossfade"
    board = ctx.dashboards.get_published(FRAME_BOARD_ID)
    assert board is not None and frames.is_frame_board(board)
    choice = ctx.presence.choose_for_panel(ctx.panels.get("hall"))
    assert choice.board_id == FRAME_BOARD_ID and choice.source == "frame"
    # Sent there now, not at its next restart.
    assert {"type": "switch_dashboard", "dashboard_id": FRAME_BOARD_ID}.items() <= seen[-1].items()
    # The vessel is not a board anyone lists, edits or assigns.
    listed = admin_client.get("/api/dashboards").json()["dashboards"]
    assert FRAME_BOARD_ID not in [d["id"] for d in listed]
    refused = admin_client.patch("/api/panels/hall", json={"dashboard_id": FRAME_BOARD_ID})
    assert refused.status_code == 422


def test_a_frames_settings_become_its_screen_policy(admin_client, app):
    ctx = app.state.ctx
    ctx.panels.save_room(_room(ctx))
    ctx.panels.create("hall", "Hall", room_id="den")
    made = admin_client.put("/api/panels/hall/frame", json={
        "night": "dim", "night_level": 10, "night_start": "22:30", "night_end": "06:30",
        "presence_minutes": 10, "brightness": 80})
    assert made.status_code == 200, made.text
    screen = ctx.panels.get("hall").screen
    assert (screen.night_mode, screen.night_brightness) == ("dim", 10)
    assert (screen.night_start, screen.night_end) == ("22:30", "06:30")
    assert screen.night_idle_seconds == 0          # nothing touches a Frame
    assert screen.day_brightness == 80
    # Presence: off after ten minutes with nobody in the room, back when somebody is.
    assert screen.wake_on == ["binary_sensor.den_presence"]
    assert (screen.idle_seconds, screen.idle_mode) == (600, "off")
    assert screen.stay_awake_while_present


def _room(ctx):
    from homeframe.models.panel import Room

    return Room(id="den", name="Den", occupancy_sources=["binary_sensor.den_presence"])


def test_night_on_means_no_night_and_no_presence_means_always_on(admin_client, app):
    _frame(admin_client, app, night="on", presence_minutes=0)
    screen = app.state.ctx.panels.get("hall").screen
    assert screen.night_start is None and screen.night_follows is None
    assert screen.idle_seconds == 0 and screen.wake_on == []


def test_a_frame_can_follow_its_own_sleep_signal(admin_client, app):
    """#105: a bedroom Frame follows the bedroom's sleep state, not the house's."""
    _frame(admin_client, app, night_entity="input_select.bedroom_sleep")
    screen = app.state.ctx.panels.get("hall").screen
    assert screen.night_follows == "input_select.bedroom_sleep"
    refused = admin_client.put("/api/panels/hall/frame", json={"night_entity": "not an entity"})
    assert refused.status_code == 422


def test_the_screensaver_does_not_rewrite_a_frames_idle(admin_client, app):
    from homeframe.core.screensavers import apply_to_walls

    _frame(admin_client, app)
    assert apply_to_walls(app.state.ctx) == []
    assert app.state.ctx.panels.get("hall").screen.idle_mode == "off"


def test_hello_fills_the_board_from_the_frames_settings(admin_client, app):
    _frame(admin_client, app, transition="shuffle", corner="top_right",
           extras={"time": True, "weather": True, "caption": False, "caption_place": True},
           interval_seconds=45, dim_start="20:00", dim_end="22:00", dim_level=30)
    ctx = app.state.ctx
    record = ctx.dashboards.get_published(FRAME_BOARD_ID).to_record()
    filled = frames.fill_board(record, ctx, ctx.panels.get("hall"))
    config = filled["pages"][0]["widgets"][0]["config"]
    assert config["transition"] == "shuffle" and config["corner"] == "top_right"
    assert config["interval_seconds"] == 45
    assert config["dim"] == {"start": "20:00", "end": "22:00", "level": 30}
    # The place only ever with the caption it belongs to.
    assert config["extras"]["caption_place"] is False
    # No agent has said it can set a backlight: the page dims itself.
    assert config["page_dims"] is True
    # The stored vessel is untouched, and any other board passes through.
    assert record["pages"][0]["widgets"][0]["config"] == {}
    assert frames.fill_board({"id": "kitchen"}, ctx, ctx.panels.get("hall")) == {"id": "kitchen"}


def test_a_backlight_the_agent_can_set_does_the_dimming(app):
    from homeframe.models.panel import Panel

    panel = Panel(id="p", name="P")
    assert frames.page_dims(panel)
    panel.health.backlight = "bl_power"
    assert not frames.page_dims(panel)
    panel.health.backlight = "dpms"           # an HDMI monitor: only on or off
    assert frames.page_dims(panel)


def test_photos_are_the_frames_own_albums_or_its_screensavers(admin_client, app):
    ctx = app.state.ctx
    _frame(admin_client, app)
    profile = ctx.screensavers.resolve(None)
    albums, seconds = frames.photo_source(ctx, ctx.panels.get("hall"))
    assert albums == (profile.albums or ["bundled"]) and seconds == profile.interval_seconds
    admin_client.put("/api/panels/hall/frame", json={"albums": ["trips"], "interval_seconds": 90})
    assert frames.photo_source(ctx, ctx.panels.get("hall")) == (["trips"], 90)
    # Not a Frame: the screensaver's, exactly as before.
    ctx.panels.create("kitchen", "Kitchen")
    assert frames.photo_source(ctx, ctx.panels.get("kitchen")) == (
        list(profile.albums), profile.interval_seconds)


def test_the_frames_manifest_uses_its_pace(admin_client, app):
    _frame(admin_client, app, interval_seconds=77)
    _, token = app.state.ctx.panels.rotate_token("hall")
    with without_session(admin_client) as wall:
        body = wall.get("/api/photos/manifest", headers={"X-Panel-Token": token}).json()
    assert body["interval_seconds"] == 77


def test_commands_reach_the_page_and_pause_is_remembered(admin_client, app):
    _, seen = _frame(admin_client, app)
    out = admin_client.post("/api/panels/hall/frame/command", json={"action": "pause"}).json()
    assert out["paused"] and out["delivered"] == 1
    assert seen[-1] == {"type": "frame", "action": "pause"}
    assert admin_client.get("/api/panels/hall/frame").json()["paused"]
    admin_client.post("/api/panels/hall/frame/command", json={"action": "next"})
    assert seen[-1] == {"type": "frame", "action": "next"}
    assert admin_client.post("/api/panels/hall/frame/command",
                             json={"action": "explode"}).status_code == 422
    app.state.ctx.panels.create("kitchen", "Kitchen")
    assert admin_client.post("/api/panels/kitchen/frame/command",
                             json={"action": "next"}).status_code == 409


def test_an_album_from_outside_changes_the_photos(admin_client, app):
    _, seen = _frame(admin_client, app)
    out = admin_client.put("/api/panels/hall/frame/album", json={"album": "trips"}).json()
    assert out["frame"]["albums"] == ["trips"]
    assert seen[-1] == {"type": "frame", "action": "photos"}
    out = admin_client.put("/api/panels/hall/frame/album", json={"album": None}).json()
    assert out["frame"]["albums"] == []


def test_stopping_being_a_frame_goes_back_to_its_board(admin_client, app):
    _, seen = _frame(admin_client, app)
    out = admin_client.delete("/api/panels/hall/frame").json()
    assert out["frame"] is None
    ctx = app.state.ctx
    assert ctx.presence.choose_for_panel(ctx.panels.get("hall")).source != "frame"
    # Its idle is the screensaver's again.
    assert ctx.panels.get("hall").screen.idle_mode in ("ambient", "photos")


def test_a_fully_tablet_cannot_be_a_frame(admin_client, app):
    app.state.ctx.panels.create("tab", "Tab", kind="fully", fully_host="192.0.2.9")
    out = admin_client.put("/api/panels/tab/frame", json={})
    assert out.status_code == 422 and "Fully" in out.json()["detail"]


def test_a_caption_says_the_place_only_when_the_frame_allows_it(admin_client, app, monkeypatch):
    from homeframe.pictures import library

    async def info(asset_id):
        return {"taken": "2024-07-04", "place": "Portland, Oregon"}

    monkeypatch.setattr(library, "immich_photo_info", info)
    _frame(admin_client, app, extras={"time": True, "caption": True, "caption_place": False})
    _, token = app.state.ctx.panels.rotate_token("hall")
    headers = {"X-Panel-Token": token}
    with without_session(admin_client) as wall:
        body = wall.get("/api/frame/photo/i/abc-123", headers=headers).json()
        assert body == {"taken": "2024-07-04", "place": None}
        assert wall.get("/api/frame/photo/u/abc", headers=headers).json()["taken"] is None
    admin_client.put("/api/panels/hall/frame", json={
        "extras": {"time": True, "caption": True, "caption_place": True}})
    with without_session(admin_client) as wall:
        body = wall.get("/api/frame/photo/i/abc-123", headers=headers).json()
    assert body["place"] == "Portland, Oregon"


def test_home_assistant_sees_frames_and_drives_them(admin_client, app):
    _, seen = _frame(admin_client, app)
    made = admin_client.post("/api/integration/tokens", json={"name": "HA"}).json()
    bearer = {"Authorization": f"Bearer {made['token']}"}
    listed = admin_client.raw.get("/api/integration/v1/screens", headers=bearer).json()
    hall = next(s for s in listed["screens"] if s["id"] == "hall")
    assert hall["kind"] == "frame" and hall["frame"]["paused"] is False
    assert {"id": "bundled", "name": "Built-in"} in listed["albums"]
    out = admin_client.raw.post("/api/integration/v1/frame", headers=bearer,
                                json={"screen": "hall", "action": "pause"}).json()
    assert out["paused"] and seen[-1] == {"type": "frame", "action": "pause"}
    out = admin_client.raw.post("/api/integration/v1/frame", headers=bearer,
                                json={"screen": "hall", "action": "album", "album": "bundled"})
    assert out.status_code == 200 and out.json()["album"] == "bundled"
    nope = admin_client.raw.post("/api/integration/v1/frame", headers=bearer,
                                 json={"screen": "hall", "action": "album", "album": "nope"})
    assert nope.status_code == 422
    app.state.ctx.panels.create("kitchen", "Kitchen")
    wall = admin_client.raw.post("/api/integration/v1/frame", headers=bearer,
                                 json={"screen": "kitchen", "action": "next"})
    assert wall.status_code == 404


def test_a_frames_agent_is_told_a_tap_does_not_wake_it(admin_client, app):
    from homeframe.api.agent import served_screen

    _frame(admin_client, app)
    ctx = app.state.ctx
    assert served_screen(ctx.panels.get("hall"))["touch_wakes"] is False
    ctx.panels.create("kitchen", "Kitchen")
    assert served_screen(ctx.panels.get("kitchen"))["touch_wakes"] is True


def test_a_frames_agent_is_served_its_brightness_by_day(admin_client, app):
    """#217: the Pi agent wears the served `day_brightness` (agent policy.py
    `day_level`) and reads `brightness_follows` to leave a followed level
    alone. An ordinary screen is served none, which the agent reads as full."""
    from homeframe.api.agent import served_screen

    ctx = app.state.ctx
    ctx.panels.create("hall", "Hall")
    made = admin_client.put("/api/panels/hall/frame", json={"brightness": 60})
    assert made.status_code == 200, made.text
    served = served_screen(ctx.panels.get("hall"))
    assert served["day_brightness"] == 60
    assert "brightness_follows" in served
    ctx.panels.create("kitchen", "Kitchen")
    assert served_screen(ctx.panels.get("kitchen"))["day_brightness"] is None


def test_a_frames_agent_is_served_its_dimmer_window(admin_client, app):
    """#217: "Dimmer from/until" did nothing on a Pi with a backlight it can
    set. The agent is served the window beside its policy and keeps it there
    (agent policy.py `lit_level`); taken away, it is served empty."""
    from homeframe.api.agent import served_screen

    ctx = app.state.ctx
    ctx.panels.create("hall", "Hall")
    made = admin_client.put("/api/panels/hall/frame", json={
        "dim_start": "19:30", "dim_end": "22:00", "dim_level": 35})
    assert made.status_code == 200, made.text
    served = served_screen(ctx.panels.get("hall"))
    assert (served["dimmer_start"], served["dimmer_end"], served["dimmer_brightness"]) == (
        "19:30", "22:00", 35)
    made = admin_client.put("/api/panels/hall/frame", json={})
    assert made.status_code == 200, made.text
    served = served_screen(ctx.panels.get("hall"))
    assert (served["dimmer_start"], served["dimmer_end"], served["dimmer_brightness"]) == (
        None, None, None)
    ctx.panels.create("kitchen", "Kitchen")
    assert served_screen(ctx.panels.get("kitchen"))["dimmer_start"] is None


def test_a_frames_dimmer_window_wraps_midnight():
    from datetime import time

    from homeframe.models.frame import FrameSettings

    late = FrameSettings(brightness=90, dim_start="21:00", dim_end="01:00", dim_level=25)
    assert late.lit_level(time(20, 59), 90) == 90
    assert late.lit_level(time(23, 0), 90) == 25
    assert late.lit_level(time(0, 59), 90) == 25
    assert late.lit_level(time(1, 0), 90) == 90
    assert FrameSettings(dim_start="08:00", dim_end="08:00").lit_level(time(8, 0), 90) == 90
