"""Server-verified PIN for sensitive actions — FR-SEC-5.

"Sensitive actions (unlock/garage/alarm) MUST support confirmation + optional
 server-verified PIN. Action without correct PIN is refused server-side."

The word that matters is *server-side*. A confirmation dialog is a UI courtesy;
a PIN checked in the browser is no check at all, because the thing being
protected is a service call that a modified panel could make directly.
"""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.boards import seed_legacy
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha

PIN = "246810"


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


def board() -> dict:
    return {
        "id": "kitchen",
        "name": "Kitchen",
        "profile_id": "pi-15in-1080p",
        "pages": [
            {
                "id": "home",
                "name": "Home",
                "widgets": [
                    {
                        "id": "lock1",
                        "type": "lock",
                        "x": 0, "y": 0, "w": 4, "h": 2,
                        "config": {"entity_id": "lock.front_door"},
                        "actions": {
                            "tap": {
                                "action": "call-service",
                                "service": "lock.unlock",
                                "confirm": True,
                                "require_pin": True,
                            }
                        },
                    },
                    # The commonest guarded control: a lock whose tap is a
                    # `toggle`. The runtime picks lock/unlock from state at
                    # tap time, so the board carries no service name for it.
                    {
                        "id": "lock2",
                        "type": "lock",
                        "x": 4, "y": 0, "w": 4, "h": 2,
                        "config": {"entity_id": "lock.back_door"},
                        "actions": {"tap": {"action": "toggle", "require_pin": True}},
                    },
                    # An ordinary control beside them, so "unaffected" is a
                    # claim about an entity that is actually on the board.
                    {
                        "id": "light1",
                        "type": "light",
                        "x": 0, "y": 2, "w": 4, "h": 2,
                        "config": {"entity_id": "light.kitchen_main"},
                        "actions": {"tap": {"action": "toggle"}},
                    },
                ],
            }
        ],
        "ambient": {
            "night_buttons": [
                {
                    "label": "Garage",
                    "entity_id": "cover.garage_door",
                    "action": {"action": "toggle", "require_pin": True},
                }
            ]
        },
    }


@pytest.fixture
def ready(admin_client: AdminClient, ha: MockHA, app) -> AdminClient:
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    # Guarded tiles are a grid board's, which is retired: written to the store
    # the way it got there, because the server still serves it until deleted.
    seed_legacy(app.state.ctx, board())
    admin_client.put("/api/auth/pin", json={"pin": PIN})
    return admin_client


def call_service(ws, **kwargs) -> dict:
    ws.send_json({"type": "call_service", "id": 1, **kwargs})
    for _ in range(10):
        message = ws.receive_json()
        if message.get("type") == "result":
            return message
    raise AssertionError("no result frame")


# --- PIN management --------------------------------------------------------


def test_pin_can_be_set_and_reported_without_revealing_it(admin_client: AdminClient) -> None:
    assert admin_client.get("/api/auth/pin").json() == {"pin_set": False, "household_pin": False}

    response = admin_client.put("/api/auth/pin", json={"pin": PIN})
    assert response.status_code == 200
    assert admin_client.get("/api/auth/pin").json() == {"pin_set": True, "household_pin": False}
    # There is no endpoint that reads it back.
    assert PIN not in admin_client.get("/api/auth/pin").text


def test_pin_can_be_cleared(admin_client: AdminClient) -> None:
    admin_client.put("/api/auth/pin", json={"pin": PIN})
    admin_client.delete("/api/auth/pin")
    assert admin_client.get("/api/auth/pin").json() == {"pin_set": False, "household_pin": False}


@pytest.mark.adversarial
@pytest.mark.parametrize("bad", ["123", "abcd", "12ab56", "", "1" * 20])
def test_weak_or_malformed_pins_refused(admin_client: AdminClient, bad: str) -> None:
    assert admin_client.put("/api/auth/pin", json={"pin": bad}).status_code == 422


@pytest.mark.adversarial
def test_pin_is_hashed_at_rest(admin_client: AdminClient, tmp_path) -> None:
    admin_client.put("/api/auth/pin", json={"pin": PIN})
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert PIN.encode() not in path.read_bytes(), f"PIN in {path}"


@pytest.mark.adversarial
def test_setting_a_pin_requires_auth_and_csrf(admin_client: AdminClient) -> None:
    assert admin_client.raw.put("/api/auth/pin", json={"pin": PIN}).status_code == 403
    with without_session(admin_client) as anon:
        # CSRF is enforced alongside auth in one dependency, so an
        # unauthenticated mutation is refused at whichever gate it hits first.
        assert anon.put("/api/auth/pin", json={"pin": PIN}).status_code in (401, 403)


# --- FR-SEC-5: the action itself -------------------------------------------


@pytest.mark.adversarial
def test_an_action_without_the_pin_is_refused_server_side(ready: AdminClient, ha: MockHA) -> None:
    """The literal criterion: "Action without correct PIN is refused server-side"."""
    with ready.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()

        result = call_service(
            ws,
            domain="lock",
            service="unlock",
            target={"entity_id": "lock.front_door"},
            require_pin=True,
        )
        assert result["success"] is False
        assert result["code"] == "pin_required"

    # And nothing reached Home Assistant.
    assert not [call for call in ha.service_calls if call.service == "unlock"]


@pytest.mark.adversarial
def test_a_wrong_pin_is_refused(ready: AdminClient, ha: MockHA) -> None:
    with ready.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()

        result = call_service(
            ws,
            domain="lock",
            service="unlock",
            target={"entity_id": "lock.front_door"},
            require_pin=True,
            pin="000000",
        )
        assert result["success"] is False
        assert result["code"] == "pin_required"

    assert not [call for call in ha.service_calls if call.service == "unlock"]


def test_the_correct_pin_lets_the_action_through(ready: AdminClient, ha: MockHA) -> None:
    with ready.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()

        result = call_service(
            ws,
            domain="lock",
            service="unlock",
            target={"entity_id": "lock.front_door"},
            require_pin=True,
            pin=PIN,
        )
        assert result["success"] is True

    assert [call for call in ha.service_calls if call.service == "unlock"]


@pytest.mark.adversarial
def test_an_action_not_marked_pin_protected_is_unaffected(ready: AdminClient, ha: MockHA) -> None:
    """The check is opt-in per action; ordinary controls must not need a PIN."""
    with ready.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()

        result = call_service(
            ws, domain="light", service="turn_on", target={"entity_id": "light.kitchen_main"}
        )
        assert result["success"] is True


@pytest.mark.adversarial
def test_requiring_a_pin_with_none_configured_refuses_rather_than_allows(
    admin_client: AdminClient, ha: MockHA, app
) -> None:
    """Failing open here would mean a dashboard marked "needs a PIN" silently
    needing nothing — the worst possible outcome for a lock."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    seed_legacy(app.state.ctx, board())
    # Deliberately no PIN set.

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()

        result = call_service(
            ws,
            domain="lock",
            service="unlock",
            target={"entity_id": "lock.front_door"},
            require_pin=True,
            pin="anything",
        )
        assert result["success"] is False
        assert result["code"] == "pin_not_configured"

    assert not [call for call in ha.service_calls if call.service == "unlock"]


@pytest.mark.adversarial
def test_the_pin_is_never_written_to_the_audit_log(ready: AdminClient, app) -> None:
    raw = (app.state.ctx.settings.data_dir / "audit.jsonl").read_text()
    assert PIN not in raw
    assert "pin.set" in raw


# --- security-2: the requirement to check comes from the board, not the frame


@pytest.mark.adversarial
def test_a_bare_unlock_without_the_flag_is_still_gated(ready: AdminClient, ha: MockHA) -> None:
    """The whole of security-2. Before, the server checked a PIN only when the
    client *volunteered* `require_pin`; a client that simply left it out
    unlocked the door. The board says the front door is guarded, so a bare
    `lock.unlock` on it is asked for the PIN whatever the frame says."""
    with ready.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        result = call_service(
            ws, domain="lock", service="unlock", target={"entity_id": "lock.front_door"}
        )
    assert result["success"] is False
    assert result["code"] == "pin_required"
    assert not [call for call in ha.service_calls if call.service == "unlock"]


@pytest.mark.adversarial
@pytest.mark.parametrize(
    ("domain", "service"),
    [("lock", "unlock"), ("lock", "lock"), ("homeassistant", "toggle")],
)
def test_a_toggle_guarded_lock_is_gated_by_entity_not_by_service(
    ready: AdminClient, ha: MockHA, domain: str, service: str
) -> None:
    """`lock2`'s tap is `toggle`, which the runtime resolves to lock/unlock —
    or to `homeassistant.toggle` for a domain without its own. Keyed on the
    entity, every spelling is gated."""
    with ready.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        result = call_service(
            ws, domain=domain, service=service, target={"entity_id": "lock.back_door"}
        )
    assert result["code"] == "pin_required"
    assert ha.service_calls == []


def test_the_pin_opens_a_toggle_guarded_lock(ready: AdminClient, ha: MockHA) -> None:
    with ready.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        result = call_service(
            ws, domain="lock", service="unlock", target={"entity_id": "lock.back_door"},
            pin=PIN,
        )
    assert result["success"] is True, result
    assert ha.service_calls[-1].service == "unlock"


@pytest.mark.adversarial
def test_a_night_button_that_asks_for_a_pin_is_gated(ready: AdminClient, ha: MockHA) -> None:
    """The night face's buttons carry a raw action dict; a garage door there
    is guarded exactly like a tile's."""
    with ready.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        result = call_service(
            ws, domain="cover", service="open_cover", target={"entity_id": "cover.garage_door"}
        )
    assert result["code"] == "pin_required"
    assert ha.service_calls == []


@pytest.mark.adversarial
def test_a_panel_token_is_gated_the_same_way(ready: AdminClient, ha: MockHA, app) -> None:
    """Through the scoped path too: the lock is on the board, so the answer is
    "PIN required", not "not allowed" — and still nothing reaches HA."""
    token = ready.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"}).json()["token"]
    # A panel left on its retired grid board, as the store can still hold one.
    app.state.ctx.panels.update("kitchen", {"dashboard_id": "kitchen"})
    with without_session(ready) as anon, anon.websocket_connect(
        f"/ws/panel?dashboard_id=kitchen&token={token}"
    ) as ws:
        ws.receive_json()
        ws.receive_json()
        bare = call_service(
            ws, domain="lock", service="unlock", target={"entity_id": "lock.front_door"}
        )
        opened = call_service(
            ws, domain="lock", service="unlock", target={"entity_id": "lock.front_door"},
            pin=PIN,
        )
    assert bare["code"] == "pin_required"
    assert opened["success"] is True, opened
    assert [call.service for call in ha.service_calls] == ["unlock"]


# --- each adult's own PIN (#239) ---------------------------------------------


def _signed_in_as(raw, ctx, user_id: str, *, person: str | None) -> dict:
    from homeframe.auth.csrf import CSRF_HEADER_NAME

    ctx.users.create(user_id, user_id.title(), "a-sufficiently-long-password", "viewer",
                     person_entity_id=person)
    response = raw.post("/api/auth/login", json={
        "username": user_id, "password": "a-sufficiently-long-password"})
    assert response.status_code == 200, response.text
    return {CSRF_HEADER_NAME: response.json()["csrf_token"]}


@pytest.mark.adversarial
def test_two_people_cannot_choose_the_same_pin(admin_client: AdminClient, app) -> None:
    """A wall knows who typed a PIN only while each PIN is one account's, so
    the second person to pick it is refused, told nothing about whose it is,
    and keeps no PIN."""
    ctx = app.state.ctx
    assert admin_client.put("/api/auth/pin", json={"pin": PIN}).status_code == 200
    with without_session(admin_client) as raw:
        headers = _signed_in_as(raw, ctx, "jo", person="person.jo")
        taken = raw.put("/api/auth/pin", json={"pin": PIN}, headers=headers)
        assert taken.status_code == 422
        assert "already uses that PIN" in taken.json()["detail"]
        assert "admin" not in taken.text.lower() and PIN not in taken.text
        assert raw.get("/api/auth/pin").json() == {"pin_set": False, "household_pin": False}
        # Another PIN is fine, and replacing your own with itself is too.
        assert raw.put("/api/auth/pin", json={"pin": "1357"},
                       headers=headers).status_code == 200
        assert raw.put("/api/auth/pin", json={"pin": "1357"},
                       headers=headers).status_code == 200
    # The admin's PIN is untouched; the refusal is in the trail, the PIN is not.
    assert ctx.users.verify_pin(ctx.users.get("admin"), PIN)
    assert ctx.users.verify_pin(ctx.users.get("jo"), "1357")
    trail = [e for e in ctx.audit.tail(200) if e["action"] == "pin.taken"]
    assert [e["actor"] for e in trail] == ["jo"]
    assert PIN not in str(ctx.audit.tail(200))


@pytest.mark.adversarial
def test_asking_whether_pins_are_taken_runs_out(admin_client: AdminClient, app) -> None:
    """Each "taken" says some account has that PIN: a few a day per account,
    so a child's phone cannot walk the four-digit space for a grown-up's."""
    from homeframe.auth.router import PIN_TAKEN_LIMITER

    ctx = app.state.ctx
    admin_client.put("/api/auth/pin", json={"pin": PIN})
    with without_session(admin_client) as raw:
        headers = _signed_in_as(raw, ctx, "kit", person="person.kit")
        codes = [raw.put("/api/auth/pin", json={"pin": PIN}, headers=headers).status_code
                 for _ in range(PIN_TAKEN_LIMITER._max_events + 1)]
        # Locked out now, even for a PIN nobody has.
        fresh = raw.put("/api/auth/pin", json={"pin": "8642"}, headers=headers)
    assert codes == [422] * PIN_TAKEN_LIMITER._max_events + [429]
    assert fresh.status_code == 429
    assert ctx.users.get("kit").pin_hash is None
    PIN_TAKEN_LIMITER.reset("pin-taken:kit")


def test_the_store_refuses_a_shared_pin_whoever_calls_it(
    admin_client: AdminClient, app
) -> None:
    from homeframe.auth.users import PinTaken

    users = app.state.ctx.users
    alex = users.create("alex", "Alex", "a-sufficiently-long-password", "viewer")
    sam = users.create("sam", "Sam", "a-sufficiently-long-password", "viewer")
    users.set_pin(alex, "97531")
    with pytest.raises(PinTaken):
        users.set_pin(sam, "97531")
    assert users.get("sam").pin_hash is None
