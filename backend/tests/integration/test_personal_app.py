"""The Homeframe app as someone's personal app (#90, panels/personal.py).

The app pairs to a person instead of a room: it shows their board, is their
phone for messages, polls an inbox for notifications, and can be switched to a
room's screen and back, from the app or the admin, with the same key.
"""

from __future__ import annotations

import asyncio
from typing import Any

from homeframe.messages import world
from homeframe.panels import personal
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board

PASSWORD = "a-perfectly-fine-password"


def _board(admin: AdminClient, board_id: str, **extra: Any) -> None:
    assert (
        admin.put(f"/api/dashboards/{board_id}", json=window_board(board_id, **extra)).status_code
        == 200
    )
    assert (
        admin.post(f"/api/dashboards/{board_id}/publish", params={"force": True}).status_code == 200
    )


def _sam(admin: AdminClient) -> None:
    _board(admin, "sams-phone")
    made = admin.post(
        "/api/users",
        json={
            "id": "sam",
            "name": "Sam",
            "password": PASSWORD,
            "person_entity_id": "person.sam",
            "dashboard_id": "sams-phone",
        },
    )
    assert made.status_code == 201, made.text


def _pair(
    admin: AdminClient, use: str | None, claim: dict[str, Any], form: str | None = None
) -> dict[str, Any]:
    with without_session(admin) as raw:
        started = raw.post(
            "/api/pair/start",
            json={
                "kind": "tablet",
                "label": "Pixel 8",
                **({"use": use} if use else {}),
                **({"form": form} if form else {}),
            },
        ).json()
    looked = admin.post("/api/pair/lookup", json={"code": started["code"]}).json()
    claimed = admin.post("/api/pair/claim", json={"code": started["code"], **claim})
    with without_session(admin) as raw:
        delivered = (
            raw.post(
                "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": started["secret"]}
            ).json()
            if claimed.status_code == 200
            else None
        )
    return {"looked": looked, "claimed": claimed, "delivered": delivered}


def test_the_app_pairs_to_a_person_and_shows_their_board(admin_client: AdminClient, app) -> None:
    _sam(admin_client)
    _board(admin_client, "kitchen")
    paired = _pair(
        admin_client,
        "personal",
        {
            "id": "sams-pixel",
            "name": "Sam's Pixel",
            "use": "personal",
            "user_id": "sam",
            # A room and a board said by mistake are not a personal app's.
            "room_id": "kitchen",
            "dashboard_id": "kitchen",
        },
    )
    assert paired["looked"]["use"] == "personal", "the admin sees what the app was chosen for"
    assert paired["claimed"].status_code == 200, paired["claimed"].text
    assert "starter" not in paired["claimed"].json(), "someone's own app gets no starter board"
    token = paired["delivered"]["token"]
    assert paired["delivered"]["use"] == "personal"

    panel = app.state.ctx.panels.get("sams-pixel")
    assert (panel.use, panel.user_id, panel.room_id, panel.dashboard_id) == (
        "personal",
        "sam",
        None,
        None,
    )
    listed = admin_client.get("/api/panels/sams-pixel").json()
    assert listed["use"] == "personal" and listed["user_id"] == "sam"

    with without_session(admin_client) as raw:
        shown = raw.get("/panel", headers={"X-Panel-Token": token}, follow_redirects=False)
        assert shown.status_code == 303 and shown.headers["location"] == "/dashboards/sams-phone"
        config = raw.get("/api/agent/config", headers={"X-Panel-Token": token}).json()
    assert config["use"] == "personal"
    assert config["person"] == {"name": "Sam", "user_id": "sam"}


def test_personal_needs_someone_and_only_the_app_can_be_personal(admin_client: AdminClient) -> None:
    _sam(admin_client)
    nobody = _pair(admin_client, "personal", {"id": "p1", "name": "P1", "use": "personal"})
    assert nobody["claimed"].status_code == 422
    with without_session(admin_client) as raw:
        started = raw.post("/api/pair/start", json={"kind": "browser", "use": "personal"}).json()
    looked = admin_client.post("/api/pair/lookup", json={"code": started["code"]}).json()
    assert "use" not in looked, "a browser was never asked"
    refused = admin_client.post(
        "/api/pair/claim",
        json={
            "code": started["code"],
            "id": "b1",
            "name": "B1",
            "use": "personal",
            "user_id": "sam",
        },
    )
    assert refused.status_code == 422


def test_inbox_use_switch_and_tile_from_the_app(admin_client: AdminClient, app) -> None:
    _sam(admin_client)
    _board(admin_client, "kitchen")
    token = _pair(
        admin_client,
        "personal",
        {"id": "sams-pixel", "name": "Sam's Pixel", "use": "personal", "user_id": "sam"},
    )["delivered"]["token"]
    headers = {"X-Panel-Token": token}
    with without_session(admin_client) as raw:
        inbox = raw.get("/api/agent/personal", headers=headers)
        assert inbox.status_code == 200, inbox.text
        assert inbox.json()["use"] == "personal" and inbox.json()["messages"] == []

        # The app's own settings: a room's screen, then its person's app again.
        assert (
            raw.post("/api/agent/use", headers=headers, json={"use": "room"}).json()["use"]
            == "room"
        )
        assert app.state.ctx.panels.get("sams-pixel").use == "room"
        assert raw.get("/api/agent/personal", headers=headers).json() == {
            "use": "room",
            "person": None,
            "public_url": None,
        }
        assert (
            raw.post("/api/agent/use", headers=headers, json={"use": "personal"}).json()["use"]
            == "personal"
        )

        # A tile never runs a lock, whatever it is asked.
        assert (
            raw.post(
                "/api/agent/tile", headers=headers, json={"entity_id": "lock.front"}
            ).status_code
            == 422
        )
        assert raw.get("/api/agent/personal").status_code == 401


def test_a_personal_phone_checks_in_and_the_admin_calls_it_a_phone(
    admin_client: AdminClient, app
) -> None:
    """A personal phone read "Tablet" and "Needs attention: the
    Homeframe service on the tablet has stopped": a personal app has no room
    service, it checks in through its closed-app poll."""
    _sam(admin_client)
    token = _pair(
        admin_client,
        "personal",
        {"id": "sams-pixel", "name": "Sam's Pixel", "use": "personal", "user_id": "sam"},
        form="phone",
    )["delivered"]["token"]
    ctx = app.state.ctx
    assert ctx.panels.get("sams-pixel").form == "phone"
    assert ctx.panels.get("sams-pixel").personal_last_seen is None

    def mine() -> dict[str, Any]:
        screens = admin_client.get("/api/status").json()["screens"]
        return next(s for s in screens if s["id"] == "sams-pixel")

    assert mine()["kind"] == "phone" and mine()["status"]["state"] == "setup"
    with without_session(admin_client) as raw:
        polled = raw.get("/api/agent/personal", headers={"X-Panel-Token": token})
        assert polled.status_code == 200, polled.text
    assert ctx.panels.get("sams-pixel").personal_last_seen is not None
    status = mine()["status"]
    assert (status["state"], status["tone"]) == ("working", "ok")
    assert status["detail"] == "Checks in from Sam’s phone."
    assert admin_client.get("/api/panels/sams-pixel").json()["personal_last_seen"]

    # The app may say what it runs on; a word it does not know is refused.
    with without_session(admin_client) as raw:
        headers = {"X-Panel-Token": token}
        said = raw.get("/api/agent/personal", headers=headers, params={"form": "tablet"})
        assert said.status_code == 200, said.text
        assert ctx.panels.get("sams-pixel").form == "tablet"
        assert (
            raw.get(
                "/api/agent/personal", headers=headers, params={"form": "toaster"}
            ).status_code
            == 422
        )


def test_a_room_tablet_cannot_become_personal_with_nobody(admin_client: AdminClient) -> None:
    token = _pair(admin_client, "room", {"id": "hall", "name": "Hall", "use": "room"})["delivered"][
        "token"
    ]
    with without_session(admin_client) as raw:
        answer = raw.post(
            "/api/agent/use", headers={"X-Panel-Token": token}, json={"use": "personal"}
        )
    assert answer.status_code == 409
    assert "choose whose app" in answer.json()["detail"]


def test_the_admin_switches_it_and_removing_the_person_removes_it(
    admin_client: AdminClient, app
) -> None:
    _sam(admin_client)
    _board(admin_client, "kitchen")
    _pair(
        admin_client,
        "room",
        {"id": "hall", "name": "Hall", "use": "room", "dashboard_id": "kitchen"},
    )
    nobody = admin_client.patch("/api/panels/hall", json={"use": "personal"})
    assert nobody.status_code == 422
    moved = admin_client.patch("/api/panels/hall", json={"use": "personal", "user_id": "sam"})
    assert moved.status_code == 200, moved.text
    assert moved.json()["use"] == "personal"
    assert (
        app.state.ctx.presence.choose_for_panel(app.state.ctx.panels.get("hall")).board_id
        == "sams-phone"
    )
    back = admin_client.patch("/api/panels/hall", json={"use": "room"})
    assert back.json()["use"] == "room" and back.json()["user_id"] == "sam", (
        "who is kept for next time"
    )
    assert (
        app.state.ctx.presence.choose_for_panel(app.state.ctx.panels.get("hall")).board_id
        == "kitchen"
    )

    admin_client.patch("/api/panels/hall", json={"use": "personal"})
    assert admin_client.delete("/api/users/sam").status_code == 200
    assert app.state.ctx.panels.get("hall") is None


def test_a_personal_app_is_its_persons_phone_for_messages(admin_client: AdminClient, app) -> None:
    _sam(admin_client)
    _pair(
        admin_client,
        "personal",
        {"id": "sams-pixel", "name": "Sam's Pixel", "use": "personal", "user_id": "sam"},
    )
    ctx = app.state.ctx
    # Its page open: still a phone, never one of the house's screens.
    ctx.directives._kinds["sams-pixel"] = ["browser"]  # noqa: SLF001 - the bus's own record
    house = world.gather(ctx, people=[("person.sam", "Sam")], rooms={}, privacy="away")
    assert "sams-pixel" in house.people["person.sam"].phones
    assert all(screen.key != "sams-pixel" for screen in house.screens)


def test_tile_refusal_reads_what_a_scene_holds() -> None:
    states = {
        "scene.goodnight": {
            "attributes": {"friendly_name": "Goodnight", "entity_id": ["light.hall"]}
        },
        "scene.leaving": {"attributes": {"friendly_name": "Leaving", "entity_id": ["lock.front"]}},
        "scene.shut": {"attributes": {"friendly_name": "Shut", "entity_id": ["cover.big_door"]}},
        "cover.big_door": {"attributes": {"device_class": "garage"}},
        "script.lock_up": {"attributes": {"friendly_name": "Lock up"}},
        "script.movie": {"attributes": {"friendly_name": "Movie time"}},
        "lock.front": {"attributes": {}},
    }
    assert personal.tile_refusal(states, "scene.goodnight") is None
    assert personal.tile_refusal(states, "script.movie") is None
    assert personal.tile_refusal(states, "scene.leaving")
    assert personal.tile_refusal(states, "scene.shut")
    assert personal.tile_refusal(states, "script.lock_up")
    assert personal.tile_refusal(states, "lock.front")
    assert personal.tile_refusal(states, "scene.unknown")


def test_run_tile_calls_only_what_it_may() -> None:
    called: list[tuple[str, str, dict, str]] = []

    class Ha:
        async def send_command(self, kind: str, **payload: Any) -> Any:
            assert kind == "get_states", "every call goes through the funnel"
            return [
                {"entity_id": "scene.goodnight", "attributes": {"friendly_name": "Goodnight"}},
                {"entity_id": "script.disarm", "attributes": {"friendly_name": "Disarm"}},
            ]

    class Result:
        ok = True
        error = None

    class Services:
        async def call(self, domain: str, service: str, *, target: dict, caller: str) -> Result:
            called.append((domain, service, target, caller))
            return Result()

    class Ctx:
        ha = Ha()
        services = Services()

    assert asyncio.run(personal.run_tile(Ctx(), "scene.goodnight", "panel:p")) is None
    assert called == [("scene", "turn_on", {"entity_id": "scene.goodnight"}, "panel:p")]
    assert asyncio.run(personal.run_tile(Ctx(), "script.disarm", "panel:p"))
    assert len(called) == 1
    choices = asyncio.run(personal.tile_choices(Ctx()))
    assert choices == [{"entity_id": "scene.goodnight", "name": "Goodnight"}]


def test_a_kids_personal_app_follows_the_kid_profile(admin_client: AdminClient, app) -> None:
    _sam(admin_client)
    token = _pair(
        admin_client,
        "personal",
        {"id": "sams-pixel", "name": "Sam's Pixel", "use": "personal", "user_id": "sam"},
    )["delivered"]["token"]
    current = admin_client.get("/api/permissions").json()["config"]
    saved = admin_client.put(
        "/api/permissions", json={**current, "people": {"person_sam": {"profile": "kid"}}}
    )
    assert saved.status_code == 200, saved.text
    permissions = app.state.ctx.permissions
    assert [p.profile for p in permissions.policies_for("panel:sams-pixel")] == ["kid"]
    # As a room's screen again it is the screen's own profile (none here), not Sam's.
    admin_client.patch("/api/panels/sams-pixel", json={"use": "room"})
    assert permissions.policies_for("panel:sams-pixel") == []
    admin_client.patch("/api/panels/sams-pixel", json={"use": "personal"})
    # The tile goes through the same funnel: a script a Kid may not run never reaches
    # Home Assistant (with none connected here, it is refused either way).
    with without_session(admin_client) as raw:
        answer = raw.post(
            "/api/agent/tile",
            headers={"X-Panel-Token": token},
            json={"entity_id": "script.movie"},
        )
    assert answer.status_code in (422, 503), answer.text


def test_the_app_is_told_the_houses_public_address(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    """Away from home the app falls back to the first domain name the server
    answers to (Settings → Network), over https, with the same device token."""
    _sam(admin_client)
    token = _pair(
        admin_client,
        "personal",
        {"id": "sams-pixel", "name": "Sam's Pixel", "use": "personal", "user_id": "sam"},
    )["delivered"]["token"]
    headers = {"X-Panel-Token": token}
    with without_session(admin_client) as raw:
        assert raw.get("/api/agent/personal", headers=headers).json()["public_url"] is None
        # Read per request; the Host middleware keeps what it started with.
        monkeypatch.setattr(
            app.state.ctx.settings,
            "allowed_hosts",
            "10.0.0.5:8080,homeframe.lan,home.example.com",
        )
        assert (
            raw.get("/api/agent/personal", headers=headers).json()["public_url"]
            == "https://home.example.com"
        )
        assert (
            raw.get("/api/agent/config", headers=headers).json()["public_url"]
            == "https://home.example.com"
        )


def test_a_notification_tap_marks_the_message_seen_with_the_apps_key(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    """The app opens `homeframe://message/<id>` and says it was seen, with its
    own device token and a CSRF pair it makes up (a double submit: no browser,
    no session). Without the pair the server refuses it, as for anyone."""
    from homeframe.messages.service import MessageService

    _sam(admin_client)
    token = _pair(
        admin_client,
        "personal",
        {"id": "sams-pixel", "name": "Sam's Pixel", "use": "personal", "user_id": "sam"},
    )["delivered"]["token"]
    monkeypatch.setattr(MessageService, "people", lambda self: [("person.sam", "Sam")])
    sent = admin_client.post("/api/messages", json={"person": "Sam", "text": "Call me"})
    assert sent.status_code == 200, sent.text
    message_id = sent.json()["message"]["id"]
    headers = {"X-Panel-Token": token}
    with without_session(admin_client) as raw:
        inbox = raw.get("/api/agent/personal", headers=headers).json()["messages"]
        assert [m["id"] for m in inbox] == [message_id], "Sam is in no room: their phone"
        refused = raw.post(f"/api/messages/{message_id}/seen", headers=headers)
        assert refused.status_code == 403
        seen = raw.post(
            f"/api/messages/{message_id}/seen",
            headers={**headers, "X-CSRF-Token": "n0nce", "Cookie": "hadash_csrf=n0nce"},
        )
        assert seen.status_code == 200, seen.text
        assert raw.get("/api/agent/personal", headers=headers).json()["messages"] == []
    assert admin_client.get("/api/messages").json()["messages"][0]["status"] == "seen"
