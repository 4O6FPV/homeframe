"""Who used a guarded control from a shared screen (#150, docs/PERMISSIONS.md
"Who tapped").

A lock, the alarm, a garage door, or anything a board asks a PIN for, used
from a screen, is a line in the audit trail that says who as far as Homeframe
knows: the account whose PIN was typed, the owner of a personal app, or
"someone at <screen>". Never a guess from who is home, never the PIN itself,
and no check is any looser for it.

No real lock is touched: the house is the mock Home Assistant.
"""

from __future__ import annotations

import json

import pytest

from tests.conftest import AdminClient, without_session
from tests.integration import test_permissions_enforcement as enforcement
from tests.integration.test_permissions_enforcement import assign, ctx_of, hello_of
from tests.integration.test_permissions_grants import funnel

ha = enforcement.ha
house = enforcement.house

PIN = "4821"
WRONG = "1357"
LOCK = "lock.front_door"


def tap(ws, domain: str, service: str, entity: str, msg_id: int = 1, **extra) -> dict:
    ws.send_json({"type": "call_service", "id": msg_id, "domain": domain, "service": service,
                  "target": {"entity_id": entity}, "service_data": {}, **extra})
    for _ in range(20):
        message = ws.receive_json()
        if message.get("type") == "result" and message.get("id") == msg_id:
            return message
    raise AssertionError("no result frame")


def wall(admin: AdminClient, token: str, taps: list[tuple]) -> list[dict]:
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello_of(ws)
        return [tap(ws, d, s, e, i, **x) for i, (d, s, e, x) in enumerate(taps, 1)]


def guarded(admin: AdminClient) -> list[dict]:
    """The guarded-control lines, oldest first."""
    return [e for e in reversed(ctx_of(admin).audit.tail(400))
            if e["action"] == "control.guarded"]


def sentences(admin: AdminClient) -> list[str]:
    return [i["sentence"] for i in admin.get("/api/activity").json()["items"]]


def test_a_lock_from_a_shared_wall_with_no_pin_is_someone_at_that_screen(house, ha) -> None:
    admin, token = house
    results = wall(admin, token, [
        ("light", "turn_on", "light.kitchen_main", {}),
        ("lock", "lock", LOCK, {}),
    ])
    assert all(r["success"] for r in results), results
    trail = guarded(admin)
    # The light is no guarded control: one line, the lock's.
    assert len(trail) == 1
    entry = trail[0]
    assert entry["actor"] == "panel:kitchen" and entry["target"] == LOCK
    assert entry["outcome"] == "ok"
    assert entry["detail"] == {"what": "lock.lock", "targets": [LOCK], "by": "nobody",
                               "account": None, "screen": "kitchen", "asked": False}
    said = [s for s in sentences(admin) if "Front Door Lock" in s]
    assert said == ["Someone at the screen “Kitchen” locked “Front Door Lock”. "
                    "No PIN was asked for, so there is no name."], said


@pytest.mark.adversarial
def test_presence_and_sign_ins_elsewhere_never_name_the_person(house, ha) -> None:
    """Sam has an account, is signed in on a phone and is the only person the
    house knows: a tap on the shared wall is still nobody's."""
    admin, token = house
    with without_session(admin) as phone:
        assert phone.post("/api/auth/login", json={
            "username": "sam", "password": "a-long-enough-password"}).status_code == 200
        wall(admin, token, [("cover", "close_cover", "cover.garage_door", {})])
    entry = guarded(admin)[-1]
    assert entry["detail"]["by"] == "nobody" and entry["detail"]["account"] is None
    assert not any("Sam" in s for s in sentences(admin) if "Garage" in s)


@pytest.mark.adversarial
def test_the_pin_that_was_typed_names_its_account_and_is_never_written(house, ha) -> None:
    admin, token = house
    assert admin.put("/api/auth/pin", json={"pin": PIN}).status_code in (200, 204)
    ctx = ctx_of(admin)
    owner_id = ctx.users_with_pin()[0]
    owner_name = ctx.users.get(owner_id).name
    asked, wrong, right = wall(admin, token, [
        ("lock", "unlock", LOCK, {"require_pin": True}),
        ("lock", "unlock", LOCK, {"require_pin": True, "pin": WRONG}),
        ("lock", "unlock", LOCK, {"require_pin": True, "pin": PIN}),
    ])
    # The check is what it was: no PIN and a wrong PIN open nothing.
    assert asked["code"] == "pin_required" and wrong["code"] == "pin_required"
    assert right["success"] is True, right
    assert [(c.domain, c.service) for c in ha.service_calls] == [("lock", "unlock")]
    trail = guarded(admin)
    # Being asked is no line; the wrong PIN and the right one are one each.
    assert [(e["outcome"], e["detail"]["by"], e["detail"]["account"]) for e in trail] == [
        ("refused", "nobody", None), ("ok", "pin", owner_id)]
    assert all(e["detail"]["asked"] is True for e in trail)
    # Neither PIN is anywhere in the trail.
    written = json.dumps([{k: v for k, v in e.items() if k != "at"}
                          for e in ctx.audit.tail(400)])
    assert PIN not in written and WRONG not in written
    said = sentences(admin)
    assert (f"Someone at the screen “Kitchen” opened “Front Door Lock” with "
            f"{owner_name}’s PIN.") in said, said
    assert "Someone at the screen “Kitchen” typed a wrong PIN for “Front Door Lock”." in said


@pytest.mark.adversarial
def test_each_adults_own_pin_names_them_and_a_kids_opens_nothing(house, ha) -> None:
    """One PIN pad, several adults (#239): whichever adult's PIN is typed is
    who did it. A child's own PIN is no grown-up's and opens nothing."""
    admin, token = house
    ctx = ctx_of(admin)
    admin.put("/api/auth/pin", json={"pin": PIN})
    ctx.users.set_pin(ctx.users.get("sam"), "8642")
    ctx.users.create("kit", "Kit", "a-sufficiently-long-password", "viewer",
                     person_entity_id="person.alex")
    assert admin.patch("/api/people/person_alex", json={
        "entity_id": "person.alex", "kid": True}).status_code == 200
    ctx.users.set_pin(ctx.users.get("kit"), "9753")
    by_sam, by_admin, by_kit = wall(admin, token, [
        ("lock", "unlock", LOCK, {"require_pin": True, "pin": "8642"}),
        ("lock", "lock", LOCK, {"require_pin": True, "pin": PIN}),
        ("lock", "unlock", LOCK, {"require_pin": True, "pin": "9753"}),
    ])
    assert by_sam["success"] is True and by_admin["success"] is True
    assert by_kit["code"] == "pin_required"
    assert [(c.domain, c.service) for c in ha.service_calls] == [
        ("lock", "unlock"), ("lock", "lock")]
    assert [(e["outcome"], e["detail"]["account"]) for e in guarded(admin)] == [
        ("ok", "sam"), ("ok", "admin"), ("refused", None)]
    written = json.dumps([{k: v for k, v in e.items() if k != "at"}
                          for e in ctx.audit.tail(400)])
    assert not any(pin in written for pin in (PIN, "8642", "9753"))
    assert ("Someone at the screen “Kitchen” opened “Front Door Lock” with "
            "Sam’s PIN.") in sentences(admin)


@pytest.mark.adversarial
def test_an_upgraded_house_keeps_its_wall_pin_until_an_adult_sets_one(house, ha) -> None:
    """#239 upgrade: the only PIN belongs to an account linked to nobody (walls
    took the first PIN set). It keeps working as the household PIN, written
    down as that and never as the account; the admin is told; the first
    adult's own PIN ends it."""
    admin, token = house
    ctx = ctx_of(admin)
    ctx.users.create("hallway", "Hallway", "a-sufficiently-long-password", "viewer")
    ctx.users.set_pin(ctx.users.get("hallway"), "5791")
    assert admin.get("/api/auth/pin").json() == {"pin_set": False, "household_pin": True}
    opened, wrong = wall(admin, token, [
        ("lock", "unlock", LOCK, {"require_pin": True, "pin": "5791"}),
        ("lock", "unlock", LOCK, {"require_pin": True, "pin": "1111"}),
    ])
    assert opened["success"] is True, opened
    assert wrong["code"] == "pin_required"
    first = guarded(admin)[0]
    assert (first["outcome"], first["detail"]["by"], first["detail"]["account"]) == (
        "ok", "household_pin", None)
    assert any("with the household PIN" in s for s in sentences(admin))
    # An adult sets their own: the household PIN opens nothing from then on.
    ctx.users.set_pin(ctx.users.get("sam"), "8642")
    assert admin.get("/api/auth/pin").json()["household_pin"] is False
    old, sams = wall(admin, token, [
        ("lock", "lock", LOCK, {"require_pin": True, "pin": "5791"}),
        ("lock", "lock", LOCK, {"require_pin": True, "pin": "8642"}),
    ])
    assert old["code"] == "pin_required" and sams["success"] is True
    assert guarded(admin)[-1]["detail"]["account"] == "sam"
    assert "5791" not in json.dumps([{k: v for k, v in e.items() if k != "at"}
                                     for e in ctx.audit.tail(400)])


def test_a_pin_guarded_light_is_written_down_too(house, ha) -> None:
    admin, token = house
    admin.put("/api/auth/pin", json={"pin": PIN})
    result, = wall(admin, token, [
        ("light", "turn_on", "light.kitchen_main", {"require_pin": True, "pin": PIN})])
    assert result["success"] is True, result
    entry, = guarded(admin)
    assert entry["detail"]["by"] == "pin" and entry["detail"]["what"] == "light.turn_on"


def test_a_persons_own_app_is_that_person(house, ha) -> None:
    admin, token = house
    ctx = ctx_of(admin)
    panel = ctx.panels.get("kitchen")
    ctx.panels.save(panel.model_copy(update={"use": "personal", "user_id": "sam"}))
    result, = wall(admin, token, [("lock", "lock", LOCK, {})])
    assert result["success"] is True, result
    entry, = guarded(admin)
    assert entry["detail"]["by"] == "account" and entry["detail"]["account"] == "sam"
    assert any(s.startswith("Sam locked “Front Door Lock” from their own app")
               for s in sentences(admin))


@pytest.mark.adversarial
def test_a_refused_tap_is_a_refusal_not_a_guarded_use(house, ha) -> None:
    admin, token = house
    admin.put("/api/auth/pin", json={"pin": PIN})
    assign(admin, screens={"panel:kitchen": {"profile": "kid"}})
    result, = wall(admin, token, [
        ("lock", "unlock", LOCK, {"require_pin": True, "pin": PIN})])
    # The profile before the PIN, as before: a right PIN on a Kid wall opens nothing.
    assert result["code"] == "not_permitted"
    assert ha.service_calls == [] and guarded(admin) == []
    actions = [e["action"] for e in ctx_of(admin).audit.tail(100)]
    assert "permissions.refused" in actions


def test_only_screens_are_witnessed_and_a_failed_note_fails_no_call(house, ha) -> None:
    admin, token = house
    # A signed-in account and a TV are not a shared wall: their own trails say who.
    assert funnel(admin, "user:sam", "lock", "lock", LOCK) == "ok"
    assert funnel(admin, "tv:den", "lock", "lock", LOCK) == "ok"
    assert guarded(admin) == []
    services = ctx_of(admin).services

    def broken(*_args, **_kwargs) -> None:
        raise RuntimeError("the trail is full")

    services.witness = broken
    result, = wall(admin, token, [("lock", "lock", LOCK, {})])
    assert result["success"] is True, result
