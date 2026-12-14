"""The iPhone and iPad app (ios-app/, in development) on the agent protocol.

It pairs by code as the Android app does and says `platform: "ios"`. Pinned:

- an `ios` report is kept and served like a tablet's (battery, charger, app
  version), and the screen is a tablet to the admin, never a Pi;
- nothing of the Linux agent's is served to it (rotation, the house's time
  zone, the agent update), and nothing only an Android tablet has (display
  care, the speaker);
- it can be a voice satellite as a tablet can: the same setting, served as
  `voice`, off by default, with the tablet's wake words and wake sensitivity
  (#267, #275), a change pushed at once;
- a platform word the server does not know is "not said": the heartbeat is
  taken, never refused;
- pairing with `platform: "ios"` makes the record an iOS device's from the
  start, named an iPhone or an iPad by its `form`;
- it has the Android app's two uses, by the same fields and routes: a room's
  screen, or someone's own app, switched without pairing again;
- Guided Access is the lock it reports (`lockdown: "guided_access"`).
"""

from __future__ import annotations

from tests.conftest import AdminClient, without_session

IOS = {
    "platform": "ios",
    "screen_state": "on",
    "brightness": 80,
    "agent_version": "0.1.0",
    "battery": 71,
    "plugged": True,
    "charging": True,
    "app_foreground": True,
    "touched": False,
}


def _panel(admin: AdminClient, panel_id: str = "hall") -> str:
    assert admin.post("/api/panels", json={"id": panel_id, "name": "Hall iPad"}).status_code == 201
    return admin.post(f"/api/panels/{panel_id}/token").json()["token"]


def _report(admin: AdminClient, token: str, **body) -> dict:
    with without_session(admin) as anon:
        response = anon.post("/api/agent/report", json=body, headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def test_an_ios_report_is_kept_and_served_as_a_tablet(admin_client: AdminClient) -> None:
    token = _panel(admin_client)
    _report(admin_client, token, **IOS)
    panel = admin_client.get("/api/panels/hall").json()
    assert panel["kind"] == "agent"
    assert panel["platform"] == "ios"
    seen = panel["android"]
    assert seen["platform"] == "ios"
    assert seen["battery"] == 71 and seen["plugged"] is True and seen["charging"] is True
    assert seen["app_foreground"] is True and seen["lockdown"] is None
    assert seen["reported_at"]
    assert panel["health"]["agent_version"] == "0.1.0"


def test_the_ipad_is_served_neither_a_pi_s_keys_nor_an_android_tablet_s(
    admin_client: AdminClient,
) -> None:
    token = _panel(admin_client)
    reply = _report(admin_client, token, **IOS)
    assert reply["ok"] is True and reply["kiosk_path"] == "/panel"
    # A Pi's: which way up, the house's zone, the agent's own update.
    for key in ("rotation", "timezone", "discovery"):
        assert key not in reply, key
    with without_session(admin_client) as anon:
        config = anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()
    assert config["kiosk_path"] == "/panel" and config["heartbeat_seconds"] == 30
    for key in ("rotation", "timezone", "display", "volume", "camera"):
        assert key not in config, key
    # The hidden exit's PIN is the app's on either system (null: none set).
    assert "exit_pin" in config


def test_the_ipad_can_be_a_voice_satellite_as_a_tablet_can(admin_client: AdminClient) -> None:
    """The tablet's setting and route (panels/android.py `set_voice`), served
    as the tablet's `voice`: off until an admin turns it on."""
    token = _panel(admin_client)
    _report(admin_client, token, **IOS)
    with without_session(admin_client) as anon:
        served = anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()["voice"]
    assert served["enabled"] is False and served["device_name"] == "homeframe-hall"
    for url in ("/api/panels/hall/android/voice", "/api/panels/hall/voice"):
        saved = admin_client.put(url, json={"enabled": True})
        assert saved.status_code == 200, saved.text
        assert saved.json()["enabled"] is True
    with without_session(admin_client) as anon:
        served = anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()["voice"]
        assert served["enabled"] is True
        # The admin's, as for a tablet: never the device's own key.
        refused = anon.put("/api/panels/hall/voice", json={"enabled": False},
                           headers={"X-Panel-Token": token})
        assert refused.status_code in (401, 403)
    # What the app says of its satellite is taken, as a tablet's is.
    _report(admin_client, token, **IOS,
            voice={"state": "idle", "connected": False, "muted": False})


def test_the_ipad_gets_the_tablets_wake_words_and_sensitivity(
    app, admin_client: AdminClient,
) -> None:
    """The app runs the tablet's wake word detector (#267): the words and the
    sensitivity (#275) are the tablet's settings, served as `voice`, and a
    change asks the app to read its config again."""
    token = _panel(admin_client)
    _report(admin_client, token, **IOS)
    sent = []
    app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")

    def served() -> dict:
        with without_session(admin_client) as anon:
            return anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()["voice"]

    assert served()["sensitivity"] is None
    saved = admin_client.put("/api/panels/hall/android/voice", json={
        "wake_word": "hey_jarvis", "second_wake_word": None, "sensitivity": "most"})
    assert saved.status_code == 200, saved.text
    voice = served()
    words = (voice["wake_word"], voice["second_wake_word"], voice["sensitivity"])
    assert words == ("hey_jarvis", None, "most")
    assert sent == [{"type": "agent_config"}]
    admin_client.put("/api/panels/hall/android/voice", json={"sensitivity": None})
    assert served()["sensitivity"] is None


def test_the_ipad_can_be_a_music_assistant_speaker_as_a_tablet_can(
    admin_client: AdminClient,
) -> None:
    """The tablet's speaker setting and route (panels/android.py
    `set_speaker`), served as `speaker`; what the app's Sendspin player says
    in its report is shown to the admin, as a tablet's is."""
    token = _panel(admin_client)
    _report(admin_client, token, **IOS)
    with without_session(admin_client) as anon:
        served = anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()["speaker"]
    assert served == {
        "enabled": False, "server_url": None, "duck": True, "player_name": "Hall iPad",
    }
    saved = admin_client.put("/api/panels/hall/android/speaker", json={"enabled": True})
    assert saved.status_code == 200, saved.text
    with without_session(admin_client) as anon:
        served = anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()["speaker"]
    assert served["enabled"] is True
    assert admin_client.get("/api/panels/hall").json()["speaker_status"] is None
    _report(admin_client, token, **IOS, speaker={"state": "playing", "server": "Home music"})
    status = admin_client.get("/api/panels/hall").json()["speaker_status"]
    assert (status["state"], status["server"]) == ("playing", "Home music")


def test_the_ipad_app_is_never_asked_for_the_pi_agent_s_version(
    admin_client: AdminClient, monkeypatch, capsys
) -> None:
    from homeframe.api import agent as agent_api

    monkeypatch.setattr(agent_api, "shipped_agent_version", lambda: "0.9.9")
    monkeypatch.setattr(agent_api, "_version_warned", set())
    token = _panel(admin_client)
    capsys.readouterr()
    reply = _report(admin_client, token, **IOS)
    logged = capsys.readouterr()
    assert "agent_version_stale" not in logged.out + logged.err
    # Nor is it offered the agent's update in the reply.
    assert "update" not in reply


def test_a_platform_nobody_knows_is_not_said_and_the_report_is_taken(
    admin_client: AdminClient,
) -> None:
    token = _panel(admin_client)
    reply = _report(admin_client, token, platform="visionos", screen_state="on", battery=50)
    assert reply["ok"] is True
    panel = admin_client.get("/api/panels/hall").json()
    assert panel["android"] is None
    assert panel["agent_last_seen"]


def test_an_ipad_cannot_be_turned_from_the_admin(admin_client: AdminClient) -> None:
    token = _panel(admin_client)
    _report(admin_client, token, **IOS)
    refused = admin_client.patch("/api/panels/hall", json={"rotation": "90"})
    assert refused.status_code in (400, 422), refused.text
    assert "iPad" in refused.text


def _start(client, **body) -> dict:
    response = client.post("/api/pair/start", json={"kind": "tablet", "label": "iPad", **body})
    assert response.status_code == 200, response.text
    return response.json()


def test_pairing_as_ios_makes_an_ipad_from_the_start(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        started = _start(raw, platform="ios", form="tablet", use="room")
    seen = admin_client.post("/api/pair/lookup", json={"code": started["code"]}).json()
    assert seen["platform"] == "ios"
    # Named for what it is, not as the Android app.
    assert seen["kind_label"] == "The Homeframe app (iPad)"
    claimed = admin_client.post(
        "/api/pair/claim", json={"code": started["code"], "id": "den", "name": "Den iPad"}
    )
    assert claimed.status_code == 200, claimed.text
    with without_session(admin_client) as raw:
        body = raw.post(
            "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": started["secret"]}
        ).json()
    assert body["status"] == "paired" and body["panel_id"] == "den"
    assert body["token"] and body["discovery_secret"] and body["use"] == "room"
    panel = admin_client.get("/api/panels/den").json()
    assert panel["platform"] == "ios" and panel["form"] == "tablet"


def test_an_iphone_pairs_as_someone_s_own_app_and_switches_without_pairing_again(
    admin_client: AdminClient,
) -> None:
    """The app's two uses (#90) are the same on iOS as on Android: the same
    fields, the same routes, the same key either way."""
    with without_session(admin_client) as raw:
        started = _start(raw, platform="ios", form="phone", use="personal")
    seen = admin_client.post("/api/pair/lookup", json={"code": started["code"]}).json()
    assert seen["kind_label"] == "The Homeframe app (iPhone)"
    assert seen["use"] == "personal" and seen["form"] == "phone"
    made = admin_client.post(
        "/api/users", json={"id": "sam", "name": "Sam", "password": "a-perfectly-fine-password"}
    )
    assert made.status_code == 201, made.text
    claimed = admin_client.post(
        "/api/pair/claim",
        json={"code": started["code"], "id": "sams", "name": "Sam's iPhone", "use": "personal",
              "user_id": "sam"},
    )
    assert claimed.status_code == 200, claimed.text
    with without_session(admin_client) as raw:
        body = raw.post(
            "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": started["secret"]}
        ).json()
        assert body["status"] == "paired" and body["use"] == "personal"
        key = {"X-Panel-Token": body["token"]}
        mine = raw.get("/api/agent/personal?form=phone", headers=key)
        assert mine.status_code == 200, mine.text
        assert mine.json()["use"] == "personal" and mine.json()["person"]["name"] == "Sam"
    panel = admin_client.get("/api/panels/sams").json()
    assert panel["platform"] == "ios" and panel["form"] == "phone"
    assert panel["use"] == "personal" and panel["user_id"] == "sam"

    # Kiosk mode from the app's own settings, and back: the key is kept.
    with without_session(admin_client) as raw:
        room = raw.post("/api/agent/use", json={"use": "room"}, headers=key)
        assert room.status_code == 200 and room.json()["use"] == "room"
        assert raw.get("/api/agent/config", headers=key).json()["use"] == "room"
    assert admin_client.get("/api/panels/sams").json()["use"] == "room"
    with without_session(admin_client) as raw:
        back = raw.post("/api/agent/use", json={"use": "personal"}, headers=key)
        assert back.status_code == 200 and back.json()["use"] == "personal"


def test_guided_access_is_the_lock_an_ios_screen_reports(admin_client: AdminClient) -> None:
    token = _panel(admin_client)
    _report(admin_client, token, **IOS, lockdown="guided_access")
    assert admin_client.get("/api/panels/hall").json()["android"]["lockdown"] == "guided_access"
    _report(admin_client, token, **IOS, lockdown="none")
    assert admin_client.get("/api/panels/hall").json()["android"]["lockdown"] == "none"


def test_a_platform_word_not_known_at_pairing_is_the_android_app(
    admin_client: AdminClient,
) -> None:
    with without_session(admin_client) as raw:
        started = _start(raw, platform="toaster")
    seen = admin_client.post("/api/pair/lookup", json={"code": started["code"]}).json()
    assert "platform" not in seen
    admin_client.post("/api/pair/claim", json={"code": started["code"], "id": "tab", "name": "Tab"})
    assert admin_client.get("/api/panels/tab").json()["platform"] == "android"


def test_the_app_gives_its_apple_push_token_and_hears_whether_it_is_used(
    admin_client: AdminClient, app
) -> None:
    """`POST /api/agent/personal/push` (messages/apns.py): kept for someone's own
    app, and `enabled` is false on a server with no APNs key, which is every
    server unless it is given one. A room's screen has no notifications."""
    from tests.integration.test_personal_app import _pair, _sam

    _sam(admin_client)
    token = _pair(
        admin_client,
        "personal",
        {"id": "sams-iphone", "name": "Sam's iPhone", "use": "personal", "user_id": "sam"},
        form="phone",
    )["delivered"]["token"]
    headers = {"X-Panel-Token": token}
    body = {"provider": "apns", "token": "0f" * 32, "environment": "development",
            "topic": "app.homeframe.ios"}
    with without_session(admin_client) as raw:
        answer = raw.post("/api/agent/personal/push", headers=headers, json=body)
        assert answer.status_code == 200, answer.text
        assert answer.json() == {"ok": True, "enabled": False}
        for bad in ({**body, "token": "not-hex"}, {**body, "provider": "fcm"},
                    {**body, "environment": "test"}):
            answer = raw.post("/api/agent/personal/push", headers=headers, json=bad)
            assert answer.status_code == 422
        assert raw.post("/api/agent/personal/push", json=body).status_code == 401
    from homeframe.messages.service import messages_of

    device = messages_of(app.state.ctx).apns.device("sams-iphone")
    assert device["token"] == "0f" * 32 and device["environment"] == "development"

    room = _panel(admin_client, "hall")
    with without_session(admin_client) as raw:
        refused = raw.post("/api/agent/personal/push", headers={"X-Panel-Token": room}, json=body)
    assert refused.status_code == 409
