"""Messages for people and rooms over HTTP (api/messages.py, api/integration.py).

A made-up house: Sam, a kitchen wall and an office tablet with their pages
open. Where is everyone's answer is swapped in, so Sam can walk about; the
rest is the real server: the admin sends, the integration API sends, the
screens read, show and clear with their own device tokens, and a TV's Back
is Got it.
"""

from __future__ import annotations

import pytest

from homeframe.messages.service import MessageService, messages_of
from homeframe.models.panel import Room
from homeframe.tv import pubsub
from homeframe.where.model import Placement
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


@pytest.fixture(autouse=True)
def quiet_tvs(monkeypatch):
    async def broadcast(message, rooms=None):
        return []

    monkeypatch.setattr(pubsub.hub, "broadcast", broadcast)


def _wall(admin: AdminClient, app, panel_id: str, room: str) -> tuple[list[dict], str]:
    if not admin.get("/api/dashboards").json()["dashboards"]:
        admin.put("/api/dashboards/kitchen-window", json=window_board("kitchen-window"))
        admin.post("/api/dashboards/kitchen-window/publish", params={"force": True})
    created = admin.post(
        "/api/panels",
        json={
            "id": panel_id,
            "name": panel_id.replace("-", " ").title(),
            "room_id": room,
            "dashboard_id": "kitchen-window",
        },
    )
    assert created.status_code == 201, created.text
    token = admin.post(f"/api/panels/{panel_id}/token").json()["token"]
    seen: list[dict] = []
    app.state.ctx.directives.subscribe(panel_id, seen.append, kind="browser")
    return seen, token


def pushed(seen: list[dict]) -> list[dict] | None:
    lists = [d["messages"] for d in seen if d.get("type") == "messages"]
    return lists[-1] if lists else None


@pytest.fixture
def house(admin_client: AdminClient, app, monkeypatch):
    ctx = app.state.ctx
    for room_id, name in (("kitchen", "Kitchen"), ("office", "Office"), ("garage", "Garage")):
        ctx.panels.save_room(Room(id=room_id, name=name))
    monkeypatch.setattr(MessageService, "people", lambda self: [("person.sam", "Sam")])
    where = {"room": "kitchen"}
    monkeypatch.setattr(ctx.where, "placement", lambda _entity: Placement(room=where["room"]))
    kitchen, kitchen_token = _wall(admin_client, app, "kitchen-wall", "kitchen")
    office, office_token = _wall(admin_client, app, "office-tab", "office")

    class House:
        pass

    house = House()
    house.where, house.ctx = where, ctx
    house.kitchen, house.office = kitchen, office
    house.kitchen_token, house.office_token = kitchen_token, office_token
    return house


def test_the_admin_sends_one_to_a_person_and_their_room_shows_it(admin_client, house) -> None:
    sent = admin_client.post(
        "/api/messages", json={"person": "person.sam", "text": "The package is here"}
    )
    assert sent.status_code == 200, sent.text
    message = sent.json()["message"]
    assert message["status"] == "showing"
    assert message["reason"] == "On the screens in Kitchen, where Sam is"
    assert message["sender"] == "Admin"
    assert [m["text"] for m in pushed(house.kitchen)] == ["The package is here"]
    assert pushed(house.office) is None

    here = admin_client.get("/api/messages/here", headers={"X-Panel-Token": house.kitchen_token})
    assert [m["id"] for m in here.json()["messages"]] == [message["id"]]
    there = admin_client.get("/api/messages/here", headers={"X-Panel-Token": house.office_token})
    assert there.json()["messages"] == []

    overview = admin_client.get("/api/messages").json()
    assert overview["people"] == [
        {"entity_id": "person.sam", "name": "Sam", "phone": False, "deliver": "auto"}
    ]
    assert overview["messages"][0]["id"] == message["id"]
    assert overview["settings"] == {"privacy": "away", "chime": True}


def test_got_it_on_one_screen_clears_it_and_another_screen_cannot(admin_client, house) -> None:
    message = admin_client.post("/api/messages", json={"person": "Sam", "text": "Hi"}).json()[
        "message"
    ]
    wrong = admin_client.post(
        f"/api/messages/{message['id']}/seen", headers={"X-Panel-Token": house.office_token}
    )
    assert wrong.status_code == 404
    seen = admin_client.post(
        f"/api/messages/{message['id']}/seen", headers={"X-Panel-Token": house.kitchen_token}
    )
    assert seen.status_code == 200, seen.text
    assert pushed(house.kitchen) == []
    history = admin_client.get("/api/messages").json()["messages"]
    assert history[0]["status"] == "seen" and history[0]["seen_on"] == "Kitchen Wall"


def test_a_private_one_shows_its_words_only_on_show(admin_client, house) -> None:
    assert admin_client.put("/api/messages/settings", json={"privacy": "always"}).status_code == 200
    message = admin_client.post("/api/messages", json={"person": "Sam", "text": "Secret"}).json()[
        "message"
    ]
    [shown] = pushed(house.kitchen)
    assert shown["masked"] is True and shown["text"] is None
    with without_session(admin_client) as raw:
        assert (
            "Secret"
            not in raw.get(
                "/api/messages/here", headers={"X-Panel-Token": house.kitchen_token}
            ).text
        )
    words = admin_client.post(
        f"/api/messages/{message['id']}/show", headers={"X-Panel-Token": house.kitchen_token}
    )
    assert words.json()["text"] == "Secret"
    assert (
        admin_client.post(
            f"/api/messages/{message['id']}/show", headers={"X-Panel-Token": house.office_token}
        ).status_code
        == 404
    )


def test_it_follows_sam_and_waits_while_sam_is_out(admin_client, house) -> None:
    message = admin_client.post("/api/messages", json={"person": "Sam", "text": "Hi"}).json()[
        "message"
    ]
    house.where["room"] = "away"
    messages_of(house.ctx).tick()
    assert pushed(house.kitchen) == []
    assert (
        admin_client.get("/api/messages").json()["messages"][0]["reason"]
        == "Waiting until Sam is home"
    )
    house.where["room"] = "office"
    messages_of(house.ctx).tick()
    assert [m["id"] for m in pushed(house.office)] == [message["id"]]


def test_refusals_say_what_to_fix(admin_client, house) -> None:
    nobody = admin_client.post("/api/messages", json={"person": "Robin", "text": "Hi"})
    assert nobody.status_code == 422 and "nobody called Robin" in nobody.json()["detail"]
    empty_room = admin_client.post("/api/messages", json={"room": "garage", "text": "Hi"})
    assert empty_room.status_code == 422 and "no screens" in empty_room.json()["detail"]
    with without_session(admin_client) as raw:
        assert raw.post("/api/messages", json={"person": "Sam", "text": "Hi"}).status_code in (
            401,
            403,
        )
        assert raw.get("/api/messages/here").status_code == 401


def test_taking_one_back(admin_client, house) -> None:
    message = admin_client.post("/api/messages", json={"room": "kitchen", "text": "Dinner"}).json()[
        "message"
    ]
    assert pushed(house.kitchen)[0]["for"] == "Kitchen"
    taken = admin_client.post(f"/api/messages/{message['id']}/cancel")
    assert taken.json()["message"]["status"] == "canceled"
    assert pushed(house.kitchen) == []


def test_home_assistant_sends_one_through_the_integration_api(admin_client, house) -> None:
    token = admin_client.post("/api/integration/tokens", json={"name": "Home Assistant"}).json()[
        "token"
    ]
    with without_session(admin_client) as raw:
        out = raw.post(
            "/api/integration/v1/notify_person",
            headers={"Authorization": f"Bearer {token}"},
            json={"person": "person.sam", "message": "The package is here", "urgent": True},
        )
        assert out.status_code == 200, out.text
        assert out.json()["status"] == "showing"
        unknown = raw.post(
            "/api/integration/v1/notify_person",
            headers={"Authorization": f"Bearer {token}"},
            json={"person": "person.robin", "message": "Hi"},
        )
        assert unknown.status_code == 422
        assert "nobody called robin here" in unknown.json()["detail"]
    [shown] = pushed(house.kitchen)
    assert shown["from"] == "Home Assistant" and shown["urgent"] is True
    # Through the automation layer like every other integration route: audited.
    sent = [e for e in house.ctx.audit.tail(20) if e["action"] == "automation.notify_person"]
    assert [e["detail"]["via"] for e in sent if e["outcome"] == "ok"] == ["integration"]


def test_back_on_a_tv_chip_is_got_it(admin_client, house, monkeypatch) -> None:
    import asyncio

    from homeframe.tv.alert_actions import AlertActions

    message = admin_client.post("/api/messages", json={"person": "Sam", "text": "Hi"}).json()[
        "message"
    ]
    service = messages_of(house.ctx)
    # No TV is online here: the background tick must not take the chip back.
    monkeypatch.setattr(service, "_sync_tvs", lambda: None)
    # The TV is said to hold the chip, as the tick would have sent it.
    service._tv_chips[message["id"]] = {"kitchen-tv"}  # noqa: SLF001
    actions = AlertActions(house.ctx)
    meaning = asyncio.run(actions.dismiss({"id": "kitchen-tv"}, {"key": f"msg:{message['id']}"}))
    assert meaning == "message"
    assert admin_client.get("/api/messages").json()["messages"][0]["status"] == "seen"


def test_an_api_key_its_webhook_and_an_assistant_message_a_person_too(
    admin_client, house, app
) -> None:
    """notify_person is an automation action (automation/messages.py): scope
    `screens`, the key's name as the sender, every send in the audit trail."""
    made = admin_client.post("/api/automation/keys", json={"name": "Node-RED", "webhook": True})
    key = made.json()
    reader = admin_client.post(
        "/api/automation/keys", json={"name": "Reader", "scopes": ["read"]}
    ).json()
    with without_session(admin_client) as raw:
        out = raw.post(
            "/api/automation/v1/actions/notify_person",
            headers={"Authorization": f"Bearer {key['token']}"},
            json={"person": "Sam", "message": "Dinner is ready"},
        )
        assert out.status_code == 200, out.text
        assert out.json()["status"] == "showing"
        hooked = raw.post(f"{key['webhook_path']}/notify_person",
                          json={"room": "office", "message": "Meeting at 3"})
        assert hooked.status_code == 200, hooked.text
        refused = raw.post(
            "/api/automation/v1/actions/notify_person",
            headers={"Authorization": f"Bearer {reader['token']}"},
            json={"person": "Sam", "message": "Hi"},
        )
        assert refused.status_code == 403
        unknown = raw.post(
            "/api/automation/v1/actions/notify_person",
            headers={"Authorization": f"Bearer {key['token']}"},
            json={"person": "Robin", "message": "Hi"},
        )
        assert unknown.status_code == 422 and "robin" in unknown.json()["detail"].lower()
    [shown] = pushed(house.kitchen)
    assert shown["from"] == "Node-RED" and shown["text"] == "Dinner is ready"
    vias = [e["detail"]["via"] for e in app.state.ctx.audit.tail(50)
            if e["action"] == "automation.notify_person" and e["outcome"] == "ok"]
    assert sorted(vias) == ["http", "webhook"]


def test_a_message_for_sams_phone_skips_the_room_and_the_app_gets_it_at_once(
    admin_client, house
) -> None:
    """The first-use case: in the office with their personal app paired, a message to
    them goes to the office unless it says phone."""
    from tests.integration.test_personal_app import _pair, _sam

    refused = admin_client.post(
        "/api/messages", json={"person": "Sam", "text": "Hi", "deliver": "phone"}
    )
    assert refused.status_code == 422 and "no phone" in refused.json()["detail"]
    _sam(admin_client)
    token = _pair(
        admin_client,
        "personal",
        {"id": "sams-pixel", "name": "Sam's Pixel", "use": "personal", "user_id": "sam"},
    )["delivered"]["token"]
    sam = next(p for p in admin_client.get("/api/messages").json()["people"])
    assert sam["phone"] is True

    sent = admin_client.post(
        "/api/messages", json={"person": "Sam", "text": "Test", "deliver": "phone"}
    )
    assert sent.status_code == 200, sent.text
    message = sent.json()["message"]
    assert message["deliver"] == "phone" and message["status"] == "showing"
    assert message["reason"].startswith("On Sam's phone")
    assert pushed(house.kitchen) is None
    with without_session(admin_client) as raw:
        inbox = raw.get("/api/agent/personal", headers={"X-Panel-Token": token}).json()
    assert [m["text"] for m in inbox["messages"]] == ["Test"]

    # Both: the kitchen wall and the app; Got it on the wall ends it on the app.
    both = admin_client.post(
        "/api/messages", json={"person": "Sam", "text": "Dinner", "deliver": "both"}
    ).json()["message"]
    assert [m["text"] for m in pushed(house.kitchen)] == ["Dinner"]
    seen = admin_client.post(
        f"/api/messages/{both['id']}/seen", headers={"X-Panel-Token": house.kitchen_token}
    )
    assert seen.status_code == 200
    with without_session(admin_client) as raw:
        inbox = raw.get("/api/agent/personal", headers={"X-Panel-Token": token}).json()
    assert [m["text"] for m in inbox["messages"]] == ["Test"]


def test_sams_own_default_and_a_message_that_overrides_it(admin_client, house) -> None:
    from tests.integration.test_personal_app import _pair, _sam

    _sam(admin_client)
    token = _pair(
        admin_client,
        "personal",
        {"id": "sams-pixel", "name": "Sam's Pixel", "use": "personal", "user_id": "sam"},
    )["delivered"]["token"]
    saved = admin_client.patch(
        "/api/people/person_sam", json={"entity_id": "person.sam", "deliver": "phone"}
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["deliver"] == "phone"
    assert admin_client.get("/api/messages").json()["people"][0]["deliver"] == "phone"

    by_default = admin_client.post("/api/messages", json={"person": "Sam", "text": "One"})
    assert by_default.json()["message"]["deliver"] is None
    assert pushed(house.kitchen) is None
    overridden = admin_client.post(
        "/api/messages", json={"person": "Sam", "text": "Two", "deliver": "auto"}
    )
    assert overridden.status_code == 200
    assert [m["text"] for m in pushed(house.kitchen)] == ["Two"]
    with without_session(admin_client) as raw:
        inbox = raw.get("/api/agent/personal", headers={"X-Panel-Token": token}).json()
    assert [m["text"] for m in inbox["messages"]] == ["One"]


def test_the_messages_widget_lists_their_latest_seen_or_not(admin_client, house) -> None:
    """`widgets=messages` (#241): Sam's latest messages, wherever they went, newest first;
    a room's message and someone else's are not Sam's."""
    token = _phone_token(admin_client)
    headers = {"X-Panel-Token": token}
    first = admin_client.post("/api/messages", json={"person": "Sam", "text": "One"}).json()[
        "message"
    ]
    admin_client.post(f"/api/messages/{first['id']}/seen",
                      headers={"X-Panel-Token": house.kitchen_token})
    admin_client.post("/api/messages", json={"room": "office", "text": "For the office"})
    admin_client.post("/api/messages", json={"person": "Sam", "text": "Two", "urgent": True})
    with without_session(admin_client) as raw:
        plain = raw.get("/api/agent/personal", headers=headers).json()
        assert "recent_messages" not in plain, "only for a widget that is placed"
        said = raw.get("/api/agent/personal", headers=headers,
                       params={"widgets": "messages"}).json()["recent_messages"]
    assert [(m["text"], m["live"], m["urgent"]) for m in said] == [
        ("Two", True, True), ("One", False, False)]
    assert said[0]["id"] and "from" in said[0]


def test_deliver_through_the_integration_api(admin_client, house) -> None:
    token = admin_client.post("/api/integration/tokens", json={"name": "Home Assistant"}).json()[
        "token"
    ]
    with without_session(admin_client) as raw:
        out = raw.post(
            "/api/integration/v1/notify_person",
            headers={"Authorization": f"Bearer {token}"},
            json={"person": "person.sam", "message": "Hi", "deliver": "phone"},
        )
        assert out.status_code == 422 and "no phone" in out.json()["detail"]
        both = raw.post(
            "/api/integration/v1/notify_person",
            headers={"Authorization": f"Bearer {token}"},
            json={"person": "person.sam", "message": "Hi", "deliver": "both"},
        )
        assert both.status_code == 200, both.text
        bad = raw.post(
            "/api/integration/v1/notify_person",
            headers={"Authorization": f"Bearer {token}"},
            json={"person": "person.sam", "message": "Hi", "deliver": "pager"},
        )
        assert bad.status_code == 422


def test_phone_notifications_are_set_per_person_and_their_got_it_link_works(
    admin_client, house
) -> None:
    from homeframe.messages import push

    saved = admin_client.patch(
        "/api/people/person_sam",
        json={
            "entity_id": "person.sam",
            "push": {"ha_notify": "notify.mobile_app_pixel_8", "ntfy_url": None,
                     "ntfy_topic": None},
            "ntfy_token": "tk_secret",
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["push"]["ha_notify"] == "notify.mobile_app_pixel_8"
    assert "tk_secret" not in saved.text
    choices = admin_client.get("/api/people/person_sam/push").json()
    assert choices["ntfy_token_set"] is True and "tk_secret" not in str(choices)
    bad = admin_client.patch(
        "/api/people/person_sam",
        json={"entity_id": "person.sam", "push": {"ha_notify": "light.kitchen"}},
    )
    assert bad.status_code == 422
    # A notification service is a phone: Their phone is allowed now.
    assert admin_client.get("/api/messages").json()["people"][0]["phone"] is True
    message = admin_client.post(
        "/api/messages", json={"person": "Sam", "text": "Hi", "deliver": "phone"}
    ).json()["message"]
    assert message["status"] == "showing" and message["reason"] == "On Sam's phone"
    assert pushed(house.kitchen) is None

    with without_session(admin_client) as raw:
        forged = raw.post(f"/api/messages/{message['id']}/opened?k=0123456789abcdef")
        assert forged.json() == {"ok": False}
        key = push.sign(house.ctx, message["id"])
        tapped = raw.get(f"/api/messages/{message['id']}/opened?k={key}", follow_redirects=False)
        assert tapped.status_code == 303 and tapped.headers["location"] == "/"
    after = admin_client.get("/api/messages").json()["messages"][0]
    assert after["status"] == "seen" and after["seen_on"] == "Sam's phone"

    forgot = admin_client.patch(
        "/api/people/person_sam", json={"entity_id": "person.sam", "ntfy_token": ""}
    )
    assert forgot.status_code == 200
    assert admin_client.get("/api/people/person_sam/push").json()["ntfy_token_set"] is False


def test_send_to_the_phone_defaults_to_only_when_away_and_is_kept_when_not_said(
    admin_client, house
) -> None:
    def patch(push: dict) -> dict:
        out = admin_client.patch(
            "/api/people/person_sam", json={"entity_id": "person.sam", "push": push}
        )
        assert out.status_code == 200, out.text
        return out.json()["push"]

    assert patch({"ha_notify": "notify.mobile_app_pixel_8"})["when"] == "away"
    assert patch({"ha_notify": "notify.mobile_app_pixel_8", "when": "always"})["when"] == "always"
    # A later edit that does not say keeps the choice.
    assert patch({"ha_notify": "notify.mobile_app_pixel_8", "ntfy_url": "https://ntfy.sh",
                  "ntfy_topic": "sam"})["when"] == "always"
    assert patch({"ha_notify": "notify.mobile_app_pixel_8", "when": "urgent"})["when"] == "urgent"
    bad = admin_client.patch(
        "/api/people/person_sam",
        json={"entity_id": "person.sam", "push": {"when": "sometimes"}},
    )
    assert bad.status_code == 422


# --- choosing the screens (#127) ----------------------------------------------------


def test_the_admin_chooses_the_screens_a_message_appears_on(admin_client, house) -> None:
    offered = admin_client.get("/api/messages").json()["screens"]
    assert {s["id"] for s in offered} >= {"kitchen-wall", "office-tab"}
    sent = admin_client.post("/api/messages", json={
        "person": "person.sam", "text": "Look at the office", "screens": ["office-tab"]})
    assert sent.status_code == 200, sent.text
    message = sent.json()["message"]
    assert message["screens"] == ["office-tab"]
    assert message["reason"] == "On Office Tab"
    assert pushed(house.kitchen) is None, "the room rule gave way to the choice"
    [shown] = pushed(house.office)
    assert shown["masked"] is True, "Sam is in the kitchen: private by the setting"


def test_chosen_screens_are_checked(admin_client, house) -> None:
    unknown = admin_client.post("/api/messages", json={
        "person": "Sam", "text": "Hi", "screens": ["nowhere"]})
    assert unknown.status_code == 422 and "not in the house" in unknown.json()["detail"]
    other_room = admin_client.post("/api/messages", json={
        "room": "kitchen", "text": "Hi", "screens": ["office-tab"]})
    assert other_room.status_code == 422 and "not in that room" in other_room.json()["detail"]
    phone_only = admin_client.post("/api/messages", json={
        "person": "Sam", "text": "Hi", "deliver": "phone", "screens": ["office-tab"]})
    assert phone_only.status_code == 422
    too_many = admin_client.post("/api/messages", json={
        "person": "Sam", "text": "Hi", "screens": [f"s{i}" for i in range(13)]})
    assert too_many.status_code == 422


def test_home_assistant_chooses_the_screens_too(admin_client, house) -> None:
    """notify_person's `screens` (#241): the same choice and the same checks as the admin's."""
    token = admin_client.post("/api/integration/tokens", json={"name": "Home Assistant"}).json()[
        "token"
    ]
    headers = {"Authorization": f"Bearer {token}"}
    with without_session(admin_client) as raw:
        out = raw.post("/api/integration/v1/notify_person", headers=headers, json={
            "person": "person.sam", "message": "Look at the office", "screens": ["office-tab"]})
        assert out.status_code == 200, out.text
        assert out.json()["reason"] == "On Office Tab"
        other_room = raw.post("/api/integration/v1/notify_person", headers=headers, json={
            "room": "kitchen", "message": "Hi", "screens": ["office-tab"]})
        assert other_room.status_code == 422 and "not in that room" in other_room.json()["detail"]
        unknown = raw.post("/api/integration/v1/notify_person", headers=headers, json={
            "person": "person.sam", "message": "Hi", "screens": ["nowhere"]})
        assert unknown.status_code == 422 and "not in the house" in unknown.json()["detail"]
    assert pushed(house.kitchen) is None, "the room rule gave way to the choice"
    [shown] = pushed(house.office)
    assert shown["from"] == "Home Assistant"


def _phone_token(admin_client) -> str:
    from tests.integration.test_personal_quick import _token

    return _token(admin_client)


def test_someones_phone_sends_a_message_to_the_screens_they_chose(
    admin_client, house, monkeypatch
) -> None:
    monkeypatch.setattr(MessageService, "people",
                        lambda self: [("person.sam", "Sam"), ("person.alex", "Alex")])
    token = _phone_token(admin_client)
    headers = {"X-Panel-Token": token}
    with without_session(admin_client) as raw:
        said = raw.get("/api/agent/personal/quick", headers=headers).json()["message"]
        assert said["send"] and said["to_rooms"] and said["choose_screens"]
        assert [p["id"] for p in said["people"]] == ["person.alex", "person.sam"], "self last"
        assert "sams-pixel" not in {s["id"] for s in said["screens"]}, "no one's own app"
        body = {"client_id": "msg-00000001", "kind": "message", "room": "kitchen",
                "text": "Dinner's ready", "screens": ["kitchen-wall"]}
        sent = raw.post("/api/agent/personal/do", headers=headers, json=body)
        assert sent.status_code == 200, sent.text
        again = raw.post("/api/agent/personal/do", headers=headers, json=body)
        assert again.json()["again"] is True
    [shown] = pushed(house.kitchen)
    assert (shown["text"], shown["from"]) == ("Dinner's ready", "Sam")
    history = admin_client.get("/api/messages").json()["messages"]
    assert len(history) == 1, "the queue's retry is not a second message"


def test_a_kids_phone_messages_people_but_not_rooms_or_chosen_screens(
    admin_client, house
) -> None:
    token = _phone_token(admin_client)
    current = admin_client.get("/api/permissions").json()["config"]
    saved = admin_client.put(
        "/api/permissions", json={**current, "people": {"person_sam": {"profile": "kid"}}})
    assert saved.status_code == 200, saved.text
    headers = {"X-Panel-Token": token}
    with without_session(admin_client) as raw:
        said = raw.get("/api/agent/personal/quick", headers=headers).json()["message"]
        assert said["send"] and not said["to_rooms"] and not said["choose_screens"]
        assert said["rooms"] == [] and said["screens"] == []
        room = raw.post("/api/agent/personal/do", headers=headers, json={
            "kind": "message", "room": "kitchen", "text": "Hi"})
        assert room.status_code == 403
        screens = raw.post("/api/agent/personal/do", headers=headers, json={
            "kind": "message", "person": "person.sam", "text": "Hi",
            "screens": ["kitchen-wall"]})
        assert screens.status_code == 403
        person = raw.post("/api/agent/personal/do", headers=headers, json={
            "kind": "message", "person": "person.sam", "text": "Hi"})
        assert person.status_code == 200, person.text
