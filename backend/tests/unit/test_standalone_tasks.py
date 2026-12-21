"""Task managers two-way with Homeframe's lists (standalone/tasks.py), against
Todoist, Microsoft Graph and CalDAV in memory (tests/doubles/)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from homeframe.ha.errors import HACommandError
from homeframe.standalone import accounts, ics, tasks
from homeframe.standalone.hub import LocalSources
from homeframe.standalone.model import CalendarAccount, DavAccount, LocalList
from homeframe.standalone.store import StandaloneStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.secrets import SecretStore
from tests.doubles.fake_caldav import FakeCalDAV
from tests.doubles.fake_tasks import (
    GRAPH_TOKEN,
    TODOIST_TOKEN,
    FakeGraphToDo,
    FakeTodoist,
    together,
)

PUBLIC = "93.184.216.34"
SHOPPING = "todo.homeframe_shopping"


@pytest.fixture(autouse=True)
def resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolve(host: str, port: int) -> list[str]:
        return [PUBLIC]

    monkeypatch.setattr(ics, "_resolve", resolve)


class NoHA:
    is_configured = False

    async def _send_remote(self, command_type: str, **payload: Any) -> Any:
        raise AssertionError("nothing goes to Home Assistant")


def _sources(tmp_path: Path, transport: Any) -> LocalSources:
    store = StandaloneStore(
        JsonStore(tmp_path / "store").collection("config"),
        SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key"),
    )
    local = LocalSources(store, transport=transport)
    store.update(lambda config: None)  # the two lists every install has
    local.rebuild_states()
    return local


def _link(local: LocalSources, list_id: str, source: str, remote_id: str,
          account: str = "") -> None:
    def apply(config: Any) -> None:
        target = config.list_(list_id)
        target.source, target.account, target.remote_id = source, account, remote_id

    local.store.update(apply)


async def _todo(local: LocalSources, service: str, entity_id: str = SHOPPING, **data: Any) -> Any:
    return await local.handle(NoHA(), "call_service", {
        "domain": "todo", "service": service, "target": {"entity_id": entity_id},
        "service_data": data})


async def _items(local: LocalSources, entity_id: str = SHOPPING) -> list[tuple[str, str]]:
    answer = await _todo(local, "get_items", entity_id)
    return [(i["summary"], i["status"]) for i in answer["response"][entity_id]["items"]]


@pytest.fixture
def todoist() -> FakeTodoist:
    return FakeTodoist()


@pytest.fixture
def local(tmp_path: Path, todoist: FakeTodoist) -> LocalSources:
    made = _sources(tmp_path, todoist.transport)
    made.store.set_service_token("todoist", TODOIST_TOKEN)
    return made


# --- Todoist's API -------------------------------------------------------------------


async def test_todoist_projects_and_tasks_are_read_page_by_page() -> None:
    server = FakeTodoist(page=2)
    groceries = server.project("Groceries", ["Milk", "Eggs", "Bread", "Tea", "Rice"])
    server.project("Work")
    server.project("Home")
    api = tasks.Todoist(TODOIST_TOKEN, server.transport)
    assert [p.name for p in await api.lists()] == ["Groceries", "Work", "Home"]
    assert [t.summary for t in await api.open_tasks(groceries)] == [
        "Milk", "Eggs", "Bread", "Tea", "Rice"]
    assert all(r.headers["authorization"] == f"Bearer {TODOIST_TOKEN}" for r in server.seen)


async def test_a_wrong_todoist_token_is_said_in_words() -> None:
    server = FakeTodoist()
    with pytest.raises(tasks.TaskError) as caught:
        await tasks.Todoist("not-the-token", server.transport).lists()
    assert caught.value.code == "denied" and "not-the-token" not in str(caught.value)


# --- a linked list: both ways -----------------------------------------------------------


async def test_linking_sends_up_what_was_here_and_brings_down_what_was_there(
    local: LocalSources, todoist: FakeTodoist
) -> None:
    groceries = todoist.project("Groceries", ["Milk", "Eggs"])
    await _todo(local, "add_item", item="Batteries")
    await _todo(local, "add_item", item="Stamps")
    await _todo(local, "update_item", item="Stamps", status="completed")
    assert todoist.open(groceries) == ["Milk", "Eggs"]  # not linked yet: nothing sent

    _link(local, "shopping", "todoist", groceries)
    await tasks.sync(local, "shopping")
    assert sorted(await _items(local)) == [
        ("Batteries", "needs_action"), ("Eggs", "needs_action"), ("Milk", "needs_action"),
        ("Stamps", "completed")]
    assert todoist.open(groceries) == ["Milk", "Eggs", "Batteries"]
    assert [t["content"] for t in todoist.tasks.values() if t["checked"]] == ["Stamps"]
    # Again, and again: nothing is doubled either side.
    await tasks.sync(local, "shopping")
    await tasks.sync(local, "shopping")
    assert len(await _items(local)) == 4 and len(todoist.tasks) == 4
    assert local.get(SHOPPING)["state"] == "3"
    assert local.get(SHOPPING)["attributes"]["source"] == "todoist"
    assert local.list_status("shopping")["state"] == "ok"


async def test_a_change_on_a_screen_goes_to_todoist_first(
    local: LocalSources, todoist: FakeTodoist
) -> None:
    groceries = todoist.project("Groceries", ["Milk"])
    _link(local, "shopping", "todoist", groceries)
    await tasks.sync(local, "shopping")

    await _todo(local, "add_item", item="Coffee")
    assert todoist.open(groceries) == ["Milk", "Coffee"]
    await _todo(local, "update_item", item="Coffee", rename="Decaf coffee")
    await _todo(local, "update_item", item="Milk", status="completed")
    assert todoist.open(groceries) == ["Decaf coffee"]
    await _todo(local, "update_item", item="Milk", status="needs_action")
    assert sorted(todoist.open(groceries)) == ["Decaf coffee", "Milk"]
    await _todo(local, "remove_item", item="Decaf coffee")
    assert todoist.open(groceries) == ["Milk"]
    assert await _items(local) == [("Milk", "needs_action")]


async def test_a_change_in_the_todoist_app_comes_to_the_screens(
    local: LocalSources, todoist: FakeTodoist
) -> None:
    groceries = todoist.project("Groceries", ["Milk", "Eggs"])
    _link(local, "shopping", "todoist", groceries)
    await tasks.sync(local, "shopping")
    milk = next(i for i, t in todoist.tasks.items() if t["content"] == "Milk")
    eggs = next(i for i, t in todoist.tasks.items() if t["content"] == "Eggs")

    todoist.tasks[milk]["checked"] = True          # ticked off on a phone
    todoist.tasks[eggs]["content"] = "Eggs (12)"   # renamed there
    todoist.task(groceries, "Butter")              # added there
    await tasks.sync(local, "shopping")
    assert sorted(await _items(local)) == [
        ("Butter", "needs_action"), ("Eggs (12)", "needs_action"), ("Milk", "completed")]
    todoist.tasks[milk]["checked"] = False         # and reopened
    await tasks.sync(local, "shopping")
    assert ("Milk", "needs_action") in await _items(local)
    # Clearing the ticked items here deletes nothing there.
    todoist.tasks[milk]["checked"] = True
    await tasks.sync(local, "shopping")
    await _todo(local, "remove_completed_items")
    assert milk in todoist.tasks and ("Milk", "completed") not in await _items(local)


async def test_a_refused_change_changes_nothing_and_the_list_says_so(
    local: LocalSources, todoist: FakeTodoist
) -> None:
    groceries = todoist.project("Groceries", ["Milk"])
    _link(local, "shopping", "todoist", groceries)
    await tasks.sync(local, "shopping")
    todoist.token = "revoked-in-todoist"  # noqa: S105 - made up
    with pytest.raises(HACommandError) as caught:
        await _todo(local, "add_item", item="Coffee")
    assert caught.value.code == "denied"
    assert await _items(local) == [("Milk", "needs_action")]   # still readable, unchanged
    assert not local.config().list_("shopping").queue          # a refusal does not wait
    assert local.list_status("shopping")["state"] == "stale"
    assert not tasks.due(local, local.config().list_("shopping"))  # not hammered
    assert "refused the sign-in" in local.service_errors["todoist"]
    assert TODOIST_TOKEN not in local.service_errors["todoist"]


async def test_lists_that_are_due_are_synced_by_the_loop(
    local: LocalSources, todoist: FakeTodoist
) -> None:
    groceries = todoist.project("Groceries", ["Milk"])
    _link(local, "shopping", "todoist", groceries)
    await local.tick()
    assert await _items(local) == [("Milk", "needs_action")]
    asked = len(todoist.seen)
    await local.tick()   # not due again for five minutes
    assert len(todoist.seen) == asked
    assert not tasks.due(local, local.config().list_("todo"))   # never linked


# --- Microsoft To Do, with the calendar sign-in ---------------------------------------------


async def test_microsoft_to_do_through_the_signed_in_account(tmp_path: Path) -> None:
    graph = FakeGraphToDo()
    family = graph.list_("Family", ["Call the plumber"])
    local = _sources(tmp_path, graph.transport)

    def setup(config: Any) -> None:
        config.accounts.append(CalendarAccount(
            id="microsoft_account", provider="microsoft", client_id="0000-client", tasks=True))
        config.accounts.append(CalendarAccount(
            id="old_account", provider="microsoft", client_id="0000-client"))
        config.lists.append(LocalList(
            id="family", name="Family", source="microsoft_todo",
            account="microsoft_account", remote_id=family))

    local.store.update(setup)
    local.tokens.put("microsoft_account", accounts.Tokens(GRAPH_TOKEN, 3600))
    local.rebuild_states()
    entity = "todo.homeframe_family"

    api = tasks.backend(local, "microsoft_todo", "microsoft_account")
    assert [(item.id, item.name) for item in await api.lists()] == [(family, "Family")]
    await tasks.sync(local, "family")
    await _todo(local, "add_item", entity, item="Book the dentist")
    await _todo(local, "update_item", entity, item="Call the plumber", status="completed")
    assert graph.open(family) == ["Book the dentist"]
    graph.task(family, "Renew passports")
    await tasks.sync(local, "family")
    assert sorted(await _items(local, entity)) == [
        ("Book the dentist", "needs_action"), ("Call the plumber", "completed"),
        ("Renew passports", "needs_action")]
    await _todo(local, "remove_item", entity, item="Book the dentist")
    assert graph.open(family) == ["Renew passports"]
    # An account signed in before To Do was asked for cannot read lists.
    with pytest.raises(tasks.TaskError) as caught:
        tasks.backend(local, "microsoft_todo", "old_account")
    assert caught.value.code == "denied"


async def test_the_tasks_permission_is_asked_for_only_when_wanted() -> None:
    assert "Tasks.ReadWrite" not in accounts.MICROSOFT_SCOPE
    assert "Tasks.ReadWrite" in accounts.MICROSOFT_TASKS_SCOPE
    assert accounts.MICROSOFT_SCOPE in accounts.MICROSOFT_TASKS_SCOPE


# --- a CalDAV task list (Nextcloud Tasks) -------------------------------------------------


async def test_a_nextcloud_task_list_both_ways(tmp_path: Path) -> None:
    server = FakeCalDAV(host="cloud.example.test")
    server.add_calendar("tasks", name="Household", components=("VTODO",))
    server.add_calendar("personal", name="Personal")
    local = _sources(tmp_path, server.transport)
    local.store.set_dav_password("nextcloud_dav", server.password)

    def setup(config: Any) -> None:
        config.dav_accounts.append(DavAccount(
            id="nextcloud_dav", provider="nextcloud", label=server.username,
            server=f"https://{server.host}/dav/", username=server.username))

    local.store.update(setup)

    api = tasks.backend(local, "caldav", "nextcloud_dav")
    assert [(item.name, item.id) for item in await api.lists()] == [
        ("Household", server.url("tasks"))]
    _link(local, "todo", "caldav", server.url("tasks"), account="nextcloud_dav")
    entity = "todo.homeframe_todo"
    await _todo(local, "add_item", entity, item="Take out the trash")
    await _todo(local, "add_item", entity, item="Water the plants")
    await _todo(local, "update_item", entity, item="Water the plants", status="completed")
    kept = "".join(server.texts("tasks"))
    assert "SUMMARY:Take out the trash" in kept and "STATUS:COMPLETED" in kept
    await tasks.sync(local, "todo")
    assert sorted(await _items(local, entity)) == [
        ("Take out the trash", "needs_action"), ("Water the plants", "completed")]
    # The app password reads the account's own task lists and nothing else.
    with pytest.raises(tasks.TaskError):
        await api.open_tasks(server.url("personal"))
    with pytest.raises(tasks.TaskError):
        await api.add("https://elsewhere.example.test/x/", "Nope")


# --- the same list in Home Assistant: no duplicates ---------------------------------------


def test_a_list_home_assistant_already_has_is_found() -> None:
    def entity(entity_id: str, name: str, platform: str) -> SimpleNamespace:
        return SimpleNamespace(entity_id=entity_id, name=name, platform=platform)

    entities = {
        e.entity_id: e for e in (
            entity("todo.groceries", "Groceries", "todoist"),
            entity("todo.homeframe_groceries", "Groceries", "homeframe"),
            entity("todo.shopping_list", "Groceries", "shopping_list"),
            entity("light.groceries", "Groceries", "todoist"),
        )
    }
    ctx = SimpleNamespace(registry=SimpleNamespace(
        snapshot=SimpleNamespace(entities=entities)))  # a property on the real one
    assert tasks.ha_twin(ctx, "todoist", " groceries ") == "todo.groceries"
    assert tasks.ha_twin(ctx, "todoist", "Work") == ""
    assert tasks.ha_twin(ctx, "microsoft_todo", "Groceries") == ""
    assert tasks.ha_twin(SimpleNamespace(), "todoist", "Groceries") == ""


async def test_one_transport_serves_every_service(tmp_path: Path) -> None:
    todoist, graph = FakeTodoist(), FakeGraphToDo()
    todoist.project("Groceries")
    transport = together(todoist, graph)
    assert [p.name for p in await tasks.Todoist(TODOIST_TOKEN, transport).lists()] == [
        "Groceries"]


# --- due dates, priorities and sub-tasks (#239) -------------------------------------------


async def _full(local: LocalSources, entity_id: str = SHOPPING) -> dict[str, dict[str, Any]]:
    answer = await _todo(local, "get_items", entity_id)
    return {i["summary"]: i for i in answer["response"][entity_id]["items"]}


async def test_todoist_due_dates_priorities_and_sub_tasks_reach_the_screens(
    local: LocalSources, todoist: FakeTodoist
) -> None:
    home = todoist.project("Home")
    trip = todoist.task(home, "Pack for the trip", priority=4,
                        due={"date": "2026-12-20", "datetime": None})
    todoist.task(home, "Socks", parent_id=trip, priority=1)
    todoist.task(home, "Call the bank", due={"date": "2026-12-14",
                                             "datetime": "2026-12-14T09:30:00Z"}, priority=2)
    _link(local, "shopping", "todoist", home)
    await tasks.sync(local, "shopping")
    items = await _full(local)
    pack, socks, bank = items["Pack for the trip"], items["Socks"], items["Call the bank"]
    assert (pack["due"], pack["priority"]) == ("2026-12-20", "high")
    assert "parent" not in pack
    # A sub-task names its parent by the parent's uid on the list, never Todoist's id.
    assert socks["parent"] == pack["uid"] and "due" not in socks and "priority" not in socks
    assert (bank["due"], bank["priority"]) == ("2026-12-14T09:30:00Z", "low")

    # Changed in Todoist: the next sync brings it.
    todoist.tasks[trip].update(priority=1, due=None)
    await tasks.sync(local, "shopping")
    pack = (await _full(local))["Pack for the trip"]
    assert "due" not in pack and "priority" not in pack


async def test_microsoft_to_do_due_dates_and_importance(tmp_path: Path) -> None:
    graph = FakeGraphToDo()
    family = graph.list_("Family")
    graph.task(family, "Renew passports", importance="high",
               dueDateTime={"dateTime": "2026-12-18T00:00:00.0000000", "timeZone": "UTC"})
    graph.task(family, "Water plants", importance="normal")
    local = _sources(tmp_path, graph.transport)

    def setup(config: Any) -> None:
        config.accounts.append(CalendarAccount(
            id="microsoft_account", provider="microsoft", client_id="0000-client", tasks=True))
        config.lists.append(LocalList(
            id="family", name="Family", source="microsoft_todo",
            account="microsoft_account", remote_id=family))

    local.store.update(setup)
    local.tokens.put("microsoft_account", accounts.Tokens(GRAPH_TOKEN, 3600))
    local.rebuild_states()
    await tasks.sync(local, "family")
    items = await _full(local, "todo.homeframe_family")
    assert (items["Renew passports"]["due"], items["Renew passports"]["priority"]) == (
        "2026-12-18", "high")
    # "normal" is no priority, and To Do has no sub-tasks to show.
    assert set(items["Water plants"]) == {"uid", "summary", "status"}


async def test_a_nextcloud_task_s_due_date_priority_and_parent(tmp_path: Path) -> None:
    server = FakeCalDAV(host="cloud.example.test")
    server.add_calendar("tasks", name="Household", components=("VTODO",))
    server.put("tasks", "parent.ics", "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//test//EN", "BEGIN:VTODO",
        "UID:garage-1", "SUMMARY:Clean the garage", "DUE;VALUE=DATE:20261219", "PRIORITY:1",
        "STATUS:NEEDS-ACTION", "END:VTODO", "END:VCALENDAR", ""]))
    server.put("tasks", "child.ics", "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//test//EN", "BEGIN:VTODO",
        "UID:garage-2", "SUMMARY:Sort the boxes", "PRIORITY:7", "RELATED-TO:garage-1",
        "STATUS:NEEDS-ACTION", "END:VTODO", "END:VCALENDAR", ""]))
    local = _sources(tmp_path, server.transport)
    local.store.set_dav_password("nextcloud_dav", server.password)

    def setup(config: Any) -> None:
        config.dav_accounts.append(DavAccount(
            id="nextcloud_dav", provider="nextcloud", label=server.username,
            server=f"https://{server.host}/dav/", username=server.username))

    local.store.update(setup)
    _link(local, "todo", "caldav", server.url("tasks"), account="nextcloud_dav")
    await tasks.sync(local, "todo")
    items = await _full(local, "todo.homeframe_todo")
    garage, boxes = items["Clean the garage"], items["Sort the boxes"]
    assert (garage["due"], garage["priority"]) == ("2026-12-19", "high")
    assert (boxes["priority"], boxes["parent"]) == ("low", garage["uid"])


def test_ical_priority_words() -> None:
    from homeframe.standalone.caldav import ical_priority

    assert [ical_priority(n) for n in (0, 1, 4, 5, 6, 9, 10, "x", None)] == [
        "", "high", "high", "medium", "low", "low", "", "", ""]


async def test_a_plain_list_says_nothing_more(tmp_path: Path) -> None:
    local = _sources(tmp_path, None)
    await _todo(local, "add_item", item="Milk")
    assert set((await _full(local))["Milk"]) == {"uid", "summary", "status"}


# --- writing a task's details in each service's own fields (#239) --------------------------


async def test_todoist_due_dates_priorities_and_sub_tasks_are_written_there(
    local: LocalSources, todoist: FakeTodoist
) -> None:
    home = todoist.project("Home")
    _link(local, "shopping", "todoist", home)
    await tasks.sync(local, "shopping")
    await _todo(local, "add_item", item="Pack for the trip", due_date="2026-12-20",
                priority="high")
    pack = (await _full(local))["Pack for the trip"]
    await _todo(local, "add_item", item="Socks", parent=pack["uid"], priority="medium",
                due_datetime="2026-12-19T09:30:00+00:00")
    by_name = {t["content"]: (i, t) for i, t in todoist.tasks.items()}
    pack_id, kept = by_name["Pack for the trip"]
    assert (kept["due"], kept["priority"]) == ({"date": "2026-12-20", "datetime": None}, 4)
    _, socks = by_name["Socks"]
    assert (socks["parent_id"], socks["priority"]) == (pack_id, 3)
    assert socks["due"]["datetime"] == "2026-12-19T09:30:00+00:00"
    await tasks.sync(local, "shopping")
    items = await _full(local)
    assert items["Socks"]["parent"] == items["Pack for the trip"]["uid"]

    # Cleared, lowered, and out from under its parent: Todoist's own ways.
    await _todo(local, "update_item", item="Socks", due_date=None, priority="low", parent="")
    _, socks = next((i, t) for i, t in todoist.tasks.items() if t["content"] == "Socks")
    assert (socks["due"], socks["priority"], socks["parent_id"]) == (None, 2, None)
    socks_now = (await _full(local))["Socks"]
    assert "due" not in socks_now and "parent" not in socks_now
    assert socks_now["priority"] == "low"
    assert any(r.url.path.endswith("/move") for r in todoist.seen)


async def test_microsoft_to_do_takes_a_due_day_and_importance_and_says_what_it_cannot(
    tmp_path: Path,
) -> None:
    graph = FakeGraphToDo()
    family = graph.list_("Family")
    local = _sources(tmp_path, graph.transport)

    def setup(config: Any) -> None:
        config.accounts.append(CalendarAccount(
            id="microsoft_account", provider="microsoft", client_id="0000-client", tasks=True))
        config.lists.append(LocalList(
            id="family", name="Family", source="microsoft_todo",
            account="microsoft_account", remote_id=family))

    local.store.update(setup)
    local.tokens.put("microsoft_account", accounts.Tokens(GRAPH_TOKEN, 3600))
    local.rebuild_states()
    entity = "todo.homeframe_family"
    await _todo(local, "add_item", entity, item="Renew passports", due_date="2026-12-18",
                priority="high")
    kept = next(iter(graph.tasks.values()))
    assert kept["importance"] == "high"
    assert kept["dueDateTime"] == {"dateTime": "2026-12-18T00:00:00", "timeZone": "UTC"}
    # What To Do cannot keep is refused in words; nothing is added or changed.
    for asked in ({"priority": "medium"}, {"due_datetime": "2026-12-18T09:00:00Z"},
                  {"parent": "Renew passports"}):
        with pytest.raises(HACommandError) as caught:
            await _todo(local, "add_item", entity, item="Water plants", **asked)
        assert caught.value.code == "not_supported"
    assert len(graph.tasks) == 1 and len(await _items(local, entity)) == 1
    attributes = local.get(entity)["attributes"]
    assert attributes["task_fields"] == ["due", "priority"]
    assert attributes["priorities"] == ["high", "low"]
    assert not attributes["supported_features"] & 32   # no due time
    await _todo(local, "update_item", entity, item="Renew passports", priority="",
                due_date=None)
    assert (kept["importance"], kept["dueDateTime"]) == ("normal", None)


async def test_a_nextcloud_task_gets_due_priority_and_parent_in_ical(tmp_path: Path) -> None:
    server = FakeCalDAV(host="cloud.example.test")
    server.add_calendar("tasks", name="Household", components=("VTODO",))
    local = _sources(tmp_path, server.transport)
    local.store.set_dav_password("nextcloud_dav", server.password)

    def setup(config: Any) -> None:
        config.dav_accounts.append(DavAccount(
            id="nextcloud_dav", provider="nextcloud", label=server.username,
            server=f"https://{server.host}/dav/", username=server.username))

    local.store.update(setup)
    _link(local, "todo", "caldav", server.url("tasks"), account="nextcloud_dav")
    entity = "todo.homeframe_todo"
    await _todo(local, "add_item", entity, item="Clean the garage", due_date="2026-12-19",
                priority="high")
    garage = (await _full(local, entity))["Clean the garage"]
    await _todo(local, "add_item", entity, item="Sort the boxes", parent=garage["uid"],
                priority="low")
    kept = "".join(server.texts("tasks"))
    assert "DUE;VALUE=DATE:20261219" in kept and "PRIORITY:1" in kept and "PRIORITY:9" in kept
    # Stored under Homeframe's own uid, so the parent is named by it.
    assert f"RELATED-TO;RELTYPE=PARENT:{garage['uid']}" in kept
    await tasks.sync(local, entity.removeprefix("todo.homeframe_"))
    items = await _full(local, entity)
    assert (items["Clean the garage"]["due"], items["Clean the garage"]["priority"]) == (
        "2026-12-19", "high")
    assert items["Sort the boxes"]["parent"] == items["Clean the garage"]["uid"]
    await _todo(local, "update_item", entity, item="Clean the garage", due_date="",
                priority="medium")
    from homeframe.standalone.caldav import parse_todos

    kept_now = {t.summary: t for text in server.texts("tasks") for t in parse_todos(text.encode())}
    assert (kept_now["Clean the garage"].due, kept_now["Clean the garage"].priority) == (
        "", "medium")


async def test_a_list_of_homeframe_s_own_keeps_details_too(tmp_path: Path) -> None:
    local = _sources(tmp_path, None)
    await _todo(local, "add_item", item="Party", due_date="2026-12-31", priority="high")
    party = (await _full(local))["Party"]
    await _todo(local, "add_item", item="Balloons", parent="Party")
    items = await _full(local)
    assert (items["Party"]["due"], items["Party"]["priority"]) == ("2026-12-31", "high")
    assert items["Balloons"]["parent"] == party["uid"]
    for bad in ({"priority": "urgent"}, {"due_date": "next week"},
                {"due_date": "2026-12-31", "due_datetime": "2026-12-31T10:00:00"}):
        with pytest.raises(HACommandError) as caught:
            await _todo(local, "add_item", item="Cake", **bad)
        assert caught.value.code == "invalid_request"
    with pytest.raises(HACommandError):
        await _todo(local, "update_item", item="Party", parent="Party")
    # A due time with no offset is the house's own time.
    await _todo(local, "update_item", item="Party", due_datetime="2026-12-31T20:00:00")
    assert (await _full(local))["Party"]["due"].startswith("2026-12-31T20:00:00")
    assert "waiting" not in (await _full(local))["Party"]


# --- a write the service cannot take now waits for it (#239) --------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


def _timed(local: LocalSources) -> Clock:
    clock = Clock()
    local._now = clock
    return clock


def _contents(todoist: FakeTodoist) -> list[str]:
    return sorted(t["content"] for t in todoist.tasks.values())


async def test_an_outage_queues_changes_and_recovery_sends_each_once(
    local: LocalSources, todoist: FakeTodoist
) -> None:
    clock = _timed(local)
    groceries = todoist.project("Groceries", ["Milk", "Eggs"])
    _link(local, "shopping", "todoist", groceries)
    await tasks.sync(local, "shopping")
    todoist.down = True

    # Each change is made here at once, marked as waiting, and not lost.
    await _todo(local, "add_item", item="Coffee", priority="high")
    await _todo(local, "update_item", item="Milk", rename="Oat milk")
    await _todo(local, "update_item", item="Coffee", status="completed")
    await _todo(local, "remove_item", item="Eggs")
    items = await _full(local)
    assert sorted(items) == ["Coffee", "Oat milk"]
    assert items["Coffee"]["waiting"] and items["Oat milk"]["waiting"]
    assert items["Coffee"]["status"] == "completed"
    status = local.list_status("shopping")
    assert status["waiting"] == 4 and status["state"] == "stale"
    assert "Todoist" in status["error"]
    assert local.get(SHOPPING)["attributes"]["waiting"] == 4
    assert _contents(todoist) == ["Eggs", "Milk"]    # nothing reached Todoist

    # Not tried again before the back-off; then tried, and it backs off further.
    asked = len(todoist.seen)
    await local.tick()
    assert len(todoist.seen) == asked
    clock.now += tasks.BACKOFF_FIRST
    await local.tick()
    assert len(todoist.seen) == asked + 1
    head = local.config().list_("shopping").queue[0]
    assert head.attempts == 2 and head.next_at == clock.now + tasks.backoff(2)

    # Back: everything goes, in order, once; the read after it changes nothing back.
    todoist.down = False
    clock.now = head.next_at
    await local.tick()
    assert not local.config().list_("shopping").queue
    assert _contents(todoist) == ["Coffee", "Oat milk"]
    coffee = next(t for t in todoist.tasks.values() if t["content"] == "Coffee")
    assert coffee["checked"] and coffee["priority"] == 4
    assert sorted(await _items(local)) == [("Coffee", "completed"), ("Oat milk", "needs_action")]
    assert not any("waiting" in i for i in (await _full(local)).values())
    assert local.list_status("shopping")["state"] == "ok"
    await tasks.sync(local, "shopping")
    assert len(todoist.tasks) == 2


async def test_a_lost_answer_is_not_sent_twice(local: LocalSources, todoist: FakeTodoist) -> None:
    clock = _timed(local)
    groceries = todoist.project("Groceries")
    _link(local, "shopping", "todoist", groceries)
    await tasks.sync(local, "shopping")
    todoist.lose_answers = True    # Todoist makes it, the answer never arrives
    await _todo(local, "add_item", item="Coffee")
    assert _contents(todoist) == ["Coffee"]
    assert (await _full(local))["Coffee"]["waiting"]
    todoist.lose_answers = False
    clock.now += tasks.BACKOFF_FIRST
    await local.tick()
    assert _contents(todoist) == ["Coffee"]    # found, not added again
    coffee = next(iter(todoist.tasks))
    assert local.config().list_("shopping").items[0].remote_id == coffee


async def test_a_nextcloud_add_tried_again_lands_on_the_same_task(tmp_path: Path) -> None:
    server = FakeCalDAV(host="cloud.example.test")
    server.add_calendar("tasks", name="Household", components=("VTODO",))
    api = tasks.DavTasks(server.username, server.password, None, server.transport)

    async def collections() -> list[Any]:
        from homeframe.standalone.caldav import Collection
        return [Collection(url=server.url("tasks"), name="Household", tasks=True)]

    api._collections = collections
    uid = "a1b2c3d4e5f6"
    first = await api.add(server.url("tasks"), "Water the plants", key=uid)
    again = await api.add(server.url("tasks"), "Water the plants", key=uid)
    assert first == again == uid
    assert "".join(server.texts("tasks")).count("BEGIN:VTODO") == 1


async def test_changes_wait_through_a_restart(tmp_path: Path, todoist: FakeTodoist) -> None:
    groceries = todoist.project("Groceries", ["Milk"])
    local = _sources(tmp_path, todoist.transport)
    local.store.set_service_token("todoist", TODOIST_TOKEN)
    _link(local, "shopping", "todoist", groceries)
    await tasks.sync(local, "shopping")
    todoist.down = True
    await _todo(local, "add_item", item="Coffee")
    await _todo(local, "update_item", item="Milk", status="completed")
    assert len(local.config().list_("shopping").queue) == 2

    # Homeframe restarts while they wait: the new one has them, and sends them.
    again = LocalSources(local.store, transport=todoist.transport)
    again.rebuild_states()
    assert again.get(SHOPPING)["attributes"]["waiting"] == 2
    assert (await _full(again))["Coffee"]["waiting"]
    todoist.down = False
    clock = _timed(again)
    clock.now = again.config().list_("shopping").queue[0].next_at
    await again.tick()
    assert not again.config().list_("shopping").queue
    assert todoist.open(groceries) == ["Coffee"]
    assert [t["checked"] for t in todoist.tasks.values() if t["content"] == "Milk"] == [True]


async def test_what_waits_is_tidied_before_it_is_sent(
    local: LocalSources, todoist: FakeTodoist
) -> None:
    clock = _timed(local)
    groceries = todoist.project("Groceries", ["Milk"])
    _link(local, "shopping", "todoist", groceries)
    await tasks.sync(local, "shopping")
    todoist.down = True
    await _todo(local, "add_item", item="Coffe")
    await _todo(local, "update_item", item="Coffe", rename="Coffee")   # joins the add
    await _todo(local, "add_item", item="Stamps")
    await _todo(local, "remove_item", item="Stamps")                    # never sent at all
    await _todo(local, "update_item", item="Milk", rename="Oat milk")
    await _todo(local, "update_item", item="Oat milk", status="completed")  # one change
    queue = local.config().list_("shopping").queue
    assert [q.op for q in queue] == ["add", "update"]
    assert (queue[1].summary, queue[1].done) == ("Oat milk", True)

    # The service answers again, but changes made meanwhile wait their turn.
    tried = len(todoist.seen)
    todoist.down = False
    await _todo(local, "add_item", item="Tea")
    assert len(local.config().list_("shopping").queue) == 3
    assert todoist.open(groceries) == ["Milk"]
    clock.now += tasks.BACKOFF_FIRST
    await local.tick()
    assert sorted(todoist.open(groceries)) == ["Coffee", "Tea"]
    posts = [r for r in todoist.seen[tried:]
             if r.method == "POST" and r.url.path.endswith("/tasks")]
    assert len(posts) == 2    # Coffee and Tea; Stamps never went


# --- on the Integrations page ----------------------------------------------------------------


async def test_a_task_manager_is_on_the_integrations_page(
    local: LocalSources, todoist: FakeTodoist
) -> None:
    from homeframe.integrations import BY_ID
    from homeframe.integrations.model import Memory
    from homeframe.integrations.powers import Facts, powers
    from homeframe.standalone.model import TodoistLink

    ctx = SimpleNamespace(local=local)
    row, memory = BY_ID["todoist"], Memory()
    assert row.integration_status(ctx, memory).state == "off"
    local.store.update(lambda config: setattr(config, "todoist", TodoistLink(connected_at=1.0)))
    assert row.integration_status(ctx, memory).state == "ok"   # connected, nothing linked yet
    assert (await row.check(ctx, memory)).state == "ok"        # Test: the token reads projects

    groceries = todoist.project("Groceries", ["Milk"])
    _link(local, "shopping", "todoist", groceries)
    assert (await row.check(ctx, memory)).state == "ok"        # Test: the list read now
    assert await _items(local) == [("Milk", "needs_action")]
    assert powers("todoist", Facts(ctx, []))[0] == [{"what": "lists", "count": 1}]

    todoist.down = True
    status = await row.check(ctx, memory)
    assert (status.state, status.problem.code) == ("problem", "error")
    assert BY_ID["microsoft_todo"].integration_status(ctx, memory).state == "off"
    assert BY_ID["paperless"].integration_status(ctx, memory).state == "off"
