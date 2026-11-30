from datetime import UTC, datetime, timedelta


def stamp(*, minutes: float = 0.0, days: float = 0.0) -> str:
    return (datetime.now(UTC) - timedelta(minutes=minutes, days=days)).isoformat()


# --- whose word `is_online` takes -------------------------------------------


def test_online_believes_the_keeper_not_the_browser() -> None:
    """The wrong-subject bug, at the property that asserted it.

    `last_seen` was written by the agent, the Fully bridge *and* any browser
    holding the panel token, so the bedroom Pi showed a minutes-old timestamp
    for the five days it was off the network. Liveness now reads only the
    keeper's report; a browser's hello is kept, separately, as evidence about
    the browser.
    """
    from homeframe.models.panel import Panel

    fresh_browser_dead_agent = Panel(
        id="bedroom", name="Bedroom",
        agent_last_seen=stamp(days=5),
        browser_last_seen=stamp(),
    )
    assert fresh_browser_dead_agent.is_online is False

    fresh_agent = Panel(id="desk", name="Desk", agent_last_seen=stamp())
    assert fresh_agent.is_online is True


def test_a_fully_panel_is_judged_by_its_bridge_polls() -> None:
    # A tablet has no agent; the bridge stands in and records under the same
    # subject, so one derivation is correct for both kinds — an `is_online`
    # that demanded a literal Pi agent would call every healthy tablet dead.
    from homeframe.models.panel import Panel

    tablet = Panel(
        id="hall", name="Hall tablet", kind="fully", fully_host="tablet.local",
        agent_last_seen=stamp(),
    )
    assert tablet.is_online is True


def test_a_record_from_before_the_split_still_answers() -> None:
    # Old records have only the merged `last_seen`. Falling back to it is safe
    # now — browsers no longer refresh it — and means an upgrade does not
    # flash every healthy panel offline until its next report.
    from homeframe.models.panel import Panel

    legacy = Panel(id="kitchen", name="Kitchen", last_seen=stamp())
    assert legacy.is_online is True
    stale = Panel(id="kitchen", name="Kitchen", last_seen=stamp(days=3))
    assert stale.is_online is False


def test_a_browser_heartbeat_leaves_the_keepers_record_alone(tmp_path) -> None:
    """A page's hello must not refresh `reported_at` over carried-forward
    health flags — week-old `cdp_ok` presented as freshly reported is how the
    admin read a frozen panel as green."""
    from homeframe.storage.json_store import JsonStore
    from homeframe.storage.panels import PanelStore

    store = PanelStore(JsonStore(tmp_path))
    store.create("desk", "Desk")
    store.record_heartbeat("desk", source="agent", cdp_ok=True, memory_mb=300.0)
    agent_health = store.get("desk").health

    store.record_heartbeat("desk", source="browser", screen_state="on")
    after = store.get("desk")
    assert after.health == agent_health
    assert after.browser_last_seen is not None
    assert after.agent_last_seen is not None
    assert after.screen_state == "on"


def test_the_browser_says_which_engine_draws_it_and_a_bare_ping_keeps_it(tmp_path) -> None:
    from homeframe.storage.json_store import JsonStore
    from homeframe.storage.panels import PanelStore

    store = PanelStore(JsonStore(tmp_path))
    store.create("tab", "Tablet")
    ua = "Mozilla/5.0 (Linux; Android 11; wv) Chrome/87.0.4280.141"
    store.record_heartbeat("tab", source="browser", browser_ua=ua)
    store.record_heartbeat("tab", source="browser")
    assert store.get("tab").browser_ua == ua
    assert store.get("tab").public()["browser_ua"] == ua


def test_the_browser_says_how_far_its_clock_is_from_the_server_s(tmp_path) -> None:
    """A Pi has no clock of its own: one that came up without NTP shows the
    wrong time on the wall, and the page's measure of it is kept (resilience
    drill 2026-11-30). A ping that does not say keeps the last measure."""
    from homeframe.api.panel_ws.connection import _clock_skew
    from homeframe.storage.json_store import JsonStore
    from homeframe.storage.panels import PanelStore

    store = PanelStore(JsonStore(tmp_path))
    store.create("desk", "Desk")
    store.record_heartbeat("desk", source="browser", browser_clock_skew_s=-840)
    store.record_heartbeat("desk", source="browser")
    assert store.get("desk").public()["browser_clock_skew_s"] == -840
    assert [_clock_skew(v) for v in (12.6, -3, "9", True, float("nan"), 10**9, None)] == [
        13, -3, None, None, None, None, None,
    ]


def test_the_log_and_the_admin_call_a_clock_off_at_the_same_offset() -> None:
    import re
    from pathlib import Path

    import pytest

    from homeframe.api.panel_ws.connection import CLOCK_SKEW_WARN_S

    admin = Path(__file__).resolve().parents[3] / "frontend" / "admin" / "lib" / "screenHealth.ts"
    if not admin.exists():
        pytest.skip("the admin's source is not beside this backend")
    said = re.search(r"export const CLOCK_QUIET_S = (\d+);", admin.read_text())
    assert said, "screenHealth.ts CLOCK_QUIET_S not found"
    assert int(said.group(1)) == CLOCK_SKEW_WARN_S


def test_a_full_disk_is_said_in_the_status_and_an_older_agent_does_not_clear_it(tmp_path) -> None:
    from homeframe.models.panel import status_text
    from homeframe.storage.json_store import JsonStore
    from homeframe.storage.panels import PanelStore

    store = PanelStore(JsonStore(tmp_path))
    store.create("desk", "Desk")
    store.record_heartbeat("desk", source="agent", disk_free_mb=80.0)
    assert status_text(store.get("desk"), browser_attached=True) == "disk full"
    store.record_heartbeat("desk", source="agent")  # an agent that does not say
    assert store.get("desk").health.disk_free_mb == 80.0
    store.record_heartbeat("desk", source="agent", disk_free_mb=9000.0)
    assert status_text(store.get("desk"), browser_attached=True) == "ok"


def test_the_resting_screen_defaults_dark() -> None:
    """Direct instruction: the idle screen is dark no matter the theme unless
    somebody opts into following it."""
    from homeframe.models.panel import ScreenPolicy

    policy = ScreenPolicy()
    assert policy.idle_appearance == "dark"
    assert ScreenPolicy(idle_appearance="auto").idle_appearance == "auto"
