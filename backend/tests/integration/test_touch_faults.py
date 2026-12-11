"""A touchscreen that misbehaves, and a screen that ignores touch (#222).

The Pi agent says what its touch panel is doing wrong (touches nobody made,
positions off the screen); the screen's record keeps this report's word, the
house status says so, and a per-screen setting makes the page and the agent
drop touch. Made-up screens throughout.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from homeframe.api.agent import served_screen
from homeframe.api.panel_ws.hello import HelloMixin
from homeframe.models.panel import Panel
from tests.conftest import AdminClient, without_session


@pytest.fixture
def provisioned(admin_client: AdminClient) -> tuple[AdminClient, str]:
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hallway"})
    token = admin_client.post("/api/panels/hall/token").json()["token"]
    return admin_client, token


def _report(client: AdminClient, token: str, payload: dict) -> dict:
    with without_session(client) as anon:
        answer = anon.post("/api/agent/report", json=payload, headers={"X-Panel-Token": token})
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_the_touch_verdict_is_this_reports_word_and_never_the_last_ones(provisioned) -> None:
    client, token = provisioned

    def health() -> dict:
        return client.get("/api/panels/hall").json()["health"]

    _report(client, token, {"touch_faults": []})
    assert health()["touch_faults"] == []
    _report(client, token, {
        "touch_faults": ["off_screen", "stream"],
        "touch_device": "a touch panel",
        "touch_downs_per_s": 20.4,
    })
    said = health()
    assert said["touch_faults"] == ["off_screen", "stream"]
    assert said["touch_device"] == "a touch panel"
    assert said["touch_downs_per_s"] == 20.4
    # An agent that says nothing (older, or no touchscreen open): not measured.
    _report(client, token, {"screen_state": "on"})
    said = health()
    assert said["touch_faults"] is None and said["touch_device"] is None


def test_a_fault_the_server_does_not_know_is_refused(provisioned) -> None:
    client, token = provisioned
    with without_session(client) as anon:
        answer = anon.post("/api/agent/report", json={"touch_faults": ["haunted"]},
                           headers={"X-Panel-Token": token})
    assert answer.status_code == 422


def test_a_faulty_touch_panel_makes_the_screen_need_attention_until_touch_is_ignored() -> None:
    from datetime import UTC, datetime, timedelta

    from homeframe.core import screen_status as ss

    now = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)
    seen = (now - timedelta(seconds=5)).isoformat()
    panel = {
        "id": "hall", "name": "Hallway", "kind": "agent", "has_token": True,
        "dashboard_id": "hallway", "board": {"board_id": "hallway"},
        "last_seen": seen, "agent_last_seen": seen, "browser_last_seen": seen,
        "screen_connected": True, "health": {"touch_faults": ["stream"]},
    }
    status = ss.panel_status(panel, now)
    assert (status.state, status.tone) == ("attention", "warn")
    assert "touch" in status.detail
    assert ss.panel_status({**panel, "ignore_touch": True}, now).state == "working"
    assert ss.panel_status({**panel, "health": {"touch_faults": []}}, now).state == "working"
    assert ss.panel_status({**panel, "health": {}}, now).state == "working"


def test_ignore_touch_is_off_until_set_and_the_screen_hears_at_once(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    assert Panel(id="hall", name="Hallway").ignore_touch is False
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hallway"})
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        app.state.ctx.directives, "send", lambda panel_id, d: sent.append((panel_id, d)) or 1
    )
    assert admin_client.get("/api/panels/hall").json()["ignore_touch"] is False
    saved = admin_client.patch("/api/panels/hall", json={"ignore_touch": True})
    assert saved.status_code == 200, saved.text
    assert saved.json()["ignore_touch"] is True
    # The same value again tells nobody anything new.
    admin_client.patch("/api/panels/hall", json={"ignore_touch": True})
    admin_client.patch("/api/panels/hall", json={"ignore_touch": False})
    told = [(pid, d) for pid, d in sent if d.get("type") == "ignore_touch"]
    assert told == [
        ("hall", {"type": "ignore_touch", "on": True}),
        ("hall", {"type": "ignore_touch", "on": False}),
    ]


def test_the_agent_is_told_to_drop_touch_and_that_a_tap_wakes_nothing(
    provisioned, app
) -> None:
    client, token = provisioned
    ctx = app.state.ctx
    before = served_screen(ctx.panels.get("hall"))
    assert (before["ignore_touch"], before["touch_wakes"]) == (False, True)
    client.patch("/api/panels/hall", json={"ignore_touch": True})
    after = served_screen(ctx.panels.get("hall"))
    assert (after["ignore_touch"], after["touch_wakes"]) == (True, False)
    # It rides on the reply to the agent's next report.
    assert _report(client, token, {"screen_state": "on"})["screen"]["ignore_touch"] is True


class _Hello(HelloMixin):
    def __init__(self, ctx, panel_id=None) -> None:
        self._ctx = ctx
        self._panel_id = panel_id


def test_hello_tells_the_page_to_take_no_touch() -> None:
    panels = {"hall": SimpleNamespace(ignore_touch=True), "den": SimpleNamespace()}
    ctx = SimpleNamespace(panels=SimpleNamespace(get=panels.get))
    assert _Hello(ctx, panel_id="hall")._ignore_touch() is True
    assert _Hello(ctx, panel_id="den")._ignore_touch() is False
    assert _Hello(ctx)._ignore_touch() is False


# --- touch kept from the kiosk before it starts (#189) ------------------------


def test_touch_kept_from_the_kiosk_is_this_reports_word(provisioned) -> None:
    """The Pi's kiosk guard keeps a touchscreen that sends touches nobody made
    from the window system; the agent says which and why."""
    client, token = provisioned

    def health() -> dict:
        return client.get("/api/panels/hall").json()["health"]

    _report(client, token, {"touch_blocked": []})
    assert health()["touch_blocked"] == []
    _report(client, token, {"touch_blocked": ["stream"], "touch_blocked_device": "a touch panel"})
    said = health()
    assert said["touch_blocked"] == ["stream"] and said["touch_blocked_device"] == "a touch panel"
    # An agent that says nothing (older, or a screen without the guard).
    _report(client, token, {"screen_state": "on"})
    said = health()
    assert said["touch_blocked"] is None and said["touch_blocked_device"] is None


def test_a_reason_the_server_does_not_know_is_refused(provisioned) -> None:
    client, token = provisioned
    with without_session(client) as anon:
        answer = anon.post("/api/agent/report", json={"touch_blocked": ["storm"]},
                           headers={"X-Panel-Token": token})
    assert answer.status_code == 422


def test_a_screen_running_without_touch_says_so_until_it_is_the_persons_choice() -> None:
    from datetime import UTC, datetime, timedelta

    from homeframe.core import screen_status as ss

    now = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
    seen = (now - timedelta(seconds=5)).isoformat()
    panel = {
        "id": "hall", "name": "Hallway", "kind": "agent", "has_token": True,
        "dashboard_id": "hallway", "board": {"board_id": "hallway"},
        "last_seen": seen, "agent_last_seen": seen, "browser_last_seen": seen,
        "screen_connected": True, "health": {"touch_blocked": ["stream"]},
    }
    status = ss.panel_status(panel, now)
    assert (status.state, status.tone) == ("attention", "warn")
    assert "without touch to stay up" in status.detail and "mouse" in status.detail
    # It is not for the whole boot: the screen's computer listens again.
    assert "switches touch back on when the panel goes quiet" in status.detail
    crashed = ss.panel_status({**panel, "health": {"touch_blocked": ["crash_loop"]}}, now)
    assert crashed.state == "attention" and "kept stopping as it started" in crashed.detail
    # The person's own "Ignore touch", applied below the page too: nothing to say.
    asked = {**panel, "ignore_touch": True, "health": {"touch_blocked": ["asked"]}}
    assert ss.panel_status(asked, now).state == "working"
    only_asked = {**panel, "health": {"touch_blocked": ["asked"]}}
    assert ss.panel_status(only_asked, now).state == "working"
    assert ss.panel_status({**panel, "health": {"touch_blocked": []}}, now).state == "working"
    # Said before the fault itself: it is why the screen is up at all.
    both = {**panel, "health": {"touch_blocked": ["off_screen"], "touch_faults": ["off_screen"]}}
    assert "without touch" in ss.panel_status(both, now).detail


def test_blocked_touch_is_not_the_screens_way_to_be_woken(provisioned, app, monkeypatch) -> None:
    """The agent drops the touches of a device kept from the kiosk: "a tap
    can wake it" is not recorded from such a report, either way."""
    client, token = provisioned
    heard: list[bool] = []
    monkeypatch.setattr(
        app.state.ctx.screens, "set_wake_health", lambda panel_id, ok: heard.append(ok)
    )
    _report(client, token, {"touch_ok": True, "touch_blocked": ["stream"]})
    assert heard == []
    _report(client, token, {"touch_ok": True, "touch_blocked": []})
    assert heard == [True]


def test_a_backlight_that_did_not_answer_is_said_and_never_carried(provisioned) -> None:
    """#189: the agent leaves such a backlight alone; the screen's record
    keeps this report's word and the house status says what to do."""
    from datetime import UTC, datetime, timedelta

    from homeframe.core import screen_status as ss

    client, token = provisioned

    def panel() -> dict:
        return client.get("/api/panels/hall").json()

    _report(client, token, {"agent_version": "0.7.14", "backlight_unanswered": False})
    assert panel()["health"]["backlight_unanswered"] is False
    _report(client, token, {"agent_version": "0.7.14", "backlight_unanswered": True,
                            "power_ok": False})
    assert panel()["health"]["backlight_unanswered"] is True
    now = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
    seen = (now - timedelta(seconds=5)).isoformat()
    record = {
        "id": "hall", "name": "Hallway", "kind": "agent", "has_token": True,
        "dashboard_id": "hallway", "board": {"board_id": "hallway"},
        "last_seen": seen, "agent_last_seen": seen, "browser_last_seen": seen,
        "screen_connected": True, "health": {"backlight_unanswered": True, "power_ok": False},
    }
    said = ss.panel_status(record, now)
    assert (said.state, said.tone) == ("attention", "warn")
    assert "backlight did not answer" in said.detail
    assert "unplug the screen once" in said.detail
    assert ss.panel_status(
        {**record, "health": {"backlight_unanswered": False}}, now).state == "working"
    # #246: a monitor that stopped answering over its cable is a warning too.
    ddc = ss.panel_status({**record, "health": {"ddc": "unanswered"}}, now)
    assert (ddc.state, ddc.tone) == ("attention", "warn")
    assert "stopped answering brightness commands" in ddc.detail
    assert ss.panel_status({**record, "health": {"ddc": "ok"}}, now).state == "working"
    # An older agent says nothing: not said, not the last word.
    _report(client, token, {"screen_state": "on"})
    assert panel()["health"]["backlight_unanswered"] is None


# --- who decides about the backlight (#189) -----------------------------------


def test_the_backlight_setting_is_automatic_until_set_and_rides_every_reply(
    provisioned, app
) -> None:
    """Three values. The agent hears it in its config and in the reply to
    each report, so a change needs no reinstall and no restart."""
    client, token = provisioned
    ctx = app.state.ctx

    def config() -> dict:
        with without_session(client) as anon:
            return anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()

    assert Panel(id="den", name="Den").backlight_control == "auto"
    assert client.get("/api/panels/hall").json()["backlight_control"] == "auto"
    assert served_screen(ctx.panels.get("hall"))["backlight"] == "auto"
    assert config()["screen"]["backlight"] == "auto"

    saved = client.patch("/api/panels/hall", json={"backlight_control": "leave"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["backlight_control"] == "leave"
    assert _report(client, token, {"screen_state": "on"})["screen"]["backlight"] == "leave"
    assert config()["screen"]["backlight"] == "leave"
    # The rest of the screen block is as it was.
    assert _report(client, token, {"screen_state": "on"})["screen"]["ignore_touch"] is False

    saved = client.patch("/api/panels/hall", json={"backlight_control": "control"})
    assert saved.status_code == 200
    assert _report(client, token, {"screen_state": "on"})["screen"]["backlight"] == "control"
    assert client.patch("/api/panels/hall", json={"backlight_control": "dim"}).status_code == 422
    assert client.get("/api/panels/hall").json()["backlight_control"] == "control"


def test_the_agent_says_whether_its_monitor_is_dimmed_over_the_cable(provisioned) -> None:
    """#59: `ddc` is each report's word (0.7.16 and later), never carried,
    and a monitor dimmed that way is one the page need not dim itself."""
    from homeframe.core.frames import page_dims

    client, token = provisioned

    def health() -> dict:
        return client.get("/api/panels/hall").json()["health"]

    _report(client, token, {"agent_version": "0.7.16", "mechanism": "dpms", "ddc": "unsupported"})
    assert health()["ddc"] == "unsupported"
    assert health()["backlight"] == "dpms"
    _report(client, token, {"agent_version": "0.7.16", "mechanism": "ddc", "ddc": "ok"})
    assert (health()["ddc"], health()["backlight"]) == ("ok", "ddc")
    _report(client, token, {"agent_version": "0.7.15", "mechanism": "dpms"})
    assert health()["ddc"] is None
    with without_session(client) as anon:
        answer = anon.post("/api/agent/report", headers={"X-Panel-Token": token},
                           json={"ddc": "maybe"})
    assert answer.status_code == 422

    class Screen:
        platform = None

        def __init__(self, backlight: str) -> None:
            self.health = type("Health", (), {"backlight": backlight})()

    assert page_dims(Screen("dpms")) is True
    assert page_dims(Screen("ddc")) is False


def test_monitor_standby_is_off_until_set_and_each_monitor_is_named(provisioned, app) -> None:
    """#246: a monitor's power over its cable is opt-in, and rides the screen
    block like the backlight setting. The agent lists each monitor (0.7.27),
    this report's word, and the status names the one that stopped answering."""
    from datetime import UTC, datetime, timedelta

    from homeframe.core import screen_status as ss

    client, token = provisioned
    ctx = app.state.ctx

    def health() -> dict:
        return client.get("/api/panels/hall").json()["health"]

    assert Panel(id="den", name="Den").ddc_power is False
    assert client.get("/api/panels/hall").json()["ddc_power"] is False
    assert served_screen(ctx.panels.get("hall"))["ddc_power"] is False
    saved = client.patch("/api/panels/hall", json={"ddc_power": True})
    assert saved.status_code == 200, saved.text
    assert saved.json()["ddc_power"] is True
    assert _report(client, token, {"screen_state": "on"})["screen"]["ddc_power"] is True

    two = [
        {"bus": 3, "connector": "HDMI-A-1", "name": "ACM Wall", "status": "ok", "power": "ok"},
        {"bus": 5, "connector": "DP-1", "name": "ACM Side", "status": "unanswered",
         "power": None},
    ]
    _report(client, token, {"agent_version": "0.7.27", "mechanism": "ddc", "ddc": "unanswered",
                            "ddc_monitors": two})
    assert health()["ddc_monitors"] == two
    _report(client, token, {"agent_version": "0.7.26", "mechanism": "ddc", "ddc": "ok"})
    assert health()["ddc_monitors"] is None
    with without_session(client) as anon:
        answer = anon.post("/api/agent/report", headers={"X-Panel-Token": token},
                           json={"ddc_monitors": [{"bus": 3, "status": "asleep"}]})
    assert answer.status_code == 422

    now = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
    seen = (now - timedelta(seconds=5)).isoformat()
    record = {
        "id": "hall", "name": "Hallway", "kind": "agent", "has_token": True,
        "dashboard_id": "hallway", "board": {"board_id": "hallway"},
        "last_seen": seen, "agent_last_seen": seen, "browser_last_seen": seen,
        "screen_connected": True,
    }
    said = ss.panel_status({**record, "health": {"ddc": "unanswered", "ddc_monitors": two}}, now)
    assert said.detail.startswith("This screen’s monitor on DP-1 ACM Side stopped answering")
    two[1]["power"] = "wake_failed"
    said = ss.panel_status({**record, "health": {"ddc": "unanswered", "ddc_monitors": two}}, now)
    assert (said.state, said.tone) == ("attention", "warn")
    assert "did not answer after Homeframe woke it" in said.detail
    # One monitor needs no name.
    said = ss.panel_status(
        {**record, "health": {"ddc": "unanswered", "ddc_monitors": two[1:]}}, now)
    assert said.detail.startswith("This screen’s monitor did not answer")


def test_the_agent_says_which_backlight_setting_it_works_from(provisioned) -> None:
    """0.7.15 and later say it in every report; an older agent says nothing,
    and nothing is carried, so the admin can tell a change has not arrived."""
    client, token = provisioned

    def health() -> dict:
        return client.get("/api/panels/hall").json()["health"]

    _report(client, token, {"agent_version": "0.7.15", "backlight_mode": "leave",
                            "backlight_unanswered": False})
    assert health()["backlight_mode"] == "leave"
    _report(client, token, {"agent_version": "0.7.14", "backlight_unanswered": False})
    assert health()["backlight_mode"] is None
    with without_session(client) as anon:
        answer = anon.post("/api/agent/report", headers={"X-Panel-Token": token},
                           json={"backlight_mode": "sometimes"})
    assert answer.status_code == 422


def test_the_touchscreen_list_reaches_the_panel(provisioned) -> None:
    """The agent lists each touchscreen (#233): kept as said, empty when none,
    absent from an older agent."""
    client, token = provisioned

    def health() -> dict:
        return client.get("/api/panels/hall").json()["health"]

    one = {"name": "a touch panel", "link": "i2c", "watched": True, "blocked": None}
    _report(client, token, {"touchscreens": [one]})
    assert health()["touchscreens"] == [one]
    _report(client, token, {"touchscreens": []})
    assert health()["touchscreens"] == []
    _report(client, token, {"screen_state": "on"})
    assert health()["touchscreens"] is None


def test_a_touchscreen_link_the_server_does_not_know_is_refused(provisioned) -> None:
    client, token = provisioned
    with without_session(client) as anon:
        answer = anon.post(
            "/api/agent/report",
            json={"touchscreens": [{"name": "x", "link": "bt"}]},
            headers={"X-Panel-Token": token},
        )
    assert answer.status_code == 422
