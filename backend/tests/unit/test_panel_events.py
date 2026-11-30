"""Each panel keeps its own history: newest first, on disk, bounded."""

from homeframe.core.directives import DirectiveBus
from homeframe.core.panel_events import PanelEvents


def test_events_come_back_newest_first_and_survive_a_restart(tmp_path):
    events = PanelEvents(tmp_path)
    events.record("kitchen", "page_connected", dashboard_id="kitchen")
    events.record("kitchen", "directive", type="reload", delivered=1)
    assert [e["kind"] for e in events.recent("kitchen")] == ["directive", "page_connected"]

    again = PanelEvents(tmp_path)  # a new process reads the file
    assert [e["kind"] for e in again.recent("kitchen")] == ["directive", "page_connected"]


def test_an_odd_panel_id_cannot_name_a_file(tmp_path):
    events = PanelEvents(tmp_path)
    events.record("../../etc/passwd", "x")
    assert list(tmp_path.iterdir()) == []


def test_no_directory_means_memory_only(tmp_path):
    events = PanelEvents(None)
    events.record("desk", "safe_mode", on=True)
    assert events.recent("desk")[0]["on"] is True


def test_the_bus_reports_screen_directives_and_not_alert_noise():
    bus = DirectiveBus()
    seen: list[tuple[str, str, int]] = []
    bus.observer = lambda pid, d, n: seen.append((pid, d["type"], n))
    bus.subscribe("desk", lambda _d: None, kind="browser")
    bus.send("desk", {"type": "screensaver", "state": "on", "mode": "black"})
    bus.send("desk", {"type": "alerts", "alerts": []})
    assert seen == [("desk", "screensaver", 1)]
