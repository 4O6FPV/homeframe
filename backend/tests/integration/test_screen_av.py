"""A wall screen's microphone, speaker and camera, and its voice satellite
(#232; panels/av.py, api/screen_av.py, models/panel.py `ScreenAv`).

Pinned:

- the agent's device list arrives in its report, is kept in memory, and is
  asked for again (`av_wanted`) while the server has none;
- which microphone, speaker and camera a wall uses and how loud are per
  screen, automatic by default, and reach the agent in its config, in every
  report's reply and as a directive on a change;
- the three tests go to the agent as a directive, are written to the audit
  trail and the screen's history, end in a result the admin polls, and the
  camera's still is kept only for a test that is waiting for it;
- a wall is a voice satellite under the tablet's settings and rules, off by
  default; a tablet and an adopted kiosk have none of the wall's settings;
- every route is an admin's.
"""

from __future__ import annotations

from tests.conftest import AdminClient, without_session

USB_MIC = {"id": "alsa_input.usb-Acme_Mic-00.mono-fallback", "name": "Acme Mic Mono", "bus": "usb"}
USB_SPEAKER = {"id": "alsa_output.usb-Acme_Speaker-00.analog-stereo", "name": "Acme Speaker",
               "bus": "usb"}
HDMI = {"id": "alsa_output.pci-0000_00_1f.3.hdmi-stereo", "name": "Built-in HDMI", "bus": "hdmi"}
CAMERA = {"id": "usb-Acme_Webcam-video-index0", "name": "Acme Webcam", "bus": "usb"}
AV = {
    "audio": {"ok": True, "inputs": [USB_MIC], "outputs": [HDMI, USB_SPEAKER]},
    "cameras": [CAMERA],
    "picked": {"microphone": USB_MIC["id"], "microphone_auto": True,
               "speaker": USB_SPEAKER["id"], "speaker_auto": True,
               "camera": CAMERA["id"], "camera_auto": True},
}
DEFAULTS = {"microphone": None, "speaker": None, "camera": None, "speaker_volume": None,
            "microphone_volume": None, "voice_muted": False}
JPEG = b"\xff\xd8\xff\xdb" + b"\x00" * 32 + b"\xff\xd9"


def _wall(admin: AdminClient, panel_id: str = "kitchen") -> str:
    assert admin.post("/api/panels", json={"id": panel_id, "name": "Kitchen"}).status_code == 201
    return admin.post(f"/api/panels/{panel_id}/token").json()["token"]


def _report(admin: AdminClient, token: str, **body) -> dict:
    body = {"screen_state": "on", "agent_version": "0.7.0", **body}
    with without_session(admin) as anon:
        response = anon.post("/api/agent/report", json=body, headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def _agent_post(admin: AdminClient, token: str, path: str, **kwargs):
    with without_session(admin) as anon:
        return anon.post(path, headers={"X-Panel-Token": token, **kwargs.pop("headers", {})},
                         **kwargs)


def _attach(app, panel_id: str = "kitchen") -> list[dict]:
    sent: list[dict] = []
    app.state.ctx.directives.subscribe(panel_id, sent.append, kind="agent")
    return sent


def test_the_device_list_is_asked_for_kept_and_shown(admin_client: AdminClient) -> None:
    token = _wall(admin_client)
    # Nothing known yet: the server asks, in the config and in the reply.
    assert _report(admin_client, token)["av_wanted"] is True
    view = admin_client.get("/api/panels/kitchen/av").json()
    assert view["devices"] is None and view["settings"] == DEFAULTS
    reply = _report(admin_client, token, av=AV)
    assert "av_wanted" not in reply
    assert reply["av"] == {k: v for k, v in DEFAULTS.items() if k != "voice_muted"}
    view = admin_client.get("/api/panels/kitchen/av").json()
    assert view["devices"]["audio"]["inputs"] == [USB_MIC]
    assert view["devices"]["picked"]["speaker"] == USB_SPEAKER["id"]
    assert view["devices"]["cameras"] == [CAMERA]


def test_a_report_this_server_cannot_read_is_not_a_refused_heartbeat(
    admin_client: AdminClient,
) -> None:
    token = _wall(admin_client)
    _report(admin_client, token, av={"audio": {"inputs": "many"}}, voice={"service": "dancing"})
    assert admin_client.get("/api/panels/kitchen/av").json()["devices"] is None


def test_the_choices_are_kept_and_reach_the_agent(app, admin_client: AdminClient) -> None:
    token = _wall(admin_client)
    sent = _attach(app)
    saved = admin_client.put("/api/panels/kitchen/av", json={
        "microphone": USB_MIC["id"], "speaker_volume": 70})
    assert saved.status_code == 200, saved.text
    assert saved.json()["settings"] == {**DEFAULTS, "microphone": USB_MIC["id"],
                                        "speaker_volume": 70}
    assert sent[-1]["type"] == "av" and sent[-1]["settings"]["speaker_volume"] == 70
    assert _report(admin_client, token)["av"]["microphone"] == USB_MIC["id"]
    # null is back to automatic; an absent field keeps what is set.
    cleared = admin_client.put("/api/panels/kitchen/av", json={"microphone": None}).json()
    assert cleared["settings"]["microphone"] is None
    assert cleared["settings"]["speaker_volume"] == 70
    assert admin_client.put("/api/panels/kitchen/av", json={"speaker_volume": 101}
                            ).status_code == 422
    actions = [row.get("action") for row in app.state.ctx.audit.tail()]
    assert "panel.av.settings" in actions


def test_a_microphone_test_is_logged_and_answered_with_levels(
    app, admin_client: AdminClient,
) -> None:
    token = _wall(admin_client)
    # No agent connected: said, and nothing is logged as tested.
    refused = admin_client.post("/api/panels/kitchen/av/test", json={"test": "microphone"})
    assert refused.status_code == 409
    sent = _attach(app)
    started = admin_client.post("/api/panels/kitchen/av/test", json={"test": "microphone"})
    assert started.status_code == 200, started.text
    directive = sent[-1]
    assert directive["type"] == "av_test" and directive["test"] == "microphone"
    assert started.json()["state"] == "running"
    # One at a time.
    assert admin_client.post("/api/panels/kitchen/av/test", json={"test": "speaker"}
                             ).status_code == 409
    answer = _agent_post(admin_client, token, "/api/agent/av/result", json={
        "id": directive["id"], "test": "microphone", "ok": True, "result": "good",
        "device": "Acme Mic Mono", "peak_db": -12.5, "rms_db": -24.0, "series": [10, 80, 120]})
    assert answer.json() == {"ok": True}
    test = admin_client.get("/api/panels/kitchen/av/test").json()["test"]
    assert (test["state"], test["result"], test["ok"]) == ("done", "good", True)
    assert test["series"] == [10, 80, 100] and test["peak_db"] == -12.5
    assert "started" not in test
    actions = [row.get("action") for row in app.state.ctx.audit.tail()]
    assert "panel.av.test.microphone" in actions
    kinds = [event["kind"] for event in admin_client.get(
        "/api/panels/kitchen/events").json()["events"]]
    assert "av_test" in kinds


def test_an_answer_to_another_test_is_not_taken(app, admin_client: AdminClient) -> None:
    token = _wall(admin_client)
    _attach(app)
    admin_client.post("/api/panels/kitchen/av/test", json={"test": "speaker", "volume": 40})
    stale = _agent_post(admin_client, token, "/api/agent/av/result", json={
        "id": "feedfacefeedface", "test": "speaker", "ok": True, "result": "played"})
    assert stale.json() == {"ok": False}
    assert admin_client.get("/api/panels/kitchen/av/test").json()["test"]["state"] == "running"


def test_the_camera_still_is_kept_only_for_a_waiting_test(app, admin_client: AdminClient) -> None:
    token = _wall(admin_client)
    sent = _attach(app)
    jpeg = {"headers": {"Content-Type": "image/jpeg"}, "content": JPEG}
    # Nobody asked: a picture is not kept.
    assert _agent_post(admin_client, token, "/api/agent/av/still?id=nobody", **jpeg
                       ).status_code == 409
    assert admin_client.get("/api/panels/kitchen/av/still").status_code == 404
    admin_client.post("/api/panels/kitchen/av/test", json={"test": "camera"})
    request_id = sent[-1]["id"]
    assert _agent_post(admin_client, token, f"/api/agent/av/still?id={request_id}",
                       headers={"Content-Type": "image/jpeg"}, content=b"not a jpeg"
                       ).status_code == 400
    assert _agent_post(admin_client, token, f"/api/agent/av/still?id={request_id}", **jpeg
                       ).status_code == 200
    _agent_post(admin_client, token, "/api/agent/av/result", json={
        "id": request_id, "test": "camera", "ok": True, "result": "ok", "device": "Acme Webcam"})
    assert admin_client.get("/api/panels/kitchen/av/test").json()["test"]["still"] is True
    picture = admin_client.get("/api/panels/kitchen/av/still")
    assert picture.status_code == 200 and picture.content == JPEG
    assert picture.headers["cache-control"] == "no-store"
    # The next test forgets the picture.
    admin_client.post("/api/panels/kitchen/av/test", json={"test": "microphone"})
    assert admin_client.get("/api/panels/kitchen/av/still").status_code == 404


def test_a_wall_is_a_voice_satellite_off_by_default(app, admin_client: AdminClient) -> None:
    token = _wall(admin_client)
    sent = _attach(app)
    served = _report(admin_client, token)["voice"]
    assert served == {"enabled": False, "wake_word": "okay_nabu",
                      "second_wake_word": "hey_jarvis", "name": None,
                      "device_name": "homeframe-kitchen", "muted": False}
    on = admin_client.put("/api/panels/kitchen/voice", json={"enabled": True, "name": "kitchen"})
    assert on.status_code == 200, on.text
    assert sent[-1]["type"] == "voice"
    assert sent[-1]["settings"]["enabled"] is True
    assert sent[-1]["settings"]["device_name"] == "kitchen"
    assert admin_client.get("/api/panels/kitchen").json()["tablet_voice"]["enabled"] is True
    # Mute is the wall's own, and reaches the satellite at once.
    admin_client.put("/api/panels/kitchen/av", json={"voice_muted": True})
    assert sent[-1]["type"] == "voice" and sent[-1]["settings"]["muted"] is True
    # The satellite's state, as the agent reports it.
    _report(admin_client, token, voice={"service": "running", "connected": True,
                                        "installed": True, "supported": True})
    view = admin_client.get("/api/panels/kitchen/av").json()
    assert view["voice"]["status"]["service"] == "running"
    assert view["voice"]["enabled"] is True


def test_a_32_bit_wall_is_told_why_not(admin_client: AdminClient) -> None:
    token = _wall(admin_client)
    _report(admin_client, token, voice={"service": "off", "supported": False})
    refused = admin_client.put("/api/panels/kitchen/voice", json={"enabled": True})
    assert refused.status_code == 422 and "64-bit" in refused.text


def test_a_tablet_has_none_of_the_walls_settings(admin_client: AdminClient) -> None:
    token = _wall(admin_client, "hall")
    reply = _report(admin_client, token, platform="android", plugged=True)
    assert "av" not in reply and "av_wanted" not in reply
    assert admin_client.get("/api/panels/hall/av").status_code == 422
    assert admin_client.put("/api/panels/hall/av", json={"speaker_volume": 10}).status_code == 422
    # The neutral voice route is the tablet's own for a tablet.
    assert admin_client.put("/api/panels/hall/voice", json={"enabled": True}).json()["enabled"]
    assert admin_client.get("/api/panels/nobody/av").status_code == 404


def test_every_route_is_an_admins(admin_client: AdminClient) -> None:
    _wall(admin_client)
    with without_session(admin_client) as anon:
        assert anon.get("/api/panels/kitchen/av").status_code in (401, 403)
        assert anon.put("/api/panels/kitchen/av", json={}).status_code in (401, 403)
        assert anon.post("/api/panels/kitchen/av/test", json={"test": "camera"}
                         ).status_code in (401, 403)
        assert anon.get("/api/panels/kitchen/av/still").status_code in (401, 403)
        assert anon.post("/api/panels/kitchen/av/setup").status_code in (401, 403)
        assert anon.put("/api/panels/kitchen/voice", json={}).status_code in (401, 403)
        # And the agent's own routes need the screen's key.
        assert anon.post("/api/agent/av/result", json={}).status_code in (401, 403)
