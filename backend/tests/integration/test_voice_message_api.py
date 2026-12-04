"""Messages by voice over the integration's API (#70, voice/message.py).

A made-up house: Sam, Alex and Robin, a kitchen wall, and a playroom tablet
that is a Kid or Guest screen when a test says so. Pinned: the words taken
apart and sent through the messages service, who it is from, a dry run that
sends nothing, what is not a message handed back, the spoken answers, and a
Kid or Guest tablet held to its profile (the household only, never a room).
"""

from __future__ import annotations

import pytest

from homeframe.messages.service import MessageService, messages_of
from homeframe.models.panel import Room
from homeframe.where.model import Placement
from tests.conftest import AdminClient, without_session
from tests.integration.test_messages_api import _wall
from tests.integration.test_scoped_voice_api import ANDROID, assign

PEOPLE = [("person.alex", "Alex"), ("person.robin", "Robin"), ("person.sam", "Sam")]


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


@pytest.fixture
def bearer(app, admin_client: AdminClient, monkeypatch) -> dict[str, str]:
    ctx = app.state.ctx
    for room_id, name in (("kitchen", "Kitchen"), ("playroom", "Playroom")):
        ctx.panels.save_room(Room(id=room_id, name=name))
    monkeypatch.setattr(MessageService, "people", lambda self: list(PEOPLE))
    monkeypatch.setattr(ctx.where, "placement", lambda _entity: Placement(room="kitchen"))
    _wall(admin_client, app, "kitchen-wall", "kitchen")
    assert admin_client.post("/api/panels", json={"id": "playroom", "name": "Playroom"}
                             ).status_code == 201
    token = admin_client.post("/api/panels/playroom/token").json()["token"]
    with without_session(admin_client) as anon:
        assert anon.post("/api/agent/report", json=ANDROID,
                         headers={"X-Panel-Token": token}).status_code == 200
    panel = ctx.panels.get("playroom")
    ctx.panels.save(panel.model_copy(update={"room_id": "playroom"}))
    made = admin_client.post("/api/integration/tokens", json={"name": "Home Assistant"})
    return {"Authorization": f"Bearer {made.json()['token']}"}


def say(admin: AdminClient, bearer: dict, text: str = "", **body) -> dict:
    with without_session(admin) as anon:
        response = anon.post("/api/integration/v1/voice/message", headers=bearer,
                             json={"text": text, **body} if text else body)
    assert response.status_code == 200, response.text
    return response.json()


def live(app) -> list:
    kept = messages_of(app.state.ctx)._messages.values()  # noqa: SLF001
    return sorted((m for m in kept if m.live), key=lambda m: m.to)


def test_it_needs_the_integrations_token(admin_client, bearer) -> None:
    with without_session(admin_client) as anon:
        response = anon.post("/api/integration/v1/voice/message", json={"text": "tell Sam hi"})
    assert response.status_code == 401


def test_tell_sam_sends_sam_a_message_from_the_room(app, admin_client, bearer) -> None:
    answer = say(admin_client, bearer, "tell Sam dinner's ready", area="kitchen")
    assert answer["handled"] is True and answer["ok"] is True
    assert answer["speech"] == "Okay, I'll tell Sam."
    assert answer["to"] == ["Sam"] and answer["sender"] == "Kitchen"
    [message] = live(app)
    assert (message.to, message.text, message.sender) == (
        "person.sam", "Dinner's ready.", "Kitchen")
    assert answer["ids"] == [message.id]


def test_the_speaker_is_who_it_is_from_and_is_left_out_of_everyone(
        app, admin_client, bearer) -> None:
    answer = say(admin_client, bearer, "tell everyone dinner's ready", person="person.alex")
    assert answer["speech"] == "Okay, I'll tell everyone."
    assert answer["to"] == ["Robin", "Sam"] and answer["sender"] == "Alex"
    assert [m.to for m in live(app)] == ["person.robin", "person.sam"]


def test_a_dry_run_says_what_it_would_send_and_sends_nothing(app, admin_client, bearer) -> None:
    answer = say(admin_client, bearer, "remind Sam to feed the dog", dry_run=True)
    assert answer["ok"] is True and answer["dry_run"] is True
    assert answer["message"] == "Remember to feed the dog." and answer["ids"] == []
    assert answer["speech"] == "Okay, I'll remind Sam."
    assert live(app) == []


def test_what_is_not_a_message_is_handed_back(admin_client, bearer) -> None:
    assert say(admin_client, bearer, "tell me a joke") == {
        "handled": False, "ok": False, "speech": None}


def test_nobody_by_that_name_and_no_phone_are_said_plainly(app, admin_client, bearer) -> None:
    answer = say(admin_client, bearer, "tell Bob the car is here")
    assert answer == {"handled": True, "ok": False, "speech": "I don't know anyone called Bob."}
    answer = say(admin_client, bearer, "tell Sam on their phone that I'm late")
    assert answer["ok"] is False and answer["speech"] == "Sam has no phone with Homeframe."
    assert live(app) == []


def test_already_taken_apart(app, admin_client, bearer) -> None:
    """A house's own voice assistant that parses for itself (notify_person)."""
    answer = say(admin_client, bearer, to="Sam", message="the package is here", deliver="both",
                 sender="Alex")
    assert answer["ok"] is True and answer["deliver"] == "both"
    [message] = live(app)
    assert (message.text, message.sender, message.deliver) == (
        "The package is here.", "Alex", "both")
    assert say(admin_client, bearer, to="the kitchen", message="pizza")["to"] == ["the kitchen"]


def test_a_kid_tablet_may_message_the_household_but_not_a_room(app, admin_client, bearer) -> None:
    assign(admin_client, "kid")
    where = {"esphome": "homeframe-playroom"}
    answer = say(admin_client, bearer, "tell Sam dinner's ready", **where)
    assert answer["ok"] is True and answer["sender"] == "Playroom"
    answer = say(admin_client, bearer, "tell the kitchen I'm hungry", **where)
    assert answer["ok"] is False and answer["speech"] == "That needs a grown-up."
    assert [m.to for m in live(app)] == ["person.sam"]


@pytest.mark.adversarial
def test_a_guest_tablet_may_not_unless_the_admin_ticks_it(app, admin_client, bearer) -> None:
    assign(admin_client, "guest")
    where = {"panel": "playroom"}
    answer = say(admin_client, bearer, "tell Sam the wifi is down", **where)
    assert answer["ok"] is False and answer["speech"] == "That's not available on this screen."
    assert answer["why"] == "kind" and live(app) == []
    refusals = admin_client.get("/api/permissions").json()["refusals"]
    assert refusals and refusals[0]["profile"] == "guest"

    current = admin_client.get("/api/permissions").json()["config"]
    assign(admin_client, "guest", options={**current["options"], "guest": {"voice": {
        "allow": ["time", "messages"]}}})
    assert say(admin_client, bearer, "tell Sam the wifi is down", **where)["ok"] is True


def test_the_admin_can_take_it_from_a_kid(app, admin_client, bearer) -> None:
    current = admin_client.get("/api/permissions").json()["config"]
    assign(admin_client, "kid", options={**current["options"], "kid": {"voice": {
        "allow": ["time"]}}})
    answer = say(admin_client, bearer, "tell Sam hi", panel="playroom")
    assert answer["ok"] is False and answer["speech"] == "That needs a grown-up."
    # The house's own satellites are not held to it.
    assert say(admin_client, bearer, "tell Sam hi", area="kitchen")["ok"] is True
