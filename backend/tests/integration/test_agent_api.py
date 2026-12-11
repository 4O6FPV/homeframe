"""The agent's server contract — FR-P-1..6, FR-SEC-2.

This is the surface a Raspberry Pi on the LAN talks to, authenticated by a
single per-panel token. Everything here is either "the agent can do its job" or
"a stolen token can do no more than that panel could".
"""

from __future__ import annotations

from datetime import UTC

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board
from tests.doubles.recording_log import RecordingLog


@pytest.fixture
def provisioned(admin_client: AdminClient) -> tuple[AdminClient, str]:
    """A registered panel with a device token, as the installer would leave it."""
    admin_client.post(
        "/api/panels",
        json={
            "id": "kitchen",
            "name": "Kitchen Panel",
            "room_id": "kitchen",
            # The idle timer and look come from the wall's screensaver.
            "screen": {"wake_on": ["binary_sensor.kitchen_presence_occupancy"]},
        },
    )
    token = admin_client.post("/api/panels/kitchen/token").json()["token"]
    return admin_client, token


def agent(client: AdminClient, token: str):
    """A bare client carrying only the device token — no admin session."""
    return without_session(client), {"X-Panel-Token": token}


# --- /api/agent/config ------------------------------------------------------


def test_config_gives_the_agent_everything_it_needs(provisioned) -> None:
    """Two values in the agent's file; the rest arrives here. This is what makes
    deploying a second panel identical to deploying the first."""
    client, token = provisioned
    with without_session(client) as anon:
        body = anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()

    assert body["panel"]["id"] == "kitchen"
    assert (
        body["screen"]["idle_seconds"]
        == client.get("/api/panels/kitchen").json()["screen"]["idle_seconds"]
        > 0
    )
    assert body["screen"]["wake_on"] == ["binary_sensor.kitchen_presence_occupancy"]
    assert body["heartbeat_seconds"] > 0
    assert body["api_version"] >= 1


def test_config_reflects_the_assigned_dashboard(provisioned) -> None:
    client, token = provisioned
    client.put("/api/dashboards/kitchen-board", json=window_board("kitchen-board", name="Kitchen"))
    # Unpublished boards cannot be assigned — the panel would show a blank
    # screen — so publish first, the same as the admin flow does.
    client.post("/api/dashboards/kitchen-board/publish")
    client.patch("/api/panels/kitchen", json={"dashboard_id": "kitchen-board"})

    with without_session(client) as anon:
        body = anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()
    assert body["panel"]["dashboard_id"] == "kitchen-board"
    # The boot URL no longer names a board. It used to, and that made an admin
    # reassignment last only until the panel rebooted: the browser went back to
    # whatever path was baked into its launcher. `/panel` asks the server on every
    # launch, so the assignment is the server's to know. ENDPOINT-CONTRACT.md.
    assert body["kiosk_path"] == "/panel"
    # Still served, for an agent too old to know about `/panel`.
    assert body["dashboard_path"] == "/dashboards/kitchen-board"


def test_the_kiosk_path_carries_no_credential(provisioned) -> None:
    """The agent already holds the token and injects it. A URL with the token
    baked in ends up in a systemd unit, a log line, and over someone's
    shoulder."""
    client, token = provisioned
    with without_session(client) as anon:
        body = anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()
    assert token not in str(body)


def test_an_unassigned_panel_gets_a_null_path_rather_than_a_broken_one(provisioned) -> None:
    client, token = provisioned
    with without_session(client) as anon:
        body = anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()
    # The legacy key is the one that can be broken, because it is the one that
    # names a board: `/dashboards/None` is a 404 an agent would sit on forever.
    assert body["dashboard_path"] is None
    # `/panel` is always right to boot to, even with nothing assigned — it answers
    # with a 409 saying so, which is a diagnosis rather than a blank screen.
    assert body["kiosk_path"] == "/panel"


# --- /api/agent/report ------------------------------------------------------


def test_report_records_the_heartbeat_and_returns_the_assignment(provisioned) -> None:
    client, token = provisioned
    with without_session(client) as anon:
        body = anon.post(
            "/api/agent/report",
            json={"screen_state": "off", "brightness": 40, "mechanism": "dpms"},
            headers={"X-Panel-Token": token},
        ).json()
    assert body["ok"] is True
    assert "screen" in body, "the policy comes back so a change lands without a socket"

    panel = client.get("/api/panels/kitchen").json()
    assert panel["last_seen"] is not None
    assert panel["screen_state"] == "off"


def test_a_reassignment_arrives_in_the_report_reply(provisioned) -> None:
    """So a panel that was offline when the directive went out still follows."""
    client, token = provisioned
    client.put("/api/dashboards/guest", json=window_board("guest", name="Guest"))
    client.post("/api/dashboards/guest/publish")
    client.patch("/api/panels/kitchen", json={"dashboard_id": "guest"})

    with without_session(client) as anon:
        body = anon.post("/api/agent/report", json={},
                         headers={"X-Panel-Token": token}).json()
    assert body["dashboard_id"] == "guest"
    assert body["dashboard_path"] == "/dashboards/guest"


def test_a_reported_touch_feeds_the_servers_idle_timer(provisioned, app) -> None:
    """Otherwise the server's idea of "someone is here" drifts from the
    panel's, and the two disagree about when to blank."""
    client, token = provisioned
    before = app.state.ctx.screens._last_activity.get("kitchen")  # noqa: SLF001
    with without_session(client) as anon:
        anon.post("/api/agent/report", json={"touched": True},
                  headers={"X-Panel-Token": token})
    after = app.state.ctx.screens._last_activity.get("kitchen")  # noqa: SLF001
    assert after is not None and after != before


# --- FR-SEC-2: what a stolen token can do -----------------------------------


@pytest.mark.adversarial
def test_no_token_is_refused(provisioned) -> None:
    client, _token = provisioned
    with without_session(client) as anon:
        assert anon.get("/api/agent/config").status_code == 401
        assert anon.post("/api/agent/report", json={}).status_code == 401


@pytest.mark.adversarial
def test_a_wrong_token_is_refused(provisioned) -> None:
    client, _token = provisioned
    with without_session(client) as anon:
        response = anon.get("/api/agent/config",
                            headers={"X-Panel-Token": "not-a-real-token"})
        assert response.status_code == 401


@pytest.mark.adversarial
def test_a_revoked_token_stops_working_immediately(provisioned) -> None:
    """The admin revoking a panel is the whole point of per-panel tokens."""
    client, token = provisioned
    client.delete("/api/panels/kitchen/token")
    with without_session(client) as anon:
        assert anon.get("/api/agent/config",
                        headers={"X-Panel-Token": token}).status_code == 401


@pytest.mark.adversarial
def test_a_rotated_token_invalidates_the_old_one(provisioned) -> None:
    client, old = provisioned
    new = client.post("/api/panels/kitchen/token").json()["token"]
    assert new != old
    with without_session(client) as anon:
        assert anon.get("/api/agent/config",
                        headers={"X-Panel-Token": old}).status_code == 401
        assert anon.get("/api/agent/config",
                        headers={"X-Panel-Token": new}).status_code == 200


@pytest.mark.adversarial
def test_one_panels_token_cannot_read_another_panels_config(admin_client) -> None:
    """There is no panel id in the request at all — the config is keyed off the
    token — so this is a property of the design rather than a check that could
    be forgotten. Asserted anyway, because the design could change."""
    admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"})
    admin_client.post("/api/panels", json={"id": "bedroom", "name": "Bedroom"})
    kitchen_token = admin_client.post("/api/panels/kitchen/token").json()["token"]

    with without_session(admin_client) as anon:
        body = anon.get("/api/agent/config",
                        headers={"X-Panel-Token": kitchen_token}).json()
    assert body["panel"]["id"] == "kitchen"


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "payload",
    [
        {"brightness": 500},
        {"brightness": -1},
        {"screen_state": "x" * 100},
        {"memory_mb": -5},
        {"fps": -1},
        {"agent_version": "v" * 200},
    ],
)
def test_a_malformed_report_is_rejected_not_stored(provisioned, payload) -> None:
    """A panel is a device on the LAN; its reports are input, not truth."""
    client, token = provisioned
    with without_session(client) as anon:
        response = anon.post("/api/agent/report", json=payload,
                             headers={"X-Panel-Token": token})
    assert response.status_code == 422, payload


@pytest.mark.adversarial
def test_an_admin_session_alone_is_not_an_agent(provisioned) -> None:
    """The agent endpoints take a device token specifically. An admin cookie
    reaching them would mean a stolen browser session could impersonate a
    panel's telemetry."""
    client, _token = provisioned
    response = client.get("/api/agent/config")
    assert response.status_code in (200, 401)
    if response.status_code == 200:
        # Only acceptable if the admin session resolved to a real panel, which
        # it must not — there is no panel behind a browser login.
        pytest.fail("an admin session was accepted as a panel identity")


# --- the directive socket ---------------------------------------------------


def test_the_agent_socket_needs_a_token(provisioned) -> None:
    client, _token = provisioned
    with without_session(client) as anon, pytest.raises(Exception):  # noqa: B017, PT011
        with anon.websocket_connect("/api/agent/ws"):
            pass


def test_a_directive_reaches_the_connected_agent(provisioned, app) -> None:
    client, token = provisioned
    with without_session(client) as anon:
        with anon.websocket_connect(f"/api/agent/ws?token={token}") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello"
            assert hello["panel_id"] == "kitchen"

            app.state.ctx.directives.screen_power("kitchen", False)
            directive = ws.receive_json()
            assert directive == {"type": "screen_power", "on": False}


def test_the_socket_marks_the_panel_available_in_mqtt(provisioned, app) -> None:
    """Availability is the panel's liveness, not the broker's socket."""
    from tests.integration.test_mqtt_bridge import FakeTransport

    client, token = provisioned
    transport = FakeTransport()
    app.state.ctx.mqtt.attach(transport)

    with without_session(client) as anon:
        with anon.websocket_connect(f"/api/agent/ws?token={token}") as ws:
            ws.receive_json()

    assert transport.last("hadash/kitchen/availability") == "online"


@pytest.mark.adversarial
def test_a_flood_of_directives_does_not_grow_without_bound(provisioned, app) -> None:
    """A panel that stops reading must not become an unbounded queue in the
    server. The newest screen command is the truth; replaying a backlog would
    flicker the panel through every state it missed."""
    client, token = provisioned
    with without_session(client) as anon:
        with anon.websocket_connect(f"/api/agent/ws?token={token}") as ws:
            ws.receive_json()
            for index in range(500):
                app.state.ctx.directives.brightness("kitchen", (index % 100) + 1)
            # Still responsive, and still delivering.
            app.state.ctx.directives.screen_power("kitchen", True)
            seen = [ws.receive_json() for _ in range(5)]
            assert all("type" in message for message in seen)


def test_a_closed_agent_socket_is_unsubscribed_promptly(provisioned, app) -> None:
    """The zombie-session failure, from the desk: the handler never read its
    socket, so a dead agent stayed subscribed — counted as delivered-to by the
    bus — until the next directive's write happened to fail, hours later, with
    `agent_disconnected` stamped at flush time rather than death time. A close
    must be noticed at close time."""
    import time

    client, token = provisioned
    ctx = app.state.ctx
    with without_session(client) as anon:
        with anon.websocket_connect(f"/api/agent/ws?token={token}") as ws:
            ws.receive_json()
            assert ctx.directives.has_agent("kitchen") is True

    for _ in range(150):
        if not ctx.directives.has_agent("kitchen"):
            break
        time.sleep(0.02)
    assert ctx.directives.has_agent("kitchen") is False


def test_a_quiet_socket_carries_pings_so_a_dead_agent_cannot_hide(
    provisioned, monkeypatch
) -> None:
    """Writing is the only way this end learns a TCP peer silently died, and
    between directives nothing ever wrote — the desk's agent socket sat as a
    zombie for 14 hours. A quiet queue now yields pings, bounding how long a
    dead agent can look connected to about a minute."""
    import homeframe.api.agent as agent_api

    monkeypatch.setattr(agent_api, "AGENT_PING_INTERVAL_SECONDS", 0.05)
    client, token = provisioned
    with without_session(client) as anon:
        with anon.websocket_connect(f"/api/agent/ws?token={token}") as ws:
            assert ws.receive_json()["type"] == "hello"
            assert ws.receive_json()["type"] == "ping"


def test_a_reconnecting_agent_is_told_the_current_screen_target(
    provisioned, app
) -> None:
    """The browser socket has always been re-told on connect; the agent's was
    not. So an agent reconnecting after a transition — the desk's did, daily —
    held its last-heard backlight state until the next change, hours later."""
    client, token = provisioned
    ctx = app.state.ctx
    # A target asserted while only the browser was listening.
    stop = ctx.directives.subscribe("kitchen", lambda _d: None, kind="browser")
    try:
        ctx.screens.force("kitchen", "off")
    finally:
        stop()

    with without_session(client) as anon:
        with anon.websocket_connect(f"/api/agent/ws?token={token}") as ws:
            assert ws.receive_json()["type"] == "hello"
            replayed = [ws.receive_json() for _ in range(2)]

    kinds = {d["type"] for d in replayed}
    assert "screen_power" in kinds
    power = next(d for d in replayed if d["type"] == "screen_power")
    assert power["on"] is False


def test_the_report_reply_carries_the_current_screen_target(provisioned, app) -> None:
    """The same ride `dashboard_id` gets: a screen change pushed while the
    socket was down lands within one heartbeat instead of at the next
    transition."""
    client, token = provisioned
    with without_session(client) as anon:
        body = anon.post("/api/agent/report", json={},
                         headers={"X-Panel-Token": token}).json()
    assert body["screen_target"] is None, "nothing asserted yet means no opinion"

    ctx = app.state.ctx
    stop = ctx.directives.subscribe("kitchen", lambda _d: None)
    try:
        ctx.screens.force("kitchen", "off")
        with without_session(client) as anon:
            body = anon.post("/api/agent/report", json={},
                             headers={"X-Panel-Token": token}).json()
    finally:
        stop()
    assert body["screen_target"] == "off"


# --- entity states must not sit at "unknown" -------------------------------


def test_a_report_publishes_every_entity_state(provisioned, app) -> None:
    """Home Assistant shows an entity as `unknown` until something publishes a
    state for it, so an automation reading the brightness gets None. The agent
    sends these on every heartbeat; there is no reason for them to be blank."""
    from tests.integration.test_mqtt_bridge import FakeTransport

    client, token = provisioned
    transport = FakeTransport()
    app.state.ctx.mqtt.attach(transport)

    with without_session(client) as anon:
        anon.post(
            "/api/agent/report",
            json={"screen_state": "on", "brightness": 65},
            headers={"X-Panel-Token": token},
        )

    assert transport.last("hadash/kitchen/screen/state") == "ON"
    assert transport.last("hadash/kitchen/brightness/state") == "65"


def test_the_screensaver_state_is_distinct_from_the_screen_being_on(
    provisioned, app
) -> None:
    """The backlight is lit but the dashboard is not showing. An automation
    that treats those the same will wake a panel that was never asleep."""
    from tests.integration.test_mqtt_bridge import FakeTransport

    client, token = provisioned
    transport = FakeTransport()
    app.state.ctx.mqtt.attach(transport)

    with without_session(client) as anon:
        anon.post(
            "/api/agent/report",
            json={"screen_state": "screensaver", "brightness": 50},
            headers={"X-Panel-Token": token},
        )

    assert transport.last("hadash/kitchen/screensaver/state") == "ON"
    # The screen itself is still on, because a screensaver is a page state.
    assert transport.last("hadash/kitchen/screen/state") == "ON"


# --- wake health (from the kitchen panel, for real) --------------------------


def test_an_agent_reporting_a_dead_touchscreen_keeps_the_panel_awake(
    provisioned, app
) -> None:
    """The whole chain, because the middle of it is what failed.

    The kitchen touchscreen disconnected and never came back. The agent kept
    retrying and logging it — which was the fix that made it visible — but
    nothing acted on it, so the panel slept on schedule with nothing left that
    could wake it: no evdev event, and no pointer event either, because the
    browser was reading the same dead device. It had to be unplugged.
    """
    from datetime import datetime

    client, token = provisioned
    ctx = app.state.ctx
    ctx.screens._last_activity["kitchen"] = datetime(2020, 1, 1, tzinfo=UTC)
    panel = ctx.panels.get("kitchen")
    panel.screen.idle_seconds = 60
    ctx.panels.save(panel)
    assert ctx.screens.desired_state(ctx.panels.get("kitchen")) != "awake"

    # Two consecutive reports: the first `touch_ok=false` after a reboot is
    # the USB touchscreen still enumerating, and one blip must not light the
    # board (see test_screen_policy's blip test); the second is the fact.
    with without_session(client) as anon:
        for _ in range(2):
            response = anon.post(
                "/api/agent/report",
                json={"screen_state": "on", "touch_ok": False},
                headers={"X-Panel-Token": token},
            )
            assert response.status_code == 200

    # A lit panel is a nuisance; a dark unresponsive one is broken.
    assert ctx.screens.desired_state(ctx.panels.get("kitchen")) == "awake"


def test_an_agent_that_does_not_report_wake_health_is_not_assumed_broken(
    provisioned, app
) -> None:
    # An older agent sends no `touch_ok` at all, and reading that as "cannot be
    # woken" would keep every panel lit forever after an upgrade.
    from datetime import datetime

    client, token = provisioned
    ctx = app.state.ctx
    panel = ctx.panels.get("kitchen")
    panel.screen.idle_seconds = 60
    ctx.panels.save(panel)

    with without_session(client) as anon:
        anon.post(
            "/api/agent/report",
            json={"screen_state": "on"},
            headers={"X-Panel-Token": token},
        )
    ctx.screens._last_activity["kitchen"] = datetime(2020, 1, 1, tzinfo=UTC)
    assert ctx.screens.desired_state(ctx.panels.get("kitchen")) != "awake"


def test_the_reply_says_whether_a_browser_is_attached(provisioned, app) -> None:
    """Only the server can answer this, and the agent's watchdog needs it.

    The agent and Chromium are separate processes on the same Pi and neither
    can see the other's health. The agent's kiosk watchdog used to take its own
    successful report as evidence the browser was alive, which reset the hang
    timer every 30s against a 90s threshold — so on any panel that could reach
    its server the watchdog could never fire at all.
    """
    client, token = provisioned
    with without_session(client) as anon:
        body = anon.post("/api/agent/report", json={},
                         headers={"X-Panel-Token": token}).json()
    # No browser socket open in this test, and the server says so rather than
    # leaving the agent to guess.
    assert body["browser_connected"] is False

    ctx = app.state.ctx
    stop = ctx.directives.subscribe("kitchen", lambda _d: None, kind="browser")
    try:
        with without_session(client) as anon:
            body = anon.post("/api/agent/report", json={},
                             headers={"X-Panel-Token": token}).json()
        assert body["browser_connected"] is True
    finally:
        stop()


def test_an_agent_reporting_no_devtools_is_recorded(provisioned) -> None:
    # A panel with no `--remote-debugging-port` looks completely healthy while
    # navigate, reload and the on-screen keyboard never work. Accepting the
    # field is what lets that be said once rather than failing per feature.
    client, token = provisioned
    with without_session(client) as anon:
        body = anon.post("/api/agent/report", json={"cdp_ok": False},
                         headers={"X-Panel-Token": token})
    assert body.status_code == 200


def test_devtools_warning_fires_once_per_episode(provisioned, monkeypatch) -> None:
    """The bedroom produced 39 `kiosk_devtools_unreachable` lines in a day:
    one per heartbeat of a permanently broken state. Once on the transition
    is the signal; the rest is the same fact repeated."""
    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.api.agent.log", recorder)
    client, token = provisioned

    def report(cdp_ok: bool) -> None:
        with without_session(client) as anon:
            response = anon.post(
                "/api/agent/report", json={"cdp_ok": cdp_ok}, headers={"X-Panel-Token": token}
            )
        assert response.status_code == 200

    report(False)
    report(False)
    assert recorder.count("kiosk_devtools_unreachable") == 1
    report(True)
    report(False)
    assert recorder.count("kiosk_devtools_unreachable") == 2


def test_display_recoveries_warn_only_when_the_count_grows(provisioned, monkeypatch) -> None:
    """The agent reports a running total; the same total on every heartbeat
    is not a new recovery. The total is persisted so the admin can read it
    and so the comparison survives a backend restart."""
    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.api.agent.log", recorder)
    client, token = provisioned

    def report(count: int) -> None:
        with without_session(client) as anon:
            response = anon.post(
                "/api/agent/report",
                json={"display_recoveries": count},
                headers={"X-Panel-Token": token},
            )
        assert response.status_code == 200

    report(3)
    report(3)
    assert recorder.count("display_recovered_by_agent") == 1
    report(4)
    assert recorder.count("display_recovered_by_agent") == 2
    assert recorder.events("display_recovered_by_agent")[-1]["count"] == 4
    health = client.get("/api/panels/kitchen").json()["health"]
    assert health["display_recoveries"] == 4
    # A report that omits it does not blank what is known.
    with without_session(client) as anon:
        anon.post("/api/agent/report", json={}, headers={"X-Panel-Token": token})
    assert client.get("/api/panels/kitchen").json()["health"]["display_recoveries"] == 4


def test_restarts_are_said_once_per_growth(provisioned, monkeypatch) -> None:
    """A screen reports its restart totals on every heartbeat (#134): the
    same totals are the same restarts, and only a total that grew is one
    warning and one Activity entry."""
    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.api.agent.log", recorder)
    client, token = provisioned

    def report(body: dict) -> None:
        with without_session(client) as anon:
            response = anon.post("/api/agent/report", json=body,
                                 headers={"X-Panel-Token": token})
        assert response.status_code == 200

    def restart_events() -> list[dict]:
        events = client.get("/api/panels/kitchen/events").json()["events"]
        return [e for e in events if e["kind"] == "restart"]

    last = {
        "kind": "kiosk", "reason": "the page stopped answering for 95 s", "at": 1_800_000_000,
    }
    report({"restarts": {"kiosk": 2}, "last_restart": last})
    assert recorder.count("screen_restarted_itself") == 1
    line = recorder.events("screen_restarted_itself")[0]
    assert line["kind"] == "kiosk" and line["count"] == 2
    assert line["reason"] == "the page stopped answering for 95 s"
    assert len(restart_events()) == 1
    assert restart_events()[0]["restart"] == "kiosk"

    # The same totals again: the same restarts, nothing new.
    report({"restarts": {"kiosk": 2}, "last_restart": last})
    assert recorder.count("screen_restarted_itself") == 1
    assert len(restart_events()) == 1

    # A report that omits them keeps what is known.
    report({})
    health = client.get("/api/panels/kitchen").json()["health"]
    assert health["restarts"] == {"kiosk": 2}
    assert health["last_restart"]["reason"] == "the page stopped answering for 95 s"

    # One more reboot: one more line, naming the kind that grew.
    report({"restarts": {"kiosk": 2, "reboot": 1},
            "last_restart": {"kind": "reboot", "reason": "glass dark", "at": 1_800_000_100}})
    assert recorder.count("screen_restarted_itself") == 2
    assert recorder.events("screen_restarted_itself")[-1]["kind"] == "reboot"
    assert len(restart_events()) == 2


def test_restart_reports_are_cleaned_never_refused(provisioned) -> None:
    """Unknown kinds dropped, totals clamped, a long reason cut, a junk
    last_restart read as not said: the heartbeat itself always lands."""
    client, token = provisioned
    with without_session(client) as anon:
        response = anon.post(
            "/api/agent/report",
            json={
                "restarts": {"kiosk": 3, "bogus": 9, "wifi": 5_000_000, "app": "x",
                             "agent": True},
                "last_restart": {"kind": "frozen", "reason": "r" * 900, "at": 1_800_000_000},
            },
            headers={"X-Panel-Token": token},
        )
        assert response.status_code == 200
    health = client.get("/api/panels/kitchen").json()["health"]
    assert health["restarts"] == {"kiosk": 3, "wifi": 1_000_000}
    assert len(health["last_restart"]["reason"]) == 200
    assert health["last_restart"]["kind"] == "frozen"

    with without_session(client) as anon:
        response = anon.post(
            "/api/agent/report",
            json={"restarts": "lots", "last_restart": {"kind": "kiosk", "at": "now"}},
            headers={"X-Panel-Token": token},
        )
        assert response.status_code == 200
    health = client.get("/api/panels/kitchen").json()["health"]
    assert health["restarts"] == {"kiosk": 3, "wifi": 1_000_000}
    assert health["last_restart"]["kind"] == "frozen"


@pytest.mark.adversarial
def test_a_junk_token_on_report_never_runs_argon2(provisioned, monkeypatch) -> None:
    """The DoS: every unauthenticated request used to cost an Argon2 verify
    per presented token per panel, on the event loop. With digest hashes an
    unknown token is a hash compare, and the legacy path is never entered
    when no panel is still on an Argon2 hash."""

    def never(*_args, **_kwargs):
        raise AssertionError("Argon2 ran for a junk token")

    monkeypatch.setattr("homeframe.storage.panels.verify_password", never)
    client, _token = provisioned
    with without_session(client) as anon:
        anon.cookies.set("hadash_panel", "junk2")
        response = anon.post(
            "/api/agent/report", json={}, headers={"X-Panel-Token": "junk"}
        )
    assert response.status_code == 401


def test_an_older_agent_that_omits_cdp_ok_is_still_accepted(provisioned) -> None:
    # Absent means unknown, not broken.
    client, token = provisioned
    with without_session(client) as anon:
        assert anon.post("/api/agent/report", json={},
                         headers={"X-Panel-Token": token}).status_code == 200


def test_the_agent_version_is_kept_rather_than_discarded(provisioned) -> None:
    """Reported on every heartbeat since the agent was written, and thrown away.

    So the admin could not tell an install from an upgrade — and those are
    different operations, one of which rewrites the kiosk unit on a working
    panel. It also answers "did that deploy actually land", which otherwise
    needs an SSH session per panel.
    """
    client, token = provisioned
    with without_session(client) as anon:
        anon.post("/api/agent/report", json={"agent_version": "0.2.0", "cdp_ok": True},
                  headers={"X-Panel-Token": token})

    health = client.get("/api/panels/kitchen").json()["health"]
    assert health["agent_version"] == "0.2.0"
    assert health["cdp_ok"] is True


def test_a_tablets_app_version_is_not_held_against_the_pi_agent(
    provisioned, monkeypatch, capsys
) -> None:
    """A tablet reports its Android app's version as `agent_version`; it is
    updated from the tablet APK store, so the Pi agent's version (and its
    "scp the agent over" advice) says nothing about it."""
    from homeframe.api import agent as agent_api

    monkeypatch.setattr(agent_api, "shipped_agent_version", lambda: "0.3.2")
    monkeypatch.setattr(agent_api, "_version_warned", set())
    client, token = provisioned
    capsys.readouterr()

    with without_session(client) as anon:
        anon.post("/api/agent/report", json={"agent_version": "0.3.0", "platform": "android"},
                  headers={"X-Panel-Token": token})
    logged = capsys.readouterr()
    assert "agent_version_stale" not in logged.out + logged.err


def test_a_stale_agent_is_named_once_per_panel_and_version(
    provisioned, monkeypatch, capsys
) -> None:
    """The fleet ran three builds all claiming 0.1.0 and nothing said so. One
    line per panel per reported version: not per heartbeat (a stale agent
    reports every 30 s), and again when the reported version moves but is
    still not the one this server ships."""
    from homeframe.api import agent as agent_api

    monkeypatch.setattr(agent_api, "shipped_agent_version", lambda: "0.2.2")
    monkeypatch.setattr(agent_api, "_version_warned", set())
    client, token = provisioned
    capsys.readouterr()

    with without_session(client) as anon:
        for _ in range(3):
            anon.post("/api/agent/report", json={"agent_version": "0.2.1"},
                      headers={"X-Panel-Token": token})
    logged = capsys.readouterr()
    output = logged.out + logged.err
    assert output.count("agent_version_stale") == 1
    assert "0.2.2" in output and "0.2.1" in output

    with without_session(client) as anon:
        anon.post("/api/agent/report", json={"agent_version": "0.2.2"},
                  headers={"X-Panel-Token": token})
        anon.post("/api/agent/report", json={},
                  headers={"X-Panel-Token": token})
    logged = capsys.readouterr()
    assert "agent_version_stale" not in logged.out + logged.err


def test_the_shipped_agent_version_is_read_from_the_source_beside_the_server() -> None:
    """The compare is only worth anything if the shipped side is real: read
    from the agent package the image carries, not a constant that would drift
    the first time someone bumped one and not the other."""
    import re

    from homeframe.api.agent import shipped_agent_version
    from homeframe.provision.install import AGENT_DIR

    expected = re.search(
        r'^__version__ = "([^"]+)"',
        (AGENT_DIR / "hadash_agent" / "__init__.py").read_text(),
        re.MULTILINE,
    ).group(1)
    assert shipped_agent_version() == expected
    assert re.fullmatch(r"\d+\.\d+\.\d+", expected)


def test_a_report_that_omits_them_does_not_blank_what_is_known(provisioned) -> None:
    # One older agent build, or one report that raced a restart, must not wipe
    # a value the admin is reading.
    client, token = provisioned
    with without_session(client) as anon:
        anon.post("/api/agent/report", json={"agent_version": "0.2.0", "cdp_ok": True},
                  headers={"X-Panel-Token": token})
        anon.post("/api/agent/report", json={"fps": 60},
                  headers={"X-Panel-Token": token})

    health = client.get("/api/panels/kitchen").json()["health"]
    assert health["agent_version"] == "0.2.0"
    assert health["cdp_ok"] is True
    assert health["fps"] == 60


def test_a_browser_that_goes_away_is_recorded_as_gone(provisioned) -> None:
    # The carry-forward must not make `false` unreachable — that would turn a
    # health signal into a latch that only ever reads healthy.
    client, token = provisioned
    with without_session(client) as anon:
        anon.post("/api/agent/report", json={"cdp_ok": True},
                  headers={"X-Panel-Token": token})
        anon.post("/api/agent/report", json={"cdp_ok": False},
                  headers={"X-Panel-Token": token})

    assert client.get("/api/panels/kitchen").json()["health"]["cdp_ok"] is False


def test_config_and_report_agree_about_where_the_browser_goes(provisioned) -> None:
    """The two responses that tell an agent where to point its browser.

    They disagreed: `/api/agent/config` said `/panel` while `/api/agent/report`
    still said the board's own path. An agent reloads from whichever it heard last,
    and it hears `report` every 30 seconds against `config` once at startup — so
    the stale answer was the one that usually won, and a reassignment made in the
    admin would be undone by the next heartbeat.
    """
    client, token = provisioned
    client.put("/api/dashboards/kitchen-board", json=window_board("kitchen-board", name="Kitchen"))
    # Unpublished boards cannot be assigned — the panel would show a blank
    # screen — so publish first, the same as the admin flow does.
    client.post("/api/dashboards/kitchen-board/publish")
    client.patch("/api/panels/kitchen", json={"dashboard_id": "kitchen-board"})

    with without_session(client) as anon:
        config = anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()
        report = anon.post(
            "/api/agent/report",
            json={"screen_state": "on", "brightness": 80},
            headers={"X-Panel-Token": token},
        ).json()

    for key in ("kiosk_path", "dashboard_path"):
        assert config[key] == report[key], f"{key} differs between config and report"


def test_power_ok_is_recorded_and_survives_omission(provisioned) -> None:
    """#137: a panel whose 'off' is black pixels over a lit backlight reports
    power_ok=False; an older agent that omits it must not blank the record."""
    client, token = provisioned
    with without_session(client) as anon:
        anon.post("/api/agent/report", json={"power_ok": False},
                  headers={"X-Panel-Token": token})
    panel = client.get("/api/panels").json()["panels"][0]
    assert panel["health"]["power_ok"] is False

    with without_session(client) as anon:
        anon.post("/api/agent/report", json={},
                  headers={"X-Panel-Token": token})
    panel = client.get("/api/panels").json()["panels"][0]
    assert panel["health"]["power_ok"] is False


def test_the_config_serves_the_recovery_decision(provisioned) -> None:
    """#130: how to restart the browser is policy, served — the fleet standard
    by default, so a re-imaged panel needs no hand-edited [kiosk] section."""
    client, token = provisioned
    with without_session(client) as anon:
        body = anon.get("/api/agent/config",
                        headers={"X-Panel-Token": token}).json()
    assert body["kiosk"] == {
        "service": "hadash-kiosk.service",
        "user_service": False,
        "restart": "unit",
    }


def test_the_glass_check_lands_in_panel_health(provisioned) -> None:
    """The desk's black day, had these fields existed, would have been one
    GET away: the page not painting and the night face shown at noon."""
    client, token = provisioned
    with without_session(client) as anon:
        anon.post("/api/agent/report",
                  json={"page_painting": True, "screensaver_shown": "night"},
                  headers={"X-Panel-Token": token})

    health = client.get("/api/panels/kitchen").json()["health"]
    assert health["page_painting"] is True
    assert health["screensaver_shown"] == "night"


def test_a_kiosk_that_cannot_be_seen_is_noted_once(provisioned, monkeypatch) -> None:
    """The agent says its browser is up where nobody can see it (#189) on
    every heartbeat; the server keeps one event for it, and one when it ends."""
    monkeypatch.setattr("homeframe.api.agent._screen_not_shown", {})
    client, token = provisioned

    def report(body: dict) -> None:
        with without_session(client) as anon:
            response = anon.post("/api/agent/report", json=body,
                                 headers={"X-Panel-Token": token})
        assert response.status_code == 200

    def noted() -> list[dict]:
        events = client.get("/api/panels/kitchen/events").json()["events"]
        return [e for e in events if e["kind"] == "screen_not_shown"]

    report({"screen_shown": True, "screen_why_not": None})
    assert noted() == []
    for _ in range(3):
        report({"screen_shown": False, "screen_why_not": "desktop-session:user"})
    assert len(noted()) == 1
    assert any(e.get("reason") == "desktop-session:user" and e.get("ok") is False
               for e in noted())
    # The screen's record says it too, for the admin's verdict (#217).
    health = client.get("/api/panels/kitchen").json()["health"]
    assert (health["screen_shown"], health["screen_why_not"]) == (False, "desktop-session:user")
    # An older agent says nothing: that is not "shown again", and the record
    # keeps this report's word only.
    report({"fps": 60})
    assert len(noted()) == 1
    assert client.get("/api/panels/kitchen").json()["health"]["screen_shown"] is None
    report({"screen_shown": True})
    assert len(noted()) == 2


def test_the_glass_check_is_not_carried_forward(provisioned) -> None:
    # Unlike cdp_ok, a missing verdict means the probe could not run this
    # tick — and a stale "painting" from before a freeze is exactly the lie
    # the field exists to end.
    client, token = provisioned
    with without_session(client) as anon:
        anon.post("/api/agent/report",
                  json={"page_painting": True, "screensaver_shown": "ambient"},
                  headers={"X-Panel-Token": token})
        anon.post("/api/agent/report", json={"fps": 60},
                  headers={"X-Panel-Token": token})

    health = client.get("/api/panels/kitchen").json()["health"]
    assert health["page_painting"] is None
    assert health["screensaver_shown"] is None


# --- the rest sentinel --------------------------------------------------------


def test_a_board_animating_under_the_saver_is_one_warning_per_episode(
    provisioned, capsys
) -> None:
    """The kitchen's weather SVG ran at 60 fps under an opaque ambient face
    for weeks, and only a CDP census over SSH could see it. The agent's probe
    now reports it, and the server says so once per resting episode — not on
    every heartbeat of a build whose rest gate has regressed."""
    client, token = provisioned
    capsys.readouterr()

    def report(**fields):
        with without_session(client) as anon:
            anon.post(
                "/api/agent/report", json=fields, headers={"X-Panel-Token": token}
            )

    # One heartbeat in the fade into rest is not a regression (2026-10-29).
    report(screen_state="screensaver", animating_at_rest=True)
    logged = capsys.readouterr()
    assert "panel_animating_at_rest" not in logged.out + logged.err

    report(screen_state="screensaver", animating_at_rest=True)
    report(screen_state="screensaver", animating_at_rest=True)
    report(screen_state="on")  # awake: no verdict, the episode is not over
    report(screen_state="screensaver", animating_at_rest=True)
    report(screen_state="screensaver", animating_at_rest=True)
    logged = capsys.readouterr()
    assert (logged.out + logged.err).count("panel_animating_at_rest") == 1

    # A quiet rest ends the episode; the next regression is a new line.
    report(screen_state="screensaver", animating_at_rest=False)
    report(screen_state="screensaver", animating_at_rest=True)
    report(screen_state="screensaver", animating_at_rest=True)
    logged = capsys.readouterr()
    assert (logged.out + logged.err).count("panel_animating_at_rest") == 1


# --- identity: the proof an agent demands before adopting a discovered host --


def test_the_identity_endpoint_proves_the_shared_secret_over_the_host(
    provisioned, app
) -> None:
    """security-3: mDNS adoption used to trust any host answering /healthz.

    The agent now sends a nonce and adopts only a host that answers with
    HMAC(secret, nonce + newline + Host). No token: the agent has not decided
    to trust this host yet, so it will not hand its credential over to ask.
    The Host binding is what defeats a relaying rogue — a proof over the real
    server's address is worthless to a candidate the agent reached elsewhere.
    """
    import hashlib
    import hmac

    client, _token = provisioned
    nonce = "0123456789abcdef0123456789abcdef"
    with without_session(client) as anon:
        first = anon.get(f"/api/agent/identity?nonce={nonce}")
        second = anon.get(f"/api/agent/identity?nonce={nonce}")
        malformed = anon.get("/api/agent/identity?nonce=not-hex")
        too_short = anon.get("/api/agent/identity?nonce=abcd")

    assert first.status_code == 200, first.text
    secret = app.state.ctx.secrets.get("discovery_secret")
    assert secret, "the first call mints the secret"
    expected = hmac.new(
        secret.encode(), f"{nonce}\ntestserver".encode(), hashlib.sha256
    ).hexdigest()
    assert first.json() == {"proof": expected}
    # One secret per install: a second call signs with the same one.
    assert second.json() == first.json()
    assert malformed.status_code == 400
    assert too_short.status_code == 400


def test_safe_mode_is_recorded_and_survives_an_agent_that_does_not_say(provisioned) -> None:
    client, token = provisioned

    def report(payload):
        with without_session(client) as anon:
            anon.post("/api/agent/report", json=payload, headers={"X-Panel-Token": token})
        return client.get("/api/panels/kitchen").json()["health"]["safe_mode"]

    assert report({"safe_mode": True}) is True
    # An older agent build that does not know the field must not clear it.
    assert report({"screen_state": "on"}) is True
    assert report({"safe_mode": False}) is False


def test_a_compositor_fallback_is_recorded_and_carried_forward(provisioned) -> None:
    client, token = provisioned

    def report(payload):
        with without_session(client) as anon:
            anon.post("/api/agent/report", json=payload, headers={"X-Panel-Token": token})
        return client.get("/api/panels/kitchen").json()["health"]["compositor_fallback"]

    assert report({"compositor_fallback": True}) is True
    assert report({"screen_state": "on"}) is True
    assert report({"compositor_fallback": False}) is False


def test_an_admin_clears_safe_mode_through_the_agent(provisioned) -> None:
    client, _token = provisioned
    body = client.post("/api/panels/kitchen/leave-safe-mode").json()
    assert body == {"delivered": 0, "agent_connected": False}
    assert client.post("/api/panels/nope/leave-safe-mode").status_code == 404


def test_a_panels_history_names_what_happened(provisioned) -> None:
    client, token = provisioned
    with without_session(client) as anon:
        anon.post("/api/agent/report", json={"safe_mode": True}, headers={"X-Panel-Token": token})
    events = client.get("/api/panels/kitchen/events").json()["events"]
    assert events[0]["kind"] == "safe_mode" and events[0]["on"] is True
    assert client.get("/api/panels/nope/events").status_code == 404


def test_the_admin_sees_the_glass_through_the_agent(provisioned) -> None:
    client, token = provisioned
    # No agent socket in this test: asking says so rather than pretending.
    assert client.post("/api/panels/kitchen/screenshot").status_code == 409
    assert client.get("/api/panels/kitchen/screenshot").status_code == 404

    with without_session(client) as anon:
        refused = anon.post("/api/agent/screenshot", content=b"not an image",
                            headers={"X-Panel-Token": token, "Content-Type": "image/jpeg"})
        assert refused.status_code == 400
        ok = anon.post("/api/agent/screenshot", content=b"\xff\xd8\xff\xe0jpeg",
                       headers={"X-Panel-Token": token, "Content-Type": "image/jpeg"})
        assert ok.status_code == 200
        assert anon.post("/api/agent/screenshot", content=b"\xff\xd8x",
                         headers={"Content-Type": "image/jpeg"}).status_code == 401

    shot = client.get("/api/panels/kitchen/screenshot")
    assert shot.status_code == 200
    assert shot.headers["content-type"] == "image/jpeg"
    assert shot.headers["x-taken-at"]
    assert client.post("/api/panels/kitchen/remote/tap", json={"x": 10, "y": 20}).status_code == 409


def test_an_admin_restarts_a_panels_screen_through_its_agent(provisioned, app) -> None:
    client, _token = provisioned
    unset = client.post("/api/panels/kitchen/restart-screen")
    assert unset.status_code == 409 and "USB port" in unset.json()["detail"]

    assert (
        client.patch("/api/panels/kitchen", json={"screen_usb_port": "1-1; reboot"}).status_code
        == 422
    )
    saved = client.patch("/api/panels/kitchen", json={"screen_usb_port": "1-1.2"})
    assert saved.status_code == 200, saved.text
    refused = client.post("/api/panels/kitchen/restart-screen")
    assert refused.status_code == 409 and "agent" in refused.json()["detail"]

    sent: list[dict] = []
    app.state.ctx.directives.subscribe("kitchen", sent.append, kind="agent")
    body = client.post("/api/panels/kitchen/restart-screen").json()

    assert body == {"delivered": 1}
    assert sent[-1] == {"type": "screen_cycle", "port": "1-1.2"}
    assert client.post("/api/panels/nope/restart-screen").status_code == 404


def test_an_admin_turns_a_screen_on_at_night_and_ends_the_hold(provisioned, app) -> None:
    """#104: the admin's Turn on at night holds; End now gives it back."""
    from datetime import datetime

    client, _token = provisioned
    saved = client.patch("/api/panels/kitchen", json={"screen": {
        "night_start": "22:00", "night_end": "07:00", "night_mode": "off",
        "night_idle_seconds": 0,
    }})
    assert saved.status_code == 200, saved.text
    screens = app.state.ctx.screens
    screens._clock = lambda: datetime.fromisoformat("2026-07-26 23:30:00")
    sent: list[dict] = []
    app.state.ctx.directives.subscribe("kitchen", sent.append, kind="browser")

    body = client.post("/api/panels/kitchen/screen", json={"on": True}).json()
    assert body == {"target": "awake", "night": True, "held_until": "2026-07-27T00:30:00",
                    "night_wake": None}
    assert client.get("/api/panels/kitchen/screen").json()["held_until"] == "2026-07-27T00:30:00"

    ended = client.delete("/api/panels/kitchen/screen/hold").json()
    assert ended == {"target": "off", "night": True, "held_until": None, "night_wake": None}
    savers = [d for d in sent if d["type"] == "screensaver"]
    assert savers[-1]["state"] in ("on", True) and savers[-1].get("mode") == "black"

    # Why it woke at night (#105), as the scheduler recorded it.
    screens._night_wake["kitchen"] = {
        "at": datetime.fromisoformat("2026-07-26 23:00:00"), "entity": "input_select.sleep_state",
        "state": "awake", "opened": datetime.fromisoformat("2026-07-26 22:00:00"),
    }
    assert client.get("/api/panels/kitchen/screen").json()["night_wake"] == {
        "at": "2026-07-26T23:00:00", "entity": "input_select.sleep_state", "state": "awake",
    }

    off = client.post("/api/panels/kitchen/screen", json={"on": False}).json()
    assert off["target"] == "off" and off["held_until"] is None
    assert client.post("/api/panels/nope/screen", json={"on": True}).status_code == 404
    assert client.get("/api/panels/nope/screen").status_code == 404


def test_a_frame_without_a_touchscreen_can_still_go_dark(provisioned, app) -> None:
    """A Frame has no touch by design: its agent's `touch_ok=false` must not
    keep it lit all night (the photo frame CM4, 2026-12-02)."""
    from homeframe.core import frames

    client, token = provisioned
    ctx = app.state.ctx
    frames.make(ctx, "kitchen")
    with without_session(client) as anon:
        for _ in range(3):
            response = anon.post(
                "/api/agent/report",
                json={"screen_state": "on", "touch_ok": False},
                headers={"X-Panel-Token": token},
            )
            assert response.status_code == 200
    seen: list[dict] = []
    ctx.directives.subscribe("kitchen", seen.append, kind="browser")
    ctx.screens.force("kitchen", "off", source="test")
    assert any({"type": "screensaver", "state": "on", "mode": "black"}.items() <= d.items()
               for d in seen)
    assert {"type": "screen_power", "on": False} in seen


def test_an_admin_sets_an_ok_to_wake_clock_and_the_screen_is_told(provisioned, app) -> None:
    """#136: saved on the screen's own settings, off until then, and the page
    gets the clock's numbers with the rest it draws its picture over."""
    from datetime import datetime, timedelta

    client, _token = provisioned
    ctx = app.state.ctx
    assert ctx.panels.get("kitchen").screen.ok_to_wake.enabled is False

    # On needs a start: its own, or the screen's night.
    refused = client.patch("/api/panels/kitchen", json={"screen": {
        "ok_to_wake": {"enabled": True}}})
    assert refused.status_code == 422, refused.text
    not_a_light = client.patch("/api/panels/kitchen", json={"screen": {
        "ok_to_wake": {"enabled": True, "start": "19:00", "light": "switch.lamp"}}})
    assert not_a_light.status_code == 422, not_a_light.text

    saved = client.patch("/api/panels/kitchen", json={"screen": {
        "night_idle_seconds": 0,
        "ok_to_wake": {"enabled": True, "start": "19:00", "weekday_time": "06:45",
                       "weekend_time": "08:00", "almost_minutes": 10, "ok_minutes": 45,
                       "brightness": 3},
    }})
    assert saved.status_code == 200, saved.text
    clock = ctx.panels.get("kitchen").screen.ok_to_wake
    assert (clock.enabled, clock.weekday_time, clock.weekend_time) == (True, "06:45", "08:00")
    assert clock.light is None

    screens = ctx.screens
    now = datetime.fromisoformat("2026-07-27 21:00:00")
    screens._clock = lambda: now
    screens._last_activity["kitchen"] = now - timedelta(hours=1)
    sent: list[dict] = []
    ctx.directives.subscribe("kitchen", sent.append, kind="browser")
    screens.tick()
    saver = [d for d in sent if d["type"] == "screensaver"][-1]
    assert saver["mode"] == "black"
    assert {key: saver["okwake"][key] for key in ("stage", "weekday", "weekend", "start",
                                                   "almost_minutes", "ok_minutes")} == {
        "stage": "night", "weekday": "06:45", "weekend": "08:00", "start": "19:00",
        "almost_minutes": 10, "ok_minutes": 45,
    }
    assert client.get("/api/panels/kitchen/screen").json()["target"] == "black"
