"""What #136 adds to chores, over HTTP (api/chores.py): who may pick a goal,
grant a skip day, swap a turn, and see or settle a wallet. A made-up family.
"""

from __future__ import annotations

import pytest

from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from tests.conftest import AdminClient, without_session

CSRF = "test-csrf-value"


@pytest.fixture
def ctx(admin_client: AdminClient):
    return admin_client.raw.app.state.ctx


@pytest.fixture
def family(admin_client: AdminClient, ctx) -> str:
    """A kid profile with a chore and two rewards; returns the kid's id."""
    made = admin_client.post("/api/chores/profiles", json={"name": "Robin"})
    assert made.status_code == 201, made.text
    kid = made.json()["id"]
    assert admin_client.put("/api/chores/setup/chores/dishes", json={
        "id": "dishes", "name": "Dishes", "assignee": kid, "points": 5,
        "schedule": {"kind": "daily"}, "window": {"end": "23:59"},
    }).status_code == 200
    for reward in ({"id": "film", "name": "Pick the film", "cost": 8},
                   {"id": "treat", "name": "A treat", "cost": 2}):
        assert admin_client.put(f"/api/chores/setup/rewards/{reward['id']}",
                                json=reward).status_code == 200
    return kid


@pytest.fixture
def panel_token(admin_client: AdminClient) -> str:
    admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"})
    return admin_client.post("/api/panels/kitchen/token").json()["token"]


def as_panel(raw, token: str) -> dict:
    raw.cookies.set(CSRF_COOKIE_NAME, CSRF)
    return {"X-Panel-Token": token, CSRF_HEADER_NAME: CSRF}


def sign_in(raw, ctx, user_id: str, *, person: str | None) -> dict:
    ctx.users.create(user_id, user_id.title(), "a-sufficiently-long-password", "viewer",
                     person_entity_id=person)
    response = raw.post(
        "/api/auth/login", json={"username": user_id, "password": "a-sufficiently-long-password"}
    )
    assert response.status_code == 200, response.text
    return {CSRF_HEADER_NAME: response.json()["csrf_token"]}


def robin(view: dict, kid: str) -> dict:
    return next(p for p in view["people"] if p["id"] == kid)


# --- goals -----------------------------------------------------------------------


def test_a_child_picks_a_goal_at_a_wall_and_the_chart_shows_progress(
    admin_client, family, panel_token
) -> None:
    with without_session(admin_client) as raw:
        headers = as_panel(raw, panel_token)
        assert "pick_goals" not in raw.get("/api/chores/today", headers=headers).json()
        picked = raw.put(f"/api/chores/goals/{family}", json={"reward": "film"}, headers=headers)
        assert picked.status_code == 200, picked.text
        assert robin(picked.json(), family)["goal"]["to_go"] == 8
        done = raw.post("/api/chores/dishes/done", json={"done": True}, headers=headers).json()
        assert (robin(done, family)["goal"]["have"], done["pick_goals"]) == (5, True)
        changed = raw.put(f"/api/chores/goals/{family}", json={"reward": "treat"},
                          headers=headers).json()
        assert robin(changed, family)["goal"]["reached"] is True
        gone = raw.put(f"/api/chores/goals/{family}", json={"reward": None}, headers=headers)
        assert "goal" not in robin(gone.json(), family)
        missing = raw.put(f"/api/chores/goals/{family}", json={"reward": "pony"}, headers=headers)
        assert missing.status_code == 404 and missing.json()["detail"]["code"] == "no_reward"
        nobody = raw.put("/api/chores/goals/person_nobody", json={"reward": "film"},
                         headers=headers)
        assert nobody.status_code == 404
        # Nobody at all (no wall's token, no session) picks nothing.
        anon = raw.put(f"/api/chores/goals/{family}", json={"reward": "film"},
                       headers={CSRF_HEADER_NAME: CSRF})
        assert anon.status_code == 401


def test_a_parent_sets_a_goal_and_turns_picking_on(admin_client, family) -> None:
    assert admin_client.put(f"/api/chores/goals/{family}",
                            json={"reward": "film"}).status_code == 200
    setup = admin_client.get("/api/chores/setup").json()
    assert setup["goals"] == {family: "film"} and setup["pick_goals"] is False
    assert admin_client.put("/api/chores/setup/options",
                            json={"pick_goals": True}).json() == {"pick_goals": True}
    setup = admin_client.get("/api/chores/setup").json()
    # One option changed; the other stayed as it was.
    assert (setup["pick_goals"], setup["offer_away"]) == (True, True)
    # Deleting the reward ends the goal.
    assert admin_client.delete("/api/chores/setup/rewards/film").status_code == 200
    assert admin_client.get("/api/chores/setup").json()["goals"] == {}


@pytest.mark.adversarial
def test_a_child_s_own_phone_picks_only_their_own_goal(admin_client, ctx, family) -> None:
    admin_client.patch("/api/people/person_sam", json={"entity_id": "person.sam", "kid": True})
    with without_session(admin_client) as raw:
        headers = sign_in(raw, ctx, "sam", person="person.sam")
        other = raw.put(f"/api/chores/goals/{family}", json={"reward": "film"}, headers=headers)
        assert other.status_code == 403 and other.json()["detail"]["code"] == "not_yours"
    assert admin_client.get("/api/chores/setup").json()["goals"] == {}


# --- streaks ---------------------------------------------------------------------


def test_a_parent_gives_a_day_off_and_sets_bonuses(admin_client, family, panel_token) -> None:
    people = admin_client.get("/api/chores/setup").json()["people"]
    assert robin({"people": people}, family)["streak"] == {"days": 0, "best": 0}
    off = admin_client.post(f"/api/chores/streaks/{family}/skip", json={"when": "today"})
    assert off.status_code == 200 and off.json()["day_off"] is True
    back = admin_client.post(f"/api/chores/streaks/{family}/skip",
                             json={"when": "today", "on": False})
    assert "day_off" not in back.json()
    assert admin_client.post("/api/chores/streaks/person_nobody/skip", json={}).status_code == 404
    assert admin_client.post(f"/api/chores/streaks/{family}/skip",
                             json={"when": "last week"}).status_code == 422
    saved = admin_client.put("/api/chores/setup/options", json={
        "streak_bonuses": [{"days": 7, "points": 5}, {"days": 3, "points": 2}]})
    assert saved.json() == {"streak_bonuses": [{"days": 3, "points": 2}, {"days": 7, "points": 5}]}
    twice = admin_client.put("/api/chores/setup/options", json={
        "streak_bonuses": [{"days": 3, "points": 5}, {"days": 3, "points": 2}]})
    assert twice.status_code == 422
    assert admin_client.put(f"/api/chores/streaks/{family}", json={"days": 4}).json() == {
        "days": 4, "best": 4, "next": {"days": 7, "points": 5}}
    # Off until a parent turns streaks on: the wall says nothing of it.
    assert admin_client.get("/api/chores/setup").json()["streaks"] is False
    with without_session(admin_client) as raw:
        view = raw.get("/api/chores/today", headers=as_panel(raw, panel_token)).json()
        assert "streak" not in robin(view, family)
    assert admin_client.put("/api/chores/setup/options",
                            json={"streaks": True}).json() == {"streaks": True}
    with without_session(admin_client) as raw:
        headers = as_panel(raw, panel_token)
        # The wall shows it small beside them.
        assert robin(raw.get("/api/chores/today", headers=headers).json(), family)["streak"] == {
            "days": 4, "best": 4, "next": {"days": 7, "points": 5}}
        # And only a parent changes it.
        assert raw.post(f"/api/chores/streaks/{family}/skip", json={},
                        headers=headers).status_code == 401
        assert raw.put(f"/api/chores/streaks/{family}", json={"days": 99},
                       headers=headers).status_code == 401
        assert raw.put("/api/chores/setup/options", json={"streaks": False},
                       headers=headers).status_code == 401
    assert admin_client.put("/api/chores/setup/options",
                            json={"streaks": False}).json() == {"streaks": False}
    with without_session(admin_client) as raw:
        view = raw.get("/api/chores/today", headers=as_panel(raw, panel_token)).json()
        assert "streak" not in robin(view, family)


# --- rotations -------------------------------------------------------------------


def test_a_parent_swaps_a_turn_and_a_wall_cannot(admin_client, family, panel_token) -> None:
    other = admin_client.post("/api/chores/profiles", json={"name": "Sky"}).json()["id"]
    saved = admin_client.put("/api/chores/setup/chores/bins", json={
        "id": "bins", "name": "Bins", "assignee": family, "rotation": [family, other],
        "rotate": "weekly", "skip_away": True})
    assert saved.status_code == 200, saved.text
    assert (saved.json()["rotate"], saved.json()["skip_away"]) == ("weekly", True)
    setup = admin_client.get("/api/chores/setup").json()
    assert setup["turns"] == {"bins": {"person": family, "next": other, "next_name": "Sky"}}
    # The chore written before this has the old behavior, unasked.
    dishes = next(c for c in setup["chores"] if c["id"] == "dishes")
    assert (dishes["rotate"], dishes["skip_away"], dishes["rotation"]) == ("done", False, [])
    swapped = admin_client.put("/api/chores/bins/turn", json={"person": other})
    assert swapped.status_code == 200 and swapped.json()["person"] == other
    with without_session(admin_client) as raw:
        headers = as_panel(raw, panel_token)
        view = raw.get("/api/chores/today", headers=headers).json()
        bins = next(c for c in robin(view, other)["chores"] if c["id"] == "bins")
        assert bins["turn"] == {"next_name": "Robin", "swapped": True}
        assert raw.put("/api/chores/bins/turn", json={"person": family},
                       headers=headers).status_code == 401
    back = admin_client.put("/api/chores/bins/turn", json={"person": None})
    assert back.json() == {"person": family, "next": other, "next_name": "Sky"}
    outsider = admin_client.put("/api/chores/bins/turn", json={"person": "person_nobody"})
    assert outsider.status_code == 409 and outsider.json()["detail"]["code"] == "not_in_rotation"
    assert admin_client.put("/api/chores/dishes/turn", json={"person": family}).status_code == 409
    assert admin_client.put("/api/chores/nope/turn", json={"person": family}).status_code == 404
    assert admin_client.put("/api/chores/setup/chores/bins", json={
        "id": "bins", "name": "Bins", "assignee": family, "rotate": "monthly"}).status_code == 422


# --- allowance wallets -----------------------------------------------------------


def test_a_parent_keeps_a_wallet_and_pays_it_out(admin_client, family) -> None:
    assert admin_client.get("/api/chores/wallets").json() == {"currency": "USD", "wallets": {}}
    made = admin_client.put(f"/api/chores/setup/wallets/{family}", json={
        "person": family, "point_value": 20, "allowance": 500, "every": "weekly", "day": 5,
        "needs_share": 50})
    assert made.status_code == 200, made.text
    setup = admin_client.get("/api/chores/setup").json()
    assert setup["wallets"] == [{"person": family, "active": True, "point_value": 20,
                                 "allowance": 500, "every": "weekly", "day": 5,
                                 "needs_share": 50}]
    assert (setup["currency"], setup["wallets_on_walls"]) == (None, False)
    assert admin_client.put("/api/chores/setup/wallets/person_nobody", json={
        "person": "person_nobody"}).status_code == 422
    assert admin_client.put(f"/api/chores/setup/wallets/{family}", json={
        "person": family, "every": "weekly", "day": 9}).status_code == 422
    # Points to money, an adjustment with its note, and paid out.
    admin_client.post("/api/chores/adjust", json={"person": family, "points": 10, "note": "Start"})
    traded = admin_client.post(f"/api/chores/wallets/{family}/convert", json={"points": 4})
    assert traded.status_code == 200 and traded.json()["amount"] == 80
    poor = admin_client.post(f"/api/chores/wallets/{family}/convert", json={"points": 40})
    assert poor.status_code == 409 and poor.json()["detail"]["code"] == "not_enough"
    assert admin_client.post(f"/api/chores/wallets/{family}/adjust",
                             json={"amount": 100}).status_code == 422
    assert admin_client.post(f"/api/chores/wallets/{family}/adjust",
                             json={"amount": 0, "note": "Nothing"}).status_code == 422
    assert admin_client.post(f"/api/chores/wallets/{family}/adjust",
                             json={"amount": 120, "note": "Birthday"}).status_code == 200
    assert admin_client.get("/api/chores/wallets").json()["wallets"] == {
        family: {"balance": 200, "point_value": 20}}
    paid = admin_client.post(f"/api/chores/wallets/{family}/payout", json={"note": "Cash"})
    assert paid.status_code == 200 and paid.json()["amount"] == -200
    again = admin_client.post(f"/api/chores/wallets/{family}/payout", json={})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "nothing_owed"
    ledger = admin_client.get("/api/chores/wallets/ledger").json()
    assert (ledger["currency"], ledger["owed"]) == ("USD", {family: 0})
    assert [(e["kind"], e["amount"], e["note"]) for e in ledger["entries"]] == [
        ("payout", -200, "Cash"), ("adjust", 120, "Birthday"), ("earned", 80, "Points traded")]
    assert admin_client.get(f"/api/chores/ledger?person={family}").json()["entries"][0]["kind"] == (
        "convert")
    # The house's currency, set and put back.
    assert admin_client.put("/api/chores/setup/options",
                            json={"currency": "EUR"}).json() == {"currency": "EUR"}
    assert admin_client.get("/api/chores/wallets").json()["currency"] == "EUR"
    assert admin_client.put("/api/chores/setup/options",
                            json={"currency": "euros"}).status_code == 422
    assert admin_client.put("/api/chores/setup/options",
                            json={"currency": ""}).json() == {"currency": None}
    assert admin_client.delete(f"/api/chores/setup/wallets/{family}").status_code == 200
    assert admin_client.delete(f"/api/chores/setup/wallets/{family}").status_code == 404
    assert admin_client.get("/api/chores/setup").json()["wallets"] == []
    # Other things under /setup still delete as they did.
    assert admin_client.delete("/api/chores/setup/rewards/treat").status_code == 200


@pytest.mark.adversarial
def test_a_wall_sees_no_money_unless_the_parents_allow_it(
    admin_client, family, panel_token
) -> None:
    admin_client.put(f"/api/chores/setup/wallets/{family}", json={"person": family})
    admin_client.post(f"/api/chores/wallets/{family}/adjust", json={"amount": 700, "note": "Start"})
    with without_session(admin_client) as raw:
        headers = as_panel(raw, panel_token)
        view = raw.get("/api/chores/today", headers=headers).json()
        assert view["wallets"] is True and "700" not in str(view)
        assert raw.get("/api/chores/wallets", headers=headers).json() == {
            "currency": "USD", "wallets": {}}
        # And nothing of the parents' side.
        assert raw.get("/api/chores/wallets/ledger", headers=headers).status_code == 401
        for path, body in ((f"/api/chores/wallets/{family}/payout", {}),
                           (f"/api/chores/wallets/{family}/adjust", {"amount": 5, "note": "x"}),
                           (f"/api/chores/wallets/{family}/convert", {"points": 1})):
            assert raw.post(path, json=body, headers=headers).status_code == 401
        assert raw.put(f"/api/chores/setup/wallets/{family}", json={"person": family},
                       headers=headers).status_code == 401
        assert raw.delete(f"/api/chores/setup/wallets/{family}", headers=headers).status_code == 401
    assert admin_client.put("/api/chores/setup/options",
                            json={"wallets_on_walls": True}).status_code == 200
    with without_session(admin_client) as raw:
        shown = raw.get("/api/chores/wallets", headers=as_panel(raw, panel_token)).json()
        assert shown["wallets"] == {family: {"balance": 700, "point_value": 0}}


@pytest.mark.adversarial
def test_a_child_s_phone_sees_their_own_wallet_and_a_grown_up_s_sees_all(
    admin_client, ctx, family
) -> None:
    admin_client.patch("/api/people/person_sam", json={"entity_id": "person.sam", "kid": True})
    admin_client.put(f"/api/chores/setup/wallets/{family}", json={"person": family})
    admin_client.post(f"/api/chores/wallets/{family}/adjust", json={"amount": 700, "note": "Start"})
    with without_session(admin_client) as raw:
        sign_in(raw, ctx, "sam", person="person.sam")
        # Sam is a child with no wallet: Robin's is not theirs to see.
        assert raw.get("/api/chores/wallets").json()["wallets"] == {}
    with without_session(admin_client) as raw:
        sign_in(raw, ctx, "alex", person="person.alex")
        assert raw.get("/api/chores/wallets").json()["wallets"] == {
            family: {"balance": 700, "point_value": 0}}
