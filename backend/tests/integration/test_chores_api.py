"""Chores over HTTP (api/chores.py): the admin writes the chart, a wall or a
phone ticks it off, and only a grown-up approves spending points — signed in
on their own phone, or by their PIN on a wall. A made-up family throughout.
"""

from __future__ import annotations

import pytest

from homeframe.api import chores as chores_api
from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from tests.conftest import AdminClient, without_session

PIN = "4826"
CSRF = "test-csrf-value"


@pytest.fixture(autouse=True)
def fresh_pin_limiter(monkeypatch):
    monkeypatch.setattr(chores_api, "PIN_LIMITER", chores_api.RateLimiter(5, 300))


@pytest.fixture
def ctx(admin_client: AdminClient):
    return admin_client.raw.app.state.ctx


@pytest.fixture
def family(admin_client: AdminClient, ctx) -> str:
    """A kid profile with a chore and a reward; returns the kid's id."""
    made = admin_client.post("/api/chores/profiles", json={"name": "Robin"})
    assert made.status_code == 201, made.text
    kid = made.json()["id"]
    assert kid == "local_robin"
    assert admin_client.put("/api/chores/setup/chores/dishes", json={
        "id": "dishes", "name": "Dishes", "assignee": kid, "points": 5,
        "schedule": {"kind": "daily"}, "window": {"end": "23:59"},
    }).status_code == 200
    assert admin_client.put("/api/chores/setup/rewards/film", json={
        "id": "film", "name": "Pick the film", "cost": 3,
    }).status_code == 200
    return kid


@pytest.fixture
def panel_token(admin_client: AdminClient) -> str:
    admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"})
    return admin_client.post("/api/panels/kitchen/token").json()["token"]


def as_panel(raw, token: str) -> dict:
    raw.cookies.set(CSRF_COOKIE_NAME, CSRF)
    return {"X-Panel-Token": token, CSRF_HEADER_NAME: CSRF}


def sign_in(raw, ctx, user_id: str, *, person: str | None, pin: str | None = None) -> dict:
    user = ctx.users.create(user_id, user_id.title(), "a-sufficiently-long-password", "viewer",
                            person_entity_id=person)
    if pin:
        ctx.users.set_pin(user, pin)
    response = raw.post(
        "/api/auth/login", json={"username": user_id, "password": "a-sufficiently-long-password"}
    )
    assert response.status_code == 200, response.text
    return {CSRF_HEADER_NAME: response.json()["csrf_token"]}


def test_a_wall_reads_the_chart_and_ticks_a_chore(admin_client, family, panel_token) -> None:
    with without_session(admin_client) as raw:
        headers = as_panel(raw, panel_token)
        view = raw.get("/api/chores/today", headers=headers).json()
        robin = view["people"][0]
        assert (robin["id"], robin["kid"], robin["due"], view["adult_here"]) == (
            family,
            True,
            1,
            False,
        )
        done = raw.post("/api/chores/dishes/done", json={"done": True}, headers=headers)
        assert done.status_code == 200
        assert done.json()["people"][0]["points"] == 5
        missing = raw.post("/api/chores/nope/done", json={"done": True}, headers=headers)
        assert missing.status_code == 404 and missing.json()["detail"]["code"] == "not_today"
    entry = admin_client.get("/api/chores/ledger").json()["entries"][0]
    # A wall is nobody: its ticks are its own, with no approver.
    assert (entry["by"], entry["approved_by"], entry["points"]) == ("panel:kitchen", None, 5)


def test_a_wall_needs_a_grown_up_s_pin_to_spend(admin_client, ctx, family, panel_token) -> None:
    ctx.users.set_pin(ctx.users.get("admin"), PIN)
    with without_session(admin_client) as raw:
        headers = as_panel(raw, panel_token)
        raw.post("/api/chores/dishes/done", json={"done": True}, headers=headers)
        url = "/api/chores/rewards/film/redeem"
        asked = raw.post(url, json={"person": family}, headers=headers)
        assert asked.status_code == 403 and asked.json()["detail"]["code"] == "pin_required"
        wrong = raw.post(url, json={"person": family, "pin": "0000"}, headers=headers)
        assert wrong.status_code == 403 and wrong.json()["detail"]["code"] == "pin_wrong"
        spent = raw.post(url, json={"person": family, "pin": PIN}, headers=headers)
        assert spent.status_code == 200, spent.text
        assert spent.json()["people"][0]["points"] == 2
        poor = raw.post(url, json={"person": family, "pin": PIN}, headers=headers)
        assert poor.status_code == 409 and poor.json()["detail"]["code"] == "not_enough"
    entry = admin_client.get(f"/api/chores/ledger?person={family}").json()["entries"][0]
    assert (entry["kind"], entry["approved_by"], entry["by"]) == (
        "reward",
        "admin",
        "panel:kitchen",
    )


@pytest.mark.adversarial
def test_guessing_a_pin_at_a_wall_is_cut_off(admin_client, ctx, family, panel_token) -> None:
    ctx.users.set_pin(ctx.users.get("admin"), PIN)
    with without_session(admin_client) as raw:
        headers = as_panel(raw, panel_token)
        url = "/api/chores/rewards/film/redeem"
        for guess in ("1111", "2222", "3333", "4444", "5555"):
            assert (
                raw.post(url, json={"person": family, "pin": guess}, headers=headers).status_code
                == 403
            )
        # Even the right PIN waits now: the limit is on the wall, not on the guess.
        cut = raw.post(url, json={"person": family, "pin": PIN}, headers=headers)
        assert cut.status_code == 429 and cut.json()["detail"]["code"] == "rate_limited"


def test_a_grown_up_s_phone_approves_without_a_pin(admin_client, ctx, family) -> None:
    with without_session(admin_client) as raw:
        headers = sign_in(raw, ctx, "alex", person="person.alex")
        assert raw.get("/api/chores/today").json()["adult_here"] is True
        raw.post("/api/chores/dishes/done", json={"done": True}, headers=headers)
        spent = raw.post(
            "/api/chores/rewards/film/redeem", json={"person": family}, headers=headers
        )
        assert spent.status_code == 200, spent.text
    entry = admin_client.get("/api/chores/ledger").json()["entries"][0]
    assert entry["approved_by"] == "alex"


@pytest.mark.adversarial
@pytest.mark.parametrize("linked", ["person.sam", None])
def test_a_kid_s_phone_or_an_unlinked_one_cannot_approve(admin_client, ctx, family, linked) -> None:
    """A kid's own account — or one nobody linked to a person — is not a
    grown-up, and the kid's own PIN is not a grown-up's PIN either."""
    admin_client.patch("/api/people/person_sam", json={"entity_id": "person.sam", "kid": True})
    with without_session(admin_client) as raw:
        headers = sign_in(raw, ctx, "sam", person=linked, pin="1357")
        raw.post("/api/chores/dishes/done", json={"done": True}, headers=headers)
        url = "/api/chores/rewards/film/redeem"
        assert (
            raw.post(url, json={"person": family}, headers=headers).json()["detail"]["code"]
            == "pin_required"
        )
        own_pin = raw.post(url, json={"person": family, "pin": "1357"}, headers=headers)
        assert own_pin.status_code == 403 and own_pin.json()["detail"]["code"] == "pin_wrong"


@pytest.mark.adversarial
def test_a_wall_cannot_write_the_chart(admin_client, family, panel_token) -> None:
    with without_session(admin_client) as raw:
        headers = as_panel(raw, panel_token)
        assert raw.get("/api/chores/setup", headers=headers).status_code == 401
        assert raw.put("/api/chores/setup/rewards/free", headers=headers, json={
            "id": "free", "name": "Free", "cost": 1}).status_code == 401
        assert raw.post("/api/chores/adjust", headers=headers, json={
            "person": family, "points": 100}).status_code == 401
        assert (
            raw.post("/api/chores/profiles", headers=headers, json={"name": "X"}).status_code == 401
        )
        assert raw.get("/api/chores/today").status_code == 401  # and nobody at all reads it


def test_the_admin_writes_and_removes_items(admin_client, family) -> None:
    unknown = admin_client.put("/api/chores/setup/chores/bins", json={
        "id": "bins", "name": "Bins", "assignee": "person_nobody"})
    assert unknown.status_code == 422 and "Add them under People" in unknown.text
    mismatched = admin_client.put("/api/chores/setup/chores/bins", json={
        "id": "other", "name": "Bins", "assignee": family})
    assert mismatched.status_code == 422
    assert (
        admin_client.put(
            "/api/chores/setup/routines/bedtime",
            json={
                "id": "bedtime",
                "name": "Bedtime",
                "person": family,
                "steps": ["Teeth", "Story"],
            },
        ).status_code
        == 200
    )
    setup = admin_client.get("/api/chores/setup").json()
    assert [c["id"] for c in setup["chores"]] == ["dishes"]
    assert [r["id"] for r in setup["routines"]] == ["bedtime"]
    assert {p["id"]: p["kid"] for p in setup["people"]} == {family: True}
    assert admin_client.post("/api/chores/setup/new-id", json={"name": "Dishes"}).json() == {
        "id": "dishes-2"
    }
    assert admin_client.delete("/api/chores/setup/chores/dishes").status_code == 200
    assert admin_client.delete("/api/chores/setup/chores/dishes").status_code == 404
    assert admin_client.delete("/api/chores/setup/nonsense/x").status_code == 404


def test_an_adjustment_is_the_admin_s(admin_client, family) -> None:
    assert (
        admin_client.post("/api/chores/adjust", json={"person": family, "points": 0}).status_code
        == 422
    )
    made = admin_client.post(
        "/api/chores/adjust", json={"person": family, "points": 7, "note": "Birthday"}
    )
    assert made.status_code == 200 and made.json()["approved_by"] == "admin"
    assert admin_client.get("/api/chores/setup").json()["people"][0]["points"] == 7


def test_kid_profiles_are_people_and_names_do_not_collide(admin_client, family) -> None:
    again = admin_client.post("/api/chores/profiles", json={"name": "Robin"}).json()
    assert again["id"] == "local_robin_2"
    people = {p["id"]: p for p in admin_client.get("/api/people").json()["people"]}
    assert people[family]["local"] is True and people[family]["kid"] is True
    assert people[family]["name"] == "Robin" and people[family]["in_ha"] is False
    flagged = admin_client.patch(f"/api/people/{family}", json={"kid": False}).json()
    assert flagged["kid"] is False


def test_the_backup_carries_the_chart_and_the_points(admin_client, family) -> None:
    admin_client.post("/api/chores/adjust", json={"person": family, "points": 4})
    config = {r["id"]: r for r in admin_client.get("/api/backup").json()["config"]}
    assert [c["id"] for c in config["chores"]["chores"]] == ["dishes"]
    assert config["chores_ledger"]["entries"][0]["points"] == 4
    people = {p["id"] for p in admin_client.get("/api/backup").json()["people"]}
    assert family in people


def test_a_routine_s_steps_carry_pictures_only_where_someone_chose_them(
    admin_client, family
) -> None:
    """Step pictures and one step at a time (#136): nothing in the chart's
    answer changes for a routine that uses neither."""
    plain = {"id": "bedtime", "name": "Bedtime", "person": family, "steps": ["Teeth", "Story"],
             "schedule": {"kind": "daily"}}
    assert admin_client.put("/api/chores/setup/routines/bedtime", json=plain).status_code == 200
    people = admin_client.get("/api/chores/today").json()["people"]
    (kid,) = [p for p in people if p["id"] == family]
    (bedtime,) = kid["routines"]
    assert bedtime["steps"] == [{"text": "Teeth", "done": False}, {"text": "Story", "done": False}]
    assert "one_at_a_time" not in bedtime
    stored = admin_client.get("/api/chores/setup").json()["routines"][0]
    assert stored["pictures"] == [] and stored["one_at_a_time"] is False

    bad = admin_client.put("/api/chores/setup/routines/bedtime", json={
        **plain, "pictures": ["https://example.com/x.png"]})
    assert bad.status_code == 422
    saved = admin_client.put("/api/chores/setup/routines/bedtime", json={
        **plain, "one_at_a_time": True,
        "pictures": ["icon:teeth", "photo:u/abc123.jpg", "icon:bed", ""]})
    assert saved.status_code == 200, saved.text
    stored = admin_client.get("/api/chores/setup").json()["routines"][0]
    assert stored["pictures"] == ["icon:teeth", "photo:u/abc123.jpg"], "never more than steps"
    people = admin_client.get("/api/chores/today").json()["people"]
    (kid,) = [p for p in people if p["id"] == family]
    (bedtime,) = kid["routines"]
    assert bedtime["one_at_a_time"] is True
    assert bedtime["steps"][0]["picture"] == {"icon": "teeth"}
    assert bedtime["steps"][1]["picture"] == {"url": "/api/wallpapers/img/u/abc123.jpg?size=sd"}


def test_a_wall_checks_homework_with_a_grown_up_s_pin(admin_client, ctx, family,
                                                       panel_token) -> None:
    """Homework (#136): the child ticks the subjects; a grown-up's PIN checks it."""
    ctx.users.set_pin(ctx.users.get("admin"), PIN)
    homework = {"id": "homework", "name": "Homework", "person": family, "kind": "homework",
                "check": True, "steps": ["Math", "Reading"], "points": 2,
                "schedule": {"kind": "daily"}, "window": {"start": "15:00", "end": "19:00"}}
    assert admin_client.put("/api/chores/setup/routines/homework",
                            json=homework).status_code == 200
    with without_session(admin_client) as raw:
        headers = as_panel(raw, panel_token)
        for step in (0, 1):
            ticked = raw.post(f"/api/chores/routines/homework/steps/{step}", json={"done": True},
                              headers=headers)
            assert ticked.status_code == 200
        (row,) = ticked.json()["people"][0]["routines"]
        assert (row["kind"], row["waiting"], row["done"]) == ("homework", True, False)
        url = "/api/chores/routines/homework/check"
        asked = raw.post(url, json={}, headers=headers)
        assert asked.status_code == 403 and asked.json()["detail"]["code"] == "pin_required"
        checked = raw.post(url, json={"pin": PIN}, headers=headers)
        assert checked.status_code == 200, checked.text
        (row,) = checked.json()["people"][0]["routines"]
        assert row["done"] and not row["waiting"]
        again = raw.post(url, json={"pin": PIN}, headers=headers)
        assert again.status_code == 409 and again.json()["detail"]["code"] == "already_done"
    entry = admin_client.get(f"/api/chores/ledger?person={family}").json()["entries"][0]
    assert (entry["kind"], entry["approved_by"], entry["by"]) == (
        "routine", "admin", "panel:kitchen")
