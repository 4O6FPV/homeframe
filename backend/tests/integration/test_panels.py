"""Panel registry and device tokens — FR-SEC-2, FR-P-6, FR-SEC-7 (audit)."""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.boards import lights, window_board
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha
from tests.doubles.recording_log import RecordingLog


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


def board(dashboard_id: str = "kitchen") -> dict:
    return window_board(dashboard_id, name="Kitchen", tiles=lights("light.kitchen_main"))


@pytest.fixture
def provisioned(admin_client: AdminClient) -> tuple[AdminClient, str, str]:
    """A published dashboard and a panel with a token."""
    admin_client.put("/api/dashboards/kitchen", json=board())
    admin_client.post("/api/dashboards/kitchen/publish")
    created = admin_client.post(
        "/api/panels",
        json={"id": "kitchen-panel", "name": "Kitchen Panel", "dashboard_id": "kitchen"},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    return admin_client, body["token"], body["kiosk_url"]


# --- provisioning ----------------------------------------------------------


def test_creating_a_panel_returns_a_token_once(admin_client: AdminClient) -> None:
    response = admin_client.post("/api/panels", json={"id": "hall", "name": "Hallway"})
    assert response.status_code == 201
    body = response.json()

    assert body["token"]
    assert body["panel"]["has_token"] is True
    assert "cannot be retrieved" in body["note"]

    # And it is never readable again.
    fetched = admin_client.get("/api/panels/hall").json()
    assert "token" not in fetched
    assert fetched["has_token"] is True


def test_kiosk_url_lets_the_server_decide_the_dashboard(provisioned) -> None:
    """It points at `/panel`, not at a named dashboard.

    This test used to assert `/dashboards/kitchen`, and the change is deliberate.
    Naming the board in the kiosk URL writes a decision onto the device: an admin
    reassignment switches a running panel live, but the URL the browser boots to
    lives in `~/.xinitrc` or a unit file, so a reboot returns it to whatever was
    provisioned. The property this test was really protecting — that a kiosk
    reaches its assigned dashboard — is now protected by following the redirect,
    which is what `test_panel_route.py` does.
    """
    admin, token, kiosk_url = provisioned
    assert "/panel" in kiosk_url
    assert "/dashboards/" not in kiosk_url
    assert token in kiosk_url

    # And it still arrives at the right board, which is the point.
    landed = admin.raw.get("/panel", headers={"X-Panel-Token": token},
                           follow_redirects=False)
    assert landed.headers["location"].startswith("/dashboards/kitchen")


def test_panels_are_listed_with_online_state(provisioned) -> None:
    admin, _token, _url = provisioned
    panels = admin.get("/api/panels").json()["panels"]
    assert len(panels) == 1
    assert panels[0]["id"] == "kitchen-panel"
    # Never seen, so offline.
    assert panels[0]["online"] is False


@pytest.mark.adversarial
def test_token_hash_is_never_exposed(provisioned) -> None:
    admin, token, _url = provisioned
    for response in (admin.get("/api/panels"), admin.get("/api/panels/kitchen-panel")):
        assert token not in response.text
        assert "token_hash" not in response.text


@pytest.mark.adversarial
def test_duplicate_panel_id_refused(admin_client: AdminClient) -> None:
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hallway"})
    second = admin_client.post("/api/panels", json={"id": "hall", "name": "Other"})
    assert second.status_code == 409


# --- FR-SEC-2: the runtime requires a token --------------------------------


def test_runtime_accepts_a_device_token(provisioned, app) -> None:
    from homeframe.api.runtime import runtime_available

    if not runtime_available(app.state.ctx.settings):
        pytest.skip("runtime bundle not built")

    admin, token, _url = provisioned
    with without_session(admin) as panel:
        response = panel.get(
            "/dashboards/kitchen", params={"token": token}, follow_redirects=False
        )
        # The token moves out of the URL into a cookie on first load, and the
        # browser is sent straight back to the bare address (security-7).
        assert response.status_code == 303
        assert response.headers["location"] == "/dashboards/kitchen"
        assert "hadash_panel" in response.cookies
        assert panel.get("/dashboards/kitchen").status_code == 200


@pytest.mark.adversarial
def test_runtime_denies_a_missing_or_wrong_token(provisioned) -> None:
    admin, _token, _url = provisioned
    with without_session(admin) as anon:
        assert anon.get("/dashboards/kitchen").status_code == 401
        assert (
            anon.get("/dashboards/kitchen", params={"token": "not-a-real-token"}).status_code
            == 401
        )


@pytest.mark.adversarial
def test_revoking_a_token_denies_the_panel_immediately(provisioned) -> None:
    admin, token, _url = provisioned
    admin.delete("/api/panels/kitchen-panel/token")

    with without_session(admin) as panel:
        assert panel.get("/dashboards/kitchen", params={"token": token}).status_code == 401


@pytest.mark.adversarial
def test_rotating_a_token_invalidates_the_previous_one(provisioned) -> None:
    admin, old_token, _url = provisioned
    new_token = admin.post("/api/panels/kitchen-panel/token").json()["token"]
    assert new_token != old_token

    with without_session(admin) as panel:
        assert panel.get("/dashboards/kitchen", params={"token": old_token}).status_code == 401


# --- FR-SEC-2 / security-4: the token check is a digest compare -----------


@pytest.mark.adversarial
def test_authenticate_compares_digests_not_argon2(provisioned, app, monkeypatch) -> None:
    """A device token is 32 random bytes; it needs no KDF. The Argon2 verify
    was a 44 ms / 64 MiB lever reachable by anyone who could reach the port."""
    admin, token, _url = provisioned
    ctx = app.state.ctx
    assert ctx.panels.get("kitchen-panel").token_hash.startswith("sha256$")

    def never(*_args, **_kwargs):
        raise AssertionError("Argon2 ran")

    monkeypatch.setattr("homeframe.storage.panels.verify_password", never)
    assert ctx.panels.authenticate("junk") is None
    assert ctx.panels.authenticate(token).id == "kitchen-panel"


def test_a_legacy_argon2_token_is_upgraded_on_first_use(app, admin_client, monkeypatch) -> None:
    """The three Pis and the tablet hold Argon2-hashed tokens today, and
    rotating them means re-provisioning each device. So the record migrates
    itself on the next successful verify — the same upgrade-on-success the
    user store does with `needs_rehash`."""
    from homeframe.auth.passwords import hash_password
    from homeframe.models.panel import Panel

    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.storage.panels.log", recorder)
    ctx = app.state.ctx
    token = "a-legacy-device-token-of-reasonable-length"  # noqa: S105 - test fixture
    ctx.panels.save(Panel(id="desk", name="Desk", token_hash=hash_password(token)))
    assert ctx.panels.legacy_token_panels() == ["desk"]

    calls: list[str] = []
    real_verify = __import__(
        "homeframe.auth.passwords", fromlist=["verify_password"]
    ).verify_password

    def counting(stored, presented):
        calls.append(stored)
        return real_verify(stored, presented)

    monkeypatch.setattr("homeframe.storage.panels.verify_password", counting)

    assert ctx.panels.authenticate(token).id == "desk"
    assert len(calls) == 1
    assert ctx.panels.get("desk").token_hash.startswith("sha256$")
    assert recorder.events("panel_token_hash_upgraded") == [{"panel_id": "desk"}]
    assert ctx.panels.legacy_token_panels() == []

    # The second time round, with the success cache emptied so the record
    # itself answers: no Argon2 at all.
    ctx.panels._token_cache.clear()  # noqa: SLF001
    assert ctx.panels.authenticate(token).id == "desk"
    assert len(calls) == 1


def test_a_stale_cookie_and_the_same_junk_header_are_tried_once(
    provisioned, app, monkeypatch
) -> None:
    """Three sources, de-duplicated: a stale cookie that repeats the header
    used to cost a second full scan for the same string."""
    admin, _token, _url = provisioned
    ctx = app.state.ctx
    calls: list[str] = []
    real = ctx.panels.authenticate

    def counting(token, **kwargs):
        calls.append(token)
        return real(token, **kwargs)

    monkeypatch.setattr(ctx.panels, "authenticate", counting)
    with without_session(admin) as anon:
        anon.cookies.set("hadash_panel", "junk")
        response = anon.get("/api/agent/config", headers={"X-Panel-Token": "junk"})
    assert response.status_code == 401
    assert calls == ["junk"]


@pytest.mark.adversarial
def test_the_legacy_pass_is_rate_limited_per_ip(app, admin_client, monkeypatch) -> None:
    """Until every device has checked in once, an unknown token still has to
    be tried against the remaining Argon2 hashes. That residual pass is
    bounded per client, so a junk storm cannot buy unbounded KDF work."""
    from homeframe.auth.passwords import hash_password
    from homeframe.models.panel import Panel

    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.panels.auth.log", recorder)
    ctx = app.state.ctx
    legacy_hash = hash_password("a-legacy-token-still-out-there")
    ctx.panels.save(Panel(id="bedroom", name="Bedroom", token_hash=legacy_hash))
    calls: list[str] = []

    def counting(stored, presented):
        calls.append(stored)
        return False

    monkeypatch.setattr("homeframe.storage.panels.verify_password", counting)
    with without_session(admin_client) as anon:
        statuses = [
            anon.get("/api/agent/config", headers={"X-Panel-Token": f"junk-{i}"}).status_code
            for i in range(21)
        ]
    assert statuses == [401] * 21
    assert len(calls) <= 20
    assert recorder.count("panel_auth_legacy_rate_limited") >= 1


# --- FR-P-6: heartbeat and reassignment ------------------------------------


def test_the_browser_heartbeat_is_the_browsers_subject_not_the_panels(provisioned, app) -> None:
    """A page saying hello proves a browser holds the token, nothing more.

    This endpoint used to write the same `last_seen` the agent's report
    writes, and that merged timestamp is how a dead panel stayed green: the
    bedroom Pi was off the network for five days while a browser somewhere
    kept heartbeating, and the admin pill never blinked. Now the browser's
    hello is recorded under its own name, and `online` waits for the keeper.
    """
    admin, token, _url = provisioned

    with without_session(admin) as panel:
        response = panel.post(
            "/api/panels/kitchen-panel/heartbeat",
            json={"memory_mb": 220.5, "fps": 58.2, "screen_state": "on"},
            headers={"X-Panel-Token": token},
        )
        assert response.status_code == 200
        assert response.json()["dashboard_id"] == "kitchen"

    listed = admin.get("/api/panels").json()["panels"][0]
    # The browser was seen — under the browser's timestamp.
    assert listed["browser_last_seen"] is not None
    assert listed["screen_state"] == "on"
    # But no agent has reported, so the panel is not online and the agent's
    # health record is untouched: a page's numbers under `reported_at` would
    # present themselves as the machine's testimony.
    assert listed["online"] is False
    assert listed["agent_last_seen"] is None
    assert listed["health"]["memory_mb"] is None


def test_the_agents_report_is_what_makes_a_panel_online(provisioned, app) -> None:
    admin, token, _url = provisioned

    with without_session(admin) as agent:
        response = agent.post(
            "/api/agent/report",
            json={"memory_mb": 220.5, "fps": 58.2},
            headers={"X-Panel-Token": token},
        )
        assert response.status_code == 200

    listed = admin.get("/api/panels").json()["panels"][0]
    assert listed["online"] is True
    assert listed["agent_last_seen"] is not None
    assert listed["health"]["memory_mb"] == 220.5
    assert listed["health"]["fps"] == 58.2


def test_a_surviving_browser_cannot_keep_a_dead_panel_looking_alive(provisioned, app) -> None:
    """The exact shape of the week-long blind spot, as a regression test.

    The kitchen's kiosk browser outlived its agent by three days; the
    bedroom's outlived the whole machine by five. As long as anything with
    the token kept heartbeating, `last_seen` stayed minutes old and the
    admin showed the panel online. The keeper's silence must win.
    """
    admin, token, _url = provisioned
    ctx = app.state.ctx

    # The agent reported once, eight minutes ago, then died.
    ctx.panels.record_heartbeat("kitchen-panel", source="agent")
    panel = ctx.panels.get("kitchen-panel")
    from datetime import UTC, datetime, timedelta

    stale = (datetime.now(UTC) - timedelta(minutes=8)).isoformat()
    ctx.panels.save(panel.model_copy(update={"last_seen": stale, "agent_last_seen": stale}))

    # The browser is still cheerfully heartbeating.
    with without_session(admin) as browser:
        assert browser.post(
            "/api/panels/kitchen-panel/heartbeat",
            json={"screen_state": "on"},
            headers={"X-Panel-Token": token},
        ).status_code == 200

    listed = admin.get("/api/panels").json()["panels"][0]
    assert listed["online"] is False, "a browser hello must not revive a dead panel"
    assert listed["browser_last_seen"] is not None


def test_remote_reassignment_without_touching_the_panel(provisioned, admin_client) -> None:
    admin, _token, _url = provisioned
    admin.put("/api/dashboards/bedroom", json={**board("bedroom"), "name": "Bedroom"})
    # Published, because assignment now requires it: the reassign directive
    # navigates the panel's browser immediately, and a draft answers with a
    # closed socket — a blank wall chosen from a dropdown.
    admin.post("/api/dashboards/bedroom/publish")

    response = admin.patch(
        "/api/panels/kitchen-panel", json={"dashboard_id": "bedroom"}
    )
    assert response.status_code == 200
    assert response.json()["dashboard_id"] == "bedroom"


@pytest.mark.adversarial
def test_reassignment_to_an_unknown_dashboard_refused(provisioned) -> None:
    admin, _token, _url = provisioned
    response = admin.patch("/api/panels/kitchen-panel", json={"dashboard_id": "ghost"})
    assert response.status_code == 422


@pytest.mark.adversarial
def test_a_panel_cannot_heartbeat_for_another_panel(provisioned) -> None:
    """One compromised panel must not be able to forge another's health."""
    admin, token, _url = provisioned
    admin.post("/api/panels", json={"id": "other", "name": "Other"})

    with without_session(admin) as panel:
        response = panel.post(
            "/api/panels/other/heartbeat",
            json={"fps": 1.0},
            headers={"X-Panel-Token": token},
        )
        assert response.status_code == 403


@pytest.mark.adversarial
def test_heartbeat_requires_a_token(provisioned) -> None:
    admin, _token, _url = provisioned
    with without_session(admin) as anon:
        assert anon.post("/api/panels/kitchen-panel/heartbeat", json={}).status_code == 401


@pytest.mark.adversarial
def test_panel_endpoints_require_admin(provisioned) -> None:
    admin, _token, _url = provisioned
    with without_session(admin) as anon:
        assert anon.get("/api/panels").status_code == 401
        assert anon.post("/api/panels", json={"id": "x", "name": "X"}).status_code in (401, 403)
        assert anon.delete("/api/panels/kitchen-panel").status_code in (401, 403)


# --- panel WebSocket with a token ------------------------------------------


def test_panel_websocket_accepts_a_device_token(provisioned, ha: MockHA) -> None:
    admin, token, _url = provisioned
    admin.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})

    with without_session(admin) as panel:
        panel.cookies.set("hadash_panel", token)
        with panel.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello"


def test_directives_reach_a_connected_panel(provisioned, ha: MockHA) -> None:
    """FR-P-6: a reassignment reaches the panel without it polling."""
    admin, token, _url = provisioned
    admin.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    admin.put("/api/dashboards/bedroom", json={**board("bedroom"), "name": "Bedroom"})
    # Published, or the PATCH below 422s under the draft guard and the loop
    # waits forever for a directive that was never pushed — which is exactly how
    # this test froze two suite runs before anyone saw a test name.
    admin.post("/api/dashboards/bedroom/publish")
    saved_cookies = dict(admin.raw.cookies)

    with without_session(admin) as panel:
        panel.cookies.set("hadash_panel", token)
        with panel.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
            ws.receive_json()  # hello
            ws.receive_json()  # states

            # Restore the admin session to perform the reassignment.
            for name, value in saved_cookies.items():
                panel.cookies.set(name, value)
            admin.patch("/api/panels/kitchen-panel", json={"dashboard_id": "bedroom"})

            for _ in range(10):
                message = ws.receive_json()
                if message.get("type") == "reassign":
                    assert message["dashboard_id"] == "bedroom"
                    break
            else:
                pytest.fail("no reassign directive was delivered")


def test_a_page_on_the_wrong_board_is_reassigned_when_it_connects(provisioned, ha: MockHA) -> None:
    """A reassignment sent while the page was reloading reached no socket
    (directives are never queued): the next connection puts it right."""
    admin, token, _url = provisioned
    admin.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    admin.put("/api/dashboards/bedroom", json={**board("bedroom"), "name": "Bedroom"})
    admin.post("/api/dashboards/bedroom/publish")
    # Reassigned with no page connected: the push goes nowhere.
    moved = admin.patch("/api/panels/kitchen-panel", json={"dashboard_id": "bedroom"})
    assert moved.status_code == 200

    with without_session(admin) as panel:
        panel.cookies.set("hadash_panel", token)
        with panel.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
            for _ in range(10):
                message = ws.receive_json()
                if message.get("type") == "reassign":
                    assert message["dashboard_id"] == "bedroom"
                    break
            else:
                pytest.fail("the page on the old board was not sent its new one")


# --- rooms (FR-R-3 groundwork) ---------------------------------------------


def test_rooms_group_panels(provisioned) -> None:
    admin, _token, _url = provisioned
    admin.put(
        "/api/rooms/kitchen",
        json={
            "id": "kitchen",
            "name": "Kitchen",
            "occupancy_sources": ["binary_sensor.kitchen_motion"],
        },
    )
    admin.patch("/api/panels/kitchen-panel", json={"room_id": "kitchen"})

    rooms = admin.get("/api/rooms").json()["rooms"]
    assert rooms[0]["occupancy_sources"] == ["binary_sensor.kitchen_motion"]
    assert admin.get("/api/panels").json()["panels"][0]["room_id"] == "kitchen"


# --- audit (FR-SEC-7) ------------------------------------------------------


def test_admin_actions_are_audited(provisioned, app) -> None:
    entries = app.state.ctx.audit.tail(20)
    actions = [entry["action"] for entry in entries]
    assert "panel.create" in actions

    created = next(entry for entry in entries if entry["action"] == "panel.create")
    assert created["actor"] == "admin"
    assert created["target"] == "kitchen-panel"
    assert created["at"]


@pytest.mark.adversarial
def test_audit_never_records_a_token(provisioned, app) -> None:
    admin, token, _url = provisioned
    admin.post("/api/panels/kitchen-panel/token")

    raw = (app.state.ctx.settings.data_dir / "audit.jsonl").read_text()
    assert token not in raw
    # The rotation itself is recorded — just not its value.
    assert "panel.token.rotate" in raw


# --- on-screen keyboard relay (FR-P-1) --------------------------------------


def test_a_panel_can_relay_a_keystroke_to_its_own_agent(provisioned, app) -> None:
    """A panel cannot type into a cross-origin iframe; its agent can.

    The route the keys take is panel → backend → that panel's agent, and this
    asserts the middle hop puts the right directive on the right panel's bus.
    """
    admin, token, _url = provisioned
    received: list[dict] = []
    app.state.ctx.directives.subscribe("kitchen-panel", received.append)

    with without_session(admin) as panel:
        response = panel.post(
            "/api/panels/keyboard",
            json={"text": "chicken"},
            headers={"X-Panel-Token": token},
        )

    assert response.status_code == 200
    assert response.json() == {"ok": True, "delivered": 1}
    assert received == [{"type": "kiosk_type", "text": "chicken", "key": None}]


def test_a_named_key_is_relayed_as_a_key_not_as_text(provisioned, app) -> None:
    admin, token, _url = provisioned
    received: list[dict] = []
    app.state.ctx.directives.subscribe("kitchen-panel", received.append)

    with without_session(admin) as panel:
        panel.post(
            "/api/panels/keyboard",
            json={"key": "Enter"},
            headers={"X-Panel-Token": token},
        )

    # Enter has to arrive as a key event or the page's handlers never see it,
    # and a search box that ignores Enter does not search.
    assert received == [{"type": "kiosk_type", "text": None, "key": "Enter"}]


def test_the_keyboard_reports_when_no_agent_is_listening(provisioned) -> None:
    admin, token, _url = provisioned

    with without_session(admin) as panel:
        response = panel.post(
            "/api/panels/keyboard",
            json={"text": "x"},
            headers={"X-Panel-Token": token},
        )

    # Honest rather than silently successful: the panel can tell the user that
    # nothing is listening instead of letting them type into a void.
    assert response.status_code == 200
    assert response.json() == {"ok": False, "delivered": 0}


@pytest.mark.adversarial
def test_the_keyboard_relay_requires_a_device_token(provisioned) -> None:
    admin, _token, _url = provisioned
    with without_session(admin) as anon:
        assert anon.post("/api/panels/keyboard", json={"text": "x"}).status_code == 401


@pytest.mark.adversarial
def test_only_allowlisted_keys_are_relayed(provisioned, app) -> None:
    """This ends in synthetic input to a live browser session.

    "Whatever the panel sent" is not something to forward to that, so the set
    is closed at the door rather than at the agent — and checked at both.
    """
    admin, token, _url = provisioned
    received: list[dict] = []
    app.state.ctx.directives.subscribe("kitchen-panel", received.append)

    with without_session(admin) as panel:
        for key in ("F1", "Meta", "', 'x'); DROP", "a" * 64):
            response = panel.post(
                "/api/panels/keyboard",
                json={"key": key},
                headers={"X-Panel-Token": token},
            )
            assert response.status_code == 422, key

    assert received == []


@pytest.mark.adversarial
def test_an_empty_keystroke_is_refused(provisioned) -> None:
    admin, token, _url = provisioned
    with without_session(admin) as panel:
        response = panel.post(
            "/api/panels/keyboard", json={}, headers={"X-Panel-Token": token}
        )
    assert response.status_code == 422


@pytest.mark.adversarial
def test_a_panel_cannot_type_into_another_panel(provisioned, app) -> None:
    """There is no target in the path, and that is the point.

    One compromised panel must not be able to type into the one in the bedroom,
    so the destination is derived from the token rather than from the request.
    """
    admin, token, _url = provisioned
    admin.post("/api/panels", json={"id": "bedroom", "name": "Bedroom"})

    bedroom: list[dict] = []
    kitchen: list[dict] = []
    app.state.ctx.directives.subscribe("bedroom", bedroom.append)
    app.state.ctx.directives.subscribe("kitchen-panel", kitchen.append)

    with without_session(admin) as panel:
        panel.post(
            "/api/panels/keyboard",
            json={"text": "hello", "panel_id": "bedroom"},
            headers={"X-Panel-Token": token},
        )

    assert bedroom == []
    assert len(kitchen) == 1


@pytest.mark.adversarial
def test_a_revoked_token_can_no_longer_type(provisioned) -> None:
    admin, token, _url = provisioned
    admin.delete("/api/panels/kitchen-panel/token")

    with without_session(admin) as panel:
        response = panel.post(
            "/api/panels/keyboard",
            json={"text": "x"},
            headers={"X-Panel-Token": token},
        )
    assert response.status_code == 401


def test_an_unpublished_dashboard_cannot_be_assigned(admin_client) -> None:
    """The reassign directive navigates the browser immediately, and an
    unpublished board answers with a closed socket — so accepting a draft here
    turns a dropdown choice into a blank screen on a wall."""
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hall"})
    admin_client.put("/api/dashboards/draft-board", json=window_board("draft-board", name="Draft"))

    refused = admin_client.patch("/api/panels/hall", json={"dashboard_id": "draft-board"})
    assert refused.status_code == 422
    assert "publish" in refused.json()["detail"].lower()

    admin_client.post("/api/dashboards/draft-board/publish")
    accepted = admin_client.patch("/api/panels/hall", json={"dashboard_id": "draft-board"})
    assert accepted.json()["dashboard_id"] == "draft-board"
