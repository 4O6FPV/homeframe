"""The directive bus.

One bus, two kinds of subscriber: the Pi agent and the browser on the wall.
They fail independently, and telling them apart is the only way the server can
say "the screen is showing nothing" about a panel whose agent is perfectly
healthy.
"""

from __future__ import annotations

from homeframe.core.directives import DirectiveBus


def test_the_browser_and_the_agent_are_told_apart() -> None:
    """The kitchen panel spent hours with a healthy agent and a dead screen.

    The agent was heartbeating, reporting and obeying screen commands, while
    the browser pointed at an address that had moved and painted cached state
    behind a small "Reconnecting…" pill — cameras reading "not found", an empty
    forecast, no history. Every one of those looked like a separate
    integration fault.

    Nothing could see it, because a browser that never connects leaves no
    socket to miss. Both subscribe to this bus, so this is the one place that
    can tell "the Pi is off" from "the screen is showing nothing".
    """
    bus = DirectiveBus()
    drop_agent = bus.subscribe("kitchen", lambda _d: None)

    assert bus.is_connected("kitchen")
    assert bus.has_browser("kitchen") is False

    drop_browser = bus.subscribe("kitchen", lambda _d: None, kind="browser")
    assert bus.has_browser("kitchen") is True

    drop_browser()
    # The agent is still here; only the screen went away.
    assert bus.is_connected("kitchen") is True
    assert bus.has_browser("kitchen") is False

    drop_agent()
    assert bus.is_connected("kitchen") is False


def test_has_agent_is_the_other_half_of_the_distinction() -> None:
    """`send()` counts every subscriber, so "delivered 1" can mean the browser
    heard a backlight command the agent never will — the desk panel's exact
    failure. `has_agent` is the question a `screen_power` caller actually
    needs answered, and the Fully bridge subscribes as this kind so a tablet
    answers yes for as long as the bridge holds its registration."""
    bus = DirectiveBus()
    assert bus.has_agent("kitchen") is False

    drop_browser = bus.subscribe("kitchen", lambda _d: None, kind="browser")
    assert bus.has_agent("kitchen") is False, "a browser is not an agent"

    drop_agent = bus.subscribe("kitchen", lambda _d: None)
    assert bus.has_agent("kitchen") is True

    drop_agent()
    assert bus.has_agent("kitchen") is False
    drop_browser()


def test_unsubscribing_removes_the_right_kind() -> None:
    # Two handlers, and the bookkeeping is parallel lists. Popping by the wrong
    # index would report a browser that had gone, or hide one that was there.
    bus = DirectiveBus()
    drop_browser = bus.subscribe("kitchen", lambda _d: None, kind="browser")
    bus.subscribe("kitchen", lambda _d: None)

    drop_browser()
    assert bus.has_browser("kitchen") is False
    assert bus.is_connected("kitchen") is True


def test_the_bus_knows_what_each_socket_declared_it_is_showing() -> None:
    """The live-presence watcher compares resolution against what a viewer's
    socket is actually on. That has to come from the subscription itself — a
    record of what was last pushed assumes the push landed — so the board rides
    the registration and leaves with it."""
    bus = DirectiveBus()
    drop_old = bus.subscribe(
        "viewer:alex", lambda _d: None, kind="browser", dashboard_id="phone"
    )
    # An agent-style subscription declares nothing and must not muddy the set.
    drop_agent = bus.subscribe("viewer:alex", lambda _d: None)
    assert bus.showing("viewer:alex") == {"phone"}

    # The reconnect window: old and new sockets briefly coexist.
    drop_new = bus.subscribe(
        "viewer:alex", lambda _d: None, kind="browser", dashboard_id="phone-home"
    )
    assert bus.showing("viewer:alex") == {"phone", "phone-home"}

    drop_old()
    assert bus.showing("viewer:alex") == {"phone-home"}

    drop_new()
    drop_agent()
    assert bus.showing("viewer:alex") == set()


def test_a_home_assistant_outage_reaches_every_panel_at_once() -> None:
    """The fact a panel cannot work out for itself.

    A panel's socket to *us* stays perfectly healthy while Home Assistant is
    down, so every tile on every wall keeps its last value with nothing on the
    glass to say the numbers are old. There is no state batch to piggyback on —
    a house that has stopped answering produces none — so it goes out as its own
    directive, broadcast, because it is true of every panel simultaneously.
    """
    bus = DirectiveBus()
    kitchen: list[dict] = []
    bedroom: list[dict] = []
    bus.subscribe("kitchen", kitchen.append, kind="browser")
    bus.subscribe("bedroom", bedroom.append, kind="browser")

    assert bus.ha_status(False) == 2
    assert kitchen[-1] == {"type": "ha_status", "connected": False}
    assert bedroom[-1] == {"type": "ha_status", "connected": False}

    bus.ha_status(True)
    assert kitchen[-1] == {"type": "ha_status", "connected": True}


def test_a_reload_runs_once_on_the_page_when_the_page_is_there() -> None:
    """Page and agent both reloading meant two reloads, the second mid-boot."""
    bus = DirectiveBus()
    page: list[dict] = []
    agent: list[dict] = []
    bus.subscribe("kitchen", agent.append, kind="agent")
    bus.subscribe("kitchen", page.append, kind="browser", dashboard_id="kitchen")

    assert bus.reload("kitchen") == 1
    assert page == [{"type": "reload"}]
    assert agent == []


def test_a_reload_falls_back_to_the_agent_without_a_page() -> None:
    bus = DirectiveBus()
    agent: list[dict] = []
    bus.subscribe("kitchen", agent.append, kind="agent")
    assert bus.reload("kitchen") == 1
    assert agent == [{"type": "reload"}]


def test_other_directives_still_reach_every_socket() -> None:
    bus = DirectiveBus()
    page: list[dict] = []
    agent: list[dict] = []
    bus.subscribe("kitchen", agent.append, kind="agent")
    bus.subscribe("kitchen", page.append, kind="browser")
    assert bus.send("kitchen", {"type": "screensaver", "on": True}) == 2


def test_two_page_sockets_during_a_reconnect_both_hear_the_reload() -> None:
    bus = DirectiveBus()
    old: list[dict] = []
    new: list[dict] = []
    agent: list[dict] = []
    bus.subscribe("kitchen", agent.append, kind="agent")
    bus.subscribe("kitchen", old.append, kind="browser")
    bus.subscribe("kitchen", new.append, kind="browser")
    assert bus.reload("kitchen") == 2
    assert agent == []
