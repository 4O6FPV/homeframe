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
- every route is an admin's, but the board's own Volume sheet: a wall reads
  and sets its own levels and mute (the admin's settings, one source), never
  another screen's and never which device is used.
"""

from __future__ import annotations

from tests.conftest import AdminClient, without_session
from tests.integration.test_alarms_api import as_panel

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
            "microphone_volume": None, "voice_muted": False, "wake_sensitivity": None,
            # The wall in intercom calls, and its camera in them (#242): off as they come.
            "intercom": False, "intercom_camera": False}
#: The settings that are the voice satellite's (served as `voice`) or the
#: intercom's (the page's and the server's): neither is in the agent's `av`.
VOICE_ONLY = ("voice_muted", "wake_sensitivity", "intercom", "intercom_camera")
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
    assert reply["av"] == {k: v for k, v in DEFAULTS.items() if k not in VOICE_ONLY}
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
                      "device_name": "homeframe-kitchen", "muted": False,
                      "sensitivity": None, "realtime": False, "follow_up": "asked"}
    on = admin_client.put("/api/panels/kitchen/voice", json={"enabled": True, "name": "kitchen"})
    assert on.status_code == 200, on.text
    assert sent[-1]["type"] == "voice"
    assert sent[-1]["settings"]["enabled"] is True
    assert sent[-1]["settings"]["device_name"] == "kitchen"
    assert admin_client.get("/api/panels/kitchen").json()["tablet_voice"]["enabled"] is True
    # Mute is the wall's own, and reaches the satellite at once.
    admin_client.put("/api/panels/kitchen/av", json={"voice_muted": True})
    assert sent[-1]["type"] == "voice" and sent[-1]["settings"]["muted"] is True
    # So is how readily it wakes: saved, sent as `voice`, never as `av`.
    more = admin_client.put("/api/panels/kitchen/av", json={"wake_sensitivity": "more"})
    assert more.json()["settings"]["wake_sensitivity"] == "more"
    assert sent[-1]["type"] == "voice" and sent[-1]["settings"]["sensitivity"] == "more"
    assert "wake_sensitivity" not in _report(admin_client, token)["av"]
    assert admin_client.put("/api/panels/kitchen/av", json={"wake_sensitivity": "extreme"}
                            ).status_code == 422
    admin_client.put("/api/panels/kitchen/av", json={"wake_sensitivity": None})
    assert sent[-1]["settings"]["sensitivity"] is None
    # Sent with the voice satellite's settings (#275), it is the wall's own:
    # the one its agent reads, never kept unused beside it.
    most = admin_client.put("/api/panels/kitchen/voice", json={"sensitivity": "most"})
    assert most.status_code == 200, most.text
    assert most.json()["sensitivity"] == "most"
    assert sent[-1]["type"] == "voice" and sent[-1]["settings"]["sensitivity"] == "most"
    view = admin_client.get("/api/panels/kitchen/av").json()
    assert view["settings"]["wake_sensitivity"] == "most" and view["voice"]["sensitivity"] == "most"
    assert admin_client.get("/api/panels/kitchen").json()["tablet_voice"]["sensitivity"] is None
    admin_client.put("/api/panels/kitchen/av", json={"wake_sensitivity": None})
    # The satellite's state, as the agent reports it, with its own playback level.
    _report(admin_client, token, voice={"service": "running", "connected": True,
                                        "installed": True, "supported": True, "volume": 60})
    view = admin_client.get("/api/panels/kitchen/av").json()
    assert view["voice"]["status"]["service"] == "running"
    assert view["voice"]["status"]["volume"] == 60
    assert view["voice"]["enabled"] is True
    # The speaker test says the satellite's level the tone was played at.
    admin_client.post("/api/panels/kitchen/av/test", json={"test": "speaker"})
    _agent_post(admin_client, token, "/api/agent/av/result", json={
        "id": sent[-1]["id"], "test": "speaker", "ok": True, "result": "played",
        "device": "Acme Speaker", "volume": 80, "voice_volume": 60})
    test = admin_client.get("/api/panels/kitchen/av/test").json()["test"]
    assert (test["result"], test["volume"], test["voice_volume"]) == ("played", 80, 60)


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


def test_sound_setup_is_shown_as_the_screen_says_it_goes(app, admin_client: AdminClient) -> None:
    """Asked, running, then done or failed and why: whether or not the voice
    assistant is on (a setup that failed used to say nothing)."""
    token = _wall(admin_client)
    assert admin_client.get("/api/panels/kitchen/av").json()["setup"] is None
    _attach(app)
    asked = admin_client.post("/api/panels/kitchen/av/setup").json()
    assert asked["delivered"] is True and asked["setup"]["state"] == "asked"
    _report(admin_client, token, sound_setup={
        "state": "running", "reason": None, "voice": False, "at": "2026-12-09T05:00:00+00:00"})
    assert admin_client.get("/api/panels/kitchen/av").json()["setup"]["state"] == "running"
    _report(admin_client, token, sound_setup={
        "state": "failed", "reason": "no_bundle", "voice": False,
        "at": "2026-12-09T05:00:02+00:00"})
    setup = admin_client.get("/api/panels/kitchen/av").json()["setup"]
    assert setup == {"state": "failed", "reason": "no_bundle", "voice": False,
                     "at": "2026-12-09T05:00:02+00:00"}
    events = admin_client.get("/api/panels/kitchen/events").json()["events"]
    ended = [event for event in events if event["kind"] == "av_setup_result"]
    assert len(ended) == 1
    # Said again (a lost report): no second line in the history.
    _report(admin_client, token, sound_setup=setup)
    events = admin_client.get("/api/panels/kitchen/events").json()["events"]
    assert len([event for event in events if event["kind"] == "av_setup_result"]) == 1
    # A shape this server cannot read is not kept and refuses no heartbeat.
    _report(admin_client, token, sound_setup={"state": "exploded", "reason": "<script>"})
    assert admin_client.get("/api/panels/kitchen/av").json()["setup"] == setup


def test_asked_does_not_stand_for_ever_on_a_screen_that_never_says(
    app, admin_client: AdminClient, monkeypatch,
) -> None:
    """Screen software before 0.7.3 says nothing about its setup."""
    from homeframe.panels import av

    _wall(admin_client)
    _attach(app)
    admin_client.post("/api/panels/kitchen/av/setup")
    assert admin_client.get("/api/panels/kitchen/av").json()["setup"]["state"] == "asked"
    monkeypatch.setattr(av, "SETUP_ASKED_S", -1)
    assert admin_client.get("/api/panels/kitchen/av").json()["setup"] is None


def test_a_microphone_the_screen_restarts_first_keeps_its_test_running(
    app, admin_client: AdminClient,
) -> None:
    """The microphone sent no data: the screen says it is putting it right
    (`fixing`), which is not the answer; the answer comes after."""
    token = _wall(admin_client)
    sent = _attach(app)
    admin_client.post("/api/panels/kitchen/av/test", json={"test": "microphone"})
    test_id = sent[-1]["id"]
    first = _agent_post(admin_client, token, "/api/agent/av/result", json={
        "id": test_id, "test": "microphone", "ok": False, "result": "fixing",
        "device": "Acme Mic Mono"})
    assert first.json() == {"ok": True}
    test = admin_client.get("/api/panels/kitchen/av/test").json()["test"]
    assert (test["state"], test["stage"]) == ("running", "fixing")
    # Once: a second "fixing" is not taken.
    again = _agent_post(admin_client, token, "/api/agent/av/result", json={
        "id": test_id, "test": "microphone", "ok": False, "result": "fixing"})
    assert again.json() == {"ok": False}
    _agent_post(admin_client, token, "/api/agent/av/result", json={
        "id": test_id, "test": "microphone", "ok": False, "result": "no_data",
        "device": "Acme Mic Mono"})
    test = admin_client.get("/api/panels/kitchen/av/test").json()["test"]
    assert (test["state"], test["result"], test["ok"]) == ("done", "no_data", False)


# --- the board's own Volume sheet (GET/PUT /api/panels/{id}/av/levels) ---------------

LEVELS = "/api/panels/kitchen/av/levels"


def test_the_boards_sheet_shows_only_what_the_screen_has(admin_client: AdminClient) -> None:
    token = _wall(admin_client)
    nothing = {"speaker": None, "microphone": None, "voice": None}
    # No device list yet, then a screen with no sound server: nothing to offer.
    assert admin_client.get(LEVELS).json() == nothing
    _report(admin_client, token, av={"audio": {"ok": False, "why": "no_service"}})
    assert admin_client.get(LEVELS).json() == nothing
    # A speaker alone (HDMI), its level as the agent read it on the device.
    _report(admin_client, token, av={
        "audio": {"ok": True, "inputs": [], "outputs": [HDMI]},
        "picked": {"speaker": HDMI["id"]}, "levels": {"speaker": 74, "microphone": None}})
    assert admin_client.get(LEVELS).json() == {**nothing, "speaker": {"volume": 74}}
    # An agent that does not say the level: offered, the level not known.
    _report(admin_client, token, av=AV)
    assert admin_client.get(LEVELS).json() == {
        "speaker": {"volume": None}, "microphone": {"volume": None}, "voice": None}
    # The mute is offered once the voice assistant is on.
    admin_client.put("/api/panels/kitchen/voice", json={"enabled": True})
    assert admin_client.get(LEVELS).json()["voice"] == {"muted": False}


def test_the_board_and_the_admin_change_the_same_settings(
    app, admin_client: AdminClient,
) -> None:
    token = _wall(admin_client)
    _report(admin_client, token, av=AV)
    admin_client.put("/api/panels/kitchen/voice", json={"enabled": True})
    admin_client.put("/api/panels/kitchen/av", json={"speaker": USB_SPEAKER["id"],
                                                     "speaker_volume": 80})
    sent = _attach(app)
    with without_session(admin_client) as anon:
        mine = as_panel(anon, token)
        # The admin's level is the one the board opens at.
        assert anon.get(LEVELS, headers=mine).json()["speaker"] == {"volume": 80}
        put = anon.put(LEVELS, json={"speaker_volume": 35}, headers=mine)
        assert put.status_code == 200, put.text
        assert put.json()["speaker"] == {"volume": 35}
        # At the agent at once, with the rest as it was.
        assert sent[-1]["type"] == "av"
        assert sent[-1]["settings"]["speaker_volume"] == 35
        assert sent[-1]["settings"]["speaker"] == USB_SPEAKER["id"]
        put = anon.put(LEVELS, json={"microphone_volume": 0, "voice_muted": True}, headers=mine)
        assert put.json() == {"speaker": {"volume": 35}, "microphone": {"volume": 0},
                              "voice": {"muted": True}}
        assert [d["type"] for d in sent[-2:]] == ["av", "voice"]
        assert sent[-1]["settings"]["muted"] is True
        # Checked as the admin's are, and an empty change is refused.
        assert anon.put(LEVELS, json={"speaker_volume": 101}, headers=mine).status_code == 422
        assert anon.put(LEVELS, json={"speaker_volume": None}, headers=mine).status_code == 422
        assert anon.put(LEVELS, json={}, headers=mine).status_code == 422
    # The admin's page reads what the board set, and its next change is the board's.
    settings = admin_client.get("/api/panels/kitchen/av").json()["settings"]
    assert settings == {**DEFAULTS, "speaker": USB_SPEAKER["id"], "speaker_volume": 35,
                        "microphone_volume": 0, "voice_muted": True}
    admin_client.put("/api/panels/kitchen/av", json={"speaker_volume": 60})
    assert admin_client.get(LEVELS).json()["speaker"] == {"volume": 60}
    # Who changed it is in the audit trail.
    by_panel = [row for row in app.state.ctx.audit.tail()
                if row.get("action") == "panel.av.settings" and row.get("actor") == "panel:kitchen"]
    assert len(by_panel) == 2


def test_a_level_set_from_elsewhere_reaches_the_screens_page(
    app, admin_client: AdminClient,
) -> None:
    """A video playing on the screen itself shows the speaker's level as its
    volume (#234): the admin's change reaches the page; the screen's own
    change is not sent back to it."""
    token = _wall(admin_client)
    page: list[dict] = []
    app.state.ctx.directives.subscribe("kitchen", page.append, kind="browser")
    # No speaker of its own yet: nothing a video could follow.
    admin_client.put("/api/panels/kitchen/av", json={"speaker_volume": 50})
    assert [d for d in page if d["type"] == "watch"] == []
    _report(admin_client, token, av=AV)
    admin_client.put("/api/panels/kitchen/av", json={"speaker_volume": 70})
    assert page[-1] == {"type": "watch", "action": "speaker", "value": 70}
    # Another level leaves the speaker's alone, and says nothing.
    admin_client.put("/api/panels/kitchen/av", json={"microphone_volume": 20})
    told = len([d for d in page if d["type"] == "watch"])
    assert told == 1
    with without_session(admin_client) as anon:
        mine = as_panel(anon, token)
        assert anon.put(LEVELS, json={"speaker_volume": 35}, headers=mine).status_code == 200
    assert len([d for d in page if d["type"] == "watch"]) == told
    # A signed-in person's change from elsewhere, by the board's own route.
    assert admin_client.put(LEVELS, json={"speaker_volume": 45}).status_code == 200
    assert [d for d in page if d["type"] == "watch"][-1]["value"] == 45


def test_the_intercom_switch_reaches_the_screens_page_at_once(
    app, admin_client: AdminClient,
) -> None:
    """Turning a wall's Intercom on or off tells its page to ask again who it
    can call (#242): the menu's entry follows in seconds, not at the page's
    next look minutes later. So does the microphone it needs arriving."""
    token = _wall(admin_client)
    page: list[dict] = []
    app.state.ctx.directives.subscribe("kitchen", page.append, kind="browser")
    asked = lambda: [d for d in page if d["type"] == "intercom"]  # noqa: E731
    # On, with no microphone heard of yet: nothing changed for the page.
    admin_client.put("/api/panels/kitchen/av", json={"intercom": True})
    assert asked() == []
    _report(admin_client, token, av=AV)
    assert asked() == [{"type": "intercom", "refresh": True}]
    # The same list again, and a setting that is not the intercom's: silence.
    _report(admin_client, token, av=AV)
    admin_client.put("/api/panels/kitchen/av", json={"microphone_volume": 20})
    assert len(asked()) == 1
    admin_client.put("/api/panels/kitchen/av", json={"intercom": False})
    assert len(asked()) == 2
    admin_client.put("/api/panels/kitchen/av", json={"intercom": True, "intercom_camera": True})
    assert len(asked()) == 3


def test_a_screen_sets_only_its_own_levels_and_never_its_devices(
    admin_client: AdminClient,
) -> None:
    token = _wall(admin_client)
    other = _wall(admin_client, "hall")
    _report(admin_client, token, av=AV)
    _report(admin_client, other, av=AV)
    with without_session(admin_client) as anon:
        # No key at all.
        assert anon.get(LEVELS).status_code in (401, 403)
        assert anon.put(LEVELS, json={"speaker_volume": 5}).status_code in (401, 403)
        theirs = as_panel(anon, other)
        assert anon.get(LEVELS, headers=theirs).status_code == 403
        assert anon.put(LEVELS, json={"speaker_volume": 5}, headers=theirs).status_code == 403
        mine = as_panel(anon, token)
        # Which device is used is not the board's: the field is not taken ...
        put = anon.put(LEVELS, json={"speaker": HDMI["id"], "speaker_volume": 5}, headers=mine)
        assert put.status_code == 200
        # ... and the admin's routes stay the admin's with a screen's key.
        assert anon.put("/api/panels/kitchen/av", json={"speaker": HDMI["id"]},
                        headers=mine).status_code in (401, 403)
        assert anon.get("/api/panels/kitchen/av", headers=mine).status_code in (401, 403)
    settings = admin_client.get("/api/panels/kitchen/av").json()["settings"]
    assert settings["speaker"] is None and settings["speaker_volume"] == 5
    assert admin_client.get("/api/panels/hall/av").json()["settings"] == DEFAULTS


def test_a_tablet_has_no_wall_levels(admin_client: AdminClient) -> None:
    token = _wall(admin_client, "hall")
    _report(admin_client, token, platform="android", plugged=True)
    assert admin_client.get("/api/panels/hall/av/levels").status_code == 422
    assert admin_client.put("/api/panels/hall/av/levels", json={"speaker_volume": 10}
                            ).status_code == 422
    assert admin_client.get("/api/panels/nobody/av/levels").status_code == 404


def _picture() -> bytes:
    """A real JPEG, red over blue: which way up it is can be read back."""
    import io

    from PIL import Image

    image = Image.new("RGB", (64, 48), (220, 20, 20))
    image.paste((20, 20, 220), (0, 24, 64, 48))
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=95)
    return out.getvalue()


def _top_is_red(jpeg: bytes) -> bool:
    import io

    from PIL import Image

    with Image.open(io.BytesIO(jpeg)) as image:
        red, _green, blue = image.convert("RGB").getpixel((32, 6))
    return red > blue


def test_the_still_of_a_camera_mounted_upside_down_is_turned(
    app, admin_client: AdminClient
) -> None:
    """#232: the stream is turned by the agent's encoder; the test's one still
    comes straight from the camera, so the server turns its pixels."""
    token = _wall(admin_client)
    sent = _attach(app)
    picture = _picture()

    def taken(sent_picture: bytes) -> bytes:
        asked = admin_client.post("/api/panels/kitchen/av/test", json={"test": "camera"})
        assert asked.status_code < 300, asked.text
        request_id = sent[-1]["id"]
        assert _agent_post(admin_client, token, f"/api/agent/av/still?id={request_id}",
                           headers={"Content-Type": "image/jpeg"}, content=sent_picture
                           ).status_code == 200
        _agent_post(admin_client, token, "/api/agent/av/result", json={
            "id": request_id, "test": "camera", "ok": True, "result": "ok",
            "device": "Acme Webcam"})
        return admin_client.get("/api/panels/kitchen/av/still").content

    # The right way up: the picture as the camera sent it, byte for byte.
    assert taken(picture) == picture
    assert admin_client.put("/api/panels/kitchen/camera", json={"upside_down": True}
                            ).status_code == 200
    turned = taken(picture)
    assert turned.startswith(b"\xff\xd8") and turned != picture
    assert _top_is_red(picture) and not _top_is_red(turned)
    # A picture nobody can read is kept as it came, not lost.
    assert taken(JPEG) == JPEG
