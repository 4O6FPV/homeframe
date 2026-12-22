"""Bring your own services (#138): the accounts a household already has, with no
Home Assistant, against in-memory servers (tests/doubles/)."""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.fake_caldav import FakeCalDAV
from tests.doubles.fake_paperless import PDF, FakePaperless
from tests.doubles.fake_paperless import TOKEN as PAPERLESS_TOKEN
from tests.doubles.fake_tasks import TODOIST_TOKEN, FakeTodoist

PUBLIC = "93.184.216.34"

SWIM = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:swim-1
DTSTART;TZID=America/New_York:20261201T173000
DTEND;TZID=America/New_York:20261201T183000
RRULE:FREQ=WEEKLY;BYDAY=TU,TH
SUMMARY:Swim lessons
END:VEVENT
END:VCALENDAR
"""
WINDOW = {"start": "2026-12-01T00:00:00-05:00", "end": "2026-12-15T00:00:00-05:00"}


@pytest.fixture(autouse=True)
def resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    from homeframe.standalone import ics

    async def resolve(host: str, port: int) -> list[str]:
        return [PUBLIC]

    monkeypatch.setattr(ics, "_resolve", resolve)


@pytest.fixture
def icloud(admin_client: AdminClient) -> FakeCalDAV:
    """iCloud as CalDAV sees it: sign-in on one host, calendars on another."""
    server = FakeCalDAV(host="caldav.icloud.com", home_host="p42-caldav.icloud.com")
    server.add_calendar("home", name="Home", colour="#C58AF0")
    server.add_calendar("holidays", name="US Holidays", writable=False)
    server.add_calendar("reminders", name="Reminders", components=("VTODO",))
    server.put("home", "swim-1.ics", SWIM)
    admin_client.raw.app.state.ctx.local._transport = server.transport
    return server


def _connect(admin_client: AdminClient, server: FakeCalDAV) -> dict:
    connected = admin_client.post("/api/connections/dav", json={
        "provider": "icloud", "username": server.username, "password": server.password})
    assert connected.status_code == 200, connected.text
    return connected.json()


def _events(admin_client: AdminClient, entity_id: str) -> dict:
    got = admin_client.get(
        "/api/ha/calendar", params={"entity_ids": entity_id, "editable": "true", **WINDOW})
    assert got.status_code == 200, got.text
    return got.json()


def test_icloud_is_connected_with_an_app_password_that_never_comes_back(
    admin_client: AdminClient, icloud: FakeCalDAV
) -> None:
    refused = admin_client.post("/api/connections/dav", json={
        "provider": "icloud", "username": icloud.username, "password": "wrong"})
    assert refused.status_code == 422
    assert "app password" in refused.json()["detail"]
    assert admin_client.get("/api/standalone").json()["dav_accounts"] == []

    body = _connect(admin_client, icloud)
    account = body["standalone"]["dav_accounts"][0]
    assert (account["id"], account["provider"], account["label"]) == (
        "icloud_dav", "icloud", icloud.username)
    assert [c["name"] for c in body["calendars"]] == ["Home", "US Holidays"]
    assert [c["name"] for c in body["lists"]] == ["Reminders"]
    assert body["calendars"][1]["writable"] is False

    again = admin_client.post("/api/connections/dav", json={
        "provider": "icloud", "username": icloud.username, "password": icloud.password})
    assert again.status_code == 409

    audit = (admin_client.raw.app.state.ctx.settings.data_dir / "audit.jsonl").read_text()
    assert "connections.dav.connect" in audit
    for text in (
        admin_client.post("/api/connections/dav", json={
            "provider": "icloud", "username": icloud.username, "password": icloud.password}).text,
        admin_client.get("/api/standalone").text,
        admin_client.get("/api/connections").text,
        admin_client.get("/api/connections/dav/icloud_dav/collections").text,
        audit,
    ):
        assert icloud.password not in text


def test_an_event_added_on_a_screen_lands_in_the_icloud_calendar(
    admin_client: AdminClient, icloud: FakeCalDAV
) -> None:
    body = _connect(admin_client, icloud)
    home = next(c for c in body["calendars"] if c["name"] == "Home")
    added = admin_client.post(
        "/api/connections/dav/icloud_dav/calendars", json={"url": home["url"]})
    assert added.status_code == 200, added.text
    calendar = added.json()["calendars"][0]
    assert (calendar["entity_id"], calendar["kind"], calendar["writable"], calendar["colour"]) == (
        "calendar.homeframe_home", "caldav", True, "#c58af0")
    assert calendar["link_host"] == icloud.username and calendar["has_password"] is False
    assert admin_client.post(
        "/api/connections/dav/icloud_dav/calendars", json={"url": home["url"]}
    ).status_code == 409
    # Only the account's own calendars are read with its password.
    assert admin_client.post(
        "/api/connections/dav/icloud_dav/calendars",
        json={"url": "https://p42-caldav.icloud.com/someone-else/"},
    ).status_code == 404

    entity = calendar["entity_id"]
    listed = _events(admin_client, entity)
    assert listed["editable"] == {entity: ["create", "delete", "update"]}
    swims = [e for e in listed["events"] if e["summary"] == "Swim lessons"]
    assert len(swims) == 4 and swims[0]["recurrence_id"] and swims[0]["uid"] == "swim-1"

    made = admin_client.post("/api/ha/calendar/event", json={
        "entity_id": entity, "summary": "Vet", "start": "2026-12-05T09:00:00-05:00",
        "end": "2026-12-05T10:00:00-05:00", "location": "Main St"})
    assert made.status_code == 200, made.text
    assert any("SUMMARY:Vet" in text for text in icloud.texts("home"))
    vet = next(e for e in _events(admin_client, entity)["events"] if e["summary"] == "Vet")

    changed = admin_client.post("/api/ha/calendar/event/update", json={
        "entity_id": entity, "uid": vet["uid"], "summary": "Vet (cat)",
        "start": "2026-12-05T10:00:00-05:00", "end": "2026-12-05T11:00:00-05:00"})
    assert changed.status_code == 200, changed.text
    gone = admin_client.post("/api/ha/calendar/event/delete", json={
        "entity_id": entity, "uid": "swim-1", "recurrence_id": swims[1]["recurrence_id"]})
    assert gone.status_code == 200, gone.text
    after = _events(admin_client, entity)["events"]
    assert sorted(e["summary"] for e in after) == [
        "Swim lessons", "Swim lessons", "Swim lessons", "Vet (cat)"]

    # A calendar can be in its own lane (#129) and still be written to; a
    # change that says nothing of writing keeps it.
    lane = admin_client.put(f"/api/standalone/calendars/{calendar['id']}", json={
        "name": "Home", "kind": "caldav", "own_lane": True})
    assert lane.status_code == 200, lane.text
    kept = lane.json()["calendars"][0]
    assert (kept["own_lane"], kept["writable"], kept["account"]) == (True, True, "icloud_dav")
    assert _events(admin_client, entity)["editable"] == {entity: ["create", "delete", "update"]}

    # Turned read-only in the admin, the sheet offers nothing and a write is refused.
    locked = admin_client.put(f"/api/standalone/calendars/{calendar['id']}", json={
        "name": "Home", "kind": "caldav", "writable": False})
    assert locked.status_code == 200, locked.text
    assert locked.json()["calendars"][0]["account"] == "icloud_dav"
    assert _events(admin_client, entity)["editable"] == {}
    assert admin_client.post("/api/ha/calendar/event", json={
        "entity_id": entity, "summary": "No", "start": "2026-12-06T09:00:00-05:00",
        "end": "2026-12-06T10:00:00-05:00"}).status_code == 422


def test_a_read_only_calendar_of_the_account_is_never_writable(
    admin_client: AdminClient, icloud: FakeCalDAV
) -> None:
    body = _connect(admin_client, icloud)
    holidays = next(c for c in body["calendars"] if c["name"] == "US Holidays")
    added = admin_client.post("/api/connections/dav/icloud_dav/calendars",
                              json={"url": holidays["url"], "writable": True}).json()
    assert added["calendars"][0]["writable"] is False


def test_each_connection_says_how_it_is_doing_and_goes_when_disconnected(
    admin_client: AdminClient, icloud: FakeCalDAV
) -> None:
    assert admin_client.get("/api/connections").json() == {"connections": []}
    body = _connect(admin_client, icloud)
    listed = admin_client.get("/api/connections").json()["connections"]
    assert [(c["id"], c["kind"], c["name"], c["state"], c["help"]) for c in listed] == [
        ("icloud_dav", "icloud", "Apple iCloud", "needs", "icloud-calendar")]
    home = next(c for c in body["calendars"] if c["name"] == "Home")
    admin_client.post("/api/connections/dav/icloud_dav/calendars", json={"url": home["url"]})
    _events(admin_client, "calendar.homeframe_home")
    assert admin_client.get("/api/connections").json()["connections"][0]["state"] == "ok"
    board = admin_client.get("/api/status/dependencies").json()["dependencies"]
    assert {"connection.icloud_dav": "ok"}.items() <= {s["key"]: s["state"] for s in board}.items()

    # The app password is revoked at Apple: said, with the last good copy kept.
    icloud.password = "revoked-at-apple"
    admin_client.post("/api/standalone/calendars/home/refresh")
    failing = admin_client.get("/api/connections").json()["connections"][0]
    assert failing["state"] == "degraded" and "app password" in failing["message"]
    renewed = admin_client.put(
        "/api/connections/dav/icloud_dav", json={"password": "revoked-at-apple"})
    assert renewed.status_code == 200, renewed.text
    _events(admin_client, "calendar.homeframe_home")
    assert admin_client.get("/api/connections").json()["connections"][0]["state"] == "ok"

    gone = admin_client.delete("/api/connections/dav/icloud_dav")
    assert gone.status_code == 200, gone.text
    assert gone.json()["dav_accounts"] == [] and gone.json()["calendars"] == []
    assert admin_client.get("/api/connections").json() == {"connections": []}
    secrets = admin_client.raw.app.state.ctx.local.store
    assert secrets.dav_password("icloud_dav") == "" and secrets.calendar_url("home") == ""


def test_connections_are_for_admins(admin_client: AdminClient) -> None:
    with without_session(admin_client) as anonymous:
        assert anonymous.get("/api/connections").status_code in (401, 403)
        assert anonymous.post("/api/connections/dav", json={
            "provider": "icloud", "username": "x", "password": "y"}).status_code in (401, 403)


# --- task managers ---------------------------------------------------------------------


@pytest.fixture
def todoist(admin_client: AdminClient) -> FakeTodoist:
    server = FakeTodoist()
    admin_client.raw.app.state.ctx.local._transport = server.transport
    return server


def _shopping(admin_client: AdminClient) -> list[tuple[str, str]]:
    items = admin_client.get(
        "/api/ha/todo", params={"entity_id": "todo.homeframe_shopping"}).json()["items"]
    return sorted((i["summary"], i["status"]) for i in items)


def test_todoist_is_linked_to_the_shopping_list_both_ways(
    admin_client: AdminClient, todoist: FakeTodoist
) -> None:
    groceries = todoist.project("Groceries", ["Milk"])
    todoist.project("Work")
    admin_client.post(
        "/api/ha/todo/add", json={"entity_id": "todo.homeframe_shopping", "item": "Batteries"})

    refused = admin_client.put("/api/connections/todoist", json={"token": "wrong-token-here"})
    assert refused.status_code == 422 and "Todoist" in refused.json()["detail"]
    assert admin_client.get("/api/standalone").json()["todoist"] is None

    connected = admin_client.put("/api/connections/todoist", json={"token": TODOIST_TOKEN})
    assert connected.status_code == 200, connected.text
    assert [(p["name"], p["linked"], p["in_home_assistant"])
            for p in connected.json()["lists"]] == [("Groceries", "", ""), ("Work", "", "")]
    assert connected.json()["standalone"]["todoist"]["error"] == ""

    linked = admin_client.post("/api/connections/tasks/link", json={
        "source": "todoist", "remote_id": groceries, "list_id": "shopping"})
    assert linked.status_code == 200, linked.text
    shopping = next(item for item in linked.json()["lists"] if item["id"] == "shopping")
    assert (shopping["source"], shopping["status"]["state"], shopping["open"]) == (
        "todoist", "ok", 2)
    assert _shopping(admin_client) == [("Batteries", "needs_action"), ("Milk", "needs_action")]
    assert sorted(todoist.open(groceries)) == ["Batteries", "Milk"]
    again = admin_client.post("/api/connections/tasks/link", json={
        "source": "todoist", "remote_id": groceries})
    assert again.status_code == 409
    listed = admin_client.get("/api/connections/tasks/todoist/lists").json()["lists"]
    assert listed[0]["linked"] == "shopping"

    # A screen adds and ticks; the Todoist app adds; both see both.
    admin_client.post(
        "/api/ha/todo/add", json={"entity_id": "todo.homeframe_shopping", "item": "Coffee"})
    admin_client.post("/api/ha/todo/update", json={
        "entity_id": "todo.homeframe_shopping", "item": "Milk", "status": "completed"})
    assert sorted(todoist.open(groceries)) == ["Batteries", "Coffee"]
    todoist.task(groceries, "Butter")
    synced = admin_client.post("/api/connections/tasks/sync/shopping")
    assert synced.status_code == 200, synced.text
    assert _shopping(admin_client) == [
        ("Batteries", "needs_action"), ("Butter", "needs_action"), ("Coffee", "needs_action"),
        ("Milk", "completed")]

    health = admin_client.get("/api/connections").json()["connections"]
    assert [(c["id"], c["state"], c["help"]) for c in health] == [("todoist", "ok", "todoist")]

    # A new list for another project, then all of it disconnected: the lists stay.
    work = next(p for p in listed if p["name"] == "Work")
    made = admin_client.post("/api/connections/tasks/link", json={
        "source": "todoist", "remote_id": work["remote_id"]})
    assert "work" in [item["id"] for item in made.json()["lists"]]
    for text in (connected.text, linked.text, made.text, admin_client.get("/api/standalone").text,
                 admin_client.get("/api/connections").text,
                 (admin_client.raw.app.state.ctx.settings.data_dir / "audit.jsonl").read_text()):
        assert TODOIST_TOKEN not in text
    gone = admin_client.delete("/api/connections/todoist")
    assert gone.status_code == 200, gone.text
    assert gone.json()["todoist"] is None
    assert all("source" not in item for item in gone.json()["lists"])
    assert len(_shopping(admin_client)) == 4
    assert admin_client.raw.app.state.ctx.local.store.service_token("todoist") == ""
    assert admin_client.get("/api/connections").json() == {"connections": []}


def test_a_linked_list_can_be_unlinked_and_keeps_its_items(
    admin_client: AdminClient, todoist: FakeTodoist
) -> None:
    groceries = todoist.project("Groceries", ["Milk"])
    admin_client.put("/api/connections/todoist", json={"token": TODOIST_TOKEN})
    admin_client.post("/api/connections/tasks/link", json={
        "source": "todoist", "remote_id": groceries, "list_id": "shopping"})
    unlinked = admin_client.delete("/api/connections/tasks/link/shopping")
    assert unlinked.status_code == 200, unlinked.text
    assert _shopping(admin_client) == [("Milk", "needs_action")]
    # Homeframe's alone again: a new item stays here.
    admin_client.post(
        "/api/ha/todo/add", json={"entity_id": "todo.homeframe_shopping", "item": "Tea"})
    assert todoist.open(groceries) == ["Milk"]
    assert admin_client.delete("/api/connections/tasks/link/shopping").status_code == 404
    assert admin_client.post("/api/connections/tasks/sync/shopping").status_code == 404


def test_a_list_home_assistant_already_has_is_not_linked_twice(
    admin_client: AdminClient, todoist: FakeTodoist, monkeypatch: pytest.MonkeyPatch
) -> None:
    from homeframe.standalone import tasks

    groceries = todoist.project("Groceries")
    admin_client.put("/api/connections/todoist", json={"token": TODOIST_TOKEN})
    monkeypatch.setattr(
        tasks, "ha_twin",
        lambda ctx, source, name: "todo.groceries" if name == "Groceries" else "")
    listed = admin_client.get("/api/connections/tasks/todoist/lists").json()["lists"]
    assert listed[0]["in_home_assistant"] == "todo.groceries"
    refused = admin_client.post("/api/connections/tasks/link", json={
        "source": "todoist", "remote_id": groceries})
    assert refused.status_code == 409 and "todo.groceries" in refused.json()["detail"]
    anyway = admin_client.post("/api/connections/tasks/link", json={
        "source": "todoist", "remote_id": groceries, "anyway": True})
    assert anyway.status_code == 200, anyway.text


# --- documents: Paperless-ngx and a Nextcloud folder ---------------------------------------


@pytest.fixture
def paperless(admin_client: AdminClient) -> FakePaperless:
    server = FakePaperless()
    admin_client.raw.app.state.ctx.local._transport = server.transport
    return server


def _share(admin_client: AdminClient, name: str = "School letter") -> str:
    from homeframe.panels.inbox import inbox_of

    record = inbox_of(admin_client.raw.app.state.ctx).add(
        PDF, name=name, note="Trip on Friday", by="mia", by_name="Mia", via="phone")
    return record["id"]


def test_an_inbox_document_is_stored_in_paperless_with_tags(
    admin_client: AdminClient, paperless: FakePaperless
) -> None:
    assert admin_client.get("/api/connections/documents").json() == {"destinations": []}
    refused = admin_client.put("/api/connections/paperless", json={
        "url": paperless.url, "token": "not-the-token"})
    assert refused.status_code == 422 and "token" in refused.json()["detail"]
    assert admin_client.put(
        "/api/connections/paperless", json={"url": paperless.url}).status_code == 422

    connected = admin_client.put("/api/connections/paperless", json={
        "url": paperless.url + "/", "token": PAPERLESS_TOKEN,
        "tags": ["Homeframe", "homeframe", " Family "]})
    assert connected.status_code == 200, connected.text
    link = connected.json()["paperless"]
    assert (link["url"], link["tags"], link["has_token"]) == (
        paperless.url, ["Homeframe", "Family"], True)
    assert [d["service"] for d in
            admin_client.get("/api/connections/documents").json()["destinations"]] == ["paperless"]

    item = _share(admin_client)
    stored = admin_client.post(f"/api/connections/documents/{item}", json={
        "service": "paperless", "title": "School trip letter", "tags": ["School"]})
    assert stored.status_code == 200, stored.text
    assert (stored.json()["status"], stored.json()["filed"]["service"]) == ("done", "paperless")
    document_id = max(paperless.documents)
    document = paperless.documents[document_id]
    assert (document["title"], document["data"], document["content_type"]) == (
        "School trip letter", PDF, "application/pdf")
    assert document["filename"] == "School letter.pdf"
    # The household's tags and this document's, made in Paperless when missing.
    assert paperless.tag_names(document_id) == ["Family", "Homeframe", "School"]
    listed = admin_client.get("/api/inbox").json()
    assert listed["pending"] == 0 and listed["items"][0]["filed"]["service"] == "paperless"

    # A corrected setting keeps the token; a new address asks for it again.
    assert admin_client.put("/api/connections/paperless", json={
        "url": paperless.url, "tags": ["Homeframe"]}).status_code == 200
    assert admin_client.put("/api/connections/paperless", json={
        "url": "http://elsewhere.example.test:8000"}).status_code == 422
    health = admin_client.get("/api/connections").json()["connections"]
    assert [(c["id"], c["state"], c["help"]) for c in health] == [
        ("paperless", "ok", "paperless")]
    for text in (connected.text, stored.text, admin_client.get("/api/standalone").text,
                 admin_client.get("/api/connections").text,
                 (admin_client.raw.app.state.ctx.settings.data_dir / "audit.jsonl").read_text()):
        assert PAPERLESS_TOKEN not in text

    # Paperless goes away: said, and the item is not marked done.
    other = _share(admin_client, "Receipt")
    paperless.token = "rotated"
    failed = admin_client.post(
        f"/api/connections/documents/{other}", json={"service": "paperless"})
    assert failed.status_code == 502 and "token" in failed.json()["detail"]
    assert admin_client.get("/api/inbox").json()["pending"] == 1
    assert admin_client.get("/api/connections").json()["connections"][0]["state"] == "degraded"

    gone = admin_client.delete("/api/connections/paperless")
    assert gone.json()["paperless"] is None
    assert admin_client.raw.app.state.ctx.local.store.service_token("paperless") == ""
    assert admin_client.post(
        "/api/connections/documents/nope", json={"service": "paperless"}).status_code == 404


def test_filing_fits_the_inbox_proposals_and_retention(
    admin_client: AdminClient, paperless: FakePaperless
) -> None:
    from homeframe.panels.inbox import inbox_of

    inbox = inbox_of(admin_client.raw.app.state.ctx)
    admin_client.put("/api/connections/paperless", json={
        "url": paperless.url, "token": PAPERLESS_TOKEN})

    # A flyer whose proposals still wait is stored, and still waits for them.
    flyer = _share(admin_client, "School flyer")
    inbox.update(flyer, lambda r: r.update(proposals=[
        {"id": "p1", "kind": "event", "status": "proposed", "title": "Concert"}]))
    stored = admin_client.post(f"/api/connections/documents/{flyer}", json={"service": "paperless"})
    assert stored.status_code == 200, stored.text
    assert (stored.json()["status"], stored.json()["filed"]["service"]) == ("pending", "paperless")
    assert [(h["what"], h["service"]) for h in stored.json()["history"]] == [("filed", "paperless")]

    # A pasted text has no file to store.
    text = inbox.add_text("Pick-up moved to 3 PM", name="", note="", by="mia",
                          by_name="Mia", via="admin")
    said = admin_client.post(
        f"/api/connections/documents/{text['id']}", json={"service": "paperless"})
    assert said.status_code == 422 and "text" in said.json()["detail"]

    # Once the retention setting deleted the original, it cannot be stored.
    old = _share(admin_client, "Old receipt")
    inbox.forget_file(old)
    gone = admin_client.post(f"/api/connections/documents/{old}", json={"service": "paperless"})
    assert gone.status_code == 404 and "retention" in gone.json()["detail"]
    assert len(paperless.documents) == 1


def test_paperless_documents_with_the_inbox_tag_come_into_the_inbox_once(
    admin_client: AdminClient, paperless: FakePaperless
) -> None:
    paperless.document("Old tax return", tags=["Taxes"])
    letter = paperless.document("Letter from the school", tags=["Homeframe inbox"])
    admin_client.put("/api/connections/paperless", json={
        "url": paperless.url, "token": PAPERLESS_TOKEN, "inbox_tag": "homeframe inbox"})
    pulled = admin_client.post("/api/connections/paperless/pull")
    # One came in: by this look, or by the loop's own a moment before it.
    assert pulled.status_code == 200 and pulled.json()["brought"] in (0, 1)
    items = admin_client.get("/api/inbox").json()["items"]
    assert [(i["name"], i["by_name"], i["via"], i["status"], i["kind"]) for i in items] == [
        ("Letter from the school", "Paperless-ngx", "paperless", "pending", "pdf")]
    # Looked at again, and with the item deleted here: it does not come back.
    assert admin_client.post("/api/connections/paperless/pull").json() == {"brought": 0}
    admin_client.delete(f"/api/inbox/{items[0]['id']}")
    assert admin_client.post("/api/connections/paperless/pull").json() == {"brought": 0}
    # Nothing was changed in Paperless.
    assert paperless.tag_names(letter) == ["Homeframe inbox"]
    assert {r.method for r in paperless.seen} == {"GET"}
    # What cannot go in the inbox (not a PDF or a picture) is passed over, once,
    # and does not hold up what comes after it.
    paperless.document("Budget spreadsheet", b"PK\x03\x04 not a pdf", tags=["Homeframe inbox"])
    paperless.document("Vaccination record", tags=["Homeframe inbox"])
    assert admin_client.post("/api/connections/paperless/pull").json() == {"brought": 1}
    assert admin_client.post("/api/connections/paperless/pull").json() == {"brought": 0}
    assert [i["name"] for i in admin_client.get("/api/inbox").json()["items"]] == [
        "Vaccination record"]


def test_larger_paperless_documents_stream_both_ways_within_the_inbox_limit(
    admin_client: AdminClient, paperless: FakePaperless, monkeypatch
) -> None:
    """#239: past the old 8 MB, up to the inbox's own limit, streamed to and
    from a file; a larger one is passed over for good and leaves nothing."""
    from homeframe.panels import inbox as inbox_module
    from homeframe.standalone import paperless as module

    assert module.MAX_DOCUMENT_BYTES == inbox_module.MAX_BYTES == 25 * 1024 * 1024
    scan = PDF + b"0" * (12 * 1024 * 1024)  # a 12 MB scan
    paperless.document("Big scan", scan, tags=["Homeframe inbox"])
    admin_client.put("/api/connections/paperless", json={
        "url": paperless.url, "token": PAPERLESS_TOKEN, "inbox_tag": "Homeframe inbox"})
    admin_client.post("/api/connections/paperless/pull")
    items = admin_client.get("/api/inbox").json()["items"]
    assert [(i["name"], i["bytes"]) for i in items] == [("Big scan", len(scan))]
    folder = admin_client.raw.app.state.ctx.settings.data_dir / "inbox"
    assert not list(folder.glob(".incoming-*"))

    # Stored back: the upload says its length and carries the whole file.
    stored = admin_client.post(f"/api/connections/documents/{items[0]['id']}",
                               json={"service": "paperless", "title": "Big scan again"})
    assert stored.status_code == 200, stored.text
    upload = next(r for r in paperless.seen if r.method == "POST"
                  and r.url.path == "/api/documents/post_document/")
    assert int(upload.headers["content-length"]) == len(upload.content)
    assert paperless.documents[max(paperless.documents)]["data"] == scan

    # Larger than the limit (made small here): passed over, once, nothing left.
    monkeypatch.setattr(module, "MAX_DOCUMENT_BYTES", 1024 * 1024)
    paperless.document("Too big", PDF + b"0" * (2 * 1024 * 1024), tags=["Homeframe inbox"])
    paperless.document("Small letter", tags=["Homeframe inbox"])
    assert admin_client.post("/api/connections/paperless/pull").json() == {"brought": 1}
    assert admin_client.post("/api/connections/paperless/pull").json() == {"brought": 0}
    assert {i["name"] for i in admin_client.get("/api/inbox").json()["items"]} == {
        "Big scan", "Small letter"}
    assert not list(folder.glob(".incoming-*"))


def test_an_inbox_document_is_stored_in_a_nextcloud_folder(admin_client: AdminClient) -> None:
    cloud = FakeCalDAV(host="cloud.example.test", root="/remote.php/dav/")
    cloud.add_calendar("personal", name="Personal")
    admin_client.raw.app.state.ctx.local._transport = cloud.transport
    connected = admin_client.post("/api/connections/dav", json={
        "provider": "nextcloud", "url": "https://cloud.example.test",
        "username": cloud.username, "password": cloud.password})
    assert connected.status_code == 200, connected.text
    assert [c["name"] for c in connected.json()["calendars"]] == ["Personal"]
    account = connected.json()["account"]
    assert admin_client.put(f"/api/connections/dav/{account}/folder",
                            json={"folder": "../etc"}).status_code == 422
    named = admin_client.put(f"/api/connections/dav/{account}/folder",
                             json={"folder": "/Documents/Homeframe/"})
    assert named.json()["dav_accounts"][0]["folder"] == "Documents/Homeframe"
    assert admin_client.get("/api/connections/documents").json()["destinations"] == [
        {"service": "nextcloud", "account": account, "name": "Nextcloud",
         "where": "Documents/Homeframe"}]

    for _ in range(2):
        item = _share(admin_client)
        stored = admin_client.post(f"/api/connections/documents/{item}", json={
            "service": "nextcloud", "account": account})
        assert stored.status_code == 200, stored.text
        assert stored.json()["filed"]["service"] == "nextcloud"
    folder = "/remote.php/dav/files/sam@example.test/Documents/Homeframe"
    # The second one never replaces the first.
    assert sorted(path.rsplit("/", 1)[1] for path in cloud.files) == [
        "School letter (2).pdf", "School letter.pdf"]
    assert all(data == PDF for data in cloud.files.values())
    assert folder in cloud.folders


def _jpeg(color: tuple[int, int, int] = (120, 160, 200)) -> bytes:
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(out, "JPEG")
    return out.getvalue()


def test_an_album_from_a_nextcloud_folder(admin_client: AdminClient) -> None:
    """#239: the pictures in one folder of a connected Nextcloud, over WebDAV
    with the account's app password, on the screens like any album."""
    from homeframe.pictures import remote

    remote._index.clear()
    remote._albums.clear()
    cloud = FakeCalDAV(host="cloud.example.test", root="/remote.php/dav/")
    cloud.add_calendar("personal", name="Personal")
    cloud.add_file("Photos/Frame/beach.jpg", _jpeg())
    cloud.add_file("Photos/Frame/Autumn walk.png", _jpeg((200, 120, 40)))
    cloud.add_file("Photos/Frame/notes.pdf", b"%PDF-1.4 not a picture")
    cloud.add_file("Photos/Frame/Older/deeper.jpg", _jpeg())
    cloud.add_file("Photos/Other/elsewhere.jpg", _jpeg())
    cloud.stray_hrefs = ["/remote.php/dav/files/sam%40example.test/Photos/Other/elsewhere.jpg",
                         "https://evil.example.test/remote.php/dav/files/x/Photos/Frame/a.jpg"]
    admin_client.raw.app.state.ctx.local._transport = cloud.transport
    connected = admin_client.post("/api/connections/dav", json={
        "provider": "nextcloud", "url": "https://cloud.example.test",
        "username": cloud.username, "password": cloud.password})
    assert connected.status_code == 200, connected.text
    account = connected.json()["account"]

    for wrong in (f"{account}:../etc", "nobody:Photos/Frame", f"{account}:"):
        refused = admin_client.post("/api/tv-hub/albums", json={
            "name": "x", "kind": "nextcloud", "source": wrong})
        assert refused.status_code in (400, 422), wrong
    made = admin_client.post("/api/tv-hub/albums", json={
        "name": "Frame", "kind": "nextcloud", "source": f"{account}:/Photos/Frame/"})
    assert made.status_code == 200, made.text
    album_id = made.json()["id"]

    albums = admin_client.get("/api/tv-hub/albums").json()
    frame = next(a for a in albums if a["id"] == album_id)
    # Only the folder's own pictures: not the PDF, the subfolder or anything elsewhere.
    assert (frame["kind"], frame["count"], frame["error"]) == ("nextcloud", 2, "")
    assert frame["source"] == f"{account}:Photos/Frame"
    photos = admin_client.get("/api/wallpapers", params={"albums": album_id}).json()["photos"]
    assert photos == frame["images"] and all(p.startswith("r/") for p in photos)

    before = len(cloud.seen)
    shown = admin_client.get(f"/api/wallpapers/img/{photos[1]}", params={"size": "hd"})
    assert shown.status_code == 200 and shown.content[:4] == b"RIFF"
    fetched = [r for r in cloud.seen[before:] if r.method == "GET"]
    assert [r.url.path.rsplit("/", 1)[1] for r in fetched] == ["beach.jpg"]
    assert fetched[0].headers["authorization"].startswith("Basic ")
    assert all(r.headers["host"] == "cloud.example.test" for r in cloud.seen)

    # A picture changed in Nextcloud is a new picture (its ETag), read on the next look.
    cloud.add_file("Photos/Frame/beach.jpg", _jpeg((10, 10, 10)))
    from homeframe.tv import store as tv_db

    row = dict(tv_db.q("select * from albums where id = ?", album_id)[0])
    assert asyncio_run(remote.read_now(row)) == ""
    assert remote.cached_keys(album_id)[1] != photos[1].removeprefix("r/")

    # The account goes: the album says so and keeps what it had.
    assert admin_client.delete(f"/api/connections/dav/{account}").status_code == 200
    assert "not connected" in asyncio_run(remote.read_now(row))
    assert len(remote.cached_keys(album_id)) == 2


def test_a_nextcloud_album_with_its_subfolders(admin_client: AdminClient) -> None:
    """#239: an album can read the folders inside its folder too, a few levels
    deep, never a folder on another host, and sorted by path below the folder."""
    from homeframe.pictures import remote
    from homeframe.standalone import caldav

    remote._index.clear()
    remote._albums.clear()
    cloud = FakeCalDAV(host="cloud.example.test", root="/remote.php/dav/")
    cloud.add_calendar("personal", name="Personal")
    cloud.add_file("Photos/Frame/top.jpg", _jpeg())
    cloud.add_file("Photos/Frame/2024/beach.jpg", _jpeg())
    cloud.add_file("Photos/Frame/2024/Summer/lake.jpg", _jpeg())
    cloud.add_file("Photos/Frame/a/b/c/three.jpg", _jpeg())
    cloud.add_file("Photos/Frame/a/b/c/d/four.jpg", _jpeg())
    cloud.add_file("Photos/Frame/.hidden/skip.jpg", _jpeg())
    cloud.add_file("Photos/Other/elsewhere.jpg", _jpeg())
    cloud.stray_folders = ["https://evil.example.test/remote.php/dav/files/x/Photos/Frame/x/",
                           "/remote.php/dav/files/sam%40example.test/Photos/Other/"]
    admin_client.raw.app.state.ctx.local._transport = cloud.transport
    connected = admin_client.post("/api/connections/dav", json={
        "provider": "nextcloud", "url": "https://cloud.example.test",
        "username": cloud.username, "password": cloud.password})
    account = connected.json()["account"]

    made = admin_client.post("/api/tv-hub/albums", json={
        "name": "All", "kind": "nextcloud", "source": f"{account}:Photos/Frame\nsubfolders"})
    assert made.status_code == 200, made.text
    album_id = made.json()["id"]
    frame = next(a for a in admin_client.get("/api/tv-hub/albums").json() if a["id"] == album_id)
    assert frame["source"] == f"{account}:Photos/Frame\nsubfolders"
    # top, 2024/beach, 2024/Summer/lake, a/b/c/three: not four levels down, not
    # the hidden folder, not the other host's folder or the folder outside.
    assert (frame["count"], frame["error"]) == (4, ""), frame
    assert all(r.headers["host"] == "cloud.example.test" for r in cloud.seen)
    listed = [r.url.path for r in cloud.seen if r.method == "PROPFIND" and "/files/" in r.url.path]
    assert not any("Other" in path or ".hidden" in path or "/d/" in path for path in listed)

    local = admin_client.raw.app.state.ctx.local
    dav = local.config().dav_account(account)
    found = asyncio_run(caldav.list_pictures(
        dav.server, dav.username, local.store.dav_password(account), "Photos/Frame",
        subfolders=True, transport=cloud.transport))
    assert [f.name for f in found] == ["beach.jpg", "lake.jpg", "three.jpg", "top.jpg"]
    capped = asyncio_run(caldav.list_pictures(
        dav.server, dav.username, local.store.dav_password(account), "Photos/Frame",
        subfolders=True, limit=2, transport=cloud.transport))
    assert len(capped) == 2
    # Without the option, the folder's own pictures only.
    alone = asyncio_run(caldav.list_pictures(
        dav.server, dav.username, local.store.dav_password(account), "Photos/Frame",
        transport=cloud.transport))
    assert [f.name for f in alone] == ["top.jpg"]


def asyncio_run(awaitable):
    import asyncio

    return asyncio.run(awaitable)
