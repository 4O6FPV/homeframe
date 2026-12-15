"""The household inbox reads what is shared into proposals (#52, inbox/).

Against the scripted Home Assistant and a fake reader only; never a real AI.

Pinned down here:

- a pasted text, a dropped photo and a phone's share are read when reading is
  on, and nothing is written to the house until a person approves;
- an approval goes through the service funnel as that person (an event is
  `calendar.create_event`, a repeating one `calendar/event/create` with its
  rule), an edit is what is written, a rejection writes nothing, and each is
  on the item's history and in the audit trail; a second approval writes once;
- the real Home Assistant path: `ai_task.generate_data` answered by the
  scripted HA becomes proposals;
- the phone: a Kid sees what they shared and may approve a list item but not
  a calendar event; an adult sees the whole inbox and approves it; the poll
  carries "3 things from the school flyer";
- reading off, the inbox is a to-do; past the retention setting the original
  is deleted and the decisions stay; the settings never return a secret.
"""

from __future__ import annotations

import io
import time
from datetime import date, timedelta
from typing import Any

import pytest
from PIL import Image

from homeframe.api import inbox_settings, inbox_wall
from homeframe.inbox.email import take
from homeframe.inbox.readers import Document
from homeframe.inbox.service import service_of
from tests.conftest import AdminClient, without_session
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha
from tests.integration.test_personal_app import _pair, _sam


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 48), "white").save(out, "JPEG")
    return out.getvalue()


JPEG = _jpeg()
SOON = (date.today() + timedelta(days=10)).isoformat()
ANSWER = {
    "title": "the school flyer",
    "events": [
        {"title": "Spring concert", "date": SOON, "start_time": "18:30", "end_time": "19:30",
         "who": ["Sam"], "confidence": 0.9, "source": "Spring Concert at 6:30 PM"},
        {"title": "Soccer practice", "date": SOON, "start_time": "17:00", "repeat": "weekly",
         "repeat_days": ["TU"], "confidence": 0.8, "source": "every Tuesday at 5"},
    ],
    "tasks": [{"title": "Sign the permission slip", "list": "shopping", "confidence": 0.9}],
    "meals": [],
}


class FakeReader:
    name = "fake"

    def __init__(self, answer: dict[str, Any]) -> None:
        self.answer = answer
        self.documents: list[Document] = []

    async def read(self, document: Document) -> dict[str, Any]:
        self.documents.append(document)
        return self.answer


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


@pytest.fixture
def connected(admin_client: AdminClient, ha: MockHA, app) -> AdminClient:
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    for _ in range(100):
        if admin_client.get("/api/ha/status").json().get("registry_synced"):
            break
        time.sleep(0.05)
    ha.state.states["calendar.family"]["attributes"]["supported_features"] = 1
    app.state.ctx.states._on_entities_event(  # noqa: SLF001
        {"a": {"calendar.family": {"s": "off", "a": {"supported_features": 1}}}}
    )
    return admin_client


@pytest.fixture
def reader(app) -> FakeReader:
    fake = FakeReader(ANSWER)
    app.state.ctx.inbox_reader = fake
    return fake


def _read(admin: AdminClient, item_id: str) -> dict[str, Any]:
    for _ in range(200):
        item = next(i for i in admin.get("/api/inbox").json()["items"] if i["id"] == item_id)
        if item["reading"]["state"] in ("read", "failed"):
            return item
        time.sleep(0.02)
    raise AssertionError(f"never read: {item['reading']}")


def _decide(admin: AdminClient, item: dict[str, Any], index: int, **body: Any):
    proposal = item["proposals"][index]
    return admin.post(f"/api/inbox/{item['id']}/proposals/{proposal['id']}", json=body)


def test_pasted_text_becomes_proposals_and_only_approval_writes(
    connected: AdminClient, ha: MockHA, reader: FakeReader, app
) -> None:
    added = connected.post("/api/inbox/text", json={"text": "Spring Concert at 6:30 PM...",
                                                    "note": "from school"})
    assert added.status_code == 200, added.text
    item = _read(connected, added.json()["id"])
    assert item["reading"]["state"] == "read" and item["title"] == "the school flyer"
    assert "Spring Concert at 6:30 PM..." in reader.documents[0].instructions
    concert, soccer, slip = item["proposals"]
    assert concert["calendar"] == "calendar.family" and concert["who"][0]["name"] == "Sam"
    assert soccer["rrule"] == "FREQ=WEEKLY;BYDAY=TU" and soccer["repeat"] == "every Tuesday"
    assert slip["list"].startswith("todo.") and "shopping" in slip["list"]
    assert not [c for c in ha.service_calls if c.domain in ("calendar", "todo")], (
        "nothing is written before someone approves")

    approved = _decide(connected, item, 0, action="approve",
                       edits={"title": "Spring concert (Sam sings)", "location": "Gym"})
    assert approved.status_code == 200, approved.text
    (create,) = [c for c in ha.service_calls if c.service == "create_event"]
    assert create.target == {"entity_id": "calendar.family"}
    assert create.service_data["summary"] == "Spring concert (Sam sings)"
    assert create.service_data["location"] == "Gym"
    assert create.service_data["start_date_time"].startswith(f"{SOON}T18:30:00")
    again = _decide(connected, item, 0, action="approve")
    assert again.status_code == 200
    assert len([c for c in ha.service_calls if c.service == "create_event"]) == 1, "once"

    assert _decide(connected, item, 1, action="approve").status_code == 200
    (series,) = [c for c in ha.commands if c["type"] == "calendar/event/create"]
    assert series["entity_id"] == "calendar.family"
    assert series["event"]["rrule"] == "FREQ=WEEKLY;BYDAY=TU"
    assert series["event"]["summary"] == "Soccer practice"

    rejected = _decide(connected, item, 2, action="reject")
    assert rejected.status_code == 200
    done = rejected.json()
    assert [p["status"] for p in done["proposals"]] == ["approved", "approved", "rejected"]
    assert done["proposals"][0]["edited"] == ["location", "title"]
    assert done["status"] == "done", "every proposal decided: the item is done"
    assert not [c for c in ha.service_calls if c.service == "add_item"]
    assert [h["what"] for h in done["history"]] == [
        "read", "edited and approved", "approved", "rejected"]
    actions = [e["action"] for e in app.state.ctx.audit.tail(50)]
    for action in ("inbox.add", "inbox.read", "inbox.approve", "inbox.reject"):
        assert action in actions


def test_an_edit_that_makes_no_sense_is_refused_and_nothing_is_written(
    connected: AdminClient, ha: MockHA, reader: FakeReader
) -> None:
    item = _read(connected, connected.post("/api/inbox/text", json={"text": "x"}).json()["id"])
    bad = _decide(connected, item, 0, action="approve",
                  edits={"start": f"{SOON}T20:00:00-08:00", "end": f"{SOON}T19:00:00-08:00"})
    assert bad.status_code == 422
    assert _decide(connected, item, 2, action="approve",
                   edits={"list": "light.kitchen"}).status_code == 422
    assert not [c for c in ha.service_calls if c.service in ("create_event", "add_item")]
    after = connected.get("/api/inbox").json()["items"][0]
    assert after["proposals"][0]["status"] == "proposed"


def test_home_assistants_ai_task_reads_through_the_scripted_house(
    connected: AdminClient, ha: MockHA, app
) -> None:
    saved = connected.put("/api/inbox-settings", json={"provider": "ha"})
    assert saved.status_code == 200, saved.text
    ha.state.ai_task_data = {"title": "the email", "events": [], "meals": [],
                             "tasks": [{"title": "Buy poster board", "list": "shopping"}]}
    item = _read(connected, connected.post(
        "/api/inbox/text", json={"text": "Please send poster board by Friday"}).json()["id"])
    assert item["reading"] == {**item["reading"], "state": "read", "provider": "ha"}
    assert [p["title"] for p in item["proposals"]] == ["Buy poster board"]
    (call,) = [c for c in ha.service_calls if c.domain == "ai_task"]
    assert call.service == "generate_data"
    assert "Please send poster board by Friday" in call.service_data["instructions"]
    assert "structure" in call.service_data and "attachments" not in call.service_data


def test_reading_off_the_inbox_is_a_to_do(admin_client: AdminClient) -> None:
    listed = admin_client.get("/api/inbox").json()
    assert listed["reading"] is False
    added = admin_client.post("/api/inbox/upload", data={"note": "Party invite"},
                              files={"file": ("invite.jpg", JPEG, "image/jpeg")})
    assert added.status_code == 200, added.text
    item = added.json()
    assert item["reading"]["state"] == "none" and item["proposals"] == []
    asked = admin_client.post(f"/api/inbox/{item['id']}/read")
    assert asked.status_code == 422 and "Reading is off" in asked.json()["detail"]


def _phone(admin: AdminClient) -> dict[str, str]:
    _sam(admin)
    token = _pair(admin, "personal", {"id": "sams-pixel", "name": "Sam's Pixel",
                                      "use": "personal", "user_id": "sam"})["delivered"]["token"]
    return {"X-Panel-Token": token}


def test_a_kid_shares_and_approves_a_list_item_but_not_the_calendar(
    connected: AdminClient, ha: MockHA, reader: FakeReader
) -> None:
    headers = _phone(connected)
    current = connected.get("/api/permissions").json()["config"]
    connected.put("/api/permissions",
                  json={**current, "people": {"person_sam": {"profile": "kid"}}})
    connected.post("/api/inbox/text", json={"text": "the admin's own item"})
    with without_session(connected) as raw:
        shared = raw.post("/api/agent/personal/share", headers=headers, data={"to": "inbox"},
                          files={"file": ("flyer.jpg", JPEG, "image/jpeg")})
        assert shared.status_code == 200, shared.text
        mine = shared.json()["item"]["id"]
        for _ in range(200):
            box = raw.get("/api/agent/personal/inbox", headers=headers).json()
            if box["items"] and box["items"][0]["reading"] == "read":
                break
            time.sleep(0.02)
        assert [i["id"] for i in box["items"]] == [mine], "a Kid sees only their own"
        assert "calendar" not in box["may"]
        event, _, slip = box["items"][0]["proposals"]
        assert event["may"] is False and slip["may"] is True
        url = f"/api/agent/personal/inbox/{mine}/proposals"
        refused = raw.post(f"{url}/{event['id']}", headers=headers, json={"action": "approve"})
        assert refused.status_code == 403
        assert "adult" in refused.json()["detail"]
        added = raw.post(f"{url}/{slip['id']}", headers=headers, json={"action": "approve"})
        assert added.status_code == 200, added.text
        approved = added.json()["proposals"][2]
        assert approved["status"] == "approved" and approved["decided_by"] == "Sam"
    assert not [c for c in ha.service_calls if c.service == "create_event"]


def test_an_adults_phone_is_told_and_approves(
    connected: AdminClient, ha: MockHA, reader: FakeReader
) -> None:
    headers = _phone(connected)
    item = _read(connected, connected.post("/api/inbox/text", json={"text": "flyer"}).json()["id"])
    with without_session(connected) as raw:
        poll = raw.get("/api/agent/personal", headers=headers).json()
        assert poll["inbox"] == [{"id": item["id"], "count": 3,
                                  "headline": "3 things from the school flyer",
                                  "at": poll["inbox"][0]["at"]}]
        box = raw.get("/api/agent/personal/inbox", headers=headers).json()
        assert set(box["may"]) == {"calendar", "todo", "meal"}
        concert = box["items"][0]["proposals"][0]
        approved = raw.post(
            f"/api/agent/personal/inbox/{item['id']}/proposals/{concert['id']}",
            headers=headers, json={"action": "approve"})
        assert approved.status_code == 200, approved.text
        assert approved.json()["proposals"][0]["decided_by"] == "Sam"
        poll = raw.get("/api/agent/personal", headers=headers).json()
        assert poll["inbox"][0]["headline"] == "2 things from the school flyer"
    (create,) = [c for c in ha.service_calls if c.service == "create_event"]
    assert create.service_data["summary"] == "Spring concert"


def test_originals_go_after_the_retention_days_and_the_decisions_stay(
    connected: AdminClient, reader: FakeReader, app
) -> None:
    connected.put("/api/inbox-settings", json={"retention_days": 7})
    added = connected.post("/api/inbox/upload", files={"file": ("f.jpg", JPEG, "image/jpeg")})
    item = _read(connected, added.json()["id"])
    assert connected.get(f"/api/inbox/{item['id']}/file").status_code == 200
    service = service_of(app.state.ctx)
    assert service.purge(time.time() + 6 * 86400) == 0
    assert service.purge(time.time() + 8 * 86400) == 1
    gone = connected.get(f"/api/inbox/{item['id']}/file")
    assert gone.status_code == 404 and "deleted" in gone.json()["detail"]
    after = next(i for i in connected.get("/api/inbox").json()["items"] if i["id"] == item["id"])
    assert after["file"] is False and len(after["proposals"]) == 3


def test_the_settings_keep_secrets_secret(admin_client: AdminClient) -> None:
    saved = admin_client.put("/api/inbox-settings", json={
        "provider": "openai", "openai_url": "http://192.0.2.5:11434/v1/", "openai_model": "llava",
        "openai_key": "sk-secret-value",
        "email": {"enabled": True, "host": "imap.example.com", "username": "house@example.com",
                  "senders": ["Alex@Example.com"]},
        "imap_password": "mail-secret",
    })
    assert saved.status_code == 200, saved.text
    said = admin_client.get("/api/inbox-settings").json()
    assert said["has_openai_key"] is True and said["has_imap_password"] is True
    assert said["openai_url"] == "http://192.0.2.5:11434/v1"
    assert said["email"]["senders"] == ["alex@example.com"]
    assert "sk-secret-value" not in str(said) and "mail-secret" not in str(said)
    kept = admin_client.put("/api/inbox-settings", json={**{k: v for k, v in said.items()
                                                          if not k.startswith("has_")}})
    assert kept.json()["has_openai_key"] is True, "no key sent keeps the stored one"
    bad = admin_client.put("/api/inbox-settings", json={"provider": "ha",
                                                        "ha_entity": "light.kitchen"})
    assert bad.status_code == 422


def test_a_forwarded_email_becomes_items_from_allowed_senders_only(app) -> None:
    raw = (
        b"From: Alex Doe <alex@example.com>\r\nSubject: Field trip\r\n"
        b"MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=XX\r\n\r\n"
        b"--XX\r\nContent-Type: text/plain\r\n\r\nThe field trip is on Friday.\r\n"
        b"--XX\r\nContent-Type: image/jpeg\r\nContent-Disposition: attachment; "
        b"filename=form.jpg\r\nContent-Transfer-Encoding: base64\r\n\r\n"
        b"/9j/4AAAAAAAAAAAAAAAAAAAAAAA\r\n--XX--\r\n"
    )
    added = take(app.state.ctx, raw, ["alex@example.com"])
    assert [(r["kind"], r["via"], r["by_name"]) for r in added] == [
        ("text", "email", "Alex Doe"), ("photo", "email", "Alex Doe")]
    assert added[0]["text"].startswith("Subject: Field trip")
    assert "The field trip is on Friday." in added[0]["text"]
    assert take(app.state.ctx, raw, ["someone@example.com"]) == []


# --- on a wall screen (#136, api/inbox_wall.py) ---------------------------------------

WALL_PIN = "4826"


@pytest.fixture
def wall_token(connected: AdminClient, app, monkeypatch) -> str:
    """A room's screen, by its own token; the admin has a PIN."""
    from homeframe.api import chores as chores_api

    monkeypatch.setattr(chores_api, "PIN_LIMITER", chores_api.RateLimiter(5, 300))
    ctx = app.state.ctx
    ctx.users.set_pin(ctx.users.get("admin"), WALL_PIN)
    connected.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"})
    return connected.post("/api/panels/kitchen/token").json()["token"]


def _as_wall(raw, token: str) -> dict[str, str]:
    from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME

    raw.cookies.set(CSRF_COOKIE_NAME, "wall-csrf")
    return {"X-Panel-Token": token, CSRF_HEADER_NAME: "wall-csrf"}


def _wall_on(admin: AdminClient) -> None:
    saved = admin.put("/api/inbox-settings", json={"wall_approvals": True})
    assert saved.status_code == 200 and saved.json()["wall_approvals"] is True


def test_a_wall_is_told_nothing_until_the_house_turns_it_on(
    connected: AdminClient, reader: FakeReader, wall_token: str
) -> None:
    assert connected.get("/api/inbox-settings").json()["wall_approvals"] is False
    assert inbox_wall.router.prefix == "/api/wall-inbox" and inbox_settings.router is not None
    item = _read(connected, connected.post("/api/inbox/text", json={"text": "flyer"}).json()["id"])
    chosen = [{"item": item["id"], "proposal": item["proposals"][2]["id"]}]
    with without_session(connected) as raw:
        wall = _as_wall(raw, wall_token)
        assert raw.get("/api/wall-inbox", headers=wall).json() == {
            "enabled": False, "count": 0, "items": []}
        refused = raw.post("/api/wall-inbox/decide", headers=wall,
                           json={"action": "approve", "pin": WALL_PIN, "proposals": chosen})
        assert refused.status_code == 403 and refused.json()["detail"]["code"] == "off"
    features = {f["id"]: f for f in connected.get("/api/features").json()["features"]}
    assert features["inbox_wall"]["enabled"] is False
    _wall_on(connected)
    features = {f["id"]: f for f in connected.get("/api/features").json()["features"]}
    assert features["inbox_wall"]["enabled"] is True


def test_an_adults_pin_approves_and_declines_on_a_wall(
    connected: AdminClient, ha: MockHA, reader: FakeReader, wall_token: str
) -> None:
    _wall_on(connected)
    item = _read(connected, connected.post("/api/inbox/text", json={"text": "flyer"}).json()["id"])
    concert, soccer, slip = item["proposals"]
    with without_session(connected) as raw:
        wall = _as_wall(raw, wall_token)
        box = raw.get("/api/wall-inbox", headers=wall).json()
        assert box["enabled"] is True and box["count"] == 3
        assert [p["title"] for p in box["items"][0]["proposals"]] == [
            "Spring concert", "Soccer practice", "Sign the permission slip"]
        assert "source" not in box["items"][0]["proposals"][0], "a wall is told little"
        body = {"action": "approve",
                "proposals": [{"item": item["id"], "proposal": concert["id"]},
                              {"item": item["id"], "proposal": slip["id"]}]}
        asked = raw.post("/api/wall-inbox/decide", headers=wall, json=body)
        assert asked.status_code == 403 and asked.json()["detail"]["code"] == "pin_required"
        wrong = raw.post("/api/wall-inbox/decide", headers=wall, json={**body, "pin": "0000"})
        assert wrong.status_code == 403 and wrong.json()["detail"]["code"] == "pin_wrong"
        assert not [c for c in ha.service_calls if c.service == "create_event"]
        added = raw.post("/api/wall-inbox/decide", headers=wall, json={**body, "pin": WALL_PIN})
        assert added.status_code == 200, added.text
        answer = added.json()
        assert answer["done"] == 2 and answer["failed"] == [] and answer["count"] == 1
        declined = raw.post("/api/wall-inbox/decide", headers=wall, json={
            "action": "reject", "pin": WALL_PIN,
            "proposals": [{"item": item["id"], "proposal": soccer["id"]},
                          {"item": "nope", "proposal": "gone"}]})
        assert declined.status_code == 200, declined.text
        assert declined.json()["count"] == 0 and declined.json()["done"] == 1
        assert declined.json()["failed"][0]["item"] == "nope"
    (create,) = [c for c in ha.service_calls if c.service == "create_event"]
    assert create.service_data["summary"] == "Spring concert"
    after = next(i for i in connected.get("/api/inbox").json()["items"] if i["id"] == item["id"])
    assert after["status"] == "done"
    assert [p["status"] for p in after["proposals"]] == ["approved", "rejected", "approved"]
    assert {h["caller"] for h in after["history"] if h["what"] != "read"} == {"user:admin"}


def test_a_child_cannot_approve_at_a_wall_and_guesses_are_cut_off(
    connected: AdminClient, ha: MockHA, reader: FakeReader, wall_token: str, app
) -> None:
    """A child's account has no adult's PIN: their own PIN is not one, and a
    Kid's own app is told the wall's inbox is off."""
    _wall_on(connected)
    headers = _phone(connected)
    ctx = app.state.ctx
    marked = connected.patch("/api/people/person_sam",
                             json={"kid": True, "entity_id": "person.sam"})
    assert marked.status_code == 200, marked.text
    assert ctx.people.get("person_sam").kid is True
    ctx.users.set_pin(ctx.users.get("sam"), "1357")
    item = _read(connected, connected.post("/api/inbox/text", json={"text": "flyer"}).json()["id"])
    body = {"action": "approve",
            "proposals": [{"item": item["id"], "proposal": item["proposals"][2]["id"]}]}
    with without_session(connected) as raw:
        wall = _as_wall(raw, wall_token)
        assert raw.get("/api/wall-inbox", headers=headers).json()["enabled"] is False
        own = raw.post("/api/wall-inbox/decide", headers=wall, json={**body, "pin": "1357"})
        assert own.status_code == 403 and own.json()["detail"]["code"] == "pin_wrong"
        for guess in ("0001", "0002", "0003", "0004"):
            raw.post("/api/wall-inbox/decide", headers=wall, json={**body, "pin": guess})
        cut = raw.post("/api/wall-inbox/decide", headers=wall, json={**body, "pin": WALL_PIN})
        assert cut.status_code == 429
    assert not [c for c in ha.service_calls if c.service == "add_item"]


def test_a_phone_edits_the_place_the_list_and_the_repeat_before_approving(
    connected: AdminClient, ha: MockHA, reader: FakeReader
) -> None:
    """The fuller edit the app sends (#136, InboxLogic.kt `fullEdits`): only what
    changed, and the item's history says which fields."""
    headers = _phone(connected)
    item = _read(connected, connected.post("/api/inbox/text", json={"text": "flyer"}).json()["id"])
    with without_session(connected) as raw:
        box = raw.get("/api/agent/personal/inbox", headers=headers).json()
        _, soccer, slip = box["items"][0]["proposals"]
        assert soccer["calendar"] == "calendar.family" and slip["list"].startswith("todo.")
        url = f"/api/agent/personal/inbox/{item['id']}/proposals"
        once = raw.post(f"{url}/{soccer['id']}", headers=headers, json={
            "action": "approve", "edits": {"title": "Soccer tryout", "location": "North field",
                                           "rrule": ""}})
        assert once.status_code == 200, once.text
        approved = once.json()["proposals"][1]
        assert approved["status"] == "approved" and approved["location"] == "North field"
        assert approved["repeat"] == "" and approved["rrule"] == ""
        bad = raw.post(f"{url}/{slip['id']}", headers=headers, json={
            "action": "approve", "edits": {"list": "light.kitchen"}})
        assert bad.status_code == 422, bad.text
    (create,) = [c for c in ha.service_calls if c.service == "create_event"]
    assert create.service_data["summary"] == "Soccer tryout"
    assert create.service_data["location"] == "North field"
    after = next(i for i in connected.get("/api/inbox").json()["items"] if i["id"] == item["id"])
    assert set(after["proposals"][1]["edited"]) >= {"title", "location", "rrule"}


def test_an_adult_edits_a_proposal_on_a_wall_and_approves_it(
    connected: AdminClient, ha: MockHA, reader: FakeReader, wall_token: str, app
) -> None:
    """Editing on a wall (#136) is approving with edits: one proposal, the
    adult's PIN, and the item's history says what changed."""
    _wall_on(connected)
    item = _read(connected, connected.post("/api/inbox/text", json={"text": "flyer"}).json()["id"])
    concert, soccer, slip = item["proposals"]
    one = [{"item": item["id"], "proposal": concert["id"]}]
    edits = {"title": "Spring concert (Sam sings)", "location": "Gym",
             "start": f"{SOON}T19:00:00", "end": f"{SOON}T20:30:00"}
    with without_session(connected) as raw:
        wall = _as_wall(raw, wall_token)
        # One proposal at a time, approved; only fields an edit may name.
        for body, code in (
            ({"action": "reject", "proposals": one, "edits": edits}, "edit_one"),
            ({"action": "approve", "edits": edits, "proposals": one + [
                {"item": item["id"], "proposal": slip["id"]}]}, "edit_one"),
            ({"action": "approve", "proposals": one, "edits": {"status": "approved"}},
             "edit_field"),
        ):
            refused = raw.post("/api/wall-inbox/decide", headers=wall,
                               json={**body, "pin": WALL_PIN})
            assert refused.status_code == 422 and refused.json()["detail"]["code"] == code
        body = {"action": "approve", "proposals": one, "edits": edits}
        asked = raw.post("/api/wall-inbox/decide", headers=wall, json=body)
        assert asked.status_code == 403 and asked.json()["detail"]["code"] == "pin_required"
        wrong = raw.post("/api/wall-inbox/decide", headers=wall, json={**body, "pin": "0000"})
        assert wrong.status_code == 403 and wrong.json()["detail"]["code"] == "pin_wrong"
        # An edit that makes no sense is said, and the proposal keeps waiting.
        bad = raw.post("/api/wall-inbox/decide", headers=wall, json={
            **body, "pin": WALL_PIN, "edits": {"end": f"{SOON}T18:00:00"}})
        assert bad.status_code == 200 and bad.json()["failed"][0]["error"]
        assert bad.json()["count"] == 3
        assert not [c for c in ha.service_calls if c.service == "create_event"]
        added = raw.post("/api/wall-inbox/decide", headers=wall, json={**body, "pin": WALL_PIN})
        assert added.status_code == 200, added.text
        assert added.json()["done"] == 1 and added.json()["count"] == 2
    (create,) = [c for c in ha.service_calls if c.service == "create_event"]
    assert create.service_data["summary"] == "Spring concert (Sam sings)"
    assert create.service_data["location"] == "Gym"
    assert create.service_data["start_date_time"].startswith(f"{SOON}T19:00:00")
    after = next(i for i in connected.get("/api/inbox").json()["items"] if i["id"] == item["id"])
    assert set(after["proposals"][0]["edited"]) >= {"title", "location", "start", "end"}
    assert after["history"][-1]["what"] == "edited and approved"
    audit = [e for e in app.state.ctx.audit.tail(50) if e["action"] == "inbox.wall_decide"]
    assert audit[0]["detail"]["edited"] == ["end", "location", "start", "title"]


@pytest.mark.adversarial
def test_editing_on_a_wall_asks_what_approving_asks(
    connected: AdminClient, ha: MockHA, reader: FakeReader, wall_token: str, app, monkeypatch
) -> None:
    """An adult whose profile does not add to calendars cannot get an event in
    by editing it first, and a child's PIN edits nothing."""
    from homeframe.inbox import decide

    _wall_on(connected)
    item = _read(connected, connected.post("/api/inbox/text", json={"text": "flyer"}).json()["id"])
    concert = item["proposals"][0]
    body = {"action": "approve", "proposals": [{"item": item["id"], "proposal": concert["id"]}],
            "edits": {"title": "Concert"}}
    ctx = app.state.ctx
    _sam(connected)
    connected.patch("/api/people/person_sam", json={"kid": True, "entity_id": "person.sam"})
    ctx.users.set_pin(ctx.users.get("sam"), "1357")
    with without_session(connected) as raw:
        wall = _as_wall(raw, wall_token)
        own = raw.post("/api/wall-inbox/decide", headers=wall, json={**body, "pin": "1357"})
        assert own.status_code == 403 and own.json()["detail"]["code"] == "pin_wrong"
        monkeypatch.setattr(decide, "wall_decider", lambda _ctx, user: decide.Decider(
            caller=f"user:{user.id}", name="Admin", may=frozenset({"todo"})))
        refused = raw.post("/api/wall-inbox/decide", headers=wall, json={**body, "pin": WALL_PIN})
        assert refused.status_code == 200
        assert "calendars" in refused.json()["failed"][0]["error"]
    assert not [c for c in ha.service_calls if c.service == "create_event"]
    after = next(i for i in connected.get("/api/inbox").json()["items"] if i["id"] == item["id"])
    assert after["proposals"][0]["status"] == "proposed"
    assert after["proposals"][0]["title"] == concert["title"]
