"""Adopting screens that already run a kiosk app, end to end (#51).

The admin finds or names the app, Homeframe makes an ordinary screen record
and sends the app that screen's page, and from then on the screen is driven
like any other: its schedule, Home Assistant's commands and the rules reach
it through the app. The apps are played by their recorded messages
(tests/fixtures/kiosk) on a fake broker connection; Fully Kiosk by its fake
tablet (tests/doubles/mock_fully.py). No live device.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from homeframe.core.directives import DirectiveBus
from homeframe.fully.client import FullyClient
from homeframe.kiosk.bridge import KioskBridge, url_key
from homeframe.kiosk.fully import FullyAdapter
from homeframe.kiosk.mqtt import KioskMqtt, adapter_for
from homeframe.models.panel import ScreenPolicy
from homeframe.mqtt.bridge import MqttBridge
from homeframe.rules.screen import ScreenScheduler
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore
from homeframe.storage.secrets import SecretStore
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board
from tests.doubles.mock_fully import DEFAULT_PASSWORD, mock_fully
from tests.integration.test_mqtt_bridge import FakeTransport

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "kiosk"
# The window is 00:00 to 23:59, and `is_night` is `start <= now < end`, so the tests
# below pin the scheduler clock to midday (`midday_clock`) instead of trusting it.
pytestmark = pytest.mark.usefixtures("midday_clock")
ALWAYS_NIGHT = {"night_start": "00:00", "night_end": "23:59", "night_idle_seconds": 0}


def recorded(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def broker(app) -> FakeTransport:
    """Connect the server's MQTT bridge to a fake broker and play the apps' messages."""
    ctx = app.state.ctx
    transport = FakeTransport()
    ctx.mqtt.attach(transport)
    ctx.mqtt.on_connect()
    return transport


def play(app, name: str, **changes: str) -> None:
    for topic, payload in {**recorded(name)["messages"], **changes}.items():
        app.state.ctx.mqtt.on_message(topic, payload)


def adopt(client: AdminClient, app_id: str = "freekiosk", ref: str = "lobby", **extra) -> dict:
    response = client.post(
        "/api/panels/kiosk",
        json={"id": "hall", "name": "Hall tablet", "app": app_id, "ref": ref, **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


def commands(transport: FakeTransport, topic: str) -> list[str]:
    return [payload for sent, payload, _ in transport.published if sent == topic]


# --- the catalog and the found list -----------------------------------------


def test_the_apps_are_listed_with_what_they_can_do(admin_client) -> None:
    listed = admin_client.get("/api/panels/kiosk/apps").json()["apps"]
    ids = [entry["id"] for entry in listed]
    assert ids == [
        "fully", "freekiosk", "kiosk_satellite", "panel_assistant", "touchkio", "wallpanel"
    ]


def test_apps_on_the_broker_are_found_until_adopted(admin_client, app) -> None:
    broker(app)
    play(app, "freekiosk")
    play(app, "touchkio")
    found = admin_client.get("/api/panels/kiosk/found").json()
    assert found["mqtt_connected"] is True
    refs = {(entry["app"], entry["ref"]) for entry in found["found"]}
    assert refs == {("freekiosk", "freekiosk/lobby"), ("touchkio", "touchkio/rpi_A1B2C3")}

    adopt(admin_client)
    refs = {entry["ref"] for entry in admin_client.get("/api/panels/kiosk/found").json()["found"]}
    assert refs == {"touchkio/rpi_A1B2C3"}


def test_the_test_button_reports_without_saving(admin_client, app) -> None:
    broker(app)
    play(app, "wallpanel")
    body = admin_client.post(
        "/api/panels/kiosk/test", json={"app": "wallpanel", "ref": "mywallpanel"}
    ).json()
    assert body["ok"] is True
    assert body["ref"] == "wallpanel/mywallpanel"
    assert body["status"]["battery_level"] == 39
    assert "current_url" not in body["status"]
    assert admin_client.get("/api/panels").json()["panels"] == []

    missing = admin_client.post(
        "/api/panels/kiosk/test", json={"app": "freekiosk", "ref": "nobody"}
    ).json()
    assert missing["ok"] is False
    assert "No word from FreeKiosk" in missing["error"]

    bad = admin_client.post(
        "/api/panels/kiosk/test", json={"app": "freekiosk", "ref": "freekiosk/+"}
    ).json()
    assert bad["ok"] is False


# --- adopting ------------------------------------------------------------------


def test_adopting_sends_the_app_the_screens_own_page(admin_client, app) -> None:
    transport = broker(app)
    play(app, "freekiosk")
    body = adopt(admin_client)

    panel = body["panel"]
    assert panel["kind"] == "kiosk"
    assert panel["kiosk_app"] == "freekiosk"
    assert panel["kiosk_ref"] == "freekiosk/lobby"
    assert body["device_configured"] is True
    assert "/panel?token=" in body["kiosk_url"]
    # Durably: FreeKiosk's `mode` keeps the page across an app restart.
    sent = commands(transport, "freekiosk/lobby/set/mode")
    assert sent and json.loads(sent[-1]) == {"mode": "webview", "url": body["kiosk_url"]}
    # Never retained, never in the record or the listing.
    assert not any(retain for topic, _, retain in transport.published if "/set/" in topic)
    assert body["token"] not in json.dumps(admin_client.get("/api/panels").json())
    assert app.state.ctx.secrets.get(url_key("hall")) == body["kiosk_url"]


def test_adopting_the_same_screen_twice_is_a_conflict(admin_client, app) -> None:
    broker(app)
    adopt(admin_client)
    again = admin_client.post(
        "/api/panels/kiosk",
        json={"id": "hall2", "name": "Again", "app": "freekiosk", "ref": "freekiosk/lobby"},
    )
    assert again.status_code == 409


def test_an_app_without_a_broker_is_adopted_and_told_later(admin_client) -> None:
    body = adopt(admin_client)
    assert body["device_configured"] is False
    assert "MQTT broker" in body["device_error"]


def test_a_bad_topic_is_refused_in_words(admin_client) -> None:
    response = admin_client.post(
        "/api/panels/kiosk",
        json={"id": "hall", "name": "Hall", "app": "freekiosk", "ref": "freekiosk/#"},
    )
    assert response.status_code in (400, 422)
    assert admin_client.get("/api/panels").json()["panels"] == []


def test_panel_assistant_is_adopted_without_a_page(admin_client, app) -> None:
    body = adopt(admin_client, "panel_assistant", "0f3a5c7e9b1d4f6a8c0e2b4d6f8a0c2e")
    assert body["device_configured"] is False
    assert body["device_error"] is None
    assert "Homeframe app" in body["note"]


async def test_a_poll_records_its_health_and_puts_its_page_back(admin_client, app) -> None:
    transport = broker(app)
    play(app, "freekiosk")
    body = adopt(admin_client)
    ctx = app.state.ctx
    sent_before = len(commands(transport, "freekiosk/lobby/set/mode"))

    await ctx.kiosks.poll_once()

    hall = ctx.panels.get("hall")
    assert hall.is_online is True
    assert hall.health.agent_version == "FreeKiosk 1.2.12"
    assert hall.kiosk_health.battery_level == 85
    assert hall.kiosk_health.charging is True
    # The recorded page is a Home Assistant dashboard, not ours: sent back.
    assert hall.kiosk_health.page_ok is False
    assert len(commands(transport, "freekiosk/lobby/set/mode")) == sent_before + 1
    assert transport.last("hadash/hall/availability") == "online"
    assert transport.last("hadash/hall/battery/state") == "85"

    state = json.loads(recorded("freekiosk")["messages"]["freekiosk/lobby/state"])
    state["webview"]["currentUrl"] = body["kiosk_url"].replace("/panel", "/dashboards/kitchen")
    play(app, "freekiosk", **{"freekiosk/lobby/state": json.dumps(state)})
    await ctx.kiosks.poll_once()
    assert ctx.panels.get("hall").kiosk_health.page_ok is True
    assert len(commands(transport, "freekiosk/lobby/set/mode")) == sent_before + 1


async def test_night_off_turns_the_screen_off_through_the_app(admin_client, app) -> None:
    transport = broker(app)
    play(app, "freekiosk")
    adopt(admin_client)
    admin_client.patch(
        "/api/panels/hall", json={"screen": {**ALWAYS_NIGHT, "night_mode": "off"}}
    )
    await app.state.ctx.kiosks.poll_once()
    assert commands(transport, "freekiosk/lobby/set/screen")[-1:] == ["OFF"]


async def test_an_offline_app_is_offline_and_says_why(admin_client, app) -> None:
    broker(app)
    play(app, "freekiosk", **{"freekiosk/lobby/availability": "offline"})
    adopt(admin_client)
    await app.state.ctx.kiosks.poll_once()
    hall = app.state.ctx.panels.get("hall")
    assert hall.is_online is False
    assert "offline" in hall.kiosk_health.unreachable
    listed = admin_client.get("/api/panels").json()["panels"]
    assert listed[0]["kiosk_health"]["unreachable"]


def test_deleting_an_adopted_screen_shreds_its_page(admin_client, app) -> None:
    broker(app)
    adopt(admin_client)
    assert app.state.ctx.secrets.has(url_key("hall"))
    assert admin_client.delete("/api/panels/hall").status_code == 200
    assert not app.state.ctx.secrets.has(url_key("hall"))


def test_remote_taps_say_the_app_cannot(admin_client, app) -> None:
    broker(app)
    adopt(admin_client)
    response = admin_client.post("/api/panels/hall/remote/tap", json={"x": 1, "y": 1})
    assert response.status_code == 409
    assert "Homeframe app" in response.json()["detail"]


def test_a_rotated_token_is_sent_to_the_app(admin_client, app) -> None:
    transport = broker(app)
    first = adopt(admin_client)
    rotated = admin_client.post("/api/panels/hall/token").json()
    assert rotated["kiosk_url"] != first["kiosk_url"]
    sent = commands(transport, "freekiosk/lobby/set/mode")
    assert json.loads(sent[-1])["url"] == rotated["kiosk_url"]


# --- the switch to the Homeframe app -------------------------------------------


def test_pairing_the_homeframe_app_onto_an_adopted_screen_takes_it_over(
    admin_client: AdminClient, app
) -> None:
    broker(app)
    admin_client.put("/api/dashboards/kitchen", json=window_board("kitchen"))
    admin_client.post("/api/dashboards/kitchen/publish")
    adopt(admin_client, dashboard_id="kitchen")
    with without_session(admin_client) as raw:
        started = raw.post("/api/pair/start", json={"kind": "tablet", "label": "Tablet"}).json()
    claimed = admin_client.post(
        "/api/pair/claim", json={"code": started["code"], "existing": "hall"}
    )
    assert claimed.status_code == 200, claimed.text
    hall = app.state.ctx.panels.get("hall")
    assert hall.kind == "agent"
    assert hall.kiosk_app is None and hall.kiosk_ref is None
    assert hall.dashboard_id == "kitchen"
    assert not app.state.ctx.secrets.has(url_key("hall"))


# --- the driver, on its own loop ----------------------------------------------


def _driver(tmp_path):
    panels = PanelStore(JsonStore(tmp_path / "store"))
    secrets = SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key")
    directives = DirectiveBus()
    screens = ScreenScheduler(panels, None, directives)
    mqtt = MqttBridge(panels, directives)
    transport = FakeTransport()
    mqtt.attach(transport)
    hub = KioskMqtt(mqtt)
    hub.start()
    mqtt.on_connect()
    bridge = KioskBridge(
        panels, secrets, directives, screens, mqtt,
        adapter_for=lambda panel: adapter_for(panel.kiosk_app, hub, panel.kiosk_ref),
    )
    return panels, directives, mqtt, transport, bridge


async def test_directives_reach_the_app_as_its_commands(tmp_path) -> None:
    """The bridge is the screen's agent on the bus: whatever drives a Pi drives it."""
    panels, directives, _mqtt, transport, bridge = _driver(tmp_path)
    panels.create("hall", "Hall", kind="kiosk", kiosk_app="touchkio",
                  kiosk_ref="touchkio/rpi_A1B2C3")
    await bridge.start(interval=3600)
    try:
        directives.screen_power("hall", False)
        directives.brightness("hall", 40)
        directives.navigate("hall", "http://hf.example.com/dashboards/kitchen")
        directives.reload("hall")
        directives.screensaver("hall", "on", mode="ambient")
        await asyncio.sleep(0.2)
    finally:
        await bridge.stop()
    sent = [(t, p) for t, p, _ in transport.published if t.startswith("touchkio/")]
    assert sent == [
        ("touchkio/rpi_A1B2C3/display/power/set", "OFF"),
        ("touchkio/rpi_A1B2C3/display/brightness/set", "40"),
        ("touchkio/rpi_A1B2C3/page_url/set", "http://hf.example.com/dashboards/kitchen"),
        ("touchkio/rpi_A1B2C3/refresh/execute", "PRESS"),
    ]


async def test_what_an_app_cannot_do_is_never_sent(tmp_path) -> None:
    panels, directives, _mqtt, transport, bridge = _driver(tmp_path)
    panels.create("hall", "Hall", kind="kiosk", kiosk_app="wallpanel",
                  kiosk_ref="wallpanel/mywallpanel")
    await bridge.start(interval=3600)
    try:
        directives.screen_power("hall", False)
        directives.screen_power("hall", True)
        await asyncio.sleep(0.2)
    finally:
        await bridge.stop()
    sent = [json.loads(p) for t, p, _ in transport.published if t.startswith("wallpanel/")]
    assert sent == [{"wake": True}]


async def test_an_app_whose_page_does_not_last_is_sent_it_when_back(tmp_path) -> None:
    panels, _directives, mqtt, transport, bridge = _driver(tmp_path)
    panels.create("hall", "Hall", kind="kiosk", kiosk_app="wallpanel",
                  kiosk_ref="wallpanel/mywallpanel")
    bridge.store_url("hall", "http://hf.example.com/panel?token=t")
    for topic, payload in recorded("wallpanel")["messages"].items():
        mqtt.on_message(topic, payload)

    def urls() -> list[str]:
        return [
            json.loads(p)["url"] for t, p, _ in transport.published
            if t == "wallpanel/mywallpanel/command" and "url" in json.loads(p)
        ]

    await bridge.poll_once()
    assert urls() == ["http://hf.example.com/panel?token=t"]
    await bridge.poll_once()
    assert len(urls()) == 1  # Not every tick.

    mqtt.on_message("wallpanel/mywallpanel/connection", "offline")
    await bridge.poll_once()
    mqtt.on_message("wallpanel/mywallpanel/connection", "online")
    # Backing off after one failed look: the next tick is skipped at most once.
    await bridge.poll_once()
    await bridge.poll_once()
    assert len(urls()) == 2


async def test_an_unknown_screen_state_is_sent_once_per_change(tmp_path) -> None:
    """Panel Assistant-style: no reading of its own, so the decision is sent
    on change and not every tick."""
    panels, _directives, mqtt, transport, bridge = _driver(tmp_path)
    panels.create(
        "hall", "Hall", kind="kiosk", kiosk_app="freekiosk", kiosk_ref="freekiosk/lobby",
        screen=ScreenPolicy(**ALWAYS_NIGHT, night_mode="off"),
    )
    mqtt.on_message("freekiosk/lobby/availability", "online")
    mqtt.on_message("freekiosk/lobby/state", json.dumps({"device": {"version": "1.2.12"}}))
    await bridge.poll_once()
    await bridge.poll_once()
    assert [p for t, p, _ in transport.published if t == "freekiosk/lobby/set/screen"] == ["OFF"]


# --- Fully Kiosk, behind the same interface -------------------------------------


@pytest.fixture
def tablet():
    with mock_fully() as server:
        yield server


async def test_fully_speaks_the_common_interface(tablet) -> None:
    adapter = FullyAdapter(FullyClient(tablet.host, DEFAULT_PASSWORD))
    status = await adapter.status()
    assert status.online is True
    assert status.app_version == "1.57.2"
    assert status.battery_level == 76
    await adapter.set_url("http://hf.example.com/panel?token=t")
    await adapter.brightness(50)
    await adapter.screen(False)
    assert tablet.state.start_url == "http://hf.example.com/panel?token=t"
    assert tablet.state.screen_on is False

    wrong = await FullyAdapter(FullyClient(tablet.host, "wrong")).status()
    assert wrong.online is False
    assert wrong.reason


# --- Kiosk Satellite (#84): Home Assistant's ESPHome device, and its remote admin ---


@pytest.fixture
def satellite(app, monkeypatch):
    """A Kiosk Satellite kiosk in Home Assistant, and its remote admin on the LAN."""
    import httpx

    from homeframe.kiosk import kiosk_satellite as ks
    from tests.unit.test_kiosk_satellite import FakeRemoteAdmin
    from tests.unit.test_kiosk_satellite import satellite as recorded_satellite

    kiosks, states, services, device_id = recorded_satellite()
    app.state.ctx.kiosk_ha = kiosks
    admin = FakeRemoteAdmin()
    monkeypatch.setattr(ks, "transport", httpx.MockTransport(admin))
    return device_id, admin, services, states


def loaded(admin) -> list[str]:
    return [body["url"] for _h, path, body, _a in admin.requests
            if path == "/api/commands/loadUrl"]


def test_kiosk_satellite_is_found_in_home_assistant(admin_client, satellite) -> None:
    device_id, *_ = satellite
    found = admin_client.get("/api/panels/kiosk/found").json()["found"]
    assert {
        "app": "kiosk_satellite", "ref": device_id, "name": "ks-kitchen-tablet",
        "detail": "light.ks_kitchen_tablet_screen", "address": "http://192.0.2.40:2324",
    } in found


def test_kiosk_satellite_test_tries_its_password_and_keeps_nothing(
    admin_client, app, satellite
) -> None:
    device_id, admin, *_ = satellite
    wrong = admin_client.post(
        "/api/panels/kiosk/test",
        json={"app": "kiosk_satellite", "ref": device_id, "password": "wrong"},
    ).json()
    assert wrong["ok"] is False
    assert "refused that password" in wrong["error"]
    right = admin_client.post(
        "/api/panels/kiosk/test",
        json={"app": "kiosk_satellite", "ref": device_id, "password": "correct horse"},
    ).json()
    assert right["ok"] is True
    assert right["sets_page"] is True
    assert right["status"]["battery_level"] == 64
    assert loaded(admin) == []
    assert app.state.ctx.panels.list() == []


def test_kiosk_satellite_is_sent_its_page_through_its_remote_admin(
    admin_client, app, satellite
) -> None:
    from homeframe.kiosk.bridge import remote_key

    device_id, admin, *_ = satellite
    body = adopt(admin_client, "kiosk_satellite", device_id, password="correct horse")
    assert body["device_configured"] is True
    assert loaded(admin) == [body["kiosk_url"]]
    secrets = app.state.ctx.secrets
    stored = json.loads(secrets.get(remote_key("hall")))
    assert stored == {"url": "http://192.0.2.40:2324", "token": "ks-token-1", "typed": False}
    assert "correct horse" not in json.dumps(app.state.ctx.panels.get("hall").public())

    assert admin_client.delete("/api/panels/hall").status_code == 200
    assert not secrets.has(remote_key("hall"))


async def test_kiosk_satellite_without_its_password_is_driven_and_told_later(
    admin_client, app, satellite
) -> None:
    device_id, admin, services, _states = satellite
    body = adopt(admin_client, "kiosk_satellite", device_id)
    assert body["device_configured"] is False
    assert body["device_error"] is None
    assert "custom page" in body["note"]
    assert loaded(admin) == []

    admin_client.patch("/api/panels/hall", json={"screen": {**ALWAYS_NIGHT, "night_mode": "off"}})
    await app.state.ctx.kiosks.poll_once()
    hall = app.state.ctx.panels.get("hall")
    assert hall.is_online is True
    assert hall.health.agent_version == "Kiosk Satellite 1.42.0"
    health = hall.kiosk_health
    assert (health.battery_level, health.charging, health.page_ok) == (64, True, False)
    assert health.voice_entity == "assist_satellite.ks_kitchen_tablet_assist_satellite"
    assert health.speaker_entity == "media_player.ks_kitchen_tablet"
    assert health.sets_page is False
    assert ("light", "turn_off", {}, "light.ks_kitchen_tablet_screen") in services.calls
    assert loaded(admin) == []  # Its page is not ours, but there is no way to send it.

    given = admin_client.post(
        "/api/panels/hall/kiosk/remote", json={"password": "correct horse"}
    ).json()
    assert given["device_configured"] is True
    assert loaded(admin) == [body["kiosk_url"]]
    refused = admin_client.post("/api/panels/hall/kiosk/remote", json={"password": "wrong"})
    assert refused.status_code == 422
    assert "refused that password" in refused.json()["detail"]


def test_only_a_kiosk_satellite_screen_takes_a_remote_admin(admin_client, app) -> None:
    broker(app)
    adopt(admin_client)
    response = admin_client.post("/api/panels/hall/kiosk/remote", json={"password": "x"})
    assert response.status_code == 422
    assert admin_client.post(
        "/api/panels/nobody/kiosk/remote", json={"password": "x"}
    ).status_code == 404


# --- FreeKiosk through its REST API (#72) -------------------------------------


@pytest.fixture
def rest_tablet(monkeypatch):
    import httpx

    from homeframe.kiosk import freekiosk_rest as fk
    from tests.unit.test_freekiosk_rest import FakeTablet

    fake = FakeTablet()
    monkeypatch.setattr(fk, "transport", httpx.MockTransport(fake))
    return fake


REST = {"transport": "rest", "address": "192.0.2.40"}


def test_freekiosk_rest_test_needs_the_right_key(admin_client, rest_tablet) -> None:
    bad = admin_client.post(
        "/api/panels/kiosk/test", json={"app": "freekiosk", **REST, "api_key": "nope"}
    ).json()
    assert bad["ok"] is False and "API key" in bad["error"]
    good = admin_client.post(
        "/api/panels/kiosk/test", json={"app": "freekiosk", **REST, "api_key": "test-key-123"}
    ).json()
    assert good["ok"] is True and good["ref"] == "rest:192.0.2.40:8080"
    assert "test-key-123" not in json.dumps(good)
    assert admin_client.get("/api/panels").json()["panels"] == []


def test_freekiosk_rest_is_adopted_driven_and_forgotten(admin_client, app, rest_tablet) -> None:
    from homeframe.kiosk.bridge import remote_key

    body = adopt(admin_client, "freekiosk", "", api_key="test-key-123", **REST)
    assert body["device_configured"] is True
    assert body["panel"]["kiosk_ref"] == "rest:192.0.2.40:8080"
    mode = [b for _m, path, b in rest_tablet.requests if path == "/api/mode"]
    assert mode == [{"mode": "webview", "url": body["kiosk_url"]}]
    ctx = app.state.ctx
    stored = json.loads(ctx.secrets.get(remote_key("hall")))
    assert stored == {"url": "http://192.0.2.40:8080", "key": "test-key-123"}
    assert "test-key-123" not in json.dumps(ctx.panels.get("hall").public())
    assert "test-key-123" not in json.dumps(body)

    again = admin_client.post(
        "/api/panels/kiosk",
        json={"id": "hall2", "name": "Again", "app": "freekiosk",
              "api_key": "test-key-123", **REST},
    )
    assert again.status_code == 409

    assert admin_client.delete("/api/panels/hall").status_code == 200
    assert not ctx.secrets.has(remote_key("hall"))


async def test_freekiosk_rest_screen_is_polled_and_commanded(
    admin_client, app, rest_tablet
) -> None:
    adopt(admin_client, "freekiosk", "", api_key="test-key-123", **REST)
    ctx = app.state.ctx
    panel = ctx.panels.get("hall")
    await ctx.kiosks.poll_once()
    hall = ctx.panels.get("hall")
    assert hall.is_online is True
    assert hall.health.agent_version == "FreeKiosk 2.1.0"
    assert hall.kiosk_health.battery_level == 85
    await ctx.kiosks.adapter(panel).screen(False)
    assert ("POST", "/api/screen/off", None) in rest_tablet.requests


def test_a_rest_reference_cannot_be_typed_as_an_mqtt_topic(admin_client) -> None:
    response = admin_client.post(
        "/api/panels/kiosk/test", json={"app": "freekiosk", "ref": "rest:192.0.2.40:8080"}
    ).json()
    assert response["ok"] is False


def test_rest_is_freekiosk_only_and_needs_an_address(admin_client) -> None:
    for body in (
        {"app": "touchkio", **REST},
        {"app": "freekiosk", "transport": "rest", "address": "not an address"},
    ):
        assert admin_client.post("/api/panels/kiosk/test", json=body).json()["ok"] is False


def test_a_rest_tablets_address_and_key_can_be_changed_in_place(
    admin_client, app, rest_tablet
) -> None:
    """#263: no remove-and-add; the tablet must answer before anything is saved."""
    from homeframe.kiosk.bridge import remote_key

    adopt(admin_client, "freekiosk", "", api_key="test-key-123", **REST)
    ctx = app.state.ctx

    def stored() -> dict:
        return json.loads(ctx.secrets.get(remote_key("hall")))

    # A wrong key: FreeKiosk's reason, and the working pair is kept.
    refused = admin_client.post("/api/panels/hall/kiosk/rest", json={"api_key": "nope"})
    assert refused.status_code == 422 and "API key" in refused.json()["detail"]
    assert stored() == {"url": "http://192.0.2.40:8080", "key": "test-key-123"}
    assert admin_client.post(
        "/api/panels/hall/kiosk/rest", json={"address": "not an address"}
    ).status_code == 422

    # The tablet's key changed; then it moved.
    rest_tablet.key = "new-key-456"
    rest_tablet.requests.clear()
    body = admin_client.post("/api/panels/hall/kiosk/rest", json={"api_key": "new-key-456"})
    assert body.status_code == 200 and body.json()["device_configured"] is True
    assert stored() == {"url": "http://192.0.2.40:8080", "key": "new-key-456"}
    assert [path for _m, path, _b in rest_tablet.requests] == ["/api/status", "/api/mode"]
    moved = admin_client.post(
        "/api/panels/hall/kiosk/rest", json={"address": "192.0.2.41:9000"}
    ).json()
    assert moved["panel"]["kiosk_ref"] == "rest:192.0.2.41:9000"
    assert stored() == {"url": "http://192.0.2.41:9000", "key": "new-key-456"}
    assert ctx.panels.get("hall").kiosk_ref == "rest:192.0.2.41:9000"
    for answer in (refused.json(), body.json(), moved):
        assert "key-" not in json.dumps(answer)

    # No key at all now.
    rest_tablet.key = ""
    assert admin_client.post("/api/panels/hall/kiosk/rest", json={"api_key": ""}).status_code == 200
    assert stored()["key"] == ""


def test_a_rest_change_cannot_take_another_screens_address_or_another_kind(
    admin_client, app, rest_tablet
) -> None:
    adopt(admin_client, "freekiosk", "", api_key="test-key-123", **REST)
    other = admin_client.post(
        "/api/panels/kiosk",
        json={"id": "den", "name": "Den", "app": "freekiosk", "transport": "rest",
              "address": "192.0.2.50", "api_key": "test-key-123"},
    )
    assert other.status_code == 201
    taken = admin_client.post("/api/panels/den/kiosk/rest", json={"address": "192.0.2.40"})
    assert taken.status_code == 409
    assert app.state.ctx.panels.get("den").kiosk_ref == "rest:192.0.2.50:8080"
    assert admin_client.post("/api/panels/nobody/kiosk/rest", json={}).status_code == 404


def test_only_a_rest_freekiosk_takes_a_rest_change(admin_client, app) -> None:
    broker(app)
    adopt(admin_client)
    assert admin_client.post(
        "/api/panels/hall/kiosk/rest", json={"address": "192.0.2.40"}
    ).status_code == 422


def test_a_rest_tablet_at_an_ipv6_address_is_adopted(admin_client, app, rest_tablet) -> None:
    body = adopt(
        admin_client, "freekiosk", "", api_key="test-key-123",
        transport="rest", address="2001:db8::40",
    )
    assert body["panel"]["kiosk_ref"] == "rest:[2001:db8::40]:8080"
    assert body["device_configured"] is True
    # The same tablet, typed the long way, is the same screen.
    again = admin_client.post(
        "/api/panels/kiosk",
        json={"id": "hall2", "name": "Again", "app": "freekiosk", "transport": "rest",
              "address": "[2001:0db8:0:0:0:0:0:40]:8080", "api_key": "test-key-123"},
    )
    assert again.status_code == 409
    assert admin_client.get("/api/panels").json()["panels"][0]["kiosk_ref"] == (
        "rest:[2001:db8::40]:8080"
    )


# --- looking for FreeKiosk (#271) ------------------------------------------------


def test_looking_for_freekiosk_is_for_admins_and_looks_only_where_the_server_is(
    admin_client, monkeypatch
) -> None:
    from homeframe.kiosk import freekiosk_find

    asked: list[tuple[str, int]] = []

    async def probe(address: str, port: int):
        asked.append((address, port))
        return None

    monkeypatch.setattr(
        freekiosk_find, "host_networks", lambda: (["10.44.0.7/24", "203.0.113.9/24"], "host")
    )
    monkeypatch.setattr(freekiosk_find, "_get", probe)
    monkeypatch.setattr(freekiosk_find, "_looks", freekiosk_find.RateLimiter(1, 60))
    with without_session(admin_client) as raw:
        assert raw.post("/api/panels/kiosk/freekiosk/look", json={}).status_code in (401, 403)
    body = admin_client.post("/api/panels/kiosk/freekiosk/look", json={"port": 8181}).json()
    assert body == {"found": [], "subnets": ["10.44.0.0/24"], "port": 8181, "bridge": False}
    assert len(asked) == 253 and all(a.startswith("10.44.0.") and p == 8181 for a, p in asked)
    assert admin_client.post("/api/panels/kiosk/freekiosk/look", json={}).status_code == 429
    low = admin_client.post("/api/panels/kiosk/freekiosk/look", json={"port": 80})
    assert low.status_code == 422
