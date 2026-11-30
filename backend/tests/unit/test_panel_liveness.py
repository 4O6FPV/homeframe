"""The panel liveness watcher — the reaper the week-long blind spot earned.

Two panels sat dark for five and seven days with nothing said: offline state
existed only as the admin pill, evaluated when somebody looked, and the
retained MQTT availability topic said `online` forever because only
heartbeats ever published. These tests hold the three answers: say so once,
tell Home Assistant once, and feed the alert engine so "offline ten minutes"
becomes a real alert — and clears again.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from homeframe.alerts.engine import AlertEngine
from homeframe.alerts.panel_watcher import (
    OFFLINE,
    ONLINE,
    SILENT,
    PanelLivenessWatcher,
)
from homeframe.models.alert import panel_offline_rule
from homeframe.models.panel import Panel


def seen(*, minutes: float = 0.0, hours: float = 0.0) -> str:
    return (datetime.now(UTC) - timedelta(minutes=minutes, hours=hours)).isoformat()


def panel(panel_id: str, *, kind: str = "agent", agent_seen: str | None = None) -> Panel:
    return Panel(
        id=panel_id,
        name=panel_id.replace("-", " ").title(),
        kind=kind,
        fully_host="tablet.local" if kind == "fully" else None,
        agent_last_seen=agent_seen,
        last_seen=agent_seen,
    )


class FakePanels:
    def __init__(self, *panels: Panel) -> None:
        self.panels = list(panels)

    def list(self) -> list[Panel]:
        return list(self.panels)


class FakeMqtt:
    def __init__(self) -> None:
        self.availability: list[tuple[str, bool]] = []

    def publish_availability(self, panel_id: str, online: bool) -> None:
        self.availability.append((panel_id, online))


class FakeAlertWatcher:
    def __init__(self) -> None:
        self.pushes = 0
        self.live: list[dict] = []

    def current(self) -> list[dict]:
        return list(self.live)

    def push(self) -> None:
        self.pushes += 1


def watcher(*panels: Panel) -> tuple[PanelLivenessWatcher, FakeMqtt, FakeAlertWatcher]:
    mqtt = FakeMqtt()
    alerts = FakeAlertWatcher()
    ctx = SimpleNamespace(panels=FakePanels(*panels), mqtt=mqtt, alert_watcher=alerts)
    return PanelLivenessWatcher(ctx), mqtt, alerts


# --- transitions, once ------------------------------------------------------


def test_going_offline_is_acted_on_exactly_once() -> None:
    # The whole point: a warning per transition, not a line per tick — a
    # panel down for days at one scan per 30s would be a log nobody reads.
    live, mqtt, _alerts = watcher(panel("desk", agent_seen=seen(minutes=5)))

    assert live.tick() == [("desk", OFFLINE)]
    assert mqtt.availability == [("desk", False)]

    assert live.tick() == []
    assert live.tick() == []
    assert mqtt.availability == [("desk", False)], "no repeat publish while it stays down"


def test_a_healthy_panel_is_a_baseline_not_an_event() -> None:
    live, mqtt, _alerts = watcher(panel("kitchen", agent_seen=seen()))
    assert live.tick() == []
    assert mqtt.availability == []


def test_coming_back_is_said_and_not_republished() -> None:
    # The heartbeat that made it online already published `online` itself;
    # a second retained write from here would be two writers on one topic.
    dead = panel("desk", agent_seen=seen(minutes=5))
    live, mqtt, _alerts = watcher(dead)
    live.tick()

    live._ctx.panels.panels = [panel("desk", agent_seen=seen())]
    assert live.tick() == [("desk", ONLINE)]
    assert mqtt.availability == [("desk", False)]


def test_hours_of_silence_earn_their_own_single_escalation() -> None:
    # "Offline" at 90s is a fact; offline since Tuesday is an incident, and
    # an operator grepping today's log should meet it even if the transition
    # warning scrolled away days ago.
    live, mqtt, _alerts = watcher(panel("bedroom", agent_seen=seen(minutes=5)))
    assert live.tick() == [("bedroom", OFFLINE)]

    live._ctx.panels.panels = [panel("bedroom", agent_seen=seen(hours=5))]
    assert live.tick() == [("bedroom", SILENT)]
    # Escalating does not re-publish availability: HA already heard `offline`.
    assert mqtt.availability == [("bedroom", False)]
    assert live.tick() == []


def test_a_restart_over_a_dead_fleet_still_says_so() -> None:
    # The watcher's memory is per-process, like the alert engine's timers. A
    # backend restart during an outage must re-announce the outage, not
    # baseline it into silence.
    live, mqtt, _alerts = watcher(panel("bedroom", agent_seen=seen(hours=30)))
    assert live.tick() == [("bedroom", SILENT)]
    assert mqtt.availability == [("bedroom", False)]


def test_a_never_provisioned_panel_is_not_an_outage() -> None:
    # A panel awaiting its install has never reported; alerting on it would
    # teach people to dismiss the alert that matters.
    live, mqtt, alerts = watcher(panel("new-hall"))
    assert live.tick() == []
    assert mqtt.availability == []
    assert alerts.live == []


# --- who owns the availability topic ----------------------------------------


def test_a_dark_tablet_is_not_republished_by_the_reaper() -> None:
    # The Fully bridge publishes `offline` itself the moment a poll fails;
    # the reaper still logs and alerts, but stays off the tablet's topic.
    live, mqtt, _alerts = watcher(
        panel("livingroomtab", kind="fully", agent_seen=seen(minutes=10))
    )
    assert live.tick() == [("livingroomtab", OFFLINE)]
    assert mqtt.availability == []


# --- the alert source -------------------------------------------------------


def test_panels_become_pseudo_entities_in_the_engines_vocabulary() -> None:
    live, _mqtt, _alerts = watcher(
        panel("desk", agent_seen=seen()),
        panel("bedroom", agent_seen=seen(hours=5)),
        panel("new-hall"),
    )
    states = live.alert_states()
    assert states["panel.desk"]["state"] == "online"
    assert states["panel.bedroom"]["state"] == "offline"
    assert states["panel.bedroom"]["attributes"]["friendly_name"] == "Bedroom"
    assert "panel.new-hall" not in states


def test_the_default_rule_raises_after_ten_minutes_and_clears_on_return() -> None:
    """The alert the incidents lacked, end to end through the real engine.

    Ten minutes of delay is the flap filter: the desk's connection churns
    daily, and sustained silence — not a blip — is the incident.
    """

    class Clock:
        now = 1000.0

        def __call__(self) -> float:
            return self.now

    clock = Clock()
    engine = AlertEngine(monotonic=clock)
    rule = panel_offline_rule()
    down = {"panel.desk": {"state": "offline", "attributes": {"friendly_name": "Desk"}}}

    assert engine.evaluate([rule], down) == [], "a blip must not alert"
    clock.now += 601
    raised = engine.evaluate([rule], down)
    assert [alert.text for alert in raised] == ["Desk has stopped reporting"]

    back = {"panel.desk": {"state": "online", "attributes": {"friendly_name": "Desk"}}}
    assert engine.evaluate([rule], back) == []
    # And the next outage waits its ten minutes again.
    assert engine.evaluate([rule], down) == []


def test_the_default_rule_leaves_home_assistant_entities_alone() -> None:
    # `domain="panel"` is not a Home Assistant domain; the rule must never
    # cross the streams and fire on some entity that happens to be "offline".
    rule = panel_offline_rule()
    assert rule.matches("panel.desk", None) is True
    assert rule.matches("binary_sensor.desk_touch", None) is False
    assert rule.matches("lock.front", None) is False


def test_a_tier_transition_pushes_the_alert_set() -> None:
    live, _mqtt, alerts = watcher(panel("desk", agent_seen=seen(minutes=5)))
    live.tick()
    assert alerts.pushes >= 1


def test_an_alert_crossing_its_delay_between_transitions_still_pushes() -> None:
    """Panel pseudo-entities have no state-change event.

    Nothing else triggers the alert watcher when the ten-minute delay
    elapses — the panel's tier crossed long ago — so the scan itself must
    notice the live set change, and must not re-push every 30s just because
    durations aged.
    """
    live, _mqtt, alerts = watcher(panel("desk", agent_seen=seen(minutes=5)))
    live.tick()  # the transition
    pushed = alerts.pushes

    live.tick()  # nothing changed, nothing pushed
    assert alerts.pushes == pushed

    # Ten minutes later the engine starts reporting the alert as live.
    alerts.live = [{"rule_id": "panel_offline", "entity_id": "panel.desk"}]
    live.tick()
    assert alerts.pushes == pushed + 1

    live.tick()  # still live, still one push
    assert alerts.pushes == pushed + 1


def test_a_deleted_panel_does_not_leave_a_tier_behind() -> None:
    live, _mqtt, _alerts = watcher(panel("desk", agent_seen=seen(minutes=5)))
    live.tick()
    assert "desk" in live._tiers

    live._ctx.panels.panels = []
    live.tick()
    assert live._tiers == {}


# --- one bad record does not stop the scan -----------------------------------


class UnreadablePanel:
    """A record whose liveness cannot be read — the shape of a corrupt store."""

    id = "broken"
    kind = "agent"
    name = "Broken"

    @property
    def liveness_age_seconds(self):
        raise RuntimeError("unreadable record")


def test_one_bad_panel_does_not_stop_the_scan(monkeypatch) -> None:
    from tests.doubles.recording_log import RecordingLog

    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.alerts.panel_watcher.log", recorder)
    live, mqtt, _alerts = watcher(panel("desk", agent_seen=seen(minutes=5)))
    live._ctx.panels.panels.insert(0, UnreadablePanel())

    assert live.tick() == [("desk", OFFLINE)]
    assert mqtt.availability == [("desk", False)]
    assert recorder.events("panel_liveness_panel_failed") == [{"panel": "broken"}]
