"""Rooms per person, temporary grants and who-can-do-what, on every road (#126).

The point is security: a grant only ever adds what it names, to whom it is
given, until its time; a person's own rooms only add rooms; and nothing here
loosens a restricted screen for somebody standing at it. So each rule is
asked on the roads a call can take (a wall's socket, a phone's socket, the
service funnel every other route uses, a TV's proxy, the admin API), and
again after the grant runs out and after it is revoked.

No real lock, garage or alarm is touched: the house is the mock Home
Assistant (tests/doubles/mock_ha.py).
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta
from functools import partial

import pytest

from homeframe.ha.service import NotPermitted
from homeframe.permissions.grants import Grant, GrantRefused
from tests.conftest import AdminClient, without_session
from tests.integration import test_permissions_enforcement as enforcement
from tests.integration.test_permissions_enforcement import (
    _panel_headers,
    assign,
    call,
    ctx_of,
    hello_of,
)

# The enforcement tests' house: the kitchen board and wall, and Sam's account.
ha = enforcement.ha
house = enforcement.house


def _now() -> datetime:
    return datetime.now().astimezone()


def give(admin: AdminClient, **body):
    body.setdefault("until", (_now() + timedelta(hours=2)).isoformat())
    return admin.post("/api/permissions/grants", json=body)


def give_confirmed(admin: AdminClient, **body) -> dict:
    # One time for both requests: the token confirms exactly this grant.
    body.setdefault("until", (_now() + timedelta(hours=2)).isoformat())
    first = give(admin, **body)
    assert first.status_code == 428, first.text
    detail = first.json()["detail"]
    assert detail["code"] == "confirm" and detail["confirm"]
    second = give(admin, **body, confirm=detail["confirm"])
    assert second.status_code == 201, second.text
    return second.json()["grant"]


def phone_calls(admin: AdminClient, calls: list[tuple]) -> list[dict]:
    with without_session(admin) as phone:
        assert phone.post("/api/auth/login", json={
            "username": "sam", "password": "a-long-enough-password"}).status_code == 200
        with phone.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
            hello_of(ws)
            return [call(ws, d, s, t, x, i) for i, (d, s, t, x) in enumerate(calls, 1)]


def funnel(admin: AdminClient, caller: str, domain: str, service: str, entity: str) -> str:
    """'ok', or the refusal's reason, through the service funnel."""
    services = ctx_of(admin).services
    # On the app's own loop, where its Home Assistant connection lives. From a
    # loop of its own (asyncio.run) an allowed call sat out the whole 10 s
    # request timeout: the answer arrived on the app's loop, which cannot wake
    # another one, and that was 90 s of this file.
    try:
        admin.raw.portal.call(partial(services.call, domain, service,
                                      target={"entity_id": entity}, caller=caller))
    except NotPermitted as refused:
        return refused.reason
    return "ok"


UNLOCK = ("lock", "unlock", {"entity_id": "lock.front_door"}, {})
GARAGE = ("cover", "open_cover", {"entity_id": "cover.garage_door"}, {})


# --- temporary grants ---------------------------------------------------------


@pytest.mark.adversarial
def test_the_sitter_gets_the_front_door_only_after_confirming(house, ha) -> None:
    admin, token = house
    assign(admin, people={"person_sam": {"profile": "guest"}},
           screens={"panel:kitchen": {"profile": "guest"}})
    body = {"to": "person:person_sam", "capability": "things",
            "entities": ["lock.front_door"], "note": "Sitter",
            "until": (_now() + timedelta(hours=2)).isoformat()}
    unconfirmed = give(admin, **body)
    assert unconfirmed.status_code == 428
    assert unconfirmed.json()["detail"]["things"] == [
        {"id": "lock.front_door", "name": "Front Door Lock"}]
    # A wrong token, or one for another grant, confirms nothing.
    assert give(admin, **body, confirm="0" * 32).status_code == 428
    other = give(admin, **{**body, "until": (_now() + timedelta(hours=5)).isoformat()})
    assert other.status_code == 428
    stale = give(admin, **body, confirm=other.json()["detail"]["confirm"])
    assert stale.status_code == 428
    assert admin.get("/api/permissions").json()["grants"] == []
    assert phone_calls(admin, [UNLOCK])[0]["code"] == "not_permitted"

    grant = give_confirmed(admin, **body)
    assert grant["sensitive"] is True and grant["created_by"]
    unlock, garage = phone_calls(admin, [UNLOCK, GARAGE])
    assert unlock["success"] is True, unlock
    assert garage["code"] == "not_permitted"
    assert [(c.domain, c.service) for c in ha.service_calls] == [("lock", "unlock")]
    # The person's grant is the person's: the kitchen wall is not given it.
    assert funnel(admin, "panel:kitchen", "lock", "unlock", "lock.front_door") == "not_here"
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello_of(ws)
        assert call(ws, *UNLOCK)["code"] == "not_permitted"
    trail = [e for e in ctx_of(admin).audit.tail(200) if e["action"] == "permissions.grant"]
    assert len(trail) == 1 and trail[0]["detail"]["sensitive"] is True
    sentences = [i["sentence"] for i in admin.get("/api/activity").json()["items"]]
    assert any("Sam use Front Door Lock until" in s for s in sentences), sentences


@pytest.mark.adversarial
def test_a_grant_runs_out_on_every_road(house, ha, monkeypatch) -> None:
    from homeframe.permissions import service as permissions_service
    from homeframe.tv import ha_proxy

    admin, _ = house
    assign(admin, people={"person_sam": {"profile": "guest"}},
           screens={"panel:kitchen": {"profile": "guest"}, "tv:den": {"profile": "guest"}})
    give_confirmed(admin, to="person:person_sam", capability="things",
                   entities=["lock.front_door"])
    # No TV is set up in this house, so the den's grant is kept directly.
    ctx_of(admin).permissions.grant(Grant(
        to="tv:den", capability="lights", rooms=["kitchen"],
        until=_now() + timedelta(hours=2)), actor="test")
    give_confirmed(admin, to="panel:kitchen", capability="things",
                   entities=["lock.front_door"])
    assert funnel(admin, "user:sam", "lock", "unlock", "lock.front_door") == "ok"
    assert funnel(admin, "panel:kitchen", "lock", "unlock", "lock.front_door") == "ok"
    assert funnel(admin, "tv:den", "light", "turn_on", "light.kitchen_main") == "ok"

    later = _now() + timedelta(hours=3)
    monkeypatch.setattr(permissions_service, "_now", lambda: later)
    assert phone_calls(admin, [UNLOCK])[0]["code"] == "not_permitted"
    assert funnel(admin, "user:sam", "lock", "unlock", "lock.front_door") == "not_here"
    assert funnel(admin, "panel:kitchen", "lock", "unlock", "lock.front_door") == "not_here"
    assert funnel(admin, "tv:den", "light", "turn_on", "light.kitchen_main") == "not_here"
    ha_proxy.bind(ctx_of(admin))
    session = ha_proxy.TvHaSession("den", lambda _m: asyncio.sleep(0))
    session._ids = {"light.kitchen_main"}
    answer = asyncio.run(session.call({
        "domain": "light", "service": "turn_on", "target": {"entity_id": "light.kitchen_main"},
        "service_data": {}, "return_response": True}))
    assert answer["ok"] is False
    unlocks = [c for c in ha.service_calls if c.domain == "lock"]
    assert len(unlocks) == 2  # the two before it ran out
    # The admin sees them ended; each expiry is written down once.
    page = admin.get("/api/permissions").json()
    assert page["grants"] and all(not g.get("revoked_at") for g in page["grants"])
    admin.get("/api/permissions")
    expired = [e for e in ctx_of(admin).audit.tail(400)
               if e["action"] == "permissions.grant_expired"]
    assert len(expired) == 3


@pytest.mark.adversarial
def test_a_revoked_grant_allows_nothing_from_that_moment(house, ha) -> None:
    admin, _ = house
    assign(admin, people={"person_sam": {"profile": "guest"}})
    grant = give_confirmed(admin, to="person:person_sam", capability="things",
                           entities=["lock.front_door"])
    assert funnel(admin, "user:sam", "lock", "unlock", "lock.front_door") == "ok"
    revoked = admin.delete(f"/api/permissions/grants/{grant['id']}")
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["grant"]["revoked_at"]
    assert funnel(admin, "user:sam", "lock", "unlock", "lock.front_door") == "not_here"
    assert phone_calls(admin, [UNLOCK])[0]["code"] == "not_permitted"
    assert admin.delete(f"/api/permissions/grants/{grant['id']}").status_code == 404
    actions = [e["action"] for e in ctx_of(admin).audit.tail(200)]
    assert "permissions.grant_revoke" in actions


@pytest.mark.adversarial
@pytest.mark.parametrize("to", ["person:person_sam", "panel:kitchen"])
def test_a_kid_never_gets_a_lock_not_even_for_a_while(house, ha, to) -> None:
    admin, _ = house
    assign(admin, people={"person_sam": {"profile": "kid"}},
           screens={"panel:kitchen": {"profile": "kid"}})
    for entity in ("lock.front_door", "cover.garage_door"):
        body = {"to": to, "capability": "things", "entities": [entity]}
        refused = give(admin, **body)
        assert refused.status_code == 422, refused.text
        assert refused.json()["detail"]["code"] == "hard_rule"
    assert admin.get("/api/permissions").json()["grants"] == []


@pytest.mark.adversarial
def test_a_grant_stored_for_a_guest_who_became_a_kid_opens_nothing(house, ha) -> None:
    admin, _ = house
    assign(admin, people={"person_sam": {"profile": "guest"}})
    give_confirmed(admin, to="person:person_sam", capability="things",
                   entities=["lock.front_door"])
    assign(admin, people={"person_sam": {"profile": "kid"}})
    assert funnel(admin, "user:sam", "lock", "unlock", "lock.front_door") == "ask_adult"
    assert phone_calls(admin, [UNLOCK])[0]["code"] == "not_permitted"
    assert ha.service_calls == []


@pytest.mark.adversarial
def test_no_tv_and_no_visitor_ever_gets_a_lock(house, ha) -> None:
    admin, _ = house
    assign(admin, screens={"tv:den": {"profile": "guest"}, "visitors": {"profile": "guest"}})
    refused = give(admin, to="visitors", capability="things", entities=["lock.front_door"])
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "hard_rule"
    permissions = ctx_of(admin).permissions
    with pytest.raises(GrantRefused) as caught:
        permissions.grant(Grant(to="tv:den", capability="things", entities=["lock.front_door"],
                                until=_now() + timedelta(hours=1)),
                          actor="test", confirm="anything")
    assert caught.value.code == "hard_rule"
    assert permissions.live_grants("tv:den") == []


@pytest.mark.adversarial
def test_grants_are_bounded_and_named(house) -> None:
    admin, _ = house
    assign(admin, people={"person_sam": {"profile": "guest"}})
    past = give(admin, to="person:person_sam", capability="lights",
                until=(_now() - timedelta(minutes=1)).isoformat())
    assert past.status_code == 422
    long_lock = give(admin, to="person:person_sam", capability="things",
                     entities=["lock.front_door"],
                     until=(_now() + timedelta(days=8)).isoformat())
    assert long_lock.status_code == 422
    assert give(admin, to="person:person_sam", capability="things",
                entities=["script.goodnight"]).status_code == 422
    assert give(admin, to="person:nobody", capability="lights").status_code == 422
    assert give(admin, to="panel:nowhere", capability="lights").status_code == 422
    naive = give(admin, to="person:person_sam", capability="lights",
                 until=(datetime.now() + timedelta(hours=1)).replace(tzinfo=None).isoformat())
    assert naive.status_code == 422


@pytest.mark.adversarial
def test_only_an_admin_gives_or_revokes(house) -> None:
    admin, token = house
    with without_session(admin) as anon:
        assert anon.post("/api/permissions/grants", headers=_panel_headers(token), json={
            "to": "panel:kitchen", "capability": "cameras",
            "until": (_now() + timedelta(hours=1)).isoformat()}).status_code in (401, 403)
        assert anon.delete("/api/permissions/grants/abc",
                           headers=_panel_headers(token)).status_code in (401, 403)
        assert anon.post("/api/permissions/matrix", headers=_panel_headers(token),
                         json={}).status_code in (401, 403)


def test_a_kind_grant_adds_only_its_rooms(house, ha) -> None:
    """The guest wall in the kitchen, given the heating in the hallway for the
    evening: the hallway's thermostat, and nothing else of the hallway's."""
    admin, _ = house
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}},
           options={"guest": {"kinds": ["lights"]}})
    assert funnel(admin, "panel:kitchen", "climate", "set_temperature",
                  "climate.hallway") == "not_here"
    ctx = ctx_of(admin)
    _place(admin, "climate.hallway", "hallway")
    assert give(admin, to="panel:kitchen", capability="climate",
                rooms=["hallway"]).status_code == 201
    assert funnel(admin, "panel:kitchen", "climate", "set_temperature",
                  "climate.hallway") == "ok"
    # A delete is never a grant's, nor a target Homeframe can't see.
    services = ctx.services
    with pytest.raises(NotPermitted):
        asyncio.run(services.call("climate", "set_temperature",
                                  target={"area_id": "hallway"}, caller="panel:kitchen"))
    assert funnel(admin, "panel:kitchen", "fan", "turn_on", "fan.bedroom") == "not_here"


def test_cameras_and_music_grants_reach_the_routes(house) -> None:
    admin, token = house
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}})
    with without_session(admin) as anon:
        assert anon.get("/api/frigate/cameras",
                        headers=_panel_headers(token)).status_code == 403
    assert give(admin, to="panel:kitchen", capability="cameras").status_code == 201
    with without_session(admin) as anon:
        assert anon.get("/api/frigate/cameras",
                        headers=_panel_headers(token)).status_code == 200


# --- rooms per person -----------------------------------------------------------


def _place(admin: AdminClient, entity_id: str, area: str) -> None:
    ctx = ctx_of(admin)
    info = ctx.registry.snapshot.entities[entity_id]
    ctx.registry.snapshot.entities[entity_id] = replace(info, area_id=area)


@pytest.mark.adversarial
def test_a_persons_rooms_go_with_them_not_the_screen(house, ha) -> None:
    admin, _ = house
    _place(admin, "fan.bedroom", "bedroom")
    assign(admin, people={"person_sam": {"profile": "guest", "rooms": ["bedroom"]}},
           screens={"panel:kitchen": {"profile": "guest"}},
           options={"guest": {"kinds": ["lights", "fans"]}})
    # Sam's phone: Sam's bedroom; not the kitchen (a phone is in no room).
    assert funnel(admin, "user:sam", "fan", "turn_on", "fan.bedroom") == "ok"
    assert funnel(admin, "user:sam", "light", "turn_on", "light.kitchen_main") == "not_here"
    # Rooms add rooms, never kinds: a thermostat in the bedroom is still not Sam's.
    _place(admin, "climate.hallway", "bedroom")
    assert funnel(admin, "user:sam", "climate", "set_temperature", "climate.hallway") \
        == "not_here"
    # The kitchen's guest wall does not get Sam's bedroom: the stricter rule wins.
    assert funnel(admin, "panel:kitchen", "fan", "turn_on", "fan.bedroom") == "not_here"
    assert funnel(admin, "panel:kitchen", "light", "turn_on", "light.kitchen_main") == "ok"
    # And the locks are as ever.
    assert funnel(admin, "user:sam", "lock", "unlock", "lock.front_door") == "not_here"


@pytest.mark.adversarial
def test_only_people_have_rooms_of_their_own(house) -> None:
    admin, _ = house
    current = admin.get("/api/permissions").json()["config"]
    response = admin.put("/api/permissions", json={
        **current, "screens": {"panel:kitchen": {"profile": "guest", "rooms": ["bedroom"]}}})
    assert response.status_code == 422
    response = admin.put("/api/permissions", json={
        **current, "people": {"person_sam": {"profile": "kid", "unknown_voice": "kid"}}})
    assert response.status_code == 422


# --- who can do what -------------------------------------------------------------


def test_the_matrix_says_what_the_check_does(house, ha) -> None:
    admin, _ = house
    _place(admin, "fan.bedroom", "bedroom")
    assign(admin, people={"person_sam": {"profile": "kid", "rooms": ["bedroom"]}},
           options={"kid": {"rooms": []}},
           screens={"panel:kitchen": {"profile": "guest"}})
    give_confirmed(admin, to="panel:kitchen", capability="things",
                   entities=["lock.front_door"])
    page = admin.get("/api/permissions").json()
    rows = {row["key"]: row for row in page["matrix"]["rows"]}
    assert page["matrix"]["capabilities"] == [
        "lights", "climate", "cameras", "locks", "alarm", "music", "calendar", "admin"]
    sam = rows["person:person_sam"]
    assert sam["cells"]["lights"] == {"level": "some", "rooms": ["bedroom"], "things": [],
                                      "grants": []}
    assert sam["cells"]["locks"]["level"] == "none"
    assert sam["cells"]["admin"]["level"] == "none"
    kitchen = rows["panel:kitchen"]
    assert kitchen["cells"]["lights"]["rooms"] == ["kitchen"]
    assert kitchen["cells"]["cameras"]["level"] == "none"
    assert kitchen["cells"]["locks"]["level"] == "some"
    assert kitchen["cells"]["locks"]["things"] == ["lock.front_door"]
    assert len(kitchen["cells"]["locks"]["grants"]) == 1
    assert kitchen["cells"]["alarm"]["level"] == "none"
    assert rows["visitors"]["cells"]["locks"]["level"] == "all"
    # The check agrees with the cells.
    assert funnel(admin, "user:sam", "fan", "turn_on", "fan.bedroom") == "ok"
    assert funnel(admin, "panel:kitchen", "lock", "unlock", "lock.front_door") == "ok"
    assert funnel(admin, "panel:kitchen", "alarm_control_panel", "alarm_disarm",
                  "alarm_control_panel.home") == "not_here"


def test_the_matrix_previews_a_change_without_saving_it(house) -> None:
    admin, _ = house
    current = admin.get("/api/permissions").json()["config"]
    preview = admin.post("/api/permissions/matrix", json={
        **current, "screens": {"panel:kitchen": {"profile": "kid"}}})
    assert preview.status_code == 200, preview.text
    rows = {row["key"]: row for row in preview.json()["rows"]}
    assert rows["panel:kitchen"]["profile"] == "kid"
    assert rows["panel:kitchen"]["cells"]["locks"]["level"] == "none"
    assert admin.get("/api/permissions").json()["config"]["screens"] == {}
    assert ctx_of(admin).permissions.policies_for("panel:kitchen") == []
    actions = [e["action"] for e in ctx_of(admin).audit.tail(200)]
    assert "permissions.update" not in actions
