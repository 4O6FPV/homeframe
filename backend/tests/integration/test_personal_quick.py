"""The phone app's quick add, share to Homeframe and widgets (#127,
panels/quick.py, panels/inbox.py).

Pinned down here:

- quick add goes through the same doors as a tap on the wall, as the app's
  own caller, so its person's profile decides (a Kid's phone adds to a list,
  never to a calendar);
- each action is done once per `client_id`: the phone's offline queue may send
  it again after an answer that never arrived;
- the write routes take the app's key from the header alone, and only from
  someone's own app;
- a shared photo or PDF lands in the household inbox as a pending item the
  admin opens and marks done; anything else is refused by its bytes;
- the poll carries the widgets' data only when the phone asks for it.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from homeframe.panels import inbox, quick
from tests.conftest import AdminClient, without_session
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha
from tests.integration.test_personal_app import _pair, _sam

PDF = b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def _token(admin: AdminClient) -> str:
    _sam(admin)
    return _pair(
        admin,
        "personal",
        {"id": "sams-pixel", "name": "Sam's Pixel", "use": "personal", "user_id": "sam"},
    )["delivered"]["token"]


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


def test_quick_add_adds_once_through_the_funnel(connected: AdminClient, ha: MockHA) -> None:
    token = _token(connected)
    headers = {"X-Panel-Token": token}
    with without_session(connected) as raw:
        offered = raw.get("/api/agent/personal/quick", headers=headers)
        assert offered.status_code == 200, offered.text
        said = offered.json()
        assert said["person"] == "Sam"
        assert "todo.shopping" in [entry["id"] for entry in said["lists"]]
        assert said["calendar"] == "calendar.family", "the calendar that takes events"
        assert said["inbox"] is True

        item = {"client_id": "a1b2c3d4-0001", "kind": "todo", "title": "Eggs",
                "list": "todo.shopping"}
        first = raw.post("/api/agent/personal/do", headers=headers, json=item)
        assert first.status_code == 200, first.text
        again = raw.post("/api/agent/personal/do", headers=headers, json=item)
        assert again.status_code == 200 and again.json()["again"] is True
        adds = [c for c in ha.service_calls if c.service == "add_item"]
        assert len(adds) == 1, "the queue's retry is not a second Eggs"
        assert adds[0].service_data == {"item": "Eggs"}

        event = raw.post("/api/agent/personal/do", headers=headers, json={
            "client_id": "a1b2c3d4-0002", "kind": "event", "title": "Dentist",
            "start": "2026-12-04T15:00:00-08:00", "end": "2026-12-04T16:00:00-08:00",
        })
        assert event.status_code == 200, event.text
        made = next(c for c in ha.service_calls if c.service == "create_event")
        assert made.target["entity_id"] == "calendar.family", "the default calendar"
        assert made.service_data["summary"] == "Dentist"

        nothing = raw.post("/api/agent/personal/do", headers=headers,
                           json={"kind": "todo", "title": "  "})
        assert nothing.status_code == 422


def test_a_task_carries_its_due_date_only_to_a_list_that_keeps_one(
    connected: AdminClient, ha: MockHA, app
) -> None:
    token = _token(connected)
    headers = {"X-Panel-Token": token}
    with without_session(connected) as raw:
        said = raw.get("/api/agent/personal/quick", headers=headers).json()
        offered = {entry["id"]: entry for entry in said["task_lists"]}
        assert said["task_list"] in offered and "todo.shopping" in offered
        assert offered["todo.shopping"]["due"] is False, "no due dates said yet"
        plain = raw.post("/api/agent/personal/do", headers=headers, json={
            "kind": "task", "title": "Return library books", "due": "2026-12-09",
            "list": "todo.shopping"})
        assert plain.status_code == 200, plain.text
        assert plain.json()["due"] == ""
        app.state.ctx.states._on_entities_event(  # noqa: SLF001
            {"a": {"todo.shopping": {"s": "0", "a": {"supported_features": 16 | 1}}}}
        )
        dated = raw.post("/api/agent/personal/do", headers=headers, json={
            "kind": "task", "title": "Pay the plumber", "due": "2026-12-10",
            "list": "todo.shopping"})
        assert dated.status_code == 200, dated.text
        wrong = raw.post("/api/agent/personal/do", headers=headers, json={
            "kind": "task", "title": "X", "due": "next week", "list": "todo.shopping"})
        assert wrong.status_code == 422
    adds = [c.service_data for c in ha.service_calls if c.service == "add_item"]
    assert adds == [{"item": "Return library books"},
                    {"item": "Pay the plumber", "due_date": "2026-12-10"}]


def test_a_kids_phone_adds_to_lists_but_not_to_calendars(
    connected: AdminClient, ha: MockHA
) -> None:
    token = _token(connected)
    current = connected.get("/api/permissions").json()["config"]
    saved = connected.put(
        "/api/permissions", json={**current, "people": {"person_sam": {"profile": "kid"}}}
    )
    assert saved.status_code == 200, saved.text
    headers = {"X-Panel-Token": token}
    with without_session(connected) as raw:
        said = raw.get("/api/agent/personal/quick", headers=headers).json()
        assert said["calendars"] == [] and said["calendar"] is None
        assert said["lists"], "a Kid may add to the shopping list"
        refused = raw.post("/api/agent/personal/do", headers=headers, json={
            "kind": "event", "title": "Party", "calendar": "calendar.family",
            "start": "2026-12-04T15:00:00-08:00", "end": "2026-12-04T16:00:00-08:00",
        })
        assert refused.status_code == 403
        assert not [c for c in ha.service_calls if c.service == "create_event"]
        added = raw.post("/api/agent/personal/do", headers=headers,
                         json={"kind": "todo", "title": "Juice", "list": "todo.shopping"})
        assert added.status_code == 200, added.text


def test_the_write_routes_take_the_key_from_the_header_only(
    admin_client: AdminClient,
) -> None:
    token = _token(admin_client)
    with without_session(admin_client) as raw:
        by_query = raw.post(f"/api/agent/personal/do?token={token}",
                            json={"kind": "todo", "title": "Eggs"})
        assert by_query.status_code == 401
        assert raw.get("/api/agent/personal/quick").status_code == 401
    admin_client.patch("/api/panels/sams-pixel", json={"use": "room"})
    with without_session(admin_client) as raw:
        room = raw.get("/api/agent/personal/quick", headers={"X-Panel-Token": token})
        assert room.status_code == 409, "a room's screen has no quick add"


def test_a_shared_pdf_waits_in_the_household_inbox(admin_client: AdminClient) -> None:
    token = _token(admin_client)
    headers = {"X-Panel-Token": token}
    with without_session(admin_client) as raw:
        shared = raw.post(
            "/api/agent/personal/share", headers=headers,
            data={"to": "inbox", "note": "School trip form", "client_id": "share-0001"},
            files={"file": ("trip.pdf", PDF, "application/pdf")},
        )
        assert shared.status_code == 200, shared.text
        assert shared.json()["item"]["kind"] == "pdf"
        again = raw.post(
            "/api/agent/personal/share", headers=headers,
            data={"to": "inbox", "client_id": "share-0001"},
            files={"file": ("trip.pdf", PDF, "application/pdf")},
        )
        assert again.json()["again"] is True
        refused = raw.post(
            "/api/agent/personal/share", headers=headers, data={"to": "inbox"},
            files={"file": ("x.pdf", b"#!/bin/sh\necho hi\n", "application/pdf")},
        )
        assert refused.status_code == 422, "the bytes decide, not the name or the type"
        assert raw.get("/api/inbox").status_code == 401, "the inbox is the admin's"

    listed = admin_client.get("/api/inbox").json()
    assert listed["pending"] == 1
    item = listed["items"][0]
    assert (item["by_name"], item["note"], item["name"]) == ("Sam", "School trip form", "trip.pdf")
    opened = admin_client.get(f"/api/inbox/{item['id']}/file")
    assert opened.status_code == 200 and opened.content == PDF
    assert opened.headers["content-type"] == "application/pdf"
    assert "sandbox" in opened.headers["content-security-policy"]
    marked = admin_client.post(f"/api/inbox/{item['id']}", json={"status": "done"})
    assert marked.status_code == 200 and marked.json()["status"] == "done"
    assert admin_client.get("/api/inbox").json()["pending"] == 0
    assert admin_client.delete(f"/api/inbox/{item['id']}").status_code == 200
    assert admin_client.get("/api/inbox").json()["items"] == []


def test_shared_words_wait_in_the_inbox_and_never_show_on_a_screen(
    admin_client: AdminClient,
) -> None:
    token = _token(admin_client)
    headers = {"X-Panel-Token": token}
    with without_session(admin_client) as raw:
        shared = raw.post("/api/agent/personal/share", headers=headers, data={
            "to": "inbox", "text": "Bake sale Friday 3 PM, bring cookies",
            "client_id": "share-text-01"})
        assert shared.status_code == 200, shared.text
        assert shared.json()["item"]["kind"] == "text"
        shown = raw.post("/api/agent/personal/share", headers=headers,
                         data={"to": "show", "text": "Hello"})
        assert shown.status_code == 422
        empty = raw.post("/api/agent/personal/share", headers=headers,
                         data={"to": "inbox", "text": "   "})
        assert empty.status_code == 422
    items = admin_client.get("/api/inbox").json()["items"]
    assert [(i["kind"], i["by_name"]) for i in items] == [("text", "Sam")]


def test_the_poll_carries_the_widgets_only_when_asked(admin_client: AdminClient) -> None:
    token = _token(admin_client)
    headers = {"X-Panel-Token": token}
    with without_session(admin_client) as raw:
        plain = raw.get("/api/agent/personal", headers=headers).json()
        assert "chores" not in plain and "household" not in plain
        asked = raw.get("/api/agent/personal", headers=headers,
                        params={"widgets": "chores,household"}).json()
    assert asked["chores"] == []
    assert asked["household"]["home"] == [] and asked["household"]["open"] == []


def test_the_chores_widget_claims_a_chore_up_for_grabs_and_feeds_a_pet(
    connected: AdminClient,
) -> None:
    """#136: the widget's chores up for grabs and pets come with its chores; a
    tap claims one for the phone's person (their points) or feeds a pet by
    them, once per client id, and a feeding can be taken back."""
    admin = connected
    assert admin.put("/api/chores/setup/chores/bins", json={
        "id": "bins", "name": "Take the bins out", "assignee": "anyone", "points": 4,
        "schedule": {"kind": "daily"}, "window": {"end": "23:59"},
    }).status_code == 200
    assert admin.put("/api/chores/setup/pets/biscuit", json={
        "id": "biscuit", "name": "Biscuit", "species": "dog"}).status_code == 200
    token = _token(admin)
    headers = {"X-Panel-Token": token}
    with without_session(admin) as raw:
        polled = raw.get("/api/agent/personal", headers=headers,
                         params={"widgets": "chores"}).json()
        assert [(g["id"], g["points"]) for g in polled["grabs"]] == [("bins", 4)]
        assert polled["pets"] == [{"id": "biscuit", "name": "Biscuit", "fed": []}]

        claim = {"client_id": "a1b2c3d4-0101", "kind": "claim", "chore_id": "bins"}
        claimed = raw.post("/api/agent/personal/do", headers=headers, json=claim)
        assert claimed.status_code == 200, claimed.text
        assert claimed.json()["grabs"] == []
        assert [(c["id"], c["done"]) for c in claimed.json()["chores"]] == [("bins", True)]
        again = raw.post("/api/agent/personal/do", headers=headers, json=claim)
        assert again.json()["again"] is True
        gone = raw.post("/api/agent/personal/do", headers=headers,
                        json={"client_id": "a1b2c3d4-0102", "kind": "claim", "chore_id": "bins"})
        assert gone.status_code == 422, "done already: not up for grabs"

        fed = raw.post("/api/agent/personal/do", headers=headers,
                       json={"client_id": "a1b2c3d4-0103", "kind": "fed", "pet_id": "biscuit"})
        assert fed.status_code == 200, fed.text
        assert [f["by_name"] for f in fed.json()["pets"][0]["fed"]] == ["Sam"]
        twice = raw.post("/api/agent/personal/do", headers=headers,
                         json={"client_id": "a1b2c3d4-0104", "kind": "fed", "pet_id": "biscuit"})
        assert twice.status_code == 422, "fed a moment ago: needs saying twice"
        undone = raw.post("/api/agent/personal/do", headers=headers, json={
            "client_id": "a1b2c3d4-0105", "kind": "fed", "pet_id": "biscuit", "undo": True})
        assert undone.json()["pets"][0]["fed"] == []
        nobody = raw.post("/api/agent/personal/do", headers=headers,
                          json={"client_id": "a1b2c3d4-0106", "kind": "fed", "pet_id": "rex"})
        assert nobody.status_code == 422
    sam = next(p for p in admin.get("/api/chores/today").json()["people"]
               if p["id"] == "person_sam")
    assert sam["points"] == 4


def test_sniff_knows_photos_and_pdfs_by_their_bytes() -> None:
    assert inbox.sniff(PDF)[0] == "pdf"
    assert inbox.sniff(JPEG)[1] == "image/jpeg"
    assert inbox.sniff(b"RIFF\x00\x00\x00\x00WEBPVP8 ")[1] == "image/webp"
    assert inbox.sniff(b"\x00\x00\x00\x18ftypheic")[0] == "photo"
    assert inbox.sniff(b"<svg onload=alert(1)>") is None
    assert inbox.sniff(b"XXXX\x00\x00\x00\x00WEBP") is None


class _Policy:
    def __init__(self, profile: str, domains: frozenset[str] | None, ended: bool = False):
        self.profile, self.domains, self.ended = profile, domains, ended


def test_may_reads_every_policy() -> None:
    kid = _Policy("kid", frozenset({"todo", "light"}))
    assert quick.may([], "calendar")
    assert quick.may([kid], "todo") and not quick.may([kid], "calendar")
    assert not quick.may([_Policy("guest", None, ended=True)], "todo")


def test_household_names_who_is_home_and_what_is_open() -> None:
    class Ha:
        async def send_command(self, kind: str, **_: Any) -> Any:
            return [
                {"entity_id": "person.sam", "state": "home",
                 "attributes": {"friendly_name": "Sam"}},
                {"entity_id": "person.alex", "state": "not_home",
                 "attributes": {"friendly_name": "Alex"}},
                {"entity_id": "binary_sensor.back_door", "state": "on",
                 "attributes": {"friendly_name": "Back door", "device_class": "door"}},
                {"entity_id": "binary_sensor.motion", "state": "on",
                 "attributes": {"device_class": "motion"}},
                {"entity_id": "cover.garage", "state": "open",
                 "attributes": {"friendly_name": "Garage", "device_class": "garage"}},
            ]

    class Permissions:
        def __init__(self, policies: list[Any]) -> None:
            self.policies = policies

        def policies_for(self, caller: str) -> list[Any]:
            return self.policies

    class Panel:
        id = "p"

    class Ctx:
        ha = Ha()
        permissions = Permissions([])

    said = asyncio.run(quick.household(Ctx(), Panel()))
    assert said == {"home": ["Sam"], "away": ["Alex"], "open": ["Back door", "Garage"],
                    "open_count": 2}

    class KidCtx(Ctx):
        permissions = Permissions([_Policy("kid", frozenset({"todo"}))])

    kid = asyncio.run(quick.household(KidCtx(), Panel()))
    assert "open" not in kid, "a Kid's phone is not told which doors are open"
