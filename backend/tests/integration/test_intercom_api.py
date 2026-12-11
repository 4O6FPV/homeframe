"""The intercom's routes end to end (api/intercom.py): a tablet that says it can
talk is offered rooms, rings another, the other answers with its own token, the
audio socket relays a frame, and a puck's clip is served once by its token.
A room's two tablets ring together and one answer stops the other; a person is
called where they are; a missed call is kept; a Guest screen does not call."""

from __future__ import annotations

import pytest
from starlette.websockets import WebSocketDisconnect

from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from homeframe.intercom.calls import intercom_of
from homeframe.models.panel import Room
from tests.conftest import AdminClient, without_session

CSRF = "test-csrf-value"


@pytest.fixture
def two_tablets(admin_client: AdminClient, app):
    ctx = app.state.ctx
    ctx.panels.save_room(Room(id="bedroom", name="Bedroom"))
    ctx.panels.save_room(Room(id="living_room", name="Living room"))
    tokens = {}
    for panel_id, room in (("bedside", "bedroom"), ("lounge", "living_room")):
        created = admin_client.post(
            "/api/panels", json={"id": panel_id, "name": panel_id.title(), "room_id": room}
        )
        assert created.status_code == 201, created.text
        tokens[panel_id] = created.json()["token"]
        # Standing in for the app's agent socket: `has_agent` is what can_talk reads.
        ctx.directives.subscribe(panel_id, lambda directive: None, kind="agent")
    with without_session(admin_client) as anon:
        for panel_id, token in tokens.items():
            reported = anon.post(
                "/api/agent/report",
                json={"platform": "android", "intercom": True},
                headers={"X-Panel-Token": token},
            )
            assert reported.status_code == 200, reported.text
    return admin_client, tokens


def as_panel(raw, token: str) -> dict:
    raw.cookies.set(CSRF_COOKIE_NAME, CSRF)
    return {"X-Panel-Token": token, CSRF_HEADER_NAME: CSRF}


def test_a_tablet_calls_another_and_the_audio_is_relayed(two_tablets) -> None:
    admin, tokens = two_tablets
    with without_session(admin) as anon:
        bedside = as_panel(anon, tokens["bedside"])
        lounge = as_panel(anon, tokens["lounge"])
        overview = anon.get("/api/intercom", headers=bedside).json()
        assert overview["can_call"] is True and overview["audio"] == "native"
        assert [r["target"] for r in overview["rooms"]] == ["room:living_room"]
        assert overview["can_answer"] is True and overview["missed"] == []

        placed = anon.post(
            "/api/intercom/calls", json={"target": "room:living_room"}, headers=bedside
        )
        assert placed.status_code == 200, placed.text
        call_id = placed.json()["id"]
        ringing = anon.get("/api/intercom", headers=lounge).json()["calls"]
        assert ringing[0]["state"] == "ringing" and ringing[0]["role"] == "callee"
        assert (
            anon.post(f"/api/intercom/calls/{call_id}/answer", headers=bedside).status_code == 409
        )
        answered = anon.post(f"/api/intercom/calls/{call_id}/answer", headers=lounge)
        assert answered.json()["state"] == "live"

        with (
            anon.websocket_connect(
                f"/api/intercom/ws?call={call_id}", headers={"X-Panel-Token": tokens["lounge"]}
            ) as lounge_ws,
            anon.websocket_connect(
                f"/api/intercom/ws?call={call_id}", headers={"X-Panel-Token": tokens["bedside"]}
            ) as bedside_ws,
        ):
            bedside_ws.send_bytes(b"\x10\x20" * 160)
            assert lounge_ws.receive_bytes() == b"\x10\x20" * 160
            hung = anon.post(f"/api/intercom/calls/{call_id}/hangup", headers=bedside)
            assert hung.json()["state"] == "ended"


def test_a_pi_without_a_microphone_cannot_call(admin_client: AdminClient, app) -> None:
    created = admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"})
    token = created.json()["token"]
    with without_session(admin_client) as anon:
        headers = as_panel(anon, token)
        assert anon.get("/api/intercom", headers=headers).json()["can_call"] is False
        refused = anon.post("/api/intercom/calls", json={"target": "room:bedroom"}, headers=headers)
        assert refused.status_code == 403


def test_a_clip_is_served_by_its_token_only(app, admin_client: AdminClient) -> None:
    service = intercom_of(app.state.ctx)
    service._clips["a" * 32] = (b"RIFFdataWAVE", service._clock() + 60)  # noqa: SLF001
    assert admin_client.get("/api/intercom/clips/" + "a" * 32 + ".wav").content == b"RIFFdataWAVE"
    assert admin_client.get("/api/intercom/clips/" + "b" * 32 + ".wav").status_code == 404
    assert admin_client.get("/api/intercom/clips/nope.wav").status_code == 404


def test_the_app_sends_a_message_with_its_device_token_alone(two_tablets) -> None:
    """The tablet app's native upload carries X-Panel-Token and nothing else:
    no CSRF pair, no cookie. A 403 there kept every message off the speakers
    (the bedside, 2026-11-03)."""
    admin, tokens = two_tablets
    with without_session(admin) as anon:
        anon.cookies.clear()
        sent = anon.post(
            "/api/intercom/calls/" + "0" * 16 + "/clip",
            content=b"RIFF0000WAVE",
            headers={"X-Panel-Token": tokens["bedside"], "Content-Type": "audio/wav"},
        )
        assert sent.status_code != 403, sent.text


def third_tablet(admin: AdminClient, app, tokens: dict) -> None:
    """A second tablet in the living room, its app connected."""
    created = admin.post(
        "/api/panels", json={"id": "lounge2", "name": "Lounge 2", "room_id": "living_room"}
    )
    assert created.status_code == 201, created.text
    tokens["lounge2"] = created.json()["token"]
    app.state.ctx.directives.subscribe("lounge2", lambda directive: None, kind="agent")
    with without_session(admin) as anon:
        reported = anon.post(
            "/api/agent/report",
            json={"platform": "android", "intercom": True},
            headers={"X-Panel-Token": tokens["lounge2"]},
        )
        assert reported.status_code == 200, reported.text


def test_two_screens_answer_and_the_second_is_told_it_was_answered_elsewhere(
    two_tablets, app
) -> None:
    admin, tokens = two_tablets
    third_tablet(admin, app, tokens)
    with without_session(admin) as anon:
        bedside = as_panel(anon, tokens["bedside"])
        lounge = as_panel(anon, tokens["lounge"])
        lounge2 = as_panel(anon, tokens["lounge2"])
        placed = anon.post(
            "/api/intercom/calls", json={"target": "room:living_room"}, headers=bedside
        ).json()
        assert placed["state"] == "ringing" and placed["peer"]["id"] == "room:living_room"
        for headers in (lounge, lounge2):
            calls = anon.get("/api/intercom", headers=headers).json()["calls"]
            assert [c["state"] for c in calls] == ["ringing"]
        first = anon.post(f"/api/intercom/calls/{placed['id']}/answer", headers=lounge2)
        assert first.status_code == 200 and first.json()["state"] == "live"
        second = anon.post(f"/api/intercom/calls/{placed['id']}/answer", headers=lounge)
        assert second.status_code == 409, second.text
        assert second.json()["detail"]["code"] == "answered_elsewhere"
        # The ringing stopped there: no call, and it is free to be called again.
        assert anon.get("/api/intercom", headers=lounge).json()["calls"] == []
        mine = anon.get("/api/intercom", headers=bedside).json()["calls"]
        assert mine[0]["state"] == "live" and mine[0]["peer"]["id"] == "panel:lounge2"
        # Its audio socket is refused; hanging up there changes nothing.
        with pytest.raises(Exception), anon.websocket_connect(  # noqa: B017, PT011
            f"/api/intercom/ws?call={placed['id']}",
            headers={"X-Panel-Token": tokens["lounge"]},
        ):
            pass
        late = anon.post(f"/api/intercom/calls/{placed['id']}/hangup", headers=lounge)
        assert late.json()["reason"] == "answered_elsewhere"
        assert anon.get("/api/intercom", headers=bedside).json()["calls"][0]["state"] == "live"


def test_a_call_given_up_is_missed_until_seen(two_tablets) -> None:
    admin, tokens = two_tablets
    with without_session(admin) as anon:
        bedside = as_panel(anon, tokens["bedside"])
        lounge = as_panel(anon, tokens["lounge"])
        placed = anon.post(
            "/api/intercom/calls", json={"target": "room:living_room"}, headers=bedside
        ).json()
        hung = anon.post(f"/api/intercom/calls/{placed['id']}/hangup", headers=bedside)
        assert hung.json()["reason"] == "withdrawn"
        missed = anon.get("/api/intercom", headers=lounge).json()["missed"]
        assert [(m["why"], m["target"], m["from"]["name"]) for m in missed] == [
            ("withdrawn", "room:bedroom", "Bedroom")
        ]
        assert anon.get("/api/intercom", headers=bedside).json()["missed"] == []
        seen = anon.post("/api/intercom/missed/seen", headers=lounge)
        assert seen.status_code == 200 and seen.json() == {"missed": []}
        assert anon.get("/api/intercom", headers=lounge).json()["missed"] == []


def test_a_person_is_called_in_the_room_they_are_in(two_tablets, app, monkeypatch) -> None:
    admin, tokens = two_tablets
    service = intercom_of(app.state.ctx)
    # Where is everyone's answer, standing in for the sensors behind it.
    monkeypatch.setattr(service, "_people", lambda: {"person.sam": "Sam"})
    where = {"person.sam": "living_room"}
    monkeypatch.setattr(service, "_room_of", lambda entity: where.get(entity))
    with without_session(admin) as anon:
        bedside = as_panel(anon, tokens["bedside"])
        lounge = as_panel(anon, tokens["lounge"])
        rooms = anon.get("/api/intercom", headers=bedside).json()["rooms"]
        sam = next(r for r in rooms if r["target"] == "person:person.sam")
        assert (sam["kind"], sam["name"], sam["how"], sam["via"], sam["where"]) == (
            "person", "Sam", "live", "room", "Living room"
        )
        placed = anon.post(
            "/api/intercom/calls", json={"target": "person:person.sam"}, headers=bedside
        )
        assert placed.status_code == 200, placed.text
        ringing = anon.get("/api/intercom", headers=lounge).json()["calls"]
        assert ringing[0]["state"] == "ringing"
        anon.post(f"/api/intercom/calls/{placed.json()['id']}/hangup", headers=bedside)
        # Out of the house with no phone signed in: nobody rings, and it says why.
        where["person.sam"] = "away"
        away = anon.post(
            "/api/intercom/calls", json={"target": "person:person.sam"}, headers=bedside
        )
        assert away.status_code == 404 and away.json()["detail"]["code"] == "away"
        unknown = anon.post(
            "/api/intercom/calls", json={"target": "person:person.nobody"}, headers=bedside
        )
        assert unknown.status_code == 404 and unknown.json()["detail"]["code"] == "nobody"


def test_a_guest_screen_answers_but_does_not_call(two_tablets, app) -> None:
    """Through the real permissions (docs/PERMISSIONS.md): the Guest profile on
    a screen takes its Intercom entry away and refuses a call from it; a call
    still rings there and is answered."""
    from homeframe.permissions.model import Assignment, PermissionsConfig

    admin, tokens = two_tablets
    app.state.ctx.permissions.save(
        PermissionsConfig(screens={"panel:lounge": Assignment(profile="guest")})
    )
    with without_session(admin) as anon:
        bedside = as_panel(anon, tokens["bedside"])
        lounge = as_panel(anon, tokens["lounge"])
        overview = anon.get("/api/intercom", headers=lounge).json()
        assert overview["can_call"] is False and overview["can_answer"] is True
        assert overview["rooms"] == []
        refused = anon.post(
            "/api/intercom/calls", json={"target": "room:bedroom"}, headers=lounge
        )
        assert refused.status_code == 403, refused.text
        assert refused.json()["detail"]["code"] == "not_permitted"
        placed = anon.post(
            "/api/intercom/calls", json={"target": "room:living_room"}, headers=bedside
        )
        assert placed.status_code == 200, placed.text
        answered = anon.post(f"/api/intercom/calls/{placed.json()['id']}/answer", headers=lounge)
        assert answered.status_code == 200 and answered.json()["state"] == "live"


def test_a_guest_profile_set_to_call_rooms_calls_and_restarts_keep_missed_calls(
    two_tablets, app
) -> None:
    """#197, through the real permissions and the real store: the Guest profile
    given "rooms and people" places a call (not to everyone); the call it gave
    up is a missed call that a new service on the same store still lists."""
    from homeframe.intercom.calls import Intercom
    from homeframe.permissions.model import Assignment, Options, PermissionsConfig

    admin, tokens = two_tablets
    ctx = app.state.ctx
    ctx.permissions.save(PermissionsConfig(
        screens={"panel:lounge": Assignment(profile="guest")},
        options={"guest": Options(intercom="rooms")},
    ))
    with without_session(admin) as anon:
        bedside = as_panel(anon, tokens["bedside"])
        lounge = as_panel(anon, tokens["lounge"])
        overview = anon.get("/api/intercom", headers=lounge).json()
        assert overview["can_call"] is True
        assert [r["target"] for r in overview["rooms"]] == ["room:bedroom"]
        everyone = anon.post("/api/intercom/calls", json={"target": "everyone"}, headers=lounge)
        assert everyone.status_code == 403, everyone.text
        assert everyone.json()["detail"]["code"] == "not_permitted"
        placed = anon.post("/api/intercom/calls", json={"target": "room:bedroom"}, headers=lounge)
        assert placed.status_code == 200, placed.text
        gone = anon.post(f"/api/intercom/calls/{placed.json()['id']}/hangup", headers=lounge)
        assert gone.status_code == 200, gone.text
        missed = anon.get("/api/intercom", headers=bedside).json()["missed"]
        assert [(m["why"], m["target"]) for m in missed] == [("withdrawn", "room:living_room")]
        # The server restarts: what it kept is read back from the store.
        restarted = Intercom(ctx)
        end = restarted.screen_end(ctx.panels.get("bedside"))
        assert restarted.missed(end) == missed
        seen = anon.post("/api/intercom/missed/seen", headers=bedside)
        assert seen.status_code == 200 and seen.json() == {"missed": []}
        assert Intercom(ctx).missed(end) == []


def test_a_wall_with_its_intercom_on_calls_a_tablet_and_its_camera_is_relayed(
    two_tablets, app,
) -> None:
    """#242: a wall is offered nothing until its intercom is on; then its page
    does the audio, a message is taken with its cookie alone, and with the
    camera on too its pictures reach the other end's page and nobody else."""
    admin, tokens = two_tablets
    ctx = app.state.ctx
    ctx.panels.save_room(Room(id="kitchen", name="Kitchen"))
    created = admin.post(
        "/api/panels", json={"id": "wall", "name": "Kitchen wall", "room_id": "kitchen"}
    )
    token = created.json()["token"]
    heard: list[dict] = []
    ctx.directives.subscribe("wall", heard.append, kind="agent")
    ctx.directives.subscribe("wall", lambda directive: None, kind="browser")
    # The bedside's page, which would show the picture.
    ctx.directives.subscribe("bedside", lambda directive: None, kind="browser")
    ctx.av["wall"] = {"devices": {
        "audio": {"ok": True, "inputs": [{"id": "mic", "name": "Mic"}], "outputs": []},
        "cameras": [{"id": "cam", "name": "Cam"}],
    }}
    with without_session(admin) as anon:
        wall = as_panel(anon, token)
        assert anon.get("/api/intercom", headers=wall).json()["can_call"] is False
    saved = admin.put("/api/panels/wall/av", json={"intercom": True, "intercom_camera": True})
    assert saved.status_code == 200, saved.text
    assert saved.json()["settings"]["intercom"] is True
    assert saved.json()["settings"]["intercom_camera"] is True
    # The agent's own settings do not carry the page's.
    served = [d for d in heard if d["type"] == "av"][-1]["settings"]
    assert "intercom" not in served and "intercom_camera" not in served
    with without_session(admin) as anon:
        wall = as_panel(anon, token)
        bedside = as_panel(anon, tokens["bedside"])
        overview = anon.get("/api/intercom", headers=wall).json()
        assert overview["can_call"] is True and overview["audio"] == "browser"
        call_id = anon.post(
            "/api/intercom/calls", json={"target": "room:bedroom"}, headers=wall
        ).json()["id"]
        # Ringing: nothing to send pictures to yet.
        with pytest.raises(WebSocketDisconnect), anon.websocket_connect(
            f"/api/intercom/video?call={call_id}", headers={"X-Panel-Token": token}
        ):
            pass
        answered = anon.post(f"/api/intercom/calls/{call_id}/answer", headers=bedside).json()
        assert answered["video"] == {"send": False, "receive": True, "upside_down": False}
        assert [d["seconds"] for d in heard if d["type"] == "camera_hold"] == [45]
        jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 32
        with (
            anon.websocket_connect(
                f"/api/intercom/video?call={call_id}", headers={"X-Panel-Token": tokens["bedside"]}
            ) as bedside_video,
            anon.websocket_connect(
                f"/api/intercom/video?call={call_id}", headers={"X-Panel-Token": token}
            ) as wall_video,
        ):
            wall_video.send_bytes(b"not a picture")
            wall_video.send_bytes(jpeg)
            assert bedside_video.receive_bytes() == jpeg
            hung = anon.post(f"/api/intercom/calls/{call_id}/hangup", headers=wall)
            assert hung.json()["state"] == "ended"
        assert [d["seconds"] for d in heard if d["type"] == "camera_hold"][-1] == 0


def test_a_quick_reply_is_said_at_the_door_through_the_route(two_tablets, app) -> None:
    """`POST /calls/{id}/door-reply` (#211): its own route, not the generic
    action's; the speaker here is a stand-in, never Home Assistant."""
    admin, tokens = two_tablets
    ctx = app.state.ctx
    # A door rings a page: the screens' pages are open.
    for panel_id in tokens:
        ctx.directives.subscribe(panel_id, lambda directive: None, kind="browser")
    said: list[tuple[str, str]] = []

    async def say(words: str, by: str) -> None:
        said.append((words, by))

    service = intercom_of(ctx)
    call = service.ring_door(
        service.door_end("event.front_door_doorbell", "the front door"),
        place="the front door", replies=["Be right there", "No thanks"], say=say)
    assert call is not None
    with without_session(admin) as anon:
        bedside = as_panel(anon, tokens["bedside"])
        ringing = anon.get("/api/intercom", headers=bedside).json()["calls"]
        assert ringing[0]["door"]["replies"] == ["Be right there", "No thanks"]
        path = f"/api/intercom/calls/{call.id}/door-reply"
        sent = anon.post(path, json={"reply": 1}, headers=bedside)
        assert sent.status_code == 200, sent.text
        assert sent.json()["state"] == "ringing"
        assert sent.json()["door"]["said"]["text"] == "No thanks"
        assert said == [("No thanks", "panel:bedside")]
        # Straight after, from another screen: one at a time.
        again = anon.post(path, json={"reply": 0}, headers=as_panel(anon, tokens["lounge"]))
        assert again.status_code == 429 and again.json()["detail"]["code"] == "too_soon"
        assert anon.post(path, json={}, headers=bedside).status_code == 422
        # Nobody without a screen or a sign-in speaks at the door.
        assert anon.post(path, json={"reply": 0}).status_code in (401, 403)
    assert len(said) == 1


def test_a_tablet_with_its_camera_on_sends_it_through_the_app_socket(two_tablets, app) -> None:
    """#242: a tablet's switch is the panel's own (`intercom_camera`, off as it
    comes); with it on and an app that can, the app's send-only socket carries
    the pictures to the other end's page, and Stop camera is an action."""
    admin, tokens = two_tablets
    ctx = app.state.ctx
    assert admin.get("/api/panels/bedside").json()["intercom_camera"] is False
    saved = admin.patch("/api/panels/bedside", json={"intercom_camera": True})
    assert saved.status_code == 200, saved.text
    assert saved.json()["intercom_camera"] is True
    for panel_id in ("bedside", "lounge"):
        ctx.directives.subscribe(panel_id, lambda directive: None, kind="browser")
    jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 32
    with without_session(admin) as anon:
        bedside = as_panel(anon, tokens["bedside"])
        lounge = as_panel(anon, tokens["lounge"])
        reported = anon.post(
            "/api/agent/report",
            json={"platform": "android", "intercom": True, "intercom_camera": True},
            headers={"X-Panel-Token": tokens["bedside"]},
        )
        assert reported.status_code == 200, reported.text
        call_id = anon.post(
            "/api/intercom/calls", json={"target": "room:living_room"}, headers=bedside
        ).json()["id"]
        answered = anon.post(f"/api/intercom/calls/{call_id}/answer", headers=lounge).json()
        assert answered["video"] == {"send": False, "receive": True, "upside_down": False}
        # The lounge's app has no camera in this call: no send-only socket for it.
        with pytest.raises(WebSocketDisconnect), anon.websocket_connect(
            f"/api/intercom/video?call={call_id}&send=1",
            headers={"X-Panel-Token": tokens["lounge"]},
        ):
            pass
        with (
            anon.websocket_connect(
                f"/api/intercom/video?call={call_id}", headers={"X-Panel-Token": tokens["lounge"]}
            ) as lounge_page,
            anon.websocket_connect(
                f"/api/intercom/video?call={call_id}&send=1",
                headers={"X-Panel-Token": tokens["bedside"]},
            ) as bedside_app,
        ):
            bedside_app.send_bytes(jpeg)
            assert lounge_page.receive_bytes() == jpeg
            off = anon.post(f"/api/intercom/calls/{call_id}/camera_off", headers=bedside)
            assert off.status_code == 200, off.text
            assert off.json()["video"] == {
                "send": True, "receive": False, "upside_down": False, "native": True, "off": True}
            on = anon.post(f"/api/intercom/calls/{call_id}/camera_on", headers=bedside)
            assert on.json()["video"]["off"] is False
            hung = anon.post(f"/api/intercom/calls/{call_id}/hangup", headers=bedside)
            assert hung.json()["state"] == "ended"
