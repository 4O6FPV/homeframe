"""A TV's lists page (#241, tv/ha_proxy.py `tv_lists`, `tv_list_check`): the
house's lists with their items, through the server in either mode, and an
item ticked off only where the TV's profile may change the list."""

from __future__ import annotations

import asyncio

import pytest

from homeframe.automation.lists import list_items, lists_of
from homeframe.tv import ha_proxy
from tests.conftest import AdminClient


def _session(app, tv_id: str = "den") -> tuple[ha_proxy.TvHaSession, list[dict]]:
    ha_proxy.bind(app.state.ctx)
    sent: list[dict] = []

    async def send(message: dict) -> None:
        sent.append(message)

    return ha_proxy.TvHaSession(tv_id, send), sent


def _shopping(app) -> str:
    [found] = [c["id"] for c in lists_of(app.state.ctx) if "shopping" in str(c["id"])]
    return found


def _add(app, item: str) -> None:
    asyncio.run(app.state.ctx.services.call(
        "todo", "add_item", service_data={"item": item},
        target={"entity_id": _shopping(app)}, caller="test"))


def _ask(session: ha_proxy.TvHaSession, sent: list[dict], **msg) -> dict:
    asyncio.run(session.handle_tv({"id": 7, **msg}))
    answer = sent.pop()
    assert answer["type"] == "tv_answer" and answer["id"] == 7
    return answer


def _assign(admin: AdminClient, profile: str | None, **extra) -> None:
    current = admin.get("/api/permissions").json()["config"]
    screens = {"tv:den": {"profile": profile}} if profile else {}
    response = admin.put("/api/permissions", json={**current, **extra, "screens": screens})
    assert response.status_code == 200, response.text


def test_the_lists_page_reads_every_list_and_ticks_an_item_off(app, admin_client) -> None:
    _add(app, "milk")
    _add(app, "eggs")
    session, sent = _session(app)
    answer = _ask(session, sent, type="tv_lists")
    assert answer["ok"] is True
    [shopping] = [entry for entry in answer["lists"] if entry["id"] == _shopping(app)]
    assert shopping["read"] is True and shopping["may_check"] is True
    assert [i["summary"] for i in shopping["items"]] == ["milk", "eggs"]
    assert not any(i["done"] for i in shopping["items"])
    milk = shopping["items"][0]["uid"]

    answer = _ask(session, sent, type="tv_list_check", list=_shopping(app), uid=milk, done=True)
    assert answer["ok"] is True, answer
    items = asyncio.run(list_items(app.state.ctx, _shopping(app)))
    assert {i["summary"]: i["status"] for i in items} == {
        "milk": "completed", "eggs": "needs_action"}
    # And back on.
    assert _ask(session, sent, type="tv_list_check", list=_shopping(app), uid=milk,
                done=False)["ok"] is True
    items = asyncio.run(list_items(app.state.ctx, _shopping(app)))
    assert all(i["status"] == "needs_action" for i in items)


def test_what_is_not_a_list_is_refused(app) -> None:
    session, sent = _session(app)
    for msg in ({"list": "light.kitchen", "uid": "x"}, {"list": "todo.nope", "uid": "x"},
                {"list": "todo.shopping"}):
        answer = _ask(session, sent, type="tv_list_check", **msg)
        assert answer["ok"] is False, msg


@pytest.mark.adversarial
def test_a_guest_tv_sees_no_lists_and_ticks_nothing(app, admin_client) -> None:
    _add(app, "milk")
    _assign(admin_client, "guest")
    session, sent = _session(app)
    answer = _ask(session, sent, type="tv_lists")
    assert answer == {"type": "tv_answer", "id": 7, "ok": True, "lists": []}
    uid = asyncio.run(list_items(app.state.ctx, _shopping(app)))[0]["uid"]
    answer = _ask(session, sent, type="tv_list_check", list=_shopping(app), uid=uid)
    assert answer["ok"] is False
    items = asyncio.run(list_items(app.state.ctx, _shopping(app)))
    assert items[0]["status"] == "needs_action"


def test_a_kid_tv_reads_and_ticks_the_lists_its_profile_has(app, admin_client) -> None:
    _add(app, "apples")
    _assign(admin_client, "kid")
    session, sent = _session(app)
    [shopping] = [e for e in _ask(session, sent, type="tv_lists")["lists"]
                  if e["id"] == _shopping(app)]
    assert shopping["may_check"] is True
    # Lists taken off the Kid profile: none to read.
    current = admin_client.get("/api/permissions").json()["config"]
    _assign(admin_client, "kid", options={**current["options"], "kid": {"kinds": ["lights"]}})
    assert _ask(session, sent, type="tv_lists")["lists"] == []
