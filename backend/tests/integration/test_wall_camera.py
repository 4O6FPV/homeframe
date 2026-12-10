"""A wall screen's own camera as a house camera (panels/tablet_camera.py for a
Pi or PC with Homeframe's agent; `PUT /api/panels/{id}/camera`).

The tablet's feature with a second kind of device: the same setting, the same
secret, the same wording. Pinned here is what differs, and what must not:

- off by default, and turned on only for a screen that reports a camera;
- the URL is the same secret: masked for the admin, in no reply to a report,
  no log line, no audit detail; in full only in the screen's own config;
- `rtsps://` (TLS) is accepted for a wall, whose agent can speak it;
- a change reaches the agent: a directive now, and `camera_rev` in every
  report's reply for an agent whose socket was down;
- "only when nobody is home" is the server's word, sent to a wall as to a tablet;
- what the agent says of its stream (`house_camera`: codes, never an address)
  is shown to the admin and goes in the screen's history;
- while the stream has the camera at every hour, the who's-looking watch is
  not served and the admin is told why.
"""

from __future__ import annotations

import pytest

from homeframe.panels import tablet_camera
from tests.conftest import AdminClient, without_session
from tests.doubles.recording_log import RecordingLog

SECRET_URL = "rtsp://cam:s3cretPass@192.0.2.10:8554/kitchen_screen"
PLAIN_URL = "rtsp://192.0.2.10:8554/kitchen_screen"
CAMERA = {"id": "usb-Acme_Webcam-video-index0", "name": "Acme Webcam", "bus": "usb"}
AV = {
    "audio": {"ok": False, "why": "no_service", "inputs": [], "outputs": []},
    "cameras": [CAMERA],
    "picked": {"camera": CAMERA["id"], "camera_auto": True},
}
NO_CAMERA = {**AV, "cameras": [], "picked": {"camera": None, "camera_auto": True}}


def _wall(admin: AdminClient, panel_id: str = "kitchen", *, av: dict | None = AV) -> str:
    assert admin.post("/api/panels", json={"id": panel_id, "name": "Kitchen"}).status_code == 201
    token = admin.post(f"/api/panels/{panel_id}/token").json()["token"]
    if av is not None:
        _report(admin, token, av=av)
    return token


def _report(admin: AdminClient, token: str, **body) -> dict:
    body = {"screen_state": "on", "agent_version": "0.7.4", **body}
    with without_session(admin) as anon:
        response = anon.post("/api/agent/report", json=body, headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def _config(admin: AdminClient, token: str) -> dict:
    with without_session(admin) as anon:
        response = anon.get("/api/agent/config", headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def _put(admin: AdminClient, panel_id: str = "kitchen", **body):
    return admin.put(f"/api/panels/{panel_id}/camera", json=body)


def _house(monkeypatch, empty: bool | None, reason: str = "test") -> None:
    monkeypatch.setattr("homeframe.panels.tablet_presence.presence", lambda _ctx: (empty, reason))


# --- off, and on only where there is a camera ----------------------------------------------


def test_off_by_default_and_the_agent_is_served_off(admin_client: AdminClient) -> None:
    token = _wall(admin_client)
    shown = admin_client.get("/api/panels/kitchen").json()["camera_stream"]
    assert (shown["mode"], shown["enabled"], shown["url"], shown["has_url"]) == (
        "off", False, None, False)
    assert shown["status"] is None
    camera = _config(admin_client, token)["camera"]
    assert (camera["mode"], camera["enabled"], camera["url"]) == ("off", False, None)


def test_a_screen_that_reports_no_camera_cannot_be_turned_on(admin_client: AdminClient) -> None:
    _wall(admin_client, av=NO_CAMERA)
    refused = _put(admin_client, mode="always", url=PLAIN_URL)
    assert refused.status_code == 422 and "does not report a camera" in refused.text
    # Nothing was kept: not the mode, not the URL.
    shown = admin_client.get("/api/panels/kitchen").json()["camera_stream"]
    assert (shown["mode"], shown["has_url"]) == ("off", False)
    # A screen that has said nothing yet is the same.
    _wall(admin_client, "bedroom", av=None)
    assert _put(admin_client, "bedroom", mode="always", url=PLAIN_URL).status_code == 422


def test_a_camera_unplugged_later_can_still_be_changed_and_turned_off(
    admin_client: AdminClient,
) -> None:
    token = _wall(admin_client)
    assert _put(admin_client, mode="always", url=PLAIN_URL).status_code == 200
    _report(admin_client, token, av=NO_CAMERA)
    assert _put(admin_client, fps=10).status_code == 200
    assert _put(admin_client, mode="off").json()["mode"] == "off"


def test_the_tablets_route_changes_no_wall_and_a_wall_needs_an_admin(
    admin_client: AdminClient,
) -> None:
    _wall(admin_client)
    assert admin_client.put("/api/panels/kitchen/android/camera",
                            json={"url": PLAIN_URL}).status_code == 422
    assert _put(admin_client, "nobody").status_code == 404
    with without_session(admin_client) as anon:
        assert anon.put("/api/panels/kitchen/camera",
                        json={"url": PLAIN_URL}).status_code in (401, 403)


# --- the URL is a secret ---------------------------------------------------------------------


def test_the_url_is_masked_for_the_admin_and_whole_only_in_the_screens_config(
    app, admin_client: AdminClient, monkeypatch, settings
) -> None:
    token = _wall(admin_client)
    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.panels.tablet_camera.log", recorder)
    sent: list[dict] = []
    app.state.ctx.directives.subscribe("kitchen", sent.append, kind="agent")

    r = _put(admin_client, mode="always", url=SECRET_URL)
    assert r.status_code == 200, r.text
    assert r.json()["url"] == "rtsp://***@192.0.2.10:8554/kitchen_screen"
    assert (r.json()["mode"], r.json()["has_url"]) == ("always", True)
    # The same secret as a tablet's, under the same name.
    assert app.state.ctx.secrets.get("tablet.kitchen.camera_url") == SECRET_URL

    answers = [
        r.text,
        admin_client.get("/api/panels/kitchen").text,
        admin_client.get("/api/panels").text,
        admin_client.get("/api/panels/kitchen/av").text,
        admin_client.get("/api/panels/kitchen/events").text,
        str(sent),
        str(_report(admin_client, token)),
        repr(recorder.lines),
    ]
    for text in answers:
        assert "s3cretPass" not in text and SECRET_URL not in text
    assert recorder.lines, "the change is logged, without the URL"
    assert [
        str(path) for path in settings.data_dir.rglob("*")
        if path.is_file() and b"s3cretPass" in path.read_bytes()
    ] == []

    # The agent is told to read its config, where the URL is, in full.
    assert {"type": "agent_config"} in sent
    camera = _config(admin_client, token)["camera"]
    assert (camera["mode"], camera["enabled"], camera["url"]) == ("always", True, SECRET_URL)
    assert (camera["resolution"], camera["fps"], camera["bitrate_kbps"]) == ("1280x720", 5, 1200)

    # A bad URL is refused without being repeated.
    bad = _put(admin_client, url="http://cam:s3cretPass@192.0.2.10/x")
    assert bad.status_code == 422 and "s3cretPass" not in bad.text

    # Deleted with the screen.
    assert admin_client.delete("/api/panels/kitchen").status_code in (200, 204)
    assert app.state.ctx.secrets.get("tablet.kitchen.camera_url") is None


def test_tls_is_accepted_for_a_wall_and_not_for_a_tablet(admin_client: AdminClient) -> None:
    _wall(admin_client)
    r = _put(admin_client, mode="always", url="rtsps://cam:s3cretPass@nvr.example:8322/kitchen")
    assert r.status_code == 200, r.text
    assert r.json()["url"] == "rtsps://***@nvr.example:8322/kitchen"
    assert tablet_camera.check_url("rtsps://nvr.example/kitchen", tls=True)
    with pytest.raises(Exception) as caught:
        tablet_camera.check_url("rtsps://nvr.example/kitchen")
    assert type(caught.value).__name__ == "Invalid"


def test_a_wall_keeps_no_battery_or_motion_setting(admin_client: AdminClient) -> None:
    _wall(admin_client)
    r = _put(admin_client, url=PLAIN_URL, motion_sensor=True, only_when_plugged=False, fps=10)
    assert r.status_code == 200, r.text
    assert (r.json()["motion_sensor"], r.json()["only_when_plugged"], r.json()["fps"]) == (
        False, True, 10)
    assert _put(admin_client, fps=99).status_code == 422
    assert _put(admin_client, resolution="12x12").status_code == 422


# --- a change reaches the agent -------------------------------------------------------------------


def test_the_mark_in_every_reply_moves_with_the_setting_and_matches_the_config(
    admin_client: AdminClient,
) -> None:
    token = _wall(admin_client)
    before = _report(admin_client, token)["camera_rev"]
    assert _config(admin_client, token)["camera"]["rev"] == before
    _put(admin_client, url=SECRET_URL)
    with_url = _report(admin_client, token)["camera_rev"]
    assert with_url != before and "s3cretPass" not in with_url
    _put(admin_client, mode="always")
    now = _report(admin_client, token)["camera_rev"]
    assert now not in (before, with_url)
    assert _config(admin_client, token)["camera"]["rev"] == now
    # Steady while nothing changes.
    assert _report(admin_client, token)["camera_rev"] == now
    # An upside-down camera is told to the agent, and moves the mark too.
    assert _config(admin_client, token)["camera"]["upside_down"] is False
    _put(admin_client, upside_down=True)
    turned = _report(admin_client, token)["camera_rev"]
    assert turned != now
    assert _config(admin_client, token)["camera"]["upside_down"] is True


def test_away_is_the_servers_word_to_a_wall_as_to_a_tablet(
    admin_client: AdminClient, monkeypatch
) -> None:
    token = _wall(admin_client)
    assert _put(admin_client, mode="away").status_code == 422      # nowhere to push
    assert _put(admin_client, mode="away", url=PLAIN_URL).status_code == 200

    _house(monkeypatch, None, "a household member's presence is unknown")
    camera = _config(admin_client, token)["camera"]
    assert (camera["mode"], camera["house_empty"], camera["enabled"]) == ("away", None, False)
    assert _report(admin_client, token)["camera_presence"] == {"house_empty": None}

    _house(monkeypatch, True, "everyone is away")
    assert _config(admin_client, token)["camera"]["house_empty"] is True
    assert _report(admin_client, token)["camera_presence"] == {"house_empty": True}

    _house(monkeypatch, False, "someone is home")
    assert _report(admin_client, token)["camera_presence"] == {"house_empty": False}

    _put(admin_client, mode="always")
    assert "camera_presence" not in _report(admin_client, token)


# --- what the agent says of its stream ---------------------------------------------------


def test_the_streams_state_is_shown_and_its_turns_are_events(admin_client: AdminClient) -> None:
    token = _wall(admin_client)
    _put(admin_client, mode="always", url=SECRET_URL)
    _report(admin_client, token, house_camera={"state": "starting", "why": None})
    _report(admin_client, token, house_camera={"state": "live", "why": None,
                                               "encoder": "h264_vaapi", "size": "1280x720"})
    shown = admin_client.get("/api/panels/kitchen").json()["camera_stream"]["status"]
    assert shown == {"state": "live", "encoder": "h264_vaapi", "size": "1280x720"}
    # A report without it changes nothing.
    _report(admin_client, token)
    assert admin_client.get("/api/panels/kitchen").json()["camera_stream"]["status"] == shown
    _report(admin_client, token, house_camera={"state": "failed", "why": "refused"})
    _report(admin_client, token, house_camera={"state": "failed", "why": "refused"})
    _report(admin_client, token, house_camera={"state": "in_use", "why": "camera_busy"})
    assert admin_client.get("/api/panels/kitchen").json()["camera_stream"]["status"] == {
        "state": "in_use", "why": "camera_busy"}
    events = admin_client.get("/api/panels/kitchen/events").json()["events"]
    cams = [event for event in events if event["kind"] == "camera"]
    assert sorted((event["streaming"], event.get("error")) for event in cams) == [
        (False, "refused"), (True, None)]

    # Codes only: anything else (an address, a sentence) is not kept, and the
    # heartbeat is never refused for it.
    _report(admin_client, token, house_camera={"state": "failed",
                                               "why": f"refused {SECRET_URL}"})
    _report(admin_client, token, house_camera={"state": "dancing"})
    _report(admin_client, token, house_camera={"state": "live", "size": "rtsp://x"})
    text = admin_client.get("/api/panels/kitchen").text
    assert "s3cretPass" not in text and "dancing" not in text
    assert admin_client.get("/api/panels/kitchen").json()["camera_stream"]["status"] == {
        "state": "in_use", "why": "camera_busy"}

    # Off: what the stream last said is not shown as if it were now.
    _put(admin_client, mode="off")
    assert admin_client.get("/api/panels/kitchen").json()["camera_stream"]["status"] is None


def test_a_tablets_report_of_a_house_camera_is_not_kept(admin_client: AdminClient) -> None:
    assert admin_client.post("/api/panels", json={"id": "hall", "name": "Hall"}).status_code == 201
    token = admin_client.post("/api/panels/hall/token").json()["token"]
    android = {"platform": "android", "agent_version": "0.1.0", "plugged": True}
    _report(admin_client, token, **android, house_camera={"state": "live"})
    assert "status" not in admin_client.get("/api/panels/hall").json()["camera_stream"]


# --- one camera -----------------------------------------------------------------------------


def test_whos_looking_stands_down_while_the_stream_has_the_camera_at_every_hour(
    app, admin_client: AdminClient, monkeypatch
) -> None:
    token = _wall(admin_client)
    assert admin_client.patch("/api/panels/kitchen", json={
        "looking": {"enabled": True, "own_camera": True}}).status_code == 200
    assert _config(admin_client, token)["looking"]["own_camera"] is True
    sent: list[dict] = []
    app.state.ctx.directives.subscribe("kitchen", sent.append, kind="agent")

    _put(admin_client, mode="always", url=PLAIN_URL)
    # Told at once, in the config and in every reply.
    looking = [d for d in sent if d["type"] == "looking"]
    assert looking and looking[-1]["settings"]["own_camera"] is False
    assert _config(admin_client, token)["looking"]["own_camera"] is False
    assert _report(admin_client, token)["looking"]["own_camera"] is False
    # The setting itself is kept, and the admin is told what has the camera.
    panel = admin_client.get("/api/panels/kitchen").json()
    assert panel["looking"]["own_camera"] is True
    assert panel["looking_state"] == "house_camera"

    # In `away` the camera changes hands with the house: the agent arbitrates.
    _house(monkeypatch, False)
    _put(admin_client, mode="away")
    assert _config(admin_client, token)["looking"]["own_camera"] is True
    _put(admin_client, mode="off")
    assert [d for d in sent if d["type"] == "looking"][-1]["settings"]["own_camera"] is True
    assert _report(admin_client, token)["looking"]["own_camera"] is True


def test_picture_settings_are_told_to_the_agent_and_cleared_with_null(
    admin_client: AdminClient, monkeypatch
) -> None:
    """#242: sharpness and a manual mains frequency ride the config and move the mark."""
    token = _wall(admin_client)
    base = _report(admin_client, token)["camera_rev"]
    camera = _config(admin_client, token)["camera"]
    assert (camera["sharpness"], camera["mains_hz"]) == (None, None)
    assert _put(admin_client, sharpness=4, mains_hz=60).status_code == 200
    camera = _config(admin_client, token)["camera"]
    assert (camera["sharpness"], camera["mains_hz"]) == (4, 60)
    assert _report(admin_client, token)["camera_rev"] != base
    # null is an answer: the camera's own, and the region's.
    assert _put(admin_client, sharpness=None, mains_hz=None).status_code == 200
    camera = _config(admin_client, token)["camera"]
    assert (camera["sharpness"], camera["mains_hz"]) == (None, None)
    assert _put(admin_client, sharpness=11).status_code == 422
    assert _put(admin_client, mains_hz=55).status_code == 422
    # A 5 MP size is a wall's.
    assert _put(admin_client, resolution="2592x1944").status_code == 200
    # Japan: the east is 50 Hz and the west 60 Hz, unless the admin says.
    from homeframe.core import timezone

    monkeypatch.setenv("TZ", "Asia/Tokyo")
    monkeypatch.setattr(timezone, "_longitude", 135.5)
    assert _config(admin_client, token)["camera"]["mains_hz"] == 60
    monkeypatch.setattr(timezone, "_longitude", 139.7)
    assert _config(admin_client, token)["camera"]["mains_hz"] == 50
    assert _put(admin_client, mains_hz=60).status_code == 200
    assert _config(admin_client, token)["camera"]["mains_hz"] == 60
    monkeypatch.setattr(timezone, "_longitude", None)
    assert _put(admin_client, mains_hz=None).status_code == 200
    assert _config(admin_client, token)["camera"]["mains_hz"] is None
