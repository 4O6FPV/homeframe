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


async def test_when_todoist_is_down_nothing_changes_and_the_list_says_so(
    local: LocalSources, todoist: FakeTodoist
) -> None:
    groceries = todoist.project("Groceries", ["Milk"])
    _link(local, "shopping", "todoist", groceries)
    await tasks.sync(local, "shopping")
    todoist.down = True
    with pytest.raises(HACommandError) as caught:
        await _todo(local, "add_item", item="Coffee")
    assert caught.value.code == "unreachable" and "Todoist" in caught.value.message
    assert await _items(local) == [("Milk", "needs_action")]   # still readable, unchanged
    assert local.list_status("shopping")["state"] == "stale"
    assert not tasks.due(local, local.config().list_("shopping"))  # not hammered

    todoist.down = False
    todoist.token = "revoked-in-todoist"  # noqa: S105 - made up
    local._list_sync.clear()
    await tasks.sync(local, "shopping")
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
        snapshot=lambda: SimpleNamespace(entities=entities)))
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
