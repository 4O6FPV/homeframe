"""Panel WebSocket and scoped subscription — FR-HA-3/4/6, NFR-4, NFR-7.

The FR-HA-6 assertions here are instrumented against the mock HA, per its
acceptance criterion: we inspect what was actually sent upstream rather than
trusting that the code meant well.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from homeframe.api.panel_ws import CHROME_DOMAINS
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import lights, window_board, window_pages
from tests.doubles.mock_ha import (
    LIVE_ENTITY_COUNT,
    VALID_TOKEN,
    MockHA,
    build_default_state,
    build_large_state,
    threaded_mock_ha,
)

# The panel's subscription is the dashboard's entities *plus* the small set the
# chrome needs.
#
# The dock and the resting screen are not widgets: they appear on every page and
# are what a room looks at all day. Scoped to the dashboard, the dock would only
# notice a speaker somebody had already put a tile on, and the resting screen
# could not say who is home unless the author happened to add a person tile.
#
# Derived from the same constant the server uses rather than listed here, so
# adding an entity to the mock house cannot silently make this assertion weaker
# than the thing it is asserting.
CHROME_ENTITIES = frozenset(
    entity_id
    for entity_id in build_default_state().states
    if entity_id.split(".", 1)[0] in CHROME_DOMAINS
)


def scoped(*entity_ids: str) -> frozenset[str]:
    """What a dashboard naming `entity_ids` should make the *panel* subscribe to."""
    return frozenset(entity_ids) | CHROME_ENTITIES


def upstream(app, *entity_ids: str) -> frozenset[str]:
    """What the *server* should be asking Home Assistant for.

    Wider than one panel's scope by whatever the alert rules watch. That is
    server-wide and owned by nobody: there is one alert clock for the house,
    not one per panel, so it is present before any panel connects and stays
    after the last one leaves. Derived from the watcher rather than listed, so
    a new default rule cannot silently weaken this.
    """
    return scoped(*entity_ids) | app.state.ctx.alert_watcher._watched()


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


@pytest.fixture
def big_ha() -> MockHA:
    """A house the size of the real one: 2,199 entities."""
    with threaded_mock_ha(state=build_large_state()) as runner:
        yield runner.mock


def connect_ha(admin: AdminClient, ha: MockHA) -> None:
    response = admin.post(
        "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}
    )
    assert response.status_code == 200, response.text


def make_dashboard(admin: AdminClient, entity_ids: list[str], dashboard_id="kitchen") -> None:
    admin.put(
        f"/api/dashboards/{dashboard_id}",
        json=window_board(dashboard_id, name="Kitchen", tiles=lights(*entity_ids)),
    )
    admin.post(f"/api/dashboards/{dashboard_id}/publish")


def receive_type(ws, kind: str, limit: int = 20) -> dict:
    """The next message of `kind`, past anything the server pushes meanwhile.

    A panel's socket is not a request/reply channel: the alarm service pushes
    its whole state to every panel from its tick whenever that state moves
    (alarms/service.py `_refresh`), so a reply may arrive behind an `alarms`
    message (CI, 2026-11-29).
    """
    for _ in range(limit):
        message = ws.receive_json()
        if message.get("type") == kind:
            return message
    raise AssertionError(f"no {kind!r} message in {limit}")


def last_subscribe(ha: MockHA) -> dict | None:
    subs = [c for c in ha.commands_received if c.get("type") == "subscribe_entities"]
    return subs[-1] if subs else None


# --- connect / hello -------------------------------------------------------


def test_panel_receives_dashboard_profile_and_initial_states(
    admin_client: AdminClient, ha: MockHA
) -> None:
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main", "switch.kitchen_kettle"])

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        assert hello["dashboard"]["id"] == "kitchen"
        assert hello["profile"]["width"] == 1920  # 1:1 with the device (FR-B-3)
        assert hello["ha_connected"] is True

        states = ws.receive_json()
        assert states["type"] == "states"
        assert set(states["states"]) == scoped("light.kitchen_main", "switch.kitchen_kettle")
        assert states["states"]["light.kitchen_main"]["state"] == "on"
        assert states["states"]["light.kitchen_main"]["attributes"]["brightness"] == 200


def test_panel_serves_the_published_dashboard_not_the_draft(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """FR-B-6: a draft edit must not reach a panel."""
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])

    admin_client.put(
        "/api/dashboards/kitchen",
        json=window_board("kitchen", name="Draft In Progress"),
    )

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        hello = ws.receive_json()
        assert hello["dashboard"]["name"] == "Kitchen"
        assert hello["dashboard"]["pages"][0]["widgets"][0]["config"]["tiles"]


# --- FR-HA-6: subscription scope, instrumented ----------------------------


def test_subscribes_to_exactly_the_dashboards_entities(
    admin_client: AdminClient, big_ha: MockHA, app
) -> None:
    """The literal acceptance criterion: 12 entities → a subscription of 12,
    against an instance holding 2,199."""
    connect_ha(admin_client, big_ha)
    twelve = [f"light.fixture_{i}" for i in range(12)]
    for entity_id in twelve:
        big_ha.state.states[entity_id] = {
            "entity_id": entity_id,
            "state": "off",
            "attributes": {"friendly_name": entity_id},
        }
    make_dashboard(admin_client, twelve)

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()  # hello
        ws.receive_json()  # states
        time.sleep(0.3)  # let the debounced resubscribe land

        subscribe = last_subscribe(big_ha)
        assert subscribe is not None, "no subscribe_entities was ever sent"
        # The dashboard's twelve, exactly — the criterion stated literally. The
        # chrome's speakers ride along and are named rather than tolerated, so
        # anything *else* creeping into the scope still fails this.
        assert sorted(subscribe["entity_ids"]) == sorted(upstream(app, *twelve))
        # The criterion stated literally: strip the two server-wide sets that
        # ride along for every panel, and exactly the dashboard's twelve remain.
        # Anything *else* creeping into the scope still fails this.
        widget_entities = (
            set(subscribe["entity_ids"]) - CHROME_ENTITIES - app.state.ctx.alert_watcher._watched()
        )
        assert len(widget_entities) == 12


def test_does_not_subscribe_to_all_entities(
    admin_client: AdminClient, big_ha: MockHA, app
) -> None:
    connect_ha(admin_client, big_ha)
    make_dashboard(admin_client, ["light.kitchen_main"])

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        time.sleep(0.3)

        subscribe = last_subscribe(big_ha)
        assert set(subscribe["entity_ids"]) == upstream(app, "light.kitchen_main")
        # And emphatically not the whole house. The chrome's addition is
        # bounded — 53 speakers against 2,821 entities on the live instance —
        # which is the difference between widening a scope and abandoning it.
        assert len(subscribe["entity_ids"]) < LIVE_ENTITY_COUNT / 10


def test_subscription_scope_follows_the_loaded_page(
    admin_client: AdminClient, ha: MockHA
) -> None:
    connect_ha(admin_client, ha)
    admin_client.put(
        "/api/dashboards/multi",
        json={
            "id": "multi",
            "name": "Multi",
            "profile_id": "pi-15in-1080p",
            "pages": window_pages(lights("light.kitchen_main")) + window_pages(
                [{"kind": "camera", "entity": "camera.front_door"}], page_id="cams"
            ),
        },
    )
    admin_client.post("/api/dashboards/multi/publish")

    with admin_client.raw.websocket_connect(
        "/ws/panel?dashboard_id=multi&page_id=cams"
    ) as ws:
        ws.receive_json()
        states = ws.receive_json()
        assert set(states["states"]) == scoped("camera.front_door")


def test_a_boards_own_speakers_are_subscribed_by_name(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """A scoped player the registry does not list still reaches the panel.

    The chrome's speakers are read off the entity registry, so a
    `media_players` entry that Home Assistant reports state for but never
    enrolled — or one seeded into a test double by state alone — was never in
    the subscription: the dock stayed down while the board's own status strip
    counted the room as playing. The board's declared players ride along by
    name, and the first `states` frame carries them.
    """
    connect_ha(admin_client, ha)
    ha.state.states["media_player.kitchen_sonos"] = {
        "entity_id": "media_player.kitchen_sonos",
        "state": "playing",
        "attributes": {"friendly_name": "Kitchen Sonos", "media_title": "Harvest Moon"},
    }
    assert all(
        entry["entity_id"] != "media_player.kitchen_sonos" for entry in ha.state.entity_registry
    )
    admin_client.put(
        "/api/dashboards/kitchen",
        json={
            "id": "kitchen",
            "name": "Kitchen",
            "profile_id": "pi-15in-1080p",
            "media_players": ["media_player.kitchen_sonos"],
            "pages": window_pages(lights("light.kitchen_main")),
        },
    )
    admin_client.post("/api/dashboards/kitchen/publish")

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        states = ws.receive_json()
        assert set(states["states"]) == scoped("light.kitchen_main", "media_player.kitchen_sonos")
        assert states["states"]["media_player.kitchen_sonos"]["state"] == "playing"


def test_interest_is_released_on_disconnect(admin_client: AdminClient, ha: MockHA, app) -> None:
    """A panel closing must shrink the upstream subscription (NFR-7)."""
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        time.sleep(0.2)
        assert app.state.ctx.states.subscribed_entities == upstream(app, "light.kitchen_main")

    # Release runs on disconnect, then the resubscribe debounce elapses.
    deadline = time.monotonic() + 3.0
    baseline = app.state.ctx.alert_watcher._watched()
    while app.state.ctx.states.subscribed_entities - baseline and time.monotonic() < deadline:
        time.sleep(0.05)
    # The alert baseline is not a leak: no panel ever owned it.
    assert app.state.ctx.states.subscribed_entities == baseline


def test_two_panels_share_one_upstream_subscription(
    admin_client: AdminClient, ha: MockHA, app
) -> None:
    """NFR-7: N panels must not mean N HA connections or N subscriptions."""
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"], "kitchen")
    make_dashboard(admin_client, ["light.kitchen_main", "switch.kitchen_kettle"], "bedroom")

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as a:
        a.receive_json()
        a.receive_json()
        with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=bedroom") as b:
            b.receive_json()
            b.receive_json()
            time.sleep(0.3)

            assert ha.live_connections == 1
            assert app.state.ctx.states.subscribed_entities == upstream(
                app,
                "light.kitchen_main", "switch.kitchen_kettle"
            )


# --- FR-HA-3: live updates -------------------------------------------------


def test_state_change_reaches_the_panel(admin_client: AdminClient, ha: MockHA) -> None:
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        time.sleep(0.2)

        ha_runner_call(ha, "light.kitchen_main", "off")

        message = ws.receive_json()
        assert message["type"] == "state_changed"
        assert message["states"]["light.kitchen_main"]["state"] == "off"


def test_a_panel_too_far_behind_gets_a_snapshot_not_a_gap(
    admin_client: AdminClient, ha: MockHA, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Backpressure used to clear the batch and lose those changes for good;
    now the panel is sent the full current state of its entities instead."""
    import homeframe.api.panel_ws as panel_ws

    monkeypatch.setattr(panel_ws, "MAX_PENDING_FRAMES", -1)  # every change overflows
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        time.sleep(0.2)

        ha_runner_call(ha, "light.kitchen_main", "off")

        message = ws.receive_json()
        assert message["type"] == "states", "a resync is a whole snapshot"
        assert message["states"]["light.kitchen_main"]["state"] == "off"


def test_attributes_merge_rather_than_replace(admin_client: AdminClient, ha: MockHA) -> None:
    """HA sends only what changed; replacing wholesale loses brightness/colour."""
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        initial = ws.receive_json()
        assert initial["states"]["light.kitchen_main"]["attributes"]["color_mode"] == "brightness"
        time.sleep(0.2)

        ha_runner_call(ha, "light.kitchen_main", "on", {"brightness": 10})

        message = ws.receive_json()
        attributes = message["states"]["light.kitchen_main"]["attributes"]
        assert attributes["brightness"] == 10
        assert attributes["color_mode"] == "brightness"  # survived the partial update


def test_unrelated_entity_changes_are_not_forwarded(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """FR-HA-3: widgets for unrelated entities must not be woken."""
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        time.sleep(0.2)

        ha_runner_call(ha, "sensor.bedroom_temperature", "99.9")
        ha_runner_call(ha, "light.kitchen_main", "off")

        message = ws.receive_json()
        assert set(message["states"]) == {"light.kitchen_main"}


def test_update_latency_within_budget(admin_client: AdminClient, ha: MockHA) -> None:
    """NFR-4: state change to on-screen update < 500 ms."""
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        time.sleep(0.2)

        started = time.monotonic()
        ha_runner_call(ha, "light.kitchen_main", "off")
        ws.receive_json()
        elapsed_ms = (time.monotonic() - started) * 1000

    assert elapsed_ms < 500, f"update took {elapsed_ms:.0f}ms, budget 500ms"


# --- FR-HA-4: service calls -----------------------------------------------


def test_call_service_reaches_ha(admin_client: AdminClient, ha: MockHA) -> None:
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({
            "type": "call_service", "id": 1,
            "domain": "light", "service": "turn_on",
            "target": {"entity_id": "light.kitchen_main"},
            "service_data": {"brightness": 128},
        })
        result = next_result(ws)
        assert result["success"] is True

    calls = [c for c in ha.service_calls if c.service == "turn_on"]
    assert len(calls) == 1
    assert calls[0].service_data == {"brightness": 128}


def test_a_slow_service_call_does_not_hold_the_heartbeat(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """Home Assistant answers a call when it is done (a script, a slow speaker).
    The ping behind it is answered at once: the page drops a socket whose pong
    is 5 s late and reported a tap that worked as failed (UI sign-off)."""
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        ha.command_delay = 1.5
        try:
            ws.send_json({
                "type": "call_service", "id": 11, "domain": "light", "service": "turn_on",
                "target": {"entity_id": "light.kitchen_main"},
            })
            started = time.monotonic()
            ws.send_json({"type": "ping", "id": 12})
            order = []
            while len(order) < 2:
                frame = ws.receive_json()
                if frame.get("type") in ("pong", "result"):
                    order.append((frame["type"], time.monotonic() - started))
        finally:
            ha.command_delay = 0.0
    assert order[0][0] == "pong", order
    assert order[0][1] < 1.0, order
    assert order[1][0] == "result"


def test_failed_service_call_reports_error_for_reconcile(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """FR-HA-4: on failure the panel reverts its optimistic update."""
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])
    ha.fail_command_types = {"call_service"}

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({
            "type": "call_service", "id": 7, "domain": "light", "service": "turn_on",
            "target": {"entity_id": "light.kitchen_main"},
        })
        result = next_result(ws)
        assert result["success"] is False
        assert result["error"]

    ha.fail_command_types = set()


# --- adversarial ---------------------------------------------


@pytest.mark.adversarial
def test_unauthenticated_panel_rejected(app, ha: MockHA) -> None:
    from starlette.websockets import WebSocketDisconnect

    with TestClient(app) as anon, pytest.raises(WebSocketDisconnect):
        with anon.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
            ws.receive_json()


@pytest.mark.adversarial
def test_unpublished_dashboard_rejected(admin_client: AdminClient, ha: MockHA) -> None:
    from starlette.websockets import WebSocketDisconnect

    connect_ha(admin_client, ha)
    # Saved but never published.
    admin_client.put("/api/dashboards/kitchen", json=window_board("kitchen", name="K"))
    with pytest.raises(WebSocketDisconnect):
        with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
            ws.receive_json()


@pytest.mark.adversarial
def test_an_unknown_page_gets_the_board_not_a_dead_socket(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """A republish that drops the page a panel is showing must not strand it:
    refusing the socket left the kitchen behind "Offline since…" for good.
    The caller may already have this board, so all of it is served."""
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])
    with admin_client.raw.websocket_connect(
        "/ws/panel?dashboard_id=kitchen&page_id=nope"
    ) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        assert hello["dashboard"]["id"] == "kitchen"


@pytest.mark.adversarial
def test_malformed_frames_do_not_drop_the_panel(admin_client: AdminClient, ha: MockHA) -> None:
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_text("not json at all")
        ws.send_json(["not", "an", "object"])
        ws.send_json({"type": "nonsense"})
        # Still alive and serving.
        ws.send_json({"type": "ping", "id": 99})
        for _ in range(5):
            message = ws.receive_json()
            if message.get("type") == "pong":
                assert message["id"] == 99
                # The server's clock, which the page measures its own against.
                assert abs(message["now"] - time.time()) < 5
                break
        else:
            pytest.fail("panel stopped responding after malformed input")


@pytest.mark.adversarial
def test_invalid_service_names_refused(admin_client: AdminClient, ha: MockHA) -> None:
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        for domain, service in [("../etc", "turn_on"), ("light", "DROP TABLE"), ("", "")]:
            ws.send_json({
                "type": "call_service", "id": 1, "domain": domain, "service": service,
                "target": {},
            })
            result = next_result(ws)
            assert result["success"] is False
    assert ha.service_calls == []


@pytest.mark.adversarial
def test_state_storm_is_batched_not_flooded(admin_client: AdminClient, ha: MockHA) -> None:
    """State storms: many changes must coalesce into few frames."""
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        time.sleep(0.2)

        for i in range(100):
            ha_runner_call(ha, "light.kitchen_main", "on" if i % 2 else "off")

        time.sleep(0.4)
        frames = 0
        ws.send_json({"type": "ping", "id": 1})
        while True:
            message = ws.receive_json()
            if message.get("type") == "pong":
                break
            frames += 1

    # 100 changes must not have produced 100 frames.
    assert frames < 30, f"{frames} frames for 100 changes — batching is not working"


# --- helpers ---------------------------------------------------------------

_runners: dict[int, object] = {}


def ha_runner_call(ha: MockHA, entity_id: str, state: str, attributes=None) -> None:
    """Drive a state change on the mock's own loop from this thread."""
    import asyncio

    loop = ha._server.get_loop() if ha._server else None  # noqa: SLF001
    assert loop is not None, "mock HA is not running"
    asyncio.run_coroutine_threadsafe(
        ha.set_state(entity_id, state, attributes), loop
    ).result(timeout=5)


def next_result(ws, limit: int = 10) -> dict:
    """Skip any interleaved state frames and return the next `result`."""
    for _ in range(limit):
        message = ws.receive_json()
        if message.get("type") == "result":
            return message
    raise AssertionError("no result frame received")


# --- waking (FR-P-2) ---------------------------------------------------------


def test_a_panel_reports_its_own_touch_without_waiting_for_the_agent(
    admin_client: AdminClient, ha: MockHA, app
) -> None:
    """The wake path, over the socket that is already open.

    The only other route is the agent's report, which is up to thirty seconds
    behind. In that gap the screen scheduler ticks, still believes the panel is
    idle, and can put it straight back to sleep — so the panel reads as
    refusing to wake, which is the worst thing the single control on a wall
    panel can do.
    """
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])
    ctx = app.state.ctx

    created = admin_client.post(
        "/api/panels", json={"id": "kiosk", "name": "Kiosk", "dashboard_id": "kitchen"}
    ).json()
    token = created["token"]
    admin_client.patch("/api/panels/kiosk", json={"screen": {"idle_seconds": 600}})

    assert ctx.screens.desired_state(ctx.panels.get("kiosk")) == "awake"
    # Age the panel past its idle window.
    ctx.screens._last_activity["kiosk"] = datetime(2020, 1, 1, tzinfo=UTC)
    assert ctx.screens.desired_state(ctx.panels.get("kiosk")) != "awake"

    # As the panel itself, on its own token — the identity the server records
    # activity against.
    with without_session(admin_client) as anon:
        with anon.websocket_connect(f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
            ws.receive_json()
            ws.receive_json()
            ws.send_json({"type": "activity"})
            # A round trip, so the message has certainly been handled.
            ws.send_json({"type": "ping", "id": 1})
            assert receive_type(ws, "pong")["id"] == 1

    assert ctx.screens.desired_state(ctx.panels.get("kiosk")) == "awake"


def test_a_service_call_counts_as_activity(
    admin_client: AdminClient, ha: MockHA, app
) -> None:
    """A service call is proof of a person.

    The agent's evdev watcher can miss the taps that drive the board — a
    wedged touch device still hands the browser pointer events — and the
    runtime's own `activity` frames can be lost with it. The commands the
    person sends are then the only evidence they exist, and a panel that idles
    out between two presses of a light control reads as the board dying under
    their finger.
    """
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])
    ctx = app.state.ctx

    created = admin_client.post(
        "/api/panels", json={"id": "kiosk", "name": "Kiosk", "dashboard_id": "kitchen"}
    ).json()
    token = created["token"]
    admin_client.patch("/api/panels/kiosk", json={"screen": {"idle_seconds": 600}})

    # Age the panel past its idle window.
    ctx.screens._last_activity["kiosk"] = datetime(2020, 1, 1, tzinfo=UTC)
    assert ctx.screens.desired_state(ctx.panels.get("kiosk")) != "awake"

    with without_session(admin_client) as anon:
        with anon.websocket_connect(f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
            ws.receive_json()
            ws.receive_json()
            ws.send_json({
                "type": "call_service", "id": 1,
                "domain": "light", "service": "turn_on",
                "target": {"entity_id": "light.kitchen_main"},
            })
            assert next_result(ws)["success"] is True

    assert ctx.screens.desired_state(ctx.panels.get("kiosk")) == "awake"


# --- the runtime's own word for what the glass shows -------------------------


def test_a_persistent_shown_divergence_gets_one_resend_per_episode(
    admin_client: AdminClient, ha: MockHA, app
) -> None:
    """The desk panel sat on its near-black night face all day: the 07:00
    ambient directive was queued to a socket whose page had stopped executing,
    and "websocket connected" proved nothing about the glass. The heartbeat's
    optional `shown` echo is the missing half — two consecutive heartbeats
    disagreeing with the applied target get the screensaver directive re-sent,
    once per divergence episode, so a runtime that genuinely cannot comply is
    not hammered every thirty seconds.
    """
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])
    ctx = app.state.ctx

    token = admin_client.post(
        "/api/panels", json={"id": "kiosk", "name": "Kiosk", "dashboard_id": "kitchen"}
    ).json()["token"]

    # A stand-in agent, appended synchronously by the bus, so each re-send is
    # already visible by the time the heartbeat that triggered it is answered.
    received: list[dict] = []
    stop = ctx.directives.subscribe("kiosk", received.append)

    def savers() -> int:
        return len([d for d in received if d["type"] == "screensaver"])

    try:
        with without_session(admin_client) as anon:
            with anon.websocket_connect(
                f"/ws/panel?dashboard_id=kitchen&token={token}"
            ) as ws:
                ws.receive_json()  # hello
                ws.receive_json()  # states
                ctx.screens.force("kiosk", "ambient")
                assert savers() == 1

                def heartbeat(mode: str, id_: int, limit: int = 10) -> None:
                    ws.send_json({
                        "type": "ping", "id": id_,
                        "shown": {"screensaver": mode, "dashboard_id": "kitchen"},
                    })
                    # The pong is the proof the frame was handled; directives
                    # for this browser interleave and are skipped.
                    for _ in range(limit):
                        if ws.receive_json().get("type") == "pong":
                            return
                    raise AssertionError("no pong frame received")

                heartbeat("off", 1)  # one mismatch could be a race: noted only
                assert savers() == 1
                heartbeat("off", 2)  # two consecutive: warned and re-sent
                assert savers() == 2
                heartbeat("off", 3)  # still diverged: once per episode
                heartbeat("off", 4)
                assert savers() == 2
                heartbeat("ambient", 5)  # agreement ends the episode
                heartbeat("off", 6)
                heartbeat("off", 7)  # a fresh divergence earns a fresh re-send
                assert savers() == 3
    finally:
        stop()


def test_a_reconnect_after_a_restart_leaves_a_resting_panel_resting(
    admin_client: AdminClient, ha: MockHA, app
) -> None:
    """A server restart woke the resting kitchen at night (2026-11-26): the
    first tick guessed AWAKE and the reconnect was sent it. Now the connect
    sends no screen directive for a guess, and the heartbeat that answers the
    hello (the page resting on its idle face, idle for a day) is adopted as is."""
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])
    ctx = app.state.ctx
    token = admin_client.post(
        "/api/panels", json={"id": "kiosk", "name": "Kiosk", "dashboard_id": "kitchen"}
    ).json()["token"]
    admin_client.patch("/api/panels/kiosk", json={"screen": {"idle_seconds": 600}})
    resting = ctx.panels.get("kiosk").screen.idle_mode
    # The restart: a scheduler that has never heard of the panel ticks first.
    ctx.screens._last_activity.pop("kiosk", None)
    ctx.screens._applied.pop("kiosk", None)
    ctx.screens._guessed.discard("kiosk")
    ctx.screens.tick()

    received: list[dict] = []
    stop = ctx.directives.subscribe("kiosk", received.append)
    try:
        with without_session(admin_client) as anon:
            with anon.websocket_connect(f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
                ws.receive_json()  # hello
                ws.receive_json()  # states
                ws.send_json({
                    "type": "ping", "id": 1,
                    "shown": {"screensaver": resting, "dashboard_id": "kitchen",
                              "active": False, "idle_ms": 86_400_000},
                })
                for _ in range(10):
                    if ws.receive_json().get("type") == "pong":
                        break
                ctx.screens.tick()
        assert [d for d in received if d["type"] in ("screensaver", "screen_power")] == []
        assert ctx.screens.applied("kiosk") == resting
    finally:
        stop()


def test_a_heartbeat_without_shown_changes_nothing(
    admin_client: AdminClient, ha: MockHA, app
) -> None:
    # Older runtimes omit the field; they lose nothing but the check.
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])
    ctx = app.state.ctx

    token = admin_client.post(
        "/api/panels", json={"id": "kiosk", "name": "Kiosk", "dashboard_id": "kitchen"}
    ).json()["token"]

    received: list[dict] = []
    stop = ctx.directives.subscribe("kiosk", received.append)
    try:
        with without_session(admin_client) as anon:
            with anon.websocket_connect(
                f"/ws/panel?dashboard_id=kitchen&token={token}"
            ) as ws:
                ws.receive_json()
                ws.receive_json()
                ctx.screens.force("kiosk", "ambient")
                before = len(received)
                for id_ in (1, 2, 3):
                    ws.send_json({"type": "ping", "id": id_})
                    # Skip the directives this browser is also receiving.
                    for _ in range(10):
                        if ws.receive_json().get("type") == "pong":
                            break
                assert len(received) == before
    finally:
        stop()


def test_a_ws_heartbeat_is_the_browsers_evidence_not_the_panels(
    admin_client: AdminClient, ha: MockHA, app
) -> None:
    """The runtime's ping is a page saying hello, and it is recorded as that.

    It writes `browser_last_seen` — real evidence, shown in the admin — and
    nothing the keeper owns: uvicorn's transport pings kept a frozen page's
    socket "connected" for days, so nothing that rides this socket may feed
    `is_online`. A panel whose only sign of life is its browser is offline.
    """
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])
    ctx = app.state.ctx

    token = admin_client.post(
        "/api/panels", json={"id": "kiosk", "name": "Kiosk", "dashboard_id": "kitchen"}
    ).json()["token"]
    assert ctx.panels.get("kiosk").browser_last_seen is None

    with without_session(admin_client) as anon:
        with anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}"
        ) as ws:
            ws.receive_json()
            ws.receive_json()
            ws.send_json({"type": "ping", "id": 1})
            # The pong is the proof the frame was handled.
            for _ in range(10):
                if ws.receive_json().get("type") == "pong":
                    break

    kiosk = ctx.panels.get("kiosk")
    assert kiosk.browser_last_seen is not None
    assert kiosk.agent_last_seen is None
    assert kiosk.is_online is False


@pytest.mark.adversarial
def test_activity_from_an_unprovisioned_preview_is_ignored(
    admin_client: AdminClient, ha: MockHA, app
) -> None:
    # The builder's preview opens the same socket with no panel id; recording
    # activity against `None` would poison the scheduler's map.
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])
    ctx = app.state.ctx

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "activity"})
        ws.send_json({"type": "ping", "id": 1})
        assert receive_type(ws, "pong")["id"] == 1

    assert None not in ctx.screens._last_activity


# --- the board editor's draft preview (session only) ------------------------


def test_an_admin_previews_the_draft_and_a_panel_never_sees_it(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """`?draft=1` is the editor's frame: an admin's session gets the draft,
    a wall on its token gets the published board, whatever its URL says."""
    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])
    admin_client.put(
        "/api/dashboards/kitchen", json=window_board("kitchen", name="Draft In Progress")
    )
    token = admin_client.post(
        "/api/panels", json={"id": "kiosk", "name": "Kiosk", "dashboard_id": "kitchen"}
    ).json()["token"]

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen&draft=1") as ws:
        assert ws.receive_json()["dashboard"]["name"] == "Draft In Progress"
    with without_session(admin_client) as anon:
        url = f"/ws/panel?dashboard_id=kitchen&draft=1&token={token}"
        with anon.websocket_connect(url) as ws:
            assert ws.receive_json()["dashboard"]["name"] == "Kitchen"


def test_a_board_never_published_can_be_previewed_as_a_draft(
    admin_client: AdminClient, ha: MockHA, app
) -> None:
    connect_ha(admin_client, ha)
    admin_client.put("/api/dashboards/fresh", json=window_board("fresh", name="Fresh"))
    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=fresh&draft=1") as ws:
        assert ws.receive_json()["dashboard"]["name"] == "Fresh"
    # A draft preview is not somebody looking at a board: presence keeps no note of it.
    assert "fresh" not in app.state.ctx.presence._shown.values()


# --- Home Assistant restarting under a connected panel (resilience drill) ---------


def test_a_home_assistant_restart_is_said_and_the_board_catches_up(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """HA restarts (an update, a config reload) while a wall is up. The panel
    must hear that the house is away and that it is back, and end with the
    house as it is now, including a change made while it was away: the
    resilience drill of 2026-11-30 did this against a mock, since the real
    Home Assistant is not restarted for a test."""
    import asyncio

    connect_ha(admin_client, ha)
    make_dashboard(admin_client, ["light.kitchen_main"])
    loop = ha._server.get_loop()  # noqa: SLF001

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        assert ws.receive_json()["ha_connected"] is True
        assert ws.receive_json()["states"]["light.kitchen_main"]["state"] == "on"

        async def restart() -> None:
            await ha.drop_all_connections()
            await ha.set_state("light.kitchen_main", "off")

        asyncio.run_coroutine_threadsafe(restart(), loop).result(timeout=5)

        said: list[bool] = []
        light = "on"
        for _ in range(40):
            message = ws.receive_json()
            if message.get("type") == "ha_status":
                said.append(bool(message["connected"]))
            elif message.get("type") in ("states", "state_changed"):
                light = (message["states"].get("light.kitchen_main") or {}).get("state", light)
            if said[-2:] == [False, True] and light == "off":
                break
        assert said[:1] == [False] and said[-1] is True, said
        assert light == "off"
