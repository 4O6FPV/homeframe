"""Fully Kiosk devices in the panel fleet (#114).

An Android tablet registers like a panel and is then entirely served: the
server pushes its kiosk URL, polls its health on the heartbeat cadence, and
drives its screen from the same ScreenPolicy the Pi agents obey. These tests
run the real driver against a fake tablet (tests/doubles/mock_fully.py) over
real HTTP, and assert at the device: what state the tablet ends up in, not
what the server meant to say.

The through-line is the credential. Fully's API wants its admin password in
every URL, so the password's absence — from records, from API responses, from
log lines, from error chains — is asserted here as behavior, not assumed as
discipline.
"""

from __future__ import annotations

import asyncio

import pytest

from homeframe.core.directives import DirectiveBus
from homeframe.fully.bridge import FullyBridge, password_key, start_url_key
from homeframe.fully.client import FullyError, percent_to_fully
from homeframe.models.panel import Panel, ScreenPolicy
from homeframe.mqtt.bridge import MqttBridge
from homeframe.rules.screen import ScreenScheduler
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore
from homeframe.storage.secrets import SecretStore
from tests.conftest import AdminClient
from tests.doubles.mock_fully import DEFAULT_PASSWORD, MockFully, mock_fully
from tests.integration.test_mqtt_bridge import FakeTransport

# A window that is always "night", so a policy decision is deterministic no
# matter when the suite runs (the clock is pinned to midday, see below).
#
# `night_idle_seconds: 0` because these tests want the *settled* night state:
# night now grants a grace window after the last activity, and a scheduler that
# has never seen a panel counts "never" as just-active — so with the default 60s
# the first poll after registration would find every tablet lawfully awake.
# The window is 00:00 to 23:59, and `is_night` is `start <= now < end`, so the tests
# below pin the scheduler clock to midday (`midday_clock`) instead of trusting it.
pytestmark = pytest.mark.usefixtures("midday_clock")
ALWAYS_NIGHT = {"night_start": "00:00", "night_end": "23:59", "night_idle_seconds": 0}


@pytest.fixture
def device() -> MockFully:
    with mock_fully() as server:
        yield server


def register(client: AdminClient, device: MockFully, panel_id: str = "hall") -> dict:
    response = client.post(
        "/api/panels/fully",
        json={
            "id": panel_id,
            "name": "Hall tablet",
            "host": device.host,
            "password": DEFAULT_PASSWORD,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


# --- registration -----------------------------------------------------------


def test_registering_configures_the_tablet_and_issues_a_token(
    admin_client, device
) -> None:
    """One POST: record created, token issued, and the tablet itself pointed
    at `/panel?token=…` — as a *setting*, so it survives an app restart."""
    body = register(admin_client, device)

    assert body["device_configured"] is True
    assert body["panel"]["kind"] == "fully"
    assert body["panel"]["fully_host"] == device.host
    assert body["panel"]["has_token"] is True

    # The device was told, and told durably: startURL setting plus a load now.
    assert device.state.start_url == body["kiosk_url"]
    assert device.state.current_page == body["kiosk_url"]
    assert "/panel?token=" in device.state.start_url
    assert "setStringSetting" in device.commands
    assert "loadStartUrl" in device.commands

    # And it appears in the same list as every other panel.
    listed = admin_client.get("/api/panels").json()["panels"]
    hall = next(panel for panel in listed if panel["id"] == "hall")
    assert hall["kind"] == "fully"


def test_registration_survives_a_tablet_that_is_off(admin_client) -> None:
    """Register-then-power-on must work in either order: the record and its
    secrets are exactly what the poll loop needs to converge the device later."""
    response = admin_client.post(
        "/api/panels/fully",
        json={
            "id": "hall",
            "name": "Hall tablet",
            "host": "127.0.0.1:1",
            "password": DEFAULT_PASSWORD,
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["device_configured"] is False
    assert body["device_error"]
    assert admin_client.get("/api/panels/hall").json()["kind"] == "fully"


def test_duplicate_id_is_a_conflict(admin_client, device) -> None:
    register(admin_client, device)
    response = admin_client.post(
        "/api/panels/fully",
        json={"id": "hall", "name": "Again", "host": device.host, "password": "x"},
    )
    assert response.status_code == 409


def test_test_connection_reports_the_device_without_saving(admin_client, device) -> None:
    response = admin_client.post(
        "/api/panels/fully/test",
        json={"host": device.host, "password": DEFAULT_PASSWORD},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["device_name"] == "Lenovo Tab M10"
    # Testing registers nothing.
    assert admin_client.get("/api/panels").json()["panels"] == []


def test_test_connection_is_honest_about_a_wrong_password(admin_client, device) -> None:
    response = admin_client.post(
        "/api/panels/fully/test",
        json={"host": device.host, "password": "wrong"},
    )
    body = response.json()
    assert body["ok"] is False
    assert "refused" in body["error"]


def test_a_tablet_address_with_a_path_is_refused_before_any_request(admin_client) -> None:
    for path in ("/api/panels/fully/test", "/api/panels/fully"):
        response = admin_client.post(
            path,
            json={"id": "hall", "name": "Hall", "host": "http://192.0.2.9/x?y", "password": "x"},
        )
        assert response.status_code == 422
    # Nor stored by an edit: the tablet would go quiet instead of saying why.
    response = admin_client.patch("/api/panels/hall", json={"fully_host": "http://192.0.2.9/x?y"})
    assert response.status_code == 422


# --- heartbeat and health ---------------------------------------------------


async def test_poll_records_last_seen_and_health_like_an_agent_report(
    admin_client, app, device
) -> None:
    register(admin_client, device)
    ctx = app.state.ctx
    transport = FakeTransport()
    ctx.mqtt.attach(transport)

    before = ctx.panels.get("hall")
    assert before.last_seen is None
    assert before.is_online is False

    await ctx.fully.poll_once()

    hall = ctx.panels.get("hall")
    assert hall.last_seen is not None
    assert hall.is_online is True
    assert hall.screen_state == "on"
    assert hall.health.agent_version == "fully 1.57.2"

    # MQTT parity with the agent's report path: availability and state.
    assert transport.last("hadash/hall/availability") == "online"
    assert transport.last("hadash/hall/screen/state") == "ON"
    assert transport.last("hadash/hall/brightness/state") == "100"


async def test_an_unreachable_tablet_ages_out_like_a_silent_agent(
    admin_client, app, device
) -> None:
    """No fake heartbeats: a dark tablet's `last_seen` simply stops moving, and
    MQTT availability says offline — the same story a silent Pi tells."""
    register(admin_client, device)
    ctx = app.state.ctx
    transport = FakeTransport()
    ctx.mqtt.attach(transport)

    device.respond_500 = True
    await ctx.fully.poll_once()

    assert ctx.panels.get("hall").last_seen is None
    assert transport.last("hadash/hall/availability") == "offline"


# --- an unreachable tablet backs off and quiets down -------------------------
#
# The Living Room tablet went in a drawer and the bridge polled — and warned
# about — it every 33s for seven days: 18,282 fully_unreachable lines, 74% of
# the entire log, plus a panel record rewritten to disk on every failed poll.
# A device that has stopped answering is one fact, said once per state change.


async def test_an_unreachable_tablet_backs_off_instead_of_redialling(
    admin_client, app, device
) -> None:
    register(admin_client, device)
    ctx = app.state.ctx
    device.password = "rotated-away"  # every poll now fails, and is recorded

    await ctx.fully.poll_once()  # failure 1 — attempted
    await ctx.fully.poll_once()  # failure 2 — attempted, then one tick out
    attempts = len(device.requests)

    await ctx.fully.poll_once()  # sat out: the device is not dialed
    assert len(device.requests) == attempts

    await ctx.fully.poll_once()  # the backoff elapsed; attempted again
    assert len(device.requests) > attempts


async def test_a_tablet_answering_again_resets_the_backoff(
    admin_client, app, device
) -> None:
    register(admin_client, device)
    ctx = app.state.ctx

    device.password = "rotated-away"
    await ctx.fully.poll_once()  # failure 1: no ticks out yet
    device.password = DEFAULT_PASSWORD
    await ctx.fully.poll_once()  # answers: the ledger clears

    assert ctx.fully._failures == {}
    assert ctx.panels.get("hall").last_seen is not None


async def test_unreachable_is_one_warning_per_state_change(
    admin_client, app, device, capsys
) -> None:
    """Mirroring the HA client's transition-only pattern: the loss is one
    warning, the repeats are debug, and the recovery is said at the same level
    as the loss — or the log shows a tablet dying and never coming back."""
    register(admin_client, device)
    ctx = app.state.ctx
    capsys.readouterr()

    device.respond_500 = True
    await ctx.fully.poll_once()  # failure 1: the warning
    await ctx.fully.poll_once()  # failure 2: debug, below the floor

    logged = capsys.readouterr()
    output = logged.out + logged.err
    assert output.count("fully_unreachable") == 1

    device.respond_500 = False
    await ctx.fully.poll_once()  # sat out (failure 2 bought one tick)
    await ctx.fully.poll_once()  # answers again

    logged = capsys.readouterr()
    assert "fully_reachable_again" in logged.out + logged.err


async def test_a_dead_tablets_record_is_not_rewritten_every_poll(
    admin_client, app, device
) -> None:
    """The same silence twice is not news: livingroomtab.json was rewritten
    every 33s for a tablet that had been off for days. But every Nth failure
    still bumps `reported_at`, so the admin's "as of" timestamp says how
    recently the device was last asked rather than freezing when it died."""
    register(admin_client, device)
    ctx = app.state.ctx

    device.respond_500 = True
    await ctx.fully.poll_once()  # failure 1: the reason is written
    first = ctx.panels.get("hall").fully_health.reported_at
    assert first is not None

    saves: list[str] = []
    original = ctx.panels.save

    def counting_save(panel):
        saves.append(panel.id)
        return original(panel)

    ctx.panels.save = counting_save
    try:
        await ctx.fully.poll_once()  # failure 2: same silence, no write
        assert saves == []

        # Fast-forward to the slow cadence without sitting through the backoff.
        ctx.fully._failures["hall"] = 10
        ctx.fully._skip_ticks.pop("hall", None)
        await ctx.fully.poll_once()  # failure 11: the periodic bump
        assert saves == ["hall"]
    finally:
        ctx.panels.save = original
    assert ctx.panels.get("hall").fully_health.reported_at != first


async def test_a_new_failure_reason_is_recorded_immediately(
    admin_client, app, device
) -> None:
    """Three different errands hide behind "not answering"; when the errand
    changes mid-outage, the record must say so without waiting for the bump."""
    register(admin_client, device)
    ctx = app.state.ctx

    device.password = "rotated-away"
    await ctx.fully.poll_once()  # failure 1: refused the password
    assert "refused" in ctx.panels.get("hall").fully_health.unreachable

    device.respond_500 = True
    await ctx.fully.poll_once()  # failure 2: a different rung broke
    assert "500" in ctx.panels.get("hall").fully_health.unreachable


# --- health in the device's own words ---------------------------------------
#
# The bug this section exists for: a tablet with its screen on, the right page
# loaded, 68% battery and a heartbeat seconds old was reported in the admin as
# "No screen", at danger, indefinitely. Nothing was wrong with it. It was being
# asked a Pi's questions — is a browser subscribed, is the DevTools port open,
# how many frames — which an Android tablet cannot answer and never will, and
# every unanswerable question was being read as a "no".
#
# So: a panel that is fine is never reported broken, a panel that is broken says
# which rung broke, and a rung nobody can observe stays unknown in both
# directions.


async def test_a_healthy_tablet_is_never_reported_as_having_no_screen(
    admin_client, app, device
) -> None:
    register(admin_client, device)
    await app.state.ctx.fully.poll_once()

    hall = next(
        panel
        for panel in admin_client.get("/api/panels").json()["panels"]
        if panel["id"] == "hall"
    )

    # The field that called this tablet dead. `False` is the one answer it must
    # never give for a device class that cannot register a browser subscription;
    # unknown is honest, and the tablet's own rungs are below.
    assert hall["screen_connected"] is None

    health = hall["fully_health"]
    assert health["device_name"] == "Lenovo Tab M10"
    assert health["app_version"] == "1.57.2"
    assert health["battery_level"] == 76
    assert health["plugged_in"] is True
    assert health["screen_on"] is True
    assert health["foreground"] is True
    assert health["page_ok"] is True
    assert health["unreachable"] is None


async def test_an_unreachable_tablet_names_the_rung_that_failed(
    admin_client, app, device
) -> None:
    """"Unhealthy" sends nobody anywhere. Which rung failed, and why, does."""
    register(admin_client, device)
    ctx = app.state.ctx
    await ctx.fully.poll_once()

    device.respond_500 = True
    await ctx.fully.poll_once()

    health = ctx.panels.get("hall").fully_health
    assert health.unreachable and "500" in health.unreachable

    # Identity survives — this is still that tablet. Everything that was only
    # true at the last reading does not: a screen reported on ten minutes ago is
    # not evidence about a device that has stopped answering, and standing on it
    # would be the same lie as the one this section is about, told the other way.
    assert health.device_name == "Lenovo Tab M10"
    assert health.app_version == "1.57.2"
    assert health.screen_on is None
    assert health.battery_level is None
    assert health.page_ok is None


async def test_a_wrong_password_says_so_rather_than_saying_nothing(
    admin_client, app, device
) -> None:
    """Three different errands hide behind "the tablet is not answering": it is
    off, it moved, or somebody re-typed its password. The rung names which."""
    register(admin_client, device)
    device.password = "rotated-away"
    await app.state.ctx.fully.poll_once()

    health = app.state.ctx.panels.get("hall").fully_health
    assert "refused" in health.unreachable
    assert DEFAULT_PASSWORD not in health.unreachable


async def test_an_empty_current_page_is_unknown_rather_than_wrong(
    admin_client, app, device
) -> None:
    """A real tablet returned an empty `currentPage` while showing the panel
    perfectly well, with its start URL correct. Reading that as "wrong page" is
    exactly how a working wall gets reported as a broken one."""
    register(admin_client, device)
    device.state.current_page = ""
    await app.state.ctx.fully.poll_once()

    assert app.state.ctx.panels.get("hall").fully_health.page_ok is None


async def test_an_app_that_lost_the_foreground_is_a_wrong_page(
    admin_client, app, device
) -> None:
    """The one case where an empty page means something: whatever Fully is
    holding, it is not what anybody is looking at."""
    register(admin_client, device)
    device.state.current_page = ""
    device.state.app_in_foreground = False
    await app.state.ctx.fully.poll_once()

    health = app.state.ctx.panels.get("hall").fully_health
    assert health.page_ok is False
    assert health.foreground is False


async def test_a_rotated_token_does_not_read_as_a_different_page(
    admin_client, app, device
) -> None:
    """Both URLs carry a token. Comparing them whole would report every tablet
    as showing the wrong page for the moment between a rotation and the reload
    — a fault invented by the check rather than found by it."""
    register(admin_client, device)
    admin_client.post("/api/panels/hall/token")
    # The device is still on the old URL's *path*, which is the panel.
    device.state.current_page = "http://testserver/panel?token=the-old-one"
    await app.state.ctx.fully.poll_once()

    assert app.state.ctx.panels.get("hall").fully_health.page_ok is True


def test_a_pi_panel_keeps_the_browser_answer_it_always_had(admin_client, app) -> None:
    """The tablet's third state must not soften the Pi's second one: for a panel
    that *can* register a browser, its absence is still a fault and still says
    so. This is the case that cost hours on the kitchen wall."""
    admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"})
    listed = admin_client.get("/api/panels").json()["panels"]
    kitchen = next(panel for panel in listed if panel["id"] == "kitchen")
    assert kitchen["screen_connected"] is False
    assert kitchen["fully_health"] is None

    app.state.ctx.directives.subscribe("kitchen", lambda _directive: None, kind="browser")
    listed = admin_client.get("/api/panels").json()["panels"]
    kitchen = next(panel for panel in listed if panel["id"] == "kitchen")
    assert kitchen["screen_connected"] is True


def test_a_tablet_whose_page_is_connected_says_so(admin_client, app, device) -> None:
    """Unknown is the *absence* of evidence, not a refusal to look: when the
    runtime in Fully's browser does hold a socket, that is positive evidence and
    it counts, exactly as it does for a Pi."""
    register(admin_client, device)
    app.state.ctx.directives.subscribe("hall", lambda _directive: None, kind="browser")
    listed = admin_client.get("/api/panels").json()["panels"]
    hall = next(panel for panel in listed if panel["id"] == "hall")
    assert hall["screen_connected"] is True


# --- policy → device commands ----------------------------------------------


async def test_night_off_turns_the_screen_off(admin_client, app, device) -> None:
    register(admin_client, device)
    admin_client.patch(
        "/api/panels/hall", json={"screen": {**ALWAYS_NIGHT, "night_mode": "off"}}
    )
    assert device.state.screen_on is True

    await app.state.ctx.fully.poll_once()
    assert device.state.screen_on is False


async def test_dim_lowers_the_backlight_and_waking_restores_it(
    admin_client, app, device
) -> None:
    """`dim` must map to Fully's brightness, not its screensaver: the page
    keeps rendering and a glance still works — and leaving the night window
    must bring the backlight back rather than stranding the tablet at 12%."""
    register(admin_client, device)
    ctx = app.state.ctx

    admin_client.patch(
        "/api/panels/hall",
        json={"screen": {**ALWAYS_NIGHT, "night_mode": "dim", "night_brightness": 20}},
    )
    await ctx.fully.poll_once()
    assert device.state.screen_on is True
    assert device.state.brightness == percent_to_fully(20)

    # Morning: no night window, no idle — the panel is awake.
    admin_client.patch("/api/panels/hall", json={"screen": {"idle_seconds": 0}})
    await ctx.fully.poll_once()
    assert device.state.brightness == percent_to_fully(100)


async def test_a_restarted_backend_still_restores_the_morning_backlight(
    admin_client, app, device
) -> None:
    """`_dimmed` was process memory: a backend restarted overnight forgot it
    had dimmed the tablet, and the morning restore never fired — the tablet
    sat at night brightness all day. The device's own report is the durable
    copy: a backlight still wearing the dim level while the policy says
    otherwise is corrected whichever process put it there."""
    register(admin_client, device)
    ctx = app.state.ctx
    admin_client.patch(
        "/api/panels/hall",
        json={"screen": {**ALWAYS_NIGHT, "night_mode": "dim", "night_brightness": 20}},
    )
    await ctx.fully.poll_once()
    assert device.state.brightness == percent_to_fully(20)

    # The restart: a fresh bridge remembers nothing it dimmed.
    ctx.fully._dimmed.clear()
    ctx.fully._day_brightness.clear()

    # Morning — same policy, just no longer inside the night window.
    admin_client.patch(
        "/api/panels/hall",
        json={"screen": {"idle_seconds": 0, "night_mode": "dim", "night_brightness": 20}},
    )
    await ctx.fully.poll_once()
    assert device.state.brightness == percent_to_fully(100)


async def test_leaving_dim_restores_the_level_somebody_chose_not_100(
    admin_client, app, device
) -> None:
    """The restore target used to be a hardcoded 100, clobbering whatever a
    person (or an HA automation) had set. The level the backlight wore before
    dim took it is the level it comes back to."""
    register(admin_client, device)
    ctx = app.state.ctx
    device.state.brightness = percent_to_fully(40)

    admin_client.patch(
        "/api/panels/hall",
        json={"screen": {**ALWAYS_NIGHT, "night_mode": "dim", "night_brightness": 20}},
    )
    await ctx.fully.poll_once()
    assert device.state.brightness == percent_to_fully(20)

    admin_client.patch(
        "/api/panels/hall",
        json={"screen": {"idle_seconds": 0, "night_mode": "dim", "night_brightness": 20}},
    )
    await ctx.fully.poll_once()
    assert device.state.brightness == percent_to_fully(40)


async def test_a_chosen_daytime_brightness_is_never_fought(
    admin_client, app, device
) -> None:
    """MQTT's brightness number and a hand on the tablet's own slider are both
    legitimate writers. A reconciler that re-asserted "day brightness" every
    poll would silently revert them within 30 seconds."""
    register(admin_client, device)
    ctx = app.state.ctx
    await ctx.fully.poll_once()

    device.state.brightness = percent_to_fully(55)
    device.reset_requests()
    await ctx.fully.poll_once()

    brightness_writes = [
        params for cmd, params in device.requests
        if cmd == "setStringSetting" and params.get("key") == "screenBrightness"
    ]
    assert brightness_writes == []
    assert device.state.brightness == percent_to_fully(55)


async def test_a_failed_restore_is_retried_rather_than_forgotten(
    admin_client, app, device
) -> None:
    """Discarding `_dimmed` before the restore call meant a single failed HTTP
    write forgot the debt and left the tablet dim until the next transition."""
    register(admin_client, device)
    ctx = app.state.ctx
    admin_client.patch(
        "/api/panels/hall",
        json={"screen": {**ALWAYS_NIGHT, "night_mode": "dim", "night_brightness": 20}},
    )
    await ctx.fully.poll_once()
    assert device.state.brightness == percent_to_fully(20)

    admin_client.patch(
        "/api/panels/hall",
        json={"screen": {"idle_seconds": 0, "night_mode": "dim", "night_brightness": 20}},
    )
    device.protected_settings.add("screenBrightness")
    await ctx.fully.poll_once()  # the restore write is refused
    assert device.state.brightness == percent_to_fully(20)

    device.protected_settings.discard("screenBrightness")
    await ctx.fully.poll_once()
    assert device.state.brightness == percent_to_fully(100)


async def test_a_rebooted_tablet_converges_without_a_transition(
    admin_client, app, device
) -> None:
    """Directives only fire on change, and a tablet that was rebooting when one
    passed missed it. The poll reconciles against the device's own report, so
    the worst case is one poll of lateness — the scheduler's own stance."""
    register(admin_client, device)
    admin_client.patch(
        "/api/panels/hall", json={"screen": {**ALWAYS_NIGHT, "night_mode": "off"}}
    )
    await app.state.ctx.fully.poll_once()
    assert device.state.screen_on is False

    # The tablet reboots and comes back with its screen on.
    device.state.screen_on = True
    await app.state.ctx.fully.poll_once()
    assert device.state.screen_on is False


# --- reassignment durability ------------------------------------------------


async def test_a_wandered_start_url_is_put_back(admin_client, app, device) -> None:
    """The startURL must keep saying `/panel` — the boot URL decides nothing,
    and only the server can hold an Android tablet to that."""
    body = register(admin_client, device)
    device.state.start_url = "http://somewhere.else/dashboard"
    device.reset_requests()

    await app.state.ctx.fully.poll_once()

    assert device.state.start_url == body["kiosk_url"]
    assert device.state.current_page == body["kiosk_url"]
    assert "setStringSetting" in device.commands


async def test_token_rotation_re_points_the_tablet(admin_client, app, device) -> None:
    """A rotated token is a new kiosk URL, and a Fully device's URL is ours to
    keep true — the old URL on the tablet is now a credential that no longer
    works, pointing at a page that will never load."""
    original = register(admin_client, device)["kiosk_url"]

    response = admin_client.post("/api/panels/hall/token")
    assert response.status_code == 200
    rotated = response.json()["kiosk_url"]

    assert rotated != original
    assert device.state.start_url == rotated
    assert app.state.ctx.fully.start_url_for("hall") == rotated


async def test_a_backgrounded_kiosk_is_brought_back(admin_client, app, device) -> None:
    register(admin_client, device)
    device.state.app_in_foreground = False
    await app.state.ctx.fully.poll_once()
    assert device.state.app_in_foreground is True
    assert "toForeground" in device.commands


async def test_a_re_typed_password_is_a_patch_not_a_re_registration(
    admin_client, app, device
) -> None:
    """Tablets move and passwords get re-typed in an Android settings screen;
    neither should cost the record, its token, or its history."""
    register(admin_client, device)
    ctx = app.state.ctx

    device.password = "freshly-typed"
    await ctx.fully.poll_once()
    assert ctx.panels.get("hall").last_seen is None  # old password now fails

    response = admin_client.patch(
        "/api/panels/hall", json={"fully_password": "freshly-typed"}
    )
    assert response.status_code == 200
    assert "freshly-typed" not in response.text

    await ctx.fully.poll_once()
    assert ctx.panels.get("hall").last_seen is not None


def test_only_a_fully_device_takes_fully_fields(admin_client) -> None:
    admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"})
    for patch in ({"fully_password": "nope"}, {"fully_host": "10.0.0.9"}):
        response = admin_client.patch("/api/panels/kitchen", json=patch)
        assert response.status_code == 422


async def test_a_moved_tablet_is_repointed_with_a_patch(admin_client, app) -> None:
    """DHCP gave the tablet a new address; the record follows it."""
    admin_client.post(
        "/api/panels/fully",
        json={"id": "hall", "name": "Hall", "host": "127.0.0.1:1", "password": DEFAULT_PASSWORD},
    )
    with mock_fully() as moved:
        response = admin_client.patch("/api/panels/hall", json={"fully_host": moved.host})
        assert response.status_code == 200
        assert response.json()["fully_host"] == moved.host

        await app.state.ctx.fully.poll_once()
        assert app.state.ctx.panels.get("hall").last_seen is not None


# --- directives: the same bus that drives an agent --------------------------


async def test_directives_reach_the_tablet_as_rest_calls(tmp_path, device) -> None:
    """The bridge stands in as the tablet's `agent` on the directive bus, so
    everything that already drives a Pi — scheduler transitions, MQTT commands
    from HA, rules — drives a tablet with no caller changing."""
    panels = PanelStore(JsonStore(tmp_path / "store"))
    secrets = SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key")
    directives = DirectiveBus()
    screens = ScreenScheduler(panels, None, directives)
    mqtt = MqttBridge(panels, directives)
    bridge = FullyBridge(panels, secrets, directives, screens, mqtt)

    panel, token = panels.create(
        "hall", "Hall tablet", kind="fully", fully_host=device.host
    )
    bridge.store_credentials(
        "hall", password=DEFAULT_PASSWORD, start_url=f"http://server/panel?token={token}"
    )
    await bridge.start(interval=3600)
    try:
        directives.screen_power("hall", False)
        directives.brightness("hall", 40)
        directives.navigate("hall", "http://server/panel")
        directives.reload("hall")
        # Wait for the four calls rather than a fixed time: a slow CI host
        # (GitHub's runners) can take longer than any guess.
        for _ in range(100):
            if len(device.commands) >= 4:
                break
            await asyncio.sleep(0.05)
    finally:
        await bridge.stop()

    assert device.state.screen_on is False
    assert device.state.brightness == percent_to_fully(40)
    assert device.commands == ["screenOff", "setStringSetting", "loadUrl", "loadStartUrl"]


async def test_screensaver_directives_are_left_to_the_page(tmp_path, device) -> None:
    """The runtime in Fully's browser paints the ambient/clock/night faces
    itself over its own WebSocket; starting Fully's native screensaver on top
    would cover our face with theirs."""
    panels = PanelStore(JsonStore(tmp_path / "store"))
    secrets = SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key")
    directives = DirectiveBus()
    bridge = FullyBridge(
        panels, secrets, directives, ScreenScheduler(panels, None, directives),
        MqttBridge(panels, directives),
    )
    panels.create("hall", "Hall tablet", kind="fully", fully_host=device.host)
    bridge.store_credentials("hall", password=DEFAULT_PASSWORD, start_url="http://s/panel?token=t")
    await bridge.start(interval=3600)
    try:
        directives.screensaver("hall", "on", mode="black")
        await asyncio.sleep(0.2)
    finally:
        await bridge.stop()
    assert device.state.screensaver_on is False
    assert device.commands == []


class DeadClient:
    """A tablet that answers nothing — the drawer."""

    def __init__(self, *_args) -> None:
        pass

    async def screen_on(self) -> None:
        raise FullyError("Could not reach the device: no route to host")

    async def screen_off(self) -> None:
        raise FullyError("Could not reach the device: no route to host")


class AnsweringClient:
    """A tablet that answers everything."""

    calls: list[str] = []

    def __init__(self, *_args) -> None:
        pass

    async def screen_on(self) -> None:
        AnsweringClient.calls.append("screenOn")

    async def screen_off(self) -> None:
        AnsweringClient.calls.append("screenOff")


def _bridge_with(tmp_path, factory):
    panels = PanelStore(JsonStore(tmp_path / "store"))
    secrets = SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key")
    directives = DirectiveBus()
    bridge = FullyBridge(
        panels, secrets, directives, ScreenScheduler(panels, None, directives),
        MqttBridge(panels, directives), client_factory=factory,
    )
    panels.create("hall", "Hall tablet", kind="fully", fully_host="tablet.local")
    bridge.store_credentials("hall", password=DEFAULT_PASSWORD, start_url="http://s/panel?token=t")
    return bridge, directives


async def test_a_dead_tablets_directives_are_debug_not_warning(tmp_path, monkeypatch) -> None:
    """The living-room tablet in its drawer was a warning per scheduled
    transition for six days — 145 lines in 48h, a third of the log — while
    the poll beside it already said the same thing once per episode. Every
    directive is still *attempted* (a `navigate` is never reconciled by the
    poll, so skipping it would lose a publish for good); only the level has
    episode discipline."""
    from tests.doubles.recording_log import RecordingLog

    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.fully.bridge.log", recorder)
    bridge, directives = _bridge_with(tmp_path, DeadClient)
    bridge._failures["hall"] = 1  # the poll has noticed
    await bridge.start(interval=3600)
    try:
        for _ in range(20):
            directives.screen_power("hall", True)
        for _ in range(30):
            await asyncio.sleep(0)
    finally:
        await bridge.stop()

    assert recorder.count("fully_directive_failed") == 20, "every directive is still tried"
    assert recorder.levels("fully_directive_failed") == ["debug"] * 20


async def test_the_first_failed_directive_of_an_outage_is_the_warning(
    tmp_path, monkeypatch
) -> None:
    """A transition can land before the next poll has noticed the tablet is
    gone: that one is said at warning, the rest of the outage at debug."""
    from tests.doubles.recording_log import RecordingLog

    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.fully.bridge.log", recorder)
    bridge, directives = _bridge_with(tmp_path, DeadClient)
    await bridge.start(interval=3600)
    try:
        for _ in range(3):
            directives.screen_power("hall", False)
        for _ in range(10):
            await asyncio.sleep(0)
    finally:
        await bridge.stop()

    assert recorder.levels("fully_directive_failed") == ["warning", "debug", "debug"]


async def test_a_directive_answering_again_ends_the_backoff(tmp_path, monkeypatch) -> None:
    """The poll would otherwise sit out the rest of its backoff — up to ten
    minutes — to learn what the directive just proved."""
    from tests.doubles.recording_log import RecordingLog

    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.fully.bridge.log", recorder)
    AnsweringClient.calls = []
    bridge, directives = _bridge_with(tmp_path, AnsweringClient)
    bridge._failures["hall"] = 4
    bridge._skip_ticks["hall"] = 7
    await bridge.start(interval=3600)
    try:
        directives.screen_power("hall", True)
        for _ in range(10):
            await asyncio.sleep(0)
    finally:
        await bridge.stop()

    assert AnsweringClient.calls == ["screenOn"]
    assert bridge._failures == {}
    assert bridge._skip_ticks == {}
    assert recorder.events("fully_reachable_again") == [
        {"panel": "hall", "failed_polls": 4, "via": "directive"}
    ]


# --- the password stays where it was put ------------------------------------


@pytest.mark.adversarial
def test_the_password_is_never_in_a_record_or_a_response(
    admin_client, app, device
) -> None:
    body = register(admin_client, device)
    assert DEFAULT_PASSWORD not in str(body)

    for response in (
        admin_client.get("/api/panels"),
        admin_client.get("/api/panels/hall"),
    ):
        assert DEFAULT_PASSWORD not in response.text

    # Not in the panel record on disk either — only in the encrypted store.
    ctx = app.state.ctx
    assert DEFAULT_PASSWORD not in str(ctx.panels.get("hall").to_record())
    assert ctx.secrets.get(password_key("hall")) == DEFAULT_PASSWORD


@pytest.mark.adversarial
async def test_the_password_is_never_logged_even_when_everything_fails(
    admin_client, app, device, capsys
) -> None:
    """Failures are when credentials leak — an error message that embeds the
    request URL carries the password with it. Make the device fail every way
    it can, then read every log line back."""
    register(admin_client, device)
    ctx = app.state.ctx

    device.password = "rotated-away"  # now every call is a login failure
    await ctx.fully.poll_once()
    device.respond_500 = True
    await ctx.fully.poll_once()

    output = capsys.readouterr()
    logged = output.out + output.err
    assert "fully_poll_panel_failed" in logged or "fully_unreachable" in logged
    assert DEFAULT_PASSWORD not in logged


@pytest.mark.adversarial
def test_deleting_the_device_shreds_its_secrets(admin_client, app, device) -> None:
    """A deleted tablet's admin password must not outlive it in the store —
    that is a credential nobody remembers holding."""
    register(admin_client, device)
    ctx = app.state.ctx
    assert ctx.secrets.has(password_key("hall"))
    assert ctx.secrets.has(start_url_key("hall"))

    assert admin_client.delete("/api/panels/hall").status_code == 200
    assert not ctx.secrets.has(password_key("hall"))
    assert not ctx.secrets.has(start_url_key("hall"))


# --- degrading gracefully ---------------------------------------------------


async def test_no_fully_devices_means_nothing_happens(admin_client, app) -> None:
    """The supported deployment is still 'no tablets': the bridge watches
    nothing, polls nothing, and an ordinary panel is untouched by it."""
    admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"})
    ctx = app.state.ctx
    await ctx.fully.poll_once()  # must not raise, must not touch anything
    kitchen = ctx.panels.get("kitchen")
    assert kitchen.kind == "agent"
    assert kitchen.last_seen is None


def test_agent_panels_are_unchanged_in_the_list(admin_client) -> None:
    admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"})
    listed = admin_client.get("/api/panels").json()["panels"]
    assert listed[0]["kind"] == "agent"
    assert listed[0]["fully_host"] is None


def test_panels_older_than_the_kind_field_still_validate() -> None:
    """A record written before tablets existed has no `kind`; it must load as
    an agent panel, not fail validation."""
    panel = Panel.model_validate(
        {"id": "old", "name": "Old", "screen": ScreenPolicy().model_dump()}
    )
    assert panel.kind == "agent"
    assert panel.public()["kind"] == "agent"


# --- Fully's own screensaver must never run --------------------------------
#
# USER-REPORTED: "our tablet isn't doing the screensaver we agreed to — it's
# doing the old photo cycling in fullykiosk."
#
# The directive handler already declines to map `screensaver` onto Fully's
# native one, and for the right reason: the directive addresses the page, and
# starting Fully's would cover our face with theirs. What nothing ever did was
# turn *theirs* off, so the tablet sat in its own photo daydream on its own
# timer and our ambient face never reached the glass. Live on the Living Room
# tablet: `isInScreensaver: true`, `isInDaydream: true`.


async def test_the_native_screensaver_is_stopped_when_it_is_up(
    admin_client, app, device
) -> None:
    register(admin_client, device)
    device.state.screensaver_on = True

    await app.state.ctx.fully.poll_once()

    assert "stopScreensaver" in device.commands
    assert device.state.screensaver_on is False


async def test_the_setting_goes_off_so_it_does_not_come_straight_back(
    admin_client, app, device
) -> None:
    # Stopping it alone is a fix that lasts until the next timeout.
    register(admin_client, device)
    device.state.screensaver_on = True

    await app.state.ctx.fully.poll_once()

    assert device.state.settings.get("screensaverEnabled") is False
    # Every spelling Fully has used for this timer. The first attempt set only
    # `timeToScreensaverV2`, and on the real tablet the saver came back between
    # one poll and the next because the countdown was still running under
    # another name. A wrong key is not an error here — it is silence.
    for key in ("timeToScreensaverV2", "timeToScreensaver", "screensaverTimer"):
        assert device.state.settings.get(key) == "0", key


async def test_androids_own_daydream_is_held_off_too(admin_client, app, device) -> None:
    """`screensaverEnabled` is Fully's saver. `isInDaydream` is Android's, and
    turning Fully's off does nothing to it — which is why the tablet kept going
    black minutes after being "fixed": policy said awake, the device reported
    screenOn false and isInDaydream true in the same breath."""
    register(admin_client, device)
    device.state.in_daydream = True
    device.state.screen_on = False

    await app.state.ctx.fully.poll_once()

    # Android's daydream is NOT fought from here any more — see #163. What is
    # still asserted is Fully's own saver, and that the glass comes back.
    assert device.state.settings.get("screensaverEnabled") is False
    assert device.state.screen_on is True


async def test_the_android_daydream_counts_too(admin_client, app, device) -> None:
    # The Living Room tablet reported both at once.
    register(admin_client, device)
    device.state.screensaver_on = False
    device.state.in_daydream = True

    await app.state.ctx.fully.poll_once()

    assert "stopScreensaver" in device.commands


async def test_sleep_is_turned_off_before_it_ever_takes_the_screen(
    admin_client, app, device
) -> None:
    """Preventive, not reactive.

    USER-REPORTED: "the screen idle image thing works then randomly black
    screen for a bit then it works etc." That is what reacting looks like — the
    assert only ran once the daydream had ALREADY taken the glass, and the next
    poll was up to a minute away, so every cycle cost a stretch of black.
    """
    register(admin_client, device)
    device.state.screensaver_on = False
    device.state.in_daydream = False

    await app.state.ctx.fully.poll_once()

    assert device.state.settings.get("screensaverEnabled") is False
    # Nothing to stop on a tablet that is awake.
    assert "stopScreensaver" not in device.commands


async def test_a_settled_tablet_is_not_re_asserted_at_every_poll(
    admin_client, app, device
) -> None:
    # Once per panel per process. A wall panel polled all day should not carry
    # four writes a minute for a setting that has not moved.
    register(admin_client, device)
    await app.state.ctx.fully.poll_once()
    device.reset_requests()

    await app.state.ctx.fully.poll_once()

    assert "setBooleanSetting" not in device.commands


# --- Fully 1.61's renamed fields --------------------------------------------
#
# Verified on the galaxy tablet: 1.61-beta reports `version`, `foreground` (a
# package-name string) and `currentPageUrl` where 1.57 said `appVersionName`,
# `appInForeground` and `currentPage`. The readers only knew the old spellings,
# so `app_version` and `page_ok` sat null forever — the tablet answered every
# poll and its health stayed permanently mute — and the to-foreground nudge
# could never fire, because an unknown is not a `False`.


async def test_a_161_tablet_reports_health_not_nulls(admin_client, app, device) -> None:
    register(admin_client, device)
    device.state.app_version = "1.61-beta"
    device.report_161_fields = True

    await app.state.ctx.fully.poll_once()

    hall = app.state.ctx.panels.get("hall")
    assert hall.health.agent_version == "fully 1.61-beta"
    health = hall.fully_health
    assert health.app_version == "1.61-beta"
    assert health.foreground is True
    assert health.page_ok is True


async def test_a_161_tablet_in_another_app_is_still_nudged_back(
    admin_client, app, device
) -> None:
    register(admin_client, device)
    device.report_161_fields = True
    device.state.app_in_foreground = False

    await app.state.ctx.fully.poll_once()

    assert "toForeground" in device.commands
    assert device.state.app_in_foreground is True


async def test_a_protected_setting_does_not_neuter_the_screensaver_guard(
    admin_client, app, device
) -> None:
    """1.61 refuses `setBooleanSetting screensaverEnabled` ("Wrong/protected
    value dismissed"). The refusal used to abort the whole pass before the
    timer zeros and the stop — and the once-per-process latch meant no retry —
    so one protected key left the native saver running forever."""
    register(admin_client, device)
    device.protected_settings.add("screensaverEnabled")
    device.state.screensaver_on = True

    await app.state.ctx.fully.poll_once()

    # The refused key was refused; everything after it still ran.
    assert device.state.settings.get("screensaverEnabled") is None
    for key in ("timeToScreensaverV2", "timeToScreensaver", "screensaverTimer"):
        assert device.state.settings.get(key) == "0", key
    assert "stopScreensaver" in device.commands
    assert device.state.screensaver_on is False


# --- a browser that wandered comes home ------------------------------------
#
# USER-REPORTED as "the tablet is doing the old photo cycling". Diagnosed twice
# wrongly — Fully's own screensaver, then our photo frame — because both are
# plausible and neither needed anyone to look at where the browser actually
# was. It was on `https://hass.example.com/local/slideshow.html`, an old
# Home Assistant slideshow, with a perfectly correct `startUrl` setting beside
# it. Nothing ever compared the two, so it never came back.


async def test_a_browser_on_someone_elses_page_is_sent_home(
    admin_client, app, device
) -> None:
    register(admin_client, device)
    await app.state.ctx.fully.poll_once()
    device.state.start_url = app.state.ctx.fully.start_url_for("hall")
    device.reset_requests()
    # The real value read off the Living Room tablet.
    device.state.current_page = "https://hass.example.com/local/slideshow.html"

    await app.state.ctx.fully.poll_once()

    assert "loadStartUrl" in device.commands


async def test_our_own_navigation_is_not_wandering(admin_client, app, device) -> None:
    # `/panel?token=…` becomes `/dashboards/<id>` the moment the runtime
    # resolves which board this panel gets. Treating that as a wandered page
    # would reload the panel on every single poll, forever.
    register(admin_client, device)
    # The first poll after registration always writes the start URL, so settle
    # that before asserting about the second — otherwise this passes or fails
    # on the wrong branch entirely.
    await app.state.ctx.fully.poll_once()
    start = app.state.ctx.fully.start_url_for("hall")
    device.state.start_url = start
    device.reset_requests()
    device.state.current_page = f"{start.split('/panel')[0]}/dashboards/hall"

    await app.state.ctx.fully.poll_once()

    assert "loadStartUrl" not in device.commands


async def test_a_tablet_that_has_not_said_where_it_is_gets_left_alone(
    admin_client, app, device
) -> None:
    # An empty `currentPageUrl` is Fully declining to answer, not evidence of
    # a wandered page — reloading on it would be a reload every poll on any
    # firmware that does not report the field.
    register(admin_client, device)
    await app.state.ctx.fully.poll_once()
    device.state.start_url = app.state.ctx.fully.start_url_for("hall")
    device.reset_requests()
    device.state.current_page = ""

    await app.state.ctx.fully.poll_once()

    assert "loadStartUrl" not in device.commands


async def test_the_policy_day_brightness_covers_a_restart_mid_dim(
    admin_client, app, device
) -> None:
    """The one blind spot the learned level cannot cover: a backend restarted
    while dimmed has nothing learned, and if the tablet's true day level
    happened to equal the night level nothing can be inferred either. The
    policy's configured day_brightness is the fallback for exactly that —
    restore lands on it instead of a hardcoded 100."""
    register(admin_client, device)
    ctx = app.state.ctx
    admin_client.patch(
        "/api/panels/hall",
        json={"screen": {**ALWAYS_NIGHT, "night_mode": "dim",
                         "night_brightness": 20, "day_brightness": 65}},
    )
    await ctx.fully.poll_once()
    assert device.state.brightness == percent_to_fully(20)

    # The restart: nothing learned, nothing remembered dimmed.
    ctx.fully._dimmed.clear()
    ctx.fully._day_brightness.clear()

    admin_client.patch(
        "/api/panels/hall",
        json={"screen": {"idle_seconds": 0, "night_mode": "dim",
                         "night_brightness": 20, "day_brightness": 65}},
    )
    await ctx.fully.poll_once()
    assert device.state.brightness == percent_to_fully(65)


def test_a_remote_tap_on_a_tablet_says_it_cannot(app, admin_client) -> None:
    """The bridge registers as the tablet's agent but has no finger: the tap
    was accepted and dropped. Refused instead, with the reason."""
    app.state.ctx.panels.create("hall", "Hall tablet", kind="fully", fully_host="tablet.local")
    refused = admin_client.post("/api/panels/hall/remote/tap", json={"x": 10, "y": 20})
    assert refused.status_code == 409
    assert "Fully" in refused.json()["detail"]
