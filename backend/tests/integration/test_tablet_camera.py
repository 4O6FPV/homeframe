"""A tablet's front camera as a security camera (panels/tablet_camera.py).

Pinned:

- the settings are per panel, checked, and only for a tablet running the app;
- the stream's URL is a secret: in no admin answer, no 422, no log line, no
  audit detail and no file on disk in the clear — the admin sees it masked;
- it reaches the tablet in `GET /api/agent/config` as `camera`, and the
  tablet's route changes nothing but a tablet (a wall: test_wall_camera.py);
- the app's `camera_streaming` / `camera_error` are kept, scrubbed of any URL,
  and a change is a panel event.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from homeframe.panels import tablet_camera
from tests.conftest import AdminClient, without_session
from tests.doubles.recording_log import RecordingLog

SECRET_URL = "rtsp://hall:s3cretPass@192.0.2.10:8554/hall_tablet"
PLAIN_URL = "rtsp://192.0.2.10:8554/hall_tablet"
ANDROID = {"platform": "android", "screen_state": "on", "agent_version": "0.1.0", "plugged": True}


def _tablet(admin: AdminClient, panel_id: str = "hall", *, android: bool = True) -> str:
    assert (
        admin.post("/api/panels", json={"id": panel_id, "name": "Hall tablet"}).status_code == 201
    )
    token = admin.post(f"/api/panels/{panel_id}/token").json()["token"]
    if android:
        _report(admin, token, **ANDROID)
    return token


def _report(admin: AdminClient, token: str, **body) -> dict:
    with without_session(admin) as anon:
        response = anon.post("/api/agent/report", json=body, headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def _config(admin: AdminClient, token: str) -> dict:
    with without_session(admin) as anon:
        response = anon.get("/api/agent/config", headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def _files_contain(root: Path, needle: str) -> list[str]:
    return [
        str(path) for path in root.rglob("*")
        if path.is_file() and needle.encode() in path.read_bytes()
    ]


# --- the URL ---------------------------------------------------------------------


@pytest.mark.parametrize("url", [
    PLAIN_URL,
    SECRET_URL,
    "rtsp://192.0.2.10/hall_tablet",
    "rtsp://go2rtc.local:8554/live/hall-tablet",
    "rtsp://u%40x:p%3Aw@[2001:db8::10]:8554/hall",
    "RTSP://192.0.2.10:8554/hall",
])
def test_good_publish_urls(url: str) -> None:
    assert tablet_camera.check_url(f"  {url} ") == url


@pytest.mark.parametrize("url", [
    "http://192.0.2.10:8554/hall",
    "rtsps://192.0.2.10:8554/hall",
    "rtsp://192.0.2.10:8554",
    "rtsp://192.0.2.10:8554/",
    "rtsp://:8554/hall",
    "rtsp://192.0.2.10:99999/hall",
    "rtsp://192.0.2.10:0/hall",
    "rtsp://192.0.2.10:port/hall",
    "rtsp://192.0.2.10:/hall",
    "rtsp://192.0.2.10:8554/hall?video=h264",
    "rtsp://192.0.2.10:8554/hall#x",
    "rtsp://192.0.2.10:8554/ha ll",
    "rtsp://us er:pw@192.0.2.10:8554/hall",
    "rtsp://192.0.2.10:8554/ha\nll",
    "rtsp://host_name:8554/hall",
    "rtsp://192.0.2.10:8554/" + "a" * 600,
    "",
    42,
    None,
])
def test_bad_publish_urls_are_refused_without_repeating_them(url) -> None:
    with pytest.raises(Exception) as caught:
        tablet_camera.check_url(url)
    assert type(caught.value).__name__ == "Invalid"
    if isinstance(url, str) and url.strip():
        assert url.strip() not in str(caught.value)


def test_masking_keeps_host_and_path_only() -> None:
    assert tablet_camera.mask(SECRET_URL) == "rtsp://***@192.0.2.10:8554/hall_tablet"
    assert tablet_camera.mask(PLAIN_URL) == PLAIN_URL
    assert tablet_camera.mask(None) is None
    assert "s3cretPass" not in tablet_camera.mask(SECRET_URL)


def test_a_camera_error_never_carries_a_url() -> None:
    assert tablet_camera.scrub_error(f"refused by {SECRET_URL}") == "refused by rtsp://…"
    assert tablet_camera.scrub_error("") is None
    assert tablet_camera.scrub_error("too hot") == "too hot"


# --- the setting ----------------------------------------------------------------------


def test_the_stream_url_is_a_secret_the_admin_sees_masked(
    app, admin_client: AdminClient, monkeypatch, settings
) -> None:
    token = _tablet(admin_client)
    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.panels.tablet_camera.log", recorder)

    # Defaults, before anything is set.
    before = admin_client.get("/api/panels/hall").json()["camera_stream"]
    unknown = {"house_empty": None, "reason": "no household people are set up"}
    assert before == {"enabled": False, "mode": "off", "motion_sensor": False,
                      "only_when_plugged": True, "resolution": "1280x720",
                      "fps": 5, "bitrate_kbps": 1200, "upside_down": False,
                      "sharpness": None, "mains_hz": None,
                      "url": None, "has_url": False, "presence": unknown}

    r = admin_client.put(
        "/api/panels/hall/android/camera", json={"enabled": True, "url": SECRET_URL}
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"enabled": True, "mode": "always", "motion_sensor": False,
                        "only_when_plugged": True, "resolution": "1280x720",
                        "fps": 5, "bitrate_kbps": 1200, "upside_down": False,
                      "sharpness": None, "mains_hz": None,
                        "url": "rtsp://***@192.0.2.10:8554/hall_tablet", "has_url": True,
                        "presence": unknown}

    # Never in full anywhere the admin reads, a log line, the audit, or a file on disk.
    answers = [
        r.text,
        admin_client.get("/api/panels/hall").text,
        admin_client.get("/api/panels").text,
        admin_client.patch("/api/panels/hall", json={"name": "Hall"}).text,
        admin_client.get("/api/panels/hall/events").text,
    ]
    for text in answers:
        assert "s3cretPass" not in text and SECRET_URL not in text
    assert not any("s3cretPass" in repr(line) for line in recorder.lines)
    assert recorder.lines, "the change is logged, without the URL"
    assert _files_contain(settings.data_dir, "s3cretPass") == []
    assert app.state.ctx.secrets.get("tablet.hall.camera_url") == SECRET_URL

    # A bad URL is refused without being echoed — not even by the 422.
    bad = admin_client.put("/api/panels/hall/android/camera",
                           json={"url": "http://hall:s3cretPass@192.0.2.10/x"})
    assert bad.status_code == 422 and "s3cretPass" not in bad.text
    odd = admin_client.put("/api/panels/hall/android/camera", json={"url": {"x": "s3cretPass"}})
    assert odd.status_code == 422 and "s3cretPass" not in odd.text

    # The tablet gets it, in full, in its config — the one place it leaves.
    camera = _config(admin_client, token)["camera"]
    assert camera == {"enabled": True, "mode": "always", "house_empty": None,
                      "motion_sensor": False, "url": SECRET_URL, "only_when_plugged": True,
                      "resolution": "1280x720", "fps": 5, "bitrate_kbps": 1200}
    # The heartbeat reply is not that place.
    assert "s3cretPass" not in str(_report(admin_client, token, **ANDROID))


def test_settings_are_kept_checked_and_the_url_kept_unless_sent(
    app, admin_client: AdminClient
) -> None:
    token = _tablet(admin_client)
    assert (
        admin_client.put("/api/panels/hall/android/camera", json={"enabled": True}).status_code
        == 422
    )
    assert (
        admin_client.put("/api/panels/hall/android/camera", json={"url": PLAIN_URL}).status_code
        == 200
    )
    r = admin_client.put(
        "/api/panels/hall/android/camera",
        json={"enabled": True, "only_when_plugged": False, "resolution": "640x480", "fps": 10,
              "bitrate_kbps": 800},
    )
    assert r.status_code == 200, r.text
    assert r.json()["url"] == PLAIN_URL and r.json()["fps"] == 10
    assert _config(admin_client, token)["camera"] == {
        "enabled": True, "mode": "always", "house_empty": None, "motion_sensor": False,
        "url": PLAIN_URL, "only_when_plugged": False,
        "resolution": "640x480", "fps": 10, "bitrate_kbps": 800}
    for wrong in ({"fps": 0}, {"fps": 60}, {"bitrate_kbps": 50}, {"resolution": "big"},
                  {"resolution": "4000x3000"}):
        assert admin_client.put("/api/panels/hall/android/camera", json=wrong).status_code == 422, (
            wrong
        )
    # Clearing the URL turns the stream off with it: there is nowhere to push.
    assert (
        admin_client.put("/api/panels/hall/android/camera", json={"url": None}).status_code == 422
    )
    off = admin_client.put("/api/panels/hall/android/camera", json={"enabled": False, "url": None})
    assert off.status_code == 200 and off.json()["has_url"] is False
    assert app.state.ctx.secrets.get("tablet.hall.camera_url") is None
    assert _config(admin_client, token)["camera"]["enabled"] is False


def test_a_change_asks_the_tablet_to_read_its_config_again(app, admin_client: AdminClient) -> None:
    _tablet(admin_client)
    sent = []
    app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")
    admin_client.put("/api/panels/hall/android/camera", json={"url": PLAIN_URL})
    assert sent == [{"type": "agent_config"}]


def test_only_a_tablet_has_a_camera(admin_client: AdminClient) -> None:
    token = _tablet(admin_client, android=False)
    refused = admin_client.put("/api/panels/hall/android/camera", json={"url": PLAIN_URL})
    assert refused.status_code == 422
    # A wall has its own setting (test_wall_camera.py), off, with no URL.
    _report(admin_client, token, screen_state="on", agent_version="0.2.4")
    camera = _config(admin_client, token)["camera"]
    assert (camera["mode"], camera["enabled"], camera["url"]) == ("off", False, None)
    assert admin_client.put("/api/panels/nobody/android/camera", json={}).status_code == 404


def test_the_routes_are_admin_only(admin_client: AdminClient) -> None:
    _tablet(admin_client)
    with without_session(admin_client) as anon:
        assert anon.put("/api/panels/hall/android/camera", json={"url": PLAIN_URL}).status_code in (
            401,
            403,
        )


def test_a_deleted_panel_takes_its_url_with_it(app, admin_client: AdminClient) -> None:
    _tablet(admin_client)
    admin_client.put("/api/panels/hall/android/camera", json={"url": SECRET_URL})
    assert admin_client.delete("/api/panels/hall").status_code in (200, 204)
    assert app.state.ctx.secrets.get("tablet.hall.camera_url") is None


# --- the report --------------------------------------------------------------------------


def test_streaming_and_its_error_are_kept_and_are_events(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    _report(admin_client, token, **ANDROID, camera_streaming=True)
    _report(admin_client, token, **ANDROID, camera_streaming=True)
    _report(admin_client, token, **ANDROID, camera_streaming=False,
            camera_error=f"server refused {SECRET_URL}")
    seen = admin_client.get("/api/panels/hall").json()["android"]
    assert seen["camera_streaming"] is False
    assert seen["camera_error"] == "server refused rtsp://…"
    events = admin_client.get("/api/panels/hall/events").json()["events"]
    cams = [event for event in events if event["kind"] == "camera"]
    assert [event["streaming"] for event in cams] == [False, True]
    assert "s3cretPass" not in str(events)
    too_long = {**ANDROID, "camera_error": "x" * 121}
    with without_session(admin_client) as anon:
        assert anon.post("/api/agent/report", json=too_long,
                         headers={"X-Panel-Token": token}).status_code == 422


# --- only when nobody is home ------------------------------------------------------------


def _house(monkeypatch, empty: bool | None, reason: str = "test") -> None:
    monkeypatch.setattr("homeframe.panels.tablet_presence.presence", lambda _ctx: (empty, reason))


def test_away_streams_only_on_the_servers_word_that_the_house_is_empty(
    app, admin_client: AdminClient, monkeypatch
) -> None:
    token = _tablet(admin_client)
    # Like on, `away` needs somewhere to push.
    assert (
        admin_client.put("/api/panels/hall/android/camera", json={"mode": "away"}).status_code
        == 422
    )
    r = admin_client.put("/api/panels/hall/android/camera",
                         json={"mode": "away", "url": PLAIN_URL, "motion_sensor": True})
    assert r.status_code == 200, r.text
    assert (r.json()["mode"], r.json()["enabled"], r.json()["motion_sensor"]) == (
        "away",
        True,
        True,
    )

    _house(monkeypatch, None, "a household member's presence is unknown")
    camera = _config(admin_client, token)["camera"]
    # Unknown is not empty; an app from before `mode` reads `enabled`: off.
    assert (camera["mode"], camera["house_empty"], camera["enabled"]) == ("away", None, False)
    assert _report(admin_client, token, **ANDROID)["camera_presence"] == {"house_empty": None}
    assert admin_client.get("/api/panels/hall").json()["camera_stream"]["presence"] == {
        "house_empty": None, "reason": "a household member's presence is unknown"}

    _house(monkeypatch, True, "everyone is away")
    camera = _config(admin_client, token)["camera"]
    assert (camera["house_empty"], camera["enabled"]) == (True, True)
    assert _report(admin_client, token, **ANDROID)["camera_presence"] == {"house_empty": True}

    _house(monkeypatch, False, "someone is home")
    assert _config(admin_client, token)["camera"]["enabled"] is False

    # `always` is not told about presence at all.
    admin_client.put("/api/panels/hall/android/camera", json={"mode": "always"})
    assert "camera_presence" not in _report(admin_client, token, **ANDROID)
    assert _config(admin_client, token)["camera"]["house_empty"] is None


def test_enabled_from_an_older_client_keeps_the_mode(admin_client: AdminClient) -> None:
    _tablet(admin_client)
    admin_client.put("/api/panels/hall/android/camera", json={"mode": "away", "url": PLAIN_URL})
    assert admin_client.put("/api/panels/hall/android/camera",
                            json={"enabled": True}).json()["mode"] == "away"
    assert admin_client.put("/api/panels/hall/android/camera",
                            json={"enabled": False}).json()["mode"] == "off"
    assert admin_client.put("/api/panels/hall/android/camera",
                            json={"enabled": True}).json()["mode"] == "always"
    assert admin_client.put("/api/panels/hall/android/camera",
                            json={"mode": "sometimes"}).status_code == 422


# --- the motion sensor ---------------------------------------------------------------------


def test_motion_reaches_home_assistant_at_once_and_rides_the_report(
    app, admin_client: AdminClient
) -> None:
    from tests.integration.test_mqtt_bridge import FakeTransport

    transport = FakeTransport()
    app.state.ctx.mqtt.attach(transport)
    token = _tablet(admin_client)
    # Face wake is on by default: the tablet's camera looks, so it has a motion sensor.
    configs = {t: p for t, p, _r in transport.published if t.endswith("/motion/config")}
    assert configs.get("homeassistant/binary_sensor/hall/motion/config"), configs

    with without_session(admin_client) as anon:
        moved = anon.post("/api/agent/motion", json={"motion": True, "source": "face_wake"},
                          headers={"X-Panel-Token": token})
        assert moved.status_code == 200, moved.text
        assert transport.last("hadash/hall/motion/state") == "ON"
        assert transport.retained("hadash/hall/motion/state") is True
        assert anon.post("/api/agent/motion", json={"motion": True},
                         headers={"X-Panel-Token": "nope"}).status_code in (401, 403)

    _report(admin_client, token, **ANDROID, motion=False, motion_source="face_wake")
    assert transport.last("hadash/hall/motion/state") == "OFF"
    seen = admin_client.get("/api/panels/hall").json()["android"]
    assert (seen["motion"], seen["motion_source"]) == (False, "face_wake")

    # A tablet whose camera never looks loses the sensor rather than reading stale.
    admin_client.put("/api/panels/hall/android/display", json={"face_wake": False})
    assert transport.last("homeassistant/binary_sensor/hall/motion/config") == ""
    admin_client.put("/api/panels/hall/android/camera", json={"motion_sensor": True})
    assert transport.last("homeassistant/binary_sensor/hall/motion/config")
